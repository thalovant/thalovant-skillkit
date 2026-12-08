"""What a skill shows on a satellite with a screen.

A satellite with a display (the Mark II, a tablet on the wall) draws a
**card** the skill puts on its reply, in the speak message's `meta["display"]`,
beside the `dialog`, `data` and `skill` keys OVOS and the kit set there. The
card is data, never code: a kind the screen lays out itself (`text`, `list`,
`weather`, `media`) or a `layout`, a small Remote Flutter Widgets file the
skill ships as `gui/thalovant/<name>.rfwtxt` and the screen renders with its
own widget library. The satellite checks and bounds every card
(thalovant-voice, `display.py`); a card over the sizes below is not shown,
so they are enforced here first, where the skill author sees the error.

    from thalovant_skillkit import display

    card = display.weather("Toronto", condition="Cloudy", icon="cloudy",
                           temperature=11, high=12, low=4, unit="°",
                           actions=[display.action("tomorrow", "Tomorrow")])
    with display.showing(card):
        self.speak_dialog("weather.answer", {"summary": summary})

A layout card binds the card's `data` to the skill's own layout:

    layout = display.layout_file(self, "weather.day")   # gui/thalovant/weather.day.rfwtxt
    self.speak_to(message, summary,
                  display=display.layout(layout, data={...}, actions=[...]))

The layout's text travels with every card, with its hash; the satellite keeps
it by hash. A tap on one of the card's `actions` comes back
to the skill as a `thalovant.display.action` bus message with
`{"card", "action", "skill", "at"}`; the skill base delivers it to a handler
registered with `add_display_action_handler`.

A builder raises `CardError` for what it has always refused, and for nothing
more: skill code builds a card before it speaks, so a new refusal there would
cost the words. Whatever else a screen would not take, or would show changed, is
found as the card is attached to a reply (`Card.check`): the card is left off
with a warning and the words are sent.

Nothing here reaches a screen that is not there: a client without a display
ignores `meta["display"]`, as a client without alarms ignores `meta["schedule"]`.
"""
from __future__ import annotations

import base64
import contextlib
import hashlib
import json
import logging
import math
import os
import re
import threading
from collections.abc import Iterable, Iterator
from dataclasses import dataclass, field
from decimal import Decimal
from pathlib import Path
from typing import Any

KINDS = ("text", "list", "weather", "media", "layout")
#: The bus message a satellite reports a tap on a card's action in.
ACTION_EVENT = "thalovant.display.action"

#: The satellite's own bounds, mirrored so a card that will not be shown
#: fails here, with a reason, rather than quietly on the device.
TITLE_LIMIT = 120
TEXT_LIMIT = 1000
ITEM_LIMIT = 12
ITEM_TEXT_LIMIT = 160
ACTION_LIMIT = 4
LABEL_LIMIT = 40
FIGURE_LIMIT = 24
MAX_IMAGE_BYTES = 512 * 1024
IMAGE_TYPES = ("image/png", "image/jpeg", "image/webp")
MAX_LAYOUT_BYTES = 64 * 1024
MAX_DATA_BYTES = 16 * 1024
MAX_TTL_SECONDS = 24 * 3600
WEATHER_ICONS = ("clear", "clear-night", "partly", "cloudy", "fog", "drizzle", "rain",
                 "showers", "snow", "sleet", "storm", "wind")
LAYOUT_DIR = ("gui", "thalovant")
LAYOUT_SUFFIX = ".rfwtxt"

_ID = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._:-]{0,63}$")
_LAYOUT_NAME = re.compile(r"^[a-z0-9][a-z0-9._-]{0,63}$")
_SHA256 = re.compile(r"^[0-9a-f]{64}$")
#: Layout names a screen may draw from `data` by itself: `visuals.VISUALS`.
_SHAPE_NAMES = frozenset({"chart", "stat", "split", "bars", "dial", "rings", "heat",
                          "timeline", "table", "stack"})
#: The figures a weather card's satellite reads.
_FIGURE_KEYS = ("temperature", "high", "low", "feels_like", "unit", "precipitation", "wind",
                "humidity")

LOG = logging.getLogger(__name__)


class CardError(ValueError):
    """A card the satellite would not show, and why."""


def _text(value: Any, limit: int, what: str) -> str:
    if value is None:
        return ""
    if not isinstance(value, str):
        value = str(value)
    if len(value) > limit:
        raise CardError(f"{what} is longer than {limit} characters")
    return value


def _ident(value: str, what: str) -> str:
    if not isinstance(value, str) or not _ID.fullmatch(value):
        raise CardError(f"{what} {value!r} is not a plain id (letters, digits, . _ : -)")
    return value


def _number_text(value: int | float) -> str:
    """A number as a screen prints it, without changing what it says.

    A whole number loses its ".0". Up to four decimals are printed as they
    are (2.99, 0.004, 1.3574). A longer tail is the trace of a division or of
    binary arithmetic (an average of 11.333333333333334): it is rounded to two
    decimals, or to three significant digits below one. Pass text to print a
    number any other way.
    """
    try:
        as_float = float(value)
        whole = str(int(value)) if isinstance(value, int) else ""
    except (OverflowError, ValueError) as error:
        raise CardError("a figure must be a number a screen can print") from error
    if not math.isfinite(as_float):
        raise CardError("a figure must be finite")
    if whole:
        return whole
    if as_float.is_integer():
        return str(int(as_float))
    exact = format(Decimal(repr(as_float)), "f")
    if len(exact.partition(".")[2]) <= 4:
        return exact
    size = abs(as_float)
    if size < 1e-9:
        return "0"
    places = 2 if size >= 1 else 2 - math.floor(math.log10(size))
    shown = f"{as_float:.{places}f}".rstrip("0").rstrip(".")
    return "0" if shown == "-0" else shown


def _figure(value: Any) -> str:
    if isinstance(value, bool):
        raise CardError("a figure is a number or text, not a boolean")
    if isinstance(value, int | float):
        return _number_text(value)
    return _text(value, FIGURE_LIMIT, "a figure")


@dataclass(frozen=True)
class Action:
    """One button on a card; `id` comes back in the tap report."""

    id: str
    label: str

    def as_dict(self) -> dict[str, str]:
        """The action as the card carries it: its id and its label."""
        return {"id": self.id, "label": self.label}


def action(identifier: str, label: str) -> Action:
    """A button: `identifier` is what the tap reports, `label` what it says."""
    return Action(_ident(identifier, "an action id"), _text(label, LABEL_LIMIT, "an action label"))


@dataclass(frozen=True)
class Item:
    """One row of a list card, or one day of a weather card."""

    label: str
    value: str = ""
    icon: str = ""
    id: str = ""

    def as_dict(self) -> dict[str, str]:
        """The item as the card carries it; an absent value or hint is left out."""
        entry = {"label": self.label}
        if self.value:
            entry["value"] = self.value
        if self.icon:
            entry["icon"] = self.icon
        if self.id:
            entry["id"] = self.id
        return entry


def item(label: str, value: Any = "", *, icon: str = "", identifier: str = "") -> Item:
    """A row: a label, an optional value (a number is printed as it is; see
    `_number_text`), an icon name the screen knows, and an id a layout or a tap
    may name. A row with a blank label is left off the card that is sent."""
    return Item(_text(label, ITEM_TEXT_LIMIT, "an item label"),
                _figure(value) if isinstance(value, int | float) and not isinstance(value, bool)
                else _text(value, ITEM_TEXT_LIMIT, "an item value"),
                _text(icon, LABEL_LIMIT, "an item icon"),
                _ident(identifier, "an item id") if identifier else "")


@dataclass(frozen=True)
class Layout:
    """A layout file, as `layout_file` reads it: its name, text and hash."""

    name: str
    text: str
    sha256: str


def layout_file(skill: Any, name: str, *, root: str | os.PathLike | None = None) -> Layout:
    """The skill's `gui/thalovant/<name>.rfwtxt`, read and hashed.

    `root` is the skill's directory; by default the directory of the module
    the skill's class is defined in (`skill.root_dir` when OVOS set it).
    """
    if not _LAYOUT_NAME.fullmatch(name or ""):
        raise CardError(f"layout name {name!r} is not a plain name (a-z, digits, . _ -)")
    base = Path(root) if root is not None else _skill_root(skill)
    path = base.joinpath(*LAYOUT_DIR, f"{name}{LAYOUT_SUFFIX}")
    try:
        text = path.read_text(encoding="utf-8")
    except OSError as error:
        raise CardError(f"layout {name!r} not found at {path}") from error
    encoded = text.encode("utf-8")
    if not text.strip():
        raise CardError(f"layout {name!r} is empty")
    if len(encoded) > MAX_LAYOUT_BYTES:
        raise CardError(f"layout {name!r} is over {MAX_LAYOUT_BYTES} bytes")
    return Layout(name, text, hashlib.sha256(encoded).hexdigest())


def _skill_root(skill: Any) -> Path:
    root = getattr(skill, "root_dir", None)
    if isinstance(root, str | os.PathLike) and str(root):
        return Path(root)
    import inspect

    klass = skill if isinstance(skill, type) else type(skill)
    try:
        return Path(inspect.getfile(klass)).resolve().parent
    except (TypeError, OSError) as error:
        raise CardError("cannot find the skill's directory; pass root=") from error


def forget_sent_layouts() -> None:
    """Kept for skills and tests written against 0.29.0, which sent a layout's
    text once per process: since 0.29.1 every card carries it, so there is
    nothing to forget."""


@dataclass
class Card:
    """A card, as `meta["display"]` carries it. Build one with the helpers."""

    kind: str
    id: str = ""
    title: str = ""
    subtitle: str = ""
    body: str = ""
    icon: str = ""
    items: list[Item] = field(default_factory=list)
    figures: dict[str, str] = field(default_factory=dict)
    actions: list[Action] = field(default_factory=list)
    image: tuple[bytes, str] | None = None
    layout: Layout | None = None
    data: dict[str, Any] = field(default_factory=dict)
    ttl: float | None | bool = True
    lang: str = ""
    #: The whole screen, edge to edge, with no frame and no time along the top:
    #: for a card that is a scene of its own, such as a thank-you mosaic.
    fullscreen: bool = False
    #: The visual card this is (`chart`, `stat`, ...), as its builder set it.
    visual: str = field(default="", compare=False)

    def check(self) -> dict[str, Any]:
        """The `meta["display"]` entry, or `CardError` when this card must not be sent.

        That is a card the satellite would drop, one a message cannot carry, or
        a visual card a screen would show with something changed or missing.
        The speak path calls it (`attach`) and leaves such a card off the
        reply; the builders do not, so they refuse nothing they used to take.
        """
        try:
            entry = self.as_dict()
        except Exception as error:  # a row that is not an Item, data that is not a dict
            raise CardError(f"the card cannot be written out: {error}") from error
        _vet(entry)
        if self.image is not None and self.kind in ("media", "layout"):
            _vet_image(*self.image)
        if self.visual:
            from thalovant_skillkit import visuals

            flaw = getattr(visuals, "flaw", None)
            why = flaw(self.visual, entry.get("data")) if flaw is not None else ""
            if why:
                raise CardError(why)
        return entry

    def as_dict(self) -> dict[str, Any]:
        """The `meta["display"]` entry. A layout's text always goes inline,
        with its hash: a hub serves many satellites, and a text sent once
        reached only the first of them."""
        entry: dict[str, Any] = {"kind": self.kind}
        if self.id:
            entry["id"] = self.id
        for key in ("title", "subtitle", "body", "icon", "lang"):
            value = getattr(self, key)
            if value:
                entry[key] = value
        if self.items:
            rows = [i.as_dict() for i in self.items]
            # A blank label (an empty value from somewhere else) costs its row, not the
            # card: the satellite drops a whole card that holds one.
            named = [row for row in rows if not _blank(row.get("label"))]
            if len(named) < len(rows):
                LOG.warning("%d card row(s) with a blank label left off", len(rows) - len(named))
            if named:
                entry["items"] = named
        if self.figures:
            entry["figures"] = dict(self.figures)
        if self.actions:
            entry["actions"] = [a.as_dict() for a in self.actions]
        if self.image is not None:
            data, mime = self.image
            entry["image"] = {"mime": mime, "data": base64.b64encode(data).decode("ascii")}
        if self.layout is not None:
            entry["layout"] = {"name": self.layout.name, "sha256": self.layout.sha256,
                               "rfw": self.layout.text}
            entry["data"] = dict(self.data)
        if self.ttl is not True:
            entry["ttl"] = None if self.ttl in (None, False) else float(self.ttl)
        if self.fullscreen:
            entry["fullscreen"] = True
        return entry


def _common(card: Card, *, identifier: str, title: Any, subtitle: Any, body: Any,
            actions: Iterable[Action] | None, ttl: float | None | bool, lang: str) -> Card:
    card.id = _ident(identifier, "a card id") if identifier else ""
    card.title = _text(title, TITLE_LIMIT, "a title")
    card.subtitle = _text(subtitle, TITLE_LIMIT, "a subtitle")
    card.body = _text(body, TEXT_LIMIT, "a body")
    card.actions = list(actions or [])
    if len(card.actions) > ACTION_LIMIT:
        raise CardError(f"a card has at most {ACTION_LIMIT} actions")
    if len({a.id for a in card.actions}) != len(card.actions):
        raise CardError("two actions share an id")
    if ttl is not True and ttl is not None and ttl is not False:
        if (isinstance(ttl, bool) or not isinstance(ttl, int | float)
                or not 0 < ttl <= MAX_TTL_SECONDS):
            raise CardError(f"ttl is seconds, up to {MAX_TTL_SECONDS}; None keeps the card")
    card.ttl = ttl
    card.lang = lang or ""
    return card


def text(body: str, *, title: str = "", subtitle: str = "", identifier: str = "",
         actions: Iterable[Action] | None = None, ttl: float | None | bool = True,
         lang: str = "") -> Card:
    """A title and a body. `ttl` is seconds; None keeps the card until it is
    cleared, replaced or closed; the default leaves it to the satellite
    (two minutes)."""
    card = _common(Card("text"), identifier=identifier, title=title, subtitle=subtitle,
                   body=body, actions=actions, ttl=ttl, lang=lang)
    if not card.title and not card.body:
        raise CardError("a text card needs a title or a body")
    return card


def list_card(items: Iterable[Item | str], *, title: str = "", subtitle: str = "",
              identifier: str = "", actions: Iterable[Action] | None = None,
              ttl: float | None | bool = True, lang: str = "") -> Card:
    """Up to twelve rows."""
    rows = [item(i) if isinstance(i, str) else i for i in items]
    if not rows:
        raise CardError("a list card needs items")
    if len(rows) > ITEM_LIMIT:
        raise CardError(f"a list card has at most {ITEM_LIMIT} items")
    card = _common(Card("list"), identifier=identifier, title=title, subtitle=subtitle,
                   body="", actions=actions, ttl=ttl, lang=lang)
    card.items = rows
    return card


#: What a row's id starts with on a question card: a screen draws these rows as
#: answers to pick from, and a tap says the row's label.
CHOICE_PREFIX = "choice."


def choices(question: str, answers: Iterable[tuple[str, str]], *, subtitle: str = "",
            identifier: str = "question", ttl: float | None | bool = True,
            lang: str = "") -> Card:
    """A question and the answers to pick from.

    `answers` are `(key, label)` pairs: the label is what a player says, the key
    names the row (`a`, `b`, `yes`). A single-letter key is shown beside its
    label. It is a list card, so a screen that knows nothing of questions lists
    the answers under the question. A question too long for a title is cut
    there and sent whole in the body.
    """
    rows = [item(label, key.upper() if len(key) == 1 else "",
                 identifier=CHOICE_PREFIX + key) for key, label in answers]
    question = str(question).strip()
    long = len(question) > TITLE_LIMIT
    title = question[:TITLE_LIMIT - 1].rstrip() + "\u2026" if long else question
    card = list_card(rows, title=title, subtitle=subtitle, identifier=identifier,
                     ttl=ttl, lang=lang)
    if long:
        card.body = _text(question, TEXT_LIMIT, "a body")
    return card


def weather(place: str, *, condition: str = "", icon: str = "", temperature: Any = None,
            high: Any = None, low: Any = None, feels_like: Any = None, unit: str = "",
            wind: Any = None, humidity: Any = None, precipitation: Any = None,
            days: Iterable[Item] | None = None, subtitle: str = "", identifier: str = "",
            actions: Iterable[Action] | None = None, ttl: float | None | bool = True,
            lang: str = "") -> Card:
    """The forecast: the place as the title, the condition as the body, the
    figures printed as given (a number is printed as it is, a long tail of
    decimals rounded), the coming days as items."""
    if icon and icon not in WEATHER_ICONS:
        raise CardError(f"icon {icon!r} is not one of {', '.join(WEATHER_ICONS)}")
    card = _common(Card("weather"), identifier=identifier, title=place, subtitle=subtitle,
                   body=condition, actions=actions, ttl=ttl, lang=lang)
    card.icon = icon
    figures = {"temperature": temperature, "high": high, "low": low, "feels_like": feels_like,
               "unit": unit, "wind": wind, "humidity": humidity, "precipitation": precipitation}
    card.figures = {key: _figure(value) for key, value in figures.items()
                    if value is not None and value != ""}
    card.items = list(days or [])
    if len(card.items) > ITEM_LIMIT:
        raise CardError(f"a weather card has at most {ITEM_LIMIT} days")
    if not card.figures and not card.body and not card.items:
        raise CardError("a weather card needs figures, a condition or days")
    return card


def media(image: bytes, mime: str, *, title: str = "", body: str = "", identifier: str = "",
          actions: Iterable[Action] | None = None, ttl: float | None | bool = True,
          lang: str = "") -> Card:
    """A picture, embedded: PNG, JPEG or WebP under 512 kB. A path or a URL
    is never sent; read the file and pass its bytes."""
    card = _common(Card("media"), identifier=identifier, title=title, subtitle="", body=body,
                   actions=actions, ttl=ttl, lang=lang)
    card.image = _image(image, mime)
    return card


def _image(image: Any, mime: Any) -> tuple[bytes, str]:
    """The bytes and type of a picture a screen can show, or why not."""
    if mime not in IMAGE_TYPES:
        raise CardError(f"image type {mime!r} is not one of {', '.join(IMAGE_TYPES)}")
    if not isinstance(image, bytes | bytearray) or not image:
        raise CardError("an image is bytes")
    if len(image) > MAX_IMAGE_BYTES:
        raise CardError(f"an image is at most {MAX_IMAGE_BYTES} bytes; resize it for a screen")
    return bytes(image), mime


def layout(layout: Layout, *, data: dict[str, Any] | None = None, title: str = "",
           subtitle: str = "", body: str = "", identifier: str = "",
           actions: Iterable[Action] | None = None, image: tuple[bytes, str] | None = None,
           ttl: float | None | bool = True, lang: str = "", fullscreen: bool = False) -> Card:
    """The skill's own layout, bound to `data`. `body` is what a screen that
    cannot draw the layout shows; by default the words that were said. The
    `actions` are the ids the layout's buttons may send. `fullscreen` gives
    the layout the whole screen, with no frame and no time along the top.
    The names of the visual cards (`chart`, `table`, ...) are best left to
    them: a screen may draw those from `data` by itself."""
    name = getattr(layout, "name", None)
    if isinstance(name, str) and name in _SHAPE_NAMES:
        LOG.warning("the layout name %r is a visual card's: a screen may read this card's data "
                    "as that shape; name the layout otherwise", name)
    card = _common(Card("layout"), identifier=identifier, title=title, subtitle=subtitle,
                   body=body, actions=actions, ttl=ttl, lang=lang)
    card.layout = layout
    card.fullscreen = bool(fullscreen)
    bound = dict(data or {})
    try:
        # Strict JSON: a NaN or an infinity is not a value the satellite's
        # reader accepts, so it is refused here rather than dropped there.
        encoded = json.dumps(bound, ensure_ascii=False, allow_nan=False)
    except (TypeError, ValueError) as error:
        raise CardError("layout data must be JSON: maps, lists, strings, finite numbers") from error
    if len(encoded.encode("utf-8")) > MAX_DATA_BYTES:
        raise CardError(f"layout data is at most {MAX_DATA_BYTES} bytes")
    card.data = json.loads(encoded)
    if image is not None:
        try:
            data_bytes, mime = image
        except (TypeError, ValueError) as error:
            raise CardError("a layout's image is (bytes, mime)") from error
        card.image = _image(data_bytes, mime)
    return card


@dataclass(frozen=True)
class Clear:
    """Clear what is shown: every card, or one skill's."""

    skill: str = ""

    def as_dict(self) -> dict[str, Any]:
        """The `meta["display"]` entry that takes cards down."""
        entry: dict[str, Any] = {"kind": "clear"}
        if self.skill:
            entry["skill"] = self.skill
        return entry


def clear(skill: str = "") -> Clear:
    """Attach to a reply to take the cards down (this skill's, with its id)."""
    return Clear(skill)


# -- what a screen takes ---------------------------------------------------------------
#
# The satellite's own reading of an entry (thalovant-voice `display.parse`), so that what
# it would drop is known here, where it can be said why.


def _blank(value: Any) -> bool:
    return value is None or (isinstance(value, str) and not value.strip())


def _plain_id(value: Any, what: str) -> None:
    if not isinstance(value, str) or not _ID.fullmatch(value):
        raise CardError(f"{what} {value!r} is not a plain id (letters, digits, . _ : -)")


def _words_of(entry: dict, key: str, what: str) -> str:
    value = entry.get(key)
    if value is not None and not isinstance(value, str):
        raise CardError(f"{what} is not text")
    return value or ""


def _vet_rows(rows: Any) -> bool:
    """Check the rows the satellite would read; True when there is one."""
    if rows is None:
        return False
    if not isinstance(rows, list):
        raise CardError("items are not a list")
    for row in rows[:ITEM_LIMIT]:
        if not isinstance(row, dict) or _blank(row.get("label")):
            raise CardError("an item has no label")
        for key in ("label", "value", "icon"):
            _words_of(row, key, f"an item {key}")
        if row.get("id") is not None:
            _plain_id(row["id"], "an item id")
    return bool(rows)


def _vet_actions(actions: Any) -> None:
    if actions is None:
        return
    if not isinstance(actions, list):
        raise CardError("actions are not a list")
    seen: set[str] = set()
    for one in actions[:ACTION_LIMIT]:
        if not isinstance(one, dict):
            raise CardError("an action is not made with display.action(id, label)")
        _plain_id(one.get("id"), "an action id")
        if one["id"] in seen:
            continue  # the satellite keeps the first
        seen.add(one["id"])
        if _blank(_words_of(one, "label", "an action label")):
            raise CardError("an action label is empty")


def _vet_figures(figures: Any) -> bool:
    """Check a weather card's figures; True when there is one."""
    if figures is None:
        return False
    if not isinstance(figures, dict):
        raise CardError("figures are not a dict")
    found = False
    for key in _FIGURE_KEYS:
        value = figures.get(key)
        if value is None:
            continue
        found = True
        if isinstance(value, bool) or not isinstance(value, str | int | float):
            raise CardError(f"figure {key} is not text or a number")
        if isinstance(value, str) and len(value) > FIGURE_LIMIT:
            raise CardError(f"figure {key} is longer than {FIGURE_LIMIT} characters and would "
                            "be cut")
    return found


def _vet_layout(layout: Any, data: Any) -> None:
    if not isinstance(layout, dict):
        raise CardError("a layout card needs a layout")
    name, text, digest = layout.get("name"), layout.get("rfw"), layout.get("sha256")
    if not isinstance(name, str) or not _LAYOUT_NAME.fullmatch(name):
        raise CardError(f"layout name {name!r} is not a plain name (a-z, digits, . _ -)")
    if text is None:
        if not isinstance(digest, str) or not _SHA256.fullmatch(digest):
            raise CardError("a layout needs its text or its sha256")
    else:
        if not isinstance(text, str) or not text.strip():
            raise CardError(f"layout {name!r} is empty")
        encoded = text.encode("utf-8")
        if len(encoded) > MAX_LAYOUT_BYTES:
            raise CardError(f"layout {name!r} is over {MAX_LAYOUT_BYTES} bytes")
        if digest is not None and digest != hashlib.sha256(encoded).hexdigest():
            raise CardError(f"layout {name!r} does not match its sha256")
    if data is not None:
        if not isinstance(data, dict):
            raise CardError("layout data is a dict")
        if len(json.dumps(data, ensure_ascii=False).encode("utf-8")) > MAX_DATA_BYTES:
            raise CardError(f"layout data is at most {MAX_DATA_BYTES} bytes")


def _vet_image(image: Any, mime: Any) -> None:
    _image(image, mime)  # the type, that it is bytes, and the size
    head = bytes(image[:12])
    if not (head.startswith(b"\x89PNG\r\n\x1a\n") if mime == "image/png"
            else head.startswith(b"\xff\xd8\xff") if mime == "image/jpeg"
            else head[:4] == b"RIFF" and head[8:12] == b"WEBP"):
        raise CardError(f"the image bytes are not {mime}")


def _vet(entry: dict) -> None:
    """Raise `CardError` for a `meta["display"]` entry that must not be sent.

    The picture's bytes are checked apart (`_vet_image`), before they are encoded.
    """
    try:
        # A lone surrogate or an object cannot go on the bus, and would take the words with
        # it; a NaN would too, for a client that reads strict JSON.
        # The picture's base64 is left out: it is ASCII, and long.
        image = entry.get("image")
        short = {**entry, "image": image.get("mime")} if isinstance(image, dict) else entry
        json.dumps(short, ensure_ascii=False, allow_nan=False).encode("utf-8")
    except (TypeError, ValueError, OverflowError, RecursionError) as error:
        raise CardError("the card holds something a message cannot carry") from error
    kind = entry.get("kind")
    if kind == "clear":
        return
    if kind not in KINDS:
        raise CardError(f"kind {kind!r} is not one a screen knows")
    if entry.get("id") is not None:
        _plain_id(entry["id"], "a card id")
    _words_of(entry, "title", "a title")
    _words_of(entry, "subtitle", "a subtitle")
    body = _words_of(entry, "body", "a body")
    ttl = entry.get("ttl")
    if ttl is not None and ttl is not False and (
            isinstance(ttl, bool) or not isinstance(ttl, int | float) or not ttl > 0):
        raise CardError("ttl is not a number of seconds")
    _vet_actions(entry.get("actions"))
    # A text card with blank words is sent: the satellite fills its body with what was said.
    if kind == "list":
        if not _vet_rows(entry.get("items")):
            raise CardError("a list card needs items")
    elif kind == "weather":
        _words_of(entry, "icon", "an icon")
        figures = _vet_figures(entry.get("figures"))
        rows = _vet_rows(entry.get("items"))
        if not figures and not rows and _blank(body):
            raise CardError("a weather card needs figures, a condition or days")
    elif kind == "media" and entry.get("image") is None:
        raise CardError("a media card needs an image")
    elif kind == "layout":
        _vet_layout(entry.get("layout"), entry.get("data"))


def warn_if_unfit(meta: Any) -> None:
    """Log why a screen would drop or change a `meta["display"]` entry written by hand.

    The speak path calls it. The entry is sent as it is: what the kit did not build it does not
    take off a reply, since another screen may read what the satellite would not. A card passed
    as `display=` or set with `showing` was checked when it was attached (`built`).
    """
    try:
        entry = meta.get("display") if isinstance(meta, dict) else None
        if entry is None or built(entry):
            return
        if not isinstance(entry, dict):
            raise CardError("it is not a dict; write it with card.as_dict(), or pass display=card")
        _vet(entry)
        if entry.get("kind") in ("media", "layout") and entry.get("image") is not None:
            _vet_sent_image(entry["image"])
        if entry.get("kind") == "layout" and entry["layout"].get("name") in _SHAPE_NAMES:
            # Named for a visual card's shape, so a screen may draw the data as that shape.
            from thalovant_skillkit import visuals

            flaw = getattr(visuals, "flaw", None)
            why = flaw(entry["layout"]["name"], entry.get("data")) if flaw is not None else ""
            if why:
                raise CardError(why)
    except Exception as error:  # noqa: BLE001 - this only warns, and never costs the words
        LOG.warning("meta['display'] written by hand is sent as it is, but a screen would likely "
                    "drop or change it: %s", error)


def _vet_sent_image(image: Any) -> None:
    """`_vet_image` for a picture already written into an entry."""
    if not isinstance(image, dict):
        raise CardError("an image is {'mime': ..., 'data': ...}")
    encoded = image.get("data")
    if not isinstance(encoded, str) or not encoded:
        raise CardError("the image carries no embedded bytes")
    if len(encoded) > MAX_IMAGE_BYTES * 4 // 3 + 4:
        raise CardError(f"an image is at most {MAX_IMAGE_BYTES} bytes; resize it for a screen")
    try:
        data = base64.b64decode(encoded, validate=True)
    except ValueError as error:
        raise CardError("the image bytes are not base64") from error
    _vet_image(data, image.get("mime") or image.get("type"))


# -- putting it on a reply ------------------------------------------------------------


def attach(meta: dict | None, card: Card | Clear | None) -> dict | None:
    """`meta` with the card in it; `meta` as given when there is no card.

    A card that must not be sent (`Card.check`), or that cannot be written out,
    is left off with a warning: this runs inside `speak`, where raising would
    lose the words.
    """
    if card is None:
        return meta
    try:
        check = getattr(card, "check", None)
        entry = check() if check is not None else card.as_dict()
    except Exception as error:  # noqa: BLE001 - a card never costs the words
        LOG.warning("a card was left off a reply: %s", error)
        return meta
    _attached.entry = entry
    return {**(meta or {}), "display": entry}


#: The entry `attach` last wrote on this thread. The speak path attaches and then looks.
_attached = threading.local()


def built(entry: Any) -> bool:
    """Whether `entry` is the very one `attach` has just written on this thread, and so was not
    written by hand."""
    return entry is not None and entry is getattr(_attached, "entry", None)


_pending = threading.local()


@contextlib.contextmanager
def showing(card: Card | Clear | None) -> Iterator[None]:
    """Attach `card` to every reply spoken inside the block, so a card rides
    on OVOS's own `speak_dialog` rendering path too."""
    previous = getattr(_pending, "card", None)
    _pending.card = card
    try:
        yield
    finally:
        _pending.card = previous


def pending() -> Card | Clear | None:
    """The card a `showing` block set, for the speak path to attach."""
    return getattr(_pending, "card", None)


# -- what comes back -------------------------------------------------------------------


@dataclass(frozen=True)
class Tap:
    """A tap on a card's action, as the satellite reports it.

    `card` and `action` are the client's to write. `peer` is the connection
    the tap came from, as the hub stamped it (empty when the report has none);
    the skill base fills it in from the message context.
    """

    card: str
    action: str
    skill: str
    at: float
    peer: str = field(default="", compare=False)


def tap(data: Any) -> Tap | None:
    """The report in a `thalovant.display.action` message, or None when it
    is not one this skill can believe."""
    if not isinstance(data, dict):
        return None
    card = data.get("card")
    act = data.get("action")
    if (not isinstance(card, str) or not _ID.fullmatch(card)
            or not isinstance(act, str) or not _ID.fullmatch(act)):
        return None
    at = data.get("at")
    if isinstance(at, bool) or not isinstance(at, int | float):
        return None
    try:
        when = float(at)
    except OverflowError:
        return None
    if not math.isfinite(when):
        return None
    skill = data.get("skill")
    return Tap(card, act, skill if isinstance(skill, str) else "", when)


def __getattr__(name: str) -> Any:
    """The visual cards (`display.chart`, `display.stat`, ...) live in `visuals`,
    which builds on this module; they are found here, on first use."""
    from thalovant_skillkit import visuals

    if name in visuals.VISUALS or name == "series" or name == "ring":
        return getattr(visuals, name)
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")
