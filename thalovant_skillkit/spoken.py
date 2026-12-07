"""A number somebody said, and the language tag the parsers want."""
from __future__ import annotations

from typing import Any

from .message import standardize
from .text import fold


def parser_lang(lang: str | None, resources: Any = None) -> str:
    """The tag to hand `ovos-number-parser` and `ovos-date-parser`.

    With the skill's `SkillResources`, the locale the skill answers `lang` from,
    so the words and the parser are the same language; without, `lang` itself.
    Lower case either way.
    """
    chosen = resources.lang(lang) if resources is not None else standardize(lang)
    return str(chosen).lower()


def spoken_int(value: object, lang: str | None, *, resources: Any = None) -> int | None:
    """The whole number in `value` ("7", "seven", "vingt et un"), or None.

    A fraction is cut to its whole part. None is also the answer for a language
    the parser does not read, so a skill with its own table of small numbers
    looks there next. Zero is a number: test `is None`.
    """
    if not isinstance(value, str):
        return None
    said = fold(value).strip()
    if not said:
        return None
    try:
        if said.isdigit():
            return int(said)
        from ovos_number_parser import extract_number

        number = extract_number(said, parser_lang(lang, resources))
        if isinstance(number, (int, float)) and not isinstance(number, bool):
            return int(number)
    except (KeyError, NotImplementedError, OSError, OverflowError, TypeError, ValueError):
        return None
    return None
