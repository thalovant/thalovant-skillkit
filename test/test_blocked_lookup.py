"""A lookup past its deadline lets go of the connection, also while a server is still sending it
a byte at a time. The server here is a thread of this process on the loopback address."""
from __future__ import annotations

import contextlib
import gc
import socket
import threading
import time
import weakref
import zlib

import pytest
import requests

from thalovant_skillkit import knowledge
from thalovant_skillkit.knowledge import ask_service, lookup_notice

#: Longer than the lookup may take, so only the deadline can end the read.
DRIPS, EVERY = 200, 0.05


class Dripping:
    """Answers one request with `head`, after `wait` seconds, then one byte of `drip` at a time,
    until the caller closes the connection."""

    def __init__(self, head: bytes, drip: bytes, wait: float = 0):
        self.head, self.drip, self.wait, self.asked = head, drip, wait, 0
        self.let_go = threading.Event()
        self.listener = socket.create_server(("127.0.0.1", 0))
        self.url = f"http://127.0.0.1:{self.listener.getsockname()[1]}"
        threading.Thread(target=self._serve, daemon=True).start()

    def _serve(self):
        while True:
            try:
                conn, _ = self.listener.accept()
            except OSError:
                return
            with conn:
                self.asked += 1
                asked = b""
                try:
                    while not asked.endswith(b"\r\n\r\n{}"):
                        asked += conn.recv(65536) or b"\r\n\r\n{}"
                    time.sleep(self.wait)
                    conn.sendall(self.head)
                    for byte in self.drip:
                        time.sleep(EVERY)
                        conn.sendall(bytes([byte]))
                except OSError:
                    self.let_go.set()

    def close(self):
        self.listener.close()


def _head(status: str = "200 OK", kind: str = "application/json", *extra: str) -> bytes:
    lines = [f"HTTP/1.1 {status}", f"Content-Type: {kind}", "Connection: close", *extra]
    return ("\r\n".join(lines) + "\r\n\r\n").encode()


def _gzip_start() -> bytes:
    packer = zlib.compressobj(wbits=31)
    return packer.compress(b" " * 100_000) + packer.flush()


NDJSON = "application/x-ndjson"
SOURCE = b'{"event": "source", "provider": "wikipedia", "pending": true}\n'
CASES = {
    "a length": (_head("200 OK", "application/json", "Content-Length: 5000"), b" " * DRIPS),
    "no length": (_head(), b" " * DRIPS),
    "chunked": (_head("200 OK", "application/json", "Transfer-Encoding: chunked")
                + b"1000\r\n", b" " * DRIPS),
    "a chunk's own line": (_head("200 OK", "application/json", "Transfer-Encoding: chunked"),
                           b"1;" + b"x" * DRIPS),
    "gzip": (_head("200 OK", "application/json", "Content-Encoding: gzip",
                   "Content-Length: 5000"), _gzip_start()[:DRIPS]),
    "a stream": (_head("200 OK", NDJSON) + SOURCE, b" " * DRIPS),
    "a redirect's body": (_head("307 Temporary Redirect", "text/plain", "Location: /next",
                                "Content-Length: 5000"), b" " * DRIPS),
    "a refusal's body": (_head("500 Oops", "text/plain", "Content-Length: 5000"), b" " * DRIPS),
}


def _readers() -> set[threading.Thread]:
    return {t for t in threading.enumerate() if t.name == "knowledge-stream" and t.is_alive()}


def _ended(before: set, within: float = 2.0) -> bool:
    """Whether every reader started since `before` has finished."""
    deadline = time.monotonic() + within
    while _readers() - before and time.monotonic() < deadline:
        time.sleep(0.02)
    return not _readers() - before


def _asking(noticed: bool):
    """Inside a notice, or not: the total deadline holds for both since 0.45.0."""
    return lookup_notice(lambda text: None) if noticed else contextlib.nullcontext()


NOTICED = pytest.mark.parametrize("noticed", [True, False], ids=["a notice", "no notice"])


@NOTICED
@pytest.mark.parametrize("timeout", [None, 0.5], ids=["no timeout", "a timeout"])
@pytest.mark.parametrize("case", CASES)
def test_a_lookup_past_its_deadline_lets_go(monkeypatch, case, timeout, noticed):
    monkeypatch.setattr(knowledge, "MAX_LOOKUP_SECONDS", 0.5)
    before = _readers()
    server = Dripping(*CASES[case])
    try:
        started = time.monotonic()
        with _asking(noticed), pytest.raises(requests.RequestException):
            ask_service(service_url=server.url, request_payload={}, headers={}, timeout=timeout)
        assert time.monotonic() - started < 3
        assert _ended(before), "the reader is still blocked on the connection"
        assert server.let_go.wait(2), "the connection was left open"
        assert server.asked == 1, "nothing more is sent once nobody is waiting"
    finally:
        server.close()


def test_a_slow_reply_inside_the_deadline_is_read_whole(monkeypatch):
    body = b'{"text": "ada"}'
    server = Dripping(_head("200 OK", "application/json", f"Content-Length: {len(body)}"), body)
    try:
        with lookup_notice(lambda text: None):
            assert ask_service(service_url=server.url, request_payload={}, headers={},
                               timeout=5) == {"text": "ada"}
    finally:
        server.close()


LATE = {
    "with a length": CASES["a redirect's body"],
    "chunked": (_head("302 Found", "text/plain", "Location: /next", "Transfer-Encoding: chunked")
                + b"1000\r\n", b" " * DRIPS),
}


@pytest.mark.parametrize("case", LATE)
def test_a_redirect_that_arrives_after_the_deadline_is_not_read(monkeypatch, case):
    monkeypatch.setattr(knowledge, "MAX_LOOKUP_SECONDS", 0.5)
    before = _readers()
    server = Dripping(*LATE[case], wait=1.0)
    try:
        with lookup_notice(lambda text: None), pytest.raises(requests.Timeout):
            ask_service(service_url=server.url, request_payload={}, headers={}, timeout=(5, 5))
        assert _ended(before), "the reader is still reading the redirect"
        assert server.let_go.wait(2), "the connection was left open"
        assert server.asked == 1, "the redirect was followed"
    finally:
        server.close()


class _Pooled:
    """The `raw` of a reply whose connection has gone back to the pool, as urllib3 2.3 and 2.4
    keep it: `shutdown` still reaches the socket."""

    connection = None

    def __init__(self):
        self.shut = 0

    def shutdown(self):
        self.shut += 1


def test_a_reply_that_gave_its_connection_back_is_not_interrupted():
    response = requests.Response()
    response.raw = _Pooled()
    knowledge._interrupt(response)
    assert response.raw.shut == 0


def _read_request(conn: socket.socket) -> None:
    asked = b""
    while not asked.endswith(b"\r\n\r\n"):
        piece = conn.recv(65536)
        if not piece:
            raise OSError("closed")
        asked += piece


def test_interrupting_a_finished_reply_leaves_the_next_one_on_its_connection_alone():
    listener = socket.create_server(("127.0.0.1", 0))
    interrupted = threading.Event()
    head = b"HTTP/1.1 200 OK\r\nContent-Length: 2\r\n\r\n"

    def serve():
        conn, _ = listener.accept()
        with conn:
            _read_request(conn)
            conn.sendall(head + b"{}")
            _read_request(conn)  # the same connection, reused
            conn.sendall(head)
            interrupted.wait(5)
            conn.sendall(b"{}")

    threading.Thread(target=serve, daemon=True).start()
    url = f"http://127.0.0.1:{listener.getsockname()[1]}/"
    try:
        with requests.Session() as session:
            session.trust_env = False
            first = session.get(url, stream=True, timeout=5)
            assert first.content == b"{}"
            second = session.get(url, stream=True, timeout=5)
            knowledge._interrupt(first)
            interrupted.set()
            assert second.content == b"{}"
    finally:
        listener.close()


def test_a_reply_that_was_read_is_freed_without_the_cycle_collector(monkeypatch):
    """The reader keeps the replies it may have to wake; its own hook refers to that list."""
    listener = socket.create_server(("127.0.0.1", 0))
    replies = [_head("307 Temporary Redirect", "text/plain", "Location: /next",
                     "Content-Length: 4") + b"gone",
               _head("200 OK", "application/json", "Content-Length: 15") + b'{"text": "ada"}']

    def serve():
        for reply in replies:
            conn, _ = listener.accept()
            with conn:
                asked = b""
                while not asked.endswith(b"\r\n\r\n{}"):
                    asked += conn.recv(65536) or b"\r\n\r\n{}"
                conn.sendall(reply)

    seen: list[weakref.ref] = []
    real = knowledge._bound_redirect

    def watching(response, *args):
        seen.append(weakref.ref(response))
        real(response, *args)

    monkeypatch.setattr(knowledge, "_bound_redirect", watching)
    threading.Thread(target=serve, daemon=True).start()
    url = f"http://127.0.0.1:{listener.getsockname()[1]}"
    before = _readers()
    gc.collect()
    gc.disable()
    try:
        with lookup_notice(lambda text: None):
            assert ask_service(service_url=url, request_payload={}, headers={},
                               timeout=5) == {"text": "ada"}
        assert _ended(before)
        assert len(seen) == 2, "the redirect and the reply"
        assert [ref() for ref in seen] == [None, None]
    finally:
        gc.enable()
        listener.close()


# -- one total deadline: headers, a proxy's tunnel, the TLS handshake (0.45.0) --------------

#: A status line and headers sent a byte at a time: every read gets a byte well inside any
#: socket timeout, so only a total deadline ends it.
SLOW_HEAD = b"HTTP/1.1 200 OK\r\n" + b"X-Pad: 1\r\n" * 40


@NOTICED
def test_headers_sent_a_byte_at_a_time_end_at_the_deadline(monkeypatch, noticed):
    """CodeRabbit on #88: the headers were read where no deadline could reach them."""
    monkeypatch.setattr(knowledge, "MAX_LOOKUP_SECONDS", 0.5)
    before = _readers()
    server = Dripping(b"", SLOW_HEAD)
    try:
        started = time.monotonic()
        with _asking(noticed), pytest.raises(requests.Timeout):
            ask_service(service_url=server.url, request_payload={}, headers={}, timeout=(5, 5))
        assert time.monotonic() - started < 2.5
        assert _ended(before), "the reader is still reading the headers"
        assert server.let_go.wait(2), "the connection was left open"
    finally:
        server.close()


class Tunnel:
    """An HTTP proxy that takes a CONNECT and then answers it with `head` a byte at a
    time, or, with `head` empty, opens the tunnel and says nothing in it (the client's
    TLS handshake waits)."""

    def __init__(self, head: bytes):
        self.head = head
        self.let_go = threading.Event()
        self.asked = 0
        self.listener = socket.create_server(("127.0.0.1", 0))
        self.url = f"http://127.0.0.1:{self.listener.getsockname()[1]}"
        threading.Thread(target=self._serve, daemon=True).start()

    def _serve(self):
        while True:
            try:
                conn, _ = self.listener.accept()
            except OSError:
                return
            with conn:
                self.asked += 1
                try:
                    _read_request(conn)
                    if not self.head:
                        conn.sendall(b"HTTP/1.1 200 Connection established\r\n\r\n")
                        conn.settimeout(10)
                        while conn.recv(65536):  # the handshake, never answered
                            pass
                        self.let_go.set()
                        continue
                    for byte in self.head:
                        time.sleep(EVERY)
                        conn.sendall(bytes([byte]))
                except OSError:
                    self.let_go.set()

    def close(self):
        self.listener.close()


@NOTICED
@pytest.mark.parametrize("head", [SLOW_HEAD, b""], ids=["slow CONNECT answer", "silent tunnel"])
def test_a_lookup_through_a_stalling_https_proxy_ends_at_the_deadline(monkeypatch, noticed, head):
    """CodeRabbit on #88: through an HTTPS proxy the reader could not be woken."""
    monkeypatch.setattr(knowledge, "MAX_LOOKUP_SECONDS", 0.5)
    proxy = Tunnel(head)
    for name in ("NO_PROXY", "no_proxy", "ALL_PROXY", "all_proxy"):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setenv("HTTPS_PROXY", proxy.url)
    monkeypatch.setenv("https_proxy", proxy.url)
    before = _readers()
    try:
        started = time.monotonic()
        with _asking(noticed), pytest.raises(requests.Timeout):
            ask_service(service_url="https://knowledge.example.invalid", request_payload={},
                        headers={}, timeout=(5, 5))
        assert time.monotonic() - started < 2.5
        assert _ended(before), "the reader is still waiting on the proxy"
        assert proxy.let_go.wait(3), "the tunnel was left open"
        assert proxy.asked == 1
    finally:
        proxy.close()


def test_no_wait_is_longer_than_the_time_left():
    assert knowledge._within(30, 2.0) == 2.0
    assert knowledge._within((3, 70), 2.0) == (2.0, 2.0)
    assert knowledge._within((1, 70), 2.0) == (1, 2.0)
    assert knowledge._within(1, 0) == 0.001


def test_nothing_is_sent_once_the_lookup_is_out_of_time(monkeypatch):
    """A 401 that comes back late is not asked again, nor a redirect followed."""
    deadline = knowledge._Deadline(60)
    try:
        deadline.expire()
        with pytest.raises(requests.Timeout):
            knowledge._post("http://127.0.0.1:9/v1/knowledge/answer", {}, {}, 5,
                            deadline=deadline)
    finally:
        deadline.close()


def test_a_lookup_without_a_notice_has_a_total_deadline_too(monkeypatch):
    monkeypatch.setattr(knowledge, "MAX_LOOKUP_SECONDS", 0.5)
    server = Dripping(CASES["a length"][0], b" " * DRIPS)
    try:
        started = time.monotonic()
        with pytest.raises(requests.Timeout):
            ask_service(service_url=server.url, request_payload={}, headers={}, timeout=None)
        assert time.monotonic() - started < 2.5
        assert server.let_go.wait(2)
    finally:
        server.close()


def test_the_timers_of_finished_lookups_do_not_linger():
    body = b'{"text": "ada"}'
    server = Dripping(_head("200 OK", "application/json", f"Content-Length: {len(body)}"), body)
    try:
        before = threading.active_count()
        for _ in range(5):
            assert ask_service(service_url=server.url, request_payload={}, headers={},
                               timeout=5) == {"text": "ada"}
        time.sleep(0.2)
        assert threading.active_count() <= before + 1
    finally:
        server.close()
