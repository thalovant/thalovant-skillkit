"""The gate for what only some connections may do: attacks first, then the four copies."""
from __future__ import annotations

from types import SimpleNamespace

import pytest

from thalovant_skillkit.principal import ConnectionPrincipal, peer_parts, resolve_principal

SKILL = "thalovant-skill-x.thalovant"
PEER = "voice-satellite::7::kitchen::sess-1"
PINS = {"kitchen": 7}
#: Every allowance at once: what an attack must still not get past.
EVERYTHING = dict(
    native_skill_id=SKILL, intents={"x.start", "x.start.intent"}, converse=True, fallback=True,
    fallback_unstamped=True, extra_topics={f"{SKILL}:stop", "mycroft.stop"},
    allow_broadcast_ping=True, probe_topics={"ovos.stop.ping"},
)


def message(topic="recognizer_loop:utterance", *, data=None, **context):
    base = {"peer": PEER, "source": PEER, "session": {"session_id": "ovos-1"}}
    base.update(context)
    return SimpleNamespace(msg_type=topic, context=base,
                           data={"utterances": ["hi"]} if data is None else data)


def derived(topic, *, skill_id=SKILL, destination=PEER, **context):
    """A message ovos-core derived from the speaker's: reversed route."""
    if skill_id is not None:
        context["skill_id"] = skill_id
    return message(topic, source="skills", destination=destination, **context)


def who(msg, pins=PINS, **kwargs):
    return resolve_principal(msg, pins, **kwargs)


# -- attacks ----------------------------------------------------------------------------------


@pytest.mark.parametrize("context", [
    {"client_id": "7", "site_id": "kitchen", "connection_name": "kitchen"},
    {"session": {"session_id": "ovos-1", "peer": PEER, "site_id": "kitchen"}},
])
def test_only_the_stamped_peer_says_who(context):
    stranger = "voice-satellite::9::garage::sess-1"
    assert who(message(peer=stranger, source=stranger, **context), **EVERYTHING) is None
    no_stamp = message(**context)
    del no_stamp.context["peer"]
    assert who(no_stamp, **EVERYTHING) is None
    assert who(no_stamp, None, allow_unpinned=True, **EVERYTHING) is None


def test_data_never_names_the_connection():
    claim = {"peer": PEER, "source": PEER, "connection_name": "kitchen"}
    stranger = "a::9::garage::s"
    assert who(message(data=claim, peer=stranger, source=stranger)) is None


@pytest.mark.parametrize("peer", [
    # the client puts "::" in its user agent to choose the id and the name
    "agent::7::kitchen::9::garage::sess",
    # ... and one extra field with a session that looks like the listener's suffix:
    # the server's id lands where the name is read
    "agent::7::9::garage::deadbeef",
    "agent::7::kitchen::sess::DEADBEEF",
    "agent::7::kitchen::sess::deadbeef0",
    "agent::7::kitchen::sess::deadbee",
    "agent::7::kitchen::sess::deadbeef::cafecafe",
    "agent::7::kitchen",
    "::7::kitchen::sess",
    "agent::7::kitchen::",
    "agent::7::::sess",
    "agent::::kitchen::sess",
    "agent::-7::kitchen::sess",
    "agent::7 ::kitchen::sess",
    "agent::٧::kitchen::sess",
    "agent::²::kitchen::sess",
    "agent::07::kitchen::sess",
    "agent::7::Kitchen::sess",
    "agent::7::kitchen​::sess",
    "agent::" + "7" * 21 + "::kitchen::sess",
    "agent::7::" + "k" * 257 + "::sess",
    "agent::7::kitchen::" + "s" * 513,
    "a" * 5000 + "::7::kitchen::sess",
])
def test_a_peer_that_is_not_the_pinned_stamp(peer):
    pins = {"kitchen": 7, "9": 7, "k" * 257: 7, "": 7}
    assert who(message(peer=peer, source=peer), pins, **EVERYTHING) is None


@pytest.mark.parametrize("peer", [
    "agent::" + "7" * 21 + "::kitchen::sess", "agent::7::" + "k" * 257 + "::sess",
    "agent::-7::kitchen::sess", "agent::\u0667::kitchen::sess", "agent::x::kitchen::sess",
    "agent::::kitchen::sess", "agent::7::9::garage::deadbeef",
])
def test_a_bad_stamp_is_refused_without_pins_too(peer):
    assert who(message(peer=peer, source=peer), None, allow_unpinned=True) is None


def test_the_listeners_suffix_keeps_the_same_connection():
    peer = PEER + "::0123abcd"
    found = who(message(peer=peer, source=peer))
    assert (found.connection_id, found.connection_name, found.peer) == ("7", "kitchen", peer)
    assert peer_parts(peer) == PEER.split("::")


@pytest.mark.parametrize("topic", [
    "other-skill:x.start", f"{SKILL}:x.reset", f"{SKILL}:x.start.intent.intent",
    f"{SKILL}:x.star", f"{SKILL}x.start", f"x.{SKILL}:x.start", f"{SKILL}:", SKILL,
    "ovos.skills.fallback.other-skill.request",
    f"ovos.skills.fallback.{SKILL}.request.more", f"ovos.skills.fallback.{SKILL}",
    "other-skill.converse.request", "recognizer_loop:utterance", "speak", "ovos.stop",
])
def test_a_forged_topic_is_not_admitted(topic):
    assert who(derived(topic), **EVERYTHING) is None


@pytest.mark.parametrize("topic", [f"{SKILL}:x.start", f"ovos.skills.fallback.{SKILL}.request"])
def test_another_skills_stamp_is_refused(topic):
    assert who(derived(topic, skill_id="other-skill"), **EVERYTHING) is None


def test_an_intent_needs_the_stamp_even_where_an_old_fallback_does_not():
    assert who(derived(f"{SKILL}:x.start", skill_id=None), **EVERYTHING) is None


@pytest.mark.parametrize("destination", [
    "a::9::garage::s", ["a::9::garage::s"], [PEER, "a::9::garage::s"], [], None, (PEER,), "skills",
])
def test_a_derived_message_must_go_back_to_the_peer_alone(destination):
    msg = derived(f"{SKILL}:x.start", destination=destination)
    assert who(msg, **EVERYTHING) is None


@pytest.mark.parametrize("change", [
    {"session": None}, {"session": "ovos-1"}, {"session": {}}, {"session": {"session_id": ""}},
    {"session": {"session_id": 5}}, {"session": {"session_id": "s" * 513}},
    {"peer": 7}, {"peer": [PEER]}, {"peer": ""},
])
def test_a_message_that_is_not_shaped_like_one(change):
    assert who(message(**change), **EVERYTHING) is None


@pytest.mark.parametrize("bad", [
    None, "message", SimpleNamespace(), SimpleNamespace(context=None, msg_type="x"),
    SimpleNamespace(context={"peer": PEER, "source": PEER, "session": {"session_id": "s"}}),
])
def test_what_is_not_a_message(bad):
    assert who(bad, **EVERYTHING) is None


@pytest.mark.parametrize("pins", [
    None, {}, [], "kitchen", [("kitchen", 7)], {"kitchen": None}, {"kitchen": True},
    {"kitchen": 7.0}, {"kitchen": "07"}, {"kitchen": " 7"}, {"kitchen": 8}, {"garage": 7},
    {"kitchen": [7]}, {"kitchen": 10 ** 5000},
])
def test_pins_that_do_not_name_this_connection(pins):
    assert who(message(), pins) is None


def test_pins_are_applied_even_when_unpinned_is_allowed():
    assert who(message(), {}, allow_unpinned=True) is None
    assert who(message(), {"kitchen": 8}, allow_unpinned=True) is None
    assert who(message(), [], allow_unpinned=True) is None


@pytest.mark.parametrize("truthy", [1, "yes", [True]])
def test_an_allowance_is_true_or_it_is_off(truthy):
    assert who(message(), None, allow_unpinned=truthy) is None
    for name in ("converse", "fallback", "fallback_unstamped", "allow_broadcast_ping"):
        topic = {"converse": f"{SKILL}.converse.request", "allow_broadcast_ping": "ovos.stop.ping"}
        msg = derived(topic.get(name, f"ovos.skills.fallback.{SKILL}.request"))
        kwargs = {"native_skill_id": SKILL, "probe_topics": {"ovos.stop.ping"}, name: truthy}
        assert who(msg, **kwargs) is None, name


def test_a_string_is_not_a_collection_of_names():
    for name in ("intents", "extra_topics", "probe_topics"):
        with pytest.raises(TypeError):
            who(message(), **{name: "x.start"})


def test_by_default_only_the_connections_own_message_is_admitted():
    assert who(message()).actor_id == "hivemind-connection:7:kitchen"
    for topic in (f"{SKILL}:x.start", f"{SKILL}.converse.request", "mycroft.stop",
                  f"ovos.skills.fallback.{SKILL}.request", "ovos.converse.ping", "ovos.stop.ping"):
        assert who(derived(topic)) is None, topic


def test_without_a_skill_id_no_derived_message_is_admitted():
    kwargs = {**EVERYTHING, "native_skill_id": ""}
    for topic in (":x.start", ".converse.request", "mycroft.stop", "ovos.stop.ping",
                  "ovos.skills.fallback..request"):
        assert who(derived(topic, skill_id=""), **kwargs) is None, topic


def _ping(**changes):
    values = {"skill_id": None, "data": {},
              "session": {"session_id": "s", "converse_handlers": [{"skill_id": SKILL}]}}
    values.update(changes)
    data = values.pop("data")
    msg = derived("ovos.converse.ping", skill_id=values.pop("skill_id"), **values)
    msg.data = data
    return msg


def test_the_broadcast_ping_only_for_a_probe_that_names_this_skill():
    assert who(_ping(), **EVERYTHING)
    assert who(_ping(), **{**EVERYTHING, "allow_broadcast_ping": False}) is None
    assert who(_ping(data={"skill_id": SKILL}), **EVERYTHING) is None
    assert who(_ping(data=None), **EVERYTHING) is None
    other = {"session_id": "s", "converse_handlers": [{"skill_id": "other"}]}
    assert who(_ping(session=other), **EVERYTHING) is None
    assert who(_ping(session={"session_id": "s"}), **EVERYTHING) is None
    sent_by_the_client = message("ovos.converse.ping", data={}, session={
        "session_id": "s", "converse_handlers": [{"skill_id": SKILL}]})
    assert who(sent_by_the_client, **EVERYTHING) is None


def test_a_probe_topic_is_refused_outside_a_probe_even_when_sent_directly():
    kwargs = {"native_skill_id": SKILL, "probe_topics": {"ovos.stop.ping"}}
    assert who(message("ovos.stop.ping"), **kwargs) is None
    assert who(message("ovos.stop.ping"), **kwargs, allow_broadcast_ping=True)


# -- the review's matrix, for the four copies -------------------------------------------------

BOTH = {f"x.{name}{suffix}" for name in ("start",) for suffix in ("", ".intent")}
SHORT = {"x.start"}
COPIES = {
    "companion": dict(intents=BOTH, converse=True, fallback=True),
    "games": dict(intents=BOTH, converse=True, fallback_unstamped=True,
                  extra_topics={f"{SKILL}:stop", f"{SKILL}.stop", "mycroft.stop", "ovos.stop"},
                  probe_topics={"ovos.stop.ping", f"{SKILL}.stop.ping",
                                "ovos.skills.fallback.ping"}),
    "protocol": dict(intents=SHORT, converse=True, fallback=True),
    "recipes": dict(intents=SHORT, converse=True, fallback_unstamped=True, allow_unpinned=True),
}
FALLBACK = f"ovos.skills.fallback.{SKILL}.request"
#: case: (message, pins, companion, games, protocol, recipes)
MATRIX = {
    "direct utterance": (message(), PINS, True, True, True, True),
    "own intent": (derived(f"{SKILL}:x.start"), PINS, True, True, True, True),
    "own .intent": (derived(f"{SKILL}:x.start.intent"), PINS, True, True, False, False),
    "fallback, stamped": (derived(FALLBACK), PINS, True, True, True, True),
    "fallback, unstamped": (derived(FALLBACK, skill_id=None), PINS, False, True, False, True),
    "own stop": (derived(f"{SKILL}:stop"), PINS, False, True, False, False),
    "no pins": (message(), None, False, False, False, True),
}


@pytest.mark.parametrize("case", MATRIX)
@pytest.mark.parametrize("copy", COPIES)
def test_the_reviews_matrix(case, copy):
    msg, pins, *expected = MATRIX[case]
    found = resolve_principal(msg, pins, native_skill_id=SKILL, **COPIES[copy])
    assert bool(found) is expected[list(COPIES).index(copy)]


def test_what_a_principal_says():
    assert who(message()) == ConnectionPrincipal(
        "hivemind-connection:7:kitchen", "kitchen", "7", PEER, "sess-1")
    assert who(message(), {"kitchen": "7"})


@pytest.mark.parametrize("peer", [
    # A client's "::7:" in its user agent moves the stamp: id 7 and name ":12" came out.
    "kitchen::7:::12::client-real::deadbeef",
    "ua::7::kitchen:::s",
    "ua::7:::kitchen::s",
    ":ua::7::kitchen::s",
    "ua:::7::kitchen::s",
    "ua::7::kitchen::s:",
    "ua::7::kitchen:::s::0a1b2c3d",
])
def test_a_field_that_begins_or_ends_with_a_colon_is_refused(peer):
    message = SimpleNamespace(msg_type="x", data={}, context={
        "peer": peer, "source": peer, "session": {"session_id": "s"}})
    assert resolve_principal(message, None, allow_unpinned=True) is None


@pytest.mark.parametrize("peer", ["app::42::7::bob::deadbeef", "a::1::2::s::0123abcd"])
def test_peer_parts_refuses_an_id_the_client_pushed_along(peer):
    """With a suffix, a name of digits is where the server's id landed: the id the
    fields give is the client's (42), so the stamp is no one's."""
    assert peer_parts(peer) is None
    assert who(message(peer=peer, source=peer), None, allow_unpinned=True) is None


def test_a_name_of_digits_without_a_suffix_is_a_name():
    assert peer_parts("agent::7::42::sess") == ["agent", "7", "42", "sess"]


@pytest.mark.parametrize("destination", [PEER, [PEER]])
def test_a_derived_message_back_to_the_peer_is_accepted_in_either_form(destination):
    """ovos-core writes the reversed route as the peer itself or as a list of it."""
    found = who(derived(f"{SKILL}:x.start", destination=destination), **EVERYTHING)
    assert found is not None and found.connection_id == "7"
