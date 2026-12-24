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
