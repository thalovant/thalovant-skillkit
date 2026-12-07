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
A satellite's screen draws the layout that rides along, which writes the same
figures out as lines of text (`data["lines"]`, with a stat's or a dial's figure
large above them): the caption, the words and every value. A skill that wants its
own drawing there passes `layout=display.layout_file(self, "chart")`; in the
data that layout reads, a gap in a series is "" rather than null, which the
screen would remove, moving the later values one place.

The counts and lengths are the web page's own, enforced here first so the author
sees the error rather than a chart with points missing. What the page would show
changed or leave out without saying (a value over a billion, which it draws as a
billion; a stat figure over 12 characters, which it cuts; `flaw`) does not raise
here: such a card is left off the reply, with a warning, as it is attached.
"""

from __future__ import annotations

import hashlib
import json
import logging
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
#: The web page cuts a stat or a dial figure after this many characters, which changes a
#: number; it cuts a caption after the other, which only trims words.
MAX_HEADLINE = 12
MAX_CAPTION = 120

LOG = logging.getLogger(__name__)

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


#: When the figures do not fit beside the data: the caption alone.
_CAPTION = "import thalovant.widgets;\nwidget root = Title(text: data.caption);\n"


def _layout_of(name: str, text: str) -> Layout:
    return Layout(name, text, hashlib.sha256(text.encode("utf-8")).hexdigest())


def _fallback(name: str) -> Layout:
    return _layout_of(name, _HEADLINE if name in _HEADLINED else _LINES)


def _words(value: Any, limit: int, what: str) -> str:
    if value is None:
        return ""
    if not isinstance(value, str):
        value = str(value)
    if len(value) > limit:
        raise CardError(f"{what} is longer than {limit} characters")
    return value


def _cell(value: Any, limit: int, what: str) -> str:
    """`_words`, with a number written as the other cards write it."""
    text = _words(value, limit, what)
    number_text = getattr(display, "_number_text", None)  # an older `display` still loaded
    if number_text is None or isinstance(value, bool) or not isinstance(value, int | float):
        return text
    try:
        shown = number_text(value)
    except CardError:  # not finite: written as before
        return text
    if shown == "0" and value != 0:  # too small to round: written as before
        return text
    return shown if len(shown) <= limit else text


def _number(value: Any, what: str) -> float | int:
    if isinstance(value, bool) or not isinstance(value, int | float) or not math.isfinite(value):
        raise CardError(f"{what} must be a finite number")
    # -0.0 is printed "-0.0": it is 0.0.
    return 0.0 if isinstance(value, float) and value == 0 else value


def _count(items: Sequence[Any], most: int, what: str) -> list[Any]:
    items = list(items)
    if len(items) > most:
        raise CardError(f"{what} holds at most {most}, not {len(items)}")
    return items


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
        share = data.get("share")
        if isinstance(share, int | float):
            lines.append(f"{round(share * 100)}%")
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
    Shortened from the end when the data would pass the satellite's size; empty when not
    even that fits."""
    words: list[str] = []
    for text in (data.get("caption"), body):
        if text and text != title and str(text) not in words:
            words.append(str(text))
    every = words + _rows_of(shape, data)
    extra: dict[str, Any] = {"headline": _top(data)} if shape in _HEADLINED else {}
    keep = len(every)
    while True:
        extra["lines"] = every if keep == len(every) else [*every[:keep], "\u2026"]
        size = len(json.dumps({**data, **extra}, ensure_ascii=False).encode("utf-8"))
        if size <= display.MAX_DATA_BYTES:
            return extra
        if not keep:
            return {}
        keep = keep * 3 // 4


def _for_screens(card: Card, shape: str, own: bool, caption: Any, title: str, body: Any) -> None:
    """Fit a built card's data to the screens that read it. Never raises: the card has been
    accepted, and the words must not depend on this."""
    try:
        data = card.data
        if own:  # a layout of the skill's own binds what it was given
            if shape == "chart":  # the screen removes a null from a list, and the rest move up
                for one in data.get("series", []):
                    one["values"] = ["" if v is None else v for v in one["values"]]
            return
        # Words too long to be a caption stay the body's: the page would cut them and show both.
        if not caption and isinstance(body, str) and len(body) > MAX_CAPTION:
            shorter = json.dumps({**data, "caption": title}, ensure_ascii=False)
            if len(shorter.encode("utf-8")) <= display.MAX_DATA_BYTES:
                data["caption"] = title
        extra = _readable(shape, data, title, str(body or ""))
        if extra:
            data.update(extra)
        else:
            card.layout = _layout_of(shape, _CAPTION)
    except Exception as error:  # noqa: BLE001 - a card never costs the words
        LOG.warning("a %s card's figures could not be written out: %s", shape, error)
        card.layout = _layout_of(shape, _CAPTION)


def _each(data: dict[str, Any], key: str) -> list[Any]:
    found = data.get(key)
    return found if isinstance(found, list) else []


def flaw(shape: str, data: Any) -> str:
    """Why a screen would show a visual card with something changed or left out, or "".

    `Card.check` asks this as the card is attached; the builders take what they always took.
    """
    if not isinstance(data, dict):
        return ""
    # A long caption is not a flaw: the page trims words and still draws the figures.
    if shape == "stack":
        for part in _each(data, "parts"):
            if isinstance(part, dict) and part.get("kind") != "stack":
                why = flaw(str(part.get("kind")), part)
                if why:
                    return why
        return ""
    rows = [row for row in _each(data, {"chart": "series", "split": "parts", "bars": "rows",
                                        "rings": "rings", "timeline": "rows"}.get(shape, ""))
            if isinstance(row, dict)]
    values: list[Any] = []
    if shape == "chart":
        values = [v for row in rows for v in _each(row, "values")]
    elif shape in ("split", "bars"):
        values = [row.get(key) for row in rows for key in ("value", "max")]
    elif shape == "rings":
        values = [row.get(key) for row in rows for key in ("value", "goal")]
    elif shape == "heat":
        values = _each(data, "values")
    elif shape == "stat":
        values = _each(data, "trend")
    numbers = [v for v in values if isinstance(v, int | float) and not isinstance(v, bool)]
    if any(abs(v) > MAX_VALUE for v in numbers):
        return f"a value over {MAX_VALUE} is drawn as {MAX_VALUE}: scale it and say so in the unit"
    if shape in ("stat", "dial"):
        figure = " ".join(str(data.get("figure") or "").split())
        if not figure:
            return f"a {shape} with no figure is not drawn"
        if len(figure) > MAX_HEADLINE:
            return f"a stat or dial figure over {MAX_HEADLINE} characters is cut"
    if shape in ("split", "bars", "rings", "timeline"):
        if any(not str(row.get("label") or "").strip() for row in rows):
            return f"a {shape} row with no label is not drawn"
    if shape in ("split", "heat") and any(v < 0 for v in numbers):
        return f"a {shape} value below zero is not drawn as it is"
    if shape == "bars":
        if not rows:
            return "bars need a row"
        if any(isinstance(row.get("max"), int | float) and row["max"] <= 0 for row in rows):
            return "a maximum of zero or less cannot be drawn"
    if shape == "table":
        columns = _each(data, "columns")
        cells = [row for row in _each(data, "rows") if isinstance(row, list)]
        if columns and any(len(row) > len(columns) for row in cells):
            return "a row with more cells than columns loses them"
        if not any(str(cell).strip() for row in cells for cell in row):
            return "a table with no words in it is not drawn"
    return ""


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
    # `display.layout` warns a skill off the shape names, so the card is made under another
    # name and takes its own afterwards.
    card = display.layout(Layout("visual", chosen.text, chosen.sha256), data=data, title=title,
                          body=body or caption or title, **common)
    card.layout = chosen
    card.visual = name
    _for_screens(card, name, layout is not None, caption, card.title, body)
    return card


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
            "time": _cell(time, 12, "a time"),
            "label": _cell(label, 50, "a label"),
            "detail": _cell(detail[0] if detail else "", 60, "a detail"),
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
        [_cell(cell, 28, "a cell") for cell in _count(list(row), MAX_COLUMNS, "a row")]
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
        parts.append({"kind": name, **{k: v for k, v in card.data.items()
                                       if k not in ("caption", "lines", "headline")}})
    if not parts:
        raise CardError("a stack needs a card")
    return _make(
        "stack", {"parts": parts}, caption=caption, title=title, body=body, layout=layout, **common
    )
