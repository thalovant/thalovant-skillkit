# SkillKit reference

Practical contracts for the released Python API and CLI. Start with the
[README](../README.md) for installation, [Writing a Skill](https://docs.thalovant.com/developers/writing-a-skill/)
for base-class choice, or the [SkillKit tutorial](https://docs.thalovant.com/developers/skillkit-tutorial/)
for a complete skill. Source links below contain the full signatures. OVOS owns
intent dispatch, session identity, speech, playback, scheduling and lifecycle hooks.

## Tested OVOS environments

Use `pip install --pre thalovant-skillkit` for the current OVOS prerelease stack.
The fleet also tests Workshop 8 separately with `ovos-workshop==8.0.0` and
`setuptools<81`: its older OVOS Plugin Manager imports `pkg_resources`, which
setuptools 81 removed. This is an upstream legacy dependency constraint, not a
requirement for current OVOS or the artifact checker. Use a separate environment
when testing that combination.

## Messages and text

Import these helpers from `thalovant_skillkit` or
[`thalovant_skillkit.message`](../thalovant_skillkit/message.py).

| Helper | Result and lookup order |
|---|---|
| `utterance(message)` | First nonblank string in `data.utterance`, `phrase`, `text`, `query`, then `data.utterances`; trimmed, or `""`. |
| `utterances(message)` | All nonblank strings in that order, trimmed and deduplicated. |
| `message_lang(message, fallback="en-US")` | First truthy `data.lang`, `context.lang`, `context.session.lang`, fallback, then `en-US`; standardized language tag. A value on the message that is not a string, or is longer than 64 characters, is ignored. |
| `data_of(message)`, `context_of(message)` | The existing dictionary, or `{}` for a missing/non-dictionary value; not a copy. |
| `session_of(message)` | The existing `context.session` dictionary, or `{}`. Does not create or resolve an OVOS Session. |
| `context_value(message, *keys, default=None)` | For **each key in order**, check context then data. Skip `None`, `""`, `{}` and `[]`; preserve `False` and `0`. |
| `location(message)` | `context.location`, then `data.location`, if the selected value is a dictionary; otherwise `None`. No session/geographic/timezone lookup. |
| `standardize(lang)` | Normalize language tags, preserving supplied region/script where supported; an absent value becomes `en-US`. |

Base classes expose `self.utterance(message)`, `self.lang_of(message)`,
`self.context_of(message)` and `self.location_of(message)`. `lang_of` uses the
skill's language as its fallback. These helpers read messages; they do not
change the originating speaker's language or location.

```python
from thalovant_skillkit import context_value, message_lang, utterance
from thalovant_skillkit.testing import message

msg = message("  bonjour  ", lang="fr-FR",
              context={"session": {"lang": "en-US"}, "enabled": False})
assert utterance(msg) == "bonjour"
assert message_lang(msg) == "fr-FR"
msg.data["lang"] = "pt-BR"
assert message_lang(msg) == "pt-BR"
assert context_value(msg, "enabled", default=True) is False
```

[`text.py`](../thalovant_skillkit/text.py) supplies `fold`, `fold_spaces`,
`fold_tight`, `fold_words` and `strip_accents`. An accent goes (Latin,
Greek and Cyrillic diacritics, Arabic harakat, Hebrew niqqud); a mark that
spells a letter stays (the Brahmic and South-East Asian scripts, the kana
voicing marks), except the nukta. A pattern over folded text says
`text.WORD_CHAR` where it would say `\w`, so a Hindi vowel sign counts as part
of its word. Use
[`contains_term(text, term, lang)`](../thalovant_skillkit/vocab.py) or
`matches_any` for language-aware vocabulary containment. This is not exact
whole-utterance matching: a follow-up handler must still decline unrelated
commands. These low-level matchers do not fold their inputs; normalize text
and terms with `fold` first, or use the folding `SkillResources` wrappers.
Language-specific matching rules live in the library's `locale/`.

## Correlated bus requests

`thalovant_skillkit.bus.wait_for_response(bus, message, reply_type, *, matches,
timeout=5.0)` subscribes before emitting and returns the first matching response,
or `None` on timeout. Use it when several rooms share one response topic. Native
topic-only waiters can give both callers the first room's reply.

```python
from uuid import uuid4
from ovos_bus_client.message import Message
from thalovant_skillkit.bus import wait_for_response

# The provider must copy data.id to the reply. This is a protocol requirement,
# not something the helper can arrange on behalf of a different service.
def ask(bus):
    request_id = uuid4().hex
    request = Message("example.query", {"id": request_id},
                      {"session": {"session_id": "kitchen", "lang": "en-US"}})
    return wait_for_response(
        bus, request, "example.answer",
        matches=lambda reply: reply.data.get("id") == request_id,
        timeout=3.0,
    )
```

The predicate must be cheap and should reject malformed replies. Match a fresh
ID for every request, never only a persona, node or session ID. A provider using
`message.reply` can also echo a context correlation field. Confirm the provider's
actual reply contract before selecting a field. Preserve the originating session
when constructing a request; the helper does not modify context or validate the
response payload.

Timeouts must be positive and finite. The deadline includes time spent emitting;
the helper cannot interrupt a blocking transport's `emit`. Unrelated replies do
not extend the deadline. It removes its listener on every exit and propagates
transport and predicate errors to the caller. Handle them with the skill's normal
unavailable response. This helper uses the base dependencies; OvoScope is optional.

## Locale resources and base helpers

Create `SkillResources(locale_dir, default_lang="en-US")`, or use
`self.locale_resources` on a SkillKit base. The base finds `locale/` beside the
skill class, walking its class hierarchy; `LOCALE_DIR` overrides discovery.
See [locale.py](../thalovant_skillkit/locale.py) and
[skill.py](../thalovant_skillkit/skill.py).

Base flags `REQUIRES_NETWORK`, `REQUIRES_INTERNET` and `REQUIRES_GUI` default to
`False`. Each sets the corresponding `*_before_load` and `requires_*` values in
native `runtime_requirements`, with the inverse `no_*_fallback` value. For a skill that loads offline but uses the internet later, set
`REQUIRES_INTERNET=True`, `INTERNET_BEFORE_LOAD=False` and
`NO_INTERNET_FALLBACK=True`. The analogous `NETWORK_*` and `GUI_*` flags work the
same way. Optional flags default to `None`, preserving the original coupled
behavior. Override the property only for a contract the flags cannot describe.
`ThalovantCommonPlaySkill` is `None` when the installed workshop cannot provide
its upstream Open Common Play base.

Language selection prefers an exact tag, then a parent tag, then the language's
reference locale, then other compatible regional resources. The configured
default (normally `en-US`) is the last resort. For example, `en-GB` uses `en-US`
when no British translation is bundled; a partial `fr-CA` folder inherits missing
files from `fr-FR` before English. A matching configured default takes precedence
over the reference variety. OVOS language distance and CLDR data provide the
language/script relationships; there is no fixed list of accepted countries.

Resource fallback never rewrites the message/session language. `en-CA` remains
`en-CA` for speech and routing even when its text comes from `en-US`. Exact regional
files override defaults without copying a whole translation. Incompatible scripts
are not substituted: a `zh-CN` translation alone does not provide Traditional
Chinese support. A missing compatible translation uses the configured default;
fallback is not a claim of a new translation or an available ASR/TTS voice.

| Resource operation | Behavior |
|---|---|
| `available_langs()` | Sorted directory names under the locale root. |
| `lang(lang)` | Resolve and cache the language choice. |
| `matching_langs(lang)` | Ordered compatible bundled locales, without an unrelated default. |
| `candidate_langs(lang)` | Compatible locales, then configured default, without duplicates. |
| `lines(lang, folder, filename, *, fallback=False)` | Cached tuple of stripped, nonblank, non-comment lines. Always resolves language; `fallback=True` tries the remaining compatible locales before the default when the file has no usable lines. |
| `combined_lines(lang, folder, filename, *, include_regions=True, unique=False)` | Additive union in candidate order, including the default. Use for aliases or blocklists, not spoken dialogs. `include_regions=False` uses only the resolved locale and default; `unique=True` removes case-insensitive duplicates. Cached results are immutable, instance-local and capped at 512 entries. |
| `vocab(voc_name, lang)` | Lines from `vocab/<name>.voc`, without secondary file fallback. |
| `dialog_lines(name, lang)` | Lines from `dialog/<name>.dialog`, with regional, same-language and default fallback. |
| `dialog_twins(name, lang)` | `dialog_lines`, and the lines of `<name>.ssml` from the same locale (or `None`). |
| `has_ssml(name)` | Whether any locale has `dialog/<name>.ssml`; cached. |
| `matches_literal_intent(utterance, name, lang=None)` | Entire concrete `.intent` line, normalized for case, accents, punctuation and spaces. Reads flat and `intents/` layouts across compatible regional locales. Skips lines with `{}` slots or `[]()\|` patterns. Does not merge English into another supported locale or replace the intent engines. |
| `voc_match(voc_name, utterance, lang=None)` | Containment match against compatible regional then default vocabulary; returns a boolean. |
| `voc_term(voc_name, utterance, lang=None)` | Longest matching folded term in the first matching candidate locale, or `""`. |
| `voc_match_lang(voc_name, utterance, lang=None)` | Candidate locale whose vocabulary matched, or `""`. |

Caches belong to each `SkillResources` instance. Missing files are cached too;
call `clear_cache()` between turns after changing locale files or installing
overrides in place. It clears cached language choices and all resource results.
There is no file watcher or automatic per-request filesystem scan.

A table a skill parses itself -- `canonical|alias|another alias` per line --
lives in `locale/<lang>/tables/<name>.table`, read with
`combined_lines(lang, "tables", "<name>.table")`. It must not be a `.voc`: OVOS
expands every `.voc` under the locale tree by OVOS-INTENT-1, where a `|` outside
`(a|b)` is an error, and from ovos-spec-tools 1.14 one such line stops the skill
loading. The locale check reports any `.voc` line that has one.

Table checks flag aliases that appear to contain a whole list or accidental
repetition. Numbers such as `11` are valid. If a language naturally repeats a
word or syllable, document the reason and exempt only that exact alias in its
`.table` file:

```text
# Swahili: sasa is one word meaning now.
# skillkit: literal-alias sasa
now|sasa
```

The exception is case-insensitive and local to this file. Other aliases still
undergo validation; fix a joined list by separating its terms with `|`.

```python
from pathlib import Path
from tempfile import TemporaryDirectory
from thalovant_skillkit import SkillResources

with TemporaryDirectory() as directory:
    root = Path(directory)
    for lang in ("en-US", "fr-FR"):
        (root / lang / "dialog").mkdir(parents=True)
    (root / "en-US/dialog/hello.dialog").write_text("Hello {name}!\n", encoding="utf-8")
    resources = SkillResources(root)
    assert resources.lang("fr-CA") == "fr-FR"
    assert resources.lines("fr-CA", "dialog", "hello.dialog") == ()
    assert resources.dialog("hello", "fr-CA", {"name": "Sam"}) == "Hello Sam!"
```

`self.mentions(utterance, voc_name, lang=None)` and
`self.mentioned_term(utterance, voc_name, lang=None)` wrap the resource matcher.
Their argument order differs from `SkillResources.voc_match`. Native
`self.voc_match` and `self.resources` remain OVOS APIs.

`self.dialog(name, lang=None, data=None)` returns text: it chooses a random
line, formats `{placeholders}`, and expands literal `\n`. Choices can repeat.
When the dialog has a `.ssml` twin, or a value is marked up, the text is a
`Speech` that also carries the SSML (see [Speech markup](#speech-markup)).
Missing files return the dialog name; missing arguments or malformed formatting
return the raw chosen template. In contrast, `SkillResources.dialog` chooses
the **first** line, does not expand literal `\n`, and catches only missing
format arguments (`KeyError`/`IndexError`), not malformed braces (`ValueError`).
Use native `self.speak_dialog` for OVOS's speech renderer and delivery behavior.

`self.speak_to(message, text, *, lang=None, expect_response=False, written=None,
meta=None, wait=False, display=None, untrusted=False)` speaks `text` to whoever sent `message`
(`untrusted=True` is for words somebody else wrote; see
[Words that are somebody else's](#words-that-are-somebody-elses)): it forwards that message,
so the reply keeps its session, source and destination, and speaks in the
message's language unless `lang` is given. It uses the topic the installed
workshop's own `speak` uses (`ovos.utterance.speak` on workshop 9, legacy `speak`
on workshop 8) and stamps `skill_id` into the context. It returns the emitted
message, or `None` for empty text, and raises `RuntimeError` on a skill with no
bus. The topic is found once per process by calling the installed
`OVOSSkill.speak` on a stand-in skill whose bus only records, so it is whatever
that workshop's own `speak` emits; hubs run `OVOS_BUS_EMIT_LEGACY=false`, so
nothing mirrors one topic onto the other. Use it from `converse()`, stop hooks and any handler that answers a room
other than the one `self.lang` describes; `self.speak` remains the native call
for a handler answering the message it was handed. `speech.speak_to(skill,
message, text, ...)` is the same function for skills on other bases. `wait`
blocks as `speak(wait=...)` does: `True` for up to 15 seconds, a number for that
many seconds. A `Speech` sends its SSML as `utterance_ssml`. `written` is the
form a screen shows (see [Dates and clocks](#dates-and-clocks)) and `display` a
card for a satellite with a screen (see [What the screen shows](#what-the-screen-shows)).

`self.setting(key, default=None)` returns the default for unreadable settings,
missing keys or a stored `None`. `False`, `0` and `""` are retained.
`preview_reply(utterance="", lang=None, context=None)` calls your text-only
`reply`; it returns `""` for an empty answer or `NotImplementedError`. It does
not replay a skill's audio or simulate its intent handler.

## Speech markup

A speak message keeps `utterance` as plain words and may carry `utterance_ssml`
beside it: a `<speak>` document that says the same words with markup. Clients
that do not read it ignore it. The Android app and the Kotlin SDK show and say
`utterance` as written, so SkillKit never puts a tag there. The field travels on
whichever topic the workshop speaks on, and the bus's legacy `speak` mirror
copies it. Import the helpers from
[`thalovant_skillkit.ssml`](../thalovant_skillkit/ssml.py).

### Twins

`locale/<lang>/dialog/<name>.ssml` is the SSML twin of `<name>.dialog`. Line N
of the twin goes with line N of the dialog; blank lines and `#` comments are
skipped in both. Each line uses the same `{placeholders}` and says the same
words. Values are escaped in the SSML and left as they are in the plain line.

A twin is optional in every locale. A locale without one says its plain line,
and a twin is never borrowed from another locale. A region in `regional.json`
that rewords a dialog without also giving its twin gets no twin for it.

`speak_dialog`, `speak_varied_dialog` and `dialog` draw one line and render both
forms from it. The fallback base speaks what `reply` returns, twin included.
A skill that picks its own line can use `SkillResources.dialog_twins(name, lang)`,
which returns the lines and the twin's lines from the same locale, and
`ssml.render_line(plain, twin, data)`.

The twin is left out, and OVOS renders the dialog exactly as before, when:

- OVOS would render other lines than the skill's own, such as an operator's
  override or a different language;
- the dialog uses `(a|b)` or `[optional]`, which OVOS expands at random;
- a `render_callback` changes the words;
- the twin's line count differs from the dialog's, or a filled-in line does not
  parse. That is logged once.

### Pacing every line without twins: `SPEECH_STYLE`

A skill that only wants its replies paced (a pause after each sentence, after a
colon or a dash, a slower rate) declares it once on the class instead of writing
a twin per dialog per language:

```python
from thalovant_skillkit.ssml import SpeechStyle

class WeatherSkill(ThalovantFallbackSkill):
    SPEECH_STYLE = SpeechStyle(rate="95%", sentence_break="350ms", colon_break="300ms")
```

`speak_dialog` and `dialog()` then send `utterance_ssml` derived from the dialog
line's own words (`ssml.auto_twin(template, style, lang)`): the rules read the
template, never what a `{placeholder}` is filled with, so a value that contains a
full stop is not cut in two, and values are escaped as for any twin. A
hand-written `.ssml` twin still wins for its line. `checks.redundant_twins(root,
style)` lists twins that say nothing the style does not, so a skill's tests can
keep them deleted.

Fields: `rate`, `pitch`, `breaths` (the `auto_breaths` frequency),
`sentence_break`, `colon_break` (also `;`), `dash_break` (`—`, `–`), `comma_break`,
and `say_as` (on by default; see below). Unset fields do nothing; with no
`SPEECH_STYLE` a skill is sent exactly as before.

**Where the pauses go, in every language the skills ship.** A sentence ends at
`.`, `!`, `?` or `…` followed by a space and more words, and also, with no space
needed, at the marks of the scripts that do not write one: `。！？` (Japanese,
Chinese), `।` (Hindi, Bengali), `؟` (Arabic, Persian), `۔`, `։`, `።` and `။`.
`，、` `،` and `；` `؛` `：` are the matching commas, semicolons and colons. No
space is added where the language wrote none. A full stop that is not the end of a
sentence gets no pause: after a title (`Dr.`, `Mr.`, `M.`, `Mme`, `Sra.`, `St.`), an
initial (`J. R. Smith`), a dotted abbreviation or a month, day or `no.` when a
lower-case word or a number follows (`9 a.m. on Monday`, `Nov. 9`), and after a
number in the languages that write an ordinal that way (`am 9. November`: German,
Czech, Danish, Norwegian, Finnish, Hungarian and others). A spaced en dash between
two numbers is a range (`9 – 5`), not a pause. These are heuristics, read from the
template alone: a line that must be paced differently gets a `.ssml` twin.

**Numbers, times, dates, amounts and units.** A literal `14 h 30`, `3,50 €` or
`23 °C` in a dialog is read by the voice's own text normalizer, which says
"quatorze h trente", "trois virgule cinq euros" and "un deux cents" for `1 200`.
With `say_as` on and the line's language in `ssml.SAY_AS_LANGUAGES` (English,
French, German, Spanish, Italian, Portuguese, Dutch: the languages phoonnx has word
tables for), the kit wraps what it can read unambiguously in `<say-as>`, and the
voice reads it with the language's own rules:

| In the dialog | Wrapped as | Examples |
|---|---|---|
| A clock | `time` | `7:30 pm`, `14:30`, `14 h 30`, `14h30` (not a bare `9 am` or `9 h`) |
| A numeric date | `date` | `2026-11-09`, `11/09/2026`, `09.11.2026` (the order follows the language) |
| An amount | `currency` | `$12.50`, `3,50 €`, `12,99 $`, `£4.20`, `5 EUR` |
| A quantity | `unit` | `23°C`, `23 °C`, `15 km/h`, `5 km`, `10 %`, and a placeholder before `%` or `°C`: `{chance}%` |
| An ordinal | `ordinal` | `3rd`, `21st` in English; `1er`, `2e`, `3ème` in French |
| Thousands | `cardinal` | `1,200` in English; `1 200` with a no-break space elsewhere |

A French comma is a decimal mark, so `1,200` is left alone there; a placeholder
is wrapped only when it stands directly before `%` or a degree sign, since its value
is unknown; and a language outside the list, or no language at all, gets the
pauses only. The plain words never change: the wrapped text is the written text.
`SpeechStyle(say_as=False)` turns it off. A value that arrives at run time is
wrapped by the skill itself: `self.speak_dialog("ready", {"time": ssml.as_time(value)})`.

Why `.ssml` and not `.ssml.dialog`: OVOS reads every `.dialog` file as a plain
template in which `<name>` names a vocabulary. It would load
`joke.ssml.dialog` as a dialog called `joke.ssml` and raise on the first
`<break/>`, and `ovos-spec-lint` reports it. OVOS ignores a `.ssml` file.

### Older kits: guard what you import

A hub installs a new skill release by itself, but the running `ovos-core` keeps
the SkillKit it imported at boot until the pod restarts. A skill whose module does
`from thalovant_skillkit.ssml import SpeechStyle` against a kit from before 0.34
then raises `ImportError` while it loads, and the whole skill stops answering (the
weather skill was gone for twelve hours that way). Any name a skill uses that is
newer than its kit floor is a nicety, and a nicety is imported behind a guard. Keep
the floor your project declares (`pyproject.toml`, or `requirements.txt`) as it is,
and use one of these.

Anywhere, on every kit, with nothing from SkillKit's newer modules:

```python
try:
    from thalovant_skillkit.ssml import SpeechStyle
except ImportError:  # a kit before 0.34, still loaded on a hub that upgraded in place
    SpeechStyle = None


class GardenSkill(ThalovantFallbackSkill):
    SPEECH_STYLE = SpeechStyle(sentence_break="350ms") if SpeechStyle else None
```

From kit 0.36, `thalovant_skillkit.compat` does the lookup for you. It imports nothing
that may be missing: each function asks the kit that is *loaded*, so it also works when
the files on disk are newer than the kit in memory, which is what an in-place upgrade
leaves.

| Function | Returns |
|---|---|
| `speech_style_or_none(**fields)` | `ssml.SpeechStyle(**fields)`, or `None` when the loaded kit has no `SpeechStyle`. A field the loaded kit does not know is left out (logged at debug level); a value no voice reads is still a `ValueError`. |
| `ssml_helper(name)` | The kit's `ssml.<name>` helper, or a stand-in that takes the same arguments and returns the plain words as a `str` (nothing for `pause`, `mark` and `breath`). A name that is not an `ssml` helper at all raises `ValueError`, so a typo is not taken for an old kit. |
| `kit_attr(module, name, default=None)` | `thalovant_skillkit.<module>.<name>`, or `default` |
| `kit_version()`, `kit_at_least("0.34")` | The loaded version as a tuple, and whether it is at least that |

```python
from thalovant_skillkit.compat import speech_style_or_none, ssml_helper

cardinal = ssml_helper("cardinal")  # the kit's helper, or the text as written


class GardenSkill(ThalovantFallbackSkill):
    SPEECH_STYLE = speech_style_or_none(rate="95%", sentence_break="350ms")

    def tell_total(self, total):
        self.speak_dialog("count", {"total": cardinal(f"{total:,}")})
```

A kit older than 0.36 has no `compat`, so a skill that still supports one imports
`compat` behind the same `try`/`except ImportError`, or uses the plain guard above.
The skill's tests should run once against its kit floor (a virtualenv with
`thalovant-skillkit==<floor>`): `import` is where this fails, and nothing else
catches it.

### Markup from Python

Each helper returns a `Speech`: a `str` whose text is the plain words, with the
markup in `.ssml` (a fragment, or `None`) and `.document` (for `utterance_ssml`).
It goes wherever a string goes. `+` keeps the markup on either side; f-strings,
`str.format` and string methods return a plain `str` without it.

| Helper | SSML | Plain words |
|---|---|---|
| `say(*parts, sep=" ")` | Parts joined; a plain string is escaped | Parts joined |
| `pause("1s")`, `pause("750ms")`, `pause(strength="strong")`, `pause()` | `<break>` | Nothing |
| `spell(text)` | `<say-as interpret-as="characters">` | `text` |
| `digits(text)`, `telephone(text)` | `<say-as interpret-as="digits">`, `"telephone"` | `text` |
| `foreign(text, "fr-FR")` | `<lang xml:lang="fr-FR">` | `text` |
| `emphasis(text, level="moderate")` | `<emphasis>` | `text` |
| `sub(written, spoken)` | `<sub alias="spoken">written</sub>` | `spoken` |
| `cardinal(text)`, `ordinal(text)`, `fraction(text)`, `unit(text)`, `currency(text)`, `address(text)` | `<say-as interpret-as="cardinal">`, `"ordinal"`, `"fraction"`, `"unit"`, `"currency"`, `"address"` | `text` |
| `as_date(text, format=None)`, `as_time(text, format=None)` | `<say-as interpret-as="date">`, `"time"` (`format="mdy"`, `"hms24"`) | `text` |
| `interjection(text)`, `expletive(text)` | `<say-as interpret-as="interjection">`, `"expletive"` (a bleep) | `text` |
| `phoneme(text, ph, alphabet="ipa")` | `<phoneme>`, IPA or `"x-sampa"` | `text` |
| `prosody(text, rate=, pitch=, volume=)`, `pitch(text, "+2st")` | `<prosody>` | `text` |
| `whisper(text)`, `soft(text)`, `compress(text)`, `vocal_tract(text, "+20%")` | `<amazon:effect>` (`name="whispered"`, `phonation="soft"`, `name="drc"`, `vocal-tract-length`) | `text` |
| `auto_breaths(text, frequency="medium")`, `breath("short")` | `<amazon:auto-breaths>`, `<amazon:breath/>` | `text`, nothing |
| `mark("name")` | `<mark name>`: a named point. It makes no sound, and no Thalovant voice or app reports when it is reached | Nothing |
| `markup(template, **values)` | The template, values escaped | Read from the SSML |

A `Speech` passed as a dialog value marks up that value even when the dialog has
no twin: the SSML is the plain line, escaped, with the value's markup in place.
`self.speak_dialog("code", {"code": spell(code)})` works in every language.

`markup` is for SSML written in the skill's own code. Its values are escaped, and
a `Speech` value keeps its markup. It raises `ValueError` for markup a voice does
not read. Never pass text from a user or a service as the template.

`pause` refuses a number without a unit, since SSML has none by default.

Whether `phoneme` is heard depends on the voice that speaks. A default Thalovant Voice
install speaks through its own speech server with Piper voices, which say the IPA in
`ph` (not where the word opens a sentence); X-SAMPA (`alphabet="x-sampa"`) is read as
the written word there. SuperTonic, the default voice of a phoonnx speech server, reads
written words only, and the Android and iOS apps speak with the phone's voice: both say
`text` as it is written. To change how such a voice says a word, give it a spelling that
sounds right, `sub("lead", "led")`, and listen to it: nothing checks a respelling, and
every voice is given it, one that would have taken the phonemes too. With `sub`, the
plain text, and so the screen, holds the respelling instead of what was written.
`<w role>` and `<amazon:domain>` change nothing on any Thalovant voice.

### The plain words

When the plain words are read out of SSML, `<sub>` gives its alias, since the
plain words are what a client without SSML says aloud. `<say-as>` and
`<phoneme>` keep the text as written: how "XK7" is spelled aloud depends on the
language and the voice, and a screen shows the same words. A `<break>`, `<p>` or
`<s>` becomes a single space. Entities are read.

**A voice without SSML.** `utterance` is always the plain words: no tag, no
`speak`, no entity (`&amp;` is `&`). A TTS that ignores `utterance_ssml` says them
as written, and its own text normalizer reads `5km`, `$12.50` or `7:30 pm` as best
it can. What it says for each helper:

| Helper | Said without SSML |
|---|---|
| `spell`, `digits`, `telephone`, `cardinal`, `ordinal`, `fraction`, `unit`, `currency`, `address`, `as_date`, `as_time`, `interjection` | The text as written |
| `emphasis`, `prosody`, `pitch`, `whisper`, `soft`, `compress`, `vocal_tract`, `auto_breaths`, `foreign`, `phoneme` | The text as written, in the voice's own tone, language and pronunciation |
| `sub(written, spoken)` | The `spoken` words |
| `expletive` | The word itself: it is bleeped only by a voice that reads SSML, so use it where a screen or a plain TTS saying the word is acceptable |
| `pause`, `mark`, `breath` | Nothing |

A skill that wants a time or a date said in words by every client, SSML or not,
writes the words itself: `moments.time_text(value, lang, use_24hour)` and
`moments.date_text(value, lang, now)` return the spoken form.
A voice built on an older phoonnx reads the markup it does not know as the same
plain words, so a skill never needs two code paths.

If a skill passes SSML as a plain string to `speak`, `speak_to` or
`speak_dialog`, the markup is moved to `utterance_ssml`, the plain words are sent
as `utterance`, and a warning is logged once per skill. Markup that does not
parse loses its tags and keeps its words.

That is for a skill's OWN text. Text somebody else wrote (a title, an answer a
home relayed) must never reach `speak` as it came: clean a value with
`safety.speakable`, or say the whole answer with `speak_to(..., untrusted=True)`,
which never promotes it. See [Words that are somebody else's](#words-that-are-somebody-elses).

### Supported tags

| Tag | Attributes |
|---|---|
| `<speak>` | `xml:lang`, around the whole line only. It is sent as a `<lang>` inside the one `<speak>` the message gets, since SSML forbids nesting. |
| `<break>` | `time` (`500ms`, `1s`, at most 10 seconds) or `strength` |
| `<p>`, `<s>` | none |
| `<prosody>` | `rate` (named or a percentage), `volume` (named or dB), `pitch` (named, `+2st` or a percentage; Hz is not rendered) |
| `<emphasis>` | `level`: `strong`, `moderate`, `reduced` or `none` |
| `<lang>`, `<voice>` | `xml:lang` |
| `<say-as>` | `interpret-as`: `characters`, `spell-out`, `digits`, `telephone`, `cardinal`, `number`, `ordinal`, `fraction`, `unit`, `date` (`format` such as `mdy`), `time` (`format` `hms12` or `hms24`), `currency`, `address`, `expletive`, `interjection`, `letters` or `verbatim` (the last two read like `characters`). `format` belongs to `date` and `time` only |
| `<sub>` | `alias` |
| `<w>` | `role`; the words are read as they are |
| `<phoneme>` | `ph`, and `alphabet="ipa"` or `"x-sampa"`. `ph` must not contain `[[` or `]]`. X-SAMPA writes `{` for "æ": in a `.ssml` twin or a `markup()` template write `{{`, as in any format string |
| `<mark>` | `name` |
| `<amazon:effect>` | `name` (`whispered`, `drc`), `phonation="soft"`, `vocal-tract-length` (a percentage) |
| `<amazon:auto-breaths>` | `frequency`, `duration`, `volume` |
| `<amazon:breath>` | `duration`, `volume` |
| `<amazon:domain>` | `name`; the words are read as they are |

Thalovant voices read `<audio>` and any other prefixed tag as plain words (an
`<audio src>` is never fetched), so the check reports them. Pitch, whisper, soft, compression, breaths and bleeps are
applied to the finished audio and need a voice built on phoonnx with SSML support
(phoonnx PR #539); on an older voice they are read as plain words. Emotions and
speaking styles are not something these voices do.

### What the check reports

`check_ssml(skill_root)` is part of `check_all` and runs under both
`thalovant-skillkit check` and `check --fleet-only`. Every error fails the check:

- a plain `.dialog` line that holds an SSML tag;
- a `.ssml` file with no `.dialog` beside it, or a different number of lines;
- a twin line that is not well-formed XML, or uses an unsupported tag,
  attribute or value, each named: a `<break>` without a unit, with a negative
  time or one over ten seconds; a `<prosody>` with nothing to change; a
  `<say-as>` with an unknown `interpret-as`, a `format` that is not a date order or
  `hms12`/`hms24`, or a `format` on anything but a date or a time; a `<phoneme>`
  with no or an empty `ph`, or one holding `[[`;
- a twin line whose `{placeholders}` differ from its plain line;
- `(a|b)` or `[optional]` in a dialog that has a twin;
- a twin line that does not say the same words as its plain line. Punctuation,
  case and accents are ignored, and a `<sub>` may match either form.

A skill without `.ssml` files and without tags in its dialogs passes unchanged.

### Testing

`testing.FakeBus.spoken_ssml()` and `testing_ovos.CapturedTurn.spoken_ssml`
return the `utterance_ssml` of each sentence, in the same order as `spoken`, with
`None` for a sentence sent without markup.

```python
from thalovant_skillkit.ssml import pause, say, spell

joke = say("Why?", pause("1s"), "Because.")
assert joke == "Why? Because."
assert joke.document == '<speak>Why? <break time="1s"/> Because.</speak>'
assert spell("XK7").ssml == '<say-as interpret-as="characters">XK7</say-as>'
```

## Dates and clocks

[`thalovant_skillkit.moments`](../thalovant_skillkit/moments.py) says a date, a
clock or a duration the way a voice should, and writes it the way a screen
should: the two forms travel together as `utterance` and `utterance_written`.
`ovos-date-parser` and `babel` are imported on the first call, never at import.

| Helper | Spoken (default) | Written (`written=True`) |
|---|---|---|
| `uses_24_hour_clock(lang)` | Whether the locale writes `19:30` or `7:30 PM`, from CLDR's short time pattern; `False` for an unknown locale. | |
| `time_text(value, lang, use_24hour, *, written=False, rules=None)` | "nine forty a.m.", "midnight" | `9:40 AM` or `21:40`; `rules` (a locale's own `time_pattern`, `time_pattern_24`, `am`, `pm`) win, the marker substituted in place, and CLDR's short clock is used only when it keeps the asked-for cycle. |
| `date_text(value, lang, now, *, written=False, rules=None, plain=False, relative=True)` | "tomorrow", "Monday the twenty-eighth" | "today"/"tomorrow" kept; otherwise `EEEE, d` ("Monday, 28th" in English) or the locale's `date_pattern` / `date_pattern_plain`; `relative=False` always gives the concrete date. Never the empty string. |
| `date_time_text(value, lang, now, *, written=False)` | Day and clock through upstream's per-language template | The same, written; CLDR's medium format for a language upstream has no template for. |
| `duration_text(seconds, lang, *, written=False)` | "five minutes" | `5:00`, `1:02:03` |
| `tidy_sentence(text)` | Collapses the doubled full stop a spoken "a.m." leaves before a sentence's own. | |
| `english_ordinal(day)` | `1st`, `2nd`, `3rd`, `11th`, `12th`, `13th`, `21st` | |

A rule set is a mapping a locale ships (`thalovant-languages` carries them); a
rule that does not apply falls through to the defaults above. Every entry
point falls back rather than raising when a language's upstream resources are
missing: the ISO date or `HH:MM` is the last resort.

`WrittenForms.say(spoken, written)` records a pair as a reply is composed and
returns the spoken half; `WrittenForms.render(reply)` is that reply with every
recorded pair written out, longest first, and the sentence's full stop kept.
Call `WrittenForms.reset()` at the start of a turn; the record is thread-local.
`speak_with_written(skill, reply, message, lang, written=None)` sends the
reply through `speech.speak_to` with `written` as `utterance_written` beside
it: pass the written form yourself, `written=WrittenForms.render(reply)` for
a reply composed through `say`; with `written=None` only the spoken words are
sent, and a screen shows those. It falls back to `skill.speak` on a skill
with no bus.

## What the screen shows

`thalovant_skillkit.display` builds the card a satellite with a display draws
from a reply's `meta["display"]` (the satellite's contract: thalovant-voice,
README "What the screen shows"; the screen's widget library: thalovant-screen,
README).

| Helper | Builds |
|---|---|
| `text(body, *, title, subtitle, identifier, actions, ttl, lang)` | a title and a body |
| `list_card(items, *, title, subtitle, ...)` | up to 12 `item(label, value, icon=, identifier=)` rows, or bare labels |
| `weather(place, *, condition, icon, temperature, high, low, feels_like, unit, wind, humidity, precipitation, days, ...)` | the forecast; a number keeps up to four decimals as given and a longer tail is rounded to two (three significant digits below 1), so pass text to format it yourself; `icon` is one of `WEATHER_ICONS` |
| `media(image_bytes, mime, *, title, body, ...)` | a PNG, JPEG or WebP under 512 kB, embedded |
| `layout(layout, *, data, body, actions, image, fullscreen=False, ...)` | the skill's own layout bound to `data` (strict JSON: no `NaN`, at most 16 kB); `body` is shown by a screen that cannot read the layout (a widget the screen does not have is drawn as an error instead, so use only the widgets it lists); `image=(bytes, mime)` is checked as `media` checks one; `fullscreen=True` gives it the whole screen, with no frame and no time along the top |
| `layout_file(skill, name, *, root=None)` | reads `gui/thalovant/<name>.rfwtxt` beside the skill, hashed. The file must be in the wheel: name `gui/thalovant/*.rfwtxt` under `[tool.setuptools.package-data]` (`new` does, and `check` reports a layout the wheel would leave out) |
| `action(identifier, label)` | a button; `identifier` comes back in the tap |
| `clear(skill="")` | takes every card down, or one skill's |

Charts and other visuals: `chart(labels, [series(name, values)], style="line|area|bars", unit=, figure=, caption=)`,
`stat(figure, unit=, delta=, direction=, good=, vs=, trend=)`, `split(parts)`, `bars(rows, unit=, maximum=)`,
`dial(figure, share, level=, low=, high=)`, `rings([ring(label, value, goal, unit)])`,
`heat(values, labels=, start=, heads=, low=, high=)`, `timeline(rows, now=)`, `table(columns, rows)` and
`stack(card, ...)`. Each is a `layout` card named for its shape, carrying the shape's data; the Thalovant web
Board draws it itself (its `docs/cards.md`), and a screen that does not know the shape lists the caption, the
body and every figure (a layout of your own replaces that list; in the data it reads, a gap in a series is `""`,
because a screen removes a null and would move the later values one place). They take the common
arguments (`title`, `body`, `layout`, `identifier`, `actions`, `ttl`, `lang`). The sizes are refused with
`CardError`: 24 points, 3 series, 6 parts or rows, 4 columns, 3 rings, 62 days, 3 cards in a stack. A card the
Board would show changed is built, then left off the reply with a warning while the words are sent: a value beyond
1 000 000 000 either way, a stat or dial figure that is empty or over 12 characters, a negative share or heat
value, a row with no label, empty bars or a maximum of zero or less, more cells than columns, a table with no words.

`ttl` is seconds (up to a day); `None` keeps the card until it is cleared,
replaced or closed; the default leaves it to the satellite (two minutes). An
`identifier` names the card so a later one replaces it; without one the
satellite uses `<skill_id>:<kind>`. The satellite's sizes
(`TITLE_LIMIT`, `TEXT_LIMIT`, `ITEM_LIMIT`, `ACTION_LIMIT`, `MAX_IMAGE_BYTES`,
`MAX_LAYOUT_BYTES`, `MAX_DATA_BYTES`) are checked when the card is built and
raise `CardError` with the reason, as does a non-finite number. What else a
screen would drop (a blank button label, picture bytes that are not their type,
a card changed after it was built) is found as the card is attached
(`card.check()` says why): the card is left off with a warning and the words
are sent. A row with a blank label is left out of the card. An entry written
into `meta["display"]` by hand is sent as written: the speak path only logs a
warning when a screen would likely drop it, cut a figure or change a visual
card's numbers, so pass `display=card` instead. It does not warn about all a
screen trims: a title, subtitle, body or label that is too long, rows past the
twelfth, buttons past the fourth, a `ttl` over a day. A screen may also show less of a card than it holds (thalovant-screen
0.3.2 draws five days of a weather card). `lang` names
the card's language for the screen's typography; the satellite drops a value
that is not a language tag.

Putting it on a reply: `showing(card)` is a context manager that attaches the
card to every reply spoken inside it on the same thread, through `speak`,
`speak_dialog` and the kit's helpers alike; `speak(..., display=card)`,
`speak_dialog(..., display=card)`, `speak_to(message, text, display=card)` and
`speak_varied_dialog(key, display=card)` take one directly. `speak` and
`speak_dialog` take `display=` from this release: a skill with a lower floor
uses `showing(card)`. With `untrusted=True`, `speak_to` also cleans the card's
words and `written`; it does not read picture bytes or the layout file. `attach(meta,
card)` returns `meta` with the entry, for a skill that builds its own speak
message. A layout's text is always sent inline, with its `sha256`, since
0.29.1 (0.29.0 sent it once per process, and the satellites that were not the
first to ask got a hash they did not have); `forget_sent_layouts()` remains
as a no-op.

What comes back: a tap on a card's action reaches the hub as
`thalovant.display.action` with `{"card", "action", "skill", "at"}`.
`add_display_action_handler(handler)` on a skill follows the event once and
calls `handler(tap, message)` with a `Tap` (`card`, `action`, `skill`, `at` as
a float) for this skill's cards only: the report's `skill` is this skill's id,
or its `card` starts with `<skill_id>:`. `tap(data)` is the parser, `None` for
a report that cannot be believed: ids that are not plain ids, or an `at` that
is not a finite number. Card and action ids are input from a screen, and card
ids are shared by every skill, so prefix your own.

Answer a tap with `speak`, `speak_dialog` or `speak_to`: the reply goes to the
screen that was tapped. Do not rewrite the message. From a worker thread, hand it
the tap's message and call `speak_to(message, ...)`: a plain `speak` there cannot
tell which screen asked. For a bus message you emit yourself, set
`destination=[tap.peer]` and a `source` that is not that peer (`Tap.peer` is the
screen the hub named, empty when it named none).

## Helpers the skills share

Things several skills had each written, in modules of their own: import them from the module (`from thalovant_skillkit.place import timezone_of`). They are new, so a skill that uses one needs the release that has it as its minimum.

### Outside text that is long or structured: `outside_text`

`safety.speakable` cleans one line of at most 2400 characters. These use it for the rest. As there, the second argument is the limit and the language is named (`lang=`). An address that only two pieces side by side, or a tidied sentence (`www..host`), would spell is removed too.

- `speakable_long(value, limit=None, *, lang=None, lines=False)`: the whole of a longer text, cleaned in pieces. `limit` bounds what was written, and a cut ends with an ellipsis. A cut falls between words: a number, an address or a code too long for the limit is left out rather than shortened, so a value that is one such token comes out as the ellipsis alone. To tell a word from a code, and a gap inside a number ("1 000", "10 万") from a gap between words, the cut looks 64 characters past its place and no further: a token that is letters for all of them is cut like a word. Without a limit, nothing past 100,000 characters is read, and no more than that is said (a sign said in words makes a text longer). A limit that is no number (a language tag passed in its place) is taken as the default, as `safety.speakable` does. `lines=True` keeps line breaks and indentation. HTML comments are removed first, and a comment that is not closed (written so, or with its end past the length bound) takes the rest of the text with it, also when written as `&lt;!--`; and so is any tag that the lines or pieces would otherwise cut in two. A written backslash-n is a break unless a small letter follows it (`C:\new` stays).
- `clean_data(value, limit=500, *, lang=None, words=None, lines=False, depth=8)`: every string of a JSON-like value. A key that cleaning would change is left out with its value, so `"<b>title</b>"` cannot take the place of `"title"`; of two keys that read the same (`1` and `"1"`), the first is kept. With `words={...}`, only what is under those keys is cleaned (a string, or all of a list or dictionary there); the others are left exactly as the server sent them. One key given as a string is a `TypeError`.
- `matching_view(text)`: invisible characters out, then NFKC, for a skill's own checks. Not for speaking. Reads 100,000 characters.
- `dialog_safe(value, limit=2400, *, lang=None, lines=False)`: a cleaned value without `( ) [ ] { } |`, which OVOS's dialog renderer expands. A `str` subclass of a skill's own is cleaned like any text. What is not text, and an `ssml.Speech`, is returned as it is. A limit that is no number is taken as 2400.

None of them redacts secrets.

### A skill's own lines: `own_lines`

Padatious cannot read a slotted line in Japanese, Chinese or Thai, or where a case ending is written onto the name. `restate(utterance, lang, locale_dir)`, `match`, `restate_message`, `match_message`, `as_intent(message, found)`, `phrasings`, `gated(lang)` and `wordless(lang)` read the sentence against the skill's own `.intent` lines and `.blacklist` files. `locale_dir` is the skill's. Where words are written without spaces, a space a recogniser put between two of their letters is ignored, and one beside a Latin name is kept ("播放 Bohemian Rhapsody" gives `Bohemian Rhapsody`). Turkish and Azerbaijani capitals fold as those languages write them ("IŞIĞINI" is "ışığını"). The lines are matched on a folded view without punctuation, but each slot's value is read back from what was said: its case, its letters ("Straße") and the punctuation inside it ("10:30", "22.5", "AC/DC") are kept, runs of spaces become one, and punctuation around the slot ("“晴天”") is left out (since 0.45.0; before, "10:30" came back as "10 30", or "1030" in Chinese and Japanese). `restate_message` takes the values from a later phrasing that the same line reads with the same words but more punctuation, as ovos-core sends the normalised sentence first. A line with more than four slots, and a sentence over 500 characters, are not read. Of two lines that spell out as much, the first (by file name, then line) wins.

### Where the speaker is: `place`

`timezone_of(message_or_context, *, setting=None, env="THALOVANT_DEFAULT_TIMEZONE")` returns a `ZoneInfo` and never raises. The order:

1. `context.timezone`, then `context.tz`;
2. the time zone of the best attached location, the browser's first (`locations_of`). Only the best one: when it names no zone, a location below it is somewhere else and is not asked. Then `session.timezone` or `session.tz`;
3. `setting`, the skill's operator setting, then the environment variable;
4. the hub's configured location. `ovos-bus-client` writes it into every session it starts, so an attached location that is the hub's own (the same point, no other zone) counts here, not at step 2;
5. UTC.

The location `ovos-config` ships (Lawrence, Kansas) counts as no location at every step, whatever zone it names (`is_packaged_location`): a hub that changed only its time zone is still at the placeholder's point. A zone set there that is not the placeholder's own is still read: a satellite's at step 2 (its owner set only the time zone, and the coordinates stayed Lawrence's), the hub's at step 4. `location_of(source, *, setting=None)` gives the best location itself, or None, in the same order (the hub's own after `setting`). There is no lookup from coordinates to a zone, so when the best location names no zone, `location_of` gives that location and `timezone_of` goes on down the list: to the session's zone, `setting`, the environment variable, and else the hub's zone, which may be another place's; `hub_location()` the hub's. Its `setting` is a location dictionary; a zone name there is passed over with a warning. A request's location is the client's own word: use it for a forecast or a clock, never to decide who is asking.

A skill that moves to `place` can answer differently than before, so check these when adopting it. This table is from the skills as they stood in December 2026.

| Skill | What it does today that `place` does not |
|---|---|
| fart (quiet hours) | Its `quiet_hours_timezone` setting wins over the request; `place` puts the request first. Reads `message.data["location"]`. Ignores `context.timezone`, browser locations and `THALOVANT_DEFAULT_TIMEZONE`. Counts the packaged placeholder as a location. With nothing known it uses the host's own zone, not UTC. |
| on-this-day | An attached location ranks above `context.timezone`. Reads `message.data` for `location`, `browser_location`, `client_location`, `timezone` and `tz`. Takes only the first attached location, even one without a zone. Counts the packaged placeholder, from a request or from the hub. Accepts `gmt` and `etc/utc` in any case. Orders locations as date-time does. |
| date-time | An attached location ranks above `context.timezone`. Reads `message.data`, `data["session"]` included. Ranks `hivemind.client.location` above a session's browser location, and `client_location` and `client.location` above `context.location`; `place` has them the other way. Takes a zone from a location's city name, and a city name where a zone name is expected. |

Pass `message.data` in yourself where a client sends it there.

### Turns: `turn`

- `session_id(message_or_context, *, default=None)`: `context["session"]["session_id"]`, never `site_id` or `source`.
- `first_utterance(message, accepts)`: the first transcription the predicate takes. Use it in both `can_answer` and the handler, so a claimed turn is not dropped.

`ask.Asker.session_key` reads the same field for the Asker's own bookkeeping and answers `"default"` where there is none; `session_id` answers `default`, None unless you pass one.

### Small things

- `joining.list_text(items, lang, *, style="and")`: "A, B and C" or, with `style="or"`, "A, B or C", with CLDR's patterns. American English has the serial comma. One string is a `TypeError`, not a list of its letters.
- `cadence.repeat_cadence(utterance, aliases, lang)`: the canonical name of the repetition the sentence says, from the skill's `(canonical, alias)` pairs, or `""`. Capitals fold as the language writes them (Turkish "HAFTALIK"), and hyphens and runs of spaces count as one space. An alias is whole words, so a table lists every form it means, plurals and case endings included. The longest alias wins and a shorter one is not read inside it. Where words are written without spaces only the table can say where a word ends: 毎日 ("every day") is inside 毎日曜日 ("every Sunday"), so a Japanese table lists 毎日曜日 too, with a canonical name of `""` when the skill has no repetition for it.
- `settings_store.persist_settings(skill)`: writes the settings if their file does not hold them, and answers whether it does now. Call it after changing a list or dictionary inside them, which OVOS does not notice. It compares with the file, so a write by OVOS is seen. An edit by hand that OVOS has not read back yet is not: when the file differs, what is in memory is written over it.
- `spoken.spoken_int(value, lang, *, resources=None)` and `spoken.parser_lang(lang, resources=None)`: pass the skill's `SkillResources` so the parser reads the language the skill answers in. Accents are kept ("vinte e três" is 23); a fraction ("half", "2.5") or more than 18 digits is None.
- `cards.clip(value, limit)` for a card field (direction controls left out; judged by code points, a cut does not fall inside a flag, emoji joined by U+200D, a letter and its accents, a consonant cluster written with a virama, or a Hangul syllable written in jamo), and `cards.try_card(build, *args, **kwargs)`, which gives None instead of raising. `display.choices` cuts its own title, so `clip` is for the fields of the other builders.

### The schedule a client keeps: `schedule`

The contract alarm, reminder and timer share with the apps: the state names, `parse_update(data, now, kind)` for `thalovant.schedule.update`, and `Collector(kind)`, which carries the entries a reply makes to its `meta`. Make one `Collector` per skill, at import. `parse_update` reads the message only: whose item it is, and whether the sender may change it, is the skill's check. What an entry holds and how an item repeats stay in each skill.

### Who may ask: `principal`

`principal.resolve_principal(message, pins, ...)` gives the admitted HiveMind connection a message is from, or None. **It is a security gate and every allowance is an argument.** With only `pins` (`{connection name: database id}`) it accepts only what the pinned connection sent itself; `{}` and `None` refuse everyone, and admitting every connection takes `pins=None, allow_unpinned=True`. The shapes ovos-core derives (`intents`, `converse`, `fallback`, `fallback_unstamped`, `extra_topics`) each need `native_skill_id` and their own argument. `allow_broadcast_ping` and `probe_topics` are for questions that change and reveal nothing. It reads the listener's stamp, so it means something only behind the HiveMind listener. `source` equal to the peer is not proof that the connection sent the topic: `Message.forward` keeps `source`, so a message a skill derives from the connection's own and sends under another topic passes as sent by it. `peer_parts(peer)` gives the stamp's four fields, or None; with the listener's eight-hex suffix, a name made of digits is refused there, as it is where an id pushed along by the client lands ("app::42::7::bob::deadbeef"). The module's docstring says the rest.

### Phrases the engine missed: `second_chance`

`Phrases({"en": Lexicon.from_mapping(data), "fr": ...}, default="en")` matches a sentence to an authored phrase with the same content words. The word lists are the skill's, from its locale files; all four (`function_words`, `polite`, `openers`, `negations`) are required. A negated sentence (a negation may be several words), a phrase with a slot, and a form two commands share match nothing. Latin alphabet only: accents are taken off and letters with none to take off read as their base letters (Turkish ı and İ as i, ø as o, ł as l, æ as ae), and a sentence with a letter or digit of another script anywhere in it is not read at all and matches nothing, so a "don't" in another language ("не", "不要") cannot be read past. A sentence longer than `MAX_CHARS` (1000) characters matches nothing and is not read for a negation either. `add` takes a list of phrases (one string raises `TypeError`); `max_words=None` is the usual 14, and a cap that is not a whole number of 1 or more raises `ValueError`. Without `default`, a language with no list matches nothing.

### Location and a direct request

- `request_location.request_location(context, data=None)`: a copy of the first location a request carries under `location`, `client_location`, `browser_location` or `client.location`, or `{}`, holding only `request_location.FIELDS`: the city, region, country, coordinates, time zone, and a transit agency and stop, as the City skills and `place` read them. A street address or anything else the client put there is left out, and changing the copy changes nothing in the message. It is still the client's own word: send on only what a service needs.
- `direct_http.post_json(url, payload, *, headers=None, timeout=(3, 70), max_bytes=524288, accept=(200,), send_token_to=None, max_seconds=90.0)`: one POST with no proxy from the environment, no redirect followed and a bounded reply. It raises `ValueError` or `requests.RequestException` and adds no credential.
  - Time: `timeout` bounds each wait, and `max_seconds` the whole request: when it is up the connection is shut and `requests.Timeout` raised, also while a server sends its headers or its body a byte at a time. It cannot cut short what comes before the connection is watched: finding the host's address, opening the connection (to each address tried) and, for https, the TLS handshake. Only `timeout`'s connect part bounds the last two, so a server that drips its handshake holds the request that long, past `max_seconds` if it is shorter. A `max_seconds` that is not a positive number is the usual 90.
  - The reply is asked for uncompressed (`Accept-Encoding: identity`, over whatever the caller set). A reply with another `Content-Encoding` is refused before its body is read, as is a refused status or a redirect.
  - The kit's service token is taken off for any URL that is not one of the platform's services, unless the URL is exactly `send_token_to`: any token the kit has read from the file, not only the current one, written `Bearer` with any spacing, under a header name with spaces around it. The City service is not in `service_auth.SERVICES`, so a skill that sends it the token has to name it there.

## Non-repeating choices

Import `ShuffleBag` from
[`thalovant_skillkit.selection`](../thalovant_skillkit/selection.py) when a skill
cycles through sounds, questions or dialog lines. It keeps each equal item once
and draws every item before reshuffling. Adjacent draws differ whenever the pool
has at least two items. An empty input raises `ValueError`; a one-item pool always
returns that item.

```python
from random import Random
from thalovant_skillkit.selection import ShuffleBag

sounds = ShuffleBag(["duck.ogg", "bear.ogg", "robot.ogg"], rng=Random(7))
first = sounds.draw()
assert sounds.draw() != first
# Another speaker may have played in between this speaker's requests.
assert sounds.draw(avoid=first) != first
```

`draw(avoid=item)` replaces the previous-draw rule with the caller's chosen item.
If that item is the only one left in a larger pool, the bag starts a fresh cycle
to avoid repeating it. Each bag owns its history and lock; the skill owns speaker
state, lifetime and compound playback operations. Pass a seeded `random.Random`
for repeatable tests. To vary spoken lines, select through OVOS's public
`speak_dialog` rendering callback so native rendering and message metadata remain
available; the helper itself neither formats nor plays its items.

## Fallback priorities

[`ThalovantFallbackSkill`](../thalovant_skillkit/skill.py) defaults to priority
**100**; the CLI scaffold defaults to **98**. Define a narrow `can_answer`
and return text or `None` from `reply`. `handle_fallback` speaks a truthy reply
to the message it was given (`speak_to`, so the room that asked hears it in its
language) and returns `True`; an empty reply returns `False`. If you override
`initialize`, call `super().initialize()` to retain registration.

[`resolve_priority(settings, default, band=(90, 101))`](../thalovant_skillkit/fallback.py)
reads `fallback_priority`, converts it with `int()`, and accepts only values
strictly between the band endpoints: **91–100** by default. Missing, invalid
or out-of-band overrides return the supplied default, without clamping.
This helper does not validate that the default itself lies in the band;
`check` validates declared fallback priorities separately.

`register_once(skill, handler, priority)` returns whether registration happened.
An already registered handler is left alone, including its existing priority;
calling it again does not move that handler to a new rung.

## Questions and answers

New in 0.43.0: `thalovant_skillkit.ask` (asking, and silence) and `thalovant_skillkit.answers` (what the reply means). Both are imported by name, not from the package root.

### Asking

```python
from thalovant_skillkit.ask import Asker, Patience, line

class CoinSkill(ThalovantConversationalSkill):
    def initialize(self):
        super().initialize()
        self.asker = Asker(self)

    def handle_start(self, message):
        lang = self.lang_of(message)
        self.asker.ask(message, self.dialog("heads.or.tails", lang),
                       answers=("heads", "tails"),
                       patience=Patience(reminder=line("take_your_time", lang),
                                         lapse=line("lapse", lang)))

    def converse(self, message):
        ...                          # read the answer
        self.asker.answered(message)
```

`Asker.ask(message, text, answers=, lang=, written=, meta=, untrusted=, display=, patience=)` sends the line with `expect_response`, so the device listens without a wake word, and remembers it for the session (`pending(message)` returns a `Question`). `message` is the utterance that led to the question. The rest is `speak_to`'s.

On the wire:

| Field | Meaning |
| :--- | :--- |
| `data.expect_response` | The line is a question. |
| `data.meta["expect"] = {"answers": [...]}` | Phrases the player is likely to say, for the device's recogniser: at most 12, each at most 60 characters. Each is cleaned as outside text; an over-long one is left out, not cut. Only on questions. Other `meta` is kept, `thalovant_untrusted` included. |
| `data.meta["expect"]["idle"] = true` | A reminder or a closing line, worth saying only to a silent room. |
| `context["answer_window_ms"] = 15000` | Set by a device that will listen for an answer, and for how long; read it with `ask.answer_window(message)`. |
| `context["answering"] = true` | Set by the device on an utterance heard in the window after a question; read it with `ask.answering(message)`. A client can write it, so use it to tune behaviour and never to allow anything. |

`expect_meta(answers, lang, meta)` builds that `meta` for a skill that sends its question another way.

### Silence

`Patience(reminder=, lapse=, window=None, margin=3.0, everywhere=False)` is opt-in, and applies to a client that declares it will listen: `context["answer_window_ms"]` (1000 to 30000) on the utterance, read with `ask.answer_window(message)`. A chat client, or a device that declares none, gets the question and no reminder; `everywhere=True` reminds those too. Both lines carry `meta["expect"]["idle"] = true`, so a device that has heard somebody since can drop them unsaid. When nothing is heard from the session, the reminder is said once, as a question with the same expected answers and forwarded from the same originating message; if that also meets silence, the lapse line is said, not as a question. There is never a second reminder. Either line may be None, a string, a `Line(text, written, meta, untrusted)`, or a function called when it is due that returns one of those; a reminder function returning None means the question no longer stands, and nothing more is said. Functions run on a timer thread and should not block.

A device that sends `recognizer_loop:audio_output_end` for the session restarts the wait from the real end of the words (an end heard before half the estimated speech is taken for an earlier line's). Until then, and for a device that sends none, the delay is an estimate: the characters at 14 per second (6 for Japanese, Chinese, Korean and Thai scripts), plus the `<break>` pauses (of a `Speech`, or of a plain string that is sent as markup; a plain string is otherwise counted character by character as written, and `untrusted` words as cleaned, with no pause), plus `window` (None: the device's declared one, or 15 s), plus `margin`, and never over 180 s.

Reminders end on any utterance from the session (the kit follows `recognizer_loop:utterance` and the spec topic), on `mycroft.stop` or `ovos.stop`, on a new question, on `answered` or `cancel`, and on `close`. Unloading the skill closes its askers (the asker wraps that skill's `default_shutdown`). They are timers in the skill's process: a restart forgets them. One question is kept per session, 256 sessions and ten minutes by default.

`ask.line(name, lang)` gives the kit's own `take_your_time`, `lapse` and `didnt_catch`. They exist in English and French only and have not been reviewed by a second person; every other language gets None, never English.

### One re-ask

`may_reask(message)` is true while the session's question has not been asked again; it changes nothing, so `can_converse` may call it. `reask(message, text)` asks it again once, with the same answers and patience, and returns None afterwards.

A card asked with `untrusted=True`, or with `meta={"thalovant_untrusted": True}`, is kept as it was sent, cleaned (with the mark alone, the first send shows the card as the skill built it: clean it first), and a reminder or a re-ask that shows it again carries `thalovant_untrusted`, whatever its own words are.

The question is sent outside the asker's lock, so a skill whose `speak_to` takes the skill's own lock does not deadlock against another of its threads that holds that lock and calls the asker. A reminder is still sent while the asker holds its lock: a skill whose `speak_to` waits for a lock must not hold that lock while it calls `ask`, `reask`, `heard` or `pending` from another thread, or a reminder due at that moment waits for it and it waits for the reminder. When questions for one session are asked at once, the asker keeps the one whose sending finished last (with its patience; one that said nothing changes nothing), which is the one the device most likely heard last; handlers start in the order messages arrive but are not guaranteed to finish in it. For the same reason `heard` silences only a question asked before `heard` was called (0.46.1): the bus handler of an utterance may still be waiting for the asker when the skill's handler for that utterance asks, and that question keeps its reminder. Such an utterance still silences an earlier question that was being sent when it arrived, if that one is put back. A bus that calls handlers inside `emit` (`testing.DeliveringBus`) calls `heard` after that handler has returned, and the question is silenced there.

### Reading the reply

| Function | Reads |
| :--- | :--- |
| `answers.reply_kind(utterance, lang, kinds)` | `stop`, `repeat`, `skip`, `dont_know`, `yes`, `no`. Pass only the kinds your question has a use for. |
| `answers.yes_no(utterance, lang)` | True, False or None. |
| `answers.choice_index(utterance, choices, lang, years=False)` | A letter, ordinal, number or the text of a choice, from 0. A choice may be a tuple of ways to say it. |
| `answers.near_miss(utterance, lang, choices, phrases=, answering=)` | Probably an answer, misheard or ambiguous. |
| `answers.words(kind, lang)`, `answers.phrase(kind, lang)` | The words themselves, for `answers=`. |

An answer or control has to be the whole utterance, give or take hesitations, "I think it's" and "please" (the language's own answer prefixes and suffixes): "set a timer for five minutes" and "stop the music" read as nothing, and so do "play Titanic", "who directed Titanic", "turn off the office lights" and "not Titanic". Around a choice, English, French, German, Spanish, Italian, Portuguese and Dutch also take a short hand-written list of the words people put there ("the", "yeah", "of course", "how about", "my guess is", "the movie", "isn't it"; "in" and "the year" before a year), so "the Titanic" and "how about Titanic" are Titanic. A misheard choice still counts when it is close enough (0.85 alike, and 0.1 ahead of the next) and holds no word of refusal the choice does not hold ("not", "pas": a one-word "no" line of the language, or a word at least a quarter of its longer "no" lines share, of two letters or more). A refusal word that is part of a word of the choice, or close to one, is no refusal ("no body" is Nobody, Spanish "frio" is "A sangre fría"); in Chinese and Japanese a refusal counts only at the start of the reply. A yes or a no never loses a word of a "no" as a courtesy: French "oui, non" is neither.

`choice_index` reads a choice's own text first, as written or with its numbers as digits: "four" among 2, 4, 6 and 8 is the 4, "one" among "three", "one" and "two" is "one". Where a choice is a number, a number said names that choice or nothing, never an ordinal ("one" among 1999, 2001, 1984 and 2010 is no answer), while an ordinal ("the second one") and a letter still count. Letters and ordinals reach four choices; "the fourth one" counts with four or more, and "the last one" only with exactly four, because the reviewed words say it of the fourth (a fourth is told from a "last" by the number it reads as, so a language the number parser does not read keeps all of them to exactly four). Number words are read by `ovos-number-parser` and, where it reads nothing, from the language's own answer lists: a line such as "number four" beside "number 4" makes "four" the number 4. Where the lists hold no such pair and the parser cannot read the language, a number word among number choices is read as an ordinal (Hungarian "négy", Korean "넷" and "4번", Japanese "4番": see AUDIT.md). Two numbers said in a row are joined: "nineteen ninety nine" is 1999, and "two four" is 24. With `years=True` the utterance must read as the year alone. A language without words reads nothing, a choice said exactly as written included.

`near_miss` is a guess for asking again, not for acting. It needs the utterance to be about as long as a choice, to hold no word of another skill's request ("turn on", "timer", "weather") that no choice holds, and either to name part of two choices or to read like one (0.72 alike, 0.65 with `answering=True`; the second was set from a handful of examples, not from recordings). Where the utterance and a choice start with the same word of up to three letters, only what follows it is compared. One of `phrases` said as it is is an answer, not a near miss, even when it is the start of two choices. Short words stay noisy: "le pain" is still read as "Le Parrain". Such a list of words cannot be complete: a short command that sounds like a choice can still be taken.

The words are copied, not translated, by `scripts/import-answer-words.py` from the reviewed vocabulary of Pop Quiz (commit `70726fa`: controls, letters, ordinals, answer prefixes and suffixes) and Twenty Questions (commit `14355c6`: yes, no, hesitations, request words), into `answer_words/<locale>/words.json`. A language neither has gets none. `stop` carries Pop Quiz's wording, so it includes lines such as "stop the quiz".

### A question card

`display.choices(question, answers, subtitle=, identifier=, ttl=, lang=)` shows a question with the answers to pick from. `answers` are `(key, label)` pairs.

| Part | Holds |
|---|---|
| `kind` | `list`, so every screen can draw it |
| `title` | the question, cut with `…` past 120 characters |
| `body` | the whole question, only when the title was cut |
| `subtitle` | what the skill gives, such as `3 / 10` |
| `items[].id` | `choice.<key>`: this is what marks a row as an answer |
| `items[].label` | what a player says; a screen that takes a tap sends it |
| `items[].value` | the key in capitals when it is one letter |

Pass it as `display=` to `Asker.ask`; the reminder and a re-ask keep it, the closing line does not.

## Volatile session state

Import `SessionStateStore` explicitly from
[`thalovant_skillkit.sessions`](../thalovant_skillkit/sessions.py). Its constructor
is `SessionStateStore(max_entries, default_ttl=None, clock=time.monotonic)`.
It stores application values under the session IDs your skill supplies.
`max_entries` must be a positive integer; no TTL is applied by default.

| Operation | Contract |
|---|---|
| `store[key] = value`, `store.set(key, value)` | Apply default TTL and move the key to the newest write position. Evict the oldest-written live entry if full. |
| `store.set(key, value, ttl=seconds)` | Override relative TTL for this write. `ttl=None` disables expiry. |
| `store.set(key, value, expires=deadline)` | Absolute deadline in the injected monotonic clock's domain. Cannot be combined with `ttl`. |
| `store[key]`, `get`, `in`, `len` | Observe live entries; reads do not extend TTL or refresh eviction recency. Missing indexing raises `KeyError`. |
| `store.prune()` | Atomically remove currently expired entries and return `{key: value}` for those removals. Earlier lazy removals are not retained for reporting. |
| `store.remove(key, expected=value)` | Remove only if the live value is that exact object (`is`); return a boolean. Omit `expected` for unconditional live removal. |
| `pop`, `popitem`, `del`, `clear` | Dictionary-style removal of stored references. No playback, scheduler or resource cleanup is performed. |
| `keys()`, `values()`, `items()`, iteration | Snapshots of live entries. The values themselves are not copied. |
| `setdefault(key, default=None)` | Atomically preserve a live value or insert the default using the default TTL. |
| `store.lock` | Per-instance reentrant lock for compound operations and mutable values. |

Expiry is lazy, with no timer thread or lifecycle callbacks. TTLs must be
finite and nonnegative; absolute deadlines must be finite. A zero TTL or past
deadline removes that key's old value without evicting another live entry.
In-place value edits do not refresh TTL; call `set` when an accepted turn should
renew it. Turn budgets, anonymous-session policy and resource cancellation
remain the skill's responsibility. Hold `store.lock` across a compound update,
including `update()` when the whole batch must be atomic; keep blocking I/O and
playback waits outside it.

```python
from thalovant_skillkit.sessions import SessionStateStore

now = [0.0]
states = SessionStateStore[dict](max_entries=2, default_ttl=10, clock=lambda: now[0])
old = {"turns": 1}
states["room-a"] = old
states["room-a"] = {"turns": 1}  # Equal contents, different conversation object.
assert not states.remove("room-a", expected=old)
with states.lock:
    state = states["room-a"]
    state["turns"] += 1
    states.set("room-a", state)
now[0] = 10.0
assert states.get("room-a") is None
```

## Test helpers

[`testing.message`](../thalovant_skillkit/testing.py) builds an actual bus
`Message` when available, otherwise a small data/context double. Defaults:
`utterance=""`, `lang="en-US"`, `msg_type="recognizer_loop:utterance"`.
Optional `session`, `location`, `site_id` populate context; an explicit context
key wins over these defaults. Extra keywords populate message data.
`testing.FakeBus` records emissions and registrations; it does **not** dispatch
callbacks or produce replies for `wait_for_response`. `spoken()` and
`spoken_ssml()` read back each sentence and its markup. Use it for small unit
tests, and the following optional helpers for framework integration.

`testing.assert_questions_flagged(bus, allow=())` fails when a spoken line ends
in a question mark (`?`, `？`, `؟` and others; `;` in Greek) and was sent without
`expect_response`, so the device would not listen for the answer.
`unflagged_questions` returns those lines. Name a rhetorical line in `allow`,
whole or as a compiled pattern. `speak_to` logs the same case at debug level,
without the words; nothing is flagged for you. `FakeBus` does not dispatch, so a
test of `ask.Asker` calls `asker.heard(message)` itself and passes `timer=` to
fire reminders by hand.

`testing.DeliveringBus` is a `FakeBus` that also delivers: each handler registered for a message's type is called in
the emitting thread, and `once` hears one message. `testing.FakeRouter(bus)` is the hub's home router, scripted, for a
skill that asks a household's home with [`connector.ConnectorLink`](#thalovant_skillkitconnector-asking-the-home-through-the-router);
it needs a bus that delivers (`DeliveringBus`, or the bus of `skill_harness` below).

```python
from thalovant_skillkit.connector import ConnectorLink
from thalovant_skillkit.testing import DeliveringBus, FakeRouter

bus = DeliveringBus()
router = FakeRouter(bus)
link = ConnectorLink(bus, "my-skill.thalovant", routed_wait=0.2, answer_wait=0.5)
router.answers["pause"] = {"response_type": "action_done", "speech_key": "music_paused"}
outcome = link.ask(FakeRouter.stamped("pause", links={"sonos": "online"}), "sonos", "pause")
assert outcome.kind == "answer" and router.last().data["verb"] == "pause"
```

| `FakeRouter` | What it does |
|---|---|
| `mode = "answer"` (default) | Says `routed`, then answers: the next entry of `script`, else `answers[verb]`, else `default`, else a plain success. An answer that names no `origin` gets the dialect's own, as the router writes it. |
| `mode = "routed"` | Says `routed`; the home never answers (the skill's own `TIMEOUT`). |
| `mode = "silent"` | Says nothing (a hub with no router: `UNROUTED`). |
| `mode = "hold"` | Does nothing until the test calls `routed(request)` and `respond(request, answer)`: requests that cross, an answer after the wait ended. |
| `script` | Answers for the next requests, in order; an entry may be a mode name for that one request. |
| `delay` | Seconds between `routed` and the answer (a late answer). |
| `session`, `respond(..., session_id=, request_id=, stamp=False)` | Answers a skill must not take: another session's stamp, another request's id, no stamp of the router at all. |
| `FakeRouter.hub_error(code, delivered=None)` | One of the router's own answers (`origin: "hub"`), to script or to pass to `respond`. |
| `FakeRouter.stamped(text, *, device="7", links=None, home="unavailable", session=None, lang="en-US", **data)` | An utterance as it reaches a skill on a hub: `message(...)` with the speaking connection and the router's two stamps. Two households can share a `session`. |
| `requests`, `last()`, `wait_for(count, timeout=5.0)` | Every request received; the last one; the requests once `count` arrived (handlers on other threads). |
| `close()` | Stops listening and drops answers still waiting for their `delay`. |

Like the router, it answers `not_available` to a request that was not forwarded from an utterance it stamped (no
`device` under the dialect's context key, or no `peer`), and says nothing to a request without an id. It stamps the
session of the request itself, `default` where there is none. It does not check verbs or arguments: that is the
connector contract's job, not this double's.

Install with `python -m pip install --pre "thalovant-skillkit[testing]==0.46.3"`;
this selects the OVOScope prerelease test stack. The old `[skill]` and `[fleet]`
extras are empty compatibility
names: their dependencies are already included in the base install.

Import integration helpers from
[`testing_ovos.py`](../thalovant_skillkit/testing_ovos.py). Importing that module
does not itself load OVOS. **Enter XDG isolation before importing tested skills
or OVOS**, since upstream modules can cache environment paths at import time.

| Helper | Defaults, ownership and result |
|---|---|
| `isolated_xdg(root=None)` | Context manager yielding a `Path`; sets four XDG variables and restores previous values. Temporary roots are deleted; an explicit caller-owned root is retained. |
| `skill_harness(skill_type, *, skill_id, settings=None, scheduler=True, scheduler_autostart=False, bus_options=None, **skill_options)` | Yields `SkillHarness(skill, bus, scheduler)`. Constructs upstream dispatching `FakeBus`, isolated settings and, by default, `ScheduledEventService` with no timer thread. Drive its public `tick()` when testing scheduled work. Extra skill options go to the constructor. |
| `managed_minicroft(skill_ids, **options)` | Yields upstream `get_minicroft(...)`; always calls `croft.stop()` on exit. Options such as `default_pipeline` are passed upstream. Does not add XDG isolation. |
| `capture_turn(croft, source, *, timeout=30, **capture_options)` | Runs and finishes upstream `CaptureSession`; raises `AssertionError` on timeout. Capture options such as `eof_msgs`/`terminal_signals` go upstream. Returns `CapturedTurn`. |
| `deferred_capture_gc()` | Applies the scoped finalizer workaround only for exactly OVOScope `1.8.5a1` + pyee `12.1.1`. Other versions retain normal GC behavior. |

The harness shuts down its skill before its scheduler, then closes the bus and
restores its settings-path override. It isolates paths internally, but cannot
undo OVOS imports made before entry. Environment/class-property patches are
process-wide: use separate workers instead of overlapping threaded scopes.
Put `deferred_capture_gc()` outside MiniCroft owners so they stop before its
final collection; do not invoke it inside a bus callback.

`CapturedTurn.messages` is the full captured message list, not a session-filtered
list. `of_type(topic)` selects an exact topic. `spoken` returns canonical
`ovos.utterance.speak` text when present, otherwise legacy `speak` text.
`spoken_ssml` returns the `utterance_ssml` of the same messages, `None` where absent.
`session` is the latest captured carrier matching the source's declared session
ID, deserialized to an OVOS Session; it is `None` when the source declares no ID.
Completion alone does not prove correct routing, replies or session isolation:
assert those outcomes in your test.

`turn.for_session(session_id)` returns a view containing only messages with that
explicit session ID. Filter first, then use `spoken`, `audio` or `audio_stops` to
assert the intended room's output. `audio` returns decoded remote bytes and their
extension, or a local URI, with the original message for routing checks. It never
opens or plays a URI. Malformed audio payloads raise `AssertionError`.
See [per-speaker speech and audio assertions](testing-audio.md) for examples,
namespace handling, and the distinction between queued output and audible sound.

## Source and fleet checks

[`check_all(source_root)`](../thalovant_skillkit/checks.py) returns a list of
problems, empty on success. It checks entry-point/class declarations with AST,
package-data declarations with a text heuristic, fallback priority and the
locale contract. It does
not import an installed plugin or inspect a built wheel. Discovery expects a
root-level `thalovant_skill_*` package.

The locale baseline is `en-US`, with supported locales listed in
`locale/supported.json`. Checks cover missing baseline resources, JSON and regex
syntax and shared technical metadata. Placeholder **sets**, not occurrence
counts, must match; `fr-FR` retains the existing placeholder-parity exemption.
Passing these checks does not establish translation quality or intent accuracy.

`check_intent_templates(source_root)` reads every `.intent` line under every
locale directory, listed in `supported.json` or not, the way OVOS reads it: as
an OVOS-INTENT-1 template, expanded by ovos-spec-tools. `(a|b)` is a choice,
`[x]` and `[a|b]` are optional, `<name>` stands for the lines of `<name>.voc`
anywhere under that language's directory, and `{name}` is a slot. OVOS skips a
line it cannot expand, with a log line and nothing else, so each of these is an
error naming `file:line` and what to write instead: brackets that do not pair,
a line that is only a `{slot}`, a `<name>` with no `.voc` in that language, a
`|` outside a group, two slots with no word between them. The check runs under
`check` and `check --fleet-only`. The fleet comparison expands lines the same
way, through `intents.expand`, and a line OVOS skips publishes no sentence.

| CLI option | Effect |
|---|---|
| `check [directory]` | Local contracts plus the default published fleet model when the skill has intents. Directory defaults to the current directory. |
| `--no-fleet` | Disable the published model. Without `--fleet`, only local contracts run. |
| `--fleet-only` | Skip local contracts, except the [speech markup check](#what-the-check-reports) and the intent template check; incompatible with `--no-fleet`. |
| `--model ID\|DIR` | Override `thalovant/thalovant-m2v-intents` with a Hub model or local model directory. |
| `--fleet DIR` | Add corpus files `<lang>.json`; report source lines and near paraphrases. The model comparison still runs unless disabled. |
| `--no-near`, `--threshold 0.85` | Disable corpus paraphrase comparison, or set its similarity threshold. These do not disable/configure the trained classifier comparison. |

For an offline corpus-only comparison, combine `--fleet DIR --no-fleet --no-near`.
Missing corpus languages and skipped comparisons appear as notes. Read them.
New blocking duplicate claims fail; model predictions, close paraphrases and
already-published collisions are reported for review. A `ModelUnavailable`
failure is a visible local skip but fails when `GITHUB_ACTIONS` is set.

CLI results: `0` means no blocking problems, `1` means checks failed, and `2`
means invalid usage. Local offline skips can therefore return `0`.
`new NAME [--directory DIR] [--priority 98]` accepts priorities 91–100 and
refuses to overwrite a nonempty directory (exit `2`). See
[cli.py](../thalovant_skillkit/cli.py) for complete arguments.

## Built-artifact checks

[`check_artifacts(source_root, *, wheel=None, sdist=None, ...)`](../thalovant_skillkit/artifacts.py)
returns problem strings. At least one archive is required. It compares declared
files by SHA-256, checks archive paths/member types/duplicates and basic package
metadata, and requires wheel/sdist package names and versions to agree when
both are supplied. It does not build, extract, install, import or fetch anything.

| CLI option | Meaning |
|---|---|
| `check-artifacts [directory] --wheel PATH --sdist PATH` | Validate one or both existing archives against the source checkout. |
| `--package DIR` | Repeatable import-package directory. Omission discovers the first root-level `thalovant_skill_*`; use explicit `--package src/package_name` for a src layout. |
| `--runtime PATH` | Additional source-relative file/directory required in both supplied artifacts at that relative path. |
| `--source PATH` | Additional source-relative file/directory required only in the supplied sdist, such as regeneration inputs. |
| `--wheel-exclude PATH\|GLOB` | Reject matching wheel files, exact paths or directory prefixes. Repeatable. |
| `--wheel-count 'GLOB=N'`, `--sdist-count 'GLOB=N'` | Exact inventory counts; quote globs so the shell does not expand them. Repeatable; count must be nonnegative. |

All files below declared package directories are expected, except supported
interpreter/tool caches. Wheel paths start with the package directory's name;
sdist paths retain `src/` where applicable. Declared source paths must stay
inside the source root; symlinks are rejected. The validator does not reject
every undeclared extra file: use exclusions/counts for additional policy.
Basic metadata checks do not verify every RECORD hash or wheel-filename field.
Follow this with an installed-plugin smoke test outside the source checkout.
Exit codes are `0` for success, `1` for validation failures, `2` for invalid CLI
arguments, including omitting both archives.

## Service and knowledge clients

[`request_headers(skill_name, skill_version, user_agent, *, url=None)`](../thalovant_skillkit/service.py)
sets User-Agent, a fresh X-Request-ID, skill name and version headers. With
`url`, it also sets the runtime's service token when `url` is one of the
platform's services (see [The service token](#the-service-token)); without
`url`, or for any other host, it supplies no credential.

`post_json(url, payload, *, headers=None, timeout=2.4, attempts=2, client=requests,
max_bytes=2097152)`
returns `response.json()` or `None` after failure. It makes at least one attempt,
returns immediately for HTTP 4xx (including 429), and retries connection errors,
HTTP 5xx and unusable JSON up to the attempt limit without backoff. Timeout is
passed to each request; it is not a total wall-clock deadline. A reply longer
than `max_bytes` (2 MiB unless you ask for more; the argument is new in this
release, so an older kit refuses it) is not asked for again and answers `None`.
`max_bytes=None` is the usual 2 MiB, not no limit. With `requests` and a
`requests.Session` the limit holds only while nothing else reads the body first: not
if the session's own response hook reads `content`, nor if a session class's `request`
reads it or passes `stream=False`. A session class that replaces `request` also reads
a redirect's body without the limit. Another `client` is not limited. The decoded JSON
is **not validated as a dictionary**, despite the return annotation. Validate
the response your skill requires; `None` can also be a decoded JSON null.
It sends the service token to the platform's services and drops one the kit
set for any other URL; a 401 from a service is asked once more, outside the
attempt count, only when the token file then holds a different token.

### The service token

[`service_auth`](../thalovant_skillkit/service_auth.py) reads the runtime
group's token from the file named by `THALOVANT_SERVICE_TOKEN_FILE` (in a
platform runtime, `/home/ovos/.config/thalovant/service-token/token`) and sends
it as `Authorization: Bearer <token>`, only to these hosts, over http or https:
`<service>.thalovant`, `<service>.thalovant.svc` and
`<service>.thalovant.svc.cluster.local` for `thalovant-llm`,
`thalovant-embedder`, `thalovant-knowledge-service`,
`thalovant-weather-service`, `thalovant-joke-service`, `thalovant-news-service`
and `thalovant-popculture-service` (`SERVICE_HOSTS`). Never to a bare service
name, an address, a URL with userinfo, or a host an owner typed in.

| Helper | What it does with the token |
|---|---|
| `request_headers(..., url=url)` | Adds it for a service URL. A skill that sends with its own `requests` call passes the URL it posts to. |
| `post_json` | Adds it for a service URL; removes one the kit set (from `request_headers(url=...)`) for any other URL. |
| `network.JsonServiceClient.post` | Adds it for a service URL as an unredirected header, so urllib never copies it onto a redirect. |
| `knowledge.ask_service`, `knowledge_reply`, `knowledge_answer` | Add it to the caller's `headers` (unchanged dict) for a service URL. |
| `service_auth.with_service_token(url, headers)` | Returns a copy of `headers` fit for `url`; a caller's own `Authorization` is left alone. The kit's own is any token it read from the file (the last eight), also one renewed since, written `Bearer` with any spacing, under a header name with spaces around it. |

- No file, an empty file or one that does not hold a token: no header and no
  error (a file that is not a token logs one warning, never its content).
- The file is read again when it changes (inode, size or modification time),
  so a renewed token is picked up without a restart; a 401 forces one re-read,
  and the request is repeated once only with a different token.
- `requests` already drops `Authorization` when a redirect leaves the host.
- The token is never logged.

[`knowledge_reply(...)`](../thalovant_skillkit/knowledge.py) makes one POST to
`<service_url>/v1/knowledge/answer`, with no retry (except one more request after
a 401 when the service token file then holds a different token). Required keyword arguments:
`service_url`, `prompt`, `lang`, `mode`, `max_sources`, `augmentation`,
`age_policy_setting`, `headers`, `timeout`; `logger=None` is optional.
It returns `KnowledgeReply(answer, policy, augmented=False)`; `provenance` is
`"source"`, `"llm-augmented"`, or `None` when there is no answer.

| Policy constant | Meaning |
|---|---|
| `POLICY_NONE` (`""`) | Ordinary outcome, including blank input or general HTTP/network/JSON failure; does not imply that an answer exists. |
| `POLICY_NO_ANSWER` | HTTP 404: the service found no answer. |
| `POLICY_BLOCKED` | Service age policy filtered the answer; preserve that policy decision rather than substituting packaged content. |
| `POLICY_UNAVAILABLE` | Invalid age-policy configuration or an unavailable age classifier; suppress packaged fallback and report unavailability. |

`parse_age_policy` accepts disabled/absent policy as `None`; enabled policy
requires a boolean `enabled` and an age boundary of 13, 16, 18 or 21 (integer
or its exact string), defaulting to 13. Invalid configuration raises `ValueError`;
`knowledge_reply` converts it to `POLICY_UNAVAILABLE`.
`normalize_ai_augmentation` maps supported values to `on`, `off` or default
`auto`; `knowledge_reply` expects the caller to pass the intended mode.
`knowledge_answer(...)` is the compatibility wrapper returning `(answer, policy)`.
A body that is not a JSON object, streamed or not, is a `ValueError` that
`knowledge_reply` reports as `POLICY_NONE` with no answer; the client is not a
general schema validator beyond that, and caller-input/type errors can still
propagate.

### Saying where a slow answer comes from

A lookup takes a few seconds, most of them after the service has chosen its
source. With `Accept: application/x-ndjson` the service announces the source
first (`{"event": "source", "provider": "wikipedia", "pending": true}`), then
the answer or an error. `ask_service(*, service_url, request_payload, headers,
timeout, lang=None)` posts one question and returns the answer document,
raising what `requests` raises, and `ValueError` for a reply over 2 MiB, the
body of a redirect included. A
`timeout` of `None` (or a pair holding one) is given to `requests` as 60 seconds,
so a service that stops sending cannot hold the call for good. That limit is for
each read. The whole lookup, with or without a notice, has one total deadline:
60 seconds, or a longer number you gave, up to an hour (`requests.Timeout`). It
covers connecting, a proxy's tunnel, the TLS handshake (TLS inside a proxy's TLS
too), the status line and headers, and the body, also when a server sends them a
byte at a time: every connection the lookup opens is shut when the time is up,
and no socket wait is longer than the time left. A 401 or a redirect that arrives
after it is not followed. Two limits: looking up the host's address cannot be cut
short, and a SOCKS proxy keeps only the socket timeout. A `requests.post` or
`Session.request` patched by a test is called as before, without the deadline's
session. Inside a `lookup_notice` the thread reading the reply is woken and closes
it. Such a lookup asks for the stream and tells the visitor what is happening:

| What the service says | What the visitor hears |
|---|---|
| A source, and a slow step follows (`pending: true`) | "From Wikipedia…" at once |
| A source, and nothing follows (`pending: false`) | Nothing: the answer is on its way |
| A source, without saying (an older service) | "From Wikipedia…" if the answer is not there `NOTICE_DELAY` (0.5 s) later |
| Nothing at all for `WORKING_DELAY` (1.2 s) | "Looking it up…", which names nothing |
| An event the kit does not know | Skipped; a malformed source, answer or error, or a stream that ends without an answer, is a `ValueError` |

```python
from thalovant_skillkit.knowledge import knowledge_reply, lookup_notice

with lookup_notice(lambda line: self.speak_to(message, line)) as notice:
    reply = knowledge_reply(...)
notice.names("wikipedia")   # whether the source was already named this turn
```

`lookup_notice(speak)` opens one turn's notice in a context variable, so every
call under it (`knowledge_reply`, or a skill's own `ask_service`) shares it and
the source is named once per turn; `current_notice()` reads it, `None` outside
a turn. A `speak` that raises is logged and never costs the answer. The lines
are `notice_text(lang, provider)` and `working_text(lang)`, from the kit's
`shared_dialog/` in each of the public hubs' eleven languages; `provider_name`
maps the service's ids (`PROVIDER_NAMES`: `web-search` is DuckDuckGo) to the
names a visitor knows. `run_noticing` from 0.26.0 is kept as a no-op wrapper.

## Regional resources CLI

`thalovant-skillkit locales [directory]` checks `locale/regional.json` against
the generated folders. Add `--write` to regenerate and add their tags to
`supported.json`. Exit codes: 0 when current, 1 on errors. A skill without a
manifest needs no migration. `check` also includes this freshness check.


### Authoring a region

Use SkillKit **0.15.0 or later** when a regional translation must also work with
native OVOS intents or code that reads files directly. Keep the common words in
the original language folder and write only the differences in
`locale/regional.json` inside your skill package:

```json
{
  "version": 1,
  "locales": {
    "fr-CA": {
      "source": "fr-FR",
      "overrides": {
        "dialog/garden.watering.dialog": "Cette démo peut parler de la fin de semaine.\n"
      }
    },
    "en-CA": {"source": "en-US", "overrides": {}}
  }
}
```

Each override key is a file path relative to its locale folder. Its value is the
**complete file text**, including `\n` between lines. Keep placeholders such as
`{score}`, JSON keys, vocabulary identifiers before `|`, and regex group names
unchanged. This command copies shared text; it does not translate it for you.

From the skill's repository, run:

```bash
thalovant-skillkit locales --write
thalovant-skillkit check --no-fleet
python -m pytest -q
```

**Expected result:** `fr-CA` contains the Canadian reply plus all the other French
resources. `en-CA` contains the shared English resources. Both tags appear in
`supported.json`, and the checker reports that the skill keeps its contracts.
The earlier fallback test now selects `fr-CA` and expects the new Canadian reply;
update those two assertions after generating this example.

Commit the manifest, generated folders, and updated `supported.json`. Future
edits go in the source language or the manifest, then run `locales --write` again.
Do not edit generated files directly: ordinary `check` reports stale or manually
changed files. `thalovant-skillkit locales` performs the same freshness check
without writing. If a source file is removed, the tool names obsolete generated
files for you to remove explicitly; it never silently deletes them.

Sources must be existing base locales in the same language. Chaining one generated
region to another is not supported. A regional override must name an existing
source file and preserve its placeholders. To add a new resource, put it in the
base locale first. Full validation still belongs to `check` and your tests.
Generation happens during development, with no network calls or extra work when
someone speaks. Generated files are ordinary package data and need the same
wheel checks as other translations.

Start with common regional variants of languages your skill already supports:

| Shared translation | Common regional targets |
| --- | --- |
| `en-US` | `en-CA`, `en-GB`, `en-AU`, `en-NZ` |
| `fr-FR` | `fr-CA`, `fr-BE`, `fr-CH` |
| `es-ES` | `es-MX`, `es-AR`, `es-CO`, `es-US` |
| `de-DE` | `de-AT`, `de-CH` |
| `pt-PT` | `pt-AO`, `pt-MZ` |
| `nl-NL`, `sv-SE` | `nl-BE`, `sv-FI`, respectively |
| `zh-CN` | `zh-SG`; `zh-TW` needs Traditional Chinese wording |

Keep existing regional translations where they already fit. Identical wording
can be inherited honestly; separate folders do not mean separate native-speaker
reviews. Regional English spelling, Canadian French expressions, Swiss German
orthography and Argentine Spanish grammar need contextual review. For Chinese,
[OpenCC's Taiwan configuration](https://github.com/BYVoid/OpenCC#configurations-配置文件)
can help prepare Traditional characters and common Taiwan terms. Check spoken
phrases and regex literals too; conversion does not create a Cantonese translation.
Ask fluent speakers to review important flows before claiming linguistic quality.

## Who is speaking, and what is safe to say or dial

A skill that serves one household's private thing (a media server, the lights, a camera) answers only the
devices that may use it, and says only text that is safe to read aloud. These modules do that for every such
skill. They are the ONE copy: the media and Music Assistant skills each had their own, and the copies had
begun to disagree (the recheck of 2026-11-13).

### `thalovant_skillkit.device`: the router's stamp, and nothing else

The hub's home router writes `context["thalovant_home"]` (and, from router 0.5.0, `context["thalovant_connector"]`) on every
utterance from a connection it vouches for, with `device` (the database id of the row, a string of ASCII digits),
`device_name` (its platform-assigned name, `client-<uuid>`) and `link` (whether that device's own household has a
link to a service at home, and whether it is up). It writes them from the row and overwrites whatever a client
sent, and writes no `device` for a connection it will not vouch for (a preview or chat bridge, no account).
**Everything else that looks like an identity is the client's own word**: `context["peer"]` is
`<useragent>::<id>::<name>::<session>` with a client-supplied user agent and session (`x::1580::y` makes the tail
read as another client's id), and `source`, `site_id`, `client_id` and the session's copies are no better.
This module has no function that reads any of them.

| Name | Returns |
|---|---|
| `device_identity(context)` | `DeviceIdentity(device_id, name)` from the stamps, or `None`. The identity is the `device` id: a stamp without one (only `device_name`, or an id that is not ASCII digits) names nobody. `thalovant_home` decides (every router since 0.4.1 overwrites it on every client utterance); a `thalovant_connector` stamp, when the key is there at all, must name the same device (before router 0.5.0 a client could write it itself, and the first stamp found used to win). Never raises. `.names` is the row name and the row name without `client-`; `.matches(entry)` compares one entry. |
| `link_state(context, connector_id=None)` | `online`, `offline`, `none` or `unavailable`: what the router says about the speaking device's household and one connector (`context["thalovant_connector"]["link"][connector_id]`), or, with no id, Home Assistant's own dialect (`context["thalovant_home"]["link"]`). `unavailable` when the router says nothing, and for a context that names no device. |
| `link_allowed(context, connector_id=None)` | `True` for `online` and `offline`: the household has that link. **The gate for a route through the household's own link** (a home bridge, Home Assistant). Nobody is listed: the router confines every household to its own bridge, and a household switches the feature on for itself by linking. |
| `device_allowed(context, allowed)` | `True` only when an entry of `allowed` names the speaking device. **The gate for a route with one server for the whole hub** (a URL and a token in the skill's settings): deny by default. An entry made of digits (a string or an integer) is an id and is compared with the device's id only; any other entry is a name and is compared with its labels only (folded, whole). Ids are never compared with names: a row NAMED `1580` does not pass a list holding the id `1580`. An empty list, a bare string or bytes (not a list), no stamp, a stamp without a `device`, or an allow-list that raises while it is read is `False`. |
| `device_value(context, mapping)` | What an owner's per-device mapping (`{"1580": "Kitchen", "mark2": "Den"}`) says for the speaking device, read by the same rule (id first, then a label), or `None`. |
| `STAMP_KEYS` | `("thalovant_home", "thalovant_connector")`: the only keys believed. The retired `thalovant_music` is not: a client could write it. |

```python
from thalovant_skillkit.device import device_allowed, link_allowed

def handle(self, message):
    if link_allowed(message.context, "music_assistant"):                   # the household's own bridge
        return self.answer_through_the_home(message)
    if device_allowed(message.context, self.allowed_devices):              # one server for the hub: listed only
        return self.answer_from_the_shared_server(message)
    return self.pass_on(message)            # silently: a stranger learns nothing
```

Each route has its own gate, and a gate opens its own route only. A handler that checked "either gate" first and chose
the route afterwards would let a device with a household link, and no line in `allowed_devices`, reach the one server
the list protects.

**The limit.** The gate cannot tell who wrote the keys. On a hub whose listener does not load the home router
nothing overwrites them, and a client that sends its own stamp is believed (`test_the_gate_cannot_tell_who_wrote_the_stamp_and_says_so`).
The stamp is an identity only where the router runs. A route with one server for the whole hub must stay off on a hub
that is shared: say so in the skill's settings help.

### `thalovant_skillkit.connector`: asking the home through the router

A skill on a shared hub cannot reach a household's network. The home keeps an outbound link to the hub (a home bridge,
or Home Assistant's own integration), and the hub's home router carries each request to the link of the household whose
device spoke. [`connector.py`](../thalovant_skillkit/connector.py) is the skill's side of that exchange, for every
connector id (`sonos`, `music_assistant`, `jellyfin`, `home_assistant`). It is the one copy: three skills had each
written it, with three sets of numbers. New in 0.46.0.

```
skill  --thalovant.connector.request {request_id, connector, verb, args, lang}-->  router
router --thalovant.connector.routed {request_id}-->                                skill
router --thalovant.connector.response {request_id, origin, response_type, ...}-->  skill
```

```python
from thalovant_skillkit.connector import ANSWER, BUSY, CLOSED, HUB_ERROR, UNROUTED, ConnectorLink
from thalovant_skillkit.device import link_allowed

def initialize(self):
    self.home = ConnectorLink.for_skill(self)            # closed when the skill is unloaded

def handle_pause(self, message):
    if not link_allowed(message.context, "sonos"):       # the gate first, always
        return self.pass_on(message)
    outcome = self.home.ask(message, "sonos", "pause", {"target": {"name": "kitchen"}})
    if outcome.kind == ANSWER:                            # the home answered: say its key
        return self.say_key(message, outcome.answer.get("speech_key"), outcome.values())
    if outcome.kind == HUB_ERROR:                         # the router answered instead
        return self.say_hub_error(message, outcome.hub_error, outcome.delivered)
    if outcome.kind == CLOSED:                            # the skill is being unloaded: nothing
        return None
    if outcome.kind == BUSY:                              # not sent: the same line as the router's busy
        return self.say_hub_error(message, "busy", False)
    return self.say(message, "hub_unreachable" if outcome.kind == UNROUTED else "took_too_long")
```

**The request.** `ask` forwards the utterance, so `context["peer"]`, the session and the router's own stamp travel with
the request: the router routes on them, and refuses a request built from nothing (`not_available`). The request id and
the session id are added to the stamp, never put in its place. `source` becomes the speaking connection and
`destination` the router (`thalovant.connector.router`); left alone, the request would be delivered to the device.

**Which answer counts.** One wait per request id, and the id is 128 random bits (`new_request_id()`). An answer, or a
`routed`, is taken only when its data names an id this link waits on, the router's stamp
(`context["thalovant_connector"]`, and `context["thalovant_home"]` for what `ask_home` asked) names the same id, and
the stamp names the session that asked. Anything else wakes
nobody: another household's answer, a stale one, one for a request that already ended, one without the stamp. So two
households that ask the same thing at the same moment with the same session id (a client that never set one is
`default`) each get their own answer (`test_two_households_with_the_same_session_and_the_same_request_each_get_their_own`).
The link keeps the table of waits and nothing else: no last request, no answer, nothing keyed by a room or a device.

**How it ends.** `ask` returns an `Outcome`; `kind` is one of:

| `kind` | Meaning | What a skill says |
|---|---|---|
| `ANSWER` | The home answered. `answer` holds it: `response_type` (`action_done`, `query_answer`, `error`), then `speech_key` and `placeholders`, or `speech` for Home Assistant, and `error_code` for an error of the home's own. | The key in its own dialogs, with `outcome.values()`. |
| `HUB_ERROR` | The router answered itself (`origin: "hub"`). `hub_error` is the code, `delivered` whether the request had already gone home. | Its line for that code (below). |
| `UNROUTED` | Nothing said `routed` and nothing answered within `ROUTED_WAIT`. Also, at once and with nothing sent: the bus client says it is not connected, or the bus still holds an earlier request of this link whose wait for `routed` ran out. And with nothing sent when `max_in_flight` sends of this link are still inside the bus and none came back within `ROUTED_WAIT`. The hub's router is out of reach. | That the hub cannot reach the home right now: not that the home is offline. |
| `TIMEOUT` | It was routed and nothing came back within the skill's own wait. | That it took too long. |
| `BUSY` | Not sent: the link already has `max_in_flight` requests waiting. | The same line as the router's `busy`. |
| `CLOSED` | The link was closed while it waited, or before (the skill is being unloaded). | Nothing. |

After `UNROUTED`, `TIMEOUT` and `CLOSED` the request may still have been carried out at home. `hub_error` is one of:

| `hub_error` | Meaning |
|---|---|
| `not_linked` | This household has no link for this connector on this hub. |
| `agent_unavailable` | Linked, but the link is down, or it dropped while the request waited. With `outcome.delivered` the request had been sent home first: a verb that changes something may have worked, so say "I can't tell if that worked", not "offline". |
| `busy` | Too many requests for this household just now. |
| `not_available` | This device cannot use a household link, or the request lost the router's stamp. |
| `invalid_request` | The router's own check refused the request. |
| `unsupported` | The hub does not know this connector or verb. |
| `timeout` | The home did not answer within the router's deadline. |
| `other` (`OTHER_HUB_ERROR`) | A code this kit does not list (a newer router). |

A home's own error that uses the same word (`timeout` from a server at home, `unsupported` from a bridge) is an
`ANSWER` with `answer["error_code"]`: a different sentence. The kit ships no sentences for these codes: the ones the
skills say name their own service and the thing at home (a bridge, or Home Assistant's integration), so each skill
keeps its own.

**The words in an answer are somebody else's.** `outcome.values(lang=lang)` returns the answer's `placeholders` ready
for a dialog line: text through `outside_text.dialog_safe` (the kit's cleaner, and no mark a dialog line reads as its
own), whole numbers kept, everything else and whatever cleans to nothing left out. `outcome.speech(limit=600, lang=lang)`
returns Home Assistant's own words through `safety.speakable`; say them with `speak_to(..., untrusted=True)`. Names in
an answer's `items` (a list of rooms or players) go through `speakable` in the skill.

**The numbers** are the router's behaviour, not a preference; the reason is written beside each in the source.

| Name | Value | Why |
|---|---|---|
| `ROUTED_WAIT` | 3.0 s | The router says `routed` only after it has checked who is asking and has sent the request home. With every check answered from memory that took under a millisecond when measured; a one-second wait allows for little else, and giving up too early says "the hub is out of reach" for a request that is on its way. A skill asks only after the gate, so a longer wait is only spent when the router stopped a moment ago. |
| `ROUTER_DEADLINE` | 12.0 s | What the router gives the home before it answers `timeout` itself: every connector today, and its default for Home Assistant's dialect. |
| `ANSWER_MARGIN` | 1.5 s | Waited beyond the deadline so the router gives up first and its `timeout` is heard. It looks for overdue requests every half second (its `timeout` came up to 0.48 s late when measured) and other work in the same pass delays it more. |
| `MAX_IN_FLIGHT` | 4 | A handler that asks holds a thread of the bus client's handler pool until its answer, and answers are delivered by that pool: `min(32, CPUs + 4)` threads, shared by every skill of the process. Also the most threads one link has inside the bus. |

`ConnectorLink(bus, skill_id, *, routed_wait=3.0, answer_wait=13.5, max_in_flight=4, validate=None)`. A connector whose
deadline is not 12 s is asked with `answer_wait=<its deadline> + ANSWER_MARGIN`; `ask(..., answer_wait=4.0)` shortens
one request (a probe whose silence is not an error). A wait that is not a positive, finite number is a `ValueError`.

| Name | What it does |
|---|---|
| `ConnectorLink.for_skill(skill, **options)` | The link on the skill's bus under its id, closed when the skill is unloaded (it wraps the skill's `default_shutdown`, as `ask.Asker` does). Call it in `initialize`. |
| `link.ask(message, connector, verb, args=None, *, lang=None, text=None, answer_wait=None, request_id=None)` | One request in the generic dialect. `lang` is the utterance's own when not given; `text` is the speaker's words, for a connector that reads them; `request_id` is one the caller made with `new_request_id()` to log it first (anything else is a `ValueError`). Never raises for what the bus or the home does. |
| `link.ask_home(message, said=None, *, lang=None, conversation_id=None, action=None, answer_wait=None, request_id=None)` | One request in Home Assistant's own dialect (`thalovant.home.*`, stamp under `thalovant_home`): `{request_id, utterance, lang, conversation_id?, action?}`. `said` is the utterance's own words when not given; `action` is sent as the caller built it. Same waits, same rule for answers, same `Outcome`. |
| `link.close()` | Stops listening and ends every request still waiting as `CLOSED`, at once, also one whose send the bus still holds. A request asked afterwards is `CLOSED` and not sent. |
| `link.in_flight()`, `link.closed` | How many requests wait now; whether the link was closed. |
| `validate=` | `validate(connector, verb, args)` runs before a generic request is built: it returns the arguments to send and raises to refuse, and then nothing is put on the bus. For a caller that has the connectors' closed verb sets, which this kit does not depend on. |
| `CONNECTOR`, `HOME`, `NAMESPACES` | The two dialects as `Namespace(name, request, routed, response, router, stamp)`. |
| `session_id_of(message)` | The session id the router echoes for a turn; `default` when the message carries none. |

**What the bus cannot do to a handler** (0.46.1). The request is handed to the bus on a thread of the link's own, and
the handler's waits start at that moment: `routed_wait`, then `answer_wait`, 16.5 s at most with the defaults, and
`close()` ends either. A bus client whose connection drops under the send parks that thread, not the handler: 20 s
with ovos-bus-client 2.11.29a1, which then drops the message. The request is not taken back: if the client reconnects
in that time it goes out after the skill was told `UNROUTED`, as it was asked: the link copies the arguments and a
Home Assistant `action` when it builds the request (0.46.3), so a dictionary the skill fills again for its next
sentence does not change the one the bus holds. What cannot be copied (a lock, a socket) is refused with
`ValueError` and nothing is sent. Until the bus lets go, the link sends nothing more. On a
bus that delivers in the emitting thread (`testing.DeliveringBus`), the router's handlers run on the link's thread,
and a later listener of the request can keep that thread after the router said `routed` or answered. A thread is
counted until the bus's `emit` returns, whatever the router said: a link has at most `max_in_flight` of them. When
all are inside the bus, a request waits for one to come back within its `routed_wait`, and is otherwise `UNROUTED`
and not sent; after one request waited in vain the next are told at once.

Both dialects are asked here because the router waits, answers and stamps the same way for both. What differs stays
with the skill: which route a media skill prefers when a household has both a bridge and Home Assistant, and what a
verb's arguments may be.

Tests: [`test_connector.py`](../test/test_connector.py). A skill's own tests use `testing.FakeRouter` ([Test
helpers](#test-helpers)).

### `thalovant_skillkit.safety`: words to say, servers to dial

| Name | Returns |
|---|---|
| `speakable(value, limit=120, *, lang=None)` | Somebody else's text as words only, never longer than `limit` (at most 2400); `""` for anything that is not text; never raises. The result holds no angle bracket in any form a fold makes one, no `[[` or `]]`, no `://`, and no control, bidirectional, surrogate or private-use character, so nothing can read it as SSML, phonemes or a scheme address. `lang` (0.41) is the language of the reply, which a comparison sign is said in. Details below. |
| `strip_markup(text, *, lang=None)` | The markup step alone, on text of any length: tags removed, comparisons said, every other bracket dropped, `[[` and `]]` broken, characters XML cannot carry turned into spaces. Entities are not read (so it says nothing about what a later reader decodes), addresses and other invisible characters are left. |
| `contains_url(value)` | Whether text carries something address-like. |
| `normalize_base_url(raw)` | `scheme://host:port/prefix` for what an owner typed (a bare `host:port` is http; credentials, query and fragment are dropped), or `""`. |
| `url_problem(url, *, loopback=False)` | Why a URL must not be dialled, or `""`. The host is read as the resolver reads it (`canonical_host`: Unicode full stops and IDNA labels folded to ASCII, a numbers-and-dots host such as `134744072` or `2852039166` as the address it means; a host that cannot be encoded is refused). Refused: an address that is never a household server's (loopback: on a hub that is the hub's own bus; link-local and the other metadata addresses; unspecified; multicast; an IPv6 address that is IPv4-mapped, 6to4 or NAT64 `64:ff9b::/96` judged as the IPv4 address it carries to, and one of the local-use block `64:ff9b:1::/48` refused when it could carry to a metadata or link-local address), a URL that a parser and a client would read as two hosts (a backslash in the host part, or a percent-encoded host), `localhost`, the names a cluster or host gives only to itself (`*.svc`, `*.cluster.local`, `*.internal`, `metadata.google.internal`), a name of a single label (`nas`, `secrets`: the resolver completes it from its search list, and in a cluster that is a Service beside the hub), and a plain `http://` or `ws://` to a public address or name (the token would cross the internet in clear). |
| `address_problem(address, *, loopback=False)` | The address rule alone, for an `ipaddress` object. |
| `canonical_host(host)` | The host as the resolver will read it, or `None` when it cannot be encoded. |
| `vetted_addresses(host, port, *, plain=False, loopback=False)` | The addresses a name resolves to *now*, each checked with `address_problem`; with `plain=True` (an `http://` or `ws://` connection) an answer that is not a private address is refused too, which is where a LAN name that resolves publicly is stopped. The name is asked as a full name (with the root's dot), so the resolver's search list never applies: in a cluster `secrets.infra` stops meaning the Service `secrets` of the namespace `secrets`. Raises `UnsafeAddress` for a name that is never dialled and for a refused or empty answer, `socket.gaierror` when the name does not resolve. |
| `dial_vetted(host, port, *, plain=False, loopback=False, timeout=4.0)` | A TCP socket connected to one of those checked addresses, never to the name again: a name that answers differently a moment later cannot move the connection. The caller wraps TLS around it (`server_hostname=host`). |

A name is never resolved by `url_problem`; a client that dials one goes through `dial_vetted(host, port, plain=<the scheme is http or ws>)` at the moment of the call. A redirect is a new URL: check it with `url_problem` and dial it the same way, or refuse it. `loopback=True` admits loopback and `localhost` for a test server; a skill on a hub never passes it.

What these rules do not see: a private address that happens to be the cluster's own (a pod's or a Service's, such as `10.0.0.1`), written as it is or answered by a name's DNS record, and the hub machine's own non-loopback address. A LAN server is a private address too, so neither the text nor the address tells them apart. Only the network can: the runtime's egress policy is what stops those, and where there is none, nothing here does.

### Words that are somebody else's

A title, a player's name, the answer a home relayed: text a skill did not write is words, and must never become markup.
Two habits, one for each shape:

```python
from thalovant_skillkit.safety import speakable

# a VALUE that goes into one of the skill's own dialogs: clean it first, in the dialog's language.
# `speak_dialog` renders in `self.lang`, so that is the language to name
self.speak_dialog("play.started", {"title": speakable(track["name"], lang=self.lang),
                                   "player": speakable(player, lang=self.lang)})

# the same dialog said in the message's own language: render it in that language, and speak it there
lang = self.lang_of(message)
self.speak_to(message, self.dialog("play.started", lang,
                                   {"title": speakable(track["name"], lang=lang),
                                    "player": speakable(player, lang=lang)}))

# a whole ANSWER somebody else wrote: say so, and the kit never promotes it to utterance_ssml
self.speak_to(message, answer["speech"], untrusted=True)
```

The language given to `speakable` is the one the sentence is said in, or a comparison is worded in one language inside
a sentence of another. `self.lang` and `self.lang_of(message)` differ when a handler answers a room other than the one
`self.lang` describes; `speak_to(..., untrusted=True)` takes the message's language itself.

`speak_to(..., untrusted=True)` cleans the text with `speakable` and sends it as `utterance` only. The one markup it may
travel with is the pacing the kit derives from the cleaned words under the skill's own `SPEECH_STYLE`, with the words
escaped into it; a `Speech` passed this way gives its plain words and loses its markup. Without the mark, a plain string
that holds well-formed SSML is still moved to `utterance_ssml` (a skill's own markup, see [The plain words](#the-plain-words)):
that is exactly what outside text must never reach, and `ssml.strip_tags` no longer hands such a string back (it reads
entities first, removes tags to a fixed point and leaves no bracket).

One limit that is not the cleaner's to close: OVOS's dialog renderer expands `(a|b)` and `[x]` *after* it has filled the
values in, so a value from outside in a dialog can be rewritten by it. A skill that puts long or free text into a dialog
removes `()[]{}|` from it, or says it with `speak_to(..., untrusted=True)`, which renders nothing.

#### What `speakable` does

1. The first 2400 characters are read. Up to 32 characters after them are looked at, only to tell whether the text
   stops inside a number or a word there or at the end of a sentence (three of them for everything but a figure in
   Korean number words, which is followed to its end to see whether digits come after it: "삼십만5000원"), and
   nothing further is: a number that ends the
   2400 stays when a full stop and a space follow it and is left out when a digit does, so two texts that begin with
   the same 2400 characters can differ in that last number. What is looked at beyond them is never said.
   `speakable` and `ssml.strip_tags` read HTML entities until none is left; `strip_markup` reads none and leaves them
   as written. A name without its `;` before an ASCII
   letter, digit or `=` is left as written, as in an attribute (`&copycat`, `?a=1&sect=2`); where that name is `&lt` or
   `&gt` it is still read before a digit ("&lt5") and when it spells a tag (`&ltbreak`), and is otherwise broken after
   its `&`, so no words appear from `R&ltd.` or `?x&gtm=1`.
2. Control, bidirectional and other format characters, surrogates, private-use characters and U+FFFE/U+FFFF become
   spaces. Soft hyphens and word joiners are deleted. A zero-width joiner or non-joiner stays after a character outside
   ASCII or before one; a zero-width space stays beside Thai, Lao, Myanmar or Khmer; tag characters stay in a flag.
3. Tags go, until nothing changes: `<|...|>`; comments, `<!DOCTYPE>`, `<![...]>`, `<?...?>` (each runs to its own end, `-->` or
   `>`, whatever `<` it holds; one left open takes the rest of the text with it); `<name>`, `</name>`,
   `<name/>`; `<name attributes>` with a quoted value, an attribute of the tag's own, or (known tags) only values and
   boolean words, also left unclosed when that clear; links and addresses in brackets. After "< " only a known tag with
   an attribute of its own, `< br />` or `< /speak >`. Wide and look-alike brackets count. A written `\n`, `\r` or
   `\t` inside a tag is read as a break.
4. A comparison sign is said in words ("Comparison words") **only where a number stands right next to it**. The signs:
   `<`, `>`, `<=`, `>=` (also wide, as entities, `</=`, `>/=`, `< =`, `=<` for at most, `<<` and `>>` said once),
   "≤", "≥", "≮" (at least), "≯" (at most), and `!>`, `!<` after a space (at most, at least; in French, which spaces its
   "!", only with a space after the sign too).
   - **A number after the sign.** Between them: spaces and, at most four, a sign of the number's own (`+`, `±`, "−"; a
     hyphen or en dash only when written against what follows), "about" (`~ ≈ ∼ 〜 ⁓ ≃ ≅ ≒`), a currency (`$`, `US$`,
     `USD`, `Rs.`), `pH`, a quote, a bracket or a markdown mark ("never > **60** °C", "x < -5", "≥ $5").
   - **A number before the sign**, alone or with its unit ("5 mg <", "100% >", "5 million euros >", "(5) >",
     "超过5分钟>"), and something after the sign for it to compare with. A name that holds digits is no number ("H2O",
     "v1.2", "COVID-19"), nor is one a full stop follows, nor one at the end of a longer remark in brackets
     ("(see page 5) >"). A unit written apart is one of the symbols or unit words the kit lists.
   - **On the sign's line.** A number on the next line is not next to the sign, and neither is what a number before
     the sign would be compared with ("Score >" above "60 people attended." is "Score 60 people attended."; a line
     break before the sign parts nothing, since a line may begin with it). `speakable` and `ssml.strip_tags` return
     one line, so a "≤" or "≥" left at the end of a line stands beside the next line's number in what comes out and is
     said there; `strip_markup`, which keeps the lines, leaves it as written.
   - **Everywhere else** an angle bracket is dropped (a space, as 0.40.1 did), and "≤", "≥" and "≰" are left as written.
     Nothing is guessed from words, labels or layout: "p < alpha", "LDL > HDL", "Settings > Display" and "按<确定>键"
     lose the sign.
   - Not said beside a number either: arrows and runs (`->`, `<-`, `=>`, `<>`, `>>>`), faces (`>_<`, `>:(`, "love you
     <3"; a lone "<3" is "less than 3"), a `>` that closes a tag-shaped span a service neutralised (`‹br>`,
     `‹audio src='x'>`; a `‹` in running text silences nothing), and a tag that was cut off ("a word <b").
   - In French, Italian, Portuguese and Occitan a preposition that ends the words joins the article after it
     ("5 supérieur au seuil", "5 maggiore del limite").
5. A `www.` address (host and domain) goes whole with its scheme, also with a name or a top-level domain in its own
   script (`www.пример.рф`; a top-level domain in its own script only where it is one listed in `_outside.py`); writing
   that runs on after it stays. Its path goes with it as far as it is ASCII or letters of a script that puts spaces
   between words (`www.example.ru/новости`). In Chinese, Japanese, Korean, Thai, Lao, Myanmar and Khmer the words after
   an address are written against it, so letters of those scripts end the path and stay: "详见www.example.com/abc了解"
   keeps "了解", and so `www.example.com/日本語` keeps "日本語". Every
   other `://` becomes a space (one hidden behind marks or invisible characters loses its colon and its two slashes;
   until 0.46.1 it took every colon and slash of the text with it), and so do the
   colon and slashes of `http`, `https`, `ftp`, `ftps`, `ws`, `wss` and `file` written with a backslash
   (`https:\\host`, JSON's `https:\/\/host`), and the backslashes of a network path to a dotted name or an IPv4
   address (`\\files.example.com\share`; `\\server\share` and `C:\\Users` stay).
   - The two slashes of `//host.tld` or `//1.2.3.4` become a space (after a word, a colon, a dot or a slash they stay),
     and so does the ideographic full stop right after `www` or `www.name` (`www。example。net`). Only those
     characters go. A path ends where a written `\n`, `\r` or `\t` begins, so the words after it stay.
   - **Where an address may begin** (0.41.1): anywhere but right after an ASCII letter or digit, which makes it part of
     another word or name ("awww.so", "9www.example.com" stay). So "visit-www…", "_www…_" and "cdn.www…" lose the
     address and keep what is before it. After a backslash sequence as text writes one (`\n`, `\t`, `\x0A`, `\u000A`,
     `\012`) it begins too, since a later reader may turn the sequence into a break; the sequence itself stays as
     written. A sign that only folds into letters is no letter ("℅www…", "www.example.shop¹"), and a letter
     parted from the address by a Hangul filler or an unassigned code point is not part of it.
   - **Where it ends**: what is written against a domain stays ("-", "_", ".1", "-Konto", "¹"), and so does a sign
     that folds into letters when the letters before it are a top-level domain by themselves ("www.example.com™" keeps
     "™"; until 0.46.1 the sign went with the address). Where they are not, the whole run goes, as before
     ("www.example.c™"). The same holds after a listed top-level domain in its own script ("www.пример.рф-Konto"
     keeps "-Konto"; until 0.46.1 that address stayed whole). The marks of an address's last letter go with it.
   - **A mail address stays whole** ("name@www.example.com", "name@mail.www.example.com").
6. `[[` and `]]` are broken by a space. For this, `://` and `www.`, unassigned code points are looked past as marks
   are: a later reader may drop them (and one may be a mark newer than this Python's tables).
7. Where a reader that decodes entities wherever one can be read, also without its `;`, would still find markup, `[[`,
   `://` or an address in what is left ("&amplbrack;" twice), or where cutting the words short would make such a
   reference ("[&ampamp;#912;" cut before its "2" is "[["), every `&` gets a space after it (0.41.1).
8. Whitespace is collapsed to one line, a longer text is cut at a word and closed with an ellipsis, and the steps are
   repeated until they change nothing. Neither this cut nor the read limit leaves part of a figure: the number a cut
   comes right after is left out with whatever is written against it ("1 | 000", "10 | 万", "1万 | 5000", "10^ | 6",
   "5- | 10mg"), unless its sentence ends there, and so is one written in Chinese numerals that the cut parts
   ("一万 | 五千"). A figure that is whole is sometimes left out too, and so is a word that a cut parts between two
   characters that are also numerals ("千 | 万").

What this costs, by design: a comparison between two words loses its sign ("revenue > target" is "revenue target"),
and so does one whose number stands behind a word ("value > about 60"). The other way round, whatever stands beside a
number is said: "press <1> key" is "press less than 1 greater than key", and a line quoted with `>` that begins with a
number starts "greater than".

Nothing else is rewritten: the text is **not** NFKC-folded. The rules look at a folded view of it and change only what
they find.

So a check of the skill's own that runs **after** cleaning (a redaction of internal names, a blocklist, a length rule)
sees wide and styled letters as written: until 0.41 it saw them folded. Match on
`unicodedata.normalize("NFKC", said)`, or on `text.fold`, and change `said` itself.

#### Comparison words

`lang` is a tag (`fr-CA`, `zh_TW`, `no`). `zh-TW`, `zh-HK`, `zh-MO` and `zh-Hant` get the traditional words (what follows a singleton such as `-x-` is not read). A language
with no row, and a call with no `lang`, get the English words: said in the wrong language the sentence still says what
was written; with the sign dropped it can say the opposite.

| Language | `<` | `>` | `<=` | `>=` | Against written sources |
|---|---|---|---|---|---|
| `an` | menor que | mayor que | menor u igual que | mayor u igual que | partly unverified |
| `ar` | أصغر من | أكبر من | أصغر من أو يساوي | أكبر من أو يساوي | checked |
| `ast` | menor que | mayor que | menor o igual que | mayor o igual que | checked |
| `az` | kiçikdir | böyükdür | kiçik və ya bərabərdir | böyük və ya bərabərdir | checked, needs a suffix |
| `bg` | по-малко от | по-голямо от | по-малко или равно на | по-голямо или равно на | checked |
| `bn` | এর কম | এর বেশি | বা তার কম | বা তার বেশি | checked |
| `ca` | menor que | major que | menor o igual que | major o igual que | checked |
| `cs` | menší než | větší než | menší nebo rovno | větší nebo rovno | checked |
| `da` | mindre end | større end | mindre end eller lig med | større end eller lig med | checked |
| `de` | kleiner als | größer als | kleiner oder gleich | größer oder gleich | checked |
| `el` | μικρότερο από | μεγαλύτερο από | μικρότερο ή ίσο με | μεγαλύτερο ή ίσο με | checked |
| `en` | less than | greater than | less than or equal to | greater than or equal to | n/a (source) |
| `es` | menor que | mayor que | menor o igual que | mayor o igual que | checked |
| `et` | väiksem kui | suurem kui | väiksem kui või võrdne | suurem kui või võrdne | checked, changed |
| `eu` | baino txikiagoa | baino handiagoa | edo txikiagoa | edo handiagoa | checked |
| `fa` | کوچک‌تر از | بزرگ‌تر از | کوچک‌تر یا مساوی | بزرگ‌تر یا مساوی | checked |
| `fi` | pienempi kuin | suurempi kuin | pienempi tai yhtä suuri kuin | suurempi tai yhtä suuri kuin | checked |
| `fr` | inférieur à | supérieur à | inférieur ou égal à | supérieur ou égal à | checked |
| `gl` | menor que | maior que | menor ou igual que | maior ou igual que | checked |
| `he` | קטן מאשר | גדול מאשר | לכל היותר | לפחות | partly unverified |
| `hi` | से कम | से अधिक | या उससे कम | या उससे अधिक | checked |
| `hr` | manje od | veće od | manje ili jednako | veće ili jednako | checked |
| `hu` | kisebb, mint | nagyobb, mint | kisebb vagy egyenlő, mint | nagyobb vagy egyenlő, mint | checked |
| `id` | lebih kecil dari | lebih besar dari | lebih kecil dari atau sama dengan | lebih besar dari atau sama dengan | checked |
| `it` | minore di | maggiore di | minore o uguale a | maggiore o uguale a | checked |
| `ja` | 小なり | 大なり | 小なりイコール | 大なりイコール | partly unverified |
| `ko` | 미만 | 초과 | 이하 | 이상 | checked, needs a particle |
| `lt` | mažiau nei | daugiau nei | mažiau arba lygu | daugiau arba lygu | checked |
| `lv` | mazāks nekā | lielāks nekā | mazāks vai vienāds ar | lielāks vai vienāds ar | checked |
| `ms` | lebih kecil daripada | lebih besar daripada | lebih kecil daripada atau sama dengan | lebih besar daripada atau sama dengan | partly unverified |
| `nb` | mindre enn | større enn | mindre enn eller lik | større enn eller lik | checked |
| `nl` | kleiner dan | groter dan | kleiner dan of gelijk aan | groter dan of gelijk aan | checked |
| `oc` | inferior a | superior a | inferior o egal a | superior o egal a | checked |
| `pl` | mniejsze niż | większe niż | nie większe niż | nie mniejsze niż | checked, changed; weakest evidence |
| `pt` | menor que | maior que | menor ou igual a | maior ou igual a | checked |
| `ro` | mai mic decât | mai mare decât | mai mic sau egal cu | mai mare sau egal cu | checked |
| `ru` | меньше чем | больше чем | не больше чем | не меньше чем | checked, changed |
| `sk` | menšie ako | väčšie ako | menšie alebo rovné | väčšie alebo rovné | checked |
| `sl` | manjše od | večje od | manjše ali enako | večje ali enako | checked |
| `sv` | mindre än | större än | mindre än eller lika med | större än eller lika med | checked |
| `sw` | chini ya | zaidi ya | chini ya au sawa na | zaidi ya au sawa na | partly unverified |
| `th` | น้อยกว่า | มากกว่า | น้อยกว่าหรือเท่ากับ | มากกว่าหรือเท่ากับ | checked |
| `tr` | küçüktür | büyüktür | küçük eşittir | büyük eşittir | checked |
| `uk` | менше ніж | більше ніж | менше або дорівнює | більше або дорівнює | checked |
| `vi` | nhỏ hơn | lớn hơn | nhỏ hơn hoặc bằng | lớn hơn hoặc bằng | checked |
| `zh` | 小于 | 大于 | 小于等于 | 大于等于 | checked |
| `zh-Hant` | 小於 | 大於 | 小於等於 | 大於等於 | checked |

No native speaker has checked any row. A separate agent checked them against written sources (2026-11-28), and
three changed: `et` (eki.ee, "Arvukirjutus"), `pl` (a PWN language advice, number 20242, read only as search text: the
weakest evidence here) and `ru` (gramota.ru 252837, 246327 and 316456, which are about "<=" and ">="). Known limits:

- `az` needs a case suffix on what is compared, which a fixed phrase cannot add.
- `ko` lacks the particle a bare number would take before these words.
- `an`, `ms`, `he`, `sw` and `ja` are partly unverified.

The words are one fixed form each: nothing agrees them with a noun.

Japanese, Turkish and the other rows read a sign as a symbol, where it stands. In `bn`, `eu`, `hi` and `ko` the words
**follow the value**, and are written only when the number stands after the sign ("शुगर 200 से अधिक", "200 초과이면").
The value is the figure ("1,000", "5-10", "5 × 10^9/L"), what is written against it, the marks around it, its currency
and units (`_comparisons.UNIT_WORDS`, which want checking), a second part that belongs to it ("1시간 30분",
`_comparisons.COMPOUND_UNITS`), and the words stand before a Korean particle written against it. Marks that open
before the number and close after its unit are part of the value: "> (60 mg)" is "(60 mg) 초과", as "> (60)" is
"(60) 초과" and "> (60) mg" is "(60) mg 초과". They never pass
another word, a spaced dash, a full stop or another quantity. The sign is dropped (and "≤", "≥" left) where:

- the number is only before the sign ("5분 < 대기"): words said of that number, turned round, would read to a listener
  as the opposite of what was written;
- a number is written against the value ("5kg당2알");
- three digits stand a space after the figure ("200 100mg"): one number or two.

"≤" and "≥" never reach a number past another sign. Past another "≤" or "≥" both stay ("≤ ≥ 5" stays: saying the
second would move its words behind the number and leave the first beside it). Past an angle bracket the bracket is
said, since it cannot stay, and the first sign stays as written, in that cleaning and in every later one: "≤ > 5" is
"≤ 5 초과" (until 0.46.1 "5 이하 초과"). For this, a "≤" or "≥" is left where one of the language's four comparison
phrases already follows its value, also in text that was written so ("≥ 5 이상" stays). One left as written can be said
by a later cleaning that names another language: what counts as a unit, and where the words go, is each language's own.

### Handing a sentence back: `pass_on`

An intent handler cannot decline. `self.pass_on(message)` (`thalovant_skillkit.handback.hand_back`) sends the sentence
through the pipeline again with this skill left out (`blacklisted_skills` in the session), so the other skills answer
it; nothing is said. That the sentence was already handed back is remembered in the process (`HandBackMemory`: bounded,
expiring after five seconds, keyed by the router's device id, the session and the sentence), never in the message: a
context key is the client's to write, and a client that sent the old marker key got silence where another got an
answer. The copy that comes round again (a pipeline stage that does not read the blacklist) is dropped, once; it is told
from the same words said again by its session, which already leaves this skill out. Said again, a sentence is handed
back again (however often; only a copy that carries the skill's own blacklist marker is ever dropped, because nothing per turn that a client cannot choose reaches the skill).
A sentence the bus refused is not remembered. The session of the sentence that goes back names this skill in `blacklisted_skills`; that is the framework's
mechanism and it travels with the answer, so a client that reads its own context can still see that some skill stepped
aside.

### Older kits: the guard for `device`, `safety` and `handback`

A kit before 0.37 has neither `device` nor `safety`, one before 0.38 has no `link_allowed`, `device_value`, `dial_vetted`,
`untrusted=` or `pass_on`, and a hub keeps the kit it loaded at boot, so a skill with a lower floor imports them behind
a guard. The fallback for the gates is to deny everyone:

```python
try:
    from thalovant_skillkit.device import device_allowed, link_allowed
except ImportError:  # a kit before 0.38, still loaded on a hub that upgraded in place
    def device_allowed(context, allowed):
        return False  # fail closed: the skill answers nobody until the pod restarts on the new kit

    def link_allowed(context, connector_id=None):
        return False
```

A skill that requires 0.38 (`thalovant-skillkit>=0.38.2` in its dependencies) imports them plainly.

`connector` is 0.46, and nothing stands in for it: without the module a skill cannot ask the home. A hub
that still holds an older kit hands the sentence back until its pod restarts on the new one. That needs
`pass_on`, so a kit from 0.38 on; with one older than that the skill has nothing to hand back with either.

```python
try:
    from thalovant_skillkit.connector import ConnectorLink
except ImportError:  # a kit without the module, still loaded on a hub that upgraded in place
    ConnectorLink = None

def initialize(self):
    self.home = ConnectorLink.for_skill(self) if ConnectorLink else None

def handle_pause(self, message):
    if self.home is None or not link_allowed(message.context, "sonos"):
        return self.pass_on(message)
    ...
```

#### The guard for `lang` (0.41)

`speakable` has existed since 0.37, so the import succeeds on an older kit and passing `lang=` to it raises `TypeError`.
Ask the loaded function, once, at import:

```python
import inspect
import re
import unicodedata

try:
    from thalovant_skillkit.safety import speakable
except ImportError:  # a kit before 0.37 has no cleaner
    speakable = None

#: The 0.41 cleaner is loaded: it says a comparison beside a number in words and needs no wrapper.
KIT_CLEANS = speakable is not None and "lang" in inspect.signature(speakable).parameters


def words(value, limit, lang):
    if KIT_CLEANS:
        return speakable(value, limit, lang=lang)
    if not isinstance(value, str):
        return ""
    if speakable is None:
        # Nothing else cleans: only letters, marks, digits and plain punctuation are kept.
        # A written "\n" first, or dropping its backslash would join its "n" to what follows.
        unwritten = re.sub(r"\\(?:x[0-9A-Fa-f]{2}|u[0-9A-Fa-f]{4}|[0-7]{3}|[A-Za-z0-9])", " ",
                           value[:2400])
        said = "".join(
            c if c in " .,;:!?'\"()%\u00b0+-" or unicodedata.category(c)[0] in "LMN" else " "
            for c in unwritten
        )
    else:
        # An older kit, still loaded until the pod restarts. Its cleaner lets raw phonemes
        # through, and U+FFFE/U+FFFF, which the SSML escaper deletes: both are closed here. It
        # also drops comparison signs and folds some writing, which ends with the restart.
        said = speakable(value, limit).replace("\ufffe", " ").replace("\uffff", " ")
    # An older cleaner reads entities once, and `speak_to` reads them again: none is left to read.
    said = re.sub(r"&(?=[#A-Za-z])", "& ", said).replace("://", " ")
    said = re.sub(r"(?i)(https?|ftps?|wss?|file):(?=/*\\)[/\\]{2,}", r"\1 ", said)  # "https:\\host"
    # An address an older kit says, also behind a written "\n" or "\u000A".
    said = re.sub(r"(?i)(?:(?<![a-z0-9])|(?<=\\[a-z0-9])|(?<=\\[0-7]{3})|(?<=\\x[0-9a-f]{2})"
                  r"|(?<=\\u[0-9a-f]{4}))www[0-9]{0,3}\.\S+", " ", said)
    said = " ".join(said.split())
    said = re.sub(r"([\[\]])(?=\1)", r"\1 ", said)  # every "[[" and "]]", overlapping ones too
    return said[: max(limit, 0)]
```

A loaded 0.41.0 passes the test above and keeps what 0.41.1 closes (a written `\n` before `www.` among it) until the
restart. Test nothing new for it: it is a patch, and the restart ends it.

On an older kit the stand-in breaks what could make a voice read phonemes or markup, drops `www.` addresses, never
exceeds `limit`, and with no cleaner at all (before 0.37) keeps only letters, digits and plain punctuation.
`self.speak_to(..., untrusted=True)` needs no guard only when the kit that speaks is 0.41: it cleans with the new core
first, also beside an older `ssml`. An older one that is still loaded does not: before 0.38 it has no `untrusted=` and
raises `TypeError`, and from 0.38 to 0.40.1 it cleans with the older cleaner, which lets `[[ ]]` and `www.` addresses
through. Its signature does not tell 0.41 from those, so while an older kit may be loaded give it words already cleaned:

```python
said = words(answer, 2400, lang)
if "untrusted" in inspect.signature(self.speak_to).parameters:
    self.speak_to(message, said, untrusted=True)
else:  # before 0.38
    self.speak_to(message, said)
```

Cleaning twice changes nothing, so this is right on 0.41 too.

Test the signature, not `kit_version()` or `kit_at_least`: they report the package that was imported first, and the
signature is that of the function the skill will call. Import no new name for this: there is none. `strip_markup` and
`ssml.strip_tags` take `lang` from the same release, under the same test. A skill with a floor of
`thalovant-skillkit>=0.41.0` still needs the guard, because a floor says what is installed, not what is loaded. A skill
whose floor is below 0.37 keeps its own stand-in for `speakable is None`.

#### Where the hub's cleaner differs

The home router speaks a relayed answer through `thalovant_connector_spec.speech.clean_speech` and keeps no copy of its
own. From spec 0.7.0 that cleaner runs a copy of this kit's core (`_outside.py` and `_comparisons.py`), carried whole
from a kit release. The copy read on 2026-12-25 (spec 0.9.1) is the core of kit 0.44.0, which 0.45.0 and 0.46.0 did not
change. Until the spec carries the core of 0.46.1, the hub's cleaner does what this kit did before it:

- a comparison sign reads the number of the next line;
- "> (60 mg)" puts the words inside the bracket, in the languages that say them after the value;
- "≤ > 5" gets two sets of words in those languages;
- a `://` hidden behind a mark takes every colon and slash of the text;
- a cut can leave part of a figure written in numerals ("三千" of "三千五百");
- "www.example.com™" loses its sign, a path in Cyrillic or another script with spaces stays, and "www.пример.рф-Konto"
  stays whole.

One shared speech vector, "an address with a mark between", expects the older answer; `test/test_shared_speech_vectors.py`
lists it. With spec 0.6.0 the two differ more; the 0.6.0 cleaner:

- drops comparison signs ("temp > limit" is "temp limit", "x < -5" is "x -5");
- lets `[[ ... ]]` through (also from `&#91;&#91;`), and U+FFFE/U+FFFF inside `[[` or `://`;
- folds the whole text with NFKC and turns joiners and soft hyphens into spaces;
- reads entities once, so cleaning twice can differ;
- says `www.` addresses and the names inside `<|...|>`;
- swallows bare words with an attribute list ("p < alpha level = 0.05 ..." becomes "p"), and removes `<!Danger>`.

## Shared runtime plumbing

Use these helpers when your skill needs them; they start no network work merely
by being imported. A skill still owns its topic, record schema, session ownership,
spoken fallback and freshness policy. OVOS owns dispatch, audio and scheduling.

| Need | Helper | Lifetime and limits |
|---|---|---|
| Several calls must fit one reply | `network.RequestBudget` | Context-local deadline; nested limits cannot extend it. Always pass its timeout to the transport. |
| A small JSON service request | `network.JsonServiceClient` | One POST attempt, identified headers, object-only response, 2 MiB default body cap, 30-second default per-URL failure cooldown, at most 128 cooldown entries. |
| Refresh data away from the reply path | `workers.PeriodicWorker` | One cooperative daemon thread per instance; immediate pass, then an interruptible interval. No overlapping passes. |
| Optional household state storage | `storage.JsonStateStore` | Existing Redis/Sentinel cache and PostgreSQL table; drivers load only when configured. No cross-backend transaction. |
| Find packaged sounds once | `assets.bundled_files` | Immutable tuple of paths, at most 128 directory/pattern entries; never caches audio bytes. |
| Vary multiple sound or dialog pools | `selection.ShuffleBagPool` | At most 128 bags by default, instance-local history protected by a lock; changed choices replace a keyed bag. |
| Speak a varied translated reply | `self.speak_varied_dialog` | OVOS renders and speaks, including its overrides; Kit chooses a line. Ordinary `speak_dialog` is unchanged. |
| OCP playback with follow-up turns | `skill.ThalovantConversationalCommonPlaySkill` | Native Workshop 8/9 behavior with Kit helpers; unavailable (`None`) if upstream OCP is absent. |

### Network work

```python
from thalovant_skillkit.network import JsonServiceClient, RequestBudget

budget = RequestBudget()
client = JsonServiceClient("my-skill", "1.0.0", budget=budget)

def fetch_answer(service_url, question):
    with budget.limit(2.0):
        result = client.post(service_url, {"question": question}, timeout=1.0)
    return result  # A dict, or None: the caller decides what to say.
```

Create the client once per skill instance so cooldown history survives turns.
`post()` returns `None` for an empty URL, an exhausted budget, an active cooldown,
network failure, invalid JSON, a non-object result, an oversized or cut-off
response, or a URL that is not `http` or `https`.
It does not retry a POST: the server might already have performed its action.
The one exception is a 401 from a service after which the token file holds a
different token: the request was refused before it was handled.
Successful replies are **not cached**, and no response is shared between speakers.
An exhausted preflight budget does not start a failure cooldown. A failure on one
URL does not suppress another URL. Use stable, configured service URLs rather
than putting the utterance into the URL.

`budget.read(response)` returns a complete body or raises `TimeoutError` or
`ValueError`; it never silently truncates. Deadline checks occur between reads.
They cannot interrupt a blocked socket, DNS lookup or transport: the budget is
not hard wall-clock cancellation. Supply finite transport timeouts too. A stalled
read can overshoot the deadline by one socket timeout. A body is read as it
arrives (`read1`), so a server that sends one byte at a time meets the deadline
too. `limit()` restores the
previous context on exit, including exceptions, and separates concurrent threads.

### Background refresh

```python
from thalovant_skillkit.workers import PeriodicWorker

# In initialize(): self.refresh = PeriodicWorker(self.refresh_catalog,
#     interval=600, name="catalog-refresh"); self.refresh.start()
# refresh_catalog(self, stop_event) must bound each request and check cancellation.
# In shutdown(): self.refresh.stop(timeout=1.0); super().shutdown()
```

`start()` returns false if its previous thread is still alive. `stop()` signals
cancellation, joins for at most the supplied timeout and returns whether it has
exited. Python cannot forcibly kill the callback. A failed pass is logged and
retried after the normal interval. Keep credentials and private payloads out of
callback exception messages. Use OVOS scheduling for alarms or user deadlines;
this worker is for optional refresh work.

### Optional shared persistence

```python
from thalovant_skillkit.storage import JsonStateStore

store = JsonStateStore("household", {}, env_prefix="MY_SKILL", default_key="records")
records = store.load()  # None when unavailable; use the skill's local fallback.
```

Install `redis` for Redis/Sentinel and `psycopg` for PostgreSQL when used. Settings
win over the prefixed environment, then generic `REDIS_URL`,
`REDIS_SENTINEL_URLS`, `REDIS_SENTINEL_SERVICE_NAME` and `DATABASE_URL`.
`state_key` / `<prefix>_STATE_KEY` selects the key; `default_key` is the fallback.
Redis uses `thalovant:<scope>:<key>`; PostgreSQL keeps the existing
`thalovant_skill_state(scope, key, value, updated_at)` table. No data migration is
needed for Alarm, Timer, Reminder or Stopwatch.

(For several owners' records prefer `RecordStore`, below: this document is rewritten whole on every save.)

A cache miss reads PostgreSQL and fills Redis; `load(redis=False)` reads PostgreSQL
only and writes nothing back (for a caller Redis has refused the key, which sets
`redis_refused`). `save(list_of_records)` attempts both stores independently,
without a success guarantee. A PostgreSQL that cannot be reached is left alone for
`POSTGRES_RETRY_SECONDS` (60 s) and then tried again, and a connection that fails a
query is closed and replaced on the next call. A missing driver, or a Redis client
that cannot be built, turns that backend off for this store instance.
Skills must validate records, enforce speaker ownership and retain their existing
local recovery path. This helper adds no in-memory copy or TTL that could hide a
new state write. It is not a transactional database or a replacement for a
service-owned persistence contract.

### Whose items, and the other screens: `owner` and `sync`

`thalovant_skillkit.owner` names whose alarms, reminders, timers or lists a
message reaches, from the label hivemind-core stamps (`context["peer"]`:
`<announced name>::<hub db number>::client-<uuid>::<session>`) and nothing a
device writes. `owner_of(context)` returns `client-<uuid>`, `LOCAL` for a
message that never crossed HiveMind, `<bridge>|<session id>` for a public
preview visitor, or None when nobody can be named (a hub `QUERY`, which has a
`query_id` and no label, is nobody). `asked_by(context, message)`
takes the label from the bus message, never from a skill API caller's data;
`migrate(items)` decides once more the owner of items stored under an older
rule.

`thalovant_skillkit.sync` tells the owner's other open screens what a reply
changed. The hub sends a reply only to the session that asked, so a skill
remembers the sessions that asked to hear (`Peers.seen(message.context)`; the
session sets `"thalovant_sync": true` in its own context) and, after a change
or a ring, calls `sync.send(bus, peers, owner, exclude=[the asking session's
label, *sync.labels_in(context)], kind=..., meta=..., source=skill_id)`. One
`thalovant.sync` message goes to each other session alone; `meta` is what the
reply carried (`schedule`, or a list `display`), never the words. Never the
local device or the preview bridge; at most 8 sessions per owner, 24 h.

### Per-owner records

`JsonStateStore` keeps all owners' records as one document, and every save
rewrites all of it: two owners or two hub pods saving together overwrite each
other. A skill that keeps a person's records (alarms, reminders, timers, lists)
should use `RecordStore` instead:

```python
from thalovant_skillkit.records import RecordStore, RecordStoreError

store = RecordStore("alarm", self.settings, env_prefix="THALOVANT_ALARM",
                    default_key="alarms")                    # same settings as JsonStateStore
records = store.load_all_with_legacy()                       # at start; None = keep the settings
store.save_changes(before, after)                            # writes only what changed
mine = store.load_owner(owner)                               # one person's records, afresh
```

The records are dicts with an `id` and an `owner` (`id_field` and `owner_field`
rename them). Redis keeps a hash per owner, PostgreSQL a row per record, every
write is one step per record, and the owner is hashed into every key. The old
whole document is imported once and never touched. `testing.FakeRecordStore`
needs no servers. The full contract, the swap for an existing skill, how to
inspect a person's records and the limits are in [records.md](records.md).

Under a Redis user limited to some keys, set `key_prefix` (or `THALOVANT_RECORDS_KEY_PREFIX`)
so every key is `<prefix>:records:v1:...`; a refusal is logged once with the ACL it needs. See
[records.md](records.md#operators-running-under-a-per-hub-redis-user).

On a tenant's runtime, which has no Redis login, the platform sets `THALOVANT_RECORDS_API_URL`
and the store keeps its records through thalovant-api with the runtime's token from its netrc,
when nothing else is configured (0.39.0; see
[records.md](records.md#tenant-runtimes-the-records-api)).

### Cache and selection choices

`bundled_files(directory, "*.ogg")` is for immutable package assets. Call
`bundled_files.cache_clear()` after an in-place asset update; inspect
`cache_info()` while profiling. Do not use it for user upload directories.
`SkillResources.clear_cache()` similarly refreshes translations between turns.
These operations do not atomically coordinate concurrent file edits.

`ShuffleBagPool.draw(items, count=1, key=..., avoid=...)` returns a list.
Without an explicit key, choices must be hashable and equal pools share history.
A key such as `(lang, dialog_name)` permits changed choices to replace an old bag.
`avoid` suppresses a speaker's last choice on the first draw when alternatives
exist. `remember(item)` records an exact replay delivered outside `draw()`.
Capacity eviction discards history, not sound files or user state.

Call `self.speak_varied_dialog("quiz.correct", {"name": "Sam"})` from an intent
handler. Place curated lines in the usual translated `.dialog` files, keep
placeholder names consistent, and use `expect_response=True` when inviting an
answer. This preserves native OVOS speech and resource overrides.

See [runtime measurements and reproduction](performance.md) for the measured
0.18.0 fleet migration, including fresh-process setup and warm request costs.
