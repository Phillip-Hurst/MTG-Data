"""
deck-sim, pinned to the checks the method passed before anyone read a number
from it (2026-12-18):

  - the generic land reader agrees with a hand-built manabase table
  - a goldfish's mulligan rate matches an exact hypergeometric count
  - the same seeds give the same numbers, whatever Python's hash seed is
  - a swap in the same library slot changes nothing but that card
  - an illegal deck stops the run instead of producing numbers

Card data comes from a small MTGJSON extract in tests/fixtures, so nothing here
touches the network.
"""

import gzip
import json
import os
from math import comb

import pytest

from mtg_data.sim import cardpool, engine, formats, opponents

HERE = os.path.dirname(os.path.abspath(__file__))
with open(os.path.join(HERE, "fixtures", "sim_atomic.json"), encoding="utf-8") as _fh:
    ATOMIC = json.load(_fh)
INDEX = cardpool.Index(ATOMIC)


@pytest.fixture(autouse=True)
def _db():
    engine.set_db(ATOMIC)
    engine._CACHE.clear()


# ---------------------------------------------------------------- formats


def test_format_profiles_and_aliases():
    dc = formats.profile("dc")
    assert dc["name"] == "Duel Commander" and dc["deck_size"] == 100 and dc["max_copies"] == 1
    assert dc["commander"] and dc["life"] == 20 and dc["legality"] == "duel"
    std = formats.profile("Standard")
    assert std["deck_size"] == 60 and std["max_copies"] == 4 and not std["commander"]
    assert formats.profile("Commander")["players"] == 4
    assert formats.profile("Old School") is None


# ---------------------------------------------------------------- decklists


def test_moxfield_export_puts_the_commander_after_a_blank_line():
    text = "1 Island\n1 Counterspell\n\n1 Kefka, Court Mage\n"
    p = cardpool.split_trailing_commander(cardpool.parse_decklist(text), INDEX)
    assert p["commander"] == ["Kefka, Court Mage"]
    assert "Kefka, Court Mage" not in p["main"]


def test_a_trailing_nonlegendary_card_is_not_taken_for_a_commander():
    p = cardpool.split_trailing_commander(cardpool.parse_decklist("1 Island\n\n1 Counterspell\n"), INDEX)
    assert p["commander"] == [] and p["main"]["Counterspell"] == 1


def test_arena_and_mtgo_exports_parse():
    text = "Deck\n4 Opt (ECL) 52\n20 Island\n\nSideboard\n2 Spell Pierce\n"
    p = cardpool.parse_decklist(text)
    assert p["main"] == {"Opt": 4, "Island": 20} and p["side"] == {"Spell Pierce": 2}


def test_illegal_decks_are_named_not_simulated():
    dc = formats.profile("Duel Commander")
    probs = cardpool.check_deck({"Island": 98, "Black Lotus": 1}, ["Kefka, Court Mage"], dc, INDEX)
    assert any("Black Lotus is Banned" in p for p in probs)
    std = formats.profile("Standard")
    probs = cardpool.check_deck({"Island": 50, "Counterspell": 5}, [], std, INDEX)
    assert any("5 copies of Counterspell" in p for p in probs)
    probs = cardpool.check_deck({"Island": 98, "Llanowar Elves": 1}, ["Kefka, Court Mage"], dc, INDEX)
    assert any("outside the commander's colour identity" in p for p in probs)


def test_basic_lands_have_no_copy_limit():
    std = formats.profile("Standard")
    assert not [p for p in cardpool.check_deck({"Island": 56, "Opt": 4}, [], std, INDEX) if "copies" in p]


# ---------------------------------------------------------------- tagging

HAND_TABLE = {  # from the Kefka manabase, checked by hand on 2026-12-18
    "Watery Grave": ("BU", "shock"),
    "Thundering Falls": ("RU", "tapped"),
    "Arena of Glory": ("R", "check"),
    "Mystic Sanctuary": ("U", "sanctuary"),
    "Underground Sea": ("BU", "untapped"),
    "Command Tower": ("BRU", "untapped"),
    "Great Hall of the Biblioplex": ("H", "untapped"),
}


def test_land_reader_matches_the_hand_table():
    for name, (cols, entry) in HAND_TABLE.items():
        info = engine.build_card(name, "UBR")["land"][0]
        assert (info["c"], info["e"]) == (cols, entry), name
    tarn = engine.build_card("Scalding Tarn", "UBR")["land"][0]
    assert set(tarn["fetch"]) == {"Island", "Mountain"}
    vista = engine.build_card("Prismatic Vista", "UBR")["land"][0]
    assert vista["basic_only"]
    aq = engine.build_card("Dimir Aqueduct", "UBR")["land"][0]
    assert aq["bounce"] and aq["n"] == 2
    path = engine.build_card("Clearwater Pathway // Murkwater Pathway", "UBR")["land"]
    assert {p["c"] for p in path} == {"U", "B"}


def test_counterspells_read_their_restrictions():
    assert engine.build_card("Spell Snare", "U")["counter"] == {"mv": 2}
    assert engine.build_card("Force Spike", "U")["counter"] == {"soft": 1}
    assert engine.build_card("Spell Pierce", "U")["counter"] == {"noncreature": True, "soft": 2}
    assert engine.build_card("Tale's End", "U")["counter"] == {"legendary": True}
    assert engine.build_card("Wash Away", "U")["counter"] == {"not_from_hand": True}


def test_wash_away_counters_a_commander_cast_from_the_command_zone():
    k = engine.build_card("Wash Away", "U")["counter"]
    kefka = engine.build_card("Kefka, Court Mage // Kefka, Ruler of Ruin", "UBR")
    caster = engine.Player("them", [], None, "UBR", None)
    assert engine.counter_legal(k, kefka, caster, True, [])
    assert not engine.counter_legal(k, kefka, caster, False, [])


def test_cost_reduction_counts_the_graveyard():
    crab = engine.build_card("Eddymurk Crab", "U")
    P = engine.Player("us", [], None, "U", None)
    P.gy = [engine.build_card("Opt", "U") for _ in range(4)]
    g, pips = engine.cost_of(P, crab)
    assert g == 1 and pips == ["U", "U"]


# ---------------------------------------------------------------- the engine

STD = formats.profile("Standard")
BEARS = {"cards": ["Forest"] * 24 + ["Grizzly Bears"] * 36, "commander": None, "ident": "G"}


def test_goldfish_mulligan_rate_matches_the_hypergeometric_count():
    """
    Independent of the engine: the keep rule is 2 to 5 lands with a cheap spell,
    and every non-land here costs 2, so the exact first-seven mulligan rate is
    1 - P(2 <= lands <= 5).
    """
    exact = 1 - sum(comb(24, k) * comb(36, 7 - k) for k in range(2, 6)) / comb(60, 7)
    n = 3000
    rows = [engine.play(BEARS, None, STD, s, turns=3) for s in range(n)]
    sim = sum(1 for r in rows if r["kept_us"] < 7) / n
    assert abs(sim - exact) < 0.025, (sim, exact)


def test_same_seeds_same_numbers():
    a = engine.summarise([engine.play(BEARS, None, STD, s, turns=4) for s in range(200)], False, goldfish=True)
    b = engine.summarise([engine.play(BEARS, None, STD, s, turns=4) for s in range(200)], False, goldfish=True)
    assert a == b


def test_same_slot_swap_changes_nothing_but_the_card():
    base = [engine.play(BEARS, None, STD, s, turns=4) for s in range(150)]
    same = dict(BEARS, cards=list(BEARS["cards"]))
    same["cards"][same["cards"].index("Grizzly Bears")] = "Grizzly Bears"
    again = [engine.play(same, None, STD, s, turns=4) for s in range(150)]
    assert base == again


def test_two_decks_play_to_the_last_turn_without_error():
    dc = formats.profile("Duel Commander")
    us = {
        "cards": ["Island"] * 40 + ["Opt"] * 59,
        "commander": "Kefka, Court Mage // Kefka, Ruler of Ruin",
        "ident": "UBR",
    }
    them = {"cards": ["Forest"] * 40 + ["Grizzly Bears"] * 59, "commander": "Tifa Lockhart", "ident": "G", "id": "t"}
    rows = [engine.play(us, them, dc, s, turns=10) for s in range(30)]
    assert all(r["result"] in ("win", "loss", "open") for r in rows)
    s = engine.summarise(rows, True)
    assert s["their commander resolved by T4 %"] > 50  # a 2-drop on 40 Forests


# ---------------------------------------------------------------- opponents


def _write(path, obj):
    with open(path, "w", encoding="utf-8") as fh:
        json.dump(obj, fh)


def test_pools_group_by_commander_and_report_what_they_skip(tmp_path):
    def deck(i, cmds, date="2026-12-10"):
        return {"url": f"u{i}", "deck": "x", "commanders": cmds, "mainboard": {"Forest": 40, "Grizzly Bears": 59}}

    events = [
        {
            "url": "e1",
            "date": "2026-12-10",
            "decks": [deck(i, ["Tifa Lockhart"]) for i in range(4)]
            + [deck(9, ["Tifa Lockhart", "Grizzly Bears"]), deck(10, [])],
        },
        {"url": "e0", "date": "2026-11-01", "decks": [deck(20, ["Tifa Lockhart"])]},
    ]
    _write(tmp_path / "mtgo_duel_commander_5-0_latest.json", events)
    pools, rep = opponents.load_pools(
        formats.profile("Duel Commander"), str(tmp_path), INDEX, since="2026-11-30", top=10, min_lists=3
    )
    assert list(pools) == ["Tifa Lockhart"] and pools["Tifa Lockhart"]["count"] == 4
    assert rep["skipped"]["before the era"] == 1
    assert sum(v for k, v in rep["skipped"].items() if "commander" in k) == 2


def test_pools_below_the_floor_are_left_out(tmp_path):
    _write(
        tmp_path / "mtgo_standard_latest.json",
        [
            {
                "url": "e",
                "date": "2026-12-10",
                "decks": [{"url": "u1", "deck": "Bears", "mainboard": {"Forest": 24, "Grizzly Bears": 36}}],
            }
        ],
    )
    pools, rep = opponents.load_pools(STD, str(tmp_path), INDEX, top=10, min_lists=3)
    assert pools == {} and rep["lists_read"] == 1


# ---------------------------------------------------------------- the command


def test_an_illegal_deck_exits_2_and_writes_nothing(tmp_path, monkeypatch, capsys):
    with gzip.open(tmp_path / cardpool.CACHE_NAME, "wt", encoding="utf-8") as fh:
        json.dump({"data": ATOMIC}, fh)
    deck = tmp_path / "deck.txt"
    deck.write_text("1 Black Lotus\n98 Island\n\n1 Kefka, Court Mage\n", encoding="utf-8")
    monkeypatch.setenv("MTG_DATA_DIR", str(tmp_path))
    monkeypatch.setenv("MTG_OUTPUT_DIR", str(tmp_path / "out"))
    from mtg_data.sim import deck_sim

    rc = deck_sim.main(["--format", "Duel Commander", "--deck", str(deck), "--goldfish", "--games", "5"])
    assert rc == 2
    assert "Black Lotus is Banned" in capsys.readouterr().err
    assert not (tmp_path / "out").exists()


def test_a_legal_goldfish_runs_and_writes_its_report(tmp_path, monkeypatch):
    with gzip.open(tmp_path / cardpool.CACHE_NAME, "wt", encoding="utf-8") as fh:
        json.dump({"data": ATOMIC}, fh)
    deck = tmp_path / "opt.txt"
    deck.write_text("56 Island\n4 Opt\n", encoding="utf-8")
    monkeypatch.setenv("MTG_DATA_DIR", str(tmp_path))
    monkeypatch.setenv("MTG_OUTPUT_DIR", str(tmp_path / "out"))
    from mtg_data.sim import deck_sim

    assert deck_sim.main(["--format", "Standard", "--deck", str(deck), "--goldfish", "--games", "50"]) == 0
    written = os.listdir(tmp_path / "out")
    assert any(n.endswith(".md") for n in written) and any(n.endswith(".json") for n in written)


def test_multiplayer_formats_say_so(tmp_path):
    from mtg_data.sim import deck_sim

    assert deck_sim.main(["--format", "Commander", "--deck", str(tmp_path / "none.txt")]) == 1


# ---------------------------------------------------------------- flash and graveyard cards (2.2.1)


def _player(name, hand=(), gy=(), lib=()):
    P = engine.Player(name, [engine.card_for(n, "UBR") for n in lib], None, "UBR", None)
    P.hand = [engine.card_for(n, "UBR") for n in hand]
    P.gy = [engine.card_for(n, "UBR") for n in gy]
    return P


def test_faerie_mastermind_draws_on_their_second_card_each_turn():
    us = _player("us", lib=["Island"] * 5)
    them = _player("them", lib=["Island"] * 5)
    us.board.append({"card": engine.card_for("Faerie Mastermind", "U"), "p": 2, "t": 1, "token": False, "cmd": False})
    them.draw(1, us)
    assert len(us.hand) == 0  # first card: nothing
    them.draw(1, us)
    assert len(us.hand) == 1  # second card: Mastermind draws
    them.draw(1, us)
    assert len(us.hand) == 1  # only once per turn


def test_flashback_recasts_a_counterspell_from_the_graveyard():
    g = engine.Game({"cards": ["Island"] * 60, "commander": None, "ident": "UR"}, None, formats.profile("Standard"), 0)
    D = g.us
    D.hand = [engine.card_for("Flashback", "UR")]
    D.gy = [engine.card_for("Counterspell", "UR")]
    D.untapped = ["U", "U", "R"]
    C = g.op
    k = g.try_counter(D, C, engine.card_for("Grizzly Bears", "G"), False, 5)
    assert k is not None and k["face"] == "Counterspell"
    assert any(x["face"] == "Flashback" for x in D.gy) and any(x["face"] == "Counterspell" for x in D.exile)
    assert D.untapped == []


def test_dark_matter_manipulator_mills_three_on_entry():
    g = engine.Game({"cards": ["Island"] * 60, "commander": None, "ident": "B"}, None, formats.profile("Standard"), 0)
    g.us.lib = [engine.card_for("Island", "B") for _ in range(10)]
    g.enter(g.us, engine.card_for("Dark Matter Manipulator", "B"), g.op)
    assert len(g.us.gy) == 3


def test_overlord_impends_for_two_and_returns_a_creature():
    g = engine.Game({"cards": ["Swamp"] * 60, "commander": None, "ident": "B"}, None, formats.profile("Standard"), 0)
    P = g.us
    P.turn = 2
    P.lib = [engine.card_for("Grizzly Bears", "B")] + [engine.card_for("Swamp", "B") for _ in range(10)]
    ov = engine.card_for("Overlord of the Balemurk", "B")
    P.hand = [ov]
    r = engine.castable(P, ov, ["B", "B"])
    assert r and r[2] == "impending"
    g.cast(P, ov, ["B", "B"], g.op)
    perm = next(b for b in P.board if b["card"]["face"] == "Overlord of the Balemurk")
    assert not perm["card"]["creature"] and perm["card"]["time"] == 5
    assert any(x["face"] == "Grizzly Bears" for x in P.hand)  # milled, then returned
    for _ in range(4):
        g.take_turn(P, g.op)  # a time counter comes off at each of our end steps
    perm = next(b for b in P.board if b["card"]["face"] == "Overlord of the Balemurk")
    assert not perm["card"]["creature"] and perm["card"]["time"] == 1
    g.take_turn(P, g.op)
    perm = next(b for b in P.board if b["card"]["face"] == "Overlord of the Balemurk")
    assert perm["card"]["creature"] and (perm["p"], perm["t"]) == (5, 5)


def test_doctor_doom_unrivaled_draws_when_it_did_not_attack():
    g = engine.Game({"cards": ["Swamp"] * 60, "commander": None, "ident": "B"}, None, formats.profile("Standard"), 0)
    P = g.us
    P.lib = [engine.card_for("Swamp", "B") for _ in range(5)]
    P.turn = 3
    P.board.append(
        {
            "card": engine.card_for("Doctor Doom, Unrivaled", "B"),
            "p": 4,
            "t": 4,
            "sick": False,
            "token": False,
            "cmd": False,
            "kw": set(),
        }
    )
    life = P.life
    g.flash_window(P, g.op)
    assert len(P.hand) == 1 and P.life == life - 1
    P.board[-1]["attacked_turn"] = 3
    g.flash_window(P, g.op)
    assert len(P.hand) == 1  # tapped from attacking: no draw


# ---------------------------------------------------------------- 2.4.0: Deadpool, Phoenix, Norman


def _game(ident="UBR"):
    return engine.Game(
        {"cards": ["Island"] * 60, "commander": None, "ident": ident}, None, formats.profile("Standard"), 0
    )


def test_deadpool_takes_the_opponents_best_creatures_text():
    g = _game()
    them = g.op
    g.enter(them, engine.card_for("Baleful Strix", "UB"), g.us)  # flying, deathtouch
    strix = them.board[-1]
    g.us.turn = 4
    g.enter(g.us, engine.card_for("Deadpool, Trading Card", "BR"), them)
    dp = g.us.board[-1]
    assert dp["card"]["face"] == "Baleful Strix" and {"Flying", "Deathtouch"} <= dp["kw"]
    assert (dp["p"], dp["t"]) == (5, 3)
    assert strix["card"]["face"] == "Deadpool, Trading Card" and not strix["kw"]
    life = them.life
    g.take_turn(them, g.us)
    assert them.life <= life - 3  # their swapped creature drains them
    g.kill(g.us, dp)
    assert g.us.gy[-1]["face"] == "Deadpool, Trading Card"  # the printed card goes to the graveyard


def test_deadpool_with_no_target_keeps_its_own_text():
    g = _game()
    g.enter(g.us, engine.card_for("Deadpool, Trading Card", "BR"), g.op)
    assert g.us.board[-1]["card"]["face"] == "Deadpool, Trading Card"


def test_detectives_phoenix_bestows_from_the_graveyard():
    g = _game()
    P = g.us
    g.enter(P, engine.card_for("Psychic Frog", "UB"), g.op)
    frog = P.board[-1]
    P.gy = [
        engine.card_for("Detective's Phoenix", "R"),
        engine.card_for("Counterspell", "U"),
        engine.card_for("Eddymurk Crab", "U"),
    ]  # 2 + 7 mana value of evidence
    P.untapped = ["R"]
    g.bestow(P, g.op)
    assert (frog["p"], frog["t"]) == (3, 4) and {"Flying", "Haste"} <= frog["kw"]
    assert not any(x["face"] == "Detective's Phoenix" for x in P.gy)
    g.kill(P, frog)
    assert any(b["card"]["face"] == "Detective's Phoenix" for b in P.board)  # becomes a creature


def test_norman_transforms_into_green_goblin():
    g = _game()
    P = g.us
    g.enter(P, engine.card_for("Norman Osborn // Green Goblin", "UBR"), g.op, cmd=True)
    P.untapped = ["U", "B", "R", "U"]
    g.transform(P, g.op)
    b = P.board[-1]
    assert b["card"]["face"] == "Green Goblin" and {"Flying", "Menace"} <= b["kw"] and P.untapped == []


def test_tarfire_gives_kefka_two_card_types():
    assert set(engine.build_card("Tarfire", "R")["types"]) == {"Kindred", "Instant"}


def test_creatures_wait_while_their_deadpool_is_in_the_command_zone():
    dc = formats.profile("Duel Commander")
    us = {"cards": ["Island"] * 99, "commander": "Kefka, Court Mage // Kefka, Ruler of Ruin", "ident": "UBR"}
    them = {"cards": ["Swamp"] * 99, "commander": "Deadpool, Trading Card", "ident": "BR", "id": "t"}
    g = engine.Game(us, them, dc, 0, adapt=True)
    assert g.deadpool_waiting(g.us)
    assert g.exposed(g.us, engine.card_for("Eddymurk Crab", "UBR"))  # 7-drop: wait
    assert not g.exposed(g.us, engine.card_for("Psychic Frog", "UBR"))  # 2-drop: fine
    kefka = g.us.cmd
    g.us.hand = [engine.card_for("Wash Away", "UBR")]
    assert g.can_still_counter_deadpool(g.us, kefka, ["U", "B", "R", "U", "B", "U"])  # Wash Away left up
    assert not g.can_still_counter_deadpool(g.us, kefka, ["U", "B", "R", "U", "B"])
    g.op.cmd_zone = False
    assert not g.deadpool_waiting(g.us)
    g2 = engine.Game(us, them, dc, 0)
    assert not g2.deadpool_waiting(g2.us)


# ---------------------------------------------------------------- 2.5.0: Deadpool threat assessment


def test_deadpool_takes_a_goyfs_size_and_leaves_it_a_0_1():
    g = _game()
    them = g.op
    g.us.gy = [engine.card_for(n, "UB") for n in ("Island", "Counterspell", "Psychic Frog", "Opt")]  # 3 types
    g.enter(g.us, engine.card_for("Barrowgoyf", "B"), them)
    goyf = g.us.board[-1]
    g.enter(them, engine.card_for("Deadpool, Trading Card", "BR"), g.us)
    dp = them.board[-1]
    assert dp["card"]["face"] == "Barrowgoyf" and (dp["p"], dp["t"]) == (3, 4)
    assert (goyf["p"], goyf["t"]) == (0, 1) and engine.swapped_victim(goyf)
    assert engine.powerful_thief(dp)


def test_removal_goes_at_a_powerful_thief_and_never_at_our_own_victim():
    g = _game()
    them = g.op
    g.enter(g.us, engine.card_for("Barrowgoyf", "B"), them)
    g.enter(them, engine.card_for("Grizzly Bears", "G"), g.us)
    g.enter(them, engine.card_for("Deadpool, Trading Card", "BR"), g.us)
    dp = them.board[-1]
    bolt = engine.card_for("Lightning Bolt", "R")
    assert g.removal_target(g.us, them, bolt) is dp  # it stole the goyf: kill it first
    assert g.removal_target(them, g.us, bolt) is None or not engine.swapped_victim(g.removal_target(them, g.us, bolt))


def test_a_plain_thief_is_not_prioritised():
    g = _game()
    them = g.op
    g.enter(g.us, engine.card_for("Grizzly Bears", "G"), them)
    g.enter(them, engine.card_for("Deadpool, Trading Card", "BR"), g.us)
    assert not engine.powerful_thief(them.board[-1])


# ---------------------------------------------------------------- 2.6.0: the turn planner (policy "plan")


def _land(colours):
    return dict(info={"c": colours, "t": ()}, ready=0, name="Placeholder land", card=None)


def _position(opp_cmd_in_zone=True, opp_hand=("Grizzly Bears",), hold_weight=1.0):
    """Us on 5+ mana with a Kefka shell; them on Deadpool with 3 lands."""
    dc = formats.profile("Duel Commander")
    us = {"cards": ["Island"] * 99, "commander": "Kefka, Court Mage // Kefka, Ruler of Ruin", "ident": "UBR"}
    them = {"cards": ["Swamp"] * 99, "commander": "Deadpool, Trading Card", "ident": "BR", "id": "t"}
    g = engine.Game(us, them, dc, 0, policy="plan", hold_weight=hold_weight)
    P, Q = g.us, g.op
    P.turn = Q.turn = 4
    P.cmd_zone = False  # Kefka is out of the picture: the test is about the 3-drop
    Q.lands = [_land("BR") for _ in range(3)]
    Q.hand = [engine.card_for(n, "BR") for n in opp_hand]
    Q.lib = [engine.card_for("Grizzly Bears", "BR") for _ in range(30)]
    Q.cmd_zone = opp_cmd_in_zone
    return g, P, Q


def _main_phase(g, P, srcs):
    """The take_turn cast loop for the planner, without the draw, land and combat around it."""
    cast = []
    for _ in range(8):
        opts = [c for c in g.proactive(P) if engine.castable(P, c, srcs, from_cmd=(c is P.cmd))]
        if not opts:
            break
        c = g.plan_turn(P, opts, srcs)
        if c is None:
            break
        srcs, ok = g.cast(P, c, srcs, g.op, from_cmd=(c is P.cmd))
        if not ok:
            break
        cast.append(c["face"])
    return cast, srcs


def test_plan_keeps_wash_away_up_for_a_castable_deadpool():
    g, P, Q = _position()
    P.hand = [engine.card_for(n, "UBR") for n in ("Barrowgoyf", "Psychic Frog", "Wash Away")]
    cast, left = _main_phase(g, P, ["U", "B", "R", "U", "B"])
    assert cast == ["Barrowgoyf"]  # the Frog waits
    wash = next(c for c in P.hand if c["face"] == "Wash Away")
    assert engine.castable(P, wash, left, opp_turn=True)
    assert g.last_hold["us"] == "Wash Away"


def test_plan_taps_out_when_nothing_it_holds_can_hit():
    g, P, Q = _position(opp_cmd_in_zone=False, opp_hand=())  # Deadpool is already out, their hand is empty
    P.hand = [engine.card_for(n, "UBR") for n in ("Barrowgoyf", "Psychic Frog", "Wash Away")]
    cast, _ = _main_phase(g, P, ["U", "B", "R", "U", "B"])
    assert sorted(cast) == ["Barrowgoyf", "Psychic Frog"]


def test_plan_reserves_three_for_the_deadpool_sacrifice():
    g, P, Q = _position(opp_cmd_in_zone=False, opp_hand=())
    g.enter(P, engine.card_for("Grizzly Bears", "UBR"), Q)
    g.enter(Q, engine.card_for("Deadpool, Trading Card", "BR"), P)  # our Bears now carries Deadpool's text
    assert engine.swapped_victim(P.board[0])
    P.hand = [engine.card_for(n, "UBR") for n in ("Barrowgoyf", "Psychic Frog")]
    cast, left = _main_phase(g, P, ["U", "B", "R", "U", "B", "R"])
    assert cast == ["Barrowgoyf"] and len(left) == 3
    assert g.last_hold["us"] == "Deadpool sacrifice"


def test_plan_with_no_hold_weight_plays_exactly_like_greedy():
    dc = formats.profile("Duel Commander")
    names = ["Counterspell", "Wash Away", "Spell Snare", "Psychic Frog", "Barrowgoyf", "Lightning Bolt", "Opt"]
    us = {
        "cards": [n for n in names for _ in range(5)] + ["Island"] * 34 + ["Swamp"] * 15 + ["Mountain"] * 15,
        "commander": "Kefka, Court Mage // Kefka, Ruler of Ruin",
        "ident": "UBR",
    }
    them = {
        "cards": ["Grizzly Bears"] * 30 + ["Tifa Lockhart"] * 10 + ["Forest"] * 59,
        "commander": "Deadpool, Trading Card",
        "ident": "BRG",
        "id": "t",
    }
    for seed in range(25):
        a = engine.play(us, them, dc, seed, policy="greedy")
        b = engine.play(us, them, dc, seed, policy="plan", hold_weight=0)
        assert a == b, seed
    # and with weight on, the planner changes something somewhere, the same way every time
    c = [engine.play(us, them, dc, s, policy="plan") for s in range(25)]
    assert c == [engine.play(us, them, dc, s, policy="plan") for s in range(25)]
    assert c != [engine.play(us, them, dc, s, policy="greedy") for s in range(25)]


def test_plan_deploys_a_blocker_when_holding_would_get_us_killed():
    for plan_life, expect in ((False, []), (True, ["Baleful Strix"])):
        g, P, Q = _position()
        g.plan_life = plan_life
        P.life = 4
        for _ in range(2):
            g.enter(Q, engine.card_for("Grizzly Bears", "BR"), P, sick=False)
        assert g.incoming(P) == 4
        P.hand = [engine.card_for(n, "UBR") for n in ("Baleful Strix", "Wash Away")]
        cast, _ = _main_phase(g, P, ["U", "B"])
        assert cast == expect, plan_life
    strix = engine.card_for("Baleful Strix", "UBR")
    assert g.incoming(P) == 0 and g.incoming(P, extra=(strix,)) == 0  # Strix on the board trades with a Bears


# ---------------------------------------------------------------- 2.7.0: the stack


def _duel():
    g = _game("WUBRG")
    g.active = g.us
    return g, g.us, g.op


def _cards(*names):
    return [engine.card_for(n, "WUBRG") for n in names]


def test_tagger_reads_protection_and_narrow_counters():
    veil, surge, slip = _cards("Veil of Summer", "Surge of Salvation", "Slip Out the Back")
    assert veil["protect"] == {"uncounterable": True, "hexfrom": ("U", "B"), "draw_if_ub": True}
    assert surge["protect"] == {"hexproof_all": True, "prevent_br": True}
    assert slip["protect"] == {"phase_one": True}
    rebuff, consign, sense, tithe = _cards("Rebuff the Wicked", "Consign to Memory", "Spider-Sense", "Mana Tithe")
    assert rebuff["counter"].get("targets_mine") and consign["counter"].get("colorless")
    assert sense["counter"]["types"] == ("Instant", "Sorcery") and tithe["counter"] == {"soft": 1}
    goodbye, decay = _cards("Long Goodbye", "Abrupt Decay")
    assert goodbye["uncounterable"] and goodbye["removal"]["mvmax"] == 3 and decay["uncounterable"]
    assert not engine.counter_legal(consign["counter"], _cards("Grizzly Bears")[0], None, False, [])


def test_a_counter_war_lets_our_commander_resolve():
    g, P, Q = _duel()
    Q.hand, Q.untapped = _cards("Counterspell"), ["U", "U"]
    P.hand, P.untapped = _cards("Counterspell"), ["U", "U"]
    kefka = engine.card_for("Kefka, Court Mage // Kefka, Ruler of Ruin", "UBR")
    assert g.fight(P, kefka, from_cmd=True, value=10) is None  # theirs countered by ours
    assert g.m["stack_fights"] == 1 and g.m["stack_depth_max"] == 3
    assert not P.hand and not Q.hand and P.untapped == [] and Q.untapped == []
    g2, P2, Q2 = _duel()
    Q2.hand, Q2.untapped = _cards("Counterspell"), ["U", "U"]
    P2.untapped = []
    assert g2.fight(P2, kefka, from_cmd=True, value=10)["face"] == "Counterspell"  # one layer deep: countered


def test_veil_of_summer_makes_black_removal_fizzle_and_stops_counters():
    g, P, Q = _duel()
    g.enter(Q, engine.card_for("Barrowgoyf", "B"), P)
    goyf = Q.board[-1]
    Q.hand, Q.untapped = _cards("Veil of Summer"), ["G"]
    Q.lib = _cards("Island", "Island")
    term = engine.card_for("Terminate", "BR")
    assert g.fight(P, term, value=6, target=goyf) is None
    assert not g.apply_removal(P, Q, term) and goyf in Q.board  # hexproof from black: fizzles
    assert len(Q.hand) == 1  # Veil drew: we cast a black spell this turn
    g2, P2, Q2 = _duel()
    Q2.hand, Q2.untapped = _cards("Veil of Summer"), ["G"]
    P2.hand, P2.untapped = _cards("Counterspell"), ["U", "U"]
    frog = engine.card_for("Psychic Frog", "UB")
    g2.active = Q2
    assert g2.fight(Q2, frog, value=6) is None  # Veil in response to Counterspell: the Frog resolves
    assert any(x["face"] == "Counterspell" for x in P2.gy)


def test_surge_of_salvation_stops_a_bolt_and_a_red_sweeper():
    g, P, Q = _duel()
    g.enter(Q, engine.card_for("Grizzly Bears", "G"), P)
    bears = Q.board[-1]
    Q.hand, Q.untapped = _cards("Surge of Salvation"), ["W"]
    bolt = engine.card_for("Lightning Bolt", "R")
    assert g.fight(P, bolt, value=6, target=bears) is None
    assert not g.apply_removal(P, Q, bolt) and bears in Q.board
    g2, P2, Q2 = _duel()
    for _ in range(2):
        g2.enter(Q2, engine.card_for("Grizzly Bears", "G"), P2)
    Q2.hand, Q2.untapped = _cards("Surge of Salvation"), ["W"]
    P2.hand = _cards("Fire Magic")
    P2.untapped = ["R", "R", "R"]
    g2.try_sweeper(P2, Q2, P2.untapped)
    assert len(Q2.board) == 2  # damage from a red source prevented


def test_rebuff_only_answers_spells_that_target_its_controllers_permanents():
    g, P, Q = _duel()
    g.enter(Q, engine.card_for("Barrowgoyf", "B"), P)
    Q.hand, Q.untapped = _cards("Rebuff the Wicked"), ["W"]
    assert g.fight(P, engine.card_for("Psychic Frog", "UB"), value=6) is None  # nothing of theirs targeted
    assert g.fight(P, engine.card_for("Terminate", "BR"), value=6, target=Q.board[-1])["face"] == "Rebuff the Wicked"


def test_uncounterable_removal_and_soft_counters_paid_at_resolution():
    g, P, Q = _duel()
    g.enter(Q, engine.card_for("Grizzly Bears", "G"), P)
    P.hand, P.untapped = _cards("Counterspell"), ["U", "U"]
    g.active = Q
    assert g.fight(Q, engine.card_for("Long Goodbye", "B"), value=6, target=None) is None
    assert len(P.hand) == 1  # nothing to fight over: Long Goodbye can't be countered
    g2, P2, Q2 = _duel()
    Q2.hand, Q2.untapped = _cards("Force Spike"), ["U"]
    P2.untapped = []
    assert g2.fight(P2, engine.card_for("Psychic Frog", "UB"), value=6)["face"] == "Force Spike"
    g3, P3, Q3 = _duel()
    Q3.hand, Q3.untapped = _cards("Force Spike"), ["U"]
    P3.untapped = ["C"]
    assert g3.fight(P3, engine.card_for("Psychic Frog", "UB"), value=6) is None  # they'd see us pay: no Spike
    assert Q3.hand


def test_phasing_out_saves_a_creature_and_it_comes_back_next_turn():
    g, P, Q = _duel()
    g.enter(Q, engine.card_for("Barrowgoyf", "B"), P)
    goyf = Q.board[-1]
    Q.hand, Q.untapped = _cards("Slip Out the Back"), ["U"]
    term = engine.card_for("Terminate", "BR")
    assert g.fight(P, term, value=6, target=goyf) is None
    assert not g.apply_removal(P, Q, term) and g.phased(Q, goyf)
    Q.turn += 1
    assert not g.phased(Q, goyf)


def test_one_layer_mode_keeps_the_old_response_window():
    g = engine.Game(
        {"cards": ["Island"] * 60, "commander": None, "ident": "WUBRG"},
        None,
        formats.profile("Standard"),
        0,
        stack=False,
    )
    P, Q = g.us, g.op
    Q.hand, Q.untapped = _cards("Counterspell"), ["U", "U"]
    P.hand, P.untapped = _cards("Counterspell"), ["U", "U"]
    assert g.fight(P, engine.card_for("Psychic Frog", "UB"), value=6)["face"] == "Counterspell"
    assert len(P.hand) == 1  # no counter-back in one-layer mode


def test_nobody_answers_a_stack_already_going_their_way():
    g, P, Q = _duel()
    Q.hand, Q.untapped = _cards("Counterspell", "Counterspell"), ["U"] * 6
    P.untapped = []
    g.fight(P, engine.card_for("Psychic Frog", "UB"), value=6)
    assert len(Q.hand) == 1  # one Counterspell does it; the second stays in hand


def test_protection_waits_for_the_ability_not_the_planeswalker_spell():
    g, P, Q = _duel()
    g.enter(Q, engine.card_for("Barrowgoyf", "B"), P)
    Q.hand, Q.untapped = _cards("Slip Out the Back"), ["U"]
    P.hand = _cards("Liliana of the Veil")
    lili = P.hand[0]
    assert lili.get("removal", {}).get("kind") == "edict"  # her -2, read as removal
    g.cast(P, lili, ["B", "B", "B"], Q)
    assert Q.hand and not g.locked  # nothing to protect from yet


# -------------------------------------------------------- 2.7.1: Hexing Squelcher, Chaos Defiler, The Wondrous Wasp


def test_squelcher_stops_counters_on_its_controllers_spells():
    g = _game()
    squelcher = engine.card_for("Hexing Squelcher", "R")
    assert squelcher["uncounterable"] and squelcher["unc_static"]
    cs = engine.card_for("Counterspell", "U")["counter"]
    frog = engine.card_for("Psychic Frog", "UB")
    assert engine.counter_legal(cs, frog, g.us, False, [])
    assert not engine.counter_legal(cs, squelcher, g.us, False, [])  # "This spell can't be countered"
    g.enter(g.us, squelcher, g.op)
    assert not engine.counter_legal(cs, frog, g.us, False, [])  # "Spells you control can't be countered"
    assert engine.counter_legal(cs, frog, g.op, False, [])  # only its controller's spells


def test_squelchers_ward_makes_removal_cost_two_life():
    g = _game()
    g.enter(g.op, engine.card_for("Hexing Squelcher", "R"), g.us)
    g.enter(g.op, engine.card_for("Psychic Frog", "UB"), g.us)
    frog = g.op.board[-1]
    assert engine.ward_life(g.op, frog) == 2 and engine.ward_life(g.op, g.op.board[0]) == 2
    life = g.us.life
    g.us.life = g.us.floor + 2  # can't pay without dropping to the floor: no target
    assert g.removal_target(g.us, g.op, engine.card_for("Lightning Bolt", "R")) is None
    g.us.life = life
    assert g.apply_removal(g.us, g.op, engine.card_for("Lightning Bolt", "R"))
    assert g.us.life == life - 2


def test_chaos_defiler_destroys_on_entering_and_on_dying():
    g = _game()
    them = g.op
    g.enter(them, engine.card_for("Grizzly Bears", "G"), g.us)
    g.enter(them, engine.card_for("Baleful Strix", "UB"), g.us)
    ranked = max(them.board, key=lambda b: engine.threat_value(b["card"]))["card"]["face"]
    g.enter(g.us, engine.card_for("Chaos Defiler", "BR"), them)
    assert len(them.board) == 1 and them.board[0]["card"]["face"] != ranked  # its best creature went
    defiler = g.us.board[-1]
    g.kill(g.us, defiler)
    assert them.board == []


def test_chaos_defiler_bounced_does_not_trigger():
    g = _game()
    g.enter(g.op, engine.card_for("Grizzly Bears", "G"), g.us)
    g.enter(g.op, engine.card_for("Baleful Strix", "UB"), g.us)
    g.enter(g.us, engine.card_for("Chaos Defiler", "BR"), g.op)
    g.kill(g.us, g.us.board[-1], bounce=True)
    assert len(g.op.board) == 1


def test_wondrous_wasp_blanks_a_creature_until_it_leaves():
    g = _game()
    them = g.op
    g.enter(them, engine.card_for("Baleful Strix", "UB"), g.us)
    strix = them.board[-1]
    g.enter(g.us, engine.card_for("The Wondrous Wasp", "U"), them)
    wasp = g.us.board[-1]
    assert strix["tapped"] and not strix["kw"] and strix["card"]["face"] != "Baleful Strix"
    g.take_turn(them, g.us)
    assert not strix.get("tapped") and not strix["kw"]  # untaps, stays blank
    g.kill(g.us, wasp)
    assert strix["card"]["face"] == "Baleful Strix" and {"Flying", "Deathtouch"} <= strix["kw"]


def test_wasp_turns_off_a_deadpool_thief_and_squelchers_static():
    g = _game()
    them = g.op
    g.enter(g.us, engine.card_for("Barrowgoyf", "B"), them)
    g.enter(them, engine.card_for("Deadpool, Trading Card", "BR"), g.us)
    dp = them.board[-1]
    assert engine.powerful_thief(dp)
    g.enter(g.us, engine.card_for("The Wondrous Wasp", "U"), them)
    assert not engine.powerful_thief(dp) and not dp["kw"]
    g.kill(them, dp)
    assert them.cmd_zone or them.gy[-1]["face"] == "Deadpool, Trading Card"  # the printed card leaves

    g2 = _game()
    g2.enter(g2.op, engine.card_for("Hexing Squelcher", "R"), g2.us)
    assert engine.static_uncounterable(g2.op)
    g2.enter(g2.us, engine.card_for("The Wondrous Wasp", "U"), g2.op)
    assert not engine.static_uncounterable(g2.op)


# -------------------------------------------------------- 2.7.1: discard restrictions (Duress, Inquisition, Dreams)


def _hand(g, P, *names):
    P.hand = [engine.card_for(n, "UBRG") for n in names]
    return P.hand


def test_discard_tagger_reads_each_restriction():
    seize = engine.card_for("Thoughtseize", "B")
    assert seize["discard"] == "choose" and seize.get("discard_filter") is None
    assert engine.card_for("Duress", "B")["discard_filter"] == "noncreature"
    assert engine.card_for("Inquisition of Kozilek", "B")["discard_filter"] == "mv3"
    dreams = engine.card_for("Dreams of Steel and Oil", "B")
    assert (dreams["discard_filter"], dreams["discard_exile"], dreams["gy_exile"]) == ("ac", True, "ac")


def test_discard_text_parser_without_the_override_table():
    for name, flt in (("Duress", "noncreature"), ("Inquisition of Kozilek", "mv3"), ("Dreams of Steel and Oil", "ac")):
        saved = engine.OVR.pop(name)
        engine._CACHE.clear()
        try:
            c = engine.card_for(name, "B")
            assert c["discard"] == "choose" and c["discard_filter"] == flt, name
        finally:
            engine.OVR[name] = saved
            engine._CACHE.clear()


def test_duress_takes_a_noncreature_artifact_and_whiffs_on_creatures():
    g = _game()
    _hand(g, g.op, "Eddymurk Crab", "Sol Ring", "Island")
    g.resolve(g.us, engine.card_for("Duress", "B"), g.op)
    assert [c["face"] for c in g.op.gy] == ["Sol Ring"]
    _hand(g, g.op, "Eddymurk Crab", "Psychic Frog", "Island")
    g.resolve(g.us, engine.card_for("Duress", "B"), g.op)
    assert len(g.op.hand) == 3 and g.op.stats["discard_whiffs"] == 1


def test_inquisition_only_takes_mana_value_three_or_less():
    g = _game()
    _hand(g, g.op, "Eddymurk Crab", "Overlord of the Balemurk", "Counterspell")
    g.resolve(g.us, engine.card_for("Inquisition of Kozilek", "B"), g.op)
    assert [c["face"] for c in g.op.gy] == ["Counterspell"]
    _hand(g, g.op, "Eddymurk Crab", "Overlord of the Balemurk", "Island")
    g.resolve(g.us, engine.card_for("Inquisition of Kozilek", "B"), g.op)
    assert len(g.op.hand) == 3 and g.op.stats["discard_whiffs"] == 1


def test_dreams_exiles_an_artifact_or_creature_from_hand_and_graveyard():
    g = _game()
    _hand(g, g.op, "Counterspell", "Sol Ring", "Lightning Bolt")
    g.op.gy = [engine.card_for("Baleful Strix", "UB"), engine.card_for("Opt", "U")]
    g.resolve(g.us, engine.card_for("Dreams of Steel and Oil", "B"), g.op)
    assert [c["face"] for c in g.op.exile] == ["Sol Ring", "Baleful Strix"]
    assert [c["face"] for c in g.op.gy] == ["Opt"]  # Dreams exiles; nothing it takes reaches the graveyard
    assert [c["face"] for c in g.op.hand] == ["Counterspell", "Lightning Bolt"]


def test_dreams_still_exiles_from_the_graveyard_when_the_hand_whiffs():
    g = _game()
    _hand(g, g.op, "Counterspell", "Island")
    g.op.gy = [engine.card_for("Psychic Frog", "UB")]
    g.resolve(g.us, engine.card_for("Dreams of Steel and Oil", "B"), g.op)
    assert g.op.stats["discard_whiffs"] == 1 and len(g.op.hand) == 2
    assert [c["face"] for c in g.op.exile] == ["Psychic Frog"] and not g.op.gy


def test_thoughtseize_is_unrestricted():
    g = _game()
    _hand(g, g.op, "Eddymurk Crab", "Island")
    g.resolve(g.us, engine.card_for("Thoughtseize", "B"), g.op)
    assert [c["face"] for c in g.op.gy] == ["Eddymurk Crab"]


# ------------------------------------------- 2.7.2: card names, sweepers, Brainstorm, Flow State, new cards


def _bf(name, ident="UBRG", p=None, t=None, cmd=False):
    c = engine.card_for(name, ident)
    return dict(
        card=c,
        p=c["p"] if p is None else p,
        t=c["tough"] if t is None else t,
        kw=set(c["kw"]),
        token=False,
        cmd=cmd,
        sick=False,
    )


def test_a_cards_own_name_wins_over_another_cards_face():
    # Secrets of Strixhaven prepare cards have Lightning Bolt (and Swords to Plowshares) as a face name, and
    # MTGJSON sorts "Emeritus of Conflict // Lightning Bolt" ahead of "Lightning Bolt"
    order = ["Emeritus of Conflict // Lightning Bolt", "Lightning Bolt", "Fell the Profane // Fell Mire"]
    idx = cardpool.Index({k: ATOMIC[k] for k in order})
    assert idx.resolve("Lightning Bolt") == "Lightning Bolt"
    assert idx.resolve("Emeritus of Conflict") == "Emeritus of Conflict // Lightning Bolt"
    assert idx.resolve("Fell the Profane") == "Fell the Profane // Fell Mire"


def test_brainstorm_draws_three_and_puts_back_the_two_worst():
    g = _game()
    P = g.us
    P.turn, P.lands = 5, [_land("U") for _ in range(5)]
    _hand(g, P, "Island", "Counterspell")
    P.lib = [engine.card_for(n, "UBR") for n in ("Island", "Lightning Bolt", "Eddymurk Crab", "Opt")]
    g.resolve(P, engine.card_for("Brainstorm", "U"), g.op)
    assert sorted(c["face"] for c in P.hand) == ["Counterspell", "Eddymurk Crab", "Lightning Bolt"]
    assert [c["face"] for c in P.lib] == ["Island", "Island", "Opt"]  # the extra lands go back on top


def test_brainstorm_keeps_a_land_when_short_of_land_drops():
    g = _game()
    P = g.us
    P.turn, P.lands = 3, [_land("U")]
    _hand(g, P, "Opt", "Counterspell")
    P.lib = [engine.card_for(n, "UBR") for n in ("Island", "Lightning Bolt", "Eddymurk Crab", "Opt")]
    g.resolve(P, engine.card_for("Brainstorm", "U"), g.op)
    assert len(P.hand) == 3 and any(c["land"] for c in P.hand)


def test_brainstorm_is_cast_at_their_end_step_with_spare_mana():
    g = _game()
    P = g.us
    P.turn, P.lands = 4, [_land("U") for _ in range(4)]
    _hand(g, P, "Brainstorm")
    P.lib = [engine.card_for(n, "UBR") for n in ("Island", "Lightning Bolt", "Counterspell", "Opt")]
    P.untapped = ["U"]
    g.flash_window(P, g.op)
    assert [c["face"] for c in P.gy] == ["Brainstorm"] and len(P.hand) == 1 and not P.untapped


def test_flow_state_takes_two_only_with_an_instant_and_a_sorcery_in_the_graveyard():
    for gy, want in (
        ((), 1),
        (("Lightning Bolt",), 1),
        (("Lightning Bolt", "Tarfire"), 1),
        (("Lightning Bolt", "Ponder"), 2),
    ):
        g = _game()
        P = g.us
        P.hand, P.gy = [], [engine.card_for(n, "UBR") for n in gy]
        P.lib = [engine.card_for(n, "UBR") for n in ("Counterspell", "Lightning Bolt", "Eddymurk Crab", "Island")]
        g.resolve(P, engine.card_for("Flow State", "U"), g.op)
        assert len(P.hand) == want and len(P.lib) == 4 - want, gy


def test_change_the_equation_has_both_modes():
    k = engine.card_for("Change the Equation", "U")["counter"]
    hits = {
        "Kefka, Court Mage // Kefka, Ruler of Ruin": True,  # red, mana value 5
        "Uro, Titan of Nature's Wrath": True,  # green, 3
        "Counterspell": True,  # mana value 2
        "Grizzly Bears": True,
        "Eddymurk Crab": False,  # blue, 7
        "Overlord of the Balemurk": False,  # black, 5
    }
    for name, want in hits.items():
        assert engine.counter_legal(k, engine.card_for(name, "UBRG"), None, False, []) == want, name


def test_narsets_reversal_returns_an_instant_or_sorcery_and_ignores_creatures():
    k = engine.card_for("Narset's Reversal", "U")["counter"]
    assert engine.counter_legal(k, engine.card_for("Lightning Bolt", "R"), None, False, [])
    assert not engine.counter_legal(k, engine.card_for("Grizzly Bears", "G"), None, False, [])


def test_appetite_for_brains_exiles_mana_value_four_or_more():
    g = _game()
    _hand(g, g.op, "Counterspell", "Eddymurk Crab")
    g.resolve(g.us, engine.card_for("Appetite for Brains", "B"), g.op)
    assert [c["face"] for c in g.op.exile] == ["Eddymurk Crab"] and [c["face"] for c in g.op.hand] == ["Counterspell"]
    _hand(g, g.op, "Counterspell", "Opt")
    g.resolve(g.us, engine.card_for("Appetite for Brains", "B"), g.op)
    assert len(g.op.hand) == 2 and g.op.stats["discard_whiffs"] == 1


def test_strategic_betrayal_takes_a_creature_and_exiles_the_graveyard():
    g = _game()
    g.op.board = [_bf("Eddymurk Crab")]
    g.op.gy = [engine.card_for(n, "UR") for n in ("Opt", "Lightning Bolt")]
    g.resolve(g.us, engine.card_for("Strategic Betrayal", "B"), g.op)
    assert not g.op.board
    assert {"Opt", "Lightning Bolt"} <= {c["face"] for c in g.op.exile}
    assert all(c["face"] not in ("Opt", "Lightning Bolt") for c in g.op.gy)


def test_extinction_event_picks_the_parity_that_hurts_them():
    g = _game()
    P = g.us
    P.turn = 4
    g.op.board = [_bf("Eddymurk Crab"), _bf("Uro, Titan of Nature's Wrath", p=6, t=6, cmd=True)]  # 7 and 3: odd
    P.board = [_bf("Grizzly Bears")]  # 2: even
    P.hand = [engine.card_for("Extinction Event", "B")]
    g.try_sweeper(P, g.op, ["B"] * 4)
    assert not g.op.board and [b["card"]["face"] for b in P.board] == ["Grizzly Bears"]


def test_a_sweeper_kills_by_the_option_it_paid_for():
    # through 2.7.1 the kill used the last option weighed: Toxic Deluge killed toughness 5 whatever X it paid
    g = _game()
    P = g.us
    P.turn, P.life = 5, 20
    g.op.board = [_bf("Grizzly Bears"), _bf("Grizzly Bears")]
    P.board = [_bf("Eddymurk Crab")]
    P.hand = [engine.card_for("Toxic Deluge", "B")]
    g.try_sweeper(P, g.op, ["B"] * 3)
    assert not g.op.board and [b["card"]["face"] for b in P.board] == ["Eddymurk Crab"] and P.life == 18


def test_collective_brutality_escalates_with_a_spare_land():
    g = _game()
    P = g.us
    P.turn, P.lands, P.life = 6, [_land("B") for _ in range(6)], 10
    _hand(g, P, "Island", "Counterspell")
    g.op.board = [_bf("Grizzly Bears")]
    _hand(g, g.op, "Lightning Bolt", "Grizzly Bears")
    g.resolve(P, engine.card_for("Collective Brutality", "B"), g.op)
    assert not g.op.board  # -2/-2 on the Bears
    assert [c["face"] for c in g.op.hand] == ["Grizzly Bears"]  # the instant is taken
    assert [c["face"] for c in P.hand] == ["Counterspell"]  # the spare land paid the escalate


def test_starting_town_is_untapped_on_our_first_three_turns_only():
    g = _game()
    P = g.us
    P.hand = [engine.card_for("Starting Town", "UBR")]
    for turn, want in ((1, "untapped"), (3, "untapped"), (4, "tapped")):
        P.turn = turn
        assert {o[2] for o in g.land_opts(P)} == {want}, turn
