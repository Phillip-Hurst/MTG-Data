"""
Mechanics the engine plays by rule, for any card that has them: fast mana, extra land drops, cycling and
landcycling, suspend, escape and flashback, casting from the top of the library, fading, energy, continuous
bonuses, the initiative, copies, creature lands, and Urza's Saga.

engine.Game inherits Mechanics. forge.py reads a card's script into rules (AUTO) and card fields; the methods
here play them. Nothing in this file names a card to give it a rule of its own except lands, whose scripts the
engine doesn't read.
"""

import collections
import itertools

DUNGEON = ("Secret Entrance", "Forge", "Trap!", "Archives", "Throne of the Dead Three")  # Undercity, one path


# Commanders with a plan of their own (Mechanics.commander_step): fields added to the card. Brigid pays {G} to become
# Doun's Mind, which taps for a mana a creature; Slimefoot and Squee brings itself and a friend back.
PLANS = {
    "Brigid, Clachan's Heart": dict(flip_ramp=dict(cost=(0, ["G"]), colours="GW", face="Brigid, Doun's Mind")),
    "Umezawa's Jitte": dict(jitte=True),
    "World War Hulk": dict(free_creature=True),
    "Everflowing Chalice": dict(g=2),  # played with one kicker: {2} for a rock
    "Slimefoot and Squee": dict(gy_return=dict(sac="Saproling", cost=(1, ["B", "R", "G"]))),
}


class Mechanics:
    piece_names = frozenset()  # combo pieces, which have their own code (engine sets it)

    # ---- lands
    def land_limit(s, P):
        """How many lands P may play this turn (Azusa, Exploration)."""
        return 1 + sum(E.AUTO.get(b["card"]["face"], {}).get("land_drops", 0) for b in P.board if not s.phased(P, b))

    def land_left(s, P):
        turn, n = P.land_drops
        return s.land_limit(P) - (n if turn == s.turn_id else 0)

    def play_lands(s, P, opp):
        """Every land drop P has, and the mana the new lands make."""
        for _ in range(4):
            if s.land_left(P) <= 0:
                return
            before, n = collections.Counter(P.sources()), P.land_drops
            s.play_land(P, opp)
            now = collections.Counter(P.sources())
            new = list((now - before).elements())
            for old in (before - now).elements():  # a Verge the new land switched on: the same land, now with two colours
                up = next((x for x in new if set(old) <= set(x)), None)
                if up is not None:
                    new.remove(up)
                    if old in P.untapped:
                        i = P.untapped.index(old)
                        P.untapped = P.untapped[:i] + [up] + P.untapped[i + 1 :]
            P.untapped = P.untapped + new
            if P.land_drops == n:
                return

    def extra_lands(s, P):
        """Lands P may play from somewhere other than its hand: [(card, the zone it's in)]."""
        rules = [E.AUTO.get(b["card"]["face"], {}) for b in P.board]
        out = []
        if any(r.get("gy_lands") for r in rules):
            out += [(c, P.gy) for c in P.gy if c["land"]]
        top = s.top_card(P)
        if top is not None and top["land"]:
            out.append((top, P.lib))
        return out

    def top_card(s, P):
        """The top card of P's library when a permanent of P's lets it be played (Glarb, Augur of Autumn)."""
        if not P.lib:
            return None
        for b in P.board:
            flts = E.AUTO.get(b["card"]["face"], {}).get("top_play")
            if flts and not s.phased(P, b) and any(f.match(P.lib[0], ("you",)) for f in flts):
                return P.lib[0]
        return None

    def land_entered(s, P, opp, land):
        """What a land does as it enters or as another one is played."""
        name = land["name"]
        if land["info"].get("surveil") and P.lib:
            s.run_atoms(P, opp, [("surveil", 1)], None, dict(face=name))
        for l in list(P.lands):
            if l is not land and l["info"].get("traitor"):  # City of Traitors
                P.lands.remove(l)
                s.bury(P, l["card"])
                s.tell(P, "sacrifices", l["name"], kind="leaves")
                for x in l["info"]["add"]:
                    if x in P.untapped:
                        P.untapped.remove(x)
        if land["info"].get("saga"):
            land["chapter"] = 1

    def saga_lands(s, P, opp):
        """Urza's Saga: after the draw step a lore counter. II: it makes Constructs. III: an artifact of cost 0 or
        1 from the library, and the Saga goes."""
        for l in [x for x in P.lands if x["info"].get("saga")]:
            l["chapter"] = l.get("chapter", 1) + 1
            if l["chapter"] < 3:
                continue
            pool = [c for c in P.lib if E.is_artifact(c) and c["mv"] <= 1 and not c.get("no_cost") and not c["land"]]
            if pool:
                w = max(pool, key=lambda c: E.card_value(P, c, opp) + (1.5 if c["roles"] & {"ramp"} else 0))
                if s.search_library(P, w) is not None:
                    s.tell(
                        P,
                        "searches for",
                        w["face"] + ", putting it onto the battlefield",
                        "(" + l["name"] + ")",
                        kind="tutor",
                    )
                    s.enter(P, w, opp)
            l["done"] = True

    def saga_construct(s, P, opp):
        """Urza's Saga, chapter II or later: {2}, {T}: a Construct as big as our artifact count."""
        for l in [
            x for x in P.lands if x["info"].get("saga") and x.get("chapter", 1) >= 2 and x.get("made") != s.turn_id
        ]:
            r = E.can_pay(P.untapped, 3, [], False, P.life, P.floor)  # two, and the Saga's own mana
            if not r:
                continue
            s.pay_mana(P, r)
            l["made"] = s.turn_id
            b = s.token(P, 0, 0, (), "Construct", (), True)
            b["construct"] = True
            s.refresh_statics()
        for l in [x for x in P.lands if x.get("done")]:
            P.lands.remove(l)
            s.bury(P, l["card"])
            s.tell(P, "sacrifices", l["name"], "after its last chapter", kind="leaves")

    def artifacts(s, P):
        return E.artifact_count(P)

    def caverns(s, P):
        """Gemstone Caverns in the opening hand of the player on the draw starts on the battlefield."""
        for c in list(P.hand):
            if c["land"] and c["land"][0].get("caverns") and len(P.hand) > 1:
                P.hand.remove(c)
                spare = [x for x in P.hand if not x["land"]] or P.hand
                w = min(spare, key=lambda x: (E.card_value(P, x), -x["mv"]))
                P.hand.remove(w)
                P.exile.append(w)
                info = dict(c["land"][0], c="WUBRG")
                P.lands.append(dict(info=info, ready=0, name=c["face"], card=c))
                s.tell(
                    P, "begins the game with", c["face"], "on the battlefield, exiling", w["face"], kind="land_extra"
                )
                return

    # ---- creature lands
    def wake_lands(s, P, opp):
        """Creature lands: with mana to spare before combat, one that would get through attacks."""
        blockers = [b for b in opp.board if b["card"]["creature"] and not b.get("tapped") and not s.phased(opp, b)]
        for l in [
            x for x in P.lands if x["info"].get("manland") and x["ready"] <= P.turn and x.get("woke") != s.turn_id
        ]:
            cost, p, t, kws = l["info"]["manland"]
            g, pips = E.parse_cost(cost)
            own = l["info"]["c"]
            if own not in P.untapped or l.get("since") == s.turn_id:
                continue
            left = list(P.untapped)
            left.remove(own)  # it taps to attack, so it doesn't pay for itself
            r = E.can_pay(left, g, pips, False, P.life, P.floor)
            if not r:
                continue
            after = E.spend(left, r[0])
            held = [k for k in P.hand if k["instant"] and k["roles"] & {"counter", "removal"}
                    and E.castable(P, k, left, opp_turn=True)]  # fmt: skip
            if held and not any(E.castable(P, k, after, opp_turn=True) for k in held):
                continue
            card = dict(l["card"], face=l["name"], creature=True, types=("Land", "Creature"), kw=set(kws), p=p, tough=t,
                        roles={"threat"}, colors=(), mv=0, pw=False, legendary=False, sub=())  # fmt: skip
            b = dict(card=card, p=p, t=t, sick=False, kw=set(kws), token=False, cmd=False, loyalty=None,
                     uid=s.next_uid(), since=-1, ramp=None, goyf_base=None, manland=l)  # fmt: skip
            P.board.append(b)
            kills = s.alpha(opp) >= opp.life  # with everything else attacking too
            P.board.pop()
            if not kills and (
                s.attack_outcome(P, b, blockers)[0] != "hits"
                or s.attack_score(P, opp, [b], blockers, False, s.incoming(P)) <= 0
            ):
                continue
            l["woke"] = s.turn_id
            P.untapped = after
            P.board.append(b)
            s.tell(P, "turns", l["name"], f"into a {p}/{t} creature", kind="ability")

    def rest_lands(s):
        """End of turn: a creature land is a land again. One that died is gone from the lands too."""
        for X in (s.us, s.op):
            for b in [b for b in X.board if b.get("manland")]:
                X.board.remove(b)
                s.let_go(X, b)  # an Aura on it falls off

    # ---- fast mana
    def burst(s, P, opp):
        """Rituals and spirit guides, when the mana casts a key spell now that P's lands can't."""
        fast = [c for c in P.hand if c.get("hand_mana") or c.get("ritual")]
        if not fast:
            return
        goals = [c for c in s.proactive(P) if c not in fast and s.key_spell(P, c)
                 and E.threat_value(c, c is P.cmd) >= 5
                 and not E.castable(P, c, P.untapped, from_cmd=(c is P.cmd))]  # fmt: skip
        for goal in sorted(goals, key=lambda c: -s.priority(P, c)):
            for k in range(1, min(3, len(fast)) + 1):
                if E.threat_value(goal, goal is P.cmd) < 5 + 1.5 * (k - 1):
                    break
                for use in itertools.combinations(fast, k):
                    order = sorted(use, key=lambda c: (not c.get("hand_mana"), c["mv"]))
                    if s.after_burst(P, order, goal) is None:
                        continue
                    for c in order:
                        if not s.make_mana(P, opp, c):
                            return
                    if E.castable(P, goal, P.untapped, from_cmd=(goal is P.cmd)):
                        P.untapped, _ok = s.cast(P, goal, P.untapped, opp, from_cmd=(goal is P.cmd))
                    return

    def after_burst(s, P, order, goal=None):
        """The mana left after these rituals and guides, or None if one can't be paid for (or goal still can't)."""
        left = list(P.untapped)
        for c in order:
            if c.get("hand_mana"):
                left += [x + "~" for x in c["hand_mana"]]
                continue
            r = E.castable(P, c, left)
            if not r or r[2] != "normal":
                return None
            left = E.spend(left, r[0]) + [x + "~" for x in c["ritual"]]
        if goal is not None and not E.castable(P, goal, left, from_cmd=(goal is P.cmd)):
            return None
        return left

    def make_mana(s, P, opp, c):
        """Exile a spirit guide, or cast a ritual, for its mana. False if a ritual was countered."""
        if c.get("hand_mana"):
            P.hand.remove(c)
            P.exile.append(c)
            P.untapped = P.untapped + [x + "~" for x in c["hand_mana"]]
            s.tell(P, "exiles", c["face"], "from hand for mana", kind="cast")
            return True
        n = len(P.untapped)
        P.untapped, ok = s.cast(P, c, P.untapped, opp)
        return ok and len(P.untapped) > n - c["mv"]

    # ---- cards that are mana or cards when they aren't spells
    def cycle_step(s, P, opp, late=False):
        """Landcycling when P is short of lands; plain cycling late in the turn, with mana nothing else wants."""
        for c in [x for x in P.hand if x.get("landcycle") or x.get("cycling")]:
            if c not in P.hand:
                continue
            if c.get("landcycle"):
                cost, kinds = c["landcycle"]
                if any(x["land"] for x in P.hand) or not E.needs_land(P) and len(P.lands) >= c["mv"] - 1:
                    continue
                pool = [x for x in P.lib if x["land"] and (not kinds or set(kinds) & set(x["land"][0]["t"]))]
                r = E.can_pay(P.untapped, *cost, False, P.life, P.floor)
                if not pool or not r:
                    continue
                s.cycle_card(P, opp, c, r, 0)
                continue
            if not late:
                continue
            life, cost = c["cycling"]
            if life and P.life - life <= P.floor + 5:
                continue
            if c["land"] and (len(P.lands) < 5 or not any(x["land"] and x is not c for x in P.hand)):
                continue  # Forgotten Cave: a land until there are plenty
            useful = (
                not c["land"]
                and not c["inst_sorc"]
                and c["mv"] <= len(P.lands) + 1
                or (c["roles"] & {"removal", "counter"})
            )
            if useful or ("reanimate" in c["roles"] and s.worth_reanimating(P, c)):
                continue
            r = E.can_pay(P.untapped, *cost, False, P.life, P.floor)
            if not r:
                continue
            held = [k for k in P.hand if k is not c and k["instant"] and k["roles"] & {"counter", "removal"}
                    and E.castable(P, k, P.untapped, opp_turn=True)]  # fmt: skip
            left = E.spend(P.untapped, r[0])
            if held and not any(E.castable(P, k, left, opp_turn=True) for k in held):
                continue
            s.cycle_card(P, opp, c, r, life)

    def cycle_card(s, P, opp, c, r, life):
        """Cycle c, or landcycle it for a land, paying r (from can_pay) and life."""
        s.pay_mana(P, r)
        P.hand.remove(c)
        s.discarded(P, c)
        s.bury(P, c)
        if life:
            s.expect(P, -life)
            P.life -= life
        if not c.get("cycling"):
            kinds = c["landcycle"][1]
            pool = [x for x in P.lib if x["land"] and (not kinds or set(kinds) & set(x["land"][0]["t"]))]
            have = set("".join(l["info"]["c"] for l in P.lands))
            w = max(
                pool, key=lambda x: (len(set(x["land"][0]["c"]) - have), x["land"][0]["e"] != "tapped"), default=None
            )
            if w is not None and s.search_library(P, w) is not None:
                P.hand.append(w)
                s.tell(P, "landcycles", c["face"], "for", w["face"], kind="ability")
            return
        s.tell(P, "cycles", c["face"] + (f" (paying {life} life)" if life else ""), kind="ability")
        P.draw(1, opp)

    def discarded(s, P, c):
        P.discard_turn = s.turn_id
        s.discard_triggers(P, [c])

    def discard_triggers(s, P, cards):
        """ "Whenever you discard" on P's permanents: once a card, or once for the lot ("that many")."""
        opp = s.other(P)
        for b in list(P.board):
            au = E.AUTO.get(b["card"]["face"], {})
            if b not in P.board or s.phased(P, b):
                continue
            if b["card"]["face"] == "Currency Converter":
                b.setdefault("coins", []).extend(cards)
            if au.get("discarded_all"):
                s.amount = len(cards)
                s.run_atoms(P, opp, au["discarded_all"], b, b["card"])
                s.amount = 1
            for _ in cards if au.get("discarded") else ():
                s.run_atoms(P, opp, au["discarded"], b, b["card"])

    def madness(s, P, c):
        """Discarded with madness: cast it for that cost instead, if P has the mana and a use for it."""
        cost = c.get("madness")
        opp = s.other(P)
        r = E.can_pay(P.untapped, *cost, c["inst_sorc"], P.life, P.floor) if cost else None
        if (
            not r
            or E.locked_out(P, c)
            or c["inst_sorc"]
            and c.get("removal")
            and not (
                s.removal_target(P, opp, c) is not None
                or any(a[0] == "ping" for a in E.AUTO.get(c["face"], {}).get("spell", ()))
            )
        ):
            return False
        s.pay_mana(P, r)
        s.tell(P, "casts", c["face"], "for its madness cost", kind="cast")
        s.on_cast(P, c, opp)
        if s.fight(P, c, False, E.threat_value(c) if not c["inst_sorc"] else 4) is not None:
            s.bury(P, c)
        else:
            s.resolve(P, c, opp)
        return True

    def gy_haste(s, P):
        """Anger in the graveyard, with a Mountain."""
        for c in P.gy:
            flt = E.AUTO.get(c["face"], {}).get("gy_haste")
            if flt is not None and any(flt.match(s.as_card(l), ("you",)) for l in P.lands):
                return True
        return False

    def pay_fee(s, P, kind, n, draws=0):
        """An optional cost in a trigger: paid when it's cheap, or when it draws more cards than it costs. True if paid."""
        if kind == "may_energy":
            if P.energy < n:
                return False
            P.energy -= n
            return True
        if kind == "may_life":
            if P.life - n <= P.floor + 4:
                return False
            s.expect(P, -n)
            P.life -= n
            return True
        if kind == "may_mana":
            r = E.can_pay(P.untapped, *E.parse_cost(n), False, P.life, P.floor)
            if not r:
                return False
            s.pay_mana(P, r)
            return True
        cheap = [
            c for c in P.hand if c is not P.cmd and (draws > n or s.discard_value(P, c) <= 4.5 or c.get("madness"))
        ]
        if len(cheap) < n:
            return False
        s.discard_worst(P, n)
        return True

    def boost_attacker(s, P, n, kws, need=0):
        """+1/+1 counters on an attacking creature (Guide of Souls, Inti): the one that hits hardest. need: how many it
        takes for kws too (Obsessive Pursuit)."""
        pool = [b for b in s.attackers if b in P.board]
        b = max(pool, key=lambda b: ("Flying" in b["kw"], b["p"]), default=None)
        if b is not None and n > 0:
            if n >= need:
                b["kw"] = b["kw"] | set(kws)
            n = s.more(P, n)
            b["p"] += n
            b["t"] += n
            b.setdefault("counters", {})["P1P1"] = b.get("counters", {}).get("P1P1", 0) + n
            s.tell_card(P, E._face(b), "gets", f"{n} +1/+1 counters", f"({b['p']}/{b['t']})", kind="trigger")

    def jitte(s, A, D, a):
        """Umezawa's Jitte: two counters for combat damage, spent on the best creature they shrink away, else held
        and spent as extra damage once that kills."""
        for eq in a.get("equips", ()):
            if not eq["card"].get("jitte"):
                continue
            eq["charge"] = eq.get("charge", 0) + 2
            while eq["charge"]:
                pool = [b for b in D.board if b["card"]["creature"] and 0 < b["t"] <= eq["charge"] and s.can_hit(
                    dict(eq["card"], removal=dict(kind="shrink", n=eq["charge"])), b, D)]  # fmt: skip
                if not pool:
                    break
                b = max(pool, key=lambda b: E.board_worth(b) if not b["token"] else b["p"])
                eq["charge"] -= b["t"]
                s.tell_card(A, eq["card"]["face"], "shrinks", E._face(b), "away", kind="removal")
                s.kill(D, b, why="dies")
            n = 2 * eq["charge"]
            if n and n >= D.life:
                eq["charge"] = 0
                s.expect(D, -n)
                D.life -= n

    def flash_plan(s, P, opp, first):
        """Keep a commander with flash for the end of the opponent's turn: it dodges sorceries and attacks on the
        same turn as if it had been cast now. Not when it's needed as a blocker or for a creature to remove now."""
        if s.goldfish or E.strategy.clock_turns(s, opp) <= 3:
            return False
        return not any(a[0] in ("not_on_my_turn", "hand_only") for a, _b, X in E.statics(P) if X is not P)

    # ---- suspend
    def suspend_step(s, P, opp):
        """Pay a suspend cost with mana to spare: the card is cast free when its last counter comes off."""
        for c in [x for x in P.hand if x.get("suspend")]:
            n, cost = c["suspend"]
            r = E.can_pay(P.untapped, *cost, False, P.life, P.floor)
            if r and (c.get("no_cost") or not E.castable(P, c, P.untapped)):
                s.pay_mana(P, r)
                P.hand.remove(c)
                P.suspended.append([P.turn + n, c])
                s.tell(P, "suspends", c["face"], f"with {n} time counters", kind="cast")

    def suspend_due(s, P, opp):
        for x in [x for x in P.suspended if x[0] <= P.turn]:
            P.suspended.remove(x)
            c = x[1]
            s.tell(P, "casts", c["face"], "from suspend", kind="cast")
            s.on_cast(P, c, opp)
            if s.fight(P, c, False, 4.0) is not None:
                s.bury(P, c)
                continue
            s.resolve(P, c, opp)

    # ---- casting from elsewhere
    def gy_options(s, P, srcs):
        if any(a[0] == "hand_only" and X is not P for a, _b, X in E.statics(P)):
            return []  # Drannith Magistrate
        return s._gy_options(P, srcs)

    def _gy_options(s, P, srcs):
        """Cards in P's graveyard it can cast now: [(card, combo, life, how)]. how: escape, flashback or emry."""
        out = []
        for c in P.gy:
            if c.get("escape"):
                (g, pips), n = c["escape"]
                if len(P.gy) - 1 < n or E.locked_out(P, c):
                    continue
                if c.get("escape_types") and s.escape_pick(P, c) is None:
                    continue
                r = E.can_pay(srcs, g + E.static_tax(P, c), pips, c["inst_sorc"], P.life, P.floor)
                if r:
                    out.append((c, r[0], r[1], "escape"))
            elif c.get("flashback_cost") and not E.locked_out(P, c):
                g, pips, life = c["flashback_cost"]
                if life and P.life - life <= P.floor:
                    continue
                if c.get("flashback_discard") and len(P.hand) < c["flashback_discard"]:
                    continue
                c["_tapper"] = s.harmonizer(P, g) if c.get("harmonize") else None
                g -= min(g, c["_tapper"]["p"]) if c["_tapper"] else 0
                r = E.can_pay(srcs, g + E.static_tax(P, c), pips, E.kind_of(c), P.life, P.floor)
                if r:
                    out.append((c, r[0], r[1] + life, "flashback"))
        for b in P.board:  # Emry: {T}: cast an artifact from the graveyard this turn
            flt = E.AUTO.get(b["card"]["face"], {}).get("gy_cast")
            if flt is None or b["sick"] or b.get("tapped") or s.phased(P, b) or E.activation_blocked(P, b):
                continue
            for c in P.gy:
                if flt.match(c, ("you",)) and not c["land"] and E.castable(P, c, srcs):
                    r = E.castable(P, c, srcs)
                    out.append((c, r[0], r[1], b))
        return out

    def harmonizer(s, P, g):
        """The creature to tap for a harmonize cost: one that isn't attacking this turn (it just arrived, or combat is over),
        with the power to take off the most, or None."""
        pool = [b for b in P.board if b["card"]["creature"] and not b.get("tapped") and b["p"] > 0 and not s.phased(P, b)
                and (b["sick"] or not s.before_attack) and not b.get("ramp")]  # fmt: skip
        return max(pool, key=lambda b: (min(g, b["p"]), -E.board_worth(b)), default=None) if g else None

    def cast_from_gy(s, P, opp, first):
        """Cast the best card P's graveyard offers. True if one was cast."""
        srcs = P.untapped
        best = None
        for c, combo, life, how in s.gy_options(P, srcs):
            if c["instant"] and not c["creature"]:
                continue  # end_step plays those
            if c["inst_sorc"]:
                if not s.sorcery_now(P, opp, c, first):
                    continue
                v = 3.0
            else:
                v = E.threat_value(c) + 2 * len(E.AUTO.get(c["face"], {}).get("etb", ())) + s.piece_bonus(P, c)
                if first and not s.precombat(P, opp, c) and how != "escape":
                    continue
            if best is None or v > best[0]:
                best = (v, c, combo, life, how)
        if best is None or best[0] < 1.5:
            return False
        v, c, combo, life, how = best
        hand = [s.priority(P, x) for x in s.proactive(P) if E.castable(P, x, srcs, from_cmd=(x is P.cmd))]
        if how != "escape" and hand and v < 4 and len(srcs) - len(combo) < 2:
            return False  # what's in hand is worth more of the mana
        if c.get("escape_types") and hand and len(srcs) - len(combo) < 2:
            return False  # Nethergoyf keeps: the hand first
        s.play_from_gy(P, opp, c, combo, life, how)
        return True

    def left_gy(s, P):
        """ "Whenever one or more cards leave your graveyard" (Quintorius, History Chaser)."""
        s.murktide(P)
        for b in list(P.board):
            atoms = E.AUTO.get(b["card"]["face"], {}).get("left_gy")
            if atoms and b in P.board and not s.phased(P, b):
                s.run_atoms(P, s.other(P), atoms, b, b["card"])

    def play_from_gy(s, P, opp, c, combo, life, how):
        fuel = s.escape_pick(P, c) if how == "escape" and c.get("escape_types") else None
        P.gy = [x for x in P.gy if x is not c]
        s.left_gy(P)
        P.untapped = E.spend(P.untapped, combo)
        if how == "flashback" and c.get("harmonize"):
            if c.get("_tapper"):
                c.pop("_tapper")["tapped"] = True
            how = "harmonize"
        if life:
            s.expect(P, -life)
            P.life -= life
        if how == "escape":
            n = c["escape"][1]
            spare = sorted(
                P.gy, key=lambda x: (E.threat_value(x) if x["creature"] else 0) + (2 if x.get("flashback_cost") else 0)
            )
            gone = spare[:n] if fuel is None else fuel
            P.gy = [x for x in P.gy if not any(x is y for y in gone)]
            P.exile += gone
            s.murktide(P)
        elif isinstance(how, dict):
            how["tapped"] = True
        word = f"with {how['card']['face']}" if isinstance(how, dict) else f"({how})"
        s.tell(P, "casts", c["face"], "from the graveyard", word, kind="cast")
        how = "flashback" if how == "harmonize" else how
        s.on_cast(P, c, opp)
        spell = dict(c, _from_gy=True)
        value = E.threat_value(c) if not c["inst_sorc"] else 4
        if s.fight(P, spell, False, value) is not None:
            (P.exile if how == "flashback" else P.gy).append(c)
            return
        s.refresh_goyfs()
        if not c["inst_sorc"]:
            s.enter(P, c, opp, escaped=(how == "escape"))
            return
        n_gy = len(P.gy)
        if c.get("flashback_discard") and how == "flashback":
            s.discard_worst(P, c["flashback_discard"], why="to pay for " + c["face"])
            n_gy = len(P.gy)
        c["_from_gy"] = True
        s.resolve(P, c, opp)
        c.pop("_from_gy", None)
        if how in ("flashback", "escape"):  # exiled instead of going back
            for i in range(len(P.gy) - 1, max(-1, n_gy - 2), -1):
                if P.gy[i] is c:
                    del P.gy[i]
                    (P.exile if how == "flashback" else P.gy).append(c)
                    break
            s.flashed_back(P, opp, c)

    def sorcery_now(s, P, opp, c, first):
        """Would P cast this sorcery now? The same tests main_phase makes on a card in hand."""
        if "reanimate" in c["roles"]:
            return s.worth_reanimating(P, c)
        if "sweeper" in c["roles"]:
            return False
        if "removal" in c["roles"]:
            return s.removal_target(P, opp, c) is not None
        if c.get("discard"):
            return bool(opp.hand)
        if "modal" in c["roles"]:
            return s.modes_worth(P, c)
        return "draw" in c["roles"] or s.spell_does(P, opp, c) >= 2.0

    # ---- fading
    def fading(s, P, opp):
        """Upkeep: a fade counter comes off; a permanent with none left is sacrificed."""
        for b in [b for b in P.board if b.get("fade") is not None]:
            if b not in P.board:
                continue
            if b["fade"] <= 0:
                s.tell_card(P, b["card"]["face"], "fades away", kind="leaves")
                s.kill(P, b, why="is sacrificed")
            else:
                b["fade"] -= 1

    def parallax(s, P, opp):
        """Parallax Wave: fade counters exile creatures until it leaves. The last counter stays, for a turn more.
        Used on creatures that would block or that are worth more than a counter."""
        for w in [b for b in P.board if E.AUTO.get(b["card"]["face"], {}).get("parallax") and (b.get("fade") or 0) > 1]:
            flt = E.AUTO[w["card"]["face"]]["parallax"]
            while w["fade"] > 1:
                pool = [b for b in opp.board if flt.match(b["card"], ("opp",) + (("token",) if b["token"] else ()))
                        and not s.phased(opp, b) and not E.kw_has(b, "hexproof")]  # fmt: skip
                mine = sum(b["p"] for b in P.board if b["card"]["creature"] and not b["sick"])
                pool = [
                    b
                    for b in pool
                    if mine >= 3 or E.board_worth(b) >= 4 or b["token"] and b["p"] >= 3
                ]
                if not pool:
                    break
                b = max(pool, key=lambda b: b["p"] if b["token"] else E.board_worth(b))
                w["fade"] -= 1
                s.tell_card(P, w["card"]["face"], "exiles", b["card"]["face"], "until it leaves", kind="removal")
                s.exile_until(P, w, opp, b)

        for w in [
            b for b in P.board if E.AUTO.get(b["card"]["face"], {}).get("parallax_land") and (b.get("fade") or 0) > 1
        ]:
            pool = sorted(opp.lands, key=lambda l: -len(l["info"].get("c", "")))[: w["fade"] - 1]
            if len(opp.lands) >= 2 and pool:  # Parallax Tide: their lands, until it fades
                w["fade"] -= len(pool)
                opp.lands = [l for l in opp.lands if not any(l is x for x in pool)]
                opp.untapped = []  # tapped for mana in response, for what that's worth on our turn
                w.setdefault("held_lands", []).append((opp, pool))
                s.tell_card(
                    P,
                    w["card"]["face"],
                    "exiles",
                    E._names([l["name"] for l in pool]),
                    "until it leaves",
                    kind="removal",
                )
        for w in [
            b for b in P.board if E.AUTO.get(b["card"]["face"], {}).get("parallax_hand") and (b.get("fade") or 0) > 1
        ]:
            n = min(w["fade"] - 1, len(opp.hand))
            if n:  # Parallax Nexus: they choose what to exile
                w["fade"] -= n
                gone = sorted(opp.hand, key=lambda c: E.card_value(opp, c))[:n]
                opp.hand = [c for c in opp.hand if not any(c is x for x in gone)]
                w.setdefault("held_cards", []).append((opp, gone))
                s.tell_card(
                    P,
                    w["card"]["face"],
                    "exiles",
                    n,
                    "cards from",
                    s.whose(opp, False),
                    "hand until it leaves",
                    kind="discard",
                )

    def exile_until(s, P, host, V, b):
        """b leaves V's battlefield until host leaves P's (Parallax Wave, Static Prison)."""
        card = b["card"]
        while "_orig" in card or card.get("orig"):
            card = card.get("_orig") or card["orig"]
        was_cmd = b["cmd"]
        s.kill(V, b, exiled=True)
        if b["token"] or was_cmd or host is None:
            return
        host.setdefault("holds", []).append((V, card))

    def let_go(s, V, b):
        """b leaves the battlefield other than through kill(): Equipment falls off, Auras go to the graveyard, and
        what it held comes back."""
        if b.get("attached") is not None:
            s.detach(b)
        if b.get("on") is not None:
            s.unwear(b)
        raised = b.pop("animates", None)
        if raised is not None and any(raised is x for x in V.board):
            s.kill(V, raised, why="is sacrificed")
        for eq in b.get("equips", ()):
            eq["attached"] = None
        for aura in list(b.get("worn", ())):
            aura["on"] = None
            if any(aura is x for x in V.board):
                V.board = [x for x in V.board if x is not aura]
                s.bury(V, aura["card"])
        for aura in b.pop("auras", ()):  # a bestowed Aura is a creature again
            s.enter(V, aura, s.other(V), sick=False)
        s.release(b)

    def release(s, host):
        """host left the battlefield: what it held comes back under its owner's control."""
        if host.get("illusion"):  # Skyclave Apparition: an X/X instead, X the exiled card's mana value
            V, card = host.pop("illusion")
            if card["mv"] and any(x is card for x in V.exile):
                s.token(V, card["mv"], card["mv"], (), "Illusion", ("U",))
        for V, lands in host.pop("held_lands", ()):
            V.lands += lands
            s.tell(V, "gets", E._names([l["name"] for l in lands]), "back", kind="trigger")
        for V, cards in host.pop("held_cards", ()):
            V.hand += cards
            s.tell(V, "gets", len(cards), "cards back in hand", kind="trigger")
        for V, card in host.pop("holds", ()):
            if any(x is card for x in V.exile):
                V.exile = [x for x in V.exile if x is not card]
                s.tell(V, "gets", card["face"], "back", kind="trigger")
                s.enter(V, card, s.other(V))

    # ---- continuous bonuses
    def cond_ok(s, cond, P, src=None, card=None):
        """A condition from forge.condition(), evaluated now for P. card: the spell or permanent it's printed on."""
        kind = cond[0]
        own = card if card is not None else src["card"] if src else {}
        if kind == "paid":  # an optional cost: kicked, bargained
            return cond[1] in own.get("_paid", ())
        if kind == "from_gy":
            return bool(own.get("_from_gy")) == cond[1]
        if kind == "was_cast":
            return bool(own.get("_was_cast"))
        if kind == "gained":
            return P.gained[0] == s.turn_id and P.gained[1] > 0
        if kind == "counters":
            return forgemod.CMP[cond[2]](((src or {}).get("counters") or {}).get(cond[1], 0), cond[3])
        if kind == "word":
            return forgemod.ability_word(cond[1], s.expr_env(P, None))
        if kind == "svar":
            return forgemod.CMP[cond[2]](s.val(cond[1], P, src["card"] if src else card), s.val(cond[3], P, None))
        if kind == "present":
            _k, flt, zone, op, n = cond
            opp = s.other(P)
            if zone == "gy":
                k = sum(1 for c in P.gy if flt.match(c, ("you",)))
            elif zone == "hand":
                k = sum(1 for c in P.hand if flt.match(c, ("you",)))
            else:
                k = sum(1 for b in P.board if flt.match(b["card"], ("you",) + (("token",) if b["token"] else ())
                                                        + (("self",) if b is src else ())))  # fmt: skip
                k += sum(1 for b in opp.board if flt.match(b["card"], ("opp",) + (("token",) if b["token"] else ())))
                k += sum(1 for l in P.lands if flt.match(s.as_card(l), ("you",)))
                k += sum(1 for c in P.rock_cards if flt.match(c, ("you",)))
            return forgemod.CMP[op](k, n)
        if kind == "handled":  # "if it was a creature card": the cards the last effect moved
            return forgemod.CMP[cond[2]](sum(1 for c in s.handled if cond[1].match(c, ("you",))), cond[3])
        if kind == "never":
            return False
        if kind == "your_turn":
            return s.active is P
        if kind == "their_turn":
            return s.active is not P
        return False

    def as_card(s, land):
        c = land["card"]
        return dict(c, sub=tuple(c.get("sub", ())), types=tuple(set(c.get("types", ())) | {"Land"}))

    def refresh_statics(s):
        """Bonuses from static abilities (Dragon's Rage Channeler with delirium, a lord, a Construct token): each
        creature's total is worked out afresh, and only the change is applied."""
        for X in (s.us, s.op):
            src = [(b, r) for b in X.board for r in E.AUTO.get(b["card"]["face"], {}).get("buff", ())
                   if not s.phased(X, b) and "blank" not in b]  # fmt: skip
            if not src and not any(b.get("buffed") or b.get("construct") for b in X.board):
                for b in [b for b in X.board if b["card"]["creature"] and b["t"] <= 0]:
                    s.kill(X, b)  # state-based: toughness 0
                continue
            on = [(b, r, s.val(r["p"], X, b["card"]), s.val(r["t"], X, b["card"])) for b, r in src
                  if all(s.cond_ok(c, X, b) for c in r["cond"])]  # fmt: skip
            for b in X.board:
                if not b["card"]["creature"]:
                    continue
                p = t = 0
                kws = set()
                for o, r, bp, bt in on:
                    if r["who"] == "self":
                        hit = o is b
                    else:
                        rel = ("you",) + (("token",) if b["token"] else ()) + (("self",) if o is b else ())
                        hit = r["who"].match(b["card"], rel)
                    if hit:
                        p += bp
                        t += bt
                        kws |= set(r["kw"])
                if b.get("construct"):
                    n = s.artifacts(X)
                    p, t = p + n, t + n
                op, ot, okw = b.get("buffed") or (0, 0, set())
                kws -= b["kw"] - okw  # printed and granted keywords stay its own
                if (op, ot, okw) != (p, t, kws):
                    b["p"] += p - op
                    b["t"] += t - ot
                    b["kw"] = (b["kw"] - okw) | kws
                    b["buffed"] = (p, t, kws)
            for b in [b for b in X.board if b["card"]["creature"] and b["t"] <= 0]:
                s.kill(X, b)

    def colours_payable(s, P):
        """The most colours P could spend on one spell now, a different source for each."""
        left, n = [set(E.src_cols(x, True)) - {"C"} for x in P.untapped], 0
        for c in sorted("WUBRG", key=lambda c: sum(c in x for x in left)):
            src = min((x for x in left if c in x), key=len, default=None)
            if src is not None:
                left.remove(src)
                n += 1
        return n

    # ---- the initiative
    def venture(s, P, opp):
        """The next room of the Undercity, by the rooms players take in a race: a basic land; two +1/+1 counters;
        5 damage; a card; the best creature of the top ten with three +1/+1 counters and hexproof."""
        room = P.dungeon
        P.dungeon = (room + 1) % len(DUNGEON)
        s.tell(P, "enters the Undercity:", DUNGEON[room], kind="trigger")
        s._src = "the Undercity"
        if room == 0:
            pool = [c for c in P.lib if c["land"] and c["face"] in E.BASIC]
            if pool:
                w = max(pool, key=lambda c: E.card_value(P, c))
                if s.search_library(P, w) is not None:
                    P.hand.append(w)
        elif room == 1:
            s.run_atoms(P, opp, [("counters_on", 2, forgemod.Filter("Creature"))], None, dict(face="Forge"))
        elif room == 2:
            s.say("Trap! deals 5 damage to", s.obj(opp), who=P, kind="damage")
            s.expect(opp, -5)
            opp.life -= 5
        elif room == 3:
            P.draw(1, opp)
        else:
            top = [P.lib.pop(0) for _ in range(min(10, len(P.lib)))]
            crs = [c for c in top if c["creature"]]
            if crs:
                w = max(crs, key=E.threat_value)
                top = [c for c in top if c is not w]
                s.enter(P, w, opp)
                if P.board and P.board[-1]["card"] is w:
                    b = P.board[-1]
                    b["p"] += 3
                    b["t"] += 3
                    b["kw"] = b["kw"] | {"Hexproof"}
            s.rng.shuffle(top)
            P.lib += top

    def take_initiative(s, P, opp):
        P.initiative, opp.initiative = True, False
        s.tell(P, "takes the initiative", kind="monarch")
        s.venture(P, opp)

    # ---- copies
    def copy_token(s, P, opp, flt, attacking, keep, src):
        """A token copy of one of P's creatures: the one whose copy does most now (its entering counts)."""
        pool = [b for b in P.board if b["card"]["creature"] and b is not src and not b["token"] and not b["card"]["legendary"]
                and flt.match(b["card"], ("you",)) and not s.phased(P, b) and "_orig" not in b["card"]]  # fmt: skip
        if not pool:
            return
        etb = lambda c: 2 * len(E.AUTO.get(c["face"], {}).get("etb", ())) + (3 if c.get("removal") else 0)
        w = max(pool, key=lambda b: E.threat_value(b["card"]) + etb(b["card"]))
        card = dict(w["card"])
        s.tell(P, "creates", "a token copy of", card["face"], kind="token")
        n = len(P.board)
        s.enter(P, card, opp, sick=not attacking, token=True)  # a token before its own entering can kill it or trade it away
        b = next((b for b in P.board[n - 1 :] if b["card"] is card), None)
        if b is None:
            return
        if attacking:
            b.update(tapped=True, sick=False)
            s.joined_attack.append(b)
        if keep == "energy":
            b["rent"] = card["mv"]

    def end_of_turn(s, P, opp):
        """The end step's own business: tokens on loan, fleeting creatures, "at the beginning of your end step"."""
        while P.foods and len(P.untapped) >= 2 and P.life <= 12:
            P.foods -= 1
            P.untapped = P.untapped[2:]
            s.tell(P, "sacrifices", "a Food for 3 life", kind="life")
            s.expect(P, 3)
            P.life += 3
        for b in [b for b in P.board if b.get("rent") is not None]:
            n = b.pop("rent")
            if P.energy >= n:
                P.energy -= n
                s.tell(P, "pays", n, "energy to keep the", b["card"]["face"], "copy", kind="pay")
            else:
                s.kill(P, b, why="is sacrificed")
        for b in [b for b in P.board if b.get("warp")]:
            P.board = [x for x in P.board if x is not b]
            s.let_go(P, b)
            card = dict(b["card"], warped=True)
            P.hand.append(card)
            s.tell(P, "exiles", card["face"], "(warp): it can be cast again later", kind="leaves")
        for b in [b for b in P.board if b.get("fleeting")]:
            s.kill(P, b, exiled=b["fleeting"] == "Exile", why="is sacrificed" if b["fleeting"] == "Sacrifice" else "")
        for b in list(P.board):
            atoms = E.AUTO.get(b["card"]["face"], {}).get("end")
            if atoms and b in P.board and not s.phased(P, b):
                s.run_atoms(P, opp, atoms, b, b["card"])

    # ---- triggers and choices the rules above need
    def creature_entered(s, P, opp, c, me=None):
        """ "Whenever a creature you control enters" on P's other permanents, tokens among them. me: its board entry."""
        s.just_in = me
        if me is not None and c["creature"] and P.surge == s.turn_id:  # The Naked Time's second chapter
            s.grow(P, me, 1)
            me["kw"], me["sick"] = set(me["kw"]) | {"Haste"}, False
        rel = ("you",) + (("token",) if me is not None and me["token"] else ())  # "another nontoken Cat" (Arahbo)
        for b in list(P.board):
            if b["card"] is c or b not in P.board or s.phased(P, b):
                continue
            for a in E.AUTO.get(b["card"]["face"], {}).get("creature_in", ()):
                if a[1].match(c, rel) and s.entering < 25:  # two of them can feed each other without end
                    s.entering += 1
                    s.run_atoms(P, opp, a[2], b, b["card"])
                    s.entering -= 1

    def dig_until(s, P, opp, flt, attacking):
        """Reveal until a creature card, put it onto the battlefield, the rest on the bottom (Raph & Mikey)."""
        rest = []
        while P.lib:
            c = P.lib.pop(0)
            if flt.match(c, ("you",)):
                s.rng.shuffle(rest)
                P.lib += rest
                s.tell(P, "reveals", c["face"], "and puts it onto the battlefield", kind="tutor")
                s.enter(P, c, opp)
                b = next((b for b in P.board if b["card"] is c), None)
                if b is not None and attacking:
                    b.update(tapped=True, sick=False)
                    s.joined_attack.append(b)
                return
            rest.append(c)
        P.lib = rest

    def shrink_target(s, P, opp, n):
        """The creature of opp's a -1/-1 counter does most to: one it kills, else the best one."""
        pool = [b for b in opp.board if b["card"]["creature"] and not s.phased(opp, b) and not E.kw_has(b, "hexproof")]
        dead = [b for b in pool if b["t"] <= n]
        worth = lambda b: b["p"] + 0.5 * b["t"] if b["token"] else E.board_worth(b)
        return max(dead or pool, key=worth, default=None)

    def reanimator(s, P):
        """Does P's list bring creatures back from the graveyard?"""
        if P.name not in s.gy_plan:
            n = sum(1 for c in P.lib + P.hand + P.gy if "reanimate" in c["roles"] or c["face"] == "Animate Dead")
            s.gy_plan[P.name] = n >= 3 or P.cmd is not None and bool(P.cmd.get("gy_return"))
        return s.gy_plan[P.name]

    def discard_value(s, P, c):
        """What a card is worth keeping over discarding: a reanimator deck throws its fatty away first."""
        v = E.card_value(P, c)
        if c["creature"] and c is not P.cmd and E.threat_value(c) >= 8 and c["mv"] > len(P.lands) and s.reanimator(P):
            return -1.0 if not any(x["creature"] and E.threat_value(x) >= 8 for x in P.gy) else v
        if P.storm and c["inst_sorc"] and "counter" not in c["roles"]:
            return v + 4  # with Ral's emblem a cantrip is worth a hand, and burn the game
        if c["face"] == standard_cards.THEORIX and any(x["face"] == standard_cards.SPIDER_MAN for x in P.hand):
            return min(v, 0.5) if not any(x["face"] == standard_cards.THEORIX for x in P.gy) else v  # better in the graveyard
        return v

    def entomb(s, P, n, flt):
        """Entomb: the best creature to reanimate into the graveyard."""
        for _ in range(n):
            pool = [c for c in P.lib if flt.match(c, ("you",))]
            if not pool:
                return
            w = max(pool, key=lambda c: E.threat_value(c) if c["creature"] else 0)
            if s.search_library(P, w) is None:
                return
            s.tell(P, "puts", w["face"], "from the library into the graveyard", kind="tutor")
            s.bury(P, w)

    def suicidal(s, P, c):
        """Would casting c cost P its last life (Thoughtseize at 2)?"""
        au = E.AUTO.get(c["face"], {})
        loss = sum(s.val(a[1], P, c) for a in [*au.get("spell", ()), *au.get("etb", ())] if a[0] == "lose")
        loss += (
            (c.get("extra_cost") or [("", 0)])[0][1] if c.get("extra_cost") and c["extra_cost"][0][0] == "life" else 0
        )
        if any(a[0] == "lose_mv" for a in au.get("spell", ())):  # Reanimate
            pick = s.reanimate_pick(P, "any", forgemod.Filter("Creature"))
            loss += pick[0]["mv"] if pick else 0
        return loss > 0 and P.life - loss <= min(P.floor, 2)

    def does_nothing(s, P, opp, c):
        """A spell that would do nothing worth a card now (Jolted Awake with an empty graveyard), or whose cards
        would be the last of the library."""
        spell = E.AUTO.get(c["face"], {}).get("spell", ())
        n = sum(s.val(a[1], P, c) for a in spell if a[0] == "draw") + (c.get("draw") or 0)
        if n and n >= len(P.lib) - 1 and P.had_library:
            return True
        if s.waits_to_copy(P, c):
            return True
        back = [a[1] for a in spell if a[0] == "reanimate_energy"]
        if back and not any(E.matches(x, back[0]) for x in P.gy):
            return True  # no target
        if c["inst_sorc"] and c.get("forge") and not s.plays(c):
            return s.spell_payoff(P) < 1.0  # no part of it is played: a card and mana for nothing
        busy = {"draw", "removal", "discard", "sweeper", "modal", "reanimate", "silence", "ramp"}
        if not c["inst_sorc"] or not c.get("forge") or not spell or c["roles"] & busy or c["face"] in s.piece_names:
            return False
        return s.spell_does(P, opp, c) <= 0.5

    def plays(s, c):
        """Does the engine play any part of spell c?"""
        if c["roles"] or c.get("spree") or c.get("modes") or c["face"] in E.SPECIAL or c["face"] in staples.CARDS:
            return True
        return bool(E.AUTO.get(c["face"], {}).get("spell")) or bool({c["face"], c["name"]} & E.named_in_engine())

    def x_too_small(s, P, opp, c, srcs):
        """An X spell with too little left for X to be worth the card."""
        k = c.get("x_creature")
        if c.get("x_etb"):
            r = E.castable(P, c, srcs)
            return bool(r) and len(srcs) - len(r[0]) < 2
        if not k and not (c.get("x_spell") and not c["creature"]):
            return False
        r = E.castable(P, c, srcs)
        left = len(srcs) - len(r[0]) if r else 0
        if k:
            return left // k < 2
        if len([x for x in P.hand if x is not P.cmd]) > 7:
            return False
        s.x_paid = left
        atoms = E.AUTO.get(c["face"], {}).get("spell", ())
        if any(a[0] == "tutor" and a[1] == "battlefield" for a in atoms):
            flt = next(a[2] for a in atoms if a[0] == "tutor")
            ctx = lambda e: s.val(e, P, c)
            best = max((E.threat_value(x) for x in P.lib if flt.match(x, ("you",), ctx)), default=0)
            return best < 4 and best < len(srcs) + 1.5
        return left < 2

    def wires(s, P, orb, lands_up):
        """Tangle Wire taps one permanent a fade counter; under Winter Orb one land untaps."""
        n = 0
        for X in (s.us, s.op):
            for b in X.board:
                if E.AUTO.get(b["card"]["face"], {}).get("tangle"):
                    n += b.get("fade") or 0
        if orb:
            lands = P.land_mana()
            keep = min(len(lands), lands_up + 1)
            rest = list(P.untapped)
            for x in sorted(lands, key=len)[: len(lands) - keep]:
                if x in rest:
                    rest.remove(x)
            P.untapped = rest
        if n:
            idle = [b for b in P.board if (b["card"]["creature"] or E.is_artifact(b["card"])) and not b.get("tapped")
                    and not b.get("ramp")]  # fmt: skip
            spare = [b for b in idle if b.get("sick") or b["p"] <= 1 or not b["card"]["creature"]]
            for b in spare[:n]:
                b["tapped"] = True
            n -= min(n, len(spare))
            n_mana = min(n, len(P.untapped))
            P.untapped = P.untapped[n_mana:]
            for b in [b for b in idle if not b.get("tapped")][: n - n_mana]:
                b["tapped"] = True
            s.tell(P, "taps permanents for", "Tangle Wire", kind="trigger")

    # ---- commanders with a plan of their own
    def cmd_stays(s, V, card):
        """A commander that would rather be in the graveyard: its own ability brings it back with a friend."""
        back = card.get("gy_return")
        if not back:
            return False
        return any(b["token"] and back["sac"] in b["card"]["sub"] for b in V.board) and any(
            c["creature"] and E.threat_value(c) >= 5 for c in V.gy
        )

    def commander_step(s, P, opp):
        """Main phase 1: a commander's own mana or graveyard ability."""
        c = P.cmd
        if c is None:
            return
        flip = c.get("flip_ramp")
        for b in P.board:
            if (
                flip
                and b["cmd"]
                and b["card"]["face"] == c["face"]
                and not b.get("ramp")
                and not b["sick"]
                and not b.get("tapped")
            ):
                n = sum(1 for x in P.board if x["card"]["creature"] and x is not b)
                r = E.can_pay(P.untapped, *flip["cost"], False, P.life, P.floor)
                if r and n >= 2:
                    s.pay_mana(P, r)
                    b["ramp"], b["ramp_by"] = flip["colours"], "others"
                    s.tell(P, "transforms", c["face"], "into", flip["face"] + ":", n, "mana", kind="ability")
                    P.untapped = P.untapped + P.dork_mana(b)
        if c.get("discard_cost") and P.cmd_zone and P.discard_turn != s.turn_id and len(P.hand) > 1:
            for b in P.board:  # The Underworld Cookbook: a discard makes Asmoranomardicadaistinaculdacar castable
                ab = next((x for x in E.AUTO.get(b["card"]["face"], {}).get("activated", ()) if x["discard"] and x["tap"]
                           and not x["mana"]), None)  # fmt: skip
                if ab and not b.get("tapped") and not E.activation_blocked(P, b):
                    b["tapped"] = True
                    s.discard_worst(P, 1, why="to " + b["card"]["face"])
                    s.run_atoms(P, opp, ab["atoms"], b, b["card"])
                    break
        back = c.get("gy_return")
        if back and not P.cmd_zone and not any(b["cmd"] and b.get("owner", X) is P for X in (P, opp) for b in X.board):
            if not any(x is c for x in P.gy):  # exiled or shuffled away: its owner may put it in the command zone
                P.exile = [x for x in P.exile if x is not c]
                P.lib = [x for x in P.lib if x is not c]
                P.hand = [x for x in P.hand if x is not c]
                P.cmd_zone = True
                return
            s.gy_return(P, opp, c, back)

    def gy_return(s, P, opp, c, back):
        """Slimefoot and Squee: {1}{B}{R}{G}, sacrifice a Saproling: it and another creature card come back."""
        sac = next((b for b in P.board if b["token"] and back["sac"] in b["card"]["sub"]), None)
        r = E.can_pay(P.untapped, *back["cost"], False, P.life, P.floor)
        if sac is None or not r or any(a[0] in ("no_gy_enter", "no_cheat") for a, _b, _X in E.statics(P)):
            return
        s.pay_mana(P, r)
        s.kill(P, sac, why="is sacrificed")
        others = [x for x in P.gy if x["creature"] and x is not c]
        w = max(others, key=E.threat_value, default=None)
        s.tell(
            P,
            "activates",
            c["face"],
            "from the graveyard, returning it" + (f" and {w['face']}" if w else ""),
            kind="reanimate",
        )
        P.gy = [x for x in P.gy if x is not c and x is not w]
        s.enter(P, c, opp, cmd=True)
        if w is not None:
            s.enter(P, w, opp)
            P.stats["reanimations"] += 1

    def tether(s, P, aura, size):
        """Animate Dead on the creature it raised: a change of size, and the two leave together."""
        x = s.last_reanimated
        b = next((b for b in P.board if x is not None and b["card"] is x), None)
        if not any(aura is y for y in P.board):
            return
        if b is None:  # nothing came back: an Aura with nothing to enchant
            P.board = [y for y in P.board if y is not aura]
            s.bury(P, aura["card"])
            return
        aura["animates"] = aura["on"] = b
        aura["gives"], aura["granted"] = size, set()
        b["p"] += size[0]
        b["t"] += size[1]
        b.setdefault("worn", []).append(aura)

    # ---- blinking
    def blink_value(s, P, b):
        """What exiling b and returning it does: its entering again, a fleeting creature kept, a fresh Wave."""
        c = b["card"]
        if b["token"] or "_orig" in c:
            return -9.0
        if b.get("warp"):  # it stays instead of leaving at the end step
            return E.threat_value(c) + 2.0 * len(E.AUTO.get(c["face"], {}).get("etb", ()))
        v = 2.0 * len([a for a in E.AUTO.get(c["face"], {}).get("etb", ()) if a[0] not in ("noop", "lose")])
        sp = E.SPECIAL.get(c["face"], {})
        v += 2.0 * sum(1 for k in sp if k.startswith("etb") or k in ("atraxa", "monarch", "kefka", "bowmasters"))
        v += 2.0 if sp.get("atraxa") else 0
        if c["creature"] and c.get("removal") and s.removal_target(P, s.other(P), c) is not None:
            v += 3.0
        if b.get("fleeting"):
            v += E.threat_value(c)
        return v

    def blink_pick(s, P, flt, src):
        pool = [b for b in P.board if b is not src and flt.match(b["card"], ("you",)) and not s.phased(P, b)
                and not (b["card"]["pw"] and b["cmd"])]  # fmt: skip
        b = max(pool, key=lambda b: s.blink_value(P, b), default=None)
        return b if b is not None and s.blink_value(P, b) > 0 else None

    def blink(s, P, opp, b, plus=0):
        """Exile b and return it to the battlefield under P's control, with plus +1/+1 counters (Daydream)."""
        card, cmd = b["card"], b["cmd"]
        while "_orig" in card or card.get("orig"):
            card = card.get("_orig") or card["orig"]
        s.tell(P, "blinks", card["face"], kind="trigger")
        P.board = [x for x in P.board if x is not b]
        s.let_go(P, b)
        s.enter(P, card, opp, cmd=cmd)
        back = next((x for x in reversed(P.board) if x["card"] is card), None)
        if plus and back is not None and card["creature"]:
            s.grow(P, back, plus)

    # ---- sacrifice outlets
    def fodder(s, P, flt, src):
        """Creatures an ability of src could sacrifice, cheapest first."""
        pool = [b for b in P.board if not s.phased(P, b)
                and flt.match(b["card"], ("you",) + (("token",) if b["token"] else ()) + (("self",) if b is src else ()))]  # fmt: skip
        return sorted(pool, key=lambda b: s.keep_value(P, b))

    def keep_value(s, P, b):
        """What P loses by sacrificing b: a token its body, a card its worth."""
        if b.get("fleeting"):
            return 0.0
        v = b["p"] + 0.5 * b["t"] if b["token"] else E.board_worth(b)
        if b.get("trinket"):
            v = standard.WORTH[b["trinket"]]
        if E.AUTO.get(b["card"]["face"], {}).get("dies"):
            v -= 1.5
        return max(0.3, v) - s.sac_payoff(P, b)

    def sac_outlet(s, P, opp, b, ab):
        """Goblin Bombardment, Yawgmoth, Walking Ballista: used again and again while it pays, all in when it kills."""
        hit = next((s.val(a[1], P) for a in ab["atoms"] if a[0] == "ping" and len(a) > 3 and a[3] or a[0] == "burn"), 0)
        for _ in range(20):
            if b not in P.board or ab.get("boast") and b.get("boasted") == s.turn_id:
                return
            if s.spent_limit(b, ab, P):
                return
            if ab["tap"] and (b.get("tapped") or b["card"]["creature"] and b["sick"]):
                return
            if ab["life"] and P.life <= ab["life"] + 3:
                return
            if ab["mana"]:
                r = E.can_pay(P.untapped, *E.parse_cost(ab["mana"]), False, P.life, P.floor)
                if not r:
                    return
            pool = s.fodder(P, ab["sac"], b) if ab.get("sac") else []
            uses = len(pool) if ab.get("sac") else (b.get("counters") or {}).get("P1P1", 0)
            if not uses:
                return
            free = not ab["tap"] and not ab["mana"]
            kill = free and uses * hit + sum(s.sac_burn(P, x) for x in pool) >= opp.life
            cost = s.keep_value(P, pool[0]) if pool else 1.2
            if pool and pool[0] is b and not kill:
                return
            if not kill and s.mode_value(P, opp, ab["atoms"]) - cost - 0.2 * ab["life"] < 0.8:
                return
            if ab["mana"]:
                s.pay_mana(P, r)
            if ab["tap"]:
                b["tapped"] = True
            if ab["life"]:
                s.expect(P, -ab["life"])
                P.life -= ab["life"]
            name = b["card"]["face"]
            if ab.get("boast"):
                b["boasted"] = s.turn_id
            if pool:
                s.sacrificed_mv = 0 if pool[0]["token"] else pool[0]["card"]["mv"]
                s.sacrificed_power = pool[0]["p"]
                s.tell(P, "activates", name + ", sacrificing", E._face(pool[0]), kind="ability")
                s.kill(P, pool[0], why="is sacrificed")
            else:
                b["counters"]["P1P1"] -= 1
                b["p"] -= 1
                b["t"] -= 1
                s.tell(P, "removes a counter from", name, kind="ability")
            P.stats["activations"] += 1
            s.used(b, ab)
            s.run_atoms(P, opp, ab["atoms"], b if b in P.board else None, b["card"])
            if b in P.board and b["card"]["creature"] and b["t"] <= 0:
                s.kill(P, b)
                return

    def pod(s, P, opp, b, ab):
        """Birthing Pod: the sacrifice and the creature it finds, chosen together. True if used."""
        flt = next(a[2] for a in ab["atoms"] if a[0] == "tutor")
        best = None
        for x in s.fodder(P, ab["sac"], b):
            s.sacrificed_mv = 0 if x["token"] else x["card"]["mv"]
            ctx = lambda e: s.val(e, P, None)
            for c in P.lib:
                if c["creature"] and flt.match(c, ("you",), ctx):
                    v = E.threat_value(c) + 1.5 * len(E.AUTO.get(c["face"], {}).get("etb", ())) - s.keep_value(P, x)
                    if best is None or v > best[0]:
                        best = (v, x, c)
        if best is None or best[0] < 2:
            return False
        g, pips = E.parse_cost(ab["mana"])
        r = E.can_pay(P.untapped, g, pips, True, P.life, P.floor)
        if not r:
            return False
        s.pay_mana(P, r)
        b["tapped"] = True
        s.tell(P, "activates", b["card"]["face"] + ", sacrificing", E._face(best[1]), kind="ability")
        mv = 0 if best[1]["token"] else best[1]["card"]["mv"]
        s.kill(P, best[1], why="is sacrificed")
        s.sacrificed_mv = mv
        ctx = lambda e: s.val(e, P, None)
        pool = [c for c in P.lib if c["creature"] and flt.match(c, ("you",), ctx)]  # the sacrifice may have drawn it
        w = next((c for c in pool if c is best[2]), max(pool, key=E.threat_value, default=None))
        if w is not None and s.search_library(P, w) is not None:
            s.tell(P, "searches for", w["face"] + ", putting it onto the battlefield", kind="tutor")
            s.enter(P, w, opp)
        return True


from . import engine as E  # noqa: E402  (after the class: engine imports this module as it loads)
from . import forge as forgemod  # noqa: E402
from . import standard, standard_cards, staples  # noqa: E402
