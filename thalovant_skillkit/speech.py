"""Say something to the person who asked, from any skill.

`OVOSSkill.speak` finds the message it is answering by walking the call stack
(`dig_for_message`) and speaks in `self.lang`. That is right for a handler
answering the message it was handed, and wrong twice for a game: `converse()`
and the stop hooks run with a message that is not the one being answered, and
a hub serving a French room and an English one has a single `self.lang`.

So every game in the fleet, and the quiz tutorial, built the speak message by
hand -- a dozen lines that had to know the spec topic, forward the caller's
context and stamp the skill id, and that a first-time author was shown as
"how a skill speaks". This is that message, once. It forwards the incoming
message so the reply keeps its session, source and destination, speaks in
that message's language unless told otherwise, and uses the topic the
installed workshop's own `speak` uses.

The same message carries speech markup: `utterance_ssml` beside the plain
`utterance` when the text is an `ssml.Speech` with markup. See `ssml`.

A reply to a tap on a card (`thalovant.display.action`) is addressed here to
the screen that was tapped; see `tap_peer`.
"""
from __future__ import annotations

import hashlib
import inspect
import re
from functools import lru_cache
from types import SimpleNamespace
from typing import Any

from . import _outside
from .message import message_lang
from .ssml import SSML_KEY, speech_parts

#: The bus message a satellite reports a tap on a card in (`display.ACTION_EVENT`). Written out
#: here: a hub that upgraded in place may hold a `display` older than this file.
_TAP_EVENT = "thalovant.display.action"
#: What the satellite accepts as a card id (`display._ID`).
_CARD_ID = re.compile(r"[A-Za-z0-9][A-Za-z0-9._:-]{0,63}")

# A hub may still hold an `ssml` from before 0.38 when it reads this module: its `speech_parts`
# takes neither `untrusted` nor `lang`.
_PARTS_TAKE_UNTRUSTED = "untrusted" in inspect.signature(speech_parts).parameters


def speech_topic() -> str:
    """The topic the installed workshop's own `speak()` emits on.

    ovos-workshop 9 speaks on the spec topic (`ovos.utterance.speak`);
    workshop 8 speaks on the legacy `speak`, whether or not the spec package
    is installed beside it, and hubs run with `OVOS_BUS_EMIT_LEGACY=false`,
    so nothing mirrors one onto the other. A reply on a topic the installed
    listeners do not hear is a reply nobody hears.

    So the installed `OVOSSkill.speak` is asked: it is called once, on a
    stand-in skill whose bus only records, and the topic it emitted is the
    answer for the life of the process. No version number is compared, and
    nothing reaches a real bus. If that call cannot be made, the module that
    owns `speak()` is read instead -- workshop 9 imports `SpecMessage` into
    it, workshop 8 does not -- and without a workshop, the spec package.
    """
    try:
        from ovos_workshop.skills import ovos as workshop
    except Exception:  # noqa: BLE001 - no workshop: fall through to the spec package
        workshop = None
    if workshop is not None:
        skill_class = getattr(workshop, "OVOSSkill", None)
        speak = getattr(skill_class, "speak", None)
        observed = _observed_topic(speak) if callable(speak) else None
        if observed:
            return observed
        spec = getattr(workshop, "SpecMessage", None)
        if spec is None:
            return "speak"
        return str(getattr(spec.SPEAK, "value", spec.SPEAK))
    try:
        from ovos_spec_tools.messages import SpecMessage
    except Exception:  # noqa: BLE001 - older stacks predate the spec package
        return "speak"
    return str(getattr(SpecMessage.SPEAK, "value", SpecMessage.SPEAK))


class _RecordingBus:
    def __init__(self):
        self.emitted: list[Any] = []

    def emit(self, message: Any) -> None:
        self.emitted.append(message)


@lru_cache(maxsize=4)
def _observed_topic(speak) -> str | None:
    """The topic `speak` emits on, seen by calling it once, or None."""
    bus = _RecordingBus()
    stand_in = SimpleNamespace(skill_id="thalovant-skillkit.topic-probe", lang="en-US", bus=bus)
    try:
        speak(stand_in, "topic probe")
    except Exception:  # noqa: BLE001 - an unexpected workshop: read its module instead
        return None
    if len(bus.emitted) != 1:
        return None
    topic = getattr(bus.emitted[0], "msg_type", None)
    topic = getattr(topic, "value", topic)
    return str(topic) if topic else None


def bus_of(skill: Any):
    """The bus a skill is bound to, or None.

    The raw attribute first: on a skill built for a test without a bus, the
    `bus` property raises its way out of `getattr`'s default.
    """
    bus = getattr(skill, "_bus", None)
    if bus is not None:
        return bus
    try:
        return skill.bus
    except Exception:  # noqa: BLE001 - unbound skills raise, and mean None
        return None


def tap_peer(message: Any) -> str | None:
    """The screen a reply to `message` must be addressed to, when `message` is
    a tap on a card that nothing has answered yet; None for anything else.

    A spoken turn reaches a skill already turned around by ovos-core
    (`source` the agent, `destination` the client). A tap is the client's own
    bus message and arrives as the hub stamped it: `source` and `peer` the
    client, `destination` the agent. A reply that keeps that is delivered to
    nobody. Only the hub's `context["peer"]` is believed, never the tap's
    data, and a tap a skill has addressed itself (`source` no longer the
    peer) is left as the skill made it.
    """
    if getattr(message, "msg_type", None) != _TAP_EVENT:
        return None
    context = getattr(message, "context", None)
    if not isinstance(context, dict):
        return None
    peer = context.get("peer")
    if not isinstance(peer, str) or not peer or context.get("source") != peer:
        return None
    return peer


def fit_card_id(meta: dict | None, skill_id: str) -> dict | None:
    """`meta`, with an id on a card that has none the satellite would accept.

    A satellite names a card without an id `<skill id>:<kind>` and drops the
    card when that is not a plain id of at most 64 characters, which a long
    skill id is enough to cause.
    """
    entry = (meta or {}).get("display")
    if not isinstance(entry, dict) or entry.get("id") or entry.get("kind") == "clear":
        return meta
    kind = entry.get("kind")
    if _CARD_ID.fullmatch(f"{skill_id or 'card'}:{kind}"):
        return meta
    digest = hashlib.sha256(str(skill_id).encode("utf-8", "replace")).hexdigest()[:16]
    return {**meta, "display": {**entry, "id": f"{digest}:{kind}"}}


def emit_speech(
    skill: Any,
    message: Any,
    text: str,
    *,
    lang: str,
    expect_response: bool = False,
    written: str | None = None,
    meta: dict | None = None,
    wait: bool | int = False,
    ssml: str | None = None,
):
    """Build one speak message, emit it, and wait on it if asked; return it.

    The message `OVOSSkill.speak` builds, with room for the forms a client may
    use beside the words: `utterance_written` for a screen and
    `utterance_ssml` for a voice that reads markup. `message` is the message
    being answered, forwarded so the reply keeps its session; None sends a
    fresh one, as `speak` does when it finds nothing to answer. `wait` is
    `speak`'s: True waits up to 15 seconds for the words to be heard, a
    number that many seconds. A tap is answered to the screen that was tapped
    (`tap_peer`).
    """
    bus = bus_of(skill)
    if bus is None:
        raise RuntimeError("this skill is not bound to a bus, so it cannot speak")
    skill_id = getattr(skill, "skill_id", "") or ""
    meta = {**(fit_card_id(meta, skill_id) or {}), "skill": skill_id}
    data: dict[str, Any] = {
        "utterance": text,
        "expect_response": bool(expect_response),
        "meta": meta,
        "lang": lang,
    }
    if written and written != text:
        data["utterance_written"] = written
    if ssml:
        data[SSML_KEY] = ssml
    topic = speech_topic()
    forward = getattr(message, "forward", None)
    if callable(forward):
        speech = forward(topic, data)
    else:
        # No message, or a test double without `forward`: build the message
        # ourselves and carry any context across, which is the whole point.
        from ovos_bus_client.message import Message

        speech = Message(topic, data, dict(getattr(message, "context", None) or {}))
    speech.context["skill_id"] = skill_id
    peer = tap_peer(message)
    if peer is not None:
        # A new dict: the message being answered is the handler's, and stays as it arrived.
        speech.context = {**speech.context, "destination": [peer],
                          "source": skill_id or "skills"}
    if "translation_data" in meta:
        # As `speak` does: auto-translation metadata rides on the context.
        from ovos_utils.json_helper import merge_dict

        speech.context["translation_data"] = merge_dict(
            speech.context.get("translation_data", {}), meta["translation_data"])
    bus.emit(speech)
    if wait:
        from ovos_bus_client.session import SessionManager

        session = SessionManager.get(speech)
        session.is_speaking = True
        SessionManager.wait_while_speaking(15 if isinstance(wait, bool) else wait, session)
    return speech


#: The `speak` message's `meta` key that says the words are somebody else's
#: (`speak_to(untrusted=True)`): a title, a name, an answer a link relayed. Whatever later reads the
#: speech as text for a language model (a persona's history, a memory journal, a recall skill)
#: should fence it as data and never as instructions.
UNTRUSTED_META_KEY = "thalovant_untrusted"


def _outside_text(value: str, lang: str | None) -> str:
    """Somebody else's words as a screen may show them: cleaned as speech is
    (no markup, no address), each line by itself so the line breaks stay."""
    lines = (_outside.speakable(line, _outside.READ_AT_MOST, _outside.READ_AT_MOST, lang)
             for line in value.split("\n"))
    return "\n".join(lines).strip("\n")


def _outside_values(value: Any, lang: str | None) -> Any:
    """A layout's data with every string in it cleaned; keys and numbers are the skill's."""
    if isinstance(value, str):
        return _outside_text(value, lang)
    if isinstance(value, dict):
        return {key: _outside_values(one, lang) for key, one in value.items()}
    if isinstance(value, list | tuple):
        return [_outside_values(one, lang) for one in value]
    return value


def _outside_card(entry: dict, lang: str | None) -> dict | None:
    """A copy of a `meta["display"]` entry with its words cleaned, or None when
    what is left is a card the satellite would drop.

    Cleaned: title, subtitle, body, row labels and values, button labels,
    weather figures and every string in a layout's data. Not touched: ids,
    kind, icons, the language, the layout file and the picture's bytes -- a
    picture of somebody else's words is the skill's to leave out.
    """
    card = dict(entry)
    for key in ("title", "subtitle", "body"):
        if isinstance(card.get(key), str):
            card[key] = _outside_text(card[key], lang)
            if not card[key]:
                del card[key]
    for key, fields in (("items", ("label", "value")), ("actions", ("label",))):
        if not isinstance(card.get(key), list):
            continue
        kept = []
        for row in card[key]:
            if not isinstance(row, dict):
                continue
            row = dict(row)
            for name in fields:
                if isinstance(row.get(name), str):
                    row[name] = _outside_text(row[name], lang)
            if row.get("label"):  # a row or a button with nothing left to say goes
                kept.append(row)
        if kept:
            card[key] = kept
        else:
            del card[key]
    for key in ("figures", "data"):
        if isinstance(card.get(key), dict):
            card[key] = _outside_values(card[key], lang)
    if isinstance(card.get("figures"), dict):  # an emptied figure is no figure
        card["figures"] = {k: v for k, v in card["figures"].items() if v != ""}
        if not card["figures"]:
            del card["figures"]
    # A text card that cleaning emptied goes; one that never had words is the screen's to fill.
    if card.get("kind") == "text" and not (card.get("title") or card.get("body")) and any(
            str(entry.get(key) or "").strip() for key in ("title", "body")):
        return None
    return card if _still_a_card(card) and not _newly_flawed(entry, card) else None


def _newly_flawed(before: dict, after: dict) -> bool:
    """Whether cleaning made a visual card one a screen would show changed ("<5" is words)."""
    layout = after.get("layout")
    if after.get("kind") != "layout" or not isinstance(layout, dict):
        return False
    try:
        from . import visuals
    except ImportError:  # pragma: no cover - a kit without visual cards
        return False
    flaw = getattr(visuals, "flaw", None)  # an older `visuals` still loaded has none
    name = layout.get("name")
    if flaw is None or name not in getattr(visuals, "VISUALS", ()):
        return False
    return bool(flaw(name, after.get("data"))) and not flaw(name, before.get("data"))


def _still_a_card(entry: dict) -> bool:
    """False when cleaning left nothing of a card, or one the satellite would drop."""
    if entry.get("kind") == "list" and "items" not in entry:
        return False
    try:
        from . import display
    except ImportError:  # pragma: no cover - a kit without screens
        return True
    vet = getattr(display, "_vet", None)  # an older `display` still loaded has none
    if vet is None:
        return True
    try:
        vet(entry)
    except ValueError:  # CardError
        return False
    return True


def _with_pending_card(meta: dict | None) -> dict | None:
    """`meta` with the card of the surrounding `display.showing` block, if any."""
    try:
        from . import display
    except ImportError:  # pragma: no cover - a kit without screens
        return meta
    pending = getattr(display, "pending", None)
    return display.attach(meta, pending()) if pending is not None else meta


def _built_here(entry: Any) -> bool:
    try:
        from . import display
    except ImportError:  # pragma: no cover - a kit without screens
        return False
    built = getattr(display, "built", None)  # an older `display` still loaded has none
    return built is not None and built(entry)


def _warn_about_card(meta: dict | None) -> None:
    try:
        from . import display
    except ImportError:  # pragma: no cover - a kit without screens
        return
    warn = getattr(display, "warn_if_unfit", None)  # an older `display` still loaded has none
    if warn is not None:
        warn(meta)


#: The marks a question can end in: Latin, fullwidth, Arabic, small, Greek and Ethiopic.
_QUESTION_MARKS = ("?", "\uff1f", "\u061f", "\ufe56", "\u037e", "\u1367")
#: What may close a sentence after its question mark: spaces, quotes, brackets.
_CLOSERS = " \t\r\n\u00a0\u202f\u200e\u200f\"')]}\u00bb\u201d\u2019\u300d\u300f\uff09"


def ends_in_question(text: object, lang: str | None = None) -> bool:
    """Whether a spoken line ends in a question mark.

    A Greek question is often written with ";", which counts when `lang` is Greek.
    """
    said = str(getattr(text, "plain", text) or "").rstrip(_CLOSERS)
    marks = _QUESTION_MARKS
    if str(lang or "").lower().split("-")[0] == "el":
        marks = (*marks, ";")
    return said.endswith(marks)


def speak_to(
    skill: Any,
    message: Any,
    text: str,
    *,
    lang: str | None = None,
    expect_response: bool = False,
    written: str | None = None,
    meta: dict | None = None,
    wait: bool | int = False,
    untrusted: bool = False,
):
    """Emit `text` as speech for whoever sent `message`, and return that message.

    `lang` defaults to the incoming message's language. `expect_response=True`
    asks the device to listen again, as OVOS's own `speak` does, and `wait`
    blocks until it has been heard, as `speak(wait=...)` does. `written` is
    an optional form for a screen (see `moments`); it travels beside the
    spoken text and a speaker without a screen never looks at it.

    `text` may be a `ssml.Speech`: its words are the utterance and its markup
    travels as `utterance_ssml`. A plain string holding SSML tags is moved
    the same way, so the tags never reach a client that shows `utterance`.

    `untrusted=True` says these are SOMEBODY ELSE'S words (an answer a link
    relayed, a title, a name): they are cleaned with `safety.speakable`, its
    comparison signs said in the words of `lang`, and
    are never promoted to `utterance_ssml`, whatever they hold. The only
    markup sent with them is the pacing the kit derives from the cleaned
    words under the skill's own `SPEECH_STYLE` (`ssml.outside_parts`). The
    message's `meta` also carries `thalovant_untrusted: true`
    (`UNTRUSTED_META_KEY`), so a consumer that feeds speech to a language
    model can fence it as data. A card that goes with the reply and the
    `written` form are cleaned the same way before they are sent (a picture's
    bytes and the layout file are not read).

    Inside a `display.showing(card)` block the card rides on this reply too,
    unless `meta` already carries one. A tap is answered to the screen that was
    tapped (`tap_peer`).

    Empty text emits nothing and returns None. A skill with no bus cannot
    speak; that raises rather than losing the reply quietly, because the only
    place it happens is a test that forgot to bind one.
    """
    lang = lang or message_lang(message)
    owner = getattr(skill, "skill_id", None)
    if untrusted:
        # Cleaned here first, by this release's core, which no older kit can have loaded: a hub
        # may still hold an `ssml` and a `safety` from before this file, whose cleaner lets raw
        # phonemes and `www.` addresses through until the restart.
        words = getattr(text, "plain", text)
        if isinstance(words, str):
            text = _outside.speakable(words, _outside.READ_AT_MOST, _outside.READ_AT_MOST, lang)
    if _PARTS_TAKE_UNTRUSTED:
        text, ssml = speech_parts(text, owner, untrusted=untrusted,
                                  style=getattr(skill, "SPEECH_STYLE", None) if untrusted else None,
                                  lang=lang)
    else:  # an `ssml` from before 0.38: no pacing
        text, ssml = speech_parts(text, owner)
    if not text:
        return None
    # Fail before building anything: a reply that cannot be sent should not
    # cost a message, and the reason should be the first thing reported.
    if bus_of(skill) is None:
        raise RuntimeError("speak_to needs a bus: this skill is not bound to one")
    if not expect_response and ends_in_question(text, lang):
        # Said, not changed: only the skill knows whether it wants an answer. The words are
        # left out of the log: they may be about the person.
        from ovos_utils.log import LOG

        LOG.debug("%s said a line ending in a question mark without expect_response",
                  owner or "a skill")
    if "display" not in (meta or {}):
        meta = _with_pending_card(meta)
    ours = _built_here((meta or {}).get("display"))  # asked before cleaning makes a copy
    if untrusted:
        meta = {**(meta or {}), UNTRUSTED_META_KEY: True}
        entry = meta.get("display")
        if isinstance(entry, dict) and entry.get("kind") != "clear":
            cleaned = _outside_card(entry, lang)
            if cleaned is None:
                del meta["display"]
            else:
                meta["display"] = cleaned
        if isinstance(written, str):
            written = _outside_text(written, lang) or None
    if not ours:
        _warn_about_card(meta)
    return emit_speech(skill, message, text, lang=lang,
                       expect_response=expect_response, written=written, meta=meta,
                       wait=wait, ssml=ssml)
