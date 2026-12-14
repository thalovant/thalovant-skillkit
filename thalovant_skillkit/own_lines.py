"""Read a sentence back against a skill's own intent lines.

Padatious splits a sentence into words where a letter meets a space.
Japanese, Chinese and Thai are written without spaces, so a question said in
them reaches Padatious as one word, and no intent line with a `{slot}` can
match it. In Korean, Azerbaijani, Hungarian or Basque the slot's case ending
is written onto the name ("서울의", "Bakıda"), which leaves the same gap.

The intent lines keep a space on each side of every slot: a slot glued to a
word made Padatious read the whole sentence as the slot, and such a line then
matched any sentence at all, "tell me a joke" included. What a slotted line
can no longer take on its own, the fallback takes here: the same lines, with
each slot read as a short run of text. A sentence has to be one of the lines
from end to end, so this claims only what the skill already says it answers.

Where words are written without spaces, a slot may touch the words on either
side. Where words are spaced and only a case ending joins a name, the ending
is the one thing that may touch the slot: the word right after a slot may be
written onto it, every other word stands on its own, and only a line that
says more than that one word is read here. Padatious already reads the rest
itself, and a short line read loosely would take other skills' sentences:
"{device} aç" would take "saat kaç" ("what time is it") as "saat k" + "aç".

Every function takes the skill's own `locale` directory: nothing here reads the
kit's.
"""
from __future__ import annotations

import re
import unicodedata
from functools import lru_cache
from pathlib import Path
from typing import NamedTuple

from ovos_spec_tools import expand

from ._casing import casefold

#: Languages written without spaces between words.
WORDLESS = frozenset({"ja", "zh", "th", "lo", "km", "my", "bo"})
#: Languages that write a case ending onto a name ("서울의", "Bakıda",
#: "Budapesten", "Bilbon"). Elsewhere Padatious reads every slotted line
#: itself, and a line read here as well ("play {x}") would only take
#: sentences meant for other skills.
SUFFIXING = frozenset({"ko", "az", "hu", "eu", "tr", "fi", "et"})

SLOT = re.compile(r"\{([A-Za-z0-9_]+)\}")
#: A slot holds a name, a place or a date, not a sentence.
SLOT_MAX = 32
#: What a slot reads: 1 to SLOT_MAX characters, no space at either edge. The
#: bound also keeps a long sentence from costing more than a short one.
VALUE = rf"(\S(?:.{{0,{SLOT_MAX - 2}}}?\S)?)"
#: The words a line itself says. "{x} 吗" would otherwise take any question.
LITERAL_MIN = 2
#: A line with more slots than this is left to Padatious: each slot multiplies the
#: ways a sentence can be read ("{a}の{b}の{c}の{d}の{e}の{f}" took half a minute).
SLOTS_MAX = 4
#: A sentence longer than this is no request a line says, and is not read.
SAID_MAX = 500

#: Scripts written without spaces: Thai, Lao, Tibetan, Myanmar, Khmer, kana, CJK.
_NO_SPACE = ("[\u0e00-\u0fff\u1000-\u109f\u1780-\u17ff\u3000-\u30ff\u3400-\u4dbf"
             "\u4e00-\u9fff\uf900-\ufaff\uff66-\uff9f\U00020000-\U0003ffff]")
_IN_NO_SPACE = re.compile(_NO_SPACE)
_BETWEEN_NO_SPACE = re.compile(f"(?<={_NO_SPACE}) (?={_NO_SPACE})")


class Restated(NamedTuple):
    """A sentence read as one of the lines."""

    intent: str
    slots: dict
    #: The line as Padatious would have read it: the slots filled in, with a
    #: space on each side ("播放 BBC 新闻"), for a handler that reads the
    #: sentence rather than the slots.
    sentence: str


def _primary(lang: str | None) -> str:
    return (lang or "").replace("_", "-").split("-")[0].lower()


def wordless(lang: str | None) -> bool:
    """Whether `lang` is written without spaces between words."""
    return _primary(lang) in WORDLESS


def gated(lang: str | None) -> bool:
    """Whether this reading runs at all for `lang`."""
    return _primary(lang) in WORDLESS | SUFFIXING


def _normalise(text: str, folded: bool, lang: str | None = None) -> str:
    text = unicodedata.normalize("NFKC", text or "")
    if folded:
        # Turkish "IŞIĞINI" is "ışığını", and "İstanbul" folds to "istanbul" everywhere.
        text = casefold(text, lang)
    kept = (c if c.isalnum() or c.isspace() or unicodedata.category(c).startswith("M") else " "
            for c in text)
    return " ".join("".join(kept).split())


def _traced(text: str, lang: str | None) -> tuple[str, str, list[tuple[int, int]]]:
    """The input as written (NFKC), the view `restate` matches, and for each character
    of the view the span of the input it came from.

    The view is built a character at a time the way `words` and `_squeezed` build it,
    so a slot found in the view can be read back from the input with its punctuation
    ("10:30", "22.5", "AC/DC").
    """
    source = unicodedata.normalize("NFKC", text or "")
    chars: list[str] = []
    spans: list[tuple[int, int]] = []
    for index, char in enumerate(source):
        for folded in casefold(char, lang):
            kept = (folded.isalnum() or folded.isspace()
                    or unicodedata.category(folded).startswith("M"))
            chars.append(folded if kept else " ")
            spans.append((index, index + 1))
    view: list[str] = []
    traced: list[tuple[int, int]] = []
    for char, span in zip(chars, spans, strict=True):
        if char.isspace():
            if view and view[-1] != " ":
                view.append(" ")
                traced.append(span)
            continue
        view.append(char)
        traced.append(span)
    if view and view[-1] == " ":
        view.pop()
        traced.pop()
    joined = "".join(view)
    if wordless(lang):
        dropped = {found.start() for found in _BETWEEN_NO_SPACE.finditer(joined)}
        traced = [span for at, span in enumerate(traced) if at not in dropped]
        joined = "".join(char for at, char in enumerate(joined) if at not in dropped)
    return source, joined, traced


def _as_written(source: str, traced: list[tuple[int, int]], start: int, end: int,
                lang: str | None) -> str:
    """What the input says where the view's `start:end` stands: its own letters, case and
    punctuation, with runs of spaces made one (and, in a language written without
    spaces, a space a recogniser put between two such letters dropped)."""
    value = " ".join(source[traced[start][0]:traced[end - 1][1]].split())
    return _squeezed(value) if wordless(lang) else value


def words(text: str, lang: str | None = None) -> str:
    """Case-folded for `lang`, punctuation as space, one space between words."""
    return _normalise(text, folded=True, lang=lang)


def _squeezed(text: str) -> str:
    """`text` without the spaces between two letters of a script written without them:
    a recogniser may put some there. A space beside a Latin name stays ("Bohemian Rhapsody")."""
    return _BETWEEN_NO_SPACE.sub("", text)


def _tight(literal: str) -> str:
    """What a line says, as a pattern, in a language written without spaces: a space may
    be there or not wherever the script changes ("播放BBC新闻", "播放 BBC 新闻")."""
    out = []
    for index, char in enumerate(literal):
        if char == " ":
            out.append(r"\s?")
            continue
        out.append(re.escape(char))
        following = literal[index + 1:index + 2]
        if following.strip() and (bool(_IN_NO_SPACE.match(char))
                                  != bool(_IN_NO_SPACE.match(following))):
            out.append(r"\s?")
    return "".join(out)


def _sentences(line: str) -> list[str]:
    out, stack = [], [expand(line)]
    while stack:
        for item in stack.pop():
            if isinstance(item, list):
                stack.append(item)
            else:
                out.append(item)
    return out


@lru_cache(maxsize=256)
def _locale(locale_dir: str, lang: str) -> str | None:
    """The locale directory for a tag as OVOS spells it ("zh-cn", "zh-CN")."""
    root = Path(locale_dir)
    if not root.is_dir():
        return None
    names = {p.name.casefold(): p.name for p in root.iterdir() if p.is_dir()}
    return names.get((lang or "").replace("_", "-").casefold())


def _compile(sentence: str, tight: bool,
             lang: str | None = None) -> tuple[re.Pattern, tuple[str, ...], int] | None:
    """The pattern for one expanded line, its slot names and how much it says."""
    pieces = SLOT.split(sentence)
    names = tuple(pieces[1::2])
    if len(names) > SLOTS_MAX:
        return None
    literals = [words(piece, lang).split() for piece in pieces[0::2]]
    literal = sum(len(word) for said in literals for word in said)
    if literal < LITERAL_MIN:
        return None
    if tight:
        pattern = ""
        for index, said in enumerate(literals):
            if said:
                pattern += (r"\s?" if index else "") + _tight(_squeezed(" ".join(said)))
            if index < len(names):
                pattern += (r"\s?" if pattern else "") + VALUE
        return re.compile(pattern), names, literal
    # Spaced languages: only the word right after a slot may be written onto
    # it, and only in a line that says more than that word.
    glued = [bool(literals[index + 1]) and sum(map(len, literals)) >= 2
             for index in range(len(names))]
    if not tight and not any(glued):
        return None
    pattern = ""
    for index, said in enumerate(literals):
        if said:
            if index:
                pattern += r"\s*" if glued[index - 1] else r"\s+"
            pattern += r"\s+".join(re.escape(word) for word in said)
        if index < len(names):
            if pattern:
                pattern += r"\s+"
            pattern += VALUE
    return re.compile(pattern), names, literal


@lru_cache(maxsize=128)
def _patterns(
    locale_dir: str, lang: str
) -> tuple[tuple[str, re.Pattern, tuple[str, ...], int, str], ...]:
    """(intent, pattern, slot names, literal length, line) for every slotted line."""
    if not gated(lang):
        return ()
    name = _locale(locale_dir, lang)
    if name is None:
        return ()
    root = Path(locale_dir) / name
    tight = wordless(lang)
    found = []
    for path in sorted(root.rglob("*.intent")):
        intent = path.name[:-len(".intent")]
        for raw in path.read_text(encoding="utf-8").splitlines():
            line = raw.strip()
            if not line or line.startswith("#") or "<" in line or not SLOT.search(line):
                continue
            try:
                sentences = _sentences(line)
            except Exception:  # noqa: BLE001 - OVOS skips a malformed line too
                continue
            for sentence in sentences:
                compiled = _compile(sentence, tight, lang)
                if compiled is not None:
                    found.append((intent, *compiled, sentence))
    return tuple(found)


@lru_cache(maxsize=512)
def _blacklist(locale_dir: str, lang: str, intent: str) -> tuple[str, ...]:
    """The phrases an intent's `.blacklist` file keeps away from it, folded."""
    name = _locale(locale_dir, lang)
    if name is None:
        return ()
    phrases = []
    for path in (Path(locale_dir) / name).rglob(f"{intent}.blacklist"):
        for raw in path.read_text(encoding="utf-8").splitlines():
            line = raw.strip()
            if line and not line.startswith("#"):
                try:
                    phrases.extend(words(sentence, lang) for sentence in _sentences(line))
                except Exception:  # noqa: BLE001 - a malformed line keeps nothing away
                    continue
    return tuple(phrase for phrase in phrases if phrase)


def _blacklisted(text: str, lang: str, locale_dir: str, intent: str) -> bool:
    for phrase in _blacklist(locale_dir, lang, intent):
        if wordless(lang):
            if phrase.replace(" ", "") in text.replace(" ", ""):
                return True
        elif re.search(rf"(?<!\w){re.escape(phrase)}(?!\w)", text):
            return True
    return False


def _fill(sentence: str, slots: dict) -> str:
    filled = SLOT.sub(lambda found: f" {slots.get(found.group(1), '')} ", sentence)
    return " ".join(filled.split())


def restate(utterance: str, lang: str, locale_dir: Path | str) -> Restated | None:
    """The line that says `utterance`, what each slot read, and the line filled in.

    When several lines fit, the one that spells out most of the sentence wins; of
    lines that spell out as much, the first (by file name, then line). A sentence of
    more than `SAID_MAX` characters is not read.
    """
    if not gated(lang) or not isinstance(utterance, str):
        return None
    text = words(utterance, lang)
    if len(text) > SAID_MAX:
        return None
    if wordless(lang):
        text = _squeezed(text)
    # Each slot's value is read back from what was said, so "10:30" stays "10:30" and
    # "Straße" stays "Straße": the view the lines match has neither.
    source, view, traced = _traced(utterance, lang)
    if view != text:  # cannot happen today; never read a slot from a misaligned trace
        source, traced = text, [(at, at + 1) for at in range(len(text))]
    best = None
    for intent, pattern, names, literal, sentence in _patterns(str(locale_dir), lang):
        found = pattern.fullmatch(text)
        if not found or _blacklisted(text, lang, str(locale_dir), intent):
            continue
        if best is None or literal > best[0]:
            values = [_as_written(source, traced, found.start(index), found.end(index), lang)
                      for index in range(1, len(names) + 1)]
            best = (literal, intent, dict(zip(names, values, strict=True)), sentence)
    if best is None:
        return None
    _, intent, slots, sentence = best
    return Restated(intent, slots, _fill(sentence, slots))


def match(utterance: str, lang: str, locale_dir: Path | str) -> tuple[str, dict] | None:
    """The intent whose slotted line says `utterance`, with what each slot read."""
    found = restate(utterance, lang, locale_dir)
    return (found.intent, found.slots) if found else None


def phrasings(message) -> list[str]:
    """Every phrasing a message carries.

    ovos-core sends the normalised sentence first and what was said after it,
    and the normaliser takes Thai vowel and tone marks for punctuation
    ("เพิ่มความสว่างไฟ" arrives first as "เพ มความสว างไฟ"), so the first
    phrasing alone is not enough.
    """
    data = getattr(message, "data", None) or {}
    found = []
    others = data.get("utterances") or []
    if isinstance(others, str):  # one phrasing, not a list of its letters
        others = [others]
    elif not isinstance(others, (list, tuple)):
        others = []
    for value in [data.get("utterance"), *others]:
        if isinstance(value, str) and value.strip() and value.strip() not in found:
            found.append(value.strip())
    return found


def restate_message(message, lang: str, locale_dir: Path | str) -> Restated | None:
    """`restate` for the first phrasing of `message` that one of the lines says.

    A later phrasing that the same line reads with the same words in each slot, only
    written with more of their punctuation (ovos-core may send "10 30" first and what
    was said, "10:30", after it), gives the slot values.
    """
    if not gated(lang):
        return None
    best = None
    for said in phrasings(message):
        found = restate(said, lang, locale_dir)
        if found is None:
            continue
        if best is None:
            best = found
        elif (found.intent == best.intent and found.slots.keys() == best.slots.keys()
              and all(words(found.slots[name], lang) == words(best.slots[name], lang)
                      for name in found.slots)
              and _marks(found.slots) > _marks(best.slots)):
            best = found
    return best


def _marks(slots: dict) -> int:
    """How many characters of the slot values are neither letters, digits nor spaces."""
    return sum(not (char.isalnum() or char.isspace()) for value in slots.values() for char in value)


def match_message(message, lang: str, locale_dir: Path | str) -> tuple[str, dict] | None:
    """`match` for the first phrasing of `message` that one of the lines says."""
    found = restate_message(message, lang, locale_dir)
    return (found.intent, found.slots) if found else None


def as_intent(message, found: Restated):
    """`message` as Padatious would have sent it for the line: the slots in
    its data and the filled-in line as the sentence."""
    data = dict(getattr(message, "data", None) or {})
    data.update(found.slots)
    data["utterance"] = found.sentence
    others = [said for said in phrasings(message) if said != found.sentence]
    data["utterances"] = [found.sentence, *others]
    try:
        return message.forward(message.msg_type, data)
    except AttributeError:  # a bare stand-in in a test
        message.data = data
        return message
