"""The checks every skill's CI runs, tested against a skill built on the fly."""
from __future__ import annotations

import json
from pathlib import Path

import pytest

from thalovant_skillkit.checks import (
    check_all,
    check_entry_point,
    check_fallback_priority,
    check_intent_templates,
    check_layouts,
    check_locale_contract,
    check_package_data,
    collapsed_alias,
    pipe_outside_group,
    vocab_problems,
)


@pytest.fixture
def skill(tmp_path: Path) -> Path:
    """A correct skill. Each test then breaks one thing."""
    root = tmp_path / "thalovant-skill-demo"
    pkg = root / "thalovant_skill_demo"
    for lang in ("en-US", "fr-FR", "de-DE"):
        (pkg / "locale" / lang / "dialog").mkdir(parents=True)
        (pkg / "locale" / lang / "intents").mkdir(parents=True)
        (pkg / "locale" / lang / "dialog" / "hello.dialog").write_text(
            "Hello {who}\n", encoding="utf-8")
        (pkg / "locale" / lang / "intents" / "hello.intent").write_text(
            "hello {who}\nhi {who}\n", encoding="utf-8")
        (pkg / "locale" / lang / "skill.json").write_text(
            json.dumps({"skill_id": "thalovant-skill-demo", "name": "Demo"}), encoding="utf-8")
    (pkg / "locale" / "supported.json").write_text(
        json.dumps({"locales": ["en-US", "fr-FR", "de-DE"]}), encoding="utf-8")
    (pkg / "__init__.py").write_text(
        "FALLBACK_PRIORITY = 96\n\nclass DemoSkill:\n    pass\n", encoding="utf-8")
    (root / "pyproject.toml").write_text(
        '[project]\nname = "thalovant-skill-demo"\nversion = "0.1.0"\n\n'
        '[project.entry-points."opm.skill"]\n'
        '"thalovant-skill-demo.thalovant" = "thalovant_skill_demo:DemoSkill"\n\n'
        '[project.entry-points."ovos.performance.metrics"]\n'
        'demo = "thalovant_skill_demo._metrics:histograms"\n\n'
        '[tool.setuptools.package-data]\nthalovant_skill_demo = ["locale/*/*/*"]\n',
        encoding="utf-8")
    return root


def test_a_correct_skill_has_no_problems(skill):
    assert check_all(skill) == []


def test_a_locale_missing_a_file_is_named(skill):
    (skill / "thalovant_skill_demo/locale/de-DE/dialog/hello.dialog").unlink()

    problems = check_locale_contract(skill)

    assert problems == ["locale/de-DE/dialog/hello.dialog is missing (en-US has it)"]


def test_a_dropped_placeholder_is_named_with_what_is_missing(skill):
    (skill / "thalovant_skill_demo/locale/de-DE/dialog/hello.dialog").write_text(
        "Hallo\n", encoding="utf-8")

    problems = check_locale_contract(skill)

    assert len(problems) == 1
    assert "de-DE/dialog/hello.dialog" in problems[0] and "missing ['{who}']" in problems[0]


def test_french_may_reorder_or_drop_placeholders(skill):
    """Every vendored copy of this check exempted fr-FR; adopting the shared
    one must not start failing skills that were passing."""
    (skill / "thalovant_skill_demo/locale/fr-FR/dialog/hello.dialog").write_text(
        "Bonjour\n", encoding="utf-8")

    assert check_locale_contract(skill) == []


def test_a_translation_may_offer_fewer_variants_but_not_lose_a_placeholder(skill):
    """English offers two variant lines and most translations write one, so
    a placeholder may appear fewer times. It may not disappear, and a new one
    may not be invented -- that raises KeyError mid-reply."""
    for relative in ("intents/hello.intent", "dialog/hello.dialog"):
        path = skill / "thalovant_skill_demo/locale/de-DE" / relative
        (skill / "thalovant_skill_demo/locale/en-US" / relative).write_text(
            "Hello {who}\nHi there {who}\n", encoding="utf-8")   # two variants
        path.write_text("Hallo {who}\n", encoding="utf-8")         # one, complete
        assert check_locale_contract(skill) == [], relative

        path.write_text("Hallo\n", encoding="utf-8")               # placeholder gone
        assert len(check_locale_contract(skill)) == 1, relative

        path.write_text("Hallo {who} um {when}\n", encoding="utf-8")   # invented
        assert "unexpected ['{when}']" in check_locale_contract(skill)[0], relative
        path.write_text("Hallo {who}\n", encoding="utf-8")


def test_a_supported_locale_without_a_directory_is_named(skill):
    (skill / "thalovant_skill_demo/locale/supported.json").write_text(
        json.dumps({"locales": ["en-US", "fr-FR", "de-DE", "es-ES"]}), encoding="utf-8")

    assert check_locale_contract(skill) == [
        "locale/es-ES is listed in supported.json but has no directory"]


def test_a_regex_that_does_not_compile_is_named_with_its_line(skill):
    for lang in ("en-US", "fr-FR", "de-DE"):
        (skill / f"thalovant_skill_demo/locale/{lang}/regex").mkdir()
        (skill / f"thalovant_skill_demo/locale/{lang}/regex/x.rx").write_text(
            "ok\n", encoding="utf-8")
    (skill / "thalovant_skill_demo/locale/de-DE/regex/x.rx").write_text(
        "# comment\nok\n(unclosed\n", encoding="utf-8")

    problems = check_locale_contract(skill)

    assert len(problems) == 1 and "de-DE/regex/x.rx:3" in problems[0]


def test_package_metadata_must_not_differ_between_locales(skill):
    (skill / "thalovant_skill_demo/locale/de-DE/skill.json").write_text(
        json.dumps({"skill_id": "something-else", "name": "Demo"}), encoding="utf-8")

    assert check_locale_contract(skill) == [
        "locale/de-DE/skill.json: skill_id differs from en-US but is not a translatable field"]


def test_a_priority_outside_the_band_is_refused(skill):
    (skill / "thalovant_skill_demo/__init__.py").write_text(
        "FALLBACK_PRIORITY = 50\nclass DemoSkill: pass\n", encoding="utf-8")

    assert len(check_fallback_priority(skill)) == 1


def test_an_entry_point_naming_a_missing_class_is_caught(skill):
    (skill / "thalovant_skill_demo/__init__.py").write_text(
        "class Renamed:\n    pass\n", encoding="utf-8")

    problems = check_entry_point(skill)

    assert len(problems) == 1 and "'DemoSkill'" in problems[0]


def test_a_metrics_hook_is_not_mistaken_for_the_skill(skill):
    """A skill may register other entry points; only the skill groups count."""
    assert check_entry_point(skill) == []


def test_the_fleets_setup_py_shape_is_understood(skill):
    (skill / "pyproject.toml").unlink()
    (skill / "setup.py").write_text(
        'SKILL_CLAZZ = "DemoSkill"\nPYPI_NAME = "thalovant-skill-demo"\n'
        'SKILL_PKG = "thalovant_skill_demo"\nSKILL_AUTHOR = "thalovant"\n'
        'SKILL_NAME = "thalovant-skill-demo"\n'
        'def find_resource_files(): ...\n', encoding="utf-8")

    assert check_entry_point(skill) == []
    assert check_package_data(skill) == []


def test_a_locale_tree_left_out_of_the_wheel_is_caught(skill):
    (skill / "pyproject.toml").write_text(
        '[project]\nname = "x"\n[project.entry-points."opm.skill"]\n'
        'a = "thalovant_skill_demo:DemoSkill"\n', encoding="utf-8")

    problems = check_package_data(skill)

    assert len(problems) == 1 and "package_data" in problems[0]


# --- a translated alias that swallowed the list it belonged to ---------------
#
# A .voc line is canonical|alias|alias|... Hand a translator the aliases as one
# unit and it answers with one string, and the line then offers one long alias
# nobody says in place of the several short ones people do. Found live: every
# non-English locale of the reminder and alarm skills had lost its repeat
# cadences this way, so "remind me every day" was recurring in English and a
# one-off in thirty other languages.


def test_a_comma_reads_as_a_list_not_a_term():
    assert collapsed_alias("día a día, todos los días")
    assert collapsed_alias("Semanalmente, cada semana, cada semana")


def test_repeated_digits_are_valid_numeric_aliases():
    assert vocab_problems("vowel|8|11|88|११\n") == []
    assert collapsed_alias("24 24")


def test_natural_reduplication_requires_an_exact_documented_exception():
    body = "# Swahili: sasa means now.\n# skillkit: literal-alias sasa\nnow|sasa|now now\n"
    assert [alias for _, alias, _ in vocab_problems(body)] == ["now now"]
    assert vocab_problems("# skillkit: literal-alias sasa\nnow|sasa sasa\n")


def test_words_twice_running_read_as_aliases_run_together():
    assert collapsed_alias("denně každý den každý den")
    assert collapsed_alias("Joka päivä joka päivä")  # case must not matter


def test_a_language_without_spaces_collapses_into_one_run():
    assert collapsed_alias("週に週に週に週に")


def test_a_real_alias_is_left_alone():
    for alias in (
        "lundi",
        "ce lundi",
        "lundi prochain",
        "monday through friday",
        "los cabos de semana",
        "毎日",
    ):
        assert collapsed_alias(alias) is None, alias


def test_an_idiom_that_repeats_a_word_is_not_a_collapse():
    # Real German for "day after day". The repeated word is not an adjacent
    # repeat of the same run, which is what separates an idiom from a list.
    assert collapsed_alias("Tag für Tag") is None


def test_fewer_aliases_than_english_is_not_a_finding():
    # French has no abbreviation for Monday and no "on monday"/"this monday"
    # split. Counting fields would call all seven weekdays broken.
    body = "monday|lundi|ce lundi|lundi prochain\n"
    assert vocab_problems(body) == []


def test_vocab_problems_reports_the_line_and_the_alias():
    body = "daily|every day|each day\nweekly|Joka viikko joka viikko\n"
    found = vocab_problems(body)
    assert len(found) == 1
    number, alias, reason = found[0]
    assert number == 2
    assert alias == "Joka viikko joka viikko"
    assert "repeats" in reason


def test_comments_and_plain_lines_are_skipped():
    assert vocab_problems("# a, comment\nplain line, with a comma\n") == []


def test_a_spaced_phrase_is_judged_on_words_not_letters():
    # "cada día" is c-a-d-a-d-í-a: "ad" twice, and an ordinary way to say
    # "every day". Reading the letters of a language that writes spaces finds
    # a repeat in four healthy Iberian locales.
    for alias in ("cada día", "cada dia", "Cada día", "cada semana"):
        assert collapsed_alias(alias) is None, alias


def test_an_ordinary_word_that_doubles_a_pair_of_letters_is_fine():
    # German "Wochenende" carries "en" twice. Reading letters for a repeat
    # anywhere inside flagged a correct word; a swallowed list in a language
    # without spaces is the same unit over and over and nothing else.
    assert collapsed_alias("Wochenende") is None
    assert collapsed_alias("週末") is None
    assert collapsed_alias("週に週に週に週に")


def test_a_list_joined_in_the_target_language_s_punctuation():
    # A swallowed list arrives joined in the language it was translated into,
    # not in English's punctuation.
    assert collapsed_alias("每天，每日")          # full-width comma
    assert collapsed_alias("毎日、毎週")          # ideographic comma
    assert collapsed_alias("كل يوم، يوميا")      # Arabic comma


def test_every_bad_alias_on_a_line_is_reported():
    # A collapsed line can carry more than one swallowed alias, and a reader
    # fixing the line needs to see all of them, not just the first.
    body = "daily|cada día, todos los días|Joka päivä joka päivä\n"
    found = vocab_problems(body)
    assert [alias for _, alias, _ in found] == [
        "cada día, todos los días",
        "Joka päivä joka päivä",
    ]
    assert {number for number, _, _ in found} == {1}


def _put_everywhere(skill: Path, relative: str, body: str) -> None:
    for lang in ("en-US", "fr-FR", "de-DE"):
        path = skill / "thalovant_skill_demo" / "locale" / lang / relative
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(body, encoding="utf-8")


def test_a_pipe_outside_a_group_is_found():
    assert pipe_outside_group("current|this year")
    assert pipe_outside_group("(this|that) year|current")
    assert not pipe_outside_group("(this|current) year")
    assert not pipe_outside_group("next [week|month]")
    assert not pipe_outside_group("this year")


def test_a_keyed_table_in_vocab_is_named_with_where_it_belongs(skill):
    """ovos-spec-tools 1.14 refuses `key|alias` in a .voc, and ovos-workshop
    then fails the whole skill's load."""
    _put_everywhere(skill, "vocab/relative_year.voc", "current|this year\n")

    problems = check_locale_contract(skill)

    assert len(problems) == 3
    assert all("tables/relative_year.table" in problem for problem in problems)


def test_a_keyed_voc_only_one_language_ships_is_still_named(skill):
    """OVOS reads every .voc under the tree, whether or not en-US has it."""
    path = skill / "thalovant_skill_demo/locale/de-DE/vocab/local.voc"
    path.parent.mkdir(parents=True)
    path.write_text("current|dieses Jahr\n", encoding="utf-8")

    problems = check_locale_contract(skill)

    assert problems == [
        "locale/de-DE/vocab/local.voc:1 has a | outside a group, which OVOS refuses "
        "to load; write (a|b), or move a key|alias table to tables/local.table"
    ]


def test_a_grouped_voc_line_and_a_table_are_both_fine(skill):
    _put_everywhere(skill, "vocab/year.voc", "(this|current) year\n")
    _put_everywhere(skill, "tables/relative_year.table", "current|this year|current year\n")

    assert check_locale_contract(skill) == []


def test_a_table_gets_the_collapsed_alias_check(skill):
    _put_everywhere(skill, "tables/cadence.table", "daily|every day\n")
    (skill / "thalovant_skill_demo/locale/de-DE/tables/cadence.table").write_text(
        "daily|jeden Tag, täglich\n", encoding="utf-8")

    problems = check_locale_contract(skill)

    assert len(problems) == 1
    assert "de-DE/tables/cadence.table:1" in problems[0]


def test_intent_lines_ovos_refuses_are_named_with_file_line_and_what_to_write(skill):
    """The fleet shipped each of these: OVOS skips the line and logs it, so the
    skill quietly stops answering that wording."""
    locale = skill / "thalovant_skill_demo" / "locale"
    (locale / "fr-FR/intents/hello.intent").write_text(
        "bonjour {who}\n{who}\n", encoding="utf-8")
    (locale / "de-DE/intents/hello.intent").write_text(
        "hallo {who}\n\n# comment\nwie spät ist es in {who}:n]\n", encoding="utf-8")
    (locale / "en-US/intents/level.intent").write_text(
        "volume to <level>\n", encoding="utf-8")

    problems = check_intent_templates(skill)

    assert len(problems) == 3
    unbalanced, undefined, slot_only = problems
    assert unbalanced.startswith("locale/de-DE/intents/hello.intent:4: OVOS skips this line, ")
    assert "unbalanced" in unbalanced and "close every ( with )" in unbalanced
    assert undefined.startswith("locale/en-US/intents/level.intent:1: ")
    assert "<level>" in undefined and "add that .voc to this language" in undefined
    assert slot_only.startswith("locale/fr-FR/intents/hello.intent:2: ")
    assert "slot-only" in slot_only and "write the words around it" in slot_only
    assert set(problems) <= set(check_all(skill))


def test_a_vocabulary_reference_with_its_voc_is_fine(skill):
    for lang in ("en-US", "fr-FR", "de-DE"):
        (skill / "thalovant_skill_demo/locale" / lang / "intents/level.intent").write_text(
            "[set] [the] volume [level] to <level>\n<level> volume\n", encoding="utf-8")
        (skill / "thalovant_skill_demo/locale" / lang / "level.voc").write_text(
            "(maximum|max|quiet)\n", encoding="utf-8")

    assert check_intent_templates(skill) == []
    assert check_all(skill) == []


def test_a_pipe_outside_a_group_in_an_intent_is_named(skill):
    (skill / "thalovant_skill_demo/locale/en-US/intents/hello.intent").write_text(
        "hello {who}\nhi|hey {who}\n", encoding="utf-8")

    problems = check_intent_templates(skill)

    assert len(problems) == 1
    assert problems[0].startswith("locale/en-US/intents/hello.intent:2: ")
    assert "write the choice as (a|b)" in problems[0]


# --- a screen layout left out of the wheel, or one no screen can draw ---------


LAYOUT = 'import thalovant.widgets;\n// a "card" {\nwidget root = Title(text: "a ) b");\n'


def _layout(skill, text=LAYOUT, name="card.rfwtxt"):
    folder = skill / "thalovant_skill_demo" / "gui" / "thalovant"
    folder.mkdir(parents=True, exist_ok=True)
    (folder / name).write_text(text, encoding="utf-8")


def _pyproject(skill, packaging):
    (skill / "pyproject.toml").write_text(
        '[project]\nname = "x"\nversion = "1"\n[project.entry-points."opm.skill"]\n'
        'a = "thalovant_skill_demo:DemoSkill"\n' + packaging, encoding="utf-8")


def test_a_layout_left_out_of_the_wheel_is_caught(skill):
    _layout(skill)
    problems = check_all(skill)
    assert len(problems) == 1 and "card.rfwtxt is not named in package_data" in problems[0]


@pytest.mark.parametrize("patterns", [
    '["locale/*/*/*", "gui/thalovant/*.rfwtxt"]', '["locale/**/*", "gui/**/*"]', '["gui/*/*"]',
])
def test_package_data_that_names_the_layout_is_enough(skill, patterns):
    _layout(skill)
    _pyproject(skill, f"[tool.setuptools.package-data]\nthalovant_skill_demo = {patterns}\n")
    assert check_layouts(skill) == []


@pytest.mark.parametrize("patterns", ['["gui/*"]', '["gui/*.rfwtxt"]', '["locale/**/*"]'])
def test_package_data_that_stops_short_of_the_layout_is_not(skill, patterns):
    _layout(skill)
    _pyproject(skill, f"[tool.setuptools.package-data]\nthalovant_skill_demo = {patterns}\n")
    assert len(check_layouts(skill)) == 1


def test_a_layout_may_come_in_through_manifest_in_or_a_computed_setup_py(skill):
    _layout(skill)
    _pyproject(skill, "")
    (skill / "MANIFEST.in").write_text("recursive-include thalovant_skill_demo/gui *\n")
    assert check_layouts(skill) == []
    _pyproject(skill, "[tool.setuptools]\ninclude-package-data = false\n")
    assert len(check_layouts(skill)) == 1
    (skill / "setup.py").write_text('for res in ("locale", "gui"):\n    pass\n')
    assert check_layouts(skill) == []


@pytest.mark.parametrize("text, name, why", [
    ("", "card.rfwtxt", "is empty"),
    ("widget root = Title(text: data.caption;\n", "card.rfwtxt", "brackets"),
    ('widget root = Title(text: "never);\n', "card.rfwtxt", "never ends"),
    ("import vendor.widgets;\nwidget root = Title();\n", "card.rfwtxt", "does not have"),
    ("widget main = Title();\n", "card.rfwtxt", "no `widget root`"),
    ("x" * (64 * 1024 + 1), "card.rfwtxt", "over 65536"),
    (LAYOUT, "My Card.rfwtxt", "plain layout name"),
])
def test_a_layout_no_screen_would_draw_is_named(skill, text, name, why):
    _layout(skill, text, name)
    _pyproject(skill, '[tool.setuptools.package-data]\nthalovant_skill_demo = ["gui/**/*"]\n')
    problems = check_layouts(skill)
    assert len(problems) == 1 and why in problems[0], problems


def test_a_layout_is_measured_as_it_is_sent(skill):
    _layout(skill, "// x\r\n" * 11000 + LAYOUT.replace("\n", "\r\n"))
    _pyproject(skill, '[tool.setuptools.package-data]\nthalovant_skill_demo = ["gui/**/*"]\n')
    assert check_layouts(skill) == []


def test_package_data_may_use_brackets(skill):
    _layout(skill)
    _pyproject(skill, "[tool.setuptools.package-data]\n"
                      'thalovant_skill_demo = ["gui/thalovant/[a-z]*.rfwtxt"]\n')
    assert check_layouts(skill) == []


def test_an_excluded_layout_is_not_in_the_wheel(skill):
    _layout(skill)
    _pyproject(skill, '[tool.setuptools.package-data]\nthalovant_skill_demo = ["gui/**/*"]\n'
                      '[tool.setuptools.exclude-package-data]\n'
                      'thalovant_skill_demo = ["gui/thalovant/*"]\n')
    assert len(check_layouts(skill)) == 1


@pytest.mark.parametrize("pattern", ["*.rfwtxt", "gui/*"])
def test_an_exclusion_reaches_into_directories_as_setuptools_applies_it(skill, pattern):
    _layout(skill)
    _pyproject(skill, '[tool.setuptools.package-data]\nthalovant_skill_demo = ["gui/**/*"]\n'
                      f'[tool.setuptools.exclude-package-data]\n"*" = ["{pattern}"]\n')
    assert len(check_layouts(skill)) == 1


_CHILD = "thalovant_skill_demo.gui.thalovant"


@pytest.mark.parametrize("include, exclude, problems", [
    # Each package's files are collected, then excluded, on their own (checked on real wheels).
    ('thalovant_skill_demo = ["gui/**/*"]', '"thalovant_skill_demo.gui" = ["thalovant/*"]', 0),
    (f'"{_CHILD}" = ["*.rfwtxt"]', 'thalovant_skill_demo = ["gui/*"]', 0),
    (f'"{_CHILD}" = ["*.rfwtxt"]', f'"{_CHILD}" = ["*.rfwtxt"]', 1),
    (f'"{_CHILD}" = ["*.rfwtxt"]', '"*" = ["*.rfwtxt"]', 1),
], ids=["child-excludes", "child-includes", "child-both", "star-excludes-child"])
def test_an_exclusion_belongs_to_its_own_package(skill, include, exclude, problems):
    _layout(skill)
    _pyproject(skill, f"[tool.setuptools.package-data]\n{include}\n"
                      f"[tool.setuptools.exclude-package-data]\n{exclude}\n")
    assert len(check_layouts(skill)) == problems


_PARENT = "thalovant_skill_demo"
_LISTED = f'[tool.setuptools]\npackages = ["{_PARENT}", "{_PARENT}.gui", "{_CHILD}"]\n'


@pytest.mark.parametrize("packaging, manifest, problems", [
    # Each of these was checked against a wheel setuptools built.
    (f'[tool.setuptools]\npackages = ["{_PARENT}", "{_PARENT}.gui"]\n'
     f'[tool.setuptools.exclude-package-data]\n"{_PARENT}.gui" = ["thalovant/*"]\n',
     f"recursive-include {_PARENT} *.rfwtxt\n", 1),
    (f'[tool.setuptools]\npackages = ["{_PARENT}"]\n'
     f'[tool.setuptools.package-data]\n"{_PARENT}.gui" = ["thalovant/*"]\n'
     f'[tool.setuptools.exclude-package-data]\n{_PARENT} = ["gui/thalovant/*"]\n', "", 1),
    (_LISTED + '[tool.setuptools.package-data]\n"*" = ["*.rfwtxt"]\n', "", 0),
    (_LISTED + f'[tool.setuptools.exclude-package-data]\n{_PARENT} = ["gui/*"]\n',
     f"recursive-include {_PARENT} *.rfwtxt\n", 0),
], ids=["manifest-child-excluded", "unbuilt-child", "star-in-a-child", "manifest-in-a-child"])
def test_the_packaging_check_follows_the_packages_that_are_built(skill, packaging, manifest,
                                                                 problems):
    _layout(skill)
    _pyproject(skill, packaging)
    (skill / "MANIFEST.in").write_text(manifest, encoding="utf-8")
    assert len(check_layouts(skill)) == problems


@pytest.mark.parametrize("listed, problems", [
    ('[tool.setuptools]\npackages = ["thalovant_skill_demo"]\n', 1),
    ("", 0),  # the folder is then a package of its own, which that exclusion does not reach
], ids=["listed", "found"])
def test_an_exclusion_holds_in_a_wheel_built_with_setuptools_scm(skill, listed, problems):
    _layout(skill)
    _pyproject(skill, '[build-system]\nrequires = ["setuptools", "setuptools-scm"]\n'
                      f'build-backend = "setuptools.build_meta"\n{listed}'
                      '[tool.setuptools.exclude-package-data]\n'
                      'thalovant_skill_demo = ["gui/thalovant/*"]\n')
    assert len(check_layouts(skill)) == problems


@pytest.mark.parametrize("excluded, regular, problems", [
    # With `namespaces = false` only a folder with an __init__.py is a package (real wheels).
    (f'{_PARENT} = ["gui/thalovant/*"]', False, 1),
    (f'"{_CHILD}" = ["*"]', False, 0),
    (f'{_PARENT} = ["gui/thalovant/*"]', True, 0),
], ids=["root-excludes", "no-such-package", "regular-packages"])
def test_the_packaging_check_knows_when_a_folder_is_no_package(skill, excluded, regular,
                                                               problems):
    _layout(skill)
    if regular:
        for folder in ("gui", "gui/thalovant"):
            (skill / _PARENT / folder / "__init__.py").touch()
    _pyproject(skill, "[tool.setuptools.packages.find]\nnamespaces = false\n"
                      f"[tool.setuptools.exclude-package-data]\n{excluded}\n")
    (skill / "MANIFEST.in").write_text(f"recursive-include {_PARENT} *.rfwtxt\n")
    assert len(check_layouts(skill)) == problems
