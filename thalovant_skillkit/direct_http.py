"""A POST that goes where it says: no proxy from the environment, no redirect, a
bounded reply.

For a request that carries something private to one named service. `service` and
`network` are for the ordinary cases: they honour the environment's proxies and
follow redirects.
"""
from __future__ import annotations

import json
import math
import time
from collections.abc import Collection, Mapping
from typing import Any
from urllib.parse import urlsplit

import requests
from urllib3.response import HTTPResponse

from . import service_auth

MAX_REPLY_BYTES = 512 * 1024
#: The longest one POST may take as a whole, its reply included.
MAX_SECONDS = 90.0


def _session() -> requests.Session:
    session = requests.Session()
    # No proxy, netrc or certificate bundle from the environment.
    session.trust_env = False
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
    sends a byte at a time is given up on (`requests.Timeout`). A reply's bytes
    are looked at as they arrive, so the last wait may run one read `timeout`
    past it. `max_bytes=None` is the usual limit, not no limit, and so is a
    `max_seconds` that is not a positive number.

    `headers` are sent as given, and nothing is added, with one exception: an
    `Authorization` holding the kit's service token is taken out unless `url` is one
    of the platform's services (`service_auth.is_service_url`) or is, character for
    character, `send_token_to`. Name there only a URL fixed in the skill's own code
    for a service known to verify the token, never one from a setting or a request.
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

    def refuse(response: requests.Response, **_: Any) -> None:
        # Before `requests` goes on: it reads a redirect's body whole even when it is
        # told not to follow it.
        if response.is_redirect or response.status_code not in accept:
            response.close()
            raise ValueError(f"the service answered {response.status_code}")

    with _session() as session:
        with session.post(url, json=payload, headers=sent, timeout=timeout, stream=True,
                          allow_redirects=False, hooks={"response": [refuse]}) as response:
            body = bytearray()
            # `read1` returns what one receive gave, so the clock is looked at while a
            # server drips; `iter_content` waits for a whole chunk. urllib3's own reply only.
            raw = response.raw
            read1 = raw.read1 if isinstance(raw, HTTPResponse) and hasattr(raw, "read1") else None
            chunks = None if read1 else response.iter_content(16384)
            while True:
                if time.monotonic() - started > max_seconds:
                    raise requests.Timeout("the service took longer than the limit")
                chunk = read1(16384, decode_content=True) if read1 else next(chunks, b"")
                if not chunk:
                    break
                body.extend(chunk)
                if len(body) > max_bytes:
                    raise ValueError("the reply is longer than the limit")
    try:
        return json.loads(bytes(body))
    except RecursionError:
        raise ValueError("the reply is nested too deeply") from None
