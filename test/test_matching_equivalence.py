"""The fast vocabulary match must answer exactly as the plain definition does.

`term_pattern` is the definition of a match and `candidate_langs` plus
`first_match` the definition of which term wins. `contains_term` and the
`SkillResources` matchers take shorter routes to the same answers.
"""
from __future__ import annotations

import random
import re
import sys
import time
import unicodedata

import pytest

from thalovant_skillkit import (
    SkillResources,
    contains_term,
    first_match,
    fold,
    matching_rules,
    strip_accents,
    term_pattern,
    vocab,
)
from thalovant_skillkit.text import KEPT_MARKS, WORD_CHAR

# Word characters, marks that are and are not part of a word, and what separates words.
_ALPHABET = list("abz09_ -'’.,é天気かがकिी्खกั़゙่́‍ \U00010400")


def _noise(rng, longest):
    return "".join(rng.choice(_ALPHABET) for _ in range(rng.randrange(longest)))


@pytest.mark.parametrize("lang", ["en-US", "fr-FR", "fi-FI", "tr-TR", "hi-IN", "ja-JP"])
def test_contains_term_is_the_pattern_search(lang):
    rng = random.Random(lang)
    separated, inflection = matching_rules(lang)
    found = 0
    for _ in range(600):
        term = _noise(rng, 5) or "log"
        text = rng.choice(["", " ", "-"]).join(
            rng.choice([term, term + _noise(rng, 7), _noise(rng, 3) + term, term * 3,
                        term[:-1], _noise(rng, 8)])
            for _ in range(rng.randrange(1, 6)))
        wanted = bool(text) and (bool(term_pattern(term, inflection).search(text))
                                 if separated else term in text)
        assert contains_term(text, term, lang) is wanted, (text, term)
        found += wanted
    assert found > 50


@pytest.mark.parametrize("text, term", [
    ("podcast pod", "pod"),          # an early failure must not hide a later match
    ("aaa a", "a"),
    ("xlog-in", "log"),
    ("x log in", "log in"),
    ("log inlog in", "log in"),
    ("a'sx 's", "'s"),               # a term that begins with a separator
    ("--x -", "-"),
    ("बिकना कना", "कना"),
    ("logsssss log", "log"),
])
def test_overlapping_and_repeated_occurrences(text, term):
    for inflection in range(5):
        assert vocab._begins_a_word(text, term, inflection) is bool(
            term_pattern(term, inflection).search(text)), inflection


def test_matching_compiles_no_pattern_per_term():
    before = term_pattern.cache_info()
    for index in range(200):
        contains_term(f"say never-compiled-{index} now", f"never-compiled-{index}")
        contains_term("something else entirely", f"never-compiled-{index}")
    assert term_pattern.cache_info() == before


def test_a_long_unbroken_word_is_still_one_pass():
    text = "a" * 200_000
    started = time.perf_counter()
    assert not contains_term(text, "a")
    assert not contains_term(text, "aaaa")
    assert time.perf_counter() - started < 1.0


def _tree(root, files):
    for (lang, name), lines in files.items():
        path = root / lang / "vocab"
        path.mkdir(parents=True, exist_ok=True)
        (path / f"{name}.voc").write_text("\n".join(lines) + "\n", encoding="utf-8")
    return SkillResources(root)


@pytest.fixture
def regional(tmp_path):
    return _tree(tmp_path, {
        ("en-US", "topic"): ["news", "log", "local news", "café", "Cafe", "tin", "can"],
        ("en-GB", "topic"): ["news", "telly", "local news", "log", "tin can", "lift"],
        ("en-AU", "topic"): ["telly", "arvo", "local news today", "news"],
        ("fr-FR", "topic"): ["nouvelles", "news", "journal"],
        ("ja-JP", "topic"): ["天気", "ニュース"],
        ("en-GB", "regional-only"): ["biscuit"],
    })


def _reference(resources, name, utterance, lang):
    """The loop as it was: every candidate, every one of its lines."""
    text = fold(utterance)
    if not text:
        return False, "", ""
    resolved = resources.lang(lang)
    for candidate in resources.candidate_langs(lang):
        terms = [folded for folded in map(fold, resources.lines(candidate, "vocab", f"{name}.voc"))
                 if folded]
        found = first_match(text, terms, resolved)
        if found:
            return True, found, candidate
    return False, "", ""


def test_regional_vocabularies_answer_as_the_candidate_loop_does(regional):
    said = ["", "the local news today", "tin can", "a tin", "can I", "LOG on", "logs", "logging in",
            "podcast", "the telly this arvo", "un journal", "les nouvelles locales", "un CAFÉ",
            "biscuits", "今日の天気とニュース", "nothing here", "lift off the local newsroom"]
    for name in ("topic", "regional-only", "missing"):
        for lang in (None, "en-US", "en-GB", "en-AU", "en-IN", "fr-CA", "ja-JP", "de-DE", "junk!"):
            for utterance in said:
                match, term, candidate = _reference(regional, name, utterance, lang)
                key = (name, lang, utterance)
                assert regional.voc_match(name, utterance, lang) is match, key
                assert regional.voc_term(name, utterance, lang) == term, key
                assert regional.voc_match_lang(name, utterance, lang) == candidate, key


def test_changed_files_are_read_again_after_clear_cache(regional):
    assert not regional.voc_match("topic", "gardening", "en-GB")
    (regional.root / "en-AU/vocab/topic.voc").write_text("garden\n", encoding="utf-8")
    assert not regional.voc_match("topic", "gardening", "en-GB")
    regional.clear_cache()
    assert regional.voc_term("topic", "gardening", "en-GB") == "garden"
    assert regional.voc_match_lang("topic", "gardening", "en-GB") == "en-AU"


def test_the_term_cache_is_bounded(regional):
    for index in range(1100):
        regional.voc_match(f"missing-{index}", "hello", "en-US")
        assert len(regional._terms_cache) <= 1024
    assert regional.voc_match("topic", "the news", "en-US")


def test_many_language_tags_share_one_entry(regional):
    for lang in ("en-US", "en-us", "en_US"):
        regional.voc_match("topic", "the news", lang)
    assert len(regional._terms_cache) == 1


def test_an_unreadable_later_file_does_not_hide_an_earlier_match(tmp_path):
    resources = _tree(tmp_path, {("en-GB", "topic"): ["telly"]})
    broken = tmp_path / "en-US" / "vocab"
    broken.mkdir(parents=True)
    (broken / "topic.voc").write_bytes(b"caf\xe9\n")  # not UTF-8
    assert resources.candidate_langs("en-GB") == ("en-GB", "en-US")
    for _ in range(2):
        assert resources.voc_match("topic", "the telly", "en-GB")
        assert resources.voc_term("topic", "the telly", "en-GB") == "telly"
        with pytest.raises(UnicodeDecodeError):
            resources.voc_match("topic", "no match here", "en-GB")


def _stripped(text):
    return "".join(c for c in unicodedata.normalize("NFKD", text or "")
                   if c in KEPT_MARKS or not unicodedata.combining(c))


def test_strip_accents_shortcut_changes_nothing():
    rng = random.Random(7)
    samples = ["", None, "plain words", "café", "Å½ﬁ²", "é", "が", "खेल", "ज़", "한국어"]
    samples += [_noise(rng, 20) for _ in range(2000)]
    for text in samples:
        assert strip_accents(text) == _stripped(text), repr(text)


@pytest.mark.parametrize("words", ["plain", "天気", "café"])
def test_strip_accents_returns_a_plain_string(words):
    class Marked(str):
        pass

    assert type(strip_accents(Marked(words))) is str


def test_a_first_match_over_a_large_vocabulary_is_cheap(tmp_path):
    """The first sentence must not pay a pattern compile for every line."""
    resources = _tree(tmp_path, {("en-US", "big"): [f"coldterm{i} phrase" for i in range(2000)]})
    started = time.perf_counter()
    assert not resources.voc_match("big", "tell me something about the town today", "en-US")
    # One compile per term took well over a second; reading and folding takes milliseconds.
    assert time.perf_counter() - started < 0.5


def test_word_char_is_word_characters_and_the_kept_marks_and_nothing_else():
    """Its marks are written as ranges; a range must not take in a neighbour."""
    word_char, word = re.compile(WORD_CHAR), re.compile(r"\w")
    wrong = [hex(point) for point in range(sys.maxunicode + 1)
             if bool(word_char.match(chr(point)))
             != (chr(point) in KEPT_MARKS or bool(word.match(chr(point))))]
    assert wrong == []
