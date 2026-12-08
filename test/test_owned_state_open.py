"""Open defects of `OwnedState`, as an independent review of #90 reproduced them (S1-S7).

Each test states what should happen and fails today: `strict` makes a fix show up here.
The sequences are the reviewer's, with their prints taken out and the lines split.
"""
import copy
import json

import pytest
from records_api_fake import Response
from test_owned_state import OTHER, OWNER, alarm, held, records, serving, skill, stored

from thalovant_skillkit.owned_state import OwnedState
from thalovant_skillkit.records import owner_key

STORE = ("skill.test", "alarms")


def open_defect(what):
    return pytest.mark.xfail(strict=True, reason=f"open: {what}")


def pod(backend, settings=None):
    state = OwnedState(skill(settings), "alarms", records(backend=backend))
    state.all()
    return state


def restart(state, backend):
    """A new process: it reads only what the settings file on disk holds."""
    return OwnedState(skill(copy.deepcopy(state.skill.settings.disk)), "alarms",
                      records(backend=backend))


def status(state, rid):
    return {a["id"]: a.get("status") for a in state.all()}.get(rid, "<gone>")


@open_defect("a cancel made during an outage is undone after a restart during the outage")
def test_S1_cancel_during_outage_undone_by_restart_during_outage():
    backend = stored(alarm("a1"))
    one = pod(backend)
    backend.fail = OSError("down")
    one.of(OWNER)[0]["status"] = "canceled"
    assert not one.save()
    one = restart(one, backend)
    assert status(one, "a1") == "canceled"  # shown from the settings
    backend.fail = None
    one.refresh(OWNER)  # the first read that works
    assert status(one, "a1") == "canceled"


@open_defect("a change made during an outage is lost when the restart finds the database up")
def test_S2_change_during_outage_lost_when_restart_finds_db_up():
    backend = stored(alarm("a1"))
    one = pod(backend)
    backend.fail = OSError("down")
    one.of(OWNER)[0]["status"] = "canceled"
    one.all().append(alarm("new"))
    assert not one.save()
    backend.fail = None
    one = restart(one, backend)
    assert status(one, "a1") == "canceled" and status(one, "new") == "pending"


@open_defect("a pod restarted during an outage writes back what another pod deleted")
def test_S6_restart_during_outage_resurrects_another_pods_delete():
    backend = stored(alarm("a1"), alarm("a2"))
    one = pod(backend)
    two = pod(backend)
    two.replace([a for a in two.all() if a["id"] != "a1"])  # deleted on pod two
    assert [r["id"] for r in held(backend)] == ["a2"]
    backend.fail = OSError("down")
    one = restart(one, backend)  # pod one restarts during the outage
    one.all()
    backend.fail = None
    one.refresh(OWNER)
    assert [r["id"] for r in held(backend)] == ["a2"]


@open_defect("a pod started during an outage from old settings writes back deleted items")
def test_S6b_pod_started_during_outage_from_old_settings():
    """A pod whose settings file is days old (another pod did the work) starts while the
    database is down."""
    backend = stored(alarm("a1"))
    backend.fail = OSError("down")
    one = pod(backend, {"alarms": [alarm("a1"), alarm("old-deleted-long-ago")]})
    backend.fail = None
    one.refresh(OTHER)
    assert [r["id"] for r in held(backend)] == ["a1"]


@open_defect("a save before the first read writes back deleted items")
def test_S6c_save_before_first_read_resurrects_too():
    backend = stored(alarm("a1"))
    backend.fail = OSError("down")
    one = pod(backend, {"alarms": [alarm("a1"), alarm("zombie")]})
    backend.fail = None
    one.of(OWNER)[0]["status"] = "canceled"  # a person acts before any refresh
    one.save()
    one.refresh(OWNER)
    assert "zombie" not in [r["id"] for r in held(backend)]


@open_defect("an unserved owner's first save during an outage is dropped by a restart")
def test_S7_unserved_owners_first_save_during_outage_dropped_by_restart():
    api, backend = serving(OWNER)
    one = pod(backend)
    api.fail = OSError("down")
    one.all().append(alarm("dflt", "default"))
    assert not one.save()
    api.fail = None
    backend._quiet_until = 0.0
    one = restart(one, backend)
    assert [a["id"] for a in one.of("default")] == ["dflt"]


@open_defect("a deletion skipped for an unserved owner comes back when the owner is served")
def test_S4_delete_skipped_for_unserved_owner_comes_back_when_served():
    api, backend = serving(OWNER)
    api.stores[STORE] = {(owner_key("default"), "d1"): json.dumps(alarm("d1", "default"))}
    one = pod(backend, {"alarms": [alarm("d1", "default")]})
    one.replace([a for a in one.all() if a["id"] != "d1"])  # deleted; the API skips it
    api.served.add(owner_key("default"))
    again = restart(one, backend)
    assert [a["id"] for a in again.of("default")] == []


@open_defect("a refusal at start counts as a full read, and the first read then drops items")
def test_S3_refusal_at_start_counts_as_read():
    api, backend = serving(OWNER)
    api.stores[STORE] = {(owner_key(OTHER), "o1"): json.dumps(alarm("o1", OTHER))}
    api.served.add(owner_key(OTHER))
    now = [0.0]
    backend._clock = lambda: now[0]
    api.answer = Response(403, {"detail": "no"})
    one = OwnedState(skill({"alarms": []}), "alarms", records(backend=backend))
    one.all().append(alarm("mine"))
    one.save()
    api.answer = None
    now[0] = 10_000.0
    one.refresh(OWNER)
    assert sorted(a["id"] for a in one.all()) == ["mine", "o1"]


@open_defect("a kept owner is never read, then overwrites another pod's deletion")
def test_S5_kept_owner_never_read_then_overwrites_other_pods_delete():
    api, backend = serving(OWNER)
    one = pod(backend)
    one.replace([alarm("k1", "default"), alarm("k2", "default")])  # unserved: kept here
    api.served.add(owner_key("default"))  # the API now serves them
    two = pod(backend)
    two.replace([alarm("k3", "default")])  # pod two sets one
    read = one.refresh("default")
    one.of("default")[0]["status"] = "canceled"  # pod one changes k1
    one.save()
    two.replace([])  # pod two deletes all of theirs
    one.of("default")[1]["status"] = "canceled"
    one.save()
    assert sorted(a["id"] for a in one.of("default")) == ["k1", "k2", "k3"] or read is not None
