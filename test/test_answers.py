"""`answers`: strict reading of replies, and the one loose one."""
from __future__ import annotations

import json
from pathlib import Path

import pytest

from thalovant_skillkit import answers
from thalovant_skillkit.vocab import is_wordless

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


# -- 0.43.1: what a review of 0.43.0 found ------------------------------------

@pytest.mark.parametrize("said,choices,lang,index", [
    ("four", ["2", "4", "6", "8"], "en-US", 1),
    ("4", ["2", "4", "6", "8"], "en-US", 1),
    ("it's four", ["2", "4", "6", "8"], "en-US", 1),
    ("one", ["3", "1", "2"], "en-US", 1),
    ("one", ["three", "one", "two"], "en-US", 1),
    ("two", ["Four", "Three", "Two", "One"], "en-US", 2),
    ("4", ["four", "for", "fore", "4x4"], "en-US", 0),
    ("quatre", ["2", "4", "6", "8"], "fr-FR", 1),
    ("deux", ["3", "2", "1", "4"], "fr-FR", 1),
    # A number that is no choice is not an ordinal either, where the choices are numbers.
    ("one", ["1999", "2001", "1984", "2010"], "en-US", None),
    # "Number four" is the number too, not the fourth.
    ("number two", ["2", "4", "6", "8"], "en-US", 0),
    ("number four", ["2", "4", "6", "8"], "en-US", 1),
    ("la cuatro", ["2", "4", "6", "8"], "es-ES", 1),
    # Nor is it a misheard choice.
    ("one", ["2", "Once", "3"], "en-US", None),
    # An ordinal or a letter still is.
    ("the second one", ["2", "4", "6", "8"], "en-US", 1),
    ("the first one", ["2", "4", "6", "8"], "en-US", 0),
    ("the last one", ["2", "4", "6", "8"], "en-US", 3),
    ("la dernière", ["2", "4", "6", "8"], "fr-FR", 3),
    ("un", ["2", "4", "6", "8"], "fr-FR", None),
    ("b", ["2", "4", "6", "8"], "en-US", 1),
    ("two", CHOICES, "en-US", 1),
])
def test_a_choice_that_is_a_number_is_named_by_that_number(said, choices, lang, index):
    assert answers.choice_index(said, choices, lang) == index


@pytest.mark.parametrize("said,choices,lang", [
    ("fourth", list("vwxyz"), "en-US"), ("the fourth one", list("vwxyz"), "en-US"),
    ("la quatrième", list("vwxyz"), "fr-FR"),
    ("第四個", ["甲", "乙", "丙", "丁", "戊"], "zh-TW"),
])
def test_the_fourth_is_the_fourth_of_five_and_the_last_is_not(said, choices, lang):
    assert answers.choice_index(said, choices, lang) == 3
    assert answers.choice_index("the last one", list("vwxyz"), "en-US") is None
    assert answers.choice_index("the last one", list("wxyz"), "en-US") == 3


MOVIES = ["The Godfather", "Titanic", "Inception", "The Office"]


@pytest.mark.parametrize("said", [
    "not titanic", "it's not titanic", "is it not titanic", "anything but titanic",
    "who directed titanic", "play titanic", "play the office", "turn off the office lights",
    "turn on the office", "skip titanic", "what is inception", "never titanic",
    "not the godfather", "it's not the godfather",
])
def test_a_request_or_a_refusal_around_a_choice_is_no_answer(said):
    assert answers.choice_index(said, MOVIES, "en-US") is None


@pytest.mark.parametrize("said", [
    "pas titanic", "c'est pas titanic", "ce n'est pas titanic", "joue titanic",
    "lance titanic", "pas la haine", "pas le parrain",
])
def test_a_french_request_or_refusal_around_a_choice_is_no_answer(said):
    choices = ["Le Parrain", "Titanic", "Inception", "La Haine"]
    assert answers.choice_index(said, choices, "fr-FR") is None


@pytest.mark.parametrize("said,index", [
    ("titanic", 1), ("i think it's titanic", 1), ("the office please", 3),
    ("is it inception", 2), ("godfather", 0), ("the god father", 0),
])
def test_the_words_around_an_answer_and_a_misheard_one_still_count(said, index):
    assert answers.choice_index(said, MOVIES, "en-US") == index


def test_a_year_refused_or_inside_a_request_is_no_answer():
    years = ["1999", "2001", "2010", "1984"]
    assert answers.choice_index("not 1999", years, "en-US", years=True) is None
    assert answers.choice_index("play 1999", years, "en-US", years=True) is None
    assert answers.choice_index("i think it's 2010", years, "en-US", years=True) == 2


@pytest.mark.parametrize("lang", ["fr-FR", "fr-CA"])
@pytest.mark.parametrize("said", [
    "oui non", "ouais non", "si non", "absolument non", "carrément non", "oui non peut-être",
])
def test_a_french_yes_followed_by_non_is_no_yes(said, lang):
    assert answers.yes_no(said, lang) is None


@pytest.mark.parametrize("lang", ["fr-FR", "fr-CA"])
def test_french_yes_and_no_with_their_courtesies_still_read(lang):
    assert answers.yes_no("oui s'il te plaît", lang) is True
    assert answers.yes_no("euh oui", lang) is True
    assert answers.yes_no("non", lang) is False
    assert answers.yes_no("non stp", lang) is False


def test_no_language_takes_a_no_off_a_reply_as_a_courtesy():
    for lang in answers.languages():
        for no in answers.words("no", lang):
            for yes in answers.words("yes", lang)[:3]:
                said = f"{yes}{'' if is_wordless(lang) else ' '}{no}"
                assert answers.yes_no(said, lang) is not True, (lang, said)


@pytest.mark.parametrize("said,lang", [
    ("zagotovo prosim", "sl-SI"), ("呃是啊", "zh-CN"),
])
def test_a_yes_with_a_courtesy_after_it_is_a_yes_not_a_repeat(said, lang):
    assert answers.reply_kind(said, lang) == "yes"


def test_kinds_may_be_an_iterator():
    assert answers.reply_kind("yes", "en-US", iter(("yes", "no"))) == "yes"
    assert answers.reply_kind("no", "en-US", (kind for kind in ("yes", "no"))) == "no"


def test_a_language_without_words_does_not_read_a_choice_by_its_text_either():
    assert answers.choice_index("Inception", ["Inception"], "xx-XX") is None
    assert answers.choice_index("Inception", ["Inception"], "en-US") == 0


def test_a_phrase_said_as_it_is_is_no_near_miss():
    for answering in (False, True):
        assert not answers.near_miss("heads", "en-US", phrases=("heads", "tails"),
                                     answering=answering)
        assert not answers.near_miss("tails please", "en-US", phrases=("heads", "tails"),
                                     answering=answering)
    assert answers.near_miss("haeds", "en-US", phrases=("heads", "tails"), answering=True)


@pytest.mark.parametrize("said", [
    "the titanic", "yes titanic", "yeah titanic", "titanic yeah", "titanic of course",
    "i'd go with titanic", "let's go with titanic", "how about titanic", "my guess is titanic",
    "titanic obviously", "it has to be titanic", "the movie titanic", "titanic isn't it",
])
def test_an_ordinary_answer_with_the_words_people_put_around_it_counts(said):
    assert answers.choice_index(said, MOVIES, "en-US") == 1
    assert answers.choice_index(said.replace("titanic", "jaws") + " definitely",
                                ["Jaws", "Alien", "Heat", "Up"], "en-US") == 0


@pytest.mark.parametrize("said,lang", [
    ("je dirais titanic", "fr-FR"), ("titanic bien sûr", "fr-FR"),
    ("ich sage titanic", "de-DE"), ("titanic natürlich", "de-DE"),
    ("yo diría titanic", "es-ES"), ("titanic claro", "es-ES"),
    ("direi titanic", "it-IT"), ("titanic ovviamente", "it-IT"),
    ("eu diria titanic", "pt-BR"), ("titanic claro", "pt-BR"),
    ("ik zeg titanic", "nl-NL"), ("titanic natuurlijk", "nl-NL"),
])
def test_the_words_around_an_answer_count_in_other_languages_too(said, lang):
    assert answers.choice_index(said, MOVIES, lang) == 1


@pytest.mark.parametrize("said,lang", [
    ("in 1999", "en-US"), ("the year 1999", "en-US"), ("it was in 1999", "en-US"),
    ("en 1999", "fr-FR"),
])
def test_a_year_said_with_in_or_the_year_counts(said, lang):
    years = ["1984", "1999", "2001", "2010"]
    assert answers.choice_index(said, years, lang, years=True) == 1
    assert answers.choice_index("not 1999", years, "en-US", years=True) is None


@pytest.mark.parametrize("said,choices,lang", [
    ("the never ending story", ["The NeverEnding Story", "Labyrinth", "Willow", "Legend"],
     "en-US"),
    ("finding never land", ["Finding Neverland", "Hook", "Peter Pan", "Pan"], "en-US"),
    ("no body", ["Nobody", "John Wick", "Taken", "Commando"], "en-US"),
    ("not in hill", ["Notting Hill", "Love Actually", "About Time", "Sliding Doors"], "en-US"),
    ("don't look up", ["Dont Look Up", "Contagion", "Vice", "Arrival"], "en-US"),
    ("paradis perdu", ["Le Paradis perdu", "Candide", "Germinal", "Nana"], "fr-FR"),
    ("pas de calais", ["Le Pas de Calais", "Nord", "Somme", "Oise"], "fr-FR"),
    ("a sangre frio", ["A sangre fría", "Psicosis", "Vértigo", "Rebeca"], "es-ES"),
    ("mis saigon", ["Miss Saigon", "Cats", "Evita", "Chicago"], "nl-NL"),
    ("falsch bewegung", ["Falsche Bewegung", "Paris, Texas", "Heimat", "Alice"], "de-DE"),
    ("muito barulho por nada", ["Muito Barulho por Nada", "Hamlet", "Otelo", "Macbeth"],
     "pt-BR"),
    ("na dal", ["Nadal", "Federer", "Djokovic", "Murray"], "pt-BR"),
    ("ma ma mia", ["Mamma mia", "Cats", "Evita", "Chicago"], "it-IT"),
    ("少年ジャンプない", ["少年ジャンプ", "マガジン", "サンデー", "チャンピオン"], "ja-JP"),
])
def test_a_refusal_word_that_is_part_of_the_choice_is_no_refusal(said, choices, lang):
    assert answers.choice_index(said, choices, lang) == 0


def test_a_refusal_word_is_a_whole_word_of_more_than_one_letter():
    for lang in answers.languages():
        refusals = answers._refusals(lang)
        if not is_wordless(lang):
            assert all(len(word) > 1 for word in refusals), lang
    assert "t" not in answers._refusals("en-US")
    assert "ma" not in answers._refusals("it-IT")


@pytest.mark.parametrize("said,choices,lang", [
    ("the dark", ["The Dark Knight", "The Dark Tower"], "en-US"),
])
def test_a_phrase_said_exactly_is_no_near_miss_even_when_two_choices_hold_it(said, choices,
                                                                             lang):
    assert not answers.near_miss(said, lang, choices, phrases=(said,))


@pytest.mark.parametrize("said,lang", [
    ("four", "en-US"), ("number four", "en-US"), ("quatre", "fr-FR"), ("vier", "de-DE"),
    ("cuatro", "es-ES"), ("quattro", "it-IT"), ("quatro", "pt-BR"), ("vier", "nl-NL"),
])
def test_a_number_word_names_a_number_choice_whatever_the_number_parser(said, lang):
    """The hub's ovos-number-parser 0.31.8a1 reads none of these but English: the
    kit's own number lines are read before it is asked."""
    assert answers.choice_index(said, ["2", "4", "6", "8"], lang) == 1


@pytest.mark.parametrize("said,index", [
    ("nineteen ninety nine", 0), ("nineteen ninety-nine", 0), ("twenty ten", 3),
    ("it was nineteen eighty four", 2),
])
@pytest.mark.parametrize("years", [False, True])
def test_a_year_said_in_halves_is_that_year(said, index, years):
    assert answers.choice_index(said, ["1999", "2001", "1984", "2010"], "en-US",
                                years=years) == index


def test_a_refusal_beside_the_choice_word_it_is_part_of_still_refuses():
    films = ["The Notebook", "Titanic", "Inception", "Jaws"]
    assert answers.choice_index("not the notebook", films, "en-US") is None
    assert answers.choice_index("the notebok", films, "en-US") == 0
    assert answers.choice_index("never let me goh", ["Never Let Me Go", "Jaws", "Up", "Heat"],
                                "en-US") == 0


def test_a_word_for_first_is_no_number_one():
    """Thai lists "ข้อแรก" (first) and "ข้อหนึ่ง" (number one) beside "ข้อ 1"."""
    assert answers.choice_index("แรก", ["2", "1", "6", "8"], "th-TH") == 0
    assert answers.choice_index("สี่", ["2", "4", "6", "8"], "th-TH") == 1
