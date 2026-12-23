"""Combat tricks: pump spells cast after blocks, or before combat when they're sorceries.

A trick is spent when it kills the opponent, when it wins a creature fight, or when the damage is worth the card. Every
noncreature spell also counts for what it does to prowess creatures, Slickshot Show-Off and Balmor."""

from mtg_data.sim import engine as E

CARD = 2.0  # what a pump spell in hand is worth: the bar its damage has to clear
LOW = 8  # at this much life or less, each point of damage counts double


def _twice(b):
    return 2 if E.kw_has(b, "double strike") else 1


class Tricks:
    def cast_bonus(s, P, b, c):
        """Power b gets when P casts the noncreature spell c."""
        n = 0
        for a in E.AUTO.get(b["card"]["face"], {}).get("cast", ()):
            if a[0] == "pump" and a[1] == "self" and isinstance(a[2], int):
                n += a[2]
        n += 1 if b.get("prowess") else 0
        for x in P.board if c["inst_sorc"] else ():
            for a in E.AUTO.get(x["card"]["face"], {}).get("cast_is", ()):
                if a[0] == "pump_all" and isinstance(a[2], int):
                    n += a[2]
        return n

    def pump_of(s, P, k, b):
        """(power, toughness, keywords) pump spell k gives b, or None when it can't target it."""
        at = next((x for x in E.AUTO.get(k["face"], {}).get("spell") or () if x[0] == "pump"), None)
        if at is None or at[1] == "self" or k.get("x_spell") or "xPaid" in str(at[2:4]):
            return None  # an X trick isn't weighed: its X is whatever the last X spell paid
        if not s.can_hit(dict(k, removal={"kind": "own"}), b, P, {}):
            return None
        if at[1] == "base":
            return max(0, at[2] - (b["card"]["p"] or 0)), max(0, at[3] - (b["card"]["tough"] or 0)), at[4]
        if at[2] == "double":
            return b["p"], 0, at[4]
        s.pump_on = b
        x, y = s.val(at[2], P, k), s.val(at[3], P, k)
        s.pump_on = None
        if k["face"] == "Gold Rush":  # it makes its Treasure first
            x, y = x + 2, y + 2
        n = 1 + sum(1 for q in P.board if q["card"]["face"] == "Leyline of Resonance" and not s.phased(P, q))
        return x * n, y * n, at[4]

    def card_back(s, k):
        """What a trick gives back besides the pump: a card, a Treasure."""
        atoms = E.AUTO.get(k["face"], {}).get("spell") or ()
        return 1.7 * any(a[0] in ("draw", "dig", "impulse") for a in atoms) + 0.8 * any(
            a[0] == "treasure" for a in atoms
        )

    def fire(s, P, opp, k, b):
        """Cast k on b (None: it has no target). Did it resolve?"""
        s.pump_on = b
        n = len(P.hand)
        P.untapped, ok = s.cast(P, k, P.untapped, opp)
        s.pump_on = None
        P.stats["tricks"] += 1
        return ok or len(P.hand) < n

    def tricks(s, A, D, plan):
        """After blocks: A's instants."""
        if not A.untapped or not any(k["instant"] and k["roles"] & {"pump", "draw"} for k in A.hand):
            return
        for _ in range(6):
            pool = [k for k in A.hand if k["instant"] and "counter" not in k["roles"] and k["inst_sorc"]
                    and ("pump" in k["roles"] or "draw" in k["roles"] and not k["roles"] & {"removal", "modal"})
                    and (E.castable(A, k, A.untapped) or (0, 0, ""))[2] == "normal"]  # fmt: skip
            free = [r for r in plan if r[1] == "hits" and r[0] in A.board]
            if not pool or not plan:
                return
            base = sum(r[0]["p"] * _twice(r[0]) for r in free) + sum(r[3] for r in plan if r[1] != "hits")
            if base >= D.life:
                return
            best = None
            for k in pool:
                fee = len(E.castable(A, k, A.untapped)[0])
                extra = sum(s.cast_bonus(A, r[0], k) * _twice(r[0]) for r in free)
                if "pump" not in k["roles"]:  # Opt with prowess: we'd cast it at the end step anyway
                    if extra:
                        best = max(best or (0, 0, 0, None, None), (0.6 * extra + 0.5, -fee, id(k), k, None), key=_first)
                    continue
                for r in plan:
                    a = r[0]
                    got = s.pump_of(A, k, a) if a in A.board else None
                    if got is None:
                        continue
                    if r[1] == "hits":
                        gain = got[0] * _twice(a) + extra
                        if gain <= 0:
                            continue
                        v = s.damage_worth(A, D, gain, base) + s.card_back(k) - s.trick_cost(A, D)
                        if base + s.all_tricks(A, a, pool, free) >= D.life:
                            v += 20
                    else:
                        v = s.fight_worth(A, D, r, got, extra) + s.card_back(k) - s.trick_cost(A, D)
                    if v > 0:
                        best = max(best or (0, 0, 0, None, None), (v, -fee, id(k), k, a), key=_first)
            if best is None or best[3] is None:
                return
            if not s.fire(A, D, best[3], best[4]):
                return
            plan[:] = [r for r in plan if r[0] in A.board]
            for r in plan:
                if r[1] == "gang":
                    r[2] = [b for b in r[2] if b in D.board]
                if r[2] is not None and r[1] != "gang" and r[2] in D.board:
                    r[3] = E.exchange(r[0], r[2])[2]

    def damage_worth(s, A, D, gain, base):
        left = D.life - base
        near = max(0, min(gain, LOW - (left - gain)))  # the part that brings them under LOW life
        return 0.55 * gain + 0.45 * near

    def trick_cost(s, A, D):
        spare = sum("pump" in k["roles"] for k in A.hand)
        return CARD + (0.8 if D.untapped and D.hand else 0) - (0.6 if spare > 2 else 0)

    def all_tricks(s, A, a, pool, free):
        """Damage from every trick in pool A can pay for this turn, all on a."""
        left, n = list(A.untapped), 0
        for k in sorted(pool, key=lambda k: k["mv"]):
            r = E.castable(A, k, left)
            if not r:
                continue
            got = s.pump_of(A, k, a) if "pump" in k["roles"] else (0, 0, ())
            if got is None:
                continue
            left = E.spend(left, r[0])
            n += got[0] * _twice(a) + sum(s.cast_bonus(A, x[0], k) * _twice(x[0]) for x in free)
        return n

    def fight_worth(s, A, D, row, got, extra):
        """What pumping a blocked attacker changes: the creatures that live and die, and the trample damage."""
        a, how, blk = row[0], row[1], row[2]
        big = dict(
            a, p=a["p"] + got[0] + s_bonus(extra), t=a["t"] + got[1], kw=set(a["kw"]) | {w.capitalize() for w in got[2]}
        )

        def sum_up(x):
            if how == "gang":
                dies, dead, through = s.gang_result(x, blk)
                return dies, sum(E.board_worth(b) for b in dead), through
            dies, b_dies, through, _d, _e = E.exchange(x, blk)
            return dies, E.board_worth(blk) if b_dies else 0, through

        was, now = sum_up(a), sum_up(big)
        mine = E.board_worth(a) if not a["token"] else a["p"]
        return mine * (was[0] - now[0]) + now[1] - was[1] + 0.5 * (now[2] - was[2])

    def prime(s, P, opp):
        """Before combat: sorcery pump on the attacker they can't block well, or on a creature that just arrived when it
        gives haste."""
        pool = [k for k in P.hand if k["inst_sorc"] and "pump" in k["roles"] and not k["instant"]]
        if not pool:
            return
        for _ in range(4):
            pool = [k for k in pool if any(k is x for x in P.hand)
                    and (E.castable(P, k, P.untapped) or (0, 0, ""))[2] == "normal"]  # fmt: skip
            walls = [b for b in opp.board if b["card"]["creature"] and not b.get("tapped") and not s.phased(opp, b)]
            best = None
            for k in pool:
                for a in P.board:
                    if not a["card"]["creature"] or a.get("tapped") or s.phased(P, a) or E.kw_has(a, "defender"):
                        continue
                    got = s.pump_of(P, k, a)
                    if got is None or a["sick"] and "haste" not in {w.lower() for w in got[2]}:
                        continue
                    run = {w.lower() for w in got[2]}
                    can = [b for b in walls if s.can_chump(a, b)]
                    if E.kw_has(a, "menace") and len(walls) < 2:
                        can = []
                    soak = (
                        (max(b["t"] for b in can) if E.kw_has(a, "trample") or "trample" in run else 99) if can else 0
                    )
                    grown = a["p"] + got[0] + s.cast_bonus(P, a, k)
                    gain = (
                        grown * _twice(a)
                        - soak
                        - (0 if a["sick"] or can and soak == 99 else max(0, a["p"] * _twice(a) - soak))
                    )
                    if gain <= 0:
                        continue
                    more = [x for x in P.hand if x is not k and "pump" in x["roles"]]
                    left = E.spend(P.untapped, E.castable(P, k, P.untapped)[0])
                    keep, P.untapped = P.untapped, left
                    dmg = grown * _twice(a) - soak + s.all_tricks(P, a, more, [[a]])
                    P.untapped = keep
                    v = s.damage_worth(P, opp, gain, 0) + s.card_back(k) - s.trick_cost(P, opp) + 20 * (dmg >= opp.life)
                    if v > 0 and (best is None or v > best[0]):
                        best = (v, k, a)
            if best is None or not s.fire(P, opp, best[1], best[2]):
                return


def _first(x):
    return x[0], x[1]


def s_bonus(extra):
    return min(extra, 2)
