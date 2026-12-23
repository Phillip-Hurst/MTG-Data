"""
Which creatures attack. A set of attackers is judged as a whole: one 4/4 blocker stops one attacker, not every
attacker it could beat. For each set the defender's blocks are played out the way combat() plays them, and the set
is worth the damage and the creatures it takes, less the creatures it loses and what the attack leaves open to
their attack back.
"""

LETHAL = 60.0
BIG = 7  # past this many attackers the sets are built up one at a time instead of tried in full


class Attacks:
    def body_worth(s, b):
        if b.get("passing"):
            return 0.0  # a token that's gone after combat anyway
        if b.get("ninja"):
            return E.threat_value(b["card"]["orig"], b["cmd"])  # a planeswalker, for all he's a creature today
        return b["p"] + 0.5 * b["t"] if b["token"] else E.board_worth(b)

    def hit_worth(s, A, D, a):
        """What connecting does besides damage: a trigger, the monarchy, the initiative."""
        nm = a["card"]["face"]
        sp = E.SPECIAL.get(nm, {})
        cards = 1.2 * min(4, a["p"]) if s.ruler is A and s.has_ruler(A) else 0  # a card for each damage
        return cards + 1.2 * len(E.AUTO.get(nm, {}).get("hit", ())) + 1.5 * sum(
            k in sp for k in ("hit_draw", "hit_connive", "hit_loot")
        )

    def attack_worth(s, A, D, a):
        """What attacking does whether or not it connects: an attack trigger."""
        nm = a["card"]["face"]
        sp = E.SPECIAL.get(nm, {})
        au = E.AUTO.get(nm, {}).get("attack", ())
        return min(4.0, 1.2 * sum(x[0] != "token_attacking" for x in au)) + 2.0 * sum(
            k in sp for k in ("kefka", "balemurk", "attack_token", "phelia")
        )

    def joining(s, A, a):
        """Tokens a's attack trigger makes, already attacking (Geist of Saint Traft, mobilize)."""
        out = []
        for x in E.AUTO.get(a["card"]["face"], {}).get("attack", ()):
            if x[0] == "token_attacking":
                card = dict(face="token", creature=True, kw=set(x[4]), colors=(), types=("Creature",), sub=(), p=x[2],
                            tough=x[3], roles={"threat"}, pw=False, mv=0, legendary=False)  # fmt: skip
                out += [dict(card=card, p=x[2], t=x[3], kw=set(x[4]), token=True, cmd=False, sick=False, passing=True)
                        for _ in range(min(6, s.val(x[1], A, a["card"])))]  # fmt: skip
        return out

    def play_blocks(s, A, D, attackers, blockers, lock):
        """[attacker, how, blocker, trample through] for each, with the blocks D makes."""
        free, plan = list(blockers), []
        for a in attackers:
            how, blk, through = s.attack_outcome(A, a, free, lock, committed=True)
            if blk is not None:
                free = [b for b in free if b is not blk]
            plan.append([a, how, blk, through])
        free = s.gang_blocks(A, D, plan, free, lock)
        s.chump_if_lethal(A, D, plan, free, lock)
        return plan

    def gang_blocks(s, A, D, plan, free, lock):
        """Two creatures on one attacker, when together they kill it and cost D less than it's worth: how a 4/4 that
        beats every creature on its own is stopped. Changes the rows of plan; returns the blockers left."""
        if lock:
            return free
        for row in sorted(plan, key=lambda r: -s.body_worth(r[0])):
            a, how, blk, _through = row
            if how == "hits":
                first = []
            elif how == "blocked" and not E.exchange(a, blk)[0]:
                first = [blk]  # it holds the attacker off: one more kills it
            else:
                continue
            legal = [b for b in free if s.can_join(a, b)]
            pairs = [(x, y) for i, x in enumerate(first or legal) for y in (legal if first else legal[i + 1 :])]
            best = None
            for pair in pairs:
                dead_a, dead, through = s.gang_result(a, pair)
                if not dead_a:
                    continue
                v = s.body_worth(a) - sum(s.body_worth(b) for b in dead)
                if first and any(b is blk for b in dead):
                    v -= 0.5
                if v > 1.0 and (best is None or v > best[0]):
                    best = (v, pair, through)
            if best is not None:
                row[1:] = ["gang", best[1], best[2]]
                free = [b for b in free if not any(b is x for x in best[1])]
        return free

    def pain(s, D, dmg):
        """What taking dmg costs D, in the units creatures are weighed in: little at 20 life, a creature or two near the end."""
        after = D.life - dmg
        return 0.0 if dmg <= 0 else 99.0 if after <= 0 else dmg * (0.25 + 4 / after)

    def block_to_live(s, D, plan, free):
        """All the blocks at once, for an attack that kills D or nearly: every way to put D's creatures in front of the
        attackers, judged by the life left, then by what dies. Rewrites the rows of plan and free when it finds better
        ones than they hold. Blocks picked one attacker at a time took good trades and died to the attacker behind them."""
        mine = [b for r in plan for b in (r[2] if r[1] == "gang" else [r[2]] if r[2] is not None else [])] + list(free)
        if not mine:
            return False
        full = lambda a: a["p"] * (2 if E.kw_has(a, "double strike") else 1)
        rows = sorted(plan, key=lambda r: -full(r[0]))
        swing = [0] * (len(rows) + 1)
        for i in range(len(rows) - 1, -1, -1):
            swing[i] = swing[i + 1] + full(rows[i][0])
        body = {id(b): s.body_worth(b) for b in mine}
        nodes, best, seen = [0], [None], {}

        def score(dmg, value):
            return value - s.pain(D, dmg) if dmg < D.life else -1000.0 - dmg

        def ways(a, left):
            """(blockers, how, damage through, creatures' worth gained less lost) for one attacker, the best few."""
            key = (id(a), *map(id, left))
            if key in seen:
                return seen[key]
            out = []
            for b in left:
                if s.can_chump(a, b):
                    dies, b_dies, through, _d, _e = E.exchange(a, b)
                    v = (s.body_worth(a) if dies else 0) - (body[id(b)] if b_dies else 0)
                    out.append(((b,), "trade" if dies and b_dies else "chump" if b_dies else "blocked", through, v))
            if E.kw_has(a, "menace") or len(left) <= 4:
                for i, x in enumerate(left):
                    for y in left[i + 1 :]:
                        if s.can_join(a, x) and s.can_join(a, y):
                            dies, gone, through = s.gang_result(a, (x, y))
                            v = (s.body_worth(a) if dies else 0) - sum(body[id(b)] for b in gone)
                            out.append(((x, y), "gang", through, v))
            seen[key] = sorted(out, key=lambda w: w[2] - w[3])[:5]
            return seen[key]

        def go(i, left, dmg, value, picks):
            nodes[0] += 1
            if i == len(rows) or not left:
                got = score(dmg + swing[i], value)
                if best[0] is None or got > best[0][0] + 1e-9:
                    best[0] = (got, list(picks), left)
                return
            a = rows[i][0]
            if nodes[0] < 600:
                for bs, how, through, v in ways(a, left):
                    go(i + 1, [b for b in left if not any(b is x for x in bs)], dmg + through, value + v,
                       picks + [(i, how, bs, through)])  # fmt: skip
            go(i + 1, left, dmg + full(a), value, picks)

        def worth_now():
            v = dmg = 0.0
            for a, how, blk, through in plan:
                if blk is None:
                    dmg += full(a) if how == "hits" else through
                elif how == "gang":
                    dies, gone, through = s.gang_result(a, blk)
                    dmg += through
                    v += (s.body_worth(a) if dies else 0) - sum(body[id(b)] for b in gone)
                else:
                    dies, b_dies, through, _d, _e = E.exchange(a, blk)
                    dmg += through
                    v += (s.body_worth(a) if dies else 0) - (body[id(blk)] if b_dies else 0)
            return score(dmg, v)

        go(0, mine, 0, 0.0, [])
        if best[0] is None or best[0][0] <= worth_now() + 1e-9 or best[0][0] <= -1000.0:
            return False
        for r in rows:
            r[1:] = ["hits", None, 0]
        for i, how, bs, through in best[0][1]:
            rows[i][1:] = [how, bs if how == "gang" else bs[0], through]
        free[:] = best[0][2]
        return True

    def can_join(s, a, b):
        """b may be one of two creatures blocking a: evasion as in can_chump, and menace is no obstacle."""
        if "Menace" in a["kw"]:
            a = dict(a, kw=a["kw"] - {"Menace"})
        return s.can_chump(a, b)

    def gang_result(s, a, pair):
        """(attacker dies, blockers that die, trample through) when both creatures of pair block a. The attacker's
        damage goes to the blockers it can kill, the one worth most first."""
        fast = E.kw_has(a, "first strike") or E.kw_has(a, "double strike")
        touch = E.kw_has(a, "deathtouch")
        left, dead = a["p"] * (2 if E.kw_has(a, "double strike") else 1), []
        for b in sorted(pair, key=lambda b: -s.body_worth(b)):
            need = 1 if touch else b["t"]
            if left >= need and not E.kw_has(b, "indestructible") and not E.protected_from(b, a["card"]):
                left -= need
                dead.append(b)
        quick = lambda b: E.kw_has(b, "first strike") or E.kw_has(b, "double strike")
        alive = [b for b in pair if not (fast and any(b is x for x in dead) and not quick(b))]
        hurt = sum(b["p"] for b in alive if not E.protected_from(a, b["card"]))
        touched = any(E.kw_has(b, "deathtouch") and b["p"] > 0 for b in alive)
        dies = (hurt >= a["t"] or touched) and not E.kw_has(a, "indestructible")
        through = left if E.kw_has(a, "trample") and len(dead) == len(pair) else 0
        return dies, dead, through

    def attack_score(s, A, D, attackers, blockers, lock, base_back):
        """What this attack is worth to A, in threat_value units."""
        if not attackers:
            return 0.0
        dmg = v = 0.0
        hits = False
        lost = []
        joined = [t for a in attackers for t in s.joining(A, a)]
        for a, how, blk, through in s.play_blocks(A, D, attackers + joined, blockers, lock):
            v += 0 if a.get("passing") else s.attack_worth(A, D, a)
            if how == "hits":
                n = a["p"] * (2 if E.kw_has(a, "double strike") else 1)
                dmg += n
                hits = hits or n > 0
                v += s.hit_worth(A, D, a)
                if E.kw_has(a, "lifelink"):
                    v += 0.3 * n
                continue
            dmg += through
            hits = hits or through > 0
            if blk is None:
                continue
            if how == "gang":
                a_dies, dead, _t = s.gang_result(a, blk)
                v += sum(s.body_worth(b) for b in dead)
                if a_dies:
                    v -= s.body_worth(a)
                    lost.append(a)
                continue
            a_dies, b_dies, _t, _d, _e = E.exchange(a, blk)
            if a_dies:
                v -= s.body_worth(a)
                lost.append(a)
            if b_dies:
                v += s.body_worth(blk)
        if dmg >= D.life:
            return 1000.0 + v
        v += s.life_cost(D, dmg)
        if hits and D.monarch:
            v += 4.0
        if hits and D.initiative:
            v += 4.0
        away = [a for a in attackers if not E.kw_has(a, "vigilance")]
        back = s.incoming(A, away=away + lost)
        if back > base_back:
            care = {"aggro": 0.8, "midrange": 1.0}.get(s.position(A), 1.3)
            if getattr(A, "posture", "") == "defend":
                care = max(care, 1.6)
            v -= care * (s.life_cost(A, back) - s.life_cost(A, base_back))
        if s.alpha(A, away + lost) >= A.life > s.alpha(A, ()):
            v -= LETHAL
        return v

    def spare_dorks(s, A, attackers):
        """The attackers, without the mana creatures whose mana main phase 2 has a use for."""
        left, out = list(A.untapped), list(attackers)
        base = None
        for a in sorted(
            (a for a in attackers if a.get("ramp") and not E.kw_has(a, "vigilance")), key=lambda a: -a["p"]
        ):
            if not any(a is d for d in A.dorks()):
                continue
            base = s.plan_value(A, left) if base is None else base
            less = list(left)
            for x in A.dork_mana(a):
                if x in less:
                    less.remove(x)
            if s.plan_value(A, less) < base - 0.5:
                out = [x for x in out if x is not a]
            else:
                left = less
        return out

    def choose_attack(s, A, D, attackers, blockers, lock):
        """The attackers to declare: every set when there are few, else built up from the best one at a time."""
        attackers = sorted(attackers, key=lambda a: -s.body_worth(a))
        base = s.incoming(A)
        seen = {}

        def score(ix):
            if ix not in seen:
                seen[ix] = s.attack_score(A, D, [attackers[i] for i in ix], blockers, lock, base)
            return seen[ix]

        n = len(attackers)
        full = tuple(range(n))
        best = max(((), full), key=score)
        if score(best) >= 1000 or not n:
            return [attackers[i] for i in best]
        if n <= 4:
            for mask in range(1, 1 << n):
                ix = tuple(i for i in range(n) if mask >> i & 1)
                if score(ix) > score(best) + 1e-9:
                    best = ix
        else:
            for start in ((), full):
                cur = start
                while True:
                    step = [tuple(sorted(set(cur) ^ {i})) for i in (full if n <= BIG or start == full else full[:BIG])]
                    nxt = max(step, key=score)
                    if score(nxt) <= score(cur) + 1e-9:
                        break
                    cur = nxt
                if score(cur) > score(best) + 1e-9:
                    best = cur
        return [attackers[i] for i in best]

    def leaving(s, b):
        """b won't be here to block on their turn: a creature land, Kaito, or one that goes at the end step."""
        return b.get("manland") is not None or any(b.get(k) for k in ("ninja", "fleeting", "warp", "after_combat"))

    def alpha(s, P, away=()):
        """Damage if the opponent attacked with everything next turn and P blocked with what's home (away: gone or
        tapped): whether P is dead to it."""
        A = s.other(P)
        free = [b for b in P.board if b["card"]["creature"] and not s.leaving(b)
                and not any(b is x for x in away) and (not b.get("tapped") or b.get("attacking") == s.turn_id)
                and not s.phased(P, b)]  # fmt: skip
        ready = [b for b in A.board if b["card"]["creature"] and b["p"] > 0 and not E.kw_has(b, "defender")
                 and not s.phased(A, b)]  # fmt: skip
        lock = A.monarch and any(b["card"]["face"] == E.LOCKER for b in ready)
        dmg = 0
        for a in sorted(ready, key=lambda a: -a["p"] * (2 if E.kw_has(a, "double strike") else 1)):
            n = a["p"] * (2 if E.kw_has(a, "double strike") else 1)
            b = None if lock else next((b for b in free if s.can_chump(a, b)), None)
            if b is None:
                dmg += n
            else:
                free.remove(b)
                if E.kw_has(a, "trample"):
                    dmg += max(0, n - b["t"])
        return dmg


from . import engine as E  # noqa: E402  (after the class: engine imports this module as it loads)
