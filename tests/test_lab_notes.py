"""4.3.0: notes, past runs and changes to the data are read, written and taken back from Matchup Lab's pages.

What matters most here is what isn't lost: a note keeps every word a refresh didn't write, a run keeps its replays, and whatever is
deleted, renamed or left out has a way back. Names are placeholders. Nothing here reaches a network or writes outside its own folder."""

import json
import os
import shutil
import subprocess
import sys
import threading
import urllib.error
import urllib.request

import pytest
from test_lab_data import home  # noqa: F401
from test_matchup_lab import DECK, small  # noqa: F401
from test_pool import FMT, SINCE, _challenge, _write

from mtg_data.analyze import format_view, update_archetypes
from mtg_data.analyze import pool as pools
from mtg_data.classify import apply_corrections
from mtg_data.core import bin as bin_
from mtg_data.core import era, left_out, notes, paths, store, workspace
from mtg_data.sim import lab_notes, lab_server, runs
from mtg_data.sim import matchup_lab as lab

UI, NODE = lab_server.UI, shutil.which("node")
NOTE = """---
author: claude
date: 2026-08-01
archetype: Red Deck
---

# Red Deck

**What it is.**

## Game plan

Attack.

---

## Matchup data (pre-ban, through 2026-08-10)

| Opponent | Win% |
|---|---|
| Old Deck | 61% |

## Matchup data

old numbers

---

## Personal experience

I lost to Blue Deck twice.
"""


@pytest.fixture
def folder(tmp_path):
    (tmp_path / "notes" / "Archetypes").mkdir(parents=True)
    (tmp_path / "notes" / "Archetypes" / "[C] Red Deck.md").write_bytes(NOTE.encode())
    return str(tmp_path / "notes")


RED = "Archetypes/[C] Red Deck.md"


def _file(folder, id_=RED):
    with open(os.path.join(folder, *id_.split("/")), encoding="utf-8", newline="") as fh:
        return fh.read()


# ------------------------------------------------------------------------------------------------- what a refresh may write


def test_a_refresh_replaces_its_own_part_and_nothing_around_it():
    """Until 4.3.0 it cut the note off at the first heading that began with Matchup data. On 2026-12-27 three of the author's notes
    had lost the numbers frozen at the August ban, and anything written under the table would've gone the same way."""
    got = notes.set_part(NOTE, notes.LIVE, "## Matchup data\n\nnew numbers\n")
    assert got == NOTE.replace("old numbers", "new numbers")
    assert notes.set_part(got, notes.LIVE, "## Matchup data\n\nnew numbers\n") == got, "twice is the same as once"


def test_a_note_with_only_frozen_numbers_gets_its_new_ones_after_them():
    frozen = NOTE.split("## Matchup data\n")[0].rstrip() + "\n"
    got = notes.set_part(frozen, notes.LIVE, "## Matchup data\n\nnew\n")
    assert got.startswith(frozen.rstrip()) and got.endswith("\n---\n\n## Matchup data\n\nnew\n") and "Old Deck | 61%" in got


def test_update_archetypes_leaves_the_words_alone(folder, tmp_path, monkeypatch):
    monkeypatch.setattr(era, "DATA_DIR", str(tmp_path))
    _write(tmp_path, _challenge(30, 30, bracket=[("P0", "P1")]))
    view = format_view.build(FMT, str(tmp_path), since=SINCE, today="2026-12-20")
    monkeypatch.setattr(update_archetypes, "ARCH_DIR", os.path.join(folder, "Archetypes"))
    monkeypatch.setattr(update_archetypes, "PROJECT_DIR", folder)
    monkeypatch.setattr(update_archetypes, "FORMAT", "Pauper")
    done, _none = update_archetypes.update_files(view)
    text = _file(folder)
    assert [n for n, _g in done] == ["Red Deck"] and "45W-30L" in text and "old numbers" not in text
    assert "Old Deck | 61%" in text and "I lost to Blue Deck twice." in text and "Attack." in text
    out = update_archetypes.build_meta(view)
    with open(out, "a", encoding="utf-8") as fh:
        fh.write("\n---\n\n## Weekend recap\n\nBlue Deck won it.\n")
    update_archetypes.build_meta(view)
    text = _file(folder, os.path.basename(out))
    assert text.count("## Headline") == 1 and text.count("## Weekend recap") == 1 and text.rstrip().endswith("Blue Deck won it.")


def test_a_heading_inside_code_isnt_a_heading():
    text = "# T\n\n```\n## not one\n```\n\n## one\n\nx\n"
    front, parts = notes.split(text)
    assert front == "" and [h for h, _t in parts] == [None, "one"] and "".join(t for _h, t in parts) == text


# ------------------------------------------------------------------------------------------------- writing in a note


def test_a_part_is_saved_in_its_place(folder):
    n = notes.read(folder, RED)
    assert [(p["heading"], p["tool"]) for p in n["parts"]] == [
        (None, False), ("Game plan", False), ("Matchup data (pre-ban, through 2026-08-10)", False), ("Matchup data", True), ("Personal experience", False)]  # fmt: skip
    got = notes.save(folder, RED, n["version"], "## Game plan\n\nAttack, then burn.", 1)
    text = _file(folder)
    assert text.replace("Attack, then burn.", "Attack.").split("# Red Deck")[1] == NOTE.split("# Red Deck")[1]
    assert got["version"] != n["version"] and "\ndate: 2026-08-01" not in text and got["written"]


def test_a_refresh_in_the_middle_doesnt_get_in_the_way_and_another_writer_does(folder):
    n = notes.read(folder, RED)
    path = os.path.join(folder, *RED.split("/"))
    store.write_text(path, notes.set_part(_file(folder), notes.LIVE, "## Matchup data\n\nnewer numbers\n").replace("date: 2026-08-01", "date: 2026-12-27"))
    n = notes.save(folder, RED, n["version"], "## Game plan\n\nMine.", 1)
    assert "newer numbers" in _file(folder) and "Mine." in _file(folder)
    store.write_text(path, _file(folder).replace("Mine.", "Somebody else's."))
    with pytest.raises(notes.Changed):
        notes.save(folder, RED, n["version"], "## Game plan\n\nMine again.", 1)
    assert "Somebody else's." in _file(folder)


def test_nobody_writes_where_a_refresh_would_write_over_them(folder):
    v = notes.read(folder, RED)["version"]
    for part, text in ((3, "## Matchup data\n\nmine"), (5, "## Matchup data\n\nmine"), (1, "## Game plan\n\nx\n\n## Matchup data\n\nmine")):
        with pytest.raises(notes.NotDone, match="refresh writes"):
            notes.save(folder, RED, v, text, part)
    with pytest.raises(notes.NotDone, match="a heading of its own"):
        notes.save(folder, RED, v, "# Red Deck\n\n## Matchup data\n\nmine\n")
    assert _file(folder) == NOTE


def test_the_whole_note_keeps_the_numbers_wherever_their_heading_goes(folder):
    n = notes.read(folder, RED)
    assert "old numbers" not in n["whole"] and "## Matchup data\n" in n["whole"]
    n = notes.save(folder, RED, n["version"], "# Red Deck\n\n## Matchup data\n\n## New\n\nwords")
    assert _file(folder).split("---\n\n", 1)[1] == "# Red Deck\n\n## Matchup data\n\nold numbers\n\n---\n\n## New\n\nwords\n"
    notes.save(folder, RED, n["version"], "# Red Deck\n\nOnly this.")
    assert "Only this.\n\n## Matchup data\n\nold numbers" in _file(folder), "taken out by accident, they go back at the end"


def test_a_new_part_goes_above_the_numbers(folder):
    text = NOTE.split("\n---\n\n## Personal experience")[0].replace("## Matchup data (pre-ban, through 2026-08-10)", "## History")
    store.write_text(os.path.join(folder, *RED.split("/")), text)
    n = notes.read(folder, RED)
    n = notes.save(folder, RED, n["version"], "## Sideboard\n\nTwo of these.", len(n["parts"]))
    assert [p["heading"] for p in n["parts"]] == [None, "Game plan", "History", "Sideboard", "Matchup data"]
    n = notes.save(folder, RED, n["version"], "", 3)
    assert [p["heading"] for p in n["parts"]] == [None, "Game plan", "History", "Matchup data"]


def test_a_file_keeps_its_line_ends(folder):
    path = os.path.join(folder, *RED.split("/"))
    with open(path, "w", encoding="utf-8", newline="") as fh:
        fh.write(NOTE.replace("\n", "\r\n"))
    n = notes.read(folder, RED)
    assert "\r" not in n["whole"]
    notes.save(folder, RED, n["version"], "## Game plan\r\n\r\nx", 1)
    text = _file(folder)
    assert text.count("\r\n") == text.count("\n") and "\r\r" not in text


def test_a_new_deck_note_is_one_a_refresh_knows(folder):
    got = notes.new(folder, "Fire, Lord of Placeholders // Fire, Risen", "deck", "Duel Commander", "## Matchup data\n\n1 game\n")
    assert got["id"] == "Archetypes/[C] Fire, Lord of Placeholders.md" and got["parts"][-1]["tool"]
    assert notes.for_deck(folder, "Fire, Lord of Placeholders // Fire, Risen") == got["id"]
    assert notes.for_deck(folder, "Red-Deck") == RED, "Mono-Green and Mono Green are one deck"
    with pytest.raises(notes.NotDone, match="already"):
        notes.new(folder, "red deck", "deck")
    own = notes.new(folder, "Plan: Ottawa / Toronto?")
    assert own["id"] == "Plan- Ottawa - Toronto-.md" and own["kind"] == "other"


def test_only_notes_on_the_list_are_opened(folder, tmp_path):
    (tmp_path / "secret.md").write_text("x")
    for bad in ("../secret.md", "Archetypes/../../secret.md", str(tmp_path / "secret.md"), ".bin/x.md", "", "Archetypes"):
        for act in (notes.read, notes.delete):
            with pytest.raises(notes.NotDone, match="isn't there"):
                act(folder, bad)
    assert notes.new(folder, "../../up")["id"] == "-..-up.md" and not (tmp_path / "up.md").exists()


def test_a_rename_takes_the_links_along(folder):
    store.write_text(os.path.join(folder, "[C] Other.md"), "See [[[C] Red Deck]] and [[[C] Red Deck|it]], not [[[C] Red Deck Two]].\n")
    assert notes.rename(folder, RED, "Scarlet Deck") == "Archetypes/[C] Scarlet Deck.md"
    assert _file(folder, "[C] Other.md") == "See [[[C] Scarlet Deck]] and [[[C] Scarlet Deck|it]], not [[[C] Red Deck Two]].\n"


def test_deleted_is_in_the_bin_until_somebody_empties_it(folder):
    tag = notes.delete(folder, RED)
    assert notes.listing(folder) == [] and [x["what"] for x in bin_.kept(folder)] == ["Red Deck"]
    store.write_text(os.path.join(folder, *RED.split("/")), "another")
    with pytest.raises(bin_.NotThere, match="another"):
        bin_.put_back(folder, tag)
    notes.delete(folder, RED)
    bin_.put_back(folder, tag)
    assert _file(folder) == NOTE and len(bin_.kept(folder)) == 1
    with pytest.raises(bin_.NotThere):
        bin_.put_back(folder, "../Archetypes")
    assert bin_.empty(folder) == 1 and bin_.kept(folder) == []


def test_every_kind_of_note_is_told_apart():
    want = {
        RED: "deck", "[C] VOD Review - Blue 2026-09-01.md": "review", "[C] Play Profile.md": "profile", "[C] Play Profile - Red Deck.md": "profile",
        "[C] Play Profile Ontology Review 2026-09-04.md": "other", "[C] Meta Snapshot — A Set.md": "snapshot", "Snapshots/[C] Meta Snapshot — Week of 2026-12-21.md": "snapshot",
        "[C] matchup-lab red 2026-12-22.md": "report", "mtgo_deck_log.md": "log", "[C] Data Refresh.md": "log", "My plan.md": "other",
    }  # fmt: skip
    assert {k: notes.kind_of(k) for k in want} == want


def test_words_are_found_and_shown_where_they_are(folder):
    assert notes.find(folder, "blue deck TWICE") == {RED: "I lost to Blue Deck twice."} or "Blue Deck twice" in notes.find(folder, "blue deck TWICE")[RED]
    assert notes.find(folder, "red deck") and notes.find(folder, "x") == {} and notes.find(folder, "nobody wrote this") == {}


# ------------------------------------------------------------------------------------------------- events and names


@pytest.fixture
def data(tmp_path, monkeypatch):
    d = tmp_path / "data"
    d.mkdir()
    monkeypatch.setattr(era, "DATA_DIR", str(d))
    _write(d, _challenge(30, 30, bracket=[("P0", "P1")]), _challenge(30, 30, url="m/2", date="2026-12-11"))
    return d


def test_an_event_left_out_is_out_of_everything_and_comes_back(data):
    before = pools.load(str(data), FMT, SINCE)
    copy = [dict(name="MTGO Challenge 32", url="t8?e=1", date="2026-12-10", players=30,
                 decks=[dict(player=f"P{i}", mainboard=dict(x.main), place=str(i + 1), label="Red Deck", url=f"t8?e=1&d={i}")
                        for i, x in enumerate(before.lists[:8])])]  # fmt: skip
    (data / "mtgtop8_standard_events.json").write_text(json.dumps(copy))
    left_out.change(str(data), "M/1", True, "Challenge 32", "2026-12-10")
    got = pools.load(str(data), FMT, SINCE)
    assert set(before.events) == {"m/1", "m/2"} and set(got.events) == {"m/2"}
    assert len(got.lists) == 30 and not got.bracket and len(got.records) == 30, "mtgtop8's copy of it stays out too"
    view = format_view.build(FMT, str(data), since=SINCE, today="2026-12-20", pool=got)
    assert [e["name"] for e in view["kept_out"]] == ["Challenge 32"]
    left_out.change(str(data), "m/1", False)
    assert set(pools.load(str(data), FMT, SINCE).events) == {"m/1", "m/2"} and left_out.load(str(data)) == {}


def test_a_list_of_them_that_wont_open_stops_the_read(data):
    (data / left_out.NAME).write_text("{ half")
    with pytest.raises(store.Unreadable):
        pools.load(str(data), FMT, SINCE)


def test_one_list_is_named_by_hand_and_taken_back(data):
    pool = pools.load(str(data), FMT, SINCE)
    row = next(r for r in format_view.event(pool, "m/1", str(data))["rows"] if r["player"] == "P0")
    assert (row["deck"], row["place"], row["record"], row["by_hand"]) == ("Red Deck", "1", "5-0", False)
    apply_corrections.name_one(str(data), row["url"], "Blue Deck", row["deck"], "P0", "Challenge")
    after = format_view.event(pools.load(str(data), FMT, SINCE), "m/1", str(data))
    assert [(r["deck"], r["by_hand"]) for r in after["rows"][:3]] == [("Blue Deck", True), ("Blue Deck", False), ("Red Deck", False)]
    apply_corrections.apply_to_classifications(str(data), apply_corrections.load_overrides(str(data))["overrides"])  # as a refresh does
    apply_corrections.take_back(str(data), row["url"])
    assert "m/1;m/1#0" not in json.loads((data / "mtgo_classifications.json").read_text())
    assert not format_view.event(pools.load(str(data), FMT, SINCE), "m/1", str(data))["rows"][0]["by_hand"]


def test_every_event_on_file_is_on_the_page(data):
    league = dict(name="Standard League", url="m/league", date="2026-12-12", decks=[dict(player="Q", mainboard={"Placeholder R1": 4}, deck="Red Deck", url="m/league#Q")])
    (data / "mtgo_5-0_latest.json").write_text(json.dumps([league]))
    view = format_view.build(FMT, str(data), since=SINCE, today="2026-12-20")
    assert [(e["id"], e["lists"]) for e in view["events"]] == [("m/2", 30), ("m/1", 30)]
    assert [(e["id"], e["level"], e["lists"], e["matches"]) for e in view["others"]] == [("m/league", "league", 1, 0)]


# ------------------------------------------------------------------------------------------------- past runs


@pytest.fixture
def played(small, tmp_path, monkeypatch):  # noqa: F811
    fd, deck, ck = small
    monkeypatch.setattr(runs, "folder", lambda fmt: str(tmp_path / "simulations"))
    monkeypatch.setattr(runs, "resolve_output_dir", lambda fmt: str(tmp_path / "notes"))
    (tmp_path / "notes").mkdir()

    def play(games=10, swaps=("Opt -> Tarfire",), opps=("Bears", "Burn"), **more):
        state = fd.state(deck, fd.variants(deck, list(swaps)), list(opps), turns=6)
        out = lab.run(state, games, workers=1, checkpoints=ck)
        asked = dict(deck=DECK, deck_name="Placeholder Deck", swaps=list(swaps), opponents=list(opps), games=games, turns=6, **more)
        return runs.keep(fd, state, out, asked, 1.0), state

    play.fd = fd
    return play


def test_a_run_is_kept_with_everything_it_needs_to_be_opened_again(played, tmp_path):
    id_, state = played(pool=r"C:\Users\Someone\.mtg-data\lab_pools\mine.json".replace("\\", os.sep))
    (card,) = runs.listing("Modern")
    assert card["id"] == id_ and card["deck"] == "Placeholder Deck" and [r[0] for r in card["rows"]] == ["Bears", "Burn"] and card["setup"]["swaps"] == ["Opt -> Tarfire"]
    assert card["setup"]["pool"] == "mine.json", "a folder of this PC's means nothing on the other"
    _card, got = runs.load("Modern", id_)
    assert [len(r["seq"]) for r in got["rows"]] == [10, 10] and got["replays"]
    for v in state["order"]:
        for seed in (0, 7):
            now, kept = lab.replay(state, v, "Bears", seed), runs.replay("Modern", id_, v, "Bears", seed)
            assert json.dumps(now["events"], sort_keys=True) == json.dumps(kept["events"], sort_keys=True), "the same game, from the files alone"
            assert kept["then"] == {"win": "W", "loss": "L", "open": "O"}[kept["result"]]
    assert "# matchup-lab" in (tmp_path / "simulations" / id_ / "report.md").read_text(encoding="utf-8")


def test_the_same_run_taken_further_takes_its_place(played):
    first, _s = played(5)
    runs.describe("Modern", first, "A name", "What I took from it")
    again, _s = played(10)
    assert again == first
    (card,) = runs.listing("Modern")
    assert card["games"] == 10 and card["title"] == "A name" and card["comment"] == "What I took from it"
    other, _s = played(10, swaps=())
    assert other != first and len(runs.listing("Modern")) == 2


def test_a_run_is_deleted_to_the_bin(played, tmp_path):
    id_, _s = played()
    runs.delete("Modern", id_)
    top = str(tmp_path / "simulations")
    assert runs.listing("Modern") == [] and len(bin_.kept(top)) == 1
    with pytest.raises(runs.NotDone, match="isn't there"):
        runs.load("Modern", "../notes")
    bin_.put_back(top, bin_.kept(top)[0]["id"])
    assert [r["id"] for r in runs.listing("Modern")] == [id_] and runs.replay("Modern", id_, "as is", "Burn", 1)["events"]


def test_a_report_from_before_runs_were_kept_is_on_the_list(played, tmp_path):
    fd = played.fd
    deck = fd.deck(DECK)
    state = fd.state(deck, fd.variants(deck, ["Opt -> Tarfire"]), ["Bears"], turns=6)
    lab.write_report(fd, state, "Placeholder Deck", 10, lab.run(state, 10, workers=1, checkpoints=str(tmp_path / "ck")), str(tmp_path / "notes"))
    (card,) = runs.listing("Modern")
    assert card["old"] and card["games"] == 10
    _c, got = runs.load("Modern", card["id"])
    assert not got["replays"] and got["rows"][0]["seq"] == "" and got["rows"][0]["variants"]["Tarfire for Opt"]["games"] == 10
    with pytest.raises(runs.NotDone, match="old report"):
        runs.replay("Modern", card["id"], "as is", "Bears", 0)
    runs.delete("Modern", card["id"])
    assert os.listdir(tmp_path / "notes") == [bin_.FOLDER], "the report's two files go together"


def test_a_report_becomes_a_note_once(played, tmp_path):
    id_, _s = played()
    name = runs.as_note("Modern", id_)
    assert notes.kind_of(name) == "report" and runs.as_note("Modern", id_) == name
    store.write_text(str(tmp_path / "notes" / name), "written over by hand")
    assert runs.as_note("Modern", id_) != name and (tmp_path / "notes" / name).read_text() == "written over by hand"


def test_the_command_line_keeps_its_runs_too(small, tmp_path, monkeypatch):  # noqa: F811
    fd, _deck, _ck = small
    monkeypatch.setattr(lab, "FormatData", lambda *a, **k: fd)
    monkeypatch.setattr(runs, "folder", lambda fmt: str(tmp_path / "simulations"))
    monkeypatch.setattr(runs, "resolve_output_dir", lambda fmt: str(tmp_path / "notes"))
    (tmp_path / "burn.txt").write_text(DECK)
    assert lab.main(["--no-gui", "--format", "Modern", "--deck", str(tmp_path / "burn.txt"), "--vs", "Bears", "--games", "5", "--turns", "6", "--workers", "1", "--out", str(tmp_path / "out")]) == 0
    (card,) = runs.listing("Modern")
    assert card["by"] == "terminal" and card["deck"] == "burn" and card["setup"]["deck"] == DECK


# ------------------------------------------------------------------------------------------------- the pages


@pytest.fixture
def served(home, monkeypatch):  # noqa: F811
    monkeypatch.setattr(lab_notes, "resolve_output_dir", lambda f: workspace.formats()[f]["insights"])
    monkeypatch.setattr(lab_notes, "resolve_data_dir", lambda f: workspace.formats()[f]["scrapes"])
    monkeypatch.setattr(runs, "resolve_output_dir", lambda f: workspace.formats()[f]["insights"])
    monkeypatch.setattr(runs, "folder", lambda f: os.path.join(workspace.formats()[f]["root"], runs.FOLDER))
    app = lab_server.Lab()
    monkeypatch.setattr(app, "format_list", lambda: ["Standard", "Duel Commander"])
    monkeypatch.setattr(app, "stamp", lambda f: 1)
    srv = lab_server.Server(("127.0.0.1", 0), lab_server.handler_for(app))
    threading.Thread(target=srv.serve_forever, daemon=True).start()

    def call(path, body=None, **headers):
        req = urllib.request.Request(f"http://127.0.0.1:{srv.server_address[1]}{path}", data=json.dumps({"format": "Standard", **(body or {})}).encode(),
                                     headers={"Content-Type": "application/json", **headers})  # fmt: skip
        try:
            with urllib.request.urlopen(req, timeout=30) as fh:
                return fh.status, json.load(fh)
        except urllib.error.HTTPError as e:
            return e.code, json.load(e)

    call.app = app
    yield call
    srv.shutdown()


def test_a_note_from_start_to_bin_over_http(served):
    code, n = served("/api/notes/new", {"title": "Plan"})
    assert code == 200 and n["id"] == "Plan.md"
    code, n2 = served("/api/notes/save", {"id": "Plan.md", "version": n["version"], "text": "# Plan\n\nBring <b>two</b> decks."})
    assert code == 200 and served("/api/notes/save", {"id": "Plan.md", "version": n["version"], "text": "x"})[0] == 409
    assert served("/api/notes/find", {"q": "two"})[1]["found"]
    code, d = served("/api/notes/delete", {"id": "Plan.md"})
    assert code == 200 and d["notes"] == [] and d["bin"][0]["id"] == d["binned"]
    assert served("/api/notes/restore", {"id": d["binned"]})[1]["back"] == ["Plan.md"]
    assert served("/api/notes/read", {"id": "../../mtg_workspace.json"})[0] == 400
    assert served("/api/notes/nothing")[0] == 404 and served("/api/notes/list", {"format": "Vintage"})[0] == 400


def test_another_site_cant_delete_a_note(served):
    served("/api/notes/new", {"title": "Plan"})
    for how in (dict(Origin="https://example.invalid"), dict(Host="example.invalid"), {"Content-Type": "text/plain"}):
        assert served("/api/notes/delete", {"id": "Plan.md"}, **how)[0] == 403
        assert served("/api/notes/list", **how)[0] == 403
    assert len(served("/api/notes/list")[1]["notes"]) == 1


def test_what_was_changed_is_listed_with_a_way_back(served):
    data_dir = workspace.formats()["Standard"]["scrapes"]
    assert served("/api/event/out", {"id": "m/1", "name": "Challenge", "date": "2026-12-10"})[0] == 200
    apply_corrections.name_one(data_dir, "m/2#0", "Red Deck", "Blue Deck", "P0", "Challenge")
    _c, got = served("/api/changes/list")
    assert [e["name"] for e in got["events"]] == ["Challenge"] and [(x["name"], x["was"]) for x in got["lists"]] == [("Red Deck", "Blue Deck")]
    served("/api/changes/undo", {"kind": "event", "id": "m/1"})
    _c, got = served("/api/changes/undo", {"kind": "list", "id": "m/2#0"})
    assert got == {"events": [], "rules": [], "lists": []} and served("/api/changes/undo", {"kind": "rule", "id": "nothing"})[0] == 400


def test_the_data_isnt_changed_under_an_update(served, monkeypatch):
    monkeypatch.setattr(served.app.desk, "working_on", lambda f: "a step")
    code, got = served("/api/event/out", {"id": "m/1"})
    assert code == 400 and "being updated" in got["error"] and left_out.load(workspace.formats()["Standard"]["scrapes"]) == {}


# ------------------------------------------------------------------------------------------------- md.js


def _md(text, **ctx):
    code = f"const Md = require({json.dumps(os.path.join(UI, 'md.js'))}); const c = {json.dumps(ctx)}; c.find = w => (w.includes('Red Deck') ? 'red' : null); console.log(JSON.stringify(Md.read({json.dumps(text)}, c)))"
    done = subprocess.run([NODE, "-e", code], capture_output=True, text=True, encoding="utf-8", timeout=60)
    assert done.returncode == 0, done.stderr[-1500:]
    return json.loads(done.stdout)


needs_node = pytest.mark.skipif(not NODE, reason="node isn't installed")


@needs_node
def test_what_a_note_says_is_never_html():
    """The arrays are drawn with createElement, and only for the tags the page knows."""
    got = _md('<img src=x onerror=alert(1)> [a](javascript:alert(1)) ![b](https://example.invalid/c.png)\n\n<script>x</script>')
    flat = json.dumps(got)
    assert '"img"' not in flat and '["script"' not in flat and '"href": "javascript' not in flat
    page = open(os.path.join(UI, "notes.js"), encoding="utf-8").read()
    assert "innerHTML" not in page and "insertAdjacentHTML" not in page


@needs_node
def test_a_note_reads_as_it_does_in_obsidian():
    got = _md("> [!warning] Banned: Placeholder\n> gone\n\n- a\n  - b\n- [x] c\n\n| Card | N |\n|---|---:|\n| `a|b` | {2}{R} |\n\nSee [[[C] Red Deck|it]] and [[Nothing]].")
    assert got[0][:2] == ["callout", {"kind": "warning", "title": "Banned: Placeholder"}]
    assert got[1][2][0][2][1][0] == "ul" and got[1][2][1][1] == {"task": True}
    assert got[2][1]["side"] == [None, "right"] and got[2][2][1] == [[["code", {}, ["a|b"]]], [["mana", {"of": "2"}, ["2"]], ["mana", {"of": "R"}, ["R"]]]]
    assert ["note", {"to": "red"}, ["it"]] in got[3][2] and ["note", {"to": None}, ["Nothing"]] in got[3][2]


@needs_node
def test_a_card_is_marked_and_a_word_isnt():
    got = _md("Pull ahead, then Pull again and pull. Long Placeholder Name’s cost.", cards=["long placeholder name", "pull"])[0][2]
    assert [x[2][0] for x in got if isinstance(x, list)] == ["Pull", "Long Placeholder Name"] and got[0].startswith("Pull ahead")


def test_every_page_and_script_ships():
    sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "scripts"))
    from build_plugin import repo, should_ship

    page = open(os.path.join(UI, "notes.html"), encoding="utf-8").read()
    assert all(f'src="{f}"' in page for f in ("ui.js", "data.js", "md.js", "notes.js"))
    for f in ("notes.html", "notes.js", "notes.css", "md.js", "past.js"):
        assert should_ship((repo / os.path.relpath(os.path.join(UI, f), repo)).relative_to(repo)), f
    for page in ("index.html", "format.html", "notes.html"):
        assert 'href="notes.html"' in open(os.path.join(UI, page), encoding="utf-8").read()
    assert paths.ROOT_DIR
