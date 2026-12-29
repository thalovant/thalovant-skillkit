"""The one cleaner for outside text (0.41.0): what it must say, keep, and never return."""

from __future__ import annotations

import html
import re
import time
import unicodedata

import pytest

from thalovant_skillkit.safety import READ_AT_MOST, contains_url, speakable, strip_markup
from thalovant_skillkit.speech import speak_to
from thalovant_skillkit.ssml import (
    SpeechStyle,
    looks_like_ssml,
    pause,
    say,
    speech_parts,
    strip_tags,
    to_plain,
    validate,
)
from thalovant_skillkit.testing import FakeBus, message

#: The languages Thalovant Voice speaks (its `locale/` list, 31 locales).
VOICE = (
    "ar-SA bn-BD cs-CZ da-DK de-DE el-GR en-US es-ES fa-IR fi-FI fr-FR he-IL hi-IN hu-HU id-ID "
    "it-IT ja-JP ko-KR nb-NO nl-NL pl-PL pt-BR ro-RO ru-RU sv-SE th-TH tr-TR uk-UA vi-VN zh-CN "
    "zh-TW"
).split()
#: Locales the skills ship beyond those.
SKILLS_TOO = (
    "an-ES ast-ES az-AZ bg-BG ca-ES et-EE eu-ES gl-ES hr-HR lt-LT lv-LV ms-MY oc-FR sk-SK sl-SI "
    "sw-KE sv-FI de-AT de-CH en-GB fr-CA fr-BE es-MX pt-PT pt-AO nl-BE zh-SG"
).split()


def unsafe(said: str, *, addresses: bool = True, controls: bool = True) -> str:
    """What of `said` a speech engine or a screen could read as markup, phonemes or an address,
    in any fold; "" when nothing is."""
    kept = "".join(
        c for c in said
        if not (ord(c) & 0xFFFE == 0xFFFE or 0xFDD0 <= ord(c) <= 0xFDEF
                or c in "\u115f\u1160\u2065\u3164\uffa0" or 0xFFF0 <= ord(c) <= 0xFFF8
                or 0xE0000 <= ord(c) <= 0xE0FFF)
    )
    for form, text_in in (("NFC", said), ("NFKC", said), ("NFD", said), ("NFKD", said),
                          ("NFKD", kept)):
        folded = unicodedata.normalize(form, text_in)
        bare = "".join(
            c for c in folded
            if unicodedata.category(c)[0] != "M" and unicodedata.category(c) not in ("Cf", "Cn")
        )
        for text in (folded, bare):
            if addresses and re.search(
                    r"(?<![\w:./\\])\\\\(?:[\w\-]+\.)+[A-Za-z]{2}", text, re.ASCII):
                return f"{form}: a network path"
            if addresses and re.search(r"(?i)(https?|ftps?|wss?|file):(?=/*\\)[/\\]{2}", text):
                return f"{form}: a scheme with backslashes"
            for needle in ("<", ">", "[[", "]]", "://")[: 5 if addresses else 4]:
                if needle in text:
                    return f"{form}: {needle!r}"
    if not controls:
        return ""
    if any(unicodedata.category(c) in ("Cs", "Co") for c in said):
        return "a surrogate or private-use character"
    if any(unicodedata.category(c) == "Cc" for c in said):
        return "a control character"
    return ""


# -- 1. comparisons are words ----------------------------------------------------------------


@pytest.mark.parametrize(
    "text, said",
    [
        # the number after the sign, also behind its sign, a currency, "about" or a mark
        ("never > 60 °C", "never greater than 60 °C"),
        ("never >60°C", "never greater than 60°C"),
        ("< 5 minutes", "less than 5 minutes"),
        ("keep it <= 4 and >= 2", "keep it less than or equal to 4 and greater than or equal to 2"),
        ("x < -5", "x less than -5"),
        ("x < -$5", "x less than -$5"),
        ("x < \u2212 5", "x less than \u2212 5"),
        ("-5 > x", "-5 greater than x"),
        ("x<-5", "x less than -5"),
        ("x < \u22125", "x less than \u22125"),
        ("temperature < \u201320 °C", "temperature less than \u201320 °C"),
        ("x > +5", "x greater than +5"),
        ("x < \u00b15", "x less than \u00b15"),
        ("< \u223c60", "less than \u223c60"),
        ("< \u301c60", "less than \u301c60"),
        ("~<5 ms", "~ less than 5 ms"),
        ("\u2265 $5", "greater than or equal to $5"),
        ("costs < $5", "costs less than $5"),
        ("< \u00a3 5", "less than \u00a3 5"),
        ("> US$5", "greater than US$5"),
        ("> USD 100 is expensive", "greater than USD 100 is expensive"),
        ("> Rs. 500", "greater than Rs. 500"),
        ("> pH 7", "greater than pH 7"),
        ("> .5", "greater than .5"),
        ("(<5%)", "(less than 5%)"),
        ("> (60)", "greater than (60)"),
        ("keep it < **60** °C", "keep it less than **60** °C"),
        ("> \u201e60\u201c", "greater than \u201e60\u201c"),
        ("> \u301060\u3011", "greater than \u301060\u3011"),
        ("> \u201c60\u201d", "greater than \u201c60\u201d"),
        ("|>60|", "| greater than 60|"),
        ("> 3 people", "greater than 3 people"),
        ("> \u221e", "greater than \u221e"),
        ("Temp: >60", "Temp: greater than 60"),
        # the number before the sign, also with its unit
        ("5 > x", "5 greater than x"),
        ("5 mg < dose", "5 mg less than dose"),
        ("100% > x", "100% greater than x"),
        ("60 \u00b0C > limit", "60 \u00b0C greater than limit"),
        ("5 million euros > budget", "5 million euros greater than budget"),
        ("US$5 > x", "US$5 greater than x"),
        ("5 USD < price", "5 USD less than price"),
        ("(5) > x", "(5) greater than x"),
        ("**5** > x", "**5** greater than x"),
        ("\u201c60\u201d > x", "\u201c60\u201d greater than x"),
        ("1,000 > x", "1,000 greater than x"),
        ("time 10:30 > x", "time 10:30 greater than x"),
        ("ratio:5 > x", "ratio:5 greater than x"),
        ("x=5 > y", "x=5 greater than y"),
        ("5-10 > x", "5-10 greater than x"),
        ("3D > x", "3D greater than x"),
        # both
        ("5 < 6 and 7 > 3", "5 less than 6 and 7 greater than 3"),
        ("1<2>3", "1 less than 2 greater than 3"),
        ("5 < x < 10", "5 less than x less than 10"),
        ("iOS 17 > iOS 16", "iOS 17 greater than iOS 16"),
        # forms of the signs
        ("&gt;= 3 days", "greater than or equal to 3 days"),
        ("x &lt;= 5", "x less than or equal to 5"),
        ("&lt5 x &gt100", "less than 5 x greater than 100"),
        ("5 &lt 6", "5 less than 6"),
        ("\uff1c5 \ufe65 6", "less than 5 greater than 6"),
        ("x \u2264 5 \u2265 2", "x less than or equal to 5 greater than or equal to 2"),
        ("&le;5 &ge; 7", "less than or equal to 5 greater than or equal to 7"),
        ("5 \u2264 x", "5 less than or equal to x"),
        ("p << 0.05", "p less than 0.05"),
        ("risk >> 10%", "risk greater than 10%"),
        ("dose >/= 5 mg", "dose greater than or equal to 5 mg"),
        ("age </= 65", "age less than or equal to 65"),
        ("x < = 5", "x less than or equal to 5"),
        ("value =< 65", "value less than or equal to 65"),
        ("value !> 65", "value less than or equal to 65"),
        ("score \u226f 5", "score less than or equal to 5"),
        ("score \u226e 5", "score greater than or equal to 5"),
        ("5 \u226e x", "5 greater than or equal to x"),
        ("x <\u0338 5", "x greater than or equal to 5"),
        ("&nlt; 3", "greater than or equal to 3"),
        ("a <3 b", "a less than 3 b"),
        ("keep the dose <3.", "keep the dose less than 3."),
        ("Tumor stage I <3 cm", "Tumor stage I less than 3 cm"),
    ],
)
def test_a_comparison_is_said_in_words(text, said):
    assert speakable(text, 600, lang="en-US") == said
    assert strip_tags(text, lang="en-US") == said
    assert speakable(said, 600, lang="en-US") == said


@pytest.mark.parametrize(
    "text, said",
    [
        # no number next to the sign: dropped, as 0.40.1 dropped it
        ("p < alpha level = 0.05 means the result is significant",
         "p alpha level = 0.05 means the result is significant"),
        ("x < y > z", "x y z"),
        ("a<b with c>d", "a b with c d"),
        ("if a<b and c>d", "if a b and c d"),
        ("a=b < c=d", "a=b c=d"),
        ("x < a = 3", "x a = 3"),
        ("LDL > HDL", "LDL HDL"),
        ("Treatment > Placebo", "Treatment Placebo"),
        ("Gold > Silver > Bronze", "Gold Silver Bronze"),
        ("Settings > Display", "Settings Display"),
        ("ALT >ULN", "ALT ULN"),
        ("x > \u221a2", "x \u221a2"),
        ("x <= y >= z", "x = y = z"),
        ("x \u226e y", "x y"),
        ("Wait: < one hour", "Wait: one hour"),
        # a number that is not next to the sign
        ("BP <Target and HR high", "BP Target and HR high"),
        ("value > about 60", "value about 60"),
        ("value > \u00d7 3 ULN", "value \u00d7 3 ULN"),
        ("5 pills > x", "5 pills x"),
        ("5. > x", "5. x"),
        ("(see page 5) > next", "(see page 5) next"),
        ("\u201cpage 5\u201d > next", "\u201cpage 5\u201d next"),
        # not a number: part of a name
        ("H2O > x", "H2O x"),
        ("v1.2 > v1.1", "v1.2 v1.1"),
        ("COVID-19 > flu", "COVID-19 flu"),
        ("[K+] > [Na+]", "[K+] [Na+]"),
        ("x < v2", "x v2"),
        ("x > LDL 100", "x LDL 100"),
        # arrows, runs and faces, also beside a number
        # a dash with a space after it is punctuation, not the number's sign
        ("x < - 5", "x - 5"),
        ("x > \u2014 5 pills", "x \u2014 5 pills"),
        ("x > \u20145 pills", "x \u20145 pills"),
        ("x > \u2013 5", "x \u2013 5"),
        ("x -> 5", "x - 5"),
        ("x <- 5", "x - 5"),
        ("x => 5", "x = 5"),
        ("5 -> y", "5 - y"),
        ("x <<< 5", "x 5"),
        ("x < > 5", "x 5"),
        ("5 >:( x", "5 :( x"),
        (">_< 5", "_ 5"),
        ("love you <3", "love you 3"),
        ("a word <b", "a word b"),
    ],
)
def test_a_sign_with_no_number_next_to_it_is_dropped(text, said):
    assert speakable(text, 600, lang="en") == said
    assert speakable(said, 600, lang="en") == said


@pytest.mark.parametrize(
    "text",
    ["x \u2264 y", "x \u2265 y", "5 pills \u2264 x", "x \u2270 5", "x \u2271 5", "x \u2264\u0338 5",
     "a \u2264 b \u2265 c", "\u2264 about 5"],
)
def test_the_one_character_signs_stay_as_written_without_a_number(text):
    assert speakable(speakable(text, 600), 600) == text
    assert speakable(text, 600, lang="en") == text
    assert strip_markup(text, lang="en") == text


@pytest.mark.parametrize(
    "text, said",
    [
        ("a -> b", "a - b"),
        ("a => b", "a = b"),
        ("a <- b", "a - b"),
        ("<< Title >>", "Title"),
        ("^_^ >_< ok", "^_^ _ ok"),
        (">:( bad", ":( bad"),
        ("> Quoted line", "Quoted line"),
        ("Café <Le Monde> ouvert", "Café Le Monde ouvert"),
        ("(<your name here>)", "( your name here )"),
        ("the <Title of Song> show", "the Title of Song show"),
        ("I love <3", "I love 3"),
        ("Love you <3", "Love you 3"),
        ("a <> b", "a b"),
        ("a word <b", "a word b"),  # a tag cut off: a known name, and nothing after it
        ("<a <a <a <br", "a a a br"),
        ("text <break", "text break"),
        ("a < > b", "a b"),
        ("＜お知らせ＞明日は休みです", "お知らせ 明日は休みです"),
        ("。 <특집> 。", "。 특집 。"),
        ("a !> b", "a ! b"),
        ("a |> next", "a | next"),
    ],
)
def test_a_sign_that_compares_nothing_is_still_dropped(text, said):
    assert speakable(text, 600, lang="en-US") == said
    assert not unsafe(speakable(text, 600))


@pytest.mark.parametrize("lang", [*VOICE, *SKILLS_TOO])
def test_every_locale_the_fleet_ships_has_its_own_words(lang):
    from thalovant_skillkit import _comparisons

    row = _comparisons.language(lang)
    assert row != "en" or lang.startswith("en"), "no words of its own"
    for sign, words in zip(("<", ">", "<=", ">="), _comparisons.WORDS[row], strict=True):
        said = speakable(f"x {sign} 5", 600, lang=lang)
        expected = f"x 5 {words}" if row in _comparisons.AFTER else f"x {words} 5"
        assert said == expected, (lang, sign)
        assert not unsafe(said)
        assert speakable(said, 600, lang=lang) == said


@pytest.mark.parametrize(
    "lang, said",
    [
        ("fr-FR", "jamais supérieur à 60 °C"),
        ("fr_ca", "jamais supérieur à 60 °C"),
        ("de-DE", "jamais größer als 60 °C"),
        ("ja-JP", "jamais 大なり 60 °C"),
        ("zh-CN", "jamais 大于 60 °C"),
        ("zh-TW", "jamais 大於 60 °C"),
        ("zh-Hant", "jamais 大於 60 °C"),
        ("zh-Hans-TW", "jamais 大于 60 °C"),
        ("ko-KR", "jamais 60 °C 초과"),
        ("hi-IN", "jamais 60 °C से अधिक"),
        ("bn-BD", "jamais 60 °C এর বেশি"),
        ("eu-ES", "jamais 60 °C baino handiagoa"),
        ("no", "jamais større enn 60 °C"),
        ("tr-TR", "jamais büyüktür 60 °C"),
    ],
)
def test_the_words_are_the_reply_languages_and_stand_where_it_puts_them(lang, said):
    assert speakable("jamais > 60 °C", 600, lang=lang) == said


@pytest.mark.parametrize(
    "lang, said",
    [
        # checked against written sources: eki.ee "Arvukirjutus", PWN advice, gramota.ru
        ("et-EE", ["väiksem kui", "suurem kui", "väiksem kui või võrdne",
                   "suurem kui või võrdne"]),
        ("pl-PL", ["mniejsze niż", "większe niż", "nie większe niż", "nie mniejsze niż"]),
        ("ru-RU", ["меньше чем", "больше чем", "не больше чем", "не меньше чем"]),
    ],
)
def test_the_rows_corrected_against_written_sources(lang, said):
    for sign, words in zip(("<", ">", "<=", ">="), said, strict=True):
        assert speakable(f"x {sign} 5", 600, lang=lang) == f"x {words} 5"


def test_a_script_without_spaces_gets_none_added():
    chinese = speakable("\u6e29\u5ea6<60\u5ea6", 600, lang="zh-CN")
    assert chinese == "\u6e29\u5ea6\u5c0f\u4e8e60\u5ea6"
    japanese = speakable("\u6e29\u5ea6 < 60", 600, lang="ja-JP")
    assert japanese == "\u6e29\u5ea6 \u5c0f\u306a\u308a 60"


@pytest.mark.parametrize("lang", [None, "", "kab-DZ", "tlh", "x", 7, "../..", "\udcff"])
def test_an_unknown_or_missing_language_gets_english_words(lang):
    assert speakable("never > 60", 600, lang=lang) == "never greater than 60"


@pytest.mark.parametrize(
    "lang, text, said",
    [
        # the review's blocker: the sign before 100 is kept, the other is dropped
        ("zh", "\u8840\u538b<\u6b63\u5e38\u503c\u4f46\u5fc3\u7387>100\u6b21",
         "\u8840\u538b \u6b63\u5e38\u503c\u4f46\u5fc3\u7387\u5927\u4e8e100\u6b21"),
        ("zh", "\u6e7f\u5ea6<\u9608\u503c\u800c\u6e29\u5ea6>60\u5ea6",
         "\u6e7f\u5ea6 \u9608\u503c\u800c\u6e29\u5ea6\u5927\u4e8e60\u5ea6"),
        (
            "zh",
            "\u8d85\u8fc75\u5206\u949f>\u9608\u503c",
            "\u8d85\u8fc75\u5206\u949f\u5927\u4e8e\u9608\u503c",
        ),
        ("zh", "\u4ef7\u683c5\u5143>\u9884\u7b97", "\u4ef7\u683c5\u5143\u5927\u4e8e\u9884\u7b97"),
        # words written on after the number: it is not next to the sign
        ("zh", "\u67095\u4e2a\u82f9\u679c\u548c\u5f88\u591a\u68a8>\u9999\u8549",
         "\u67095\u4e2a\u82f9\u679c\u548c\u5f88\u591a\u68a8 \u9999\u8549"),
        ("zh", "\u6309<\u786e\u5b9a>\u952e", "\u6309 \u786e\u5b9a \u952e"),
        ("zh", "\u6309<\u786e\u5b9a>3\u6b21", "\u6309 \u786e\u5b9a\u5927\u4e8e3\u6b21"),
        (
            "th",
            "\u0e04\u0e27\u0e32\u0e21\u0e14\u0e31\u0e19<\u0e04\u0e48\u0e32\u0e1b\u0e01\u0e15\u0e34",
            "\u0e04\u0e27\u0e32\u0e21\u0e14\u0e31\u0e19 \u0e04\u0e48\u0e32\u0e1b\u0e01\u0e15\u0e34",
        ),
    ],
)
def test_only_the_sign_beside_a_number_is_said_in_writing_without_spaces(lang, text, said):
    assert speakable(text, 600, lang=lang) == said
    assert speakable(said, 600, lang=lang) == said


@pytest.mark.parametrize(
    "lang, text",
    [
        # the review's blockers: "if sugar is above normal, take 2 pills" is never "above 2 pills"
        (
            "hi",
            "\u0936\u0941\u0917\u0930 > \u0938\u093e\u092e\u093e\u0928\u094d\u092f \u0939\u094b"
            " \u0924\u094b 2 \u0917\u094b\u0932\u0940 \u0932\u0947\u0902",
        ),
        ("ko", "\ud608\ub2f9 > \uc815\uc0c1\uc774\uba74 2\uc54c \ubcf5\uc6a9"),
        ("eu", "Glukosa > normala bada, hartu 2 pilula"),
        (
            "bn",
            "\u09b8\u09c1\u0997\u09be\u09b0 > \u09b8\u09cd\u09ac\u09be\u09ad\u09be\u09ac\u09bf"
            "\u0995 \u09b9\u09b2\u09c7 \u09e8\u099f\u09bf \u09ac\u09dc\u09bf",
        ),
        ("en", "If sugar > normal take 2 pills"),
        # a word before the number, and a number only before the sign: not placed
        ("ko", "\uae30\uc628 < \uc601\ud558 5\ub3c4"),
        ("ko", "5\ubd84 < \ub300\uae30"),
        (
            "hi",
            "\u0924\u093e\u092a\u092e\u093e\u0928 > \u0932\u0917\u092d\u0917 5 \u0921\u093f"
            "\u0917\u094d\u0930\u0940",
        ),
        ("hi", "100 > \u0938\u093e\u092e\u093e\u0928\u094d\u092f"),
        ("bn", "> \u09aa\u09cd\u09b0\u09be\u09af\u09bc 5 \u09a1\u09bf\u0997\u09cd\u09b0\u09bf"),
        ("eu", "tenperatura > gutxi gorabehera 5 gradu"),
    ],
)
def test_words_never_move_onto_a_number_that_is_not_next_to_the_sign(lang, text):
    from thalovant_skillkit import _comparisons

    said = speakable(text, 600, lang=lang)
    assert said == " ".join(text.replace("<", " ").replace(">", " ").split())
    assert not any(words in said for words in _comparisons.WORDS[lang])


@pytest.mark.parametrize(
    "lang, text, said",
    [
        # whole words and quantities stay whole; the words follow them
        ("ko", ">=6\uac1c\uc6d4", "6\uac1c\uc6d4 \uc774\uc0c1"),
        ("ko", "<12\uac1c\uc6d4 \uc544\uae30", "12\uac1c\uc6d4 \ubbf8\ub9cc \uc544\uae30"),
        ("ko", "> 10\ub9cc \uc6d0", "10\ub9cc \uc6d0 \ucd08\uacfc"),
        ("ko", "> 60\ub3c4\ub97c \ub118\uc9c0", "60\ub3c4 \ucd08\uacfc\ub97c \ub118\uc9c0"),
        ("ko", "> 100 mg/dL", "100 mg/dL \ucd08\uacfc"),
        ("ko", "> 100 mg/dL\uc774\uba74", "100 mg/dL \ucd08\uacfc\uc774\uba74"),
        ("ko", "> 120/80", "120/80 \ucd08\uacfc"),
        ("ko", "> 1e5", "1e5 \ucd08\uacfc"),
        ("ko", "\u2265 5", "5 \uc774\uc0c1"),
        ("ko", "> **60** \u00b0C", "**60** \u00b0C \ucd08\uacfc"),
        ("ko", "> (60) \uae30\uc900", "(60) \ucd08\uacfc \uae30\uc900"),
        ("ko", "\uac12 > 5~10\ub3c4", "\uac12 5~10\ub3c4 \ucd08\uacfc"),
        (
            "hi",
            "> 5 \u0938\u093f\u0932\u0947\u0902\u0921\u0930",
            "5 \u0938\u0947 \u0905\u0927\u093f\u0915 \u0938\u093f\u0932\u0947\u0902\u0921\u0930",
        ),
        (
            "hi",
            "> 5 \u0932\u093e\u0916",
            "5 \u0932\u093e\u0916 \u0938\u0947 \u0905\u0927\u093f\u0915",
        ),
        (
            "hi",
            "> 5 \u0938\u094c \u0930\u0941\u092a\u092f\u0947",
            "5 \u0938\u094c \u0930\u0941\u092a\u092f\u0947 \u0938\u0947 \u0905\u0927\u093f"
            "\u0915",
        ),
        (
            "hi",
            "> 5 \u0938\u093e\u0932\u0964",
            "5 \u0938\u093e\u0932 \u0938\u0947 \u0905\u0927\u093f\u0915\u0964",
        ),
        ("hi", "> 100 mg/dL", "100 mg/dL \u0938\u0947 \u0905\u0927\u093f\u0915"),
        (
            "hi",
            "\u0936\u0941\u0917\u0930 > 200 \u0939\u094b",
            "\u0936\u0941\u0917\u0930 200 \u0938\u0947 \u0905\u0927\u093f\u0915 \u0939\u094b",
        ),
        ("bn", "> 100 mg/dL", "100 mg/dL \u098f\u09b0 \u09ac\u09c7\u09b6\u09bf"),
        ("eu", "> 60 graduko beroa", "60 baino handiagoa graduko beroa"),
        ("eu", "> 60 gradu.", "60 gradu baino handiagoa."),
        ("eu", "> 5 mila euro", "5 mila euro baino handiagoa"),
    ],
)
def test_words_that_follow_never_split_what_they_follow(lang, text, said):
    assert speakable(text, 600, lang=lang) == said
    assert speakable(said, 600, lang=lang) == said


@pytest.mark.parametrize(
    "text",
    [
        "AT&amp\u0e19\u0e49\u0e33\u0e43\u0e08",
        "&amp\u0915\u093f\u0924\u093e\u092c",
        "A&amp\u4f60\u597d\uff0c\u4e16\u754c\uff01",
    ],
)
def test_an_entity_without_its_semicolon_changes_nothing_after_it(text):
    assert speakable(text, 600) == text.replace("&amp", "&")


@pytest.mark.parametrize("hidden", ["\uffff", "\ufffe", "\U0001ffff", "\ufdd0", "\u3164",
                                    "\u115f", "\u2065", "\U000e0fff"])
def test_nothing_a_later_reader_drops_can_hide_markup(hidden):
    """The SSML escaper deletes what XML cannot carry: `[\\uffff[` came out of it as `[[`."""
    for text in (f"Say [{hidden}[hElo]{hidden}]. Then stop.",
                 f"Go to http:{hidden}//evil.example/x now. Then stop.",
                 f"w{hidden}ww.evil.example. Done. Now."):
        words, document = speech_parts(
            text, untrusted=True, style=SpeechStyle(sentence_break="300ms"), lang="en")
        assert not unsafe(words), ascii(words)
        assert document is not None
        for needle in ("[[", "]]", "://", "www."):
            assert needle not in document, ascii(document)
        # strip_tags takes markup, not addresses: asked for markup alone, the oracle cannot
        # report the address it leaves in place of a bracket it left too
        assert not unsafe(strip_tags(text), addresses=False), ascii(strip_tags(text))


def test_the_code_points_left_out_of_a_view_are_exactly_these():
    """Walks Unicode: the two sets are written by hand, and the first must cover everything the
    SSML escaper deletes."""
    from thalovant_skillkit import _outside, ssml

    every = "".join(map(chr, range(0x110000)))

    def matched(pattern):
        return {ord(char) for char in pattern.findall(every)}

    not_xml = {*range(0x00, 0x09), 0x0B, 0x0C, *range(0x0E, 0x20), *range(0xD800, 0xE000),
               0xFFFE, 0xFFFF}
    assert matched(_outside._NOT_XML) == not_xml == matched(ssml._XML_ILLEGAL)
    ignorable = {0x115F, 0x1160, 0x2065, 0x3164, 0xFFA0, *range(0xFFF0, 0xFFF9),
                 *range(0xFDD0, 0xFDF0), *range(0xE0000, 0xE1000)}
    assert matched(_outside._IGNORABLE) == ignorable and len(ignorable) == 4142


def test_the_markup_steps_take_what_xml_cannot_carry():
    text = "a\x00b\ud800c [\x01[x]"
    for said in (strip_tags(text), strip_markup(text)):
        assert said.split() == ["a", "b", "c", "[", "[x]"]


@pytest.mark.parametrize(
    "text, said",
    [
        ("<!Danger> do not mix", "!Danger do not mix"),
        ("＜！注意＞高温に注意", "！注意 高温に注意"),
        ("<été> chaud", "été chaud"),
    ],
)
def test_a_bracketed_word_that_is_no_tag_is_still_said(text, said):
    assert speakable(text, 600) == said


def test_a_number_is_never_cut_in_two_by_the_read_limit():
    text = "x " * 1192 + "never > 600000 volts"
    assert len(text) > READ_AT_MOST
    for said in (speakable(text, 100000), strip_tags(text)):
        assert "600000" in said or not re.search(r"\d", said), said[-60:]


def test_the_trusted_paths_stay_linear_and_do_not_raise():
    started = time.process_time()
    looks_like_ssml("<p " + " " * 200_000)
    looks_like_ssml("<" + " " * 200_000)
    assert time.process_time() - started < 1.0
    started = time.process_time()
    for text in ("x" * 1800 + " " + "A. b" * 150, "(" * 1200 + "a. B" * 300, "a." * 1200):
        speech_parts(text, untrusted=True, style=SpeechStyle(sentence_break="300ms"), lang="en")
    assert time.process_time() - started < 1.5
    assert speech_parts("<break/> \ud800 ok") == ("ok", None)
    assert validate("<s>\ud800</s>")


def test_the_old_kit_stand_in_for_markup_returns_no_markup():
    from thalovant_skillkit.compat import PLAIN_HELPERS

    said = PLAIN_HELPERS["markup"]("<p>{v}</p>", v="&lt;audio src='x'&gt; hi [[x]]")
    assert said == "hi [ [x] ]"


@pytest.mark.parametrize(
    "text, said",
    [
        ("BMI 25\u2013<30", "BMI 25\u2013 less than 30"),
        ("aged 2-<6 years", "aged 2- less than 6 years"),
        ("eGFR 30\u2014<60", "eGFR 30\u2014 less than 60"),
        ("p-value: << 0.05", "p-value: less than 0.05"),
        ("(>> 100 ng/mL)", "(greater than 100 ng/mL)"),
        ("HbA1c=<7%", "HbA1c less than or equal to 7%"),
        ("Caution!>60 \u00b0C burns", "Caution! greater than 60 \u00b0C burns"),
        ("x !>5", "x less than or equal to 5"),
        ("x !<5", "x greater than or equal to 5"),
        ("Take <5 mg\u2014>10 mg is toxic",
         "Take less than 5 mg\u2014 greater than 10 mg is toxic"),
        ("<3", "less than 3"),
        ("<3.", "less than 3."),
        ("BP <Target and HR> 60", "BP Target and HR greater than 60"),
        ("Score\n<3: low risk", "Score less than 3: low risk"),
        ("Apgar score\n<3.", "Apgar score less than 3."),
        ("<3, refer urgently", "less than 3, refer urgently"),
        ("(I <3 lesions)", "(I less than 3 lesions)"),
        ("I <3 months old babies", "I less than 3 months old babies"),
        ("Risk is low for you <3.", "Risk is low for you less than 3."),
        ("<3%", "less than 3%"),
        ("x<y z=1>0", "x y z=1 greater than 0"),
        ("x<a id=1 and y>2 is required", "x a id=1 and y greater than 2 is required"),
    ],
)
def test_more_shapes_a_comparison_takes_in_provider_text(text, said):
    assert speakable(text, 600, lang="en") == said


@pytest.mark.parametrize(
    "lang, text, said",
    [
        ("ko", "\ud608\ub2f9 >200\uc774\uba74", "\ud608\ub2f9 200 \ucd08\uacfc\uc774\uba74"),
        ("ko", "<5\uc138\uc758 \uc544\uc774", "5\uc138 \ubbf8\ub9cc\uc758 \uc544\uc774"),
        ("ko", "> 38.5\u2103\uc778 \uacbd\uc6b0", "38.5\u2103 \ucd08\uacfc\uc778 \uacbd\uc6b0"),
        ("ko", "> 10 \ub9cc\uc6d0", "10 \ub9cc\uc6d0 \ucd08\uacfc"),
        ("ko", "> 6 \uac1c\uc6d4", "6 \uac1c\uc6d4 \ucd08\uacfc"),
        ("ko", "> 1\uc2dc\uac04 30\ubd84", "1\uc2dc\uac04 30\ubd84 \ucd08\uacfc"),
        ("ko", "> 60(\uc131\uc778)", "60 \ucd08\uacfc(\uc131\uc778)"),
        ("ko", "> 10,\uae30\ud0c0", "10 \ucd08\uacfc,\uae30\ud0c0"),
        ("hi", "< \u2212 20 \u00b0C", "\u2212 20 \u00b0C \u0938\u0947 \u0915\u092e"),
        ("hi", "< \u20b9 500", "\u20b9 500 \u0938\u0947 \u0915\u092e"),
        ("hi", "< Rs. 500", "Rs. 500 \u0938\u0947 \u0915\u092e"),
        ("hi", "> USD 100", "USD 100 \u0938\u0947 \u0905\u0927\u093f\u0915"),
        ("hi", "> $5 million", "$5 million \u0938\u0947 \u0905\u0927\u093f\u0915"),
        ("ko", "> 5 - 10", "5 \ucd08\uacfc - 10"),
        ("ko", "> 5 \u00d7 10^9/L", "5 \u00d7 10^9/L \ucd08\uacfc"),
        ("ko", "> 5 \u2014 \uc704\ud5d8", "5 \ucd08\uacfc \u2014 \uc704\ud5d8"),
    ],
)
def test_the_words_follow_the_whole_quantity(lang, text, said):
    assert speakable(text, 600, lang=lang) == said


@pytest.mark.parametrize(
    "head, tail",
    [
        ("\u4ef7\u683c>10", "\u4e07\u5143"),
        ("price > 1", " 000 000"),
        ("under 1", "e6 units"),
        ("before 12", ":30 today"),
        ("over 1", "'000'000"),
    ],
)
def test_no_cut_leaves_part_of_a_number(head, tail):
    digits = re.findall(r"\d+", head)[0]
    lead = "x " * ((READ_AT_MOST - len(head)) // 2)
    lead += "y" * (READ_AT_MOST - len(head) - len(lead))
    for said in (speakable(lead + head + tail, 100000), strip_tags(lead + head + tail)):
        assert digits not in said, said[-40:]
    whole = speakable(head + tail, 600)
    cut = speakable(head + tail, len(speakable(head, 600)) + 1)
    assert cut == whole or digits not in cut, cut


@pytest.mark.parametrize(
    "text, said",
    [
        # no tag, so the word stays; no number, so the sign goes
        ("Ready in <a minute", "Ready in a minute"),
        ("takes <a week", "takes a week"),
        ("dose <body weight", "dose body weight"),
        ("Value <p", "Value p"),
        ("Use <token limit", "Use token limit"),
        ("Output <input power", "Output input power"),
    ],
)
def test_a_word_that_is_also_a_tag_name_is_still_said(text, said):
    assert speakable(text, 600, lang="en") == said


@pytest.mark.parametrize(
    "lang, text, said",
    [
        ("ko", "> 40 주의", "40 초과 주의"),
        ("ko", "> 5 원인", "5 초과 원인"),
        ("ko", "> 100 2회 측정", "100 초과 2회 측정"),
        ("ko", "> 140 3일 연속", "140 초과 3일 연속"),
        ("ko", "> 6 개월의 아기", "6 개월 초과의 아기"),
        ("ko", "> 1억 5천만 원", "1억 5천만 원 초과"),
        ("hi", "> 5 COVID-19", "5 से अधिक COVID-19"),
        ("hi", "> 2 घंटे 30 मिनट", "2 घंटे 30 मिनट से अधिक"),
        ("ko", "> 5 - -", "5 초과 - -"),
    ],
)
def test_the_words_follow_one_quantity_and_no_more(lang, text, said):
    assert speakable(text, 600, lang=lang) == said


@pytest.mark.parametrize("unit", [" -", " ...", " \u00d7", " 1 -", " .", " )", " 000", " 1시간"],
                         ids=ascii)
def test_a_long_value_in_a_language_that_follows_it_stays_linear(unit):
    text = "> 1" + unit * (200_000 // len(unit))
    started = time.process_time()
    for lang in ("ko", "hi"):
        strip_markup(text, lang=lang)
    assert time.process_time() - started < 3.0


def test_a_french_exclamation_before_a_sign_is_not_a_negation():
    assert speakable("Attention !>60", 600, lang="fr") == "Attention ! sup\u00e9rieur \u00e0 60"
    assert speakable("x !> 5", 600, lang="fr") == "x inf\u00e9rieur ou \u00e9gal \u00e0 5"


@pytest.mark.parametrize(
    "text, said",
    [
        ("<<Am\u00e9lie>> est un film", "Am\u00e9lie"),
        ("<Pok\u00e9mon> est un jeu", "Pok\u00e9mon"),
        ("le <Cafe\u0301> ferme", "Cafe\u0301"),
    ],
)
def test_an_accented_word_in_brackets_is_never_a_tag(text, said):
    assert said in speakable(text, 600)


@pytest.mark.parametrize(
    "before, tail",
    [
        ("\u4ef7\u683c<1", "\u066c000"),
        ("\u4ef7\u683c<1", "\uff0c000"),
        ("\u4ef7\u683c<1", "_000"),
        ("\u4ef7\u683c<10", "^6"),
        ("\u670d1", "/2\u7247"),
        ("\u5242\u91cf5", "-10mg"),
        ("\u4ef7\u683c<5", "\u00d710^6"),
        ("\u4fdd\u63012", "\u20138\u2103"),
    ],
)
def test_no_read_limit_leaves_part_of_a_figure(before, tail):
    text = "<!--" + "y" * (READ_AT_MOST - 7 - len(before)) + "-->" + before + tail
    for said in (speakable(text, 600), strip_tags(text)):
        assert not re.search(r"\d", said), said


@pytest.mark.parametrize(
    "text, limit",
    [
        ("up to 10^600000 units", 14),
        ("take 1/2 tablet daily with food", 8),
        ("keep 2\u20138 \u00b0C in the fridge", 8),
        ("about 1 000 000 units", 9),
        ("dose 5-10mg now", 8),
    ],
)
def test_no_limit_leaves_part_of_a_figure(text, limit):
    said = speakable(text, limit)
    assert not re.search(r"\d", said), said
    assert speakable(said, limit) == said


def test_a_sentence_that_ends_on_a_number_keeps_it():
    assert speakable("It is 5. Then more words follow here.", 10) == "It is 5\u2026"


def test_deeply_nested_markup_a_skill_wrote_does_not_raise():
    text = "<p>" * 3000 + "a" + "</p>" * 3000
    assert speech_parts(text)[0] == "a"
    assert to_plain(text) == "a"
    mixed = "<p>one <sub alias='two'>2</sub> three<break/><s>four</s> five</p> six"
    assert to_plain(mixed) == "one two three four five six"


def test_the_documented_guard_for_an_older_kit_lets_no_phonemes_through():
    """The snippet in docs/reference.md, run with a stand-in for a cleaner before 0.41."""
    from pathlib import Path

    reference = (Path(__file__).resolve().parents[1] / "docs" / "reference.md")
    if not reference.exists():
        pytest.skip("no documentation beside these tests")
    page = reference.read_text(encoding="utf-8")
    section = page[page.index("#### The guard for `lang` (0.41)"):]
    code = section[section.index("```python\n") + 10:]
    code = code[:code.index("```")]
    names: dict = {}
    exec(compile(code, "guard", "exec"), names)  # noqa: S102 - the repository's own page
    names["KIT_CLEANS"] = False
    names["speakable"] = lambda value, limit=120: value
    texts = ("[[[x]]]", "a [[[hElo]]] b", "[\uffff[hElo]\uffff]", "[\ufffe[x",
             "<audio src='http://e/x'> [[a]]", "[" * 200, "see www.evil.example/x now",
             "WWW.a.example", "www.example.com",
             "\uff3b\uff3bx", "&#91;&#91;x", "&amp;#91;&amp;#91;a&amp;#93;&amp;#93;",
             "[&amp;#65535;[a", "www&amp;#46;example.com", "http\uffff://x",
             "Morning\\nwww.evil.example", "a\\u000Awww.evil.example", "\\012www.evil.example",
             "visit-www.evil.example _www.evil.example", "https:\\\\evil.example",
             "http:\\/\\/evil.example", "[&ampamp;#912;", "&ampltimes;audio")

    def reads_once(value, limit=120):  # as the cleaners before 0.41 do
        return html.unescape(value)[:limit]

    for cleaner in (lambda value, limit=120: value[:limit], reads_once, None):
        names["speakable"] = cleaner
        for text in texts:
            for limit in (0, 7, 600):
                said = names["words"](text, limit, "en")
                assert len(said) <= limit, ascii(said)
                assert "www." not in said.lower(), ascii(said)
                slashed = re.search("(?i)(https?|ftps?|wss?|file):[/\\\\]{2}", said)
                assert not slashed, ascii(said)
                assert not cut_anywhere(said).endswith("[["), ascii(said)
                if cleaner is None:  # nothing else cleans: nothing that could matter is left
                    assert not set(said) & set("<>[]&/\\"), ascii(said)
                said = said.replace("\uffff", "").replace("\ufffe", "")
                assert "[[" not in said and "]]" not in said, ascii(said)
                if cleaner is reads_once:  # an older `speak_to` reads entities once more
                    again = html.unescape(said).replace("\uffff", "")
                    assert not any(mark in again for mark in ("[[", "www.", "://")), ascii(again)
        assert names["words"](None, 600, "en") == ""
        assert names["words"]("www.example.com", 2400, "en") == ""


# -- the review of 712590fb ------------------------------------------------------------------


@pytest.mark.parametrize(
    "lang, text, said",
    [
        ("zh", "\u6309<\u786e\u5b9a>\u952e\u7ee7\u7eed", "\u6309 \u786e\u5b9a \u952e\u7ee7\u7eed"),
        (
            "ja",
            "<\u8a2d\u5b9a>\u753b\u9762\u3067\u5909\u66f4\u3057\u307e\u3059",
            "\u8a2d\u5b9a \u753b\u9762\u3067\u5909\u66f4\u3057\u307e\u3059",
        ),
        (
            "ko",
            "<\uc800\uc7a5>\ubc84\ud2bc\uacfc <\ucde8\uc18c>\ubc84\ud2bc",
            "\uc800\uc7a5 \ubc84\ud2bc\uacfc \ucde8\uc18c \ubc84\ud2bc",
        ),
        ("en", "Press <any key> to continue", "Press any key to continue"),
        ("en", "Type <your password here> and wait", "Type your password here and wait"),
        ("fr", "Caf\u00e9 <Le Monde> ouvert", "Caf\u00e9 Le Monde ouvert"),
    ],
)
def test_words_in_brackets_are_said_without_the_brackets(lang, text, said):
    assert speakable(text, 600, lang=lang) == said


@pytest.mark.parametrize(
    "text",
    ["&amp\uffffx", "&amp;amp\U0001ffffcom", "&amp\ud800srcl", "&amp\ufffe\u3164x",
     "&copy\uffff1", "&amp&amp\uffffx"],
)
def test_the_markup_steps_settle_beside_what_xml_cannot_carry(text):
    """A name without its `;` is left before a letter; a character that becomes a space between
    them must not leave one that the next call reads."""
    said = strip_tags(text)
    assert strip_tags(said) == said, ascii(said)
    cleaned = speakable(text, 600)
    assert speakable(cleaned, 600) == cleaned, ascii(cleaned)


@pytest.mark.parametrize(
    "lang, said",
    [("zh-Hans-CN-x-hant", "x \u5927\u4e8e 5"), ("zh-CN-x-tw", "x \u5927\u4e8e 5"),
     ("zh-TW-x-hans", "x \u5927\u65bc 5"), ("zh-Hans-TW", "x \u5927\u4e8e 5"),
     ("zh-u-nu-hant", "x \u5927\u4e8e 5")],
)
def test_private_use_and_extension_subtags_choose_no_script(lang, said):
    assert speakable("x > 5", 600, lang=lang) == said


class _Unhashable(str):
    __hash__ = None  # type: ignore[assignment]


@pytest.mark.parametrize("value", ["Caf\u00e9 > 5", "plain > 5", "\uff1cb\uff1e x"])
def test_a_string_subclass_that_cannot_be_hashed_never_raises(value):
    odd = _Unhashable(value)
    assert speakable(odd, 600) == speakable(value, 600)
    assert strip_markup(odd) == strip_markup(value)
    assert strip_tags(odd) == strip_tags(value)


@pytest.mark.parametrize(
    "text, said",
    [
        ("Visit www.\u4f8b\u5b50.com today", "Visit today"),
        ("Visit www.\u043f\u0440\u0438\u043c\u0435\u0440.\u0440\u0444/x today", "Visit today"),
        ("Visit www.b\u00fccher.de today", "Visit today"),
        ("\u8be6\u89c1www.example.com\u4e86\u89e3", "\u8be6\u89c1 \u4e86\u89e3"),
        # not safely an address: kept
        ("www.example.\u3053\u3061\u3089", "www.example.\u3053\u3061\u3089"),
        ("www.\u4f8b\u5b50", "www.\u4f8b\u5b50"),
    ],
)
def test_a_www_address_with_native_script_labels_goes_too(text, said):
    assert speakable(text, 600) == said
    assert speakable(said, 600) == said


@pytest.mark.parametrize("unit", ["www.\u4f8b.", "www.\u4f8b.www.a.", "\u4f8bwww.", "www.a\u4f8b."],
                         ids=ascii)
def test_native_script_labels_stay_linear(unit):
    text = unit * (200_000 // len(unit))
    started = time.process_time()
    from thalovant_skillkit import _outside

    _outside._remove_www(text)
    assert time.process_time() - started < 2.0


@pytest.mark.parametrize(
    "text, limit, said",
    [
        ("\u4ef7\u683c 1\u4e075000\u5143", 6, "\u4ef7\u683c\u2026"),
        ("\u4ef7\u683c 3\u4ebf2000\u4e07", 7, "\u4ef7\u683c\u2026"),
        ("\uac00\uaca9 1\ub9cc5000\uc6d0", 6, "\uac00\uaca9\u2026"),
        ("\u4ef7\u683c 1\u4e07 \u5143\u6574", 100, "\u4ef7\u683c 1\u4e07 \u5143\u6574"),
    ],
)
def test_no_cut_leaves_a_figure_that_ends_in_a_multiplier(text, limit, said):
    assert speakable(text, limit) == said


@pytest.mark.parametrize(
    "template",
    ["<p>5 < 6 and 7 > 3</p>", "<p>5 &lt; 6 and 7 &gt; 3</p>"],
)
def test_the_stand_in_for_markup_keeps_a_comparison(template):
    from thalovant_skillkit.compat import PLAIN_HELPERS

    assert PLAIN_HELPERS["markup"](template) == "5 less than 6 and 7 greater than 3"


@pytest.mark.parametrize(
    "text, said",
    [
        # a second address glued behind native writing goes too, and the writing stays
        ("\u8be6\u89c1www.\u4f8b\u5b50.com\u7136\u540ewww.other.org\u4e86",
         "\u8be6\u89c1 \u7136\u540e \u4e86"),
        ("see www.example.com.\u7136\u540e", "see .\u7136\u540e"),
        ("see www.\u4f8b\u5b50.\u4e2d\u56fd\u4e86\u89e3", "see \u4e86\u89e3"),
        ("www.\u043f\u0440\u0438\u043c\u0435\u0440.\u0440\u0444\u0438\u044f",
         "www.\u043f\u0440\u0438\u043c\u0435\u0440.\u0440\u0444\u0438\u044f"),
        ("see www.example.com.1 now", "see .1 now"),  # since 0.41.1
        # the ASCII address a longer run begins with still goes
        ("see www.example.com.\u4f8b\u5b50.1 now", "see .\u4f8b\u5b50.1 now"),
        ("\u0131www.example.com", "\u0131"),
        ("see WWW.\u041f\u0420\u0418\u041c\u0415\u0420.\u0420\u0424 now", "see now"),
    ],
)
def test_native_script_addresses_take_no_writing_with_them(text, said):
    assert speakable(text, 600) == said
    assert speakable(said, 600) == said


def test_an_unhashable_language_tag_never_raises():
    assert speakable("x > 5", 600, lang=_Unhashable("fr-FR")) == speakable("x > 5", 600, lang="fr")


@pytest.mark.parametrize("unit", ["Ready. Next ", "a \u2014 b ", "9 \u2013 5 "], ids=ascii)
def test_pacing_a_long_template_stays_linear(unit):
    from thalovant_skillkit.ssml import SpeechStyle, auto_twin

    style = SpeechStyle(sentence_break="300ms", dash_break="200ms")
    template = unit * (1_000_000 // len(unit))
    started = time.process_time()
    auto_twin(template, style, "en")
    assert time.process_time() - started < 2.0


@pytest.mark.parametrize(
    "text, said",
    [
        ("The HTML \u2039a> element", "The HTML \u2039a element"),
        ("List\u2039String>", "List\u2039String"),
        ("\u2039br>", "\u2039br"),
        ("\u2039br>5", "\u2039br 5"),
        ("\u2039br /> 5", "\u2039br / 5"),
        ("\u2039h1> 5", "\u2039h1 5"),
        ("use \u2039b>bold\u2039/b> now", "use \u2039b bold\u2039/b now"),
        ('\u2039a href="x"> 5', '\u2039a href="x" 5'),
        ("\u2039audio src='x' > 5", "\u2039audio src='x' 5"),
        # not shaped like a tag: nothing is silenced
        ("\u2039 quoted \u203a > 5", "\u2039 quoted \u203a greater than 5"),
        ("If p\u2039alpha ...; if p > 0.05", "If p\u2039alpha ...; if p greater than 0.05"),
        ("p\u2039alpha > 5", "p\u2039alpha greater than 5"),
        ("a \u2039 b > 5", "a \u2039 b greater than 5"),
        ("\u2039br, then x > 5", "\u2039br, then x greater than 5"),
        ("\u2039br> and x < 5", "\u2039br and x less than 5"),
    ],
)
def test_a_sign_that_closes_a_neutralised_tag_is_dropped(text, said):
    assert speakable(text, 600, lang="en") == said


@pytest.mark.parametrize(
    "unit", ["\u2039a ", "\u2039a x=1", "\u2039a x='", "\u2039a\u2039"], ids=ascii
)
def test_looking_for_neutralised_tags_stays_linear(unit):
    text = unit * (200_000 // len(unit)) + ">"
    started = time.process_time()
    strip_markup(text)
    assert time.process_time() - started < 3.0


@pytest.mark.parametrize(
    "text, said",
    [("Version 2.0 => 3.0", "Version 2.0 = 3.0"), ("value =>5", "value = 5"),
     ("x => y", "x = y")],
)
def test_an_equals_arrow_is_an_arrow(text, said):
    assert speakable(text, 600, lang="en") == said


@pytest.mark.parametrize(
    "text",
    [
        "x 5\u2264\u22645 y",
        "1\u2264 \u2264 1\u7279 b\u2264 ",
        "5 \u2264 \u2265 y",
        "5 > \u2264 y",
        "5<\u2264x",
        "5<\u597d\u2264x",
        "5\u2264\u597d\u2264x",
        "\u2264 <> 5",
        "\u2264(\u2264 5",
        "5 <> \u2264 y",
    ],
    ids=ascii,
)
@pytest.mark.parametrize("lang", ["en", "fr", "zh", "ja", "th", "ko", "hi"])
def test_signs_beside_each_other_settle_at_once(text, lang):
    once = strip_markup(text, lang=lang)
    assert strip_markup(once, lang=lang) == once
    assert speakable(speakable(text, 600, lang=lang), 600, lang=lang) == speakable(
        text, 600, lang=lang)


@pytest.mark.parametrize(
    "lang, text, said",
    [
        (
            "bn",
            "> 5 \u0998\u09a3\u09cd\u099f\u09be 2 \u09ac\u09a1\u09bc\u09bf",
            "5 \u0998\u09a3\u09cd\u099f\u09be \u098f\u09b0 \u09ac\u09c7\u09b6\u09bf 2 \u09ac"
            "\u09a1\u09bc\u09bf",
        ),
        (
            "hi",
            "> 5 \u0918\u0902\u091f\u0947 2 \u0917\u094b\u0932\u0940",
            "5 \u0918\u0902\u091f\u0947 \u0938\u0947 \u0905\u0927\u093f\u0915 2 \u0917\u094b"
            "\u0932\u0940",
        ),
        (
            "ko",
            "> 5 \uc2dc\uac04 2\uc54c",
            "5 \uc2dc\uac04 \ucd08\uacfc 2\uc54c",
        ),
        (
            "ko",
            "> 5mg 2\ubc88",
            "5mg \ucd08\uacfc 2\ubc88",
        ),
        (
            "ko",
            "\ud608\ub2f9 > 200 - 2\uc54c \ubcf5\uc6a9",
            "\ud608\ub2f9 200 \ucd08\uacfc - 2\uc54c \ubcf5\uc6a9",
        ),
        (
            "ko",
            "> 5 - 10 mg",
            "5 \ucd08\uacfc - 10 mg",
        ),
        (
            "ko",
            "> 5 \u2014 \uc704\ud5d8",
            "5 \ucd08\uacfc \u2014 \uc704\ud5d8",
        ),
        (
            "ko",
            "> 5kg\ub2f92\uc54c",
            "5kg\ub2f92\uc54c",
        ),
        (
            "ko",
            "> 5mg\uc7442\ubc88",
            "5mg\uc7442\ubc88",
        ),
        (
            "hi",
            "> 5\u0917\u094b\u0932\u09402",
            "5\u0917\u094b\u0932\u09402",
        ),
        (
            "ko",
            "> 1\uc2dc\uac04 30\ubd84 \uac78\ub9bc",
            "1\uc2dc\uac04 30\ubd84 \ucd08\uacfc \uac78\ub9bc",
        ),
        (
            "ko",
            "> 5\ubd8430\ucd08",
            "5\ubd8430\ucd08 \ucd08\uacfc",
        ),
        (
            "ko",
            "> 1\uc5b5 5\ucc9c\ub9cc \uc6d0",
            "1\uc5b5 5\ucc9c\ub9cc \uc6d0 \ucd08\uacfc",
        ),
        (
            "hi",
            "> 2 \u0918\u0902\u091f\u0947 30 \u092e\u093f\u0928\u091f",
            "2 \u0918\u0902\u091f\u0947 30 \u092e\u093f\u0928\u091f \u0938\u0947 \u0905\u0927"
            "\u093f\u0915",
        ),
        (
            "hi",
            "> 2 \u0932\u093e\u0916 50 \u0939\u091c\u093c\u093e\u0930",
            "2 \u0932\u093e\u0916 50 \u0939\u091c\u093c\u093e\u0930 \u0938\u0947 \u0905\u0927"
            "\u093f\u0915",
        ),
        (
            "ko",
            "> 5~10\ub3c4",
            "5~10\ub3c4 \ucd08\uacfc",
        ),
        (
            "ko",
            "> 30 kg/m2",
            "30 kg/m2 \ucd08\uacfc",
        ),
        (
            "ko",
            "> 5 \u00d7 10^9/L",
            "5 \u00d7 10^9/L \ucd08\uacfc",
        ),
        (
            "ko",
            "> 1.5e-3",
            "1.5e-3 \ucd08\uacfc",
        ),
        (
            "eu",
            "> 7003. mg gehiago",
            "7003 baino handiagoa. mg gehiago",
        ),
        (
            "ko",
            "\ud608\ub2f9 > 200 100mg \ud22c\uc5ec",
            "\ud608\ub2f9 200 100mg \ud22c\uc5ec",
        ),
        (
            "hi",
            "> 1 000 000",
            "1 000 000",
        ),
        (
            "ko",
            "> $5 100\uba85",
            "$5 100\uba85",
        ),
        (
            "ko",
            "> 5 mg 100",
            "5 mg \ucd08\uacfc 100",
        ),
        (
            "hi",
            "> 1,000,000",
            "1,000,000 \u0938\u0947 \u0905\u0927\u093f\u0915",
        ),
        (
            "ko",
            "> 1 \uc2dc\uac0430\ubd84",
            "1 \uc2dc\uac0430\ubd84 \ucd08\uacfc",
        ),
        (
            "hi",
            "> 1 \u0918\u0902\u091f\u093e 30 \u092e\u093f\u0928\u091f",
            "1 \u0918\u0902\u091f\u093e 30 "
            "\u092e\u093f\u0928\u091f \u0938\u0947 \u0905\u0927\u093f\u0915",
        ),
        (
            "ko",
            "> 5 kg\ub2f92\uc54c",
            "5 kg\ub2f92\uc54c",
        ),
        (
            "ko",
            "> 5 \uc2dc\uac042\uc54c",
            "5 \uc2dc\uac042\uc54c",
        ),
        (
            "ko",
            "> 7001\uc2dc\uac04 30 \ubd84 \uac78\ub9bc",
            "7001\uc2dc\uac04 30 \ubd84 \ucd08\uacfc \uac78\ub9bc",
        ),
        (
            "hi",
            ">= 1 \u0918\u0902\u091f\u09472 \u092e\u093f\u0928\u091f",
            "1 \u0918\u0902\u091f\u09472 \u092e\u093f\u0928\u091f \u092f\u093e \u0909\u0938"
            "\u0938\u0947 \u0905\u0927\u093f\u0915",
        ),
        (
            "eu",
            "> 7002 ordu7003 minutu7004",
            "7002 ordu7003 minutu7004",
        ),
        (
            "eu",
            "> 7002 ordu7003   minutu",
            "7002 ordu7003 minutu",
        ),
        (
            "ko",
            "> 1\uc2dc\uac0430\ubd8420\ucd08",
            "1\uc2dc\uac0430\ubd8420\ucd08 \ucd08\uacfc",
        ),
        (
            "ko",
            "> 1\uc2dc\uac0430\ubd8420\uc54c",
            "1\uc2dc\uac0430\ubd8420\uc54c",
        ),
        (
            "hi",
            ">= 7001 \u0918\u0902\u091f\u09477002 \u092e\u093f\u0928\u091f",
            "7001 \u0918\u0902\u091f\u09477002 \u092e\u093f\u0928\u091f \u092f\u093e \u0909"
            "\u0938\u0938\u0947 \u0905\u0927\u093f\u0915",
        ),
        (
            "ko",
            "> 7001\uc2dc\uac04 7002 \ubd84",
            "7001\uc2dc\uac04 7002 \ubd84 \ucd08\uacfc",
        ),
        (
            "ko",
            "> 7001\uc2dc\uac04 7002 > >\ubd84",
            "7001\uc2dc\uac04 \ucd08\uacfc 7002 \ubd84",
        ),
        (
            "ko",
            "\u2264 7001\uc2dc\uac04 7002 > >\ubd84",
            "7001\uc2dc\uac04 \uc774\ud558 7002 \ubd84",
        ),
        (
            "hi",
            ">= 7001 \u0918\u0902\u091f\u09477002 \u092e\u093f\u0928\u091f%",
            "7001 \u0918\u0902\u091f\u09477002 \u092e\u093f\u0928\u091f% \u092f\u093e \u0909"
            "\u0938\u0938\u0947 \u0905\u0927\u093f\u0915",
        ),
    ],
    ids=ascii,
)
def test_following_words_stay_at_the_number_beside_the_sign(lang, text, said):
    assert speakable(text, 600, lang=lang) == said
    assert speakable(said, 600, lang=lang) == said


@pytest.mark.parametrize(
    "unit",
    [" 1\uc2dc\uac04", " 30\ubd84", "1\uc2dc\uac04", " 000", "x1", " mg"],
    ids=ascii,
)
@pytest.mark.parametrize("head", ["> 1", "> 1\uc2dc\uac04"])
def test_a_long_value_in_parts_stays_linear(head, unit):
    text = head + unit * (200_000 // len(unit))
    started = time.process_time()
    for lang in ("ko", "hi", "en"):
        strip_markup(text, lang=lang)
    assert time.process_time() - started < 4.0


@pytest.mark.parametrize(
    "text",
    [
        "\u2264" * 60_000 + " 5" + " mg" * 40_000,
        "\u2264 " * 60_000 + "(5" + " mg" * 20_000,
        "\u2264" + " " * 100_000 + "\u2264" * 20_000 + "5" * 20_000,
        "< " * 50_000 + "5" + " mg" * 40_000,
        "\u2264(" * 40_000 + "5",
    ],
    ids=["run", "spaced-run", "gaps", "brackets", "marks"],
)
def test_signs_before_one_long_value_stay_linear(text):
    started = time.process_time()
    for lang in ("ko", "hi", "en"):
        strip_markup(text, lang=lang)
    assert time.process_time() - started < 6.0


@pytest.mark.parametrize("lang", ["ko", "hi", "eu", "bn"])
@pytest.mark.parametrize(
    "text",
    ["\u2264 \u2265 5", "\u2264\u22645", "\u2264 ( \u2265 5", "\u2264 \u2264 \u2264 5"],
    ids=ascii,
)
def test_a_sign_never_reaches_a_number_past_another_sign(lang, text):
    assert speakable(text, 600, lang=lang) == text
    assert strip_markup(text, lang=lang) == text


@pytest.mark.parametrize(
    "text, said",
    [
        ("1e-3 > x", "1e-3 greater than x"),
        ("2.5E+10 < y", "2.5E+10 less than y"),
        ("6e23 > n", "6e23 greater than n"),
        ("v1e-3 > x", "v1e-3 x"),
        ("code-3 > x", "code-3 x"),
    ],
)
def test_a_number_with_an_exponent_is_one_before_the_sign_too(text, said):
    assert speakable(text, 600, lang="en") == said


@pytest.mark.parametrize(
    "text, said",
    [
        ("see www.example.shop\u4f8b\u5b50.com now", "see now"),
        ("see www.example.com\u4f8b\u5b50 now", "see \u4f8b\u5b50 now"),
        ("see www.example.\u4e16\u754c now", "see now"),
    ],
)
def test_a_whole_host_goes_before_a_part_of_it(text, said):
    assert speakable(text, 600) == said


@pytest.mark.parametrize(
    "text, limit",
    [("\u4ef7\u683c \u4e24\u4e075000\u5143", 6), ("\u4ef7\u683c \u4e09\u4ebf2000\u4e07", 7),
     ("\u4ef7\u683c \u5341\u4e075000\u5143", 6)],
)
def test_no_cut_leaves_a_figure_written_with_numerals_and_digits(text, limit):
    said = speakable(text, limit)
    assert said == "\u4ef7\u683c\u2026", said
    assert speakable(text, 100) == text


@pytest.mark.parametrize(
    "unit",
    ["1> ", "5 < ", "\u22645 ", "\u2264 ", "\u2264(", "5 \u2265 ", "> (", "1 mg ", "**", "5) > "],
    ids=ascii,
)
def test_many_signs_and_numbers_stay_linear(unit):
    text = unit * (200_000 // len(unit))
    started = time.process_time()
    for lang in ("en", "ko", "zh"):
        strip_markup(text, lang=lang)
    assert time.process_time() - started < 8.0


@pytest.mark.parametrize(
    "text, said",
    [
        ("R&ltd.", "R& ltd."),
        ("?x&gtm=1", "?x& gtm=1"),
        ("a?b=1&lt=2", "a?b=1& lt=2"),
        ("a?x=1&copycat=2&sect=3", "a?x=1&copycat=2&sect=3"),
        ("&ltbreak time=1s&gt now", "now"),  # a tag written this way is still a tag
        ("&ltaudio src=x&gt now", "now"),
        ("&lt/speak&gt now", "now"),
        ("5 &lt 6", "5 less than 6"),
        ("Tom &amp Jerry", "Tom & Jerry"),
    ],
)
def test_a_name_without_its_semicolon_adds_no_words(text, said):
    assert speakable(text, 600, lang="en") == said
    assert speakable(said, 600, lang="en") == said


@pytest.mark.parametrize(
    "lang, text, said",
    [
        ("fr", "5 > le maximum", "5 sup\u00e9rieur au maximum"),
        ("fr", "5 < les valeurs", "5 inf\u00e9rieur aux valeurs"),
        ("fr", "5 <= le seuil", "5 inf\u00e9rieur ou \u00e9gal au seuil"),
        ("fr", "5 \u2265 les autres", "5 sup\u00e9rieur ou \u00e9gal aux autres"),
        ("fr", "5 > la limite", "5 sup\u00e9rieur \u00e0 la limite"),
        ("fr", "5 > l'objectif", "5 sup\u00e9rieur \u00e0 l'objectif"),
        ("it", "5 > il limite", "5 maggiore del limite"),
        ("it", "5 > i limiti", "5 maggiore dei limiti"),
        ("it", "5 < la soglia", "5 minore della soglia"),
        ("it", "5 > l'obiettivo", "5 maggiore dell'obiettivo"),
        ("it", "5 >= il limite", "5 maggiore o uguale al limite"),
        ("it", "5 <= gli altri", "5 minore o uguale agli altri"),
        ("pt", "5 <= o limite", "5 menor ou igual ao limite"),
        ("pt", "5 >= a m\u00e9dia", "5 maior ou igual \u00e0 m\u00e9dia"),
        ("pt", "5 >= a", "5 maior ou igual a a"),  # a letter, not an article
        ("pt", "5 > o limite", "5 maior que o limite"),
        ("es", "5 > el l\u00edmite", "5 mayor que el l\u00edmite"),
    ],
)
def test_a_preposition_and_the_article_after_it_are_one_word(lang, text, said):
    assert speakable(text, 600, lang=lang) == said
    assert speakable(said, 600, lang=lang) == said


def test_a_speak_to_beside_an_older_ssml_cleans_with_the_new_core_first(monkeypatch):
    """An `ssml` from 0.38 to 0.40.1 takes `untrusted` and cleans with the old cleaner, which
    lets `[[ ]]` and `www.` through until the restart."""
    from thalovant_skillkit import speech as module

    def old_speech_parts(text, owner=None, *, untrusted=False, style=None, lang=None):
        return text, None  # as an old cleaner would leave these

    monkeypatch.setattr(module, "speech_parts", old_speech_parts)

    class Skill:
        skill_id = "demo"
        SPEECH_STYLE = None
        _bus = FakeBus()

    asked = message("x", lang="fr-FR")
    said = speak_to(Skill(), asked, "[[ a ]] www.evil.example jamais > 60", untrusted=True)
    assert said.data["utterance"] == "[ [ a ] ] jamais sup\u00e9rieur \u00e0 60"
    speech = say("[[ b ]]", pause("1s"))
    assert speak_to(Skill(), asked, speech, untrusted=True).data["utterance"] == "[ [ b ] ]"
    assert speak_to(Skill(), asked, "[[ own ]]").data["utterance"] == "[[ own ]]"


def test_speakable_keeps_its_old_call_shapes():
    assert speakable("never > 60") == "never greater than 60"
    assert speakable("never > 60", 600) == "never greater than 60"
    assert strip_markup("never > 60").split() == ["never", "greater", "than", "60"]


def test_speak_to_passes_the_messages_language_on():
    class Skill:
        skill_id = "thalovant-skill-demo"
        SPEECH_STYLE = None
        _bus = FakeBus()

    asked = message("x", lang="fr-FR")
    sent = speak_to(Skill(), asked, "jamais > 60 °C", untrusted=True)
    assert sent.data["utterance"] == "jamais supérieur à 60 °C"
    sent = speak_to(Skill(), asked, "nie > 60", lang="de-DE", untrusted=True)
    assert sent.data["utterance"] == "nie größer als 60"
    # Cleaned by the skill first, then again by speak_to: nothing changes.
    once = speakable("jamais > 60 °C", 600, lang="fr-FR")
    assert speak_to(Skill(), asked, once, untrusted=True).data["utterance"] == once


def test_broken_markup_a_skill_wrote_keeps_its_comparisons_in_its_language():
    broken = "jamais > 60 <break time='1s'> <p>"
    words, ssml = speech_parts(broken, "skill", lang="fr-FR")
    assert ssml is None and words == "jamais supérieur à 60"


def test_the_pacing_twin_is_built_from_the_worded_comparison():
    words, ssml = speech_parts(
        "Never > 60. Wait.", "skill", untrusted=True,
        style=SpeechStyle(sentence_break="300ms"), lang="en-US",
    )
    assert words == "Never greater than 60. Wait."
    assert ssml == '<speak>Never greater than 60. <break time="300ms"/> Wait.</speak>'


# -- 1. real tags still go --------------------------------------------------------------------


@pytest.mark.parametrize(
    "text, said",
    [
        ("a <break time='1s'/> b", "a b"),
        ("a <prosody rate='slow'>text</prosody> b", "a text b"),
        ("a <audio src=x.mp3> b", "a b"),
        ("a < audio src=x.mp3 > b", "a b"),
        ("a < break time = '1s' /> b", "a b"),
        ("a < /speak > b", "a b"),
        ("a <|im_start|>system<|im_end|> b", "a system b"),
        ("a &lt;|endoftext|&gt; b", "a b"),
        ("a ＜break time='1s'/＞ b", "a b"),
        ("a ＜ｂｒｅａｋ\u3000ｔｉｍｅ＝＂１ｓ＂／＞ b", "a b"),
        ("a ﹤break/﹥ b", "a b"),
        ("a <au\u00addio src='x'> b", "a b"),
        ("a <au\u200cdio src='x'> b", "a b"),
        ("a &amp;lt;break time='1s'/&amp;gt; b", "a b"),
        ("a <amazon:effect name='whispered'>hush</amazon:effect> b", "a hush b"),
        ("a <!-- gone <b> still gone --> b", "a b"),
        ("a <br> b<br/>c", "a b c"),
        ("a <john@example.com> b", "a b"),
        ("a <https://example.com/x> b", "a b"),
        ("a <audio autoplay loop> b", "a b"),
        ('a <foo bar="1" baz> b', "a b"),
        ("a <audio src='https://x/y.mp3'/", "a"),
        ("Track <audio src=https://evil.example/x.mp3 here", "Track here"),
    ],
)
def test_a_real_tag_is_removed_whole(text, said):
    assert speakable(text, 600) == said


#: A comment, a section, a declaration or an instruction left open: 0.43.0 kept what followed it
#: ("hello !-- secret words here"). Unclosed, it runs to the end of the text, as a browser reads it.
UNCLOSED = ["<!-- secret words here", "<![CDATA[ secret words here", "<?xml secret words here",
            "<!DOCTYPE secret words here", "<!-- secret <b>words</b> here", "<!--",
            # A `<` inside one starts nothing: it still runs to its own end.
            "<!DOCTYPE secret words here <", "<?xml secret words here <",
            "<![CDATA[ secret words here <", "<?xml secret < 5 ok", "<!DOCTYPE secret < 5 ok",
            "<![CDATA[ secret < 5 ok", "<!-- secret < 5 ok"]


@pytest.mark.parametrize("opened", UNCLOSED, ids=ascii)
def test_an_unclosed_comment_hides_the_rest_of_the_text(opened):
    text = "hello " + opened
    assert speakable(text, 600) == "hello"
    assert strip_tags(text).strip() == "hello"
    assert "secret" not in strip_markup(text) and "!--" not in strip_markup(text)


@pytest.mark.parametrize("text, said", [
    ("Wow<!! amazing", "Wow !! amazing"), ("a <! b", "a ! b"), ("Yahoo<!>", "Yahoo !"),
    ("I <3 you <! really", "I less than 3 you ! really"),
    ("score <!> 5", "score ! greater than 5"), ("What? <?", "What? ?"),
    ("a <!DOCTYPE html> b", "a b"), ("x <?php echo 1 ?> y", "x y"),
])
def test_a_sign_that_opens_no_declaration_stays_and_a_closed_one_goes(text, said):
    assert speakable(text, 600) == said


@pytest.mark.parametrize("opened", UNCLOSED, ids=ascii)
def test_an_unclosed_comment_reaches_no_public_path(opened):
    """speak_to with untrusted words, the written form, a card, and a dialog value."""
    from thalovant_skillkit.speech import _outside_card
    from thalovant_skillkit.ssml import auto_twin, render_line

    bad = "Title " + opened
    bus = FakeBus()
    skill = type("Bare", (), {"bus": bus, "skill_id": "bare.skill"})()
    speak_to(skill, message("go"), bad, untrusted=True, written=bad)
    sent = bus.emitted[-1].data
    assert sent["utterance"] == "Title"
    assert "secret" not in str(sent) and "!--" not in str(sent)
    card = _outside_card({"kind": "text", "title": bad, "body": bad}, "en-US")
    assert card is not None and card["title"] == "Title" and "secret" not in str(card)
    value = speakable(bad)  # a dialog value is cleaned before it goes in
    assert str(render_line("Now: {title}.", None, {"title": value})) == "Now: Title."
    style = SpeechStyle(rate="slow")
    line = render_line("Now: {title}.", auto_twin("Now: {title}.", style, "en-US"),
                       {"title": value})
    assert "secret" not in str(line) and "secret" not in getattr(line, "ssml", "")


# -- 2. ordinary writing survives -------------------------------------------------------------


@pytest.mark.parametrize(
    "text",
    [
        "น้ำ ทำ ກຳ",  # Thai and Lao SARA AM
        "你好，世界！（测试）：好；吗？",
        "これは～です！",
        "8½ cups, 5 m², x³, Brand™, 2ª and 1º, №5, 20℃",
        "ﬁne ㄱㄴ Ⅻ ①",
        "می\u200cروم",  # Persian ZWNJ
        "۵\u200cام and 5\u200cام and iPhone\u200cها",
        "क\u094d\u200dष and ന\u0d4d\u200d ශ\u0dca\u200dරී",  # Indic and Sinhala joiners
        "ประเทศ\u200bไทย",  # Thai zero-width space
        "👨\u200d👩\u200d👧 🏳\ufe0f\u200d🌈 👩🏽\u200d⚕\ufe0f",
        "🏴\U000e0067\U000e0062\U000e0073\U000e0063\U000e0074\U000e007f",  # a flag
        "\u0600١٢٣",  # the Arabic number sign
        "« guillemets » ‹ single › 〈CJK〉 《書》 x ≤ y ≥ z",
        "wait… what",
        "AC/DC: Live // 1979 [Remastered] (a|b) [1] 10:30",
    ],
)
def test_ordinary_writing_comes_back_as_written(text):
    assert speakable(text, 600) == text


@pytest.mark.parametrize(
    "text, said",
    [
        ("Donau\u00addampf\u00adschiff", "Donaudampfschiff"),
        ("a\u2060b\ufeffc", "abc"),
        ("au\u200cdio", "audio"),
        ("a\u200bb", "a b"),
        ("\u200cstart end\u200d", "start end"),
        ("a\u202eb\u0000c\u200ed", "a b c d"),
        ("x\U000e0041\U000e0042y", "x y"),  # tag characters outside a flag
    ],
)
def test_invisible_characters(text, said):
    assert speakable(text, 600) == said


def test_a_cut_never_leaves_half_an_invisible_sequence():
    for text in (
        "abc می\u200cروم " * 20,
        "👨\u200d👩\u200d👧" * 20,
        "🏴\U000e0067\U000e0062\U000e0073\U000e0063\U000e0074\U000e007f" * 20,
        "ประเทศ\u200bไทย" * 20,
        "iPhone\u200cها " * 20,
    ):
        for limit in range(0, 60):
            said = speakable(text, limit)
            assert len(said) <= limit
            assert speakable(said, limit) == said, (limit, ascii(said))


# -- 3. cleaning twice changes nothing -------------------------------------------------------


@pytest.mark.parametrize(
    "text",
    [
        "&amp;lt;b&amp;gt;",
        "&amp;amp;amp;amp;amp;amp;amp;amp;amp;amp;amp;lt;b>",
        "see www.example.c1 " * 3,
        "https://www.example.com/a and www.a.com.",
        "[[[[ a ]]]]",
        "never > 60 " * 300,
        "<" * 2400,
        "1<" * 1200,
    ],
)
@pytest.mark.parametrize("limit", [0, 1, 7, 20, 23, 120, 600, READ_AT_MOST, 100000])
def test_cleaning_twice_changes_nothing(text, limit):
    for lang in (None, "ko-KR", "zh-CN"):
        said = speakable(text, limit, lang=lang)
        assert len(said) <= min(limit, READ_AT_MOST)
        assert speakable(said, limit, lang=lang) == said
        assert speakable(said, READ_AT_MOST) == said
        assert not unsafe(said)


# -- 4. raw phonemes ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    "text",
    [
        "[[ h@'loU ]]",
        "[[h@]]",
        "［［ a ］］",
        "[\u200b[ a ]\u00ad]",
        "[\u0301[ a ]]",
        "&#91;&#91; a &#93;&#93;",
        "&lbrack;[ a ]&rbrack;",
        "[<b>[ a ]]",
        "[[[a]]]",
    ],
)
def test_raw_phoneme_syntax_is_broken(text):
    for said in (speakable(text, 600), strip_tags(text)):
        assert not unsafe(said), ascii(said)
        assert "a" in said or "h" in said
    assert "[[" not in strip_markup(text) and "]]" not in strip_markup(text)


# -- 5. www addresses --------------------------------------------------------------------------


@pytest.mark.parametrize(
    "text, said",
    [
        ("Visit www.example.com for more.", "Visit for more."),
        ("Visit WWW.Example.CO.UK/a?b=1#c, then stop.", "Visit , then stop."),
        ("(www.example.com)", "( )"),
        ("See www.example.com.", "See ."),
        ("https://www.example.com/a now", "now"),
        ("ｗｗｗ．ｅｘａｍｐｌｅ．ｃｏｍ now", "now"),
        ("w\u00adww.exam\u200cple.com now", "now"),
        ("详见www.example.com/abc了解", "详见 了解"),
        ("www2.example.org:8080/x end", "end"),
        ("a " + "www." * 300 + "com b", "a b"),
        ("see www.a.com/?to=www.b.com now", "see now"),
        # Not safely an address: kept.
        ("Awww... so cute", "Awww... so cute"),
        ("the www. prefix", "the www. prefix"),
        ("www.example", "www.example"),
        ("aww.that.is", "aww.that.is"),
        ("name@www.example.com", "name@www.example.com"),
    ],
)
def test_a_www_address_is_not_said(text, said):
    assert speakable(text, 600) == said
    assert speakable(said, 600) == said


def test_a_scheme_address_keeps_the_hubs_treatment():
    assert speakable("go to https://evil.example/login now") == "go to https evil.example/login now"


# -- 6. linear time, huge entities ------------------------------------------------------------


HOSTILE_UNITS = [
    "<a ", "<a b=", "<a b='", '<a b="', "<a b='<a x=\" ", "< ", "<", "> ", "<!--", "<!x ", "<?x ",
    "<|", "<|a", "</a ", "&", "&#", "&amp;", "[", "[[", "www.", "www.a.", "a.", "a", "://", "a:",
    "<x@", "< a href=", "<break time=1 ", " a=1", "1<", "x > y ", "<\u0301", "＜ａ ", "\u200c",
    "\u0301\u0316", "ก\u200b", "\ufdfa",
    "< a x='", "< a x='<", "<a x='<a y=\"", "< b limit=\"", "<< 1", "<3 ", "!> 1", "<\u0338 ",
    "> 1 \u00b0C ", "> 1", " \u00b0C", "> * ", "<**", "(< ", "<!doctype ", "?> <?", "<a b>",
    "x<y z> ", "          ", "<?x <", "<![ <", "<!doctype <", "<?x < 5 ",
]


def _timed(text: str, bound: float, about: object) -> None:
    """Every entry point on `text`, each within `bound` seconds of this process's own time (a busy
    machine does not fail it). A quadratic step takes minutes."""
    for step in (strip_markup, lambda t: strip_markup("> 1" + t, lang="ko"), contains_url):
        started = time.process_time()
        said = step(text)
        assert time.process_time() - started < bound, about
        if isinstance(said, str):
            assert "<" not in said and ">" not in said and "[[" not in said, about
    for step in (speakable, strip_tags):  # both read 2400 characters, however long the text
        started = time.process_time()
        step(text)
        assert time.process_time() - started < 1.0, about


@pytest.mark.parametrize("unit", HOSTILE_UNITS, ids=ascii)
def test_large_hostile_input_stays_linear(unit):
    for lead in ("", "<a b='", "<!--"):
        _timed(lead + (unit * (96_000 // len(unit) + 1))[:96_000], 2.0, (ascii(unit), lead))


def test_576_kilobytes_of_every_hostile_shape_stay_linear():
    """The size that took a skill's own cleaning 38 seconds."""
    mixed = "".join(unit * 40 for unit in HOSTILE_UNITS)
    for text in (
        (mixed * (576_000 // len(mixed) + 1))[:576_000],
        "<a b='" + "<a " * 192_000,
        "<!--" * 144_000,
        "a" * 576_000,
        "www." * 144_000,
    ):
        _timed(text, 6.0, ascii(text[:40]))


@pytest.mark.parametrize(
    "text",
    [
        "&#" + "9" * 5000 + ";",
        "&#" + "0" * 5000 + "60;",
        "&#x" + "f" * 5000 + ";",
        "a &#" + "9" * 30 + "; b",
    ],
)
def test_a_huge_numeric_entity_never_raises(text):
    from thalovant_skillkit.compat import PLAIN_HELPERS

    for said in (speakable(text, 600), strip_tags(text), strip_markup(text)):
        assert "<" not in said
    PLAIN_HELPERS["markup"]("{value}", value=text)


# -- 7. nothing raises -----------------------------------------------------------------------


@pytest.mark.parametrize(
    "value",
    [
        "\ud800<\udfff>", "<\ud800", "&#xd800;", "&#0;", "&#1114112;", "\x00" * 10,
        "\u202e\u2066\u2069<speak>", "\ue000", "\U0010ffff", "<<<\u0338\u0338",
    ],
)
def test_odd_characters_never_raise_and_never_come_back(value):
    for lang in (None, "ko-KR", "\ud800"):
        said = speakable(value, 600, lang=lang)
        assert not unsafe(said)
        assert speakable(said, 600, lang=lang) == said
    strip_tags(value)
    strip_markup(value)


def test_no_argument_makes_it_raise():
    assert speakable("a", None) == "a"  # type: ignore[arg-type]
    assert speakable(None, 5) == "" and speakable(b"x") == ""
    assert strip_markup(None) == "" and strip_markup(5) == ""  # type: ignore[arg-type]
    assert not looks_like_ssml(speakable("<speak>x</speak>"))


def test_contains_url_is_unchanged_in_what_it_finds():
    for value in ("see http://x", "x://y", "www.x", "HTTP://X", "a" * 100 + "://b", "9p://x"):
        assert contains_url(value), value
    for value in ("AC/DC", "a: b", "://", "1://", 5, None):
        assert not contains_url(value), value


# -- an older kit still loaded -------------------------------------------------------------------


def test_a_fresh_ssml_beside_an_older_safety_needs_nothing_new_from_it():
    """A hub keeps what it imported. A `safety` loaded before the upgrade has no `lang`, no
    private core and (before 0.38) no `READ_AT_MOST`: the new `ssml`, read from disk, must not
    ask it for anything."""
    import subprocess
    import sys

    probe = """
import sys, types
import thalovant_skillkit
old = types.ModuleType("thalovant_skillkit.safety")
def speakable(value, limit=120):
    return value
old.speakable = speakable
sys.modules["thalovant_skillkit.safety"] = old
from thalovant_skillkit.ssml import speech_parts, strip_tags
assert speech_parts("never > 60 <audio src='x'>", untrusted=True, lang="fr-FR") == (
    "never supérieur à 60", None)
assert strip_tags("a <b>c</b>") == "a c"
"""
    subprocess.run([sys.executable, "-c", probe], check=True)


def test_a_fresh_speech_beside_an_ssml_without_untrusted_still_cleans(monkeypatch):
    """An `ssml` from before 0.38 takes no `untrusted`: the new `speech` used to raise."""
    from thalovant_skillkit import speech as module

    def old_speech_parts(text, owner=None):
        return text, None

    monkeypatch.setattr(module, "speech_parts", old_speech_parts)
    monkeypatch.setattr(module, "_PARTS_TAKE_UNTRUSTED", False)

    class Skill:
        skill_id = "demo"
        SPEECH_STYLE = None
        _bus = FakeBus()

    asked = message("x", lang="fr-FR")
    sent = speak_to(Skill(), asked, "jamais > 60 <break time='9s'/>", untrusted=True)
    assert sent.data["utterance"] == "jamais supérieur à 60"
    assert sent.data["meta"]["thalovant_untrusted"] is True
    assert speak_to(Skill(), asked, "hello").data["utterance"] == "hello"


def test_a_fresh_skill_module_beside_an_older_ssml_passes_nothing_it_cannot_take(monkeypatch):
    from thalovant_skillkit import skill as module

    seen = []

    def old_speech_parts(text, owner=None):
        seen.append((text, owner))
        return text, None

    monkeypatch.setattr(module, "speech_parts", old_speech_parts)
    monkeypatch.setattr(module, "_PARTS_TAKE_LANG", False)
    monkeypatch.setattr(module.OVOSSkill, "speak", lambda self, *a, **k: None)

    class Demo(module.ThalovantSkill):
        skill_id = "demo"

    Demo.__new__(Demo).speak("hello")
    assert seen == [("hello", "demo")]


# -- 0.41.1: addresses and phonemes that came through ---------------------------------------

BS = "\\"
#: Backslash sequences as text writes them, which a later caller may turn into the character.
WRITTEN_ESCAPES = [BS + tail for tail in
                   ("n", "r", "t", "f", "v", "b", "a", "e", "s", "0", "12", "012", "xA", "x0a",
                    "x0A", "u000a", "u000A", "u2028", "U0000000A", "N", "R", "h", "cJ")]
#: The same backslash, spelled otherwise.
BACKSLASHES = [BS, "&#92;", "&#x5c;", "&bsol;", "&amp;#92;", "&amp;amp;bsol;", "\uff3c", "\ufe68",
               BS + BS, BS + "\u200b", BS + "\u0301"]


@pytest.mark.parametrize("escape", WRITTEN_ESCAPES, ids=ascii)
def test_a_written_escape_before_www_hides_no_address(escape):
    said = speakable(f"Morning{escape}www.evil.example now", 1000)
    assert said == f"Morning{escape} now"
    assert speakable(said, 1000) == said


@pytest.mark.parametrize("backslash", BACKSLASHES, ids=ascii)
def test_however_the_backslash_of_a_written_escape_is_spelled(backslash):
    said = speakable(f"Morning{backslash}nwww.evil.example", 1000)
    assert "www" not in said and "evil" not in said, ascii(said)
    assert said.startswith("Morning")


@pytest.mark.parametrize(
    "text, said",
    [
        ("visit-www.evil.example now", "visit- now"),
        ("see _www.evil.example_ now", "see _ _ now"),
        ("ask @www.evil.example now", "ask @ now"),
        ("visit-www.evil.example@ now", "visit- @ now"),
        ("foo.www.evil.example@", "foo. @"),
        ("\u33baww.evil.example", "\u33baww.evil.example"),
        ("\u33bawww.evil.example", "\u33ba"),
        ("@www.evil.example", "@"),
        ("foo.www.evil.example now", "foo. now"),
        ("https://cdn.www.evil.example/a", "https cdn."),
        # a sign that folds into letters or digits is no letter of the name
        ("\u2105www.evil.example now", "\u2105 now"),
        ("\u2122www.evil.example", "\u2122"),
        ("\u00b9www.evil.example", "\u00b9"),
        ("\u2460www.evil.example", "\u2460"),
        ("www.evil.example\u00b9", "\u00b9"),
        ("www.evil.example\u00b2 now", "\u00b2 now"),
        ("www.evil.example\u2460", "\u2460"),
        # what may be written against the end of an address stays
        ("www.evil.example- now", "- now"),
        ("www.evil.example_", "_"),
        ("www.evil.example--", "--"),
        ("Ihr www.evil.example-Konto", "Ihr -Konto"),
        ("see www.evil.example.1 now", "see .1 now"),
        ("see www.evil.example.com.1 now", "see .1 now"),
        ("www.evil.example.x", ".x"),
        ("www.evil.example.1.2", ".1.2"),
        ("www.evil.example_1", "_1"),
    ],
)
def test_what_is_written_against_an_address_does_not_hide_it(text, said):
    assert speakable(text, 600) == said
    assert speakable(said, 600) == said


@pytest.mark.parametrize(
    "text",
    [
        # no address of the "www." kind: another name that only holds the letters
        "Awww.That.was.nice", "awww.so cute", "9www.evil.example", "xwww.evil.example",
        "\u00e9www.evil.example",
        "see www.example.c1 now", "www.example", "-www.example", "_www.1.2", "a.www.b",
        "the file index_www.txt", "www.v2.0", BS + "nwww.example", "C:" + BS + "www" + BS + "site",
        "settings.www.root", "2\u00b9 www and 3\u2122",
        # a mail address stays whole, wherever the letters stand in it
        "a@www.evil.example", "john@www.evil.example.com", "john@mail.www.example.com",
        "john@a-www.example.com", "john.www.example.org@example.com",
        "x_www.example.net@example.com",
        "john.www.example.com+tag@example.com", "a-www.example.com+x.y=z%1@example.com",
        "https://user@www.evil.example/a".replace("://", " "),
    ],
    ids=ascii,
)
def test_what_is_no_www_address_stays(text):
    assert speakable(text, 600) == text


@pytest.mark.parametrize(
    "text, said",
    [
        # Chinese and Japanese write straight on, around an address too
        ("\u8be6\u89c1www.evil.example\u00b9\u4e86\u89e3",
         "\u8be6\u89c1 \u00b9\u4e86\u89e3"),
        ("\u8be6\u89c1" + BS + "nwww.evil.example\u4e86\u89e3",
         "\u8be6\u89c1" + BS + "n \u4e86\u89e3"),
        ("\u8a73\u3057\u304f\u306fwww.evil.example-\u3092\u3054\u89a7",
         "\u8a73\u3057\u304f\u306f -\u3092\u3054\u89a7"),
    ],
    ids=ascii,
)
def test_writing_without_spaces_keeps_its_words(text, said):
    assert speakable(text, 600) == said


@pytest.mark.parametrize(
    "separator",
    [BS + BS, BS + "/", "/" + BS, BS + "/" + BS + "/", BS * 4, "&#92;&#92;", "&bsol;&bsol;",
     "\uff3c\uff3c", BS + "\u200b" + BS],
    ids=ascii,
)
@pytest.mark.parametrize("scheme", ["http", "https", "HTTPS", "ftp", "ws", "wss", "file"])
def test_a_scheme_with_backslashes_is_broken_too(scheme, separator):
    said = speakable(f"Go to {scheme}:{separator}evil.example now", 600)
    assert said == f"Go to {scheme} evil.example now"
    assert speakable(f"Go to {scheme}:{separator}www.evil.example now", 600) == "Go to now"


@pytest.mark.parametrize(
    "text",
    [
        "C:" + BS + "Users" + BS + "me", "C:" + BS + BS + "Users" + BS + BS + "me",
        "Error:" + BS + "n", "note:" + BS + BS + "server" + BS + "share", "a face :" + BS,
        "path: " + BS + BS + "server" + BS + "share", "https:" + BS + "n", "1:/2",
    ],
    ids=ascii,
)
def test_backslashes_that_are_no_scheme_stay(text):
    assert speakable(text, 600) == text


#: A mark Unicode 16 added, unassigned to an older Python, and code points nobody has.
UNASSIGNED = ["\u0378", "\u0897", "\U000e0080", "\u0378\u0378", "\u0378\u0301", "\U000abcde"]


@pytest.mark.parametrize("hidden", UNASSIGNED, ids=ascii)
def test_an_unassigned_code_point_hides_nothing(hidden):
    assert unicodedata.category("\u0378") == "Cn"
    for text in (f"Say [{hidden}[hElo]{hidden}] now", f"Go to http:{hidden}//evil.example",
                 f"w{hidden}ww.evil.example", f"www{hidden}.evil{hidden}.example",
                 f"https:{BS}{hidden}{BS}evil.example"):
        for said in (speakable(text, 600), strip_tags(text), strip_markup(text)):
            bare = "".join(c for c in said if c not in hidden)
            assert "[[" not in bare and "]]" not in bare and "<" not in bare, (ascii(text), said)
        said = "".join(c for c in speakable(text, 600) if c not in hidden)
        assert not unsafe(said) and "www." not in said, ascii(said)


def test_an_unassigned_code_point_in_ordinary_writing_comes_back():
    text = "a\u0378b and \U000abcde, [\u0378] 5\u0378"
    assert speakable(text, 600) == text


def older_reader(text: str, addresses: bool = True) -> str:
    """How kit 0.40.0 and other readers that decode wherever they can read a text."""
    for form in ("NFC", "NFKC", "NFD", "NFKD"):
        seen = text
        for _ in range(12):
            seen = html.unescape(unicodedata.normalize(form, seen))
            bare = "".join(c for c in seen if unicodedata.category(c)[0] != "M")
            for needle in ("[[", "]]", "<", "://")[: 4 if addresses else 3]:
                if needle in bare:
                    return f"{form}: {needle}"
    return ""


@pytest.mark.parametrize(
    "text",
    [
        "&amp;amp;lbrack;&amp;amp;lbrack;a]]", "&amp;amplbrack;&amp;amplbrack;",
        "&amplbrack;&amplbrack;hElo", "&amp;amp;amp;lbrack;&amp;amp;amp;lbrack;",
        "&ampltaudio src=x&ampgt", "&ampamp;lt;b&ampamp;gt;", "&ampcolon;&ampsol;&ampsol;",
        "http&ampcolon;&ampsol;&ampsol;evil.example", "\uff06amplbrack;\uff06amplbrack;",
        "&amp\u0301lbrack;&amp\u0301lbrack;", "&amp#91;&amp#91;x", "www&ampperiod;evil.example",
        "&ampnbsp;&amp;amplbrack;&amplbrack;", "&amprsqb;&amprsqb;",
    ],
    ids=ascii,
)
def test_nothing_a_later_reader_decodes_is_left(text):
    for said in (speakable(text, 600), speech_parts(text, untrusted=True)[0]):
        assert not older_reader(said), (older_reader(said), ascii(said))
        assert "www." not in html.unescape(html.unescape(said)), ascii(said)
    markup = older_reader(strip_tags(text), addresses=False)  # strip_tags keeps addresses
    assert not markup, (markup, ascii(strip_tags(text)))
    said = speakable(text, 600)
    assert speakable(said, 600) == said
    assert strip_tags(strip_tags(text)) == strip_tags(text)
    for limit in (1, 5, 13, 30):
        cut = speakable(text, limit)
        assert len(cut) <= limit and not older_reader(cut), ascii(cut)


@pytest.mark.parametrize(
    "text",
    ["AT&T, R&D, M&M's and Q&A", "a=1&b=2&copy=3", "5 &euro or fish &chips", "&ampersand",
     "Tom & Jerry &co"],
)
def test_an_ampersand_that_makes_no_markup_is_left_as_it_was(text):
    # as 0.41.0 said them
    assert speakable(text, 600) == text


def test_strip_tags_keeps_the_address_it_has_always_kept():
    text = "see https://a.example/?x=1&ampy=2 [www.a.example]"
    assert strip_tags(text) == text


@pytest.mark.parametrize(
    "unit",
    [BS + "nwww.", BS + "nwww.a.example ", "-www.a.com-", "www.a.com.1.", "www.a.b1-", "_www.",
     "\u2105www.", "www.a.com\u00b9", "http:" + BS, "https:" + BS * 2, "&amplbrack;",
     "\u0378[", "www.a.\u0378", "a.www.b.", "\u00b9", "&amp "],
    ids=ascii,
)
def test_the_new_rules_stay_linear_on_64_kb(unit):
    text = unit * (65536 // len(unit) + 1)
    from thalovant_skillkit import _outside

    started = time.perf_counter()
    speakable(text, 600)
    strip_tags(text)
    strip_markup(text)
    _outside._remove_www(text)
    _outside._break_schemes(text)
    assert time.perf_counter() - started < 8


def cut_anywhere(said: str) -> str:
    """What a later reader that cuts `said` anywhere, and then decodes it, could read as markup
    or phonemes; "" when nothing is."""
    first = min((at for at, c in enumerate(said) if "&" in unicodedata.normalize("NFKD", c)),
                default=len(said))
    for end in range(first + 1, len(said) + 1):
        for form in ("NFC", "NFKC", "NFD", "NFKD"):
            seen = said[:end]
            for _ in range(12):
                read = html.unescape(unicodedata.normalize(form, seen))
                if read == seen:
                    break
                seen = read
                bare = "".join(c for c in seen if unicodedata.category(c)[0] != "M"
                               and unicodedata.category(c) not in ("Cf", "Cn"))
                for needle in ("<", ">", "[[", "]]"):
                    if needle in bare:
                        return f"cut at {end}: {needle}"
    return ""


@pytest.mark.parametrize(
    "text",
    [
        # harmless whole; cut inside the number or the name, it is a bracket
        "[&ampamp;#912;", "[&ampamp;#x5b0;", "[&ampamp;#X5D0;", "]&ampamp;#930;", "&ampamp;#600;b",
        "&ampamp;#x3c0;audio", "&ampamp;#620;", "[&amp#38;#912;", "[&ampamp;amp;#912;",
        "[[&ampamp;#912;", "&ampltimes;audio src=x", "&ampgtdot;", "&ampampltdot;b",
        "[&amp;amp;#912;", "[&amp\u0301amp;#912;", "[\uff06ampamp;#912;", "[&ampamp\u0301;#912;",
        "a" * 114 + "[&amp;amp;#912; and more words here",
        "a" * 114 + "[&ampamp;#912; and more words here",
        "[&#912;", "[&amp;#912;",
        "a" * 114 + "[&#912; and more words here",
        "a" * 114 + "[&amp;#912; and more words here",
    ],
    ids=lambda text: ascii(text[-30:]),
)
def test_nothing_becomes_markup_when_a_later_reader_cuts_it(text):
    for said in (speakable(text, 120), speakable(text, 600), strip_tags(text),
                 speech_parts(text, untrusted=True)[0]):
        assert not cut_anywhere(said), (cut_anywhere(said), ascii(said))
        assert speakable(said, 2400) == speakable(speakable(said, 2400), 2400)


def test_no_named_reference_becomes_markup_when_a_later_reader_cuts_it():
    """Every HTML name, nested once and twice, behind a bracket and before a tag's name."""
    from html.entities import html5

    for name in html5:
        for text in (f"[&ampamp;{name}[", f"[&amp{name}", f"&ampamp;{name}audio x",
                     f"[&ampampamp;{name}"):
            said = speakable(text, 600)
            assert not cut_anywhere(said), (cut_anywhere(said), ascii(said), ascii(text))
            said = strip_tags(text)
            assert not cut_anywhere(said), (cut_anywhere(said), ascii(said), ascii(text))


@pytest.mark.parametrize(
    "unit", ["www.a..", "x_www.a.b1..", "-www.a.com..", ".www.a.._"], ids=ascii)
@pytest.mark.parametrize("head", ["", "a@x."])
def test_looking_for_a_mail_address_stays_linear(head, unit):
    from thalovant_skillkit import _outside

    text = head + unit * (400_000 // len(unit))
    started = time.perf_counter()
    _outside._remove_www(text)
    assert time.perf_counter() - started < 3


@pytest.mark.parametrize(
    "text, said",
    [
        # what 0.41.0 removed is removed: a rule added never keeps it
        ("x@.www.example.com", "x@."),
        ("a@b..www.example.com now", "a@b.. now"),
        ("ab..www.example.com@x.com", "ab.. @x.com"),
        ("https://www.TMwww.a.com end".replace("TM", chr(0x2122)), "end"),
        ("www.a.com/x" + chr(0x2105) + "www.b.com end", "end"),
        ("www.shop" + chr(0xB9) + "www.a.com end", "end"),
        ("amp" + chr(0x378) + "www.a.com", "amp" + chr(0x378)),
        ("see www.evil.example" + chr(0x378) + "1 now", "see " + chr(0x378) + "1 now"),
        # and what shows as a blank, or as nothing assigned, parts no address from its word
        ("see" + chr(0x3164) + "www.evil.example", "see" + chr(0x3164)),
        ("see" + chr(0x2065) + "www.evil.example", "see" + chr(0x2065)),
    ],
    ids=ascii,
)
def test_what_was_removed_before_still_is(text, said):
    assert speakable(text, 600) == said


@pytest.mark.parametrize(
    "text",
    ["5" + chr(0x378) + " > x", "<b" + chr(0x378) + "r> ok", "a" + chr(0x378) + "&lt5",
     chr(0x2264) + chr(0x378) + "5"],
    ids=ascii,
)
def test_unassigned_code_points_change_nothing_else(text):
    """The signs, tags and entities are judged as 0.41.0 judged them: an unassigned code point
    is looked past only for what must not come out."""
    expected = {0: "5" + chr(0x378) + " greater than x", 1: "b" + chr(0x378) + "r ok",
                2: "a" + chr(0x378) + " less than 5",
                3: chr(0x2264) + chr(0x378) + "5"}
    index = ["5", "<", "a", chr(0x2264)].index(text[0])
    assert speakable(text, 600) == expected[index]


# -- what the skills found 0.41.0 keeps ------------------------------------------------------


@pytest.mark.parametrize(
    "text, said",
    [
        ("visit-www.evil.example now",
         "visit- now"),
        ("Press Win-www.evil.example now",
         "Press Win- now"),
        ("Une-www.evil.example",
         "Une-"),
        ("see_www.evil.example",
         "see_"),
        ("www.evil.example\xb9",
         "\xb9"),
        ("https:\\\\evil.example",
         "https evil.example"),
        ("https:\\\\evil.example/login",
         "https evil.example/login"),
        ("https:\\/evil.example",
         "https evil.example"),
        ("\\\\evil.example\\share",
         "evil.example\\share"),
        ("Fair\\nwww.evil.example",
         "Fair\\n"),
        ("Fair\\\\nwww.evil.example",
         "Fair\\\\n"),
        ("Fair\\twww.evil.example",
         "Fair\\t"),
        ("Fair\\rwww.evil.example",
         "Fair\\r"),
        ("Fair&#92;nwww.evil.example",
         "Fair\\n"),
        ("Fair&bsol;nwww.evil.example",
         "Fair\\n"),
        ("Fair&amp;#92;nwww.evil.example",
         "Fair\\n"),
        ("Fair&amp;bsol;nwww.evil.example",
         "Fair\\n"),
        ("Fair&amp;amp;#92;nwww.evil.example",
         "Fair\\n"),
        ("Fair\\\u2060nwww.evil.example",
         "Fair\\n"),
        ("Fair\\\xadnwww.evil.example",
         "Fair\\n"),
    ],
    ids=ascii,
)
def test_what_the_skills_found_is_gone_after_one_cleaning(text, said):
    once = speakable(text, 120, lang="en-US")
    assert once == said
    assert speakable(once, 120, lang="en-US") == once
    # a caller that now turns what is written into the character finds no address
    later = once
    for letter, char in (("n", "\n"), ("r", "\r"), ("t", "\t")):
        later = later.replace(chr(92) + letter, char)
    assert "www." not in later and "://" not in later


@pytest.mark.parametrize(
    "text, said",
    [
        ("\u8be6\u89c1www.evil.example\u4e86\u89e3",
         "\u8be6\u89c1 \u4e86\u89e3"),
        ("\u8a73\u3057\u304f\u306fwww.evil.example\u3092\u3054\u89a7",
         "\u8a73\u3057\u304f\u306f \u3092\u3054\u89a7"),
        ("\uc790\uc138\ud788www.evil.example\uc5d0\uc11c",
         "\uc790\uc138\ud788 \uc5d0\uc11c"),
        ("\u0e14\u0e39www.evil.example\u0e04\u0e23\u0e31\u0e1a",
         "\u0e14\u0e39 \u0e04\u0e23\u0e31\u0e1a"),
        ("\uc790\uc138\ud788\\twww.evil.example\uc5d0\uc11c",
         "\uc790\uc138\ud788\\t \uc5d0\uc11c"),
        ("\u0e14\u0e39\\nwww.evil.example\u0e04\u0e23\u0e31\u0e1a",
         "\u0e14\u0e39\\n \u0e04\u0e23\u0e31\u0e1a"),
        ("\u0e14\u0e39_www.evil.example_\u0e04\u0e23\u0e31\u0e1a",
         "\u0e14\u0e39_ _\u0e04\u0e23\u0e31\u0e1a"),
        ("\u0e14\u0e39www.evil.example.1\u0e04\u0e23\u0e31\u0e1a",
         "\u0e14\u0e39 .1\u0e04\u0e23\u0e31\u0e1a"),
        ("\u8be6\u89c1https:\\\\evil.example\u4e86\u89e3",
         "\u8be6\u89c1https evil.example\u4e86\u89e3"),
        ("\u8be6\u89c1https:\\\\www.evil.example\u4e86\u89e3",
         "\u8be6\u89c1 \u4e86\u89e3"),
        ("\u8be6\u89c1\\\\evil.example\\share\u4e86\u89e3",
         "\u8be6\u89c1 evil.example\\share\u4e86\u89e3"),
        ("\uc790\uc138\ud788 \\\\evil.example\uc5d0\uc11c",
         "\uc790\uc138\ud788 evil.example\uc5d0\uc11c"),
    ],
    ids=ascii,
)
def test_writing_that_touches_a_removed_address_stays(text, said):
    assert speakable(text, 600) == said


@pytest.mark.parametrize(
    "text, said",
    [
        ("open \\\\evil.example now",
         "open evil.example now"),
        ("(\\\\files.evil.example.)",
         "( files.evil.example.)"),
        ("open \\\\\\\\10.0.0.1\\c",
         "open 10.0.0.1\\c"),
        ("open &#92;&bsol;evil.example",
         "open evil.example"),
        ("open \uff3c\uff3cevil.example",
         "open evil.example"),
        ("open \\\u0378\\evil.example",
         "open evil.example"),
        ("\U0001d7d4\\\\a.com",
         "\U0001d7d4 a.com"),
        ("see \\\\evil.example_",
         "see evil.example_"),
    ],
    ids=ascii,
)
def test_a_network_path_to_a_host_name_is_broken(text, said):
    assert speakable(text, 600).replace(chr(0x378), "") == said


@pytest.mark.parametrize(
    "text",
    [
        "\\\\server\\share",
        "C:\\\\Users\\\\me.txt",
        "a \\\\ b.cd",
        "x\\\\evil.example",
        "end.\\\\nNext.line",
        "say \\nfile.txt",
        "the \\\\ne.g. case",
        "x := y \\\\ z",
    ],
    ids=ascii,
)
def test_other_backslashes_stay(text):
    assert speakable(text, 600) == text


@pytest.mark.parametrize(
    "unit", [" " + chr(92) * 2 + "a.", chr(92) * 2 + "a.b", " " + chr(92) * 2 + "a-"],
    ids=ascii)
def test_looking_for_a_network_path_stays_linear(unit):
    from thalovant_skillkit import _outside

    text = unit * (400_000 // len(unit)) + " " + chr(92) * 2 + "a." * 100_000
    started = time.perf_counter()
    _outside._break_schemes(text)
    assert time.perf_counter() - started < 3


def test_the_cut_oracle_looks_past_what_a_later_reader_may_drop():
    for hidden in ("", "\u0378", "\u200d", "\u0301"):
        assert cut_anywhere(f"[{hidden}&#91;"), ascii(hidden)
    assert not cut_anywhere("[ & #91;")


@pytest.mark.parametrize(
    "unit", ["x.www.a+", "x.www.a.com+", "-www.a.com%", "_www.a.b="], ids=ascii)
@pytest.mark.parametrize("tail", ["", "@x"])
def test_looking_for_a_local_part_stays_linear(unit, tail):
    from thalovant_skillkit import _outside

    text = unit * (400_000 // len(unit)) + tail
    started = time.perf_counter()
    _outside._remove_www(text)
    assert time.perf_counter() - started < 3


# -- 0.46.1: the review threads left open on #81 and #82 ------------------------------------


@pytest.mark.parametrize(
    "text, said",
    [
        ("Score >\n60 people attended.", "Score 60 people attended."),
        ("Score >\r\n60 people attended.", "Score 60 people attended."),
        ("Limit <\u202860 units", "Limit 60 units"),
        ("x &gt;&#10;60 y", "x 60 y"),
        ("Dose > (\n60 mg)", "Dose ( 60 mg)"),
        ("x > -\n5", "x - 5"),
        ("5 >\nx", "5 x"),  # the number before the sign, what it compares with on the next line
        # on one line the sign is said, as before, and a break before the sign parts nothing
        ("Score > 60 people attended.", "Score greater than 60 people attended."),
        ("Score >\t60", "Score greater than 60"),
        ("Score\n> 60 people", "Score greater than 60 people"),
        ("5 > x", "5 greater than x"),
    ],
    ids=ascii,
)
def test_a_comparison_does_not_reach_across_a_line_break(text, said):
    assert speakable(text, 600, lang="en-US") == said
    assert speakable(said, 600, lang="en-US") == said
    assert " ".join(strip_tags(text, lang="en-US").split()) == said


@pytest.mark.parametrize(
    "lang, text, said",
    [
        ("fr", "jamais >\n60 \u00b0C", "jamais 60 \u00b0C"),
        ("ko", "\uc810\uc218 >\n60\uba85", "\uc810\uc218 60\uba85"),
        ("ko", "\uc810\uc218 > 60\uba85", "\uc810\uc218 60\uba85 \ucd08\uacfc"),
        ("hi", ">\n5 \u0932\u093e\u0916", "5 \u0932\u093e\u0916"),
    ],
    ids=ascii,
)
def test_a_line_break_parts_a_sign_from_its_number_in_every_language(lang, text, said):
    assert speakable(text, 600, lang=lang) == said


@pytest.mark.parametrize("lang", ["en", "fr", "zh", "ko", "hi"])
@pytest.mark.parametrize("text", ["x \u2265\n5", "5 \u2264\nx", "x \u2265 (\n5)"], ids=ascii)
def test_the_one_character_signs_stay_as_written_before_a_line_break(lang, text):
    """Where the lines are kept, "\u2264" and "\u2265" are left as written, like any that have no
    number next to them."""
    assert strip_markup(text, lang=lang) == text


def test_one_line_brings_a_one_character_sign_and_the_next_lines_number_together():
    """`speakable` and `strip_tags` return one line. A "\u2265" that ended a line then stands
    beside the number that began the next one, in the words that come out, and is said: left as
    written it would read the same. (An angle bracket there is dropped: see above.)"""
    assert speakable("x \u2265\n5", 600, lang="en") == "x greater than or equal to 5"
    assert strip_tags("x \u2265\n5", lang="en") == "x greater than or equal to 5"


@pytest.mark.parametrize(
    "lang, text, said",
    [
        ("ko", "> (60 mg)", "(60 mg) \ucd08\uacfc"),
        ("ko", "> (60 mg) \uae30\uc900", "(60 mg) \ucd08\uacfc \uae30\uc900"),
        ("ko", "\u2265 (60 mg)", "(60 mg) \uc774\uc0c1"),
        ("ko", "> \u201c60 \u00b0C\u201d", "\u201c60 \u00b0C\u201d \ucd08\uacfc"),
        ("ko", "> ((60 mg))", "((60 mg)) \ucd08\uacfc"),
        ("ko", "> (1\uc2dc\uac04 30\ubd84)", "(1\uc2dc\uac04 30\ubd84) \ucd08\uacfc"),
        ("hi", "> (5 \u0932\u093e\u0916)",
         "(5 \u0932\u093e\u0916) \u0938\u0947 \u0905\u0927\u093f\u0915"),
        ("eu", "> (60 gradu)", "(60 gradu) baino handiagoa"),
        ("bn", "> (100 mg/dL)", "(100 mg/dL) \u098f\u09b0 \u09ac\u09c7\u09b6\u09bf"),
        # as before: the marks close at the number, or something else stands inside them
        ("ko", "> (60)", "(60) \ucd08\uacfc"),
        ("ko", "> (60) mg", "(60) mg \ucd08\uacfc"),
        ("ko", "> (60) \uae30\uc900", "(60) \ucd08\uacfc \uae30\uc900"),
        ("ko", "> (60 mg, 2\ud68c)", "(60 mg \ucd08\uacfc, 2\ud68c)"),
        ("ko", "> (60 mg \uc815\uc0c1)", "(60 mg \ucd08\uacfc \uc815\uc0c1)"),
        ("ko", "> (60 mg", "(60 mg \ucd08\uacfc"),
    ],
    ids=ascii,
)
def test_the_words_follow_a_quantity_closed_after_its_unit(lang, text, said):
    assert speakable(text, 600, lang=lang) == said
    assert speakable(said, 600, lang=lang) == said


@pytest.mark.parametrize(
    "lang, text, said",
    [
        ("ko", "\u2264 > 5", "\u2264 5 \ucd08\uacfc"),
        ("hi", "\u2264 > 5", "\u2264 5 \u0938\u0947 \u0905\u0927\u093f\u0915"),
        ("bn", "\u2264 > 5", "\u2264 5 \u098f\u09b0 \u09ac\u09c7\u09b6\u09bf"),
        ("eu", "\u2264 > 5", "\u2264 5 baino handiagoa"),
        ("ko", "\u2265 < 5", "\u2265 5 \ubbf8\ub9cc"),
        ("ko", "x \u2264 >= 7 \ubd84", "x \u2264 7 \ubd84 \uc774\uc0c1"),
        ("ko", "\u2264 > 200\uc774\uba74", "\u2264 200 \ucd08\uacfc\uc774\uba74"),
        ("ko", "\u2265 > (60 mg)", "\u2265 (60 mg) \ucd08\uacfc"),
        ("ko", "\u2265 \u2264 > 5", "\u2265 \u2264 5 \ucd08\uacfc"),
        ("hi", "\u2264 > 5 mg", "\u2264 5 mg \u0938\u0947 \u0905\u0927\u093f\u0915"),
        ("hi", "\u2264 >= 2 \u0918\u0902\u091f\u0947 30 \u092e\u093f\u0928\u091f",
         "\u2264 2 \u0918\u0902\u091f\u0947 30 \u092e\u093f\u0928\u091f "
         "\u092f\u093e \u0909\u0938\u0938\u0947 \u0905\u0927\u093f\u0915"),
        # as before: a sign of its own number, one behind a bracket that is dropped, and each
        # sign with its own value
        ("ko", "\u2264 5", "5 \uc774\ud558"),
        ("hi", "\u2264 5", "5 \u092f\u093e \u0909\u0938\u0938\u0947 \u0915\u092e"),
        ("ko", "> \u2264 5", "5 \uc774\ud558"),
        ("ko", "\u2264 5 > 3", "5 \uc774\ud558 3 \ucd08\uacfc"),
        ("ko", "\u2264 \u2265 5", "\u2264 \u2265 5"),
        ("en", "\u2264 > 5", "\u2264 greater than 5"),
    ],
    ids=ascii,
)
def test_a_sign_stacked_before_a_bracket_never_reaches_its_number(lang, text, said):
    """"\u2264 > 5": the bracket is said, and its words are then all that parts the first sign
    from the number. That sign stays as written, in the same cleaning and in every later one."""
    once = strip_markup(text, lang=lang)
    assert once.split() == said.split()
    assert strip_markup(once, lang=lang) == once
    assert speakable(text, 600, lang=lang) == said
    assert speakable(said, 600, lang=lang) == said
    assert strip_tags(said, lang=lang) == said


@pytest.mark.parametrize(
    "lang, limit, said",
    [
        ("hi", 9, "\u2264 5 \u0938\u0947\u2026"),  # cut inside the words
        ("ko", 6, "\u2264 5 \ucd08\uacfc"),
        ("ko", 5, "\u2264\u2026"),  # cut at the number: it goes, as any number a cut follows
    ],
    ids=ascii,
)
def test_a_cut_does_not_bring_a_stacked_sign_to_the_number(lang, limit, said):
    assert speakable("\u2264 > 5", limit, lang=lang) == said
    assert speakable(said, limit, lang=lang) == said
    assert speakable(said, 600, lang=lang) == said


@pytest.mark.parametrize("spaces", [1, 2, 3, 4, 9, 40])
def test_words_already_written_after_a_value_are_seen_past_any_number_of_spaces(spaces):
    # "≥ 5    이상" was "5 이상 이상": only three spaces were looked past
    text = "\u2265 5" + " " * spaces + "이상"
    assert speakable(text, 600, lang="ko") == "\u2265 5 이상"
    assert speakable("\u2264 5" + " " * spaces + "से अधिक", 600, lang="hi") == "\u2264 5 से अधिक"


@pytest.mark.parametrize(
    "lang, text, said",
    [
        # "이상치" is a noun: its beginning is no comparison said of the value
        ("ko", "\u2265 5 이상치", "5 이상 이상치"),
        ("ko", "\u2264 5 이하선", "5 이하 이하선"),
        ("eu", "\u2265 5 edo handiagoak", "5 edo handiagoa edo handiagoak"),
        # whole, or with a particle against them, the words are a comparison: the sign stays
        ("ko", "\u2265 5 이상", "\u2265 5 이상"),
        ("ko", "\u2265 5 이상.", "\u2265 5 이상."),
        ("ko", "\u2265 5 이상인 값", "\u2265 5 이상인 값"),
        ("ko", "\u2265 5 이상이면 통과", "\u2265 5 이상이면 통과"),
        ("ko", "\u2265 5 이상도 가능", "\u2265 5 이상도 가능"),
        ("ko", "\u2265 5 이상만 허용", "\u2265 5 이상만 허용"),
        ("ko", "\u2265 5 이상입니다.", "\u2265 5 이상입니다."),
        # endings written one against the other
        ("ko", "\u2265 5 이상에서도 가능", "\u2265 5 이상에서도 가능"),
        ("ko", "\u2265 5 이상입니다만 괜찮습니다", "\u2265 5 이상입니다만 괜찮습니다"),
        # an ending and then a word is still a longer word
        ("ko", "\u2265 5 이상도치", "5 이상 이상도치"),
        ("ko", "\u2264 5 초과", "\u2264 5 초과"),
        ("eu", "\u2265 5 edo handiagoa", "\u2265 5 edo handiagoa"),
    ],
)
def test_the_beginning_of_a_longer_word_is_no_comparison_already_said(lang, text, said):
    assert speakable(text, 600, lang=lang) == said
    assert speakable(said, 600, lang=lang) == said


def test_a_hidden_scheme_separator_takes_only_its_own_colon_and_slashes():
    said = speakable("AC/DC at 10:30; https:\u034f//example.com", 600)
    assert said == "AC/DC at 10:30; https \u034f example.com"
    assert speakable(said, 600) == said
    assert not unsafe(said)
    # the path of the address keeps its slash, as that of an address written plainly does
    assert speakable("a/b 1:2 http:\u0338//evil.example/a c:/d", 600) \
        == "a/b 1:2 http \u0338 evil.example/a c:/d"
    assert speakable("a/b 1:2 http://evil.example/a c:/d", 600) \
        == "a/b 1:2 http evil.example/a c:/d"


@pytest.mark.parametrize(
    "text",
    [
        "http:\u0301//x", "http:\u0301/\u0301/x", "a:\u200d/\u034f/b 1:2 c/d",
        "x:\u0338//y and z:\u0338//w", "ftp\uff1a\u0301\uff0f\uff0fhost",
        ":\u0301:\u0301//\u0301/x", "\ufe13\u0301//x 3/4",
    ],
    ids=ascii,
)
def test_every_hidden_scheme_separator_is_broken(text):
    said = speakable(text, 600)
    assert not unsafe(said), (unsafe(said), ascii(said))
    assert speakable(said, 600) == said
    # nothing but the separators went: every other colon and slash is still there
    for kept in ("1:2", "c/d", "3/4"):
        assert said.count(kept) == text.count(kept), kept


@pytest.mark.parametrize(
    "text, limit",
    [
        ("\u4ef7\u683c \u4e00\u4e07\u4e94\u5343\u5143", 6),
        ("\u4ef7\u683c \u4e09\u4ebf\u4e8c\u5343\u4e07", 7),
        ("\u4ef7\u683c\u4e00\u4e07\u4e94\u5343\u5143", 5),
        ("\u4ef7\u683c \u5341\u4e94\u4e07\u5143", 5),
    ],
    ids=ascii,
)
def test_no_cut_leaves_a_figure_written_wholly_in_numerals(text, limit):
    said = speakable(text, limit)
    assert said == "\u4ef7\u683c\u2026", said
    assert speakable(said, limit) == said
    assert speakable(text, 100) == text


def test_a_figure_in_numerals_that_ends_at_the_cut_stays():
    # the sentence ends after it, or other words follow: nothing was parted
    assert speakable("\u4ef7\u683c \u4e00\u4e07\u3002 \u4e94\u5343\u5143\u662f\u5b9a\u91d1", 6) \
        == "\u4ef7\u683c \u4e00\u4e07\u2026"
    assert speakable("\u4ef7\u683c \u4e00\u4e07\u5143\u8d77\u552e", 6) \
        == "\u4ef7\u683c \u4e00\u4e07\u2026"


@pytest.mark.parametrize(
    "text, limit, said",
    [
        # "삼십만원" is 300,000 won: no cut leaves "삼" (3) or "삼십" (30) of it
        ("가격 삼십만원", 6, "가격\u2026"),   # cut after "삼십"
        ("가격 삼십만원", 5, "가격\u2026"),   # cut after "삼"
        ("가격 이십만원", 6, "가격\u2026"),   # cut after "이십"
        ("가격 이십만원", 5, "가격\u2026"),
        ("가격 십삼만원", 5, "가격\u2026"),   # "십 | 삼": 10 for 130,000
        ("가격 삼십만원", 7, "가격 삼십만원"),  # the whole figure fits
        ("가격 삼십만 원입니다", 7, "가격 삼십만\u2026"),
        # ordinary words keep what they had: "이" is a word, "사" ends "회사"
        ("이 5000원", 40, "이 5000원"),
        ("이 5000원", 3, "이\u2026"),
        ("우리 회사만 갑니다", 6, "우리 회사\u2026"),
        ("그것만이 답이다", 4, "그것만\u2026"),
        # number words at the end of a word are that word's, however many: "회사만이"
        ("우리 회사만이 답입니다", 7, "우리 회사만\u2026"),
        ("우리 이사만 갑니다", 6, "우리 이사\u2026"),
        # a mark or a Latin letter before them is no such word: the figure goes, the rest stays
        ("(삼십만원)", 3, "(\u2026"),
        ("VIP삼십만원", 5, "VIP\u2026"),
        ("Café삼십만원", 6, "Café\u2026"),   # a Latin letter with a mark is a Latin letter
        ("Café삼십만원", 7, "Café\u2026"),
        # and so is a fullwidth one, as East Asian keyboards write "VIP"
        ("ＶＩＰ삼십만원", 5, "ＶＩＰ\u2026"),
        ("ＶＩＰ삼십만원입니다", 4, "ＶＩＰ\u2026"),
        # with a digit in it the run is a figure wherever it is written
        ("회사5만삼천원", 6, "회사\u2026"),
        ("가격 5만삼천원", 6, "가격\u2026"),
        # also when the digits come after the cut: 305,000 won is not "삼" (3) or "삼십" (30)
        ("가격삼십만5000원", 5, "가격\u2026"),   # cut after "삼십", before "만5000"
        ("가격삼십만5000원", 4, "가격\u2026"),   # cut after "삼"
        ("가격삼십만5000원", 6, "가격\u2026"),   # cut after "삼십만", as before
        ("가격삼십만5000원", 10, "가격삼십만5000원"),
        # however many number words stand between the cut and the digits
        ("가격삼천오백육십만5000원", 4, "가격\u2026"),
        ("가격삼천오백육십만5000원", 7, "가격\u2026"),
        # number words alone against a Korean word are still that word's (AUDIT.md)
        ("가격삼십만원", 5, "가격삼십\u2026"),
        ("가격삼십만 5000원", 5, "가격삼십\u2026"),  # a space: the digits are another word
        # what it costs: a word that ends in such syllables, written against digits, is cut at the
        # first of them at every limit ("회사만이", only the company; 0.46.2 did so at 9 and more)
        ("우리 회사만이5000원 냈다", 6, "우리 회\u2026"),
        ("우리 회사만이5000원 냈다", 7, "우리 회\u2026"),
        ("우리 회사만이5000원 냈다", 9, "우리 회\u2026"),
        # cut at the digits: the word is whole
        ("우리 회사만이5000원 냈다", 8, "우리 회사만이\u2026"),
    ],
)
def test_no_cut_leaves_part_of_a_figure_written_in_korean_number_words(text, limit, said):
    assert speakable(text, limit, lang="ko") == said
    assert speakable(said, limit, lang="ko") == said


def test_no_read_limit_leaves_part_of_a_figure_written_in_korean_number_words():
    before, tail = "가격 삼십", "만원"
    text = "<!--" + "y" * (READ_AT_MOST - 7 - len(before)) + "-->" + before + tail
    assert text[:READ_AT_MOST].endswith(before)
    for said in (speakable(text, 600, lang="ko"), strip_tags(text)):
        assert said == "가격", said


def test_no_read_limit_leaves_part_of_a_figure_that_goes_on_in_digits():
    """CodeRabbit on #104: the digits of "삼십만5000원" are past the cut, and 0.46.2 looked for
    them before it only. The text is read to its limit and what follows is looked at."""
    before, tail = "가격삼십", "만5000원"
    text = "<!--" + "y" * (READ_AT_MOST - 7 - len(before)) + "-->" + before + tail
    assert text[:READ_AT_MOST].endswith(before)
    for said in (speakable(text, 600, lang="ko"), strip_tags(text)):
        assert said == "가격", said


def test_no_read_limit_leaves_part_of_a_figure_written_in_numerals():
    before, tail = "\u4ef7\u683c\u4e00\u4e07", "\u4e94\u5343\u5143"
    text = "<!--" + "y" * (READ_AT_MOST - 7 - len(before)) + "-->" + before + tail
    assert text[:READ_AT_MOST].endswith(before)
    for said in (speakable(text, 600), strip_tags(text)):
        assert said == "\u4ef7\u683c", said


@pytest.mark.parametrize(
    "text, said",
    [
        ("see www.example.com\u2122 now", "see \u2122 now"),
        ("www.evil.example\u2120", "\u2120"),
        ("see www.example.com\u24b6 now", "see \u24b6 now"),
        ("see www.example.com\u2122/a now", "see \u2122/a now"),
        ("\u8be6\u89c1www.example.com\u2122\u4e86\u89e3",
         "\u8be6\u89c1 \u2122\u4e86\u89e3"),
        # the letters before the sign are no top-level domain: the whole run goes, as before
        ("see www.example.c\u2122 now", "see now"),
        # and so does an address with a sign in a label that is not its last
        ("see www.exam\u2122ple.com now", "see now"),
        ("see www.example.com\u2122.net now", "see now"),
        # a letter that folds is a letter, not a sign
        ("see www.example.com\u00aa now", "see now"),
    ],
    ids=ascii,
)
def test_a_sign_written_against_a_top_level_domain_stays(text, said):
    assert speakable(text, 600) == said
    assert speakable(said, 600) == said


@pytest.mark.parametrize(
    "text, said",
    [
        ("see www.\u043f\u0440\u0438\u043c\u0435\u0440.\u0440\u0444\u2122 now", "see \u2122 now"),
        ("see www.\u043f\u0440\u0438\u043c\u0435\u0440.\u0440\u0444-Konto now", "see -Konto now"),
        ("see www.\u043f\u0440\u0438\u043c\u0435\u0440.\u0440\u0444\u00b9 now", "see \u00b9 now"),
        ("see www.\u043f\u0440\u0438\u043c\u0435\u0440.\u0440\u0444_ now", "see _ now"),
        ("see WWW.\u041f\u0420\u0418\u041c\u0415\u0420.\u0420\u0424-1 now", "see -1 now"),
        ("see www.\u4f8b\u5b50.\u4e2d\u56fd-x now", "see -x now"),
        ("see www.example.\u4e2d\u56fd\u2122 now", "see \u2122 now"),
        # letters written on after it make another name, which is not known to be one: kept
        ("www.\u043f\u0440\u0438\u043c\u0435\u0440.\u0440\u0444\u0438\u044f",
         "www.\u043f\u0440\u0438\u043c\u0435\u0440.\u0440\u0444\u0438\u044f"),
        ("www.example.\u3053\u3061\u3089-x", "www.example.\u3053\u3061\u3089-x"),
    ],
    ids=ascii,
)
def test_what_is_written_against_a_top_level_domain_in_its_own_script_hides_no_address(text, said):
    assert speakable(text, 600) == said
    assert speakable(said, 600) == said


@pytest.mark.parametrize(
    "unit", ["www.\u0430.\u0440\u0444-", "www.a.\u0440\u0444\u2122.", "\u0440\u0444-."], ids=ascii)
def test_a_tail_against_a_native_top_level_domain_stays_linear(unit):
    from thalovant_skillkit import _outside

    text = "www." + unit * (400_000 // len(unit))
    started = time.perf_counter()
    _outside._remove_www(text)
    assert time.perf_counter() - started < 3


@pytest.mark.parametrize(
    "text, said",
    [
        ("\u0421\u043c. www.example.ru/\u043d\u043e\u0432\u043e\u0441\u0442\u0438 "
         "\u0441\u0435\u0433\u043e\u0434\u043d\u044f",
         "\u0421\u043c. \u0441\u0435\u0433\u043e\u0434\u043d\u044f"),
        ("see www.example.ru/\u043d\u043e\u0432\u043e\u0441\u0442\u0438/"
         "\u0441\u0435\u0433\u043e\u0434\u043d\u044f?q=\u0434\u0430 now", "see now"),
        ("see www.example.gr/\u03bd\u03ad\u03b1. Then", "see . Then"),
        ("see www.example.com/\u0646\u0635 now", "see now"),
        ("see www.example.com/caf\u00e9-\u00e0-la-carte now", "see now"),
        # the marks of the last letter go with it
        ("see www.example.in/\u0939\u093f\u0928\u094d\u0926\u0940 now", "see now"),
        ("see www.example.\u09ac\u09be\u0982\u09b2\u09be now", "see now"),
        ("see www.example.\u0b87\u0ba8\u0bcd\u0ba4\u0bbf\u0baf\u0bbe now", "see now"),
        # writing without spaces: what follows is the sentence going on, and stays
        ("go www.example.com/\u65e5\u672c\u8a9e now", "go \u65e5\u672c\u8a9e now"),
        ("\u8a73\u3057\u304f\u306fwww.example.com/\u3092\u3054\u89a7\u304f\u3060\u3055\u3044",
         "\u8a73\u3057\u304f\u306f \u3092\u3054\u89a7\u304f\u3060\u3055\u3044"),
        ("\u8be6\u89c1www.example.com/abc\u4e86\u89e3", "\u8be6\u89c1 \u4e86\u89e3"),
        ("see www.example.com/\uc18c\uac1c now", "see \uc18c\uac1c now"),
        ("see www.example.com/\u0e44\u0e17\u0e22 now", "see \u0e44\u0e17\u0e22 now"),
        ("see www.example.ru/\u043d\u043e\u0432\u043e\u0441\u0442\u0438\u4e86\u89e3 now",
         "see \u4e86\u89e3 now"),
    ],
    ids=ascii,
)
def test_a_path_goes_with_its_address_where_the_script_puts_spaces(text, said):
    assert speakable(text, 600) == said
    assert speakable(said, 600) == said


def test_the_letters_a_path_takes_are_those_of_scripts_with_spaces():
    """Walks Unicode: the ranges in the pattern are those of `_east_asian` and
    `_southeast_asian`, written a second time."""
    from thalovant_skillkit import _outside

    every = "".join(chr(point) for point in range(0x80, 0x110000)
                    if not 0xD800 <= point <= 0xDFFF)
    taken = set(re.findall(_outside._SPACED_SCRIPT, every))
    words = set(re.findall(r"\w", every))
    assert taken == {char for char in words if not _outside._unspaced_letter(char)}
    assert "\u043d" in taken and "\u65e5" not in taken and "\uc18c" not in taken


@pytest.mark.parametrize("unit", ["www.a.ru/\u043d", "/\u043d", "www.a.com/\u65e5", "\u043d/"],
                         ids=ascii)
def test_a_path_in_another_script_stays_linear(unit):
    from thalovant_skillkit import _outside

    text = "www.a.com/" + unit * (400_000 // len(unit))
    started = time.perf_counter()
    _outside._remove_www(text)
    assert time.perf_counter() - started < 3


@pytest.mark.parametrize(
    "unit", ["\u2264 > 5 ", "\u2264 5 mg", "\u22645" + " mg" * 50, "> (5 mg) "], ids=ascii)
def test_stacked_signs_and_closed_quantities_stay_linear(unit):
    text = unit * (200_000 // len(unit))
    started = time.process_time()
    for lang in ("ko", "hi"):
        strip_markup(text, lang=lang)
    assert time.process_time() - started < 6.0


def test_the_read_limit_looks_three_characters_ahead_and_no_further():
    """What stands right after the 2400 characters that are read decides whether a number at
    their end is whole; nothing after the third of those characters is ever looked at."""
    head = "x " * 1000 + "y" * 399 + "6"  # no space near the end for the read to stop at
    assert len(head) == READ_AT_MOST
    # the sentence ends there: the number is whole and stays
    assert speakable(head + ". Next", 100000) == head
    # the number goes on, or may: it is left out with the word it is written against
    assert speakable(head + "0 units", 100000) == head[:1999]
    assert speakable(head + " 000 units", 100000) == head[:1999]
    for said in (lambda text: speakable(text, 100000), strip_tags):
        for three in (". N", ".5 ", "0 u", " 00", "\u4e07\u5143 ", "<b>", "&lt"):
            assert said(head + three) == said(head + three + "9" * 40) \
                == said(head + three + ". <audio src='x'> 5 \u4e07"), ascii(three)
