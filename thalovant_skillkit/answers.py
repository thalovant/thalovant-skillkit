"""What a spoken answer means: yes, no, a control word, one of the choices.

The words are in `answer_words/<lang>/words.json`, copied from the vocabulary
Pop Quiz and Twenty Questions reviewed (`scripts/import-answer-words.py`). A
language those skills do not have has no words, and every function here then
reads nothing rather than English.

Reading is strict: an answer has to be the whole utterance, give or take "I
think it's" and "please", so "set a timer for five minutes" is no answer.
`near_miss` is the one loose reading, for asking again once.
"""
from __future__ import annotations

import json
import re
from collections.abc import Iterable, Sequence
from functools import lru_cache
from pathlib import Path

from .locale import SkillResources
from .text import fold_words
from .vocab import contains_term, is_wordless

#: The replies `reply_kind` can name, in the order they are tried.
KINDS = ("stop", "repeat", "skip", "dont_know", "yes", "no")
#: Letters and ordinals exist for this many choices.
SPOKEN_CHOICES = 4

#: Answer-text matching, as Pop Quiz had it: how close a misheard choice must be,
#: and by how much it must beat the next one.
FUZZY_ACCEPT = 0.85
FUZZY_MARGIN = 0.1
#: The shortest fragment of a choice ("Nolan") accepted as naming it.
MIN_FRAGMENT = 4
#: How much longer than a choice an utterance naming it may be ("was it X").
CONTAINED_SLACK = 16

#: How alike an utterance and a choice must be to be asked again: after a wake
#: word, and in the window the device left open for an answer.
NEAR = 0.72
#: 0.65: "call mom" scores 0.60 against "Call of Duty" and "tv off" 0.63 against
#: "The Office", while "incepshun" scores 0.67 against "Inception".
NEAR_ANSWERING = 0.65
#: An utterance this many words longer than the longest choice is not a misheard one.
NEAR_EXTRA_WORDS = 2
#: The same, in characters, where words are written without spaces.
NEAR_EXTRA_CHARS = 4

_RESOURCES = SkillResources(Path(__file__).parent / "answer_words")

#: A Roman numeral of two letters or more, as in "Rocky II". One letter alone
#: ("Malcolm X", "a") is left as a word.
_ROMAN = re.compile(r"^(?=[ivxlc]{2,}$)c{0,3}(xc|xl|l?x{0,3})(ix|iv|v?i{0,3})$")
_ROMAN_VALUES = {"i": 1, "v": 5, "x": 10, "l": 50, "c": 100}


# -- the words -----------------------------------------------------------------

def languages() -> tuple[str, ...]:
    """The locales that have words."""
    return _RESOURCES.available_langs()


@lru_cache(maxsize=256)
def _table(lang: str) -> dict:
    """The words of the closest locale of `lang`'s own language, or {}."""
    matching = _RESOURCES.matching_langs(lang)
    if not matching:
        return {}
    path = _RESOURCES.root / matching[0] / "words.json"
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


def words(kind: str, lang: str) -> tuple[str, ...]:
    """The lines for `kind`, as written; () when this language has none.

    `kind` is one of `KINDS`, or `letter_1`..`letter_4`, `choice_1`..`choice_4`,
    `prefix`, `suffix`, `filler`, `not_an_answer`.
    """
    return tuple(_table(lang).get(kind) or ())


def phrase(kind: str, lang: str) -> str | None:
    """The first line for `kind`: what to tell a device it is likely to hear."""
    lines = words(kind, lang)
    return lines[0] if lines else None


def _variants(line: str) -> set[tuple[str, ...]]:
    # A recogniser writes "don't" or "dont"; `fold_words` turns the apostrophe
    # into a space, so the line is also kept with it dropped.
    forms = {fold_words(line), fold_words(line.replace("'", "").replace("’", ""))}
    return {tuple(form.split()) for form in forms if form}


@lru_cache(maxsize=1024)
def _phrases(lang: str, kind: str) -> tuple[tuple[str, ...], ...]:
    phrases: set[tuple[str, ...]] = set()
    for line in words(kind, lang):
        phrases |= _variants(line)
    if is_wordless(lang):
        phrases = {("".join(phrase),) for phrase in phrases}
    return tuple(sorted(phrases, key=lambda p: (len(p), len("".join(p))), reverse=True))


def _tokens(text: str, lang: str) -> tuple[str, ...]:
    folded = fold_words(text or "")
    if is_wordless(lang):
        folded = folded.replace(" ", "")
        return (folded,) if folded else ()
    return tuple(folded.split())


def _readings(tokens: tuple[str, ...], lang: str, prefix_kind: str = "prefix",
              suffix_kind: str = "suffix") -> set[tuple[str, ...]]:
    """Every way of taking "I think it's", "the", "please"... off the utterance."""
    wordless = is_wordless(lang)
    seen = {tokens} if tokens else set()
    frontier = set(seen)
    prefixes, suffixes = _phrases(lang, prefix_kind), _phrases(lang, suffix_kind)
    for _ in range(4):
        found = set()
        for state in frontier:
            if wordless:
                (chars,) = state
                found |= {(chars[len(p):],) for (p,) in prefixes
                          if len(p) < len(chars) and chars.startswith(p)}
                found |= {(chars[:-len(p)],) for (p,) in suffixes
                          if len(p) < len(chars) and chars.endswith(p)}
            else:
                found |= {state[len(p):] for p in prefixes
                          if len(p) < len(state) and state[:len(p)] == p}
                found |= {state[:-len(p)] for p in suffixes
                          if len(p) < len(state) and state[-len(p):] == p}
        frontier = found - seen
        seen |= found
        if not frontier or len(seen) > 256:
            break
    return seen


def _strip(tokens: tuple[str, ...], lang: str) -> tuple[str, ...]:
    """The utterance without what surrounds an answer, longest wording first."""
    wordless = is_wordless(lang)
    prefixes, suffixes = _phrases(lang, "prefix"), _phrases(lang, "suffix")
    if wordless:
        text = "".join(tokens)
        for _ in range(4):
            before = text
            for (p,) in prefixes:
                if len(p) < len(text) and text.startswith(p):
                    text = text[len(p):]
                    break
            for (p,) in suffixes:
                if len(p) < len(text) and text.endswith(p):
                    text = text[:-len(p)]
                    break
            if text == before:
                break
        return (text,) if text else ()
    for _ in range(4):
        before = tokens
        for p in prefixes:
            if len(p) < len(tokens) and tokens[:len(p)] == p:
                tokens = tokens[len(p):]
                break
        for p in suffixes:
            if len(p) < len(tokens) and tokens[-len(p):] == p:
                tokens = tokens[:-len(p)]
                break
        if tokens == before:
            break
    return tokens


def _is_any(readings: set[tuple[str, ...]], lang: str, kind: str) -> bool:
    phrases = set(_phrases(lang, kind))
    return any(reading in phrases for reading in readings)


# -- yes, no, repeat, stop, skip, don't know -----------------------------------

def reply_kind(utterance: str, lang: str, kinds: Iterable[str] = KINDS) -> str | None:
    """Which of `kinds` the whole utterance says, or None.

    Pass only the kinds that mean something to the question asked: a quiz has no
    use for "yes", and "next" is a skip only where something can be skipped.
    "stop the music" is none of them.
    """
    tokens = _tokens(utterance, lang)
    if not tokens:
        return None
    wanted = [kind for kind in KINDS if kind in set(kinds)]
    # The words as they were said come before any reading with words taken off:
    # a yes must not lose a word and become "repeat".
    for kind in wanted:
        if _is_any({tokens}, lang, kind):
            return kind
    usual = _readings(tokens, lang)
    # "um, yes please": hesitations before, courtesies after. The prefixes of a
    # quiz answer ("is it", "definitely") are words of a yes or a no themselves.
    plain = _readings(tokens, lang, "filler", "suffix")
    for kind in wanted:
        if _is_any(plain if kind in ("yes", "no") else usual, lang, kind):
            return kind
    return None


def yes_no(utterance: str, lang: str) -> bool | None:
    """True for yes, False for no, None for anything else."""
    kind = reply_kind(utterance, lang, ("yes", "no"))
    return None if kind is None else kind == "yes"


# -- one of the choices --------------------------------------------------------

def _number(text: str, lang: str) -> int | None:
    try:
        from ovos_number_parser import extract_number

        value = extract_number(text, lang=lang)
    except Exception:  # noqa: BLE001 - not a number, then
        return None
    if isinstance(value, bool) or not isinstance(value, (int, float)) or not value:
        return None
    return int(value) if float(value).is_integer() else None


def _roman(word: str) -> int | None:
    if not _ROMAN.match(word):
        return None
    total = 0
    for letter, following in zip(word, (*word[1:], ""), strict=True):
        value = _ROMAN_VALUES[letter]
        total += -value if following and _ROMAN_VALUES[following] > value else value
    return total


def _numeric(text: str, lang: str) -> str:
    """Folded, numbers as digits: "toy story two" and "Toy Story II" read alike."""
    folded = fold_words(text or "")
    try:
        from ovos_number_parser import numbers_to_digits

        folded = fold_words(numbers_to_digits(folded, lang=lang) or folded)
    except Exception:  # noqa: BLE001 - the words are still there
        pass
    return " ".join(str(_roman(word) or word) for word in folded.split())


def _forms(choices: Sequence[object], lang: str) -> list[tuple[int, set[str]]]:
    candidates = []
    for index, choice in enumerate(choices):
        written = (choice,) if isinstance(choice, str) else tuple(choice)
        forms = {form for text in written for form in (fold_words(text), _numeric(text, lang))}
        candidates.append((index, {form for form in forms if form}))
    return candidates


def _said(tokens: tuple[str, ...], lang: str) -> set[str]:
    stripped = " ".join(_strip(tokens, lang))
    whole = " ".join(tokens)
    forms = {fold_words(stripped), fold_words(whole),
             _numeric(stripped, lang), _numeric(whole, lang)}
    return {form for form in forms if form}


def _ratio(one: str, other: str) -> float:
    from ovos_utils.parse import fuzzy_match

    return float(fuzzy_match(one, other))


def _fragments(said: set[str], candidates: list[tuple[int, set[str]]]) -> set[int]:
    """Choices that part of the utterance names, or that sit inside a short one."""
    hits = set()
    for index, forms in candidates:
        others = [f" {form} " for other, other_forms in candidates if other != index
                  for form in other_forms]
        for form in forms:
            padded = f" {form} "
            # A choice that is part of another one (Alien, Alien 3) is never
            # found inside a longer sentence: "alien four" names neither.
            inside_another = any(padded in other for other in others)
            for text in said:
                if len(text) >= MIN_FRAGMENT and f" {text} " in padded:
                    hits.add(index)
                elif (len(form) >= MIN_FRAGMENT and not inside_another
                      and padded in f" {text} " and len(text) <= len(form) + CONTAINED_SLACK):
                    hits.add(index)
    return hits


def _text_match(said: set[str], candidates: list[tuple[int, set[str]]]) -> int | None:
    # Exactly one choice, as written or with its numbers as digits.
    exact = {index for index, forms in candidates if forms & said}
    if exact:
        return exact.pop() if len(exact) == 1 else None
    # The choice itself, or close enough for a misheard word.
    scores = sorted(((max((_ratio(text, form) for text in said for form in forms), default=0.0),
                      index) for index, forms in candidates), reverse=True)
    if scores and scores[0][0] >= FUZZY_ACCEPT and (
            len(scores) == 1 or scores[0][0] - scores[1][0] >= FUZZY_MARGIN):
        return scores[0][1]
    hits = _fragments(said, candidates)
    return hits.pop() if len(hits) == 1 else None


def choice_index(utterance: str, choices: Sequence[object], lang: str, *,
                 years: bool = False) -> int | None:
    """Which of `choices` the player named, from 0, or None if this is no answer.

    A letter ("B"), an ordinal or number ("the second one") or a choice's text
    must be the whole of what was said, give or take "I think it's" and
    "please". Letters and ordinals reach four choices; "the last one" only
    counts when there are exactly four, because the reviewed words say it of
    the fourth.

    A choice is a string, or several ways of saying it
    (`("1999", "nineteen ninety-nine")`). With `years=True`, choices that are
    years are also found by the number heard in the utterance.
    """
    if not choices:
        return None
    whole = _tokens(utterance, lang)
    stripped = _strip(whole, lang)
    if not stripped:
        return None
    readings = _readings(whole, lang)
    count = len(choices)
    for index in range(min(count, SPOKEN_CHOICES)):
        if _is_any(readings, lang, f"letter_{index + 1}"):
            return index
        if index == SPOKEN_CHOICES - 1 and count != SPOKEN_CHOICES:
            continue
        if _is_any(readings, lang, f"choice_{index + 1}"):
            return index
    if years:
        number = _number(" ".join(stripped), lang)
        if number is not None:
            for index, choice in enumerate(choices):
                written = (choice,) if isinstance(choice, str) else tuple(choice)
                if str(number) in (text.strip() for text in written):
                    return index
    return _text_match(_said(whole, lang), _forms(choices, lang))


# -- probably an answer, misheard ----------------------------------------------

def _asks_for_something_else(utterance: str, lang: str, candidates: set[str]) -> bool:
    """Whether the utterance holds the words of a request to another skill that
    no expected answer holds."""
    folded = fold_words(utterance or "")
    wordless = is_wordless(lang)
    if wordless:
        folded = folded.replace(" ", "")
        candidates = {candidate.replace(" ", "") for candidate in candidates}
    for line in words("not_an_answer", lang):
        term = fold_words(line)
        if wordless:
            term = term.replace(" ", "")
        if not term:
            continue
        said = term in folded if wordless else contains_term(folded, term, lang)
        if said and not any(
                term in candidate if wordless else f" {term} " in f" {candidate} "
                for candidate in candidates):
            return True
    return False


def _alike(said: str, form: str, threshold: float) -> bool:
    """Whether `said` reads like `form`.

    A short first word they share ("the", "le", "la") says nothing about the
    rest: what follows it is compared, and must be as alike as after a wake
    word. "the heating" is not "The Wire". A longer one counts: "james
    camembert" is "James Cameron".
    """
    one, other = said.split(), form.split()
    if len(one) > 1 and len(other) > 1 and one[0] == other[0] and len(one[0]) <= 3:
        return _ratio(" ".join(one[1:]), " ".join(other[1:])) >= NEAR
    return _ratio(said, form) >= threshold


def near_miss(utterance: str, lang: str, choices: Sequence[object] = (), *,
              phrases: Iterable[str] = (), answering: bool = False) -> bool:
    """Whether this was probably an answer, misheard or ambiguous.

    True when it reads like one of `choices` or `phrases` without being it, or
    names part of more than one choice. False for a clear answer or control
    (those are `choice_index` and `reply_kind`'s), for anything long, for
    anything holding the words of another skill's request ("set a timer",
    "turn on the lights"), and in a language without words.

    `answering` (`ask.answering(message)`) lowers how alike it must be, and
    changes nothing else: the client writes it.

    This is a guess. Use it to ask again once, never to act or to allow.
    """
    if not words("not_an_answer", lang):
        return False
    tokens = _tokens(utterance, lang)
    if not tokens:
        return False
    if reply_kind(utterance, lang) is not None:
        return False
    if choices and choice_index(utterance, choices, lang) is not None:
        return False
    candidates = _forms(choices, lang)
    candidates += [(len(choices) + n, forms)
                   for n, (_, forms) in enumerate(_forms(tuple(phrases), lang))]
    everything = {form for _, forms in candidates for form in forms}
    if not everything or _asks_for_something_else(utterance, lang, everything):
        return False
    stripped = " ".join(_strip(tokens, lang))
    if is_wordless(lang):
        longest = max(len(form.replace(" ", "")) for form in everything)
        if len(stripped) > longest + NEAR_EXTRA_CHARS:
            return False
        everything_said = {stripped}
        everything = {form.replace(" ", "") for form in everything}
        candidates = [(index, {form.replace(" ", "") for form in forms})
                      for index, forms in candidates]
    else:
        longest = max(len(form.split()) for form in everything)
        if len(stripped.split()) > longest + NEAR_EXTRA_WORDS:
            return False
        # Whole too, as an exact answer is read: "le" taken off "le parain du"
        # would be held against "Le Parrain".
        whole = " ".join(tokens)
        everything_said = {fold_words(stripped), _numeric(stripped, lang),
                           fold_words(whole), _numeric(whole, lang)}
    said = {text for text in everything_said if len(text) >= MIN_FRAGMENT}
    if not said:
        return False
    if len(_fragments(said, candidates[:len(choices)])) > 1:
        return True
    threshold = NEAR_ANSWERING if answering else NEAR
    return any(_alike(text, form, threshold)
               for text in said for form in everything if len(form) >= MIN_FRAGMENT)
