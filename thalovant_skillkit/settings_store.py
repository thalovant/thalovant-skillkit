"""Writing a skill's settings to disk when OVOS would not notice they changed.

OVOS stores settings after a handler only if they differ from a copy it kept, and
that copy is shallow: a list or dictionary changed in place compares equal to
itself. On a hub with no database such a change lives in memory until the
process ends, so a cancelled timer comes back and a new alarm is lost. Call
`persist_settings` after changing anything nested.
"""
from __future__ import annotations

import json
import os
from typing import Any

from ovos_utils.log import LOG

_SNAPSHOT = "_thalovant_settings_snapshot"


def _canonical(value: Any) -> str:
    # Once through JSON first: a tuple is a list there and a number as a key is text.
    return json.dumps(json.loads(json.dumps(value)), sort_keys=True, separators=(",", ":"))


def _on_file(path: str | os.PathLike) -> str | None:
    try:
        # As `JsonStorage` opens it: "~/.config/..." is the home directory's.
        with open(os.path.expanduser(os.fspath(path)), encoding="utf-8") as stored:
            return _canonical(json.load(stored))
    except (OSError, ValueError, TypeError, RecursionError):
        return None


def persist_settings(skill: Any) -> bool:
    """Write `skill.settings` if their file does not hold them as they are now.

    True when it does. False when they could not be written, when the file still
    differs after writing, or when they are not backed by anything that stores (a
    plain dict in a test). A failure is logged and never raised: the words are
    spoken either way. Settings that store but name no file `path` are compared
    with what this function last wrote.

    The file is what is compared, so a write by OVOS is seen. An edit by hand that
    OVOS has not read back yet is not: when the file differs, what is in memory is
    written over it. That cannot be told apart from OVOS having stored a change the
    skill has since undone (a timer set, then cancelled), which must be written.
    """
    try:
        settings = skill.settings
        store = getattr(settings, "store", None)
        path = getattr(settings, "path", None)
    except Exception as error:  # noqa: BLE001 - a skill not yet bound has no settings
        LOG.warning("settings not saved: %s", type(error).__name__)
        return False
    if not callable(store):
        return False
    try:
        snapshot = _canonical(settings)
    except Exception:  # noqa: BLE001 - cannot be compared, so it is written
        snapshot = None
    filed = isinstance(path, (str, os.PathLike)) and bool(str(path))
    if snapshot is not None:
        held = _on_file(path) if filed else getattr(skill, _SNAPSHOT, None)
        if held == snapshot:
            return True
    try:
        store()
    except Exception as error:  # noqa: BLE001 - the next change tries again
        LOG.warning("settings not saved: %s", type(error).__name__)
        return False
    if filed:
        # `store` may log its own failure and return: the file says what happened.
        if snapshot is not None and _on_file(path) == snapshot:
            return True
        LOG.warning("settings not saved: the file does not hold them")
        return False
    setattr(skill, _SNAPSHOT, snapshot)
    return True
