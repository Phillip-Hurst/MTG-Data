"""The Prep tab: a list read however it's pasted, told apart by its cards, and compared only when there's enough to compare.

Names are placeholders, except the cards whose spelling is the point."""

import json
import threading
import urllib.error
import urllib.request
from http.server import ThreadingHTTPServer

import pytest

from mtg_data.analyze import card_use, prep
from mtg_data.analyze import format_view as fv
from mtg_data.analyze import pool as pools
from mtg_data.classify import card_rules, deck_rule
from mtg_data.core import cardnames, era
from mtg_data.sim import cardpool

FMT, SINCE, TODAY = "Standard", "2026-12-01", "2026-12-26"


class _Cards(dict):
    """Card data for any card of the format's: "Placeholder R3" is a red spell, "Placeholder Land R" a land, and a Boss or a
    Brewer a legend, to be a commander."""

    def get(self, card, default=None):
        c, low = card.rpartition(" ")[2][:1].upper(), card.lower()
        kind = "Land" if " land " in low else "Legendary Creature" if " boss" in low or " brewer" in low else "Creature"
        return dict(type_line=kind, colors=[c] if c in "WUBRG" and " land " not in low else [])


@pytest.fixture(autouse=True)
def _quiet(monkeypatch, tmp_path):
    monkeypatch.setattr(era, "DATA_DIR", str(tmp_path))
    monkeypatch.setattr(card_rules, "shipped", list)
    monkeypatch.setattr(prep, "SAVED", str(tmp_path / "home" / "prep.json"))
    monkeypatch.setattr(pools, "_attributes", lambda data_dir, fmt: _Cards({"placeholder pet": 1}))
    for k in ("MTG_DATA_DIR", "MTG_OUTPUT_DIR", "MTG_FORMAT"):
        monkeypatch.delenv(k, raising=False)


def _deck(tag, k=9, lands=6, **more):
    return {**{f"Placeholder {tag}{i}": 4 for i in range(k)}, **{f"Placeholder Land {tag}{i}": 4 for i in range(lands)}, **more}


RED, BLUE = _deck("R"), _deck("U")
SIDE = {f"Placeholder S{i}": 3 for i in range(5)}


def _event(rows, date, kind="Challenge 32", url=None, players=None, bracket=()):
    """rows: [(name or None, main, side)], best first."""
    url = url or f"https://m/{kind}/{date}"
    ds = [dict(place=str(i + 1), deck="Unknown", player=f"P{date[-2:]}-{i}", url=f"{url}#{i}", wins=3 if i < len(rows) / 2 else 1,
               losses=1 if i < len(rows) / 2 else 3, mainboard=dict(m), sideboard=dict(s)) for i, (_n, m, s) in enumerate(rows)]  # fmt: skip
    names = {f"{url};{url}#{i}": dict(archetype=n, status="confident") for i, (n, _m, _s) in enumerate(rows) if n}
    return dict(name=kind, url=url, date=date, players=players or len(rows), decks=ds, bracket=list(bracket)), names


def _write(folder, *events):
    names = {k: v for _e, got in events for k, v in got.items()}
    (folder / "mtgo_challenge_latest.json").write_text(json.dumps([e for e, _n in events]), encoding="utf-8")
    (folder / "mtgo_classifications.json").write_text(json.dumps(names), encoding="utf-8")


def _look(folder, deck=None, text=None, **kw):
    pool = pools.load(str(folder), FMT, SINCE)
    view = fv.build(FMT, str(folder), since=SINCE, today=TODAY, pool=pool)
    return prep.build(FMT, view, pool, deck, text, str(folder), str(folder), **kw)


def _text(main, side=()):
    return "\n".join([*(f"{n} {c}" for c, n in main.items()), "", "Sideboard", *(f"{n} {c}" for c, n in dict(side).items())])


# ------------------------------------------------------------------------------------------------- reading what's pasted


@pytest.mark.parametrize("text", [
    "4 Ashling's Command\n2 Fire // Ice\n\nSideboard\n1 Lórien Revealed",
    "4x ashling\u2019s command\r\n2 Fire/Ice\r\n\r\nSideboard:\r\n1 Lorien Revealed\r\n",
    "\ufeffAbout\nName My Deck\n\nDeck\n4 Ashling's Command (ECL) 123\n2 Fire /// Ice (MH2) 290\n\nSideboard\n1 L\u00f3rien Revealed (LTR) 60 *F*",
    "// a note\n4 Ashling`s Command\n2 FIRE // ICE\nSB: 1 Lorien Revealed",
    "4\u00a0Ashling's Command\n2 Fire\n\nSIDEBOARD\n1  Lorien   Revealed",
])  # fmt: skip
def test_a_list_reads_the_same_however_its_pasted(text):
    names = {cardnames.plain(c): c for c in ("Ashling's Command", "Fire", "Lórien Revealed")}
    got = prep.read_list(text, names)
    assert got["main"] == {"Ashling's Command": 4, "Fire": 2} and got["side"] == {"Lórien Revealed": 1} and not got["unread"]


def test_a_line_with_no_number_is_said_and_not_dropped():
    assert cardpool.unread("4 Opt\nLightning Strike\n\nSideboard\n2 Negate\nabout\n# note\nMaybeboard:\n1 Duress") == ["Lightning Strike"]
    got = prep.read_list("Lightning Strike\nOpt")
    assert prep.problems(FMT, got, {}, 60, False)[-1] == "2 lines not read, since a card needs a number in front: “Lightning Strike” and “Opt”"


def test_what_isnt_a_decklist_does_no_harm(tmp_path):
    _write(tmp_path, _event([("Red Deck", RED, SIDE)] * 10, "2026-12-20"))
    for junk in ("", "   \n\n", "<script>alert(1)</script>", "0 Opt", "-3 Opt", "4", "\x00\x01", "9" * 400 + " Opt", "🔥" * 50, "Sideboard\nSideboard"):
        got = _look(tmp_path, None, junk)
        assert got["deck"] is None and (got["list"] is None or got["list"]["main"] >= 0)
    with pytest.raises(prep.TooLong):
        prep.read_list("4 Opt\n" * 10_000)


def test_one_card_has_one_name_whoever_printed_it(tmp_path):
    """78 lists had Troll of Khazad-dûm and 48 Troll of Khazad-dum, and the page counted two cards."""
    assert cardnames.paper("Fire/Ice") == cardnames.paper("Fire /// Ice") == "Fire // Ice" and cardnames.paper("Opt") == "Opt"
    assert cardnames.one_accent({"Lorien Revealed", "Lórien Revealed", "Opt"}) == {"Lorien Revealed": "Lórien Revealed"}
    odd = [("Red Deck", _deck("R", 8, **{n: 4}), {}) for n in ("Troll of Khazad-dum", "Troll of Khazad-dûm")]
    _write(tmp_path, _event(odd * 5, "2026-12-20"))
    assert {c for x in pools.load(str(tmp_path), FMT, SINCE).lists for c in x.main if "Troll" in c} == {"Troll of Khazad-dûm"}


# ------------------------------------------------------------------------------------------------- which deck it is


def test_the_cards_say_which_deck_it_is(tmp_path):
    _write(tmp_path, _event([("Red Deck", RED, SIDE)] * 10 + [("Blue Deck", BLUE, {})] * 10, "2026-12-20"))
    got = _look(tmp_path, None, _text(RED, SIDE))
    assert got["deck"] == "Red Deck" and got["list"]["reads"]["sure"] and got["list"]["main"] == 60 and got["list"]["side"] == 15
    near = {**_deck("R", 5), **_deck("B", 4)}
    got = _look(tmp_path, None, _text(near))
    assert got["deck"] is None and got["list"]["reads"]["nearest"] == "Red Deck" and 0 < got["list"]["reads"]["like"] < 75
    got = _look(tmp_path, "Blue Deck", _text(RED))  # the deck somebody picked stands, and what the list reads as is said
    assert got["deck"] == "Blue Deck" and got["list"]["reads"]["deck"] == "Red Deck"


def test_a_saved_name_finds_its_deck_again(tmp_path):
    _write(tmp_path, _event([("Red Deck", RED, SIDE)] * 10, "2026-12-20"))
    pool = pools.load(str(tmp_path), FMT, SINCE)
    assert prep.find(pool, "red deck") == "Red Deck" and prep.find(pool, "Nonesuch") is None and prep.find(pool, None) is None
    deck_rule.keep(str(tmp_path), deck_rule.called(pool, "Red Deck", "Burn"))
    got = _look(tmp_path, "Red Deck")
    assert got["deck"] == "Burn" and got["was"] is None  # the name is yours, so it's no news
    card_rules.undo(str(tmp_path))
    got = _look(tmp_path, "Izzet (Some Card)", cards=RED)  # a name the tool made up last week: the cards still say
    assert got["deck"] == "Red Deck" and got["was"] == "Izzet (Some Card)"
    got = _look(tmp_path, "Izzet (Some Card)")
    assert got["deck"] is None and got["was"] == "Izzet (Some Card)" and got["decks"] == ["Red Deck"]


def test_a_rename_is_followed_when_the_tool_had_made_the_name_up(tmp_path):
    other = {**_deck("R", 3), **_deck("Rx", 6)}
    _write(tmp_path, _event([("Red Deck", RED, {})] * 14 + [("Red Deck", other, {})] * 10, "2026-12-20"))
    pool = pools.load(str(tmp_path), FMT, SINCE)
    (made,) = pool.working
    deck_rule.keep(str(tmp_path), deck_rule.called(pool, made, "Red Tempo"))
    assert _look(tmp_path, made)["deck"] == "Red Tempo"


# ------------------------------------------------------------------------------------------------- beside the others


def test_your_list_is_set_beside_the_ones_people_play_now(tmp_path):
    old = [("Red Deck", _deck("R", **{"Placeholder Old": 4}), SIDE)] * 20
    new = [("Red Deck", _deck("R", **{"Placeholder New": 4}), SIDE)] * 14
    _write(tmp_path, _event(old, "2026-12-02"), _event(new, "2026-12-20"))
    mine = _deck("R", 8, 5, **{"Placeholder Pet": 4, "Placeholder Land R5": 2, "Placeholder R8": 2})
    got = _look(tmp_path, None, _text(mine, {**SIDE, "Placeholder S0": 1}))
    c = got["compare"]
    assert got["usual"] == dict(n=14, of="lately", since="2026-12-07", build=None)
    assert [(r["card"], r["share"], r["copies"]) for r in c["missing"]] == [("Placeholder New", 100, 4)]
    assert [(r["card"], r["share"], r["mine"]) for r in c["rare"]] == [("Placeholder Pet", 0, 4)]
    assert [(r["card"], r["board"], r["mine"], r["copies"], r["agree"]) for r in c["counts"]] == [
        ("Placeholder Land R5", "main", 2, 4, 100), ("Placeholder R8", "main", 2, 4, 100), ("Placeholder S0", "side", 1, 3, 100)]  # fmt: skip
    assert c["lands"] == dict(mine=22, usual=24, agree=100)


def test_a_list_with_no_sideboard_isnt_told_its_missing_one(tmp_path):
    _write(tmp_path, _event([("Red Deck", RED, SIDE)] * 14, "2026-12-20"))
    c = _look(tmp_path, None, _text(RED))["compare"]
    assert not c["missing"] and not c["rare"] and not c["counts"] and c["lands"]["mine"] == c["lands"]["usual"] == 24


def test_a_card_that_isnt_one_is_said_once(tmp_path, monkeypatch):
    _write(tmp_path, _event([("Red Deck", RED, SIDE)] * 14, "2026-12-20"))
    real = {cardnames.plain(c): {"type_line": "Creature", "colors": ["R"]} for c in [*RED, *SIDE]}
    monkeypatch.setattr(pools, "_attributes", lambda data_dir, fmt: real)
    got = _look(tmp_path, "Red Deck", _text({**RED, "Blakc Lotus": 1, "Mountain": 2}))
    assert got["list"]["problems"] == ["Not in Standard's card pool, or misspelled: Blakc Lotus"] and not got["compare"]["rare"]


def test_a_deck_with_two_builds_is_compared_with_the_nearer_one(tmp_path):
    a, b = {**_deck("R", 6), **_deck("Ra", 3, 0)}, {**_deck("R", 6), **_deck("Rb", 3, 0)}
    a, b = ({**x, **{f"Placeholder {t}{i}": 4 for i in range(3, 6)}} for x, t in ((a, "Ra"), (b, "Rb")))
    _write(tmp_path, _event([("Red Deck", a, {})] * 15 + [("Red Deck", b, {})] * 12, "2026-12-20"))
    got = _look(tmp_path, "Red Deck", _text(b))
    assert got["compare"]["n"] == 12 and not got["compare"]["missing"] and got["usual"]["build"]["plays"][0].startswith("Placeholder Rb")


# ------------------------------------------------------------------------------------------------- what's moved


def test_luck_isnt_a_move():
    assert not prep.told(3, 10, 1, 10) and prep.told(60, 100, 30, 100)
    assert prep.told(20, 50, 5, 50) and not prep.told(20, 50, 5, 50, copies=4)  # the same lists, from a quarter of the people
    assert not prep.told(0, 0, 5, 10) and not prep.told(0, 10, 0, 10) and not prep.told(10, 10, 10, 10)


def test_the_cards_a_decks_pilots_are_changing(tmp_path):
    before = [("Red Deck", _deck("R", **{"Placeholder Old": 4}), {}) for _ in range(20)]
    after = [("Red Deck", _deck("R", **{"Placeholder New": 4}), {}) for _ in range(20)]
    _write(tmp_path, _event(before, "2026-12-02"), _event(after, "2026-12-20"))
    got = _look(tmp_path, "Red Deck")["lately"]
    assert [(r["card"], r["was"], r["now"]) for r in got["cards"]] == [("Placeholder New", 0, 100), ("Placeholder Old", 100, 0)]
    # Gone one week and back the next isn't a card to stop playing around.
    _write(tmp_path, _event(before, "2026-12-02"), _event(after, "2026-12-10"), _event(before[:12], "2026-12-20"))
    got = {r["card"]: (r["was"], r["now"], r["week"]) for r in _look(tmp_path, "Red Deck")["lately"]["cards"]}
    assert got == {"Placeholder Old": (100, 38, 100), "Placeholder New": (0, 62, 0)}
    for r in _look(tmp_path)["adopted"]:  # and the format's list of cards says so too
        assert [(d["was"], d["now"], d["week"]) for d in r["decks"]] == [got[r["card"]]]
    _write(tmp_path, _event(before, "2026-12-02"), _event(after[:7], "2026-12-20"))
    got = _look(tmp_path, "Red Deck")["lately"]
    assert got["cards"] is None and (got["recent"], got["before"]) == (7, 20)  # seven lists are too few to say, and it says so


def test_a_list_with_no_sideboard_on_file_says_nothing_about_sideboards(tmp_path):
    """mtgtop8 had 8 of a deck's 96 lists without one, and every sideboard card looked a little less played than it was."""
    most = {f"Placeholder S{i}": 3 for i in range(4)}
    old = [("Red Deck", RED, {**most, "Placeholder Old": 3})] * 20
    new = [("Red Deck", {**RED, "Placeholder Tech": 1}, {})] * 14 + [("Red Deck", RED, {**most, "Placeholder New": 3})] * 14
    _write(tmp_path, _event(old, "2026-12-02"), _event(new, "2026-12-20"))
    got = _look(tmp_path, None, _text(RED, most))
    assert [(r["card"], r["was"], r["now"]) for r in got["lately"]["cards"] if r["board"] == "side"] == [
        ("Placeholder New", 0, 100), ("Placeholder Old", 100, 0)]  # fmt: skip
    assert [(r["card"], r["share"]) for r in got["compare"]["missing"]] == [("Placeholder New", 100)]
    assert got["finishes"][0]["changes"]["main"] and got["finishes"][0]["changes"]["side"] is None
    cards = card_use.table(FMT, pools.load(str(tmp_path), FMT, SINCE), str(tmp_path))
    by = {c["card"]: c for c in cards["cards"]}
    assert (cards["lists"], cards["whole"]) == (48, 34) and by["Placeholder S0"]["side"] == 100 and by["Placeholder R0"]["main"] == 100


def test_a_new_decks_own_cards_arent_cards_other_decks_picked_up(tmp_path):
    before = [("Red Deck", RED, {})] * 60 + [("Blue Deck", BLUE, {})] * 60
    swap = {**{c: n for c, n in RED.items() if c != "Placeholder R0"}, "Placeholder Tech": 4}
    after = [("Red Deck", swap, {})] * 60 + [("Blue Deck", BLUE, {})] * 20 + [("Green Deck", _deck("G"), {})] * 60
    _write(tmp_path, _event(before, "2026-12-02"), _event(after, "2026-12-20"))
    got = _look(tmp_path)
    assert {r["card"] for r in got["adopted"]} == {"Placeholder Tech", "Placeholder R0"} and [d["name"] for d in got["adopted"][0]["decks"]] == ["Red Deck"]
    assert [(r["name"], r["was"]) for r in got["moved"]["decks"]][0] == ("Green Deck", 0.0) and got["deck"] is None


# ------------------------------------------------------------------------------------------------- results with it


def test_a_league_has_no_places_and_a_shared_list_is_one_idea(tmp_path):
    """The page listed "7" beside a 5-0: the seventh name on MTGO's page, where everybody went 5-0."""
    tech = {**RED, "Placeholder Tech": 1}
    top = _event([("Red Deck", tech, SIDE), ("Red Deck", tech, SIDE), *[("Red Deck", RED, SIDE)] * 10], "2026-12-20", players=40)
    league = _event([("Blue Deck", BLUE, {})] * 6 + [("Red Deck", {**RED, "Placeholder Other": 1}, SIDE)], "2026-12-22", kind="Standard League")
    _write(tmp_path, top)
    (tmp_path / "mtgo_5-0_latest.json").write_text(json.dumps([league[0]]))
    got = _look(tmp_path, "Red Deck")["finishes"]
    assert [(f["place"], f["record"], len(f["also"])) for f in got] == [("", "5-0", 0), ("1", "", 1), ("3", "", 5)]
    assert got[1]["changes"]["main"] == dict(up=[[1, "Placeholder Tech"]], down=[]) and got[2]["changes"]["main"] == dict(up=[], down=[])
    pool = pools.load(str(tmp_path), FMT, SINCE)
    best = fv.deck(FMT, "Red Deck", fv.build(FMT, str(tmp_path), since=SINCE, today=TODAY, pool=pool), pool=pool)["best"]
    assert best[0]["place"] == "1" and [b["record"] for b in best if not b["place"]] == ["5-0"]


def test_a_players_name_is_spelled_the_way_its_spelled(tmp_path):
    ev = dict(name="Placeholder Open \x96 Leg 2", date="2026-12-20", url="t/1", players=40, decks=[
        dict(label="Red Deck", place="1", player="Luk\xe1\x9a", d_id="1", mainboard=RED, sideboard=SIDE)])  # fmt: skip
    (tmp_path / "mtgtop8_standard_events.json").write_text(json.dumps([ev]), encoding="utf-8")
    (x,) = pools.load(str(tmp_path), FMT, SINCE).lists
    assert (x.player, x.event) == ("Lukáš", "Placeholder Open – Leg 2")


def test_a_shops_weekly_league_is_an_event_and_mtgos_isnt():
    def x(site, event):
        return pools.Decklist("D", "2026-12-20", event, "1", "P", "", RED, {}, site)

    assert pools.league(x("mtgo", "Standard League")) and pools.league(x("mtgtop8", "MTGO League"))
    assert not pools.league(x("mtgtop8", "Weekly League - Placeholder Town")) and not pools.league(x("melee", "Premier League"))


def test_your_own_games_come_from_the_ledger(tmp_path):
    _write(tmp_path, _event([("Red Deck", RED, SIDE)] * 10 + [("Blue Deck", BLUE, {})] * 10, "2026-12-20"))
    rows = [dict(format=FMT, date="2026-12-10", your_deck="red deck", their_deck="Blue Deck", result=r) for r in "WWL"]
    rows += [dict(rows[0], date="2026-11-01"), dict(rows[0], your_deck="Blue Deck"), dict(rows[0], format="Modern"), dict(rows[0], result=None), "x"]
    (tmp_path / "play_log.jsonl").write_text("\n".join(map(json.dumps, rows)))
    pool = pools.load(str(tmp_path), FMT, SINCE)
    assert _look(tmp_path, "Red Deck")["games"] == ({"Blue Deck": [2, 1]} if fv.window(FMT, None, None)[0]["since"] >= "2026-11-02" else {"Blue Deck": [3, 1]})
    (tmp_path / "play_log.jsonl").write_text("{half a li")
    assert prep.games(str(tmp_path), FMT, "Red Deck", SINCE) == {} == prep.games(None, FMT, "Red Deck", SINCE) and pool


# ------------------------------------------------------------------------------------------------- what's kept


def test_a_deck_and_list_are_kept_for_each_format(tmp_path):
    prep.keep(FMT, deck="Red Deck", cards={"Opt": 4})
    prep.keep(FMT, list="4 Opt")
    prep.keep("Modern", deck="Blue Deck")
    assert prep.saved(FMT) == dict(deck="Red Deck", list="4 Opt", cards={"Opt": 4}) and prep.saved("Modern")["deck"] == "Blue Deck"
    prep.keep(FMT, list=None)
    assert prep.saved(FMT)["list"] is None and prep.saved("Pauper") == dict(deck=None, list=None, cards=None)


@pytest.mark.parametrize("bad", ["{half", "[]", '{"Standard": 4}', '{"Standard": {"deck": 7, "list": {}, "cards": {"Opt": "x"}}}'])
def test_a_damaged_file_costs_a_deck_to_pick_again(tmp_path, bad):
    path = tmp_path / "home" / "prep.json"
    path.parent.mkdir()
    path.write_text(bad)
    assert prep.saved(FMT) == dict(deck=None, list=None, cards=None)
    prep.keep(FMT, deck="Red Deck")
    assert prep.saved(FMT)["deck"] == "Red Deck"


# ------------------------------------------------------------------------------------------------- the page's server


@pytest.fixture
def server(tmp_path, monkeypatch):
    from mtg_data.sim import lab_server

    rare = [("Odd Deck", _deck("G"), {})]
    _write(tmp_path, _event([("Red Deck", RED, SIDE)] * 70 + [("Blue Deck", BLUE, {})] * 70 + rare, "2026-12-20"))
    monkeypatch.setenv("MTG_DATA_DIR", str(tmp_path))
    httpd = ThreadingHTTPServer(("127.0.0.1", 0), lab_server.handler_for(lab_server.Lab()))
    threading.Thread(target=httpd.serve_forever, daemon=True).start()

    def ask(path="/api/prep", **body):
        url = f"http://127.0.0.1:{httpd.server_address[1]}{path}"
        req = urllib.request.Request(url, json.dumps(dict(format=FMT, since=SINCE, **body)).encode(), {"Content-Type": "application/json"})
        try:
            with urllib.request.urlopen(req, timeout=20) as fh:
                return fh.status, json.loads(fh.read())
        except urllib.error.HTTPError as e:
            return e.code, json.loads(e.read())

    yield ask
    httpd.shutdown()
    httpd.server_close()


def test_the_page_keeps_what_you_give_it(server):
    assert server()[1]["deck"] is None
    got = server(list=_text(RED, SIDE))[1]
    assert got["deck"] == "Red Deck" and server()[1]["list"]["text"] == _text(RED, SIDE)
    assert server(deck="Blue Deck")[1]["deck"] == "Blue Deck" and server()[1]["list"]["reads"]["deck"] == "Red Deck"
    got = server(list=None)[1]
    assert got["list"] is None and got["deck"] == "Blue Deck"
    assert server(deck=None)[1]["deck"] is None


def test_a_deck_too_rare_for_the_page_is_on_it_when_its_yours(server):
    names = lambda: {d["name"] for d in server("/api/format-view")[1]["decks"]}  # noqa: E731
    assert "Odd Deck" not in names()
    assert server(deck="Odd Deck")[1]["deck"] == "Odd Deck" and "Odd Deck" in names()
    assert "Odd Deck" in server("/api/format-view")[1]["grid"]


def test_the_page_says_what_it_cant_use(server):
    code, got = server(list="4 Opt\n" * 10_000)
    assert code == 400 and got["error"] == "That's far longer than a decklist."
    assert server(list=7)[0] == server(deck=["x"])[0] == 400 and server()[1]["list"] is None  # and nothing was kept
    assert server(deck="Nonesuch")[1]["was"] == "Nonesuch"


def test_a_home_folder_that_wont_take_it_keeps_the_deck_until_the_page_closes(server, monkeypatch):
    def full(*a, **kw):
        raise PermissionError(1, "Operation not permitted")

    monkeypatch.setattr(prep, "keep", full)
    code, got = server(deck="Red Deck")
    assert code == 200 and got["deck"] == "Red Deck" and got["unkept"]
    code, got = server()
    assert code == 200 and got["deck"] == "Red Deck" and "unkept" not in got


# ------------------------------------------------------------------------------------------------- what the review of 4.2.0 found


def test_a_list_named_only_by_its_colours_is_no_deck_to_be_on(tmp_path):
    """A pasted list that read as "Gruul" blanked every tab, and the saved name did it again on each reload."""
    _write(tmp_path, _event([("Red Deck", RED, SIDE)] * 10 + [("Gruul", _deck("G"), SIDE)], "2026-12-20"))
    got = _look(tmp_path, None, _text(_deck("G")))
    assert got["deck"] is None and got["list"]["reads"]["deck"] is None and "Gruul" not in got["decks"]
    assert _look(tmp_path, "Gruul")["deck"] is None


def _page(eid, date, rows, players=40):
    """An mtgtop8 copy of an event. rows: [(player, main)], best first."""
    ds = [dict(label="Red Deck", rank=str(i + 1), player=p, d_id=f"{eid}{i}", mainboard=dict(m)) for i, (p, m) in enumerate(rows)]
    return dict(name="MTGO Challenge 32", date=date, url=f"https://www.mtgtop8.com/event?e={eid}&f=ST", players=players, decks=ds)


def test_an_event_mtgtop8_put_up_twice_is_one_event(tmp_path):
    """One 48-player Challenge had two pages there. It counted twice, and one of them had the player who came fifth in first."""
    ev = _event([("Red Deck", {**RED, "Kíli, the Placeholder": 1}, SIDE)] * 8, "2026-12-20", players=40)
    who = [d["player"] for d in ev[0]["decks"]]
    typed = {**RED, "Kili, the Placeholder": 1}  # one site drops the accent
    _write(tmp_path, ev)
    pages = [_page(1, "2026-12-20", [(p, typed) for p in reversed(who)]), _page(2, "2026-12-20", [(p, typed) for p in who])]
    (tmp_path / "mtgtop8_standard_events.json").write_text(json.dumps(pages))
    lists = pools.load(str(tmp_path), FMT, SINCE).lists
    assert len(lists) == 8 and {x.site for x in lists} == {"mtgo"} and all(x.side for x in lists)
    (tmp_path / "mtgo_challenge_latest.json").write_text("[]")  # the day mtgo.com didn't answer: the newer page is the correction
    lists = pools.load(str(tmp_path), FMT, SINCE).lists
    assert len(lists) == 8 and next(x.player for x in lists if x.place == "1") == who[0]
    other = _page(3, "2026-12-20", [(f"Q{i}", typed) for i in range(8)])  # another event that day is another event
    (tmp_path / "mtgtop8_standard_events.json").write_text(json.dumps([*pages, other]))
    assert len(pools.load(str(tmp_path), FMT, SINCE).lists) == 16
    _write(tmp_path, ev)  # four of its players in a league that day, with something else, are four more lists
    (tmp_path / "mtgtop8_standard_events.json").write_text(json.dumps([_page(4, "2026-12-20", [(p, _deck("G")) for p in who[:4]], None)]))
    assert len(pools.load(str(tmp_path), FMT, SINCE).lists) == 12


def test_looking_at_a_rare_deck_moves_nobody_elses_numbers(server):
    before = server("/api/format-view")[1]
    server(deck="Odd Deck")
    with_it = server("/api/format-view")[1]
    server(deck="Red Deck")
    after = server("/api/format-view")[1]
    assert after == before and with_it["model"] == before["model"] and len(with_it["decks"]) == len(before["decks"]) + 1
    assert with_it["grid"]["Red Deck"]["Blue Deck"] == before["grid"]["Red Deck"]["Blue Deck"]


@pytest.mark.parametrize("text", [
    "{m}\n\n{s}", "{m}\n\n// Sideboard\n{s}", "Main Deck (60)\n{m}\n\nSideboard (15)\n{s}", "{m}\nSide:\n{s}", "{m}\nSB\n{s}", "Companion\n1 Placeholder S0\n\n{m}\n\nSideboard\n{s}",
])  # fmt: skip
def test_a_sideboard_is_found_however_its_marked(text):
    """A blank line is all MTGO's own export has. The 75 were read as a maindeck of 75, and nothing said so."""
    main, side = ("\n".join(f"{n} {c}" for c, n in b.items()) for b in (RED, SIDE))
    got = prep.read_list(text.format(m=main, s=side))
    assert got["main"] == RED and got["side"].keys() == SIDE.keys() and not got["unread"]


def test_a_blank_line_isnt_always_a_sideboard():
    creatures, lands = ({c: n for c, n in RED.items() if (" Land " in c) == is_land} for is_land in (False, True))
    text = "Creatures (36)\n" + "\n".join(f"{n} {c}" for c, n in creatures.items()) + "\n\nLands (24)\n" + "\n".join(f"{n} {c}" for c, n in lands.items())
    got = prep.read_list(text)
    assert got["main"] == RED and not got["side"] and not got["unread"]
    hundred = "\n".join(f"1 Placeholder Card {i}" for i in range(99)) + "\n\n1 Placeholder Boss"
    assert len(prep.read_list(hundred, commander=True)["main"]) == 100


def test_the_example_in_the_box_is_a_list_it_can_read(tmp_path):
    text = "Commander\n1 Placeholder Boss\n\n" + "\n".join(f"1 Placeholder Card {i}" for i in range(99))
    got = prep.read_list(text, commander=True)
    assert got["commanders"] == ["Placeholder Boss"] and len(got["main"]) == 99
    lists = [pools.Decklist("Placeholder Boss", "2026-12-20", "E", "1", "P", "", got["main"], {}, "mtgtop8")]
    assert prep._by_commander(lists, got)[0]["deck"] == "Placeholder Boss"
    last = prep.read_list("\n".join(f"1 Placeholder Card {i}" for i in range(99)) + "\n\n1 Placeholder Boss", commander=True)
    assert prep._by_commander(lists, last)[0]["deck"] == "Placeholder Boss"  # where Moxfield puts it
    assert prep._by_commander(lists, prep.read_list("1 Placeholder Card 1", commander=True))[0]["deck"] is None


@pytest.mark.parametrize("line", [
    "4 Placeholder R0 (SLD) 1★", "4 Placeholder R0 (CMM) 123p *F* #Ramp #Best of all", "4 Placeholder R0 [BLB]", "4 [BLB] Placeholder R0", "4x Placeholder R0 (PLST) DDF-12 *E*",
    "4 Placeholder R0 <251> [THB]", "4 Placeholder R0",
])  # fmt: skip
def test_a_cards_printing_isnt_part_of_its_name(line):
    assert prep.read_list(line)["main"] == {"Placeholder R0": 4}


def test_a_list_nobody_could_register_is_told_why():
    got = prep.read_list("13 Placeholder R0\n9 Island\n7 Hare Apparent\n1 Placeholder R1\n\nSideboard\n4 Placeholder R1")
    said = prep.problems(FMT, got, {}, 60, False)
    assert said == ["30 cards in the maindeck, 30 short of 60", "More than 4 of a card: 13 Placeholder R0 and 5 Placeholder R1"]
    assert prep.problems(FMT, prep.read_list("1 Island"), {}, 60, False) == ["1 card in the maindeck, 59 short of 60"]
    assert prep._some(list("abcdefg")) == "a, b, c, d, e and 2 more" and prep._some(["a", "b"]) == "a and b"


def test_what_has_no_card_in_it_doesnt_replace_your_list(server):
    server(list=_text(RED, SIDE))
    code, got = server(list="name,count\nOpt,4")
    assert code == 400 and "4 Opt" in got["error"] and server()[1]["list"]["text"] == _text(RED, SIDE)


def test_a_card_has_to_move_by_more_than_luck(tmp_path):
    """9 of 20 lists, then 12 of 20, is what a coin does. Every one of the 20 is a move, and it's the deck's whose it is."""
    def at(n, date):
        return _event([("Red Deck", {**RED, "Placeholder Coin": 1} if i < n else RED, SIDE) for i in range(20)]
                      + [("Blue Deck", {**BLUE, "Placeholder Tech": 4} if date > "2026-12-10" else BLUE, SIDE)] * 60, date)  # fmt: skip

    _write(tmp_path, at(9, "2026-12-02"), at(12, "2026-12-20"))
    (row,) = _look(tmp_path, "Red Deck")["adopted"]
    assert row == dict(card="Placeholder Tech", board="main", points=75.0, decks=[dict(name="Blue Deck", was=0, now=100, week=None)])
    assert _look(tmp_path, "Red Deck")["lately"]["cards"] == []


def test_a_result_is_set_beside_the_60_and_15_most_of_them_agree_on(tmp_path):
    """Beside one real list, every result had "cut" the odd cards that one player had chosen. Beside the most common number of
    each card, a sideboard of 15 was 9 up and 2 down."""
    base = {c: n for c, n in RED.items() if c != "Placeholder R8"}
    one, two = ({**base, "Placeholder R8": a, "Placeholder Pet": b} for a, b in ((3, 1), (2, 2)))
    _write(tmp_path, _event([("Red Deck", {**RED}, SIDE)] * 3 + [("Red Deck", one, SIDE)] * 5 + [("Red Deck", two, SIDE)] * 4, "2026-12-20"))
    usual = prep.consensus(pools.load(str(tmp_path), FMT, SINCE).lists)
    assert usual == dict(main=one, side=SIDE) and sum(usual["main"].values()) == 60
    got = _look(tmp_path, "Red Deck")["finishes"]
    assert got[0]["changes"]["main"] == dict(up=[[1, "Placeholder R8"]], down=[[1, "Placeholder Pet"]])


def test_two_lists_arent_what_a_deck_usually_plays(tmp_path):
    _write(tmp_path, _event([("Red Deck", RED, SIDE)] * 2 + [("Blue Deck", BLUE, SIDE)] * 12, "2026-12-20"))
    got = _look(tmp_path, "Red Deck", _text(_deck("R", 8), SIDE))
    assert got["compare"] == dict(n=2, missing=[], rare=[], counts=[], lands=None) and got["finishes"][0]["changes"] is None
    _write(tmp_path, _event([("Blue Deck", BLUE, SIDE)] * 12 + [("Red Deck", RED, SIDE)] * 6, "2026-12-20"))
    got = _look(tmp_path, "Red Deck", _text(_deck("R", 8), SIDE))
    assert [(r["plays"], r["of"]) for r in got["compare"]["missing"]] == [(6, 6)] and prep._share(got["compare"]["missing"][0], "plays", "share") == "6 of 6"


def test_a_bad_line_in_the_ledger_costs_that_line(tmp_path):
    row = dict(format="standard", date="2026-12-20", your_deck="Red Deck", their_deck="Blue Deck", result="W")
    lines = [json.dumps(row), "{half a li", json.dumps(dict(row, your_deck="Old Red", their_deck="Old Blue", result="L")), "7"]
    (tmp_path / "play_log.jsonl").write_text("\n".join(lines))
    now = {"Old Red": "Red Deck", "Old Blue": "Blue Deck"}
    assert prep.games(str(tmp_path), FMT, "Red Deck", SINCE, lambda n: now.get(n, n)) == {"Blue Deck": [1, 1]}


def test_the_console_says_what_the_page_does(tmp_path, monkeypatch, capsys):
    rows = [("Red Deck", RED, SIDE)] * 16 + [("Blue Deck", BLUE, SIDE)] * 16
    _write(tmp_path, _event(rows, "2026-12-20", bracket=[dict(winner=f"P20-{i}", loser=f"P20-{16 + i}", games=[2, 0]) for i in range(3)]))
    monkeypatch.setenv("MTG_DATA_DIR", str(tmp_path))
    monkeypatch.setattr(prep.pools, "RECENT", 14)
    assert prep.main(["--format", "standard", "--deck", "Red Deck"]) == 0
    said = capsys.readouterr().out
    line = next(x for x in said.splitlines() if x.strip().startswith("Blue Deck"))
    assert " 3-0 " in line and " ±" in line and "Red Deck: " in said
    row = next(d for d in fv.build(FMT, str(tmp_path))["decks"] if d["name"] == "Red Deck")
    assert row["wins"] > row["losses"] and f"{row['wins']}-{row['losses']} so far" in said
    assert prep.main(["--deck", "Red Dekc"]) == 1
    out = capsys.readouterr()
    assert "There's no Red Dekc in these results." in out.out and out.err.strip() == "Did you mean Red Deck?"
    prep.keep("Standard", deck="Blue Deck")
    prep.main(["--format", "STANDARD"])
    assert "Blue Deck: " in capsys.readouterr().out  # however the format's typed, it's the deck the page has


def test_a_big_swing_in_a_few_lists_isnt_a_change(tmp_path):
    """3 of 10, then 6 of 10: 30 points, and luck does it one time in four. So does a deck going from 30 of 100 lists to 34."""
    def at(n, red, date):
        return _event([("Red Deck", {**RED, "Placeholder Coin": 1} if i < n else RED, SIDE) for i in range(red)] + [("Blue Deck", BLUE, SIDE)] * (100 - red), date)

    _write(tmp_path, at(9, 30, "2026-12-02"), at(20, 34, "2026-12-20"))
    got = _look(tmp_path, "Red Deck")
    assert got["lately"]["recent"] == 34 and got["lately"]["cards"] == [] and got["moved"]["decks"] == []


def test_only_the_decks_behind_a_cards_move_are_named(tmp_path):
    swap = {"Placeholder Tech": 4}
    was = [("Red Deck", RED, SIDE)] * 40 + [("Blue Deck", BLUE, SIDE)] * 40
    now = [("Red Deck", {**RED, **swap}, SIDE)] * 40 + [("Blue Deck", {**BLUE, **swap} if i < 4 else BLUE, SIDE) for i in range(40)]
    _write(tmp_path, _event(was, "2026-12-02"), _event(now, "2026-12-20"))
    (row,) = [r for r in _look(tmp_path)["adopted"] if r["card"] == "Placeholder Tech"]
    assert row["points"] == 55 and row["decks"] == [dict(name="Red Deck", was=0, now=100, week=None)]


def test_a_few_new_lists_dont_say_whats_usual(tmp_path):
    _write(tmp_path, _event([("Red Deck", RED, SIDE)] * 20, "2026-12-02"), _event([("Red Deck", {**RED, "Placeholder New": 1}, SIDE)] * 5 + [("Blue Deck", BLUE, SIDE)] * 40, "2026-12-20"))
    got = _look(tmp_path, "Red Deck", _text(RED, SIDE))
    assert got["usual"]["of"] == "era" and got["usual"]["since"] == "2026-12-02" and got["compare"]["n"] == 25 and got["compare"]["missing"] == []


def test_a_players_newest_result_is_the_one_shown(tmp_path):
    a, b = _event([("Red Deck", RED, SIDE)] * 3, "2026-12-18"), _event([("Red Deck", {**RED, "Placeholder New": 1}, SIDE)] * 3, "2026-12-20")
    for d in (*a[0]["decks"], *b[0]["decks"]):
        d["player"] = "Same Player"
    _write(tmp_path, a, b)
    assert [f["date"] for f in _look(tmp_path, "Red Deck")["finishes"]] == ["2026-12-20"]


def test_a_colour_isnt_the_closest_deck():
    known = [pools.Decklist("Gruul", "2026-12-20", "E", "1", f"P{i}", "", _deck("G"), {}, "melee") for i in range(9)]
    pool = pools.Pool([], [], [], {}, {}, known, {}, [], "all", 0, None, {}, card_rules.Rules(rules=[]), (), _Cards(), {})
    assert prep.identify(pool, dict(main=_deck("G"), side={}), False) == dict(deck=None, sure=False, like=0, nearest=None)


def test_a_matchups_starting_guess_is_measured_from_the_pages_own_decks(tmp_path, monkeypatch):
    _write(tmp_path, _event([("Red Deck", RED, SIDE)] * 70 + [("Blue Deck", BLUE, {})] * 70 + [("Odd Deck", _deck("G"), {})], "2026-12-20"))
    asked, real = [], fv._matchup_prior
    monkeypatch.setattr(fv, "_matchup_prior", lambda head, est, shown: asked.append(sorted(shown)) or real(head, est, shown))
    view = fv.build(FMT, str(tmp_path), since=SINCE, today=TODAY, keep=("Odd Deck",))
    assert "Odd Deck" in view["grid"] and asked == [["Blue Deck", "Red Deck"]]


def test_twenty_cards_after_a_blank_line_are_no_sideboard():
    text = "\n".join(f"{n} {c}" for c, n in RED.items()) + "\n\n20 Island"
    assert prep.read_list(text)["main"]["Island"] == 20 and not prep.read_list(text)["side"]


def test_the_page_is_told_when_the_files_have_changed_under_it(server, tmp_path):
    first = server("/api/format-view")[1]["stamp"]
    assert first and server()[1]["stamp"] == first
    (tmp_path / "mtgo_5-0_latest.json").write_text("[]")
    assert server()[1]["stamp"] != first


@pytest.mark.parametrize("main, side, two", [(59, 15, 0), (58, 15, 0), (60, 16, 0), (61, 15, 0), (60, 15, 1), (80, 15, 0)])
def test_a_list_thats_a_card_out_still_has_its_sideboard(main, side, two):
    """Counted wrong is when somebody most needs telling. 59 and 15 were a maindeck of 74, with nothing said."""
    rows = [f"4 Placeholder R{i}" for i in range(9)] + [f"{main - 36} Island"]
    extra = [f"3 Placeholder S{i}" for i in range(4)] + [f"{side - 12} Placeholder S4"]
    text = "\n".join(rows) + "\n\n" + "\n".join(extra[:2]) + ("\n\n" if two else "\n") + "\n".join(extra[2:])
    got = prep.read_list(text)
    assert (sum(got["main"].values()), sum(got["side"].values())) == (main, side)


def test_a_maindeck_typed_in_blocks_stays_a_maindeck():
    for sizes in ((36, 24), (24, 20, 16), (24, 12, 20, 4), (30, 30, 20), (24, 24, 28, 4)):
        got = prep.read_list("\n\n".join("\n".join(["4 Island"] * (n // 4) + [f"{n % 4} Plains"] * (n % 4 > 0)) for n in sizes))
        assert sum(got["main"].values()) == sum(sizes) and not got["side"], sizes
    said = prep.problems(FMT, prep.read_list("\n".join(["4 Island"] * 19)), {}, 60, False)
    assert said == ["76 cards, and all of them read as the maindeck. If some are the sideboard, put Sideboard on a line above them"]


def test_a_note_about_the_sideboard_isnt_the_sideboard():
    main, side = ("\n".join(f"{n} {c}" for c, n in b.items()) for b in (RED, SIDE))
    got = prep.read_list(f"// Sideboard notes: bring in the Placeholders\n# sideboarding plan\n{main}\n\nSideboard (15 cards):\n{side}")
    assert got["main"] == RED and got["side"] == SIDE and not got["unread"]


def test_a_line_that_isnt_a_card_is_turned_down_quickly():
    import time

    start = time.time()
    got = prep.read_list("4 Placeholder" + " " * 5000 + "R0\n4 " + "<[( " * 5000 + "\n1 " + "x" * 9000)
    assert got["main"] == {"Placeholder R0": 4} and len(got["unread"]) == 2 and time.time() - start < 1


def test_eighth_with_a_losing_record_isnt_a_good_result(tmp_path):
    ev = _event([("Red Deck", RED, SIDE)] * 32, "2026-12-20")
    for d, (w, lost) in zip(ev[0]["decks"], [(4, 1)] * 7 + [(2, 3)] * 25, strict=True):
        d["wins"], d["losses"] = w, lost
    ev[0]["decks"][7]["mainboard"]["Placeholder Pet"] = 1
    _write(tmp_path, ev)
    got = _look(tmp_path, "Red Deck")["finishes"]
    assert [f["place"] for f in got] == ["1"] and len(got[0]["also"]) == 6


def test_where_the_lines_are_drawn(tmp_path):
    """60% make a staple and an agreed number, 15% make a card a rare one, a deck moves by a point, and five results are shown."""
    def lists(n):
        return [("Red Deck", {**RED, **({"Placeholder Most": 1} if i < n else {}), "Placeholder R0": 4 if i < n else 3}, SIDE) for i in range(20)]

    for n, said in ((12, True), (11, False)):
        _write(tmp_path, _event(lists(n), "2026-12-20"))
        c = _look(tmp_path, "Red Deck", _text({**RED, "Placeholder R0": 2}, SIDE))["compare"]
        assert ([r["card"] for r in c["missing"]] == ["Placeholder Most"]) is said and ([r["card"] for r in c["counts"]] == ["Placeholder R0"]) is said
    for n, said in ((3, True), (4, False)):
        _write(tmp_path, _event(lists(n), "2026-12-20"))
        assert bool(_look(tmp_path, "Red Deck", _text({**RED, "Placeholder Most": 1}, SIDE))["compare"]["rare"]) is said
    each = [("Red Deck", {**RED, f"Placeholder One{i}": 1}, SIDE) for i in range(20)]
    _write(tmp_path, _event(each, "2026-12-20"))
    assert [f["place"] for f in _look(tmp_path, "Red Deck")["finishes"]] == ["1", "2", "3", "4", "5"]
    now = dict(since="2026-12-13", n=20_000, before=20_000, of="lists", share=dict(a=5.0, b=5.0), was=dict(a=3.9, b=4.1))
    pool = pools.load(str(tmp_path), FMT, SINCE)
    assert [r["name"] for r in prep.moved(pool, now)["decks"]] == ["a"]  # both are more than luck, and one is a point


def test_a_commander_is_no_part_of_the_comparison(tmp_path):
    decks = [dict(label="Placeholder Boss", rank=str(i + 1), player=f"P{i}", d_id=str(i), commanders=["Placeholder Boss"],
                  mainboard={"Placeholder Boss": 1, **{f"Placeholder Card {k}": 1 for k in range(99)}}) for i in range(6)]  # fmt: skip
    ev = dict(name="Open", date="2026-12-20", url="t/1", players=40, decks=decks)
    (tmp_path / "mtgtop8_duel-commander_events.json").write_text(json.dumps([ev]))
    pool = pools.load(str(tmp_path), "Duel Commander", SINCE)
    v = fv.build("Duel Commander", str(tmp_path), since=SINCE, today=TODAY, pool=pool)
    got = prep.build("Duel Commander", v, pool, None, "Commander\n1 Placeholder Boss\n\n" + "\n".join(f"1 Placeholder Card {k}" for k in range(98)), str(tmp_path))
    assert got["deck"] == "Placeholder Boss" and got["list"]["main"] == 99 and "Placeholder Boss" not in got["list"]["cards"]["main"]
    assert [r["card"] for r in got["compare"]["missing"] if "Boss" not in r["card"]] == ["Placeholder Card 98"]
    last = "\n".join(f"1 Placeholder Card {k}" for k in range(99)) + "\n\n1 Placeholder Boss"  # Moxfield's order, with no heading
    got = prep.build("Duel Commander", v, pool, None, last, str(tmp_path))["list"]
    assert got["main"] == 100 and "Placeholder Boss" not in got["cards"]["main"] and got["problems"] == []


def test_a_commander_nobody_has_played_is_still_your_deck(tmp_path):
    decks = [dict(label="Placeholder Boss", rank=str(i + 1), player=f"P{i}", d_id=str(i), commanders=["Placeholder Boss"],
                  mainboard={"Placeholder Boss": 1, **{f"Placeholder Card {k}": 1 for k in range(99)}}) for i in range(6)]  # fmt: skip
    ev = dict(name="Open", date="2026-12-20", url="t/1", players=40, decks=decks)
    (tmp_path / "mtgtop8_duel-commander_events.json").write_text(json.dumps([ev]))
    pool = pools.load(str(tmp_path), "Duel Commander", SINCE)
    v = fv.build("Duel Commander", str(tmp_path), since=SINCE, today=TODAY, pool=pool)
    brew = "Commander\n1 Placeholder Brewer\n\n" + "\n".join(f"1 Placeholder Card {k}" for k in range(99))
    got = prep.build("Duel Commander", v, pool, None, brew, str(tmp_path))
    assert got["deck"] is None and got["list"]["main"] == 100  # nothing on file: the Prep tab draws it as your own deck
    assert got["list"]["commanders"] == ["Placeholder Brewer"] and got["face"] == "Placeholder Brewer"
    assert "Placeholder Brewer" not in got["list"]["cards"]["main"]
    moxfield = "\n".join(f"1 Placeholder Card {k}" for k in range(99)) + "\n\n1 Placeholder Brewer"  # no heading, commander last
    got = prep.build("Duel Commander", v, pool, None, moxfield, str(tmp_path))
    assert got["list"]["commanders"] == ["Placeholder Brewer"] and got["list"]["main"] == 100 and got["list"]["problems"] == []
    one_block = "\n".join(f"1 Placeholder Card {k}" for k in range(100))  # nothing set apart: no card is taken for the commander
    got = prep.build("Duel Commander", v, pool, None, one_block, str(tmp_path))["list"]
    assert got["commanders"] == [] and any(p.startswith("No commander found") for p in got["problems"])  # and it says how to fix it


def test_cards_that_only_happen_to_sit_last_arent_the_commander(tmp_path, monkeypatch):
    """The first cut took any one or two single cards in the last block: a block of lands ending on two duals lost them both."""
    from mtg_data.ingest import build_card_pool

    monkeypatch.setattr(build_card_pool, "load_attributes", lambda fmt, data_dir: _Cards({"placeholder pet": 1}))  # a commander format's pool reads none
    ev = dict(name="Open", date="2026-12-20", url="t/1", players=40, decks=[
        dict(label="Placeholder Boss", rank="1", player="P", d_id="1", commanders=["Placeholder Boss"], mainboard={"Placeholder Boss": 1})])  # fmt: skip
    (tmp_path / "mtgtop8_duel-commander_events.json").write_text(json.dumps([ev]))
    pool = pools.load(str(tmp_path), "Duel Commander", SINCE)
    v = fv.build("Duel Commander", str(tmp_path), since=SINCE, today=TODAY, pool=pool)
    spells = "\n".join(f"1 Placeholder Card {k}" for k in range(88))
    for end in ("1 Placeholder Land One\n1 Placeholder Land Two\n10 Island", "1 Placeholder Card 98\n1 Placeholder Card 99"):
        got = prep.build("Duel Commander", v, pool, None, f"{spells}\n\n{end}", str(tmp_path))["list"]
        assert got["commanders"] == [], end  # lands, and cards that aren't legends
    got = prep.build("Duel Commander", v, pool, None, f"{spells}\n\n1 Placeholder Brewer\n1 Placeholder Boss Two", str(tmp_path))["list"]
    assert got["commanders"] == ["Placeholder Boss Two", "Placeholder Brewer"]  # two partners nobody's played together


def test_a_new_list_in_a_commander_format_is_the_deck_its_commander_says(tmp_path, monkeypatch):
    """A deck picked before stayed on the page beside a pasted list with another commander, its numbers and all."""
    from mtg_data.sim import lab_server

    decks = [dict(label="Placeholder Boss", rank=str(i + 1), player=f"P{i}", d_id=str(i), commanders=["Placeholder Boss"],
                  mainboard={"Placeholder Boss": 1, **{f"Placeholder Card {k}": 1 for k in range(99)}}) for i in range(6)]  # fmt: skip
    ev = dict(name="Open", date="2026-12-20", url="t/1", players=40, decks=decks)
    (tmp_path / "mtgtop8_duel-commander_events.json").write_text(json.dumps([ev]))
    monkeypatch.setenv("MTG_DATA_DIR", str(tmp_path))
    lab, cards = lab_server.Lab(), "\n".join(f"1 Placeholder Card {k}" for k in range(99))
    ask = lambda **body: lab.prep(dict(format="Duel Commander", since=SINCE, **body))  # noqa: E731
    assert ask(deck="Placeholder Boss")["deck"] == "Placeholder Boss"
    got = ask(list=f"Commander\n1 Placeholder Brewer\n\n{cards}")
    assert got["deck"] is None and got["list"]["commanders"] == ["Placeholder Brewer"] and ask()["deck"] is None  # and that's kept
    assert ask(list=f"Commander\n1 Placeholder Boss\n\n{cards}")["deck"] == "Placeholder Boss"
    assert ask(list=f"{cards}\n1 Placeholder Card 99")["deck"] == "Placeholder Boss"  # no commander found: the pick stands


def test_a_small_change_that_isnt_luck_is_still_small(tmp_path):
    def at(n, date):
        return _event([("Red Deck", {**RED, "Placeholder Bit": 1} if i < n else RED, SIDE) for i in range(100)] + [("Blue Deck", BLUE, SIDE)] * 900, date)

    _write(tmp_path, at(0, "2026-12-02"), at(15, "2026-12-20"))
    got = _look(tmp_path, "Red Deck")
    assert prep.told(15, 100, 0, 100) and got["lately"]["cards"] == [] and got["adopted"] == []  # 15% of a tenth of the field
