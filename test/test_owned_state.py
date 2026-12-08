"""`OwnedState` over documents shaped as alarm, reminder, timer and stopwatch write them."""
from __future__ import annotations

import copy
import json
import os
from types import SimpleNamespace

import fakeredis
import pytest
from records_api_fake import TOKEN, URL, FakeRecordsApi, Response

from thalovant_skillkit.owned_state import OwnedState
from thalovant_skillkit.records import (
    ApiBackend,
    MemoryBackend,
    PostgresBackend,
    RecordStore,
    RedisBackend,
    owner_key,
)

OWNER = "client-11111111-1111-1111-1111-111111111111"
OTHER = "client-22222222-2222-2222-2222-222222222222"


def _context(owner):
    return {"source": f"app::7::{owner}::s", "destination": "skills", "lang": "en-US",
            "session": {"session_id": "abc"}}


def alarm(item_id="a1", owner=OWNER, **changes):
    return {"id": item_id, "owner": owner, "owner_scheme": 2, "lang": "en-US",
            "context": _context(owner), "created_at": 1791000000.5, "due_at": 1791030000.0,
            "repeat": "weekdays", "timezone": "America/Toronto", "status": "pending", **changes}


def reminder(item_id="r1", owner=OWNER, **changes):
    return {"id": item_id, "owner": owner, "owner_scheme": 2, "lang": "fr-FR",
            "context": _context(owner), "text": "arroser les plantes à côté",
            "created_at": 1791000000.0, "due_at": 1791030000.0, "repeat": "",
            "timezone": "Europe/Paris", "status": "pending", **changes}


def timer(item_id="t1", owner=OWNER, **changes):
    return {"id": item_id, "owner": owner, "owner_scheme": 2, "lang": "en-US",
            "context": _context(owner), "label": "pasta", "duration": 600, "remaining": 600,
            "started_at": 1791000000.0, "expires_at": 1791000600.0, "status": "running",
            **changes}


def stopwatch(item_id="s1", owner=OWNER, **changes):
    return {"id": item_id, "owner": owner, "owner_scheme": 2, "status": "running",
            "started_at": 1791000000.0, "elapsed": 0, "laps": [12.5], **changes}


KINDS = {"alarms": alarm, "reminders": reminder, "timers": timer, "stopwatches": stopwatch}


class Settings(dict):
    """A settings file: `disk` is what a restart would read."""

    def __init__(self, *args):
        super().__init__(*args)
        self.disk = json.loads(json.dumps(dict(self)))

    def store(self):
        self.disk = json.loads(json.dumps(dict(self)))


def skill(settings=None, bus=None):
    return SimpleNamespace(skill_id="skill.test", settings=Settings(settings or {}), bus=bus)


def records(key="alarms", backend=None):
    return RecordStore("skill.test", {}, env_prefix="THALOVANT_TEST", default_key=key,
                       backends=[] if backend is None else [backend])


def held(backend):
    return sorted((json.loads(body) for _, _, body in backend.load_all()), key=lambda r: r["id"])


def stored(*items):
    backend = MemoryBackend()
    records(backend=backend).save_changes([], list(items))
    records(backend=backend).migrate_legacy(SimpleNamespace(load=lambda: []))
    return backend


@pytest.fixture(autouse=True)
def _no_database_env(monkeypatch):
    for name in list(os.environ):
        if name.startswith(("THALOVANT_TEST", "REDIS_")) or name in (
                "DATABASE_URL", "THALOVANT_RECORDS_REDIS_URL"):
            monkeypatch.delenv(name, raising=False)


# -- stored documents load as they were -------------------------------------------------------


@pytest.mark.parametrize("key", KINDS)
def test_settings_written_by_todays_skill_load_unchanged(key):
    items = [KINDS[key]("1"), KINDS[key]("2", OTHER)]
    me = skill({key: copy.deepcopy(items)})
    state = OwnedState(me, key, records(key))
    assert state.all() == items
    assert state.of(OWNER) == [items[0]] and state.of(OTHER) == [items[1]]
    assert state.of(None) == [] and state.loaded


@pytest.mark.parametrize("key", KINDS)
def test_records_written_by_todays_skill_load_unchanged_and_are_not_rewritten(key):
    items = [KINDS[key]("1"), KINDS[key]("2", OTHER)]
    backend = stored(*items)
    before = copy.deepcopy(backend.data)
    state = OwnedState(skill(), key, records(key, backend))
    assert sorted(state.all(), key=lambda r: r["id"]) == items
    assert state.save() and backend.data == before
    assert set(backend.data) == {owner_key(OWNER), owner_key(OTHER)}


@pytest.mark.parametrize("key", KINDS)
def test_the_old_whole_document_is_imported_once(key):
    items = [KINDS[key]("1")]
    legacy = SimpleNamespace(load=lambda: copy.deepcopy(items))
    backend = MemoryBackend()
    me = skill()
    assert OwnedState(me, key, records(key, backend), legacy).all() == items
    assert me.settings.disk[key] == items


def test_an_item_under_an_older_owner_rule_moves_as_the_skills_move_it():
    old = alarm("1", "kitchen-phone")
    old.pop("owner_scheme")
    old["context"] = _context(OWNER)
    backend = stored(old)
    state = OwnedState(skill(), "alarms", records(backend=backend))
    assert state.all()[0]["owner"] == OWNER
    assert list(backend.data) in ([owner_key(OWNER)],
                                  [owner_key("kitchen-phone"), owner_key(OWNER)])
    assert [r["owner"] for r in held(backend)] == [OWNER]


# -- changes reach the disk and the database --------------------------------------------------


def test_a_change_in_place_reaches_the_settings_file_without_a_database():
    me = skill({"timers": []})
    state = OwnedState(me, "timers", records("timers"))
    state.all().append(timer())
    assert state.save()
    assert me.settings.disk["timers"] == [timer()]
    state.all()[0]["status"] = "canceled"
    state.save()
    assert me.settings.disk["timers"][0]["status"] == "canceled"
    assert OwnedState(skill(me.settings.disk), "timers", records("timers")).all()[0][
        "status"] == "canceled"


def test_one_persons_change_writes_only_their_record():
    backend = stored(alarm("1"), alarm("2", OTHER))
    state = OwnedState(skill(), "alarms", records(backend=backend))
    state.all()
    backend.data[owner_key(OTHER)]["2"] = json.dumps(alarm("2", OTHER, status="canceled"))
    state.of(OWNER)[0]["status"] = "canceled"
    assert state.save()
    assert [r["status"] for r in held(backend)] == ["canceled", "canceled"]


def test_a_save_the_database_refuses_is_sent_again():
    backend = stored()
    state = OwnedState(skill(), "alarms", records(backend=backend))
    state.all()
    backend.fail = OSError("down")
    assert not state.replace([alarm()])
    assert state.skill.settings.disk["alarms"] == [alarm()]
    assert state.refresh(OWNER) is None and state.all() == [alarm()]
    backend.fail = None
    assert state.refresh(OWNER).after == [alarm()]
    assert held(backend) == [alarm()]


def test_a_refresh_takes_what_another_pod_did_for_that_owner_only():
    backend = stored(alarm("1"), alarm("2", OTHER))
    state = OwnedState(skill(), "alarms", records(backend=backend))
    state.all()
    elsewhere = records(backend=backend)
    elsewhere.save_changes([alarm("1"), alarm("2", OTHER)],
                           [alarm("3"), alarm("2", OTHER, status="canceled")])
    changed = state.refresh(OWNER)
    assert changed.before == [alarm("1")] and changed.after == [alarm("3")]
    assert sorted(a["id"] for a in state.all()) == ["2", "3"]
    assert state.of(OTHER)[0]["status"] == "pending"
    assert state.refresh(None) is None
    assert state.skill.settings.disk["alarms"] == state.all()


# -- the database down at start ---------------------------------------------------------------


def _down_at_start(settings_items, *database_items):
    backend = stored(*database_items)
    backend.fail = OSError("down")
    state = OwnedState(skill({"alarms": copy.deepcopy(settings_items)}), "alarms",
                       records(backend=backend))
    assert state.all() == settings_items and not state.loaded
    return backend, state


def test_everyone_is_read_once_the_database_answers():
    """B3: one person speaking brings back another person's alarm."""
    backend, state = _down_at_start([], alarm("1"), alarm("2", OTHER))
    assert state.refresh(OWNER) is None
    backend.fail = None
    changed = state.refresh(OWNER)
    assert sorted(a["id"] for a in changed.after) == ["1", "2"]
    assert state.of(OTHER) == [alarm("2", OTHER)] and state.loaded


def test_what_happened_while_it_was_down_is_kept():
    kept = [alarm("same"), alarm("changed"), alarm("removed"), alarm("here-only")]
    backend, state = _down_at_start(
        kept, alarm("same", repeat=""), alarm("changed"), alarm("removed"), alarm("there-only"))
    state.of(OWNER)[1]["status"] = "canceled"
    state.replace([a for a in state.all() if a["id"] != "removed"] + [alarm("added")])
    backend.fail = None
    state.refresh(OWNER)
    found = {a["id"]: a for a in state.all()}
    assert sorted(found) == ["added", "changed", "here-only", "same", "there-only"]
    assert found["changed"]["status"] == "canceled"
    assert found["same"]["repeat"] == ""  # untouched here: the database's version
    assert {r["id"]: r for r in held(backend)} == found


def test_a_save_that_works_before_the_first_read_loses_nothing():
    backend, state = _down_at_start([], alarm("1", OTHER))
    backend.fail = None
    state.all().append(alarm("new"))
    assert state.save()
    state.refresh(OWNER)
    assert sorted(a["id"] for a in state.all()) == ["1", "new"]
    assert sorted(r["id"] for r in held(backend)) == ["1", "new"]


def test_settings_that_are_not_a_list_start_empty():
    assert OwnedState(skill({"alarms": "junk"}), "alarms", records()).all() == []


# -- the owner's other screens ----------------------------------------------------------------


def test_only_the_owners_other_sessions_are_told():
    sent = []
    state = OwnedState(skill(bus=SimpleNamespace(emit=sent.append)), "alarms", records())
    mine = [f"app::7::{OWNER}::{n}" for n in ("phone", "board")]
    for peer in (*mine, f"app::8::{OTHER}::phone"):
        state.seen({"peer": peer, "thalovant_sync": True})
    assert state.share(OWNER, {"schedule": []}, kind="alarm", exclude=[mine[0]]) == 1
    assert sent[0].context["destination"] == [mine[1]]
    assert sent[0].data == {"kind": "alarm", "meta": {"schedule": []}}
    assert state.share(None, {"schedule": []}, kind="alarm") == 0
    state.skill.bus = SimpleNamespace(emit=lambda m: 1 / 0)
    assert state.share(OWNER, {"schedule": []}, kind="alarm") == 0


# -- real servers -----------------------------------------------------------------------------


@pytest.fixture(params=["fakeredis", "redis", "postgres"])
def live(request):
    if request.param == "fakeredis":
        server = fakeredis.FakeServer()
        return lambda: RedisBackend(fakeredis.FakeStrictRedis(server=server), "skill.test", "x")
    if request.param == "redis":
        url = os.environ.get("THALOVANT_RECORDS_TEST_REDIS_URL")
        if not url:
            pytest.skip("no THALOVANT_RECORDS_TEST_REDIS_URL")
        import redis

        redis.Redis.from_url(url).flushdb()
        return lambda: RedisBackend(redis.Redis.from_url(url), "skill.test", "x")
    url = os.environ.get("THALOVANT_RECORDS_TEST_DATABASE_URL")
    if not url:
        pytest.skip("no THALOVANT_RECORDS_TEST_DATABASE_URL")
    import psycopg

    with psycopg.connect(url, autocommit=True) as conn:
        conn.execute("drop table if exists thalovant_records")
        conn.execute("drop table if exists thalovant_records_meta")
    return lambda: PostgresBackend(
        lambda: psycopg.connect(url, autocommit=True), "skill.test", "x")


def test_two_pods_over_one_database(live):
    items = [alarm("1"), reminder("2", OTHER), timer("3"), stopwatch("4", OTHER)]
    records(backend=live()).save_changes([], items)
    one = OwnedState(skill(), "alarms", records(backend=live()))
    two = OwnedState(skill(), "alarms", records(backend=live()))
    assert sorted(one.all(), key=lambda r: r["id"]) == items
    assert sorted(two.all(), key=lambda r: r["id"]) == items
    one.of(OWNER)[0]["status"] = "canceled"
    assert one.save()
    two.refresh(OWNER)
    assert {r["id"]: r["status"] for r in two.of(OWNER)}[one.of(OWNER)[0]["id"]] == "canceled"
    assert len(two.all()) == 4


# -- an owner the store keeps nothing for -----------------------------------------------------


def serving(*served):
    """The records API, through the kit's own backend, for a runtime that serves these."""
    api = FakeRecordsApi(served={owner_key(name) for name in served})
    return api, ApiBackend(URL, TOKEN, "skill.test", "alarms", session=api.session())


def test_an_owner_the_store_does_not_keep_is_kept_here():
    _, backend = serving(OWNER)
    me = skill()
    state = OwnedState(me, "alarms", records(backend=backend))
    state.all()
    assert state.replace([alarm("1"), alarm("here", "default")])
    assert state.refresh("default") is None
    assert [a["id"] for a in state.of("default")] == ["here"]
    assert [r["id"] for r in held(backend)] == ["1"]
    again = OwnedState(skill(me.settings.disk), "alarms", records(backend=backend))
    assert sorted(a["id"] for a in again.all()) == ["1", "here"]
    assert again.refresh("default") is None and again.of("default")
    again.replace([a for a in again.all() if a["id"] != "here"])
    third = OwnedState(skill(again.skill.settings.disk), "alarms", records(backend=backend))
    assert [a["id"] for a in third.all()] == ["1"]


def test_the_others_still_follow_the_store():
    _, backend = serving(OWNER)
    state = OwnedState(skill(), "alarms", records(backend=backend))
    state.all()
    state.replace([alarm("1"), alarm("here", "default")])
    records(backend=backend).save_changes([alarm("1")], [alarm("2")])
    assert [a["id"] for a in state.refresh(OWNER).after] == ["2"]
    assert sorted(a["id"] for a in state.all()) == ["2", "here"]


def test_once_the_store_takes_an_owner_everything_of_theirs_is_sent():
    api, backend = serving()
    state = OwnedState(skill(), "alarms", records(backend=backend))
    state.all()
    state.replace([alarm("1"), alarm("2")])
    assert state.refresh(OWNER) is None and len(state.all()) == 2
    api.served.add(owner_key(OWNER))
    state.of(OWNER)[0]["status"] = "canceled"
    assert state.save()
    assert [r["id"] for r in held(backend)] == ["1", "2"]
    assert sorted(a["id"] for a in state.refresh(OWNER).after) == ["1", "2"]


def test_save_is_false_while_a_database_that_is_set_up_takes_nothing():
    api, backend = serving(OWNER)
    state = OwnedState(skill(), "alarms", records(backend=backend))
    state.all()
    api.answer = Response(403, {"detail": "no"})
    assert not state.replace([alarm("a")])
    # The store pauses after a refusal and counts as not set up: nothing is sent.
    assert not state.replace([alarm("a"), alarm("b")])
    assert not state.save()


def test_save_is_true_with_no_database():
    state = OwnedState(skill(), "alarms", records())
    assert state.replace([alarm("a")]) and state.save()
