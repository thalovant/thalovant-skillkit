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
