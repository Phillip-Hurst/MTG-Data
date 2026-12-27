"""
Single cards of the current Standard decks that need a line of play of their own: Superior Spider-Man copying a creature
in a graveyard, Bringer of the Last Gift, Uldaros Theorix, The Naked Time, Magda and the rest.

CARDS goes into staples.CARDS. ATOMS are effects as in standard.py: do_<name> plays one, worth_<name> values it.
engine.Game mixes StandardCards in.
"""

from mtg_data.sim import forge as forgemod
from mtg_data.sim import staples

SPIDER_MAN = "Superior Spider-Man"
BRINGER = "Bringer of the Last Gift"
THEORIX = "Uldaros Theorix"
MAGDA = "Magda, the Hoardmaster"
NURSERY = "Sapling Nursery"
CURIOSITY = "Enduring Curiosity"
ENDURING = tuple("Enduring " + x for x in ("Curiosity", "Innocence", "Courage", "Tenacity", "Vitality"))
AXONIL = "Ojer Axonil, Deepest Might"
RESONANCE = "Leyline of Resonance"
DROWNER = "Floodpits Drowner"
HYDRA = "Guiding Hydra"
FEAST = "Case of the Uneaten Feast"
FOMO = "Fear of Missing Out"
KILI = "Kíli the Resourceful"
KIRK = "Captain James T. Kirk"
OOZE = "The Ooze"
SETTLE = "Settle the Wreckage"
FLASHBACK = "Flashback"
MADUIN = "Summon: Esper Maduin"

F = forgemod.Filter
MOUNTAIN = F("Mountain.Basic")

ATOMS = frozenset(
    [
        "amalia",
        "bounty",
        "burn_together",
        "command_copy",
        "command_sweep",
        "confidant",
        "copy_self",
        "cryomancer",
        "dread",
        "encore",
        "encore_card",
        "capstone",
        "mill_them",
        "starcage",
        "wistful",
        "vampire",
        "engine_mana",
        "exile_eight",
        "full_bore",
        "greeter",
        "hatch",
        "hoard",
        "hone",
        "khan",
        "khan_three",
        "khan_two",
        "last_gift",
        "lynx",
        "machinations",
        "maestro",
        "random_find",
        "sac_land",
        "solve",
        "stoke",
        "storm_emblem",
        "surge",
        "tablet",
        "tap_self",
        "theorix",
        "thor_find",
        "thorin",
        "untap_self",
        "vanish_shield",
        "wake_self",
    ]
)

CARDS = {
    "The Naked Time": {
        "rules": {"chapters": [(("land_search", True, 1, MOUNTAIN, True),), (("surge",),), (("sac_land",),)]}
    },
    "The Misty Mountains Cold": {"rules": {"chapters": [(("treasure", 1), ("hoard",))] * 4}},
    "Awaken the Honored Dead": {
        "rules": {
            "chapters": [
                (("removal", dict(kind="destroy", flt=F("Permanent.nonLand"))),),
                (("mill_self", 3),),
                (("may_discard", 1), ("regrow", F("Creature,Land"))),
            ]
        }
    },
    "The Wrath of Khan": {"rules": {"chapters": [(("khan",),), (("khan_two",),), (("khan_three",),)]}},
    MADUIN: {
        "rules": {
            "chapters": [
                (("dig", 1, 1, F("Permanent"), "top"),),
                (("mana", ("G", "G")),),
                (("pump_all", F("Creature.Other+YouCtrl"), 2, 2, ("Trample",)),),
            ]
        }
    },
    "Obsessive Pursuit": {"rules": {"counts_sacs": True}},
    "Sage of the Skies": {},  # Standard.spell_cast makes the copy
    "Esper Origins": {},  # Standard.flashed_back
    SPIDER_MAN: {},
    BRINGER: {"rules": {"etb": [("if", (("was_cast",),), (("last_gift",),))]}},
    THEORIX: {"rules": {"etb": [("if", (("was_cast",),), (("theorix",),))]}},
    "Sunspine Lynx": {"rules": {"etb": [("lynx",)]}},
    "Seasoned Cryomancer": {
        "rules": {"etb": [("draw", 2), ("cryomancer",)], "gy_act": dict(mana="{3}{U}{U}", atoms=[("draw", 2)])}
    },
    "Tasha Yar, Out of Time": {"rules": {"gy_act": dict(mana="{2}{R}", atoms=[("encore",)], sorcery=True)}},
    "Gastal Thrillroller": {
        "rules": {
            "etb": [("wake_self",)],
            "gy_act": dict(mana="{2}{R}", discard=1, atoms=[("encore_card",)], sorcery=True),
        }
    },
    "Earthbender Ascension": {},
    "Town Greeter": {"rules": {"etb": [("greeter",)]}},
    "Enlightened Confidant": {"rules": {"end": [("if", (("gained",),), (("confidant",),))]}},
    "Amalia Benavides Aguirre": {"rules": {"life_gain": [("explore",), ("amalia",)]}},
    FEAST: {
        "main": "feast",
        "rules": {"end": [("if", (("svar", ("expr", "Count$LifeYouGainedThisTurn", {}), "GE", 5),), (("solve",),))]},
    },
    MAGDA: {"main": "magda", "rules": {"crime": [("once", (("treasure", 1, True),))]}},
    DROWNER: {"main": "drown", "drop": "activated"},
    HYDRA: {"rules": {"combat": [("engine_mana",)]}},
    CURIOSITY: {},  # StandardCards.last_words brings the Enduring creatures back
    AXONIL: {},
    RESONANCE: {},
    NURSERY: {},
    OOZE: {"main": "ooze", "rules": {"counter_leaves": True}},
    "Ambitious Augmenter": {"rules": {"fractal": True}},
    "Tersa Lightshatter": {
        "rules": {"attack": [("if", (("word", "Threshold"),), (("random_find",),))]},
    },
    FOMO: {"rules": {"etb": [("loot_discard", 1), ("draw", 1)]}},
    "Oblivious Bookworm": {"rules": {"end": [("draw", 1), ("loot_discard", 1)]}},
    "Thor, God of Thunder": {"rules": {"etb": [("thor_find",)]}},
    "Thorin, Mountain-king": {"rules": {"etb": [("thorin",)]}},
    "Dwalin, Weaponmaster": {"rules": {"etb": [("hone",)], "attack": [("hone",)]}},
    KILI: {"set": {"storied": True}},
    "Tiger-Seal": {"rules": {"upkeep": [("tap_self",)], "second_draw": [("untap_self",)]}},
    "Emeritus of Ideation": {"rules": {"attack": [("exile_eight",)]}},
    "Leatherhead, Swamp Stalker": {"rules": {"hit": [("vanish_shield",)]}},
    "Tablet of Discovery": {"rules": {"etb": [("tablet",)]}, "missing": ()},
    "Hearth Elemental": {"set": {"adventure_atoms": (("stoke",),)}},
    "Elusive Otter": {"set": {"adventure_atoms": (("bounty",),)}},
    "Callous Sell-Sword": {"set": {"adventure_atoms": (("burn_together",),)}},
    "Jace's Machinations": {"rules": {"spell": [("empower", 8), ("machinations",)]}, "set": {"eot": True}},
    "Impractical Joke": {},
    "Wistfulness": {"rules": {"etb": [("wistful",)]}},
    "Pinnacle Starcage": {"rules": {"etb": [("starcage",)]}, "drop": "activated", "main": "open_cage"},
    "Salt Vampire": {"rules": {"etb": [("vampire",)]}},
    "Improvisation Capstone": {"rules": {"spell": [("capstone",)]}},
    "Molten-Core Maestro": {"rules": {"cast_is": [("counters", 1), ("maestro",)]}},
    "Drake Hatcher": {"rules": {"hit": [("hatch",)]}},
    "Rapturous Moment": {
        "rules": {"spell": [("draw", 3), ("loot_discard", 2), ("mana", ("U", "U", "R", "R", "R"))]},
        "roles": {"draw"},
    },
    "Secret Identity": {
        "rules": {"spell": [("pump", "base", 3, 4, ("Flying", "Vigilance"))], "modes": None},
        "set": {"protect": {"hexproof_one": True}, "modes": False},
        "roles": {"pump", "protect"},
    },
    "Dragonfire Blade": {"rules": {"equip_by_colour": True}},
    "Turn Inside Out": {"rules": {"spell": [("pump", "target", 3, 0, ()), ("dread",)]}, "roles": {"pump"}},
    "Full Bore": {"rules": {"spell": [("pump", "target", 3, 2, ()), ("full_bore",)]}, "roles": {"pump"}},
    "Deadly Cover-Up": {},
    "Requiting Hex": {},
    "Ashling's Command": {
        "rules": {
            "modes": [
                (("command_copy",),),
                (("draw", 2),),
                (("command_sweep", 2),),
                (("treasure", 2),),
            ],
            "choose": 2,
            "repeat": False,
        }
    },
    "Lumbering Worldwagon": {
        "rules": {
            "etb": [("land_search", True, 1, F("Land.Basic"), True)],
            "attack": [("land_search", True, 1, F("Land.Basic"), True)],
        }
    },
    "Formidable Speaker": {"missing": ("{1}, {T}: untap another permanent",)},
    "Ral, Crackling Wit": {
        "loyalty": {
            1: [("token", 1, 1, 1, (), ("Otter", ("U", "R")), "prowess")],
            -10: [("draw", 3), ("storm_emblem",)],
        },
    },
    SETTLE: {"set": {"eot": False}},
}
staples.CARDS.update(CARDS)


class StandardCards:
    """Mixed into engine.Game."""

    # ------------------------------------------------------------------ as it enters
    def mind_swap(s, P, opp, c):
        """Superior Spider-Man enters as a copy of a creature card in a graveyard, a 4/4 under his own name, and exiles it.
        Returns the card he is on the battlefield."""
        pool = [(V, x) for V in (P, opp) for x in V.gy if x["creature"]]
        worth = lambda x: s.copy_worth(P, opp, x)
        V, w = max(pool, key=lambda q: worth(q[1]), default=(None, None))
        if w is None or worth(w) < 1.0:
            return c
        V.gy = [x for x in V.gy if x is not w]
        if w is V.cmd:
            V.cmd_zone = True
        else:
            V.exile.append(w)
        s.left_gy(V)
        s.tell(P, "has Superior Spider-Man enter as a copy of", w["face"], kind="trigger")
        out = dict(w, p=4, tough=4, sub=tuple(w.get("sub") or ()) + ("Spider", "Human", "Hero"), legendary=w["legendary"],
                   orig=c, _cast=c.get("_cast"), _paid=(), star=False)  # fmt: skip
        return out

    def copy_worth(s, P, opp, x):
        """What a copy of creature card x does beyond being a 4/4."""
        if x["face"] == BRINGER:
            return s.gift_worth(P, opp)
        kws = 1.0 * bool(x["kw"] & {"Flying", "Deathtouch", "Hexproof"}) + 0.5 * bool(
            x["kw"] & {"Lifelink", "Menace", "Trample"}
        )
        sp = E.SPECIAL.get(x["face"], {})
        v = kws + s.etb_worth(x) + E.auto_value(x) * 0.7 + (3.0 if x.get("removal") else 0)
        if x["face"] == THEORIX:
            v += s.theorix_pick(P, opp, x)[1]
        return v + 2.0 * sum(1 for k in sp if k.startswith("etb") or k in ("atraxa", "balemurk", "kefka"))

    def best_copy(s, P):
        """What Superior Spider-Man would be worth beyond a 4/4, cast now: the best creature card in either graveyard."""
        opp = s.other(P)
        return max((s.copy_worth(P, opp, x) for V in (P, opp) for x in V.gy if x["creature"]), default=0.0)

    def waits_to_copy(s, P, c):
        """Spider-Man with nothing worth copying is a plain 4/4 for four: hold him until there is, unless the game won't wait."""
        return c["face"] == SPIDER_MAN and P.turn < 8 and P.life > 8 and len(P.held()) <= 7 and s.best_copy(P) < 2.0

    # ------------------------------------------------------------------ Bringer of the Last Gift
    def gift_worth(s, P, opp):
        mine = sum(E.threat_value(x) + s.etb_worth(x) for x in P.gy if x["creature"] and x["face"] != BRINGER)
        theirs = sum(E.threat_value(x) for x in opp.gy if x["creature"])
        lost = sum(s.body_worth(b) for b in P.board if b["card"]["creature"])
        killed = sum(s.body_worth(b) for b in opp.board if b["card"]["creature"])
        return mine - theirs + killed - lost

    def do_last_gift(s, P, opp, a, src, card):
        """Each player sacrifices every other creature, then returns the creature cards that were already in the graveyard."""
        back = {id(X): [x for x in X.gy if x["creature"]] for X in (P, opp)}
        for X in (P, opp):
            for b in list(X.board):
                if b["card"]["creature"] and b is not src and b in X.board:
                    s.kill(X, b, why="is sacrificed")
        if any(x[0] in ("no_gy_enter", "no_cheat") for x, _b, _X in E.statics(P)):
            return
        for X in (P, opp):
            for x in back[id(X)]:
                if any(x is y for y in X.gy) and x is not X.cmd:
                    X.gy = [y for y in X.gy if y is not x]
                    s.tell(X, "returns", x["face"], "to the battlefield", kind="reanimate")
                    X.stats["reanimations"] += 1
                    s.enter(X, x, s.other(X))

    # ------------------------------------------------------------------ Uldaros Theorix
    def theorix_pick(s, P, opp, skip=None):
        """(the cards Uldaros would copy, what they're worth): up to one nonland card of each type, total mana value 6 or less."""

        def worth(x):
            if x["inst_sorc"]:
                if "counter" in x["roles"] and not x.get("modes"):
                    return 0.0
                return s.spell_worth(P, opp, x) + (1.5 * (x.get("draw") or 0) if not x.get("forge") else 0)
            return E.threat_value(x) * 0.8 + s.etb_worth(x)

        pool = sorted(
            (x for x in P.gy if x is not skip and not x["land"] and x["mv"] <= 6 and not x.get("x_spell")), key=worth, reverse=True
        )[:10]
        best, used = [], None

        def search(i, left, types, picked, v):
            nonlocal best, used
            if used is None or v > used:
                best, used = list(picked), v
            for j in range(i, len(pool)):
                x = pool[j]
                t = next((t for t in x["types"] if t not in types), None)
                if x["mv"] <= left and t and worth(x) > 0.8:
                    search(j + 1, left - x["mv"], types | {t}, picked + [x], v + worth(x))

        search(0, 6, frozenset(), [], 0.0)
        return best, used or 0.0

    def do_theorix(s, P, opp, a, src, card):
        """Exile up to one nonland card of each type from the graveyard and cast copies with total mana value 6 or less."""
        best, _worth = s.theorix_pick(P, opp)
        P.gy = [x for x in P.gy if not any(x is y for y in best)]
        P.exile += best
        if best:
            s.left_gy(P)
        for x in best:
            copy = dict(x, _copied=True)
            s.tell(P, "casts a copy of", x["face"], f"({THEORIX})", kind="cast")
            s.on_cast(P, copy, opp)
            if x["inst_sorc"]:
                n = len(P.gy)
                s.resolve(P, copy, opp)
                P.gy = P.gy[:n] + [y for y in P.gy[n:] if y is not copy]  # a copy isn't a card
            else:
                s.enter(P, copy, opp, token=True)

    # ------------------------------------------------------------------ Sagas and turns
    def do_surge(s, P, opp, a, src, card):
        P.surge = s.turn_id

    def do_sac_land(s, P, opp, a, src, card):
        """Sacrifice a land: a tapped-out or one-colour one."""
        if P.lands:
            l = min(P.lands, key=lambda l: (l.get("earth") is not None, len(l["info"]["c"]), l["ready"] <= P.turn))
            s.lose_land(P, l, "sacrifices")

    def lose_land(s, P, l, verb):
        b = next((b for b in P.board if b.get("earth") is l), None)
        if b is not None:
            b.pop("earth")
            P.board = [x for x in P.board if x is not b]
        P.lands = [x for x in P.lands if x is not l]
        code = l["info"]["c"] + l["info"].get("hurts", "")
        if l["ready"] <= P.turn and code in P.untapped and len(P.untapped) > len(P.sources()):
            i = P.untapped.index(code)
            P.untapped = P.untapped[:i] + P.untapped[i + 1 :]
        s.bury(P, l["card"])
        P.sacs = (s.turn_id, 1 + (P.sacs[1] if P.sacs[0] == s.turn_id else 0))
        s.tell(P, verb, l["name"], kind="leaves")

    def do_hoard(s, P, opp, a, src, card):
        """The Misty Mountains Cold: with four Treasures the Saga goes and a 6/6 Dragon with flying comes."""
        n = sum(1 for b in P.board if b.get("trinket") == "Treasure")
        if n >= 4 and src is not None and src in P.board:
            s.kill(P, src, why="is sacrificed")
            s.token(P, 6, 6, ("Flying",), "Dragon", ("R",))

    def do_khan(s, P, opp, a, src, card):
        """The Wrath of Khan: 4 damage to a creature, and it's ours this turn if it lives."""
        shot = dict(card, removal=dict(kind="damage", n=4))
        pool = [b for b in opp.board if b["card"]["creature"] and s.can_hit(shot, b, opp)]
        dead = [b for b in pool if b["t"] <= 4]
        worth = lambda b: s.body_worth(b)
        if dead and (not pool or worth(max(dead, key=worth)) + 1 >= worth(max(pool, key=worth)) * 0.6):
            b = max(dead, key=worth)
            s.tell_card(
                P, card["face"], "deals 4 damage to", s.whose(opp, False, E._face(b)), E._face(b), kind="removal"
            )
            s.aimed_at(opp, P, b)
            s.kill(opp, b)
        elif pool:
            b = max(pool, key=lambda b: b["p"])
            s.aimed_at(opp, P, b)
            if b in opp.board:
                s.borrow(P, opp, b)

    def borrow(s, P, opp, b):
        """b is P's until the end of the turn, untapped and with haste."""
        opp.board = [x for x in opp.board if x is not b]
        b["owner"] = b.get("owner", opp)
        b["borrowed"] = opp
        b.pop("tapped", None)
        b["sick"] = False
        P.board.append(b)
        s.tell(P, "takes", E._face(b), "until the end of the turn", kind="removal")

    def give_back(s, P):
        for b in [b for b in P.board if b.get("borrowed") is not None]:
            V = b.pop("borrowed")
            if b.get("owner") is V:
                b.pop("owner")
            P.board = [x for x in P.board if x is not b]
            b["sick"] = True
            V.board.append(b)
            s.tell(V, "gets", E._face(b), "back", kind="trigger")

    def do_khan_two(s, P, opp, a, src, card):
        """Exile a card from hand to draw one."""
        low = min((x for x in P.hand if x is not P.cmd), key=lambda x: E.card_value(P, x), default=None)
        if low is not None and E.card_value(P, low) <= 4.0:
            P.hand = [x for x in P.hand if x is not low]
            P.exile.append(low)
            s.tell(P, "exiles", low["face"], "from hand", kind="discard")
            P.draw(1, opp)

    def do_khan_three(s, P, opp, a, src, card):
        """Each opponent sacrifices a nontoken permanent of their choice: a spare land, or their worst permanent."""
        perms = [b for b in opp.board if not b["token"]]
        low = min(perms, key=lambda b: E.board_worth(b), default=None)
        if opp.lands and (low is None or len(opp.lands) >= 5 or E.board_worth(low) >= 2.5):
            s.lose_land(opp, min(opp.lands, key=lambda l: len(l["info"]["c"])), "sacrifices")
        elif low is not None:
            s.kill(opp, low, why="is sacrificed")

    # ------------------------------------------------------------------ enters and ends
    def do_lynx(s, P, opp, a, src, card):
        """Damage to each player for the nonbasic lands they control."""
        for X in (opp, P):
            n = sum(1 for l in X.lands if "Basic" not in l["card"]["sup"])
            if n:
                s.say(card["face"], "deals", n, "damage to", s.obj(X), who=P, kind="damage")
                s.expect(X, -n)
                X.life -= n
        s.burned(P, opp)

    def do_cryomancer(s, P, opp, a, src, card):
        """Discard two, then tap and stun a creature for each nonland card discarded."""
        s.discard_worst(P, 2)
        n = sum(1 for x in s.handled if not x["land"])
        if n:
            s.do_tap(P, opp, ("tap", n, 1), src, card)

    def do_greeter(s, P, opp, a, src, card):
        """Mill four; a land among them to hand, and 2 life if it's a Town."""
        seen = [P.lib.pop(0) for _ in range(min(4, len(P.lib)))]
        for x in seen:
            s.bury(P, x)
        s.tell(P, "mills", E._names([x["face"] for x in seen]), kind="look")
        pool = [x for x in seen if x["land"] and any(x is y for y in P.gy)]
        if pool:
            w = max(pool, key=lambda x: ("Town" in x["sub"], len(x["land"][0]["c"])))
            P.gy = [x for x in P.gy if x is not w]
            P.hand.append(w)
            if "Town" in w["sub"]:
                P.life += 2

    def do_confidant(s, P, opp, a, src, card):
        """Surveil 1; a card with mana value up to the life gained this turn goes to hand by way of the graveyard."""
        if not P.lib:
            return
        n = P.gained[1] if P.gained[0] == s.turn_id else 0
        if P.lib[0]["mv"] <= n:
            c = P.lib.pop(0)
            P.hand.append(c)
            s.tell(P, "surveils", c["face"], "and puts it into hand", kind="draw")
        else:
            s.run_atoms(P, opp, [("surveil", 1)], src, card)

    def do_amalia(s, P, opp, a, src, card):
        """At exactly 20 power every other creature is destroyed."""
        if src is not None and src in P.board and src["p"] == 20:
            for X in (P, opp):
                for b in list(X.board):
                    if b["card"]["creature"] and b is not src and not E.kw_has(b, "indestructible"):
                        s.kill(X, b)

    def do_tablet(s, P, opp, a, src, card):
        """Mill a card and play it this turn if we can; if we don't, it stays in the graveyard."""
        if P.lib:
            c = P.lib.pop(0)
            P.hand.append(dict(c, until_eot=s.turn_id, _gy=True))
            s.tell(P, "mills", c["face"], "and may play it this turn", kind="draw")

    def do_thor_find(s, P, opp, a, src, card):
        """Exile an Equipment, instant or sorcery card from the graveyard and play it through our next turn."""
        pool = [x for x in P.gy if x["inst_sorc"] or "Equipment" in (x.get("sub") or ())]
        if pool:
            w = max(pool, key=lambda x: (s.spell_worth(P, opp, x) if x["inst_sorc"] else 2.0, x["mv"]))
            P.gy = [x for x in P.gy if x is not w]
            s.left_gy(P)
            P.hand.append(dict(w, until_eot=s.turn_id + (2 if s.active is P else 1)))
            s.tell(P, "exiles", w["face"], "from the graveyard and may cast it", kind="draw")

    def do_random_find(s, P, opp, a, src, card):
        if P.gy:
            w = s.rng.choice(P.gy)
            P.gy = [x for x in P.gy if x is not w]
            s.left_gy(P)
            P.hand.append(dict(w, until_eot=s.turn_id))
            s.tell(P, "exiles", w["face"], "at random from the graveyard and may play it", kind="draw")

    def do_exile_eight(s, P, opp, a, src, card):
        if src is not None and not src.get("prepared") and len(P.gy) >= 8:
            gone = sorted(P.gy, key=lambda x: E.threat_value(x) if x["creature"] else x["mv"] * 0.3)[:8]
            P.gy = [x for x in P.gy if not any(x is y for y in gone)]
            P.exile += gone
            s.left_gy(P)
            src["prepared"] = True
            s.tell(P, "exiles", "eight cards from the graveyard:", src["card"]["face"], "is prepared", kind="trigger")

    def do_vanish_shield(s, P, opp, a, src, card):
        """Leatherhead: her hexproof counter for one of their artifacts or enchantments."""
        w = s.best_fixture(P, opp, card, worst=3.0)
        if src is not None and src.get("shield") and w is not None:
            src.pop("shield")
            src["kw"] = set(src["kw"]) - {"Hexproof"}
            s.tell_card(P, card["face"], "destroys", s.whose(opp, False, E._face(w)), E._face(w), kind="removal")
            s.kill(opp, w)

    def do_copy_self(s, P, opp, a, src, card):
        """A token that's a copy of the source."""
        if src is not None or card is not None:  # Sphinx of False Conclusions has died by now
            c = dict(src["card"] if src is not None else card)
            s.tell(P, "creates", "a token copy of", c["face"], kind="token")
            s.enter(P, c, opp, token=True)

    def worth_copy_self(s, P, opp, a):
        return 3.0

    def do_tap_self(s, P, opp, a, src, card):
        if src is not None:
            src["tapped"] = True

    def do_untap_self(s, P, opp, a, src, card):
        if src is not None:
            src.pop("tapped", None)

    # ------------------------------------------------------------------ from the graveyard
    def gy_abilities(s, P, opp, when):
        """Abilities of cards in the graveyard that exile or return them. when: "main" (late) or "end"."""
        for c in list(P.gy):
            g = E.AUTO.get(c["face"], {}).get("gy_act")
            if not g or g.get("sorcery") and when != "main" or not any(c is x for x in P.gy):
                continue
            cost = E.parse_cost(g["mana"])
            r = E.can_pay(P.untapped, *cost, False, P.life, P.floor)
            if not r or when == "main" and not g.get("sorcery") and s.spare_mana(P, len(r[0]), "main") is None:
                continue
            if g.get("discard"):
                low = [x for x in P.hand if x is not P.cmd and E.card_value(P, x) <= 4.0]
                if not low:
                    continue
                s.discard_worst(P, g["discard"], why="to " + c["face"])
            s.pay_mana(P, r)
            P.gy = [x for x in P.gy if x is not c]
            s.tell(P, "activates", c["face"], "from the graveyard", kind="ability")
            if not g["atoms"][0][0].startswith("encore"):
                P.exile.append(c)
            s.left_gy(P)
            s.run_atoms(P, opp, g["atoms"], None, c)

    def do_encore(s, P, opp, a, src, card):
        """Tasha Yar: a token copy until the end of the turn, for the exiled card."""
        P.exile.append(card)
        c = dict(card)
        s.enter(P, c, opp, token=True, sick=False)
        for b in P.board:
            if b["card"] is c:
                b["fleeting"] = "Sacrifice"

    def do_encore_card(s, P, opp, a, src, card):
        """Gastal Thrillroller comes back, once: a finality counter exiles it next time."""
        s.enter(P, card, opp, sick=False)
        for b in P.board:
            if b["card"] is card:
                b["finality"] = True

    def do_wake_self(s, P, opp, a, src, card):
        if src is not None and not src["card"]["creature"]:
            s.wake_vehicle(P, src, "as it enters")
            src["sick"] = False

    def last_words(s, V, b):
        """b, a creature card of V's, has died: the ones that come back."""
        c = b["card"]
        if b["token"] or c.get("_copied"):
            return
        printed = c
        while printed.get("orig") or "_orig" in printed:
            printed = printed.get("_orig") or printed["orig"]
        if not any(printed is x for x in V.gy):
            return
        if c["face"] in ENDURING and c["creature"]:  # it returns as an enchantment that isn't a creature
            V.gy = [x for x in V.gy if x is not printed]
            s.enter(V, dict(printed, creature=False, types=("Enchantment",), sub=(), orig=printed), s.other(V))
            s.tell(V, "gets", c["face"], "back as an enchantment", kind="trigger")
        elif c["face"] == AXONIL:  # Temple of Power
            V.gy = [x for x in V.gy if x is not printed]
            V.lands.append(dict(info=dict(c="R", t=(), e="untapped", n=1), ready=V.turn + 1, name="Temple of Power",
                                card=dict(printed, sup=(), types=("Land",), sub=()), since=s.turn_id))  # fmt: skip
            s.tell(V, "gets", c["face"], "back as Temple of Power", kind="trigger")
            s.landfall(V, s.other(V))

    # ------------------------------------------------------------------ main-phase abilities
    def feast(s, P, opp, b, late):
        """Case of the Uneaten Feast: solved at an end step with 5 life gained. Sacrificed to cast creature cards from the
        graveyard this turn, when there's the mana for two or a good one."""
        if not b.get("solved") or late:
            return
        left, line = list(P.untapped), []
        for x in sorted((x for x in P.gy if x["creature"]), key=lambda x: -E.threat_value(x) - s.etb_worth(x)):
            r = E.castable(P, x, left)
            if r and r[2] == "normal":
                left = E.spend(left, r[0])
                line.append(x)
        if sum(E.threat_value(x) + s.etb_worth(x) for x in line) < 7:
            return
        s.kill(P, b, why="is sacrificed")
        for x in line:
            r = E.castable(P, x, P.untapped)
            if r and any(x is y for y in P.gy):
                s.play_from_gy(P, opp, x, r[0], r[1], "feast")

    def do_solve(s, P, opp, a, src, card):
        if src is not None and not src.get("solved"):
            src["solved"] = True
            s.tell(P, "solves", card["face"], kind="trigger")

    def magda(s, P, opp, b, late):
        """Three Treasures: a 4/4 Dragon with flying and haste."""
        if late:
            return
        pile = [x for x in P.board if x.get("trinket") == "Treasure"]
        while len(pile) >= 3:
            for x in pile[:3]:
                s.kill(P, x, why="is sacrificed")
            pile = [x for x in P.board if x.get("trinket") == "Treasure"]
            s.token(P, 4, 4, ("Flying", "Haste"), "Scorpion Dragon", ("R",))

    def drown(s, P, opp, b, late):
        """Floodpits Drowner: {1}{U}, {T}: it and a creature with a stun counter are shuffled away."""
        if b["sick"] or b.get("tapped"):
            return
        shot = dict(b["card"], removal=dict(kind="tuck"))
        pool = [x for x in opp.board if x["card"]["creature"] and x.get("stun") and s.can_hit(shot, x, opp)]
        w = max(pool, key=s.body_worth, default=None)
        r = E.can_pay(P.untapped, 1, ["U"], False, P.life, P.floor)
        if w is None or not r or s.body_worth(w) < 4.5:
            return
        s.pay_mana(P, r)
        s.tell_card(P, DROWNER, "shuffles", E._face(w), "away with itself", kind="removal")
        s.aimed_at(opp, P, w)
        s.kill(opp, w, tuck=s.rng.randrange(len(opp.lib) + 1))
        if b in P.board:
            s.kill(P, b, tuck=s.rng.randrange(len(P.lib) + 1))

    def ooze(s, P, opp, b, late):
        """{T}: exile a card from a graveyard, a Mutagen for it."""
        if b.get("tapped") or not late:
            return
        V = opp if opp.gy else P if P.gy else None
        if V is None:
            return
        w = max(V.gy, key=lambda x: E.threat_value(x) if x["creature"] else x["mv"] * 0.5) if V is opp else min(
            V.gy, key=lambda x: E.threat_value(x) if x["creature"] else x["mv"])  # fmt: skip
        V.gy = [x for x in V.gy if x is not w]
        V.exile.append(w)
        s.left_gy(V)
        b["tapped"] = True
        s.trinket(P, "Mutagen")
        if V is opp:
            s.commit_crime(P)

    def flashback_step(s, P, opp, when):
        """The card Flashback, on an instant or sorcery that isn't a counterspell or a removal spell for later: cards and
        value with mana to spare."""
        fb = next((x for x in P.hand if x["face"] == FLASHBACK), None)
        if fb is None:
            return
        best = None
        for k in P.gy:
            if not k["inst_sorc"] or k["face"] == FLASHBACK or k["roles"] & {"counter"} and not k.get("modes"):
                continue
            if when == "end" and not k["instant"] or k.get("spree") or k.get("x_spell"):
                continue
            v = s.spell_worth(P, opp, k) + (1.5 * (k.get("draw") or 0) if not k.get("forge") else 0)
            r = E.can_pay(P.untapped, k["g"], list(k["pips"]) + ["R"], True, P.life, P.floor)
            v += 2 * s.spell_payoff(P)  # two spells
            if len(P.lib) <= 20 and s.decks(P, k, 1):
                continue
            if r and v >= 3.0 and (when == "end" or s.spare_mana(P, len(r[0]), "main") is not None):
                if best is None or v > best[0]:
                    best = (v, k, r)
        if best is None:
            return
        _v, k, r = best
        s.pay_mana(P, r)
        P.hand = [x for x in P.hand if x is not fb]
        s.tell(P, "casts", FLASHBACK, "on", k["face"], kind="cast")
        s.on_cast(P, fb, opp)
        s.bury(P, fb)
        s.play_from_gy(P, opp, k, (), 0, "flashback")

    # ------------------------------------------------------------------ adventures that aren't removal
    def do_stoke(s, P, opp, a, src, card):
        """Stoke Genius: discard your hand, then draw two."""
        hand = [x for x in P.hand if x is not P.cmd]
        if hand:
            s.discard_worst(P, len(hand))
        P.draw(2, opp)

    def worth_stoke(s, P, opp, a):
        hand = [x for x in P.hand if x is not P.cmd]
        return 3.0 - sum(max(0.3, E.card_value(P, x) * 0.35) for x in hand[:-1] if True) if hand else 3.0

    def do_bounty(s, P, opp, a, src, card):
        """Grove's Bounty: X +1/+1 counters, all on the creature that gets through best."""
        pool = [b for b in P.board if b["card"]["creature"] and not s.phased(P, b)]
        if pool and s.x_paid:
            s.grow(P, max(pool, key=lambda b: (not b["sick"], E.threat_value(b["card"]))), s.x_paid)

    def worth_bounty(s, P, opp, a):
        ready = any(b["card"]["creature"] and not b["sick"] for b in P.board)
        return 1.3 * max(0, len(P.untapped) - 1) if ready else 0.0

    def do_burn_together(s, P, opp, a, src, card):
        """Burn Together: a creature of ours deals damage equal to its power, then goes."""
        me = s.together(P, opp)
        if me is not None:
            s.damage_best(opp, me["p"], P, src=dict(card, colors=("R",)))
            s.kill(P, me, why="is sacrificed")

    def together(s, P, opp):
        pool = [b for b in P.board if b["card"]["creature"] and b["p"] > 0]
        return max(pool, key=lambda b: b["p"], default=None)

    def worth_burn_together(s, P, opp, a):
        me = s.together(P, opp)
        if me is None:
            return 0.0
        if me["p"] >= opp.life:
            return 100.0
        kill = [b for b in opp.board if b["card"]["creature"] and 0 < b["t"] <= me["p"]]
        return max(map(s.body_worth, kill), default=0.0) - s.keep_value(P, me)

    def side_adventures(s, P, opp, when):
        """The adventure half of a creature in hand whose spell isn't removal."""
        for c in [
            x for x in P.hand if x.get("adventure_atoms") and x.get("adventure_face") and not x.get("adventured")
        ]:
            k = c["adventure_face"]
            atoms = c["adventure_atoms"]
            v = sum(getattr(s, "worth_" + a[0])(P, opp, a) for a in atoms)
            r = E.castable(P, k, P.untapped, opp_turn=False)
            if v < 1.8 or not r or r[2] != "normal" or not any(x is c for x in P.hand):
                continue
            if E.castable(P, c, P.untapped) and v < 6 and atoms[0][0] != "bounty":
                continue  # the creature itself
            P.untapped = E.spend(P.untapped, r[0])
            s.x_paid = len(P.untapped) if k.get("x_spell") or atoms[0][0] == "bounty" else 0
            if s.x_paid:
                P.untapped = []
            s.spent = len(r[0]) + s.x_paid
            P.hand = [x for x in P.hand if x is not c]
            s.tell(P, "casts", k["face"], f"({c['face']}'s adventure)", kind="cast")
            s.on_cast(P, k, opp)
            if s.fight(P, k, False, 4.0) is not None:
                s.bury(P, c)
                continue
            s.run_atoms(P, opp, atoms, None, k)
            P.hand.append(dict(c, adventured=True))  # on an adventure in exile, castable from there

    # ------------------------------------------------------------------ pumps
    def do_dread(s, P, opp, a, src, card):
        """Turn Inside Out: if the creature dies this turn, manifest dread."""
        if s.pump_on is not None:
            s.pump_on["dread"] = s.turn_id

    def do_full_bore(s, P, opp, a, src, card):
        b = s.pump_on
        if b is not None and b.get("warp"):
            s.pump(P, b, 0, 0, ("Trample", "Haste"))
            b["sick"] = False

    def manifest_dread(s, P):
        """The top two cards: one face down as a 2/2, the other to the graveyard."""
        if len(P.lib) < 3:
            return
        two = [P.lib.pop(0), P.lib.pop(0)]
        down = min(two, key=lambda x: E.threat_value(x) if x["creature"] else 0)
        s.bury(P, next(x for x in two if x is not down))
        hidden = dict(down, face="Manifested card", creature=True, types=("Creature",), sub=(), sup=(), legendary=False,
                      pw=False, land=None, kw=set(), colors=(), p=2, tough=2, roles={"threat"}, orig=down)  # fmt: skip
        P.board.append(dict(card=hidden, p=2, t=2, sick=True, kw=set(), token=False, cmd=False, loyalty=None,
                            uid=s.next_uid(), since=s.turn_id))  # fmt: skip
        s.tell(P, "manifests dread:", "a face-down 2/2", kind="token")

    def do_wistful(s, P, opp, a, src, card):
        """Wistfulness: {G}{G} exiles an artifact or enchantment, {U}{U} draws two and discards one. Evoked, its two hybrid
        pips pay for one of them."""
        gone = dict(kind="exile", flt=F("Artifact.OppCtrl,Enchantment.OppCtrl"))
        t = s.removal_target(P, opp, dict(card, removal=gone))
        have = [set(x) for x in P.land_mana()]
        both = not s.evoking and all(sum(k in x for x in have) >= 2 for k in "UG") and len(have) >= 5
        green = t is not None and (both or s.menace(opp, t) >= 4)
        if green:
            s.apply_removal(P, opp, dict(card, removal=gone))
        if both or not green:
            s.run_atoms(P, opp, [("draw", 2), ("loot_discard", 1)], src, card)

    def worth_wistful(s, P, opp, a):
        return 2.5

    def do_starcage(s, P, opp, a, src, card):
        """Exile every artifact and creature with mana value 2 or less until it leaves, mana rocks and tokens among them."""
        for X in (opp, P):
            for b in list(X.board):
                small = b["card"]["mv"] <= 2 and (b["card"]["creature"] or E.is_artifact(b["card"]))
                if small and b is not src and any(b is x for x in X.board) and not s.phased(X, b):
                    s.exile_until(P, src, X, b)
            for i in range(len(X.rock_cards) - 1, -1, -1):
                c = X.rock_cards[i]
                if c["mv"] <= 2 and src is not None:
                    X.rock_cards.pop(i)
                    X.rocks.pop(i)
                    X.exile.append(c)
                    src.setdefault("holds", []).append((X, c))
                    s.tell_card(X, c["face"], "is exiled", kind="leaves")

    def worth_starcage(s, P, opp, a):
        def small(X):
            on = [b for b in X.board if b["card"]["mv"] <= 2 and (b["card"]["creature"] or E.is_artifact(b["card"]))]
            return sum(E.board_worth(b) if not b["token"] else b["p"] for b in on) + 2 * sum(
                c["mv"] <= 2 for c in X.rock_cards
            )

        return small(opp) - small(P)

    def open_cage(s, P, opp, b, late):
        """Pinnacle Starcage, {6}{W}{W}: a 2/2 Robot for each card it holds, and the cage goes."""
        n = len(b.get("holds", ()))
        r = E.can_pay(P.untapped, 6, ["W", "W"], False, P.life, P.floor)
        if not late or not r or n < 2:
            return
        s.pay_mana(P, r)
        for V, c in b.pop("holds"):
            V.exile = [x for x in V.exile if x is not c]
            s.bury(V, c)
        s.tell(P, "opens Pinnacle Starcage", kind="ability")
        s.kill(P, b, why="is sacrificed")
        for _ in range(n):
            s.token(P, 2, 2, (), "Robot", (), artifact=True)

    def fills_graveyard(s, P):
        """Does P's list want its own graveyard full: reanimation, or 8 cards that are cast from it or count it?"""
        key = (P.name, "fills")
        if key not in s.gy_plan:
            uses = sum(1 for c in P.lib + P.hand + P.gy if c.get("flashback_cost") or c.get("escape") or "Delve" in c["kw"])
            s.gy_plan[key] = s.reanimator(P) or uses >= 8
        return s.gy_plan[key]

    def do_mill_them(s, P, opp, a, src, card):
        """Target player mills: us when the deck wants it, else the other player."""
        if s.fills_graveyard(P) and len(P.lib) > 15:
            opp = P
        n = min(s.val(a[1], P, card), len(opp.lib))
        for _ in range(n):
            s.bury(opp, opp.lib.pop(0))
        s.tell(opp, "mills", n, "cards" if n != 1 else "card", kind="mill")

    def worth_mill_them(s, P, opp, a):
        return 0.4 * s.val(a[1], P) if s.fills_graveyard(P) and len(P.lib) > 15 else 0.2

    def do_vampire(s, P, opp, a, src, card):
        """Salt Vampire: exile a nonland card from their hand; they draw one."""
        n = len(opp.exile)
        s.take_card(opp, P, F("Card.nonLand"), exile=True)
        if len(opp.exile) > n:
            opp.draw(1, P)

    def do_capstone(s, P, opp, a, src, card):
        """Improvisation Capstone: exile cards until their mana values reach 4, and cast them free this turn. Paradigm: again
        at the start of each of our first main phases."""
        total, out = 0, []
        while P.lib and total < 4:
            c = P.lib.pop(0)
            total += c["mv"]
            out.append(c)
        for c in out:
            if c["land"] or "counter" in c["roles"] and not c.get("modes"):
                P.exile.append(c)
            else:
                P.hand.append(dict(c, until_eot=s.turn_id, plotted=-1))
        s.tell(P, "exiles", E._names([c["face"] for c in out]) or "nothing", "from the top of the library", kind="draw")
        P.paradigm = True

    def worth_capstone(s, P, opp, a):
        return 8.0

    def do_maestro(s, P, opp, a, src, card):
        """Molten-Core Maestro: {R} for each point of its power when five or more mana went into the spell."""
        if src is not None and s.spent >= 5 and s.active is P:
            P.untapped = P.untapped + ["R~"] * max(0, src["p"])

    def worth_maestro(s, P, opp, a):
        return 0.5

    def do_hatch(s, P, opp, a, src, card):
        """Drake Hatcher: an incubation counter for each damage, and a 2/2 flying Drake for every three."""
        if src is None:
            return
        n = src.get("incubation", 0) + max(0, s.hit_damage)
        while n >= 3:
            n -= 3
            s.token(P, 2, 2, ("Flying",), "Drake", ("U",))
        src["incubation"] = n

    def worth_hatch(s, P, opp, a):
        return 1.5

    def do_storm_emblem(s, P, opp, a, src, card):
        """Ral's emblem: instant and sorcery spells P casts have storm."""
        P.storm = True
        s.tell(P, "gets", 'an emblem: "Instant and sorcery spells you cast have storm"', kind="ability")

    def worth_storm_emblem(s, P, opp, a):
        return 0.0 if P.storm else 30.0

    def storm(s, P, opp, c, n):
        """A copy of c for each spell cast before it this turn."""
        atoms = [a for a in E.AUTO.get(c["face"], {}).get("spell", ()) if a[0] != "counter_mode"]
        if not P.storm or not c["inst_sorc"] or n < 2 or not atoms:
            return
        s.tell(P, "copies", c["face"], f"{n - 1} time{'s' if n > 2 else ''} (storm)", kind="trigger")
        if all(a[0] == "removal" for a in atoms):
            atoms = atoms[:1]  # Into the Flood Maw prints one bounce for a gift promised and one for no gift
        was, s.to_face = s.to_face, n * s.burn_of(P, opp, c) >= opp.life
        for _ in range(min(n - 1, 12)):
            s.run_atoms(P, opp, atoms, None, c)
        s.to_face = was

    def decks(s, P, c, before=0):
        """Would casting c, with `before` spells ahead of it, draw the last of P's library without ending the game? Three
        Anthropological Missions draw three cards a spell, and none of it is optional."""
        if c["land"] or c["creature"]:
            return False
        n = sum(s.val(a[1], P) for b in P.board for a in E.AUTO.get(b["card"]["face"], {}).get("cast", ()) if a[0] == "draw")
        if n and n * before >= len(P.lib):
            return True
        n *= 1 + before
        times = 1 + before + (P.casts_turn[1] if P.casts_turn[0] == s.turn_id else 0) if P.storm and c["inst_sorc"] else 1
        n += times * sum(s.val(a[1 if a[0] == "draw" else 2], P, c)
                         for a in E.AUTO.get(c["face"], {}).get("spell", ()) if a[0] in ("draw", "dig"))  # fmt: skip
        return n >= max(1, len(P.lib)) and times * s.burn_of(P, s.other(P), c) < s.other(P).life

    def storm_line(s, P, opp):
        """The instants and sorceries worth casting now, in order: cards first, then answers with a target, cheapest first."""
        pool = [c for c in P.hand if c["inst_sorc"] and not c.get("x_spell") and "counter" not in c["roles"]
                and (E.castable(P, c, P.untapped) or (0, 0, ""))[2] == "normal"]  # fmt: skip
        finds = [c for c in pool if any(a[0] in ("draw", "dig") for a in E.AUTO.get(c["face"], {}).get("spell", ()))]
        hits = [c for c in pool if c not in finds and c.get("removal") and s.removal_target(P, opp, c) is not None]
        return [c for some in (finds, hits) for c in sorted(some, key=lambda c: (c["mv"], c["face"]))]

    def reach_emblem(s, P, opp):
        """Ral's emblem before anything else is cast, with cheap spells first when they bring him to the loyalty it takes."""
        for b in P.board:
            ab = next((x for x in E.AUTO.get(b["card"]["face"], {}).get("loyalty") or ()
                       if x["ult"] and any(a[0] == "storm_emblem" for a in x["atoms"])), None)  # fmt: skip
            if ab is None or b.get("walked") == s.turn_id or s.phased(P, b) or E.activation_blocked(P, b):
                continue
            while (b["loyalty"] or 0) + ab["delta"] < 0:
                need, left, line = -ab["delta"] - (b["loyalty"] or 0), list(P.untapped), []
                for c in s.storm_line(P, opp) + [c for c in P.hand if not (c["land"] or c["creature"] or c["inst_sorc"])]:
                    r = E.castable(P, c, left)
                    if r and r[2] == "normal":
                        left = E.spend(left, r[0])
                        line.append(c)
                if len(line) < need:
                    return
                P.untapped, ok = s.cast(P, line[0], P.untapped, opp)
                if not ok or b not in P.board:
                    return
            s.use_loyalty(P, opp, b, ab)
            return

    def storm_turn(s, P, opp):
        """A turn with Ral's emblem: everything on one turn, since each spell counts the ones before it. Cards first, then
        what answers their board; burn_out says when the burn is enough."""
        if not P.storm:
            s.reach_emblem(P, opp)
        if not P.storm:
            return
        for _ in range(40):
            s.burn_out(P, opp, "storm")
            s.play_lands(P, opp)
            line = s.storm_line(P, opp)
            if line:
                P.untapped, ok = s.cast(P, line[0], P.untapped, opp)
                if ok:
                    continue
            n = len(P.hand)
            s.flashback_step(P, opp, "main")
            if len(P.hand) == n:
                return

    def resonate(s, P, opp, c):
        """Leyline of Resonance: a copy of a spell that targets only one creature of ours, for each Leyline."""
        n = sum(1 for b in P.board if b["card"]["face"] == RESONANCE and not s.phased(P, b))
        for _ in range(n if c["inst_sorc"] and s.pump_on is not None else 0):
            s.tell(P, "copies", c["face"], f"({RESONANCE})", kind="trigger")
            s.run_atoms(P, opp, E.AUTO.get(c["face"], {}).get("spell", ()), None, c)

    # ------------------------------------------------------------------ Dwarves and Equipment
    def do_hone(s, P, opp, a, src, card):
        """A hone counter on each Equipment: +1/+0 each for what wears it."""
        for eq in P.board:
            if "Equipment" in (eq["card"].get("sub") or ()):
                eq["hone"] = eq.get("hone", 0) + 1
                if eq.get("attached") is not None:
                    eq["attached"]["p"] += 1
        s.tell(P, "puts", "a hone counter on each Equipment", kind="trigger")

    def do_thorin(s, P, opp, a, src, card):
        """Attach every Equipment to the best creature, and it deals damage equal to its power to a creature."""
        gear = [b for b in P.board if "Equipment" in (b["card"].get("sub") or ())]
        crs = [b for b in P.board if b["card"]["creature"] and not s.phased(P, b)]
        if not gear or not crs:
            return
        me = max(crs, key=lambda b: (not b["sick"], len(b.get("equips", ())), b["p"]))
        moved = 0
        for eq in gear:
            if eq.get("attached") is not me:
                s.attach(P, eq, me)
                moved += 1
        if moved and me in P.board:
            s.damage_best(opp, me["p"], P, src=dict(card, face=E._face(me)), players=False, flt=F("Creature"))

    # ------------------------------------------------------------------ the rest
    def do_engine_mana(s, P, opp, a, src, card):
        """Guiding Hydra: a counter off it, one on each other creature."""
        mine = [b for b in P.board if b["card"]["creature"] and b is not src and not s.phased(P, b)]
        if src is None or src not in P.board or (src.get("counters") or {}).get("P1P1", 0) < 1 or len(mine) < 2:
            return
        src["counters"]["P1P1"] -= 1
        src["p"], src["t"] = src["p"] - 1, src["t"] - 1
        for b in mine:
            s.grow(P, b, 1)
        if src["t"] <= 0:
            s.kill(P, src)

    def do_machinations(s, P, opp, a, src, card):
        """Jace's Machinations: the Jace token's ability right away, at instant speed."""
        s.jace_step(P, opp)

    def do_command_copy(s, P, opp, a, src, card):
        w = s.command_pick(P)
        if w is not None:
            c = dict(w["card"])
            s.tell(P, "creates", "a token copy of", c["face"], kind="token")
            s.enter(P, c, opp, token=True)

    def command_pick(s, P):
        pool = [b for b in P.board if "Elemental" in (b["card"].get("sub") or ()) and "_orig" not in b["card"]]
        return max(pool, key=lambda b: E.threat_value(b["card"]), default=None)

    def worth_command_copy(s, P, opp, a):
        w = s.command_pick(P)
        return E.threat_value(w["card"]) if w is not None else 0.0

    def do_command_sweep(s, P, opp, a, src, card):
        for b in list(opp.board):
            if b["card"]["creature"] and b["t"] <= a[1] and not s.shielded(opp, b, card, "damage"):
                s.kill(opp, b)

    def worth_command_sweep(s, P, opp, a):
        return sum(s.body_worth(b) for b in opp.board if b["card"]["creature"] and b["t"] <= a[1])

    def wreck(s, D, A, declared):
        """Settle the Wreckage: exile every attacker, when the attack is worth the card."""
        if not declared:
            return
        k = next((x for x in D.hand if x["face"] == SETTLE), None)
        r = E.castable(D, k, D.untapped, opp_turn=True) if k is not None else None
        dmg = sum(a["p"] for a in declared)
        if not r or sum(s.body_worth(a) for a in declared) < 5 and dmg < D.life:
            return
        s.pay_mana(D, r)
        D.hand = [x for x in D.hand if x is not k]
        s.tell(D, "casts", SETTLE, kind="cast")
        s.on_cast(D, k, A)
        if s.fight(D, k, False, 9.0) is None:
            n = 0
            for b in [b for b in declared if b in A.board]:
                s.kill(A, b, exiled=True)
                n += 1
            for _ in range(n):
                s.put_land(A, D, F("Land.Basic"))
        s.bury(D, k)

    def nursery_save(s, X):
        """Sapling Nursery, exiled for {1}{G}: Treefolk and Forests are indestructible this turn."""
        b = next((b for b in X.board if b["card"]["face"] == NURSERY), None)
        trees = [t for t in X.board if "Treefolk" in (t["card"].get("sub") or ())]
        r = E.can_pay(X.untapped, 1, ["G"], False, X.life, X.floor) if b is not None else None
        if r and len(trees) >= 2:
            s.pay_mana(X, r)
            s.kill(X, b, exiled=True)
            for t in trees:
                t["indes"] = s.turn_id


from . import engine as E  # noqa: E402  (after the class: engine imports this module as it loads)
