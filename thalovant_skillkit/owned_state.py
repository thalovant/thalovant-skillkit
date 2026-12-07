"""The list a skill keeps for people: in memory, in its settings, in the record store.

Alarm, reminder, timer and stopwatch each kept such a list, and each had fixed a
failure the others still had: settings never written to disk, so a cancelled timer
came back; a database that was down at start never read again, so another
person's alarm did not ring; a refresh that replaced a change the database had
not taken yet. `OwnedState` is that list with all three handled.

It stores nothing of its own. Records are written as they are given, through
`records.RecordStore` and `owner.migrate`, so what a skill stored yesterday is
what it reads today. What an item means, when it rings and what is said about it
stay in the skill.

Not ready to be adopted. What the database has not taken is only known as such in
memory, so a restart during an outage can undo a cancel or a pause, bring deleted
items back, or write stale settings over the database. Unsent changes and
deletions have to be persisted first.

The records API keeps only the people its runtime serves: it skips a change for
anyone else (the device's own `default` owner, a preview visitor) and returns
nothing of theirs. Their items are kept here, in the settings, and their owners'
hashed keys beside them under `<key>_kept_here`.

    state = OwnedState(self, "alarms", RecordStore(self.skill_id, self.settings,
                       env_prefix="THALOVANT_ALARM", default_key="alarms"))
    changed = state.refresh(owner)          # at the start of each turn
    if changed:
        self._reconcile(changed.before, changed.after)
    mine = state.of(owner)
    state.all().append(item); state.save()

Hold `state.lock` around a read, a change and its `save`.
"""
from __future__ import annotations

import copy
import json
import threading
from collections.abc import Callable, Iterable
from typing import Any, NamedTuple

from ovos_utils.log import LOG

from . import owner as owners
from . import sync
from .settings_store import persist_settings


class Refreshed(NamedTuple):
    """What `refresh` replaced: the records it read, as they were and as they are."""

    before: list[dict]
    after: list[dict]


class OwnedState:
    """One skill's items, each belonging to an owner (`owner.owner_of`).

    `key` is the settings key the list is kept under. `records` is the skill's
    `records.RecordStore`; `legacy` the old whole-document store to import once
    (None: the one `records` names). `migrate` decides again the owner of items
    stored under an older rule.
    """

    def __init__(self, skill: Any, key: str, records: Any, legacy: Any = None, *,
                 migrate: Callable[[list], bool] | None = owners.migrate) -> None:
        self.skill = skill
        self.key = key
        self.records = records
        self.legacy = legacy
        self.lock = threading.RLock()
        self.peers = sync.Peers()
        self._migrate = migrate
        self._items: list[dict] | None = None
        #: What the database holds, as far as this process knows.
        self._persisted: list[dict] = []
        self._read_all = False
        self._here_key = f"{key}_kept_here"
        #: Owner slots the database does not keep.
        self._kept: set[str] = set()

    # -- reading ------------------------------------------------------------------------------

    @property
    def loaded(self) -> bool:
        """Whether everything stored has been read: False while the database that
        is set up has not answered once."""
        with self.lock:
            self.all()
            return self._read_all

    def all(self) -> list[dict]:
        """Every owner's items: the live list, loaded on first use. For the
        skill's own bookkeeping (timers to arm, limits); what a person may see
        is `of`."""
        with self.lock:
            if self._items is None:
                self._load()
            return self._items

    def of(self, owner: str | None) -> list[dict]:
        """This owner's items, and nobody's when there is no owner."""
        with self.lock:
            return [item for item in self.all()
                    if isinstance(item, dict) and owners.owns(item, owner)]

    def _load(self) -> None:
        items = self.skill.settings.get(self.key, [])
        if not isinstance(items, list):
            items = []
        marked = self.skill.settings.get(self._here_key)
        self._kept = {slot for slot in marked if isinstance(slot, str)} \
            if isinstance(marked, list) else set()
        external = self._read_database() if self.records.enabled else None
        if external is not None:
            items = self._of_slots(external, self._kept, among=False) \
                + self._of_slots(items, self._kept)
        self._read_all = external is not None or not self.records.enabled
        # Taken before the migration, so what it changes is written. After a read that
        # failed this is what the settings held: only what changes from here is sent.
        self._persisted = copy.deepcopy(items)
        self._items = items
        if self._migrate is not None and self._migrate(items):
            self.save()
        elif external is not None:
            self._write_settings()

    def _read_database(self) -> list[dict] | None:
        try:
            found = self.records.load_all_with_legacy(self.legacy)
        except Exception as error:  # noqa: BLE001 - the settings are the fallback
            LOG.warning("%s: the database could not be read, using the settings (%s)",
                        self.key, type(error).__name__)
            return None
        return found if isinstance(found, list) else None

    # -- writing ------------------------------------------------------------------------------

    def replace(self, items: Iterable[dict]) -> bool:
        """Keep `items` as the whole list and save it. As `save`."""
        with self.lock:
            kept = list(items)
            self.all()[:] = kept
            return self.save()

    def save(self) -> bool:
        """Write what changed: to the database record by record, and the settings
        to disk. Never raises. False when a database is set up and did not take it,
        or cannot be asked now; the change stays, and the next save or refresh in
        this process sends it again."""
        with self.lock:
            items = self.all()
            taken = True
            if self.records.enabled:
                try:
                    self._send(items)
                    self._persisted = copy.deepcopy(items)
                except Exception as error:  # noqa: BLE001 - never costs the spoken reply
                    LOG.warning("%s: not saved to the database, it is sent again later (%s)",
                                self.key, type(error).__name__)
                    taken = False
            elif getattr(self.records, "_backend_list", list)():
                taken = False  # set up, but refused for now: nothing was sent
            self._write_settings()
            return taken

    def _of_slots(self, items: list, slots: set[str], *, among: bool = True) -> list:
        return [item for item in items
                if isinstance(item, dict) and (self.records.owner_key_of(item) in slots) is among]

    def _send(self, items: list[dict]) -> None:
        """Save what changed, and note whose changes the database would not take."""
        puts, deletes = self.records.changes(self._persisted, items)
        slots = {row[0] for row in (*puts, *deletes)}
        skipped = getattr(self.records.save_changes(self._persisted, items), "skipped", 0)
        for slot in slots:
            mine = self._of_slots(items, {slot})
            refused = bool(skipped)
            if refused and len(slots) > 1:
                # Only a count came back: ask again owner by owner. The same puts and
                # deletes twice change nothing.
                was = self._of_slots(self._persisted, {slot})
                refused = bool(getattr(self.records.save_changes(was, mine), "skipped", 0))
            if refused:
                self._kept.add(slot)
            elif slot in self._kept:
                # Taken now: send all of theirs before the database is believed.
                if not getattr(self.records.save_changes([], mine), "skipped", 0):
                    self._kept.discard(slot)
        self._kept &= {self.records.owner_key_of(item) for item in items
                       if isinstance(item, dict)}

    def _write_settings(self) -> None:
        try:
            self.skill.settings[self.key] = self._items
            if self._kept:
                self.skill.settings[self._here_key] = sorted(self._kept)
            elif self._here_key in self.skill.settings:
                del self.skill.settings[self._here_key]
        except Exception as error:  # noqa: BLE001
            LOG.warning("%s: not kept in the settings (%s)", self.key, type(error).__name__)
            return
        persist_settings(self.skill)

    # -- reading again ------------------------------------------------------------------------

    def refresh(self, owner: str | None) -> Refreshed | None:
        """See what other pods did, before acting for `owner`.

        While the database has not been read once, everything is read, whoever is
        asking. After that, only this owner's records, and only once any change of
        this process's own has been sent. None when nothing was replaced.
        """
        with self.lock:
            items = self.all()
            if not self.records.enabled:
                return None
            if not self._read_all:
                return self._read_everything()
            if owner is None:
                return None
            if self._unsent() and not self.save():
                return None
            slot = self.records.owner_key_of({self.records.owner_field: owner})
            if slot in self._kept:
                return None  # the database has nothing of theirs to say
            try:
                fresh = self.records.load_owner(owner)
            except Exception as error:  # noqa: BLE001 - what is held is kept
                LOG.warning("%s: could not read the database again (%s)",
                            self.key, type(error).__name__)
                return None
            if fresh is None:
                return None
            before = [item for item in items if self.records.owner_key_of(item) == slot]
            items[:] = self.records.splice_owner(items, owner, fresh)
            self._persisted = self.records.splice_owner(
                self._persisted, owner, copy.deepcopy(fresh))
            self._write_settings()
            return Refreshed(before, list(fresh))

    def _unsent(self) -> bool:
        try:
            return any(self.records.changes(self._persisted, self._items))
        except Exception:  # noqa: BLE001 - what cannot be compared is not known to be sent
            return True

    def _identity(self, item: dict) -> tuple[str, str]:
        rid = item.get(self.records.id_field)
        if rid is None or str(rid) == "":
            rid = "~" + json.dumps(item, sort_keys=True, default=repr)
        return self.records.owner_key_of(item), str(rid)

    def _read_everything(self) -> Refreshed | None:
        """The first read that works, merged with what happened here meanwhile.

        Against what was held when the database was last known: an item changed or
        added here stays as it is here, one removed here stays removed, one only
        here is kept, and everything else is as the database has it.
        """
        external = self._read_database()
        if external is None:
            return None
        remote, base = copy.deepcopy(external), copy.deepcopy(self._persisted)
        if self._migrate is not None:
            self._migrate(remote)
            self._migrate(base)
        known = {self._identity(item): item for item in base if isinstance(item, dict)}
        here = {self._identity(item): item for item in self._items if isinstance(item, dict)}
        merged: list[dict] = []
        seen = set()
        for item in remote:
            identity = self._identity(item)
            seen.add(identity)
            mine = here.get(identity)
            if mine is None:
                if identity not in known:
                    merged.append(item)
            else:
                merged.append(mine if mine != known.get(identity) else item)
        merged += [item for identity, item in here.items() if identity not in seen]
        before = list(self._items)
        self._items[:] = merged
        self._persisted = external
        self._read_all = True
        self.save()
        return Refreshed(before, list(merged))

    # -- the owner's other screens ------------------------------------------------------------

    def seen(self, context: dict) -> None:
        """Remember the session a person spoke from (`sync.Peers.seen`)."""
        self.peers.seen(context)

    def share(self, owner: str | None, meta: dict | None, *, kind: str,
              exclude: Iterable[str] = ()) -> int:
        """Tell `owner`'s other sessions of a change (`sync.send`). Never raises."""
        bus = getattr(self.skill, "bus", None)
        try:
            return sync.send(bus, self.peers, owner, exclude=exclude, kind=kind, meta=meta or {},
                             source=getattr(self.skill, "skill_id", "") or "")
        except Exception as error:  # noqa: BLE001 - the words are already said
            LOG.warning("%s: other screens not told (%s)", self.key, type(error).__name__)
            return 0
