"""4.1.0: every tool reads one pool, a listing that didn't come is said, and refresh covers every format.

Names are placeholders."""

import datetime as dt
import json
import os
import threading

import pytest
from test_format_view import _event, _round_robin

from mtg_data.analyze import build_baseline, card_signal, format_view
from mtg_data.analyze import pool as pools
from mtg_data.classify import card_rules, classify_decks, deck_labels
from mtg_data.core import era, events
from mtg_data.core.paths import CONFIG_DIR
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


def test_a_days_snapshot_is_the_last_one_taken_that_day_unless_a_person_labelled_it(tmp_path, monkeypatch):
    _event(tmp_path, "1", "2026-12-01", _round_robin())
    monkeypatch.setattr(build_baseline, "DATA_DIR", str(tmp_path))
    monkeypatch.setattr(build_baseline, "BASELINE_DIR", str(tmp_path / "baselines"))
    now = dict(era.resolve_era(FMT), start_str=SINCE)
    monkeypatch.setattr(build_baseline, "current_era", lambda: now)
    monkeypatch.setattr(format_view, "windows", lambda f, d=None: [dict(id="era", since=SINCE, label="x", why="")])
    path = tmp_path / "baselines" / f"meta_baseline_{now['slug']}.json"
    path.parent.mkdir()
    path.write_text(json.dumps(dict(snapshots=[dict(date="2026-12-02", label="old")])))
    for label, players in (("Auto", 16), ("Auto", 24), ("Before the RCQ", 32)):  # a refresh, another with more in, and a person's
        _mtgo(tmp_path, n=players)
        monkeypatch.setattr("sys.argv", ["x", "--label", label, "--date", "2026-12-02", "--skip-validation-check", "--md-dir", str(tmp_path)])
        build_baseline.main()
    (snap,) = json.loads(path.read_text(encoding="utf-8"))["snapshots"]
    assert snap["label"] == "Auto" and snap["archetypes"]["Red Deck"]["by_source"]["mtgo"] == 12
    (note,) = tmp_path.glob("*Week of 2026-11-30.md")
    assert note.read_text(encoding="utf-8").count("(Auto, taken again)") == 2  # over the old one, and over the first refresh's


# ------------------------------------------------------------------------------------------------- card rules

BOTH = {"Uldaros Theorix": 3, "Superior Spider-Man": 4, "Island": 53}


@pytest.mark.parametrize(("name", "main", "is_"), [
    ("Dimir Control", BOTH, "Dimir Uldaros"),
    ("Dimir", BOTH, "Dimir Uldaros"),
    ("Dimir Control", {"Uldaros Theorix": 1, "Island": 59}, "Dimir Control"),
    ("Dimir Control", {"Superior Spider-Man": 4, "Island": 56}, None),  # not Control, and nobody's said what it is
    ("Superior Reanimator", BOTH, "Superior Reanimator"),
    (None, BOTH, None),
    ("Dimir Control", {}, "Dimir Control"),
])  # fmt: skip
def test_the_cards_settle_which_dimir_deck_it_is(name, main, is_):
    assert card_rules.settle(name, main) == is_


def test_every_rule_is_about_a_name_the_manifest_has():
    with open(os.path.join(CONFIG_DIR, "archetype_names.json"), encoding="utf-8") as fh:
        assert {r["name"] for r in card_rules.shipped()} <= set(json.load(fh)["names"])


def test_a_rule_reaches_a_sites_name_a_neighbours_name_and_a_paper_record(tmp_path):
    """The three ways a list gets its name: an editor's, its closest neighbour's, and an organizer's."""
    lists = [("e1", "Dimir Control", BOTH), ("e2", "Dimir Control", {"Placeholder": 60})]
    top8 = [dict(url=u, d_id=u, player=u, label=n, mainboard=m, rank="1") for u, n, m in lists]
    (tmp_path / "mtgtop8_standard_events.json").write_text(json.dumps([dict(url="x", name="Open", date="2026-12-01", decks=top8)]))
    url = "https://www.mtgo.com/decklist/standard-league-2026-12-011"
    (tmp_path / "mtgo_5-0_latest.json").write_text(json.dumps([dict(url=url, name="Standard League", date="2026-12-01", decks=[
        dict(url=f"{url}#deck_P", player="P", place="1", mainboard=BOTH)])]))  # fmt: skip
    got = {x.player: x.name for x in pools.load(str(tmp_path), FMT, SINCE).lists}
    assert got == {"e1": "Dimir Uldaros", "e2": "Dimir Control", "P": "Dimir Uldaros"}
    paper = deck_labels.Resolver(str(tmp_path), cache={"u": dict(mainboard=BOTH)}, overrides={}, refs={})
    assert paper.resolve("u", "Dimir Control").name == "Dimir Uldaros"
    ruled = deck_labels.Resolver(str(tmp_path), cache={"u": dict(mainboard=BOTH)}, overrides={"u": dict(archetype="Dimir Control")}, refs={})
    assert ruled.resolve("u", "x").name == "Dimir Control"  # a person said so, about this list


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
    return "".join(f'<a href="/decklist/standard-challenge-16-{d}{d.replace("-", "")}">x</a>' for d in days)


def _fetch(tmp_path, monkeypatch, get, until="2026-12-24", more=()):
    monkeypatch.setattr(mj, "get", get)
    monkeypatch.setenv("MTG_DATA_DIR", str(tmp_path))
    monkeypatch.setenv("MTG_OUTPUT_DIR", str(tmp_path))
    monkeypatch.setattr("sys.argv", ["x", "--format", FMT, "--since", "2026-11-20", "--until", until, *more])
    return mj.main()


def _event_html(url):
    data = dict(name="Standard Challenge 16", publish_date=url[-18:-8], player_count=dict(players="1"),
                decklists=[dict(loginid="1", player="P", main_deck=[dict(qty="60", card_attributes=dict(card_name="Island"))])])
    return "window.MTGO.decklists.data = " + json.dumps(data) + ";"


def test_a_month_that_wouldnt_list_is_said_and_isnt_a_quiet_month(tmp_path, monkeypatch, capsys):
    def get(url, **kw):
        return _event_html(url) if "/decklist/" in url else _page("2026-11-25") if url.endswith("/11") else "<html></html>"

    assert _fetch(tmp_path, monkeypatch, get) == 0  # November came
    st = events.load_status(str(tmp_path))["mtgo.com"]
    assert st["ok"] and "2026-12" in st["gap"] and "2026-12" in capsys.readouterr().out
    assert any(s == "stale" and "2026-12" in t for s, t in status.one_format(FMT, str(tmp_path), dt.date(2026, 12, 24)))


def test_a_phone_reads_the_newest_first_and_leaves_the_rest_for_next_time(tmp_path, monkeypatch):
    """mtgo.com gives out blank pages, and a format's first fill can be hundreds of events."""
    days = [f"2026-12-{d:02d}" for d in range(1, 21)]
    clock, asked = [0], []

    def get(url, **kw):
        if "/decklist/" not in url:
            return _page(*days) if url.endswith("/12") else _page()
        asked.append(url)
        clock[0] += 30
        return _event_html(url) if "2026-12-20" not in url else ""

    monkeypatch.setattr(mj.time, "monotonic", lambda: clock[0])
    assert _fetch(tmp_path, monkeypatch, get, more=("--minutes", "3", "--workers", "1")) == 0
    kept = {e["date"] for e in json.loads((tmp_path / "mtgo_challenge_latest.json").read_text(encoding="utf-8"))}
    said = events.load_status(str(tmp_path))["mtgo.com"]
    assert kept and min(kept) > "2026-12-05" and f"{20 - len(kept)} left for next time" in said["detail"]
    assert not (tmp_path / "mtgo_blank_pages.json").exists() or "2026-12-20" not in (tmp_path / "mtgo_blank_pages.json").read_text()
    clock[0] = 0
    assert _fetch(tmp_path, monkeypatch, get) == 0, "with no limit it reads them all"
    assert len(json.loads((tmp_path / "mtgo_challenge_latest.json").read_text(encoding="utf-8"))) == 19


def test_a_phone_doesnt_wait_on_a_site_thats_barely_answering(tmp_path, monkeypatch, capsys):
    """On 2026-12-31 mtgo.com gave 3 pages in 131 asks, and an update spent 35 of its 43 minutes on it."""
    days, asked = [f"2026-12-{d:02d}" for d in range(1, 25)], []

    def get(url, **kw):
        if "/decklist/" not in url:
            return _page(*days) if url.endswith("/12") else _page()
        asked.append(url)
        return _event_html(url) if gives(url) else ""

    gives = lambda url: False  # noqa: E731
    _fetch(tmp_path, monkeypatch, get, more=("--minutes", "12"))
    assert len(asked) == 2 * 24 and "barely answering: leaving 24" in capsys.readouterr().out
    assert not (tmp_path / "mtgo_blank_pages.json").exists(), "a page that wasn't asked for properly isn't called blank"
    asked.clear()
    gives = lambda url: asked.count(url) == 3 or "12-24" in url or "12-23" in url  # noqa: E731
    assert _fetch(tmp_path, monkeypatch, get, more=("--minutes", "12")) == 0
    assert len(json.loads((tmp_path / "mtgo_challenge_latest.json").read_text(encoding="utf-8"))) == 24, "some came, so it went on"
    asked.clear()
    (tmp_path / "mtgo_challenge_latest.json").unlink()
    gives = lambda url: False  # noqa: E731
    _fetch(tmp_path, monkeypatch, get)
    assert len(asked) == len(mj.PASSES) * 24, "a PC has the time"


def test_a_page_that_came_behind_a_slow_one_is_kept_when_time_runs_out(tmp_path, monkeypatch):
    """The answers are taken in order. Time ran out on the first, and the ones already in behind it were thrown away."""
    clock, came = [0], threading.Event()

    def get(url, **kw):
        if "/decklist/" not in url:
            return _page("2026-12-20", "2026-12-21") if url.endswith("/12") else _page()
        if "2026-12-21" in url:  # the newest is asked for first, and is the slow one
            came.wait(10)
            clock[0] = 999
            return ""
        came.set()
        return _event_html(url)

    monkeypatch.setattr(mj.time, "monotonic", lambda: clock[0])
    assert _fetch(tmp_path, monkeypatch, get, more=("--minutes", "3", "--workers", "2")) == 0
    assert events.load_status(str(tmp_path))["mtgo.com"]["detail"] == "1 new event(s), 1 on file, 1 left for next time"


def test_the_listings_are_in_the_time_theres_to_spend(tmp_path, monkeypatch):
    """Eleven minutes of listings came on top of the twelve an update was meant to stop at."""
    clock = [0]

    def get(url, **kw):
        clock[0] += 100 if "/decklist/" in url else 50  # 2 months, then a page: over the 180 there are
        return _event_html(url) if "/decklist/" in url else _page("2026-12-20", "2026-12-21") if url.endswith("/12") else _page("2026-11-25")

    monkeypatch.setattr(mj.time, "monotonic", lambda: clock[0])
    assert _fetch(tmp_path, monkeypatch, get, more=("--minutes", "3", "--workers", "1")) == 0
    assert events.load_status(str(tmp_path))["mtgo.com"]["detail"].endswith("1 new event(s), 1 on file, 2 left for next time")


def test_a_month_on_file_that_wont_list_isnt_a_gap_or_a_wait(tmp_path, monkeypatch, capsys):
    kept = dict(events=["/decklist/standard-challenge-16-2026-11-2520261125"], sure=False, day="2026-12-20")
    (tmp_path / "mtgo_listings.json").write_text(json.dumps({"2026-11": kept}))
    asked = []

    def get(url, **kw):
        asked.append(url)
        return _event_html(url) if "/decklist/" in url else _page("2026-12-20") if url.endswith("/12") else ""

    assert _fetch(tmp_path, monkeypatch, get) == 0
    assert sum(u.endswith("/11") for u in asked) == 2 and "2026-11 didn't list" in capsys.readouterr().out
    assert events.load_status(str(tmp_path))["mtgo.com"]["gap"] is None
    assert len(json.loads((tmp_path / "mtgo_challenge_latest.json").read_text(encoding="utf-8"))) == 2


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


def test_a_league_is_read_again_until_its_page_has_stopped_growing(tmp_path, monkeypatch, capsys):
    """The league of 2026-12-07 had 8 lists that afternoon and 10 three weeks later, and we had the 8."""
    address, lists = "/decklist/standard-league-2026-12-2011361", ["A", "B"]

    def html():
        rows = [dict(loginid=p, player=p, wins=dict(wins="5", losses="0"),
                     main_deck=[dict(qty="60", card_attributes=dict(card_name=f"Card {p}"))]) for p in lists]
        return "window.MTGO.decklists.data = " + json.dumps(dict(name="Standard League", publish_date="2026-12-20", decklists=rows)) + ";"

    asked = []

    def get(url, **kw):
        if "/decklist/" not in url:
            return f'<a href="{address}">x</a>'
        asked.append(url)
        return html() if lists else ""

    def run(day):
        asked.clear()
        monkeypatch.setattr(mj, "datetime", type("D", (dt.datetime,), {"now": classmethod(lambda c: dt.datetime(2026, 12, day))}))
        assert _fetch(tmp_path, monkeypatch, get) == 0
        (ev,) = json.loads((tmp_path / "mtgo_5-0_latest.json").read_text())
        return [d["player"] for d in ev["decks"]], len(asked), capsys.readouterr().out

    assert run(20)[:2] == (["A", "B"], 1)
    lists.clear()  # the page won't load: what's on file stays, and it isn't an event we haven't got
    had, tries, said = run(21)
    assert had == ["A", "B"] and tries == 6 and "wouldn't load" not in said
    assert not (tmp_path / "mtgo_blank_pages.json").exists()
    lists.extend("ABC")
    had, _tries, said = run(22)
    assert had == ["A", "B", "C"] and "1 loaded, with 1 more list(s)" in said and "Done. 0 event(s)" in said
    assert run(23)[1] == 0  # read two days after its day: that's all of it


def test_an_event_that_moves_to_another_address_is_still_one_event(tmp_path, monkeypatch, capsys):
    """mtgo.com lists a Challenge under the day it was posted, and later under the day it was played."""
    ev = _mtgo(tmp_path, date="2026-12-10")
    posted = ev["url"].replace("2026-12-10", "2026-12-15")
    league = "https://www.mtgo.com/decklist/standard-league-2026-12-1{}11361"
    assert mj.event_key(posted) == mj.event_key(ev["url"]) and mj.event_key(league.format(4)) != mj.event_key(league.format(5))
    moved = dict(ev, url=posted, decks=[dict(d, url=d["url"].replace(ev["url"], posted)) for d in ev["decks"]])
    bare = dict(moved, date="2026-12-15", players=None)
    for a, b in ((ev, moved), (moved, ev), (ev, bare), (bare, ev)):  # the day it was played, and all there is to know
        assert mj.one_each([a, b]) == [ev]
    assert mj.one_each([bare, dict(bare, name="read again")]) == [dict(bare, name="read again")]
    half = dict(ev, decks=ev["decks"][:5])  # a page can come half built, and it takes nothing away
    assert mj.one_each([bare, half]) == [bare] and mj.one_each([half, ev]) == [ev] and mj.one_each([dict(url="x")]) == [dict(url="x")]
    empty, short = dict(ev, decks=[dict(d, mainboard={}) for d in ev["decks"]]), dict(ev, decks=ev["decks"][1:])
    assert mj.one_each([bare, empty]) == [bare] and mj.one_each([bare, short]) == [short]  # one list, for everyone's record

    names = json.loads((tmp_path / "mtgo_classifications.json").read_text())
    names.update({k.replace(ev["url"], posted): v for k, v in names.items()})
    (tmp_path / "mtgo_classifications.json").write_text(json.dumps(names))
    (tmp_path / "mtgo_challenge_latest.json").write_text(json.dumps([ev, moved]))
    monkeypatch.setattr(format_view, "windows", lambda f, d=None: [dict(id="era", since=SINCE, label="x", why="")])
    assert any(s == "broken" and "counted twice" in t for s, t in data_check.one_format(FMT, str(tmp_path), str(tmp_path)))
    asked = []

    def get(url, **kw):
        asked.append(url)
        return "" if "/decklist/" in url else f'<a href="{posted[len("https://www.mtgo.com"):]}">x</a>'

    assert _fetch(tmp_path, monkeypatch, get) == 0 and "1 event(s) in mtgo_challenge_latest.json were there twice" in capsys.readouterr().out
    assert not [u for u in asked if "/decklist/" in u]  # it's on file, whatever it's called this week
    assert [e["url"] for e in json.loads((tmp_path / "mtgo_challenge_latest.json").read_text())] == [ev["url"]]
    assert {s for s, _t in data_check.one_format(FMT, str(tmp_path), str(tmp_path))} == {"ok"}


def test_a_listed_event_that_wouldnt_load_is_a_gap_until_its_left_alone(tmp_path, monkeypatch):
    def get(url, **kw):
        return "" if "11-25" in url else _event_html(url) if "/decklist/" in url else _page("2026-11-25", "2026-11-26", "2026-12-20")

    for i in range(3):
        day = dt.datetime(2026, 12, 24 + i)
        monkeypatch.setattr(mj, "datetime", type("D", (dt.datetime,), {"now": classmethod(lambda c, d=day: d)}))
        assert _fetch(tmp_path, monkeypatch, get) == 0
        gap = events.load_status(str(tmp_path))["mtgo.com"]["gap"]
        assert (gap == "1 event on mtgo.com wouldn't load") is (i < 2) and (gap is None) is (i == 2)


def test_this_months_page_is_asked_for_at_both_addresses(monkeypatch):
    monkeypatch.setattr(mj, "get", lambda url, **kw: _page("2026-12-20") if url.endswith("/decklists") else "")
    assert mj.listing(2026, 12, today=dt.datetime(2026, 12, 24))
    assert not mj.listing(2026, 11, today=dt.datetime(2026, 12, 24))  # last month has the one address


def test_a_month_thats_over_is_listed_once(tmp_path, monkeypatch, capsys):
    """Six minutes of a run went on listings of September to November that never came, and every event in them was on file."""
    asked = []

    def get(url, **kw):
        asked.append(url)
        return _event_html(url) if "/decklist/" in url else _page("2026-11-25") if url.endswith("/11") else _page("2026-12-20")

    def on(day):
        monkeypatch.setattr(mj, "datetime", type("D", (dt.datetime,), {"now": classmethod(lambda c: dt.datetime(2026, 12, day))}))

    for day in (21, 21, 22, 23):
        on(day)
        assert _fetch(tmp_path, monkeypatch, get) == 0
        assert events.load_status(str(tmp_path))["mtgo.com"]["gap"] is None
    listed = [u.rsplit("/", 1)[-1] for u in asked if "/decklists" in u]
    # Until two days' answers agree. The second go on the 21st can't settle it, so it doesn't ask.
    assert [sorted(listed[i:j]) for i, j in ((0, 2), (2, 3), (3, 5), (5, 6))] == [["11", "12"], ["12"], ["11", "12"], ["12"]] and len(listed) == 6
    assert list(json.loads((tmp_path / "mtgo_listings.json").read_text())) == ["2026-11"]
    # A month has a week after its end for the last of it to be posted.
    keep = str(tmp_path / "other.json")
    for day, kept in ((6, False), (9, True)):
        on(day)
        mj.list_events("standard", dt.datetime(2026, 11, 20), dt.datetime(2026, 12, 24), keep=keep)
        assert (tmp_path / "other.json").exists() is kept
    # The first answer was half built. The second has more, a third that doesn't come costs nothing and says so, and then two
    # agree, though one event has moved to another day's address in between.
    more, sure = _page("2026-11-25", "2026-11-28"), []
    moved = more.replace("2026-11-2820261128", "2026-11-2720261128")
    for day, page in ((10, more), (11, ""), (12, moved)):
        on(day)
        monkeypatch.setattr(mj, "get", lambda url, page=page, **kw: page if url.endswith("/11") else _page("2026-12-20"))
        monkeypatch.setattr(mj.time, "sleep", lambda s: None)
        got, missing = mj.list_events("standard", dt.datetime(2026, 11, 20), dt.datetime(2026, 12, 24), keep=keep)
        assert {e["date"] for e in got} == {"2026-11-25", "2026-11-27" if day == 12 else "2026-11-28", "2026-12-20"}
        assert missing == ([] if page else [(2026, 11)])
        sure.append(json.loads((tmp_path / "other.json").read_text())["2026-11"]["sure"])
    assert sure == [False, False, True]
    # A file another version wrote is asked for again. One without the day stopped a run on 2026-12-27, 28 minutes in.
    for old in (["/decklist/x"], dict(events=["/decklist/x"], sure=True), None):
        (tmp_path / "other.json").write_text(json.dumps({"2026-11": old}))
        got, missing = mj.list_events("standard", dt.datetime(2026, 11, 20), dt.datetime(2026, 12, 24), keep=keep)
        assert len(got) == 3 and not missing


def test_a_months_first_morning_isnt_a_gap(monkeypatch):
    monkeypatch.setattr(mj, "get", lambda url, **kw: "")
    assert mj.list_events("standard", dt.datetime(2027, 1, 1), dt.datetime(2027, 1, 1)) == ([], [])


def test_a_page_that_never_has_lists_is_asked_for_once_a_week_after_three_days(tmp_path):
    path, blank = str(tmp_path / "b.json"), {}
    old, new = dict(url="old", date="2026-12-01"), dict(url="new", date="2026-12-20")
    for day in ("2026-12-21", "2026-12-21", "2026-12-22"):
        mj.note_blank(path, blank, [old, new], [], day)
    assert mj.left_alone(blank, "2026-12-22") == set()
    mj.note_blank(path, blank, [old, new], [], "2026-12-23")
    assert mj.left_alone(blank, "2026-12-24") == {"old"}  # the new one may still be on its way
    # The league of 2026-12-14 was empty on two days and there on the second evening. Three empty days aren't proof.
    assert mj.left_alone(blank, "2026-12-29") == {"old"} and mj.left_alone(blank, "2026-12-30") == set()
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
    open(os.path.join(two_formats[FMT]["scrapes"], f"melee_{FMT.lower()}_1_pairings.csv"), "w").close()
    ran = []
    rows = refresh.one_format(FMT, runner=lambda argv, env: ran.append(argv[0]) or 2 * (argv[0] == "validate-events"))
    assert "fetch-melee" not in ran and ran.index("validate-events") < ran.index("build-refs-from-melee") < ran.index("classify-decks")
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


def test_what_mtgo_left_out_is_asked_for_again_later_in_the_run(two_formats):
    data, ran = two_formats[FMT]["scrapes"], []

    def runner(argv, env):
        ran.append(argv[0])
        if argv[0] == "fetch-mtgo":
            left = 4 - 3 * (ran.count("fetch-mtgo") - 1)
            events.note_status(data, "mtgo.com", True, "x", 1, gap=f"{left} events on mtgo.com wouldn't load" if left > 0 else None)
        return 0

    rows = refresh.one_format(FMT, runner=runner)
    assert ran.count("fetch-mtgo") == 2 and ran.index("fetch-melee") < len(ran) - ran[::-1].index("fetch-mtgo") - 1 < ran.index("classify-decks")
    assert [t for s, _state, t in rows if s == "mtgo.com"] == ["1 events on mtgo.com wouldn't load"]
    def up_then_down(argv, env):
        if argv[0] != "fetch-mtgo":
            return 0
        ran.append(argv[0])
        events.note_status(data, "mtgo.com", len(ran) == 1, "x", 1, gap="3 events on mtgo.com wouldn't load" if len(ran) == 1 else None)
        return len(ran) - 1

    ran.clear()
    rows = refresh.one_format(FMT, runner=up_then_down)
    assert ("mtgo.com", "look", "3 events on mtgo.com wouldn't load") in rows and events.load_status(data)["mtgo.com"]["ok"]

    def down_then_up(argv, env):
        if argv[0] != "fetch-mtgo":
            return 0
        ran.append(argv[0])
        events.note_status(data, "mtgo.com", len(ran) == 2, "x", 1)
        return len(ran) != 2

    ran.clear()
    assert {s: state for s, state, _t in refresh.one_format(FMT, runner=down_then_up)} == dict.fromkeys(
        ["fetch-cards", "fetch-mtgtop8-events", "fetch-named-lists", "fetch-melee", "build-refs-from-melee", "fetch-mtgo",
         "classify-decks", "build-baseline", "update-archetypes"], "ok")  # fmt: skip
    events.note_status(data, "mtgo.com", True, "x", 1, gap=None)
    ran.clear()
    refresh.one_format(FMT, runner=lambda argv, env: ran.append(argv[0]) or 0)
    assert ran.count("fetch-mtgo") == 1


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


def test_data_check_notices_a_paper_event_counted_twice(tmp_path):
    rows = _round_robin(16)
    for tid in ("1", "2"):
        _event(tmp_path, tid, "2026-12-01", rows)
    lists = {f"u/{t}/{p}": dict(mainboard={f"{p} card": 4, "Island": 56}) for t in "12" for r in rows for p in (r[0], r[2])}
    (tmp_path / "melee_deck_cache.json").write_text(json.dumps(lists))
    pool = pools.load(str(tmp_path), FMT, SINCE)
    assert len(pool.lists) == 32 and len(data_check._counted_twice(pool)) == 1


def test_a_ledger_opponent_under_a_name_the_field_doesnt_use_is_named(tmp_path, monkeypatch):
    _mtgo(tmp_path)
    monkeypatch.setattr(format_view, "windows", lambda f, d=None: [dict(id="era", since=SINCE, label="x", why="")])
    games = [dict(format=FMT, date="2026-12-05", their_deck=d) for d in ("Red Deck", "Mystery Pile")]
    (tmp_path / "play_log.jsonl").write_text("\n".join(map(json.dumps, games)))
    assert any(s == "stale" and "Mystery Pile" in t for s, t in data_check.one_format(FMT, str(tmp_path), str(tmp_path)))


def test_the_browser_step_runs_under_the_python_that_has_playwright(monkeypatch):
    """One PC had two Pythons. The one typed by hand had no Playwright, and the run said the PC didn't."""
    known = " -V:3.14 *        C:\\Users\\P\\Python\\python.exe\n -V:3.13          C:\\Python313\\python.exe\n"
    asked = []

    def fake(argv, **kw):
        asked.append(argv)
        if argv[0] == "py":
            return type("R", (), dict(stdout=known, returncode=0))
        return type("R", (), dict(returncode=int("313" not in argv[0])))

    refresh.browser_python.cache_clear()
    monkeypatch.setattr(refresh.importlib.util, "find_spec", lambda name: None)
    monkeypatch.setattr(refresh.os, "name", "nt")
    monkeypatch.setattr(refresh.subprocess, "run", fake)
    assert refresh.browser_python() == r"C:\Python313\python.exe"
    refresh.run(["fetch-melee"], {})
    refresh.run(["classify-decks"], {})
    assert [a[0] for a in asked[-2:]] == [r"C:\Python313\python.exe", refresh.sys.executable]
    refresh.browser_python.cache_clear()


def test_a_sign_up_page_isnt_a_page_that_changed():
    from mtg_data.ingest import melee_scraper as ms

    line = "Free to Play | Open Registration | Format: Standard | {} | 32 of 32 Enrolled Players"
    assert ms.signups_only(line.format("Registration")) and ms.signups_only("Registration Only")
    assert not ms.signups_only(line.format("Ended")) and not ms.signups_only("")
