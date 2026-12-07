"""Writing a skill's settings to disk when OVOS would not notice they changed.

OVOS stores settings after a handler only if they differ from a copy it kept, and
that copy is shallow: a list or dictionary changed in place compares equal to
itself. On a hub with no database such a change lives in memory until the
process ends, so a cancelled timer comes back and a new alarm is lost. Call
`persist_settings` after changing anything nested.
"""
from __future__ import annotations

import json
from typing import Any

from ovos_utils.log import LOG

_SNAPSHOT = "_thalovant_settings_snapshot"


def persist_settings(skill: Any) -> bool:
    """Write `skill.settings` if they changed since this last wrote them.

    True when the file holds the settings as they are now, False when they could
    not be written (or are not backed by a file, as a plain dict in a test). A
    failure is logged and never raised: the words are spoken either way.
    """
    try:
        settings = skill.settings
        store = getattr(settings, "store", None)
    except Exception as error:  # noqa: BLE001 - a skill not yet bound has no settings
        LOG.warning("settings not saved: %s", type(error).__name__)
        return False
    if not callable(store):
        return False
    try:
        snapshot = json.dumps(settings, sort_keys=True, separators=(",", ":"))
    except Exception:  # noqa: BLE001 - cannot be compared, so it is written
        snapshot = None
    if snapshot is not None and snapshot == getattr(skill, _SNAPSHOT, None):
        return True
    try:
        store()
    except Exception as error:  # noqa: BLE001 - the next change tries again
        LOG.warning("settings not saved: %s", type(error).__name__)
        return False
    setattr(skill, _SNAPSHOT, snapshot)
    return True
