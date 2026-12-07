"""A tap is the client's own bus message: what answers it must be addressed back.

The hub stamps a tap `source = peer = <client>`, `destination = <the agent>`,
and ovos-core does not see it to turn it around, as it does for a spoken turn.
The HiveMind agent plugin delivers a message only to the peers its
`destination` names, and never one whose `source` is a connected peer, so a
reply that kept the tap's routing reached nobody (0.42.1).
"""
from __future__ import annotations

import sys
import threading
from pathlib import Path

import pytest
from ovos_bus_client.message import Message

from thalovant_skillkit import display, moments, speech
from thalovant_skillkit.ssml import pause, say
from thalovant_skillkit.testing_ovos import skill_harness

FIXTURE = Path(__file__).parent / "fixtures" / "thalovant-skill-punchline"
SPEECH = ("ovos.utterance.speak", "speak")
SKILL_ID = "punchline.test"
PEER = "thalovant-voice::7::kitchen::a1b2"
OTHER = "thalovant-voice::8::bedroom::c3d4"
AGENT = "hivemind-ovos-agent-plugin"


@pytest.fixture(scope="module")
def punchline():
    sys.path.insert(0, str(FIXTURE))
    try:
        from thalovant_skill_punchline import PunchlineSkill

        yield PunchlineSkill
    finally:
        sys.path.remove(str(FIXTURE))
        sys.modules.pop("thalovant_skill_punchline", None)


def _live(skill_type, skill_id=SKILL_ID):
    return skill_harness(skill_type, skill_id=skill_id, scheduler=False,
                         bus_options={"emit_legacy": False})


def _said(harness):
    heard = []

    def hear(message):
        heard.append(message)

    for topic in SPEECH:
        harness.bus.on(topic, hear)
    return heard


def _hub_context(peer=PEER):
    """What hivemind-core stamps on a client's bus message."""
    return {"peer": peer, "source": peer, "destination": AGENT,
            "session": {"session_id": "s", "lang": "en-US"}}


def _delivered(message, connected=(PEER, OTHER)):
    """Who the agent plugin sends `message` to (hivemind-ovos-agent-plugin
    0.5.3a1, `handle_internal_mycroft`): the peers in `destination`, and
    nobody when `source` is itself a connected peer."""
    destination = message.context.get("destination") or []
    if not isinstance(destination, list):
        destination = [destination]
    if message.context.get("source") in connected:
        return []
    return [peer for peer in connected if peer in destination]


def _tap(harness, handler, *, context=None):
    harness.skill.add_display_action_handler(handler)
    harness.bus.emit(Message(
        display.ACTION_EVENT,
        {"card": f"{SKILL_ID}:text", "action": "again", "skill": SKILL_ID, "at": 1.0},
        _hub_context() if context is None else context))


def _later(harness, tap, message):
    """Two helpers between the handler and the words, which take no message."""
    def inner():
        harness.skill.speak("Deep.")

    def outer():
        inner()

    outer()


WAYS = {
    "speak": lambda h, tap, m: h.skill.speak("Plain."),
    "speak, markup": lambda h, tap, m: h.skill.speak(say("One.", pause("300ms"), "Two.")),
    "speak_dialog": lambda h, tap, m: h.skill.speak_dialog("greeting", {"name": "Sam"}),
    "speak_dialog with a twin": lambda h, tap, m: h.skill.speak_dialog("joke"),
    "speak_varied_dialog": lambda h, tap, m: h.skill.speak_varied_dialog("joke"),
    "self.speak_to": lambda h, tap, m: h.skill.speak_to(m, "Answer."),
    "speech.speak_to": lambda h, tap, m: speech.speak_to(h.skill, m, "Answer."),
    "speak_with_written": lambda h, tap, m: moments.speak_with_written(
        h.skill, "Answer.", m, "en-US", "written"),
    "speak from a helper": _later,
}


@pytest.mark.parametrize("way", WAYS)
def test_every_way_of_answering_a_tap_reaches_the_tapped_screen_only(punchline, way):
    with _live(punchline) as harness:
        heard = _said(harness)
        _tap(harness, lambda tap, message: WAYS[way](harness, tap, message))
    assert len(heard) == 1, way
    assert _delivered(heard[0]) == [PEER], way
    assert heard[0].context["destination"] == [PEER]
    assert heard[0].context["source"] == SKILL_ID
    assert heard[0].context["peer"] == PEER
    assert heard[0].context["session"]["session_id"] == "s"


def test_the_handler_still_receives_the_tap_as_it_arrived(punchline):
    """A skill may authorise a tap by `source == peer` (Christmas Protocol)."""
    seen = []

    def handler(tap, message):
        seen.append((tap.peer, dict(message.context)))
        harness.skill.speak_to(message, "Answer.")
        seen.append((tap.peer, dict(message.context)))

    with _live(punchline) as harness:
        _tap(harness, handler)
    for peer, context in seen:
        assert peer == PEER
        assert context["source"] == PEER and context["destination"] == AGENT


def test_the_peer_comes_from_the_hubs_stamp_never_from_the_taps_data(punchline):
    taps = []
    with _live(punchline) as harness:
        heard = _said(harness)
        harness.skill.add_display_action_handler(
            lambda tap, message: (taps.append(tap), harness.skill.speak("Answer.")))
        data = {"card": f"{SKILL_ID}:text", "action": "again", "skill": SKILL_ID, "at": 1.0,
                "peer": OTHER, "destination": [OTHER]}
        harness.bus.emit(Message(display.ACTION_EVENT, data, _hub_context()))
        # No stamp at all (a tap on a local bus): nothing is invented.
        harness.bus.emit(Message(display.ACTION_EVENT, data, {"session": {"session_id": "s"}}))
    assert [tap.peer for tap in taps] == [PEER, ""]
    assert heard[0].context["destination"] == [PEER]
    assert "destination" not in heard[1].context


@pytest.mark.parametrize("way", ["speak", "self.speak_to"])
def test_a_tap_a_skill_addressed_itself_is_answered_as_the_skill_made_it(punchline, way):
    """Both Christmas skills build their own copy of the tap before answering."""
    def handler(tap, message):
        context = dict(message.context)
        context.update(destination=[tap.peer], source=harness.skill.skill_id)
        mine = Message(message.msg_type, dict(message.data), context)

        def answer(message):
            WAYS[way](harness, tap, message)

        answer(mine)

    with _live(punchline) as harness:
        heard = _said(harness)
        _tap(harness, handler)
    assert len(heard) == 1
    assert heard[0].context["destination"] == [PEER] and heard[0].context["source"] == SKILL_ID


def test_a_tap_handler_speaking_for_another_message_keeps_that_message(punchline):
    stored = Message("an.intent", {}, {"source": AGENT, "destination": OTHER, "peer": OTHER})

    def handler(tap, message):
        def tell(message):
            harness.skill.speak("For the bedroom.")

        tell(stored)

    with _live(punchline) as harness:
        heard = _said(harness)
        _tap(harness, handler)
    assert _delivered(heard[0]) == [OTHER]


def test_a_spoken_turn_is_not_readdressed(punchline):
    context = {"peer": PEER, "source": AGENT, "destination": PEER,
               "session": {"session_id": "s"}}
    with _live(punchline) as harness:
        heard = _said(harness)
        harness.skill.add_event("test.turn", lambda message: (
            harness.skill.speak("One."), harness.skill.speak_to(message, "Two.")))
        harness.bus.emit(Message("test.turn", {}, dict(context)))
    assert [(m.context["source"], m.context["destination"]) for m in heard] == [(AGENT, PEER)] * 2


def test_after_the_tap_nothing_of_it_is_left(punchline):
    with _live(punchline) as harness:
        _tap(harness, lambda tap, message: None)
        heard = _said(harness)
        worker = threading.Thread(target=harness.skill.speak, args=("Later.",))
        worker.start()
        worker.join()
        harness.skill.speak("Later still.")
    assert [m.context.get("destination") for m in heard] == [None, None]


def test_tap_peer_believes_only_an_unanswered_tap():
    tap = Message(display.ACTION_EVENT, {}, _hub_context())
    assert speech.tap_peer(tap) == PEER
    assert speech.tap_peer(Message("recognizer_loop:utterance", {}, _hub_context())) is None
    for context in ({}, {"peer": PEER}, {"peer": 5, "source": 5},
                    {"peer": "", "source": ""}, {"peer": PEER, "source": "my.skill"}):
        assert speech.tap_peer(Message(display.ACTION_EVENT, {}, context)) is None, context
    assert speech.tap_peer(None) is None
