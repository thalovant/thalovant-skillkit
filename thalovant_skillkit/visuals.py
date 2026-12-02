"""Cards that draw charts and other visuals, for a screen that draws them itself.

A skill that has numbers to show (a week of power use, steps against a goal, a
month of busy days) builds a card with one of these and speaks as usual:

    from thalovant_skillkit import display

    card = display.chart(["Mon", "Tue", "Wed"], [display.series("kWh", [31, 28, 34])],
                         style="bars", unit="kWh", caption="Power this week")
    self.speak_dialog("power.answer", {"total": 93}, display=card)

Each is a `layout` card (`display.layout`) named for the shape: `chart`, `stat`,
`split`, `bars`, `dial`, `rings`, `heat`, `timeline`, `table` or `stack`. The
Thalovant web page draws those names itself from `data` (its
`docs/cards.md`, `src/board/shapes.js`), reading the data again and bounding it.
A screen that does not know the name shows the card's `body`, which is the
caption when the skill gives no words, and the minimal layout that rides along
only prints that caption: a skill that wants its own look on a satellite passes
`layout=display.layout_file(self, "chart")`.

The sizes are the web page's own, enforced here first so the author sees the
error rather than a chart with points missing.
"""

from __future__ import annotations

import hashlib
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

#: What a screen that knows the name but ships no layout of its own prints: the caption.
_FALLBACK = "import thalovant.widgets;\nwidget root = Title(text: data.caption);\n"


def _fallback(name: str) -> Layout:
    return Layout(name, _FALLBACK, hashlib.sha256(_FALLBACK.encode("utf-8")).hexdigest())


def _words(value: Any, limit: int, what: str) -> str:
    if value is None:
        return ""
    if not isinstance(value, str):
        value = str(value)
    if len(value) > limit:
        raise CardError(f"{what} is longer than {limit} characters")
    return value


def _number(value: Any, what: str) -> float | int:
    if isinstance(value, bool) or not isinstance(value, int | float) or not math.isfinite(value):
        raise CardError(f"{what} must be a finite number")
    return value


def _count(items: Sequence[Any], most: int, what: str) -> list[Any]:
    items = list(items)
    if len(items) > most:
        raise CardError(f"{what} holds at most {most}, not {len(items)}")
    return items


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
    data["caption"] = caption or body or title
    # A skill's own layout keeps its text and hash but carries the shape's name: the name is
    # how the Board and `stack` know which shape the data is.
    chosen = _fallback(name) if layout is None else Layout(name, layout.text, layout.sha256)
    return display.layout(chosen, data=data, title=title, body=body or caption or title, **common)


def series(name: str, values: Iterable[float | None]) -> dict[str, Any]:
    """One line or one set of columns: a name and its values (`None` leaves a gap)."""
    found = [
        None if v is None else _number(v, "a chart value")
        for v in _count(list(values), MAX_POINTS, "a series")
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
        "figure": display._figure(figure),
        "unit": _words(unit, 10, "a unit"),
        "delta": _words(delta, 14, "a delta"),
        "direction": direction,
        "good": good,
        "vs": _words(vs, 30, "'vs'"),
        "trend": [_number(v, "a trend value") for v in _count(list(trend), MAX_POINTS, "a trend")],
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
    pairs = list(parts.items() if isinstance(parts, dict) else parts)
    found = [
        {"label": _words(label, 28, "a part label"), "value": _number(value, "a part value")}
        for label, value in _count(pairs, MAX_PARTS, "parts")
    ]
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
    pairs = list(rows.items() if isinstance(rows, dict) else rows)
    found = []
    for label, value in _count(pairs, MAX_ROWS, "rows"):
        row: dict[str, Any] = {
            "label": _words(label, 32, "a row label"),
            "value": _number(value, "a row value"),
        }
        if maximum is not None:
            row["max"] = _number(maximum, "the maximum")
        found.append(row)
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
        "figure": display._figure(figure),
        "share": share,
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
        "label": _words(label, 24, "a ring label"),
        "value": value,
        "goal": goal,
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
    found = [_number(v, "a day's value") for v in _count(list(values), MAX_DAYS, "days")]
    if len(found) < 2:
        raise CardError("a heat calendar needs at least two days")
    if not 0 <= start <= 6:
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
    for index, row in enumerate(_count(list(rows), MAX_ROWS, "rows")):
        time, label, *detail = row
        entry = {
            "time": _words(time, 12, "a time"),
            "label": _words(label, 50, "a label"),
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
        [_words(cell, 28, "a cell") for cell in _count(list(row), MAX_COLUMNS, "a row")]
        for row in _count(list(rows), MAX_ROWS, "rows")
    ]
    if not found:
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
        name = card.layout.name if card.layout else ""
        if name not in VISUALS or name == "stack":
            raise CardError("a stack holds the visual cards, but not another stack")
        parts.append({"kind": name, **{k: v for k, v in card.data.items() if k != "caption"}})
    if not parts:
        raise CardError("a stack needs a card")
    return _make(
        "stack", {"parts": parts}, caption=caption, title=title, body=body, layout=layout, **common
    )
