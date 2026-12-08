"""`schedule`, `second_chance`, `request_location` and `direct_http`."""
from __future__ import annotations

import io
import json
from pathlib import Path

import pytest
import requests

from thalovant_skillkit import direct_http, schedule, service_auth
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

        def session(deadline=None):
            made = real(deadline)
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


def test_no_limit_given_as_none_is_the_usual_limit(answer):
    answer(body=b'{"ok": true}')
    assert direct_http.post_json("http://service.invalid/", {}, max_bytes=None) == {"ok": True}
    answer(body=b'"' + b"x" * direct_http.MAX_REPLY_BYTES + b'"')
    with pytest.raises(ValueError, match="longer than"):
        direct_http.post_json("http://service.invalid/", {}, max_bytes=None)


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
    123, None,
])
def test_only_a_plain_web_url(url, answer):
    adapter = answer()
    with pytest.raises(ValueError, match="not a plain http or https URL"):
        direct_http.post_json(url, {})
    assert not adapter.asked


# -- found by the review of this branch ----------------------------------------------------------


class Endless(io.RawIOBase):
    """A body far longer than any limit, counting what is taken from it."""

    def __init__(self):
        super().__init__()
        self.taken = 0

    def read(self, size=-1):
        size = 1 << 20 if size is None or size < 0 else size
        if self.taken >= 8 << 20:
            return b""
        self.taken += size
        return b"a" * size


@pytest.mark.parametrize("status, headers", [
    (302, {"Location": "http://elsewhere.invalid/"}),
    (307, {"Location": "/again"}),
    (500, {}),
], ids=["302", "307", "500"])
def test_the_body_of_a_refused_reply_is_not_read(monkeypatch, status, headers):
    """`requests` reads a redirect's body whole even when told not to follow it."""
    raw = Endless()

    def send(adapter, request, **kwargs):
        response = requests.Response()
        response.status_code, response.raw = status, raw
        response.headers.update(headers)
        response.request, response.url = request, request.url
        return response

    monkeypatch.setattr(requests.adapters.HTTPAdapter, "send", send)
    with pytest.raises(ValueError, match=str(status)):
        direct_http.post_json("http://service.invalid/", {}, max_bytes=1000)
    assert raw.taken == 0 and raw.closed


SERVICE = "http://thalovant-llm.thalovant:8000/v1"


@pytest.fixture()
def token(tmp_path, monkeypatch):
    path = tmp_path / "token"
    path.write_text("aaa.bbb.ccc")
    monkeypatch.setenv(service_auth.TOKEN_FILE_ENV, str(path))
    monkeypatch.setattr(service_auth, "_TOKEN", service_auth.ServiceToken())
    return "Bearer aaa.bbb.ccc"


@pytest.mark.parametrize("url", [
    "http://owner-configured.invalid/x", "http://thalovant-llm/x", "https://203.0.113.9/",
])
def test_the_kits_token_does_not_leave_the_platforms_services(answer, token, url):
    adapter = answer()
    built = service_auth.with_service_token(SERVICE, {"X-A": "1"})
    assert built["Authorization"] == token
    for headers in (built, {"authorization": "Bearer " + service_auth.service_token()}):
        direct_http.post_json(url, {}, headers=headers)
        assert "Authorization" not in adapter.asked[-1][0].headers
    direct_http.post_json(url, {}, headers={"Authorization": "Bearer my-own"})
    assert adapter.asked[-1][0].headers["Authorization"] == "Bearer my-own"
    direct_http.post_json(SERVICE, {}, headers=built)
    assert adapter.asked[-1][0].headers["Authorization"] == token


def test_one_exact_url_can_be_named_for_the_token(answer, token):
    adapter = answer()
    city = "http://thalovant-service-city.thalovant.svc.cluster.local:8080/v1/city/ask"
    headers = {"Authorization": "Bearer " + service_auth.service_token()}
    direct_http.post_json(city, {}, headers=headers, send_token_to=city)
    assert adapter.asked[-1][0].headers["Authorization"] == token
    for other in (city + "/", city.replace(":8080", ":8081"), city.replace("city", "town")):
        direct_http.post_json(other, {}, headers=headers, send_token_to=city)
        assert "Authorization" not in adapter.asked[-1][0].headers


@pytest.mark.parametrize("lang, negations, phrase, heard", [
    ("en", ["do not"], "open the calendar", "do not open the calendar"),
    ("en", ["don't"], "open the calendar", "don't open the calendar please"),
    ("fr", ["ne pas"], "ouvre le calendrier", "ne pas ouvre le calendrier"),
    ("fr", ["n'"], "ouvre le calendrier", "n'ouvre le calendrier"),
])
def test_a_negation_of_several_words_is_seen(lang, negations, phrase, heard):
    lexicon = Lexicon.from_mapping({"function_words": ["the", "le"], "polite": ["please"],
                                    "openers": [], "negations": negations})
    known = Phrases({lang: lexicon})
    known.add("open", lang, [phrase])
    assert known.match(phrase, lang)
    assert known.negated(heard, lang) and known.match(heard, lang) is None


def test_a_negation_of_several_words_needs_all_of_them_together():
    lexicon = Lexicon.from_mapping(
        {"function_words": [], "polite": [], "openers": [], "negations": ["do not"]})
    known = Phrases({"en": lexicon})
    assert not known.negated("do open it, not later", "en")
    assert not known.negated("undo nothing", "en")



# -- a self-check after #89 went in ------------------------------------------------------------


class Clock:
    """`time.monotonic` that moves on by `step` seconds each time it is read."""

    def __init__(self, step):
        self.now, self.step = 0.0, step

    def __call__(self):
        self.now += self.step
        return self.now


class Drip(io.RawIOBase):
    """A server that sends one byte per receive, for ever."""

    def __init__(self):
        super().__init__()
        self.taken = 0

    def readable(self):
        return True

    def readinto(self, buffer):
        self.taken += 1
        buffer[0:1] = b" "
        return 1


def _dripping(monkeypatch, raw):
    def send(adapter, request, **kwargs):
        response = requests.Response()
        response.status_code, response.raw = 200, raw
        response.request, response.url = request, request.url
        return response

    monkeypatch.setattr(requests.adapters.HTTPAdapter, "send", send)


def test_a_server_that_drips_is_given_up_on_as_a_whole(monkeypatch):
    from urllib3.response import HTTPResponse

    drip = Drip()
    _dripping(monkeypatch, HTTPResponse(body=io.BufferedReader(drip, 1), preload_content=False,
                                        status=200))
    monkeypatch.setattr(direct_http.time, "monotonic", Clock(step=1.0))
    with pytest.raises(requests.Timeout):
        direct_http.post_json("http://service.invalid/", {}, max_bytes=10_000)
    assert drip.taken < 200  # stopped by the clock, long before the byte limit


def test_the_whole_limit_also_holds_for_a_reply_read_in_chunks(monkeypatch):
    _dripping(monkeypatch, io.BytesIO(b" " * 100_000))
    monkeypatch.setattr(direct_http.time, "monotonic", Clock(step=40.0))
    with pytest.raises(requests.Timeout):
        direct_http.post_json("http://service.invalid/", {}, max_bytes=200_000)


@pytest.mark.parametrize("limit", [None, 0, -1, float("nan"), float("inf"), True, "60"])
def test_a_time_limit_that_is_no_positive_number_is_the_usual_one(monkeypatch, limit):
    _dripping(monkeypatch, io.BytesIO(b'{"ok": true}'))
    clock = Clock(step=direct_http.MAX_SECONDS / 4)
    monkeypatch.setattr(direct_http.time, "monotonic", clock)
    assert direct_http.post_json("http://service.invalid/", {}, max_seconds=limit) == {"ok": True}
    _dripping(monkeypatch, io.BytesIO(b'{"ok": true}'))
    clock.now, clock.step = 0.0, direct_http.MAX_SECONDS + 1
    with pytest.raises(requests.Timeout):
        direct_http.post_json("http://service.invalid/", {}, max_seconds=limit)


def test_a_reply_within_the_limits_is_read_through_urllib3(monkeypatch):
    from urllib3.response import HTTPResponse

    body = json.dumps({"words": ["x" * 100] * 400}).encode()
    _dripping(monkeypatch, HTTPResponse(body=io.BytesIO(body), preload_content=False, status=200))
    assert direct_http.post_json("http://service.invalid/", {})["words"][0] == "x" * 100


@pytest.fixture()
def turkish():
    lexicon = Lexicon.from_mapping({"function_words": ["bir"], "polite": ["lütfen"],
                                    "openers": [], "negations": ["değil", "yapma"]})
    found = Phrases({"tr": lexicon})
    found.add("door", "tr", ["kapıyı aç"])
    found.add("light", "tr", ["ışığı kapat"])
    return found


@pytest.mark.parametrize("said,expected", [
    ("KAPIYI AÇ", "door"), ("kapıyı aç lütfen", "door"),
    ("IŞIĞI KAPAT", "light"), ("ışığı kapat", "light"),
])
def test_turkish_dotless_i_and_its_capital_read_alike(turkish, said, expected):
    assert turkish.match(said, "tr-TR")[0] == expected


@pytest.mark.parametrize("word,base", [
    ("øl", "ol"), ("włącz", "wlacz"), ("đi", "di"), ("œuvre", "oeuvre"),
])
def test_letters_without_an_accent_to_take_off_are_their_base_letters(word, base):
    lexicon = Lexicon.from_mapping({"function_words": [], "polite": [], "openers": [],
                                    "negations": []})
    phrases = Phrases({"xx": lexicon})
    assert phrases.canonical(word, "xx") == base


def test_a_very_long_sentence_is_no_command(turkish):
    from thalovant_skillkit import second_chance

    said = "lütfen " * 200 + "kapıyı aç"
    assert len(said) > second_chance.MAX_CHARS
    assert turkish.match(said, "tr") is None and turkish.canonical(said, "tr") == ""
    assert turkish.match("lütfen " * 100 + "kapıyı aç", "tr")[0] == "door"



@pytest.fixture()
def small():
    lexicon = Lexicon.from_mapping({"function_words": ["the", "my"], "polite": ["please"],
                                    "openers": ["so", "hey"], "negations": ["not", "don't"]})
    found = Phrases({"en": lexicon})
    found.add("sort", "en", ["sort my list"])
    found.add("heyday", "en", ["heyday playlist"])
    found.add("play", "en", ["play {song}", "play music"])
    return found


def test_an_opener_or_a_wake_word_is_a_whole_word(small):
    assert small.match("sort the list", "en")[0] == "sort"
    assert small.match("so sort the list", "en")[0] == "sort"
    assert small.match("t the list", "en") is None  # "so" is not taken off "sort"
    assert small.match("rt my list", "en") is None  # nor off the phrase "sort my list"
    assert small.match("heyday playlist", "en", wake_words=["hey"])[0] == "heyday"
    assert small.match("hey heyday playlist", "en", wake_words=["hey"])[0] == "heyday"


def test_a_phrase_with_a_slot_is_never_matched(small):
    assert small.match("play song", "en") is None
    assert small.match("play music", "en")[0] == "play"


def test_the_context_location_comes_before_the_data():
    here, there = {"city": "here"}, {"city": "there"}
    assert request_location({"location": here}, {"location": there}) == here
    assert request_location({"client": {"location": here}}, {"location": there}) == here
    assert request_location({}, {"location": there}) == there


def test_a_redirect_is_refused_even_when_its_status_is_accepted(answer):
    answer(status=302, headers={"Location": "http://elsewhere.invalid/"}, body=b"{}")
    with pytest.raises(ValueError, match="302"):
        direct_http.post_json("http://service.invalid/", {}, accept=(200, 302))


@pytest.mark.parametrize("said, lang", [
    ("\u64ad\u653e\u97f3\u4e50", "zh"), ("\u64ad\u653e", "zh"),
    ("\u97f3\u697d\u3092\u518d\u751f", "ja"), ("\u4eca\u65e5\u306f", "ja"), ("", "zh")])
def test_a_sentence_without_latin_letters_matches_nothing(said, lang):
    lexicon = Lexicon.from_mapping({"function_words": ["the"], "polite": [], "openers": [],
                                    "negations": ["not"]})
    found = Phrases({"zh": lexicon, "ja": lexicon})
    found.add("zh", "zh", ["\u64ad\u653e\u97f3\u4e50"])
    found.add("ja", "ja", ["\u97f3\u697d\u3092\u518d\u751f"])
    assert found.match(said, lang) is None


def test_full_width_latin_letters_are_read_as_latin(small):
    said = "\uff53\uff4f\uff52\uff54 \uff4d\uff59 \uff4c\uff49\uff53\uff54"
    assert small.match(said, "en")[0] == "sort"



# -- found by the second review of this branch ----------------------------------------------------


class Server:
    """A server on this machine that answers one request with `pieces`, a piece every
    `every` seconds, then `forever` over and over, and closes when the test ends or after
    ten seconds. It keeps what it was sent."""

    def __init__(self, *pieces, every=0.0, forever=b""):
        import socket
        import threading

        self.pieces, self.every, self.forever = pieces, every, forever
        self.listener = socket.create_server(("127.0.0.1", 0))
        self.url = f"http://127.0.0.1:{self.listener.getsockname()[1]}/v1"
        self.request = b""
        self.done = threading.Event()
        self.thread = threading.Thread(target=self._serve, daemon=True)
        self.thread.start()

    def _serve(self):
        import time

        connection, _ = self.listener.accept()
        with connection:
            connection.settimeout(5)
            try:
                while b"\r\n\r\n" not in self.request:
                    self.request += connection.recv(65536)
                for piece in self.pieces:
                    connection.sendall(piece)
                    time.sleep(self.every)
                # Ten seconds at most, so a client that does not give up fails the test
                # instead of hanging it.
                until = time.monotonic() + 10
                while self.forever and not self.done.is_set() and time.monotonic() < until:
                    connection.sendall(self.forever)
                    time.sleep(self.every)
                self.done.wait(max(0.0, until - time.monotonic()))
            except OSError:
                pass

    def close(self):
        self.done.set()
        self.listener.close()
        self.thread.join(5)


@pytest.fixture()
def server():
    made = []

    def start(*pieces, **kwargs):
        made.append(Server(*pieces, **kwargs))
        return made[-1]

    yield start
    for one in made:
        one.close()


def _timed(call):
    import time

    started = time.monotonic()
    with pytest.raises(requests.Timeout):
        call()
    return time.monotonic() - started


def test_headers_that_drip_are_given_up_on(server):
    """http.client reads the status line and headers where no clock is looked at."""
    there = server(b"HTTP/1.1 200 OK\r\n", forever=b"X", every=0.05)
    took = _timed(lambda: direct_http.post_json(there.url, {}, timeout=(3, 70), max_seconds=0.5))
    assert took < 3


@pytest.mark.parametrize("head", [
    b"HTTP/1.1 200 OK\r\nContent-Length: 100000\r\n\r\n",
    b"HTTP/1.1 200 OK\r\nConnection: close\r\n\r\n",  # read to the end: a shut socket is one
], ids=["length", "to-the-end"])
def test_a_body_that_drips_is_given_up_on(server, head):
    there = server(head, forever=b" ", every=0.05)
    took = _timed(lambda: direct_http.post_json(there.url, {}, timeout=(3, 70), max_seconds=0.5))
    assert took < 3


def test_a_silent_server_is_given_up_on_at_the_limit_not_the_read_timeout(server):
    there = server(b"HTTP/1.1 200 OK\r\nContent-Length: 50\r\n\r\n{")
    took = _timed(lambda: direct_http.post_json(there.url, {}, timeout=(3, 70), max_seconds=0.5))
    assert took < 3


def test_a_reply_over_a_socket_is_read_and_asked_for_uncompressed(server):
    body = b'{"ok": true}'
    there = server(b"HTTP/1.1 200 OK\r\nContent-Length: %d\r\n\r\n" % len(body) + body)
    assert direct_http.post_json(there.url, {}, headers={"accept-encoding ": "gzip"}) == {
        "ok": True}
    sent = there.request.lower()
    assert b"accept-encoding: identity\r\n" in sent and b"gzip" not in sent


@pytest.mark.parametrize("encoding", ["gzip", "deflate", "br", "zstd", " GZIP ", "identity, gzip"])
def test_a_compressed_reply_is_refused_before_its_body_is_read(monkeypatch, encoding):
    raw = Endless()

    def send(adapter, request, **kwargs):
        response = requests.Response()
        response.status_code, response.raw = 200, raw
        response.headers["Content-Encoding"] = encoding
        response.request, response.url = request, request.url
        return response

    monkeypatch.setattr(requests.adapters.HTTPAdapter, "send", send)
    with pytest.raises(ValueError, match="compressed"):
        direct_http.post_json("http://service.invalid/", {})
    assert raw.taken == 0 and raw.closed


class EmptyDeflate(io.RawIOBase):
    """A zlib header, then an empty stored block per receive, for ever: compressed data
    that never decodes to a byte (the second review's drip)."""

    def __init__(self):
        super().__init__()
        self.head, self.taken = b"\x78\x01", 0

    def readable(self):
        return True

    def readinto(self, buffer):
        import time

        time.sleep(0.02)
        self.taken += 1
        if self.taken > 500:  # ten seconds: a client that does not give up fails, not hangs
            return 0
        chunk, self.head = self.head + b"\x00\x00\x00\xff\xff", b""
        buffer[: len(chunk)] = chunk
        return len(chunk)


def test_compressed_data_that_never_decodes_is_still_given_up_on(monkeypatch):
    """Here only urllib3's reply says it is compressed, so it is not refused: it is read
    as it comes, undecoded, and the clock is looked at between receives."""
    from urllib3.response import HTTPResponse

    _dripping(monkeypatch, HTTPResponse(body=io.BufferedReader(EmptyDeflate(), 8),
                                        preload_content=False, status=200,
                                        headers={"Content-Encoding": "deflate"}))
    took = _timed(lambda: direct_http.post_json("http://service.invalid/", {}, max_seconds=0.3))
    assert took < 2


def test_a_token_renewed_after_the_header_was_built_is_still_taken_off(answer, token):
    import os

    adapter = answer()
    held = {"Authorization": "Bearer " + service_auth.service_token()}
    path = os.environ[service_auth.TOKEN_FILE_ENV]
    with open(path, "w") as handle:
        handle.write("ddd.eee.fff")
    os.utime(path, ns=(10**18, 10**18))
    assert service_auth.service_token() == "ddd.eee.fff"
    direct_http.post_json("http://owner-configured.invalid/x", {}, headers=held)
    assert "Authorization" not in adapter.asked[-1][0].headers


@pytest.mark.parametrize("name, value", [
    ("Authorization", "Bearer\taaa.bbb.ccc"), ("Authorization", "  bearer   aaa.bbb.ccc "),
    ("Authorization ", "Bearer aaa.bbb.ccc"), (" authorization", "Bearer aaa.bbb.ccc"),
])
def test_the_kits_token_is_taken_off_however_the_header_is_written(answer, token, name, value):
    adapter = answer()
    service_auth.service_token()
    direct_http.post_json("http://owner-configured.invalid/x", {}, headers={name: value})
    sent = adapter.asked[-1][0].headers
    assert not [key for key in sent if key.strip().lower() == "authorization"]


@pytest.mark.parametrize("said, lang", [
    ("\u043d\u0435 open the calendar", "en"), ("\u4e0d\u8981 open the calendar", "en"),
    ("open the calendar \u0646\u0647", "en"), ("\u03bfpen the calendar", "en"),
    ("\u4e0d\u8981\u6253\u5f00 open the calendar", "zh-CN"), ("open the calendar \u0663", "en"),
])
def test_a_word_of_another_script_is_not_read_past(said, lang):
    """It could be a "don't" in another language: such a sentence is not read at all."""
    lexicon = Lexicon.from_mapping({"function_words": ["the"], "polite": [], "openers": [],
                                    "negations": ["don't", "not"]})
    found = Phrases({"en": lexicon}, default="en")
    found.add("open", "en", ["open the calendar"])
    assert found.match("open the calendar", lang)[0] == "open"
    assert found.match(said, lang) is None


def test_the_apostrophe_some_keyboards_type_is_an_apostrophe():
    lexicon = Lexicon.from_mapping({"function_words": [], "polite": [], "openers": [],
                                    "negations": ["don't"]})
    assert Phrases({"en": lexicon}).negated("don\u02bct open the calendar", "en")


@pytest.fixture()
def negation_opens():
    """Word lists where a negation is also an opener, so taking it off the front would
    leave a command: only the negation check stands between it and running."""
    lexicon = Lexicon.from_mapping({"function_words": ["the"], "polite": [],
                                    "openers": ["don't", "so"], "negations": ["don't"]})
    return Phrases({"en": lexicon})


def test_a_negated_sentence_is_refused_even_when_its_negation_is_an_opener(negation_opens):
    negation_opens.add("open", "en", ["open the calendar"])
    assert negation_opens.match("so open the calendar", "en")[0] == "open"
    assert negation_opens.match("don't open the calendar", "en") is None


def test_a_negated_phrase_is_not_learnt_even_when_its_negation_is_an_opener(negation_opens):
    negation_opens.add("keep", "en", ["don't stop the music"])
    assert negation_opens.match("stop the music", "en") is None


def test_phrases_are_a_list_not_one_string(small):
    with pytest.raises(TypeError):
        small.add("door", "en", "open the door")
    with pytest.raises(TypeError):
        small.add("door", "en", b"open the door")


@pytest.mark.parametrize("limit", [0, -1, True, 2.5, "3"])
def test_a_word_cap_that_is_no_whole_number_is_refused(limit):
    lexicon = Lexicon.from_mapping({"function_words": [], "polite": [], "openers": [],
                                    "negations": []})
    with pytest.raises(ValueError):
        Phrases({"en": lexicon}, max_words=limit)


def test_no_word_cap_given_is_the_usual_one():
    lexicon = Lexicon.from_mapping({"function_words": [], "polite": [], "openers": [],
                                    "negations": []})
    import thalovant_skillkit.second_chance as module

    found = Phrases({"en": lexicon}, max_words=None)
    assert found.max_words == module.MAX_WORDS
    found.add("x", "en", ["open the calendar"])
    assert found.match("open the calendar", "en")[0] == "x"


def test_a_very_long_sentence_is_not_folded_for_a_negation(monkeypatch, small):
    import thalovant_skillkit.second_chance as module

    folded = []
    real = module._fold
    monkeypatch.setattr(module, "_fold", lambda text: folded.append(text) or real(text))
    assert not small.negated("not " * 300, "en")
    assert not folded


def test_a_listing_that_also_carries_entries_changes_nothing():
    alarms = schedule.Collector("alarm")
    with alarms.collecting():
        alarms.note({"id": "1"}, {"id": "2"}, complete=True)
        assert not alarms.changed()
        assert alarms.attach(None)["schedule"] == [{"id": "1"}, {"id": "2"}]


def test_the_location_is_a_copy_of_the_fields_read():
    here = {"city": {"name": "Laval"}, "coordinate": {"latitude": 45.6, "longitude": -73.7},
            "country_code": "CA", "address": "12 rue X", "note": "back door"}
    found = request_location({"location": here})
    assert found == {"city": {"name": "Laval"}, "country_code": "CA",
                     "coordinate": {"latitude": 45.6, "longitude": -73.7}}
    found["city"]["name"] = "elsewhere"
    found["coordinate"]["latitude"] = 0
    assert here["city"]["name"] == "Laval" and here["coordinate"]["latitude"] == 45.6
    assert request_location({}, {"client": {"location": {"street": "x"}}}) == {}
    assert request_location({"location": {"street": "x"}}, {"location": {"city": "Laval"}}) == {}


def test_a_reply_cut_short_is_an_error_of_requests(server):
    there = server(b"HTTP/1.1 200 OK\r\nContent-Length: 100\r\n\r\n{\"ok\"")
    there.done.set()  # the server closes after the first bytes
    with pytest.raises(requests.RequestException) as raised:
        direct_http.post_json(there.url, {}, max_seconds=5)
    assert not isinstance(raised.value, requests.Timeout)
