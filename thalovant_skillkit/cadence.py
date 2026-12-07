""""every day", "every week": which repetition a sentence asks for."""
from __future__ import annotations

from collections.abc import Iterable

from .text import fold
from .vocab import is_wordless, term_pattern


def repeat_cadence(utterance: str, aliases: Iterable[tuple[str, str]], lang: str) -> str:
    """The canonical name of the repetition `utterance` mentions, or "".

    `aliases` are `(canonical, alias)` pairs, from the skill's own table. An alias
    must stand as whole words, with no ending added: matched the way a vocabulary
    term is, "every week" also claimed "every weekday" and "every weekend", and a
    weekday alarm was stored as a weekly one. So a table lists each form it means,
    plurals included. The longest alias wins. Where words are written without
    spaces an alias may stand anywhere.
    """
    text = fold(utterance or "")
    anywhere = is_wordless(lang)
    pairs = [(canonical, folded) for canonical, alias in aliases if (folded := fold(alias).strip())]
    for canonical, alias in sorted(pairs, key=lambda pair: len(pair[1]), reverse=True):
        if (alias in text) if anywhere else term_pattern(alias, 0).search(text):
            return canonical
    return ""
