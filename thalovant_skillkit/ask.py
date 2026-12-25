"""Ask a question, say what answers to expect, and be patient about silence.

A satellite keeps its microphone open, without a wake word, after a reply sent
with `expect_response`. `Asker` sends such a question, tells the device what the
player is likely to say, remembers per session what was asked, and, when a skill
opts in with `Patience`, says one reminder if nobody answers and then closes.

    self.asker = Asker(self)
    self.asker.ask(message, "Heads or tails?", answers=("heads", "tails"),
                   patience=Patience(reminder=line("take_your_time", lang),
                                     lapse=line("lapse", lang)))
    ...
    self.asker.answered(message)     # the answer came: forget the question

The wire, shared with the satellite:

* `data.expect_response` marks a question.
* `data.meta["expect"] = {"answers": [...]}` are phrases the player is likely to
  say, at most `MAX_ANSWERS` of at most `MAX_ANSWER_CHARS` characters.
* `context["answering"] = true` is on an utterance heard in the window the
  question opened (`answering`). The client writes it: tune with it, never
  allow anything because of it.
* `context["answer_window_ms"]` is on an utterance from a device that will
  listen for an answer, and says for how long (`answer_window`). Only such a
  device is reminded.
* A reminder forwards the message that led to the question, so the device opens
  its window again for it.
* `recognizer_loop:audio_output_end` for the session, which a device sends,
  restarts the wait from when the words really ended.
* `data.meta["expect"]["idle"] = true` marks a reminder or a closing line: a
  device that has heard somebody since drops it unsaid.
"""
from __future__ import annotations

import copy
import re
import threading
from collections.abc import Callable, Iterable
from dataclasses import dataclass
from pathlib import Path
from time import monotonic
from typing import Any

from . import _outside
from . import display as display_module
from . import speech as speech_module
from . import ssml as ssml_module
from .locale import SkillResources
from .message import context_of, message_lang
from .speech import UNTRUSTED_META_KEY, bus_of, speak_to
from .ssml import looks_like_ssml

#: The `speak` message's `meta` key for the answers to expect.
EXPECT_KEY = "expect"
MAX_ANSWERS = 12
MAX_ANSWER_CHARS = 60
#: The context key a device declares its answer window under, in milliseconds.
WINDOW_KEY = "answer_window_ms"
#: What a declaration may say, in milliseconds; anything else is no declaration.
WINDOW_RANGE = (1000, 30000)
#: The window assumed for a device that declared none (`Patience.everywhere`).
ANSWER_WINDOW = 15.0
#: Added to the window: an answer begun in time still has to be said and heard.
ANSWER_MARGIN = 3.0
#: About how fast a voice reads; slower for scripts that pack a word in a character.
CHARS_PER_SECOND = 14.0
DENSE_CHARS_PER_SECOND = 6.0
#: No reminder is ever scheduled further ahead than this.
LONGEST_DELAY = 180.0

#: What the kit can say itself, in the languages somebody wrote it in.
LINES = ("take_your_time", "lapse", "didnt_catch")

_ANSWERED_TOPICS = ("recognizer_loop:utterance",)
_STOP_TOPICS = ("mycroft.stop", "ovos.stop")
#: A device says it has finished playing: what OVOS's `speak(wait=True)` waits on.
_PLAYED_TOPICS = ("recognizer_loop:audio_output_end",)
#: An end heard before this much of the estimated speech is an earlier line's.
_EARLIEST_END = 0.5
_LINE_RESOURCES = SkillResources(Path(__file__).parent / "shared_dialog")
_BREAK = re.compile(r"<break\b[^>]*?\btime\s*=\s*[\"']\s*([0-9]*\.?[0-9]+)\s*(ms|s)\s*[\"']")
_DENSE = re.compile("[฀-๿぀-ヿ㐀-䶿一-鿿가-힯"
                    "豈-﫿]")


def answering(message: Any) -> bool:
    """Whether the device says this was heard in the window a question opened."""
    return context_of(message).get("answering") is True


def answer_window(message: Any) -> float | None:
    """How many seconds the device says it waits for an answer to start, or None.

    None is a client that opens no microphone for a question: a chat, an older
    device. The client writes this, so it times things and allows nothing.
    """
    value = context_of(message).get(WINDOW_KEY)
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    low, high = WINDOW_RANGE
    return value / 1000.0 if low <= value <= high else None


def expected_answers(answers: Iterable[str], lang: str | None = None) -> list[str]:
    """`answers` as they may be sent to a device.

    Each is cleaned as outside text is (`safety.speakable`'s core: no markup, no
    address), since a choice is often what a remote service sent. Empty, repeated
    and over-long ones are left out, not cut, and only the first `MAX_ANSWERS`
    are kept: put the likeliest first.
    """
    if isinstance(answers, str):
        raise TypeError("answers is a list of phrases, not one string")
    kept: list[str] = []
    seen: set[str] = set()
    for answer in answers:
        if len(kept) >= MAX_ANSWERS:
            break
        if not isinstance(answer, str):
            continue
        said = " ".join(_outside.speakable(
            answer, _outside.READ_AT_MOST, _outside.READ_AT_MOST, lang).split())
        if said and len(said) <= MAX_ANSWER_CHARS and said.casefold() not in seen:
            seen.add(said.casefold())
            kept.append(said)
    return kept


def expect_meta(answers: Iterable[str], lang: str | None = None,
                meta: dict | None = None) -> dict | None:
    """`meta` with the answers to expect, everything else in it kept.

    For a skill that sends its own question; `Asker.ask` does this. Send the
    result only with `expect_response=True`.
    """
    kept = expected_answers(answers, lang)
    if not kept:
        return meta
    return {**(meta or {}), EXPECT_KEY: {"answers": kept}}


def speech_seconds(text: str) -> float:
    """About how long `text` takes to say, its `<break>` pauses included.

    `text` is a string, SSML in a string included, or an `ssml.Speech`. An
    estimate, used until a device says the words ended (`Asker.played`).
    """
    plain = getattr(text, "plain", None)
    markup = getattr(text, "ssml", None)
    if plain is None:
        # Every character is counted, tags too: a `<sub alias>` is said, and a tag is
        # short. Its pauses count only where `speak_to` sends it as markup.
        plain = str(text or "")
        if looks_like_ssml(plain) and _sent_as_markup(plain):
            markup = plain
    plain = str(plain or "")
    dense = len(_DENSE.findall(plain))
    seconds = (len(plain) - dense) / CHARS_PER_SECOND + dense / DENSE_CHARS_PER_SECOND
    for value, unit in _BREAK.findall(markup or ""):
        seconds += float(value) / (1000.0 if unit == "ms" else 1.0)
    return seconds


def _sent_as_markup(text: str) -> bool:
    """Whether `speak_to` sends SSML written in a plain string as markup, as
    `ssml.speech_parts` decides: only when it parses."""
    inner = getattr(ssml_module, "_inner", None)
    parses = getattr(ssml_module, "_well_formed", None)
    try:
        return bool(inner and parses and parses(inner(text)))
    except Exception:  # noqa: BLE001 - not markup that is sent, then
        return False


def _said_seconds(text: Any, untrusted: bool, lang: str | None) -> float:
    """`speech_seconds` of what `speak_to` says: somebody else's words are cleaned,
    and none of their tags is a pause."""
    if not untrusted:
        return speech_seconds(text)
    words = str(getattr(text, "plain", text) or "")
    return speech_seconds(_outside.speakable(words, _outside.READ_AT_MOST,
                                             _outside.READ_AT_MOST, lang))


def line(name: str, lang: str) -> str | None:
    """A kit line (`LINES`) in `lang`'s own language, or None.

    None rather than English: say your own line, or nothing.
    """
    matching = _LINE_RESOURCES.matching_langs(lang)
    for candidate in matching:
        found = _LINE_RESOURCES.lines(candidate, "dialog", f"ask.{name}.dialog")
        if found:
            return found[0]
    return None


@dataclass(frozen=True)
class Line:
    """Words for a reminder or a closing line, with what goes beside them."""

    text: str
    written: str | None = None
    meta: dict | None = None
    untrusted: bool = False


#: Words, a `Line`, or a function called when they are due that returns either,
#: or None to say nothing.
LineSource = str | Line | Callable[[], "str | Line | None"] | None


@dataclass(frozen=True)
class Patience:
    """What to do when a question meets silence: one reminder, then close.

    `reminder` is itself a question: it is sent with `expect_response` and the
    same expected answers. `lapse`, said after the reminder also met silence, is
    not. Either may be None; there is never a second reminder. A function given
    as `reminder` that returns None says the question no longer stands, and
    nothing more is said.

    Nothing is scheduled for a client that declared no answer window
    (`answer_window`): it would not listen for the answer to a reminder. Set
    `everywhere` for words worth saying to such a client too. `window` is how
    long silence lasts before the reminder; None takes the device's own.
    """

    reminder: LineSource = None
    lapse: LineSource = None
    window: float | None = None
    margin: float = ANSWER_MARGIN
    everywhere: bool = False


@dataclass(frozen=True)
class Question:
    """What a session was last asked."""

    text: str
    lang: str
    answers: tuple[str, ...]
    #: Asked again already after a near miss.
    reasked: bool = False


class _CleanCard:
    """A question card that held somebody else's words, kept as `speak_to` sent
    it: cleaned, and marked untrusted wherever it is shown again."""

    def __init__(self, entry: dict):
        self.entry = entry

    def check(self) -> dict:
        # `display.attach` takes it as a card, and records it as built here.
        return dict(self.entry)

    def as_dict(self) -> dict:
        return dict(self.entry)


def _kept_card(display: Any, untrusted: bool, lang: str | None) -> Any:
    """The card to show again with a reminder or a re-ask.

    A card sent with somebody else's words is kept cleaned (`_CleanCard`), so a
    reminder, whose own words are trusted, never shows it raw. None when nothing
    of it would be shown.
    """
    if display is None or not untrusted or isinstance(display, _CleanCard):
        return display
    entry = (display_module.attach(None, display) or {}).get("display")
    if not isinstance(entry, dict):
        return None
    if entry.get("kind") == "clear":
        return display     # nothing in it to clean, as `speak_to` sees it
    clean = getattr(speech_module, "_outside_card", None)
    if clean is None:      # a `speech` from before 0.43.0 still loaded: no card beats a raw one
        return None
    cleaned = clean(entry, lang)
    return None if cleaned is None else _CleanCard(cleaned)


class _State:
    def __init__(self, question: Question, message: Any, meta: dict | None,
                 untrusted: bool, patience: Patience | None, expires: float,
                 display: Any = None):
        self.question = question
        self.message = message
        self.meta = meta
        self.untrusted = untrusted
        self.patience = patience
        self.expires = expires
        #: The question's card: a reminder keeps it on screen. Cleaned already
        #: (`_CleanCard`) when it held somebody else's words.
        self.display = display
        #: Something was heard: no reminder, though the question is remembered.
        self.heard = False
        #: The asker's count when the question was stored (`Asker._arrived`): an utterance
        #: counted before it led to the question, or came before it, and does not silence it.
        self.asked = 0
        #: The count of the latest utterance that came before this question and found it in
        #: place: it does not silence this one, and it does silence an earlier question that
        #: was still being sent and is put back over this one (0: none).
        self.missed = 0
        #: The one reminder this question gets was said, before a re-ask or not.
        self.reminded = False
        self.timer: Any = None
        #: Counts the timers set: a callback from a timer since replaced says nothing.
        self.generation = 0
        #: Whether this one has been sent, and whether a newer one took its place
        #: while it was being sent.
        self.sent = False
        self.replaced = False
        #: Somebody else's words were in it (`untrusted`, or the skill's own mark in
        #: `meta`): a reminder carries the mark too.
        self.marked = untrusted
        #: What the running timer is for, when it was set, how long the words
        #: before it should take, and whether the device has said they ended.
        self.stage = ""
        self.armed_at = 0.0
        self.speech = 0.0
        self.played = False

    def silence(self) -> None:
        self.heard = True
        if self.timer is not None:
            self.timer.cancel()
            self.timer = None


def _start_timer(delay: float, due: Callable[[], None]) -> Any:
    timer = threading.Timer(delay, due)
    timer.daemon = True
    timer.start()
    return timer


def _keep(message: Any) -> Any:
    """A copy of `message` for later: the framework may change the live one."""
    try:
        return type(message)(message.msg_type, dict(message.data),
                             copy.deepcopy(message.context))
    except Exception:  # noqa: BLE001 - a double that cannot be rebuilt is kept as it is
        return message


class Asker:
    """The questions one skill has open, one per session.

    Thread safe. Anything heard from a session ends its reminders (the kit
    follows the bus for that), as does a new question, `answered`, a stop and
    `close`. Reminders are timers in this process: a restart forgets them.

    Shutting the skill down closes it: the asker wraps that skill's own
    `default_shutdown`, which is what OVOS calls to unload it.
    """

    def __init__(self, skill: Any, *, max_sessions: int = 256, ttl: float = 600.0,
                 timer: Callable[[float, Callable[[], None]], Any] = _start_timer,
                 clock: Callable[[], float] = monotonic):
        if max_sessions <= 0:
            raise ValueError("max_sessions must be positive")
        self.skill = skill
        self.max_sessions = max_sessions
        self.ttl = float(ttl)
        self._timer = timer
        self._clock = clock
        self._states: dict[str, _State] = {}
        self._lock = threading.RLock()
        #: The order in which utterances and questions came, counted under a lock of its own
        #: that is never held while another is taken.
        self._count = 0
        self._count_lock = threading.Lock()
        self._bus: Any = None
        self._closed = False
        self._close_with(skill)

    def _close_with(self, skill: Any) -> None:
        """Close when `skill` is unloaded: no base class takes the framework's
        name for it, and a skill need not remember to."""
        unload = getattr(skill, "default_shutdown", None)
        if not callable(unload):
            return

        def default_shutdown(*args: Any, **kwargs: Any) -> Any:
            self.close()
            return unload(*args, **kwargs)

        skill.default_shutdown = default_shutdown

    @staticmethod
    def session_key(message: Any) -> str:
        """The session of a message, or of a session id given as itself.

        What a client said: it keeps conversations apart and allows nothing.
        """
        if isinstance(message, str):
            return message.strip() or "default"
        session = context_of(message).get("session")
        value = session.get("session_id") if isinstance(session, dict) else None
        return value.strip() if isinstance(value, str) and value.strip() else "default"

    # -- asking ------------------------------------------------------------

    def ask(self, message: Any, text: str, *, answers: Iterable[str] = (),
            lang: str | None = None, written: str | None = None, meta: dict | None = None,
            untrusted: bool = False, display: Any = None,
            patience: Patience | None = None) -> Any:
        """Say `text` as a question to whoever sent `message`.

        `answers` are the phrases the player is likely to say, likeliest first
        (`expected_answers`). `written`, `meta`, `untrusted` and `display` are
        `speak_to`'s. `message` should be the utterance that led here: a
        reminder forwards it. Returns the message sent, or None when there was
        nothing to say.
        """
        return self._ask(message, text, answers=answers, lang=lang, written=written,
                         meta=meta, untrusted=untrusted, display=display, patience=patience,
                         reasked=False)

    def may_reask(self, message: Any) -> bool:
        """Whether this session has an open question not yet asked again.

        Changes nothing, so a `can_converse` may call it.
        """
        question = self.pending(message)
        return question is not None and not question.reasked

    def reask(self, message: Any, text: str, *, answers: Iterable[str] | None = None,
              lang: str | None = None, written: str | None = None, meta: dict | None = None,
              untrusted: bool = False, display: Any = None,
              patience: Patience | None = None) -> Any:
        """Ask the open question again after a near miss, once.

        Returns None, having said nothing, when there is no open question or it
        was already asked again. `answers`, `lang` and `patience` default to
        the question's own.
        """
        key = self.session_key(message)
        with self._lock:
            state = self._current(key)
            if state is None or state.question.reasked:
                return None
            # Taken now: two near misses at once ask again once.
            state.question = Question(state.question.text, state.question.lang,
                                      state.question.answers, reasked=True)
        return self._ask(
            message, text, answers=state.question.answers if answers is None else answers,
            lang=lang or state.question.lang, written=written, meta=meta, untrusted=untrusted,
            display=state.display if display is None else display,
            patience=state.patience if patience is None else patience,
            reasked=True, previous=state)

    def _ask(self, message: Any, text: str, *, answers: Iterable[str], lang: str | None,
             written: str | None, meta: dict | None, untrusted: bool, display: Any,
             patience: Patience | None, reasked: bool,
             previous: _State | None = None) -> Any:
        lang = lang or message_lang(message)
        kept = tuple(expected_answers(answers, lang))
        meta = expect_meta(kept, lang, meta)
        key = self.session_key(message)
        # A skill that cleans words itself marks them in `meta` (Pop Quiz does).
        marked = untrusted or (isinstance(meta, dict) and meta.get(UNTRUSTED_META_KEY) is True)
        state = _State(Question(str(getattr(text, "plain", text)), lang, kept, reasked),
                       _keep(message), meta, untrusted, patience, self._clock() + self.ttl,
                       _kept_card(display, marked, lang))
        state.marked = marked
        with self._lock:
            if previous is not None:
                if self._states.get(key) is not previous:
                    return None     # closed or replaced while this was prepared
                state.reminded = previous.reminded
            standing = self._states.get(key)
            if standing is not None:
                state.missed = standing.missed  # still owed to a question set aside earlier
            self._replace(key)
            self._prune()
            while len(self._states) >= self.max_sessions:
                self._forget(next(iter(self._states)))
            state.asked = self._arrived()
            self._states[key] = state
        if patience is not None:
            self._follow_bus()
        # Sent outside the lock: the skill's `speak_to` may wait on a lock of its own
        # that another of its threads holds while it asks this asker something.
        try:
            sent = self._send(message, text, lang=lang, expect_response=True, written=written,
                              meta=meta, untrusted=untrusted, display=display)
        except BaseException:
            with self._lock:
                state.sent = True
                if self._states.get(key) is state:
                    self._forget(key)
            raise
        with self._lock:
            state.sent = True
            current = self._states.get(key)
            if sent is None:
                # Nothing was said: a question sent meanwhile keeps its place.
                if current is state:
                    self._forget(key)
                return sent
            if current is not state:
                # Another question was stored while this one was sent. If that one has
                # finished sending, this one reached the room last, and it stands.
                if not (state.replaced and current is not None and current.sent
                        and not self._closed):
                    return sent
                # What silenced the newer one came after this one too, and so did an
                # utterance that came before the newer one but after this one was stored.
                state.heard = state.heard or current.heard or state.asked < current.missed
                state.missed = max(state.missed, current.missed)
                self._forget(key)
                state.replaced = False
                self._states[key] = state
            if (patience is not None
                  and (patience.everywhere or answer_window(state.message) is not None)):
                remind = patience.reminder is not None and not state.reminded
                if remind or patience.lapse is not None:
                    self._arm(key, state, _said_seconds(text, untrusted, lang),
                              "reminder" if remind else "lapse")
        return sent

    def _send(self, message: Any, text: str, *, display: Any = None,
              **options: Any) -> Any:
        # Only what was asked for is passed on: an older kit's `speak_to` takes no more.
        options = {name: value for name, value in options.items()
                   if value not in (None, False) or name == "expect_response"}
        if isinstance(display, _CleanCard):
            # Somebody else's words are on the card, whoever wrote the line it goes with.
            options["meta"] = {**(options.get("meta") or {}), UNTRUSTED_META_KEY: True}
        own = getattr(self.skill, "speak_to", None)
        if callable(own):
            if display is not None:
                options["display"] = display
            return own(message, text, **options)
        if display is not None:
            # The module's `speak_to` takes no card: it rides in the meta.
            options["meta"] = display_module.attach(options.get("meta"), display)
        return speak_to(self.skill, message, text, **options)

    # -- what was asked, and what ends it ----------------------------------

    def pending(self, message: Any) -> Question | None:
        """The question this session was last asked and nothing has closed."""
        with self._lock:
            state = self._current(self.session_key(message))
            return None if state is None else state.question

    def answered(self, message: Any) -> Question | None:
        """The question is done with: forget it and say no reminder."""
        key = self.session_key(message)
        with self._lock:
            state = self._current(key)
            self._forget(key)
            return None if state is None else state.question

    #: A stop, a game over: the same thing, said for the reader.
    cancel = answered

    def heard(self, message: Any) -> None:
        """Something was heard from this session: no reminder will follow.

        The question is still remembered, for `may_reask`. The kit calls this
        for every utterance on the bus. An utterance silences the questions asked
        before this call began, not one asked while it waited for the asker: that
        one is the question the utterance led to. It is kept for an earlier question
        that was still being sent then: put back, that one gets no reminder.
        """
        # Counted before the lock is taken: this handler may wait for it while the
        # handler the same utterance led to asks the next question.
        arrived = self._arrived()
        with self._lock:
            state = self._states.get(self.session_key(message))
            if state is None:
                return
            if state.asked < arrived:
                state.silence()
            else:
                state.missed = max(state.missed, arrived)

    def played(self, message: Any) -> None:
        """The device finished playing for this session: count the silence from
        now rather than from the estimate. Without this the estimate stands."""
        key = self.session_key(message)
        with self._lock:
            state = self._states.get(key)
            if (state is None or state.timer is None or state.played or state.heard
                    or self._clock() - state.armed_at < state.speech * _EARLIEST_END):
                return
            state.played = True
            state.timer.cancel()
            self._schedule(key, state, self._silence(state))

    def close(self) -> None:
        """Cancel everything and stop following the bus. Safe to call twice."""
        with self._lock:
            self._closed = True
            for key in tuple(self._states):
                self._forget(key)
            bus, self._bus = self._bus, None
        if bus is None:
            return
        for topic, handler in self._subscriptions():
            try:
                bus.remove(topic, handler)
            except Exception:  # noqa: BLE001 - a bus going away is not our failure
                pass

    # -- inside ------------------------------------------------------------

    def _arrived(self) -> int:
        """The next number in the order utterances and questions come in."""
        with self._count_lock:
            self._count += 1
            return self._count

    def _subscriptions(self) -> tuple[tuple[str, Callable], ...]:
        return (*((topic, self.heard) for topic in _topics()),
                *((topic, self.played) for topic in _PLAYED_TOPICS),
                *((topic, self.cancel) for topic in _STOP_TOPICS))

    def _follow_bus(self) -> None:
        with self._lock:
            if self._bus is not None or self._closed:
                return
            bus = bus_of(self.skill)
            if bus is None or not callable(getattr(bus, "on", None)):
                return
            self._bus = bus
            for topic, handler in self._subscriptions():
                bus.on(topic, handler)

    def _current(self, key: str) -> _State | None:
        state = self._states.get(key)
        if state is not None and state.expires <= self._clock():
            self._forget(key)
            return None
        return state

    def _prune(self) -> None:
        now = self._clock()
        for key, state in tuple(self._states.items()):
            if state.expires <= now:
                self._forget(key)

    def _forget(self, key: str) -> None:
        state = self._states.pop(key, None)
        if state is not None:
            state.silence()

    def _replace(self, key: str) -> None:
        """Make room for a new question. One still being sent is set aside rather
        than forgotten: if it reaches the room after the new one, it stands."""
        state = self._states.get(key)
        if state is not None and not state.sent:
            del self._states[key]
            state.replaced = True
        else:
            self._forget(key)

    def _arm(self, key: str, state: _State, speech: float, stage: str) -> None:
        """Schedule `stage` for when words taking `speech` seconds have been heard
        and left unanswered."""
        if self._closed or state.heard:
            return
        state.stage, state.speech, state.played = stage, speech, False
        state.armed_at = self._clock()
        self._schedule(key, state, state.speech + self._silence(state))

    @staticmethod
    def _silence(state: _State) -> float:
        """How long after the words end the next line is due."""
        window = state.patience.window
        if window is None:
            window = answer_window(state.message) or ANSWER_WINDOW
        return window + state.patience.margin

    def _schedule(self, key: str, state: _State, delay: float) -> None:
        stage = state.stage
        delay = max(0.0, min(delay, LONGEST_DELAY))
        if state.timer is not None:
            state.timer.cancel()
        # A callback already waiting for the lock is not stopped by `cancel`: the
        # generation it was set for tells it that it was replaced.
        state.generation += 1
        generation = state.generation
        state.timer = self._timer(delay, lambda: self._due(key, state, stage, generation))

    def _stands(self, key: str, state: _State, generation: int) -> bool:
        return not (self._closed or state.heard or self._states.get(key) is not state
                    or state.generation != generation)

    def _due(self, key: str, state: _State, stage: str, generation: int) -> None:
        try:
            self._say_due(key, state, stage, generation)
        except Exception as error:  # noqa: BLE001 - a timer thread has nobody to tell
            from ovos_utils.log import LOG

            LOG.warning("could not follow up on a question: %s", type(error).__name__)
            with self._lock:
                if self._states.get(key) is state:
                    self._forget(key)

    def _say_due(self, key: str, state: _State, stage: str, generation: int) -> None:
        with self._lock:
            if not self._stands(key, state, generation):
                return
            state.timer = None
        source = getattr(state.patience, stage)
        # The skill's own code runs outside the lock: it may take locks of its own.
        words = source() if callable(source) and not isinstance(source, str) else source
        if isinstance(words, str):
            words = Line(words)
        with self._lock:
            # Said under the lock: once `answered` returns, nothing more is said.
            if not self._stands(key, state, generation):
                return
            reminding = stage == "reminder"
            if reminding:
                state.reminded = True
            if not reminding:
                self._forget(key)
            if words is None or not str(words.text).strip():
                if reminding:
                    self._forget(key)
                return
            if bus_of(self.skill) is None:
                return
            expect = (state.meta or {}).get(EXPECT_KEY) if reminding else None
            # Both lines are for a silent room only.
            meta = {**(words.meta or {}), EXPECT_KEY: {**(expect or {}), "idle": True}}
            if reminding and state.marked:
                # The reminder asks the question again: its answers are the same words.
                meta[UNTRUSTED_META_KEY] = True
            self._send(state.message, words.text, lang=state.question.lang,
                       expect_response=reminding, written=words.written, meta=meta,
                       untrusted=words.untrusted,
                       display=state.display if reminding else None)
            if reminding and state.patience.lapse is not None and self._states.get(key) is state:
                self._arm(key, state, _said_seconds(words.text, words.untrusted,
                                                    state.question.lang), "lapse")


def _topics() -> tuple[str, ...]:
    """The topics an utterance arrives on, in this stack."""
    try:
        from ovos_spec_tools.messages import SpecMessage

        spec = SpecMessage.UTTERANCE
        return tuple(dict.fromkeys((*_ANSWERED_TOPICS, str(getattr(spec, "value", spec)))))
    except Exception:  # noqa: BLE001 - older stacks have the one topic
        return _ANSWERED_TOPICS
