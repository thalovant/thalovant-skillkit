"""The helpers the skills had each written: outside text, places, turns, small things."""
from __future__ import annotations

import time
from pathlib import Path
from types import SimpleNamespace
from zoneinfo import ZoneInfo

import pytest

from thalovant_skillkit import (
    _outside,
    cadence,
    cards,
    display,
    joining,
    outside_text,
    own_lines,
    place,
    settings_store,
    spoken,
    turn,
)
from thalovant_skillkit.locale import SkillResources

# -- long outside text ------------------------------------------------------------------------


def _unsafe(said: str) -> bool:
    flat = said.replace("\n", " ")
    return _outside._unsafe(flat) or _outside._remove_www(flat) != flat


def test_a_long_text_is_read_whole():
    text = " ".join(f"Sentence number {index} is here." for index in range(600))
    assert len(text) > 15_000
    assert outside_text.speakable_long(text, "en-US") == text


@pytest.mark.parametrize("hostile", [
    "<speak><audio src='x'/></speak>", "http://evil.example/a", "www.evil.example", "[[ph]]",
    "&lt;break time='9s'/&gt;", "<!-- a token -->", "\\nwww.evil.example", "&#92;nwww.evil.example",
])
@pytest.mark.parametrize("at", range(960, 1040, 5))
def test_nothing_hostile_survives_where_a_long_text_is_cut(hostile, at):
    filler = "word " * 1000
    said = outside_text.speakable_long(filler[:at] + hostile + filler[:2000], "en-US")
    assert not _unsafe(said), said[at - 60:at + 80]
    assert "token" not in said


def test_a_comment_is_removed_even_across_pieces_and_lines():
    secret = "state <!-- " + "token=abc123\n" * 200 + "--> ready"
    for lines in (False, True):
        said = outside_text.speakable_long(secret, "en-US", lines=lines)
        assert "abc123" not in said
        assert said.split() == ["state", "ready"]


def test_a_windows_path_keeps_its_backslash_n():
    assert outside_text.speakable_long("see C:\\new\\notes.txt") == "see C:\\new\\notes.txt"
    assert outside_text.speakable_long("one\\n\\nTwo") == "one Two"


def test_limit_bounds_what_was_written_and_marks_a_cut():
    said = outside_text.speakable_long("a < 5 " * 5, "en-US", limit=30)
    assert said.count("less than") == 5 and not said.endswith("\u2026")
    cut = outside_text.speakable_long("alpha beta gamma delta " * 20, "en-US", limit=40)
    assert len(cut) <= 40 and cut.endswith("\u2026")
    assert outside_text.speakable_long("anything", limit=0) == ""


def test_lines_and_indentation_are_kept():
    said = outside_text.speakable_long("a:\n    b <i>c</i>\n\n\n\nd", lines=True)
    assert said == "a:\n    b c\n\nd"


@pytest.mark.parametrize("value", [None, 3, ["a"], {"a": "b"}, b"bytes"])
def test_what_is_not_text_is_nothing(value):
    assert outside_text.speakable_long(value) == ""
    assert outside_text.matching_view(value) == ""


@pytest.mark.parametrize("value", [
    "a" * 200_000, "5 < 6 " * 40_000, "<a " * 60_000, "<!-- " * 50_000, "ab\n" * 60_000,
    "\u6f22" * 150_000, "&amp;" * 30_000,
])
def test_a_hostile_size_costs_bounded_work(value):
    started = time.monotonic()
    said = outside_text.speakable_long(value, "en-US")
    assert time.monotonic() - started < 20
    assert not _unsafe(said[:5000])


def test_clean_data_cleans_everything_unless_the_keys_are_named():
    value = {"title": "<b>Hi</b>", "id": "<q1>", "n": 3, "ok": True, "l": ("<i>a</i>", None),
             "<k>": {"label": "www.evil.example now"}, "odd": object()}
    everything = outside_text.clean_data(value)
    assert everything["title"] == "Hi"
    assert everything["l"] == ["a", None]
    assert everything["n"] == 3 and everything["ok"] is True and everything["odd"] is None
    assert "<k>" not in everything and "<q1>" not in str(everything)
    named = outside_text.clean_data(value, words={"title", "label"})
    assert named["title"] == "Hi" and named["id"] == "<q1>"
    assert named["<k>"]["label"] == "now"


def test_clean_data_stops_at_its_depth():
    nest: dict = {}
    nest["a"] = nest
    out = outside_text.clean_data(nest)
    for _ in range(outside_text.MAX_DEPTH + 1):
        out = out["a"]
    assert out is None


def test_matching_view_sees_through_invisible_characters():
    assert outside_text.matching_view("pass\u200bword\ufe0f \uff21") == "password A"


@pytest.mark.parametrize("value", [
    "(a|b) [x] {y}", "ww(w.evil.example", "&(#91;&(#91;", ":(//evil", "[[(a)]]", "x | y",
])
def test_a_dialog_value_holds_nothing_the_renderer_expands(value):
    said = outside_text.dialog_safe(value, "en-US")
    assert not set(said) & set("()[]{}|"), said
    assert not _unsafe(said), said


def test_a_dialog_value_that_is_not_a_plain_string_is_left_alone():
    class Spelled(str):
        pass

    code = Spelled("(a)")
    assert outside_text.dialog_safe(code) is code
    assert outside_text.dialog_safe(7) == 7


# -- a skill's own lines ----------------------------------------------------------------------


@pytest.fixture()
def lines(tmp_path: Path) -> Path:
    folder = tmp_path / "ja-JP" / "intents"
    folder.mkdir(parents=True)
    (folder / "weather.intent").write_text("{place} の天気\n{place} の天気は\n", encoding="utf-8")
    (folder / "weather.blacklist").write_text("音楽\n", encoding="utf-8")
    english = tmp_path / "en-US"
    english.mkdir()
    (english / "weather.intent").write_text("weather in {place}\n", encoding="utf-8")
    return tmp_path


def test_a_wordless_sentence_is_read_against_the_lines(lines):
    found = own_lines.restate("東京の天気は", "ja-JP", lines)
    assert found.intent == "weather" and found.slots == {"place": "東京"}
    assert found.sentence == "東京 の天気は"
    assert own_lines.match("音楽の天気", "ja-jp", lines) is None
    assert own_lines.restate("weather in Paris", "en-US", lines) is None
    assert own_lines.gated("ja-JP") and not own_lines.gated("en-US")
    assert own_lines.wordless("zh_TW") and not own_lines.wordless("ko-KR")


def test_the_second_phrasing_of_a_message_is_tried(lines):
    message = SimpleNamespace(
        msg_type="x", data={"utterance": "なにか", "utterances": ["なにか", "京都の天気"]})
    assert own_lines.match_message(message, "ja-JP", lines) == ("weather", {"place": "京都"})
    found = own_lines.restate_message(message, "ja-JP", lines)
    turned = own_lines.as_intent(message, found)
    assert turned.data["place"] == "京都" and turned.data["utterances"][0] == "京都 の天気"


# -- where the speaker is ---------------------------------------------------------------------


@pytest.fixture()
def hub(monkeypatch):
    """The hub's configured location; the packaged placeholder unless a test says."""
    packaged = {"city": {"name": "Lawrence"},
                "coordinate": {"latitude": 38.971669, "longitude": -95.23525},
                "timezone": {"code": "America/Chicago"}}
    configured = {"location": packaged}
    monkeypatch.setattr(place, "_packaged", lambda: packaged)
    import ovos_config.config

    monkeypatch.setattr(ovos_config.config, "Configuration", lambda: configured)
    monkeypatch.delenv(place.DEFAULT_TIMEZONE_ENV, raising=False)
    return configured


def _zone(context, **kwargs) -> str:
    return place.timezone_of(context, **kwargs).key


def _at(zone: str) -> dict:
    return {"timezone": {"code": zone}}


def test_the_reviews_four_cases(hub):
    """duplication-helpers.md B2: the cases seven copies answered differently."""
    assert _zone({"session": {"location": {"tz": "Europe/Paris"}}}) == "Europe/Paris"
    both = {"browser_location": _at("Asia/Tokyo"), "location": _at("America/Montreal")}
    assert _zone(both) == "Asia/Tokyo"
    named = {"timezone": "Asia/Tokyo", "location": _at("America/Montreal")}
    assert _zone(named) == "Asia/Tokyo"
    placeholder = {"session": {"location": hub["location"]}}
    assert _zone(placeholder, setting="America/Montreal") == "America/Montreal"


def test_the_order_down_to_utc(hub, monkeypatch):
    context = {"session": {"timezone": "Africa/Cairo"}}
    assert _zone(context, setting="Europe/Paris") == "Africa/Cairo"
    assert _zone({}, setting={"code": "Europe/Paris"}) == "Europe/Paris"
    monkeypatch.setenv(place.DEFAULT_TIMEZONE_ENV, "Australia/Perth")
    assert _zone({}) == "Australia/Perth"
    assert _zone({}, env=None) == "UTC"  # the hub only has the placeholder
    hub["location"] = _at("Europe/Rome")
    assert _zone({}, env=None) == "Europe/Rome"


def test_the_placeholder_is_no_location_however_it_is_written(hub):
    for written in (hub["location"], {"lat": 38.9717, "lon": -95.2353},
                    {"latitude": "38.971669", "longitude": "-95.23525", "tz": "america/chicago"}):
        assert place.is_packaged_location(written), written
        assert place.locations_of({"location": written}) == []
    assert not place.is_packaged_location({"lat": 38.9717, "lon": -95.2353, "tz": "Europe/Paris"})
    assert not place.is_packaged_location({"lat": 41.9, "lon": -87.6, "tz": "America/Chicago"})
    # A zone the request names is not a location: somebody really is in Chicago.
    assert _zone({"timezone": "America/Chicago"}) == "America/Chicago"
    assert place.location_of({}) is None


@pytest.mark.parametrize("junk", [
    "Nowhere/City", "", "  ", "../etc/passwd", "/etc/localtime", "America", "x" * 5000, 7, None,
    {"code": ["a"]}, ["Asia/Tokyo"],
])
def test_a_name_that_is_no_zone_is_passed_over(hub, junk):
    context = {"timezone": junk, "location": {"timezone": junk}, "session": "not a dict"}
    assert _zone(context, setting="Europe/Paris") == "Europe/Paris"


def test_location_of_prefers_the_request_then_the_setting(hub):
    home, here = {"city": "Home"}, {"city": "Here"}
    message = SimpleNamespace(context={"client": {"location": here}})
    assert place.location_of(message, setting=home) == here
    assert place.location_of({}, setting=home) == home
    assert place.location_of(None) is None
    assert isinstance(place.timezone_of(None), ZoneInfo)


# -- turns ------------------------------------------------------------------------------------


@pytest.mark.parametrize("context,expected", [
    ({"session": {"session_id": " abc "}}, "abc"),
    ({"session": {"session_id": "default"}}, "default"),
    ({"session": {"session_id": ""}}, None),
    ({"session": {"session_id": 5}}, None),
    ({"site_id": "kitchen", "client_id": "c", "source": "s"}, None),
    ({"session": "x"}, None),
])
def test_session_id_is_the_sessions_and_nothing_else(context, expected):
    assert turn.session_id(context) == expected
    assert turn.session_id(SimpleNamespace(context=context)) == expected
    assert turn.session_id(context, default="d") == (expected or "d")


def test_the_first_transcription_the_skill_accepts():
    message = SimpleNamespace(data={"utterances": ["xyzzy plugh", "set an alarm for seven"]})
    assert turn.first_utterance(message, lambda s: "alarm" in s) == "set an alarm for seven"
    assert turn.first_utterance(message, lambda s: False) is None
    assert turn.first_utterance(SimpleNamespace(data={}), bool) is None


# -- small things -----------------------------------------------------------------------------


@pytest.mark.parametrize("lang,style,expected", [
    ("en-GB", "and", "A, B and C"), ("en-US", "and", "A, B, and C"), ("fr-FR", "or", "A, B ou C"),
    ("ru-RU", "and", "A, B \u0438 C"), ("sv-SE", "and", "A, B och C"),
    ("fr-XX", "and", "A, B et C"), ("tlh", "and", "A, B, C"), ("", "and", "A, B, and C"),
])
def test_list_text(lang, style, expected):
    assert joining.list_text(["A", None, "B", " ", "C"], lang, style=style) == expected


def test_a_short_list_and_a_wrong_style():
    assert joining.list_text([], "en-US") == ""
    assert joining.list_text(["{0}"], "en-US") == "{0}"
    assert joining.list_text(["{1}", "{0}"], "fr-FR") == "{1} et {0}"
    with pytest.raises(KeyError):
        joining.list_text(["a", "b"], "en-US", style="nor")


ALARM = [("weekdays", "weekday"), ("weekdays", "weekdays"), ("weekdays", "monday to friday"),
         ("weekends", "weekend"), ("daily", "every day"), ("weekly", "every week"),
         ("weekly", "weekly")]
REMINDER = [("daily", "every day"), ("weekly", "every week"), ("weekly", "weekly")]


@pytest.mark.parametrize("said,alarm,reminder", [
    ("set an alarm every weekday at 7 am", "weekdays", ""),
    ("wake me every weekend", "weekends", ""),
    ("every week", "weekly", "weekly"),
    ("every Week, please", "weekly", "weekly"),
    ("from monday to friday", "weekdays", ""),
    ("everyday carry", "", ""),
    ("", "", ""),
])
def test_a_cadence_is_whole_words(said, alarm, reminder):
    assert cadence.repeat_cadence(said, ALARM, "en-US") == alarm
    assert cadence.repeat_cadence(said, REMINDER, "en-US") == reminder


def test_a_cadence_without_spaces_or_with_accents():
    assert cadence.repeat_cadence("毎週月曜日", [("weekly", "毎週")], "ja-JP") == "weekly"
    french = [("daily", "tous les jours")]
    assert cadence.repeat_cadence("Tous les JOURS", french, "fr-FR") == "daily"
    assert cadence.repeat_cadence("x", [("daily", "")], "en-US") == ""


class _Settings(dict):
    def __init__(self, *args, fail=False):
        super().__init__(*args)
        self.written: list[str] = []
        self.fail = fail

    def store(self):
        if self.fail:
            raise OSError("disk full")
        self.written.append(repr(dict(self)))


def test_a_list_changed_in_place_is_written():
    skill = SimpleNamespace(settings=_Settings({"timers": []}))
    assert settings_store.persist_settings(skill)
    assert settings_store.persist_settings(skill)
    assert len(skill.settings.written) == 1
    skill.settings["timers"].append({"name": "rice"})
    assert settings_store.persist_settings(skill)
    assert len(skill.settings.written) == 2 and "rice" in skill.settings.written[-1]


def test_settings_that_cannot_be_written_cost_nothing_and_are_tried_again():
    skill = SimpleNamespace(settings=_Settings({"a": 1}, fail=True))
    assert not settings_store.persist_settings(skill)
    skill.settings.fail = False
    assert settings_store.persist_settings(skill) and len(skill.settings.written) == 1
    assert not settings_store.persist_settings(SimpleNamespace(settings={"a": 1}))
    assert not settings_store.persist_settings(object())


def test_settings_that_cannot_be_compared_are_written_every_time():
    skill = SimpleNamespace(settings=_Settings({"a": object()}))
    assert settings_store.persist_settings(skill) and settings_store.persist_settings(skill)
    assert len(skill.settings.written) == 2


@pytest.mark.parametrize("value,lang,expected", [
    ("7", "en-US", 7), (" 12 ", "en-US", 12), ("seven", "en-US", 7), ("vingt et un", "fr-FR", 21),
    ("zero", "en-US", 0), ("2.5", "en-US", 2), ("the", "en-US", None), ("", "en-US", None),
    ("seven", "tlh", None), ("9" * 6000, "en-US", None), (None, "en-US", None),
    (True, "en-US", None),
])
def test_spoken_int(value, lang, expected):
    assert spoken.spoken_int(value, lang) == expected


def test_the_parser_language_follows_the_skills_locale(tmp_path):
    (tmp_path / "en-US").mkdir()
    (tmp_path / "fr-FR").mkdir()
    resources = SkillResources(tmp_path)
    assert spoken.parser_lang("fr-CA", resources) == "fr-fr"
    assert spoken.parser_lang("tlh", resources) == "en-us"
    assert spoken.parser_lang("fr_CA") == "fr-ca"


@pytest.mark.parametrize("value,limit,expected", [
    ("short", 10, "short"), ("  a \n b  ", 10, "a b"), ("alpha beta gamma", 12, "alpha beta\u2026"),
    ("a bcdefghijklmnop", 10, "a bcdefgh\u2026"), ("abcdef", 1, "\u2026"), ("abc", 0, ""),
    (None, 10, ""), (12345, 4, "123\u2026"),
])
def test_clip(value, limit, expected):
    assert cards.clip(value, limit) == expected


def test_a_clipped_text_fits_the_builders():
    body = cards.clip("word " * 1000, display.TEXT_LIMIT)
    assert display.text(body, title=cards.clip("t" * 500, display.TITLE_LIMIT))


def test_a_card_that_cannot_be_built_is_none():
    assert cards.try_card(display.text, "x" * 5000) is None
    assert cards.try_card(display.text, "hello", title="t").title == "t"


# -- a tag that lines or pieces would cut in two --------------------------------------------------

_SPLIT_TAGS = [
    '<a\nhref="//files.example.net/k">ici</a>',
    '<a href="x"\ntitle="y">ici</a>',
    '<speak\nversion="1.0">ici</speak>',
    '<a\nhref="//files.example.net/k"',
    '<br\n/>ici',
    '&lt;a\nhref="x"&gt;ici',
    '＜a\nhref="x"＞ici',
    '<a​\nhref="x">ici',
    '<a\r\nhref="x">ici',
    '<a href="x">ici',
    '<a title="x>y"\nhref="z">ici',
    '<a\n\n\nhref="z">ici',
    '<img\nalt="' + 'long words and more words. ' * 20 + '"\nsrc="x.png">ici',
]
_LONG_TAGS = [
    # An attribute longer than a piece looks back over.
    '<a title="' + 'long words and more words. ' * 120 + '" href="x.png">ici</a>',
    # So many signs that no space is a good place to cut.
    "ici " + '<a\\nhref="x">ici ' * 200,
    "ici " + '<a href="x">ici ' * 300,
]
_LEFT = ("href", "title=", "version=", "alt=", "src=", "<", ">")


@pytest.mark.parametrize("text", _SPLIT_TAGS + _LONG_TAGS)
@pytest.mark.parametrize("lines", [False, True])
def test_no_tag_is_left_apart_by_lines_or_pieces(text, lines):
    said = outside_text.speakable_long(text, "en-US", lines=lines)
    assert not [left for left in _LEFT if left in said], said[:200]
    safe = outside_text.dialog_safe(text, "en-US", lines=lines)
    assert not [left for left in _LEFT if left in safe], safe[:200]


def test_the_lines_beside_a_tag_are_kept_as_they_were():
    text = "one\n    <b>two</b>\n<i>three</i>\n    four a < 5\nfive"
    assert outside_text.speakable_long(text, "en-US", lines=True) == (
        "one\n    two\nthree\n    four a less than 5\nfive")


def test_the_words_after_an_address_stay_in_a_long_text():
    said = outside_text.speakable_long("www.example.net/a\\nthe\\nbus. " * 300, "en-US")
    assert said.count("the\\nbus") == 300 and "example" not in said
