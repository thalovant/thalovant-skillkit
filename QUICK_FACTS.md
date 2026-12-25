# Quick facts: thalovant-skillkit

Read from the package source and metadata for 0.40.0, owner and sync (2026-11-25); the cleaner rows for 0.41.0 (2026-11-28); the version and the address and reference rules for 0.41.1 (2026-11-29); visual cards for 0.42.0 (2026-12-02); questions and answers for 0.43.0 (2026-12-07); the 0.43.1 fixes to them (2026-12-08); the shared helpers and the connection gate for 0.44.0 (2026-12-08); `own_lines` slot values for 0.45.0 (2026-12-14); the `connector` module and its test double for 0.46.0 (2026-12-24); the version and the `connector` send for 0.46.1 (2026-12-25).

| Fact | Value |
| :--- | :--- |
| Package | `thalovant-skillkit` |
| Version | 0.46.2 (`thalovant_skillkit/version.py`, `pyproject.toml`) |
| Python | 3.11 or newer (classifiers 3.11 to 3.14) |
| Licence | Apache-2.0 |
| Build backend | `setuptools>=68` |
| Entry points | console script `thalovant-skillkit` = `thalovant_skillkit.cli:main`; no `opm.*` plugin entry points |
| CLI commands | `new`, `locales`, `check`, `check-artifacts` (`thalovant_skillkit/cli.py`) |
| Runtime dependencies | `requests`, `ovos-utils`, `ovos-spec-tools`, `langcodes`, `ovos-workshop`, `thalovant-languages>=0.3.0`, `ovos-date-parser`, `babel`, `model2vec`, `tokenizers<1` (kept below 1 on purpose, see the comment in `pyproject.toml`), `numpy` |
| Extras | `testing` (ovoscope, ovos-bus-client, pytest, pytest-timeout); `skill` and `fleet` are empty names kept for old pins |
| Questions | `ask.Asker` (flagged question, `meta["expect"]`, one reminder and a lapse), `answers` (strict reading, `near_miss`); words in `answer_words/` (56 locales), kit lines in English and French; `context["answering"]` is client-written |
| Shared helpers | New in 0.44.0, used by no skill yet: `outside_text`, `own_lines`, `place`, `turn`, `joining`, `cadence`, `spoken`, `settings_store`, `cards`, `schedule`, `principal` (the connection gate), `second_chance`, `request_location`, `direct_http` (`docs/reference.md`, "Helpers the skills share"); `service_auth` recognises its token in more forms |
| Asking the home | New in 0.46.0, used by no skill yet: `connector.ConnectorLink` (`ask`, `ask_home`, `close`, `for_skill`), `Outcome` (`kind`: `answer`, `hub_error`, `unrouted`, `timeout`, `busy`, `closed`; `hub_error`, `delivered`, `values()`, `speech()`); `ROUTED_WAIT` 3.0 s, `ROUTER_DEADLINE` 12.0 s, `ANSWER_MARGIN` 1.5 s, `MAX_IN_FLIGHT` 4; a request is handed to the bus on a thread of the link's own (0.46.1), so the two waits bound the handler whatever the bus does, and a link has at most `max_in_flight` such threads inside the bus; wire `thalovant.connector.request/routed/response` and `thalovant.home.request/routed/response`, stamps `thalovant_connector` and `thalovant_home`; test double `testing.FakeRouter` on `testing.DeliveringBus` (`docs/reference.md`, "`thalovant_skillkit.connector`") |
| Handback topic | `handback._utterance_topic`: loaded core entry topic; standalone processes retain the legacy contract; one replay with restored request routing and original request correlation |
| Records backends | `records.RecordStore`: Redis, then PostgreSQL, then thalovant-api (`THALOVANT_RECORDS_API_URL`, token from the netrc), else the skill's settings |
| Main modules | `skill.py` (base class), `safety.py` (URL guard, cleaner: its core is `_outside.py`, its comparison words `_comparisons.py`), `device.py` (the device gate), `connector.py` (asking a household's home through the router), `handback.py` (`pass_on`), `fallback.py`, `fleet.py`, `moments.py`, `records.py`, `owner.py` (whose items: the hub-stamped label), `sync.py` (`thalovant.sync` to a connection's other screens), `storage.py`, `testing.py`, `testing_ovos.py` |
| Vendored in | ovos-runtime-image `v1.27.0` to `v1.29.0` pin exactly 0.41.1 (`runtime-wheels/wheels.manifest`); no image carries 0.42 yet, so a skill that requires it does not install there |
| Tests | `test/`; run `uv run python -m pytest -q` (the `dev` group brings the test-only packages). The live Redis and PostgreSQL tests need `THALOVANT_RECORDS_TEST_REDIS_URL` and `THALOVANT_RECORDS_TEST_DATABASE_URL` |
| Documentation | `docs/reference.md`, `docs/records.md`, `docs/performance.md`, `docs/testing-audio.md`; public: https://docs.thalovant.com/developers/writing-a-skill |
| Changelog | `CHANGELOG.md` |
