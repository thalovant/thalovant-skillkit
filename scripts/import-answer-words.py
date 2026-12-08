#!/usr/bin/env python3
"""Write `thalovant_skillkit/answer_words/` from the vocabulary two skills reviewed.

No word is written or translated here: every line is copied from a `.voc` file of
Pop Quiz (controls, letters, ordinals, what surrounds an answer) or Twenty
Questions (yes, no, hesitations, the words of other skills' requests). A language
those skills do not have gets no file.

    python3 scripts/import-answer-words.py POP_QUIZ_LOCALE_DIR TWENTY_QUESTIONS_LOCALE_DIR

Each argument is a skill's `locale/` directory, exported from the commit named in
`docs/reference.md` ("Questions and answers").
"""
from __future__ import annotations

import json
import shutil
import sys
from pathlib import Path

TARGET = Path(__file__).resolve().parents[1] / "thalovant_skillkit" / "answer_words"
POP_QUIZ = {
    "repeat": "control-repeat", "stop": "control-stop", "skip": "control-skip",
    "dont_know": "control-dontknow", "prefix": "answer-prefix", "suffix": "answer-suffix",
    **{f"letter_{n}": f"letter-{c}" for n, c in enumerate("abcd", 1)},
    **{f"choice_{n}": f"choice-{n}" for n in range(1, 5)},
}
TWENTY_QUESTIONS = {
    "yes": "answer-yes", "no": "answer-no", "filler": "filler",
    "not_an_answer": "not-an-answer",
}


def _lines(path: Path) -> list[str]:
    if not path.is_file():
        return []
    return [line.strip() for line in path.read_text(encoding="utf-8").splitlines()
            if line.strip() and not line.strip().startswith("#")]


def _words(locale: Path, lang: str, names: dict[str, str]) -> dict[str, list[str]]:
    found = {key: _lines(locale / lang / "vocab" / f"{name}.voc") for key, name in names.items()}
    return {key: lines for key, lines in found.items() if lines}


def main(pop_quiz: Path, twenty: Path) -> None:
    sources = ((pop_quiz, POP_QUIZ), (twenty, TWENTY_QUESTIONS))
    langs = sorted({path.name for locale, _ in sources for path in locale.iterdir()
                    if path.is_dir()})
    regional: set[str] = set()
    for locale, _ in sources:
        manifest = locale / "regional.json"
        if manifest.is_file():
            regional |= set(json.loads(manifest.read_text(encoding="utf-8"))["locales"])
    data = {lang: {key: value for locale, names in sources
                   for key, value in _words(locale, lang, names).items()} for lang in langs}
    # A regional copy that says nothing of its own is left to the kit's language matching.
    bases: dict[str, str] = {}
    for locale, _ in sources:
        manifest = locale / "regional.json"
        if manifest.is_file():
            for lang, entry in json.loads(manifest.read_text(encoding="utf-8"))["locales"].items():
                bases[lang] = entry["source"]
    keep = [lang for lang in langs
            if data[lang] and (lang not in regional or data[lang] != data.get(bases.get(lang)))]
    shutil.rmtree(TARGET, ignore_errors=True)
    for lang in keep:
        (TARGET / lang).mkdir(parents=True)
        (TARGET / lang / "words.json").write_text(
            json.dumps(data[lang], ensure_ascii=False, indent=1, sort_keys=True) + "\n",
            encoding="utf-8")
    print(f"{len(keep)} locales written to {TARGET}")


if __name__ == "__main__":
    if len(sys.argv) != 3:
        raise SystemExit(__doc__)
    main(Path(sys.argv[1]), Path(sys.argv[2]))
