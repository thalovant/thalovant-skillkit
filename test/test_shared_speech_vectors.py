"""The connector spec's shared speech vectors: the hub-side cleaner (`clean_speech`) and this one
(`speakable`) are held to the same corpus.

The spec is private and not on an index, so CI cannot install it: its `vectors/speech.json` is
copied into `test/fixtures/connector_spec/` (spec 0.7.0, main at b1372f5, file last changed in
e1e6c3c) and read from there. An installed spec is read instead, so a newer one is checked where it
is present. Copy the file again when the spec changes it.

A spec from 0.7.0 says comparisons in words as this cleaner does: its `cases` are cleaned with no
language and its `lang_cases` with the `lang` they name, except those it marks `"kit": false`. An
older spec drops comparisons, and the case that differs for that reason is listed here, as is the
case where this cleaner is deliberately stricter than the spec."""

import json
from importlib import resources
from pathlib import Path

import pytest

from thalovant_skillkit.safety import speakable
from thalovant_skillkit.ssml import strip_tags

COPY = Path(__file__).parent / "fixtures" / "connector_spec" / "speech.json"


def _vectors() -> dict:
    try:
        text = (
            (resources.files("thalovant_connector_spec") / "vectors" / "speech.json")
            .read_text(encoding="utf-8")
        )
    except (ModuleNotFoundError, FileNotFoundError, OSError):
        text = COPY.read_text(encoding="utf-8")
    return json.loads(text)


VECTORS = _vectors()
CASES = VECTORS.get("cases", [])
#: Everything this cleaner is held to.
HELD = [case for case in CASES + VECTORS.get("lang_cases", []) if case.get("kit", True)]
#: By case name, for a spec before 0.7.0 (it has no `lang_cases`).
SAID_IN_WORDS_HERE = {} if "lang_cases" in VECTORS else {
    "a comparison is words": "5 less than 6 and 7 greater than 3",
}
#: By case name, where this cleaner takes off more than the spec expects. A noncharacter between
#: "http:" and "//" is a gap the spec keeps the slashes across; the kit still reads an address
#: there and takes the slashes off with it (`test_a_mark_between_the_colon_and_the_slashes_...`).
#: Reported to the spec rather than loosened here.
STRICTER_HERE = {
    "an address with a noncharacter between": "see http: evil.example/a",
}


def test_the_vectors_were_found():
    assert len(CASES) >= 27
    assert COPY.is_file()


def test_the_stricter_cases_are_still_in_the_spec():
    names = {case["name"] for case in HELD}
    assert set(STRICTER_HERE) <= names, "a case listed as stricter here left the spec"


@pytest.mark.parametrize("case", HELD, ids=[c["name"] for c in HELD])
def test_speakable_gives_what_the_shared_vector_expects(case):
    said = speakable(case["input"], case.get("limit", 120), lang=case.get("lang"))
    name = case["name"]
    assert said == STRICTER_HERE.get(name, SAID_IN_WORDS_HERE.get(name, case["expect"]))


@pytest.mark.parametrize("case", CASES, ids=[c["name"] for c in CASES])
def test_strip_tags_never_returns_markup_for_any_vector(case):
    said = strip_tags(case["input"])
    assert "<" not in said and ">" not in said


def test_a_long_fold_is_bounded_after_it_not_only_before_it():
    """U+FDFA becomes eighteen characters under NFKC (82 ms in the spec): what is looked at stays
    within the read limit after each fold."""
    import time

    from thalovant_skillkit.safety import READ_AT_MOST

    started = time.perf_counter()
    for text in ("\ufdfa" * READ_AT_MOST, "&#xfdfa;" * 400 + "\ufdfa" * 2000):
        assert len(speakable(text, 100000)) <= READ_AT_MOST
        assert len(strip_tags(text)) <= READ_AT_MOST
    assert time.perf_counter() - started < 0.5


def test_a_mark_between_the_colon_and_the_slashes_still_breaks_the_address():
    assert speakable("see http:\u0338//evil.example/a now") == "see http \u0338 evil.example a now"
    assert "/" not in speakable("http:\u0301//x") and ":" not in speakable("http:\u0301//x")
    assert speakable("at 10:30 and a/b") == "at 10:30 and a/b"        # no address, nothing removed


def test_a_numeric_entity_with_thousands_of_digits_cannot_reach_the_int_limit():
    """int() refuses more than 4300 digits; the read limit (2400) keeps every entity below it,
    and the kit's own entity reader refuses a long number before `int` sees it."""
    hostile = "&#" + "9" * 5000
    assert len(speakable(hostile)) <= 120 and len(strip_tags(hostile)) <= 2400
