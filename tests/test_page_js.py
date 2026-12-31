"""The sums and the words the page works out for itself, run in node against the same numbers Python works from.

The page is plain JavaScript with no build step, so its files are read as they are, with a stand-in for the browser."""

import json
import os
import shutil
import subprocess

import pytest
from test_prep import BLUE, FMT, RED, SIDE, SINCE, TODAY, _deck, _event, _quiet, _write  # noqa: F401

from mtg_data.analyze import format_view as fv
from mtg_data.analyze import pool as pools
from mtg_data.analyze import prep

UI = os.path.join(os.path.dirname(pools.__file__), "..", "sim", "lab_ui")
NODE = shutil.which("node")
pytestmark = pytest.mark.skipif(not NODE, reason="node isn't installed")

STUB = """
const el = () => new Proxy(function () {}, { get: (t, k) => (k === Symbol.toPrimitive ? () => "" : k === "children" || k === "childNodes" ? [] : el()), set: () => true, apply: () => el() });
const document = { documentElement: { classList: { contains: () => false } }, addEventListener() {}, querySelector: () => el(), querySelectorAll: () => [], createElement: () => el(), createElementNS: () => el() };
const location = { search: "", hash: "" }, history = { replaceState() {} }, localStorage = { getItem: () => null, setItem() {} };
const fetch = () => new Promise(() => {}), addEventListener = () => {}, setInterval = () => {}, Node = function () {};
"""


def _run(code, **given):
    """What an expression comes to on the page, with these names set to these values first."""
    src = "".join(open(os.path.join(UI, f), encoding="utf-8").read().replace('"use strict";', "", 1) + "\n" for f in ("ui.js", "prep.js", "format.js"))
    named = "".join(f"const {k} = {json.dumps(v)};\n" for k, v in given.items())
    done = subprocess.run([NODE, "-"], input=f"{STUB}{src}{named}console.log(JSON.stringify({code}));process.exit(0)", capture_output=True, text=True,
                          encoding="utf-8", timeout=60)  # fmt: skip
    assert done.returncode == 0, done.stderr[-2000:]
    return json.loads(done.stdout)


@pytest.fixture
def view(tmp_path):
    rows = [("Red Deck", RED, SIDE), ("Blue Deck", BLUE, SIDE), ("Green Deck", _deck("G"), SIDE), ("Black Deck", _deck("B"), SIDE)] * 8
    _write(tmp_path, *[_event(rows, f"2026-12-{d}", url=f"m/{d}", bracket=[]) for d in ("04", "18", "20")])
    return fv.build(FMT, str(tmp_path), since=SINCE, today=TODAY)


def test_the_page_and_the_command_make_the_same_sum_of_a_field(view):
    field = prep.field_of(view)
    got = _run("(S.view = v, rankField(f).map(r => [r.name, r.p, r.se]))", v=view, f=field)
    want = {n: (p, se) for n, p, se in fv.against(view, field)}
    assert len(got) == 4 and all(abs(want[n][0] - p) < 1e-9 and abs(want[n][1] - se) < 1e-9 for n, p, se in got)
    assert _run("(S.view = v, baseField())", v=view) == field


def test_a_name_thats_only_colours_has_no_place_in_the_ranking(view):
    """It had none, and the page looked it up anyway: somebody whose list read as "Gruul" got seven blank tabs."""
    first = view["decks"][0]
    first["vague"] = True
    got = _run("(S.view = v, rankField(baseField()).map(r => r.name))", v=view)
    assert len(got) == 3 and first["name"] not in got


def test_the_field_shows_the_share_the_decks_tab_does(view):
    f = {d: share for d, share in prep.field_of(view).items() if d != "Blue Deck"}  # it comes to 75, and Red Deck is still 25
    assert _run("(S.view = v, ofField(f, 'Red Deck'))", v=view, f=f) == next(d["share"] for d in view["decks"] if d["name"] == "Red Deck") == 25
    assert _run("(S.view = v, S.custom = true, ofField({ a: 30, b: 10 }, 'a'))", v=view) == 75


def test_decks_no_ones_results_can_order_arent_given_an_order():
    row = lambda name, p, se: dict(name=name, p=p, se=se)  # noqa: E731
    close, apart = [row("a", 51.4, 2.2), row("b", 51.3, 2.3), row("c", 47, 3)], [row("a", 58, 1), row("b", 50, 1), row("c", 49, 9)]
    assert _run("standing(r[0], r)", r=close) == "too close to call with the other 2"
    assert "".join(map(str, _run("standing(r[0], r)", r=apart))) == "clear of 1 of 2 others"
    assert "".join(map(str, _run("standing(r[1], r)", r=apart))) == "behind 1 of 2 others"
    sure = "[[60, 4], [60, 6], [40, 4]].map(([p, se]) => sureOf({ p, se }))"
    assert _run(sure) == [1, 0, -1]


def test_a_place_and_a_record_dont_look_alike():
    assert _run("[placed('1'), placed('5–8'), placed('5-8'), placed('12'), placed('5-0', true)]") == ["1st", "5th–8th", "5th–8th", "12th", "5–0"]
    assert _run("[signed(-1), signed(0.04), signed(2.26), count(1, 'cards'), count(1200, 'lists')]") == ["−1.0", "0.0", "+2.3", "1 card", "1,200 lists"]
