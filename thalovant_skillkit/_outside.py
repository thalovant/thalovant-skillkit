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
from collections.abc import Sequence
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
        edits.append((source[match.start()], source[last] + 1, said[:len(said) - kept]))
    return edits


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
    if first == "!":
        if seen.startswith("<!--", start):
            return comments.end(start + 4)
        if _DECLARATION.match(seen, at + 1):
            found = _BRACKET.search(seen, at + 1)
            return found.end() if found and found.group() == ">" else -1
        return -1
    if first == "?":
        found = _BRACKET.search(seen, at + 1)
        if found and found.group() == ">" and seen[found.start() - 1] == "?" \
                and at + 1 < length and seen[at + 1].isalpha():
            return found.end()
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


def _strip_tags_once(text: str) -> str:
    seen, source = view(text)
    seen = _without_negations(text, seen, source)
    comments = _Comments(seen)
    edits = []
    start = seen.find("<")
    while start >= 0:
        end = _tag_end(text, seen, source, start, comments)
        if end > start:
            edits.append((source[start], source[end - 1] + 1, " "))
            start = seen.find("<", end)
        else:
            start = seen.find("<", start + 1)
    return _apply(text, edits)


# -- comparisons ------------------------------------------------------------------------------

_DASHES = "-\u2212\u2010\u2011\u2012\u2013\u2014\u2015"
#: Dashes no arrow is typed with.
_LONG_DASHES = "\u2010\u2011\u2012\u2013\u2014\u2015"
_NUMBER_START = r"\(?(?:(?:[+\-\u2212\u2010-\u2015±~≈]|[$€£¥₹₩₽¢₺₫₪฿])\s?){0,3}"
_NUMBER_AHEAD = re.compile(_NUMBER_START + r"(?:\.?\d|∞)")
#: Marks a writer puts around a value ("< **60**", "< `max`"), passed over to find it.
_WRAPPING = re.compile(r"[*_`\"'“‘«「]{0,4}")
#: What a compared word may stand behind: marks, brackets and its own sign ("-y", "|x|", ".NET").
_OPENING = re.compile(r"[*_`\"'“‘«「(\[{（+\-\u2212\u2010-\u2015±~|.]{0,4}")
#: Symbols a compared value may begin with ("> √2", "> × 3"), beside letters and digits.
_VALUE_SYMBOLS = "√∛×·∑∏∫∂∇Δµμ°#%‰∅"
_OPERAND_ENDS = ")]}%°'\"”’»‰*_`+"
#: After these no space is put before the words.
_NO_SPACE_AFTER = "([{“‘「（"
#: The longest phrase in brackets that is a name or a heading, not two comparisons.
_PHRASE = 80
#: The longest East Asian title taken as one wherever it stands.
_TITLE = 20
#: Sentence punctuation: what stands between such brackets is text with two comparisons in it.
_NOT_IN_A_PHRASE = re.compile(r"[,;:?!\u3001\u3002]|\n")


def _negated(text: str, index: int) -> bool:
    """Whether the bracket at `text[index]` is struck through ("not less than")."""
    if text[index] in BRACKET_LIKE:
        return True
    after = index + 1
    while after < len(text) and unicodedata.category(text[after]) == "Cf":
        after += 1
    return text[after:after + 1] == "\u0338"


def _phrases(text: str, seen: str, source: Sequence[int], signs: list[int]) -> set[int]:
    """The brackets that stand around a phrase or a title ("<Le Monde>", "＜お知らせ＞").

    A tight pair that does not open on a number, holds no sentence punctuation and none of the
    words that join two comparisons, and either

    * an East Asian title: Chinese, Japanese or Korean letters at both ends, no digit, and after
      it nothing, punctuation or a word that follows a title (a particle: "을", "で", "的"); two
      comparisons go on with the value compared ("<阈值而温度>上限"); or
    * a pair with no letter or digit against it (before the `<`, and for ASCII brackets after the
      `>`) that also is wide, holds one word, opens a title ("<Le Monde>"), or has only
      punctuation or nothing around it.
    """
    found: set[int] = set()
    for opening, closing in zip(signs, signs[1:], strict=False):
        if seen[opening] != "<" or seen[closing] != ">" \
                or not 1 < closing - opening <= _PHRASE:
            continue
        inside = seen[opening + 1:closing]
        if inside[0].isspace() or inside[-1].isspace() or inside[0] in "=/" \
                or _NOT_IN_A_PHRASE.search(inside, 1) or _joins_comparisons(inside) \
                or _NUMBER_AHEAD.match(inside):
            continue
        after = _SPACE.match(seen, closing + 1).end()
        if _NUMBER_AHEAD.match(seen, after):
            continue  # "<Target and HR> 60": the second sign compares with what follows
        if _east_asian(inside[0]) and _east_asian(inside[-1]) \
                and source[closing] - source[opening] <= _TITLE \
                and not any(map(str.isdecimal, inside)) \
                and _goes_on_from_a_title(seen, closing + 1):
            found.update((opening, closing))
            continue
        if opening and seen[opening - 1].isalnum():
            continue
        wide = text[source[opening]] > "\x7f" and text[source[closing]] > "\x7f"
        if not wide:
            if seen[closing + 1:closing + 2].isalnum():
                continue
            title = inside[0].isupper() and inside[1:2].islower()
            before = _before(seen, opening)
            alone = (before < 0 or not seen[before].isalnum()) \
                and (after >= len(seen) or not seen[after].isalnum())
            if not (title or alone or len(inside.split()) == 1):
                continue
        found.update((opening, closing))
    return found


def _east_asian(char: str) -> bool:
    """Chinese, Japanese and Korean letters (Hangul also as the jamo a view holds)."""
    return "\u1100" <= char <= "\u11ff" or "\u2e80" <= char <= "\ua4cf" \
        or "\uac00" <= char <= "\ud7ff" or "\uf900" <= char <= "\ufaff" \
        or "\U00020000" <= char <= "\U0003ffff"


#: What follows a title and begins no value that could be compared with.
_ALWAYS_AFTER_A_TITLE = ("を", "の", "です", "という", "的", "是")
#: Particles that also begin ordinary words ("이상", "もう"): they follow a title only when
#: nothing is written against them.
_PARTICLE_AFTER_A_TITLE = (
    "은", "는", "이", "가", "을", "를", "의", "에", "에서", "도", "와", "과", "로", "으로", "라는",
    "이라는", "は", "が", "で", "に", "と", "も", "へ", "や",
)


def _goes_on_from_a_title(seen: str, start: int) -> bool:
    if start >= len(seen) or not seen[start].isalnum():
        return True
    if any(seen.startswith("".join(map(_plain, word)), start) for word in _ALWAYS_AFTER_A_TITLE):
        return True
    for word in _PARTICLE_AFTER_A_TITLE:
        view_of_it = "".join(map(_plain, word))
        end = start + len(view_of_it)
        if seen.startswith(view_of_it, start) and not seen[end:end + 1].isalnum():
            return True
    return False


#: Words that stand between two comparisons in Chinese, Japanese and Korean ("and" and "or" too).
_JOINING = ("且", "或者", "かつ", "または", "이면", "그리고")


_AND_OR = re.compile(r"(?<!\w)(?:and|or)(?!\w)")


def _joins_comparisons(inside: str) -> bool:
    return bool(_AND_OR.search(inside)) \
        or any("".join(map(_plain, word)) in inside for word in _JOINING)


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


def _comparison(text: str, seen: str, source: Sequence[int], at: int,
                french: bool = False) -> tuple[int, int, str] | None:
    """The comparison written with the bracket `seen[at]`: where it starts and ends, and which of
    `<`, `>`, `<=`, `>=` it says. None when that bracket compares nothing.

    A sign compares something when a value follows it. What is left out is what writing uses a
    bracket for: arrows and runs (`->`, `<=>`, `<>`, `>>>`), faces (`>:(`, `>_<`), a line quoted
    with `>`, a tag that was cut off (`a word <b`).
    """
    length = len(seen)
    sign = seen[at]
    first, end = at, at + 1
    previous = seen[at - 1] if at else ""
    negated = _negated(text, source[at])
    if previous == sign or (previous and previous in "<>"):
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
    following = seen[end] if end < length else ""
    if following and following in "<>=|":
        return None
    if following and following in "~" + _DASHES and not _NUMBER_AHEAD.match(seen, end):
        return None  # "<-", "<--"
    if at >= 2 and seen[at - 2] in "<>^" and previous in "_.:;'o":
        return None  # a face
    left = _before(seen, at)
    if left >= 0 and seen[left] in "<>":
        return None  # "< >": a sign beside another compares nothing
    right = _SPACE.match(seen, end).end()
    value = _WRAPPING.match(seen, right).end()
    number = _NUMBER_AHEAD.match(seen, value)
    turned = False
    if previous == "=":
        if sign == "<":
            first, sign = at - 1, "<="  # "=<"
        elif sign == ">" and number:
            first, sign = at - 1, ">="  # "=> 5"
        else:
            return None  # "=>"
    elif previous == "!" and len(sign) == 1 and _after_a_space(seen, at - 1) \
            and (right > end or not french):  # French spaces its "!": "Attention !>60"
        first, turned = at - 1, True  # "x !> 5"; "Caution!>60" is only an exclamation
    elif previous and previous in _DASHES \
            and not (number and (sign[0] == "<" or previous in _LONG_DASHES)):
        return None  # "->"; "25-<30" is a range, and "5 mg—>10" a dash before a value
    if negated or turned:  # "not greater than 5" is "at most 5"
        if not number or len(sign) > 1:
            return None
        sign = ">=" if sign == "<" else "<="
    if sign == "<" and end == at + 1 and _after_a_space(seen, at):
        named = _NAME.match(seen, end)
        if named and named.group() in KNOWN_TAGS:
            after = _SPACE.match(seen, named.end()).end()
            if after >= length or seen[after] in "<>":
                return None  # "a word <b": a tag that was cut off
    if number:
        if sign == "<" and end == at + 1 and right == end and seen[right] == "3" \
                and _heart(seen, at):
            return None
        return first, end, sign
    word = _OPENING.match(seen, right).end()
    if word >= length or not (seen[word].isalnum() or seen[word] in _VALUE_SYMBOLS
                              or unicodedata.category(seen[word]) == "Sc"):
        return None
    if doubled and not (left >= 0 and left < at - 1 and right > end):
        return None  # "<<EOF"
    if previous == "|" and sign == ">" and _after_a_space(seen, at - 1):
        return None  # "|> next"
    if sign == ">" and right > end and left < 0 and seen[word].isupper() \
            and not seen[word + 1:word + 2].isupper():
        return None  # "> The report said": a quoted line
    return first, end, sign


def _operand_end(seen: str, start: int, row: str) -> tuple[int, bool] | None:
    """Where what is compared with ends, for a language that puts the words after it, and whether
    they are written against what follows (a Korean particle: "200 초과이면").

    The whole of the value is taken: the number or word the sign stands before, and what goes on
    with it ("$5 million", "10 만원", "5 - 10", "2 घंटे 30 मिनट"). Nothing is cut in two.
    """
    token = _TOKEN.match(seen, start)
    if not token:
        return None
    units = _unit_words(row)
    parts = [token]
    while True:
        space = _GAP.match(seen, parts[-1].end())
        if not space:
            break
        token = _TOKEN.match(seen, space.end())
        if not token or not _goes_on(parts[-1].group(), token.group(), units, seen, token.end()):
            break
        parts.append(token)
    # What only punctuates is not the value's: "5 - danger". Taken off part by part, never by
    # reading the text again.
    while len(parts) > 1 and not any(c.isalnum() or c in "%°‰$€£¥₹₩" for c in parts[-1].group()):
        parts.pop()
    end = parts[-1].end()
    while end > parts[-1].start() and seen[end - 1] in _AFTER_A_VALUE:
        end -= 1
    if end <= start:
        return None
    if row == "ko":
        for particle in _particles():
            stem = end - len(particle)
            if stem > start and seen.startswith(particle, stem) \
                    and _ends_a_quantity(seen[max(start, stem - 8):stem], units):
                return stem, True
    return end, False


#: A part of a value: up to a space, a bracket, or punctuation that is not inside a number.
_TOKEN = re.compile(r"(?:[^\s<>(,;:]|[,:](?=[0-9]))+")
_GAP = re.compile(r"[ ]{1,3}")
_AFTER_A_VALUE = ".,;:!?)]}'\"”’»」。、！？）।॥"
_CURRENCY_CODE = re.compile(r"(?:[A-Z]{3}|Rs\.?)")
_UNIT_SYMBOLS = (
    r"°\s?[CFK]?|%|‰|(?:km|cm|mm|m|kg|mg|[µμ]g|g|ml|mL|L|ms|s|min|h|[KMGT]B|[kMG]?Hz|kW|W|V|mA|A"
    r"|dB|ppm|hPa|kPa|mmHg|mmol|mol|IU|U|kcal|mph)(?:/[A-Za-zµμ]{1,6})?[23]?|[$€£¥₹₩]"
)
_UNIT = re.compile(rf"(?:{_UNIT_SYMBOLS})")
#: Korean particles that may be written against a quantity.
_PARTICLES = ("이면", "이고", "이며", "이다", "에서", "부터", "까지", "으로", "인", "의", "을",
              "를", "은", "는", "이", "가", "에", "로")


@lru_cache(maxsize=1)
def _particles() -> tuple[str, ...]:
    return tuple("".join(map(_plain, word)) for word in _PARTICLES)


@lru_cache(maxsize=16)
def _unit_words(row: str) -> tuple[str, ...]:
    """The language's unit and number words, and the ones every language writes, as a view
    holds them; longest first."""
    words = (*_comparisons.UNIT_WORDS.get(row, ()), *_comparisons.EVERY_UNIT_WORD)
    return tuple(sorted(("".join(map(_plain, word)) for word in words), key=len, reverse=True))


def _is_a_unit(token: str, units: tuple[str, ...]) -> bool:
    """A unit symbol or word, alone or with a particle against it. A one-syllable particle is
    believed only after a unit of two syllables or more: "원인" and "주의" are words."""
    bare = token.rstrip(_AFTER_A_VALUE)
    if _UNIT.fullmatch(bare):
        return True
    for unit in units:
        if bare == unit:
            return True
        rest = bare[len(unit):]
        if bare.startswith(unit) and rest in _particles() \
                and (len(unit) > _ONE_SYLLABLE or len(rest) > _ONE_SYLLABLE):
            return True
    return False


#: The most letters a view holds for one Korean syllable.
_ONE_SYLLABLE = 3


def _goes_on(previous: str, token: str, units: tuple[str, ...], seen: str, end: int) -> bool:
    """Whether `token`, written after `previous`, belongs to the same value."""
    if not any(map(str.isalnum, token)):
        return True  # "-", "×": kept only when more of the value follows
    if any(map(str.isdecimal, token)):
        # a second number only after what cannot end a value: a sign or currency ("$ 5", "- 20"),
        # a unit ("1시간 30분", "5천만"), or as a group of thousands ("1 000")
        return not any(map(str.isalnum, previous)) \
            or bool(_CURRENCY_CODE.fullmatch(previous)) \
            or (token.rstrip(_AFTER_A_VALUE).isdecimal() and len(token.rstrip(_AFTER_A_VALUE)) == 3
                and previous[-1].isdecimal()) \
            or any(previous.endswith(unit) for unit in units)
    if _CURRENCY_CODE.fullmatch(token) \
            and _NUMBER_AHEAD.match(seen, _SPACE.match(seen, end).end()):
        return True
    return _is_a_unit(token, units)


def _ends_a_quantity(text: str, units: tuple[str, ...]) -> bool:
    return bool(text) and (text[-1].isdecimal() or text[-1] in "%°"
                           or (_ENDS_IN_A_SYMBOL.search(text) is not None)
                           or any(text.endswith(unit) for unit in units))


_ENDS_IN_A_SYMBOL = re.compile(r"[0-9](?:°?[CFK]|[A-Za-zµμ]{1,5}(?:/[A-Za-z]{1,6})?)\Z")


def _say_comparisons(text: str, lang: object) -> str:
    """Every angle bracket left in `text`: said in words where it compares, dropped elsewhere."""
    seen, source = view(text)
    signs = [match.start() for match in _BRACKET.finditer(seen)]
    if not signs:
        return text
    length = len(seen)
    phrases = _phrases(text, seen, source, signs)
    row = _comparisons.language(lang)
    words = _comparisons.WORDS[row]
    said = {"<": words.less, ">": words.greater, "<=": words.at_most, ">=": words.at_least}
    edits: list[tuple[int, int, str]] = []
    done = 0
    for at in signs:
        if at < done:
            continue
        found = None if at in phrases else _comparison(text, seen, source, at, row == "fr")
        if found is None:
            edits.append((source[at], source[at] + 1, " "))
            continue
        first, end, sign = found
        done = end
        whole = (source[first], source[end - 1] + 1)
        if text[whole[1]:whole[1] + 1] == "\u0338":
            whole = (whole[0], whole[1] + 1)  # the stroke of a "not" sign goes with it
        if row in _comparisons.AFTER:
            after = _operand_end(seen, _SPACE.match(seen, end).end(), row)
            if after is not None:
                operand, against = after
                place = source[operand] if operand < length else len(text)
                gap = " " if text[place:place + 1].isalnum() and not against else ""
                edits.append((*whole, " "))
                edits.append((place, place, f" {said[sign]}{gap}"))
                continue
        if row in _comparisons.UNSPACED:
            left = " " if first and seen[first - 1].isspace() else ""
            right = " " if end < length and seen[end].isspace() else ""
        else:
            left = "" if first and seen[first - 1] in _NO_SPACE_AFTER else " "
            right = " "
        edits.append((*whole, f"{left}{said[sign]}{right}"))
    return _apply(text, edits)


# -- raw phonemes -----------------------------------------------------------------------------

# phoonnx and eSpeak read `[[ ... ]]` as phonemes, past every normaliser.
_DOUBLED = re.compile(r"\[(?=\[)|\](?=\])")


def _break_phonemes(text: str) -> str:
    seen, source = view(text)
    edits = []
    for match in _DOUBLED.finditer(seen):
        first, second = source[match.start()], source[match.start() + 1]
        edits.append((first, first + 1, " ") if first == second else (second, second, " "))
    return _apply(text, edits)


def strip_markup(text: str, lang: object = None) -> str:
    """`text` with every tag removed, no angle bracket left and no `[[` or `]]`: comparison signs
    become the words of `lang`. Entities are not read here. Linear in the length of `text`."""
    if not isinstance(text, str):
        return ""
    text = _NOT_XML.sub(" ", text)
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
_WWW = re.compile(
    r"(?<![a-z0-9_@\-])(?<![a-z0-9_\-]\.)www[0-9]{0,3}(?:\.[a-z0-9_\-]++)++",
    re.IGNORECASE | re.ASCII,
)
_TOP_LEVEL = re.compile(r"xn--[a-z0-9\-]{2,59}|[a-z]{2,63}", re.IGNORECASE | re.ASCII)
_PORT_AND_PATH = re.compile(r"(?::[0-9]{1,5})?(?:[/?#][!-~]*)?")
_SCHEME_CHARACTERS = frozenset("abcdefghijklmnopqrstuvwxyz0123456789+.-")
_AFTER_AN_ADDRESS = ".,;:!?)]}'\""


def _remove_www(text: str) -> str:
    """A `www.` address with a host and a domain goes whole, with the scheme before it."""
    seen, source = view(text)
    edits = []
    done = 0
    for match in _WWW.finditer(seen):
        start = match.start()
        labels = match.group().split(".")
        if start < done or len(labels) < 3 or not _TOP_LEVEL.fullmatch(labels[-1]):
            continue  # inside the last address's path, or "www.example": not safely an address
        done = _PORT_AND_PATH.match(seen, match.end()).end()  # type: ignore[union-attr]
        end = start + len(seen[start:done].rstrip(_AFTER_AN_ADDRESS))
        if seen[max(0, start - 3):start] == "://":
            scheme = start - 3
            while scheme > 0 and start - scheme < 43 \
                    and seen[scheme - 1].lower() in _SCHEME_CHARACTERS:
                scheme -= 1
            if any(c.isalpha() for c in seen[scheme:start - 3]):
                start = scheme
        edits.append((source[start], source[end - 1] + 1, " "))
    return _apply(text, edits)


def _break_schemes(text: str) -> str:
    """Every `://` becomes a space. One hidden behind marks or invisible characters takes every
    colon and slash of the text with it."""
    seen, source = view(text)
    found = [match.start() for match in re.finditer("://", seen)]
    if not found:
        return text
    if all(source[at + 1] == source[at] + 1 and source[at + 2] == source[at] + 2 for at in found):
        return _apply(text, [(source[at], source[at] + 3, " ") for at in found])
    return _apply(text, [(source[at], source[at] + 1, " ")
                         for at, char in enumerate(seen) if char in ":/"])


# -- the cleaner ------------------------------------------------------------------------------


_SENTENCE_ENDS = ".!?\u3002\uff01\uff1f"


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
    end = len(kept)
    while True:  # one written word at a time, from the end: "1 000 000"
        start = end
        while start and not kept[start - 1].isspace() and not _east_asian(kept[start - 1]):
            start -= 1
        if not any(map(str.isdecimal, kept[start:end])):
            return kept[:end]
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
        head = _whole_numbers(text[:limit], text[limit:limit + 3])
        return _UNFINISHED_FLAG.sub("", head).rstrip(" " + _INVISIBLE)
    cut = text[: limit - 1]  # the ellipsis is one of the `limit` characters
    space = cut.rfind(" ")
    if space >= (limit - 1) * 0.6:
        cut = cut[:space]
    cut = _whole_numbers(cut, text[len(cut):len(cut) + 3])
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
    return _whole_numbers(text[:end], text[end:end + 3])


def _clean_once(text: str, lang: object) -> str:
    text = unescape(_read(text))[:READ_AT_MOST]
    if not text.isprintable():  # nothing printable is a character to replace
        text = "".join(map(_character, text))
    text = strip_markup(text, lang)
    text = _break_schemes(_remove_www(text))
    text = _settle(_break_phonemes(text))
    return " ".join(text.split())


def _unsafe(text: str) -> bool:
    seen = view(text)[0]
    return any(needle in seen for needle in ("<", ">", "://", "[[", "]]"))


def speakable(value: object, limit: object, default_limit: int, lang: object = None) -> str:
    """The work of `safety.speakable`, which documents it."""
    if not isinstance(value, str):
        return ""
    try:
        limit = int(limit)  # type: ignore[call-overload]
    except (TypeError, ValueError, OverflowError):
        limit = default_limit
    limit = max(0, min(limit, READ_AT_MOST))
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
    text = unescape(_read(text))[:READ_AT_MOST]
    # Comparison words can lengthen it: what comes back stays within the same bound.
    return _cut(" ".join(strip_markup(text, lang).split()), READ_AT_MOST)
