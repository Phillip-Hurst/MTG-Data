"""
4.0.0: cards whose value is a line of play of its own, finished for the Kefka list: Cori-Steel Cutter's Monks, Kaito's
ninjutsu and his turn as a creature, Kefka's other face, Dauthi Voidwalker's free spell, Psychic Frog's discards,
Nethergoyf's escape, Murktide Regent's counters, The Soul Stone, The Theorist's last ability.

CARDS goes into staples.CARDS, which sets the cards up. ATOMS are the effects added here: the method that plays each, and
the one that says what it's worth now. engine.Game mixes Signatures in.
"""

from mtg_data.sim import forge as forgemod
from mtg_data.sim import staples

CUTTER = "Cori-Steel Cutter"
KAITO = "Kaito, Bane of Nightmares"
KEFKA = "Kefka, Court Mage"
RULER = "Kefka, Ruler of Ruin"
VOIDWALKER = "Dauthi Voidwalker"
FROG = "Psychic Frog"
NETHERGOYF = "Nethergoyf"
MURKTIDE = "Murktide Regent"
STONE = "The Soul Stone"
THEORIST = "The Theorist, Jace Beleren"

CARDS = {
    CUTTER: {"rules": {"second_spell": [("monk",)]}},
    KAITO: {"loyalty": {1: [("ninja_emblem",)], -2: [("stun_two",)]}},
    VOIDWALKER: {"main": "voidwalker"},
    NETHERGOYF: {"set": {"escape": ((2, ["B"]), 2), "escape_types": 4}},
    MURKTIDE: {},
    THEORIST: {"loyalty": {-6: [("draw", 3), ("grow_all",)]}},
}
staples.CARDS.update(CARDS)

ATOMS = {
    "monk": ("monk", "monk_worth"),
    "ninja_emblem": ("ninja_emblem", "ninja_worth"),
    "stun_two": ("stun_two", "stun_worth"),
    "grow_all": ("grow_all", "grow_worth"),
}


def escape_set(cards, need, worth):
    """The cheapest of cards to exile with need card types among them, or None."""
    have, out, left = set(), [], list(cards)
    while len(have) < need:
        best = max(left, key=lambda c: len(set(c["types"]) - have) - 0.25 * worth(c), default=None)
        if best is not None and not set(best["types"]) - have:  # dear, but the only one with a new type
            best = max(left, key=lambda c: (len(set(c["types"]) - have), -worth(c)))
        if best is None or not set(best["types"]) - have:
            return None
        have |= set(best["types"])
        out.append(best)
        left = [c for c in left if c is not best]
    for c in list(out):  # one picked early may not be needed any more
        rest = [x for x in out if x is not c]
        if len({t for x in rest for t in x["types"]}) >= need:
            out = rest
    return out


class Signatures:
    """Mixed into engine.Game."""

    # ---- hooks the engine calls
    def signature_first(s, P, opp):
        """Before anything is cast in main phase 1: abilities that want the whole turn's mana."""
        s.kefka_transform(P, opp)
        s.harness(P, opp)

    def before_combat(s, A, D):
        s.kaito_up(A)
        s.frog_before(A, D)

    def blocks_made(s, A, D, plan):
        s.ninjutsu(A, D, plan)
        s.frog_after_blocks(A, D, plan)

    # ---- Cori-Steel Cutter: the second spell each turn makes a 1/1 Monk with prowess, and the Cutter may go on it
    def monk(s, P, opp, src):
        b = s.token(P, 1, 1, (), "Monk", ("W",))
        b["prowess"] = True
        if src is not None and src in P.board:
            on = src.get("attached")
            if on is None or on.get("tapped") or s.body_worth(on) <= 3.5:  # it gives haste: the Monk attacks this turn
                s.attach(P, src, b)

    def monk_worth(s, P, opp):
        return 2.0

    def prowess(s, P):
        """A noncreature spell pumps P's prowess tokens."""
        for b in list(P.board):
            if b.get("prowess") and not s.phased(P, b):
                s.pump(P, b, 1, 1)

    # ---- Kaito, Bane of Nightmares
    def ninja_emblem(s, P, opp, src):
        P.ninjas += 1
        s.tell(P, "gets", 'an emblem: "Ninjas you control get +1/+1"', kind="ability")
        for b in P.board:
            if b["card"]["creature"] and "Ninja" in (b["card"].get("sub") or ()):
                b["p"], b["t"] = b["p"] + 1, b["t"] + 1

    def ninja_worth(s, P, opp):
        return 0.8  # less than the 0's card when they've lost life, more than its surveil alone

    def stun_two(s, P, opp, src):
        c = src["card"] if src is not None else dict(face=KAITO, colors=("U", "B"))
        w = s.lock_target(opp, c)
        if w is not None:
            w["tapped"] = True
            w["stun"] = w.get("stun", 0) + 2
            s.tell_card(P, KAITO, "taps and stuns", s.whose(opp, False, w["card"]["face"]), w["card"]["face"], kind="trigger")  # fmt: skip

    def stun_worth(s, P, opp):
        w = s.lock_target(opp, dict(face=KAITO, colors=("U", "B")))
        return 0 if w is None else 0.8 * s.body_worth(w)

    def kaito_up(s, P):
        """On our turn, with loyalty on him, he's a 3/4 Ninja creature with hexproof, and not a planeswalker."""
        for b in P.board:
            if b["card"]["face"] == KAITO and b["card"]["pw"] and (b.get("loyalty") or 0) > 0 and not s.phased(P, b):
                old = b["card"]
                n = P.ninjas + (b.get("counters") or {}).get("P1P1", 0)
                b["card"] = dict(
                    old, creature=True, pw=False, types=("Creature",), sub=("Ninja",), p=3, tough=4, orig=old
                )
                b["ninja"] = (b["p"], b["t"], b["kw"])
                b["p"], b["t"], b["kw"] = 3 + n, 4 + n, set(b["kw"]) | {"Hexproof"}

    def kaito_down(s, P):
        """He's a planeswalker again once combat is done: nothing after it asks for the creature."""
        for b in P.board:
            was = b.pop("ninja", None)
            if was is not None and b["card"]["face"] == KAITO and b["card"].get("orig"):
                b["card"] = b["card"]["orig"]
                b["p"], b["t"], b["kw"] = was
                b.pop("eot", None)

    def ninja_swap(s, P, b):
        """Is b a creature we'd return to hand for Kaito? Nothing dear to recast, or grown, or not ours."""
        return (
            b["card"]["creature"]
            and not b["token"]
            and not b["cmd"]
            and not b.get("ninja")
            and b.get("owner", P) is P
            and not (b.get("counters") or {}).get("P1P1")
            and not b.get("worn")
            and b.get("manland") is None
            and b["card"]["mv"] <= 3
            and b["p"] <= 3 + P.ninjas
        )

    def hold_for_ninjutsu(s, P, opp, srcs):
        """Kaito waits for combat when an attacker might get through and {1}{U}{B} is there: the mana to keep, or None. Main
        phase 2 casts him if it didn't happen."""
        if not any(c["face"] == KAITO for c in P.hand):
            return None
        r = E.can_pay(srcs, 1, ["U", "B"], False, P.life, P.floor)
        if not r:
            return None
        blockers = [b for b in opp.board if b["card"]["creature"] and not b.get("tapped") and not s.phased(opp, b)]
        for b in P.board:
            if b["sick"] or b.get("tapped") or b["p"] <= 0 or s.phased(P, b) or not s.ninja_swap(P, b):
                continue
            if not E.kw_has(b, "defender") and s.attack_outcome(P, b, blockers)[0] == "hits":
                return r
        return None

    def ninjutsu(s, A, D, plan):
        """An unblocked attacker goes back to hand, and Kaito takes its place, tapped and attacking."""
        k = next((c for c in A.hand if c["face"] == KAITO), None)
        r = E.can_pay(A.untapped, 1, ["U", "B"], False, A.life, A.floor) if k is not None else None
        rows = [row for row in plan if row[1] == "hits" and s.ninja_swap(A, row[0])] if r else []
        if not rows or any(b["card"]["face"] == KAITO for b in A.board):  # the legend rule
            return
        again = lambda b: 2 * len(E.AUTO.get(b["card"]["face"], {}).get("etb", ()))  # Baleful Strix draws again
        row = min(rows, key=lambda q: q[0]["p"] + 0.5 * q[0]["card"]["mv"] - again(q[0]))
        a = row[0]
        s.pay_mana(A, r)
        A.hand.remove(k)
        s.tell(A, "uses ninjutsu:", E._face(a), "returns to hand and Kaito attacks in its place", kind="ability")
        s.kill(A, a, bounce=True)
        s.enter(A, k, D)
        A.stats["ninjutsu"] += 1
        s.kaito_up(A)
        b = next((b for b in A.board if b["card"].get("orig") is k), None)
        if b is None:
            plan[:] = [q for q in plan if q is not row]
            return
        b["tapped"], b["attacking"] = True, s.turn_id
        row[0] = b

    # ---- Kefka, Court Mage // Kefka, Ruler of Ruin
    def kefka_transform(s, P, opp):
        """{8}, at sorcery speed: the opponent sacrifices a permanent of their choice, and Kefka turns over."""
        b = next((b for b in P.board if b["card"]["face"] == KEFKA and not s.phased(P, b)), None)
        r = E.can_pay(P.untapped, 8, [], False, P.life, P.floor) if b is not None else None
        if not r or E.activation_blocked(P, b):
            return
        s.pay_mana(P, r)
        P.stats["kefka_transformed"] += 1
        s.tell(
            P, "pays {8}:", s.name_of(opp), s.v(opp, "sacrifices"), "a permanent and Kefka transforms", kind="ability"
        )
        s.sacrifice_least(opp)
        if b not in P.board:
            return
        old = b["card"]
        kw = set(old["kw"]) | {"Flying"}
        b["card"] = dict(old, face=RULER, sub=("Avatar", "Wizard"), p=5, tough=7, kw=kw, orig=old)
        b["p"], b["t"], b["kw"] = b["p"] + 1, b["t"] + 2, set(b["kw"]) | {"Flying"}
        s.ruler = P
        s.tell_card(P, KEFKA, "becomes", RULER, f"({b['p']}/{b['t']} flying)", kind="trigger")

    def sacrifice_least(s, V):
        """V sacrifices the permanent it misses least: a token or a spent card, or a land once it has plenty."""
        w = min((x for x in V.board if not s.phased(V, x) and x.get("manland") is None), key=s.body_worth, default=None)
        lands = [l for l in V.lands if l.get("card") is not None]
        if lands and (w is None or len(V.lands) > 5 and s.body_worth(w) > 1.5):
            l = min(lands, key=lambda l: len(l["info"]["c"]))
            V.lands.remove(l)
            s.tell(V, "sacrifices", l["name"], kind="leaves")
            s.bury(V, l["card"])
        elif w is not None:
            s.kill(V, w, why="is sacrificed")

    def has_ruler(s, P):
        return any(b["card"]["face"] == RULER and not s.phased(P, b) for b in P.board)

    def life_lost(s, V, n):
        """V lost n life. In the turn of an opponent with Kefka, Ruler of Ruin, that player draws as many cards."""
        P = s.ruler
        if s.active is P and V is not P and s.has_ruler(P):
            src, s._src = s._src, RULER
            P.draw(n, V)
            s._src = src

    # ---- Dauthi Voidwalker
    def voidwalker(s, P, opp, b, late):
        """{T}, sacrifice it: play a card it exiled from the opponent, free. Used when that card is worth a good deal more than
        the Voidwalker's own three damage a turn."""
        if late or b["sick"] or b.get("tapped") or not opp.void:
            return
        if any(a[0] == "hand_only" and X is not P for a, _b, X in E.statics(P)):
            return
        pool = [c for c in opp.void if any(c is x for x in opp.exile)]
        best = max(((s.free_worth(P, opp, c), -i) for i, c in enumerate(pool)), default=None)
        if best is None or best[0] < E.threat_value(b["card"]) + 2.5:
            return
        c = pool[-best[1]]
        P.stats["voidwalker_plays"] += 1
        s.kill(P, b, why="is sacrificed")
        opp.exile.remove(c)
        opp.void = [x for x in opp.void if x is not c]
        s.tell(P, "casts", c["face"], "without paying for it, with Dauthi Voidwalker", kind="cast")
        s.on_cast(P, c, opp)
        if s.fight(P, c, False, best[0]) is not None:
            s.bury(opp, c)
            return
        if not c["inst_sorc"]:
            s.enter(P, c, opp)
            for x in P.board:
                if x["card"] is c:
                    x["owner"] = opp
            return
        s.resolve(P, c, opp)
        for zone in (P.gy, P.exile):  # it belongs to them
            if any(x is c for x in zone):
                zone.remove(c)
                s.bury(opp, c) if zone is P.gy else opp.exile.append(c)
                break

    def free_worth(s, P, opp, c):
        """What c is worth to P cast now for nothing. A land, or a spell with X (it's 0), never earns the Voidwalker."""
        if (
            c["land"]
            or c is opp.cmd
            or E.locked_out(P, c)
            or any(c.get(k) for k in ("x_spell", "x_creature", "sac_unless_escaped", "one_shot", "mox_diamond", "ritual"))
            or c.get("ramp") and not c["creature"]
            or "Aura" in (c.get("sub") or ())
            or E.SPECIAL.get(c["face"], {}).get("sac_unless_escaped")
        ):  # fmt: skip
            return 0
        if not c["inst_sorc"]:
            return E.threat_value(c) + 1.5 * len(E.AUTO.get(c["face"], {}).get("etb", ()))
        if c["roles"] & {"counter", "sweeper", "pump", "protect"} or s.suicidal(P, c) or s.does_nothing(P, opp, c):
            return 0
        if "removal" in c["roles"]:
            t = s.removal_target(P, opp, c)
            return 0 if t is None else s.body_worth(t)
        return min(9.0, s.mode_value(P, opp, E.AUTO.get(c["face"], {}).get("spell", ())))

    # ---- Psychic Frog
    def frog_before(s, P, opp):
        """Before attackers: spare lands become counters, and three graveyard cards buy flying when that gets it through."""
        for b in P.board:
            if b["card"]["face"] != FROG or s.phased(P, b):
                continue
            big = any(x["face"] in (KEFKA, STONE) for x in [y["card"] for y in P.board] + P.rock_cards)
            fodder = 1 if any(x["card"]["face"] == KEFKA for x in P.board) else 0  # Kefka's own discard wants one
            dead = [c for c in P.hand if c["land"] and not c.get("cycling") and c["face"] not in staples.CHANNEL]
            for c in dead[: max(0, len(dead) - fodder)] if len(P.lands) >= (8 if big else 6) else ():
                s.frog_eats(P, b, c)
            if b["sick"] or b.get("tapped") or "Flying" in b["kw"]:
                continue
            blockers = [x for x in opp.board if x["card"]["creature"] and not x.get("tapped") and not s.phased(opp, x)]
            if s.attack_outcome(P, b, blockers)[0] == "hits":
                continue
            fly = dict(b, kw=set(b["kw"]) | {"Flying"})
            if s.attack_outcome(P, fly, blockers)[0] != "hits":
                continue
            gone = s.frog_fuel(P)
            if gone is None:
                continue
            P.gy = [c for c in P.gy if not any(c is x for x in gone)]
            P.exile += gone
            s.left_gy(P)
            s.refresh_goyfs()
            e = b.setdefault("eot", [0, 0, set()])
            b["kw"], e[2] = set(b["kw"]) | {"Flying"}, set(e[2]) | {"Flying"}
            P.stats["frog_flights"] += 1
            s.tell(
                P,
                "exiles",
                E._names([c["face"] for c in gone]),
                "from the graveyard: Psychic Frog flies",
                kind="ability",
            )

    def frog_fuel(s, P):
        """Three graveyard cards the deck won't miss, or None: cards with a use there stay, and so does what a Goyf counts."""
        want = any(c["face"] in (MURKTIDE, NETHERGOYF) for c in P.hand + P.gy)  # delve and escape need them too
        if len(P.gy) < (7 if want else 3):
            return None
        dear = lambda c: (
            (E.threat_value(c) if c["creature"] else 0) + 3 * bool(c.get("escape") or c.get("flashback_cost"))
        )
        gone = sorted(P.gy, key=dear)[:3]
        if any(E.SPECIAL.get(b["card"]["face"], {}).get("goyf") for b in P.board):
            rest = [c for c in P.gy if not any(c is x for x in gone)]
            if {t for c in P.gy for t in c["types"]} != {t for c in rest for t in c["types"]}:
                return None
        return gone if sum(map(dear, gone)) < 9 else None

    def frog_eats(s, P, b, c):
        P.hand.remove(c)
        P.stats["frog_discards"] += 1
        s.tell(P, "discards", c["face"], "to Psychic Frog", kind="discard")
        if not s.madness(P, c):
            s.bury(P, c)
        s.discarded(P, c)
        if b in P.board:
            s.grow(P, b, 1)

    def frog_worth(s, b):
        return s.body_worth(b) + 1.5 * (b.get("counters") or {}).get("P1P1", 0)

    def spare_cards(s, P):
        """P's hand, what it would discard first at the front."""
        return sorted((c for c in P.hand if c is not P.cmd), key=lambda c: s.discard_value(P, c))

    def frog_after_blocks(s, A, D, plan):
        """After blocks: discard for lethal, or up to two cheap cards to win the Frog's fight, on either side."""
        power = lambda b: b["p"] * (2 if E.kw_has(b, "double strike") else 1)
        for row in plan:
            a, how, blk, _through = row
            if how == "hits" and a["card"]["face"] == FROG and not any(w["card"]["pw"] for w in D.board):
                hand = s.spare_cards(A)
                short = D.life - sum(power(q[0]) if q[1] == "hits" else q[3] for q in plan)
                if 0 < short <= len(hand):
                    for c in hand[:short]:
                        s.frog_eats(A, a, c)
            elif how in ("blocked", "trade", "chump") and blk is not None:
                if (
                    a["card"]["face"] == FROG
                    and s.frog_fights(A, a, blk, True)
                    or blk["card"]["face"] == FROG
                    and s.frog_fights(D, blk, a, False)
                ):
                    row[3] = E.exchange(a, blk)[2]

    def frog_fights(s, P, me, foe, attacking):
        """Discard one or two cards when they turn the fight, so the Frog lives and the other creature dies, and what that
        saves is worth the cards."""
        pair = lambda b: (b, foe) if attacking else (foe, b)
        i = 0 if attacking else 1
        now = E.exchange(*pair(me))
        if not now[i] and now[1 - i]:
            return False  # it wins already
        hand = s.spare_cards(P)
        gain = s.frog_worth(me) * now[i] + s.body_worth(foe) * (not now[1 - i])  # what the fight costs or misses now
        for n in range(1, min(2, len(hand)) + 1):
            if sum(max(0, s.discard_value(P, c)) for c in hand[:n]) > gain + 1.5 * n:
                return False
            then = E.exchange(*pair(dict(me, p=me["p"] + n, t=me["t"] + n)))
            if not then[i] and then[1 - i]:
                for c in hand[:n]:
                    s.frog_eats(P, me, c)
                return True
        return False

    def frog_survives(s, V, b, src):
        """Damage that would kill the Frog: discard one or two cheap cards in response, and it lives."""
        rm = src.get("removal") or {}
        if b["card"]["face"] != FROG or rm.get("kind") != "damage" or rm.get("divided"):
            return False
        n = s.val(rm.get("n", 99), s.other(V), src) - b["t"] + 1
        hand = s.spare_cards(V)
        if (
            not 0 < n <= min(2, len(hand)) or sum(max(0, s.discard_value(V, c)) for c in hand[:n]) > s.frog_worth(b) + 4
        ):  # their spell is spent too
            return False
        for c in hand[:n]:
            s.frog_eats(V, b, c)
        return True

    def frog_cleanup(s, P):
        """More than seven cards: the extra ones are counters on the Frog, not cleanup discards."""
        b = next((b for b in P.board if b["card"]["face"] == FROG and not s.phased(P, b)), None)
        while b is not None and len(P.hand) > 7:
            s.frog_eats(P, b, s.spare_cards(P)[0])

    # ---- Nethergoyf: escape {2}{B}, exiling other cards with four card types among them
    def escape_pick(s, P, c):
        """The cards to exile, or None. Its size is the types left behind, so it waits until there are two."""
        rest = [x for x in P.gy if x is not c]
        dear = lambda x: (
            (E.threat_value(x) if x["creature"] else 0) + 3 * bool(x.get("escape") or x.get("flashback_cost"))
        )
        gone = escape_set(rest, c["escape_types"], dear)
        if gone is None:
            return None
        left = {t for x in rest if not any(x is y for y in gone) for t in x["types"]}
        return gone if len(left) >= 2 else None

    # ---- Murktide Regent
    def murktide(s, P):
        """Cards left P's graveyard: a +1/+1 counter for each instant or sorcery card among them."""
        gone = [c for c in P.gy_spells if not any(c is x for x in P.gy)]
        if not gone:
            return
        P.gy_spells = [c for c in P.gy_spells if not any(c is x for x in gone)]
        for b in P.board:
            if b["card"]["face"] == MURKTIDE and not s.phased(P, b):
                s.grow(P, b, len(gone))

    # ---- The Soul Stone (a mana rock: it's among P.rock_cards)
    def harness(s, P, opp):
        """{6}{B}, tap it, exile a creature of ours: from then on a creature card comes back each upkeep."""
        stone = next((c for c in P.rock_cards if c["face"] == STONE), None)
        if stone is None or P.harnessed is stone or "B" not in P.untapped:
            return
        back = max((E.threat_value(c) for c in P.gy if c["creature"]), default=0)
        pool = [
            b for b in P.board if b["card"]["creature"] and not b["cmd"] and not s.phased(P, b) and not s.leaving(b)
        ]
        fodder = min(pool, key=s.body_worth, default=None)
        if fodder is None or back < 4 or s.body_worth(fodder) >= back:
            return
        left = list(P.untapped)
        left.remove("B")  # the Stone's own mana: it taps
        r = E.can_pay(left, 6, ["B"], False, P.life, P.floor)
        if not r:
            return
        P.untapped = left
        s.pay_mana(P, r)
        P.harnessed = stone
        s.tell(P, "harnesses", STONE, kind="ability")
        s.kill(P, fodder, exiled=True)

    def harnessed_upkeep(s, P, opp):
        if P.harnessed is not None and any(c is P.harnessed for c in P.rock_cards):
            s._src = STONE
            s.reanimate_from(P, opp, "own", forgemod.Filter("Creature"))

    # ---- The Theorist, Jace Beleren
    def grow_all(s, P, opp, src):
        """X +1/+1 counters on each creature, X the cards in hand."""
        n = len([c for c in P.hand if c is not P.cmd])
        for b in list(P.board):
            if n and b["card"]["creature"] and not s.phased(P, b):
                s.grow(P, b, n)

    def grow_worth(s, P, opp):
        return 1.2 * (len(P.hand) + 3) * sum(1 for b in P.board if b["card"]["creature"])


from . import engine as E  # noqa: E402  (after the class: engine imports this module as it loads)
