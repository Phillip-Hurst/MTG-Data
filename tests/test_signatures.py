"""
4.0.0: the nine cards of the Kefka list whose lines of play are in signatures.py, each played through the engine.

The Forge scripts these tests need are written here, in Forge's syntax, for the tests.
"""

import collections
import random

import pytest
import test_mechanics_and_combos as base
from test_mechanics_and_combos import _c, _game, _land, _put, _vanilla

from mtg_data.sim import engine, formats, signatures
from mtg_data.sim import forge as forgemod

SCRIPTS = """
Name:Cori-Steel Cutter|1 R|Artifact Equipment|
S:Mode$ Continuous | Affected$ Creature.EquippedBy | AddPower$ 1 | AddToughness$ 1 | AddKeyword$ Trample & Haste
T:Mode$ SpellCast | ValidActivatingPlayer$ You | ActivatorThisTurnCast$ EQ2 | Execute$ Mk | TriggerZones$ Battlefield
SVar:Mk:DB$ Token | TokenScript$ w_1_1_monk_prowess
K:Equip:1 R
~~~
Name:Kaito, Bane of Nightmares|2 U B|Legendary Planeswalker Kaito|
Loyalty:4
K:Ninjutsu:1 U B
A:AB$ Effect | Cost$ AddCounter<1/LOYALTY> | Planeswalker$ True | StaticAbilities$ Boost
A:AB$ Surveil | Cost$ AddCounter<0/LOYALTY> | Amount$ 2 | Planeswalker$ True | SubAbility$ Dr
SVar:Dr:DB$ Draw | NumCards$ PlayerCountRegisteredOpponents$HasPropertyLostLifeThisTurn
A:AB$ Tap | Cost$ SubCounter<2/LOYALTY> | ValidTgts$ Creature | Planeswalker$ True
~~~
Name:Dauthi Voidwalker|B B|Creature Dauthi Rogue|3/2
K:Shadow
R:Event$ Moved | ActiveZones$ Battlefield | Destination$ Graveyard | ValidCard$ Card.!token+OppOwn | ReplaceWith$ Exile
SVar:Exile:DB$ ChangeZone | Hidden$ True | Origin$ All | Destination$ Exile | Defined$ ReplacedCard
~~~
Name:Nethergoyf|B|Creature Lhurgoyf|
~~~
Name:Murktide Regent|5 U U|Creature Dragon|3/3
K:Delve
K:Flying
K:etbCounter:P1P1:X:no Condition:enters with a counter for each instant and sorcery card exiled with it
SVar:X:Count$ValidExile Instant.ExiledWithSource,Sorcery.ExiledWithSource
~~~
Name:The Soul Stone|1 B|Legendary Artifact|
A:AB$ Mana | Cost$ T | Produced$ B
~~~
Name:The Theorist, Jace Beleren|2 U U|Legendary Planeswalker Jace|
Loyalty:3
A:AB$ Token | Cost$ AddCounter<1/LOYALTY> | Planeswalker$ True | TokenScript$ u_1_1_illusion
A:AB$ Draw | Cost$ SubCounter<6/LOYALTY> | Planeswalker$ True | Ultimate$ True | NumCards$ 3
~~~
Name:Big Dragon|6|Creature Dragon|7/7
~~~
Name:Small Bolt|R|Instant|
A:SP$ DealDamage | ValidTgts$ Any | NumDmg$ 3
~~~
Name:Small Think|U|Sorcery|
A:SP$ Draw | NumCards$ 1
"""

CARDS = [base._parse(b) for b in SCRIPTS.split("~~~")]
for _n, _a, _f in CARDS:
    if "Kaito" in _n or "Theorist" in _n:
        _a[0]["loyalty"] = "4" if "Kaito" in _n else "3"
    if _n == "Nethergoyf":
        _a[0].update(power="*", toughness="1+*")
    if _n == "Murktide Regent":
        _a[0].update(keywords=["Delve", "Flying"], text="Delve\nFlying")
    if _n == "Dauthi Voidwalker":
        _a[0].update(keywords=["Shadow"], text="Shadow")
    if _n == "Cori-Steel Cutter":
        _a[0].update(keywords=["Equip"], text="Equip {1}{R}")
    if _n == "The Soul Stone":
        _a[0].update(keywords=["Indestructible"], text="Indestructible\n{T}: Add {B}.")


@pytest.fixture(autouse=True)
def _db():
    engine.set_db({**base.ATOMIC, **{n: a for n, a, _f in CARDS}})
    engine.set_forge({n: f for n, _a, f in CARDS})
    yield
    engine.set_forge({})


def _named(P, name):
    return [b for b in P.board if b["card"]["face"] == name]


# ----------------------------------------------------------------------------------- Cori-Steel Cutter


def test_cutter_makes_a_monk_on_the_second_spell_and_rides_it_into_combat():
    g, P, Q = _game()
    cutter = _put(g, P, "Cori-Steel Cutter")
    g.on_cast(P, _c("Grizzly Bears"), Q)
    assert not _named(P, "Monk")
    g.on_cast(P, _c("Grizzly Bears"), Q)
    (monk,) = _named(P, "Monk")
    assert cutter["attached"] is monk and (monk["p"], monk["t"]) == (2, 2) and {"Haste", "Trample"} <= monk["kw"]
    assert not monk["sick"]  # haste: it attacks this turn
    g.on_cast(P, _c("Small Think"), Q)
    assert (monk["p"], monk["t"]) == (3, 3) and len(_named(P, "Monk")) == 1  # prowess, and only the second spell
    g.combat(P, Q)
    assert Q.life == 17
    g.end_pumps()
    assert (monk["p"], monk["t"]) == (2, 2)


def test_cutter_stays_on_a_big_creature():
    g, P, Q = _game()
    cutter = _put(g, P, "Cori-Steel Cutter")
    dragon = _put(g, P, "Big Dragon")
    g.attach(P, cutter, dragon)
    g.monk(P, Q, cutter)
    assert cutter["attached"] is dragon and _named(P, "Monk")[0]["p"] == 1


# ----------------------------------------------------------------------------------- Kaito


def test_kaito_comes_in_by_ninjutsu_for_the_unblocked_strix():
    g, P, Q = _game()
    strix = _put(g, P, "Baleful Strix")
    P.hand, P.untapped = [_c("Kaito, Bane of Nightmares")], ["U", "B", "R"]
    assert g.hold_for_ninjutsu(P, Q, P.untapped)
    g.combat(P, Q)
    (kaito,) = _named(P, "Kaito, Bane of Nightmares")
    assert Q.life == 17 and strix not in P.board and [c["face"] for c in P.hand] == ["Baleful Strix"]
    assert not P.untapped and kaito["tapped"]
    assert kaito["card"]["pw"] and not kaito["card"]["creature"] and kaito["loyalty"] == 4  # a planeswalker again
    g.walkers(P, Q)
    assert P.turn_draws == 1 and kaito["loyalty"] == 4, g.log  # they lost life: the 0 surveils and draws


def test_kaito_attacks_on_his_own_turn_and_isnt_a_blocker_on_theirs():
    g, P, Q = _game()
    kaito = _put(g, P, "Kaito, Bane of Nightmares")
    P.ninjas = 1
    g.kaito_up(P)
    assert (kaito["p"], kaito["t"]) == (4, 5) and "Hexproof" in kaito["kw"]
    _vanilla(g, Q, 3, 3)
    assert g.incoming(P) == 3  # he's no blocker on their turn
    Q.board = []
    g.combat(P, Q)
    assert Q.life == 16
    _vanilla(g, Q, 6, 6)
    kaito["tapped"] = False
    g.combat(P, Q)
    assert kaito in P.board and not kaito["tapped"]  # he doesn't attack into what kills him


def test_no_ninjutsu_without_the_mana_or_an_open_attack():
    g, P, Q = _game()
    _put(g, P, "Baleful Strix")
    P.hand, P.untapped = [_c("Kaito, Bane of Nightmares")], ["U", "R", "R"]
    g.combat(P, Q)
    assert Q.life == 19 and len(P.hand) == 1
    g, P, Q = _game()
    _vanilla(g, P, 2, 2)
    _vanilla(g, Q, 4, 4)
    P.untapped = ["U", "B", "R"]
    P.hand = [_c("Kaito, Bane of Nightmares")]
    assert g.hold_for_ninjutsu(P, Q, P.untapped) is None


def test_kaitos_minus_stuns_for_two_of_their_untaps():
    g, P, Q = _game()
    _put(g, P, "Kaito, Bane of Nightmares")
    big = _put(g, Q, "Big Dragon")
    g.walkers(P, Q)
    assert big["tapped"] and big["stun"] == 2 and _named(P, "Kaito, Bane of Nightmares")[0]["loyalty"] == 2


def test_kaito_killed_as_a_creature_is_a_planeswalker_card_in_the_graveyard():
    g, P, _Q = _game()
    kaito = _put(g, P, "Kaito, Bane of Nightmares")
    g.kaito_up(P)
    g.kill(P, kaito)
    assert P.gy[-1]["pw"] and "orig" not in P.gy[-1]


# ----------------------------------------------------------------------------------- Kefka, Ruler of Ruin


def _kefka(g, P):
    b = _put(g, P, "Kefka, Court Mage // Kefka, Ruler of Ruin")
    P.gy, P.hand = [], []
    return b


def test_kefka_turns_over_for_eight_and_draws_for_the_damage():
    g, P, Q = _game()
    kefka = _kefka(g, P)
    _vanilla(g, Q, 2, 2)
    P.untapped = ["B"] * 7
    g.kefka_transform(P, Q)
    assert kefka["card"]["face"] == signatures.KEFKA
    P.untapped = ["B"] * 8
    g.kefka_transform(P, Q)
    assert (kefka["p"], kefka["t"]) == (5, 7) and "Flying" in kefka["kw"] and not Q.board and not P.untapped
    P.hand, life = [], Q.life
    g.combat(P, Q)
    assert Q.life == life - 5 and len(P.hand) == 5
    P.life -= 2
    assert len(P.hand) == 5  # our own loss draws nothing
    g.active = Q
    Q.life -= 2
    assert len(P.hand) == 5  # only during our turn
    g.kill(P, kefka)
    assert P.gy[-1]["face"] == signatures.KEFKA


def test_kefkas_draw_is_forced_and_can_deck_us():
    g, P, Q = _game()
    kefka = _kefka(g, P)
    P.untapped = ["B"] * 8
    g.kefka_transform(P, Q)
    assert kefka["card"]["face"] == signatures.RULER
    P.lib, g.live = P.lib[:2], True
    with pytest.raises(engine.GameOver):
        Q.life -= 3
    assert P.life <= 0


# ----------------------------------------------------------------------------------- Dauthi Voidwalker


def test_voidwalker_plays_the_best_card_it_exiled_and_gives_it_back_to_its_owner():
    g, P, Q = _game()
    walker = _put(g, P, "Dauthi Voidwalker")
    small, big = _c("Grizzly Bears"), _c("Big Dragon")
    g.bury(Q, small)
    assert Q.void == [small] and not Q.gy
    g.staple_main(P, Q)
    assert walker in P.board  # a Bear isn't worth the Voidwalker
    g.bury(Q, big)
    g.staple_main(P, Q)
    assert walker not in P.board and [b["card"]["face"] for b in P.board] == ["Big Dragon"]
    g.kill(P, P.board[0])
    assert any(c is big for c in Q.gy) and not any(c is big for c in P.gy)


def test_voidwalker_leaves_lands_and_its_own_exile_alone():
    g, P, Q = _game()
    _put(g, P, "Dauthi Voidwalker")
    g.bury(Q, _c("Island"))
    Q.exile.append(_c("Big Dragon"))  # exiled by something else: no void counter
    g.staple_main(P, Q)
    assert _named(P, "Dauthi Voidwalker")


# ----------------------------------------------------------------------------------- Psychic Frog


def _frog(g, P):
    b = _put(g, P, "Psychic Frog")
    P.hand, P.gy = [], []
    P.lands = [_land() for _ in range(5)]  # enough that a land in hand is a cheap discard
    return b


def test_frog_flies_over_a_blocker_for_three_graveyard_cards():
    g, P, Q = _game()
    frog = _frog(g, P)
    _vanilla(g, Q, 0, 4)
    P.gy = [_c("Opt") for _ in range(4)]
    g.combat(P, Q)
    assert Q.life == 19 and len(P.gy) == 1 and len(P.exile) == 3 and len(P.hand) == 1
    g.end_pumps()
    assert "Flying" not in frog["kw"]


def test_frog_doesnt_spend_the_graveyard_when_the_way_is_clear():
    g, P, Q = _game()
    _frog(g, P)
    P.gy = [_c("Opt") for _ in range(4)]
    g.combat(P, Q)
    assert Q.life == 19 and len(P.gy) == 4


def test_frog_discards_for_lethal():
    g, P, Q = _game()
    _frog(g, P)
    P.hand, Q.life, g.live = [_c("Opt"), _c("Big Dragon")], 3, True
    with pytest.raises(engine.GameOver):
        g.combat(P, Q)
    assert Q.life <= 0


def test_frog_wins_a_fight_for_one_card_attacking_or_blocking():
    g, P, Q = _game()
    frog = _frog(g, P)
    P.hand = [_c("Island"), _c("Big Dragon")]
    P.land_drops = (g.turn_id, 1)  # this turn's land is down, so the Island is the spare card
    bear = _vanilla(g, Q, 2, 2)[0]
    plan = [[frog, "trade", bear, 0]]
    g.frog_after_blocks(P, Q, plan)
    assert (frog["p"], frog["t"]) == (2, 3) and [c["face"] for c in P.hand] == ["Big Dragon"]
    g, P, Q = _game()
    frog = _frog(g, Q)
    Q.hand = [_c("Island")]
    bear = _vanilla(g, P, 2, 2)[0]
    g.frog_after_blocks(P, Q, [[bear, "blocked", frog, 0]])
    assert (frog["p"], frog["t"]) == (2, 3) and not Q.hand


def test_frog_survives_a_bolt_for_two_cheap_cards_and_no_more():
    g, P, Q = _game()
    frog = _frog(g, Q)
    Q.hand = [_c("Island"), _c("Island"), _c("Big Dragon")]
    g.apply_removal(P, Q, _c("Small Bolt"))
    assert frog in Q.board and (frog["p"], frog["t"]) == (3, 4) and len(Q.hand) == 1
    g, P, Q = _game()
    frog = _frog(g, Q)
    Q.hand = [_c("Island")]
    g.apply_removal(P, Q, _c("Small Bolt"))
    assert frog not in Q.board and len(Q.hand) == 1


def test_frog_eats_spare_lands_and_the_cleanup_discard():
    g, P, Q = _game()
    frog = _frog(g, P)
    P.lands = [_land() for _ in range(6)]
    P.hand = [_c("Island"), _c("Island"), _c("Opt")]
    g.frog_before(P, Q)
    assert frog["p"] == 3 and [c["face"] for c in P.hand] == ["Opt"]
    P.hand = [_c("Opt") for _ in range(9)]
    g.frog_cleanup(P)
    assert len(P.hand) == 7 and frog["p"] == 5


# ----------------------------------------------------------------------------------- Nethergoyf


def test_nethergoyf_escapes_only_when_it_comes_back_with_a_body():
    g, P, Q = _game()
    goyf = _c("Nethergoyf")
    assert goyf["escape"]
    four = [_c("Opt"), _c("Small Think"), _c("Island"), _c("Grizzly Bears")]
    P.untapped, P.gy = ["B"] * 3, [goyf, *four]
    assert not g.cast_from_gy(P, Q, False)  # it would be a 0/1
    P.gy = [goyf, *four, _c("Opt"), _c("Island")]
    assert g.cast_from_gy(P, Q, False)
    (b,) = _named(P, "Nethergoyf")
    assert (b["p"], b["t"]) == (2, 3) and len(P.exile) == 4 and len(P.gy) == 2 and not P.untapped


def test_the_escape_set_is_the_smallest_that_has_four_types():
    kinds = [("Instant",), ("Artifact", "Creature"), ("Artifact",), ("Creature",), ("Land",)]
    cards = [dict(types=t) for t in kinds]
    assert len(signatures.escape_set(cards, 4, lambda c: 0)) == 3
    assert signatures.escape_set(cards[:1] + cards[2:4], 4, lambda c: 0) is None


# ----------------------------------------------------------------------------------- Murktide Regent


def test_murktide_grows_for_each_instant_or_sorcery_that_leaves():
    g, P, Q = _game()
    dragon = _put(g, P, "Murktide Regent")
    P.gy = []
    for n in ("Opt", "Small Think", "Grizzly Bears", "Opt"):
        g.bury(P, _c(n))
    start = dragon["p"]
    P.gy = P.gy[1:]  # one Opt
    g.left_gy(P)
    assert dragon["p"] == start + 1
    g.left_gy(P)
    assert dragon["p"] == start + 1  # counted once
    P.gy = []
    g.left_gy(P)
    assert dragon["p"] == start + 3
    g.bury(Q, _c("Opt"))
    Q.gy = []
    g.left_gy(Q)
    assert dragon["p"] == start + 3  # their graveyard isn't ours


def test_a_murktide_delves_spells_first_and_is_a_3_3_card_when_it_dies():
    g, P, Q = _game()
    big = _put(g, P, "Murktide Regent")
    P.gy = []
    for n in ("Grizzly Bears", "Grizzly Bears", "Opt", "Opt", "Opt", "Island", "Island"):
        g.bury(P, _c(n))
    P.hand, P.untapped = [_c("Murktide Regent")], ["U", "U", "U"]
    P.untapped, ok = g.cast(P, P.hand[0], P.untapped, Q)
    new = _named(P, "Murktide Regent")[-1]
    assert ok and new is not big and new["p"] == 6 and big["p"] == 6  # three spells left: both count them
    g.kill(P, new)
    assert P.gy[-1]["p"] == 3


# ----------------------------------------------------------------------------------- The Soul Stone, The Theorist


def test_the_soul_stone_is_harnessed_and_brings_a_creature_back_each_upkeep():
    g, P, Q = _game()
    g.enter(P, _c("The Soul Stone"), Q)
    bear = _vanilla(g, P, 2, 2)[0]
    P.gy = [_c("Big Dragon")]
    P.untapped = ["B"] * 7
    g.harness(P, Q)
    assert P.harnessed is None  # {6}{B} and its own tap: eight mana's worth
    P.untapped = ["B"] * 8
    g.harness(P, Q)
    assert P.harnessed is not None and bear not in P.board and P.exile[-1]["face"] == "Grizzly Bears"
    g.harnessed_upkeep(P, Q)
    assert _named(P, "Big Dragon") and not P.gy
    P.rock_cards = []  # the Stone is gone, and so is its ability
    P.gy = [_c("Big Dragon")]
    g.harnessed_upkeep(P, Q)
    assert len(_named(P, "Big Dragon")) == 1


def test_the_theorists_last_ability_draws_three_then_grows_the_team():
    g, P, Q = _game()
    jace = _put(g, P, "The Theorist, Jace Beleren")
    team = _vanilla(g, P, 1, 1, 2)
    P.hand, jace["loyalty"] = [], 7
    g.walkers(P, Q)
    assert jace["loyalty"] == 1 and len(P.hand) == 3 and all(b["p"] == 4 for b in team)


# ----------------------------------------------------------------------------------- all of them together


LINES = ("ninjutsu", "frog_discards", "frog_flights", "voidwalker_plays")
USED = collections.Counter()


@pytest.mark.parametrize("seed", range(60))
def test_nothing_is_lost_when_all_nine_play(seed, monkeypatch):
    """Decks of the nine cards and what they feed on: the same cards are in the game after every turn, no creature is
    left with no toughness, and Kaito is a planeswalker outside combat."""
    rng = random.Random(seed)
    nine = [n for n, _a, _f in CARDS] * 2 + ["Kefka, Court Mage // Kefka, Ruler of Ruin", "Psychic Frog"] * 2
    names = nine + ["Opt", "Grizzly Bears", "Baleful Strix", "Counterspell", "Thoughtseize"]
    decks = [
        dict(cards=rng.choices(names, k=36) + rng.choices(["Island", "Swamp", "Mountain"], k=24), commander=None,
             ident="UBR") for _ in "ab"
    ]  # fmt: skip
    g = engine.Game(*decks, formats.profile("Modern"), seed, turns=14, realistic="both")
    turn, before = engine.Game.take_turn, []

    def take_turn(P, opp):
        turn(g, P, opp)
        now = base._where(g)
        before.append(now)
        assert now == before[0], (now - before[0], before[0] - now)
        for X in (g.us, g.op):
            assert not [b for b in X.board if b["card"]["creature"] and b["t"] <= 0]
            assert not [b for b in X.board if b.get("ninja")]
            assert len(X.hand) <= 7 or X is not P

    g.take_turn = take_turn
    g.run()
    for X in (g.us, g.op):
        USED.update({k: X.stats[k] for k in LINES})
    assert len(before) >= 2


def test_every_line_came_up_in_those_games():
    """Runs after the games above: a line that never happens in 60 of them is wired to nothing."""
    if sum(USED.values()):  # empty when this test is run on its own
        assert all(USED[k] for k in LINES), USED


def test_forge_reads_ninjutsu_as_something_this_module_plays():
    assert set(signatures.CARDS) == {n for n in signatures.CARDS if engine.staples.CARDS.get(n) is signatures.CARDS[n]}
    for play, worth in signatures.ATOMS.values():
        assert hasattr(engine.Game, play) and hasattr(engine.Game, worth)
    assert forgemod.Filter("Creature")


# --------------------------------------------------------------------------------------- losses the crash scan found


def test_a_creature_kept_alive_by_its_equipment_dies_when_that_leaves():
    g, P, Q = _game()
    cutter = _put(g, P, "Cori-Steel Cutter")
    bear = _vanilla(g, P, 2, 2)[0]
    g.attach(P, cutter, bear)
    bear["t"] = 1  # damaged down to what the Cutter gives it
    g.kill(P, cutter)
    assert not P.board and {c["face"] for c in P.gy} == {"Grizzly Bears", "Cori-Steel Cutter"}


def test_a_bestowed_phoenix_comes_back_when_its_creature_is_exiled_by_phelia():
    g, P, _Q = _game()
    bear = _vanilla(g, P, 2, 2)[0]
    phoenix = _c("Detective's Phoenix")
    bear["auras"] = [phoenix]
    g.let_go(P, bear)
    assert any(b["card"] is phoenix for b in P.board) and not bear.get("auras")


def test_a_creature_made_an_artifact_is_still_the_card_it_was():
    """Swift Reconfiguration on Slimefoot and Squee: a changed copy went to the graveyard while the card itself was
    counted in the command zone, two commanders from one."""
    g, P, Q = _game()
    bear = _vanilla(g, P, 2, 2)[0]
    printed = bear["card"]
    spell = dict(_c("Cori-Steel Cutter"), face="Placeholder Reconfiguration", removal=dict(kind="uncreature"))
    g.locked[id(spell)] = bear
    g.can_hit = lambda c, b, V: True
    g.apply_removal(Q, P, spell)
    assert not bear["card"]["creature"] and bear["card"]["orig"] is printed
    g.kill(P, bear)
    assert len(P.gy) == 1 and P.gy[0] is printed


def test_a_commander_raised_by_the_other_player_goes_home_when_it_dies():
    """Emperor of Bones raised their Slimefoot and Squee, and it died into our graveyard: they cast a second one from
    a command zone it had never reached."""
    g, P, Q = _game()
    theirs = _vanilla(g, Q, 3, 3)[0]
    card = theirs["card"]
    Q.board.remove(theirs)
    Q.cmd, Q.cmd_zone = card, False
    g.enter(P, card, Q)
    mine = P.board[-1]
    g.on_loan(P, Q, mine)
    g.kill(P, mine)
    assert Q.cmd_zone and not P.gy and not P.cmd_zone and not Q.gy


def test_the_emperor_cannot_keep_a_commander_it_exiles():
    g, P, Q = _game()
    theirs = _vanilla(g, Q, 5, 5)[0]
    card = theirs["card"]
    Q.board.remove(theirs)
    Q.cmd, Q.cmd_zone, Q.gy = card, False, [card]
    bones = _vanilla(g, P, 2, 2)[0]
    g.emperor(P, Q, bones)
    assert Q.cmd_zone and not Q.exile and not Q.gy and not bones.get("bones")
