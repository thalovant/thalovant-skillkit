#!/usr/bin/env python3
"""Compare the card builders with another version of the kit, over thousands of inputs.

    python scripts/card-differential.py --base origin/main --satellite ../thalovant-voice/src

The rule it holds the working tree to: a builder takes everything the base took and
refuses what the base refused with the same error (skill code builds a card before it
speaks, so a new refusal costs the words), and every card the speak path then attaches is
one the satellite's own reader (`thalovant_voice.display.parse`) accepts.

It also lists, by reason, the cards the working tree leaves off although the satellite
would have taken what the base sent. Exits 1 when the rule is broken.
"""
from __future__ import annotations

import argparse
import collections
import io
import json
import logging
import os
import pickle
import random
import re
import subprocess
import sys
import tarfile
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
LONG_SKILL = "thalovant-skill-" + "x" * 60 + ".thalovant"
LAYOUT_TEXT = "import thalovant.widgets;\nwidget root = Title(text: data.caption);\n"

PNG = b"\x89PNG\r\n\x1a\n" + bytes(24)
JPEG = b"\xff\xd8\xff" + bytes(20)
WEBP = b"RIFF\x00\x00\x00\x00WEBPVP8 " + bytes(8)
OBJECT = object()
NAN, INF = float("nan"), float("inf")


class Draw:
    """Seeded choices: usually an ordinary value, sometimes an awkward one."""

    def __init__(self, seed: int):
        self.random = random.Random(seed)

    def __call__(self, ordinary, awkward, often: float = 0.2):
        return self.random.choice(awkward if self.random.random() < often else ordinary)


WORDS = ["a", "Hello", "Mon", "12 km", "é – 😀", "C:\\new"]
ODD_WORDS = ["", " ", " \n ", None, 5, 2.5, 11.333333333333334, True, "\udc80"] + [
    "x" * n for n in (8, 9, 10, 11, 12, 13, 16, 17, 24, 25, 28, 29, 40, 41, 120, 121, 160, 161,
                      1000, 1001)]
NUMBERS = [0, 1, 7, 2.99, 0.5, 12.5]
ODD_NUMBERS = [-1, -0.0, -0.04, 0.1 + 0.2, 11.333333333333334, 1e9, 1e9 + 1, -2e9, 10**12,
               1234567890123, 10**30, 1e300, 10**400, NAN, INF, True, None, "1", "", "x" * 25]
IDENTS = ["", "a", "card.1", "weather"]
ODD_IDENTS = ["bad id", "x" * 64, "x" * 65, "-x", 5, None]
TTLS = [True, None, 60, 600]
ODD_TTLS = [False, 0.5, 0, -1, 86400, 86401, "5", NAN]
LANGS = ["", "en-US", "fr"]
ODD_LANGS = ["x" * 41, None, 5, "\udc80", OBJECT]


def common(draw):
    return {"identifier": draw(IDENTS, ODD_IDENTS, 0.1), "ttl": draw(TTLS, ODD_TTLS, 0.1),
            "lang": draw(LANGS, ODD_LANGS, 0.1)}


def actions(draw):
    one = (draw(["a", "next", "b2"], ["bad id", "", 5], 0.1), draw(["Go", "Next"], ODD_WORDS, 0.2))
    kind = draw(["none", "none", "one", "two"], ["dup", "five", "str", "int", "dict", "raw"], 0.15)

    def make(d):
        if kind == "none":
            return None
        if kind == "str":
            return ["a"]
        if kind == "int":
            return 5
        if kind == "dict":
            return [{"id": "a", "label": "b"}]
        if kind == "raw":
            return [d.Action("bad id", ""), d.Action("c", 5)]
        first = d.action(*one)
        if kind == "one":
            return [first]
        if kind == "two":
            return [first, d.action("other", "Other")]
        if kind == "dup":
            return [first, first]
        return [d.action(f"a{i}", "A") for i in range(5)]

    return make


def rows(draw):
    made = [(draw(["milk", "eggs", "bread"], ODD_WORDS, 0.25), draw(["", "2"], ODD_WORDS
             + ODD_NUMBERS, 0.2), draw(["", "bus"], ["x" * 41, 5], 0.1),
             draw(["", "t1"], ["bad id"], 0.1), draw([True, False], [False], 0.0))
            for _ in range(draw([1, 2, 3], [0, 12, 13], 0.1))]
    kind = draw(["rows"], ["dict", "tuple", "str", "int", "raw", "blank"], 0.08)

    def make(d):
        if kind == "dict":
            return [{"label": "a"}]
        if kind == "tuple":
            return [("a", "b")]
        if kind == "str":
            return "milk"
        if kind == "int":
            return 5
        if kind == "raw":
            return [d.Item(None), d.Item("a", 5), d.Item(7)]
        if kind == "blank":
            return [d.item(""), d.item(" ")]
        return [label if bare and isinstance(label, str) else
                d.item(label, value, icon=icon, identifier=ident)
                for label, value, icon, ident, bare in made]

    return make


def picture(draw):
    return draw([(PNG, "image/png"), (JPEG, "image/jpeg"), (WEBP, "image/webp")],
                [(PNG, "image/jpeg"), (b"GIF89a" + bytes(20), "image/png"), (b"", "image/png"),
                 ("a path", "image/png"), (PNG, "image/gif"), (bytearray(PNG), "image/png"),
                 (bytes(512 * 1024 + 1), "image/png")], 0.25)


def hand_layout(draw):
    name = draw(["w", "forecast", "my-card"], ["chart", "table", "Bad Name", "", 5], 0.2)
    text = draw([LAYOUT_TEXT], ["", " ", "x" * 70_000, "\udc80", None], 0.1)
    sha = draw(["right"], ["wrong", None], 0.1)

    def make(d):
        import hashlib

        digest = sha
        if sha == "right":
            digest = (hashlib.sha256(text.encode()).hexdigest()
                      if isinstance(text, str) and text != "\udc80" else "0" * 64)
        elif sha == "wrong":
            digest = "f" * 64
        return d.Layout(name, text, digest)

    return make


DATA = [None, {}, {"a": 1}, {"place": "x", "rows": [{"n": 1}]}]
ODD_DATA = [{"a": "x" * 20_000}, {"a": NAN}, {"a": OBJECT}, {"a": "\udc80"}, [1], {1: 2}, "ab", 5]


def plain_cases(draw, count):
    for _ in range(count):
        body, title, sub = (draw(WORDS, ODD_WORDS, 0.2) for _ in range(3))
        extra, act = common(draw), actions(draw)
        yield "text", lambda d, b=body, t=title, s=sub, e=extra, a=act: d.text(
            b, title=t, subtitle=s, actions=a(d), **e)

        made, title = rows(draw), draw(WORDS, ODD_WORDS, 0.1)
        extra, act = common(draw), actions(draw)
        yield "list_card", lambda d, r=made, t=title, e=extra, a=act: d.list_card(
            r(d), title=t, actions=a(d), **e)

        place, condition = draw(WORDS, ODD_WORDS, 0.2), draw(["", "Cloudy"], ODD_WORDS, 0.3)
        icon = draw(["", "rain", "cloudy"], ["volcano", 5, None], 0.1)
        figures = {key: draw([None, None, 11, "11°"] + NUMBERS, ODD_NUMBERS + ODD_WORDS, 0.12)
                   for key in ("temperature", "high", "low", "feels_like", "wind", "humidity",
                               "precipitation")}
        unit = draw(["", "°"], ["x" * 25, None], 0.1)
        days = rows(draw) if draw([0, 1], [1], 0.0) else None
        extra, act = common(draw), actions(draw)
        yield "weather", lambda d, p=place, c=condition, i=icon, f=figures, u=unit, ds=days, \
            e=extra, a=act: d.weather(p, condition=c, icon=i, unit=u,
                                      days=ds(d) if ds else None, actions=a(d), **f, **e)

        image, title, body = picture(draw), draw(WORDS, ODD_WORDS, 0.1), draw(WORDS, ODD_WORDS, 0.1)
        extra, act = common(draw), actions(draw)
        yield "media", lambda d, im=image, t=title, b=body, e=extra, a=act: d.media(
            *im, title=t, body=b, actions=a(d), **e)

        chosen = hand_layout(draw)
        data = draw(DATA, ODD_DATA, 0.2)
        image = picture(draw) if draw([0, 0, 1], [0], 0.0) else None
        extra, act = common(draw), actions(draw)
        yield "layout", lambda d, c=chosen, da=data, im=image, e=extra, a=act: d.layout(
            c(d), data=da, image=im, body="y", actions=a(d), **e)


def label(draw, often=0.15):
    return draw(WORDS[:4], ODD_WORDS, often)


def number(draw, often=0.12):
    return draw(NUMBERS, ODD_NUMBERS, often)


def words_of(draw, often=0.15):
    return {"caption": draw(["", "Caption"], ODD_WORDS + [OBJECT], often),
            "title": draw(["", "Title"], ODD_WORDS, often),
            "body": draw(["", "Words said."], ODD_WORDS + ["y " * 100], often)}


def visual(draw, shape):
    """A thunk that builds one visual card of `shape`."""
    own = draw([False, False, True], [True], 0.0)
    extra, said = common(draw), words_of(draw)
    count = draw([1, 2, 3], [0, 6, 7, 25], 0.08)
    if shape == "chart":
        labels = draw(["list"], ["str"], 0.05)
        names = [label(draw, 0.08) for _ in range(count)]
        lines = [(label(draw, 0.08), [number(draw) if draw([1, 1], [0], 0.15) else None
                                      for _ in range(draw([count], [count + 1], 0.05))])
                 for _ in range(draw([1, 2], [0, 4], 0.05))]
        args = {"style": draw(["line", "bars"], ["pie"], 0.05), "unit": label(draw),
                "figure": label(draw, 0.1), "wide": draw([None, True], ["x"], 0.05)}

        def build(d, kw):
            return d.chart("ab"[:count] if labels == "str" else names,
                           [d.series(name, values) for name, values in lines], **args, **kw)
    elif shape in ("stat", "dial"):
        figure = draw([8420, "11 h", 2.99], ODD_NUMBERS + ODD_WORDS, 0.25)
        args = {"unit": label(draw)}
        if shape == "stat":
            args.update(delta=label(draw, 0.1), vs=label(draw, 0.1),
                        direction=draw(["up", "flat"], ["x"], 0.04),
                        trend=[number(draw) for _ in range(draw([0, 3], [25], 0.05))])

            def build(d, kw):
                return d.stat(figure, **args, **kw)
        else:
            share = draw([0, 0.5, 1], [1.5, -1, NAN, "x", True], 0.1)
            args.update(low=label(draw, 0.1), high=label(draw, 0.1))

            def build(d, kw):
                return d.dial(figure, share, **args, **kw)
    elif shape in ("split", "bars"):
        pairs = [(label(draw), number(draw)) for _ in range(count)]
        form = draw(["list", "dict"], ["short", "int"], 0.04)
        args = {"unit": label(draw)}
        if shape == "bars":
            args["maximum"] = draw([None, None, 20], [0, -1, 2e9, "x"], 0.1)

        def build(d, kw):
            given = {"list": pairs, "dict": dict(pairs), "short": [("a",)], "int": 5}[form]
            return getattr(d, shape)(given, **args, **kw)
    elif shape == "rings":
        goals = [(label(draw), number(draw, 0.08), draw([10, 600], [0, -1, 2e9, NAN], 0.08),
                  label(draw, 0.08)) for _ in range(draw([1, 2, 3], [0, 4], 0.05))]

        def build(d, kw):
            return d.rings([d.ring(*goal) for goal in goals], figure=goals[0][3] if goals else "",
                           **kw)
    elif shape == "heat":
        values = [number(draw, 0.04) for _ in range(draw([2, 8, 31], [0, 1, 62, 63], 0.08))]
        args = {"labels": [label(draw, 0.02) for _ in range(draw([0, 2], [63], 0.04))],
                "start": draw([0, 6], [7, -1, 2.5, True, "1", None], 0.1),
                "heads": ["Mo", "Tu"][: draw([0, 2], [2], 0.0)], "low": label(draw, 0.08),
                "unit": label(draw, 0.08)}

        def build(d, kw):
            return d.heat(values, **args, **kw)
    elif shape == "timeline":
        made = [draw([2], [3, 1, 4], 0.1) for _ in range(count)]
        entries = [tuple(label(draw, 0.12) for _ in range(width)) for width in made]
        if draw([False], [True], 0.05):
            entries = ["ab", "cd"]
        now = draw([None, 0], [9], 0.1)

        def build(d, kw):
            return d.timeline(entries, now=now, **kw)
    else:
        width = draw([1, 2, 3], [0, 5], 0.08)
        heads = [label(draw, 0.08) for _ in range(width)]
        cells = [[draw(WORDS[:4] + [1, 2.5], ODD_WORDS + ODD_NUMBERS, 0.12)
                  for _ in range(draw([max(width, 1)], [width + 1, 5, 0], 0.08))]
                 for _ in range(count)]
        if draw([False], [True], 0.05):
            cells = ["xy"]

        def build(d, kw):
            return d.table(heads, cells, **kw)

    def make(d, folder):
        kw = {**extra, **said}
        if own:
            kw["layout"] = d.layout_file(None, "mine", root=folder)
        return build(d, kw)

    return make


SHAPES = ("chart", "stat", "split", "bars", "dial", "rings", "heat", "timeline", "table")


def named_cases():
    """The conditions worth naming, whatever the draw happens to hit."""
    blank = ["", " ", " \n "]
    for value in blank:
        yield "blank", lambda d, v=value: d.text(v)
        yield "blank", lambda d, v=value: d.text(v, title=v)
        yield "blank", lambda d, v=value: d.weather("x", condition=v)
        yield "blank", lambda d, v=value: d.list_card([v])
        yield "blank", lambda d, v=value: d.list_card(["milk", v])
        yield "blank", lambda d, v=value: d.list_card([d.item(v), d.item("b")])
        yield "blank", lambda d, v=value: d.weather("x", temperature=1, days=[d.item(v, "2")])
        yield "blank", lambda d, v=value: d.text("x", actions=[d.action("a", v)])
        yield "blank", lambda d, v=value: d.split({v: 1})
        yield "blank", lambda d, v=value: d.timeline([("1", v)])
    for given in ("", "a", "milk"):
        yield "str", lambda d, g=given: d.list_card(g)
        yield "str", lambda d, g=given: d.text("x", actions=g)
        yield "str", lambda d, g=given: d.weather("x", temperature=1, days=g)
        yield "str", lambda d, g=given: d.chart(g, [d.series("x", [1] * len(g) or [1])])
        yield "str", lambda d, g=given: d.series("x", g)
        yield "str", lambda d, g=given: d.stat(1, trend=g)
        yield "str", lambda d, g=given: d.split(g)
        yield "str", lambda d, g=given: d.bars(g)
        yield "str", lambda d, g=given: d.rings(g)
        yield "str", lambda d, g=given: d.heat(g)
        yield "str", lambda d, g=given: d.heat([1, 2], labels=g, heads=g)
        yield "str", lambda d, g=given: d.timeline(g)
        yield "str", lambda d, g=given: d.table(g, [["a"]])
        yield "str", lambda d, g=given: d.table(["a", "b"], g)
        yield "str", lambda d, g=given: d.table(["a", "b"], [g])
    yield "mime", lambda d: d.media(PNG, "image/jpeg")
    yield "mime", lambda d: d.media(b"GIF89a" + bytes(20), "image/png")
    yield "unsendable", lambda d: d.text("\udc80")
    yield "unsendable", lambda d: d.list_card([d.item("a", "\udc80")])
    yield "unsendable", lambda d: d.weather("\udc80", temperature=1)




def mutate(draw, card):
    """Change a built card, as a skill may before it speaks."""
    change = draw(["data", "title", "items", "actions", "figures", "ttl"], ["layout", "image"], 0.2)
    value = draw(WORDS, ODD_WORDS + [NAN, OBJECT, "x" * 20_000], 0.5)
    if change == "data":
        card.data = {**card.data, "extra": value}
    elif change == "title":
        card.title = value
    elif change == "items":
        card.items = [*card.items, *card.items, value]
    elif change == "actions":
        card.actions = [*card.actions, *card.actions]
    elif change == "figures":
        card.figures = {**card.figures, "temperature": value}
    elif change == "ttl":
        card.ttl = draw([60], [-1, NAN, "x"], 0.5)
    elif change == "layout":
        card.layout = None
    else:
        card.image = (b"nothing", "image/png")


def cases(folder, count):
    """The same (name, thunk) list in every process: all choices are made from one seed."""
    draw = Draw(20261206)
    yield from named_cases()
    for name, make in plain_cases(draw, count):
        yield name, make
    for _ in range(count):
        for shape in SHAPES:
            built = visual(draw, shape)
            yield shape, lambda d, m=built: m(d, folder)
        parts = [visual(draw, draw(SHAPES, SHAPES, 0)) for _ in range(draw([1, 2, 3], [0, 4], 0.1))]
        odd = draw([False], [True], 0.03)
        said = words_of(draw, 0.1)
        yield "stack", lambda d, p=parts, o=odd, s=said: d.stack(
            *(["x"] if o else [part(d, folder) for part in p]), **s)
        for name in ("hostile", "empty", "not-utf8", "huge", "chart", "Bad", "", 5, None):
            if draw([0], [1], 0.02):
                yield "layout_file", lambda d, n=name: d.layout(d.layout_file(None, n, root=folder))
    # cards changed after they were built
    for _ in range(count):
        base = draw(["text", "list", "weather", "layout", "stat"], ["media"], 0.1)
        changes = Draw(draw.random.randrange(1 << 30))

        state = changes.random.getstate()

        def changed(d, b=base, c=state):
            again = Draw(0)
            again.random.setstate(c)
            card = {"text": lambda: d.text("x"), "list": lambda: d.list_card(["a"]),
                    "weather": lambda: d.weather("x", temperature=1),
                    "layout": lambda: d.layout(d.layout_file(None, "mine", root=folder)),
                    "stat": lambda: d.stat(1), "media": lambda: d.media(PNG, "image/png")}[b]()
            mutate(again, card)
            return card

        yield "changed", changed


def worker(folder: str, out: str, count: int) -> None:
    """Build and attach every case with the kit on PYTHONPATH."""
    from thalovant_skillkit import display, speech

    warned: list[str] = []

    class Keep(logging.Handler):
        def emit(self, record):
            warned.append(record.getMessage())

    logger = logging.getLogger("thalovant_skillkit")
    logger.addHandler(Keep())
    logger.propagate = False
    results = []
    for name, make in cases(folder, count):
        found = {"name": name, "error": None, "late": None, "wire": None, "why": ""}
        try:
            card = make(display)
        except Exception as error:  # noqa: BLE001 - the outcome is what is compared
            found["error"] = (type(error).__name__,
                              re.sub(r"0x[0-9a-f]+|(?<=in position )\d+", "N", str(error)))
            results.append(found)
            continue
        warned.clear()
        try:
            meta = display.attach(None, card)
            if meta is not None:
                found["wire"] = json.dumps(meta, ensure_ascii=False).encode("utf-8")
        except Exception as error:  # noqa: BLE001
            found["late"] = type(error).__name__  # the words would be lost with the card
        found["why"] = next((w for w in warned if "left off" in w), "")
        fit = getattr(speech, "fit_card_id", None)
        if fit is not None and found["wire"] is not None:
            meta = json.loads(found["wire"])
            found["long"] = json.dumps(fit(meta, LONG_SKILL)).encode()
            clean = getattr(speech, "_outside_card", None)
            if clean is not None and meta["display"].get("kind") != "clear":
                cleaned = clean(meta["display"], "en-US")
                if cleaned is not None:
                    found["clean"] = json.dumps({"display": cleaned}).encode()
        results.append(found)
    Path(out).write_bytes(pickle.dumps(results))


def run(kit: Path, folder: Path, count: int, label: str) -> list[dict]:
    out = folder / f"{label}.pickle"
    env = {**os.environ, "PYTHONPATH": str(kit), "PYTHONDONTWRITEBYTECODE": "1"}
    subprocess.run([sys.executable, str(Path(__file__).resolve()), "--worker", str(folder),
                    str(out), str(count)], env=env, check=True)
    return pickle.loads(out.read_bytes())  # noqa: S301 - written by this script just now


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--base", default="origin/main", help="git ref to compare with")
    parser.add_argument("--satellite", required=True, help="thalovant-voice's src directory")
    parser.add_argument("--count", type=int, default=1500, help="cases per builder")
    options = parser.parse_args()
    sys.path.insert(0, str(Path(options.satellite).resolve()))
    from thalovant_voice.display import parse

    def taken(wire: bytes, text: str = "", skill: str = "thalovant-skill-x.thalovant") -> str:
        try:
            parse(json.loads(wire), skill=skill, text=text)
        except Exception as error:  # noqa: BLE001
            return f"{type(error).__name__}: {error}"
        return ""

    with tempfile.TemporaryDirectory() as scratch:
        folder = Path(scratch)
        layouts = folder / "gui" / "thalovant"
        layouts.mkdir(parents=True)
        for name, content in (("mine", LAYOUT_TEXT), ("chart", LAYOUT_TEXT), ("empty", " "),
                              ("hostile", "x"), ("huge", "x" * 70_000)):
            (layouts / f"{name}.rfwtxt").write_text(content, encoding="utf-8")
        (layouts / "not-utf8.rfwtxt").write_bytes(b"\xff\xfe")
        base = folder / "base"
        archive = subprocess.run(["git", "-C", str(ROOT), "archive", options.base,
                                  "thalovant_skillkit"], check=True, capture_output=True).stdout
        with tarfile.open(fileobj=io.BytesIO(archive)) as tar:
            tar.extractall(base, filter="data")
        old = run(base, folder, options.count, "old")
        new = run(ROOT, folder, options.count, "new")

    if len(old) != len(new):
        print(f"the two runs made {len(old)} and {len(new)} cases")
        return 1
    broken: collections.Counter = collections.Counter()
    left_off: collections.Counter = collections.Counter()
    totals: collections.Counter = collections.Counter()
    for before, after in zip(old, new, strict=True):
        name = before["name"]
        totals["cases"] += 1
        if before["error"] != after["error"]:
            broken[f"{name}: base {before['error']} / now {after['error']}"] += 1
            continue
        if before["error"]:
            totals["refused by both, with the same error"] += 1
            continue
        totals["built by both"] += 1
        if after["late"]:
            broken[f"{name}: attach raised {after['late']}"] += 1
        wire = after["wire"]
        if wire is not None:
            totals["attached"] += 1
            for key, skill in (("wire", "thalovant-skill-x.thalovant"),
                               ("long", LONG_SKILL), ("clean", "s.x")):
                sent = after.get(key)
                if sent is not None:
                    # A card goes with words, which the satellite puts in a blank text card.
                    why = taken(sent, "Words said.", skill)
                    if why:
                        broken[f"{name}: the satellite refuses the {key} card: {why}"] += 1
        else:
            totals["left off"] += 1
            if before["wire"] is None:
                totals["left off, and the base could not send it either"] += 1
            elif taken(before["wire"], "Words said."):
                totals["left off, and the satellite refused what the base sent"] += 1
            else:
                reason = re.sub(r"-?\d[\d.e+]*", "N", after["why"].split(": ", 1)[-1])
                left_off[reason] += 1
        if before["late"]:
            totals["base raised inside speak (words lost), now spoken"] += 1

    for key, value in totals.items():
        print(f"{value:7d}  {key}")
    print("\nLeft off although the satellite took what the base sent (words said):")
    for reason, value in left_off.most_common():
        print(f"{value:7d}  {reason}")
    print(f"\nRule broken: {sum(broken.values())}")
    for reason, value in broken.most_common(30):
        print(f"{value:7d}  {reason[:300]}")
    return 1 if broken else 0


if __name__ == "__main__":
    if sys.argv[1:2] == ["--worker"]:
        worker(sys.argv[2], sys.argv[3], int(sys.argv[4]))
    else:
        sys.exit(main())
