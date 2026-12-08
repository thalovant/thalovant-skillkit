"""What a spoken answer means: yes, no, a control word, one of the choices.

The words are in `answer_words/<lang>/words.json`, copied from the vocabulary
Pop Quiz and Twenty Questions reviewed (`scripts/import-answer-words.py`). A
language those skills do not have has no words, and every function here then
reads nothing rather than English.

Reading is strict: an answer has to be the whole utterance, give or take "I
think it's" and "please", so "set a timer for five minutes", "play Titanic" and
"not Titanic" are no answer. `near_miss` is the one loose reading, for asking
again once.
"""
from __future__ import annotations

import json
import re
from collections import Counter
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

#: A word in at least this share of a language's longer "no" lines (and in two of
#: them) is a word of refusal, as "not" and "pas" are.
_REFUSAL_SHARE = 0.25

#: Words that may surround a choice besides the reviewed ones (`prefix`, `suffix`):
#: an article, a yes, "the year", "I'd go with". Written for the kit, by language;
#: read only around a choice, never around a yes or a no. None refuses or asks.
_CHOICE_FRAMING: dict[str, tuple[tuple[str, ...], tuple[str, ...]]] = {
    "en": (("the", "yes", "yeah", "yep", "in", "in the year", "the year", "it was in",
            "the movie", "the film", "the show", "the song", "the book", "the band",
            "i'd go with", "i would go with", "let's go with", "let's say", "how about",
            "what about", "my guess is", "my guess would be", "i guess", "i'd guess",
            "it has to be", "it's got to be", "it's gotta be", "it must be", "has to be",
            "must be", "i'll take", "i'd pick", "i'll pick", "obviously", "of course"),
           ("yes", "yeah", "of course", "obviously", "definitely", "right", "isn't it",
            "is it", "surely", "i'd say", "i guess")),
    "fr": (("oui", "ouais", "en", "en l'an", "l'année", "le film", "la série", "la chanson",
            "le livre", "j'opte pour", "je vais dire", "je vais prendre", "va pour",
            "disons", "on va dire", "ça doit être", "c'est forcément", "à mon avis",
            "pour moi", "évidemment", "bien sûr"),
           ("oui", "ouais", "bien sûr", "évidemment", "forcément", "sûrement",
            "n'est-ce pas", "hein")),
    "de": (("ja", "der", "die", "das", "in", "im jahr", "der film", "das lied", "das buch",
            "ich würde", "ich gehe mit", "mein tipp ist", "es muss", "es muss sein",
            "natürlich"),
           ("ja", "natürlich", "sicher", "nicht wahr", "oder nicht")),
    "es": (("sí", "el", "la", "los", "las", "en", "en el año", "el año", "la película",
            "la canción", "el libro", "voy a decir", "tiene que ser", "debe ser", "claro"),
           ("sí", "claro", "por supuesto", "obviamente", "verdad", "seguro que sí")),
    "it": (("sì", "il", "lo", "la", "i", "gli", "le", "nel", "nell'anno", "l'anno",
            "il film", "la canzone", "il libro", "deve essere", "dev'essere", "ovviamente",
            "certo"),
           ("sì", "certo", "ovviamente", "vero", "sicuramente")),
    "pt": (("sim", "o", "a", "os", "as", "em", "no ano", "o ano", "o filme", "a música",
            "o livro", "vou com", "tem que ser", "tem de ser", "deve ser", "claro"),
           ("sim", "claro", "com certeza", "obviamente", "né", "certo")),
    "nl": (("ja", "de", "het", "in", "in het jaar", "het jaar", "de film", "het liedje",
            "het boek", "ik zou zeggen", "ik gok op", "het moet", "het moet zijn",
            "natuurlijk"),
           ("ja", "natuurlijk", "zeker", "of niet")),
}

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


def _lines(kind: str, lang: str) -> tuple[str, ...]:
    """The lines of `kind`; `choice_prefix` and `choice_suffix` are `prefix` and
    `suffix` with the kit's own words around a choice (`_CHOICE_FRAMING`)."""
    if kind not in ("choice_prefix", "choice_suffix"):
        return words(kind, lang)
    own = words(kind[len("choice_"):], lang)
    if not own:
        return ()
    more = _CHOICE_FRAMING.get(str(lang).split("-")[0].split("_")[0].lower(), ((), ()))
    return own + more[0 if kind == "choice_prefix" else 1]


@lru_cache(maxsize=1024)
def _phrases(lang: str, kind: str) -> tuple[tuple[str, ...], ...]:
    phrases: set[tuple[str, ...]] = set()
    for line in _lines(kind, lang):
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
              suffix_kind: str = "suffix",
              keep: frozenset[tuple[str, ...]] = frozenset()) -> set[tuple[str, ...]]:
    """Every way of taking "I think it's", "the", "please"... off the utterance.

    What is in `keep` is never taken off.
    """
    wordless = is_wordless(lang)
    seen = {tokens} if tokens else set()
    frontier = set(seen)
    prefixes = tuple(p for p in _phrases(lang, prefix_kind) if p not in keep)
    suffixes = tuple(p for p in _phrases(lang, suffix_kind) if p not in keep)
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


def _strip(tokens: tuple[str, ...], lang: str, choice: bool = True) -> tuple[str, ...]:
    """The utterance without what surrounds a choice (`choice`, the kit's words
    too) or an answer, longest wording first."""
    wordless = is_wordless(lang)
    kinds = ("choice_prefix", "choice_suffix") if choice else ("prefix", "suffix")
    prefixes, suffixes = _phrases(lang, kinds[0]), _phrases(lang, kinds[1])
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


@lru_cache(maxsize=256)
def _no_lines(lang: str) -> frozenset[tuple[str, ...]]:
    """The language's "no" lines, which are never taken off an answer as a mere
    courtesy: Pop Quiz has "non" after a French answer ("Paris, non ?"), and "oui,
    non" is no yes."""
    return frozenset(_phrases(lang, "no"))


@lru_cache(maxsize=256)
def _refusals(lang: str) -> frozenset[str]:
    """The words that refuse ("not", "pas", "nicht"), from the language's "no" lines.

    A "no" of one word is one, and so is a word in at least a quarter of the
    longer lines (and in two of them); a word of a yes line never is. Where words
    are written without spaces, each "no" line of two characters or more is one.
    """
    if is_wordless(lang):
        yeses = [line for (line,) in _phrases(lang, "yes")]
        return frozenset(line for (line,) in _phrases(lang, "no")
                         if len(line) > 1 and not any(line in yes for yes in yeses))
    lines = [{word for form in _variants(line) for word in form} for line in words("no", lang)]
    longer = [line for line in lines if len(line) > 1]
    counts = Counter(word for line in longer for word in line)
    need = max(2, len(longer) * _REFUSAL_SHARE)
    found = {word for line in lines if len(line) == 1 for word in line}
    found |= {word for word, count in counts.items() if count >= need}
    # One letter is the end of a word cut at its apostrophe ("isn't"), not a word.
    found = {word for word in found if len(word) > 1}
    return frozenset(found - {word for form in _phrases(lang, "yes") for word in form})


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
    asked = set(kinds)      # read once: `kinds` may be an iterator
    wanted = [kind for kind in KINDS if kind in asked]
    # The words as they were said come before any reading with words taken off:
    # a yes must not lose a word and become "repeat".
    for kind in wanted:
        if _is_any({tokens}, lang, kind):
            return kind
    # "um, yes please": hesitations before, courtesies after, never a "no" ("oui,
    # non" is no yes). Tried before the prefixes of a quiz answer, which are words
    # of a yes or a no themselves ("definitely", "is it"): "zagotovo prosim" is a
    # yes with "please" after it, not "prosim" ("pardon?") with a word before it.
    plain = _readings(tokens, lang, "filler", "suffix", keep=_no_lines(lang))
    for kind in wanted:
        if _is_any(plain, lang, kind):
            return kind
    usual = _readings(tokens, lang)
    for kind in wanted:
        if kind not in ("yes", "no") and _is_any(usual, lang, kind):
            return kind
    return None


def yes_no(utterance: str, lang: str) -> bool | None:
    """True for yes, False for no, None for anything else."""
    kind = reply_kind(utterance, lang, ("yes", "no"))
    return None if kind is None else kind == "yes"


# -- one of the choices --------------------------------------------------------

def _number(text: str, lang: str, *, ordinals: bool = False) -> int | None:
    try:
        from ovos_number_parser import extract_number

        value = extract_number(text, lang=lang, ordinals=ordinals)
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
    spoken = _number_words(lang)
    if is_wordless(lang):
        joined = folded.replace(" ", "")
        return str(spoken[joined]) if joined in spoken else folded
    return " ".join(str(_roman(word) or spoken.get(word) or word) for word in folded.split())


def _pair_words(lines: list, digit: str) -> set:
    """What stands where another line has `digit` and is otherwise the same:
    "number four" beside "number 4" gives "four"."""
    found = set()
    for line in lines:
        # A line that is the digit alone pairs with every word ("fourth", "last").
        if len(line) < 2 or list(line).count(digit) != 1:
            continue
        at = list(line).index(digit)
        before, after = line[:at], line[at + 1:]
        here = set()
        for other in lines:
            if isinstance(line, str):
                # Written without spaces: the number may take several characters ("ข้อสี่").
                middle = other[len(before):len(other) - len(after)]
                if (other.startswith(before) and other.endswith(after)
                        and 0 < len(middle) <= 6 and not any(c.isdigit() for c in middle)):
                    here.add(middle)
            elif (len(other) == len(line) and other[:at] == before
                    and other[at + 1:] == after and not other[at].isdigit()):
                here.add(other[at])
        # Two words in one place ("ข้อแรก" and "ข้อหนึ่ง" beside "ข้อ 1": "first" and "one")
        # cannot say which is the number, unless one holds the other ("ข้อที่สอง", "ข้อสอง").
        shortest = {word for word in here if not any(o != word and o in word for o in here)}
        if len(shortest) == 1:
            found |= shortest
    return found


@lru_cache(maxsize=256)
def _number_words(lang: str) -> dict[str, int]:
    """One to four as the reviewed lines write them, for a number parser that does
    not read the language: "number four" beside "number 4", with "four" a line of
    its own, makes "four" a 4.

    A word found for two numbers is no number word.
    """
    found: dict[str, set[int]] = {}
    for nth in range(1, SPOKEN_CHOICES + 1):
        folded = [fold_words(line) for line in words(f"choice_{nth}", lang)]
        lines = ([line.replace(" ", "") for line in folded] if is_wordless(lang)
                 else [tuple(line.split()) for line in folded])
        alone = {line if isinstance(line, str) else " ".join(line) for line in lines}
        for word in _pair_words(lines, str(nth)):
            if word in alone:   # said by itself too: a number, not "first" in "item first"
                found.setdefault(word, set()).add(nth)
    return {word: next(iter(nths)) for word, nths in found.items() if len(nths) == 1}


def _reads_as(line: str, lang: str, nth: int) -> bool:
    """Whether a way of saying a choice names the number `nth` ("fourth", "number 4",
    "第四個"), by the number parser or by the digit or number word in it."""
    if _number(line, lang, ordinals=True) == nth:
        return True
    said = _numeric(line, lang)
    if is_wordless(lang):
        said = said.replace(" ", "")
        return str(nth) in said or any(
            word in said for word, value in _number_words(lang).items() if value == nth)
    return str(nth) in said.split()


def _forms(choices: Sequence[object], lang: str) -> list[tuple[int, set[str]]]:
    candidates = []
    for index, choice in enumerate(choices):
        written = (choice,) if isinstance(choice, str) else tuple(choice)
        forms = {form for text in written for form in (fold_words(text), _numeric(text, lang))}
        candidates.append((index, {form for form in forms if form}))
    return candidates


def _said(tokens: tuple[str, ...], lang: str) -> set[str]:
    return _as_said(_strip(tokens, lang), lang) | _as_said(tokens, lang)


def _as_said(tokens: tuple[str, ...], lang: str) -> set[str]:
    """One reading of the utterance, folded, and with its numbers as digits."""
    text = " ".join(tokens)
    return {form for form in (fold_words(text), _numeric(text, lang)) if form}


def _is_number(form: str) -> bool:
    return form.isdecimal()


def _cardinal(line: str, lang: str, nth: int) -> bool:
    """Whether a way of saying the `nth` choice is only a number ("two", "number
    2"), which is also what a player says of a choice that is that number.
    "The first one" and "the last one" are not."""
    said = _numeric(line, lang).split()
    if [word for word in said if _is_number(word)] != [str(nth)]:
        return False
    return not any(not _is_number(word) and _number(word, lang, ordinals=True) == nth
                   for word in said)


@lru_cache(maxsize=1024)
def _cardinals(lang: str, nth: int) -> frozenset[tuple[str, ...]]:
    """The ways of saying the `nth` choice that are only the number ("four",
    "number four")."""
    found: set[tuple[str, ...]] = set()
    for line in words(f"choice_{nth}", lang):
        if _cardinal(line, lang, nth):
            found |= _variants(line)
    if is_wordless(lang):
        found = {("".join(phrase),) for phrase in found}
    return frozenset(found)


@lru_cache(maxsize=1024)
def _ordinals(lang: str, nth: int, last: bool, cardinals: bool) -> frozenset[tuple[str, ...]]:
    """The ways of saying the `nth` choice that count here.

    The reviewed words for the fourth also say "the last one": with `last` false
    only the lines that read as four are kept ("fourth", "number four"). Without
    `cardinals` a line that is only a number is left out.
    """
    found: set[tuple[str, ...]] = set()
    for line in words(f"choice_{nth}", lang):
        if nth == SPOKEN_CHOICES and not last and not _reads_as(line, lang, nth):
            continue
        if not cardinals and _cardinal(line, lang, nth):
            continue
        found |= _variants(line)
    if is_wordless(lang):
        found = {("".join(phrase),) for phrase in found}
    return frozenset(found)


def _ratio(one: str, other: str) -> float:
    from ovos_utils.parse import fuzzy_match

    return float(fuzzy_match(one, other))


def _fragments(said: set[str], candidates: list[tuple[int, set[str]]], *,
               contained: bool = True) -> set[int]:
    """Choices that part of the utterance names, or (`contained`) that sit inside
    a short one."""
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
                elif (contained and len(form) >= MIN_FRAGMENT and not inside_another
                      and padded in f" {text} " and len(text) <= len(form) + CONTAINED_SLACK):
                    hits.add(index)
    return hits


def _refuses(text: str, form: str, refusals: frozenset[str], wordless: bool) -> bool:
    """Whether `text` holds a word of refusal that the choice `form` does not.

    A word that is part of one of the choice's own words, or spelled close to one
    ("never" in "neverending", "perdu" for "perdue"), is the choice misheard, unless
    that word is said too ("not the notebook"). Where
    words are written without spaces only a refusal said first counts ("不是…"):
    one inside the text may be part of a word.
    """
    if wordless:
        return any(text.startswith(word) and not form.startswith(word) for word in refusals)
    own, spoken = form.split(), text.split()
    # A choice's word said as well does not excuse a refusal beside it: "not the notebook".
    return any(word in refusals and not any(
        mine == word or (_near_word(word, mine) and mine not in spoken) for mine in own)
        for word in spoken)


def _near_word(word: str, mine: str) -> bool:
    return word in mine or (len(mine) > 1 and mine in word) or _ratio(word, mine) >= 0.7


def _text_match(said: set[str], candidates: list[tuple[int, set[str]]], lang: str) -> int | None:
    # Exactly one choice, as written or with its numbers as digits.
    exact = {index for index, forms in candidates if forms & said}
    if exact:
        return exact.pop() if len(exact) == 1 else None
    # Close enough for a misheard word, but "not the godfather" is not "The
    # Godfather" misheard.
    refusals, wordless = _refusals(lang), is_wordless(lang)
    scores = sorted(((max((_ratio(text, form) for text in said for form in forms
                           if not _refuses(text, form, refusals, wordless)), default=0.0),
                      index) for index, forms in candidates), reverse=True)
    if scores and scores[0][0] >= FUZZY_ACCEPT and (
            len(scores) == 1 or scores[0][0] - scores[1][0] >= FUZZY_MARGIN):
        return scores[0][1]
    # A part of one choice ("nolan"). A choice inside a longer sentence is not
    # read here: "play titanic" is a request, and "i think it's titanic" was
    # read above, with the words around an answer taken off.
    hits = _fragments(said, candidates, contained=False)
    return hits.pop() if len(hits) == 1 else None


def choice_index(utterance: str, choices: Sequence[object], lang: str, *,
                 years: bool = False) -> int | None:
    """Which of `choices` the player named, from 0, or None if this is no answer.

    A choice's text, a letter ("B") or an ordinal ("the second one") must be
    the whole of what was said, give or take the words around an answer ("I
    think it's", "please"): "play Titanic", "who directed Titanic" and "not
    Titanic" name nothing. A misheard choice still counts when it is close
    enough and refuses nothing.

    A choice's own text comes first: "four" among 2, 4, 6 and 8 is the 4, and
    "one" among three, one and two is "one". Where a choice is a number, a
    number said is only ever that choice, never an ordinal: "two" names the 2
    or nothing, while "the second one" still names the second. Letters and
    ordinals reach four choices; "the last one" only counts when there are
    exactly four, because the reviewed words say it of the fourth, while "the
    fourth one" counts with four or more.

    A choice is a string, or several ways of saying it
    (`("1999", "nineteen ninety-nine")`). With `years=True`, choices that are
    years are also found by the number the utterance reads as.

    A language without words (`languages()`) reads nothing, a choice's own
    text included.
    """
    if not choices or not _table(lang):
        return None
    whole = _tokens(utterance, lang)
    stripped = _strip(whole, lang)
    if not stripped:
        return None
    readings = _readings(whole, lang, "choice_prefix", "choice_suffix")
    candidates = _forms(choices, lang)
    # A choice said as written, or with its numbers as digits: the whole
    # utterance first, then without the words around an answer.
    framed = set().union(*(_as_said(reading, lang) for reading in readings - {whole}))
    for said in (_as_said(whole, lang), framed):
        named = {index for index, forms in candidates if forms & said}
        if named:
            return named.pop() if len(named) == 1 else None
    count = len(choices)
    numbers = any(_is_number(form) for _, forms in candidates for form in forms)
    for index in range(min(count, SPOKEN_CHOICES)):
        if _is_any(readings, lang, f"letter_{index + 1}"):
            return index
        if readings & _ordinals(lang, index + 1, count == SPOKEN_CHOICES, not numbers):
            return index
    if numbers:
        # "Number four" among 2, 4, 6 and 8 is the 4, not the fourth.
        for nth in range(1, SPOKEN_CHOICES + 1):
            if readings & _cardinals(lang, nth):
                named = {index for index, forms in candidates if str(nth) in forms}
                return named.pop() if len(named) == 1 else None
    # A year said in halves, "nineteen ninety nine" (19 99) or "twenty ten", is that year.
    halves = set()
    for reading in readings:
        said = _numeric(" ".join(reading), lang).split()
        if len(said) > 1 and all(word.isdigit() for word in said):
            halves.add("".join(said))
    named = {index for index, forms in candidates if forms & halves}
    if len(named) == 1:
        return named.pop()
    if years:
        # The utterance is the number, words around an answer aside: "not 1999" is none.
        for reading in readings:
            said = _numeric(" ".join(reading), lang).split()
            if not said or not all(_is_number(word) for word in said):
                continue
            number = _number(" ".join(reading), lang)
            for index, choice in enumerate(choices):
                written = (choice,) if isinstance(choice, str) else tuple(choice)
                if number is not None and str(number) in (text.strip() for text in written):
                    return index
    said = _numeric(" ".join(stripped), lang).split()
    if numbers and said and all(_is_number(word) for word in said):
        return None     # a number that is no choice is not a misheard one: "one" is not "Once"
    return _text_match(_said(whole, lang), candidates, lang)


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
    (those are `choice_index` and `reply_kind`'s), for one of `phrases` said as
    it is, for anything long, for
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
    stripped = " ".join(_strip(tokens, lang, choice=False))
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
    # One of `phrases` said as it is: an answer, not a likeness of one.
    if any(everything_said & forms for _, forms in candidates[len(choices):]):
        return False
    said = {text for text in everything_said if len(text) >= MIN_FRAGMENT}
    if not said:
        return False
    if len(_fragments(said, candidates[:len(choices)])) > 1:
        return True
    threshold = NEAR_ANSWERING if answering else NEAR
    return any(_alike(text, form, threshold)
               for text in said for form in everything if len(form) >= MIN_FRAGMENT)
