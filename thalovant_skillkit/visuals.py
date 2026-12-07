"""Cards that draw charts and other visuals, for a screen that draws them itself.

A skill that has numbers to show (a week of power use, steps against a goal, a
month of busy days) builds a card with one of these and speaks as usual:

    from thalovant_skillkit import display

    card = display.chart(["Mon", "Tue", "Wed"], [display.series("kWh", [31, 28, 34])],
                         style="bars", unit="kWh", caption="Power this week")
    self.speak_dialog("power.answer", {"total": 93}, display=card)

Each is a `layout` card (`display.layout`) named for the shape: `chart`, `stat`,
`split`, `bars`, `dial`, `rings`, `heat`, `timeline`, `table` or `stack`. The
Thalovant web page draws those names itself from `data`, reading the data again
and bounding it. A satellite's screen draws the layout that rides along, which
writes the same figures out as lines of text (`data["lines"]`, with a stat's or
a dial's figure large above them): the caption, the words and every value. A
skill that wants its own drawing there passes
`layout=display.layout_file(self, "chart")`; in the data that layout reads, a
gap in a series is "" rather than null, which the screen would remove,
moving the later values one place.

The sizes are the web page's own, enforced here first so the author sees the
error rather than a chart with points missing or numbers changed: a value is at
most a billion either way, and a stat or dial figure at most 12 characters.
"""

from __future__ import annotations

import hashlib
import json
import math
from collections.abc import Iterable, Sequence
from typing import Any

from thalovant_skillkit import display
from thalovant_skillkit.display import Card, CardError, Layout

VISUALS = ("chart", "stat", "split", "bars", "dial", "rings", "heat", "timeline", "table", "stack")

MAX_POINTS = 24
MAX_SERIES = 3
MAX_PARTS = 6
MAX_ROWS = 6
MAX_COLUMNS = 4
MAX_RINGS = 3
MAX_DAYS = 62
MAX_STACK = 3
STYLES = ("line", "area", "bars")
LEVELS = ("good", "warn")
DIRECTIONS = ("up", "down", "flat")

#: The web page draws a larger value as this one.
MAX_VALUE = 1_000_000_000
#: The web page cuts a stat or a dial figure after this many characters.
MAX_HEADLINE = 12
MAX_CAPTION = 120

#: What a screen draws when the skill ships no layout of its own: the figures as lines.
#: Only widgets every screen has had since its first release.
_LINES = """import core.widgets;
import thalovant.widgets;
widget root = ListView(children: [
  ...for line in data.lines: Txt(text: line, size: 18.0, maxLines: 3),
]);
"""
_HEADLINE = """import core.widgets;
import thalovant.widgets;
widget root = ListView(children: [
  Txt(text: data.headline, size: 48.0, weight: 600, maxLines: 1),
  ...for line in data.lines: Txt(text: line, size: 18.0, maxLines: 3),
]);
"""
_HEADLINED = ("stat", "dial")


def _fallback(name: str) -> Layout:
    text = _HEADLINE if name in _HEADLINED else _LINES
    return Layout(name, text, hashlib.sha256(text.encode("utf-8")).hexdigest())


def _words(value: Any, limit: int, what: str) -> str:
    if isinstance(value, int | float) and not isinstance(value, bool):
        value = display._figure(value)
    return display._text(value, limit, what)


def _named(value: Any, limit: int, what: str) -> str:
    """A row's name: the web page drops a row that has none."""
    value = _words(value, limit, what)
    if not value.strip():
        raise CardError(f"{what} is empty")
    return value


def _number(value: Any, what: str) -> float | int:
    if (isinstance(value, bool) or not isinstance(value, int | float)
            or value != value or value in (math.inf, -math.inf)):
        raise CardError(f"{what} must be a finite number")
    if abs(value) > MAX_VALUE:
        raise CardError(f"{what} is over {MAX_VALUE}, which a screen draws as {MAX_VALUE}; "
                        "scale it (gigabytes rather than bytes) and say so in the unit")
    # -0.0 is printed "-0.0": it is 0.0.
    return value + 0.0 if isinstance(value, float) else value


def _count(items: Any, most: int, what: str) -> list[Any]:
    if isinstance(items, str | bytes) or not isinstance(items, Iterable):
        raise CardError(f"{what} is a list")
    items = list(items)
    if len(items) > most:
        raise CardError(f"{what} holds at most {most}, not {len(items)}")
    return items


def _pairs(values: Any, most: int, what: str) -> list[tuple[Any, Any]]:
    """The (label, value) pairs of a dict, or of a list of pairs."""
    found = []
    for one in _count(list(values.items()) if isinstance(values, dict) else values, most, what):
        try:
            label, value = one
        except (TypeError, ValueError) as error:
            raise CardError(f"{what} are (label, value) pairs") from error
        found.append((label, value))
    return found


def _headline(figure: Any) -> str:
    shown = display._figure(figure)
    if not shown.strip():
        raise CardError("a figure is empty")
    if len(shown) > MAX_HEADLINE:
        raise CardError(f"a stat or dial figure is longer than {MAX_HEADLINE} characters; "
                        "round or scale it and say so in the unit")
    return shown


# -- the same figures as lines of text ------------------------------------------------


def _shown(value: Any) -> str:
    return "\u2013" if value is None or value == "" else display._figure(value)


def _with(unit: str, text: str) -> str:
    return f"{text} {unit}" if unit else text


def _named_line(label: str, text: str) -> str:
    return f"{label}: {text}" if label else text


def _top(data: dict[str, Any]) -> str:
    """A stat's or a dial's figure with its unit."""
    return _with(data.get("unit", ""), data.get("figure", ""))


def _rows_of(shape: str, data: dict[str, Any]) -> list[str]:
    """One shape's figures, a line each, in the order the card was given."""
    unit = data.get("unit", "")
    lines: list[str] = []
    if shape in ("chart", "split", "rings") and data.get("figure"):
        lines.append(data["figure"])
    if shape == "chart":
        series_list = data.get("series", [])
        for index, label in enumerate(data.get("labels", [])):
            values = [
                (f"{one['name']} " if len(series_list) > 1 and one["name"] else "")
                + _with("" if one["values"][index] in (None, "") else unit,
                        _shown(one["values"][index]))
                for one in series_list
            ]
            lines.append(_named_line(label, " \u00b7 ".join(values)))
    elif shape == "stat":
        change = " ".join(part for part in (data.get("delta"), data.get("vs")) if part)
        if change:
            lines.append(change)
        if data.get("trend"):
            lines.append(" \u00b7 ".join(_shown(v) for v in data["trend"]))
    elif shape == "split":
        lines += [_named_line(p["label"], _with(unit, _shown(p["value"])))
                  for p in data.get("parts", [])]
    elif shape == "bars":
        for row in data.get("rows", []):
            text = _shown(row["value"])
            if "max" in row:
                text += f" / {_shown(row['max'])}"
            lines.append(_named_line(row["label"], _with(unit, text)))
    elif shape == "dial":
        ends = [end for end in (data.get("low"), data.get("high")) if end]
        if ends:
            lines.append(" \u2013 ".join(ends))
    elif shape == "rings":
        lines += [_named_line(r["label"], _with(r["unit"], f"{_shown(r['value'])} / "
                                                           f"{_shown(r['goal'])}"))
                  for r in data.get("rings", [])]
    elif shape == "heat":
        values, labels = data.get("values", []), data.get("labels", [])
        if any(labels):
            lines += [_named_line(labels[i] if i < len(labels) else "", _with(unit, _shown(v)))
                      for i, v in enumerate(values)]
        else:  # unnamed days, a week to a line
            for first in range(0, len(values), 7):
                week = values[first:first + 7]
                lines.append(_named_line(f"{first + 1}\u2013{first + len(week)}",
                                         _with(unit, " \u00b7 ".join(_shown(v) for v in week))))
    elif shape == "timeline":
        for row in data.get("rows", []):
            text = "  ".join(part for part in (row["time"], row["label"]) if part)
            if row["detail"]:
                text += f" \u2014 {row['detail']}"
            lines.append(f"\u2022 {text}" if row["now"] else text)
    elif shape == "table":
        for row in [data.get("columns", []), *data.get("rows", [])]:
            if any(row):
                lines.append(" \u00b7 ".join(cell or "\u2013" for cell in row))
    elif shape == "stack":
        for part in data.get("parts", []):
            if part["kind"] in _HEADLINED:
                lines.append(_top(part))
            lines += _rows_of(part["kind"], part)
    return lines


def _readable(shape: str, data: dict[str, Any], title: str, body: str) -> dict[str, Any]:
    """What the fallback layout prints: the words not already in the title, then the figures.
    Shortened, from the end, only when the data would pass the satellite's size."""
    words: list[str] = []
    for text in (data.get("caption"), body):
        if text and text != title and text not in words:
            words.append(str(text))
    every = words + _rows_of(shape, data)
    extra: dict[str, Any] = {"headline": _top(data)} if shape in _HEADLINED else {}
    keep = len(every)
    while True:
        extra["lines"] = every if keep == len(every) else [*every[:keep], "\u2026"]
        size = len(json.dumps({**data, **extra}, ensure_ascii=False).encode("utf-8", "replace"))
        if size <= display.MAX_DATA_BYTES or not keep:
            return extra
        keep = keep * 3 // 4


def _make(
    name: str,
    data: dict[str, Any],
    *,
    caption: str,
    title: str,
    body: str,
    layout: Layout | None,
    **common: Any,
) -> Card:
    # Nothing is sent for what was left out; a zero or a False is a value.
    data = {
        k: v for k, v in data.items() if v is not None and not (isinstance(v, str | list) and not v)
    }
    caption = _words(caption, MAX_CAPTION, "a caption")
    said = display._text(body, display.TEXT_LIMIT, "a body")
    # Words too long to be a caption stay the body's: the page would cut them and show both.
    data["caption"] = caption or (said if len(said) <= MAX_CAPTION else "") or title
    if layout is None:
        data.update(_readable(name, data, title, said))
        chosen = _fallback(name)
    elif isinstance(layout, Layout):
        # A skill's own layout keeps its text and hash but carries the shape's name: the name
        # is how the Board and `stack` know which shape the data is.
        chosen = Layout(name, layout.text, layout.sha256)
    else:
        raise CardError("a layout card takes a Layout, from layout_file")
    # `display.layout` keeps the shape names for these builders, so the card is made under
    # another name and takes its own afterwards (which an older `display`, still loaded on a
    # hub that upgraded in place, accepts as well).
    card = display.layout(Layout("visual", chosen.text, chosen.sha256), data=data, title=title,
                          body=said or caption or title, **common)
    card.layout = chosen
    return card


def series(name: str, values: Iterable[float | None]) -> dict[str, Any]:
    """One line or one set of columns: a name and its values (`None` leaves a gap)."""
    found = [
        None if v is None else _number(v, "a chart value")
        for v in _count(values, MAX_POINTS, "a series")
    ]
    if not any(v is not None for v in found):
        raise CardError("a series needs at least one value")
    return {"name": _words(name, 24, "a series name"), "values": found}


def _entry(one: Any, keys: tuple[str, ...], what: str) -> Any:
    """The fields of a dict given for `what`, or `CardError` for anything else."""
    if not isinstance(one, dict) or not all(key in one for key in keys):
        raise CardError(f"{what} is a dict with {', '.join(keys)}")
    return [one[key] for key in keys]


def _series_of(one: Any) -> dict[str, Any]:
    """A series as `series()` makes it, whether it was made by it or written out by hand."""
    name, values = _entry(one, ("name", "values"), "a chart series")
    if isinstance(values, str | bytes) or not isinstance(values, Iterable):
        raise CardError("a series holds a list of values")
    return series(name, values)


def chart(
    labels: Sequence[str],
    lines: Sequence[dict[str, Any]],
    *,
    style: str = "line",
    unit: str = "",
    figure: str = "",
    caption: str = "",
    wide: bool | None = None,
    title: str = "",
    body: str = "",
    layout: Layout | None = None,
    **common: Any,
) -> Card:
    """A line, area or column chart of one to three series, one value per label."""
    if style not in STYLES:
        raise CardError(f"a chart style is one of {', '.join(STYLES)}")
    names = [_words(label, 10, "a chart label") for label in _count(labels, MAX_POINTS, "labels")]
    lines = [_series_of(one) for one in _count(lines, MAX_SERIES, "a chart's series")]
    if not lines:
        raise CardError("a chart needs a series")
    for one in lines:
        if len(one["values"]) != len(names):
            raise CardError("each series has one value for each label")
        if layout is not None:  # the screen removes a null from a list, and the rest move up
            one["values"] = ["" if v is None else v for v in one["values"]]
    data = {
        "style": style,
        "labels": names,
        "series": lines,
        "unit": _words(unit, 10, "a unit"),
        "figure": _words(figure, 16, "a figure"),
        "wide": wide,
    }
    return _make("chart", data, caption=caption, title=title, body=body, layout=layout, **common)


def stat(
    figure: str | float,
    *,
    unit: str = "",
    delta: str = "",
    direction: str = "flat",
    good: str = "up",
    vs: str = "",
    trend: Iterable[float] = (),
    caption: str = "",
    title: str = "",
    body: str = "",
    layout: Layout | None = None,
    **common: Any,
) -> Card:
    """One figure, how it moved (`delta`, which way, which way is good news), and lately."""
    if direction not in DIRECTIONS or good not in ("up", "down"):
        raise CardError("direction is up, down or flat; good is up or down")
    data = {
        "figure": _headline(figure),
        "unit": _words(unit, 10, "a unit"),
        "delta": _words(delta, 14, "a delta"),
        "direction": direction,
        "good": good,
        "vs": _words(vs, 30, "'vs'"),
        "trend": [_number(v, "a trend value") for v in _count(trend, MAX_POINTS, "a trend")],
    }
    return _make("stat", data, caption=caption, title=title, body=body, layout=layout, **common)


def split(
    parts: dict[str, float] | Iterable[tuple[str, float]],
    *,
    figure: str = "",
    unit: str = "",
    caption: str = "",
    title: str = "",
    body: str = "",
    layout: Layout | None = None,
    **common: Any,
) -> Card:
    """A ring cut into parts: who has what."""
    found = [
        {"label": _named(label, 28, "a part label"), "value": _number(value, "a part value")}
        for label, value in _pairs(parts, MAX_PARTS, "parts")
    ]
    if any(p["value"] < 0 for p in found):
        raise CardError("a part is not below zero: a ring cannot show it")
    if not any(p["value"] > 0 for p in found):
        raise CardError("a split needs a part above zero")
    data = {
        "parts": found,
        "figure": _words(figure, 12, "a figure"),
        "unit": _words(unit, 10, "a unit"),
    }
    return _make("split", data, caption=caption, title=title, body=body, layout=layout, **common)


def bars(
    rows: dict[str, float] | Iterable[tuple[str, float]],
    *,
    unit: str = "",
    maximum: float | None = None,
    caption: str = "",
    title: str = "",
    body: str = "",
    layout: Layout | None = None,
    **common: Any,
) -> Card:
    """Rows measured against each other (or against `maximum`)."""
    if maximum is not None and _number(maximum, "the maximum") <= 0:
        raise CardError("the maximum is above zero")
    found = []
    for label, value in _pairs(rows, MAX_ROWS, "rows"):
        row: dict[str, Any] = {
            "label": _named(label, 32, "a row label"),
            "value": _number(value, "a row value"),
        }
        if maximum is not None:
            row["max"] = _number(maximum, "the maximum")
        found.append(row)
    if not found:
        raise CardError("bars need a row")
    return _make(
        "bars",
        {"rows": found, "unit": _words(unit, 10, "a unit")},
        caption=caption,
        title=title,
        body=body,
        layout=layout,
        **common,
    )


def dial(
    figure: str | float,
    share: float,
    *,
    unit: str = "",
    level: str = "good",
    low: str = "",
    high: str = "",
    caption: str = "",
    title: str = "",
    body: str = "",
    layout: Layout | None = None,
    **common: Any,
) -> Card:
    """One figure on an open dial, `share` (0 to 1) of the way round."""
    if level not in LEVELS:
        raise CardError("a dial level is good or warn")
    if not 0 <= _number(share, "a share") <= 1:
        raise CardError("a share is between 0 and 1")
    data = {
        "figure": _headline(figure),
        "share": _number(share, "a share"),
        "unit": _words(unit, 10, "a unit"),
        "level": level,
        "low": _words(low, 8, "a low mark"),
        "high": _words(high, 8, "a high mark"),
    }
    return _make("dial", data, caption=caption, title=title, body=body, layout=layout, **common)


def ring(label: str, value: float, goal: float, unit: str = "") -> dict[str, Any]:
    """One goal for `rings`: how far along (`value`) of the `goal`."""
    if _number(goal, "a goal") <= 0 or _number(value, "a value") < 0:
        raise CardError("a goal is above zero and a value is not below it")
    return {
        "label": _named(label, 24, "a ring label"),
        "value": _number(value, "a value"),
        "goal": _number(goal, "a goal"),
        "unit": _words(unit, 8, "a ring unit"),
    }


def _ring_of(one: Any) -> dict[str, Any]:
    """A ring as `ring()` makes it, whether it was made by it or written out by hand."""
    label, value, goal = _entry(one, ("label", "value", "goal"), "a ring")
    return ring(label, value, goal, one.get("unit", ""))


def rings(
    goals: Sequence[dict[str, Any]],
    *,
    figure: str = "",
    caption: str = "",
    title: str = "",
    body: str = "",
    layout: Layout | None = None,
    **common: Any,
) -> Card:
    """Up to three goals as rings inside each other."""
    found = [_ring_of(one) for one in _count(goals, MAX_RINGS, "rings")]
    if not found:
        raise CardError("rings need a goal")
    return _make(
        "rings",
        {"rings": found, "figure": _words(figure, 10, "a figure")},
        caption=caption,
        title=title,
        body=body,
        layout=layout,
        **common,
    )


def heat(
    values: Iterable[float],
    *,
    labels: Sequence[str] = (),
    start: int = 0,
    heads: Sequence[str] = (),
    low: str = "",
    high: str = "",
    unit: str = "",
    caption: str = "",
    title: str = "",
    body: str = "",
    layout: Layout | None = None,
    **common: Any,
) -> Card:
    """Days as a calendar of squares, darker for busier; `start` is the first day's weekday."""
    found = [_number(v, "a day's value") for v in _count(values, MAX_DAYS, "days")]
    if len(found) < 2:
        raise CardError("a heat calendar needs at least two days")
    if any(v < 0 for v in found):
        raise CardError("a day's value is not below zero: the calendar would show it as zero")
    if isinstance(start, bool) or start not in range(7):
        raise CardError("start is a weekday, 0 (Monday) to 6")
    data = {
        "values": found,
        "labels": [
            _words(label, 24, "a day label") for label in _count(labels, MAX_DAYS, "labels")
        ],
        "start": start,
        "heads": [_words(h, 3, "a weekday head") for h in _count(heads, 7, "heads")],
        "low": _words(low, 12, "a low word"),
        "high": _words(high, 12, "a high word"),
        "unit": _words(unit, 10, "a unit"),
    }
    return _make("heat", data, caption=caption, title=title, body=body, layout=layout, **common)


def timeline(
    rows: Iterable[tuple[str, str] | tuple[str, str, str]],
    *,
    now: int | None = None,
    caption: str = "",
    title: str = "",
    body: str = "",
    layout: Layout | None = None,
    **common: Any,
) -> Card:
    """What comes when: `(time, label)` or `(time, label, detail)`; `now` marks the current row."""
    found = []
    for index, row in enumerate(_count(rows, MAX_ROWS, "rows")):
        if not isinstance(row, tuple | list) or len(row) not in (2, 3):
            raise CardError("a timeline row is (time, label) or (time, label, detail)")
        time, label, *detail = row
        entry = {
            "time": _words(time, 12, "a time"),
            "label": _named(label, 50, "a label"),
            "detail": _words(detail[0] if detail else "", 60, "a detail"),
            "now": index == now,
        }
        found.append(entry)
    if not found:
        raise CardError("a timeline needs a row")
    return _make(
        "timeline",
        {"rows": found},
        caption=caption,
        title=title,
        body=body,
        layout=layout,
        **common,
    )


def table(
    columns: Sequence[str],
    rows: Iterable[Sequence[Any]],
    *,
    caption: str = "",
    title: str = "",
    body: str = "",
    layout: Layout | None = None,
    **common: Any,
) -> Card:
    """Rows and columns; the first column is the name, the rest are figures."""
    heads = [_words(c, 16, "a column") for c in _count(columns, MAX_COLUMNS, "columns")]
    found = [
        [_words(cell, 28, "a cell") for cell in _count(row, MAX_COLUMNS, "a row")]
        for row in _count(rows, MAX_ROWS, "rows")
    ]
    if heads and any(len(row) > len(heads) for row in found):
        raise CardError("a row has more cells than there are columns")
    if not any(cell.strip() for row in found for cell in row):
        raise CardError("a table needs a row")
    return _make(
        "table",
        {"columns": heads, "rows": found},
        caption=caption,
        title=title,
        body=body,
        layout=layout,
        **common,
    )


def stack(
    *cards: Card,
    caption: str = "",
    title: str = "",
    body: str = "",
    layout: Layout | None = None,
    **common: Any,
) -> Card:
    """Up to three of the above in one card, top to bottom."""
    parts = []
    for card in _count(cards, MAX_STACK, "a stack"):
        name = card.layout.name if isinstance(card, Card) and card.layout else ""
        if name not in VISUALS or name == "stack":
            raise CardError("a stack holds the visual cards, but not another stack")
        parts.append({"kind": name, **{k: v for k, v in card.data.items()
                                       if k not in ("caption", "lines", "headline")}})
    if not parts:
        raise CardError("a stack needs a card")
    return _make(
        "stack", {"parts": parts}, caption=caption, title=title, body=body, layout=layout, **common
    )
