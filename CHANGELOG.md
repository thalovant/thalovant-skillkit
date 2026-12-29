# Changelog

## 0.46.3 (2026-12-29)

Two findings CodeRabbit wrote in the summaries of its reviews of #99 and #104, where no thread held them. Both were tried on `main` at 0.46.2 first, and both held. Nothing is removed or renamed.

### Fixed

- **A request the bus held went out with whatever the caller had put in its dictionaries since.** `ConnectorLink.ask` copied the outer `args` only, and `ask_home` sent the `action` it was given. A bus that holds a send (a client whose connection dropped) sends it later, after the skill was told `unrouted` or `closed`. A skill that filled the same dictionary again meanwhile changed the room, the title or the Home Assistant action of the earlier request, under its request id. The link now copies the whole payload when it builds the request.
  - Arguments that cannot be copied (a lock, a socket) raise `ValueError` and nothing is sent. Before, the bus failed on them later.
  - Who is affected: a skill that builds its arguments in a dictionary it keeps and changes between two requests, on a bus that held the first one. A skill that builds new arguments for each request, as `thalovant-skill-sonos` does, sent the right thing before too.
- **A cut left part of a Korean figure whose digits came after the cut.** "가격삼십만5000원" (305,000 won written against "가격") with a limit of 5 gave "가격삼십…", thirty; with a limit of 4, "가격삼…", three. 0.46.2 took number words written against a Korean word for a figure only when a decimal digit stood before the cut. `speakable` now follows the number words past the cut, for at most 32 characters, and leaves the figure out when digits follow: "가격…".
  - What it costs: a word that ends in syllables that are also number words, written against digits with no space, is cut at the first of them at every limit. "우리 회사만이5000원 냈다" with a limit of 6 or 7 gives "우리 회…" (0.46.2: "우리 회사…", "우리 회사만…"), as it already did with a limit of 9 and more.
  - Not covered, as before: a figure in number words alone, written against a Korean word with no space ("가격삼십만원"), is taken for part of that word.
  - Who is affected: a caller of `speakable`, `ssml.strip_tags`, `clean_data` or `dialog_safe` whose Korean text is longer than its limit and is cut inside such a figure. `speakable_long` already left such a word out whole.

## 0.46.2 (2026-12-25)

Five remarks CodeRabbit made on the last change of 0.46.1 (#102), which it read only after the release. Nothing is removed or renamed.

### Fixed

- **A figure in Korean number words: what is written before it decides, not how long it is.** 0.46.1 left a cut figure out, and took one number syllable at the end of a word for that word's.
  - Number words written against a Korean word are that word's, however many: "우리 회사만이 답입니다" with a limit of 7 gave "우리 회…" in 0.46.1 (the "사만" of "회사만" read as 40,000); it is "우리 회사만…" again.
  - After a mark they are a figure: "(삼십만원)" cut after "삼" gave "(삼…" from `speakable_long`, three for 300,000; it gives "(…".
  - After Latin letters they are a figure, and the letters stay: "VIP삼십만원" cut after "삼" gave "…" from `speakable` in 0.46.1, the "VIP" gone with the figure; it gives "VIP…", from `speakable_long` too. A Latin letter with a mark is a Latin letter ("Café삼십만원" gives "Café…"). So is a fullwidth one ("ＶＩＰ삼십만원" gives "ＶＩＰ…").
  - With a decimal digit in it the run is a figure wherever it is written ("회사5만삼천원").
  - Not covered, as before: a figure in number words alone, written against a Korean word with no space ("가격삼십만원"), is taken for part of that word.
  - Who is affected: a caller of `speakable`, `ssml.strip_tags`, `speakable_long`, `clean_data` or `dialog_safe` whose Korean text is longer than its limit and is cut at one of these places.
- **Korean comparison words are known with "도", "만" and "입니다" after them.** "≥ 5 이상도 가능" was said "5 이상 이상도 가능" in 0.46.1, which knew the words only alone or before a particle of a quantity. The sign stays, as it did in 0.46.0. Also "이어야", "이라면", "이라도", "이나", and up to three such endings one against the other ("이상에서도", "이상입니다만").
- **`outside_text.speakable_long` cuts a word with a core loaded before 0.46.1.** After an update in place, the core (`_outside`) of the older kit can still be loaded while `outside_text` is read anew. 0.46.1 called a function that core does not have, so `speakable_long("supercalifragilistic", 10)` raised `AttributeError` in that state. The check for a Korean figure is now skipped when the loaded core lacks it, and with the core of 0.46.1 its own check is used (`korean_figure_cut`). Who is affected: a process that updated the kit from before 0.46.1 without a restart and cuts a long word.

## 0.46.1 (2026-12-25)

Fixes from a sweep of the 22 CodeRabbit threads still open on merged pull requests (#85, #89, #91, #95, #98). Fifteen were already fixed, by #86, by #92 (0.43.1) and by #95 (0.45.0); the seven others are below. Nothing is removed or renamed, and no signature, default or wait changes.

A second sweep took the 24 threads still open on #81 and #82, all about the cleaner for outside text (`safety.speakable`, `safety.strip_markup`, `ssml.strip_tags`). Eleven were already fixed, one is a decision that stands ("≤ ≥ 5" stays as written where the words follow the value), and twelve are below under "The cleaner for outside text": seven in the cleaner, three in the documentation, two in the tests.

A third took the seven left on #99, #75, #65 and #64: six are fixed below (the two on `connector` and `ask.Asker` from #99, the phoonnx test helper, the three CodeQL alerts on one character range) and one was already fixed (the replay topic of `handback`, by #75 itself). CodeRabbit then read the second sweep itself (#101) and found three more in the cleaner, fixed in the same two entries of the list below ("≥ 5    이상", "≥ 5 이상치", "가격 삼십만원").

### Changed for existing callers

- **The cleaner for outside text says eight things differently.** Who is affected: any caller of `speakable`, `strip_markup`, `ssml.strip_tags`, `speak_to(untrusted=True)` and the `outside_text` helpers, for the texts below only. Nothing that was removed before is kept, except the two cases marked so. Found by CodeRabbit on #81 and #82.
  - **A comparison stays on its line.** "Score >" above "60 people attended." was said as "Score greater than 60 people attended."; it is "Score 60 people attended." A number on the next line is not next to the sign, and neither is what a number before the sign would be compared with ("5 >" above "x"). A line break before the sign still parts nothing. `speakable` and `strip_tags` return one line, so a "≤" or "≥" that ended a line stands beside the next line's number in what comes out and is still said; `strip_markup`, which keeps the lines, now leaves it as written.
  - **Where the words follow the value (Korean, Hindi, Bengali, Basque), they follow a quantity that closes after its unit.** "> (60 mg)" was "(60 mg 초과)"; it is "(60 mg) 초과". "> (60)" and "> (60) mg" are as before.
  - **In those languages a "≤" or "≥" no longer reaches a number past an angle bracket.** "≤ > 5" was "5 이하 초과", two comparisons of one number, because the bracket was said first and the first sign then stood beside the number. It is "≤ 5 초과", and stays so however often it is cleaned, also when a cut ends inside the words. A "≤" or "≥" is left as written wherever one of the language's comparison phrases already follows its value, so a text written "≥ 5 이상" now keeps its sign. The words are found past any number of spaces on the value's line ("≥ 5    이상"), and only whole, or with a Korean particle against them: the beginning of a longer word is none, so "≥ 5 이상치" (an outlier) is "5 이상 이상치".
  - **A `://` hidden behind a mark or an invisible character loses its own colon and two slashes, and nothing else.** It took every colon and slash of the text with it: "AC/DC at 10:30; https:" + U+034F + "//example.com" came back as "AC DC at 10 30; …". Kept that was removed before: the other colons and slashes of such a text, among them the slash of the address's own path, as in an address written plainly ("https example.com/a").
  - **A figure written wholly in Chinese numerals is not cut in two.** "价格 一万五千元" with a limit of 6 gave "价格 一万…", ten thousand for fifteen thousand. It gives "价格…", as "价格 两万5000元" already did. The read limit follows the same rule. A word that a cut parts between two characters that are also numerals ("千万") is left out as well. The same holds for Korean number words: "가격 삼십만원" (300,000 won) gave "가격 삼십…" and then "가격 삼…" where the cut fell inside the figure; it gives "가격…". A Korean digit word counts only against a multiplier ("삼십", "십삼"), and one such syllable at the end of a word is that word's ("회사만", "이 5000원"). `outside_text.speakable_long` follows the same rule where it cuts a word: "가격은 삼십만원입니다" with a limit of 7 gave "가격은 삼십…" and gives "가격은…".
  - **A sign written against a top-level domain stays when the address goes.** "www.example.com™" lost the "™" with the address, because the sign folds into letters ("comTM"). The address now ends at "com" when the letters before the sign are a top-level domain by themselves. Kept that was removed before: that sign. Where those letters are none ("www.example.c™") the whole run still goes.
  - **The path of a `www.` address goes with it in a script that puts spaces between words.** "www.example.ru/новости сегодня" left "новости" behind; the path now runs on over letters and digits of such a script. The marks of an address's last letter go with it too ("www.example.বাংলা" left a vowel sign behind).
  - **Fix (security): an address with a top-level domain in its own script came out whole when something was written against it.** "www.пример.рф-Konto", "www.пример.рф™" and "www.пример.рф¹" were said as written: 0.41.1 closed this for ASCII domains only. The address goes and what was written against it stays ("-Konto"). Not from a thread: found while fixing the one about "www.example.com™".
  - Not covered: in Chinese, Japanese, Korean, Thai, Lao, Myanmar and Khmer the words after an address are written against it with no space, so letters of those scripts still end the path and stay. `www.example.com/日本語` keeps "日本語", as "详见www.example.com/abc了解" keeps "了解". `docs/reference.md` says so, and the 0.41.0 entry below is corrected.
  - For the hub's copy: `_outside.py` changed, `_comparisons.py` did not, and the names `thalovant-connector-spec` imports from the core are all still there. Until the spec carries this file, the hub's cleaner says these texts the old way (`docs/reference.md`, "Where the hub's cleaner differs"). One of its shared speech vectors, "an address with a mark between", expects every slash gone; `test/test_shared_speech_vectors.py` lists it with this kit's answer.
- **`outside_text.speakable_long` again leaves out a number or a code that a cut would part.** 0.45.0 made the cut read its window and one character more, so the rest of a number or a token was not seen.
  - "value 1 000" with a limit of 8 gave "value 1…", one for a thousand. "価格は 10 万円です" with a limit of 7 gave "価格は 10…", ten for 100,000. "The code is ABCDEFGHIJK1 ok" with a limit of 20 gave "The code is ABCDEFG…". They give "value…", "価格は…" and "The code is…" again, as before 0.45.0.
  - A word with a mark inside it that does not fit ("can't", "porte-monnaie") is left out again, where 0.45.0 cut it: "I can't believe it" with a limit of 6 is "I…", not "I can…".
  - The cut now looks 64 characters past its place (`_LOOK_AHEAD`), and still never past the 100,000 characters, and the one after them, that `speakable_long` reads.
  - Unchanged: a word of letters alone is still cut ("supercali…"), and a text of ordinary sentences is cut at the same space.
  - Not covered: a token that is letters for 64 characters past the cut is taken for a word, whatever follows it.
  - Who is affected: a caller of `speakable_long`, `clean_data` or `dialog_safe` (and `connector.Outcome.values`, which uses it) whose text is longer than its limit and has no space in the last two fifths before the cut. The kit's records name no skill that uses these modules yet.
  - Found by CodeRabbit on #89 and #95.
- **`connector.ConnectorLink` hands a request to the bus on a thread of its own.** Outcomes and waits are the same on a bus that sends at once. On a bus that delivers in the emitting thread (`testing.DeliveringBus`), the router's handlers now run on that thread, not on the one that called `ask`. No skill uses the module yet. The reason is the first fix below.

### Fixed

- **`connector`: a bus that holds a send no longer holds the handler.** `ask` and `ask_home` called the bus's `emit` before either wait started. The bus client the kit locks parks a sender for 20 seconds when its connection is lost (10 s, then 10 s more, then it drops the message), and `close()` could not end that.
  - 0.46.0 already sent nothing to a client that said it was not connected. A connection lost between that check and the send still held the handler: 20.0 s when measured, with `close()` returning and the handler staying blocked.
  - Now the handler waits `routed_wait` (3 s) from the moment the request is handed over, whatever the bus does with it, and `close()` ends the wait at once: 0.2 s and 0.000 s in the same measurement, with `routed_wait` at 0.2 s.
  - While the bus still holds a send whose wait for `routed` ran out, the link sends nothing more and answers `unrouted` at once, so no thread is parked per request.
  - Not covered: the request the bus holds is not taken back. A client that reconnects within its own wait sends it then, after the skill was told `unrouted`. `Outcome` already says that such a request may have been carried out.
  - Found by CodeRabbit on #98.
- **`connector`: a send that stays inside the bus after `routed` is counted too.** The count above covered a send held before the router said `routed`. On a bus that delivers in the emitting thread, a later listener of the request can keep `emit` from returning after the router said `routed`, or after it answered. Such a send was not counted, so every further request started one more thread that did not come back, whatever `max_in_flight` said.
  - A link now has at most `max_in_flight` threads inside the bus (4), each counted until `emit` returns, whatever the router said meanwhile.
  - When all of them are inside the bus, a request waits for one to come back, within its `routed_wait`, and is otherwise `unrouted` and not sent. After one request waited in vain, the next are told at once, until a send comes back.
  - Requests whose sends come back at once are not affected, also with `max_in_flight=1`.
  - Not covered: the time waited for a sender is taken off `routed_wait`, so that the handler's 16.5 seconds stand; a request that got its sender late can be `unrouted` and still run.
  - Who is affected: nobody on a hub's websocket bus client, whose `emit` runs no listener. No skill uses the module yet.
  - Found by CodeRabbit on #99.
- **`ask.Asker`: an utterance no longer silences the question it led to.** The bus handler that ends reminders (`heard`) could still be waiting for the asker's lock when the skill's handler for the same utterance asked a question. It then silenced that new question, which got no reminder. `heard` now notes when it was called, before it waits, and silences only what was asked before that.
  - Not covered: a bus that delivers in the emitting thread (`testing.DeliveringBus`) calls `heard` after the handler has returned, so a question asked from a handler on such a bus is still silenced once the asker follows the bus. A hub's bus client runs handlers on a pool, in the order the messages came.
  - Found by CodeRabbit on #91.
- **`ask.Asker`: an utterance that came between two questions asked at once silences the right one.** While question A is still being sent, B can take its place; when A's send ends last, A is put back. An utterance that arrived after A and before B, and whose handler got the asker's lock only after B was stored, left B alone, rightly, and was then forgotten: A came back with a reminder. It is now kept, and A comes back silenced. Found by CodeRabbit on #99.
- **`ssml`: the characters XML cannot carry are written by what XML allows.** CodeQL read the range from U+000E to U+001F in `_XML_ILLEGAL`, and in two test files, as wider than meant. It was meant. The pattern is now the complement of XML 1.0's `Char` rule and matches the same 2,079 code points (every code point was tried), so nothing `escape` returns changes. CodeQL alerts 1 to 3, from #64.
- **The tests of three known wrong readings of phoonnx skip on that reading only.** They skipped on any reading but the right one, so a new wrong reading would have skipped too. Each now names the reading it knows and fails on any other. Found by CodeRabbit on #65.
- **The test of `place`'s packaged location reads it afresh.** `_packaged` remembers its answer for the life of the process, so the test passed with the loader of before 0.45.0 whenever an earlier test had read the location. It clears that memory first. Found by CodeRabbit on #95.
- **The 0.45.0 entry below said "Output is unchanged" for the bounded read of `speakable_long`.** It was not: see the first change above.
- **The cleaner for outside text: documentation and tests**, from the threads on #81.
  - `docs/reference.md` no longer says that at most 2400 characters are read by `speakable`. The first 2400 are read, and up to three after them are looked at to tell whether the text stops inside a number or a word; they are never said.
  - The example for a value in a dialog cleaned it in the message's language and spoke it with `speak_dialog`, which renders in `self.lang`. It names `self.lang`, and shows the dialog rendered and spoken in the message's language beside it.
  - The 0.41.0 entry below names the functions that read entities (`speakable` and `ssml.strip_tags`; `strip_markup` reads none), and says what a `www.` address's path took then.
  - The test that `strip_tags` leaves no markup behind a hidden address accepted any finding that named `://`. It asks for markup alone and requires none.
  - The fuzz test of where a comparison's words stand held a word to any number that had a sign before it. It holds each word to its own sign's number, lets no second comparison stand between them, and is checked against wrong outputs ("7001 7002 미만 초과" for "> 7001 < 7002"). With the cleaner of 0.46.0 it fails on "≤ > 5".

## 0.46.0 (2026-12-24)

One new module, `connector`, with its test doubles, and the knowledge deadline merged since 0.45.0. Nothing existing is removed or renamed, and no signature changes.

### Added

- **`connector`: the one client a skill uses to ask a household's home through the hub's home router.** New module, nothing existing changes. Three skills had each written this client, with different waits. `docs/reference.md`, "`thalovant_skillkit.connector`".
  - `ConnectorLink.ask(message, connector, verb, args)` sends `thalovant.connector.request` forwarded from the utterance and waits for the router's `routed` and then its `response`. It works for any connector id (`sonos`, `music_assistant`, `jellyfin`, `home_assistant`). `ask_home` does the same in Home Assistant's own dialect (`thalovant.home.*`): the router waits, answers and stamps the same way for both.
  - One wait per request id (128 random bits). An answer counts only when it names that id and the router's stamp names the same id and the session that asked, so two households asking at the same moment with the same session id never read each other's answer.
  - `Outcome.kind` tells apart the home's answer (`answer`), an error the router answered itself (`hub_error`, with `hub_error` the code and `delivered`), no router within reach (`unrouted`; also a bus client that says it is not connected, to which nothing is sent), the skill's own wait running out (`timeout`), the link's cap reached (`busy`) and a closed link (`closed`).
  - At most `max_in_flight` requests wait at once (4): a waiting handler holds a thread of the pool that also delivers the answers. `close()` ends every wait at once; `ConnectorLink.for_skill` closes with the skill.
  - The waits come from what the router does: `ROUTED_WAIT` 3.0 s (it says `routed` only after it has sent the request home), `ROUTER_DEADLINE` 12.0 s plus `ANSWER_MARGIN` 1.5 s (it looks for overdue requests every half second). The reason is written beside each number.
  - `Outcome.values()` and `Outcome.speech()` return an answer's placeholders and Home Assistant's words through the kit's cleaner (`outside_text.dialog_safe`, `safety.speakable`).
  - No new dependency. The connectors' closed verb sets live in a package the kit does not depend on: a caller that has it passes `validate=`.
  - Not done: no skill uses the module yet, and the kit ships no sentences for the router's errors (the skills' own name their service and the thing at home).
- **`testing.FakeRouter` and `testing.DeliveringBus`.** A scripted home router for a skill's tests (says `routed`, answers, stays silent, answers late, stamps another session, refuses a request that lost the router's stamp), `FakeRouter.stamped` for an utterance as the router stamps it, and a `FakeBus` that also delivers to its handlers. `FakeBus` itself is unchanged.

### Changed for existing callers

- **`knowledge.ask_service` has one total deadline per lookup, with or without a notice.** The deadline is 60 seconds (`MAX_LOOKUP_SECONDS`), or a longer number the caller gave, up to an hour. It covers connecting, an HTTPS proxy's tunnel, the TLS handshake, the headers and the body.
  - Before, a lookup with a notice could outlive it while the headers came a byte at a time, or through an HTTPS proxy. A lookup without a notice had no total deadline at all.
  - Every connection the lookup opens is handed to a timer as soon as its socket exists, and shut when the time is up. No socket wait is longer than the time left. A late 401 retry or redirect is not sent.
  - A lookup without a notice that runs out raises `requests.Timeout`, where it could wait for as long as a server dripped bytes.
  - Not covered: resolving the host's address, and a SOCKS proxy.
  - Found by CodeRabbit on #88.

## 0.45.0 (2026-12-14)

### Changed for existing callers

- **`own_lines` slot values keep their punctuation, in every language.** `restate`, `match`, `restate_message`, `match_message` and `as_intent` read each slot's value back from what was said. They no longer read it from the folded view the lines are matched on. "10:30" stays "10:30" instead of "10 30", or "1030" in Chinese and Japanese. "22.5", "AC/DC", "C++" and "Guns N' Roses" are kept too.
  - A name whose folding changes its length keeps its case and letters: "Straße", not "strasse".
  - Unchanged: runs of spaces become one; where words are written without spaces, a space between two such letters is dropped ("周 杰伦" gives "周杰伦"); punctuation around the slot is not part of it.
  - Which line matches is unchanged: the lines are read on the same view as before, and a test checks that the new trace builds that view exactly.
  - `restate_message` takes the values from a later phrasing when the same line reads the same words there with more punctuation. ovos-core sends the normalised sentence first.
  - Who is affected: a skill that calls the kit's `own_lines` and compares a slot value with a stripped form. No skill calls it today: coming-soon, date-time, home, news, on-this-day and weather each keep their own copy of the module.
  - Found by CodeRabbit on #89.

### Fixed

Fixes from a sweep of the CodeRabbit threads left open on #88 to #94 (2026-12-07 to 2026-12-14).

- **`outside_text.speakable_long` no longer cuts a number from its multiplier.** "価格は 10 万円です" with a limit of 8 gave "価格は 10…", which reads as ten instead of 100,000; a gap between a number and 十, 百, 千, 万, 萬, 亿, 億 or 兆 is now no place to cut, as a gap between digit groups already was.
- **`speakable_long` reads nothing past `MAX_LONG_TEXT` characters.** `_shortened` scanned the whole of a run with no break (4,000,000 letters took about 0.6 s here, against 2 ms now); it now looks at the window and the character after it, so a token that crosses the window is judged by what of it is inside. Output did change, which this entry denied until 0.46.1: a number or a code whose rest lay past the window was cut ("value 1 000" with a limit of 8 gave "value 1…"). 0.46.1 looks 64 characters further and leaves such a token out again.
- **`place` reads the placeholder location from the `mycroft.conf` inside `ovos-config`,** not from `ovos_config.locations.DEFAULT_CONFIG`, which follows `OVOS_DEFAULT_CONFIG`. The satellite installer points that variable at a file holding the real location, so the real location was taken for the placeholder and dropped.

## 0.44.0 (2026-12-08)

Shared helpers that the skills had each written, and the connection gate four of them copied, from #89 and #90 and the independent reviews of each. Only new modules are added and one existing module, `service_auth`, changes; nothing existing is removed or renamed, and no signature changes. The new modules are not yet used by any skill: a skill can require them only once the runtime images carry 0.44.0.

### Changed for existing callers

- **`service_auth` takes the kit's service token off in more forms.** It now recognises the token as any of the last eight it read from the file (also one renewed after the header was built), after `Bearer` followed by any whitespace (a tab, several spaces), and under an `Authorization` header name with spaces around it. A header in any of these forms is removed for a URL that is not a platform service, where 0.43.1 sent it on, and replaced with the current token for a service, where 0.43.1 sent it as the caller's own credential. A caller's own `Authorization` that is not the kit's token is left as it was.

### Not done in this release

- `direct_http.post_json` does not watch the connection until it is open: `max_seconds` cannot cut short finding the host's address, opening the connection or the TLS handshake. Only the connect part of `timeout` bounds the last two, so a server that drips its handshake holds the request that long. The docstring and the reference said that finding the address was the only such step; they now name all three.
- No test yet covers `direct_http`'s time bound over HTTPS (the tests use plain HTTP servers on this machine), nor that its timer is cancelled once a request ends.

### The connection gate and what else the skills repeated

New modules again; no skill uses them yet. `docs/reference.md`, "Helpers the skills share".

- **`schedule`**: the client schedule contract of alarm, reminder and timer.
- **`principal.resolve_principal`**: the connection gate of four skills, with every allowance an explicit argument. Stricter than two copies on name and id length, and than two on a fallback stamped with another skill. `peer_parts` refuses a stamp whose id the client pushed along ("app::42::7::bob::deadbeef").
- **`second_chance`**: the matcher five skills copied, with the word lists supplied by the skill. Latin letters only: a sentence with a letter or digit of another script in it matches nothing, so "не open the calendar" is no command. Turkish ı, ø, ł and other letters with no accent to take off read as their base letters; a sentence over 1000 characters is no command.
- **`request_location.request_location`**, from the City skills: a copy of the request's location holding only the fields the City skills and `place` read.
- **`direct_http.post_json`**, from the City skills: no proxy, no redirect, a bounded reply, and `max_seconds` (90) for the whole request, the connection shut when it is up. The reply is asked for uncompressed and a compressed one refused. The kit's service token is taken off any URL that is not a platform service, unless named in `send_token_to`.
- **`service_auth`**: the kit's own token is recognised in more headers, so it is taken off them for other hosts and replaced for a service: any token read from the file (also one renewed after the header was built), `Bearer` followed by a tab or several spaces, and an `Authorization` header name with spaces around it.

### Helpers the skills had each written

New modules, so a hub upgraded in place gets them whole. Nothing existing changes, nothing is exported from the package itself, and no skill uses them yet: that needs runtime images that carry 0.44.0. `docs/reference.md`, "Helpers the skills share".

- **`outside_text`**: `speakable_long` (outside text of any length, in pieces cut where nothing is split, optionally keeping lines), `clean_data`, `matching_view`, `dialog_safe`. As in `safety.speakable`, the second argument is the limit and `lang` is named.
- **`own_lines`**: reading a sentence back against a skill's own intent lines, for languages written without spaces or with case endings.
- **`place`**: one order for the speaker's location and time zone, with the packaged OVOS location counted as none.
- **`turn`**: `session_id`, `first_utterance`.
- **`joining.list_text`**, **`cadence.repeat_cadence`** (whole words), **`settings_store.persist_settings`** (compares with the settings file), **`spoken.spoken_int` and `parser_lang`**, **`cards.clip` and `try_card`**.
- After an independent review, before any release:
  - `spoken.spoken_int` keeps accents for the parser ("vinte e três" was 20, "fünf", "pięć", "üç" and others None), folds Turkish capitals as Turkish ("ALTI" is 6), and gives None for a fraction ("half", "3/4", "2.5", which was 2) and past 18 digits.
  - `place`: an attached location that is the hub's own, which `ovos-bus-client` writes into every session, now ranks after the operator `setting` and `THALOVANT_DEFAULT_TIMEZONE`, as documented. When the best location names no zone, a lower location's zone is not used, so `location_of` and `timezone_of` agree. The placeholder point is no location whatever zone it names; a hub that changed only its zone still has that zone read.
  - `outside_text.clean_data` leaves out a key that cleaning would change (`"<b>title</b>"` replaced `"title"`), and cleans a dictionary under a key named in `words`. A limit that is no number falls back to the default instead of raising. Without a limit, what is said is bounded too.
  - `own_lines`: a slot keeps the spaces inside a Latin name in Chinese or Japanese; Turkish capitals fold as Turkish; a line with more than four slots and a sentence over 500 characters are not read (one took half a minute); one phrasing given as a string is one phrasing.
  - `cards.clip` leaves out direction controls and does not cut inside a flag, a joined emoji or an accented letter. `joining.list_text` refuses one string. `cadence`: a shorter alias is not read inside a longer one, and `""` marks a longer word that is no repetition. `persist_settings` reads a `~` path as `JsonStorage` writes it; its notes now say that a hand edit OVOS has not reloaded is written over.
- After a second review:
  - **Fix (security): an HTML comment whose end the length bound cut off was spoken** (`speakable_long`, and so `clean_data` and `dialog_safe`). A comment that is not closed now takes the rest of the text with it, also when written as `&lt;!--` and also without a cut. `safety.speakable` itself is unchanged.
  - `place`: a zone set at the placeholder's point that is not the placeholder's own is read again at step 2 (a satellite whose owner set only the time zone); the first fix had dropped it.
  - `cadence` folds capitals as the language writes them ("HAFTALIK") and counts runs of spaces and hyphens as one space.
  - `cards.clip` keeps whole sequences of emoji joined by U+200D, consonant clusters written with a virama and Hangul syllables written in jamo.
- Beside 0.43.0's question helpers: `turn.session_id` reads the same field as `ask.Asker.session_key`, which answers `"default"` where `session_id` answers None; `display.choices` cuts its own title, so `cards.clip` is for the other builders' fields.

## 0.43.1 (2026-12-08)

Fixes to the question helpers of 0.43.0, from two independent reviews and the CodeRabbit reviews of #91 and #92, and one fix to the cleaner for somebody else's words. Only `ask`, `answers` and the cleaner change; nothing is removed or renamed, and no signature changes. Pop Quiz and Twenty Questions, the only skills that use them, pass their tests unchanged.

### Security

- **Fix (security): a comment left open let the words after it through.** `speakable("hello <!-- secret words here")` said "hello !-- secret words here", and the same for an open `<![CDATA[`, `<?xml` or `<!DOCTYPE`: only the `<` was taken off. Somebody else's words went out that way through `speak_to(untrusted=True)` (speech, `written` and card), `ask` and its reminders, and a dialog value cleaned with `speakable`. Such an opening now runs to its own end, as a browser reads it: `-->` for a comment, the next `>` for the others, so a `<` inside it starts nothing ("hello <?xml secret < 5 ok" is "hello"). With no end it hides the rest of the text. A `<!` or `<?` that opens none of these ("Wow<!! amazing", "score <!> 5", "What? <?") is left as it was. The cleaner stays linear in time.

### Reading the reply (`answers`)

- **Fix: a number among the choices was read as an ordinal.** With the choices 2, 4, 6 and 8, "four" was read as the fourth choice (8); "one" among "three", "one" and "two" was read as "three", and French "quatre" the same. A quiz with numbers for answers marked a right answer wrong. A choice's own text is now read first, as written or with its numbers as digits, so "four" is the 4, and so are "number four" and Spanish "la cuatro". Where a choice is a number, a number said is only ever that choice: "one" among 1999, 2001, 1984 and 2010 is no answer (it was the first), and "one" is not a misheard "Once" among 2, Once and 3. "The second one" and "B" still name the second.
- **Fix: "the fourth one" named nothing when there were five choices or more.** The reviewed words for the fourth include "the last one", which only counts with exactly four; the forms that read as four ("fourth", "number four", "第四個") now count with four or more.
- **Number words no longer depend on the number parser alone.** The hub's runtimes hold `ovos-number-parser` 0.31.8a1, which reads "fourth" or "four" in few languages besides English. The kit now also reads the number words of its own answer lists ("number four" beside "number 4" gives "four"), so "the fourth of five" works in every language with that parser too, and so does a number word among number choices where the lists give such a pair. Where they give none and the parser cannot read the language, a number word among number choices is still read as an ordinal, as in 0.43.0: among 2, 4, 6 and 8, "four" in Hungarian "négy", Turkish "dört", Azerbaijani "dörd", Vietnamese "bốn", Korean "넷" and "4번", Japanese "4番", Chinese "四号", Latvian "četri" and Swahili "nne", and "two" in Czech "dvě", Romanian "două" and Galician "dúas" name the fourth or second choice, not the 4 or the 2. Two numbers said in a row are joined, so that a year said in halves is that year ("nineteen ninety nine" is 1999): "two four" among 24 and 42 is the 24.
- **Fix: a request or a refusal around a choice was read as that choice.** "Play Titanic", "who directed Titanic", "not Titanic", "it's not Titanic", "anything but Titanic", "turn off the office lights" (as "The Office"), "pas Titanic" and "c'est pas Titanic" were all answers, though an answer has to be the whole utterance. Now only answer words may surround a choice: the language's own ("I think it's", "please") and, in English, French, German, Spanish, Italian, Portuguese and Dutch, a short hand-written list the kit adds ("the", "yes", "yeah", "of course", "obviously", "definitely", "how about", "I'd go with", "my guess is", "it has to be", "the movie", "isn't it"; "va pour", "bien sûr"; and so on), so "the Titanic", "yeah Titanic", "Titanic of course" and "how about Titanic" still count as they did in 0.43.0. A misheard choice is not taken when it holds a word of refusal the choice does not ("not the godfather"). A word of refusal is a whole word of two letters or more, and one that is part of the choice, or close to a word of it, is no refusal: "the never ending story", "no body" (Nobody), "not in hill" (Notting Hill), French "perdu", Spanish "frio", Dutch "mis", German "falsch" and Portuguese "nada" (Nadal) name their choice as they did, while "not the notebook", where the choice's word is said too, is still no answer. In Chinese and Japanese a refusal counts only at the start of the reply ("少年ジャンプない" is 少年ジャンプ). With `years=True` the utterance must be the year, with "in", "the year" or "it was in" (French "en") before it if the speaker likes: "not 1999" is no answer.
- **Fix (French): a yes followed by "non" was a yes.** `yes_no("oui non")`, "ouais non", "si non", "absolument non", "carrément non" and "oui non peut-être" returned True, in fr-FR and fr-CA, because Pop Quiz lists "non" as a word that may follow an answer ("Paris, non ?"). A word of a "no" is no longer taken off a yes or a no in any language; such a reply now reads as nothing. A choice may still be followed by "non".
- **Fix: a yes with a courtesy after it could be read as "repeat".** Slovenian "zagotovo prosim" ("sure, please") and Chinese "呃是啊" were read as asking to repeat. A reply is now read with hesitations and courtesies taken off before the words of a quiz answer are.
- **Fix: `reply_kind(..., kinds=iter(...))` read nothing** after the first kind, because the iterator was used up. It is read once.
- **Fix: `choice_index` read a choice's text in a language without words**, against the module's rule that such a language reads nothing. It now reads nothing there.
- **Fix: `near_miss` called one of `phrases` said exactly a near miss** ("heads" among "heads" and "tails"), so a clear answer could be asked again. That holds also when the phrase is the start of two choices ("the dark" among "The Dark Knight" and "The Dark Tower").

### Asking (`ask`)

- **Fix (security): a reminder or a re-ask showed a question's untrusted card raw.** After `ask(..., untrusted=True, display=card)`, the question's card was cleaned, but the reminder and `reask()` sent the card as the skill built it, without the `thalovant_untrusted` mark: markup and addresses that the first send removed came back on screen. The card is now kept as it was cleaned, and wherever it is shown again the reply carries the mark. A question marked by `meta={"thalovant_untrusted": True}` instead of `untrusted=True` (Pop Quiz does this) keeps its card cleaned and marked on a reminder or `reask()`. Its first send does not clean the card: the skill cleans that card itself before the call, or passes `untrusted=True`. The card kept reads as a card (`as_dict()`).
- **Fix: a reminder could be said twice.** When the device's playback-ended signal rescheduled the reminder while the first timer was already firing, both said it. Each timer now carries a count, checked before and after the line is built, and a replaced timer is cancelled.
- **Fix: two questions at once in one session could leave `pending` on the one the device did not hear last.** The question is sent outside the asker's lock (holding it there let a skill whose `speak_to` takes the skill's own lock deadlock against another of its threads that holds that lock and calls the asker; a reminder is still sent under the lock, see AUDIT.md), and the asker then keeps the question whose sending finished last, with that question's reminder. Handlers start in the order the messages arrive but are not guaranteed to finish in it, so two questions at once in one session remain unlikely rather than impossible to cross.
- **Fix: a `<break>` written in a plain string was not counted as a pause**, so a reminder could come before a long pause ended. `speech_seconds` still counts a plain string's characters as 0.43.0 did (a `<sub alias>` is timed by its alias), and adds a pause only when the string is sent as markup: a malformed `'<break time="100s">Ready?'`, which is sent as words, waits as long as it did. Somebody else's words (`untrusted`) are timed as cleaned, with no pause.

### Tests

- The connector spec's shared speech vectors still run only where the spec is installed, and are skipped otherwise, as before. The one case where the kit is stricter than the spec (an address with a noncharacter between its parts) is listed in the test with the kit's answer.
- The new tests run under the lock file's dependencies and under the hub runtimes' pins (`ovos-number-parser` 0.31.8a1, `ovos-date-parser` 0.41.6a4).

## 0.43.0

Question helpers (at the end of this entry), and fixes from a review of 0.42.1 for security, speed and accuracy. The Python floor is unchanged.

### Screens

- **Fix: a reply to a tap on a card never reached the screen.** `speak`, `speak_dialog` and `speak_to` from a tap handler are now addressed to the screen the hub named, and only to it. Handlers still receive the message as it arrived. `Tap.peer` is new. Not yet tried on a live hub.
- **Fix: numbers on a card were cut to one decimal** (2.99 was shown as 3.0). Up to four decimals print as given; a longer tail is rounded to two, or to three significant digits below 1.
- **Fix: a visual card showed no figures on a screen that does not know its shape.** It now lists the caption, the body and every figure.
- **Changed: a card a screen would drop, or show with a number or a row changed, is left off the reply with a warning, and the words are sent** (a value beyond 1e9, a stat or dial figure over 12 characters, an unnamed row, a blank button label, picture bytes that are not their type, a card changed after it was built, and the like: `docs/reference.md`, "What the screen shows"). The builders accept and refuse what they did.
- **Fix: a list row or weather day with a blank label is left out** instead of the satellite dropping the whole card.
- **New: `speak(..., display=card)` and `speak_dialog(..., display=card)`.**
- **Fix: `display.showing()` reaches `speech.speak_to` and `moments.speak_with_written`**, and a long skill id no longer loses the card.
- **Fix (security): `speak_to(untrusted=True)` cleans the card's words and `written`**, not only the speech.
- **Fix: `new` packages `gui/thalovant/*.rfwtxt`**, and `check` reports a layout the wheel would leave out or a screen would not take.
- **Fix: a backslash-n inside a value passed to `dialog()` is no longer turned into a line break.**
- `display.layout` warns when a skill's own layout takes a visual card's name.
- **A card written by hand into `meta["display"]` is looked at.** It is still sent as written; the speak path logs a warning when a screen would likely drop it, cut a figure or change a visual card's numbers. It does not warn about everything a screen trims: a title, subtitle, body or label that is too long, rows past the twelfth, buttons past the fourth, a `ttl` over a day.

### Security and robustness

- **Fix (security): a written `\n` inside a tag kept it from being read as a tag**, so `<a\nhref="...">` came out with its attributes. The cleaner (`speakable`, `strip_tags`, `strip_markup`) now reads a written `\n`, `\r` or `\t` there as the break a later reader may make of it. The text itself is not rewritten.
- **`speakable` also stops `//host.tld` and `www。host` from being addresses**, by taking only the slashes or the ideographic stop, and a removed `www.` address no longer takes the words after a written `\n` in its path with it. `//host.tld` needs an ending in ASCII letters, or an IPv4 address, and `www。` an ASCII name after the stop: `//example.рф` and `www。пример.рф` are left as written.
- **Fix: one record no database can hold stopped everyone's saves.** A skill keeps every owner's records in one list, and a record over `MAX_BODY_BYTES` or with a lone surrogate (on PostgreSQL also one with a NUL or a NaN) raised for the whole `save_changes`, so other people's new records were not written and their cancelled ones came back after a restart. Now that record alone is left out, logged, and counted in the new `Changes.rejected` (use `getattr`; a hub may hold an older `records`). NaN and NUL are kept by Redis, as before; PostgreSQL and the records API go without that record, also when Redis takes it. A record that holds itself is left out in the same way. A value that is not a dict, or one that holds something JSON has no form for (a set, an object), still raises, and so does a record left out this way when it has no id. The one-time import of the old document (`migrate_legacy`) leaves such a record out the same way, logs it and is then done: it is not tried again, and the old document still holds it.
- **Fix: a client's `lang` was cached without bound.** `message_lang` ignores a value that is not a string or is longer than 64 characters (a number or a list raised `TypeError`), and each `SkillResources` remembers at most 256 requested languages.
- **Fix: a hub `QUERY`, which carries a `query_id` and no label, was read as the local owner.** `owner_of` now answers None for it.
- **Fix: `RequestBudget.read` did not see its deadline while a server sent a byte at a time**, and `JsonServiceClient.post` raised on some failures, accepted `file:` and `data:` URLs. A cut-off body is refused, `post` returns None, and only `http` and `https` are opened.
- **Fix: knowledge replies were unbounded.** `ask_service` refuses more than 2 MiB (`ValueError`), the body of a redirect `requests` follows for it included, and a streamed lookup (inside a `lookup_notice`) ends after 60 seconds, or the caller's `timeout` if that is a longer number, up to an hour (`requests.Timeout`). Its reader is then woken and closes the reply, also while a server sends the body a byte at a time. It is not woken while the reply's headers are still arriving, or through an HTTPS proxy (TLS inside TLS). A lookup without a notice has no total deadline. The plain request is now made with `stream=True`: a hand-written test double of `requests.post` must accept it. A double that stands in for the reply (a `Mock`) is read as before.
- **Fix: a lookup with no `timeout` could be held for good by a service that stopped sending.** `ask_service` (so `knowledge_reply` and `knowledge_answer`) gives `requests` 60 seconds where the caller gave None, also for one half of a pair.
- **Changed: `post_json` refuses a reply over 2 MiB** (it had no limit) and answers None without asking again; `max_bytes=` asks for more. The body of a redirect, which `requests` reads whole before following, is held to the same limit, through a response hook beside the session's own. A caller's own client is called as before. `max_bytes=None` is the usual limit. With `requests` and a `requests.Session` the reply is bounded only while nothing else reads the body first: a response hook of the session's own that reads `content`, or a session class whose `request` reads it or passes `stream=False`, gets a longer reply through. A session class that replaces `request` also reads a redirect's body as it always did.
- **Fix: `url_problem` and `normalize_base_url` could read a different host from the one a client would dial** (a backslash in the host part, a percent-encoded host). Both refuse such a URL. `address_problem` judges 6to4 and `64:ff9b::/96` NAT64 addresses by the IPv4 address they carry, refuses an address of the local-use NAT64 block that could carry to a metadata or link-local one, and refuses one more cloud metadata address. These were checked by parsing only, with no connection made.
- **Fix: `tidy_sentence` could join `www..evil.example` into an address.** A doubled full stop is mended only where a sentence ends.
- `check --fleet-only`'s help names the intent-template check it also runs.
- Documentation: layout files and the wheel, hand-written cards, what the URL guard cannot see, keyword-only arguments.
- `check-artifacts` stops reading an archive member once it is longer than its source, and a directory in a checkout that has the fleet model's name no longer stands in for the model.
- **Dependencies:** `requests>=2.32.4`. The `filelock` override is gone, and the lock file has `filelock` 4.3.3.
- **Releases:** the built package is uploaded before the installed-package check runs, and the check is a separate job that publishing waits for.

### Speed

- **Vocabulary matching is much faster and answers the same.** `contains_term` no longer compiles a pattern per term, regional vocabularies are no longer searched twice, `fold` skips its per-character loop, and `WORD_CHAR` is written as ranges (the same characters). `voc_match`, `voc_term` and `voc_match_lang` now read a vocabulary in every candidate locale on first use and keep it until `clear_cache()`.

### Questions

`docs/reference.md`, "Questions and answers".

- **New: `ask.Asker`** sends a question flagged with the answers to expect (`meta["expect"]`), remembers it per session, and with `ask.Patience` says one reminder and then a closing line when nobody answers, to a client that declares it will listen (`context["answer_window_ms"]`, `ask.answer_window`). `ask.answering(message)` reads the device's mark. The wait is counted from the device's playback-ended signal where it sends one.
- **New: `answers`**: yes, no, repeat, stop, skip, don't know and choices by letter, ordinal, number or text, read strictly, in the locales Pop Quiz and Twenty Questions reviewed; `near_miss` for asking again once.
- **New: `display.choices`**, a question card: the question, and the answers to pick from as list rows whose ids start with `choice.`. A screen that knows them draws buttons; any other lists them. `ask.Asker` keeps the card on its reminder and on a question asked again.
- **New: `testing.assert_questions_flagged` and `unflagged_questions`**, and `speak_to` logs at debug level a line ending in a question mark sent without `expect_response`. Nothing is flagged for you.
- Kit lines `take_your_time`, `lapse` and `didnt_catch`, in English and French only.

## 0.42.1

Documentation only: no code change, and no new name or signature.

- **Dependency: `ovos-date-parser>=0.41.6a4`.** `ovos-date-parser` 0.29.0, the newest stable release, imports private names (`_tokenize_ar` and nine more) from `ovos-number-parser`, and `ovos-number-parser` 0.32.0a3 removed them, so `import ovos_date_parser` raised `ImportError` and the `moments` functions failed with it. 0.41.6a4 is the first release that does not import them. The floor came in after 0.42.0 was written (#84) and was left out of its entry below. Because 0.41.6a4 is an alpha, pip now takes a prerelease of `ovos-date-parser`.

## 0.42.0

- **New: visual cards**, `display.chart`, `stat`, `split`, `bars`, `dial`, `rings`, `heat`, `timeline`, `table` and `stack` (with `display.series` and `display.ring` to build their parts), in `thalovant_skillkit.visuals`. Each is a `layout` card named for its shape, with the shape's data, which the Thalovant web Board draws by itself as a chart, a figure with its trend, a ring, a calendar and so on (`thalovant-web: docs/cards.md`). A screen that does not know the name shows the card's `body` (the caption unless given). A minimal layout that only prints the caption rides along; pass `layout=display.layout_file(self, "chart")` for a look of the skill's own on a satellite.
- The sizes are the page's own (24 points, 3 series, 6 parts or rows, 4 columns, 3 rings, 62 days, 3 cards in a stack) and are refused here with `CardError`, as are non-finite numbers, a share outside 0 to 1, and a goal of zero. A zero is a value and is sent.
- A series or a ring written out by hand (a dict given to `chart` or `rings`) is checked exactly like one made by `series()` or `ring()`, and a skill's own layout keeps its text and hash but carries the shape's name, so `stack` still takes the card.
- The names are found on `display` on first use (a module `__getattr__`), so importing `display` costs nothing more and a hub that still has the older kit loaded is unaffected.

## 0.41.1

Security patch of the speech cleaner: ways an address, raw phonemes or markup still came out of `speakable`, `ssml.strip_tags` and `speak_to(untrusted=True)` in 0.41.0. No new public name or signature; the Python floor and the dependencies are unchanged.

- **Fix (security): a backslash sequence written before `www.` hid the address.** `Morning\nwww.evil.example` (the two characters, also `&#92;n`, wide, or with something invisible between) came back unchanged, and a caller that turns the written `\n` into a break was left with a clean address. The same for `\r`, `\t`, `\f`, `\v`, `\b`, any other single letter (`\N`), `\012`, `\cJ`, `\x0A`, `\u000A` and `\U0000000A`. The sequence itself stays as written.
- **Fix (security): `https:\\evil.example` kept its scheme**, which a browser reads as `https://`, and so did JSON's `https:\/\/evil.example`. For `http`, `https`, `ftp`, `ftps`, `ws`, `wss` and `file`, a colon followed by two or more slashes with a backslash among them is broken like `://`. Drive letters and other colons are left.
- **Fix (security): a network path to a host name, `\\files.example.com\share`, was kept**; a browser reads it as `//`. Two or more backslashes that begin a word and run into a dotted name or an IPv4 address become a space (`files.example.com\share`). `\\server\share`, `C:\\Users` and written line breaks stay.
- **Fix (security): an address came out when something was written against it**: "-", "_" or "." before `www.` ("visit-www.…", "_www.…_"), "@" with nothing before it, a sign that folds into letters or digits ("℅www.…", "www.example.shop¹"), or "-", "_", ".1" after the domain ("www.example.com- now", a German "www.example.de-Konto"). The address goes and what was written against it stays.
- **Fix (security): an unassigned code point could stand between `[` and `[`**, inside `://` or `www.`. It is looked past there, as marks are, and so is a character newer than the Python's own Unicode tables (a mark added by Unicode 16 on Python 3.11). The words keep it, and signs, tags and entities are judged as before. A Hangul filler or U+2065 between a word and `www.` no longer joins the two.
- **Fix (security): words that were harmless could become markup for a later reader.** "&amplbrack;&amplbrack;" was left as written, as an HTML attribute reads it, and a skill on kit 0.40.0 that cleaned it again made `[[` of it; "[&ampamp;#912;" is a letter whole and `[[` once cut before its "2"; "&ampltimes;" cut is "<". Where a reader that decodes as often as it can, whole or cut short, would find one, every `&` of the text now gets a space after it (`speakable`, `ssml.strip_tags`). `strip_markup` reads no entity, as before.
- **What else is said differently**: "cdn.www.example.com" is now "cdn.", and a dotted or underscored name that holds `www.` followed by two more parts, the last of two letters or more ("com.www.example.app", "site_www.tar.gz"), loses that part. A mail address stays whole ("name@www.example.com"), and so does `www.` right after a letter or digit ("awww.so", "9www.example.com").
- **The documented guard for an older kit** (`docs/reference.md`) had the written-escape and backslash-scheme gaps too: copy it again. A loaded 0.41.0 passes the guard's test and keeps these until the process restarts.
- **Nothing 0.41.0 removed is kept**: its own detection of addresses runs as it was, and the rules above only add to what it finds. (An address inside a longer run can now go one cleaning earlier and leave a bare "www." with no domain behind it.)
- **For the hub's copy**: `_outside.py` changed, `_comparisons.py` did not. The names `thalovant-connector-spec` imports from the core (`_ENTITY`, `MAX_ENTITY_PASSES`, `_entity`, `_remove_www`, `_unsafe`, `view`) are all still there.
- Not changed: written escapes that spell a character (`\x5b`, `\u003c`, `\u002f`) are not decoded, so a caller that decodes them must do it before cleaning; a bare domain without `www.` is still said.

## 0.41.0

One cleaner for words a skill did not write, so that skills can drop their own wrappers around it.

- **`speakable`, `strip_markup` and `ssml.strip_tags` take `lang=`, and a comparison sign beside a number is said in words.** "never > 60 °C" was said as "never 60 °C". `<`, `>`, `<=`, `>=` (also wide, as entities, `</=`, `>/=`, `< =`, `=<`, `!>`, `<<`), "≤", "≥", "≮" and "≯" are said where a number stands right next to them, across at most a sign, currency, unit, "about" mark, quote, bracket or markdown mark ("x < -5", "≥ $5", "5 mg < dose"). Everywhere else they are treated as before: an angle bracket is dropped, "≤" and "≥" are left as written. Said in 46 languages (the 31 Thalovant Voice speaks and the others the skills ship); in Korean, Hindi, Bengali and Basque the words follow the value, only when the number comes after the sign, and never pass another word or quantity. A language with no words, and a call that gives none, get **English**. French, Italian, Portuguese and Occitan join the preposition to the article after it. Arrows, runs, faces and the `>` of a neutralised `‹tag>` are not said. `speak_to(..., untrusted=True)` passes the message's language. See `docs/reference.md`, "Comparison words": no native speaker has checked a row; they were checked against written sources, which changed `et`, `pl` and `ru` (`<=` and `>=` are "nie większe niż"/"не больше чем" and their like).
- **No comparison is read from a quote mark under a line that ends in a number, or from a title that starts with one** ("<3 idiots>"), and a value in two parts ("1년 6개월") is not split. The documented guard for an older kit leaves no entity for its second reading to turn into phonemes or an address.
- **Fix (security): `[[ ... ]]`, which phoonnx and eSpeak read as raw phonemes, survived.** It is broken by a space, also spelled wide, with something invisible between, or as entities.
- **Fix (security): U+FFFE and U+FFFF survived, and the SSML escaper deletes them**, so `[\uffff[` or `http:\uffff//` came out of the pacing twin (`utterance_ssml`) as `[[` or `://`. They are spaces now, and what is looked for is looked for as a later reader would see it (noncharacters, fillers and other ignorable code points left out). `strip_markup` and `strip_tags` also turn what XML cannot carry (controls, surrogates) into spaces.
- **Ordinary writing is no longer rewritten.** The text is not folded with NFKC any more: Thai and Lao SARA AM, fullwidth punctuation, "½", "m²", "x³", "™", "º", Persian ZWNJ (also after digits and Latin words), Indic joiners, the Thai zero-width space and emoji sequences come back as written. Soft hyphens and word joiners are deleted instead of splitting the word. Brackets, tags, entities and addresses are looked for in a folded *view* of the text, and only what is found is changed. **A skill that filters after cleaning must now fold for itself**: a redaction or a blocklist that matched "Ｐod/..." because `speakable` had made it "Pod/..." no longer does. Match on `unicodedata.normalize("NFKC", said)`.
- **Cleaning twice changes nothing.** `speakable` and `ssml.strip_tags` read entities until none is left (changed: `&amp;lt;b&amp;gt;` was returned as `&lt;b&gt;`, which the next cleaning removed; `strip_markup` reads no entity and leaves `&#91;&#91;` as written, so a caller that decodes after it must clean again), a name without its `;` leaves what follows it alone, and before an ASCII letter, digit or `=` it is not read (`&lt` and `&gt` are still read before a digit or where they spell a tag; elsewhere they are broken after their `&`: "R&ltd." gains no words), and the whole cleaning is repeated until it settles.
- **A tag is judged more carefully.** After "< " it must be a known tag with an attribute of its own (or `< br />`, `< /speak >`). Bare words after an unclosed tag are words ("Track <audio src=… here" says "Track here"; it said "Track"). `<|...|>` goes whole (its name was said). `<!Danger>`, `<été>` and `x<a id=1 and y>2` are no longer tags.
- **`www.` addresses are no longer said**: `www.` with a host and a domain goes whole, with any scheme before it (so `https://www.example.com/a` is gone, while `https://example.com/a` is still said as "https example.com/a", the hub's treatment), also written with a name in its own script, or with a listed top-level domain in its own script (`www.пример.рф`). (Corrected in 0.46.1: the path went with it only as far as it was ASCII, so `www.example.com/日本語` kept "日本語". See 0.46.1 for what goes now.)
- **Linear time, and no input raises.** `strip_markup` and `contains_url` are linear on any input (`contains_url` was quadratic on a long run of letters), as are `looks_like_ssml`, `validate` and the pacing rules' abbreviation test; a numeric entity of thousands of digits is U+FFFD; a lone surrogate no longer raises from `speech_parts`. Neither the 2400-character read limit nor `limit` leaves part of a figure ("10万" is not cut to "10", nor "1/2" to "1/"): a number a cut comes right after goes with it unless its sentence ends there, and "1万" is not left of "1万5000". Deeply nested markup no longer raises `RecursionError` from `to_plain`, and keeps its words; pacing a long template is linear. A `str` subclass that cannot be hashed is read like any text. `compat`'s stand-in for `ssml.markup` can no longer return a tag spelled as entities, and keeps a comparison ("5 < 6 and 7 > 3" was "5 3").
- **Older kits.** `lang` is new on functions a hub may already hold in memory: pass it only after checking the signature (`docs/reference.md`, "Older kits"). The cleaner's core (`_outside.py`, `_comparisons.py`) is new files that depend only on each other, so a newer `ssml` read beside an older `safety` gets all of it; `skill.speak` passes `lang` only to a `speech_parts` that takes it. Fixed too: a newer `speech` read beside an `ssml` from before 0.38 raised `TypeError` from every `speak_to`, and beside an `ssml` from 0.38 to 0.40.1 `speak_to(untrusted=True)` let `[[ ]]` and `www.` addresses through until the restart (it cleans with the new core first). The documented guard covers a kit with no cleaner and stays within `limit`. No public name was added or removed.
- **Differs from the hub's cleaner** (`thalovant-connector-spec` 0.6.0, which the home router uses): it still drops comparisons and lets `[[ ]]` through, among other things (`docs/reference.md` lists them). Three of its shared speech vectors expect the old reading of a comparison and are listed as differences in the test. The test also holds this cleaner to a 0.7.0 spec's `cases` and `lang_cases`, except those it marks `"kit": false`.
- Documentation only: `mark` no longer says that a voice reports when its audio reaches a mark (nothing does). `phoneme` says which voices hear it: the Piper voices of a default Thalovant Voice install say IPA (X-SAMPA reads the written word there); SuperTonic, the default voice of a phoonnx speech server, and the phone apps say the written word, where `sub` can give them a spelling that sounds right, which a screen then shows too.

## 0.40.1

- **A source notice never speaks markup.** `knowledge.provider_name` cleans a provider id it does not know with `safety.speakable` (at most 60 characters): the id comes from the knowledge service's stream and reaches the skill's notice callback, where a tag was kept and could be sent as SSML. An id with no words in it is not announced.

## 0.40.0

- **New: `thalovant_skillkit.owner`**, whose items a message reaches: `owner_of` reads only what hivemind-core stamps (`context["peer"]`, and the session id for the public preview bridge), never what a device says (`site_id`, a claimed name). Also `LOCAL`, `hub_client`, `limit_group`, `owns`, `asked_by`, `recorded_owner`, `migrate`, `SCHEME`. It is the one copy of the `owner.py` the alarm, reminder, timer, stopwatch and lists skills each carried (identical, docstrings aside); those skills import it from here from their next release.
- **New: `thalovant_skillkit.sync`**, telling a connection's other open screens what changed (`thalovant.sync`), and nobody else. `Peers` remembers, per owner, the hub-stamped labels of sessions that asked (`"thalovant_sync": true` in their own context): never the local device, never the preview bridge, at most 8 per owner, 24 h. `send(bus, peers, owner, exclude=..., kind=..., meta=..., source=...)` emits one message per other session, naming only that session in `destination`, so the hub delivers it as any reply (HiveMind unchanged). Also `labels_in`, `shareable`, `TYPE`, `OPT_IN`.
- Both are new modules, so a hub that still has an older kit loaded imports them from disk once the new kit is installed: no guard is needed (unlike new names in an already-loaded module).

## 0.39.0

- **New: `RecordStore` keeps its records through thalovant-api on a tenant's runtime** (`records.ApiBackend`). A tenant's runtime runs code the tenant chose, so the platform gives it no login to the hub Redis every hub shares; it renders `THALOVANT_RECORDS_API_URL` instead, and the store sends its records to `GET`/`POST <url>/<scope>/<key>` with the runtime's own token, read from its netrc (`$NETRC`, else `~/.netrc`) for that URL's host. Used only when the settings and the environment name no Redis and no PostgreSQL: Redis, then PostgreSQL, then the API, then the skill's settings. Same interface and semantics (`enabled`, `load_owner`, `load_all`, `save_changes`, `owners`): a read that fails answers None so the skill keeps its settings, a save that fails raises `RecordStoreError`.
- The API decides who may touch what, from the token alone: the runtime's own workspace, a Skill Studio skill attached to its own skill set, the connections its hubs serve, and everyone's bucket. A record of anyone else is never returned and a change for them is skipped. Only Skill Studio stores (scope `studio`) are offered today; any other store is refused once, logged once, and stays in its settings.
- Short timeouts (0.5 s to connect, 2 s to answer). After the API did not answer or answered 5xx, calls fail at once for 30 s rather than make every turn wait; after a refusal (401, 403, 404, a redirect) the store is asked again after 300 s, and a 429 waits for its `Retry-After`. A refused change (409 quota, 413, 422) is that change's alone: the next save is sent. A save goes in parts of at most 100 changes and 512 KiB of records.
- The token goes only into the `Authorization` header; redirects are never followed; neither the token nor a record is ever logged (only the HTTP status and the API's refusal code). A URL that is not http(s), names no host, or carries credentials, a query or a fragment is not used.
- The API keeps no import marker, so `migrate_legacy` imports nothing through it: it is only used where no other database is, so there is no older document to import.
- Only Skill Studio stores (scope `studio`) use the API; the alarm, reminder, timer and stopwatch skills never call it on a tenant runtime and keep their records where they did.
- A refusal (401, 403, 404, a redirect) means the store is not offered to this runtime: `enabled` is False for the 300 s pause, so the caller reads and writes its settings, and `save_changes` raises `RecordStoreError(acl=True)` rather than doing nothing. A quota, a rate limit or an outage is not a refusal.
- **New: `Changes.skipped`**: the changes the store did not take because it keeps no records for that owner (the API keeps only the people its runtime serves). The caller keeps those itself. Defaults to 0 for every other backend.
- **New: `RecordStore.add_missing(records)`**: put each record only where its owner has none with that id (every backend; through the API with `only_new`), returning the records added and skipped: how a skill brings values kept in its settings into the store without overwriting another pod's newer ones.
- Deletes are sent before puts, so a full workspace frees room first. The token goes over https, or plain http only to a `.svc.cluster.local` host, and the HTTP client reads no proxy or netrc from the environment (`trust_env` off, which also ignores `REQUESTS_CA_BUNDLE` and `CURL_CA_BUNDLE`: an https URL is checked against certifi's bundle).

## 0.38.2

- Restore request routing when a matched skill declines an intent. The next skill’s response now targets the original caller instead of the runtime. Standard `Message.reply` routing handles string/list destinations; the explicit copied session preserves the new per-turn blacklist. Request IDs, peer identity, access checks and loop protection are unchanged.

## 0.38.1

- Hand declined intents back on the entry topic used by the loaded core. Spec-based cores receive `ovos.utterance.handle`; legacy cores retain `recognizer_loop:utterance`. Request correlation, per-turn exclusions, access checks and loop protection are unchanged. This repairs requests such as CBC news that a generic music intent declines.

## 0.38.0

End-to-end run of 2026-11-14 (the same pull request):

- `speak_to(untrusted=True)` puts `thalovant_untrusted: true` in the `speak` message's `meta` (`speech.UNTRUSTED_META_KEY`), so a persona's history or a memory journal can fence somebody else's words as data.

- `speakable` reads at most **2400** characters (it read 8192; the contract and the connector spec read 2400). An ellipsis stays inside `limit` and a lone angle bracket becomes a space, as before.
- The text of a removed tag that is an attribute list is dropped with the tag (`<audio src="https://x/y.mp3"/` with no closing bracket used to be spoken as "audio src http x y.mp3").

Added to 0.38.0 after the recheck (final review, speech vectors, 2026-11-14):

- `speakable` and `strip_tags` bound what they look at AFTER each fold (U+FDFA grows eighteenfold under NFKC), not only before it.
- A mark between the colon and the slashes of an address (`http:` + U+0338 + `//x`) breaks it: no colon or slash is left, as in the connector spec's cleaner.
- The connector spec's shared speech vectors (`vectors/speech.json`) are a kit test when an installed spec has them (`test/test_shared_speech_vectors.py`), so both cleaners are held to one corpus.
- `ssml.strip_tags` folds with NFKC like `speakable` (a fullwidth `＜audio ...＞` was left whole) and reads at most the same 2400 characters.
- The hand-back has a hard cap: a sentence that comes back already naming the skill, with no entry in the memory, is handed back at most 20 times a minute per device and skill (a client can write that marker). Genuine repeats are never counted.
- The hand-back memory keys a sentence by a digest of its first 2000 characters (60 one-megabyte sentences held 60 MB).

Security fixes from the independent recheck of 2026-11-13. Two behaviours change for a skill that already uses 0.37
(`speakable`, `url_problem`); the rest is new.

- **Fix (security): `ssml.strip_tags` could return a tag.** It removed tags and THEN read entities, so
  `&lt;audio src="..."/&gt;`, or a tag whose closing bracket alone was written `&gt;`, came out as a whole tag, and
  `speech_parts` then moved that plain string to `utterance_ssml`: text relayed from outside a skill made a speaker obey
  it. Entities are read first, tags are removed until nothing changes, and no `<` or `>` is left.
- **`safety.speakable` is the one cleaner for words a skill did not write**, with the steps the hub's router uses for a
  relayed answer: at most 2400 characters read, NFKC (a fullwidth `＜` is a bracket), entities read once, tags to a
  fixed point and every remaining bracket dropped (also the two characters that only fold into one, `≮` `≯`), every
  `://` replaced by a space, control, format, surrogate and private-use characters turned into spaces, whitespace
  collapsed, and a longer text cut at a word and closed with an ellipsis (never longer than `limit`; cleaning what was
  already cleaned changes nothing more, the ellipsis included). **Changed from
  0.37**: an address is no longer removed whole, its `://` is (`https evil.example/x`); a cut ends with `…`; `www.`
  is left alone; unassigned characters are no longer turned into spaces. `safety.strip_markup` is the bracket step.
- **New: `speak_to(message, text, untrusted=True)`** (and `ssml.speech_parts(..., untrusted=True)`,
  `ssml.outside_parts`): the way a skill says "these are somebody else's words". They are cleaned with `speakable` and
  are never promoted to `utterance_ssml`, whatever they hold; the only markup sent with them is the pacing the kit
  derives from the cleaned words under the skill's own `SPEECH_STYLE`. A `Speech` passed this way keeps its words only.
  `speak` keeps the framework's signature; the default (trusted) path is unchanged.
- **`device` is the one gate, and it is stricter.** The identity is the `device` id (ASCII digits): a stamp that carries
  only `device_name` names nobody (it passed the gate for a list holding that name). `device_allowed` compares ids with
  ids and names with names: an entry made of digits is an id, so a row NAMED `1580` or `client-1580` no longer passes a
  list holding the id `1580`. `DeviceIdentity.matches(entry)`, `.names`, `.value_in(mapping)` and `device_value(context, mapping)` read a
  per-device mapping by the same rule. **Changed from 0.37**: `DeviceIdentity.device_id` is never `None`, and a device
  can no longer be listed by a name made only of digits.
- **New: the link gate.** `link_state(context, connector_id=None)` and `link_allowed(...)` say whether the speaking
  device's own household has a link to a service at home (`online` or `offline`), from the router's stamp. A route
  through the household's own bridge is gated by this and lists nobody; `device_allowed` stays the deny-by-default gate
  for a route with one server for the whole hub. Documented limit: on a hub that does not load the home router nothing
  writes the stamp, so a client could forge it.
- **New: `thalovant_skillkit.handback` and `self.pass_on(message)`**: give a sentence back to the other skills,
  silently, once. That it was already handed back is remembered in the process (bounded, expiring, keyed by device,
  session and sentence), never in the message context: the skills that had written this each marked the context with
  a key of their own, and a client that sent that key got silence, a one-message probe for the skill. Only the copy
  that comes round again is dropped; the same words said again a moment later are handed back again (however often), and a sentence the bus refused is not remembered.
- **The URL guard refuses this machine and short names. Changed from 0.37.** `address_problem`, `url_problem` and
  `vetted_addresses` refuse loopback (on a hub, `127.0.0.1:8181` is the hub's own bus), `localhost`, the metadata
  addresses outside the link-local range, and a name of a single label (`nas`, `secrets`); `vetted_addresses` resolves a
  name as a full name, so the resolver's search list never applies (`secrets.infra` stops being a cluster Service).
  `loopback=True` admits loopback for a test server. **New: `dial_vetted(host, port, plain=...)`** returns a socket
  connected to an address that was checked, never to the name again. A LAN server reached as `http://nas:8096` or on
  the hub's own machine must now be typed as `nas.lan`, `nas.local` or its address.

## 0.37.0

- **`thalovant_skillkit.device`: who is speaking, from the router's stamp only.** `device_identity(context)` and
  `device_allowed(context, allowed)` read the `device` and `device_name` the hub's home router writes into
  `context["thalovant_home"]` (which decides: every router since 0.4.1 overwrites it) and `context["thalovant_connector"]`
  (router 0.5.0; believed only when it names the same device: a client of an older hub could write that key itself)
  and nothing else. They fail closed (no stamp, a
  malformed stamp, an empty allow-list, an allow-list that raises: no). The module has no function that reads
  `context["peer"]`, `source`, `site_id` or `client_id`: those are the client's own words (a session called
  `x::1580::y` made the tail of `peer` read as another client's id). The retired `thalovant_music` stamp of an earlier
  router is not believed. The media skills and the Music Assistant skill each had a copy; they had begun to differ.
- **`thalovant_skillkit.safety`: titles to say, servers to dial.** `speakable` (tags, addresses, control and bidi
  characters out, one line, bounded), `contains_url`, `normalize_base_url`, `url_problem` (link-local and cluster-internal
  names, a plain `http://` or `ws://` to a public host; the host is read as the resolver reads it, so a Unicode full
  stop or `134744072` cannot hide a cluster name or a public address), `canonical_host`, `address_problem` and
  `vetted_addresses(host, port, plain=False)` (the addresses a name
  resolves to now, each checked, and for a plain scheme private or loopback only, so a name that answers differently the second time cannot move a client to cloud
  metadata). Reconciled to the most careful of the copies in the media skill, the shared media library and the Music Assistant
  skill: `speakable` removes an address as well as markup (the Music Assistant skill's copy spoke it).
- A skill whose floor is older than 0.37 imports both behind a guard (docs/reference.md, "Older kits"); the guard for
  `device` is to deny everyone. No existing name changed.

## 0.36.1

- **Fix: the pacing of scripts written without spaces no longer changes the words.** 0.36.0 paced Japanese,
  Chinese, Hindi and Arabic lines, and `to_plain` turned each pause into a space: `。ソース` read back
  as `。 ソース`. A skill that shows or compares the plain text (the news and custos-fallback tests did)
  saw text that differed from its dialog. A pause after a mark of such a script (`。！？।؟、，：；` and
  closing quotes) now adds no space; where the dialog wrote a space, it stays.

## 0.36.0

- **`thalovant_skillkit.compat`: use a kit name without making the skill unloadable.** A hub keeps
  the kit it imported at boot while it installs a newer skill, so a module-level
  `from thalovant_skillkit.ssml import SpeechStyle` against an older loaded kit raised
  `ImportError` and the skill stopped answering. `speech_style_or_none(**fields)` and
  `ssml_helper(name)` ask the *loaded* kit (so they also work when the files on disk are newer);
  `kit_attr`, `kit_version` and `kit_at_least` are the building blocks. No existing name changed.
- **`SPEECH_STYLE` pauses in every script the skills ship.** The sentence, comma, colon and
  semicolon marks of Japanese, Chinese, Hindi, Arabic and others (`。！？ ， 、 ； ： । ؟ ، ؛ ۔`) are
  marks without a space after them, so a line in `ja`, `zh` or `hi` was never paced (about 40
  of the weather skill's lines gained a pause). No space is added where the language wrote none.
- **`SPEECH_STYLE` no longer pauses inside an abbreviation.** `Dr. Smith`, `M. Dupont`, `St. Louis`,
  `J. R. Smith`, `9 a.m. on Monday`, `Nov. 9`, `am 9. November` and `9 – 5` are not sentence or
  clause ends; `It was 9 p.m. Then it rained.` still is.
- **`SpeechStyle(say_as=True)` (the default) wraps literal quantities in `<say-as>`.** A `14 h 30`,
  `7:30 pm`, `3,50 €`, `$12.50`, `23 °C`, `15 km/h`, `10 %`, `1er`, `3rd`, `1,200` or numeric date in
  a dialog is read with the language's own rules instead of the voice's text normalizer, which
  says "quatorze h trente", "trois virgule cinq euros" and "un deux cents". Only English, French,
  German, Spanish, Italian, Portuguese and Dutch (`ssml.SAY_AS_LANGUAGES`); a placeholder is
  wrapped only directly before `%` or `°C`. `auto_twin(template, style, lang=None)` takes the
  language; without it the pauses are all that is derived.
- **The validator names each mistake precisely.** A `<break>` with a negative time is "negative",
  not "needs a unit"; a `<prosody>` with nothing to change, a `<phoneme>` with an empty `ph` or one
  holding `[[`/`]]`, a `<say-as format>` on anything but a date or time, and a `<phoneme>` holding
  tags are reported. `<w role>` and `interpret-as` `letters` and `verbatim`, which phoonnx reads,
  are accepted.
- **Values lose what XML cannot carry.** A NUL or other control character in a value from a
  service made the whole line "not well-formed" and cost it its markup; `escape` and the helpers
  now drop them from the SSML (the plain words are unchanged).
- **Tests:** one parametrised matrix (`test/ssml_matrix.py`) of every construct, run against the
  kit alone and against phoonnx's own `parse_ssml` (CI job `ssml_phoonnx`, 1.96.2a2), plus
  synthesis through a real English and French voice when one is at hand.

## 0.35.0

- **Everything phoonnx can speak is something a skill can write.** `validate`, `check` and
  `markup` now accept `<prosody pitch>` (`+2st`, a percentage or a name), `<say-as>` with
  `cardinal`, `ordinal`, `fraction`, `unit`, `date` (+`format`), `time`, `currency`, `address`,
  `expletive` and `interjection`, `<phoneme alphabet="x-sampa">`, `<mark>`, `<amazon:effect>`
  (whispered, drc, soft, vocal-tract-length), `<amazon:auto-breaths>`, `<amazon:breath>` and
  `<amazon:domain>`. Other prefixed tags, `<audio>` and Hz pitches are still reported.
- **Helpers for each:** `cardinal`, `ordinal`, `fraction`, `unit`, `currency`, `address`,
  `interjection`, `expletive`, `as_date`, `as_time`, `phoneme`, `prosody`, `pitch`, `whisper`,
  `soft`, `compress`, `vocal_tract`, `breath`, `auto_breaths`, `mark`. Each refuses what a voice
  would not read, and its plain words are the written text.
- `SpeechStyle` gains `pitch` and `breaths`.
- The voice needs phoonnx with SSML support to speak them; on an older voice they are read as
  plain words, and the plain `utterance` is unchanged either way.

## 0.34.0

- **`SPEECH_STYLE`: pace a skill's replies without a `.ssml` twin per line.** A
  skill class sets `SPEECH_STYLE = SpeechStyle(rate=..., sentence_break=...,
  colon_break=..., dash_break=..., comma_break=...)` and `speak_dialog` sends
  `utterance_ssml` derived from the dialog line's own words (`ssml.auto_twin`).
  Rules read the template, never the filled-in values; a hand-written twin still
  wins for its line; without the attribute nothing changes. Skills that copied
  every line into a twin only to add pauses can delete the twins.
- `checks.redundant_twins(root, style)` reports twins the style already says.

## 0.33.0

- **The runtime group's service token reaches the platform's services.** A new
  module, `service_auth`, reads the token from the file named by
  `THALOVANT_SERVICE_TOKEN_FILE` and sends it as `Authorization: Bearer` to the
  seven shared services in namespace `thalovant` (`SERVICE_HOSTS`), and to no
  other host. `post_json`, `JsonServiceClient.post` and `ask_service` (so
  `knowledge_reply` too) add it; `request_headers` adds it when given the new
  `url=` keyword. Headers built for a service lose the token when sent anywhere
  else, `JsonServiceClient` keeps it off redirects, and a caller's own
  `Authorization` is left alone. Without the file nothing changes.
- **A 401 from a service is asked once more** when the token file then holds a
  different token (the file is also re-read whenever it changes). It does not
  count as an attempt, and the same token is never sent twice.
- **Skills that call a service with their own `requests` call** get no token
  until they pass `url=` to `request_headers`.
- **A Redis that lost its data no longer brings back records people deleted.**
  The import marker was kept only in the first backend, Redis. After a restart
  without persistence it was gone, so `load_all_with_legacy` imported the old
  document again into Redis and PostgreSQL, and an alarm deleted since the import
  came back. The marker is now written to every backend (PostgreSQL's first) and
  read from all of them: `done` in any one is done, and a backend without it is
  given it, which also repairs a marker PostgreSQL could not take at the import.
  `PostgresBackend.migration_finish` now inserts the row when PostgreSQL did not
  hold the claim (beside a Redis it never does). A backend that could not take the
  marker, or could not be asked, owes it: `save_changes` gives it the marker
  before anything else, and until it has it that backend takes no save (its part
  fails like any other, and the skill sends the change again), so a delete never
  reaches PostgreSQL before its marker. (CodeRabbit on #52.)
- **After Redis refuses the old document's key, PostgreSQL's copy is still read.**
  0.31.2 stopped the import for the life of the process at the first refusal,
  even when PostgreSQL had failed at the same moment, so the old records stayed
  out until a restart. A refusal now only stops the Redis read:
  `JsonStateStore.load(redis=False)` reads PostgreSQL alone, at most every five
  minutes, as for any store that has not yet given a document. Redis is still
  asked once. (CodeRabbit on #54.)
- **`JsonStateStore`'s PostgreSQL comes back after a failure.** A failed connect
  turned PostgreSQL off for the life of the store, and a connection PostgreSQL
  closed (a restart, a failover) stayed in use, failing every load and save. A
  connect that fails is now tried again after `POSTGRES_RETRY_SECONDS` (60 s), and
  a connection that fails a query is closed and replaced on the next call. A
  missing `psycopg` still turns it off, once.
- Docs: `docs/records.md`'s example now sets `self._records` before the first
  load, and its per-turn read sends a change an earlier save could not make
  before it reads that owner afresh (the read used to replace it in both lists);
  the guide no longer says Redis runs Lua. The 0.31.0 entry below said a failed
  save "leaves nothing half written", which was never true: it now says what a
  failed save can leave written.
- Docs: the README's Quickstart and the reference's `[testing]` install pinned
  0.31.1 through the 0.31.2 and 0.32.0 releases. A reader copying them got the
  kit that still runs Lua on Redis. Both now pin the release they ship in, and
  `test_the_documented_install_pins_the_version_this_is` fails when a version
  bump leaves them behind. (CodeRabbit on #22 found the same thing at 0.14.0.)

## 0.32.0

- **`RecordStore` no longer uses Lua on Redis.** A record changes in one `MULTI`, and a delete watches the owner's hash. Redis doesn't count a script's memory against `maxmemory`, so a login that can load a script can take down a shared Redis with one script, and every skill in a runtime can read this login. A limited Redis user now needs `MULTI`, `EXEC`, `DISCARD`, `WATCH`, `UNWATCH` and `HEXISTS`, and no longer needs `EVALSHA` or `SCRIPT LOAD`. **Grant the new commands before a runtime takes this version:** without them every save is refused and the skill keeps its change in memory.

## 0.31.2

- **`THALOVANT_RECORDS_REDIS_URL` on its own now switches `RecordStore` on.** The store
  took the URL after `enabled` had been decided, so a runtime with only this variable
  reported no database and every record skill stayed on its settings, with no warning.
- **A Redis user that may not read the old whole-document key is asked once.** The import
  retried every five minutes for the life of the process, with a warning and an entry in
  Redis's ACL log each time. A refusal now stops the retries for that process; an
  unreachable Redis is still tried again.

## 0.31.1

- **`RecordStore` can run under a Redis user that may touch only some keys.**
  `key_prefix` in the settings, `<PREFIX>_KEY_PREFIX` or `THALOVANT_RECORDS_KEY_PREFIX`
  (that order) replaces the leading `thalovant` of every Redis key: the records, the
  owner set and the import marker are `<prefix>:records:v1:<scope>:<key>:...`. A
  prefix is validated (segments of letters, digits, `_`, `.`, `-` joined by single
  colons, at most 200 characters); a bad one turns Redis off with one warning and
  leaves PostgreSQL working. Unset, the keys are exactly what 0.31.0 wrote.
  `THALOVANT_RECORDS_REDIS_URL` is one Redis URL for every record skill in a
  runtime (after `<PREFIX>_REDIS_URL`, before `REDIS_URL`).
- **A Redis that refuses (`NOPERM`, `WRONGPASS`, `NOAUTH`) is one warning, once.**
  It names the key prefix, the key pattern and commands the ACL needs
  (`REDIS_ACL_COMMANDS`) and the settings that move the keys; the skill falls back
  as before and `RecordStoreError.acl` is True on a save. Other failures still
  warn every time.
- Docs: `docs/records.md`, "Operators: running under a per-hub Redis user" (the
  OvosRuntime `$(VAR)` recipe, URL-escaping the password, the exact ACL).
- Not changed: the old `JsonStateStore` key stays `thalovant:<scope>:<key>` (a
  prefix there would orphan existing documents).

## 0.31.0

- **`RecordStore`: a person's records, kept one at a time under that person.**
  `JsonStateStore` keeps every owner's records as one document under one key and
  writes all of it back on each save, so two people, or two hub pods, saving
  together overwrote one another, and each pod's copy went stale. The alarm,
  reminder, timer and stopwatch skills all stand on it. `thalovant_skillkit.records`
  keeps a Redis hash per owner and a PostgreSQL row per record (both set: Redis is
  read, PostgreSQL keeps a copy and refills an emptied Redis), written by one Lua
  step or one transaction per record; `save_changes(before, after)` writes only
  what differs, by owner and id, and never touches another owner's records;
  `load_all`, `load_owner`, `splice_owner`/`replace_owner`, `owners`. The owner is
  hashed into every key and row (`owner_key`), so no label, "a" and "a:b", empty,
  unicode or enormous, can reach another's data; a record with no owner field
  lives in `_unowned`. It reads the same settings and environment as
  `JsonStateStore` (`redis_url`, `redis_sentinel_urls`, `database_url`,
  `<PREFIX>_REDIS_URL`, `REDIS_URL`, `<PREFIX>_DATABASE_URL`, `DATABASE_URL`,
  `<PREFIX>_STATE_KEY`): an operator changes nothing. With no database it returns
  None and writes nothing, and the skill keeps its settings. A write that
  cannot be made raises `RecordStoreError`; it can leave part of the change
  written (the other backend, or in Redis the records before the failure), so a
  skill keeps the snapshot of its last successful save and the next save sends
  the change again. *(Corrected after release: this said the write "leaves
  nothing half written".)*
- **The old document comes over once, and is left alone.** `migrate_legacy` (and
  `load_all_with_legacy`, the call a skill makes at its start) imports the
  whole-document records into the new layout: put only where absent, so anything
  newer wins; one pod claims the import (a claim not finished within five minutes
  may be taken over, the import being repeatable); the marker is set only after a
  document was read, so a legacy store that was merely unreachable is tried again;
  the old document is never modified or deleted.
- `testing.FakeRecordStore` is the real store over an in-memory backend for a
  skill's unit tests (diff saves, per-owner records, migration, and
  `backend.fail = OSError(...)` to rehearse a database that is down).
- A guide for skill authors: `docs/records.md` (the swap from
  `_state_store().save()` to `save_changes(before, after)`, the per-turn read of
  one owner, the migration call, how to look at a person's records in Redis and
  PostgreSQL, the limits).
- Tests: 89 in `test/test_records.py` run on memory, fakeredis (which runs the
  real Lua) and the real SQL over a sqlite adapter; with
  `THALOVANT_RECORDS_TEST_REDIS_URL` and `THALOVANT_RECORDS_TEST_DATABASE_URL`
  the same suite runs on a real Redis and PostgreSQL (CI starts both).

## 0.30.0

- **Python 3.11 is the floor.** The kit said 3.10 while every project it
  generates, the docs and the README's own quickstart said 3.11, and the floor
  kept Dependabot's security update for `filelock` red: all thirteen advisories
  against the 3.x line (GHSA-v4x8-3wr5-3wq8, high, and twelve beside it) are
  fixed in 4.2.1, which needs 3.11. `requires-python` is `>=3.11`, the `tomli`
  fallback is gone (`tomllib` is in the standard library from 3.11), the CI
  matrix runs 3.11, 3.12 and 3.14, and the classifiers say 3.11 to 3.14.

- **The lock takes `filelock` 4.2.9.** combo-lock 0.3.1, under ovos-utils, still
  requires `filelock~=3.0`, so the project's `uv.lock` overrides that one
  requirement (`[tool.uv] override-dependencies`), recorded in the lock's
  manifest. combo-lock's own suite gives the same result on 3.32.7 and 4.2.9,
  and this kit's suite runs on 4.x from the lock. The override governs this
  lock only: a `pip install thalovant-skillkit` still resolves filelock 3.x
  until combo-lock widens its requirement (forslund/combo-lock#28).

- **The fallback base answers the message it was given.** `handle_fallback`
  spoke with `self.speak(text)`, which finds the message it answers by walking
  the stack and speaks in `self.lang`; it now calls `speak_to(message, text)`,
  the kit's own advice for a reply from any thread, so the room that asked
  hears it in its language. A skill that overrides `handle_fallback` is
  unaffected. A test double that captured fallback replies by overriding
  `speak` should override `speak_to` (the `testing` harnesses listen on the
  bus and need no change).

- `fold_tight`'s docstring says what it keeps (ASCII letters and digits) and
  what that means for a non-Latin identifier; the display cards' `as_dict`
  methods carry docstrings; a test proves `layout_file` reads the layout
  beside the module that defines the skill's class, not only that it fails
  elsewhere. The `tokenizers<1` pin stays: model2vec 0.10.0 still calls
  `Tokenizer.get_vocab()` and tokenizers 1.0.0 is at rc3.

## 0.29.2

- **What the satellite would refuse is refused when the card is built, with a
  reason.** Three review findings on #47 that 0.29.0 shipped without: a layout's
  `data` accepted `NaN` and infinity (`json.dumps` allows them, the satellite's
  strict reader does not); a layout's `image` was not checked to be bytes, so a
  path raised `TypeError` instead of `CardError`; and a figure (`weather`,
  `item`) or a tap's `at` too large for a float raised `OverflowError` -- out of
  the builder, or out of the bus handler, which dropped the tap with a traceback.
  Each is now a `CardError`, and for the tap report, a report that is not
  believed.

- **A knowledge answer that is not a document is a failed request.**
  `ask_service` returned whatever JSON the service sent on the plain path; a
  list or a string reached `knowledge_reply`, which raised `AttributeError` on
  `.get` and failed the turn. It is now the `ValueError` the streamed path
  already raised for a malformed answer, and `knowledge_reply` reports an
  unavailable answer.

- The `check` notes that pointed at the empty `[fleet]` extra now say that
  `model2vec` is not installed, which the base install carries. The README's
  quickstart pins this release instead of 0.22.0 and shows `moments` and the
  lookup notice; the reference documents `moments`, the lookup notice and
  `ask_service`, `speak_to(display=)`, `layout(fullscreen=)` and the new
  refusals, and its `[testing]` pin follows the release. The publish workflow
  pins the artifact actions by commit, as every other step is. `uv.lock`
  follows the OVOS prereleases CI installs (ovoscope 1.12.1a1, ovos-workshop
  9.10.1a1, ovos-core 3.7.5a1), so `test_real_core_sends_a_twin_with_the_fallback_reply`
  passes from the lock as it does in CI.

## 0.29.1

- **A layout's text travels with every card.** 0.29.0 sent it inline the first
  time a hub process sent that layout and by hash afterwards, assuming one
  satellite. A hub serves many: on 2026-11-05 a probe asking the weather took
  the one inline copy of the forecast layout, and the Mark II, asking a minute
  later, got a hash it did not have and drew the words with `layout_missing`.
  `Card.as_dict()` now always carries `rfw` with `sha256` (at most 64 KB, a few
  KB in practice); the satellite still keeps layouts by hash.
  `forget_sent_layouts()` stays as a no-op for 0.29.0 callers.

## 0.29.0

- **A skill can show something on a satellite with a screen.** `display` builds
  a card -- `text`, `list_card`, `weather`, `media`, or a `layout` of the
  skill's own from `gui/thalovant/<name>.rfwtxt` -- and `display.showing(card)`
  puts it in `meta["display"]` of every reply spoken inside the block;
  `speak_to(..., display=card)` and `speak_varied_dialog(..., display=card)`
  take it directly (`speak` and `speak_dialog` keep OVOS's signatures). The
  satellite's sizes are checked when the card is built, so a card it would
  not show raises `CardError` here. A layout's text travels once per process
  and by hash afterwards. A tap on a card's button comes back as
  `thalovant.display.action`; `add_display_action_handler` delivers it as a
  `display.Tap` for this skill's cards only.

- **A locale's written rules no longer overrule the clock or the relative day.**
  `time_text(..., written=True, rules=...)` with a rule set that carries only the
  am/pm markers fell back to CLDR's short clock, which is the locale's own 12- or
  24-hour preference: an English 24-hour request came back as "10:18 p.m." and a
  French 12-hour one as "22:18". The short clock is now used only when it keeps the
  asked-for cycle (so Korean still writes "오후 10:18"); otherwise the fallback is
  `HH:mm` or `h:mm a`. `date_text(..., written=True, rules=...)` returned an
  absolute rule-formatted date even for today and tomorrow; those now keep
  "today"/"tomorrow" unless the caller passes `relative=False`, as the docstring
  says. Yesterday still takes the rules.

- **A malformed stream event is a failed request, not a crash; an unknown one is
  skipped.** 0.27.0 checked each line's shape but let an `event` it did not know
  through, and the reader then took it for an error and raised `KeyError` on its
  missing `detail`, which `knowledge_reply` does not catch, so the turn failed. An
  event of a kind the kit does not know (`progress`, or `Answer` in another case) is
  now skipped and the answer that follows is still read, so a service that adds an
  event never costs an older kit its answers. A source, answer or error without the
  fields it needs, an error whose `status` is `true` or `false`, a line that is not
  an event and a stream that ends without an answer are a `ValueError`, which
  `knowledge_reply` turns into an unavailable answer.

- `uv.lock`: certifi 2026.7.22 to 2026.10.19 (#45, Dependabot).

## 0.28.0

- **No more silent seconds, and no guessing how long to wait.** 0.27.0 named the
  source that answers, but waited a fixed half second after hearing it in case the
  answer followed at once, and said nothing at all while the providers were still
  being asked. The service now says whether a slow step (translating the answer, or
  the model writing it) follows the source it announces, and both are known before
  they start (thalovant/thalovant-knowledge-service#167):
  - a slow step follows (`pending: true`): "From Wikipedia…" the moment the source
    is known, about 0.5 s in, instead of 0.5 s later;
  - none follows (`pending: false`): nothing, the answer is on its way;
  - an older service that does not say: the half-second wait of 0.27.0, as before.
- **"Looking it up…" when nothing has come back after `WORKING_DELAY` (1.2 s).** A
  provider that is slow to answer left the visitor with a blank chat for as long as
  it took, and there is nothing true to name until a source is chosen, so this line
  names nothing. It is said once per turn, and the source is still named after it
  when one is announced. It also covers a service that does not stream at all.
- `ask_service` reads the reply on its own thread and the calling thread decides when
  to speak, so a reply that is slow to send its first byte no longer blocks the notice.
- `working_text(lang)` is the localized line, in the eleven hub languages.

## 0.27.0

- **The notice names the source that answers, not a list of those asked.** 0.26.0
  said "Checking Wikipedia and DuckDuckGo…" after 0.6 s, which named sources that
  did not answer and, for a research question, five of them. The knowledge service
  now says which source it has chosen as soon as it has (it is known before the
  answer is translated and written, which is where the seconds go), and the visitor
  is told "From Wikipedia…" only when the answer is still not there `NOTICE_DELAY`
  (0.5 s) after that. An answer that follows at once, one from the cache and one
  that needs no provider say nothing first. Needs the service from
  thalovant/thalovant-knowledge-service#166; against one without it the request is
  answered in plain JSON, as before, and nothing is said.
- `ask_service(...)` is the one place a skill posts a question to the service. It
  asks to hear the source when a notice is open, reads the stream, and raises what
  `requests` raises, so `knowledge_reply` and a skill with its own request use the
  same code. An `error` line after the source carries the status the plain reply
  would have had, so a 404 is still "no answer".
- `provider_name(id)` gives the name a visitor knows a provider by, and
  `notice_text(lang, provider)` the localized line. The line is now one source
  ("From {source}…", "Selon {source}…", …) in each of the eleven hub languages.
- `run_noticing` is deprecated and only runs its work: it was the 0.26.0 way for a
  skill with its own request, and the skills written for it still import and answer.
  Use `ask_service`.

## 0.26.0

- **A slow lookup says where it is looking.** A question put to the knowledge
  service takes a few seconds, because the service asks its providers in
  parallel and waits for the good ones, and the chat stayed blank (a voice
  device, silent) for all of it. A skill now opens `lookup_notice(speak)` where
  it has the message to answer, and when a knowledge call under it takes longer
  than `NOTICE_DELAY` (0.6 s) the visitor is told "Checking Wikipedia and
  DuckDuckGo…" while the request carries on. A quicker lookup says nothing, and a
  turn says it once however many lookups it makes. Research mode names the
  paper sources too (OpenAlex, Crossref, arXiv).
- `knowledge_reply` does this on its own request, so a skill that already
  calls it only has to open the notice. A skill with its own request wraps it
  in `run_noticing(work, lang=..., mode=...)`. With no notice open, neither
  changes anything.
- The notice has a line in each of the eleven languages the public hubs serve
  (`shared_dialog/<lang>/dialog/knowledge.notice.dialog`; any other language
  reads the English one, joined with English punctuation). It sits beside
  `locale/`, not in it: every folder there is a matching language and must
  declare a matching rule.
- `LookupNotice.names(provider)` says whether the notice already named a
  source, for a skill that cites where its answer came from and would otherwise
  say it twice. The service's `web-search` counts as DuckDuckGo.

## 0.25.0 (unreleased)

- **Folding keeps the marks that spell a letter.** `strip_accents`, and with
  it `fold`, `fold_spaces` and `fold_words`, dropped every combining mark. That
  is right for an accent and wrong where the mark is the letter: the Hindi
  virama went ("क्रिकेट" folded to "करिकेट"), the Thai tone marks went ("โป้"
  and "โป๊" folded to one word) and so did the kana voicing marks ("何かある"
  and "何がある"). `fold_words` then cut every Hindi and Thai word at its
  vowel signs, which `\w` does not match: "खेल समाचार" became "ख ल सम च र", so
  no Hindi news topic matched. Marks in the Brahmic and South-East Asian
  scripts (Devanagari, Bengali, Gurmukhi, Gujarati, Oriya, Tamil, Telugu,
  Kannada, Malayalam, Sinhala, Thai, Lao, Tibetan, Myanmar, Khmer and their
  neighbours) and the kana voicing marks now stay, on both sides of every
  comparison. The nukta still folds: Hindi writes "दरवाज़ा" and "दरवाजा" for one
  word, and the fleet lists both. Latin, Greek and Cyrillic diacritics, Arabic
  harakat and Hebrew niqqud fold as before.
- Over the fleet's 217,587 vocabulary, intent and entity lines, the three
  functions return the same bytes as 0.24.2 in 64 of 68 languages. The four
  that change are hi-IN, th-TH, ja-JP and one ko-KR line that contains Gurmukhi.
  Lines that folded identical without being the same line: hi-IN 217 to 90
  under `fold_words` (what is left differs only by a nukta or by punctuation),
  th-TH 20 to 10, ja-JP 14 to 12 (punctuation only).
- **`contains_term` treats a kept mark as part of the word.** The word-start
  rule used `\w`, so a Hindi term could start or end beside a vowel sign in the
  middle of a word: "क" claimed "किताब". `text.WORD_CHAR` is the character class
  to use instead of `\w` over folded text, and `text.KEPT_MARKS` the marks it
  adds.

## 0.24.2 (2026-10-03)

- **The model download skips the hubs' encoder.** intent-corpus now publishes
  the prototype encoder the hubs match with under `encoder/` in the same Hub
  repository as the fleet classifier. The check reads only the classifier at
  the root, so `resolve_model` leaves `encoder/` out and every skill's CI keeps
  downloading what it did before, not another 120 MB.

## 0.24.1 (2026-10-03)

- **The classifier check reads the model's own threshold per language.**
  intent-corpus now measures, per language, the confidence at which no more
  than 1 % of held-out sentences would be reported as another skill's, and
  publishes it in the model's `training.json` (`thresholds`). `check
  --fleet-only` uses it: French and German come out at 0.96, so a French
  sentence the model gives another skill at 0.95 is no longer reported. A
  model without the key keeps the shared 0.9, and an explicit threshold still
  applies to every language.

## 0.24.0 (2026-10-03)

- **Intent lines expand the way OVOS expands them.** `intents.expand` now
  hands the line to ovos-spec-tools, the expander the engines call, instead of
  a parser of its own that knew `(a|b)` and nothing else. `[x]` and `[a|b]`
  are optional, and `<name>` stands for the lines of `<name>.voc` in that
  language (`intents.vocabularies`). The fleet corpus is built with these
  functions, and it carried 3,513 sentences with a literal `[` in them (home
  3,263, volume 249) and 266 volume sentences with a literal `<level>`, so the
  duplicate check never compared home's or volume's real sentences. Rebuilt
  with this release, home publishes 18,161 sentences instead of 13,442 and
  volume 6,903 instead of 1,926, and one cross-skill duplicate appears: oc-FR
  "mai fòrt", in joke-garden and volume.
- A line OVOS refuses now raises `MalformedTemplate` from `expand` (it used to
  pass through unexpanded), and publishes no sentence from `intent_lines`:
  OVOS skips it, so the fleet does not hear it either.
- **`check` fails an intent line OVOS skips**, with `file:line` and what to
  write instead: brackets that do not pair, a line that is only a `{slot}`, a
  `<name>` with no `.voc`, a `|` outside a group, and the other malformed forms
  of OVOS-INTENT-1 section 3.6. The verdict is ovos-spec-tools' own. Every
  locale directory is read, and the check also runs under `check --fleet-only`,
  the gate every skill's CI runs. On the fleet today it fails date-time (fi-FI,
  hu-HU), weather (et-EE, lt-LT, vi-VN) and source-scout (az-AZ, eu-ES, ja-JP,
  ko-KR); each has a pull request that fixes the lines.
- A pipe outside a group is refused on ovos-spec-tools 1.13, which the hubs
  pin, as it is on 1.14, which refuses it itself, so both read the same lines.
- ovos-spec-tools logs a warning for each `(word)` group it folds to `word`.
  The kit filters that one warning out while it expands, so `check` does not
  print one for each such line in the fleet.

## 0.23.0 (2026-10-01)

- **Tables move out of `vocab/`.** A `canonical|alias|alias` line in a `.voc`
  no longer loads: ovos-spec-tools 1.14 expands every `.voc` line by
  OVOS-INTENT-1, where a `|` outside `(a|b)` is an error, and ovos-workshop
  9.8.9 expands every `.voc` under the locale tree when a skill registers an
  intent with a vocabulary blacklist, so one such line stops the skill
  loading. A table the skill parses itself now lives in
  `locale/<lang>/tables/<name>.table`. The locale check reports any `.voc`
  line with a pipe outside a group, and runs the collapsed-alias check on
  `.table` files as it did on `.voc` ones.
- `new` no longer writes a CI step that dispatches `skill-merged` to the
  intent corpus. It needed a personal access token that no skill repository
  holds, so it only ever printed a warning; the corpus rebuilds hourly on its
  own.

## 0.22.0 (2026-09-26)

- **Speech markup.** A reply can carry SSML as `utterance_ssml` beside the plain
  `utterance`, which keeps plain words and never a tag. thalovant-voice 0.7.3
  reads it; the Android app and the Kotlin SDK say the plain words.
- A dialog gets markup from a twin: `locale/<lang>/dialog/<name>.ssml` beside
  `<name>.dialog`, line for line, with the same `{placeholders}`.
  `speak_dialog`, `speak_varied_dialog`, `dialog` and the fallback base draw one
  line and send both forms of it, with the values escaped in the SSML. A twin is
  optional in every locale and never borrowed from another one. The name is
  `.ssml` and not `.ssml.dialog` because OVOS reads every `.dialog` as a plain
  template and raises on a `<break/>` in one.
- `thalovant_skillkit.ssml` builds markup in Python: `say`, `pause`, `spell`,
  `digits`, `telephone`, `foreign`, `emphasis`, `sub` and `markup`. Each returns
  a `Speech`, a `str` of the plain words that also carries the SSML. Passed as a
  dialog value, a `Speech` marks up that value in a dialog with no twin, in every
  language. Plain strings are escaped, so text from a user or a service never
  becomes markup.
- The kit's bases override `speak` and `speak_dialog` with OVOS's own signatures.
  Without markup they hand the call to OVOS unchanged. With markup they send the
  message OVOS would send, with the same context, meta, language and wait, and
  `utterance_ssml` added. `speak_to` sends a `Speech` the same way and gains
  `wait`.
- SSML written into a plain string is moved to `utterance_ssml` before it is sent,
  and logged once per skill, so no tag reaches a client that shows `utterance`.
- `check` validates every twin: well-formed, only the tags Thalovant voices
  render, the same placeholders and the same words as its plain line, and as many
  lines. A plain `.dialog` may not hold SSML tags. The rule also runs under
  `check --fleet-only`, the gate every skill's CI runs. The fleet's 24 skills
  have no twins and no tags in their dialogs, so all of them pass unchanged.
- A region in `regional.json` that rewords a dialog without its twin no longer
  inherits the base locale's twin for that dialog.
- `FakeBus.spoken_ssml()` and `CapturedTurn.spoken_ssml` expose the markup sent
  with each sentence, lined up with `spoken`.
- Markup written as a whole `<speak xml:lang="...">` document, in a twin or a
  string, gets one root when it is sent: the language becomes a `<lang>` inside
  it. It used to be nested in a second `<speak>`, which SSML forbids. Found by
  review on this release.
- `speech_topic()`, which `speak_to` and the markup path both use, now calls the
  installed `OVOSSkill.speak` once on a stand-in skill and uses the topic it
  emitted. It no longer infers it from what the workshop module imports. Checked
  on ovos-workshop 8.0.0 (`speak`, with ovos-spec-tools 1.13 installed beside it),
  9.8.6a2 and 9.8.9a2 (`ovos.utterance.speak`). This closes the review finding on
  0.21.0.

## 0.21.1 (2026-09-25)

- `speak_to` asks the installed workshop's skill module which topic its own
  `speak()` emits on, instead of assuming the spec topic whenever the spec
  package is importable. Workshop 8 forwards on legacy `speak` even with
  `ovos-spec-tools` installed beside it, and a reply on the other topic is a
  reply nobody hears. Found by review on 0.21.0.
- `speak_to` checks for a bus before building the message, so a reply that
  cannot be sent fails first and builds nothing.

## 0.21.0 (2026-09-25)

- Add `self.speak_to(message, text, *, lang=None, expect_response=False,
  written=None, meta=None)` on every SkillKit base, and `speech.speak_to(skill,
  message, text, ...)` for skills on other bases. It forwards the message you
  were given, so the reply keeps that message's session and reaches the room
  that asked, in that message's language. Every game in the fleet and the quiz
  tutorial were building this message by hand; `self.speak` cannot do it,
  because it walks the call stack for a message and speaks in `self.lang`.
- `moments.speak_with_written` now builds its message through the same
  primitive, which means it speaks on the installed workshop's spec topic
  (`ovos.utterance.speak`) instead of the legacy `speak` when the spec
  package is present. The fallback for a test skill without a bus is unchanged.

## 0.18.0 (2026-09-22)

- Share bounded network reads, context-local reply deadlines and per-URL failure
  cooldowns through `RequestBudget` and `JsonServiceClient`. Requests are attempted
  once; skills choose their unavailable reply. Existing `post_json` is unchanged.
- Add `PeriodicWorker` for cancellable background refresh, `JsonStateStore` for
  the household skills' existing Redis/PostgreSQL format, and a conversational
  Common Play base that preserves native OVOS playback and conversation hooks.
- Make startup requirements independent of runtime requirements through optional
  base-class flags, so online skills can load and offer an offline fallback.
- Add bounded caches for bundled file inventories and combined locale resources,
  with explicit invalidation. These store filenames and text, never audio bytes
  or user replies. Add `ShuffleBagPool` and `speak_varied_dialog` for varied sounds
  and translated replies without copied selection bookkeeping.
- Document adoption, cache lifetimes, failure behavior and performance measurement.
  Optional storage drivers remain lazy imports; no new base runtime dependency.

## 0.17.0 (2026-09-22)

- **A conversational base now answers the converse ping instead of raising.**
  ovos-workshop 9 made `can_converse` an abstractmethod whose body is
  `raise NotImplementedError`. Nothing enforces it -- `OVOSSkill` is not an
  ABC -- so a skill that overrode `converse()` and not `can_converse()`
  loaded perfectly, answered no `<skill_id>.converse.ping`, and its
  `converse()` was never called once. From the outside it reads as a skill
  ignoring the answer to its own question.

  `thalovant-skill-alarm` 0.1.17 shipped exactly that and was caught on a
  real phone. `thalovant-skill-reminder` and `thalovant-skill-custos-shadow`
  both inherit these bases and were in the same state; they pick this up
  with no change of their own, since both allow a newer skillkit.

  True is the honest default: it is what ovos-workshop 8 did, and every
  skill here is written for it, opening `converse()` with its own guards. A
  skill should still override with a cheap, pure probe where it can.

## 0.16.1 (2026-09-21)

- **Hold `tokenizers` below 1.x.** `model2vec` asks for `tokenizers>=0.20` with
  no upper bound, and `tokenizers` 1.x dropped `Tokenizer.get_vocab()`.
  `model2vec` 0.9.0 -- the newest there is -- calls it twice
  (`model.py:54` and `:72`), so any install that resolves to 1.x raises
  `AttributeError: 'tokenizers.Tokenizer' object has no attribute 'get_vocab'`
  the moment the fleet check loads a model.

  Only pre-releases of 1.x exist today (`1.0.0rc1`, `rc2`), so it bites
  anything installed with `--pre` and nothing else -- which is how it was
  found, in the documentation site's tutorial job. It stops being selective
  the day 1.0.0 goes stable, and then it is every install, including the hub
  runtime. Lift the bound when `model2vec` supports 1.x.

## 0.16.0 (2026-09-20)

- Add `ThalovantConversationalFallbackSkill`: a fallback skill that can also
  finish what it started. `converse()` on `ThalovantFallbackSkill` was dead
  code -- the converse plumbing (`activate`, `deactivate`, the
  `ovos.converse.ping` acknowledgement) lives on ovos-workshop's
  `ConversationalSkill`, and a skill only answers that ping when its
  `skill_id` is in `session.converse_handlers`, which a class without
  `activate()` can never arrange.

## 0.15.0 (2026-09-19)

- Add `thalovant-skillkit locales [directory] [--write]`: generate complete OVOS
  resources from a shared language and explicit regional overrides. The default
  only checks; normal `check` also detects missing or stale generated resources.
- Keep regional authoring offline and out of the request path. Validate source
  languages, paths and placeholders before writing; preserve existing base locales
  and report obsolete files instead of deleting them.
- Document regional translation provenance, native intent compatibility, and
  the difference between inherited wording and a reviewed local translation.

## 0.14.0 (2026-09-19)

- Resolve regional language tags through shared OVOS/CLDR language and script
  relationships. Exact overrides and parent tags win; reference locales replace
  alphabetical selection. Missing regional files try compatible translations
  before the configured default. `matching_langs` exposes this chain without
  an unrelated default. Resource selection never changes the session language.
- Preserve BCP-47 script, extension and private-use subtags when normalizing
  messages. Partial regional vocabularies and literal intent examples inherit
  their language's phrases without mixing unrelated languages into intent matching.
- Declare the language matcher dependencies explicitly and document regional
  overrides, speech-language preservation and script/translation boundaries.
- Accept repeated-digit numbers such as `11` in vocabulary checks. Document a
  file-local `# skillkit: literal-alias <text>` exception for words with natural
  repetition; other aliases on the same line are still checked.

## 0.13.0 (2026-09-18)

- `check` now reports a translated `.voc` alias that swallowed the list it
  belonged to. A line is `canonical|alias|alias|...`; a translator handed the
  aliases as one unit answers with one string, joined by a comma, by a space or
  by nothing at all, and the line then offers one long alias nobody would say.
  Found live: every non-English locale of the reminder and alarm skills had lost
  its repeat cadences this way, so "remind me every day" was recurring in English
  and a silent one-off in thirty other languages. The two tells are a comma and
  the same words twice running, in the target language's punctuation as well as
  English's. Counting fields is deliberately not one of them:
  French weather has no abbreviation for Monday, and a count calls all seven of
  its weekdays broken.

## 0.12.0 (2026-09-13)

- Add opt-in session-filtered captured turns and decoded audio records for
  testing speech, queued sound bytes and Stop routing across speakers. Existing
  unfiltered capture and speech behavior is unchanged.
- Add `selection.ShuffleBag` for non-repeating sounds or dialog, with independent
  state, seeded randomness and explicit previous-choice avoidance per speaker.
- Gate pull requests and publication on installing the built wheel in a fresh
  environment, generating skills and testing their installed packages outside
  the source checkout.

## 0.11.3 (2026-09-13)

- Fix the generated English and French test phrases to pass the question-only
  gate introduced in 0.11.2. Generated tests also reject room chatter, including
  when it contains a topic keyword. SkillKit's CI now creates projects with
  ordinary and question-word names and runs their tests.
- Reuse the embedding model and classifier across languages within each fleet
  check. A later check loads fresh artifacts; empty comparisons load no model.
- Restore the corpus round-trip assertion for both repository identity and SHA.

## 0.11.2 (2026-09-13)

- A generated skill's `can_answer` goes through `claims()` before its keyword
  test, and the generated class sets `QUESTIONS_ONLY = True`, so the gate
  applies to new skills as well as to the ones that set it by hand.

## 0.11.1 (2026-09-13)

- Add `ThalovantFallbackSkill.QUESTIONS_ONLY`, `asks()` and `claims()`: a fallback
  that sets the flag considers only sentences that ask something, by the
  language's own question words (thalovant-languages 0.3.0). Measured on
  2026-09-12, keyword nets answered room chatter that merely held a word.

## 0.11.0 (2026-09-13)

- Add `bus.wait_for_response` for requests sharing a response topic: explicit
  correlation predicate, one finite timeout, and listener cleanup on success,
  timeout or error. Used by live Custos queries and persona rewrites to isolate
  simultaneous callers without serializing them.
- Generated CI now rebuilds a wheel from its source distribution and checks
  both artifacts against source resources, catching files missing from releases.
- Add cached `SkillResources.matches_literal_intent` so fallback skills can
  recognize their own concrete localized examples without broad keyword gates
  or treating slot/alternative patterns as literal phrases.

- Expand the README into a verified installation-to-package walkthrough and
  add an API/CLI reference for released 0.10.0 behavior. Clarify locale fallback,
  session ownership, test isolation, check limitations, and service outcomes.
- Correct inline API documentation without changing runtime behavior.

## 0.10.0 (2026-09-12)

- Add an opt-in `SessionStateStore` with bounded capacity, monotonic expiry,
  per-instance locking, snapshot iteration, and identity-checked removal.
  Session identity and game rules remain the consumer's responsibility.
- Add optional OVOS/OvoScope integration helpers for isolated XDG/settings,
  native scheduler fixtures, guaranteed teardown, completed conversation
  capture, and propagation of the originating session's latest state.
- Keep the known OvoScope capture-finalizer workaround explicit and limited to
  the affected version combination. Existing recording test doubles remain
  unchanged.
- Add offline `check-artifacts` CLI and API validation of wheel/sdist resources,
  bytes, metadata identities, archive paths, duplicates, and optional inventory
  counts. Preserve the existing fast source-contract checks.
- Add dedicated CI jobs exercising optional integration helpers. Keep text and
  locale performance checks independent from opt-in stateful storage.
