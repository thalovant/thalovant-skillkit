# Suggestions

## Exercise handback against a live core before release

Problem: an emitted-message unit test does not prove that the actual core consumed the replay. The strict-core regression now checks delivery, but a deployed bus can add protocol translation or filtering.

Next step: validate a denied generic music request followed by the News reply on the intended runtime, then repeat a valid music request to verify its route remains intact. Keep the shared library change scoped to that runtime until verified. Expected impact: catches compatibility failures without changing global intent priority. See [handback.py](thalovant_skillkit/handback.py) and [test_handback.py](test/test_handback.py).

## Visual cards on a satellite (2026-12-02)

- **Problem:** the visual cards (`display.chart` and the rest) are drawn by the web Board; a Mark II shows only the caption, since the fallback layout is minimal and no screen layout exists.
- **Proposal:** ship `chart.rfwtxt`, `stat.rfwtxt` and the others in thalovant-screen's widget library and let `display.chart(...)` default to them.
- **Impact:** the same card on the wall screen and in the browser.

## Move skills onto `answers` and review the kit lines (2026-12-07)

- **Problem:** Pop Quiz and Twenty Questions still parse with their own copies of the words, and `ask` lines exist in English and French only.
- **Proposal:** replace the skills' parsers with `answers.choice_index` and `reply_kind` (compare answer by answer first), and have `take_your_time`, `lapse` and `didnt_catch` written for more languages by the same review the skills' locales get.
- **Impact:** one vocabulary to correct, and patience in every language.

## Move the three skills onto `connector` (2026-12-24)

- **Problem:** the client for the hub's home router still exists in three places besides the kit: the media library the Media and Music Assistant skills share, the Home skill, and the Sonos skill. Their waits differ (1.0 s and 3.0 s for `routed`, 1.0 s and 1.5 s of margin), only one caps its waits, and none requires the request id in the router's stamp.
- **Proposal:** once the runtime images carry 0.46.0, switch each to `connector.ConnectorLink` in its own pull request, and its tests to `testing.FakeRouter`. What changes for each: a router error is `Outcome.kind == "hub_error"` and no longer an `answer`; the `routed` wait becomes 3.0 s and the margin 1.5 s; a fifth concurrent request is `busy`; a closed link answers `closed`, not `timeout`. The media library keeps its route choice and its checks against the connectors' verb sets (`validate=`).
- **Impact:** one set of numbers and one isolation rule to maintain, in place of four.

## Shared lines for the errors of a home bridge (2026-12-24)

- **Problem:** the Media and Music Assistant skills ship the same six sentences, file for file in 65 locales (390 files each, compared on 2026-12-24), for four of the router's errors (`agent_unavailable`, `busy`, `unsupported`, `timeout`), for a hub out of reach and for a lost link; the Sonos skill has the same English ones. They are not in the kit: the sentences for `not_linked`, `not_available` and `invalid_request` name each skill's own service, and the four shared ones say "your Thalovant home bridge", which is wrong for `home_assistant`, whose link is Home Assistant's integration.
- **Proposal:** ship those six as `shared_dialog/<lang>/dialog/connector.bridge.*.dialog` behind a `connector.bridge_line(code, lang)` that returns None where a language has no line, imported by a script from the skills (as `answer_words/` was), never written or translated here. Lines marked as untranslated placeholders in the skills are left out.
- **Impact:** 390 dialog files leave each of the two skills, and a new bridge skill says these six in every one of those languages on its first day.

## Reminders in a skill's tests on a bus that delivers in the emitting thread (2026-12-25)

- **Problem:** on `testing.DeliveringBus`, and on any bus that calls handlers inside `emit`, `ask.Asker.heard` runs for an utterance after the handler that utterance led to has returned. A question asked from that handler is silenced, so a skill's end-to-end test sees no reminder from its second question on. A hub is not affected (see [AUDIT.md](AUDIT.md), questions and answers). CodeRabbit asked on #91 to leave the triggering utterance out.
- **Proposal:** decide whether `heard` may let one utterance pass when its words are the ones of the message the question was asked for and it comes before the question could have been said. It changes "anything heard ends the reminders" for somebody who repeats the same sentence during the question, which is why it was not done in 0.46.1. The other way is a test double that calls `heard` first.
- **Impact:** skills could test their reminders end to end; nothing changes on a hub.

## Hindi and Bengali unit words, read with their vowel signs (2026-12-25)

- **Problem:** the cleaner compares unit words in a view of the text that drops every mark, so the Hindi "से" is taken for the unit "सौ" (`_is_a_unit` in [_outside.py](thalovant_skillkit/_outside.py)). "> 5 से 10 तक" is said "5 से से अधिक 10 तक": the words land after "से" and not after the number. Seen while settling the review threads of #81 and #82; older than 0.46.1.
- **Proposal:** compare the unit words of the languages in `_comparisons.AFTER` against the text as written (after NFC), not against the view, and keep the view for finding the number. It needs the unit lists of `_comparisons.py` checked by a reader of Hindi and Bengali first, since some may rely on the loose match today.
- **Impact:** the words stand at the number in Hindi and Bengali ranges. No change for the other languages.

## Which sign speaks when two stand before one number (2026-12-25)

- **Problem:** "≤ ≥ 5" stays as written in the languages that put the words after the value (Korean, Hindi, Bengali, Basque), while "≤ > 5" says the second sign ("≤ 5 초과"), because `<` and `>` are read in an earlier pass than `≤` and `≥`. Both are documented in [docs/reference.md](docs/reference.md) under "Comparison words" and pinned by `test_a_sign_never_reaches_a_number_past_another_sign`. A voice still reads a bare "≤" its own way. CodeRabbit asked on #81 for the nearest sign to be said.
- **Proposal:** let the sign next to the number speak and leave the other as written, in one pass for the four signs. `_already_compared` (0.46.1) already keeps a second set of words from being added, so the change is in `_say_signs` only. Ask a reader of Korean whether "≤ 5 이상" is better heard than "≤ ≥ 5" before changing it.
- **Impact:** one rule for the four signs. Text with two signs before a number is rare in what the skills read.

## A session of its own for a request the bus holds (2026-12-29)

- **Problem:** since 0.46.3 a request carries its own copy of the arguments, but its context is still the utterance's, copied one level deep (`ConnectorLink._request` in [connector.py](thalovant_skillkit/connector.py)). The `session` dictionary is the same object in the utterance and in a request the bus holds, so a change to the utterance's session meanwhile reaches the request. No skill is known to change a session between two requests; found while trying a review finding on #99.
- **Proposal:** copy the context deep where the request is built, as the payload is. Measure first what a session holds on a hub: it can be large, and the copy is made for every request.
- **Impact:** a held request would carry the session of the moment it was asked. No change for a request the bus sends at once.
