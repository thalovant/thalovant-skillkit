"""Asking a household's home through the hub's router: one answer per question, and only its own
(thalovant_skillkit.connector).

The households here are made up: Zoé Bérubé's and Maël Côté's. Their devices can carry the same
session id (a client that never set one is `default`), both have a "cuisine", and their requests
cross. Nothing but the request id and the router's stamp tells their answers apart.
"""

from __future__ import annotations

import ast
import copy
import inspect
import logging
import re
import threading
import time

import pytest

from thalovant_skillkit import connector
from thalovant_skillkit.connector import (
    ANSWER,
    ANSWER_MARGIN,
    BUSY,
    CLOSED,
    CONNECTOR,
    HOME,
    HUB_ERROR,
    HUB_ERRORS,
    KINDS,
    MAX_IN_FLIGHT,
    NAMESPACES,
    OTHER_HUB_ERROR,
    ROUTED_WAIT,
    ROUTER_DEADLINE,
    TIMEOUT,
    UNROUTED,
    ConnectorLink,
    Outcome,
    new_request_id,
    session_id_of,
)
from thalovant_skillkit.device import link_state
from thalovant_skillkit.safety import speakable
from thalovant_skillkit.testing import DeliveringBus, FakeRouter, _PlainMessage, message

SKILL_ID = "thalovant-skill-example.thalovant"
ZOE, MAEL = "101", "202"  # the devices of Zoé Bérubé's home and of Maël Côté's
KITCHEN = {"target": {"name": "cuisine"}}


def said(text: str = "qu'est-ce qui joue dans la cuisine", device: str = ZOE, **more):
    """An utterance of `device`, stamped as the router stamps one, with Sonos linked and up."""
    more.setdefault("links", {"sonos": "online"})
    return FakeRouter.stamped(text, device=device, **more)


class World:
    """A delivering bus, the scripted router on it, and a link with waits short enough to test."""

    def __init__(self, **options):
        self.bus = DeliveringBus()
        self.router = FakeRouter(self.bus)
        options.setdefault("routed_wait", 0.15)
        options.setdefault("answer_wait", 0.3)
        self.link = ConnectorLink(self.bus, SKILL_ID, **options)

    def ask_in_thread(self, *args, **kwargs):
        """Run one `ask` as the hub does: on its own thread, blocked until its answer."""
        box: dict = {}

        def run():
            box["outcome"] = self.link.ask(*args, **kwargs)

        worker = threading.Thread(target=run, daemon=True)
        worker.start()
        return worker, box

    def close(self):
        self.link.close()
        self.router.close()


@pytest.fixture
def world():
    made = World()
    yield made
    made.close()


def playing(title: str, artist: str) -> dict:
    return {
        "response_type": "query_answer",
        "speech_key": "music_now_playing_by",
        "placeholders": {"title": title, "artist": artist, "player": "Cuisine"},
    }


# -- the wire ------------------------------------------------------------------------------------


def test_the_request_is_the_utterance_forwarded_and_addressed_to_the_router(world):
    sentence = said(lang="fr-FR")
    before = {key: dict(value) if isinstance(value, dict) else value
              for key, value in sentence.context.items()}

    outcome = world.link.ask(sentence, "sonos", "now_playing", KITCHEN)

    request = world.router.last()
    assert request.msg_type == "thalovant.connector.request"
    assert request.data == {
        "request_id": outcome.request_id,
        "connector": "sonos",
        "verb": "now_playing",
        "args": KITCHEN,
        "lang": "fr-FR",  # the utterance's own language when the caller names none
    }
    # The speaking connection, its session and the router's stamp travel with the request...
    assert request.context["peer"] == sentence.context["peer"]
    assert request.context["session"] == sentence.context["session"]
    assert request.context["thalovant_home"] == sentence.context["thalovant_home"]
    # ...the correlation is ADDED to the stamp, never put in its place...
    assert request.context["thalovant_connector"] == {
        **sentence.context["thalovant_connector"],
        "request_id": outcome.request_id,
        "session_id": "session-101",
    }
    # ...and only the addresses are the skill's: the router, never the device that spoke.
    assert request.context["source"] == sentence.context["peer"]
    assert request.context["destination"] == "thalovant.connector.router"
    assert sentence.context == before  # the utterance itself is left as it came
    assert link_state(request.context, "sonos") == "online"  # the gate still reads the request


def test_the_caller_names_the_language_the_words_and_keeps_its_own_arguments(world):
    args = {"media": {"query": "Racine carrée"}}
    world.link.ask(said(), "home_assistant", "play_media", args, lang="fr-CA",
                   text="joue Racine carrée")

    sent = world.router.last().data
    assert (sent["lang"], sent["text"]) == ("fr-CA", "joue Racine carrée")
    assert sent["args"] == args and sent["args"] is not args
    world.link.ask(said(), "sonos", "pause")
    assert world.router.last().data["args"] == {} and "text" not in world.router.last().data


def test_a_sentence_with_no_speaking_connection_is_sent_under_the_skills_id(world):
    sentence = message("pause", session=None)  # a local device: no peer, no session, no stamp

    outcome = world.link.ask(sentence, "sonos", "pause")

    request = world.router.last()
    assert request.context["source"] == SKILL_ID
    assert request.context["thalovant_connector"] == {
        "request_id": outcome.request_id, "session_id": "default"}
    # The scripted router does what the real one does with a request it never stamped.
    assert (outcome.kind, outcome.hub_error) == (HUB_ERROR, "not_available")


def test_home_assistants_dialect_carries_the_words_and_what_the_caller_built(world):
    sentence = said("éteins la lumière de la cuisine", home="online", lang="fr-FR")
    world.router.default = {"response_type": "action_done", "speech": "C'est éteint."}

    outcome = world.link.ask_home(sentence)

    request = world.router.last()
    assert request.msg_type == "thalovant.home.request"
    assert request.data == {"request_id": outcome.request_id, "lang": "fr-FR",
                            "utterance": "éteins la lumière de la cuisine"}
    assert request.context["destination"] == "thalovant.home.router"
    assert request.context["thalovant_home"] == {
        **sentence.context["thalovant_home"],
        "request_id": outcome.request_id,
        "session_id": "session-101",
    }
    assert request.context["thalovant_connector"] == sentence.context["thalovant_connector"]
    assert outcome.kind == ANSWER and outcome.answer["origin"] == "home_assistant"
    assert outcome.speech(lang="fr-FR") == "C'est éteint."

    action = {"v": 1, "capability": "power_off", "target": {"name": "cuisine"}}
    world.link.ask_home(sentence, "éteins la cuisine", lang="fr-CA", conversation_id="thread-7",
                        action=action)
    assert world.router.last().data == {
        "request_id": world.router.last().data["request_id"],
        "utterance": "éteins la cuisine",
        "lang": "fr-CA",
        "conversation_id": "thread-7",
        "action": action,
    }


def test_a_message_that_cannot_forward_is_still_sent_with_its_own_context(world):
    stamped = said()
    plain = _PlainMessage(stamped.msg_type, dict(stamped.data), dict(stamped.context))

    outcome = world.link.ask(plain, "sonos", "pause")

    request = world.router.last()
    assert isinstance(request, _PlainMessage) and request.context is not plain.context
    assert request.context["thalovant_connector"]["device"] == ZOE
    assert "request_id" not in plain.context["thalovant_connector"]
    assert outcome.kind == ANSWER


# -- how a request ends --------------------------------------------------------------------------


def test_the_homes_answer_is_an_answer_also_when_it_is_the_homes_own_error(world):
    world.router.answers["now_playing"] = playing("Racine carrée", "Zoé Bérubé")
    world.router.answers["pause"] = {"response_type": "error", "error_code": "timeout"}

    fine = world.link.ask(said(), "sonos", "now_playing", KITCHEN)
    failed = world.link.ask(said(), "sonos", "pause", KITCHEN)

    assert fine.kind == ANSWER and fine.hub_error is None and fine.delivered is False
    assert fine.answer["origin"] == "connector" and fine.answer["connector"] == "sonos"
    assert fine.answer["speech_key"] == "music_now_playing_by"
    # `timeout` from the speakers at home is not the router's `timeout`: a different sentence.
    assert failed.kind == ANSWER and failed.hub_error is None
    assert failed.answer["error_code"] == "timeout"


@pytest.mark.parametrize("code", sorted(HUB_ERRORS))
def test_an_error_the_router_answered_itself_is_told_apart(world, code):
    world.router.script.append(FakeRouter.hub_error(code))

    outcome = world.link.ask(said(), "sonos", "pause", KITCHEN)

    assert outcome.kind == HUB_ERROR and outcome.hub_error == code
    assert outcome.answer["origin"] == "hub" and outcome.delivered is False
    assert outcome.speech() == "" and outcome.values() == {}


def test_the_seven_errors_of_the_router_are_the_ones_named():
    assert HUB_ERRORS == {"not_linked", "agent_unavailable", "busy", "not_available",
                          "invalid_request", "unsupported", "timeout"}
    assert KINDS == (ANSWER, HUB_ERROR, UNROUTED, TIMEOUT, BUSY, CLOSED)


def test_a_code_a_newer_router_added_is_still_the_routers_own(world):
    world.router.script.append(FakeRouter.hub_error("quota_exceeded"))
    world.router.script.append({"origin": "hub", "response_type": "error", "error_code": 7})

    for _ in range(2):
        outcome = world.link.ask(said(), "sonos", "pause")
        assert outcome.kind == HUB_ERROR and outcome.hub_error == OTHER_HUB_ERROR


def test_delivered_says_a_change_may_have_happened_and_only_the_router_can_say_it(world):
    world.router.script.append(FakeRouter.hub_error("agent_unavailable", delivered=True))
    world.router.script.append(FakeRouter.hub_error("agent_unavailable", delivered=False))
    world.router.script.append({"response_type": "error", "error_code": "agent_unavailable",
                                "delivered": True})  # the home's own word: not believed

    sent, never, home = (world.link.ask(said(), "sonos", "pause") for _ in range(3))

    assert (sent.hub_error, sent.delivered) == ("agent_unavailable", True)
    assert (never.hub_error, never.delivered) == ("agent_unavailable", False)
    assert home.kind == ANSWER and home.delivered is False


def test_the_routers_own_error_in_home_assistants_dialect(world):
    world.router.script.append(FakeRouter.hub_error("not_linked"))

    outcome = world.link.ask_home(said("éteins la lumière", home="none"))

    assert (outcome.kind, outcome.hub_error) == (HUB_ERROR, "not_linked")
    assert outcome.answer["speech"] == "" and outcome.answer["continue_conversation"] is False


def test_no_router_at_all_is_unrouted_and_not_a_timeout():
    world = World(routed_wait=0.1, answer_wait=5.0)
    world.router.mode = "silent"
    started = time.monotonic()

    outcome = world.link.ask(said(), "sonos", "pause")

    assert outcome == Outcome(UNROUTED, outcome.request_id)
    assert 0.1 <= time.monotonic() - started < 2.0  # the routed wait, and not the answer's
    assert world.link.in_flight() == 0
    world.close()


def test_a_routed_request_nobody_answers_is_the_skills_own_timeout():
    world = World(routed_wait=5.0, answer_wait=0.2)
    world.router.mode = "routed"
    started = time.monotonic()

    outcome = world.link.ask(said(), "sonos", "pause")

    assert outcome == Outcome(TIMEOUT, outcome.request_id)
    assert outcome.hub_error is None  # not the router's `timeout`, which is an answer
    assert 0.2 <= time.monotonic() - started < 2.0  # counted from `routed`, which came at once
    assert world.link.in_flight() == 0
    world.close()


def test_one_request_can_wait_less_than_the_others():
    world = World(answer_wait=5.0)
    world.router.mode = "routed"
    started = time.monotonic()

    outcome = world.link.ask(said(), "sonos", "now_playing", answer_wait=0.05)

    assert outcome.kind == TIMEOUT and time.monotonic() - started < 2.0
    world.close()


def test_an_answer_is_final_whenever_it_arrives_before_routed_included(world):
    world.router.mode = "hold"
    worker, box = world.ask_in_thread(said(), "sonos", "now_playing", KITCHEN)
    request = world.router.wait_for(1)[0]

    world.router.respond(request, playing("Formidable", "Maël Côté"))  # no `routed` first
    worker.join(2)

    assert box["outcome"].kind == ANSWER
    world.router.routed(request)  # the notice comes after: nobody waits on it any more
    assert world.link.in_flight() == 0


def test_the_first_answer_is_the_answer(world):
    world.router.mode = "hold"
    world.link._lock = threading.RLock()  # so this thread can deliver while it holds the lock
    worker, box = world.ask_in_thread(said(), "sonos", "now_playing", KITCHEN)
    request = world.router.wait_for(1)[0]

    with world.link._lock:  # the handler, once woken, cannot remove its wait until both are in
        world.router.respond(request, playing("Racine carrée", "Zoé Bérubé"))
        assert world.link.in_flight() == 1
        world.router.respond(request, playing("Une autre", "Quelqu'un"))
    worker.join(2)

    assert len(world.bus.of_type("thalovant.connector.response")) == 2
    assert box["outcome"].values()["title"] == "Racine carrée"


# -- isolation -----------------------------------------------------------------------------------


def test_two_households_with_the_same_session_and_the_same_request_each_get_their_own(world):
    world.router.mode = "hold"
    zoe = said(device=ZOE, session="default")
    mael = said(device=MAEL, session="default")
    first, zoes = world.ask_in_thread(zoe, "sonos", "now_playing", KITCHEN, lang="fr-FR")
    second, maels = world.ask_in_thread(mael, "sonos", "now_playing", KITCHEN, lang="fr-FR")
    requests = {request.context["thalovant_home"]["device"]: request
                for request in world.router.wait_for(2)}

    # The same words, the same room, the same session id, at the same moment: only the request
    # id and the device in the router's stamp differ.
    assert requests[ZOE].data["args"] == requests[MAEL].data["args"] == KITCHEN
    assert (requests[ZOE].context["session"]["session_id"]
            == requests[MAEL].context["session"]["session_id"] == "default")
    assert requests[ZOE].data["request_id"] != requests[MAEL].data["request_id"]
    assert world.link.in_flight() == 2

    # The answers come back in the other order, between the `routed` notices.
    world.router.routed(requests[MAEL])
    world.router.respond(requests[MAEL], playing("Formidable", "Maël Côté"))
    second.join(2)
    assert maels["outcome"].values()["artist"] == "Maël Côté"
    assert "outcome" not in zoes and world.link.in_flight() == 1  # hers is still on its way
    world.router.routed(requests[ZOE])
    world.router.respond(requests[ZOE], playing("Racine carrée", "Zoé Bérubé"))
    first.join(2)

    assert zoes["outcome"].values() == {"title": "Racine carrée", "artist": "Zoé Bérubé",
                                        "player": "Cuisine"}
    assert zoes["outcome"].request_id == requests[ZOE].data["request_id"]
    assert maels["outcome"].request_id == requests[MAEL].data["request_id"]
    assert world.link.in_flight() == 0


def test_an_answer_that_is_not_this_requests_wakes_nobody(world):
    world.router.mode = "hold"
    worker, box = world.ask_in_thread(said(session="turn-a"), "sonos", "now_playing", KITCHEN)
    request = world.router.wait_for(1)[0]
    other = playing("Celle d'un autre", "Quelqu'un")
    world.router.routed(request)

    # Another session's stamp on this request's id.
    world.router.respond(request, other, session_id="turn-b")
    # Another request's id, in the data and in the stamp.
    world.router.respond(request, other, request_id=new_request_id())
    # This request's id in the data, another one in the router's stamp.
    forged = FakeRouter.stamped("x").forward("thalovant.connector.response", {
        "request_id": request.data["request_id"], **other})
    forged.context = {"thalovant_connector": {"request_id": new_request_id(),
                                              "session_id": "turn-a"}}
    world.bus.emit(forged)
    # This request's id with no stamp of the router at all, then with one that is not a mapping.
    world.router.respond(request, other, stamp=False)
    forged.context = {"thalovant_connector": "turn-a"}
    world.bus.emit(forged)
    # No id, or an id that is not text.
    for data in ({}, {"request_id": ""}, {"request_id": 7}):
        world.bus.emit(message(msg_type="thalovant.connector.response", **data))
    # The right id and session, in the other dialect: a home answer is not a connector's.
    as_home = message(msg_type="thalovant.home.response", request_id=request.data["request_id"],
                      context={"thalovant_home": {"request_id": request.data["request_id"],
                                                  "session_id": "turn-a"}})
    world.bus.emit(as_home)

    time.sleep(0.05)
    assert "outcome" not in box and world.link.in_flight() == 1
    world.router.respond(request, playing("Racine carrée", "Zoé Bérubé"))
    worker.join(2)
    assert box["outcome"].values()["title"] == "Racine carrée"


def test_a_routed_notice_with_another_sessions_stamp_does_not_start_the_long_wait(world):
    world.router.mode = "hold"
    worker, box = world.ask_in_thread(said(session="turn-a"), "sonos", "pause")
    request = world.router.wait_for(1)[0]

    world.router.routed(request, session_id="turn-b")
    worker.join(2)

    assert box["outcome"].kind == UNROUTED  # nothing of this turn's said `routed`


def test_a_router_that_stamps_another_session_on_everything_reaches_nobody(world):
    world.router.session = "somebody-else"

    assert world.link.ask(said(), "sonos", "pause").kind == UNROUTED


def test_a_late_answer_after_the_wait_ended_is_nobodys(world):
    world.router.delay = 0.45  # after the answer wait (0.3 s) is over
    world.router.default = playing("Trop tard", "Zoé Bérubé")

    late = world.link.ask(said(device=ZOE), "sonos", "now_playing", KITCHEN)
    assert late.kind == TIMEOUT and world.link.in_flight() == 0

    # Somebody else asks before the late answer lands, and waits for an answer of their own.
    world.router.delay = 0.0
    world.router.mode = "hold"
    worker, box = world.ask_in_thread(said(device=MAEL), "sonos", "now_playing", KITCHEN,
                                      answer_wait=5.0)
    request = world.router.wait_for(2)[1]
    world.router.routed(request)

    def late_answers() -> list:
        return [sent for sent in world.bus.of_type("thalovant.connector.response")
                if sent.data["request_id"] == late.request_id]

    deadline = time.monotonic() + 3.0
    while not late_answers() and time.monotonic() < deadline:
        time.sleep(0.01)
    time.sleep(0.05)
    assert len(late_answers()) == 1 and "outcome" not in box  # it came, and woke nobody
    world.router.respond(request, playing("Formidable", "Maël Côté"))
    worker.join(2)
    assert box["outcome"].values()["title"] == "Formidable"
    assert world.link.in_flight() == 0


def test_one_home_that_never_answers_does_not_hold_another_back():
    world = World(answer_wait=1.0)
    world.router.mode = "hold"
    slow, slows = world.ask_in_thread(said(device=ZOE, session="default"), "sonos", "pause")
    quick, quicks = world.ask_in_thread(said(device=MAEL, session="default"), "sonos", "pause")
    requests = {request.context["thalovant_home"]["device"]: request
                for request in world.router.wait_for(2)}
    for request in requests.values():
        world.router.routed(request)
    started = time.monotonic()

    world.router.respond(requests[MAEL])
    quick.join(2)
    assert quicks["outcome"].kind == ANSWER and time.monotonic() - started < 0.5
    assert "outcome" not in slows and world.link.in_flight() == 1
    slow.join(3)
    assert slows["outcome"].kind == TIMEOUT
    world.close()


def test_nothing_about_a_household_stays_on_the_link(world):
    held_before = sorted(vars(world.link))
    world.router.default = playing("Racine carrée", "Zoé Bérubé")
    for device in (ZOE, MAEL):
        world.link.ask(said(device=device, session=f"s-{device}"), "sonos", "now_playing", KITCHEN)
        world.link.ask_home(said("éteins la cuisine", device=device, session=f"s-{device}"))

    assert sorted(vars(world.link)) == held_before and world.link._waits == {}
    held = repr({name: value for name, value in vars(world.link).items()
                 if name not in ("bus", "_handlers")})
    # a lock prints the place it is kept at ("at 0x7f2021..."), which can hold a device's digits
    held = re.sub(r" at 0x[0-9a-f]+", "", held)
    for word in ("Racine", "Zoé", "cuisine", "Cuisine", ZOE, MAEL, "s-101"):
        assert word not in held


def test_one_line_is_logged_per_request_with_its_id_and_no_name(world, caplog):
    world.router.default = playing("Racine carrée", "Zoé Bérubé")
    with caplog.at_level(logging.INFO, logger="thalovant_skillkit.connector"):
        outcome = world.link.ask(said(), "sonos", "now_playing", KITCHEN)

    (line,) = [record.getMessage() for record in caplog.records]
    assert line.startswith(f"sonos now_playing request {outcome.request_id}: answer after ")
    # the id is 32 random hexadecimal digits, and three of them can be a device's ("101")
    line = line.replace(outcome.request_id, "")
    for word in ("Racine", "Zoé", "cuisine", ZOE, "session-101"):
        assert word not in line


# -- bounded, and closed -------------------------------------------------------------------------


def test_a_flood_of_unanswered_requests_stays_bounded():
    world = World(routed_wait=0.3, answer_wait=0.3)
    world.router.mode = "silent"
    most = []
    outcomes: list[Outcome] = []
    lock = threading.Lock()

    def ask(n: int) -> None:
        outcome = world.link.ask(said(device=str(1000 + n), session="default"), "sonos", "pause")
        with lock:
            outcomes.append(outcome)
            most.append(world.link.in_flight())

    started = time.monotonic()
    workers = [threading.Thread(target=ask, args=(n,), daemon=True) for n in range(200)]
    for worker in workers:
        worker.start()
        most.append(world.link.in_flight())
    for worker in workers:
        worker.join(5)
    elapsed = time.monotonic() - started

    kinds = [outcome.kind for outcome in outcomes]
    assert len(kinds) == 200 and set(kinds) == {UNROUTED, BUSY}
    assert max(most) <= MAX_IN_FLIGHT == world.link.max_in_flight == 4
    # Only what was let in was sent, and the others were told at once instead of queueing.
    assert len(world.router.requests) == kinds.count(UNROUTED) >= MAX_IN_FLIGHT
    assert kinds.count(BUSY) >= 150 and elapsed < 3.0
    assert world.link.in_flight() == 0 and world.link._waits == {}
    # ...and the link is as good as new: the next request is asked and answered.
    world.router.mode = "answer"
    assert world.link.ask(said(), "sonos", "pause").kind == ANSWER
    world.close()


def test_the_cap_is_the_callers_to_set_and_a_refused_request_is_not_sent():
    world = World(max_in_flight=1)
    world.router.mode = "hold"
    worker, box = world.ask_in_thread(said(device=ZOE), "sonos", "pause")
    request = world.router.wait_for(1)[0]

    refused = world.link.ask(said(device=MAEL), "sonos", "pause")

    assert refused == Outcome(BUSY, refused.request_id) and len(world.router.requests) == 1
    world.router.respond(request)
    worker.join(2)
    assert box["outcome"].kind == ANSWER
    assert world.link.ask(said(device=MAEL), "sonos", "pause").kind == UNROUTED  # room again
    world.close()


def test_close_during_a_wait_ends_it_at_once_as_closed():
    world = World(routed_wait=5.0, answer_wait=5.0)
    world.router.mode = "hold"
    waiting = [world.ask_in_thread(said(device=ZOE), "sonos", "pause"),
               world.ask_in_thread(said(device=MAEL), "sonos", "pause")]
    requests = world.router.wait_for(2)
    world.router.routed(requests[0])  # one is past `routed`, the other is not
    started = time.monotonic()

    world.link.close()
    for worker, _ in waiting:
        worker.join(2)

    assert time.monotonic() - started < 1.0  # not the five seconds either wait had left
    assert [box["outcome"].kind for _, box in waiting] == [CLOSED, CLOSED]
    assert world.link.closed and world.link.in_flight() == 0
    # It no longer listens: an answer that comes now reaches no handler of the link.
    for namespace in NAMESPACES:
        assert world.bus.handlers[namespace.routed] == []
        assert world.bus.handlers[namespace.response] == []
    world.router.respond(requests[0])
    # Asked afterwards: closed, and nothing is put on the bus.
    after = world.link.ask(said(), "sonos", "pause")
    assert after == Outcome(CLOSED, after.request_id) and len(world.router.requests) == 2
    world.link.close()  # twice is once
    world.router.close()


def test_an_answer_that_arrived_before_close_is_still_the_answer(world):
    world.router.mode = "hold"
    world.link._lock = threading.RLock()  # so this thread can answer and close under the lock
    worker, box = world.ask_in_thread(said(), "sonos", "pause")
    request = world.router.wait_for(1)[0]

    with world.link._lock:  # the handler cannot read its answer until both have happened
        world.router.respond(request)
        world.link.close()
    worker.join(2)

    assert box["outcome"].kind == ANSWER and world.link.closed


def test_a_bus_that_refuses_a_listener_on_the_way_out_does_not_stop_the_close(world, caplog):
    def refuse(event, handler):
        raise RuntimeError("the bus is gone")

    world.bus.remove = refuse
    with caplog.at_level(logging.DEBUG, logger="thalovant_skillkit.connector"):
        world.link.close()

    assert world.link.closed
    del world.bus.remove  # the fixture's own close still needs the real one


def test_a_bus_that_cannot_send_is_a_router_out_of_reach(world, caplog):
    def refuse(sent):
        raise ConnectionError("the bus is down")

    world.bus.emit = refuse
    with caplog.at_level(logging.WARNING, logger="thalovant_skillkit.connector"):
        outcome = world.link.ask(said(), "sonos", "pause")

    assert outcome.kind == UNROUTED and world.link.in_flight() == 0
    assert "could not send a sonos pause request" in caplog.text
    del world.bus.emit


def test_a_bus_that_is_not_connected_is_not_sent_to_and_nobody_waits(world, caplog):
    # A bus client that lost its connection parks whoever sends until it is back, for longer
    # than both waits of the link. The link reads what the client says of itself instead.
    world.bus.connected_event = threading.Event()  # as a bus client carries it; not set

    started = time.monotonic()
    with caplog.at_level(logging.WARNING):
        outcome = world.link.ask(said(), "sonos", "pause", KITCHEN)

    assert outcome.kind == UNROUTED and outcome.answer is None
    assert time.monotonic() - started < 0.1  # no wait for a `routed` nobody can send
    assert world.bus.emitted == [] and world.router.requests == []
    assert world.link.in_flight() == 0
    assert "the bus is not connected: sonos pause request not sent" in caplog.text

    world.bus.connected_event.set()  # connected again: the next request goes out
    assert world.link.ask(said(), "sonos", "pause", KITCHEN).kind == ANSWER


class HoldingBus(DeliveringBus):
    """A bus whose `emit` does not return while `held` is set: what a bus client does to
    whoever sends when its connection drops under the send."""

    def __init__(self):
        super().__init__()
        self.held = threading.Event()
        self.entered = threading.Event()
        self.released = threading.Event()
        self.sends = 0

    def emit(self, msg):
        if self.held.is_set() and msg.msg_type.endswith(".request"):
            self.sends += 1
            self.entered.set()
            self.released.wait(10)
        super().emit(msg)


def held_world(**options):
    world = World.__new__(World)
    world.bus = HoldingBus()
    world.router = FakeRouter(world.bus)
    options.setdefault("routed_wait", 0.15)
    options.setdefault("answer_wait", 0.3)
    world.link = ConnectorLink(world.bus, SKILL_ID, **options)
    world.bus.held.set()
    return world


def settle(world, seconds=2.0):
    """Let the bus go, and wait until the link has seen its send come back."""
    world.bus.held.clear()
    world.bus.released.set()
    deadline = time.monotonic() + seconds
    while world.link._held and time.monotonic() < deadline:
        time.sleep(0.005)
    assert world.link._held == 0


def test_a_send_the_bus_holds_does_not_hold_the_handler_past_its_wait():
    """CodeRabbit on #98: `emit` blocked before either wait started, so a handler was held for
    as long as the bus held the send, whatever `routed_wait` said."""
    world = held_world()

    started = time.monotonic()
    outcome = world.link.ask(said(), "sonos", "pause", KITCHEN)
    elapsed = time.monotonic() - started

    assert outcome.kind == UNROUTED and outcome.answer is None
    assert 0.1 < elapsed < 1.0, elapsed  # `routed_wait`, not the ten seconds the bus held it
    assert world.link.in_flight() == 0 and world.bus.sends == 1
    settle(world)
    world.close()


def test_a_request_the_bus_held_goes_out_as_it_was_asked_whatever_the_caller_did_since():
    """CodeRabbit on #99: the request shared the caller's nested dictionaries. A skill that
    filled the same one for its next sentence, after `UNROUTED`, changed what the router got
    under the first request id once the bus let go."""
    world = held_world()
    args = {"target": {"name": "cuisine"},
            "media": {"query": "jazz", "readings": [{"query": "jazz manouche"}]}}
    asked = copy.deepcopy(args)

    outcome = world.link.ask(said(), "sonos", "play_media", args)
    assert outcome.kind == UNROUTED and world.router.requests == []
    args["target"]["name"] = "chambre"  # the next sentence, built in the same dictionary
    args["media"]["query"] = "metal"
    args["media"]["readings"].append({"query": "trash metal"})
    args["extra"] = True
    settle(world)

    late = world.router.requests[-1]
    assert late.data["request_id"] == outcome.request_id
    assert late.data["args"] == asked
    world.close()


def test_a_home_assistant_action_the_bus_held_goes_out_as_it_was_asked():
    world = held_world()
    action = {"v": 1, "capability": "light.turn_on", "targets": [{"name": "cuisine"}]}
    asked = copy.deepcopy(action)

    outcome = world.link.ask_home(said(links={"home_assistant": "online"}), "allume la cuisine",
                                  action=action)
    assert outcome.kind == UNROUTED
    action["capability"] = "lock.unlock"
    action["targets"][0]["name"] = "porte d'entrée"
    settle(world)

    late = world.router.requests[-1]
    assert late.data["request_id"] == outcome.request_id
    assert late.data["action"] == asked and late.data["utterance"] == "allume la cuisine"
    world.close()


def test_a_request_the_bus_held_past_close_goes_out_as_it_was_asked():
    world = held_world(routed_wait=5.0, answer_wait=5.0)
    args = {"target": {"name": "cuisine"}}
    worker, box = world.ask_in_thread(said(), "sonos", "pause", args)
    assert world.bus.entered.wait(2)

    world.link.close()
    worker.join(2)
    assert box["outcome"].kind == CLOSED
    args["target"]["name"] = "chambre"
    world.bus.held.clear()
    world.bus.released.set()

    late = world.router.wait_for(1)[-1]
    assert late.data["request_id"] == box["outcome"].request_id
    assert late.data["args"] == {"target": {"name": "cuisine"}}
    world.router.close()


def test_the_caller_keeps_its_own_arguments_and_gets_none_of_the_request_s(world):
    args = {"target": {"name": "cuisine"}}
    assert world.link.ask(said(), "sonos", "pause", args).kind == ANSWER
    sent = world.router.last().data["args"]
    assert sent == args and sent is not args and sent["target"] is not args["target"]
    assert args == {"target": {"name": "cuisine"}}


def test_a_request_that_cannot_be_copied_is_refused_and_nothing_is_sent(world):
    with pytest.raises(ValueError, match="plain data"):
        world.link.ask(said(), "sonos", "pause", {"target": threading.Lock()})
    assert world.router.requests == [] and world.link.in_flight() == 0
    assert world.link.ask(said(), "sonos", "pause", KITCHEN).kind == ANSWER


def test_close_ends_a_request_whose_send_the_bus_still_holds():
    world = held_world(routed_wait=5.0, answer_wait=5.0)
    worker, box = world.ask_in_thread(said(), "sonos", "pause")
    assert world.bus.entered.wait(2)  # the send is inside the bus, and stays there
    started = time.monotonic()

    world.link.close()
    worker.join(2)

    assert not worker.is_alive() and time.monotonic() - started < 1.0
    assert box["outcome"].kind == CLOSED and world.link.in_flight() == 0
    world.bus.released.set()
    world.router.close()


def test_while_the_bus_holds_a_send_the_next_request_is_not_sent(caplog):
    """A handler per request must not be parked behind a bus that is not sending: the link
    sends nothing more until the send it already handed over has come back."""
    world = held_world()
    assert world.link.ask(said(device=ZOE), "sonos", "pause").kind == UNROUTED
    assert world.link._held == 1

    threads, started = threading.active_count(), time.monotonic()
    with caplog.at_level(logging.WARNING, logger="thalovant_skillkit.connector"):
        refused = [world.link.ask(said(device=MAEL), "sonos", "pause") for _ in range(20)]

    assert {outcome.kind for outcome in refused} == {UNROUTED}
    # At once (twenty waits for `routed` would take three seconds), and nothing was sent.
    assert time.monotonic() - started < 1.0 and world.bus.sends == 1
    assert "the bus still holds an earlier request: sonos pause request not sent" in caplog.text
    assert world.link.in_flight() == 0 and threading.active_count() <= threads
    settle(world)  # the bus lets go: the held request goes out late, and the link is usable
    assert len(world.router.requests) == 1
    assert world.link.ask(said(device=MAEL), "sonos", "pause").kind == ANSWER
    world.close()


def test_a_send_that_came_back_in_time_is_not_counted_as_held(world):
    world.router.mode = "silent"
    assert world.link.ask(said(), "sonos", "pause").kind == UNROUTED  # sent; nobody routed it
    assert world.link._held == 0
    world.router.mode = "answer"
    assert world.link.ask(said(), "sonos", "pause").kind == ANSWER


def test_a_handler_that_fails_after_the_router_said_routed_ends_the_wait(world):
    """A bus that delivers in the sending thread can raise out of `emit` after `routed`: the
    request is then unrouted at once, as it was when the handler itself sent."""
    world.router.mode = "routed"

    def fail(_message):
        raise RuntimeError("another listener of the request failed")

    world.bus.on("thalovant.connector.request", fail)
    started = time.monotonic()
    outcome = world.link.ask(said(), "sonos", "pause", answer_wait=5.0)

    assert outcome.kind == UNROUTED and time.monotonic() - started < 1.0
    world.bus.remove("thalovant.connector.request", fail)


def test_no_thread_to_send_on_is_a_router_out_of_reach(world, caplog, monkeypatch):
    class NoThread:
        def __init__(self, *args, **kwargs):
            pass

        def start(self):
            raise RuntimeError("can't start new thread")

    monkeypatch.setattr(connector.threading, "Thread", NoThread)
    started = time.monotonic()
    with caplog.at_level(logging.WARNING, logger="thalovant_skillkit.connector"):
        outcome = world.link.ask(said(), "sonos", "pause")

    assert outcome.kind == UNROUTED and time.monotonic() - started < 0.1
    assert world.bus.emitted == [] and world.link._held == 0 and world.link.in_flight() == 0
    assert world.link._senders == 0  # the thread that never started is not counted as sending
    assert "could not send a sonos pause request" in caplog.text


def test_a_bus_client_that_drops_under_the_send_does_not_hold_the_handler(monkeypatch):
    """The bus client the kit locks, itself: a connection lost between the link's check and the
    send parks the sender for `CONNECT_WAIT_S + SEND_RECONNECT_TIMEOUT_S` (10 s each; 20.0 s
    measured on 0.46.0) and then drops the message. Shortened here to 0.5 s each."""
    client_module = pytest.importorskip("ovos_bus_client.client.client")
    waits = ("CONNECT_WAIT_S", "SEND_RECONNECT_TIMEOUT_S")
    if not all(hasattr(client_module.MessageBusClient, name) for name in waits):
        pytest.skip("this bus client does not wait by these two numbers")

    class DropsAfterTheCheck(threading.Event):
        """Says "connected" to its first reader, the link's check, and the truth afterwards."""

        def __init__(self):
            super().__init__()
            self.asked = 0

        def is_set(self):
            self.asked += 1
            return True if self.asked == 1 else super().is_set()

    monkeypatch.setattr(client_module.MessageBusClient, "CONNECT_WAIT_S", 0.5)
    monkeypatch.setattr(client_module.MessageBusClient, "SEND_RECONNECT_TIMEOUT_S", 0.5)
    client = client_module.MessageBusClient()
    client.started_running = True  # as after run_forever(): a lost connection, not a new client
    client.connected_event = DropsAfterTheCheck()
    link = ConnectorLink(client, SKILL_ID, routed_wait=0.15, answer_wait=0.3)

    started = time.monotonic()
    outcome = link.ask(said(), "sonos", "pause")
    elapsed = time.monotonic() - started

    assert outcome.kind == UNROUTED and elapsed < 0.6, elapsed  # the client parks for a second
    assert link._held == 1
    deadline = time.monotonic() + 5.0
    while link._held and time.monotonic() < deadline:
        time.sleep(0.01)
    assert link._held == 0 and 0.8 < time.monotonic() - started < 4.0  # the client gave up
    link.close()


class LaterListener:
    """A listener of the request that was registered after the router: it runs once the router
    has said `routed` (or has answered), and keeps the bus's `emit` from returning until the
    test lets go."""

    def __init__(self, world: World) -> None:
        """Listen on `world`'s bus, behind its router, and hold every send from now on."""
        self.world = world
        self.release = threading.Event()
        self.before = set(threading.enumerate())
        world.bus.on(CONNECTOR.request, self)

    def __call__(self, _request) -> None:
        """Hold the thread that sends until `let_go`."""
        self.release.wait(10)

    def senders(self) -> list[threading.Thread]:
        """The link's sender threads that are alive now and were not before this listener."""
        return [thread for thread in threading.enumerate()
                if thread.name == "connector-send" and thread not in self.before]

    def let_go(self, seconds: float = 5.0) -> None:
        """Let every held send return, and wait until the link has seen them all come back."""
        self.release.set()
        for thread in self.senders():
            thread.join(seconds)
        assert self.senders() == [] and self.world.link._senders == 0
        self.world.bus.remove(CONNECTOR.request, self)


def test_a_send_the_bus_holds_after_routed_starts_no_thread_per_request(caplog):
    """CodeRabbit on #99: a send was counted only while nothing had said `routed`. With a later
    listener of the request holding `emit` after the router's `routed`, every further request
    started one more sender thread that never came back, whatever `max_in_flight` said."""
    world = World(max_in_flight=1, routed_wait=0.5)
    world.router.mode = "routed"
    later = LaterListener(world)

    assert world.link.ask(said(device=ZOE), "sonos", "pause").kind == TIMEOUT  # it was routed
    assert len(later.senders()) == 1  # and its send is not back

    with caplog.at_level(logging.WARNING, logger="thalovant_skillkit.connector"):
        first = world.link.ask(said(device=MAEL), "sonos", "pause")  # waits for the sender
        started = time.monotonic()
        more = [world.link.ask(said(device=MAEL), "sonos", "pause") for _ in range(20)]
        elapsed = time.monotonic() - started

    assert {outcome.kind for outcome in (first, *more)} == {UNROUTED}
    assert elapsed < 2.0, elapsed  # told at once: twenty waits for a sender take ten seconds
    assert len(later.senders()) == 1 and len(world.router.requests) == 1  # nothing more was sent
    assert "no thread to send on, 1 still inside the bus: sonos pause request" in caplog.text
    assert world.link.in_flight() == 0
    later.let_go()  # the listener returns: the sender is back, and the link sends again
    world.router.mode = "answer"
    assert world.link.ask(said(device=MAEL), "sonos", "pause").kind == ANSWER
    world.close()


def test_a_send_the_bus_holds_after_the_answer_starts_no_thread_per_request():
    """The same when the router answers before the later listener runs: the answer is the
    handler's at once, and the send that has not come back still counts."""
    world = World(max_in_flight=1, routed_wait=0.5)
    later = LaterListener(world)

    assert world.link.ask(said(device=ZOE), "sonos", "pause").kind == ANSWER  # not held for it
    assert len(later.senders()) == 1

    refused = [world.link.ask(said(device=MAEL), "sonos", "pause") for _ in range(5)]

    assert {outcome.kind for outcome in refused} == {UNROUTED}
    assert len(later.senders()) == 1 and len(world.router.requests) == 1
    later.let_go()
    assert world.link.ask(said(device=MAEL), "sonos", "pause").kind == ANSWER
    world.close()


def test_sends_held_after_their_answer_stay_within_the_cap():
    """With the default cap, four requests are answered while their sends are still inside the
    bus; the fifth finds no thread to send on, and no fifth thread is started."""
    world = World(routed_wait=0.5)
    later = LaterListener(world)

    answered = [world.link.ask(said(device=str(300 + n)), "sonos", "pause") for n in range(6)]

    kinds = [outcome.kind for outcome in answered]
    assert kinds == [ANSWER] * MAX_IN_FLIGHT + [UNROUTED] * 2
    assert len(later.senders()) == world.link._senders == MAX_IN_FLIGHT
    assert len(world.router.requests) == MAX_IN_FLIGHT and world.link._held == 0
    later.let_go()
    assert world.link.ask(said(), "sonos", "pause").kind == ANSWER
    world.close()


def test_a_request_waits_for_a_sender_that_is_on_its_way_back():
    """A send that is slow to come back is not a refusal: the next request waits for it within
    its own `routed_wait`, and is sent when it is back."""
    world = World(max_in_flight=1, routed_wait=5.0)
    later = LaterListener(world)
    assert world.link.ask(said(device=ZOE), "sonos", "pause").kind == ANSWER

    worker, box = world.ask_in_thread(said(device=MAEL), "sonos", "pause")
    deadline = time.monotonic() + 2.0
    while world.link.in_flight() == 0 and time.monotonic() < deadline:
        time.sleep(0.005)
    assert world.link.in_flight() == 1 and len(world.router.requests) == 1  # waiting, not sent
    started = time.monotonic()
    later.release.set()  # the first send comes back
    worker.join(2)

    assert not worker.is_alive() and time.monotonic() - started < 1.0  # not its five seconds
    assert box["outcome"].kind == ANSWER and len(world.router.requests) == 2
    later.let_go()
    world.close()


def test_requests_one_after_the_other_never_meet_their_own_sender():
    """On a bus that delivers in the emitting thread the answer wakes the handler while the
    sender is still on its way out of `emit`. With a cap of one, the next request waits that
    moment out: none is refused."""
    world = World(max_in_flight=1)

    kinds = {world.link.ask(said(), "sonos", "pause").kind for _ in range(200)}

    assert kinds == {ANSWER} and len(world.router.requests) == 200
    world.close()


def test_close_ends_a_request_that_waits_for_a_sender(caplog):
    world = World(max_in_flight=1, routed_wait=5.0)
    later = LaterListener(world)
    assert world.link.ask(said(device=ZOE), "sonos", "pause").kind == ANSWER
    worker, box = world.ask_in_thread(said(device=MAEL), "sonos", "pause")
    deadline = time.monotonic() + 2.0
    while world.link.in_flight() == 0 and time.monotonic() < deadline:
        time.sleep(0.005)
    assert world.link.in_flight() == 1
    started = time.monotonic()

    with caplog.at_level(logging.WARNING, logger="thalovant_skillkit.connector"):
        world.link.close()
        worker.join(2)

    assert not worker.is_alive() and time.monotonic() - started < 1.0
    assert box["outcome"].kind == CLOSED and len(world.router.requests) == 1
    assert "request not sent" not in caplog.text  # closed, not a bus that holds
    later.let_go()
    world.router.close()


def test_a_link_built_for_a_skill_uses_its_bus_and_closes_with_it():
    bus = DeliveringBus()
    router = FakeRouter(bus)
    unloaded = []

    class Skill:
        skill_id = SKILL_ID

        def __init__(self):
            self._bus = bus

        def default_shutdown(self, *args, **kwargs):
            unloaded.append((args, kwargs))
            return "unloaded"

    skill = Skill()
    link = ConnectorLink.for_skill(skill, routed_wait=0.1, answer_wait=0.2, max_in_flight=2)

    assert (link.bus, link.skill_id, link.max_in_flight) == (bus, SKILL_ID, 2)
    assert link.ask(said(), "sonos", "pause").kind == ANSWER
    assert skill.default_shutdown("now", wait=True) == "unloaded"  # what OVOS calls to unload it
    assert link.closed and unloaded == [(("now",), {"wait": True})]
    router.close()


def test_a_skill_without_a_bus_or_an_unload_hook():
    class Unbound:
        skill_id = SKILL_ID

    with pytest.raises(ValueError, match="no bus yet"):
        ConnectorLink.for_skill(Unbound())

    class Plain:  # nothing to wrap: the skill closes the link itself
        _bus = DeliveringBus()

    link = ConnectorLink.for_skill(Plain())
    assert link.skill_id == "" and not hasattr(Plain, "default_shutdown")
    link.close()


# -- what the caller may pass --------------------------------------------------------------------


def test_the_caller_may_check_a_request_before_anything_is_sent(world):
    seen = []

    def validate(connector_id, verb, args):
        seen.append((connector_id, verb, args))
        if verb == "explode":
            raise LookupError("no such verb")
        return {**args, "checked": True}

    world.link.validate = validate
    args = {"target": {"name": "cuisine"}}

    world.link.ask(said(), "sonos", "pause", args)
    assert seen == [("sonos", "pause", args)] and seen[0][2] is not args
    assert world.router.last().data["args"] == {**args, "checked": True}  # the checked copy goes

    with pytest.raises(LookupError):
        world.link.ask(said(), "sonos", "explode")
    assert len(world.router.requests) == 1 and world.link.in_flight() == 0


def test_validate_is_a_constructor_option():
    world = World(validate=lambda connector_id, verb, args: {"verb": verb})
    world.link.ask(said(), "jellyfin", "resume")
    assert world.router.last().data["args"] == {"verb": "resume"}
    world.close()


def test_the_callers_request_id_is_sent_when_it_is_one_this_module_makes(world):
    request_id = new_request_id()

    outcome = world.link.ask(said(), "sonos", "pause", request_id=request_id)
    home = world.link.ask_home(said("éteins", home="online"), request_id=new_request_id())

    assert outcome.request_id == request_id == world.router.requests[0].data["request_id"]
    assert home.request_id == world.router.requests[1].data["request_id"]
    for bad in ("1", "kitchen", request_id.upper(), request_id + "0", request_id[:-1] + "g", 7):
        with pytest.raises(ValueError, match="32 hexadecimal digits"):
            world.link.ask(said(), "sonos", "pause", request_id=bad)
    assert len(world.router.requests) == 2


def test_a_request_id_still_waiting_is_never_asked_twice(world):
    world.router.mode = "hold"
    request_id = new_request_id()
    worker, box = world.ask_in_thread(said(), "sonos", "pause", request_id=request_id)
    request = world.router.wait_for(1)[0]

    with pytest.raises(ValueError, match="already waiting"):
        world.link.ask(said(device=MAEL), "sonos", "pause", request_id=request_id)

    world.router.respond(request)
    worker.join(2)
    assert box["outcome"].kind == ANSWER and len(world.router.requests) == 1


def test_a_request_id_is_128_random_bits_and_fresh_every_time():
    ids = {new_request_id() for _ in range(1000)}
    assert len(ids) == 1000
    assert all(len(one) == 32 and int(one, 16) < 2**128 and one == one.lower() for one in ids)


@pytest.mark.parametrize("options", [
    {"routed_wait": 0}, {"routed_wait": -1}, {"routed_wait": float("inf")},
    {"routed_wait": "3"}, {"routed_wait": True}, {"answer_wait": float("nan")},
    {"answer_wait": None}, {"max_in_flight": 0}, {"max_in_flight": 2.5},
    {"max_in_flight": True},
])
def test_a_wait_or_a_cap_that_is_no_number_is_refused_when_the_link_is_built(options):
    bus = DeliveringBus()
    with pytest.raises(ValueError):
        ConnectorLink(bus, SKILL_ID, **options)
    assert bus.handlers == {}  # and nothing was left listening


def test_a_request_that_cannot_be_built_is_refused_before_anything_is_sent(world):
    for connector_id, verb in (("", "pause"), ("sonos", ""), (None, "pause"), ("sonos", 7),
                               ("  ", "pause")):
        with pytest.raises(ValueError, match="must be a name"):
            world.link.ask(said(), connector_id, verb)
    for wait in (0, -2, float("inf"), "1", False):
        with pytest.raises(ValueError, match="answer_wait"):
            world.link.ask(said(), "sonos", "pause", answer_wait=wait)
    assert world.router.requests == [] and world.link.in_flight() == 0


# -- words that are somebody else's --------------------------------------------------------------


def test_the_answers_values_are_cleaned_before_they_reach_a_line(world):
    world.router.default = {"response_type": "query_answer", "speech_key": "music_now_playing_by",
                            "placeholders": {
                                "title": "<speak>Racine {carrée}</speak>",
                                "artist": "Zoé [Bérubé] (live|studio)",
                                "player": "   ",          # cleans to nothing: left out
                                "markup": "<audio src='x'/>",
                                "level": 30,
                                "on": True,               # not a number to say
                                "ratio": 0.5,
                                "nothing": None,
                                "list": ["a"],
                                7: "seven",
                            }}

    values = world.link.ask(said(), "sonos", "now_playing").values(lang="fr-FR")

    assert values == {"title": "Racine carrée", "artist": "Zoé Bérubé live studio", "level": 30}
    for mark in "<>{}[]()|":
        assert all(mark not in str(value) for value in values.values())


def test_values_and_speech_of_an_answer_that_carries_none(world):
    world.router.script.extend([{"placeholders": "title"}, {"placeholders": None}, {}])
    for _ in range(3):
        outcome = world.link.ask(said(), "sonos", "pause")
        assert outcome.kind == ANSWER and outcome.values() == {} and outcome.speech() == ""
    for kind in (UNROUTED, TIMEOUT, BUSY, CLOSED, ANSWER, HUB_ERROR):
        empty = Outcome(kind, new_request_id())
        assert (empty.speech(), empty.values(), empty.hub_error, empty.delivered) == (
            "", {}, None, False)


def test_home_assistants_words_go_through_the_kits_cleaner(world):
    raw = "C'est <break time='5s'/>éteint. Voir https://example.com/x maintenant"
    world.router.default = {"response_type": "action_done", "speech": raw}
    outcome = world.link.ask_home(said("éteins la cuisine", home="online"))

    words = outcome.speech(lang="fr-FR")
    assert words == speakable(raw, 600, lang="fr-FR") and words.startswith("C'est éteint. Voir")
    assert "<" not in words and "://" not in words
    assert len(outcome.speech(12)) <= 12  # the caller's limit is the cleaner's
    world.router.default = {"response_type": "action_done", "speech": "x" * 5000}
    assert len(world.link.ask_home(said("éteins", home="online")).speech()) <= 600


# -- the numbers, and what the module is made of -------------------------------------------------


def test_the_waits_are_the_routers_numbers_with_their_margins():
    bus = DeliveringBus()
    link = ConnectorLink(bus, SKILL_ID)

    assert (ROUTED_WAIT, ROUTER_DEADLINE, ANSWER_MARGIN, MAX_IN_FLIGHT) == (3.0, 12.0, 1.5, 4)
    assert (link.routed_wait, link.answer_wait, link.max_in_flight) == (3.0, 13.5, 4)
    # The skill waits longer than the router, and the margin is more than its half-second pass.
    assert link.answer_wait > ROUTER_DEADLINE and ANSWER_MARGIN > 0.5
    link.close()


def test_the_two_dialects_are_the_routers_and_one_link_hears_both():
    assert (CONNECTOR.request, CONNECTOR.routed, CONNECTOR.response) == (
        "thalovant.connector.request", "thalovant.connector.routed",
        "thalovant.connector.response")
    assert (HOME.request, HOME.routed, HOME.response) == (
        "thalovant.home.request", "thalovant.home.routed", "thalovant.home.response")
    assert (CONNECTOR.router, CONNECTOR.stamp) == ("thalovant.connector.router",
                                                   "thalovant_connector")
    assert (HOME.router, HOME.stamp) == ("thalovant.home.router", "thalovant_home")
    bus = DeliveringBus()
    link = ConnectorLink(bus, SKILL_ID)
    assert sorted(bus.handlers) == sorted(
        [CONNECTOR.routed, CONNECTOR.response, HOME.routed, HOME.response])
    assert all(len(handlers) == 1 for handlers in bus.handlers.values())
    link.close()


def test_the_session_is_the_turns_own_and_default_where_there_is_none():
    assert session_id_of(message("x", session={"session_id": "turn-a"})) == "turn-a"
    for session in (None, {}, {"session_id": ""}, {"session_id": 7}, "turn-a"):
        assert session_id_of(message("x", context={"session": session})) == "default"
    assert session_id_of(object()) == "default"


def test_the_module_needs_no_package_the_kit_does_not_already_depend_on():
    """The connectors' closed verb sets live in a package of their own: a caller that has it
    passes `validate=`, and this module never imports it."""
    tree = ast.parse(inspect.getsource(connector))
    imported = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            imported.update(alias.name.split(".")[0] for alias in node.names)
        elif isinstance(node, ast.ImportFrom):
            imported.add((node.module or "").split(".")[0])
    assert imported == {"__future__", "collections", "copy", "dataclasses", "functools", "logging",
                        "math", "secrets", "threading", "time", "typing", "thalovant_skillkit"}


def test_the_module_keeps_no_table_that_grows():
    """Module-level names are constants written in the source, never filled at run time."""
    for node in ast.parse(inspect.getsource(connector)).body:
        if isinstance(node, (ast.Assign, ast.AnnAssign)) and node.value is not None:
            targets = node.targets if isinstance(node, ast.Assign) else [node.target]
            for target in targets:
                for name in ast.walk(target):
                    if isinstance(name, ast.Name):
                        assert name.id.isupper() or name.id.startswith("__"), name.id
            assert not (isinstance(node.value, (ast.Dict, ast.List, ast.Set))
                        and not getattr(node.value, "keys", None)
                        and not getattr(node.value, "elts", None)), node.lineno
