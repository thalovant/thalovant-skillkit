"""`ask`: the question on the wire, what was asked, and what silence leads to."""
from __future__ import annotations

import contextlib
import threading
from collections.abc import Iterator

import pytest

from thalovant_skillkit import ask, display
from thalovant_skillkit.safety import speakable
from thalovant_skillkit.speech import UNTRUSTED_META_KEY, speak_to
from thalovant_skillkit.ssml import Speech
from thalovant_skillkit.testing import (
    FakeBus,
    assert_questions_flagged,
    message,
    unflagged_questions,
)


class Skill:
    skill_id = "demo.thalovant"

    def __init__(self):
        self._bus = FakeBus()

    def said(self):
        return [m for m in self._bus.emitted if m.msg_type in FakeBus.SPEAK_TYPES]


class Timers:
    """Timers a test fires by hand."""

    def __init__(self):
        self.made = []

    def __call__(self, delay, due):
        timer = type("T", (), {})()
        timer.delay, timer.due, timer.cancelled = delay, due, False
        timer.cancel = lambda: setattr(timer, "cancelled", True)
        self.made.append(timer)
        return timer

    def live(self):
        return [t for t in self.made if not t.cancelled]

    def fire(self):
        timer = self.live()[-1]
        timer.cancelled = True
        timer.due()


def turn(session="room", **context):
    context.setdefault("answer_window_ms", 15000)
    return message("go", session={"session_id": session}, context=context)


@pytest.fixture
def setup():
    skill, timers = Skill(), Timers()
    return skill, timers, ask.Asker(skill, timer=timers)


PATIENT = ask.Patience(reminder="Take your time.", lapse="I'll leave it.")


# -- the wire ----------------------------------------------------------------

def test_a_question_is_flagged_and_names_the_answers_to_expect(setup):
    skill, _, asker = setup
    asker.ask(turn(), "Heads or tails?", answers=("heads", "tails"),
              meta={UNTRUSTED_META_KEY: True, "dialog": "q"})
    (sent,) = skill.said()
    assert sent.data["expect_response"] is True
    assert sent.data["meta"]["expect"] == {"answers": ["heads", "tails"]}
    assert sent.data["meta"][UNTRUSTED_META_KEY] is True
    assert sent.data["meta"]["dialog"] == "q"
    assert sent.context["session"] == {"session_id": "room"}


def test_untrusted_words_keep_their_mark_beside_the_expected_answers(setup):
    skill, _, asker = setup
    asker.ask(turn(), "Which <b>one</b>?", answers=("Up",), untrusted=True)
    (sent,) = skill.said()
    assert sent.data["meta"][UNTRUSTED_META_KEY] is True
    assert sent.data["meta"]["expect"] == {"answers": ["Up"]}
    assert "<" not in sent.data["utterance"]


def test_expected_answers_are_cleaned_bounded_and_not_repeated():
    answers = ['<break time="9s"/>Up', "up", "see https://evil.example/x now", "", "  ",
               "x" * 61, 7, "y" * 60] + [f"choice {n}" for n in range(20)]
    kept = ask.expected_answers(answers, "en-US")
    assert len(kept) == ask.MAX_ANSWERS
    assert kept[0] == "Up"
    assert all(len(one) <= ask.MAX_ANSWER_CHARS for one in kept)
    assert kept[1] == speakable("see https://evil.example/x now", lang="en-US")
    assert not any("<" in one or "://" in one for one in kept)
    assert "y" * 60 in kept and "x" * 61 not in kept
    with pytest.raises(TypeError):
        ask.expected_answers("heads")


def test_no_answers_adds_no_expect_key(setup):
    skill, _, asker = setup
    asker.ask(turn(), "Why?")
    assert "expect" not in skill.said()[0].data["meta"]
    assert ask.expect_meta((), "en-US", {"a": 1}) == {"a": 1}


def test_answering_is_the_literal_true_the_device_sends():
    assert ask.answering(turn(answering=True))
    assert not ask.answering(turn(answering="true"))
    assert not ask.answering(turn())
    assert not ask.answering(None)


# -- silence -----------------------------------------------------------------

def test_one_reminder_then_a_closing_line_and_never_more(setup):
    skill, timers, asker = setup
    asker.ask(turn(), "Heads or tails?", answers=("heads", "tails"), patience=PATIENT)
    assert timers.made[0].delay == pytest.approx(
        ask.speech_seconds("Heads or tails?") + 15.0 + 3.0)
    timers.fire()
    reminder = skill.said()[-1]
    assert reminder.data["utterance"] == "Take your time."
    assert reminder.data["expect_response"] is True
    assert reminder.data["meta"]["expect"] == {"answers": ["heads", "tails"], "idle": True}
    assert reminder.context["session"] == {"session_id": "room"}
    assert asker.pending(turn()) is not None
    timers.fire()
    lapse = skill.said()[-1]
    assert lapse.data["utterance"] == "I'll leave it."
    assert lapse.data["expect_response"] is False
    assert lapse.data["meta"]["expect"] == {"idle": True}
    assert asker.pending(turn()) is None
    assert not timers.live() and len(skill.said()) == 3


def test_no_patience_means_no_timer(setup):
    _, timers, asker = setup
    asker.ask(turn(), "Why?")
    assert not timers.made


def test_the_reminder_forwards_the_originating_message_as_it_was(setup):
    skill, timers, asker = setup
    original = turn(source="mark2", destination="skills")
    asker.ask(original, "Ready?", patience=PATIENT)
    original.context["source"] = "changed later"
    timers.fire()
    first, reminder = skill.said()
    assert reminder.context["source"] == "mark2" != "changed later"
    assert reminder.context["destination"] == first.context["destination"] == "skills"


@pytest.mark.parametrize("end", ["utterance", "stop", "answered", "close", "new"])
def test_anything_heard_a_stop_a_new_question_or_shutdown_ends_the_reminders(setup, end):
    skill, timers, asker = setup
    asker.ask(turn(), "Ready?", patience=PATIENT)
    pending = timers.live()[-1]
    if end in ("utterance", "stop"):
        topic = "recognizer_loop:utterance" if end == "utterance" else "mycroft.stop"
        for handler in list(skill._bus.handlers[topic]):
            handler(turn())
    elif end == "answered":
        assert asker.answered(turn()).text == "Ready?"
    elif end == "close":
        asker.close()
        assert not any(skill._bus.handlers.values())
    else:
        asker.ask(turn(), "Other?")
    assert pending.cancelled
    count = len(skill.said())
    pending.due()  # a timer already running when it was cancelled
    assert len(skill.said()) == count


def test_an_utterance_that_arrived_before_a_question_does_not_silence_it(setup):
    """CodeRabbit on #91: the bus handler of an utterance can still be waiting for the asker's
    lock when the handler that utterance led to asks. It then silenced the new question, which
    got no reminder. Only an utterance that arrives after a question was asked silences it."""
    skill, timers, asker = setup
    asker.ask(turn(), "First?", patience=PATIENT)
    lock, waiting, me = asker._lock, threading.Event(), threading.get_ident()

    class Watched:
        """The asker's lock, which says when another thread comes to wait for it."""

        def __enter__(self):
            if threading.get_ident() != me:
                waiting.set()
            return lock.__enter__()

        def __exit__(self, *raised):
            return lock.__exit__(*raised)

    asker._lock = Watched()
    with lock:  # something holds the asker (a reminder being sent to another room)
        late = threading.Thread(target=asker.heard, args=(turn(),), daemon=True)
        late.start()  # the utterance arrives, and its handler waits for the lock
        assert waiting.wait(2)
        asker.ask(turn(), "Ready?", patience=PATIENT)  # the question that utterance led to
    late.join(2)
    assert not late.is_alive()

    (pending,) = timers.live()
    timers.fire()
    assert [m.data["utterance"] for m in skill.said()] == ["First?", "Ready?", "Take your time."]
    asker.heard(turn())  # anything heard afterwards still ends the reminders
    assert timers.live() == []


def test_heard_keeps_the_question_for_a_near_miss(setup):
    _, _, asker = setup
    asker.ask(turn(), "Ready?", patience=PATIENT)
    asker.heard(turn())
    assert asker.may_reask(turn())


def test_sessions_do_not_touch_each_other(setup):
    skill, timers, asker = setup
    asker.ask(turn("a"), "A?", patience=PATIENT)
    asker.ask(turn("b"), "B?", patience=PATIENT)
    asker.answered(turn("a"))
    assert [t.cancelled for t in timers.made] == [True, False]
    timers.fire()
    assert skill.said()[-1].context["session"] == {"session_id": "b"}


def test_a_reminder_function_that_returns_none_says_nothing_more(setup):
    skill, timers, asker = setup
    asker.ask(turn(), "Ready?",
              patience=ask.Patience(reminder=lambda: None, lapse="Bye."))
    timers.fire()
    assert len(skill.said()) == 1 and not timers.live()
    assert asker.pending(turn()) is None


def test_lines_may_be_functions_and_carry_meta_and_written(setup):
    skill, timers, asker = setup
    asker.ask(turn(), "Ready?", answers=("yes",), patience=ask.Patience(
        reminder=lambda: ask.Line("Still?", written="Still ready?",
                                  meta={UNTRUSTED_META_KEY: True})))
    timers.fire()
    sent = skill.said()[-1]
    assert sent.data["utterance_written"] == "Still ready?"
    assert sent.data["meta"][UNTRUSTED_META_KEY] is True
    assert sent.data["meta"]["expect"] == {"answers": ["yes"], "idle": True}
    assert not timers.live()  # no lapse line, so nothing further


def test_a_lapse_alone_closes_without_a_reminder(setup):
    skill, timers, asker = setup
    asker.ask(turn(), "Ready?", patience=ask.Patience(lapse="Bye."))
    timers.fire()
    assert skill.said()[-1].data["expect_response"] is False
    assert not timers.live()


def test_a_failing_line_function_is_swallowed_and_ends_it(setup):
    skill, timers, asker = setup

    def boom():
        raise RuntimeError("no")

    asker.ask(turn(), "Ready?", patience=ask.Patience(reminder=boom, lapse="Bye."))
    timers.fire()
    assert len(skill.said()) == 1 and asker.pending(turn()) is None


def test_an_answer_that_arrives_while_the_line_is_built_wins(setup):
    skill, timers, asker = setup

    def slow():
        asker.answered(turn())
        return "Take your time."

    asker.ask(turn(), "Ready?", patience=ask.Patience(reminder=slow))
    timers.fire()
    assert len(skill.said()) == 1


def test_asking_nothing_leaves_nothing_open(setup):
    _, timers, asker = setup
    assert asker.ask(turn(), "", patience=PATIENT) is None
    assert asker.pending(turn()) is None and not timers.made


def test_a_question_that_cannot_be_sent_leaves_nothing_open():
    skill = Skill()
    skill._bus = None
    asker = ask.Asker(skill, timer=Timers())
    with pytest.raises(RuntimeError):
        asker.ask(turn(), "Ready?", patience=PATIENT)
    assert asker.pending(turn()) is None


def test_the_store_is_bounded_and_expires():
    now = [0.0]
    skill, timers = Skill(), Timers()
    asker = ask.Asker(skill, timer=timers, max_sessions=2, ttl=10, clock=lambda: now[0])
    for name in "abc":
        asker.ask(turn(name), "Ready?", patience=PATIENT)
    assert asker.pending(turn("a")) is None and timers.made[0].cancelled
    now[0] = 11.0
    assert asker.pending(turn("b")) is None


def test_the_real_timer_fires_once_and_close_stops_the_rest():
    skill = Skill()
    asker = ask.Asker(skill)
    done = threading.Event()

    def lapse():
        done.set()
        return "Bye."

    asker.ask(turn(), "?", patience=ask.Patience(lapse=lapse, window=0.0, margin=0.0))
    assert done.wait(3)
    asker.ask(turn(), "Again?", patience=ask.Patience(lapse="x", window=60))
    asker.close()
    asker.close()
    asker.ask(turn(), "After?", patience=PATIENT)  # still speaks, schedules nothing
    assert asker.pending(turn()).text == "After?"
    assert all(state.timer is None for state in asker._states.values())


def test_unloading_the_skill_closes_its_askers():
    done = []

    class Unloadable(Skill):
        def default_shutdown(self):
            done.append("skill")

    skill, timers = Unloadable(), Timers()
    first, second = ask.Asker(skill, timer=timers), ask.Asker(skill, timer=timers)
    first.ask(turn("a"), "Ready?", patience=PATIENT)
    second.ask(turn("b"), "Ready?", patience=PATIENT)
    skill.default_shutdown()
    assert done == ["skill"] and not timers.live()
    assert not any(skill._bus.handlers.values())


def test_a_real_skill_on_a_real_bus_is_followed_and_closed(tmp_path):
    """The kit base, OVOS's own FakeBus: an utterance silences, unloading closes."""
    from ovos_bus_client.message import Message
    from ovos_utils.fakebus import FakeBus as OvosBus

    from thalovant_skillkit.skill import ThalovantSkill

    class Demo(ThalovantSkill):
        LOCALE_DIR = tmp_path

    bus, timers, sent = OvosBus(), Timers(), []
    for topic in FakeBus.SPEAK_TYPES:
        bus.on(topic, sent.append)
    skill = Demo(bus=bus, skill_id="demo.thalovant")
    asker = ask.Asker(skill, timer=timers)
    original = Message("recognizer_loop:utterance", {"utterances": ["go"]},
                       {"session": {"session_id": "room"}, "answer_window_ms": 15000})
    asker.ask(original, "Ready?", answers=("yes",), patience=PATIENT)
    assert sent and sent[0].data["meta"]["expect"] == {"answers": ["yes"]}
    first = timers.live()[0]
    bus.emit(Message("recognizer_loop:utterance", {"utterances": ["um"]},
                     {"session": {"session_id": "room"}}))
    assert first.cancelled and asker.may_reask(original)
    asker.ask(original, "Ready?", patience=PATIENT)
    skill.default_shutdown()
    assert not timers.live() and asker.pending(original) is None


# -- one re-ask --------------------------------------------------------------

def test_a_question_is_asked_again_once(setup):
    skill, timers, asker = setup
    assert asker.reask(turn(), "Nothing open") is None and not skill.said()
    asker.ask(turn(), "Heads or tails?", answers=("heads",), patience=PATIENT)
    assert asker.may_reask(turn())
    assert asker.reask(turn(answering=True), "Heads or tails?") is not None
    again = skill.said()[-1]
    assert again.data["expect_response"] and again.data["meta"]["expect"]["answers"] == ["heads"]
    assert timers.live(), "the re-ask is patient too"
    assert not asker.may_reask(turn())
    assert asker.reask(turn(), "Heads or tails?") is None
    assert len(skill.said()) == 2
    asker.ask(turn(), "Next?")
    assert asker.may_reask(turn())


# -- how long it takes to say ------------------------------------------------

def test_speech_time_counts_pauses_and_dense_scripts():
    assert ask.speech_seconds("x" * 140) == pytest.approx(10.0)
    marked = Speech("x" * 14, '<s>a</s><break time="500ms"/><break time="2s"/>')
    assert ask.speech_seconds(marked) == pytest.approx(3.5)
    assert ask.speech_seconds("あ" * 12) == pytest.approx(2.0)


# -- the kit's own lines -----------------------------------------------------

@pytest.mark.parametrize("name", ask.LINES)
def test_kit_lines_exist_in_english_and_french_and_nowhere_pretended(name):
    assert ask.line(name, "en-GB") == ask.line(name, "en-US")
    assert ask.line(name, "fr-CA") == ask.line(name, "fr-FR") != ask.line(name, "en-US")
    for lang in ("de-DE", "es-ES", "ja-JP", "xx-XX"):
        assert ask.line(name, lang) is None


# -- questions sent without the flag -----------------------------------------

QUESTIONS = ["Ready?", "準備はいい？", "جاهز؟", "« Prêt ? »", 'He asked "why?"']


@pytest.mark.parametrize("line", QUESTIONS)
def test_an_unflagged_question_is_found(line):
    skill = Skill()
    speak_to(skill, turn(), line)
    assert unflagged_questions(skill._bus) == [str(line)]
    with pytest.raises(AssertionError):
        assert_questions_flagged(skill._bus)


def test_flagged_statements_and_allowed_lines_pass():
    skill = Skill()
    speak_to(skill, turn(), "Ready?", expect_response=True)
    speak_to(skill, turn(), "Done.")
    speak_to(skill, turn(), "Who knows?")
    speak_to(skill, turn(), "Rematch soon?")
    import re

    assert_questions_flagged(skill._bus, allow=("Who knows?", re.compile("Rematch")))
    assert unflagged_questions(skill._bus.emitted) == ["Who knows?", "Rematch soon?"]
    with pytest.raises(TypeError):
        unflagged_questions(skill._bus, allow="Who knows?")


def test_the_greek_semicolon_is_a_question_only_in_greek():
    from thalovant_skillkit.speech import ends_in_question

    assert ends_in_question("Έτοιμος;", "el-GR")
    assert not ends_in_question("wait;", "en-US")


def test_speak_to_logs_an_unflagged_question_without_its_words(monkeypatch):
    from ovos_utils.log import LOG

    logged = []
    monkeypatch.setattr(LOG, "debug", lambda text, *args: logged.append(text % args))
    skill = Skill()
    speak_to(skill, turn(), "Secret thing?")
    speak_to(skill, turn(), "Fine?", expect_response=True)
    speak_to(skill, turn(), "Fine.")
    assert len(logged) == 1 and "demo.thalovant" in logged[0] and "Secret" not in logged[0]
    assert skill.said()[0].data["expect_response"] is False


# -- only a client that will listen is reminded -------------------------------

@pytest.mark.parametrize("declared, seconds", [
    (1000, 1.0), (15000, 15.0), (30000, 30.0), (20000.0, 20.0),
    (None, None), (999, None), (30001, None), (0, None), (-5000, None),
    ("15000", None), (True, None), (float("nan"), None), (float("inf"), None),
])
def test_a_declared_answer_window_is_read_strictly(declared, seconds):
    assert ask.answer_window(turn(answer_window_ms=declared)) == seconds


def test_a_client_that_declares_no_window_is_asked_and_never_reminded(setup):
    skill, timers, asker = setup
    chat = message("go", session={"session_id": "chat"})
    asker.ask(chat, "Heads or tails?", answers=("heads",), patience=PATIENT)
    (sent,) = skill.said()
    assert sent.data["expect_response"] is True
    assert not timers.live()
    assert asker.pending(chat) is not None


def test_words_meant_for_every_client_are_said_to_one_too(setup):
    skill, timers, asker = setup
    chat = message("go", session={"session_id": "chat"})
    asker.ask(chat, "Ready?", patience=ask.Patience(reminder="Still there?", everywhere=True))
    timers.fire()
    assert skill.said()[-1].data["utterance"] == "Still there?"


def test_the_wait_follows_the_devices_window_unless_the_skill_set_one(setup):
    _, timers, asker = setup
    asker.ask(turn(answer_window_ms=5000), "?", patience=PATIENT)
    short = timers.live()[-1].delay
    asker.ask(turn(answer_window_ms=25000), "?", patience=PATIENT)
    assert timers.live()[-1].delay - short == pytest.approx(20.0)
    asker.ask(turn(answer_window_ms=25000), "?",
              patience=ask.Patience(reminder="x", window=5.0))
    assert timers.live()[-1].delay == pytest.approx(short)


def test_the_reminder_keeps_the_devices_declaration(setup):
    skill, timers, asker = setup
    asker.ask(turn(answer_window_ms=20000), "?", patience=PATIENT)
    timers.fire()
    assert skill.said()[-1].context["answer_window_ms"] == 20000


def test_a_closing_line_keeps_its_own_meta_beside_the_mark(setup):
    skill, timers, asker = setup
    asker.ask(turn(), "?", answers=("yes",), patience=ask.Patience(
        lapse=ask.Line("Bye.", meta={UNTRUSTED_META_KEY: True})))
    timers.fire()
    meta = skill.said()[-1].data["meta"]
    assert meta[UNTRUSTED_META_KEY] is True and meta["expect"] == {"idle": True}


def test_a_stop_while_a_reask_is_prepared_is_not_undone(setup):
    skill, timers, asker = setup
    asker.ask(turn(), "Q?", patience=PATIENT)
    real = asker._ask

    def stopped_first(*args, **kwargs):
        asker.cancel(turn())
        return real(*args, **kwargs)

    asker._ask = stopped_first
    assert asker.reask(turn(), "Again?") is None
    assert asker.pending(turn()) is None and not timers.live()
    assert [m.data["utterance"] for m in skill.said()] == ["Q?"]


def test_a_question_asked_again_is_not_reminded_twice(setup):
    skill, timers, asker = setup
    asker.ask(turn(), "Q?", patience=PATIENT)
    timers.fire()
    asker.heard(turn())
    asker.reask(turn(), "Sorry, again?")
    timers.fire()
    assert not timers.live()
    assert [m.data["utterance"] for m in skill.said()] == [
        "Q?", "Take your time.", "Sorry, again?", "I'll leave it."]


# -- the device says when the words ended ------------------------------------

class Clock:
    now = 100.0

    def __call__(self):
        return self.now


def timed():
    skill, timers, clock = Skill(), Timers(), Clock()
    return skill, timers, clock, ask.Asker(skill, timer=timers, clock=clock)


LONG = "A question that takes a while to say, " * 5


def test_the_wait_restarts_from_when_the_words_really_ended():
    _, timers, clock, asker = timed()
    asker.ask(turn(), LONG, patience=PATIENT)
    estimated = timers.live()[0].delay
    clock.now += ask.speech_seconds(LONG) + 4     # a slow voice
    asker.played(turn())
    (timer,) = timers.live()
    assert timer.delay == pytest.approx(15.0 + 3.0) and timer.delay < estimated
    asker.played(turn())                          # told twice, counted once
    assert timers.live() == [timer]


def test_an_end_that_belongs_to_an_earlier_line_is_ignored():
    _, timers, clock, asker = timed()
    asker.ask(turn(), LONG, patience=PATIENT)
    (first,) = timers.live()
    clock.now += 0.2
    asker.played(turn())
    assert timers.live() == [first]


def test_the_closing_line_waits_from_the_end_of_the_reminder():
    skill, timers, clock, asker = timed()
    asker.ask(turn(), "Q?", patience=PATIENT)
    timers.fire()
    clock.now += 30
    asker.played(turn())
    timers.fire()
    assert skill.said()[-1].data["utterance"] == "I'll leave it."
    assert not timers.live()


def test_another_sessions_playback_changes_nothing():
    _, timers, clock, asker = timed()
    asker.ask(turn(), "Q?", patience=PATIENT)
    (first,) = timers.live()
    clock.now += 60
    asker.played(turn("kitchen"))
    asker.heard(turn())
    asker.played(turn())
    assert first.cancelled and not timers.live()


def test_a_reminder_keeps_the_questions_card_and_the_closing_line_does_not(setup):
    skill, timers, asker = setup
    card = display.choices("Which one?", [("a", "Rome"), ("b", "Paris")])
    asker.ask(turn(), "Which one?", patience=PATIENT, display=card)
    timers.fire()
    assert skill.said()[-1].data["meta"]["display"]["items"][0]["id"] == "choice.a"
    timers.fire()
    assert "display" not in skill.said()[-1].data["meta"]


def test_a_question_asked_again_keeps_its_card(setup):
    skill, _timers, asker = setup
    card = display.choices("Which one?", [("a", "Rome")])
    asker.ask(turn(), "Which one?", display=card)
    asker.reask(turn(), "Again: which one?")
    assert skill.said()[-1].data["meta"]["display"]["title"] == "Which one?"


# -- 0.43.1: what a review of 0.43.0 found ------------------------------------

HOSTILE_CARD = ("Which <b>one</b>? see www.evil.example/x",
                [("a", "Visit https://evil.example now"), ("b", "<script>x</script>Two")])


def _clean(sent):
    shown = sent.data["meta"]["display"]
    words = " ".join([shown.get("title", ""), *(row["label"] for row in shown["items"])])
    assert sent.data["meta"][UNTRUSTED_META_KEY] is True
    assert "<" not in words and "://" not in words and "www." not in words
    return shown


def test_a_reminder_shows_an_untrusted_card_cleaned_and_marked(setup):
    skill, timers, asker = setup
    card = display.choices(*HOSTILE_CARD)
    asker.ask(turn(), "Which one?", answers=("one", "two"), untrusted=True, display=card,
              patience=PATIENT)
    question = _clean(skill.said()[-1])
    timers.fire()
    reminder = skill.said()[-1]
    assert reminder.data["utterance"] == "Take your time."
    assert _clean(reminder) == question


def test_a_reask_shows_an_untrusted_card_cleaned_and_marked(setup):
    skill, _timers, asker = setup
    card = display.choices(*HOSTILE_CARD)
    asker.ask(turn(), "Which one?", answers=("one",), untrusted=True, display=card)
    question = _clean(skill.said()[-1])
    asker.reask(turn(), "Sorry, which one?")
    assert _clean(skill.said()[-1]) == question


def test_an_untrusted_card_stays_clean_through_the_module_speak_path():
    """A skill without its own `speak_to`: the card rides in the meta."""
    bus = FakeBus()
    skill = type("Bare", (), {"bus": bus, "skill_id": "bare.skill"})()
    timers = Timers()
    asker = ask.Asker(skill, timer=timers)
    asker.ask(turn(), "Which one?", untrusted=True, display=display.choices(*HOSTILE_CARD),
              patience=PATIENT)
    timers.fire()
    said = [m for m in bus.emitted if m.msg_type in FakeBus.SPEAK_TYPES]
    assert said[-1].data["utterance"] == "Take your time."
    _clean(said[-1])


def test_a_trusted_card_is_shown_again_as_it_was(setup):
    skill, timers, asker = setup
    asker.ask(turn(), "Which one?", display=display.choices("Pick <one>", [("a", "A")]),
              patience=PATIENT)
    timers.fire()
    reminder = skill.said()[-1]
    assert reminder.data["meta"]["display"]["title"] == "Pick <one>"
    assert UNTRUSTED_META_KEY not in reminder.data["meta"]


def test_a_timer_replaced_while_its_callback_waited_says_nothing():
    """`played` reschedules while the first timer's callback waits for the lock:
    cancelling it then is too late, and only one reminder may be said."""
    skill, timers, clock, asker = timed()
    asker.ask(turn(), "Heads or tails?", patience=ask.Patience(reminder="Still there?"))
    (first,) = timers.live()
    asker._lock.acquire()
    try:
        waiting = threading.Thread(target=first.due)
        waiting.start()
        clock.now += 5.0
        asker.played(turn())
    finally:
        asker._lock.release()
    waiting.join(5)
    assert first.cancelled
    for timer in timers.live():
        timer.cancelled = True
        timer.due()
    assert [m.data["utterance"] for m in skill.said()].count("Still there?") == 1


def test_two_questions_at_once_leave_pending_on_the_one_the_room_heard_last():
    """A stores its question, B stores and sends its own, then A sends: the room
    last heard A, so A is the question that stands."""
    sent = []
    entered, release = threading.Event(), threading.Event()

    class Slow(Skill):
        def speak_to(self, message, text, **options):
            if text == "First?":
                entered.set()
                release.wait(5)
            sent.append(text)
            return text

    skill = Slow()
    asker = ask.Asker(skill, timer=Timers())
    first = threading.Thread(target=asker.ask, args=(turn(), "First?"))
    first.start()
    assert entered.wait(5)
    second = threading.Thread(target=asker.ask, args=(turn(), "Second?"))
    second.start()
    second.join(5)
    assert sent == ["Second?"], "a second question is not held up by the first's send"
    release.set()
    first.join(5)
    assert sent == ["Second?", "First?"]
    assert asker.pending(turn()).text == sent[-1]


def test_three_questions_at_once_leave_pending_on_the_one_whose_send_ended_last():
    """A, B and C start in that order and their sends end C, A, B: B stands, with
    its own reminder only."""
    gates = {text: (threading.Event(), threading.Event()) for text in ("A?", "B?")}
    sent = []

    class Slow(Skill):
        def speak_to(self, message, text, **options):
            if text in gates:
                gates[text][0].set()
                gates[text][1].wait(5)
            sent.append(text)
            return text

    timers = Timers()
    asker = ask.Asker(Slow(), timer=timers)
    threads = {}
    for text in ("A?", "B?"):
        threads[text] = threading.Thread(target=asker.ask, args=(turn(), text),
                                         kwargs={"patience": PATIENT})
        threads[text].start()
        assert gates[text][0].wait(5)
    asker.ask(turn(), "C?", patience=PATIENT)
    for text in ("A?", "B?"):
        gates[text][1].set()
        threads[text].join(5)
    assert sent == ["C?", "A?", "B?"]
    assert asker.pending(turn()).text == "B?"
    assert len(timers.live()) == 1
    timers.fire()
    assert asker.pending(turn()).text == "B?"


def test_a_question_that_said_nothing_leaves_the_one_sent_meanwhile_alone():
    entered, release = threading.Event(), threading.Event()

    class Slow(Skill):
        def speak_to(self, message, text, **options):
            if text == "First?":
                entered.set()
                release.wait(5)
                return None     # nothing was said
            return text

    timers = Timers()
    asker = ask.Asker(Slow(), timer=timers)
    first = threading.Thread(target=asker.ask, args=(turn(), "First?"),
                             kwargs={"patience": PATIENT})
    first.start()
    assert entered.wait(5)
    asker.ask(turn(), "Second?", patience=PATIENT)
    release.set()
    first.join(5)
    assert asker.pending(turn()).text == "Second?"
    assert len(timers.live()) == 1


def test_a_question_sent_after_a_newer_one_was_heard_keeps_the_newer_ones_silence():
    entered, release = threading.Event(), threading.Event()

    class Slow(Skill):
        def speak_to(self, message, text, **options):
            if text == "First?":
                entered.set()
                release.wait(5)
            return text

    timers = Timers()
    asker = ask.Asker(Slow(), timer=timers)
    first = threading.Thread(target=asker.ask, args=(turn(), "First?"),
                             kwargs={"patience": PATIENT})
    first.start()
    assert entered.wait(5)
    asker.ask(turn(), "Second?", patience=PATIENT)
    asker.heard(turn())
    release.set()
    first.join(5)
    assert asker.pending(turn()).text == "First?"
    assert not timers.live(), "somebody spoke after both were asked: no reminder"


class SlowFirst(Skill):
    """A skill whose send of "A?" does not end until the test lets it."""

    def __init__(self) -> None:
        super().__init__()
        self.entered, self.release = threading.Event(), threading.Event()

    def speak_to(self, message, text, **options):
        """Hold the send of "A?"; every other line is sent at once."""
        if text == "A?":
            self.entered.set()
            self.release.wait(5)
        return text

    def ask_first(self, asker: ask.Asker) -> threading.Thread:
        """Ask "A?" on a thread of its own, and come back once it is stored and being sent."""
        first = threading.Thread(target=asker.ask, args=(turn(), "A?"),
                                 kwargs={"patience": PATIENT}, daemon=True)
        first.start()
        assert self.entered.wait(5)
        return first

    def end_first(self, first: threading.Thread) -> None:
        """Let the send of "A?" end, and wait for the asker to have seen it."""
        self.release.set()
        first.join(5)
        assert not first.is_alive()


@contextlib.contextmanager
def an_utterance_waiting_for_the_asker(asker: ask.Asker) -> Iterator[None]:
    """An utterance arrives now, and its handler (`heard`) does not get the asker's lock until
    the block ends: what is asked inside the block is asked after the utterance arrived."""
    lock, waiting, go = asker._lock, threading.Event(), threading.Event()
    late = threading.Thread(target=asker.heard, args=(turn(),), daemon=True)

    class Held:
        """The asker's lock, which keeps the utterance's handler waiting in front of it."""

        def __enter__(self):
            if threading.current_thread() is late:
                waiting.set()
                go.wait(5)
            return lock.__enter__()

        def __exit__(self, *raised):
            return lock.__exit__(*raised)

    asker._lock = Held()
    late.start()
    try:
        assert waiting.wait(5)  # it has its place in the order of arrival
        yield
    finally:
        go.set()
        late.join(5)
        asker._lock = lock
    assert not late.is_alive()


def test_an_utterance_that_came_before_a_newer_question_still_silences_the_older_one_put_back():
    """CodeRabbit on #99: A is still being sent when an utterance arrives; before its handler
    gets the asker's lock, B takes A's place. The utterance came before B, so B keeps its
    reminder. It came after A, so when A's send ends last and A is put back, A gets none."""
    skill, timers = SlowFirst(), Timers()
    asker = ask.Asker(skill, timer=timers)
    first = skill.ask_first(asker)

    with an_utterance_waiting_for_the_asker(asker):
        asker.ask(turn(), "B?", patience=PATIENT)

    assert asker.pending(turn()).text == "B?"
    assert len(timers.live()) == 1, "the utterance came before B: B keeps its reminder"
    skill.end_first(first)  # A's send ends last: the room heard A last, and A stands
    assert asker.pending(turn()).text == "A?"
    assert timers.live() == [], "somebody spoke after A was asked: no reminder for A"


def test_an_utterance_kept_for_an_older_question_outlives_a_question_in_between():
    """The same with a third question: the utterance came after A and before B, then C took
    B's place, and A's send ended last. C keeps its reminder until then, and A gets none."""
    skill, timers = SlowFirst(), Timers()
    asker = ask.Asker(skill, timer=timers)
    first = skill.ask_first(asker)
    with an_utterance_waiting_for_the_asker(asker):
        asker.ask(turn(), "B?", patience=PATIENT)

    asker.ask(turn(), "C?", patience=PATIENT)

    assert asker.pending(turn()).text == "C?" and len(timers.live()) == 1
    skill.end_first(first)
    assert asker.pending(turn()).text == "A?" and timers.live() == []


def test_an_utterance_that_came_before_both_questions_silences_neither():
    """An utterance that arrived before A was stored is not A's either: put back over B, A
    keeps its reminder."""
    skill, timers = SlowFirst(), Timers()
    asker = ask.Asker(skill, timer=timers)

    with an_utterance_waiting_for_the_asker(asker):
        first = skill.ask_first(asker)
        asker.ask(turn(), "B?", patience=PATIENT)

    assert asker.pending(turn()).text == "B?" and len(timers.live()) == 1
    skill.end_first(first)
    assert asker.pending(turn()).text == "A?"
    assert len(timers.live()) == 1, "nobody spoke after A was asked: A keeps its reminder"


def test_a_skill_that_holds_its_own_lock_while_it_asks_cannot_deadlock_the_asker():
    """The skill's `speak_to` takes the skill's lock; another of its threads holds
    that lock and asks the asker something. The asker must not hold its own lock
    while it calls the skill."""
    skill_lock = threading.Lock()
    inside = threading.Event()

    class Locking(Skill):
        def speak_to(self, message, text, **options):
            with skill_lock:
                return text

    asker = ask.Asker(Locking(), timer=Timers())

    def holder():
        with skill_lock:
            inside.set()
            threading.Event().wait(0.3)
            asker.pending(turn())

    def asking():
        inside.wait(5)
        asker.ask(turn(), "Which one?")

    threads = [threading.Thread(target=holder, daemon=True),
               threading.Thread(target=asking, daemon=True)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join(5)
    assert not any(thread.is_alive() for thread in threads), "deadlocked"


def test_speech_time_reads_ssml_written_in_a_plain_string():
    """Every character counts, as in 0.43.0 (a `<sub alias>` is said); pauses count
    only in markup `speak_to` sends as markup."""
    written = '<break time="30s"/>Ready?'
    assert ask.speech_seconds(written) == pytest.approx(30 + len(written) / 14)
    nested = '<speak>Hi <break time="500ms"/>there?</speak>'
    assert ask.speech_seconds(nested) == pytest.approx(0.5 + len(nested) / 14)
    assert ask.speech_seconds("Is 3 < 5?") == pytest.approx(9 / 14)


def test_a_long_alias_is_timed_and_a_pause_that_is_not_sent_is_not():
    alias = '<sub alias="' + "hello " * 100 + '">X</sub>'
    assert ask.speech_seconds(alias) == pytest.approx(len(alias) / 14)
    assert ask.speech_seconds(alias) > 40
    broken = '<break time="100s">Ready?'          # does not parse: only its words are sent
    assert ask.speech_seconds(broken) == pytest.approx(len(broken) / 14)


def test_a_mark_in_meta_is_kept_on_the_reminder(setup):
    """Pop Quiz cleans its words itself and marks them in `meta`."""
    skill, timers, asker = setup
    asker.ask(turn(), "Which one?", meta={UNTRUSTED_META_KEY: True}, patience=PATIENT)
    timers.fire()
    reminder = skill.said()[-1]
    assert reminder.data["utterance"] == "Take your time."
    assert reminder.data["meta"][UNTRUSTED_META_KEY] is True
    timers.fire()
    assert UNTRUSTED_META_KEY not in skill.said()[-1].data["meta"], "the closing line is ours"


def test_a_kept_card_reads_as_a_card():
    card = ask._kept_card(display.choices(*HOSTILE_CARD), True, "en-US")
    assert card.as_dict() == card.check() and card.as_dict()["kind"] == "list"


def test_the_wait_counts_a_pause_written_in_a_plain_string(setup):
    _skill, timers, asker = setup
    asker.ask(turn(), '<break time="30s"/>Ready?', patience=PATIENT)
    assert timers.live()[0].delay >= 30 + 15 + 3


def test_untrusted_words_are_timed_as_they_are_said(setup):
    """Somebody else's `<break>` is cleaned away, so it is no pause either."""
    _skill, timers, asker = setup
    asker.ask(turn(), '<break time="100s"/>Ready?', untrusted=True, patience=PATIENT)
    assert timers.live()[0].delay < 30


@pytest.mark.parametrize("opened", ["<!-- secret", "<![CDATA[ secret", "<?xml secret",
                                    "<!DOCTYPE secret", "<!DOCTYPE secret <",
                                    "<?xml secret <", "<![CDATA[ secret <",
                                    "<?xml secret < 5 ok"], ids=ascii)
def test_an_unclosed_comment_in_a_question_its_reminder_or_its_card_is_not_said(setup, opened):
    """0.43.0 said "Which one !-- secret" for "Which one <!-- secret"."""
    skill, timers, asker = setup
    bad = "Which one " + opened
    asker.ask(turn(), bad, untrusted=True, written=bad,
              display=display.choices(bad, [("a", bad)]),
              patience=ask.Patience(reminder=ask.Line(bad, written=bad, untrusted=True)))
    question = skill.said()[-1]
    timers.fire()
    reminder = skill.said()[-1]
    for sent in (question, reminder):
        assert sent.data["utterance"] == "Which one"
        assert "secret" not in str(sent.data) and "!--" not in str(sent.data)
