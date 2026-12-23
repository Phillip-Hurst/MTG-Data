"""
Cards of the current Standard decks, and the shared mechanics they need: artifact tokens with an ability (Clue, Lander,
Map, Mutagen, Treasure), Sagas, optional costs (kicker, bargain, offspring, teamwork, gift), spree, prepared spells, plot,
Vehicles, earthbent lands, "whenever you gain life", "whenever you sacrifice", crimes, and burn aimed at the player.

ATOMS are the effects played here: do_<name> plays one, worth_<name> says what it's worth now in threat_value units.
Single cards are in standard_cards.py. engine.Game mixes Standard in.
"""

import collections
import itertools

from mtg_data.sim import forge as forgemod

AXONIL = "Ojer Axonil, Deepest Might"
ORIGINS = "Esper Origins"
JACE = "Jace"  # the token "empower Jace" makes

ATOMS = frozenset(
    [
        "trinket",
        "land_search",
        "reanimate_total",
        "bounce_all",
        "earthbend",
        "empower",
        "tap",
        "fight",
        "prepare",
        "shed",
        "explore",
        "discard_unless",
        "mark",
        "counters_entered",
        "impulse",
        "counters_all",
        "rebuy",
    ]
)
# What an artifact token is worth keeping over sacrificing, in threat_value units, and the mana to crack one
WORTH = {"Treasure": 1.2, "Clue": 1.1, "Lander": 1.0, "Map": 0.9, "Mutagen": 1.0}
CRACK = {"Clue": 2, "Lander": 2, "Map": 1, "Mutagen": 1}
F = forgemod.Filter
# Lands with an ability worth spare mana: cost beyond tapping the land, when ("main" for sorcery speed), what it does
LANDS = {
    "Ba Sing Se": ("{2}{G}", "main", (("earthbend", 2),)),
    "Abandoned Air Temple": ("{3}{W}", "main", (("counters_all", 1, F("Creature.YouCtrl")),)),
    "Fountainport": ("{4}", "end", (("treasure", 1),)),
    "Agna Qel'a": ("{2}{U}", "end", (("draw", 1), ("loot_discard", 1))),
    "Theorist's Sanctum": ("{2}{U}", "end", (("empower", 2),)),
    "The Lonely Mountain": ("{4}{R}", "main", (("token", 1, 2, 2, (), ("Dwarf", ("R",))),)),
    "Cori Mountain Monastery": ("{3}{R}", "end", (("impulse", 1, True),)),
}


class Standard:
    """Mixed into engine.Game."""

    # ------------------------------------------------------------------ artifact tokens
    def trinket(s, P, kind, n=1, tapped=False):
        """Create n artifact tokens of a kind. A Treasure's mana joins what P can spend now, unless it's tapped."""
        for _ in range(n):
            card = dict(name="token", face=kind, creature=False, types=("Artifact",), sub=(kind,), sup=(), kw=set(), mv=0,
                        colors=(), roles=set(), p=None, tough=None, pw=False, legendary=False, inst_sorc=False,
                        instant=False, land=None, mdfc=None, text="", g=0, pips=[])  # fmt: skip
            b = dict(card=card, p=0, t=0, sick=False, kw=set(), token=True, cmd=False, loyalty=None, uid=s.next_uid(),
                     since=s.turn_id, trinket=kind)  # fmt: skip
            if tapped:
                b["tapped"] = True
            P.board.append(b)
            if kind == "Treasure" and not tapped:
                P.untapped = P.untapped + [E.TREASURE]
            s.arrived(P, b)
            s.creature_entered(P, s.other(P), card, b)
        if n:
            word = ("an " if kind[0] in "AEIOU" else "a ") + kind if n == 1 else f"{n} {kind}s"
            s.tell(P, "creates", word, kind="token")

    def sync_treasure(s, P):
        """The Treasures whose mana P has just spent are sacrificed."""
        up = [b for b in P.board if b.get("trinket") == "Treasure" and not b.get("tapped")]
        if up:
            for b in up[P.untapped.count(E.TREASURE) :]:
                s.kill(P, b, why="is sacrificed")

    def spare_mana(s, P, n, when):
        """A payment of n generic from mana nothing in P's hand needs on the other player's turn, or None. Treasure
        isn't spent on it."""
        srcs = P.untapped
        plain = [i for i, x in enumerate(srcs) if x != E.TREASURE and x[-1:] not in ("*", "!")]
        if len(plain) < n:
            return None
        if when == "main":
            held = [k for k in P.hand if k["instant"] and k["roles"] & {"counter", "removal"}
                    and E.castable(P, k, srcs, opp_turn=True)]  # fmt: skip
            left = E.spend(srcs, tuple(plain[-n:]))
            if held and not any(E.castable(P, k, left, opp_turn=True) for k in held):
                return None
        return tuple(plain[-n:]), 0

    def use_trinkets(s, P, opp, when):
        """Crack Clues, Landers, Maps and Mutagens with mana to spare. when: "main" (our second main phase) or "end" (the
        end of their turn, for the ones that aren't sorcery speed)."""
        order = ("Lander", "Mutagen", "Map", "Clue") if when == "main" else ("Lander", "Clue")
        for kind in order:
            for b in [b for b in P.board if b.get("trinket") == kind and not b.get("tapped")]:
                mine = [x for x in P.board if x["card"]["creature"] and not s.phased(P, x)]
                if kind in ("Map", "Mutagen") and not mine:
                    break
                if kind == "Lander" and (
                    len(P.lands) >= 9 or not any(c["land"] and "Basic" in c["sup"] for c in P.lib)
                ):
                    break
                if kind == "Clue" and len(P.lib) < 4:
                    break
                r = s.spare_mana(P, CRACK[kind], when)
                if r is None or b not in P.board:
                    break
                s.pay_mana(P, r)
                s.kill(P, b, why="is sacrificed")
                if kind == "Clue":
                    s._src = "a Clue"
                    P.draw(1, opp)
                elif kind == "Lander":
                    s.put_land(P, opp, F("Land.Basic"))
                else:
                    w = max(mine, key=lambda x: (not x["sick"], E.board_worth(x)))
                    if w in P.board:
                        s.explore(P, opp, w) if kind == "Map" else s.grow(P, w, 1, " (Mutagen)")

    def explore(s, P, opp, b):
        """Reveal the top card: a land goes to hand; anything else is a +1/+1 counter, and it stays or goes."""
        if not P.lib:
            return
        c = P.lib.pop(0)
        s.tell_card(P, E._face(b), "explores:", c["face"], kind="look")
        if c["land"]:
            P.hand.append(c)
            return
        if b in P.board:
            s.grow(P, b, 1)
        if E.card_value(P, c) >= E.SCRY_KEEP:
            P.lib.insert(0, c)
        else:
            s.bury(P, c)

    def put_land(s, P, opp, flt, tapped=True):
        """A land from P's library onto the battlefield: the one that adds a colour."""
        pool = [c for c in P.lib if c["land"] and "fetch" not in c["land"][0] and flt.match(c, ("you",))]
        if not pool:
            s.search_library(P, None)
            return False
        have = set("".join(l["info"]["c"] for l in P.lands))
        w = max(pool, key=lambda c: (len(set(c["land"][0]["c"]) - have), len(c["land"][0]["c"])))
        if s.search_library(P, w) is None:
            return False
        info = s.choose_basic(P, w["land"][0]) if w["land"][0].get("chooses") else w["land"][0]
        P.lands.append(dict(info=info, ready=P.turn + 1 if tapped else P.turn, name=w["face"], card=w, since=s.turn_id))
        if not tapped and s.active is P:
            P.untapped = P.untapped + [info["c"]]
        s.tell(P, "puts", w["face"], "onto the battlefield" + (" tapped" if tapped else ""), kind="land_extra")
        s.landfall(P, opp)
        return True

    # ------------------------------------------------------------------ events
    def no_gain(s):
        """Sunspine Lynx: players can't gain life."""
        return any(a[0] == "no_gain" for X in (s.us, s.op) for b in X.board
                   for a in E.AUTO.get(b["card"]["face"], {}).get("static", ()))  # fmt: skip

    def watch(s, P, when, *more):
        """Run P's "whenever" abilities of one kind."""
        for b in list(P.board):
            atoms = E.AUTO.get(b["card"]["face"], {}).get(when)
            if atoms and any(x is b for x in P.board) and not s.phased(P, b):
                s.run_atoms(P, s.other(P), atoms, b, b["card"])

    def watch_of(s, P, when, c, rel):
        """The same, for abilities that name what they watch: [("of", filter, atoms)], c being what happened."""
        for b in list(P.board):
            for a in E.AUTO.get(b["card"]["face"], {}).get(when, ()):
                if any(x is b for x in P.board) and not s.phased(P, b) and a[1].match(c, rel):
                    s.run_atoms(P, s.other(P), a[2], b, b["card"])

    def legend_rule(s, P, b):
        """Two legendary permanents with one name under one player's control: one goes to the graveyard (CR 704.5j). The
        planeswalker with more loyalty stays, or the creature that can attack."""
        twin = next(
            (
                x
                for x in P.board
                if x is not b
                and x["card"].get("legendary")
                and x["card"]["face"] == b["card"]["face"]
                and (x["card"].get("orig") or x["card"]).get("name") == (b["card"].get("orig") or b["card"]).get("name")
            ),
            None,
        )
        if twin is None or b not in P.board:
            return
        worth = lambda x: ((x.get("loyalty") or 0) + (0 if x.get("walked") == s.turn_id else 1) if x["card"]["pw"] else
                           x["p"] + x["t"] + 2 * (not x["sick"]) + 3 * bool(x["cmd"]))  # fmt: skip
        s.kill(P, min((twin, b), key=worth), why="goes to the graveyard (the legend rule)")

    def spare_legend(s, P, c):
        """c is a legend P already controls: casting it is only worth what its entering does."""
        if not c.get("legendary") or c["inst_sorc"]:
            return False
        have = next((b for b in P.board if b["card"]["face"] == c["face"] and b["card"].get("legendary")), None)
        if have is None:
            return False
        if c["pw"]:
            return (have.get("loyalty") or 0) >= (c.get("loyalty") or 0) and have.get("walked") != s.turn_id
        return s.etb_worth(c) < 3.0

    def life_gained(s, P):
        """Whenever P gains life (Amalia, Starscape Cleric)."""
        if s.gain_depth < 12:
            s.gain_depth += 1
            s.watch(P, "life_gain")
            s.gain_depth -= 1

    def drew(s, P, foe, n, before):
        """P drew n cards, having drawn before this turn."""
        if foe is not None and foe is not P:
            for _ in range(n):
                s.watch(foe, "opp_drew")  # Razorkin Needlehead
        if before < 2 <= before + n:
            s.watch(P, "second_draw")  # Tiger-Seal

    def burned(s, P, V):
        """P's side dealt noncombat damage to V."""
        s.watch(P, "burned")  # Master of Barbs

    def axonil(s, P, V, src, n, players):
        """Ojer Axonil: a red source's noncombat damage to an opponent is at least Axonil's power. Asked before the target
        is chosen, so it's only counted when no creature dies to the damage."""
        big = max((b["p"] for b in P.board if b["card"]["face"] == AXONIL and not s.phased(P, b)), default=0)
        if big > n > 0 and players and "R" in ((src or {}).get("colors") or ()):
            mine = [b for b in V.board if b["card"]["creature"] and b["t"] <= n]
            if not mine or s.to_face or big >= V.life:
                s.to_face = s.to_face or big >= V.life
                return big
        return n

    def more(s, P, n):
        """+1/+1 counters about to go on a creature of P's: one more with Michelangelo, Weirdness to 11."""
        if n <= 0:
            return n
        return n + sum(E.AUTO.get(b["card"]["face"], {}).get("more_counters", 0) for b in P.board)

    def commit_crime(s, P):
        P.crime_turn = s.turn_id
        s.watch(P, "crime")

    def aimed(s, P, b):
        """P's spell or ability targets its own creature b: valiant, the first time each turn."""
        atoms = E.AUTO.get(b["card"]["face"], {}).get("valiant")
        if atoms and b.get("valiant_turn") != s.turn_id and b in P.board:
            b["valiant_turn"] = s.turn_id
            s.run_atoms(P, s.other(P), atoms, b, b["card"])

    def aimed_at(s, V, P, b):
        """P's spell or ability targets V's permanent b: a crime, and Surrak's or Pawpatch Recruit's trigger."""
        s.commit_crime(P)
        if b["card"]["creature"]:
            s.aimed_b = b
            s.watch(V, "aimed_at")
            s.aimed_b = None

    def gone(s, V, b, died, sacrificed, bounce):
        """b has left V's battlefield."""
        c = b["card"]
        l = b.pop("earth", None)
        if l is not None:  # an earthbent land comes back tapped when it dies or is exiled
            l.pop("earth", None)
            if bounce:
                V.lands = [x for x in V.lands if x is not l]
                V.hand.append(l["card"])
            elif any(x is l for x in V.lands):
                l["ready"] = V.turn + 1
                s.tell(V, "gets", l["name"], "back, tapped", kind="land_extra")
                s.landfall(V, s.other(V))
        if b.get("trinket") == "Treasure" and not b.get("tapped"):
            up = sum(1 for x in V.board if x.get("trinket") == "Treasure" and not x.get("tapped"))
            if V.untapped.count(E.TREASURE) > up:
                i = V.untapped.index(E.TREASURE)
                V.untapped = V.untapped[:i] + V.untapped[i + 1 :]
        n = (b.get("counters") or {}).get("P1P1", 0)
        if n and c["creature"]:
            for x in list(V.board):  # The Ooze: a Mutagen for each counter
                if E.AUTO.get(x["card"]["face"], {}).get("counter_leaves"):
                    s.trinket(V, "Mutagen", n)
        if died and b.get("dread") == s.turn_id:
            s.manifest_dread(V)
        if died:
            s.last_words(V, b)
        if died and c["creature"]:
            V.died = (s.turn_id, 1 + (V.died[1] if V.died[0] == s.turn_id else 0))
            if n and E.AUTO.get(c["face"], {}).get("fractal"):  # Ambitious Augmenter
                tk = s.token(V, n, n, (), "Fractal", ("G", "U"))
                tk["counters"] = {"P1P1": n}
            for X in (s.us, s.op):
                s.watch(X, "any_dies")  # Chainsaw
        if sacrificed:
            V.sacs = (s.turn_id, 1 + (V.sacs[1] if V.sacs[0] == s.turn_id else 0))
            s.watch_of(V, "sacrificed", c, ("you",) + (("token",) if b["token"] else ()))

    def sac_payoff(s, P, b):
        """What P's own permanents pay for sacrificing b: The Sackville-Bagginses, Biotech Specialist."""
        out = 0.0
        rel = ("you",) + (("token",) if b["token"] else ())
        for x in P.board:
            for a in E.AUTO.get(x["card"]["face"], {}).get("sacrificed", ()):
                if x is not b and a[1].match(b["card"], rel):
                    out += max(0.0, min(3.0, s.mode_value(P, s.other(P), a[2])))
            if E.AUTO.get(x["card"]["face"], {}).get("counts_sacs"):
                out += 0.6  # Obsessive Pursuit: a counter for each, on the next attack
        return out

    def sac_burn(s, P, b):
        """The damage P's other permanents do for sacrificing b (Biotech Specialist's 2 for each artifact)."""
        rel = ("you",) + (("token",) if b["token"] else ())
        return sum(s.val(t[1], P) for x in P.board if x is not b and not s.phased(P, x)
                   for a in E.AUTO.get(x["card"]["face"], {}).get("sacrificed", ()) if a[1].match(b["card"], rel)
                   for t in a[2] if t[0] == "burn")  # fmt: skip

    def spell_cast(s, P, opp, c, n):
        """P cast c, its nth spell this turn: what watches for that beyond Game.on_cast."""
        if opp is not None:
            s.watch_of(opp, "opp_cast", c, ("opp",))  # Scalding Viper
            if E.AUTO.get(c["face"], {}).get("cast_self"):  # Ulamog: "when you cast this spell"
                s.run_atoms(P, opp, E.AUTO[c["face"]]["cast_self"], None, c)
        for b in list(P.board):  # increment (Strixhaven): more mana spent than its power or toughness
            if E.AUTO.get(b["card"]["face"], {}).get("increment") and s.spent > min(b["p"], b["t"]) and b in P.board:
                s.grow(P, b, 1, " (increment)")
        if n >= 2 and c["face"] == "Sage of the Skies" and not c.get("_copied"):
            s.tell(P, "copies", c["face"], kind="trigger")
            s.enter(P, dict(c, _copied=True, _cast=False), opp, token=True)
        if opp is not None and c.get("removal") and c["roles"] & {"discard"}:
            s.commit_crime(P)

    def flashed_back(s, P, opp, c):
        """After a spell cast from the graveyard has resolved."""
        if c["face"] == ORIGINS and any(x is c for x in P.exile):  # it enters as Summon: Esper Maduin
            P.exile = [x for x in P.exile if x is not c]
            card = s.other_face(P, c)
            s.tell(P, "puts", card["face"], "onto the battlefield", kind="trigger")
            s.enter(P, card, opp)

    def other_face(s, P, c):
        """The other face of a double-faced card, as a card that goes to every other zone as the front."""
        back = E.DB[c["name"]][1]
        E.DB.setdefault(back["faceName"], [dict(back, name=back["faceName"], layout="normal")])
        return dict(E.card_for(back["faceName"], P.ident or "WUBRG"), orig=c)

    # ------------------------------------------------------------------ Sagas
    def saga_enter(s, P, opp, b):
        b["chapter"] = 1
        s.run_chapter(P, opp, b)

    def run_chapter(s, P, opp, b):
        ch = E.AUTO[b["card"]["face"]]["chapters"]
        n = b["chapter"]
        if n <= len(ch) and ch[n - 1]:
            s.tell_card(P, b["card"]["face"], f"chapter {n}", kind="trigger")
            s.run_atoms(P, opp, ch[n - 1], b, b["card"])
        if n >= len(ch) and any(x is b for x in P.board):
            faces = E.DB.get(b["card"].get("name")) or [{}]
            if len(faces) > 1 and faces[0].get("layout") == "transform" and "Creature" in faces[1].get("types", ()):
                P.board = [x for x in P.board if x is not b]  # Kumano Faces Kakkazan: it returns as its other face
                s.release(b)
                s.enter(P, s.other_face(P, b["card"]), s.other(P))
            else:
                s.kill(P, b, why="is sacrificed after its last chapter")

    def sagas(s, P, opp):
        """After the draw step: a lore counter on each Saga."""
        for b in list(P.board):
            if E.AUTO.get(b["card"]["face"], {}).get("chapters") and b.get("chapter") and b.get("since") != s.turn_id:
                if any(x is b for x in P.board) and not s.phased(P, b):
                    b["chapter"] += 1
                    s.run_chapter(P, opp, b)

    # ------------------------------------------------------------------ optional costs
    def pay_extras(s, P, opp, c, tgt=None):
        """Kicker, offspring, bargain, blight, evidence, teamwork and gift: paid when it's worth it. Notes what was paid on
        the card (_paid). Returns words for the log."""
        c["_paid"] = ()
        paid, said = [], ""
        if c.get("kicker"):
            r = E.can_pay(P.untapped, *c["kicker"], E.kind_of(c), P.life, P.floor)
            if r and s.want_kicker(P, opp, c, tgt):
                P.untapped = E.spend(P.untapped, r[0])
                s.spent += len(r[0])
                paid.append("Kicked")
                said = " with kicker"
        if c.get("offspring"):
            r = E.can_pay(P.untapped, *c["offspring"], E.kind_of(c), P.life, P.floor)
            if r:
                P.untapped = E.spend(P.untapped, r[0])
                s.spent += len(r[0])
                paid.append("Offspring")
                said = " with offspring"
        if c.get("bargain"):
            b = s.bargain_fodder(P)
            if b is not None and (s.keep_value(P, b) <= 0.35 or s.want_kicker(P, opp, c, tgt, "Bargain")):
                paid.append("Bargain")
                said = f", bargaining {E._face(b)}"
                s.kill(P, b, why="is sacrificed")
        if c.get("teamwork"):
            team = s.team(P, c["teamwork"])
            if team:
                for b in team:
                    b["tapped"] = True
                paid.append("Teamwork")
                said = " with teamwork"
        if c.get("gift"):
            two = s.gift_modes(c)
            if two:
                c["removal"] = two[0]
            if s.want_gift(P, opp, c):
                paid.append("PromisedGift")
                said = " with a gift"
                c["removal"] = two[1] if two else c.get("removal")
                s.token(opp, c["gift"][0], c["gift"][1], c["gift"][2], c["gift"][3], c["gift"][4])
                opp.board[-1]["tapped"] = True
        kind, n = c.get("optional_cost") or ("", 0)
        if kind == "Blight" and P.life <= 12:
            pool = [b for b in P.board if b["card"]["creature"] and (b["t"] > n or b["token"] and b["p"] <= 1)]
            if pool:  # a -1/-1 counter on a creature of ours, for 2 life
                b = min(pool, key=lambda b: s.keep_value(P, b))
                b["p"], b["t"] = b["p"] - n, b["t"] - n
                paid.append("OptionalGenericCostPaid")
                if b["t"] <= 0:
                    s.kill(P, b)
        if kind == "CollectEvidence" and opp.gy:
            pool, got = sorted((x for x in P.gy if x["mv"]), key=lambda x: E.card_value(P, x)), []
            while pool and sum(x["mv"] for x in got) < n:
                got.append(pool.pop(0))
            if sum(x["mv"] for x in got) >= n:
                P.gy = [x for x in P.gy if not any(x is y for y in got)]
                P.exile += got
                paid.append("OptionalGenericCostPaid")
                s.name_and_exile(P, opp)
        c["_paid"] = tuple(paid)
        return said

    def want_kicker(s, P, opp, c, tgt, word="Kicked"):
        """Is the kicked half worth its mana: it kills something the plain spell doesn't, or it's going at the player."""
        if c["creature"]:
            return True
        c["_paid"] = ()
        small = s.removal_target(P, opp, c, plain=True) if c.get("removal") else None
        c["_paid"] = (word,)
        big = s.removal_target(P, opp, c, plain=True) if c.get("removal") else None
        c["_paid"] = ()
        if s.to_face or big is None:
            return word == "Kicked"
        worth = lambda b: 0 if b is None else E.board_worth(b) if not b["token"] else b["p"]
        toll = big["card"].get("ward_mana", 0)
        if word == "Kicked" and toll and len(P.untapped) - c["kicker"][0] - len(c["kicker"][1]) < toll:
            return False  # the kicker would leave nothing for its ward
        return worth(big) > worth(small)

    def bargain_fodder(s, P):
        """An artifact, enchantment or token cheap enough to give up for a bargained spell."""
        pool = [b for b in P.board if not s.phased(P, b) and (
            b["token"] and not b.get("earth") or {"Artifact", "Enchantment"} & set(b["card"]["types"]))]  # fmt: skip
        b = min(pool, key=lambda b: s.keep_value(P, b), default=None)
        return b if b is not None and s.keep_value(P, b) <= 1.0 else None

    def team(s, P, n):
        """Untapped creatures with total power n or more to tap for teamwork, or ()."""
        pool = sorted(
            (b for b in P.board if b["card"]["creature"] and not b.get("tapped") and b["p"] > 0), key=lambda b: b["p"]
        )
        out = []
        for b in pool:
            out.append(b)
            if sum(x["p"] for x in out) >= n:
                return out
        return ()

    def face_burn(s, P, opp, c, tgt):
        """Does burn that can hit anything go at the player: it was cast for that, it kills, or no creature is worth it?"""
        if c.get("modes") or c.get("spree"):
            return False
        a = next((a for a in E.AUTO.get(c["face"], {}).get("spell") or () if a[0] in ("removal", "ping")), None)
        if a is None or a[0] != "ping" or len(a) < 4 or not a[3]:
            return False
        return s.to_face or tgt is None or s.axonil(P, opp, c, s.val(a[1], P, c), True) >= opp.life

    def gift_modes(s, c):
        """The removal a gift chooses between, when c is a spell with a gift that has two."""
        got = [a[1] for a in E.AUTO.get(c["face"], {}).get("spell") or () if a[0] == "removal"] if c.get("gift") else []
        return got if len(got) == 2 else []

    def want_gift(s, P, opp, c):
        """Into the Flood Maw: promise the Fish when their best nonland permanent isn't a creature."""
        plain = s.removal_target(P, opp, dict(c, removal=dict(kind="bounce", flt=F("Creature")), gift=None))
        wide = s.removal_target(P, opp, dict(c, removal=dict(kind="bounce", flt=F("Permanent.nonLand")), gift=None))
        worth = lambda b: 0 if b is None else E.board_worth(b) if not b["token"] else b["p"]
        return worth(wide) > worth(plain) + 1.5

    def name_and_exile(s, P, opp):
        """Deadly Cover-Up with evidence: a card from their graveyard and every other copy."""
        w = max((x for x in opp.gy if not x["land"]), key=E.threat_value, default=None)
        if w is None:
            return
        n = 0
        for zone in ("hand", "lib", "gy"):
            cards = getattr(opp, zone)
            hit = [x for x in cards if x["face"] == w["face"]]
            n += len(hit) if zone == "hand" else 0
            setattr(opp, zone, [x for x in cards if x["face"] != w["face"]])
            opp.exile += hit
        s.rng.shuffle(opp.lib)
        s.tell(P, "exiles every", w["face"], "of", s.obj(opp), kind="discard")
        opp.draw(n, P) if n else None

    # ------------------------------------------------------------------ spree
    def spree_cost(s, P, c, srcs, opp_turn):
        """What a spree card costs now, for the modes worth choosing: (mana, life, "normal") or None. The modes are kept on
        the card (_modes)."""
        au = E.AUTO.get(c["face"], {})
        price, modes = au.get("mode_cost") or [], au.get("modes") or []
        opp = s.other(P)
        best = None
        for k in range(1, len(modes) + 1):
            for pick in itertools.combinations(range(len(modes)), k):
                if any(not modes[i] for i in pick):
                    continue
                counters = any(a[0] == "counter_mode" for i in pick for a in modes[i])
                if counters != bool(opp_turn and not s.flexing and c.get("counter")):
                    continue
                g, pips = E.cost_of(P, c)
                g, pips = g + sum(price[i][0] for i in pick), list(pips) + [x for i in pick for x in price[i][1]]
                r = E.can_pay(srcs, g, pips, E.kind_of(c), P.life, P.floor)
                if not r:
                    continue
                v = sum(s.spree_worth(P, opp, c, modes[i], pick) for i in pick if not counters)
                v += 6 if counters else 0
                if (counters or v > 1.0) and (best is None or v - 0.4 * len(r[0]) > best[0]):
                    best = (v - 0.4 * len(r[0]), pick, r)
        if best is None:
            return None
        c["_modes"] = best[1]
        return best[2][0], best[2][1], "normal"

    def spree_worth(s, P, opp, c, atoms, pick):
        v = 0.0
        for a in atoms:
            if a[0] == "reanimate_total" and len(pick) == 2:  # Lively Dirge entombs first
                back = s.best_total(P, a, P.gy + s.best_entomb(P, a))
                v += sum(E.threat_value(x) + s.etb_worth(x) for x in back)
            elif a[0] == "entomb" and len(pick) == 2:
                v += 0.0
            else:
                v += s.mode_value(P, opp, [a])
        return v

    # ------------------------------------------------------------------ burn at the player
    def burn_of(s, P, opp, c):
        """Damage c would do to the player now: spells with a target that may be a player."""
        if not c["inst_sorc"] or c.get("modes") or c.get("adventured"):
            return 0
        n = 0
        c["_paid"] = ("Kicked",) if c.get("kicker") and s.can_kick(P, c) else ()
        for a in E.AUTO.get(c["face"], {}).get("spell", ()):
            if a[0] == "ping" and a[3] or a[0] == "burn":
                k = s.val(a[1], P, c)
                n += k if a[0] == "burn" and len(a) > 2 else s.axonil(P, opp, c, k, True)
        c["_paid"] = ()
        return n

    def can_kick(s, P, c):
        g, pips = E.cost_of(P, c)
        return E.can_pay(
            P.untapped, g + c["kicker"][0], list(pips) + list(c["kicker"][1]), E.kind_of(c), P.life, P.floor
        )

    def burn_out(s, P, opp, when):
        """Burn at the player: all of it when it kills, and one spell with mana nothing else wanted once they're low or
        our hand is full of it. when: "main" (after combat), "end" (their end step, instants only) or "storm" (before
        anything else with Ral's emblem, and only to kill)."""
        was, s.to_face = s.to_face, True
        cards = [c for c in P.hand if (when != "end" or c["instant"]) and s.burn_of(P, opp, c) > 0]
        left, total, line = list(P.untapped), 0, []
        for c in sorted(cards, key=lambda c: c["mv"] / max(1, s.burn_of(P, opp, c))):
            r = E.castable(P, c, left)
            if r and r[2] == "normal":
                copies = 1 + len(line) + (P.casts_turn[1] if P.casts_turn[0] == s.turn_id else 0) if P.storm else 1
                left, total = E.spend(left, r[0]), total + copies * s.burn_of(P, opp, c)
                line.append(c)
        kill = total >= opp.life
        if not kill:
            aggro = s.position(P) == "aggro" and s.active is not P or s.position(P) == "aggro" and when == "main"
            deep = sum(1 for c in P.hand if s.burn_of(P, opp, c) > 0)
            low = opp.life <= 10 or deep >= 3 or P.turn >= 7
            chain = when == "end" and s.spell_payoff(P) >= 1.4  # each spell is a card
            some = aggro and low and when == "end" or aggro and opp.life <= 7 and line or chain
            line = line[:1] if some and not P.storm else []  # with Ral's emblem burn waits for the turn it kills
            if line and when == "main" and line[0]["instant"]:
                line = []  # an instant waits for their end step, in case a creature turns up
        for c in line:
            if c not in P.hand:
                continue
            r = E.castable(P, c, P.untapped)
            if r and r[2] == "normal":
                s.to_face = kill or s.removal_target(P, opp, c) is None  # cast for its card, it still takes a creature
                P.untapped, _ok = s.cast(P, c, P.untapped, opp)
        s.to_face = was

    def play_spree(s, P, opp, c):
        """The chosen modes, in the order printed. A counterspell mode has done its work on the stack."""
        au = E.AUTO.get(c["face"], {})
        for i in c.get("_modes", ()):
            atoms = [a for a in au["modes"][i] if a[0] != "counter_mode"]
            if atoms:
                s.say(
                    f"{c['face']}, mode chosen:",
                    (au.get("mode_text") or [""] * 9)[i] or f"mode {i + 1}",
                    who=P,
                    kind="mode",
                )
                s.run_atoms(P, opp, atoms, None, c)
        P.stats["modal_spells"] += 1

    # ------------------------------------------------------------------ order of play
    def menace(s, V, b):
        """What V's permanent b is worth killing: what it's worth, plus what it does for the rest of V's board every turn,
        less what killing it gives back."""
        v = E.board_worth(b) if not b["token"] else b["p"]
        au = E.AUTO.get(b["card"]["face"], {})
        others = sum(1 for x in V.board if x is not b and x["card"]["creature"])
        for a in au.get("combat", ()):
            if a[0] == "counters_all":  # Ouroboroid: its power on every creature, every turn
                v += min(9.0, 1.2 * max(1, b["p"]) * (others + 1))
        for f in au.get("buff", ()):
            if f["who"] != "self" and isinstance(f.get("p"), int):
                v += min(5.0, (f["p"] + 0.5 * f["t"]) * others) if isinstance(f.get("t"), int) else 0
        v += 2.0 if au.get("more_counters") and others else 0
        if au.get("fractal"):  # Ambitious Augmenter leaves its counters behind
            v -= max(0.0, b["p"] - (b["card"].get("p") or 0)) * 1.5
        return v - 0.7 * min(2, len(au.get("dies") or ()))

    def single_first(s, P, opp, srcs, sweep):
        """A removal spell comes before the sweeper when what matters most survives the sweep and there's no mana for both."""
        gain, _c, r, dies = sweep[:4]
        left = E.spend(srcs, r[0])
        for k in P.hand:
            if "removal" not in k["roles"] or k["creature"] or "sweeper" in k["roles"] or not E.castable(P, k, srcs):
                continue
            t = s.removal_target(P, opp, k)
            if t is not None and not dies(t) and s.menace(opp, t) > gain and not E.castable(P, k, left):
                return True
        return False

    def kill_bar(s, D, A, k):
        """How good a creature has to be for instant k at the end of the other player's turn or as they attack: a cheap
        spell takes a mana creature or a 1/1 flier, a dear one waits for more."""
        bar = 2.2 if k["mv"] <= 1 else 3.0
        if sum("removal" in x["roles"] for x in D.hand) >= 3 or D.life <= 10:
            bar -= 0.8
        return bar - min(1.0, s.spell_payoff(D))

    def spell_payoff(s, P):
        """What P's permanents give for each noncreature spell P casts: Anthropological Mission's card, Ral's loyalty."""
        v = 0.0
        for b in P.board:
            for a in E.AUTO.get(b["card"]["face"], {}).get("cast", ()):
                if a[0] == "draw":
                    v += 1.5 if (b.get("counters") or {}).get("QUEST", 3) >= 2 else 1.0
                elif a[0] == "token":
                    v += 1.5
                elif a[0] == "mark" and a[1] == "LOYALTY":
                    v += 0.6
        return v

    def before_the_land(s, P, opp):
        """A landfall creature castable without this turn's land comes down first, and the land triggers it."""
        if s.land_left(P) <= 0 or not any(c["land"] for c in P.hand):
            return
        pool = [c for c in P.hand if c["creature"] and E.AUTO.get(c["face"], {}).get("landfall")
                and (E.castable(P, c, P.untapped) or (0, 0, ""))[2] == "normal"
                and not s.exposed(P, c) and not s.spare_legend(P, c)]  # fmt: skip
        if pool:
            P.untapped, _ok = s.cast(P, max(pool, key=E.threat_value), P.untapped, opp)

    def removal_worth(s, rm, t):
        """What a removal effect is worth on permanent t. A bounce costs them the mana, and gives back what enters: a creature
        whose value was in entering is a present."""
        v = E.board_worth(t) if not t["token"] else t["p"] + 0.5 * t["t"]
        if rm.get("kind") != "bounce" or t["token"]:
            return v
        v = 0.7 * v - 1.2 * s.etb_worth(t["card"]) + (0.5 * v if t.get("equips") or t.get("worn") else 0)
        return max(0.0, v - (1.0 if t.get("stun") else 0))

    def sweep_modes(s, P, opp, c):
        """What the modes of c are worth now when one of them sweeps, or 0."""
        au = E.AUTO.get(c["face"], {})
        if c.get("spree") or not any(a[0] in ("command_sweep", "sweep_dmg", "sweep") for m in au.get("modes") or () for a in m or ()):
            return 0.0
        pick = s.best_modes(P, opp, c)
        if not any(a[0] in ("command_sweep", "sweep_dmg", "sweep") for _i, m in pick for a in m):
            return 0.0
        return sum(max(0.0, s.mode_value(P, opp, m)) for _i, m in pick)

    def name_type(s, P, info):
        """Cavern of Souls: the creature type most of P's creatures share, the ones in hand first."""
        n = collections.Counter()
        for zone, k in ((P.hand, 3), (P.lib, 1)):
            for c in zone:
                for x in c.get("sub") or () if c["creature"] else ():
                    n[x.lower()] += k
        best = max(sorted(n), key=lambda x: n[x], default=None)
        return dict(info, tribe=best) if best else info

    def sage_twice(s, P, c):
        """Sage of the Skies cast second in a turn is two of them."""
        return c["face"] == "Sage of the Skies" and P.casts_turn[0] == s.turn_id and P.casts_turn[1] >= 1

    def sage_lead(s, P):
        """The cheapest spell to cast before Sage of the Skies, with the mana there for both."""
        if P.casts_turn[0] == s.turn_id and P.casts_turn[1] or s.active is not P:
            return None
        sage = next((c for c in P.hand if c["face"] == "Sage of the Skies"), None)
        r = E.castable(P, sage, P.untapped) if sage is not None else None
        if not r:
            return None
        left = E.spend(P.untapped, r[0])
        pool = [c for c in P.hand if c is not sage and not c["land"] and not c["roles"] & {"counter", "pump", "sweeper"}
                and not c["instant"] and E.castable(P, c, left) and not s.does_nothing(P, s.other(P), c)
                and not s.spare_legend(P, c)
                and not ("removal" in c["roles"] and s.removal_target(P, s.other(P), c) is None)]  # fmt: skip
        return min(pool, key=lambda c: (c["mv"], -E.threat_value(c)), default=None)

    def worth_card(s, P, opp, c):
        """Is there something worth c, a removal spell, in the main phase? Not a token that's about to be spent anyway."""
        t = s.removal_target(P, opp, c)
        if t is None:
            return False
        extra = [a for a in E.AUTO.get(c["face"], {}).get("spell", ()) if a[0] in ("draw", "dig", "token")]
        return E.board_worth(t) >= 2.0 or bool(extra) or bool(c.get("modes"))

    # ------------------------------------------------------------------ mana left over
    def spare_step(s, P, opp):
        """Our second main phase, once spells are cast: what the mana left is good for."""
        s.prepared_step(P, opp, "main")
        s.jace_step(P, opp)
        s.flashback_step(P, opp, "main")
        s.gy_abilities(P, opp, "main")
        s.plot_step(P, opp)
        s.land_abilities(P, opp, "main")
        s.use_trinkets(P, opp, "main")

    def spare_end(s, P, opp):
        """The end of the other player's turn: instants bought for their cards or their damage, then abilities."""
        s.value_instants(P, opp)
        s.burn_out(P, opp, "end")
        s.prepared_step(P, opp, "end")
        s.flashback_step(P, opp, "end")
        s.gy_abilities(P, opp, "end")
        s.land_abilities(P, opp, "end")
        s.use_trinkets(P, opp, "end")

    def ambush(s, D, A):
        """The beginning of A's combat: D flashes in a creature that blocks well, or that taps an attacker, when that saves
        at least 3 damage or the game."""
        for k in sorted((c for c in D.hand if c["creature"] and c["instant"]), key=lambda c: -c["mv"]):
            if (
                not any(k is x for x in D.hand)
                or "counter" in k["roles"]
                or k.get("x_etb")
                or s.holds_piece(D, k)
                or s.exposed(D, k)
            ):
                continue
            r = E.castable(D, k, D.untapped, opp_turn=True)
            if not r or r[2] != "normal":
                continue
            ready = [
                b for b in A.board if b["card"]["creature"] and not b["sick"] and not b.get("tapped") and b["p"] > 0
            ]
            taps = next((s.val(a[1], D, k) for a in E.AUTO.get(k["face"], {}).get("etb", ()) if a[0] == "tap"), 0)
            held = sorted(ready, key=lambda b: -b["p"])[:taps]
            home = [b for b in A.board if b["card"]["creature"] and (b["sick"] or b.get("tapped"))]
            base = s.incoming(D, gone=home)
            saved = base - s.incoming(D, () if k.get("tapped_off_turn") else (k,), gone=home + held)
            if saved < 3 and not (saved > 0 and base >= D.life):
                continue
            s.pay_mana(D, r)
            s.spent = len(r[0])
            s.pay_extras(D, A, k)
            D.hand = [x for x in D.hand if x is not k]
            s.tell(D, "casts", k["face"], "at the beginning of", s.whose(A, False), "combat", kind="cast")
            s.on_cast(D, k, A)
            if s.fight(D, k, False, E.threat_value(k)) is None:
                s.enter(D, k, A, sick=False)
            else:
                s.bury(D, k)

    def value_instants(s, P, opp):
        """An instant held for its counterspell or its target all turn is cast for the rest of what it does, when that's
        worth the card (Jeskai Revelation, Three Steps Ahead)."""
        for k in sorted(
            (c for c in P.hand if c["instant"] and c["inst_sorc"] and c.get("forge")), key=lambda c: -c["mv"]
        ):
            if not any(k is x for x in P.hand) or s.holds_piece(P, k):
                continue
            if not (k.get("spree") or k.get("modes") or k["roles"] & {"removal", "counter"}) or k.get("x_spell"):
                continue
            s.flexing = True
            r = E.castable(P, k, P.untapped, opp_turn=True)
            s.flexing = False
            if not r or r[2] != "normal":
                continue
            au = E.AUTO.get(k["face"], {})
            if k.get("spree"):
                v = sum(s.mode_value(P, opp, au["modes"][i]) for i in k["_modes"])
            elif k.get("modes"):
                v = sum(max(0.0, s.mode_value(P, opp, m)) for _i, m in s.best_modes(P, opp, k))
            else:
                extra = [a for a in au.get("spell", ()) if a[0] not in ("removal", "counter_mode")]
                v = s.mode_value(P, opp, extra) if any(a[0] in ("draw", "dig", "token") for a in extra) else 0
            if v < (3.0 if k.get("spree") else 2.6 + 0.2 * k["mv"]) or len(P.hand) >= 7 and v < 1.5:
                continue
            s.pay_mana(P, r)
            s.spent = len(r[0])
            s.pay_extras(P, opp, k)
            P.hand = [x for x in P.hand if x is not k]
            s.tell(P, "casts", k["face"], "at the end of", s.whose(opp, False), "turn", kind="cast")
            s.on_cast(P, k, opp)
            if s.fight(P, k, False, max(4.0, v)) is None:
                s.resolve(P, k, opp)
            else:
                s.bury(P, k)

    def leylines(s):
        """Leylines in the opening hand begin the game on the battlefield."""
        for P in (s.us, s.op):
            for c in [c for c in P.hand if c.get("leyline")]:
                P.hand = [x for x in P.hand if x is not c]
                s.tell(P, "begins the game with", c["face"], "on the battlefield", kind="land_extra")
                s.enter(P, c, s.other(P), sick=False)

    def attack_declared(s, A, D, declared):
        """Whenever P attacks with creatures of a kind (Hired Claw), and what D does about the attack."""
        for b in list(A.board):
            for a in E.AUTO.get(b["card"]["face"], {}).get("attack_with", ()):
                if b in A.board and any(a[1].match(x["card"], ("you",)) for x in declared):
                    s.run_atoms(A, D, a[2], b, b["card"])
        s.wreck(D, A, declared)

    def second_combat(s, P, opp):
        """Fear of Missing Out with delirium: untap a creature and attack again."""
        b = next((b for b in P.board if b["card"]["face"] == "Fear of Missing Out" and b.get("attacked_turn") == P.turn
                  or b["card"]["face"] == "Fear of Missing Out" and b.get("again") == s.turn_id), None)  # fmt: skip
        if b is None or not forgemod.ability_word("Delirium", s.expr_env(P, None)):
            return
        w = max(
            (x for x in P.board if x["card"]["creature"] and x.get("tapped") and not x["sick"]),
            key=lambda x: x["p"],
            default=None,
        )
        if w is not None:
            w.pop("tapped")
            s.tell(P, "untaps", E._face(w), "for another combat", kind="trigger")
            s.combat(P, opp)

    def free_equip(s, P):
        """Kili with an enduring story: the first equip each turn is free."""
        if getattr(P, "free_equip", None) == s.turn_id:
            return False
        kili = any(b["card"].get("storied") and not s.phased(P, b) for b in P.board)
        if kili and not P.story:
            n = sum(E.is_artifact(b["card"]) or b["card"].get("legendary") or "Saga" in (b["card"].get("sub") or ())
                    for b in P.board) + sum(E.is_artifact(l["card"]) or "Legendary" in l["card"]["sup"] for l in P.lands)  # fmt: skip
            P.story = n >= 3
        return kili and P.story

    def spent_limit(s, b, ab, P):
        """An ability used up this turn, or whose "activate only if" doesn't hold."""
        if ab.get("limit") and (b.get("uses") or (0, 0, None))[0] == s.turn_id and b["uses"][2] is ab:
            if b["uses"][1] >= ab["limit"]:
                return True
        return bool(ab.get("needs")) and not all(s.cond_ok(c, P, b, b["card"]) for c in ab["needs"])

    def used(s, b, ab):
        if ab.get("limit"):
            was = b.get("uses") or (0, 0, None)
            b["uses"] = (s.turn_id, 1 + (was[1] if was[0] == s.turn_id and was[2] is ab else 0), ab)

    def fetch_wakes(s, P, how):
        """Does the land a fetch land finds untap: with four lands (Fabled Passage), or an Elf (Elven Passage)?"""
        if how == "Elf":
            return any("Elf" in (c.get("sub") or ()) for c in P.hand + [b["card"] for b in P.board])
        return bool(how) and len(P.lands) + 1 >= how

    # ------------------------------------------------------------------ lands with an ability
    def land_abilities(s, P, opp, when):
        """Utility lands, with mana nothing else wanted. The land pays with itself, so its own mana is gone first."""
        early, when = when == "attack", "main" if when == "attack" else when
        for l in list(P.lands):
            rule = LANDS.get(l["name"])
            if rule is None or l["ready"] > P.turn or l.get("earth") is not None or l.get("used") == s.turn_id:
                continue
            cost, speed, atoms = rule
            if early and not any(a[0] == "counters_all" for a in atoms):
                continue  # before attacking, only what makes the attackers bigger
            if speed == "main" and when != "main" or when == "main" and speed != "main" and s.position(P) != "aggro":
                continue
            code = l["info"]["c"] + l["info"].get("hurts", "")
            g, pips = E.parse_cost(cost)
            if l["name"] == "The Lonely Mountain":
                g = max(0, g - sum("Equipment" in (b["card"].get("sub") or ()) for b in P.board))
            if code not in P.untapped:
                continue
            left = list(P.untapped)
            left.remove(code)
            r = E.can_pay([x for x in left if x != E.TREASURE], g, pips, False, P.life, P.floor)
            v = s.mode_value(P, opp, atoms)
            if not r or v < 1.0 or when == "main" and s.spare_mana(P, len(r[0]) + 1, "main") is None:
                continue
            if early and any(E.castable(P, c, P.untapped) for c in s.proactive(P)):
                break  # the mana has a spell to pay for
            P.untapped = E.spend([x for x in left if x != E.TREASURE], r[0]) + [x for x in left if x == E.TREASURE]
            l["used"] = s.turn_id
            s.tell(P, "uses", l["name"], kind="ability")
            s.run_atoms(P, opp, atoms, None, dict(l["card"], face=l["name"], colors=()))

    # ------------------------------------------------------------------ prepared spells
    def prepared_step(s, P, opp, when):
        """Cast the spell of a prepared creature: a copy, for its cost. when: "first" (before combat), "main" or "end"."""
        for b in list(P.board):
            k = b["card"].get("prepare")
            if not b.get("prepared") or k is None or b not in P.board or s.phased(P, b):
                continue
            if when == "end" and not k["instant"]:
                continue
            r = E.castable(P, k, P.untapped, opp_turn=when == "end")
            if not r or r[2] != "normal":
                continue
            v = s.spell_worth(P, opp, k)
            triggers = sum(bool(E.AUTO.get(x["card"]["face"], {}).keys() & {"cast", "cast_is"}) for x in P.board
                           if x["card"]["creature"] and not x["sick"])  # fmt: skip
            if when == "first" and not triggers and v < 3:
                continue  # it waits for main phase 2 unless it pumps an attacker
            v += 1.0 * triggers if when == "first" else 0
            if v < 1.0 or when == "main" and s.spare_mana(P, len(r[0]), "main") is None:
                continue
            P.untapped = E.spend(P.untapped, r[0])
            s.spent = len(r[0])
            b["prepared"] = False
            copy = dict(k)
            s.tell(P, "casts", k["face"], f"({b['card']['face']}'s prepared spell)", kind="cast")
            s.on_cast(P, copy, opp)
            if s.fight(P, copy, False, max(3.0, v)) is None:
                s.forge_resolve(P, opp, copy)

    def spell_worth(s, P, opp, k):
        """What an instant or sorcery does now, cards and searches included."""
        au = E.AUTO.get(k["face"], {})
        if k.get("removal"):
            t = s.removal_target(P, opp, k)
            if t is None and not any(a[0] not in ("removal", "ping") for a in au.get("spell", ())):
                return 0.0
        return sum(max(0.0, s.mode_value(P, opp, [a])) if a[0] != "may_discard" else 0.0 for a in au.get("spell", ())
                   if a[0] != "counter_mode")  # fmt: skip

    # ------------------------------------------------------------------ plot
    def plot_step(s, P, opp):
        """Exile a card with plot for its plot cost: it's cast free on a later turn, with the mana for what goes with it."""
        for c in [c for c in P.hand if c.get("plot") and c.get("plotted") is None]:
            r = E.can_pay(P.untapped, *c["plot"], False, P.life, P.floor)
            if not r or P.turn > 5:
                continue
            i = next(i for i, x in enumerate(P.hand) if x is c)
            s.pay_mana(P, r)
            P.hand[i] = dict(c, plotted=P.turn)
            s.tell(P, "plots", c["face"], kind="cast")

    # ------------------------------------------------------------------ Vehicles
    def crew_up(s, P, opp):
        """Beginning of combat: a Vehicle becomes a creature when tapping its crew is a good trade."""
        for v in [b for b in P.board if E.AUTO.get(b["card"]["face"], {}).get("crew") and not b["card"]["creature"]]:
            if v.get("tapped") or v["sick"] and not E.kw_has(v, "haste") or s.phased(P, v):
                continue
            need = E.AUTO[v["card"]["face"]]["crew"]
            pool = sorted((b for b in P.board if b["card"]["creature"] and not b.get("tapped") and b["p"] > 0 and b is not v),
                          key=lambda b: (not b["sick"], b["p"]))  # fmt: skip
            crew = []
            for b in pool:
                if sum(x["p"] for x in crew) >= need:
                    break
                crew.append(b)
            lost = sum(b["p"] for b in crew if not b["sick"])
            if sum(x["p"] for x in crew) < need or lost >= v["p"]:
                continue
            for b in crew:
                b["tapped"] = True
            s.wake_vehicle(P, v, "with " + E._names([E._face(b) for b in crew]))

    def wake_vehicle(s, P, v, how=""):
        old = v["card"]
        v["card"] = dict(old, creature=True, types=tuple(old["types"]) + ("Creature",), orig=old)
        v["vehicle"] = old
        s.tell(P, "crews", old["face"], how, kind="ability")

    def park(s, P):
        """The end of the turn: a Vehicle stops being a creature."""
        for v in P.board:
            old = v.pop("vehicle", None)
            if old is not None and v["card"].get("orig") is old:
                v["card"] = old

    # ------------------------------------------------------------------ what an effect does: do_<atom>, worth_<atom>
    def do_trinket(s, P, opp, a, src, card):
        s.trinket(P if a[3] else opp, a[1], s.val(a[2], P, card))

    def worth_trinket(s, P, opp, a):
        return (WORTH[a[1]] if a[3] else -WORTH[a[1]]) * s.val(a[2], P)

    def do_land_search(s, P, opp, a, src, card):
        X = P if a[1] else opp
        for _ in range(s.val(a[2], P, card)):
            s.put_land(X, s.other(X), a[3], a[4])

    def worth_land_search(s, P, opp, a):
        return (2.0 if len(P.lands) < 6 else 0.8) if a[1] else -1.0

    def etb_worth(s, c):
        return 1.5 * len([a for a in E.AUTO.get(c["face"], {}).get("etb", ()) if a[0] not in ("noop", "lose")])

    def best_entomb(s, P, a):
        pool = [x for x in P.lib if x["creature"] and x["mv"] <= a[2] and a[3].match(x, ("you",))]
        return [max(pool, key=lambda x: E.threat_value(x) + s.etb_worth(x))] if pool else []

    def best_total(s, P, a, pool):
        """Up to a[1] creature cards of pool with total mana value a[2] or less, worth most."""
        pool = [x for x in pool if x["creature"] and x["mv"] <= a[2] and a[3].match(x, ("you",))]
        worth = lambda x: E.threat_value(x) + s.etb_worth(x)
        best = ()
        for k in range(1, a[1] + 1):
            for pick in itertools.combinations(sorted(pool, key=worth, reverse=True)[:8], k):
                if sum(x["mv"] for x in pick) <= a[2] and sum(map(worth, pick)) > sum(map(worth, best)):
                    best = pick
        return best

    def do_reanimate_total(s, P, opp, a, src, card):
        if any(x[0] in ("no_gy_enter", "no_cheat") for x, _b, _X in E.statics(P)):
            return
        for x in s.best_total(P, a, P.gy):
            P.gy = [y for y in P.gy if y is not x]
            s.left_gy(P)
            s.tell(P, "returns", x["face"], "to the battlefield", kind="reanimate")
            P.stats["reanimations"] += 1
            s.enter(P, x, opp)

    def worth_reanimate_total(s, P, opp, a):
        return sum(E.threat_value(x) + s.etb_worth(x) for x in s.best_total(P, a, P.gy))

    def do_bounce_all(s, P, opp, a, src, card):
        for X in (opp, P):
            for b in list(X.board):
                if b["card"]["creature"] and b is not src and not s.phased(X, b) and b in X.board:
                    if a[1].match(b["card"], ("opp" if X is opp else "you",) + (("token",) if b["token"] else ())):
                        s.kill(X, b, bounce=True)

    def worth_bounce_all(s, P, opp, a):
        v = 0.0
        for X, sign in ((opp, 1), (P, -1)):
            for b in X.board:
                if b["card"]["creature"] and a[1].match(b["card"], ("opp" if X is opp else "you",)):
                    v += sign * 0.7 * s.body_worth(b)
        return v

    def do_earthbend(s, P, opp, a, src, card):
        """A land of ours becomes a 0/0 creature with haste and gets the counters. It still makes its mana, as a creature
        that taps for it (Player.dorks)."""
        n = s.more(P, s.val(a[1], P, card))
        b = max(
            (x for x in P.board if x.get("earth") is not None),
            key=lambda x: (not x.get("tapped"), x["p"]),
            default=None,
        )
        if b is None:
            pool = [
                l
                for l in P.lands
                if l.get("earth") is None and not l["info"].get("manland") and "fetch" not in l["info"]
            ]
            if not pool:
                return
            l = max(
                pool, key=lambda l: (l["ready"] <= P.turn, l["info"]["c"] in P.untapped, "Basic" in l["card"]["sup"])
            )
            face = l["name"]
            c = dict(l["card"], name="token", face=face, creature=True, types=("Land", "Creature"), kw={"Haste"}, p=0, tough=0,
                     roles={"threat"}, colors=(), mv=0, pw=False, legendary=False, inst_sorc=False, land=None)  # fmt: skip
            b = dict(card=c, p=0, t=0, sick=False, kw={"Haste"}, token=True, cmd=False, loyalty=None, uid=s.next_uid(),
                     since=s.turn_id, ramp=(l["info"].get("add") or [l["info"]["c"]])[0], earth=l)  # fmt: skip
            if l["ready"] > P.turn:
                b["tapped"] = True
            l["earth"] = True
            P.board.append(b)
        b["p"], b["t"] = b["p"] + n, b["t"] + n
        b.setdefault("counters", {})["P1P1"] = b.get("counters", {}).get("P1P1", 0) + n
        s.tell(P, "earthbends", b["card"]["face"], f"({b['p']}/{b['t']})", kind="trigger")
        s.aimed(P, b)

    def worth_earthbend(s, P, opp, a):
        return 1.5 * s.val(a[1], P)

    def do_empower(s, P, opp, a, src, card):
        b = next((x for x in P.board if x["card"]["face"] == JACE and x["token"]), None)
        if b is None:
            c = dict(name="token", face=JACE, creature=False, types=("Planeswalker",), sub=("Jace",), sup=(), kw=set(), mv=1,
                     colors=("U",), roles={"threat"}, p=None, tough=None, pw=True, legendary=False, inst_sorc=False,
                     instant=False, land=None, mdfc=None, text="", g=0, pips=[])  # fmt: skip
            b = dict(card=c, p=0, t=0, sick=False, kw=set(), token=True, cmd=False, loyalty=0, uid=s.next_uid(),
                     since=s.turn_id)  # fmt: skip
            P.board.append(b)
        b["loyalty"] += s.val(a[1], P, card)
        s.tell(P, "empowers Jace to", b["loyalty"], "loyalty", kind="ability")

    def worth_empower(s, P, opp, a):
        return 0.55 * s.val(a[1], P)

    def jace_step(s, P, opp):
        """The Jace token: [-3] draw a card, or [-1] surveil 1, once a turn."""
        for b in [x for x in P.board if x["card"]["face"] == JACE and x["token"]]:
            if b.get("walked") == s.turn_id or (b["loyalty"] or 0) < 1:
                continue
            b["walked"] = s.turn_id
            draw = b["loyalty"] >= 3
            b["loyalty"] -= 3 if draw else 1
            s.tell(P, "activates", "Jace", "-3" if draw else "-1", f"(loyalty {b['loyalty']})", kind="ability")
            s.run_atoms(P, opp, [("draw", 1)] if draw else [("surveil", 1)], b, b["card"])
            if b["loyalty"] <= 0:
                s.kill(P, b)

    def do_tap(s, P, opp, a, src, card):
        """Tap their best creatures, with a stun counter each when the card says so."""
        for _ in range(min(6, s.val(a[1], P, card))):
            w = s.lock_target(opp, card or dict(face="", colors=()))
            if w is None or w.get("tapped") and not a[2]:
                pool = [b for b in opp.board if b["card"]["creature"] and not b.get("tapped") and not b.get("stun")
                        and s.can_hit(dict(card or {}, face="", colors=(), removal=dict(kind="tap")), b, opp)]  # fmt: skip
                w = max(pool, key=lambda b: b["p"], default=None)
            if w is None:
                return
            w["tapped"] = True
            if a[2]:
                w["stun"] = w.get("stun", 0) + a[2]
            verb = "taps and stuns" if a[2] else "taps"
            s.tell_card(
                P,
                (card or {}).get("face", ""),
                verb,
                s.whose(opp, False, w["card"]["face"]),
                w["card"]["face"],
                kind="trigger",
            )
            s.aimed_at(opp, P, w)

    def worth_tap(s, P, opp, a):
        pool = sorted(
            (s.body_worth(b) for b in opp.board if b["card"]["creature"] and not b.get("tapped")), reverse=True
        )
        k = 0.8 if a[2] else 0.35 if s.active is P else 0.0
        return k * sum(pool[: s.val(a[1], P)])

    def fight_pick(s, P, opp, me, card):
        """(their creature, does ours die) for the best fight me could take, or None."""
        best = None
        for x in opp.board:
            if (
                not x["card"]["creature"]
                or s.phased(opp, x)
                or not s.can_hit(dict(card or me["card"], removal=dict(kind="fight")), x, opp)
            ):
                continue
            kills = me["p"] >= x["t"] or E.kw_has(me, "deathtouch") and me["p"] > 0
            dies = x["p"] >= me["t"] or E.kw_has(x, "deathtouch") and x["p"] > 0
            v = (s.body_worth(x) if kills and not E.kw_has(x, "indestructible") else 0) - (
                s.body_worth(me) if dies else 0
            )
            if v > 0.5 and (best is None or v > best[0]):
                best = (v, x, kills, dies)
        return best

    def fighter(s, P, a, src):
        if a[1] == "self":
            return src
        if a[1] == "enchanted":
            return src.get("on") if src is not None else None
        return max(
            (b for b in P.board if b["card"]["creature"] and not s.phased(P, b)), key=lambda b: b["p"], default=None
        )

    def do_fight(s, P, opp, a, src, card):
        me = s.fighter(P, a, src)
        pick = s.fight_pick(P, opp, me, card) if me is not None else None
        if pick is None:
            return
        _v, x, kills, dies = pick
        s.tell_card(P, E._face(me), "fights", s.whose(opp, False, E._face(x)), E._face(x), kind="removal")
        s.aimed_at(opp, P, x)
        if a[1] == "best":
            s.aimed(P, me)
        if kills and x in opp.board:
            s.kill(opp, x)
        if dies and me in P.board:
            s.kill(P, me)

    def worth_fight(s, P, opp, a):
        me = s.fighter(P, ("fight", "best"), None)
        pick = s.fight_pick(P, opp, me, None) if me is not None else None
        return pick[0] if pick else 0.0

    def do_prepare(s, P, opp, a, src, card):
        if src is not None:
            src["prepared"] = True

    def do_shed(s, P, opp, a, src, card):
        """Remove -1/-1 counters from the source."""
        n = min(s.val(a[1], P, card), (src or {}).get("counters", {}).get("M1M1", 0)) if src is not None else 0
        if n and src in P.board:
            src["counters"]["M1M1"] -= n
            src["p"], src["t"] = src["p"] + n, src["t"] + n
            s.tell_card(P, E._face(src), "loses a -1/-1 counter", f"({src['p']}/{src['t']})", kind="trigger")

    def do_explore(s, P, opp, a, src, card):
        if src is not None and src in P.board:
            s.explore(P, opp, src)

    def worth_explore(s, P, opp, a):
        return 1.0

    def do_discard_unless(s, P, opp, a, src, card):
        """Discard a[1] cards, or just one that passes the filter."""
        hand = [x for x in P.hand if x is not P.cmd]
        fit = [x for x in hand if a[2].match(x, ("you",))]
        low = sorted(s.discard_value(P, x) for x in hand)[: a[1]]
        if fit and min(s.discard_value(P, x) for x in fit) <= sum(low):
            w = min(fit, key=lambda x: s.discard_value(P, x))
            P.hand = [x for x in P.hand if x is not w]
            s.tell(P, "discards", w["face"], kind="discard")
            if not s.madness(P, w):
                s.bury(P, w)
            s.discarded(P, w)
        else:
            s.discard_worst(P, a[1])

    def worth_discard_unless(s, P, opp, a):
        return -0.5

    def do_mark(s, P, opp, a, src, card):
        """Counters that aren't +1/+1: quest, rev, loyalty."""
        if src is None or src not in P.board:
            return
        n = s.val(a[2], P, card)
        if a[1] == "LOYALTY":
            src["loyalty"] = (src["loyalty"] or 0) + n
            return
        src.setdefault("counters", {})[a[1]] = src.get("counters", {}).get(a[1], 0) + n
        on = src.get("attached")
        if a[1] == "REV" and on is not None and on in P.board:  # Chainsaw
            on["p"] += n
            src["rev"] = src.get("rev", 0) + n

    def worth_mark(s, P, opp, a):
        return 0.3

    def do_counters_entered(s, P, opp, a, src, card):
        b = s.just_in
        if b is not None and b in P.board and (a[2] is None or a[2].match(b["card"], ("you",))):
            s.grow(P, b, s.val(a[1], P, card))

    def worth_counters_entered(s, P, opp, a):
        return 1.0

    def do_impulse(s, P, opp, a, src, card):
        """Exile the top cards; they can be played this turn, or until the end of our next turn."""
        until = s.turn_id + (0 if not a[2] else 2 if s.active is P else 1)
        got = [dict(P.lib.pop(0), until_eot=until) for _ in range(min(s.val(a[1], P, card), len(P.lib)))]
        P.hand += got
        if got:
            s.tell(P, "exiles", E._names([x["face"] for x in got]), "and may play it", "this turn" if not a[2] else "through the next turn", kind="draw")  # fmt: skip

    def worth_impulse(s, P, opp, a):
        return (1.2 if a[2] else 0.8) * s.val(a[1], P)

    def rebuy_pick(s, P, flt, src):
        """What of P's own to return to hand: (value, board entry or index of a mana rock) or None. A creature that warped in
        warps again; a Saga starts over; Springleaf Drum costs next to nothing."""
        best = None
        for b in P.board:
            if b is src or s.phased(P, b) or not flt.match(b["card"], ("you",) + (("token",) if b["token"] else ())):
                continue
            c = b["card"]
            if b["token"]:
                v = -E.board_worth(b) - 0.5
            elif b.get("warp"):
                v = 4.0 + s.etb_worth(c)
            elif b.get("chapter"):
                v = 3.0 if b["chapter"] >= 1 and c["mv"] <= 3 else -1.0
            else:
                v = s.etb_worth(c) - 0.9 * c["mv"] - (0.5 * E.board_worth(b) if c["creature"] else 0.5)
                v -= 5.0 if b.get("holds") else 0
            if best is None or v > best[0]:
                best = (v, b)
        for i, c in enumerate(P.rock_cards):
            if flt.match(c, ("you",)) and c["mv"] <= 1 and (best is None or best[0] < 0.4):
                best = (0.4, i)
        return best

    def do_rebuy(s, P, opp, a, src, card):
        s.handled = []
        pick = s.rebuy_pick(P, a[1], src)
        if pick is None or pick[0] < -1.0:
            return
        b = pick[1]
        if isinstance(b, int):
            c = P.rock_cards.pop(b)
            P.rocks.pop(b)
            P.hand.append(c)
            s.tell_card(P, c["face"], "returns to hand", kind="leaves")
            s.handled = [c]
            return
        c = b["card"]
        s.kill(P, b, bounce=True)
        s.handled = [c]

    def worth_rebuy(s, P, opp, a):
        pick = s.rebuy_pick(P, a[1], None)
        return max(0.0, pick[0] + 1.0) if pick else 0.0

    def do_counters_all(s, P, opp, a, src, card):
        n = s.val(a[1], P, card)
        for b in list(P.board):
            rel = ("you",) + (("token",) if b["token"] else ()) + (("self",) if b is src else ())
            if n > 0 and b["card"]["creature"] and a[2].match(b["card"], rel) and not s.phased(P, b):
                s.grow(P, b, n)

    def worth_counters_all(s, P, opp, a):
        return 1.2 * s.val(a[1], P) * sum(1 for b in P.board if b["card"]["creature"])


from . import engine as E  # noqa: E402  (after the class: engine imports this module as it loads)
