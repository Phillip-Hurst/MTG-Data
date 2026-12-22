"""
matchup-lab: the engine room behind the page. It plays deck-sim's games (same seeds, same numbers), in chunks
that are saved and reused, and it finds formats and workspace folders on whichever machine it runs on.
The page's HTTP path is tested end to end once (the last test); its drawing is checked by eye.
"""

import json
import os
import random
import re
import threading

import pytest

from mtg_data import cli
from mtg_data.core import paths
from mtg_data.sim import cardpool, engine, formats
from mtg_data.sim import forge as forgemod
from mtg_data.sim import matchup_lab as lab

HERE = os.path.dirname(os.path.abspath(__file__))
with open(os.path.join(HERE, "fixtures", "sim_atomic.json"), encoding="utf-8") as _fh:
    ATOMIC = json.load(_fh)
with open(os.path.join(HERE, "fixtures", "forge_scripts.txt"), encoding="utf-8") as _fh:
    _blocks = re.split(r"(?m)^---$", re.sub(r"(?m)^#.*\n", "", _fh.read()))
FORGE = {f[0]["name"]: f for f in (forgemod.parse_script(b.strip()) for b in _blocks) if f}

DECK = "20 Island\n20 Mountain\n4 Lightning Bolt\n4 Counterspell\n4 Opt\n4 Murktide Regent\n4 Fatal Push\n"
BEARS = ["Forest"] * 24 + ["Grizzly Bears"] * 36
BURN = ["Mountain"] * 24 + ["Lightning Bolt"] * 20 + ["Tarfire"] * 16


def _fd():
    """A FormatData built from the fixtures instead of the data folder."""
    fd = lab.FormatData.__new__(lab.FormatData)
    fd.prof = formats.profile("Modern")
    fd.min_lists = 1
    fd.atomic = ATOMIC
    fd.index = cardpool.Index(ATOMIC)
    fd.scripts = FORGE
    fd.since = "2026-10-26"
    fd.report = {"lists_read": 3}
    fd.pools = {
        "Bears": {"lists": [{"id": "b1", "cards": BEARS, "commander": None, "ident": "G"},
                            {"id": "b2", "cards": BEARS, "commander": None, "ident": "G"}],
                  "count": 2, "share": 66.7},
        "Burn": {"lists": [{"id": "r1", "cards": BURN, "commander": None, "ident": "R"}], "count": 1, "share": 33.3},
    }  # fmt: skip
    return fd


@pytest.fixture
def small(monkeypatch, tmp_path):
    monkeypatch.setattr(lab, "CHUNK", 5)
    monkeypatch.setattr(lab, "CHECKPOINTS", str(tmp_path / "lab"))
    fd = _fd()
    deck = fd.deck(DECK)
    return fd, deck, str(tmp_path / "lab")


def test_matchup_lab_is_a_command():
    assert cli.COMMANDS["matchup-lab"] == "mtg_data.sim.matchup_lab"


def test_it_plays_deck_sims_games(small):
    fd, deck, ck = small
    state = fd.state(deck, fd.variants(deck), ["Bears"])
    out = lab.run(state, 12, workers=1, checkpoints=ck)
    assert out["complete"] and out["games_played"] == 12
    # deck-sim's loop, same seeds and list picks
    engine.set_db(state["db"])
    engine.set_forge(state["forge"])
    us = {"cards": deck["ours"], "commander": None, "ident": deck["ident"]}
    lists = fd.pools["Bears"]["lists"]
    rows = [
        engine.play(us, lists[random.Random(s * 7919 + 17).randrange(2)], fd.prof, s, policy="greedy", turns=10)
        for s in range(12)
    ]
    assert out["results"]["as is"]["Bears"] == engine.summarise(rows, False)


def test_saved_games_are_reused_for_more_games_new_matchups_and_new_swaps(small):
    fd, deck, ck = small
    state = fd.state(deck, fd.variants(deck), ["Bears"])
    lab.run(state, 10, workers=1, checkpoints=ck)
    again = lab.run(state, 15, workers=1, checkpoints=ck)
    assert (again["resumed"], again["games_played"]) == (10, 5)  # more games: only the new seeds
    both = fd.state(deck, fd.variants(deck, ["Fatal Push -> Tarfire"]), ["Bears", "Burn"])
    out = lab.run(both, 15, workers=1, checkpoints=ck)
    assert (out["resumed"], out["games_played"]) == (15, 45)  # the list as is against Bears was played
    assert out["results"]["Tarfire for Fatal Push"]["Burn"]["games"] == 15


def test_a_stop_keeps_what_was_played_and_variants_stay_even(small):
    fd, deck, ck = small
    state = fd.state(deck, fd.variants(deck, ["Fatal Push -> Tarfire"]), ["Bears"])
    stop = threading.Event()
    seen = []

    def progress(done, total, v, o):
        seen.append(done)
        if done >= 10:
            stop.set()

    out = lab.run(state, 30, workers=1, on_progress=progress, stop=stop, checkpoints=ck)
    assert not out["complete"] and out["games_played"] == 10
    r = out["results"]
    assert r["as is"]["Bears"]["games"] == r["Tarfire for Fatal Push"]["Bears"]["games"] == 5
    rest = lab.run(state, 30, workers=1, checkpoints=ck)
    assert rest["complete"] and (rest["resumed"], rest["games_played"]) == (10, 50)


def test_another_engine_version_doesnt_reuse_games(small, monkeypatch):
    fd, deck, ck = small
    state = fd.state(deck, fd.variants(deck), ["Bears"])
    lab.run(state, 5, workers=1, checkpoints=ck)
    monkeypatch.setattr(lab, "_engine_hash", lambda: "changed")
    assert lab.run(state, 5, workers=1, checkpoints=ck)["resumed"] == 0


def test_deck_problems_and_bad_swaps_say_what_to_fix(small):
    fd, _deck, _ck = small
    with pytest.raises(lab.LabError) as e:
        fd.deck("4 Island\n")
    assert e.value.problems
    deck = fd.deck(DECK)
    with pytest.raises(lab.LabError, match="isn't in the list"):
        fd.variants(deck, ["Brainstorm -> Opt"])
    with pytest.raises(lab.LabError, match="OUT -> IN"):
        fd.variants(deck, ["Opt for Brainstorm"])


def test_matchups_by_name(small):
    fd, _d, _c = small
    assert fd.match(["burn"]) == ["Burn"]
    assert fd.match(["Bears", "u"]) == ["Bears", "Burn"]
    with pytest.raises(lab.LabError, match="no matchup"):
        fd.match(["Elves"])


def test_the_report_compares_variants_game_for_game(small, tmp_path):
    fd, deck, ck = small
    state = fd.state(deck, fd.variants(deck, ["Fatal Push -> Tarfire"]), ["Bears", "Burn"])
    out = lab.run(state, 10, workers=1, checkpoints=ck)
    mpath, jpath = lab.write_report(fd, state, "Izzet test", 10, out, str(tmp_path / "out"))
    text = open(mpath, encoding="utf-8").read()
    assert os.path.basename(mpath) == f"[C] matchup-lab izzet-test {lab.datetime.date.today().isoformat()}.md"
    assert "## Tarfire for Fatal Push" in text and "Win vs as is" in text and "Card coverage" in text
    payload = json.load(open(jpath, encoding="utf-8"))
    assert payload["complete"] and set(payload["field"]) == {"as is", "Tarfire for Fatal Push"}


def test_workspace_paths_written_on_another_machine_are_found_here(tmp_path):
    vault = tmp_path / "Second Brain"
    (vault / "MTG Data" / "Duel Commander" / "scrapes").mkdir(parents=True)
    (vault / "02 Projects" / "MTG").mkdir(parents=True)
    ws = vault / "MTG Data" / "mtg_workspace.json"
    ws.write_text("{}")
    other = r"C:\Users\Someone\OneDrive\Second Brain"
    assert paths._relocate(other + r"\MTG Data\Duel Commander\scrapes", str(ws)) == str(
        vault / "MTG Data" / "Duel Commander" / "scrapes"
    )
    assert paths._relocate(other + r"\02 Projects\MTG", str(ws)) == str(vault / "02 Projects" / "MTG")
    assert paths._relocate(r"C:\Nowhere\at\all", str(ws)) == r"C:\Nowhere\at\all"


def test_one_variant_can_swap_several_cards(small):
    fd, deck, _ck = small
    (_l0, base), (label, v) = fd.variants(deck, ["Opt -> Island; Fatal Push -> Mountain"])
    assert label == "Island for Opt + Mountain for Fatal Push"
    assert v.count("Island") == base.count("Island") + 1 and v.count("Mountain") == base.count("Mountain") + 1
    changed = [i for i, (a, b) in enumerate(zip(base, v, strict=True)) if a != b]
    assert changed == [base.index("Opt"), base.index("Fatal Push")]


def test_the_web_page_runs_a_matchup_and_replays_a_game_over_http(small, monkeypatch, tmp_path):
    """The page's whole path, end to end on a local port: info, the deck check, a run, its results, a replay."""
    import http.server
    import time
    import urllib.request

    from mtg_data.sim import lab_server

    fd, _deck, _ck = small
    monkeypatch.setattr(lab_server, "SETTINGS", str(tmp_path / "settings.json"))
    monkeypatch.setattr(lab_server, "CARD_CACHE", str(tmp_path / "cards.json"))
    monkeypatch.setattr(lab, "write_report", lambda *a, **k: (str(tmp_path / "report.md"), None))
    app = lab_server.Lab()
    monkeypatch.setattr(app, "format_data", lambda fmt, pool=None: fd)
    srv = http.server.ThreadingHTTPServer(("127.0.0.1", 0), lab_server.handler_for(app))
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    base = f"http://127.0.0.1:{srv.server_address[1]}"

    def call(path, body=None):
        data = None if body is None else json.dumps(body).encode()
        req = urllib.request.Request(base + path, data=data, headers={"Content-Type": "application/json"})
        with urllib.request.urlopen(req, timeout=30) as fh:
            return json.load(fh)

    try:
        assert call("/api/info")["version"]
        assert call("/api/deck", {"format": "Modern", "text": DECK})["ok"]
        page = urllib.request.urlopen(base + "/").read().decode()
        assert "Matchup Lab" in page
        call("/api/run", {"format": "Modern", "deck": DECK, "swaps": ["Opt -> Fatal Push"], "opponents": ["Bears"],
                          "games": 10, "turns": 6, "workers": 1})
        for _ in range(300):
            r = call("/api/run")
            if r["status"] != "running":
                break
            time.sleep(0.1)
        assert r["status"] == "done", r
        row = r["results"]["rows"][0]
        assert row["opponent"] == "Bears" and row["games"] == 10 and len(row["seq"]) == 10
        (v,) = row["variants"].values()
        assert len(v["after"]) == 10 and set(v["better"]) | set(v["worse"]) <= set(range(10))
        rp = call("/api/replay", {"variant": "as is", "opponent": "Bears", "seed": 3})
        assert rp["events"] and all(e["state"] is not None for e in rp["events"])
        assert rp["events"][-1]["kind"] == "end" or rp["events"][-1]["text"]
    finally:
        srv.shutdown()
