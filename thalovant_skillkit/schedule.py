"""The schedule a client keeps for itself, carried on the replies that change it.

A phone can ring an alarm with its app closed only if it already knows when it is
due. So a reply that sets, moves, cancels or lists items carries them in the speak
message's `meta` under `schedule`; and when the person stops or snoozes the
phone's own copy, the phone says so in an `UPDATE` message. Alarm, reminder and
timer share that contract. This is the shared half; what one entry holds, and how
an item repeats, stay in each skill.

    SCHEDULE = Collector("alarm")                       # one per skill, at import
    with SCHEDULE.collecting():
        SCHEDULE.note({"kind": "alarm", "id": "1", "state": SCHEDULED, "due": due})
        self.speak(words, meta=SCHEDULE.attach(None))
"""
from __future__ import annotations

import math
from collections.abc import Iterator
from contextlib import contextmanager
from contextvars import ContextVar
from dataclasses import dataclass
from typing import Any

SCHEDULED = "scheduled"
CANCELLED = "cancelled"
RINGING = "ringing"
STOPPED = "stopped"

#: What a client sends when the person stopped or snoozed one of its items on the
#: device itself.
UPDATE = "thalovant.schedule.update"
STOP = "stop"
SNOOZE = "snooze"
DEFAULT_SNOOZE_MINUTES = 9
#: Longer than a day is not a snooze; it is taken as the default.
MAX_SNOOZE_MINUTES = 24 * 60
#: How far ahead of the hub's clock `at` may be and still be believed.
CLOCK_SKEW_SECONDS = 10 * 60


@dataclass(frozen=True)
class Update:
    """One stop or snooze a client did to one item."""

    id: str
    action: str
    at: float
    minutes: int

    @property
    def snoozed_until(self) -> float:
        """When a snooze is due again: counted from when the person snoozed, not
        from when the hub hears of it."""
        return self.at + self.minutes * 60


def _number(value: Any) -> float | None:
    """`value` as a finite number, or None. A JSON true is not a number."""
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    try:
        value = float(value)
    except OverflowError:
        return None
    return value if math.isfinite(value) else None


def parse_update(data: Any, now: float, kind: str) -> Update | None:
    """The update an `UPDATE` message carries for `kind`, or None.

    None for another kind, an action other than stop or snooze, an id that is not
    a non-empty string, and an `at` that is not a time, or further ahead of the
    hub's clock than drift explains: without it there is no telling which
    occurrence the person acted on. An absent or unusable `minutes` is
    `DEFAULT_SNOOZE_MINUTES`.

    This reads the message. Whose item it is, and whether the sender may touch it
    (`owner.owner_of`, `owner.owns`), is for the skill to check.
    """
    if not isinstance(data, dict) or data.get("kind") != kind:
        return None
    item_id = data.get("id")
    action = data.get("action")
    at = _number(data.get("at"))
    if not isinstance(item_id, str) or not item_id.strip() or action not in (STOP, SNOOZE):
        return None
    if at is None or at <= 0 or at > now + CLOCK_SKEW_SECONDS:
        return None
    minutes = _number(data.get("minutes"))
    if minutes is None or not 1 <= round(minutes) <= MAX_SNOOZE_MINUTES:
        minutes = DEFAULT_SNOOZE_MINUTES
    return Update(id=item_id.strip(), action=action, at=at, minutes=int(round(minutes)))


class Collector:
    """Carries the entries a reply makes to the message that says it, because the
    methods that change an item are not the ones that speak."""

    def __init__(self, kind: str) -> None:
        self.kind = kind
        self._pending: ContextVar[dict | None] = ContextVar(
            f"thalovant_skillkit.schedule.{kind}", default=None)

    @contextmanager
    def collecting(self) -> Iterator[None]:
        """Gather the entries made inside this block for the reply it says."""
        token = self._pending.set({})
        try:
            yield
        finally:
            self._pending.reset(token)

    def note(self, *entries: dict, complete: bool = False) -> None:
        """Add `entries` to the reply being composed; outside one, nothing.

        `complete` says they are every item the owner has that is still due, so
        the client can forget any other. A listing says so even when empty.
        """
        pending = self._pending.get()
        if pending is None or not (entries or complete):
            return
        pending.setdefault("schedule", []).extend(entries)
        if complete:
            pending["schedule_complete"] = {"kind": self.kind}
        elif entries:
            pending["changed"] = True

    def changed(self) -> bool:
        """Whether the reply being composed changed an item (not just listed)."""
        pending = self._pending.get()
        return bool(pending and pending.get("changed"))

    def attach(self, meta: dict | None) -> dict | None:
        """`meta` with the reply's schedule added, or `meta` itself if there is none."""
        pending = self._pending.get()
        if not pending:
            return meta
        merged = dict(meta or {})
        merged["schedule"] = list(pending.get("schedule", ()))
        if "schedule_complete" in pending:
            merged["schedule_complete"] = dict(pending["schedule_complete"])
        return merged
