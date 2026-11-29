"""Seeded fuzzing of the cleaner: whatever goes in, what comes out is never markup, never
phoneme syntax, never a scheme address, and cleaning it again changes nothing."""

from __future__ import annotations

import os
import random
from collections import Counter

import pytest
from test_outside_cleaner import unsafe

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
    assert len(said) <= min(limit, READ_AT_MOST), context
    assert speakable(said, limit, lang=lang) == said, (ascii(said), context)
    assert speakable(said, READ_AT_MOST, lang=other) == said, (ascii(said), context, other)
    said.encode("utf-8")  # no lone surrogate: it can go on the bus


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


def unsafe_markup(said: str) -> str:
    """`unsafe` for the markup steps alone, which leave addresses and control characters."""
    return unsafe("".join(c if c.isprintable() else " " for c in said), addresses=False)


def test_the_markup_oracle_sees_markup_behind_an_address():
    assert unsafe_markup("https://x") == ""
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
