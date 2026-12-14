"""Where the speaker is, and which time zone that is.

Seven skills answered this seven ways, so in one house an alarm, a routine and
"what time is it" could disagree. This is one order:

1. a time zone the request names itself (`context.timezone`, `context.tz`);
2. the best location attached to the request, the browser's first, then the
   context's, the session's, the client's and HiveMind's. Only the best one: when
   it names no zone, the locations below it are somewhere else and are not asked.
   Then a session's bare time zone;
3. what the operator set for the skill, then `THALOVANT_DEFAULT_TIMEZONE`;
4. the location the hub is configured with. `ovos-bus-client` writes it into every
   session it starts, so a request location that is the hub's own (same point, no
   other zone) counts here, not at step 2;
5. UTC.

At every step the location `ovos-config` ships for a hub that never set one
(Lawrence, Kansas) counts as no location, whatever its zone: it is the same point on
every installation, so it says nothing about where anybody is. A zone set there that is
not the placeholder's own is still read: a satellite's at step 2, the hub's at step 4.
There is no lookup from coordinates to a zone, so when the best location names no zone,
`location_of` gives that location while `timezone_of` goes on down the list, to the
hub's zone if nothing comes before it.

A location from a request is what a client said about itself. It is fine for
choosing a time zone or a forecast, and says nothing about who is asking.
"""
from __future__ import annotations

import logging
import math
import os
from functools import lru_cache
from pathlib import Path
from typing import Any
from zoneinfo import ZoneInfo

LOG = logging.getLogger(__name__)

DEFAULT_TIMEZONE_ENV = "THALOVANT_DEFAULT_TIMEZONE"
_LONGEST_ZONE = 64
_ZONE_KEYS = ("timezone", "timezone_code", "tz", "tz_code")
#: Where a request carries a location, best first.
_LOCATION_PATHS = (
    ("browser_location",),
    ("client", "browser_location"),
    ("session", "browser_location"),
    ("hivemind", "client", "browser_location"),
    ("hivemind", "session", "browser_location"),
    ("location",),
    ("session", "location"),
    ("session", "context", "location"),
    ("client_location",),
    ("client", "location"),
    ("hivemind", "client", "location"),
    ("hivemind", "session", "location"),
    ("hivemind", "session", "context", "location"),
)


def _context(source: Any) -> dict:
    context = source if isinstance(source, dict) else getattr(source, "context", None)
    return context if isinstance(context, dict) else {}


def _dig(value: Any, path: tuple[str, ...]) -> Any:
    for key in path:
        if not isinstance(value, dict):
            return None
        value = value.get(key)
    return value


def _zone_code(value: Any) -> str:
    """The time zone name in `value`, a string or `{"code": ...}`; "" for anything else."""
    if isinstance(value, dict):
        value = value.get("code") or value.get("name") or value.get("id")
    if not isinstance(value, str):
        return ""
    value = value.strip()
    return value if len(value) <= _LONGEST_ZONE else ""


@lru_cache(maxsize=512)
def _known(code: str) -> ZoneInfo | None:
    try:
        return ZoneInfo("UTC" if code.lower() == "utc" else code)
    except Exception:  # noqa: BLE001 - an unknown, empty or unreadable name is no zone
        return None


def _zone(value: Any) -> ZoneInfo | None:
    code = _zone_code(value)
    return _known(code) if code else None


def _zone_of_location(location: Any) -> ZoneInfo | None:
    if not isinstance(location, dict):
        return None
    for key in _ZONE_KEYS:
        zone = _zone(location.get(key))
        if zone is not None:
            return zone
    return None


def _coordinate(location: dict, keys: tuple[str, ...], limit: int) -> float | None:
    for holder in (location.get("coordinate"), location.get("coordinates"), location):
        if not isinstance(holder, dict):
            continue
        for key in keys:
            value = holder.get(key)
            if isinstance(value, bool):
                continue
            try:
                number = float(value)
            except (TypeError, ValueError, OverflowError):
                continue
            if math.isfinite(number) and -limit <= number <= limit:
                return number
    return None


def _point(location: dict) -> tuple[float | None, float | None]:
    return (_coordinate(location, ("latitude", "lat"), 90),
            _coordinate(location, ("longitude", "lon", "lng"), 180))


@lru_cache(maxsize=1)
def _packaged() -> dict | None:
    """The location `ovos-config` ships, read from the `mycroft.conf` inside the package.

    Not `ovos_config.locations.DEFAULT_CONFIG`: that follows `OVOS_DEFAULT_CONFIG`, which
    the satellite installer points at a file holding the real location, and the real
    location would then be taken for the placeholder.
    """
    try:
        import ovos_config
        from ovos_config.models import LocalConf

        shipped = Path(ovos_config.__file__).with_name("mycroft.conf")
        if not shipped.is_file():
            return None
        packaged = LocalConf(str(shipped)).get("location")
    except Exception:  # noqa: BLE001 - an ovos-config laid out differently names no placeholder
        return None
    return dict(packaged) if isinstance(packaged, dict) else None


def _same_point(one: dict, other: dict) -> bool:
    here, there = _point(one), _point(other)
    # To the third decimal: a client may round what it was handed.
    return None not in here and None not in there and all(
        math.isclose(a, b, abs_tol=1e-3) for a, b in zip(here, there, strict=True))


def _zone_name(location: dict) -> str:
    return next((code for key in _ZONE_KEYS if (code := _zone_code(location.get(key)))), "")


def is_packaged_location(location: Any) -> bool:
    """Whether `location` is `ovos-config`'s placeholder, as mycroft.conf writes it
    (city, coordinate, timezone) or as a session carries it (lat, lon, tz): the
    same point on the map, whatever zone it names. A hub that changed only its
    time zone is still in Lawrence, Kansas; `timezone_of` reads that zone all the same."""
    packaged = _packaged()
    if not packaged or not isinstance(location, dict):
        return False
    return location == packaged or _same_point(location, packaged)


def _real(location: Any) -> bool:
    return isinstance(location, dict) and bool(location) and not is_packaged_location(location)


def locations_of(source: Any) -> list[dict]:
    """The locations a message (or its context) carries, best first, the packaged
    placeholder left out."""
    context = _context(source)
    return [value for path in _LOCATION_PATHS if _real(value := _dig(context, path))]


def _configured() -> dict | None:
    try:
        from ovos_config.config import Configuration

        location = Configuration().get("location")
    except Exception:  # noqa: BLE001 - no configuration is no location
        return None
    return location if isinstance(location, dict) and location else None


def hub_location() -> dict | None:
    """The location the hub is configured with, or None: none, unreadable, or only
    the packaged placeholder."""
    location = _configured()
    return location if _real(location) else None


def _zone_set_at_placeholder(location: Any) -> ZoneInfo | None:
    """The zone of a location at the placeholder's point, when it is not the placeholder's
    own: whoever set it changed only the zone, and the coordinates stayed Lawrence's."""
    zone = _zone_of_location(location)
    if zone is None:
        return None
    own = _zone_name(_packaged() or {})
    return None if _zone_name(location).casefold() == own.casefold() else zone


def _hub_zone() -> ZoneInfo | None:
    """The zone the hub is configured with, also at the placeholder's point when it is
    not the placeholder's own zone (a hub that changed only its time zone)."""
    location = _configured()
    if is_packaged_location(location):
        return _zone_set_at_placeholder(location)
    return _zone_of_location(location)


def _the_hubs(location: dict, hub: dict) -> bool:
    """Whether `location` is the hub's own, which `ovos-bus-client` writes into every
    session: the same point, and no other zone."""
    if location == hub:
        return True
    named, own = _zone_name(location), _zone_name(hub)
    return _same_point(location, hub) and not (named and own
                                               and named.casefold() != own.casefold())


def _requests_own(locations: list[dict]) -> list[dict]:
    """The locations that are not the hub's own."""
    hub = _configured()
    if hub is None:
        return locations
    return [location for location in locations if not _the_hubs(location, hub)]


def _best_for_zone(context: dict) -> dict | None:
    """The best attached location for a time zone: as `location_of` ranks them, and also
    one at the placeholder's point that names a zone of its own. A satellite whose owner
    set only the time zone keeps Lawrence's coordinates: that is no place, but the zone is
    the owner's."""
    hub = _configured()
    for path in _LOCATION_PATHS:
        location = _dig(context, path)
        if not isinstance(location, dict) or not location:
            continue
        if hub is not None and _the_hubs(location, hub):
            continue
        if not is_packaged_location(location) or _zone_set_at_placeholder(location):
            return location
    return None


def location_of(source: Any, *, setting: Any = None) -> dict | None:
    """The request's best location, else `setting` (the skill's own, already as a
    location dictionary), else the hub's. None when only the placeholder is left.
    A request location that is the hub's own counts as the hub's, after `setting`.

    A zone name is not a location: it is passed over with a warning, and goes to
    `timezone_of(setting=)`."""
    if isinstance(setting, str) and setting.strip():
        LOG.warning("location_of(setting=) takes a location dictionary and passes over a "
                    "string; a time zone name goes to timezone_of(setting=)")
    attached = _requests_own(locations_of(source))
    if attached:
        return attached[0]
    return setting if _real(setting) else hub_location()


def timezone_of(source: Any, *, setting: Any = None,
                env: str | None = DEFAULT_TIMEZONE_ENV) -> ZoneInfo:
    """The speaker's time zone, in the order at the top of this module. Never raises.

    `setting` is the skill's operator setting, a zone name (or `{"code": ...}`);
    `env` names the environment variable that stands behind it, None for none. A
    name that is no time zone is passed over for the next step.
    """
    context = _context(source)
    for key in ("timezone", "tz"):
        zone = _zone(context.get(key))
        if zone is not None:
            return zone
    best = _best_for_zone(context)
    if best is not None:
        # Only the best location: one below it is somewhere else, so its zone is not this one's.
        zone = _zone_of_location(best)
        if zone is not None:
            return zone
    for key in ("timezone", "tz"):
        zone = _zone(_dig(context, ("session", key)))
        if zone is not None:
            return zone
    zone = _zone(setting)
    if zone is None and env:
        zone = _zone(os.environ.get(env))
    if zone is None:
        zone = _hub_zone()
    return zone if zone is not None else ZoneInfo("UTC")
