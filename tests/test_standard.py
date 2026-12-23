"""
4.0.0: Standard. The mechanics of the current format (warp, spree, Sagas, artifact tokens, earthbend, spells cast second
in a turn), the cards that need a line of play of their own, and the pilot's choices that real Standard results showed up.

The Forge scripts these tests need are written here, in Forge's syntax, for the tests. Cards whose names the engine knows
keep their real names.
"""

import collections

import pytest
import test_mechanics_and_combos as base
from test_mechanics_and_combos import _c, _game, _land, _put, _vanilla

from mtg_data.sim import coverage, engine, standard_cards

SCRIPTS = """
Name:Growing Wurm|2 G G|Creature Wurm|1/3
T:Mode$ Phase | Phase$ BeginCombat | ValidPlayer$ You | TriggerZones$ Battlefield | Execute$ Grow
SVar:Grow:DB$ PutCounterAll | ValidCards$ Creature.YouCtrl | CounterType$ P1P1 | CounterNum$ X
SVar:X:Count$CardPower
~~~
Name:Counter Turtle|1 G|Legendary Creature Turtle|1/1
R:Event$ AddCounter | ActiveZones$ Battlefield | ValidCard$ Creature.YouCtrl+inZoneBattlefield | ValidCounterType$ P1P1 | ReplaceWith$ More
SVar:More:DB$ ReplaceCounter | ValidCounterType$ P1P1 | ChooseCounter$ True | Amount$ X
SVar:X:ReplaceCount$CounterNum/Plus.1
~~~
Name:Home Pixie|W|Creature Faerie|1/1
K:Flying
T:Mode$ ChangesZone | Origin$ Any | Destination$ Battlefield | ValidCard$ Card.Self | Execute$ Back
SVar:Back:DB$ ChangeZone | Origin$ Battlefield | Destination$ Hand | ValidTgts$ Permanent.nonFaerie+nonLand+YouCtrl | TargetMin$ 0 | TargetMax$ 1
~~~
Name:Warp Sphinx|3 U U|Creature Sphinx|4/6
K:Flying
K:Warp:1 U
T:Mode$ ChangesZone | Origin$ Any | Destination$ Battlefield | ValidCard$ Card.Self | Execute$ Dr
SVar:Dr:DB$ Draw
~~~
Name:Sage of the Skies|2 W|Creature Human Monk|2/3
K:Flying
T:Mode$ SpellCast | CheckSVar$ X | ValidCard$ Card.Self | Execute$ Copy
SVar:Copy:DB$ CopySpellAbility | Defined$ TriggeredSpellAbility
SVar:X:Count$ThisTurnCast_Card.YouCtrl+!CastSaSource
~~~
Name:Map Siren|U|Creature Siren|1/1
K:Flying
T:Mode$ ChangesZone | Origin$ Any | Destination$ Battlefield | ValidCard$ Card.Self | Execute$ Mk
SVar:Mk:DB$ Token | TokenScript$ c_a_map_sac_explore
~~~
Name:Gold Maker|1 R|Creature Goblin|2/2
T:Mode$ ChangesZone | Origin$ Any | Destination$ Battlefield | ValidCard$ Card.Self | Execute$ Mk
SVar:Mk:DB$ Token | TokenScript$ c_a_treasure_sac | TokenAmount$ 1
~~~
Name:Spree Trick|U|Instant|
K:Spree
A:SP$ Charm | Choices$ Ctr,Loot | MinCharmNum$ 1 | CharmNum$ 2
SVar:Ctr:DB$ Counter | ModeCost$ 1 U | TargetType$ Spell | ValidTgts$ Card
SVar:Loot:DB$ Draw | ModeCost$ 2 | Defined$ You | NumCards$ 2 | SubAbility$ Disc
SVar:Disc:DB$ Discard | Defined$ You | Mode$ TgtChoose | NumCards$ 1
~~~
Name:Kicked Bolt|R|Instant|
K:Kicker:4
A:SP$ DealDamage | ValidTgts$ Any | NumDmg$ K
SVar:K:Count$Kicked.4.2
~~~
Name:Bargain Torch|R|Instant|
K:Bargain
A:SP$ DealDamage | ValidTgts$ Creature,Planeswalker | NumDmg$ X
SVar:X:Count$Bargain.3.2
~~~
Name:Sac Charm|B G|Instant|
A:SP$ Charm | Choices$ Two,Life
SVar:Two:DB$ Draw | NumCards$ 2 | UnlessCost$ Sac<1/Permanent> | UnlessPayer$ You | UnlessSwitched$ True
SVar:Life:DB$ GainLife | LifeAmount$ 5
~~~
Name:Land Raiser|2 G|Enchantment|
T:Mode$ ChangesZone | Origin$ Any | Destination$ Battlefield | ValidCard$ Card.Self | Execute$ Bend
SVar:Bend:DB$ Earthbend | Num$ 2
~~~
Name:Burning Rush|R|Instant|
A:SP$ Pump | ValidTgts$ Creature | NumAtt$ +3
~~~
Name:Stone Skin|G|Instant|
A:SP$ Pump | ValidTgts$ Creature | NumAtt$ +2 | NumDef$ +2
~~~
Name:Loud Ride|R|Sorcery|
K:Harmonize:4 R
A:SP$ Pump | ValidTgts$ Creature | NumAtt$ +3 | KW$ Haste
~~~
Name:Late Stories|2 U|Sorcery|
K:Harmonize:4 U
A:SP$ Draw | NumCards$ 3 | SubAbility$ Disc
SVar:Disc:DB$ Discard | Defined$ You | NumCards$ 2 | Mode$ TgtChoose | UnlessType$ Creature
~~~
Name:Spell Student|R|Creature Wizard|1/2
T:Mode$ SpellCast | ValidCard$ Card.nonCreature | ValidActivatingPlayer$ You | TriggerZones$ Battlefield | Execute$ Up
SVar:Up:DB$ Pump | Defined$ Self | NumAtt$ +1 | NumDef$ +1
~~~
Name:Quick Look|U|Instant|
A:SP$ Draw | NumCards$ 1
~~~
Name:Night Cat|2 U|Creature Cat|4/3
K:Flash
~~~
Name:Ral, Crackling Wit|2 U R|Legendary Planeswalker Ral|
Loyalty:4
A:AB$ Token | Cost$ AddCounter<1/LOYALTY> | Planeswalker$ True | TokenScript$ ur_1_1_otter_prowess | TokenOwner$ You
A:AB$ Draw | Cost$ SubCounter<3/LOYALTY> | Planeswalker$ True | NumCards$ 3
A:AB$ Draw | Cost$ SubCounter<10/LOYALTY> | Planeswalker$ True | Ultimate$ True | NumCards$ 3 | SubAbility$ Emb
T:Mode$ SpellCast | ValidCard$ Card.nonCreature+YouCtrl | Execute$ Loy | TriggerZones$ Battlefield
SVar:Loy:DB$ PutCounter | Defined$ Self | CounterType$ LOYALTY | CounterNum$ 1
SVar:Emb:DB$ Effect | Duration$ Permanent
~~~
Name:Improvisation Capstone|5 R R|Sorcery|
A:SP$ DigUntil | Valid$ Card
~~~
Name:Drake Hatcher|1 U|Creature Human Wizard|3/3
~~~
Name:Enduring Curiosity|2 U U|Enchantment Creature Cat Glimmer|4/3
K:Flash
T:Mode$ DamageDone | ValidSource$ Creature.YouCtrl | ValidTarget$ Player | CombatDamage$ True | TriggerZones$ Battlefield | Execute$ Dr
SVar:Dr:DB$ Draw
~~~
Name:Superior Spider-Man|2 U B|Legendary Creature Spider Hero|4/4
~~~
Name:Flashback|R|Instant|
~~~
Name:Study Hall|2 U|Enchantment|
T:Mode$ SpellCast | ValidCard$ Card.nonCreature | ValidActivatingPlayer$ You | TriggerZones$ Battlefield | Execute$ Dr
SVar:Dr:DB$ Draw
~~~
Name:Doom Order|1 B|Sorcery|
A:SP$ Destroy | ValidTgts$ Creature
~~~
Name:Fast Doom|1 B|Instant|
A:SP$ Destroy | ValidTgts$ Creature
~~~
Name:Small Quake|1 R|Sorcery|
A:SP$ DamageAll | ValidCards$ Creature | NumDmg$ 2
~~~
Name:Life Lord|1 W|Creature Human|1/3
T:Mode$ LifeGained | ValidPlayer$ You | TriggerZones$ Battlefield | Execute$ Up
SVar:Up:DB$ PutCounter | Defined$ Self | CounterType$ P1P1 | CounterNum$ 1
~~~
Name:Three Tales|1 G|Enchantment Saga|
K:Chapter:3:One,Two,Three
SVar:One:DB$ GainLife | LifeAmount$ 2
SVar:Two:DB$ Draw | NumCards$ 1
SVar:Three:DB$ Token | TokenScript$ g_3_3_bear
~~~
Name:Leaf Elf|G|Creature Elf Druid|1/1
A:AB$ Mana | Cost$ T | Produced$ G
~~~
Name:Lone Hero|1 W|Legendary Creature Human|2/2
~~~
Name:Fierce Denial|U|Instant|
A:SP$ Counter | TargetType$ Spell | ValidTgts$ Card.nonCreature | UnlessCost$ 1 | ConditionPresent$ Creature.YouCtrl+powerGE4 | ConditionCompare$ EQ0 | SubAbility$ Hard
SVar:Hard:DB$ Counter | Defined$ Targeted | ConditionPresent$ Creature.YouCtrl+powerGE4 | ConditionCompare$ GE1
~~~
Name:Gift Maw|U|Instant|
K:Gift
A:SP$ ChangeZone | ValidTgts$ Creature.OppCtrl | Origin$ Battlefield | Destination$ Hand | TargetMin$ X | TargetMax$ X | SubAbility$ Wide
SVar:GiftAbility:DB$ Token | TokenScript$ u_1_1_fish | TokenTapped$ True | TokenOwner$ Promised
SVar:Wide:DB$ ChangeZone | ValidTgts$ Permanent.nonLand+OppCtrl | Origin$ Battlefield | Destination$ Hand | TargetMin$ Y | TargetMax$ Y
SVar:X:Count$PromisedGift.0.1
SVar:Y:Count$PromisedGift.1.0
~~~
Name:Warded Bear|1 G|Creature Bear|2/2
K:Ward:2
~~~
Name:Pinger|2 R|Creature Goblin|2/2
T:Mode$ ChangesZone | Origin$ Any | Destination$ Battlefield | ValidCard$ Card.Self | Execute$ Dmg
SVar:Dmg:DB$ DealDamage | ValidTgts$ Creature.OppCtrl | NumDmg$ 2
~~~
Name:Pinnacle Starcage|1 W W|Artifact|
~~~
Name:Dragonfire Blade|1|Artifact Equipment|
K:Equip:4
S:Mode$ Continuous | Affected$ Creature.EquippedBy | AddPower$ 2 | AddToughness$ 2
~~~
Name:Kili Friend|1 R|Creature Dwarf|2/2
T:Mode$ ChangesZone | Origin$ Any | Destination$ Battlefield | ValidCard$ Dwarf.Other+YouCtrl,Equipment.Other+YouCtrl | TriggerZones$ Battlefield | Execute$ Dr | ActivationLimit$ 1
SVar:Dr:DB$ Draw
~~~
Name:Your Turn Voice|1 W|Creature Human|1/3
S:Mode$ CantBeCast | ValidCard$ Card | Caster$ Opponent | Condition$ PlayerTurn
~~~
Name:Landfall Cat|1 G|Creature Cat|1/1
T:Mode$ ChangesZone | Origin$ Any | Destination$ Battlefield | ValidCard$ Land.YouCtrl | TriggerZones$ Battlefield | Execute$ Up
SVar:Up:DB$ PutCounter | Defined$ Self | CounterType$ P1P1 | CounterNum$ 1
~~~
Name:Toll Keeper|W U|Creature Human|2/2
T:Mode$ SpellCast | ValidCard$ Card | ValidActivatingPlayer$ Opponent | TriggerZones$ Battlefield | Execute$ No
SVar:No:DB$ Counter | Defined$ TriggeredSpellAbility
"""

CARDS = [base._parse(b) for b in SCRIPTS.split("~~~")]
for _n, _a, _f in CARDS:
    if _n == "Superior Spider-Man":
        _a[0]["text"] = "Mind Swap"
    if _n == "Night Cat" or _n == "Enduring Curiosity":
        _a[0].update(keywords=["Flash"], text="Flash")
    if _n == "Ral, Crackling Wit":
        _a[0]["loyalty"] = "4"


def _nonbasic(name, text, subtypes=()):
    return [dict(name=name, manaValue=0, types=["Land"], supertypes=[], subtypes=list(subtypes), text=text, colors=[],
                 colorIdentity=[], keywords=[], legalities={"Standard": "Legal"}, layout="normal", type="Land")]  # fmt: skip


LANDS = {
    "Test Verge": _nonbasic(
        "Test Verge", "{T}: Add {W}.\n{T}: Add {U}. Activate only if you control a Plains or an Island."
    ),
    "Test Passage": _nonbasic(
        "Test Passage",
        "As this land enters, choose a basic land type. Then you may pay 2 life. If you don't, it enters tapped.\n"
        "This land is the chosen type.",
    ),
    "Test Hamlet": _nonbasic("Test Hamlet", "{T}: Add {C}."),
}


@pytest.fixture(autouse=True)
def _db():
    engine.set_db({**base.ATOMIC, **LANDS, **{n: a for n, a, _f in CARDS}})
    engine.set_forge({n: f for n, _a, f in CARDS})
    yield
    engine.set_forge({})


def _named(P, name):
    return [b for b in P.board if b["card"]["face"] == name]


def _card_land(name, col, types=()):
    return dict(info=dict(_c(name)["land"][0]), ready=0, name=name, card=_c(name)) if not col else _land(col, name)


# ------------------------------------------------------------------------------------------------ lands and openers


def test_a_verge_makes_its_second_colour_only_with_a_type_to_go_with_it():
    """Every Verge was a free dual through 3.1.0, and most Standard decks play eight of them."""
    _g, P, _Q = _game()
    P.lands = [_card_land("Test Verge", "")]
    assert P.land_mana() == ["W"]
    P.lands.append(_land("U", "Island"))
    assert sorted(P.land_mana()) == ["U", "UW"]


def test_passage_enters_as_the_one_type_the_hand_needs():
    g, P, Q = _game()
    P.lands = [_land("U", "Island")]
    P.hand = [_c("Test Passage"), _c("Doom Order"), _c("Doom Order")]
    P.land_drops = (0, 0)
    g.play_land(P, Q)
    assert P.lands[-1]["info"]["c"] == "B" and P.lands[-1]["info"]["t"] == ("Swamp",)
    assert "Swamp" in P.land_types()


def test_lands_that_cant_cast_the_hand_go_back():
    g, _P, _Q = _game()
    spells = ["Doom Order", "Fast Doom", "Quick Look", "Study Hall", "Late Stories"]
    assert not g.playable_hand([_c(n) for n in ["Test Hamlet", "Test Hamlet", *spells]], 0)
    assert g.playable_hand([_c(n) for n in ["Island", "Swamp", *spells]], 0)
    # two lands and one cheap spell is a gamble; three lands and one is a keep
    slow = ["Growing Wurm", "Growing Wurm", "Warp Sphinx", "Warp Sphinx"]
    assert not g.playable_hand([_c(n) for n in ["Island", "Forest", "Quick Look", *slow]], 0)
    assert g.playable_hand([_c(n) for n in ["Island", "Forest", "Island", "Quick Look", *slow[:3]]], 0)


def test_the_only_land_of_a_colour_isnt_discarded():
    g, P, _Q = _game()
    P.lands = [_land("U", "Island") for _ in range(5)]
    P.hand = [_c("Swamp"), _c("Island"), _c("Doom Order")]
    assert engine.card_value(P, P.hand[0]) == 6
    P.land_drops = (g.turn_id, 1)  # the land for the turn is down
    assert engine.card_value(P, P.hand[1]) == 1


# ------------------------------------------------------------------------------------------------ mana


def test_restricted_mana_pays_only_for_what_it_says():
    assert engine.can_pay(["KBGRUW"], 0, ["R"], engine.CREATURE) and not engine.can_pay(["KBGRUW"], 0, ["R"], False)
    assert engine.can_pay(["HBGRUW"], 0, ["R"], True) and not engine.can_pay(["HBGRUW"], 0, ["R"], False)
    assert engine.can_pay(["HBGRUW"], 1, [], False)  # its colourless mana pays for anything


def test_a_treasure_is_a_permanent_that_pays_once():
    g, P, Q = _game()
    P.lands = []
    _put(g, P, "Gold Maker")
    assert [b.get("trinket") for b in P.board if b["token"]] == ["Treasure"]
    P.untapped = P.sources()
    P.hand = [_c("Leaf Elf")]
    P.untapped, ok = g.cast(P, P.hand[0], P.untapped, Q)
    assert ok and not [b for b in P.board if b.get("trinket")] and P.untapped == []


# ------------------------------------------------------------------------------------------------ mechanics


def test_a_map_explores():
    g, P, Q = _game()
    _put(g, P, "Map Siren")
    (siren,) = _named(P, "Map Siren")
    (m,) = [b for b in P.board if b.get("trinket") == "Map"]
    P.lib = [_c("Island")] + [_c("Doom Order")] * 9
    g.explore(P, Q, siren)
    assert [c["face"] for c in P.hand][-1] == "Island" and siren["p"] == 1  # a land goes to hand
    g.explore(P, Q, siren)
    assert (siren["p"], siren["t"]) == (2, 2) and m in P.board


def test_warp_costs_less_leaves_at_end_of_turn_and_comes_back():
    g, P, Q = _game()
    P.lands = [_land("U") for _ in range(2)]
    P.untapped = P.sources()
    P.hand = [_c("Warp Sphinx")]
    P.untapped, ok = g.cast(P, P.hand[0], P.untapped, Q)
    assert ok and _named(P, "Warp Sphinx") and not P.untapped
    g.end_of_turn(P, Q)
    assert not _named(P, "Warp Sphinx")
    P.turn += 1
    P.lands = [_land("U") for _ in range(5)]
    again = next(c for c in P.hand + P.exile if c["face"] == "Warp Sphinx")
    assert engine.castable(P, again, P.sources())


def test_spree_pays_for_the_modes_it_chooses():
    g, P, _Q = _game()
    c = _c("Spree Trick")
    P.hand = [c]
    assert engine.castable(P, c, ["U"]) is None  # no mode is free
    r = engine.castable(P, c, ["U"] * 3)
    assert r and len(r[0]) == 3
    P.lib = [_c("Island")] * 20
    c["_modes"] = [1]
    n = len(P.hand)
    g.play_spree(P, g.op, c)
    assert len(P.hand) == n + 1  # two cards, less one discarded


def test_kicker_and_bargain_are_paid_when_theyre_worth_it():
    g, P, Q = _game()
    big = _vanilla(g, Q, 4, 4)[0]
    P.hand = [_c("Kicked Bolt")]
    P.untapped = ["R"] * 5
    P.untapped, _ok = g.cast(P, P.hand[0], P.untapped, Q)
    assert big not in Q.board and not P.untapped
    tough = _vanilla(g, Q, 3, 3)[0]
    _put(g, P, "Map Siren")
    P.hand = [_c("Bargain Torch")]
    P.untapped = ["R"]
    P.untapped, _ok = g.cast(P, P.hand[0], P.untapped, Q)
    assert tough not in Q.board and not [b for b in P.board if b.get("trinket")]  # the Map paid for the third damage


def test_a_saga_goes_through_its_chapters_and_leaves():
    g, P, Q = _game()
    life = P.life
    saga = _put(g, P, "Three Tales")
    assert P.life == life + 2 and saga["chapter"] == 1
    hand = len(P.hand)
    g.turn_id += 2
    g.sagas(P, Q)
    assert len(P.hand) == hand + 1
    g.sagas(P, Q)
    assert not _named(P, "Three Tales") and any(b["token"] and b["p"] == 3 for b in P.board)


def test_an_earthbent_land_comes_back_when_it_dies_and_goes_to_hand_when_its_bounced():
    g, P, _Q = _game()
    P.lands = [_land("G", "Forest") for _ in range(3)]
    _put(g, P, "Land Raiser")
    (b,) = [x for x in P.board if x.get("earth") is not None]
    assert (b["p"], b["t"]) == (2, 2) and len(P.sources()) == 3  # still a land: it taps for mana
    g.kill(P, b)
    assert len(P.lands) == 3 and sum(1 for l in P.lands if l["ready"] > P.turn) == 1
    _put(g, P, "Land Raiser")
    b = next(x for x in P.board if x.get("earth") is not None)
    n = len(P.hand)
    g.kill(P, b, bounce=True)
    assert len(P.lands) == 2 and len(P.hand) == n + 1


def test_the_legend_rule():
    g, P, _Q = _game()
    _put(g, P, "Lone Hero")
    _put(g, P, "Lone Hero")
    assert len(_named(P, "Lone Hero")) == 1 and len(P.gy) == 1


def test_gaining_life_triggers_what_watches_for_it():
    g, P, Q = _game()
    lord = _put(g, P, "Life Lord")
    g.live = True
    g.run_atoms(P, Q, [("gain", 3)], None, None)
    g.run_atoms(P, Q, [("gain", 1)], None, None)
    assert lord["p"] == 3  # once for each gain, not for each point


def test_counters_every_combat_and_one_more_of_each():
    g, P, Q = _game()
    wurm = _put(g, P, "Growing Wurm")
    elf = _put(g, P, "Leaf Elf")
    Q.life = 99
    g.combat(P, Q)
    assert (wurm["p"], elf["p"]) == (2, 2)
    _put(g, P, "Counter Turtle")
    for b in P.board:
        b.pop("tapped", None)
    g.combat(P, Q)
    assert (wurm["p"], elf["p"]) == (5, 5)  # two, and one more


def test_sage_of_the_skies_is_two_when_its_the_second_spell():
    g, P, Q = _game()
    P.untapped = ["W"] * 4
    P.hand = [_c("Sage of the Skies"), _c("Home Pixie")]
    assert g.sage_lead(P)["face"] == "Home Pixie"
    assert g.priority(P, P.hand[1]) > g.priority(P, P.hand[0])  # so the one-drop goes first
    P.untapped, _ok = g.cast(P, P.hand[1], P.untapped, Q)
    P.untapped, _ok = g.cast(P, P.hand[0], P.untapped, Q)
    assert len(_named(P, "Sage of the Skies")) == 2


def test_a_pixie_picks_up_the_creature_that_warped_in():
    g, P, _Q = _game()
    sphinx = _put(g, P, "Warp Sphinx")
    bear = _vanilla(g, P, 5, 5)[0]
    sphinx["warp"] = True
    _put(g, P, "Home Pixie")
    assert bear in P.board and "Warp Sphinx" in [c["face"] for c in P.hand]


def test_harmonize_taps_a_creature_to_pay():
    g, P, Q = _game()
    bear = _vanilla(g, P, 3, 3)[0]
    P.gy = [_c("Late Stories")]
    P.lib = [_c("Island")] * 20
    P.untapped = ["U"] * 2  # {4}{U}, three of it paid by the bear
    g.before_attack = False
    assert g.cast_from_gy(P, Q, False)
    assert bear["tapped"] and [c["face"] for c in P.exile] == ["Late Stories"] and not P.untapped


def test_a_charm_draws_two_for_a_permanent_it_can_spare():
    g, P, Q = _game()
    assert (
        coverage.card_status("Sac Charm", {"Sac Charm": next(a for n, a, _f in CARDS if n == "Sac Charm")})[0] == "read"
    )
    _put(g, P, "Map Siren")
    n = len(P.hand)
    g.run_atoms(P, Q, engine.AUTO[_c("Sac Charm")["face"]]["modes"][0], None, _c("Sac Charm"))
    assert len(P.hand) == n + 2 and not [b for b in P.board if b.get("trinket")]


# ------------------------------------------------------------------------------------------------ cards by name


def test_ral_counts_noncreature_spells_and_his_emblem_gives_storm():
    g, P, Q = _game()
    ral = _put(g, P, "Ral, Crackling Wit")
    was = ral["loyalty"]
    g.on_cast(P, _c("Quick Look"), Q)
    g.on_cast(P, _c("Lone Hero"), Q)
    assert ral["loyalty"] == was + 1
    ult = next(ab for ab in engine.AUTO["Ral, Crackling Wit"]["loyalty"] if ab["ult"])
    g.run_atoms(P, Q, ult["atoms"], ral, ral["card"])
    assert P.storm
    g.turn_id += 2
    g.on_cast(P, _c("Quick Look"), Q)
    g.on_cast(P, _c("Quick Look"), Q)
    life = Q.life
    g.on_cast(P, _c("Kicked Bolt"), Q)
    assert Q.life == life - 4  # two spells before it: two copies, 2 damage each


def test_capstone_casts_what_it_exiles_every_turn():
    g, P, Q = _game()
    P.lib = [_c("Leaf Elf"), _c("Doom Order"), _c("Lone Hero")] + [_c("Island")] * 20
    g.run_atoms(P, Q, engine.AUTO[_c("Improvisation Capstone")["face"]]["spell"], None, _c("Improvisation Capstone"))
    free = [c for c in P.hand if c.get("plotted") is not None]
    assert [c["face"] for c in free] == ["Leaf Elf", "Doom Order", "Lone Hero"] and P.paradigm
    assert engine.castable(P, free[0], [])[2] == "plotted"


def test_drake_hatcher_makes_a_drake_for_three_damage():
    g, P, Q = _game()
    _put(g, P, "Drake Hatcher")
    g.combat(P, Q)
    assert [b["p"] for b in P.board if b["token"]] == [2]


def test_an_enduring_creature_comes_back_as_an_enchantment():
    g, P, _Q = _game()
    cat = _put(g, P, "Enduring Curiosity")
    g.kill(P, cat)
    (b,) = _named(P, "Enduring Curiosity")
    assert not b["card"]["creature"] and not P.gy
    assert standard_cards.ENDURING[0] == "Enduring Curiosity"


def test_spider_man_copies_the_best_creature_in_a_graveyard():
    g, P, Q = _game()
    P.gy = [_c("Leaf Elf"), _c("Warp Sphinx")]
    hand = len(P.hand)
    g.enter(P, _c("Superior Spider-Man"), Q)
    b = P.board[-1]
    assert (b["p"], b["t"]) == (4, 4) and "Flying" in b["kw"] and len(P.hand) == hand + 1  # the Sphinx's draw
    assert [c["face"] for c in P.gy] == ["Leaf Elf"]


def test_flashback_buys_two_spells_with_an_engine_out():
    g, P, Q = _game()
    P.lib = [_c("Island")] * 30
    P.hand, P.gy = [_c("Flashback")], [_c("Quick Look")]
    P.untapped = ["R", "U", "U"]
    g.flashback_step(P, Q, "main")
    assert P.hand  # one card for one card: it waits
    _put(g, P, "Study Hall")
    P.hand, P.untapped = [_c("Flashback")], ["R", "U", "U"]
    g.flashback_step(P, Q, "main")
    assert "Quick Look" in [c["face"] for c in P.exile] and len(P.hand) == 3  # Study Hall twice, and the card itself


# ------------------------------------------------------------------------------------------------ the pilot


def test_a_player_at_five_life_still_kills_creatures():
    """Through 3.1.0 nobody at 5 life or less could aim a removal spell: "can it pay ward?" was asked of creatures with no
    ward, and the answer at the floor was no."""
    g, P, Q = _game()
    bear = _vanilla(g, Q, 3, 3)[0]
    for P.life in (5, 1):
        assert g.removal_target(P, Q, _c("Fast Doom")) is bear


def test_removal_takes_the_engine_and_not_the_bigger_body():
    g, P, Q = _game()
    wurm = _put(g, Q, "Growing Wurm")
    big = _vanilla(g, Q, 6, 6)[0]
    _vanilla(g, Q, 1, 1, 2)
    assert engine.board_worth(big) > engine.board_worth(wurm)
    assert g.removal_target(P, Q, _c("Fast Doom")) is wurm


def test_a_mana_creature_dies_before_it_makes_mana():
    g, P, Q = _game()
    _put(g, Q, "Leaf Elf")
    doom = _c("Fast Doom")
    P.hand = [doom]
    P.turn = Q.turn = 2
    assert any(c is doom for c in g.proactive(P))
    Q.turn = 6
    assert not any(c is doom for c in g.proactive(P))  # later on an instant waits for something better


def test_the_big_creature_dies_first_when_the_sweeper_would_miss_it():
    g, P, Q = _game()
    big = _vanilla(g, Q, 8, 8)[0]
    small = _vanilla(g, Q, 2, 2, 2)
    P.hand = [_c("Small Quake"), _c("Doom Order")]
    P.posture = "control"
    left = g.try_sweeper(P, Q, ["B", "R"])
    assert len(left) == 2 and big in Q.board and small[0] in Q.board  # the mana stays for Doom Order
    assert len(g.try_sweeper(P, Q, ["B", "R", "R", "B"])) == 2 and small[0] not in Q.board  # mana for both: sweep


def test_a_flash_creature_comes_down_to_block():
    g, D, A = _game()
    _vanilla(g, A, 3, 2)
    D.life = 3
    D.hand = [_c("Night Cat")]
    D.untapped = ["U"] * 3
    g.active = A
    g.ambush(D, A)
    assert _named(D, "Night Cat")


# ------------------------------------------------------------------------------------------------ tricks


def _attack(g, P, Q, *hand, mana="RRGG"):
    P.hand, P.untapped = [_c(n) for n in hand], list(mana)
    P.dorks = lambda: []
    g.combat(P, Q)


def test_a_pump_spell_finishes_the_game():
    g, P, Q = _game()
    _vanilla(g, P, 2, 2)
    Q.life = 5
    g.live = True
    with pytest.raises(engine.GameOver):
        _attack(g, P, Q, "Burning Rush")


def test_a_pump_spell_isnt_wasted_on_an_early_hit():
    g, P, Q = _game()
    _vanilla(g, P, 2, 2)
    _attack(g, P, Q, "Burning Rush")
    assert Q.life == 18 and len(P.hand) == 1


def test_a_trick_wins_a_fight_after_blocks():
    g, P, Q = _game()
    a, b = _vanilla(g, P, 3, 3)[0], _vanilla(g, Q, 4, 4)[0]
    P.hand, P.untapped = [_c("Stone Skin")], ["G"]
    plan = [[a, "dies", b, 0]]
    g.tricks(P, Q, plan)
    assert not P.hand and (a["p"], a["t"]) == (5, 5)
    assert engine.exchange(a, b)[:2] == (False, True)


def test_a_cantrip_is_cast_in_combat_for_prowess():
    g, P, Q = _game()
    _put(g, P, "Spell Student")
    _attack(g, P, Q, "Quick Look", mana="U")
    assert Q.life == 18 and P.stats["tricks"] == 1


def test_a_sorcery_pump_gives_haste_to_what_just_arrived():
    g, P, Q = _game()
    bear = _vanilla(g, P, 4, 4)[0]
    bear["sick"] = True
    Q.life = 7
    P.hand, P.untapped = [_c("Loud Ride")], ["R"]
    g.prime(P, Q)
    assert bear["p"] == 7 and "Haste" in bear["kw"] and not bear["sick"]


def test_a_trigger_that_counters_isnt_a_counterspell_in_hand():
    assert "counter" in _c("Fierce Denial")["roles"] and len(_c("Fierce Denial")["counter"]["alts"]) == 2
    assert "counter" not in _c("Toll Keeper")["roles"]


# ------------------------------------------------------------------------- found by a separate tester, 2026-12-23


def test_burn_with_no_creature_to_hit_goes_to_the_player():
    """Every "any target" spell cast at the player did nothing, and the pilot counted on it to kill."""
    g, P, Q = _game()
    P.hand, P.untapped = [_c("Kicked Bolt")], ["R"]
    life = Q.life
    g.cast(P, P.hand[0], P.untapped, Q)
    assert Q.life == life - 2


def test_burn_takes_the_player_over_a_creature_when_it_kills():
    g, P, Q = _game()
    bear = _vanilla(g, Q, 2, 2)[0]
    P.hand, P.untapped = [_c("Kicked Bolt")], ["R"]
    Q.life = 2
    g.live = True
    with pytest.raises(engine.GameOver):
        g.cast(P, P.hand[0], P.untapped, Q)
    assert bear in Q.board


def test_a_gift_chooses_one_target_and_gives_the_fish():
    g, P, Q = _game()
    _vanilla(g, Q, 5, 5)
    _put(g, Q, "Study Hall")
    P.hand, P.untapped = [_c("Gift Maw")], ["U"]
    g.cast(P, P.hand[0], P.untapped, Q)
    assert len(Q.hand) == 1 and len(Q.board) == 1  # one permanent, not two
    g, P, Q = _game()
    hall = _put(g, Q, "Growing Wurm")
    hall["card"] = dict(hall["card"], creature=False, types=("Enchantment",))
    P.hand, P.untapped = [_c("Gift Maw")], ["U"]
    g.cast(P, P.hand[0], P.untapped, Q)
    assert len(Q.hand) == 1 and [(b["p"], b["tapped"]) for b in Q.board] == [(1, True)]  # the Fish


def test_the_land_that_switches_on_a_verge_adds_one_mana():
    g, P, Q = _game()
    P.lands = [_card_land("Test Verge", "")]
    P.untapped = P.sources()
    P.hand = [_c("Island")]
    P.land_drops = (0, 0)
    g.play_lands(P, Q)
    assert sorted(P.untapped) == ["U", "UW"]
    P.lands, P.land_drops, P.hand = [_card_land("Test Verge", "")], (0, 0), [_c("Island")]
    P.untapped = []  # the Verge has been tapped already
    g.play_lands(P, Q)
    assert P.untapped == ["U"]


def test_blocks_are_chosen_together_when_the_attack_would_kill():
    """A 1/2 was blocked for value while the 12/10 beside it killed the player."""
    g, A, D = _game()
    big, small = _vanilla(g, A, 12, 10)[0], _vanilla(g, A, 1, 2)[0]
    wall = _vanilla(g, D, 2, 2)[0]
    D.life = 7
    plan = g.play_blocks(A, D, [big, small], [wall], False)
    assert {id(r[0]): r[2] for r in plan} == {id(big): wall, id(small): None}


def test_two_creatures_chump_a_menace_attacker():
    g, A, D = _game()
    brute = _vanilla(g, A, 9, 9)[0]
    brute["kw"] = {"Menace"}
    _vanilla(g, D, 1, 1, 2)
    D.life = 5
    plan = g.play_blocks(A, D, [brute], list(D.board), False)
    assert plan[0][1] == "gang"


def test_a_trigger_that_deals_damage_pays_for_ward():
    g, P, Q = _game()
    bear = _put(g, Q, "Warded Bear")
    P.untapped = []
    _put(g, P, "Pinger")
    assert bear in Q.board
    P.untapped = ["R", "R"]
    _put(g, P, "Pinger")
    assert bear not in Q.board and P.untapped == []


def test_starcage_holds_what_it_took_and_pays_out_once():
    g, P, Q = _game()
    _vanilla(g, Q, 2, 2, 2)
    _put(g, Q, "Growing Wurm")
    cage = _put(g, P, "Pinnacle Starcage")
    assert len(Q.board) == 1 and len(cage["holds"]) == 2
    P.untapped = ["W"] * 8
    g.staple_main(P, Q, late=True)
    assert [b["p"] for b in P.board] == [2, 2] and len(Q.gy) == 2
    P.untapped = ["W"] * 8
    g.staple_main(P, Q, late=True)
    assert len(P.board) == 2


def test_a_warped_card_in_exile_isnt_in_hand():
    g, P, Q = _game()
    P.hand = [_c("Island")] * 7 + [dict(_c("Warp Sphinx"), warped=True)]
    assert len(P.held()) == 7
    g.discard_worst(P, 7)
    assert [c["face"] for c in P.hand] == ["Warp Sphinx"]


def test_dragonfire_blade_stops_one_colour_and_not_two():
    g, P, Q = _game()
    bear = _vanilla(g, Q, 2, 2)[0]
    blade = _put(g, Q, "Dragonfire Blade")
    g.attach(Q, blade, bear)
    assert not g.can_hit(_c("Fast Doom"), bear, Q)
    assert g.can_hit(dict(_c("Fast Doom"), colors=("B", "R")), bear, Q)
    assert g.can_hit(dict(_c("Stone Skin"), removal={"kind": "own"}), bear, Q)  # its controller can still pump it


def test_another_dwarf_or_equipment_entering_is_read():
    g, P, _Q = _game()
    _put(g, P, "Kili Friend")
    n = len(P.hand)
    _put(g, P, "Dragonfire Blade")
    assert len(P.hand) == n + 1
    _put(g, P, "Kili Friend")
    assert len(P.hand) <= n + 2  # once a turn each


def test_an_instant_isnt_held_for_a_turn_it_cant_be_cast_in():
    g, P, Q = _game()
    assert engine.castable(P, _c("Fast Doom"), ["B", "B"], opp_turn=True)
    _put(g, Q, "Your Turn Voice")
    assert engine.castable(P, _c("Fast Doom"), ["B", "B"], opp_turn=True) is None
    assert engine.castable(P, _c("Fast Doom"), ["B", "B"])


def test_a_landfall_creature_comes_down_before_the_land():
    g, P, Q = _game()
    P.lands = [_land("G", "Forest"), _land("G", "Forest")]
    P.untapped = P.sources()
    P.hand = [_c("Landfall Cat"), _c("Forest")]
    P.land_drops = (0, 0)
    g.before_the_land(P, Q)
    g.play_lands(P, Q)
    assert _named(P, "Landfall Cat")[0]["p"] == 2


def test_rals_emblem_comes_first_and_burn_with_storm_ends_the_game():
    """He was used after combat with the mana spent, the burn went at 1/1s, and three Missions drew the whole library."""
    g, P, Q = _game()
    ral = _put(g, P, "Ral, Crackling Wit")
    ral["loyalty"] = 9
    P.hand = [_c("Quick Look"), _c("Quick Look"), _c("Kicked Bolt")]
    P.untapped = ["U", "U", "R", "R"]
    P.lib = [_c("Island") for _ in range(30)]
    Q.life = 6
    g.live = True
    with pytest.raises(engine.GameOver):  # one Look for loyalty 10, the emblem, a copied Look, then Bolt three times
        g.storm_turn(P, Q)
    assert P.storm and Q.life <= 0


def test_a_free_sacrifice_outlet_goes_all_in_when_the_payoff_kills(monkeypatch):
    """Umbral Collar Zealot beside Biotech Specialist: 2 damage for each artifact."""
    g, P, Q = _game()
    collar, payoff = _vanilla(g, P, 3, 2)[0], _put(g, P, "Lone Hero")
    ab = dict(mana="", tap=False, sac_self=False, life=0, discard=0, sac=standard_cards.F("Artifact.Other"), atoms=[("surveil", 1)])
    monkeypatch.setitem(engine.AUTO, payoff["card"]["face"],
                        {"sacrificed": [("of", standard_cards.F("Artifact.YouCtrl"), (("burn", 2, "lose"),))]})  # fmt: skip
    for _ in range(3):
        g.trinket(P, "Clue")
    Q.life = 6
    g.live = True
    with pytest.raises(engine.GameOver):
        g.sac_outlet(P, Q, collar, ab)


def test_enters_triggers_that_feed_each_other_stop(monkeypatch):
    """The Sibsig Ceremony made a Zombie for the Zombie it made, until Python ran out of stack."""
    g, P, _Q = _game()
    a = _vanilla(g, P, 1, 1)[0]
    loop = ("entered", standard_cards.F("Creature.Other+YouCtrl"), (("token", 1, 1, 1, (), ("Zombie", ("B",))),))
    monkeypatch.setitem(engine.AUTO, a["card"]["face"], {"creature_in": [loop]})
    g.token(P, 1, 1)
    assert 2 < len(P.board) < 40
    cast = standard_cards.F("Creature.wasCastByYou+YouCtrl")
    assert cast.match(_c("Lone Hero"), ("you",)) and not cast.match(P.board[-1]["card"], ("you", "token"))


def test_target_player_mills_whoever_it_helps(monkeypatch):
    g, P, Q = _game()
    for X in (P, Q):
        X.lib = [_c("Island") for _ in range(30)]
    g.run_atoms(P, Q, [("mill_them", 3)], None, _c("Quick Look"))
    assert (len(P.gy), len(Q.gy)) == (0, 3)
    monkeypatch.setattr(g, "fills_graveyard", lambda X: X is P)
    g.run_atoms(P, Q, [("mill_them", 3)], None, _c("Quick Look"))
    assert (len(P.gy), len(Q.gy)) == (3, 3)


def test_a_spell_that_would_draw_the_last_card_isnt_cast():
    g, P, _Q = _game()
    look = _c("Quick Look")
    P.lib = [_c("Island") for _ in range(3)]
    assert engine.castable(P, look, ["U"])
    P.lib = P.lib[:1]
    assert engine.castable(P, look, ["U"]) is None


def test_creatures_come_before_combat_beside_one_that_grows_the_team(monkeypatch):
    g, P, Q = _game()
    assert not g.precombat(P, Q, _c("Lone Hero"))
    bear = _vanilla(g, P, 1, 3)[0]
    monkeypatch.setitem(engine.AUTO, bear["card"]["face"], {"combat": (("counters_all", 1, None),)})
    assert g.precombat(P, Q, _c("Lone Hero"))


def test_cavern_pays_colours_for_the_type_it_named():
    g, P, _Q = _game()
    P.hand, P.lib = [_c("Lone Hero")], [_c("Lone Hero"), _c("Leaf Elf")]
    assert g.name_type(P, dict(c="KBGRUW"))["tribe"] == "human"
    assert engine.castable(P, _c("Lone Hero"), ["KBGRUW:human", "KBGRUW:human"])
    assert engine.castable(P, _c("Leaf Elf"), ["KBGRUW:human"]) is None
    assert engine.can_pay(["KBGRUW:human"], 1, [], False)


def test_a_spell_the_engine_cant_play_stays_in_hand():
    g, P, Q = _game()
    dud = dict(_c("Quick Look"), face="Unread Spell", name="Unread Spell", roles=set())
    assert g.does_nothing(P, Q, dud)


# ------------------------------------------------------------------------------------------------ whole games


def test_no_card_is_lost_or_made_in_a_game_of_standard_cards():
    names = [n for n, _a, _f in CARDS if n != "Improvisation Capstone"]
    deck = dict(
        cards=(names * 2)[:36] + ["Island", "Mountain", "Forest", "Island", "Swamp"] * 5, commander=None, ident="WUBRG"
    )
    prof = base.formats.profile("Standard")
    for seed in range(40):
        g = engine.Game(deck, deck, prof, seed, turns=12, realistic="both")
        g.run()
        for P in (g.us, g.op):
            lands = [l["card"] for l in P.lands]
            board = [b["card"] for b in P.board if not b["token"]]
            total = len(P.lib) + len(P.hand) + len(P.gy) + len(P.exile) + len(lands) + len(board) + len(P.rock_cards)
            assert total + sum(1 for b in P.board if b.get("raised_from")) >= len(deck["cards"]) - 3, (seed, P.name)
            c = collections.Counter(b["card"]["face"] for b in P.board if b["card"]["legendary"] and not b["token"])
            assert not [n for n, k in c.items() if k > 1], (seed, c)


def test_every_atom_the_standard_modules_name_can_be_played():
    from mtg_data.sim import standard

    for a in standard.ATOMS | standard_cards.ATOMS:
        assert hasattr(engine.Game, "do_" + a), a


def test_no_two_mixins_define_the_same_method():
    seen = {}
    for cls in engine.Game.__mro__[1:-1]:
        for name in vars(cls):
            if name.startswith("__"):
                continue
            assert name not in seen, f"{name}: {seen[name]} and {cls.__name__}"
            seen[name] = cls.__name__


def test_every_atom_a_card_uses_is_one_the_engine_dispatches():
    """Ral's emblem had its method and wasn't in ATOMS, so nothing called it."""
    from mtg_data.sim import standard

    known = standard.ATOMS | standard_cards.ATOMS
    for name in dir(engine.Game):
        if name.startswith("do_"):
            assert name[3:] in known, name
