"""Outside text that is longer, deeper or differently shaped than one spoken line.

`safety.speakable` cleans one line of at most 2400 characters. Skills that read a
notes search, a log, a model's answer or a whole JSON reply each grew their own
wrapper around it, and the wrappers drifted: one turned every written ``\\n`` into
a space and broke ``C:\\new\\notes.txt``, others kept an HTML comment that was cut
into two pieces. These are those wrappers, once.

* `speakable_long`: any length, cleaned in pieces that are cut where nothing is
  split, optionally keeping the lines.
* `clean_data`: every string of a JSON-like value.
* `matching_view`: the text as a skill's own check should read it.
* `dialog_safe`: a value that may go into a dialog line OVOS expands.

The cleaning itself is `safety.speakable`'s, and as there the second argument is the
limit and the language is named. What is added: an address that only the joining of two
pieces, or the closing up of a sentence, would spell is removed too.
"""
from __future__ import annotations

import re
import unicodedata
from collections.abc import Collection

from . import _outside

#: Nothing beyond this many characters of a value is read by `speakable_long`,
#: whatever the caller's limit.
MAX_LONG_TEXT = 100_000
#: Deeper than this, `clean_data` gives None.
MAX_DEPTH = 8

_ROOM = _outside.READ_AT_MOST
_PIECE = 1000
_ELLIPSIS = "\u2026"


# -- cutting a long text ------------------------------------------------------------------
#
# A piece ends where a sentence does, else at a space, never inside a number and never between a
# comparison sign and what it compares.

_SENTENCE_END = re.compile(
    r"[.!?\u2026][\"')\]\u00bb\u201d\u2019]*(?=\s)|[\u3002\uff01\uff1f\uff0c\u3001\uff1b]"
)
_SPACE = re.compile(r"\s")
_SIGNS = ("<", ">", "=", "\u2264", "\u2265", "\u226e", "\u226f", "\uff1c", "\uff1e", "\ufe64",
          "\ufe65")
_ENTITY_SIGNS = ("&lt;", "&gt;", "&le;", "&ge;", "&lt", "&gt")
_OPEN_TAG = re.compile(r"<[A-Za-z/!?][^<>]{0,200}$")
#: A backslash written as a character reference. It is read before a long text is cut: the
#: reference's ";" is a place to cut, which would take the backslash from the "n" after it.
_SPELLED_BACKSLASH = re.compile(
    r"&(?:amp;|#0*38;|#[xX]0*26;)*(?:#0*(?:92|65340)(?![0-9]);?"
    r"|#[xX]0*(?:5[cC]|[fF]{2}3[cC])(?![0-9a-fA-F]);?|bsol;)"
)
#: Where a token ends: a space, or a mark that no name, path or number holds.
_BREAK = re.compile(r"[\s,;=?!\"(){}\[\]<>|*]")
#: Scripts written without spaces: between two of their letters is a place to cut.
_BETWEEN_UNSPACED = re.compile(
    "[\u0e01-\u0e5b\u3041-\u30ff\u3400-\u4dbf\u4e00-\u9fff\uf900-\ufaff\U00020000-\U0003ffff]"
    "(?=[\u0e01-\u0e2f\u0e3f-\u0e46\u3041-\u30ff\u3400-\u4dbf\u4e00-\u9fff\uf900-\ufaff"
    "\U00020000-\U0003ffff])"
)
#: Scripts written without spaces: two of their letters may be put back side by side.
_UNSPACED = re.compile(
    "[\u0e01-\u0e5b\u0e81-\u0edf\u1000-\u109f\u1780-\u17b3\u17b6-\u17f9\u3041-\u30ff"
    "\u3400-\u4dbf\u4e00-\u9fff\uac00-\ud7a3\uf900-\ufaff\U00020000-\U0003ffff]"
)
#: The signs the cleaner may say in words (an "&" may spell one), and a longest phrase.
_MAY_GROW = ("<", ">", "\u2264", "\u2265", "\u2270", "\u2271", "\u226e", "\u226f", "\uff1c",
             "\uff1e", "\ufe64", "\ufe65", "&")
_PHRASE = 40
_DOUBLED = re.compile(r"([\[\]])(?=\1)")
#: A written line break: the two characters a JSON reply escaped twice leaves behind. Followed by
#: a small letter it is part of a path ("C:\new") and is left alone, unless what follows is a
#: "www." address.
_LITERAL_BREAK = re.compile(r"\\n(?![a-z])|\\n(?=www[0-9]{0,3}\.)")


def _parts_a_sign(text: str, at: int, back: int) -> bool:
    head, tail = text[max(at - 220, 0):at].rstrip(), text[at:at + 60].lstrip()
    before, after = head[len(head) - min(back, len(head)):], tail[:back]

    def holds_a_sign(side: str) -> bool:
        return any(sign in side.lower() for sign in (*_SIGNS, *_ENTITY_SIGNS) if sign != "=")

    return (
        head.endswith(_SIGNS) or head.lower().endswith(_ENTITY_SIGNS)
        or tail.startswith(_SIGNS) or tail.lower().startswith(_ENTITY_SIGNS)
        or bool(_OPEN_TAG.search(head))
        # Some languages put the words after the value and its unit.
        or holds_a_sign(before)
        # A sign is said only beside a number, which may stand a unit or two ahead of it.
        or (holds_a_sign(after) and any(char.isdecimal() for char in before))
    )


def _cut_point(text: str, size: int) -> int:
    """Where the first piece of `text` ends: within `size` characters after a sentence, else at a
    space, else where a token ends, and never inside one. A longer token is a piece of its own."""
    for boundary, back in ((_SENTENCE_END, 0), (_SPACE, 30), (_SPACE, 0), (_BREAK, 30),
                           (_BREAK, 0), (_BETWEEN_UNSPACED, 0)):
        for match in reversed(list(boundary.finditer(text, 0, size))):
            if match.end() >= size // 4 and not _parts_a_sign(text, match.end(), back):
                return match.end()
    # A short piece, or a sign parted from its number, before a token is parted.
    ends = [match.end() for boundary in (_BREAK, _BETWEEN_UNSPACED)
            for match in boundary.finditer(text, 0, size)]
    if ends:
        return max(ends)
    found = _BREAK.search(text, size)
    return found.end() if found else len(text)


def _cut_in_a_word(piece: str, rest: str) -> bool:
    """Whether a piece was cut where nothing ends. Its two sides are kept apart, since each was
    cleaned alone and together they could spell an address or an entity."""
    if not rest or piece[-1].isspace() or rest[0].isspace() or _SENTENCE_END.match(piece[-1]):
        return False
    return not (_UNSPACED.match(piece[-1]) and _UNSPACED.match(rest[0]))


def _words(text: str, lang: str | None) -> str:
    return _outside.speakable(text, _ROOM, _ROOM, lang)


def _grown(piece: str) -> int:
    return len(piece) + _PHRASE * sum(map(piece.count, _MAY_GROW))


def _whole(piece: str, lang: str | None) -> str:
    """One piece as words, in smaller pieces still if the words might not all fit."""
    half = len(piece) // 2
    parts = len(piece) > 100 and _cut_point(piece, half) < len(piece)
    if len(piece) > _ROOM and not parts:
        return _ELLIPSIS  # one token longer than the cleaner reads: no words, and not cut in two
    if _grown(piece) > _ROOM and parts:
        return _pieces(piece, lang, half)
    said = _words(piece, lang)
    filled = len(said) > _ROOM - 100 or (
        said.endswith(_ELLIPSIS) and not piece.rstrip().endswith((_ELLIPSIS, "..."))
    )
    return _pieces(piece, lang, half) if filled and parts else said


def _pieces(value: str, lang: str | None, size: int) -> str:
    said = ""
    gap = False
    rest = value
    while rest:
        at = len(rest) if len(rest) <= size else _cut_point(rest, size)
        piece, rest = rest[:at], rest[at:]
        gap = gap or piece[:1].isspace()
        part = _whole(piece, lang)
        if part:
            said += (" " if said and gap else "") + part
            gap = False
        gap = gap or piece[-1:].isspace() or _cut_in_a_word(piece, rest)
    return said


#: Where a comment opens, also as a reference the cleaner reads back ("&lt;!--", "&#60;!--").
_COMMENT_OPEN = re.compile(r"<!--|&(?:amp;)*(?:lt;?|#0*60;?|#x0*3c;?)!--", re.IGNORECASE)
_GT = r"(?:>|&(?:amp;)*(?:gt;?|#0*62;?|#x0*3e;?))"
#: Where a browser ends one: "-->", and also "--!>".
_COMMENT_CLOSE = re.compile(rf"--!?{_GT}", re.IGNORECASE)
#: A comment that ends as it opens: "<!-->" and "<!--->".
_ABRUPT_CLOSE = re.compile(rf"-?{_GT}", re.IGNORECASE)


def _without_comments(text: str) -> str:
    """`text` without its HTML comments, taken out before it is cut into lines or pieces,
    which would otherwise leave the two ends of one apart and its words to be read. A
    comment that is not closed, because it was written so or because the length bound cut
    its end off, takes the rest of the text with it: a browser shows none of it either."""
    if "<!--" not in text and "!--" not in text:
        return text
    kept: list[str] = []
    at = 0
    while True:
        start = _COMMENT_OPEN.search(text, at)
        if start is None:
            kept.append(text[at:])
            return "".join(kept)
        kept.append(text[at:start.start()])
        end = (_ABRUPT_CLOSE.match(text, start.end())
               or _COMMENT_CLOSE.search(text, start.end()))
        if end is None:
            return "".join(kept)
        kept.append(" ")
        at = end.end()


#: What `str.splitlines` ends a line at.
_LINE_END = re.compile("[\n\r\x0b\x0c\x1c-\x1e\x85\u2028\u2029]")


def _without_tags(text: str, *, over_lines: bool = False) -> str:
    """`text` without its tags, taken out before it is cut into lines or pieces: a tag with its
    halves apart is not seen as one, and its attributes would be read out. With `over_lines`,
    only the tags that hold a line break; the cleaner takes the others from their own line.

    What a tag is, is the cleaner's to say (the private names are those of 0.41.0 on, so an
    older core still loaded is used as it is).
    """
    if "&" in text:  # "&lt;a ...": the cleaner reads entities first, so they are read first here
        text = _outside.unescape(text)
    breaks_as_spaces = getattr(_outside, "_breaks_as_spaces", None)
    for _ in range(_outside.MAX_TAG_PASSES):
        look = _outside._NOT_XML.sub(" ", text)  # one character for one: positions hold
        seen, source = _outside.view(look)
        if "<" not in seen:
            break
        seen = _outside._without_negations(look, seen, source)
        broken = breaks_as_spaces(seen) if breaks_as_spaces else seen
        two_readings = broken != seen  # once: for every tag it is quadratic
        comments = _outside._Comments(seen)
        kept: list[str] = []
        done = 0
        start = seen.find("<")
        while start >= 0:
            end = _outside._tag_end(look, seen, source, start, comments)
            if two_readings:
                end = max(end, _outside._tag_end(look, broken, source, start, comments))
            if end <= start:
                start = seen.find("<", start + 1)
                continue
            first, last = source[start], source[end - 1] + 1
            if not over_lines or _LINE_END.search(text, first, last):
                kept += [text[done:first], " "]
                done = last
            start = seen.find("<", end)
        if not done:
            break
        text = "".join(kept) + text[done:]
    return text


#: What tidying a finished sentence closes up: two full stops, and a comma before a mark.
_CLOSED_UP = (
    (re.compile(r"(?<!\.)\.\.(?!\.)"), "."),
    (re.compile(r"[,\uff0c\u3001]\s*(?=[.,?!:;\u3002\uff0c\u3001\uff1f\uff01\uff1a\uff1b])"), ""),
)


def _addresses_out(text: str) -> str:
    # The cleaner's own two steps, private names of 0.41.0 on.
    return _outside._break_schemes(_outside._remove_www(text))


def _no_address(said: str) -> str:
    """`said` without an address its pieces spell side by side, or that closing it up would
    ("www..host", "www.host,.tld"). Anything else is left as it was written."""
    found = _addresses_out(said)
    closed = found
    for pattern, put in _CLOSED_UP:
        closed = pattern.sub(put, closed)
    if closed != found:
        opened = _addresses_out(closed)
        if opened != closed:
            found = opened
    return said if found == said else " ".join(found.split())


def _hides_an_address(text: str) -> bool:
    """Whether a written "\\n" is all that keeps a "www." address in `text` from being one: the
    cleaner reads "nwww." as no address, and a renderer makes a line break of the two."""
    return re.search(r"(?i)\\nwww[0-9]{0,3}\.", _folded(text)) is not None


def _one_line(value: str, lang: str | None) -> str:
    def clean(text: str) -> str:
        # Short enough to be read whole, which sees more than pieces do.
        if _grown(text) <= _ROOM - 100:
            return _words(text, lang)
        text = _without_tags(text)
        said = _pieces(text, lang, _PIECE)
        # Two pieces side by side must not spell what neither of them held.
        return _DOUBLED.sub(r"\1 ", said.replace("://", " "))

    value = _LITERAL_BREAK.sub(" ", _SPELLED_BACKSLASH.sub(r"\\", value))
    said = clean(value)
    if _hides_an_address(said):
        said = clean(said.replace("\\n", " "))
        if _hides_an_address(said):  # not reached by any input known
            said = clean(said.replace("\\", " "))
    return _no_address(said)


# -- cutting what is said ----------------------------------------------------------------------

#: Chinese and Japanese numerals: two of them side by side are one number.
_NUMERALS = frozenset(
    "\u3007\u96f6\u4e00\u4e8c\u4e09\u56db\u4e94\u516d\u4e03\u516b\u4e5d\u5341\u767e\u5343\u4e07\u842c\u4ebf"
    "\u5104\u5146\u4e24\u5169\u70b9\u9ede"
)
_UNSPACED_MARK = re.compile("[\u3002\uff01\uff1f\uff0c\u3001\uff1b]")
_MARK = re.compile(r"[,;=?!\"(){}\[\]<>|*]")
_GAP = re.compile(r"\s+")
_TOKEN = re.compile(r"\S*")


#: Words that multiply the number before them: "10 万" is 100,000, so it is not cut to "10".
_MULTIPLIERS = frozenset("\u5341\u767e\u5343\u4e07\u842c\u4ebf\u5104\u5146")
#: How many characters past the place of a cut are looked at, to see how the number or the
#: token that stands there goes on. They are only looked at, never returned.
_LOOK_AHEAD = 64


def _inside_a_number(text: str, at: int) -> bool:
    """Whether a cut at `at` parts the groups of a number ("1 000 000") or a number from
    the multiplier that follows it ("10 万")."""
    head, tail = text[max(at - 8, 0):at].rstrip(), text[at:at + 8].lstrip()
    return head[-1:].isdecimal() and (tail[:1].isdecimal() or tail[:1] in _MULTIPLIERS)


def _shortened(text: str, room: int) -> str:
    """At most `room` characters of `text`, ending where nothing is parted: at a space,
    between two letters of a script written without spaces, or else after a mark that does
    not stand inside a number. A word of letters alone may be cut, but not inside a figure
    written in Korean number words. A number, an address or a code is kept whole or left out,
    because its first half can be another one.

    Nothing past `room + 1 + _LOOK_AHEAD` characters is read, so a caller may pass a text of
    any length. What follows the window is only looked at: it says whether a gap at the end
    of the window stands inside a number ("1 000", "10 万") and whether the token there is a
    word or a code. A token still running where the reading stops is judged by what was read
    of it, as is one the caller handed over without what follows it."""
    if len(text) <= room:
        return text
    text = text[:room + 1 + _LOOK_AHEAD]  # the window and a bounded stretch: never the rest
    best = 0
    for gap in _GAP.finditer(text, 0, room + 1):
        if not _inside_a_number(text, gap.start()):
            best = gap.start()
    for found in _BETWEEN_UNSPACED.finditer(text, 0, room + 1):
        at = found.end()
        if best < at <= room and not (text[at - 1] in _NUMERALS and text[at] in _NUMERALS):
            best = at
    for found in _UNSPACED_MARK.finditer(text, 0, room):
        at = found.end()
        if at > best and not (text[at - 2:at - 1].isdecimal() and text[at:at + 1].isdecimal()):
            best = at
    if best < room * 0.6:  # no space near the end: a mark, as in a document written tight
        for found in _MARK.finditer(text, 0, room):
            at = found.end()
            if at > best and not (text[at - 2:at - 1].isdecimal() and text[at:at + 1].isdecimal()):
                best = at
    if best >= room * 0.6:
        return text[:best]
    start = best
    while start <= room and text[start].isspace():
        start += 1
    # The token that stands at the cut, read past the window: "ABCDEFG" may go on as "HIJK1".
    word = _TOKEN.match(text, start).group() if start <= room else ""
    word = word.rstrip(".,;:!?\"')\u2026")
    letters = all(unicodedata.category(char)[0] in "LM" and char not in _NUMERALS
                  for char in word)
    if not (word and letters):
        return text[:best]
    # The loaded core may be an older kit's (see `_without_tags`): 0.46.1 says whether a figure
    # is parted and not where it begins, and a core before it says neither, so the word is cut.
    figure_start = getattr(_outside, "korean_figure_start", None)
    if figure_start is not None:
        figure = figure_start(text, room)
        if figure >= 0:  # "삼십 | 만원": the figure is left out, what is written before it stays
            return text[:max(best, figure)]
        return text[:room]
    figure_cut = getattr(_outside, "korean_figure_cut", None)
    if figure_cut is not None and figure_cut(text, room):
        return text[:best]
    return text[:room]


def _limit(limit: object, default: int | None) -> int | None:
    """`limit` as a whole number of characters; the function's own default for what is no
    number (a language tag given in its place, `float("inf")`), as `safety.speakable` does."""
    if limit is None or isinstance(limit, bool):
        return default if isinstance(limit, bool) else None
    try:
        return max(0, int(limit))  # type: ignore[call-overload]
    except (TypeError, ValueError, OverflowError):
        return default


def speakable_long(value: object, limit: int | None = None, *, lang: str | None = None,
                   lines: bool = False) -> str:
    """The whole of a longer outside text as words; "" for anything that is not text.

    `limit` bounds what was written, not what is said: a sign said in words does
    not cut a text that fit. A text that had to be cut ends with an ellipsis, and
    is cut between words: a number or a code too long for the limit is left out,
    never shortened.
    `limit=None` cuts nothing short of `MAX_LONG_TEXT` characters, of what was
    written and of what is said. A limit that is no number is taken as None.
    `lines=True` keeps the line breaks and the indentation; otherwise the answer is
    one line. `lang` is the language of the reply.
    """
    if not isinstance(value, str):
        return ""
    value = str.__str__(value)
    limit = _limit(limit, None)
    if limit is not None and not limit:
        return ""
    ceiling = MAX_LONG_TEXT if limit is None else min(MAX_LONG_TEXT, max(4 * limit, _ROOM))
    fits = limit is not None and len(value) <= limit
    cut = len(value) > ceiling
    if cut:
        # Never more than `MAX_LONG_TEXT` characters and the one after them, as before: what
        # `_shortened` looks at past the ceiling comes out of that, where there is any.
        value = _shortened(value[:MAX_LONG_TEXT + 1], ceiling)
    value = _without_comments(value)
    if lines:
        value = _without_tags(value, over_lines=True)
        kept: list[str] = []
        for raw in value.splitlines():
            said = _one_line(raw, lang)
            if said:
                indent = raw[:len(raw) - len(raw.lstrip(" \t"))].expandtabs(4)[:32]
                kept.append(indent + said)
            elif kept and kept[-1]:
                kept.append("")
        text = "\n".join(kept).rstrip("\n")
    else:
        text = _one_line(" ".join(value.split()), lang)
    if limit is None:
        if len(text) > MAX_LONG_TEXT:  # signs said in words ("<" as "less than") grew it
            text, cut = _addresses_out(_shortened(text, MAX_LONG_TEXT - 1)).rstrip(), True
        return text + _ELLIPSIS if cut and not text.endswith(_ELLIPSIS) else text
    room = max(limit, min(len(text), 8 * limit)) if fits else limit
    if len(text) <= room and not cut:
        return text
    head = _addresses_out(_shortened(text, room - 1))  # a cut must not leave one
    return head.rstrip(" \n,;:.-" + _ELLIPSIS) + _ELLIPSIS


def clean_data(value: object, limit: int = 500, *, lang: str | None = None,
               words: Collection[str] | None = None, lines: bool = False,
               depth: int = MAX_DEPTH) -> object:
    """A JSON-like value from outside with its strings cleaned by `speakable_long`.

    With `words=None`, every string is cleaned, and every key is looked at: a key
    that cleaning would change is left out with its value, so `"<b>title</b>"` cannot
    take the place of `"title"`. With `words`, only what is under those keys (a
    string, or every string and key of a list or dictionary there) is cleaned and
    everything else is left as written: name every key whose text is spoken or
    shown, because the others are not safe to say. Numbers, booleans and None are
    kept, tuples come back as lists, and anything else, or anything deeper than
    `depth`, is None. One key given as a string is a `TypeError`. A limit that is
    no number is taken as 500.
    """
    if isinstance(words, (str, bytes)):
        raise TypeError("words is a collection of keys, such as {'title'}, not one string")
    wanted = None if words is None else frozenset(words)
    limit = _limit(limit, 500)

    def read(item: object, chosen: bool, level: int) -> object:
        if item is None or isinstance(item, (bool, int, float)):
            return item
        if level > depth:
            return None
        if isinstance(item, str):
            if chosen:
                return speakable_long(item, limit, lang=lang, lines=lines)
            return item
        if isinstance(item, (list, tuple)):
            return [read(entry, chosen, level + 1) for entry in item]
        if isinstance(item, dict):
            if chosen:
                kept = {}
                for key, entry in item.items():
                    written = str(key)
                    if written not in kept and speakable_long(written, 120, lang=lang) == written:
                        kept[written] = read(entry, True, level + 1)
                return kept
            return {key: read(entry, key in wanted, level + 1) for key, entry in item.items()}
        return None

    return read(value, wanted is None, 0)


#: What shows nothing and cannot keep two letters apart for a reader: variation selectors,
#: fillers, the other ignorable code points and noncharacters. Format characters (zero-width,
#: soft hyphen, direction marks) are left out by category.
_UNSEEN = re.compile(
    "[\u034f\u115f\u1160\u17b4\u17b5\u180b-\u180f\u2065\u3164\ufe00-\ufe0f\uffa0"
    "\ufff0-\ufff8\ufffe\uffff\ufdd0-\ufdef\U000e0000-\U000e0fff]"
)


def matching_view(text: object) -> str:
    """`text` as a check of a skill's own should read it: invisible characters left
    out, then compatibility forms folded (NFKC). For looking, never for speaking:
    the cleaner keeps these characters, so "pass\\u200bword" is spoken as written.
    Of the text, `MAX_LONG_TEXT` characters are read, as by `speakable_long`."""
    return _folded(text[:MAX_LONG_TEXT]) if isinstance(text, str) else ""


def _folded(text: str) -> str:
    seen = "".join(char for char in _UNSEEN.sub("", text) if unicodedata.category(char) != "Cf")
    return unicodedata.normalize("NFKC", seen)


#: What OVOS's dialog renderer expands, "(a|b)" and "[x]", and what `str.format` reads.
_DIALOG_MARKS = re.compile(r"[()\[\]{}]")


def _kit_markup(value: object) -> bool:
    """Whether `value` is an `ssml.Speech`, whichever reading of that module made it."""
    return any(kind.__name__ == "Speech" and kind.__module__ == f"{__package__}.ssml"
               for kind in type(value).__mro__)


def dialog_safe(value: object, limit: int | None = _ROOM, *, lang: str | None = None,
                lines: bool = False) -> object:
    """Outside text as a value for a dialog line, whoever renders it.

    OVOS's own renderer expands `(a|b)` and `[x]` after filling the values in, so
    a few dozen groups in one answer exhaust the process, and some builds refuse
    a stray bracket or pipe. The value is cleaned, loses those marks, and is
    cleaned again until it holds none, because taking one out brings together
    what the cleaner saw apart. A skill's own `str` subclass is text like any
    other. What is not text (a number), and an `ssml.Speech` (a spelled-out
    code), is returned as it is, so it must not hold outside text. A limit that
    is no number (a language tag in its place) is taken as 2400.
    """
    if not isinstance(value, str) or _kit_markup(value):
        return value
    limit = _limit(limit, _ROOM)
    said = speakable_long(value, limit, lang=lang, lines=lines)
    for _ in range(4):
        bare = _DIALOG_MARKS.sub("", said).replace("|", " ").replace("://", " ")
        if bare == said:
            return said
        said = speakable_long(bare, max(4 * len(bare), _ROOM), lang=lang, lines=lines)
    # Not reached by any input known: only letters, digits and spaces are left.
    return " ".join("".join(char if char.isalnum() else " " for char in said).split())
