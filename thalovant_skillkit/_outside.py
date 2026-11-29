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
            if not _spells_a_tag(seen, said, match.start(), last + 1):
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
#: "About", as the languages write it.
_APPROXIMATELY = "~≈∼〜⁓≃≅"
_NUMBER_START = (
    r"\(?(?:(?:[+\-−‐-―±" + _APPROXIMATELY
    + r"]|[$€£¥₹₩₽¢₺₫₪฿])\s?){0,3}"
)
_NUMBER_AHEAD = re.compile(_NUMBER_START + r"(?:\.?\d|∞)")
#: What a writer puts around a value ("< **60**", "> „60“", "> 【60】"), passed over to find it.
_AROUND = "*_`\"'“‘„‚«‹「『【〔《〈"
_WRAPPING = re.compile("[" + _AROUND + r"\[{]{0,4}")
#: What a compared word may stand behind: marks, brackets and its own sign ("-y", "|x|", ".NET").
_OPENING = re.compile(
    "[" + _AROUND + _APPROXIMATELY + r"(\[{（+\-−‐-―±|.]{0,4}"
)
#: Symbols a compared value may begin with ("> √2", "> × 3"), beside letters and digits.
_VALUE_SYMBOLS = "√∛×·∑∏∫∂∇Δµμ°#%‰∅"
_OPERAND_ENDS = ")]}%°'\"”’»‰*_`+"
#: After these no space is put before the words.
_NO_SPACE_AFTER = "([{“‘„「【（"
#: The longest phrase in brackets that is a name or a heading, not two comparisons.
_PHRASE = 80
#: The longest East Asian title taken as one wherever it stands.
_TITLE = 20
#: Sentence punctuation: what stands between such brackets is text with two comparisons in it.
_NOT_IN_A_PHRASE = re.compile(r"[,;:?!、。]|\n")


def _negated(text: str, index: int) -> bool:
    """Whether the bracket at `text[index]` is struck through ("not less than")."""
    if text[index] in BRACKET_LIKE:
        return True
    after = index + 1
    while after < len(text) and unicodedata.category(text[after]) == "Cf":
        after += 1
    return text[after:after + 1] == "\u0338"


def _phrases(text: str, seen: str, source: Sequence[int], signs: list[int]) -> set[int]:
    """The brackets that stand around a label, a title or a phrase ("<Le Monde>", "按<确定>键").

    A tight pair that does not open on a number, holds no sentence punctuation and none of the
    words that join two comparisons, and either

    * a label in Chinese, Japanese, Korean or Thai: letters of those scripts at both ends, no
      digit, at most `_TITLE` long, whatever stands around it; or
    * a pair with no number after it and no letter or digit against it (before the `<`, and for
      ASCII brackets after the `>`) that also is wide, holds one word, opens a title
      ("<Le Monde>"), is a phrase of Latin, Greek or Cyrillic words without a digit
      ("<any key>"), or has only punctuation or nothing around it.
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
        digits = any(map(str.isdecimal, inside))
        if _unspaced_letter(inside[0]) and _unspaced_letter(inside[-1]) and not digits \
                and source[closing] - source[opening] <= _TITLE:
            found.update((opening, closing))
            continue
        after = _SPACE.match(seen, closing + 1).end()
        if _NUMBER_AHEAD.match(seen, after):
            continue  # "<Target> 60": the second sign compares with what follows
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
            phrase = not digits and all(c < "\u0530" for c in inside if c.isalpha())
            if not (title or alone or phrase or len(inside.split()) == 1):
                continue
        found.update((opening, closing))
    return found


def _unspaced_letter(char: str) -> bool:
    """A letter of Chinese, Japanese, Korean (Hangul also as the jamo a view holds), Thai, Lao,
    Myanmar or Khmer."""
    return _east_asian(char) or _southeast_asian(char)


def _east_asian(char: str) -> bool:
    return "\u1100" <= char <= "\u11ff" or "\u2e80" <= char <= "\ua4cf" \
        or "\uac00" <= char <= "\ud7ff" or "\uf900" <= char <= "\ufaff" \
        or "\U00020000" <= char <= "\U0003ffff"


#: Words that join two comparisons wherever they stand between the signs.
_JOINING = ("且", "或者", "かつ", "または", "이면",
            "그리고", "이고", "거나", "และ",
            "หรือ", "แต่")
#: Ones that also begin or end ordinary labels ("後で", "和平"): only with
#: something on both sides of them.
_JOINING_BETWEEN = ("而", "和", "或", "时", "で")
#: "And", "or" and "but" in Latin and Cyrillic writing.
_AND_OR = re.compile(
    r"(?<!\w)(?:and|or|but|while|et|ou|mais|und|oder|aber|y|o|pero|\u0438|\u0438\u043b\u0438)(?!\w)"
)


def _joins_comparisons(inside: str) -> bool:
    if _AND_OR.search(inside) or any(word in inside for word in _viewed(_JOINING)):
        return True
    for seen in _viewed(_JOINING_BETWEEN):
        at = inside.find(seen, 1)
        if 0 < at < len(inside) - len(seen):
            return True
    return False


# -- menu paths -------------------------------------------------------------------------------

#: The first step of a menu path, as the languages the fleet speaks write it.
_MENU_ROOTS = (
    "settings", "preferences", "menu", "file", "configuration", "réglages",
    "paramètres", "préférences", "fichier", "einstellungen", "menü",
    "datei", "ajustes", "configuración", "preferencias", "menú", "archivo",
    "impostazioni", "configurações", "definições", "instellingen",
    "inställningar", "indstillinger", "innstillinger", "asetukset", "ustawienia",
    "nastavení", "nastavenia", "настройки",
    "параметры", "меню",
    "налаштування",
    "параметри", "postavke", "nastavitve",
    "setări", "beállítások", "ρυθμίσεις", "ayarlar",
    "الإعدادات", "הגדרות",
    "تنظیمات", "सेटिंग्स",
    "सेटिंग", "सेटिंग्ज़", "मेनू",
    "সেটিংস", "মেনু",
    "การตั้งค่า", "ตั้งค่า", "เมนู",
    "cài đặt", "pengaturan", "tetapan", "设置", "菜单", "設定",
    "選單", "メニュー", "설정", "메뉴", "configuració",
    "paràmetres", "axustes", "ezarpenak", "seaded", "iestatījumi", "nustatymai",
    "parametrlər", "mipangilio",
)
#: What may stand against a root in writing without spaces: "to", "open", "press", "'s".
_BEFORE_A_ROOT = "到入开開击擊按点點往在的の"
_CLOSING_A_LABEL = "\"'\u201d\u2019\u00bb\u300d\u300f\u3011)\uff09*_`"
# What a step of a path is written with: no sentence punctuation, an ellipsis excepted.
_A_STEP = re.compile(r"(?:[^<>\n.,;:!?\u3002\u3001\d\u2026]|\.\.\.|\u2026){1,40}")


@lru_cache(maxsize=1)
def _roots() -> tuple[str, ...]:
    return tuple(root.casefold() for root in _viewed(_MENU_ROOTS))


def _starts_a_path(seen: str, at: int) -> bool:
    """Whether the step before the `>` at `seen[at]`, on the same line, is where a menu path
    starts: "Settings", "Fichier", "设置". A capital where the script has capitals."""
    end = at
    while end and seen[end - 1] not in "\r\n" \
            and (seen[end - 1].isspace() or seen[end - 1] in _CLOSING_A_LABEL):
        end -= 1
    tail = seen[max(0, end - 24):end]
    folded = tail.casefold()
    if len(folded) != len(tail) or not folded.endswith(_roots()):
        return False
    for root in _roots():
        if not folded.endswith(root):
            continue
        first = end - len(root)
        if seen[first].islower():
            return False
        before = seen[first - 1] if first else ""
        if not before.isalnum() or (_unspaced_letter(seen[first]) and before in _BEFORE_A_ROOT):
            return True
    return False


def _menu_paths(seen: str, signs: list[int]) -> set[int]:
    """The `>` signs that separate the steps of a menu path. Only a path that starts where a menu
    does is taken for one: "Gold > Silver" and "LDL > HDL" are comparisons."""
    found: set[int] = set()
    last = -1
    for at in signs:
        if seen[at] != ">" or seen[at + 1:at + 2] in ("=", ">"):
            continue
        after = _SPACE.match(seen, at + 1).end()
        step = _WRAPPING.match(seen, after).end()
        if not seen[step:step + 1].isalpha():
            continue
        if (last >= 0 and at - last <= 41 and _A_STEP.fullmatch(seen, last + 1, at)) \
                or _starts_a_path(seen, at):
            found.add(at)
            last = at
    return found


#: A pause, where the words of a language would be wrong.
_PAUSE = {"ja": "\u3001", "zh": "\uff0c", "zh-Hant": "\uff0c"}


def _closed_neutralised(seen: str) -> set[int]:
    """The `>` that closes a "‹": a service shows a tag it neutralised as "‹br>"."""
    found: set[int] = set()
    opened = -1
    for match in _QUOTES_AND_SIGNS.finditer(seen):
        char = match.group()
        if char == "\u2039":
            opened = match.start()
            continue
        if char == ">" and 0 <= opened and match.start() - opened <= 300 \
                and seen[match.start() + 1:match.start() + 2] != "=":
            found.add(match.start())
        opened = -1
    return found


_QUOTES_AND_SIGNS = re.compile("[\u2039\u203a<>\n]")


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
    else:
        apart = _SPACED_EQUALS.match(seen, end)
        if apart:  # "x < = 5"
            sign, end = sign + "=", apart.end()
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
        if sign[0] == ">":
            return None  # "=>" is an arrow
        if sign == "<":
            first, sign = at - 1, "<="  # "=<"
    elif previous == "!" and len(sign) == 1 and _after_a_space(seen, at - 1) \
            and (right > end or not french):  # French spaces its "!": "Attention !>60"
        first, turned = at - 1, True  # "x !> 5"; "Caution!>60" is only an exclamation
    elif previous and previous in _DASHES \
            and not (number and (sign[0] == "<" or previous in _LONG_DASHES)):
        return None  # "->"; "25-<30" is a range, and "5 mg—>10" a dash before a value
    if negated or turned:  # "not greater than 5" is "at most 5"
        # a word is believed only where the sign stands between two: "x ≮ y"
        between = left >= 0 and seen[left].isalnum() and (left < at - 1) == (right > end)
        if len(sign) > 1 or not (number or (negated and between)):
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


def _operand_end(seen: str, start: int, row: str) -> tuple[int, bool, bool] | None:
    """Where what is compared with ends, for a language that puts the words after it; whether they
    are written against what follows (a Korean particle: "200 초과이면"); and whether a number
    is in it.

    The whole of the value is taken: up to three words that lead to its number ("영하 5도",
    "लगभग 5 डिग्री"), the number, and what goes on with it ("$5 million", "10 만원",
    "5 - 10"). Without a number it is the next word, and the unit or number words after it: the
    words never move further than that.
    """
    token = _TOKEN.match(seen, start)
    if not token:
        return None
    units = _unit_words(row)
    parts = [token]
    if not _counts(token.group(), row):
        leading = [token]
        while len(leading) <= _LEADING_WORDS:
            last = leading[-1].group()
            space = _GAP.match(seen, leading[-1].end())
            if not space or (last[-1] in _AFTER_A_VALUE and not _CURRENCY_CODE.fullmatch(last)):
                break
            token = _TOKEN.match(seen, space.end())
            if not token:
                break
            leading.append(token)
            if _counts(token.group(), row):
                parts = leading
                break
    numbered = _counts(parts[-1].group(), row)
    while True:
        space = _GAP.match(seen, parts[-1].end())
        if not space:
            break
        token = _TOKEN.match(seen, space.end())
        if not token:
            break
        if numbered:
            if not _goes_on(parts[-1].group(), token.group(), units, seen, token.end()):
                break
        elif parts[-1].group()[-1] in _AFTER_A_VALUE \
                or not _is_a_unit(token.group(), units, seen, token.end()):
            break
        parts.append(token)
    # What only punctuates is not the value's: "5 - danger". Taken off part by part, never by
    # reading the text again.
    while len(parts) > 1 and not any(c.isalnum() or c in _COUNTS for c in parts[-1].group()):
        parts.pop()
    end = parts[-1].end()
    while end > parts[-1].start() and seen[end - 1] in _AFTER_A_VALUE:
        end -= 1
    if end <= start:
        return None
    numbered = numbered or any(_counts(part.group(), row) for part in parts)
    if row == "ko":
        for particle in _particles():
            stem = end - len(particle)
            if stem > start and seen.startswith(particle, stem) \
                    and _ends_a_quantity(seen[max(start, stem - 8):stem], units):
                return stem, True, numbered
    return end, False, numbered


#: Signs that make a part of a value on their own.
_COUNTS = "%°‰$€£¥₹₩"
#: The most words before a number that still belong to it.
_LEADING_WORDS = 3


def _counts(token: str, row: str) -> bool:
    """Whether `token` is, or holds, a number: a digit, or a word that counts ("सौ", "만")."""
    if any(map(str.isdecimal, token)):
        return True
    return token.rstrip(_AFTER_A_VALUE) in _viewed(_comparisons.NUMBER_WORDS.get(row, ()))


def _follows_a_number(seen: str, first: int, row: str) -> bool:
    """Whether the sign at `seen[first]` stands after a number and its units ("5분 <")."""
    end = _before(seen, first) + 1
    units = _unit_words(row)
    for _ in range(3):
        if end <= 0:
            return False
        start = end
        while start and end - start < 24 and not seen[start - 1].isspace() \
                and seen[start - 1] not in "<>":
            start -= 1
        token = seen[start:end]
        if any(map(str.isdecimal, token)):
            return True
        if not _is_a_unit(token, units, seen, end):
            return False
        end = _before(seen, start) + 1
    return False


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


def _is_a_unit(token: str, units: tuple[str, ...], seen: str, end: int) -> bool:
    """A unit symbol or word, alone or with a particle against it. A one-syllable particle is
    believed only after a unit of two syllables or more: "원인" and "주의" are words. "일"
    before "때" or "경우" is "when it is", not a day. `end` is where `token` ends in `seen`."""
    bare = token.rstrip(_AFTER_A_VALUE)
    if bare in _viewed(("일",)):
        if seen[end:end + 12].lstrip().startswith(_viewed(("때", "경우"))):
            return False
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
    return _is_a_unit(token, units, seen, end)


def _ends_a_quantity(text: str, units: tuple[str, ...]) -> bool:
    return bool(text) and (text[-1].isdecimal() or text[-1] in "%°"
                           or (_ENDS_IN_A_SYMBOL.search(text) is not None)
                           or any(text.endswith(unit) for unit in units))


_ENDS_IN_A_SYMBOL = re.compile(r"[0-9](?:°?[CFK]|[A-Za-zµμ]{1,5}(?:/[A-Za-z]{1,6})?)\Z")


def _say_comparisons(text: str, lang: object) -> str:
    """Every angle bracket left in `text`: said in words where it compares, a pause between the
    steps of a menu path, dropped elsewhere."""
    seen, source = view(text)
    signs = [match.start() for match in _BRACKET.finditer(seen)]
    if not signs:
        return text
    length = len(seen)
    silent = _phrases(text, seen, source, signs) | _closed_neutralised(seen)
    paths = _menu_paths(seen, signs)
    row = _comparisons.language(lang)
    words = _comparisons.WORDS[row]
    said = {"<": words.less, ">": words.greater, "<=": words.at_most, ">=": words.at_least}
    edits: list[tuple[int, int, str]] = []
    done = 0
    for at in signs:
        if at < done:
            continue
        found = None if at in silent else _comparison(text, seen, source, at, row == "fr")
        if found is None:
            edits.append((source[at], source[at] + 1, " "))
            continue
        first, end, sign = found
        done = end
        if at in paths:
            # from the end of the step before (found on this line) to the start of the next
            step = _before(seen, at)
            right = _SPACE.match(seen, end).end()
            edits.append((source[step] + 1, source[right], _PAUSE.get(row, ", ")))
            continue
        whole = (source[first], source[end - 1] + 1)
        if text[whole[1]:whole[1] + 1] == "\u0338":
            whole = (whole[0], whole[1] + 1)  # the stroke of a "not" sign goes with it
        word = said[sign]
        if row in _comparisons.AFTER:
            value = _operand_end(seen, _SPACE.match(seen, end).end(), row)
            if value is not None:
                operand, against, numbered = value
                if not numbered and _follows_a_number(seen, first, row):
                    # "5분 < 대기": the number is on the left, so it is said of it, turned round
                    word = said[_TURNED[sign]]
                else:
                    place = source[operand] if operand < length else len(text)
                    gap = " " if text[place:place + 1].isalnum() and not against else ""
                    edits.append((*whole, " "))
                    edits.append((place, place, f" {word}{gap}"))
                    continue
        if row in _comparisons.UNSPACED:
            left_gap = " " if first and seen[first - 1].isspace() else ""
            right_gap = " " if end < length and seen[end].isspace() else ""
        else:
            left_gap = "" if first and seen[first - 1] in _NO_SPACE_AFTER else " "
            right_gap = " "
        joined = _contracted(seen, end, row, word)
        if joined is not None:
            word, article_end = joined
            whole, right_gap = (whole[0], source[article_end - 1] + 1), ""
            done = article_end
        edits.append((*whole, f"{left_gap}{word}{right_gap}"))
    return _apply(text, edits)


_TURNED = {"<": ">", ">": "<", "<=": ">=", ">=": "<="}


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
_WWW = re.compile(
    r"(?<![A-Za-z0-9_@\-])(?<![A-Za-z0-9_\-]\.)[Ww]{3}[0-9]{0,3}"
    r"(?:\.(?:(?!(?<=[^\x00-\x7f])[Ww]{3}[0-9]{0,3}\.)[A-Za-z0-9_\-]|[^\x00-\x7f\W])++)++"
)
_TOP_LEVEL = re.compile(r"xn--[a-z0-9\-]{2,59}|[a-z]{2,63}", re.IGNORECASE | re.ASCII)
_ASCII_HEAD = re.compile(r"[a-z0-9_\-]*", re.IGNORECASE | re.ASCII)
#: Top-level domains written in their own script.
_NATIVE_TOP_LEVELS = (
    "рф", "рус", "москва", "сайт", "онлайн", "бел", "укр", "қаз", "срб", "мкд", "бг",
    "ею", "ευ", "ελ",
    "中国", "中國", "公司", "网络", "網絡", "網路", "在线", "网址", "香港", "台湾", "台灣", "澳門",
    "한국", "닷컴", "ไทย", "コム", "みんな", "भारत", "বাংলা", "இந்தியா",
    "مصر", "السعودية", "امارات", "ישראל",
)
_PORT_AND_PATH = re.compile(r"(?::[0-9]{1,5})?(?:[/?#][!-~]*)?")
_SCHEME_CHARACTERS = frozenset("abcdefghijklmnopqrstuvwxyz0123456789+.-")
_AFTER_AN_ADDRESS = ".,;:!?)]}'\""


def _host(labels: list[str]) -> str:
    """The part of `labels`, a dotted run from "www" on, that is a host with a top-level domain,
    or "": a name in its own script may be part of it, writing that merely follows it is not."""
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
    end = len(labels)
    while end and not labels[end - 1][0].isascii():  # a sentence goes on after the address
        end -= 1
    if end >= 3 and _TOP_LEVEL.fullmatch(labels[end - 1]):
        return ".".join(labels[:end])
    plain = labels[:first]  # the ASCII it begins with, judged by itself
    if first < len(labels):
        head = _ASCII_HEAD.match(labels[first]).group()  # type: ignore[union-attr]
        plain += [head] if head else []
    if len(plain) >= 3 and _TOP_LEVEL.fullmatch(plain[-1]):
        return ".".join(plain)
    return ""  # "www.example": not safely an address


def _remove_www(text: str) -> str:
    """A `www.` address with a host and a domain goes whole, with the scheme before it."""
    seen, source = view(text)
    edits = []
    done = 0
    for match in _WWW.finditer(seen):
        start = match.start()
        if start < done:
            continue  # inside the last address's path
        host = _host(match.group().split("."))
        if not host:
            continue
        done = _PORT_AND_PATH.match(seen, start + len(host)).end()  # type: ignore[union-attr]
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


#: Chinese, Japanese and Korean number multipliers. One is part of the figure it follows, and
#: the figure may go on after it.
_MULTIPLIERS = frozenset("十百千万亿兆萬億仟佰拾" "만억조천백십")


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
        while start and not kept[start - 1].isspace() \
                and (kept[start - 1] in _MULTIPLIERS or not _east_asian(kept[start - 1])):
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


def _unsafe(text: str) -> bool:
    seen = view(text)[0]
    return any(needle in seen for needle in ("<", ">", "://", "[[", "]]"))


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
    said = _strip_tags_and_entities(str.__str__(text), lang)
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
