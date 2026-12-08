""""every day", "every week": which repetition a sentence asks for."""
from __future__ import annotations

from collections.abc import Iterable

from ._casing import casefold
from .text import fold_spaces
from .vocab import is_wordless, term_pattern


def _folded(text: str, lang: str) -> str:
    """Case-folded as `lang` writes capitals ("HAFTALIK" is "haftal\u0131k"), accents off,
    hyphens and runs of spaces as one space."""
    return fold_spaces(casefold(text or "", lang))


def repeat_cadence(utterance: str, aliases: Iterable[tuple[str, str]], lang: str) -> str:
    """The canonical name of the repetition `utterance` mentions, or "".

    `aliases` are `(canonical, alias)` pairs, from the skill's own table. An alias
    must stand as whole words, with no ending added: matched the way a vocabulary
    term is, "every week" also claimed "every weekday" and "every weekend", and a
    weekday alarm was stored as a weekly one. So a table lists each form it means,
    plurals included.

    The longest alias wins, and a shorter one is not read inside it. Where words
    are written without spaces, an alias may stand anywhere, and only the table
    can say where a word ends: 毎日 ("every day") is inside 毎日曜日 ("every
    Sunday"), so a Japanese table lists 毎日曜日 too. A canonical name of "" marks
    such a longer word that is no repetition the skill knows.
    """
    text = _folded(utterance, lang)
    anywhere = is_wordless(lang)
    pairs = [(canonical, folded) for canonical, alias in aliases
             if (folded := _folded(alias, lang))]
    taken: list[tuple[int, int]] = []
    for canonical, alias in sorted(pairs, key=lambda pair: len(pair[1]), reverse=True):
        found = _spans(text, alias, anywhere)
        free = [span for span in found
                if not any(start <= span[0] and span[1] <= end for start, end in taken)]
        if free and canonical:
            return canonical
        taken += free
    return ""


def _spans(text: str, alias: str, anywhere: bool) -> list[tuple[int, int]]:
    if anywhere:
        spans, at = [], text.find(alias)
        while at >= 0:
            spans.append((at, at + len(alias)))
            at = text.find(alias, at + 1)
        return spans
    return [found.span() for found in term_pattern(alias, 0).finditer(text)]
