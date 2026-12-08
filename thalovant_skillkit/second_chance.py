"""A second chance for a phrase the intent engine did not match.

The intent files are closed lists: "show me my calendar" is known, "show me the
calendar please" is not. `Phrases` reduces a sentence to its content words, so
the two compare equal, and finds the authored phrase a sentence stands for.
Nothing is guessed: free talk has no authored phrase with the same content words,
so it matches nothing, and a sentence that says not to do something never does.

Which words carry no meaning is the skill's data, one `Lexicon` per language,
read from its own locale files:

    {"function_words": ["the", "a"], "polite": ["please"],
     "openers": ["hey", "ok"], "negations": ["not", "no"]}

The reading is for languages written in the Latin alphabet: a sentence with a
letter or digit of another script in it is not read at all, and matches nothing,
so a word of another language ("\u043d\u0435", "\u4e0d\u8981") cannot hide a
"don't" from the negation check. Letters with
no accent to take off are written as their base letter (Turkish "\u0131", Danish
"\u00f8", Polish "\u0142"), so "KAPI" and "kap\u0131" read alike. A sentence of more
than `MAX_CHARS` characters is no command, and matches nothing.
"""
from __future__ import annotations

import re
import unicodedata
from collections.abc import Iterable, Mapping
from dataclasses import dataclass

MAX_WORDS = 14
#: Longer than this is no command; reading it would cost more than it is worth.
MAX_CHARS = 1000

#: Latin letters NFKD does not take apart, as their base letters.
_BASE = str.maketrans({"\u0131": "i", "\u00f8": "o", "\u0142": "l", "\u0111": "d",
                       "\u00f0": "d", "\u0127": "h", "\u0167": "t", "\u00fe": "th",
                       "\u0153": "oe", "\u00e6": "ae", "\u0138": "k", "\u014b": "ng",
                       "\u02bc": "'"})  # the apostrophe some keyboards type, a letter


def _fold(text: str) -> str:
    """The words of `text` in plain lower-case Latin letters, or "" when it holds a
    letter or digit of another script."""
    text = unicodedata.normalize("NFKD", str(text).casefold())
    text = "".join(char for char in text if not unicodedata.combining(char)).translate(_BASE)
    if any(char.isalnum() and not ("a" <= char <= "z" or "0" <= char <= "9") for char in text):
        return ""
    return " ".join(re.sub(r"[^a-z0-9]+", " ", text).split())


def _folded(words: Iterable[str]) -> tuple[str, ...]:
    if isinstance(words, str):
        raise TypeError("a word list is a list, not one string")
    return tuple(folded for word in words if (folded := _fold(word)))


@dataclass(frozen=True)
class Lexicon:
    """The words of one language that do not change what a command asks.

    `openers` are taken off the front only, `polite` off either end, in the order
    given; `function_words` are single words, dropped wherever they are; a sentence
    holding a `negations` entry (one word or several in a row) matches nothing.
    """

    function_words: frozenset[str]
    polite: tuple[str, ...]
    openers: tuple[str, ...]
    negations: frozenset[str]

    @classmethod
    def from_mapping(cls, data: Mapping[str, Iterable[str]]) -> Lexicon:
        """From a locale file's contents. All four lists must be there: one left
        out by mistake would be, for `negations`, a command run for "don't"."""
        return cls(
            frozenset(_folded(data["function_words"])),
            _folded(data["polite"]),
            _folded(data["openers"]),
            frozenset(_folded(data["negations"])),
        )


class Phrases:
    """Authored phrases by their content words, one set per language.

    `lexicons` is keyed by language ("en", "fr"); a locale uses its language's.
    `default` is the key used for a language with none; without it such a
    language matches nothing.
    """

    def __init__(self, lexicons: Mapping[str, Lexicon], *, default: str | None = None,
                 max_words: int | None = MAX_WORDS) -> None:
        self._lexicons = {key.casefold(): lexicon for key, lexicon in lexicons.items()}
        if default is not None and default.casefold() not in self._lexicons:
            raise ValueError(f"no lexicon for the default language {default!r}")
        self._default = default.casefold() if default else None
        if max_words is None:
            max_words = MAX_WORDS
        if isinstance(max_words, bool) or not isinstance(max_words, int) or max_words < 1:
            raise ValueError("max_words is a whole number of words, 1 or more")
        self.max_words = max_words
        self._known: dict[str, dict[str, tuple[str, str]]] = {key: {} for key in self._lexicons}
        self._clashes: dict[str, set[str]] = {key: set() for key in self._lexicons}

    def language(self, lang: str | None) -> str | None:
        """The lexicon key a locale is read with, or None."""
        primary = str(lang or "").replace("_", "-").split("-")[0].casefold()
        return primary if primary in self._lexicons else self._default

    def canonical(self, text: str, lang: str | None, wake_words: Iterable[str] = ()) -> str:
        """The content words of `text`, in order, or "" when there are none."""
        key = self.language(lang)
        if key is None or len(str(text)) > MAX_CHARS:
            return ""
        lexicon = self._lexicons[key]
        folded = _fold(text)
        for word in wake_words:
            word = _fold(word)
            if word and (folded == word or folded.startswith(word + " ")):
                folded = folded[len(word):].strip()
        changed = True
        while changed and folded:
            changed = False
            for opener in lexicon.openers:
                if folded.startswith(opener + " "):
                    folded, changed = folded[len(opener) + 1:], True
            for polite in lexicon.polite:
                if folded.startswith(polite + " "):
                    folded, changed = folded[len(polite) + 1:], True
                if folded.endswith(" " + polite):
                    folded, changed = folded[: -len(polite) - 1], True
        return " ".join(word for word in folded.split() if word not in lexicon.function_words)

    def negated(self, text: str, lang: str | None) -> bool:
        """Whether the sentence says not to do something."""
        key = self.language(lang)
        if key is None or len(str(text)) > MAX_CHARS:
            return False  # and no command either: `canonical` reads nothing so long
        said = f" {_fold(text)} "
        return any(f" {negation} " in said for negation in self._lexicons[key].negations)

    def add(self, name: str, lang: str | None, phrases: Iterable[str]) -> None:
        """Register one command's phrases. A form two commands share belongs to
        neither; a phrase with a slot or a "don't" is never guessed."""
        if isinstance(phrases, (str, bytes)):  # "open" would add "o", "p", "e" and "n"
            raise TypeError("phrases is a list of phrases, not one string")
        key = self.language(lang)
        if key is None:
            return
        for phrase in phrases:
            if "{" in phrase or self.negated(phrase, lang):
                continue
            form = self.canonical(phrase, lang)
            if not form or len(form.split()) > self.max_words:
                continue
            known = self._known[key].get(form)
            if known is not None and known[0] != name:
                self._clashes[key].add(form)
            elif known is None:
                self._known[key][form] = (name, phrase)

    def add_all(self, lang: str | None, commands: Mapping[str, Iterable[str]]) -> None:
        for name, phrases in commands.items():
            self.add(name, lang, phrases)

    def match(self, text: str, lang: str | None,
              wake_words: Iterable[str] = ()) -> tuple[str, str] | None:
        """`(command, authored phrase)` for a sentence that is an authored phrase
        said another way, or None."""
        key = self.language(lang)
        if key is None or self.negated(text, lang):
            return None
        form = self.canonical(text, lang, wake_words)
        if not form or form in self._clashes[key] or len(form.split()) > self.max_words:
            return None
        return self._known[key].get(form)

    def clashes(self, lang: str | None) -> set[str]:
        """Forms two commands share, for a test to keep empty or reviewed."""
        key = self.language(lang)
        return set(self._clashes[key]) if key is not None else set()
