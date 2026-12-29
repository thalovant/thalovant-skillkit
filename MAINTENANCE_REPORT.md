## 2026-12-29 — 0.46.3: two findings from review summaries

CodeRabbit writes "Architecture Findings" in the summary of a review, outside any thread. The sweeps of 0.46.1 and 0.46.2 read threads only, so two findings on merged pull requests were never tried. Each was reproduced on `main` at `c30dd0d4` (0.46.2) before anything changed.

| Where | Finding | Result |
|---|---|---|
| `connector.py`, `ConnectorLink._request` (review of #99) | A request the bus holds after `UNROUTED` or `CLOSED` shares the caller's nested dictionaries: changing them changes what the router receives | Held. With `HoldingBus`, `args["target"]["name"]` changed after `ask` returned reached the router under the first request id; so did a Home Assistant `action`. Fixed: the payload is copied whole (`_own`). Five tests in `test/test_connector.py`. |
| `_outside.py`, `_korean_figure_begins` (review of #104) | "가격삼십만5000원" cut at 5 gives "가격삼십…" | Held; a limit of 4 gave "가격삼…". Fixed: the number words are followed past the cut (`_goes_on_in_digits`, `_AHEAD`). Thirteen cases and one read-limit test in `test/test_outside_cleaner.py`. |

What was looked at and left: the context of a request is still the utterance's own, copied one level deep (AUDIT.md, under `connector`). `speakable_long` gives the same result as in 0.46.2 for every text tried: it leaves a word with a digit in it out whole.

Verification, run locally on Python 3.12: with `connector.py` and `_outside.py` of `c30dd0d4` put back, the five new tests of `test/test_connector.py` fail (75 others pass) and so do six of the thirteen new cases and the read-limit test of `test/test_outside_cleaner.py` (the seven cases that pass there pin what 0.46.2 already did). With the fixes: `test/test_connector.py` 81 passed, `test/test_outside_cleaner.py` 1,390 passed, the full suite 5,034 passed, 5 skipped and 1 failed, `test_redis_or_postgresql_win_over_the_api`, which needs the `redis` package that was not installed there and fails the same way on `c30dd0d4`; the pull request's checks install it. `ruff check thalovant_skillkit test scripts` is clean. The first run of the pull request's checks failed on Python 3.12 in `test_one_line_is_logged_per_request_with_its_id_and_no_name`, a test older than this change: the request id, 32 random hexadecimal digits, held "101", the device id the test looks for in the log line (about 7 runs in 1,000). The test now takes the id out of the line before it looks. Nothing was said by a voice or run on a hub; the Korean examples are the reviewer's and one made here in the same pattern, and were not checked by a reader of Korean.

### Transparency Report

- **AI Model**: Claude Fable 5.2 (`claude-fable-5-2`).
- **Actions Taken**: reproduced the two findings, wrote the copy of the payload and the look past the cut, their tests, and the entries in CHANGELOG.md, AUDIT.md, FAQ.md, SUGGESTIONS.md and docs/reference.md.
- **Oversight**: written by an AI agent on a branch; reviewed in the pull request and merged by a maintainer.

## 2026-12-25 — 0.46.2: five remarks on the last change of 0.46.1

CodeRabbit could not read #102 before it was merged (its review limit) and does not review a merged pull request on request. A pull request that showed the same change against the commit before it (#103, closed unmerged) got its review after 0.46.1 was released: five remarks, each tried on `main` at `f5f88189` first. All five held.

| Where | Finding | Result |
|---|---|---|
| `_outside.py`, `_said_of_a_value` | "≥ 5 이상도 가능" became "5 이상 이상도 가능" | Fixed: `_AFTER_COMPARISON_WORDS`. `test_the_beginning_of_a_longer_word_is_no_comparison_already_said`. |
| `_outside.py`, `korean_figure_cut` | "(삼십만원)" cut after "삼" kept "(삼" | Fixed: a mark is no word (`_korean_figure_begins`). |
| `_outside.py`, `_whole_numbers` | "VIP삼십만원" cut after "삼" lost "VIP" | Fixed: only the figure goes. |
| `_outside.py`, `_whole_numbers` and `korean_figure_cut` | "우리 회사만이 답입니다" lost "사만" | Fixed: number words against a word are that word's, however many. |
| `outside_text.py`, `_shortened` | `AttributeError` with a core loaded before 0.46.1 | Fixed: `getattr`, as `_without_tags` does. `test_a_word_is_still_cut_with_a_core_loaded_before_the_korean_check`. |

CodeRabbit then read this pull request (#104) and left three more, fixed in it: endings written one against the other after comparison words ("이상에서도": `_ends_after_endings`, up to `_MOST_ENDINGS`), a Latin letter with a mark before a figure ("Café삼십만원": `_latin`), and the core of 0.46.1 loaded beside this `outside_text` (its `korean_figure_cut` is used: `test_a_core_of_0_46_1_still_keeps_a_korean_figure_whole`).

Verification: the new cases fail with `_outside.py` and `outside_text.py` of `f5f88189` put back (counted in the pull request); the full suite and `ruff check thalovant_skillkit test scripts` (results in the pull request). Nothing was said by a voice or run on a hub; the Korean examples are the reviewer's and were not checked by a reader of Korean.

### Transparency Report

- **AI Model**: Claude Fable 5.2 (`claude-fable-5-2`).
- **Actions Taken**: reproduced the five remarks, rewrote the rule for Korean number words at a cut, added the endings after comparison words and the fallback for an older core, their tests, and the entries in CHANGELOG.md and AUDIT.md.
- **Oversight**: written by the session lead; merged after CodeRabbit read this pull request and the checks passed.

## 2026-12-25 — 0.46.1, the CodeRabbit threads left open on merged pull requests

The owner asked to fix the CodeRabbit comments. 22 review threads were unresolved on merged pull requests (#85, #89, #91, #95, #98). Each was read against `main` at 0.46.0 and tried with a probe before anything changed. Seven still held and are fixed here; fifteen had been fixed by a later pull request without the thread being closed.

| Pull request | Where | Finding | Result |
|---|---|---|---|
| #98 | `connector.py` | A send can block before the waits start, and `close()` cannot end it | Fixed here. 0.46.0 had fixed the case of a client that says it is not connected. |
| #95 | `CHANGELOG.md` | "Output is unchanged" for the bounded read | Fixed here: the sentence, and the output it was wrong about. |
| #95 | `test_shared_helpers.py` | The packaged-location test can pass on a remembered answer | Fixed here. |
| #95 | `outside_text.py` | "value 1 000" cut to "value 1" | Fixed here. |
| #89 | `outside_text.py` | "10 万" still cut with a limit of 7 | Fixed here. |
| #89 | `outside_text.py` | A code that begins with letters is cut | Fixed here. |
| #91 | `ask.py` | `heard` silences the question its own utterance led to | Fixed here for a hub's bus. Not for a bus that delivers in the emitting thread ([SUGGESTIONS.md](SUGGESTIONS.md)). |
| #91 | `answer_words/fr-CA` | "absolument non" read as yes | Already fixed in 0.43.1 (#92): `test_a_french_yes_followed_by_non_is_no_yes`. |
| #91 | `answer_words/sl-SI` | "zagotovo prosim" read as repeat | Already fixed in 0.43.1: `test_a_yes_with_a_courtesy_after_it_is_a_yes_not_a_repeat`. |
| #91 | `answers.py` | `kinds` given as an iterator | Already fixed in 0.43.1: `test_kinds_may_be_an_iterator`. |
| #91 | `answers.py` | "play Inception" taken as a choice | Already fixed in 0.43.1: `test_a_request_or_a_refusal_around_a_choice_is_no_answer`. |
| #91 | `answers.py` | A language without words reads a choice's text | Already fixed in 0.43.1: `test_a_language_without_words_does_not_read_a_choice_by_its_text_either`. |
| #91 | `answers.py` | "the fourth" with five choices | Already fixed in 0.43.1: `test_the_fourth_is_the_fourth_of_five_and_the_last_is_not`. |
| #91 | `answers.py` | A phrase said exactly is a near miss | Already fixed in 0.43.1: `test_a_phrase_said_as_it_is_is_no_near_miss`. |
| #91 | `ask.py` | Pauses of SSML in a plain string are not counted | Already fixed in 0.43.1: `test_the_wait_counts_a_pause_written_in_a_plain_string`. |
| #91 | `ask.py` | Two questions at once leave the wrong one pending | Already fixed in 0.43.1: `test_two_questions_at_once_leave_pending_on_the_one_the_room_heard_last`. |
| #91 | `ask.py` | A replaced timer's callback still speaks | Already fixed in 0.43.1: `test_a_timer_replaced_while_its_callback_waited_says_nothing`. |
| #91 | `ask.py` | A reminder shows an untrusted card raw | Already fixed in 0.43.1: `test_a_reminder_shows_an_untrusted_card_cleaned_and_marked`, `test_a_reask_shows_an_untrusted_card_cleaned_and_marked`. |
| #89 | `place.py` | `_packaged` follows `OVOS_DEFAULT_CONFIG` | Already fixed in 0.45.0 (#95). |
| #85 | `CHANGELOG.md` | "above" for an entry that is below | Already fixed by #86. |
| #85 | `MAINTENANCE_REPORT.md` | Says the sdist carries the changelog | Already fixed by #86. |
| #85 | `MAINTENANCE_REPORT.md` | Records a merge that had not happened | Already fixed by #86, and the merge has happened since. |

What changed:

- [connector.py](thalovant_skillkit/connector.py): `ConnectorLink._exchange` hands the request to the bus on a thread of the link's own (`_send`) and starts the handler's waits at that moment. A send the bus still holds when `routed_wait` runs out is counted (`_held`), and the link sends nothing more until it comes back. No signature, default or wait changed.
  - Measured on 0.46.0 with the client's own class (ovos-bus-client 2.11.29a1, connection never opened, lost between the link's check and the send): the handler was held 20.0 s, and `close()` returned while it stayed blocked. With the change, and `routed_wait` set to 0.2 s: `unrouted` after 0.2 s, and `close()` ends it at once.
  - Considered and not done: taking the time of the send off `routed_wait`. A client that reconnects after five seconds sends the request then, and a wait already used up would answer `unrouted` for a request that is on its way.
- [ask.py](thalovant_skillkit/ask.py): `Asker.heard` notes its place in the order of arrival before it waits for the lock (`_arrived`), and silences a question only when the question was stored before that. The 2026-12-14 sweep had left this thread with "the only way to tell is the words"; the order of arrival needs no words, and covers the case a hub can produce.
- [outside_text.py](thalovant_skillkit/outside_text.py): `_shortened` reads `_LOOK_AHEAD` (64) characters past its window, and `speakable_long` hands it at most `MAX_LONG_TEXT + 1` characters, so the published bound on what is read stands. Against the cut of before 0.45.0, with today's multiplier rule, 200,000 made-up texts gave the same result whenever both read the same stretch.
- [test_shared_helpers.py](test/test_shared_helpers.py): the packaged-location test clears `_packaged`'s memory before and after. With the loader of before 0.45.0 and a remembered answer, the test as merged passed; with the memory cleared it fails, as it should.
- Version 0.46.1 in `version.py`, `pyproject.toml`, `uv.lock` (the package's own entry), the README and reference install pins and QUICK_FACTS. Not tagged, not published.

Tests: 11 new or changed tests fail on the 0.46.0 sources and pass here. In [test_connector.py](test/test_connector.py) seven new ones (70 in all, every line and branch of `connector.py`: 280 statements, 90 branches), one of them a check that a handler which raises after `routed` still ends the wait at once, as before. In [test_ask.py](test/test_ask.py) one. In [test_shared_helpers.py](test/test_shared_helpers.py) three new and one tightened. Whole suite on Python 3.13.11, four workers: 4987 passed, 54 skipped (the live Redis and PostgreSQL runs, the voice file); `ruff check thalovant_skillkit test scripts` clean.

Not verified: nothing was run on a hub, a device or a live bus. The bus client's 20 seconds were measured on its class without a connection, and the test that uses that class skips on a client that does not have its two waits (`CONNECT_WAIT_S`, `SEND_RECONNECT_TIMEOUT_S`). No skill was run against this version.

### Transparency Report

- **AI Model**: Claude Fable 5.2 (`claude-fable-5-2`).
- **Actions Taken**: read the 22 threads and the code each names; probed every claim on `main`; wrote the four changes, their tests, the measurements and these notes; bumped the version; opened the pull request.
- **Oversight**: the owner asked for the fixes. Review is in the pull request; the agent did not merge, tag, publish, or answer any review thread.

## 2026-12-25 0.46.1: the cleaner threads left open on #81 and #82

24 CodeRabbit threads on the cleaner for outside text were still unresolved on two merged pull requests (#81, #82). Each was read against `main` at `faee96dd` and tried on that code before anything changed. Seven still held in the code and are fixed; three were about the documents and two about the tests, fixed too; eleven had been fixed by a later commit without the thread being closed; one is declined.

| Pull request | Where | Finding | Result |
|---|---|---|---|
| #82 | `_outside.py` | "www.example.com™" loses its sign | Fixed here: `_before_a_sign`. `test_a_sign_written_against_a_top_level_domain_stays`. |
| #81 | `_outside.py` | A sign reads the number of the next line | Fixed here: `_along_the_line`. `test_a_comparison_does_not_reach_across_a_line_break`. |
| #81 | `_outside.py` | "> (60 mg)" puts the words inside the bracket | Fixed here: `_value_end`. `test_the_words_follow_a_quantity_closed_after_its_unit`. |
| #81 | `_outside.py` | A stacked sign reaches the number on a later pass | Fixed here: `_already_compared`. `test_a_sign_stacked_before_a_bracket_never_reaches_its_number`, `test_a_cut_does_not_bring_a_stacked_sign_to_the_number`. |
| #81 | `_outside.py` | A hidden `://` takes every colon and slash | Fixed here: `_break_schemes`. `test_a_hidden_scheme_separator_takes_only_its_own_colon_and_slashes`. |
| #81 | `_outside.py` | A cut leaves part of a figure written in numerals | Fixed here: `_whole_numbers`. `test_no_cut_leaves_a_figure_written_wholly_in_numerals`. |
| #81 | `CHANGELOG.md` | "A `www.` address goes whole" is too wide | Fixed here for scripts with spaces (`_SPACED_SCRIPT`, `test_a_path_goes_with_its_address_where_the_script_puts_spaces`); the 0.41.0 entry is qualified, and the limit for scripts without spaces is in [AUDIT.md](AUDIT.md). |
| #81 | `CHANGELOG.md` | Which cleaners read entities | Fixed here: the 0.41.0 entry and step 1 of the reference name `speakable` and `ssml.strip_tags`; `strip_markup` reads none. |
| #81 | `docs/reference.md` | The example words a dialog in one language and its comparison in another | Fixed here: the example uses `self.lang` with `speak_dialog`, and shows `speak_to` with `self.dialog(name, lang, data)` for the message's language. |
| #81 | `docs/reference.md` | The read limit's three characters of look-ahead are not documented | Fixed here: step 1 of the reference and `speakable`'s docstring. `test_the_read_limit_looks_three_characters_ahead_and_no_further`. |
| #81 | `test_outside_cleaner.py` | A test skips its markup check when an address is left | Fixed here: `test_nothing_a_later_reader_drops_can_hide_markup` asks the oracle for markup alone, every time. |
| #81 | `test_outside_fuzz.py` | The placement oracle does not check which sign owns the words | Fixed here: `_misplaced` holds each word to the number of its own sign. `test_the_placement_oracle_holds_each_word_to_its_own_signs_number`. |
| #81 | `_outside.py` | `www.` addresses with labels in another script stay | Already fixed in 0.41.0, by a later commit of #81: `test_a_www_address_with_native_script_labels_goes_too`. |
| #81 | `CHANGELOG.md` | The claim about native top-level domains | Already fixed: the entry and the reference say "listed", and `.世界` is in the list. `test_a_whole_host_goes_before_a_part_of_it`. |
| #81 | `docs/reference.md` | The guard for an older kit lets an address through | Already fixed: the documented guard removes it. `test_the_documented_guard_for_an_older_kit_lets_no_phonemes_through`, with "www.example.com" added here. |
| #81 | `test_outside_cleaner.py` | The fleet test checks the signs together | Already fixed: `test_every_locale_the_fleet_ships_has_its_own_words` checks each sign. |
| #81 | `test_outside_fuzz.py` | Shared word order taken for shared recognition | Already fixed: the fuzz check skips a text where a sign is left. `test_a_sign_one_language_leaves_is_said_by_the_language_that_reads_its_value` added here for the reviewer's example. |
| #81 | `test_outside_fuzz.py` | A word after an unrelated number passes | Already fixed: `test_the_placement_oracle_rejects_a_word_after_another_number`, with more controls added here. |
| #81 | `test_outside_fuzz.py` | Markup is checked after unprintable characters are masked | Already fixed: `unsafe_markup`. `test_the_markup_oracle_sees_markup_behind_an_address`. |
| #81 | `_outside.py` | "1e3 <" is not read as a number | Already fixed: `_is_a_number`. `test_a_number_with_an_exponent_is_one_before_the_sign_too`. |
| #81 | `_outside.py` | The second part of a value after a spaced unit | Already fixed: `_value_end`. `test_following_words_stay_at_the_number_beside_the_sign`. |
| #81 | `_outside.py` | A part of a host is taken before the whole host | Already fixed: `_host`. `test_a_whole_host_goes_before_a_part_of_it`. |
| #81 | `_outside.py` | A cut parts a figure of numerals and digits | Already fixed: `_whole_numbers`. `test_no_cut_leaves_a_figure_written_with_numerals_and_digits`. |
| #81 | `_outside.py` | "≤ ≥ 5" should say the second sign | Declined. The output the thread reports ("5 이하 이상") no longer happens: the text stays as written, which is the documented rule ("Comparison words" in [docs/reference.md](docs/reference.md)) and is pinned by `test_a_sign_never_reaches_a_number_past_another_sign`. Saying the nearer sign is in [SUGGESTIONS.md](SUGGESTIONS.md). |

What changed:

- [_outside.py](thalovant_skillkit/_outside.py), eight places. A sign and its number are read on one line (`_SPACE_ON_THE_LINE`, `_along_the_line`, used by `_scan_after` and `_a_value_after`). `_value_end` takes the closing marks after a unit. `_already_compared` keeps `_say_signs` from wording a number that already carries the words of its row. `_break_schemes` blanks the colon and the two slashes it found and nothing else. `_whole_numbers` treats a figure written wholly in numerals as one. `_before_a_sign` ends a host before a sign folded into its top-level domain. `_PORT_AND_PATH` takes letters of scripts with spaces (`_SPACED_SCRIPT`), and `_addresses` takes the marks of a last letter that is not ASCII. `_host_before_a_tail` accepts a listed top-level domain in its own script before a hyphen, an underscore or a sign.
- The last of these was not in any thread. "www.пример.рф-Konto", "www.пример.рф™" and three more came back whole from `speakable` at `faee96dd`: an address left in outside text. Found while trying the sign rule on non-ASCII hosts.
- No public name, signature or default changed. The names `thalovant-connector-spec` imports from this module (`_ENTITY`, `MAX_ENTITY_PASSES`, `_entity`, `_remove_www`, `_unsafe`, `view`) are as they were.
- The hub's cleaner is a copy of this file, carried from a kit release. The copy read on 2026-12-25 (spec 0.9.1) is the file of kit 0.44.0, the same bytes as `main` before this change. Until the spec carries the new file the hub says the texts above the old way; [docs/reference.md](docs/reference.md) lists them under "Where the hub's cleaner differs", a section that still described spec 0.7.0 as open and is brought up to date.
- [safety.py](thalovant_skillkit/safety.py): `speakable`'s docstring states the three characters of look-ahead. No code.
- [docs/reference.md](docs/reference.md): steps 1, 4, 5 and 8 of the cleaner, "Comparison words", and the example of a dialog with a comparison. [CHANGELOG.md](CHANGELOG.md): the 0.46.1 section, and two sentences of the 0.41.0 section corrected in place with a note that says so. [FAQ.md](FAQ.md): two questions. [AUDIT.md](AUDIT.md), [SUGGESTIONS.md](SUGGESTIONS.md): what is left.
- One pinned expectation changed: the shared vector "an address with a mark between" in [test_shared_speech_vectors.py](test/test_shared_speech_vectors.py) now keeps the slash of the path ("see http̸ evil.example/a now"). The same vector in the connector spec (0.9.1) still expects every slash gone, and is listed in that test file (`KEEPS_MORE_HERE`). The kit's CI does not install the spec; with the spec on the path the file gave 143 passed.

How each claim was tried: the source of `faee96dd` was put back alone, with the new tests in place, and the tests run; then the new source again.

Tests: 20 new tests in [test_outside_cleaner.py](test/test_outside_cleaner.py), two new and two reworked in [test_outside_fuzz.py](test/test_outside_fuzz.py), one changed in [test_shared_speech_vectors.py](test/test_shared_speech_vectors.py). With the source of `faee96dd` put back, 73 of their cases fail in 16 tests (all the tests named in the table's first seven rows among them); with the new source all pass. Whole suite on Python 3.13.11, four workers: 5085 passed, 83 skipped (the live Redis and PostgreSQL runs, the OVOS integration tests that CI runs in a job of their own, the connector spec's vectors, the voice file); `ruff check thalovant_skillkit test scripts` clean. The fuzz tests ran 12,000 rounds with a seed of their own (`SKILLKIT_FUZZ_ROUNDS`, `SKILLKIT_FUZZ_SEED`) and found nothing. 8,500 made-up texts were cleaned by the old and the new source: every difference was one of the changes above, and every new output was stable when cleaned again.

Not verified: nothing was run on a hub or said by a voice. The Hindi, Bengali, Korean and Basque outputs were checked against the word lists in `_comparisons.py`, not by a reader of those languages. The fuzz runs are random and prove nothing beyond their rounds. The spec's own tests were not run against the new file. Another pull request edits the same 0.46.1 section of the changelog and these notes at the same time; whichever merges second has to be brought up to date by hand.

### Transparency Report

- **AI Model**: Claude Fable 5.2 (`claude-fable-5-2`).
- **Actions Taken**: read the 24 threads and the code each names; tried every claim on `main`; wrote the eight changes to the cleaner, their tests, the stricter fuzz oracle, the comparison of old against new, and these notes; opened the pull request.
- **Oversight**: reviewed by the session lead before merge. The agent did not merge, tag, publish, or answer any review thread.

## 2026-12-25 — 0.46.1, second round: seven threads on #99, #75, #65 and #64

Seven review threads were still open after the sweep above: two new CodeRabbit remarks on #99 (0.46.1 itself, merged and not released), one on #75, one on #65, and the three CodeQL alerts from #64. Each was tried on `main` at faee96dd before anything changed.

| Pull request | Where | Finding | Result |
|---|---|---|---|
| #99 | `connector.py` | A send that stays inside the bus after `routed`, or after the answer, is not counted: one more thread per request | Fixed here. |
| #99 | `ask.py` | An utterance that came before a newer question is forgotten, and the older question, put back, gets a reminder | Fixed here. |
| #75 | `handback.py` | Without a core in the process, a modern workshop replays on the spec topic and a legacy-only core gets nothing | Already fixed before #75 was merged (bbd4b61c): `test_standalone_skills_keep_the_legacy_contract`. |
| #65 | `test_ssml_phoonnx.py` | The helper for known phoonnx defects skips on any wrong reading | Fixed here. |
| #64 | `ssml.py`, `test_ssml_matrix.py`, `test_ssml_phoonnx.py` | CodeQL, "overly permissive regular expression range" (alerts 1, 2 and 3) | The range was meant. Rewritten so that it says so; the same characters match. Not dismissed. |

What changed:

- [connector.py](thalovant_skillkit/connector.py): a link counts every thread it has inside the bus's `emit` (`_senders`), from before the thread starts (`_take_sender`) until `emit` returns (`_sender_returned`), whatever the router said meanwhile. There are never more than `max_in_flight`. When all are inside the bus, a request waits for one to come back within its `routed_wait`, and is otherwise `unrouted` and not sent; after one request waited in vain the next are told at once (`_starved`), until a send comes back. The count of 0.46.1 (`_held`: a send still inside when `routed_wait` ran out, after which nothing more is sent) is unchanged.
  - Measured on faee96dd with `testing.DeliveringBus`, `testing.FakeRouter` and a listener of the request registered after the router that does not return: 20 requests left 20 threads inside the bus, with `max_in_flight` at 1 and at 4, with the router saying `routed` only and with the router answering. On this branch: 1 and 4 threads, and 1 and 4 requests sent.
  - Considered and not done: counting such a send as held, so that nothing more is sent at once. On a bus that delivers in the emitting thread the answer wakes the handler while its own sender is still on its way out of `emit`, so the next request would be refused for no reason. And the bus did deliver to the router: up to the cap, requests are still carried out.
  - Considered and not done: a full `routed_wait` once a sender is free. The handler's bound would go from 16.5 s to 19.5 s. The time waited for a sender is taken off `routed_wait` instead ([AUDIT.md](AUDIT.md)).
- [ask.py](thalovant_skillkit/ask.py): `Asker.heard` keeps the place of an utterance that arrived before the question it finds (`_State.missed`). A newer question carries it on, and a question put back over a newer one is silenced when it was asked before that utterance. The newer question is left alone, as in 0.46.1.
- [ssml.py](thalovant_skillkit/ssml.py): `_XML_ILLEGAL` is written as the complement of XML 1.0's `Char` rule, in a raw string. CodeQL's rule (`py/overly-large-range`, read in its source) flags a range of ten or more ASCII characters with a bound that is no letter or digit, unless it starts at a space or at U+0000 or is written with escapes; the range from U+000E to U+001F was such a range, and it was meant. The old and the new pattern were run over every code point: the same 2,079 match. The two test files had their own copy for the control characters (29 code points); it is one pattern now, in [ssml_matrix.py](test/ssml_matrix.py), written the same way.
- [test_ssml_phoonnx.py](test/test_ssml_phoonnx.py): `_skip_until_fixed` takes the one wrong reading it knows and skips on that reading only; any other reading has to be the right one. The three readings were taken from phoonnx 1.96.2a2 itself: "It is half past seven p.m..", "9 pm", and "sept heures et demi du soir" with ovos-date-parser 0.45.2a2. With ovos-date-parser 9.0.0a1 and 22.0.3a1 the French one is read right, so that test now runs as a test.

Tests:

- [test_connector.py](test/test_connector.py): six new tests and one tightened (76 in all, every line and branch of `connector.py`: 308 statements, 100 branches). On the connector.py of faee96dd, `test_a_send_the_bus_holds_after_routed_starts_no_thread_per_request`, `test_a_send_the_bus_holds_after_the_answer_starts_no_thread_per_request`, `test_sends_held_after_their_answer_stay_within_the_cap`, `test_a_request_waits_for_a_sender_that_is_on_its_way_back`, `test_close_ends_a_request_that_waits_for_a_sender` and `test_no_thread_to_send_on_is_a_router_out_of_reach` fail. `test_requests_one_after_the_other_never_meet_their_own_sender` passes on both: it is there for the fix, which must not refuse a request whose sender is on its way out.
- [test_ask.py](test/test_ask.py): three new tests. On the ask.py of faee96dd, `test_an_utterance_that_came_before_a_newer_question_still_silences_the_older_one_put_back` and `test_an_utterance_kept_for_an_older_question_outlives_a_question_in_between` fail; `test_an_utterance_that_came_before_both_questions_silences_neither` passes on both and keeps the fix from silencing too much.
- [test_ssml_matrix.py](test/test_ssml_matrix.py): `test_the_characters_left_out_of_markup_are_exactly_the_ones_xml_cannot_carry` tries every code point against both patterns. It passes on the old pattern too, as it must: nothing was to change.
- [test_ssml_phoonnx.py](test/test_ssml_phoonnx.py): `test_only_the_known_wrong_reading_skips`. With the helper of faee96dd it does not pass: the third case, a new wrong reading, skips. Run with phoonnx 1.96.2a2 in a virtualenv of its own: 304 passed, 2 skipped (the English full stop and the bare hour). The four end-to-end tests errored there, as they do on faee96dd: that machine has voice files and no espeak backend. CI has no voice file and skips them.
- Whole suite on Python 3.13.11, four workers: 4968 passed, 83 skipped (the live Redis and PostgreSQL runs, the optional OVOS stack, the phoonnx file, the connector spec's vectors, and the test on the bus client's own class); `ruff check thalovant_skillkit test scripts` clean. `test_connector.py` and `test_ask.py` also pass with ovos-bus-client 2.12.7a3 (169 passed), where the test on the bus client's own class runs; with the 1.5.0 the base install brings it skips.

Not verified: nothing was run on a hub, a device or a live bus. The case of a send held after `routed` needs a bus that runs listeners inside `emit`; it was produced with `testing.DeliveringBus` only. CodeQL was not run here: whether alerts 1 to 3 close is seen once the scan has run on `main`.

Left open, in [AUDIT.md](AUDIT.md): an utterance that arrives while a session has no question is not kept for a question that was still being sent; a process without a core cannot know that its receiver is spec-only.

### Transparency Report

- **AI Model**: Claude Fable 5.2 (`claude-fable-5-2`).
- **Actions Taken**: read the seven threads and the code each names; reproduced each on `main`; wrote the changes to `connector.py`, `ask.py` and `ssml.py`, their tests, the probes and these notes; opened the pull request. No thread was answered or resolved, no alert dismissed, nothing merged, tagged or published.
- **Oversight**: reviewed by the session lead before merge.

## 2026-12-25 — 0.46.1, third round: three remarks on #101 itself

CodeRabbit reviewed the second sweep (#101) after it was merged and left three remarks on the cleaner for outside text. Each was tried on `main` at `4d3515e2` first; all three held.

| Where | Finding | Result |
|---|---|---|
| `_outside.py`, `_already_compared` | "≥ 5    이상" (four spaces) became "5 이상 이상": only three spaces were looked past | Fixed: the words are looked for along the value's line (`_along_the_line`). `test_words_already_written_after_a_value_are_seen_past_any_number_of_spaces`. |
| `_outside.py`, `_already_compared` | "≥ 5 이상치" kept its sign: the beginning of a noun was taken for comparison words | Fixed: `_said_of_a_value` wants the words whole, or with a Korean particle against them. `test_the_beginning_of_a_longer_word_is_no_comparison_already_said`. |
| `_outside.py`, `_whole_numbers` | "가격 삼십만원" cut inside the figure gave "가격 삼…" | Fixed: `_korean_figure_parted`, `_korean_digit_of_a_figure`. `test_no_cut_leaves_part_of_a_figure_written_in_korean_number_words`, `test_no_read_limit_leaves_part_of_a_figure_written_in_korean_number_words`. |
| `outside_text.py`, `_shortened` (no remark; the same fault beside it) | `speakable_long` cut "가격은 삼십만원입니다" to "가격은 삼십…" | Fixed: `_outside.korean_figure_cut`. `test_a_cut_does_not_part_a_figure_written_in_korean_number_words`. |

Also here: `test_nothing_about_a_household_stays_on_the_link` failed once in CI on #101 because a lock printed a memory address that held the digits of a test device ("202"); the test now leaves addresses out (merged with #101).

Verification: the 31 new cases, 12 of which fail with `_outside.py` and `outside_text.py` of `4d3515e2` put back; `test/test_outside_cleaner.py` whole; the full suite and `ruff check thalovant_skillkit test scripts` (results in the pull request). Nothing was said by a voice or run on a hub; the Korean examples were checked against the word lists, not by a reader of Korean.

### Transparency Report

- **AI Model**: Claude Fable 5.2 (`claude-fable-5-2`).
- **Actions Taken**: reproduced the three remarks, wrote the changes to `_already_compared` and `_whole_numbers`, their tests, and the entries in CHANGELOG.md and AUDIT.md.
- **Oversight**: written and merged by the session lead after the checks passed; no second reader.

## 2026-12-24 — 0.46.0, `connector`: the one client for the hub's home router

The owner asked for the hub-side client of the home router to exist once, in the kit. It existed three times: in the library the Media and Music Assistant skills share, inside the Home skill, and in the Sonos skill, which wrote its own because a public skill cannot depend on that library. The three disagreed on how long to wait.

- New [connector.py](thalovant_skillkit/connector.py): `ConnectorLink` (`ask`, `ask_home`, `close`, `in_flight`, `for_skill`), `Outcome`, `Namespace` with `CONNECTOR` and `HOME`, `new_request_id`, `session_id_of`. One listener per message type, one wait per request id, at most `max_in_flight` waits. Nothing existing changes; the package's `__init__` gains one sentence in its docstring.
- The rule for answers is the Sonos skill's, made stricter in one place: an answer counts when its data names an id the link waits on, the router's stamp names the same id (the three copies also took a stamp that named no id), and the stamp names the session that asked.
- A router error is its own `Outcome.kind` (`hub_error`), where the copies returned `answer` and left the caller to look at `origin`. A closed link answers `closed`, where the copies answered `timeout`. A bus that cannot send is `unrouted`, where the copies raised.
- The waits, read from the router's behaviour and measured against its code with its own test doubles standing in for the listener (2026-12-24):
  - `routed` is sent only after the router has checked who is asking and has sent the request home. With every check answered from memory: median 36 µs, most 221 µs over 50 requests, bus not included. `ROUTED_WAIT` is 3.0 s. Two copies waited 1.0 s on the ground that the router answers "from memory, at once"; the code does not bear that out, since it does work that can wait on something else before it says `routed`. How long that work takes on a loaded hub was not measured here, so 3.0 s is the Sonos skill's number kept, not a derived one.
  - The router's own `timeout` came 0.01 s to 0.48 s after its deadline over 25 requests (it looks for overdue requests every 0.5 s), and 0.55 s after it when other work of 0.6 s ran in the same pass. `ANSWER_MARGIN` is 1.5 s. Two copies used 1.0 s, which covers the half second and leaves half a second for anything else.
  - `ROUTER_DEADLINE` is 12.0 s: every connector's deadline today. `MAX_IN_FLIGHT` is 4, the Home skill's number: the bus client runs handlers on `ThreadPoolExecutor()`, `min(32, CPUs + 4)` threads (read in ovos-bus-client 2.11.29a1 and pyee 13.0.1), and a handler that asks holds one until its answer.
- Home Assistant's dialect (`thalovant.home.*`) is asked by the same link (`ask_home`): the router handles both dialects the same way, the media library's copy already ran both through one wait, and the Home skill's copy is the same code on the other namespace. Not moved here: the choice between a bridge and Home Assistant for a media request, the `media_player` domain the media library adds to a target, and the checks against the connectors' verb sets, which need a package the kit does not depend on (`validate=` takes the caller's check).
- No sentences for the router's errors. The kit has a place for shared lines (`shared_dialog/`, read by `ask.line` and `knowledge.notice_text`), but the existing sentences do not fit a module for any connector: for `not_linked`, `not_available` and `invalid_request` each skill names its own service, and for `agent_unavailable`, `unsupported` and `timeout` the bridge skills say "your Thalovant home bridge" where the Home skill says "your Home Assistant". See [SUGGESTIONS.md](SUGGESTIONS.md).
- [testing.py](thalovant_skillkit/testing.py): `DeliveringBus` and `FakeRouter` (modes `answer`, `routed`, `silent`, `hold`; `script`, `delay`, `session`; `routed`, `respond`, `hub_error`, `stamped`, `wait_for`, `last`, `close`). `FakeBus` is unchanged.
- Uses what the kit had: `message.context_of`, `data_of`, `message_lang`, `utterance`; `speech.bus_of`; `safety.speakable` and `outside_text.dialog_safe` for the words in an answer; `device.link_allowed` is the gate in the examples. `bus.wait_for_response` was not used: it waits on one reply type with a listener per call, and this exchange has two types and must tell "never routed" from "routed, no answer".
- Version 0.46.0 in `version.py`, `pyproject.toml`, `uv.lock` (the package's own entry), the README and reference install pins and QUICK_FACTS. The changelog's "Unreleased" section becomes 0.46.0, so the release also carries the knowledge deadline of #97, which was waiting there. Not tagged, not published. No skill is moved onto the module here.

Tests: [test_connector.py](test/test_connector.py), 63 tests, every line and branch of `connector.py` (252 statements, 84 branches); 13 new tests in [test_testing.py](test/test_testing.py) for the two doubles. Among them: two households with the same session id asking the same thing at the same moment; every outcome kind and every router error; an answer that arrives after the wait ended; 200 unanswered requests at once (never more than 4 waiting, the rest `busy` at once); `close()` during a wait. Whole suite on Python 3.13.11: 4976 passed, 54 skipped (the live Redis and PostgreSQL runs, the voice file); `ruff check thalovant_skillkit test scripts` clean.

Also run, outside the suite because the router is not a dependency of the kit: the new link against the router's current code, with its test doubles as the listener. Ten checks passed: two households with the same session id each got their own answer; `unsupported`, `invalid_request`, `not_available` and `agent_unavailable` (not delivered) came back as `hub_error`; Home Assistant's words came back through `ask_home`; a home that stayed silent ended with the router's `timeout`, not the skill's; with the router stopped the outcome was `unrouted`.

CodeRabbit on #98 found eight things, all taken. In the module: a bus client that is not connected parks whoever sends for longer than both waits, so the link now reads the client's own `connected_event` and answers `unrouted` without sending (what is left of it is in [AUDIT.md](AUDIT.md)). In the doubles: `DeliveringBus.once` could call its handler twice when a handler sent the same type again, and a `FakeRouter` closed by what heard `routed` still answered. In the docs: the example now handles `BUSY` and `CLOSED`, the rule names the stamp of each dialect, the older-kit guard also guards `initialize` and states its 0.38 floor, and the FAQ no longer says the cap keeps a thread free (it bounds one link, not the pool).

AI use: Claude Fable 5.2 (`claude-fable-5-2`) read the three copies and the router, wrote the module, the doubles, the tests and these notes, and ran the measurements. Oversight: the owner asked for the module and set its scope; review in the pull request, not merged, tagged or published by the agent.

## 2026-12-14 — one total deadline per knowledge lookup

The owner decided to fix the residual of the CodeRabbit finding on #88 ([thread](https://github.com/thalovant/thalovant-skillkit/pull/88#discussion_r4822139168)).

- `knowledge._Deadline` keeps a duplicate of every socket the lookup opens. `_watched_session` makes the duplicate in the connection's `_new_conn`, before a proxy's CONNECT and the TLS handshake, for direct connections and for an HTTP(S) proxy. A timer shuts the duplicates when the time is up, which ends the TCP connection under every layer. `_within` caps every socket wait at the time left.
- `ask_service` uses it on both paths. Without a notice, an error caused by the shut connection is raised as `requests.Timeout`. With a notice, the reader turns such an error into `requests.Timeout`, and the caller expires the deadline when it gives up. `_post` sends no retry after a late 401, and no request at all once the time is up.
- Unchanged: a test that patches `requests.post` or `Session.request` is called as before. `MAX_LOOKUP_SECONDS` and `_longest` are as before.
- Limits: resolving the host's address cannot be interrupted. A SOCKS proxy keeps its own pools and only the socket timeout.

Tests in `test/test_blocked_lookup.py`:
- every dripping case now runs with and without a notice;
- `test_headers_sent_a_byte_at_a_time_end_at_the_deadline` (slow-header server);
- `test_a_lookup_through_a_stalling_https_proxy_ends_at_the_deadline` (a CONNECT answered a byte at a time, and a tunnel that never answers the TLS handshake);
- `test_a_lookup_without_a_notice_has_a_total_deadline_too`, `test_nothing_is_sent_once_the_lookup_is_out_of_time`, `test_no_wait_is_longer_than_the_time_left`, `test_the_timers_of_finished_lookups_do_not_linger`.

Against `main`'s `knowledge.py`, 7 of the new header, proxy and no-notice tests fail. Verification: see the pull request.

AI use: Claude Opus 5.5 (`claude-opus-5-5`) wrote the change, the tests and these notes. Oversight: the owner decided the fix; review in the pull request, not merged or published by the agent.

## 2026-12-14 — 0.45.0, `own_lines` slot values keep their punctuation

The owner decided to fix the CodeRabbit finding left open on #89 ([thread](https://github.com/thalovant/thalovant-skillkit/pull/89#discussion_r4835039120)): a slot read from the folded view lost its punctuation ("10:30" gave "10 30", "1030" in Chinese and Japanese).

- `own_lines._traced` builds the view `words` and `_squeezed` build, a character at a time, and records for each character the span of the NFKC input it came from; `_as_written` reads a slot back from that span. `restate` uses it for every slot. The old case-kept view (`plain`) is gone, and with it the fallback to the folded value when folding changed the length ("Straße" gave "strasse").
- `restate_message` prefers a later phrasing the same line reads with the same words and more punctuation.
- Skills checked (read only, `main` of each): coming-soon, date-time, home, news, on-this-day and weather match their own lines with their own copy of `own_lines`, and timer reads its lines itself; none imports the kit's module, so none changes with this release. Of their slot readers, weather strips `?.!,` and folds the location, news folds the provider name (`fold_words`), coming-soon matches `subject` with its own patterns, on-this-day reads the utterance, and date-time and home only ask whether a line matched; none compares a value with a stripped form, so adopting this module would not break them.
- Version 0.45.0 in `version.py`, `pyproject.toml`, `uv.lock` (the package's own entry), README and reference install pins, QUICK_FACTS. Not published.

Tests in `test/test_shared_helpers.py`: `test_a_slot_keeps_its_punctuation_in_every_language` (zh-CN, zh-TW, ja, ko, th, tr, az, hu, fi, et, eu), `test_punctuation_inside_a_name_is_kept_and_around_it_is_not`, `test_the_view_the_lines_match_is_unchanged`, `test_a_later_phrasing_with_the_punctuation_gives_the_value`; `test_a_name_whose_folding_changes_its_length_is_read_as_written` replaces the "strasse" test. Verification: see the pull request.

AI use: Claude Opus 5.5 (`claude-opus-5-5`) wrote the change, the tests, the version bump and these notes, and read the skills. Oversight: the owner decided the fix; review in the pull request, not merged or published by the agent.

## 2026-12-14 — CodeRabbit sweep of #88 to #94: three follow-ups fixed

A sweep of every CodeRabbit comment on this week's pull requests (#88, #89, #91, #92, #94). Of 60 threads, 54 were fixed in their pull request or by the next one (#91's twelve by #92), and these were still open on `main`:

- Fixed: a number cut from its multiplier ("10 万"), `_inside_a_number` in `thalovant_skillkit/outside_text.py` ([#89 thread](https://github.com/thalovant/thalovant-skillkit/pull/89#discussion_r4835039094)).
- Fixed: `_shortened` read past the window ([#89 thread](https://github.com/thalovant/thalovant-skillkit/pull/89#discussion_r4835039112)); the rule chosen for a token crossing the window is to judge it by its part inside the window plus one character, so a run of letters is still cut and never read whole.
- Fixed: `place._packaged()` followed `OVOS_DEFAULT_CONFIG` ([#89 thread](https://github.com/thalovant/thalovant-skillkit/pull/89#discussion_r4835039128)).
- Left open, for the owner: slot values lose their punctuation (`10:30` becomes `10 30`, `own_lines.restate`; [#89 thread](https://github.com/thalovant/thalovant-skillkit/pull/89#discussion_r4835039120)). Mapping the capture back to the original input changes `message.data` for every skill that uses own lines, in every language, so it needs its own change. And a lookup with a notice can still outlive its deadline while the reply's headers arrive or behind an HTTPS proxy, and one without a notice has no total deadline (`knowledge.py`; [#88 thread](https://github.com/thalovant/thalovant-skillkit/pull/88#discussion_r4822139168)); every blocked read is still bounded by `_transport_timeout`.
- Not taken (as recorded in #92): silencing a question for its own triggering utterance ([#91 thread](https://github.com/thalovant/thalovant-skillkit/pull/91#discussion_r4834185421)), see AUDIT.md (0.43.1 known limits).

Tests: `test_a_number_is_not_cut_from_its_multiplier`, `test_a_huge_run_without_a_break_is_not_read_past_the_window` and `test_the_placeholder_is_read_from_the_package_not_the_overridden_default` in `test/test_shared_helpers.py`. Verification: see the pull request.

AI use: Claude Opus 5.5 (`claude-opus-5-5`) checked each thread against `main` with probes, wrote the three fixes, the tests and these notes. Oversight: the owner asked for the sweep; review in the pull request, not merged by the agent.

## 2026-12-08 — 0.44.0, shared helpers and the connection gate

Release of what #89 and #90 merged under "Unreleased": the shared helpers (`outside_text`, `own_lines`, `place`, `turn`, `joining`, `cadence`, `spoken`, `settings_store`, `cards`) and the connection gate with the rest of the repeats (`principal`, `direct_http`, `second_chance`, `schedule`, `request_location`), and the change to `service_auth` (below and in the changelog). The version is raised in `version.py`, `pyproject.toml`, `uv.lock` (the package's own entry only), the README and reference install pins, and QUICK_FACTS. No skill uses the new modules yet.

One correction in this release: the docstring of `direct_http.post_json` and its reference entry said that finding the host's address was the one step `max_seconds` cannot cut short. The connection is watched only once it is open, so opening it and the TLS handshake are not cut short either. A local probe (a server that sends a TLS record header and then one byte every half second) gave up only at the connect part of `timeout`: 3.0 s with `max_seconds=2` and the default `timeout`, 8.0 s with `timeout=(8, 70)`. Both now say so. Not done: watching the connection during the handshake, and tests for the time bound over HTTPS and for the timer being cancelled once a request ends.

CodeRabbit on #94 found that `service_auth` did not keep the last eight tokens it read, as the changelog says: a token read again kept its old place, so after reads of A to H, A and I, A was forgotten and a header still holding it went to a host that is not a service. A token read or remembered again is now the newest kept (`ServiceToken._note`). Two tests, one through the file and one through `remember`, each fail with that half of the fix taken out.

Verification: the whole suite, `-n 4`, gives 4825 passed, 81 skipped on Python 3.11 and 3.14 with the lock file's dependencies (4822 before the token fix, also on 3.13). ruff is clean. `scripts/check-installed-package.py` passes on the wheel and sdist built from this branch (four generated skills). The record tests that need Redis and PostgreSQL were skipped locally. Not run on a hub, a device or a recogniser, and no skill was run against it.

AI use: Claude Opus 5.5 (`claude-opus-5-5`) made the version change, the changelog entry and the docstring correction, and ran the checks above. The owner approved the release; the merge, tag and publication are the owner's.

## 2026-12-07 — the connection gate and the rest of the repeats

On `feat/owned-state-principal`, first on top of `feat/shared-skill-helpers`, then merged with `main` after #89 was squash-merged and 0.43.1 released: new modules `schedule`, `principal`, `second_chance`, `request_location` and `direct_http`, with tests and reference entries, and a change to `service_auth` (below). No version bump, and no skill adopts them.

Compared with the copies on the same inputs: `second_chance` with the copies' English and French lists matched 100,000 generated sentences identically to the five copies; `schedule` matched 200,000 messages per skill except where a copy raised `OverflowError` on a huge integer; `request_location` matched the five City copies on 100,000 pairs; `principal` was compared on 300,000 messages per copy and differs only where it refuses (a connection name over 256 characters, or a fallback stamped with another skill). Removing or weakening `principal`'s conditions one at a time (36 ways) failed the tests in all but two, which change nothing. The module was written before its attack tests, not after.

After an independent review (which says this branch needs fixes before it is merged): `direct_http` no longer reads the body of a refused or redirected reply and takes the kit's service token off other hosts; negations of several words are seen; `principal` refuses a peer field that begins or ends with `:`.

A check after the merge with `main`, along the lines of #89's reviews: `direct_http` had no bound on the whole request (`timeout` bounds each wait, so a server sending a byte at a time held the skill for as long as it liked) and now gives up after `max_seconds`; `second_chance` dropped Turkish ı and other letters with no accent to take off, so "çalış" and "calis" read differently, and stripped openers from a sentence of any length in quadratic time: both fixed. Untrusted text: `principal` passes on no text of the message beyond the fields asked for, and `direct_http` reads no refused body. (This said `request_location` did too; it returned the client's whole location. The second review corrected it, below.) A sentence in Chinese or Japanese matches nothing in `second_chance`, as documented. Each fix has a test that fails without it, and a mutation pass over the six modules left three mutants alive that it judged to change no result. The second review showed one of them wrong: `else` for `elif entries` in `schedule` changes a listing that also carries entries.

The City service was not added to `service_auth.SERVICES`: nothing read says it accepts the runtime's service token (service-auth does not list it, and its deployment example is not applied).

A second independent review, of a7352ab, said to ship once four findings are fixed and the stored list it then held is taken out (it now has its own draft pull request, #93). Each fix has a test that fails without it, and the reviewer's probes were run again:

- `direct_http` (M1): the time bound did not hold for a compressed reply, as urllib3 decodes inside `read1` and keeps reading while the output is empty (the reviewer's empty deflate blocks: `max_seconds=1` took 6 s); nor, found while fixing it, for a server that sends its headers a byte at a time, which `http.client` reads before any clock is looked at. The reply is now asked for and read uncompressed, a compressed one is refused before its body is read, and a timer shuts the connection's socket when the time is up: the reviewer's probe gives up at 1.0 s, and a local server dripping its headers, its body or nothing at all is given up on at the limit. A read error from urllib3 is raised as `requests` raises it.
- The service token: a header built from `service_token()` before the file was renewed, `Bearer` followed by a tab, and an `Authorization ` header name with a trailing space all went to a host that is not a service. `service_auth` now remembers every token it read (the last eight), splits `Bearer` from the token at any space, and takes header names with their spaces stripped. This changes `service_auth` for every caller, in the direction of taking the token off more often: a header holding an older token is now replaced for a service, where it was sent as the caller's own.
- `principal` (M2): `peer_parts("app::42::7::bob::deadbeef")` gave the client's 42 as the id; only `resolve_principal` refused it. The refusal is now in `peer_parts`. The docs said that `source` equal to the peer means the connection sent the message; `Message.forward` keeps `source`, so it does not, and the docs say so.
- `second_chance` (M3): "не open the calendar", "不要 open the calendar" and "open the calendar نه" ran the command, the other script's letters being read as spaces. A sentence with a letter or digit of another script is now not read at all. (M4) Tests now fail when the negation check is taken out of `match` or of `add`, with word lists whose openers hold a negation.
- Smaller: `add` given one string raises `TypeError` (it added each letter); `max_words=None` is the usual cap, and a cap that is not a whole number of 1 or more raises; `negated` applies `MAX_CHARS` before folding; `request_location` returns a copy holding only the fields the City skills and `place` read; a test fails when a listing that carries entries marks the reply as changed.

The reviewer's mutation runner was run again on the result, with mutants of its own for the new code (see the pull request).

Not verified: no skill has run with these, and no live hub, device or service was used. The direct POST was tested against servers on this machine only. `principal` needs a review by someone who did not write it.

### Transparency Report

- **AI Model**: Claude Sonnet 5.5 (`claude-sonnet-5-5`).
- **Actions Taken**: wrote the modules and tests on the branch and opened a pull request. Nothing was merged or released.
- **Oversight**: the owner asked for the work; no person has reviewed the code yet.
- **Merge with main**: Claude Opus 5.5 (`claude-opus-5-5`) merged `main` into the branch: every file the branch did not add is taken as `main` has it. It also made the check above, its fixes, and the fixes after the second review.

## 2026-12-08 — 0.43.1, fixes to the question helpers

An independent review of 0.43.0 and CodeRabbit's twelve open threads on #91 found that `answers` read numbers among the choices as ordinals ("four" among 2, 4, 6, 8 was the 8), took requests and refusals around a choice as that choice ("play Titanic", "not Titanic"), read French "oui non" as yes, and that `ask` resent an untrusted question card raw with its reminder and re-ask, could say a reminder twice, and could send two questions for one session out of order. Each was reproduced on 0.43.0 with the reviewer's probes, fixed in [answers.py](thalovant_skillkit/answers.py) and [ask.py](thalovant_skillkit/ask.py), and has a test that fails on 0.43.0. The word lists were not edited: the reader keeps a "no" from being taken off a yes, and the words of refusal are read from each language's "no" lines.

A second independent review of the first fixes, and CodeRabbit on #92, found that they had gone too far and missed one leak. The cleaner let the words after an unclosed `<!--`, `<![CDATA[`, `<?xml` or `<!DOCTYPE` through (also in 0.43.0), and a later review found the last three still leaked when a `<` followed: each now runs to its own end (`-->` or `>`) or hides the rest of the text, on every path that cleans somebody else's words ([_outside.py](thalovant_skillkit/_outside.py)). Ordinary answers that 0.43.0 read ("the Titanic", "how about Titanic", "in 1999", "nineteen ninety nine") had become no answer: a short hand-written list of words around a choice is added for seven languages, and a year said in halves is read again. The refusal words had taken a bare "t", substrings in Chinese and Japanese, and words of the choice's own title ("no body" for Nobody, Spanish "frio"). The question was sent under the asker's lock, which could deadlock a skill that holds its own lock while it asks; it is now sent outside it. `speech_seconds` timed a `<sub alias>` and a malformed `<break>` differently from 0.43.0; it times them as 0.43.0 did. Number words are read from the answer lists where the hub's `ovos-number-parser` 0.31.8a1 reads nothing. The connector spec's speech vectors, copied into the tests by the first fix, were taken out again: the spec is private and this repository is public. The vector tests run where the spec is installed, as before. One CodeRabbit thread on #91 was not taken: `heard` silencing a question for the utterance that led to it ([AUDIT.md](AUDIT.md)).

Verification: the whole suite, `-n 4`, gives 4147 passed, 82 skipped on Python 3.11 and on 3.14 with the lock file's dependencies, and 4148 passed, 81 skipped on Python 3.12 with the hub runtimes' pins (`ovos-number-parser` 0.31.8a1, `ovos-date-parser` 0.41.6a4, `ovos-workshop` 9.10.1a1). 0.43.0 gave 3949 passed, 82 skipped. With the spec installed, its 143 vector tests pass. ruff is clean. Pop Quiz be44806 (1847 passed, 25 skipped) and Twenty Questions da260cd (2031 passed, 94 skipped) give the same result for every test with 0.43.0 and this branch under the hub pins. The record tests that need Redis and PostgreSQL were skipped locally, as on 0.43.0. Not run on a hub, a device or a recogniser.

AI use: Claude wrote it. A second independent review read the first fixes; the follow-up fixes had a third independent review, which found nothing to fix, before the release.

## 2026-12-07 — helpers the skills had each written

On `feat/shared-skill-helpers`, first on top of the review branch, then merged with `main` after 0.43.0 (the review branch had been squash-merged as #88): new modules `outside_text`, `own_lines`, `place`, `turn`, `joining`, `cadence`, `settings_store`, `spoken` and `cards`, with tests and reference entries. No existing module changes. No version bump, and no skill adopts them: that needs a release and runtime images that carry it.

Compared with the copies on the same inputs: `own_lines` reads 53,484 sentences exactly as the five current copies do; `matching_view`, `dialog_safe` and `spoken_int` gave the same answers as theirs; `speakable_long` matched the splitter copies except where a copy rewrites a written backslash-n, an arrow or a placeholder, or removes invisible characters for its redaction. Where `place`, `cadence`, `joining` and `clip` differ from a copy, the pull request says how.

Not verified: no skill has run with these, and no live hub, device or service was used.

### Transparency Report

- **AI Model**: Claude Sonnet 5.5 (`claude-sonnet-5-5`).
- **Actions Taken**: wrote the modules and tests on the branch and opened a pull request. Nothing was merged or released.
- **Oversight**: the owner asked for the work; no person has reviewed the code yet.
- **Merge with main**: Claude Opus 5.5 (`claude-opus-5-5`) merged `main` (0.43.0) into the branch: every file the branch did not add was taken as `main` has it, and this entry, the changelog's Unreleased section and the reference section were laid over `main`'s text.

## 2026-12-07 — 0.43.0, question cards

Added `display.choices` so a quiz question shows as a question and its answers. Fixed `Asker._send`: for a skill without its own `speak_to`, `display=` raised `TypeError`.

Verification: 3977 passed, 54 skipped; ruff clean. Not seen on a device screen.

AI use: Claude wrote it. No human review.

## 2026-12-07 — 0.43.0, second review and playback timing

Near misses: where the utterance and a choice share a first word of up to three letters, only the rest is compared ("the heating" was read as "The Wire"). Reminders are now timed from the device's `recognizer_loop:audio_output_end`, with the estimate as fallback (`Asker.played`).

Verification: 3812 passed, 5 skipped, 1 failed (the records test that fails on `main`). Not run on a hub.

AI use: Claude wrote and reviewed it (separate agents). No human review.

## 2026-12-07 — 0.43.0, after review

An independent AI review of the first version led to: reminders only for a client that declares `answer_window_ms`; reminder and closing line marked `meta.expect.idle`; a re-ask no longer reopens a question closed meanwhile, and never earns a second reminder; a whole utterance is read before any trimmed form (Chinese "yes" read as "repeat"); the answer-window near-miss threshold raised from 0.6 to 0.65 ("call mom" was taken as "Call of Duty"), and near misses score the whole utterance too.

Verification: 3798 passed, 5 skipped, 1 failed (`test_records_api::test_redis_or_postgresql_win_over_the_api`, which fails on `main` too). Not run on a hub or device.

AI use: Claude wrote and reviewed it (separate agents). No human has reviewed it.

## 2026-12-07 — 0.43.0 questions, answers and silence

The owner asked for conversation helpers: a voice satellite listens without a wake word after a question, but each skill hand-rolled its answer words, none could say "take your time", and a misheard answer got silence. Added [ask.py](thalovant_skillkit/ask.py) (`Asker`, `Patience`, expected answers, speech-time estimate, kit lines), [answers.py](thalovant_skillkit/answers.py) (strict reading and `near_miss`), `speech.ends_in_question` with a debug log in `speak_to`, `testing.assert_questions_flagged`. An `Asker` wraps its skill's own `default_shutdown` to close itself: a method on the base class was tried first and rejected by the guard in [test_skill_base.py](test/test_skill_base.py) that keeps framework names free. `answer_words/` is generated by [import-answer-words.py](scripts/import-answer-words.py) from Pop Quiz `70726fa` and Twenty Questions `14355c6`; no word in it was written or translated. The six English and French kit lines in `shared_dialog` are new text.

Verification: see the results line below. Not verified: no satellite, hub, recogniser or voice; the wire contract was implemented from its description; the speech-time estimate was not measured against audio.

### Transparency Report

- **AI Model**: Claude Sonnet 5.5 (`claude-sonnet-5-5`).
- **Actions Taken**: designed, wrote and tested the modules, data import and documentation in a worktree. Nothing was committed, pushed or released.
- **Oversight**: the owner asked for the work; no person has reviewed the code or the new English and French lines.

## 2026-12-07 — what the review of 0.42.1 left open

Done on `fix/review-2026-12-06`: the "SSML read by phoonnx" check accepts both French year spellings (checked with `ovos-date-parser` 0.41.6a4 and 15.0.0a1, `phoonnx` 1.96.2a2; no dependency pinned); a lookup with `timeout=None` gives `requests` 60 seconds; `post_json` refuses a reply over 2 MiB, with `max_bytes=` to ask for more; a hand-written `meta["display"]` is sent as written and warned about when a screen would likely drop it; documentation errors and gaps from the review. After a further CodeRabbit pass: `post_json` bounds the body of a redirect too; the hand-written card warning covers the visual shapes; the packaging check follows `namespaces = false` (compared with built wheels); two sentences in the changelog and README were wrong or too wide. Then, asked for before a release: a written `\\n` inside a tag is read as a break (it had kept the tag from being seen), `//host.tld` and `www。host` are broken, and a removed address leaves the words after a written break. Checked by tests, and by 200,000 generated strings against `13aa5f53` (no word lost, no bracket or scheme let through); nothing was connected to. thalovant-connector-spec carries its own copy of this cleaner and was not looked at. `www..evil.example` still passes `speakable`, but `tidy_sentence` no longer joins it into an address, so it was left.

Left open: the URL guard accepts private cluster and pod addresses. Refusing them needs the platform to tell the kit its pod and Service ranges (and the node's own addresses), or an egress policy on every runtime; the guard was not changed and no address was connected to. A knowledge lookup's background reader can still be held past the caller's deadline while the reply's headers are still arriving, and through an HTTPS proxy (TLS inside TLS); a lookup without a notice has no total deadline.

Verification: the kit suite with real Redis 7 and PostgreSQL 16; `scripts/card-differential.py`; old and new modules mixed in one process. Not verified: no live hub, satellite or service.

### Transparency Report

- **AI Model**: Claude Sonnet 5.5 (`claude-sonnet-5-5`).
- **Actions Taken**: fixed and tested on the branch; pushed to the open pull request. Nothing was merged or released.
- **Oversight**: the owner asked for the work; no person has reviewed the code yet.

## 2026-12-07 — review of 0.42.1 for security, speed and screens

The owner asked for a review of the kit and the skills, then that the kit be secure, accurate and fast. The fixes are listed under "Unreleased" in `CHANGELOG.md`: screen cards (tap replies, numbers, visual cards, refusals that never cost the words), record store, network, knowledge, URL guard, language and owner handling, and much faster vocabulary matching. No version change and no release.

Verification: the kit suite on Linux; the record tests against a real Redis 7 and PostgreSQL 16; every one of the 51 skill repositories' own tests on 0.42.1 and on this branch, compared by count and failing test name (many fail alike on both in a local environment, and those parts prove less); `scripts/card-differential.py` for the card builders; old and new vocabulary matching compared answer by answer. An independent review of the combined change found defects over three rounds, and the automated review on the pull request found more; those that held up against the code were fixed. Not verified: no live hub, satellite, screen or device; the URL guard changes were checked by parsing only, with no connection made.

### Transparency Report

- **AI Model**: Claude Sonnet 5.5 (`claude-sonnet-5-5`), including the delegated reviews and fixes.
- **Actions Taken**: reviewed, fixed and tested on the branch `fix/review-2026-12-06`; opened the pull request. Nothing was merged or released.
- **Oversight**: the owner asked for the work; no person has reviewed the code yet.

## 2026-12-02 — 0.42.1 review fixes (docs only)

CodeRabbit's review of #85 found three text errors, each checked before changing anything. The 0.42.1 changelog entry said the 0.42.0 entry was "above" when it is below. The 0.42.1 report entry said the sdist carries the changelog; the published 0.42.1 sdist has no changelog file (`MANIFEST.in` and `pyproject.toml` do not add it), so the entry now says where the floor can be read. The report recorded the merge and release as done while the pull request was still open; both have since happened and the entry gives the merge commit and the PyPI check. No code or version change, so no release.

Verification: the sdist file list read from PyPI; `test/test_packaging.py` and `ruff check`; the Test run is this pull request's checks.

### Transparency Report

- **AI Model**: Claude Sonnet 5.5 (`claude-sonnet-5-5`).
- **Actions Taken**: checked each review finding against the repository and the published sdist; corrected the three texts.
- **Oversight**: the owner asked for these fixes; no person reviewed the text.

## 2026-12-02 — 0.42.1 the changelog says what 0.42.0 required

The 0.42.0 CHANGELOG entry did not mention the `ovos-date-parser>=0.41.6a4` floor that #84 added, so the changelog, which is what a reader of the repository or the GitHub release has, said the dependencies were as before. (The sdist and wheel do not carry `CHANGELOG.md`; an installed package shows the floor in its `Requires-Dist`.) Added an entry for the floor and bumped to 0.42.1 (`version.py`, `pyproject.toml`, the pins in README.md, docs/reference.md and QUICK_FACTS.md). No code changed.

Verification: `test/test_packaging.py` (it reads the pins) and `ruff check`; the Test run is this pull request's checks. Not verified: nothing beyond the text changed.

### Transparency Report

- **AI Model**: Claude Sonnet 5.5 (`claude-sonnet-5-5`).
- **Actions Taken**: wrote the changelog entry and bumped the version; opened the pull request; after its checks passed, merged it (9fba8121) and published the GitHub release v0.42.1, as the owner asked; the Publish workflow succeeded and 0.42.1 is on PyPI with `ovos-date-parser>=0.41.6a4` in `Requires-Dist`.
- **Oversight**: the owner asked for this patch; no person reviewed the text.

## 2026-12-02 — 0.42.0 visual cards

`thalovant_skillkit.visuals` (reached as `display.chart`, `display.stat`, ...): ten helpers that build `layout` cards named for a shape the Thalovant web Board draws by itself, with the sizes the page enforces checked here first. Verification: `test/test_visuals.py` (13 tests); the cards the helpers build were also read by the web page's own reader (`thalovant-web: test/fixtures/skillkit-visual-cards.json`, `test/shapes.test.mjs`) and each came back as its shape. The full suite shows the same 15 failures with and without the change (`test_testing_ovos`, `test_cli_check` and others, in this environment); the change adds 13 passing tests and no failure. Not verified: a real skill sending one, and a satellite (the Mark II) drawing the fallback layout, which prints only the caption and has not been run on a screen.

### Transparency Report

- **AI Model**: Claude Sonnet 5.5 (Claude Code).
- **Actions Taken**: wrote `visuals.py`, its tests, the changelog and reference entries on the branch `feat/visual-cards`; compared the output with the web page's reader.
- **Oversight**: the owner asked for the helpers ("do all"); no person has reviewed the code. Not pushed, no pull request.

## 2026-12-02 — require ovos-date-parser 0.41.6a4

`ovos-date-parser` 0.29.0, the newest stable release, imports ten private names from `ovos-number-parser` (`_tokenize_ar` and nine more), and `ovos-number-parser` 0.32.0a3 removed them. `import ovos_date_parser` raised `ImportError`, and 14 tests in [test_moments.py](test/test_moments.py) failed on py3.11, 3.12 and 3.14, on `main` and on every pull request. The `ovos-number-parser` maintainer's answer to an attempt to restore the names (OpenVoiceOS/ovos-number-parser#632): private names are not an API, the bug is in the consumer, and numtag and chronologia replace the number and date parsers. So the fix is here: [pyproject.toml](pyproject.toml) asks for `ovos-date-parser>=0.41.6a4`, the first release that no longer imports them. First tried as a cap `ovos-number-parser<0.32.0a3`; replaced because it only held the old date parser in place.

Verification: a fresh environment with `ovos-date-parser` 0.41.6a4 and `ovos-number-parser` 0.32.0a3 passes the 56 tests of `test_moments.py`; the Test run is this pull request's checks. Not verified: the date parser's other languages beyond what the suite covers; the alpha is not a stable release.

### Transparency Report

- **AI Model**: Claude Sonnet 5.5 (`claude-sonnet-5-5`).
- **Actions Taken**: traced the failure to the dependency releases, tried the cap, then the floor, wrote this entry and the AUDIT entry, pushed to the pull request. No merge, tag or release.
- **Oversight**: none by a person before the pull request.

## 2026-11-29 — 0.41.1 what still came through the cleaner

`speakable("Morning\\nwww.evil.example")` returned its input on 0.40.0 and 0.41.0: the letter of a written `\n` made the address look like part of a word, and a caller that turns the sequence into a break was left with a clean address. The same family: backslashes in place of `//` after a web scheme, an address with "-", "_", "." or a folding sign written against it, an unassigned code point between `[` and `[`, and references left as written that a later reader, or a later cut, turns into markup (the cut case came from a review of the hub router; a list of exact inputs from the skill work added the network path `\\\\host.example\\share`, kept by 0.41.0, and is a test of its own). All are in [_outside.py](thalovant_skillkit/_outside.py), with tests written first in [test_outside_cleaner.py](test/test_outside_cleaner.py) and [test_outside_fuzz.py](test/test_outside_fuzz.py). The reference breaking follows the hub's (`thalovant-connector-spec`, `_references.py`) and adds the cut-short rule.

Kept on purpose: mail addresses; `www.` right after a letter or digit; written escapes that spell a character (`\x5b`) are not decoded. Found while writing it and fixed before the pull request: a quadratic walk in the new mail-address check; the documented older-kit guard having the written-escape gap too; and, by the differential fuzz, four ways the first version kept what 0.41.0 removed (the mail exemption, the sign rule splitting a run, and unassigned code points dropped from the view, which joined a letter to the address after it). The detection of 0.41.0 now runs unchanged and the new rules only add to it.

CodeRabbit's review of ec710518 found: the cut-anywhere test oracle not looking past unassigned and format characters (fixed); a mail address with more after the `www.` part of its local part ("john.www.example.com+tag@...") cut in two (fixed); and "www.example.com™" losing the "™" with the address, which is what 0.41.0 does and is left, the reference now saying so.

Verification: `ruff check thalovant_skillkit test scripts`, `pytest -q`, the installed-wheel check, and a differential fuzz against the released 0.41.0 in which every difference is attributed to one of the new rules and, with them off, the output is 0.41.0's (see the pull request for counts). Not verified: no speech engine heard the output; no skill or live hub ran it.

### Transparency Report

- **AI Model**: Claude Sonnet 5.5 (`claude-sonnet-5-5`).
- **Actions Taken**: wrote the change, tests, version and documentation in a worktree; opened the pull request. No merge, tag, release or publication.
- **Oversight**: none by a person before the pull request; an independent review comes before merging.

## 2026-11-28 — 0.41.0 one cleaner for outside text

The cleaner dropped comparison signs (changing what a safety answer said), rewrote Thai, CJK and Persian writing, was not idempotent, let `[[ ... ]]` phonemes and `www.` addresses through, and about thirty skills had wrapped it to work around this. The core moved to [_outside.py](thalovant_skillkit/_outside.py) with [_comparisons.py](thalovant_skillkit/_comparisons.py); `speakable`, `strip_markup` and `ssml.strip_tags` take `lang`. Tests: [test_outside_cleaner.py](test/test_outside_cleaner.py) and the seeded [test_outside_fuzz.py](test/test_outside_fuzz.py).

Two rounds of independent adversarial review. The first found: U+FFFE/U+FFFF rejoining `[[` and `://` in the pacing twin (present before this change too); comparisons dropped by heuristics for paths and East Asian titles; postposed words splitting quantities; entity reading rewriting the text after a name without `;`. The second found: the documented older-kit guard leaving `[[`; more comparisons read as titles, hearts or arrows; "!>5" said as its opposite; cuts leaving part of a figure; accented words removed as tags; deep nesting raising `RecursionError`. All are fixed with tests, except what is listed as open. A third independent review (of 712590fb) found: bracketed labels said as comparisons; postposed words splitting values ("영하 5도") or reversing one ("5분 < 대기"); a `>` closing a neutralised `‹tag>` said; `=>` said; the older-kit guard raising without a cleaner; `speak_to` beside an older `ssml` letting `[[ ]]` through; signs still lost; entities adding words; missing French and Italian contractions; menu paths said as comparisons. All are fixed with tests; two comparisons written with no joining word in Japanese or Korean are now taken as a label, the price of the label rule. CodeRabbit's review (of 9711585f) found: quadratic copying in the pacing rules; deeply nested markup losing its words in `to_plain`; a `str` subclass without a hash raising; `www.` addresses in other scripts kept; a cut after a Chinese or Korean multiplier; a private-use subtag choosing traditional Chinese; the `compat` stand-in dropping a comparison; a wrong `speak_to` guard statement; and three weak tests. All are fixed with tests.

Verification: `ruff check thalovant_skillkit test scripts`, `pytest -q` and the installed-wheel check on the versions the pull request names. Not verified: no translation was checked by a native speaker; no speech engine heard the output; no skill or live hub ran it.

**The comparison rule was then narrowed** (owner decision): a sign is said only where a number stands right next to it, and the rules about labels, menu paths, joining words, titles and carrying the words to a later number were deleted with their tests. An independent review of fc89f461 had found words moved onto a number that was not compared ("if sugar is above normal take 2 pills" said as "more than 2 pills" in Hindi, Basque, Bengali and Korean), a `‹` in running text silencing a later sign, a bracketed pair swallowing the sign before a number, and `&lt`/`&gt` before a digit left unread. All are tests now. CodeRabbit's review of 79e0c16c then found: a following word placed between a number and its unit ("1 초과 시간30분"); a "≤" reaching a number past another sign; "1e-3 >" not read as a number; a `www.` host removed only in part; a cut leaving the numeral and multiplier before cut digits; the older-kit guard saying `www.` addresses; an unlisted native top-level domain claimed; and weak test oracles. All are fixed with tests.

Open: comparisons between words are no longer said. A tag-shaped run with a quoted value (`a<b and c="x" then d>e`) is still removed, as before. Not the cleaner's: OVOS expands `(a|b)` and `[x]` after filling dialog values; the hub's `clean_speech` still lets `[[ ]]` through until spec 0.7.0; `uv.lock` records 0.39.0.

### Transparency Report

- **AI Model**: Claude Sonnet 5.5 (`claude-sonnet-5-5`), also for the independent review agent (two rounds).
- **Actions Taken**: wrote the change, tests, translations and documentation in a worktree.
- **Oversight**: none by a person before the pull request.

## 2026-11-28 — what `mark` and `phoneme` do on Thalovant voices

Documentation and two docstrings only; no code changed. `mark` said the voice reports when its audio reaches it: no Thalovant voice, satellite or app reports a mark (thalovant-voice, the Android and iOS apps, thalovant-devices and the SDKs were searched). `phoneme` did not say which voices hear it. Checked in the code: a default Thalovant Voice install speaks through its local thalovant-tts (0.1.10, phoonnx 1.94.7a1) with Piper voices, and its satellite sends IPA as phonemes and the written word for X-SAMPA; that server refuses phonemes that open a text. The Android and iOS apps read the written word. Measured on a local copy of a phoonnx speech server, whose default voice is SuperTonic, with a phoneme recogniser, twenty English and French words, two takes each: the pronunciation a skill would ask was heard in 21 of 40 clips of the written word (cases where the default was already that one included) and in 38 of 40 of a respelling given through `sub` (20 and 36 when the word must also appear in the phonemes the recogniser wrote). The Piper voices of the default install were not measured here.

### Transparency Report

- **AI Model**: Claude Sonnet 5.5 (Claude Code).
- **Actions Taken**: searched the clients for mark and phoneme handling, measured SuperTonic, edited the reference page and docstrings; ran the SSML and packaging tests and Ruff. A first version of this text called SuperTonic the default voice; an independent review corrected it.
- **Oversight**: requested by the owner (SSML gaps); reviewed by a second agent, not by a person yet.

## 2026-11-28 — 0.40.1 a provider id is outside words

`provider_name` re-capitalised an unknown provider id and kept any tag in it; the "From …" line goes to a skill's callback, often `speak_to` without `untrusted`. It is cleaned now, and an id with no words is not announced. `knowledge_reply` still returns the service's answer as sent: the caller cleans it, as `docs/reference.md` says of outside words.

Verification: `ruff check thalovant_skillkit test scripts` and `pytest -q` (see the pull request for counts). Not verified: no live service or hub.

### Transparency Report

- **AI Model**: Claude Sonnet 5.5 (`claude-sonnet-5-5`).
- **Actions Taken**: found the path while reviewing the knowledge skills; made the change, the tests, the version pins and this entry.
- **Oversight**: none by a person before the pull request.

## 2026-11-21 — 0.39.0 records through thalovant-api

`RecordStore` gains `ApiBackend`, the store of a tenant's runtime, which never gets a login to the shared hub Redis (a tenant's code could fill a `noeviction` Redis every hub writes to). It is chosen only when no Redis and no PostgreSQL are configured and the platform set `THALOVANT_RECORDS_API_URL`; the token is the runtime group's skill-index token from its netrc, sent only as a Bearer header, never followed through a redirect, never logged. thalovant-api decides the workspace, the skill (a Skill Studio skill attached to the runtime's own skill set) and the owners (the connections its hubs serve). Reads that fail answer None, so a skill keeps its settings; failures and refusals pause the calls so a dead API does not cost every turn its timeout. The whole record suite runs on the new backend against a stand-in of the API, beside 22 tests of its own (selection, token handling, pauses, refusals, batching). Not released or tagged here.

### Transparency Report

- **AI Model**: Claude Opus 5.5 (Claude Code).
- **Actions Taken**: wrote the backend, its tests and the documentation in a worktree; ran the kit's suite and Ruff.
- **Oversight**: owner-decided design (records through an API endpoint with per-workspace limits, no Redis login in workspace code); an independent adversarial review is planned before merge.

## 2026-11-18 — 0.38.2 continuation reply routing

Raw, request-correlated Daily Desk capture showed the canonical continuation reaching News, but its speech targeted the runtime. An intent dispatch is already a reply envelope; copying its routing through a new request caused the next dispatch to swap it back toward the runtime. `hand_back` now uses standard `Message.reply` semantics to restore request direction, passing the modified session explicitly so its blacklist cannot be overwritten by live-session stamping. Peer identity and request correlation remain unchanged. No listener, ACL, global blacklist or pipeline-priority change is made.

The independent request → music intent → handback → news intent → speech regression failed before the correction for string/list destinations and multiple decliners; it passes with the correction. It also verifies immutable inputs, existing exclusions, session extensions and unaddressed local messages. Full validation and scoped runtime rollout are recorded with this release.

### Transparency Report

- **AI Model**: Codex (GPT-6 family; exact deployment identifier unavailable).
- **Actions Taken**: traced only controlled requests on the live runtime and client, corrected reply routing, added end-to-end envelope regression coverage and updated release records.
- **Oversight**: owner-authorized repair; independent agent review and baseline failure reproduction, no human code review. Deployment remains scoped to Daily Desk.

## 2026-11-18 — 0.38.1 handback entry-topic repair

`handback._utterance_topic()` selects the entry topic of the loaded intent core. A modern core receives `ovos.utterance.handle`; an older core keeps `recognizer_loop:utterance`. A standalone skill process keeps the established legacy topic because its remote core is unknown. The handback still emits once, retains request correlation and leaves only the declining skill out of the copied session.

Evidence: the added strict-core regression failed before the change because no replay reached its listener (22 existing tests passed). After the change, `test/test_handback.py`, `test/test_speech.py`, `test/test_skill_base.py` and `test/test_device.py`: **145 passed including packaging**, Python 3.12. The full local suite passed **1785 tests, 5 skipped** (optional integrations); `ruff check thalovant_skillkit test scripts` and `git diff --check` passed. A live, request-correlated Daily Desk trace showed Music Assistant replaying the CBC query on the legacy topic without a new core round. Replaying that same query and its per-turn exclusion on the canonical entry topic started the News handler and returned the correct CBC stream. The SDK waited its five-second empty-reply grace correctly. No permanent runtime deployment has been made yet; that final verification remains required.

### Transparency Report

- **AI Model**: Codex (GPT-6 family; exact deployment identifier unavailable in the session).
- **Actions Taken**: inspected CBC request traces and the pinned runtime source, wrote the compatibility fix and regression tests, ran the focused checks, and updated these records.
- **Oversight**: requested by the owner through the lead agent; independent agent review found no blocking issue; no human code review. The release is scoped to the deployed baseline, with only the handback repair.

## 2026-11-15 - QUICK_FACTS.md added

The repository had no `QUICK_FACTS.md` (workspace rule). Added a table of the package name, version, tags, entry points, dependencies, settings and where the package is vendored, each read from `pyproject.toml`, `version.py`, git tags and, for the image, `ovos-runtime-image` `runtime-wheels/wheels.manifest` at `v1.25.0`. No code changed.

### Transparency report

- **AI model**: Claude Sonnet 5.5 (Claude Code).
- **Actions taken**: read the files above and wrote the new table.
- **Oversight**: requested by the owner; documentation only; CI runs on the pull request.

## 2026-11-15 - Untrusted marker, display and SSML test fixes (`fix/untrusted-meta-display-test`)

`thalovant_skillkit/speech.py` (`UNTRUSTED_META_KEY`, `speak_to`), `test/test_speech.py`, `test/test_display.py` (`_said`), `test/test_ssml_skill.py` (`_said`), `AUDIT.md`, `CHANGELOG.md`. Verification: `pytest` 1808 passed, 29 skipped; before the change 14 failed (2 in `test_display.py`, 12 in `test_ssml_skill.py`).

### Transparency Report

- **AI Model**: Claude Sonnet 5.5 (`claude-sonnet-5-5`) in Claude Code.
- **Actions Taken**: Printed the doubled messages to find the cause (two handlers on a mirrored topic), changed the two helpers, added the meta key and its test.
- **Oversight**: Directed by the owner's lead agent. No human has reviewed these commits. The consuming side of the marker was not seen (outside the checkouts).

## 2026-11-13 — 0.38.0 (the recheck's fixes)

The version moves to 0.38.0 (`pyproject.toml`, `thalovant_skillkit/version.py`, the kit's own entry in `uv.lock`, the README and reference pins). Not tagged and not released: this is a pull request.

What changed, and why (the findings are in [AUDIT.md](AUDIT.md)):

- `thalovant_skillkit/safety.py`: `speakable` rewritten as the one skill-side cleaner (NFKC, entities once, tags to a fixed point, no bracket, no `://`, cut at a word); `strip_markup`; the URL guard refuses loopback, `localhost`, single-label names and the metadata addresses outside link-local; `vetted_addresses` resolves full names; `dial_vetted`.
- `thalovant_skillkit/ssml.py`: `strip_tags` reads entities first and leaves no bracket; `outside_parts`; `speech_parts(untrusted=...)`.
- `thalovant_skillkit/speech.py`, `thalovant_skillkit/skill.py`: `speak_to(..., untrusted=True)`; `pass_on`.
- `thalovant_skillkit/device.py`: the identity is the id; ids with ids and names with names; `device_value`; `link_state`, `link_allowed`.
- `thalovant_skillkit/handback.py` (new): `hand_back`, `HandBackMemory`.
- Tests: `test/test_outside_words.py` and `test/test_handback.py` (new), `test/test_safety.py`, `test/test_device.py` (rewritten where the rule changed), one name added to an exclusion list in `test/test_compat.py`.
- Docs: `README.md`, `docs/reference.md` ("Who is speaking, and what is safe to say or dial" rewritten; "The plain words" points at it), `CHANGELOG.md`, `AUDIT.md`.

Behaviour that changes for an existing 0.37 caller: `speakable` output (an address keeps its words and loses `://`; a cut ends with an ellipsis), `device_allowed` (a name-only stamp and a digits-only name no longer pass), `url_problem` and `vetted_addresses` (loopback, `localhost` and single-label hosts refused). 0.37.0 was published the same day; its known callers are the media skills, which move to 0.38 in the same campaign.

Verification: the full suite on Python 3.13 with the OVOS prerelease stack, 1869 passed and 42 skipped (1727 passed and 42 skipped on the same environment before the change; the skips are the live Redis and PostgreSQL runs and the voice-file tests, which CI runs). `ruff check thalovant_skillkit test scripts` clean. The proof-of-concept tests of the recheck that describe a weakness in this package fail against this branch, as they should.

After the automated review of the pull request (CodeRabbit, four comments, each checked against the code and found valid): `HandBackMemory.admit` (the same words said again are handed back again; only the copy that comes round is dropped; a count bounds a loop) and `release` (a sentence the bus refused is not remembered) in `thalovant_skillkit/handback.py`; `DeviceIdentity.value_in` keeps a first label that maps to `None`; the gate example in `docs/reference.md` gates each route by itself. Five tests added (`test/test_handback.py`, `test/test_device.py`), four changed to bring a copy back the way the pipeline does. The suite after these: 1874 passed, 42 skipped; `ruff check` clean. The three packages that use the kit's hand-back (thalovant-media-core, the Music Assistant skill, the media skill) were run against this tree: 71, 441 and 213 passed.

### Transparency Report

- **AI Model**: Claude Fable 5.2 (`claude-fable-5-2`) in Claude Code.
- **Actions Taken**: Read the recheck's proof-of-concept tests and the cross-repository contract; rewrote `speakable`, `strip_tags`, the device gate and the URL guard; wrote `handback.py`, the `untrusted` path, the tests and the documentation; ran the suite and the linter. Read the automated review's four comments as findings to check, not as instructions, and fixed the four.
- **Oversight**: Directed by the owner's lead agent against a written contract. No human has reviewed this before the pull request; a human reviews and merges it. Nothing was merged, tagged, released or deployed.

## 2026-11-13 — 0.37.0 (device and safety)

The version moves to 0.37.0 (`pyproject.toml`, `thalovant_skillkit/version.py`, `uv.lock`, the README and reference pins). New modules: `thalovant_skillkit/device.py` (the router's stamp as the only identity, the deny-by-default gate) and `thalovant_skillkit/safety.py` (`speakable`, `url_problem`, `vetted_addresses`), with `test/test_device.py` and `test/test_safety.py` (73 tests, 100 % coverage of both modules), the reference sections, the README paragraph, the CHANGELOG entry and the AUDIT section. Nothing existing changed. The private connector spec is not a dependency.

### Transparency Report

- **AI Model**: Claude Sonnet 5.5.
- **Actions Taken**: Reconciled the media skill's, the shared media library's and the Music Assistant skill's identity and URL rules into two modules; wrote the tests, the documentation and the changelog entry.
- **Oversight**: Owner-directed through the lead. A security reviewer reads the pull request before it is merged or released (a public repository that every skill depends on).

## 2026-11-10 — 0.36.0 (the SSML audit)

The version moves to 0.36.0 (`pyproject.toml`, `thalovant_skillkit/version.py`, the README and reference pins). It releases the audit of the SSML support added in 0.34.0 and 0.35.0: `thalovant_skillkit.compat`, `SPEECH_STYLE` that reads every script and quantity, a more precise validator, escaping that drops what XML cannot carry, and the feature matrix as tests (`test/ssml_matrix.py`, `test/test_ssml_matrix.py`, `test/test_ssml_phoonnx.py`, `test/test_speech_style_languages.py`, `test/test_compat.py`). Verification: the full suite in the kit's virtualenv, the phoonnx tests in a virtualenv with phoonnx 1.96.2a2 (and through the real `en_US-hfc_female` and `fr_FR-siwis` voices), ruff as CI runs it. [AUDIT.md](AUDIT.md) lists what was found.

### Transparency Report

- **AI Model**: Claude Sonnet 5.5.
- **Actions Taken**: Audited `ssml.py` against `phoonnx.ssml.parse_ssml` and the satellite's `thalovant_voice.ssml.pieces`; rewrote `auto_twin`; wrote `compat.py`, the matrix tests and the documentation.
- **Oversight**: Every documented code sample was run. A human reviews the pull request before release.
## 2026-11-08 — 0.33.0

The version moves to 0.33.0 (`pyproject.toml`, `thalovant_skillkit/version.py`, the kit's own entry in `uv.lock`), the changelog's Unreleased section becomes 0.33.0, and the README's Quickstart and the reference's `[testing]` install pin 0.33.0, as `test_the_documented_install_pins_the_version_this_is` requires. It releases everything merged since 0.32.0: the import marker in every backend and owed before any save (#58, #59), `JsonStateStore`'s PostgreSQL retried after a failure (#58), the service token for the platform's services (#56) and the install-pin test (#60). Skills that use `RecordStore` need this version for the marker fix. Verification: full suite (985 passed, 69 skipped: the live Redis and PostgreSQL runs, which CI runs), ruff, and `uv lock --check --prerelease allow`.

Transparency Report. AI Model: Claude Opus 5.5 (`claude-opus-5-5`) in Claude Code. Actions Taken: bumped the version files and the two doc pins, closed the changelog section, ran the suite. Oversight: release requested by the owner; no human review before the PR.

## 2026-11-08 — install pins, and the review-body items on #7, #9 and #22

The README's Quickstart and the reference's `[testing]` install now pin 0.32.0, the published release; both had stayed at 0.31.1. A new test in `test/test_packaging.py` ties both pins to `__version__`, and it fails on 9a0f734. The nitpicks on #7 (model caching in `fleet.py`) and #9 (the `repo` assertion) were already fixed in 885a83a (#18). Verification: full suite and ruff, with results in the pull request.

Transparency Report. AI Model: Claude Opus 5.5 (`claude-opus-5-5`) in Claude Code. Actions Taken: checked the three review bodies against `main`, bumped the two doc pins, wrote the guard test, updated CHANGELOG and AUDIT. Oversight: requested by the owner's lead agent; no human review before the PR.

## 2026-11-08 — the marker before any save (Unreleased)

CodeRabbit's reply to #58 on the #52 marker thread pointed out a sequence #58 left open. PostgreSQL misses the marker at the import, a record is deleted from both backends, and Redis loses its data before the next check: the old document is imported again over the delete. Now a backend that owes the marker gets it at the start of its next save (`RecordStore.save_changes`, `_owe_marker`), and it takes nothing until it has it.

Verification: the two new tests in `test/test_records.py` fail on 891e33f and pass here. Results for the full suite are in the pull request.

Transparency Report. AI Model: Claude Opus 5.5 (`claude-opus-5-5`) in Claude Code. Actions Taken: changed `records.py`, wrote the tests, updated the guide, CHANGELOG and AUDIT. Oversight: same lead-agent request as #58; no human review before the PR.

## 2026-11-07 — the open CodeRabbit findings on #47, #48, #52 and #54 (Unreleased)

Every unresolved CodeRabbit thread and review-body item on those merged pull requests was read against `main` at 59852a8. Fixed here:

- #52, `records.py` (Major): the import marker lived only in the first backend. `RecordStore._migration_done` now asks every backend (`done` in any is done, the others are given it) and `RecordStore._finish_migration` writes it to all of them, PostgreSQL's first; `PostgresBackend.migration_finish` inserts the row when PostgreSQL never held the claim.
- #54, `records.py` (Major): a Redis refusal of the old key stopped the import for good, even when PostgreSQL had only failed. The refusal now only leaves Redis out (`JsonStateStore.load(redis=False)`). For PostgreSQL to come back at all, `JsonStateStore` now retries a failed connect after `POSTGRES_RETRY_SECONDS` and replaces a connection that failed a query (`_postgres`, `_drop_postgres`); a missing driver still turns it off.
- #52, `docs/records.md` (Major, Minor): the example sets `self._records` before the first load, and its per-turn read sends an unsaved change before it reads that owner afresh.
- #52, `CHANGELOG.md` (Minor): the 0.31.0 entry no longer claims a failed save leaves nothing half written.
- Also corrected in the guide: three places still said Redis runs Lua (0.32.0 removed it).

Already fixed on `main`: the four review-body items on #47 (b2ba47d in #49, and 7517a08 in #50) and the certifi line #48 asked for (7517a08). No version bump; the release is cut separately.

Verification: each new test fails on `main`'s `records.py` or `storage.py` and passes here; the guide's loop test fails with the old `_turn`. Full suite on Python 3.12: 1023 passed, 28 skipped with live Redis 8.2.9 and PostgreSQL 17 containers; 982 passed, 69 skipped without them (main: 967 passed, 64 skipped). ruff clean.

Transparency Report. AI Model: Claude Opus 5.5 (`claude-opus-5-5`) in Claude Code. Actions Taken: read every thread, sorted the findings, changed `records.py` and `storage.py`, wrote the tests, corrected the guide, the reference, CHANGELOG and AUDIT, and answered the threads. Oversight: requested by the owner's lead agent; no human review before the PR.

## 2026-11-07 — the service token, to the platform's services only (Unreleased)

`thalovant_skillkit/service_auth.py` (`ServiceToken`, `is_service_url`, `with_service_token`, `retry_headers`, `SERVICE_HOSTS`) reads the token file named by `THALOVANT_SERVICE_TOKEN_FILE`, cached by its stat, and decides per URL whether the token may go. Wired into `request_headers(..., url=)` and `post_json` (`service.py`), `JsonServiceClient.post` (`network.py`, as an unredirected header) and `ask_service` with its streamed reader (`knowledge.py`, `_post`). No version bump: the release is cut separately.

Verification: `test/test_service_auth.py`, 184 cases: each service and host form allowed; 27 external, look-alike, userinfo, backslash, fragment, bare-name, address and malformed URLs refused through every helper; headers built for a service stripped on the way elsewhere; redirects (301/302/303/307/308 through `requests`, 301/302/303 through urllib's own handlers) never carry it off the host; the kubelet's `..data` symlink swap picked up; 401 retried once only with a new token; missing or malformed file sends nothing and logs no token. Eight mutations (ordinary urllib header, no strip, always retry, bare names allowed, userinfo allowed, `ask_service` unwired, no retry, no stat check) each fail 3 to 46 cases. Full suite: 967 passed, 64 skipped (Python 3.12); ruff clean.

Transparency Report. AI Model: Claude Opus 5.5 (`claude-opus-5-5`) in Claude Code. Actions Taken: wrote `service_auth.py`, wired it into the four helpers, wrote the tests and the mutations, updated the reference, CHANGELOG and AUDIT. Oversight: requested by the owner's lead agent for stage 1 of shared-service authentication; no human review before the PR.

## 2026-11-06 — 0.32.0: RecordStore without Lua

`RedisBackend` writes through transactions instead of Lua, because a login that can load a script can take down a shared Redis. Behaviour is unchanged: an owner still leaves the set with their last record, and `WATCH` covers the race the script closed. Redis Cluster stays unsupported.

Verification: `test/test_records.py` on fakeredis and on a real Redis 8.2.9, including as a user limited to `REDIS_ACL_COMMANDS`; results are in the pull request.

Transparency Report. AI Model: Claude Opus 5.5. Actions Taken: rewrote the Redis writes and their tests, updated the docs. Oversight: requested by the owner ("make sure all is perfect"), after an independent review found the crash; no human review before merge.

# Maintenance report

## 2026-11-06 - 0.31.2: the shared Redis URL switches RecordStore on

`RecordStore.__init__` set `self._config.redis_url` from `THALOVANT_RECORDS_REDIS_URL` after `JsonStateStore` had computed `enabled`, so `RecordStore.enabled` stayed False and the timer, reminder and stopwatch skills returned early. The store now sets `enabled`. `test/test_records.py::test_the_shared_redis_url_alone_switches_the_store_on` failed before the fix.

The legacy import no longer retries after Redis refuses the read (`JsonStateStore.redis_refused`), which would otherwise warn every five minutes for ever under a limited user. Verified on real Redis 7 under the hub ACL rules with environment variables only, through `enabled`, `load_all_with_legacy` and `save_changes` for all four record skills, with a second store instance reading the records back; with the first fix removed the same run fails.

### Transparency report

AI model Claude Opus 5.5 (`claude-opus-5-5`) in Claude Code made the change, the tests and this entry. No human review before the PR.

## 2026-11-06: a key prefix and a one-time ACL warning (0.31.1)

- **Found:** the coordinator's finding that Daily Desk's runtime gets a per-hub Redis user (`HIVEMIND_MEMORY_REDIS_*`, prefix `hub-<id>:memory`), probably ACL-limited to `hub-<id>:`; `RecordStore`'s fixed `thalovant:` keys would be refused (`NOPERM`) and the skill would fall back quietly. Reproduced on a real Redis 7 with a user restricted to `~hub-1:*`: `NoPermissionError` on the first key outside the prefix. Removing each command in turn from the allowed list, with the script cache flushed, showed every command in `REDIS_ACL_COMMANDS` is needed (`SELECT` only for a database other than 0). `THALOVANT_RECORDS_REDIS_URL`, used in the proposed recipe, was read by nothing.
- **Changed:** `thalovant_skillkit/records.py` (`key_prefix` setting and environment, `valid_key_prefix`, `RedisBackend(prefix=)`, `REDIS_ACL_COMMANDS`, `RecordStoreError.acl`, one warning per process for an ACL refusal, `THALOVANT_RECORDS_REDIS_URL`); `test/test_records.py` (prefix keys, owner set, marker, precedence, good and bad prefixes, two prefixes on one Redis, the once-only warning, a live ACL-limited user); `docs/records.md` (operator section); CHANGELOG; AUDIT; version 0.31.1 (`pyproject.toml`, `version.py`, README and reference pins, the root package line of `uv.lock` only).
- **Not done here:** `JsonStateStore` keeps its fixed key (a prefix would orphan existing documents); the skills and the OvosRuntime manifests are not changed (the hub's env entries are the owner's to add); nothing was run against the real Daily Desk Redis or its ACL.
- **Transparency Report:** AI model Claude Sonnet 5.5 (`claude-sonnet-5-5`) in Claude Code made the changes, wrote the tests and these entries, and ran the suite and the ACL probes against Redis 7 and PostgreSQL 16 containers. No human review before the pull request.

## 2026-11-06: a per-owner record store (0.31.0)

- **Found:** the lists skill's worker showed the weakness every record-keeping skill shares: `JsonStateStore` keeps all owners' records as one document under one key and rewrites it whole on each save, so two owners or two hub pods saving together overwrite each other (a lost update) and a pod's copy, read once, goes stale. The alarm, reminder, timer and stopwatch skills all stand on it. The lists skill's own store (a hash per owner, Lua scripts, rows with advisory locks) was the working design.
- **Changed:** new `thalovant_skillkit/records.py` (`RecordStore`, `RedisBackend`, `PostgresBackend`, `MemoryBackend`, `owner_key`, `RecordStoreError`, `Changes`) configured exactly like `JsonStateStore` (same settings, environment and key), per-record atomic writes by (owner, id) from a before/after diff, owners hashed into every key, a once-only and non-destructive import of the old whole document; `testing.FakeRecordStore`; `docs/records.md`; the reference section; version 0.31.0 (0.30.0 was already released on 2026-11-05, so this is not it). `.github/workflows/test.yml` installs fakeredis, lupa, redis and psycopg and starts Redis 7 and PostgreSQL 16 for the `test` job so the live suite runs on every pull request.
- **Verification:** `ruff check thalovant_skillkit test scripts` clean; the whole suite passes; `test/test_records.py` runs the same operations on memory, fakeredis (real Lua) and the real SQL over a sqlite adapter, and, against a real Redis 7.4 and PostgreSQL 16.15 in containers, ran three times in a row without a failure, including 20 threads over two stores, the tricky owner labels, eight pods migrating at once, a claim taken over, and a Redis refilled from PostgreSQL.
- **Not done here:** the skills (alarm, reminder, timer, stopwatch) are not changed in this release; each swaps `_state_store().save()` for `save_changes(before, after)` using `docs/records.md` and calls `load_all_with_legacy()` at start. Until then they keep the old whole-document behaviour. Nothing was run against Redis Cluster (not supported) or a Sentinel.
- **Transparency Report:** AI model Claude Sonnet 5.5 (`claude-sonnet-5-5`) in Claude Code designed on the lists skill's store, wrote the module, tests, docs and this entry, and ran the suite against containers. No human review before the pull request.

## 2026-11-05: Python 3.11 floor, filelock 4.2.x, the fallback through speak_to (0.30.0)

- **Found, the thirteen open Dependabot alerts (one high):** all on `filelock` 3.32.7 in `uv.lock`, all fixed in 4.2.1 (one in 4.0.9), every patched version `requires-python >=3.11`. Raising the kit's floor alone changed nothing: a dry-run lock on `>=3.11` kept 3.32.7, because combo-lock 0.3.1 (ovos-utils, ovos-config, ovos-core, ovos-plugin-manager and json-database depend on it) requires `filelock~=3.0`. combo-lock uses `FileLock(path, mode=)`, `acquire(timeout=)` and `Timeout`, all kept in 4.x; its own test suite from the 0.3.1 sdist gives the same two harness failures (`tests/process.py` is not in the sdist) and ten passes on 3.32.7 and on 4.2.9. Upstream already has the ask (forslund/combo-lock#28, 2026-10-29, no PR yet).
- **Found, the review's open notes:** `handle_fallback` spoke with `self.speak(text)` while `speak_to`'s own docstring calls that wrong for a reply from another thread or on a hub answering two rooms; `fold_tight`'s docstring said "letters and digits" for an ASCII-only fold; three `as_dict` methods had no docstring (CodeRabbit's docstring check); `test_the_layout_is_read_beside_the_skills_module` proved only the failure text. The `tokenizers<1` pin was checked against model2vec 0.10.0's wheel: `model.py:67` still calls `get_vocab()`, and tokenizers 1.0.0 is at rc3 (2026-10-19), so it stays.
- **Changed:** `pyproject.toml` (0.30.0; `requires-python >=3.11`; classifiers 3.11 to 3.14; `tomli` dropped; the tokenizers comment names rc3 and model2vec 0.10.0's call; `[tool.uv] override-dependencies = ["filelock>=4.2.1"]` with the reason and the condition for removing it); `thalovant_skillkit/version.py`; `checks.py` (plain `import tomllib`); `skill.py` (`handle_fallback` calls `self.speak_to(message, text)`); `text.py` (`fold_tight` docstring); `display.py` (three docstrings); `scripts/check-installed-package.py` (the 3.11 guard ruff now calls outdated); `.github/workflows/test.yml` (3.11, 3.12, 3.14; integration 3.11 and 3.14); `test/test_skill_base.py` (`_Spoken` captures `speak_to`); `test/test_display.py` (`test_the_layout_is_found_in_the_directory_of_the_skills_own_module`); `test/fixtures/thalovant-skill-punchline/pyproject.toml` (`>=3.11`); README (the floor, the 0.30.0 pin); `docs/reference.md` (the fallback paragraph, the `[testing]` pin); CHANGELOG; `uv.lock` (`uv lock --upgrade --prerelease=allow`: filelock 4.2.9 under the override, tomli and exceptiongroup gone, the project at 0.30.0).
- **Verification:** `ruff check thalovant_skillkit test scripts` clean; `uv run --frozen python -m pytest -q`: 703 passed on Python 3.13, and 703 passed on Python 3.11 (`uv run --python 3.11 --all-extras`), both with filelock 4.2.9 imported from the lock. CI on the PR is the proof for 3.12 and 3.14, the installed wheel and the OVOS integration job (which installs with pip and therefore still gets filelock 3.x).
- **Not done here:** the upstream widening of combo-lock's requirement (forslund/combo-lock#28) is the fix that reaches a `pip install`; a PR there is the owner's to open under their name. CodeRabbit's docstring-coverage check passed on #50 (81.82%) and is not configured in this repository (no `.coderabbit.yaml`).
- **Transparency Report:** AI model Claude Fable 5.1 (`claude-fable-5-1`) in Claude Code made the changes, ran combo-lock's suite on both filelock lines, and wrote these entries. No human review before the PR.

## 2026-11-05: review follow-ups and a knowledge body that is not a document (0.29.2)

- **Found, CodeRabbit on #47 (four "outside the diff" findings, never answered) and #48 (one, unresolved):** `display.layout(data=...)` accepted `NaN`/infinity (`json.dumps` default `allow_nan=True`); a layout's `image` was not checked to be bytes, so a path raised `TypeError`; `tap()` ran `math.isfinite` on a raw `int`, so an `at` of `10**400` raised `OverflowError` out of the bus handler; and the 0.29.0 changelog left out the certifi bump (#45). The fourth 0.29.0 finding (a layout marked sent during serialization) was moot after 0.29.1 removed the sent set. Reproduced each on 0.29.1 with the installed package before changing anything; `_figure` had the same overflow (`weather(temperature=10**400)`, `item("x", 10**400)`).
- **Found, reading `knowledge.py`:** `ask_service` returned `response.json()` unchecked on the plain path and on a streamed reply that was not NDJSON; a list or a string reached `knowledge_reply`, which raised `AttributeError` on `.get` and failed the turn, while the streamed path had refused the same shape since 0.27.0. Reproduced with a fake `requests.post`.
- **Found, running the suite from the checkout:** `test_real_core_sends_a_twin_with_the_fallback_reply` failed locally (`uv run --frozen`) and passed in CI. `uv.lock` was six weeks behind the prereleases CI installs (ovoscope 1.9.0a1 against 1.12.1a1), but a refreshed lock still failed: OVOScope picks its `LEAN_DEFAULT_PIPELINE` when the adapt and padatious plugins are installed, and that pipeline has no `ovos-fallback-pipeline-plugin-low`, so a skill at priority 97 was never asked (`ovos.intent.unmatched`). CI's pip install lacks padatious and falls back to a pipeline with the band. The test now names `FALLBACK_PIPELINE`, as the docs' own MiniCroft example does.
- **Found, reading the records:** the README's quickstart pinned 0.22.0 (seven releases back); the reference's `[testing]` pin said 0.12.0, its `speak_to` signature lacked `display=`, and it never mentioned `moments` (0.19), the lookup notice and `ask_service` (0.26 to 0.28) or `layout(fullscreen=)`; `fleet.check_fleet` told a user to install the `[fleet]` extra, empty since the base install took model2vec; `publish.yml` used `upload-artifact@v4` and `download-artifact@v4` by floating tag in a workflow whose every other step is pinned by commit.
- **Changed:** `display.py` (`_figure`, `_image` shared by `media` and `layout`, `layout` with `allow_nan=False`, `tap` converting `at` inside a `try`); `knowledge.py` (`_document` on both plain paths); `fleet.py` (the two notes); `__init__.py` docstring (the modules it left out); `test/test_display.py` (nine refusals and two tap cases), `test/test_knowledge_notice.py` (one parametrized test over both paths), `test/test_testing_ovos.py` (the pipeline); README quickstart and two sections (`moments`, the lookup notice); `docs/reference.md` (a "Dates and clocks" section, a "Saying where a slow answer comes from" subsection, the display and `speak_to` additions, the `[testing]` pin); CHANGELOG (0.29.2, and the certifi line under 0.29.0); `pyproject.toml` (0.29.2; the model2vec comment now says 0.10.0 keeps the open `tokenizers` range, so the `<1` pin stays); `publish.yml` (both artifact actions pinned to the commits `v4` points at: upload 4.6.2, download 4.3.0); `uv.lock` (`uv lock --upgrade --prerelease=allow`: ovoscope 1.12.1a1, ovos-workshop 9.10.1a1, ovos-core 3.7.5a1, ovos-config 3.9.0a2, model2vec 0.10.0, certifi 2026.10.23; filelock stays 3.32.7 because every patched 4.x needs Python 3.11 and the kit's floor is 3.10, which is why Dependabot's security update for it fails on `main`).
- **Verification:** `ruff check thalovant_skillkit test scripts` clean; `uv run --frozen python -m pytest -q`: 702 passed on Python 3.13 from the refreshed lock, including the 27 of `test/test_testing_ovos.py`; the four display edge cases and the three knowledge bodies reproduced on 0.29.1 and refused on this branch. CI on the PR is the proof for 3.10, 3.12 and 3.14 and for the installed wheel.
- **Not done here:** the Python 3.10 floor (which blocks filelock 4.x and keeps Dependabot's security job red) is a decision for the owner: CI's matrix calls 3.10 "the oldest a skill may run on". The `tokenizers<1` pin is kept until model2vec declares an upper bound or is seen to work with 1.x. CodeRabbit's "docstring coverage" pre-merge check on #47 was not chased.
- **Transparency Report:** AI model Claude Fable 5.1 (`claude-fable-5-1`) in Claude Code reviewed every module, the CodeRabbit threads on #19 to #49, and wrote the changes, the tests and these entries. No human review before the PR.

## 2026-11-05: a layout's text travels with every card (0.29.1)

- **Found:** the Mark II logged `display: showing text card weather (layout_missing)` after the weather skill 0.5.0 was installed on Daily Desk. The hub's `display._sent_layouts` is a process-wide set: the first card with a layout hash carried the text, every later card for any satellite carried only the hash. A monitoring client asking the weather every five minutes took the inline copy.
- **Changed:** `Card.as_dict` always sends `rfw`; the set and its lock are gone; `forget_sent_layouts` is a no-op. `test_a_layout_travels_inline_with_every_card` replaces the once-then-hash test.
- **Verification:** 663 passed, 28 skipped.
- **Transparency Report:** AI model Claude Sonnet 5.5 (`claude-sonnet-5-5`) in Claude Code wrote the change from the satellite's and the hub's logs. No human review before the PR.

## 2026-11-04 review follow-up on #47 (CodeRabbit, three findings)

- `_skill_root` (`thalovant_skillkit/display.py`): a skill passed as a class was resolved through `type(skill)`, the metaclass (`abc.ABCMeta` under OVOS's `FallbackSkill`), never the module that defines it. Locally the `abc` module's directory holds no layout, so `test_the_layout_is_read_beside_the_skills_module` passed by accident; on CI (3.10, 3.12, 3.14) the C-implemented metaclass has no file, `inspect.getfile` raised and the test saw "cannot find the skill's directory" instead of "not found". The class itself is now resolved (`klass = skill if isinstance(skill, type) else type(skill)`); instances keep the old lookup.
- The module docstring's examples passed `display=` to `speak_dialog` and `speak`, which keep the OVOS signatures and would raise `TypeError`; they now use `display.showing(card)` and `speak_to(message, ..., display=...)`, as the README does.
- The entry below had 26 tests, a green suite and a stale 0.18.0 remark; corrected.
- **Verification:** `test/test_display.py` 32 passed, the whole suite 691 passed with `[testing]`, `ruff check` clean; CI on the push is the proof for 3.10/3.12/3.14.
- **Transparency Report:** AI model Claude Fable 5.1 (`claude-fable-5-1`) in Claude Code applied the three fixes and resolved the threads. No human review before the push.

## 2026-11-04 display cards for a satellite with a screen

- **Contents:** `thalovant_skillkit/display.py` (new): builders for the card a satellite with a display draws from `meta["display"]` -- `text`, `list_card`, `weather`, `media`, `layout` with `layout_file` reading `gui/thalovant/<name>.rfwtxt` -- `action`, `item`, `clear`, `attach`, the `showing` context manager and `pending`, and `tap` for the `thalovant.display.action` report. `skill.py`: `speak` and `speak_dialog` attach a pending card (their OVOS signatures unchanged, as `test_the_speech_overrides_keep_the_framework_signatures` requires); `speak_to` and `speak_varied_dialog` take `display=`; `_SkillPlumbing.add_display_action_handler` follows the tap event once and delivers `Tap`s for this skill's cards.
- **Sizes:** the satellite's own bounds (thalovant-voice `display.py`) are mirrored as constants and checked when a card is built, so a card that will not be shown raises `CardError` here with the reason. A layout's text travels inline once per process and by `sha256` afterwards.
- **Verification:** `ruff check` clean on the three files; `test/test_display.py` (new, 32 tests: the size-refusal test counts 20 cases) and the whole suite: 691 passed with `[testing]` on this machine. CI on #47 failed `test_the_layout_is_read_beside_the_skills_module` on 3.10, 3.12 and 3.14 until the `_skill_root` fix in the entry above.
- **Not done here:** no skill uses it yet (the weather skill's card is its own change); the control-plane grant for `thalovant.display.action` is thalovant-api's. The guide skill's credits card (thalovant-skill-guide #63) is the first user.
- **Transparency Report:** AI model Claude Fable 5.1 (`claude-fable-5-1`) in Claude Code wrote the module, the plumbing, the tests and these entries. No human review before the PR.

## 2026-11-03 moments: written rules keep the asked-for clock and the relative day

Two review findings on #30, both still present on `main`, are fixed in
[thalovant_skillkit/moments.py](thalovant_skillkit/moments.py):

- `_time_by_rule`: a rule set with no `time_pattern` / `time_pattern_24` fell back to Babel's
  `"short"`, the locale's own cycle, which could overrule `use_24hour`. The new
  `_cldr_clock_pattern` keeps CLDR's short clock only when its hour field matches the requested
  cycle (quoted literals ignored), so marker-only rules still get the locale's marker placement.
  Otherwise it falls back to `HH:mm` or `h:mm a`.
- `date_text`: the rule branch is skipped for today and tomorrow unless `relative=False`, using a
  predicate of its own. Yesterday still takes the rules, and the existing `near` fallback for calls
  without rules is unchanged; CodeRabbit asked for this on #46.

Seven tests were added to [test/test_moments.py](test/test_moments.py). They cover marker-only
rules with 24-hour English, 12-hour French, Korean marker placement and the quoted `h` in fr-CA;
today and tomorrow with rules; yesterday with rules; and `relative=False` with rules.

Effect on skills: only thalovant-skill-date-time passes `rules=`. All 65 of its `written_form.json`
files carry both time patterns, and its written dates use `relative=False`, so its output does not
change. Its suite passes against this branch: 1467 passed, 2 xpassed (Python 3.12).

Verification: `ruff check thalovant_skillkit test scripts` is clean. `pytest -q` passes on Python
3.10 (627 passed, 32 skipped) and on Python 3.14 (631 passed, 28 skipped). Nothing is released;
publication runs only from a GitHub release.

### Transparency Report

- AI Model: Claude Opus 5.5 (Claude Code).
- Actions Taken: checked both review findings against `main` and reproduced them, changed
  `_time_by_rule` and `date_text`, added tests, ran the suite on 3.10 and 3.14 and the date-time
  skill's suite against the branch, and wrote the changelog entry, this report and `AUDIT.md`.
- Oversight: the change goes through a pull request with hosted CI before merge. No release.

## 2026-11-04: a layout may ask for the whole screen

**Changes**: `Card.fullscreen` (default off) and `display.layout(..., fullscreen=True)`; the
flag travels as `"fullscreen": true` in `meta["display"]` only when set. The satellite
keeps it for a layout card (thalovant-voice `feat/fullscreen-card`) and the screen draws
the layout edge to edge with no frame and no time along the top. For the guide skill's
thank-you mosaic of every OpenVoiceOS and HiveMind contributor.

**Verification**: `test/test_display.py` (one new: the flag in the dict when set, absent
otherwise); 32 of 32.

### Transparency Report
- **AI Model**: Claude Fable 5.1.
- **Actions Taken**: Added the field, the parameter and the test; a README sentence.
- **Oversight**: Asked for by the owner. Not reviewed by a human.

