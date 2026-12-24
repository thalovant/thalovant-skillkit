"""Message doubles for skill tests, so every skill stops inventing its own.

Thirteen skills hand-roll a fake message in their tests, and no two agree:
some are `type("Msg", (), {"data": ..., "context": ...})()`, some a `message()`
function, some set a language and some do not. That matters more than it looks.
A skill whose tests only ever build `{"utterance": ...}` with no language is
tested against a message the satellite never sends -- and reading the language
from the wrong place is exactly the bug that had skills answering in English
when asked in French.

The builder here produces what the satellite actually sends: the utterance in
`data`, the language and session in `context`, and the house's location when
one is given. It returns a real `ovos_bus_client.Message` when that is
installed, so a test exercises the same object production does, and a faithful
stand-in when it is not.
"""
from __future__ import annotations

import threading
from functools import partial
from typing import Any

try:  # pragma: no cover - depends on the installed stack
    from ovos_bus_client.message import Message as _Message
except ImportError:  # pragma: no cover
    _Message = None


class _PlainMessage:
    """What a Message looks like to a skill, for environments without the bus."""

    def __init__(self, msg_type: str, data: dict, context: dict):
        self.msg_type = msg_type
        self.data = data
        self.context = context

    def __repr__(self) -> str:
        return f"<Message {self.msg_type} {self.data!r}>"


def message(
    utterance: str = "",
    *,
    lang: str | None = "en-US",
    session: dict | None = None,
    location: dict | None = None,
    site_id: str | None = None,
    msg_type: str = "recognizer_loop:utterance",
    context: dict | None = None,
    **data: Any,
):
    """A message shaped the way the satellite sends one.

    `lang` defaults to en-US rather than being left out, because a skill tested
    only against language-less messages is tested against something that never
    arrives.
    """
    payload: dict[str, Any] = {"utterance": utterance, "utterances": [utterance]}
    payload.update(data)
    if not utterance:
        payload.pop("utterances", None)

    ctx: dict[str, Any] = dict(context or {})
    if lang is not None:
        ctx.setdefault("lang", lang)
    if session is not None:
        ctx.setdefault("session", session)
    if location is not None:
        ctx.setdefault("location", location)
    if site_id is not None:
        ctx.setdefault("site_id", site_id)

    if _Message is not None:
        return _Message(msg_type, payload, ctx)
    return _PlainMessage(msg_type, payload, ctx)


#: Montreal, as the satellite attaches it. Without a location OVOS answers from
#: its own default -- Lawrence, Kansas -- so a skill that reports a time or a
#: forecast is tested an hour out and a continent away unless one is supplied.
MONTREAL = {
    "city": {
        "name": "Montreal",
        "state": {"name": "Quebec", "country": {"name": "Canada", "code": "CA"}},
    },
    "coordinate": {"latitude": 45.5019, "longitude": -73.5674},
    "timezone": {"code": "America/Toronto", "offset": -18000000, "dstOffset": 3600000},
}


class FakeBus:
    """A bus that records instead of sending.

    Enough for the two things skill tests do with one: register a fallback and
    check what the skill emitted.
    """

    def __init__(self):
        self.emitted: list[Any] = []
        self.handlers: dict[str, list] = {}

    def emit(self, msg: Any) -> None:
        self.emitted.append(msg)

    def on(self, msg_type: str, handler) -> None:
        self.handlers.setdefault(msg_type, []).append(handler)

    def remove(self, msg_type: str, handler) -> None:
        if handler in self.handlers.get(msg_type, []):
            self.handlers[msg_type].remove(handler)

    def once(self, msg_type: str, handler) -> None:
        self.on(msg_type, handler)

    def wait_for_response(self, msg: Any, *args, **kwargs):
        self.emit(msg)
        return None

    def of_type(self, msg_type: str) -> list[Any]:
        """Everything emitted of one type, in order."""
        return [m for m in self.emitted if getattr(m, "msg_type", None) == msg_type]

    #: What a spoken sentence travels as. Older cores emit `speak`; current ones
    #: emit `ovos.utterance.speak`. A test double that knew only one would
    #: report silence from a skill the real core hears perfectly well.
    SPEAK_TYPES = frozenset({"speak", "ovos.utterance.speak"})

    def spoken(self) -> list[str]:
        """Every sentence the skill said."""
        return [
            str((getattr(m, "data", None) or {}).get("utterance") or "")
            for m in self.emitted
            if getattr(m, "msg_type", None) in self.SPEAK_TYPES
        ]

    def spoken_ssml(self) -> list[str | None]:
        """The `utterance_ssml` sent with each sentence, None where there was none.

        Lined up with `spoken()`: entry N is the markup for sentence N.
        """
        return [
            (getattr(m, "data", None) or {}).get("utterance_ssml")
            for m in self.emitted
            if getattr(m, "msg_type", None) in self.SPEAK_TYPES
        ]


class DeliveringBus(FakeBus):
    """A `FakeBus` that also delivers: each handler registered for a message's type is called
    with it, in the emitting thread, before `emit` returns.

    For code that listens for an answer to what it emits (`connector.ConnectorLink` and the
    `FakeRouter` below). `FakeBus` itself only records, and stays that way for the tests that
    count on it. `once` is honoured: its handler hears one message.
    """

    def emit(self, msg: Any) -> None:
        super().emit(msg)
        for handler in list(self.handlers.get(getattr(msg, "msg_type", None), [])):
            handler(msg)

    def once(self, msg_type: str, handler) -> None:
        fired = threading.Lock()  # taken by the first message and never given back

        def first(msg: Any) -> None:
            if not fired.acquire(blocking=False):
                return  # a second delivery that had already read the list of handlers
            self.remove(msg_type, first)
            handler(msg)

        self.on(msg_type, first)


#: "Name the session the request itself carries": the default of `FakeRouter.routed`/`respond`.
_ASKED: Any = object()


class FakeRouter:
    """The hub's home router, scripted: what a skill that asks a household's home is tested with.

    It listens on `bus` for the requests of both dialects (`thalovant.connector.request`,
    `thalovant.home.request`) and does what the router does for the skill, in the emitting
    thread: it says `routed`, then hands over the home's answer, each stamped with the request
    id and the session of the request. The bus must deliver (`DeliveringBus`, or the bus of
    `testing_ovos.skill_harness`).

        bus = DeliveringBus()
        router = FakeRouter(bus)
        link = ConnectorLink(bus, "my-skill.thalovant")
        router.answers["pause"] = {"response_type": "action_done", "speech_key": "music_paused"}
        outcome = link.ask(FakeRouter.stamped("pause", links={"sonos": "online"}), "sonos", "pause")

    What it does with a request is `mode`:

    * `"answer"` (the default): `routed`, then the answer: the next of `script`, else the one
      `answers` holds for the request's verb, else `default`, else a plain success;
    * `"routed"`: `routed`, and the home never answers (the skill's own wait runs out);
    * `"silent"`: nothing at all (a hub with no router);
    * `"hold"`: nothing until the test says so with `routed(request)` and `respond(request,
      ...)`: requests that cross, an answer that comes after the wait ended, a forged one.

    An entry of `script` may also be one of those mode names, for that one request. `delay`
    makes the answer come that many seconds after `routed` (a late answer). `session` stamps
    everything with another session's id (an answer that is not this turn's).

    Like the router, it refuses a request that was not forwarded from an utterance it stamped
    (no `device` under the dialect's context key, or no `peer`): `not_available`. And it says
    nothing at all to a request without an id. `requests` keeps every request it received.
    """

    MODES = ("answer", "routed", "silent", "hold")

    def __init__(self, bus: Any):
        from thalovant_skillkit import connector

        self.bus = bus
        self.requests: list[Any] = []
        self.mode = "answer"
        self.default: dict | None = None
        self.answers: dict[str, dict] = {}
        self.script: list[Any] = []
        self.delay = 0.0
        self.session: str | None = None
        self._arrived = threading.Condition()
        self._timers: list[threading.Timer] = []
        self._closed = False
        self._namespaces = {ns.request: ns for ns in connector.NAMESPACES}
        self._handlers = [(ns.request, partial(self._route, ns)) for ns in connector.NAMESPACES]
        for event, handler in self._handlers:
            bus.on(event, handler)

    def close(self) -> None:
        """Stop listening, and drop the answers still waiting for their `delay`."""
        for event, handler in self._handlers:
            self.bus.remove(event, handler)
        with self._arrived:
            self._closed = True
            timers, self._timers = self._timers, []
        for timer in timers:
            timer.cancel()

    # -- what a test reads ----------------------------------------------------------------------

    def wait_for(self, count: int, timeout: float = 5.0) -> list[Any]:
        """The requests received, once there are `count` of them (handlers on other threads)."""
        with self._arrived:
            assert self._arrived.wait_for(lambda: len(self.requests) >= count, timeout), (
                f"only {len(self.requests)} of {count} requests reached the router")
            return list(self.requests)

    def last(self) -> Any:
        """The request received last."""
        assert self.requests, "nothing was sent to the router"
        return self.requests[-1]

    # -- what the router sends ------------------------------------------------------------------

    def _context(self, ns: Any, request: Any, session_id: Any, request_id: str | None) -> dict:
        """The context the router puts on what it sends the skill for `request`."""
        if session_id is _ASKED:
            session_id = self.session
        if session_id is None:
            # The session of the request itself; a bus client stamps `default` where none is.
            session = (getattr(request, "context", None) or {}).get("session")
            session_id = session.get("session_id") if isinstance(session, dict) else None
            session_id = session_id if isinstance(session_id, str) and session_id else "default"
        stamp = {"request_id": request_id or request.data.get("request_id"),
                 "session_id": session_id}
        return {"source": ns.router, "destination": "skills", ns.stamp: stamp}

    def routed(self, request: Any, *, session_id: Any = _ASKED) -> None:
        """Say that `request` went to the household's link."""
        ns = self._namespaces[request.msg_type]
        self.bus.emit(_new_message(ns.routed, {"request_id": request.data.get("request_id")},
                                   self._context(ns, request, session_id, None)))

    def respond(self, request: Any, answer: dict | None = None, *, session_id: Any = _ASKED,
                request_id: str | None = None, stamp: bool = True) -> None:
        """Hand the skill an answer to `request`: `answer`, or a plain success.

        An answer that names no `origin` gets the dialect's own (`connector`, with the connector
        asked, or `home_assistant`), as the router writes it. The overrides make the answers a
        skill must NOT take: `session_id` stamps another session, `request_id` names another
        request (in the data and in the stamp), `stamp=False` leaves the router's stamp out.
        """
        ns = self._namespaces[request.msg_type]
        data: dict[str, Any] = {"request_id": request_id or request.data.get("request_id")}
        if ns.name == "connector":
            data.update(origin="connector", response_type="action_done")
            if isinstance(request.data.get("connector"), str):
                data["connector"] = request.data["connector"]
        else:
            data.update(origin="home_assistant", response_type="action_done", speech="",
                        continue_conversation=False)
        data.update(answer or {})
        context = self._context(ns, request, session_id, request_id)
        if not stamp:
            del context[ns.stamp]
        self.bus.emit(_new_message(ns.response, data, context))

    @staticmethod
    def hub_error(code: str, delivered: bool | None = None) -> dict:
        """One of the router's OWN answers (`origin: "hub"`): `not_linked`, `agent_unavailable`
        (with `delivered`: whether the request had been sent home before the link dropped),
        `busy`, `not_available`, `invalid_request`, `unsupported` or `timeout`."""
        answer: dict[str, Any] = {"origin": "hub", "response_type": "error", "error_code": code}
        if delivered is not None:
            answer["delivered"] = delivered
        return answer

    @staticmethod
    def stamped(text: str = "", *, device: str = "7", links: dict | None = None,
                home: str = "unavailable", session: str | None = None, lang: str = "en-US",
                **data: Any):
        """An utterance as it reaches a skill on a hub: `message(...)` and what the router wrote.

        `device` is the speaking device's id. `links` is its household's link per connector
        (`{"sonos": "online"}`), `home` its Home Assistant link; both as `device.link_state`
        reads them. Two households can share a `session`: pass the same one.
        """
        session = session or f"session-{device}"
        who = {"device": device, "device_name": f"client-{device}"}
        context = {
            "peer": f"voice::{device}::client-{device}::{session}",
            "thalovant_home": {"link": home, **who},
            "thalovant_connector": {"link": dict(links or {}), **who},
        }
        return message(text, lang=lang, session={"session_id": session, "lang": lang},
                       context=context, **data)

    # -- routing --------------------------------------------------------------------------------

    def _route(self, ns: Any, request: Any) -> None:
        """Record one request and do with it what `script` or `mode` says."""
        with self._arrived:
            self.requests.append(request)
            self._arrived.notify_all()
        data = getattr(request, "data", None) or {}
        context = getattr(request, "context", None) or {}
        if not isinstance(data.get("request_id"), str) or not data["request_id"]:
            return  # nothing to tie an answer to: the router says nothing
        step = self.script.pop(0) if self.script else None
        mode = step if isinstance(step, str) else self.mode
        if mode not in self.MODES:
            raise ValueError(f"not a mode of the fake router: {mode!r}")
        if mode in ("silent", "hold"):
            return
        stamp = context.get(ns.stamp)
        if not (isinstance(stamp, dict) and isinstance(stamp.get("device"), str)
                and isinstance(context.get("peer"), str)):
            # Not forwarded from an utterance the router stamped: it is never sent home.
            self.respond(request, self.hub_error("not_available"))
            return
        self.routed(request)
        if mode == "routed":
            return
        answer = step if isinstance(step, dict) else None
        if answer is None:
            answer = self.answers.get(data.get("verb"), self.default)
        with self._arrived:  # the lock close() takes: no answer is started after it
            if self._closed:
                return  # closed by what heard `routed`: the scripted answer is dropped too
            if self.delay > 0:
                timer = threading.Timer(self.delay, self.respond, (request, answer))
                timer.daemon = True
                self._timers.append(timer)
                timer.start()
                return
        self.respond(request, answer)


def _new_message(msg_type: str, data: dict, context: dict):
    """A bus `Message` when the bus client is installed, else the plain stand-in."""
    if _Message is not None:
        return _Message(msg_type, data, context)
    return _PlainMessage(msg_type, data, context)  # pragma: no cover - no bus client installed


def unflagged_questions(messages: Any, allow: tuple = ()) -> list[str]:
    """Spoken lines that end in a question mark but were not sent as questions.

    `messages` is a bus that records (`FakeBus`) or the messages it recorded.
    Such a line is a question the device does not listen after: either send it
    with `expect_response=True`, or, when it is rhetorical, name it in `allow`
    (the whole line, or a compiled pattern searched in it).
    """
    from thalovant_skillkit.speech import ends_in_question

    if isinstance(allow, str):
        raise TypeError("allow is a list of lines or patterns, not one string")
    found: list[str] = []
    for sent in getattr(messages, "emitted", messages):
        if getattr(sent, "msg_type", None) not in FakeBus.SPEAK_TYPES:
            continue
        data = getattr(sent, "data", None) or {}
        said = str(data.get("utterance") or "")
        if data.get("expect_response") or not ends_in_question(said, data.get("lang")):
            continue
        if any(said == one if isinstance(one, str) else one.search(said) for one in allow):
            continue
        if said not in found:
            found.append(said)
    return found


def assert_questions_flagged(messages: Any, allow: tuple = ()) -> None:
    """Fail when a spoken question was sent without `expect_response`."""
    found = unflagged_questions(messages, allow)
    assert not found, (
        "spoken without expect_response, so the device does not listen for an answer "
        f"(allow a rhetorical line explicitly): {found!r}")


class FakeRecordStore:
    """A `RecordStore` over an in-memory backend, for a skill's unit tests.

    It behaves like the real one with a database set up (diff saves, per-owner
    records, `load_all`, `load_owner`, `replace_owner`, `migrate_legacy`) and
    needs no Redis or PostgreSQL. `backend` is the dict-backed store behind it:
    `backend.calls` counts the calls made, `backend.data` holds the stored JSON
    by owner key, and `backend.fail = OSError("down")` makes it raise, to try
    the skill with a database that is down.

        store = FakeRecordStore("alarm")
        skill._state_store = lambda: store
    """

    def __new__(cls, scope: str = "fake", *, owner_field: str = "owner", id_field: str = "id",
                settings: dict | None = None, backend: Any = None):
        from thalovant_skillkit.records import MemoryBackend, RecordStore

        backend = backend if backend is not None else MemoryBackend()
        store = RecordStore(
            scope, settings or {}, env_prefix="THALOVANT_FAKE_RECORDS", default_key="records",
            owner_field=owner_field, id_field=id_field, backends=[backend],
        )
        store.backend = backend
        return store

