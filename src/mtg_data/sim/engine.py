"""
The game engine behind deck-sim: card tagging from MTGJSON oracle text, and a
two-player game with a response window, removal, sweepers and simple combat.

Built 2026-12-18 for a Duel Commander list and generalised the same day to any
two-player constructed format through a rules profile (formats.py). Every
behaviour here is a heuristic. The numbers it produces compare one list or
policy against another; they do not predict match results.
"""

import collections
import itertools
import random
import re
import statistics
import types

DB = {}  # card name -> MTGJSON atomic faces; set with set_db()


def set_db(db):
    DB.clear()
    DB.update(db)


BASIC = {"Plains": "W", "Island": "U", "Swamp": "B", "Mountain": "R", "Forest": "G"}
WORDN = {"a": 1, "an": 1, "one": 1, "two": 2, "three": 3, "four": 4, "five": 5, "six": 6, "seven": 7, "ten": 10}


# ------------------------------------------------------------------ payment
def assign(pips, cols):
    if not pips:
        return True
    p = pips[0]
    opts = set(p.split("/")) - {"P"}
    for i, c in enumerate(cols):
        if opts & set(c) and assign(pips[1:], cols[:i] + cols[i + 1 :]):
            return True
    return False


def src_cols(s, inst_sorc):
    if s == "H":
        return "UBR" if inst_sorc else "C"
    return s


def can_pay(sources, generic, pips, inst_sorc, life=20, life_floor=5):
    phy = [p for p in pips if p.endswith("/P")]
    hard = [p for p in pips if not p.endswith("/P")]
    n = len(sources)
    for nlife in range(0, len(phy) + 1):
        if nlife and life <= life_floor:
            break
        use = hard + [p.split("/")[0] for p in phy[nlife:]]
        tot = generic + len(use)
        if tot > n:
            continue
        best = None
        for combo in itertools.combinations(range(n), tot):
            if assign(use, [src_cols(sources[i], inst_sorc) for i in combo]):
                rest = "".join(sources[i] for i in range(n) if i not in combo)
                sc = len(set(rest) - {"C"})
                if best is None or sc > best[0]:
                    best = (sc, combo)
                if sc >= 3:
                    break
        if best:
            return best[1], nlife * 2
    return None


def spend(sources, combo):
    return [s for i, s in enumerate(sources) if i not in combo]


def parse_cost(mc):
    g, pips = 0, []
    for s in re.findall(r"\{([^}]+)\}", mc or ""):
        if s.isdigit():
            g += int(s)
        elif s in ("X", "Y"):
            pass
        else:
            pips.append(s)
    return g, pips


# ------------------------------------------------------------------ card model
def clean(text):  # drop reminder text
    return re.sub(r"\([^)]*\)", "", text or "")


def land_info(f, ident):
    t = clean(f.get("text", ""))
    cols = set()
    for sub in f.get("subtypes", []):
        if sub in BASIC:
            cols.add(BASIC[sub])
    restricted_any = False
    for clause in re.findall(r"Add ([^.]*)", t):
        if "any color" in clause or "any type" in clause:
            if "Spend this mana only" in t:
                restricted_any = True
            else:
                cols |= set(ident)
        cols |= set(re.findall(r"\{([WUBRGC])\}", clause))
    info = dict(
        c="".join(sorted(cols)) or "C", t=tuple(s for s in f.get("subtypes", []) if s in BASIC), e="untapped", n=1
    )
    if restricted_any:
        info["c"] = "H" if set(ident) <= set("UBR") else "".join(sorted(set(ident)))
    m = re.search(r"Search your library for an? ([^.]*?) card[^.]*put it onto the battlefield( tapped)?", t)
    if m:
        words = m.group(1)
        info["fetch"] = tuple(b for b in BASIC if b in words) if "basic" not in words else tuple(BASIC)
        info["basic_only"] = "basic" in words
        info["fetch_tapped"] = bool(m.group(2))
        return info
    if re.search(r"Add \{\w\}\{\w\}", t) and "return a land you control" in t:
        info["n"] = 2
        info["bounce"] = True
    if "you may pay 2 life" in t:
        info["e"] = "shock"
    elif "you may pay 3 life" in t:
        info["e"] = "pay3"
    elif "two or fewer other lands" in t:
        info["e"] = "fast"
    elif "two or more other lands" in t:
        info["e"] = "slow"
    elif "three or more other Islands" in t:
        info["e"] = "sanctuary"
    elif "first, second, or third turn of the game" in t:
        info["e"] = "early3"
    else:
        m = re.search(r"enters tapped unless you control an? (\w+)(?: or an? (\w+))?", t)
        if m:
            info["e"] = "check"
            info["need"] = tuple(x for x in m.groups() if x)
        elif "enters tapped" in t:
            info["e"] = "tapped"
    return info


def build_card(name, ident):
    faces = DB[name]
    f = faces[0]
    land_faces = [x for x in faces if "Land" in x["types"]]
    c = dict(
        name=name,
        face=f.get("faceName", f["name"]),
        types=tuple(f["types"]),
        sup=tuple(f.get("supertypes", [])),
        sub=tuple(f.get("subtypes", [])),
        mv=int(f.get("manaValue") or 0),
        colors=tuple(f.get("colors", [])),
        kw=set(f.get("keywords") or []),
        land=None,
        mdfc=None,
        roles=set(),
        instant=False,
        inst_sorc=False,
        creature=False,
        pw=False,
        legendary=False,
        p=None,
        tough=None,
        g=0,
        pips=[],
        text="",
    )
    if "Land" in f["types"]:
        c["land"] = [land_info(x, ident) for x in land_faces]  # pathways have two options
        return c
    if land_faces and f.get("layout") == "modal_dfc":
        c["mdfc"] = land_info(land_faces[0], ident)
    t = clean(f.get("text", ""))
    c["text"] = t
    c["g"], c["pips"] = parse_cost(f.get("manaCost", ""))
    c["instant"] = "Instant" in f["types"] or "Flash" in c["kw"]
    c["inst_sorc"] = "Instant" in f["types"] or "Sorcery" in f["types"]
    c["creature"] = "Creature" in f["types"]
    c["pw"] = "Planeswalker" in f["types"]
    c["legendary"] = "Legendary" in c["sup"]

    def num(x):
        try:
            return int(x)
        except (TypeError, ValueError):
            return None

    c["p"] = num(f.get("power"))
    c["tough"] = num(f.get("toughness"))
    c["star"] = f.get("power") == "*" or f.get("toughness") in ("*", "1+*")
    # alternative costs
    m = re.search(r"Evoke\s*—\s*Exile an? (\w+) card from your hand", f.get("text", ""))
    if m:
        c["pitch"] = m.group(1)[0].upper() if m.group(1) != "blue" else "U"
        c["pitch_sorcery_speed"] = not c["instant"]
    m = re.search(r"Impending (\d+)\s*\u2014\s*((?:\{[^}]+\})+)", f.get("text", ""))
    if m:
        c["impending"] = (int(m.group(1)), parse_cost(m.group(2)))
    m = re.search(r"Evoke (\{[^—\n(]+\})", f.get("text", ""))
    if m:
        c["evoke"] = parse_cost(m.group(1))
    m = re.search(r"If it's not your turn, you may exile an? (\w+) card from your hand rather than pay", t)
    if m:
        c["pitch"] = {"blue": "U", "black": "B", "red": "R", "white": "W", "green": "G"}.get(m.group(1))
        c["pitch_opp_turn"] = True
    m = re.search(r"exile an? (\w+) card from your hand rather than pay", t)
    if m and "pitch" not in c:
        c["pitch"] = {"blue": "U", "black": "B", "red": "R", "white": "W", "green": "G"}.get(m.group(1))
    if "If you control a Swamp, you may pay 4 life rather than pay" in t:
        c["free_swamp"] = True
    for col in ("blue", "black", "red", "white", "green"):
        if c.get("pitch") == col:
            c["pitch"] = col[0].upper() if col != "blue" else "U"
    # counterspells
    if "This spell can't be countered" in t:
        c["uncounterable"] = True
    # 2.7.1: statics on a permanent (Hexing Squelcher). Instants that say this are protection, parsed below.
    if not c["instant"] and "Spells you control can't be countered" in t:
        c["unc_static"] = True
    m = re.search(r"(?:^|\n)Ward\u2014Pay (\d+) life", t)
    if m:
        c["ward_life"] = int(m.group(1))
    m = re.search(r"Other creatures you control have \"Ward\u2014Pay (\d+) life", t)
    if m:
        c["grant_ward_life"] = int(m.group(1))
    m = re.search(r"[Cc]ounter target ([^.]*?)spell([^.]*)\.", t)
    if m:
        pre, post = m.group(1).lower(), m.group(2).lower()
        k = dict()
        if "colorless" in pre:
            k["colorless"] = True
        if "instant" in pre.split() and "sorcery spell" in post:  # "instant spell, sorcery spell, or ..."
            k["types"] = ("Instant", "Sorcery")
        if "that targets a permanent you control" in post or "that targets you or a" in post:
            k["targets_mine"] = True
        if "noncreature" in pre:
            k["noncreature"] = True
        elif "creature" in pre or "artifact" in pre or "planeswalker" in pre:
            k["types"] = tuple(x.title() for x in ("artifact", "creature", "planeswalker", "enchantment") if x in pre)
        if "instant or sorcery" in pre:
            k["types"] = ("Instant", "Sorcery")
        if "legendary" in pre:
            k["legendary"] = True
        mm = re.search(r"mana value (\d+)", post)
        if mm and "less than" not in post:
            k["mv"] = int(mm.group(1))
        if "number of cards in its controller" in post:
            k["drown"] = True
        mm = re.search(r"unless its controller pays \{(\d+)\}", post)
        if mm:
            k["soft"] = int(mm.group(1))
        if "if it's blue" in post or "blue" in pre.split():
            k["color"] = "U"
        if "red" in pre.split():
            k["color"] = "R"
        if "power or toughness 2 or less" in post:
            k["small"] = 2
        if "if it's red" in post:
            k["color"] = "R"
        if "wasn't cast from its owner's hand" in post:
            k["not_from_hand"] = True
        c["counter"] = k
        c["roles"].add("counter")
    if "choose up to one target creature spell or planeswalker spell" in t:
        c["counter"] = dict(types=("Creature", "Planeswalker"))
        c["roles"].add("counter")
    if (
        re.search(
            r"[Cc]ounter (?:up to one )?target (?:activated or triggered|activated ability, triggered) ability", t
        )
        or "triggered ability, or legendary spell" in t
    ):
        c["trigger_counter"] = True
    # removal of an opposing creature / permanent
    rm = None
    if re.search(r"Destroy all creatures|All creatures get -|damage to each creature", t):
        c["roles"].add("sweeper")
    m = re.search(
        r"[Dd]estroy target (nonblack )?(creature or planeswalker|artifact or creature|nonland permanent|permanent|creature)( if it has mana value (\d+) or less| with mana value (\d+) or less)?",
        t,
    )
    if m:
        rm = dict(kind="destroy", nonblack=bool(m.group(1)), mvmax=int(m.group(4) or m.group(5) or 99))
        if "if it's blue" in t[m.start() : m.start() + 120]:
            rm["color"] = "U"
        if "if it's red" in t[m.start() : m.start() + 120]:
            rm["color"] = "R"
    m = re.search(
        r"[Ee]xile (?:up to one )?(?:other )?target (creature|nonland permanent|permanent|artifact or creature)", t
    )
    if m and not rm and "return that card to the battlefield" not in t and "return it to the battlefield" not in t:
        rm = dict(kind="exile")
    m = re.search(
        r"deals (\d+) damage (?:divided as you choose among any number of target creatures|to any target|to target creature)",
        t,
    )
    if m and not rm:
        rm = dict(kind="damage", n=int(m.group(1)))
    m = re.search(r"[Tt]arget creature (?:an opponent controls )?gets -(\d+)/-(\d+)", t)
    if m and not rm:
        rm = dict(kind="shrink", n=int(m.group(2)))
    if re.search(r"sacrifices? an? (?:nontoken )?creature", t) and not rm and ("opponent" in t or "Target player" in t):
        rm = dict(kind="edict")
    m = re.search(
        r"[Rr]eturn (?:up to one )?(?:other )?target (?:spell or )?(nonland permanent|creature|artifact, creature, enchantment, or planeswalker)[^.]*owner's hand",
        t,
    )
    if m and not rm:
        rm = dict(kind="bounce")
    if rm:
        c["removal"] = rm
        c["roles"].add("removal")
    # protection a player casts in response (2.7.0)
    if c["instant"]:
        pr = {}
        if "Spells you control can't be countered" in t:
            pr["uncounterable"] = True
        if "hexproof from blue and from black" in t:
            pr["hexfrom"] = ("U", "B")
        if re.search(r"permanents you control (?:also )?gain hexproof(?! from)", t):
            pr["hexproof_all"] = True
        if re.search(r"permanents you control (?:also )?gain (?:hexproof and )?indestructible", t) and "Gift" not in t:
            pr["indestructible_all"] = True
        if re.search(
            r"[Tt]arget creature(?: or artifact)?(?: you control)?[^.]*\. It phases out|[Tt]arget creature phases out",
            t,
        ):
            pr["phase_one"] = True
        if re.search(r"[Tt]arget (?:creature|permanent) you control (?:gets [^.]*? and )?gains? hexproof", t):
            pr["hexproof_one"] = True
        if re.search(
            r"[Tt]arget (?:creature|permanent) you control (?:gets [^.]*? and )?gains? [^.]*indestructible", t
        ):
            pr["indestructible_one"] = True
        if "creatures gain protection from the chosen color" in t:
            pr["pro_color"] = True
            pr["white_only"] = "White creatures you control" in t
        if "Prevent all damage that black and/or red sources would deal to creatures you control" in t:
            pr["prevent_br"] = True
        if "Draw a card if an opponent has cast a blue or black spell this turn" in t:
            pr["draw_if_ub"] = True
        if pr and not c["creature"]:
            c["protect"] = pr
            c["roles"].add("protect")
    # discard
    m_d = re.search(
        r"reveals their hand\. You choose an? (nonland |nonland, noncreature |nonland, nonartifact |noncreature, nonland "
        r"|artifact or creature )?card( from it with mana value 3 or less)?",
        t,
    )
    if m_d:
        c["discard"] = "choose"
        c["roles"].add("discard")
        q = (m_d.group(1) or "").strip()
        if q.startswith("artifact or creature"):
            c["discard_filter"] = "ac"
        elif m_d.group(2):
            c["discard_filter"] = "mv3"
        elif "noncreature" in q:
            c["discard_filter"] = "noncreature"
        elif "nonartifact" in q:
            c["discard_filter"] = "nonartifact"
        if "Exile the chosen cards" in t:
            c["discard_exile"] = True
        if "artifact or creature card from their graveyard" in t:
            c["gy_exile"] = "ac"
    elif "discards two cards at random" in t:
        c["discard"] = "hymn"
        c["roles"].add("discard")
    # draw
    m = re.search(r"(?:^|\n|\. )[Dd]raw (a|one|two|three|four) cards?", t)
    if m and (c["inst_sorc"] or "enters" in t[: max(0, m.start()) + 40]):
        c["draw"] = WORDN[m.group(1)]
        c["roles"].add("draw")
    m = re.search(
        r"[Ll]ook at the top (\w+) cards of your library[^.]*\. Put (one|two|three) of (?:them|those cards) into your hand",
        t,
    )
    if m and m.group(1) in WORDN:
        c["look"] = (WORDN[m.group(1)], WORDN[m.group(2)])
        c["roles"].add("draw")
    if "{T}: Add" in t and not c["creature"] or (c["creature"] and re.search(r"\{T\}: Add", t)):
        cols = set(re.findall(r"\{([WUBRGC])\}", " ".join(re.findall(r"Add ([^.]*)", t))))
        if "any color" in t:
            cols |= set(ident)
        if cols:
            c["ramp"] = "".join(sorted(cols))
            c["roles"].add("ramp")
    if "Enchant land" in t or "Enchant Forest" in t:
        c["ramp"] = "".join(sorted(set(ident)))
        c["roles"].add("ramp")
    if (
        not c["roles"]
        and re.search(r"Search your library for an? [^.]*card[^.]*(?:into your hand|on top of your library)", t)
        and "land card" not in t
    ):
        c["tutor"] = True
        c["roles"].add("draw")
    o = OVR.get(c["face"])
    if o:
        for kk, vv in o.items():
            if kk == "roles":
                c["roles"] |= set(vv)
            else:
                c[kk] = vv
    m = re.search(
        r"This spell costs \{(\d+|X)\} less to cast,? (for each [^.]*|where X is [^.]*|if you control an? [^.]*)", t
    )
    if m:
        c["reduce"] = (m.group(1), m.group(2))
    if "Affinity for artifacts" in c["kw"]:
        c["reduce"] = ("1", "for each artifact you control")
    if "sacrifice it unless it escaped" in t:
        c["sac_unless_escaped"] = True
    if c["face"] == "Collective Brutality":
        c["roles"] = {"discard"}
        c.pop("removal", None)
        c["brutality"] = True
    if c["creature"] or c["pw"] or (not c["roles"] and not c["inst_sorc"]):
        c["roles"].add("threat")
    return c


OVR = {
    "Daze": dict(free_island=True, counter=dict(soft=1), roles={"counter"}),
    "Reprieve": dict(counter={}, roles={"counter"}),
    "Preordain": dict(roles={"draw"}),
    "Brainstorm": dict(draw=None, roles={"draw"}),
    "Flow State": dict(look=None, roles={"draw"}),
    "Change the Equation": dict(counter=dict(mvmax=2, rg6=True), roles={"counter"}),
    "Narset's Reversal": dict(counter=dict(types=("Instant", "Sorcery")), roles={"counter"}),
    "Appetite for Brains": dict(discard="choose", discard_filter="mv4", discard_exile=True, roles={"discard"}),
    "Strategic Betrayal": dict(removal=dict(kind="edict"), gy_exile_all=True, roles={"removal"}),
    "Extinction Event": dict(roles={"sweeper"}),
    "Galvanic Discharge": dict(removal=dict(kind="damage", n=3), roles={"removal"}),
    "March of Otherworldly Light": dict(removal=dict(kind="exile", mvmax=3), roles={"removal"}),
    "Oust": dict(removal=dict(kind="exile"), roles={"removal"}),
    "Unexpectedly Absent": dict(removal=dict(kind="bounce"), roles={"removal"}),
    "Wrath of the Skies": dict(roles={"sweeper"}),
    "Duress": dict(discard="choose", discard_filter="noncreature", roles={"discard"}),
    "Dreams of Steel and Oil": dict(
        discard="choose", discard_filter="ac", discard_exile=True, gy_exile="ac", roles={"discard"}
    ),
    "Inquisition of Kozilek": dict(discard="choose", discard_filter="mv3", roles={"discard"}),
    "Pyroblast": dict(removal=dict(kind="destroy", color="U"), roles={"removal"}),
    "Red Elemental Blast": dict(
        removal=dict(kind="destroy", color="U"), counter=dict(color="U"), roles={"removal", "counter"}
    ),
}


def threat_value(c, cmd=False):
    if c["creature"]:
        p = c["p"] if c["p"] is not None else 2
        t = c["tough"] if c["tough"] is not None else 2
        v = 1 + p + 0.5 * t
        kw = c["kw"]
        v += 1.0 * bool(kw & {"Flying", "Deathtouch", "Hexproof", "Shadow"}) + 0.5 * bool(
            kw & {"Lifelink", "Menace", "Trample"}
        )
        if "Double strike" in kw:
            v += p
    elif c["pw"]:
        v = 2 * c["mv"] + 1
    else:
        v = c["mv"] + 0.5
    if c["roles"] & {"draw", "discard"} and not c["creature"]:
        v = max(v, 3)
    if cmd:
        v += 3
    return v


# ---------------------------------------------------------------- overrides (hand-checked)
SPECIAL = {
    "Uro, Titan of Nature's Wrath": dict(etb_draw=1, etb_life=3, etb_land=True, sac_unless_escaped=True),
    "Aragorn, King of Gondor": dict(monarch=True),
    "Geist of Saint Traft": dict(angel=True),
    "Slimefoot and Squee": dict(etb_token=(1, 1), attack_token=(1, 1)),
    "Cloud, Midgar Mercenary": dict(etb_draw=1),
    "Terra, Magical Adept": dict(etb_draw=1),
    "Atraxa, Grand Unifier": dict(etb_draw=3),
    "Deadpool, Trading Card": dict(upkeep_loss=3),
    "Phelia, Exuberant Shepherd": dict(evasive=True),
    "Quintorius, History Chaser": dict(pw_loyalty=4, pw_draw=1),
    "Kefka, Court Mage": dict(kefka=True),
    "Faerie Mastermind": dict(mastermind=True),
    "Malcolm, Alluring Scoundrel": dict(hit_loot=True),
    "Dark Matter Manipulator": dict(etb_mill=3, gy_power=True),
    "Vivi's Persistence": dict(ping_token=True),
    "Overlord of the Balemurk": dict(balemurk=True),
    "Doctor Doom, Unrivaled": dict(tap_draw=1),
    "The Theorist, Jace Beleren": dict(pw_draw=1, pw_token=(1, 1), pw_loyalty=3),
    "Fable of the Mirror-Breaker": dict(etb_token=(2, 2)),
    "Orcish Bowmasters": dict(etb_token=(1, 1)),
    "Baleful Strix": dict(etb_draw=1),
    "Psychic Frog": dict(hit_draw=1),
    "Norman Osborn": dict(unblockable=True, hit_connive=True, transform_cost=(1, ["U", "B", "R"])),
    "Green Goblin": dict(goblin_formula=True),
    "Detective's Phoenix": dict(bestow=2),
    "Pyrogoyf": dict(goyf="all", etb_ping="power"),
    "Barrowgoyf": dict(goyf="all"),
    "Nethergoyf": dict(goyf="own"),
    "Sheoldred, the Apocalypse": dict(drain_on_draw=2),
    "Brazen Borrower": dict(petty_theft=True),
    "Grief": dict(etb_discard=True),
    "Deceit": dict(etb_discard=True),
    "Tishana's Tidebinder": dict(trigger_counter=True),
    "Tale's End": dict(trigger_counter=True),
    "Arcane Signet": dict(ramp="UBR"),
    "The Soul Stone": dict(ramp="B"),
    "Snapcaster Mage": dict(),
    "Kiora, the Rising Tide": dict(etb_draw=2, etb_discard_self=2),
    "Liliana of the Veil": dict(pw_edict=True),
    "Jace, the Mind Sculptor": dict(pw_draw=1),
    "Kaito, Bane of Nightmares": dict(),
    "Ral Zarek, Guest Lecturer": dict(pw_discard=True),
    "Fury": dict(removal=dict(kind="damage", n=4)),
    "Chaos Defiler": dict(chaos=True),  # enters or dies: destroy a nonland permanent of the opponent's (1v1: our pick)
    "The Wondrous Wasp": dict(wasp=True),  # enters: tap a creature; it loses all abilities while the Wasp stays
    "Subtlety": dict(),
    "Mental Misstep": dict(),
    "Gitaxian Probe": dict(),
}


def spell_value(c, from_cmd=False):
    """What a spell is worth stopping: the same value cast() hands the response window."""
    if "threat" in c["roles"] or from_cmd:
        return threat_value(c, from_cmd)
    return 4 if c["roles"] & {"discard", "removal"} else 2.5


# Turn planner constants (policy "plan"). Heuristics, not measurements: hold_weight is the knob to sweep.
PLAN_TOP = 6  # spells considered each main phase, by priority
PLAN_MAX_CASTS = 3  # most spells in one plan
PLAN_CMD_P = 0.9  # chance an affordable commander gets cast next turn
PLAN_SAC_VALUE = 9.0  # paying Deadpool's {3} sacrifice: its 3-life upkeep drain, counted for 3 turns
PLAN_LIFE = 1.0  # scale on the life the opponent's next attack costs us
PLAN_LETHAL = 60.0  # a plan that lets their next attack kill us
PLAN_BESTOW_VALUE = 4.0
STACK_MAX = (
    8  # objects on one stack before everyone is out of answers anyway  # +2/+2, flying and haste on our best creature
)
FLEX_FACES = ("Siphon Insight", "Sauron's Ransom", "Consult the Star Charts", "Vivi's Persistence")


# ------------------------------------------------------------------ player
class Player:
    def __init__(s, name, cards, commander, ident, rng, life=20, floor=5, tax=2):
        s.name = name
        s.ident = ident
        s.rng = rng
        s.floor = floor
        s.tax = tax
        s.lib = cards[:]
        s.hand = []
        s.gy = []
        s.exile = []
        s.lands = []  # dict(info, ready_turn)
        s.rocks = []  # (colours, ready_turn)
        s.board = []  # creatures/permanents: dict(card, p, t, sick, kw, token, cmd)
        s.cmd = commander
        s.cmd_zone = commander is not None
        s.cmd_casts = 0
        s.life = life
        s.turn = 0
        s.untapped = []
        s.monarch = False
        s.stats = collections.Counter()
        s.turn_draws = 0

    def draw(s, k=1, opp=None):
        before = s.turn_draws
        for _ in range(k):
            if s.lib:
                s.hand.append(s.lib.pop(0))
                s.turn_draws += 1
        if opp is not None and before < 2 <= s.turn_draws:
            for perm in list(opp.board):
                if SPECIAL.get(perm["card"]["face"], {}).get("mastermind"):
                    opp.draw(1, s)  # Faerie Mastermind: their second card each turn
        if opp is not None and k:
            for perm in opp.board:
                d = SPECIAL.get(perm["card"]["face"], {}).get("drain_on_draw")
                if d:
                    s.life -= d * k
                    opp.life += d * k

    def sources(s):
        out = []
        for l in s.lands:
            if l["ready"] <= s.turn:
                if l["info"].get("n", 1) == 2:
                    out += ["U", "B"] if l["info"]["c"] == "BU" else list(l["info"]["c"][:2])
                else:
                    out.append(l["info"]["c"])
        for c, r in s.rocks:
            if r <= s.turn:
                out.append(c)
        return out

    def land_types(s):
        return [t for l in s.lands for t in l["info"]["t"]]


def is_artifact(c):
    return "Artifact" in c.get("types", ())


def discard_ok(c, flt):
    """Can a 'reveals their hand, you choose' spell with restriction flt take card c? Lands never."""
    if c["land"]:
        return False
    if flt == "ac":
        return bool(c["creature"] or is_artifact(c))
    if flt == "mv3":
        return (c.get("mv") or 0) <= 3
    if flt == "mv4":
        return (c.get("mv") or 0) >= 4
    if flt == "noncreature":
        return not c["creature"]
    if flt == "instsorc":
        return "Instant" in c["types"] or "Sorcery" in c["types"]
    if flt == "nonartifact":
        return not is_artifact(c)
    return True


def card_value(P, c, opp=None):
    if c["land"] or c["face"] in LANDISH_ONLY:
        return 9 if needs_land(P) else 1
    if c["mdfc"]:
        return 6 if needs_land(P) else 4
    v = 3 + threat_value(c) * 0.5
    if "counter" in c["roles"] or "removal" in c["roles"]:
        v += 2
    if c["mv"] >= 6:
        v -= 2
    return v


LANDISH_ONLY = set()


def needs_land(P):
    lh = sum(1 for c in P.hand if c["land"])
    return len(P.lands) + lh < min(P.turn + 2, 5)


# ------------------------------------------------------------------ casting checks
def cost_reduction(P, red):
    """Generic mana a 'This spell costs {N} less' clause takes off, for the shapes seen in tournament lists."""
    n, clause = red
    per = 1 if n == "X" else int(n)
    gy = P.gy
    board = [b["card"] for b in P.board]
    if "instant" in clause and "sorcery" in clause and "graveyard" in clause:
        k = sum(1 for x in gy if x["inst_sorc"])
    elif "creature card in your graveyard" in clause:
        k = sum(1 for x in gy if x["creature"])
    elif "artifact you control" in clause:
        k = sum(1 for x in board if "Artifact" in x["types"]) + len(P.rocks)
    elif "creature you control" in clause:
        k = sum(1 for x in board if x["creature"])
    elif "greatest mana value among" in clause:
        sub = re.search(r"among (\w+?)s? you control", clause)
        want = sub.group(1) if sub else ""
        k = max([x["mv"] for x in board if want in x.get("sub", ()) or want in x["types"]] or [0])
        per = 1
    elif clause.startswith("if you control a"):
        want = clause.split()[-1].rstrip("s")
        k = 1 if any(want in x.get("sub", ()) or want in x["types"] for x in board) else 0
    elif "opponent" in clause:
        k = 1
    else:
        k = 0
    return per * k


def cost_of(P, c, from_cmd=False, opp_turn=False, evoke=False):
    g, pips = c["g"], c["pips"]
    if evoke and "evoke" in c:
        g, pips = c["evoke"]
    if from_cmd:
        g += P.tax * P.cmd_casts
    if "Delve" in c["kw"]:
        g = max(0, g - len(P.gy))
    if c.get("reduce"):
        g = max(0, g - cost_reduction(P, c["reduce"]))
    if c["face"] == "Brazen Borrower" and SPECIAL[c["face"]].get("petty_theft") and opp_turn:
        g, pips = 1, ["U"]
    return g, pips


def castable(P, c, srcs, from_cmd=False, opp_turn=False):
    """returns (combo, life, mode) or None"""
    if c.get("free_swamp") and "Swamp" in P.land_types() and P.life - 4 > P.floor:
        return ((), 4, "alt")
    if c.get("free_island") and opp_turn and "Island" in P.land_types():
        return ((), 0, "daze")
    if c.get("pitch") and (opp_turn or not c.get("pitch_opp_turn")):
        if not (c.get("pitch_opp_turn") and not opp_turn) and not (c.get("pitch_sorcery_speed") and opp_turn):
            pitch = [x for x in P.hand if x is not c and not x["land"] and c["pitch"] in x["colors"]]
            if pitch:
                return ((), 0, "pitch")
    if "evoke" in c:
        g, pips = c["evoke"]
        r = can_pay(srcs, g, pips, False, P.life, P.floor)
        if r:
            return (r[0], r[1], "evoke")
    g, pips = cost_of(P, c, from_cmd, opp_turn)
    r = can_pay(srcs, g, pips, c["inst_sorc"], P.life, P.floor)
    if r is None and c.get("impending"):
        ig, ipips = c["impending"][1]
        ri = can_pay(srcs, ig, ipips, False, P.life, P.floor)
        if ri:
            return (ri[0], ri[1], "impending")
    if r:
        return (r[0], r[1], "normal")
    return None


def counter_legal(k, spell, caster, from_cmd, caster_srcs_left):
    c = spell
    if c.get("uncounterable") or static_uncounterable(caster):
        return False
    if k.get("noncreature") and c["creature"]:
        return False
    if "types" in k and not set(k["types"]) & set(c["types"]):
        return False
    if k.get("legendary") and not c["legendary"]:
        return False
    if "mv" in k and c["mv"] != k["mv"]:
        return False
    if "mvmax" in k and not (
        c["mv"] <= k["mvmax"] or (k.get("rg6") and set(c["colors"]) & {"R", "G"} and c["mv"] <= 6)
    ):
        return False
    if k.get("color") and k["color"] not in c["colors"]:
        return False
    if k.get("not_from_hand") and not from_cmd:
        return False
    if k.get("drown") and c["mv"] > len(caster.gy):
        return False
    if k.get("small") and not ((c["p"] is not None and c["p"] <= 2) or (c["tough"] is not None and c["tough"] <= 2)):
        return False
    if "soft" in k and len(caster_srcs_left) >= k["soft"]:
        return False
    if k.get("colorless") and c["colors"]:
        return False
    return True


# ------------------------------------------------------------------ the game
# Text worth killing Deadpool over when Deadpool steals it (Phill, 2026-12-20): engines and evasion that
# keep paying the thief. Anything else and the stolen half can stay; the victim sacrifices or sweeps its own
# creature instead.
POWERFUL_TEXT = {
    "kefka",
    "drain_on_draw",
    "goyf",
    "hit_draw",
    "hit_connive",
    "unblockable",
    "angel",
    "mastermind",
    "tap_draw",
    "monarch",
    "balemurk",
    "attack_token",
}
POWERFUL_KW = {"Double strike", "Shadow"}


def swapped_victim(b):
    """A creature carrying Deadpool's text after a swap (it drains its controller 3 each upkeep)."""
    return b["card"]["face"] == "Deadpool, Trading Card" and "_orig" in b["card"]


def powerful_thief(b):
    """A Deadpool carrying a stolen text box worth spending removal on."""
    c = b["card"]
    if "_orig" not in c or c["face"] == "Deadpool, Trading Card" or c["_orig"]["face"] != "Deadpool, Trading Card":
        return False
    return bool(set(SPECIAL.get(c["face"], {})) & POWERFUL_TEXT) or bool(b["kw"] & POWERFUL_KW)


def static_uncounterable(caster):
    """Does a permanent the caster controls stop their spells being countered (Hexing Squelcher)?"""
    return any(b["card"].get("unc_static") for b in getattr(caster, "board", ()))


def ward_life(V, b):
    """Life a spell or ability targeting board entry b (controlled by V) must pay for ward. 0 if none."""
    n = b["card"].get("ward_life", 0)  # a blanked creature's card dict carries ward_life=0
    for o in getattr(V, "board", ()):
        if o is not b and b["card"]["creature"] and o["card"].get("grant_ward_life"):
            n = max(n, o["card"]["grant_ward_life"])
    return n


def blank(b, src):
    """The Wondrous Wasp: board entry b loses all abilities while src stays on the battlefield."""
    c = b["card"]
    b["blank"] = dict(src=src, card=c, kw=b["kw"], p=b["p"], t=b["t"])
    b["card"] = dict(
        c,
        face=c["face"] + " (no abilities)",
        kw=set(),
        removal=None,
        unc_static=False,
        ward_life=0,
        grant_ward_life=0,
        _orig=c,
    )
    b["kw"] = set()
    if c["p"] is None:  # a characteristic-defining */* without its text is 0/0, kept alive at 0/1
        b["p"], b["t"] = 0, 1


def unblank(b):
    x = b.pop("blank")
    b["card"], b["kw"], b["p"], b["t"] = x["card"], x["kw"], x["p"], x["t"]


class Game:
    """One game. `opp` is None for a goldfish: the other seat never acts."""

    def __init__(
        s,
        us,
        opp,
        profile,
        seed,
        policy="greedy",
        trace=False,
        turns=10,
        adapt=False,
        hold_weight=1.0,
        opp_plan=False,
        plan_life=True,
        stack=True,
    ):
        s.rng = random.Random(seed)
        s.adapt = adapt
        s.hold_weight = hold_weight
        s.plan_life = plan_life
        s.stack_fights = stack
        s.turn_id = 0
        s.unc = {}  # player name -> turn_id their spells can't be countered (Veil of Summer)
        s.prevent_br = {}  # player name -> turn_id damage from black/red sources to their creatures is prevented
        s.locked = {}  # id(removal spell) -> the board entry it targeted when cast
        s.opp_plan = opp_plan
        s.last_hold = {}
        s.expose_mv = 3
        s.seed = seed
        s.trace = trace
        s.log = []
        s.policy = policy
        s.turns = turns
        life, floor, tax = profile["life"], profile.get("life_floor", 5), profile.get("commander_tax", 2)
        s.us = Player(
            "us",
            instantiate(us["cards"], us["ident"]),
            card_for(us["commander"], us["ident"]),
            us["ident"],
            s.rng,
            life,
            floor,
            tax,
        )
        s.goldfish = opp is None
        if opp is None:
            s.op = Player("them", [], None, "", s.rng, life, floor, tax)
            s.opp_list_id = None
        else:
            s.op = Player(
                "them",
                instantiate(opp["cards"], opp["ident"]),
                card_for(opp.get("commander"), opp["ident"]),
                opp["ident"],
                s.rng,
                life,
                floor,
                tax,
            )
            s.opp_list_id = opp.get("id")
        s.on_play = s.rng.random() < 0.5
        s.active = None
        s.m = dict(on_play=s.on_play)

    def say(s, *a):
        if s.trace:
            s.log.append(" ".join(str(x) for x in a))

    # ---- mulligan
    def mulligan(s, P):
        if not P.lib:
            return 0
        base = P.lib[:]
        for n in range(3):
            lib = base[:]
            s.rng.shuffle(lib)
            hand = lib[:7]
            landish = sum(1 for c in hand if c["land"] or c["mdfc"])
            cheap = sum(1 for c in hand if not c["land"] and c["mv"] <= 2)
            if (n == 0 and 2 <= landish <= 5 and cheap >= 1) or (n == 1 and 2 <= landish <= 5) or n == 2:
                break
        keep = hand[:]
        lib = lib[7:]
        for _ in range(n):
            lands = [c for c in keep if c["land"]]
            w = lands[-1] if len(lands) >= 4 else max([c for c in keep if not c["land"]] or keep, key=lambda c: c["mv"])
            keep.remove(w)
            lib.append(w)
        P.hand, P.lib = keep, lib
        return 7 - n

    # ---- lands
    def land_opts(s, P):
        opts = []
        types = P.land_types()
        for c in P.hand:
            if c["land"]:
                for info in c["land"]:
                    if "fetch" in info:
                        for tgt in P.lib:
                            if not tgt["land"]:
                                continue
                            ti = tgt["land"][0]
                            if set(ti["t"]) & set(info["fetch"]) and (
                                not info.get("basic_only") or tgt["face"] in BASIC
                            ):
                                ent = "tapped" if info.get("fetch_tapped") or ti["e"] == "tapped" else "untapped"
                                life = 1 + (2 if ti["e"] == "shock" and ent == "untapped" else 0)
                                opts.append((c, ti, ent, life, tgt))
                        continue
                    if info.get("bounce") and not P.lands:
                        continue
                    e = info["e"]
                    if e == "untapped":
                        opts.append((c, info, "untapped", 0, None))
                    elif e == "tapped":
                        opts.append((c, info, "tapped", 0, None))
                    elif e == "shock":
                        opts += [(c, info, "untapped", 2, None), (c, info, "tapped", 0, None)]
                    elif e == "pay3":
                        opts += [(c, info, "untapped", 3, None), (c, info, "tapped", 0, None)]
                    elif e == "fast":
                        opts.append((c, info, "untapped" if len(P.lands) <= 2 else "tapped", 0, None))
                    elif e == "slow":
                        opts.append((c, info, "untapped" if len(P.lands) >= 2 else "tapped", 0, None))
                    elif e == "early3":
                        opts.append((c, info, "untapped" if P.turn <= 3 else "tapped", 0, None))
                    elif e == "sanctuary":
                        opts.append((c, info, "untapped" if types.count("Island") >= 3 else "tapped", 0, None))
                    elif e == "check":
                        ok = any(n in types for n in info["need"] if n in BASIC)
                        opts.append((c, info, "untapped" if ok else "tapped", 0, None))
            elif c["mdfc"]:
                info = c["mdfc"]
                if info["e"] in ("pay3", "shock"):
                    opts += [(c, info, "untapped", 3 if info["e"] == "pay3" else 2, None), (c, info, "tapped", 0, None)]
                else:
                    opts.append((c, info, "untapped" if info["e"] == "untapped" else "tapped", 0, None))
        return opts

    def play_land(s, P, opp):
        opts = s.land_opts(P)
        if not opts:
            return
        best = None
        have = set("".join(l["info"]["c"] for l in P.lands))
        for o in opts:
            c, info, ent, life, tgt = o
            if life and P.life - life <= P.floor:
                continue
            srcs = P.sources() + ([info["c"]] * info.get("n", 1) if ent == "untapped" else [])
            v = s.plan_value(P, srcs) + s.hold_value(P, srcs)
            newc = len(set(info["c"]) - have - {"C", "H"})
            sc = v + 2 * newc - 0.6 * life + (0.3 if ent == "tapped" else 0) - (2.5 if c["mdfc"] else 0)
            if best is None or sc > best[0]:
                best = (sc, o)
        if best is None:
            return
        c, info, ent, life, tgt = best[1]
        P.hand.remove(c)
        P.life -= life
        if tgt is not None:
            P.gy.append(c)
            P.lib.remove(tgt)
            s.rng.shuffle(P.lib)
            name = tgt["face"]
        else:
            name = c["face"]
        P.lands.append(dict(info=info, ready=P.turn if ent == "untapped" else P.turn + 1, name=name, card=tgt or c))
        s.say(P.name, "plays", name, ent)
        if info.get("bounce"):
            others = [l for l in P.lands[:-1]]
            if others:
                b = min(others, key=lambda l: len(l["info"]["c"]))
                s.pending_bounce = (P, b)

    def hold_value(s, P, srcs):
        # value of keeping interaction up after the planned casts
        left = s.plan_left(P, srcs)
        best = 0
        for k in P.hand:
            if k["instant"] and ("counter" in k["roles"] or "removal" in k["roles"]):
                r = castable(P, k, left, opp_turn=True)
                if r and r[2] == "normal":
                    best = max(best, 2.0)
        return best

    def plan_left(s, P, srcs):
        srcs = srcs[:]
        used = set()
        for c in sorted(s.proactive(P), key=lambda c: -s.priority(P, c)):
            if id(c) in used:
                continue
            r = castable(P, c, srcs, from_cmd=(c is P.cmd))
            if r and r[2] in ("normal", "evoke"):
                srcs = spend(srcs, r[0])
                used.add(id(c))
        return srcs

    def plan_value(s, P, srcs):
        v = 0
        srcs = srcs[:]
        used = set()
        for c in sorted(s.proactive(P), key=lambda c: -s.priority(P, c)):
            if id(c) in used:
                continue
            fc = c is P.cmd
            r = castable(P, c, srcs, from_cmd=fc)
            if r and r[2] in ("normal", "evoke"):
                srcs = spend(srcs, r[0])
                used.add(id(c))
                v += s.priority(P, c) + len(r[0])
        return v

    # ---- turn planner (policy "plan", 2.6.0)
    # Each main phase compares the greedy line with plans that cast fewer spells and keep an instant up.
    # A held card is worth what it can answer on the opponent's next turn, from what a player can see:
    # their commander if they can afford it, and the cards we haven't seen yet, weighted by hand size.
    # Plans other than the greedy line can't score more for their spells than the greedy line does, so
    # they win only by holding something, and hold_weight 0 plays exactly like greedy.

    def planning(s, P):
        return s.policy == "plan" if P is s.us else s.opp_plan

    def mana_only(s, P, k, srcs):
        """The mana k costs on the opponent's turn, paid from srcs, or None. Pitch and free modes need no mana."""
        g, pips = cost_of(P, k, opp_turn=True)
        r = can_pay(srcs, g, pips, k["inst_sorc"], P.life, P.floor)
        return r[0] if r else None

    def kills(s, P, k, x):
        """Would removal k hit creature spell x once it's on the battlefield?"""
        if not x["creature"]:
            return False
        fake = dict(card=x, p=x["p"] or 0, t=x["tough"] or 1, kw=set(x["kw"]), token=False, cmd=False, sick=True)
        return s.removal_target(P, types.SimpleNamespace(board=[fake]), k) is fake

    def threat_model(s, P, opts):
        """EV of holding each card for the opponent's next turn: [(card, ev, chance it gets used)]."""
        O = s.other(P)
        cands = [
            k
            for k in P.hand
            if k["instant"]
            and ("counter" in k["roles"] or "removal" in k["roles"])
            and (castable(P, k, [], opp_turn=True) or (None, None, "normal"))[2] not in ("pitch", "daze", "alt")
        ]
        if not cands:
            return []
        O.turn += 1
        nxt = O.sources()
        O.turn -= 1
        if O.hand:
            nxt = nxt + [O.ident or "C"]  # a land drop
        n = len(nxt)
        unseen = O.lib + O.hand
        live = [x for x in unseen if not x["land"] and x["mv"] <= n]
        draws = len(O.hand) + 1
        cmd_p, cmd_v = 0.0, 0.0
        if O.cmd is not None and O.cmd_zone and O.cmd["mv"] + O.tax * O.cmd_casts <= n:
            cmd_p = PLAN_CMD_P
            cmd_v = spell_value(O.cmd, True)
            if O.cmd["face"] == "Deadpool, Trading Card":  # it takes our best creature's text
                ours = [b["card"] for b in P.board if b["card"]["creature"] and not b["token"]]
                ours += [c for c in opts if c["creature"]]
                cmd_v += max([threat_value(c) for c in ours] or [0])
        out = []
        for k in cands:
            if "counter" in k["roles"]:

                def hits(x, fc=False):
                    left = ["C"] * max(0, n - x["mv"] - (O.tax * O.cmd_casts if fc else 0))
                    return counter_legal(k["counter"], x, O, fc, left) and (fc or spell_value(x) >= 3.5)

                ans = [x for x in live if hits(x)]
                on_cmd = cmd_p and hits(O.cmd, True)
                board_v = 0.0
            else:
                ans = [x for x in live if s.kills(P, k, x) and spell_value(x) >= 3]
                on_cmd = cmd_p and s.kills(P, k, O.cmd)
                t = s.removal_target(P, O, k)
                board_v = threat_value(t["card"], t["cmd"]) if t and threat_value(t["card"], t["cmd"]) >= 3 else 0.0
            f = len(ans) / len(unseen) if unseen else 0.0
            hand_p = 1 - (1 - f) ** draws if f else 0.0
            hand_v = statistics.mean(spell_value(x) for x in ans) if ans else 0.0
            if on_cmd:
                p = cmd_p + (1 - cmd_p) * hand_p
                ev = cmd_p * cmd_v + (1 - cmd_p) * hand_p * hand_v
            else:
                p, ev = hand_p, hand_p * hand_v
            if board_v > ev:
                p, ev = 1.0, board_v
            if ev > 0:
                out.append((k, ev, p))
        return out

    def reserves(s, P):
        """Mana kept back for a play we'd make anyway: [(label, generic, pips, value)]."""
        out = []
        for b in P.board:
            if swapped_victim(b):
                sweeper_coming = any("sweeper" in c["roles"] for c in P.hand)
                big_body = b["p"] >= 4 and P.life > 10
                if P.life <= 9 or not (sweeper_coming or big_body):
                    out.append(("Deadpool sacrifice", 3, [], PLAN_SAC_VALUE))
                break
        for zone in (P.hand, P.gy):
            for ph in zone:
                if SPECIAL.get(ph["face"], {}).get("bestow") and sum(x["mv"] for x in P.gy if x is not ph) >= 6:
                    if any(b["card"]["creature"] and not b["token"] for b in P.board):
                        out.append(("Phoenix bestow", 0, ["R"], PLAN_BESTOW_VALUE))
                        return out
        return out

    def flex_value(s, P, srcs, skip):
        """The best end-step flash play the mana in srcs pays for (flash_window makes it if the hold goes unused)."""
        best = 0.0
        for c in P.hand:
            if any(c is x for x in skip) or not c["instant"] or "counter" in c["roles"] or s.exposed(P, c):
                continue
            if not (c["creature"] or c["face"] in FLEX_FACES):
                continue
            combo = s.mana_only(P, c, srcs)
            if combo is not None:
                best = max(best, s.priority(P, c) + len(combo))
        return best

    def hold_term(s, P, left, tm, res, skip):
        """What leaving `left` untapped is worth: the best single hold or reserve, plus flex for unused mana."""
        best, label, card = s.flex_value(P, left, skip), None, None
        for k, ev, p in tm:
            if any(k is x for x in skip):
                continue
            combo = s.mana_only(P, k, left)
            if combo is None:
                continue
            rest = spend(left, combo)
            v = ev + p * s.flex_value(P, rest, skip + (k,)) + (1 - p) * s.flex_value(P, left, skip + (k,))
            if v > best:
                best, label, card = v, k["face"], k
        for name, g, pips, val in res:
            r = can_pay(left, g, pips, False, P.life, P.floor)
            if r is None:
                continue
            v = val + s.flex_value(P, spend(left, r[0]), skip)
            if v > best:
                best, label, card = v, name, None
        return best, label, card

    def danger(s, P, cast, held):
        """life_cost of the opponent's next attack after casting `cast` and keeping `held` up."""
        if not s.plan_life:
            return 0.0
        gone = ()
        if held is not None and "removal" in held["roles"]:
            t = s.removal_target(P, s.other(P), held)
            gone = (t,) if t is not None else ()
        return s.life_cost(P, s.incoming(P, cast, gone))

    def plan_turn(s, P, opts, srcs):
        """The spell to cast next under the plan policy, or None to stop and keep the rest up."""
        order = sorted(opts, key=lambda c: -s.priority(P, c))
        hw = s.hold_weight
        if hw <= 0:
            return order[0]
        tm = s.threat_model(P, opts)
        res = s.reserves(P)

        def line(cands, strict):
            left, val, cast = srcs[:], 0.0, []
            for c in cands:
                r = castable(P, c, left, from_cmd=(c is P.cmd))
                if not r:
                    if strict:
                        return None
                    continue
                left = spend(left, r[0])
                val += s.priority(P, c) + len(r[0])
                cast.append(c)
            return left, val, tuple(cast)

        g_left, g_val, g_cast = line(order, False)
        g_hold, g_label, g_card = s.hold_term(P, g_left, tm, res, g_cast)
        best = (g_val + hw * g_hold - s.danger(P, g_cast, g_card), g_cast, g_label)
        top = order[:PLAN_TOP]
        for n in range(0, PLAN_MAX_CASTS + 1):
            for sub_ in itertools.combinations(top, n):
                if sub_ == g_cast:
                    continue
                got = line(sub_, True)
                if got is None:
                    continue
                left, val, cast = got
                h, label, card = s.hold_term(P, left, tm, res, cast)
                if label is None:
                    continue  # only a plan that keeps something up can beat the greedy line
                sc = min(val, g_val) + hw * h - s.danger(P, cast, card)
                if sc > best[0] + 1e-9:
                    best = (sc, cast, label)
        s.last_hold[P.name] = best[2]
        if best[1] is g_cast:
            return order[0]
        if best[1] and best[2]:
            s.say(P.name, "plans", [c["face"] for c in best[1]], "keeping up", best[2])
        elif best[2]:
            s.say(P.name, "plans to keep up", best[2])
        return best[1][0] if best[1] else None

    # ---- priorities
    def proactive(P_self, P):
        out = [c for c in P.hand if not c["land"] and not c["instant"] and c["face"] not in ("Animate Dead",)]
        if any(c["face"] == "Animate Dead" for c in P.hand) and P_self.reanimate_target(P) is not None:
            out.append(next(c for c in P.hand if c["face"] == "Animate Dead"))
        V = P_self.other(P)
        for c in P.hand:
            if c["instant"] and not c["creature"] and "removal" in c["roles"]:
                t = P_self.removal_target(P, V, c)
                if t is not None and threat_value(t["card"], t["cmd"]) >= 5:
                    out.append(c)
        if P.cmd_zone and P.cmd is not None:
            out.append(P.cmd)
        # discard spells and sorcery removal need targets; handled in cast
        return out

    def reanimate_target(s, P):
        pool = [x for x in P.gy + s.other(P).gy if x["creature"] and x is not s.other(P).cmd and x is not P.cmd]
        if not pool:
            return None
        b = max(pool, key=lambda x: threat_value(x))
        return b if threat_value(b) >= 6 else None

    def priority(s, P, c):
        if c["face"] == "Animate Dead":
            return 8.8
        if c is P.cmd:
            return 9.6
        if "ramp" in c["roles"] and P.turn <= 3:
            return 9.2
        if "discard" in c["roles"]:
            return 8.5
        if "sweeper" in c["roles"]:
            return 0
        if "removal" in c["roles"]:
            return 7
        if "threat" in c["roles"]:
            return 4 + threat_value(c) * 0.5
        if "draw" in c["roles"]:
            return 5
        return 3

    # ---- protection and the stack (2.7.0)
    def phased(s, X, b):
        return X.turn < b.get("phased_until", -1)

    def owner_of(s, b):
        return s.us if any(b is x for x in s.us.board) else s.op

    def can_hit(s, c, b, X=None, ctx=None):
        """Can removal spell c still affect board entry b (controlled by X) when it resolves?
        ctx overlays protection that's on the stack but hasn't resolved yet (used when predicting)."""
        X = X or s.owner_of(b)
        ctx = ctx or {}
        if b not in X.board or s.phased(X, b) or id(b) in ctx.get("phase", ()):
            return False
        rm = c.get("removal") or SPECIAL.get(c["face"], {}).get("removal") or {}
        kind = rm.get("kind")
        cols = set(c["colors"])
        tid = s.turn_id
        if kind != "edict":
            hexed = "Hexproof" in b["kw"] or b.get("hex") == tid or id(b) in ctx.get("hex", ())
            hexfrom = set(b["hexfrom"][1]) if b.get("hexfrom", (None,))[0] == tid else set()
            hexfrom |= set(ctx.get("hexfrom", {}).get(id(b), ()))
            pro = {b["pro"][1]} if b.get("pro", (None,))[0] == tid else set()
            pro |= {ctx["pro"][id(b)]} if id(b) in ctx.get("pro", {}) else set()
            if hexed or cols & hexfrom or cols & pro:
                return False
        if kind in ("destroy", "damage"):
            if "Indestructible" in b["kw"] or b.get("indes") == tid or id(b) in ctx.get("indes", ()):
                return False
        if kind == "damage" and cols & {"B", "R"}:
            if s.prevent_br.get(X.name) == tid or X.name in ctx.get("prevent_br", ()):
                return False
        return True

    def shielded(s, X, b, c, kind, ctx=None):
        """Does protection save b from sweeper c? kind: 'destroy', 'damage' or 'shrink'."""
        ctx = ctx or {}
        if s.phased(X, b) or id(b) in ctx.get("phase", ()):
            return True
        tid = s.turn_id
        indes = "Indestructible" in b["kw"] or b.get("indes") == tid or id(b) in ctx.get("indes", ())
        if kind in ("destroy", "damage") and indes:
            return True
        if kind == "damage":
            cols = set(c["colors"])
            if cols & {"B", "R"} and (s.prevent_br.get(X.name) == tid or X.name in ctx.get("prevent_br", ())):
                return True
            pro = {b["pro"][1]} if b.get("pro", (None,))[0] == tid else set()
            pro |= {ctx["pro"][id(b)]} if id(b) in ctx.get("pro", {}) else set()
            if cols & pro:
                return True
        return False

    def protect_effect(s, X, k, obj, ctx):
        """What protection spell k (cast by X) does, written into ctx (a prediction) or onto the game."""
        pr = k["protect"]
        live = ctx is None
        mine = [b for b in X.board if b["card"]["creature"] or b["card"]["pw"]]
        tgt = obj.get("target")
        threat_cols = obj.get("threat_cols", ())
        tid = s.turn_id

        def put(key, b, val=True):
            if live:
                if key == "phase":
                    b["phased_until"] = X.turn + 1
                elif key in ("hexfrom", "pro"):
                    b[key] = (tid, val)
                else:
                    b[{"hex": "hex", "indes": "indes"}[key]] = tid
            else:
                if key in ("hexfrom", "pro"):
                    ctx.setdefault(key, {})[id(b)] = val
                else:
                    ctx.setdefault(key, set()).add(id(b))

        if pr.get("uncounterable"):
            if live:
                s.unc[X.name] = tid
            else:
                ctx.setdefault("unc", set()).add(X.name)
        if pr.get("prevent_br"):
            if live:
                s.prevent_br[X.name] = tid
            else:
                ctx.setdefault("prevent_br", set()).add(X.name)
        for b in mine:
            if pr.get("hexfrom"):
                put("hexfrom", b, tuple(pr["hexfrom"]))
            if pr.get("hexproof_all"):
                put("hex", b)
            if pr.get("indestructible_all"):
                put("indes", b)
            if pr.get("pro_color") and threat_cols and (not pr.get("white_only") or "W" in b["card"]["colors"]):
                put("pro", b, threat_cols[0])
        if tgt is not None and any(tgt is b for b in mine):
            if pr.get("phase_one"):
                put("phase", tgt)
            if pr.get("hexproof_one"):
                put("hex", tgt)
            if pr.get("indestructible_one"):
                put("indes", tgt)

    def stack_resolve(s, stack, live):
        """Resolve top-down. Returns (countered indexes, {index: card that countered it}, ctx of protection)."""
        ctx = {}
        countered, by = set(), {}
        for i in range(len(stack) - 1, -1, -1):
            if i in countered:
                continue
            o = stack[i]
            k = o["card"]
            if o["kind"] == "counter":
                j = o["tgt"]
                t = stack[j]
                unc = s.unc.get(t["ctl"].name) == s.turn_id or t["ctl"].name in ctx.get("unc", ())
                if j in countered or t["card"].get("uncounterable") or static_uncounterable(t["ctl"]) or unc:
                    continue
                soft = k["counter"].get("soft")
                if soft:
                    payer = t["ctl"]
                    if len(payer.untapped) >= soft:
                        if live:
                            payer.untapped = payer.untapped[soft:]
                            s.say(payer.name, "pays", soft, "for", k["face"])
                        continue
                countered.add(j)
                by[j] = k
            elif o["kind"] == "protect":
                s.protect_effect(o["ctl"], k, stack[0], None if live else ctx)
                if (
                    live
                    and k["protect"].get("draw_if_ub")
                    and any(x["ctl"] is not o["ctl"] and set(x["card"]["colors"]) & {"U", "B"} for x in stack)
                ):
                    o["ctl"].draw(1, s.other(o["ctl"]))
        return countered, by, ctx

    def bottom_lands(s, stack, P):
        """Predicted result for P if everyone passes now: True when the bottom object's outcome is good for P."""
        countered, _, ctx = s.stack_resolve(stack, live=False)
        b = stack[0]
        if 0 in countered:
            works = False
        elif b.get("target") is not None:
            works = s.can_hit(b["card"], b["target"], s.other(b["ctl"]), ctx)
        elif b.get("sweep"):
            V = s.other(b["ctl"])
            hit = [x for x in V.board if b["sweep"](x) and not s.shielded(V, x, b["card"], b["sweep_kind"], ctx)]
            works = (
                sum(threat_value(x["card"], x["cmd"]) if not x["token"] else x["p"] for x in hit) >= 0.5 * b["value"]
            )
        else:
            works = True
        return works if b["ctl"] is P else not works

    def response_options(s, P, stack):
        """(cost, card, how, stack object) for each response P could make that turns the stack in its favour."""
        out = []
        b = stack[0]
        opp_turn = s.active is not P
        if b["value"] < 3.5 and not b["from_cmd"]:
            return out  # not worth a card, for either side
        if s.bottom_lands(stack, P):
            return out  # already going P's way
        for k in P.hand:
            if "counter" in k["roles"] or "protect" in k["roles"]:
                pass
            else:
                continue
            r = castable(P, k, P.untapped, opp_turn=opp_turn)
            if not r:
                continue
            if r[2] == "pitch" and b["value"] < 6:
                continue
            cost = len(r[0]) + (3 if r[2] == "pitch" else 0)
            if "counter" in k["roles"]:
                for j in range(len(stack) - 1, -1, -1):
                    t = stack[j]
                    if t["ctl"] is P or t["card"].get("uncounterable"):
                        continue
                    if not counter_legal(k["counter"], t["card"], t["ctl"], t["from_cmd"], t["ctl"].untapped):
                        continue
                    if k["counter"].get("targets_mine") and not (
                        t.get("target") is not None and any(t["target"] is x for x in P.board)
                    ):
                        continue
                    o = dict(card=k, ctl=P, kind="counter", tgt=j, from_cmd=False, value=b["value"])
                    if s.bottom_lands(stack + [o], P):
                        out.append((cost, k, r, o))
                        break
            if "protect" in k["roles"] and "counter" not in k["roles"]:
                o = dict(card=k, ctl=P, kind="protect", from_cmd=False, value=b["value"])
                if s.bottom_lands(stack + [o], P):
                    out.append((cost, k, r, o))
        fb = next((x for x in P.hand if x["face"] == "Flashback"), None)
        if fb is not None:
            for k in P.gy:
                if "counter" not in k["roles"]:
                    continue
                r = can_pay(P.untapped, k["g"], list(k["pips"]) + ["R"], True, P.life, P.floor)
                if not r:
                    continue
                for j in range(len(stack) - 1, -1, -1):
                    t = stack[j]
                    if t["ctl"] is P or not counter_legal(
                        k["counter"], t["card"], t["ctl"], t["from_cmd"], t["ctl"].untapped
                    ):
                        continue
                    o = dict(card=k, ctl=P, kind="counter", tgt=j, from_cmd=False, value=b["value"], via=fb)
                    if s.bottom_lands(stack + [o], P):
                        out.append((len(r[0]) + 1, k, (r[0], r[1], "flashback"), o))
                        break
        return out

    def pay_response(s, P, k, r, o):
        combo, life, mode = r
        P.untapped = spend(P.untapped, combo)
        P.life -= life
        if mode == "flashback":
            P.hand.remove(o["via"])
            P.gy.append(o["via"])
            P.gy.remove(k)
            return
        P.hand.remove(k)
        if mode == "pitch":
            pitch = [x for x in P.hand if not x["land"] and k["pitch"] in x["colors"]]
            w = min(pitch, key=lambda x: card_value(P, x))
            P.hand.remove(w)
            P.exile.append(w)
        if mode == "daze":
            isl = [l for l in P.lands if "Island" in l["info"]["t"]]
            l = isl[-1]
            P.lands.remove(l)
            P.hand.append(l["card"])

    def fight(s, C, spell, from_cmd=False, value=3.0, target=None, sweep=None, sweep_kind=None):
        """C has cast `spell` (already paid for). Both players respond until both pass, then the stack resolves.
        Returns the card that countered `spell`, or None. A removal spell's target is locked in s.locked."""
        if not s.stack_fights:
            return s.try_counter(s.other(C), C, spell, from_cmd, value)
        base = dict(card=spell, ctl=C, kind="spell", from_cmd=from_cmd, value=value, target=target)
        if sweep is not None:
            base.update(sweep=sweep, sweep_kind=sweep_kind)
        base["threat_cols"] = tuple(spell["colors"])
        stack = [base]
        P, passes = s.other(C), 0
        while passes < 2 and len(stack) < STACK_MAX:
            opts = s.response_options(P, stack)
            if opts:
                cost, k, r, o = min(opts, key=lambda x: x[0])
                s.pay_response(P, k, r, o)
                o["threat_cols"] = base["threat_cols"]
                stack.append(o)
                what = stack[o["tgt"]]["card"]["face"] if o["kind"] == "counter" else spell["face"]
                s.say(P.name, "responds with", k["face"], r[2], "to", what)
                if o["kind"] == "counter":
                    P.stats["counters_cast"] += 1
                passes = 0
            else:
                passes += 1
            P = s.other(P)
        if len(stack) > 1:
            s.m["stack_fights"] = s.m.get("stack_fights", 0) + 1
            s.m["stack_depth_max"] = max(s.m.get("stack_depth_max", 0), len(stack))
        countered, by, _ = s.stack_resolve(stack, live=True)
        for i, o in enumerate(stack[1:], 1):
            k = o["card"]
            if i in countered:
                s.say(k["face"], "is countered by", by[i]["face"])
            elif o["kind"] == "counter" and k["face"] in ("Remand", "Reprieve"):
                o["ctl"].draw(1, s.other(o["ctl"]))
            (o["ctl"].exile if o.get("via") else o["ctl"].gy).append(k)
            if o["kind"] == "counter" and o["tgt"] == 0 and 0 in countered and by[0] is k:
                o["ctl"].stats["counters_used"] += 1
        if 0 in countered:
            s.say(C.name + "'s", spell["face"], "is countered by", by[0]["face"])
            return by[0]
        if target is not None:
            s.locked[id(spell)] = target
        return None

    # ---- response window (one layer: --one-layer, and the 2.6.0 behaviour)
    def try_counter(s, D, C, spell, from_cmd, value):
        """Defender D may counter spell cast by C. Returns the counter card used or None."""
        if value < 3.5 and not from_cmd:
            return None
        best = None
        for k in D.hand:
            if "counter" not in k["roles"]:
                continue
            if not counter_legal(k["counter"], spell, C, from_cmd, C.untapped):
                continue
            r = castable(D, k, D.untapped, opp_turn=True)
            if not r:
                continue
            if r[2] == "pitch" and value < 6:
                continue  # don't 2-for-1 on small spells
            cost = len(r[0]) + (3 if r[2] == "pitch" else 0)
            if best is None or cost < best[0]:
                best = (cost, k, r, None)
        fb = next((x for x in D.hand if x["face"] == "Flashback"), None)
        if fb is not None:
            for k in D.gy:
                if "counter" not in k["roles"] or not counter_legal(k["counter"], spell, C, from_cmd, C.untapped):
                    continue
                r = can_pay(D.untapped, k["g"], list(k["pips"]) + ["R"], True, D.life, D.floor)
                if r and (best is None or len(r[0]) + 1 < best[0]):
                    best = (len(r[0]) + 1, k, (r[0], r[1], "flashback"), fb)
        if best is None:
            return None
        _, k, (combo, life, mode), via = best
        if via is not None:
            D.untapped = spend(D.untapped, combo)
            D.life -= life
            D.hand.remove(via)
            D.gy.append(via)
            D.gy.remove(k)
            D.exile.append(k)
            s.say(D.name, "counters", spell["face"], "with", k["face"], "via Flashback")
            D.stats["counters_used"] += 1
            return k
        D.untapped = spend(D.untapped, combo)
        D.life -= life
        D.hand.remove(k)
        if mode == "pitch":
            pitch = [x for x in D.hand if not x["land"] and k["pitch"] in x["colors"]]
            w = min(pitch, key=lambda x: card_value(D, x))
            D.hand.remove(w)
            D.exile.append(w)
        if mode == "daze":
            isl = [l for l in D.lands if "Island" in l["info"]["t"]]
            l = isl[-1]
            D.lands.remove(l)
            D.hand.append(l["card"])
        if k["face"] in ("Remand", "Reprieve"):
            D.draw(1, C)
        D.gy.append(k)
        if "soft" in k["counter"]:
            pass
        s.say(D.name, "counters", spell["face"], "with", k["face"], mode)
        D.stats["counters_used"] += 1
        return k

    def try_trigger_counter(s, D, perm_card, worth):
        if worth < 2:
            return False
        for k in D.hand:
            if k.get("trigger_counter") or SPECIAL.get(k["face"], {}).get("trigger_counter"):
                r = castable(D, k, D.untapped, opp_turn=True)
                if r and r[2] == "normal":
                    D.untapped = spend(D.untapped, r[0])
                    D.hand.remove(k)
                    if k["creature"]:
                        s.enter(D, k, s.other(D), sick=True, quiet=True)
                    else:
                        D.gy.append(k)
                    s.say(D.name, "counters the trigger of", perm_card["face"], "with", k["face"])
                    return True
        return False

    def other(s, P):
        return s.op if P is s.us else s.us

    # ---- permanents
    def enter(s, P, c, opp, sick=True, quiet=False, cmd=False, escaped=False):
        sp = SPECIAL.get(c["face"], {})
        if sp.get("balemurk"):
            s.balemurk(P)
        if sp.get("etb_mill"):
            for _ in range(min(sp["etb_mill"], len(P.lib))):
                P.gy.append(P.lib.pop(0))
        if cmd:
            s.persistence(P)
        if c["creature"] or c["pw"] or "threat" in c["roles"] or c.get("ramp") or sp.get("ramp"):
            if c.get("ramp") or sp.get("ramp"):
                col = sp.get("ramp") or c["ramp"]
                P.rocks.append((col, P.turn + (1 if c["creature"] else 0)))
            if c["creature"] or c["pw"] or not (c.get("ramp") or sp.get("ramp")):
                p = c["p"] if c["p"] is not None else (s.goyf(P, opp, sp) if sp.get("goyf") else 1)
                t = c["tough"] if c["tough"] is not None else p + 1
                P.board.append(
                    dict(
                        card=c,
                        p=p,
                        t=t,
                        sick=sick and "Haste" not in c["kw"],
                        kw=set(c["kw"]),
                        token=False,
                        cmd=cmd,
                        loyalty=sp.get("pw_loyalty", c["mv"] + 1) if c["pw"] else None,
                    )
                )
        else:
            P.gy.append(c)
        if c["face"] == "Deadpool, Trading Card" and P.board and P.board[-1]["card"] is c:
            swapped = s.deadpool_swap(P, opp, P.board[-1])
            if swapped is not None:
                c, sp = swapped, SPECIAL.get(swapped["face"], {})
        etb_worth = sum(
            1 for k in ("etb_draw", "etb_token", "etb_ping", "etb_discard", "kefka", "monarch", "chaos", "wasp") if k in sp
        ) * 2 + sp.get("etb_draw", 0)
        if c.get("removal") and c["creature"]:
            etb_worth += 3
        if etb_worth and s.try_trigger_counter(opp, c, etb_worth):
            return
        if sp.get("etb_draw"):
            P.draw(sp["etb_draw"], opp)
        if sp.get("etb_discard_self"):
            s.discard_worst(P, sp["etb_discard_self"])
        if sp.get("etb_life"):
            P.life += sp["etb_life"]
        if sp.get("etb_land"):
            ls = [x for x in P.hand if x["land"] and "fetch" not in x["land"][0]]
            if ls:
                l = ls[0]
                P.hand.remove(l)
                P.lands.append(dict(info=l["land"][0], ready=P.turn, name=l["name"], card=l))
        if sp.get("etb_token"):
            s.token(P, *sp["etb_token"])
        if sp.get("monarch"):
            P.monarch = True
            opp.monarch = False
        if sp.get("etb_discard"):
            s.take_card(opp, P)
        if sp.get("kefka"):
            s.kefka(P, opp)
        if sp.get("chaos"):
            s.chaos(P, opp, c)
        if sp.get("wasp") and P.board and P.board[-1]["card"] is c:
            s.wasp(P, opp, P.board[-1])
        if sp.get("etb_ping"):
            n = sp["etb_ping"] if sp["etb_ping"] != "power" else P.board[-1]["p"]
            s.damage_best(opp, n, P)
        if c["creature"] and c.get("removal"):
            s.apply_removal(P, opp, c)
        if (sp.get("sac_unless_escaped") or c.get("sac_unless_escaped")) and not escaped:
            P.board = [b for b in P.board if b["card"] is not c]
            if cmd:
                P.cmd_zone = True
            else:
                P.gy.append(c)

    def deadpool_swap(s, P, opp, dp):
        """Deadpool, Trading Card: as it enters, exchange text boxes with the opponent's best creature.

        Deadpool keeps its 5/3 body and gets the other creature's abilities and keywords; that creature
        keeps its body and gets Deadpool's text (lose 3 life each upkeep). Every swap seen in coverage
        (2026-12) targeted the opponent's creature, so that is the only choice modelled.
        """

        def score(b):
            sp = SPECIAL.get(b["card"]["face"], {})
            v = threat_value(b["card"], b["cmd"]) + (4 if sp else 0) + (3 if b["cmd"] else 0)
            v += 2 if b["card"].get("removal") else 0
            if sp.get("sac_unless_escaped") or b["card"].get("sac_unless_escaped"):
                v -= 20  # its "sacrifice unless escaped" would now sacrifice Deadpool
            return v - (5 if b["token"] else 0)

        cands = [b for b in opp.board if b["card"]["creature"] and b is not dp]
        if not cands:
            return None
        t = max(cands, key=score)
        dpc, tc = dp["card"], t["card"]
        new_dp = dict(dpc, face=tc["face"], kw=set(t["kw"]), removal=tc.get("removal"), _orig=dpc)
        new_t = dict(tc, face="Deadpool, Trading Card", kw=set(), removal=None, _orig=tc)
        dp["card"], dp["kw"] = new_dp, set(t["kw"])
        if "Haste" in dp["kw"]:
            dp["sick"] = False
        t["card"], t["kw"] = new_t, set()
        if SPECIAL.get(tc["face"], {}).get("goyf"):
            dp["p"] = s.goyf(P, opp, SPECIAL[tc["face"]])
            dp["t"] = dp["p"] + 1
        if tc["p"] is None:  # a characteristic-defining */* without its text is 0
            t["p"], t["t"] = 0, (tc["tough"] or 1) if isinstance(tc["tough"], int) else 1
        s.say(P.name, "Deadpool swaps text with", tc["face"])
        P.stats["deadpool_swaps"] += 1
        return new_dp

    def goyf(s, P, opp, sp):
        pool = P.gy + (opp.gy if sp.get("goyf") == "all" else [])
        return len({t for c in pool for t in c["types"]})

    def token(s, P, p, t, kw=()):
        P.board.append(
            dict(
                card=dict(
                    name="token",
                    face="token",
                    creature=True,
                    types=("Creature",),
                    kw=set(kw),
                    mv=0,
                    colors=(),
                    roles={"threat"},
                    p=p,
                    tough=t,
                    pw=False,
                    legendary=False,
                ),
                p=p,
                t=t,
                sick=True,
                kw=set(kw),
                token=True,
                cmd=False,
                loyalty=None,
            )
        )

    def balemurk(s, P):
        """Overlord of the Balemurk: mill four, return a non-Avatar creature card to hand."""
        for _ in range(min(4, len(P.lib))):
            P.gy.append(P.lib.pop(0))
        cr = [x for x in P.gy if x["creature"] and "Avatar" not in x.get("sub", ())]
        if cr:
            b = max(cr, key=lambda x: threat_value(x))
            P.gy.remove(b)
            P.hand.append(b)

    def transform(s, P, opp):
        """Norman Osborn -> Green Goblin at sorcery speed, with mana left after the main phase."""
        for b in P.board:
            sp = SPECIAL.get(b["card"]["face"], {})
            if not sp.get("transform_cost"):
                continue
            g, pips = sp["transform_cost"]
            r = can_pay(P.untapped, g, pips, False, P.life, P.floor)
            if not r:
                continue
            P.untapped = spend(P.untapped, r[0])
            gained = b["p"] - (b["card"]["p"] or 0)
            b["card"] = dict(b["card"], face="Green Goblin", p=3, tough=3, _orig=b["card"])
            b["p"], b["t"] = 3 + gained, 3 + gained
            b["kw"] |= {"Flying", "Menace"}
            s.say(P.name, "transforms Norman Osborn into Green Goblin")

    def bestow(s, P, opp):
        """Detective's Phoenix: bestow for {R} and collect evidence 6, from hand or graveyard."""
        for zone in (P.hand, P.gy):
            for ph in [x for x in zone if SPECIAL.get(x["face"], {}).get("bestow")]:
                hosts = [b for b in P.board if b["card"]["creature"] and not b["token"]]
                if not hosts:
                    return
                pool = sorted([x for x in P.gy if x is not ph], key=lambda x: x["mv"])
                if sum(x["mv"] for x in pool) < 6:
                    continue
                r = can_pay(P.untapped, 0, ["R"], False, P.life, P.floor)
                if not r:
                    return
                P.untapped = spend(P.untapped, r[0])
                ev, tot = [], 0
                for x in pool:
                    if tot >= 6:
                        break
                    ev.append(x)
                    tot += x["mv"]
                for x in ev:
                    P.gy.remove(x)
                    P.exile.append(x)
                zone.remove(ph)
                host = max(hosts, key=lambda b: (b["cmd"], threat_value(b["card"], b["cmd"])))
                host["p"] += 2
                host["t"] += 2
                host["kw"] |= {"Flying", "Haste"}
                host["sick"] = False
                host.setdefault("auras", []).append(ph)
                s.say(P.name, "bestows Detective's Phoenix on", host["card"]["face"])

    def persistence(s, P):
        """Vivi's Persistence: when your commander enters or attacks, pay {2} to return it to hand."""
        for x in list(P.gy):
            if x["face"] == "Vivi's Persistence" and len(P.untapped) >= 2:
                P.untapped = P.untapped[2:]
                P.gy.remove(x)
                P.hand.append(x)
                s.say(P.name, "returns Vivi's Persistence")
                return

    def kefka(s, P, opp):
        disc = []
        for X in (P, opp):
            if X.hand:
                w = (
                    min(X.hand, key=lambda c: card_value(X, c))
                    if X is P
                    else max(X.hand, key=lambda c: -card_value(X, c))
                )
                X.hand.remove(w)
                X.gy.append(w)
                disc.append(w)
        types = {t for c in disc for t in c["types"]}
        P.draw(len(types), opp)
        for c in disc:
            if c in P.gy:
                s.mayhem(P, opp, c)
        s.say(P.name, "Kefka trigger: discards", [c["face"] for c in disc], "draws", len(types))

    def mayhem(s, P, opp, c):
        """Green Goblin: a nonland card discarded this turn can be cast from the graveyard, {2} cheaper."""
        if c["land"] or not any(SPECIAL.get(b["card"]["face"], {}).get("goblin_formula") for b in P.board):
            return
        if P.turn == 0 or c not in P.gy or c["face"] == "Stolen card":
            return
        mine = s.us if P is s.us else s.op
        if s.active is not mine and not c["instant"]:
            return
        r = can_pay(P.untapped, max(0, c["g"] - 2), c["pips"], c["inst_sorc"], P.life, P.floor)
        if not r:
            return
        P.gy.remove(c)
        cheap = dict(c, g=max(0, c["g"] - 2))
        P.hand.append(cheap)
        s.say(P.name, "mayhem casts", c["face"], "from the graveyard")
        P.untapped, ok = s.cast(P, cheap, P.untapped, opp)
        if not ok and cheap in P.hand:
            P.hand.remove(cheap)
            P.gy.append(c)

    def discard_worst(s, P, k):
        for _ in range(k):
            if P.hand:
                w = min(P.hand, key=lambda c: card_value(P, c))
                P.hand.remove(w)
                P.gy.append(w)

    def brutality(s, P, V, c):
        """Collective Brutality, escalated by discarding our least useful card when we have one worth pitching.
        Modes in order of value: kill a toughness-2 creature, take an instant or sorcery, drain 2."""
        modes = []
        t = s.removal_target(P, V, dict(c, removal=dict(kind="shrink", n=2)))
        if t is not None:
            modes.append(("kill", threat_value(t["card"], t["cmd"]) if not t["token"] else t["p"] + 1, t))
        if any(discard_ok(x, "instsorc") for x in V.hand):
            modes.append(("take", 3, None))
        modes.append(("drain", 1.5, None))
        modes.sort(key=lambda m: -m[1])
        chosen = [modes[0]]
        spare = sorted([x for x in P.hand if x is not P.cmd], key=lambda x: card_value(P, x))
        for m in modes[1:]:
            if spare and card_value(P, spare[0]) <= 2 and m[1] >= 1.5:
                w = spare.pop(0)
                P.hand.remove(w)
                P.gy.append(w)
                chosen.append(m)
        for name, _, t in chosen:
            if name == "kill" and t in V.board:
                if not (s.stack_fights and isinstance(V, Player) and s.shielded(V, t, c, "shrink")):
                    s.kill(V, t)
            elif name == "take":
                s.take_card(V, P, "instsorc")
            elif name == "drain":
                V.life -= 2
                P.life += 2
        P.stats["brutality_modes"] += len(chosen)

    def take_card(s, V, P, flt=None, exile=False):
        """P makes V discard (or exile) their best nonland card the spell's restriction allows."""
        nl = [c for c in V.hand if discard_ok(c, flt)]
        if not nl:
            V.stats["discard_whiffs"] += 1
            s.say(P.name + "'s discard finds nothing it can take")
            return
        b = max(nl, key=lambda c: card_value(V, c))
        V.hand.remove(b)
        (V.exile if exile else V.gy).append(b)
        s.say(P.name, "exiles" if exile else "takes", b["face"])

    def damage_best(s, V, n, P):
        tg = [b for b in V.board if b["card"]["creature"] and b["t"] <= n and "Hexproof" not in b["kw"]]
        if tg:
            b = max(tg, key=lambda b: threat_value(b["card"], b["cmd"]) if not b["token"] else b["p"])
            s.kill(V, b)
        else:
            V.life -= n

    def chaos(s, P, V, src):
        """Chaos Defiler's Battle Cannon, 1v1: P picks one nonland permanent V controls and it's destroyed.
        No target, so hexproof and ward don't apply; indestructible and phasing do."""

        def rank(b):
            v = threat_value(b["card"], b["cmd"]) if not b["token"] else b["p"] + 0.5 * b["t"]
            return v + (10 if powerful_thief(b) else 0) - (20 if swapped_victim(b) else 0)

        live = [b for b in V.board if not (isinstance(V, Player) and s.shielded(V, b, src, "destroy"))]
        if live:
            b = max(live, key=rank)
            if rank(b) > 1 or not V.rocks:
                s.say(P.name + "'s", src["face"], "destroys", b["card"]["face"])
                s.kill(V, b)
                return
        if V.rocks:
            V.rocks.pop()
            s.say(P.name + "'s", src["face"], "destroys a mana rock")

    def wasp(s, P, V, me):
        """The Wondrous Wasp: tap the opponent's best creature; it loses all abilities while the Wasp stays.
        Targets, so hexproof, phasing and ward (paid in life) apply."""

        def rank(b):
            v = threat_value(b["card"], b["cmd"]) + (4 if SPECIAL.get(b["card"]["face"]) else 0)
            v += 2 * len(b["kw"]) + (2 if b["card"].get("removal") else 0)
            return v + (10 if powerful_thief(b) else 0) - (20 if swapped_victim(b) else 0)

        cands = [
            b
            for b in V.board
            if b["card"]["creature"]
            and not b["token"]
            and "blank" not in b
            and "Hexproof" not in b["kw"]
            and not (isinstance(V, Player) and s.phased(V, b))
            and P.life - ward_life(V, b) > P.floor
        ]
        if not cands:
            return
        b = max(cands, key=rank)
        w = ward_life(V, b)
        if w:
            P.life -= w
            s.say(P.name, "pays", w, "life for ward")
        b["tapped"] = True
        blank(b, me)
        s.say(P.name + "'s", "The Wondrous Wasp taps", b["card"]["_orig"]["face"], "and it loses all abilities")

    def kill(s, V, b, bounce=False):
        if b not in V.board:
            return
        V.board.remove(b)
        for X in (s.us, s.op):  # the Wasp left: what it blanked gets its abilities back
            for e in X.board:
                if e.get("blank", {}).get("src") is b:
                    unblank(e)
                    s.say(X.name + "'s", e["card"]["face"], "gets its abilities back")
        if not b["token"]:
            V.stats["threats_lost"] += 1
        if b["token"]:
            return
        if not bounce and SPECIAL.get(b["card"]["face"], {}).get("chaos"):
            o = s.other(V)
            if not s.try_trigger_counter(o, b["card"], 2):
                s.chaos(V, o, b["card"])
        card = b["card"]
        while "_orig" in card:  # text swapped by Deadpool: the printed card goes to the zone
            card = card["_orig"]
        for aura in b.get("auras", []):  # bestowed auras become creatures
            s.enter(V, aura, s.other(V), sick=False)
        if b["cmd"]:
            V.cmd_zone = True
        elif bounce:
            V.hand.append(card)
        else:
            V.gy.append(card)
        s.say(V.name, "loses", b["card"]["face"], "(bounced)" if bounce else "")

    def removal_target(s, P, V, c):
        rm = c.get("removal") or SPECIAL.get(c["face"], {}).get("removal")
        if not rm:
            return None
        cands = []
        for b in V.board:
            bc = b["card"]
            if (
                not bc["creature"]
                and rm["kind"] not in ("bounce", "exile")
                and not (bc["pw"] and rm["kind"] == "destroy")
            ):
                continue
            if "Hexproof" in b["kw"] and rm["kind"] != "edict":
                continue
            if rm["kind"] == "destroy":
                if rm.get("nonblack") and "B" in bc["colors"]:
                    continue
                if bc["mv"] > rm.get("mvmax", 99):
                    continue
            if rm["kind"] in ("damage", "shrink") and b["t"] > rm["n"]:
                continue
            if bc["mv"] > rm.get("mvmax", 99):
                continue
            if rm.get("color") and rm["color"] not in bc["colors"]:
                continue
            if "Shadow" in b["kw"] and False:
                continue
            cands.append(b)
        if rm["kind"] == "edict":
            cs = [b for b in V.board if b["card"]["creature"] and not (isinstance(V, Player) and s.phased(V, b))]
            return min(cs, key=lambda b: (not b["token"], b["p"])) if cs else None
        if not cands:
            return None
        cands = [b for b in cands if not swapped_victim(b)]  # it's draining its own controller: leave it
        if s.stack_fights and isinstance(V, Player):
            cands = [b for b in cands if s.can_hit(c, b, V)]
        cands = [b for b in cands if P.life - ward_life(V, b) > P.floor]
        if not cands:
            return None

        def rank(b):
            v = threat_value(b["card"], b["cmd"]) if not b["token"] else b["p"]
            return v + (10 if powerful_thief(b) else 0)

        return max(cands, key=rank)

    def apply_removal(s, P, V, c):
        if id(c) in s.locked:
            b = s.locked.pop(id(c))
            if not s.can_hit(c, b, V):
                s.say(P.name + "'s", c["face"], "fizzles:", b["card"]["face"], "is protected or gone")
                return False
        else:
            b = s.removal_target(P, V, c)
        if b is None:
            return False
        rm = c.get("removal") or SPECIAL.get(c["face"], {}).get("removal")
        w = ward_life(V, b) if rm["kind"] != "edict" else 0
        if w:
            if P.life - w <= P.floor:
                s.say(P.name + "'s", c["face"], "is countered by ward: can't pay", w, "life")
                return False
            P.life -= w
            s.say(P.name, "pays", w, "life for ward")
        s.say(P.name, "removes", b["card"]["face"], "with", c["face"])
        s.kill(V, b, bounce=rm["kind"] == "bounce")
        P.stats["removal_used"] += 1
        return True

    # ---- casting
    def cast(s, P, c, srcs, opp, from_cmd=False):
        r = castable(P, c, srcs, from_cmd=from_cmd)
        if not r:
            return srcs, False
        combo, life, mode = r
        if mode == "pitch" and not (c.get("pitch_sorcery_speed") and P.turn <= 3 and len(P.hand) >= 5):
            return srcs, False
        srcs = spend(srcs, combo)
        P.life -= life
        if "Delve" in c["kw"]:
            n = max(0, c["g"] - (len(combo) - len(c["pips"])))
            ex = P.gy[:n]
            P.gy = P.gy[n:]
            P.exile += ex
            c = dict(c)
            c["p"] = (c["p"] or 3) + sum(1 for x in ex if x["inst_sorc"])
            c["tough"] = (c["tough"] or 3) + sum(1 for x in ex if x["inst_sorc"])
            P.hand = [x for x in P.hand if x["face"] != c["face"]] + [c]
        if from_cmd:
            P.cmd_zone = False
            P.cmd_casts += 1
        else:
            P.hand.remove(c)
        if mode == "pitch":
            pitch = [x for x in P.hand if not x["land"] and c["pitch"] in x["colors"]]
            w = min(pitch, key=lambda x: card_value(P, x))
            P.hand.remove(w)
            P.exile.append(w)
        P.untapped = srcs
        s.say(P.name, "casts", c["face"], "(commander)" if from_cmd else "", mode)
        if not c["creature"]:
            pings = sum(1 for b in P.board if b.get("ping"))
            if pings:
                opp.life -= pings
        value = (
            threat_value(c, from_cmd)
            if ("threat" in c["roles"] or from_cmd)
            else (4 if c["roles"] & {"discard", "removal"} else 2.5)
        )
        if from_cmd:
            s.m.setdefault(f"{P.name}_cmd_cast_turn", P.turn)
            s.m[f"{P.name}_answer_up"] = s.m.get(f"{P.name}_answer_up", s.has_answer(opp, P, c, from_cmd))
        tgt = None
        if c.get("removal") and "sweeper" not in c["roles"] and c["inst_sorc"]:  # a permanent's ability comes later
            tgt = s.removal_target(P, opp, c) if s.stack_fights else None
            if tgt is not None:
                value = max(value, threat_value(tgt["card"], tgt["cmd"]) if not tgt["token"] else tgt["p"])
        k = s.fight(P, c, from_cmd, value, target=tgt)
        srcs = P.untapped
        if k is not None:
            if from_cmd:
                P.cmd_zone = True
                s.m[f"{P.name}_cmd_countered"] = 1
            elif k["face"] in ("Remand", "Reprieve", "Narset's Reversal"):
                P.hand.append(c)
            elif k["face"] == "Strix Serenade":
                P.gy.append(c)
                s.token(P, 2, 2, ("Flying",))
            elif k["face"] == "Memory Lapse" or k["face"] == "Subtlety":
                P.lib.insert(0, c)
            else:
                P.gy.append(c)
            return srcs, True
        if mode == "impending":
            c = dict(
                c, creature=False, types=tuple(t for t in c["types"] if t != "Creature"), orig=c, time=c["impending"][0]
            )
        s.resolve(P, c, opp, from_cmd, evoked=(mode in ("evoke", "pitch") and c["creature"]))
        return P.untapped, True

    def try_sweeper(s, P, opp, srcs):
        def bval(b):
            if swapped_victim(b) and b in P.board:
                return -3  # our creature wearing Deadpool's text: losing it is a gain
            return threat_value(b["card"], b["cmd"]) if not b["token"] else b["p"] + 0.5 * b["t"]

        best = None
        for c in P.hand:
            if "sweeper" not in c["roles"]:
                continue
            options = []
            if c["face"] == "Fire Magic":
                options = [(0, 1), (2, 2), (5, 3)]  # extra generic, damage
            elif c["face"] == "Toxic Deluge":
                for x in range(1, 6):
                    if P.life - x > P.floor:
                        options.append((0, x, x))
            elif "Destroy all creatures" in c["text"]:
                options = [(0, 99)]
            elif c["face"] == "Wrath of the Skies":
                options = [(2, "mv2")]
            elif c["face"] == "Extinction Event":
                options = [(0, "odd"), (0, "even")]
            else:
                m = re.search(r"deals (\d+) damage to each creature", c["text"])
                if m:
                    options = [(0, int(m.group(1)))]
            for opt in options:
                extra, dmg = opt[0], opt[1]
                life = opt[2] if len(opt) > 2 else 0
                r = can_pay(srcs, c["g"] + extra, c["pips"], True, P.life, P.floor)
                if not r:
                    continue

                def dies(b, dmg=dmg):
                    if not b["card"]["creature"]:
                        return False
                    if dmg == "mv2":
                        return b["card"]["mv"] <= 2
                    if dmg in ("odd", "even"):
                        return b["card"]["mv"] % 2 == (1 if dmg == "odd" else 0)
                    return b["t"] <= dmg

                gain = sum(bval(b) for b in opp.board if dies(b)) - sum(bval(b) for b in P.board if dies(b))
                if gain >= 4 and (best is None or gain > best[0]):
                    best = (gain, c, r, dies, life, dmg)
        if best is None:
            return srcs
        gain, c, r, dies, life, dmg = best
        srcs = spend(srcs, r[0])
        P.life -= r[1] + life
        P.hand.remove(c)
        P.gy.append(c)
        s.say(P.name, "casts sweeper", c["face"])
        P.untapped = srcs
        kind = (
            "destroy"
            if dmg in (99, "mv2")
            else "exile"
            if dmg in ("odd", "even")
            else ("shrink" if c["face"] == "Toxic Deluge" else "damage")
        )
        k = s.fight(P, c, False, gain if s.stack_fights else 6, sweep=dies, sweep_kind=kind)
        srcs = P.untapped
        if k is not None:
            return srcs
        for X in (opp, P):
            for b in list(X.board):
                if dies(b) and not (s.stack_fights and s.shielded(X, b, c, kind)):
                    s.kill(X, b)
        P.stats["sweepers"] += 1
        return srcs

    def deadpool_waiting(s, P):
        """The opponent's commander is Deadpool and it's still in the command zone: anything P casts can
        have its text stolen. Only with adapt=True (deck-sim --respect-deadpool). Tested 2026-12-20 on a
        Kefka list: holding 3+ mana creatures cut wins against Deadpool from 28% to 11%, so it's off by default."""
        o = s.other(P)
        return s.adapt and o.cmd is not None and o.cmd["face"] == "Deadpool, Trading Card" and o.cmd_zone

    def exposed(s, P, c):
        """A creature worth stealing: three mana or more. Cheap early creatures (Strix, Frog) still get cast."""
        if c.get("impending") and c is not P.cmd:
            return False  # an impending Overlord is an enchantment until its counters are gone
        return c["creature"] and c["mv"] >= s.expose_mv and s.deadpool_waiting(P)

    def can_still_counter_deadpool(s, P, c, srcs):
        """Deploying c is fine if a counterspell for Deadpool stays castable with what's left."""
        r = castable(P, c, srcs, from_cmd=(c is P.cmd))
        if not r:
            return False
        left = spend(srcs, r[0])
        o = s.other(P)
        for k in P.hand:
            if k is c or "counter" not in k["roles"] or not counter_legal(k["counter"], o.cmd, o, True, []):
                continue
            rk = castable(P, k, left, opp_turn=True)
            if rk and rk[2] == "normal":
                return True
        return False

    def has_threat(s, P):
        return any(
            not b["token"] and (b["card"]["creature"] or b["card"]["pw"]) and threat_value(b["card"], b["cmd"]) >= 4
            for b in P.board
        )

    def has_answer(s, D, C, spell, from_cmd):
        for k in D.hand:
            if (
                "counter" in k["roles"]
                and counter_legal(k["counter"], spell, C, from_cmd, C.untapped)
                and castable(D, k, D.untapped, opp_turn=True)
            ):
                return 1
        return 0

    def resolve(s, P, c, opp, from_cmd=False, evoked=False):
        if (
            c["creature"]
            or c["pw"]
            or ("threat" in c["roles"] and not c["inst_sorc"])
            or c.get("ramp")
            or SPECIAL.get(c["face"], {}).get("ramp")
        ):
            s.enter(P, c, opp, cmd=from_cmd)
            if evoked:
                P.board = [b for b in P.board if b["card"] is not c]
                P.gy.append(c)
            if from_cmd and any(b["cmd"] for b in P.board) or from_cmd and c["face"] == "Uro, Titan of Nature's Wrath":
                s.m.setdefault(f"{P.name}_cmd_resolved_turn", P.turn)
            return
        if c["face"] == "Animate Dead":
            t = s.reanimate_target(P)
            if t is not None:
                owner = P if t in P.gy else opp
                owner.gy.remove(t)
                s.say(P.name, "reanimates", t["face"])
                s.enter(P, t, opp)
                if P.board and P.board[-1]["card"] is t:
                    P.board[-1]["p"] = max(0, P.board[-1]["p"] - 1)
            else:
                P.gy.append(c)
            return
        P.gy.append(c)
        if c.get("brutality"):
            s.brutality(P, opp, c)
        if c.get("gy_exile_all") and opp.gy:
            opp.exile += opp.gy
            opp.gy = []
        if c.get("discard") == "choose":
            s.take_card(opp, P, c.get("discard_filter"), c.get("discard_exile", False))
            if c.get("gy_exile") == "ac":
                g = [x for x in opp.gy if x["creature"] or is_artifact(x)]
                if g:
                    b = max(g, key=threat_value)
                    opp.gy.remove(b)
                    opp.exile.append(b)
                    s.say(P.name, "exiles", b["face"], "from the graveyard")
        elif c.get("discard") == "hymn":
            for _ in range(2):
                if opp.hand:
                    x = s.rng.choice(opp.hand)
                    opp.hand.remove(x)
                    opp.gy.append(x)
        if c.get("removal"):
            s.apply_removal(P, opp, c)
        if "sweeper" in c["roles"]:
            for b in list(opp.board) + list(P.board):
                if b["card"]["creature"]:
                    s.kill(opp if b in opp.board else P, b)
        if c.get("draw"):
            P.draw(c["draw"], opp)
        if c.get("look"):
            n, k = c["look"]
            seen = [P.lib.pop(0) for _ in range(min(n, len(P.lib)))]
            seen.sort(key=lambda x: -card_value(P, x))
            P.hand += seen[:k]
            P.lib += seen[k:]
        nm = c["face"]
        if nm == "Flow State":
            gy = [x for x in P.gy if x is not c]
            both = any("Instant" in x["types"] for x in gy) and any("Sorcery" in x["types"] for x in gy)
            seen = [P.lib.pop(0) for _ in range(min(3, len(P.lib)))]
            seen.sort(key=lambda x: -card_value(P, x))
            k = 2 if both else 1
            P.hand += seen[:k]
            P.lib += seen[k:]
            P.stats["flow_state_two" if both else "flow_state_one"] += 1
        elif nm == "Brainstorm":
            P.draw(3, opp)
            real = [x for x in P.hand if x.get("face") != "Stolen card" and x is not P.cmd]
            back = sorted(real, key=lambda x: card_value(P, x))[:2]
            for x in back:
                P.hand.remove(x)
            P.lib[:0] = sorted(back, key=lambda x: -card_value(P, x))  # the better one on top
            P.stats["brainstorm_lands_back"] += sum(1 for x in back if x["land"])
        elif nm in ("Ponder", "Preordain", "Expressive Iteration"):
            seen = [P.lib.pop(0) for _ in range(min(3, len(P.lib)))]
            seen.sort(key=lambda x: -card_value(P, x))
            P.hand.append(seen[0])
            P.lib += seen[1:]
        elif nm == "Gitaxian Probe":
            P.draw(1, opp)
        elif nm == "Demonic Tutor":
            want = (
                next((x for x in P.lib if x["land"]), None)
                if needs_land(P)
                else max(P.lib, key=lambda x: threat_value(x) if not x["land"] else 0)
            )
            if want:
                P.lib.remove(want)
                P.hand.append(want)
                s.rng.shuffle(P.lib)
        elif nm == "Siphon Insight":
            P.hand.append(STOLEN)
        elif c.get("tutor") and nm != "Demonic Tutor" and P.lib:
            want = max(P.lib, key=lambda x: card_value(P, x))
            P.lib.remove(want)
            P.hand.append(want)
            s.rng.shuffle(P.lib)
        elif nm == "Sauron's Ransom":
            seen = [P.lib.pop(0) for _ in range(min(4, len(P.lib)))]
            P.hand += seen[:2]
            P.gy += seen[2:]
        elif nm == "Winternight Stories":
            P.draw(3, opp)
            s.discard_worst(P, 2)

    # ---- combat
    def combat(s, A, D):
        attackers = [
            b
            for b in A.board
            if b["card"]["creature"] and not b["sick"] and not b.get("tapped") and b["p"] > 0 and not s.phased(A, b)
        ]
        aragorn_lock = A.monarch and any(b["card"]["face"] == "Aragorn, King of Gondor" for b in attackers)
        blockers = [b for b in D.board if b["card"]["creature"] and not b.get("tapped") and not s.phased(D, b)]
        for a in attackers:
            nm = a["card"]["face"]
            kw = a["kw"]
            if SPECIAL.get(nm, {}).get("kefka") and a in A.board:
                s.kefka(A, D)
                A.stats["kefka_triggers"] += 1

            how, blk = s.attack_outcome(A, a, blockers, aragorn_lock)
            if how == "stay":
                continue
            if how == "blocked":
                s.kill(A, a)
                continue
            if how == "trade":
                s.kill(A, a)
                s.kill(D, blk)
                continue
            a["attacked_turn"] = A.turn
            dmg = a["p"] * (2 if "Double strike" in kw else 1)
            D.life -= dmg
            if D.monarch and dmg > 0:
                D.monarch = False
                A.monarch = True
            if "Lifelink" in kw:
                A.life += dmg
            if SPECIAL.get(nm, {}).get("angel"):
                D.life -= 4
            if SPECIAL.get(nm, {}).get("attack_token"):
                s.token(A, *SPECIAL[nm]["attack_token"])
            if SPECIAL.get(nm, {}).get("hit_draw"):
                A.draw(1, D)
            if SPECIAL.get(nm, {}).get("hit_loot"):
                A.draw(1, D)
                s.discard_worst(A, 1)
            if SPECIAL.get(nm, {}).get("hit_connive"):
                A.draw(1, D)
                if A.hand:
                    w = min(A.hand, key=lambda x: card_value(A, x))
                    A.hand.remove(w)
                    A.gy.append(w)
                    if not w["land"]:
                        a["p"] += 1
                        a["t"] += 1
                    s.mayhem(A, D, w)
            if a["cmd"]:
                s.persistence(A)
            if SPECIAL.get(nm, {}).get("balemurk"):
                s.balemurk(A)
            s.say(A.name, a["card"]["face"], "hits for", dmg)

    def on_attack_value(s, A, a):
        return True

    def attack_outcome(s, A, a, blockers, aragorn_lock=False):
        """What happens if `a` attacks into `blockers`: ('stay'|'blocked'|'trade'|'hits', blocker or None).
        combat() acts on it and the planner's damage estimate reads it, so the two can't disagree."""
        nm = a["card"]["face"]
        kw = a["kw"]

        def can_block(b):
            if aragorn_lock:
                return False
            if "Shadow" in kw:
                return "Shadow" in b["kw"]
            if SPECIAL.get(nm, {}).get("unblockable") or SPECIAL.get(nm, {}).get("evasive"):
                return False
            if "Flying" in kw and not ({"Flying", "Reach"} & b["kw"]):
                return False
            if "Menace" in kw and len(blockers) < 2:
                return False
            return True

        legal = [b for b in blockers if can_block(b)]
        killers = [b for b in legal if b["p"] >= a["t"] or "Deathtouch" in b["kw"]]
        if swapped_victim(a):
            pass  # wearing Deadpool's text: happy to trade it away
        elif killers and a["p"] < min(b["t"] for b in killers) and "Deathtouch" not in kw:
            return "stay", None  # bad attack
        if killers and not s.on_attack_value(A, a):
            return "stay", None
        good = [b for b in killers if (a["p"] < b["t"] and "Deathtouch" not in kw)]
        if good:
            return "blocked", good[0]
        if killers and threat_value(a["card"]) > max(threat_value(b["card"]) for b in killers):
            return "trade", min(killers, key=lambda b: threat_value(b["card"]))
        return "hits", None

    def incoming(s, P, extra=(), gone=()):
        """Damage the opponent's creatures would deal P next turn if P adds `extra` creatures (cards cast now)
        and the board entries in `gone` are dead before combat. Same attack rules as combat()."""
        A = s.other(P)
        blockers = [b for b in P.board if b["card"]["creature"] and not b.get("tapped")]
        for c in extra:
            if c["creature"]:
                p = c["p"] if c["p"] is not None else 1
                blockers.append(dict(card=c, p=p, t=c["tough"] if c["tough"] is not None else p + 1, kw=set(c["kw"])))
        attackers = [b for b in A.board if b["card"]["creature"] and b["p"] > 0 and not any(b is g for g in gone)]
        lock = A.monarch and any(b["card"]["face"] == "Aragorn, King of Gondor" for b in attackers)
        dmg = 0
        for a in attackers:
            if s.attack_outcome(A, a, blockers, lock)[0] == "hits":
                dmg += a["p"] * (2 if "Double strike" in a["kw"] else 1)
                if SPECIAL.get(a["card"]["face"], {}).get("angel"):
                    dmg += 4
        return dmg

    def life_cost(s, P, dmg):
        """What losing `dmg` next turn costs, in the planner's units: more the closer it leaves P to dead."""
        if dmg <= 0:
            return 0.0
        after = P.life - dmg
        if after <= 0:
            return PLAN_LETHAL
        return PLAN_LIFE * dmg * (0.5 + 8 / after)

    # ---- turn
    def take_turn(s, P, opp):
        s.active = P
        s.turn_id += 1
        P.turn += 1
        P.turn_draws = 0
        opp.turn_draws = 0
        for b in P.board:
            if SPECIAL.get(b["card"]["face"], {}).get("gy_power"):
                b["p"] = (b["card"]["p"] or 0) + 2 * (len(P.gy) // 7)
            if "_orig" in b["card"] and SPECIAL.get(b["card"]["face"], {}).get("goyf"):
                b["p"] = s.goyf(P, opp, SPECIAL[b["card"]["face"]])  # a Deadpool wearing a goyf's text
                b["t"] = b["p"] + 1
        s.pending_bounce = None
        kept = getattr(P, "kept_up", None)
        if kept:
            P.stats["holds_up"] += 1
            if any(k not in P.hand for k in kept):
                P.stats["holds_used"] += 1
        P.kept_up = None
        for b in P.board:
            b["sick"] = False
            b.pop("tapped", None)
        if P.turn > 1 or P is not (s.us if s.on_play else s.op):
            P.draw(1, None if P.turn == 1 else opp)
        P.life -= sum(SPECIAL.get(b["card"]["face"], {}).get("upkeep_loss", 0) for b in P.board)
        P.untapped = P.sources()
        s.say(f"--- {P.name} T{P.turn} life {P.life} hand:", [c["face"] for c in P.hand])
        # land-light: cantrip first
        if not any(c["land"] or c["mdfc"] for c in P.hand):
            for c in list(P.hand):
                if (
                    c in P.hand
                    and c["face"] in ("Gitaxian Probe", "Ponder", "Preordain", "Brainstorm")
                    and castable(P, c, P.untapped)
                ):
                    P.untapped, _ = s.cast(P, c, P.untapped, opp)
        s.play_land(P, opp)
        P.untapped = P.sources() if True else P.untapped
        srcs = s.try_sweeper(P, opp, P.untapped)
        P.untapped = srcs
        for _ in range(8):
            opts = [c for c in s.proactive(P) if castable(P, c, srcs, from_cmd=(c is P.cmd))]
            opts = [c for c in opts if not (c.get("discard") and not opp.hand)]
            opts = [
                c
                for c in opts
                if not (
                    c.get("brutality")
                    and len(opp.hand) < 3
                    and s.removal_target(P, opp, dict(c, removal=dict(kind="shrink", n=2))) is None
                )
            ]
            opts = [
                c
                for c in opts
                if not (
                    "removal" in c["roles"]
                    and not c["creature"]
                    and not c["pw"]
                    and s.removal_target(P, opp, c) is None
                )
            ]
            opts = [c for c in opts if "sweeper" not in c["roles"]]
            opts = [
                c
                for c in opts
                if not (
                    c["creature"]
                    and c.get("pitch")
                    and c.get("pitch_sorcery_speed")
                    and not (
                        (c.get("removal") and s.removal_target(P, opp, c))
                        or SPECIAL.get(c["face"], {}).get("etb_discard")
                    )
                )
            ]
            if s.deadpool_waiting(P):
                opts = [c for c in opts if not s.exposed(P, c) or s.can_still_counter_deadpool(P, c, srcs)]
            if (s.policy == "hold" and P is s.us and s.has_threat(P)) or s.deadpool_waiting(P):
                ctr = [
                    k
                    for k in P.hand
                    if "counter" in k["roles"]
                    and castable(P, k, srcs, opp_turn=True)
                    and castable(P, k, srcs, opp_turn=True)[2] == "normal"
                ]
                if ctr:
                    keep = min(len(castable(P, k, srcs, opp_turn=True)[0]) for k in ctr)
                    opts = [
                        c
                        for c in opts
                        if len(srcs) - len((castable(P, c, srcs, from_cmd=(c is P.cmd)) or ((),))[0]) >= keep
                    ]
            if not any(b["card"]["creature"] for b in opp.board):
                opts = [c for c in opts if c["face"] != "Deadpool, Trading Card"]
            if any(b["card"]["creature"] and not b["token"] for b in P.board):
                opts = [c for c in opts if c["face"] != "Detective's Phoenix"]
            if not opts:
                break
            if s.planning(P):
                c = s.plan_turn(P, opts, srcs)
                if c is None:
                    break
            else:
                c = max(opts, key=lambda c: s.priority(P, c))
            srcs, ok = s.cast(P, c, srcs, opp, from_cmd=(c is P.cmd))
            if not ok:
                break
            # planeswalker activation, simplified
        for b in P.board:
            sp = SPECIAL.get(b["card"]["face"], {})
            if b["card"]["pw"]:
                if sp.get("pw_draw"):
                    P.draw(sp["pw_draw"], opp)
                if sp.get("pw_edict"):
                    t = s.removal_target(P, opp, dict(name="edict", face="edict", removal=dict(kind="edict")))
                    if t and (b["loyalty"] or 0) >= 2:
                        s.kill(opp, t)
                        b["loyalty"] -= 2
                    else:
                        b["loyalty"] = (b["loyalty"] or 0) + 1
                        s.discard_worst(P, 1)
                        if opp.hand:
                            w = min(opp.hand, key=lambda x: card_value(opp, x))
                            opp.hand.remove(w)
                            opp.gy.append(w)
                if sp.get("pw_token"):
                    s.token(P, *sp["pw_token"])
                if sp.get("pw_discard"):
                    s.take_card(opp, P)
        if s.pending_bounce:
            Q, bl = s.pending_bounce
            if bl in Q.lands:
                Q.lands.remove(bl)
                Q.hand.append(bl["card"])
        P.untapped = srcs
        s.transform(P, opp)
        s.bestow(P, opp)
        srcs = P.untapped
        P.stats["mana_left"] += len(P.untapped)
        P.stats["main_phases"] += 1
        P.kept_up = [
            k
            for k in P.hand
            if k["instant"]
            and ("counter" in k["roles"] or "removal" in k["roles"])
            and s.mana_only(P, k, P.untapped) is not None
        ]
        s.removal_window(opp, P)
        s.combat(P, opp)
        for b in P.board:
            if b["card"].get("time"):
                b["card"] = dict(b["card"], time=b["card"]["time"] - 1)
                if b["card"]["time"] == 0:
                    b["card"] = b["card"]["orig"]
                    b["p"], b["t"] = b["card"]["p"], b["card"]["tough"]
        # end step: opponent instant-speed removal and flash plays with what they kept up
        s.end_step(opp, P)
        if P.monarch:
            P.draw(1, opp)

    def end_step(s, D, A):
        s.removal_window(D, A)
        s.flash_window(D, A)

    def removal_window(s, D, A):
        # removal on the best creature (used before combat and again at end of turn)
        fb = next((x for x in D.hand if x["face"] == "Flashback"), None)
        if fb is not None:
            for k in sorted(
                [c for c in D.gy if c["instant"] and "removal" in c["roles"] and not c["creature"]],
                key=lambda c: c["mv"],
            ):
                tgt = s.removal_target(D, A, k)
                if tgt is None or threat_value(tgt["card"], tgt["cmd"]) < 3:
                    continue
                r = can_pay(D.untapped, k["g"], list(k["pips"]) + ["R"], True, D.life, D.floor)
                if r:
                    D.untapped = spend(D.untapped, r[0])
                    D.life -= r[1]
                    D.hand.remove(fb)
                    D.gy.append(fb)
                    D.gy.remove(k)
                    D.exile.append(k)
                    s.say(D.name, "flashes back", k["face"])
                    if (
                        not s.stack_fights
                        or s.fight(D, k, False, threat_value(tgt["card"], tgt["cmd"]), target=tgt) is None
                    ):
                        s.apply_removal(D, A, k)
                    break
        for k in sorted([c for c in D.hand if c["instant"] and "removal" in c["roles"]], key=lambda c: c["mv"]):
            if k not in D.hand:
                continue
            tgt = s.removal_target(D, A, k)
            if tgt is None or threat_value(tgt["card"], tgt["cmd"]) < 3:
                continue
            r = castable(D, k, D.untapped, opp_turn=True)
            if not r:
                continue
            if r[2] == "pitch" and threat_value(tgt["card"], tgt["cmd"]) < 6:
                continue
            D.untapped = spend(D.untapped, r[0])
            D.life -= r[1]
            D.hand.remove(k)
            if r[2] == "pitch":
                pitch = [x for x in D.hand if not x["land"] and k["pitch"] in x["colors"]]
                w = min(pitch, key=lambda x: card_value(D, x))
                D.hand.remove(w)
                D.exile.append(w)
            s.say(D.name, "EOT", k["face"], r[2])
            if s.stack_fights and s.fight(D, k, False, threat_value(tgt["card"], tgt["cmd"]), target=tgt) is not None:
                D.gy.append(k)
                continue
            if k["creature"]:
                s.enter(D, k, A, sick=False)
                if r[2] in ("pitch", "evoke"):
                    D.board = [b for b in D.board if b["card"] is not k]
                    D.gy.append(k)
            else:
                D.gy.append(k)
                s.apply_removal(D, A, k)

    def flash_window(s, D, A):
        # Deadpool's text on one of D's creatures: "{3}, Sacrifice this creature: each other player draws a card".
        # Pay it rather than keep losing 3 a turn, unless the creature is worth more than the life.
        for b in list(D.board):
            if b["card"]["face"] != "Deadpool, Trading Card" or "_orig" not in b["card"] or len(D.untapped) < 3:
                continue
            sweeper_coming = any("sweeper" in c["roles"] for c in D.hand)
            big_body = b["p"] >= 4 and D.life > 10  # e.g. Murktide keeps its counters: keep swinging
            if D.life <= 9 or not (sweeper_coming or big_body):
                D.untapped = D.untapped[3:]
                s.say(D.name, "sacrifices", b["card"]["_orig"]["face"], "to Deadpool's text")
                s.kill(D, b)
                A.draw(1, D)
        # tap-to-draw creatures that didn't attack on their controller's last turn (Doctor Doom, Unrivaled)
        for b in D.board:
            n = SPECIAL.get(b["card"]["face"], {}).get("tap_draw")
            if n and not b["sick"] and b.get("attacked_turn") != D.turn:
                D.draw(n, A)
                D.life -= n
        # flash threats / flash card draw with what's left
        for k in sorted(
            [
                c
                for c in D.hand
                if c["instant"]
                and (
                    c["creature"]
                    or c["face"]
                    in ("Siphon Insight", "Sauron's Ransom", "Consult the Star Charts", "Vivi's Persistence", "Brainstorm")
                )
                and "counter" not in c["roles"]
            ],
            key=lambda c: -c["mv"],
        ):
            if s.exposed(D, k):
                continue
            r = castable(D, k, D.untapped, opp_turn=True)
            if r and r[2] == "normal" and k in D.hand:
                D.untapped = spend(D.untapped, r[0])
                D.hand.remove(k)
                D.stats["flex_plays"] += 1
                s.say(D.name, "EOT flash", k["face"])
                if k["creature"] and s.stack_fights and s.fight(D, k, False, threat_value(k)) is not None:
                    D.gy.append(k)
                    continue
                if k["creature"]:
                    s.enter(D, k, A, sick=False)
                else:
                    if k["face"] == "Vivi's Persistence":
                        D.gy.append(k)
                        s.token(D, 0, 1)
                        D.board[-1]["ping"] = True
                        D.board[-1]["sick"] = False
                    elif k["face"] == "Consult the Star Charts":
                        n = len(D.lands)
                        seen = [D.lib.pop(0) for _ in range(min(n, len(D.lib)))]
                        seen.sort(key=lambda x: -card_value(D, x))
                        D.hand += seen[:1]
                        D.lib += seen[1:]
                    else:
                        s.resolve(D, k, A)

    def run(s):
        turns = s.turns
        kept_us = s.mulligan(s.us)
        kept_op = s.mulligan(s.op)
        s.m["kept_us"] = kept_us
        s.m["kept_op"] = kept_op
        first, second = (s.us, s.op) if s.on_play else (s.op, s.us)
        for t in range(1, turns + 1):
            for P in (first, second):
                s.take_turn(P, s.other(P))
                if P is s.us:
                    s.m[f"lands_t{P.turn}"] = len(P.lands)
                    s.m[f"cols_t{P.turn}"] = "".join(sorted(set("".join(x["info"]["c"] for x in P.lands)) - {"C", "H"}))
                    if s.has_threat(s.us):
                        s.m.setdefault("threat_turn", P.turn)
                    if P.turn >= 4:
                        s.m["ctl_turns"] = s.m.get("ctl_turns", 0) + (1 if s.has_threat(s.us) and s.held(s.us) else 0)
                        s.m["thr_turns"] = s.m.get("thr_turns", 0) + (1 if s.has_threat(s.us) else 0)
                if s.us.life <= 0 or s.op.life <= 0:
                    break
            if s.us.life <= 0 or s.op.life <= 0:
                s.m["end_turn"] = t
                break
        s.snapshot(s.us, "end")
        s.snapshot(s.op, "end")
        m = s.m
        m["us_life"] = s.us.life
        m["op_life"] = s.op.life
        m["us_board"] = sum(
            threat_value(b["card"], b["cmd"]) if not b["token"] else b["p"] + 0.5 * b["t"] for b in s.us.board
        )
        m["op_board"] = sum(
            threat_value(b["card"], b["cmd"]) if not b["token"] else b["p"] + 0.5 * b["t"] for b in s.op.board
        )
        m["us_cards"] = len(s.us.hand) + len(s.us.board)
        m["op_cards"] = len(s.op.hand) + len(s.op.board)
        m["op_cmd_resolved_by_t3"] = 1 if m.get(f"{s.op.name}_cmd_resolved_turn", 99) <= 3 else 0
        m["op_cmd_resolved_by_t4"] = 1 if m.get(f"{s.op.name}_cmd_resolved_turn", 99) <= 4 else 0
        m["op_cmd_cast_by_t4"] = 1 if m.get(f"{s.op.name}_cmd_cast_turn", 99) <= 4 else 0
        m["op_cmd_countered"] = m.get(f"{s.op.name}_cmd_countered", 0)
        m["answer_up_vs_cmd"] = m.get(f"{s.op.name}_answer_up", None)
        m["us_counters"] = s.us.stats["counters_used"]
        m["op_counters"] = s.op.stats["counters_used"]
        m["us_removal"] = s.us.stats["removal_used"] + s.us.stats["sweepers"]
        m["op_removal"] = s.op.stats["removal_used"] + s.op.stats["sweepers"]
        m["us_sweepers"] = s.us.stats["sweepers"]
        st = s.us.stats
        m["us_mana_left"] = st["mana_left"] / st["main_phases"] if st["main_phases"] else 0.0
        m["us_holds_up"] = st["holds_up"]
        m["us_holds_used"] = st["holds_used"]
        m["us_flex"] = st["flex_plays"]
        m["stack_fights"] = m.get("stack_fights", 0)
        m["us_counters_cast"] = st["counters_cast"]
        m["op_counters_cast"] = s.op.stats["counters_cast"]
        m["result"] = "win" if s.op.life <= 0 < s.us.life else ("loss" if s.us.life <= 0 else "open")
        m["op_cmd_on_board"] = 1 if any(b["cmd"] for b in s.op.board) else 0
        m["us_creatures_killed_by_them"] = 0
        return m

    def snapshot(s, P, tag):
        pass

    def held(s, P):
        for k in P.hand:
            if "counter" in k["roles"] or ("removal" in k["roles"] and k["instant"]):
                r = castable(P, k, P.untapped, opp_turn=True)
                if r:
                    return True
        return False


STOLEN = dict(
    name="Stolen card",
    face="Stolen card",
    land=None,
    mdfc=None,
    types=("Sorcery",),
    mv=2,
    colors=(),
    roles=set(),
    kw=set(),
    instant=False,
    inst_sorc=True,
    creature=False,
    pw=False,
    legendary=False,
    g=99,
    pips=[],
    p=None,
    tough=None,
    sup=(),
)

_CACHE = {}


def card_for(name, ident):
    """A fresh copy of the tagged card, so two copies of one card are two objects."""
    if not name:
        return None
    key = (name, ident)
    if key not in _CACHE:
        _CACHE[key] = build_card(name, ident)
    return dict(_CACHE[key])


def instantiate(names, ident):
    return [card_for(n, ident) for n in names]


def play(
    us,
    opp,
    profile,
    seed,
    policy="greedy",
    turns=10,
    trace=False,
    adapt=False,
    expose_mv=3,
    hold_weight=1.0,
    opp_plan=False,
    plan_life=True,
    stack=True,
):
    g = Game(
        us,
        opp,
        profile,
        seed,
        policy=policy,
        trace=trace,
        turns=turns,
        adapt=adapt,
        hold_weight=hold_weight,
        opp_plan=opp_plan,
        plan_life=plan_life,
        stack=stack,
    )
    g.expose_mv = expose_mv
    m = g.run()
    m["opp_list"] = g.opp_list_id
    return (m, g.log) if trace else m


def summarise(rows, commander_format=True, goldfish=False):
    n = len(rows)
    if not n:
        return {"games": 0}
    pct = lambda f: round(100 * sum(1 for r in rows if f(r)) / n, 1)
    avg = lambda f: round(statistics.mean(f(r) for r in rows), 2)
    out = {"games": n, "mulligan %": pct(lambda r: r["kept_us"] < 7)}
    for t in (1, 2, 3, 4, 5):
        out[f"land drop {t} by turn {t} %"] = pct(lambda r, t=t: r.get(f"lands_t{t}", 0) >= t)
    out["threat down by our T3 %"] = pct(lambda r: r.get("threat_turn", 99) <= 3)
    out["threat down by our T5 %"] = pct(lambda r: r.get("threat_turn", 99) <= 5)
    if commander_format:
        ct = lambda r: r.get("us_cmd_resolved_turn", 99)
        for t in (3, 4, 5, 6, 7):
            out[f"our commander resolved by T{t} %"] = pct(lambda r, t=t: ct(r) <= t)
    if goldfish:
        return out
    out.update(
        {
            "we win by the last turn %": pct(lambda r: r["result"] == "win"),
            "they win by the last turn %": pct(lambda r: r["result"] == "loss"),
            "still going %": pct(lambda r: r["result"] == "open"),
            "turns from T4 with a threat down": avg(lambda r: r.get("thr_turns", 0)),
            "turns from T4 with a threat down AND an answer up": avg(lambda r: r.get("ctl_turns", 0)),
            "our removal and sweepers used": avg(lambda r: r["us_removal"]),
            "our counters used": avg(lambda r: r["us_counters"]),
            "their removal used": avg(lambda r: r["op_removal"]),
            "their counters used": avg(lambda r: r["op_counters"]),
            "mana left up per turn": avg(lambda r: r.get("us_mana_left", 0)),
            "turns ending with an answer up": avg(lambda r: r.get("us_holds_up", 0)),
            "of those, the answer got used": avg(lambda r: r.get("us_holds_used", 0)),
            "flash plays at their end step": avg(lambda r: r.get("us_flex", 0)),
            "spells fought over on the stack": avg(lambda r: r.get("stack_fights", 0)),
            "counters we cast (any target)": avg(lambda r: r.get("us_counters_cast", 0)),
        }
    )
    if commander_format:
        cast = [r for r in rows if r["answer_up_vs_cmd"] is not None]
        out.update(
            {
                "their commander resolved by T3 %": pct(lambda r: r["op_cmd_resolved_by_t3"]),
                "their commander resolved by T4 %": pct(lambda r: r["op_cmd_resolved_by_t4"]),
                "we countered their commander %": pct(lambda r: r["op_cmd_countered"]),
                "answer up when they first cast it %": (
                    round(100 * sum(r["answer_up_vs_cmd"] for r in cast) / len(cast), 1) if cast else None
                ),
                "their commander on board at the end %": pct(lambda r: r["op_cmd_on_board"]),
            }
        )
    opened = [r for r in rows if r["result"] == "open"]
    out["open games: ahead on board %"] = (
        round(100 * sum(1 for r in opened if r["us_board"] > r["op_board"]) / len(opened), 1) if opened else None
    )
    return out
