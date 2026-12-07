"""Talking to a service, and staying quiet when it does not answer."""
from __future__ import annotations

import gzip
import io

import pytest
import requests
import urllib3

from thalovant_skillkit import post_json, request_headers


def test_every_call_carries_an_id_the_service_logs_can_be_searched_by():
    headers = request_headers("thalovant-skill-news", "1.2.3", "news/1.2.3")

    assert headers["X-Thalovant-Skill"] == "thalovant-skill-news"
    assert headers["X-Thalovant-Skill-Version"] == "1.2.3"
    assert headers["User-Agent"] == "news/1.2.3"
    assert headers["X-Request-ID"].startswith("thalovant-skill-news-")


def test_two_calls_do_not_share_a_request_id():
    first = request_headers("s", "1", "u")["X-Request-ID"]
    second = request_headers("s", "1", "u")["X-Request-ID"]
    assert first != second


class Response:
    def __init__(self, payload=None, error=None):
        self._payload, self._error = payload, error

    def raise_for_status(self):
        if self._error:
            raise self._error

    def json(self):
        return self._payload


class Client:
    def __init__(self, *responses):
        self.responses, self.calls = list(responses), 0

    def post(self, url, json=None, timeout=None, headers=None):
        self.calls += 1
        result = self.responses.pop(0)
        if isinstance(result, Exception):
            raise result
        return result


def test_a_good_answer_comes_back_decoded():
    client = Client(Response({"answer": "yes"}))
    assert post_json("http://x/v1", {}, client=client) == {"answer": "yes"}
    assert client.calls == 1


def test_a_failed_call_is_retried_then_gives_up_quietly():
    """None rather than an exception, because every caller is inside a spoken
    reply: a skill that raises here says nothing at all."""
    client = Client(ConnectionError("down"), Response({"answer": "late"}))
    assert post_json("http://x/v1", {}, client=client, attempts=2) == {"answer": "late"}

    dead = Client(ConnectionError("down"), ConnectionError("still down"))
    assert post_json("http://x/v1", {}, client=dead, attempts=2) is None
    assert dead.calls == 2


class Status:
    """A response that answers with an HTTP status rather than raising."""

    def __init__(self, status_code, payload=None):
        self.status_code, self._payload = status_code, payload

    def raise_for_status(self):
        if self.status_code >= 400:
            raise RuntimeError(f"HTTP {self.status_code}")

    def json(self):
        return self._payload


def test_a_client_error_is_not_retried():
    """A 4xx is the service saying the request itself is wrong. Asking again
    with the same body gets the same answer, while someone waits for a spoken
    reply, so it costs a whole extra timeout for nothing."""
    client = Client(Status(400), Status(400))
    assert post_json("http://x/v1", {}, client=client, attempts=3) is None
    assert client.calls == 1


def test_a_server_error_is_retried():
    client = Client(Status(503), Status(200, {"answer": "recovered"}))
    assert post_json("http://x/v1", {}, client=client, attempts=2) == {"answer": "recovered"}
    assert client.calls == 2


# -- how much of a reply is read ----------------------------------------------------------


class Wire(requests.adapters.BaseAdapter):
    """Stands where the connection would: no socket is opened."""

    def __init__(self, *bodies, status=200):
        super().__init__()
        self.bodies, self.status, self.sent, self.raw = list(bodies), status, [], []

    def send(self, request, **kwargs):
        self.sent.append(kwargs)
        response = requests.Response()
        response.status_code, response.url, response.request = self.status, request.url, request
        response.raw = io.BytesIO(self.bodies[min(len(self.sent), len(self.bodies)) - 1])
        self.raw.append(response.raw)
        return response

    def close(self):
        return None


def wired(*bodies, status=200):
    session, wire = requests.Session(), Wire(*bodies, status=status)
    session.mount("http://", wire)
    return session, wire


def document(size: int) -> bytes:
    return b'{"a":"' + b"x" * (size - 8) + b'"}'


def test_a_reply_longer_than_the_limit_is_refused_without_being_read_whole():
    session, wire = wired(document(10 * 1024 * 1024))
    assert post_json("http://x/v1", {}, client=session, attempts=3) is None
    assert len(wire.sent) == 1, "asking again gets the same long answer"
    assert wire.raw[0].closed


def test_the_limit_is_two_mebibytes_and_a_caller_can_ask_for_more():
    limit = 2 * 1024 * 1024
    session, _ = wired(document(limit))
    assert post_json("http://x/v1", {}, client=session) is not None
    session, _ = wired(document(limit + 1))
    assert post_json("http://x/v1", {}, client=session) is None
    session, _ = wired(document(limit + 1))
    assert post_json("http://x/v1", {}, client=session, max_bytes=4 * limit) is not None
    session, _ = wired(document(100))
    assert post_json("http://x/v1", {}, client=session, max_bytes=99) is None


def test_the_requests_module_itself_is_bounded_too(monkeypatch):
    wire = Wire(document(3 * 1024 * 1024))
    monkeypatch.setattr(requests.adapters.HTTPAdapter, "send",
                        lambda adapter, request, **kwargs: wire.send(request, **kwargs))
    assert post_json("http://x/v1", {}) is None
    assert wire.sent[0]["stream"] is True


def test_a_reply_that_breaks_off_while_it_is_read_is_asked_again():
    class Broken(io.BytesIO):
        def read(self, *args):
            raise OSError("connection reset")

    session, wire = wired(b"{}")
    send = wire.send

    def first_breaks(request, **kwargs):
        response = send(request, **kwargs)
        if len(wire.sent) == 1:
            response.raw = Broken()
        return response

    wire.send = first_breaks
    assert post_json("http://x/v1", {}, client=session) == {}
    assert len(wire.sent) == 2


def test_other_replies_decode_as_they_did():
    session, _ = wired('{"a":"é"}'.encode("utf-16"))
    assert post_json("http://x/v1", {}, client=session) == {"a": "é"}
    session, wire = wired(b"not json")
    assert post_json("http://x/v1", {}, client=session, attempts=2) is None
    assert len(wire.sent) == 2
    session, wire = wired(b"{}", status=503)
    assert post_json("http://x/v1", {}, client=session, attempts=2) is None
    assert len(wire.sent) == 2


def test_a_patched_requests_post_is_called_as_it_always_was(monkeypatch):
    calls = []

    def post(url, json=None, timeout=None, headers=None):  # no **kwargs, like a skill's double
        calls.append(url)
        return Response({"ok": True})

    monkeypatch.setattr(requests, "post", post)
    assert post_json("http://x/v1", {}) == {"ok": True}
    session = requests.Session()
    monkeypatch.setattr(session, "post", post)
    assert post_json("http://x/v1", {}, client=session) == {"ok": True}
    assert len(calls) == 2


class Redirects(Wire):
    """A 302 with `first` for a body, then `then`."""

    def __init__(self, first: bytes, then: bytes = b'{"ok": true}'):
        super().__init__(first, then)

    def send(self, request, **kwargs):
        response = super().send(request, **kwargs)
        if len(self.sent) == 1:
            response.status_code = 302
            response.headers["Location"] = "http://y/v2"
        return response


def redirecting(first: bytes):
    session, wire = requests.Session(), Redirects(first)
    session.mount("http://", wire)
    return session, wire


def test_the_limit_holds_for_the_body_of_a_redirect():
    """`requests` reads that one whole by itself before it follows."""
    session, wire = redirecting(b"x" * (4 * 1024 * 1024))
    assert post_json("http://x/v1", {}, client=session, attempts=3) is None
    assert len(wire.sent) == 1 and wire.raw[0].closed


def test_a_sessions_hook_still_reads_the_body_of_a_redirect():
    """The bound reads it first; what it read is left for the hooks that follow."""
    session, wire = redirecting(b'{"moved": true}')
    seen = []
    session.hooks["response"].append(
        lambda response, **_: seen.append(response.json()) if response.is_redirect else None)
    assert post_json("http://x/v1", {}, client=session) == {"ok": True}
    assert seen == [{"moved": True}] and len(wire.sent) == 2


def zipped(body: bytes):
    """A reply read through urllib3, which unpacks what the header says is packed."""
    return urllib3.HTTPResponse(body=io.BytesIO(body), headers={"content-encoding": "gzip"},
                                status=302, preload_content=False)


class PackedRedirect(Redirects):
    def send(self, request, **kwargs):
        response = super().send(request, **kwargs)
        if len(self.sent) == 1:
            response.raw = zipped(self.bodies[0])
        return response


@pytest.mark.parametrize("body", [b"moved, and not packed at all", gzip.compress(b"moved")],
                         ids=["says gzip, is not", "gzip"])
def test_a_redirect_is_followed_whatever_its_packing(body):
    """`requests` throws such a body away and follows; the bound must not stop that."""
    session, wire = requests.Session(), PackedRedirect(body)
    session.mount("http://", wire)
    assert post_json("http://x/v1", {}, client=session, attempts=1) == {"ok": True}
    assert len(wire.sent) == 2


def test_a_packed_redirect_that_unpacks_past_the_limit_is_still_refused():
    session = requests.Session()
    wire = PackedRedirect(gzip.compress(b"0" * (8 * 1024 * 1024)))
    session.mount("http://", wire)
    assert post_json("http://x/v1", {}, client=session, attempts=3) is None
    assert len(wire.sent) == 1


def test_no_limit_given_as_none_is_the_usual_limit():
    """`max_bytes=None` compared a length with None: every reply was lost, and asked for twice."""
    session, wire = wired(b'{"ok": true}')
    assert post_json("http://x/v1", {}, client=session, max_bytes=None) == {"ok": True}
    assert len(wire.sent) == 1
    session, wire = wired(document(2 * 1024 * 1024 + 1))
    assert post_json("http://x/v1", {}, client=session, max_bytes=None) is None
    assert len(wire.sent) == 1
    session, wire = redirecting(b"moved")
    assert post_json("http://x/v1", {}, client=session, max_bytes=None) == {"ok": True}


def test_a_short_redirect_is_followed_and_the_sessions_hooks_still_run():
    session, wire = redirecting(b"moved")
    seen = []
    session.hooks["response"].append(lambda response, **_: seen.append(response.status_code))
    assert post_json("http://x/v1", {}, client=session) == {"ok": True}
    assert len(wire.sent) == 2 and seen == [302, 200]


def test_the_requests_module_bounds_a_redirect_too(monkeypatch):
    wire = Redirects(b"x" * (4 * 1024 * 1024))
    monkeypatch.setattr(requests.adapters.HTTPAdapter, "send",
                        lambda adapter, request, **kwargs: wire.send(request, **kwargs))
    assert post_json("http://x/v1", {}) is None
    assert len(wire.sent) == 1


def test_a_patched_session_request_gets_no_new_argument(monkeypatch):
    def request(self, method, url, data=None, json=None, headers=None, timeout=None,
                stream=None):
        return Response({"ok": True})

    monkeypatch.setattr(requests.Session, "request", request)
    assert post_json("http://x/v1", {}, client=requests.Session()) == {"ok": True}
