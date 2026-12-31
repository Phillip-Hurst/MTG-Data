"""4.0.0: the Format page's numbers, its server, `status`, and what setup leaves a new user with.

Names are placeholders."""

import csv
import datetime as dt
import json
import random
import threading
import urllib.error
import urllib.request
from http.server import ThreadingHTTPServer

import pytest

from mtg_data.analyze import format_view as fv
from mtg_data.analyze import pool as pools
from mtg_data.core import era, events, paths
from mtg_data.quality import status

FMT = "Standard"
TODAY = "2026-12-23"
PAIR = ["tournament_id", "tournament_name", "round", "table_num", "player1", "player1_deck", "player1_deck_url", "player2",
        "player2_deck", "player2_deck_url", "result", "winner"]  # fmt: skip
STAND = ["tournament_id", "tournament_name", "round", "rank", "player", "deck_name", "deck_url", "match_record"]


@pytest.fixture(autouse=True)
def _era(monkeypatch, tmp_path):
    monkeypatch.setattr(era, "DATA_DIR", str(tmp_path))  # build() points it at the data folder: put it back after


def _csv(path, head, rows):
    with open(path, "w", newline="", encoding="utf-8") as fh:
        w = csv.writer(fh)
        w.writerow(head)
        w.writerows(rows)


def _event(
    folder, tid, date, matches, name="Placeholder Open", players=None, ranks=None, verdict=None, quarantined=False
):
    """matches: [(player, deck, player, deck, winner's seat 1/2 or 0 for a draw)]"""
    rows = []
    for i, (p1, d1, p2, d2, won) in enumerate(matches):
        winner = {1: p1, 2: p2, 0: ""}[won]
        res = f"{winner} won 2-1-0" if winner else "1-1-0 Draw"
        rows.append([tid, name, str(i // 4 + 1), i, p1, d1, f"u/{tid}/{p1}", p2, d2, f"u/{tid}/{p2}", res, winner])
    end = ".quarantined.csv" if quarantined else ".csv"
    _csv(folder / f"melee_standard_{tid}_pairings{end}", PAIR, rows)
    if ranks:
        _csv(folder / f"melee_standard_{tid}_standings{end}", STAND,
             [[tid, name, "Round 1", 99, p, "", "", ""] for p in ranks] + [[tid, name, "Finals", i, p, "", "", "3-1-0"] for i, p in enumerate(ranks, 1)])  # fmt: skip
    events.record(str(folder), FMT, {tid: dict(name=name, date=date, players=players)})
    path = folder / "event_quarantine_standard.json"
    got = json.loads(path.read_text()) if path.exists() else {"events": []}
    got["events"].append(dict(tournament_id=tid, **(verdict or dict(verdict="ok"))))
    path.write_text(json.dumps(got))


def _round_robin(n=40, seed=1, decks=("Red Deck", "Blue Deck", "Green Deck"), edge=None, rounds=5):
    r = random.Random(seed)
    pilots = [(f"P{seed}-{i}", decks[i % len(decks)]) for i in range(n)]
    out = []
    for _ in range(rounds):
        r.shuffle(pilots)
        for a, b in zip(pilots[::2], pilots[1::2], strict=True):
            p = (edge or {}).get((a[1], b[1]), 0.5)
            out.append((*a, *b, 1 if r.random() < p else 2))
    return out


def _build(folder, **kw):
    return fv.build(FMT, str(folder), today=TODAY, **kw)


# ------------------------------------------------------------------------------------------------- the arithmetic


def test_one_pilots_streak_is_worth_less_than_many_pilots_results():
    many = fv.effective([(1, 0)] * 8 + [(0, 1)] * 4)
    streaky = fv.effective([(8, 0), (0, 4)])
    assert many[:2] == streaky[:2] == (8, 4)
    assert many[2] > 10 and streaky[2] < 4  # twelve matches, but two pilots
    lo, hi = fv.interval(*streaky)
    assert hi - lo > 1.5 * (fv.interval(*many)[1] - fv.interval(*many)[0])
    assert fv.effective([]) == (0, 0, 0.0) and fv.interval(0, 0, 0) == (0.0, 100.0)


def test_an_estimate_leans_to_the_middle_when_little_is_behind_it():
    thin, _ = fv.shrink(0.70, 10, 0.0025)
    thick, se = fv.shrink(0.70, 2000, 0.0025)
    assert 0.5 < thin < 0.53 and thick > 0.68 and se < 0.02
    assert fv.above_half(thick, se) > 0.99
    assert fv.shrink(0.9, 0, 0.0025)[0] == 0.5


def test_the_spread_is_small_when_luck_explains_it_and_large_when_it_doesnt():
    r = random.Random(4)
    luck = [(sum(r.random() < 0.5 for _ in range(200)) / 200, 200) for _ in range(30)]
    real = [(0.4 if i % 2 else 0.6, 200) for i in range(30)]
    assert fv.spread(luck) < 0.02**2 < 0.08**2 < fv.spread(real)


def test_many_tiny_decks_dont_hide_that_the_big_ones_differ():
    r = random.Random(1)
    true = [r.gauss(0.5, 0.04) for _ in range(12)]
    big = [(sum(r.random() < t for _ in range(300)) / 300, 300) for t in true]
    tiny = [(sum(r.random() < 0.5 for _ in range(8)) / 8, 8) for _ in range(60)]
    assert fv.spread(big + tiny) ** 0.5 == pytest.approx(fv.spread(big) ** 0.5, abs=0.01)


def test_a_matchup_is_guessed_from_two_strengths():
    assert fv.expected(0.5, 0.5) == pytest.approx(0.5)
    assert fv.expected(0.6, 0.4) == pytest.approx(0.692, abs=0.001)
    assert fv.expected(0.6, 0.4) + fv.expected(0.4, 0.6) == pytest.approx(1)


def test_the_ranges_hold_the_true_rate_about_as_often_as_they_say():
    """Pilots differ in skill, and each plays 6 rounds: a plain interval is too narrow here, and this one isn't."""
    r, inside, plain = random.Random(7), 0, 0
    for _ in range(400):
        by = []
        for _pilot in range(25):
            skill = 0.5 + r.choice((-0.25, 0.25))
            w = sum(r.random() < skill for _ in range(6))
            by.append((w, 6 - w))
        w, losses, n = fv.effective(by)
        lo, hi = fv.interval(w, losses, n)
        inside += lo <= 50 <= hi
        lo, hi = fv.interval(w, losses, w + losses)
        plain += lo <= 50 <= hi
    assert inside >= 0.92 * 400 and plain < inside


def test_only_colours():
    assert all(fv.only_colours(n) for n in ("Dimir", "U-B-R-G", "Mono-Red", "Four-Color", "Colorless"))
    assert not any(fv.only_colours(n) for n in ("Dimir Midrange", "Mono-Red Aggro", "Four-Color Control", "Dredge"))


def test_an_events_level_comes_from_its_name_then_its_size():
    assert pools.level_of("World Championship 32 in Atlanta, USA", 128) == "pro"
    assert pools.level_of("Regional Championship - SCG CON", 900) == "major"
    assert pools.level_of("Magic: The Gathering - Regional Championship Qualifier", 40) == "event"
    assert pools.level_of("Placeholder Cup", 250) == "major" and pools.level_of("Placeholder Cup", None) == "event"


# ------------------------------------------------------------------------------------------------- the pool


def test_share_counts_players_and_the_record_leaves_mirrors_and_draws_out(tmp_path):
    ms = _round_robin(66, rounds=4) + [("X", "Red Deck", "Y", "Red Deck", 1), ("X", "Red Deck", "Z", "Blue Deck", 0)]
    _event(tmp_path, "1", "2026-11-20", ms, players=69)
    v = _build(tmp_path)
    red = next(d for d in v["decks"] if d["name"] == "Red Deck")
    assert v["share_from"] == "players" and v["totals"]["players"] == 69
    assert red["players"] == 24 and red["share"] == round(100 * 24 / 69, 1)
    assert red["mirrors"] >= 1 and red["draws"] == 1
    assert sum(d["wins"] for d in v["decks"]) == sum(d["losses"] for d in v["decks"]) == v["totals"]["matches"]


def test_the_grid_is_two_sides_of_the_same_matches(tmp_path):
    edge = {("Red Deck", "Blue Deck"): 0.9, ("Blue Deck", "Red Deck"): 0.1}
    for t in range(4):
        _event(tmp_path, str(t), "2026-11-20", _round_robin(60, seed=t, edge=edge))
    v = _build(tmp_path)
    for a in v["grid"]:
        for b, (w, losses, p, _se) in v["grid"][a].items():
            assert v["grid"][b][a][:2] == [losses, w] and p + v["grid"][b][a][2] == pytest.approx(100, abs=0.2)
    w, losses, p, _se = v["grid"]["Red Deck"]["Blue Deck"]
    assert w > 4 * losses and 60 < p < 100 * w / (w + losses)  # moved a long way, and not all the way


def test_two_spellings_are_one_deck(tmp_path):
    ms = _round_robin(60, decks=("Mono-Green Brew", "Mono Green Brew", "Blue Deck"))
    _event(tmp_path, "1", "2026-11-20", ms)
    names = [d["name"] for d in _build(tmp_path)["decks"]]
    assert sorted(names) == ["Blue Deck", max("Mono-Green Brew", "Mono Green Brew")] and len(names) == 2


def test_the_window_decides_by_date_and_brings_back_an_event_ruled_out_only_for_its_date(tmp_path):
    early = dict(verdict="pre-era", by_date=True)
    _event(tmp_path, "1", "2026-11-20", _round_robin(40, seed=1))
    _event(tmp_path, "2", "2026-10-20", _round_robin(40, seed=2), verdict=early, quarantined=True)
    _event(tmp_path, "3", "2026-10-21", _round_robin(40, seed=3), verdict=dict(verdict="off-format"), quarantined=True)
    _event(tmp_path, "4", None, _round_robin(40, seed=4))
    now, wide = _build(tmp_path), _build(tmp_path, since="last")
    assert [e["id"] for e in now["events"]] == ["1"] and {e["id"] for e in wide["events"]} == {"1", "2"}
    assert wide["left_out"] == {"ruled out by the validator": 1} and now["undated"] == ["4"]
    assert any("no date on record" in w["text"] for w in now["warnings"])


def test_pro_and_major_events_can_be_read_alone(tmp_path):
    _event(tmp_path, "1", "2026-11-20", _round_robin(40, seed=1), name="Pro Tour Placeholder")
    _event(tmp_path, "2", "2026-11-21", _round_robin(40, seed=2), name="Store RCQ")
    assert [e["level"] for e in _build(tmp_path)["events"]] == ["event", "pro"]
    assert [e["id"] for e in _build(tmp_path, level="top")["events"]] == ["1"]


def test_top_eights_come_from_the_last_round_of_events_big_enough(tmp_path):
    ms = _round_robin(40, rounds=4)
    pilots = sorted({(m[0], m[1]) for m in ms} | {(m[2], m[3]) for m in ms}, key=lambda x: (x[1] != "Red Deck", x[0]))
    _event(tmp_path, "1", "2026-11-20", ms, ranks=[p for p, _d in pilots])
    v = _build(tmp_path)
    red = next(d for d in v["decks"] if d["name"] == "Red Deck")
    assert (red["cuts"], red["cut_of"]) == (8, 14) and v["totals"]["cut_rate"] == 20.0


def test_what_a_reader_must_know_is_said(tmp_path):
    _event(tmp_path, "1", "2026-11-20", _round_robin(40))
    events.note_status(str(tmp_path), "melee.gg", False, "melee.gg answered 400")
    texts = " ".join(w["text"] for w in _build(tmp_path)["warnings"])
    assert "melee.gg answered 400" in texts and "33 days ago" in texts and "decided matches" in texts
    empty = tmp_path / "empty"
    empty.mkdir()
    v = _build(empty)
    assert v["decks"] == [] and v["warnings"][0]["kind"] == "bad"


# ------------------------------------------------------------------------------------------- lists, one deck, a field


def _lists(folder):
    main = {"Placeholder Bolt": 4, "Placeholder Land": 20}
    mtgo = [dict(name="Challenge 32", url="m/1", date="2026-12-10", decks=[
        dict(place="1", deck="Unknown", player="ANNA", url="m/1#a", mainboard=main, sideboard={"Placeholder Duress": 2}),
        dict(place="2", deck="Unknown", player="BEN", url="m/1#b", mainboard=dict(main, **{"Placeholder Bolt": 2}))])]  # fmt: skip
    top8 = [dict(name="MTGO Challenge 32", url="t/1", date="2026-12-10", decks=[
        dict(rank="1", d_id="11", label="Izzet Aggro", player="Anna", mainboard=main)])]  # fmt: skip
    (folder / "mtgo_challenge_latest.json").write_text(json.dumps(mtgo))
    (folder / "mtgtop8_standard_events.json").write_text(json.dumps(top8))


def test_a_list_on_two_sites_counts_once_under_the_name_one_of_them_gives(tmp_path):
    _lists(tmp_path)
    v = _build(tmp_path)
    assert v["totals"]["lists"] == 2 and v["share_from"] == "lists"
    assert [d["name"] for d in v["decks"]] == ["Izzet Aggro"]
    (tmp_path / "mtgo_classifications.json").write_text(
        json.dumps({"m/1;m/1#a": dict(archetype="Izzet Fire", status="confident")})
    )
    assert [d["name"] for d in _build(tmp_path)["decks"]] == ["Izzet Fire"]  # our own name beats the broader one


def test_one_deck_up_close(tmp_path):
    _lists(tmp_path)
    (tmp_path / "mtgo_classifications.json").write_text(json.dumps(
        {f"m/1;m/1#{x}": dict(archetype="Izzet Fire", status="confident") for x in "ab"}))  # fmt: skip
    got = fv.deck(FMT, "izzet fire", _build(tmp_path), str(tmp_path))
    assert got["lists"] == 2 and got["main"][0] == dict(card="Placeholder Land", share=100, copies=20.0)
    assert got["main"][1] == dict(card="Placeholder Bolt", share=100, copies=3.0) and got["best"][0]["rank"] == 1


def test_a_field_weighs_each_matchup_by_how_often_its_met():
    grid = {a: {b: [0, 0, p, 5.0] for b, p in row.items()} for a, row in
            {"A": {"A": 50, "B": 70, "C": 30}, "B": {"A": 30, "B": 50, "C": 60}, "C": {"A": 70, "B": 40, "C": 50}}.items()}  # fmt: skip
    got = {d: p for d, p, _se in fv.against(dict(grid=grid), {"B": 30, "C": 10})}
    assert got["A"] == pytest.approx(0.75 * 70 + 0.25 * 30) and got["B"] == pytest.approx(0.75 * 50 + 0.25 * 60)


def test_the_command_prints_and_exports(tmp_path, capsys, monkeypatch):
    _event(tmp_path, "1", dt.date.today().isoformat(), _round_robin(60), name="Placeholder Öpen")
    monkeypatch.setenv("MTG_DATA_DIR", str(tmp_path))
    assert fv.main(["--format", FMT, "--csv", str(tmp_path / "out")]) == 0
    assert "Red Deck" in capsys.readouterr().out
    rows = list(csv.reader(open(tmp_path / "out" / "standard_events.csv", encoding="utf-8-sig")))
    assert rows[1][2] == "Placeholder Öpen"
    with pytest.raises(SystemExit):
        fv.main(["--since", "yesterday"])


# ------------------------------------------------------------------------------------------------- the page's server


def test_the_server_answers_the_page_and_notices_new_data(tmp_path, monkeypatch):
    from mtg_data.sim import lab_server

    _event(tmp_path, "1", "2026-11-20", _round_robin(60))
    monkeypatch.setenv("MTG_DATA_DIR", str(tmp_path))
    app = lab_server.Lab()
    httpd = ThreadingHTTPServer(("127.0.0.1", 0), lab_server.handler_for(app))
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    base = f"http://127.0.0.1:{httpd.server_address[1]}"

    def ask(path, body=None):
        head = {"Content-Type": "application/json"} if body is not None else {}
        req = urllib.request.Request(base + path, data=json.dumps(body).encode() if body is not None else None, headers=head)
        with urllib.request.urlopen(req, timeout=20) as fh:
            return fh.read()

    try:
        assert b"What to play" in ask("/format.html") and b"boot()" in ask("/format.js") and ask("/format.css")
        assert b'href="format.html"' in ask("/")
        first = json.loads(ask("/api/format-view", {"format": FMT}))
        assert first["totals"]["events"] == 1
        assert json.loads(ask("/api/format-deck", {"format": FMT, "name": "Red Deck"}))["name"] == "Red Deck"
        _event(tmp_path, "2", "2026-11-21", _round_robin(60, seed=2))
        assert json.loads(ask("/api/format-view", {"format": FMT}))["totals"]["events"] == 2
        with pytest.raises(urllib.error.HTTPError):
            ask("/api/format-deck", {"format": FMT})
    finally:
        httpd.shutdown()
        httpd.server_close()


# ------------------------------------------------------------------------------------------------- status and setup


def test_status_says_what_is_broken_and_what_is_old(tmp_path):
    today = dt.date(2026, 12, 23)
    got = dict((t.split(":")[0].split(",")[0], s) for s, t in status.one_format(FMT, str(tmp_path), today))
    assert got["No card pool"] == "stale" and got["No decklists on disk"] == "broken"
    (tmp_path / "card_pool_standard.json").write_text(json.dumps(dict(fetched="2026-12-20T00:00:00+00:00", count=5000)))
    _event(tmp_path, "1", "2026-11-22", _round_robin(8))
    (tmp_path / "event_quarantine_standard.json").unlink()
    _lists(tmp_path)
    events.note_status(str(tmp_path), "melee.gg", False, "melee.gg answered 400")
    rows = status.one_format(FMT, str(tmp_path), today)
    by = {t.split(":")[0]: s for s, t in rows}
    assert by == {
        "Era": "ok",
        "Card pool": "ok",
        "melee.gg": "broken",
        "Paper results": "stale",
        "The scraped events were never validated": "broken",
        "Published lists": "ok",
    }
    # melee.gg has answered and has nothing newer, and MTGO's records are fresh: there's nothing to go and do
    events.note_status(str(tmp_path), "melee.gg", True, "nothing new")
    path = tmp_path / "scrape_status.json"
    path.write_text(path.read_text().replace(dt.date.today().isoformat(), today.isoformat()))
    store = tmp_path / "mtgo_challenge_latest.json"
    ev = dict(json.loads(store.read_text())[0], players=2, bracket=[])
    for d in ev["decks"]:
        d.update(wins=1, losses=1)
    store.write_text(json.dumps([ev]))
    by = {t.split(":")[0]: s for s, t in status.one_format(FMT, str(tmp_path), today)}
    assert by["MTGO results"] == "ok" and by["Paper results"] == "ok"


def test_setup_keeps_earlier_formats_and_leaves_the_checkout_able_to_find_them(tmp_path, monkeypatch):
    import setup_workspace as sw

    repo, root = tmp_path / "checkout", tmp_path / "MTG Data"
    repo.mkdir()
    root.mkdir()
    monkeypatch.setattr(sw, "REPO_DIR", str(repo))
    for fmt in ("Standard", "Modern"):
        d = root / fmt / "scrapes"
        d.mkdir(parents=True)
        sw.write_manifest(str(root), {fmt: dict(root=str(root / fmt), scrapes=str(d), insights=str(root / fmt))})
    assert set(json.loads((root / "mtg_workspace.json").read_text())["formats"]) == {"Standard", "Modern"}
    monkeypatch.chdir(repo)
    monkeypatch.delenv("MTG_DATA_DIR", raising=False)
    assert paths.resolve_data_dir("Standard", str(repo)) == str(root / "Standard" / "scrapes")


def test_events_on_file_arent_fetched_again(tmp_path, monkeypatch, capsys):
    from mtg_data.ingest import fetch_mtgtop8_events as fe

    asked = []
    monkeypatch.setenv("MTG_DATA_DIR", str(tmp_path))
    monkeypatch.setenv("MTG_OUTPUT_DIR", str(tmp_path))
    monkeypatch.setattr(fe, "fetch", lambda url: asked.append(url) or "")
    monkeypatch.setattr(
        fe, "list_events", lambda code, meta, known: ("x", [dict(e_id="1", name="A", date="2026-12-01", date_raw="")])
    )
    (tmp_path / "mtgtop8_standard_events.json").write_text(
        json.dumps([dict(e_id="1", name="A", date="2026-12-01", decks=[dict(d_id="9", mainboard={"X": 4}, sideboard={})])])
    )
    monkeypatch.setattr("sys.argv", ["x", "--format", "Standard"])
    assert fe.main() == 0 and not asked and "Nothing new" in capsys.readouterr().out
    path, row = tmp_path / "mtgtop8_standard_events.json", dict(d_id="9", rank="1", player="P", label="Deck", mainboard={"X": 4})
    path.write_text(json.dumps([dict(e_id="1", name="A", date="2026-12-01", decks=[row])]))
    assert fe.main() == 1 and asked  # one from before 4.2.0, whose sideboard was thrown away, is asked for again
    assert "The copy on file stays" in capsys.readouterr().out
    assert json.loads(path.read_text())[0]["decks"] == [row]  # and a site that's down takes nothing away
    monkeypatch.setattr(fe, "parse_event", lambda page: (8, [dict(d_id="9", rank="1", player="P", label="Deck")]))
    for answer in ("", "<html>Too many requests</html>"):  # the page came, and the list didn't
        monkeypatch.setattr(fe, "fetch", lambda url, answer=answer: answer)
        fe.main()
        assert json.loads(path.read_text())[0]["decks"] == [row]
    monkeypatch.setattr(fe, "fetch", lambda url: "4 X\nSideboard\n2 Y")
    fe.main()
    assert json.loads(path.read_text())[0]["decks"] == [dict(row, sideboard={"Y": 2})]


def test_events_that_dropped_off_the_first_page_are_still_found(monkeypatch):
    from mtg_data.ingest import fetch_mtgtop8_events as fe

    def page(first, last, title):
        row = "<tr><td><a href=event?e={0}&f=ST>Open {0}</a></td><td class=S12>29/12/26</td></tr>"
        major = "LAST MAJOR EVENTS" + row.format(999)
        return major + title + "".join(row.format(n) for n in range(first, last, -1))

    pages = {"1": page(100, 80, "LAST 20 EVENTS"), "2": page(80, 60, "Events 21 to 40"), "3": page(60, 40, "Events 41 to 60")}
    asked = []
    monkeypatch.setattr(fe, "fetch", lambda url: asked.append(url) or pages.get(url.partition("&cp=")[2] or "1", ""))
    ids = lambda **kw: [e["e_id"] for e in fe.list_events("ST", None, delay=0, **kw)[1]]  # noqa: E731
    assert len(ids()) == 20 and len(asked) == 1, "a first fill reads the newest page"
    assert ids(known={"95": {}}) == [str(n) for n in range(100, 80, -1)], "one that's on file is on the first page"
    assert len(ids(known={"70": {}})) == 40 and len(ids(known={"3": {}})) == 60, "it goes back to what it has, or to the end"
    assert "999" not in ids(known={"3": {}})
    asked.clear()
    assert len(fe.list_events("cEDH", "263", delay=0)[1]) == 60 and asked[1].endswith("f=cEDH&meta=263&cp=2")


# ------------------------------------------------------------------------------------ the lab in a young era


class _Index:
    """Just enough of cardpool.Index: every name is a card, and one has been banned."""

    atomic = {
        n: [dict(colorIdentity=["R"], legalities=dict(standard="Banned" if n == "Banned Card" else "Legal"))]
        for n in [f"Card {i}" for i in range(12)] + ["Banned Card"]
    }

    def resolve(self, name):
        return name if name in self.atomic else None


def _lab_lists(folder, rows):
    """rows: (date, deck, copies of the list, cards)."""
    decks = {}
    n = 0
    for date, deck, k, cards in rows:
        for _ in range(k):
            n += 1
            decks.setdefault(date, []).append(
                dict(d_id=n, label=deck, player=f"P{n}", mainboard={c: 4 for c in cards}, sideboard={})
            )
    events = [dict(event_id=str(i), date=d, url=f"e/{i}", decks=v) for i, (d, v) in enumerate(decks.items())]
    (folder / "mtgtop8_standard_events.json").write_text(json.dumps(events), encoding="utf-8")


PROF = dict(name="Standard", commander=False, legality="standard")


def test_the_lab_borrows_older_lists_when_the_era_has_no_field(tmp_path):
    from mtg_data.sim import opponents

    rows = [("2026-11-01", f"Deck {i}", 3, [f"Card {i}"]) for i in range(9)]
    rows += [("2026-11-01", "Banned Deck", 5, ["Banned Card"]), ("2026-12-01", "Deck 1", 3, ["Card 1"])]
    rows += [("2026-06-01", "Ancient Deck", 9, ["Card 11"])]
    _lab_lists(tmp_path, rows)
    pools, report, since, note = opponents.load_current(PROF, str(tmp_path), _Index(), "2026-11-30", top=30)
    assert len(pools) == 9 and "Banned Deck" not in pools and "Ancient Deck" not in pools
    assert since == "2026-10-05" and report["skipped"]["a card that is no longer legal"] == 5
    assert note.startswith("Only 1 deck has 3+ lists since") and "2026-10-05" in note


def test_the_lab_stays_in_the_era_when_it_has_a_field(tmp_path):
    from mtg_data.sim import opponents

    rows = [("2026-12-01", f"Deck {i}", 3, [f"Card {i}"]) for i in range(8)]
    _lab_lists(tmp_path, rows + [("2026-11-01", "Old Deck", 9, ["Card 9"])])
    pools, _r, since, note = opponents.load_current(PROF, str(tmp_path), _Index(), "2026-11-30", top=30)
    assert len(pools) == 8 and "Old Deck" not in pools and since == "2026-11-30" and note == ""


def test_the_lab_says_nothing_when_there_is_nothing_older(tmp_path):
    from mtg_data.sim import opponents

    _lab_lists(tmp_path, [("2026-12-01", "Deck 1", 3, ["Card 1"])])
    pools, _r, since, note = opponents.load_current(PROF, str(tmp_path), _Index(), "2026-11-30", top=30)
    assert list(pools) == ["Deck 1"] and since == "2026-11-30" and note == ""


# --------------------------------------------------------------------------------- an event that drafts part of the day


def _mixed_event(constructed_name="Placeholder Midrange"):
    """12 players, 3 draft rounds and 4 Constructed ones. A third register a draft deck, named by colours."""
    rows = []
    for rnd in range(1, 8):
        for t in range(6):
            row = dict(round=str(rnd), result="", winner=f"P{t}")
            for side, who in (("player1", t), ("player2", t + 6)):
                draft = rnd <= 3
                named = not draft or who % 3 == 0
                row[side] = f"P{who}"
                row[f"{side}_deck"] = ("Boros" if draft else constructed_name) if named else ""
                row[f"{side}_deck_url"] = f"d/{'draft' if draft else 'main'}{who}" if named else ""
            rows.append(row)
    return rows


def test_draft_rounds_carry_no_deck():
    from mtg_data.core import stats

    rows = _mixed_event()
    table = [dict(player="P1", deck_name="", deck_url=""), dict(player="P2", deck_name="Kept", deck_url="u")]
    assert stats.settle_decks(rows, table) == {"1", "2", "3"}
    assert not any(r["player1_deck"] or r["player2_deck_url"] for r in rows if r["round"] in "123")
    assert all(r["player1_deck"] == "Placeholder Midrange" for r in rows if r["round"] in "4567")
    assert table[0]["deck_name"] == "Placeholder Midrange" and table[1]["deck_name"] == "Kept"
    assert stats.settle_decks(rows, table) in ({"1", "2", "3"}, set())  # and doing it twice changes nothing
    assert table[0]["deck_url"] == "d/main1"


def test_an_event_that_names_every_deck_by_colour_is_not_a_draft():
    from mtg_data.core import stats

    assert stats.draft_rounds(_mixed_event("Dimir")) == set()


def test_rounds_named_by_colour_with_the_same_lists_are_not_a_draft():
    from mtg_data.core import stats

    rows = _mixed_event()
    for r in rows:
        for side in ("player1", "player2"):
            r[f"{side}_deck_url"] = f"d/main{r[side]}"
    assert stats.draft_rounds(rows) == set()


# -------------------------------------------------------------------------- lists nobody named, and the references


def _named_list(name, player, cards):
    return pools.Decklist(name, "2026-12-10", "Challenge", "1", player, f"m/{player}", {c: 4 for c in cards}, {})


DECK_A, DECK_B = [f"A{i}" for i in range(10)], [f"B{i}" for i in range(10)]


def test_an_unnamed_list_takes_the_closest_named_lists_name():
    lists = [_named_list("Deck A", f"a{i}", DECK_A) for i in range(3)]
    lists += [_named_list("Deck B", f"b{i}", DECK_B) for i in range(3)]
    lists += [
        _named_list(None, "near", DECK_A[:8] + ["X", "Y"]),  # 80% the same cards
        _named_list("Izzet", "vague", DECK_B),  # colours only
        _named_list(None, "far", DECK_A[:7] + ["X", "Y", "Z"]),  # 70%: not close enough
        _named_list(None, "between", DECK_A[:5] + DECK_B[:5]),
    ]
    out, named, agrees = pools.by_likeness(lists)
    assert [x[0] for x in out[6:]] == ["Deck A", "Deck B", None, None]
    assert named == 2 and agrees == (100, 100)
    # The classifier reads its names from the cards too, so agreeing with those says nothing. A loner can't be named at all.
    lists[0] = lists[0]._replace(name="Deck B", ours=True)
    lists.append(_named_list("Deck C", "alone", [f"C{i}" for i in range(10)]))
    assert pools.by_likeness(lists)[2] == (100, 83)


def test_a_pilots_own_other_list_does_not_name_a_deck():
    lists = [_named_list("Deck A", "anna", DECK_A), _named_list(None, "Anna", DECK_A)]
    assert pools.by_likeness(lists)[1] == 0


def test_melee_lists_help_name_and_commanders_need_no_help(tmp_path):
    _event(tmp_path, "1", "2026-12-10", [("Cara", "Deck A", "Dan", "Deck B", 1)])
    cache = {"u/1/Cara": dict(mainboard={c: 4 for c in DECK_A})}
    (tmp_path / "melee_deck_cache.json").write_text(json.dumps(cache))
    mtgo = dict(name="League", url="m/1", date="2026-12-10", decks=[
        dict(place="1", deck="Unknown", player="ben", url="m/1#b", mainboard={c: 4 for c in DECK_A}, commanders=["Placeholder"])])  # fmt: skip
    (tmp_path / "mtgo_5-0_latest.json").write_text(json.dumps([mtgo]))
    got = {x.player: x for x in pools.load(str(tmp_path), FMT, "2026-12-01").lists}
    assert got["ben"].name == "Deck A" and got["ben"].likeness and got["Cara"].site == "melee"


def test_partners_are_one_deck_in_either_order(tmp_path):
    def event(i, pair):
        deck = dict(d_id=str(i), label="", player=f"P{i}", commanders=pair, mainboard={"Card": 1})
        return dict(event_id=str(i), date="2026-12-10", url=f"e/{i}", decks=[deck])

    pairs = [["Placeholder Kraum", "Placeholder Yoshi"], ["Placeholder Yoshi", "Placeholder Kraum"]]
    (tmp_path / "mtgtop8_duel-commander_events.json").write_text(json.dumps([event(i, p) for i, p in enumerate(pairs)]))
    got = pools.load(str(tmp_path), "Duel Commander", "2026-12-01").lists
    assert [x.name for x in got] == ["Placeholder Kraum + Placeholder Yoshi"] * 2


def test_the_cap_on_lists_counts_this_eras_only():
    """Ten Selesnya Landfall lists from the last set on file, twenty in this one, and none was fetched."""
    from mtg_data.classify import build_refs_from_melee as br

    cache = {f"old{i}": dict(archetype="Deck A", mainboard={"Card": 4}) for i in range(10)}
    cache["new0"] = dict(archetype="Deck A", mainboard={"Card": 4})
    urls = {f"new{i}": dict(archetype="Deck A", player=f"P{i}", tournament="T") for i in range(20)}
    assert len(br.prioritize_urls(urls, cache, 10)) == 9
    colours = {f"c{i}": dict(archetype="Mono-Red", player="P", tournament="T") for i in range(30)}
    assert len(br.prioritize_urls(colours, {}, 10)) == 30, "a name like that says nothing, so every list is read"


def test_another_formats_decks_dont_get_standards_names():
    from mtg_data.core import stats

    with stats.naming("Standard"):
        assert stats.normalize("Izzet") == "Izzet Spellementals"
    with stats.naming("Modern"):
        assert stats.normalize("Izzet") == "Izzet" and stats.normalize("Jund Aggro") == "Jund Aggro"
        assert stats.normalize("Dimir  control") == "Dimir Control", "a spelling is a spelling anywhere"
    assert stats.normalize("Izzet") == "Izzet Spellementals", "and it's over when it's over"


def test_a_paper_deck_with_only_colours_for_a_name_is_what_its_cards_say(tmp_path):
    """melee.gg calls Premodern's Goblins "Mono-Red", and its record went under that."""
    goblins, other = ({f"{tag} {i}": 4 for i in range(15)} for tag in ("Goblin", "Wizard"))
    lists = [dict(url=f"t{i}", d_id=f"t{i}", player=f"E{i}", label="Goblins", mainboard=goblins, sideboard={}, rank="1") for i in range(4)]
    (tmp_path / "mtgtop8_standard_events.json").write_text(json.dumps([dict(url="x", e_id="1", name="Open", date="2026-11-20", decks=lists)]))
    pairs = [("Ann", "Mono-Red", "Bob", "Wizard Deck", 1), ("Cat", "Mono-Red", "Dee", "Wizard Deck", 1), ("Eve", "Mono-Red", "Fay", "Wizard Deck", 2)]
    _event(tmp_path, "7", "2026-11-20", pairs)
    cache = {}
    for a, _x, b, _y, _w in pairs:
        cache[f"u/7/{a}"], cache[f"u/7/{b}"] = (dict(archetype=n, player=p, mainboard=m, sideboard={}) for n, p, m in (("Mono-Red", a, goblins), ("Wizard Deck", b, other)))
    cache["u/7/Eve"]["mainboard"] = {}  # one nobody could read keeps the name it had
    (tmp_path / "melee_deck_cache.json").write_text(json.dumps(cache))
    v = _build(tmp_path, since="2026-11-10", every=True)
    got = {d["name"]: (d["wins"], d["losses"]) for d in v["decks"]}
    assert got["Goblins"] == (2, 0) and got["Mono-Red"] == (0, 1)


def test_a_reference_from_this_era_replaces_one_resting_on_more_old_lists():
    from mtg_data.classify import refs_store

    old = {"Deck A": dict(refs_store.make_entry({"Old Card": 4}, decks=40), requires=["Old Card"], excludes=["Other"]),
           "Deck P": refs_store.make_entry({"Pinned Card": 4}, decks=1, pinned=True)}  # fmt: skip
    new = {n: refs_store.make_entry({"New Card": 4}, decks=3, era="2026-11-10") for n in old}
    merged, report = refs_store.merge(old, new)
    assert merged["Deck A"]["mainboard"] == {"New Card": 4}
    assert merged["Deck A"]["excludes"] == ["Other"] and "requires" not in merged["Deck A"]  # the card rotated out
    assert report["kept_pinned"] == ["Deck P"]
    again, _r = refs_store.merge(merged, {"Deck A": refs_store.make_entry({"Old Card": 4}, decks=90)})
    assert again["Deck A"]["mainboard"] == {"New Card": 4}  # and old lists can't take it back


def test_status_notices_a_pool_judged_for_the_last_era(tmp_path, monkeypatch):
    monkeypatch.setattr(status.mtg_era, "resolve_era", lambda fmt: dict(start_str="2026-11-10", label="Now"))
    report = dict(
        validated="2026-11-01T09:00:00", window_start="2026-09-29", events=[dict(verdict="ok"), dict(verdict="variant")]
    )
    path = tmp_path / "event_quarantine_standard.json"
    path.write_text(json.dumps(report))
    [(state, text)] = status._judged(str(tmp_path), FMT)
    assert state == "broken" and "2026-09-29" in text and "validate-events" in text
    path.write_text(json.dumps(dict(report, window_start="2026-11-10")))
    assert status._judged(str(tmp_path), FMT) == [("ok", "Validated 2026-11-01: 1 of 2 events count")]


def test_an_old_reference_does_not_rename_a_deck_this_era_has_its_own_reference_for():
    from mtg_data.classify import deck_labels, refs_store

    main = {f"C{i}": 4 for i in range(15)}
    refs = {
        "Deck Old": refs_store.make_entry({f"C{i}": 4 for i in range(13)}, decks=12),
        "Deck New": refs_store.make_entry(
            {**{f"C{i}": 4 for i in range(12)}, "D1": 4, "D2": 4}, decks=10, era="2026-11-10"
        ),
    }
    cache = {"u": dict(archetype="Deck New", mainboard=main), "v": dict(archetype="Deck Typo", mainboard=main)}

    def name(refs, url):
        return deck_labels.Resolver("", cache=cache, overrides={}, refs=refs).resolve(url).name

    assert name(refs, "u") == "Deck New"  # the player's name stands
    assert name(refs, "v") == "Deck Old"  # a name nobody has a reference for is still corrected
    assert name({k: {x: y for x, y in v.items() if x != "era"} for k, v in refs.items()}, "u") == "Deck Old"
