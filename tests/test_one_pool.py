"""4.1.0: every tool reads one pool, a listing that didn't come is said, and refresh covers every format.

Names are placeholders."""

import datetime as dt
import json

import pytest
from test_format_view import _event, _round_robin

from mtg_data.analyze import build_baseline, card_signal, format_view
from mtg_data.analyze import pool as pools
from mtg_data.classify import classify_decks
from mtg_data.core import era, events
from mtg_data.ingest import fetch_mtgo_json as mj
from mtg_data.ingest import refresh
from mtg_data.quality import data_check, status

FMT, SINCE = "Standard", "2026-11-10"


@pytest.fixture(autouse=True)
def _quiet(monkeypatch, tmp_path):
    monkeypatch.setattr(era, "DATA_DIR", str(tmp_path))
    monkeypatch.setattr(mj.time, "sleep", lambda s: None)
    monkeypatch.setattr(refresh, "can_browse", lambda: True)  # other tests put a stand-in for Playwright in sys.modules
    for k in ("MTG_DATA_DIR", "MTG_OUTPUT_DIR", "MTG_FORMAT"):
        monkeypatch.delenv(k, raising=False)


def _mtgo(folder, date="2026-12-01", n=16, decks=("Red Deck", "Blue Deck")):
    """A Challenge that published its whole field, its lists named by a ruling."""
    url = f"https://www.mtgo.com/decklist/standard-challenge-16-{date}1"
    ds = [dict(url=f"{url}#deck_P{i}", player=f"P{i}", place=str(i + 1), wins=3 if i < n // 2 else 1, losses=1 if i < n // 2 else 3,
               mainboard={f"{decks[i % 2]} card": 4, f"card {i}": 56}, sideboard={"Placeholder Answer": 2}) for i in range(n)]
    ev = dict(url=url, name="Standard Challenge 16", date=date, players=n, event_type="challenge", decks=ds,
              bracket=[dict(winner="P0", loser="P1", games=[2, 0])])
    (folder / "mtgo_challenge_latest.json").write_text(json.dumps([ev]))
    (folder / "mtgo_classifications.json").write_text(json.dumps(
        {f"{url};{d['url']}": dict(archetype=decks[i % 2], status="human-override") for i, d in enumerate(ds)}))
    return ev


# ------------------------------------------------------------------------------------------------- one pool


def test_the_reports_and_the_page_count_the_same_matches_from_both_sources(tmp_path):
    _event(tmp_path, "1", "2026-12-01", _round_robin(60))
    _mtgo(tmp_path)
    page = format_view.build(FMT, str(tmp_path), since=SINCE)
    view, pool = format_view.report(FMT, str(tmp_path), SINCE)
    assert view["totals"]["matches"] == page["totals"]["matches"] == 150 - sum(r["mirrors"] for r in view["decks"]) + 32
    assert view["totals"]["paper"]["events"] == view["totals"]["mtgo"]["events"] == 1
    snap, names = build_baseline.build_snapshot(pool, "2026-12-02", "test")
    assert snap["total_players_with_deck"] == 60 + 16 and len(names) == 2
    share = {r["name"]: r["share"] for r in page["decks"]}
    assert {d: a["meta_share_pct"] for d, a in snap["archetypes"].items()} == share
    assert snap["archetypes"]["Red Deck"]["by_source"] == {"paper": 20, "mtgo": 8}


def test_a_report_keeps_the_decks_too_rare_for_the_page(tmp_path):
    rows = _round_robin(300, rounds=1) + [("Rare", "Rare Deck", "Foe", "Red Deck", 1)]
    _event(tmp_path, "1", "2026-12-01", rows)
    assert "Rare Deck" not in {r["name"] for r in format_view.build(FMT, str(tmp_path), since=SINCE)["decks"]}
    assert "Rare Deck" in {r["name"] for r in format_view.report(FMT, str(tmp_path), SINCE)[0]["decks"]}


def test_a_player_whose_deck_is_unknown_leaves_the_snapshot(tmp_path):
    _event(tmp_path, "1", "2026-12-01", [("Ann", "Red Deck", "Bo", "", 1)])
    snap, _names = build_baseline.build_snapshot(pools.load(str(tmp_path), FMT, SINCE), "2026-12-02", "test")
    assert snap["total_players_with_deck"] == 1 and snap["label_provenance"]["unnamed"] == 1
    empty, names = build_baseline.build_snapshot(pools.load(str(tmp_path / "none"), FMT, SINCE), "2026-12-02", "test")
    assert empty["total_players_with_deck"] == 0 and empty["archetypes"] == names == {}


def test_card_signal_reads_the_pools_lists_under_the_pools_names(tmp_path):
    _mtgo(tmp_path)
    decks = card_signal.collect_decks(str(tmp_path), SINCE, FMT)
    assert {d["archetype"] for d in decks} == {"Red Deck", "Blue Deck"} and len(decks) == 16
    assert decks[0]["type"] == "challenge" and decks[0]["place"] == 1


def test_two_lists_at_one_address_are_two_and_one_list_twice_is_one(tmp_path):
    url = "https://www.mtgo.com/decklist/standard-league-2026-12-011"
    ds = [dict(url=f"{url}#deck_P", player="P", place=str(i), mainboard=m) for i, m in enumerate(({"A": 60}, {"A": 60}, {"B": 60}))]
    (tmp_path / "mtgo_5-0_latest.json").write_text(json.dumps([dict(url=url, name="Standard League", date="2026-12-01", decks=ds)]))
    assert len(pools.load(str(tmp_path), FMT, SINCE).lists) == 2


def test_a_days_melee_only_snapshot_is_taken_again_and_its_successor_isnt(tmp_path, monkeypatch):
    _event(tmp_path, "1", "2026-12-01", _round_robin())
    monkeypatch.setattr(build_baseline, "DATA_DIR", str(tmp_path))
    monkeypatch.setattr(build_baseline, "BASELINE_DIR", str(tmp_path / "baselines"))
    now = dict(era.resolve_era(FMT), start_str=SINCE)
    monkeypatch.setattr(build_baseline, "current_era", lambda: now)
    monkeypatch.setattr(format_view, "windows", lambda f, d=None: [dict(id="era", since=SINCE, label="x", why="")])
    path = tmp_path / "baselines" / f"meta_baseline_{now['slug']}.json"
    path.parent.mkdir()
    path.write_text(json.dumps(dict(snapshots=[dict(date="2026-12-02", label="old")])))
    for label in ("new", "again"):
        monkeypatch.setattr("sys.argv", ["x", "--label", label, "--date", "2026-12-02", "--skip-validation-check"])
        build_baseline.main()
    assert [s["label"] for s in json.loads(path.read_text(encoding="utf-8"))["snapshots"]] == ["new"]


# ------------------------------------------------------------------------------------------------- the review queue


def test_an_untouched_queue_rules_on_nothing(tmp_path, monkeypatch):
    """Its hint said "(closest: ...)" and the reader looked for "(closest match: ...)": 1,426 junk rulings on 2026-12-24."""
    monkeypatch.setattr(classify_decks, "_PROJECT_DIR", str(tmp_path))
    monkeypatch.setattr(classify_decks, "DATA_DIR", str(tmp_path))
    ev = _mtgo(tmp_path)
    queued = [dict(uid=f"{ev['url']};{d['url']}", event_name="C", event_date=ev["date"], place=d["place"], player=d["player"],
                   mainboard=d["mainboard"], sideboard={}, reason="margin", best_match="Some Deck (Base)", best_score=20,
                   coverage=0.5, containment=0.4, runner_up="Other Deck") for d in ev["decks"]]
    path = classify_decks.write_review_queue(queued, "2026-12-24")
    assert classify_decks.parse_review_file(path) == []
    text = open(path, encoding="utf-8").read()
    assert "| Red Deck | 8 |" in text and text.count("format_page: Blue Deck") == 8  # what the page calls them
    open(path, "w", encoding="utf-8").write(text.replace("archetype:   (closest", "archetype: Red Deck  (closest", 1))
    assert [r["archetype"] for r in classify_decks.parse_review_file(path)] == ["Red Deck"]


# ------------------------------------------------------------------------------------------------- what mtgo.com didn't give


def _page(*days):
    return "".join(f'<a href="/decklist/standard-challenge-16-{d}1">x</a>' for d in days)


def _fetch(tmp_path, monkeypatch, get, until="2026-12-24"):
    monkeypatch.setattr(mj, "get", get)
    monkeypatch.setenv("MTG_DATA_DIR", str(tmp_path))
    monkeypatch.setenv("MTG_OUTPUT_DIR", str(tmp_path))
    monkeypatch.setattr("sys.argv", ["x", "--format", FMT, "--since", "2026-11-20", "--until", until])
    return mj.main()


def _event_html(url):
    data = dict(name="Standard Challenge 16", publish_date=url[-11:-1], player_count=dict(players="1"),
                decklists=[dict(loginid="1", player="P", main_deck=[dict(qty="60", card_attributes=dict(card_name="Island"))])])
    return "window.MTGO.decklists.data = " + json.dumps(data) + ";"


def test_a_month_that_wouldnt_list_is_said_and_isnt_a_quiet_month(tmp_path, monkeypatch, capsys):
    def get(url, **kw):
        return _event_html(url) if "/decklist/" in url else _page("2026-11-25") if url.endswith("/11") else "<html></html>"

    assert _fetch(tmp_path, monkeypatch, get) == 0  # November came
    st = events.load_status(str(tmp_path))["mtgo.com"]
    assert st["ok"] and "2026-12" in st["gap"] and "2026-12" in capsys.readouterr().out
    assert any(s == "stale" and "2026-12" in t for s, t in status.one_format(FMT, str(tmp_path), dt.date(2026, 12, 24)))


def test_a_month_that_lists_late_is_read_in_the_same_run(tmp_path, monkeypatch):
    asked = []

    def get(url, **kw):
        if "/decklist/" in url:
            return _event_html(url)
        if url.endswith("/11"):
            return _page("2026-11-25")
        asked.append(url)
        return _page("2026-12-20") if len(asked) > 7 else "<html></html>"

    assert _fetch(tmp_path, monkeypatch, get) == 0
    assert events.load_status(str(tmp_path))["mtgo.com"]["gap"] is None
    kept = json.loads((tmp_path / "mtgo_challenge_latest.json").read_text(encoding="utf-8"))
    assert {e["date"] for e in kept} == {"2026-11-25", "2026-12-20"}


def test_a_listed_event_that_wouldnt_load_is_a_gap_until_its_left_alone(tmp_path, monkeypatch):
    def get(url, **kw):
        return "" if "11-25" in url else _event_html(url) if "/decklist/" in url else _page("2026-11-25", "2026-11-26", "2026-12-20")

    for i in range(3):
        day = dt.datetime(2026, 12, 24 + i)
        monkeypatch.setattr(mj, "datetime", type("D", (dt.datetime,), {"now": classmethod(lambda c, d=day: d)}))
        assert _fetch(tmp_path, monkeypatch, get) == 0
        gap = events.load_status(str(tmp_path))["mtgo.com"]["gap"]
        assert (gap == "1 event(s) mtgo.com lists wouldn't load") is (i < 2) and (gap is None) is (i == 2)


def test_this_months_page_is_asked_for_at_both_addresses(monkeypatch):
    monkeypatch.setattr(mj, "get", lambda url, **kw: _page("2026-12-20") if url.endswith("/decklists") else "")
    assert mj.listing(2026, 12, today=dt.datetime(2026, 12, 24))
    assert not mj.listing(2026, 11, today=dt.datetime(2026, 12, 24))  # last month has the one address


def test_a_months_first_morning_isnt_a_gap(monkeypatch):
    monkeypatch.setattr(mj, "get", lambda url, **kw: "")
    assert mj.list_events("standard", dt.datetime(2027, 1, 1), dt.datetime(2027, 1, 1)) == ([], [])


def test_a_page_that_never_has_lists_is_left_alone_after_three_days(tmp_path):
    path, blank = str(tmp_path / "b.json"), {}
    old, new = dict(url="old", date="2026-12-01"), dict(url="new", date="2026-12-20")
    for day in ("2026-12-21", "2026-12-21", "2026-12-22"):
        mj.note_blank(path, blank, [old, new], [], day)
    assert mj.left_alone(blank) == set()
    mj.note_blank(path, blank, [old, new], [], "2026-12-23")
    assert mj.left_alone(blank) == {"old"}  # the new one may still be on its way
    mj.note_blank(path, blank, [], [dict(url="old")], "2026-12-24")
    assert set(json.loads(open(path, encoding="utf-8").read())) == {"new"}


# ------------------------------------------------------------------------------------------------- bans


def test_an_unbanned_card_is_legal_again(monkeypatch):
    from mtg_data.quality import validate_events as ve

    d = dt.datetime
    newest_first = [(d(2026, 11, 30), dict(banned=["Card C"], unbanned=["Card A"])), (d(2026, 7, 1), dict(banned=["Card A", "Card B"]))]
    monkeypatch.setattr(era, "load_bans", lambda fmt=None: newest_first)
    assert ve.banned_as_of(FMT, d(2026, 12, 1)) == {"card b", "card c"}
    assert ve.banned_as_of(FMT, d(2026, 8, 1)) == {"card a", "card b"}


# ------------------------------------------------------------------------------------------------- refresh


@pytest.fixture
def two_formats(tmp_path, monkeypatch):
    meta = {f: dict(root=str(tmp_path), scrapes=str(tmp_path / f / "s"), insights=str(tmp_path / f / "n")) for f in (FMT, "Duel Commander")}
    for m in meta.values():
        (tmp_path / m["scrapes"]).mkdir(parents=True)
        (tmp_path / m["insights"]).mkdir(parents=True)
    (tmp_path / "mtg_workspace.json").write_text(json.dumps(dict(formats=meta)))
    monkeypatch.chdir(tmp_path)
    return meta


def test_a_scheduled_run_for_one_format_sends_the_other_to_its_own_folder(two_formats, monkeypatch, tmp_path):
    monkeypatch.setenv("MTG_FORMAT", FMT)
    monkeypatch.setenv("MTG_DATA_DIR", str(tmp_path / "given"))
    assert refresh.folders(FMT)[0] == str(tmp_path / "given")
    assert refresh.folders("Duel Commander")[0] == two_formats["Duel Commander"]["scrapes"]
    ran = []
    refresh.one_format("Duel Commander", runner=lambda argv, env: ran.append((argv[0], env["MTG_DATA_DIR"], env["MTG_FORMAT"])) or 0)
    assert {r[1:] for r in ran} == {(two_formats["Duel Commander"]["scrapes"], "Duel Commander")} and ran[-1][0] == "fetch-mtgo-json"


def test_a_pc_without_a_browser_does_the_rest_and_says_so(two_formats, monkeypatch):
    monkeypatch.setattr(refresh, "can_browse", lambda: False)
    ran = []
    rows = refresh.one_format(FMT, runner=lambda argv, env: ran.append(argv[0]) or 2 * (argv[0] == "validate-events"))
    assert "fetch-melee" not in ran and "build-refs-from-melee" not in ran and "update-archetypes" in ran
    assert [s for s, state, _t in rows if state != "ok"] == ["melee.gg"] and refresh.summary({FMT: rows})[0] == 2


def test_one_source_down_doesnt_stop_what_rests_on_the_other(two_formats):
    ran = []

    def runner(argv, env):
        ran.append(argv[0])
        return int(argv[0] == "fetch-melee")

    got = {s: state for s, state, _t in refresh.one_format(FMT, runner=runner)}
    assert got["fetch-melee"] == "failed" and got["build-refs-from-melee"] == "skipped"
    assert {"classify-decks", "build-baseline", "update-archetypes"} <= set(ran)


def test_the_exit_code_says_which_kind_of_trouble(tmp_path):
    ok = ("a", "ok", "")
    assert refresh.summary({FMT: [ok]})[0] == 0
    assert refresh.summary({FMT: [ok, ("b", "look", "x")]})[0] == 2
    code, lines = refresh.summary({FMT: [ok], "Duel Commander": [("b", "failed", "exit code 1"), ("c", "look", "x")]})
    assert code == 1
    text = open(refresh.write_note(str(tmp_path), code, lines), encoding="utf-8").read()
    assert "Something failed" in text and "failed  b: exit code 1" in text


def test_a_gap_in_a_source_reaches_the_summary(two_formats):
    events.note_status(two_formats[FMT]["scrapes"], "mtgo.com", True, "fine", 1, gap="mtgo.com wouldn't list 2026-12")
    rows = refresh.one_format(FMT, runner=lambda argv, env: 0)
    assert ("mtgo.com", "look", "mtgo.com wouldn't list 2026-12") in rows and refresh.summary({FMT: rows})[0] == 2


# ------------------------------------------------------------------------------------------------- data-check


def test_data_check_agrees_with_itself_and_notices_when_a_tool_reads_less(tmp_path, monkeypatch):
    _event(tmp_path, "1", "2026-12-01", _round_robin())
    _mtgo(tmp_path)
    monkeypatch.setattr(format_view, "windows", lambda f, d=None: [dict(id="era", since=SINCE, label="x", why="")])
    assert {s for s, _t in data_check.one_format(FMT, str(tmp_path), str(tmp_path))} == {"ok"}
    real = card_signal.collect_decks
    monkeypatch.setattr(card_signal, "collect_decks", lambda *a: real(*a)[:-1])
    assert any(s == "broken" and "card-signal" in t for s, t in data_check.one_format(FMT, str(tmp_path), str(tmp_path)))


def test_a_ledger_opponent_under_a_name_the_field_doesnt_use_is_named(tmp_path, monkeypatch):
    _mtgo(tmp_path)
    monkeypatch.setattr(format_view, "windows", lambda f, d=None: [dict(id="era", since=SINCE, label="x", why="")])
    games = [dict(format=FMT, date="2026-12-05", their_deck=d) for d in ("Red Deck", "Mystery Pile")]
    (tmp_path / "play_log.jsonl").write_text("\n".join(map(json.dumps, games)))
    assert any(s == "stale" and "Mystery Pile" in t for s, t in data_check.one_format(FMT, str(tmp_path), str(tmp_path)))
