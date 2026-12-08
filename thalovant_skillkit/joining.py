""""milk, eggs and bread" in the language of the reply.

Five skills joined lists by hand; one knew the word for "and" in seven languages
and said "and" in all the others. The patterns here are CLDR's, through Babel.
"""
from __future__ import annotations

from collections.abc import Iterable
from typing import Literal

_STYLES = {"and": "standard", "or": "or"}


def list_text(items: Iterable[object], lang: str | None, *,
              style: Literal["and", "or"] = "and") -> str:
    """The items as one phrase, with the language's own "and" or "or".

    Empty items and None are left out. A language Babel does not know is joined
    with commas alone, which is understood everywhere; a word from another
    language is not. One string is a `TypeError`, not a list of its letters.
    """
    if isinstance(items, (str, bytes)):
        raise TypeError("items is a list of things to name, such as ['milk', 'eggs'], "
                        "not one string")
    pattern = _STYLES[style]  # a wrong style is a mistake in the code, and says so
    said = [text for item in items if item is not None and (text := str(item)).strip()]
    if len(said) < 2:
        return "".join(said)
    from babel.lists import format_list

    tag = str(lang or "en-US").replace("_", "-").split("-")
    for candidate in dict.fromkeys(("_".join(tag[:3]), "_".join(tag[:2]), tag[0].lower())):
        try:
            return format_list(said, style=pattern, locale=candidate)
        except Exception:  # noqa: BLE001 - an unknown or malformed tag: the next, shorter one
            continue
    return ", ".join(said)
