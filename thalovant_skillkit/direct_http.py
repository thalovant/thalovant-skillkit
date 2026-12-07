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

from . import service_auth

MAX_REPLY_BYTES = 512 * 1024


def _session() -> requests.Session:
    session = requests.Session()
    # No proxy, netrc or certificate bundle from the environment.
    session.trust_env = False
    return session


def post_json(url: str, payload: Any, *, headers: Mapping[str, str] | None = None,
              timeout: float | tuple[float, float] = (3, 70),
              max_bytes: int | None = MAX_REPLY_BYTES,
              accept: Collection[int] = (200,),
              send_token_to: str | None = None) -> Any:
    """The decoded JSON reply of one POST to `url`.

    Raises `ValueError` for a URL that is not plain http or https, a status not in
    `accept` (a redirect is one: it is never followed), a reply over `max_bytes`
    or one that is not JSON, and `requests.RequestException` as `requests` does.
    `timeout` limits each wait, not the whole reply. `max_bytes=None` is the usual
    limit, not no limit.

    `headers` are sent as given, and nothing is added, with one exception: an
    `Authorization` holding the kit's service token is taken out unless `url` is one
    of the platform's services (`service_auth.is_service_url`) or is, character for
    character, `send_token_to`. Name there only a URL fixed in the skill's own code
    for a service known to verify the token, never one from a setting or a request.
    """
    if max_bytes is None:
        max_bytes = MAX_REPLY_BYTES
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
            for chunk in response.iter_content(16384):
                body.extend(chunk)
                if len(body) > max_bytes:
                    raise ValueError("the reply is longer than the limit")
    try:
        return json.loads(bytes(body))
    except RecursionError:
        raise ValueError("the reply is nested too deeply") from None
