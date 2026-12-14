"""Client for the Thalovant knowledge service.

This was vendored byte-identically into learning-lounge, safety-guide and
source-scout -- 210 lines, three copies, kept in step by a convention written
in its own docstring ("edit the canonical copy and mirror it verbatim") and by
a platform contracts gate that does not exist in the platform repository.

It lives here now, so the three skills import it instead of carrying it. Same
code; anything skill-specific still belongs in the caller, passed as an
argument, never in this module.
"""

from __future__ import annotations

import contextlib
import contextvars
import json
import logging
import queue
import socket
import threading
import time
from collections.abc import Callable, Iterator
from dataclasses import dataclass, field
from pathlib import Path
from typing import TypeVar

import requests
from requests.adapters import HTTPAdapter
from urllib3.connection import HTTPConnection, HTTPSConnection
from urllib3.connectionpool import HTTPConnectionPool, HTTPSConnectionPool
from urllib3.poolmanager import ProxyManager

from .locale import SkillResources
from .safety import speakable
from .service import request_headers as request_headers
from .service_auth import retry_headers, with_service_token

AI_AUGMENTATION_DEFAULT = "auto"
SUPPORTED_AUDIENCE_AGE_BOUNDARIES = (13, 16, 18, 21)
SUPPORTED_AUDIENCE_AGE_BOUNDARY_STRINGS = tuple(
    str(boundary) for boundary in SUPPORTED_AUDIENCE_AGE_BOUNDARIES
)

# Outcome of the service-side age policy for one request.
POLICY_NONE = ""
POLICY_BLOCKED = "blocked"
POLICY_UNAVAILABLE = "unavailable"
# The service found nothing for this question while working normally. Distinct
# from POLICY_UNAVAILABLE because the visitor is told a different thing: not
# knowing is honest, claiming the hub cannot reach its own service is not.
POLICY_NO_ANSWER = "no_answer"


def normalize_ai_augmentation(value) -> str:
    if isinstance(value, bool):
        return "on" if value else "off"
    text = str(value or "").strip().casefold()
    if text in ("on", "true", "yes", "enabled", "enable", "force", "forced", "always"):
        return "on"
    if text in ("off", "false", "no", "disabled", "disable", "source", "sources",
                "source-only", "source_only", "none"):
        return "off"
    return AI_AUGMENTATION_DEFAULT


def parse_age_policy(configured) -> dict | None:
    """Validate a skill-settings age policy into a request payload.

    Returns None for an absent or disabled policy. Raises ValueError for an
    enabled policy that cannot be trusted, so a protected hub fails closed
    rather than asking the service for an unrestricted answer.
    """
    if configured is None:
        return None
    if not isinstance(configured, dict):
        raise ValueError("age_policy must be an object")  # noqa: TRY004 - a protected hub must fail closed
    enabled = configured.get("enabled", False)
    if not isinstance(enabled, bool):
        raise ValueError("age_policy.enabled must be a boolean")  # noqa: TRY004
    if not enabled:
        return None
    audience_under_age = configured.get("audience_under_age", 13)
    if (
        isinstance(audience_under_age, str)
        and audience_under_age in SUPPORTED_AUDIENCE_AGE_BOUNDARY_STRINGS
    ):
        audience_under_age = int(audience_under_age)
    if not isinstance(audience_under_age, int) or isinstance(audience_under_age, bool):
        raise ValueError("age_policy.audience_under_age must be 13, 16, 18, or 21")  # noqa: TRY004
    if audience_under_age not in SUPPORTED_AUDIENCE_AGE_BOUNDARIES:
        raise ValueError("age_policy.audience_under_age must be 13, 16, 18, or 21")
    return {
        "enabled": True,
        "audience_under_age": audience_under_age,
    }




PROVENANCE_SKILL = "skill"
PROVENANCE_SOURCE = "source"
PROVENANCE_LLM_AUGMENTED = "llm-augmented"


@dataclass(frozen=True)
class KnowledgeReply:
    """What the knowledge service said, and who wrote it: ``augmented`` is the
    service's own flag that a language model wrote the text from the evidence
    it cites, rather than quoting a source."""

    answer: str | None
    policy: str
    augmented: bool = False

    @property
    def provenance(self) -> str | None:
        if not self.answer:
            return None
        return PROVENANCE_LLM_AUGMENTED if self.augmented else PROVENANCE_SOURCE


def knowledge_answer(
    *,
    service_url: str,
    prompt: str,
    lang: str,
    mode: str,
    max_sources: int,
    augmentation: str,
    age_policy_setting,
    headers: dict[str, str],
    timeout: float,
    logger=None,
) -> tuple[str | None, str]:
    """Ask the knowledge service; see knowledge_reply for who wrote the answer."""
    reply = knowledge_reply(
        service_url=service_url,
        prompt=prompt,
        lang=lang,
        mode=mode,
        max_sources=max_sources,
        augmentation=augmentation,
        age_policy_setting=age_policy_setting,
        headers=headers,
        timeout=timeout,
        logger=logger,
    )
    return reply.answer, reply.policy


def knowledge_reply(
    *,
    service_url: str,
    prompt: str,
    lang: str,
    mode: str,
    max_sources: int,
    augmentation: str,
    age_policy_setting,
    headers: dict[str, str],
    timeout: float,
    logger=None,
) -> KnowledgeReply:
    """Ask the knowledge service and classify the age-policy outcome.

    Returns KnowledgeReply(answer, policy, augmented). POLICY_BLOCKED means the
    hub policy rated the content too mature; that reply is the policy speaking,
    so callers deliver it instead of substituting packaged content.
    POLICY_UNAVAILABLE means the age policy could not be evaluated, including
    invalid settings or an unavailable classifier. Callers report unavailability
    without repeating blocked-content wording. Both outcomes suppress packaged
    fallbacks.
    """
    if not service_url or not prompt:
        return KnowledgeReply(None, POLICY_NONE)
    try:
        age_policy = parse_age_policy(age_policy_setting)
    except ValueError as error:
        if logger is not None:
            logger.warning("Ignoring invalid age_policy setting: %s", error)
        return KnowledgeReply(None, POLICY_UNAVAILABLE)
    request_payload = {
        "prompt": prompt,
        "lang": lang,
        "mode": mode,
        "max_sources": max(1, int(max_sources)),
        "augmentation": augmentation,
    }
    if age_policy is not None:
        request_payload["age_policy"] = age_policy
    try:
        payload = ask_service(
            service_url=service_url, request_payload=request_payload, headers=headers,
            timeout=timeout, lang=lang)
    except requests.HTTPError as error:
        status = getattr(error.response, "status_code", None)
        if status == 404:
            if logger is not None:
                logger.info("Knowledge service had no answer for this question")
            return KnowledgeReply(None, POLICY_NO_ANSWER)
        if logger is not None:
            logger.warning("Knowledge service request failed: %s", error)
        return KnowledgeReply(None, POLICY_NONE)
    except (requests.RequestException, ValueError) as error:
        if logger is not None:
            logger.warning("Knowledge service request failed: %s", error)
        return KnowledgeReply(None, POLICY_NONE)
    payload = payload or {}
    answer = str(payload.get("text") or "").strip()
    augmented = bool(payload.get("augmented"))
    result = payload.get("age_policy")
    if not isinstance(result, dict) or not result.get("filtered"):
        return KnowledgeReply(answer or None, POLICY_NONE, augmented)
    # The service fails closed when its classifier is unreachable, using the
    # same wording as a genuine ruling. That is an outage, not a ruling.
    if str(result.get("reason") or "") == "classifier_unavailable":
        if logger is not None:
            logger.warning("Knowledge age classifier unavailable; reporting an outage")
        return KnowledgeReply(None, POLICY_UNAVAILABLE)
    return KnowledgeReply(answer or None, POLICY_BLOCKED, augmented)


# -- telling the visitor where the answer comes from, while it is written ---------------
#
# A slow answer leaves the chat blank, or a voice device silent, for seconds. Most of
# them are spent after the service has chosen its source: translating the answer and
# having the model write it. The service says which source that is, before it starts
# (`Accept: application/x-ndjson`, see its README), and when the answer is still not
# there NOTICE_DELAY later the visitor is told "From Wikipedia…". An answer that follows
# at once says nothing first: a notice that arrives with the answer is only noise. One
# that comes from the cache or needs no provider never announces a source at all.
#
# The notice belongs to the turn, not to a call. A skill opens it where it has the
# message to answer, and every call to the service under it (`knowledge_reply`, or a
# skill's own request through `ask_service`) uses it, so the skills behave alike. The
# source is named once, up front; an answer that cites its sources can ask the notice
# which it already named, and not say them again at its end.

#: How long a service that does not say whether a slow step follows (an older one) is
#: given to answer once its source is known, before the visitor is told.
NOTICE_DELAY = 0.5
#: How long nothing at all may come back before the visitor is told the lookup is
#: running. Before the source is known there is nothing true to name, so the line says
#: no more than that.
WORKING_DELAY = 1.2
NDJSON = "application/x-ndjson"
# Not the matching tree (locale/): every folder there must declare a matching rule.
_NOTICE_RESOURCES = SkillResources(Path(__file__).parent / "shared_dialog")
#: Provider ids the service answers with, as the visitor knows them. These are proper
#: nouns, the same in every language.
PROVIDER_NAMES = {
    "wikipedia": "Wikipedia",
    "wikidata": "Wikidata",
    "wikihow": "wikiHow",
    "duckduckgo": "DuckDuckGo",
    "web-search": "DuckDuckGo",
    "wolfram": "WolframAlpha",
    "wolframalpha": "WolframAlpha",
    "openalex": "OpenAlex",
    "crossref": "Crossref",
    "arxiv": "arXiv",
    "pubmed": "PubMed",
    "semantic-scholar": "Semantic Scholar",
}
#: The service says "web-search" for DuckDuckGo's HTML fallback.
_SAME_SOURCE = {"web-search": "duckduckgo", "wolframalpha": "wolfram"}

#: The longest name said for a provider id the kit does not know.
MAX_PROVIDER_NAME = 60

T = TypeVar("T")
_LOG = logging.getLogger(__name__)


def provider_name(provider: str) -> str:
    """The name a visitor knows a provider id by; "" when there are no words in it.

    An id the kit does not know comes from the service's stream and is said aloud, so it is
    cleaned as any outside words are (`safety.speakable`): a skill's notice callback may send
    it where a tag would be read as markup.
    """
    key = provider.casefold()
    if key in PROVIDER_NAMES:
        return PROVIDER_NAMES[key]
    words = speakable(key.replace("_", "-"), MAX_PROVIDER_NAME)
    name = " ".join(part.capitalize() for part in words.split("-") if part)
    # Held to the longest name again: a capital can be longer than its small letter.
    return speakable(name, MAX_PROVIDER_NAME)


@dataclass
class LookupNotice:
    """One turn's notice: how to say it, and what it said."""

    speak: Callable[[str], None]
    #: Provider ids the notice named; empty until it has been said.
    named: frozenset[str] = field(default_factory=frozenset)
    #: Whether the turn already said the lookup is running.
    working: bool = False

    def names(self, provider: str) -> bool:
        """Whether the notice already told the visitor about this provider."""
        key = provider.casefold()
        return _SAME_SOURCE.get(key, key) in self.named


_CURRENT: contextvars.ContextVar[LookupNotice | None] = contextvars.ContextVar(
    "thalovant_lookup_notice", default=None)


@contextlib.contextmanager
def lookup_notice(speak: Callable[[str], None]) -> Iterator[LookupNotice]:
    """Open this turn's notice; `speak(text)` says one line to the visitor."""
    notice = LookupNotice(speak)
    token = _CURRENT.set(notice)
    try:
        yield notice
    finally:
        _CURRENT.reset(token)


def current_notice() -> LookupNotice | None:
    """The notice open for this turn, if any."""
    return _CURRENT.get()


def notice_text(lang: str | None, provider: str) -> str:
    """The localized line naming one source: "From Wikipedia…"."""
    return _NOTICE_RESOURCES.dialog("knowledge.notice", lang, {"source": provider_name(provider)})


def working_text(lang: str | None) -> str:
    """The localized line for a lookup that has not yet found its source: "Looking it up…"."""
    return _NOTICE_RESOURCES.dialog("knowledge.working", lang)


def run_noticing(work: Callable[[], T], *, lang: str | None = None, mode: str = "",
                 delay: float | None = None) -> T:
    """Deprecated: runs `work` and says nothing.

    0.26.0 guessed which sources a question was put to and listed them, which named
    sources that did not answer. The source is now announced by the service itself;
    a skill with its own request calls `ask_service`. Kept so a skill written for
    0.26.0 still imports and answers.
    """
    return work()


#: One reply of the knowledge service, at most, and how long a streamed one may take in all.
MAX_REPLY_BYTES = 2 * 1024 * 1024
MAX_LOOKUP_SECONDS = 60.0
#: Held here: a test may patch `requests`.
_RESPONSE = requests.Response
_SESSION_REQUEST = requests.Session.request
#: What `requests` itself passes over in the body of a redirect.
_UNREADABLE = (requests.exceptions.ContentDecodingError,
               requests.exceptions.ChunkedEncodingError)


def _from_requests(response) -> bool:
    """Whether `requests` made this reply from a connection. A skill's test double is read as
    it always was: a `Mock` has every method, `iter_content` among them, and a `Response`
    built by hand has no connection to read."""
    return issubclass(type(response), _RESPONSE) and getattr(response, "raw", None) is not None


def _chunks(response, size: int, stop: threading.Event | None = None) -> Iterator[bytes]:
    total = 0
    for chunk in response.iter_content(chunk_size=size):
        if stop is not None and stop.is_set():  # nobody is waiting any more
            return
        total += len(chunk)
        if total > MAX_REPLY_BYTES:
            raise ValueError("the knowledge service's reply is too large")
        yield chunk


def _reply_json(response, stop: threading.Event | None = None) -> object:
    if not _from_requests(response):
        return response.json()
    return json.loads(b"".join(_chunks(response, 64 * 1024, stop)))


def _reply_lines(response, stop: threading.Event | None = None) -> Iterator[str]:
    """`iter_lines`, with the whole reply bounded: a line without an end grew without one."""
    if not _from_requests(response):
        yield from response.iter_lines(decode_unicode=True)
        return
    pending = b""
    for chunk in _chunks(response, 512, stop):
        *lines, pending = (pending + chunk).split(b"\n")
        for line in lines:
            yield line.rstrip(b"\r").decode("utf-8")
    if pending:
        yield pending.decode("utf-8")


def _longest(timeout: object) -> float:
    """How long a streamed lookup may take: MAX_LOOKUP_SECONDS, or a longer number the caller
    gave, up to an hour. `requests` also takes None, a pair or text as a timeout."""
    if isinstance(timeout, int | float) and timeout > MAX_LOOKUP_SECONDS:
        return min(timeout, 3600.0)
    return MAX_LOOKUP_SECONDS


def _transport_timeout(timeout: object) -> object:
    """The caller's `timeout` with no part of it left unbounded, for `requests` itself.

    With None, a service that stopped sending held the socket, and with a notice open the thread
    reading it, for as long as it liked: only the socket's own timeout ends a blocked read. A
    missing part is MAX_LOOKUP_SECONDS, the longest a lookup with a notice takes; anything else
    is passed on as it was given.
    """
    if timeout is None:
        return MAX_LOOKUP_SECONDS
    if isinstance(timeout, tuple) and None in timeout:
        return tuple(MAX_LOOKUP_SECONDS if part is None else part for part in timeout)
    return timeout


class _Deadline:
    """The one total time a lookup has: connecting, a proxy's tunnel, the TLS handshake,
    the status line and headers, and the body.

    Every connection the lookup opens is handed over as soon as its socket exists, as a
    duplicate of it. When the time is up the duplicates are shut down, which ends the
    TCP connection under every layer at once (a TLS socket, TLS inside a proxy's TLS), so
    a read blocked anywhere returns, whoever is reading. A socket timeout cannot do this:
    it starts again with every byte. Looking up the host's address is the one wait it
    cannot cut short; the connect itself is bounded by the time left.
    """

    def __init__(self, seconds: float):
        self._at = time.monotonic() + seconds
        self._lock = threading.Lock()
        self._sockets: list[socket.socket] = []
        self._closed = False
        self._session: requests.Session | None = None
        #: Set once the time is up: a reader stops and no redirect or retry is sent.
        self.stopped = threading.Event()
        self._timer = threading.Timer(seconds, self.expire)
        self._timer.daemon = True
        self._timer.start()

    @property
    def expired(self) -> bool:
        return self.stopped.is_set()

    def left(self) -> float:
        return max(0.0, self._at - time.monotonic())

    def watch(self, sock: socket.socket) -> None:
        try:
            twin = sock.dup()
        except (OSError, AttributeError):
            return
        with self._lock:
            if self._closed:
                twin.close()
                return
            self._sockets.append(twin)
        if self.expired:
            _shut(twin)

    def expire(self) -> None:
        self.stopped.set()
        with self._lock:
            sockets = list(self._sockets)
        for sock in sockets:
            _shut(sock)

    def session(self) -> requests.Session:
        if self._session is None:
            self._session = _watched_session(self)
        return self._session

    def close(self) -> None:
        """The lookup is over: no timer, and the duplicates and the session are closed."""
        self._timer.cancel()
        with self._lock:
            self._closed = True
            sockets, self._sockets = self._sockets, []
            session, self._session = self._session, None
        for sock in sockets:
            with contextlib.suppress(OSError):
                sock.close()
        if session is not None:
            with contextlib.suppress(Exception):
                session.close()


def _shut(sock: socket.socket) -> None:
    with contextlib.suppress(OSError):
        sock.shutdown(socket.SHUT_RDWR)


def _watched_session(deadline: _Deadline) -> requests.Session:
    """A session whose every connection, direct or through a proxy, is handed to `deadline`
    as soon as its socket is made: before a proxy's tunnel and before the TLS handshake."""

    class Plain(HTTPConnection):
        def _new_conn(self):
            sock = super()._new_conn()
            deadline.watch(sock)
            return sock

    class Secure(HTTPSConnection):
        def _new_conn(self):
            sock = super()._new_conn()
            deadline.watch(sock)
            return sock

    class PlainPool(HTTPConnectionPool):
        ConnectionCls = Plain

    class SecurePool(HTTPSConnectionPool):
        ConnectionCls = Secure

    pools = {"http": PlainPool, "https": SecurePool}

    class Adapter(HTTPAdapter):
        def init_poolmanager(self, *args, **kwargs) -> None:
            super().init_poolmanager(*args, **kwargs)
            self.poolmanager.pool_classes_by_scheme = pools

        def proxy_manager_for(self, proxy, **proxy_kwargs):
            known = proxy in self.proxy_manager
            manager = super().proxy_manager_for(proxy, **proxy_kwargs)
            # A SOCKS proxy has pools of its own; it keeps them, and the socket timeout.
            if not known and type(manager) is ProxyManager:
                manager.pool_classes_by_scheme = pools
            return manager

    session = requests.Session()
    adapter = Adapter()
    session.mount("http://", adapter)
    session.mount("https://", adapter)
    return session


def _within(timeout: object, left: float) -> object:
    """`timeout` with no part longer than the `left` seconds of the lookup."""
    left = max(left, 0.001)
    if isinstance(timeout, int | float) and not isinstance(timeout, bool):
        return min(timeout, left)
    if isinstance(timeout, tuple):
        return tuple(min(part, left) if isinstance(part, int | float) else part
                     for part in timeout)
    return timeout


def _real_requests() -> bool:
    """Whether the post about to be made is `requests`' own: a skill's test may patch
    `requests.post` or `Session.request`, and is then called as it always was."""
    return requests.post is requests.api.post and requests.Session.request is _SESSION_REQUEST


def _keep_error_body(response) -> None:
    """Read a refusal's body, bounded, before the reply is closed: a caller may read it."""
    if _from_requests(response) and (response.status_code or 0) >= 400:
        try:
            body = b"".join(_chunks(response, 64 * 1024))
        except (ValueError, OSError, requests.RequestException):
            body = b""
        response._content = body


def ask_service(*, service_url: str, request_payload: dict, headers: dict[str, str],
                timeout: float, lang: str | None = None) -> dict:
    """Post one question to the knowledge service and return its response document.

    Raises what `requests` raises, as the plain call does: `HTTPError` for a status
    (404 means no answer), another `RequestException` for a connection, `ValueError`
    for a body that is not JSON or not a JSON object.

    With a notice open the call asks to hear the source first, and tells the visitor
    what is happening instead of leaving the chat blank:

    - the service announces its source and says a slow step follows (`pending`): "From
      Wikipedia…", at once;
    - it announces one and says nothing follows: nothing, the answer is on its way;
    - it announces one without saying (an older service): "From Wikipedia…" if the
      answer is not there NOTICE_DELAY later;
    - nothing at all has come back after WORKING_DELAY: "Looking it up…", which names
      nothing because nothing is known yet.

    Without a notice, or from a service that does not stream, this is the plain
    request it always was.

    The caller's `headers` gain the runtime group's service token when
    `service_url` is the platform's knowledge service, and lose one this kit
    set for any other URL (`service_auth.with_service_token`). A 401 is asked
    once more only if the token file now holds a different token.
    """
    url = f"{service_url.rstrip('/')}/v1/knowledge/answer"
    headers = with_service_token(url, headers)
    notice = _CURRENT.get()
    deadline = _Deadline(_longest(timeout))
    if notice is None:
        try:
            response = _post(url, request_payload, headers, timeout, stop=deadline.stopped,
                             deadline=deadline, stream=True)
            try:
                _keep_error_body(response)
                response.raise_for_status()
                return _document(_reply_json(response, deadline.stopped))
            finally:
                if _from_requests(response):
                    response.close()
        except requests.HTTPError:
            raise
        except Exception as error:
            if deadline.expired and not isinstance(error, requests.Timeout):
                # The connection was shut under the read: say what happened.
                raise requests.Timeout("the knowledge service took too long") from error
            raise
        finally:
            deadline.close()
    events: queue.Queue = queue.Queue()
    # One flag for "nobody waits any more", whether the caller gave up first or the
    # deadline's timer did: a redirect read as the timer fires is then never followed.
    stop = deadline.stopped
    held: list = []  # the replies being read, for waking a read that nobody waits for
    worker = threading.Thread(
        target=contextvars.copy_context().run,
        args=(_read_into, events, url, request_payload,
              {**headers, "Accept": f"{NDJSON}, application/json"}, timeout, stop, held,
              deadline),
        name="knowledge-stream", daemon=True)
    worker.start()
    answered = False
    try:
        answer = _wait_and_tell(events, notice, lang, _longest(timeout))
        answered = True
        return answer
    finally:
        stop.set()
        if not answered and worker.is_alive():
            deadline.expire()
            for response in list(held):
                _interrupt(response)


def _interrupt(response) -> None:
    """Wake a read that is blocked on `response`'s connection, from another thread.

    A server sending a byte at a time never lets one read finish and never lets the socket's
    own timeout run out. Shutting the reading side down ends the read; the thread that was
    reading then closes the reply, as it does for any other end. A reply that has given its
    connection back is left alone: urllib3 2.3 and 2.4 would shut it down under its next user.
    """
    if not _from_requests(response) or getattr(response.raw, "connection", None) is None:
        return
    try:
        shutdown = getattr(response.raw, "shutdown", None)  # urllib3 2.3 and later
        if callable(shutdown):
            shutdown()
        else:  # the same call, on the socket `http.client` reads from
            response.raw._fp.fp.raw._sock.shutdown(socket.SHUT_RD)
    except Exception:  # noqa: BLE001 - already finished, or nothing that reads a socket
        _LOG.debug("a knowledge reply could not be interrupted", exc_info=True)


def _read_into(events: queue.Queue, url: str, request_payload: dict, headers: dict[str, str],
               timeout: float, stop: threading.Event, held: list,
               deadline: _Deadline | None = None) -> None:
    """Read the reply on its own thread: ("source", event), then ("answer", doc) or ("raise", exc).

    The caller's thread is the one that speaks, so the post may block for as long as it
    likes: the first byte of a streamed reply is the source, and an unstreamed one is
    the whole answer.
    """
    try:
        response = _post(url, request_payload, headers, timeout, stop=stop, held=held,
                         deadline=deadline, stream=True)
        with response:
            held.append(response)
            if stop.is_set():  # the caller gave up while the headers came
                return
            response.raise_for_status()
            if not response.headers.get("Content-Type", "").startswith(NDJSON):
                events.put(("answer", _document(_reply_json(response, stop))))
                return
            for line in _reply_lines(response, stop):
                if stop.is_set():
                    return
                if not line:
                    continue
                event = _event(line)
                if event["event"] == "source":
                    events.put(("source", event))
                elif event["event"] == "answer":
                    events.put(("answer", event["answer"]))
                    return
                elif event["event"] == "error":
                    events.put(("raise", requests.HTTPError(
                        event["detail"], response=_StreamedStatus(event["status"]))))
                    return
                # Any other kind is an event a later service sends and this kit does not
                # know: it is skipped, so a new event never costs an older kit its answer.
        if deadline is not None and deadline.expired:
            raise requests.Timeout("the knowledge service took too long")
        events.put(("raise", ValueError(
            "the knowledge service ended its stream without an answer")))
    except BaseException as error:  # noqa: BLE001 - whatever happened is the caller's to raise
        if (deadline is not None and deadline.expired and isinstance(error, Exception)
                and not isinstance(error, requests.HTTPError | requests.Timeout)):
            # The deadline shut the connection under the read: that is what happened.
            timed_out = requests.Timeout("the knowledge service took too long")
            timed_out.__cause__ = error
            error = timed_out
        events.put(("raise", error))
    finally:
        # Each reply refers to its request, that to the hook, and the hook to this list.
        # The caller walks a copy of it, so emptying it here cannot disturb that.
        held.clear()
        if deadline is not None:
            deadline.close()


def _bound_redirect(response, stop: threading.Event | None = None,
                    held: list | None = None) -> None:
    """A response hook. `requests` reads a redirect's body whole before it follows, `stream=True`
    or not; this runs first, reads it no further than a reply, and leaves nothing to read."""
    if not (_from_requests(response) and response.is_redirect):
        return
    if held is not None:
        held.append(response)
    if stop is not None and stop.is_set():  # its headers came after the caller gave up
        response.close()
        raise requests.Timeout("the knowledge service took too long")
    body = b""
    try:
        body = b"".join(_chunks(response, 64 * 1024, stop))
    except _UNREADABLE:  # first: a decoding error of `requests` may be a ValueError too
        response.raw.close()  # `requests` follows such a redirect: leave the rest unread
    except ValueError:
        response.close()
        raise
    if stop is not None and stop.is_set():  # nobody is waiting: nothing more is sent
        response.close()
        raise requests.Timeout("the knowledge service took too long")
    response._content, response._content_consumed = body, True


def _redirect_hooks(stop: threading.Event | None = None, held: list | None = None) -> dict:
    """The hook for the post about to be made, if that is `requests`' own: a patched
    `requests.post` or `Session.request` is called with the arguments it always had."""
    if _real_requests():
        def bound(response, **_: object) -> None:
            _bound_redirect(response, stop, held)

        return {"hooks": {"response": [bound]}}
    return {}


def _post(url: str, request_payload: dict, headers: dict[str, str], timeout: float, *,
          stop: threading.Event | None = None, held: list | None = None,
          deadline: _Deadline | None = None, **options):
    """One POST, and one more after a 401 if the token file now holds another token.

    With a `deadline`, and `requests` not patched, both go through a session whose
    connections the deadline can shut, and no wait of either is longer than the time left.
    """
    timeout = _transport_timeout(timeout)
    options.update(_redirect_hooks(stop, held))
    watched = deadline is not None and _real_requests()

    def send(sent: dict[str, str]):
        if deadline is not None and deadline.expired:
            raise requests.Timeout("the knowledge service took too long")
        if not watched:
            return requests.post(url, json=request_payload, headers=sent, timeout=timeout,
                                 **options)
        return deadline.session().post(url, json=request_payload, headers=sent,
                                       timeout=_within(timeout, deadline.left()), **options)

    response = send(headers)
    fresh = retry_headers(url, headers, getattr(response, "status_code", None))
    if fresh is None:
        return response
    close = getattr(response, "close", None)
    if callable(close):
        close()
    return send(fresh)


def _wait_and_tell(events: queue.Queue, notice: LookupNotice, lang: str | None,
                   longest: float = MAX_LOOKUP_SECONDS) -> dict:
    started = time.monotonic()
    source: dict | None = None
    source_at = 0.0
    due = False  # the source has a delay running: it is told when that ends, once
    while True:
        wait = None
        if source is None:
            if not notice.working:
                wait = max(0.0, started + WORKING_DELAY - time.monotonic())
        elif due and not notice.named:
            wait = max(0.0, source_at + NOTICE_DELAY - time.monotonic())
        left = started + longest - time.monotonic()
        if left <= 0:
            raise requests.Timeout("the knowledge service took too long")
        try:
            kind, value = events.get(timeout=left if wait is None else min(wait, left))
        except queue.Empty:
            if wait is None or wait >= left:
                continue
            if source is None:
                notice.working = True
                _say(notice, working_text(lang))
            else:
                due = False
                _tell_source(notice, source, lang)
            continue
        if kind == "answer":
            return value
        if kind == "raise":
            raise value
        source, source_at = value, time.monotonic()
        due = "pending" not in source
        if source.get("pending") is True:
            _tell_source(notice, source, lang)


def _tell_source(notice: LookupNotice, source: dict, lang: str | None) -> None:
    if notice.named:
        return
    if not provider_name(source["provider"]):
        return  # nothing to name: "From …" with no source tells the visitor nothing
    key = source["provider"].casefold()
    notice.named = frozenset({_SAME_SOURCE.get(key, key)})
    _say(notice, notice_text(lang, source["provider"]))


def _say(notice: LookupNotice, text: str) -> None:
    try:
        notice.speak(text)
    except Exception:  # noqa: BLE001 - the notice is a courtesy; the answer is the job
        # A client that cannot take the line must not lose a good answer. It is logged,
        # and the answer is returned as usual.
        _LOG.warning("Could not say where the answer comes from", exc_info=True)


def _document(body: object) -> dict:
    """The answer document, or a failed request when the body is not an object.

    `knowledge_reply` reads the document's fields; a list or a string in its
    place used to reach it and fail the turn with an `AttributeError` that
    nothing caught. A streamed answer is checked the same way in `_event`.
    """
    if not isinstance(body, dict):
        raise ValueError("the knowledge service answered with something that is not a document")
    return body


class _StreamedStatus:
    """The part of a response `HTTPError` readers look at: the status."""

    def __init__(self, status_code: int):
        self.status_code = status_code


def _event(line: str) -> dict:
    """One line of the stream, checked.

    A line that is not an event, or a source, answer or error without the fields it
    needs, is a failed request. An event of a kind this kit does not know is returned
    as it is, for the reader to skip.
    """
    event = json.loads(line)
    if not isinstance(event, dict) or not isinstance(event.get("event"), str):
        raise ValueError(
            f"the knowledge service sent a stream line that is not an event: {line[:80]!r}")
    kind = event["event"]
    if kind == "source" and not isinstance(event.get("provider"), str):
        raise ValueError("the knowledge service announced a source without naming it")
    if kind == "source" and "pending" in event and not isinstance(event["pending"], bool):
        raise ValueError("the knowledge service announced a source whose pending is not a flag")
    if kind == "answer" and not isinstance(event.get("answer"), dict):
        raise ValueError("the knowledge service sent an answer that is not a document")
    status = event.get("status")
    if kind == "error" and not (
            isinstance(status, int) and not isinstance(status, bool)
            and isinstance(event.get("detail"), str)):
        raise ValueError("the knowledge service sent an error without a status and a detail")
    return event
