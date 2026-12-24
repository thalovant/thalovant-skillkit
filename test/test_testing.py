"""The message double, which every skill was inventing for itself."""
from __future__ import annotations

import time

import pytest

from thalovant_skillkit import location, message_lang, utterance
from thalovant_skillkit.device import device_identity, link_state
from thalovant_skillkit.testing import MONTREAL, DeliveringBus, FakeBus, FakeRouter, message


def test_it_is_shaped_the_way_the_satellite_sends_one():
    msg = message("what time is it")

    assert utterance(msg) == "what time is it"
    assert message_lang(msg, "en-US") == "en-US"


def test_a_language_is_set_unless_it_is_explicitly_removed():
    """A skill tested only against language-less messages is tested against
    something that never arrives."""
    assert message_lang(message("bonjour", lang="fr-FR"), "en-US") == "fr-FR"
    # ...and the escape hatch, for tests that need the absence.
    assert message_lang(message("hello", lang=None), "fr-FR") == "fr-FR"


def test_the_session_language_is_reachable():
    msg = message("bonjour", lang=None, session={"lang": "fr-FR"})

    assert message_lang(msg, "en-US") == "fr-FR"


def test_a_location_can_be_attached_and_is_read_back():
    """Without one, a skill reporting a time or a forecast is tested an hour
    out and a continent away."""
    msg = message("what time is it", location=MONTREAL)

    assert location(msg) == MONTREAL
    assert location(message("what time is it")) is None


def test_extra_data_keys_reach_the_skill():
    msg = message("play it", site_id="kitchen", confidence=0.9)

    assert msg.data["confidence"] == 0.9
    assert msg.context["site_id"] == "kitchen"


def test_an_empty_utterance_does_not_pretend_to_carry_one():
    assert utterance(message("")) == ""


def test_the_bus_records_what_a_skill_said():
    bus = FakeBus()
    bus.emit(message("hello", msg_type="speak"))
    bus.emit(message("ignored", msg_type="mycroft.skill.handler.start"))

    assert bus.spoken() == ["hello"]
    assert len(bus.of_type("mycroft.skill.handler.start")) == 1


def test_the_bus_holds_handlers_so_registration_can_be_checked():
    bus = FakeBus()

    def handler(msg):
        return True

    bus.on("some.event", handler)
    assert bus.handlers["some.event"] == [handler]
    bus.remove("some.event", handler)
    assert bus.handlers["some.event"] == []


def test_the_bus_hears_what_a_current_core_actually_emits():
    """The real core emits `ovos.utterance.speak`, not `speak`. A double that
    knew only the old name reported silence from a skill the hub heard fine --
    which is exactly how a first end-to-end check of a working skill read."""
    bus = FakeBus()
    bus.emit(message("old style", msg_type="speak"))
    bus.emit(message("new style", msg_type="ovos.utterance.speak"))

    assert bus.spoken() == ["old style", "new style"]


def test_the_bus_shows_the_markup_sent_with_each_sentence():
    """Entry N of spoken_ssml belongs to entry N of spoken, None where plain."""
    bus = FakeBus()
    bus.emit(message(msg_type="speak", utterance="plain"))
    bus.emit(message(msg_type="ovos.utterance.speak", utterance="Wait. Now.",
                     utterance_ssml="<speak>Wait. <break/> Now.</speak>"))
    bus.emit(message(msg_type="not.speech", utterance_ssml="<speak>x</speak>"))

    assert bus.spoken() == ["plain", "Wait. Now."]
    assert bus.spoken_ssml() == [None, "<speak>Wait. <break/> Now.</speak>"]


# -- a bus that delivers, and the home router scripted --------------------------------------------


def test_a_delivering_bus_records_and_calls_the_handlers_of_the_type():
    bus = DeliveringBus()
    heard, once = [], []
    bus.on("example.query", heard.append)
    bus.once("example.query", once.append)

    first, second, other = message(msg_type="example.query"), message(msg_type="example.query"), \
        message(msg_type="example.other")
    for sent in (first, second, other):
        bus.emit(sent)

    assert bus.emitted == [first, second, other]  # what `FakeBus` does, unchanged
    assert heard == [first, second] and once == [first]  # `once` hears one message
    bus.remove("example.query", heard.append)
    bus.emit(first)
    assert heard == [first, second]
    assert FakeBus().handlers == {}  # the plain bus still only records


def _router():
    bus = DeliveringBus()
    return bus, FakeRouter(bus)


def _request(bus, sentence, namespace="connector", **data):
    """What a skill puts on the bus: the utterance forwarded, with its correlation added."""
    key = f"thalovant_{namespace}"
    request = sentence.forward(f"thalovant.{namespace}.request", data)
    request.context[key] = {**request.context.get(key, {}), "request_id": data.get("request_id"),
                            "session_id": "the skill's own word, which the router never reads"}
    bus.emit(request)
    return request


def test_a_once_handler_hears_one_message_also_when_a_handler_sends_the_same_type_again():
    bus = DeliveringBus()
    once = []

    def again(sent):  # registered first, so it runs before the once-handler of each delivery
        if sent.data.get("again"):
            bus.emit(message(msg_type="example.query"))

    bus.on("example.query", again)
    bus.once("example.query", once.append)

    bus.emit(message(msg_type="example.query", again=True))

    # The inner delivery reached the once-handler first; the outer one had already read the
    # list of handlers and must not call it a second time.
    assert len(once) == 1 and not once[0].data.get("again")


@pytest.mark.parametrize("delay", [0.0, 0.05])
def test_a_fake_router_closed_by_what_heard_routed_answers_nothing_more(delay):
    bus, router = _router()
    router.delay = delay
    bus.on("thalovant.connector.routed", lambda sent: router.close())

    _request(bus, FakeRouter.stamped("pause", links={"sonos": "online"}),
             request_id="r-1", connector="sonos", verb="pause")
    time.sleep(delay * 3)

    assert len(bus.of_type("thalovant.connector.routed")) == 1
    assert bus.of_type("thalovant.connector.response") == []


def test_the_fake_router_says_routed_and_answers_with_the_routers_stamp():
    bus, router = _router()
    sentence = FakeRouter.stamped("pause", device="42", links={"sonos": "online"})

    _request(bus, sentence, request_id="r-1", connector="sonos", verb="pause")

    routed, = bus.of_type("thalovant.connector.routed")
    answer, = bus.of_type("thalovant.connector.response")
    stamp = {"request_id": "r-1", "session_id": "session-42"}  # the session of the REQUEST
    assert routed.data == {"request_id": "r-1"}
    assert routed.context == answer.context == {
        "source": "thalovant.connector.router", "destination": "skills",
        "thalovant_connector": stamp}
    assert answer.data == {"request_id": "r-1", "origin": "connector", "connector": "sonos",
                           "response_type": "action_done"}
    assert router.last().data["verb"] == "pause" and router.wait_for(1) == router.requests
    # A request that names no connector gets an answer that names none either.
    _request(bus, sentence, request_id="r-2", verb="pause")
    assert "connector" not in bus.of_type("thalovant.connector.response")[1].data


def test_the_fake_router_answers_by_script_then_by_verb_then_by_default():
    bus, router = _router()
    sentence = FakeRouter.stamped("x", links={"sonos": "online"})
    router.default = {"speech_key": "the_default"}
    router.answers["pause"] = {"speech_key": "music_paused"}
    router.script.extend([{"speech_key": "scripted"}, "routed", "silent"])

    for n, verb in enumerate(("pause", "pause", "pause", "pause", "resume")):
        _request(bus, sentence, request_id=f"r-{n}", connector="sonos", verb=verb)

    answers = {sent.data["request_id"]: sent.data.get("speech_key")
               for sent in bus.of_type("thalovant.connector.response")}
    assert answers == {"r-0": "scripted", "r-3": "music_paused", "r-4": "the_default"}
    routed = [sent.data["request_id"] for sent in bus.of_type("thalovant.connector.routed")]
    assert routed == ["r-0", "r-1", "r-3", "r-4"]  # r-1 was routed and never answered; r-2: silence


def test_the_fake_routers_modes_and_a_mode_it_does_not_have():
    bus, router = _router()
    sentence = FakeRouter.stamped("x", links={"sonos": "online"})

    for mode in ("silent", "hold"):
        router.mode = mode
        _request(bus, sentence, request_id=f"r-{mode}", connector="sonos", verb="pause")
    assert bus.of_type("thalovant.connector.routed") == []
    router.mode = "routed"
    _request(bus, sentence, request_id="r-routed", connector="sonos", verb="pause")
    assert len(bus.of_type("thalovant.connector.routed")) == 1
    assert bus.of_type("thalovant.connector.response") == []

    router.mode = "sometimes"
    with pytest.raises(ValueError, match="not a mode"):
        _request(bus, sentence, request_id="r-x", connector="sonos", verb="pause")
    assert len(router.requests) == 4  # every request is kept, whatever became of it


def test_the_fake_router_refuses_what_the_router_refuses():
    bus, router = _router()
    stamped = FakeRouter.stamped("pause", links={"sonos": "online"})

    # Built from nothing: no stamp of the router's, so it is never sent home.
    _request(bus, message("pause"), request_id="r-1", connector="sonos", verb="pause")
    # The stamp is there and the speaking connection is not.
    peerless = FakeRouter.stamped("pause")
    del peerless.context["peer"]
    _request(bus, peerless, request_id="r-2", connector="sonos", verb="pause")
    # No id to tie an answer to: the router says nothing at all.
    _request(bus, stamped, connector="sonos", verb="pause")
    _request(bus, stamped, request_id="", connector="sonos", verb="pause")

    assert bus.of_type("thalovant.connector.routed") == []
    refused = bus.of_type("thalovant.connector.response")
    assert [sent.data["request_id"] for sent in refused] == ["r-1", "r-2"]
    assert all(sent.data["origin"] == "hub" and sent.data["error_code"] == "not_available"
               for sent in refused)
    assert refused[0].context["thalovant_connector"]["session_id"] == "default"  # none was sent
    assert len(router.requests) == 4


def test_the_fake_router_speaks_home_assistants_dialect_too():
    bus, router = _router()
    sentence = FakeRouter.stamped("turn off the light", home="online", session="shared")

    _request(bus, sentence, "home", request_id="h-1", utterance="turn off the light")
    router.script.append(FakeRouter.hub_error("not_linked"))
    _request(bus, sentence, "home", request_id="h-2", utterance="turn off the light")

    done, refused = bus.of_type("thalovant.home.response")
    assert done.data == {"request_id": "h-1", "origin": "home_assistant",
                         "response_type": "action_done", "speech": "",
                         "continue_conversation": False}
    assert done.context == {"source": "thalovant.home.router", "destination": "skills",
                            "thalovant_home": {"request_id": "h-1", "session_id": "shared"}}
    # The router's own error in this dialect: an empty `speech` beside the code.
    assert refused.data == {"request_id": "h-2", "origin": "hub", "response_type": "error",
                            "error_code": "not_linked", "speech": "",
                            "continue_conversation": False}


def test_the_fake_router_makes_the_answers_a_skill_must_not_take():
    bus, router = _router()
    router.mode = "hold"
    request = _request(bus, FakeRouter.stamped("x", session="turn-a"), request_id="r-1",
                       connector="sonos", verb="pause")

    router.routed(request)
    router.routed(request, session_id="turn-b")
    router.respond(request, session_id="turn-b")
    router.respond(request, request_id="r-9")
    router.respond(request, stamp=False)
    router.session = "turn-c"  # ...or stamped on everything it sends from now on
    router.respond(request)

    routed = [sent.context["thalovant_connector"] for sent in
              bus.of_type("thalovant.connector.routed")]
    assert routed == [{"request_id": "r-1", "session_id": "turn-a"},
                      {"request_id": "r-1", "session_id": "turn-b"}]
    other, forged, bare, later = bus.of_type("thalovant.connector.response")
    assert other.context["thalovant_connector"] == {"request_id": "r-1", "session_id": "turn-b"}
    assert forged.data["request_id"] == "r-9"
    assert forged.context["thalovant_connector"] == {"request_id": "r-9", "session_id": "turn-a"}
    assert "thalovant_connector" not in bare.context and bare.data["request_id"] == "r-1"
    assert later.context["thalovant_connector"]["session_id"] == "turn-c"


def test_the_fake_router_answers_late_and_a_closed_one_not_at_all():
    bus, router = _router()
    sentence = FakeRouter.stamped("x", links={"sonos": "online"})
    router.delay = 0.05

    _request(bus, sentence, request_id="r-1", connector="sonos", verb="pause")
    assert len(bus.of_type("thalovant.connector.routed")) == 1  # at once
    assert bus.of_type("thalovant.connector.response") == []    # not yet
    deadline = time.monotonic() + 3.0
    while not bus.of_type("thalovant.connector.response") and time.monotonic() < deadline:
        time.sleep(0.01)
    assert [sent.data["request_id"] for sent in bus.of_type("thalovant.connector.response")] == [
        "r-1"]

    router.delay = 30.0
    _request(bus, sentence, request_id="r-2", connector="sonos", verb="pause")
    router.close()  # the answer still waiting for its delay is dropped, and it listens no more
    _request(bus, sentence, request_id="r-3", connector="sonos", verb="pause")
    time.sleep(0.05)
    assert len(bus.of_type("thalovant.connector.response")) == 1
    assert [sent.data["request_id"] for sent in router.requests] == ["r-1", "r-2"]


def test_what_the_fake_router_tells_a_test_that_asked_too_early():
    _, router = _router()

    with pytest.raises(AssertionError, match="nothing was sent to the router"):
        router.last()
    with pytest.raises(AssertionError, match="only 0 of 1 requests reached the router"):
        router.wait_for(1, timeout=0.05)


def test_a_stamped_utterance_passes_the_kits_own_gate():
    sentence = FakeRouter.stamped("joue Racine carrée", device="1580", lang="fr-FR",
                                  links={"sonos": "online", "jellyfin": "offline"}, home="none",
                                  confidence=0.9)

    assert utterance(sentence) == "joue Racine carrée" and sentence.data["confidence"] == 0.9
    assert message_lang(sentence, "en-US") == "fr-FR"
    assert device_identity(sentence.context).keys == ("1580", "client-1580", "1580")
    assert link_state(sentence.context, "sonos") == "online"
    assert link_state(sentence.context, "jellyfin") == "offline"
    assert link_state(sentence.context, "music_assistant") == "unavailable"
    assert link_state(sentence.context) == "none"
    assert sentence.context["session"] == {"session_id": "session-1580", "lang": "fr-FR"}
    assert link_state(FakeRouter.stamped("x").context) == "unavailable"
    assert FakeRouter.hub_error("agent_unavailable", delivered=True) == {
        "origin": "hub", "response_type": "error", "error_code": "agent_unavailable",
        "delivered": True}
    assert "delivered" not in FakeRouter.hub_error("busy")
