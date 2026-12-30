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
import re
from math import comb

import pytest

from mtg_data.sim import cardpool, engine, formats, opponents
from mtg_data.sim import forge as forgemod

HERE = os.path.dirname(os.path.abspath(__file__))
with open(os.path.join(HERE, "fixtures", "sim_atomic.json"), encoding="utf-8") as _fh:
    ATOMIC = json.load(_fh)
INDEX = cardpool.Index(ATOMIC)
with open(os.path.join(HERE, "fixtures", "forge_scripts.txt"), encoding="utf-8") as _fh:
    _blocks = re.split(r"(?m)^---$", re.sub(r"(?m)^#.*\n", "", _fh.read()))
FORGE = {f[0]["name"]: f for f in (forgemod.parse_script(b.strip()) for b in _blocks) if f}


@pytest.fixture(autouse=True)
def _db(monkeypatch):
    def offline(*a, **k):
        raise OSError("tests don't fetch Forge's scripts")

    monkeypatch.setattr(forgemod, "fetch_scripts", offline)
    engine.set_db(ATOMIC)
    engine.set_forge(FORGE)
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


def test_deck_files_from_mtgo_forge_and_xmage_are_read():
    """The page's file picker offered .dek and .dck and could read neither."""
    dek = """<?xml version="1.0"?><Deck>
      <Cards CatID="1" Quantity="4" Sideboard="false" Name="Opt" Annotation="0" />
      <Cards CatID="2" Quantity="56" Sideboard="false" Name="Island" />
      <Cards CatID="3" Quantity="2" Sideboard="true" Name="Jace&apos;s Defeat" /></Deck>"""
    forge = "[metadata]\nName=1 deck\n[Main]\n4 Opt|XLN|1\n56 Island\n[Sideboard]\n2 Jace's Defeat|HOU\n"
    xmage = "NAME:x\n4 [XLN:65] Opt\n56 [XLN:265] Island\nSB: 2 [HOU:38] Jace's Defeat\n"
    for text in (dek, forge, xmage):
        got = cardpool.parse_decklist(text)
        assert got["main"] == {"Opt": 4, "Island": 56} and got["side"] == {"Jace's Defeat": 2}, text[:20]
        assert cardpool.parse_decklist(cardpool.plain(text))["main"] == got["main"]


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
    "Great Hall of the Biblioplex": ("HBRU", "untapped"),  # those colours for instants and sorceries only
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
    assert rep["lists_read"] == 4  # the November list is before the era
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
    assert engine.AUTO["Liliana of the Veil"]["loyalty"][1]["atoms"][0][1]["kind"] == "edict"  # her -2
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
    # it untaps in their untap step (it may then attack and tap again), and stays blank
    assert (strix.get("attacked_turn") == them.turn or not strix.get("tapped")) and not strix["kw"]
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
    dreams = engine.card_for("Dreams of Steel and Oil", "B")
    assert (dreams["discard_filter"], dreams["discard_exile"], dreams["gy_exile"]) == ("ac", True, "ac")


def test_discard_text_parser_without_the_override_table():
    # the oracle tagger alone (no Forge scripts) still reads each restriction
    engine.set_forge({})
    for name, flt in (("Duress", "noncreature"), ("Inquisition of Kozilek", "mv3"), ("Dreams of Steel and Oil", "ac")):
        saved = engine.OVR.pop(name, None)
        engine._CACHE.clear()
        try:
            c = engine.card_for(name, "B")
            assert c["discard"] == "choose" and c["discard_filter"] == flt, name
        finally:
            if saved is not None:
                engine.OVR[name] = saved
            engine._CACHE.clear()
    engine.set_forge(FORGE)


def test_duress_and_inquisition_play_from_forge_with_their_restrictions():
    for name in ("Duress", "Inquisition of Kozilek"):
        c = engine.card_for(name, "B")
        assert c.get("forge") and c["discard"] == "forge" and "discard" in c["roles"], name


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
    _hand(g, P, "Swamp", "Counterspell")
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


# ------------------------------------------------------------------------- 2.8.0: card coverage


def test_coverage_names_what_the_engine_plays_and_what_it_ignores():
    from mtg_data.sim import coverage

    want = {
        "Grizzly Bears": "read",  # vanilla: no script needed
        "Brainstorm": "read",  # every block in its Forge script is played
        "Kolaghan's Command": "read",  # all four modes
        "Skullclamp": "read",  # equip, +1/-1, and the dies trigger
        "Drannith Magistrate": "read",
        "Consult the Star Charts": "hand-coded",  # checked by card-audit on 2026-12-22
        "Cryptic Command": "partial",  # TapAll isn't played
        "Murktide Regent": "hand-coded",  # its graveyard trigger is in signatures.py (4.0.0)
        "Vivi Ornitier": "read",  # the cast trigger, and mana equal to its power on our turn
        "Counterspell": "partial",  # no Forge script in this fixture: the oracle tagger reads it
        "Intuition": "ignored",  # no script, and nothing the tagger reads
        "Oko, Thief of Crowns": "partial",  # +2 and +1 played; the exchange ultimate isn't
    }
    for name, status in want.items():
        st = coverage.card_status(name, ATOMIC)
        assert st and st[0] == status, (name, st)
    assert coverage.card_status("Island", ATOMIC) is None  # lands are the land reader's job
    assert coverage.card_status("Cryptic Command", ATOMIC)[1] == ["not played: api:TapAll, mode:TapThem"]
    assert coverage.card_status("Counterspell", ATOMIC)[1] == ["no Forge script: read by the oracle-text tagger"]
    assert "pw:TargetOnly" in coverage.card_status("Oko, Thief of Crowns", ATOMIC)[1][0]


def test_coverage_base_keys_match_what_build_card_always_sets():
    from mtg_data.sim import coverage

    assert set(engine.card_for("Grizzly Bears", "G")) == coverage.BASE_KEYS


def test_coverage_counts_copies_and_skips_lands():
    from mtg_data.sim import coverage

    cv = coverage.summarise(["Grizzly Bears"] * 3 + ["Black Lotus"] + ["Island"] * 10, ATOMIC)
    assert cv["nonland"] == 4 and cv["played_in_full_pct"] == 75.0
    assert cv["not_in_full"]["Black Lotus"] == {
        "status": "ignored",
        "reasons": ["a permanent with no ability read", "no Forge script"],
        "copies": 1,
    }


def test_coverage_flag_reports_without_playing_and_flags_low_pools(tmp_path, monkeypatch, capsys):
    with gzip.open(tmp_path / cardpool.CACHE_NAME, "wt", encoding="utf-8") as fh:
        json.dump({"data": ATOMIC}, fh)
    deck = tmp_path / "list.txt"
    deck.write_text("52 Island\n4 Brainstorm\n4 Cryptic Command\n", encoding="utf-8")
    hate = ["Island"] * 40 + ["Intuition"] * 4 + ["Black Lotus"] * 4 + ["Grizzly Bears"] * 4
    pool = {"Hatebears": [{"id": str(i), "cards": hate, "commander": None} for i in range(3)]}
    (tmp_path / "pool.json").write_text(json.dumps(pool), encoding="utf-8")
    monkeypatch.setenv("MTG_DATA_DIR", str(tmp_path))
    monkeypatch.setenv("MTG_OUTPUT_DIR", str(tmp_path / "out"))
    monkeypatch.setattr(forgemod, "load_scripts", lambda *a, **k: FORGE)
    from mtg_data.sim import deck_sim

    rc = deck_sim.main(["--format", "Legacy", "--deck", str(deck), "--pool", str(tmp_path / "pool.json"), "--coverage"])
    assert rc == 0
    out = capsys.readouterr().out
    assert "50.0% of our nonland cards are played in full" in out
    assert "low coverage against Hatebears: 33.3%" in out
    written = sorted(os.listdir(tmp_path / "out"))
    assert written[0].startswith("[C] deck-sim coverage") and written[1].startswith("deck_sim_coverage")
    assert not any(n.startswith("deck_sim_list") for n in written)  # no games were played


def test_consult_the_star_charts_kicks_with_spare_mana_and_goes_to_the_graveyard():
    for mana, want in ((["U", "U"], 1), (["U", "U", "U", "U"], 2)):
        g = _game()
        P = g.us
        P.turn, P.lands = 6, [_land("U") for _ in range(6)]
        _hand(g, P, "Consult the Star Charts")
        P.lib = [
            engine.card_for(n, "UBR") for n in ("Counterspell", "Lightning Bolt", "Island", "Opt", "Island", "Opt")
        ]
        P.untapped = list(mana)
        g.flash_window(P, g.op)
        assert len(P.hand) == want and not P.untapped
        assert [c["face"] for c in P.gy] == ["Consult the Star Charts"]


# ------------------------------------------------------------- 2.8.0: triggered abilities from text


def _rules(name, ident="WUBRG"):
    c = engine.card_for(INDEX.resolve(name), ident)
    return engine.AUTO.get(c["face"], {}), c


def test_forge_scripts_translate_into_triggers_and_effects():
    assert _rules("Vivi Ornitier")[0]["cast"] == [("counters", 1), ("burn", 1)]
    assert _rules("Vivi Ornitier")[0]["mana_power"] == "UR"  # mana equal to its power, our turn only
    assert _rules("Boggart Trawler")[0] == {"etb": [("gy_exile",)]}
    sky, c = _rules("Skyclave Apparition")
    assert sky["etb"][0][0] == "removal" and sky["etb"][0][1]["kind"] == "exile"
    assert not c["forge_unsupported"]  # its token as it leaves is staples.py's
    assert _rules("Vendilion Clique")[0] == {"etb": [("take_bottom",)]}
    assert _rules("Tersa Lightshatter")[0]["etb"] == [("self_discard_draw", 2)]
    spirit = ("token", 1, 1, 1, ("Flying",), ("Spirit", ("W",)))  # a white Spirit that flies
    assert _rules("Doomed Traveler")[0] == {"dies": [spirit]}
    assert _rules("Gau, Feral Youth")[0] == {"attack": [("counters", 1)]}
    assert _rules("Murktide Regent")[0] == {"delve_counters": True}
    assert _rules("Dauthi Voidwalker")[0] == {"static": [("gy_to_exile", "opp")]}
    assert _rules("Opposition Agent")[0] == {"static": [("search_steal",)]}


def test_forge_filters_read_types_colours_mana_value_and_control():
    f = forgemod.Filter("Creature.cmcLE3+YouCtrl,Artifact")
    bears, crab, ring = (engine.card_for(n, "WUBRG") for n in ("Grizzly Bears", "Eddymurk Crab", "Sol Ring"))
    assert f.match(bears, ("you",)) and not f.match(bears, ("opp",)) and not f.match(crab, ("you",))
    assert f.match(ring, ("opp",))  # the artifact alternative has no control condition
    assert forgemod.Filter("Card.cmcLE6+Red,Card.cmcLE6+Green").match(engine.card_for("Lightning Bolt", "R"))
    assert not forgemod.Filter("Card.nonCreature").match(bears)


def test_forge_amounts_evaluate_their_formulas():
    svars = {
        "X": "Count$Compare Y GE2.2.1",
        "Y": "SVar$Z1/Plus.Z2",
        "Z1": "Count$ValidGraveyard Instant.YouOwn/LimitMax.1",
        "Z2": "Count$ValidGraveyard Sorcery.YouOwn/LimitMax.1",
    }
    bolt, opt = (engine.card_for(n, "UR") for n in ("Lightning Bolt", "Opt"))
    ponder = engine.card_for("Ponder", "U")
    assert forgemod.evaluate("X", svars, dict(gy=[bolt, opt])) == 1
    assert forgemod.evaluate("X", svars, dict(gy=[bolt, ponder])) == 2
    assert forgemod.evaluate("Count$Revolt.4.2", {}, dict(revolt=True)) == 4
    env = {}
    forgemod.evaluate("Count$SomethingNew", {}, env)
    assert env["unknown"] == "SomethingNew"  # an unknown form is flagged, not guessed silently


def test_hand_coded_cards_keep_their_own_code():
    c = engine.card_for("Orcish Bowmasters", "B")  # SPECIAL
    assert "Orcish Bowmasters" not in engine.AUTO and not c.get("forge")
    assert engine.card_for("Brainstorm", "U").get("forge")  # Forge reads it now; the engine doesn't name it


def test_a_noncreature_spell_grows_vivi_and_burns_the_opponent():
    g = _game()
    g.enter(g.us, engine.card_for("Vivi Ornitier", "UR"), g.op)
    vivi, life = g.us.board[-1], g.op.life
    g.on_cast(g.us, engine.card_for("Lightning Bolt", "R"), g.op)
    g.on_cast(g.us, engine.card_for("Grizzly Bears", "G"), g.op)  # a creature spell: no trigger
    assert (vivi["p"], vivi["t"], g.op.life) == (1, 4, life - 1)


def test_dies_triggers_fire_on_dying_and_not_on_exile():
    g = _game()
    g.enter(g.us, engine.card_for("Doomed Traveler", "W"), g.op)
    g.kill(g.us, g.us.board[-1])
    assert [b["p"] for b in g.us.board] == [1] and g.us.board[0]["token"]
    g.enter(g.us, engine.card_for("Doomed Traveler", "W"), g.op)
    g.kill(g.us, g.us.board[-1], exiled=True)
    assert len(g.us.board) == 1 and g.us.exile[-1]["face"] == "Doomed Traveler"


def test_skyclave_exiles_mana_value_four_or_less_into_exile():
    g = _game()
    g.op.board = [_bf("Eddymurk Crab"), _bf("Grizzly Bears")]
    g.enter(g.us, engine.card_for("Skyclave Apparition", "W"), g.op)
    assert [b["card"]["face"] for b in g.op.board] == ["Eddymurk Crab"]
    assert [c["face"] for c in g.op.exile] == ["Grizzly Bears"] and not g.op.gy


def test_a_creature_whose_removal_the_tagger_reads_removes_once():
    g = _game()
    g.op.board = [_bf("Grizzly Bears"), _bf("Grizzly Bears")]
    g.enter(g.us, engine.card_for("Solitude", "W"), g.op)
    assert len(g.op.board) == 1


def test_only_cards_that_say_so_get_delve_counters():
    assert engine.card_for("Murktide Regent", "U").get("delve_counters")
    assert not engine.card_for("Tasigur, the Golden Fang", "UBG").get("delve_counters")


def test_attack_triggers_fire_when_attacking():
    g = _game()
    g.enter(g.us, engine.card_for("Gau, Feral Youth", "R"), g.op, sick=False)
    gau = g.us.board[-1]
    g.combat(g.us, g.op)
    assert gau["p"] == gau["card"]["p"] + 1


# ------------------------------------------------------------------- 2.8.0: static hate effects


def _statics_game():
    g = _game()
    g.us.untapped = ["U", "B", "R"] * 3
    return g


def test_drannith_magistrate_keeps_our_commander_in_the_command_zone():
    g = _statics_game()
    g.enter(g.op, engine.card_for("Drannith Magistrate", "W"), g.us)
    kefka = engine.card_for("Kefka, Court Mage // Kefka, Ruler of Ruin", "UBR")
    assert engine.castable(g.us, kefka, g.us.untapped, from_cmd=True) is None
    assert engine.castable(g.us, kefka, g.us.untapped) is not None  # from hand is fine


def test_voice_of_victory_stops_spells_on_its_controllers_turn_only():
    g = _statics_game()
    g.enter(g.op, engine.card_for("Voice of Victory", "R"), g.us)
    bolt = engine.card_for("Lightning Bolt", "R")
    g.active = g.op
    assert engine.castable(g.us, bolt, g.us.untapped, opp_turn=True) is None
    g.active = g.us
    assert engine.castable(g.us, bolt, g.us.untapped) is not None


def test_thalia_taxes_every_noncreature_spell_and_flute_taxes_the_named_commander():
    g = _statics_game()
    g.enter(g.op, engine.card_for("Thalia, Guardian of Thraben", "W"), g.us)
    assert engine.cost_of(g.us, engine.card_for("Counterspell", "U"))[0] == 1
    assert engine.cost_of(g.op, engine.card_for("Counterspell", "U"))[0] == 1  # Thalia taxes her side too
    assert engine.cost_of(g.us, engine.card_for("Grizzly Bears", "G"))[0] == 1  # creatures aren't taxed
    g2 = _statics_game()
    g2.us.cmd = engine.card_for("Kefka, Court Mage // Kefka, Ruler of Ruin", "UBR")
    g2.enter(g2.op, engine.card_for("Disruptor Flute", "W"), g2.us)
    assert g2.op.board[-1]["named"] == "Kefka, Court Mage"
    assert engine.cost_of(g2.us, g2.us.cmd)[0] == 2 + 3


def test_silence_stops_the_opponent_for_one_turn():
    g = _statics_game()
    g.turn_id = 7
    g.resolve(g.op, engine.card_for("Silence", "W"), g.us)
    bolt = engine.card_for("Lightning Bolt", "R")
    assert engine.castable(g.us, bolt, g.us.untapped, opp_turn=True) is None
    g.turn_id = 8
    assert engine.castable(g.us, bolt, g.us.untapped) is not None


def test_archon_of_emeria_allows_one_spell_a_turn_each():
    g = _statics_game()
    g.turn_id = 3
    g.enter(g.op, engine.card_for("Archon of Emeria", "W"), g.us)
    bolt = engine.card_for("Lightning Bolt", "R")
    assert engine.castable(g.us, bolt, g.us.untapped) is not None
    g.on_cast(g.us, bolt, g.op)
    assert engine.castable(g.us, bolt, g.us.untapped) is None
    g.turn_id = 4
    assert engine.castable(g.us, bolt, g.us.untapped) is not None


# ----------------------------------------------------------------- 2.8.0: tutors and reanimation


def test_tutors_follow_their_filter_and_destination():
    def spell(n):
        return [(a[0], a[1], a[2].spec) if a[0] == "tutor" else a for a in _rules(n)[0]["spell"]]

    assert spell("Enlightened Tutor") == [("tutor", "top", "Artifact,Enchantment")]
    assert spell("Worldly Tutor") == [("tutor", "top", "Creature")]
    assert spell("Vampiric Tutor") == [("tutor", "top", "Card"), ("lose", 2)]
    g = _game()
    P = g.us
    P.lib = [engine.card_for(n, "WUBRG") for n in ("Island", "Grizzly Bears", "Sol Ring", "Eddymurk Crab", "Opt")]
    g.resolve(P, engine.card_for("Enlightened Tutor", "W"), g.op)
    assert P.lib[0]["face"] == "Sol Ring" and not P.hand  # on top, not in hand
    g.resolve(P, engine.card_for("Worldly Tutor", "G"), g.op)
    assert P.lib[0]["face"] == "Eddymurk Crab"
    assert engine.card_for("Worldly Tutor", "G").get("eot")  # an instant: cast at their end step


def test_reanimation_returns_the_best_legal_creature_and_pays_for_it():
    g = _game()
    P = g.us
    P.gy = [engine.card_for(n, "UBRG") for n in ("Eddymurk Crab", "Grizzly Bears", "Opt")]
    g.resolve(P, engine.card_for("Unearth", "B"), g.op)  # mana value 3 or less
    assert [b["card"]["face"] for b in P.board] == ["Grizzly Bears"]
    life = P.life
    g.op.gy = [engine.card_for("Eddymurk Crab", "U")]
    g.resolve(P, engine.card_for("Reanimate", "B"), g.op)  # from any graveyard, lose its mana value
    assert P.board[-1]["card"]["face"] == "Eddymurk Crab" and P.life == life - 7


def test_animate_dead_family_auras_reanimate_as_they_enter():
    g = _game()
    g.op.gy = [engine.card_for("Eddymurk Crab", "U")]
    g.enter(g.us, engine.card_for("Dance of the Dead", "B"), g.op)
    assert any(b["card"]["face"] == "Eddymurk Crab" for b in g.us.board)


def test_containment_priest_and_cage_stop_reanimation():
    for hate, gone_to in (("Containment Priest", "exile"), ("Grafdigger's Cage", "gy")):
        g = _game()
        g.enter(g.op, engine.card_for(hate, "W"), g.us)
        g.us.gy = [engine.card_for("Grizzly Bears", "G")]
        g.resolve(g.us, engine.card_for("Unearth", "B"), g.op)
        assert not any(b["card"]["face"] == "Grizzly Bears" for b in g.us.board), hate
        assert any(c["face"] == "Grizzly Bears" for c in getattr(g.us, gone_to)), hate


def test_stoneforge_finds_an_equipment():
    g = _game()
    g.us.lib = [engine.card_for(n, "W") for n in ("Grizzly Bears", "Umezawa's Jitte", "Island")]
    g.enter(g.us, engine.card_for("Stoneforge Mystic", "W"), g.op)
    assert [c["face"] for c in g.us.hand] == ["Umezawa's Jitte"]


def test_reanimation_waits_for_a_target_worth_it():
    g = _game()
    unearth, dance = engine.card_for("Unearth", "B"), engine.card_for("Dance of the Dead", "B")
    assert not g.worth_reanimating(g.us, unearth) and not g.worth_reanimating(g.us, dance)  # empty graveyards
    g.us.gy = [engine.card_for("Grizzly Bears", "G")]
    assert not g.worth_reanimating(g.us, unearth)  # a Bear isn't worth a card
    g.op.gy = [engine.card_for("Eddymurk Crab", "U")]
    assert g.worth_reanimating(g.us, dance) and not g.worth_reanimating(g.us, unearth)  # Unearth: ours, 3 or less


# ---------------------------------------------------------------------- 2.8.0: modal spells


def test_modal_spells_split_into_modes():
    r, c = _rules("Cryptic Command")
    assert r["choose"] == 2 and not r["repeat"]
    assert [m[0][0] if m else None for m in r["modes"]] == ["counter_mode", "removal", None, "draw"]
    assert "mode:TapThem" in c["forge_unsupported"]
    r, _ = _rules("Fiery Confluence")
    assert r["choose"] == 3 and r["repeat"] and r["modes"][1] == [("burn", 2)]
    r, _ = _rules("Kolaghan's Command")
    assert [m[0][0] for m in r["modes"]] == ["regrow", "their_discard", "removal", "ping"]


def test_kolaghans_command_picks_the_two_best_modes():
    g = _game()
    g.op.board = [_bf("Grizzly Bears")]
    _hand(g, g.op, "Counterspell")
    g.resolve(g.us, engine.card_for("Kolaghan's Command", "BR"), g.op)
    assert not g.op.board and not g.op.hand  # 2 damage to the Bears, and a discard


def test_fiery_confluence_burns_out_an_opponent_at_six():
    g = _game()
    g.op.life = 6
    g.us.board = [_bf("Grizzly Bears")]
    g.resolve(g.us, engine.card_for("Fiery Confluence", "R"), g.op)
    assert g.op.life == 0 and g.us.board  # three times 2 to the face, and our Bears live


def test_cryptic_command_counters_and_draws():
    g = _game()
    g.active = g.op
    g.us.hand = [engine.card_for("Cryptic Command", "U")]
    g.us.untapped = ["U"] * 4
    g.us.lib = [engine.card_for("Opt", "U")] * 3
    k = g.fight(g.op, engine.card_for("Eddymurk Crab", "U"), False, 8)
    assert k is not None and k["face"] == "Cryptic Command"
    assert [c["face"] for c in g.us.hand] == ["Opt"]  # the second mode: draw a card


# ------------------------------------------------- 2.8.0: equipment, protection from the board, blink


def test_equipment_attaches_and_skullclamp_draws_when_its_creature_dies():
    g = _game()
    P = g.us
    P.turn, P.untapped = 3, ["C"] * 5
    P.lib = [engine.card_for("Opt", "U")] * 4
    g.enter(P, engine.card_for("Skullclamp", "C"), g.op)
    g.token(P, 1, 1)
    g.equip_step(P, g.op)  # the 1/1 token gets +1/-1, dies, and we draw two
    assert len(P.hand) == 2 and not any(b["card"]["creature"] for b in P.board)
    assert P.board[0]["attached"] is None  # the Equipment stays


def test_living_weapon_makes_a_germ_and_the_bonus_leaves_with_the_equipment():
    g = _game()
    g.enter(g.us, engine.card_for("Batterskull", "C"), g.op)
    germ = next(b for b in g.us.board if b["token"])
    assert (germ["p"], germ["t"]) == (4, 4) and {"Vigilance", "Lifelink"} <= germ["kw"]
    g.kill(g.us, next(b for b in g.us.board if not b["token"]))  # remove the Equipment
    assert (germ["p"], germ["t"], germ["kw"]) == (0, 0, set())


def test_mother_of_runes_saves_a_creature_from_coloured_removal_once_a_turn():
    g = _game()
    g.op.board = [_bf("Grizzly Bears")]
    g.enter(g.op, engine.card_for("Mother of Runes", "W"), g.us, sick=False)
    bolt = engine.card_for("Lightning Bolt", "R")
    assert not g.apply_removal(g.us, g.op, bolt)  # Mother taps to protect the Bears
    assert len(g.op.board) == 2
    assert g.apply_removal(g.us, g.op, bolt)  # Mother is tapped now
    assert g.op.stats["protector_saves"] == 1


def test_giver_of_runes_cannot_protect_itself():
    g = _game()
    g.enter(g.op, engine.card_for("Giver of Runes", "W"), g.us, sick=False)
    assert g.apply_removal(g.us, g.op, engine.card_for("Lightning Bolt", "R"))


def test_ephemerate_blinks_a_creature_out_of_removal_and_retriggers_it():
    g = _game()
    g.active = g.us
    g.us.board = [_bf("Grizzly Bears")]
    g.enter(g.op, engine.card_for("Skyclave Apparition", "W"), g.us)  # exiles our Bears
    assert not g.us.board
    g.us.board = [_bf("Grizzly Bears"), _bf("Grizzly Bears")]
    g.op.hand = [engine.card_for("Ephemerate", "W")]
    g.op.untapped = ["W"]
    sky = next(b for b in g.op.board if b["card"]["face"] == "Skyclave Apparition")
    k = g.fight(g.us, engine.card_for("Lightning Bolt", "R"), False, 6, target=sky)
    assert k is None  # Bolt resolves, but finds nothing: Skyclave was blinked
    assert any(b["card"]["face"] == "Skyclave Apparition" for b in g.op.board)
    assert sum(b["card"]["face"] == "Grizzly Bears" for b in g.us.board) == 1  # its enters trigger fired again
    assert [(b["p"], b["t"]) for b in g.us.board if b["token"]] == [
        (2, 2)
    ]  # and it left: an Illusion for the first Bears


def test_recruiter_and_esper_sentinel():
    g = _game()
    g.us.lib = [engine.card_for(n, "WUBRG") for n in ("Eddymurk Crab", "Grizzly Bears", "Island")]
    g.enter(g.us, engine.card_for("Recruiter of the Guard", "W"), g.op)
    assert [c["face"] for c in g.us.hand] == ["Grizzly Bears"]  # toughness 2 or less
    g.turn_id = 5
    g.op.lib = [engine.card_for("Opt", "U")] * 3
    g.enter(g.op, engine.card_for("Esper Sentinel", "W"), g.us)
    g.on_cast(g.us, engine.card_for("Lightning Bolt", "R"), g.op)
    g.on_cast(g.us, engine.card_for("Lightning Bolt", "R"), g.op)
    assert len(g.op.hand) == 1  # only the first noncreature spell each turn


# ------------------------------------------- 3.0.0: Forge scripts, zone events, and the honest edges


def test_dauthi_sends_the_opponents_cards_to_exile_not_the_graveyard():
    g = _game()
    g.enter(g.us, engine.card_for("Dauthi Voidwalker", "B"), g.op)
    g.op.board = [_bf("Grizzly Bears")]
    g.kill(g.op, g.op.board[0])
    g.bury(g.op, engine.card_for("Lightning Bolt", "R"))  # a spell resolving, a discard: every route
    g.bury(g.us, engine.card_for("Opt", "U"))  # ours still go to our graveyard
    assert not g.op.gy and [c["face"] for c in g.op.exile] == ["Grizzly Bears", "Lightning Bolt"]
    assert [c["face"] for c in g.us.gy] == ["Opt"]


def test_opposition_agent_takes_the_land_an_opponent_fetches():
    g = _game()
    g.enter(g.us, engine.card_for("Opposition Agent", "B"), g.op)
    g.op.turn = 2
    g.op.hand = [engine.card_for("Scalding Tarn", "UR")]
    g.op.lib = [engine.card_for(n, "UR") for n in ("Island", "Mountain", "Opt")]
    g.play_land(g.op, g.us)
    assert not g.op.lands and g.op.gy and g.op.gy[0]["face"] == "Scalding Tarn"
    assert len(g.us.hand) == 1 and g.us.hand[0]["land"]  # ours to play
    assert g.us.stats["searches_stolen"] == 1


def test_sink_into_stupor_is_a_counter_and_a_bounce():
    c = engine.card_for("Sink into Stupor // Soporific Springs", "U")
    assert {"counter", "removal"} <= c["roles"] and c["removal"]["kind"] == "bounce"
    assert engine.counter_legal(c["counter"], engine.card_for("Eddymurk Crab", "U"), None, False, [])
    g = _game()
    g.op.board = [_bf("Eddymurk Crab")]
    g.resolve(g.us, c, g.op)
    assert not g.op.board and g.op.hand[-1]["face"] == "Eddymurk Crab"


def test_a_temporary_exile_is_not_played_as_removal():
    rules, c = _rules("Flickerwisp")
    assert not rules.get("etb") and "temporary exile" in c["forge_unsupported"]


def test_fatal_push_reaches_four_with_revolt():
    g = _game()
    push = engine.card_for("Fatal Push", "B")
    g.op.board = [_bf("Eddymurk Crab", p=5, t=5)]
    g.op.board[0]["card"] = dict(g.op.board[0]["card"], mv=4)
    assert g.removal_target(g.us, g.op, push) is None  # mana value 2 or less without revolt
    g.us.revolt_turn = g.turn_id  # a permanent of ours left the battlefield this turn
    assert g.removal_target(g.us, g.op, push) is g.op.board[0]


def test_coverage_counts_a_card_read_once_its_second_trigger_plays():
    from mtg_data.sim import coverage

    assert coverage.card_status("Skyclave Apparition", ATOMIC)[0] == "hand-coded"  # both halves, since 4.0.0
    assert coverage.card_status("Murktide Regent", ATOMIC)[0] == "hand-coded"


# ---------------------------------------------------------------- 3.0.0: planeswalkers and activated abilities


def test_planeswalkers_read_their_loyalty_abilities_and_starting_loyalty():
    lil, c = _rules("Liliana of the Veil")
    assert c["loyalty"] == 3
    assert [ab["delta"] for ab in lil["loyalty"]] == [1, -2, -6]
    assert [a[0] for a in lil["loyalty"][0]["atoms"]] == ["their_discard", "loot_discard"]  # each player
    assert lil["loyalty"][1]["atoms"][0][1]["kind"] == "edict"
    assert lil["loyalty"][2]["ult"] and "pw:TwoPiles" in c["forge_unsupported"]
    oko, _ = _rules("Oko, Thief of Crowns")
    assert oko["loyalty"][0]["atoms"] == [("food", 1)]
    assert oko["loyalty"][1]["atoms"][0][:3] == ("vanilla", 3, 3)


def test_a_planeswalker_ticks_up_until_a_minus_is_worth_more():
    g = _game()
    g.enter(g.us, engine.card_for("The Theorist, Jace Beleren", "U"), g.op)
    jace = g.us.board[-1]
    assert jace["loyalty"] == 3  # from the card, not its mana value
    g.walkers(g.us, g.op)
    assert jace["loyalty"] == 4 and any(b["token"] for b in g.us.board)  # nothing to bounce: +1, a 1/1
    g.op.board = [_bf("Tasigur, the Golden Fang")]
    g.walkers(g.us, g.op)
    assert jace["loyalty"] == 4  # one loyalty ability a turn (CR 606.3)
    g.turn_id += 1
    g.walkers(g.us, g.op)
    assert jace["loyalty"] == 2 and not g.op.board
    assert g.op.hand[-1]["face"] == "Tasigur, the Golden Fang"


def test_a_minus_that_would_kill_the_walker_needs_to_be_worth_the_walker():
    g = _game()
    g.enter(g.us, engine.card_for("Liliana of the Veil", "B"), g.op)
    lil = g.us.board[-1]
    lil["loyalty"] = 2
    g.op.board = [_bf("Grizzly Bears")]
    g.walkers(g.us, g.op)
    assert lil in g.us.board and lil["loyalty"] == 3  # a 2/2 isn't worth Liliana


def test_oko_turns_their_best_creature_into_a_vanilla_3_3():
    g = _game()
    g.enter(g.us, engine.card_for("Oko, Thief of Crowns", "GU"), g.op)
    g.op.board = [_bf("Tasigur, the Golden Fang"), _bf("Grizzly Bears")]
    g.us.board[-1]["loyalty"] = 1
    g.walkers(g.us, g.op)
    tas = g.op.board[0]
    assert (tas["p"], tas["t"], tas["kw"]) == (3, 3, set()) and tas["card"]["face"].endswith("(vanilla)")
    assert g.op.board[1]["p"] == 2  # the Bears aren't worth a +1 that makes them bigger


def test_attackers_finish_a_planeswalker_unless_the_attack_is_lethal():
    g = _game()
    g.enter(g.op, engine.card_for("Liliana of the Veil", "B"), g.us)
    lil = g.op.board[-1]
    g.us.board = [_bf("Tasigur, the Golden Fang")]
    life = g.op.life
    g.combat(g.us, g.op)
    assert lil not in g.op.board and g.op.life == life and g.us.stats["walkers_attacked"] == 1
    g.enter(g.op, engine.card_for("Liliana of the Veil", "B"), g.us)
    g.us.board[0].pop("tapped", None)
    g.op.life = 4
    g.combat(g.us, g.op)
    assert g.op.life <= 0 and g.op.board  # lethal: the player, not the walker


def test_pithing_needle_names_a_planeswalker_and_stops_its_abilities():
    g = _game()
    g.enter(g.op, engine.card_for("The Theorist, Jace Beleren", "U"), g.us)
    g.enter(g.us, engine.card_for("Pithing Needle", "C"), g.op)
    assert g.us.board[-1]["named"] == "The Theorist, Jace Beleren"
    g.walkers(g.op, g.us)
    assert g.op.board[0]["loyalty"] == 3


def test_activated_abilities_pay_their_cost_once_a_turn_when_worth_it():
    g = _game()
    g.enter(g.us, engine.card_for("Ghost Vacuum", "C"), g.op)
    vac = g.us.board[-1]
    assert "ab:ChangeZoneAll" in vac["card"]["forge_unsupported"]  # its {6} sacrifice isn't played
    g.activate_step(g.us, g.op)
    assert not vac.get("tapped")  # an empty graveyard: not worth a tap
    g.op.gy = [engine.card_for("Tasigur, the Golden Fang", "B"), engine.card_for("Opt", "U")]
    g.activate_step(g.us, g.op)
    assert vac["tapped"] and [c["face"] for c in g.op.exile] == ["Tasigur, the Golden Fang"]
    g.activate_step(g.us, g.op)
    assert len(g.op.gy) == 1  # tapped: once a turn


def test_stoneforge_puts_the_equipment_in_hand_onto_the_battlefield():
    g = _game("W")
    g.us.board = [_bf("Stoneforge Mystic", "W")]
    g.us.hand = [engine.card_for("Batterskull", "W")]
    g.us.untapped = ["W", "W"]
    g.activate_step(g.us, g.op)
    assert not g.us.hand and any(b["card"]["face"] == "Batterskull" for b in g.us.board)
    assert g.us.untapped == [] and g.us.board[0]["tapped"]


def test_sheoldreds_edict_takes_a_planeswalker_when_that_is_the_best_mode():
    g = _game()
    g.enter(g.op, engine.card_for("Liliana of the Veil", "B"), g.us)
    g.op.board.append(_bf("Grizzly Bears"))
    edict = engine.card_for("Sheoldred's Edict", "B")
    assert g.removal_target(g.us, g.op, edict)["card"]["face"] == "Liliana of the Veil"
    g.play_modes(g.us, g.op, edict)
    assert [b["card"]["face"] for b in g.op.board] == ["Grizzly Bears"]
    g.play_modes(g.us, g.op, edict)
    assert not g.op.board  # no walker left: the creature mode


def test_bitter_triumph_hits_a_planeswalker_and_charges_its_extra_cost():
    g = _game()
    g.enter(g.op, engine.card_for("Liliana of the Veil", "B"), g.us)
    bt = engine.card_for("Bitter Triumph", "B")
    assert bt["extra_cost"] == [("life", 3), ("discard", 1)]
    assert g.removal_target(g.us, g.op, bt)["card"]["face"] == "Liliana of the Veil"
    assert g.removal_target(g.us, g.op, engine.card_for("Terminate", "BR")) is None  # creatures only
    life = g.us.life
    g.pay_extra(g.us, bt)
    assert g.us.life == life - 3  # plenty of life: pay it
    g.us.life, g.us.hand = 9, _cards("Opt")
    g.pay_extra(g.us, bt)
    assert g.us.life == 9 and not g.us.hand  # low: discard instead


def test_vivi_adds_mana_equal_to_its_power_on_our_turn_only():
    g = _game("UR")
    g.us.lib = [engine.card_for("Island", "U") for _ in range(5)]
    g.op.lib = [engine.card_for("Island", "U") for _ in range(5)]
    g.enter(g.us, engine.card_for("Vivi Ornitier", "UR"), g.op, sick=False)
    g.us.board[-1]["p"] = 3
    assert engine.src_cols(engine.VIVI, False) == "UR"
    g.take_turn(g.us, g.op)
    assert g.us.stats["vivi_mana"] == 3
    assert engine.VIVI not in g.us.untapped  # gone before their turn: no counterspells off Vivi


def test_saurons_ransom_takes_the_pile_the_opponent_least_wants_to_give():
    g = _game()
    g.us.lib = [engine.card_for(n, "UBR") for n in ("Murktide Regent", "Opt", "Island", "Counterspell", "Swamp")]
    vals = {x["face"]: engine.card_value(g.us, x, g.op) for x in g.us.lib[:4]}
    g.resolve(g.us, engine.card_for("Sauron's Ransom", "UB"), g.op)
    got = [x["face"] for x in g.us.hand]
    binned = [x["face"] for x in g.us.gy if x["face"] != "Sauron's Ransom"]
    assert sorted(got + binned) == sorted(vals) and got and binned
    # the opponent's best split: no other split leaves us a smaller best pile
    import itertools

    names = list(vals)
    worst = min(
        max(sum(vals[n] for n in a), sum(vals[n] for n in names if n not in a))
        for k in range(5)
        for a in itertools.combinations(names, k)
    )
    assert sum(vals[n] for n in got) == worst


def test_a_blinked_token_is_gone_not_reborn_as_a_card():
    g = _game()
    g.active = g.us
    g.token(g.op, 3, 3)
    tok = g.op.board[-1]
    g.op.hand = [engine.card_for("Ephemerate", "W")]
    g.op.untapped = ["W"]
    g.fight(g.us, engine.card_for("Lightning Bolt", "R"), False, 6, target=tok)
    assert not g.op.hand  # Ephemerate was cast on the token
    assert tok not in g.op.board and not any(b["card"]["face"] == "token" and not b["token"] for b in g.op.board)


# ---------------------------------------------------------------- 4.0.0: combat by the damage rules


def _c(p, t, *kws):
    return dict(p=p, t=t, kw=set(kws))


def test_combat_damage_follows_the_rules():
    ex = engine.exchange
    assert ex(_c(2, 2), _c(2, 2))[:2] == (True, True)  # a trade
    assert ex(_c(2, 2, "First strike"), _c(2, 2))[:2] == (False, True)  # first strike kills before it's hit
    assert ex(_c(2, 2, "First strike"), _c(2, 2, "First Strike"))[:2] == (True, True)  # both: simultaneous
    assert ex(_c(2, 2, "Double strike"), _c(2, 2))[:2] == (False, True)  # dead in the first step
    assert ex(_c(1, 1, "Double strike"), _c(2, 2))[:2] == (True, True)  # 1 first, then both hit in the regular step
    assert ex(_c(1, 1, "Deathtouch"), _c(5, 5))[:2] == (True, True)
    assert ex(_c(5, 5), _c(1, 4, "Indestructible"))[:2] == (False, False)
    assert ex(_c(5, 5, "Trample"), _c(1, 2))[2] == 3  # lethal to the blocker, the rest to the player
    assert ex(_c(5, 5, "Trample", "Deathtouch"), _c(1, 4))[2] == 4  # deathtouch: 1 is lethal
    assert ex(_c(3, 3, "Trample", "Double strike"), _c(1, 1))[2] == 5  # 2 over in the first step, all 3 after


def test_attacking_taps_unless_vigilance_and_defenders_dont_attack():
    g = _game()
    g.us.board = [_bf("Grizzly Bears"), _bf("Grizzly Bears")]
    g.us.board[1]["kw"] = {"Vigilance"}
    g.op.board = []
    life = g.op.life
    g.combat(g.us, g.op)
    assert g.op.life == life - 4
    assert g.us.board[0].get("tapped") and not g.us.board[1].get("tapped")  # it can't block on their turn
    g.us.board = [_bf("Grizzly Bears")]
    g.us.board[0]["kw"] = {"Defender"}
    g.combat(g.us, g.op)
    assert g.op.life == life - 4


# ---------------------------------------------------------------- 4.0.0: retired hand-code, read from Forge


def test_remand_and_memory_lapse_send_the_spell_where_their_text_says():
    remand, lapse = engine.card_for("Remand", "U"), engine.card_for("Memory Lapse", "U")
    assert engine.counter_dest(remand) == "hand" and engine.counter_rider(remand) == [("draw", 1)]
    assert engine.counter_dest(lapse) == "top" and engine.counter_rider(lapse) == []
    g, P, Q = _duel()
    Q.hand, Q.untapped = _cards("Remand"), ["U", "U"]
    Q.lib = _cards("Island", "Island")
    P.untapped = []
    n = len(Q.hand)
    assert g.fight(P, engine.card_for("Psychic Frog", "UB"), value=6)["face"] == "Remand"
    assert len(Q.hand) == n  # Remand left the hand, and its draw replaced it


def test_strix_serenade_gives_the_bird_to_the_spells_controller():
    g, P, Q = _duel()
    Q.hand, Q.untapped = _cards("Strix Serenade"), ["U"]
    P.untapped = []
    assert g.fight(P, engine.card_for("Psychic Frog", "UB"), value=6)["face"] == "Strix Serenade"
    birds = [b for b in P.board if b["token"]]
    assert len(birds) == 1 and (birds[0]["p"], birds[0]["t"]) == (2, 2) and "Flying" in birds[0]["kw"]
    assert not [b for b in Q.board if b["token"]]


def test_oust_puts_the_creature_second_from_the_top_and_its_controller_gains_3():
    g, P, Q = _duel()
    g.enter(Q, engine.card_for("Grizzly Bears", "G"), P)
    Q.lib = _cards("Island", "Swamp")
    life, top = Q.life, Q.lib[0]
    oust = engine.card_for("Oust", "W")
    assert oust["removal"]["kind"] == "tuck" and oust["removal"]["pos"] == 1
    g.run_atoms(P, Q, engine.AUTO["Oust"]["spell"], None, oust)
    assert not Q.board and Q.lib[0] is top and Q.lib[1]["face"] == "Grizzly Bears" and Q.life == life + 3


def test_geists_angel_attacks_on_its_own_and_is_gone_after_combat():
    g, P, Q = _duel()
    g.enter(P, engine.card_for("Geist of Saint Traft", "WU"), Q)
    P.board[-1]["sick"] = False
    g.enter(Q, engine.card_for("Grizzly Bears", "G"), P)
    Q.board[-1]["sick"] = False
    life = Q.life
    g.combat(P, Q)
    # Geist into a 2/2 trades or stays home; either way the flying Angel hits for 4 and then leaves
    assert Q.life <= life - 4 and not [b for b in P.board if b["token"]]


def test_daze_reads_its_island_cost_from_forge():
    d = engine.card_for("Daze", "U")
    assert d.get("forge") and d.get("free_island") and d["counter"]["alts"][0]["soft"] == 1


def test_fury_divides_its_damage_among_creatures_it_kills():
    g, P, Q = _duel()
    for _ in range(2):
        g.enter(Q, engine.card_for("Grizzly Bears", "G"), P)
    fury = engine.card_for("Fury", "R")
    assert g.apply_removal(P, Q, fury)
    assert not [b for b in Q.board if b["card"]["creature"]]  # 2 + 2 of its 4 damage


def test_a_creature_stays_home_when_attacking_leaves_us_dead_to_the_crack_back():
    g, P, Q = _duel()
    g.enter(P, engine.card_for("Grizzly Bears", "G"), Q)
    P.board[-1]["sick"] = False
    for _ in range(2):
        g.enter(Q, engine.card_for("Grizzly Bears", "G"), P)
        Q.board[-1]["sick"] = False
    Q.board = Q.board[:2]
    Q.life, P.life = 20, 4
    for b in Q.board:
        b["tapped"] = True  # they swung last turn: our Bears could hit, but then their two Bears kill us
    g.combat(P, Q)
    assert Q.life == 20 and not P.board[0].get("tapped") and P.stats["held_back_to_block"] == 1


def test_facing_lethal_the_defender_chump_blocks():
    g, P, Q = _duel()
    g.enter(P, engine.card_for("Grizzly Bears", "G"), Q)
    g.enter(P, engine.card_for("Grizzly Bears", "G"), Q)
    for b in P.board:
        b["sick"] = False
        b["p"] = b["t"] = 5  # pumped: Q's 1/1 can't trade with either
    g.token(Q, 1, 1)
    Q.board[-1]["sick"] = False
    Q.life = 8
    g.combat(P, Q)
    assert Q.life == 3 and Q.stats["chump_blocks"] == 1 and not Q.board  # one 5/5 chumped, the other hits


# ---------------------------------------------------------------- 4.0.0: hand-coded cards checked against their text


def test_sheoldred_gains_on_our_draws_and_drains_theirs():
    g, P, Q = _duel()
    g.enter(P, engine.card_for("Sheoldred, the Apocalypse", "B"), Q)
    P.lib, Q.lib = _cards("Island", "Island"), _cards("Island", "Island")
    P.life = Q.life = 20
    P.draw(1, Q)
    assert (P.life, Q.life) == (22, 20)
    Q.draw(2, P)
    assert (P.life, Q.life) == (22, 16)


def test_bowmasters_pings_and_amasses_on_entering_and_on_extra_draws():
    g, P, Q = _duel()
    g.token(Q, 1, 1)
    g.enter(P, engine.card_for("Orcish Bowmasters", "B"), Q)
    army = [b for b in P.board if b.get("army")]
    assert not Q.board and len(army) == 1 and (army[0]["p"], army[0]["t"]) == (1, 1)
    Q.lib = _cards("Island", "Island", "Island")
    life = Q.life
    Q.draw(1, P, step=True)  # the draw step's card is free
    assert Q.life == life and army[0]["p"] == 1
    Q.draw(2, P)
    assert Q.life == life - 2 and (army[0]["p"], army[0]["t"]) == (3, 3)


def test_brazen_borrower_blocks_only_fliers():
    g, P, Q = _duel()
    g.enter(Q, engine.card_for("Brazen Borrower // Petty Theft", "U"), P)
    bb = Q.board[-1]
    g.enter(P, engine.card_for("Grizzly Bears", "G"), Q)
    assert g.attack_outcome(P, P.board[-1], [bb])[0] == "hits"
    assert not g.can_chump(P.board[-1], bb)


def test_pyrogoyf_triggers_when_another_lhurgoyf_enters():
    g, P, Q = _duel()
    P.gy = _cards("Island", "Opt")  # land, instant: two types, so a goyf is 2/3
    g.enter(P, engine.card_for("Pyrogoyf", "R"), Q)
    life = Q.life
    g.enter(P, engine.card_for("Barrowgoyf", "B"), Q)
    assert Q.life < life  # Barrowgoyf's power, dealt by Pyrogoyf's trigger


def test_phelia_exiles_the_blocker_until_the_end_step():
    g, P, Q = _duel()
    g.enter(P, engine.card_for("Phelia, Exuberant Shepherd", "W"), Q)
    P.board[-1]["sick"] = False
    g.enter(Q, engine.card_for("Grizzly Bears", "G"), P)
    life = Q.life
    g.combat(P, Q)
    assert Q.life == life - 2 and not Q.board and g.flickered  # the Bears is gone until the end step
    for V, card, cmd in g.flickered:
        g.enter(V, card, g.other(V), cmd=cmd)
    assert [b["card"]["face"] for b in Q.board] == ["Grizzly Bears"]


def test_atraxa_takes_one_card_of_each_type_from_ten():
    g, P, Q = _duel()
    P.lib = _cards("Island", "Grizzly Bears", "Opt", "Sol Ring", "Island", "Grizzly Bears") + _cards("Island") * 6
    P.hand = []
    g.atraxa(P)
    assert sorted(c["face"] for c in P.hand) == ["Grizzly Bears", "Island", "Opt", "Sol Ring"]
    assert len(P.lib) == 8


def test_a_planeswalker_waits_for_main_phase_2_unless_its_ability_changes_combat():
    g = _game()
    g.enter(g.us, engine.card_for("The Theorist, Jace Beleren", "U"), g.op)
    jace = g.us.board[-1]
    g.walkers(g.us, g.op, first=True)
    assert jace["loyalty"] == 3  # +1 and a token: nothing for combat, so it waits
    g.walkers(g.us, g.op)
    assert jace["loyalty"] == 4


# ---------------------------------------------------------------- 4.0.0: rules and the log, from reading replays


def _forge(text):
    """A Forge script written for the test (Forge syntax, not Forge's file) -> its translation."""
    face = forgemod.parse_script(text.strip())[0]
    return forgemod.translate(face, {"types": face["types"].split(), "kw": set()})


def test_a_dig_keeps_its_filter_and_sends_the_rest_where_the_card_says():
    t = _forge(
        """Name:Test Binder
ManaCost:1 R W B
Types:Legendary Planeswalker Test
A:AB$ Dig | Cost$ SubCounter<3/LOYALTY> | Planeswalker$ True | DigNum$ 4 | ChangeNum$ Any | DIG_REST""".replace(
            "DIG_REST", "ChangeValid$ Card.Legendary | DestinationZone2$ Graveyard"
        )
    )
    atom = t.rules["loyalty"][0]["atoms"][0]
    assert atom[0] == "dig" and atom[1] == 4 and atom[2] == 4 and atom[4] == "gy"
    assert atom[3].match({"types": ("Creature",), "sup": ("Legendary",)}) and not atom[3].match({"types": ("Land",)})
    g = _game()
    lands = [engine.card_for("Island", "U") for _ in range(3)]
    g.us.lib[:4] = [engine.card_for("Tasigur, the Golden Fang", "UB")] + lands
    hand, gy = len(g.us.hand), len(g.us.gy)
    g.run_atoms(g.us, g.op, [atom])
    assert len(g.us.hand) == hand + 1 and g.us.hand[-1]["face"] == "Tasigur, the Golden Fang"
    assert len(g.us.gy) == gy + 3  # the rest to the graveyard, not the bottom


def test_life_loss_from_a_targeted_opponent_and_sacrifice_by_target_translate():
    t = _forge("""Name:Test Archon
ManaCost:4 B B
Types:Creature Archon
PT:6/6
T:Mode$ ChangesZone | ValidCard$ Card.Self | Destination$ Battlefield | Execute$ TrigSac
SVar:TrigSac:DB$ Sacrifice | ValidTgts$ Opponent | SacValid$ Creature,Planeswalker | SubAbility$ DBLose
SVar:DBLose:DB$ LoseLife | Defined$ Targeted | LifeAmount$ 3""")
    etb = t.rules["etb"]
    assert etb[0][0] == "removal" and etb[0][1]["kind"] == "edict"
    assert etb[1] == ("burn", 3, "lose")
    g = _game()
    g.op.life = 20
    g.run_atoms(g.us, g.op, [etb[1]])
    assert g.op.life == 17


def test_a_search_onto_the_battlefield_reads_x_and_puts_the_card_in_play():
    t = _forge(
        """Name:Test Zenith
ManaCost:X G
Types:Sorcery
A:SP$ ChangeZone | Origin$ Library | Destination$ Battlefield | ChangeType$ Creature.cmcLEX | SHUFFLE
SVar:X:Count$xPaid
SVar:DBShuffle:DB$ ChangeZone | Origin$ Stack | Destination$ Library | Shuffle$ True | Defined$ Parent""".replace(
            "SHUFFLE", "ChangeNum$ 1 | SubAbility$ DBShuffle"
        )
    )
    assert t.fields.get("x_spell") and t.fields.get("self_dest") == "library"
    atom = t.rules["spell"][0]
    assert atom[0] == "tutor" and atom[1] == "battlefield"
    g = _game()
    g.us.lib[:0] = [engine.card_for("Tasigur, the Golden Fang", "UB"), engine.card_for("Baleful Strix", "UB")]
    g.x_paid = 3
    g.run_atoms(g.us, g.op, [atom])
    assert [b["card"]["face"] for b in g.us.board] == ["Baleful Strix"]  # Tasigur's mana value is 6: too big


def test_an_optional_sacrifice_on_a_trigger_gates_what_follows():
    t = _forge("""Name:Test Soldier
ManaCost:2 B
Types:Creature Soldier
PT:3/3
T:Mode$ Attacks | ValidCard$ Card.Self | Execute$ TrigDraw
SVar:TrigDraw:AB$ Draw | Cost$ Sac<1/Creature.Other/another creature>""")
    atoms = t.rules["attack"]
    assert atoms[0][0] == "may_sac" and atoms[1][0] == "draw"
    g = _game()
    hand = len(g.us.hand)
    g.run_atoms(g.us, g.op, atoms)
    assert len(g.us.hand) == hand  # nothing to sacrifice: no card
    g.us.board.append(
        dict(
            card=dict(face="Saproling", creature=True, types=("Creature",), mv=0, p=1, tough=1),
            p=1,
            t=1,
            kw=set(),
            token=True,
            cmd=False,
            sick=False,
        )
    )
    g.run_atoms(g.us, g.op, atoms)
    assert len(g.us.hand) == hand + 1 and not g.us.board


def test_the_game_ends_the_moment_a_life_total_reaches_zero():
    g = _game()
    g.live = True
    with pytest.raises(engine.GameOver):
        g.op.life -= 25


def test_life_paid_to_cast_joins_the_cast_line_and_tokens_dying_together_share_one():
    g = engine.Game(
        {"cards": ["Island"] * 60, "commander": None, "ident": "UB"}, None, formats.profile("Standard"), 0, record=True
    )
    g.us.life -= 4
    g.tell(g.us, "casts", "Snuff Out", kind="cast")
    texts = [e["text"] for e in g.events]
    assert texts[-1].endswith("Snuff Out (paying 4 life)")
    assert not any(t.endswith("4 life") and "cast" not in t for t in texts)  # not logged twice
    sap = dict(face="Saproling", creature=True, types=("Creature",), mv=0, p=1, tough=1)
    for _ in range(3):
        g.op.board.append(dict(card=sap, p=1, t=1, kw=set(), token=True, cmd=False, sick=False))
    g.run_atoms(g.us, g.op, [("sweep", "destroy", forgemod.Filter("Creature"))])
    assert g.events[-1]["text"].endswith("3 Saproling tokens die") and not g.op.board


def test_one_loyalty_ability_a_turn_and_life_loss_this_turn_counts_for_kaito():
    env = dict(opp_lost_life=1)
    assert forgemod.evaluate("PlayerCountRegisteredOpponents$HasPropertyLostLifeThisTurn", {}, env) == 1
    g = _game()
    g.turn_id = 3
    g.op.life -= 2
    assert g.expr_env(g.us, None)["opp_lost_life"] == 1
    g.turn_id = 4
    assert g.expr_env(g.us, None)["opp_lost_life"] == 0


def test_wash_away_needs_its_cleave_cost_for_a_spell_cast_from_hand():
    t = _forge("""Name:Test Wash
ManaCost:U
Types:Instant
A:SP$ Counter | TargetType$ Spell | ValidTgts$ Card.!wasCastFromHand | SpellDescription$ narrow
A:SP$ Counter | Cost$ 1 U U | TargetType$ Spell | ValidTgts$ Card | PrecostDesc$ Cleave | SpellDescription$ wide""")
    k = t.fields["counter"]
    bears = _cards("Grizzly Bears")[0]
    assert engine.counter_alt(k, bears, None, True, [], ["U"]).get("cost") is None  # from the command zone: U is enough
    assert engine.counter_alt(k, bears, None, False, [], ["U"]) is None  # from hand, one Island: no cleave
    assert engine.counter_alt(k, bears, None, False, [], ["U", "U", "U"])["label"] == "cleave"


def test_cataclysm_keeps_one_of_each_type_for_each_player():
    t = _forge("""Name:Test Cataclysm
ManaCost:2 W W
Types:Sorcery
A:SP$ ChooseCard | Defined$ Player | ChooseEach$ Artifact & Creature & Enchantment & Land | SubAbility$ Sac
SVar:Sac:DB$ SacrificeAll | ValidCards$ Permanent.nonChosenCard""")
    atom = t.rules["spell"][0]
    assert atom == ("keep_one_each", ("Artifact", "Creature", "Enchantment", "Land"))
    g = _game()
    for name in ("Grizzly Bears", "Tasigur, the Golden Fang", "Baleful Strix"):
        g.op.board.append(_bf(name))
    island = engine.card_for("Island", "U")
    g.op.lands = [dict(info=island["land"][0], ready=0, name="Island", card=island) for _ in range(4)]
    g.run_atoms(g.us, g.op, [atom])
    kept = sorted(b["card"]["face"] for b in g.op.board)  # Baleful Strix is an artifact creature: it fills "artifact"
    assert kept == ["Baleful Strix", "Tasigur, the Golden Fang"] and len(g.op.lands) == 1
    assert len([c for c in g.op.gy if c["face"] == "Island"]) == 3


def test_a_lhurgoyf_grows_with_the_graveyards_and_keeps_its_other_bonuses():
    g = _game()
    g.enter(g.us, engine.card_for("Pyrogoyf", "R"), g.op)
    goyf = g.us.board[-1]
    p0 = goyf["p"]
    goyf["p"] += 2  # an Aura's +2/+2
    goyf["t"] += 2
    g.bury(g.op, engine.card_for("Lightning Bolt", "R"))  # an instant: a new card type
    assert goyf["p"] == p0 + 3 and goyf["t"] == p0 + 1 + 3


def test_a_mana_creature_that_paid_for_a_spell_is_tapped_and_cant_attack():
    g = _game()
    g.us.turn = 3
    g.enter(g.us, engine.card_for("Llanowar Elves", "G"), g.op)
    elf = g.us.board[-1]
    elf["sick"] = False
    assert "G" in g.us.sources()
    g.us.untapped = []  # everything spent this main phase
    g.us.tap_dorks()
    assert elf["tapped"] and "G" not in g.us.sources()


# ---------------------------------------------------------------- the phase-rs cross-check (2026-12-30)


def test_forge_counts_read_the_opponents_permanents_too():
    """Count$Valid read our board only, so every count of theirs was 0 and nothing flagged it."""
    island = engine.card_for("Island", "U")
    env = dict(board=[island] * 3, opp_board=[island] * 5)
    assert forgemod.evaluate("Count$Valid Land.YouCtrl", {}, env) == 3
    assert forgemod.evaluate("Count$Valid Land.OppCtrl", {}, env) == 5
    assert forgemod.evaluate("Count$Valid Land.TargetedPlayerCtrl", {}, env) == 5
    assert forgemod.evaluate("Count$Valid Land", {}, env) == 8  # no controller named: the whole battlefield
    big, small = engine.card_for("Tasigur, the Golden Fang", "UB"), engine.card_for("Baleful Strix", "UB")
    env = dict(board=[big], opp_board=[small])
    assert forgemod.evaluate("Count$Valid Creature.OppCtrl$GreatestCardManaCost", {}, env) == small["mv"]
    assert "unknown" not in env


def test_the_opponents_lands_reach_the_counts_a_card_reads():
    """Tithe's shape: a second search only if the targeted opponent controls more lands."""
    t = _forge(
        """Name:Test Tithe
ManaCost:W
Types:Instant
A:SP$ TargetOnly | ValidTgts$ Opponent | SubAbility$ One
SVar:One:DB$ ChangeZone | Origin$ Library | Destination$ Hand | ChangeType$ Island | SubAbility$ Two
SVar:Two:DB$ ChangeZone | Origin$ Library | Destination$ Hand | ChangeType$ Island | ConditionCheckSVar$ X
SVar:Theirs:Count$Valid Land.TargetedPlayerCtrl
SVar:Ours:Count$Valid Land.YouCtrl
SVar:X:SVar$Theirs/Minus.Ours"""
    )
    assert not t.unsupported
    island = engine.card_for("Island", "U")
    land = lambda: dict(info=island["land"][0], ready=0, name="Island", card=island)  # noqa: E731
    for theirs, found in ((5, 2), (2, 1)):
        g = _game()
        g.us.lands = [land() for _ in range(3)]
        g.op.lands = [land() for _ in range(theirs)]
        hand = len(g.us.hand)
        g.run_atoms(g.us, g.op, t.rules["spell"])
        assert len(g.us.hand) == hand + found, (theirs, found)


def test_an_exiled_card_its_owner_may_cast_back_is_named_not_given_away():
    """Soul Partition read as plain exile, with the owner's recast for {2} more never mentioned."""
    t = _forge(
        """Name:Test Partition
ManaCost:1 W
Types:Instant
A:SP$ ChangeZone | ValidTgts$ Permanent.nonLand | Origin$ Battlefield | Destination$ Exile | SubAbility$ Back
SVar:Back:DB$ Effect | Duration$ Permanent | StaticAbilities$ Recast | RememberObjects$ Remembered
SVar:Recast:Affected$ Card.IsRemembered | AffectedZone$ Exile | MayPlay$ True | MayPlayPlayer$ CardOwner"""
    )
    assert any(u.startswith("approx:") and "owner may cast" in u for u in t.unsupported)
    impulse = _forge(
        """Name:Test Impulse
ManaCost:1 R
Types:Sorcery
A:SP$ Dig | DigNum$ 1 | ChangeNum$ All | DestinationZone$ Exile | RememberChanged$ True | SubAbility$ Play
SVar:Play:DB$ Effect | StaticAbilities$ May | RememberObjects$ Remembered | ForgetOnMoved$ Exile
SVar:May:Mode$ Continuous | Affected$ Card.IsRemembered | AffectedZone$ Exile | MayPlay$ True"""
    )
    assert not any("owner may cast" in u for u in impulse.unsupported)  # our own impulse draw is unchanged


def test_tax_collectors_tax_lasts_until_its_controllers_next_turn():
    """Until our next turn: the rest of this turn and all of theirs, not their turn alone."""
    g = _statics_game()
    counter = engine.card_for("Counterspell", "U")
    base = engine.cost_of(g.op, counter)[0]
    g.tax_or_arrest(g.us, g.op, dict(engine.card_for("Grizzly Bears", "G"), face="Tax Collector"), None)
    assert engine.cost_of(g.op, counter)[0] == base + 1  # a response on our turn pays it
    g.turn_id += 1
    assert engine.cost_of(g.op, counter)[0] == base + 1  # their turn
    g.turn_id += 1
    assert engine.cost_of(g.op, counter)[0] == base  # our next turn: gone
