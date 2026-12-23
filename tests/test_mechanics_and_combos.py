"""
4.0.0: the rules a deck's plan rests on. Mana that isn't one a turn, extra land drops, cards cast from elsewhere,
fading, energy, continuous bonuses, sacrifice outlets, blinking, combos, and choosing attackers as a group.

The Forge scripts these tests need are written here, in Forge's syntax, for the tests. Combo cards keep their real
names, because combos.py knows them by name.
"""

import collections
import json
import os
import random

import pytest

from mtg_data.sim import combos, engine, formats, sim_check
from mtg_data.sim import forge as forgemod
from mtg_data.sim import matchup_lab as lab

HERE = os.path.dirname(os.path.abspath(__file__))
with open(os.path.join(HERE, "fixtures", "sim_atomic.json"), encoding="utf-8") as _fh:
    ATOMIC = json.load(_fh)

SCRIPTS = """
Name:Rainbow Bird|G|Creature Bird|0/1
A:AB$ Mana | Cost$ T | Produced$ Any
---
Name:Half Elf|G|Creature Elf|1/2
A:AB$ Mana | Cost$ T | Produced$ C
A:AB$ Mana | Cost$ T | Produced$ Any | RestrictValid$ Spell.Legendary
---
Name:Paper Lotus|0|Artifact|
A:AB$ Mana | Cost$ T Sac<1/CARDNAME> | Produced$ Any
---
Name:Dark Rite|B|Instant|
A:SP$ Mana | Produced$ B | Amount$ 3
---
Name:Ape Guide|2 R|Creature Ape|2/2
A:AB$ Mana | Cost$ ExileFromHand<1/CARDNAME> | Produced$ R | ActivationZone$ Hand
---
Name:Big Legend|2 B B|Legendary Creature Demon|6/6
K:Flying
---
Name:Land Lover|2 G|Creature Human|1/2
S:Mode$ Continuous | Affected$ You | AdjustLandPlays$ 2
---
Name:Swamp Troll|5 B|Creature Troll|6/5
K:TypeCycling:Swamp:1
---
Name:Fire Titan|1 R W|Legendary Creature Giant|6/6
K:Escape:R R W W ExileFromGrave<5/Card.Other/other>
T:Mode$ ChangesZone | Origin$ Any | Destination$ Battlefield | ValidCard$ Card.Self | Execute$ TrigSac
SVar:TrigSac:DB$ Sacrifice | SacValid$ Self | ConditionNotPresent$ Card.Self+escaped
---
Name:Fading Wave|2 W W|Enchantment|
K:Fading:5
A:AB$ ChangeZone | Cost$ SubCounter<1/FADE> | ValidTgts$ Creature | Origin$ Battlefield | Destination$ Exile
T:Mode$ ChangesZone | Origin$ Battlefield | Destination$ Any | ValidCard$ Card.Self | Execute$ TrigReturn
SVar:TrigReturn:DB$ ChangeZone | Defined$ ExiledWith | Origin$ Exile | Destination$ Battlefield
---
Name:Hungry Channeler|R|Creature Human|1/1
S:Mode$ Continuous | AffectedDefined$ Self | AddPower$ 2 | AddToughness$ 2 | AddKeyword$ Flying | Condition$ Delirium
---
Name:Life Cat|W|Creature Cat|1/1
T:Mode$ Phase | Phase$ End of Turn | ValidPlayer$ You | CheckSVar$ X | Execute$ TrigToken | TriggerZones$ Battlefield
SVar:TrigToken:DB$ Token | TokenScript$ w_1_1_cat | TokenOwner$ You
SVar:X:Count$LifeYouGainedThisTurn
---
Name:Goblin Cannon|1 R|Enchantment|
A:AB$ DealDamage | Cost$ Sac<1/Creature> | ValidTgts$ Any | NumDmg$ 1
---
Name:Sword Away|W|Instant|
A:SP$ ChangeZone | ValidTgts$ Creature | Origin$ Battlefield | Destination$ Exile | SubAbility$ DBGainLife
SVar:DBGainLife:DB$ GainLife | Defined$ TargetedController | LifeAmount$ X
SVar:X:Targeted$CardPower
---
Name:Prism End|X W|Sorcery|
A:SP$ ChangeZone | ValidTgts$ Permanent.nonLand | Origin$ Battlefield | Destination$ Exile | ConditionDefined$ Targeted | ConditionPresent$ Card.cmcLEX | ConditionCompare$ EQ1
SVar:X:Count$Converge
---
Name:Grave Dust|B|Instant|
A:SP$ ChangeZone | Origin$ Graveyard | Destination$ Exile | ValidTgts$ Card | RememberChanged$ True | SubAbility$ DBGain
SVar:DBGain:DB$ GainLife | Defined$ You | LifeAmount$ 3 | ConditionDefined$ Remembered | ConditionPresent$ Creature | ConditionCompare$ EQ1 | SubAbility$ DBDraw
SVar:DBDraw:DB$ Draw | ConditionDefined$ Remembered | ConditionPresent$ Creature | ConditionCompare$ EQ0
---
Name:Goryo Call|1 B|Instant|
A:SP$ ChangeZone | Origin$ Graveyard | Destination$ Battlefield | ValidTgts$ Creature.Legendary+YouCtrl | SubAbility$ DBPump | RememberChanged$ True
SVar:DBPump:DB$ Animate | Keywords$ Haste | Defined$ Remembered | AtEOT$ Exile
---
Name:Raise Dead Thing|1 B|Enchantment Aura|
K:Enchant:Creature.inZoneGraveyard
T:Mode$ ChangesZone | Origin$ Any | Destination$ Battlefield | ValidCard$ Card.Self | Execute$ TrigRaise
SVar:TrigRaise:DB$ ChangeZone | Origin$ Graveyard | Destination$ Battlefield | Defined$ Enchanted | RememberChanged$ True
---
Name:Costly Look|B|Sorcery|
A:SP$ Draw | NumCards$ 1 | SubAbility$ DBLose
SVar:DBLose:DB$ LoseLife | LifeAmount$ 2
---
Name:Loot Engine|2|Artifact|
A:AB$ Draw | Cost$ 2 T | NumCards$ 1 | SubAbility$ DBDiscard
SVar:DBDiscard:DB$ Discard | NumCards$ 1 | Mode$ TgtChoose
---
Name:Jace, Wielder of Mysteries|1 U U U|Legendary Planeswalker Jace|
A:AB$ Mill | Cost$ AddCounter<1/LOYALTY> | Planeswalker$ True | NumCards$ 2 | SubAbility$ DBDraw
SVar:DBDraw:DB$ Draw | Defined$ You | NumCards$ 1
---
Name:Demonic Consultation|B|Instant|
A:SP$ NameCard | Defined$ You
---
Name:Tainted Pact|1 B|Instant|
A:SP$ Repeat | RepeatSubAbility$ DBX
---
Name:Painter's Servant|2|Artifact Creature Scarecrow|1/3
---
Name:Grindstone|1|Artifact|
A:AB$ Repeat | Cost$ 3 T | ValidTgts$ Player | RepeatSubAbility$ DBX
---
Name:No Cost Wizard|no cost|Legendary Creature Wizard|3/3
---
Name:Voiced Captain|1 W|Creature Human|1/3
K:Mobilize:2
---
Name:Lake Lurker|2 U|Creature Merfolk|1/2
K:Affinity:Artifact
---
Name:Five Colour Binding|5 W|Enchantment|
---
Name:Pitch Fury|3 R R|Creature Elemental|3/3
---
Name:Red Filler|5 R|Creature Goblin|1/1
---
Name:Small Kill|B|Instant|
A:SP$ Destroy | ValidTgts$ Creature.totalPT_LE5
---
Name:Odd Filter|B|Instant|
A:SP$ Destroy | ValidTgts$ Creature.somethingNobodyReads
---
Name:Book Finder|1|Creature Human|1/1
T:Mode$ ChangesZone | Origin$ Any | Destination$ Battlefield | ValidCard$ Card.Self | Execute$ TrigFind
SVar:TrigFind:DB$ ChangeZone | Origin$ Library | Destination$ Hand | ChangeType$ Card.namedThe Cook Book | ChangeNum$ 1
---
Name:The Cook Book|1|Artifact|
---
Name:Back Again|2 R|Creature Goblin|1/1
T:Mode$ Phase | Phase$ Upkeep | ValidPlayer$ You | TriggerZones$ Graveyard | Execute$ TrigChange
SVar:TrigChange:DB$ ChangeZone | Origin$ Graveyard | Destination$ Hand | Defined$ Self
---
Name:Hidden Blade|2|Artifact Equipment|
K:Equip:2
S:Mode$ Continuous | Affected$ Creature.EquippedBy | AddPower$ 2 | AddToughness$ 2
T:Mode$ DamageDone | ValidSource$ Creature.EquippedBy | ValidTarget$ Player | CombatDamage$ True | Execute$ TrigDraw
SVar:TrigDraw:DB$ Draw | Defined$ You | NumCards$ 1
---
Name:Exile For Life|W|Instant|
A:SP$ ChangeZone | ValidTgts$ Creature | Origin$ Battlefield | Destination$ Exile | SubAbility$ DBGainLife
SVar:DBGainLife:DB$ GainLife | Defined$ TargetedController | LifeAmount$ X
SVar:X:Targeted$CardPower
---
Name:Drum|1|Artifact|
A:AB$ Mana | Cost$ T tapXType<1/Creature> | Produced$ Any
---
Name:Mantle|0|Artifact Equipment|
K:Equip:1
---
Name:Gilded Drake|1 U|Creature Drake|3/3
K:Flying
---
Name:Guide of Souls|W|Creature Human|1/2
---
Name:Keen-Eyed Curator|G G|Creature Raccoon|3/3
---
Name:Barrowgoyf|2 B|Creature Lhurgoyf|3/3
---
Name:Kappa Cannoneer|5 U|Artifact Creature Turtle|4/4
---
Name:Black Medal|2|Artifact|
S:Mode$ ReduceCost | ValidCard$ Card.Black | Type$ Spell | Activator$ You | Amount$ 1
""".replace("\n---\n", "\n~~~\n")  # noqa: E501


def _parse(block):
    head, _, rest = block.strip().partition("\n")
    name, cost, types, pt = head[5:].split("|")
    text = f"Name:{name}\nManaCost:{cost}\nTypes:{types}\n" + (f"PT:{pt}\n" if pt else "") + rest
    words = types.split()
    sup = [w for w in words if w == "Legendary"]
    kinds = [w for w in words if w in ("Creature", "Artifact", "Enchantment", "Instant", "Sorcery", "Planeswalker")]
    sub = [w for w in words if w not in sup + kinds]
    pips = [x for x in cost.split() if x not in ("no", "cost")]
    c = dict(
        name=name, manaValue=sum(int(x) if x.isdigit() else x != "X" for x in pips), types=kinds, supertypes=sup,
        subtypes=sub,
        text="Flying" if "K:Flying" in rest else "", colors=sorted({x for x in pips if x in "WUBRG"}),
        colorIdentity=sorted({x for x in pips if x in "WUBRG"}), keywords=["Flying"] if "K:Flying" in rest else [],
        legalities={"Modern": "Legal"}, layout="normal", type=types,
    )  # fmt: skip
    if pips:
        c["manaCost"] = "".join("{" + x + "}" for x in pips)
    if "Raise" in name:
        c["text"] = ("Enchanted creature gets -1/-0. When this leaves the battlefield, that creature's controller "
                     "sacrifices it.")  # fmt: skip
    if "Titan" in name:
        c["text"] = "sacrifice it unless it escaped"
    if "Mystic" in name or "Jace" in name:
        c["loyalty"] = "4"
    if "Lurker" in name:
        c["text"] = "Affinity for artifacts"
        c["keywords"] = ["Affinity"]  # as the card data has it: without "for artifacts"
    if "Pitch" in name:
        c["text"] = "You may exile a red card from your hand rather than pay this spell's mana cost."
        c["keywords"] = ["Evoke"]
        c["text"] = "Evoke—Exile a red card from your hand."
    if name == "Mantle":
        c["text"] = 'Equipped creature has "{T}: Add one mana of any color."\nEquip {1}'
    if name == "Drum":
        c["text"] = "{T}, Tap an untapped creature you control: Add one mana of any color."
    if name == "Hidden Blade":
        c["text"] = "Equipped creature gets +2/+2 and has protection from red and from blue."
    if "Binding" in name:
        c["text"] = "This spell costs {1} less to cast for each basic land type among lands you control."
    if pt:
        c["power"], c["toughness"] = pt.split("/")
    return name, [c], forgemod.parse_script(text)


CARDS = [_parse(b) for b in SCRIPTS.split("~~~")]


@pytest.fixture(autouse=True)
def _db():
    engine.set_db({**ATOMIC, **{n: a for n, a, _f in CARDS}})
    engine.set_forge({n: f for n, _a, f in CARDS})
    yield
    engine.set_forge({})


def _c(name, ident="WUBRG"):
    return engine.card_for(name, ident)


def _game(lib=30, **kw):
    prof = formats.profile("Modern")
    deck = dict(cards=["Island"] * lib, commander=None, ident="WUBRG")
    g = engine.Game(deck, deck, prof, 1, trace=True, turns=5, **kw)
    g.active = g.us
    g.turn_id = 10
    for P in (g.us, g.op):
        P.turn = 5
    return g, g.us, g.op


def _land(col="U", name="Island"):
    return dict(info=dict(c=col, t=(name,), e="untapped", n=1), ready=0, name=name, card=_c(name))


def _put(g, P, name, sick=False):
    g.enter(P, _c(name), g.other(P))
    b = P.board[-1]
    b["sick"] = sick
    return b


# ---------------------------------------------------------------------------------------------- mana


def test_a_creature_that_taps_for_any_colour_pays_for_coloured_spells():
    """Until 4.0.0 "any colour" was kept as the word Any, whose letters match no colour: it paid generic only."""
    g, P, _Q = _game()
    _put(g, P, "Rainbow Bird")
    assert engine.can_pay(P.sources(), 0, ["R"], False) and engine.can_pay(P.sources(), 0, ["U"], False)


def test_restricted_mana_is_any_colour_for_a_legend_only():
    g, P, _Q = _game()
    _put(g, P, "Half Elf")
    srcs = P.sources() + ["C", "C", "B"]
    assert engine.castable(P, _c("Big Legend"), srcs)
    assert not engine.can_pay(P.sources(), 0, ["G"], False)


def test_an_evoke_creature_is_cast_for_its_mana_when_there_is_the_mana():
    """Holding one with a card to pitch, castable offered only the pitch, cast refused it, and the main phase ended."""
    _g, P, _Q = _game()
    c = _c("Pitch Fury")
    P.hand = [c, _c("Red Filler")]
    assert c.get("pitch") == "R"
    assert engine.castable(P, c, ["R"] * 5)[2] == "normal"
    assert engine.castable(P, c, ["R"] * 4)[2] == "pitch"


def test_filters_the_engine_couldnt_read():
    g, P, Q = _game()
    _put(g, Q, "Grizzly Bears")
    assert g.removal_target(P, Q, _c("Small Kill")) is Q.board[0]
    assert g.removal_target(P, Q, _c("Odd Filter")) is None
    assert "filter:somethingNobodyReads" in _c("Odd Filter")["forge_unsupported"]  # and coverage says so
    P.lib = [_c("Island"), _c("The Cook Book")]
    _put(g, P, "Book Finder")
    assert [c["face"] for c in P.hand] == ["The Cook Book"]


def test_a_graveyard_trigger_works_from_the_graveyard_only():
    g, P, _Q = _game()
    _put(g, P, "Back Again")
    P.gy = [_c("Big Legend")]
    g.take_turn(P, g.other(P))
    assert [c["face"] for c in P.gy] == ["Big Legend"]
    P.gy.append(_c("Back Again"))
    P.lands, n = [], len(P.hand)
    g.take_turn(P, g.other(P))
    assert "Back Again" in [c["face"] for c in P.hand] and len(P.hand) >= n


def test_an_equipment_that_draws_when_its_creature_connects():
    g, P, Q = _game()
    blade, bear = _put(g, P, "Hidden Blade"), _put(g, P, "Grizzly Bears")
    g.attach(P, blade, bear)
    assert engine.protected_from(bear, _c("Ape Guide")) and not engine.protected_from(bear, _c("Dark Rite"))
    n = len(P.hand)
    g.combat(P, Q)
    assert Q.life < 20 and len(P.hand) == n + 1


def test_the_removal_window_gives_the_life_too_and_only_for_an_exiled_creature():
    g, P, Q = _game()
    big = _vanilla(g, Q, 5, 5)[0]
    P.hand, P.untapped = [_c("Exile For Life")], ["W"]
    g.active, life = Q, Q.life
    g.removal_window(P, Q)
    assert big not in Q.board and Q.life == life + 5
    g.locked.clear()
    g.apply_removal(P, Q, _c("Exile For Life"))  # nothing left to exile
    assert g.targeted_power == 0


def test_a_drum_needs_a_creature_and_a_mantle_isnt_a_mana_rock():
    g, P, _Q = _game()
    g.enter(P, _c("Drum"), g.other(P))
    P.rocks = [(c, 0) for c, _r in P.rocks]
    assert P.rocks and P.sources() == []
    _put(g, P, "Grizzly Bears")
    assert len(P.sources()) == 1
    assert not _c("Mantle").get("ramp")


def test_a_mana_creature_that_attacks_makes_no_mana_after_combat():
    g, P, Q = _game()
    bird = _put(g, P, "Rainbow Bird")
    bird["p"] = 3
    P.hand = []
    P.untapped = P.sources()
    g.combat(P, Q)
    assert bird.get("tapped") and P.untapped == []


def test_a_mana_creature_stays_home_when_its_mana_casts_something():
    g, P, Q = _game()
    bird = _put(g, P, "Rainbow Bird")
    bird["p"] = 1
    P.hand = [_c("Hungry Channeler")]
    P.untapped = P.sources()
    g.combat(P, Q)
    assert not bird.get("tapped") and P.untapped


def test_menace_and_shadow_blocks():
    g, P, Q = _game()
    a, b = _vanilla(g, P, 3, 3)[0], _vanilla(g, Q, 4, 4)[0]
    a["kw"] = {"Menace"}
    assert g.attack_outcome(P, a, Q.board, committed=True)[0] == "hits"  # one creature can't block it
    a["kw"], b["kw"] = set(), {"Shadow"}
    assert g.attack_outcome(P, a, Q.board, committed=True)[0] == "hits" and not g.can_chump(a, b)


def test_gilded_drake_trades_places_and_each_card_goes_to_its_owners_graveyard():
    g, P, Q = _game()
    _put(g, Q, "Big Legend")
    g.enter(P, _c("Gilded Drake"), Q)
    assert [b["card"]["face"] for b in P.board] == ["Big Legend"] and [b["card"]["face"] for b in Q.board] == [
        "Gilded Drake"
    ]
    g.kill(P, P.board[0])
    assert [c["face"] for c in Q.gy] == ["Big Legend"] and not P.gy
    Q.board = []
    g.enter(P, _c("Gilded Drake"), Q)
    assert not P.board and [c["face"] for c in P.gy] == ["Gilded Drake"]
    # a token copy is a token before it's traded away or sacrificed: it never becomes a card in a graveyard
    P.gy.clear()
    g.enter(P, _c("Gilded Drake"), Q, token=True)
    assert not P.board and not P.gy


def test_guide_of_souls_spends_three_energy_on_an_attacker():
    g, P, Q = _game()
    _put(g, P, "Guide of Souls")
    bear = _put(g, P, "Grizzly Bears")
    P.energy = 4
    g.combat(P, Q)
    assert P.energy == 1 and (bear["p"], bear["t"]) == (4, 4) and "Flying" in bear["kw"]


def test_keen_eyed_curator_grows_with_four_card_types():
    g, P, Q = _game()
    b = _put(g, P, "Keen-Eyed Curator")
    Q.gy = [_c("Big Legend"), _c("Dark Rite"), _c("Paper Lotus"), _c("Fading Wave")]
    P.untapped = ["G"] * 3
    g.staple_main(P, Q)
    assert (b["p"], len(Q.gy)) == (3, 4)  # three mana doesn't get there before combat
    P.untapped = ["G"] * 4
    g.staple_main(P, Q)
    assert (b["p"], b["t"]) == (7, 7) and "Trample" in b["kw"] and Q.gy == []


def test_barrowgoyf_mills_its_damage_and_takes_a_creature():
    g, P, Q = _game()
    b = _put(g, P, "Barrowgoyf")
    P.lib = [_c("Big Legend"), _c("Island"), _c("Island")] + [_c("Island")] * 20
    g.staple_hit(P, Q, b, 3)
    assert [c["face"] for c in P.hand] == ["Big Legend"] and len(P.gy) == 2


def test_kappa_cannoneer_grows_and_slips_past_blockers():
    g, P, Q = _game()
    k = _put(g, P, "Kappa Cannoneer")
    assert k["p"] == 5  # it counts itself
    _put(g, P, "Black Medal")
    blocker = _vanilla(g, Q, 9, 9)[0]
    assert k["p"] == 6 and g.attack_outcome(P, k, [blocker])[0] == "hits" and not g.can_chump(k, blocker)


def test_affinity_counts_artifacts_on_the_board_among_lands_and_mana_rocks():
    """Until 4.0.0 affinity did nothing: Emry cost three mana on every turn of every game."""
    g, P, _Q = _game()
    lurker = _c("Lake Lurker")
    assert engine.cost_of(P, lurker) == (2, ["U"])
    _put(g, P, "Black Medal")
    P.lands = [_land("C", "Island")]
    P.lands[0]["card"] = dict(P.lands[0]["card"], types=("Artifact", "Land"))
    assert engine.artifact_count(P) == 2 and engine.cost_of(P, lurker) == (0, ["U"])


def test_domain_takes_a_mana_off_for_each_basic_land_type():
    _g, P, _Q = _game()
    P.lands = [_land("U", "Island"), _land("B", "Swamp"), _land("U", "Island")]
    assert engine.cost_of(P, _c("Five Colour Binding"))[0] == 3


def test_a_medallion_discounts_its_controllers_spells_of_that_colour():
    g, P, Q = _game()
    _put(g, P, "Black Medal")
    assert engine.cost_of(P, _c("Big Legend"))[0] == 1 and engine.cost_of(Q, _c("Big Legend"))[0] == 2
    assert engine.cost_of(P, _c("Lake Lurker"))[0] == 1  # affinity counts it; it isn't black
    assert engine.cost_of(P, _c("Dark Rite")) == (0, ["B"])  # generic mana only


def test_a_painland_costs_a_life_for_colours_and_nothing_for_generic():
    assert engine.can_pay(["CUW-"], 0, ["U"], False) == ((0,), 1)
    assert engine.can_pay(["CUW-"], 1, [], False) == ((0,), 0)
    assert engine.can_pay(["CUW-", "U"], 1, ["U"], False) == ((0, 1), 0)  # the Island pays for blue
    assert engine.can_pay(["CUW-", "U"], 0, ["U"], False) == ((1,), 0)


def test_mana_confluence_always_costs_a_life_and_cant_be_paid_at_one():
    assert engine.can_pay(["BGRUW="], 1, [], False) == ((0,), 1)
    assert engine.can_pay(["BGRUW="], 1, [], False, life=1) is None


def test_paying_with_a_painland_takes_the_life():
    g, P, _Q = _game()
    P.untapped, life = ["BGRUW=", "U"], P.life
    g.pay_mana(P, engine.can_pay(P.untapped, 1, ["U"], False, P.life))
    assert P.untapped == [] and P.life == life - 1


def test_one_shot_mana_is_kept_until_used_and_then_gone():
    g, P, Q = _game()
    P.hand = [_c("Paper Lotus")]
    P.untapped = []
    P.untapped, ok = g.cast(P, P.hand[0], [], Q)
    assert ok and P.untapped == ["WUBRG*"] and not P.rocks
    P.one_shot = [x for x in P.untapped if x.endswith("*")]
    assert "WUBRG*" in P.sources()
    r = engine.can_pay(P.sources(), 0, ["R"], False)
    assert engine.spend(P.sources(), r[0]) == []


def test_rituals_and_spirit_guides_are_spent_on_a_spell_they_reach():
    g, P, Q = _game()
    P.lands = [_land("B", "Swamp"), _land("B", "Swamp")]
    P.untapped = P.sources()
    P.hand = [_c("Dark Rite"), _c("Big Legend")]
    g.burst(P, Q)
    assert [b["card"]["face"] for b in P.board] == ["Big Legend"] and not P.hand
    assert g.make_mana(P, Q, P.hand.append(_c("Ape Guide")) or P.hand[-1]) and P.untapped[-1] == "R~"


def test_rituals_stay_in_hand_when_they_reach_nothing():
    g, P, Q = _game()
    P.lands = [_land("B", "Swamp")]
    P.untapped = P.sources()
    P.hand = [_c("Dark Rite")]
    g.burst(P, Q)
    g.main_phase(P, Q, P.untapped, first=False)
    assert [c["face"] for c in P.hand] == ["Dark Rite"]


def test_a_card_without_a_mana_cost_cant_be_cast_by_paying_it():
    g, P, _Q = _game()
    assert engine.castable(P, _c("No Cost Wizard"), ["U"] * 9) is None


def test_payment_picks_match_trying_every_combination():
    """_picks skips repeats of the same colours: same answer as itertools.combinations, in the same order."""
    import itertools

    rng = random.Random(4)
    for _ in range(300):
        srcs = tuple(rng.choice(["U", "B", "UB", "C", "WUBRG"]) for _ in range(rng.randint(1, 7)))
        k = rng.randint(1, len(srcs))
        seen, want = set(), []
        for combo in itertools.combinations(range(len(srcs)), k):
            key = tuple(sorted(srcs[i] for i in combo))
            if key not in seen:
                seen.add(key)
                want.append(combo)
        assert engine._picks(srcs, k) == want


# ---------------------------------------------------------------------------------------------- lands


def test_extra_land_drops_are_used_and_one_a_turn_without_them():
    g, P, Q = _game()
    P.hand = [_c("Island") for _ in range(5)]
    g.play_lands(P, Q)
    assert len(P.lands) == 1
    _put(g, P, "Land Lover")
    g.play_lands(P, Q)
    assert len(P.lands) == 3


def test_landcycling_finds_a_land_when_there_is_none_in_hand():
    g, P, Q = _game()
    P.lands = [_land(), _land()]
    P.untapped = P.sources()
    P.lib = [_c("Island"), _c("Swamp")]
    P.hand = [_c("Swamp Troll")]
    g.cycle_step(P, Q)
    assert [c["face"] for c in P.hand] == ["Swamp"] and [c["face"] for c in P.gy] == ["Swamp Troll"]


def test_removing_a_card_takes_that_copy():
    a, b = _c("Island"), _c("Island")
    z = engine.Zone([a, b])
    z.remove(b)
    assert z[0] is a and len(z) == 1


# --------------------------------------------------------------------------------- casting from elsewhere


def test_escape_brings_a_titan_back_to_stay():
    g, P, Q = _game()
    P.lands = [_land("RW", "Plateau" if "Plateau" in ATOMIC else "Island") for _ in range(4)]
    P.untapped = ["RW"] * 4
    P.gy = [_c("Fire Titan")] + [_c("Island") for _ in range(5)]
    assert g.cast_from_gy(P, Q, first=True)
    assert [b["card"]["face"] for b in P.board] == ["Fire Titan"] and len(P.exile) == 5 and not P.gy


def test_a_titan_from_hand_is_sacrificed():
    g, P, _Q = _game()
    g.enter(P, _c("Fire Titan"), g.op)
    assert not P.board and [c["face"] for c in P.gy] == ["Fire Titan"]


def test_a_reanimation_with_haste_is_exiled_at_the_end_step():
    g, P, Q = _game()
    P.gy = [_c("Big Legend")]
    g.forge_resolve(P, Q, _c("Goryo Call"))
    b = P.board[-1]
    assert b["card"]["face"] == "Big Legend" and not b["sick"] and "Haste" in b["kw"]
    g.end_of_turn(P, Q)
    assert not P.board and [c["face"] for c in P.exile] == ["Big Legend"]


def test_a_reanimation_aura_raises_a_creature_and_leaves_with_it():
    """Until 4.0.0 Animate Dead entered as a permanent that did nothing."""
    g, P, Q = _game()
    P.gy = [_c("Big Legend")]
    P.hand = [_c("Raise Dead Thing")]
    P.untapped, ok = g.cast(P, P.hand[0], ["B", "B"], Q)
    legend = next(b for b in P.board if b["card"]["creature"])
    aura = next(b for b in P.board if not b["card"]["creature"])
    assert ok and (legend["p"], legend["t"]) == (5, 6) and not P.gy
    g.kill(P, aura)
    assert not P.board and sorted(c["face"] for c in P.gy) == ["Big Legend", "Raise Dead Thing"]


def test_no_spell_is_cast_with_the_last_life():
    g, P, Q = _game()
    P.life = 2
    P.hand = [_c("Costly Look")]
    P.lands = [_land("B", "Swamp")]
    g.main_phase(P, Q, ["B"], first=False)
    assert len(P.hand) == 1 and P.life == 2


def test_no_draw_spell_is_cast_into_an_empty_library():
    g, P, Q = _game(lib=1)
    P.hand = [_c("Costly Look")]
    g.main_phase(P, Q, ["B"], first=False)
    assert len(P.hand) == 1


# ------------------------------------------------------------------------------------ fading, buffs, triggers


def test_a_fading_wave_gives_back_what_it_took():
    g, P, Q = _game()
    for _ in range(2):
        _put(g, P, "Grizzly Bears")
    _put(g, Q, "Grizzly Bears")
    g.enter(P, _c("Fading Wave"), Q)
    wave = P.board[-1]
    assert not Q.board and wave["fade"] == 4 and len(Q.exile) == 1
    for _ in range(4):
        g.fading(P, Q)
    assert wave in P.board
    g.fading(P, Q)
    assert wave not in P.board and [b["card"]["face"] for b in Q.board] == ["Grizzly Bears"] and not Q.exile


def test_a_conditional_bonus_comes_and_goes():
    g, P, _Q = _game()
    b = _put(g, P, "Hungry Channeler")
    assert (b["p"], b["t"]) == (1, 1)
    P.gy = [_c(n) for n in ("Island", "Grizzly Bears", "Paper Lotus", "Dark Rite")]
    g.refresh_statics()
    assert (b["p"], b["t"]) == (3, 3) and "Flying" in b["kw"]
    P.gy = []
    g.refresh_statics()
    assert (b["p"], b["t"]) == (1, 1) and "Flying" not in b["kw"]


def test_an_end_step_trigger_with_a_condition_waits_for_it():
    g, P, Q = _game()
    _put(g, P, "Life Cat")
    g.end_of_turn(P, Q)
    assert len(P.board) == 1
    P.life += 2
    g.end_of_turn(P, Q)
    assert len(P.board) == 2 and P.board[-1]["card"]["face"] == "Cat"


def test_a_token_with_two_types_is_read_when_only_some_scripts_are_loaded():
    one = {"Life Cat": next(f for n, _a, f in CARDS if n == "Life Cat")}
    engine.set_forge(one)
    assert forgemod.token_keywords("w_2_1_cat_warrior") is None
    engine.set_forge(one, ["cat", "warrior"])  # what a matchup-lab worker gets
    assert forgemod.token_keywords("w_2_1_cat_warrior") == ()


def test_swords_gives_back_the_creatures_power_in_life():
    g, P, Q = _game()
    _put(g, Q, "Big Legend")
    life = Q.life
    g.forge_resolve(P, Q, _c("Sword Away"))
    assert not Q.board and Q.life == life + 6


def test_a_mana_value_limit_on_removal_is_respected():
    g, P, Q = _game()
    _put(g, Q, "Big Legend")
    P.hand = [_c("Prism End")]
    P.untapped = ["W", "U"]
    assert g.removal_target(P, Q, P.hand[0]) is None  # mana value 4, two colours
    P.untapped = ["W", "U", "B", "R"]
    assert g.removal_target(P, Q, P.hand[0]) is Q.board[0]


def test_an_effect_that_depends_on_the_last_one_only_happens_when_it_should():
    g, P, Q = _game()
    Q.gy = [_c("Grizzly Bears")]
    life, hand = P.life, len(P.hand)
    g.forge_resolve(P, Q, _c("Grave Dust"))
    assert P.life == life + 3 and len(P.hand) == hand  # a creature card: life, no draw


def test_drawing_then_discarding_discards_our_own_card():
    g, P, Q = _game()
    Q.hand = [_c("Island")]
    g.run_atoms(P, Q, engine.AUTO[_c("Loot Engine")["face"]]["activated"][0]["atoms"], None, _c("Loot Engine"))
    assert len(Q.hand) == 1 and len(P.gy) == 1


def test_bombardment_goes_all_in_when_it_kills_and_not_before():
    g, P, Q = _game()
    _put(g, P, "Goblin Cannon")
    _vanilla(g, P, 6, 6, 3)
    Q.life = 10
    g.activate_step(P, Q)
    assert len(P.board) == 4
    Q.life = 3
    g.live = True
    with pytest.raises(engine.GameOver):
        g.activate_step(P, Q)


# ---------------------------------------------------------------------------------------------- combos


def _ready_to_win(untapped=("U", "U", "U", "U", "B")):
    g, P, Q = _game()
    P.lands = [_land() for _ in range(len(untapped))]
    P.untapped = list(untapped)
    P.hand = [_c("Jace, Wielder of Mysteries"), _c("Demonic Consultation")]
    g.live = True
    return g, P, Q


def test_jace_and_consultation_win_the_turn_both_are_paid_for():
    g, P, Q = _ready_to_win()
    with pytest.raises(engine.GameOver):
        g.combo_step(P, Q)
    assert Q.life <= 0 and any("empty library" in x for x in g.log)


def test_consultation_isnt_cast_without_jace_or_the_mana():
    g, P, Q = _ready_to_win(("U", "U", "U", "U"))
    assert not g.combo_step(P, Q)
    g, P, Q = _game()  # a list with no Jace in it
    P.hand, P.untapped = [_c("Demonic Consultation")], ["B"] * 5
    assert not g.combo_step(P, Q) and not g.holds_piece(P, P.hand[0])


def test_a_counterspell_on_jace_stops_the_combo():
    g, P, Q = _ready_to_win()
    Q.hand = [_c("Counterspell")]
    Q.untapped = ["U", "U"]
    P.combo_waits = {1, 2, 3}  # it has waited long enough
    assert g.combo_step(P, Q)
    assert Q.life > 0 and P.lib and [c["face"] for c in P.hand] == ["Demonic Consultation"]


def test_the_pilot_waits_when_the_opponent_holds_up_counters():
    g, P, Q = _ready_to_win()
    Q.hand = [_c("Counterspell") for _ in range(4)]
    Q.untapped = ["U", "U"]
    assert not g.combo_step(P, Q)
    assert len(P.hand) == 2 and P.combo_waits == {P.turn}


def test_pact_needs_a_library_without_repeats():
    g, P, Q = _ready_to_win(("U", "U", "U", "U", "B", "B"))
    P.hand = [_c("Jace, Wielder of Mysteries"), _c("Tainted Pact")]
    assert not g.combo_step(P, Q)  # thirty Islands
    P.lib = [_c("Island"), _c("Swamp"), _c("Grizzly Bears")]
    with pytest.raises(engine.GameOver):
        g.combo_step(P, Q)


def test_grindstone_empties_the_library_and_the_next_draw_loses():
    g, P, Q = _game()
    P.hand = [_c("Painter's Servant"), _c("Grindstone")]
    P.untapped = ["C"] * 6
    assert g.combo_step(P, Q) and not Q.lib
    g.live = True
    with pytest.raises(engine.GameOver):
        Q.draw(1)


def test_a_tutor_finds_the_missing_piece():
    g, P, _Q = _game()
    jace, bear = _c("Jace, Wielder of Mysteries"), _c("Big Legend")
    P.hand = [_c("Demonic Consultation")]
    P.lib = [bear, jace]
    assert engine.card_value(P, jace) > engine.card_value(P, bear)
    P.hand = [_c("Demonic Consultation"), _c("Jace, Wielder of Mysteries")]
    assert g.piece_bonus(P, jace) == 0  # one is enough


def test_every_combo_has_a_method_and_known_pieces():
    for c in combos.COMBOS.values():
        assert callable(getattr(engine.Game, c["go"]))
        assert set(c["hold"]) <= {n for g in c["need"] for n in g}


# ---------------------------------------------------------------------------------------------- attacks


def _vanilla(g, P, p, t, n=1, name="Grizzly Bears"):
    out = []
    for _ in range(n):
        b = _put(g, P, name)
        b["p"], b["t"] = p, t
        b["card"] = dict(b["card"], p=p, tough=t)
        out.append(b)
    return out


def test_one_big_blocker_doesnt_hold_back_a_whole_team():
    g, P, Q = _game()
    team = _vanilla(g, P, 2, 2, 5)
    _vanilla(g, Q, 4, 4)
    got = g.choose_attack(P, Q, team, Q.board, False)
    assert len(got) >= 4  # it eats one of them


def test_a_lone_small_creature_stays_home_from_a_big_blocker():
    g, P, Q = _game()
    team = _vanilla(g, P, 2, 2)
    _vanilla(g, Q, 4, 4)
    assert g.choose_attack(P, Q, team, Q.board, False) == []


def test_nobody_attacks_into_dying_on_the_way_back():
    g, P, Q = _game()
    P.life = 4
    team = _vanilla(g, P, 3, 3)
    _vanilla(g, Q, 4, 2)
    Q.board[0]["tapped"] = True  # no blockers now, but it untaps
    assert g.choose_attack(P, Q, team, [], False) == []


def test_a_lethal_attack_is_made_whatever_it_leaves_open():
    g, P, Q = _game()
    P.life, Q.life = 1, 3
    team = _vanilla(g, P, 3, 3)
    _vanilla(g, Q, 4, 2)
    Q.board[0]["tapped"] = True
    assert g.choose_attack(P, Q, team, [], False) == team


def test_two_creatures_gang_up_on_one_attacker():
    g, P, Q = _game()
    big = _vanilla(g, P, 3, 4)[0]
    _vanilla(g, Q, 2, 2, 2)
    plan = [[big, "hits", None, 0]]
    left = g.gang_blocks(P, Q, plan, list(Q.board), False)
    assert plan[0][1] == "gang" and len(plan[0][2]) == 2 and left == []
    dies, dead, through = g.gang_result(big, plan[0][2])
    assert dies and len(dead) == 1 and through == 0  # 3 damage kills one of them


def test_a_gang_block_isnt_made_when_it_doesnt_kill():
    g, P, Q = _game()
    big = _vanilla(g, P, 4, 6)[0]
    _vanilla(g, Q, 2, 2, 2)
    plan = [[big, "hits", None, 0]]
    left = g.gang_blocks(P, Q, plan, list(Q.board), False)
    assert plan[0][1] == "hits" and len(left) == 2


def test_first_strike_kills_a_gang_blocker_before_it_deals_damage():
    g, P, Q = _game()
    knight = _vanilla(g, P, 2, 4)[0]
    knight["kw"] = set(knight["kw"]) | {"First Strike"}
    pair = _vanilla(g, Q, 2, 2, 2)
    dies, dead, _through = g.gang_result(knight, pair)
    assert not dies and len(dead) == 1  # only one of them is left to hit back


def test_mobilize_makes_attackers_for_the_turn():
    g, P, Q = _game()
    _put(g, P, "Voiced Captain")
    life = Q.life
    g.combat(P, Q)
    assert Q.life == life - 3 and [b["card"]["face"] for b in P.board] == ["Voiced Captain"]


# ------------------------------------------------------------------------------ the check against real results


def test_a_game_edge_grows_over_a_match():
    assert sim_check.match_rate(0.5) == 0.5 and sim_check.match_rate(0.6) == pytest.approx(0.648)
    assert sim_check.match_rate(0.6, best_of=1) == 0.6


def test_compare_scores_a_perfect_and_a_backwards_simulator():
    real = [("A", "B", 70, 30), ("A", "C", 60, 40), ("B", "C", 45, 55)]
    good = sim_check.compare(real, {("A", "B"): [640, 360, 0], ("A", "C"): [567, 433, 0], ("B", "C"): [467, 533, 0]})
    bad = sim_check.compare(real, {("A", "B"): [300, 700, 0], ("A", "C"): [350, 650, 0], ("B", "C"): [600, 400, 0]})
    assert good["favourite"] == 1 and good["miss"] < 0.02 and good["best_loglik"] > 5
    assert bad["favourite"] == 0 and bad["loglik"] < 0 and bad["best_pull"] == 0


def test_the_saved_fit_flags_a_deck_the_sim_gets_wrong(tmp_path, monkeypatch):
    monkeypatch.setattr(sim_check, "CONFIG_DIR", str(tmp_path))
    monkeypatch.setattr(lab, "_CONFIG", str(tmp_path))
    real = [("A", "B", 25, 25), ("C", "D", 3, 3)]
    fit = sim_check.compare(real, {("A", "B"): [80, 20, 0], ("C", "D"): [50, 50, 0]})
    sim_check.save_fit("Duel Commander", fit, {"from": "x", "to": "y"}, 100)
    fd = lab.FormatData.__new__(lab.FormatData)
    fd.prof, fd.data_dir = {"name": "Duel Commander"}, str(tmp_path / "scrapes")
    assert fd.fit("A")["off"] == "strong" and fd.fit("B")["off"] == "weak"
    assert fd.fit("C") is None  # six matches say nothing
    assert "too strong here" in lab.fit_words(fd.fit("A")) and lab.fit_words(None) == "no real results to check"
    assert "coin flip" in lab.forecast_words(fd.fit_file())


def test_the_real_results_on_file_are_well_formed():
    with open(sim_check.results_path("Duel Commander"), encoding="utf-8") as fh:
        d = json.load(fh)
    pairs = [frozenset(r[:2]) for r in d["matches"]]
    assert len(pairs) == len(set(pairs)) and all(len(p) == 2 for p in pairs)
    assert all(r[2] >= 0 and r[3] >= 0 and r[2] + r[3] > 0 for r in d["matches"])


def test_saved_games_are_keyed_by_every_file_the_engine_is_made_of():
    import re

    src = open(os.path.join(os.path.dirname(engine.__file__), "matchup_lab.py"), encoding="utf-8").read()
    listed = set(re.findall(r'"(\w+\.py)"', src[src.index("def _engine_hash") : src.index("def run_key")]))
    parts = re.findall(r"^from mtg_data\.sim import (.+)$", open(engine.__file__, encoding="utf-8").read(), re.M)
    used = {w.split(" as ")[0].strip() + ".py" for line in parts for w in line.split(",")}
    assert used <= listed, used - listed


# -------------------------------------------------------------------------------- nothing is lost or doubled


def _where(g):
    """Every card in the game by name, wherever it is; tokens aside."""
    n = collections.Counter()
    for X in (g.us, g.op):
        zones = [X.lib, X.hand, X.gy, X.exile, [x["card"] for x in X.lands], [c for _t, c in X.suspended]]
        zones.append([b["card"] for b in X.board if not b["token"] and b.get("manland") is None])
        zones.append(list({id(c): c for c in X.rock_cards}.values()))
        for b in X.board:
            zones += [[x["card"] for x in ls] for _V, ls in b.get("held_lands", ())]
            zones += [cs for _V, cs in b.get("held_cards", ())]
            zones.append(list(b.get("auras", ())))  # bestowed
        if X.cmd is not None and X.cmd_zone:
            zones.append([X.cmd])
        for z in zones:
            for c in z:
                while "_orig" in c or c.get("orig"):
                    c = c.get("_orig") or c["orig"]
                n[c["name"]] += 1
    return n


@pytest.mark.parametrize("seed", range(40))
def test_no_card_is_ever_lost_or_doubled(seed):
    """Random piles of every card in the fixtures, played out: the same cards are in the game after every turn."""
    rng = random.Random(seed)
    skip = {"Siphon Insight"}  # it makes a card out of the opponent's library
    names = [
        n
        for n in [*ATOMIC, *(c[0] for c in CARDS)]
        if n not in skip and "Land" not in (ATOMIC.get(n) or [{}])[0].get("types", [])
    ]
    lands = ["Island", "Swamp", "Mountain", "Plains", "Forest"]
    lands = [x for x in lands if x in ATOMIC]
    decks = [
        dict(cards=rng.choices(names, k=36) + rng.choices(lands, k=24), commander=None, ident="WUBRG") for _ in "ab"
    ]
    g = engine.Game(*decks, formats.profile("Modern"), seed, turns=10, realistic="both")
    turn, before = engine.Game.take_turn, []

    def take_turn(P, opp):
        turn(g, P, opp)
        now = _where(g)
        before.append(now)
        assert now == before[0], (now - before[0], before[0] - now)
        for X in (g.us, g.op):
            assert not [b for b in X.board if b["card"]["creature"] and b["t"] <= 0]
            assert X.energy >= 0 and X.foods >= 0 and not [x for x in X.untapped if x.endswith("~")]

    g.take_turn = take_turn
    g.run()
    assert len(before) >= 2
