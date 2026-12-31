"""The Android test app's Python: what goes in it, what it does on the phone, and what the tool leaves out there.

No test here reaches a network, builds the app or needs a phone."""

import gzip
import json
import os
import subprocess
import sys
import time
import zipfile
from types import SimpleNamespace

import pytest

from mtg_data.core import workspace
from mtg_data.ingest import build_mtgtop8_baseline as top8
from mtg_data.ingest import fetch_mtgo_json as mtgo
from mtg_data.sim import lab_data, lab_server

ANDROID = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "android")
sys.path[:0] = [ANDROID, os.path.join(ANDROID, "app", "src", "main", "python")]

import pack  # noqa: E402
import phone  # noqa: E402

CARDS = "mtgjson_AtomicCards.json.gz"


def _card(fmt="standard", **more):
    unread = dict(foreignData=[{}], rulings=[{}], purchaseUrls={})
    return [dict(name="x", text="Draw a card.", legalities={fmt: "Legal"}, **unread, **more)]


def _scrapes(tmp_path, n=600, folder="scrapes", fmt="standard"):
    d = tmp_path / folder
    (d / "arena").mkdir(parents=True)
    (d / "arena" / "game.json").write_text("{}")
    (d / "mtgo_challenge_latest.json").write_text("[]")
    (d / "deck_rules.json").write_text('{"packed": 1}')
    cards = {f"Card {i}": _card(fmt) for i in range(n)}
    cards |= {"Old Card": _card("vintage"), "Banned Card": _card(fmt, side="a")}
    with gzip.open(d / CARDS, "wt") as fh:
        json.dump({"data": cards}, fh)
    return d


def _pack(tmp_path, monkeypatch, scrapes, days=("2026-12-20", "2026-12-27"), **more):
    out = tmp_path / "lab.zip"
    lists = [SimpleNamespace(date=d) for d in days]
    monkeypatch.setattr(pack, "OUT", str(out))
    monkeypatch.setattr(pack.pools, "load", lambda folder, fmt, since: SimpleNamespace(lists=lists))
    folders = {"Standard": scrapes, **{k.replace("_", " "): v for k, v in more.items()}}
    pack.main([x for fmt, folder in folders.items() for x in ("--format", f"{fmt}={folder}")])
    return str(out)


# ------------------------------------------------------------------------------------------------------- what goes in


def test_the_pack_has_the_tool_and_the_results_and_no_games_of_yours(tmp_path, monkeypatch, capsys):
    duel = _scrapes(tmp_path, folder="dc", fmt="duel")
    with zipfile.ZipFile(_pack(tmp_path, monkeypatch, _scrapes(tmp_path), Duel_Commander=duel)) as z:
        names = set(z.namelist())
        cards = json.loads(gzip.decompress(z.read("data/Standard/" + CARDS)))["data"]
        about = json.loads(z.read("pack.json"))
    assert {"code/src/mtg_data/sim/lab_server.py", "code/config/archetype_names.json"} <= names
    assert {f"data/{f}/mtgo_challenge_latest.json" for f in ("Standard", "Duel Commander")} <= names
    assert about == {"formats": dict.fromkeys(("Standard", "Duel Commander"), "2026-12-27")}, "the newest day"
    assert not [n for n in names if "arena/" in n and n.startswith("data/") or "__pycache__" in n]
    assert len(cards) == 601 and "Old Card" not in cards, "only this format's cards"
    assert set(cards["Card 1"][0]) == {"name", "text", "legalities"}, "the parts nothing reads are most of the file"
    assert "Standard, 601 cards, results to 2026-12-27" in capsys.readouterr().out


def test_a_pack_with_hardly_any_cards_or_no_results_isnt_written(tmp_path, monkeypatch):
    with pytest.raises(SystemExit, match="something's wrong"):
        _pack(tmp_path, monkeypatch, _scrapes(tmp_path, n=3))
    with pytest.raises(SystemExit, match="no Standard results"):
        _pack(tmp_path, monkeypatch, _scrapes(tmp_path, folder="empty"), days=())
    assert not (tmp_path / "lab.zip").exists()


# ------------------------------------------------------------------------------------------------------- on the phone


def test_a_new_install_brings_new_results_and_leaves_what_you_told_it(tmp_path, monkeypatch):
    archive, home = _pack(tmp_path, monkeypatch, _scrapes(tmp_path)), tmp_path / "phone"
    about = phone.unpack(archive, str(home), "1")
    data, code = home / "lab" / "Standard" / "scrapes", home / "lab" / "code"
    assert about["format"] == "Standard" and about["formats"] == {"Standard": "2026-12-27"}
    assert json.loads((home / "lab" / "mtg_workspace.json").read_text())["formats"]["Standard"]["scrapes"] == str(data)

    (data / "mtgo_challenge_latest.json").write_text('["newer"]')
    (code / "gone.py").write_text("")
    os.utime(data / CARDS, (1, 1))
    phone.unpack(archive, str(home), "1")
    assert (code / "gone.py").exists(), "the same install is left as it is"
    assert time.time() - os.path.getmtime(data / CARDS) < 60, "a week old, it's swapped for one a phone can't open"

    note = home / "lab" / "Standard" / "insights" / "note.md"
    note.parent.mkdir(parents=True, exist_ok=True)
    note.write_text("mine")
    (data / "gone_latest.json").write_text("[]")
    phone.unpack(archive, str(home), "2")
    assert not (code / "gone.py").exists() and (code / "src" / "mtg_data" / "cli.py").exists()
    assert (data / "mtgo_challenge_latest.json").read_text() == "[]" and not (data / "gone_latest.json").exists()
    assert note.read_text() == "mine"

    (data / "deck_rules.json").write_text('{"on the phone": 1}')
    phone.unpack(archive, str(home), "3")
    assert json.loads((data / "deck_rules.json").read_text()) == {"on the phone": 1}, "a deck you've named stays named"


def test_an_install_over_the_first_version_works(tmp_path, monkeypatch):
    """It kept one format, and a bare number for a stamp."""
    archive, home = _pack(tmp_path, monkeypatch, _scrapes(tmp_path)), tmp_path / "phone"
    (home / "lab" / "Standard" / "scrapes").mkdir(parents=True)
    (home / "lab" / "stamp.txt").write_text("1")
    assert phone.unpack(archive, str(home), "2")["format"] == "Standard"
    assert (home / "lab" / "Standard" / "scrapes" / "mtgo_challenge_latest.json").exists()


def test_whatever_goes_wrong_is_said_rather_than_thrown(monkeypatch):
    monkeypatch.setitem(phone.UP, "format", "Standard")
    monkeypatch.setitem(phone.SITES, "down.example", lambda fmt: print("  fetch failed: timed out") or 1 / 0)
    said = json.loads(phone.site("down.example"))
    assert said["ok"] is False and "division by zero" in said["said"] and "timed out" in said["said"]


def _event(url):
    main = [{"qty": "60", "sideboard": "false", "card_attributes": {"card_name": "Island"}}]
    deck = {"loginid": "1", "player": "Ann", "main_deck": main}
    event = dict(name="Standard Challenge 32", publish_date="2026-12-20", decklists=[deck])
    return "window.MTGO.decklists.data = " + json.dumps(event) + ";"


def test_reading_mtgo_from_a_phone(monkeypatch):
    href = "/decklist/standard-challenge-32-2026-12-2012345678"
    monkeypatch.setitem(phone.UP, "format", "Standard")
    monkeypatch.setattr(mtgo.time, "sleep", lambda s: None)
    listing = f'<a href="{href}">x</a><a href="/decklist/modern-challenge-{time.strftime("%Y-%m")}-01">y</a>'
    monkeypatch.setattr(mtgo, "get", lambda url, **kw: _event(url) if "/decklist/" in url else listing)
    got = json.loads(phone.site("mtgo.com"))
    assert got["ok"] and "1 Standard events listed. Read Standard Challenge 32, 2026-12-20: 1 lists" in got["said"]
    monkeypatch.setattr(mtgo, "get", lambda url, **kw: "")
    assert json.loads(phone.site("mtgo.com"))["ok"] is False


def test_reading_mtgtop8_from_a_phone(monkeypatch):
    from test_duel_commander import EVENT_PAGE

    row = "<tr><td><a href=event?e=1&f=ST>Placeholder Open</a></td><td class=S12>31/10/26</td></tr>"
    deck = "60 Island\nSideboard\n15 Plains\n"
    pages = {"format?": "LAST 20 EVENTS" + row, "event?": EVENT_PAGE.replace("f=EDH", "f=ST"), "mtgo?": deck}
    monkeypatch.setitem(phone.UP, "format", "Standard")
    monkeypatch.setattr(top8, "fetch", lambda url, **kw: next(p for k, p in pages.items() if k in url))
    from mtg_data.ingest import fetch_mtgtop8_events as events

    monkeypatch.setattr(events, "fetch", top8.fetch)
    got = json.loads(phone.site("mtgtop8.com"))
    assert got["ok"] and "Read Placeholder Open, 2026-10-31: 1 decks, with 60 cards in the first" in got["said"]


# --------------------------------------------------------------------------------------------- how the pages differ


def test_every_page_gets_the_phones_layout_and_a_pc_page_doesnt():
    pages = [f for f in os.listdir(lab_server.UI) if f.endswith(".html")]
    assert {"format.html", "index.html", "notes.html", "guide.html"} <= set(pages)
    for name in pages:
        with open(os.path.join(lab_server.UI, name), "rb") as fh:
            page = fh.read()
        assert b"phone" not in page.replace(b"phone.", b"").split(b"<body>")[0], name
        got = lab_server.on_a_phone(page).decode()
        assert '<html lang="en" class="phone">' in got and got.index("phone.css") < got.index("</head>"), name
        assert got.index("ui.js") < got.index("phone.js"), f"{name}: phone.js uses ui.js"
        after = [got.index(s) for s in ("app.js", "format.js", "notes.js", "data.js") if f'src="{s}"' in got]
        assert all(got.index("phone.js") < x for x in after), f"{name}: the others find the page as phone.js leaves it"


def test_a_phone_holds_one_formats_cards_at_a_time(monkeypatch):
    monkeypatch.setattr(lab_server.lab, "FormatData", lambda fmt, **k: SimpleNamespace(fmt=fmt))
    monkeypatch.setattr(lab_server.Lab, "stamp", lambda s, fmt: 1)
    for on_phone, held in ((True, 1), (False, 2)):
        monkeypatch.setattr(lab_server, "PHONE", on_phone)
        app = lab_server.Lab()
        assert [app.format_data(f, None).fmt for f in ("Standard", "Duel Commander")] == ["Standard", "Duel Commander"]
        assert len(app.loaded) == held


# ------------------------------------------------------------------------------------------ what the tool leaves out


def test_a_phone_plays_on_one_core_and_wont_start_an_update(monkeypatch):
    monkeypatch.setattr(lab_data, "PHONE", True)
    monkeypatch.setattr(lab_data.subprocess, "Popen", lambda *a, **k: pytest.fail("it started one"))
    with pytest.raises(workspace.NotDone, match="test app"):
        lab_data.Desk().start()
    monkeypatch.undo()
    assert lab_server.CORES > 1 or os.cpu_count() == 1, "a PC still plays on all of them"
    cores = "import sys; sys.getandroidapilevel = lambda: 36; from mtg_data.sim import lab_server as s; print(s.CORES)"
    env = dict(os.environ, PYTHONPATH=os.path.join(os.path.dirname(ANDROID), "src"))
    assert subprocess.run([sys.executable, "-c", cores], capture_output=True, text=True, env=env).stdout.strip() == "1"
