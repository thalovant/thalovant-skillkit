"""`schedule`, `second_chance`, `request_location` and `direct_http`."""
from __future__ import annotations

import io
import json
from pathlib import Path

import pytest
import requests

from thalovant_skillkit import direct_http, schedule
from thalovant_skillkit.request_location import request_location
from thalovant_skillkit.second_chance import Lexicon, Phrases

# -- schedule ---------------------------------------------------------------------------------


def update(**changes):
    return {"kind": "alarm", "id": " a1 ", "action": "snooze", "at": 1000.0, "minutes": 5,
            **changes}


def test_an_update_is_read():
    found = schedule.parse_update(update(), 1000.0, "alarm")
    assert found == schedule.Update("a1", "snooze", 1000.0, 5)
    assert found.snoozed_until == 1300.0


@pytest.mark.parametrize("data", [
    None, [], update(kind="timer"), update(id=""), update(id=7), update(action="dismiss"),
    update(at=None), update(at=True), update(at="1000"), update(at=0), update(at=1601.0),
    update(at=float("nan")), update(at=10 ** 400),
])
def test_what_is_not_an_update(data):
    assert schedule.parse_update(data, 1000.0, "alarm") is None


@pytest.mark.parametrize("minutes", [None, 0, -1, 1441, True, "5", float("inf"), 10 ** 400])
def test_a_bad_length_is_nine_minutes(minutes):
    assert schedule.parse_update(update(minutes=minutes), 1000.0, "alarm").minutes == 9


def test_a_reply_carries_what_changed():
    alarms, timers = schedule.Collector("alarm"), schedule.Collector("timer")
    alarms.note({"id": "outside"})
    assert alarms.attach({"a": 1}) == {"a": 1} and not alarms.changed()
    with alarms.collecting(), timers.collecting():
        alarms.note(complete=True)
        assert not alarms.changed()
        assert alarms.attach(None) == {"schedule": [], "schedule_complete": {"kind": "alarm"}}
        alarms.note({"id": "1"})
        assert alarms.changed() and not timers.changed()
        assert alarms.attach({"dialog": "d"})["schedule"] == [{"id": "1"}]
        assert timers.attach(None) is None
    assert alarms.attach(None) is None


# -- second chance ----------------------------------------------------------------------------

FIXTURES = Path(__file__).parent / "fixtures" / "second_chance"


@pytest.fixture(scope="module")
def phrases():
    lexicons = {name: Lexicon.from_mapping(json.loads(
        (FIXTURES / f"{name}.json").read_text(encoding="utf-8"))) for name in ("en", "fr")}
    known = Phrases(lexicons, default="en")
    known.add_all("en-US", {"calendar": ["show me my calendar"],
                            "stop": ["stop the music", "don't stop"],
                            "slot": ["play {song}"]})
    known.add_all("fr-FR", {"calendar": ["montre-moi mon calendrier de Noël"]})
    return known


@pytest.mark.parametrize("said,lang,expected", [
    ("show the calendar please", "en-US", "calendar"),
    ("Hey, ok, show me a calendar right now", "en-GB", "calendar"),
    ("computer show my calendar", "de-DE", "calendar"),
    ("montre-moi le calendrier de Noël s'il te plaît", "fr-CA", "calendar"),
    ("euh dis donc montre le calendrier de noel", "fr_FR", "calendar"),
    ("do not show my calendar", "en-US", None),
    ("ne montre pas mon calendrier de Noël", "fr-FR", None),
    ("what a lovely calendar you showed me yesterday", "en-US", None),
    ("play despacito", "en-US", None),
    ("please", "en-US", None),
    ("", "en-US", None),
    ("календарь", "en-US", None),
])
def test_second_chance(phrases, said, lang, expected):
    found = phrases.match(said, lang, wake_words=["Computer"])
    assert (found[0] if found else None) == expected


def test_a_form_two_commands_share_belongs_to_neither():
    lexicon = Lexicon.from_mapping(
        {"function_words": ["the"], "polite": [], "openers": [], "negations": []})
    known = Phrases({"en": lexicon})
    known.add("a", "en", ["open the door"])
    known.add("b", "en", ["open door"])
    assert known.match("open door", "en") is None and known.clashes("en") == {"open door"}
    assert known.match("open door", "es") is None and known.canonical("open", "es") == ""


def test_a_lexicon_must_be_whole():
    with pytest.raises(KeyError):
        Lexicon.from_mapping({"function_words": [], "polite": [], "openers": []})
    with pytest.raises(TypeError):
        Lexicon.from_mapping(
            {"function_words": "the", "polite": [], "openers": [], "negations": []})
    with pytest.raises(ValueError):
        Phrases({}, default="en")


# -- the request's location -------------------------------------------------------------------


def test_request_location_reads_every_name_clients_use():
    here = {"city": "Laval"}
    for context in ({"location": here}, {"client_location": here}, {"browser_location": here},
                    {"client": {"location": here}}):
        assert request_location(context) == here
        assert request_location({}, context) == here
    assert request_location({"location": {}}, {"location": here}) == here
    assert request_location(None, "x") == {}
    assert request_location({"session": {"location": here}}) == {}


# -- the direct POST --------------------------------------------------------------------------


class Adapter(requests.adapters.BaseAdapter):
    """Answers without a socket and keeps what it was asked."""

    def __init__(self, status=200, body=b'{"ok": true}', headers=None):
        super().__init__()
        self.status, self.body, self.headers = status, body, headers or {}
        self.asked: list = []

    def send(self, request, **kwargs):
        self.asked.append((request, kwargs))
        response = requests.Response()
        response.status_code = self.status
        response.headers.update(self.headers)
        response.raw = io.BytesIO(self.body)
        response.request, response.url = request, request.url
        return response

    def close(self):
        pass


@pytest.fixture()
def answer(monkeypatch):
    def use(**kwargs):
        adapter = Adapter(**kwargs)
        real = direct_http._session

        def session():
            made = real()
            made.mount("http://", adapter)
            made.mount("https://", adapter)
            return made

        monkeypatch.setattr(direct_http, "_session", session)
        return adapter

    return use


def test_no_proxy_from_the_environment_and_nothing_added(answer, monkeypatch):
    for name in ("HTTP_PROXY", "http_proxy", "HTTPS_PROXY", "ALL_PROXY"):
        monkeypatch.setenv(name, "http://proxy.invalid:3128")
    adapter = answer()
    url = "http://service.invalid:8080/v1/ask"
    assert direct_http.post_json(url, {"q": 1}, headers={"X-A": "1"}) == {"ok": True}
    request, kwargs = adapter.asked[0]
    assert not kwargs["proxies"] and kwargs["stream"] is True
    assert request.headers["X-A"] == "1" and "Authorization" not in request.headers


def test_a_redirect_is_refused_not_followed(answer):
    adapter = answer(status=307, headers={"Location": "http://elsewhere.invalid/"})
    with pytest.raises(ValueError, match="307"):
        direct_http.post_json("http://service.invalid/", {})
    assert len(adapter.asked) == 1


def test_the_reply_is_bounded_and_the_statuses_named(answer):
    answer(body=b'"' + b"a" * 100 + b'"')
    with pytest.raises(ValueError, match="longer"):
        direct_http.post_json("http://service.invalid/", {}, max_bytes=50)
    answer(status=422)
    with pytest.raises(ValueError):
        direct_http.post_json("http://service.invalid/", {})
    assert direct_http.post_json("http://service.invalid/", {}, accept=(200, 422))
    for body in (b"<html>", b"[" * 200000, b"\xff\xfe\x00"):
        answer(body=body)
        with pytest.raises(ValueError):
            direct_http.post_json("http://service.invalid/", {})


@pytest.mark.parametrize("url", [
    "file:///etc/passwd", "ftp://x.invalid/", "http://user:pw@x.invalid/", "x.invalid", "http://",
])
def test_only_a_plain_web_url(url, answer):
    adapter = answer()
    with pytest.raises(ValueError):
        direct_http.post_json(url, {})
    assert not adapter.asked
