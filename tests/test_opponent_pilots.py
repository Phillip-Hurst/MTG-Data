"""
4.0.0: opponents piloted as their decks are in coverage (strategy.pilot, Game.pilot), and the cards two of
those decks can't play without: pump spells, landfall and Auras.

The Forge scripts these tests need are written here, in Forge's syntax, for the tests.
"""

import json
import os

import pytest

from mtg_data.sim import engine, formats, strategy
from mtg_data.sim import forge as forgemod

HERE = os.path.dirname(os.path.abspath(__file__))
with open(os.path.join(HERE, "fixtures", "sim_atomic.json"), encoding="utf-8") as _fh:
    ATOMIC = json.load(_fh)


def _card(name, cost, mv, types, text="", p=None, t=None, sub=(), sup=(), cols="G", kw=()):
    c = dict(name=name, manaCost=cost, manaValue=mv, types=list(types), subtypes=list(sub), supertypes=list(sup),
             text=text, colors=list(cols), colorIdentity=list(cols), keywords=list(kw), legalities={"Modern": "Legal"},
             layout="normal", type=" ".join([*sup, *types]))  # fmt: skip
    if p is not None:
        c.update(power=str(p), toughness=str(t))
    return [c]


EXTRA = {
    "Doubling Monk": _card("Doubling Monk", "{1}{G}", 2, ["Creature"], "Trample\nLandfall", 1, 2, ["Monk"],
                           ["Legendary"], kw=["Trample"]),
    "Big Growth": _card("Big Growth", "{G}", 1, ["Instant"], "Target creature gets +4/+4 until end of turn."),
    "Paper Armor": _card("Paper Armor", "{W}", 1, ["Enchantment"], "Enchant creature\nEnchanted creature gets",
                         sub=["Aura"], cols="W"),
    "Fox Tailor": _card("Fox Tailor", "{1}{W}", 2, ["Creature"], "Whenever an Aura", 2, 2, ["Fox"], ["Legendary"], "W"),
    "Plain Robe": _card("Plain Robe", "{W}", 1, ["Enchantment"], "Enchant creature\nEnchanted creature gets",
                        sub=["Aura"], cols="W"),
}  # fmt: skip
SCRIPTS = """
Name:Doubling Monk
ManaCost:1 G
Types:Legendary Creature Monk
PT:1/2
K:Trample
T:Mode$ ChangesZone | Origin$ Any | Destination$ Battlefield | ValidCard$ Land.YouCtrl | TriggerZones$ Battlefield | Execute$ TrigPump
SVar:TrigPump:DB$ Pump | NumAtt$ Double
---
Name:Big Growth
ManaCost:G
Types:Instant
A:SP$ Pump | ValidTgts$ Creature | NumAtt$ +4 | NumDef$ +4
---
Name:Paper Armor
ManaCost:W
Types:Enchantment Aura
K:Enchant:Creature
S:Mode$ Continuous | AffectedDefined$ Enchanted | Affected$ Creature | AddPower$ X | AddToughness$ X | AddKeyword$ First Strike
SVar:X:Count$Valid Enchantment.YouCtrl
---
Name:Plain Robe
ManaCost:W
Types:Enchantment Aura
K:Enchant:Creature
S:Mode$ Continuous | AffectedDefined$ Enchanted | Affected$ Creature | AddPower$ 1 | AddToughness$ 1
---
Name:Fox Tailor
ManaCost:1 W
Types:Legendary Creature Fox
PT:2/2
T:Mode$ ChangesZone | Origin$ Any | Destination$ Battlefield | ValidCard$ Aura.YouCtrl+wasCastByYou | TriggerZones$ Battlefield | Execute$ TrigSearch
SVar:TrigSearch:DB$ ChangeZone | Origin$ Library | Destination$ Battlefield | ChangeType$ Aura.CanEnchantSource+cmcLEX | ChangeNum$ 1 | AttachedTo$ Self
"""  # noqa: E501
FORGE = {f[0]["name"]: f for f in (forgemod.parse_script(b.strip()) for b in SCRIPTS.split("---")) if f}


@pytest.fixture(autouse=True)
def _db():
    engine.set_db({**ATOMIC, **EXTRA})
    engine.set_forge(FORGE)
    engine._CACHE.clear()


def _cards(*names):
    return [engine.card_for(n, "WUBRG") for n in names]


def _land(name="Island", c="U"):
    info = {"c": c, "t": (name,), "e": "untapped", "n": 1}
    return dict(info=info, ready=0, name=name, card=engine.card_for(name, c))


def _bf(name, **kw):
    c = engine.card_for(name, "WUBRG")
    b = dict(card=c, p=c["p"], t=c["tough"], kw=set(c["kw"]), token=False, cmd=False, sick=False)
    b.update(kw)
    return b


def _game(style=None):
    deck = {"cards": ["Island"] * 60, "commander": None, "ident": "WUBRG"}
    g = engine.Game(deck, dict(deck), formats.profile("Modern"), 0)
    g.us.turn = g.op.turn = 4
    g.turn_id = 8
    if style:
        g.styles["them"] = style
    return g, g.op, g.us  # the opponent is the pilot here; we are who it plays against


PATIENT = strategy.Style("midrange", "tapout", 1, False, None)


def _open_mana(g, P, V):
    """V has two Islands up and four cards from a list half made of Counterspells."""
    P.lands = [_land() for _ in range(7)]
    V.lands, V.untapped = [_land(), _land()], ["U", "U"]
    V.lib = _cards(*(["Counterspell", "Island"] * 15))
    V.hand = _cards("Island", "Island", "Counterspell", "Island")
    return _cards("Murktide Regent")[0]


def test_a_patient_pilot_waits_a_turn_for_open_counter_mana_then_goes():
    g, P, V = _game(PATIENT)
    key = _open_mana(g, P, V)
    P.hand = [key]
    assert g.counter_odds(P, V, key, []) > strategy.COUNTER_ODDS
    assert g.pilot(P, V, [key], P.sources(), False) == []
    P.turn += 1
    assert g.pilot(P, V, [key], P.sources(), False) == [key]  # it waited its turn


def test_it_casts_at_once_when_we_tap_out_or_when_it_is_behind():
    g, P, V = _game(PATIENT)
    key = _open_mana(g, P, V)
    V.untapped = []
    assert g.counter_odds(P, V, key, []) == 0
    assert g.pilot(P, V, [key], P.sources(), False) == [key]
    V.untapped = ["U", "U"]
    P.life = 5
    assert g.pilot(P, V, [key], P.sources(), False) == [key]


def test_an_aggro_pilot_never_waits_and_cheap_plays_are_never_held():
    g, P, V = _game(strategy.OPPONENTS["Cloud, Midgar Mercenary"])
    key = _open_mana(g, P, V)
    assert g.pilot(P, V, [key], P.sources(), False) == [key]
    g, P, V = _game(PATIENT)
    _open_mana(g, P, V)
    bear = _cards("Grizzly Bears")
    assert g.pilot(P, V, bear, P.sources(), False) == bear


def test_creatures_stay_in_hand_against_sweepers_only():
    g, P, V = _game(strategy.Style("aggro", "tapout", 0, False, 2))
    P.board = [_bf("Grizzly Bears"), _bf("Grizzly Bears")]
    V.lands = [_land() for _ in range(4)]
    bear = _cards("Grizzly Bears")
    V.lib = _cards(*(["Damnation"] * 4 + ["Island"] * 20))
    assert g.pilot(P, V, bear, [], False) == []
    V.lib = _cards(*(["Island"] * 24))
    assert g.pilot(P, V, bear, [], False) == bear


def test_a_deck_we_have_no_notes_on_is_read_off_its_list():
    control = _cards(*(["Counterspell"] * 15 + ["Damnation"] * 4 + ["Opt"] * 17 + ["Island"] * 24))
    aggro = _cards(*(["Grizzly Bears"] * 30 + ["Lightning Bolt"] * 6 + ["Mountain"] * 24))
    assert strategy.pilot(None, control)[:3] == ("control", "adaptive", 1)
    assert strategy.pilot(None, aggro)[:3] == ("aggro", "tapout", 0)
    assert "tap out" in strategy.describe(strategy.pilot(None, control))


def test_what_the_creatures_cost_tells_beatdown_from_grinding():
    """Until 4.0.0 Dimir Control was played as a beatdown deck, for its 19 creatures, and Izzet Prowess wasn't."""

    def deck(creatures, cost, others, *roles):
        card = dict(land=False, instant=False, roles=set(), creature=False, mv=1)
        return [dict(card, creature=True, mv=cost)] * creatures + [dict(card, roles=set(roles))] * others

    assert strategy.pilot(None, deck(19, 5, 16, "removal"))[:2] == ("midrange", "tapout")
    assert strategy.pilot(None, deck(11, 1, 24, "removal"))[:2] == ("aggro", "tapout")
    assert strategy.pilot(None, deck(11, 3, 24, "removal"))[:2] == ("midrange", "tapout")
    assert strategy.pilot(None, deck(0, 0, 30, "draw"))[0] == "midrange"  # nothing to attack with


# ---------------------------------------------------------------- pump, landfall, Auras


def test_landfall_doubles_power_twice_for_a_fetch_and_wears_off():
    g, P, V = _game()
    monk = _bf("Doubling Monk")
    P.board = [monk]
    g.landfall(P, V, 2)
    assert monk["p"] == 4
    g.end_pumps()
    assert (monk["p"], monk["t"]) == (1, 2)


def test_pump_goes_before_the_land_when_that_is_lethal():
    g, P, V = _game()
    monk = _bf("Doubling Monk", p=2)
    P.board, P.hand = [monk], _cards("Big Growth", "Big Growth", "Forest")
    P.untapped, V.life = ["G", "G"], 20  # (2 + 4 + 4) x 2 for the land
    assert all("pump" in c["roles"] and not c.get("eot") for c in P.hand[:2])
    g.go_for_lethal(P, V, before_land=True)
    assert monk["p"] == 10 and [c["face"] for c in P.hand] == ["Forest"]


def test_pump_stays_in_hand_when_it_wins_nothing():
    g, P, V = _game()
    P.board, P.hand, P.untapped, V.untapped = [_bf("Grizzly Bears")], _cards("Big Growth"), ["G"], ["U"]
    g.go_for_lethal(P, V, before_land=False)
    assert len(P.hand) == 1


def test_an_aura_counts_the_board_and_the_fox_finds_another():
    g, P, V = _game()
    fox = _bf("Fox Tailor", cmd=True)
    P.board, P.lib = [fox], _cards("Plain Robe", "Island")
    g.resolve(P, _cards("Paper Armor")[0], V)
    assert len(fox["worn"]) == 2 and "Plain Robe" not in [c["face"] for c in P.lib]
    assert (fox["p"], fox["t"]) == (2 + 2 + 1, 2 + 2 + 1)  # two enchantments, and the Robe's own +1/+1
    assert {"First strike"} & fox["kw"]
    g.kill(P, fox)
    assert not P.board and sorted(c["face"] for c in P.gy) == ["Paper Armor", "Plain Robe"]
