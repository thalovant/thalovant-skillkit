"""A written line break (backslash and "n", as a reply escaped twice leaves behind) hides
neither a tag from the cleaner nor the words after an address; and two more ways to write an
address that a browser follows. Nothing here connects anywhere: every case is only read."""
from __future__ import annotations

import time

import pytest

from thalovant_skillkit import _outside
from thalovant_skillkit.safety import speakable, strip_markup
from thalovant_skillkit.ssml import strip_tags

TAGS = [
    '<a{br}href="//files.example.net/k">ici</a>',
    '<a href{br}="//files.example.net/k">ici</a>',
    '<a href={br}"//files.example.net/k">ici</a>',
    '<a href="//files.example.net/k"{br}title="t">ici</a{br}>',
    '<speak{br}version="1.0">ok</speak>',
    '<speak{br}>ok</speak>',
    '<say-as{br}interpret-as="characters">ab</say-as>',
    '<break{br}time="1s"/>ok',
    '<br{br}/>ok',
    '<audio{br}src="x.mp3">ok',
    '<audio{br}src=x.mp3>ok',
    '<img{br}src=x{br}onerror=y>ok',
    # Never closed.
    '<a{br}href="//files.example.net/k"',
    '<speak{br}version="1.0" ok',
    '<speak{br}version="1.0"',
    'ok <prosody{br}rate="slow"',
]
#: As written in the text: two characters each, and a backslash escaped once more.
WRITTEN = ["\\n", "\\r\\n", "\\t", "\\n\\n", "\\\\n"]


@pytest.mark.parametrize("written", WRITTEN, ids=ascii)
@pytest.mark.parametrize("tag", TAGS)
def test_a_written_break_hides_no_tag(tag, written):
    text, real = tag.format(br=written), tag.format(br="\n")
    assert speakable(text, 400) == speakable(real, 400)
    assert strip_tags(text) == strip_tags(real)
    assert strip_markup(text).split() == strip_markup(real).split()
    for left in ("href", "version=", "src=", "interpret-as", "speak", "\\"):
        assert left not in speakable(text, 400), left


@pytest.mark.parametrize("text, said", [
    ("The file is C:\\new\\test.txt", "The file is C:\\new\\test.txt"),
    ("<C:\\temp\\new>", "C:\\temp\\new"),
    ("x<y\\n and z>0", "x y\\n and z greater than 0"),
    ("a<b\\nc>d", "a b\\nc d"),
    ("First line\\nSecond line", "First line\\nSecond line"),
])
def test_ordinary_text_with_a_backslash_reads_as_it_did(text, said):
    assert speakable(text, 400) == said


@pytest.mark.parametrize("text, said", [
    ("//files.example.net/k", "files.example.net/k"),
    ("see (//files.example.net/k) now", "see ( files.example.net/k) now"),
    ("go to //203.0.113.9/x", "go to 203.0.113.9/x"),
    ("one\\n//files.example.net/k", "one\\n files.example.net/k"),
    ("\uff0f\uff0ffiles.example.net", "files.example.net"),
])
def test_an_address_that_begins_with_two_slashes_loses_them(text, said):
    assert speakable(text, 400) == said


@pytest.mark.parametrize("text", [
    "// a comment about config.yaml",
    "and//or",
    "5 // 2 is 2",
    "the path a//b.com stays",
    "x = 1 //e.g. this",
    "see /srv//data.txt",
    "//server/share",
])
def test_other_double_slashes_stay(text):
    assert speakable(text, 400) == text


@pytest.mark.parametrize("text, said", [
    ("www\u3002example\u3002net", "www example\u3002net"),
    ("www.example\u3002net", "www.example net"),
    ("www\uff61example\uff61net", "www example\uff61net"),
    ("\uff57\uff57\uff57\u3002example\u3002net", "\uff57\uff57\uff57 example\u3002net"),
    ("see\\nwww\u3002example\u3002net", "see\\nwww example\u3002net"),
])
def test_a_www_address_written_with_ideographic_stops_is_broken(text, said):
    assert speakable(text, 400) == said


@pytest.mark.parametrize("text", [
    "\u9762\u767d\u3044www\u3002\u6b21\u306e\u8a71",
    "\u8349www\u3002",
    "wwww\u3002OK",
    "\u8be6\u89c1\u3002www\u662f\u4ec0\u4e48",
])
def test_ideographic_stops_in_ordinary_writing_stay(text):
    assert speakable(text, 400) == text


def test_a_sentence_after_a_whole_address_keeps_its_stop():
    said = speakable("\u89c1www.example.com\u3002iPhone", 400)
    assert said == "\u89c1 \u3002iPhone"


@pytest.mark.parametrize("text", [
    "www.example.net\\nthe\\nbus",
    "www.example.net/a\\nthe\\nbus",
    "http://www.example.net/a?b=1\\nthe\\nbus",
    "www.example.net:8080/\\tthe bus",
])
def test_the_words_after_an_address_are_kept(text):
    said = speakable(text, 400)
    assert "the" in said and "bus" in said and "example" not in said


def test_what_follows_a_cut_path_is_still_cleaned():
    said = speakable("www.example.net/a\\nwww.other.example.org\\n//third.example.org/x", 400)
    assert "www." not in said and "//" not in said


@pytest.mark.parametrize("text", [
    "<a " + "\\" * 200_000 + "x",
    "www.example.net/" + "\\" * 200_000 + "x",
    "<a\\n " * 40_000,
    "//a." * 40_000,
    "www.a。" * 40_000,
], ids=["backslashes-in-a-tag", "backslashes-in-a-path", "many-tags", "many-slashes", "many-stops"])
def test_long_input_is_read_in_linear_time(text):
    started = time.perf_counter()
    strip_markup(text)
    speakable(text, 400)
    _outside._break_schemes(text)
    assert time.perf_counter() - started < 5


def test_many_tags_before_a_written_break_are_read_in_linear_time():
    """The two readings were compared again for every tag."""
    text = "<b>" * 600_000 + r"\n"
    started = time.perf_counter()
    assert strip_markup(text).strip() == r"\n"
    assert time.perf_counter() - started < 10


@pytest.mark.parametrize("host", ["files.example.com", "192.0.2.7"])
@pytest.mark.parametrize("written", ["\\n", "\\r", "\\t"], ids=ascii)
def test_a_network_path_after_a_written_break_is_broken(written, host):
    """The address before it now ends at the break, which left the path standing: the "n" of
    the break read as the last letter of a folder."""
    path = "\\\\" + host + "\\share"
    for text in ("www.a.com/x" + written + path, "see" + written + path):
        said = speakable(text, 200)
        assert "\\\\" + host not in said, said
