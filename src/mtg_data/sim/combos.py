"""
Combos: cards that win or nearly win together, and how a pilot plays them.

Each combo names its pieces (one card from each group), when the cards on the table and the mana make it go,
and what an opponent can do about it. The pieces are cast through Game.cast, so a counterspell stops them like
any other spell; an ability that needs a permanent to survive gives the opponent a window to remove it
(Game.answer_permanent). Around that:

- tutors, card selection and discards know which piece is missing (Combos.piece_bonus);
- a pilot holds a piece that does nothing alone, and waits for the opponent to tap out for as many turns as its
  playstyle has patience, unless it can protect the combo (Combos.combo_step).

Only combos that turn up in real tournament lists are here. Adding one is an entry in COMBOS and a method.
"""

PACT, CONSULT, LASH = "Tainted Pact", "Demonic Consultation", "Thought Lash"
JACE, ORACLE = "Jace, Wielder of Mysteries", "Laboratory Maniac"
DRUID, RECON, WITCH = "Devoted Druid", "Swift Reconfiguration", "Seedcradle Witch"
BALLISTA, FINALE = "Walking Ballista", "Finale of Devastation"
ENGINE, STATION = "Paradox Engine", "Grinding Station"

# key: (method that tries it, the pieces: one card of each group). hold: pieces that do nothing useful alone.
COMBOS = {
    "empty library": dict(go="go_library", need=((JACE,), (CONSULT, PACT, LASH)), hold=(CONSULT, PACT)),
    "endless mana": dict(go="go_druid", need=((DRUID,), (RECON,)), hold=()),
    "witch": dict(go="go_witch", need=((WITCH,),), hold=()),
    "engine": dict(go="go_engine", need=((ENGINE,), (STATION,)), hold=()),
    "grindstone": dict(go="go_grindstone", need=(("Painter's Servant",), ("Grindstone",)), hold=("Grindstone",)),
}
# Cards whose combo code plays more than their Forge script's blocks: what is still not played of each.
CLAIMS = {
    JACE: (),
    CONSULT: ("approx:cast only to empty the library",),
    PACT: (),
    LASH: (),
    DRUID: (),
    WITCH: ("approx:used with Brigid, Doun's Mind only",),
    FINALE: ("api:PumpAll",),
    "Grindstone": ("approx:used with Painter's Servant only",),
    "Painter's Servant": ("static:Continuous",),
    ENGINE: ("approx:it untaps mana and Emry, not every permanent",),
    STATION: ("approx:used with Paradox Engine only",),
    "World War Hulk": ("chapters II and III",),
}
PIECES = {n for c in COMBOS.values() for group in c["need"] for n in group}


class Combos:
    def combos_of(s, P):
        """The combos P's list can assemble."""
        if P.name not in s.combo_memo:
            have = {c["face"] for c in P.lib + P.hand + P.gy + P.exile} | {b["card"]["face"] for b in P.board}
            if P.cmd is not None:
                have.add(P.cmd["face"])
            s.combo_memo[P.name] = [k for k, c in COMBOS.items() if all(set(g) & have for g in c["need"])
                                    and (k != "witch" or P.cmd is not None and P.cmd.get("flip_ramp"))]  # fmt: skip
        return s.combo_memo[P.name]

    def piece_bonus(s, P, c):
        """What a combo piece adds to a card's value now: a lot when it's the last one missing, nothing when that
        slot is already filled."""
        face = c["face"]
        if face not in PIECES:
            return 0.0
        best = 0.0
        ready = {x["face"] for x in P.hand if x is not c} | {b["card"]["face"] for b in P.board}
        for k in s.combos_of(P):
            need = COMBOS[k]["need"]
            mine = [g for g in need if face in g]
            if not mine or set(mine[0]) & ready:
                continue
            missing = sum(1 for g in need if g is not mine[0] and not set(g) & ready)
            best = max(best, 5.0 if missing == 0 else 2.0)
        return best

    def holds_piece(s, P, c):
        """Is c a combo piece the pilot keeps for the combo rather than casting for its own sake?"""
        return c["face"] in PIECES and any(c["face"] in COMBOS[k]["hold"] for k in s.combos_of(P))

    # ---- windows
    def answer_permanent(s, V, P, b, value=12.0):
        """V may respond to an ability with instant-speed removal on b, which P controls. True if b is gone."""
        for k in sorted([c for c in V.hand if c["instant"] and c.get("removal")], key=lambda c: c["mv"]):
            rm = c_removal(k)
            if rm is None or rm["kind"] == "edict" or b not in P.board:
                continue
            if rm.get("flt") is not None and not rm["flt"].match(b["card"], ("opp",) + (("token",) if b["token"] else ()),
                                                                 ctx=lambda e, k=k: s.val(e, V, k)):  # fmt: skip
                continue
            if rm["kind"] in ("damage", "shrink"):
                size = b["t"] if b["card"]["creature"] else (b.get("loyalty") or 0)
                if s.val(rm["n"], V, k) < size:
                    continue
            if rm["kind"] == "destroy" and E.kw_has(b, "indestructible") or not s.can_hit(k, b, P):
                continue
            r = E.castable(V, k, V.untapped, opp_turn=True)
            if not r:
                continue
            s.pay_response(V, k, r, {})
            s.tell(V, "responds with", k["face"], "on", b["card"]["face"], kind="respond")
            s.on_cast(V, k, P)
            if s.fight(V, k, False, value, target=b) is not None:
                s.bury(V, k)
                continue
            if k["creature"]:
                s.bury(V, k)  # an evoked creature
            else:
                s.bury(V, k)
            s.locked.pop(id(k), None)
            s.kill(P, b, bounce=rm["kind"] == "bounce", exiled=rm["kind"] == "exile",
                   tuck=rm.get("pos", 0) if rm["kind"] == "tuck" else None)  # fmt: skip
            V.stats["removal_used"] += 1
            if b not in P.board:
                return True
        return False

    def cast_piece(s, P, opp, c):
        """Cast c as part of a combo: the opponent knows what it is. True if it resolved."""
        n = P.stats["pieces_stopped"]
        if any(x is c for x in P.gy):
            r, emry = E.castable(P, c, P.untapped), s.caster(P)
            if not r or emry is None:
                return False
            s.play_from_gy(P, opp, c, r[0], r[1], emry)
            return s.on_board(P, c["face"]) is not None
        s.stakes = 12.0
        P.untapped, ok = s.cast(P, c, P.untapped, opp, from_cmd=(c is P.cmd))
        s.stakes = 0.0
        if not ok:
            return False
        if s.stopped is c:
            P.stats["pieces_stopped"] = n + 1
            return False
        return True

    def on_board(s, P, *faces):
        return next((b for b in P.board if b["card"]["face"] in faces and not s.phased(P, b)), None)

    def in_hand(s, P, *faces):
        return next((c for c in P.hand if c["face"] in faces), None)

    def reach(s, P, *faces):
        """A piece P could cast: from hand, or an artifact in the graveyard with Emry ready."""
        c = s.in_hand(P, *faces)
        if c is None and s.caster(P) is not None:
            c = next((x for x in P.gy if x["face"] in faces and E.is_artifact(x)), None)
        return c

    def caster(s, P):
        """Emry, untapped and here since last turn."""
        return next((b for b in P.board if E.AUTO.get(b["card"]["face"], {}).get("gy_cast") and not b["sick"]
                     and not b.get("tapped") and not s.phased(P, b)), None)  # fmt: skip

    def pay_all(s, P, cards, extra=(0, ())):
        """Can P pay for these cards and extra mana this turn? The mana left, or None."""
        left = list(P.untapped)
        for c in cards:
            r = E.castable(P, c, left, from_cmd=(c is P.cmd))
            if not r or r[2] != "normal":
                return None
            left = E.spend(left, r[0])
        if extra[0] or extra[1]:
            r = E.can_pay(left, extra[0], list(extra[1]), False, P.life, P.floor)
            if not r:
                return None
            left = E.spend(left, r[0])
        return left

    def coast_clear(s, P, opp, card, left):
        """Go now? Yes when the opponent likely can't stop it, when P can fight back, when waiting costs more
        than it buys, or when P's patience has run out."""
        if s.counter_odds(P, opp, card, left) < E.strategy.COUNTER_ODDS:
            return True
        shield = [k for k in P.hand if "counter" in k["roles"] and k is not card
                  and (E.castable(P, k, left) or k.get("free_island"))]  # fmt: skip
        if shield or P.silence_used == s.turn_id:
            return True
        if E.strategy.clock_turns(s, opp) <= 3 or P.life <= 8:
            return True
        waited = sum(1 for t in P.combo_waits if t < P.turn)
        if waited >= max(2, s.styles[P.name].patience):
            return True
        P.combo_waits.add(P.turn)
        return False

    def combo_step(s, P, opp):
        """Main phase: put a combo together if it's all there. True if something was cast."""
        did = False
        for k in s.combos_of(P):
            did = getattr(s, COMBOS[k]["go"])(P, opp) or did
        return did

    def win(s, P, opp, *how):
        """P wins the game outright."""
        s.tell(P, *how, kind="combo")
        P.stats["combo_wins"] += 1
        s.m[f"{P.name}_combo"] = P.turn
        s.expect(opp, -opp.life)
        opp.life = 0

    # ---- the combos
    def go_library(s, P, opp):
        """Jace, Wielder of Mysteries wins if you'd draw from an empty library; the other half empties it."""
        jace, jc = s.on_board(P, JACE), s.in_hand(P, JACE)
        lash = s.on_board(P, LASH)
        if jace is None and jc is None:
            return False
        if jace is not None and jace.get("walked") == s.turn_id:
            return False
        names = [c["face"] for c in P.lib if c is not jc]
        empties = [c for c in P.hand if c["face"] == CONSULT or c["face"] == PACT and len(names) == len(set(names))]
        spell = min(empties, key=lambda c: c["mv"], default=None)
        if lash is None and spell is None:
            return False
        todo = ([jc] if jace is None else []) + ([spell] if lash is None else [])
        left = s.pay_all(P, todo)
        if left is None or todo and not s.coast_clear(P, opp, todo[0], left):
            return False
        if jace is None:
            if not s.cast_piece(P, opp, jc):
                return True
            jace = s.on_board(P, JACE)
            if jace is None:
                return True
        if s.answer_permanent(opp, P, jace):  # in response to the +1, before the library is gone
            return True
        if lash is None:
            if not s.cast_piece(P, opp, spell):
                return True
            s.tell(P, "exiles", "the whole library", kind="look")
        P.exile += P.lib
        P.lib = []
        jace["walked"] = s.turn_id
        s.win(P, opp, "draws from an empty library with", JACE + ":", s.name_of(P), s.v(P, "wins"), "the game")
        return True

    def go_druid(s, P, opp):
        """Devoted Druid that isn't a creature untaps itself for ever: endless green mana, and something to spend it
        on."""
        druid, dc = s.on_board(P, DRUID), s.in_hand(P, DRUID)
        recon = s.in_hand(P, RECON)
        done = druid is not None and not druid["card"]["creature"]
        if not done and (recon is None or druid is None and dc is None):
            return False
        outlet = s.mana_outlet(P)
        if outlet is None:
            return False
        if not done:
            todo = ([dc] if druid is None else []) + [recon]
            left = s.pay_all(P, todo)
            if left is None or not s.coast_clear(P, opp, recon, left):
                return False
            if druid is None:
                if not s.cast_piece(P, opp, dc):
                    return True
                druid = s.on_board(P, DRUID)
                if druid is None:
                    return True
            s.recon_on = druid
            ok = s.cast_piece(P, opp, recon)
            s.recon_on = None
            if not ok or druid not in P.board or druid["card"]["creature"]:
                return True
        if druid.get("tapped") and not done:
            return True
        if s.answer_permanent(opp, P, druid):
            return True
        s.tell(P, "makes", "as much green mana as it wants with", DRUID, kind="combo")
        P.untapped = P.untapped + ["G~"] * 30
        s.spend_endless(P, opp, outlet)
        return True

    def mana_outlet(s, P):
        """What endless green mana is for: a card in hand that ends the game with it, or None."""
        return s.in_hand(P, BALLISTA, FINALE, "Green Sun's Zenith", "Chord of Calling", "Nature's Rhythm") or (
            WITCH if s.on_board(P, WITCH) is not None else None)  # fmt: skip

    def spend_endless(s, P, opp, outlet):
        """Finish with endless green mana and a card for it."""
        if outlet == WITCH:  # her {G}{W}: only as often as P has other white mana
            return s.go_witch(P, opp)
        face = outlet["face"]
        r = E.castable(P, outlet, P.untapped)
        if not r:
            return False
        if face in (FINALE, "Green Sun's Zenith", "Chord of Calling", "Nature's Rhythm"):
            ballista = next((c for c in P.lib + (P.gy if face == FINALE else []) if c["face"] == BALLISTA), None)
            bodies = [b for b in P.board if b["card"]["creature"]]
            if not s.cast_piece_quiet(P, opp, outlet):
                return False
            if face == FINALE and (ballista is not None or bodies):
                blockers = [b for b in opp.board if b["card"]["creature"] and not b.get("tapped")]
                if len(bodies) + 1 > len(blockers):
                    s.win(P, opp, "casts", FINALE, "for a huge X: every creature has haste and wins the game")
            pool = [
                c
                for c in P.lib
                if c["creature"] and not c.get("x_creature") and (face != "Green Sun's Zenith" or "G" in c["colors"])
            ]
            w = next((c for c in pool if c["face"] == WITCH), None) or max(pool, key=E.threat_value, default=None)
            if w is not None and s.search_library(P, w) is not None:
                s.tell(P, "searches for", w["face"] + ", putting it onto the battlefield", kind="tutor")
                s.enter(P, w, opp)
            return True
        if not s.cast_piece_quiet(P, opp, outlet):
            return False
        s.win(P, opp, "shoots", s.obj(opp), "with", BALLISTA, "for as much as it takes")
        return True

    def cast_piece_quiet(s, P, opp, c):
        """Cast c with endless mana, without its normal resolution. True if it wasn't countered."""
        r = E.castable(P, c, P.untapped)
        if not r:
            return False
        s.pay_mana(P, r)
        P.hand = [x for x in P.hand if x is not c]
        s.tell(P, "casts", c["face"], "with X as large as it likes", kind="cast")
        s.on_cast(P, c, opp)
        k = s.fight(P, c, False, 12.0)
        s.bury(P, c)
        return k is None

    def go_witch(s, P, opp):
        """Seedcradle Witch untaps Brigid, Doun's Mind, who makes a mana for each other creature: with five others
        that is endless mana and a +3/+3 each time round."""
        witch = s.on_board(P, WITCH)
        brigid = next((b for b in P.board if b["cmd"] and b.get("ramp_by") == "others"), None)
        if witch is None or brigid is None or brigid["sick"] or brigid.get("tapped"):
            return False
        n = sum(1 for x in P.board if x["card"]["creature"] and x is not brigid)
        if n < 5 or not E.can_pay(P.untapped, 2, ["G", "W"], False, P.life, P.floor):
            return False
        ready = [
            b for b in P.board if b["card"]["creature"] and not b["sick"] and not b.get("tapped") and not b.get("ramp")
        ]
        blockers = [b for b in opp.board if b["card"]["creature"] and not b.get("tapped") and not s.phased(opp, b)]
        if s.answer_permanent(opp, P, brigid) or s.answer_permanent(opp, P, witch):
            return True
        if len(ready) + 1 > len(blockers) or s.in_hand(P, BALLISTA, FINALE) is not None:
            s.win(P, opp, "untaps Brigid with", WITCH, "until every attacker is lethal")
        return True

    def go_grindstone(s, P, opp):
        """Painter's Servant makes every card one colour, so Grindstone mills the whole library: they lose on
        their next draw."""
        painter, pc = s.on_board(P, "Painter's Servant"), s.reach(P, "Painter's Servant")
        stone, sc = s.on_board(P, "Grindstone"), s.reach(P, "Grindstone")
        if painter is None and pc is None or stone is None and sc is None or not opp.lib:
            return False
        if painter is None and stone is None and not any(x is pc or x is sc for x in P.hand):
            return False  # both in the graveyard: Emry fetches one a turn
        todo = ([sc] if stone is None else []) + ([pc] if painter is None else [])
        left = s.pay_all(P, todo, (3, ()))
        if left is None:  # both down now, the {3} next turn: worth casting early, they only cost three
            left = s.pay_all(P, todo) if todo else None
            if left is None:
                return False
        if todo and not s.coast_clear(P, opp, todo[0], left):
            return False
        for c in todo:
            if not s.cast_piece(P, opp, c):
                return True
        painter, stone = s.on_board(P, "Painter's Servant"), s.on_board(P, "Grindstone")
        if painter is None or stone is None or stone.get("tapped") or E.activation_blocked(P, stone):
            return True
        r = E.can_pay(P.untapped, 3, [], False, P.life, P.floor)
        if not r:
            return True
        s.pay_mana(P, r)
        stone["tapped"] = True
        if s.answer_permanent(opp, P, painter):
            return True
        if any(c["face"].startswith("Emrakul, the Aeons Torn") for c in opp.lib):
            s.tell(opp, "shuffles", "the graveyard back into the library (Emrakul)", kind="trigger")
            return True
        s.tell(P, "mills", "the whole library with Grindstone", kind="combo")
        opp.gy += opp.lib
        opp.lib = []
        return True

    # ---- the pieces on their own
    def pact(s, P, opp):
        """Tainted Pact as a tutor: exile from the top until a card worth taking, or a second card of a name."""
        seen, gone = set(), 0
        while P.lib:
            c = P.lib.pop(0)
            if c["face"] in seen:
                P.exile.append(c)
                s.tell(P, "exiles two cards named", c["face"] + ": the Pact ends", kind="tutor")
                return
            seen.add(c["face"])
            v = E.card_value(P, c, opp)
            if v >= 8 or gone >= 6 and v >= 6.5 or gone >= 15 and v >= 5 or not P.lib:
                P.hand.append(c)
                s.tell(P, "exiles", gone, "cards and takes", c["face"], kind="tutor")
                return
            P.exile.append(c)
            gone += 1

    def lash_upkeep(s, P):
        """Thought Lash's cumulative upkeep: a card from the top for each age counter."""
        for b in [b for b in P.board if b["card"]["face"] == LASH]:
            b["age"] = b.get("age", 0) + 1
            gone, P.lib = P.lib[: b["age"]], P.lib[b["age"] :]
            P.exile += gone

    def lash(s, D, dmg):
        """Thought Lash: exile the top card to prevent 1 damage. Used when the damage would hurt; the library is
        only spent past Jace when it has to be."""
        if not dmg or not D.lib or s.on_board(D, LASH) is None:
            return dmg
        if D.life - dmg > 8:
            return dmg
        n = min(dmg, len(D.lib) - 1)
        D.exile += D.lib[:n]
        D.lib = D.lib[n:]
        if n:
            s.tell(D, "exiles", n, "cards to Thought Lash, preventing", n, "damage", kind="life")
        return dmg - n

    def free_creature(s, P, opp, c):
        """World War Hulk, chapter I: the next red or green creature spell this turn is free."""
        pool = [x for x in P.hand if x["creature"]] + ([P.cmd] if P.cmd is not None and P.cmd_zone else [])
        pool = [x for x in pool if x["creature"] and set(x["colors"]) & {"R", "G"} and not E.locked_out(P, x, x is P.cmd)
                and (x is not P.cmd or E.can_pay(P.untapped, P.tax * P.cmd_casts, [], False))]  # fmt: skip
        w = max(pool, key=lambda x: E.threat_value(x, x is P.cmd), default=None)
        if w is None:
            return
        cmd = w is P.cmd
        s.tell(P, "casts", w["face"], "for free with", c["face"], kind="cast")
        if cmd:
            P.cmd_zone = False
            P.cmd_casts += 1
        else:
            P.hand = [x for x in P.hand if x is not w]
        s.on_cast(P, w, opp)
        if s.fight(P, w, cmd, E.threat_value(w, cmd)) is not None:
            if cmd:
                P.cmd_zone = True
            else:
                s.bury(P, w)
            return
        s.enter(P, w, opp, cmd=cmd)

    def engine_untap(s, P):
        """Paradox Engine: P cast a spell, so its nonland permanents untap: mana rocks and creatures again."""
        n = len(P.lands)
        lands = [x for x in P.untapped if not x.endswith(("*", "~"))][:n]
        extra = [x for x in P.untapped if x.endswith(("*", "~"))]
        for b in P.board:
            b.pop("tapped", None)
        rocks = [c for c, r in P.rocks if r <= P.turn] + [x for b in P.dorks() for x in P.dork_mana(b)]
        have = max(0, len(lands) + 0)
        P.untapped = (lands if have <= n else lands[:n]) + [x for x in rocks if lands.count(x) == 0 or have < n] + extra

    def their_colour(s, P, host):
        """The colour to choose for protection: the one P's opponent has most of, in creatures then in spells."""
        opp = s.other(P)
        n = {c: sum(2 for b in opp.board if b["card"]["creature"] and c in b["card"]["colors"])
             + sum(1 for x in opp.lib if "removal" in x["roles"] and c in x["colors"]) for c in "WUBRG"}  # fmt: skip
        return max("WUBRG", key=lambda c: n[c])

    def go_engine(s, P, opp):
        """Paradox Engine and Grinding Station with Emry: each artifact cast from the graveyard untaps her, and
        feeds the Station three cards of their library."""
        eng, ec = s.on_board(P, ENGINE), s.in_hand(P, ENGINE)
        st, sc = s.on_board(P, STATION), s.in_hand(P, STATION)
        if eng is None and ec is None or st is None and sc is None or not opp.lib:
            return False
        emry = next((b for b in P.board if E.AUTO.get(b["card"]["face"], {}).get("gy_cast") and not b["sick"]), None)
        free = [
            c for c in P.gy + P.hand if E.is_artifact(c) and c["mv"] == 0 and not c.get("no_cost") and not c["land"]
        ]
        if emry is None or emry.get("tapped") or not free:
            return False
        todo = ([sc] if st is None else []) + ([ec] if eng is None else [])
        left = s.pay_all(P, todo)
        if left is None or todo and not s.coast_clear(P, opp, todo[-1], left):
            return False
        for c in todo:
            if not s.cast_piece(P, opp, c):
                return True
        if s.answer_permanent(opp, P, emry):
            return True
        s.win(
            P,
            opp,
            "loops",
            free[0]["face"],
            "with Emry and Paradox Engine, milling the whole library with Grinding Station",
        )
        return True


def c_removal(k):
    return E.SPECIAL.get(k["face"], {}).get("removal") or k.get("removal")


from . import engine as E  # noqa: E402  (after the class: engine imports this module as it loads)
