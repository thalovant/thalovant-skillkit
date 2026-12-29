"""Ask a household's own service at home through the hub's home router, one answer per question.

A skill on a shared hub cannot reach a household's network. The home keeps an outbound link to the
hub (a home bridge, or Home Assistant's own integration), and the hub's home router carries each
request to the link of the household whose device spoke. This module is the skill's side of that
exchange, the ONE copy: three skills had each written it, with three different sets of numbers.

    skill  --thalovant.connector.request {request_id, connector, verb, args, lang}-->  router
    router --thalovant.connector.routed {request_id}-->                                skill
    router --thalovant.connector.response {request_id, origin, response_type, ...}-->  skill

    from thalovant_skillkit.connector import ANSWER, HUB_ERROR, UNROUTED, ConnectorLink
    from thalovant_skillkit.device import link_allowed

    def initialize(self):
        self.home = ConnectorLink.for_skill(self)          # closed when the skill is unloaded

    def handle_pause(self, message):
        if not link_allowed(message.context, "sonos"):     # the gate first: `device`
            return self.pass_on(message)
        outcome = self.home.ask(message, "sonos", "pause", {"target": {"name": "kitchen"}})
        if outcome.kind == ANSWER:                         # the home answered: say its key
            return self.say_key(message, outcome.answer.get("speech_key"), outcome.values())
        if outcome.kind == HUB_ERROR:                      # the router answered instead
            return self.say_hub_error(message, outcome.hub_error, outcome.delivered)
        ...                                                # UNROUTED, TIMEOUT, BUSY, CLOSED

Nothing here knows a household. A request is forwarded from the utterance it answers, so the
router's own stamp and the speaking connection travel with it, and the router decides where it
goes: a request built from nothing is refused (`not_available`). Each wait is kept under its own
request id, 128 random bits, and **an answer counts only when it names that id AND the router's
stamp on it names the same id and the session that asked**. Two households that ask at the same
moment, with the same session id and the same room name, can therefore never read each other's
answer. The table of waits is the only state: no "last request", no memory of an answer, nothing
keyed by a room, a device or a session alone.

Two namespaces, one exchange. Home Assistant has its own dialect (`thalovant.home.*`, the stamp
under `thalovant_home`, the speaker's words and an optional structured `action`); every other
connector uses the generic one (`thalovant.connector.*`, the stamp under `thalovant_connector`).
The router waits, answers and stamps the same way for both, so both are asked here (`ask`,
`ask_home`) and nothing else about either dialect is: which route a media skill prefers, and what
a verb's arguments may be, stay with the skill. The closed verb sets live in a package this kit
does not depend on; a caller that has it passes `validate=`.

The numbers are the router's, not a taste: each is explained where it is defined.

A skill whose kit floor is older than this module imports it behind a guard (`docs/reference.md`,
"Older kits").
"""

from __future__ import annotations

import copy
import logging
import math
import secrets
import threading
from collections.abc import Callable
from dataclasses import dataclass
from functools import partial
from time import monotonic
from typing import Any

from thalovant_skillkit.message import context_of, data_of, message_lang, utterance
from thalovant_skillkit.outside_text import dialog_safe
from thalovant_skillkit.safety import MAX_SPOKEN_NAME, speakable
from thalovant_skillkit.speech import bus_of

__all__ = [
    "ANSWER",
    "ANSWER_MARGIN",
    "BUSY",
    "CLOSED",
    "CONNECTOR",
    "HOME",
    "HUB_ERROR",
    "HUB_ERRORS",
    "KINDS",
    "MAX_IN_FLIGHT",
    "MAX_SPEECH",
    "NAMESPACES",
    "OTHER_HUB_ERROR",
    "ROUTED_WAIT",
    "ROUTER_DEADLINE",
    "TIMEOUT",
    "UNROUTED",
    "ConnectorLink",
    "Namespace",
    "Outcome",
    "new_request_id",
    "session_id_of",
]

LOG = logging.getLogger(__name__)


@dataclass(frozen=True)
class Namespace:
    """One dialect of the router: its three message types, its address, and its context key."""

    name: str
    request: str
    routed: str
    response: str
    #: Where a request is addressed: the router, never a connection.
    router: str
    #: The context key the router owns: its stamp on an utterance, its correlation on an answer.
    stamp: str


#: The generic dialect: `{connector, verb, args, lang}` for every connector.
CONNECTOR = Namespace(
    "connector",
    "thalovant.connector.request",
    "thalovant.connector.routed",
    "thalovant.connector.response",
    "thalovant.connector.router",
    "thalovant_connector",
)
#: Home Assistant's own dialect: the speaker's words, and an optional structured `action`.
HOME = Namespace(
    "home",
    "thalovant.home.request",
    "thalovant.home.routed",
    "thalovant.home.response",
    "thalovant.home.router",
    "thalovant_home",
)
NAMESPACES: tuple[Namespace, ...] = (CONNECTOR, HOME)

#: Seconds the router has to say `routed` (or to answer) before the skill decides that nothing is
#: routing. `routed` is not an acknowledgement on receipt: the router says it only AFTER it has
#: checked who is asking and has sent the request home; then the notice crosses the bus and waits
#: for a free handler thread. With every check answered from memory the router took well under a
#: millisecond when measured; one second, which two of the three copies used, allows for little
#: else, and a skill that gives up too early says "the hub is out of reach" for a request that is
#: on its way, and then the music starts. Waiting longer costs nothing where it matters: a skill
#: asks only after the router stamped the utterance (the gate, `device.link_allowed`), so "no
#: router" here means one that stopped a moment ago.
ROUTED_WAIT = 3.0

#: Seconds the router gives the home to answer before it answers `timeout` itself: 12 for every
#: connector today, and its default for Home Assistant's dialect. A connector whose deadline
#: differs is asked with `answer_wait=<its deadline> + ANSWER_MARGIN`.
ROUTER_DEADLINE = 12.0

#: Seconds waited beyond the router's deadline, so that the router is always the first to give
#: up: its `timeout` is an answer, and a skill that stopped listening first says "that took too
#: long" and then the light goes on. The router looks for overdue requests every half second, so
#: its `timeout` came up to 0.48 s after the deadline when measured (0.5 s at most by
#: construction), and other work the router does in the same pass delays it further. One
#: second, which two of the three copies used, covers the half second and leaves half a second
#: for the rest and for the way back; this leaves a whole one. The margin is only ever spent
#: when the router itself has gone: otherwise its `timeout` ends the wait.
ANSWER_MARGIN = 1.5

#: Requests one link may have waiting at once. A handler that asks is blocked until its answer,
#: on a thread of the bus client's handler pool, and the answers are delivered by that same pool:
#: `min(32, CPUs + 4)` threads, five on a one-CPU pod, shared by every skill of the process. Four
#: waits leave it a thread to deliver on; past that, the next request is `BUSY`, at once. The
#: threads a link sends on (`ConnectorLink._send`) are bounded by the same number.
MAX_IN_FLIGHT = 4

#: The longest answer said for Home Assistant's dialect when the caller names no limit: the
#: router's own default cap on `speech`.
MAX_SPEECH = 600

#: What the ROUTER answers itself (`origin: "hub"`): the request produced no answer at home.
HUB_ERRORS: frozenset[str] = frozenset(
    {
        "not_linked",  # this household has no link for this connector on this hub
        "agent_unavailable",  # linked, but the link is down, or it dropped meanwhile (`delivered`)
        "busy",  # too many requests for this household just now
        "not_available",  # this device cannot use a household link, or the request lost its stamp
        "invalid_request",  # the router's own check refused the request
        "unsupported",  # the hub does not know this connector or verb
        "timeout",  # the home did not answer within the router's deadline
    }
)
#: `Outcome.hub_error` for a code of the router that is not in `HUB_ERRORS` (a newer router).
OTHER_HUB_ERROR = "other"

#: How an exchange ended, as `Outcome.kind`.
ANSWER = "answer"  #: the home answered (also with an error of its own)
HUB_ERROR = "hub_error"  #: the router answered itself: nothing came back from the home
UNROUTED = "unrouted"  #: nothing said `routed`, or the bus is not sending: no router in reach
TIMEOUT = "timeout"  #: it was routed, and the skill's own wait ran out
BUSY = "busy"  #: not sent: this link already has `max_in_flight` requests waiting
CLOSED = "closed"  #: the link was closed (the skill is shutting down)
KINDS: tuple[str, ...] = (ANSWER, HUB_ERROR, UNROUTED, TIMEOUT, BUSY, CLOSED)

#: A request id as `new_request_id` makes it: 32 lowercase hexadecimal digits.
_ID_LENGTH = 32
_ID_DIGITS = frozenset("0123456789abcdef")


def new_request_id() -> str:
    """A fresh id for one request: 128 random bits as 32 hexadecimal digits.

    The caller may make it, so that its own log line and the router's can be joined on it.
    """
    return secrets.token_hex(16)


def session_id_of(message: Any) -> str:
    """The session id of the turn `message` belongs to, as the router echoes it in its stamp.

    `default` for a message that carries none: what a bus client stamps on such a message. It
    keeps turns apart and allows nothing: the client chose it.
    """
    session = context_of(message).get("session")
    session_id = session.get("session_id") if isinstance(session, dict) else None
    return session_id if isinstance(session_id, str) and session_id else "default"


def _disconnected(bus: Any) -> bool:
    """Whether `bus` says itself that it is not connected (a bus client's `connected_event`).

    A bus that says nothing about it (a test double, a wrapper) is taken as connected.
    """
    is_set = getattr(getattr(bus, "connected_event", None), "is_set", None)
    return callable(is_set) and is_set() is False


def _seconds(value: Any, name: str) -> float:
    """`value` as a wait in seconds: positive and finite, or a `ValueError` that names it."""
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise ValueError(f"{name} must be a number of seconds")
    seconds = float(value)
    if not math.isfinite(seconds) or seconds <= 0:
        raise ValueError(f"{name} must be positive and finite")
    return seconds


def _own(payload: dict) -> dict:
    """A copy of `payload` that shares nothing with the caller's: its arguments, and what is
    nested in them. Raises `ValueError` for what cannot be copied, which no bus could carry.

    The bus may hold a request after its handler got `UNROUTED` or `CLOSED` and send it later.
    The caller goes on meanwhile, and may fill the same dictionary for its next request: what
    is sent late must still be what was asked under that request id.
    """
    try:
        return copy.deepcopy(payload)
    except Exception as error:  # noqa: BLE001 - a lock, a socket, a generator: not plain data
        raise ValueError("a request holds plain data only: it could not be copied") from error


def _name(value: Any, what: str) -> str:
    """`value` as the id of a connector or a verb: text, not empty."""
    if not isinstance(value, str) or not value.strip():
        raise ValueError(f"{what} must be a name")
    return value


@dataclass(frozen=True)
class Outcome:
    """How one request ended. `kind` is one of `KINDS`:

    * `ANSWER`: the home answered, and `answer` holds what it said (a success, a question, or an
      error of its own: `response_type`, `speech_key`, `placeholders`, `error_code`, ...);
    * `HUB_ERROR`: the router answered instead, and `hub_error` names why;
    * `UNROUTED`: nothing said `routed` and nothing answered, or the bus is not connected or
      still holds an earlier request (nothing is sent then): the hub's router is out of reach,
      which is not the household's link being down;
    * `TIMEOUT`: it was routed and nothing came back within the skill's own wait;
    * `BUSY`: it was not sent, because this link already has its cap of requests waiting;
    * `CLOSED`: the link was closed while it waited, or before it asked.

    `answer` is None for the last four. A request that ended `UNROUTED`, `TIMEOUT` or `CLOSED`
    may still have been carried out at home: say so, never "it failed".
    """

    kind: str
    request_id: str
    answer: dict | None = None

    @property
    def hub_error(self) -> str | None:
        """The router's own error code (one of `HUB_ERRORS`, or `OTHER_HUB_ERROR` for a code a
        newer router added), or None when the router did not answer itself.

        A home's error that uses the same word (`timeout` from a server at home, `unsupported`
        from a bridge) is an `ANSWER`, with `answer["error_code"]`: it is a different sentence.
        """
        if self.kind != HUB_ERROR or self.answer is None:
            return None
        code = self.answer.get("error_code")
        return code if isinstance(code, str) and code in HUB_ERRORS else OTHER_HUB_ERROR

    @property
    def delivered(self) -> bool:
        """Whether the router had already SENT the request home when it answered
        `agent_unavailable` (the link dropped while it waited): a verb that changes something
        may then have worked, so "offline" would be a guess. Only the router's own word counts.
        """
        return (
            self.kind == HUB_ERROR
            and self.answer is not None
            and self.answer.get("delivered") is True
        )

    def speech(self, limit: int = MAX_SPEECH, *, lang: str | None = None) -> str:
        """The home's own words (`answer["speech"]`, Home Assistant's dialect), made safe to say
        by the kit's one cleaner (`safety.speakable`), or "" when it sent none.

        They are somebody else's words: say them with `speak_to(..., untrusted=True)`.
        """
        if self.kind != ANSWER or self.answer is None:
            return ""
        return speakable(self.answer.get("speech"), limit, lang=lang)

    def values(self, limit: int = MAX_SPOKEN_NAME, *, lang: str | None = None) -> dict[str, Any]:
        """The answer's `placeholders`, each made safe to put in one of the skill's own lines.

        A title, an artist or a room name is somebody else's word: text goes through
        `outside_text.dialog_safe` (the kit's cleaner, and no mark a dialog line reads as its
        own). Whole numbers are kept. Everything else is left out, and so is text that cleans to
        nothing, so a skill says its plainer line instead of a sentence with a hole in it.
        """
        if self.kind != ANSWER or self.answer is None:
            return {}
        raw = self.answer.get("placeholders")
        cleaned: dict[str, Any] = {}
        for key, value in (raw.items() if isinstance(raw, dict) else ()):
            if not isinstance(key, str) or isinstance(value, bool):
                continue
            if isinstance(value, int):
                cleaned[key] = value
            elif isinstance(value, str):
                said = dialog_safe(value, limit, lang=lang)
                if isinstance(said, str) and said:
                    cleaned[key] = said
        return cleaned


class _Wait:
    """One question in flight. Nothing in it names a household, a room or a device."""

    __slots__ = (
        "answer",
        "answered",
        "closed",
        "held",
        "namespace",
        "routed",
        "sending",
        "session_id",
        "unsent",
    )

    def __init__(self, namespace: Namespace, session_id: str) -> None:
        """A wait for the answer to one request of the turn `session_id`, asked in `namespace`."""
        self.namespace = namespace
        self.session_id = session_id
        self.routed = threading.Event()
        self.answered = threading.Event()
        self.answer: dict | None = None
        self.closed = False
        #: The request is inside the bus's `emit`, which has not returned yet.
        self.sending = False
        #: The handler stopped waiting while the bus still held the send (counted in `_held`).
        self.held = False
        #: The bus refused the request: `emit` raised.
        self.unsent = False


class ConnectorLink:
    """A skill's line to the hub's home router: one listener per message type for the life of
    the skill, one wait per request id, and never more than `max_in_flight` waits at once, nor
    more than `max_in_flight` threads handing a request to the bus.

    * `routed_wait`, `answer_wait`: the two waits of a request (`ROUTED_WAIT`, then
      `ROUTER_DEADLINE + ANSWER_MARGIN` counted from `routed`);
    * `max_in_flight`: the cap on requests waiting, and on sends still inside the bus
      (`MAX_IN_FLIGHT`);
    * `validate`: called as `validate(connector, verb, args)` before a request of the generic
      dialect is built. It returns the arguments to send (a checked copy) and raises to refuse:
      nothing is put on the bus then, and what it raised reaches the caller. For a caller that
      has the connectors' closed verb sets; this kit does not.

    Thread-safe: handlers run on a pool. `close()` when the skill is unloaded, or build the link
    with `for_skill`, which does it.
    """

    def __init__(
        self,
        bus: Any,
        skill_id: str,
        *,
        routed_wait: float = ROUTED_WAIT,
        answer_wait: float = ROUTER_DEADLINE + ANSWER_MARGIN,
        max_in_flight: int = MAX_IN_FLIGHT,
        validate: Callable[[str, str, dict], dict] | None = None,
    ) -> None:
        """Listen on `bus` for the router's `routed` and `response`, in both namespaces.

        `skill_id` names the sender where the utterance names no speaking connection.
        """
        if isinstance(max_in_flight, bool) or not isinstance(max_in_flight, int):
            raise ValueError("max_in_flight must be a whole number")
        if max_in_flight < 1:
            raise ValueError("max_in_flight must be at least 1")
        self.bus = bus
        self.skill_id = skill_id
        self.routed_wait = _seconds(routed_wait, "routed_wait")
        self.answer_wait = _seconds(answer_wait, "answer_wait")
        self.max_in_flight = max_in_flight
        self.validate = validate
        self._waits: dict[str, _Wait] = {}
        #: Sends the bus still holds after their handler stopped waiting for `routed`.
        self._held = 0
        self._lock = threading.Lock()
        #: Threads that have not come back from the bus's `emit`, whatever became of their
        #: request meanwhile (routed, answered, timed out, closed): `max_in_flight` at most.
        self._senders = 0
        #: A request waited its whole `routed_wait` for one of them and none came back: until
        #: one does, the next request is told at once.
        self._starved = False
        #: Guards the two, and tells a waiting request that a sender came back. A lock of its
        #: own, never taken together with `_lock`.
        self._sender_back = threading.Condition()
        self._closed = False
        self._handlers: list[tuple[str, Callable[[Any], None]]] = []
        for namespace in NAMESPACES:
            self._handlers.append((namespace.routed, partial(self._heard, namespace, False)))
            self._handlers.append((namespace.response, partial(self._heard, namespace, True)))
        for event, handler in self._handlers:
            bus.on(event, handler)

    @classmethod
    def for_skill(cls, skill: Any, **options: Any) -> ConnectorLink:
        """The link of `skill`, on its bus and under its id, closed when the skill is unloaded.

        Call it from `initialize`, once the skill has its bus. `options` are the constructor's.
        The link wraps the skill's own `default_shutdown`, which is what OVOS calls to unload
        it, as `ask.Asker` does: no base class takes the framework's name for it.
        """
        bus = bus_of(skill)
        if bus is None:
            raise ValueError("the skill has no bus yet: build its link in initialize()")
        link = cls(bus, str(getattr(skill, "skill_id", "") or ""), **options)
        unload = getattr(skill, "default_shutdown", None)
        if callable(unload):

            def default_shutdown(*args: Any, **kwargs: Any) -> Any:
                link.close()
                return unload(*args, **kwargs)

            skill.default_shutdown = default_shutdown
        return link

    # -- lifecycle ------------------------------------------------------------------------------

    @property
    def closed(self) -> bool:
        """Whether `close()` was called: a closed link asks nothing."""
        with self._lock:
            return self._closed

    def in_flight(self) -> int:
        """How many requests are waiting for their answer right now."""
        with self._lock:
            return len(self._waits)

    def close(self) -> None:
        """Stop listening, and end every request still waiting as `CLOSED`, now.

        A handler blocked in `ask` returns at once instead of holding the unload for the rest of
        its wait. Safe to call twice; a request asked afterwards is `CLOSED` and is not sent.
        """
        with self._lock:
            if self._closed:
                return
            self._closed = True
            waits, self._waits = list(self._waits.values()), {}
            for wait in waits:
                wait.closed = True
        for event, handler in self._handlers:
            try:
                self.bus.remove(event, handler)
            except Exception:  # noqa: BLE001 - a bus that is going away too
                LOG.debug("could not remove a listener of the home router", exc_info=True)
        for wait in waits:
            wait.routed.set()
            wait.answered.set()
        with self._sender_back:
            self._sender_back.notify_all()  # a request that waits for a sender is closed too

    # -- what the router says -------------------------------------------------------------------

    def _heard(self, namespace: Namespace, final: bool, message: Any) -> None:
        """Hand a `routed` (or, when `final`, an answer) to the request it belongs to.

        It belongs to a request only when all of this holds: its data names an id this link
        waits on, in this namespace; the router's stamp names the same id; and the stamp names
        the session that asked. Another household's answer, a stale one, one for a request that
        already ended, and one without the router's stamp are not for anybody here.
        """
        request_id = data_of(message).get("request_id")
        if not isinstance(request_id, str) or not request_id:
            return
        stamp = context_of(message).get(namespace.stamp)
        if not isinstance(stamp, dict) or stamp.get("request_id") != request_id:
            return
        with self._lock:
            wait = self._waits.get(request_id)
            if wait is None or wait.namespace is not namespace:
                return
            if stamp.get("session_id") != wait.session_id:
                return
            if final and wait.answer is None:  # the first answer is the answer
                wait.answer = dict(data_of(message))
        wait.routed.set()  # an answer is final whenever it arrives, before `routed` included
        if final:
            wait.answered.set()

    # -- asking ---------------------------------------------------------------------------------

    def ask(
        self,
        message: Any,
        connector: str,
        verb: str,
        args: dict | None = None,
        *,
        lang: str | None = None,
        text: str | None = None,
        answer_wait: float | None = None,
        request_id: str | None = None,
    ) -> Outcome:
        """Run `verb` of `connector` for the household whose device said `message`.

        Blocks the calling handler for at most `routed_wait` seconds until the router says
        `routed` (or answers), then for at most `answer_wait` seconds more. The request is
        handed to the bus on a thread of its own, so a bus that holds the send (a client whose
        connection dropped) holds that thread and not the handler; while it does, the link
        sends nothing more and answers `UNROUTED` at once. A link has at most `max_in_flight`
        such threads, each counted until the bus's `emit` returns, whatever the router said
        meanwhile: when all of them are inside the bus, a request waits for one within its
        `routed_wait` and is otherwise `UNROUTED`, not sent. Never raises for what the bus or
        the home does; raises `ValueError` for a request that cannot be built, and whatever
        `validate` raises.

        * `connector`, `verb`, `args`: what to ask, as the connector's contract names them
          (`"sonos"`, `"music_assistant"`, `"jellyfin"`, `"home_assistant"`, ...);
        * `lang`: the language of the reply; the utterance's own when not given;
        * `text`: the speaker's words, for a connector that reads them (Home Assistant);
        * `answer_wait`: replaces the link's wait for this request (a quick probe, or a
          connector whose deadline is not `ROUTER_DEADLINE`);
        * `request_id`: an id from `new_request_id()` that the caller already logged.
        """
        connector, verb = _name(connector, "connector"), _name(verb, "verb")
        sent = dict(args or {})
        if self.validate is not None:
            sent = self.validate(connector, verb, sent)
        payload: dict[str, Any] = {
            "connector": connector,
            "verb": verb,
            "args": sent,
            "lang": lang or message_lang(message),
        }
        if text:
            payload["text"] = text
        return self._exchange(
            CONNECTOR, message, payload, f"{connector} {verb}", answer_wait, request_id
        )

    def ask_home(
        self,
        message: Any,
        said: str | None = None,
        *,
        lang: str | None = None,
        conversation_id: str | None = None,
        action: dict | None = None,
        answer_wait: float | None = None,
        request_id: str | None = None,
    ) -> Outcome:
        """Ask the household's Home Assistant in its own dialect (`thalovant.home.*`).

        `said` is the sentence Home Assistant reads (the utterance's own when not given: the
        dialect cannot carry a request without words). `conversation_id` continues a question
        Home Assistant asked. `action` is a structured action the caller built and checked
        (`{"v": 1, "capability": ..., ...}`): it is sent as it was given when this was called,
        whatever the caller does with the dictionary afterwards. The waits and `request_id` are
        `ask`'s.
        """
        payload: dict[str, Any] = {
            "utterance": said if said is not None else utterance(message),
            "lang": lang or message_lang(message),
        }
        if conversation_id:
            payload["conversation_id"] = conversation_id
        if action:
            payload["action"] = action
        return self._exchange(HOME, message, payload, "home", answer_wait, request_id)

    def _request(
        self, namespace: Namespace, message: Any, payload: dict, request_id: str
    ) -> tuple[Any, str]:
        """The request for `payload`, forwarded from the utterance `message` and addressed to
        the router, and the session id the router will echo for it.

        The context is the utterance's own, so the speaking connection, its session and the
        router's stamp travel with the request: the router routes on them. The correlation is
        ADDED to the stamp, never put in its place. Only `source` and `destination` are this
        skill's to set: left alone, the request would be delivered to the device that spoke.
        The payload is copied whole (`_own`): nothing the caller changes afterwards reaches a
        request the bus still holds.
        """
        data = {"request_id": request_id, **_own(payload)}
        forward = getattr(message, "forward", None)
        if callable(forward):
            request = forward(namespace.request, data)
        else:
            request = type(message)(namespace.request, data, dict(context_of(message)))
        context = dict(context_of(request))
        session_id = session_id_of(request)
        stamp = context.get(namespace.stamp)
        peer = context.get("peer")
        context["source"] = peer if isinstance(peer, str) and peer else self.skill_id
        context["destination"] = namespace.router
        context[namespace.stamp] = {
            **(stamp if isinstance(stamp, dict) else {}),
            "request_id": request_id,
            "session_id": session_id,
        }
        request.context = context
        return request, session_id

    def _take_sender(self, wait: _Wait, deadline: float) -> bool:
        """Count one more thread inside the bus for `wait`, or say that there is none to send on.

        A sender is counted from here until the bus's `emit` returns (`_sender_returned`), not
        until its request is routed or answered: a bus that delivers in the emitting thread can
        hand over the router's `routed`, or the answer, and still be inside `emit` for a later
        listener. When `max_in_flight` senders are inside the bus, wait for one to come back,
        until `deadline` (the end of the request's own wait for `routed`): one that is only on
        its way out of `emit` is back at once. Once a request waited all that time for nothing,
        the next ones are told at once, until a sender does come back.
        """
        with self._sender_back:
            while not wait.closed:
                if self._senders < self.max_in_flight:
                    self._senders += 1
                    return True
                left = deadline - monotonic()
                if self._starved or left <= 0:
                    self._starved = True
                    return False
                self._sender_back.wait(left)
            return False  # closed, before it asked or while it waited: nothing is sent

    def _sender_returned(self) -> None:
        """One sender is no longer inside the bus: a request that waits for one may send."""
        with self._sender_back:
            self._senders -= 1
            self._starved = False
            self._sender_back.notify_all()

    def _send(self, request: Any, wait: _Wait, label: str) -> None:
        """Put `request` on the bus, on the thread `_exchange` started for it.

        A bus client that lost its connection parks whoever calls `emit` until it is connected
        again (20 seconds with the client the kit locks) and nothing can end that step, so it
        is not taken on the handler's thread: the handler's two waits start when the request is
        handed over, and `close()` ends them whatever the bus is doing with the send.
        """
        try:
            self.bus.emit(request)
        except Exception:  # noqa: BLE001 - a bus that cannot send is a router out of reach
            LOG.warning("could not send a %s request", label, exc_info=True)
            wait.unsent = True
            wait.routed.set()  # nobody will say `routed`, or answer: end both waits now
            wait.answered.set()
        finally:
            with self._lock:
                wait.sending = False
                if wait.held:
                    self._held -= 1
            self._sender_returned()

    def _exchange(
        self,
        namespace: Namespace,
        message: Any,
        payload: dict,
        label: str,
        answer_wait: float | None,
        request_id: str | None,
    ) -> Outcome:
        """Send one request and wait for its answer; the wait is removed whatever happens."""
        if request_id is None:
            request_id = new_request_id()
        elif (
            not isinstance(request_id, str)
            or len(request_id) != _ID_LENGTH
            or not _ID_DIGITS.issuperset(request_id)
        ):
            raise ValueError("a request id is the 32 hexadecimal digits new_request_id() makes")
        waited = self.answer_wait if answer_wait is None else _seconds(answer_wait, "answer_wait")
        request, session_id = self._request(namespace, message, payload, request_id)
        wait = _Wait(namespace, session_id)
        holding = False
        with self._lock:
            if request_id in self._waits:
                raise ValueError("this request id is already waiting for its answer")
            refused = CLOSED if self._closed else None
            if refused is None and len(self._waits) >= self.max_in_flight:
                refused = BUSY
            if refused is None:
                self._waits[request_id] = wait  # in place before the request is on the bus
                holding = self._held > 0
        if refused is not None:
            LOG.info("%s request %s: %s, not sent", label, request_id, refused)
            return Outcome(refused, request_id)
        started = monotonic()
        deadline = started + self.routed_wait  # for a sender and then for `routed`, together
        routed = False
        try:
            if _disconnected(self.bus):
                # A bus client that is not connected parks the sender while it waits to be
                # connected again, and may send the request once it is: nothing is handed to it.
                LOG.warning("the bus is not connected: %s request not sent", label)
            elif holding:
                # A send of this link has been inside the bus for longer than `routed_wait`:
                # another one would park another thread behind it.
                LOG.warning("the bus still holds an earlier request: %s request not sent", label)
            elif not self._take_sender(wait, deadline):
                # Every thread this link may send on is still inside the bus, or the link was
                # closed while this request waited for one: nothing is handed over.
                if not wait.closed:
                    LOG.warning(
                        "no thread to send on, %d still inside the bus: %s request not sent",
                        self.max_in_flight,
                        label,
                    )
            else:
                wait.sending = True
                try:
                    threading.Thread(
                        target=self._send,
                        args=(request, wait, label),
                        name="connector-send",
                        daemon=True,
                    ).start()
                except RuntimeError:  # no thread to send on: nothing reached the bus
                    wait.sending = False
                    self._sender_returned()
                    LOG.warning("could not send a %s request", label, exc_info=True)
                else:
                    routed = wait.routed.wait(max(0.0, deadline - monotonic()))
                    if routed:
                        wait.answered.wait(waited)
        finally:
            with self._lock:
                self._waits.pop(request_id, None)
                answer, closed = wait.answer, wait.closed
                unsent = wait.unsent
                routed = routed and not unsent
                if wait.sending and not (routed or unsent or closed) and answer is None:
                    # The wait is over and the bus has not taken the request yet. It may
                    # still send it; until it lets go, this link hands it nothing more.
                    wait.held = True
                    self._held += 1
                    LOG.warning("the bus still holds the %s request %s", label, request_id)
        if answer is not None:
            outcome = Outcome(
                HUB_ERROR if answer.get("origin") == "hub" else ANSWER, request_id, answer
            )
        elif closed:
            outcome = Outcome(CLOSED, request_id)
        else:
            outcome = Outcome(TIMEOUT if routed else UNROUTED, request_id)
        # One line per request, with the id the router logs too. No name, room or title.
        LOG.info(
            "%s request %s: %s after %.1f s", label, request_id, outcome.kind, monotonic() - started
        )
        return outcome
