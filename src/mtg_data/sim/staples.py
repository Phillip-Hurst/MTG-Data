"""
4.0.0: lines of the most-played cards that neither the oracle-text tagger nor the Forge translator plays: Fable of the
Mirror-Breaker's chapters, Guide of Souls' counters, channel lands, Snapcaster Mage's flashback, adventures.

CARDS maps a card to what it does and what's still missing. "in" runs as the card enters, "hit" when it deals combat damage
to a player, "main" in our main phases, "missing" is what coverage reports as not played. engine.Game mixes Staples in.
"""

from mtg_data.sim import forge as forgemod

CONVERTER = "Currency Converter"
CURATOR = "Keen-Eyed Curator"
FABLE = "Fable of the Mirror-Breaker"
REFLECTION = "Reflection of Kiki-Jiki"
GUIDE = "Guide of Souls"
EMPEROR = "Emperor of Bones"
KAPPA = "Kappa Cannoneer"
TEZZERET = "Tezzeret, Cruel Captain"
OCULUS = "Abhorrent Oculus"
ACERERAK = "Acererak the Archlich"
BOO = "Boo"  # Minsc's Hamster, by the name its token has here

CARDS = {
    "Skyclave Apparition": {"in": "apparition"},
    "Tax Collector": {"in": "tax_or_arrest"},
    "Snapcaster Mage": {"in": "snapcaster"},
    "Mawloc": {
        "in": "mawloc",
        "set": {"x_creature": 1},
        "drop": "etb",
        "missing": ("the fought creature's damage to Mawloc",),
    },
    "Barrowgoyf": {"hit": "barrowgoyf"},
    FABLE: {"main": "reflection"},
    CONVERTER: {"main": "converter", "drop": "handled"},
    CURATOR: {"main": "curator", "drop": "activated"},
    "Cankerbloom": {"main": "cankerbloom", "missing": ("proliferate",)},
    "Flare of Malice": {
        "spell": dict(kind="edict", top=True, flt=forgemod.Filter("Creature,Planeswalker")),
        "missing": ("the free cost: sacrificing a black creature",),
    },  # fmt: skip
    ACERERAK: {"in": "acererak"},
    "Gilded Drake": {"in": "drake"},
    GUIDE: {},
    OCULUS: {"missing": ("turning a manifested creature face up",)},
    EMPEROR: {"drop": "combat"},
    KAPPA: {},
    TEZZERET: {"missing": ("the 0 on a noncreature artifact", "the emblem")},
    "Minsc & Boo, Timeless Heroes": {"loyalty": {-2: [("boo",)]}},
}

# Channel lands (Kamigawa: Neon Dynasty): the ability's cost, {1} less for each legendary creature its owner controls
CHANNEL = {
    "Boseiju, Who Endures": (1, ("G",), "boseiju"),
    "Otawara, Soaring City": (3, ("U",), "otawara"),
    "Eiganjo, Seat of the Empire": (2, ("W",), "eiganjo"),
    "Takenuma, Abandoned Mire": (3, ("B",), "takenuma"),
    "Sokenzan, Crucible of Defiance": (3, ("R",), "sokenzan"),
}


def set_up(c, auto):
    """Fields and rules the entries above add to a card as it's built."""
    k = CARDS.get(c["face"])
    if k is None:
        return
    c.update(k.get("set", {}))
    if k.get("roles") is not None:
        c["roles"] = set(k["roles"])
    if k.get("spell"):
        c["removal"] = k["spell"]
        c["roles"] = set(c["roles"]) | {"removal"}
        auto["spell"] = [("removal", k["spell"])]
    for ab in auto.get("loyalty", ()):
        if ab["delta"] in k.get("loyalty", {}):
            ab["atoms"] = k["loyalty"][ab["delta"]]
    auto.update(k.get("rules", {}))
    if k.get("drop") == "handled":
        auto["activated"] = [ab for ab in auto.get("activated", ()) if not any(a[0] == "if" for a in ab["atoms"])]
    elif k.get("drop"):
        auto.pop(k["drop"], None)
    if c.get("forge"):
        c["forge_unsupported"] = tuple(k.get("missing", ()))


class Staples:
    """Mixed into engine.Game."""

    # ---- hooks the engine calls
    def staple_in(s, P, opp, c, b):
        fn = CARDS.get(c["face"], {}).get("in")
        if fn and b is not None:
            getattr(s, fn)(P, opp, c, b)
        if b is not None and c.get("self_attach") and b.get("attached") is None and b in P.board:
            pool = [x for x in P.board if x["card"]["creature"] and not s.phased(P, x)]
            if pool:  # Maul of the Skyclaves: it attaches as it enters
                s.attach(P, b, max(pool, key=lambda x: (not x["sick"], x["p"])))

    def staple_hit(s, A, D, a, dmg):
        fn = CARDS.get(a["card"]["face"], {}).get("hit")
        if fn:
            getattr(s, fn)(A, D, a, dmg)

    def staple_main(s, P, opp, late=False):
        """Abilities used in a main phase: before combat, and with what's left at the end of the turn."""
        for b in list(P.board):
            fn = CARDS.get(b["card"]["face"], {}).get("main") or (
                "reflection" if b["card"]["face"] == REFLECTION else None
            )
            if fn and b in P.board and not s.phased(P, b) and not E.activation_blocked(P, b):
                getattr(s, fn)(P, opp, b, late)

    def staple_upkeep(s, P, opp):
        """Sagas get a chapter after the draw step."""
        s.sagas(P, opp)
        for b in list(P.board):
            if b["card"]["face"] == FABLE and not s.phased(P, b):
                s.fable(P, opp, b)

    def oculus(s, P, opp):
        """Abhorrent Oculus manifests dread in each opponent's upkeep: one of P's top two face down as a 2/2, the other to the
        graveyard. It isn't turned face up here."""
        for b in list(P.board):
            if b["card"]["face"] != OCULUS or s.phased(P, b) or len(P.lib) < 8:
                continue
            two = [P.lib.pop(0), P.lib.pop(0)]
            down = min(two, key=lambda x: E.threat_value(x) if x["creature"] else 0)
            s.bury(P, next(x for x in two if x is not down))
            hidden = dict(down, face="Manifested card", creature=True, types=("Creature",), sub=(), sup=(), legendary=False, pw=False,
                          land=None, kw=set(), colors=(), p=2, tough=2, roles={"threat"}, orig=down)  # fmt: skip
            P.board.append(dict(card=hidden, p=2, t=2, sick=True, kw=set(), token=False, cmd=False, loyalty=None, uid=s.next_uid(),
                                since=s.turn_id))  # fmt: skip
            s.tell(P, "manifests dread:", "a face-down 2/2", kind="token")

    def arrived(s, P, b):
        """An artifact entered under P's control."""
        for x in P.board:
            if x["card"]["face"] == KAPPA and not s.phased(P, x):
                s.grow(P, x, 1)
                x["slip"] = s.turn_id  # it can't be blocked this turn
            elif x["card"]["face"] == TEZZERET and x is not b and x.get("loyalty") is not None:
                x["loyalty"] += 1

    def grow(s, P, b, n, why=""):
        n = s.more(P, n)
        b["p"], b["t"] = b["p"] + n, b["t"] + n
        b.setdefault("counters", {})["P1P1"] = b.get("counters", {}).get("P1P1", 0) + n
        s.tell_card(
            P,
            E._face(b),
            "gets",
            f"{n} +1/+1 counter" + ("s" if n > 1 else ""),
            f"({b['p']}/{b['t']})" + why,
            kind="trigger",
        )

    # ---- entering
    def apparition(s, P, opp, c, b):
        """Skyclave Apparition: when it leaves, the exiled card's owner gets an X/X, X its mana value (release)."""
        gone = next((x for x in s.handled if any(x is y for y in opp.exile)), None)
        if gone is not None:
            b["illusion"] = (opp, gone)

    def lock_target(s, opp, c):
        """The creature it's best to tap: their best body that isn't tapped down already."""
        dmg = dict(c, removal=dict(kind="tap"))
        pool = [b for b in opp.board if b["card"]["creature"] and not b.get("stun") and s.can_hit(dmg, b, opp)]
        return max(pool, key=lambda b: (b["p"], E.threat_value(b["card"])), default=None)

    def tax_or_arrest(s, P, opp, c, b):
        w = s.lock_target(opp, c)
        if w is not None and w["p"] >= 2:
            w["tapped"], w["detained"] = True, True
            w["stun"] = w.get("stun", 0) + 1
            s.tell_card(
                P, c["face"], "detains", s.whose(opp, False, w["card"]["face"]), w["card"]["face"], kind="trigger"
            )
        else:
            opp.taxed = (s.turn_id, s.turn_id + 1)  # until our next turn: the rest of this one and all of theirs
            s.tell_card(
                P,
                c["face"],
                "taxes",
                s.obj(opp) + ":",
                "spells cost {1} more until",
                s.whose(P, False),
                "next turn",
                kind="trigger",
            )

    def snapcaster(s, P, opp, c, b):
        """An instant or sorcery in the graveyard gains flashback for its mana cost. It's cast now if it's worth it."""
        best = None
        for x in P.gy:
            if (
                not x["inst_sorc"]
                or x.get("x_spell")
                or not (x["instant"] or s.active is P)
                or x["roles"] & {"counter", "sweeper"}
            ):
                continue
            r = E.castable(P, x, P.untapped, opp_turn=s.active is not P)
            if not r or r[2] != "normal" or s.does_nothing(P, opp, x) or s.suicidal(P, x):
                continue
            tgt = s.removal_target(P, opp, x) if "removal" in x["roles"] else None
            if "removal" in x["roles"] and tgt is None:
                continue
            v = (
                E.board_worth(tgt)
                if tgt is not None
                else 2.0 * (x.get("draw") or 1)
                if "draw" in x["roles"]
                else 1.0
            )
            if v >= 1.5 and (best is None or v > best[0]):
                best = (v, x, r)
        if best is not None:
            _v, x, r = best
            s.play_from_gy(P, opp, x, r[0], r[1], "flashback")

    def acererak(s, P, opp, c, b):
        """Until its controller has completed the Tomb of Annihilation, Acererak returns to hand and ventures there. The way
        through: everyone loses 1, then 2, then 2 more (we discard and sacrifice instead when it's cheap), then a 4/4."""
        if P.tomb >= 4:
            return
        P.board = [x for x in P.board if x is not b]
        s.let_go(P, b)
        P.hand.append(dict(c, was_cmd=b["cmd"] or c.get("was_cmd")))
        P.tomb += 1
        room = ("Trapped Entry", "Veils of Fear", "Sandfall Cell", "Cradle of the Death God")[P.tomb - 1]
        s.tell_card(P, c["face"], "returns to hand:", s.name_of(P), s.v(P, "enters"), room, kind="trigger")
        if P.tomb == 4:
            s.token(P, 4, 4, ("Deathtouch",), "The Atropal", ("B",))
            return
        n = 1 if P.tomb == 1 else 2
        for X in (opp, P):
            spare = [x for x in X.hand if x is not X.cmd and E.card_value(X, x) < 1.5]
            if P.tomb == 2 and spare:
                s.discard_worst(X, 1, why="to Veils of Fear")
            elif P.tomb == 3 and any(x["token"] and x["p"] <= 1 for x in X.board):
                s.kill(X, next(x for x in X.board if x["token"] and x["p"] <= 1), why="is sacrificed")
            else:
                s._src = room
                X.life -= n

    def drake(s, P, opp, c, b):
        """Gilded Drake: exchange control with their best creature, or sacrifice it."""
        shot = dict(c, removal=dict(kind="steal"))
        pool = [x for x in opp.board if x["card"]["creature"] and not x["token"] and s.can_hit(shot, x, opp)]
        w = max(pool, key=lambda x: E.board_worth(x), default=None)
        if w is None:
            s.kill(P, b, why="is sacrificed")
            return
        P.board = [x for x in P.board if x is not b]
        opp.board = [x for x in opp.board if x is not w]
        for x, own in ((b, P), (w, opp)):
            x["owner"] = x.get("owner", own)
            x["sick"] = True
        opp.board.append(b)
        P.board.append(w)
        s.tell(P, "exchanges Gilded Drake for", s.whose(opp, False, E._face(w)), E._face(w), kind="removal")

    def mawloc(s, P, opp, c, b):
        """Ravenous (X counters, and a card if X is 5 or more), then it fights a creature, exiling it if it dies."""
        if b.get("counters", {}).get("P1P1", 0) >= 5:
            P.draw(1, opp)
        dmg = dict(c, removal=dict(kind="damage", n=b["p"]))
        pool = [
            x
            for x in opp.board
            if x["card"]["creature"] and 0 < x["t"] <= b["p"] and x["p"] < b["t"] and s.can_hit(dmg, x, opp)
        ]
        if pool:
            w = max(pool, key=lambda x: E.board_worth(x) if not x["token"] else x["p"])
            s.tell_card(P, "Mawloc", "fights", s.whose(opp, False, E._face(w)), E._face(w), kind="removal")
            s.kill(opp, w, exiled=True)

    # ---- combat
    def before_attackers(s, A, D):
        """The beginning of combat, before attackers are chosen."""
        for b in list(A.board):
            if b["card"]["face"] == EMPEROR and not s.phased(A, b):
                s.emperor(A, D, b)

    def attack_begun(s, A, D, declared):
        """Whenever you attack: Guide of Souls pays three energy for two counters and flying on an attacker."""
        for b in list(A.board):
            if b["card"]["face"] == GUIDE and A.energy >= 3 and not s.phased(A, b):
                on = [a for a in declared if a in A.board]
                if not on:
                    return
                a = max(on, key=lambda a: (not a["token"], "Flying" not in a["kw"], a["p"]))
                A.energy -= 3
                a["kw"] = set(a["kw"]) | {"Flying"}
                s.grow(A, a, 2, " and flying (Guide of Souls)")

    def attack_token(s, A, D, a):
        if a["token"] and a["card"]["face"] == "Goblin Shaman":  # Fable's token: a Treasure whenever it attacks
            s.run_atoms(A, D, [("treasure", 1)], a, a["card"])
        elif a.get("attack_lifegain"):  # a Pest from Strixhaven
            s.run_atoms(A, D, [("gain", 1)], a, a["card"])
        elif a["card"]["face"] == ACERERAK:  # a Zombie, unless they'd rather sacrifice a creature
            s.token(A, 2, 2, (), "Zombie", ("B",))

    def barrowgoyf(s, A, D, a, dmg):
        """Mill as many as the damage; one creature card among them goes to hand."""
        if len(A.lib) <= dmg + 6:
            return
        seen = [A.lib.pop(0) for _ in range(dmg)]
        for x in seen:
            s.bury(A, x)
        s.tell(A, "mills", E._names([x["face"] for x in seen]), "(Barrowgoyf)", kind="trigger")
        pool = [x for x in seen if x["creature"] and any(x is y for y in A.gy)]
        if pool:
            w = max(pool, key=lambda x: E.card_value(A, x))
            A.gy.remove(w)
            A.hand.append(w)
            s.tell(A, "puts", w["face"], "into hand", kind="draw")
        s.refresh_goyfs()

    def emperor(s, P, opp, b):
        """Emperor of Bones exiles a card from a graveyard each combat. {1}{B}: adapt 2, and the counters bring back a
        creature card it exiled, with haste, until the end step."""
        pool = [(V, x) for V in (P, opp) for x in V.gy if x["creature"]]
        if not b.get("adapted") and pool:
            V, x = max(pool, key=lambda q: E.threat_value(q[1]))
            V.gy.remove(x)
            if x is V.cmd:
                V.cmd_zone = True  # its owner would rather have it in the command zone than under the Emperor
            else:
                V.exile.append(x)
                b.setdefault("bones", []).append((V, x))
            s.tell(P, "exiles", x["face"], "from", s.whose(V, False), "graveyard (Emperor of Bones)", kind="trigger")
            s.left_gy(V)
        bones = [q for q in b.get("bones", ()) if any(q[1] is x for x in q[0].exile)]
        r = E.can_pay(P.untapped, 1, ["B"], False, P.life, P.floor)
        if (
            b.get("adapted")
            or not bones
            or not r
            or any(a[0] in ("no_gy_enter", "no_cheat") for a, _b, _X in E.statics(P))
        ):
            return
        V, x = max(bones, key=lambda q: (q[1]["p"] or 0) + E.threat_value(q[1]))
        if (x["p"] or 0) < 2:
            return
        s.pay_mana(P, r)
        b["adapted"] = True
        s.grow(P, b, 2, " (adapt)")
        V.exile.remove(x)
        s.tell(P, "puts", x["face"], "onto the battlefield until the end step", kind="reanimate")
        s.enter(P, x, opp, sick=False)
        for y in P.board:
            if y["card"] is x:
                y["sick"], y["fleeting"] = False, "Exile"
                s.on_loan(P, V, y)

    # ---- main phases
    def fable(s, P, opp, b):
        b["chapter"] = b.get("chapter", 1) + 1
        if b["chapter"] == 2:  # discard up to two cards, draw that many
            low = [x for x in P.hand if x is not P.cmd and E.card_value(P, x) < 3]
            n = min(2, len(low))
            if n:
                s.discard_worst(P, n, why="to Fable of the Mirror-Breaker")
                P.draw(n, opp)
        elif b["chapter"] == 3:
            old = b["card"]
            b["card"] = dict(old, face=REFLECTION, creature=True, types=("Enchantment", "Creature"), sub=("Goblin", "Shaman"), p=2,
                             tough=2, roles={"threat"}, orig=old)  # fmt: skip
            b.update(p=2, t=2, sick=True, kw=set(), since=s.turn_id)
            s.tell_card(P, FABLE, "becomes", REFLECTION, "(2/2)", kind="trigger")

    def reflection(s, P, opp, b, late):
        """{1}, {T}: a copy with haste of another nonlegendary creature of ours, sacrificed at the next end step."""
        if b["card"]["face"] != REFLECTION or late or b["sick"] or b.get("tapped") or not P.untapped:
            return
        pool = [x for x in P.board if x["card"]["creature"] and x is not b and not x["token"] and not x["card"]["legendary"]
                and "_orig" not in x["card"]]  # fmt: skip
        if not pool or max(E.threat_value(x["card"]) for x in pool) < 2.5:
            return
        s.pay_mana(P, E.can_pay(P.untapped, 1, [], False, P.life, P.floor) or ((0,), 0))
        b["tapped"] = True
        before = {id(x) for x in P.board}
        s.copy_token(P, opp, forgemod.Filter("Creature"), False, None, b)
        for x in P.board:
            if id(x) not in before and x["token"] and "Haste" not in x["kw"]:
                x["kw"] = set(x["kw"]) | {"Haste"}
                x["sick"], x["fleeting"] = False, "Sacrifice"
                break

    def converter(s, P, opp, b, late):
        """{T}: a card discarded to it makes a Treasure if it's a land, else a 2/2 Rogue. The exile isn't modelled: the card
        stays in the graveyard, and makes something once."""
        coins = b.get("coins") or []
        if b.get("tapped") or not coins:
            return
        c = next((x for x in coins if not x["land"]), coins[0])
        b["coins"] = [x for x in coins if x is not c]
        b["tapped"] = True
        s.run_atoms(
            P, opp, [("treasure", 1)] if c["land"] else [("token", 1, 2, 2, (), ("Rogue", ("B",)))], b, b["card"]
        )

    def curator(s, P, opp, b, late):
        """{1}: exile a card from a graveyard. With four card types among them it's +4/+4 with trample."""
        while P.untapped and not b.get("fed"):
            have = b.setdefault("types", set())
            pool = [(V, x) for V in (opp, P) for x in V.gy if set(x["types"]) - have]
            reach = have | {t for _V, x in pool for t in x["types"]}
            if not pool or len(reach) < 4 or not late and len(P.untapped) < 4 - len(have):
                return
            V, x = max(pool, key=lambda q: (len(set(q[1]["types"]) - have), q[0] is opp))
            s.pay_mana(P, E.can_pay(P.untapped, 1, [], False, P.life, P.floor) or ((0,), 0))
            V.gy.remove(x)
            V.exile.append(x)
            s.left_gy(V)
            have |= set(x["types"])
            s.tell(P, "exiles", x["face"], "from", s.whose(V, False), "graveyard (Keen-Eyed Curator)", kind="ability")
            if len(have) >= 4:
                b["fed"] = True
                b["p"], b["t"], b["kw"] = b["p"] + 4, b["t"] + 4, set(b["kw"]) | {"Trample"}
                s.tell_card(P, CURATOR, "is now", f"{b['p']}/{b['t']} with trample", kind="trigger")

    def best_fixture(s, P, opp, c, worst=3.5):
        """Their artifact or enchantment most worth destroying, if it's worth a card."""
        shot = dict(c, removal=dict(kind="destroy"))
        pool = [
            b
            for b in opp.board
            if {"Artifact", "Enchantment"} & set(b["card"]["types"]) and not b["token"] and s.can_hit(shot, b, opp)
        ]
        w = max(pool, key=lambda b: E.board_worth(b), default=None)
        return w if w is not None and E.board_worth(w) >= worst else None

    def cankerbloom(s, P, opp, b, late):
        """{1}, sacrifice it: destroy an artifact or an enchantment."""
        w = s.best_fixture(P, opp, b["card"], worst=4.5)
        r = E.can_pay(P.untapped, 1, [], False, P.life, P.floor)
        if w is None or not r:
            return
        s.pay_mana(P, r)
        s.kill(P, b, why="is sacrificed")
        s.tell_card(P, "Cankerbloom", "destroys", s.whose(opp, False, E._face(w)), E._face(w), kind="removal")
        s.kill(opp, w)

    # ---- Minsc & Boo's -2: sacrifice a creature, damage equal to its power, and cards too if it was the Hamster
    def boo_plan(s, P, opp):
        best = None
        for b in P.board:
            if not b["card"]["creature"] or b["cmd"] or s.phased(P, b):
                continue
            n = b["p"]
            kills = [
                x
                for x in opp.board
                if x["card"]["creature"]
                and 0 < x["t"] <= n
                and s.can_hit(dict(b["card"], removal=dict(kind="damage", n=n)), x, opp)
            ]
            hit = (
                99
                if n >= opp.life
                else max(
                    [E.board_worth(x) if not x["token"] else x["p"] for x in kills] or [0.4 * n]
                )
            )
            cards = min(n, max(0, len(P.lib) - 6)) if b["card"]["face"] == BOO else 0
            v = hit + 1.5 * cards - (n if b["token"] else E.threat_value(b["card"]))
            if best is None or v > best[0]:
                best = (v, b, cards)
        return best

    def boo(s, P, opp, src):
        plan = s.boo_plan(P, opp)
        if plan is None:
            return
        _v, b, cards = plan
        n = b["p"]
        s.kill(P, b, why="is sacrificed")
        if n >= opp.life:
            s.tell_card(P, "Minsc & Boo", "deals", n, "damage to", s.obj(opp), kind="damage")
            s.expect(opp, -n)
            opp.life -= n
        else:
            s.damage_best(opp, n, P, src=dict(face="Minsc & Boo, Timeless Heroes", colors=("R", "G")))
        if cards:
            P.draw(cards, opp)

    # ---- cards used from hand without being cast as printed
    def channel_step(s, P, opp, when):
        """Channel lands. Kept as a land while we're short of them. when: "late" (our second main phase), "attack" (their
        attack is coming: Eiganjo) or "end" (their end step)."""
        for c in [x for x in P.hand if x["land"] and x["face"] in CHANNEL]:
            spare = sum(1 for x in P.hand if x["land"]) > 1
            if len(P.lands) < (4 if spare else 6):
                continue
            g, pips, fn = CHANNEL[c["face"]]
            g = max(0, g - sum(1 for b in P.board if b["card"]["creature"] and b["card"].get("legendary")))
            r = E.can_pay(P.untapped, g, list(pips), False, P.life, P.floor)
            if r and getattr(s, fn)(P, opp, c, when, None):  # is there something to do with it?
                s.pay_mana(P, r)
                P.hand.remove(c)
                s.tell(P, "channels", c["face"], kind="ability")
                s.discarded(P, c)
                s.bury(P, c)
                getattr(s, fn)(P, opp, c, when, True)

    def channel_kill(s, P, opp, c, kind, n, worst, do, creature=False):
        shot = dict(c, colors=(), removal=dict(kind=kind, n=n))
        pool = [b for b in opp.board if (b["card"]["creature"] or not creature) and s.can_hit(shot, b, opp)
                and (kind != "damage" or b["t"] <= n)]  # fmt: skip
        w = max(pool, key=lambda b: E.board_worth(b) if not b["token"] else b["p"], default=None)
        if w is None or (E.board_worth(w) if not w["token"] else w["p"]) < worst:
            return False
        if do:
            word = "returns" if kind == "bounce" else "deals 4 damage to"
            s.tell_card(P, c["face"], word, s.whose(opp, False, E._face(w)), E._face(w), kind="removal")
            s.kill(opp, w, bounce=kind == "bounce")
        return True

    def boseiju(s, P, opp, c, when, do):
        w = s.best_fixture(P, opp, dict(c, colors=()))
        if when == "attack" or w is None:
            return False
        if do:
            s.tell_card(P, c["face"], "destroys", s.whose(opp, False, E._face(w)), E._face(w), kind="removal")
            s.kill(opp, w)
            basic = next((x for x in opp.lib if x["land"] and x["land"][0]["t"]), None)
            if basic is not None and s.search_library(opp, basic) is not None:  # its controller may fetch a basic type
                opp.lands.append(dict(info=basic["land"][0], ready=opp.turn, name=basic["face"], card=basic))
        return True

    def otawara(s, P, opp, c, when, do):
        return when == "end" and s.channel_kill(P, opp, c, "bounce", 0, 4.5, do)

    def eiganjo(s, P, opp, c, when, do):
        return when == "attack" and s.channel_kill(P, opp, c, "damage", 4, 3, do, creature=True)

    def takenuma(s, P, opp, c, when, do):
        """Mill three, then a creature or planeswalker card from the graveyard to hand."""
        pool = [x for x in P.gy if x["creature"] or x["pw"]]
        if when != "end" or len(P.lib) < 15 or not pool or max(E.threat_value(x) for x in pool) < 3.5:
            return False
        if do:
            for x in [P.lib.pop(0) for _ in range(3)]:
                s.bury(P, x)
            w = max((x for x in P.gy if x["creature"] or x["pw"]), key=E.threat_value)
            P.gy.remove(w)
            P.hand.append(w)
            s.tell(P, "returns", w["face"], "to hand", kind="draw")
        return True

    def sokenzan(s, P, opp, c, when, do):
        if when != "end":
            return False
        if do:
            for _ in range(2):
                s.token(P, 1, 1, ("Haste",), "Spirit")
        return True

    def adventure(s, P, opp, when):
        """An adventure's removal half (Petty Theft, Stomp). The creature is castable afterwards: the card is on an adventure in
        exile by the rules, and stays in hand here."""
        for c in [x for x in P.hand if x.get("adventure") and not x.get("adventured")]:
            k = c["adventure"]
            if when != "main" and not k["instant"]:
                continue
            t = s.removal_target(P, opp, k)
            v = 0 if t is None else E.board_worth(t) if not t["token"] else t["p"]
            if v < 3:
                continue
            r = E.castable(P, k, P.untapped, opp_turn=when != "main")
            if not r or r[2] != "normal":
                continue
            s.pay_mana(P, r)
            s.tell(P, "casts", k["face"], f"({c['face']}'s adventure)", kind="cast")
            i = next(i for i, x in enumerate(P.hand) if x is c)
            del P.hand[i]
            if s.stack_fights and s.fight(P, k, False, v, target=t) is not None:
                s.bury(P, c)
                continue
            P.hand.append(dict(c, adventured=True))
            s.apply_removal(P, opp, k)

    def enable_discard(s, P, opp):
        """Asmoranomardicadaistinaculdacar costs {B/R} in a turn we've discarded. Cycle or landcycle a card, or use an outlet
        on the board, while the mana for both is there."""
        c = P.cmd
        if not (c is not None and c.get("discard_cost") and P.cmd_zone) or P.discard_turn == s.turn_id:
            return
        price = P.tax * P.cmd_casts + c["discard_cost"][0]
        fits = lambda left: E.can_pay(left, price, list(c["discard_cost"][1]), False, P.life, P.floor)
        if not fits(P.untapped):
            return
        ways = []
        for x in P.hand:
            life, cost = (
                x["cycling"] if x.get("cycling") else (0, x["landcycle"][0]) if x.get("landcycle") else (0, None)
            )
            if cost is None or life and P.life - life <= P.floor or x["land"] and len(P.lands) < 3:
                continue
            r = E.can_pay(P.untapped, *cost, False, P.life, P.floor)
            if r and fits(E.spend(P.untapped, r[0])):
                ways.append((len(r[0]) + 0.3 * life + 0.3 * E.card_value(P, x), x, r, life))
        if ways:
            _v, x, r, life = min(ways, key=lambda w: w[0])
            s.cycle_card(P, opp, x, r, life)

    def life_for_x(s, P, opp, c):
        """Fire Covenant's X: the toughness of the creatures it's worth paying life to kill."""
        shot = dict(c, removal=dict(kind="damage", n=99))
        left = min(12, P.life - max(P.floor, 0) - 3)
        total = 0
        worth = lambda b: E.board_worth(b) if not b["token"] else b["p"]
        for b in sorted(opp.board, key=lambda b: -worth(b)):
            if (
                b["card"]["creature"]
                and 0 < b["t"] <= left - total
                and worth(b) >= 0.4 * b["t"] + (2.5 if not total else 0)
            ):
                if s.can_hit(shot, b, opp):
                    total += b["t"]
        return total


from . import engine as E  # noqa: E402  (after the class: engine imports this module as it loads)
