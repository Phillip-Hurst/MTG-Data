"""4.3.0: the data behind the pages is looked after from the pages. Formats are added, paused and taken off from the menu, the
Update button runs refresh on this computer, and everybody watching sees the same run: this page, a terminal, the schedule.

No test here reaches a network, runs a real step or writes outside its own folder."""

import datetime as dt
import json
import os
import re
import shutil
import socket
import subprocess
import sys
import threading
import urllib.error
import urllib.request

import pytest
import setup_workspace as sw

from mtg_data.core import events, paths, store, workspace
from mtg_data.ingest import refresh, run_state
from mtg_data.sim import lab_data, lab_server

UI = lab_server.UI
NODE = shutil.which("node")


@pytest.fixture
def home(tmp_path, monkeypatch):
    """A workspace with two formats in it, and a home folder of its own."""
    repo, data = tmp_path / "checkout", tmp_path / "MTG Data"
    repo.mkdir()
    for k in ("MTG_DATA_DIR", "MTG_OUTPUT_DIR", "MTG_FORMAT", "MTG_RUN_ID", "MTG_RUN_BY", "MTG_RUN_LOG"):
        monkeypatch.delenv(k, raising=False)
    for mod in (workspace, refresh, lab_data, paths):
        monkeypatch.setattr(mod, "ROOT_DIR", str(repo))
    monkeypatch.setattr(run_state, "STOP", str(tmp_path / "home" / "refresh_stop"))
    monkeypatch.setattr(lab_data, "SETTINGS", str(tmp_path / "home" / "data_settings.json"))
    monkeypatch.setattr(lab_data, "LOGS", str(tmp_path / "home" / "logs"))
    monkeypatch.setattr(refresh, "can_browse", lambda: True)
    monkeypatch.setattr(refresh, "questions", lambda fmt, data: [])
    for fmt in ("Standard", "Duel Commander"):
        d, scrapes, notes = workspace.build_tree(str(data), fmt)
        workspace.write_manifest(str(data), {fmt: dict(root=d, scrapes=scrapes, insights=notes)}, str(repo))
    monkeypatch.chdir(repo)
    return data


def _entry(fmt):
    return workspace.formats()[fmt]


def _fill(fmt):
    """Enough on file for a format not to be new."""
    store.write(os.path.join(_entry(fmt)["scrapes"], "mtgo_challenge_latest.json"), [])
    store.write(os.path.join(_entry(fmt)["scrapes"], "archetype_refs.json"), {"archetypes": {}})


# ------------------------------------------------------------------------------------------------- the list of formats


def test_adding_a_format_makes_everything_setup_would(home):
    workspace.add("modern")
    m = _entry("Modern")
    assert os.path.isdir(os.path.join(m["scrapes"], "baselines")) and os.path.isdir(os.path.join(m["insights"], "Snapshots"))
    assert json.load(open(os.path.join(m["scrapes"], "mtg_config.json")))["format"] == "Modern"
    assert b'--format "Modern"' in open(os.path.join(m["root"], "scrape.bat"), "rb").read()
    both = [json.load(open(p)) for p in (home / workspace.NAME, home.parent / "checkout" / workspace.NAME)]
    assert both[0]["formats"] == both[1]["formats"] and list(both[0]["formats"]) == ["Standard", "Duel Commander", "Modern"]
    assert paths.resolve_data_dir("Modern", str(home.parent / "checkout")) == m["scrapes"] and "Modern" in refresh.tracked()


def test_a_format_nobody_has_results_for_isnt_added(home):
    for name in ("Oathbreaker", "", "../../somewhere"):
        with pytest.raises(workspace.NotDone, match="results to read are Standard"):
            workspace.add(name)
    with pytest.raises(workspace.NotDone, match="already"):
        workspace.add("Standard")


def test_a_new_formats_notes_go_beside_the_others(home, tmp_path):
    path = home.parent / "checkout" / workspace.NAME
    got = json.load(open(path))
    vault = tmp_path / "vault" / "MTG"
    got["formats"]["Standard"]["insights"], got["formats"]["Duel Commander"]["insights"] = str(vault), str(vault / "Duel Commander")
    path.write_text(json.dumps(got))
    workspace.add("Pauper")
    assert _entry("Pauper")["insights"] == str(vault / "Pauper")


def test_the_first_format_of_all_makes_the_workspace(tmp_path, monkeypatch):
    repo = tmp_path / "checkout"
    repo.mkdir()
    monkeypatch.setattr(workspace, "ROOT_DIR", str(repo))
    monkeypatch.setattr(paths, "ROOT_DIR", str(repo))
    monkeypatch.setattr(workspace, "find_workspace", lambda: paths._find_workspace([str(repo)]))
    monkeypatch.setattr(workspace.write_manifest, "__defaults__", (str(repo),))
    assert workspace.formats() == {}
    workspace.add("Pioneer")
    assert list(workspace.formats()) == ["Pioneer"] and _entry("Pioneer")["root"] == str(tmp_path / "MTG Data" / "Pioneer")


def test_a_paused_format_is_left_out_of_updates_and_nothing_else(home):
    workspace.change("Duel Commander", paused=True)
    assert refresh.tracked() == ["Standard"] and paths.format_configured("Duel Commander")
    workspace.change("Duel Commander", paused=False)
    assert refresh.tracked() == ["Standard", "Duel Commander"] and "paused" not in _entry("Duel Commander")


def test_a_format_taken_off_keeps_its_files_and_comes_back_as_it_was(home):
    _fill("Standard")
    before = _entry("Standard")
    workspace.change("Standard", remove=True)
    assert "Standard" not in workspace.formats() and os.path.exists(os.path.join(before["scrapes"], "mtgo_challenge_latest.json"))
    with pytest.raises(workspace.NotDone, match="only format"):
        workspace.change("Duel Commander", remove=True)
    workspace.add("Standard")
    assert _entry("Standard") == before and not workspace.load()[1]["removed"]


def test_somebody_elses_list_in_the_checkout_isnt_written_over(home, tmp_path, monkeypatch):
    """Commands look up from the folder they're in first. A workspace found there is changed, and one that says something else isn't."""
    mine = home.parent / "checkout" / workspace.NAME
    other = json.load(open(mine))
    other["formats"] = {"Vintage": other["formats"]["Standard"]}
    mine.write_text(json.dumps(other))
    monkeypatch.chdir(home)
    workspace.add("Legacy")
    assert list(json.load(open(mine))["formats"]) == ["Vintage"] and "Legacy" in json.load(open(home / workspace.NAME))["formats"]


def test_a_list_that_wont_open_isnt_taken_for_an_empty_one(home):
    path = home.parent / "checkout" / workspace.NAME
    path.write_text("{ half a fi")
    with pytest.raises(store.Unreadable):
        workspace.add("Modern")
    assert path.read_text() == "{ half a fi"


def test_setup_and_the_page_know_the_same_formats():
    from mtg_data.ingest.build_mtgtop8_baseline import FORMAT_CODES
    from mtg_data.sim import formats

    assert sw.KNOWN_FORMATS is workspace.KNOWN_FORMATS and set(FORMAT_CODES) == set(workspace.KNOWN_FORMATS)
    assert [f for f in workspace.KNOWN_FORMATS if formats.profile(f)["players"] > 2] == ["Commander"]
    assert set(workspace.CARDS_FROM) == set(workspace.KNOWN_FORMATS) - {"Standard"} and set(workspace.CARDS_TO) <= set(workspace.CARDS_FROM)


def test_commander_has_every_page_but_the_simulator(home):
    """It's four players, and its results are mtgtop8's cEDH tournaments."""
    workspace.add("Commander")
    steps = [s.cmd for s in refresh.steps("Commander", "x") if s]
    assert steps == ["fetch-cards", "build-card-pool", "fetch-mtgtop8-events", "build-mtgtop8-baseline"]
    assert not next(s for s in refresh.steps("Commander", "x") if s and s.cmd == "fetch-mtgtop8-events").soft, "it's the only source"
    app = lab_server.Lab()
    assert "Commander" not in app.format_list()
    store.write(os.path.join(_entry("Commander")["scrapes"], "mtgtop8_commander_events.json"), [])
    assert "Commander" in app.format_list()
    with pytest.raises(lab_server.lab.LabError, match="four people at once"):
        app.format_data("Commander")


def test_premoderns_era_ends_on_a_ban_and_never_on_a_set():
    from mtg_data.core import era

    now = era.resolve_era("Premodern", today=dt.datetime(2026, 12, 31))
    assert (now["start_str"], now["anchor"], now["set_name"]) == ("2026-01-18", "ban", None) and "Parallax Tide" in now["reason"]
    assert era.resolve_era("Legacy", today=dt.datetime(2026, 12, 31))["set_name"], "a new set's cards are legal there"
    before = era.resolve_era("Premodern", today=dt.datetime(2025, 6, 1))
    assert before["anchor"] == "fallback" and "new sets add nothing" in before["reason"]


# ------------------------------------------------------------------------------------------------- how a run is going


def test_a_run_tells_whoever_asks_how_far_it_is(home):
    run = run_state.Run([("Standard", "fetch-mtgo"), ("Standard", "classify-decks")], by="schedule", beat=None)
    run.begin("Standard", "fetch-mtgo")
    got = run_state.read()
    assert got["live"] and got["here"] and [s["state"] for s in got["steps"]] == ["running", "waiting"]
    run.end("Standard", "fetch-mtgo", "ok")
    run.finish(0, ["fine"])
    got = run_state.read()
    assert not got["live"] and got["code"] == 0 and got["took"] == {"Standard": {"fetch-mtgo": 1}}
    again = run_state.Run([("Standard", "fetch-mtgo")], beat=None)
    assert again.data["took"] == {"Standard": {"fetch-mtgo": 1}}, "the next run's estimate rests on this one's times"


def test_a_run_thats_gone_quiet_is_over(home, monkeypatch):
    run_state.Run([("Standard", "fetch-mtgo")], beat=None)
    now = dt.datetime.now()
    assert run_state.read(now=now + dt.timedelta(seconds=run_state.QUIET - 20))["live"]
    assert not run_state.read(now=now + dt.timedelta(seconds=run_state.QUIET + 20))["live"]
    monkeypatch.setattr(run_state.socket, "gethostname", lambda: "the other PC")  # whose file takes a while to sync here
    got = run_state.read(now=now + dt.timedelta(seconds=run_state.QUIET + 20))
    assert got["live"] and not got["here"]
    assert not run_state.read(now=now + dt.timedelta(seconds=run_state.QUIET_ELSEWHERE + 20))["live"]


def test_a_file_that_cant_be_written_never_stops_a_refresh(home, monkeypatch):
    monkeypatch.setattr(store, "write", lambda *a, **k: (_ for _ in ()).throw(PermissionError("OneDrive has it")))
    run = run_state.Run([("Standard", "fetch-mtgo")], beat=None)
    run.begin("Standard", "fetch-mtgo")
    run.end("Standard", "fetch-mtgo", "ok")
    run.finish(0)


def test_stopping_lets_the_step_its_on_finish(home):
    todo = [("Standard", s.cmd) for s in refresh.todo("Standard", "notes")]
    run, ran = run_state.Run(todo, beat=None), []

    def runner(argv, env):
        ran.append(argv[0])
        if len(ran) == 2:
            run_state.ask_to_stop(run.data["id"])
            assert run_state.read()["stopping"], "the page says so at once, not when the step ends"
        return 0

    rows = refresh.one_format("Standard", runner=runner, watch=run)
    assert len(ran) == 2 and [r[1] for r in rows[:4]] == ["ok", "ok", "skipped", "skipped"] and run_state.read()["stopping"]
    run.finish(*refresh.summary({"Standard": rows}))
    assert not os.path.exists(run_state.STOP)
    assert not run_state.Run(todo, beat=None).stopping(), "and the next run isn't stopped by the last one's"


def test_every_step_ends_up_somewhere(home):
    """The page shows a step as going until it's told otherwise, so each way out of one has to say so."""
    events.note_status(_entry("Standard")["scrapes"], "mtgo.com", True, "x", 1, gap="1 event wouldn't load")
    for codes in (lambda c: 0, lambda c: 1, lambda c: int(c == "fetch-melee"), lambda c: 2):
        run = run_state.Run([("Standard", s.cmd) for s in refresh.todo("Standard", "notes")], beat=None)
        refresh.one_format("Standard", runner=lambda argv, env, codes=codes: codes(argv[0]), watch=run)
        assert not [s for s in run.data["steps"] if s["state"] in ("waiting", "running")]


# ------------------------------------------------------------------------------------------------- refresh


def _main(monkeypatch, *argv):
    ran = []
    monkeypatch.setattr(refresh, "run", lambda a, env: ran.append((env["MTG_FORMAT"], a[0])) or 0)
    monkeypatch.setattr(refresh.one_format, "__defaults__", (False, refresh.run, False, None))
    return refresh.main(list(argv)), ran


def test_a_new_format_is_filled_before_the_usual_steps(home, monkeypatch):
    _fill("Standard")
    workspace.add("Modern")
    code, ran = _main(monkeypatch, "--format", "Modern")
    cmds = [c for _f, c in ran]
    assert code == 0 and cmds[0] == "fetch-cards"
    cmds = cmds[1:]
    assert cmds[:4] == ["build-card-pool", "build-mtgtop8-baseline", "fetch-mtgtop8-events", "fetch-mtgo-json"]
    assert cmds[4:] == [c for c in dict.fromkeys(s.cmd for s in refresh.steps("Modern", "x")) if c not in ("fetch-cards", "fetch-mtgtop8-events", *cmds[:4])] or "fetch-mtgo" in cmds[4:]
    assert len(cmds) + 1 == len(run_state.read()["steps"])
    assert not any(s.args for s in refresh.todo("Duel Commander", "x", first=True) if s.cmd == "check-dc-banlist"), "with no decks on file, --audit fails"
    _fill("Modern")
    assert "build-card-pool" not in [c for _f, c in _main(monkeypatch, "--format", "Modern")[1]]


def test_another_formats_files_are_the_ones_its_steps_read(home, tmp_path):
    """classify-decks asked every format for Standard's files, so a refresh of Pioneer always ended in "Some of it failed"
    (found by filling Pioneer from the page on 2026-12-27)."""
    d = str(tmp_path)
    assert [os.path.basename(p) for p in paths.mtgo_files(d, "Standard")] == ["mtgo_challenge_latest.json", "mtgo_5-0_latest.json", "mtgo_deck_log.csv"]
    assert [os.path.basename(p) for p in paths.mtgo_files(d, "Duel Commander")][0] == "mtgo_duel_commander_challenge_latest.json"
    store.write(paths.mtgo_files(d, "Pioneer")[0], [])
    store.write(os.path.join(d, "archetype_refs.json"), {"archetypes": {}})
    code = "from mtg_data.classify import classify_decks as c; print(c.CHALL_JSON)"
    env = paths.subprocess_env(dict(os.environ, MTG_FORMAT="Pioneer", MTG_DATA_DIR=d, MTG_OUTPUT_DIR=d))
    env["PYTHONPATH"] = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(lab_data.__file__))))
    assert subprocess.run([sys.executable, "-c", code], env=env, capture_output=True, text=True).stdout.strip() == paths.mtgo_files(d, "Pioneer")[0]


def test_a_format_with_no_paper_events_isnt_a_failure(home, monkeypatch):
    """MTGO is all there is for some. Without a browser there's nothing of melee.gg's to check, and that's fine."""
    monkeypatch.setattr(refresh, "can_browse", lambda: False)
    ran = []
    run = run_state.Run([("Standard", s.cmd) for s in refresh.todo("Standard", "notes")], beat=None)
    rows = refresh.one_format("Standard", runner=lambda argv, env: ran.append(argv[0]) or 0, watch=run)
    assert "validate-events" not in ran and "classify-decks" in ran
    assert [(s, state) for s, state, _t in rows if state != "ok"] == [("melee.gg", "look")]  # and it still says melee.gg wasn't read
    assert not [s for s in run.data["steps"] if s["state"] in ("waiting", "running")]


def test_two_refreshes_dont_run_at_once(home, monkeypatch, capsys):
    going = run_state.Run([("Standard", "fetch-mtgo")], beat=None)
    code, ran = _main(monkeypatch)
    assert code == 2 and not ran and "going already" in capsys.readouterr().out
    going.finish(0)
    assert _main(monkeypatch)[1]


def test_a_refresh_that_dies_says_its_over(home, monkeypatch):
    def broken(argv, env):
        raise OSError("no more disk")

    monkeypatch.setattr(refresh.one_format, "__defaults__", (False, broken, False, None))
    assert refresh.main(["--format", "Standard"]) == 1  # since 4.3.1 it says so, and goes on to what else there is
    got = run_state.read()
    assert got["finished"] and got["code"] == 1 and any("no more disk" in x for x in got["lines"])

    def stopped(argv, env):
        raise KeyboardInterrupt

    monkeypatch.setattr(refresh.one_format, "__defaults__", (False, stopped, False, None))
    with pytest.raises(KeyboardInterrupt):
        refresh.main(["--format", "Standard"])
    assert run_state.read()["finished"] and run_state.read()["code"] == 1


def test_everything_paused_is_said(home, monkeypatch, capsys):
    for f in ("Standard", "Duel Commander"):
        workspace.change(f, paused=True)
    assert _main(monkeypatch) == (2, []) and "paused" in capsys.readouterr().out


# ------------------------------------------------------------------------------------------------- the button


class Proc:
    """A refresh that goes on until it's told to end."""

    started = []

    def __init__(self, argv, **kw):
        self.argv, self.kw, self.over, self.code = argv, kw, threading.Event(), 0
        Proc.started.append(self)

    def poll(self):
        return self.code if self.over.is_set() else None

    def wait(self):
        self.over.wait(10)
        return self.code

    def end(self, code=0):
        self.code = code
        self.over.set()


@pytest.fixture
def desk(home, monkeypatch):
    Proc.started = []
    monkeypatch.setattr(lab_data.subprocess, "Popen", Proc)
    yield lab_data.Desk()
    for p in Proc.started:
        p.end()


def _formats(proc):
    return [b for a, b in zip(proc.argv, proc.argv[1:], strict=False) if a == "--format"]


def test_the_button_runs_refresh_on_this_computer(desk):
    desk.start()
    (p,) = Proc.started
    assert p.argv[1:5] == ["-u", "-m", "mtg_data", "refresh"] and _formats(p) == ["Standard", "Duel Commander"]
    assert p.kw["env"]["MTG_RUN_ID"] == desk.run_id and desk.going and desk.state()["run"]["live"]
    with pytest.raises(lab_data.Busy):
        desk.start()
    assert len(Proc.started) == 1


def test_a_paused_format_is_only_updated_by_name(desk):
    workspace.change("Duel Commander", paused=True)
    desk.start()
    Proc.started[0].end()
    lab_data.wait_until_quiet(desk)
    desk.start(["duel commander"])
    assert [_formats(p) for p in Proc.started] == [["Standard"], ["Duel Commander"]]


def test_a_request_cant_name_anything_but_a_format_on_the_list(desk):
    for bad in ("Modern", "--help", "Standard; calc", "../x"):
        with pytest.raises(workspace.NotDone):
            desk.start([bad])
    assert not Proc.started


def test_a_format_added_during_an_update_waits_for_it(desk):
    desk.start(["Standard"])
    desk.change({"add": "Modern"})
    assert len(Proc.started) == 1 and desk.state()["next"] == ["Modern"]
    Proc.started[0].end()
    for _ in range(200):
        if len(Proc.started) == 2:
            break
        threading.Event().wait(0.02)
    assert _formats(Proc.started[1]) == ["Modern"] and desk.state()["next"] == []


def test_an_update_that_dies_is_said_and_isnt_left_going(desk):
    desk.start(["Standard"])
    run_state.Run([("Standard", "fetch-mtgo")], run_id=desk.run_id, beat=None)
    with open(Proc.started[0].kw["stdout"].name, "w") as fh:
        fh.write("Traceback\nModuleNotFoundError: No module named 'mtg_data'\n")
    Proc.started[0].end(1)
    for _ in range(200):
        if desk.trouble:
            break
        threading.Event().wait(0.02)
    st = desk.state()
    assert "ModuleNotFoundError" in st["trouble"] and not st["run"]["live"] and st["run"]["code"] == 1


def test_another_pcs_update_is_shown_and_left_alone(desk, monkeypatch):
    run_state.Run([("Standard", "fetch-mtgo")], by="schedule", beat=None)
    monkeypatch.setattr(run_state.socket, "gethostname", lambda: "this one")
    st = desk.state()
    assert st["run"]["live"] and not st["run"]["here"] and st["run"]["host"] != "this one"
    with pytest.raises(lab_data.Busy, match="same files"):
        desk.start()
    with pytest.raises(workspace.NotDone, match="only be stopped there"):
        desk.stop()


def test_it_updates_by_itself_only_whats_over_a_day_old(desk):
    for f, hours in (("Standard", 30), ("Duel Commander", 2)):
        _fill(f)
        events.note_status(_entry(f)["scrapes"], "mtgo.com", True, "x", 1)
        st = events.load_status(_entry(f)["scrapes"])["mtgo.com"]
        ran = (dt.datetime.now() - dt.timedelta(hours=hours)).isoformat(timespec="seconds")
        events.put_status(_entry(f)["scrapes"], "mtgo.com", dict(st, ran=ran))
    st = desk.state()
    assert st["due"] == ["Standard"] and st["auto"] is False
    desk.set_auto(True)
    assert desk.state()["auto"] is True
    desk.start(by="opened", only_due=True)
    assert _formats(Proc.started[0]) == ["Standard"]


def test_the_time_left_comes_from_the_last_run(desk):
    now = dt.datetime.now()
    run = run_state.Run([("Standard", "fetch-mtgo"), ("Standard", "classify-decks"), ("Standard", "fetch-mtgo")], beat=None)
    run.data["took"] = {"Standard": {"fetch-mtgo": 100}}
    run.begin("Standard", "fetch-mtgo")
    assert desk.run(now)["left"] is None, "nobody has timed classify-decks"
    run.data["took"]["Duel Commander"] = {"classify-decks": 20}
    run.write()
    left = desk.run(now + dt.timedelta(seconds=40))["left"]
    assert 75 <= left <= 85, "60 of the first, 20 of the second, and the second go may not be needed"
    assert desk.run(now + dt.timedelta(seconds=140))["left"] == 25  # it's taking longer than last time


def test_a_step_that_says_how_far_it_has_got_is_shown_and_timed_by_that(desk, tmp_path):
    log = tmp_path / "run.log"
    log.write_text("--- Standard: fetch-melee ---\n[progress] 3/3 Reading events\n--- Standard: build-refs-from-melee ---\n"
                   "Reading 400 decklists from melee.gg, 4 at a time...\n[progress] 100/400 Reading decklists\n")  # fmt: skip
    now = dt.datetime.now()
    run = run_state.Run([("Standard", "fetch-melee"), ("Standard", "build-refs-from-melee")], log=str(log), beat=None)
    run.data["took"] = {"Standard": {"fetch-melee": 50, "build-refs-from-melee": 3000}}
    run.begin("Standard", "fetch-melee")
    run.end("Standard", "fetch-melee", "ok")
    run.begin("Standard", "build-refs-from-melee")
    got = desk.run(now + dt.timedelta(seconds=60))
    first, step = got["steps"]
    assert (step["done"], step["of"], step["doing"]) == (100, 400, "Reading decklists")
    assert "done" not in first, "only the step that's going"
    assert 170 <= got["left"] <= 190, "60 s for 100 of them: 3 minutes for the rest, not last time's 50 minutes"
    assert got["says"] == "Reading 400 decklists from melee.gg, 4 at a time...", "the bar says the rest"
    run.end("Standard", "build-refs-from-melee", "look", "exit code 2: it found something to read above")
    assert "come with the next update" in desk.run()["steps"][1]["text"], "melee.gg stopped answering, in words"


def test_a_format_being_updated_isnt_paused_or_taken_off(desk):
    run_state.Run([("Standard", "fetch-mtgo")], beat=None)
    for what in ("pause", "remove"):
        with pytest.raises(lab_data.Busy):
            desk.change({what: "Standard"})
    desk.change({"pause": "Duel Commander"})


def test_every_step_has_words_for_a_person(monkeypatch):
    steps = set()
    for browser in (True, False):
        monkeypatch.setattr(refresh, "can_browse", lambda browser=browser: browser)
        steps |= {s.cmd for f in workspace.KNOWN_FORMATS for s in refresh.todo(f, "x", first=True)}
    assert steps <= set(lab_data.WORDS), steps - set(lab_data.WORDS)
    assert lab_data._why({"state": "skipped", "text": "fetch-melee failed"}) == "It needs paper rounds, which failed."
    assert "exit code" not in lab_data._why({"state": "failed", "text": "exit code 1"})


def test_what_a_step_says_is_its_own_and_has_no_paths_in_it(tmp_path):
    log = tmp_path / "a.log"
    log.write_text("--- Standard: fetch-mtgo ---\n  2026-12-26  Standard League                    5 deck(s)\n  C:\\Users\\P\\x.json\n  https://example.invalid/a\n")
    assert lab_data._last_line({"log": str(log)}) == "2026-12-26 Standard League 5 deck(s)"
    log.write_text(log.read_text() + "--- Standard: fetch-melee ---\n")
    assert lab_data._last_line({"log": str(log)}) is None and lab_data._last_line({"log": None}) is None


# ------------------------------------------------------------------------------------------------- the page


def test_a_page_keeps_its_numbers_until_its_format_is_done(home, monkeypatch):
    app = lab_server.Lab()
    stamps = iter(range(100))
    monkeypatch.setattr(lab_server, "_stamp", lambda fmt: next(stamps))
    assert app.stamp("Standard") != app.stamp("Standard")
    run = run_state.Run([("Standard", "fetch-mtgo"), ("Duel Commander", "fetch-mtgo-json")], beat=None)
    held = app.stamp("Standard")
    run.begin("Standard", "fetch-mtgo")
    assert app.stamp("Standard") == held == app.stamp("Standard")
    run.end("Standard", "fetch-mtgo", "ok")
    assert app.stamp("Standard") != held, "Standard's done, whatever Duel Commander is doing"
    assert app.stamp("Duel Commander") == app.stamp("Duel Commander")


def test_the_server_stays_up_while_its_updating(home, monkeypatch):
    app = lab_server.Lab()
    assert app.idle(0, 180)
    monkeypatch.setattr(lab_data.subprocess, "Popen", Proc)
    app.desk.start(["Standard"])
    assert not app.idle(0, 180)
    Proc.started[-1].end()
    lab_data.wait_until_quiet(app.desk)
    assert app.idle(0, 180)


def test_everything_a_page_asks_for_at_once_can_wait_its_turn(home):
    """On Windows a full queue turns the rest away, and a page came up without the script that starts it."""
    srv, held = lab_server.Server(("127.0.0.1", 0), lab_server.handler_for(lab_server.Lab())), []
    try:
        for _ in range(30):  # nobody is picking up yet
            held.append(socket.create_connection(srv.server_address, timeout=2))
    finally:
        for s in held:
            s.close()
        srv.server_close()


@pytest.fixture
def served(home, monkeypatch):
    Proc.started = []
    monkeypatch.setattr(lab_data.subprocess, "Popen", Proc)
    app = lab_server.Lab()
    srv = lab_server.Server(("127.0.0.1", 0), lab_server.handler_for(app))
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    base = f"http://127.0.0.1:{srv.server_address[1]}"

    def call(path, body=None, **headers):
        data = None if body is None else json.dumps(body).encode()
        req = urllib.request.Request(base + path, data=data, headers={"Content-Type": "application/json", **headers})
        try:
            with urllib.request.urlopen(req, timeout=30) as fh:
                return fh.status, json.load(fh)
        except urllib.error.HTTPError as e:
            return e.code, json.load(e)

    yield call
    for p in Proc.started:
        p.end()
    srv.shutdown()


def test_the_page_updates_adds_and_says_no(served):
    code, st = served("/api/data")
    assert code == 200 and [f["name"] for f in st["formats"]] == ["Standard", "Duel Commander"] and st["available"][0]["name"] == "Modern"
    code, st = served("/api/data/formats", {"add": "Pauper"})
    assert code == 200 and st["run"]["live"] and _formats(Proc.started[0]) == ["Pauper"] and st["formats"][-1]["new"]
    assert served("/api/data/update", {})[0] == 400
    assert served("/api/data/formats", {"add": "Frontier"})[1]["error"].startswith("There's no Frontier here.")
    assert served("/api/data/formats", {})[0] == 400


def test_a_list_of_formats_that_wont_open_is_said(served, home):
    (home.parent / "checkout" / workspace.NAME).write_text("{ half a fi")
    code, got = served("/api/data")
    assert code == 500 and "can't be read" in got["error"]


def test_another_site_cant_press_the_button(served):
    """A page somebody has open can send requests to their own computer. It can't start a scrape there."""
    assert served("/api/data/update", {}, Origin="https://example.invalid")[0] == 403
    assert served("/api/data/update", {}, Host="example.invalid")[0] == 403
    assert served("/api/data/formats", {"remove": "Standard"}, **{"Content-Type": "text/plain"})[0] == 403
    assert not Proc.started and "Standard" in workspace.formats()


def test_the_strip_counts_every_list_on_the_day_it_was_played():
    from mtg_data.analyze.pool import Decklist

    def one(date, site, event):
        return Decklist("Deck", date, event, "1", "P", "u", {}, {}, site)

    class pool:
        lists = [one("2026-12-20", "mtgo", "Standard League"), one("2026-12-20", "mtgtop8", "MTGO Challenge 32"), one("2026-12-20", "melee", "Placeholder Open"),
                 one("2026-01-01", "mtgo", "Too old for it")]  # fmt: skip

    view = dict(totals=dict(lists=3, matches=9, newest="2026-12-20", newest_list=None), window=dict(since="2026-11-10", label="x"), decks=[])
    got = lab_data.days(pool, view, dt.date(2026, 12, 27))
    assert len(got["days"]) == 56 and got["days"][-1][0] == "2026-12-27" and got["days"][0][0] == "2026-11-02"
    assert [d for d in got["days"] if d[1] or d[2]] == [["2026-12-20", 2, 1, ["Placeholder Open"]]] and got["newest_paper"] == "2026-12-20"


def test_whatever_the_pages_name_is_there_and_ships():
    sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "scripts"))
    from build_plugin import repo, should_ship

    for page in ("index.html", "format.html", "notes.html"):
        text = open(os.path.join(UI, page), encoding="utf-8").read()
        named = re.findall(r'(?:src|href)="([^"#:?]+\.(?:js|css|svg|html))"', text)
        assert {"ui.js", "data.js", "data.css"} <= set(named) and all(os.path.isfile(os.path.join(UI, n)) for n in named)
    named = re.findall(r'url\("([^"]+)"\)', open(os.path.join(UI, "data.css"), encoding="utf-8").read())
    assert named and all(os.path.isfile(os.path.join(UI, n)) and should_ship((repo / os.path.relpath(os.path.join(UI, n), repo)).relative_to(repo)) for n in named)
    assert should_ship((repo / os.path.relpath(os.path.join(UI, "fonts", "LICENSE.md"), repo)).relative_to(repo)), "the font's licence goes where the font goes"


@pytest.mark.skipif(not NODE, reason="node isn't installed")
def test_the_pages_scripts_parse():
    for f in sorted(os.listdir(UI)):
        if f.endswith(".js"):
            done = subprocess.run([NODE, "--check", os.path.join(UI, f)], capture_output=True, text=True, timeout=60)
            assert done.returncode == 0, f"{f}: {done.stderr[:600]}"
