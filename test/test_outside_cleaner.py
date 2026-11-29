"""The one cleaner for outside text (0.41.0): what it must say, keep, and never return."""

from __future__ import annotations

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


def unsafe(said: str, *, addresses: bool = True) -> str:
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
            if unicodedata.category(c)[0] != "M" and unicodedata.category(c) != "Cf"
        )
        for text in (folded, bare):
            for needle in ("<", ">", "[[", "]]", "://")[: 5 if addresses else 4]:
                if needle in text:
                    return f"{form}: {needle!r}"
    if any(unicodedata.category(c) in ("Cs", "Co") for c in said):
        return "a surrogate or private-use character"
    if any(unicodedata.category(c) == "Cc" for c in said):
        return "a control character"
    return ""


# -- 1. comparisons are words ----------------------------------------------------------------


@pytest.mark.parametrize(
    "text, said",
    [
        ("never > 60 °C", "never greater than 60 °C"),
        ("never >60°C", "never greater than 60°C"),
        ("< 5 minutes", "less than 5 minutes"),
        ("keep it <= 4 and >= 2", "keep it less than or equal to 4 and greater than or equal to 2"),
        ("5 < 6 and 7 > 3", "5 less than 6 and 7 greater than 3"),
        ("a<b with c>d", "a less than b with c greater than d"),
        ("if a<b and c>d", "if a less than b and c greater than d"),
        ("x < y > z", "x less than y greater than z"),
        ("1<2>3", "1 less than 2 greater than 3"),
        ("x < -5", "x less than -5"),
        ("x<-5", "x less than -5"),
        ("a=b < c=d", "a=b less than c=d"),
        ("(<5%)", "(less than 5%)"),
        ("~<5 ms", "~ less than 5 ms"),
        ("Temp: >60", "Temp: greater than 60"),
        ("&gt;= 3 days", "greater than or equal to 3 days"),
        ("costs < $5", "costs less than $5"),
        (
            "p < alpha level = 0.05 means the result is significant",
            "p less than alpha level = 0.05 means the result is significant",
        ),
        (
            "p<alpha level = 0.05 and p>0.1",
            "p less than alpha level = 0.05 and p greater than 0.1",
        ),
        ("x < s squared = 4 here", "x less than s squared = 4 here"),
        ("x < a = 3", "x less than a = 3"),
        ("x<y and y>z", "x less than y and y greater than z"),
        ("a <3 b", "a less than 3 b"),
        ("taxi  <3", "taxi less than 3"),
        ("Tumor stage I <3 cm", "Tumor stage I less than 3 cm"),
        ("keep the dose <3.", "keep the dose less than 3."),
        ("LDL > HDL", "LDL greater than HDL"),
        ("Treatment > Placebo", "Treatment greater than Placebo"),
        ("revenue > target\nprofit > goal",
         "revenue greater than target profit greater than goal"),
        ("smokers > former smokers > never smokers",
         "smokers greater than former smokers greater than never smokers"),
        ("ALT > normal AST > normal", "ALT greater than normal AST greater than normal"),
        ("Home > Settings", "Home greater than Settings"),
        ("temperature < \u201320 °C", "temperature less than \u201320 °C"),
        ("temperature < \u201120 °C", "temperature less than \u201120 °C"),
        ("keep it < **60** °C", "keep it less than **60** °C"),
        ("**LDL** < **HDL**", "**LDL** less than **HDL**"),
        ("p << 0.05", "p less than 0.05"),
        ("risk >> 10%", "risk greater than 10%"),
        ("dose >/= 5 mg", "dose greater than or equal to 5 mg"),
        ("age </= 65", "age less than or equal to 65"),
        ("value =< 65", "value less than or equal to 65"),
        ("value !> 65", "value less than or equal to 65"),
        ("score \u226f 5", "score less than or equal to 5"),
        ("score \u226e 5", "score greater than or equal to 5"),
        ("x <\u0338 5", "x greater than or equal to 5"),
        ("|>60|", "| greater than 60|"),
        ("Result (< detection limit)", "Result (less than detection limit)"),
        ("Lead level: < detection limit", "Lead level: less than detection limit"),
        ("Wait: < one hour", "Wait: less than one hour"),
        ("> double the dose is toxic", "greater than double the dose is toxic"),
        ("ALT >ULN", "ALT greater than ULN"),
        ("Temp. > max", "Temp. greater than max"),
        ("Na+ < normal", "Na+ less than normal"),
        ("x > \u221a2", "x greater than \u221a2"),
        ("[K+] > [Na+]", "[K+] greater than [Na+]"),
        ("value > \u00d7 3 ULN", "value greater than \u00d7 3 ULN"),
        ("keep x < b limit=\"10\" always", "keep x less than b limit=\"10\" always"),
        ("x<a id=1 and y>2 is required",
         "x less than a id=1 and y greater than 2 is required"),
        ("if n<q p=0.05 holds", "if n less than q p=0.05 holds"),
        ("when t<s s=2 and more words follow", "when t less than s s=2 and more words follow"),
        ("keep x<a and y >ULN", "keep x less than a and y greater than ULN"),
        ("ALT <LLN", "ALT less than LLN"),
        ("x<“y” and z>w", "x less than “y” and z greater than w"),
    ],
)
def test_a_comparison_is_said_in_words(text, said):
    assert speakable(text, 600, lang="en-US") == said
    assert strip_tags(text, lang="en-US") == said
    assert " ".join(strip_markup(text.replace("&gt;", ">"), lang="en-US").split()) == said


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

    said = speakable("x 1 < 2 > 3 <= 4 >= 5", 600, lang=lang)
    assert not unsafe(said)
    for digit in "12345":
        assert digit in said
    row = _comparisons.language(lang)
    assert row != "en" or lang.startswith("en"), "no words of its own"
    for words in _comparisons.WORDS[row]:
        assert words in said, (words, said)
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
    assert speakable("温度<60度", 600, lang="zh-CN") == "温度小于60度"
    assert speakable("温度 < 60", 600, lang="ja-JP") == "温度 小なり 60"


@pytest.mark.parametrize("lang", [None, "", "kab-DZ", "tlh", "x", 7, "../..", "\udcff"])
def test_an_unknown_or_missing_language_gets_english_words(lang):
    assert speakable("never > 60", 600, lang=lang) == "never greater than 60"


@pytest.mark.parametrize(
    "text",
    [
        "湿度<阈值而温度>60度",
        "血糖<目标值时无需用药，血糖>上限时就医",
        "温度<上限且>下限",
        "血圧<基準値かつ脈拍>100の場合",
        "혈압<기준치 이상이면 맥박>100",
        "当体温>正常值且心率>上限时请就医",
        "血压＜目标值且心率＞上限",
        "ความดัน<ค่าปกติและชีพจร>ค่าสูงสุด",
        "الحرارة <الحد والضغط> الحد",
        "（<检出限）",
    ],
)
def test_no_comparison_is_lost_in_a_script_without_capitals_or_spaces(text):
    said = speakable(text, 600, lang="en")
    assert said.count(" than") == sum(text.count(sign) for sign in "<>＜＞"), said


@pytest.mark.parametrize(
    "lang, text, said",
    [
        # whole words and quantities stay whole; the words follow them
        ("ko", ">=6개월", "6개월 이상"),
        ("ko", "<12개월 아기", "12개월 미만 아기"),
        ("ko", "> 10만 원", "10만 원 초과"),
        ("ko", "> 60도를 넘지", "60도 초과를 넘지"),
        ("ko", "> 100 mg/dL", "100 mg/dL 초과"),
        ("ko", "> 120/80", "120/80 초과"),
        ("ko", "> 1e5", "1e5 초과"),
        ("hi", "> 5 सिलेंडर", "5 से अधिक सिलेंडर"),
        ("hi", "> 5 लाख", "5 लाख से अधिक"),
        ("hi", "> 5 साल।", "5 साल से अधिक।"),
        ("hi", "> 100 mg/dL", "100 mg/dL से अधिक"),
        ("bn", "> 100 mg/dL", "100 mg/dL এর বেশি"),
        ("eu", "> 60 graduko beroa", "60 baino handiagoa graduko beroa"),
        ("eu", "> 60 gradu.", "60 gradu baino handiagoa."),
    ],
)
def test_words_that_follow_never_split_what_they_follow(lang, text, said):
    assert speakable(text, 600, lang=lang) == said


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
        problem = unsafe(strip_tags(text))  # strip_tags takes markup, not addresses
        assert not problem or "://" in problem, ascii(strip_tags(text))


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
        ("risk >> baseline", "risk greater than baseline"),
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
        ("BP <Target and HR> 60", "BP less than Target and HR greater than 60"),
        ("Score\n<3: low risk", "Score less than 3: low risk"),
        ("Apgar score\n<3.", "Apgar score less than 3."),
        ("<3, refer urgently", "less than 3, refer urgently"),
        ("(I <3 lesions)", "(I less than 3 lesions)"),
        ("I <3 months old babies", "I less than 3 months old babies"),
        ("Risk is low for you <3.", "Risk is low for you less than 3."),
        ("<3%", "less than 3%"),
        ("x < -y", "x less than -y"),
        ("score < -threshold", "score less than -threshold"),
        ("x > +y", "x greater than +y"),
        ("levels > |baseline|", "levels greater than |baseline|"),
        ("version < .NET 6", "version less than .NET 6"),
        ("|x|>threshold", "|x| greater than threshold"),
        ("> ULN is abnormal", "greater than ULN is abnormal"),
        ("> USD 100 is expensive", "greater than USD 100 is expensive"),
        ("x<y z=1>0", "x less than y z=1 greater than 0"),
    ],
)
def test_more_shapes_a_comparison_takes_in_provider_text(text, said):
    assert speakable(text, 600, lang="en") == said


@pytest.mark.parametrize(
    "text, said",
    [
        ("\uc601\ud654 <\uae30\uc0dd\ucda9>\uc744 \ubd24\ub2e4",
         "\uc601\ud654 \uae30\uc0dd\ucda9 \uc744 \ubd24\ub2e4"),
        ("<\uc624\uc9d5\uc5b4 \uac8c\uc784>\uc740 \uc88b\ub2e4",
         "\uc624\uc9d5\uc5b4 \uac8c\uc784 \uc740 \uc88b\ub2e4"),
        ("\u770b<\u7ea2\u697c\u68a6>\u7684\u4eba",
         "\u770b \u7ea2\u697c\u68a6 \u7684\u4eba"),
        ("\u4eca\u65e5\u306e\uff1c\u7279\u96c6\uff1e\u3067\u3059",
         "\u4eca\u65e5\u306e \u7279\u96c6 \u3067\u3059"),
        ("\u63a8\u8350\uff1c\u7ea2\u697c\u68a6\uff1e",
         "\u63a8\u8350 \u7ea2\u697c\u68a6"),
    ],
)
def test_an_east_asian_title_in_brackets_is_a_title(text, said):
    assert speakable(text, 600, lang="en") == said


@pytest.mark.parametrize(
    "text",
    [
        "\uff1c\u57fa\u6e96\u5024\u306a\u3089\u6b63\u5e38\u3001\u8840\u5727"
        "\uff1e\u4e0a\u9650\u306a\u3089\u53d7\u8a3a",
        "\u6761\u4ef6\uff1a\uff1c\u57fa\u6e96\u5024\u304b\u3064\u8108\u62cd"
        "\uff1e\u4e0a\u9650",
        "\uff1c\u76ee\u6807\u503c\u4e14\u8840\u538b\uff1e\u4e0a\u9650",
    ],
)
def test_a_pair_of_signs_that_reads_as_two_comparisons_keeps_both(text):
    assert speakable(text, 600, lang="en").count(" than") == 2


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
        ("hi", "> 1 000 000", "1 000 000 \u0938\u0947 \u0905\u0927\u093f\u0915"),
        ("hi", "> $5 million", "$5 million \u0938\u0947 \u0905\u0927\u093f\u0915"),
        ("ko", "> 5 - 10", "5 - 10 \ucd08\uacfc"),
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
        ("Ready in <a minute", "Ready in less than a minute"),
        ("takes <a week", "takes less than a week"),
        ("dose <body weight", "dose less than body weight"),
        ("Value <p", "Value p"),  # nothing follows the name: a tag cut off
        ("Use <token limit", "Use less than token limit"),
        ("Output <input power", "Output less than input power"),
    ],
)
def test_a_word_that_is_also_a_tag_name_is_still_compared(text, said):
    assert speakable(text, 600, lang="en") == said


@pytest.mark.parametrize(
    "text",
    [
        "湿度<阈值而温度>上限",
        "血压<标准和心率>上限",
        "体温<下限或心率>上限时就医",
        "可<目标值时停药>上限时就医",
        "血圧<下限で脈拍>上限",
        "혈압<기준치이고 맥박>상한",
        "혈압<하한거나 맥박>상한",
    ],
)
def test_two_comparisons_in_east_asian_text_are_not_a_title(text):
    assert speakable(text, 600, lang="en").count(" than") == 2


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
        ("(<LLN or ALT>)ULN", "(less than LLN or ALT )ULN"),
        ("<Min and Max> apply", "less than Min and Max greater than apply"),
    ],
)
def test_a_pair_joined_by_and_or_or_is_two_comparisons(text, said):
    assert speakable(text, 600, lang="en") == said


@pytest.mark.parametrize(
    "text",
    [
        "\u6536\u7f29\u538b<\u4e0b\u9650\u65f6\u5fc3\u7387>\u4e2d\u4f4d\u6570",
        "\u6e29\u5ea6<\u4e0b\u9650\u65f6\u6e7f\u5ea6>\u4e0e\u4e0a\u9650",
    ],
)
def test_a_word_for_when_between_two_signs_makes_them_comparisons(text):
    assert speakable(text, 600, lang="en").count(" than") == 2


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
             "<audio src='http://e/x'> [[a]]", "[" * 200, "\uff3b\uff3bx", "&#91;&#91;x")
    for cleaner in (lambda value, limit=120: value[:limit], None):
        names["speakable"] = cleaner
        for text in texts:
            for limit in (0, 7, 600):
                said = names["words"](text, limit, "en")
                assert len(said) <= limit, ascii(said)
                if cleaner is None:  # nothing else cleans: nothing that could matter is left
                    assert not set(said) & set("<>[]&/\\"), ascii(said)
                said = said.replace("\uffff", "").replace("\ufffe", "")
                assert "[[" not in said and "]]" not in said, ascii(said)
        assert names["words"](None, 600, "en") == ""


# -- the review of 712590fb ------------------------------------------------------------------


@pytest.mark.parametrize(
    "lang, text, said",
    [
        ("zh", "按<确定>键继续", "按 确定 键继续"),
        ("ja", "<設定>画面で変更します", "設定 画面で変更します"),
        ("ko", "<저장>버튼과 <취소>버튼", "저장 버튼과 취소 버튼"),
        ("th", "กดปุ่ม<ตกลง>เพื่อ", "กดปุ่ม ตกลง เพื่อ"),
        ("ja", "<お知らせ>本日休業", "お知らせ 本日休業"),
        ("ja", "＜お知らせ＞本日休業", "お知らせ 本日休業"),
        ("zh", "按<确定>3次", "按 确定 3次"),
        ("ja", "<後で>を押す", "後で を押す"),  # a joining word at an end joins nothing
        ("zh", "玩<和平精英>吗", "玩 和平精英 吗"),
        ("ja", "血圧<下限の脈拍>もう一方", "血圧 下限の脈拍 もう一方"),  # the price of the rule
        ("en", "Press <any key> to continue", "Press any key to continue"),
        ("en", "Type <your password here> and wait", "Type your password here and wait"),
        ("ru", "Нажмите <любую клавишу> для продолжения",
         "Нажмите любую клавишу для продолжения"),
    ],
)
def test_a_bracketed_label_is_not_two_comparisons(lang, text, said):
    assert speakable(text, 600, lang=lang) == said


@pytest.mark.parametrize(
    "text",
    [
        "ความดัน<ค่าปกติและชีพจร>ค่าสูงสุด",
        "Si <seuil et valeur> limite",
        "Wenn <Minimum oder Wert> Maximum",
        "load <max but rate> min",
        "خط <الحد والضغط> الحد",
    ],
)
def test_two_comparisons_joined_by_a_word_stay_comparisons(text):
    assert speakable(text, 600, lang="en").count(" than") == 2


@pytest.mark.parametrize(
    "lang, text, said",
    [
        ("ko", "온도 > 영하 5도", "온도 영하 5도 초과"),
        ("ko", "혈압 > 평균 120", "혈압 평균 120 초과"),
        ("ko", "혈당 > 180 mg/dL 일 때", "혈당 180 mg/dL 초과 일 때"),
        ("ko", "> 3 일 경우", "3 초과 일 경우"),
        ("ko", "> 3 일", "3 일 초과"),
        ("ko", "5분 < 대기", "5분 초과 대기"),  # five is less than the wait: said of the five
        ("ko", "5분 >= 대기", "5분 이하 대기"),
        ("hi", "तापमान > लगभग 5 डिग्री", "तापमान लगभग 5 डिग्री से अधिक"),
        ("hi", "> दो सौ रुपये", "दो सौ रुपये से अधिक"),
        ("hi", "तापमान < शून्य से 5 डिग्री नीचे", "तापमान शून्य से 5 डिग्री नीचे से कम"),
        ("hi", "5 मिनट < इंतज़ार", "5 मिनट से अधिक इंतज़ार"),
        ("bn", "তাপমাত্রা > প্রায় 5 ডিগ্রি", "তাপমাত্রা প্রায় 5 ডিগ্রি এর বেশি"),
        ("eu", "tenperatura > gutxi gorabehera 5 gradu",
         "tenperatura gutxi gorabehera 5 gradu baino handiagoa"),
        ("ko", "부하 > 한계 초과 시", "부하 한계 초과 초과 시"),  # no number: past one word only
        ("hi", "भार > सीमा होने पर", "भार सीमा से अधिक होने पर"),
    ],
)
def test_a_value_after_leading_words_is_carried_to_its_number(lang, text, said):
    assert speakable(text, 600, lang=lang) == said


@pytest.mark.parametrize(
    "lang, text, said",
    [
        ("bn", "> প্রায় দুই হাজার টাকা",
         "প্রায় দুই হাজার টাকা এর বেশি"),
        ("hi", "> करीब पाँच लाख",
         "करीब पाँच लाख से अधिक"),
    ],
)
def test_a_value_counted_in_words_is_carried_to_its_number_word(lang, text, said):
    assert speakable(text, 600, lang=lang) == said


@pytest.mark.parametrize(
    "text, said",
    [
        ("Go to Settings\n > display now", "Go to Settings greater than display now"),
        ("Menu\n>x", "Menu greater than x"),
        ("a Settings\n\n> Wi-Fi > b", "a Settings Wi-Fi greater than b"),
        ("\"Settings\"\n> A", "\"Settings\" A"),
        ("Settings >\nDisplay", "Settings, Display"),
        ("Settings\t> Display", "Settings, Display"),
    ],
)
def test_a_menu_path_never_reaches_across_a_line_to_its_first_step(text, said):
    assert speakable(text, 600) == said
    assert " ".join(strip_markup(text).split()) == said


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
        ("see www.example.com.1 now", "see www.example.com.1 now"),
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


def test_a_menu_step_may_end_in_an_ellipsis():
    assert speakable("Menu > Save As... > PDF", 600) == "Menu, Save As..., PDF"
    assert speakable("Menu > Display. Load > limit", 600) == (
        "Menu, Display. Load greater than limit")


@pytest.mark.parametrize(
    "text, said",
    [
        ("The HTML \u2039a> element", "The HTML \u2039a element"),
        ("List\u2039String>", "List\u2039String"),
        ("\u2039br>", "\u2039br"),
        ("use \u2039b>bold\u2039/b> now", "use \u2039b bold\u2039/b now"),
        ('\u2039a href="x"> link', '\u2039a href="x" link'),
        ("\u2039 quoted \u203a > 5", "\u2039 quoted \u203a greater than 5"),
    ],
)
def test_a_sign_that_closes_a_neutralised_tag_is_dropped(text, said):
    assert speakable(text, 600, lang="en") == said


@pytest.mark.parametrize(
    "text, said",
    [("Version 2.0 => 3.0", "Version 2.0 = 3.0"), ("value =>5", "value = 5"),
     ("x => y", "x = y")],
)
def test_an_equals_arrow_is_an_arrow(text, said):
    assert speakable(text, 600, lang="en") == said


@pytest.mark.parametrize(
    "text, said",
    [
        ("x < = 5", "x less than or equal to 5"),
        ("x > = y", "x greater than or equal to y"),
        ("before < \u223c60", "before less than \u223c60"),
        ("< \u301c60", "less than \u301c60"),
        ("> \u201e60\u201c", "greater than \u201e60\u201c"),
        ("> \u301060\u3011", "greater than \u301060\u3011"),
        ("x \u226e y", "x greater than or equal to y"),
        ("x \u226f y", "x less than or equal to y"),
    ],
)
def test_signs_that_were_still_lost(text, said):
    assert speakable(text, 600, lang="en") == said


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
        ("fr", "x > le maximum", "x sup\u00e9rieur au maximum"),
        ("fr", "x < les valeurs", "x inf\u00e9rieur aux valeurs"),
        ("fr", "x <= le seuil", "x inf\u00e9rieur ou \u00e9gal au seuil"),
        ("fr", "x >= les 10", "x sup\u00e9rieur ou \u00e9gal aux 10"),
        ("fr", "x > la limite", "x sup\u00e9rieur \u00e0 la limite"),
        ("fr", "x > l'objectif", "x sup\u00e9rieur \u00e0 l'objectif"),
        ("it", "x > il limite", "x maggiore del limite"),
        ("it", "x > i limiti", "x maggiore dei limiti"),
        ("it", "x < la soglia", "x minore della soglia"),
        ("it", "x > l'obiettivo", "x maggiore dell'obiettivo"),
        ("it", "x >= il limite", "x maggiore o uguale al limite"),
        ("it", "x <= gli altri", "x minore o uguale agli altri"),
        ("pt", "x <= o limite", "x menor ou igual ao limite"),
        ("pt", "x >= a m\u00e9dia", "x maior ou igual \u00e0 m\u00e9dia"),
        ("pt", "x >= a", "x maior ou igual a a"),  # a letter, not an article
        ("pt", "x > o limite", "x maior que o limite"),
        ("es", "x > el l\u00edmite", "x mayor que el l\u00edmite"),
    ],
)
def test_a_preposition_and_the_article_after_it_are_one_word(lang, text, said):
    assert speakable(text, 600, lang=lang) == said
    assert speakable(said, 600, lang=lang) == said


@pytest.mark.parametrize(
    "lang, text, said",
    [
        ("en", "Settings > Display", "Settings, Display"),
        ("en", "Go to Settings > Wi-Fi.", "Go to Settings, Wi-Fi."),
        ("en", "Settings > Display > Night mode", "Settings, Display, Night mode"),
        ("en", "Open Settings>Network & internet>Wi-Fi",
         "Open Settings, Network & internet, Wi-Fi"),
        ("en", "File > Save", "File, Save"),
        ("fr", "R\u00e9glages > Affichage", "R\u00e9glages, Affichage"),
        ("de", "Einstellungen > Anzeige", "Einstellungen, Anzeige"),
        ("ko", "\uc124\uc815 > \ud654\uba74", "\uc124\uc815, \ud654\uba74"),
        ("zh", "\u8bbe\u7f6e > \u663e\u793a", "\u8bbe\u7f6e\uff0c\u663e\u793a"),
        ("ja", "\u8a2d\u5b9a > \u753b\u9762", "\u8a2d\u5b9a\u3001\u753b\u9762"),
    ],
)
def test_a_menu_path_is_said_with_a_pause(lang, text, said):
    assert speakable(text, 600, lang=lang) == said


@pytest.mark.parametrize(
    "text",
    ["LDL > HDL", "Treatment > Placebo", "Gold > Silver > Bronze", "File size > limit",
     "Settings > 5", "Wert > Maximum", "smokers > former smokers > never smokers",
     "the settings > defaults"],
)
def test_what_is_no_menu_path_is_still_compared(text):
    assert " greater than " in speakable(text, 600, lang="en")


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
        "« guillemets » ‹ single › 〈CJK〉 《書》 x ≤ 5 ≥ 2",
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
    "x<y z> ", "          ",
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
