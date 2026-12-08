"""Case folding that keeps the letters a language reads, for the shared helpers.

`str.casefold` folds "I" to "i" and "İ" to "i" plus a combining dot. In Turkish and
Azerbaijani "I" is the capital of "ı" and "İ" the capital of "i", so "IŞIĞINI" has to
fold to "ışığını" and "ALTI" to "altı" ("six"), or a number parser or a skill's own
line never sees the word it knows. Accents are kept: a number parser reads "três" and
"fünf", not "tres" and "funf".
"""
from __future__ import annotations

import unicodedata

#: Languages whose dotted and dotless i are two letters.
DOTTED_I = frozenset({"tr", "az"})


def casefold(text: str, lang: str | None = None) -> str:
    """`text` in NFC, case-folded for `lang`. "ß" still becomes "ss"."""
    text = unicodedata.normalize("NFC", text)
    if (lang or "").replace("_", "-").split("-")[0].lower() in DOTTED_I:
        text = text.replace("I", "\u0131").replace("\u0130", "i")
    # Elsewhere "İ" folds to "i" and a combining dot, which a lowercase "istanbul" never has.
    return text.casefold().replace("i\u0307", "i")
