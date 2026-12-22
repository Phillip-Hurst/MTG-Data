"""
How a player plays this turn: a posture chosen each turn from the game in front of it, not fixed for
the game. Playing Magic is fencing: the same list attacks one turn and parries the next.

Playstyles are what a run is set to, per matchup:

    greedy    tap out every turn (the default through 3.1)
    hold      keep counter mana up once a threat is down
    plan      weigh each cast against holding an answer for their next turn (the planner)
    control   with a sweeper in hand against a creature board: hold back what it would kill, wipe for 2+
    adaptive  choose a posture every turn, below

Postures (adaptive chooses one each turn; control is adaptive with only the control posture):

    survive   their board kills us within two turns: answers and blockers first
    control   a sweeper in hand, they're the creature deck and their board is worth at least ours
    protect   we're the control and have a threat that wins on its own: keep answers up for theirs
    defend    we're the control without one: creatures stay home unless attacking costs no defence,
              and a threat goes down with one answer still up, unless their clock forces it
    race      we're the beatdown: everything in, attack, as greedy does
    develop   nothing pressing (control playstyle): deploy, as greedy does

Role comes first (Mike Flores, "Who's the Beatdown?", docs/strategy-lens.md): the player whose board
kills first is the beatdown, the other is the control, rechecked every turn. With no clock on either side
the lists decide: the one with more creature damage per card is the beatdown.

The fundamental turn, for a control deck or a midrange list played as one (Phill, 2026-12-22): the turn
we untap with our threat on the board. Before it, a threat goes down only with one piece of protection
still up, or when it has to. The games record that turn (us_ft) so a report can show when it comes.

Threat assessment is the other half. A threat's worth isn't its size: Sheoldred wins a game on her own,
draining two a draw behind a 4/5 body; Malcolm needs a second threat beside him. threat_profile reads
what a permanent does each turn (combat damage, drain, cards) and whether that wins unanswered.

What each posture changes today: control holds creatures the sweeper would kill and wipes for two or
more; protect keeps answers up like hold. survive, race and develop play as greedy and are recorded, so
a report shows how often a list is in each; they get behaviours of their own next.
"""

import math

from mtg_data.sim import engine

PLAYSTYLES = ("greedy", "hold", "plan", "control", "adaptive")
POSTURES = ("survive", "control", "protect", "defend", "race", "develop")
ROLES = ("beatdown", "control")

WINS_ALONE_TURNS = 4  # a threat that kills from 20 in this many turns unanswered wins on its own
CREATURE_DECK = 0.30  # share of an opponent's nonland cards that are creatures for "the creature deck"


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
        engine.threat_value(b["card"], b["cmd"]) if not b["token"] else b["p"] + 0.5 * b["t"]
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


def posture(g, P, style):
    """The posture P takes this turn under playstyle `style`."""
    if style not in ("control", "adaptive"):
        return "develop"
    opp = g.other(P)
    if style == "adaptive" and clock_turns(g, opp) <= 2:
        return "survive"
    theirs = [b for b in opp.board if b["card"]["creature"]]
    if sweeper_ready(g, P) and creature_deck(opp) and theirs and board_value(opp) >= board_value(P):
        return "control"  # something to wipe, and our own board isn't the bigger loss
    if style == "control":
        return "develop"
    P.role = role(g, P)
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
