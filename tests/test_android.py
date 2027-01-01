"""The Android test app's Python: what goes in it, what it does on the phone, and what the tool leaves out there.

No test here reaches a network, builds the app or needs a phone."""

import csv
import datetime as dt
import gzip
import importlib
import io
import json
import os
import re
import subprocess
import sys
import time
import zipfile
from types import SimpleNamespace

import pytest

from mtg_data.sim import cardpool, lab_data, lab_server

ANDROID = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "android")
IN_APP = os.path.join(ANDROID, "app", "src", "main", "python")
sys.path[:0] = [ANDROID, IN_APP]

import check_release  # noqa: E402
import pack  # noqa: E402
import phone  # noqa: E402
import sign_release  # noqa: E402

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
    (d / "scrape_status.json").write_text(json.dumps({"mtgo.com": {"ran": "2026-12-27T09:21:04"}}))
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
    read = dict.fromkeys(("Standard", "Duel Commander"), "2026-12-27T09:21:04")
    assert about["formats"] == read, "when they were read"
    assert not [n for n in names if "arena/" in n and n.startswith("data/") or "__pycache__" in n]
    assert len(cards) == 601 and "Old Card" not in cards, "only this format's cards"
    assert set(cards["Card 1"][0]) == {"name", "text", "legalities"}, "the parts nothing reads are most of the file"
    assert "Standard, 601 cards, results to 2026-12-27" in capsys.readouterr().out


def test_a_pack_on_another_drive_is_said_whole(monkeypatch):
    """Windows can't put a path on C: relative to a folder on D:, and pack.py fell over saying where the app went."""

    def across(path, start=os.curdir):
        raise ValueError("path is on mount 'C:', start on mount 'D:'")

    monkeypatch.setattr(pack.os.path, "relpath", across)
    assert pack.shown(r"C:\Users\me\lab.zip") == r"C:\Users\me\lab.zip"


def test_forges_scripts_go_in_once_and_every_format_gets_them(tmp_path, monkeypatch):
    std, duel, home = _scrapes(tmp_path), _scrapes(tmp_path, folder="dc", fmt="duel"), tmp_path / "phone"
    for d in (std, duel):
        (d / "forge_cards.json.gz").write_bytes(b"scripts")
    archive = _pack(tmp_path, monkeypatch, std, Duel_Commander=duel)
    with zipfile.ZipFile(archive) as z:
        assert [n for n in z.namelist() if n.endswith("forge_cards.json.gz")] == ["data/Standard/forge_cards.json.gz"]
    about = phone.unpack(archive, str(home), "1")
    _program(tmp_path, f"""
import phone
phone._tool({about["lab"]!r}, {about["code"]!r}, {str(home)!r})
""")
    for fmt in ("Standard", "Duel Commander"):
        assert (home / "lab" / fmt / "scrapes" / "forge_cards.json.gz").read_bytes() == b"scripts"


def test_a_pack_with_hardly_any_cards_or_no_results_isnt_written(tmp_path, monkeypatch):
    with pytest.raises(SystemExit, match="something's wrong"):
        _pack(tmp_path, monkeypatch, _scrapes(tmp_path, n=3))
    with pytest.raises(SystemExit, match="no Standard results"):
        _pack(tmp_path, monkeypatch, _scrapes(tmp_path, folder="empty"), days=())
    assert not (tmp_path / "lab.zip").exists()


def _public(tmp_path, monkeypatch, made="2026-12-30", keys=None):
    """An app for anybody, packed from a folder that has results in it too."""
    d = _scrapes(tmp_path, n=0)
    keys = keys or [pack.formats.profile(f)["legality"] for f in pack.workspace.KNOWN_FORMATS]
    with gzip.open(d / CARDS, "wt") as fh:
        card = [dict(name="x", foreignData=[{}], legalities=dict.fromkeys(keys, "Legal"))]
        json.dump({"meta": {"date": made}, "data": {f"Card {i}": card for i in range(600)}}, fh)
    (d / "forge_cards.json.gz").write_bytes(b"scripts")
    monkeypatch.setattr(pack, "OUT", str(tmp_path / "lab.zip"))
    pack.main(["--public", "--cards", str(d)])
    return str(tmp_path / "lab.zip")


def test_an_app_for_anybody_has_every_formats_cards_and_no_results(tmp_path, monkeypatch, capsys):
    mine = os.path.join(pack.ROOT, "config", "a_file_of_mine.json")
    with open(mine, "w") as fh:
        fh.write("{}")
    try:
        with zipfile.ZipFile(_public(tmp_path, monkeypatch)) as z:
            names, about = z.namelist(), json.loads(z.read("pack.json"))
            cards = json.loads(gzip.decompress(z.read("cards/" + CARDS)))["data"]
            licence = z.read("cards/forge/COPYING")
    finally:
        os.remove(mine)
    assert about["formats"] == {} and {n.split("/")[0] for n in names} == {"code", "cards", "pack.json"}
    assert {"code/src/mtg_data/sim/lab_server.py", "cards/forge_cards.json.gz", "cards/forge/README.md"} <= set(names)
    assert b"GNU GENERAL PUBLIC LICENSE" in licence, "Forge's scripts go with their licence"
    assert len(cards) == 600 and len(cards["Card 1"][0]["legalities"]) >= 8 and "foreignData" not in cards["Card 1"][0]
    assert not [n for n in names if "a_file_of_mine" in n] and "a_file_of_mine.json" in capsys.readouterr().out


def test_every_app_says_where_its_from_and_has_the_licences_of_whats_in_it(tmp_path, monkeypatch):
    """The first one on GitHub had Forge's and nobody else's: not Python's, and not this tool's own."""
    monkeypatch.setattr(pack, "commit", lambda: "abc1234")
    (tmp_path / "anybody").mkdir()
    for archive in (_pack(tmp_path, monkeypatch, _scrapes(tmp_path)), _public(tmp_path / "anybody", monkeypatch)):
        with zipfile.ZipFile(archive) as z:
            page, about = z.read(pack.LICENCES_AT).decode("utf-8"), json.loads(z.read("pack.json"))
            guide = z.read("code/src/mtg_data/sim/lab_ui/guide.html").decode("utf-8")
        assert about["commit"] == "abc1234" and 'href="licences.html"' in guide
        for words in ("2026 Phillip Hurst", "GNU GENERAL PUBLIC LICENSE", "PYTHON SOFTWARE FOUNDATION", "Chaquo Ltd",
                      "Apache License", "Julian R Seward", "Anthony Green", "SIL OPEN FONT LICENSE"):  # fmt: skip
            assert words in page, words
        assert "<year>" not in page, "a licence's own angle brackets are text"


@pytest.mark.parametrize(("how", "says"), [
    ({}, None),
    (dict(about="application-debuggable"), "debug build"),
    (dict(key="ff"), "isn't signed with the key"),
    (dict(name="app.matchuplab.test"), "not app.matchuplab"),
    (dict(code=8), "Build it again"),
    (dict(last=("android-test-9", 9)), "Raise it"),
    (dict(head="def5678"), "packed from abc1234"),
    (dict(changed=True), "aren't committed"),
    (dict(files={"data/Standard/x.json": b""}), "somebody's results"),
    (dict(files={"code/a.py": b"2"}), "aren't as they are in the commit: code/a.py"),
    (dict(without="cards/forge/COPYING"), "cards/forge/COPYING isn't in it"),
])  # fmt: skip
def test_an_apk_that_isnt_fit_to_publish_is_said(how, says):
    """Test 5 was a debug build with no licences in it, and nothing in it said which commit it came from."""
    gradle = b'versionCode = 9\nversionName = "test 7"'
    files = {"code/a.py": b"1\r\n", **dict.fromkeys(check_release.WANTED, b"x"), **how.get("files", {})}
    files["pack.json"] = json.dumps(dict(formats={}, commit="abc1234")).encode()
    files.pop(how.get("without"), None)
    held = io.BytesIO()
    with zipfile.ZipFile(held, "w") as z:
        for n, b in files.items():
            z.writestr(n, b)
    name, code = how.get("name", "app.matchuplab"), how.get("code", 9)
    about = f"package: name='{name}' versionCode='{code}' versionName='test 7' x\n{how.get('about', '')}"
    mine = {"a.py": b"1\n", check_release.GRADLE: gradle}
    last = how.get("last", ("android-test-5", 5))
    ask = about, how.get("key", check_release.KEY), how.get("head", "abc1234"), how.get("changed", False)
    wrong = check_release.problems(zipfile.ZipFile(held), *ask, lambda path: mine.get(path, b""), last)
    assert (not wrong) if says is None else (len(wrong) == 1 and says in wrong[0]), wrong


def test_a_key_is_never_made_over_the_one_there_is(tmp_path, monkeypatch):
    """Nobody who has the app could update it again."""
    monkeypatch.setattr(sign_release.subprocess, "run", lambda *a, **k: pytest.fail("it ran a tool"))
    monkeypatch.setattr(sign_release, "KEY", str(tmp_path / "key.p12"))
    with pytest.raises(SystemExit, match="Make one with --new"):
        sign_release.main([str(tmp_path / "app.apk")])
    (tmp_path / "key.p12").write_bytes(b"the key")
    with pytest.raises(SystemExit, match="a key already"):
        sign_release.main(["--new"])
    with pytest.raises(SystemExit, match="Build it first"):
        sign_release.main([str(tmp_path / "app.apk")])
    assert (tmp_path / "key.p12").read_bytes() == b"the key"


@pytest.mark.skipif(os.name != "nt", reason="elsewhere Python's own prompt is used")
def test_a_password_shows_as_stars_and_both_goes_have_to_match(monkeypatch, capsys):
    import msvcrt

    keys = iter("short\r" + "longenougj\b" + "h\r" + "different\r" + "\xe0Hlongenough\r" + "longenough\r")
    monkeypatch.setattr(msvcrt, "getwch", lambda: next(keys))
    assert sign_release.chosen() == "longenough"
    said = capsys.readouterr().out
    assert "At least 8" in said and "aren't the same" in said and "**********" in said and "longenough" not in said


def test_the_checks_know_the_app_as_its_built():
    with open(os.path.join(pack.ROOT, check_release.GRADLE), encoding="utf-8") as fh:
        code, name = check_release.version(fh.read())
    assert code > 5 and name and check_release.LICENCES_IN == pack.LICENCES_AT


def test_an_app_for_anybody_isnt_packed_from_one_formats_cards(tmp_path, monkeypatch):
    with pytest.raises(SystemExit, match="hasn't got the cards of Modern"):
        _public(tmp_path, monkeypatch, keys=["standard"])
    with pytest.raises(SystemExit, match="no --format"):
        pack.main(["--public", "--format", "Standard"])


@pytest.mark.parametrize("made", ["today", "2020-01-01"])
def test_a_format_you_add_takes_its_cards_from_the_app(tmp_path, monkeypatch, made):
    """And from mtgjson.com when the app's are old, or the app's after all when that doesn't answer."""
    archive = _public(tmp_path, monkeypatch, made=str(dt.date.today()) if made == "today" else made)
    about = phone.unpack(archive, str(tmp_path / "phone"), "1")
    listed = json.loads((tmp_path / "phone" / "lab" / "mtg_workspace.json").read_text())
    assert about["formats"] == {} and listed == {"formats": {}}
    said = _program(tmp_path, f"""
import json, os, phone, sys, urllib.request
phone._tool({about["lab"]!r}, {about["code"]!r}, {str(tmp_path / "phone")!r})
from mtg_data.core import workspace
from mtg_data.ingest import fetch_cards
from mtg_data.sim import cardpool, lab_server
def down(*a, **k):
    print("asked mtgjson")
    raise OSError("down")
urllib.request.urlopen = down
print("formats", lab_server.Lab().format_list())
workspace.add("Modern")
sys.argv = ["fetch-cards", "--format", "Modern"]
print("code", fetch_cards.main())
folder = workspace.formats()["Modern"]["scrapes"]
cards = cardpool.load_atomic(folder)
scripts = os.path.exists(os.path.join(folder, "forge_cards.json.gz"))
print(len(cards), {{k for f in cards["Card 1"] for k in f["legalities"]}}, scripts)
print(os.path.relpath(folder).replace(os.sep, "/"))
""")
    assert "formats []" in said and "600 {'modern'} True" in said and "Modern/scrapes" in said
    assert ("asked mtgjson" in said, "code 1" in said) == ((False, False) if made == "today" else (True, True))


# ------------------------------------------------------------------------------------------------------- on the phone


def test_a_new_install_brings_new_results_and_leaves_what_you_told_it(tmp_path, monkeypatch):
    archive, home = _pack(tmp_path, monkeypatch, _scrapes(tmp_path)), tmp_path / "phone"
    about = phone.unpack(archive, str(home), "1")
    data, code = home / "lab" / "Standard" / "scrapes", home / "lab" / "code"
    assert about["formats"] == {"Standard": "2026-12-27T09:21:04"}
    assert json.loads((home / "lab" / "mtg_workspace.json").read_text())["formats"]["Standard"]["scrapes"] == str(data)

    (data / "mtgo_challenge_latest.json").write_text('["newer"]')
    (code / "gone.py").write_text("")
    phone.unpack(archive, str(home), "1")
    assert (code / "gone.py").exists(), "the same install is left as it is"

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


def test_the_app_never_has_a_card_file_a_week_old(tmp_path, monkeypatch):
    """The tool would swap it for the whole of MTGJSON's, which a phone can't open."""
    archive, home = _pack(tmp_path, monkeypatch, _scrapes(tmp_path)), tmp_path / "phone"
    about = phone.unpack(archive, str(home), "1")
    cards = home / "lab" / "Standard" / "scrapes" / CARDS
    os.utime(cards, (1, 1))
    _program(tmp_path, f"import phone; phone._tool({about['lab']!r}, {about['code']!r}, {str(home)!r})")
    assert time.time() - os.path.getmtime(cards) < 60


def test_an_install_over_the_first_version_works(tmp_path, monkeypatch):
    """It kept one format, and a bare number for a stamp."""
    archive, home = _pack(tmp_path, monkeypatch, _scrapes(tmp_path)), tmp_path / "phone"
    (home / "lab" / "Standard" / "scrapes").mkdir(parents=True)
    (home / "lab" / "stamp.txt").write_text("1")
    assert list(phone.unpack(archive, str(home), "2")["formats"]) == ["Standard"]
    assert (home / "lab" / "Standard" / "scrapes" / "mtgo_challenge_latest.json").exists()


def test_a_phone_thats_read_the_sites_since_keeps_its_own_results(tmp_path, monkeypatch):
    archive, home = _pack(tmp_path, monkeypatch, _scrapes(tmp_path)), tmp_path / "phone"
    phone.unpack(archive, str(home), "1")
    data = home / "lab" / "Standard" / "scrapes"
    (data / "mtgo_challenge_latest.json").write_text('["newer"]')
    (data / "scrape_status.json").write_text(json.dumps({"mtgo.com": {"ran": "2026-12-30T10:00:00"}}))
    phone.unpack(archive, str(home), "2")
    assert (data / "mtgo_challenge_latest.json").read_text() == '["newer"]'
    (data / "scrape_status.json").write_text(json.dumps({"mtgo.com": {"ran": "2026-12-20T10:00:00"}}))
    phone.unpack(archive, str(home), "3")
    assert (data / "mtgo_challenge_latest.json").read_text() == "[]", "and older ones are replaced"


def test_a_new_install_keeps_the_formats_you_added_and_took_off(tmp_path, monkeypatch):
    duel = _scrapes(tmp_path, folder="dc", fmt="duel")
    archive, home = _pack(tmp_path, monkeypatch, _scrapes(tmp_path), Duel_Commander=duel), tmp_path / "phone"
    phone.unpack(archive, str(home), "1")
    path = home / "lab" / "mtg_workspace.json"
    got = json.loads(path.read_text())
    got["removed"] = {"Duel Commander": got["formats"].pop("Duel Commander")}
    got["formats"]["Premodern"] = dict(root="r", scrapes="s", insights="i", paused=True)
    path.write_text(json.dumps(got))
    phone.unpack(archive, str(home), "2")
    after = json.loads(path.read_text())
    assert set(after["formats"]) == {"Standard", "Premodern"} and after["formats"]["Premodern"]["paused"]
    assert set(after["removed"]) == {"Duel Commander"}


def test_whatever_goes_wrong_is_said_rather_than_thrown(monkeypatch):
    @phone.answers
    def breaks(what):
        raise what

    assert json.loads(breaks(ValueError("no"))) == {"ok": False, "said": "ValueError: no"}
    assert json.loads(breaks(RuntimeError("Plain words.")))["said"] == "Plain words."
    assert json.loads(breaks(SystemExit("stopped")))["ok"] is False


# ------------------------------------------------------------------------------------------------------- an update


def _program(tmp_path, body):
    """A Python that thinks it's on a phone, with the app's folders on its path."""
    src = os.path.join(os.path.dirname(ANDROID), "src")
    code = f"import sys; sys.getandroidapilevel = lambda: 36; sys.path[:0] = [{src!r}, {IN_APP!r}]\n{body}"
    env = {k: v for k, v in os.environ.items() if not k.startswith("MTG_")}
    how = dict(capture_output=True, encoding="utf-8", errors="replace")
    done = subprocess.run([sys.executable, "-c", code], env=env, cwd=tmp_path, **how)
    assert done.returncode == 0, done.stderr[-1500:]
    return done.stdout


def test_a_step_runs_inside_the_app_as_if_it_were_a_program(tmp_path):
    """Some modules read their format as they load, so a second format has to load them again."""
    said = _program(tmp_path, """
import os
from mtg_data.core import commands
from mtg_data.analyze import matchup_matrix as mine
before = dict(os.environ)
for fmt in ("Modern", "Premodern"):
    env = dict(os.environ, MTG_FORMAT=fmt, MTG_DATA_DIR=os.getcwd(), MTG_OUTPUT_DIR=os.getcwd())
    print("code", commands.run(["era", "--format", fmt], env))
wrong = [commands.run(argv, dict(os.environ)) for argv in (["no-such-command"], ["era", "--no-such-option"])]
print("code", *wrong)
from mtg_data.analyze import matchup_matrix
print("same", matchup_matrix is mine, dict(os.environ) == before, sys.argv == ["-c"])
""")
    assert "Format: Modern" in said and "Format: Premodern" in said and said.count("code 0") == 2
    assert "code 2 2" in said and "same True True True" in said


def test_the_app_starts_an_update_in_its_other_process(tmp_path, monkeypatch):
    """lab_data asks for it as it would for a program, and phone.Away stands in for the program."""
    asked = []
    done = SimpleNamespace(poll=lambda: 0, wait=lambda: 0)
    monkeypatch.setattr(lab_data, "ELSEWHERE", lambda *given: asked.append(given) or done)
    monkeypatch.setattr(lab_data, "LOGS", str(tmp_path / "logs"))
    monkeypatch.setattr(lab_data.subprocess, "Popen", lambda *a, **k: pytest.fail("an app can't start one"))
    desk = lab_data.Desk()
    monkeypatch.setattr(desk, "_wait", lambda *a: None)
    desk._launch(["Standard", "Modern"], "page")
    ((argv, env, log),) = asked
    assert argv == ["--format", "Standard", "--format", "Modern"]
    assert env["MTG_RUN_BY"] == "page" and log.endswith(".log")


@pytest.mark.skipif(os.name == "nt", reason="Android's kind of lock, and the app only runs there")
def test_an_update_is_going_for_as_long_as_its_process_holds_the_lock(tmp_path):
    lock = tmp_path / phone.LOCK
    code = f"import fcntl, sys; f = open({str(lock)!r}, 'a'); fcntl.flock(f, fcntl.LOCK_EX); print('held', flush=True)"
    code += "; sys.stdin.read()"
    away = phone.Away(str(lock))
    assert away.poll() is None, "it has a minute to get going"
    proc = subprocess.Popen([sys.executable, "-c", code], stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True)
    assert proc.stdout.readline().strip() == "held" and away.poll() is None
    proc.kill()
    proc.wait()
    assert away.poll() == 0, "however it ended, it isn't going any more"
    late = phone.Away(str(lock))
    late.asked -= phone.SLOW + 1
    assert late.poll() == 1, "it never started"


def test_the_card_file_is_read_a_card_at_a_time(tmp_path):
    from mtg_data.ingest import fetch_cards

    cards = {f"Card {i} \\ \"é\"": _card() for i in range(700)} | {"Old Card": _card("vintage")}
    whole = {"meta": {"date": "2026-12-30"}, "data": cards}
    text = json.dumps(whole)
    for size in (7, 1000, 10**6):
        rows = fetch_cards.entries(io.StringIO(text), size)
        assert next(rows) == whole["meta"] and dict(rows) == whole["data"], size
    path = str(tmp_path / CARDS)
    assert fetch_cards.write(io.StringIO(text), path, "standard") == 700 and fetch_cards.dated(path) == "2026-12-30"
    had = open(path, "rb").read()
    for wrong in (text[:-5000], json.dumps({"meta": {}, "data": {}}), "<html>busy</html>"):
        with pytest.raises(ValueError):
            fetch_cards.write(io.StringIO(wrong), path, "standard")
    assert open(path, "rb").read() == had and os.listdir(tmp_path) == [CARDS], "half a file never replaces a whole one"


def test_a_pc_keeps_every_card_and_shares_one_download(tmp_path, monkeypatch, capsys):
    """MTGJSON's 53 MB file sat in each format's folder, and each one was fetched again every week."""
    import urllib.request

    from mtg_data.core import workspace
    from mtg_data.ingest import fetch_cards

    where = {f: tmp_path / f for f in ("Standard", "Modern", "Legacy")}
    for d in where.values():
        d.mkdir()
    monkeypatch.setattr(workspace, "formats", lambda: {f: {"scrapes": str(d)} for f, d in where.items()})
    monkeypatch.setattr(fetch_cards, "resolve_data_dir", lambda f: str(where[f]))
    made, asked = dt.date.today().isoformat(), []
    cards = {f"Card {i}": _card() for i in range(700)} | {"Old Card": _card("vintage")}
    whole = gzip.compress(json.dumps({"meta": {"date": made}, "data": cards}).encode())

    def site(req, timeout):
        asked.append(req.full_url)
        return io.BytesIO(whole)

    def run(fmt, *more):
        monkeypatch.setattr(sys, "argv", ["mtg", "--format", fmt, *more])
        return fetch_cards.main(), capsys.readouterr().out

    def held(fmt):
        with gzip.open(where[fmt] / CARDS, "rt", encoding="utf-8") as fh:
            return json.load(fh)["data"]

    monkeypatch.setattr(urllib.request, "urlopen", site)
    assert run("Standard")[0] == 0
    assert asked == ["https://mtgjson.com/api/v5/AtomicCards.json.gz"]
    kept = held("Standard")
    assert len(kept) == 701
    assert kept["Old Card"][0]["legalities"] == {"vintage": "Legal"}, "so a list is told it isn't legal"
    assert set(kept["Card 1"][0]) == {"name", "text", "legalities"}
    assert "copied" in run("Modern")[1] and held("Modern") == kept and len(asked) == 1

    monkeypatch.setattr(fetch_cards, "WHOLE", len(whole) - 1)  # cardpool put the whole file in this one's folder
    (where["Legacy"] / CARDS).write_bytes(whole)
    assert "copied" in run("Legacy")[1] and held("Legacy") == kept
    for d in where.values():
        (d / CARDS).unlink(missing_ok=True)
    (where["Legacy"] / CARDS).write_bytes(whole)
    assert "cut down" in run("Legacy")[1] and held("Legacy") == kept and len(asked) == 1
    assert os.listdir(where["Legacy"]) == [CARDS]

    old = "2026-01-05"
    with gzip.open(where["Legacy"] / CARDS, "wt") as fh:
        json.dump({"meta": {"date": old}, "data": cards}, fh)
    os.utime(where["Legacy"] / CARDS, (1, 1))
    monkeypatch.setattr(urllib.request, "urlopen", lambda *a, **k: (_ for _ in ()).throw(OSError("no answer")))
    assert run("Legacy")[0] == 1
    assert os.path.getmtime(where["Legacy"] / CARDS) == 1, "an old file doesn't pass for a new one"


def test_the_card_file_is_only_fetched_when_something_has_changed(tmp_path, monkeypatch):
    from mtg_data.ingest import fetch_cards

    path = str(tmp_path / CARDS)
    day = dt.date(2026, 12, 31)
    assert fetch_cards.KEEP_DAYS < cardpool.MAX_AGE_DAYS, "before cardpool goes for the whole file"
    monkeypatch.setattr(fetch_cards, "KEEP_DAYS", 30)  # as on a phone
    assert "none on file" in fetch_cards.wanted(path, "Standard", day)
    for made, fmt, why in (("2026-12-10", "Standard", ""), ("2026-11-01", "Standard", "it's from 2026-11-01"),
                           ("2026-12-10", "Commander", "the format changed on 2026-12-14")):  # fmt: skip
        with gzip.open(path, "wt") as fh:
            json.dump({"meta": {"date": made}, "data": {}}, fh)
        assert fetch_cards.wanted(path, fmt, day) == why


# ------------------------------------------------------------------------------------------------------- melee.gg


class Glass:
    """The window an update reads melee.gg through, as one Chromium page (glass.js) in place of the phone's."""

    def __init__(self, site):
        from test_pages import _playwright

        self.revealed, self.told = [], []
        node, playwright = _playwright()
        script = os.path.join(ANDROID, "app", "src", "main", "assets", "page.js")
        argv = [node or "node", os.path.join(os.path.dirname(__file__), "glass.js"), playwright, script, str(site)]
        pipe = subprocess.PIPE
        self.program = subprocess.Popen(argv, stdin=pipe, stdout=pipe, stderr=pipe, text=True, encoding="utf-8")
        said = self.program.stdout.readline()
        if "ready" not in said:
            why = said or self.program.stderr.read()
            assert not os.environ.get("CI"), why
            pytest.skip(f"no browser: {why[-200:]}")

    def _ask(self, what, arg=None):
        self.program.stdin.write(json.dumps(dict(what=what, arg=arg)) + "\n")
        self.program.stdin.flush()
        got = json.loads(self.program.stdout.readline())
        assert "wrong" not in got, got
        return got["got"]

    open = lambda self: self._ask("open")  # noqa: E731
    go = lambda self, url: self._ask("go", url)  # noqa: E731
    js = lambda self, code: self._ask("js", code)  # noqa: E731
    state = lambda self: self._ask("state")  # noqa: E731
    say = lambda self, text: None  # noqa: E731
    close = lambda self: None  # noqa: E731
    reveal = lambda self, on: self.revealed.append(on)  # noqa: E731
    progress = lambda self, done, total, what: self.told.append((done, total, what))  # noqa: E731
    revealed, told = [], []  # what the window was asked to show: every Glass has its own, see __init__


EVENT = """<title>Placeholder Open | Melee</title><body>12/20/2026 10:00 AM | 60 Enrolled Players
<button id="necessaryOnlyButton" onclick="this.remove()">Necessary cookies only</button>
<button onclick="round(11)">Round 1</button> <button onclick="round(12)"><span>Round 2</span></button>
<button>Round 10 notes</button>
<script>function round(id) {
  const x = new XMLHttpRequest(), page = "draw=1&start=0&length=25";
  x.open("POST", "/Standing/GetRoundStandings"); x.send(page + "&roundId=" + id);
  fetch("/Match/GetRoundMatches/" + id, { method: "POST", body: page });
}</script>"""


def _seat(name):
    deck = {"DecklistName": "Red Deck", "DecklistId": f"id-{name}"}
    return {"Team": {"Players": [{"DisplayName": name}]}, "Decklists": [deck]}


def _record(n, name):
    return f"""<div class="decklist-record"><span class="decklist-record-quantity">{n}</span>
      <a class="decklist-record-name">{name}</a></div>"""


LIST = "".join(
    f"""<div class="decklist-category"><div class="decklist-category-title">{title}</div>{_record(n, name)}</div>"""
    for title, n, name in (("Land (60)", 60, "Island"), ("Sideboard (15)", 15, "Negate"))
)


def _site(tmp_path, n=30):
    """An event with two rounds of n matches, as melee.gg's own page asks for them."""
    pages = {"/Tournament/View/7": EVENT, "/Decklist/View/id-A0": LIST}
    for r, rid in ((1, 11), (2, 12)):
        name = f"Round {r}"
        pages[f"/Match/GetRoundMatches/{rid}"] = [
            {
                "Competitors": [_seat(f"A{i}"), _seat(f"B{i}")],
                "ResultString": f"A{i} won 2-0-0",
                "TableNumber": i,
                "RoundName": name,
            }
            for i in range(n)
        ]
        pages[f"/Standing/GetRoundStandings#{rid}"] = [
            {**_seat(f"A{i}"), "Rank": i, "Points": 3, "Round": name, "RoundId": rid} for i in range(n)
        ]
    path = tmp_path / "site.json"
    path.write_text(json.dumps(pages))
    return path


def test_the_pcs_scraper_reads_melee_through_the_phones_window(tmp_path, monkeypatch):
    import window

    for name in ("playwright", "playwright.sync_api", "mtg_data.ingest.melee_scraper"):
        monkeypatch.delitem(sys.modules, name, raising=False)
    for k in ("MTG_DATA_DIR", "MTG_OUTPUT_DIR"):
        monkeypatch.setenv(k, str(tmp_path))
    glass = Glass(_site(tmp_path))
    try:
        window.install(glass)
        monkeypatch.setattr(window.time, "sleep", lambda s, wait=time.sleep: wait(min(s, 0.1)))
        monkeypatch.setattr(sys, "argv", ["melee-scraper", "7"])
        importlib.import_module("mtg_data.ingest.melee_scraper").main()
        from mtg_data.classify import build_refs_from_melee as lists

        page, cache = window.Page(), {}
        asked = {f"https://melee.gg/Decklist/View/{d}": dict(archetype="Red Deck", player=d, tournament="7")
                 for d in ("id-A0", "gone", "id-A0?again")}  # fmt: skip
        monkeypatch.setattr(lists, "save_cache", lambda cache: None)
        assert lists.scrape_new_urls(asked, cache, page) == (2, 1, 0), "in a real browser, from inside the page"
        got = cache["https://melee.gg/Decklist/View/id-A0"]
        assert (got["mainboard"], got["sideboard"]) == ({"Island": 60}, {"Negate": 15})
        assert cache["https://melee.gg/Decklist/View/gone"]["gone"]
        assert glass.told == [(0, 1, "Reading events"), (1, 1, "Reading events"), (0, 3, "Reading decklists"),
                              (3, 3, "Reading decklists")], "the window's bar: events, then decklists"
        assert glass.revealed == [], "the page stays behind the bar: nobody needed to answer it"
    finally:
        glass.program.kill()
        for name in ("playwright", "playwright.sync_api", "mtg_data.ingest.melee_scraper"):
            sys.modules.pop(name, None)
    rows, table = [
        list(csv.DictReader(open(tmp_path / f"melee_standard_7_{what}.csv", encoding="utf-8")))
        for what in ("pairings", "standings")
    ]
    assert len(rows) == 60 and {r["round"] for r in rows} == {"Round 1", "Round 2"}
    assert (rows[0]["tournament_name"], rows[0]["winner"]) == ("Placeholder Open", "A0")
    assert rows[0]["player2_deck_url"].endswith("/Decklist/View/id-B0")
    assert len(table) == 60, "both rounds, a page of 25 at a time"
    from mtg_data.core import events

    assert events.load(str(tmp_path), "Standard")["7"]["date"] == "2026-12-20"


def test_closing_the_window_ends_the_reading_and_not_the_update(monkeypatch):
    import window

    class Shut:
        open = state = staticmethod(lambda: json.dumps(dict(closed="Its window was closed")))
        close = staticmethod(lambda: None)

    monkeypatch.setattr(window, "glass", Shut)
    with pytest.raises(SystemExit, match="Its window was closed"), window.sync_playwright() as pw:
        pw.chromium.launch(channel="chrome", headless=False)
    with pytest.raises(window.Error, match="its own name"):
        window.Browser().new_context(user_agent="Somebody else's browser")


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


def test_a_phone_never_loads_cards_that_havent_come(tmp_path, monkeypatch):
    """The loader would fetch the whole of MTGJSON's file, and Android would close the app."""
    monkeypatch.setattr(lab_server, "resolve_data_dir", lambda fmt: str(tmp_path))
    monkeypatch.setattr(lab_server.lab, "FormatData", lambda fmt, **k: pytest.fail("it loaded them"))
    monkeypatch.setattr(lab_server, "PHONE", True)
    with pytest.raises(lab_server.lab.LabError, match="update Modern and try again"):
        lab_server.Lab().format_data("Modern")


def test_a_phone_holds_one_formats_cards_at_a_time(tmp_path, monkeypatch):
    (tmp_path / CARDS).write_text("")
    monkeypatch.setattr(lab_server, "resolve_data_dir", lambda fmt: str(tmp_path))
    monkeypatch.setattr(lab_server.lab, "FormatData", lambda fmt, **k: SimpleNamespace(fmt=fmt))
    monkeypatch.setattr(lab_server.Lab, "stamp", lambda s, fmt: 1)
    for on_phone, held in ((True, 1), (False, 2)):
        monkeypatch.setattr(lab_server, "PHONE", on_phone)
        app = lab_server.Lab()
        assert [app.format_data(f, None).fmt for f in ("Standard", "Duel Commander")] == ["Standard", "Duel Commander"]
        assert len(app.loaded) == held


# ------------------------------------------------------------------------------------------ what the tool leaves out


def test_a_phone_plays_on_the_processes_the_app_has_for_games(tmp_path):
    assert lab_server.CORES > 1 or os.cpu_count() == 1, "a PC still plays on all of them"
    cores = int(_program(tmp_path, "from mtg_data.sim import lab_server as s; print(s.CORES)").strip())
    app = os.path.join(ANDROID, "app", "src", "main")
    with open(os.path.join(app, "AndroidManifest.xml"), encoding="utf-8") as fh:
        manifest = fh.read()
    with open(os.path.join(app, "java", "app", "matchuplab", "SimService.kt"), encoding="utf-8") as fh:
        service = fh.read()
    processes = set(re.findall(r'android:process=":(sim\d)"', manifest))
    helpers = re.findall(r"SimHelper\d::class", service)
    assert len(processes) == len(helpers) + 1 == 3, "one process for SimService and one for each helper it binds"
    assert cores == min(3, os.cpu_count()), "the server asks for as many as there are"


def _fake_java(monkeypatch, calls):
    """Chaquopy's java module, as much of it as phone.py touches."""
    app = object()
    platform = SimpleNamespace(getApplication=lambda: app)
    classes = {
        "com.chaquo.python.Python": SimpleNamespace(getPlatform=lambda: platform),
        "app.matchuplab.SimService": SimpleNamespace(start=lambda *a: calls.append(a)),
    }
    monkeypatch.setitem(sys.modules, "java", SimpleNamespace(jclass=classes.__getitem__))
    return app


def test_the_server_asks_the_app_for_its_processes_for_games(monkeypatch, tmp_path):
    calls = []
    app = _fake_java(monkeypatch, calls)
    phone._play(str(tmp_path), "/x/games/ask.json", 3)
    ((to, told, workers),) = calls
    assert to is app and workers == 3
    assert json.loads(told) == {"ask": "/x/games/ask.json", "home": str(tmp_path), "lab": str(tmp_path / "lab")}


@pytest.mark.skipif(os.name == "nt", reason="Android's kind of lock, and only the app plays away")
def test_each_process_for_games_plays_its_share_and_says_how_far_the_run_has_got(tmp_path, monkeypatch):
    import test_matchup_lab as t

    from mtg_data.sim import matchup_lab as lab

    fd = t._fd()
    deck = fd.deck(t.DECK)
    state = fd.state(deck, fd.variants(deck), ["Bears"])
    home = tmp_path / "home"
    (home / "lab").mkdir(parents=True)
    (home / "lab" / "code").symlink_to(os.path.dirname(ANDROID))
    away = lab.Away(str(home / phone.GAMES), None)
    os.makedirs(folder := str(tmp_path / "chunks"))
    ask = away._ask(state, folder, [("as is", "Bears", s, 5) for s in (0, 5)], 1, 10, 20)
    monkeypatch.setenv("HOME", os.environ.get("HOME", str(tmp_path)))  # the process is the tool's after this
    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr(sys, "path", list(sys.path))
    said = []
    told = dict(ask=ask, home=str(home), lab=str(home / "lab"))
    got = json.loads(phone.simulate(json.dumps(told), 1, SimpleNamespace(say=said.append)))
    assert got["ok"] and (got["played"], got["left"]) == (10, 0), "left 0: the notification says the games are done"
    assert said == ["15 of 20 games", "20 of 20 games"], "the notification, after each chunk"
    with open(home / phone.GAMES / "worker1.json") as fh:
        assert json.load(fh)["played"] == 10, "kept for Send a report"
    monkeypatch.setitem(phone.UP, "home", str(home))
    assert "  games 1: 10 played in 0 min" in "\n".join(phone._games())
    assert len(os.listdir(folder)) == 2
    again = json.loads(phone.simulate(json.dumps(told), 2))
    assert again["ok"] and again["played"] == 0, "every chunk is on disk: nothing to play"
    lost = json.loads(phone.simulate(json.dumps(dict(told, ask=str(tmp_path / "none.json"))), 1))
    assert lost["ok"] is False and "none.json" in lost["said"], "said, not thrown"


def test_a_phone_fetches_its_own_cards_before_anything_that_reads_them(tmp_path):
    said = _program(tmp_path, """
from mtg_data.ingest import refresh
for fmt in ("Standard", "Premodern", "Commander", "Duel Commander"):
    for first in (False, True):
        print(fmt, first, *[s.cmd for s in refresh.todo(fmt, "x", first)])
""")
    for line in said.strip().splitlines():
        steps = line.replace("Duel Commander", "Duel").split()[2:]
        assert steps.count("fetch-cards") == 1 and steps[0] == "fetch-cards", line
        assert steps.count("fetch-mtgo") <= 1, "a second go would come straight after the first"
        if "fetch-melee" in steps:  # its window needs the app on screen, so it comes while somebody's there
            at = steps.index("fetch-melee")
            assert steps[at + 1] == "build-refs-from-melee"
            assert not [s for s in steps[:at] if s.startswith("fetch-mtgo")], line
        assert ("fetch-melee" in steps) == (line.split()[0] in ("Standard", "Premodern")), "it has a browser of its own"
