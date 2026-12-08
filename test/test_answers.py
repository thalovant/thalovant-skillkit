"""`answers`: strict reading of replies, and the one loose one."""
from __future__ import annotations

import json
from pathlib import Path

import pytest

from thalovant_skillkit import answers

DATA = Path(answers.__file__).parent / "answer_words"
CHOICES = ["Inception", "Interstellar", "The Dark Knight", "The Dark Tower"]
KEYS = {"yes", "no", "repeat", "stop", "skip", "dont_know", "filler", "prefix", "suffix",
        "not_an_answer", *(f"letter_{n}" for n in range(1, 5)),
        *(f"choice_{n}" for n in range(1, 5))}


@pytest.mark.parametrize("lang", answers.languages())
def test_every_locale_has_every_list(lang):
    words = json.loads((DATA / lang / "words.json").read_text(encoding="utf-8"))
    assert set(words) == KEYS and all(words.values())


@pytest.mark.parametrize("lang", answers.languages())
def test_the_first_line_of_each_kind_reads_as_that_kind(lang):
    for kind in ("yes", "no", "repeat", "skip", "dont_know", "stop"):
        assert answers.reply_kind(answers.phrase(kind, lang), lang, (kind,)) == kind
    for index in range(4):
        for key in (f"letter_{index + 1}", f"choice_{index + 1}"):
            assert answers.choice_index(answers.phrase(key, lang), list("wxyz"), lang) == index


def test_a_language_without_words_reads_nothing():
    assert answers.words("yes", "xx-XX") == ()
    assert answers.phrase("yes", "xx-XX") is None
    assert answers.reply_kind("yes", "xx-XX") is None
    assert answers.choice_index("b", CHOICES, "xx-XX") is None
    assert answers.near_miss("incepshun", "xx-XX", CHOICES) is False


@pytest.mark.parametrize("said,expected", [
    ("yes", True), ("yes please", True), ("um yes", True), ("nope", False), ("no", False),
    ("it is", True), ("yes set a timer", None), ("no music please stop", None), ("", None),
])
def test_yes_and_no(said, expected):
    assert answers.yes_no(said, "en-US") is expected


def test_french_yes_no_and_regional_words():
    assert answers.yes_no("oui", "fr-FR") is True
    assert answers.yes_no("non", "fr-BE") is False
    assert answers.words("yes", "en-GB") != () and answers.words("yes", "zh-SG") != ()


@pytest.mark.parametrize("said,kind", [
    ("repeat", "repeat"), ("can you repeat that please", "repeat"), ("skip", "skip"),
    ("i don't know", "dont_know"), ("i dont know", "dont_know"), ("enough", "stop"),
    ("stop the music", None), ("skip to the next song", None),
    ("set a timer for five minutes", None),
])
def test_control_words_are_the_whole_utterance(said, kind):
    assert answers.reply_kind(said, "en-US") == kind


def test_only_the_kinds_asked_for_are_read():
    assert answers.reply_kind("next", "en-US", ("yes", "no")) is None
    assert answers.reply_kind("yes", "en-US", ("repeat",)) is None


@pytest.mark.parametrize("said,index", [
    ("b", 1), ("the second one", 1), ("number three", 2), ("i think it's c please", 2),
    ("the last one", 3), ("inception", 0), ("was it inception", 0), ("dark knight", 2),
    ("interstellar i think", 1), ("the dark", None), ("set a timer for five minutes", None),
    ("turn on the lights", None), ("", None),
])
def test_choices_by_letter_ordinal_number_and_text(said, index):
    assert answers.choice_index(said, CHOICES, "en-US") == index


def test_a_number_inside_a_request_is_no_answer():
    assert answers.choice_index("set a timer for five minutes", ["5", "10", "15"], "en-US") is None
    assert answers.choice_index("five", ["5", "10", "15"], "en-US") == 0


def test_years_are_found_by_their_number_only_when_asked_for():
    years = [("1999", "nineteen ninety-nine"), ("2001",), ("2010",), ("1984",)]
    assert answers.choice_index("nineteen ninety nine", years, "en-US", years=True) == 0
    assert answers.choice_index("i think 2010", years, "en-US", years=True) == 2
    assert answers.choice_index("1850", years, "en-US", years=True) is None


def test_letters_and_ordinals_stop_where_the_choices_do():
    three = CHOICES[:3]
    assert answers.choice_index("d", three, "en-US") is None
    assert answers.choice_index("the last one", three, "en-US") is None
    assert answers.choice_index("the last one", CHOICES + ["Dunkirk"], "en-US") is None
    assert answers.choice_index("c", three, "en-US") == 2
    assert answers.choice_index("b", [], "en-US") is None


def test_roman_and_spoken_numbers_name_the_same_title():
    assert answers.choice_index("rocky two", ["Rocky", "Rocky II", "Jaws", "Alien"],
                                "en-US") == 1


@pytest.mark.parametrize("said,after_a_wake_word", [
    ("the dark", True), ("dark nights", True), ("incept shun", False), ("dark night time", False),
    ("incepshun", False),
])
def test_a_misheard_or_ambiguous_answer_is_a_near_miss(said, after_a_wake_word):
    assert answers.choice_index(said, CHOICES, "en-US") is None
    assert answers.near_miss(said, "en-US", CHOICES, answering=True)
    assert answers.near_miss(said, "en-US", CHOICES) is after_a_wake_word


@pytest.mark.parametrize("said", [
    "set a timer for five minutes", "turn on the lights", "stop the music", "what time is it",
    "volume up", "tell me a joke", "play some music", "good morning", "thank you",
    "what is the weather like in london today", "b", "inception", "repeat", "yes", "",
])
@pytest.mark.parametrize("answering", [False, True])
def test_other_requests_and_clear_answers_are_not_near_misses(said, answering):
    assert not answers.near_miss(said, "en-US", CHOICES, answering=answering)


def test_answering_only_lowers_how_alike_it_must_be():
    loose = [s for s in ("incepshun", "internet", "stellar", "inside", "interview")
             if answers.near_miss(s, "en-US", CHOICES, answering=True)
             and not answers.near_miss(s, "en-US", CHOICES)]
    assert loose, "nothing is read differently in the answer window"
    long = "incepshun is what i would like to say now"
    assert not answers.near_miss(long, "en-US", CHOICES, answering=True)
    assert not answers.near_miss("turn on incepshun", "en-US", CHOICES, answering=True)


def test_a_choice_that_holds_a_request_word_can_still_be_misheard():
    radio = ["Radio Ga Ga", "Bohemian Rhapsody", "Under Pressure", "Somebody to Love"]
    assert answers.near_miss("radio gaga ga", "en-US", radio) or answers.choice_index(
        "radio gaga ga", radio, "en-US") == 0
    assert not answers.near_miss("turn on the radio", "en-US", radio, answering=True)


def test_phrases_can_be_missed_without_choices():
    assert answers.near_miss("haeds", "en-US", phrases=("heads", "tails"), answering=True)
    assert not answers.near_miss("lights", "en-US", phrases=("heads", "tails"), answering=True)


def test_french_requests_are_left_alone():
    choices = ["Le Parrain", "Les Affranchis", "Casino", "Heat"]
    for said in ("mets un minuteur de cinq minutes", "allume la lumière", "quelle heure est-il"):
        assert not answers.near_miss(said, "fr-FR", choices, answering=True)
    assert answers.near_miss("le parain du", "fr-FR", choices, answering=True) or \
        answers.choice_index("le parain du", choices, "fr-FR") == 0


@pytest.mark.parametrize("said,choice", [
    ("call mom", "Call of Duty"), ("call dad", "Call of Duty"),
    ("good morning", "Good Will Hunting"), ("good evening", "Good Will Hunting"),
    ("tv off", "The Office"), ("come here", "Cher"),
])
def test_a_command_that_sounds_a_little_like_a_choice_is_left_alone(said, choice):
    choices = [choice, "Gladiator", "Titanic", "Casino"]
    for answering in (False, True):
        assert not answers.near_miss(said, "en-US", choices, answering=answering)


@pytest.mark.parametrize("lang", ["zh-CN", "zh-TW"])
def test_a_yes_does_not_lose_a_word_and_become_repeat(lang):
    assert answers.reply_kind("\u662f\u554a", lang) in ("yes", None)


@pytest.mark.parametrize("said", ["the heating", "the time", "the car", "the window", "the phone"])
def test_a_shared_article_is_not_a_likeness(said):
    choices = ["The Wire", "The Crown", "The Mist", "The Thing"]
    for answering in (False, True):
        assert not answers.near_miss(said, "en-US", choices, answering=answering)


@pytest.mark.parametrize("said", ["la main", "le matin"])
def test_a_shared_french_article_is_not_a_likeness(said):
    choices = ["Le Parrain", "Les Dents de la mer", "La Haine", "Le D\u00eener de cons"]
    for answering in (False, True):
        assert not answers.near_miss(said, "fr-FR", choices, answering=answering)


@pytest.mark.parametrize("said", ["the god father", "the shining ring"])
def test_what_follows_a_shared_article_can_still_be_misheard(said):
    choices = ["The Godfather", "The Shining", "Jaws", "Alien"]
    assert answers.choice_index(said, choices, "en-US") is not None or \
        answers.near_miss(said, "en-US", choices, answering=True)


def test_a_shared_first_name_still_counts():
    choices = ["James Cameron", "Ridley Scott", "George Lucas", "Peter Jackson"]
    assert answers.near_miss("james camembert", "en-US", choices, answering=True)
