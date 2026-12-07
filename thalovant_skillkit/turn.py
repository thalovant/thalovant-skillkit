"""Two things skills read from a turn: whose session it is, and what was said."""
from __future__ import annotations

from collections.abc import Callable
from typing import Any

from . import message as _message


def session_id(source: Any, *, default: str | None = None) -> str | None:
    """The OVOS session id of a message (or of its context), else `default`.

    Only `context["session"]["session_id"]`: `site_id`, `client_id` and `source`
    are what a client said about itself, and two clients may say the same. It is
    still not proof of who is asking: use it to keep one conversation apart from
    another, never to allow anything.
    """
    context = source if isinstance(source, dict) else getattr(source, "context", None)
    session = context.get("session") if isinstance(context, dict) else None
    value = session.get("session_id") if isinstance(session, dict) else None
    if isinstance(value, str) and value.strip():
        return value.strip()
    return default


def first_utterance(message: Any, accepts: Callable[[str], object]) -> str | None:
    """The first transcription of `message` that `accepts` says yes to, or None.

    A recogniser offers several readings. A skill that asks every one in
    `can_answer` and then acts on the first alone claims a turn and drops it;
    use this in both places, with the same test.
    """
    return next((said for said in _message.utterances(message) if accepts(said)), None)
