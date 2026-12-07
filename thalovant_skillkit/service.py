"""Talking to the Thalovant services.

Five skills wrote `_request_headers` and each service call repeated the same
timeout-and-retry shape around `requests`. The headers matter operationally:
`X-Request-ID` is what makes one spoken answer findable in the service logs,
and it was missing from whichever skill last copied the function without it.

The runtime group's service token rides along only to the platform's own
in-cluster services: see `service_auth`.
"""
from __future__ import annotations

import logging
import uuid
from typing import Any

import requests

from .service_auth import retry_headers, with_service_token

LOG = logging.getLogger(__name__)

#: The longest reply `post_json` reads unless its caller asks for more.
MAX_REPLY_BYTES = 2 * 1024 * 1024
#: Held here: a test may patch `requests`.
_RESPONSE = requests.Response
_SESSION_POST = requests.Session.post
_SESSION_REQUEST = requests.Session.request
#: What `requests` itself passes over in the body of a redirect.
_UNREADABLE = (requests.exceptions.ContentDecodingError,
               requests.exceptions.ChunkedEncodingError)


class _TooLarge(ValueError):
    pass


def _takes_stream(client: Any) -> bool:
    """Whether the post about to be made is `requests`' own, which takes `stream=True`.

    A skill's own client, its test double and a patched `requests.post` are called exactly as
    before: one without `**kwargs` would refuse the argument.
    """
    post = getattr(client, "post", None)
    return post is requests.api.post or getattr(post, "__func__", None) is _SESSION_POST


def _close(response: Any) -> None:
    if issubclass(type(response), _RESPONSE) and getattr(response, "raw", None) is not None:
        response.close()


def _redirect_hooks(client: Any, max_bytes: int) -> dict[str, list] | None:
    """Response hooks that bound the body of a redirect, or None for a client that gets no
    new argument.

    `requests` reads such a body whole, `stream=True` or not, before it follows. A hook runs
    before that. Hooks given to one request replace the session's, so those are kept.
    """
    if getattr(client, "post", None) is requests.api.post:
        plain, own = requests.Session.request is _SESSION_REQUEST, []
    else:
        plain = getattr(getattr(client, "request", None), "__func__", None) is _SESSION_REQUEST
        hooks = getattr(client, "hooks", None)
        own = (hooks.get("response") or []) if isinstance(hooks, dict) else []
    if not plain:
        return None

    def bound(response: Any, **_: Any) -> None:
        if not (issubclass(type(response), _RESPONSE) and getattr(response, "raw", None)
                is not None and response.is_redirect):
            return
        body = bytearray()
        try:
            for chunk in response.iter_content(chunk_size=64 * 1024):
                body += chunk
                if len(body) > max_bytes:
                    response.close()
                    raise _TooLarge(f"the reply is longer than {max_bytes} bytes")
        except _UNREADABLE:
            response.raw.close()  # `requests` follows such a redirect: leave the rest unread
        # Left on the response for the hooks that follow, as `requests` would have.
        response._content, response._content_consumed = bytes(body), True

    return {"response": [bound, *([own] if callable(own) else own)]}


def _send(client: Any, url: str, payload: dict, timeout: float,
          headers: dict[str, str] | None, max_bytes: int):
    options: dict[str, Any] = {}
    if _takes_stream(client):
        options["stream"] = True
        hooks = _redirect_hooks(client, max_bytes)
        if hooks is not None:
            options["hooks"] = hooks
    return client.post(url, json=payload, timeout=timeout, headers=headers, **options)


def _take_body(response: Any, max_bytes: int) -> None:
    """Read a good reply from a connection, up to `max_bytes`, and leave it on the response.

    `response.json()` then decodes it as it always did. A reply `requests` did not make from a
    connection (a test double) is left alone.
    """
    if not (issubclass(type(response), _RESPONSE) and getattr(response, "raw", None) is not None):
        return
    if getattr(response, "_content_consumed", False) or (response.status_code or 0) >= 400:
        return
    body = bytearray()
    try:
        for chunk in response.iter_content(chunk_size=64 * 1024):
            body += chunk
            if len(body) > max_bytes:
                raise _TooLarge(f"the reply is longer than {max_bytes} bytes")
    finally:
        response.close()
    response._content, response._content_consumed = bytes(body), True


def request_headers(skill_name: str, skill_version: str, user_agent: str, *,
                    url: str | None = None) -> dict[str, str]:
    """Identify the skill and give this call an id the service logs can be
    searched by.

    With ``url``, the headers also carry the runtime group's service token
    when ``url`` is one of the platform's in-cluster services and the runtime
    has a token (`service_auth.with_service_token`); for any other URL, or
    without ``url``, they carry no credential. Pass the URL the request goes
    to, not a base URL kept for later.
    """
    headers = {
        "User-Agent": user_agent,
        "X-Request-ID": f"{skill_name}-{uuid.uuid4().hex}",
        "X-Thalovant-Skill": skill_name,
        "X-Thalovant-Skill-Version": skill_version,
    }
    return with_service_token(url, headers) if url is not None else headers


def post_json(
    url: str,
    payload: dict,
    *,
    headers: dict[str, str] | None = None,
    timeout: float = 2.4,
    attempts: int = 2,
    client: Any = requests,
    max_bytes: int | None = MAX_REPLY_BYTES,
) -> dict | None:
    """POST and return the decoded body, or None if the service did not answer.

    None rather than an exception, because every caller is inside a spoken
    reply: a skill that raises here says nothing at all, and a skill that says
    "I could not reach the service" is the honest outcome. The caller decides
    what to say; this only decides that there is nothing to say it about.

    The service token is added for the platform's in-cluster services and
    removed for any other URL (`service_auth.with_service_token`). A 401 from
    a service makes one more request if the token file now holds a different
    token; it does not count as an attempt.

    A reply longer than ``max_bytes`` (2 MiB unless the caller asks for more) is
    refused, and not asked for again: it answers None. ``max_bytes=None`` is
    the usual limit, not no limit. With `requests` and a `requests.Session`
    it holds only while nothing else reads the body first: not if the session's
    own response hook reads `content`, nor if a session class's `request` reads
    it or passes ``stream=False``. Another ``client`` reads as it likes.
    """
    if max_bytes is None:
        max_bytes = MAX_REPLY_BYTES
    headers = with_service_token(url, headers)
    reauthorized = False
    for attempt in range(max(1, attempts)):
        try:
            response = _send(client, url, payload, timeout, headers, max_bytes)
            status = getattr(response, "status_code", None)
            fresh = None if reauthorized else retry_headers(url, headers, status)
            if fresh is not None:
                reauthorized, headers = True, fresh
                _close(response)
                response = _send(client, url, payload, timeout, headers, max_bytes)
            _take_body(response, max_bytes)
        except _TooLarge as failure:
            LOG.warning("POST %s refused: %s", url, failure)
            return None
        except Exception as failure:  # noqa: BLE001 - the caller speaks, not raises
            # The connection failed; another attempt may not. Logged rather
            # than dropped: returning None tells the caller nothing about why,
            # and "the skill went quiet" is the hardest thing to debug from a
            # transcript.
            LOG.debug("POST %s failed (attempt %d): %s", url, attempt + 1, failure)
            continue
        status = getattr(response, "status_code", None)
        # A 4xx is the service saying the request itself is wrong, and asking
        # again with the same body gets the same answer -- while the person is
        # waiting for a spoken reply. Only retry what a retry can fix.
        if isinstance(status, int) and 400 <= status < 500:
            _close(response)
            return None
        try:
            response.raise_for_status()
            return response.json()
        except Exception as failure:  # noqa: BLE001
            _close(response)
            LOG.debug("POST %s returned an unusable response (attempt %d): %s",
                      url, attempt + 1, failure)
            if attempt == max(1, attempts) - 1:
                return None
    return None
