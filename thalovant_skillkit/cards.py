"""Two things every skill that shows a card does around `display`."""
from __future__ import annotations

from collections.abc import Callable
from typing import Any

from ovos_utils.log import LOG


def clip(value: object, limit: int) -> str:
    """`value` as one line of at most `limit` characters, for a card field.

    `display`'s builders refuse a text over its limit (`display.TITLE_LIMIT` and
    the others) instead of cutting it. A cut ends with an ellipsis, at a word when
    that keeps most of the room.
    """
    if value is None or limit <= 0:
        return ""
    text = " ".join(str(value).split())
    if len(text) <= limit:
        return text
    head = text[:limit - 1]
    space = head.rfind(" ")
    if space >= (limit - 1) * 0.6:
        head = head[:space]
    return head.rstrip(" ,;:.-") + "…"


def try_card(build: Callable[..., Any], *args: Any, **kwargs: Any) -> Any:
    """`build(*args, **kwargs)`, or None if it raises.

    A card is extra: one that cannot be built (a long string, a missing layout,
    an icon the screen does not have) must never cost the words that go with it.
    """
    try:
        return build(*args, **kwargs)
    except Exception as error:  # noqa: BLE001 - the words are the answer
        LOG.warning("card not built by %s: %s", getattr(build, "__name__", "builder"), error)
        return None
