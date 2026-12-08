"""A POST that goes where it says: no proxy from the environment, no redirect, a
bounded reply, and a bounded time.

For a request that carries something private to one named service. `service` and
`network` are for the ordinary cases: they honour the environment's proxies and
follow redirects.
"""
from __future__ import annotations

import json
import math
import socket
import threading
import time
from collections.abc import Collection, Mapping
from typing import Any
from urllib.parse import urlsplit

import requests
import urllib3.exceptions
from requests.adapters import HTTPAdapter
from urllib3.connection import HTTPConnection, HTTPSConnection
from urllib3.connectionpool import HTTPConnectionPool, HTTPSConnectionPool
from urllib3.response import HTTPResponse

from . import service_auth

MAX_REPLY_BYTES = 512 * 1024
#: The longest one POST may take as a whole, its reply included.
MAX_SECONDS = 90.0


class _Deadline:
    """Shuts the request's sockets when its time is up, so no wait outlasts it: a
    socket timeout starts again with every byte, and the status line and headers are
    read where nothing here can look at a clock."""

    def __init__(self, seconds: float):
        self._lock = threading.Lock()
        self._sockets: list[socket.socket] = []
        self.expired = False
        self._timer = threading.Timer(seconds, self._expire)
        self._timer.daemon = True
        self._timer.start()

    def watch(self, sock: Any) -> None:
        if not isinstance(sock, socket.socket):
            return
        with self._lock:
            self._sockets.append(sock)
            expired = self.expired
        if expired:
            _shut(sock)

    def _expire(self) -> None:
        with self._lock:
            self.expired = True
            sockets = list(self._sockets)
        for sock in sockets:
            _shut(sock)

    def cancel(self) -> None:
        self._timer.cancel()


def _shut(sock: socket.socket) -> None:
    try:
        # The plain socket's own: a TLS socket's would also drop its state under a
        # reader in another thread.
        socket.socket.shutdown(sock, socket.SHUT_RDWR)
    except OSError:
        pass


def _adapter(deadline: _Deadline) -> HTTPAdapter:
    """An adapter whose connections are handed to `deadline` as soon as they exist."""

    class Plain(HTTPConnection):
        def connect(self) -> None:
            super().connect()
            deadline.watch(self.sock)

    class Secure(HTTPSConnection):
        def connect(self) -> None:
            super().connect()
            deadline.watch(self.sock)

    class PlainPool(HTTPConnectionPool):
        ConnectionCls = Plain

    class SecurePool(HTTPSConnectionPool):
        ConnectionCls = Secure

    class Adapter(HTTPAdapter):
        def init_poolmanager(self, *args: Any, **kwargs: Any) -> None:
            super().init_poolmanager(*args, **kwargs)
            self.poolmanager.pool_classes_by_scheme = {"http": PlainPool, "https": SecurePool}

    return Adapter(max_retries=0)


def _session(deadline: _Deadline | None = None) -> requests.Session:
    session = requests.Session()
    # No proxy, netrc or certificate bundle from the environment.
    session.trust_env = False
    if deadline is not None:
        adapter = _adapter(deadline)
        session.mount("http://", adapter)
        session.mount("https://", adapter)
    return session


def post_json(url: str, payload: Any, *, headers: Mapping[str, str] | None = None,
              timeout: float | tuple[float, float] = (3, 70),
              max_bytes: int | None = MAX_REPLY_BYTES,
              accept: Collection[int] = (200,),
              send_token_to: str | None = None,
              max_seconds: float = MAX_SECONDS) -> Any:
    """The decoded JSON reply of one POST to `url`.

    Raises `ValueError` for a URL that is not plain http or https, a status not in
    `accept` (a redirect is one: it is never followed), a reply over `max_bytes`
    or one that is not JSON, and `requests.RequestException` as `requests` does.
    `timeout` limits each wait; `max_seconds` the whole request, so a server that
    sends a byte at a time, in its headers or its body, is given up on
    (`requests.Timeout`): when the time is up the connection is shut. It cannot cut
    short what comes before the connection is watched: finding the host's address,
    opening the connection (to each address tried) and, for https, the TLS
    handshake. Only `timeout`'s connect part bounds the last two, so a server that
    drips its handshake holds the request that long, past `max_seconds` if it is
    shorter. `max_bytes=None` is the usual limit, not no limit, and so is a
    `max_seconds` that is not a positive number.

    The reply is asked for, and taken, uncompressed (`Accept-Encoding: identity`):
    a reply with another `Content-Encoding` is refused before its body is read, as
    compressed data can take any time to give a byte, or give many from a few.

    `headers` are sent as given, with two exceptions: `Accept-Encoding` is
    `identity`, and an `Authorization` holding the kit's service token is taken out
    unless `url` is one of the platform's services (`service_auth.is_service_url`)
    or is, character for character, `send_token_to`. Name there only a URL fixed in
    the skill's own code for a service known to verify the token, never one from a
    setting or a request.
    """
    if max_bytes is None:
        max_bytes = MAX_REPLY_BYTES
    if (isinstance(max_seconds, bool) or not isinstance(max_seconds, (int, float))
            or not math.isfinite(max_seconds) or max_seconds <= 0):
        max_seconds = MAX_SECONDS
    started = time.monotonic()
    if not isinstance(url, str):
        raise ValueError("not a plain http or https URL")
    parts = urlsplit(url)
    if parts.scheme not in ("http", "https") or not parts.hostname or "@" in parts.netloc:
        raise ValueError("not a plain http or https URL")
    sent = dict(headers or {})
    if url != send_token_to and not service_auth.is_service_url(url):
        sent = service_auth.with_service_token(url, sent)  # takes out only the kit's token
    for name in [name for name in sent if str(name).strip().lower() == "accept-encoding"]:
        del sent[name]
    sent["Accept-Encoding"] = "identity"

    def refuse(response: requests.Response, **_: Any) -> None:
        # Before `requests` goes on: it reads a redirect's body whole even when it is
        # told not to follow it.
        if response.is_redirect or response.status_code not in accept:
            response.close()
            raise ValueError(f"the service answered {response.status_code}")
        encoding = response.headers.get("Content-Encoding", "").strip().lower()
        if encoding not in ("", "identity"):
            response.close()
            raise ValueError("the service sent a compressed reply")

    deadline = _Deadline(max(0.0, max_seconds - (time.monotonic() - started)))
    try:
        body = _post(url, payload, sent, timeout, refuse, deadline, started, max_seconds,
                     max_bytes)
    except (requests.RequestException, urllib3.exceptions.HTTPError, OSError) as error:
        if deadline.expired:
            raise requests.Timeout("the service took longer than the limit") from None
        if isinstance(error, requests.RequestException):
            raise
        raise _requests_error(error) from error
    finally:
        deadline.cancel()
    if deadline.expired:  # a shut connection can look like a reply that ended
        raise requests.Timeout("the service took longer than the limit")
    try:
        return json.loads(bytes(body))
    except RecursionError:
        raise ValueError("the reply is nested too deeply") from None


def _post(url: str, payload: Any, sent: dict, timeout: Any, refuse: Any,
          deadline: _Deadline, started: float, max_seconds: float,
          max_bytes: int) -> bytearray:
    with _session(deadline) as session:
        with session.post(url, json=payload, headers=sent, timeout=timeout, stream=True,
                          allow_redirects=False, hooks={"response": [refuse]}) as response:
            body = bytearray()
            # `read1` returns what one receive gave, so the clock is looked at while a
            # server drips; `iter_content` waits for a whole chunk. urllib3's own reply only.
            raw = response.raw
            read1 = raw.read1 if isinstance(raw, HTTPResponse) and hasattr(raw, "read1") else None
            chunks = None if read1 else response.iter_content(16384)
            while True:
                if deadline.expired or time.monotonic() - started > max_seconds:
                    raise requests.Timeout("the service took longer than the limit")
                chunk = read1(16384, decode_content=False) if read1 else next(chunks, b"")
                if not chunk:
                    break
                body.extend(chunk)
                if len(body) > max_bytes:
                    raise ValueError("the reply is longer than the limit")
    return body


def _requests_error(error: BaseException) -> requests.RequestException:
    """What `requests` itself would raise for an error urllib3 raised while reading."""
    if isinstance(error, urllib3.exceptions.ReadTimeoutError):
        return requests.exceptions.ReadTimeout(str(error))
    if isinstance(error, urllib3.exceptions.SSLError):
        return requests.exceptions.SSLError(str(error))
    if isinstance(error, urllib3.exceptions.ProtocolError):
        return requests.exceptions.ChunkedEncodingError(str(error))
    return requests.ConnectionError(str(error))
