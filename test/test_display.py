"""What a skill shows on a screen: the cards the helpers build, the sizes they
refuse, how a card rides on every way of speaking, and what comes back when
a card is tapped."""
from __future__ import annotations

import base64
import hashlib
import json
import re
import sys
from pathlib import Path

import pytest

from thalovant_skillkit import display, moments, speech, visuals
from thalovant_skillkit.testing_ovos import skill_harness

FIXTURE = Path(__file__).parent / "fixtures" / "thalovant-skill-punchline"
SPEECH = ("ovos.utterance.speak", "speak")
ALICE = {"session_id": "alice", "lang": "en-US"}
PNG = b"\x89PNG\r\n\x1a\n" + bytes(24)
LAYOUT = "import thalovant.widgets;\nwidget root = Title(text: data.place);\n"
SHA = hashlib.sha256(LAYOUT.encode("utf-8")).hexdigest()


@pytest.fixture(scope="module")
def punchline():
    sys.path.insert(0, str(FIXTURE))
    try:
        from thalovant_skill_punchline import PunchlineSkill

        yield PunchlineSkill
    finally:
        sys.path.remove(str(FIXTURE))
        sys.modules.pop("thalovant_skill_punchline", None)


@pytest.fixture(autouse=True)
def _layouts_sent_fresh():
    display.forget_sent_layouts()
    yield
    display.forget_sent_layouts()


def _live(skill_type):
    return skill_harness(skill_type, skill_id="punchline.test", scheduler=False,
                         bus_options={"emit_legacy": False})


def _said(harness):
    """Every speak, once.

    One handler object on both spellings of the topic: the bus (ovos-utils FakeBus, as the real
    client) delivers the mirrored legacy/`ovos.*` pair to a single handler once, but to two
    different lambdas twice, which counted every reply double.
    """
    heard = []

    def hear(message):
        heard.append(message)

    for topic in SPEECH:
        harness.bus.on(topic, hear)
    return heard


def _turn(harness, action, session=ALICE):
    from ovos_bus_client.message import Message

    harness.skill.add_event("test.turn", lambda message: action(message))
    harness.bus.emit(Message("test.turn", {"utterance": "x"}, {"session": dict(session)}))
    harness.skill.remove_event("test.turn")


# -- the cards ------------------------------------------------------------------------


def test_a_text_card_is_a_title_and_a_body():
    card = display.text("Cloudy with a high of eleven.", title="Toronto",
                        actions=[display.action("tomorrow", "Tomorrow")], ttl=60)
    assert card.as_dict() == {
        "kind": "text", "title": "Toronto", "body": "Cloudy with a high of eleven.",
        "actions": [{"id": "tomorrow", "label": "Tomorrow"}], "ttl": 60.0,
    }
    assert display.text("x", ttl=None).as_dict()["ttl"] is None
    assert "ttl" not in display.text("x").as_dict()


def test_a_list_card_takes_rows_or_bare_labels():
    card = display.list_card(["milk", display.item("eggs", 12, icon="check", identifier="e")],
                             title="Groceries", identifier="groceries")
    assert card.as_dict()["items"] == [{"label": "milk"},
                                       {"label": "eggs", "value": "12", "icon": "check", "id": "e"}]
    assert card.as_dict()["id"] == "groceries"


def test_a_weather_card_prints_its_figures_as_given():
    card = display.weather("Toronto", condition="Cloudy", icon="cloudy", temperature=11,
                           high=12.5, low=-3.0, unit="°", wind="west 20 km/h",
                           days=[display.item("Wed", "9°", icon="rain")])
    entry = card.as_dict()
    assert entry["title"] == "Toronto" and entry["body"] == "Cloudy" and entry["icon"] == "cloudy"
    assert entry["figures"] == {"temperature": "11", "high": "12.5", "low": "-3", "unit": "°",
                                "wind": "west 20 km/h"}
    assert entry["items"] == [{"label": "Wed", "value": "9°", "icon": "rain"}]


def test_a_media_card_embeds_its_bytes():
    card = display.media(PNG, "image/png", title="Front door")
    assert card.as_dict()["image"] == {"mime": "image/png",
                                       "data": base64.b64encode(PNG).decode("ascii")}


def test_a_layout_travels_inline_with_every_card(tmp_path):
    """0.29.0 sent the text once per process: the Mark II, asking after another
    client had, got a hash it did not have and drew the words (2026-11-05)."""
    (tmp_path / "gui" / "thalovant").mkdir(parents=True)
    (tmp_path / "gui" / "thalovant" / "weather.day.rfwtxt").write_text(LAYOUT, encoding="utf-8")
    layout = display.layout_file(object(), "weather.day", root=tmp_path)
    assert layout.sha256 == hashlib.sha256(LAYOUT.encode("utf-8")).hexdigest()
    first = display.layout(layout, data={"place": "Toronto"}, body="Cloudy.",
                           actions=[display.action("refresh", "Refresh")]).as_dict()
    assert first["layout"] == {"name": "weather.day", "sha256": layout.sha256, "rfw": LAYOUT}
    assert first["data"] == {"place": "Toronto"} and first["body"] == "Cloudy."
    again = display.layout(layout, data={"place": "Ottawa"}).as_dict()
    assert again["layout"] == {"name": "weather.day", "sha256": layout.sha256, "rfw": LAYOUT}, (
        "a second satellite asking after the first still gets the text")
    display.forget_sent_layouts()  # kept for 0.29.0 callers
    assert display.layout(layout).as_dict()["layout"]["rfw"] == LAYOUT


def test_the_layout_is_read_beside_the_skills_module(punchline, tmp_path):
    with pytest.raises(display.CardError, match="not found"):
        display.layout_file(punchline, "weather.day")
    with pytest.raises(display.CardError, match="plain name"):
        display.layout_file(punchline, "Weather Day", root=tmp_path)


def test_the_layout_is_found_in_the_directory_of_the_skills_own_module(tmp_path, monkeypatch):
    """Without `root=` and without OVOS's `root_dir`, the directory searched is
    the one holding the module that defines the skill's class: a layout
    planted beside such a module is read, and its text is what was planted."""
    import importlib.util
    import sys

    module = tmp_path / "planted_skill.py"
    module.write_text("class PlantedSkill:\n    pass\n", encoding="utf-8")
    spec = importlib.util.spec_from_file_location("planted_skill", module)
    loaded = importlib.util.module_from_spec(spec)
    monkeypatch.setitem(sys.modules, "planted_skill", loaded)  # as an import does
    spec.loader.exec_module(loaded)
    layout_dir = tmp_path.joinpath(*display.LAYOUT_DIR)
    layout_dir.mkdir(parents=True)
    (layout_dir / "score.rfwtxt").write_text("widget root = Text(text: data.score);\n",
                                             encoding="utf-8")

    layout = display.layout_file(loaded.PlantedSkill(), "score")

    assert layout.name == "score"
    assert layout.text == "widget root = Text(text: data.score);\n"
    assert display.layout_file(loaded.PlantedSkill, "score") == layout


def test_a_clear_takes_the_cards_down():
    assert display.clear().as_dict() == {"kind": "clear"}
    assert display.clear("punchline").as_dict() == {"kind": "clear", "skill": "punchline"}


@pytest.mark.parametrize("build, why", [
    (lambda: display.text(""), "title or a body"),
    (lambda: display.text("x", identifier="../etc"), "plain id"),
    (lambda: display.text("x", title="t" * 121), "longer than 120"),
    (lambda: display.text("b" * 1001), "longer than 1000"),
    (lambda: display.text("x", ttl=0), "ttl is seconds"),
    (lambda: display.text("x", ttl=10 ** 9), "ttl is seconds"),
    (lambda: display.text("x", actions=[display.action(f"a{i}", "A") for i in range(5)]),
     "at most 4 actions"),
    (lambda: display.text("x", actions=[display.action("a", "A"), display.action("a", "B")]),
     "share an id"),
    (lambda: display.action("bad id", "x"), "plain id"),
    (lambda: display.action("ok", "l" * 41), "longer than 40"),
    (lambda: display.list_card([]), "needs items"),
    (lambda: display.list_card([str(i) for i in range(13)]), "at most 12"),
    (lambda: display.weather("Toronto"), "needs figures"),
    (lambda: display.weather("Toronto", icon="volcano", temperature=1), "not one of"),
    (lambda: display.weather("Toronto", temperature=float("nan")), "finite"),
    (lambda: display.media(PNG, "image/gif"), "not one of"),
    (lambda: display.media(b"", "image/png"), "is bytes"),
    (lambda: display.media(bytes(display.MAX_IMAGE_BYTES + 1), "image/png"), "at most"),
    (lambda: display.layout(display.Layout("w", LAYOUT, SHA),
                            data={"big": "x" * display.MAX_DATA_BYTES}), "at most"),
    (lambda: display.layout(display.Layout("w", LAYOUT, SHA), data={"f": object()}),
     "must be JSON"),
    # Review follow-ups on #47: what the satellite's strict JSON reader and its
    # image check would refuse is refused here, with a reason, not a traceback.
    (lambda: display.layout(display.Layout("w", LAYOUT, SHA), data={"t": float("nan")}),
     "finite numbers"),
    (lambda: display.layout(display.Layout("w", LAYOUT, SHA), data={"t": float("inf")}),
     "finite numbers"),
    (lambda: display.layout(display.Layout("w", LAYOUT, SHA), image=("a path", "image/png")),
     "is bytes"),
    (lambda: display.layout(display.Layout("w", LAYOUT, SHA), image=(b"", "image/png")),
     "is bytes"),
    (lambda: display.layout(display.Layout("w", LAYOUT, SHA), image=(PNG, "image/gif")),
     "not one of"),
    (lambda: display.layout(display.Layout("w", LAYOUT, SHA), image=PNG), "(bytes, mime)"),
    (lambda: display.weather("Toronto", temperature=10 ** 400), "a screen can print"),
    (lambda: display.item("x", 10 ** 400), "a screen can print"),
])
def test_what_the_satellite_would_not_show_fails_here(build, why):
    with pytest.raises(display.CardError, match=why):
        build()


# -- on a reply ------------------------------------------------------------------------


def test_a_card_rides_on_speak_speak_dialog_and_speak_to(punchline):
    """`speak` and `speak_dialog` keep OVOS's signatures, so the card goes
    around them in a `showing` block; the kit's own `speak_to` and
    `speak_varied_dialog` take it as an argument."""
    card = display.text("It is sunny.", title="Toronto")

    def spoken(message):
        with display.showing(card):
            harness.skill.speak("It is sunny.")

    def dialog(message):
        with display.showing(card):
            harness.skill.speak_dialog("joke")

    with _live(punchline) as harness:
        heard = _said(harness)
        _turn(harness, spoken)
        _turn(harness, dialog)
        _turn(harness, lambda message: harness.skill.speak_to(message, "Sunny.", display=card))
        _turn(harness, lambda message: harness.skill.speak_varied_dialog("joke", display=card))
    assert len(heard) == 4
    for message in heard:
        assert message.data["meta"]["display"] == card.as_dict()
        assert message.data["meta"]["skill"] == "punchline.test"
    assert heard[1].data["meta"]["dialog"] == "joke"


def test_a_showing_block_attaches_the_card_to_every_reply_inside(punchline):
    card = display.text("Both.", title="Twice")

    def answer(message):
        with display.showing(card):
            harness.skill.speak("One.")
            harness.skill.speak_dialog("joke")
        harness.skill.speak("Three.")

    with _live(punchline) as harness:
        heard = _said(harness)
        _turn(harness, answer)
    assert [m.data["meta"].get("display") is not None for m in heard] == [True, True, False]


def test_a_reply_without_a_card_is_unchanged(punchline):
    with _live(punchline) as harness:
        heard = _said(harness)
        _turn(harness, lambda message: harness.skill.speak_dialog("joke"))
    assert "display" not in heard[0].data["meta"]


# -- what comes back --------------------------------------------------------------------


def test_a_tap_on_this_skills_card_reaches_the_handler(punchline):
    from ovos_bus_client.message import Message

    taps = []
    mine = {"card": "punchline.test:text", "action": "again", "skill": "punchline.test"}
    with _live(punchline) as harness:
        handler = lambda tap, message: taps.append(tap)  # noqa: E731 - the same one twice
        harness.skill.add_display_action_handler(handler)
        harness.skill.add_display_action_handler(handler)
        for data in (
            {**mine, "at": 1.0},
            {"card": "weather:x", "action": "again", "skill": "weather", "at": 2.0},
            {"card": "punchline.test:other", "action": "again", "skill": "", "at": 3.0},
            {"card": "../x", "action": "again", "skill": "punchline.test", "at": 4.0},
            mine,
        ):
            harness.bus.emit(Message(display.ACTION_EVENT, data, {"session": dict(ALICE)}))
    assert [(t.card, t.at) for t in taps] == [("punchline.test:text", 1.0),
                                            ("punchline.test:other", 3.0)]
    assert taps[0] == display.Tap("punchline.test:text", "again", "punchline.test", 1.0)
    assert display.tap("not a report") is None
    assert display.tap({**mine, "at": float("inf")}) is None
    # An integer too large for a float is not a time; it used to raise
    # OverflowError out of the bus handler instead of being dropped.
    assert display.tap({**mine, "at": 10 ** 400}) is None
    assert display.tap({**mine, "at": 7}) == display.Tap("punchline.test:text", "again",
                                                          "punchline.test", 7.0)


def test_a_fullscreen_layout_says_so_and_an_ordinary_one_does_not(tmp_path):
    (tmp_path / "gui" / "thalovant").mkdir(parents=True)
    (tmp_path / "gui" / "thalovant" / "scene.rfwtxt").write_text(
        "import core.widgets;\nwidget root = Text(text: 'x');")
    display.forget_sent_layouts()
    file = display.layout_file(None, "scene", root=tmp_path)
    assert display.layout(file, fullscreen=True).as_dict()["fullscreen"] is True
    assert "fullscreen" not in display.layout(file).as_dict()


# -- numbers are printed as they are --------------------------------------------------------


@pytest.mark.parametrize("given, shown", [
    (2.99, "2.99"), (1.25, "1.25"), (0.05, "0.05"), (0.004, "0.004"), (-0.04, "-0.04"),
    (99.95, "99.95"), (1.3574, "1.3574"), (12.5, "12.5"), (-3.0, "-3"), (11, "11"),
    (-0.0, "0"), (11.333333333333334, "11.33"), (0.1 + 0.2, "0.3"), (3.14159265, "3.14"),
    (29.999999999999996, "30"), (0.000123456, "0.000123"), (0.00001, "0.00001"),
    (-1e-17, "0"), (-0.123456, "-0.123"), (1234567.891011, "1234567.89"),
    (1e16, "10000000000000000"),
])
def test_a_figure_says_what_the_skill_sent(given, shown):
    assert display.weather("x", temperature=given).figures["temperature"] == shown
    assert display.item("x", given).value == shown


def test_a_figure_the_satellite_would_cut_is_built_and_not_sent():
    """The satellite cuts a figure after 24 characters, which changes a number:
    the builder takes it, as before, and the card is not sent."""
    for number in (10 ** 30, 1e300, -(10 ** 24)):
        card = display.weather("x", temperature=number)
        with pytest.raises(display.CardError, match="would be cut"):
            card.check()
        assert display.attach(None, card) is None
    assert display.item("x", 10 ** 30).value == "1" + "0" * 30  # a row holds 160


# -- the builders refuse nothing new ----------------------------------------------------------
#
# Skill code builds a card before it speaks: a builder that raised where 0.42.1 did not
# would cost the words, not only the card.

GOOD = display.Layout("w", LAYOUT, SHA)


@pytest.mark.parametrize("build, why", [
    (lambda: display.text("x", actions=[display.action("a", "")]), "action label is empty"),
    (lambda: display.text("x", actions=[display.action("a", "  \n")]), "action label is empty"),
    (lambda: display.list_card([""]), "needs items"),
    (lambda: display.list_card([display.Item(" ")]), "needs items"),
    (lambda: display.weather("x", condition="   "), "needs figures"),
    (lambda: display.weather("x", days=[display.item("")]), "needs figures"),
    (lambda: display.media(b"GIF89a" + bytes(20), "image/png"), "not image/png"),
    (lambda: display.media(PNG, "image/jpeg"), "not image/jpeg"),
    (lambda: display.media(b"RIFF1234WAVE" + bytes(8), "image/webp"), "not image/webp"),
    (lambda: display.layout(GOOD, image=(PNG, "image/webp")), "not image/webp"),
    (lambda: display.layout(display.Layout("Bad Name", LAYOUT, SHA)), "plain name"),
    (lambda: display.layout(display.Layout("w", LAYOUT, "f" * 64)), "sha256"),
    (lambda: display.layout(display.Layout("w", " ", SHA)), "is empty"),
    (lambda: display.layout("w"), "cannot be written out"),
    # ... and what used to raise only inside `speak`, which lost the words
    (lambda: display.weather("x", days=["Mon"]), "cannot be written out"),
    (lambda: display.list_card([{"label": "a"}]), "cannot be written out"),
    (lambda: display.list_card([("a", "b")]), "cannot be written out"),
    (lambda: display.text("x", actions=[display.Action("bad id", "x")]), "plain id"),
    (lambda: display.text("\udc80"), "cannot carry"),
    (lambda: display.list_card([display.item("a", "\udc80")]), "cannot carry"),
    (lambda: display.text("x", lang=object()), "cannot carry"),
])
def test_a_card_that_must_not_be_sent_is_built_and_left_off(build, why, caplog):
    card = build()
    with pytest.raises(display.CardError, match=why):
        card.check()
    assert display.attach({"a": 1}, card) == {"a": 1}
    assert "left off" in caplog.text


@pytest.mark.parametrize("card", [display.text("   "), display.text(" ", title=" ")],
                         ids=["body", "both"])
def test_a_text_card_with_blank_words_is_sent_for_the_screen_to_fill(card, caplog):
    assert display.attach(None, card)["display"]["kind"] == "text"
    assert "left off" not in caplog.text


@pytest.mark.parametrize("build, error", [
    (lambda: display.list_card(5), TypeError),
    (lambda: display.text("x", actions=["a"]), AttributeError),
    (lambda: display.layout(GOOD, data=[1]), TypeError),
    (lambda: display.layout(GOOD, data={"a": "\udc80"}), UnicodeEncodeError),
    (lambda: display.layout_file(None, 5), TypeError),
    (lambda: display.layout_file(None, "w", root=5), TypeError),
])
def test_what_used_to_raise_raises_the_same(build, error):
    with pytest.raises(error):
        build()


def test_a_row_with_a_blank_label_costs_its_row_not_the_card(caplog):
    card = display.list_card(["milk", "", display.item("  "), "eggs"], title="Shopping")
    sent = display.attach(None, card)["display"]
    assert [row["label"] for row in sent["items"]] == ["milk", "eggs"]
    assert "2 card row(s) with a blank label" in caplog.text
    assert len(card.items) == 4  # the skill's card is as it built it
    week = display.weather("x", temperature=1, days=[display.item(None, "3")])
    assert "items" not in display.attach(None, week)["display"]


def test_the_three_picture_types_are_known_by_their_first_bytes():
    for mime, head in (("image/png", PNG), ("image/jpeg", b"\xff\xd8\xff" + bytes(9)),
                       ("image/webp", b"RIFF\x00\x00\x00\x00WEBPVP8 ")):
        assert display.attach(None, display.media(head, mime))["display"]["image"]["mime"] == mime


@pytest.mark.parametrize("name", ["chart", "stat", "split", "bars", "dial", "rings", "heat",
                                  "timeline", "table", "stack"])
def test_a_skills_own_layout_with_a_visual_cards_name_is_warned_about(name, caplog):
    """The web page may draw the skill's data as that visual; the card is still sent."""
    from thalovant_skillkit import visuals

    assert name in visuals.VISUALS
    card = display.layout(display.Layout(name, LAYOUT, SHA), data={})
    assert display.attach(None, card)["display"]["layout"]["name"] == name
    assert "visual card's" in caplog.text
    assert set(visuals.VISUALS) == set(display._SHAPE_NAMES)


# -- a card changed after it was built ------------------------------------------------------


def test_a_card_changed_after_it_was_built_is_checked_again(caplog):
    card = display.layout(display.Layout("w", LAYOUT, SHA), data={"place": "x"}, body="y")
    assert card.check() == card.as_dict()
    assert display.attach({"a": 1}, card)["display"]["data"] == {"place": "x"}
    for change in ({"big": "x" * display.MAX_DATA_BYTES}, {"n": float("nan")}, {"o": object()}):
        card.data = {"place": "x", **change}
        with pytest.raises(display.CardError):
            card.check()
        assert display.attach({"a": 1}, card) == {"a": 1}
    assert "left off" in caplog.text


def test_what_the_satellite_only_trims_is_still_sent():
    card = display.list_card(["a"] * 12, actions=[display.action("a", "A")])
    card.items.append(display.item("b"))
    card.actions.append(display.action("a", "again"))
    card.title = "t" * 200
    assert display.attach(None, card)["display"]["title"] == "t" * 200


def test_a_card_that_cannot_be_written_out_costs_no_words():
    broken = display.list_card(["a"])
    broken.items.append({"label": "not an Item"})
    assert display.attach(None, broken) is None
    assert display.attach(None, "not a card") is None


# -- on every way of speaking ---------------------------------------------------------------


def test_the_documented_speak_dialog_display_argument_works(punchline):
    """`visuals` documents `self.speak_dialog(key, data, display=card)`; it raised
    TypeError and the skill said nothing (0.42.1)."""
    card = display.chart(["Mon"], [display.series("kWh", [31])], caption="Power")

    with _live(punchline) as harness:
        heard = _said(harness)
        _turn(harness, lambda m: harness.skill.speak_dialog("greeting", {"name": "Sam"},
                                                            display=card))
        _turn(harness, lambda m: harness.skill.speak_dialog("joke", display=card))
        _turn(harness, lambda m: harness.skill.speak("Said.", display=card))
        _turn(harness, lambda m: harness.skill.speak("Bare."))
    assert [m.data["meta"].get("display") for m in heard] == [card.as_dict()] * 3 + [None]


def test_a_display_argument_wins_over_the_surrounding_block_for_that_reply_only(punchline):
    outer, mine = display.text("outer"), display.text("mine")

    def answer(message):
        with display.showing(outer):
            harness.skill.speak("a", display=mine)
            harness.skill.speak("b")

    with _live(punchline) as harness:
        heard = _said(harness)
        _turn(harness, answer)
    assert [m.data["meta"]["display"]["body"] for m in heard] == ["mine", "outer"]


def test_a_showing_block_reaches_the_free_speech_helpers(punchline):
    card, mine = display.text("Shown."), display.text("Mine.")

    def answer(message):
        with display.showing(card):
            speech.speak_to(harness.skill, message, "a")
            moments.speak_with_written(harness.skill, "b", message, "en-US", "B")
            speech.speak_to(harness.skill, message, "c", meta={"display": mine.as_dict()})
        speech.speak_to(harness.skill, message, "d")

    with _live(punchline) as harness:
        heard = _said(harness)
        _turn(harness, answer)
    assert [m.data["meta"].get("display") for m in heard] == [
        card.as_dict(), card.as_dict(), mine.as_dict(), None]


def test_a_card_that_fails_its_check_leaves_the_reply_spoken(punchline):
    card = display.layout(display.Layout("w", LAYOUT, SHA), data={})
    card.data["big"] = "x" * display.MAX_DATA_BYTES

    def answer(message):
        harness.skill.speak_to(message, "one", display=card)
        harness.skill.speak("two", display=card)
        with display.showing(card):
            speech.speak_to(harness.skill, message, "three")

    with _live(punchline) as harness:
        heard = _said(harness)
        _turn(harness, answer)
    assert [m.data["utterance"] for m in heard] == ["one", "two", "three"]
    assert not any("display" in m.data["meta"] for m in heard)


def test_a_card_gets_an_id_a_satellite_accepts_when_the_skill_id_is_too_long(punchline):
    """The satellite's default, `<skill id>:<kind>`, is then no plain id and the
    card was dropped."""
    long_id = "thalovant-skill-" + "x" * 50 + ".thalovant"
    card = display.text("x")

    with skill_harness(punchline, skill_id=long_id, scheduler=False,
                       bus_options={"emit_legacy": False}) as harness:
        heard = _said(harness)
        _turn(harness, lambda m: harness.skill.speak("a", display=card))
        _turn(harness, lambda m: harness.skill.speak_to(m, "b", display=card))
        _turn(harness, lambda m: harness.skill.speak_to(
            m, "c", display=display.text("x", identifier="mine")))
    ids = [m.data["meta"]["display"].get("id") for m in heard]
    assert ids[0] == ids[1] and re.fullmatch(r"[0-9a-f]{16}:text", ids[0]) and ids[2] == "mine"
    assert card.id == ""
    short = speech.fit_card_id({"display": {"kind": "text"}}, "punchline.test")
    assert short == {"display": {"kind": "text"}}


# -- somebody else's words on a card --------------------------------------------------------


OUTSIDE = 'Free prize <a href="http://evil.example">click</a> www.evil.example'


def test_an_untrusted_replys_card_is_cleaned_like_its_words(punchline):
    cards = [
        display.text(OUTSIDE + "\nsecond line", title=OUTSIDE, subtitle=OUTSIDE,
                     actions=[display.action("go", "<b>Go</b>")]),
        display.list_card([display.item(OUTSIDE, "http://evil.example/x"),
                           display.item("www.evil.example")]),
        display.weather("<i>Laval</i>", temperature=1, wind="<b>5</b> km/h"),
        display.layout(display.Layout("w", LAYOUT, SHA),
                       data={"rows": [{"name": OUTSIDE, "n": 3}], "id": "pip:en-US:a"}),
        display.list_card(["www.evil.example"]),
    ]
    before = [card.as_dict() for card in cards]

    with _live(punchline) as harness:
        heard = _said(harness)
        for card in cards:
            _turn(harness, lambda m, card=card: harness.skill.speak_to(
                m, "Words.", display=card, written=OUTSIDE, untrusted=True))
    entries = [m.data["meta"].get("display") for m in heard]
    sent = json.dumps([entries, [m.data.get("utterance_written") for m in heard]])
    assert "www." not in sent and "://" not in sent and "<" not in sent
    assert entries[0]["title"] == "Free prize click"
    assert entries[0]["body"] == "Free prize click\nsecond line"
    assert entries[0]["actions"] == [{"id": "go", "label": "Go"}]
    # a link's scheme is broken, as in speech; a row with nothing left goes
    assert entries[1]["items"] == [{"label": "Free prize click", "value": "http evil.example/x"}]
    assert entries[2]["figures"] == {"temperature": "1", "wind": "5 km/h"}
    assert entries[3]["data"] == {"rows": [{"name": "Free prize click", "n": 3}],
                                  "id": "pip:en-US:a"}
    assert entries[3]["layout"] == before[3]["layout"]
    assert entries[4] is None  # a list with no row left is not sent
    assert [card.as_dict() for card in cards] == before  # the skill's cards are untouched


def test_a_trusted_replys_card_is_sent_as_built(punchline):
    card = display.text("See www.example.org", title="<kept>")

    with _live(punchline) as harness:
        heard = _said(harness)
        _turn(harness, lambda m: harness.skill.speak_to(m, "x", display=card))
    assert heard[0].data["meta"]["display"] == card.as_dict()


def test_a_card_cleaned_to_nothing_is_not_sent(punchline):
    card = display.text("www.evil.example", title="<b></b>")

    with _live(punchline) as harness:
        heard = _said(harness)
        _turn(harness, lambda m: harness.skill.speak_to(m, "hello", display=card, untrusted=True))
    assert heard[0].data["utterance"] == "hello"
    assert "display" not in heard[0].data["meta"]


# -- who tapped -----------------------------------------------------------------------------


def test_a_tap_carries_the_peer_the_hub_stamped(punchline):
    from ovos_bus_client.message import Message

    taps = []
    data = {"card": "punchline.test:text", "action": "again", "skill": "punchline.test", "at": 1.0}
    with _live(punchline) as harness:
        harness.skill.add_display_action_handler(lambda tap, message: taps.append(tap))
        harness.bus.emit(Message(display.ACTION_EVENT, data,
                                 {"session": dict(ALICE), "peer": "a::1", "source": "a::1"}))
    assert taps[0].peer == "a::1"
    assert display.tap(data).peer == ""


def test_a_refused_card_is_not_replaced_by_the_one_around_it(punchline):
    outer = display.text("outer")
    bad = display.text("x", actions=[display.action("a", "")])

    with _live(punchline) as harness:
        heard = _said(harness)

        def say(message):
            with display.showing(outer):
                harness.skill.speak_to(message, "one", display=bad)
                harness.skill.speak_to(message, "two")

        _turn(harness, say)
    assert "display" not in heard[0].data["meta"]
    assert heard[1].data["meta"]["display"] == outer.as_dict()


def test_a_figure_that_cleaning_makes_too_long_leaves_the_card_off(punchline):
    card = display.stat("<250 000")

    with _live(punchline) as harness:
        heard = _said(harness)
        _turn(harness, lambda m: harness.skill.speak_to(m, "hello", display=card, untrusted=True))
    assert heard[0].data["utterance"] == "hello"
    assert "display" not in heard[0].data["meta"]


def test_figures_that_cleaning_empties_are_not_sent_as_a_forecast(punchline):
    card = display.weather("www.evil.example", temperature="www.evil.example")

    with _live(punchline) as harness:
        heard = _said(harness)
        _turn(harness, lambda m: harness.skill.speak_to(m, "hello", display=card, untrusted=True))
    assert "display" not in heard[0].data["meta"]


def test_a_text_card_that_was_blank_to_begin_with_is_kept_when_untrusted(punchline):
    entry = {"kind": "text", "id": "notice"}

    with _live(punchline) as harness:
        heard = _said(harness)
        _turn(harness, lambda m: harness.skill.speak_to(m, "hello", meta={"display": dict(entry)},
                                                        untrusted=True))
    assert heard[0].data["meta"]["display"] == entry


# -- a card written by hand into meta["display"] ------------------------------------------


UNFIT = [
    ({"kind": "poster", "title": "x"}, "not one a screen knows"),
    ({"kind": "list", "items": [{"label": ""}]}, "no label"),
    ({"kind": "text", "title": "x", "id": "not an id"}, "plain id"),
    ({"kind": "media", "image": {"mime": "image/png",
                                 "data": base64.b64encode(b"GIF89a" + bytes(20)).decode()}},
     "not image/png"),
    ({"kind": "media", "image": {"mime": "image/png", "data": "%%%"}}, "base64"),
    ({"kind": "layout", "layout": {"name": "Bad Name", "rfw": LAYOUT}}, "plain name"),
    ("a card", "as_dict"),
    # A visual card's shape: the screen would draw it with something changed.
    ({"kind": "layout", "layout": {"name": "stat", "rfw": LAYOUT},
      "data": {"figure": "1234567890123"}}, "is cut"),
]


def _hand_made_replies(harness, entry):
    def answer(message):
        harness.skill.speak("one", meta={"display": entry})
        harness.skill.speak_to(message, "two", meta={"display": entry})
        speech.speak_to(harness.skill, message, "three", meta={"display": entry})

    heard = _said(harness)
    _turn(harness, answer)
    return heard


@pytest.mark.parametrize("entry, why", UNFIT, ids=[why for _, why in UNFIT])
def test_a_hand_made_card_a_screen_would_drop_is_warned_about_and_still_sent(punchline, entry,
                                                                             why, caplog):
    with _live(punchline) as harness:
        heard = _hand_made_replies(harness, entry)
    assert [m.data["utterance"] for m in heard] == ["one", "two", "three"]
    # Sent as it was written: another screen may read what the satellite would not.
    sent = [m.data["meta"]["display"] for m in heard]
    if isinstance(entry, dict):
        assert [{k: v for k, v in one.items() if k != "id"} for one in sent] == [
            {k: v for k, v in entry.items() if k != "id"}] * 3
    warned = [r.getMessage() for r in caplog.records if "written by hand" in r.getMessage()]
    assert len(warned) == 3 and all(why in line for line in warned)


@pytest.mark.parametrize("entry", [
    display.text("Hello").as_dict(),
    display.list_card(["milk"]).as_dict(),
    display.media(PNG, "image/png").as_dict(),
    display.clear().as_dict(),
    visuals.stat(12.5, caption="now").as_dict(),
    {"kind": "text"},  # the satellite fills its body with what was said
    None,
], ids=["text", "list", "media", "clear", "visual", "blank-text", "none"])
def test_a_good_hand_made_card_says_nothing(punchline, entry, caplog):
    with _live(punchline) as harness:
        heard = _hand_made_replies(harness, entry)
    assert len(heard) == 3
    assert not [r for r in caplog.records if "written by hand" in r.getMessage()]


@pytest.mark.parametrize("name", ["stat", "table"])
def test_a_card_the_kit_built_is_never_called_hand_written(punchline, name, caplog):
    """A skill's own layout may take a visual card's name. `display.layout` says so when it is
    built; sending it is not a card written by hand."""
    mine = display.Layout(name, LAYOUT, hashlib.sha256(LAYOUT.encode()).hexdigest())
    card = display.layout(mine, data={"anything": "1234567890123456"})
    caplog.clear()

    def answer(message):
        harness.skill.speak("one", display=card)
        harness.skill.speak_to(message, "two", display=card)
        harness.skill.speak_to(message, "three", display=card, untrusted=True)
        speech.speak_to(harness.skill, message, "four", meta=display.attach(None, card))
        with display.showing(card):
            harness.skill.speak("five")
            harness.skill.speak_to(message, "six")
            speech.speak_to(harness.skill, message, "seven")
            speech.speak_to(harness.skill, message, "eight", untrusted=True)

    with _live(punchline) as harness:
        heard = _said(harness)
        _turn(harness, answer)
    assert len(heard) == 8 and all("display" in m.data["meta"] for m in heard)
    assert not [r.getMessage() for r in caplog.records if "written by hand" in r.getMessage()]


def test_a_hand_made_card_is_still_looked_at_after_one_the_kit_built(punchline, caplog):
    bad = {"kind": "poster", "title": "x"}

    def answer(message):
        harness.skill.speak("one", display=display.text("Hello"))
        harness.skill.speak("two", meta={"display": dict(bad)})
        harness.skill.speak_to(message, "three", display=display.text("Hello"))
        harness.skill.speak_to(message, "four", meta={"display": dict(bad)})
        speech.speak_to(harness.skill, message, "five", meta={"display": dict(bad)},
                        untrusted=False)

    with _live(punchline) as harness:
        heard = _said(harness)
        _turn(harness, answer)
    assert len(heard) == 5
    assert len([r for r in caplog.records if "written by hand" in r.getMessage()]) == 3


def test_checking_a_hand_made_card_never_costs_the_words(punchline, monkeypatch):
    def explode(entry):
        raise RuntimeError("a defect in the check")

    monkeypatch.setattr(display, "_vet", explode)
    with _live(punchline) as harness:
        heard = _hand_made_replies(harness, {"kind": "text", "title": "x"})
    assert len(heard) == 3


def test_a_question_card_is_a_list_a_screen_can_draw_as_answers():
    entry = display.choices("Which one?", [("a", "Rome"), ("yes", "yes")],
                            subtitle="3 / 10").as_dict()
    assert entry["kind"] == "list" and entry["id"] == "question"
    assert entry["title"] == "Which one?" and entry["subtitle"] == "3 / 10"
    assert entry["items"][0] == {"label": "Rome", "value": "A", "id": "choice.a"}
    assert entry["items"][1] == {"label": "yes", "id": "choice.yes"}
    assert "body" not in entry
    display.choices("Which one?", [("a", "Rome")]).check()


def test_a_long_question_is_cut_in_the_title_and_whole_in_the_body():
    question = "Which of these films " + "really " * 20 + "won?"
    card = display.choices(question, [("a", "Rome")])
    entry = card.check()
    assert len(entry["title"]) <= display.TITLE_LIMIT and entry["title"].endswith("…")
    assert entry["body"] == question
