"""4.3.1: a night when something's down. Each source has somewhere else to go, a step or a format that breaks takes nothing else
with it, and what a fallback writes is as good to read as what it stands in for."""

import csv
import datetime as dt
import json
import os
import subprocess
import sys
import types
import urllib.error

import pytest

from mtg_data.core import events, paths, store
from mtg_data.ingest import build_card_pool, build_mtgtop8_baseline, fetch_mtgo, refresh, run_state
from mtg_data.ingest import fetch_mtgo_json as mj
from mtg_data.quality import archive_era, status

FMT = "Standard"
ONLINE = refresh.online  # conftest answers for it everywhere else
DAY = dt.date.today() - dt.timedelta(days=1)


@pytest.fixture
def place(tmp_path, monkeypatch):
    for k in ("MTG_DATA_DIR", "MTG_OUTPUT_DIR", "MTG_FORMAT", "MTG_RUN_BY"):
        monkeypatch.delenv(k, raising=False)
    meta = {f: dict(root=str(tmp_path / f), scrapes=str(tmp_path / f / "s"), insights=str(tmp_path / f / "n")) for f in (FMT, "Modern")}
    for m in meta.values():
        os.makedirs(m["scrapes"])
        os.makedirs(m["insights"])
        store.write(os.path.join(m["scrapes"], "archetype_refs.json"), {})
        store.write(os.path.join(m["scrapes"], "mtgtop8_x_events.json"), [])  # so neither is a first fill
    (tmp_path / "mtg_workspace.json").write_text(json.dumps(dict(formats=meta)))
    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr(run_state, "path", lambda: str(tmp_path / "run.json"))
    monkeypatch.setattr(run_state, "STOP", str(tmp_path / "stop"))
    monkeypatch.setattr(refresh, "can_browse", lambda: True)
    monkeypatch.setattr(refresh, "questions", lambda fmt, data: [])
    return {f: m["scrapes"] for f, m in meta.items()}


def _runner(monkeypatch, fails=lambda cmd, n, fmt: 0):
    ran = []

    def go(argv, env):
        ran.append((env["MTG_FORMAT"], argv[0]))
        return fails(argv[0], ran.count(ran[-1]), env["MTG_FORMAT"])

    monkeypatch.setattr(refresh.one_format, "__defaults__", (False, go, False, None))
    return ran


# ------------------------------------------------------------------------------------------------- refresh


def test_a_source_thats_down_leaves_the_rest_working_from_whats_on_file(place, monkeypatch):
    data = place[FMT]
    store.write(paths.mtgo_files(data, FMT)[0], [])
    open(os.path.join(data, "melee_standard_1_pairings.csv"), "w").close()
    down = lambda cmd, n, fmt: int(cmd in ("fetch-mtgo", "fetch-melee"))
    ran = _runner(monkeypatch, down)
    got = {s: (state, text) for s, state, text in refresh.one_format(FMT)}
    assert ("Standard", "validate-events") in ran, "a ban changes which events count, whether or not melee.gg answers"
    assert got["classify-decks"][0] == got["build-refs-from-melee"][0] == "ok"
    assert got["fetch-melee"][0] == "failed" and "on file" in got["fetch-melee"][1], "nobody knows how old it is"
    for source in ("mtgo.com", "melee.gg"):
        events.note_status(data, source, True, "x")
    got = {s: (state, text) for s, state, text in refresh.one_format(FMT)}
    assert got["fetch-melee"][0] == got["fetch-mtgo"][0] == "look", "it was read today, so the numbers stand"
    old = events.load_status(data)
    old["melee.gg"]["last_ok"] = (dt.datetime.now() - dt.timedelta(days=refresh.STANDS, hours=1)).isoformat()
    store.write(events.status_path(data), old)
    got = {s: state for s, state, _t in refresh.one_format(FMT)}
    assert got["fetch-melee"] == "failed" and got["fetch-mtgo"] == "look", "a month of this went unnoticed in 2026"


def test_events_fetch_melee_judged_itself_arent_judged_again(place, monkeypatch):
    data = place[FMT]
    open(os.path.join(data, "melee_standard_1_pairings.csv"), "w").close()

    def down(cmd, n, fmt):
        if cmd == "fetch-melee":
            store.write(os.path.join(data, "event_quarantine_standard.json"), {})
        return int(cmd == "fetch-melee")

    ran = _runner(monkeypatch, down)
    assert dict((s, state) for s, state, _t in refresh.one_format(FMT))["build-refs-from-melee"] == "ok"
    assert ("Standard", "validate-events") not in ran


@pytest.mark.parametrize("error", [ValueError("bad date"), store.Unreadable("x.json exists and can't be read")])
def test_one_format_that_breaks_doesnt_take_the_others_or_the_note_with_it(place, monkeypatch, error):
    ran = _runner(monkeypatch)
    broken = lambda fmt, data: (_ for _ in ()).throw(error) if fmt == FMT else []
    monkeypatch.setattr(refresh, "questions", broken)
    assert refresh.main([]) == 1 and {f for f, _c in ran} == {FMT, "Modern"}
    note = open(os.path.join(os.path.dirname(place[FMT]), "n", refresh.NOTE), encoding="utf-8").read()
    assert str(error) in note and "Modern: 8 step(s) worked." in note
    monkeypatch.setattr(refresh, "todo", lambda f, *a, **k: [] if f == "Modern" else [types.SimpleNamespace(cmd="x")])
    assert refresh.main([]) == 1 and run_state.read()["finished"], "and the same for a break nobody foresaw"


def test_a_scheduled_run_goes_back_to_what_failed_and_only_that(place, monkeypatch):
    monkeypatch.setenv("MTG_RUN_BY", "schedule")
    monkeypatch.setattr(refresh, "LATE_WAIT", 0)
    ran = _runner(monkeypatch, lambda cmd, n, fmt: int(cmd == "fetch-melee" and fmt == FMT and n == 1))
    assert refresh.main([]) == 0
    assert ran.count((FMT, "fetch-melee")) == ran.count((FMT, "build-refs-from-melee")) + 1 == 2
    assert ran.count((FMT, "update-archetypes")) == 2 and ran.count((FMT, "fetch-named-lists")) == 1 == ran.count(("Modern", "fetch-melee"))
    assert not [s for s in run_state.read()["steps"] if s["state"] in ("waiting", "running")]
    monkeypatch.delenv("MTG_RUN_BY")
    ran = _runner(monkeypatch, lambda cmd, n, fmt: int(cmd == "fetch-melee"))
    assert refresh.main([]) == 1 and ran.count((FMT, "fetch-melee")) == 1, "somebody's watching this one"


def test_with_no_connection_nothing_is_asked_for_and_the_note_says_so(place, monkeypatch):
    ran, asked = _runner(monkeypatch), []
    monkeypatch.setattr(refresh, "online", lambda tries, **k: asked.append(tries))
    monkeypatch.setenv("MTG_RUN_BY", "schedule")
    assert refresh.main([]) == 1 and not ran and asked == [30]
    assert "there was none" in open(os.path.join(os.path.dirname(place[FMT]), "n", refresh.NOTE), encoding="utf-8").read()


def test_a_connection_is_waited_for_and_an_error_page_is_one(monkeypatch):
    waits, asked = [], []

    def answer(req, timeout):
        asked.append(req.full_url)
        raise OSError("no route") if len(asked) <= 2 * len(refresh.PROBES) else urllib.error.HTTPError(req.full_url, 403, "no", {}, None)

    monkeypatch.setattr(refresh.urllib.request, "urlopen", answer)
    assert ONLINE(tries=5, wait=60, pause=waits.append) and waits == [60, 60]
    asked.clear()
    assert not ONLINE(tries=2, wait=1, pause=waits.append)


def test_a_step_that_hangs_is_stopped(monkeypatch):
    def hang(argv, **kw):
        raise subprocess.TimeoutExpired(argv, kw["timeout"])

    monkeypatch.setattr(refresh.subprocess, "run", hang)
    assert refresh.run(["classify-decks"], {}) == 124


# ------------------------------------------------------------------------------------------------- MTGGoldfish for mtgo.com

LIST = "\n".join(f"4 Card {i}" for i in range(15)) + "\n\n3 Negate\n12 Side Card\n"


class El:
    def __init__(s, text="", href=None, kids=()):
        s.text, s.href, s.kids = text, href, kids

    def inner_text(s):
        return s.text

    def get_attribute(s, _name):
        return s.href

    def query_selector_all(s, _sel):
        return s.kids

    def query_selector(s, sel):
        want = sel.split("'")[1]
        return s if s.href and want in s.href else None


class Goldfish:
    """Its pages as the scraper asks for them. bad: deck ids whose download doesn't come."""

    def __init__(s, bad=()):
        s.at, s.bad = "", bad
        s.context = types.SimpleNamespace(request=types.SimpleNamespace(get=s._get))

    def _get(s, url, timeout):
        ok = url.rsplit("/", 1)[1] not in s.bad
        return types.SimpleNamespace(ok=ok, text=lambda: LIST if ok else "")

    def goto(s, url, **_k):
        s.at = url

    def wait_for_selector(s, *_a, **_k): ...

    def query_selector_all(s, _sel):
        if "tournament_searches" in s.at:
            name = "Standard League" if "league" in s.at else "Standard Challenge 32"
            return [El(kids=[El(name, "/tournament/" + name[-2:]), El(f"{DAY:%b %d, %Y}")]), El(kids=[El("Older", "/tournament/9"), El("Jan 01, 2020")])]
        return [El(kids=[El(f"{n}st"), El("Izzet Mission", f"/deck/{n}"), El(f"Player{n}")]) for n in (1, 2)]


@pytest.fixture
def goldfish(tmp_path, monkeypatch):
    """Run fetch-mtgo with mtgo.com down both ways. Returns run(page)."""
    monkeypatch.setenv("MTG_DATA_DIR", str(tmp_path))
    monkeypatch.setenv("MTG_OUTPUT_DIR", str(tmp_path))
    monkeypatch.setattr(mj, "main", lambda: 1)
    monkeypatch.setattr(fetch_mtgo.time, "sleep", lambda s: None)

    def no_answer(*a):
        raise RuntimeError("net::ERR_CONNECTION_REFUSED")

    monkeypatch.setattr(fetch_mtgo, "fetch_mtgo_site_events", no_answer)

    def run(page):
        page.add_init_script = lambda s: None
        ctx = types.SimpleNamespace(new_page=lambda: page, close=lambda: None)
        browser = types.SimpleNamespace(new_context=lambda **k: ctx, close=lambda: None)
        import contextlib

        monkeypatch.setattr(fetch_mtgo, "sync_playwright", lambda: contextlib.nullcontext(None))
        monkeypatch.setattr(fetch_mtgo, "launch_browser", lambda *a, **k: browser)
        monkeypatch.setattr(sys, "argv", ["fetch-mtgo", "--format", FMT, "--since", f"{DAY - dt.timedelta(days=60)}"])
        fetch_mtgo.main()
        return [json.load(open(p)) for p in paths.mtgo_files(str(tmp_path), FMT)[:2]]

    return run


def _event(date, n, players, **more):
    decks = [dict(place="1", deck="Unknown", player=p, wins=5, losses=1, url=f"u{n}{p}", mainboard={"Opt": 60}, sideboard={}) for p in players]
    return dict(name="Standard Challenge 32", url=f"https://www.mtgo.com/decklist/standard-challenge-32-{date}{n}", date=str(date),
                event_type="challenge", players=len(players), bracket=[], decks=decks, **more)  # fmt: skip


def test_goldfish_stands_in_for_mtgo_with_cards_dates_and_nothing_lost(goldfish, tmp_path):
    early = _event(DAY - dt.timedelta(days=55), 1, ["Old"])
    path, _leagues, log = paths.mtgo_files(str(tmp_path), FMT)
    mj.merge(path, [early])
    mj.append_log(log, [early])
    challenges, leagues = goldfish(Goldfish(bad=("2",)))
    assert [e["date"] for e in challenges] == [str(DAY), early["date"]], "until 4.3.1 anything over 45 days old was thrown away here"
    (deck,) = challenges[0]["decks"]
    assert deck["place"] == "1" and sum(deck["mainboard"].values()) == 60 and deck["sideboard"]["Negate"] == 3
    assert [e["event_type"] for e in leagues] == ["5-0"]
    rows = list(csv.DictReader(open(log, encoding="utf-8")))
    assert rows[0]["wins"] == "5" and all(r["url"] and None not in r for r in rows)
    said = events.load_status(str(tmp_path))["mtgo.com"]
    assert said["ok"] and "MTGGoldfish" in said["gap"], "so refresh asks mtgo.com again"
    assert status.one_format(FMT, str(tmp_path))


def test_goldfish_with_no_cards_is_no_answer(goldfish, tmp_path):
    with pytest.raises(SystemExit) as stop:
        goldfish(Goldfish(bad=("1", "2")))
    assert stop.value.code == 1 and not events.load_status(str(tmp_path))["mtgo.com"]["ok"]


def test_mtgos_own_copy_takes_the_stand_ins_place():
    who = ["a", "b", "c", "d"]
    copy = dict(_event(DAY, 1, who[:3]), url="https://www.mtggoldfish.com/tournament/1", source=mj.STAND_IN)
    real, other = _event(DAY, 2, who), _event(DAY, 3, ["x", "y", "z"])
    assert mj.one_each([copy, other]) == [copy, other] and mj.one_each([copy, other, real]) == [other, real]
    assert mj.one_each([copy, dict(real, date=str(DAY - dt.timedelta(days=5)))])[0] is copy


def test_what_the_old_fallback_left_behind_is_put_right(tmp_path):
    """A league saved under "Dec 28, 2026" stopped every fetch-mtgo after it."""
    path, log = str(tmp_path / "mtgo_5-0_latest.json"), str(tmp_path / "log.csv")
    bare = dict(name="Standard League", url="g/1", date="Dec 28, 2026", event_type="5-0", source=mj.STAND_IN, decks=[dict(player="p", url="g/d")])
    full = dict(bare, url="g/2", decks=[dict(player="p", url="g/e", mainboard={"Opt": 60})])
    store.write(path, [bare, full])
    assert [(e["url"], e["date"]) for e in mj.merge(path, [])] == [("g/2", "2026-12-28")] == [(e["url"], e["date"]) for e in store.read(path, [])]
    (tmp_path / "log.csv").write_text(",".join(mj.LOG_FIELDS) + "\nDec 28,E,5-0,1,Deck,p,https://g/d\n")
    mj.append_log(log, [])
    (row,) = csv.DictReader(open(log))
    assert (row["wins"], row["url"]) == ("", "https://g/d")
    store.write(path, [full])  # and status says how old things are without tripping on it
    assert status.one_format(FMT, str(tmp_path))


# ------------------------------------------------------------------------------------------------- melee.gg


@pytest.fixture
def melee(tmp_path, monkeypatch):
    """fetch-melee with its search down. Returns (module, the commands it ran)."""
    fake = types.ModuleType("playwright.sync_api")
    import contextlib

    fake.sync_playwright, fake.TimeoutError = lambda: contextlib.nullcontext(None), TimeoutError
    monkeypatch.setitem(sys.modules, "playwright", types.ModuleType("playwright"))
    monkeypatch.setitem(sys.modules, "playwright.sync_api", fake)
    from mtg_data.ingest import fetch_melee as fm

    ran = []
    monkeypatch.setenv("MTG_DATA_DIR", str(tmp_path))
    monkeypatch.setenv("MTG_OUTPUT_DIR", str(tmp_path))
    ctx = types.SimpleNamespace(grant_permissions=lambda *a, **k: None, new_page=lambda: None)
    browser = types.SimpleNamespace(new_context=lambda **k: ctx, close=lambda: None)
    monkeypatch.setattr(fm, "sync_playwright", fake.sync_playwright)
    monkeypatch.setattr(fm, "launch_browser", lambda *a, **k: browser)
    monkeypatch.setattr(fm.build_card_pool, "build", lambda *a, **k: None)
    monkeypatch.setattr(fm.time, "sleep", lambda s: None)

    def step(argv, env, timeout=None):
        ran.append(argv)
        if argv[0] == "melee-scraper":
            for tid in argv[1:]:
                open(tmp_path / f"melee_standard_{tid}_pairings.csv", "w").close()
        return 0

    monkeypatch.setattr(fm.commands, "run", step)
    monkeypatch.setattr(sys, "argv", ["fetch-melee", "--since", "2026-11-10"])
    return fm, ran


def test_when_melees_search_is_down_the_events_it_had_listed_are_still_read(melee, tmp_path, monkeypatch):
    fm, ran = melee
    facts = dict(name="Open", date="2026-12-20", players=64, tags=["Standard"])
    events.record(str(tmp_path), FMT, {"1": facts, "2": dict(facts, players=8), "3": dict(facts, date="2026-10-01")})
    asked = []
    monkeypatch.setattr(fm, "find_tournaments", lambda *a, **k: asked.append(1) or (_ for _ in ()).throw(RuntimeError("net::ERR_TIMED_OUT\nlog")))
    with pytest.raises(SystemExit) as stop:
        fm.main()
    assert stop.value.code == 1 and len(asked) == 3
    assert ran[0] == ["melee-scraper", "1"] and ran[1][0] == "validate-events"
    said = events.load_status(str(tmp_path))["melee.gg"]
    assert not said["ok"] and said["detail"] == "net::ERR_TIMED_OUT; 1 event(s) read all the same"


def test_the_app_reads_the_newest_events_and_leaves_the_rest_for_next_time(melee, tmp_path, monkeypatch):
    fm, ran = melee
    monkeypatch.setattr(fm, "MOST_AT_ONCE", 2)
    today = dt.date.today()
    monkeypatch.setattr(fm, "find_tournaments", lambda *a, **k: [(str(n), "Open", str(today - dt.timedelta(days=n))) for n in (10, 11, 12)])
    fm.main()
    assert ran[0] == ["melee-scraper", "10", "11"]
    assert events.load_status(str(tmp_path))["melee.gg"]["detail"] == "3 event(s) listed, 2 new, 1 left for next time"
    ran.clear()
    fm.main()
    assert ran[0] == ["melee-scraper", "12"]


def test_a_window_somebody_closed_isnt_asked_for_again(melee, tmp_path, monkeypatch):
    """In the app, melee.gg's window has a Stop button."""
    fm, ran = melee
    asked = []
    monkeypatch.setattr(fm, "find_tournaments", lambda *a, **k: asked.append(1) or (_ for _ in ()).throw(SystemExit("Its window was closed")))
    with pytest.raises(SystemExit):
        fm.main()
    said = events.load_status(str(tmp_path))["melee.gg"]
    assert len(asked) == 1 and not ran and not said["ok"] and said["detail"] == "Its window was closed"


def test_a_search_that_answers_the_second_time_is_fine(melee, tmp_path, monkeypatch):
    fm, _ran = melee
    answers = iter([RuntimeError("reset"), [("7", "Open", "2026-12-20")]])

    def find(*a, **k):
        got = next(answers)
        if isinstance(got, Exception):
            raise got
        return got

    monkeypatch.setattr(fm, "find_tournaments", find)
    fm.main()
    assert events.load_status(str(tmp_path))["melee.gg"]["ok"]


def test_a_browser_that_wont_start_is_said_where_the_numbers_are_read(melee, tmp_path, monkeypatch):
    fm, _ran = melee
    monkeypatch.setattr(fm, "launch_browser", lambda *a, **k: (_ for _ in ()).throw(SystemExit("Couldn't start a browser.\n  more")))
    with pytest.raises(SystemExit):
        fm.main()
    assert events.load_status(str(tmp_path))["melee.gg"]["detail"] == "Couldn't start a browser."


# ------------------------------------------------------------------------------------------------- Scryfall and mtgtop8


def test_mtgjson_stands_in_for_scryfall_until_tomorrow(tmp_path, monkeypatch):
    from mtg_data.sim import cardpool

    def card(name, legal="Legal", **more):
        return [dict(name=name, manaValue=2.0, colors=["U"], colorIdentity=["U"], type="Instant", legalities={"standard": legal} if legal else {}, **more)]

    atomic = {f"Card {i}": card(f"Card {i}") for i in range(120)}
    atomic |= {"Front // Back": card("Front // Back"), "Gone": card("Gone", None), "Banned One": card("Banned One", "Banned")}
    path, cache = build_card_pool.pool_path(FMT, str(tmp_path)), tmp_path / cardpool.CACHE_NAME
    store.write(path, dict(fetched="2026-01-01T00:00:00+00:00", cards=["card 1"], attributes={"card 1": dict(rare=True, set="abc")}))
    store.write(str(tmp_path / "sets_seen.json"), {"sets": ["kept"]})
    cache.write_bytes(b"x")
    monkeypatch.setattr(cardpool, "load_atomic", lambda d: atomic)
    monkeypatch.setattr(build_card_pool, "fetch_pool", lambda fmt: (_ for _ in ()).throw(urllib.error.URLError("down")))
    build_card_pool.build(FMT, str(tmp_path))
    cards, meta = build_card_pool.load_pool(FMT, str(tmp_path))
    assert {"front // back", "front", "back", "card 1"} <= cards and not {"gone", "banned one"} & cards and meta["standby"]
    attrs = build_card_pool.load_attributes(FMT, str(tmp_path))
    assert attrs["card 1"]["rare"] and attrs["card 1"]["set"] == "abc" and attrs["card 2"]["type_line"] == "Instant"
    assert store.read(str(tmp_path / "sets_seen.json"), {}) == {"sets": ["kept"]}
    assert not build_card_pool.is_stale(path, 7)
    pool = store.read(path, {})
    store.write(path, dict(pool, fetched=(dt.datetime.now(dt.timezone.utc) - dt.timedelta(days=1, hours=1)).isoformat()))
    assert build_card_pool.is_stale(path, 7), "Scryfall's own is asked for the day after"
    os.utime(cache, (1, 1))
    before = open(path).read()
    with pytest.raises(urllib.error.URLError):
        build_card_pool.build(FMT, str(tmp_path))
    assert open(path).read() == before, "an old card file is no better than the pool on file"


def test_mtgtop8_is_asked_again_unless_the_page_isnt_there(monkeypatch):
    asked, codes = [], []

    def no(req, timeout):
        asked.append(1)
        raise urllib.error.HTTPError(req.full_url, codes[-1], "x", {}, None)

    monkeypatch.setattr(build_mtgtop8_baseline.urllib.request, "urlopen", no)
    monkeypatch.setattr(build_mtgtop8_baseline.time, "sleep", lambda s: None)
    for code, times in ((503, 3), (404, 1)):
        asked.clear()
        codes.append(code)
        assert build_mtgtop8_baseline.fetch("https://mtgtop8.com/x") is None and len(asked) == times


# ------------------------------------------------------------------------------------------------- one of each


def test_archiving_one_format_leaves_the_others_alone(place, monkeypatch):
    for fmt, data in place.items():
        for p in paths.mtgo_files(data, fmt):
            open(p, "w").close()
    monkeypatch.setattr(sys, "argv", ["archive-era", "--format", "Modern", "--era", "x"])
    archive_era.main()
    assert os.path.exists(os.path.join(place["Modern"], "archive", "x", "mtgo_modern_challenge_latest.json"))
    assert all(map(os.path.exists, paths.mtgo_files(place[FMT], FMT))) and not any(map(os.path.exists, paths.mtgo_files(place["Modern"], "Modern")))


def test_a_formats_own_config_is_read_before_the_shipped_one(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    assert paths.load_config(str(tmp_path / "s"))["weeks_window"] == 8
    store.write(str(tmp_path / "s" / "mtg_config.json"), {"_note": "x", "format": "Duel Commander", "weeks_window": 13})
    assert paths.load_config(str(tmp_path / "s")) == {"format": "Duel Commander", "weeks_window": 13}
