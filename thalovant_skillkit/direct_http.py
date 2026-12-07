"""A POST that goes where it says: no proxy from the environment, no redirect, a
bounded reply.

For a request that carries something private to one named service. `service` and
`network` are for the ordinary cases: they honour the environment's proxies and
follow redirects.
"""
from __future__ import annotations

import json
from collections.abc import Collection, Mapping
from typing import Any
from urllib.parse import urlsplit

import requests

MAX_REPLY_BYTES = 512 * 1024


def _session() -> requests.Session:
    session = requests.Session()
    # No proxy, netrc or certificate bundle from the environment.
    session.trust_env = False
    return session


def post_json(url: str, payload: Any, *, headers: Mapping[str, str] | None = None,
              timeout: float | tuple[float, float] = (3, 70),
              max_bytes: int = MAX_REPLY_BYTES,
              accept: Collection[int] = (200,)) -> Any:
    """The decoded JSON reply of one POST to `url`.

    Raises `ValueError` for a URL that is not plain http or https, a status not in
    `accept` (a redirect is one: it is never followed), a reply over `max_bytes`
    or one that is not JSON, and `requests.RequestException` as `requests` does.
    `timeout` limits each wait, not the whole reply.

    `headers` are sent as given. Nothing is added: the caller decides whether this
    URL may be sent a credential (`service_auth.is_service_url`).
    """
    parts = urlsplit(url)
    if parts.scheme not in ("http", "https") or not parts.hostname or "@" in parts.netloc:
        raise ValueError("not a plain http or https URL")
    with _session() as session:
        with session.post(url, json=payload, headers=dict(headers or {}), timeout=timeout,
                          stream=True, allow_redirects=False) as response:
            if response.status_code not in accept:
                raise ValueError(f"the service answered {response.status_code}")
            body = bytearray()
            for chunk in response.iter_content(16384):
                body.extend(chunk)
                if len(body) > max_bytes:
                    raise ValueError("the reply is longer than the limit")
    try:
        return json.loads(bytes(body))
    except RecursionError:
        raise ValueError("the reply is nested too deeply") from None
