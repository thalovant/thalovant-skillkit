"""The location a request carries under any of the names clients use for it."""
from __future__ import annotations

import copy
from typing import Any

#: The fields kept: what the City skills and `place` read from a location. Anything
#: else a client put there (a street address, a note) is left out.
FIELDS = (
    "city", "name", "region", "province", "country", "country_code",
    "coordinate", "coordinates", "latitude", "lat", "longitude", "lon", "lng",
    "timezone", "timezone_code", "tz", "tz_code", "agency", "stop_id",
)


def request_location(context: Any, data: Any = None) -> dict:
    """A copy of the first location in `context`, then in `data`: `location`,
    `client_location`, `browser_location`, then `client.location`; else {}.

    The copy holds only `FIELDS`, so a field the client added is not sent on by
    mistake, and changing it changes nothing in the message. `message.location`
    reads `location` alone. For a time zone, or a browser's position first, use
    `place`. Nothing here reads the hub's own location, so the answer is only what
    the request said. It is the client's word about itself.
    """
    for source in (context, data):
        if not isinstance(source, dict):
            continue
        for key in ("location", "client_location", "browser_location"):
            location = source.get(key)
            if isinstance(location, dict) and location:
                return _kept(location)
        client = source.get("client")
        if isinstance(client, dict) and isinstance(client.get("location"), dict):
            return _kept(client["location"])
    return {}


def _kept(location: dict) -> dict:
    kept = {}
    for field in FIELDS:
        if field in location:
            try:
                kept[field] = copy.deepcopy(location[field])
            except (RecursionError, TypeError, copy.Error):
                continue  # nothing a location holds
    return kept
