"""The cards that draw charts: what they carry, and the sizes they refuse."""

from __future__ import annotations

import hashlib
import json

import pytest

from thalovant_skillkit import display
from thalovant_skillkit.display import CardError


def test_a_chart_is_a_layout_named_for_its_shape_with_its_words_as_the_body():
    card = display.chart(
        ["Mon", "Tue"],
        [display.series("kWh", [3, None])],
        style="bars",
        unit="kWh",
        caption="Power",
    )
    entry = card.as_dict()
    assert entry["kind"] == "layout" and entry["layout"]["name"] == "chart"
    assert entry["body"] == "Power"
    assert entry["data"] == {
        "style": "bars",
        "labels": ["Mon", "Tue"],
        "series": [{"name": "kWh", "values": [3, None]}],
        "unit": "kWh",
        "caption": "Power",
        "lines": ["Power", "Mon: 3 kWh", "Tue: \u2013"],
    }
    assert "data.lines" in entry["layout"]["rfw"], "the fallback layout prints the figures"


def test_a_skills_own_layout_replaces_the_fallback(tmp_path):
    folder = tmp_path / "gui" / "thalovant"
    folder.mkdir(parents=True)
    (folder / "chart.rfwtxt").write_text(
        "import thalovant.widgets;\nwidget root = Title(text: data.caption);\n// own\n"
    )
    own = display.layout_file(object(), "chart", root=tmp_path)
    assert (
        "// own"
        in display.chart(["a"], [display.series("x", [1])], layout=own).as_dict()["layout"]["rfw"]
    )


def test_a_chart_has_one_value_for_each_label_and_no_more_than_the_page_draws():
    with pytest.raises(CardError, match="one value for each label"):
        display.chart(["a", "b"], [display.series("x", [1])])
    with pytest.raises(CardError, match="at most 24"):
        display.series("x", range(25))
    with pytest.raises(CardError, match="at most 3"):
        display.chart(["a"], [display.series(str(i), [1]) for i in range(4)])
    with pytest.raises(CardError, match="finite"):
        display.series("x", [1, float("nan")])
    with pytest.raises(CardError, match="finite"):
        display.series("x", [True])
    with pytest.raises(CardError, match="style"):
        display.chart(["a"], [display.series("x", [1])], style="pie")
    with pytest.raises(CardError, match="longer than 10"):
        display.chart(["a very long label"], [display.series("x", [1])])


def test_a_zero_is_a_value_not_an_absence():
    entry = display.dial(0, 0, caption="empty").as_dict()["data"]
    assert entry["share"] == 0 and entry["figure"] == "0"
    entry = display.heat([0, 1], start=0).as_dict()["data"]
    assert entry["start"] == 0 and entry["values"] == [0, 1]


def test_a_stat_says_which_way_is_good_news():
    data = display.stat(
        34, unit="kWh", delta="-8 %", direction="down", good="down", trend=[3, 2, 1]
    ).as_dict()["data"]
    assert data["figure"] == "34" and data["good"] == "down" and data["trend"] == [3, 2, 1]
    with pytest.raises(CardError):
        display.stat(1, direction="sideways")


def test_split_and_bars_take_a_dict_or_pairs():
    assert display.split({"Food": 188, "Home": 104}).as_dict()["data"]["parts"][1] == {
        "label": "Home",
        "value": 104,
    }
    rows = display.bars([("Kitchen", 9.8), ("Office", 3.4)], unit="kWh", maximum=20).as_dict()[
        "data"
    ]["rows"]
    assert rows[0] == {"label": "Kitchen", "value": 9.8, "max": 20}
    with pytest.raises(CardError, match="above zero"):
        display.split({"a": 0})
    with pytest.raises(CardError, match="at most 6"):
        display.bars({str(i): i for i in range(7)})


def test_a_dial_and_rings_keep_their_bounds():
    with pytest.raises(CardError, match="between 0 and 1"):
        display.dial(5, 1.5)
    with pytest.raises(CardError, match="good or warn"):
        display.dial(5, 0.5, level="bad")
    goals = display.rings(
        [display.ring("Move", 420, 600, "kcal"), display.ring("Walk", 8420, 10000, "steps")]
    )
    assert goals.as_dict()["data"]["rings"][0]["goal"] == 600
    with pytest.raises(CardError, match="goal"):
        display.ring("Stand", 1, 0)
    with pytest.raises(CardError, match="at most 3"):
        display.rings([display.ring(str(i), 1, 2) for i in range(4)])


def test_a_heat_calendar_starts_on_a_weekday():
    with pytest.raises(CardError, match="weekday"):
        display.heat([1, 2], start=7)
    with pytest.raises(CardError, match="two days"):
        display.heat([1])
    with pytest.raises(CardError, match="at most 62"):
        display.heat([0] * 63)


def test_a_timeline_marks_the_current_row():
    rows = display.timeline([("2:30", "Walk", "the dog"), ("4:00", "Pick up")], now=0).as_dict()[
        "data"
    ]["rows"]
    assert rows[0] == {"time": "2:30", "label": "Walk", "detail": "the dog", "now": True}
    assert rows[1]["now"] is False


def test_a_table_is_rows_of_cells():
    data = display.table(["Team", "W"], [["Lynx", 9], ["Otters", 8]]).as_dict()["data"]
    assert data["rows"] == [["Lynx", "9"], ["Otters", "8"]]
    with pytest.raises(CardError, match="at most 4"):
        display.table(list("abcde"), [])


def test_a_stack_carries_other_cards_as_parts_and_never_a_stack():
    one = display.stat(34, unit="kWh")
    two = display.bars({"a": 1})
    entry = display.stack(one, two, caption="Power").as_dict()
    assert [part["kind"] for part in entry["data"]["parts"]] == ["stat", "bars"]
    assert "caption" not in entry["data"]["parts"][0]
    with pytest.raises(CardError, match="holds"):
        display.stack(display.stack(one))
    with pytest.raises(CardError, match="holds"):
        display.stack(display.text("hello"))
    with pytest.raises(CardError, match="at most 3"):
        display.stack(one, one, one, one)


def test_the_data_stays_under_the_limit_and_is_plain_json():
    entry = display.chart(
        ["a"] * 24, [display.series(str(i), [1.5] * 24) for i in range(3)]
    ).as_dict()
    assert len(json.dumps(entry["data"])) < display.MAX_DATA_BYTES
    json.loads(json.dumps(entry, allow_nan=False))


def test_an_unknown_name_is_an_error_not_a_card():
    with pytest.raises(AttributeError):
        _ = display.sparkle


def test_a_chart_series_written_by_hand_is_checked_like_one_made_by_series():
    with pytest.raises(CardError, match="finite number"):
        display.chart(["a"], [{"name": "x", "values": ["abc"]}])
    with pytest.raises(CardError, match="at most 24 characters|longer than 24"):
        display.chart(["a"], [{"name": "n" * 25, "values": [1]}])
    with pytest.raises(CardError, match="dict with"):
        display.chart(["a"], [{"values": [1]}])
    with pytest.raises(CardError, match="dict with"):
        display.chart(["a"], ["not a series"])
    with pytest.raises(CardError, match="list of values"):
        display.chart(["a"], [{"name": "x", "values": "123"}])
    with pytest.raises(CardError, match="at least one value"):
        display.chart(["a"], [{"name": "x", "values": [None]}])
    # Zeros and gaps stay what they are.
    card = display.chart(["a", "b"], [{"name": "x", "values": [0, None]}])
    assert card.as_dict()["data"]["series"] == [{"name": "x", "values": [0, None]}]


def test_rings_written_by_hand_are_checked_like_ones_made_by_ring():
    with pytest.raises(CardError, match="goal"):
        display.rings([{"label": "Move", "value": 1, "goal": 0}])
    with pytest.raises(CardError, match="goal"):
        display.rings([{"label": "Move", "value": -1, "goal": 5}])
    with pytest.raises(CardError, match="dict with"):
        display.rings([{"label": "Move", "value": 1}])
    with pytest.raises(CardError, match="finite number"):
        display.rings([{"label": "Move", "value": "1", "goal": 5}])
    card = display.rings([{"label": "Move", "value": 0, "goal": 5}])
    assert card.as_dict()["data"]["rings"] == [{"label": "Move", "value": 0, "goal": 5, "unit": ""}]


def test_a_skills_own_layout_keeps_the_shape_name_so_a_stack_still_takes_it(tmp_path):
    folder = tmp_path / "gui" / "thalovant"
    folder.mkdir(parents=True)
    (folder / "my-stat.rfwtxt").write_text(
        "import thalovant.widgets;\nwidget root = Title(text: data.caption);\n// mine\n"
    )
    own = display.layout_file(object(), "my-stat", root=tmp_path)
    card = display.stat(1, layout=own)
    entry = card.as_dict()
    assert entry["layout"]["name"] == "stat"
    assert "// mine" in entry["layout"]["rfw"]
    assert card.layout.sha256 == own.sha256
    parts = display.stack(card, display.bars({"a": 1})).as_dict()["data"]["parts"]
    assert [part["kind"] for part in parts] == ["stat", "bars"]


# -- what a screen without the shape prints ------------------------------------------


@pytest.mark.parametrize("card, expected", [
    (lambda: display.chart(["Mon", "Tue"], [display.series("kWh", [31, 28])]),
     ["Mon: 31", "Tue: 28"]),
    (lambda: display.chart(["Mon"], [display.series("high", [12]), display.series("low", [3])],
                           unit="°C", figure="12 °C"),
     ["12 °C", "Mon: high 12 °C · low 3 °C"]),
    (lambda: display.stat(8420, unit="steps", delta="+12 %", vs="last week", caption="Steps"),
     ["Steps", "+12 % last week"]),
    (lambda: display.split({"Food": 188, "Home": 104}, unit="$"),
     ["Food: 188 $", "Home: 104 $"]),
    (lambda: display.bars({"Kitchen": 9.8}, maximum=20, unit="kWh"), ["Kitchen: 9.8 / 20 kWh"]),
    (lambda: display.dial(640, 0.28, unit="ppm", low="400", high="2000"), ["28%", "400 – 2000"]),
    (lambda: display.rings([display.ring("Move", 420, 600, "kcal")]), ["Move: 420 / 600 kcal"]),
    (lambda: display.heat([0, 3, 5, 1, 0, 2, 4, 7]), ["1–7: 0 · 3 · 5 · 1 · 0 · 2 · 4", "8–8: 7"]),
    (lambda: display.heat([2, 3], labels=["Dec 1", "Dec 2"]), ["Dec 1: 2", "Dec 2: 3"]),
    (lambda: display.timeline([("2:30", "Walk", "the dog"), ("4:00", "Pick up")], now=0),
     ["• 2:30  Walk — the dog", "4:00  Pick up"]),
    (lambda: display.table(["Team", "W"], [["Lynx", 9]]), ["Team · W", "Lynx · 9"]),
    (lambda: display.stack(display.stat(34, unit="kWh"), display.bars({"a": 1})),
     ["34 kWh", "a: 1"]),
])
def test_every_visual_writes_its_figures_for_a_screen_that_cannot_draw_it(card, expected):
    entry = card().as_dict()
    assert entry["data"]["lines"] == expected
    assert "...for line in data.lines" in entry["layout"]["rfw"]
    assert entry["layout"]["sha256"] == hashlib.sha256(
        entry["layout"]["rfw"].encode("utf-8")).hexdigest()


def test_a_stat_and_a_dial_print_their_figure_large():
    for card in (display.stat(8420, unit="steps"), display.dial(8420, 0.5, unit="steps")):
        entry = card.as_dict()
        assert entry["data"]["headline"] == "8420 steps"
        assert "data.headline" in entry["layout"]["rfw"]


def test_the_words_a_title_does_not_say_are_printed_once():
    entry = display.chart(["Mon"], [display.series("kWh", [1])], title="Power",
                          caption="Power", body="You used 1 kWh on Monday.").as_dict()
    assert entry["data"]["lines"] == ["You used 1 kWh on Monday.", "Mon: 1"]


def test_long_words_are_not_cut_into_a_caption():
    body = "word " * 40
    entry = display.stat(1, title="Power", body=body).as_dict()
    assert entry["data"]["caption"] == "Power" and entry["body"] == body


def test_a_stack_prints_lines_without_carrying_its_parts_lines():
    entry = display.stack(display.stat(34), display.bars({"a": 1})).as_dict()
    assert all("lines" not in part and "headline" not in part for part in entry["data"]["parts"])


def test_the_printed_lines_never_push_a_card_over_the_size_limit():
    """Four bytes a character, two calendars of 62 labelled days: the data alone
    fits, the data and every line would not."""
    wide = "\U0001f600" * 24
    one = display.heat([1] * 62, labels=[wide] * 62)
    entry = display.stack(one, one).as_dict()
    assert len(json.dumps(entry["data"], ensure_ascii=False).encode()) <= display.MAX_DATA_BYTES
    assert entry["data"]["lines"][-1] == "…"
    assert [len(part["values"]) for part in entry["data"]["parts"]] == [62, 62]


def test_a_gap_keeps_its_place_in_a_skills_own_layout(tmp_path):
    """The screen removes a null from a list, so Wednesday's value moved to Tuesday."""
    folder = tmp_path / "gui" / "thalovant"
    folder.mkdir(parents=True)
    (folder / "mine.rfwtxt").write_text(
        "import thalovant.widgets;\nwidget root = Title(text: data.caption);\n")
    own = display.layout_file(object(), "mine", root=tmp_path)
    values = [31, None, 34]
    card = display.chart(["Mon", "Tue", "Wed"], [display.series("kWh", values)], layout=own)
    assert card.data["series"][0]["values"] == [31, "", 34]
    assert "lines" not in card.data
    plain = display.chart(["Mon", "Tue", "Wed"], [display.series("kWh", values)])
    assert plain.data["series"][0]["values"] == [31, None, 34]


# -- numbers are what the skill sent --------------------------------------------------
#
# The builders take what 0.42.1 took: a card a screen would show changed is not sent.


@pytest.mark.parametrize("build, why", [
    (lambda: display.bars({"a": 2e9, "b": 4e9}), "over 1000000000"),
    (lambda: display.chart(["a"], [display.series("x", [2_000_000_000])]), "over 1000000000"),
    (lambda: display.split({"a": 1_000_000_001}), "over 1000000000"),
    (lambda: display.rings([display.ring("a", 1, 2e9)]), "over 1000000000"),
    (lambda: display.heat([1, 2e9]), "over 1000000000"),
    (lambda: display.stat(1, trend=[-2e9]), "over 1000000000"),
    (lambda: display.bars({"a": 1}, maximum=2e9), "over 1000000000"),
    (lambda: display.stat(1234567890123), "over 12 characters"),
    (lambda: display.stat("$1,234,567.89"), "over 12 characters"),
    (lambda: display.dial(1234567890123, 0.5), "over 12 characters"),
    (lambda: display.stat(""), "no figure"),
    (lambda: display.heat([-3, -1]), "below zero"),
    (lambda: display.split({"a": 5, "b": -1}), "below zero"),
    (lambda: display.split({"": 5}), "no label"),
    (lambda: display.bars({" ": 5}), "no label"),
    (lambda: display.bars({}), "need a row"),
    (lambda: display.bars({"a": 1}, maximum=0), "zero or less"),
    (lambda: display.rings([display.ring("", 1, 2)]), "no label"),
    (lambda: display.timeline([("2:30", "")]), "no label"),
    (lambda: display.table(["a"], [["x", "y"]]), "more cells"),
    (lambda: display.table(["a"], ["xy"]), "more cells"),
    (lambda: display.table(["a"], [[""]]), "no words"),
    (lambda: display.stack(display.stat(1), display.heat([-1, 2])), "below zero"),
])
def test_a_card_a_screen_would_show_changed_is_built_and_left_off(build, why, caplog):
    card = build()
    with pytest.raises(CardError, match=why):
        card.check()
    assert display.attach(None, card) is None
    assert "left off" in caplog.text


@pytest.mark.parametrize("build", [
    lambda: display.timeline(["ab"]),
    lambda: display.timeline([("1", "a", "b", "c")]),
    lambda: display.heat([1, 2], start=True),
    lambda: display.chart("ab", [display.series("x", [1, 2])]),
    lambda: display.bars([("a", 1)], maximum=None),
])
def test_odd_input_that_was_drawn_before_is_still_sent(build, caplog):
    assert display.attach(None, build())["display"]["kind"] == "layout"
    assert "left off" not in caplog.text and "visual card's" not in caplog.text


@pytest.mark.parametrize("build, error", [
    (lambda: display.timeline([("2:30",)]), ValueError),
    (lambda: display.heat([1, 2], start="1"), TypeError),
    (lambda: display.heat([1, 2], start=None), TypeError),
    (lambda: display.heat([1, 10 ** 400]), OverflowError),
    (lambda: display.series("x", [10 ** 400]), OverflowError),
    (lambda: display.stack("x"), AttributeError),
    (lambda: display.split([("a",)]), ValueError),
    (lambda: display.bars(5), TypeError),
    (lambda: display.chart(["a"], [display.series("x", [1])], layout="chart"), AttributeError),
    (lambda: display.chart(["\udc80"], [display.series("x", [1])]), UnicodeEncodeError),
])
def test_what_used_to_raise_raises_the_same(build, error):
    with pytest.raises(error):
        build()


def test_minus_zero_is_zero_and_numbers_in_a_table_are_printed_as_figures():
    entry = display.chart(["a"], [display.series("x", [-0.0])]).as_dict()["data"]
    assert json.dumps(entry["series"][0]["values"]) == "[0.0]"
    rows = display.table(["a", "b"], [["x", 11.333333333333334], ["y", 0.1 + 0.2]]).data["rows"]
    assert rows == [["x", "11.33"], ["y", "0.3"]]


def test_a_long_caption_does_not_cost_the_card(caplog):
    entry = display.attach(None, display.stat(1, caption="c" * 121))["display"]
    assert entry["data"]["caption"] == "c" * 121 and "left off" not in caplog.text


@pytest.mark.parametrize("share, said", [(0.28, "28%"), (0, "0%")])
def test_a_dials_share_is_written_out(share, said):
    assert said in display.dial(640, share, unit="ppm").data["lines"]


def test_a_layout_of_ones_own_keeps_the_caption_it_binds():
    own = display.Layout("x", "widget root = Title(text: data.caption);\n", "")
    card = display.chart(["a"], [display.series("k", [1])], title="Power", body="w" * 200,
                         layout=own)
    assert card.data["caption"] == "w" * 200


def test_a_shorter_caption_never_costs_the_card_its_size():
    # Data that fits with a 121 character body as its caption, but not with this title there.
    face = "\U0001f600"
    labels = [face * 19 if index < 9 else face * 20 for index in range(62)]
    heats = [display.heat([1] * 62, labels=labels) for _ in range(3)]
    card = display.stack(*heats, title=face * 120, body="w" * 121)
    swapped = json.dumps({**card.data, "caption": face * 120}, ensure_ascii=False)
    assert len(swapped.encode()) > display.MAX_DATA_BYTES, "the case no longer sits on the limit"
    assert card.data["caption"] == "w" * 121
    assert display.attach(None, card) is not None and "display" in display.attach(None, card)


@pytest.mark.parametrize("value", [1e-10, -1e-10])
def test_a_small_number_in_a_table_is_not_printed_as_zero(value):
    assert display.table(["a", "b"], [["x", value]]).data["rows"] == [["x", str(value)]]
    assert display.table(["a"], [[0.0]]).data["rows"] == [["0"]]
