"""
How a player plays this turn: a posture chosen each turn from the game in front of it, not fixed for
the game. Playing Magic is fencing: the same list attacks one turn and parries the next.

A playstyle is two choices, set per run or per matchup, and written "position-pacing" (midrange-cautious).

Position: who we are in the matchup. It decides who attacks, blocks and wipes the board.

    aggro     always the beatdown: deploy and attack
    midrange  the role is read again every turn: attack when we're the beatdown, defend when we aren't
    control   never the beatdown: creatures stay home, sweepers wait for two, the late game is ours

Pacing: what we do with our mana.

    tapout    the best plays we can afford, every turn
    cautious  a threat goes down with an answer still up behind it, and mana stays up once it's there
    adaptive  each turn, score tapping out against keeping an answer or flash play up (the planner)

An answer is a counterspell, or instant removal that kills something their list plays. A free one (Force of
Will) needs no mana kept. Cautious waits at most MAX_WAIT turns for that: a threat held longer goes down
bare, and so does one we need because their board kills within three turns.

The names used through 3.2 still work (ALIASES). greedy and plan play the same games as before; hold,
control and adaptive map to the nearest pair and don't.

Postures (the position chooses one each turn):

    survive   their board kills us within two turns: mana is spent now
    control   a sweeper in hand, they're the creature deck and their board is worth at least ours
    protect   we're the control and have a threat that wins on its own
    defend    we're the control without one: creatures stay home unless attacking costs no defence
    race      we're the beatdown: everything in, attack

Role comes first (Mike Flores, "Who's the Beatdown?", docs/strategy-lens.md): the player whose board
kills first is the beatdown, the other is the control, rechecked every turn. With no clock on either side
the lists decide: the one with more creature damage per card is the beatdown.

The fundamental turn, for a control deck or a midrange list played as one (Phill, 2026-12-22): the turn
we untap with our threat on the board. Before it, a threat goes down only with one piece of protection
still up, or when it has to. The games record that turn (us_ft) so a report can show when it comes.

Threat assessment is the other half. A threat's worth isn't its size: Sheoldred wins a game on her own,
draining two a draw behind a 4/5 body; Malcolm needs a second threat beside him. threat_profile reads
what a permanent does each turn (combat damage, drain, cards) and whether that wins unanswered.

What each posture changes: control holds creatures the sweeper would kill and wipes for two or more;
defend keeps attackers home; every posture but race takes even trades on blocks.
"""

import math
from collections import namedtuple

from mtg_data.sim import engine

POSITIONS = {
    "aggro": "You're the beatdown every turn: deploy and attack.",
    "midrange": "Decides each turn: attack when you're ahead on the race, defend when you aren't.",
    "control": "Defends: creatures stay home, sweepers wait for two or more.",
}
PACINGS = {
    "tapout": "Spends its mana on the best plays every turn.",
    "cautious": "Plays a threat with a counterspell or removal still up. Waits up to 2 turns for that.",
    "adaptive": "Each turn, weighs tapping out against keeping an answer up.",
}
PLAYSTYLES = tuple(f"{p}-{q}" for p in POSITIONS for q in PACINGS)
DEFAULT = "aggro-tapout"
ALIASES = {
    "greedy": "aggro-tapout",
    "hold": "aggro-cautious",
    "plan": "aggro-adaptive",
    "control": "control-tapout",
    "adaptive": "midrange-cautious",
}
POSTURES = ("survive", "control", "protect", "defend", "race")
MAX_WAIT = 2  # turns a cautious player holds a castable threat for want of an answer behind it
ROLES = ("beatdown", "control")

WINS_ALONE_TURNS = 4  # a threat that kills from 20 in this many turns unanswered wins on its own
CREATURE_DECK = 0.30  # share of an opponent's nonland cards that are creatures for "the creature deck"


# ------------------------------------------------------------------ how the opponents are piloted (4.0.0)
#
# Style is a playstyle plus three habits pilots of these decks show in coverage and primers
# (docs/opponent-playstyles.md has the evidence, deck by deck):
#
#   patience   turns a key spell (the commander, a planeswalker, a threat of 3+ mana) waits while we have
#              mana up for a counterspell our list plays. It's cast at once when we tap out. Free counters
#              (Force of Will, Subtlety) aren't played around, and a player who is behind waits for nothing.
#   guard      once a threat is down, mana for a protection spell in hand stays up (Tifa, Light-Paws)
#   hold_back  creatures on the board after which the rest stay in hand against a list with sweepers
Style = namedtuple("Style", "position pacing patience guard hold_back")
COUNTER_ODDS = 0.35  # chance we hold a castable counterspell from which a patient pilot waits
KEY_MV = 3
SWEEPERS = 2  # sweepers in the other list that make a creature deck hold back

OPPONENTS = {
    "Aragorn, King of Gondor": Style("midrange", "adaptive", 1, False, 3),
    "Asmoranomardicadaistinaculdacar": Style("aggro", "tapout", 0, False, 3),
    "Atraxa, Grand Unifier": Style("control", "adaptive", 2, False, None),
    "Brigid, Clachan's Heart": Style("midrange", "tapout", 1, False, 3),
    "Cloud, Midgar Mercenary": Style("aggro", "tapout", 0, False, 3),
    "Deadpool, Trading Card": Style("aggro", "tapout", 0, False, 3),
    "Glarb, Calamity's Augur": Style("midrange", "adaptive", 1, False, None),
    "Light-Paws, Emperor's Voice": Style("aggro", "tapout", 1, True, None),
    "Phelia, Exuberant Shepherd": Style("aggro", "tapout", 0, False, 2),
    "Quintorius, History Chaser": Style("control", "tapout", 1, False, None),
    "Satya, Aetherflux Genius": Style("midrange", "adaptive", 1, False, 3),
    "Slimefoot and Squee": Style("midrange", "tapout", 0, False, 3),
    "Terra, Magical Adept": Style("midrange", "tapout", 0, False, 3),
    "Tifa Lockhart": Style("aggro", "tapout", 1, True, None),
}


def pilot(commander, cards):
    """The Style for an opponent: OPPONENTS by commander, else read off the list (card dicts, lands included):
    how many counterspells, sweepers, creatures and protection spells it plays, and what its creatures cost. Cheap
    creatures make a beatdown deck however few there are (Izzet Prowess has 11); a deck whose creatures cost 4 and 5
    is trading until they land, however many there are."""
    if commander in OPPONENTS:
        return OPPONENTS[commander]
    spells = [c for c in cards if not c["land"]]
    if not spells:
        return Style("aggro", "tapout", 0, False, None)
    n = len(spells)
    share = lambda f: sum(1 for c in spells if f(c)) / n  # noqa: E731
    counters = share(lambda c: "counter" in c["roles"])
    creatures = share(lambda c: c["creature"])
    sweepers = share(lambda c: "sweeper" in c["roles"])
    guard = share(lambda c: c["instant"] and "protect" in c["roles"])
    costs = [c["mv"] for c in spells if c["creature"]]
    cost = sum(costs) / len(costs) if costs else 0
    if creatures < 0.25 and (counters >= 0.2 or sweepers >= 0.03):
        position = "control"
    elif counters >= 0.1 or cost >= 3.5 or creatures < 0.25 or (creatures < 0.4 and cost > 2):
        position = "midrange"
    else:
        position = "aggro"
    return Style(
        position,
        "adaptive" if counters >= 0.1 else "tapout",
        0 if position == "aggro" else 1,
        guard >= 0.06,
        3 if creatures >= 0.4 else None,
    )


def describe(style):
    """A Style in words, for the page: 'Midrange, Adaptive; waits 1 turn for you to tap out'."""
    bits = []
    if style.patience:
        bits.append(f"waits up to {style.patience} turn{'s' if style.patience > 1 else ''} for you to tap out")
    if style.guard:
        bits.append("keeps protection up")
    if style.hold_back:
        bits.append(f"holds creatures past {style.hold_back} if you play sweepers")
    return "; ".join([label(f"{style.position}-{style.pacing}"), *bits])


def playstyle(name):
    """The playstyle's full name, from it or a name used through 3.2. ValueError when it's neither."""
    key = str(name or "").strip().lower()
    key = ALIASES.get(key, key)
    if key not in PLAYSTYLES:
        raise ValueError(f"playstyle must be one of {', '.join(PLAYSTYLES)}, got {name!r}")
    return key


def label(name):
    """'midrange-cautious' -> 'Midrange, Cautious'."""
    return ", ".join(x.capitalize() for x in playstyle(name).split("-"))


def threat_profile(g, P, b):
    """What board entry b does for P each turn: dict(clock, drain, cards, wins_alone)."""
    c = b["card"]
    sp = engine.SPECIAL.get(c["face"], {})
    au = engine.AUTO.get(c["face"], {})
    opp = g.other(P)
    clock = 0.0
    if c["creature"] and b["p"] > 0:
        clock = b["p"] * (2 if "Double strike" in b["kw"] else 1)
        blockers = [x for x in opp.board if x["card"]["creature"]]
        if blockers and g.attack_outcome(P, b, blockers)[0] != "hits":
            clock *= 0.25  # it can't get through today; it still threatens to
    drain = float(sp.get("drain_on_draw", 0))  # Sheoldred: their draw step, at least
    drain += sum(a[1] for a in au.get("upkeep", ()) if a[0] in ("burn", "drain") and isinstance(a[1], int))
    cards = float(sp.get("hit_draw", 0) + sp.get("tap_draw", 0))
    cards += sum(a[1] for a in au.get("upkeep", ()) if a[0] == "draw" and isinstance(a[1], int))
    if c["pw"] and au.get("loyalty"):
        cards += 0.5  # a loyalty ability a turn
    per_turn = clock + drain
    wins = per_turn > 0 and math.ceil(20 / per_turn) <= WINS_ALONE_TURNS
    wins = wins or (drain >= 2) or (cards >= 1 and c["creature"] and b["t"] >= 4)
    return dict(clock=clock, drain=drain, cards=cards, wins_alone=bool(wins))


def clock_turns(g, P):
    """Turns P's board needs to kill the other player unanswered (99 when it never does)."""
    opp = g.other(P)
    per = sum(threat_profile(g, P, b)["clock"] + threat_profile(g, P, b)["drain"] for b in P.board)
    return math.ceil(max(opp.life, 1) / per) if per > 0 else 99


def creature_deck(P):
    """Is P the creature deck: by its list, as a player who knows the archetype would."""
    cards = [x for x in P.lib + P.hand if not x["land"]] + [b["card"] for b in P.board if not b["token"]]
    if not cards:
        return False
    return sum(1 for x in cards if x["creature"]) / len(cards) >= CREATURE_DECK


def sweeper_ready(g, P):
    """A sweeper P can cast this turn or next."""
    n = len(P.sources()) + 1
    return any("sweeper" in c["roles"] and c["mv"] <= n for c in P.hand)


def board_value(P):
    return sum(
        engine.board_worth(b) if not b["token"] else b["p"] + 0.5 * b["t"]
        for b in P.board
        if b["card"]["creature"]
    )


def pressure(P):
    """Creature damage per nonland card in P's list: how much of it is built to attack."""
    cards = [x for x in P.lib + P.hand if not x["land"]] + [b["card"] for b in P.board if not b["token"]]
    if not cards:
        return 0.0
    return sum((x["p"] or 0) for x in cards if x["creature"]) / len(cards)


def role(g, P):
    """'beatdown' or 'control' for P this turn: whoever kills first is the beatdown; with no clock on either
    side (or an even race), the list with more creature damage per card."""
    opp = g.other(P)
    ours, theirs = clock_turns(g, P), clock_turns(g, opp)
    if ours != theirs:
        return "beatdown" if ours < theirs else "control"
    return "beatdown" if pressure(P) > pressure(opp) else "control"


def posture(g, P, position):
    """The posture P takes this turn from its position."""
    if position == "aggro":
        P.role = "beatdown"
        return "race"
    opp = g.other(P)
    if clock_turns(g, opp) <= 2:
        return "survive"
    theirs = [b for b in opp.board if b["card"]["creature"]]
    if sweeper_ready(g, P) and creature_deck(opp) and theirs and board_value(opp) >= board_value(P):
        return "control"  # something to wipe, and our own board isn't the bigger loss
    P.role = "control" if position == "control" else role(g, P)
    if P.role == "beatdown":
        return "race"
    if any(threat_profile(g, P, b)["wins_alone"] for b in P.board):
        return "protect"
    return "defend"


def sweeper_kills(P, c):
    """Would a sweeper P holds kill creature card c once it's down? Damage sweepers by toughness."""
    for k in P.hand:
        if "sweeper" not in k["roles"] or k is c:
            continue
        sw = k.get("sweep")
        if k["face"] == "Toxic Deluge" or "Destroy all creatures" in k.get("text", "") or (sw and sw[0] == "sweep"):
            return True
        if sw and isinstance(sw[1], int):
            return (c["tough"] or 0) <= sw[1]
        return True
    return False
