"""A number somebody said, and the language tag the parsers want."""
from __future__ import annotations

import math
from typing import Any

from ._casing import casefold
from .message import standardize

#: More digits than this is no count anybody says: a 4000-digit "number" is refused,
#: not parsed. Every whole number below 10**18 is still read.
MAX_DIGITS = 18


def parser_lang(lang: str | None, resources: Any = None) -> str:
    """The tag to hand `ovos-number-parser` and `ovos-date-parser`.

    With the skill's `SkillResources`, the locale the skill answers `lang` from,
    so the words and the parser are the same language; without, `lang` itself.
    Lower case either way.
    """
    chosen = resources.lang(lang) if resources is not None else standardize(lang)
    return str(chosen).lower()


def spoken_int(value: object, lang: str | None, *, resources: Any = None) -> int | None:
    """The whole number in `value` ("7", "seven", "vingt et un", "três"), or None.

    Accents are kept, because the parser reads "fünf" and "dziewięć", not "funf".
    What is not a whole number ("half", "3/4", "2.5") is None, and so is one of more
    than `MAX_DIGITS` digits. None is also the answer for a language the parser does
    not read, so a skill with its own table of small numbers looks there next. Zero
    is a number: test `is None`.
    """
    if not isinstance(value, str):
        return None
    tag = parser_lang(lang, resources)
    said = casefold(value, tag).strip()
    if not said:
        return None
    if said.isdecimal():  # digits of any script: "7", "٧"
        return int(said) if len(said) <= MAX_DIGITS else None
    return _parsed(said, tag)


def _parsed(said: str, tag: str) -> int | None:
    if len(said) > 400:  # a sentence, not a number; and the parser's cost grows with it
        return None
    try:
        from ovos_number_parser import extract_number

        number = extract_number(said, tag)
    except (KeyError, NotImplementedError, OSError, OverflowError, TypeError, ValueError):
        return None
    if isinstance(number, bool) or not isinstance(number, (int, float)):
        return None
    if isinstance(number, float) and not (math.isfinite(number) and number.is_integer()):
        return None
    whole = int(number)
    return whole if abs(whole) < 10 ** MAX_DIGITS else None
