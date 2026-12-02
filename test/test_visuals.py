"""The cards that draw charts: what they carry, and the sizes they refuse."""

from __future__ import annotations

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
    }
    assert "data.caption" in entry["layout"]["rfw"], "the fallback layout prints the caption"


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
