"""The one pool every reader shares: what counts for what, one name per deck and per card, and the server in front of it.

Names are placeholders, except the cards whose MTGO names differ from their paper ones."""

import datetime as dt
import json
import os
import random
import threading
import urllib.error
import urllib.request
from collections import Counter
from http.server import ThreadingHTTPServer

import pytest

from mtg_data.analyze import card_use
from mtg_data.analyze import format_view as fv
from mtg_data.analyze import pool as pools
from mtg_data.core import cardnames, era
from mtg_data.core.paths import CONFIG_DIR
from mtg_data.sim import cardpool, opponents

FMT, SINCE = "Standard", "2026-12-01"


@pytest.fixture(autouse=True)
def _era(monkeypatch, tmp_path):
    monkeypatch.setattr(era, "DATA_DIR", str(tmp_path))


def _cards(tag, k=15):
    return {f"Placeholder {tag}{i}": 4 for i in range(k)}


def _challenge(n, listed, url="m/1", bracket=(), date="2026-12-10", decks=("Red Deck", "Blue Deck")):
    """An MTGO event of n players with the best `listed` of them published, and its classifier rows."""
    rows, names = [], {}
    for i in range(listed):
        name = decks[i % len(decks)]
        rows.append(dict(place=str(i + 1), deck="Unknown", player=f"P{i}", url=f"{url}#{i}", wins=5 - i % 6, losses=i % 6,
                         mainboard=_cards(name[0]), sideboard={"Placeholder Side": 15}))  # fmt: skip
        names[f"{url};{url}#{i}"] = dict(archetype=name, status="confident")
    ev = dict(name="Challenge 32", url=url, date=date, players=n, event_type="challenge", decks=rows,
              bracket=[dict(winner=a, loser=b, games=[2, 1]) for a, b in bracket])  # fmt: skip
    return ev, names


def _write(folder, *events):
    names = {}
    for _ev, got in events:
        names.update(got)
    (folder / "mtgo_challenge_latest.json").write_text(json.dumps([ev for ev, _n in events]))
    (folder / "mtgo_classifications.json").write_text(json.dumps(names))


# ------------------------------------------------------------------------------------------------- MTGO results


def test_a_whole_mtgo_event_gives_records_and_its_bracket_only_matchups(tmp_path):
    _write(tmp_path, _challenge(30, 30, bracket=[("P0", "P1"), ("P0", "P2")]))
    p = pools.load(str(tmp_path), FMT, SINCE)
    assert len(p.entries) == 30 and len(p.records) == 30 and p.matches == []
    assert [m[3:] for m in p.bracket] == [("Red Deck", "P1", "Blue Deck", "p1"), ("Red Deck", "P2", "Red Deck", "mirror")]
    v = fv.build(FMT, str(tmp_path), since=SINCE, today="2026-12-20")
    red = next(d for d in v["decks"] if d["name"] == "Red Deck")
    assert [red["wins"], red["losses"]] == red["mtgo"] == [45, 30] and red["paper"] == [0, 0]  # the bracket isn't added again
    assert v["grid"]["Red Deck"]["Blue Deck"][:2] == [1, 0]


def test_the_top_32_of_a_larger_event_gives_no_records(tmp_path):
    """Only the best third of the field is on file: their records would flatter every deck."""
    _write(tmp_path, _challenge(96, 32, bracket=[("P0", "P1")]))
    p = pools.load(str(tmp_path), FMT, SINCE)
    assert not p.entries and not p.records and not p.bracket and len(p.matches) == 1
    assert pools.field(p)[1] == "lists" and not p.events["m/1"]["whole"]


def test_a_reader_can_ask_for_one_source(tmp_path):
    from test_format_view import _event, _round_robin

    _write(tmp_path, _challenge(30, 30))
    _event(tmp_path, "1", "2026-12-10", _round_robin(40), name="Placeholder Cup", players=40)
    _event(tmp_path, "2", "2026-12-11", _round_robin(40, seed=2), name="Placeholder Regional Championship", players=300)
    seen = {s: {e["level"] for e in pools.load(str(tmp_path), FMT, SINCE, source=s).events.values()} for s in pools.SOURCES}
    assert seen == {"all": {"event", "major", "mtgo"}, "paper": {"event", "major"}, "top": {"major"}, "mtgo": {"mtgo"}}


# ------------------------------------------------------------------------------------------------- one name each


class _Index:
    atomic = Counter()

    def __init__(self, names):
        self.atomic = {n: [dict(legalities=dict(standard="Legal"), colorIdentity=[])] for n in names}

    def resolve(self, name):
        return name if name in self.atomic else None


def test_the_lab_and_the_page_call_every_deck_the_same_thing(tmp_path):
    """13 of the 28 Standard decks on the page weren't in the lab's list under any name, before both read one pool."""
    ev, names = _challenge(30, 30, decks=("Red Deck", "Mono Blue Combo", "Izzet"))
    for i, key in enumerate(names):  # a deck spelled two ways, one named by colours only, and lists nobody named
        if names[key]["archetype"] == "Mono Blue Combo" and i > 14:
            names[key]["archetype"] = "Mono-Blue Combo"
        if names[key]["archetype"] == "Red Deck" and i > 14:
            names[key] = dict(status="unknown")
    _write(tmp_path, (ev, names))
    page = {d["name"]: d["share"] for d in fv.build(FMT, str(tmp_path), since=SINCE, today="2026-12-20")["decks"]}
    prof = dict(name=FMT, commander=False, legality="standard")
    cards = {c for d in ev["decks"] for c in d["mainboard"]}
    lab, _report = opponents.load_pools(prof, str(tmp_path), _Index(cards), since=SINCE, top=30)
    assert set(lab) == set(page) and len(page) == 3
    assert {k: v["share"] for k, v in lab.items()} == pytest.approx(page, abs=0.1)


def test_what_is_played_now_is_not_what_was_played_at_the_start(tmp_path):
    """A big event at a set's release fills its window: the page and the lab both start from the last two weeks instead."""
    first = _challenge(200, 200, url="m/1", date="2026-12-01", decks=("Early Deck",))
    last = _challenge(300, 300, url="m/2", date="2026-12-20", decks=("Late Deck", "Red Deck"))
    _write(tmp_path, first, last)
    v = fv.build(FMT, str(tmp_path), since=SINCE, today="2026-12-20")
    by = {d["name"]: d for d in v["decks"]}
    assert v["now"] == dict(since="2026-12-07", n=300, before=200, of="players")
    assert by["Early Deck"]["share"] == 40 and by["Early Deck"]["now"] == 0 and by["Early Deck"]["move"] == -100
    assert by["Late Deck"]["now"] == 50 and by["Late Deck"]["move"] == 50 and by["Late Deck"]["told"]
    assert by["Early Deck"]["late"] == [0, 0] and by["Early Deck"]["wins"]  # 200 matches, and none of them lately
    assert by["Late Deck"]["late"] == [by["Late Deck"]["wins"], by["Late Deck"]["losses"]]
    assert v["totals"]["players"] == 500 and v["totals"]["people"] == 300  # the same people, twice
    prof = dict(name=FMT, commander=False, legality="standard")
    cards = {c for ev, _n in (first, last) for d in ev["decks"] for c in d["mainboard"]}
    lab, _report = opponents.load_pools(prof, str(tmp_path), _Index(cards), since=SINCE, top=30)
    assert {k: x["share"] for k, x in lab.items()} == {"Late Deck": 50, "Red Deck": 50, "Early Deck": 0}


def test_league_lists_dont_count_toward_a_share_when_there_are_others(tmp_path):
    """MTGO prints the 5-0 lists that differ from each other, so counting them counts variety."""
    ev, names = _challenge(400, 120, decks=("Red Deck",))
    league, more = _challenge(400, 50, url="m/9", decks=("Blue Deck",))
    league["name"] = "Standard League"
    _write(tmp_path, (ev, names), (league, more))
    p = pools.load(str(tmp_path), FMT, SINCE)
    assert pools.field(p)[0] == {"Red Deck": 120} and pools.now(p)["share"] == {"Red Deck": 100}
    ev["decks"] = ev["decks"][:40]
    _write(tmp_path, (ev, names), (league, more))
    assert pools.field(pools.load(str(tmp_path), FMT, SINCE))[0] == {"Red Deck": 40, "Blue Deck": 50}  # too few without them


def test_mtgos_name_for_a_card_is_the_papers():
    assert cardnames.paper("Kavaero, Mind-Bitten") == "Superior Spider-Man"
    assert cardnames.paper("detect intrusion") == "Spider-Sense" and cardnames.paper("Opt") == "Opt"
    assert cardnames.board({"Kavaero, Mind-Bitten": 2, "Superior Spider-Man": 1}) == {"Superior Spider-Man": 3}
    index = cardpool.Index({"Superior Spider-Man": [dict(name="Superior Spider-Man")]})
    assert index.resolve("Kavaero, Mind-Bitten") == "Superior Spider-Man"  # a list pasted from MTGO


def test_a_stored_list_is_read_under_paper_names(tmp_path):
    ev, names = _challenge(30, 30)
    for d in ev["decks"]:
        d["mainboard"]["Kavaero, Mind-Bitten"] = 4
    _write(tmp_path, (ev, names))
    p = pools.load(str(tmp_path), FMT, SINCE)
    assert all("Superior Spider-Man" in x.main for x in p.lists)
    assert "Superior Spider-Man" in {c["card"] for c in card_use.table(FMT, p, str(tmp_path))["cards"]}


def test_decks_that_share_their_cards_under_two_names_are_counted_as_one(tmp_path):
    ev, names = _challenge(30, 30, decks=("Temur Aggro", "Temur Prowess", "Blue Deck"))
    _write(tmp_path, (ev, names))
    v = fv.build(FMT, str(tmp_path), since=SINCE, today="2026-12-20")
    assert len(v["merged"]) == 1 and set(v["merged"]) | set(v["merged"].values()) == {"Temur Aggro", "Temur Prowess"}
    assert not v["alike"] and len(v["decks"]) == 2


# ------------------------------------------------------------------------------------------------- what a reader is told


def test_a_file_that_wont_open_is_not_an_empty_one(tmp_path):
    _write(tmp_path, _challenge(30, 30))
    (tmp_path / "mtgtop8_standard_events.json").write_text('[{"cut off')
    v = fv.build(FMT, str(tmp_path), since=SINCE, today="2026-12-20")
    assert v["unreadable"] == ["mtgtop8_standard_events.json"]
    assert v["warnings"][0]["kind"] == "bad" and "mtgtop8_standard_events.json" in v["warnings"][0]["text"]


@pytest.mark.parametrize("name", ["event_quarantine_standard.json", "melee_events_standard.json", "archetype_refs.json"])
def test_a_damaged_index_costs_the_paper_results_and_says_so(tmp_path, name):
    """Truncated, each of these used to change the numbers in silence: a quarantined event came back in, or every paper
    result went. Without them nobody can say which events belong, so none are counted."""
    from test_format_view import _event, _round_robin

    _event(tmp_path, "1", "2026-12-10", _round_robin(40))
    assert fv.build(FMT, str(tmp_path), since=SINCE, today="2026-12-20")["totals"]["paper"]["events"] == 1
    (tmp_path / name).write_text('{"events": [{"tour')
    v = fv.build(FMT, str(tmp_path), since=SINCE, today="2026-12-20")
    assert v["totals"]["paper"]["events"] == 0 and v["unreadable"] == [name]
    assert [w["kind"] for w in v["warnings"][:2]] == ["bad", "bad"]


def test_a_quarantined_file_stays_out_when_its_verdict_is_lost(tmp_path):
    from test_format_view import _event, _round_robin

    _event(tmp_path, "1", "2026-12-10", _round_robin(40))
    _event(tmp_path, "2", "2026-12-11", _round_robin(40, seed=2), verdict=dict(verdict="variant"), quarantined=True)
    (tmp_path / "event_quarantine_standard.json").unlink()
    v = fv.build(FMT, str(tmp_path), since=SINCE, today="2026-12-20")
    assert [e["id"] for e in v["events"]] == ["1"] and v["left_out"] == {"ruled out by the validator": 1}
    assert v["never_validated"] == 1 and any("never checked" in w["text"] for w in v["warnings"])


def test_a_pairings_file_with_garbage_in_it_is_named(tmp_path):
    from test_format_view import _event, _round_robin

    _event(tmp_path, "1", "2026-12-10", _round_robin(40))
    (tmp_path / "melee_standard_1_pairings.csv").write_bytes(b"tournament_id,round\xff\xfe\x00\x00")
    assert fv.build(FMT, str(tmp_path), since=SINCE, today="2026-12-20")["unreadable"] == ["melee_standard_1_pairings.csv"]


def test_a_deck_has_one_name_whatever_window_is_asked_for(tmp_path):
    """Lists are named after their own era's. Named after the window's, 68 of 483 MTGO records changed decks when a reader
    widened it from one era to two."""
    (tmp_path / "set_releases.json").write_text(json.dumps(dict(sets=[
        dict(name="Placeholder Old", code="PH1", release_date="2027-01-01"), dict(name="Placeholder New", code="PH2", release_date="2027-03-01")])))  # fmt: skip
    early, late = [_challenge(30, 30, url=u, date=d, decks=(n,)) for u, d, n in
                   (("m/1", "2027-02-10", "Old Name"), ("m/2", "2027-03-10", "New Name"))]  # fmt: skip
    for ev, names in (early, late):
        for d in ev["decks"]:
            d["mainboard"] = _cards("Same")
        for key in list(names)[20:]:
            del names[key]
    _write(tmp_path, early, late)

    def named(since):
        return {r[0]: r[2] for r in pools.load(str(tmp_path), FMT, since).records}

    assert named("2027-01-01") == {"m/1": "Old Name", "m/2": "New Name"} and named("2027-03-01") == {"m/2": "New Name"}
    assert named("2027-03-05") == {"m/2": "New Name"}


def test_two_runs_can_write_one_store_at_once(tmp_path):
    from mtg_data.core import store

    path = str(tmp_path / "s.json")
    jobs = [threading.Thread(target=lambda k=k: [store.write(path, [k] * 2000) for _ in range(40)]) for k in range(4)]
    for j in jobs:
        j.start()
    for j in jobs:
        j.join()
    assert len(store.read(path, [])) == 2000 and os.listdir(tmp_path) == ["s.json"]


def test_old_results_are_still_offered_when_the_format_has_changed_since():
    """Duel Commander's 1,697 matches ended the week before the first window on the page, which offered no way to them."""
    ids = [w["id"] for w in fv.windows("Duel Commander")]
    ships = json.load(open(os.path.join(CONFIG_DIR, "real_results_duel-commander.json"), encoding="utf-8"))
    assert ids[-1] == ships["from"] or any(w["since"] <= ships["to"] for w in fv.windows("Duel Commander"))


def test_the_list_to_test_against_is_a_real_one(tmp_path):
    ev, names = _challenge(30, 30, decks=("Red Deck",))
    ev["decks"][0]["mainboard"] = _cards("Odd")
    _write(tmp_path, (ev, names))
    v = fv.build(FMT, str(tmp_path), since=SINCE, today="2026-12-20")
    st = fv.deck(FMT, "Red Deck", v, str(tmp_path))["stock"]
    assert st["of"] == 30 and st["main"] == _cards("R") and st["player"] != "P0"
    back = cardpool.parse_decklist(st["text"])
    assert back["main"] == st["main"] and back["side"] == st["side"]


def test_the_cards_table_counts_lists_and_waits_for_enough_to_call_a_change(tmp_path):
    _write(tmp_path, _challenge(30, 30))
    got = card_use.table(FMT, pools.load(str(tmp_path), FMT, SINCE), str(tmp_path))
    by = {c["card"]: c for c in got["cards"]}
    assert by["Placeholder R0"]["main"] == 50 and by["Placeholder R0"]["decks"] == [dict(name="Red Deck", plays=100)]
    assert by["Placeholder Side"]["side"] == 100 and by["Placeholder Side"]["main"] == 0
    assert all(c["change"] is None for c in got["cards"])
    day = dt.date(2026, 12, 20)
    old, new = [_challenge(120, 120, url=f"m/{i}", date=(day - dt.timedelta(days=30 * i)).isoformat()) for i in (1, 0)]
    for d in new[0]["decks"]:
        d["mainboard"]["Placeholder New"] = 4
    _write(tmp_path, old, new)
    got = card_use.table(FMT, pools.load(str(tmp_path), FMT, "2026-11-01"), str(tmp_path))
    assert {c["card"]: c["change"] for c in got["cards"]}["Placeholder New"] == 100


def test_a_matchups_range_holds_the_truth_about_as_often_as_it_says():
    """Made-up formats whose real matchups are known: the 95% ranges on matchups, and on a deck against the field."""
    import math

    hit, tried = Counter(), Counter()
    for seed in range(12):
        r = random.Random(seed)
        names = [f"Deck {c}" for c in "ABCDEFGH"]
        strong, weight = {n: r.gauss(0, 0.2) for n in names}, [r.uniform(0.1, 1) for _ in names]
        edge = {(a, b): r.gauss(0, 0.2) for a in names for b in names if a < b}

        def real(a, b, s=strong, e=edge):
            return 0.5 if a == b else 1 / (1 + math.exp(-(s[a] - s[b] + (e[a, b] if a < b else -e[b, a]))))

        entries, events, matches = {}, {}, []
        for t in map(str, range(5)):
            pilots = [(f"{t}-{i}", r.choices(names, weight)[0]) for i in range(60)]
            events[t] = dict(id=t, name="x", date="2026-12-10", players=60, matches=1, level="event", whole=True, url="")
            entries.update({(t, p): dict(deck=d, date="2026-12-10", url="", main={}, side={}) for p, d in pilots})
            for _ in range(6):
                r.shuffle(pilots)
                for (p1, d1), (p2, d2) in zip(pilots[::2], pilots[1::2], strict=True):
                    how = "mirror" if d1 == d2 else "p1" if r.random() < real(d1, d2) else "p2"
                    matches.append((t, "2026-12-10", p1, d1, p2, d2, how))
        pool = pools.Pool(matches, [], [], entries, events, [], Counter(), [], "all", 0, None)
        v = fv.build(FMT, "no such folder", since=SINCE, today="2026-12-20", pool=pool)
        field = {d["name"]: d["share"] for d in v["decks"]}
        for a, row in v["grid"].items():
            for b, (_w, _l, p, se) in row.items():
                if a < b:
                    tried["cell"] += 1
                    hit["cell"] += abs(p / 100 - real(a, b)) <= 1.96 * se / 100
        for a, p, se in fv.against(v, field):
            true = sum(w * real(a, b) for b, w in field.items()) / sum(field.values())
            tried["field"] += 1
            hit["field"] += abs(p / 100 - true) <= 1.96 * se / 100
    assert hit["cell"] / tried["cell"] > 0.88 and hit["field"] / tried["field"] > 0.86


def test_sim_check_reads_the_same_results_as_the_page(tmp_path, monkeypatch):
    """It used to need a results file made by hand, so only Duel Commander had ever been checked. On Standard the
    simulator turned out to pick the right favourite 1 time in 3, and nothing in Matchup Lab said so."""
    from mtg_data.sim import matchup_lab as lab
    from mtg_data.sim import sim_check

    monkeypatch.setattr(sim_check, "CONFIG_DIR", str(tmp_path / "config"))
    assert sim_check.real_results(FMT, str(tmp_path), SINCE) is None
    _write(tmp_path, _challenge(96, 32, bracket=[("P0", "P1"), ("P3", "P2"), ("P0", "P2")]))
    got = sim_check.real_results(FMT, str(tmp_path), SINCE)
    assert got["matches"] == [("Blue Deck", "Red Deck", 1, 1)] and got["from"] == "2026-12-10" and not got["shipped"]
    fit = sim_check.compare(got["matches"], {("Blue Deck", "Red Deck"): [60, 40, 0]})
    path = sim_check.save_fit(FMT, fit, got, 100, str(tmp_path))
    assert os.path.dirname(path) == str(tmp_path)  # your own results' fit stays with your data
    fd = lab.FormatData.__new__(lab.FormatData)
    fd.prof, fd.data_dir = dict(name=FMT), str(tmp_path)
    assert fd.fit_file()["matches"] == 2 and "coin flip" in lab.forecast_words(fd.fit_file())
    assert "Nobody has checked" in lab.forecast_words({}, FMT)


def test_the_lab_says_when_it_plays_little_of_a_deck():
    from types import SimpleNamespace

    from mtg_data.sim import matchup_lab as lab

    fd = SimpleNamespace(played_in_full=lambda o: {"Red Deck": 20, "Blue Deck": 80}[o])
    assert "35%" in lab.cover_words(fd, {"Red Deck": 30, "Blue Deck": 10})
    assert lab.cover_words(fd, {"Red Deck": 5, "Blue Deck": 45}) == "" and "50%" in lab.cover_words(fd, {"Red Deck": 0, "Blue Deck": 0})


# ------------------------------------------------------------------------------------------------- the server


@pytest.fixture
def server(tmp_path, monkeypatch):
    from mtg_data.sim import lab_server

    _write(tmp_path, _challenge(30, 30))
    monkeypatch.setenv("MTG_DATA_DIR", str(tmp_path))
    httpd = ThreadingHTTPServer(("127.0.0.1", 0), lab_server.handler_for(lab_server.Lab()))
    threading.Thread(target=httpd.serve_forever, daemon=True).start()

    def ask(path, body=None, **head):
        if body is not None:
            head.setdefault("Content-Type", "application/json")
        url = f"http://127.0.0.1:{httpd.server_address[1]}{path}"
        req = urllib.request.Request(url, None if body is None else json.dumps(body).encode(), head)
        try:
            with urllib.request.urlopen(req, timeout=20) as fh:
                return fh.status, fh.read()
        except urllib.error.HTTPError as e:
            return e.code, e.read()

    yield ask
    httpd.shutdown()
    httpd.server_close()


def test_the_server_only_answers_its_own_pages(server):
    assert server("/api/info")[0] == 200
    assert server("/api/info", Host="evil.example:8765")[0] == 403  # a domain pointed at 127.0.0.1
    body = dict(format=FMT, since=SINCE)
    assert server("/api/format-view", body)[0] == 200
    assert server("/api/format-view", body, Origin="https://evil.example")[0] == 403
    assert server("/api/format-view", body, **{"Content-Type": "text/plain"})[0] == 403  # what a foreign form can send
    assert server("/../lab_server.py")[0] == 404


def test_the_server_says_what_is_wrong_with_a_request(server):
    for body in (dict(format="Nonesuch"), dict(format="../x"), dict(format=FMT, since="yesterday"), dict()):
        code, got = server("/api/format-view", body)
        assert code == 400 and json.loads(got)["error"]
    code, got = server("/api/pool", dict(name="x.json", text="[1]"))
    assert code == 400 and "pool file" in json.loads(got)["error"]
    assert json.loads(server("/api/format-cards", dict(format=FMT, since=SINCE))[1])["lists"] == 30


def test_a_run_never_swaps_in_opponents_nobody_asked_for(monkeypatch):
    from types import SimpleNamespace

    from mtg_data.sim import lab_server

    app = lab_server.Lab()
    index = SimpleNamespace(resolve=lambda name: name)
    fd = SimpleNamespace(pools={"Red Deck": {}}, deck=lambda text: {}, variants=lambda deck, swaps: [], index=index)
    monkeypatch.setattr(app, "format_data", lambda fmt, pool=None: fd)
    with pytest.raises(lab_server.lab.LabError, match="Blue Deck"):
        app.start(dict(format=FMT, deck="60 Island", opponents=["Red Deck", "Blue Deck"]))


# ------------------------------------------------------------------------------------------------- the bundle


def test_nothing_that_ships_is_ignored_by_git():
    """config/mtgo_card_names.json matched `mtgo_*.json`, a rule for scraped data. A commit would have left it out, and
    everything that reads a decklist would have failed in every clone but this one."""
    import subprocess
    import sys
    from pathlib import Path

    repo = os.path.dirname(CONFIG_DIR)
    sys.path.insert(0, os.path.join(repo, "scripts"))
    import build_plugin

    ships = [p.relative_to(repo).as_posix() for p in Path(repo).rglob("*") if p.is_file() and build_plugin.should_ship(p.relative_to(repo))]
    try:
        got = subprocess.run(["git", "check-ignore", "--no-index", "--stdin"], cwd=repo, input="\n".join(ships), text=True, capture_output=True)
    except OSError:
        pytest.skip("no git here")
    if got.returncode == 128:
        pytest.skip("not a git checkout")
    assert not got.stdout.split("\n")[:-1], got.stdout


def test_every_test_the_rules_cite_exists():
    import re
    from pathlib import Path

    repo = Path(CONFIG_DIR).parent
    have = {t for f in (repo / "tests").glob("test_*.py") for t in re.findall(r"^def (test_\w+)", f.read_text(encoding="utf-8"), re.M)}
    cited = set(re.findall(r"`(test_\w+)`", (repo / "docs" / "data-quality.md").read_text(encoding="utf-8")))
    assert cited - have == set()


def test_every_config_file_the_code_reads_is_in_the_bundle():
    """The Duel Commander results and the simulator's fit were added to config/ and left out of the bundle for four
    versions: everything worked from the repo, and a plugin install showed no win rates and never said why."""
    import sys

    sys.path.insert(0, os.path.join(os.path.dirname(CONFIG_DIR), "scripts"))
    import build_plugin

    left = {n for n in os.listdir(CONFIG_DIR) if n.endswith(".json")} - build_plugin.KEEP_JSON
    assert not left, f"in config/ and not shipped: {left}"


# ------------------------------------------------------------------------------------------------- how far back


@pytest.mark.parametrize("fmt, day, anchor", [
    ("Standard", "2026-11-10", "set-release"), ("Legacy", "2026-11-10", "set-release"),
    ("Modern", "2026-11-30", "ban"), ("Duel Commander", "2026-11-30", "ban"),
])  # fmt: skip
def test_every_formats_era_ends_on_a_set_or_a_ban(fmt, day, anchor):
    """Until 4.3.1 every format but Standard had a rolling eight weeks, with a set coming out in the middle of it."""
    now = era.resolve_era(fmt, today=dt.datetime(2026, 12, 29))
    assert (now["start_str"], now["anchor"]) == (day, anchor)


def test_eras_go_back_one_set_or_ban_at_a_time_and_a_coming_one_hasnt_started():
    days = [e["start_str"] for e in era.eras("Duel Commander", dt.datetime(2026, 11, 29))]
    assert days[:4] == ["2026-11-10", "2026-09-29", "2026-08-14", "2026-07-27"]
    assert era.resolve_era("Modern", today=dt.datetime(2026, 12, 29))["slug"] == "modern-post-ban-2026-11-30", "the snapshots are filed under it"
    assert era.previous_era("Standard", era.resolve_era("Standard", today=dt.datetime(2026, 8, 20)))["start_str"] == "2026-06-26"


def test_a_reader_can_look_as_far_back_as_theres_something_on_file(tmp_path, monkeypatch):
    sets = [x for x in era.load_sets() if x["release_date"] <= "2026-11-10"]
    monkeypatch.setattr(era, "load_sets", lambda: sets)

    def ids():
        return [w["id"] for w in fv.windows(FMT, str(tmp_path)) if w["id"] != "month"]

    assert ids() == ["era", "last"]
    _write(tmp_path, _challenge(30, 30, url="m/1", date="2026-08-20", decks=("Red Deck",)))
    assert ids() == ["era", "last", "all"]
    _write(tmp_path, _challenge(30, 30, url="m/2", date="2026-03-02", decks=("Red Deck",)))
    assert ids() == ["era", "last", "2026-08-10", "2026-06-26", "2026-04-24", "all"] and fv.windows(FMT, str(tmp_path))[-1]["since"] == "2026-03-02"
    assert fv.build(FMT, str(tmp_path), since="all")["totals"]["lists"] == fv.build(FMT, str(tmp_path), since="2026-01-01")["totals"]["lists"] > 0
    assert fv.build(FMT, str(tmp_path))["totals"]["lists"] == 0 and fv.asked("2026-01-01") and not fv.asked("whenever")
