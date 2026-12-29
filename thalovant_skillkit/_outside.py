"""The core of the cleaner for outside text. Private: use `safety.speakable`, `safety.strip_markup`
and `ssml.strip_tags`. Stdlib only.

It is a module of its own so that a hub which still holds an older `safety` in memory gets the whole
of it when it reads a newer `ssml` from disk: nothing here depends on a name an older, already
loaded module might lack.

Two rules shape it.

* **The words are never rewritten to be inspected.** Brackets, tags, entities and addresses are
  looked for in a *view* of the text (`view`: compatibility forms folded, marks and invisible format
  characters left out), which remembers where each of its characters came from; only what is found
  is changed in the text itself. So Thai and Lao vowels, Chinese and Japanese punctuation, "½",
  "m²", joiners and emoji come back as they were written.
* **Every scan is linear.** The input may be hundreds of kilobytes of anything. A tag is looked for
  from each `<` only as far as the next `<`, unless a closed quoted value carries it further, and
  then it is a tag and the whole of it is consumed; a comment's end is searched for once.
"""
from __future__ import annotations

import html
import re
import unicodedata
from bisect import bisect_right
from collections.abc import Callable, Sequence
from functools import lru_cache

from . import _comparisons

#: Nothing beyond this many characters of a value is looked at by `speakable` and `strip_tags`,
#: and nothing longer comes out of `speakable`.
READ_AT_MOST = 2400
#: Tags are removed until nothing changes, and never more often than this.
MAX_TAG_PASSES = 8
#: Entities are read until nothing changes, and never more often than this.
MAX_ENTITY_PASSES = 8
#: What closes a text that was cut.
ELLIPSIS = "…"
#: Characters that are not an angle bracket but become one when a text is decomposed (NFKD) and
#: its combining marks dropped: "≮audio≯" folds to "<audio>". They mean "not less than" and "not
#: greater than", so they are dropped and never turned into words.
BRACKET_LIKE = frozenset("≮≯")


# -- looking without rewriting ----------------------------------------------------------------


# Code points a later reader may drop without a trace: noncharacters (the SSML escaper deletes
# U+FFFE and U+FFFF), fillers and the other "default ignorable" ones.
_IGNORABLE = re.compile(
    "[\u115f\u1160\u2065\u3164\uffa0\ufff0-\ufff8\ufdd0-\ufdef\U000e0000-\U000e0fff]"
)
# What XML cannot carry at all (`ssml` deletes it): never part of the words. As first and last
# code point of each run: most controls but tab, line feed and carriage return, the surrogates,
# U+FFFE and U+FFFF.
_NOT_XML_RUNS = ((0x00, 0x08), (0x0B, 0x0C), (0x0E, 0x1F), (0xD800, 0xDFFF), (0xFFFE, 0xFFFF))
_NOT_XML = re.compile(
    "[" + "".join(f"{chr(first)}-{chr(last)}" for first, last in _NOT_XML_RUNS) + "]"
)


def _noncharacter_at_a_plane_end(char: str) -> bool:
    return ord(char) & 0xFFFE == 0xFFFE


def _seen(char: str) -> bool:
    category = unicodedata.category(char)
    return not (category[0] == "M" or category in ("Cf", "Cs") or unicodedata.combining(char)
                or _IGNORABLE.match(char) or _noncharacter_at_a_plane_end(char))


@lru_cache(maxsize=8192)
def _plain(char: str) -> str:
    """How one character reads once folded (NFKD), without marks and characters that show
    nothing."""
    if not _seen(char):
        return ""
    return "".join(filter(_seen, unicodedata.normalize("NFKD", char)))


#: The longest text whose view is remembered: one cleaning asks for the same view many times.
_REMEMBERED = 4096


def view(text: str) -> tuple[str, Sequence[int]]:
    """`text` as a reader that folds it would see it, and the index in `text` of each character.
    The caller never changes what comes back."""
    text = str.__str__(text)  # a subclass may not be hashable: the words are what is cached
    if text.isascii():
        return text, range(len(text))
    return _recent_view(text) if len(text) <= _REMEMBERED else _view(text)


def _view(text: str) -> tuple[str, Sequence[int]]:
    parts: list[str] = []
    source: list[int] = []
    for index, char in enumerate(text):
        seen = char if char < "\x80" else _plain(char)
        if seen:
            parts.append(seen)
            source.extend([index] * len(seen))
    return "".join(parts), source


_recent_view = lru_cache(maxsize=32)(_view)


@lru_cache(maxsize=64)
def _viewed(words: tuple[str, ...]) -> tuple[str, ...]:
    """Fixed words as a view holds them, to be looked for in one."""
    return tuple("".join(map(_plain, word)) for word in words)


def _views(text: str) -> list[tuple[str, Sequence[int]]]:
    """`view(text)`, and after it, when it holds unassigned code points, the view without them:
    what a later reader that drops them would see (a mark or a format character newer than this
    Python's tables is one). Only what must never come out is looked for in the second, and
    always in both or in the second alone when that finds all the first would."""
    seen, source = view(text)
    if seen.isascii():
        return [(seen, source)]
    kept = [at for at, char in enumerate(seen)
            if char < "\x80" or unicodedata.category(char) != "Cn"]
    if len(kept) == len(seen):
        return [(seen, source)]
    return [(seen, source), ("".join(seen[at] for at in kept), [source[at] for at in kept])]


def _apply(text: str, edits: list[tuple[int, int, str]]) -> str:
    """`text` with each `(start, end, replacement)` made; `start == end` inserts."""
    if not edits:
        return text
    out: list[str] = []
    done = 0
    for start, end, replacement in sorted(edits, key=lambda edit: (edit[0], edit[1])):
        start = max(start, done)
        out.append(text[done:start])
        out.append(replacement)
        done = max(end, start)
    out.append(text[done:])
    return "".join(out)


# -- entities ---------------------------------------------------------------------------------

# What `html.unescape` reads, so that one reference at a time can be handed to it.
_ENTITY = re.compile(r"&(?:#[0-9]+;?|#[xX][0-9a-fA-F]+;?|[^\t\n\f <&#;]{1,32};?)")


def _entity(reference: str) -> str:
    """One reference read. A number too long for any character (`&#` and 5000 digits, which
    `int` refuses with a `ValueError`) is the replacement character."""
    if reference.startswith("&#"):
        mark = "x" if reference[2:3] in ("x", "X") else ""
        digits = reference[2 + len(mark):].rstrip(";").lstrip("0")
        if len(digits) > 8:
            return "�"
        reference = f"&#{mark}{digits or '0'};"
    return html.unescape(reference)


def _references(text: str) -> list[tuple[int, int, str]]:
    seen, source = view(text)
    if "&" not in seen:
        return []
    edits = []
    for match in _ENTITY.finditer(seen):
        written = match.group()
        said = _entity(written)
        if said == written:
            continue
        # A name without its `;` is read from the start of a longer run ("&amp" in "&ampxyz"):
        # the rest comes back as the view had it, and must be left as the text has it.
        kept = 0
        while kept < min(len(said), len(written) - 1) and said[-1 - kept] == written[-1 - kept]:
            kept += 1
        last = match.end() - 1 - kept
        said = said[:len(said) - kept]
        if not written.startswith("&#") and seen[last] != ";" \
                and _GOES_ON.match(seen, last + 1):
            # "R&ltd.", "?x&gtm=1", "&copycat": a reader of attributes leaves these as written.
            # So they are left; only a bracket that would still be read from one is acted on.
            if said not in ("<", ">"):
                continue
            # "&lt5" is "<5": a figure after it goes on no name.
            if not (seen[last + 1].isdecimal()
                    or _spells_a_tag(seen, said, match.start(), last + 1)):
                after = source[match.start()] + 1
                edits.append((after, after, " "))  # no reader finds a name here now
                continue
        edits.append((source[match.start()], source[last] + 1, said))
    return edits


_GOES_ON = re.compile(r"[A-Za-z0-9=]")
_NAMED_HERE = re.compile(r"[A-Za-z][A-Za-z0-9:\-]{0,30}")
_TAG_BEFORE = re.compile(r"(?:<|&lt;?)/?([A-Za-z][A-Za-z0-9:\-]{0,30})\Z")


def _spells_a_tag(seen: str, bracket: str, start: int, rest: int) -> bool:
    """Whether the bracket a name without its `;` gives, at `seen[start]`, opens or closes a tag:
    `&ltbreak`, or the `&gt` of `<b&gt`, `/&gt` and `x='1'&gt`."""
    if bracket == "<":
        named = _NAMED_HERE.match(seen, rest)
        if not named or seen[named.end():named.end() + 1] == "=":
            return False
        name = named.group().lower()
        return name in KNOWN_TAGS or name.startswith("amazon:")
    if start and seen[start - 1] in "/\"'":
        return True
    named = _TAG_BEFORE.search(seen, max(0, start - 40), start)
    return bool(named) and named.group(1).lower() in KNOWN_TAGS


def unescape(text: str) -> str:
    """`text` with its HTML entities read until none is left, so that reading it again changes
    nothing: `&amp;lt;b&amp;gt;` is the tag it becomes in a reader that decodes twice. Nested deeper
    than `MAX_ENTITY_PASSES`, what is left is broken after its `&`. Never raises."""
    for _ in range(MAX_ENTITY_PASSES):
        edits = _references(text)
        if not edits:
            return text
        text = _apply(text, edits)
    return _apply(text, [(start + 1, start + 1, " ") for start, _, _ in _references(text)])


# -- tags -------------------------------------------------------------------------------------

#: SSML, and the HTML tags outside text is likely to hold. Only a name here is believed with a
#: space after its `<`, or with bare words for attributes: many are also ordinary words.
KNOWN_TAGS = frozenset(
    """a abbr acronym address applet area article aside audio b base bdi bdo big blink blockquote
    body br break button canvas caption center cite code col colgroup data datalist dd del desc
    details dfn dialog dir div dl dt em embed emphasis fieldset figcaption figure font footer form
    frame frameset h1 h2 h3 h4 h5 h6 head header hr html i iframe img input ins kbd label lang
    legend lexicon li link main map mark marquee media menu meta metadata meter nav noframes
    noscript object ol optgroup option output p par param phoneme picture pre progress prosody q rp
    rt ruby s samp say-as script section select sentence seq small source span speak strike strong
    style sub summary sup svg table tbody td template textarea tfoot th thead time title token tr
    track tt u ul var video voice w wbr math paragraph""".split()
)

#: The attributes that, with their tag's name, make an unquoted `name=value` markup beyond doubt.
_OWN_ATTRIBUTES = {
    "a": "href target rel name",
    "audio": "src clipbegin clipend speed repeatcount soundlevel preload",
    "break": "time strength",
    "embed": "src",
    "emphasis": "level",
    "font": "color size face",
    "iframe": "src",
    "img": "src alt width height onerror onload",
    "script": "src",
    "source": "src",
    "video": "src",
    "lang": "xml:lang name",
    "mark": "name",
    "phoneme": "alphabet ph",
    "prosody": "rate volume pitch contour range duration",
    "say-as": "interpret-as format detail",
    "speak": "version xml:lang xmlns",
    "sub": "alias",
    "voice": "xml:lang name gender language",
    "w": "role",
}
_TAG_ATTRIBUTES = {name: frozenset(own.split()) for name, own in _OWN_ATTRIBUTES.items()}
_AMAZON_ATTRIBUTES = frozenset(
    "name phonation vocal-tract-length volume frequency duration".split()
)
_BOOLEAN_ATTRIBUTES = frozenset(
    """async autoplay checked compact controls default defer disabled hidden ismap itemscope loop
    multiple muted novalidate nowrap open playsinline readonly required reversed selected""".split()
)

_SPACE = re.compile(r"\s*")
_SEPARATOR = re.compile(r"[\s/]*")
_NAME = re.compile(r"[A-Za-z_:][A-Za-z0-9_:.\-]*")
_ATTRIBUTE = re.compile(r"[\w:.\-]+")
_UNQUOTED = re.compile(r"[^\s<>\"']*")
_BRACKET = re.compile(r"[<>]")
_BRACKET_OR_SPACE = re.compile(r"[<>\s]")
_DECLARATION = re.compile(
    r"\[|(?:doctype|element|entity|attlist|notation)(?![A-Za-z])", re.IGNORECASE
)


class _Comments:
    """Where the next `-->` is, searched for once: a text of ten thousand `<!--` and no end is
    otherwise read ten thousand times."""

    def __init__(self, seen: str):
        self.seen = seen
        self.found: int | None = None

    def end(self, start: int) -> int:
        if self.found is None or 0 <= self.found < start:
            self.found = self.seen.find("-->", start)
        return self.found + 3 if self.found >= 0 else -1


def _accented(text: str, first: int, last: int) -> bool:
    """Whether the name written from `text[first]` to `text[last]` holds a letter that only a
    view without accents reads as ASCII."""
    for index in range(first, min(last + 2, len(text))):
        char = text[index]
        if char.isascii():
            continue
        if unicodedata.category(char)[0] == "M":
            return True
        if index <= last and _plain(char) \
                and not unicodedata.normalize("NFKC", char).isascii():
            return True
    return False


def _tag_end(text: str, seen: str, source: Sequence[int], start: int,
             comments: _Comments) -> int:
    """The end of the tag that begins at `seen[start]` (a `<`), or -1 when it begins none.

    A tag is: `<|...|>`; a comment, `<!DOCTYPE ...>`, `<![...]>` or `<?...?>`; `<name>`,
    `</name ...>`, `<name/>` with nothing between the `<` and the name; `<name attributes>` whose
    attributes are markup (a quoted value, an attribute of that tag's own, or for a known tag only
    values and boolean words); the same left unclosed when it is that clearly markup; a link or
    an address in brackets. With a space after the `<` (`< alpha level = 0.05`) the name must be
    a known tag *and* what follows unmistakably its own (`< break time=1s>`, `< br />`,
    `< /speak >`): otherwise the sign is a comparison.
    """
    length = len(seen)
    at = start + 1
    if at >= length:
        return -1
    first = seen[at]
    if first == "|":
        found = _BRACKET.search(seen, at + 1)
        if found and found.group() == ">" and seen[found.start() - 1] == "|" \
                and found.start() - 1 > at:
            return found.end()
        return -1
    # A comment, a declaration or an instruction ends at its own end (`-->`, `>`), as a browser
    # reads it: a `<` inside it starts nothing. Left unclosed, it hides the rest of the text from
    # whatever reads it as markup, so it is taken off to the end, never left as words.
    if first == "!":
        if seen.startswith("<!--", start):
            end = comments.end(start + 4)
            return length if end < 0 else end
        if _DECLARATION.match(seen, at + 1):
            end = seen.find(">", at + 1)
            return length if end < 0 else end + 1
        return -1
    if first == "?":
        if at + 1 < length and seen[at + 1].isalpha():
            end = seen.find(">", at + 1)
            return length if end < 0 else end + 1
        return -1

    here = _SPACE.match(seen, at).end()
    spaced = here > at
    closing = here < length and seen[here] == "/"
    if closing:
        after = _SPACE.match(seen, here + 1).end()
        spaced = spaced or after > here + 1
        here = after
    named = _NAME.match(seen, here)
    if not named:
        return -1
    # "<été>" and "<Pokémon>" are words in brackets: a view without accents must not make tags
    # of them.
    if not text.isascii() and _accented(text, source[here], source[named.end() - 1]):
        return -1
    name = named.group().lower()
    position = named.end()
    amazon = name.startswith("amazon:")
    known = amazon or name in KNOWN_TAGS
    if spaced and not known:
        return -1

    if closing:
        after = _SPACE.match(seen, position).end()
        if known and after < length and seen[after] == ">":
            return after + 1
        if not spaced:
            found = _BRACKET.search(seen, position)
            if found and found.group() == ">":
                return found.end()
    elif not spaced:
        found = _BRACKET_OR_SPACE.search(seen, position)
        if found and found.group() == ">":
            inside = seen[here:found.start()]
            if "://" in inside or "@" in inside:  # <https://...>, <name@host>
                return found.end()

    own = _AMAZON_ATTRIBUTES if amazon else _TAG_ATTRIBUTES.get(name, frozenset())
    attributes = strong = bare_word = after_quote = False
    first_quoted: bool | None = None
    taken = position  # the end of the values and boolean words before any other bare word
    carried = 0  # the end of the last value that is markup beyond doubt
    closed = -1
    while True:
        here = _SEPARATOR.match(seen, position).end()
        if here >= length:
            break
        if seen[here] == ">":
            closed = here
            break
        if here == position and not after_quote:
            break
        found = _ATTRIBUTE.match(seen, here)
        if not found:
            break
        key = found.group().lower()
        position = found.end()
        equals = _SPACE.match(seen, position).end()
        after_quote = False
        attributes = True
        if equals < length and seen[equals] == "=":
            value = _SPACE.match(seen, equals + 1).end()
            quoted = value < length and seen[value] in "\"'"
            quote_end = seen.find(seen[value], value + 1) if quoted else -1
            # With a space after the `<` nothing is carried over another `<`: such a tag may
            # still turn out to be none, and a scan that fails must stay short.
            if quote_end >= 0 and spaced and seen.find("<", value, quote_end) >= 0:
                quote_end = -1
            if quote_end >= 0:
                position = quote_end + 1
                after_quote = True
                if not spaced:
                    strong = True
                    carried = position
            elif quoted:
                position = value  # a quote that never closes: an empty value
            else:
                position = _UNQUOTED.match(seen, value).end()
            if key in own and not bare_word:
                strong = True
                carried = position
            if first_quoted is None:
                first_quoted = quoted
            if not bare_word:
                taken = position
        else:
            if first_quoted is None:
                first_quoted = False
            if key in _BOOLEAN_ATTRIBUTES:
                if not bare_word:
                    taken = position
            else:
                bare_word = True

    if closed >= 0:
        self_closing = seen[closed - 1] == "/"
        if not attributes:
            return closed + 1 if not spaced or (self_closing and known) else -1
        if strong:
            return closed + 1
        if not spaced and known and (not bare_word or self_closing):
            return closed + 1
        return -1
    if not attributes or not (strong or (not spaced and known and first_quoted)):
        return -1
    end = max(taken, carried)
    return end + 1 if end < length and seen[end] == "/" else end


def _without_negations(text: str, seen: str, source: Sequence[int]) -> str:
    """`seen` with the "not less than" and "not greater than" signs masked: they open and close
    no tag."""
    if text.isascii():
        return seen
    chars = list(seen)
    for match in _BRACKET.finditer(seen):
        index = source[match.start()]
        if text[index] in BRACKET_LIKE or text[index + 1:index + 2] == "\u0338":
            chars[match.start()] = "\x01"
    return "".join(chars)


#: A line break or tab written out, as a reply escaped twice leaves it: "\\n", "\\\\r".
# Looked for from the start of a run of backslashes only, so a long run is read once.
_WRITTEN_BREAK = re.compile(r"(?<!\\)\\++[nrt]")


def _breaks_as_spaces(seen: str) -> str:
    """`seen` with each written break as the space a later reader may make of it, the same
    length. Only for looking: the text keeps what it has."""
    if "\\" not in seen:
        return seen
    return _WRITTEN_BREAK.sub(lambda match: " " * len(match.group()), seen)


def _strip_tags_once(text: str) -> str:
    seen, source = view(text)
    seen = _without_negations(text, seen, source)
    broken = _breaks_as_spaces(seen)
    two_readings = broken != seen  # asked once: asked for every tag, it was quadratic
    comments = _Comments(seen)
    edits = []
    start = seen.find("<")
    while start >= 0:
        end = _tag_end(text, seen, source, start, comments)
        if two_readings:
            # `<a\\nhref=...>` is the tag it is with a real line break; the longer reading holds.
            end = max(end, _tag_end(text, broken, source, start, comments))
        if end > start:
            edits.append((source[start], source[end - 1] + 1, " "))
            start = seen.find("<", end)
        else:
            start = seen.find("<", start + 1)
    return _apply(text, edits)


# -- comparisons ------------------------------------------------------------------------------
# A sign is said in words only where a number stands right next to it. What else a sign may be
# there for (a label, a menu path, a sentence about a normal value) is not guessed at: an angle
# bracket is then dropped, and "≤" and "≥" are left as written.

_DASHES = "-\u2212\u2010\u2011\u2012\u2013\u2014\u2015"
#: Dashes no arrow is typed with.
_LONG_DASHES = "\u2010\u2011\u2012\u2013\u2014\u2015"
#: "About", written as a mark.
_APPROXIMATELY = "~≈∼〜⁓≃≅≒"
_CURRENCY_SIGNS = "$€£¥₹₩₽¢₺₫₪฿₱₦₴₸₮₲₵₡"
_CURRENCY_CODES = frozenset(
    """AED ARS AUD BDT BGN BRL CAD CHF CLP CNY COP CZK DKK DZD EGP EUR GBP HKD HUF IDR ILS INR ISK
    JPY KES KRW KWD LKR MAD MXN MYR NGN NOK NPR NZD PEN PHP PKR PLN QAR RON RSD RUB SAR SEK SGD
    THB TND TRY TWD UAH USD VND ZAR Rs Rs.""".split()
)
#: Quotes and markdown marks a writer puts around a number.
_MARKDOWN = "*_`"
_OPENING_MARKS = "([{\uff08\"'“‘„‚«‹「『【〔《〈”’»›"
_CLOSING_MARKS = ")]}\uff09\"'”’“‘»›«‹」』】〕》〉"
# One thing that may stand between a sign and its number: a sign of the number's own, "about", a
# currency, "pH", or a mark around it. A hyphen or an en dash is a number's sign only when it is
# written against what follows; a longer dash is punctuation.
_BETWEEN = re.compile(
    "[" + re.escape(_MARKDOWN + _OPENING_MARKS + _APPROXIMATELY + "+±∓\u2212") + "]"
    + "|[-\u2010\u2011\u2012\u2013](?=[^ \t\r\n])"
    + "|[A-Z]{0,3}[" + re.escape(_CURRENCY_SIGNS) + "]"
    + r"|(?:Rs\.|pH|" + "|".join(sorted(_CURRENCY_CODES - {"Rs."}, key=len, reverse=True))
    + ")(?![A-Za-z])"
)
#: The most such things between a sign and its number.
_MOST_BETWEEN = 4
_A_NUMBER = re.compile(r"[.,]?\d|∞")


# Spaces that keep to their line. A sign and what it compares with are on one line: a number on
# the next line belongs to that line's words ("Score >" above "60 people attended.").
_SPACE_ON_THE_LINE = re.compile("[^\\S\r\n\u2028\u2029]*")


def _past_spaces(seen: str, at: int) -> int:
    return _SPACE.match(seen, at).end()  # type: ignore[union-attr]


def _along_the_line(seen: str, at: int) -> int:
    """Where the spaces from `seen[at]` on end, without passing a line break."""
    return _SPACE_ON_THE_LINE.match(seen, at).end()  # type: ignore[union-attr]


def _scan_after(seen: str, at: int) -> tuple[int, int]:
    """Where what may stand between a sign ending at `seen[:at]` and its number ends, on the
    sign's line, and how many quotes and brackets open in it."""
    at = _along_the_line(seen, at)
    opened = 0
    for _ in range(_MOST_BETWEEN):
        between = _BETWEEN.match(seen, at)
        if not between or _A_NUMBER.match(seen, at):
            break
        opened += seen[at] in _OPENING_MARKS
        at = _along_the_line(seen, between.end())
    return at, opened


def _number_after(seen: str, at: int) -> tuple[int, int]:
    """Where the number begins that stands right after `seen[:at]` (-1: none does), and how many
    quotes and brackets open before it."""
    at, opened = _scan_after(seen, at)
    return (at, opened) if _A_NUMBER.match(seen, at) else (-1, 0)


# What the word before a sign does not run back past; "," and ":" only inside a figure.
_BOUNDS = frozenset("<>≤≥=;|([{\uff08\"“‘„‚«‹「『【〔《〈")
#: The longest word a number is looked for in.
_LONGEST_WORD = 40


_LINE_BREAK = re.compile("[\r\n\u2028\u2029]")
# A title in angle brackets, said as it is: its number is part of its name, not a value compared.
_TITLE_PAIR = re.compile(
    r"<(?![\s=<>])(?=[^<>\r\n]{0,80}?[^\W\d_])[^<>\r\n]{1,80}(?<![\s=])>(?![=>]|\s*[.,]?\d)"
)


def _back_over_spaces(seen: str, at: int) -> int:
    while at and seen[at - 1].isspace():
        at -= 1
    return at


def _word_start(seen: str, end: int) -> int:
    start = end
    while start and end - start <= _LONGEST_WORD:
        char = seen[start - 1]
        if char.isspace() or char in _BOUNDS \
                or (char in ",:" and not seen[max(0, start - 2):start - 1].isdecimal()):
            break
        start -= 1
    return start


# "e", "e+" or "e-" after a digit, as in "1e-3".
_EXPONENT_BEFORE = re.compile(r"\d[eE][+\-−]?\Z")
# What holds a figure together, between two of its digits.
_IN_A_FIGURE = frozenset(".,:/'’^×*~〜-–—−")


def _is_a_number(word: str, units: tuple[str, ...]) -> bool:
    """Whether `word` ends in a number, alone or with its unit written against it ("$5", "5mg",
    "5-10", "10万", "超过5元"). The last figure of the word decides: before it stands nothing, a
    sign or a currency, or writing without spaces; after it a unit. "H2O", "v1.2", "COVID-19"
    and a number that a full stop follows are not."""
    if not word or len(word) > _LONGEST_WORD:
        return False
    last = len(word)
    while last and not (word[last - 1].isdecimal() or word[last - 1] == "∞"):
        last -= 1
    if not last:
        return False
    start = last - 1
    while start:
        between = word[start - 1] in _IN_A_FIGURE \
            and word[max(0, start - 2):start - 1].isdecimal()
        if between or word[start - 1].isdecimal():
            start -= 1
            continue
        exponent = _EXPONENT_BEFORE.search(word, max(0, start - 3), start)
        if not exponent:
            break
        start = exponent.start() + 1  # "1e-3": on to the digit before the "e"
    if start and word[start - 1] in ".," and (start == 1 or not word[start - 2].isalnum()):
        start -= 1  # ".5"
    at = 0
    for _ in range(_MOST_BETWEEN):
        between = _BETWEEN.match(word, at)
        if not between or between.end() > start:
            break
        at = between.end()
    if at < start and not _unspaced_letter(word[start - 1]):
        return False
    tail = word[last:].rstrip(_MARKDOWN + _CLOSING_MARKS)
    if tail[-1:] and tail[-1] in ".,:;!?。、":
        return False
    if any(map(_unspaced_letter, tail)):
        # One counter ("5元", "5분") or a unit the kit knows, not words written on after it.
        return len(unicodedata.normalize("NFC", tail)) == 1 or tail in units \
            or tail in _viewed(_comparisons.UNSPACED_UNITS)
    return True


def _number_before(seen: str, first: int, units: tuple[str, ...]) -> bool:
    """Whether a number, with its unit, stands right before `seen[first]`, on its line."""
    at = _back_over_spaces(seen, first)
    if _LINE_BREAK.search(seen, at, first):
        return False  # "> at most 4 g\n> per day": a quote mark, not a comparison with "4 g"
    enclosed = False
    for _ in range(_MOST_BETWEEN):
        if not at or seen[at - 1] not in _MARKDOWN + _CLOSING_MARKS:
            break
        enclosed = enclosed or seen[at - 1] not in _MARKDOWN
        at = _back_over_spaces(seen, at - 1)
    for _ in range(3):  # units written apart: "5 mg", "5 million euros"
        start = _word_start(seen, at)
        word = seen[start:at]
        if not (word in _CURRENCY_CODES or (len(word) == 1 and word in _CURRENCY_SIGNS)
                or _is_a_unit(word, units, seen, at)):
            break
        at = _back_over_spaces(seen, start)
    start = _word_start(seen, at)
    if not _is_a_number(seen[start:at], units):
        return False
    if not enclosed:
        return True
    # "(5) >" and "“5” >": the mark that closed must have opened right at the number, or what
    # stands before the sign is a remark that happens to end in one ("(see page 5) >").
    opened = _back_over_spaces(seen, start)
    return bool(opened) and seen[opened - 1] in _OPENING_MARKS


def _negated(text: str, index: int) -> bool:
    """Whether the sign at `text[index]` is struck through ("not less than")."""
    if text[index] in BRACKET_LIKE or "\u0338" in unicodedata.normalize("NFD", text[index]):
        return True
    after = index + 1
    while after < len(text) and unicodedata.category(text[after]) in ("Cf", "Mn"):
        if text[after] == "\u0338":
            return True
        after += 1
    return False


# A tag a service neutralised: "‹br>", "‹/speak>", "‹audio src='x'>". Only a span of that
# shape: a "‹" in running text ("p‹alpha ...; if p > 5") silences nothing.
_NEUTRALISED = re.compile(
    r"‹/?[A-Za-z][\w:.\-]*+"
    r"(?:(?:\s++[A-Za-z_:][\w:.\-]*+\s*+=\s*+"
    r"(?:\"[^\"<>‹›]*+\"|'[^'<>‹›]*+'|[^\s\"'<>‹›=]++))++\s*+/?+"
    r"|(?:\s*+/)?+)>"
)


def _neutralised(seen: str) -> set[int]:
    """The `>` that closes a neutralised tag."""
    return {match.end() - 1 for match in _NEUTRALISED.finditer(seen)}


def _titles(seen: str) -> set[int]:
    """Both brackets of a title that starts with or holds a number: "<7번방의 선물>",
    "<3 idiots>". Words inside, no space against either bracket, and no number after."""
    return {at for match in _TITLE_PAIR.finditer(seen) for at in (match.start(), match.end() - 1)}


def _before(seen: str, index: int) -> int:
    """The last character before `index` on the same line that is not a space, or -1."""
    at = index - 1
    while at >= 0 and seen[at].isspace():
        if seen[at] in "\r\n":
            return -1
        at -= 1
    return at


def _after_a_space(seen: str, index: int) -> bool:
    return index <= 0 or seen[index - 1].isspace()


def _heart(seen: str, at: int) -> bool:
    """Whether the `<3` at `at` is a heart: "love <3" and "love you <3" at the end of the text.
    Anywhere else, alone too, it is "less than 3": a value cleaned on its own."""
    return bool(_HEART_ENDS.match(seen, at + 2)) \
        and bool(_LOVED.search(seen[max(0, at - 16):at]))


_HEART_ENDS = re.compile(r"[^\w%°<>]{0,12}\Z")
_LOVED = re.compile(r"(?<!\w)love(?: (?:you|u|ya))? ?\Z", re.IGNORECASE)
_SPACED_EQUALS = re.compile(r" {1,2}=(?![=>])")
# ">_<", ">:(": the first bracket of a face.
_FACE = re.compile(r"[_.:;'o\-]{1,2}[<>()^]")
#: What a compared word may stand behind, on the far side of a sign whose number is before it.
_OPENING = re.compile(
    "[" + re.escape(_MARKDOWN + _OPENING_MARKS + _APPROXIMATELY + "+±|." + _DASHES) + "]{0,4}"
)
#: Symbols a compared value may begin with ("5 > √x"), beside letters and digits. "≤" and "≥"
#: are among them: such a sign may itself be said, and what is decided here must not depend on
#: whether it has been.
_VALUE_SYMBOLS = "√∛×·∑∏∫∂∇Δµμ°#%‰∅≤≥"


def _a_value_after(seen: str, at: int) -> bool:
    """Whether something to compare with stands after `seen[:at]`, on the same line."""
    at = _OPENING.match(seen, _along_the_line(seen, at)).end()  # type: ignore[union-attr]
    return at < len(seen) and (seen[at].isalnum() or seen[at] in _VALUE_SYMBOLS
                               or unicodedata.category(seen[at]) == "Sc")


def _comparison(text: str, seen: str, source: Sequence[int], at: int, units: tuple[str, ...],
                french: bool) -> tuple[int, int, str, int, int] | None:
    """The comparison written with the bracket `seen[at]`: where it starts and ends, which of
    `<`, `>`, `<=`, `>=` it says, where the number after it begins (-1: the number is before
    it) and how many marks open before that number. None when it is not to be said: no number
    stands next to it, or it is an arrow, a run, a face or a tag that was cut off.
    """
    length = len(seen)
    sign = seen[at]
    first, end = at, at + 1
    previous = seen[at - 1] if at else ""
    negated = _negated(text, source[at])
    if previous and previous in "<>":
        return None
    doubled = end < length and seen[end] == sign  # "p << 0.05": much less than
    if doubled:
        end += 1
        if seen[end:end + 1] == sign:
            return None
    if seen.startswith("/=", end):  # ">/=" and "</="
        sign, end = sign + "=", end + 2
    elif end < length and seen[end] == "=" and source[end] != source[at]:
        sign, end = sign + "=", end + 1
    else:
        apart = _SPACED_EQUALS.match(seen, end)
        if apart:  # "x < = 5"
            sign, end = sign + "=", apart.end()
    following = seen[end] if end < length else ""
    if following and following in "<>=|":
        return None
    if following and following in _DASHES:
        after = seen[end + 1:end + 2]
        if not after or after.isspace() or after in _DASHES:
            return None  # "<-", "<--"
    if at >= 2 and seen[at - 2] in "<>^" and previous in "_.:;'o":
        return None  # the second bracket of a face
    if sign == ">" and _FACE.match(seen, end):
        return None
    left = _before(seen, at)
    if left >= 0 and seen[left] in "<>":
        return None  # "< >": a sign beside another compares nothing
    number, opened = _number_after(seen, end)
    turned = False
    if previous == "=":
        if sign[0] == ">":
            return None  # "=>" is an arrow
        if sign == "<":
            first, sign = at - 1, "<="  # "=<"
    elif previous == "!" and len(sign) == 1 and _after_a_space(seen, at - 1) \
            and (following.isspace() or not french):  # French spaces its "!": "Attention !>60"
        first, turned = at - 1, True  # "x !> 5"; "Caution!>60" is only an exclamation
    elif previous and previous in _DASHES \
            and not (number >= 0 and (sign[0] == "<" or previous in _LONG_DASHES)):
        return None  # "->"; "25-<30" is a range, and "5 mg—>10" a dash before a value
    if sign == "<" and end == at + 1 and _after_a_space(seen, at):
        named = _NAME.match(seen, end)
        if named and named.group() in KNOWN_TAGS:
            after_name = _past_spaces(seen, named.end())
            if after_name >= length or seen[after_name] in "<>":
                return None  # "a word <b": a tag that was cut off
    if number < 0:
        if not (_number_before(seen, first, units) and _a_value_after(seen, end)):
            return None
        if doubled and not (left >= 0 and left < at - 1 and following.isspace()):
            return None  # "<<EOF"
        if previous == "|" and sign == ">" and _after_a_space(seen, at - 1):
            return None  # "|> next"
    elif sign == "<" and end == at + 1 and following == "3" and _heart(seen, at):
        return None
    if negated or turned:  # "not greater than 5" is "at most 5"
        if len(sign) > 1:
            return None
        sign = ">=" if sign == "<" else "<="
    return first, end, sign, number, opened


# -- after the value --------------------------------------------------------------------------

# A figure: digits and what holds them together ("1,000", "10:30", "5-10", "10^6", "5 x 10",
# "1.5e-3"). A dash with spaces around it is punctuation: it ends the figure.
_FIGURE = re.compile(
    r"(?:[.,]?+\d++|∞)"
    r"(?:(?:[.,:/'’^×*x~〜\-–—−]|\s?+×\s?+)[+\-−]?+\d++|[eE][+\-−]?+\d++)*+"
)
# "1 000" is one number and "200 100mg" two: which, a reader cannot tell.
_SPACED_GROUP = re.compile(r"[ ]\d{3}(?!\d)")
# What is written against it, up to a space, punctuation or another digit: a unit, a counter, a
# particle.
_ATTACHED = re.compile(r"[^\s\d<>≤≥,;:!?()\[\]{}\"“”«»‹›「」『』【】。、！？।॥|=]*+")
# "m2", "kg/m2": a power written as a digit after a unit.
_SQUARED = re.compile(r"(?<=[A-Za-z])[23](?!\d)")
_GAP = re.compile(r"[ ]{1,3}")
_UNIT_SYMBOLS = (
    r"°\s?[CFK]?|%|‰|(?:km|cm|mm|m|kg|mg|[µμ]g|g|ml|mL|L|ms|s|min|h|[KMGT]B|[kMG]?Hz|kW|W|V"
    r"|mA|A|dB|ppm|hPa|kPa|mmHg|mmol|mol|IU|U|kcal|mph)(?:/[A-Za-zµμ]{1,6})?[23]?|[$€£¥₹₩]"
)
_UNIT = re.compile(rf"(?:{_UNIT_SYMBOLS})")
#: Korean particles that may be written against a quantity.
_PARTICLES = ("이면", "이고", "이며", "이다", "에서", "부터", "까지", "으로", "인", "의", "을",
              "를", "은", "는", "이", "가", "에", "로")
#: The most letters a view holds for one Korean syllable.
_ONE_SYLLABLE = 3


@lru_cache(maxsize=1)
def _particles() -> tuple[str, ...]:
    return tuple("".join(map(_plain, word)) for word in _PARTICLES)


@lru_cache(maxsize=64)
def _unit_words(row: str) -> tuple[str, ...]:
    """The language's unit and number words, and the ones every language writes, as a view
    holds them; longest first."""
    words = (*_comparisons.UNIT_WORDS.get(row, ()), *_comparisons.EVERY_UNIT_WORD)
    return tuple(sorted(("".join(map(_plain, word)) for word in words), key=len, reverse=True))


def _is_a_unit(token: str, units: tuple[str, ...], seen: str, end: int) -> bool:
    """A unit symbol or word, alone or with a particle against it. A one-syllable particle is
    believed only after a unit of two syllables or more: "원인" and "주의" are words. "일"
    before "때" or "경우" is "when it is", not a day. `end` is where `token` ends in `seen`."""
    bare = token.rstrip(".")
    if bare in _viewed(("일",)):
        if seen[end:end + 12].lstrip().startswith(_viewed(("때", "경우"))):
            return False
    if _UNIT.fullmatch(bare):
        return True
    if any(bare.endswith(particle) and _UNIT.fullmatch(bare[:-len(particle)])
           for particle in _particles()):  # "100 mg/dL이면"
        return True
    for unit in units:
        if bare == unit:
            return True
        rest = bare[len(unit):]
        if bare.startswith(unit) and rest in _particles() \
                and (len(unit) > _ONE_SYLLABLE or len(rest) > _ONE_SYLLABLE):
            return True
    return False


_ENDS_IN_A_SYMBOL = re.compile(r"[0-9](?:°?[CFK]|[A-Za-zµμ]{1,5}(?:/[A-Za-z]{1,6})?)\Z")


def _ends_a_quantity(text: str, units: tuple[str, ...]) -> bool:
    return bool(text) and (text[-1].isdecimal() or text[-1] in "%°"
                           or (_ENDS_IN_A_SYMBOL.search(text) is not None)
                           or _UNIT.fullmatch(text.rsplit(" ", 1)[-1]) is not None
                           or any(text.endswith(unit) for unit in units))


def _word_end(seen: str, at: int) -> int:
    """Where the word written from `seen[at]` ends, powers of its units taken ("kg/m2")."""
    while True:
        at = _ATTACHED.match(seen, at).end()  # type: ignore[union-attr]
        power = _SQUARED.match(seen, at)
        if not power:
            return at
        at = power.end()


def _begins_with_a_unit(token: str, units: tuple[str, ...]) -> bool:
    """Whether `token` is a unit with writing against it ("kg당")."""
    symbol = _UNIT.match(token)
    if symbol and not token[symbol.end():symbol.end() + 1].isascii():
        return True
    return any(token != unit and token.startswith(unit) for unit in units)


def _second_part(seen: str, end: int, at: int, row: str) -> int:
    """The end of the second part, written from `seen[at]`, of the value that ends at `seen[end]`
    ("1시간 30분", "2 लाख 50 हज़ार"): its figure and its unit, at most a space apart. -1 when it
    is none: another number is another quantity. Further parts written against it are taken with
    it, and a number against the last that is no part makes it none."""
    unit = _paired(seen, end, at, row)
    while unit >= 0:
        last = _word_end(seen, unit)
        if not seen[last:last + 1].isdecimal():
            return last
        unit = _paired(seen, last, last, row)
    return -1


def _paired(seen: str, end: int, at: int, row: str) -> int:
    """Where the unit begins of a figure at `seen[at]` that pairs with the unit ending at
    `seen[end]`, or -1."""
    figure = _FIGURE.match(seen, at)
    if not figure:
        return -1
    unit = figure.end() + (seen[figure.end():figure.end() + 1] == " ")
    for first, seconds in _compounds(row):
        if seen.endswith(first, 0, end) and seen.startswith(seconds, unit):
            return unit
    return -1


@lru_cache(maxsize=64)
def _compounds(row: str) -> tuple[tuple[str, tuple[str, ...]], ...]:
    return tuple((_viewed((first,))[0], _viewed(seconds))
                 for first, seconds in _comparisons.COMPOUND_UNITS.get(row, {}).items())


def _value_end(seen: str, number: int, opened: int, row: str) -> tuple[int, bool] | None:
    """Where the value ends whose number begins at `seen[number]`, behind `opened` quotes or
    brackets: the figure, what is written against it, the marks around it and its units
    ("**60** °C", "$5 million", "1시간 30분"). And whether the words go against what follows (a
    Korean particle: "200 초과이면"). Nothing else is taken, so that the words never pass on to
    another quantity. None when there is no safe place: a number is written against the value
    ("5kg당2알"), or three digits stand a space after its figure ("200 100mg").
    """
    units = _unit_words(row)
    end = _FIGURE.match(seen, number).end()  # type: ignore[union-attr]
    if _SPACED_GROUP.match(seen, end):
        return None
    while True:
        end = _word_end(seen, end)
        if end >= len(seen) or not seen[end].isdecimal():
            break
        end = _second_part(seen, end, end, row)
        if end < 0:
            return None
    closed = 0
    for _ in range(opened):
        if end < len(seen) and seen[end] in _CLOSING_MARKS:
            end += 1
            closed += 1
    while True:
        gap = _GAP.match(seen, end)
        if not gap or seen[end - 1] == ".":  # a full stop ends the value
            break
        part = _second_part(seen, end, gap.end(), row)
        if part >= 0:
            end = part
            continue
        token = seen[gap.end():_word_end(seen, gap.end())].rstrip(".")
        after = gap.end() + len(token)
        if not token:
            break
        unit = _is_a_unit(token, units, seen, after) or token in _CURRENCY_CODES
        if seen[after:after + 1].isdecimal():  # "1 시간30분", "5 kg당2알"
            part = _second_part(seen, after, after, row) if unit else -1
            if part >= 0:
                end = part
                continue
            if unit or _begins_with_a_unit(token, units):
                return None
            break
        if not unit:
            break
        end = after
    while end > number and seen[end - 1] == ".":
        end -= 1
    for _ in range(opened - closed):  # "(60 mg)": the unit is inside the marks
        if end < len(seen) and seen[end] in _CLOSING_MARKS:
            end += 1
    if row == "ko":
        for particle in _particles():
            stem = end - len(particle)
            if stem > number and seen.startswith(particle, stem) \
                    and _ends_a_quantity(seen[max(number, stem - 8):stem], units):
                return stem, True
    return end, False


# -- saying them ------------------------------------------------------------------------------

#: After these no space is put before the words.
_NO_SPACE_AFTER = "([{“‘„「【\uff08"


def _after_the_value(text: str, source: Sequence[int], end: int, word: str,
                     against: bool) -> tuple[int, int, str]:
    """The edit that writes `word` after the value ending at `seen[end]`."""
    # Before the next character a view holds: the marks of the value's last letter ("रुपये")
    # are the value's.
    place = source[end] if end < len(source) else len(text)
    gap = " " if text[place:place + 1].isalnum() and not against else ""
    return place, place, f" {word}{gap}"


def _at_the_sign(text: str, seen: str, source: Sequence[int], first: int, end: int, row: str,
                 word: str) -> tuple[tuple[int, int, str], int]:
    """The edit that writes `word` where the sign `seen[first:end]` stood, and where in `seen`
    what it took ends."""
    start, stop = source[first], source[end - 1] + 1
    if text[stop:stop + 1] == "\u0338":
        stop += 1  # the stroke of a "not" sign goes with it
    if row in _comparisons.UNSPACED:
        left_gap = " " if first and seen[first - 1].isspace() else ""
        right_gap = " " if end < len(seen) and seen[end].isspace() else ""
    else:
        left_gap = "" if first and seen[first - 1] in _NO_SPACE_AFTER else " "
        right_gap = " "
    joined = _contracted(seen, end, row, word)
    if joined is not None:
        word, end = joined
        stop, right_gap = source[end - 1] + 1, ""
    return (start, stop, f"{left_gap}{word}{right_gap}"), end


def _values(seen: str, row: str) -> Callable[[int, int], tuple[int, bool] | None]:
    """`_value_end` for one text, each value read once however many signs stand before it."""
    return lru_cache(maxsize=None)(lambda number, opened: _value_end(seen, number, opened, row))


def _say_brackets(text: str, row: str) -> str:
    """Every angle bracket left in `text`: said in words where a number stands next to it,
    dropped elsewhere."""
    seen, source = view(text)
    signs = [match.start() for match in _BRACKET.finditer(seen)]
    if not signs:
        return text
    silent = _neutralised(seen) | _titles(seen)
    units = _unit_words(row)
    words = _comparisons.WORDS[row]
    said = {"<": words.less, ">": words.greater, "<=": words.at_most, ">=": words.at_least}
    follows = row in _comparisons.AFTER
    values = _values(seen, row)
    edits: list[tuple[int, int, str]] = []
    done = 0
    for at in signs:
        if at < done:
            continue
        found = None if at in silent \
            else _comparison(text, seen, source, at, units, row == "fr")
        # Words that follow their value are written only after a number that follows the sign.
        if found is None or (follows and found[3] < 0):
            edits.append((source[at], source[at] + 1, " "))
            continue
        first, end, sign, number, opened = found
        if not follows:
            edit, done = _at_the_sign(text, seen, source, first, end, row, said[sign])
            edits.append(edit)
            continue
        value = values(number, opened)
        if value is None:
            edits.append((source[at], source[at] + 1, " "))
            continue
        done = end
        stop = source[end - 1] + 1
        if text[stop:stop + 1] == "\u0338":
            stop += 1
        edits.append((source[first], stop, " "))
        edits.append(_after_the_value(text, source, value[0], said[sign], value[1]))
    return _apply(text, edits)


_ONE_SIGN = re.compile("[≤≥]")


#: What Korean writes against comparison words, besides the particles of a quantity: "5 이상도",
#: "5 이상만", "5 이상입니다". Kept apart from `_PARTICLES`, which also says where a value ends.
_AFTER_COMPARISON_WORDS = ("입니다", "이어야", "이라면", "이라도", "이나", "도", "만")


@lru_cache(maxsize=1)
def _after_comparison_words() -> tuple[str, ...]:
    """The particles and endings that may follow Korean comparison words, as a view holds them."""
    return (*_particles(), *_viewed(_AFTER_COMPARISON_WORDS))


#: The most endings read one after the other behind Korean comparison words: "이상에서도".
_MOST_ENDINGS = 3


def _ends_after_endings(seen: str, at: int, endings: tuple[str, ...], left: int) -> bool:
    """Whether `seen[at:]` ends there, at a space or at a mark, after at most `left` of
    `endings` written one against the other ("에서도", "입니다만")."""
    if at == len(seen) or not seen[at].isalnum():
        return True
    return left > 0 and any(
        seen.startswith(ending, at)
        and _ends_after_endings(seen, at + len(ending), endings, left - 1)
        for ending in endings)


def _said_of_a_value(seen: str, word: str, begins: int, last: int, row: str) -> bool:
    """Whether `word` stands in `seen` as comparison words, beginning between `begins` and
    `last`: whole, so before the end, a space or a mark, or before Korean particles and endings
    that end there ("5 이상인", "5 이상에서도"). The beginning of a longer word is none: "이상치"
    is a noun."""
    endings = _after_comparison_words() if row == "ko" else ()
    at = seen.find(word, begins, last + len(word))
    while at >= 0:
        if _ends_after_endings(seen, at + len(word), endings, _MOST_ENDINGS):
            return True
        at = seen.find(word, at + 1, last + len(word))
    return False


def _already_compared(seen: str, number: int, end: int, row: str) -> bool:
    """Whether a comparison is already said of the value that begins at `seen[number]` and ends
    at `seen[end]`: the words of an angle bracket that stood between a "≤" or "≥" and this number
    ("≤ > 5" is "≤ 5 초과"), written by `_say_brackets` or by an earlier cleaning, or what a cut
    left of them at the end of the text. The sign before such a value was never next to the
    number, so it stays as written, now and every time the text is cleaned again.

    The words are looked for from the end of the figure on: a view holds no vowel signs, and the
    first of "से अधिक" then reads like a unit of the value."""
    words = _viewed(tuple(_comparisons.WORDS[row]))
    figure = _FIGURE.match(seen, number).end()  # type: ignore[union-attr]
    last = _along_the_line(seen, end)  # however many spaces, on the value's line
    if any(_said_of_a_value(seen, word, figure, last, row) for word in words):
        return True
    cut = _viewed((ELLIPSIS,))[0]  # a view holds it as three full stops
    if not seen.endswith(cut) or len(seen) - figure > max(map(len, words)) + len(cut) + 3:
        return False
    for begins in (figure, last):
        left = seen[begins:len(seen) - len(cut)].strip()
        if left and any(word.startswith(left) for word in words):
            return True
    return False


def _say_signs(text: str, row: str) -> str:
    """"≤" and "≥" said in words where a number stands next to them, left as written
    elsewhere. Their negations ("≰") are left too."""
    seen, source = view(text)
    signs = [match.start() for match in _ONE_SIGN.finditer(seen)
             if not _negated(text, source[match.start()])]
    if not signs:
        return text
    words = _comparisons.WORDS[row]
    said = {"≤": words.at_most, "≥": words.at_least}
    edits: list[tuple[int, int, str]] = []
    if row not in _comparisons.AFTER:
        units = _unit_words(row)
        done = 0
        for at in signs:
            if at < done:
                continue
            if _number_after(seen, at + 1)[0] < 0 and not (
                    _number_before(seen, at, units) and _a_value_after(seen, at + 1)):
                continue
            edit, done = _at_the_sign(text, seen, source, at, at + 1, row, said[seen[at]])
            edits.append(edit)
        return _apply(text, edits)
    values = _values(seen, row)
    # A sign never reaches a number past another sign. The one reached is not said either: its
    # words would leave its place, and the first sign would then stand beside the number.
    reached: set[int] = set()
    for at in (match.start() for match in _ONE_SIGN.finditer(seen)):
        stop, opened = _scan_after(seen, at + 1)
        if seen[stop:stop + 1] in ("≤", "≥"):
            reached.add(stop)
            continue
        if at in reached or _negated(text, source[at]) or not _A_NUMBER.match(seen, stop):
            continue
        value = values(stop, opened)
        if value is None or _already_compared(seen, stop, value[0], row):
            continue
        edits.append((source[at], source[at] + 1, " "))
        edits.append(_after_the_value(text, source, value[0], said[seen[at]], value[1]))
    return _apply(text, edits)


def _say_comparisons(text: str, lang: object) -> str:
    row = _comparisons.language(lang)
    return _say_signs(_say_brackets(text, row), row)


def _contracted(seen: str, end: int, row: str, word: str) -> tuple[str, int] | None:
    """"supérieur à" before "le" is "supérieur au": the words with the article taken in, and
    where it ends. None when the language joins nothing here."""
    start, _, preposition = word.rpartition(" ")
    joins = _comparisons.CONTRACTIONS.get(row, {}).get(preposition)
    if not joins:
        return None
    found = _ARTICLE.match(seen, end)
    if not found:
        return None
    article = found.group(1).replace("\u2019", "'")
    if article not in joins:
        return None
    return f"{start} {joins[article]}", found.end()


# An article written small, then a word or a number; an elided one against its word.
_ARTICLE = re.compile(r"\s*([a-z]{1,3}(?=\s+[^\W_])|l['\u2019](?=[^\W\d_]))")


def _unspaced_letter(char: str) -> bool:
    """A letter of Chinese, Japanese, Korean (Hangul also as the jamo a view holds), Thai, Lao,
    Myanmar or Khmer."""
    return _east_asian(char) or _southeast_asian(char)


def _east_asian(char: str) -> bool:
    return "\u1100" <= char <= "\u11ff" or "\u2e80" <= char <= "\ua4cf" \
        or "\uac00" <= char <= "\ud7ff" or "\uf900" <= char <= "\ufaff" \
        or "\U00020000" <= char <= "\U0003ffff"


# -- raw phonemes -----------------------------------------------------------------------------

# phoonnx and eSpeak read `[[ ... ]]` as phonemes, past every normaliser.
_DOUBLED = re.compile(r"\[(?=\[)|\](?=\])")


def _break_phonemes(text: str) -> str:
    seen, source = _views(text)[-1]
    edits = []
    for match in _DOUBLED.finditer(seen):
        first, second = source[match.start()], source[match.start() + 1]
        edits.append((first, first + 1, " ") if first == second else (second, second, " "))
    return _apply(text, edits)


def strip_markup(text: str, lang: object = None) -> str:
    """`text` with every tag removed, no angle bracket left and no `[[` or `]]`: a comparison
    sign beside a number becomes words of `lang`. Entities are not read here. Linear in the length
    of `text`."""
    if not isinstance(text, str):
        return ""
    text = _NOT_XML.sub(" ", str.__str__(text))
    for _ in range(MAX_TAG_PASSES):
        if "<" not in text and text.isascii():
            break
        stripped = _strip_tags_once(text)
        if stripped == text:
            break
        text = stripped
    return _break_phonemes(_say_comparisons(text, lang))


# -- characters -------------------------------------------------------------------------------

#: Invisible characters that sit inside a word without being heard: deleted, never a space.
_DELETED = frozenset("\u00ad\u180e\u2060\u2061\u2062\u2063\u2064\ufeff")
_JOINERS = "\u200c\u200d"
_ZERO_WIDTH_SPACE = "\u200b"
_INVISIBLE = _JOINERS + _ZERO_WIDTH_SPACE
#: Format characters that are written signs (the Arabic number sign and its kin).
_SIGNS = frozenset(
    "\u0600\u0601\u0602\u0603\u0604\u0605\u06dd\u070f\u0890\u0891\u08e2\U000110bd\U000110cd"
)
_TAG_CHARACTERS = re.compile("[\U000e0020-\U000e007f]")
#: A subdivision flag: a black flag, three to seven tag letters or digits, and the end tag.
_FLAG = re.compile(
    "(\U0001f3f4[\U000e0030-\U000e0039\U000e0061-\U000e007a]{3,7}\U000e007f)"
)
_UNFINISHED_FLAG = re.compile("[\U000e0020-\U000e007e]+\\Z")


def _character(char: str) -> str:
    if char in "\r\n\t" or char in _INVISIBLE or char in _SIGNS or "\U000e0020" <= char \
            <= "\U000e007f":
        return char  # the invisible ones are settled once the markup is gone
    if char in _DELETED:
        return ""
    if _noncharacter_at_a_plane_end(char):
        return " "  # U+FDD0 to U+FDEF stay: skills have held characters aside in them
    return " " if unicodedata.category(char) in ("Cc", "Cf", "Cs", "Co") else char


def _southeast_asian(char: str) -> bool:
    """Thai, Lao, Myanmar and Khmer, which mark word breaks with a zero-width space."""
    return "\u0e00" <= char <= "\u0eff" or "\u1000" <= char <= "\u109f" \
        or "\u1780" <= char <= "\u17ff"


def _settle(text: str) -> str:
    """Keep the invisible characters ordinary writing needs; remove the rest.

    A joiner stays after a character outside ASCII, or before one (Persian after a digit or a
    Latin word); a zero-width space stays beside Thai, Lao, Myanmar or Khmer; tag characters stay
    in a flag. None of them can hide markup: it was looked for without them.
    """
    if text.isascii():
        return text
    pieces = _FLAG.split(text)
    text = "".join(
        piece if index % 2 else _TAG_CHARACTERS.sub(" ", piece)
        for index, piece in enumerate(pieces)
    )
    out: list[str] = []
    for index, char in enumerate(text):
        if char not in _INVISIBLE:
            out.append(char)
            continue
        before = out[-1] if out else ""
        after = text[index + 1:index + 2]
        inside = bool(before) and not before.isspace() and before not in _INVISIBLE
        beside = bool(after) and not after.isspace() and after not in _INVISIBLE
        if char == _ZERO_WIDTH_SPACE:
            kept = inside and beside and (_southeast_asian(before) or _southeast_asian(after))
            out.append(char if kept else " ")
        elif inside and (not before.isascii() or (beside and not after.isascii())):
            out.append(char)
    return "".join(out)


# -- addresses --------------------------------------------------------------------------------

# The whole run of labels is taken at once, however long, and judged afterwards: no start inside
# it, and nothing to go back over.
# A label holds ASCII, or letters of any script. A match stops before a "www." that follows such a
# letter: that is the next address, written onto the end of this one.
# (Not IGNORECASE: without re.ASCII it would take the dotless i and the like for ASCII letters.)
_WWW_AND_HOST = (
    r"[Ww]{3}[0-9]{0,3}"
    r"(?:\.(?:(?!(?<=[^\x00-\x7f])[Ww]{3}[0-9]{0,3}\.)[A-Za-z0-9_\-]|[^\x00-\x7f\W])++)++"
)
# An address that is a word of its own.
_WWW = re.compile(r"(?<![A-Za-z0-9_@\-])(?<![A-Za-z0-9_\-]\.)" + _WWW_AND_HOST)
# And one with something written against its start. Never right after an ASCII letter or digit,
# which is another word ("awww.so") or name, nor after the "@" of a mail address; unless that
# letter or digit ends a backslash sequence as text writes one ("Morning\nwww.example.com",
# "\u000Awww..."): a later reader may turn it into a break. Both patterns are looked for and what
# either finds goes, so this one never keeps what the other removes.
_WRITTEN_ESCAPE_ENDS = (  # any one letter or digit: "\\n", "\\t", "\\N", "\\0"
    "[A-Za-z0-9]", "[0-9]{2}", "[0-9]{3}", "c[A-Za-z]", "x[0-9A-Fa-f]", "x[0-9A-Fa-f]{2}",
    "u[0-9A-Fa-f]{4}", "U[0-9A-Fa-f]{8}",
)
_WWW_AGAINST = re.compile(
    r"(?=[Ww]{3})(?<!\S@)(?:(?<![A-Za-z0-9])|"
    + "|".join(rf"(?<=\\{end})" for end in _WRITTEN_ESCAPE_ENDS)
    + ")" + _WWW_AND_HOST
)
_TOP_LEVEL = re.compile(r"xn--[a-z0-9\-]{2,59}|[a-z]{2,63}", re.IGNORECASE | re.ASCII)
_ASCII_HEAD = re.compile(r"[a-z0-9_\-]*", re.IGNORECASE | re.ASCII)
#: Top-level domains written in their own script.
_NATIVE_TOP_LEVELS = (
    "рф", "рус", "москва", "сайт", "онлайн", "бел", "укр", "қаз", "срб", "мкд", "бг",
    "ею", "ευ", "ελ",
    "中国", "中國", "世界", "公司", "网络", "網絡", "網路",
    "在线", "网址", "香港", "台湾", "台灣", "澳門",
    "한국", "닷컴", "ไทย", "コム", "みんな", "भारत", "বাংলা", "இந்தியா",
    "مصر", "السعودية", "امارات", "ישראל",
)
# The letters of a top-level domain, before whatever is written against them.
_LETTERS = re.compile(r"[a-z]{2,63}", re.IGNORECASE | re.ASCII)
# What a browser reads as "//" after these schemes: "https:\\host", and as JSON writes it,
# "https:\/\/host". The group is what separates the scheme from the host. At least one backslash:
# "://" is every scheme's, and handled apart.
_BACKSLASHED = r"(?i:https?|ftps?|wss?|file)(:(?=/*+\\)[/\\]{2,})"
_BACKSLASHED_SCHEME = re.compile(_BACKSLASHED)
_BACKSLASHED_BEFORE = re.compile(_BACKSLASHED + r"\Z")
# A network path to a host name ("\\files.example.com\share"), which a browser opens as "//": two
# or more backslashes, then a dotted name or an IPv4 address. "\\server\share" stays.
_NETWORK_PATH = re.compile(
    r"(?<!\\)\\{2,}+(?=(?:(?:[A-Za-z0-9_\-]|[^\x00-\x7f\W])++\.)+[A-Za-z]{2}"
    r"|(?:[0-9]{1,3}\.){3}[0-9])"
)
# What the backslashes of a network path do not come right after: a word, a drive ("C:\\"), a path
# or the end of a line of code.
_INSIDE_A_PATH = re.compile(r"[A-Za-z0-9_:./]")
_BEFORE_A_W = re.compile(r"[A-Za-z0-9](?=[Ww])")
# A letter or digit outside ASCII of a script that puts spaces between its words. Against a path
# it is part of the path ("www.example.ru/новости"). Chinese, Japanese, Korean, Thai, Lao, Myanmar
# and Khmer are left out (the ranges of `_east_asian` and `_southeast_asian`): they write on
# without a space, so there it is the sentence going on, and stays, as it does after a host.
_SPACED_SCRIPT = (
    r"[^\x00-\x7f\W\u0e00-\u0eff\u1000-\u109f\u1100-\u11ff\u1780-\u17ff\u2e80-\ua4cf"
    r"\uac00-\ud7ff\uf900-\ufaff\U00020000-\U0003ffff]"
)
# A path ends where a written break begins: what follows is the next line's words.
# A run of backslashes is taken whole or not at all, so it is read once.
_PORT_AND_PATH = re.compile(
    r"(?::[0-9]{1,5})?(?:[/?#](?:[!-\[\]-~]++|\\++(?![nrt])|" + _SPACED_SCRIPT + r"++)*+)?"
)
_SCHEME_CHARACTERS = frozenset("abcdefghijklmnopqrstuvwxyz0123456789+.-")
_AFTER_AN_ADDRESS = ".,;:!?)]}'\""


def _host(labels: list[str]) -> str:
    """The part of `labels`, a dotted run from "www" on, that is a host with a top-level domain,
    or "": a name in its own script may be part of it, writing that merely follows it is not."""
    end = len(labels)
    while end and not labels[end - 1][0].isascii():  # a sentence goes on after the address
        end -= 1
    if end >= 3 and _TOP_LEVEL.fullmatch(labels[end - 1]):  # also "www.shop.abc\u4f8b.com"
        return ".".join(labels[:end])
    native = _viewed(_NATIVE_TOP_LEVELS)
    first = len(labels)  # the first label that is not all ASCII
    for at, label in enumerate(labels):
        if label.isascii():
            continue
        first = min(first, at)
        if at < 2:
            continue
        head = _ASCII_HEAD.match(label).group()  # type: ignore[union-attr]
        if head and _TOP_LEVEL.fullmatch(head):  # an address, then writing run onto it
            return ".".join(labels[:at] + [head])
        lowered = label.casefold()
        for top in native:
            # Chinese, Japanese, Korean and Thai write on without a space.
            if lowered == top or (top[0] >= "\u0e00" and lowered.startswith(top)):
                whole = lowered == top
                return ".".join(labels[:at] + [label if whole else label[:len(top)]])
    plain = labels[:first]  # the ASCII it begins with, judged by itself
    if first < len(labels):
        head = _ASCII_HEAD.match(labels[first]).group()  # type: ignore[union-attr]
        plain += [head] if head else []
    if len(plain) >= 3 and _TOP_LEVEL.fullmatch(plain[-1]):
        return ".".join(plain)
    return ""  # "www.example": not safely an address


def _sign(char: str) -> bool:
    """A character that is no letter and no digit of a name, though it folds into some: "℅",
    "™", "¹", "①". (Not one that stands for a "w": "ⓦⓦⓦ." is an address in disguise.)"""
    if char.isascii():
        return False
    category = unicodedata.category(char)
    return category[0] != "L" and category != "Nd" and _plain(char) not in ("w", "W")


def _set_apart(text: str, seen: str, source: Sequence[int]) -> str:
    """`seen` with a space for a letter or digit before a "w" that is no part of one word with
    it: it is folded from a sign ("℅www."), or something stands between them that shows as a
    blank or is nothing assigned (a Hangul filler, U+2065)."""
    if text.isascii():
        return seen
    chars: list[str] = []
    for match in _BEFORE_A_W.finditer(seen):
        at = match.start()
        first, second = source[at], source[at + 1]
        if first == second:
            continue
        if _sign(text[first]) or any(
                _IGNORABLE.match(char) or unicodedata.category(char) == "Cn"
                for char in text[first + 1:second]):
            chars = chars or list(seen)
            chars[at] = " "
    return "".join(chars) if chars else seen


# The host and the local part of a mail address, or what looks like one: each found once, in one
# pass.
_MAIL_HOST = re.compile(r"(?<=\S@)[A-Za-z0-9._\-]++")
_MAIL_LOCAL = re.compile(r"(?<![A-Za-z0-9._%+=\-])[A-Za-z0-9._%+=\-]++(?=@[^\W_])")


def _mail_parts(seen: str) -> list[tuple[int, int]]:
    """Where each host and local part of a mail address in `seen` begins and ends, in order."""
    if "@" not in seen:
        return []
    return sorted(found.span() for pattern in (_MAIL_HOST, _MAIL_LOCAL)
                  for found in pattern.finditer(seen))


def _in_a_mail_address(seen: str, start: int, parts: list[tuple[int, int]]) -> bool:
    """Whether the "www." run at `seen[start]`, joined to what is before it by ".", "-" or "_",
    belongs to a mail address: it is in its host ("john@mail.www.example.com") or its local part
    ("john.www.example.com+tag@example.com"), whose beginnings and ends `parts` holds. A mail
    address is kept whole, never left in pieces."""
    if not start or seen[start - 1] not in "._-":
        return False
    # A host and a local part may overlap ("a@b.www.c.de@x"): the two nearest are enough.
    at = bisect_right(parts, (start, len(seen)))
    return any(start < end for _, end in parts[max(0, at - 2):at])


def _host_before_a_tail(labels: list[str], sign_at: Callable[[int], bool]) -> str:
    """The host of a run that is none as a whole, or "": what is written against its end is no
    part of it (".1", "-", "_x", "-Konto", "¹"). The last place it can end is taken. `sign_at`
    says whether the character at that place of the run was folded from a sign."""
    native = _viewed(_NATIVE_TOP_LEVELS)
    begins = sum(map(len, labels)) + len(labels)
    for end in range(len(labels), 2, -1):
        label = labels[end - 1]
        begins -= len(label) + 1
        if end < len(labels) and _TOP_LEVEL.fullmatch(label):
            return ".".join(labels[:end])
        letters = _LETTERS.match(label)
        if letters and letters.end() < len(label) \
                and (label[letters.end()] in "-_" or sign_at(begins + letters.end())):
            return ".".join(labels[:end - 1] + [letters.group()])
        if label.isascii():
            continue
        lowered = label.casefold()
        for top in native:  # a top-level domain in its own script: "рф-Konto", "рф™"
            if len(top) < len(label) and lowered.startswith(top) \
                    and (label[len(top)] in "-_" or sign_at(begins + len(top))):
                return ".".join(labels[:end - 1] + [label[:len(top)]])
    return ""


def _before_a_sign(host: str, sign_at: Callable[[int], bool]) -> str:
    """`host` without what a sign written against its top-level domain folds into, when the
    letters before the sign are a top-level domain by themselves: "www.example.com™" reads
    "comTM" in a view, and the address ends at "com". Otherwise `host` whole, as it was found
    ("www.example.c™"): the fold may be all a later reader sees. `sign_at` says whether the
    character at that place of the host was folded from a sign."""
    dot = host.rfind(".")
    for at in range(dot + 1, len(host)):
        if sign_at(at):
            return host[:at] if _TOP_LEVEL.fullmatch(host, dot + 1, at) else host
    return host


def _addresses(text: str, starts: str, seen: str, source: Sequence[int],
               pattern: re.Pattern[str]) -> list[tuple[int, int]]:
    """Where in `text` each `www.` address is that `pattern` finds in `starts`, which is `seen`
    or `seen` with some characters set apart."""
    spans = []
    done = 0
    against = pattern is _WWW_AGAINST
    mail = _mail_parts(starts) if against else []
    for match in pattern.finditer(starts):
        start = match.start()
        if start < done:
            continue  # inside the last address's path
        if against and _in_a_mail_address(starts, start, mail):
            continue
        labels = match.group().split(".")

        def sign_at(at: int, first: int = start) -> bool:
            """Whether the character at that place of this run was folded from a sign."""
            return _sign(text[source[first + at]])

        host = _host(labels) or _host_before_a_tail(labels, sign_at)
        if not host:
            continue
        if not text.isascii():
            host = _before_a_sign(host, sign_at)
        done = _PORT_AND_PATH.match(seen, start + len(host)).end()  # type: ignore[union-attr]
        end = start + len(seen[start:done].rstrip(_AFTER_AN_ADDRESS))
        colon = start - 3 if seen[max(0, start - 3):start] == "://" else -1
        if colon < 0:
            backslashed = _BACKSLASHED_BEFORE.search(seen, max(0, start - 24), start)
            colon = backslashed.start(1) if backslashed else -1
        if colon >= 0:
            scheme = colon
            while scheme > 0 and start - scheme < 43 \
                    and seen[scheme - 1].lower() in _SCHEME_CHARACTERS:
                scheme -= 1
            if any(c.isalpha() for c in seen[scheme:colon]):
                start = scheme
        stop = source[end - 1] + 1
        if not text[stop - 1].isascii():  # the marks of its last letter go with it ("/हिन्दी")
            while stop < len(text) and unicodedata.category(text[stop])[0] == "M":
                stop += 1
        spans.append((source[start], stop))
    return spans


def _remove_www(text: str) -> str:
    """A `www.` address with a host and a domain goes whole, with the scheme before it."""
    spans: list[tuple[int, int]] = []
    for seen, source in _views(text):
        spans += _addresses(text, seen, seen, source, _WWW)
        spans += _addresses(text, seen, seen, source, _WWW_AGAINST)
        apart = _set_apart(text, seen, source)
        if apart != seen:
            spans += _addresses(text, apart, seen, source, _WWW_AGAINST)
    edits: list[tuple[int, int, str]] = []
    for start, end in sorted(spans):
        if edits and start < edits[-1][1]:
            edits[-1] = (edits[-1][0], max(end, edits[-1][1]), " ")
        else:
            edits.append((start, end, " "))
    return _apply(text, edits)


def _network_paths(text: str) -> list[tuple[int, int, str]]:
    """The edits that take away the backslashes beginning a network path to a host name. What
    stands before them is judged as written: a sign that only folds into a letter hides none."""
    seen, source = _views(text)[-1]
    if "\\" not in seen:
        return []
    return [(source[match.start()], source[match.end() - 1] + 1, " ")
            for match in _NETWORK_PATH.finditer(seen)
            if not _INSIDE_A_PATH.match(text, max(0, source[match.start()] - 1),
                                        source[match.start()])
            or _ENDS_IN_A_WRITTEN_BREAK.search(text, max(0, source[match.start()] - 2),
                                               source[match.start()])]


# "//host.tld", which a browser opens with the page's own scheme. After a colon it is a scheme's,
# also one with a mark in between, and is dealt with as that.
_SLASHED_HOST = re.compile(
    r"(?<![:/])//++(?=(?:(?:[A-Za-z0-9_\-]|[^\x00-\x7f\W])++\.)+[A-Za-z]{2}"
    r"|(?:[0-9]{1,3}\.){3}[0-9])"
)
_ENDS_IN_A_WRITTEN_BREAK = re.compile(r"\\[nrt]\Z")
# A "www." address with an ideographic full stop for a dot, which IDNA reads as one. Only the
# stop right after "www" or after one label is looked at: after a whole address it ends a sentence.
_IDEOGRAPHIC_STOP = re.compile(
    r"(?:(?<![A-Za-z0-9_@\-])|(?<=\\[nrt]))[Ww]{3}[0-9]{0,3}(?:\.[A-Za-z0-9_\-]++)?"
    r"(\u3002)(?=[A-Za-z0-9])"
)


def _other_addresses(text: str) -> list[tuple[int, int, str]]:
    """The edits that stop "//host.tld" and "www\u3002host" from being addresses. Only the
    slashes or the stop go: every word stays."""
    seen, source = _views(text)[-1]
    edits = []
    if "//" in seen:
        for match in _SLASHED_HOST.finditer(seen):
            at = source[match.start()]
            if _INSIDE_A_PATH.match(text, max(0, at - 1), at) \
                    and not _ENDS_IN_A_WRITTEN_BREAK.search(text, max(0, at - 2), at):
                continue
            edits.append((at, source[match.end() - 1] + 1, " "))
    if "\u3002" in seen:
        edits += [(source[match.start(1)], source[match.start(1)] + 1, " ")
                  for match in _IDEOGRAPHIC_STOP.finditer(seen)]
    return edits


def _break_schemes(text: str) -> str:
    """Every `://` becomes a space, and so do a web or file scheme's colon with backslashes
    after it, the backslashes that begin a network path to a host name, the slashes of
    "//host.tld" and the ideographic stop of a "www" address. A `://` hidden behind marks or
    invisible characters loses its own colon and two slashes: what stands between them stays, and
    so does every other colon and slash of the text ("AC/DC", "10:30")."""
    others = _other_addresses(text)
    if others:
        text = _apply(text, others)
    seen, source = _views(text)[-1]
    if "\\" in seen:
        edits = [(source[match.start(1)], source[match.end(1) - 1] + 1, " ")
                 for match in _BACKSLASHED_SCHEME.finditer(seen)]
        edits += _network_paths(text)
        if edits:
            text = _apply(text, edits)
            seen, source = _views(text)[-1]
    found = [match.start() for match in re.finditer("://", seen)]
    if not found:
        return text
    if all(source[at + 1] == source[at] + 1 and source[at + 2] == source[at] + 2 for at in found):
        return _apply(text, [(source[at], source[at] + 3, " ") for at in found])
    return _apply(text, [(source[at + part], source[at + part] + 1, " ")
                         for at in found for part in range(3)])


# -- what a later reader would still decode ----------------------------------------------------
# A name run into a word is left as written ("&ampltx"), as an HTML attribute reads it, and a
# reference can be nested around such a one. The next reader may be less careful: a skill on an
# older kit folds and decodes the words again, and "&amplbrack;&amplbrack;" comes back as "[[".
# (The hub's cleaner does the same beside its copy of this core: thalovant-connector-spec.)

#: How a reader may see a text before it decodes it: as written; in any normalisation form
#: (folded, a wide ampersand and its digits are a reference; decomposed, a mark that follows ends
#: one); or as a view holds it (marks between a reference's characters left out, also unassigned
#: code points).
_READERS: tuple[Callable[[str], str], ...] = (
    str,
    *(lambda text, form=form: unicodedata.normalize(form, text)
      for form in ("NFC", "NFD", "NFKC", "NFKD")),
    lambda text: view(text)[0],
    lambda text: _views(text)[-1][0],
)


def _holds_an_ampersand(text: str) -> bool:
    return "&" in unicodedata.normalize("NFKD", text)


# What a reader that cuts the words short before it decodes them could read as something else: a
# number cut to fewer digits is another character ("&#912" cut to "&#91" is "["), and a name that
# begins with "lt" or "gt" cut there is that bracket ("&ltimes;" cut to "&lt"). No other name
# gives a bracket when cut: it needs its ";".
_CUTTABLE = re.compile(r"&(?:#(?:[0-9]|[xX][0-9a-fA-F])|(?:lt|LT|gt|GT)[A-Za-z0-9])")


def _decodes_to(text: str, found: Callable[[str], bool]) -> bool:
    """Whether a reader that decodes entities wherever one can be read, also without its `;`,
    and as often as there are any, comes to a text `found` says yes to, or to one holding a
    reference that would be another once cut."""
    if not _holds_an_ampersand(text):
        return False
    for reader in _READERS:
        read = text
        for _ in range(MAX_ENTITY_PASSES):
            seen = reader(read)
            if _CUTTABLE.search(seen):
                return True
            read = _ENTITY.sub(lambda match: _entity(match.group()), seen)
            if read == seen:
                break
            if found(read):
                return True
        else:
            return True  # nested deeper than any honest text
    return False


def _break_references(text: str) -> str:
    """A space after every `&`, also a wide or small one: no reader then finds a reference."""
    return "".join(char + " " if _holds_an_ampersand(char) else char for char in text)


# -- the cleaner ------------------------------------------------------------------------------


_SENTENCE_ENDS = ".!?\u3002\uff01\uff1f"


#: Chinese, Japanese and Korean number multipliers. One is part of the figure it follows, and
#: the figure may go on after it.
_MULTIPLIERS = frozenset("十百千万亿兆萬億仟佰拾" "만억조천백십")


#: Chinese numerals: "\u4e24\u4e07" before "5000" is the same figure's beginning.
_NUMERALS = frozenset("零〇一二三四五六七八九两兩")


#: Korean number words, a syllable each. They are numerals only against one another: "이" and
#: "일" are words too, and "사" ends "회사".
_KOREAN_DIGITS = frozenset("일이삼사오육칠팔구")
_KOREAN_MULTIPLIERS = frozenset("십백천만억조")
_KOREAN_NUMBER_WORDS = _KOREAN_DIGITS | _KOREAN_MULTIPLIERS


def _korean_pair(last: str, first: str) -> bool:
    """Whether `last` and `first`, written one after the other, read as one figure in Korean
    number words: a digit and its multiplier ("삼 | 십만"), two multipliers ("삼십 | 만"), a
    multiplier and its digit ("십 | 삼"). Two digits do not: "이사" is a word."""
    return last in _KOREAN_NUMBER_WORDS and first in _KOREAN_NUMBER_WORDS \
        and not (last in _KOREAN_DIGITS and first in _KOREAN_DIGITS)


def _korean_digit_of_a_figure(text: str, at: int, rest: str = "") -> bool:
    """Whether `text[at]` is a Korean digit word written against a multiplier, before it or after
    it (`rest` is what follows `text`): the "삼" of "삼십", not the "이" of "이 5000원"."""
    if text[at] not in _KOREAN_DIGITS:
        return False
    after = text[at + 1] if at + 1 < len(text) else rest[:1]
    return after in _KOREAN_MULTIPLIERS or (at > 0 and text[at - 1] in _KOREAN_MULTIPLIERS)


def _latin(char: str) -> bool:
    """Whether `char` is a Latin letter, with or without a mark, in any width: "P", "é", "Ｐ"."""
    return char.isascii() or unicodedata.name(char, "").startswith(("LATIN ", "FULLWIDTH LATIN "))


#: How far past a cut the text is looked at. Three characters tell whether a number or a word
#: goes on there. A figure in Korean number words is followed to its end, to see whether decimal
#: digits come after it: the longest one, 9999 of each of "조", "억", "만" and of the ones, is 31
#: syllables.
_AHEAD = 32


def _goes_on_in_digits(text: str, at: int) -> bool:
    """Whether the number words a cut before `text[at]` parts run on into decimal digits, as far
    as `text` shows: the "만" of "삼십 | 만5000원". `text[at - 1]` and `text[at]` are a
    `_korean_pair`, and so is every syllable with the one before it up to the digit."""
    end = at
    while end < len(text) and _korean_pair(text[end - 1], text[end]):
        end += 1
    return end < len(text) and text[end].isdecimal()


def _korean_figure_begins(text: str, at: int) -> int:
    """Where the figure begins that a cut before `text[at]` parts, `text[at - 1]` and `text[at]`
    being a `_korean_pair`; -1 when what stands there belongs to a word. `text` goes on past
    `at` as far as the caller has it.

    The figure is the number words and decimal digits before the cut ("삼십", "5만"). Number
    words alone, written against a letter of a script other than Latin, are that word's:
    "회사만 | 이" is "the company alone", and "가격삼 | 십만원" is taken for one too. After a
    space, a mark or a Latin letter they are a figure: "(삼 | 십만원)", "VIP삼 | 십만원". So are
    they with a decimal digit among them, before the cut ("회사5만 | 삼천원") or after it
    ("가격삼십 | 만5000원"): no word is written so."""
    start = at
    while start and (text[start - 1] in _KOREAN_MULTIPLIERS or text[start - 1].isdecimal()
                     or _korean_digit_of_a_figure(text, start - 1)):
        start -= 1
    before = text[start - 1] if start else " "
    if before.isalpha() and not _latin(before) \
            and not any(map(str.isdecimal, text[start:at])) \
            and not _goes_on_in_digits(text, at):
        return -1
    return start


def _korean_figure_at(text: str, at: int) -> int:
    """Where the figure written in Korean number words begins that a cut before `text[at]` would
    part ("삼 | 십만", "삼십 | 만", "십 | 삼"), or -1 when it parts none. Number words written
    against a word are that word's ("회사만 | 이"), as in `_whole_numbers`."""
    if not (0 < at < len(text) and _korean_pair(text[at - 1], text[at])):
        return -1
    return _korean_figure_begins(text, at)


def korean_figure_start(text: str, at: int) -> int:
    """`_korean_figure_at`, for a caller that cuts by itself (`outside_text`): where the figure
    begins that a cut before `text[at]` would part, or -1."""
    return _korean_figure_at(text, at)


def korean_figure_cut(text: str, at: int) -> bool:
    """Whether a cut before `text[at]` parts a figure written in Korean number words. Kept for
    the `outside_text` of 0.46.1, which may be loaded beside this core."""
    return _korean_figure_at(text, at) >= 0


def _whole_numbers(kept: str, rest: str) -> str:
    """`kept`, less the figure at its end when `rest` is cut away after it: "1 | 000", "10 | 万",
    "10^ | 6", "1/ | 2", "5- | 10mg". Whatever follows may go on with a number, so a number stays
    at the end only where its sentence ends there."""
    kept = kept.rstrip()
    if not kept or not rest:
        return kept
    if (kept[-1] in _SENTENCE_ENDS and rest[0].isspace()) \
            or (rest[0] in _SENTENCE_ENDS and (len(rest) == 1 or rest[1].isspace())):
        return kept
    if _korean_pair(kept[-1], rest[0]):  # "삼 | 십만", "삼십 | 만", "십 | 삼"
        begins = _korean_figure_begins(kept + rest, len(kept))
        if begins < 0:
            return kept  # number words at the end of a word are that word's: "회사만 | 이"
        kept = kept[:begins].rstrip()  # the figure alone: what is written before it stays
        if not kept:
            return ""
        goes_on = False
    else:
        # "两万 | 5000", "一万 | 五千": numerals and multipliers right before digits, numerals
        # or multipliers that are cut away
        written = _MULTIPLIERS | _NUMERALS
        goes_on = kept[-1] in written and (rest[0].isdecimal() or rest[0] in written)
    end = len(kept)
    while True:  # one written word at a time, from the end: "1 000 000"
        start = end
        while start and not kept[start - 1].isspace() \
                and (kept[start - 1] in _MULTIPLIERS or kept[start - 1] in _NUMERALS
                     or not _east_asian(kept[start - 1])
                     or _korean_digit_of_a_figure(kept, start - 1, rest)):
            start -= 1
        if not (goes_on or any(map(str.isdecimal, kept[start:end]))):
            return kept[:end]
        goes_on = False
        end = start
        while end and kept[end - 1].isspace():
            end -= 1
        if not end:
            return ""


def _cut(text: str, limit: int) -> str:
    """`text` in at most `limit` characters: cut at a word and closed with an ellipsis."""
    if len(text) <= limit:
        return text
    if limit < 2:
        head = _whole_numbers(text[:limit], text[limit:limit + _AHEAD])
        return _UNFINISHED_FLAG.sub("", head).rstrip(" " + _INVISIBLE)
    cut = text[: limit - 1]  # the ellipsis is one of the `limit` characters
    space = cut.rfind(" ")
    if space >= (limit - 1) * 0.6:
        cut = cut[:space]
    cut = _whole_numbers(cut, text[len(cut):len(cut) + _AHEAD])
    trailing = " ,;:.-" + ELLIPSIS + _INVISIBLE
    cut = _UNFINISHED_FLAG.sub("", cut.rstrip(trailing)).rstrip(trailing)
    return cut + ELLIPSIS


def _read(text: str) -> str:
    """The first `READ_AT_MOST` characters of `text`, never ending inside a number or, when there
    is a space to stop at, inside a word."""
    if len(text) <= READ_AT_MOST:
        return text
    end = READ_AT_MOST
    if not text[end].isspace():
        space = max(text.rfind(" ", 0, end), text.rfind("\n", 0, end))
        if space >= end * 0.9:
            end = space
    return _whole_numbers(text[:end], text[end:end + _AHEAD])


def _characters(text: str) -> str:
    if text.isprintable():  # nothing printable is a character to replace
        return text
    return "".join(map(_character, text))


def _clean_once(text: str, lang: object) -> str:
    # Characters before entities, which then see what will stand after them, and after: an entity
    # can spell one.
    text = _characters(unescape(_characters(_read(text)))[:READ_AT_MOST])
    text = strip_markup(text, lang)
    text = _break_schemes(_remove_www(text))
    text = _settle(_break_phonemes(text))
    return " ".join(text.split())


def _marked_up(text: str) -> bool:
    """Whether `text` holds what a voice could read as markup or phonemes."""
    seen = _views(text)[-1][0]
    return any(needle in seen for needle in ("<", ">", "[[", "]]"))


def _unsafe(text: str) -> bool:
    seen = _views(text)[-1][0]
    return _marked_up(text) or "://" in seen or bool(
        _BACKSLASHED_SCHEME.search(seen)) or bool(_network_paths(text)) \
        or bool(_other_addresses(text))


def _addressed(text: str) -> bool:
    return _unsafe(text) or _remove_www(text) != text


def speakable(value: object, limit: object, default_limit: int, lang: object = None) -> str:
    """The work of `safety.speakable`, which documents it."""
    if not isinstance(value, str):
        return ""
    value = str.__str__(value)  # a subclass is read as the string it holds
    try:
        limit = int(limit)  # type: ignore[call-overload]
    except (TypeError, ValueError, OverflowError):
        limit = default_limit
    limit = max(0, min(limit, READ_AT_MOST))
    said = _settled(value, limit, lang)
    if _decodes_to(said, _addressed):
        said = _settled(_break_references(said), limit, lang)
    return said


def _settled(value: str, limit: int, lang: object) -> str:
    """`value` cleaned and cut until that changes nothing."""
    said = _cut(_clean_once(value, lang), limit)
    # Until cleaning what came out changes nothing: a cut can end an address that was not one
    # whole, and removing one thing can bring two others together.
    for _ in range(4):
        again = _cut(_clean_once(said, lang), limit)
        if again == said and not _unsafe(said):
            return said
        said = again
    # Not reached by any input known. Should one exist, only letters, digits and marks are left,
    # which nothing above changes.
    bare = "".join(c if unicodedata.category(c)[0] in "LMN" else " " for c in said)
    return _cut(" ".join(bare.split()), limit)


def strip_tags(text: object, lang: object = None) -> str:
    """The work of `ssml.strip_tags`, which documents it."""
    if not isinstance(text, str):
        return ""
    said = _settled_tags(str.__str__(text), lang)
    # Addresses are left here, so only markup and phonemes count.
    if _decodes_to(said, _marked_up):
        said = _settled_tags(_break_references(said), lang)
    return said


def _settled_tags(text: str, lang: object) -> str:
    said = _strip_tags_and_entities(text, lang)
    # Until another call would change nothing.
    for _ in range(4):
        again = _strip_tags_and_entities(said, lang)
        if again == said:
            break
        said = again
    return said


def _strip_tags_and_entities(text: str, lang: object) -> str:
    # What XML cannot carry is a space before the entities are read, so that they see it.
    text = unescape(_NOT_XML.sub(" ", _read(text)))[:READ_AT_MOST]
    # Comparison words can lengthen it: what comes back stays within the same bound.
    return _cut(" ".join(strip_markup(text, lang).split()), READ_AT_MOST)
