"""4.2.0: the tool names decks itself, checks each name holds one deck, and asks only when the answer matters.

Names are placeholders, except the colours."""

import json
import re
import threading
import urllib.error
import urllib.request
from http.server import ThreadingHTTPServer

import pytest
from test_format_view import _event

from mtg_data.analyze import builds
from mtg_data.analyze import format_view as fv
from mtg_data.analyze import pool as pools
from mtg_data.classify import card_rules, colours, deck_labels, deck_rule
from mtg_data.core import era, events
from mtg_data.ingest import fetch_named_lists as named
from mtg_data.ingest import refresh

FMT, SINCE, TODAY = "Standard", "2026-12-01", "2026-12-20"


@pytest.fixture(autouse=True)
def _quiet(monkeypatch, tmp_path):
    """No rules but the test's own, and card data for whatever card is asked about: "Placeholder G3" is green."""
    monkeypatch.setattr(era, "DATA_DIR", str(tmp_path))
    monkeypatch.setattr(card_rules, "shipped", list)
    monkeypatch.setattr(pools, "_attributes", lambda data_dir, fmt: _Cards())
    for k in ("MTG_DATA_DIR", "MTG_OUTPUT_DIR", "MTG_FORMAT"):
        monkeypatch.delenv(k, raising=False)


class _Cards(dict):
    def __init__(self):
        super().__init__(any=1)

    def get(self, card, default=None):
        c = card.rpartition(" ")[2][:1].upper()
        return dict(type_line="Creature", colors=[c] if c in "WUBRG" else [])


def _deck(*parts):
    """{card: 4} from ("R", 10), ("U", 5): ten red cards and five blue ones, always the same ones."""
    return {f"Placeholder {tag}{i}": 4 for tag, k in parts for i in range(k)}


BURN, TEMPO = _deck(("R", 5), ("Ra", 10)), _deck(("R", 5), ("Rb", 10))  # a third of their cards in common
NEAR = _deck(("R", 9), ("Rc", 6))  # and 60% of these with BURN's kin, below
KIN = _deck(("R", 9), ("Rd", 6))


def _mtgo(folder, rows, date="2026-12-10", kind="challenge", size=30):
    """rows: [(name or None, main)]. Named ones are named by the classifier, the rest by nobody."""
    evs, names = [], {}
    for e in range(0, len(rows), size):
        url = f"https://m/{date}/{e}"
        ds = []
        for i, (name, main) in enumerate(rows[e : e + size]):
            ds.append(dict(place=str(i + 1), deck="Unknown", player=f"P{e + i}", url=f"{url}#{i}", wins=2 + i % 2, losses=1, mainboard=main))
            if name:
                names[f"{url};{url}#{i}"] = dict(archetype=name, status="confident")
        evs.append(dict(name="Challenge", url=url, date=date, players=len(ds), event_type=kind, decks=ds, bracket=[]))
    (folder / "mtgo_challenge_latest.json").write_text(json.dumps(evs))
    (folder / "mtgo_classifications.json").write_text(json.dumps(names))


def _load(folder, since=SINCE):
    return pools.load(str(folder), FMT, since)


def _build(folder, pool=None):
    return fv.build(FMT, str(folder), since=SINCE, today=TODAY, pool=pool)


def _count(pool):
    out = {}
    for x in pool.lists:
        out[x.name] = out.get(x.name, 0) + 1
    return out


# ------------------------------------------------------------------------------------------------- colours


def test_a_name_cant_claim_a_colour_the_deck_doesnt_play(tmp_path):
    """90 lists of Mono Green Landfall were called Selesnya Landfall: the two share 85% of their cards."""
    green, white = _deck(("G", 15)), {**_deck(("G", 13)), **_deck(("W", 2))}
    _mtgo(tmp_path, [("Selesnya Landfall", white)] * 9 + [("Mono Green Landfall", green)] * 2 + [(None, green), (None, white)])
    got = _count(_load(tmp_path))
    assert got == {"Selesnya Landfall": 10, "Mono Green Landfall": 3}
    assert colours.claimed("Mono-Green Landfall") == colours.claimed("Mono Green") == {"G"} and colours.claimed("Jund Combo") == set("BRG")
    assert colours.claimed("Omniscience Combo") == colours.claimed(None) == colours.claimed("Four-Color Control") == set()
    assert colours.fits("Selesnya X", white, {}, {}) and colours.fits("Selesnya X", green, _deck(("W", 1)), _Cards())  # no card data; a sideboard counts


def test_a_card_played_for_its_other_half_doesnt_colour_the_name():
    """Gruul Aggro's second deck was about to be called Jund for a black creature with a red adventure."""
    attrs = dict(a=dict(colors=["R"], color_identity=["R"]), b=dict(colors=["B"], color_identity=["B", "R"]), c=dict(colors=["G"], color_identity=["G"]))
    assert colours.called([dict(a=20, b=4, c=8)], attrs) == "Gruul" and colours.called([dict(a=20, b=4)], attrs) == "Mono-Red"
    assert colours.played(dict(a=20, b=4), None, attrs) == dict(R=20, B=4)


# ------------------------------------------------------------------------------------------------- does one name hold two decks


def test_two_decks_under_one_name_are_named_apart_with_nobody_asked(tmp_path):
    """Every source called Dimir Uldaros "Dimir Control": they agreed, and they were wrong."""
    _mtgo(tmp_path, [("Red Deck", BURN)] * 15 + [("Red Deck", TEMPO)] * 9)
    p = _load(tmp_path)
    assert _count(p) == {"Red Deck": 15, "Mono-Red (Placeholder Rb0)": 9}
    assert p.working["Mono-Red (Placeholder Rb0)"]["was"] == "Red Deck"
    assert {r[2] for r in p.records} == set(_count(p))  # the records go with them
    v = _build(tmp_path)
    row = next(d for d in v["decks"] if d["made"])
    assert row["guess"] == 100 and not v["questions"] and not v["builds"]


def test_it_takes_the_sites_own_name_when_two_people_use_one(tmp_path):
    _mtgo(tmp_path, [("Red Deck", BURN)] * 15 + [("Red Deck", TEMPO)] * 9 + [("Red Tempo", TEMPO)])
    assert "Mono-Red (Placeholder Rb0)" in _count(_load(tmp_path))
    _mtgo(tmp_path, [("Red Deck", BURN)] * 15 + [("Red Deck", TEMPO)] * 9 + [("Red Tempo", TEMPO)] * 2)
    assert _count(_load(tmp_path)) == {"Red Deck": 15, "Red Tempo": 11}


def test_a_pet_deck_or_a_handful_of_lists_isnt_a_second_deck(tmp_path):
    _mtgo(tmp_path, [("Red Deck", BURN)] * 20 + [("Red Deck", TEMPO)] * 7)
    assert _count(_load(tmp_path)) == {"Red Deck": 27}
    lists = [pools.Decklist("Red Deck", "2026-12-10", "", "", f"P{i}" if i < 20 else "Same", "", BURN if i < 20 else TEMPO, {}) for i in range(40)]
    assert builds.split(lists, _Cards()) is None


def test_a_paper_match_between_the_two_is_a_match_and_not_a_mirror(tmp_path):
    """It was read as a mirror under the shared name, and who won was thrown away."""
    rows = [(f"A{i}", "Red Deck", f"B{i}", "Red Deck", 1 if i < 9 else 2) for i in range(12)]
    _event(tmp_path, "1", "2026-12-05", rows)
    cache = {f"u/1/{who}{i}": dict(mainboard=BURN if who == "A" else TEMPO, sideboard={}) for who in "AB" for i in range(12)}
    (tmp_path / "melee_deck_cache.json").write_text(json.dumps(cache))
    p = _load(tmp_path)
    assert sorted(m[6] for m in p.matches) == ["p1"] * 9 + ["p2"] * 3 and len(_count(p)) == 2
    v = fv.build(FMT, str(tmp_path), since=SINCE, today=TODAY, every=True)
    assert {d["name"]: (d["wins"], d["losses"]) for d in v["decks"]} in (
        {"Red Deck": (9, 3), "Mono-Red (Placeholder Rb0)": (3, 9)}, {"Red Deck": (3, 9), "Mono-Red (Placeholder Ra0)": (9, 3)})


def test_a_list_a_person_named_keeps_its_name(tmp_path):
    _mtgo(tmp_path, [("Red Deck", BURN)] * 15 + [("Red Deck", TEMPO)] * 9)
    path = tmp_path / "mtgo_classifications.json"
    got = json.loads(path.read_text())
    key = [k for k in got if k.endswith("#20")][0]
    got[key]["status"] = "human-override"
    path.write_text(json.dumps(got))
    assert _count(_load(tmp_path)) == {"Red Deck": 16, "Mono-Red (Placeholder Rb0)": 8}


# ------------------------------------------------------------------------------------------------- what's asked


def test_two_builds_of_one_deck_are_shown_inside_it_and_asked_about_once(tmp_path):
    other = [("Blue Deck", _deck(("U", 15)))] * 90
    _mtgo(tmp_path, [("Red Deck", NEAR)] * 14 + [("Red Deck", KIN)] * 10 + other)
    v = _build(tmp_path)
    assert {d["name"] for d in v["decks"]} == {"Red Deck", "Blue Deck"}  # 60% the same: one row, until somebody says
    big, small = v["builds"]["Red Deck"]
    assert (big["lists"], small["lists"]) == (14, 10) and small["wins"] + small["losses"] and small["shared"] == 60
    assert [s["main"] for s in fv.deck(FMT, "Red Deck", v, pool=_load(tmp_path))["builds"]] == [NEAR, KIN]  # a list of each to play against
    (q,) = v["questions"]
    assert q["kind"] == "split" and q["moves"] == round(100 * 10 / 114, 1) and "Placeholder Rd0" in deck_rule.ask(q)

    pool = _load(tmp_path)
    deck_rule.keep(str(tmp_path), deck_rule.answer(pool, v, q["id"], "one"))
    v = _build(tmp_path)
    assert not v["questions"] and [b["label"] for b in v["builds"]["Red Deck"]] == [None, "Placeholder Rd0"]
    card_rules.undo(str(tmp_path))
    deck_rule.keep(str(tmp_path), deck_rule.answer(pool, _build(tmp_path), q["id"], "two", "Red Kin"))
    v = _build(tmp_path)
    assert not v["questions"] and not v["builds"] and {d["name"]: d["lists"] for d in v["decks"]}["Red Kin"] == 10
    card_rules.undo(str(tmp_path))
    rule = deck_rule.answer(pool, _build(tmp_path), q["id"], "two", "  ")  # nobody has to think of a name
    assert rule["name"].startswith("Mono-Red (Placeholder Rd") and rule["from"] == ["Red Deck"]


def test_the_builds_records_add_up_to_the_decks(tmp_path):
    """A larger event gives only its bracket, and those matches were in the deck's record and in neither build's."""
    rows = [("Red Deck", NEAR)] * 14 + [("Red Deck", KIN)] * 10 + [("Blue Deck", _deck(("U", 15)))] * 8
    _mtgo(tmp_path, rows, size=32)
    path = tmp_path / "mtgo_challenge_latest.json"
    (ev,) = json.loads(path.read_text())
    big = dict(ev, url="https://m/big", players=90, decks=[dict(d, url=d["url"].replace(ev["url"], "https://m/big")) for d in ev["decks"]],
               bracket=[dict(winner=a, loser=b, games=[2, 0]) for a, b in (("P0", "P30"), ("P15", "P31"), ("P29", "P16"), ("P0", "P15"))])  # fmt: skip
    path.write_text(json.dumps([ev, big]))
    names = json.loads((tmp_path / "mtgo_classifications.json").read_text())
    (tmp_path / "mtgo_classifications.json").write_text(json.dumps(names | {k.replace(ev["url"], "https://m/big"): v for k, v in names.items()}))
    v = _build(tmp_path)
    red, two = next(d for d in v["decks"] if d["name"] == "Red Deck"), v["builds"]["Red Deck"]
    assert [sum(b[k] for b in two) for k in ("wins", "losses")] == [red["wins"], red["losses"]]
    assert two[0]["wins"] - two[1]["wins"] == sum(d["wins"] for d in ev["decks"][:14]) - sum(d["wins"] for d in ev["decks"][14:24])


def test_a_build_too_small_to_matter_is_never_asked_about(tmp_path):
    _mtgo(tmp_path, [("Red Deck", NEAR)] * 14 + [("Red Deck", KIN)] * 8 + [("Blue Deck", _deck(("U", 15)))] * 900)
    v = _build(tmp_path)
    assert v["builds"]["Red Deck"][1]["now"] < builds.MOVES and not v["questions"]


def test_never_more_than_three_questions():
    side = [dict(now=n, label=None, plays=["Placeholder"]) for n in (9, 5)]
    qs = builds.questions({f"Deck {i}": side for i in range(5)}, [(80, "Red", "Blue")], dict(share=dict(Red=30, Blue=20)))
    assert len(qs) == builds.ASK == 3 and qs[0]["kind"] == "same" and qs[0]["moves"] == 20


def test_two_names_for_the_same_cards_are_one_deck_unless_a_person_says_not(tmp_path):
    _mtgo(tmp_path, [("Red Deck", BURN)] * 12 + [("Red Aggro", BURN)] * 4)
    p = _load(tmp_path)
    assert _count(p) == {"Red Deck": 16} and p.merged == {"Red Aggro": "Red Deck"}
    card_rules.add(str(tmp_path), {"name": "Red Deck", "not_same": ["Red Aggro"]}, "2026-12-20")
    assert _count(_load(tmp_path)) == {"Red Deck": 12, "Red Aggro": 4} and not _build(tmp_path)["alike"]


def test_two_names_no_card_tells_apart_are_one_deck(tmp_path):
    """Selesnya Michelangelo at melee.gg, Selesnya Aggro at mtgtop8: 56 lists changed sides in one refresh."""
    own = [{**_deck(("R", 12)), **{f"Placeholder Rz{i}-{j}": 4 for j in range(3)}} for i in range(24)]  # any two share 80%
    rows = [("Red Deck" if i < 10 else "Red Deck Wins", main) for i, main in enumerate(own)]
    _mtgo(tmp_path, rows + [(None, {**own[0], "Placeholder Odd": 1})])
    p = _load(tmp_path)
    assert _count(p) == {"Red Deck Wins": 25} and p.merged == {"Red Deck": "Red Deck Wins"}
    assert all(x.sure for x in p.lists)  # the vote was split between two names for one deck, which is no split
    _mtgo(tmp_path, [("Red Deck Wins" if n == "Red Deck" else "Red Deck", main) for n, main in rows])
    assert set(_count(_load(tmp_path))) == {"Red Deck Wins"}  # the name we know, though fewer gave it


def test_two_names_for_nearly_the_same_cards_are_a_question(tmp_path):
    own = [{**_deck(("R", 12)), **{f"Placeholder Rz{i}-{j}": 4 for j in range(2)}} for i in range(120)]  # any two share 80%
    for i, main in enumerate(own):  # and 3 Red Decks in 5 play a card no Red Aggro does
        main["Placeholder Tell" if i < 70 and i % 5 < 3 else f"Placeholder Ry{i}"] = 4
    _mtgo(tmp_path, [("Red Deck" if i < 70 else "Red Aggro", main) for i, main in enumerate(own)])
    v = _build(tmp_path)
    (q,) = v["questions"]
    assert (q["kind"], q["deck"], q["other"], q["shared"]) == ("same", "Red Deck", "Red Aggro", 80) and not v["merged"]
    assert "one deck?" in deck_rule.ask(q)
    pool = _load(tmp_path)
    for choice, left in (("two", {"Red Deck": 70, "Red Aggro": 50}), ("one", {"Red Deck": 120})):
        deck_rule.keep(str(tmp_path), deck_rule.answer(pool, v, q["id"], choice))
        assert _count(_load(tmp_path)) == left and not _build(tmp_path)["questions"]


# ------------------------------------------------------------------------------------------------- putting a name right


def test_renaming_a_deck_the_tool_named_goes_by_its_cards(tmp_path):
    """The name it made up can change with the next refresh. The cards that make the deck don't."""
    odd = _deck(("U", 4), ("Uq", 11))
    _mtgo(tmp_path, [("Red Deck", BURN)] * 15 + [("Red Deck", TEMPO)] * 9 + [(None, odd)] * 4)
    p = _load(tmp_path)
    split, new = "Mono-Red (Placeholder Rb0)", next(n for n, w in p.working.items() if w["was"] is None)
    assert deck_rule.called(p, split, "Red Tempo") == {"name": "Red Tempo", "plays": p.working[split]["plays"][:2], "from": ["Red Deck"], "called": split}
    rule = deck_rule.called(p, new, "Blue Thing")
    assert rule["unnamed"] and set(rule["plays"]) <= set(odd)
    for r in (rule, deck_rule.called(p, split, "red  tempo")):
        deck_rule.keep(str(tmp_path), r)
    p = _load(tmp_path)
    assert {k.lower(): n for k, n in _count(p).items()} == {"red deck": 15, "red tempo": 9, "blue thing": 4} and not p.working


def test_saying_its_the_same_deck_after_all_puts_it_back(tmp_path):
    _mtgo(tmp_path, [("Red Deck", BURN)] * 15 + [("Red Deck", TEMPO)] * 9)
    p = _load(tmp_path)
    deck_rule.keep(str(tmp_path), deck_rule.called(p, "Mono-Red (Placeholder Rb0)", "Red Deck"))
    assert _count(_load(tmp_path)) == {"Red Deck": 24}
    assert _build(tmp_path)["builds"]["Red Deck"][1]["label"]  # and its builds are still told apart


def test_any_other_deck_is_renamed_by_name(tmp_path):
    _mtgo(tmp_path, [("Red Deck", BURN)] * 5 + [("Blue Deck", _deck(("U", 15)))] * 5)
    p = _load(tmp_path)
    deck_rule.keep(str(tmp_path), deck_rule.called(p, "red deck", "Burn"))
    assert _count(_load(tmp_path)) == {"Burn": 5, "Blue Deck": 5}
    for deck, name, words in (("Nonesuch", "Burn", "no deck called"), ("Red Deck", " ", "give the deck a name"), ("Red Deck", "Red Deck", "already")):
        with pytest.raises(deck_rule.NoSuchName, match=words):
            deck_rule.called(p, deck, name)


def test_the_command_saves_shows_and_takes_back(tmp_path, monkeypatch, capsys):
    _mtgo(tmp_path, [("Red Deck", BURN)] * 5)
    monkeypatch.setenv("MTG_DATA_DIR", str(tmp_path))
    monkeypatch.setattr(era, "resolve_era", lambda fmt, **k: dict(start_str=SINCE, label="x", reason="", set_name=""))
    monkeypatch.setattr(era, "previous_era", lambda fmt: None)
    assert deck_rule.main(["Burn", "--same-as", "Red Deck"]) == 0 and "Red Deck is Burn" in capsys.readouterr().out
    assert deck_rule.main(["Burn", "--theme", "Fast", "--plays", "placeholder ra1"]) == 0
    assert card_rules.mine(str(tmp_path))[0]["plays"] == ["Placeholder Ra1"]
    assert deck_rule.main(["Burn", "--never", "Placeholder Nobody"]) == 1 and "no list here plays" in capsys.readouterr().out
    assert deck_rule.main([]) == 0 and "no questions worth asking" in capsys.readouterr().out
    assert deck_rule.main(["--undo"]) == 0 and len(card_rules.mine(str(tmp_path))) == 1
    assert deck_rule.main(["--undo", "4"]) == 1


def test_a_rule_that_makes_no_sense_isnt_kept(tmp_path):
    for bad in ({"name": ""}, {"name": "A"}, {"name": "A", "plays": ["x"]}, {"name": "A", "theme": "t"}, {"name": "A", "same_as": ["a"]},
                {"name": "A", "never": "x"}, {"name": "A" * 61, "never": ["x"]}):  # fmt: skip
        with pytest.raises(ValueError):
            card_rules.add(str(tmp_path), bad, "2026-12-20")
    assert not (tmp_path / card_rules.MINE).exists()


# ------------------------------------------------------------------------------------------------- the page's server


@pytest.fixture
def server(tmp_path, monkeypatch):
    from mtg_data.sim import lab_server

    _mtgo(tmp_path, [("Red Deck", NEAR)] * 14 + [("Red Deck", KIN)] * 10 + [("Blue Deck", _deck(("U", 15)))] * 90)
    monkeypatch.setenv("MTG_DATA_DIR", str(tmp_path))
    httpd = ThreadingHTTPServer(("127.0.0.1", 0), lab_server.handler_for(lab_server.Lab()))
    threading.Thread(target=httpd.serve_forever, daemon=True).start()

    def ask(path, **body):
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


def test_an_answer_on_the_page_is_kept_and_can_be_taken_back(server):
    q = server("/api/format-view")[1]["questions"][0]
    code, got = server("/api/name-rule", question=q["id"], choice="two", name="Red Kin")
    assert code == 200 and got["saved"].startswith("Saved: Red Deck with ")
    v = server("/api/format-view")[1]
    assert "Red Kin" in {d["name"] for d in v["decks"]} and not v["questions"] and len(v["rules"]) == 1
    code, got = server("/api/name-rule", question=q["id"], choice="two", name="Red Kin")
    assert code == 400 and "settled already" in got["error"]
    assert server("/api/name-rule", undo=True)[1]["saved"].startswith("Taken back: ")
    assert server("/api/format-view")[1]["questions"][0]["id"] == q["id"]
    assert server("/api/name-rule", undo=True)[0] == 400
    assert server("/api/name-rule", deck="Red Deck", name="Burn")[0] == 200
    assert "Burn" in {d["name"] for d in server("/api/format-view")[1]["decks"]}


# ------------------------------------------------------------------------------------------------- the lists others have named

PAGE = """<tr><td><input type=checkbox></td><td class=S12><a href=/event?e=9&d=77&f=ST>Red Tempo</a></td>
<td class=G11><a class=player href=/search?player=Ann>Ann &amp; Co</a></td><td><a href=/event?e=9&f=ST>Placeholder Open</a></td><td>1</td><td>12/12/26</td></tr>
<tr><td><a href=/event?e=8&d=66&f=ST>Red Tempo</a></td><td><a class=player href=/search?player=Bo>Bo</a></td>
<td><a href=/event?e=8&f=ST>Old Open</a></td><td>1</td><td>02/11/26</td></tr>"""


def _site(asked):
    def get(url, timeout=20):
        asked.append(url)
        if "format?" in url:
            return "20 decks <a href=archetype?a=1&meta=2&f=ST>Red</a> 40 %"
        return PAGE if "archetype?" in url else "\n".join(f"4 {c}" for c in TEMPO) if "mtgo?" in url else None

    return get


def test_a_deck_page_is_read_and_a_list_on_file_isnt_asked_for_again(tmp_path):
    assert named.rows(PAGE)[0] == dict(d_id="77", label="Red Tempo", player="Ann & Co", event="Placeholder Open", date="2026-12-12")
    asked = []
    ok, detail, n = named.fetch(FMT, str(tmp_path), SINCE, get=_site(asked), wait=lambda s: None)
    assert ok and n == 1 and "1 of them new" in detail and len(asked) == 3  # the November one is before the era
    ok, _detail, n = named.fetch(FMT, str(tmp_path), SINCE, get=_site(asked), wait=lambda s: None)
    assert ok and n == 1 and len(asked) == 5
    assert named.fetch(FMT, str(tmp_path), SINCE, get=lambda u: None, wait=lambda s: None)[0] is False
    assert len(json.loads(open(named.path(str(tmp_path), FMT)).read())["lists"]) == 1  # a failure keeps what there was
    assert named.fetch("Duel Commander", str(tmp_path), SINCE, get=lambda u: 1 / 0)[0]


def test_it_stops_when_its_time_is_up_and_says_whats_left(tmp_path):
    t = iter(range(0, 1000, 25))
    ok, detail, n = named.fetch(FMT, str(tmp_path), SINCE, minutes=1, get=_site([]), clock=lambda: next(t), wait=lambda s: None)
    assert ok and n in (0, 1) and (n == 1 or "1 more to ask for next time" in detail)


def test_those_lists_name_others_and_count_toward_nothing(tmp_path):
    _mtgo(tmp_path, [(None, TEMPO)] * 3 + [("Blue Deck", _deck(("U", 15)))])
    before = _load(tmp_path)
    named.fetch(FMT, str(tmp_path), SINCE, get=_site([]), wait=lambda s: None)
    after = _load(tmp_path)
    assert len(after.lists) == len(before.lists) == 4 and _count(after) == {"Red Tempo": 3, "Blue Deck": 1}
    assert not [x for x in after.lists if x.name == "Red Tempo" and x.sure]  # one list agreeing is a guess


def test_refresh_says_whats_worth_asking_and_doesnt_call_it_a_problem(tmp_path, monkeypatch):
    _mtgo(tmp_path, [("Red Deck", NEAR)] * 14 + [("Red Deck", KIN)] * 10 + [("Blue Deck", _deck(("U", 15)))] * 90)
    monkeypatch.setattr(refresh, "can_browse", lambda: True)
    monkeypatch.setattr(refresh, "folders", lambda fmt: (str(tmp_path), str(tmp_path)))
    monkeypatch.setattr(era, "resolve_era", lambda fmt, **k: dict(start_str=SINCE, label="x", reason="", set_name=""))
    monkeypatch.setattr(era, "previous_era", lambda fmt: None)
    rows = refresh.one_format(FMT, runner=lambda argv, env: 0)
    assert [r[0] for r in rows if r[1] == "ask"] == ["names"] and "one deck or two?" in rows[-1][2]
    code, lines = refresh.summary({FMT: rows})
    assert code == 0 and any("Red Deck" in line for line in lines)


def test_refresh_fetches_them_for_a_format_whose_decks_have_names(monkeypatch):
    monkeypatch.setattr(refresh, "can_browse", lambda: True)
    got = [s.cmd for s in refresh.steps("Standard", "notes") if s]
    assert got.index("fetch-named-lists") < got.index("fetch-mtgo") and refresh.steps("Standard", "x")[1].soft
    assert "fetch-named-lists" not in [s.cmd for s in refresh.steps("Duel Commander", "notes") if s]


# ------------------------------------------------------------------------------------------------- two lists in a day, and old references


def test_a_league_and_a_challenge_on_one_day_are_two_lists(tmp_path):
    """The league's list took the Challenge's copy at mtgtop8, and the Challenge's then counted twice."""
    def ev(url, main):
        return dict(name="E", url=url, date="2026-12-10", decks=[dict(player="Ann", url=f"{url}#1", place="1", mainboard=main)])

    (tmp_path / "mtgo_5-0_latest.json").write_text(json.dumps([ev("m/league", TEMPO)]))
    (tmp_path / "mtgo_challenge_latest.json").write_text(json.dumps([ev("m/challenge", BURN)]))
    top = ev("t/9", BURN)
    top["decks"][0].update(label="Red Deck", player="ann")
    (tmp_path / "mtgtop8_standard_events.json").write_text(json.dumps([top]))
    lists = _load(tmp_path).lists
    assert sorted((x.url, x.name) for x in lists) == [("m/challenge#1", "Red Deck"), ("m/league#1", None)]


def test_a_deck_from_this_era_is_named_by_this_eras_references(tmp_path):
    ref = dict(mainboard=BURN, decks=3)
    refs = {"Old Red": dict(ref, era="2026-06-01"), "Decklist": dict(ref, mainboard=TEMPO, era="2026-11-10")}

    def resolver():
        cache = {"u": dict(mainboard=BURN), "v": dict(mainboard=TEMPO)}
        return deck_labels.Resolver(str(tmp_path), refs=refs, cache=cache, overrides={})

    assert resolver().resolve("u", "My Brew").name == "Old Red"
    r = resolver()
    r.on("2026-12-10")
    assert r.resolve("u", "My Brew").name == "My Brew"
    assert r.resolve("v", "Red Tempo").name == "Red Tempo"  # a reference called "Decklist" names nothing


# ------------------------------------------------------------------------------------------------- the notes nobody has to clear


def test_no_run_leaves_a_queue_behind(tmp_path, monkeypatch, capsys):
    """1,429 decks were waiting in the review note on 2026-12-25, and 1,286 of them already had a name."""
    from mtg_data.classify import classify_decks as cd

    _mtgo(tmp_path, [(None, BURN)])
    monkeypatch.setattr(cd, "CHALL_JSON", str(tmp_path / "mtgo_challenge_latest.json"))
    monkeypatch.setattr(cd, "DUMP_JSON", str(tmp_path / "none.json"))
    monkeypatch.setattr(cd, "CLASS_FILE", str(tmp_path / "mtgo_classifications.json"))
    monkeypatch.setattr(cd, "load_refs", dict)
    wrote = []
    monkeypatch.setattr(cd, "write_review_queue", lambda decks, day: wrote.append(len(decks)))
    for argv, n in ((["x"], []), (["x", "--queue"], [1])):
        monkeypatch.setattr("sys.argv", argv)
        cd.main()
        assert wrote == n
    assert "No reference fits" in capsys.readouterr().out


def test_an_untouched_mislabel_note_rules_on_nothing(tmp_path, monkeypatch):
    """Its lines came filled in, so running apply-corrections on a note nobody had read ruled on all 232 decks in it. And a
    line somebody blanked was read as the "---" two lines under it."""
    from mtg_data.classify import apply_corrections as ac
    from mtg_data.classify import build_refs_from_melee as br

    monkeypatch.setattr(br, "_PROJECT_DIR", str(tmp_path))
    m = dict(confidence="high", url="https://melee.gg/x", player="Ann", tournament="Open", labeled_arch="Red Deck", labeled_score=10,
             labeled_ratio=0.2, card_arch="Blue Deck", card_score=50, card_ratio=0.9, mainboard=BURN)  # fmt: skip
    path = br.write_mislabel_report([m, dict(m, url="https://melee.gg/y", player="Bo")], "2026-12-20")
    text = open(path, encoding="utf-8").read()
    assert text.count("Decision:\n") == 2
    assert [d["decision"].strip() for d in map(re.Match.groupdict, ac.DECISION_RE.finditer(text))] == ["", ""]
    assert ac.DECISION_RE.search("Decision:  Red Deck \n")["decision"] == "Red Deck"


def test_the_status_file_says_how_the_names_came(tmp_path, monkeypatch, capsys):
    monkeypatch.setenv("MTG_DATA_DIR", str(tmp_path))
    monkeypatch.setattr(named, "fetch", lambda *a, **k: (False, "none of them loaded", 0))
    assert named.main(["--since", SINCE]) == 1 and events.load_status(str(tmp_path))[named.SOURCE]["ok"] is False


def test_one_players_wrong_name_is_put_right(tmp_path):
    """Names on paper events are typed by hand. Six players on Izzet Mission were down as two other decks, too few under
    either for builds.apart to see, and their 32 matches were on the wrong records."""
    red, blue, green = ({f"Placeholder {c}{i}": 4 for i in range(15)} for c in "RUG")
    lists = [pools.Decklist("Red Deck", "2026-12-10", "E", "", f"R{i}", f"r/{i}", red, {}, "melee") for i in range(6)]
    lists += [pools.Decklist("Blue Deck", "2026-12-10", "E", "", f"U{i}", f"u/{i}", blue, {}, "melee") for i in range(6)]
    lists += [pools.Decklist("Red Deck", "2026-12-10", "E", "", "Wrong", "w/1", blue, {}, "melee"),
              pools.Decklist("Red Deck", "2026-12-10", "E", "", "Ruled", "w/2", blue, {}, "melee"),
              pools.Decklist("Red Deck", "2026-12-10", "E", "", "Neither", "w/3", green, {}, "melee")]  # fmt: skip
    entries = {("E", x.player): dict(deck=x.name, url=x.url) for x in lists}
    matches = [("E", "2026-12-10", "Wrong", "Red Deck", "R1", "Red Deck", "mirror")]
    out, matches = pools._refiled(lists, (), card_rules.Rules(rules=[]), {}, {"w/2"}, matches, entries)
    assert {x.player: x.name for x in out if x.url.startswith("w/")} == {"Wrong": "Blue Deck", "Ruled": "Red Deck", "Neither": "Red Deck"}
    assert [x.name for x in out[:12]] == [x.name for x in lists[:12]]
    assert entries["E", "Wrong"]["deck"] == "Blue Deck" and matches[0][3:6] == ("Blue Deck", "R1", "Red Deck")
