"""Which admitted connection a message is from, for what only some may do.

The HiveMind listener stamps `context["peer"]` and `context["source"]` on every
message it admits, over whatever the client wrote:

    <user agent>::<hub database id>::<hub database name>::<session>[::<8 hex>]

The id and the name are the server's; the user agent and the session are the
client's. `resolve_principal` reads who sent a message from that stamp and from
nothing else, and says None unless every condition holds.

**Everything is denied unless the caller passes an argument that allows it.** With
only `pins`, the one thing accepted is a message the pinned connection sent itself
(`source` is its own `peer`). ovos-core answers a sentence by deriving a new
message whose `source` is not the peer and whose `destination` is; each such shape
a skill wants must be named.

It must run behind the HiveMind listener, never on a bus a client can write to
directly: there the stamp means nothing. It says who is asking, not what they may
do, and a direct message of any type is that connection's own.
"""
from __future__ import annotations

import re
from collections.abc import Collection, Mapping
from dataclasses import dataclass
from typing import Any

MAX_PEER = 4096
MAX_SESSION = 512
MAX_NAME = 256
MAX_ID_DIGITS = 20

#: What the listener appends when two live connections ask for the same peer, most
#: often a speaker that reconnected before its old link timed out.
_COLLISION_SUFFIX = re.compile(r"[0-9a-f]{8}")
_CONVERSE_PING = "ovos.converse.ping"


@dataclass(frozen=True)
class ConnectionPrincipal:
    """One HiveMind database connection and the route back to it."""

    actor_id: str
    connection_name: str
    connection_id: str
    peer: str
    #: The session field of the peer (the client's own choice), not the OVOS session.
    session_id: str


def peer_parts(peer: object) -> list[str] | None:
    """The four fields of a server-stamped peer, with or without the suffix, or None.

    A client that puts "::" in its own fields makes five or more parts; five are
    accepted only when the last is eight hex digits, and `resolve_principal` then
    refuses a name made of digits, which is where a pushed-along database id
    would land.
    """
    if not isinstance(peer, str):
        return None
    parts = peer.split("::")
    if len(parts) == 5 and _COLLISION_SUFFIX.fullmatch(parts[4]):
        del parts[4]
    # A field with a ":" at either end is where a client's own ":" ran into a separator
    # and moved it.
    if len(parts) != 4 or any(part.startswith(":") or part.endswith(":") for part in parts):
        return None
    return parts


def _names(values: Collection[str], what: str) -> frozenset[str]:
    if isinstance(values, (str, bytes)):  # "abc" would allow "a", "b" and "c"
        raise TypeError(f"{what} is a collection of names, not one string")
    return frozenset(values)


def resolve_principal(
    message: Any,
    pins: Mapping[str, Any] | None,
    *,
    allow_unpinned: bool = False,
    native_skill_id: str = "",
    intents: Collection[str] = (),
    converse: bool = False,
    fallback: bool = False,
    fallback_unstamped: bool = False,
    extra_topics: Collection[str] = (),
    allow_broadcast_ping: bool = False,
    probe_topics: Collection[str] = (),
) -> ConnectionPrincipal | None:
    """The connection `message` is from, if it may ask; else None.

    Who:

    - `pins` maps a connection name to its database id (an int, or its digits).
      A connection not in it, or with another id, is refused, so `{}` refuses
      everyone.
    - `pins=None` refuses everyone too, unless `allow_unpinned=True`, which
      admits every connection the hub admitted. A mapping is applied whatever
      `allow_unpinned` says.

    Which derived messages, each only when `destination` is exactly the peer, and
    all of them only with `native_skill_id`:

    - `intents`: the topics `<skill>:<name>`, stamped `context.skill_id` with the
      skill. Names are exact: list `"x"` and `"x.intent"` if both are wanted.
    - `converse`: `<skill>.converse.request`.
    - `fallback`: `ovos.skills.fallback.<skill>.request`, stamped with the skill.
    - `fallback_unstamped`: the same also with no `skill_id` stamp, as older
      cores send it. A stamp naming another skill is still refused.
    - `extra_topics`: exact topics accepted without a stamp (a stop, say).

    Eligibility probes, which must never change or reveal anything:

    - `allow_broadcast_ping`: `ovos.converse.ping` that names this skill among the
      session's converse handlers, and each of `probe_topics`. Without it these
      are refused, sent directly or not. Pass it from `can_converse`-like
      questions only.
    """
    context = getattr(message, "context", None)
    topic = getattr(message, "msg_type", None)
    if not isinstance(context, dict) or not isinstance(topic, str):
        return None
    peer, session = context.get("peer"), context.get("session")
    if not isinstance(peer, str) or not 1 <= len(peer) <= MAX_PEER:
        return None
    if not isinstance(session, dict):
        return None
    conversation = session.get("session_id")
    if not isinstance(conversation, str) or not 1 <= len(conversation) <= MAX_SESSION:
        return None

    skill = native_skill_id if isinstance(native_skill_id, str) else ""
    probes = _names(probe_topics, "probe_topics")
    intents = _names(intents, "intents")
    extra = _names(extra_topics, "extra_topics")
    direct = context.get("source") == peer
    probe = topic == _CONVERSE_PING or topic in probes
    if probe and allow_broadcast_ping is not True:
        return None
    if topic == _CONVERSE_PING and (direct or not _names_this_skill(message, session, skill)):
        return None

    if not direct:
        destination = context.get("destination")
        if destination != peer and destination != [peer]:
            return None
        stamp = context.get("skill_id")
        allowed = probe and bool(skill)
        if skill and not allowed:
            fallback_topic = topic == f"ovos.skills.fallback.{skill}.request"
            allowed = (
                (stamp == skill and topic.startswith(f"{skill}:")
                 and topic[len(skill) + 1:] in intents)
                or (converse is True and topic == f"{skill}.converse.request")
                or (fallback is True and fallback_topic and stamp == skill)
                or (fallback_unstamped is True and fallback_topic and stamp in (None, skill))
                or topic in extra
            )
        if not allowed:
            return None

    parts = peer_parts(peer)
    if parts is None:
        return None
    agent, connection_id, name, transport = parts
    if not agent or not 1 <= len(transport) <= MAX_SESSION or not 1 <= len(name) <= MAX_NAME:
        return None
    # Only where a fifth field was dropped: with four fields none can have moved.
    if name.isdigit() and len(peer.split("::")) != 4:
        return None
    if not (connection_id.isascii() and connection_id.isdigit()
            and len(connection_id) <= MAX_ID_DIGITS):
        return None

    if pins is None:
        if allow_unpinned is not True:
            return None
    else:
        if not isinstance(pins, Mapping):
            return None
        pin = pins.get(name)
        if isinstance(pin, bool) or not isinstance(pin, (int, str)):
            return None
        try:
            if str(pin) != connection_id:
                return None
        except ValueError:  # an int with more digits than Python will print
            return None
    return ConnectionPrincipal(
        f"hivemind-connection:{connection_id}:{name}", name, connection_id, peer, transport)


def _names_this_skill(message: Any, session: dict, skill: str) -> bool:
    """Whether ovos-core's broadcast ping is asking this skill: it is among the
    session's converse handlers, and the ping itself names no skill."""
    handlers = session.get("converse_handlers")
    data = getattr(message, "data", None)
    return (
        bool(skill)
        and isinstance(data, dict)
        and "skill_id" not in data
        and isinstance(handlers, list)
        and any(isinstance(handler, dict) and handler.get("skill_id") == skill
                for handler in handlers)
    )
