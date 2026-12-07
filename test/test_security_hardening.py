"""Pins for the security review of 0.42.1. Each failed before its fix."""
import io
import json
import socket
import threading
import time
from types import SimpleNamespace
from unittest.mock import MagicMock, Mock

import pytest
import requests

from thalovant_skillkit import display, fleet, knowledge, owner
from thalovant_skillkit.artifacts import _digest
from thalovant_skillkit.locale import SkillResources
from thalovant_skillkit.message import message_lang
from thalovant_skillkit.moments import tidy_sentence
from thalovant_skillkit.network import JsonServiceClient, RequestBudget
from thalovant_skillkit.safety import address_problem, normalize_base_url, speakable, url_problem
from thalovant_skillkit.speech import speak_to


def test_a_query_without_a_label_is_nobody_not_the_local_device():
    query = {"query_id": "q", "session": {"session_id": "q"}}
    assert owner.owner_of(query) is None
    assert owner.owner_of({"session": {}}) == owner.LOCAL
    asked = owner.asked_by({"city": "x"}, SimpleNamespace(context=query))
    assert owner.owner_of(asked) is None


def _server(head: bytes, drip: bytes = b"", every: float = 0.0) -> str:
    listener = socket.create_server(("127.0.0.1", 0))

    def serve():
        conn, _ = listener.accept()
        with conn, listener:
            asked = b""
            while not asked.endswith(b"\r\n\r\n{}"):  # all of it, or closing resets
                asked += conn.recv(65536)
            try:
                conn.sendall(head)
                for byte in drip:
                    time.sleep(every)
                    conn.sendall(bytes([byte]))
            except OSError:
                pass

    threading.Thread(target=serve, daemon=True).start()
    return f"http://127.0.0.1:{listener.getsockname()[1]}/"


def _ok(length: int) -> bytes:
    return (f"HTTP/1.1 200 OK\r\nContent-Length: {length}\r\n"
            "Connection: close\r\n\r\n").encode()


def test_a_dripping_body_ends_at_the_budget():
    url = _server(_ok(40), b" " * 40, 0.2)
    started = time.monotonic()
    client = JsonServiceClient("t", "1", budget=RequestBudget())
    assert client.post(url, {}, timeout=1.0) is None
    assert time.monotonic() - started < 3


def test_a_cut_off_body_is_not_taken_for_a_whole_one():
    assert JsonServiceClient("t", "1").post(_server(_ok(10) + b"{}"), {}) is None


@pytest.mark.parametrize("reply", [
    b"nonsense\r\n\r\n",
    _ok(200000) + b"[" * 200000,
], ids=["bad-status-line", "deeply-nested"])
def test_post_answers_none_whatever_the_server_sends(reply):
    assert JsonServiceClient("t", "1").post(_server(reply), {}) is None


def test_a_service_url_is_http(tmp_path):
    secret = tmp_path / "s.json"
    secret.write_text(json.dumps({"token": "x"}))
    assert JsonServiceClient("t", "1").post(secret.as_uri() + "#", {}) is None
    assert JsonServiceClient("t", "1").post('data:,{"a":1}#', {}) is None
    assert JsonServiceClient("t", "1").post("http://127.0.0.1:99999/", {}) is None


def test_a_language_that_is_no_tag_is_ignored_and_the_caches_are_bounded(tmp_path):
    for bad in (7, ["x"], {"a": 1}, "x" * 100_000):
        assert message_lang(SimpleNamespace(data={"lang": bad}, context={}), "fr-FR") == "fr-FR"
    (tmp_path / "en-US").mkdir()
    resources = SkillResources(tmp_path)
    for number in range(2000):
        resources.lang(f"en-x-{number}")
        resources.candidate_langs(f"en-x-{number}")
    assert max(len(resources._lang_cache), len(resources._candidate_langs_cache),
               len(resources._matching_langs_cache)) <= 256


@pytest.mark.parametrize("url", [
    "https://%31%32%37.0.0.1/",
    "https://127.0.0.1\\@example.com/",
])
def test_a_url_two_parsers_read_differently_is_refused(url):
    assert url_problem(url)
    assert normalize_base_url(url) == ""


@pytest.mark.parametrize("address", [
    "64:ff9b::a9fe:a9fe", "2002:a9fe:a9fe::1", "64:ff9b::7f00:1", "fd00:ec2::23",
])
def test_an_address_that_carries_to_a_refused_one_is_refused(address):
    import ipaddress

    assert address_problem(ipaddress.ip_address(address))


def test_joining_a_doubled_stop_makes_no_address():
    assert tidy_sentence(speakable("www..evil.example")) == "www..evil.example"
    assert tidy_sentence("At seven a.m..") == "At seven a.m."
    assert tidy_sentence("a.m.. Then") == "a.m. Then"


def test_a_directory_named_like_the_default_model_is_not_the_model(tmp_path, monkeypatch):
    (tmp_path / fleet.MODEL_ID).mkdir(parents=True)
    monkeypatch.chdir(tmp_path)
    hub = pytest.importorskip("huggingface_hub")
    monkeypatch.setattr(hub, "snapshot_download", lambda **kwargs: str(tmp_path / "from-hub"))
    assert fleet.resolve_model(fleet.MODEL_ID) == tmp_path / "from-hub"


def test_a_member_larger_than_its_source_is_not_read_to_the_end():
    stream = io.BytesIO(b"\0" * (10 * 1024 * 1024))
    _digest(stream, 6)
    assert stream.tell() <= 64 * 1024


def _real_response(body: bytes, content_type: str = "application/json") -> requests.Response:
    response = requests.Response()
    response.status_code = 200
    response.headers["Content-Type"] = content_type
    response.raw = io.BytesIO(body)
    return response


def test_a_knowledge_reply_is_bounded(monkeypatch):
    big = b'{"a":"' + b"x" * knowledge.MAX_REPLY_BYTES + b'"}'
    monkeypatch.setattr(knowledge.requests, "post", lambda *a, **k: _real_response(big))
    with pytest.raises(ValueError, match="too large"):
        knowledge.ask_service(service_url="http://k", request_payload={}, headers={}, timeout=1)
    monkeypatch.setattr(knowledge.requests, "post",
                        lambda *a, **k: _real_response(big, knowledge.NDJSON))
    with knowledge.lookup_notice(lambda line: None), pytest.raises(ValueError, match="too large"):
        knowledge.ask_service(service_url="http://k", request_payload={}, headers={}, timeout=1)


def test_a_streamed_lookup_ends(monkeypatch):
    release = threading.Event()

    def never(*args, **kwargs):
        release.wait(10)
        raise requests.ConnectionError("closed")

    monkeypatch.setattr(knowledge.requests, "post", never)
    monkeypatch.setattr(knowledge, "MAX_LOOKUP_SECONDS", 1.0)
    monkeypatch.setattr(knowledge, "WORKING_DELAY", 0.1)
    started = time.monotonic()
    try:
        with knowledge.lookup_notice(lambda line: None), pytest.raises(requests.Timeout):
            knowledge.ask_service(service_url="http://k", request_payload={}, headers={},
                                  timeout=0.5)
    finally:
        release.set()
    assert time.monotonic() - started < 4


@pytest.mark.parametrize("make", [Mock, MagicMock, lambda: Mock(spec=requests.Response)],
                         ids=["mock", "magic", "spec"])
def test_a_skills_mock_reply_is_read_as_it_always_was(monkeypatch, make):
    response = make()
    response.status_code = 200
    response.json.return_value = {"text": "ada"}
    monkeypatch.setattr(knowledge.requests, "post", Mock(return_value=response))
    assert knowledge.ask_service(service_url="http://k", request_payload={}, headers={},
                                 timeout=1) == {"text": "ada"}



def test_untrusted_words_are_cleaned_for_the_screen_too():
    sent = []
    skill = SimpleNamespace(skill_id="s", bus=SimpleNamespace(emit=sent.append))
    evil = "Hi <audio src=x/> [[a]] https://evil.example/\u202ex www.evil.example"
    card = display.list_card([display.item(evil, evil)], title=evil)
    speak_to(skill, None, evil, lang="en-US", written=evil,
             meta=display.attach(None, card), untrusted=True)
    shown = json.dumps(sent[0].data, ensure_ascii=False)
    for needle in ("<audio", "[[", "://", "\u202e", "www."):
        assert needle not in shown


# -- found by the review of this branch ---------------------------------------------------


def test_a_mock_body_is_read_as_it_always_was():
    response = MagicMock()
    response.read.side_effect = [b'{"a":1}', b""]
    budget = RequestBudget()
    with budget.limit(2.0):
        assert budget.read(response) == b'{"a":1}'


@pytest.mark.parametrize("timeout", [None, (3, 10), "10", float("inf"), 1e100],
                         ids=["none", "pair", "text", "inf", "huge"])
def test_a_lookup_with_a_notice_takes_the_timeouts_it_took(monkeypatch, timeout):
    reply = b'{"event":"answer","answer":{"text":"ada"}}\n'
    monkeypatch.setattr(knowledge.requests, "post",
                        lambda *a, **k: _real_response(reply, knowledge.NDJSON))
    with knowledge.lookup_notice(lambda line: None):
        assert knowledge.ask_service(service_url="http://k", request_payload={}, headers={},
                                     timeout=timeout) == {"text": "ada"}


def test_a_refused_requests_body_is_still_there_to_read(monkeypatch):
    response = _real_response(b'{"detail":"why"}')
    response.status_code = 422
    monkeypatch.setattr(knowledge.requests, "post", lambda *a, **k: response)
    with pytest.raises(requests.HTTPError) as refused:
        knowledge.ask_service(service_url="http://k", request_payload={}, headers={}, timeout=1)
    assert refused.value.response.json() == {"detail": "why"}


class _OwnJson(requests.Response):
    def json(self, **kwargs):
        return {"text": "ada"}


def _hand_built(kind):
    response = _OwnJson() if kind == "subclass" else requests.Response()
    response.status_code = 404 if kind == "404" else 200
    if kind == "content":
        response._content = b'{"text":"ada"}'
    return response


@pytest.mark.parametrize("kind", ["404", "content", "subclass"])
def test_a_reply_built_by_hand_is_read_as_it_always_was(monkeypatch, kind):
    monkeypatch.setattr(knowledge.requests, "post", lambda *a, **k: _hand_built(kind))

    def ask():
        return knowledge.ask_service(service_url="http://k", request_payload={}, headers={},
                                     timeout=1)

    if kind == "404":
        with pytest.raises(requests.HTTPError):
            ask()
    else:
        assert ask() == {"text": "ada"}


def test_a_response_double_that_never_ran_its_init_is_read(monkeypatch):
    class Bare(requests.Response):
        status_code = 200

        def __init__(self):
            pass

        def raise_for_status(self):
            pass

        def json(self, **kwargs):
            return {"text": "ada"}

        def close(self):
            pass

    monkeypatch.setattr(knowledge.requests, "post", lambda *a, **k: Bare())
    assert knowledge.ask_service(service_url="http://k", request_payload={}, headers={},
                                 timeout=1) == {"text": "ada"}


@pytest.mark.parametrize("address, refused", [
    ("64:ff9b:1:c0a8:1:a00::", False),  # a /48 layout carrying 192.168.1.10
    ("64:ff9b:1::c0a8:10a", False),  # a /96 inside the block carrying the same
    ("64:ff9b:1:a9fe:a9:fe00::", True),  # a /48 layout carrying the metadata address
    ("64:ff9b:1::a9fe:a9fe", True),
    ("64:ff9b:1:a9:fe:a9fe::", True),  # a /56 layout carrying the metadata address
    ("64:ff9b:1:0:a9:fea9:fe00:0", True),  # a /64 layout carrying it
    ("64:ff9b:1:c0:a8:10a::", False),  # a /56 layout carrying 192.168.1.10
    ("64:ff9b:1:0:c0:a801:a00:0", False),  # a /64 layout carrying it
])
def test_the_local_translation_block_is_read_in_every_layout(address, refused):
    import ipaddress

    assert bool(address_problem(ipaddress.ip_address(address))) is refused


def test_a_backslash_in_the_query_or_path_does_not_make_a_second_host():
    raw = "https://media.example/api?path=C:\\Music"
    assert normalize_base_url(raw) == "https://media.example/api"
    assert url_problem("https://media.example/a\\b") == ""


def test_a_lookup_worker_stops_after_its_deadline(monkeypatch):
    closed = threading.Event()

    class Endless(io.RawIOBase):
        def read(self, size=-1):
            time.sleep(0.02)
            return b"\n" * min(size if size > 0 else 512, 512)

        def close(self):
            closed.set()

    response = _real_response(b"", knowledge.NDJSON)
    response.raw = Endless()
    monkeypatch.setattr(knowledge.requests, "post", lambda *a, **k: response)
    monkeypatch.setattr(knowledge, "MAX_LOOKUP_SECONDS", 0.5)
    monkeypatch.setattr(knowledge, "WORKING_DELAY", 0.1)
    with knowledge.lookup_notice(lambda line: None), pytest.raises(requests.Timeout):
        knowledge.ask_service(service_url="http://k", request_payload={}, headers={}, timeout=0.1)
    assert closed.wait(3), "the reader went on after its caller had left"


def test_a_packaged_resource_is_compared_without_holding_the_whole_file():
    from thalovant_skillkit.artifacts import _check_contents

    asked = []

    class Stream(io.BytesIO):
        def read(self, size=-1):
            asked.append(size)
            return super().read(size)

    class Source:
        def open(self, mode):
            return Stream(b"x" * 200_000)

    def bundled(name):
        return Stream(b"x" * 200_000)

    assert _check_contents({"a"}, bundled, {"a": Source()}, [], {}) == []
    assert asked and all(0 < size <= 64 * 1024 for size in asked)



# -- a lookup with no timeout of its own --------------------------------------------------


@pytest.mark.parametrize("timeout", [None, (3, None), (None, None)],
                         ids=["none", "no-read", "neither"])
def test_a_stalled_service_does_not_keep_the_reader_when_no_timeout_is_given(monkeypatch,
                                                                            timeout):
    """The service sends its headers and then nothing. Only the socket's own timeout can end
    that read, so the transport is given one even when the caller gave none."""
    release, closed = threading.Event(), threading.Event()

    def post(*args, **kwargs):
        bound = kwargs["timeout"]
        read = bound[1] if isinstance(bound, tuple) else bound

        class Stalled(io.RawIOBase):
            def read(self, size=-1):
                release.wait(read)
                raise OSError("read timed out")

            def close(self):
                closed.set()

        response = _real_response(b"", knowledge.NDJSON)
        response.raw = Stalled()
        return response

    monkeypatch.setattr(knowledge.requests, "post", post)
    monkeypatch.setattr(knowledge, "MAX_LOOKUP_SECONDS", 0.5)
    monkeypatch.setattr(knowledge, "WORKING_DELAY", 0.1)
    try:
        with knowledge.lookup_notice(lambda line: None):
            with pytest.raises((requests.Timeout, OSError)):
                knowledge.ask_service(service_url="http://k", request_payload={}, headers={},
                                      timeout=timeout)
        assert closed.wait(3), "the reader is still blocked on a service that sends nothing"
    finally:
        release.set()


@pytest.mark.parametrize("timeout, sent", [
    (None, 60.0), ((3, None), (3, 60.0)), ((None, 7), (60.0, 7)), (5, 5), ((3, 10), (3, 10)),
    (600, 600), ("10", "10"),
], ids=["none", "no-read", "no-connect", "number", "pair", "long", "text"])
def test_only_a_missing_timeout_is_replaced(monkeypatch, timeout, sent):
    asked = []

    def post(*args, **kwargs):
        asked.append(kwargs["timeout"])
        return _real_response(b'{"text":"ada"}')

    monkeypatch.setattr(knowledge.requests, "post", post)
    assert knowledge.ask_service(service_url="http://k", request_payload={}, headers={},
                                 timeout=timeout) == {"text": "ada"}
    assert asked == [sent]
