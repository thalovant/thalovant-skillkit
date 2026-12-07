"""Where the speaker is, and which time zone that is.

Seven skills answered this seven ways, so in one house an alarm, a routine and
"what time is it" could disagree. This is one order:

1. a time zone the request names itself (`context.timezone`, `context.tz`);
2. a location attached to the request, the browser's first, then the context's,
   the session's, the client's and HiveMind's (then a session's bare time zone);
3. what the operator set for the skill, then `THALOVANT_DEFAULT_TIMEZONE`;
4. the location the hub is configured with;
5. UTC.

At every step the location `ovos-config` ships for a hub that never set one
(Lawrence, Kansas, on Chicago time) counts as no location: it is the same on every
installation, so it says nothing about where anybody is.

A location from a request is what a client said about itself. It is fine for
choosing a time zone or a forecast, and says nothing about who is asking.
"""
from __future__ import annotations

import logging
import math
import os
from functools import lru_cache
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
    """The location `ovos-config` ships, read from its own default configuration."""
    try:
        from ovos_config.locations import DEFAULT_CONFIG
        from ovos_config.models import LocalConf

        packaged = LocalConf(DEFAULT_CONFIG).get("location")
    except Exception:  # noqa: BLE001 - an ovos-config laid out differently names no placeholder
        return None
    return dict(packaged) if isinstance(packaged, dict) else None


def is_packaged_location(location: Any) -> bool:
    """Whether `location` is `ovos-config`'s placeholder, as mycroft.conf writes it
    (city, coordinate, timezone) or as a session carries it (lat, lon, tz): the
    same point on the map, and no other zone than its own."""
    packaged = _packaged()
    if not packaged or not isinstance(location, dict):
        return False
    if location == packaged:
        return True
    here, there = _point(location), _point(packaged)
    # To the third decimal: a client may round what it was handed.
    if None in here or None in there or not all(
            math.isclose(a, b, abs_tol=1e-3) for a, b in zip(here, there, strict=True)):
        return False
    named = next((code for key in _ZONE_KEYS if (code := _zone_code(location.get(key)))), "")
    own = next((code for key in _ZONE_KEYS if (code := _zone_code(packaged.get(key)))), "")
    return not named or named.casefold() == own.casefold()


def _real(location: Any) -> bool:
    return isinstance(location, dict) and bool(location) and not is_packaged_location(location)


def locations_of(source: Any) -> list[dict]:
    """The locations a message (or its context) carries, best first, the packaged
    placeholder left out."""
    context = _context(source)
    return [value for path in _LOCATION_PATHS if _real(value := _dig(context, path))]


def hub_location() -> dict | None:
    """The location the hub is configured with, or None: none, unreadable, or only
    the packaged placeholder."""
    try:
        from ovos_config.config import Configuration

        location = Configuration().get("location")
    except Exception:  # noqa: BLE001 - no configuration is no location
        return None
    return location if _real(location) else None


def location_of(source: Any, *, setting: Any = None) -> dict | None:
    """The request's best location, else `setting` (the skill's own, already as a
    location dictionary), else the hub's. None when only the placeholder is left.

    A zone name is not a location: it is passed over with a warning, and goes to
    `timezone_of(setting=)`."""
    if isinstance(setting, str) and setting.strip():
        LOG.warning("location_of(setting=) takes a location dictionary and passes over a "
                    "string; a time zone name goes to timezone_of(setting=)")
    attached = locations_of(source)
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
    for location in locations_of(context):
        zone = _zone_of_location(location)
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
        zone = _zone_of_location(hub_location())
    return zone if zone is not None else ZoneInfo("UTC")
