"""What a skill may say aloud and which addresses it may dial, when text and URL are not its own.

Names, titles and whole sentences come from servers the household controls but also from providers
it does not, and they end up in speakers that render SSML: a tag or a link in one must never reach
them. `speakable` is the ONE skill-side cleaner: every skill passes text that came from outside
through it before it is spoken, and a cleaned text holds no angle bracket and no `[[`, so no speech
engine can read it as markup or phonemes. A comparison sign is not lost with the markup: it is said
in words, in the language the skill names (`lang=`). The hub's side (`thalovant-connector-spec`,
which the home router uses) has its own cleaner; `docs/reference.md` lists where the two differ.

A server URL is typed by whoever configures the skill and the token travels with every request: a
URL that would leak it, reach this machine or reach inside the cluster is refused before a socket
opens, and the address that is finally dialled is checked again (`vetted_addresses`,
`dial_vetted`). Pure functions: no OVOS, no network except `vetted_addresses` and `dial_vetted`.

    from thalovant_skillkit.safety import speakable, url_problem

    line = speakable(track["name"], lang=lang)              # words only, one line, at most 120
    said = speakable(answer["speech"], 600, lang=lang)      # a whole sentence somebody else wrote
    why = url_problem(normalize_base_url(typed))            # "" when it may be dialled

`lang` is 0.41's. A skill whose kit floor is lower checks for it before passing it
(`docs/reference.md`, "Older kits"); one whose floor is older than this module imports it behind a
guard, and the guard's fallback strips tags and addresses itself.
"""

from __future__ import annotations

import ipaddress
import re
import socket
import unicodedata
from typing import Any
from urllib.parse import urlsplit, urlunsplit

from . import _outside

# Re-exported: skills and tests read them from here.
from ._outside import BRACKET_LIKE, ELLIPSIS, MAX_TAG_PASSES, READ_AT_MOST  # noqa: F401

__all__ = [
    "MAX_SPOKEN_NAME",
    "UnsafeAddress",
    "address_problem",
    "canonical_host",
    "contains_url",
    "dial_vetted",
    "normalize_base_url",
    "speakable",
    "strip_markup",
    "url_problem",
    "vetted_addresses",
]

#: The longest name (title, show, room) said in one line.
MAX_SPOKEN_NAME = 120

# A scheme is bounded here so that a long run of letters is not read once from every one of them.
_URL = re.compile(r"[a-z][a-z0-9+.-]{0,60}://|www\.", re.IGNORECASE)


def contains_url(value: Any) -> bool:
    """Whether `value` carries something address-like (a scheme and `://`, or `www.`)."""
    return isinstance(value, str) and bool(_URL.search(value))


def strip_markup(text: str, *, lang: str | None = None) -> str:
    """`text` with every tag removed, no angle bracket left, and no `[[` or `]]`.

    Tags go until nothing changes (a tag built from the pieces around another one, `<au<b>dio>`,
    goes on the next pass; at most `MAX_TAG_PASSES` passes). A comparison sign (`<`, `>`, `<=`,
    `>=`, "\u2264", "\u2265") with a number right next to it is then said in the words of `lang`
    ("never > 60" is "never greater than 60"; English for a language the kit has no words for, and
    when `lang` is not given); every other angle bracket becomes a space, and so does a character
    that would fold into one, and every other "\u2264" and "\u2265" stays as written. `[[` and
    `]]` (raw phonemes to a voice) are broken by a space. Entities are NOT read here:
    `speakable` and `ssml.strip_tags` read them first, so that `&lt;audio&gt;` is a tag before it
    is removed. The rest of the text is left as it was, and the work is linear in its length.
    """
    return _outside.strip_markup(text, lang)


def speakable(value: Any, limit: int = MAX_SPOKEN_NAME, *, lang: str | None = None) -> str:
    """`value` as words a voice can say: never markup, phoneme syntax or a scheme address. ""
    for anything that is not text. Never raises.

    The one cleaner for outside text. `lang` is the language of the reply (`fr-CA`, `zh_TW`); it
    chooses the words a comparison sign is said with. In this order:

    1. the first `READ_AT_MOST` characters are read (up to three more are looked at, only to tell
       whether the text stops inside a number or a word there), and their HTML entities until
       none is left, so an entity-encoded tag (`&lt;audio ...&gt;`) is a tag before it is removed;
    2. control, bidirectional and other format characters, surrogates and private-use characters
       become spaces; soft hyphens and the like are deleted from inside their words;
    3. tags are removed until nothing changes (SSML, HTML, comments, `<|...|>`, links in
       brackets, also spelled with fullwidth or look-alike characters); a comparison sign with a
       number right next to it is said in words ("x < 5" is "x less than 5"); every other angle
       bracket is dropped (`strip_markup`);
    4. a `www.` address goes whole (also behind a written "\\n" or a "-"; a mail address stays),
       and every other `://` becomes a space, as do a web scheme's colon before backslashes and
       the backslashes of a network path to a host name;
    5. `[[` and `]]` are broken by a space; where a reader that decodes again, also after cutting
       the words short, would still find markup or an address, every `&` gets a space after it;
    6. whitespace is collapsed to one line, and a text longer than `limit` (never more than
       `READ_AT_MOST`) is cut at a word and closed with an ellipsis. The result is never longer
       than `limit`.

    Ordinary writing is not folded or rewritten: Thai and Lao vowels, Chinese and Japanese
    punctuation, "½", "m²", "1º", "™", Persian and Indic joiners, the Thai zero-width space and
    emoji sequences come back as they were. Cleaning what was already cleaned changes nothing, so
    a skill may clean a value and the kit clean the sentence it went into.
    """
    return _outside.speakable(value, limit, MAX_SPOKEN_NAME, lang)


# -- URLs
# ---------------------------------------------------------------------------------------------

#: Names that only ever mean the cluster or the machine the skill runs on.
_INTERNAL_SUFFIXES = (".svc", ".cluster.local", ".internal", ".localdomain")
#: Names a LAN gives its own machines: a plain http:// or ws:// to one of these never crosses the
#: internet.
_LAN_SUFFIXES = (".local", ".lan", ".home.arpa", ".home")
_INTERNAL_NAMES = ("localhost.localdomain", "metadata.google.internal")
_PLAIN_SCHEMES = ("http", "ws")


def normalize_base_url(raw: str) -> str:
    """The base URL (`scheme://host:port/prefix`) for what the owner typed, or "" if unusable.

    Accepts `http(s)://host:port[/prefix]` and a bare `host:port` (taken as http). Credentials,
    query and fragment are dropped: the token is its own setting. Whitespace, control characters or
    more than 300 characters make it unusable.
    """
    text = (raw or "").strip() if isinstance(raw, str) else ""
    if not text or len(text) > 300 or any(c in text for c in "\r\n\t "):
        return ""
    if "://" not in text:
        text = "http://" + text
    try:
        parts = urlsplit(text)
        port = parts.port
    except ValueError:
        return ""
    scheme = parts.scheme.lower()
    if scheme not in ("http", "https") or not parts.hostname:
        return ""
    if _read_two_ways(parts.netloc, parts.hostname):
        return ""
    host = parts.hostname
    if ":" in host:
        host = f"[{host}]"
    netloc = f"{host}:{port}" if port else host
    return urlunsplit((scheme, netloc, parts.path.rstrip("/"), "", ""))


def _read_two_ways(authority: str, hostname: str) -> bool:
    """Whether `urlsplit` and what dials (`requests`, urllib) would name different hosts: a
    backslash ends the authority for urllib3 only, and `%31%32%37.0.0.1` is decoded by both
    dialers and not by `urlsplit`. An IPv6 zone keeps its "%"."""
    return "\\" in authority or ("%" in hostname and ":" not in hostname)


#: Unicode full stops the IDNA codec reads as label separators ("kubernetes.default。svc").
_UNICODE_DOTS = str.maketrans({"\u3002": ".", "\uff0e": ".", "\uff61": "."})
#: Numbers-and-dots hosts that `getaddrinfo` accepts on Linux (`inet_aton`: `134744072`, `0x7f.1`).
_NUMERIC_HOST = re.compile(r"^(?:0x[0-9a-f]+|[0-9]+)(?:\.(?:0x[0-9a-f]+|[0-9]+)){0,3}$")


def canonical_host(host: str) -> str | None:
    """The host as the resolver will read it: lower case, ASCII (IDNA), no trailing dot, and a
    numbers-and-dots form (`134744072`) as the dotted quad it means. "" for no host, None for a name
    that cannot be encoded (a label over 63 characters, an invalid code point)."""
    if not isinstance(host, str):
        return None
    host = host.translate(_UNICODE_DOTS).lower().rstrip(".")
    # The IDNA codec keeps ASCII NUL and other control characters, and the C resolver stops reading
    # at a NUL: "kubernetes.default.svc\x00.local" would pass for a ".local" name and resolve as the
    # cluster's. A host holds no control, format or space character at all.
    if any(unicodedata.category(char)[0] in "CZ" for char in host):
        return None
    if not host or ":" in host:  # empty, or an IPv6 literal (judged as an address)
        return host
    try:
        host = host.encode("idna").decode("ascii")
    except UnicodeError:
        return None
    if _NUMERIC_HOST.fullmatch(host):
        try:
            return socket.inet_ntoa(socket.inet_aton(host))
        except OSError:
            return None
    return host


def _lan_address(address: ipaddress.IPv4Address | ipaddress.IPv6Address) -> bool:
    mapped = getattr(address, "ipv4_mapped", None) or address
    return bool(mapped.is_private or mapped.is_loopback)


#: Cloud metadata services that do not sit in a link-local range (the link-local ones,
#: 169.254.169.254 and 169.254.170.2, are refused with their range).
_METADATA = frozenset(
    ipaddress.ip_address(text)
    for text in ("100.100.100.200", "fd00:ec2::254", "fd00:ec2::23", "192.0.0.192")
)

#: NAT64: the last four bytes are the IPv4 address a translator dials.
_NAT64 = ipaddress.ip_network("64:ff9b::/96")
#: NAT64 for local use (RFC 8215): each network picks its own prefix length inside this block.
_NAT64_LOCAL = ipaddress.ip_network("64:ff9b:1::/48")


def _may_carry_to_metadata(address) -> bool:
    """Whether a local translator could take `address` to a metadata or link-local one, read
    with each prefix length the block holds: /48, /56, /64 or /96 (RFC 6052). Which one the
    network uses cannot be told from the address."""
    if address.version != 6 or address not in _NAT64_LOCAL:
        return False
    packed = address.packed
    # Byte 8 is reserved, so the shorter prefixes split the IPv4 address around it.
    targets = (packed[6:8] + packed[9:11], packed[7:8] + packed[9:12],
               packed[9:13], packed[12:])
    return any(target.is_link_local or target in _METADATA
               for target in map(ipaddress.IPv4Address, targets))


def _carried(address) -> ipaddress.IPv4Address | None:
    """The IPv4 address an IPv6 address carries to: mapped, 6to4 or NAT64."""
    if address.version != 6:
        return None
    if address.ipv4_mapped is not None or address.sixtofour is not None:
        return address.ipv4_mapped or address.sixtofour
    if address in _NAT64:
        return ipaddress.IPv4Address(address.packed[-4:])
    return None


def address_problem(
    address: ipaddress.IPv4Address | ipaddress.IPv6Address, *, loopback: bool = False
) -> str:
    """Why `address` is never a household server's, or "" when it may be dialled.

    Refused: link-local (169.254.0.0/16 and fe80::/10, where cloud metadata lives) and the
    metadata addresses outside that range, the unspecified address, multicast, and loopback (on a
    hub, 127.0.0.1 is the hub's own message bus, not somebody's media server). An IPv4-mapped
    IPv6 address is judged as its IPv4.

    `loopback=True` admits loopback: for a test server, or a program that is meant to dial the
    machine it runs on. A skill on a hub never passes it.
    """
    if _may_carry_to_metadata(address):
        return "an address that is not a server's"
    carried = _carried(address)
    if carried is not None:
        address = carried
    if (
        address.is_link_local
        or address.is_unspecified
        or address.is_multicast
        or address in _METADATA
    ):
        return "an address that is not a server's"
    if address.is_loopback and not loopback:
        return "this machine's own address"
    return ""


def _local_name(host: str) -> bool:
    """`localhost` and the names under it (RFC 6761): this machine, by name."""
    return host == "localhost" or host.endswith(".localhost")


def _name_problem(host: str, *, loopback: bool = False) -> str:
    """Why the NAME `host` (canonical, not an address) is never dialled, or ""."""
    if _local_name(host):
        return "" if loopback else "this machine's own name"
    if host.endswith(_INTERNAL_SUFFIXES) or host in _INTERNAL_NAMES:
        return "a cluster or host name"
    if "." not in host:
        # `nas`, `secrets`, `ovos-messagebus`: a single label is whatever the resolver's search
        # list makes of it, and inside a cluster that is a Service of the hub's own namespace.
        return "a name without a domain"
    return ""


def url_problem(url: str, *, loopback: bool = False) -> str:
    """Why `url` (as `normalize_base_url` or the skill's own normaliser made it) must not be
    dialled, or "" when it may.

    * an address that is never a household server's (`address_problem`: link-local, metadata,
      unspecified, multicast, loopback), `localhost`, and the names a cluster or a host gives only
      to itself (`kubernetes.default.svc`, `*.svc`, `*.cluster.local`, `*.internal`,
      `metadata.google.internal`);
    * a name of a single label (`nas`, `secrets`): the resolver completes it from its search list,
      and inside a cluster that names a Service beside the hub. Type the full name
      (`nas.lan`, `nas.local`) or the address;
    * a plain `http://` or `ws://` to anything that is not a literal private address or a LAN
      name (`.local`, `.lan`, `.home.arpa`, `.home`): the token would cross the internet in clear.

    The host is read as the resolver will read it (`canonical_host`): Unicode full stops and IDNA
    labels are folded to ASCII, and a numbers-and-dots host (`134744072`, `2852039166`) is the
    address it means.

    A name is not resolved here (a name can change its answer). The client dials through
    `dial_vetted(host, port, plain=...)` (or connects to what `vetted_addresses` returns) at the
    moment of the call: that is where a name which resolves to loopback, link-local or metadata
    is refused, where a LAN name which resolves publicly is refused for a plain scheme, and where
    a short cluster name (`secrets.infra`) stops resolving at all. A redirect is a new URL: check it
    with this function and dial it the same way, or do not follow it.

    `loopback=True` admits loopback addresses and `localhost` (a test server); a skill on a hub
    never passes it.

    Cluster NAMES are refused; cluster ADDRESSES are not. A pod's or a Service's address is a
    private one, as a household server's is, so neither this nor `dial_vetted` can refuse it: the
    runtime's egress policy has to.
    """
    try:
        parts = urlsplit(url)
        hostname = parts.hostname or ""
        if _read_two_ways(parts.netloc, hostname):
            return "an address that cannot be read"
    except (ValueError, TypeError, AttributeError):  # `http://[::1`: a gate says no
        return "an address that cannot be read"
    host = canonical_host(hostname)
    if host is None:
        return "a host name that cannot be encoded"
    if not host:
        return "no host"
    try:
        address = ipaddress.ip_address(host)
    except ValueError:
        address = None
    if address is not None:
        problem = address_problem(address, loopback=loopback)
        if problem:
            return problem
        if parts.scheme in _PLAIN_SCHEMES and not _lan_address(address):
            return f"a plain {parts.scheme}:// to a public address"
        return ""
    problem = _name_problem(host, loopback=loopback)
    if problem:
        return problem
    if (
        parts.scheme in _PLAIN_SCHEMES
        and not host.endswith(_LAN_SUFFIXES)
        and not _local_name(host)
    ):
        return f"a plain {parts.scheme}:// to a public name"
    return ""


class UnsafeAddress(ValueError):
    """A name that is never dialled, or one that resolved to an address a household server never
    has (see `address_problem`)."""


def vetted_addresses(
    host: str, port: int, *, plain: bool = False, loopback: bool = False
) -> list[str]:
    """The addresses `host` points to now, each checked with `address_problem`.

    Raises `UnsafeAddress` for a name that is never dialled (a single label, a cluster name,
    `localhost`), when any answer is loopback, link-local, metadata, unspecified or multicast (a
    name that answers differently the second time cannot move the client to cloud metadata or to
    the hub's own bus), and when nothing usable came back; `socket.gaierror` when the name does
    not resolve. Connect to the returned address, not to the name again (`dial_vetted` does).

    A name is resolved as a full name (with the root's trailing dot), so the resolver's search
    list is never applied: inside a cluster `secrets.infra` no longer means the Service `secrets` of
    the namespace `infra`, it means nothing.

    Pass `plain=True` for an `http://` or `ws://` connection: the token would cross the network in
    clear, so an answer that is not a private address is refused too (a LAN name that resolves to
    a public address). TLS schemes keep public addresses. `loopback=True` admits loopback (a test
    server); a skill on a hub never passes it.
    """
    canonical = canonical_host(host)
    if not canonical:
        raise UnsafeAddress(
            "a host name that cannot be encoded" if canonical is None else "no host"
        )
    try:
        ipaddress.ip_address(canonical)
        lookup = canonical
    except ValueError:
        problem = _name_problem(canonical, loopback=loopback)
        if problem:
            raise UnsafeAddress(problem) from None
        # `localhost` is answered from the hosts file, which knows it without the dot.
        lookup = canonical if _local_name(canonical) else canonical + "."
    infos = socket.getaddrinfo(lookup, port, type=socket.SOCK_STREAM)
    out: list[str] = []
    for info in infos:
        text = str(info[4][0]).split("%")[0]
        try:
            address = ipaddress.ip_address(text)
        except ValueError:
            continue
        if address_problem(address, loopback=loopback):
            raise UnsafeAddress("address refused")
        if plain and not _lan_address(address):
            raise UnsafeAddress("a plain connection to a public address")
        if text not in out:
            out.append(text)
    if not out:
        raise UnsafeAddress("no address")
    return out


def dial_vetted(
    host: str,
    port: int,
    *,
    plain: bool = False,
    loopback: bool = False,
    timeout: float = 4.0,
) -> socket.socket:
    """A TCP socket connected to an address `vetted_addresses` allowed, never to the name again.

    The name is resolved once, every answer is checked, and the socket is opened to one of those
    answers: a name that answers differently a moment later cannot move the connection. The
    caller wraps TLS around the socket (with `server_hostname=host`) and speaks its protocol on
    it. Raises `UnsafeAddress` (refused), `socket.gaierror` (does not resolve) or the last
    `OSError` of the addresses tried (`TimeoutError` when the time ran out).
    """
    last: OSError | None = None
    for address in vetted_addresses(host, port, plain=plain, loopback=loopback):
        try:
            return socket.create_connection((address, port), timeout=timeout)
        except OSError as exc:
            last = exc
    raise last if last is not None else UnsafeAddress("no address")
