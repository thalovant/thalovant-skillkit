# Frequently asked questions

## How does a skill ask a question and handle silence?

Use `ask.Asker` ([ask.py](thalovant_skillkit/ask.py)): `ask` flags the line and sends the likely answers, `Patience` says one reminder and then a closing line, `answered` ends it. Read the reply with [answers.py](thalovant_skillkit/answers.py). See [docs/reference.md](docs/reference.md#questions-and-answers).

## Why does my German skill get no "take your time"?

`ask.line` has English and French only, and returns None for other languages instead of speaking English. Give `Patience` a line from your own dialogs.

## Where does `RecordStore` keep a person's records on a private skill set?

On a tenant's runtime (a private skill set, where Skill Studio skills run), the platform gives no login to the hub Redis that every hub shares: that runtime runs code the tenant chose. thalovant-api renders `THALOVANT_RECORDS_API_URL` for it, and from 0.39.0 the store keeps its records through the API (`ApiBackend` in [records.py](thalovant_skillkit/records.py)) with the runtime's token from its netrc, when the settings and the environment name no Redis and no PostgreSQL. The API decides who may touch what from the token: its own workspace, the Skill Studio skills attached to its own skill set, the connections its hubs serve and everyone's bucket. A read that fails answers None and the skill keeps its settings, as before. The contract is in [docs/records.md](docs/records.md#tenant-runtimes-the-records-api); the tests are [test_records_api.py](test/test_records_api.py), and the whole record suite of [test_records.py](test/test_records.py) also runs on the API backend against a stand-in of the API.

## Why can a declined play request finish without an answer?

A broad music intent may decline a request that belongs to another skill. `ThalovantSkill.pass_on` calls `handback.hand_back` to replay the request with the music skill excluded for that turn. The receiver must listen on the topic being emitted. The 0.38.1 compatibility fix in [handback.py](thalovant_skillkit/handback.py) uses the loaded core's topic instead of relying on legacy bus translation. The 0.38.2 correction also reverses the matched intent’s reply envelope into a new request envelope, so the next dispatch’s reply targets the original caller. Request IDs and the explicit copied session remain intact. [Regression tests](test/test_handback.py) cover modern and old cores and standalone skill processes.

## Does this disable the music skill or change routing priority?

No. The existing access check and the copied session's per-turn blacklist remain the same. No global skill setting or intent order changes.

## Why is a `>` or `<` at the end of a line not said with the number on the next line?

Since 0.46.1 the cleaner (`safety.speakable`, `safety.strip_markup`, `ssml.strip_tags`; core in [_outside.py](thalovant_skillkit/_outside.py), `_scan_after`) reads a comparison sign only with a number on the same line. "A >" followed by a new line and "5 B" is said "A 5 B": the sign goes, as any angle bracket does, and no "greater than" is added. `≤` and `≥` differ in one case: `speakable` and `strip_tags` give one line, and a `≤` left at the end of a line is then read with the number that follows it. `strip_markup` keeps lines and leaves it as written. See "Comparison words" and step 4 in [docs/reference.md](docs/reference.md).

## Why does part of a path stay after a `www.` address in Chinese, Japanese, Korean or Thai text?

`speakable` removes a `www.` address with its port and path. In scripts that put spaces between words (Cyrillic, Greek, Arabic, Devanagari and the like) the path may hold letters of that script since 0.46.1: "www.example.com/документы" goes whole. In Chinese, Japanese, Korean, Thai, Lao, Khmer and Myanmar text the next sentence is written against the address without a space, so the cleaner cannot tell a path from prose and stops the path at the first such letter: "详见www.example.com/abc了解" is said "详见 了解", and "www.example.com/文档" leaves "文档". The address itself always goes. See step 5 in [docs/reference.md](docs/reference.md) and [AUDIT.md](AUDIT.md).

## How does a skill on a shared hub reach a household's Sonos, Jellyfin, Music Assistant or Home Assistant?

It asks the hub's home router with `connector.ConnectorLink` ([connector.py](thalovant_skillkit/connector.py)): `link.ask(message, "sonos", "pause", args)` puts `thalovant.connector.request` on the bus, forwarded from the utterance, and waits for `thalovant.connector.routed` and `thalovant.connector.response`. Check `device.link_allowed(message.context, "sonos")` first and hand the sentence back when it says no. `ask_home` does the same in Home Assistant's own dialect (`thalovant.home.*`). See [docs/reference.md](docs/reference.md#thalovant_skillkitconnector-asking-the-home-through-the-router). The module is new in 0.46.0.

## Can one household hear another household's answer?

No. Each request has its own id of 128 random bits, and an answer is taken only when it names that id and the router's stamp names the same id and the session that asked. Two households that ask the same thing at the same moment with the same session id each get their own: `test_two_households_with_the_same_session_and_the_same_request_each_get_their_own` in [test_connector.py](test/test_connector.py). The link keeps nothing about a household between requests.

## What is the difference between `hub_error` "timeout", `TIMEOUT` and `UNROUTED`?

`hub_error == "timeout"` is the router's own answer: the home did not answer within the router's 12 seconds. `Outcome.kind == TIMEOUT` is the skill's own wait running out (13.5 seconds after `routed`) with no word from the router. `UNROUTED` means nothing said `routed` within 3 seconds: the hub's router is out of reach, which is not the household's link being down. After any of the three the request may still have been carried out.

## Why does `ask` come back `unrouted` or `not_available` in my test?

`FakeRouter` needs a bus that delivers: `testing.DeliveringBus` or the bus of `skill_harness`; `testing.FakeBus` only records, so nothing answers and the outcome is `unrouted`. The link calls `emit` on a thread of its own (0.46.1), so a handler on `DeliveringBus` runs there, not on the thread that called `ask`. `not_available` means the request was not forwarded from an utterance the router stamped: build the utterance with `FakeRouter.stamped(...)`. The real router refuses such a request the same way.

## Can a bus that lost its connection block my handler in `ask`?

Not past the link's own waits. A bus client that says it is not connected is sent nothing, and the outcome is `unrouted` at once. A request is handed to the bus on a thread of the link's own, so when the connection drops at that very moment the bus client holds that thread, not your handler: the handler gets `unrouted` after `routed_wait` (3 seconds), and `close()` ends it sooner. Until the bus lets go of that request (20 seconds with the client the kit locks), every other request on the link is `unrouted` at once and is not sent. The held request may still go out if the client reconnects in that time, so do not say that nothing happened. It goes out as it was asked: since 0.46.3 the link keeps its own copy of the arguments, so you may fill the same dictionary again for the next request. A link never has more than `max_in_flight` threads inside the bus (4), also when a send stays there after the router answered, which a later listener can cause on a bus that delivers in the emitting thread: past that, a request waits for one to come back within `routed_wait` and is `unrouted` otherwise. Since 0.46.1; before, the handler was held for those 20 seconds ([AUDIT.md](AUDIT.md)).

## Why is the fifth request `busy`?

A handler that asks is blocked on a thread of the bus client's handler pool until its answer, and the answers are delivered by the same pool. `MAX_IN_FLIGHT` (4) bounds the waits of one `ConnectorLink`, so that one skill cannot take every thread. The pool is shared by every skill of the process, and the cap is not: the links of several skills together can still fill it, and answers then wait until a wait runs out (the first limit in [AUDIT.md](AUDIT.md)). Pass `max_in_flight=` to `ConnectorLink` on a runtime with a larger pool.
