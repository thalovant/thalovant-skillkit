"""Two things every skill that shows a card does around `display`."""
from __future__ import annotations

import re
import unicodedata
from collections.abc import Callable
from typing import Any

from ovos_utils.log import LOG

#: Direction controls: one left in a field turns the rest of the card around ("\u202e").
_DIRECTION = re.compile("[\u061c\u200e\u200f\u202a-\u202e\u2066-\u2069]")
#: What joins the characters on either side of it into one: a cut falls before the whole.
_JOINERS = frozenset("\u200c\u200d")


def _extends(char: str) -> bool:
    """Whether `char` belongs to the character before it: a variation selector, a skin
    tone, a tag of a flag, a combining mark (an accent, a keycap, a vowel sign), or the
    vowel or final consonant of a Hangul syllable written in jamo."""
    code = ord(char)
    return (0xFE00 <= code <= 0xFE0F or 0xE0100 <= code <= 0xE01EF
            or 0x1F3FB <= code <= 0x1F3FF or 0xE0020 <= code <= 0xE007F
            or 0x1160 <= code <= 0x11FF or 0xD7B0 <= code <= 0xD7FF
            or unicodedata.category(char).startswith("M"))


def _joins_next(char: str) -> bool:
    """Whether `char` makes one character with the one after it: a joiner, or a virama
    (a dead consonant, as in "\u0915\u094d\u0937"). A Hangul syllable written in jamo is
    kept whole by `_extends`: its vowel and final consonant belong to the first."""
    return char in _JOINERS or unicodedata.combining(char) == 9


def _regional(char: str) -> bool:
    return 0x1F1E6 <= ord(char) <= 0x1F1FF


def _whole_characters(text: str, at: int) -> int:
    """`at`, or earlier, so that `text[:at]` ends with a whole character as a reader sees
    it: a letter with its accents, an emoji with its skin tone and every emoji joined to
    it, a consonant cluster, a Hangul syllable, a whole flag."""
    while True:
        was = at
        while 0 < at < len(text) and (_extends(text[at]) or text[at] in _JOINERS):
            at -= 1
        while at > 0 and _joins_next(text[at - 1]):
            at -= 1
        if at == was:
            break
    run = at
    while run > 0 and _regional(text[run - 1]):
        run -= 1
    if (at - run) % 2:  # a flag is two letters, counted from the first
        at -= 1
    return at


def clip(value: object, limit: int) -> str:
    """`value` as one line of at most `limit` characters, for a card field.

    `display`'s builders refuse a text over its limit (`display.TITLE_LIMIT` and
    the others) instead of cutting it. A cut ends with an ellipsis, at a word when
    that keeps most of the room. Otherwise it falls between two characters as a
    reader sees them, judged by the code points: not inside a flag, a sequence of
    emoji joined by U+200D, a letter and its accents, a consonant cluster written with
    a virama, or a Hangul syllable written in jamo. Direction controls are left out.
    """
    if value is None or limit <= 0:
        return ""
    text = " ".join(_DIRECTION.sub("", str(value)).split())
    if len(text) <= limit:
        return text
    at = limit - 1
    space = text.rfind(" ", 0, at)
    head = text[:space] if space >= at * 0.6 else text[:_whole_characters(text, at)]
    return head.rstrip(" ,;:.-") + "…"


def try_card(build: Callable[..., Any], *args: Any, **kwargs: Any) -> Any:
    """`build(*args, **kwargs)`, or None if it raises.

    A card is extra: one that cannot be built (a long string, a missing layout,
    an icon the screen does not have) must never cost the words that go with it.
    """
    try:
        return build(*args, **kwargs)
    except Exception as error:  # noqa: BLE001 - the words are the answer
        LOG.warning("card not built by %s: %s", getattr(build, "__name__", "builder"), error)
        return None
