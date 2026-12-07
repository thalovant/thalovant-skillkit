"""The location a request carries under any of the names clients use for it."""
from __future__ import annotations

from typing import Any


def request_location(context: Any, data: Any = None) -> dict:
    """The first location in `context`, then in `data`: `location`,
    `client_location`, `browser_location`, then `client.location`; else {}.

    `message.location` reads `location` alone. For a time zone, or a browser's
    position first, use `place`. Nothing here reads the hub's own location, so
    the answer is only what the request said. It is the client's word about
    itself.
    """
    for source in (context, data):
        if not isinstance(source, dict):
            continue
        for key in ("location", "client_location", "browser_location"):
            location = source.get(key)
            if isinstance(location, dict) and location:
                return location
        client = source.get("client")
        if isinstance(client, dict) and isinstance(client.get("location"), dict):
            return client["location"]
    return {}
