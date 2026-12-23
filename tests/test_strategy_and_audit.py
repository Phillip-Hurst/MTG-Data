"""
4.0.0 framework: hand-coded cards are registered and checked against their text (card-audit), Scry and
Surveil are read from Forge's scripts so Preordain and Consider play as written, and a player chooses a
posture each turn (strategy.py) under a playstyle that can differ per matchup.

Self-contained: the Forge scripts these tests need are written here, in Forge's syntax, for the tests.
"""

import json
import os

import pytest

from mtg_data.sim import card_audit, cardpool, coverage, engine, formats, strategy
from mtg_data.sim import forge as forgemod
from mtg_data.sim import matchup_lab as lab

HERE = os.path.dirname(os.path.abspath(__file__))
with open(os.path.join(HERE, "fixtures", "sim_atomic.json"), encoding="utf-8") as _fh:
    ATOMIC = json.load(_fh)

SCRIPTS = """
Name:Preordain
ManaCost:U
Types:Sorcery
A:SP$ Scry | ScryNum$ 2 | SubAbility$ Draw1
SVar:Draw1:DB$ Draw
---
Name:Consider
ManaCost:U
Types:Instant
A:SP$ Surveil | Amount$ 1 | SubAbility$ Draw1
SVar:Draw1:DB$ Draw | Defined$ You | NumCards$ 1
---
Name:Ponder
ManaCost:U
Types:Sorcery
A:SP$ RearrangeTopOfLibrary | Defined$ You | NumCards$ 3 | MayShuffle$ True | SubAbility$ Draw1
SVar:Draw1:DB$ Draw | Defined$ You | NumCards$ 1
"""
FORGE = {f[0]["name"]: f for f in (forgemod.parse_script(b.strip()) for b in SCRIPTS.split("---")) if f}


@pytest.fixture(autouse=True)
def _db():
    engine.set_db(ATOMIC)
    engine.set_forge(FORGE)
    engine._CACHE.clear()


def _game(ident="UB"):
    deck = {"cards": ["Island"] * 60, "commander": None, "ident": ident}
    return engine.Game(deck, dict(deck), formats.profile("Modern"), 0)


def _land(card="Island", c="U"):
    return dict(info={"c": c, "t": (card,), "e": "untapped", "n": 1}, ready=0, name=card, card=engine.card_for(card, c))


def _bf(name, ident="UBRG", **kw):
    c = engine.card_for(name, ident)
    b = dict(card=c, p=c["p"], t=c["tough"], kw=set(c["kw"]), token=False, cmd=False, sick=False)
    b.update(kw)
    return b


def _cards(*names):
    return [engine.card_for(n, "UBR") for n in names]


# ---------------------------------------------------------------- card-audit and the register


def test_every_special_entry_is_registered_and_the_register_has_no_strays():
    reg = card_audit.load_register()
    named = engine.named_in_engine()
    unregistered = [n for n in engine.SPECIAL if n not in reg["cards"] and n not in reg["not_cards"]]
    assert not unregistered, f"hand-coded but not in config/hand_coded.json: {unregistered}"
    stale = [n for n in reg["cards"] if n not in named]
    assert not stale, f"in config/hand_coded.json but engine.py no longer names them: {stale}"
    assert all(set(e) >= {"why", "checked"} for e in reg["cards"].values())


def test_unchecked_hand_coded_cards_dont_count_as_played_in_full(monkeypatch):
    name = "Malcolm, Alluring Scoundrel"
    monkeypatch.setattr(card_audit, "_REG", {"cards": {name: {"why": "test", "checked": None}}, "not_cards": []})
    assert coverage.card_status(name, ATOMIC)[0] == "hand-coded (unchecked)"
    cov = coverage.summarise([name], ATOMIC)
    assert cov["played_in_full_pct"] == 0 and name in cov["not_in_full"]
    reg = {"cards": {name: {"why": "test", "checked": "2026-12-22"}}, "not_cards": []}
    monkeypatch.setattr(card_audit, "_REG", reg)
    assert coverage.card_status(name, ATOMIC)[0] == "hand-coded"
    assert coverage.summarise([name], ATOMIC)["played_in_full_pct"] == 100.0


def test_the_audit_sees_what_forge_would_play():
    idx = cardpool.Index(ATOMIC)
    assert card_audit.forge_reading("Preordain", "Preordain", FORGE) == ("full", [])
    assert card_audit.forge_reading("Damnation", "Damnation", FORGE)[0] == "no script"
    assert "Preordain" not in card_audit.hand_coded_names(idx)  # retired: Forge's script plays it now


# ---------------------------------------------------------------- Scry and Surveil, as written


def test_preordain_scries_two_then_draws():
    g = _game()
    P = g.us
    P.turn, P.lands, P.hand = 5, [_land() for _ in range(5)], []
    P.lib = _cards("Island", "Swamp", "Counterspell", "Lightning Bolt")
    engine.card_for("Preordain", "U")
    assert engine.AUTO["Preordain"]["spell"] == [("scry", 2), ("draw", 1)]
    g.resolve(P, engine.card_for("Preordain", "U"), g.op)
    # five lands down: both scried lands go to the bottom, and the draw is the card under them
    assert [x["face"] for x in P.hand] == ["Counterspell"]
    assert [x["face"] for x in P.lib] == ["Lightning Bolt", "Island", "Swamp"]


def test_preordain_keeps_a_land_it_needs():
    g = _game()
    P = g.us
    P.turn, P.lands, P.hand = 3, [_land()], []
    P.lib = _cards("Island", "Counterspell", "Lightning Bolt")
    g.resolve(P, engine.card_for("Preordain", "U"), g.op)
    assert [x["face"] for x in P.hand] == ["Island"]


def test_consider_surveils_into_the_graveyard():
    g = _game()
    P = g.us
    P.turn, P.lands, P.hand = 5, [_land() for _ in range(5)], []
    P.lib = _cards("Swamp", "Counterspell")
    g.resolve(P, engine.card_for("Consider", "U"), g.op)
    assert [x["face"] for x in P.hand] == ["Counterspell"]
    assert "Swamp" in [x["face"] for x in P.gy]  # surveil feeds the graveyard, unlike scry


# ---------------------------------------------------------------- threat assessment and postures


def test_sheoldred_wins_alone_and_malcolm_needs_a_partner():
    g = _game()
    sheo = _bf("Sheoldred, the Apocalypse")
    mal = _bf("Malcolm, Alluring Scoundrel")
    g.us.board = [sheo, mal]
    assert strategy.threat_profile(g, g.us, sheo)["wins_alone"]
    assert not strategy.threat_profile(g, g.us, mal)["wins_alone"]


def test_a_sweeper_against_the_creature_deck_means_control():
    g = _game("UBG")
    P, opp = g.us, g.op
    P.lands = [_land("Swamp", "B") for _ in range(4)]
    P.hand = _cards("Damnation", "Grizzly Bears")
    opp.lib = _cards(*(["Grizzly Bears"] * 20 + ["Counterspell"] * 10))
    opp.board = [_bf("Grizzly Bears"), _bf("Grizzly Bears")]
    assert strategy.posture(g, P, "control") == "control"
    assert strategy.posture(g, P, "aggro") == "race"
    assert strategy.sweeper_kills(P, engine.card_for("Grizzly Bears", "G"))
    opp.lib = _cards(*(["Counterspell"] * 30))  # not the creature deck: no reason to sandbag
    opp.board = []
    assert strategy.posture(g, P, "control") == "defend"


def test_midrange_survives_first_when_their_board_kills_us_soon():
    g = _game()
    g.us.life = 4
    g.op.board = [_bf("Grizzly Bears"), _bf("Grizzly Bears")]
    assert strategy.posture(g, g.us, "midrange") == "survive"


def test_control_waits_for_the_two_for_one():
    g = _game("UBG")
    P, opp = g.us, g.op
    P.lands = [_land("Swamp", "B") for _ in range(4)]
    P.hand = _cards("Damnation")
    opp.board = [_bf("Grizzly Bears")]
    P.posture = "control"
    g.try_sweeper(P, opp, P.sources())
    assert len(opp.board) == 1 and P.hand  # one creature: hold the wipe (greedy would trade it 1-for-1)
    P.posture = "develop"
    assert g.try_sweeper(P, opp, P.sources()) == [] and not opp.board
    P.hand = _cards("Damnation")
    g.token(opp, 1, 1)
    g.token(opp, 1, 1)
    P.posture = "develop"
    g.try_sweeper(P, opp, P.sources())
    assert len(opp.board) == 2  # greedy: two 1/1s aren't worth a card
    P.posture = "control"
    g.try_sweeper(P, opp, P.sources())
    assert not opp.board  # control: two for one


# ---------------------------------------------------------------- a playstyle per matchup


def _fd():
    fd = lab.FormatData.__new__(lab.FormatData)
    fd.prof = formats.profile("Modern")
    fd.min_lists = 1
    fd.atomic = ATOMIC
    fd.index = cardpool.Index(ATOMIC)
    fd.scripts = FORGE
    fd.since = None
    fd.report = {"lists_read": 2}
    bears = ["Forest"] * 24 + ["Grizzly Bears"] * 36
    burn = ["Mountain"] * 24 + ["Lightning Bolt"] * 36
    fd.pools = {
        "Bears": {"lists": [{"id": "b", "cards": bears, "commander": None, "ident": "G"}], "count": 1, "share": 50.0},
        "Burn": {"lists": [{"id": "r", "cards": burn, "commander": None, "ident": "R"}], "count": 1, "share": 50.0},
    }
    return fd


DECK = "24 Swamp\n12 Island\n4 Damnation\n4 Counterspell\n4 Preordain\n4 Consider\n4 Murktide Regent\n4 Opt\n"


def test_each_matchup_plays_its_own_playstyle_and_reuses_the_rest(monkeypatch, tmp_path):
    monkeypatch.setattr(lab, "CHUNK", 4)
    fd = _fd()
    deck = fd.deck(DECK)
    st = fd.state(deck, fd.variants(deck), ["Bears", "Burn"], "greedy", policies={"Bears": "control"})
    assert st["policies"] == {"Bears": "control-tapout", "Burn": "aggro-tapout"}  # names from 3.2 still work
    out = lab.run(st, 8, workers=1, checkpoints=str(tmp_path))
    assert out["results"]["as is"]["Burn"]["turns in posture race"] is not None
    st2 = fd.state(deck, fd.variants(deck), ["Bears", "Burn"], "greedy", policies={"Bears": "adaptive"})
    again = lab.run(st2, 8, workers=1, checkpoints=str(tmp_path))
    assert (again["resumed"], again["games_played"]) == (8, 8)  # Burn kept its games; Bears replayed
    with pytest.raises(lab.LabError, match="playstyle"):
        fd.state(deck, fd.variants(deck), ["Bears"], "sideways")


def test_a_checked_card_with_named_gaps_is_partial(monkeypatch):
    name = "Malcolm, Alluring Scoundrel"
    reg = {"cards": {name: {"why": "test", "checked": "2026-12-22", "missing": ["chorus counters"]}}, "not_cards": []}
    monkeypatch.setattr(card_audit, "_REG", reg)
    status, why = coverage.card_status(name, ATOMIC)
    assert status == "partial" and "chorus counters" in why[0]


# ---------------------------------------------------------------- roles (Flores) and the defend posture


def test_whoever_kills_first_is_the_beatdown():
    deck = {"cards": ["Island"] * 60, "commander": None, "ident": "WUBRG"}
    g = engine.Game(deck, None, formats.profile("Standard"), 0)
    P, Q = g.us, g.op
    for _ in range(3):
        g.token(P, 3, 3)
    g.token(Q, 1, 1)
    assert strategy.role(g, P) == "beatdown" and strategy.role(g, Q) == "control"
    assert strategy.posture(g, P, "midrange") == "race"
    assert strategy.posture(g, P, "control") != "race"  # control never takes the beatdown role


def test_defending_keeps_a_creature_home_when_attacking_lets_damage_through():
    deck = {"cards": ["Island"] * 60, "commander": None, "ident": "WUBRG"}
    g = engine.Game(deck, None, formats.profile("Standard"), 0)
    P, Q = g.us, g.op
    g.token(P, 2, 2)
    g.token(Q, 2, 2)
    for b in P.board + Q.board:
        b["sick"] = False
    P.posture = "defend"
    assert g.needed_home(P, [], P.board[0])  # their 2/2 gets in if ours attacks
    P.posture = "race"
    assert not g.needed_home(P, [], P.board[0])


# ---------------------------------------------------------------- 4.0.0: position and pacing


def test_playstyles_are_position_and_pacing_and_old_names_map():
    assert len(strategy.PLAYSTYLES) == 9
    assert strategy.playstyle("greedy") == strategy.DEFAULT == "aggro-tapout"
    assert strategy.playstyle("plan") == "aggro-adaptive"
    assert strategy.label("midrange-cautious") == "Midrange, Cautious"
    with pytest.raises(ValueError, match="playstyle"):
        strategy.playstyle("sideways")


def _cautious(hand, lands, position="control"):
    """A cautious game on turn 3 with untapped Islands and Swamps, against a deck of Grizzly Bears."""
    deck = {"cards": ["Island"] * 60, "commander": None, "ident": "UBRG"}
    g = engine.Game(deck, dict(deck), formats.profile("Modern"), 0, policy=f"{position}-cautious")
    P, opp = g.us, g.op
    P.turn, opp.turn, P.posture = 3, 3, strategy.posture(g, P, position)
    P.lands = [_land(n, c) for n, c in lands]
    P.hand = _cards(*hand)
    opp.lib = _cards(*(["Murktide Regent"] * 30))
    return g, P, opp


U, B = ("Island", "U"), ("Swamp", "B")


def test_a_threat_waits_for_an_answer_behind_it_and_then_goes_down_with_one_up():
    name = "Malcolm, Alluring Scoundrel"
    g, P, opp = _cautious([name, "Counterspell"], [U, U, B])
    threat, srcs = P.hand[0], P.sources()
    cost = len(engine.castable(P, threat, srcs)[0])
    assert g.keep_answer_up(P, opp, [threat], srcs, False) == []  # three mana: it can't have both
    P.lands += [_land() for _ in range(cost + 2 - 3)]
    assert g.keep_answer_up(P, opp, [threat], P.sources(), False) == [threat]


def test_a_threat_waits_two_turns_at_most():
    g, P, opp = _cautious(["Malcolm, Alluring Scoundrel", "Counterspell"], [U, U, B])
    threat, seen = P.hand[0], []
    for P.turn in (3, 4, 5):
        g.keep_answer_up(P, opp, [threat], P.sources(), True)  # main phase 1 and 2 count once
        seen.append(bool(g.keep_answer_up(P, opp, [threat], P.sources(), False)))
    assert seen == [False, False, True]


def test_instant_removal_is_an_answer_only_when_it_kills_something_they_play():
    g, P, opp = _cautious(["Fatal Push", "Counterspell"], [U, B])
    push = P.hand[0]
    assert push["instant"] and "removal" in push["roles"]
    opp.lib = _cards(*(["Counterspell"] * 30))
    assert not g.answers(P, opp, push)  # no creatures: nothing to hold it for
    g.kill_memo.clear()
    opp.lib = _cards(*(["Malcolm, Alluring Scoundrel"] * 30))
    assert g.answers(P, opp, push)
    assert g.answers(P, opp, P.hand[1])  # a counterspell always is


def test_removal_alone_makes_a_threat_wait():
    g, P, opp = _cautious(["Malcolm, Alluring Scoundrel", "Fatal Push"], [U, B])
    opp.lib = _cards(*(["Malcolm, Alluring Scoundrel"] * 30))
    threat = P.hand[0]
    assert engine.castable(P, threat, P.sources())
    assert g.keep_answer_up(P, opp, [threat], P.sources(), False) == []
    P.hand = [threat]  # nothing to hold: tap out
    assert g.keep_answer_up(P, opp, [threat], P.sources(), False) == [threat]


def test_the_swamp_pays_the_generic_cost_when_counterspell_needs_the_islands():
    g, P, opp = _cautious(["Malcolm, Alluring Scoundrel", "Counterspell"], [U, U, B, U])  # {1}{U}, then {U}{U}
    threat = P.hand[0]
    assert g.keep_answer_up(P, opp, [threat], P.sources(), False) == [threat]
    left, ok = g.cast(P, threat, P.sources(), opp, prefer=g.saver(P, opp, threat, P.sources()))
    assert ok and g.mana_only(P, P.hand[0], left) is not None
    g, P, opp = _cautious(["Malcolm, Alluring Scoundrel", "Counterspell"], [U, U, B, B])  # one blue short
    assert g.keep_answer_up(P, opp, [P.hand[0]], P.sources(), False) == []


def test_a_racing_deck_taps_out_until_its_threat_is_down():
    g, P, opp = _cautious(["Malcolm, Alluring Scoundrel", "Counterspell"], [U, U, B], position="aggro")
    threat = P.hand[0]
    assert g.keep_answer_up(P, opp, [threat], P.sources(), False) == [threat]
    P.board = [_bf("Murktide Regent")]
    assert g.keep_answer_up(P, opp, [threat], P.sources(), False) == []


def test_the_page_brings_saved_playstyles_up_to_date(monkeypatch, tmp_path):
    from mtg_data.sim import lab_server

    f = tmp_path / "s.json"
    f.write_text(json.dumps({"policy": "adaptive", "styles": {"Bears": "hold", "Burn": "gone"}}), encoding="utf-8")
    monkeypatch.setattr(lab_server, "SETTINGS", str(f))
    st = lab_server._settings()
    assert st["policy"] == "midrange-cautious" and st["styles"] == {"Bears": "aggro-cautious"}
