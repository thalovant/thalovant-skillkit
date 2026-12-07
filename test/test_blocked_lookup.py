"""A lookup past its deadline lets go of the connection, also while a server is still sending it
a byte at a time. The server here is a thread of this process on the loopback address."""
from __future__ import annotations

import socket
import threading
import time
import zlib

import pytest
import requests

from thalovant_skillkit import knowledge
from thalovant_skillkit.knowledge import ask_service, lookup_notice

#: Longer than the lookup may take, so only the deadline can end the read.
DRIPS, EVERY = 200, 0.05


class Dripping:
    """Answers one request with `head`, then one byte of `drip` at a time, until the caller
    closes the connection."""

    def __init__(self, head: bytes, drip: bytes):
        self.head, self.drip, self.asked = head, drip, 0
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


@pytest.mark.parametrize("timeout", [None, 0.5], ids=["no timeout", "a timeout"])
@pytest.mark.parametrize("case", CASES)
def test_a_lookup_past_its_deadline_lets_go(monkeypatch, case, timeout):
    monkeypatch.setattr(knowledge, "MAX_LOOKUP_SECONDS", 0.5)
    before = _readers()
    server = Dripping(*CASES[case])
    try:
        started = time.monotonic()
        with lookup_notice(lambda text: None), pytest.raises(requests.RequestException):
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
