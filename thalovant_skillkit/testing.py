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

