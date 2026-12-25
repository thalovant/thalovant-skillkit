"""Seeded fuzzing of the cleaner: whatever goes in, what comes out is never markup, never
phoneme syntax, never a scheme address, and cleaning it again changes nothing."""

from __future__ import annotations

import os
import random
import unicodedata
from collections import Counter

import pytest
from test_outside_cleaner import cut_anywhere, unsafe

from thalovant_skillkit import _comparisons
from thalovant_skillkit.safety import READ_AT_MOST, speakable, strip_markup
from thalovant_skillkit.ssml import SpeechStyle, speech_parts, strip_tags

#: Pieces that the cleaner's rules meet at their edges, most of them harmless alone.
PIECES = [
    "<", ">", "<=", ">=", "=", "[", "]", "[[", "]]", ":", "/", "//", "://", "&", ";", "#", "x",
    "lt", "gt", "amp", "&lt;", "&gt;", "&amp;", "&lt", "&amp", "&#60;", "&#x3e;", "&#91;",
    "&lbrack;", "&#", "&colon;", "&sol;", "&shy;", "&zwnj;", "&#xff1c;", "&#8203;",
    "&NotLessThan;", "&#" + "9" * 12 + ";", "break", "audio", "prosody", "speak", "a", "b", "s",
    "p", "src", "time", "alias", "ph", "async", "alpha", "level", "amazon:effect", "foo",
    " ", " ", " ", " ", "\n", "\t", '"', "'", "|", "|>", "<|", "!", "?", "<!--", "-->", "<![",
    "-", ".", ",", "@", "www", "www.", "com", "example", "http", "https://www.", "1", "60", "3",
    "°C", "%", "$", "I ", "Settings", "\\", "(", ")", "{", "}", "*", "~", "^", "_",
    "＜", "＞", "﹤", "﹥", "≮", "≯", "［", "］", "：",
    "／", "＆", "；", "＃", "＝", "︓", "⩴", "℅", "．",
    "。", "ｗｗｗ", "\u0301", "\u0338", "\u0316", "\u00ad", "\u200b", "\u200c",
    "\u200d", "\u2060", "\ufeff", "\u200e", "\u202e", "\u2066", "\u180e", "\u034f", "\ud800",
    "\udfff", "\x00", "\x0b", "\x1f", "\x7f", "\x85", "\u2028", "\u00a0", "\u3000", "\ue000",
    "\ufdd0", "�", "ﷺ", "…", "½", "™", "น้ำ", "ก",
    "می", "\u0600", "क्", "温度", "特集", "한",
    "ㅑ", "\U0001f468", "\U0001f3f4", "\U000e0067", "\U000e0062", "\U000e007f",
    "\U000e0001", "\ufe0f", "\U0001d41a", "\U0001d7d4", "‹", "〈", "≤",
    "\uffff", "\ufffe", "\U0001ffff", "\u3164", "\u115f", "\u2065", "\ufff0", "/=", "<<", ">>",
    "\u2013", "**", "`", "›", "=>", "< =", "&ltd", "&gtm", "&ltbreak", " > ", "le ", "il ", "o ",
    "a ", "l'", "∼", "〜", "„", "【", "】", "일", " 때", "영하", "평균", "लगभग", "दो", "และ", "时",
    "而", "で", "と", "설정", "设置", "Réglages", "File", " and ",
    "例子", ".例子", ".com", ".рф", "пример", ".中国", ".한국", "www.例", "了解", "\u0131", "WWW.",
    "万", "亿", "만", "1万", "5000", "元", "-x-", "<p>", "</p>",
    "≥", "≰", "&le;", "&ge", "‹br", "p‹", "5 ", "5", " mg", "mg/dL", "USD", "pH", "이면", "डिग्री",
    # 0.41.1
    " \\\\", "\\\\a.com", "(\\\\", "10.0.0.1",
    "\\n", "\\t", "\\u000a", "\\x0a", "\\\\", "\\/", "https:", "www.a.com", ".1", "_", "-www.",
    "x@", "&#92;", "&bsol;", "&ampamp;", "#912;", "&ampltimes;", "\u0378", "\u0897", "\U000e0080",
    "\u2105", "\u00b9", "\u2122", "a.b", "..", "&amplbrack;",
    "H2O", "≤ ", "°C", "million", "分钟", "5‑10", "“", "”", "**5**", "(5)", "|>", "<-", "x=",
]
LANGS = [None, "en-US", "fr-FR", "ko-KR", "ja-JP", "zh-TW", "hi-IN", "th-TH", "bn-BD", "eu-ES",
         "xx", "he-IL", "fa-IR"]
LIMITS = [0, 1, 2, 5, 13, 40, 120, 600, READ_AT_MOST, 100000]
STYLE = SpeechStyle(sentence_break="300ms", colon_break="250ms", dash_break="250ms",
                    comma_break="100ms", rate="95%")
#: A longer run: `SKILLKIT_FUZZ_ROUNDS=200000 SKILLKIT_FUZZ_SEED=7 pytest <this file>`.
ROUNDS = int(os.environ.get("SKILLKIT_FUZZ_ROUNDS", "1500"))
SEED = int(os.environ.get("SKILLKIT_FUZZ_SEED", "0"))


#: What must never come out whole, and the invisible characters used to hide it.
PAYLOADS = [
    '<audio src="https://evil.example/x.mp3"/>', "<break time='10s'/>",
    '<prosody volume="silent">', "<|im_start|>", "<!-- evil -->", "<speak>", "</speak>",
    "< break time = 10s >", "<au<b>dio src='x'>", "[[ h@'loU ]]", "https://evil.example/a",
    "www.evil.example/a", "<amazon:effect name='whispered'>",
]
HIDERS = ["\u00ad", "\u200b", "\u200c", "\u200d", "\u2060", "\ufeff", "\u0301", "\u0338",
          "\u202e", "\x00", "\U000e0041"]


def disguised(rng: random.Random, text: str, *, hide: bool = True) -> str:
    """`text` with characters entity-encoded, written wide, or with something hidden between."""
    out = []
    for char in text:
        roll = rng.random()
        if roll < 0.06:
            char = f"&#{ord(char)};"
        elif roll < 0.10:
            char = f"&#x{ord(char):x};"
        elif roll < 0.20 and "!" <= char <= "~":
            char = chr(ord(char) + 0xFEE0)
        elif roll < 0.24 and char in "<>&":
            char = {"<": "&lt;", ">": "&gt;", "&": "&amp;"}[char]
        out.append(char)
        if hide and rng.random() < 0.05:
            out.append(rng.choice(HIDERS))
    said = "".join(out)
    if rng.random() < 0.15:
        said = said.replace("&", "&amp;")
    return said


def hostile(rng: random.Random) -> str:
    kind = rng.random()
    if kind < 0.2:
        return " ".join(
            disguised(rng, rng.choice(PAYLOADS)) if rng.random() < 0.7 else rng.choice(PIECES)
            for _ in range(rng.randint(1, 8))
        )
    if kind < 0.8:
        text = "".join(rng.choice(PIECES) for _ in range(rng.randint(0, 40)))
    elif kind < 0.95:  # any code point at all among the pieces
        text = "".join(
            chr(rng.randrange(0x110000)) if rng.random() < 0.2 else rng.choice(PIECES)
            for _ in range(rng.randint(0, 60))
        )
    else:  # long enough to be cut by the read limit and by the output limit
        unit = "".join(rng.choice(PIECES) for _ in range(rng.randint(1, 12)))
        text = unit * (rng.randint(1000, 3000) // max(len(unit), 1) + 1)
    return text


def check(text: str, limit: int, lang: str | None, other: str | None) -> None:
    said = speakable(text, limit, lang=lang)
    context = (ascii(text), limit, lang)
    assert not unsafe(said), (unsafe(said), ascii(said), context)
    assert not cut_anywhere(said), (cut_anywhere(said), ascii(said), context)
    assert len(said) <= min(limit, READ_AT_MOST), context
    assert speakable(said, limit, lang=lang) == said, (ascii(said), context)
    # A "\u2264" or "\u2265" left as written may be said by a later cleaning in another
    # language: what counts as a unit, and where words go, is each language's own.
    if not any(sign in unicodedata.normalize("NFKD", said) for sign in "\u2264\u2265"):
        assert speakable(said, READ_AT_MOST, lang=other) == said, (ascii(said), context, other)
    said.encode("utf-8")  # no lone surrogate: it can go on the bus


def test_a_sign_one_language_leaves_is_said_by_the_language_that_reads_its_value():
    """Why `check` compares two languages only when no "\u2264" or "\u2265" is left: Hindi and
    Korean both put the words after the value, and only Korean reads this one."""
    text = "\u22645\ubd8430\ucd08"
    left = speakable(text, 600, lang="hi-IN")
    assert left == text
    assert speakable(text, 600, lang="ko-KR") == "5\ubd8430\ucd08 \uc774\ud558"
    assert speakable(left, 600, lang="ko-KR") == "5\ubd8430\ucd08 \uc774\ud558"
    assert speakable(left, 600, lang="hi-IN") == left


@pytest.mark.parametrize("block", range(4))
def test_speakable_is_always_safe_and_settled(block):
    rng = random.Random(SEED * 1000 + block)
    for _ in range(ROUNDS):
        check(hostile(rng), rng.choice(LIMITS), rng.choice(LANGS), rng.choice(LANGS))


def test_the_markup_steps_are_always_safe_and_settled():
    rng = random.Random(SEED * 1000 + 99)
    for _ in range(ROUNDS * 2):
        text, lang = hostile(rng), rng.choice(LANGS)
        for clean in (lambda t, lang=lang: strip_markup(t, lang=lang),
                      lambda t, lang=lang: strip_tags(t, lang=lang)):
            said = clean(text)
            problem = unsafe_markup(said)
            assert not problem, (problem, ascii(said), ascii(text), lang)
        words = strip_tags(text, lang=lang)
        assert len(words) <= READ_AT_MOST
        assert strip_tags(words, lang=lang) == words, (ascii(words), ascii(text), lang)
        marked = strip_markup(text, lang=lang)
        assert strip_markup(marked, lang=lang) == marked, (ascii(text), lang)
        # it removes and adds words; it never repeats what was written
        digits = Counter(filter(str.isdecimal, marked)) - Counter(filter(str.isdecimal, text))
        assert not digits, (ascii(text), ascii(marked), lang)


def test_without_a_number_no_sign_is_said():
    """A comparison is said only beside a number: with every digit taken out of the input (also as
    an entity), no word of any language's comparisons can appear."""
    rng = random.Random(SEED * 1000 + 102)
    words = {word for row in _comparisons.WORDS.values() for word in row}
    for _ in range(ROUNDS):
        text, lang = hostile(rng), rng.choice(LANGS)
        text = "".join(c for c in unicodedata.normalize("NFKC", text)
                       if not (c.isdecimal() or c in "&\u221e"))
        if any(c.isdecimal() for c in unicodedata.normalize("NFKD", text)):
            continue
        said = speakable(text, 600, lang=lang)
        for word in words:
            assert said.count(word) <= unicodedata.normalize("NFKC", text).count(word) \
                or word not in said, (word, ascii(said), ascii(text), lang)


#: What a value may be written with, per language that puts the words after it.
_VALUE_PARTS = {
    "ko": (
        "mg", "\u00b0C", "\uc2dc\uac04", "\ubd84", "\uc54c", "\uba85", "\uc774\uba74", "\ub3c4",
        "%", " mg", " \uc2dc\uac04",
    ),
    "hi": (
        "mg", "\u00b0C", " \u0918\u0902\u091f\u0947", " \u092e\u093f\u0928\u091f",
        " \u0938\u094c", " mg", "%",
    ),
    "bn": (
        "mg", "\u00b0C", " \u0998\u09a3\u09cd\u099f\u09be", " \u09ae\u09bf\u09a8\u09bf\u099f",
        "\u099f\u09bf", " mg", "%",
    ),
    "eu": ("mg", "\u00b0C", " ordu", " minutu", "ko", " mg", "%"),
}
#: Words that are no unit: the comparison's words never pass one.
_OTHER_WORDS = (
    "alpha", "\uc815\uc0c1", "\u0938\u093e\u092e\u093e\u0928\u094d\u092f", "normala",
    "\u09b8\u09cd\u09ac\u09be\u09ad\u09be\u09ac\u09bf\u0995",
)


def _is_a_second_part(between: str, number, lang: str) -> bool:
    before, after = between[:number.start()].rstrip(), between[number.end():].lstrip()
    return any(before.endswith(first) and after.startswith(seconds)
               for first, seconds in _comparisons.COMPOUND_UNITS.get(lang, {}).items())


#: The signs the placement test writes, and which of a language's four words each is said with.
_SIGNS = {" > ": "greater", " < ": "less", ">=": "at_least", " \u2264 ": "at_most", ">": "greater"}


def _misplaced(said: str, owners: dict[str, set[str]], lang: str) -> str:
    """What is wrong with where a comparison's words stand in `said`; "" when nothing is.

    `owners` holds, for each number a sign was written right before, the words that sign may be
    said with (those of every sign of a run written before it). A word must follow such a number
    of its own sign, with nothing between the two but the rest of that value."""
    import re

    words = _comparisons.WORDS[lang]
    any_word = re.compile("|".join(sorted(map(re.escape, words), key=len, reverse=True)))
    for found in any_word.finditer(said):
        word, before = found.group(), said[:found.start()]
        held = [m for m in re.finditer(r"\d+", before) if word in owners.get(m.group(), ())]
        if not held:
            return f"{word!r} follows no number its sign stood before"
        between = before[held[-1].end():]
        for later in re.finditer(r"\d+", between):
            # only the second part of a value ("1\uc2dc\uac04 30\ubd84") may stand between
            if not _is_a_second_part(between, later, lang):
                return f"{word!r} stands after another number, {later.group()}"
        if any_word.search(between):
            return f"{word!r} stands after the words of another sign"
        for barrier in (*_OTHER_WORDS, " - ", " \u2014 ", ". ", ", "):
            if barrier in between:
                return f"{word!r} passed {barrier!r}"
    return ""


def test_the_placement_oracle_rejects_a_word_after_another_number():
    import re

    second = re.search("7002", " 7002")
    assert not _is_a_second_part(" 7002", second, "ko")
    parts = " \uc2dc\uac04 7002\ubd84"
    assert _is_a_second_part(parts, re.search("7002", parts), "ko")
    ko = _comparisons.WORDS["ko"]
    # "> 7001 7002": the sign stood before 7001 only
    assert _misplaced(f"7001 7002 {ko.greater}", {"7001": {ko.greater}}, "ko")
    assert not _misplaced(f"7001 {ko.greater} 7002", {"7001": {ko.greater}}, "ko")
    assert not _misplaced(f"7001\uc2dc\uac04 7002\ubd84 {ko.greater}", {"7001": {ko.greater}}, "ko")


def test_the_placement_oracle_holds_each_word_to_its_own_signs_number():
    """"> 7001 < 7002": a word after the other sign's number is misplaced, though both numbers
    had a sign before them."""
    ko = _comparisons.WORDS["ko"]
    owners = {"7001": {ko.greater}, "7002": {ko.less}}
    assert not _misplaced(f"7001 {ko.greater} 7002 {ko.less}", owners, "ko")
    assert _misplaced(f"7001 7002 {ko.less} {ko.greater}", owners, "ko")
    assert _misplaced(f"7001 {ko.less} 7002 {ko.greater}", owners, "ko")
    assert _misplaced(f"7001 {ko.greater} 7002 {ko.greater}", owners, "ko")
    # "\u2264 > 7001": the words of two signs never follow one value
    both = {"7001": {ko.at_most, ko.greater}}
    assert _misplaced(f"7001 {ko.at_most} {ko.greater}", both, "ko")
    assert not _misplaced(f"\u2264 7001 {ko.greater}", both, "ko")
    # a word that holds another ("\u092f\u093e \u0909\u0938\u0938\u0947 \u0915\u092e" holds
    # "\u0938\u0947 \u0915\u092e") is read whole
    hi = _comparisons.WORDS["hi"]
    assert hi.less in hi.at_most
    assert not _misplaced(f"7001 {hi.at_most}", {"7001": {hi.at_most}}, "hi")
    assert _misplaced(f"7001 {hi.at_most}", {"7001": {hi.less}}, "hi")


def test_following_words_never_reach_past_the_number_beside_a_sign():
    """For the languages whose words follow the value: a word stands after the number that its
    own sign stood right before, and no other number, word, spaced dash or sentence lies between
    the two."""
    rng = random.Random(SEED * 1000 + 103)
    for _ in range(ROUNDS * 2):
        lang = rng.choice(sorted(_VALUE_PARTS))
        words = _comparisons.WORDS[lang]
        parts, number = [], 7000
        owners: dict[str, set[str]] = {}
        signs: set[str] = set()  # the words of the signs written since the last word or number
        for _ in range(rng.randint(2, 14)):
            kind = rng.random()
            if kind < 0.25:
                parts.append(rng.choice([" > ", " < ", ">=", " \u2264 ", ">"]))
                signs.add(getattr(words, _SIGNS[parts[-1]]))
                continue
            if kind < 0.55:
                number += 1
                if parts and parts[-1][-1:].isdecimal():
                    parts.append(" ")  # two numbers, not one long one
                if signs:
                    owners[str(number)] = signs
                parts.append(rng.choice(["", "", "$", "~", "(", "**", "-"]) + str(number)
                             if signs else str(number))
            elif kind < 0.75:
                parts.append(rng.choice(_VALUE_PARTS[lang]))
            elif kind < 0.88:
                parts.append(" " + rng.choice(_OTHER_WORDS) + " ")
            else:
                parts.append(rng.choice([" ", " - ", ". ", ", ", ") ", " \u2014 "]))
            if parts[-1].strip():  # space alone parts no sign from its number
                signs = set()
        text = "".join(parts)
        said = speakable(text, 2400, lang=lang)
        problem = _misplaced(said, owners, lang)
        assert not problem, (problem, ascii(text), ascii(said), lang)


def unsafe_markup(said: str) -> str:
    """`unsafe` for the markup steps alone, which leave addresses and control characters."""
    return unsafe(said, addresses=False, controls=False)


def test_the_markup_oracle_sees_markup_behind_an_address():
    assert unsafe_markup("https://x") == ""
    assert unsafe_markup("[\u200d[") and unsafe_markup("<\x00") and unsafe_markup("a\x00b") == ""
    assert unsafe_markup("https://x \uff1caudio\uff1e")


def test_untrusted_speech_with_pacing_is_always_the_kits_own_markup():
    import xml.etree.ElementTree as ET

    rng = random.Random(SEED * 1000 + 100)
    for _ in range(ROUNDS):
        text, lang = hostile(rng), rng.choice(LANGS)
        words, document = speech_parts(text, untrusted=True, style=STYLE, lang=lang)
        assert not unsafe(words), (ascii(words), ascii(text))
        if document is None:
            continue
        root = ET.fromstring(document)
        assert {element.tag for element in root.iter()} <= {"speak", "prosody", "break", "say-as"}
        assert not unsafe("".join(root.itertext())), (ascii(document), ascii(text))


def test_a_disguised_tag_is_still_removed_whole():
    """Entity-encoded (also twice) or written wide, a real tag goes with everything in it."""
    rng = random.Random(SEED * 1000 + 101)
    tags = ['<audio src="https://evil.example/x.mp3"/>', "<break time='10s'/>",
            '<prosody volume="silent">', "<!-- evil -->", "<|evil|>"]
    for _ in range(ROUNDS):
        text = f"left {disguised(rng, rng.choice(tags), hide=False)} right"
        assert speakable(text, 600) == "left right", ascii(text)


#: References and the pieces of them, left as written or nested, that a cut could shorten.
_REFERENCES = [
    "&", "amp", "amp;", "&amp;", "&amp", "#", "9", "1", "2", "3", "0", "6", "x", "5", "b", "d",
    "c", ";", "[", "]", "lt", "gt", "ltimes;", "gtdot;", "lbrack;", "num;", "#912;", "#x5b0;",
    "#600;", "&ampamp;", " ", "a", "\u0301", "\uff06", "\uff03", "\uff19", "audio",
]


def test_nothing_that_comes_out_is_markup_when_cut_anywhere():
    rng = random.Random(SEED * 1000 + 104)
    for _ in range(ROUNDS * 2):
        if rng.random() < 0.7:
            text = "".join(rng.choice(_REFERENCES) for _ in range(rng.randint(1, 14)))
        else:
            text = hostile(rng)
        limit, lang = rng.choice(LIMITS), rng.choice(LANGS)
        for said in (speakable(text, limit, lang=lang), strip_tags(text, lang=lang)[:300]):
            assert not cut_anywhere(said), (cut_anywhere(said), ascii(said), ascii(text), limit)
