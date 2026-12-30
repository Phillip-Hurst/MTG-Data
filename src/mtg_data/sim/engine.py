"""
The game engine behind deck-sim: card tagging from MTGJSON oracle text, and a
two-player game with a response window, removal, sweepers and simple combat.

Built 2026-12-18 for a Duel Commander list and generalised the same day to any
two-player constructed format through a rules profile (formats.py). Every
behaviour here is a heuristic. The numbers it produces compare one list or
policy against another; they do not predict match results.
"""

import collections
import functools
import itertools
import random
import re
import statistics
import types

from mtg_data.sim import attacks, combos, mechanics, signatures, standard, standard_cards, staples, strategy, tricks
from mtg_data.sim import forge as forgemod

DB = {}  # card name -> MTGJSON atomic faces; set with set_db()


LOADED = [None, None]  # the db and the scripts in use, as they were passed in


def set_db(db):
    DB.clear()
    DB.update(db)
    LOADED[0] = db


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


HALF = "CL"  # Delighted Halfling: colourless, or any colour for a legendary spell (castable)
VIVI = "V"  # mana from Vivi Ornitier's ability: blue or red, this main phase only
TREASURE = "WUBRG%*"  # mana a Treasure token makes: the token is sacrificed when it's spent (Standard.sync_treasure)
IS, CREATURE = True, "creature"  # what a payment is for, where a source cares: can_pay's inst_sorc


def src_cols(s, inst_sorc):
    """The colours a source can make. "*" marks mana that is used once (a Treasure, Lotus Petal), "~" mana that
    empties this turn (a ritual), "-" a land that costs 1 life when its mana pays for a colour (Adarkar Wastes), and
    "=" one that always costs 1 (Mana Confluence)."""
    s = s.partition(":")[0].rstrip("*~-=%")  # what follows ":" is the creature type a Cavern named (tribe_ok)
    if s == HALF:
        return "C"
    if s[:1] == "H":  # colours for instants and sorceries, colourless for the rest (Great Hall of the Biblioplex)
        return (s[1:] or "UBR") if inst_sorc is IS else "C"
    if s[:1] == "K":  # colours for creature spells (Cavern of Souls)
        return s[1:] if inst_sorc == CREATURE else "C"
    if s[-1:] == "!":  # only for instants and sorceries (Tablet of Discovery): usable() keeps it from the rest
        return s[:-1]
    if s == VIVI:
        return "UR"
    return s


def usable(sources, inst_sorc):
    """Which sources may pay at all: mana for instants and sorceries only pays for nothing else."""
    if inst_sorc is IS or not any(x[-1:] == "!" for x in sources):
        return None
    return tuple(i for i, x in enumerate(sources) if x[-1:] != "!")


@functools.lru_cache(maxsize=65536)
def _picks(sources, tot):
    """The ways to pick tot of the sources, one for each set of colours (two Islands are the same pick), in the
    order itertools.combinations would first reach them."""
    groups = {}
    for i, x in enumerate(sources):
        groups.setdefault(x, []).append(i)
    picks = [()]
    for idx in groups.values():
        picks = [p + tuple(idx[:k]) for p in picks for k in range(min(len(idx), tot - len(p)) + 1)]
    return sorted(tuple(sorted(p)) for p in picks if len(p) == tot)


def land_life(sources, combo, use, inst_sorc):
    """The least life the lands in combo cost when they pay for the pips in use."""
    n = sum(sources[i][-1:] == "=" for i in combo)
    ping = [i for i in combo if sources[i][-1:] == "-"]
    if not ping:
        return n
    cols = [src_cols(sources[i], inst_sorc) for i in combo]
    for k in range(len(ping)):  # k of them pay for a colour, the rest for generic mana
        for hurt in itertools.combinations(ping, k):
            if assign(use, ["C" if i in ping and i not in hurt else c for i, c in zip(combo, cols, strict=True)]):
                return n + k
    return n + len(ping)


def left_colours(sources, combo):
    return len(set("".join(s for i, s in enumerate(sources) if i not in combo)) - set("C-="))


@functools.lru_cache(maxsize=262144)
def _can_pay(sources, generic, pips, inst_sorc, can_lose, cap=4):
    """cap: the most life the lands may cost."""
    hurts = any(s[-1:] in ("-", "=") for s in sources)
    phy = [p for p in pips if p.endswith("/P")]
    hard = [p for p in pips if not p.endswith("/P")]
    n = len(sources)
    for nlife in range(0, len(phy) + 1):
        if nlife and not can_lose:
            break
        use = hard + [p.split("/")[0] for p in phy[nlife:]]
        tot = generic + len(use)
        if tot > n:
            continue
        best = None
        for combo in _picks(sources, tot):
            if assign(use, [src_cols(sources[i], inst_sorc) for i in combo]):
                sc = left_colours(sources, combo)
                pain = land_life(sources, combo, use, inst_sorc) if hurts else 0
                if pain > cap:
                    continue
                sc -= pain * (1.2 if can_lose else 3)
                if best is None or sc > best[0]:
                    best = (sc, combo, pain)
                if sc >= 3:
                    break
        if best:
            return best[1], nlife * 2 + best[2]
    return None


def can_pay(sources, generic, pips, inst_sorc, life=20, life_floor=5, prefer=None):
    """(indexes of the sources that pay, life paid), or None. The payment leaves the most colours untapped;
    with prefer (a test on what's left), one that passes it comes first."""
    sources, pips = tuple(sources), tuple(pips)
    cap = max(0, min(4, life - 1))
    inst_sorc = inst_sorc if inst_sorc == CREATURE else bool(inst_sorc)
    ok = usable(sources, inst_sorc)
    if ok is not None:
        r = can_pay([sources[i] for i in ok], generic, pips, inst_sorc, life, life_floor, prefer)
        return (tuple(ok[i] for i in r[0]), r[1]) if r else None
    if prefer is None:
        return _can_pay(sources, generic, pips, inst_sorc, life > life_floor, cap)
    hurts = any(s[-1:] in ("-", "=") for s in sources)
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
        for combo in _picks(sources, tot):
            if assign(use, [src_cols(sources[i], inst_sorc) for i in combo]):
                pain = land_life(sources, combo, use, inst_sorc) if hurts else 0
                if pain > cap:
                    continue
                if prefer(spend(sources, combo)):
                    best = (99, combo, pain)
                    break
                sc = left_colours(sources, combo) - pain
                if best is None or sc > best[0]:
                    best = (sc, combo, pain)
        if best:
            return best[1], nlife * 2 + best[2]
    return None


def spend(sources, combo):
    return [s for i, s in enumerate(sources) if i not in combo]


def kind_of(c):
    """What paying for spell c counts as, for sources that care."""
    return IS if c["inst_sorc"] else CREATURE if c["creature"] else False


def parse_cost(mc):
    g, pips = 0, []
    for s in re.findall(r"\{([^}]+)\}", mc or ""):
        if s.isdigit():
            g += int(s)
        elif s == "S":
            g += 1  # snow mana, from the snow-covered lands of the lists that play it
        elif s in ("X", "Y"):
            pass
        else:
            pips.append(s)
    return g, pips


# ------------------------------------------------------------------ card model
def clean(text):  # drop reminder text
    return re.sub(r"\([^)]*\)", "", text or "")


LAND_KW = {
    "Flying",
    "Trample",
    "Haste",
    "Vigilance",
    "Menace",
    "Lifelink",
    "Deathtouch",
    "First strike",
    "Double strike",
}


def land_info(f, ident):
    t = clean(f.get("text", ""))
    cols = set()
    for sub in f.get("subtypes", []):
        if sub in BASIC:
            cols.add(BASIC[sub])
    restricted_any = creature_any = False
    free = [ln for ln in t.split("\n") if not re.match(r"[^:]*(?:Sacrifice a|\{1\}[^:]*: Add (?:one|\{\w\}\.))", ln)]
    for clause in re.findall(r"Add ([^.]*)", "\n".join(free)):  # Lazotep Quarry's colours cost a creature
        if "any color" in clause or "any type" in clause:
            only = re.search(r"Spend this mana only (?:to cast|on) ([^.]*)", t)
            if only and "creature" in only.group(1) and "instant" not in only.group(1):
                creature_any = True
            elif only and "instant" in only.group(1):
                restricted_any = True
            else:
                cols |= set(ident)
        cols |= set(re.findall(r"\{([WUBRGC])\}", clause))
    info = dict(
        c="".join(sorted(cols)) or "C", t=tuple(s for s in f.get("subtypes", []) if s in BASIC), e="untapped", n=1
    )
    if "choose a basic land type" in t and "is the chosen type" in t:
        info["c"], info["chooses"] = "".join(sorted(ident)) or "C", True  # Multiversal Passage: Game.choose_basic
    m = re.search(r"Add \{(\w)\}\.\s*\{T\}: Add \{\w\}\. Activate only if you control an? (\w+) or an? (\w+)\.", t)
    if m:
        info["verge"] = (m.group(1), (m.group(2), m.group(3)))  # Floodfarm Verge: one colour until there's a type to go with it
    if restricted_any:
        info["c"] = "H" + "".join(sorted(set(ident)))
    if creature_any:
        info["c"] = "K" + "".join(sorted(set(ident)))  # Cavern of Souls
        info["names_type"] = "chosen type" in t
    m = re.search(r"Add \{([WUBRG])\}\. Spend this mana only to cast a creature spell", t)
    if m:
        info["c"] = "K" + m.group(1)  # Rockface Village
    if re.search(r"Add \{C\}\{C\}", t) and "When you play another land, sacrifice this land" in t:
        info["n"], info["add"], info["traitor"] = 2, ("C", "C"), True  # City of Traitors
    for basic, col in BASIC.items():
        if f"Each land is a {basic} in addition" in t:
            info["c"], info["t"], info["blanket"] = col, (basic,), (basic, col)  # Urborg, Yavimaya
    if re.search(
        r"\{T\}, Pay 1 life: Add|deals 1 damage to you|becomes tapped, it deals 1 damage to you|\{T\}: Add [^.]*\. You lose 1 life",
        t,
    ):
        info["hurts"] = "-" if re.search(r"\{T\}: Add \{C\}\.", t) else "="  # a painland's colourless mana is free
    if re.search(r"^\{T\}: Add \{C\}\{C\}\.(?! (?:Spend|Activate))", t, re.M):
        info["add"] = ("C", "C")
        if "deals 2 damage to you" in t:
            info["add"] = ("C=", "C=")  # Ancient Tomb
    if "surveil 1" in t and "enters, surveil" in t:
        info["surveil"] = True
    if "enters, scry 1" in t:
        info["scry"] = True
    if "enters untapped, choose one" in t:  # Quark's Bar and its cycle
        m = re.search(r"deals (\d) damage to each opponent|gain (\d) life", t)
        info["perk"] = ("burn", int(m.group(1))) if m and m.group(1) else ("gain", int(m.group(2))) if m else ("surveil", 1)
    if "Add {C}{C}. Activate only if you control five or more lands" in t:
        info["temple"] = True  # Temple of the False God
    if "luck counter" in t:
        info["caverns"] = True  # Gemstone Caverns
    if (f.get("faceName") or f.get("name")) == "Urza's Saga":
        info["saga"] = True
    m = re.search(
        r"((?:\{[^}]+\})+): (?:Until end of turn, )?this land becomes an? (\d+)/(\d+) [^.]*?creature(?: with ([^.\"]*))?",
        t,
        re.I,
    )
    if m and "T" not in m.group(1):
        kws = {w.strip().capitalize() for w in re.split(r",| and |until end of turn", m.group(4) or "") if w.strip()}
        info["manland"] = (m.group(1), int(m.group(2)), int(m.group(3)), tuple(sorted(kws & LAND_KW)))
    m = re.search(r"[Ss]earch your library for (?:an? )(basic [^.]*?) card, put it onto the battlefield( tapped)?", t)
    m = m or re.search(r"Search your library for an? ([^.]*?) card[^.]*put it onto the battlefield( tapped)?", t)
    dear = m and re.search(r"\{[2-9]\}[^\n]*$", t[: m.start()])  # Urza's Cave: {3} to use, so it's played for its mana
    # Urza's Saga finds an artifact: not a fetch land either
    if m and not dear and re.search(r"\bbasic\b|\bland\b|" + "|".join(BASIC), m.group(1)):
        words = m.group(1)
        info["fetch"] = tuple(b for b in BASIC if b in words) or tuple(BASIC)
        info["basic_only"] = "basic" in words
        info["fetch_tapped"] = bool(m.group(2))
        if "if you control four or more lands, untap that land" in t:
            info["fetch_wakes"] = 4  # Fabled Passage
        if "behold an Elf. If you do, untap that land" in t:
            info["fetch_wakes"] = "Elf"  # Elven Passage
        info["fetch_life"] = 1 if "Pay 1 life" in t else -1 if "you gain 1 life" in t else 0  # Evolving Wilds: free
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


def face_keywords(f):
    """The face's own keywords. MTGJSON lists a double-faced card's keywords on both faces, so Gwen Stacy would get
    Ghost-Spider's flying and haste: keep a keyword only if this face's text has it."""
    text = f.get("text") or ""
    return {k for k in (f.get("keywords") or []) if re.search(rf"(?<![\w-]){re.escape(k)}(?![\w-])", text, re.I)}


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
        kw=face_keywords(f),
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
        m = re.search(r"^Cycling ((?:\{\w+\})+)", clean(f.get("text", "")), re.M)
        if m:
            c["cycling"] = (0, parse_cost(m.group(1)))  # Forgotten Cave
        face = forge_face(name, c["face"]) if any(x.get("manland") for x in c["land"]) else None
        if face is not None:  # Restless Reef: "whenever this land attacks"
            attack = forgemod.translate(face, dict(c, text="", inst_sorc=False, creature=False, pw=False)).rules.get("attack")
            if attack:
                AUTO[c["face"]] = {"attack": attack}
        return c
    if land_faces and f.get("layout") == "modal_dfc":
        c["mdfc"] = land_info(land_faces[0], ident)
    t = clean(f.get("text", ""))
    c["text"] = t
    c["g"], c["pips"] = parse_cost(f.get("manaCost", ""))
    if not f.get("manaCost"):
        c["no_cost"] = True  # CR 202.1b: a card with no mana cost can't be cast by paying it
        m = re.search(r"As long as you've discarded a card this turn, you may pay (\{[^.]+\}) to cast this spell", t)
        if m:
            c["discard_cost"] = parse_cost(m.group(1))  # Asmoranomardicadaistinaculdacar
    if "As an additional cost to cast this spell, pay X life" in t:
        c["x_life"] = True  # Fire Covenant, Vicious Rivalry
    m = re.search(r"As an additional cost to cast this spell, exile (\w+) cards from your graveyard", t)
    if m and m.group(1) in WORDN:
        c["gy_cost"] = WORDN[m.group(1)]  # Abhorrent Oculus
    if "you may discard a land card instead" in t:
        c["mox_diamond"] = True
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
    c["loyalty"] = num(f.get("loyalty"))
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
    # printed protection (CR 702.16): can't be blocked by, targeted by, dealt damage by, or enchanted/equipped by
    # what it's protected from. True-Name Nemesis is protected from the opponent; Progenitus from everything.
    pro = set()
    for m in re.finditer(r"(?:^|\n)(?:[^\n]*?)[Pp]rotection from ([^\n.(]+)", t):
        what = m.group(1).lower()
        if "the chosen player" in what or "each opponent" in what:
            pro.add("player")
        if "everything" in what:
            pro.add("all")
        if "multicolored" in what:
            pro.add("multi")
        for word, col in (("white", "W"), ("blue", "U"), ("black", "B"), ("red", "R"), ("green", "G")):
            if re.search(rf"\b{word}\b", what):
                pro.add(col)
    grants = re.search(r"(?:creatures?|permanents?|it|they)[^.\n]*\b(?:gain|gains|have) protection", t)
    if c["creature"] and pro and not grants:
        c["pro_static"] = frozenset(pro)
    if re.search(r"(?:^|\n)Shroud\b", t):
        c["shroud"] = True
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
        if m.group(2) in ("creature or planeswalker", "nonland permanent", "permanent"):
            rm["pw"] = True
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
        if re.search(r"^Exile target creature you control, then return it to the battlefield", t, re.M):
            pr["phase_one"] = True  # gone and back as a new object: the removal fizzles (Ephemerate)
            pr["blink"] = True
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
    # Arcum's Astrolabe puts in what it takes out, and Paradise Mantle gives the ability to a creature
    taps = re.findall(r"(?m)^(?:[\w' ]+ \u2014 )?(?:\{(\d+)\}, )?\{T\}: Add ([^.]*)", t)
    if any(max(1, made.count("{")) > int(cost or 0) for cost, made in taps):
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
    m = re.search(r"^Affinity for (\w+?)s?\b", t, re.M)  # the card data says only "Affinity"
    if m:
        c["reduce"] = ("1", f"for each {m.group(1)} you control")
    if c["types"] == ("Enchantment",) and "leaves the battlefield, that creature's controller sacrifices it" in t:
        m = re.search(r"Enchanted creature gets ([+-]\d+)/([+-]\d+)", t)
        c["tether"] = (int(m.group(1)), int(m.group(2))) if m else (0, 0)  # Animate Dead, Necromancy
    if re.search(r"When [^.]* enters, attach it to target creature you control", t):
        c["self_attach"] = True
    m = re.search(r"Equipped creature [^.]*protection from ([^.]*)", t)
    if m:
        c["pro_equip"] = frozenset(v for k, v in forgemod.COLOR.items() if k.lower() in m.group(1))
    if "sacrifice it unless it escaped" in t:
        c["sac_unless_escaped"] = True
    if c["face"] == "Collective Brutality":
        c["roles"] = {"discard"}
        c.pop("removal", None)
        c["brutality"] = True
    if c["creature"] or c["pw"] or (not c["roles"] and not c["inst_sorc"]):
        c["roles"].add("threat")
    if (c["face"] not in SPECIAL or c["face"] in FORGE_SPECIAL) and not (
        {c["face"], name} & named_in_engine() - NOT_CARDS
    ):
        face = forge_face(name, c["face"])
        if face is not None:
            apply_forge(c, face)
    c.update(mechanics.PLANS.get(c["face"], {}))
    if c.get("tether") and c.get("forge"):  # Mechanics.tether plays the Aura half
        done = {"api:Animate", "api:Attach", "api:DelayedTrigger", "trig:ChangesZone", "static:Continuous"}
        c["forge_unsupported"] = tuple(x for x in c["forge_unsupported"] if x not in done)
    if c["face"] in combos.CLAIMS and c.get("forge"):  # what the combo code plays, beyond the script's own blocks
        c["forge_unsupported"] = combos.CLAIMS[c["face"]]
    if c["face"] in staples.CARDS:
        staples.set_up(c, AUTO.setdefault(c["face"], {}))
    if "{X}" in (f.get("manaCost") or "") and c["creature"] and not c.get("x_creature"):
        c["x_etb"] = True
    if c.get("forge"):
        blind = {
            x
            for flt in forgemod.filters_in((AUTO.get(c["face"], {}), c.get("removal"), c.get("counter")))
            for x in flt.unreadable()
        }
        c["forge_unsupported"] = tuple(c["forge_unsupported"]) + tuple("filter:" + x for x in sorted(blind))
    if f.get("layout") == "adventure" and len(faces) > 1:
        other_half(name, faces[1])
        half = c["adventure_face"] = build_card(faces[1]["faceName"], ident)
        if "removal" in half["roles"] and not c.get("adventure_atoms"):
            c["adventure"] = half
    if f.get("layout") == "prepare" and len(faces) > 1:  # Strixhaven: a creature that casts a copy of its spell
        other_half(name, faces[1])
        c["prepare"] = build_card(faces[1]["faceName"], ident)
    return c


def counter_dest(k):
    """Where a spell countered by k goes: 'hand' (Remand), 'top' (Memory Lapse), 'exile', 'bottom', or None for
    the graveyard. Forge's Destination$ sets it; Reprieve and Subtlety are hand-coded."""
    alts = (k.get("counter") or {}).get("alts", ())
    if k["face"] == "Reprieve" or any(a.get("remand") for a in alts):
        return "hand"
    if k["face"] == "Subtlety":
        return "top"
    return next((a["dest"] for a in alts if a.get("dest")), None)


def counter_rider(k):
    """What a counter does besides countering, as atoms: Remand's draw, Strix Serenade's Bird for the spell's
    controller. Played for the counter's controller, with the countered spell's controller as the opponent."""
    if k["face"] == "Reprieve":
        return [("draw", 1)]
    return [a for a in AUTO.get(k["face"], {}).get("spell", ()) if a[0] != "counter_mode"]


OVR = {
    "Reprieve": dict(counter={}, roles={"counter"}),
    "Extinction Event": dict(roles={"sweeper"}),
    "Galvanic Discharge": dict(removal=dict(kind="damage", n=3), roles={"removal"}),
    "March of Otherworldly Light": dict(removal=dict(kind="exile"), roles={"removal"}, x_mv=True),
    "Wrath of the Skies": dict(roles={"sweeper"}),
    "Dreams of Steel and Oil": dict(
        discard="choose", discard_filter="ac", discard_exile=True, gy_exile="ac", roles={"discard"}
    ),
    "Pyroblast": dict(removal=dict(kind="destroy", color="U"), roles={"removal"}),
}


def kw_has(b, k):
    """Does board entry (or card) b have keyword k? Case-blind: MTGJSON writes "First strike", Forge
    "First Strike"."""
    return any(x in b["kw"] for x in _spellings(k))


@functools.lru_cache(maxsize=256)
def _spellings(k):
    return tuple({k, k.lower(), k.capitalize(), k.title()})


def protected_from(b, src):
    """Does protection on board entry b, printed or from an Aura, stop source card src (controlled by b's
    opponent)?"""
    worn_by = b.get("equips")
    if worn_by and any(set(src.get("colors") or ()) & e["card"].get("pro_equip", frozenset()) for e in worn_by):
        return True  # Sword of Fire and Ice
    worn = b.get("aura_pro")
    if worn and ("creatures" in worn and src.get("creature") or set(src.get("colors") or ()) & worn):
        return True
    pro = (b.get("card") or {}).get("pro_static")
    if not pro or b.get("blank"):
        return False
    if "player" in pro or "all" in pro:
        return True
    cols = set(src.get("colors") or ())
    return bool(cols & pro) or ("multi" in pro and len(cols) > 1)


def exchange(a, b):
    """Attacker a blocked by b, by the combat damage rules (CR 510): a first-strike step when either has first
    strike or double strike, then the regular step; deathtouch makes any damage lethal; indestructible
    survives lethal damage; trample assigns lethal to the blocker and the rest to the player.
    Returns (a dies, b dies, trample damage to the player, damage a dealt, damage b dealt)."""
    fa = kw_has(a, "first strike") or kw_has(a, "double strike")
    fb = kw_has(b, "first strike") or kw_has(b, "double strike")
    a_alive = b_alive = True
    on_a = on_b = 0
    dt_a = dt_b = False  # took deathtouch damage
    through = dealt_a = dealt_b = 0
    for step in ("first", "regular"):
        a_hits = a_alive and (fa if step == "first" else (not fa or kw_has(a, "double strike")))
        b_hits = b_alive and (fb if step == "first" else (not fb or kw_has(b, "double strike")))
        pa = 0 if protected_from(b, a.get("card") or {}) else max(0, a["p"])  # protection prevents the damage
        pb = 0 if protected_from(a, b.get("card") or {}) else max(0, b["p"])
        if a_hits and pa:
            if b_alive:
                need = 1 if kw_has(a, "deathtouch") else max(0, b["t"] - on_b)
                to_b = min(pa, need) if kw_has(a, "trample") else pa
                on_b += to_b
                dt_b = dt_b or (to_b > 0 and kw_has(a, "deathtouch"))
                extra = pa - to_b if kw_has(a, "trample") else 0
            else:
                to_b, extra = 0, (pa if kw_has(a, "trample") else 0)  # its blocker is gone: only trample gets through
            through += extra
            dealt_a += to_b + extra
        if b_hits and pb:
            on_a += pb
            dt_a = dt_a or kw_has(b, "deathtouch")
            dealt_b += pb
        if b_alive and not kw_has(b, "indestructible") and (on_b >= b["t"] or dt_b):
            b_alive = False
        if a_alive and not kw_has(a, "indestructible") and (on_a >= a["t"] or dt_a):
            a_alive = False
    return not a_alive, not b_alive, through, dealt_a, dealt_b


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
    v += auto_value(c)
    if cmd:
        v += 3
    return v


def board_worth(b):
    """What a permanent on the battlefield is worth now: a token its body, a card its threat_value and what it has grown by
    since it entered (counters, Auras, Equipment)."""
    c = b["card"]
    if b.get("token") and c["creature"]:
        return b["p"] + 0.5 * b["t"] + bool(b["kw"] & {"Flying", "Deathtouch", "Hexproof"}) + min(3.0, auto_value(c))
    v = threat_value(c, b.get("cmd"))
    if c["creature"] and c.get("p") is not None and c.get("tough") is not None:
        v += max(-2.0, b["p"] - c["p"] + 0.5 * (b["t"] - c["tough"]))
    return v


# ---------------------------------------------------------------- overrides (hand-checked)
SPECIAL = {
    "Uro, Titan of Nature's Wrath": dict(etb_draw=1, etb_life=3, etb_land=True, sac_unless_escaped=True),
    "Aragorn, King of Gondor": dict(monarch=True),
    "Slimefoot and Squee": dict(
        etb_token=(1, 1, (), "Saproling", ("G",)), attack_token=(1, 1, (), "Saproling", ("G",))
    ),
    "Cloud, Midgar Mercenary": dict(etb_tutor_sub="Equipment"),  # enters: search for an Equipment card
    "Terra, Magical Adept": dict(etb_mill=5, mill_take="Enchantment"),  # mill five, an enchantment to hand
    "Atraxa, Grand Unifier": dict(atraxa=True),  # enters: reveal ten, one card of each card type to hand
    "Deadpool, Trading Card": dict(upkeep_loss=3),
    "Phelia, Exuberant Shepherd": dict(phelia=True),  # attacks: exile a nonland permanent until the end step
    "Kefka, Court Mage": dict(kefka=True),
    "Faerie Mastermind": dict(mastermind=True),
    "Malcolm, Alluring Scoundrel": dict(hit_loot=True),
    "Dark Matter Manipulator": dict(etb_mill=3, gy_power=True),
    "Vivi's Persistence": dict(ping_token=True),
    "Overlord of the Balemurk": dict(balemurk=True),
    "Doctor Doom, Unrivaled": dict(tap_draw=1),
    "Fable of the Mirror-Breaker": dict(etb_token=(2, 2, (), "Goblin Shaman", ("R",))),
    "Orcish Bowmasters": dict(bowmasters=True),  # enters, and their extra draws: 1 damage, then amass Orcs 1
    "Psychic Frog": dict(hit_draw=1),
    "Norman Osborn": dict(unblockable=True, hit_connive=True, transform_cost=(1, ["U", "B", "R"])),
    "Green Goblin": dict(goblin_formula=True),
    "Detective's Phoenix": dict(bestow=2),
    "Pyrogoyf": dict(goyf="all", etb_ping="power"),
    "Barrowgoyf": dict(goyf="all"),
    "Nethergoyf": dict(goyf="own"),
    "Sheoldred, the Apocalypse": dict(drain_on_draw=2),
    "Brazen Borrower": dict(blocks_fliers_only=True),  # Petty Theft, its adventure, isn't played
    "Grief": dict(etb_discard=True),
    "Deceit": dict(etb_discard=True),
    "Tishana's Tidebinder": dict(trigger_counter=True),
    "The Soul Stone": dict(ramp="B"),
    "Snapcaster Mage": dict(),
    "Kiora, the Rising Tide": dict(etb_draw=2, etb_discard_self=2),
    "Fury": dict(removal=dict(kind="damage", n=4, divided=True)),  # 4 divided among creatures and planeswalkers
    "Chaos Defiler": dict(chaos=True),  # enters or dies: destroy a nonland permanent of the opponent's (1v1: our pick)
    "The Wondrous Wasp": dict(wasp=True),  # enters: tap a creature; it loses all abilities while the Wasp stays
    "Subtlety": dict(),
}


NOT_CARDS = {"Flash", "Lifelink", "Sacrifice", "Vigilance"}  # words here, and cards too: those cards aren't hand-coded

# Card abilities from Forge's scripts (forge.py), by face, for cards the engine doesn't name.
AUTO = {}
FORGE = {}  # card name -> Forge faces, set by set_forge()
FORGE_SPECIAL = set()  # faces whose SPECIAL entry came from Forge, not from the table below
TAGGER_EFFECTS = (
    "removal", "counter", "draw", "look", "discard", "discard_filter", "discard_exile", "gy_exile",
    "tutor",
)  # fmt: skip


def set_forge(scripts, types=None):
    """Use these Forge scripts ({name: faces}) for every card built from now on. types: every creature type, when
    scripts holds only the cards of one run."""
    FORGE.clear()
    FORGE.update(scripts or {})
    forgemod.set_types(forgemod.creature_types(scripts) if types is None else types)
    for f in FORGE_SPECIAL:
        SPECIAL.pop(f, None)
    FORGE_SPECIAL.clear()
    AUTO.clear()
    _CACHE.clear()
    LOADED[1] = scripts


def other_half(name, face):
    """Make the second face of card name (an adventure, a prepared spell) a card of its own, with its part of the script."""
    n = face["faceName"]
    DB.setdefault(n, [dict(face, name=n, layout="normal")])
    script = next((f for f in FORGE.get(name) or FORGE.get(name.split(" // ")[0]) or () if f["name"] == n), None)
    if script is not None:
        FORGE.setdefault(n, [script])


def forge_face(name, face_name):
    faces = FORGE.get(name) or FORGE.get(face_name) or FORGE.get(name.split(" // ")[0])
    if not faces:
        return None
    return next((f for f in faces if f["name"] == face_name), faces[0])


def apply_forge(c, face):
    """Forge's reading of a card replaces the oracle tagger's effects. Costs stay the tagger's."""
    tr = forgemod.translate(face, c)
    for k in TAGGER_EFFECTS:
        c.pop(k, None)
    c["roles"] -= {"removal", "counter", "draw", "discard", "sweeper", "reanimate", "silence", "modal"}
    c.update({k: v for k, v in tr.fields.items() if k != "protect"})
    if tr.fields.get("protect"):
        c["protect"] = {**c.get("protect", {}), **tr.fields["protect"]}
        c["roles"].add("protect")
    rules = tr.rules
    modes = [m for m in rules.get("modes") or [] if m]
    kinds = {a[0] for a in rules.get("spell", [])} | {a[0] for m in modes for a in m}
    if c.get("counter"):
        c["roles"].add("counter")
    if modes:
        c["modes"] = True
        best = [a[1] for m in modes for a in m if a[0] == "removal"]
        best += [dict(kind="damage", n=a[1], flt=a[2]) for m in modes for a in m if a[0] == "ping"]
        if best and not c.get("removal"):
            c["removal"] = best[0]  # so the removal windows know when it has a target
        if any(a[0] != "counter_mode" for m in modes for a in m) and not c["instant"]:
            c["roles"].add("modal")
    if c.get("removal") and c["inst_sorc"]:
        c["roles"].add("removal")
    first = (rules.get("etb") or [("",)])[0]
    if c["creature"] and c["instant"] and c.get("pitch") and first[0] == "removal" and not c.get("removal"):
        c["removal"] = first[1]  # Solitude: the removal window casts it, at instant speed
        c["roles"].add("removal")
        rules["etb"] = rules["etb"][1:]
    if "pump" in kinds and c["inst_sorc"] and not modes and "counters_all" not in kinds:
        c["roles"].add("pump")  # cast by go_for_lethal, never as an end-step play
    if kinds & {"draw", "dig", "tutor", "scry_like", "regrow", "entomb", "impulse"}:
        c["roles"].add("draw")
    if kinds & {"take_flt", "their_discard", "their_discard_random", "take_exile"}:
        c["roles"].add("discard")
        c["discard"] = "forge"  # proactive casting waits for cards in their hand
    if c.get("sweep"):
        c["roles"].add("sweeper")
    if kinds & {"reanimate", "exhume"}:
        c["roles"].add("reanimate")
    if "silence" in kinds:
        c["roles"].add("silence")
    if rules.get("etb") and any(a[0] == "reanimate" for a in rules["etb"]):
        c["roles"].add("reanimate")
    if c["inst_sorc"]:
        c["roles"].discard("threat")
    elif not c["roles"]:
        c["roles"].add("threat")
    if (
        c["instant"]
        and rules.get("spell")
        and not (c["roles"] & {"counter", "removal", "sweeper", "silence", "pump", "protect"})
    ):
        c["eot"] = not c.get("sac_cost")  # cast at their end step with mana left over
    for k in ("equip", "equip_token", "protector", "delve_counters"):
        if rules.get(k):
            c[k] = True
    if rules:
        AUTO[c["face"]] = rules
    if tr.special:
        SPECIAL[c["face"]] = tr.special
        FORGE_SPECIAL.add(c["face"])
    if tr.special.get("ramp"):
        c["ramp"] = tr.special["ramp"]
        c["roles"].add("ramp")
    elif c.get("ramp") and (c.get("one_shot") or c.get("hand_mana") or c.get("ritual")):
        c.pop("ramp")  # mana once, not every turn
        c["roles"].discard("ramp")
    if c.get("one_shot"):
        c["roles"] = (c["roles"] - {"threat"} if not c["creature"] else c["roles"]) | {"ramp"}
    if c.get("ritual"):
        c["roles"] = {"ritual"}
    if any(a[0] == "fleeting" for a in rules.get("spell", ())):
        c["fleeting"] = True  # cast on our own turn, before combat
        c.pop("eot", None)
    if rules.get("uncreature") and "Aura" in (c.get("sub") or ()):
        flt = forgemod.Filter("Creature")  # Swift Reconfiguration: a removal spell on their creature
        c["removal"] = dict(kind="uncreature", flt=flt)
        c["roles"].add("removal")
    c["forge"] = True
    c["forge_blocks"] = tuple(tr.blocks)
    c["forge_unsupported"] = tuple(tr.unsupported)
    c["forge_played"] = tr.played


_NAMED = None


def named_in_engine():
    """Every string literal in this file. A card named here is hand-coded, and its code wins over derived rules."""
    global _NAMED
    if _NAMED is None:
        import ast

        with open(__file__, encoding="utf-8") as fh:
            _NAMED = frozenset(
                n.value
                for n in ast.walk(ast.parse(fh.read()))
                if isinstance(n, ast.Constant) and isinstance(n.value, str)
            )
    return _NAMED


# What a permanent's repeating abilities are worth on top of its body, in threat_value units: the ones that win games by
# themselves count for more than the ones that trigger now and then
ENGINE_WHEN = {"landfall": 2.0, "combat": 2.0, "upkeep": 1.5, "end": 1.2, "attack": 1.0, "hit": 1.0, "attack_any": 1.0,
               "any_hit": 1.5, "life_gain": 1.5, "sacrificed": 1.0, "cast": 1.0, "cast_is": 1.0, "creature_in": 1.0}  # fmt: skip
ENGINE_CAP = 5.0


def auto_value(c):
    """What derived triggers add to a card's worth: about a point an effect, more for the ones that repeat."""
    au = AUTO.get(c["face"])
    if not au:
        return 0.0
    v = 0.0
    for k, atoms in au.items():
        if not isinstance(atoms, list):
            continue
        if k in ENGINE_WHEN:
            grows = any(a[0] in ("counters_all", "token", "double_counters") for a in atoms)
            v += ENGINE_WHEN[k] * min(2, len(atoms)) * (1.5 if grows else 1.0)
        else:
            v += min(3, len(atoms))
    return min(ENGINE_CAP, v)


def spell_value(c, from_cmd=False):
    """What a spell is worth stopping: the same value cast() hands the response window."""
    if "threat" in c["roles"] or from_cmd:
        return threat_value(c, from_cmd)
    return 4 if c["roles"] & {"discard", "removal"} else 2.5


# Turn planner constants (pacing "adaptive"). Heuristics, not measurements: hold_weight is the knob to sweep.
PLAN_TOP = 6  # spells considered each main phase, by priority
PLAN_MAX_CASTS = 3  # most spells in one plan
PLAN_CMD_P = 0.9  # chance an affordable commander gets cast next turn
PLAN_SAC_VALUE = 9.0  # paying Deadpool's {3} sacrifice: its 3-life upkeep drain, counted for 3 turns
PLAN_LIFE = 1.0  # scale on the life the opponent's next attack costs us
PLAN_LETHAL = 60.0  # a plan that lets their next attack kill us
LOYALTY_POINT = 1.0  # a planeswalker's loyalty point, in threat_value units
SCRY_KEEP = 4  # card_value a scried card needs to stay on top: a land we need, or about any spell
PLAN_BESTOW_VALUE = 4.0
STACK_MAX = (
    8  # objects on one stack before everyone is out of answers anyway  # +2/+2, flying and haste on our best creature
)
FLEX_FACES = ("Siphon Insight", "Sauron's Ransom", "Consult the Star Charts", "Vivi's Persistence")


# ------------------------------------------------------------------ player
def _second_person(verb):
    """'casts' -> 'cast', 'flashes' -> 'flash', 'has' -> 'have', 'is' -> 'are': the verb for 'You'."""
    irregular = {"is": "are", "has": "have", "does": "do", "was": "were"}
    if verb in irregular:
        return irregular[verb]
    if verb.endswith("ies") and len(verb) > 4:
        return verb[:-3] + "y"
    if verb.endswith(("shes", "ches", "sses", "xes", "zes")):
        return verb[:-2]
    if verb.endswith("s") and not verb.endswith("ss"):
        return verb[:-1]
    return verb


def _names(items):
    """A list of card names for the log. Names with commas in them ("Sephiroth, Fabled SOLDIER") are kept apart
    with semicolons: "Sephiroth, Fabled SOLDIER; Llanowar Elves and Arbor Elf" -> one name each."""
    items = [x for x in items if x]
    if len(items) <= 1:
        return "".join(items)
    sep = "; " if any("," in x for x in items) else ", "
    return sep.join(items[:-1]) + (" and " if len(items) == 2 or sep == ", " else "; and ") + items[-1]


def _how(mode):
    """How a spell was cast, for the log: '' for its mana cost."""
    return {
        "pitch": " (pitching a card)",
        "evoke": " (evoked)",
        "daze": " (returning an Island)",
        "alt": " (paying 4 life)",
        "gift": " (for free: the other player gains 3 life)",
        "halls": " (discarding a card to Dream Halls)",
        "impending": " (impending)",
        "prototype": " (prototype)",
        "warp": " (warp)",
        "flashback": " (flashback)",
        "cleave": " (cleaved)",
    }.get(mode, "")


def _face(b):
    """A permanent's name for the log: what's printed on it, and whose text it wears after Deadpool's swap."""
    c = b["card"]
    p = c
    while "_orig" in p:
        p = p["_orig"]
    if p is not c and p.get("face") != c.get("face") and c.get("face") not in ("Green Goblin",):
        return (
            f"{p.get('face')} (with {c.get('face')}'s text)"
            if "Deadpool" in (c.get("face") or "") or "Deadpool" in (p.get("face") or "")
            else c.get("face")
        )
    return c.get("face")


def _pt(b):
    """'Pyrogoyf (4/5)' for the log."""
    c = b["card"]
    name = "a token" if b.get("token") and c.get("face") in (None, "token") else _face(b)
    return f"{name} ({b['p']}/{b['t']})" if c.get("creature") else name


def _nth(n):
    return {0: "on top", 1: "second", 2: "third"}.get(n, f"{n + 1}th")


DEFERRED = {"combat", "damage", "life", "pay", "land"}  # lines told just before what they describe happens


# atoms that change a combat about to happen: a planeswalker using one goes in main phase 1
PANIC = 5.0  # Attacks.pain of an attack past which the blocks are worked out afresh, not patched

COMBAT_ATOMS = {
    "pump_all",
    "removal",
    "tap",
    "ping",
    "burn",
    "vanilla",
    "pump",
    "stun",
    "sweep",
    "sweep_dmg",
    "damage",
    "fight",
    "stun_two",
    "grow_all",
}


def sorcery_like(c):
    """A permanent with flash that's cast in our own main phase all the same: an Aura for our creature, a planeswalker."""
    return "Aura" in (c.get("sub") or ()) and not c.get("removal") or c["pw"]


class GameOver(Exception):
    """A player's life hit 0: the game ends there (CR 704.5a), mid-turn, not at the end of it."""


class Zone(list):
    """A hand, library, graveyard or exile. remove() takes out that very card: two copies of a basic land compare
    equal, and list.remove would take the first of them and leave the card in two zones."""

    def __contains__(self, card):
        return any(x is card for x in self)  # this copy, not one with the same text

    def remove(self, card):
        for i, x in enumerate(self):
            if x is card:
                del self[i]
                return
        list.remove(self, card)


def _zone(name):
    def get(s):
        return s.__dict__[name]

    def put(s, cards):
        s.__dict__[name] = cards if type(cards) is Zone else Zone(cards)

    return property(get, put)


class Player:
    hand, lib, gy, exile = (_zone("_" + z) for z in ("hand", "lib", "gy", "exile"))

    @property
    def life(s):
        return s._life

    @life.setter
    def life(s, v):
        old = getattr(s, "_life", v)
        s._life = v
        g = getattr(s, "game", None)
        if g is not None and v > old and g.live and g.no_gain():
            s._life = v = old
        if g is not None and v < old:
            s.lost_life_turn = g.turn_id  # Kaito's 0: "an opponent who lost life this turn"
            s.lost = (g.turn_id, old - v + (s.lost[1] if s.lost[0] == g.turn_id else 0))
        if g is not None and v != old and (g.trace or g.record):
            g.life_moved(s, v - old)
        if g is not None and v > old:
            s.gained = (g.turn_id, v - old + (s.gained[1] if s.gained[0] == g.turn_id else 0))
        if v <= 0 and g is not None and g.live:
            g.live = False
            raise GameOver(s.name)
        if g is not None and v < old and g.ruler is not None:
            g.life_lost(s, old - v)
        if g is not None and v > old and g.live:
            g.life_gained(s)

    def __init__(s, name, cards, commander, ident, rng, life=20, floor=5, tax=2):
        s.name = name
        s.ident = ident
        s.rng = rng
        s.floor = floor
        s.tax = tax
        s.lib = cards[:]
        s.had_library = bool(cards)  # a goldfish has none, and doesn't lose for it
        s.hand = []
        s.gy = []
        s.exile = []
        s.lands = []  # dict(info, ready_turn)
        s.rocks = []  # (colours, ready_turn)
        s.rock_cards = []  # the cards those rocks are, for the replay
        s.board = []  # creatures/permanents: dict(card, p, t, sick, kw, token, cmd)
        s.gained = (0, 0)  # (turn_id, life gained that turn): Ocelot Pride
        s.energy = 0
        s.foods = 0  # Food tokens
        s.lost = s.sacs = s.died = (0, 0)  # (turn_id, how much life, permanents sacrificed, creatures dead that turn)
        s.crime_turn = None  # turn_id of this player's last crime
        s.surge = None  # turn_id creatures entering get a counter and haste (The Naked Time)
        s.story = False  # an enduring story (storied): three artifacts, legendaries or Sagas, once
        s.free_equip = None  # turn_id of the free equip that goes with it
        s.flash_cmd = None  # turn_id this player kept mana to flash its commander in on the other turn
        s.draw_next = 0  # cards to draw at the next upkeep: Mishra's Bauble
        s.initiative = False
        s.dungeon = 0  # the next room of the Undercity (mechanics.DUNGEON)
        s.one_shot = []  # mana kept from turn to turn that is used once: Treasures, a Lotus Petal
        s.land_drops = (0, 0)  # (turn_id, lands played that turn)
        s.suspended = []  # [turn it's cast, card]
        s.discard_turn = None  # turn_id of this player's last discard
        s.ninjas = 0  # Kaito's emblems
        s.storm = False  # Ral's emblem
        s.paradigm = False  # Improvisation Capstone has resolved
        s.void = []  # this player's cards Dauthi Voidwalker exiled
        s.gy_spells = []  # the instants and sorceries put into the graveyard, to tell when one leaves (Murktide Regent)
        s.harnessed = None  # The Soul Stone, once harnessed
        s.tomb = 0  # rooms of the Tomb of Annihilation entered (Acererak)
        s.taxed = None  # the turn_ids on which this player's spells cost {1} more
        s.orb_left = 0  # land mana left untapped last turn, for Winter Orb
        s.combo_waits = set()  # turns a combo was held for a better moment
        s.cmd = commander
        s.cmd_zone = commander is not None
        s.cmd_casts = 0
        s.life = life
        s.turn = 0
        s.untapped = []
        s.monarch = False
        s.stats = collections.Counter()
        s.posture = "race"  # strategy.posture, chosen each turn
        s.waits = set()  # turns a cautious player held a castable threat back (keep_answer_up)
        s.told_hold = None
        s.want_fetch = None  # turn_id a fetch land is worth more than any other: two landfalls
        s.open_waits = set()  # turns a patient pilot held its key spell for open counter mana (Game.pilot)
        s.told_wait = None
        s.turn_draws = 0
        s.casts_turn = (0, 0)  # (turn_id, spells cast that turn), for "one spell each turn"
        s.noncre_turn = None  # turn_id of this player's last noncreature spell (Esper Sentinel)
        s.silenced = None  # turn_id this player can't cast spells (Silence)
        s.silence_used = None  # turn_id this player cast a Silence (one is enough)

    def draw(s, k=1, opp=None, step=False):
        """Draw k. step: the draw-step draw, which Orcish Bowmasters doesn't punish."""
        before = s.turn_draws
        drawn = 0
        g = getattr(s, "game", None)
        if k > 0 and len(s.hand) <= 1:  # Quantum Riddler: with one or fewer cards in hand, one more
            k += sum(AUTO.get(b["card"]["face"], {}).get("draw_extra", 0) for b in s.board)
        for _ in range(k):
            if s.lib:
                s.hand.append(s.lib.pop(0))
                s.turn_draws += 1
                drawn += 1
            elif s.had_library and g is not None and g.live:  # CR 704.5b
                g.tell(s, "draws from an empty library and", g.v(s, "loses"), "the game", kind="end")
                g.expect(s, -s.life)
                s.life = 0
        if drawn and g is not None and (g.trace or g.record):
            names = _names([c["face"] for c in s.hand[-drawn:]])
            why = "for the turn" if step else (f"({g._src})" if g._src else "")
            g.tell(s, "draws", names, why, kind="draw")
        if opp is not None and before < 2 <= s.turn_draws:
            for perm in list(opp.board):
                if SPECIAL.get(perm["card"]["face"], {}).get("mastermind"):
                    opp.draw(1, s)  # Faerie Mastermind: their second card each turn
        foe = opp if opp is not None else getattr(s, "foe", None)
        if not drawn:
            return
        if g is not None:
            g.drew(s, foe, drawn, before)
        # Sheoldred: its controller gains 2 for each card they draw; an opponent loses 2 for each card they draw
        for perm in s.board:
            d = (SPECIAL.get(perm["card"]["face"], {}).get("drain_on_draw") or 0) * drawn
            if d:
                if g is not None:
                    g.tell_card(s, perm["card"]["face"], "gains", g.obj(s), d, "life", kind="life")
                    g.expect(s, d)
                s.life += d
        if foe is None:
            return
        for perm in list(foe.board):
            d = (SPECIAL.get(perm["card"]["face"], {}).get("drain_on_draw") or 0) * drawn
            if d:
                if g is not None:
                    g.say(g.name_of(s), g.v(s, "loses"), d, f"life ({perm['card']['face']})", who=s, kind="life")
                    g.expect(s, -d)
                s.life -= d
            if SPECIAL.get(perm["card"]["face"], {}).get("bowmasters") and getattr(s, "game", None):
                for _ in range(drawn - (1 if step else 0)):
                    s.game.bowmasters(foe, s)

    def held(s):
        """The cards really in hand: the hand list also carries what P may cast from exile (warp, plot, "this turn")."""
        return [c for c in s.hand if c is not s.cmd and not c.get("warped") and c.get("until_eot") is None
                and c.get("plotted") is None]  # fmt: skip

    def land_mana(s):
        """What each untapped land makes: a colour string for each mana."""
        out = []
        rules = {a[0] for a, _b, _X in statics(s)} if s.board or getattr(s, "foe", None) else set()
        foe = getattr(s, "foe", None)
        extra = {
            l["info"]["blanket"][1] for X in (s, foe) if X is not None for l in X.lands if l["info"].get("blanket")
        }
        types = None
        for l in s.lands:
            if l["ready"] <= s.turn and l.get("earth") is None:  # an earthbent land makes its mana as a creature
                info = l["info"]
                if info.get("verge"):
                    types = s.land_types() if types is None else types
                    if not any(x in types for x in info["verge"][1]):
                        out.append(info["verge"][0])
                        continue
                if "moon" in rules and "Basic" not in l["card"]["sup"]:
                    out.append("R")  # Magus of the Moon
                elif info.get("add"):
                    out += list(info["add"])
                elif info.get("temple"):
                    out += ["C", "C"] if len(s.lands) >= 5 else []
                elif info.get("n", 1) == 2:
                    out += ["U", "B"] if info["c"] == "BU" else list(info["c"][:2])
                elif extra - set(info["c"]):
                    out.append("".join(sorted((set(info["c"]) | extra) - ({"C"} if info["c"] == "C" else set()))))
                else:
                    out.append(info["c"] + info.get("hurts", "") + (":" + info["tribe"] if info.get("tribe") else ""))
        return out

    def dork_mana(s, b):
        """What mana creature b makes when tapped: a colour string for each mana."""
        sp = SPECIAL.get(b["card"]["face"], {})
        g = getattr(s, "game", None)
        n, by = sp.get("ramp_n", 1) if b.get("earth") is None else 1, b.get("ramp_by") or sp.get("ramp_by")
        if by == "artifacts":  # Urza taps artifacts, his Construct too; mana rocks tap for their own
            return [b["ramp"]] * sum(1 for x in s.board if is_artifact(x["card"]) and not x.get("tapped"))
        if by == "colours":  # Bloom Tender
            return sorted({c for x in s.board for c in x["card"]["colors"]})
        if by == "others":  # Brigid, Doun's Mind
            n = sum(1 for x in s.board if x["card"]["creature"] and x is not b)
        elif by and g is not None:
            n = g.val(by, s, b["card"])
        elif sp.get("ramp_big") and g is not None and all(g.cond_ok(c, s, b) for c in sp["ramp_big"][0]):
            n = sp["ramp_big"][1]
        if any(AUTO.get(x["card"]["face"], {}).get("dork_bonus") for x in s.board):
            return [b["ramp"]] * n + ["G"] * (n > 0)
        return [b["ramp"]] * n

    def dorks(s):
        """Mana creatures that can make mana now: untapped, and here since our last turn began."""
        out = []
        for b in s.board:
            if b.get("ramp") and not b.get("tapped") and not b.get("phased"):
                by = SPECIAL.get(b["card"]["face"], {}).get("ramp_by")
                if b.get("sick") and b["card"]["creature"] and by != "artifacts":
                    continue
                if AUTO.get(b["card"]["face"], {}).get("needs_forest") and "Forest" not in s.land_types():
                    continue
                out.append(b)
        needy = [b for b in out if AUTO.get(b["card"]["face"], {}).get("needs_other")]
        if needy:  # Gene Pollinator taps something else too: a creature that just came in, an artifact token, an enchantment
            spare = sum(1 for b in s.board if not b.get("tapped") and not b.get("phased") and b.get("trinket") != "Treasure"
                        and (b["sick"] or not b["card"]["creature"]))  # fmt: skip
            gone = needy[spare:]
            out = [b for b in out if not any(b is x for x in gone)]
        return out

    def sources(s):
        out = s.land_mana()
        helpers = sum(1 for b in s.board if b["card"]["creature"] and not b.get("tapped") and not b.get("ramp"))
        for i, (c, r) in enumerate(s.rocks):
            if r > s.turn:
                continue
            if i < len(s.rock_cards) and AUTO.get(s.rock_cards[i]["face"], {}).get("needs_creature"):
                helpers -= 1  # Springleaf Drum taps a creature too
                if helpers < 0:
                    continue
            out.append(c)
            more = SPECIAL.get(s.rock_cards[i]["face"], {}).get("ramp_is") if i < len(s.rock_cards) else None
            if more:
                out.append(more + "!")  # Tablet of Discovery: a second mana, for instants and sorceries only
        for b in s.dorks():
            out += s.dork_mana(b)
        out += [TREASURE for b in s.board if b.get("trinket") == "Treasure" and not b.get("tapped")]
        return out + s.one_shot

    def tap_dorks(s):
        """Mana spent this turn beyond what lands and rocks make came from mana creatures: tap those, so a
        creature that made mana can't also attack (Delighted Halfling paying for Grist)."""
        left = len(s.untapped)
        for b in sorted(s.dorks(), key=lambda b: -b["p"]):
            n = len(s.dork_mana(b))
            if left >= n:
                left -= n
            else:
                b["tapped"] = True
        idle = sorted((b for b in s.board if b["card"]["creature"] and not b.get("tapped") and not b.get("ramp")),
                      key=lambda b: (not b["sick"], board_worth(b)))  # fmt: skip
        for (_c, ready), c in zip(s.rocks, s.rock_cards, strict=False):  # Springleaf Drum's mana tapped a creature: one that can't attack yet
            if ready <= s.turn and AUTO.get(c["face"], {}).get("needs_creature") and idle:
                if left >= 1:
                    left -= 1
                else:
                    idle.pop(0)["tapped"] = True

    def land_types(s):
        out = [t for l in s.lands for t in l["info"]["t"]]
        foe = getattr(s, "foe", None)
        for X in (s, foe):
            for l in X.lands if X is not None and s.lands else ():
                if l["info"].get("blanket"):
                    out.append(l["info"]["blanket"][0])
        return out


def is_artifact(c):
    return "Artifact" in c.get("types", ())


def discard_ok(c, flt):
    """Can a 'reveals their hand, you choose' spell with restriction flt take card c? Lands never."""
    if c["land"]:
        return False
    if isinstance(flt, forgemod.Filter):
        return flt.match(c, ("opp",))
    if flt == "ac":
        return bool(c["creature"] or is_artifact(c))
    if flt == "mv3":
        return (c.get("mv") or 0) <= 3
    if flt == "noncreature":
        return not c["creature"]
    if flt == "instsorc":
        return "Instant" in c["types"] or "Sorcery" in c["types"]
    if flt == "nonartifact":
        return not is_artifact(c)
    return True


def card_value(P, c, opp=None):
    if c["land"] or c["face"] in LANDISH_ONLY:
        if needs_land(P):
            return 9
        g = getattr(P, "game", None)  # our turn with the land drop unused: it's the land we play this turn
        if brings_colour(P, c):
            return 6
        if g is not None and g.active is P and g.land_left(P) > 0 and len(P.lands) < 6:
            if sum(1 for x in P.hand if x["land"]) == 1:
                return 7.5  # this turn's land drop
        return 5 if g is not None and g.active is P and g.land_left(P) > 0 and c["land"] else 1
    if c["mdfc"]:
        return 6 if needs_land(P) else 4
    if c.get("landcycle") and needs_land(P):
        return 6
    if c["face"] in combos.PIECES and getattr(P, "game", None) is not None:
        extra = P.game.piece_bonus(P, c)
        if extra:
            return 3 + threat_value(c) * 0.5 + extra
    v = 3 + threat_value(c) * 0.5
    if "counter" in c["roles"] or "removal" in c["roles"]:
        v += 2
        g = getattr(P, "game", None)
        o = opp if opp is not None else (g.other(P) if g is not None else None)
        col = (c.get("counter") or {}).get("color") or (c.get("removal") or {}).get("color")
        if col and o is not None and getattr(o, "ident", None) and col not in o.ident:
            return 0.5  # Pyroblast against a deck with no blue: a dead card
    if c["mv"] >= 6:
        v -= 2
    return v


LANDISH_ONLY = set()
BASIC_COLOUR = {"Plains": "W", "Island": "U", "Swamp": "B", "Mountain": "R", "Forest": "G"}


def land_colours(c):
    """The colours land card c can make, or find for a fetch land."""
    out = set()
    for info in c["land"] or c["mdfc"] or ():
        if isinstance(info, dict):
            out |= {BASIC_COLOUR[t] for t in info.get("fetch") or () if t in BASIC_COLOUR}
            out |= {x for x in info.get("c") or () if x in "WUBRG"}
    return out


def pip_colours(c):
    """The colours c can't be cast without. A hybrid or Phyrexian pip is no constraint here."""
    return {p for p in c.get("pips") or () if p in ("W", "U", "B", "R", "G")}


def brings_colour(P, c):
    """Does land card c make a colour that a card in hand needs and no other land of P's makes?"""
    if not c["land"]:
        return False
    have = set()
    for l in P.lands:
        have |= {x for x in l["info"].get("c") or () if x in "WUBRG"}
    for x in P.hand:
        if x["land"] and x is not c:
            have |= land_colours(x)
    need = set().union(*(pip_colours(x) for x in P.hand if not x["land"])) - have
    return bool(need & land_colours(c))


def needs_land(P):
    lh = sum(1 for c in P.hand if c["land"])
    return len(P.lands) + lh < min(P.turn + 2, 5)


# ------------------------------------------------------------------ casting checks
def artifact_count(P):
    """Artifacts P controls: on the board, among the lands, and the mana rocks kept apart from both."""
    k = sum(is_artifact(b["card"]) for b in P.board) + sum(is_artifact(l["card"]) for l in P.lands)
    return k + len({id(c) for c in P.rock_cards if is_artifact(c)})


def cost_reduction(P, red):
    """Generic mana a 'This spell costs {N} less' clause takes off, for the shapes seen in tournament lists."""
    n, clause = red
    per = 1 if n == "X" else int(n)
    gy = P.gy
    board = [b["card"] for b in P.board]
    if "instant" in clause and "sorcery" in clause and "graveyard" in clause:
        k = sum(1 for x in gy if x["inst_sorc"] or "Adventure" in clause and x.get("adventure_face"))
    elif "creature card in your graveyard" in clause:
        k = sum(1 for x in gy if x["creature"])
    elif "artifact you control" in clause:
        k = artifact_count(P)
    elif "basic land type" in clause:
        k = len({"Plains", "Island", "Swamp", "Mountain", "Forest"} & set(P.land_types()))
    elif "card type among cards in your graveyard" in clause:
        k = len({y for x in gy for y in x["types"]})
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
    elif re.fullmatch(r"for each (\w+?)s? you control", clause):  # affinity for Forests
        want = re.fullmatch(r"for each (\w+?)s? you control", clause).group(1)
        k = sum(want in (x.get("sub") or ()) or want in x["types"] for x in board + [l["card"] for l in P.lands])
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
    if "Improvise" in c["kw"] and g:  # untapped artifacts that don't make mana each pay for {1}
        g = max(0, g - sum(1 for b in P.board if is_artifact(b["card"]) and not b.get("tapped") and not b.get("ramp")))
    if "Convoke" in c["kw"] and g:
        g = max(0, g - sum(1 for b in P.board if b["card"]["creature"] and not b.get("tapped") and not b.get("ramp")))
    if c.get("behold_or"):  # Countersculpt: {1} more without a Jace to behold
        kind, n = c["behold_or"]
        if not any(kind in (x.get("sub") or ()) for x in P.hand + [b["card"] for b in P.board]):
            g += n
    g = max(0, g + static_tax(P, c, from_cmd))
    return g, pips


def matches(x, flt, rel=("you",), ctx=None):
    """Does card x pass a filter: a Forge filter, or the tagger's dict (types, subtypes, caps, nonlegendary)?"""
    if isinstance(flt, forgemod.Filter):
        return flt.match(x, rel, ctx)
    if flt.get("tmax") is not None and (x.get("tough") is None or x["tough"] > flt["tmax"]):
        return False
    if flt.get("types") and not set(flt["types"]) & set(x["types"]):
        return False
    if flt.get("sub") and not set(flt["sub"]) & set(x.get("sub", ())):
        return False
    if flt.get("mvmax") is not None and x["mv"] > flt["mvmax"]:
        return False
    if flt.get("nonlegendary") and x.get("legendary"):
        return False
    return True


def statics(P):
    """(atom, board entry, controller) for every static on either side of P's game."""
    out = []
    for X in (P, getattr(P, "foe", None)):
        if X is None:
            continue
        for b in X.board:
            for a in AUTO.get(b["card"]["face"], {}).get("static", ()):
                out.append((a, b, X))
    return out


def static_tax(P, c, from_cmd=False):
    """Generic mana statics add to c's cost for P (Thalia, Disruptor Flute), less what they take off."""
    g = getattr(P, "game", None)
    n = 1 if g is not None and g.turn_id in (P.taxed or ()) else 0  # Tax Collector
    for a, b, X in statics(P):
        taxed = a[0] == "tax" and (a[3] == "all" or X is not P) and (a[2] == "all" or not c["creature"])
        named = a[0] == "name_tax" and X is not P and b.get("named") == c["face"]
        if taxed or named:
            n += a[1]
        elif a[0] == "discount" and (a[3] == "all" or X is P) and a[2].match(c, ("you",)):
            if len(a) > 4 and (g is None or g.active is not P or any(
                    turn == g.turn_id and Y is P and a[2].match(x, ("you",)) for turn, Y, x in g.cast_log)):  # fmt: skip
                continue  # Momo: only the first one each of our turns
            n -= a[1]  # Jet Medallion, Helm of Awakening
    return n


def activation_blocked(P, b):
    """A static stops P activating the abilities of b (Pithing Needle, Collector Ouphe)."""
    for a, src, X in statics(P):
        if a[0] != "no_activate" or (a[2] == "opp" and X is P):
            continue
        if a[3] and src.get("named") == b["card"]["face"]:
            return True
        if not a[3] and a[1].match(b["card"], ("you",) if X is P else ("opp",)):
            return True
    return False


def tribe_ok(code, c):
    """Is this the mana for c? Cavern of Souls names a creature type: "KBGRUW:human" pays colours for Humans only."""
    tribe = code.partition(":")[2]
    return not tribe or "Changeling" in c["kw"] or tribe in {x.lower() for x in c.get("sub") or ()}


def locked_out(P, c, from_cmd=False, opp_turn=False):
    """A static or a Silence stops P casting c right now, or (opp_turn) on the other player's turn."""
    g = getattr(P, "game", None)
    if g is None:
        return False
    if P.silenced == g.turn_id or len(P.lib) <= 20 and g.decks(P, c):
        return True
    for a, _b, X in statics(P):
        if X is P and a[0] != "one_spell":
            continue
        if a[0] == "hand_only" and from_cmd:
            return True
        if a[0] == "not_on_my_turn" and (g.active is X or opp_turn):
            return True
        if a[0] == "one_spell" and P.casts_turn[0] == g.turn_id and P.casts_turn[1] >= 1:
            if a[1] == "all" or not c["creature"]:
                return True
        if a[0] == "mv_le_lands" and not c["creature"] and c["mv"] > len(P.lands):
            return True
    return False


def sac_pool(P, kind):
    """What P could sacrifice as a cost: board entries of that type, and lands (Crop Rotation, artifact lands)."""
    out = [b for b in P.board if kind in b["card"]["types"]]
    return out + [l for l in P.lands if kind == "Land" or kind in l["card"].get("types", ())]


def castable(P, c, srcs, from_cmd=False, opp_turn=False, prefer=None):
    """returns (combo, life, mode) or None. prefer: a test on the mana left, for which sources pay (can_pay)"""
    if locked_out(P, c, from_cmd, opp_turn):
        return None
    if c.get("no_cost"):
        g = getattr(P, "game", None)
        if not c.get("discard_cost") or g is None or P.discard_turn != g.turn_id:
            return None
        g, pips = c["discard_cost"]
        r = can_pay(
            srcs,
            g + static_tax(P, c, from_cmd) + (P.tax * P.cmd_casts if from_cmd else 0),
            pips,
            False,
            P.life,
            P.floor,
        )
        return (r[0], r[1], "normal") if r else None
    if any(":" in x for x in srcs):
        srcs = [x if tribe_ok(x, c) else "C" for x in srcs]
    if c.get("legendary") and HALF in srcs:
        srcs = ["WUBRGL" if x == HALF else x for x in srcs]
    if c.get("sac_cost") and not sac_pool(P, c["sac_cost"]):
        return None  # Eldritch Evolution needs a creature to sacrifice, Shrapnel Blast an artifact
    if c.get("plotted") is not None:  # Slickshot Show-Off, from exile on a later turn
        return ((), 0, "plotted") if P.turn > c["plotted"] and not opp_turn else None
    if c.get("spree"):
        g = getattr(P, "game", None)
        return g.spree_cost(P, c, srcs, opp_turn) if g is not None else None
    if c.get("gy_cost") and len(P.gy) < c["gy_cost"]:
        return None
    if c.get("free_swamp") and "Swamp" in P.land_types() and P.life - 4 > P.floor:
        return ((), 4, "alt")
    if c.get("free_forest") and "Forest" in P.land_types():
        return ((), 0, "gift")  # Invigorate: the opponent gains 3 life instead
    if c.get("free_island") and opp_turn and "Island" in P.land_types():
        return ((), 0, "daze")
    if c.get("pitch") or "evoke" in c:  # the mana cost first, when there's the mana: the free way costs a card
        g, pips = cost_of(P, c, from_cmd, opp_turn)
        r = can_pay(srcs, g, pips, kind_of(c), P.life, P.floor, prefer)
        if r:
            return (r[0], r[1], "normal")
    if c.get("pitch") and (opp_turn or not c.get("pitch_opp_turn")):
        if not (c.get("pitch_opp_turn") and not opp_turn) and not (c.get("pitch_sorcery_speed") and opp_turn):
            pitch = [x for x in P.hand if x is not c and not x["land"] and c["pitch"] in x["colors"]]
            if pitch:
                return ((), 0, "pitch")
    if "evoke" in c:
        g, pips = c["evoke"]
        r = can_pay(srcs, g, pips, kind_of(c), P.life, P.floor)
        if r:
            return (r[0], r[1], "evoke")
    g, pips = cost_of(P, c, from_cmd, opp_turn)
    if prefer is None and "WUBRGL" in srcs and (c["creature"] or c["pw"]):
        prefer = lambda left: "WUBRGL" not in left  # the Halfling's mana makes it uncounterable
    if prefer is None and c["creature"] and any(x[:1] == "K" for x in srcs):
        prefer = lambda left: not any(x[:1] == "K" for x in left)  # Cavern of Souls: it can't be countered
    r = can_pay(srcs, g, pips, kind_of(c), P.life, P.floor, prefer)
    if (
        r is None
        and c["mv"] >= 4
        and not opp_turn
        and c["colors"]
        and any(
            AUTO.get(b["card"]["face"], {}).get("halls")
            for X in (P, getattr(P, "foe", None))
            if X is not None
            for b in X.board
        )
    ):  # Dream Halls: discard a card that shares a colour instead of paying the mana cost
        r2 = can_pay(srcs, P.tax * P.cmd_casts, [], False) if from_cmd else ((), 0)
        if r2 and any(x is not c and set(x["colors"]) & set(c["colors"]) for x in P.hand):
            return (r2[0], 0, "halls")
    if r is None and not opp_turn and (c.get("prototype") or c.get("warp") and not c.get("warped")):
        g2, pips2 = c["prototype"][0] if c.get("prototype") else c["warp"]
        r2 = can_pay(srcs, g2 + static_tax(P, c, from_cmd), pips2, kind_of(c), P.life, P.floor)
        if r2:
            return (r2[0], r2[1], "prototype" if c.get("prototype") else "warp")
    if r is None and c.get("impending"):
        ig, ipips = c["impending"][1]
        ri = can_pay(srcs, ig, ipips, False, P.life, P.floor)
        if ri:
            return (ri[0], ri[1], "impending")
    if r:
        return (r[0], r[1], "normal")
    return None


def counter_alt(k, spell, caster, from_cmd, caster_srcs_left, mana=None):
    """The first of a Forge counter's modes that can hit spell, or None. With mana (the countering player's
    sources), a mode with its own cost (Wash Away's cleave) needs that cost payable."""
    c = spell
    if c.get("uncounterable") or static_uncounterable(caster, c):
        return None
    rel = ("opp",) + (() if from_cmd or c.get("_from_gy") else ("from_hand",))
    for a in k.get("alts", ()):
        if not a["flt"].match(c, rel) or ("soft" in a and len(caster_srcs_left) >= a["soft"]):
            continue
        if a.get("cost") and mana is not None:
            g, pips = parse_cost(a["cost"])
            if not can_pay(mana, g, pips, True, 99, 0):
                continue
        return a
    return None


def counter_legal(k, spell, caster, from_cmd, caster_srcs_left, mana=None):
    c = spell
    if c.get("uncounterable") or static_uncounterable(caster, c):
        return False
    if "alts" in k:  # Forge: any one of the counter's modes or targets will do
        return counter_alt(k, spell, caster, from_cmd, caster_srcs_left, mana) is not None
    if k.get("noncreature") and c["creature"]:
        return False
    if "types" in k and not set(k["types"]) & set(c["types"]):
        return False
    if k.get("legendary") and not c["legendary"]:
        return False
    if "mv" in k and c["mv"] != k["mv"]:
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


def static_uncounterable(caster, spell=None):
    """Does a permanent the caster controls stop their spells being countered (Hexing Squelcher)? Frenzied Baloth's
    covers creature spells only."""
    return any(
        b["card"].get("unc_static")
        and (b["card"]["unc_static"] != "creature" or spell is not None and spell["creature"])
        for b in getattr(caster, "board", ())
    )


def ward_life(V, b):
    """Life a spell or ability targeting board entry b (controlled by V) must pay for ward. 0 if none."""
    n = b["card"].get("ward_life", 0)  # a blanked creature's card dict carries ward_life=0
    for o in getattr(V, "board", ()):
        if o is not b and b["card"]["creature"] and o["card"].get("grant_ward_life"):
            n = max(n, o["card"]["grant_ward_life"])
    return n


def affords_ward(P, V, b):
    """Can P pay the life ward on V's permanent b asks? With no ward there's nothing to pay, however low P is."""
    w = ward_life(V, b)
    return not w or P.life - w > P.floor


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


LOCKER = "Aragorn, King of Gondor"  # attacking while its controller is the monarch, creatures can't block


class Game(
    attacks.Attacks,
    mechanics.Mechanics,
    combos.Combos,
    staples.Staples,
    signatures.Signatures,
    standard.Standard,
    tricks.Tricks,
    standard_cards.StandardCards,
):
    """One game. `opp` is None for a goldfish: the other seat never acts."""

    piece_names = frozenset(combos.PIECES)

    def __init__(
        s,
        us,
        opp,
        profile,
        seed,
        policy="aggro-tapout",
        trace=False,
        turns=10,
        adapt=False,
        hold_weight=1.0,
        opp_plan=False,
        plan_life=True,
        stack=True,
        record=False,
        realistic=False,
    ):
        s.rng = random.Random(seed)
        s.adapt = adapt
        s.hold_weight = hold_weight
        s.plan_life = plan_life
        s.stack_fights = stack
        s.x_card = None  # the X creature being cast
        s.combo_memo = {}  # player name -> the combos its list can assemble
        s.stakes = 0.0  # what a spell cast as part of a combo is worth stopping
        s.stopped = None  # the last spell that was countered
        s.recon_on = None  # what Swift Reconfiguration is being cast on, when it's a combo piece
        s.attackers = []
        s.ruler = None  # the player whose Kefka has turned over
        s.amount = 1  # how many cards a trigger counts ("that many")
        s.handled = []  # the cards the last effect moved, for "if it was a creature card"
        s.spent = 0  # mana paid for the last spell cast
        s.cast_mv = 0  # its mana value
        s.before_attack = False  # in main phase 1 (Mechanics.harmonizer)
        s.to_face = False  # damage goes to the player, not the best creature (Standard.burn_out)
        s.gain_depth = 0
        s.flexing = False  # a spree card is being weighed for its other modes, not as a counterspell
        s.aimed_b = None  # the creature a spell or ability of the other player targets
        s.entering = 0  # how deep in "whenever a creature enters" triggers we are
        s.just_in = None  # the permanent that entered last, for "put a counter on it"
        s.last_grown = None  # the creature a +1/+1 counter went on last
        s.x_paid = 0  # X of the spell being cast
        s.cast_log = []  # (turn_id, player, card) for every spell cast
        s.countering = False  # a creature entering whose trigger was its counterspell (Ertai Resurrected)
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
        s.record = record  # keep a board state with every line said: the replay
        s.events = []
        s.labels = {"us": "You", "them": "They"}
        s._expect = {}  # player name -> life changes already told
        s._src = None  # the card whose effect is happening now, for the log
        s._tokens_gone = None  # tokens dying together (a sweeper), told in one line
        s.live = False  # True while turns are being played: a life total at 0 then ends the game  # how the log names each player; the replay names the opponent
        s.policy = strategy.playstyle(policy)
        s.pump_on = None  # the creature go_for_lethal is pumping
        s.kill_memo = {}  # (player, removal) -> does it kill anything their list plays
        s.gy_plan = {}  # player name -> does its list reanimate (Mechanics.reanimator)
        s.pay_memo = {}  # (player, counterspell, mana) -> can that mana cast it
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
        # realistic: the opponent is piloted as its deck is in coverage (strategy.pilot). "both": so are we, for
        # checking the engine against real matchup records. Otherwise it taps out and attacks every turn.
        pos, pace = s.policy.split("-")
        s.styles = {"us": strategy.Style(pos, pace, 0, False, None),
                    "them": strategy.Style("aggro", "adaptive" if opp_plan else "tapout", 0, False, None)}  # fmt: skip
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
            if realistic:
                s.styles["them"] = strategy.pilot(s.op.cmd and s.op.cmd["face"], s.op.lib)
            if realistic == "both":
                s.styles["us"] = strategy.pilot(s.us.cmd and s.us.cmd["face"], s.us.lib)
        s.on_play = s.rng.random() < 0.5
        s.active = None
        s.last_reanimated = None
        s.us.foe, s.op.foe, s.us.game, s.op.game = s.op, s.us, s, s
        s.flickered = []  # (owner, card, was a commander) exiled until the end step: Phelia
        s.evoking = False  # the permanent entering was evoked (Deceit: two hybrid pips pay for one trigger only)
        s.m = dict(on_play=s.on_play)

    def say(s, *a, who=None, kind=None):
        if s.trace or s.record:
            line = " ".join(str(x) for x in a if x != "")
            paid, s._paid = getattr(s, "_paid", None), None
            if kind == "cast" and paid and paid[0] == (who.name if isinstance(who, Player) else who):
                # life paid as part of the cost was logged a moment ago with no source: it belongs to this cast
                if s.trace and s.log and s.log[-1] == paid[2]:
                    s.log.pop()
                if s.record and s.events and s.events[-1]["text"] == paid[2]:
                    s.events.pop()
                if "life)" not in line:
                    line += f" (paying {paid[1]} life)"
            if s.trace:
                s.log.append(line)
            if s.record:
                s.settle()
                ev = dict(text=line, who=who.name if isinstance(who, Player) else who, kind=kind, state=None)
                if kind not in DEFERRED:
                    ev["state"] = s.board_state()
                s.events.append(ev)

    def settle(s):
        """A line told before its effect (a hit, then the life it costs) shows the board after the effect: its
        state is taken when the next line is said, or when the game ends."""
        if s.events and s.events[-1]["state"] is None:
            s.events[-1]["state"] = s.board_state()

    def expect(s, P, delta):
        """The next change of P's life by delta is the one just told: don't log it twice."""
        if s.trace or s.record:
            s._expect.setdefault(P.name, []).append(delta)

    def pay_mana(s, P, r):
        """Pay for something with r, from can_pay: tap the sources, and lose any life the payment costs."""
        P.untapped = spend(P.untapped, r[0])
        if r[1]:
            s._src = "paying"
            P.life -= r[1]
        s.sync_treasure(P)

    def life_moved(s, P, delta):
        """Every change of a life total lands in the log: told already (expect), or here, with its source."""
        exp = s._expect.get(P.name) or []
        if delta in exp:
            exp.remove(delta)
            return
        verb = "gains" if delta > 0 else "loses"
        s.say(s.name_of(P), s.v(P, verb), abs(delta), "life" + (f" ({s._src})" if s._src else ""), who=P, kind="life")
        if delta < 0 and not s._src:
            s._paid = (P.name, -delta, f"{s.name_of(P)} {s.v(P, verb)} {-delta} life")

    def next_uid(s):
        s._uid = getattr(s, "_uid", 0) + 1
        return s._uid

    # ---- the log, in English: "You cast Terminate" / "Aragorn casts Terminate"
    def name_of(s, P):
        return s.labels.get(P.name, P.name)

    def whose(s, P, cap=True, face=None):
        """'Your' / 'Aragorn's' (cap=False: 'your'). With the card's name: '' where a possessive reads badly
        ('Aragorn's Aragorn, King of Gondor', 'Your The Theorist')."""
        if face and (face.startswith("The ") or face.split(",")[0].split(" // ")[0] == s.name_of(P)):
            return ""
        if s.labels.get(P.name) == "You":
            return "Your" if cap else "your"
        return s.name_of(P) + "'s"

    def tell(s, P, verb, *rest, kind=None):
        """One line of the log with P as the subject: verb in the third person ('casts'), conjugated for 'You'."""
        if not (s.trace or s.record):
            return
        if s.labels.get(P.name) == "You":
            first, _, more = verb.partition(" ")
            verb = " ".join(x for x in (_second_person(first), more) if x)
        s.say(s.name_of(P), verb, *rest, who=P, kind=kind)

    def tell_card(s, P, card_face, verb, *rest, kind=None):
        """'Your Pyrogoyf hits Aragorn for 4' / 'Aragorn's Pyrogoyf hits you for 4'."""
        if not (s.trace or s.record):
            return
        s.say(s.whose(P, face=card_face), card_face, verb, *rest, who=P, kind=kind)

    def v(s, P, verb):
        """verb conjugated for P as the subject: 'takes' or, for You, 'take'."""
        return _second_person(verb) if s.labels.get(P.name) == "You" else verb

    def obj(s, P):
        """P as an object: 'you' / 'Aragorn'."""
        return "you" if s.labels.get(P.name) == "You" else s.name_of(P)

    def board_state(s):
        """Both players' zones now, as plain data for the replay: what a spectator would see, plus both hands."""

        def printed(c):
            while c is not None and "_orig" in c:  # Deadpool's swap: the card is still the card it was printed as
                c = c["_orig"]
            return c

        def perm(b):
            c, pc = b["card"], printed(b["card"])
            return dict(
                name=pc.get("name") if not b["token"] else None,
                face=c.get("face"),
                printed=pc.get("face") if pc is not c else None,
                p=b.get("p"),
                t=b.get("t"),
                base=[c.get("p"), c.get("tough")],
                creature=bool(c.get("creature")),
                pw=bool(c.get("pw")),
                loyalty=b.get("loyalty"),
                tapped=bool(b.get("tapped")),
                sick=bool(b.get("sick")) and bool(c.get("creature")),
                token=bool(b["token"]),
                cmd=bool(b.get("cmd")),
                kw=sorted(b.get("kw") or ()),
                counters=dict(b.get("counters") or {}),
                blank=bool(b.get("blank")),
                types=list(c.get("types") or ()),
                colors=list(c.get("colors") or ()),
                attacking=bool(b.get("after_combat")) or b.get("attacking") == s.turn_id,
                uid=b.get("uid"),
                since=b.get("since"),
                ramp=bool(b.get("ramp")),
                auras=[dict(name=printed(a).get("name"), face=a.get("face")) for a in b.get("auras", ())],
                attached=(b.get("attached") or {}).get("uid") if isinstance(b.get("attached"), dict) else None,
            )

        def player(P):
            cmd = printed(P.cmd) if P.cmd else None
            return dict(
                life=P.life,
                turn=P.turn,
                hand=[
                    dict(
                        name=c.get("name"),
                        face=c.get("face"),
                        **({"exiled": True} if c.get("until_eot") is not None else {}),
                    )
                    for c in P.hand
                ],
                library=len(P.lib),
                graveyard=[dict(name=c.get("name"), face=c.get("face")) for c in P.gy],
                exile=[dict(name=c.get("name"), face=c.get("face")) for c in P.exile],
                commander=dict(name=cmd.get("name"), face=cmd.get("face"), in_zone=bool(P.cmd_zone), casts=P.cmd_casts)
                if cmd
                else None,  # fmt: skip
                lands=[
                    dict(
                        name=(l.get("card") or {}).get("name") or l["name"], face=l["name"], ready=l["ready"] <= P.turn
                    )
                    for l in P.lands
                ],  # fmt: skip
                rocks=[dict(name=c.get("name"), face=c.get("face")) for c in P.rock_cards],
                mana=len(P.untapped),
                sources=len(P.sources()),
                board=[perm(b) for b in P.board],
                monarch=bool(P.monarch),
                posture=getattr(P, "posture", None),
            )

        return dict(turn_id=s.turn_id, active=s.active.name if s.active else None, us=player(s.us),
                    them=player(s.op))  # fmt: skip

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
            landish += min(1, sum(1 for c in hand if c.get("landcycle"))) if landish == 1 else 0
            if n == 2 or 2 <= landish <= 5 and s.playable_hand(hand, n):
                break
        keep = Zone(hand)
        lib = lib[7:]
        bottom = []
        for _ in range(n):
            lands = [c for c in keep if c["land"]]
            made = lambda c, ls=lands: set().union(*(land_colours(x) for x in ls if x is not c))
            need = set().union(*(pip_colours(c) for c in keep if not c["land"]))
            if len(lands) >= 4:  # the land whose colours the others make already
                w = max(lands, key=lambda c: (len(need & made(c)), -len(land_colours(c))))
            else:  # what those lands can't cast, then the dearest
                w = max([c for c in keep if not c["land"]] or keep, key=lambda c: (bool(pip_colours(c) - made(None)), c["mv"]))
            keep.remove(w)
            lib.append(w)
            bottom.append(w["face"])
        P.hand, P.lib = keep, lib
        if n:
            s.tell(P, "mulligans to", f"{7 - n},", "putting", " and ".join(bottom), "on the bottom", kind="mulligan")
        else:
            s.tell(P, "keeps seven", kind="mulligan")
        return 7 - n

    def playable_hand(s, hand, n):
        """Do the lands of an opening hand cast its spells? A seven needs a play for the first turns and two-landers need two
        cheap ones; a hand whose lands miss the colour of most of its spells goes back."""
        lands = [c for c in hand if c["land"] or c["mdfc"]]
        made = set().union(*(land_colours(c) for c in lands)) if lands else set()
        spells = [c for c in hand if not c["land"]]
        fits = [c for c in spells if pip_colours(c) <= made]
        if len(fits) * 2 < len(spells):
            return False
        if n:
            return True
        cheap = sum(1 for c in fits if c["mv"] <= 2 or c.get("landcycle"))
        return cheap >= (2 if len(lands) <= 2 else 1)

    # ---- lands
    def land_opts(s, P):
        opts = []
        types = P.land_types()
        for c in P.hand + [x for x, _zone in s.extra_lands(P)]:
            if c["land"]:
                for info in c["land"]:
                    if info.get("chooses"):
                        info = s.choose_basic(P, info)
                    if "fetch" in info:
                        for tgt in P.lib:
                            if not tgt["land"]:
                                continue
                            ti = tgt["land"][0]
                            if set(ti["t"]) & set(info["fetch"]) and (
                                not info.get("basic_only") or "Basic" in tgt["sup"]  # snow basics too
                            ):
                                asleep = info.get("fetch_tapped") and not s.fetch_wakes(P, info.get("fetch_wakes"))
                                ent = "tapped" if asleep or ti["e"] == "tapped" else "untapped"
                                life = info["fetch_life"] + (2 if ti["e"] == "shock" and ent == "untapped" else 0)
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
                        ok = any(n in types for n in info["need"] if n in BASIC) or (
                            "basic" in info["need"] and any("Basic" in l["card"]["sup"] for l in P.lands)
                        )
                        ok = ok or any(n in (b["card"].get("sub") or ()) for n in info["need"] for b in P.board)
                        opts.append((c, info, "untapped" if ok else "tapped", 0, None))
            elif c["mdfc"]:
                info = c["mdfc"]
                if info["e"] in ("pay3", "shock"):
                    opts += [(c, info, "untapped", 3 if info["e"] == "pay3" else 2, None), (c, info, "tapped", 0, None)]
                else:
                    opts.append((c, info, "untapped" if info["e"] == "untapped" else "tapped", 0, None))
        return opts

    def choose_basic(s, P, info):
        """Multiversal Passage enters as one basic land type: the colour P's spells need most and its lands make least."""
        if len(info["c"]) <= 1:
            return info
        have = collections.Counter(x for l in P.lands for x in set(l["info"]["c"]) & set("WUBRG"))
        have.update(x for c in P.hand if c["land"] and not c["land"][0].get("chooses") for x in land_colours(c))
        need = collections.Counter()
        for c in P.hand:
            for x in pip_colours(c):
                need[x] += (3 if c["mv"] <= len(P.lands) + 1 else 2) * (1 if have[x] else 4)
        for c in P.lib:  # what the deck is, not what's coming: its colours in proportion
            for x in pip_colours(c):
                need[x] += 0.08
        best = max(sorted(info["c"]), key=lambda x: need[x] / (1 + have[x]))
        return dict(info, c=best, t=tuple(t for t, x in BASIC_COLOUR.items() if x == best))

    def play_land(s, P, opp):
        if s.land_left(P) <= 0:
            return  # one land a turn, or as many as Azusa allows
        opts = s.land_opts(P)
        if not opts:
            return
        best = None
        types = P.land_types()
        have = set("".join(l["info"]["c"] for l in P.lands))
        for o in opts:
            c, info, ent, life, tgt = o
            if life > 0 and P.life - life <= (1 if tgt is not None and life <= 1 else P.floor):
                continue  # a fetch land's 1 life is worth a land until it's nearly the last
            code = info["c"]
            if info.get("verge") and not any(x in types for x in info["verge"][1]):
                code = info["verge"][0]
            srcs = P.sources() + ([code] * info.get("n", 1) if ent == "untapped" else [])
            v = s.plan_value(P, srcs) + s.hold_value(P, srcs)
            newc = len(set(code) - have - {"C", "H", "K"})
            sc = (
                (20 if tgt is not None and P.want_fetch == s.turn_id else 0)
                + v
                + 2 * newc
                - 0.6 * life
                + (0.3 if ent == "tapped" else 0)
                - (2.5 if c["mdfc"] else 0)
            )
            if best is None or sc > best[0]:
                best = (sc, o)
        if best is None:
            return
        c, info, ent, life, tgt = best[1]
        P.land_drops = (s.turn_id, (P.land_drops[1] if P.land_drops[0] == s.turn_id else 0) + 1)
        zone = next((z for x, z in s.extra_lands(P) if x is c), P.hand)
        for i, x in enumerate(zone):
            if x is c:
                del zone[i]
                break
        else:
            zone.remove(c)
        if life:
            s.expect(P, -life)  # told with the land drop below
        P.life -= life
        if tgt is not None:
            s.bury(P, c)
            P.revolt_turn = s.turn_id  # the fetch left the battlefield
            if any(a[0] == "search_steal" for a, _b, X in statics(P) if X is not P):  # told before the steal
                s.tell(P, "cracks", c["face"] + (f" (paying {life} life)" if life else ""), "and searches", kind="land")
            if s.search_library(P, tgt) is None:
                return  # Opposition Agent took the land
            name = tgt["face"]
        elif c["mdfc"] and " // " in (c.get("name") or ""):
            name = c["name"].split(" // ")[1]  # played as its land face: Sink into Stupor is Soporific Springs
        else:
            name = c["face"]
        if info.get("names_type"):
            info = s.name_type(P, info)
        P.lands.append(dict(info=info, ready=P.turn if ent == "untapped" else P.turn + 1, name=name, card=tgt or c,
                            since=s.turn_id))  # fmt: skip
        if tgt is not None:
            s.tell(
                P,
                "cracks",
                c["face"] + (f" (paying {life} life)" if life else ""),
                "for",
                name,
                "(it enters tapped)" if ent == "tapped" else "",
                kind="land",
            )
        else:
            if info.get("chooses") and info["t"]:
                name += f", naming {info['t'][0]}"
            if info.get("tribe"):
                name += f", naming {info['tribe'].capitalize()}"
            s.tell(
                P,
                "plays",
                name,
                "(enters tapped)" if ent == "tapped" else (f"(paying {life} life to have it untapped)" if life else ""),
                kind="land",
            )
        s.land_entered(P, opp, P.lands[-1])
        if ent == "untapped" and info.get("perk"):
            s.run_atoms(P, opp, [info["perk"]], None, dict(face=name))  # Quark's Bar: 1 damage as it enters untapped
        s.landfall(P, opp, 2 if tgt is not None else 1)  # a fetch land enters, then the land it finds
        if info.get("bounce"):
            others = [l for l in P.lands[:-1]]
            if others:
                b = min(others, key=lambda l: len(l["info"]["c"]))
                s.pending_bounce = (P, b, name)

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

    # ---- turn planner (pacing "adaptive", 2.6.0)
    # Each main phase compares the greedy line with plans that cast fewer spells and keep an instant up.
    # A held card is worth what it can answer on the opponent's next turn, from what a player can see:
    # their commander if they can afford it, and the cards we haven't seen yet, weighted by hand size.
    # Plans other than the greedy line can't score more for their spells than the greedy line does, so
    # they win only by holding something, and hold_weight 0 plays exactly like tapout.

    def position(s, P):
        """P's position (strategy.POSITIONS)."""
        return s.styles[P.name].position

    def pacing(s, P):
        """P's pacing (strategy.PACINGS)."""
        return s.styles[P.name].pacing

    def planning(s, P):
        return s.pacing(P) == "adaptive"

    # ---- cautious pacing (4.0.0): a threat with an answer behind it
    def answers(s, P, opp, k):
        """Is k worth holding mana for on their turn: a counterspell, or instant removal with something to kill,
        on their board now or in the list they're playing. For a pilot who guards its threat, a protection
        instant; with the other pacings that's all it holds mana for."""
        st = s.styles[P.name]
        if st.guard and k["instant"] and "protect" in k["roles"]:
            return True
        if st.pacing != "cautious":
            return False
        if "counter" in k["roles"]:
            return True
        if not (k["instant"] and "removal" in k["roles"]):
            return False
        t = s.removal_target(P, opp, k)
        if t is not None and board_worth(t) >= 3:
            return True
        key = (P.name, k["face"])
        if key not in s.kill_memo:
            unseen = opp.lib + opp.hand + ([opp.cmd] if opp.cmd is not None else [])
            s.kill_memo[key] = any(x["creature"] and spell_value(x) >= 3 and s.kills(P, k, x) for x in unseen)
        return s.kill_memo[key]

    def held_answers(s, P, opp, srcs):
        """The answers in hand that srcs could pay for on their turn."""
        return [k for k in P.hand if s.answers(P, opp, k) and s.mana_only(P, k, srcs) is not None]

    def saver(s, P, opp, c, srcs):
        """For a cautious player casting c: does the mana left still pay for an answer? It decides which lands
        tap, so a generic cost takes the Swamp and leaves Counterspell's UU. None for the other pacings."""
        if s.pacing(P) != "cautious" and not s.styles[P.name].guard:
            return None
        held = [k for k in s.held_answers(P, opp, srcs) if k is not c]
        seen = {}

        def leaves_an_answer(left):
            key = tuple(sorted(left))
            if key not in seen:
                seen[key] = any(s.mana_only(P, k, left) is not None for k in held)
            return seen[key]

        return leaves_an_answer if held else None

    def keep_answer_up(s, P, opp, opts, srcs, first):
        """The plays in opts that leave an answer castable on their turn, by colour as well as count.
        All of opts when there's no answer to keep, when a free one covers us, when we're racing with no
        threat down yet, or when their board gives us no time. A threat waits strategy.MAX_WAIT turns at most."""
        down = s.has_threat(P)
        if down:
            P.waits.clear()
        elif P.posture == "race" or s.styles[P.name].guard or strategy.clock_turns(s, opp) <= 3:
            return opts
        if P.posture == "survive":
            return opts
        if any((castable(P, k, [], opp_turn=True) or (0, 0, ""))[2] in ("pitch", "daze", "alt")
               for k in P.hand if s.answers(P, opp, k)):  # fmt: skip
            return opts
        held = s.held_answers(P, opp, srcs)
        if not held:
            return opts

        def leaves_one(c):
            test = s.saver(P, opp, c, srcs)
            if test is None or (c.get("x_spell") and not c["creature"]):  # X takes everything that's left
                return False
            r = castable(P, c, srcs, from_cmd=(c is P.cmd), prefer=test)
            return bool(r) and test(spend(srcs, r[0]))

        waited = sum(1 for t in P.waits if t < P.turn) >= strategy.MAX_WAIT
        out, held_back = [], False
        for c in opts:
            threat = (c["creature"] or c["pw"]) and "threat" in c["roles"]
            if leaves_one(c) or (threat and not down and waited):
                out.append(c)
                continue
            held_back = True
            if threat and not down:
                P.waits.add(P.turn)
        if held_back and not first and P.told_hold != P.turn:
            P.told_hold = P.turn
            s.tell(P, "keeps", min(held, key=lambda k: k["mv"])["face"], "up", kind="plan")
        return out

    def mana_only(s, P, k, srcs):
        """The mana k costs on the opponent's turn, paid from srcs, or None. Pitch and free modes need no mana."""
        if k.get("spree"):
            r = castable(P, k, srcs, opp_turn=True)
            return r[0] if r else None
        g, pips = cost_of(P, k, opp_turn=True)
        r = can_pay(srcs, g, pips, kind_of(k), P.life, P.floor)
        return r[0] if r else None

    def kills(s, P, k, x):
        """Would removal k hit creature spell x once it's on the battlefield?"""
        if not x["creature"]:
            return False
        fake = dict(card=x, p=x["p"] or 0, t=x["tough"] or 1, kw=set(x["kw"]), token=False, cmd=False, sick=True)
        return s.removal_target(P, types.SimpleNamespace(board=[fake]), k) is fake

    # ---- pilots' habits (4.0.0, strategy.Style)
    def counter_odds(s, P, opp, c, left):
        """The chance opp holds a counterspell it can pay for now that stops c, from what P can see: opp's open
        mana, its hand size and the list it plays. left: P's mana after casting c, for soft counters."""
        if not opp.hand or not opp.untapped or c.get("uncounterable") or static_uncounterable(P, c):
            return 0.0
        unseen, fc = opp.lib + opp.hand, c is P.cmd
        key = tuple(sorted(opp.untapped))
        n = 0
        for k in unseen:
            if "counter" not in k["roles"]:
                continue
            memo = (opp.name, k["face"], key, opp.life <= opp.floor)
            if memo not in s.pay_memo:
                s.pay_memo[memo] = s.mana_only(opp, k, opp.untapped) is not None
            n += bool(s.pay_memo[memo] and counter_legal(k["counter"], c, P, fc, left))
        return 1 - (1 - n / len(unseen)) ** len(opp.hand)

    def key_spell(s, P, c):
        """The commander, a planeswalker, or a threat of KEY_MV or more: what a patient pilot waits to resolve."""
        return c is P.cmd or c["pw"] or ("threat" in c["roles"] and c["mv"] >= strategy.KEY_MV)

    def pilot(s, P, opp, opts, srcs, first):
        """opts without what P's pilot would hold this turn: a key spell into open counter mana, for its
        patience, and creatures past hold_back against a list with sweepers."""
        st = s.styles[P.name]
        if not (st.patience or st.hold_back):
            return opts
        if strategy.clock_turns(s, opp) <= 3 or P.life <= 8:
            return opts  # behind: play around nothing
        waited = sum(1 for t in P.open_waits if t < P.turn)
        bodies = [b for b in P.board if b["card"]["creature"] and b["p"] > 0 and not b["token"]]
        full = bool(
            st.hold_back
            and len(bodies) >= st.hold_back
            and len(opp.lands) >= 3
            and sum("sweeper" in k["roles"] for k in opp.lib + opp.hand) >= strategy.SWEEPERS
            and strategy.clock_turns(s, P) <= 6
        )
        out, why = [], None
        for c in opts:
            key = s.key_spell(P, c)
            if key and waited < st.patience:
                r = castable(P, c, srcs, from_cmd=(c is P.cmd))
                if r and s.counter_odds(P, opp, c, spend(srcs, r[0])) >= strategy.COUNTER_ODDS:
                    P.open_waits.add(P.turn)
                    why = why or (c, "with mana up against it")
                    continue
            if full and c["creature"] and c is not P.cmd:
                why = why or (c, "in case of a sweeper")
                continue
            out.append(c)
        if why:
            P.stats["pilot_waits"] += 1
            if not first and P.told_wait != P.turn:
                P.told_wait = P.turn
                s.tell(P, "holds", why[0]["face"], why[1], kind="plan")
        return out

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
                board_v = board_worth(t) if t and board_worth(t) >= 3 else 0.0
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
        """The spell to cast next under adaptive pacing, or None to stop and keep the rest up."""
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
            s.tell(P, "plans", ", ".join(c["face"] for c in best[1]), "and keeps", best[2], "up", kind="plan")
        elif best[2]:
            s.tell(P, "keeps", best[2], "up", kind="plan")
        return best[1][0] if best[1] else None

    # ---- priorities
    def proactive(P_self, P):
        out = [c for c in P.hand if not c["land"] and (not c["instant"] or c.get("fleeting") or sorcery_like(c))
               and not c["roles"] & {"pump", "ritual"} and not P_self.holds_piece(P, c)]  # fmt: skip
        V = P_self.other(P)
        for c in P.hand:
            if c["instant"] and not c["creature"] and "removal" in c["roles"]:
                t = P_self.removal_target(P, V, c)
                bird = t is not None and t["card"]["creature"] and t["card"].get("ramp") and V.turn <= 3 and c["mv"] <= 2
                if t is not None and (bird or board_worth(t) >= 5):  # a mana creature dies before it's untapped
                    out.append(c)
            elif c["instant"] and c.get("modes") and P_self.sweep_modes(P, V, c) >= 6:
                out.append(c)  # Ashling's Command, when it clears their board
        if P.cmd_zone and P.cmd is not None and P.flash_cmd != P_self.turn_id:
            out.append(P.cmd)
        others = [c for c in out if "silence" not in c["roles"]]
        for c in P.hand:  # Silence first, and only when a spell worth protecting follows it this turn
            if "silence" in c["roles"] and others and P.silence_used != P_self.turn_id:
                out.append(c)
        # discard spells and sorcery removal need targets; handled in cast
        return out

    def priority(s, P, c):
        if "silence" in c["roles"]:
            return 9.8
        if "reanimate" in c["roles"]:
            return 8.8
        if c is P.cmd:
            return 9.6 - 0.75 * P.tax * P.cmd_casts  # at {4} of tax a good card in hand comes first
        if "ramp" in c["roles"] and P.turn <= 3:
            return 9.2
        if "discard" in c["roles"]:
            return 8.5
        if "sweeper" in c["roles"]:
            return 0
        if c["inst_sorc"] and P.storm:
            return 9.0 - 0.2 * c["mv"] if "draw" in c["roles"] else 7.0  # cards first, then the burn with all the copies
        if c["instant"] and c.get("modes") and s.active is P:
            sweep = s.sweep_modes(P, s.other(P), c)
            if sweep >= 6:
                return 4 + min(8.0, sweep)
        if "removal" in c["roles"]:
            t = s.removal_target(P, s.other(P), c) if not c["creature"] and s.active is P else None
            return 7 + (min(5.0, max(0.0, s.menace(s.other(P), t) - 7)) if t is not None else 0)
        lead = s.sage_lead(P)
        if lead is c:
            return 9.7
        if "threat" in c["roles"]:
            copy = min(5.0, s.best_copy(P)) - 1.5 if c["face"] == standard_cards.SPIDER_MAN else 0
            return 4 + threat_value(c) * 0.5 + (3.0 if s.sage_twice(P, c) else 0) + copy
        if "draw" in c["roles"]:
            return 5
        if c["inst_sorc"] and c.get("forge") and not c["roles"]:  # Practiced Offense, Daydream: worth what it does now
            return 3 + min(7.0, s.spell_does(P, s.other(P), c))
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
        mono = len(cols) == 1 and kind not in ("edict", "own")
        if mono and any(AUTO.get(eq["card"]["face"], {}).get("equip_by_colour") for eq in b.get("equips", ())):
            return False  # Dragonfire Blade: hexproof from monocolored
        if kind != "edict" and (b["card"].get("shroud") or protected_from(b, c)):
            return False  # printed protection or shroud: can't be targeted (True-Name Nemesis)
        if kind not in ("edict", "own"):  # hexproof doesn't stop its own controller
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
        if kind == "damage" and protected_from(b, c):
            return True  # a damage sweeper from the player it's protected from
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
                if key == "phase" and pr.get("blink") and b in X.board:
                    card = b["card"]
                    while "_orig" in card:
                        card = card["_orig"]
                    s.kill(X, b, bounce=True, quiet_blink=True)
                    if b["token"]:  # a token that leaves the battlefield ceases to exist
                        return
                    if X.hand and X.hand[-1] is card:
                        X.hand.pop()
                    s.tell(X, "blinks", card["face"], kind="blink")
                    s.enter(X, card, s.other(X), cmd=b["cmd"])
                elif key == "phase":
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
                if j in countered or t["card"].get("uncounterable") or static_uncounterable(t["ctl"], t["card"]) or unc:
                    continue
                soft = k["counter"].get("soft")
                if soft:
                    payer = t["ctl"]
                    if len(payer.untapped) >= soft:
                        if live:
                            payer.untapped = payer.untapped[soft:]
                            s.tell(payer, "pays", f"{{{soft}}}", "for", k["face"], kind="pay")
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
                sum(board_worth(x) if not x["token"] else x["p"] for x in hit) >= 0.5 * b["value"]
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
        flash_cmd = (
            [P.cmd] if P.cmd is not None and P.cmd_zone and P.cmd["instant"] and "counter" in P.cmd["roles"] else []
        )
        for k in P.hand + flash_cmd:  # Ertai Resurrected counters from the command zone
            if "counter" in k["roles"] or "protect" in k["roles"]:
                pass
            else:
                continue
            r = castable(P, k, P.untapped, opp_turn=opp_turn, from_cmd=(k is P.cmd))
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
                    if not counter_legal(
                        k["counter"], t["card"], t["ctl"], t["from_cmd"], t["ctl"].untapped, P.untapped
                    ):
                        continue
                    alt = counter_alt(k["counter"], t["card"], t["ctl"], t["from_cmd"], t["ctl"].untapped, P.untapped)
                    if alt and alt.get("cost") and r[2] == "normal":  # cleave: pay the mode's own cost
                        g, pips = parse_cost(alt["cost"])
                        rc = can_pay(P.untapped, g, pips, True, P.life, P.floor)
                        if not rc:
                            continue
                        r = (rc[0], rc[1], alt.get("label") or "alt_cost")
                        cost = len(rc[0])
                    alts = k["counter"].get("alts") or ()
                    mine_only = k["counter"].get("targets_mine") or (alts and all(x.get("targets_mine") for x in alts))
                    if mine_only and not (t.get("target") is not None and any(t["target"] is x for x in P.board)):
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
            s.bury(P, o["via"])
            P.gy.remove(k)
            return
        if k is P.cmd:
            P.cmd_zone = False
            P.cmd_casts += 1
        else:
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
        """_fight, with the X paid for spell kept: weighing the other player's X spells changes it."""
        x = s.x_paid
        k = s._fight(C, spell, from_cmd, value, target, sweep, sweep_kind)
        s.x_paid = x
        return k

    def _fight(s, C, spell, from_cmd=False, value=3.0, target=None, sweep=None, sweep_kind=None):
        """C has cast `spell` (already paid for). Both players respond until both pass, then the stack resolves.
        Returns the card that countered `spell`, or None. A removal spell's target is locked in s.locked."""
        s.pay_extra(C, spell)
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
                what = stack[o["tgt"]]["card"]["face"] if o["kind"] == "counter" else spell["face"]
                s.tell(
                    P,
                    "responds with",
                    k["face"] + _how(r[2]),
                    "targeting" if o["kind"] != "counter" else "to",
                    what,
                    kind="respond",
                )
                s.pay_response(P, k, r, o)
                s.on_cast(P, k, s.other(P))
                o["threat_cols"] = base["threat_cols"]
                stack.append(o)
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

        def told(j):  # stack[j] countered: told when what countered it resolves, before that card's rider
            X, face = (C, spell["face"]) if j == 0 else (stack[j]["ctl"], stack[j]["card"]["face"])
            if by[j]["face"] == "Subtlety":  # not a counter: its owner puts the spell into the library
                s.say(
                    "Subtlety puts",
                    " ".join(w for w in (s.whose(X, False, face), face) if w),
                    "on top of",
                    "your" if s.labels.get(X.name) == "You" else "its owner's",
                    "library",
                    who=by[j].get("_ctl"),
                    kind="counter",
                )
            else:
                s.tell_card(X, face, "is countered by", by[j]["face"], kind="counter")

        for i in range(len(stack) - 1, 0, -1):  # the top of the stack resolves first
            o = stack[i]
            k = o["card"]
            if i not in countered:
                for j in sorted(countered, reverse=True):
                    if by[j] is k:
                        told(j)
            if i in countered:
                pass
            elif o["kind"] == "counter" and counter_rider(k) and not k.get("modes"):
                s.run_atoms(o["ctl"], s.other(o["ctl"]), counter_rider(k), None, k)
            elif o["kind"] == "counter" and k.get("spree"):
                s.play_spree(o["ctl"], s.other(o["ctl"]), k)
            elif o["kind"] == "counter" and k.get("modes"):
                au = AUTO.get(k["face"], {})
                s.play_modes(o["ctl"], s.other(o["ctl"]), k, au.get("choose", 1) - 1)  # the rest of Cryptic
            if o.get("via"):
                o["ctl"].exile.append(k)
            elif (
                k["creature"] and i not in countered and o["kind"] == "counter"
            ):  # a creature that counters as it enters
                X = o["ctl"]
                s.countering = True
                s.enter(X, k, s.other(X), cmd=(k is X.cmd))
                s.countering = False
                s.other(X).draw(1, X)
            elif k is o["ctl"].cmd:
                o["ctl"].cmd_zone = True
            else:
                s.bury(o["ctl"], k)
            if o["kind"] == "counter" and o["tgt"] == 0 and 0 in countered and by[0] is k:
                o["ctl"].stats["counters_used"] += 1
        if 0 in countered:
            return by[0]
        if target is not None:
            s.locked[id(spell)] = target
        return None

    # ---- response window (one layer: --one-layer, and the 2.6.0 behaviour)
    def pay_extra(s, C, spell):
        """An additional cost with a choice, paid as the spell is cast (Bitter Triumph: discard a card or pay
        3 life). Life while it leaves C comfortably alive, else the worst card in hand."""
        if spell.get("x_life") and getattr(s, "x_paid", 0):
            s.tell(C, "pays", s.x_paid, "life for", spell["face"], kind="pay")
            s.expect(C, -s.x_paid)
            C.life -= s.x_paid
        opts = spell.get("extra_cost")
        if not opts:
            return
        life = next((n for k, n in opts if k == "life"), None)
        disc = next((n for k, n in opts if k == "discard"), None)
        cards = [x for x in C.hand if x is not C.cmd]
        if life is not None and (C.life - life > max(C.floor, 0) + 8 or disc is None or len(cards) < disc):
            s.tell(C, "pays", life, "life for", spell["face"], kind="pay")
            s.expect(C, -life)
            C.life -= life
        elif disc is not None and len(cards) >= disc:
            s.discard_worst(C, disc, why="to pay for " + spell["face"])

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
            s.bury(D, via)
            D.gy.remove(k)
            D.exile.append(k)
            s.tell(
                D,
                "counters",
                s.whose(s.other(D), False, spell["face"]),
                spell["face"],
                "with",
                k["face"],
                "(flashed back with Flashback)",
                kind="counter",
            )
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
        if not k.get("modes") and counter_rider(k):
            s.run_atoms(D, C, counter_rider(k), None, k)
        s.bury(D, k)
        if "soft" in k["counter"]:
            pass
        s.tell(
            D,
            "counters",
            s.whose(s.other(D), False, spell["face"]),
            spell["face"],
            "with",
            k["face"] + _how(mode),
            kind="counter",
        )
        D.stats["counters_used"] += 1
        return k

    def try_trigger_counter(s, D, perm_card, worth):
        if worth < 2:
            return False
        for k in D.hand:
            if k.get("trigger_counter") or SPECIAL.get(k["face"], {}).get("trigger_counter"):
                r = castable(D, k, D.untapped, opp_turn=True)
                if r and r[2] == "normal":
                    s.pay_mana(D, r)
                    D.hand.remove(k)
                    if k["creature"]:
                        s.enter(D, k, s.other(D), sick=True, quiet=True)
                    else:
                        s.bury(D, k)
                    s.tell(
                        D,
                        "counters",
                        s.whose(s.other(D), False, perm_card["face"]),
                        perm_card["face"],
                        "trigger with",
                        k["face"],
                        kind="counter",
                    )
                    return True
        return False

    def other(s, P):
        return s.op if P is s.us else s.us

    # ---- permanents
    def enter(s, P, c, opp, sick=True, quiet=False, cmd=False, escaped=False, token=False):
        cmd = cmd or c is P.cmd and not token  # a commander left in the graveyard and raised by Lively Dirge is still one
        if c["face"] == standard_cards.SPIDER_MAN:
            c = s.mind_swap(P, opp, c)
        c["_was_cast"] = bool(c.pop("_cast", None))
        s._src = c.get("face")
        sp = SPECIAL.get(c["face"], {})
        if sp.get("balemurk"):
            s.balemurk(P)
        if sp.get("etb_mill"):
            milled = [P.lib.pop(0) for _ in range(min(sp["etb_mill"], len(P.lib)))]
            for x in milled:
                s.bury(P, x)
            take = [x for x in milled if sp.get("mill_take") in x["types"] and x in P.gy]
            if take:
                w = max(take, key=lambda x: card_value(P, x))
                P.gy.remove(w)
                P.hand.append(w)
        if cmd:
            s.persistence(P)
        if c.get(
            "mox_diamond"
        ):  # "you may discard a land card instead. If you don't, put it into its owner's graveyard"
            lands = [x for x in P.hand if x["land"]]
            if not lands:
                s.bury(P, c)
                return
            w = min(lands, key=lambda x: card_value(P, x))
            P.hand.remove(w)
            s.discarded(P, w)
            s.bury(P, w)
        if c.get("one_shot") and not c["creature"]:  # Lotus Petal: mana once, kept until it's wanted
            P.untapped = P.untapped + [x + "*" for x in c["one_shot"]]
            s.bury(P, c)
            return
        if c["creature"] or c["pw"] or "threat" in c["roles"] or c.get("ramp") or sp.get("ramp"):
            if (c.get("ramp") or sp.get("ramp")) and not c["creature"]:
                col = sp.get("ramp") or c["ramp"]
                late = "Aura" in c.get("sub", ()) or re.search(r"enters tapped", c.get("text") or "")
                for _ in range(sp.get("ramp_n", 1)):
                    P.rocks.append((col, P.turn + (1 if late else 0)))
                    P.rock_cards.append(c)
                    if sp.get("ramp_is") and not late and s.active is P:
                        P.untapped = P.untapped + [sp["ramp_is"] + "!"]
                    drum = AUTO.get(c["face"], {}).get("needs_creature")
                    if (
                        not late
                        and s.active is P
                        and (not drum or any(b["card"]["creature"] and not b.get("tapped") for b in P.board))
                    ):
                        P.untapped = P.untapped + [col]
            if c["creature"] or c["pw"] or not (c.get("ramp") or sp.get("ramp")):
                p = c["p"] if c["p"] is not None else (s.goyf(P, opp, sp) if sp.get("goyf") else 1)
                t = c["tough"] if c["tough"] is not None else p + 1
                P.board.append(
                    dict(
                        card=c,
                        p=p,
                        t=t,
                        sick=sick and "Haste" not in c["kw"] and not s.gy_haste(P),
                        kw=set(c["kw"]),
                        token=token,
                        cmd=cmd,
                        loyalty=(c.get("loyalty") or c["mv"] + 1) if c["pw"] else None,
                        uid=s.next_uid(),
                        since=s.turn_id,
                        ramp=(sp.get("ramp") or c.get("ramp")) if c["creature"] else None,  # a mana creature
                        goyf_base=p if sp.get("goyf") and c["p"] is None else None,
                    )
                )
                if AUTO.get(c["face"], {}).get("fading"):
                    P.board[-1]["fade"] = AUTO[c["face"]]["fading"]
                if c.get("tapped_off_turn") and s.active is not P:
                    P.board[-1]["tapped"] = True
                if c.get("prepares"):
                    P.board[-1]["prepared"] = True
                shield = AUTO.get(c["face"], {}).get("etb_shield")
                if shield:
                    P.board[-1]["kw"].add(shield)
                    P.board[-1]["shield"] = True
                if c.get("x_creature"):  # Walking Ballista: X +1/+1 counters
                    n = getattr(s, "x_paid", 0) if not quiet and s.x_card is c else 0
                    b = P.board[-1]
                    b["p"], b["t"], b["counters"] = b["p"] + n, b["t"] + n, {"P1P1": n}
                    if b["t"] <= 0:
                        s.kill(P, b)
                if not c["creature"] and AUTO.get(c["face"], {}).get("aura") and not c.get("tether"):
                    s.wear(P, P.board[-1])
                by = AUTO.get(c["face"], {}).get("etb_counters_by")
                if by and c["creature"] and s.val(by, P, c) > 0:  # Callous Sell-Sword
                    b, n = P.board[-1], s.val(by, P, c)
                    b["p"], b["t"], b["counters"] = b["p"] + n, b["t"] + n, {"P1P1": n}
                ec = AUTO.get(c["face"], {}).get("etb_counters")
                if ec and c["creature"]:  # enters with +1/+1 or -1/-1 counters (CR 122.1)
                    b = P.board[-1]
                    b["p"] += ec[0]
                    b["t"] += ec[1]
                    b["counters"] = {ec[2]: ec[3]}
                    if b["t"] <= 0:
                        s.kill(P, b)
        else:
            s.bury(P, c)
        if c["face"] == "Deadpool, Trading Card" and P.board and P.board[-1]["card"] is c:
            swapped = s.deadpool_swap(P, opp, P.board[-1])
            if swapped is not None:
                c, sp = swapped, SPECIAL.get(swapped["face"], {})
        etb_worth = sum(
            1
            for k in (
                "etb_draw",
                "etb_token",
                "etb_ping",
                "etb_discard",
                "kefka",
                "monarch",
                "chaos",
                "wasp",
                "bowmasters",
            )
            if k in sp
        ) * 2 + sp.get("etb_draw", 0)
        if c.get("removal") and c["creature"]:
            etb_worth += 3
        etb_worth += 2 * len(AUTO.get(c["face"], {}).get("etb", []))
        if s.countering or etb_worth and s.try_trigger_counter(opp, c, etb_worth):
            return
        if sp.get("etb_draw"):
            P.draw(sp["etb_draw"], opp)
        if sp.get("atraxa"):
            s.atraxa(P)
        if sp.get("etb_tutor_sub"):
            pool = [x for x in P.lib if sp["etb_tutor_sub"] in x.get("sub", ())]
            if pool:
                w = max(pool, key=lambda x: card_value(P, x))
                if s.search_library(P, w) is not None:
                    P.hand.append(w)
        if sp.get("etb_discard_self"):
            s.discard_worst(P, sp["etb_discard_self"])
        if sp.get("etb_life"):
            P.life += sp["etb_life"]
        if sp.get("etb_land"):
            ls = [x for x in P.hand if x["land"] and "fetch" not in x["land"][0]]
            if ls:
                l = ls[0]
                P.hand.remove(l)
                P.lands.append(dict(info=l["land"][0], ready=P.turn, name=l["face"], card=l))
                s.tell(P, "puts", l["face"], "onto the battlefield", kind="land_extra")
                s.landfall(P, opp)
        if sp.get("etb_token"):
            s.token(P, *sp["etb_token"])
        if sp.get("monarch"):
            P.monarch = True
            opp.monarch = False
            s.tell(P, "becomes the monarch", kind="monarch")
        # evoked, {U/B}{U/B} spends UU or BB, so one trigger fires; cast, both do when the mana was there for both
        one = c["face"] == "Deceit" and (s.evoking or not c.get("_both", True))
        bounce_first = (
            one
            and s.removal_target(P, opp, c) is not None
            and (not any(not x["land"] for x in opp.hand) or threat_value(s.removal_target(P, opp, c)["card"]) >= 4)
        )
        if sp.get("etb_discard") and not bounce_first:
            s.take_card(opp, P)
        if sp.get("bowmasters"):
            s.bowmasters(P, opp)
        if sp.get("kefka"):
            s.kefka(P, opp)
        if sp.get("chaos"):
            s.chaos(P, opp, c)
        if sp.get("wasp") and P.board and P.board[-1]["card"] is c:
            s.wasp(P, opp, P.board[-1])
        if sp.get("etb_ping"):
            here = next(
                (b for b in reversed(P.board) if b["card"] is c), None
            )  # None: gone before its trigger resolved
            n = sp["etb_ping"] if sp["etb_ping"] != "power" else here["p"] if here else c["p"] or 0
            if n > 0:
                s.damage_best(opp, n, P, src=dict(c, _label=_face(here)) if here else c)
        if c["creature"] and "Lhurgoyf" in c.get("sub", ()) and P.board and P.board[-1]["card"] is c:
            for b in list(P.board):  # Pyrogoyf: "this or another Lhurgoyf creature you control enters"
                if b["card"] is not c and SPECIAL.get(b["card"]["face"], {}).get("etb_ping") == "power":
                    s.damage_best(opp, P.board[-1]["p"], P, src=c)
        if sp.get("bowmasters"):
            s.locked.pop(id(c), None)  # its damage was dealt above
        elif c["creature"] and c.get("removal") and not (one and not bounce_first):
            s.apply_removal(P, opp, c)
        names = AUTO.get(c["face"], {}).get("static", ())
        if any(a[0] == "name_tax" or (a[0] == "no_activate" and a[3]) for a in names) and P.board:
            if P.board[-1]["card"] is c:
                acts = [b for b in opp.board if AUTO.get(b["card"]["face"], {}).keys() & {"loyalty", "activated"}]
                if any(a[0] == "no_activate" for a in names) and acts:
                    P.board[-1]["named"] = max(acts, key=lambda b: board_worth(b))["card"]["face"]
                elif opp.cmd is not None:
                    P.board[-1]["named"] = opp.cmd["face"]  # name their commander
        if AUTO.get(c["face"], {}).get("equip_token") and P.board and P.board[-1]["card"] is c:
            eq = P.board[-1]
            s.token(P, *AUTO[c["face"]]["equip_token"])
            s.attach(P, eq, P.board[-1])
        me = next((b for b in reversed(P.board) if b["card"] is c), None)
        if staples.CARDS.get(c["face"], {}).get("in"):
            s.handled = []  # what its own trigger moves, not something before it
        if AUTO.get(c["face"], {}).get("etb"):
            src = P.board[-1] if P.board and P.board[-1]["card"] is c else None
            if c.get("tether"):
                s.last_reanimated = None
            s.run_atoms(P, opp, AUTO[c["face"]]["etb"], src, c)
            if c.get("tether") and src is not None:
                s.tether(P, src, c["tether"])
        if any(k.startswith("parallax") for k in AUTO.get(c["face"], ())) and P.board and P.board[-1]["card"] is c:
            s.parallax(P, opp)
        if is_artifact(c):
            s.arrived(P, me)
        s.staple_in(P, opp, c, me)
        if me is not None and c["legendary"]:
            s.legend_rule(P, me)
        if me is not None and AUTO.get(c["face"], {}).get("chapters") and any(x is me for x in P.board):
            s.saga_enter(P, opp, me)
        if "Offspring" in c.get("_paid", ()) and not token:  # a 1/1 token copy
            s.enter(P, dict(c, p=1, tough=1, _paid=(), _copied=True), opp, token=True)
        if c["creature"] or not c["inst_sorc"]:
            s.creature_entered(P, opp, c, me)
        if c.get("free_creature"):
            s.free_creature(P, opp, c)
        s.refresh_statics()
        if (
            (sp.get("sac_unless_escaped") or c.get("sac_unless_escaped"))
            and not escaped
            and any(b["card"] is c for b in P.board)
        ):
            P.board = [b for b in P.board if b["card"] is not c]
            s.tell(
                P,
                "sacrifices",
                c["face"],
                "(it didn't escape)" + (" and returns it to the command zone" if cmd else ""),
                kind="leaves",
            )
            if cmd:
                P.cmd_zone = True
            else:
                s.bury(P, c)

    def deadpool_swap(s, P, opp, dp):
        """Deadpool, Trading Card: as it enters, exchange text boxes with the opponent's best creature.

        Deadpool keeps its 5/3 body and gets the other creature's abilities and keywords; that creature
        keeps its body and gets Deadpool's text (lose 3 life each upkeep). Every swap seen in coverage
        (2026-12) targeted the opponent's creature, so that is the only choice modelled.
        """

        def score(b):
            sp = SPECIAL.get(b["card"]["face"], {})
            v = board_worth(b) + (4 if sp else 0) + (3 if b["cmd"] else 0)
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
            dp["goyf_base"] = dp["p"]
        t.pop("goyf_base", None)
        if tc["p"] is None:  # a characteristic-defining */* without its text is 0
            t["p"], t["t"] = 0, (tc["tough"] or 1) if isinstance(tc["tough"], int) else 1
        s.tell(P, "swaps Deadpool's text box with", s.whose(opp, False, tc["face"]), tc["face"], kind="trigger")
        P.stats["deadpool_swaps"] += 1
        return new_dp

    def refresh_goyfs(s):
        """A Lhurgoyf's power and toughness are a characteristic-defining ability: they follow the graveyards all
        game. Counters, Auras and Equipment stay on top of it (Deadpool wearing Pyrogoyf's text, with a Phoenix)."""
        for X in (s.us, s.op):
            if not isinstance(X, Player):
                continue
            for b in X.board:
                sp = SPECIAL.get(b["card"]["face"], {})
                if not sp.get("goyf") or b.get("goyf_base") is None:
                    continue
                new = s.goyf(X, s.other(X), sp)
                d = new - b["goyf_base"]
                if d:
                    b["p"] += d
                    b["t"] += d
                    b["goyf_base"] = new

    def goyf(s, P, opp, sp):
        pool = P.gy + (opp.gy if sp.get("goyf") == "all" else [])
        return len({t for c in pool for t in c["types"]})

    def token(s, P, p, t, kw=(), name=None, colors=(), artifact=False):
        """A creature token: name and colours are what it's called and its colour, for the log and the replay."""
        label = name or "Creature"
        P.board.append(
            dict(
                card=dict(
                    name="token",
                    face=label,
                    creature=True,
                    types=("Artifact", "Creature") if artifact else ("Creature",),
                    sub=tuple(label.split()),
                    kw=set(kw),
                    mv=0,
                    colors=tuple(colors),
                    roles={"threat"},
                    p=p,
                    tough=t,
                    pw=False,
                    legendary=False,
                ),
                p=p,
                t=t,
                sick="Haste" not in kw,
                kw=set(kw),
                token=True,
                cmd=False,
                loyalty=None,
                uid=s.next_uid(),
                since=s.turn_id,
            )
        )
        s.tell(
            P,
            "creates",
            f"a {p}/{t} {label} token" + (f" with {', '.join(k.lower() for k in sorted(kw))}" if kw else ""),
            kind="token",
        )
        made = P.board[-1]
        if artifact:
            s.arrived(P, made)
        s.creature_entered(P, s.other(P), made["card"], made)
        return made

    def balemurk(s, P):
        """Overlord of the Balemurk: mill four, then may return a non-Avatar creature card or a planeswalker card."""
        for _ in range(min(4, len(P.lib))):
            s.bury(P, P.lib.pop(0))
        s.tell(P, "mills four cards", kind="look")
        cr = [x for x in P.gy if (x["creature"] and "Avatar" not in x.get("sub", ())) or x["pw"]]
        if cr:
            b = max(cr, key=lambda x: threat_value(x))
            P.gy.remove(b)
            P.hand.append(b)
            s.tell(P, "returns", b["face"], "from the graveyard to hand", kind="regrow")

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
            s.pay_mana(P, r)
            gained = b["p"] - (b["card"]["p"] or 0)
            b["card"] = dict(b["card"], face="Green Goblin", p=3, tough=3, _orig=b["card"])
            b["p"], b["t"] = 3 + gained, 3 + gained
            b["kw"] |= {"Flying", "Menace"}
            s.tell(P, "transforms Norman Osborn into Green Goblin", kind="ability")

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
                s.pay_mana(P, r)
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
                host = max(hosts, key=lambda b: (b["cmd"], board_worth(b)))
                host["p"] += 2
                host["t"] += 2
                host["kw"] |= {"Flying", "Haste"}
                host["sick"] = False
                host.setdefault("auras", []).append(ph)
                s.tell(P, "bestows Detective's Phoenix from the graveyard on", _face(host), kind="cast")

    def persistence(s, P):
        """Vivi's Persistence: when your commander enters or attacks, pay {2} to return it to hand."""
        for x in list(P.gy):
            if x["face"] == "Vivi's Persistence" and len(P.untapped) >= 2:
                P.untapped = P.untapped[2:]
                P.gy.remove(x)
                P.hand.append(x)
                s.tell(P, "pays {2} to return Vivi's Persistence to hand", kind="trigger")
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
                s.bury(X, w)
                disc.append(w)
        types = {t for c in disc for t in c["types"]}
        if s.trace or s.record:
            gone = {id(c): c for c in disc}
            mine = next((c["face"] for c in disc if c in P.gy or c in P.exile), None)
            theirs = (
                next((c["face"] for c in gone.values() if c["face"] != mine), None)
                if len(disc) > 1 or not mine
                else None
            )

            def part(X, card):
                you = s.labels.get(X.name) == "You"
                who = "you" if you else s.name_of(X)
                return (
                    f"{who} {'discard' if you else 'discards'} {card}"
                    if card
                    else f"{who} {'have' if you else 'has'} no cards"
                )

            n = len(types)
            s.say(
                "Kefka's trigger:",
                part(P, mine),
                "and",
                part(opp, theirs),
                f"({n} card type{'' if n == 1 else 's'})" if n else "(nothing to draw for)",
                who=P,
                kind="trigger",
            )
        s._src = "Kefka, Court Mage"
        P.draw(len(types), opp)
        for c in disc:
            if c in P.gy:
                s.mayhem(P, opp, c)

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
        s.tell(P, "casts", c["face"], "from the graveyard with mayhem (Green Goblin)", kind="cast")
        P.untapped, ok = s.cast(P, cheap, P.untapped, opp)
        if not ok and cheap in P.hand:
            P.hand.remove(cheap)
            s.bury(P, c)

    def discard_worst(s, P, k, why=""):
        P.discard_turn = s.turn_id if k and P.hand else P.discard_turn
        s._discard_worst(P, k, why)

    def _discard_worst(s, P, k, why=""):
        gone = []
        s.handled = []
        for _ in range(k):
            if P.held():
                w = min(P.held(), key=lambda c: s.discard_value(P, c))
                P.hand.remove(w)
                gone.append(w)
                s.handled.append(w)
                if not s.madness(P, w):
                    s.bury(P, w)
        if gone:
            s.tell(P, "discards", _names([w["face"] for w in gone]), why, kind="discard")
            s.discard_triggers(P, gone)

    def brutality(s, P, V, c):
        """Collective Brutality, escalated by discarding our least useful card when we have one worth pitching.
        Modes in order of value: kill a toughness-2 creature, take an instant or sorcery, drain 2."""
        modes = []
        t = s.removal_target(P, V, dict(c, removal=dict(kind="shrink", n=2)))
        if t is not None:
            modes.append(("kill", board_worth(t) if not t["token"] else t["p"] + 1, t))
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
                s.bury(P, w)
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
        nl = [c for c in V.held() if discard_ok(c, flt)]
        if not nl:
            V.stats["discard_whiffs"] += 1
            s.say(
                s.name_of(V),
                "reveal" if s.name_of(V) == "You" else "reveals",
                "a hand with nothing it can take",
                who=P,
                kind="discard",
            )
            return
        b = max(nl, key=lambda c: card_value(V, c))
        V.hand.remove(b)
        (V.exile if exile else V.gy).append(b)
        if exile:
            s.tell(P, "exiles", b["face"], "from", s.whose(V, False), "hand", kind="discard")
        else:
            s.tell(P, "makes", s.obj(V), "discard", b["face"], kind="discard")

    def vanilla_target(s, V, p, t, flt):
        """The creature of V's most worth turning into a vanilla p/t (Oko's +1), or None if none gains by it."""
        tg = [
            b
            for b in V.board
            if b["card"]["creature"] and "Hexproof" not in b["kw"] and flt.match(b["card"], ("opp",))
            and not b["card"]["face"].endswith("(vanilla)")
        ]  # fmt: skip
        best = max(tg, key=lambda b: board_worth(b), default=None)
        if best is None or board_worth(best) <= 1 + p + 0.5 * t + 1:
            return None
        return best

    def atraxa(s, P):
        """Atraxa enters: reveal the top ten; for each card type, may put a card of that type into hand (one card
        per type, so a card with two types fills one). The rest go to the bottom in a random order."""
        seen = [P.lib.pop(0) for _ in range(min(10, len(P.lib)))]
        took = set()  # indexes: copies of a card can be the same object
        for t in ("Land", "Creature", "Planeswalker", "Instant", "Sorcery", "Artifact", "Enchantment", "Battle"):
            pool = [i for i, x in enumerate(seen) if t in x["types"] and i not in took]
            if pool:
                took.add(max(pool, key=lambda i: card_value(P, seen[i])))
        P.hand += [seen[i] for i in sorted(took)]
        s.tell_card(
            P,
            "Atraxa, Grand Unifier",
            "reveals",
            len(seen),
            "cards;",
            s.name_of(P).lower() if s.name_of(P) == "You" else s.name_of(P),
            s.v(P, "takes"),
            _names([seen[i]["face"] for i in sorted(took)]) or "nothing",
            kind="draw",
        )
        rest = [x for i, x in enumerate(seen) if i not in took]
        s.rng.shuffle(rest)
        P.lib += rest
        P.stats["atraxa_cards"] += len(took)

    def phelia(s, P, V, a, blockers):
        """Phelia attacks: exile up to one other target nonland permanent; it returns under its owner's
        control at the next end step (a token doesn't). P's pick: the blocker that would stop the most,
        else their best permanent. Phelia gets a +1/+1 counter only for a card of P's, which this never picks."""
        cands = [b for b in V.board if not b["card"].get("land") and not kw_has(b, "hexproof")
                 and not (b["card"]["creature"] and b.get("phased"))]  # fmt: skip
        worth = lambda b: board_worth(b) if not b["token"] else b["p"] + 0.5 * b["t"]
        blk = [b for b in cands if b in blockers]
        pick = max(blk or cands, key=worth, default=None)
        own = max(
            (b for b in P.board if b is not a and not b["token"]), key=lambda b: s.blink_value(P, b), default=None
        )
        if (
            own is not None
            and s.blink_value(P, own) + 1.5 > (0.5 * worth(pick) if pick is not None else 0) + (2 if blk else 0)
            and s.blink_value(P, own) > 0
        ):
            P.board = [b for b in P.board if b is not own]
            s.let_go(P, own)
            s.flickered.append((P, own["card"], own["cmd"]))
            a["phelia_counter"] = True
            s.tell_card(P, "Phelia", "exiles", own["card"]["face"], "until the end step", kind="trigger")
            return
        if pick is None:
            return
        s.let_go(V, pick)
        if any(b is pick for b in blockers):
            blockers[:] = [b for b in blockers if b is not pick]
        if not any(b is pick for b in V.board):
            return  # Animate Dead: its creature's death took it to the graveyard
        V.board = [b for b in V.board if b is not pick]
        if not pick["token"]:
            s.flickered.append((pick.get("owner", V), pick["card"], pick["cmd"]))
        s.tell_card(P, "Phelia", "exiles", pick["card"]["face"], "until the end step", kind="trigger")

    def bowmasters(s, P, V):
        """Orcish Bowmasters' trigger: 1 damage to any target (a creature or planeswalker it kills, else the
        player), then amass Orcs 1: a +1/+1 counter on P's Army, or a new 0/0 Orc Army with one."""
        s.damage_best(V, 1, P, src=dict(face="Orcish Bowmasters", colors=("B",)))
        army = next((b for b in P.board if b.get("army")), None)
        if army is None:
            army = s.token(P, 0, 0, (), "Orc Army", ("B",))
            army.update(army=True, sick=True)
        army["p"] += 1
        army["t"] += 1
        P.stats["bowmasters_triggers"] += 1

    def damage_best(s, V, n, P, src=None, players=True, flt=None):
        """n damage from P's source src to the target worth most: a creature or planeswalker of V's it kills,
        else V (when the source may hit players). Hexproof, shroud, protection and indestructible are respected."""
        src = src or dict(face="the trigger", colors=())
        dmg = dict(src, removal=dict(kind="damage", n=n))

        spare = len(P.untapped) if isinstance(P, Player) else 99

        def ok(b):
            rel = ("opp", "token") if b["token"] else ("opp",)
            if flt is not None and not matches(b["card"], flt, rel) or not s.can_hit(dmg, b, V):
                return False
            return affords_ward(P, V, b) and b["card"].get("ward_mana", 0) <= spare

        n = s.axonil(P, V, src, n, players)
        tg = [b for b in V.board if b["card"]["creature"] and b["t"] <= n and ok(b)]
        tg += [b for b in V.board if b["card"]["pw"] and 0 < (b.get("loyalty") or 0) <= n and ok(b)]
        if players and (s.to_face or n >= V.life):
            tg = []
        if tg:
            b = max(tg, key=lambda b: board_worth(b) if not b["token"] else b["p"])
            s.aimed_at(V, P, b)
            if b not in V.board:
                return
            w, wm = ward_life(V, b), b["card"].get("ward_mana", 0)
            if w:
                s.tell(P, "pays", w, "life for ward", kind="pay")
                s.expect(P, -w)
                P.life -= w
            if wm:
                s.tell(P, "pays", f"{{{wm}}} for ward", kind="pay")
                P.untapped = P.untapped[wm:]
            s.say(
                src.get("_label") or src["face"],
                "deals",
                n,
                "damage to",
                s.whose(V, False, _face(b)),
                _face(b),
                who=P,
                kind="damage",
            )
            s.kill(V, b)
        elif players:
            s.say(src.get("_label") or src["face"], "deals", n, "damage to", s.obj(V), who=P, kind="damage")
            s.expect(V, -n)
            V.life -= n
            s.burned(P, V)

    def chaos(s, P, V, src):
        """Chaos Defiler's Battle Cannon, 1v1: P picks one nonland permanent V controls and it's destroyed.
        No target, so hexproof and ward don't apply; indestructible and phasing do."""

        def rank(b):
            v = board_worth(b) if not b["token"] else b["p"] + 0.5 * b["t"]
            return v + (10 if powerful_thief(b) else 0) - (20 if swapped_victim(b) else 0)

        live = [b for b in V.board if not (isinstance(V, Player) and s.shielded(V, b, src, "destroy"))]
        if live:
            b = max(live, key=rank)
            if rank(b) > 1 or not V.rocks:
                s.tell_card(
                    P, src["face"], "destroys", s.whose(V, False, b["card"]["face"]), b["card"]["face"], kind="removal"
                )
                s.kill(V, b)
                return
        if V.rocks:
            V.rocks.pop()
            s.tell_card(P, src["face"], "destroys", s.whose(V, False), "mana rock", kind="removal")

    def wasp(s, P, V, me):
        """The Wondrous Wasp: tap the opponent's best creature; it loses all abilities while the Wasp stays.
        Targets, so hexproof, phasing and ward (paid in life) apply."""

        def rank(b):
            v = board_worth(b) + (4 if SPECIAL.get(b["card"]["face"]) else 0)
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
            and affords_ward(P, V, b)
        ]
        if not cands:
            return
        b = max(cands, key=rank)
        w = ward_life(V, b)
        if w:
            s.tell(P, "pays", w, "life for ward", kind="pay")
            s.expect(P, -w)
            P.life -= w
        b["tapped"] = True
        blank(b, me)
        s.tell_card(
            P, "The Wondrous Wasp", "taps", b["card"]["_orig"]["face"] + ", which loses all abilities", kind="trigger"
        )

    def kill(s, V, b, bounce=False, exiled=False, quiet_blink=False, tuck=None, why=""):
        """b leaves V's battlefield (_kill), then what watches for it: sacrifices, deaths, a Treasure's mana."""
        here = any(x is b for x in V.board)
        s._kill(V, b, bounce, exiled, quiet_blink, tuck, why)
        if here and not any(x is b for x in V.board):
            s.gone(V, b, died=not bounce and not exiled and tuck is None, sacrificed="sacrificed" in why, bounce=bounce)

    def _kill(s, V, b, bounce=False, exiled=False, quiet_blink=False, tuck=None, why=""):
        """b leaves V's battlefield: dies, or is bounced, exiled, or tucked into the library (tuck = how many
        cards down; -1 the bottom)."""
        if tuck is not None:
            bounce = True  # leaves without dying: no dies triggers, no graveyard
        if b not in V.board:
            return
        if not bounce and not exiled and "sacrificed" not in why and b["t"] > 0:
            armor = next(
                (a for a in b.get("worn", ()) if AUTO.get(a["card"]["face"], {}).get("umbra") and a in V.board), None
            )
            if armor is not None:  # umbra armor: the Aura is destroyed instead
                s.unwear(armor)
                V.board.remove(armor)
                s.tell_card(V, armor["card"]["face"], "is destroyed to save", _face(b), kind="leaves")
                s.bury(V, armor["card"])
                return
        V.board.remove(b)
        V.revolt_turn = s.turn_id  # a permanent of V's left the battlefield
        s.release(b)
        if b.get("manland") is not None:  # a creature land that dies is a land lost
            V.lands = [l for l in V.lands if l is not b["manland"]]
        s.targeted_power = b["p"]
        s.handled = [b["card"]]
        if b.get("attached") is not None:  # an Equipment leaving takes its bonus with it
            s.detach(b)
        if b.get("on") is not None:  # and so does an Aura
            s.unwear(b)
        raised = b.pop("animates", None)  # Animate Dead leaves: the creature it raised is sacrificed
        for aura in list(b.get("worn", ())):  # its Auras go to the graveyard (CR 704.5m)
            aura["on"] = None
            if aura in V.board:
                V.board.remove(aura)
                s.bury(V, aura["card"])
        if raised is not None and raised in V.board:
            s.kill(V, raised, why="is sacrificed")
        eq_dies = []
        for eq in list(b.get("equips", ())):  # equipment stays; "whenever equipped creature dies" fires
            eq["attached"] = None
            if not bounce and not exiled and AUTO.get(eq["card"]["face"], {}).get("equip_dies"):
                eq_dies.append(eq)  # after the creature has left: Skullclamp's draw follows the death
        for X in (s.us, s.op):  # the Wasp left: what it blanked gets its abilities back
            for e in X.board:
                if e.get("blank", {}).get("src") is b:
                    unblank(e)
                    s.tell_card(X, e["card"]["face"], "gets its abilities back", kind="trigger")
        if not b["token"]:
            V.stats["threats_lost"] += 1
        if b["token"]:
            if s.trace or s.record:
                how = (
                    ("returns to hand" if b.get("earth") is not None else "returns to hand and ceases to exist")
                    if bounce or tuck is not None
                    else ("is exiled" if exiled else "dies")
                )
                if s._tokens_gone is not None and how == "dies" and not why:
                    s._tokens_gone.append((V, _face(b)))
                else:
                    land = b.get("earth") is not None
                    s.tell_card(V, _face(b) + ("" if land else " token"), why or how, kind="leaves")
            for eq in eq_dies:
                s.run_atoms(V, s.other(V), AUTO[eq["card"]["face"]]["equip_dies"], eq, eq["card"])
            return
        if not bounce and SPECIAL.get(b["card"]["face"], {}).get("chaos"):
            o = s.other(V)
            if not s.try_trigger_counter(o, b["card"], 2):
                s.chaos(V, o, b["card"])
        card = b["card"]
        while "_orig" in card or card.get(
            "orig"
        ):  # text swapped by Deadpool, or an Elk: the printed card goes to the zone
            card = card.get("_orig") or card["orig"]
        for aura in b.get("auras", []):  # bestowed auras become creatures
            s.enter(V, aura, s.other(V), sick=False)
        Z = b.get("owner", V)  # a stolen creature goes to its owner's zones
        if b["cmd"] and not (bounce or exiled) and s.cmd_stays(Z, card):
            s.bury(Z, card)  # Slimefoot and Squee: its own ability brings it back
        elif b["cmd"]:
            Z.cmd_zone = True
            if quiet_blink:
                Z.cmd_zone = False  # blinked: it comes straight back
        elif tuck is not None:
            Z.lib.insert(len(Z.lib) if tuck < 0 else min(tuck, len(Z.lib)), card)
        elif bounce:
            Z.hand.append(card)
        elif exiled:
            Z.exile.append(card)
        else:
            s.bury(Z, card)
        if s.trace or s.record:
            if tuck is not None:
                how = (
                    "goes to the bottom of the library"
                    if tuck < 0
                    else f"goes into the library {_nth(tuck)} from the top"
                )
            elif b["cmd"]:
                how = "returns to the command zone"
            else:
                how = (
                    "returns to hand"
                    if bounce
                    else "is exiled"
                    if exiled
                    else ("dies" if b["card"]["creature"] else "is put into the graveyard")
                )  # only creatures die
            if why and how in ("dies", "is put into the graveyard"):
                how = why
            s.tell_card(V, _face(b), how, kind="leaves")
        for eq in eq_dies:
            s.run_atoms(V, s.other(V), AUTO[eq["card"]["face"]]["equip_dies"], eq, eq["card"])
        if not bounce and not exiled and AUTO.get(b["card"]["face"], {}).get("dies"):
            s.run_atoms(V, s.other(V), AUTO[b["card"]["face"]]["dies"], None, b["card"])

    def keep_one_each(s, X, kinds):
        """Cataclysm for X: keep the best permanent of each listed type (one card fills one choice), sacrifice the
        rest: creatures and other permanents, lands and mana rocks."""
        items = [("board", b, b["card"]) for b in X.board] + [
            ("land", l, l.get("card") or {"types": ("Land",)}) for l in X.lands
        ]
        items += [("rock", i, c) for i, c in enumerate(X.rock_cards)]

        def worth(it):
            kind, e, c = it
            if kind == "board":
                return threat_value(c, e["cmd"]) if not e["token"] else e["p"] + 0.5 * e["t"]
            return len(e["info"]["c"]) if kind == "land" else 1

        kept = []
        for t in kinds:
            pool = [it for it in items if t in (it[2].get("types") or ()) and all(it[1] is not k[1] for k in kept)]
            if pool:
                kept.append(max(pool, key=worth))
        gone = [it for it in items if all(it[1] is not k[1] for k in kept)]
        names = []
        for kind, e, c in gone:
            if kind == "board":
                s.kill(X, e, why="is sacrificed")
            elif kind == "land":
                X.lands.remove(e)
                s.bury(X, c)
                names.append(e["name"])
        rocks = sorted((i for kind, i, c in gone if kind == "rock"), reverse=True)
        for i in rocks:
            c = X.rock_cards.pop(i)
            if i < len(X.rocks):
                X.rocks.pop(i)
            s.bury(X, c)
            names.append(c["face"])
        if names:
            s.tell(X, "sacrifices", _names(names), kind="leaves")
        X.untapped = [x for x in X.untapped][: len(X.sources())]

    def tokens_died(s):
        """Tell the tokens a sweeper killed, one line per player and name: 'Slimefoot's 4 Saproling tokens die'."""
        gone, s._tokens_gone = s._tokens_gone or [], None
        groups = {}
        for V, name in gone:
            groups.setdefault((V.name, name), [V, 0])[1] += 1
        for (_, name), (V, k) in groups.items():
            if k == 1:
                s.tell_card(V, name + " token", "dies", kind="leaves")
            else:
                s.say(s.whose(V, True, face=name), k, name, "tokens die", who=V, kind="leaves")

    def removal_target(s, P, V, c, plain=False):
        """The permanent of V's that c would remove, or None. plain: as c stands, without weighing an optional cost."""
        if not plain and (c.get("kicker") or c.get("bargain")) and any(x is c for x in getattr(P, "hand", ())):
            c["_paid"] = (("Kicked",) if c.get("kicker") and s.can_kick(P, c) else ()) + (
                ("Bargain",) if c.get("bargain") and s.bargain_fodder(P) is not None else ()
            )
        if c.get("modes") and AUTO.get(c["face"], {}).get("modes"):
            # a modal removal spell (Sheoldred's Edict): the best target any of its removal modes has
            best = None
            for m in AUTO[c["face"]]["modes"]:
                for a in m or ():
                    if a[0] in ("removal", "ping"):  # Flame of Anor's 5 damage, Kolaghan's Command's 2
                        rm = a[1] if a[0] == "removal" else dict(kind="damage", n=a[1], flt=a[2])
                        t = s.removal_target(P, V, dict(c, modes=False, removal=rm))
                        if t is not None and (
                            best is None or board_worth(t) > board_worth(best)
                        ):
                            best = t
            return best
        rm = c.get("removal") or SPECIAL.get(c["face"], {}).get("removal")
        if not rm:
            return None
        if (
            c.get("x_spell")
            and not c.get("x_mv")
            and not c.get("converge")
            and any(x is c for x in getattr(P, "hand", ()))
        ):
            r = castable(P, c, P.untapped, opp_turn=s.active is not P)
            s.x_paid = len(P.untapped) - len(r[0]) if r else 0  # not what the last X spell paid
        if c.get("x_life") and any(x is c for x in getattr(P, "hand", ())):
            # Fire Covenant: what its kills cost, or the most we'd pay when it's one creature weighed on its own
            s.x_paid = s.life_for_x(P, V, c) if isinstance(V, Player) else max(0, min(8, P.life - max(P.floor, 0) - 3))
        if c.get("converge") and isinstance(P, Player):  # Prismatic Ending: as many colours as P could spend on it
            s.converge = s.colours_payable(P) if any(x is c for x in P.hand) else s.converge
        cands = []
        for b in V.board:
            bc = b["card"]
            if rm.get("flt") is not None:
                rel = ("opp", "token") if b["token"] else ("opp",)
                rel += ("tapped",) if b.get("tapped") else ("untapped",)
                if s.active is V and not b.get("tapped") and not b.get("sick") and b["p"] > 0:
                    rel += ("attacking",)  # it can attack this turn: Razorgrass Ambush is cast as it does
                if not rm["flt"].match(bc, rel, ctx=lambda e, P=P, c=c: s.val(e, P, c)):
                    continue
            elif rm.get("types"):
                if not set(rm["types"]) & set(bc["types"]):
                    continue
            elif (
                not bc["creature"]
                and rm["kind"] not in ("bounce", "exile", "tuck")
                and not (bc["pw"] and rm["kind"] == "destroy" and rm.get("pw"))
            ):
                continue
            if "Hexproof" in b["kw"] and rm["kind"] != "edict":
                continue
            if rm["kind"] == "destroy":
                if rm.get("nonblack") and "B" in bc["colors"]:
                    continue
                if bc["mv"] > rm.get("mvmax", 99):
                    continue
            if rm["kind"] in ("damage", "shrink") and b["t"] > s.val(rm["n"], P, c):
                continue
            if bc["mv"] > rm.get("mvmax", 99):
                continue
            if rm.get("color") and rm["color"] not in bc["colors"]:
                continue
            cands.append(b)
        if rm["kind"] == "edict":

            def sac_ok(b):
                if rm.get("flt") is None:
                    return b["card"]["creature"]
                return rm["flt"].match(b["card"], ("opp", "token") if b["token"] else ("opp",))

            cs = [b for b in V.board if sac_ok(b) and not (isinstance(V, Player) and s.phased(V, b))]
            if rm.get("top"):  # Flare of Malice: a creature or planeswalker with the greatest mana value
                return max(cs, key=lambda b: b["card"]["mv"], default=None)
            return min(cs, key=lambda b: (not b["token"], b["p"])) if cs else None
        if c.get("x_mv"):  # March of Otherworldly Light: X is its target's mana value
            top = s.x_paid
            if any(x is c for x in getattr(P, "hand", ())):
                r = castable(P, c, P.untapped, opp_turn=s.active is not P)
                top = len(P.untapped) - len(r[0]) if r else -1
            cands = [b for b in cands if b["card"]["mv"] <= top]
        if not cands:
            return None
        cands = [b for b in cands if not swapped_victim(b)]  # it's draining its own controller: leave it
        if s.stack_fights and isinstance(V, Player):
            cands = [b for b in cands if s.can_hit(c, b, V)]
        cands = [b for b in cands if affords_ward(P, V, b)]
        if any(b["card"].get("ward_mana") for b in cands):
            spare = len(P.untapped) if isinstance(P, Player) else 0
            if any(x is c for x in getattr(P, "hand", ())):  # not cast yet: its own cost comes first
                r = castable(P, c, P.untapped)
                spare -= len(r[0]) if r else 0
            cands = [b for b in cands if b["card"].get("ward_mana", 0) <= spare]
        if rm["kind"] == "uncreature":
            cands = [b for b in cands if b["card"]["creature"]]
        if not cands:
            return None

        def rank(b):
            return s.menace(V, b) + (10 if powerful_thief(b) else 0)

        return max(cands, key=rank)

    def apply_removal(s, P, V, c):
        s.targeted_power = 0  # Swords to Plowshares gains life only for what it exiled
        if id(c) in s.locked:
            b = s.locked.pop(id(c))
            if not s.can_hit(c, b, V):
                s.tell_card(P, c["face"], "fizzles:", b["card"]["face"], "is protected or gone", kind="fizzle")
                return False
        else:
            b = s.removal_target(P, V, c)
        if b is None:
            return False
        rm = SPECIAL.get(c["face"], {}).get("removal") or c.get("removal")  # hand-coded wins: Fury divides
        if rm["kind"] != "edict":
            s.aimed_at(V, P, b)
            if b not in V.board:
                return False
        if rm["kind"] != "edict" and (s.protector_saves(V, b, c) or s.frog_survives(V, b, c)):
            return False
        w = ward_life(V, b) if rm["kind"] != "edict" else 0
        if w:
            if P.life - w <= P.floor:
                s.tell_card(P, c["face"], "is countered by ward:", s.obj(P), "can't pay", w, "life", kind="fizzle")
                return False
            s.tell(P, "pays", w, "life for ward", kind="pay")
            s.expect(P, -w)
            P.life -= w
        wm = 0 if rm["kind"] == "edict" else b["card"].get("ward_mana", 0)
        if wm:
            if len(P.untapped) < wm:
                s.tell_card(P, c["face"], "is countered by ward:", s.obj(P), "can't pay", f"{{{wm}}}", kind="fizzle")
                return False
            P.untapped = P.untapped[wm:]
            s.tell(P, "pays", f"{{{wm}}} for ward", kind="pay")
        name = lambda x: " ".join(
            w for w in (s.whose(V, False, _face(x)), _face(x) + (" token" if x["token"] else "")) if w
        )
        if rm["kind"] == "uncreature":  # Swift Reconfiguration: a Vehicle artifact, and no longer a creature
            s.tell_card(P, c["face"], "turns", name(b), "into an artifact that isn't a creature", kind="removal")
            b["card"] = dict(
                b["card"],
                creature=False,
                types=("Artifact",),
                sub=("Vehicle",),
                orig=b["card"],  # in any other zone it's the printed card
                roles=set(b["card"]["roles"]) - {"threat"},
            )
            P.stats["removal_used"] += 1
            return True
        if rm.get("until") and c.get("_host") is not None:  # Static Prison: back when it leaves
            s.tell_card(P, c["face"], "exiles", name(b), "until it leaves", kind="removal")
            s.exile_until(P, c["_host"], V, b)
            P.stats["removal_used"] += 1
            return True
        if rm["kind"] == "edict":
            s.kill(V, b, why="is sacrificed")
            P.stats["removal_used"] += 1
            return True
        hit = [(b, None)]
        if rm.get("divided"):  # Fury: the damage divided among the targets it kills, the first one first
            total = s.val(rm["n"], P, c)
            first = max(b["t"], 1) if b["card"]["creature"] else (b.get("loyalty") or 1)
            hit = [(b, min(first, total))]
            left = total - hit[0][1]
            while left > 0:
                more = [x for x in V.board if x is not b and all(x is not y for y, _ in hit)
                        and (x["card"]["creature"] and 0 < x["t"] <= left and not kw_has(x, "indestructible")
                             or x["card"]["pw"] and 0 < (x.get("loyalty") or 0) <= left)
                        and s.can_hit(c, x, V)]  # fmt: skip
                if not more:
                    break
                x = max(more, key=lambda x: board_worth(x) if not x["token"] else x["p"])
                d = x["t"] if x["card"]["creature"] else x["loyalty"]
                hit.append((x, d))
                left -= d
            if left > 0:  # what's left over goes on the first target
                hit[0] = (b, hit[0][1] + left)
            s.tell_card(P, c["face"], "deals", " and ".join(f"{d} damage to {name(x)}" for x, d in hit), kind="removal")
        elif rm["kind"] == "damage" and isinstance(rm.get("n"), int):
            s.tell_card(P, c["face"], "deals", rm["n"], "damage to", name(b), kind="removal")
        else:
            s.tell_card(P, c["face"], "targets", name(b), kind="removal")
        for x, _d in hit:
            s.kill(V, x, bounce=rm["kind"] == "bounce", exiled=rm["kind"] == "exile" or bool(rm.get("exile")),
                   tuck=rm.get("pos", 0) if rm["kind"] == "tuck" else None)  # fmt: skip
        P.stats["removal_used"] += 1
        return True

    # ---- zone events: where a card goes, and searching a library
    def bury(s, X, card):
        """card goes to X's graveyard, unless a replacement on the battlefield exiles it (Dauthi Voidwalker,
        Rest in Peace). Every graveyard write in the game goes through here."""
        for Y in (s.us, s.op):
            for b in Y.board:
                for a in AUTO.get(b["card"]["face"], {}).get("static", ()):
                    if a[0] == "gy_to_exile" and (a[1] == "all" or Y is not X):
                        X.exile.append(card)
                        if b["card"]["face"] == signatures.VOIDWALKER:
                            X.void.append(card)
                        X.stats["exiled_instead_of_graveyard"] += 1
                        return
        card.pop("_cast", None)
        X.gy.append(card)
        if card.get("inst_sorc"):
            X.gy_spells.append(card)
        s.refresh_goyfs()
        if not card.get("inst_sorc") and not card.get("token"):
            for b in X.board:  # Moonshadow: a permanent card into its owner's graveyard removes a -1/-1 counter
                if AUTO.get(b["card"]["face"], {}).get("gy_shed") and (b.get("counters") or {}).get("M1M1", 0) > 0:
                    b["counters"]["M1M1"] -= 1
                    b["p"] += 1
                    b["t"] += 1

    def search_library(s, P, card):
        """P finds card in their library and shuffles. Returns the card, or None when Opposition Agent takes
        it. "Whenever an opponent searches their library" triggers here."""
        if card is not None:
            P.lib.remove(card)
        s.rng.shuffle(P.lib)
        o = s.other(P)
        for b in list(o.board):
            au = AUTO.get(b["card"]["face"], {})
            if au.get("opp_search"):
                s.run_atoms(o, P, au["opp_search"], b, b["card"])
        if card is not None and any(a[0] == "search_steal" for a, _b, X in statics(P) if X is not P):
            stolen = card if card["land"] else dict(card, g=card["g"] + len(card["pips"]), pips=[])
            o.hand.append(stolen)  # may play it, spending mana as though it were any colour
            s.tell(o, "takes", card["face"], "from", s.whose(P, False), "search (Opposition Agent)", kind="trigger")
            o.stats["searches_stolen"] += 1
            return None
        return card

    # ---- Forge-read spells and abilities
    def forge_resolve(s, P, opp, c):
        """A spell read from its Forge script: its modes, or its atoms in order. The first removal uses
        the target locked when it was cast, so protection cast in response still fizzles it."""
        if c.get("spree"):
            s.locked.pop(id(c), None)
            s.play_spree(P, opp, c)
            return
        if c.get("modes"):
            s.locked.pop(id(c), None)
            s.play_modes(P, opp, c)
            return
        first = True
        gift = s.gift_modes(c)
        for a in AUTO.get(c["face"], {}).get("spell", []):
            if gift and a[0] == "removal" and a[1] is not c["removal"]:
                continue  # Into the Flood Maw returns one permanent: which kind is the gift's doing
            if first and a[0] in ("removal", "ping") and c.get("removal"):
                first = False
                if id(c) not in s.locked and s.face_burn(P, opp, c, s.removal_target(P, opp, c)):
                    was, s.to_face = s.to_face, True
                    s.run_atoms(P, opp, [a], None, c)
                    s.to_face = was
                    continue
                s.apply_removal(P, opp, c)
                continue
            s.run_atoms(P, opp, [a], None, c)

    def val(s, x, P, src=None):
        """An amount from Forge: an int, or ("expr", text, svars) evaluated now for P."""
        if not isinstance(x, tuple):
            return x
        return forgemod.evaluate(x[1], x[2], s.expr_env(P, src))

    def expr_env(s, P, src):
        o = s.other(P)
        me = next((b for b in P.board if src is not None and b["card"] is src), None)
        now = lambda x: x[1] if x[0] == s.turn_id else 0
        return dict(
            gy=P.gy,
            hand=P.held(),
            board=[b["card"] for b in P.board] + [l["card"] for l in P.lands] + P.rock_cards,
            counters=(me or {}).get("counters") or {},
            died=now(P.died),
            sacrificed=now(P.sacs),
            lost=now(P.lost),
            opp_lost=now(o.lost),
            cast_mv=s.cast_mv,
            cast_spent=s.spent,
            entered_power=s.just_in["p"] if s.just_in else 0,
            **{w: True for w in (src or {}).get("_paid", ())},
            opp_board=[b["card"] for b in o.board] + [l["card"] for l in o.lands if l.get("card")] + o.rock_cards,
            life=P.life,
            revolt=getattr(P, "revolt_turn", None) == s.turn_id,
            opp_lost_life=int(getattr(o, "lost_life_turn", None) == s.turn_id),
            lib=P.lib,
            artifacts=s.artifacts(P),
            land_types=P.land_types(),
            energy=P.energy,
            gained=P.gained[1] if P.gained[0] == s.turn_id else 0,
            targeted_power=getattr(s, "targeted_power", 0),
            sacrificed_power=getattr(s, "sacrificed_power", 0),
            damage=getattr(s, "hit_damage", 0),
            converge=getattr(s, "converge", 3),
            remembered=s.handled,
            spent=s.spent,
            amount=s.amount,
            cast_log=[(X is P, c) for turn, X, c in s.cast_log if turn == s.turn_id],
            Landfall=getattr(P, "landfall_turn", None) == s.turn_id,
            IfCastInOwnMainPhase=s.active is P,
            target_types=len(s.pump_on["card"]["types"])
            + len(s.pump_on["card"].get("sub") or ())
            + bool(s.pump_on["card"]["legendary"])
            if s.pump_on
            else 3,
            sacrificed_mv=getattr(s, "sacrificed_mv", 0),
            x_paid=getattr(s, "x_paid", 0),
            targeted_mv=s.last_reanimated["mv"] if s.last_reanimated else 0,
            power=me["p"] if me is not None else (src or {}).get("p") or 0,
        )

    # ---- derived triggers
    def worth_reanimating(s, P, c):
        """Cast a reanimation spell only with a creature worth it in reach."""
        au = AUTO.get(c["face"], {})
        for a in list(au.get("spell", ())) + list(au.get("etb", ())):
            if a[0] == "reanimate":
                pick = s.reanimate_pick(P, a[1], a[2])
                return pick is not None and threat_value(pick[0]) >= 5
            if a[0] == "exhume":
                mine = s.reanimate_pick(P, "own", {"types": ("Creature",)})
                theirs = s.reanimate_pick(s.other(P), "own", {"types": ("Creature",)})
                return mine is not None and threat_value(mine[0]) >= 5 + (threat_value(theirs[0]) if theirs else 0)
        return True

    def protector_saves(s, V, b, src):
        """Mother of Runes and friends: V spends one to give b protection from src's colour."""
        if not b["card"]["creature"]:
            return False
        cols = set(src.get("colors", ()))
        for pb in V.board:
            pr = AUTO.get(pb["card"]["face"], {}).get("protector")
            if not pr or (pr["other"] and pb is b) or 0 < pr.get("life", 0) >= V.life - V.floor:
                continue
            if not cols and "colorless" not in pb["card"].get("text", ""):
                continue  # protection from a colour doesn't stop a colourless source
            if pr["cost"] == "tap":
                if pb.get("tapped") or pb["sick"] or s.phased(V, pb):
                    continue
                pb["tapped"] = True
                if pr.get("life"):
                    s.expect(V, -pr["life"])
                    V.life -= pr["life"]
            elif pb is b:
                continue
            else:
                s.kill(V, pb)
            s.tell(V, "protects", b["card"]["face"], "with", pb["card"]["face"], kind="respond")
            V.stats["protector_saves"] += 1
            return True
        return False

    # ---- pump, landfall and Auras (4.0.0)
    def landfall(s, P, opp, n=1):
        """n lands entered under P's control: its landfall abilities trigger once for each."""
        P.landfall_turn = s.turn_id
        for _ in range(n):
            for b in list(P.board):
                atoms = AUTO.get(b["card"]["face"], {}).get("landfall")
                if atoms and b in P.board and not s.phased(P, b):
                    s.run_atoms(P, opp, atoms, b, b["card"])

    def pump(s, P, b, x, y, kws=()):
        """b gets +x/+y and kws until end of turn (undone by end_pumps)."""
        kws = [w.capitalize() for w in kws]
        e = b.setdefault("eot", [0, 0, set()])
        new = set(kws) - b["kw"]
        b["p"] += x
        b["t"] += y
        b["kw"] |= new
        if "Haste" in new:
            b["sick"] = False
        e[0] += x
        e[1] += y
        e[2] |= new
        s.tell_card(P, _face(b), "gets", f"{x:+d}/{y:+d}", f"({b['p']}/{b['t']})", kind="trigger")
        if b["t"] <= 0:
            s.kill(P, b)

    def end_pumps(s):
        for X in (s.us, s.op):
            for b in list(X.board):
                x, y, kws = b.pop("eot", (0, 0, ()))
                b["p"] -= x
                b["t"] -= y
                b["kw"] -= set(kws)

    def wear(s, P, aura, host=None):
        """An Aura that improves a creature enters on the one it helps most: one that rewards Auras, the
        commander, then the best threat that can attack."""

        def worth(b):
            au = AUTO.get(b["card"]["face"], {})
            return (bool(au.get("aura_cast")) and b["cmd"], b["cmd"], "Hexproof" in b["kw"], not b["sick"],
                    len(b.get("worn", ())), board_worth(b))  # fmt: skip

        crs = [b for b in P.board if b["card"]["creature"] and not s.phased(P, b)]
        if host is None and not crs:
            P.board.remove(aura)
            s.bury(P, aura["card"])
            return
        host = host or max(crs, key=worth)
        aura["on"], aura["gives"] = host, (0, 0)
        aura["granted"] = set(AUTO[aura["card"]["face"]]["aura"]["kw"]) - host["kw"]
        host["kw"] |= aura["granted"]
        host.setdefault("worn", []).append(aura)
        pro = set(AUTO[aura["card"]["face"]]["aura"].get("pro", ()))
        if "chosen" in pro:
            pro = pro - {"chosen"} | {s.their_colour(P, host)}
        if pro:
            aura["guards"] = pro
            host["aura_pro"] = host.get("aura_pro", set()) | pro
        s.refresh_auras(P)
        s.tell(P, "enchants", _face(host), "with", aura["card"]["face"], f"({host['p']}/{host['t']})", kind="ability")

    def refresh_auras(s, P):
        """All That Glitters and friends count the board: their bonus follows it."""
        for a in P.board:
            if a.get("on") is None or a.get("animates") is not None:
                continue
            spec = AUTO[a["card"]["face"]]["aura"]
            x, y = s.val(spec["p"], P, a["card"]), s.val(spec["t"], P, a["card"])
            a["on"]["p"] += x - a["gives"][0]
            a["on"]["t"] += y - a["gives"][1]
            a["gives"] = (x, y)

    def unwear(s, aura):
        host, aura["on"] = aura["on"], None
        host["p"] -= aura["gives"][0]
        host["t"] -= aura["gives"][1]
        host["kw"] -= aura["granted"]
        host["worn"] = [a for a in host.get("worn", ()) if a is not aura]
        if aura.get("guards"):
            host["aura_pro"] = set().union(*[a.get("guards", set()) for a in host["worn"]])

    def aura_resolved(s, P, c, opp):
        """An Aura P cast has entered: Light-Paws searches for another, Kor Spiritdancer and Sram draw."""
        s.aura_mv = c["mv"]
        for b in list(P.board):
            atoms = AUTO.get(b["card"]["face"], {}).get("aura_cast")
            if atoms and b in P.board:
                s.run_atoms(P, opp, atoms, b, b["card"])

    def go_for_lethal(s, P, opp, before_land):
        """Cast pump spells on one attacker when that makes its attack lethal, or takes half their life while
        they're tapped out. Otherwise they stay in hand. before_land: with a creature whose power doubles on
        landfall (Tifa Lockhart), pump first and play the land after; a fetch land doubles it twice."""
        pumps = [k for k in P.hand if "pump" in k["roles"]]

        def doubler(b):
            return any(a[0] == "pump" and a[2] == "double" for a in AUTO.get(b["card"]["face"], {}).get("landfall", ()))

        lands = 0
        if before_land and s.land_left(P) > 0:
            lands = max((2 if o[4] is not None else 1 for o in s.land_opts(P)), default=0)
        best = None
        blockers = [b for b in opp.board if b["card"]["creature"] and not b.get("tapped") and not s.phased(opp, b)]
        for a in P.board:
            if not a["card"]["creature"] or a["sick"] or a.get("tapped") or s.phased(P, a) or kw_has(a, "defender"):
                continue
            if before_land and not (doubler(a) and lands):
                continue
            can = [b for b in blockers if s.can_chump(a, b)]
            soak = sum(sorted((b["t"] for b in can), reverse=True)[:1]) if kw_has(a, "trample") else (99 if can else 0)
            mult = (2**lands if before_land else 1) * (2 if kw_has(a, "double strike") else 1)
            s.pump_on = a
            left, power, used = list(P.untapped), a["p"], []
            gains = []
            for k in pumps:
                at = next((x for x in AUTO[k["face"]]["spell"] if x[0] == "pump"), None)
                if at is None or at[1] == "self" or not s.can_hit(dict(k, removal={"kind": "own"}), a, P, {}):
                    continue
                if at[1] == "base":
                    gains.append((max(0, at[2] - (a["card"]["p"] or 0)), k))
                elif at[2] != "double":
                    gains.append((s.val(at[2], P, k), k))
            tapped_out = not opp.untapped
            goal = opp.life if not tapped_out else max(6, (opp.life + 1) // 2)
            for g, k in sorted(gains, key=lambda x: (x[1]["mv"], -x[0])):
                if power * mult - soak >= goal and (power * mult - soak >= opp.life or not used):
                    break
                r = castable(P, k, left)
                if g > 0 and r and r[2] in ("normal", "gift"):
                    left = spend(left, r[0])
                    power += g
                    used.append(k)
            dmg = power * mult - soak
            if dmg >= goal and (best is None or dmg > best[0]):
                best = (dmg, a, used)
        s.pump_on = None
        if best is None:
            return
        _dmg, a, used = best
        if before_land:
            P.want_fetch = s.turn_id
        for k in used:
            if a not in P.board or k not in P.hand:
                break
            s.pump_on = a
            P.untapped, _ok = s.cast(P, k, P.untapped, opp)
        s.pump_on = None

    def attach(s, P, eq, cr):
        e = AUTO.get(eq["card"]["face"], {}).get("equip", {})
        if eq.get("attached") is not None:
            s.detach(eq)
        eq["granted"] = set(e.get("kw", ())) - cr["kw"]
        cr["p"] += e.get("p", 0) + eq.get("hone", 0) + eq.get("rev", 0)
        cr["t"] += e.get("t", 0)
        cr["kw"] |= eq["granted"]
        if "Haste" in eq["granted"]:
            cr["sick"] = False
        cr.setdefault("equips", []).append(eq)
        eq["attached"] = cr
        s.tell(P, "equips", eq["card"]["face"], "to", _face(cr) + (" token" if cr["token"] else ""), kind="ability")
        if cr["t"] <= 0:
            s.kill(P, cr)  # Skullclamp on an X/1

    def detach(s, eq):
        cr = eq.get("attached")
        eq["attached"] = None
        if cr is None:
            return
        e = AUTO.get(eq["card"]["face"], {}).get("equip", {})
        cr["p"] -= e.get("p", 0) + eq.get("hone", 0) + eq.get("rev", 0)
        cr["t"] -= e.get("t", 0)
        cr["kw"] -= eq.get("granted", set())
        if eq in cr.get("equips", []):
            cr["equips"].remove(eq)
        if cr["t"] <= 0 and cr["card"]["creature"]:  # the Equipment was what kept it alive
            for X in (s.us, s.op):
                if any(b is cr for b in X.board):
                    s.kill(X, cr)

    def equip_step(s, P, opp):
        """Main phase, after casting: move each unattached Equipment onto the creature it helps most."""
        for eq in list(P.board):
            e = AUTO.get(eq["card"]["face"], {}).get("equip")
            if not e or not e.get("cost") or (eq.get("attached") is not None and eq["attached"] in P.board):
                continue
            crs = [b for b in P.board if b["card"]["creature"] and not s.phased(P, b)]
            if not crs:
                continue
            dies = AUTO.get(eq["card"]["face"], {}).get("equip_dies")

            def worth(b, e=e, dies=dies):
                if dies and b["t"] + e.get("t", 0) <= 0:
                    return 6 + (2 if b["token"] else 0)  # Skullclamp a 1-toughness creature: two cards
                if b["t"] + e.get("t", 0) <= 0:
                    return -99
                return board_worth(b) + (1 if not b["sick"] else 0)

            best = max(crs, key=worth)
            if worth(best) < 0:
                continue
            g, pips = parse_cost(e["cost"])
            g = max(0, g - AUTO.get(best["card"]["face"], {}).get("equip_off", 0))  # Dwarven Mauler
            if AUTO.get(eq["card"]["face"], {}).get("equip_by_colour"):  # Dragonfire Blade
                g = max(0, g - len(best["card"].get("colors") or ()))
            free = s.free_equip(P)
            r = ((), 0) if free else can_pay(P.untapped, g, pips, False, P.life, P.floor)
            if not r:
                continue
            if free:
                P.free_equip = s.turn_id
            s.pay_mana(P, r)
            s.attach(P, eq, best)
            s.aimed(P, best)

    def walkers(s, P, opp, first=False):
        """Each planeswalker activates one loyalty ability a turn, at sorcery speed: the one worth most now,
        a loyalty point counting as a point of value, and a walker its own minus would kill counting as lost.
        In main phase 1 only an ability that changes combat (removal, a tap, damage) goes; the rest wait for
        main phase 2, when combat damage has been dealt (Kaito's 0 draws for an opponent who lost life)."""
        for b in list(P.board):
            abil = AUTO.get(b["card"]["face"], {}).get("loyalty") if b["card"]["pw"] else None
            if not abil or b not in P.board or s.phased(P, b) or activation_blocked(P, b):
                continue
            if b.get("walked") == s.turn_id:
                continue
            loy = b["loyalty"] or 0
            opts = []
            for i, ab in enumerate(abil):
                after = loy + ab["delta"]
                if after < 0:
                    continue
                v = s.mode_value(P, opp, ab["atoms"]) + LOYALTY_POINT * ab["delta"]
                if after == 0:
                    v -= board_worth(b)
                opts.append((v, -i, ab))
            if not opts:
                continue
            _v, _i, ab = max(opts, key=lambda o: (o[0], o[1]))
            if first and not any(a[0] in COMBAT_ATOMS for a in ab["atoms"]):
                continue
            s.use_loyalty(P, opp, b, ab)

    def use_loyalty(s, P, opp, b, ab):
        b["walked"] = s.turn_id
        b["loyalty"] = (b["loyalty"] or 0) + ab["delta"]
        s.tell(
            P,
            "activates",
            b["card"]["face"],
            f"{ab['delta']:+d}" if ab["delta"] else "0",
            f"(loyalty {b['loyalty']})",
            kind="ability",
        )
        P.stats["loyalty_abilities"] += 1
        if ab["ult"]:
            P.stats["ultimates"] += 1
        s.run_atoms(P, opp, ab["atoms"], b, b["card"])
        if b["loyalty"] <= 0 and b in P.board:
            s.kill(P, b)

    def activate_step(s, P, opp, after=False):
        """Main phase, after casting: activated abilities of permanents, once each a turn, when what they do now
        is worth what they cost. Mana an instant in hand needs on their turn stays up."""
        held = [
            k
            for k in P.hand
            if k["instant"] and (k["roles"] & {"counter", "removal"}) and castable(P, k, P.untapped, opp_turn=True)
        ]
        keep = min((len(castable(P, k, P.untapped, opp_turn=True)[0]) for k in held), default=0)
        for b in list(P.board):
            for ab in AUTO.get(b["card"]["face"], {}).get("activated", []):
                if b not in P.board or s.phased(P, b) or activation_blocked(P, b):
                    break
                if bool(ab.get("boast")) != after:
                    continue
                if s.spent_limit(b, ab, P):
                    continue
                if after and (
                    b.get("attacked_turn") != P.turn and not b.get("tapped") or b.get("boasted") == s.turn_id
                ):
                    continue  # boast: only if it attacked this turn, and once
                if ab["tap"] and (b.get("tapped") or (b["card"]["creature"] and b["sick"])):
                    continue
                if ab["life"] and P.life <= ab["life"] + 5:
                    continue
                if ab["discard"] and len([x for x in P.hand if x is not P.cmd]) < ab["discard"]:
                    continue
                if ab.get("energy") and P.energy < ab["energy"] or ab.get("food") and P.foods < ab["food"]:
                    continue
                kind = ab.get("discard_type")
                if kind and not any(kind in x["types"] and x is not P.cmd for x in P.hand):
                    continue
                if ab.get("sac") or ab.get("p1p1"):
                    if ab.get("sac") and any(a[0] == "tutor" and a[1] == "battlefield" for a in ab["atoms"]):
                        s.pod(P, opp, b, ab)
                    else:
                        s.sac_outlet(P, opp, b, ab)
                    continue
                if ab["sac_self"]:  # valued without it: Stadium Headliner counts what's left
                    rest, P.board = P.board, [x for x in P.board if x is not b]
                    worth = s.mode_value(P, opp, ab["atoms"]) - board_worth(b)
                    P.board = rest
                else:
                    worth = s.mode_value(P, opp, ab["atoms"])
                worth -= 1.0 * ab["discard"] + 0.2 * ab["life"]
                worth -= 1.0 if ab["tap"] and b["card"]["creature"] else 0
                if worth < 1:
                    continue
                g, pips = parse_cost(ab["mana"])
                r = can_pay(P.untapped, g, pips, False, P.life, P.floor) if ab["mana"] else ((), None)
                if not r or (ab["mana"] and len(P.untapped) - len(r[0]) < keep):
                    continue
                if ab["mana"]:
                    s.pay_mana(P, r)
                if ab["tap"]:
                    b["tapped"] = True
                if ab["life"]:
                    s._src = b["card"]["face"]
                P.life -= ab["life"]
                P.energy -= ab.get("energy", 0)
                P.foods -= ab.get("food", 0)
                if kind:  # Survival of the Fittest: a creature card, the least useful one
                    w = min(
                        (x for x in P.hand if kind in x["types"] and x is not P.cmd),
                        key=lambda x: s.discard_value(P, x),
                    )
                    P.hand = [x for x in P.hand if x is not w]
                    s.tell(P, "discards", w["face"], kind="discard")
                    s.bury(P, w)
                    s.discarded(P, w)
                elif ab["discard"]:
                    s.discard_worst(P, ab["discard"])
                s.tell(P, "activates", b["card"]["face"], kind="ability")
                P.stats["activations"] += 1
                s.used(b, ab)
                if ab["sac_self"]:
                    s.kill(P, b, why="is sacrificed")
                s.run_atoms(P, opp, ab["atoms"], b if b in P.board else None, b["card"])

    def mode_value(s, P, opp, atoms):
        """Rough worth of one mode right now, in the same units as threat_value."""
        v = 0.0
        for a in atoms:
            k = a[0]
            if k == "draw":
                n = s.val(a[1], P)
                v += 1.5 * n if n < len(P.lib) else -50
            elif k == "if":
                if any(c[0] == "handled" for c in a[1]):
                    v += 0.5 * s.mode_value(P, opp, a[2])  # it turns on what the step before finds
                elif all(s.cond_ok(c, P, None) for c in a[1]):
                    v += s.mode_value(P, opp, a[2])
            elif k == "their_draw":
                v -= 1.2 * s.val(a[1], P)
            elif k == "self_edict":
                v -= min((s.keep_value(P, b) for b in P.board if b["card"]["creature"]), default=0)
            elif k == "pump_all":  # worth the damage it adds: double strike hits twice
                ready = [b for b in P.board if b["card"]["creature"] and not b["sick"] and not b.get("tapped")
                         and a[1].match(b["card"], ("you",) + (("token",) if b["token"] else ()))]  # fmt: skip
                more = sum(s.val(a[2], P) + (b["p"] if "Double Strike" in a[4] else 0) for b in ready)
                v += 100 if more and more + sum(b["p"] for b in ready) >= opp.life else 0.5 * more
            elif k == "may_discard":
                spare = [c for c in P.hand if c is not P.cmd]
                if len(spare) < a[1]:
                    break  # nothing to discard: the rest doesn't happen
                v -= 0.3 * a[1]
            elif k == "may_energy" and P.energy < a[1]:
                break
            elif k in signatures.ATOMS:
                v += getattr(s, signatures.ATOMS[k][1])(P, opp)
            elif k == "boo":
                v += max(0, (s.boo_plan(P, opp) or (0,))[0])
            elif k in ("treasure", "energy"):
                v += (1.0 if k == "treasure" else 0.4) * s.val(a[1], P)
            elif k == "mana":
                left = P.untapped + [x + "~" for x in a[1]]
                on = any(
                    castable(P, c, left, from_cmd=(c is P.cmd))
                    and not castable(P, c, P.untapped, from_cmd=(c is P.cmd))
                    for c in s.proactive(P)
                )
                v += 3.0 if on else 0.5
            elif k in ("copy_token", "dig_until", "initiative"):
                v += 3.0
            elif k == "draw_later":
                v += 1.3 * s.val(a[1], P)
            elif k == "construct":
                v += 1.5 * (1 + s.artifacts(P))
            elif k == "entomb":
                v += 3.0 if s.reanimator(P) else 0
            elif k == "reanimate_energy":
                v += max(
                    (threat_value(x) for x in P.gy if x["creature"] and x["mv"] <= P.energy + 2 and matches(x, a[1])),
                    default=0,
                )
            elif k == "food":
                v += 0.8 * s.val(a[1], P)
            elif k == "blink":
                b = s.blink_pick(P, a[1], None)
                v += s.blink_value(P, b) if b is not None else -1
            elif k == "gy_bottom":
                v += 0.3 * sum(1 for x in opp.gy if x["creature"] or x.get("flashback_cost") or x.get("escape"))
            elif k == "shrink_one":
                b = s.shrink_target(P, opp, s.val(a[1], P))
                v += (board_worth(b) if b["t"] <= 1 else 0.8) if b is not None else 0
            elif k in ("burn", "drain"):
                n = s.val(a[1], P)
                v += 100 if opp.life <= n else 0.8 * n
            elif k == "ping":
                n = s.val(a[1], P)
                tg = [b for b in opp.board if b["card"]["creature"] and b["t"] <= n]
                v += max((board_worth(b) for b in tg), default=0.6 * n if len(a) > 3 and a[3] else 0)
            elif k == "dig":
                v += 1.5 * min(s.val(a[2], P), 2 if len(a) > 3 and a[3] is not None else 9)
            elif k == "keep_one_each":  # Cataclysm: worth what it costs them over what it costs us

                def excess(X):
                    return max(0, len(X.board) - 2) * 2 + max(0, len(X.lands) - 1)

                v += excess(opp) - excess(P)
            elif k in ("scry", "surveil", "scry_like"):
                v += 0.4 * s.val(a[1], P)
            elif k in ("take_flt", "take_exile", "their_discard_random"):
                v += 1.5 if opp.hand else 0
            elif k == "tutor":
                v += 2.0
            elif k == "reanimate":
                pick = s.reanimate_pick(P, a[1], a[2])
                v += threat_value(pick[0]) if pick else 0
            elif k in ("sweep", "sweep_dmg"):

                def hit(b, X, a=a):
                    rel = ("opp" if X is opp else "you",)
                    return (
                        b["card"]["creature"]
                        and a[2].match(b["card"], rel)
                        and (a[0] == "sweep" or b["t"] <= s.val(a[1], P))
                    )

                v += sum(board_worth(b) for b in opp.board if hit(b, opp))
                v -= sum(board_worth(b) for b in P.board if hit(b, P))
            elif k == "removal":
                t = s.removal_target(P, opp, dict(face="mode", colors=(), types=(), mv=0, removal=a[1]))
                v += s.removal_worth(a[1], t) if t is not None else 0
            elif k == "their_discard":
                v += 1.5 if opp.hand else 0
            elif k == "regrow":
                v += max((card_value(P, x, opp) for x in P.gy if matches(x, a[1])), default=0) * 0.5
            elif k in ("token", "token_attacking"):
                v += s.val(a[1], P) * (a[2] + 0.5 * a[3])
            elif k == "opp_token":
                v -= s.val(a[1], P) * (a[2] + 0.5 * a[3])
            elif k == "their_gain":
                v -= 0.2 * s.val(a[1], P)
            elif k == "counters_on":
                mine = [b for b in P.board if b["card"]["creature"] and a[2].match(b["card"], ("you",))]
                v += 1.2 * s.val(a[1], P) if mine else 0
            elif k == "counters":
                v += 1.2 * s.val(a[1], P)
            elif k == "once":
                v += s.mode_value(P, opp, a[1])
            elif k == "may_sac":
                pool = [b for b in P.board if a[1].match(b["card"], ("you",) + (("token",) if b["token"] else ()))]
                if not pool:
                    break
                v -= max(0.0, min(s.keep_value(P, b) for b in pool))
            elif k in standard.ATOMS or k in standard_cards.ATOMS:
                fn = getattr(s, "worth_" + k, None)
                v += fn(P, opp, a) if fn else 0.5
            elif k == "vanilla":
                t = s.vanilla_target(opp, a[1], a[2], a[3])
                v += board_worth(t) - (1 + a[1] + 0.5 * a[2]) if t is not None else 0
            elif k == "loot_discard":
                v -= 0.3 * s.val(a[1], P)
            elif k == "put_in":
                best = max((x for x in P.hand if not x["land"] and matches(x, a[1])), key=threat_value, default=None)
                if best is not None:  # only what its entering does, when it doesn't stay
                    v += 2.0 * len(AUTO.get(best["face"], {}).get("etb", ())) if len(a) > 2 else threat_value(best)
            elif k == "gy_exile_one":
                pool = [x for x in opp.gy if len(a) < 2 or matches(x, a[1])]
                v += max((0.3 * threat_value(x) if x["creature"] else 0.1 * x["mv"] for x in pool), default=0)
            elif k == "gain":
                v += 0.2 * s.val(a[1], P)
            elif k == "counter_mode":
                v -= 99  # only on the stack
        return v

    def spell_does(s, P, opp, c):
        """What an instant or sorcery from a Forge script does now, in threat_value units."""
        au = AUTO.get(c["face"], {})
        if c.get("spree"):
            return sum(max(0.0, s.mode_value(P, opp, au["modes"][i])) for i in c.get("_modes", ()))
        if au.get("modes"):
            return sum(max(0.0, s.mode_value(P, opp, m)) for _i, m in s.best_modes(P, opp, c))
        return sum(
            max(0.0, s.mode_value(P, opp, [a]))
            for a in au.get("spell", ())
            if a[0] not in ("draw", "tutor", "counter_mode")
        )

    def best_modes(s, P, opp, c, n=None):
        """Pick modes greedily, re-valued after each pick. [(index, atoms)]."""
        au = AUTO.get(c["face"], {})
        modes = au.get("modes") or []
        n = au.get("choose", 1) if n is None else n
        picked = []
        for _ in range(n):
            opts = [
                (s.mode_value(P, opp, m), i, m)
                for i, m in enumerate(modes)
                if m and (au.get("repeat") or i not in [p[0] for p in picked])
            ]
            opts = [o for o in opts if o[0] > 0]
            if not opts:
                break
            v, i, m = max(opts, key=lambda o: (o[0], -o[1]))
            picked.append((i, m))
        return picked

    def play_modes(s, P, opp, c, n=None):
        for i, m in s.best_modes(P, opp, c, n):
            texts = AUTO.get(c["face"], {}).get("mode_text") or ()
            txt = texts[i] if i < len(texts) else None
            if txt:  # "CARDNAME deals 5 damage to target creature." -> 'deals 5 damage to target creature'
                txt = re.sub(r"^(CARDNAME|NICKNAME)\s+", "", txt).replace("CARDNAME", c["face"]).rstrip(".")
            s.say(f"{c['face']}, mode chosen:", txt or f"mode {i + 1}", who=P, kind="mode")
            s.run_atoms(P, opp, m, None, c)
        P.stats["modal_spells"] += 1

    def modes_worth(s, P, c):
        return sum(s.mode_value(P, s.other(P), m) for _i, m in s.best_modes(P, s.other(P), c)) >= 4

    def reanimate_pick(s, P, where, flt):
        """The creature card P would bring back, or None."""
        o = s.other(P)
        pool = [(x, P) for x in P.gy] + ([(x, o) for x in o.gy] if where == "any" else [])
        pool = [
            (x, z)
            for x, z in pool
            if x["creature"]
            and matches(x, flt, ("you",) if z is P else ("opp",), lambda e: s.val(e, P))
            and x is not P.cmd
            and x is not o.cmd
        ]
        if "TopGraveyardCreature" in getattr(flt, "spec", ""):  # Shallow Grave: the top creature card
            pool = pool[-1:]
        return max(pool, key=lambda xz: threat_value(xz[0])) if pool else None

    def reanimate_from(s, P, opp, where, flt):
        pick = s.reanimate_pick(P, where, flt)
        s.last_reanimated = None
        if pick is None:
            return
        x, owner = pick
        hate = {a[0] for a, _b, _X in statics(P)}
        if "no_gy_enter" in hate:
            s.tell(P, "can't reanimate", x["face"], "(stopped by a static ability)", kind="fizzle")
            return
        owner.gy.remove(x)
        s.left_gy(owner)
        if "no_cheat" in hate:
            owner.exile.append(x)
            s.say(x["face"], "is exiled instead of entering the battlefield", who=P, kind="fizzle")
            return
        s.tell(P, "reanimates", x["face"], kind="reanimate")
        s.last_reanimated = x
        P.stats["reanimations"] += 1
        s.enter(P, x, opp)
        for b in P.board:
            if b["card"] is x:
                s.on_loan(P, owner, b)

    def on_loan(s, P, owner, b):
        """b came out of owner's graveyard onto P's side: it still goes to its owner's zones when it leaves, and a
        commander is still a commander."""
        if owner is not P:
            b["owner"] = owner
            b["cmd"] = b["card"] is owner.cmd

    def on_cast(s, P, c, opp):
        """Whenever you cast a noncreature (or instant or sorcery) spell: triggers on P's permanents."""
        n = P.casts_turn[1] + 1 if P.casts_turn[0] == s.turn_id else 1
        P.casts_turn = (s.turn_id, n)
        s.cast_log.append((s.turn_id, P, c))
        s.storm(P, opp, c, n)
        s.cast_mv = c["mv"] + (s.x_paid if c.get("x_spell") or c.get("x_etb") or c.get("x_creature") else 0)
        c["_cast"] = True  # "if you cast it": read as it enters
        s.spell_cast(P, opp, c, n)
        for b in list(P.board):
            au = AUTO.get(b["card"]["face"])
            for a in (au or {}).get("cast_of", ()):
                hit = a[2] if a[0] == "if" else (a,)
                if a[0] == "if" and not all(s.cond_ok(x, P, b) for x in a[1]):
                    continue
                for x in hit:
                    if x[1].match(c, ("you",)) and b in P.board:
                        s.run_atoms(P, opp, x[2], b, b["card"])
            if b["card"]["face"] == combos.ENGINE:
                s.engine_untap(P)
        if n == 2:
            for b in list(P.board):
                if AUTO.get(b["card"]["face"], {}).get("second_spell"):
                    s.run_atoms(P, opp, AUTO[b["card"]["face"]]["second_spell"], b, b["card"])
        if c["creature"]:
            return
        s.prowess(P)
        first = P.noncre_turn != s.turn_id
        P.noncre_turn = s.turn_id
        if first and opp is not None:
            for b in list(opp.board):
                au = AUTO.get(b["card"]["face"], {})
                if au.get("opp_first_noncreature"):
                    s.run_atoms(opp, P, au["opp_first_noncreature"], b, b["card"])
        for b in list(P.board):
            au = AUTO.get(b["card"]["face"])
            if not au:
                continue
            if au.get("cast"):
                s.run_atoms(P, opp, au["cast"], b, b["card"])
            if au.get("cast_is") and c["inst_sorc"]:
                s.run_atoms(P, opp, au["cast_is"], b, b["card"])

    def run_atoms(s, P, opp, atoms, src=None, card=None):
        """Play effect atoms (forge.py) for P. src is the board entry the trigger is on, if any."""
        if opp is None:
            return
        if card is not None:
            s._src = card.get("face")
        v = lambda x: s.val(x, P, card)
        for a in atoms:
            k = a[0]
            if k == "draw":
                P.draw(v(a[1]), opp)
            elif k == "if":  # ("if", conditions, atoms): the atoms when every condition holds
                if all(s.cond_ok(c, P, src, card) for c in a[1]):
                    s.run_atoms(P, opp, a[2], src, card)
            elif k == "once":  # "this ability triggers only once each turn"
                if src is None or src.get("once") != s.turn_id:
                    if src is not None:
                        src["once"] = s.turn_id
                    s.run_atoms(P, opp, a[1], src, card)
            elif k in standard.ATOMS or k in standard_cards.ATOMS:
                getattr(s, "do_" + k)(P, opp, a, src, card)
            elif k in signatures.ATOMS:
                getattr(s, signatures.ATOMS[k][0])(P, opp, src)
            elif k == "boo":
                s.boo(P, opp, src)
            elif k == "untap_lands":  # Sword of Feast and Famine: they pay again after combat
                if s.active is P:
                    lands = P.land_mana()
                    keep = list(P.untapped)
                    for x in lands:
                        if x in keep:
                            keep.remove(x)
                    P.untapped = lands + keep
            elif k == "noop":
                pass
            elif k in ("may_discard", "may_energy", "may_life", "may_mana"):  # the rest follows only if it's paid
                more = sum(v(x[1]) for x in atoms if x[0] == "draw")
                if not s.pay_fee(P, k, a[1], more):
                    break
            elif k == "pump_all":
                for b in list(P.board):
                    if b["card"]["creature"] and a[1].match(b["card"], ("you",) + (("token",) if b["token"] else ())):
                        s.pump(P, b, v(a[2]), v(a[3]), a[4])
            elif k == "boost_attacker":
                s.boost_attacker(P, v(a[1]), a[2], a[3] if len(a) > 3 else 0)
            elif k == "random_discard":
                for _ in range(v(a[1])):
                    pool = [x for x in P.hand if x is not P.cmd]
                    if pool:
                        w = s.rng.choice(pool)
                        P.hand = [x for x in P.hand if x is not w]
                        s.discarded(P, w)
                        s.bury(P, w)
                        s.tell(P, "discards", w["face"], "at random", kind="discard")
            elif k == "draw_later":
                P.draw_next += v(a[1])
            elif k == "their_draw":
                opp.draw(v(a[1]), P)
            elif k == "construct":
                s.token(P, 0, 0, (), "Construct", (), True)["construct"] = True
                s.refresh_statics()
            elif k == "entomb":
                s.entomb(P, v(a[1]), a[2])
            elif k == "reanimate_energy":  # Jolted Awake: energy for the creature's mana value
                pool = [x for x in P.gy if x["creature"] and x["mv"] <= P.energy and matches(x, a[1])]
                w = max(pool, key=threat_value, default=None)
                if w is not None:
                    P.energy -= w["mv"]
                    P.gy = [x for x in P.gy if x is not w]
                    s.tell(P, "pays", w["mv"], "energy and returns", w["face"], kind="reanimate")
                    s.enter(P, w, opp)
            elif k == "food":
                P.foods += v(a[1])
                s.tell(P, "creates", "a Food" if v(a[1]) == 1 else f"{v(a[1])} Foods", kind="token")
            elif k == "blink":
                b = s.blink_pick(P, a[1], src)
                if b is not None:
                    s.blink(P, opp, b, a[2] if len(a) > 2 else 0)
            elif k == "treasure":
                s.trinket(P, "Treasure", v(a[1]), len(a) > 2 and a[2])
            elif k == "mana":
                P.untapped = P.untapped + [x + "~" for x in a[1]]
            elif k == "energy":
                P.energy += v(a[1])
            elif k == "rent_energy":  # Static Prison: sacrifice it unless you pay {E}
                if P.energy >= a[1]:
                    P.energy -= a[1]
                elif src is not None and src in P.board:
                    s.kill(P, src, why="is sacrificed")
            elif k == "monarch_on_hit":
                P.monarch_on_hit = s.turn_id
            elif k == "initiative":
                s.take_initiative(P, opp)
            elif k == "charm":
                every = card is not None and card["face"] == standard_cards.KIRK and not P.held()
                worth = lambda m: s.mode_value(P, opp, m) if m else 0
                for m in sorted(a[1], key=worth, reverse=True)[: None if every else 1]:  # "one or more", hand empty
                    if worth(m) > 0:
                        s.run_atoms(P, opp, m, src, card)
            elif k == "copy_token":
                s.copy_token(P, opp, a[1], a[2], a[3], src)
            elif k == "dig_until":
                s.dig_until(P, opp, a[1], a[2])
            elif k == "fleeting":
                x = s.last_reanimated
                b = next((b for b in P.board if x is not None and b["card"] is x), None)
                if b is not None:
                    b["sick"], b["fleeting"] = False, a[1]
                    b["kw"] = b["kw"] | {"Haste"}
            elif k == "gy_bottom":
                back = opp.gy[:]
                s.rng.shuffle(back)
                opp.gy, opp.lib = [], opp.lib + back
                if back:
                    s.tell(opp, "puts", "the graveyard on the bottom of the library", kind="look")
            elif k == "shrink_one":
                b = s.shrink_target(P, opp, v(a[1]))
                if b is not None:
                    b["p"] -= v(a[1])
                    b["t"] -= v(a[1])
                    s.tell_card(opp, _face(b), "gets a -1/-1 counter", f"({b['p']}/{b['t']})", kind="trigger")
                    if b["t"] <= 0:
                        s.kill(opp, b)
            elif k == "dig":
                n, keep = v(a[1]), v(a[2])
                flt = a[3] if len(a) > 3 else None
                rest_gy = len(a) > 4 and a[4] == "gy"
                rest_top = len(a) > 4 and a[4] == "top"
                this_turn = len(a) > 5 and a[5] == "turn"
                seen = [P.lib.pop(0) for _ in range(min(n, len(P.lib)))]
                ok = sorted((x for x in seen if flt is None or flt.match(x, ("you",))), key=lambda x: -card_value(P, x))
                took = ok[:keep]
                rest = sorted((x for x in seen if not any(x is t for t in took)), key=lambda x: -card_value(P, x))
                if this_turn:  # Expressive Iteration's exiled card: playable this turn, exiled at cleanup if not
                    took = [dict(x, until_eot=s.turn_id) for x in took]
                    P.hand += took
                    s.tell(P, "exiles", _names([x["face"] for x in took]), "and may play it this turn", kind="draw")
                    continue
                P.hand += took
                if rest_gy:
                    for x in rest:
                        s.bury(P, x)
                elif rest_top:
                    P.lib[:0] = rest
                else:
                    P.lib += rest
                if seen:
                    tail = ""
                    if rest and rest_gy:
                        tail = "; the rest go to the graveyard"
                    s.tell(
                        P,
                        "looks at",
                        _names([x["face"] for x in seen]) + ", then",
                        s.v(P, "takes"),
                        (_names([x["face"] for x in took]) or "nothing") + tail,
                        kind="draw",
                    )
            elif k == "may_sac":  # an optional sacrifice the rest depends on: a token or a spent creature
                pool = [
                    b
                    for b in P.board
                    if b is not src and a[1].match(b["card"], ("you",) + (("token",) if b["token"] else ()))
                ]
                fodder = min(pool, key=lambda b: s.keep_value(P, b), default=None)
                rest = atoms[next(i for i, x in enumerate(atoms) if x is a) + 1 :]
                if fodder is None or s.keep_value(P, fodder) > max(2.0, s.mode_value(P, opp, rest)):
                    break
                s.kill(P, fodder, why="is sacrificed")
            elif k == "keep_one_each":
                for X in (P, opp):
                    s.keep_one_each(X, a[1])
            elif k == "dig_bottom":  # of the top n, the worst k go to the bottom; the rest stay on top
                n, k2 = min(v(a[1]), len(P.lib)), v(a[2])
                top = sorted(P.lib[:n], key=lambda x: -card_value(P, x))
                del P.lib[:n]
                P.lib[:0] = top[: n - k2]
                P.lib += top[n - k2 :]
                if top[n - k2 :]:
                    s.tell(P, "puts", _names([x["face"] for x in top[n - k2 :]]), "on the bottom", kind="look")
            elif k == "scry_like":
                n = min(v(a[1]), len(P.lib))
                top = sorted(P.lib[:n], key=lambda x: -card_value(P, x))
                if len(a) > 2 and a[2] and top and all(card_value(P, x) < SCRY_KEEP for x in top):
                    s.rng.shuffle(P.lib)  # Ponder: nothing worth drawing, shuffle it away
                    s.tell(
                        P,
                        "looks at",
                        _names([x["face"] for x in top]) + ", then",
                        s.v(P, "shuffles"),
                        "them away",
                        kind="look",
                    )
                else:
                    P.lib[:n] = top
                    if top:
                        s.tell(
                            P,
                            "looks at the top",
                            n,
                            "and",
                            s.v(P, "puts"),
                            "them back in the order",
                            _names([x["face"] for x in top]),
                            kind="look",
                        )
            elif k in ("scry", "surveil"):
                # look at the top N: keep what's worth drawing now, best first; the rest to the bottom (scry)
                # or the graveyard (surveil)
                n = min(v(a[1]), len(P.lib))
                seen = [P.lib.pop(0) for _ in range(n)]
                keep = sorted((x for x in seen if card_value(P, x) >= SCRY_KEEP), key=lambda x: -card_value(P, x))
                away = [x for x in seen if x not in keep]
                P.lib[:0] = keep
                if k == "scry":
                    P.lib += away
                else:
                    for x in away:
                        s.bury(P, x)
                if seen:
                    s.tell(
                        P,
                        "scries" if k == "scry" else k + "s",
                        n,
                        "and",
                        s.v(P, "keeps"),
                        _names([x["face"] for x in keep]) or "nothing",
                        "on top"
                        + (
                            ""
                            if not away
                            else f", {', '.join(x['face'] for x in away)} to the "
                            + ("bottom" if k == "scry" else "graveyard")
                        ),
                        kind="look",
                    )
            elif k == "putback":
                back = sorted([x for x in P.hand if x is not P.cmd], key=lambda x: card_value(P, x))[: v(a[1])]
                for x in back:
                    P.hand.remove(x)
                P.lib[:0] = sorted(back, key=lambda x: -card_value(P, x))  # the better one on top
                if back:
                    s.tell(P, "puts", " and ".join(x["face"] for x in back), "back on top", kind="look")
            elif k == "token":
                for _ in range(v(a[1])):
                    tk = s.token(P, a[2], a[3], a[4] if len(a) > 4 else (), *(a[5] if len(a) > 5 else ()))
                    if len(a) > 6:
                        tk[a[6]] = True  # prowess, or a Pest's "whenever this attacks, you gain 1 life"
            elif k == "opp_token":  # Strix Serenade: the countered spell's controller gets the Bird
                for _ in range(v(a[1])):
                    s.token(opp, a[2], a[3], a[4], *(a[5] if len(a) > 5 else ()))
            elif k == "token_attacking":  # Geist of Saint Traft's Angel: tapped and attacking, gone after combat
                for _ in range(v(a[1])):
                    tk = s.token(P, a[2], a[3], a[4], *(a[5] if len(a) > 5 else ()))
                    tk.update(tapped=True, sick=False, after_combat=True)
                    s.joined_attack.append(tk)
            elif k == "their_gain":  # Oust: the creature's controller gains 3
                s.tell(opp, "gains", v(a[1]), "life", kind="life")
                s.expect(opp, v(a[1]))
                opp.life += v(a[1])
            elif k == "ping":
                s.damage_best(opp, v(a[1]), P, src=card, players=len(a) > 3 and a[3], flt=a[2] if len(a) > 2 else None)
            elif k == "burn" and len(a) > 2 and a[2] == "lose":  # life loss, not damage
                s.say(
                    s.name_of(opp),
                    s.v(opp, "loses"),
                    v(a[1]),
                    "life" + (f" ({card['face']})" if card else ""),
                    who=opp,
                    kind="life",
                )
                s.expect(opp, -v(a[1]))
                opp.life -= v(a[1])
            elif k == "burn":
                n = s.axonil(P, opp, card, v(a[1]), True)
                s.say((card or {}).get("face", "A trigger"), "deals", n, "damage to", s.obj(opp), who=P, kind="damage")
                s.expect(opp, -n)
                opp.life -= n
                s.burned(P, opp)
            elif k == "drain":
                s.say((card or {}).get("face", "A trigger"), "drains", s.obj(opp), "for", v(a[1]), who=P, kind="life")
                s.expect(P, v(a[1]))
                s.expect(opp, -v(a[1]))
                P.life += v(a[1])
                opp.life -= v(a[1])
            elif k == "gain" and s.no_gain():
                pass  # Sunspine Lynx
            elif k == "gain":
                s.tell(P, "gains", v(a[1]), "life" + (f" ({card['face']})" if card else ""), kind="life")
                s.expect(P, v(a[1]))
                P.life += v(a[1])
            elif k == "counters":
                if src is not None and src in P.board:
                    n = s.more(P, v(a[1]))
                    src["p"] += n
                    src["t"] += n
                    src.setdefault("counters", {})
                    src["counters"]["P1P1"] = src["counters"].get("P1P1", 0) + n
                    s.tell_card(
                        P,
                        _face(src),
                        "gets",
                        "a +1/+1 counter" if n == 1 else f"{n} +1/+1 counters",
                        f"({src['p']}/{src['t']})",
                        kind="trigger",
                    )
            elif k == "pump":
                if a[1] == "equipped":
                    b = src.get("attached") if src is not None else None
                elif a[1] == "self":
                    b = src
                elif a[1] == "last":  # the creature the counters just went on
                    b = s.last_grown
                elif isinstance(a[1], tuple):  # Manifold Mouse: a creature of that type
                    mine = [x for x in P.board if a[1][1] in (x["card"].get("sub") or ()) and x["card"]["creature"]]
                    b = max(mine, key=lambda x: (not x["sick"], x["p"]), default=None)
                else:
                    ready = [x for x in P.board if x["card"]["creature"] and not x["sick"] and not s.phased(P, x)]
                    b = s.pump_on or max(ready, key=lambda x: (x["p"], board_worth(x)), default=None)
                if b is not None and b in P.board:
                    if a[1] == "base":  # base power and toughness: counters, Auras and pumps stay on top
                        x, y = a[2] - (b["card"]["p"] or 0), a[3] - (b["card"]["tough"] or 0)
                    else:
                        x, y = b["p"] if a[2] == "double" else v(a[2]), v(a[3])
                    s.pump(P, b, x, y, a[4])
                    if a[1] != "self":
                        s.aimed(P, b)
            elif k == "double_counters":
                n = src.get("counters", {}).get("P1P1", 0) if src is not None and src in P.board else 0
                if n:
                    src["p"] += n
                    src["t"] += n
                    src["counters"]["P1P1"] = 2 * n
                    s.tell_card(P, _face(src), "doubles its +1/+1 counters", f"({src['p']}/{src['t']})", kind="trigger")
            elif k == "aura_search":
                have = {x["card"]["face"] for x in P.board}
                pool = [
                    x
                    for x in P.lib
                    if "Aura" in (x.get("sub") or ())
                    and x["mv"] <= s.aura_mv
                    and x["face"] not in have
                    and AUTO.get(x["face"], {}).get("aura")
                ]
                if pool and src is not None and src in P.board:
                    size = lambda x: (
                        sum(s.val(AUTO[x["face"]]["aura"][q], P, x) for q in "pt") + len(AUTO[x["face"]]["aura"]["kw"])
                    )
                    w = max(pool, key=size)
                    if s.search_library(P, w) is not None:
                        P.board.append(
                            dict(
                                card=w,
                                p=1,
                                t=2,
                                sick=False,
                                kw=set(w["kw"]),
                                token=False,
                                cmd=False,
                                loyalty=None,
                                uid=s.next_uid(),
                                since=s.turn_id,
                                ramp=None,
                                goyf_base=None,
                            )
                        )
                        s.wear(P, P.board[-1], src)
            elif k == "counters_on":
                mine = [b for b in P.board if b["card"]["creature"] and a[2].match(b["card"], ("you",))
                        and not (b is s.aimed_b and "NotDefined" in a[2].spec)]  # fmt: skip  (Pawpatch Recruit: another one)
                if mine:
                    b = max(mine, key=lambda b: board_worth(b) + (0 if b["sick"] else 1))
                    n = s.more(P, v(a[1]))
                    s.last_grown = b
                    b["p"] += n
                    b["t"] += n
                    b.setdefault("counters", {})
                    b["counters"]["P1P1"] = b["counters"].get("P1P1", 0) + n
                    s.tell_card(
                        P,
                        _face(b),
                        "gets",
                        "a +1/+1 counter" if n == 1 else f"{n} +1/+1 counters",
                        f"({b['p']}/{b['t']})",
                        kind="trigger",
                    )
            elif k == "vanilla":
                b = s.vanilla_target(opp, a[1], a[2], a[3])
                if b is not None:
                    s.tell(P, "turns", b["card"]["face"], f"into a {a[1]}/{a[2]} with no abilities", kind="trigger")
                    b["card"] = dict(b["card"], face=b["card"]["face"] + " (vanilla)", p=a[1], tough=a[2],
                                     kw=frozenset(), roles=set(), orig=b["card"])  # fmt: skip
                    b["p"], b["t"], b["kw"] = a[1], a[2], set()
            elif k == "take_flt":
                s.take_card(opp, P, a[1])
            elif k == "take_exile":
                s.take_card(opp, P, a[1], exile=True)
            elif k == "their_discard_random":
                for _ in range(v(a[1])):
                    if opp.held():
                        x = s.rng.choice(opp.held())
                        opp.hand.remove(x)
                        s.bury(opp, x)
                        s.tell(opp, "discards", x["face"], "at random", kind="discard")
            elif k == "self_edict":
                b = min((b for b in P.board if b["card"]["creature"] and a[1].match(b["card"], ("you",))),
                        key=lambda b: s.keep_value(P, b), default=None)  # fmt: skip
                if b is not None:
                    s.kill(P, b, why="is sacrificed")
            elif k == "loot_discard":
                s.discard_worst(P, v(a[1]))
            elif k in ("sweep", "sweep_dmg"):
                s._tokens_gone = []
                for X in (opp, P):
                    for b in list(X.board):
                        if not b["card"]["creature"] or s.phased(X, b):
                            continue
                        rel = ("opp" if X is opp else "you",) + (("token",) if b["token"] else ())
                        if not a[2].match(b["card"], rel):
                            continue
                        if k == "sweep" or b["t"] <= v(a[1]):
                            s.kill(X, b, exiled=(k == "sweep" and a[1] == "exile"))
                s.tokens_died()
            elif k == "removal":
                base = card if card is not None else dict(face="trigger", colors=(), types=(), mv=0)
                s.apply_removal(P, opp, dict(base, removal=a[1], _host=src))
            elif k == "take":
                s.take_card(opp, P)
            elif k == "take_bottom":
                nl = [x for x in opp.hand if not x["land"]]
                if nl:
                    w = max(nl, key=lambda x: card_value(opp, x))
                    opp.hand.remove(w)
                    opp.lib.append(w)
                    opp.draw(1, None)
            elif k == "their_discard":
                s.discard_worst(opp, v(a[1]))
            elif k == "self_discard_draw":
                n = min(v(a[1]), sum(1 for x in P.hand if card_value(P, x) <= 2))
                if n:
                    s.discard_worst(P, n)
                    P.draw(n, opp)
            elif k == "mill_self":
                milled = []
                s.handled = P.lib[: v(a[1])]
                for _ in range(min(v(a[1]), len(P.lib))):
                    milled.append(P.lib[0]["face"])
                    s.bury(P, P.lib.pop(0))
                if milled:
                    s.tell(P, "mills", _names(milled), kind="look")
            elif k == "gy_exile":
                opp.exile += opp.gy
                opp.gy = []
            elif k == "put_in":
                cands = [x for x in P.hand if x is not P.cmd and not x["land"] and matches(x, a[1])]
                if cands:
                    x = max(cands, key=lambda x: threat_value(x))
                    P.hand.remove(x)
                    s.tell(P, "puts", x["face"], "onto the battlefield", kind="cast")
                    s.enter(P, x, opp)
                    b = next((b for b in P.board if b["card"] is x), None)
                    if len(a) > 2 and b is not None:
                        if a[2] == "sacrifice":  # Flash
                            s.kill(P, b, why="is sacrificed")
                        else:  # Sneak Attack: haste until the end step
                            b["sick"], b["fleeting"] = False, "Sacrifice"
            elif k == "gy_exile_one":
                pool = [x for x in opp.gy if len(a) < 2 or matches(x, a[1])]
                s.handled = []
                mine = [x for x in P.gy if (len(a) < 2 or matches(x, a[1])) and not x.get("escape")]
                if mine and any(AUTO.get(b["card"]["face"], {}).get("left_gy") for b in P.board):
                    w = min(mine, key=lambda x: threat_value(x) if x["creature"] else x["mv"] * 0.5)
                    P.gy = [x for x in P.gy if x is not w]  # Quintorius makes a Spirit of it
                    P.exile.append(w)
                    s.handled = [w]
                    s.left_gy(P)
                    continue
                if pool:
                    w = max(pool, key=lambda x: threat_value(x) if x["creature"] else x["mv"] * 0.5)
                    opp.gy.remove(w)
                    opp.exile.append(w)
                    s.handled = [w]
            elif k == "monarch":
                if not P.monarch:
                    s.tell(P, "becomes the monarch", kind="monarch")
                P.monarch = True
                opp.monarch = False
            elif k == "silence":
                opp.silenced = s.turn_id
                P.silence_used = s.turn_id
            elif k == "tutor":
                env = s.expr_env(P, card)
                ctx = lambda e, env=env: forgemod.evaluate(e[1], e[2], env)
                cands = [
                    x
                    for x in P.lib
                    if (a[2].match(x, ("you",), ctx) if isinstance(a[2], forgemod.Filter) else matches(x, a[2]))
                ]
                if not cands and a[1] == "battlefield":
                    s.search_library(P, None)
                    s.tell(P, "searches and finds nothing", kind="tutor")
                if cands:
                    w = max(
                        cands,
                        key=lambda x: (
                            threat_value(x) + 2 * s.piece_bonus(P, x)
                            if a[1] == "battlefield"
                            else card_value(P, x, opp)
                        ),
                    )
                    if s.search_library(P, w) is None:
                        continue
                    if a[1] == "battlefield":
                        s.tell(P, "searches for", w["face"] + ", putting it onto the battlefield", kind="tutor")
                        s.enter(P, w, opp)
                        P.stats["tutors"] += 1
                        continue
                    if a[1] == "hand":
                        P.hand.append(w)
                        for _ in range(v(a[3]) - 1 if len(a) > 3 else 0):  # "up to two"
                            more = [x for x in P.lib if a[2].match(x, ("you",), ctx)]
                            x = max(more, key=lambda x: card_value(P, x, opp), default=None)
                            if x is not None:
                                P.lib.remove(x)
                                P.hand.append(x)
                                s.tell(P, "finds", x["face"], "too", kind="tutor")
                    else:
                        P.lib.insert(0, w)
                    s.tell(
                        P,
                        "searches for",
                        w["face"] + ",",
                        "putting it",
                        "into hand" if a[1] == "hand" else "on top",
                        kind="tutor",
                    )
                    P.stats["tutors"] += 1
            elif k == "reanimate":
                s.reanimate_from(P, opp, a[1], a[2])
            elif k == "exhume":
                s.reanimate_from(P, opp, "own", {"types": ("Creature",)})
                s.reanimate_from(opp, P, "own", {"types": ("Creature",)})
            elif k == "lose_mv":
                P.life -= s.last_reanimated["mv"] if s.last_reanimated else 0
            elif k == "lose":
                P.life -= v(a[1])
            elif k == "regrow":
                cands = [x for x in P.gy if matches(x, a[1])]
                if cands:
                    w = max(cands, key=lambda x: card_value(P, x, opp))
                    P.gy.remove(w)
                    P.hand.append(w)
                    s.left_gy(P)
                    s.tell(P, "returns", w["face"], "from the graveyard to hand", kind="draw")
        P.stats["auto_triggers"] += 1

    # ---- casting
    def cast(s, P, c, srcs, opp, from_cmd=False, prefer=None):
        s._src = c.get("face")
        r = castable(P, c, srcs, from_cmd=from_cmd, prefer=prefer)
        if not r:
            return srcs, False
        combo, life, mode = r
        if c["face"] == "Deceit":
            c["_both"] = can_pay(srcs, c["g"], ["U", "U", "B", "B"][: 2 + len(c["pips"])], CREATURE, P.life, P.floor) is not None
        sure = (c.get("legendary") and any(srcs[i] == HALF for i in combo)
                or c["creature"] and any(srcs[i][:1] == "K" and tribe_ok(srcs[i], c) for i in combo)) and not c.get("uncounterable")  # fmt: skip
        if mode == "pitch" and not (c.get("pitch_sorcery_speed") and P.turn <= 3 and len(P.hand) >= 5):
            return srcs, False
        srcs = spend(srcs, combo)
        s.spent = len(combo)
        c["_paid"] = ()
        if life:
            s.expect(P, -life)  # told in the cast line
        P.life -= life
        if "Delve" in c["kw"]:
            n = max(0, c["g"] - (len(combo) - len(c["pips"])))
            ex = P.gy[:n]
            if c.get("delve_counters"):  # each instant and sorcery is a counter
                ex = sorted(P.gy, key=lambda x: not x["inst_sorc"])[:n]
            P.gy = [x for x in P.gy if not any(x is y for y in ex)]
            P.exile += ex
            if ex:
                s.left_gy(P)
            whole, c = c, dict(c)
            if c.get("delve_counters"):  # "enters with a +1/+1 counter ... for each instant and sorcery card exiled"
                c["p"] = (c["p"] or 3) + sum(1 for x in ex if x["inst_sorc"])
                c["tough"] = (c["tough"] or 3) + sum(1 for x in ex if x["inst_sorc"])
                c["orig"] = whole  # in any other zone it's the printed card
            P.hand = [c if x is whole else x for x in P.hand]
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
        if mode == "gift":
            opp.life += 3
        if mode == "halls":
            w = min(
                (x for x in P.hand if x is not c and set(x["colors"]) & set(c["colors"])),
                key=lambda x: s.discard_value(P, x),
            )
            P.hand.remove(w)
            s.discarded(P, w)
            s.bury(P, w)
        how = _how(mode)
        if life and "life)" not in how:
            how += f" (paying {life} life)"
        sac = None
        if c.get("sac_cost"):
            pool = sac_pool(P, c["sac_cost"])
            sac = min(pool, key=lambda b: 3 if "info" in b else (b["p"] + 0.5 * b["t"]) if b["token"]
                      else board_worth(b))  # fmt: skip
            s.sacrificed_mv = 0 if "info" in sac or sac["token"] else sac["card"]["mv"]
            how += f", sacrificing {sac['name'] if 'info' in sac else _face(sac)}"
        if c.get("gy_cost"):
            for x in sorted(P.gy, key=lambda x: threat_value(x) if x["creature"] else 0)[: c["gy_cost"]]:
                P.gy.remove(x)
                P.exile.append(x)
            s.left_gy(P)
        if not c.get("x_life"):
            s.x_paid = 0
        if c.get("x_mv"):
            s.x_paid = len(srcs)
            t = s.removal_target(P, opp, c)
            s.x_paid = t["card"]["mv"] if t is not None else 0
            srcs = srcs[s.x_paid :]
            how += f" with X={s.x_paid}"
        elif c.get("x_spell") and not c["creature"] and not c.get("converge"):
            s.x_paid = len(srcs)  # everything left goes into X
            srcs = []
            how += f" with X={s.x_paid}"
        elif c.get("x_etb"):  # Wan Shi Tong: X is read as it enters
            s.x_paid, srcs = len(srcs), []
            how += f" with X={s.x_paid}"
        elif c.get("x_creature"):  # Walking Ballista: {X}{X}
            s.x_paid = len(srcs) // c["x_creature"]
            s.x_card = c
            srcs = srcs[s.x_paid * c["x_creature"] :]
            how += f" with X={s.x_paid}"
        if c.get("converge"):  # pay a colour for each point of the target's mana value
            s.converge = s.colours_payable(P)
            t = s.removal_target(P, opp, c)
            srcs = srcs[max(0, (t["card"]["mv"] if t is not None else 1) - 1) :]
        if c.get("x_spell") or c.get("x_etb") or c.get("x_creature"):
            s.spent += len(P.untapped) - len(combo) - len(srcs) if len(P.untapped) > len(combo) + len(srcs) else 0
        P.untapped = srcs
        how += s.pay_extras(P, opp, c)
        srcs = P.untapped
        s.tell(P, "casts", c["face"] + how, "from the command zone" if from_cmd else "", kind="cast")
        s.sync_treasure(P)
        if sac is not None:
            s.kill(P, sac, why="is sacrificed")
        if not c["creature"]:
            pings = sum(1 for b in P.board if b.get("ping"))
            if pings:
                opp.life -= pings
        value = (
            threat_value(c, from_cmd)
            if ("threat" in c["roles"] or from_cmd)
            else (4 if c["roles"] & {"discard", "removal"} else 2.5)
        )
        if c["inst_sorc"] and c.get("forge") and not c["roles"] & {"removal", "sweeper"}:
            value = max(value, min(14.0, s.spell_does(P, opp, c)))  # a reanimation spell is worth its creature
        s.on_cast(P, c, opp)
        if from_cmd:
            s.m.setdefault(f"{P.name}_cmd_cast_turn", P.turn)
            s.m[f"{P.name}_answer_up"] = s.m.get(f"{P.name}_answer_up", s.has_answer(opp, P, c, from_cmd))
        tgt = None
        if s.recon_on is not None:
            tgt = s.recon_on
        elif c.get("removal") and "sweeper" not in c["roles"] and c["inst_sorc"]:  # a permanent's ability comes later
            tgt = s.removal_target(P, opp, c) if s.stack_fights else None
            if s.face_burn(P, opp, c, tgt):
                tgt = None
            if tgt is not None:
                value = max(value, board_worth(tgt) if not tgt["token"] else tgt["p"])
        if sure:  # Delighted Halfling's mana: "that spell can't be countered"
            c["uncounterable"] = True
        k = s.fight(P, c, from_cmd, max(value, s.stakes), target=tgt)
        if sure:
            c.pop("uncounterable")
        s.stopped = c if k is not None else None
        srcs = P.untapped
        if k is not None:
            if from_cmd:
                P.cmd_zone = True
                s.m[f"{P.name}_cmd_countered"] = 1
            else:
                dest = counter_dest(k)
                if dest == "hand":
                    P.hand.append(c)
                elif dest == "top":
                    P.lib.insert(0, c)
                elif dest == "bottom":
                    P.lib.append(c)
                elif dest == "exile":
                    P.exile.append(c)
                else:
                    s.bury(P, c)
            return srcs, True
        if mode == "impending":
            c = dict(
                c, creature=False, types=tuple(t for t in c["types"] if t != "Creature"), orig=c, time=c["impending"][0]
            )
        if mode == "prototype":
            c = dict(
                c, p=c["prototype"][1], tough=c["prototype"][2], mv=c["prototype"][0][0] + len(c["prototype"][0][1])
            )
        if s.pump_on is not None:
            s.resonate(P, opp, c)
        s.resolve(P, c, opp, from_cmd, evoked=(mode in ("evoke", "pitch") and c["creature"]))
        if mode == "warp":  # exiled at the end step, castable from exile later: it waits in hand, marked
            b = next((b for b in P.board if b["card"] is c), None)
            if b is not None:
                b["warp"] = True
        return P.untapped, True

    def try_sweeper(s, P, opp, srcs):
        def bval(b):
            if swapped_victim(b) and b in P.board:
                return -3  # our creature wearing Deadpool's text: losing it is a gain
            return board_worth(b) if not b["token"] else b["p"] + 0.5 * b["t"]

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
                options = [(x, f"mv{x}") for x in range(6)]  # X: destroy each with mana value X or less
            elif c["face"] == "Extinction Event":
                options = [(0, "odd"), (0, "even")]
            elif c.get("sweep"):
                sw = c["sweep"]
                if c.get("x_life"):
                    options = [(0, f"mv{x}", x) for x in range(1, 7) if P.life - x > P.floor]  # Vicious Rivalry
                elif sw[0] == "sweep":
                    options = [(0, ("flt", sw[2], sw[1]))]
                elif isinstance(sw[1], int):
                    options = [(0, sw[1])]
                else:
                    options = [(x, x) for x in range(1, 6)]  # X damage: pay X more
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
                    if isinstance(dmg, str) and dmg.startswith("mv"):
                        return b["card"]["mv"] <= int(dmg[2:])
                    if dmg in ("odd", "even"):
                        return b["card"]["mv"] % 2 == (1 if dmg == "odd" else 0)
                    if isinstance(dmg, tuple):
                        return dmg[1].match(b["card"], ("token",) if b["token"] else ())
                    return b["t"] <= dmg

                gain = sum(bval(b) for b in opp.board if dies(b)) - sum(bval(b) for b in P.board if dies(b))
                theirs = sum(1 for b in opp.board if dies(b))
                if getattr(P, "posture", "") == "control":
                    # the plan is a two-for-one: wait for a second creature, unless one is worth the card or
                    # we can't afford to wait
                    ok = (theirs >= 2 and gain >= 2) or gain >= 8 or P.life <= 8
                else:
                    ok = gain >= 4
                if ok and (best is None or gain > best[0]):
                    best = (gain, c, r, dies, life, dmg)
        if best is None or s.single_first(P, opp, srcs, best):
            return srcs
        gain, c, r, dies, life, dmg = best
        srcs = spend(srcs, r[0])
        P.life -= r[1] + life
        P.hand.remove(c)
        s.bury(P, c)
        s.tell(P, "casts", c["face"], kind="cast")
        P.untapped = srcs
        kind = (
            dmg[2]
            if isinstance(dmg, tuple)
            else "destroy"
            if dmg == 99 or (isinstance(dmg, str) and dmg.startswith("mv"))
            else "exile"
            if dmg in ("odd", "even")
            else ("shrink" if c["face"] == "Toxic Deluge" else "damage")
        )
        k = s.fight(P, c, False, gain if s.stack_fights else 6, sweep=dies, sweep_kind=kind)
        srcs = P.untapped
        if k is not None:
            return srcs
        s._tokens_gone = []
        if kind != "exile":
            s.nursery_save(opp)
        for X in (opp, P):
            for b in list(X.board):
                if dies(b) and not (s.stack_fights and s.shielded(X, b, c, kind)):
                    s.kill(X, b)
        s.tokens_died()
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
            not b["token"] and (b["card"]["creature"] or b["card"]["pw"]) and board_worth(b) >= 4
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
        if c.get("ritual"):
            P.untapped = P.untapped + [x + "~" for x in c["ritual"]]
            s.bury(P, c)
            return
        if AUTO.get(c["face"], {}).get("uncreature"):
            s.locked.pop(id(c), None)
            if s.recon_on is not None:  # on our own creature: Devoted Druid
                b = s.recon_on
                b["card"] = dict(b["card"], creature=False, types=("Artifact",), sub=("Vehicle",), orig=b["card"])
                s.tell(P, "turns", b["card"]["face"], "into an artifact that isn't a creature", kind="trigger")
            else:
                s.apply_removal(P, opp, c)
            P.exile.append(c)
            return
        if (
            c["creature"]
            or c["pw"]
            or ("threat" in c["roles"] and not c["inst_sorc"])
            or c.get("ramp")
            or c.get("one_shot")
            or SPECIAL.get(c["face"], {}).get("ramp")
        ):
            s.evoking = evoked
            s.enter(P, c, opp, cmd=from_cmd or bool(c.get("was_cmd")))
            s.evoking = False
            if "Aura" in (c.get("sub") or ()):
                s.aura_resolved(P, c, opp)
            if evoked and any(b["card"] is c for b in P.board):  # its own trigger may have exiled it already
                P.board = [b for b in P.board if b["card"] is not c]
                s.bury(P, c)
            if from_cmd and any(b["cmd"] for b in P.board) or from_cmd and c["face"] == "Uro, Titan of Nature's Wrath":
                s.m.setdefault(f"{P.name}_cmd_resolved_turn", P.turn)
            return
        if c.get("forge"):
            s.forge_resolve(P, opp, c)  # on the stack while it resolves: Flow State doesn't count itself
            if c.get("self_dest") == "library":
                P.lib.append(c)
                s.rng.shuffle(P.lib)
            elif c.get("self_dest") == "exile":
                P.exile.append(c)
            else:
                s.bury(P, c)
            return
        s.bury(P, c)
        if c.get("brutality"):
            s.brutality(P, opp, c)
        if c.get("discard") == "choose":
            s.take_card(opp, P, c.get("discard_filter"), c.get("discard_exile", False))
            if c.get("gy_exile") == "ac":
                g = [x for x in opp.gy if x["creature"] or is_artifact(x)]
                if g:
                    b = max(g, key=threat_value)
                    opp.gy.remove(b)
                    opp.exile.append(b)
                    s.tell(P, "exiles", b["face"], "from", s.whose(opp, False), "graveyard", kind="discard")
        elif c.get("discard") == "hymn":
            for _ in range(2):
                if opp.hand:
                    x = s.rng.choice(opp.hand)
                    opp.hand.remove(x)
                    s.bury(opp, x)
        if c.get("removal"):
            s.apply_removal(P, opp, c)
        if "sweeper" in c["roles"]:
            for b in list(opp.board) + list(P.board):
                if b["card"]["creature"]:
                    s.kill(opp if b in opp.board else P, b)
        if c.get("draw"):
            P.draw(c["draw"], opp)
        if c.get("look"):  # Expressive Iteration: look at three, one to hand, the rest to the bottom
            n, k = c["look"]
            seen = [P.lib.pop(0) for _ in range(min(n, len(P.lib)))]
            seen.sort(key=lambda x: -card_value(P, x))
            P.hand += seen[:k]
            P.lib += seen[k:]
            s.tell(
                P,
                "looks at",
                _names([x["face"] for x in seen]) + ", then",
                s.v(P, "takes"),
                _names([x["face"] for x in seen[:k]]),
                kind="draw",
            )
        nm = c["face"]
        if nm == combos.PACT:
            s.pact(P, opp)
        if nm == "Siphon Insight":
            P.hand.append(STOLEN)
        elif c.get("tutor") and P.lib:
            want = max(P.lib, key=lambda x: card_value(P, x))
            if s.search_library(P, want) is not None:
                P.hand.append(want)
        elif nm == "Sauron's Ransom":
            # the opponent splits the four to leave us the least; we take the pile worth more to us
            seen = [P.lib.pop(0) for _ in range(min(4, len(P.lib)))]
            vals = [card_value(P, x, opp) for x in seen]
            best = None
            for mask in range(1 << len(seen)):
                piles = (
                    [i for i in range(len(seen)) if mask >> i & 1],
                    [i for i in range(len(seen)) if not mask >> i & 1],
                )
                ours = max(piles, key=lambda ix: sum(vals[i] for i in ix))
                v = sum(vals[i] for i in ours)
                if best is None or v < best[0]:
                    best = (v, set(ours))
            P.hand += [x for i, x in enumerate(seen) if i in best[1]]
            for i, x in enumerate(seen):
                if i not in best[1]:
                    s.bury(P, x)

    # ---- combat
    def combat(s, A, D):
        A.tap_dorks()
        s.refresh_goyfs()
        s.refresh_auras(A)
        s.refresh_auras(D)
        s.before_attackers(A, D)
        s.crew_up(A, D)
        s.before_combat(A, D)
        attackers = [
            b
            for b in A.board
            if b["card"]["creature"] and not b["sick"] and not b.get("tapped") and b["p"] > 0 and not s.phased(A, b)
            and not kw_has(b, "defender")
        ]  # fmt: skip
        for b in list(A.board):
            if s.phased(A, b):
                continue
            if AUTO.get(b["card"]["face"], {}).get("combat"):
                s.run_atoms(A, D, AUTO[b["card"]["face"]]["combat"], b, b["card"])
        attackers = [b for b in attackers if b in A.board]
        for a, _b, X in statics(A):  # Ensnaring Bridge
            if a[0] == "bridge":
                attackers = [b for b in attackers if b["p"] <= len([x for x in X.hand if x is not X.cmd])]
        aragorn_lock = A.monarch and any(b["card"]["face"] == "Aragorn, King of Gondor" for b in attackers)
        blockers = [b for b in D.board if b["card"]["creature"] and not b.get("tapped") and not s.phased(D, b)
                    and not AUTO.get(b["card"]["face"], {}).get("cant_block")]  # fmt: skip
        lethal = (
            sum(
                a["p"] * (2 if kw_has(a, "double strike") else 1)
                for a in attackers
                if s.attack_outcome(A, a, blockers, aragorn_lock)[0] == "hits"
            )
            >= D.life
        )
        s.joined_attack = []
        if not lethal:
            attackers = s.spare_dorks(A, attackers)
        declared = s.choose_attack(A, D, attackers, blockers, aragorn_lock)  # all at once (CR 508.1)
        if not lethal and len(declared) < len(attackers):
            A.stats["held_back_to_block"] += len(attackers) - len(declared)
        for a in declared:  # declaring taps the attackers (CR 508.1f)
            if not kw_has(a, "vigilance"):
                if any(a is d for d in A.dorks()):  # a mana creature that attacks makes no mana after combat
                    left = list(A.untapped)
                    for x in A.dork_mana(a):
                        if x in left:
                            left.remove(x)
                    A.untapped = left
                a["tapped"] = True
            a["attacking"] = s.turn_id
        if declared:
            s.tell(A, "attacks with", _names([_pt(x) for x in declared]), kind="attack")
        if declared:
            s.attackers = declared
            for b in list(A.board):
                atoms = AUTO.get(b["card"]["face"], {}).get("attack_any")
                if atoms and b in A.board and not s.phased(A, b):
                    s.run_atoms(A, D, atoms, b, b["card"])
            s.attack_begun(A, D, declared)
            s.attack_declared(A, D, declared)
        for a in list(declared):  # then the attack triggers (CR 508.2)
            nm = a["card"]["face"]
            if a not in A.board:
                continue
            s.attack_token(A, D, a)
            if SPECIAL.get(nm, {}).get("kefka"):
                s.kefka(A, D)
                A.stats["kefka_triggers"] += 1
            if SPECIAL.get(nm, {}).get("balemurk") and a in A.board:
                s.balemurk(A)  # Overlord: "whenever this permanent enters or attacks"
            if SPECIAL.get(nm, {}).get("attack_token") and a in A.board:
                s.token(A, *SPECIAL[nm]["attack_token"])  # Slimefoot and Squee: enters or attacks
            if SPECIAL.get(nm, {}).get("phelia") and a in A.board:
                s.phelia(A, D, a, blockers)
            if nm == "Aragorn, King of Gondor" and not aragorn_lock and blockers:
                stop = max(blockers, key=lambda b: b["p"] + b["t"])  # up to one target creature can't block
                if not (s.stack_fights and kw_has(stop, "hexproof")):
                    stop["cant_block"] = s.turn_id
                    s.tell_card(
                        A,
                        "Aragorn",
                        "stops",
                        s.whose(D, False, stop["card"]["face"]),
                        stop["card"]["face"],
                        "from blocking",
                        kind="trigger",
                    )
            if AUTO.get(nm, {}).get("attack") and a in A.board:
                s.run_atoms(A, D, AUTO[nm]["attack"], a, a["card"])
            declared += [t for t in s.joined_attack if t not in declared]  # put onto the battlefield attacking
            blockers = [b for b in blockers if b in D.board and b.get("cant_block") != s.turn_id]
        declared = [a for a in declared if a in A.board]
        plan = []  # blocks: (attacker, how, blocker, trample through)
        for a in declared:
            how, blk, through = s.attack_outcome(A, a, blockers, aragorn_lock, committed=True)
            if blk is not None:
                blockers = [b for b in blockers if b is not blk]
            plan.append([a, how, blk, through])
        blockers = s.gang_blocks(A, D, plan, blockers, aragorn_lock)
        s.chump_if_lethal(A, D, plan, blockers, aragorn_lock)
        if plan and (s.trace or s.record):
            for a, how, blk, _t in plan:
                if blk is not None:
                    by = (
                        _names([_pt(b) for b in blk])
                        if how == "gang"
                        else _pt(blk) + (" (chump)" if how == "chump" else "")
                    )
                    s.tell(D, "blocks", _face(a), "with", by, kind="block")
        s.blocks_made(A, D, plan)
        s.tricks(A, D, plan)
        for a, how, blk, through in plan:
            nm = a["card"]["face"]
            if a not in A.board or blk is not None and how != "gang" and blk not in D.board:
                continue  # it's gone, or what blocked it is: a blocked attacker deals nothing
            if not kw_has(a, "vigilance"):
                a["tapped"] = True  # attacking taps it: it can't block on their turn
            if how == "gang":  # two blockers
                a_dies, dead, through = s.gang_result(a, blk)
                if kw_has(a, "lifelink"):
                    A.life += a["p"]
                for b in blk:
                    if kw_has(b, "lifelink"):
                        D.life += b["p"]
                s._src = a["card"]["face"]
                if through:
                    s.tell_card(A, _face(a), "tramples over for", through, kind="combat")
                    s.expect(D, -through)
                    D.life -= through
                D.stats["gang_blocks"] += 1
                if a_dies:
                    s.kill(A, a)
                for b in dead:
                    s.kill(D, b)
                continue
            if blk is not None:  # blocked: damage by the rules, deaths by exchange()
                a_dies, b_dies, _t, dealt, dealt_back = exchange(a, blk)
                if kw_has(a, "lifelink"):
                    A.life += dealt
                if kw_has(blk, "lifelink"):
                    D.life += dealt_back
                s._src = a["card"]["face"]
                if through:
                    s.tell_card(A, _face(a), "tramples over for", through, kind="combat")
                    s.expect(D, -through)
                D.life -= through  # trample
                if how == "chump":
                    D.stats["chump_blocks"] += 1
                if a_dies:
                    s.kill(A, a)
                if b_dies:
                    s.kill(D, blk)
                continue
            a["attacked_turn"] = A.turn
            dmg = a["p"] * (2 if kw_has(a, "double strike") else 1)
            # unless the attack is lethal, an attacker that can finish a planeswalker attacks it instead
            walkers = [w for w in D.board if w["card"]["pw"] and 0 < (w.get("loyalty") or 0) <= dmg
                       and not (w["token"] and w["loyalty"] < 3)]  # fmt: skip
            if walkers and not lethal:
                w = max(walkers, key=lambda w: board_worth(w))
                w["loyalty"] -= dmg
                if kw_has(a, "lifelink"):
                    A.life += dmg
                s.tell_card(
                    A,
                    _face(a),
                    "attacks",
                    s.whose(D, False, w["card"]["face"]),
                    w["card"]["face"],
                    f"for {dmg}",
                    kind="combat",
                )
                A.stats["walkers_attacked"] += 1
                s.kill(D, w)
                continue
            dmg = s.lash(D, dmg)
            if dmg <= 0:
                continue
            s.tell_card(A, _face(a), "hits", s.obj(D), "for", dmg, kind="combat")
            s._src = a["card"]["face"]
            s.hit_damage = dmg
            if kw_has(a, "lifelink"):
                A.life += dmg  # lifelink and the damage happen together
            s.expect(D, -dmg)
            D.life -= dmg
            if D.monarch and dmg > 0:
                D.monarch = False
                A.monarch = True
                s.tell(A, "becomes the monarch", kind="monarch")
            elif getattr(A, "monarch_on_hit", None) == s.turn_id and dmg > 0 and not A.monarch:
                A.monarch = True
                s.tell(A, "becomes the monarch", kind="monarch")
            if D.initiative and dmg > 0:
                s.take_initiative(A, D)
            if SPECIAL.get(nm, {}).get("hit_draw"):
                A.draw(1, D)
            if AUTO.get(nm, {}).get("hit"):
                s.run_atoms(A, D, AUTO[nm]["hit"], a, a["card"])
            for b in list(A.board):
                if AUTO.get(b["card"]["face"], {}).get("any_hit") and not s.phased(A, b):  # Enduring Curiosity
                    s.run_atoms(A, D, AUTO[b["card"]["face"]]["any_hit"], b, b["card"])
            s.jitte(A, D, a)
            for eq in list(a.get("equips", ())):
                if AUTO.get(eq["card"]["face"], {}).get("equip_hit"):
                    s.run_atoms(A, D, AUTO[eq["card"]["face"]]["equip_hit"], eq, eq["card"])
            s.staple_hit(A, D, a, dmg)
            if SPECIAL.get(nm, {}).get("hit_loot"):
                A.draw(1, D)
                s.discard_worst(A, 1)
            if SPECIAL.get(nm, {}).get("hit_connive"):
                A.draw(1, D)
                if A.hand:
                    w = min(A.hand, key=lambda x: card_value(A, x))
                    A.hand.remove(w)
                    s.bury(A, w)
                    if not w["land"]:
                        a["p"] += 1
                        a["t"] += 1
                    s.mayhem(A, D, w)
            if a["cmd"]:
                s.persistence(A)
        for tk in [b for b in A.board if b.get("after_combat")]:
            s.let_go(A, tk)
            A.board.remove(tk)  # Geist's Angel: exiled at end of combat
        for b in A.board:
            b.pop("attacking", None)  # combat is over
        s.kaito_down(A)

    def on_attack_value(s, A, a):
        return not a.get("ninja")  # Kaito doesn't attack into anything that kills him

    def chump_if_lethal(s, A, D, plan, blockers, lock=False):
        """Facing lethal, D blocks what it otherwise wouldn't: its cheapest creatures in front of the biggest
        unblocked hits, until the rest isn't lethal."""

        def hit(row):
            a = row[0]
            return a["p"] * (2 if kw_has(a, "double strike") else 1) if row[1] == "hits" else row[3]

        free = list(blockers)
        dead = sum(hit(r) for r in plan) >= D.life
        if (dead or s.pain(D, sum(hit(r) for r in plan)) >= PANIC) and not lock and s.block_to_live(D, plan, free):
            return
        while free and sum(hit(r) for r in plan) >= D.life:
            open_ = sorted((r for r in plan if r[1] == "hits"), key=hit, reverse=True)
            for r in open_:
                legal = [b for b in free if s.can_chump(r[0], b)]
                if legal:
                    b = min(legal, key=lambda b: board_worth(b) if not b["token"] else b["p"])
                    free.remove(b)
                    r[1], r[2], r[3] = "chump", b, exchange(r[0], b)[2]
                    break
            else:
                return

    def can_chump(s, a, b):
        """b can legally block a alone (evasion only: facing lethal, whether it's a good block doesn't matter).
        Menace needs two blockers, so a menace attacker isn't chumped here."""
        nm = a["card"]["face"]
        if protected_from(a, b["card"]) or a.get("slip") == s.turn_id:
            return False
        if SPECIAL.get(b["card"]["face"], {}).get("blocks_fliers_only") and not kw_has(a, "flying"):
            return False
        if ("Shadow" in a["kw"]) != ("Shadow" in b["kw"]):
            return False
        if SPECIAL.get(nm, {}).get("unblockable"):
            return False
        if AUTO.get(nm, {}).get("skulks_up") and b["p"] < a["p"]:
            return False
        if kw_has(a, "flying") and not (kw_has(b, "flying") or kw_has(b, "reach")):
            return False
        return not kw_has(a, "menace")

    def needed_home(s, A, declared, a):
        """Attacking taps a: it can't block on their turn. Keep it home when sending it too leaves A dead to the
        crack-back and keeping it home doesn't. Defending (the control role, no threat that wins alone), keep it
        home whenever attacking lets more of their crack-back through."""
        if kw_has(a, "vigilance"):
            return False
        back = s.incoming(A, away=declared + [a])
        home = s.incoming(A, away=declared)
        if getattr(A, "posture", "") == "defend" and back > home:
            return True
        return back >= A.life and home < A.life

    def attack_outcome(s, A, a, blockers, aragorn_lock=False, committed=False):
        """What happens if `a` attacks into `blockers`: ('stay'|'blocked'|'trade'|'hits', blocker or None, trample
        damage through a block). Deaths come from exchange(), the damage rules.
        combat() acts on it and the planner's damage estimate reads it, so the two can't disagree."""
        nm = a["card"]["face"]
        kw = a["kw"]

        def can_block(b):
            if aragorn_lock or protected_from(a, b["card"]) or a.get("slip") == s.turn_id:
                return False
            if SPECIAL.get(b["card"]["face"], {}).get("blocks_fliers_only") and not kw_has(a, "flying"):
                return False
            if ("Shadow" in kw) != ("Shadow" in b["kw"]):
                return False
            if SPECIAL.get(nm, {}).get("unblockable"):
                return False
            if AUTO.get(nm, {}).get("skulks_up") and b["p"] < a["p"]:
                return False
            if "Flying" in kw and not ({"Flying", "Reach"} & b["kw"]):
                return False
            return "Menace" not in kw  # one creature can't block it: gang_blocks finds two

        legal = [b for b in blockers if can_block(b)]
        if not legal:
            return "hits", None, 0
        ex = {id(b): exchange(a, b) for b in legal}
        killers = [b for b in legal if ex[id(b)][0]]
        good = [b for b in killers if not ex[id(b)][1]]  # kills the attacker and lives
        if not committed:  # once declared (an Angel made attacking, a trigger that changed the board) it can't stay
            if good and not swapped_victim(a):  # wearing Deadpool's text, it's happy to trade itself away
                return "stay", None, 0  # bad attack
            if killers and not s.on_attack_value(A, a):
                return "stay", None, 0
        if good:
            return "blocked", good[0], ex[id(good[0])][2]
        # a free block: the blocker lives and only trample gets through. The defender always takes it, so the
        # attack gains nothing and a declared attacker is simply blocked (Kefka in front of a 4/5 Pyrogoyf).
        safe = [b for b in legal if not ex[id(b)][1] and ex[id(b)][2] < max(0, a["p"])]
        if safe:
            if not committed and not swapped_victim(a):
                return "stay", None, 0
            blk = min(safe, key=lambda b: (ex[id(b)][2], board_worth(b)))
            return "blocked", blk, ex[id(blk)][2]
        trades = [b for b in killers if ex[id(b)][1]]
        # a defender playing the control role takes even trades too: its life is the resource it protects
        even = getattr(s.other(A), "posture", "") in ("defend", "protect", "control", "survive")
        value, low = board_worth(a), min(map(board_worth, trades), default=0)
        if trades and (value > low or even and value >= low):
            blk = min(trades, key=board_worth)
            return "trade", blk, ex[id(blk)][2]
        return "hits", None, 0

    def incoming(s, P, extra=(), gone=(), away=()):
        """Damage the opponent's creatures would deal P next turn if P adds `extra` creatures (cards cast now)
        and the board entries in `gone` are dead before combat. Same attack rules as combat()."""
        A = s.other(P)
        blockers = [b for b in P.board if b["card"]["creature"] and not b.get("tapped") and not any(b is x for x in away)
                    and not s.leaving(b)]  # fmt: skip
        for c in extra:
            if c["creature"]:
                p = c["p"] if c["p"] is not None else 1
                blockers.append(dict(card=c, p=p, t=c["tough"] if c["tough"] is not None else p + 1, kw=set(c["kw"])))
        attackers = [
            b for b in A.board
            if b["card"]["creature"] and b["p"] > 0 and not kw_has(b, "defender") and not any(b is g for g in gone)
        ]  # fmt: skip
        lock = A.monarch and any(b["card"]["face"] == "Aragorn, King of Gondor" for b in attackers)
        dmg = 0
        hits = []
        for a in attackers:
            how = s.attack_outcome(A, a, blockers, lock)[0]
            if how == "hits":
                hits.append(a)
                dmg += a["p"] * (2 if kw_has(a, "double strike") else 1)
            if how != "stay":  # attack triggers that make attacking tokens: Geist's Angel
                for t in AUTO.get(a["card"]["face"], {}).get("attack", ()):
                    if t[0] == "token_attacking" and isinstance(t[1], int):
                        fly = "Flying" in t[4]
                        if not any(not fly or ({"Flying", "Reach"} & b["kw"]) for b in blockers):
                            dmg += t[1] * t[2]  # nothing can block it
        if dmg >= P.life:  # facing lethal, P chump-blocks the biggest hits (as combat() does)
            free = list(blockers)
            for a in sorted(hits, key=lambda a: -a["p"] * (2 if kw_has(a, "double strike") else 1)):
                if dmg < P.life:
                    break
                b = next((b for b in free if s.can_chump(a, b)), None)
                if b is not None:
                    free.remove(b)
                    dmg -= a["p"] * (2 if kw_has(a, "double strike") else 1)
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
        s.say(f"--- {P.name} T{P.turn} life {P.life} hand:", [c["face"] for c in P.hand], who=P, kind="turn")
        s._src = None
        for b in P.board:
            if SPECIAL.get(b["card"]["face"], {}).get("gy_power"):
                b["p"] = (b["card"]["p"] or 0) + 2 * (len(P.gy) // 7)
        s.refresh_goyfs()
        s.pending_bounce = None
        kept = getattr(P, "kept_up", None)
        if kept:
            P.stats["holds_up"] += 1
            if any(k not in P.hand for k in kept):
                P.stats["holds_used"] += 1
        P.kept_up = None
        P.one_shot = [x for x in P.untapped if x.endswith("*") and x != TREASURE]
        orb = any(a[0] == "orb" for a, _b, _X in statics(P))
        lands_up = min(len(P.untapped), len(P.lands))
        for b in opp.board:
            if b.pop("detained", None):  # Tax Collector: only until its controller's next turn
                b.pop("tapped", None)
        for b in P.board:
            b["sick"] = False
            if b.get("stun"):  # a stun counter comes off instead of untapping
                b["stun"] -= 1
            else:
                b.pop("tapped", None)
        # upkeep, then the draw step (CR 503, 504)
        for X in (P, opp):
            if X.draw_next:
                n, X.draw_next = X.draw_next, 0
                X.draw(n, s.other(X))
        s.fading(P, opp)
        s.lash_upkeep(P)
        s.oculus(opp, P)
        s.suspend_due(P, opp)
        s.harnessed_upkeep(P, opp)
        if P.initiative:
            s.venture(P, opp)
        for b in list(P.board):
            if b in P.board and AUTO.get(b["card"]["face"], {}).get("upkeep"):
                s.run_atoms(P, opp, AUTO[b["card"]["face"]]["upkeep"], b, b["card"])
        for x in [x for x in P.gy if AUTO.get(x["face"], {}).get("gy_upkeep")]:  # Squee, Goblin Nabob
            P.gy.remove(x)
            P.hand.append(x)
            s.left_gy(P)
            s.tell(P, "returns", x["face"], "from the graveyard to hand", kind="draw")
        for b in list(P.board):
            loss = SPECIAL.get(b["card"]["face"], {}).get("upkeep_loss", 0)
            if loss:
                s.tell(P, "loses", loss, f"life ({_face(b)})", kind="life")
                s.expect(P, -loss)
                P.life -= loss
        if P.turn > 1 or P is not (s.us if s.on_play else s.op):
            for b in list(opp.board):  # "at the beginning of each opponent's draw step" (The Theorist)
                if AUTO.get(b["card"]["face"], {}).get("opp_draw") and not s.phased(opp, b):
                    s.run_atoms(opp, P, AUTO[b["card"]["face"]]["opp_draw"], b, b["card"])
            P.draw(1, None if P.turn == 1 else opp, step=True)
        P.untapped = P.sources()
        s.saga_lands(P, opp)
        s.wires(P, orb, lands_up)
        s.refresh_statics()
        s.from_main(P, opp)

    def from_main(s, P, opp):
        """The turn from main phase 1 on. sim/side_by_side.py starts here, from a position out of a real game."""
        for b in list(P.board):  # "at the beginning of your first main phase"
            if AUTO.get(b["card"]["face"], {}).get("main1") and b in P.board and not s.phased(P, b):
                s.run_atoms(P, opp, AUTO[b["card"]["face"]]["main1"], b, b["card"])
        if P.paradigm:
            s.do_capstone(P, opp, None, None, None)
        s.staple_upkeep(P, opp)
        s.commander_step(P, opp)
        s.cycle_step(P, opp)
        # land-light: cantrip first
        if not any(c["land"] or c["mdfc"] for c in P.hand):
            for c in list(P.hand):
                if (
                    c in P.hand
                    and "pump" not in c["roles"]
                    and ((c["inst_sorc"] and "draw" in c["roles"] and c["mv"] <= 1) or (c.get("eot") and c["mv"] <= 1))
                    and castable(P, c, P.untapped)
                ):
                    P.untapped, _ = s.cast(P, c, P.untapped, opp)
        s.go_for_lethal(P, opp, before_land=True)
        s.before_the_land(P, opp)
        s.play_lands(P, opp)
        s.go_for_lethal(P, opp, before_land=False)
        s.prime(P, opp)
        s.enable_discard(P, opp)
        s.combo_step(P, opp)
        s.burst(P, opp)
        s.parallax(P, opp)
        for b in P.board:  # Vivi Ornitier: X mana where X is its power, on our turn
            if AUTO.get(b["card"]["face"], {}).get("mana_power") and b["p"] > 0 and not s.phased(P, b):
                P.untapped += [VIVI] * b["p"]
                P.stats["vivi_mana"] += b["p"]
        P.posture = strategy.posture(s, P, s.position(P))
        P.stats["posture_" + P.posture] += 1
        if P is s.us and "us_ft" not in s.m and any(
            not b["token"] and (b["card"]["creature"] or b["card"]["pw"]) and b["card"] is not None
            and "threat" in b["card"]["roles"] and not s.phased(P, b) for b in P.board
        ):  # fmt: skip
            s.m["us_ft"] = P.turn  # the fundamental turn: the first time we untap with a threat down
        s.signature_first(P, opp)
        s.storm_turn(P, opp)
        srcs = s.try_sweeper(P, opp, P.untapped)
        P.untapped = srcs
        srcs = s.main_phase(P, opp, srcs, first=True)
        s.walkers(P, opp, first=True)
        s.storm_turn(P, opp)
        if s.pending_bounce:
            Q, bl, via = s.pending_bounce
            if bl in Q.lands:  # its mana was used first: the land returns once main phase 1 is done
                Q.lands.remove(bl)
                Q.hand.append(bl["card"])
                s.tell(Q, "returns", bl["name"], "to hand for", via, kind="trigger")
        P.untapped = srcs
        s.transform(P, opp)
        s.bestow(P, opp)
        s.equip_step(P, opp)
        s.staple_main(P, opp)
        s.adventure(P, opp, "main")
        s.side_adventures(P, opp, "main")
        s.prepared_step(P, opp, "first")
        s.activate_step(P, opp)
        s.wake_lands(P, opp)
        s.land_abilities(P, opp, "attack")
        s._src = None
        s.kaito_up(P)
        s.removal_window(opp, P, when="combat")  # their instant-speed removal at the beginning of combat
        s.ambush(opp, P)
        s.channel_step(opp, P, "attack")
        s.combat(P, opp)
        s.second_combat(P, opp)
        s.activate_step(P, opp, after=True)
        s.burn_out(P, opp, "main")
        s.play_lands(P, opp)  # a land drawn since main phase 1 (a cantrip, Kefka, a Frog's hit)
        s.combo_step(P, opp)
        P.untapped = s.main_phase(P, opp, P.untapped, first=False)
        n = len(P.lands)
        s.play_lands(P, opp)  # a land the spells of main phase 2 drew, and what it pays for
        if len(P.lands) > n:
            P.untapped = s.main_phase(P, opp, P.untapped, first=False)
        s.walkers(P, opp)
        s.staple_main(P, opp, late=True)
        s.spare_step(P, opp)
        s.saga_construct(P, opp)
        s.suspend_step(P, opp)
        s.cycle_step(P, opp, late=True)
        P.tap_dorks()
        P.untapped = [x for x in P.untapped if x != VIVI and not x.endswith("~")]  # unused, it empties with the phase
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
        for b in P.board:
            if b["card"].get("time"):
                b["card"] = dict(b["card"], time=b["card"]["time"] - 1)
                if b["card"]["time"] == 0:
                    b["card"] = b["card"]["orig"]
                    b["p"], b["t"] = b["card"]["p"], b["card"]["tough"]
        for V, card, was_cmd in s.flickered:  # Phelia's exile ends: back under its owner's control
            s.enter(V, card, s.other(V), cmd=was_cmd)
            for b in V.board:
                if b.pop("phelia_counter", None):  # it came back under her controller's control
                    b["p"], b["t"] = b["p"] + 1, b["t"] + 1
                    s.tell_card(V, "Phelia", "gets a +1/+1 counter", f"({b['p']}/{b['t']})", kind="trigger")
        s.flickered = []
        # the end step: "at the beginning of your end step" triggers (the monarch), then the opponent's
        # instant-speed removal and flash plays with what they kept up; then cleanup, down to seven cards
        if P.monarch:
            s._src = "the monarch"
            P.draw(1, opp)
        s._src = None
        s.end_of_turn(P, opp)
        s.end_step(opp, P)
        s.give_back(P)
        s.park(P)
        s.end_pumps()
        s.rest_lands()
        for X in (P, opp):  # Expressive Iteration's card not played this turn stays in exile
            gone = [c for c in X.hand if c.get("until_eot") is not None and c["until_eot"] <= s.turn_id]
            for c in gone:
                X.hand = [x for x in X.hand if x is not c]
                if c.get("_gy"):  # Tablet of Discovery
                    s.bury(X, c)
                else:
                    X.exile.append(c)
        s.frog_cleanup(P)
        if len(P.held()) > 7:
            gone = []
            while len(P.held()) > 7:
                w = min(P.held(), key=lambda c: card_value(P, c))
                P.hand.remove(w)
                s.bury(P, w)
                gone.append(w["face"])
            s.tell(P, "discards", _names(gone), "down to seven cards", kind="discard")

    def main_phase(s, P, opp, srcs, first):
        """Cast what P will this main phase. first: main phase 1, before combat, casts what bears on the attack
        (removal, discard, card draw, haste, creatures whose entering kills or taps a blocker, planeswalkers);
        creatures that only add a body wait for main phase 2, as a strong player casts them."""
        kept = []
        s.before_attack = first
        ninja = s.hold_for_ninjutsu(P, opp, srcs) if first else None
        if ninja:
            kept += [srcs[i] for i in ninja[0]]
            srcs = spend(srcs, ninja[0])
        for _ in range(8):
            P.untapped = srcs
            while s.cast_from_gy(P, opp, first):
                srcs = P.untapped
            top = s.top_card(P)
            opts = [c for c in s.proactive(P) + ([top] if top is not None and not top["land"] and not top["instant"] else [])
                    if castable(P, c, srcs, from_cmd=(c is P.cmd))]  # fmt: skip
            opts = [c for c in opts if not s.x_too_small(P, opp, c, srcs) and not s.suicidal(P, c)
                    and not s.does_nothing(P, opp, c) and not s.spare_legend(P, c)]  # fmt: skip
            if ninja:
                opts = [c for c in opts if c["face"] != signatures.KAITO]
            if first:  # main phase 1: what changes combat; the rest waits for main phase 2 (CR 505)
                opts = [c for c in opts if s.precombat(P, opp, c) and not s.starves(P, c, srcs)]
            opts = [
                c
                for c in opts
                if castable(P, c, srcs, from_cmd=(c is P.cmd))[2] != "pitch"
                or c.get("pitch_sorcery_speed")
                and P.turn <= 3
                and len(P.hand) >= 5
            ]  # fmt: skip  (cast refuses the rest)
            opts = [c for c in opts if s.aura_has_target(P, opp, c) and not s.etb_removal_idle(P, opp, c)]
            opts = [
                c
                for c in opts
                if not any(a[0] == "keep_one_each" for a in AUTO.get(c["face"], {}).get("spell", ()))
                or s.mode_value(P, opp, AUTO[c["face"]]["spell"]) >= 3
            ]  # Cataclysm when it costs them more
            opts = [c for c in opts if not (c.get("discard") and not opp.hand)]
            opts = [c for c in opts if "reanimate" not in c["roles"] or s.worth_reanimating(P, c)]
            opts = [c for c in opts if "modal" not in c["roles"] or c.get("spree") or s.modes_worth(P, c)]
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
                    and (s.removal_target(P, opp, c) is None or not s.worth_card(P, opp, c))
                    and not (c.get("modes") and "modal" in c["roles"] and s.modes_worth(P, c))
                )
            ]
            opts = [c for c in opts if "sweeper" not in c["roles"]]
            if P.posture == "control":  # hold back what our own sweeper would kill
                opts = [c for c in opts if not (c["creature"] and strategy.sweeper_kills(P, c))]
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
            # main phase 2 with more than seven cards: a card cast now beats a card discarded at cleanup
            overflow = not first and len(P.held()) > 7
            if not overflow:
                opts = s.pilot(P, opp, opts, srcs, first)
            if not overflow and (s.pacing(P) == "cautious" or s.styles[P.name].guard):
                opts = s.keep_answer_up(P, opp, opts, srcs, first)
            if not overflow and s.deadpool_waiting(P):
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
            if c is P.cmd and c["instant"] and c["creature"] and s.flash_plan(P, opp, first):
                r = castable(P, c, srcs, from_cmd=True)  # cast at the end of their turn: keep its mana
                kept += [srcs[i] for i in r[0]]
                srcs = spend(srcs, r[0])
                P.flash_cmd = s.turn_id
                continue
            key = s.key_spell(P, c)
            if c is top:  # cast from the top of the library
                P.lib.pop(0)
                P.hand.append(c)
                s.tell(P, "plays from the top of the library:", c["face"], kind="look")
            srcs, ok = s.cast(P, c, srcs, opp, from_cmd=(c is P.cmd), prefer=s.saver(P, opp, c, srcs))
            if not ok:
                break
            if key:
                P.open_waits.clear()  # it went for it: the next one waits afresh
        return srcs + kept

    def etb_removal_idle(s, P, opp, c):
        """A noncreature permanent that is only its entering removal (Portable Hole), with nothing to remove."""
        if c["creature"] or c["inst_sorc"] or c["pw"] or c.get("ramp"):
            return False
        etb = [a for a in AUTO.get(c["face"], {}).get("etb", ()) if a[0] == "removal"]
        if not etb:
            return False
        t = s.removal_target(P, opp, dict(c, removal=etb[0][1]))
        return t is None or board_worth(t) < 2.0  # Seam Rip isn't for a Map token

    def aura_has_target(s, P, opp, c):
        """An Aura that enchants a creature can't be cast with no creature to enchant (CR 303.4a)."""
        if "Aura" not in (c.get("sub") or ()) or c.get("tether"):
            return True  # Animate Dead enchants a card in a graveyard: worth_reanimating looks there
        land = re.search(r"Enchant (Forest|Island|Swamp|Mountain|Plains|land you control|land)\b", c.get("text") or "")
        if land:  # Utopia Sprawl: a Forest of P's to go on
            k = land.group(1)
            return any(k.startswith("land") or k in (x["card"].get("sub") or ()) for x in P.lands)
        m = re.search(r"Enchant (creature you control|creature or planeswalker|creature)", c.get("text") or "")
        if not m:
            return True
        mine = any(b["card"]["creature"] for b in P.board)
        if m.group(1) == "creature you control":
            return mine
        return mine or any(b["card"]["creature"] for b in opp.board)

    def starves(s, P, c, srcs):
        """Casting c in main phase 1 would leave too little mana for a creature waiting for main phase 2: card
        draw before combat mustn't cost the turn's threat (Lórien Revealed instead of Sheoldred)."""
        if c["creature"] or c.get("removal") or c.get("discard") or "removal" in c["roles"]:
            return False
        r = castable(P, c, srcs, from_cmd=(c is P.cmd))
        if not r:
            return False
        left = spend(srcs, r[0])
        waiting = [x for x in P.hand if x is not c and x["creature"] and "threat" in x["roles"]]
        if P.cmd is not None and P.cmd_zone and P.cmd is not c and P.cmd["creature"]:
            waiting.append(P.cmd)
        return any(
            castable(P, x, srcs, from_cmd=(x is P.cmd))
            and not castable(P, x, left, from_cmd=(x is P.cmd))
            and s.priority(P, x) > s.priority(P, c)
            for x in waiting
        )  # Sheoldred over Liliana

    def precombat(s, P, opp, c):
        """Is c worth casting before combat this turn?"""
        if not c["creature"]:
            spell = AUTO.get(c["face"], {}).get("spell") or ()
            return not (c["inst_sorc"] and spell and spell[0][0] == "blink")  # Daydream waits for the creature we warp in
        if P.surge == s.turn_id:
            return True  # The Naked Time: what enters this turn has haste
        if c["face"] == standard_cards.SPIDER_MAN:
            return s.best_copy(P) >= 2.0  # as something that does its work as it enters
        if AUTO.get(c["face"], {}).get("combat"):
            return True  # Ouroboroid: "at the beginning of combat" counts this turn
        if any(a[0] == "counters_all" for b in P.board for a in AUTO.get(b["card"]["face"], {}).get("combat", ())):
            return True  # and with one in play already, whatever joins it grows too
        if "Haste" in c["kw"] or c.get("removal") or c["pw"]:
            return True
        sp = SPECIAL.get(c["face"], {})
        if sp.keys() & {"etb_ping", "wasp", "chaos", "bowmasters", "phelia"}:
            return True
        au = AUTO.get(c["face"], {})
        return any(a[0] in ("removal", "ping", "burn", "vanilla", "tap", "fight", "bounce_all", "cryomancer", "thorin", "if",
                            "lynx") for a in au.get("etb", ()))  # fmt: skip

    def end_step(s, D, A):
        s.removal_window(D, A)
        s.adventure(D, A, "end")
        s.flash_window(D, A)
        s.spare_end(D, A)
        s.channel_step(D, A, "end")

    def pay_x(s, P, c, tgt=None):
        """The X of a spell cast outside main_phase, its base cost already paid."""
        s.pay_extras(P, s.other(P), c, tgt)
        if c.get("x_life"):
            return  # set by life_for_x, paid as life
        s.x_paid = 0
        if c.get("x_mv"):
            s.x_paid = tgt["card"]["mv"] if tgt is not None else 0
            P.untapped = P.untapped[s.x_paid :]
        elif c.get("converge"):
            P.untapped = P.untapped[max(0, (tgt["card"]["mv"] if tgt is not None else 1) - 1) :]
        elif c.get("x_creature"):
            s.x_paid, s.x_card = len(P.untapped) // c["x_creature"], c
            P.untapped = P.untapped[s.x_paid * c["x_creature"] :]
        elif c.get("x_spell") or c.get("x_etb"):
            s.x_paid, P.untapped = len(P.untapped), []

    def removal_window(s, D, A, when="end"):
        """D's instant-speed removal on A's best creature: at the beginning of A's combat, or at A's end step."""
        at = (
            ("at the beginning of", s.whose(A, False), "combat")
            if when == "combat"
            else ("at the end of", s.whose(A, False), "turn")
        )
        fb = next((x for x in D.hand if x["face"] == "Flashback"), None)
        if fb is not None:
            for k in sorted(
                [c for c in D.gy if c["instant"] and "removal" in c["roles"] and not c["creature"]],
                key=lambda c: c["mv"],
            ):
                tgt = s.removal_target(D, A, k)
                if tgt is None or board_worth(tgt) < 3:
                    continue
                r = can_pay(D.untapped, k["g"], list(k["pips"]) + ["R"], True, D.life, D.floor)
                if r:
                    s.pay_mana(D, r)
                    D.hand.remove(fb)
                    s.bury(D, fb)
                    D.gy.remove(k)
                    D.exile.append(k)
                    s.tell(D, "flashes back", k["face"], *at, kind="cast")
                    if (
                        not s.stack_fights
                        or s.fight(D, k, False, board_worth(tgt), target=tgt) is None
                    ):
                        s.apply_removal(D, A, k)
                    break
        for k in sorted([c for c in D.hand if c["instant"] and "removal" in c["roles"]], key=lambda c: c["mv"]):
            if k not in D.hand:
                continue
            tgt = s.removal_target(D, A, k)
            if tgt is None or board_worth(tgt) < s.kill_bar(D, A, k):
                continue
            r = castable(D, k, D.untapped, opp_turn=True)
            if not r:
                continue
            if r[2] == "pitch" and board_worth(tgt) < 6:
                continue
            s.pay_mana(D, r)
            s.pay_x(D, k, tgt)
            tgt = s.removal_target(D, A, k) or tgt  # a gift changes what it can hit
            D.hand.remove(k)
            if r[2] == "pitch":
                pitch = [x for x in D.hand if not x["land"] and k["pitch"] in x["colors"]]
                w = min(pitch, key=lambda x: card_value(D, x))
                D.hand.remove(w)
                D.exile.append(w)
            s.tell(D, "casts", k["face"] + _how(r[2]), *at, kind="cast")
            s.on_cast(D, k, A)
            if s.stack_fights and s.fight(D, k, False, board_worth(tgt), target=tgt) is not None:
                s.bury(D, k)
                continue
            if k["creature"]:
                s.evoking = r[2] in ("pitch", "evoke")
                s.enter(D, k, A, sick=False)
                s.evoking = False
                if r[2] in ("pitch", "evoke") and any(b["card"] is k for b in D.board):  # it may have left already
                    D.board = [b for b in D.board if b["card"] is not k]
                    s.bury(D, k)
            elif k.get("modes"):
                s.bury(D, k)
                s.locked.pop(id(k), None)
                s.play_modes(D, A, k)
            elif k.get("forge") and k["inst_sorc"] and k["face"] not in SPECIAL:
                s.resolve(D, k, A)  # all of it: Swords to Plowshares gives them life
            else:
                s.bury(D, k)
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
                s.tell(
                    D,
                    "pays {3} and sacrifices",
                    b["card"]["_orig"]["face"],
                    "(Deadpool's text):",
                    s.obj(A),
                    "draw" if s.obj(A) == "you" else "draws",
                    "a card",
                    kind="ability",
                )
                s.kill(D, b)
                A.draw(1, D)
        # tap-to-draw creatures that didn't attack on their controller's last turn (Doctor Doom, Unrivaled)
        for b in D.board:
            n = SPECIAL.get(b["card"]["face"], {}).get("tap_draw")
            if n and not b["sick"] and b.get("attacked_turn") != D.turn:
                D.draw(n, A)
                D.life -= n
        # flash threats / flash card draw with what's left
        if D.cmd is not None and D.cmd_zone and D.cmd["instant"] and D.cmd["creature"] and D.flash_cmd is not None:
            if castable(D, D.cmd, D.untapped, from_cmd=True, opp_turn=True):
                D.untapped, _ok = s.cast(D, D.cmd, D.untapped, A, from_cmd=True)
        for k in sorted(
            [
                c
                for c in D.hand
                if c["instant"]
                and not s.holds_piece(D, c)
                and (
                    c.get("eot")
                    or c["creature"]
                    or not c["inst_sorc"]
                    and not sorcery_like(c)  # Disruptor Flute
                    or c["face"]
                    in ("Siphon Insight", "Sauron's Ransom", "Consult the Star Charts", "Vivi's Persistence")
                )
                and "counter" not in c["roles"]
            ],
            key=lambda c: -c["mv"],
        ):
            if s.exposed(D, k):
                continue
            r = castable(D, k, D.untapped, opp_turn=True)
            if r and s.suicidal(D, k):
                continue
            kinds = {a[0] for a in AUTO.get(k["face"], {}).get("spell", ())}
            if k["inst_sorc"] and kinds and kinds <= standard.ATOMS and s.spell_worth(D, A, k) < 1.0:
                continue  # Evacuation with nothing to send back
            if r and (k.get("x_spell") or k.get("x_creature") or k.get("x_etb")) and len(D.untapped) - len(r[0]) < 2:
                continue  # Wan Shi Tong for X=0
            if r and r[2] == "normal" and k in D.hand:
                s.pay_mana(D, r)
                s.pay_x(D, k)
                s.spent = len(r[0])
                D.hand.remove(k)
                D.stats["flex_plays"] += 1
                s.tell(D, "casts", k["face"], "at the end of", s.whose(A, False), "turn", kind="cast")
                s.on_cast(D, k, A)
                if k["creature"] and s.stack_fights and s.fight(D, k, False, threat_value(k)) is not None:
                    s.bury(D, k)
                    continue
                if not k["inst_sorc"]:
                    s.enter(D, k, A, sick=False)
                else:
                    if k["face"] == "Vivi's Persistence":
                        s.bury(D, k)
                        s.token(D, 0, 1, (), "Wizard", ("B",))
                        D.board[-1]["ping"] = True
                        D.board[-1]["sick"] = False
                    elif k["face"] == "Consult the Star Charts":
                        take = 1
                        rk = can_pay(D.untapped, 1, ["U"], True, D.life, D.floor)  # kicker {1}{U} with what's left
                        if rk:
                            s.pay_mana(D, rk)
                            take = 2
                            D.stats["consult_kicked"] += 1
                        s.bury(D, k)
                        n = len(D.lands)
                        seen = [D.lib.pop(0) for _ in range(min(n, len(D.lib)))]
                        seen.sort(key=lambda x: -card_value(D, x))
                        D.hand += seen[:take]
                        D.lib += seen[take:]
                    else:
                        s.resolve(D, k, A)

    def run(s):
        turns = s.turns
        kept_us = s.mulligan(s.us)
        kept_op = s.mulligan(s.op)
        s.m["kept_us"] = kept_us
        s.m["kept_op"] = kept_op
        first, second = (s.us, s.op) if s.on_play else (s.op, s.us)
        s.caverns(second)
        s.leylines()
        s.live = True
        try:
            s.play_turns(first, second, turns)
        except GameOver:
            s.m["end_turn"] = max(s.us.turn, s.op.turn)
            s.say("The game ends:", "you lose" if s.us.life <= 0 else f"{s.name_of(s.op)} loses", kind="end")
        s.live = False
        if s.record:
            s.settle()
        s.snapshot(s.us, "end")
        s.snapshot(s.op, "end")
        m = s.m
        m["us_life"] = s.us.life
        m["op_life"] = s.op.life
        m["us_board"] = sum(
            board_worth(b) if not b["token"] else b["p"] + 0.5 * b["t"] for b in s.us.board
        )
        m["op_board"] = sum(
            board_worth(b) if not b["token"] else b["p"] + 0.5 * b["t"] for b in s.op.board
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
        m["us_postures"] = {k[8:]: v for k, v in s.us.stats.items() if k.startswith("posture_")}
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

    def play_turns(s, first, second, turns):
        for t in range(1, turns + 1):
            for P in (first, second):
                s.take_turn(P, s.other(P))
                if P is s.us:
                    s.m[f"lands_t{P.turn}"] = len(P.lands)
                    s.m[f"cols_t{P.turn}"] = "".join(sorted(set("".join(x["info"]["c"] for x in P.lands)) - {"C", "H", "K"}))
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
    policy="aggro-tapout",
    turns=10,
    trace=False,
    adapt=False,
    expose_mv=3,
    hold_weight=1.0,
    opp_plan=False,
    plan_life=True,
    stack=True,
    record=False,
    labels=None,
    realistic=False,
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
        record=record,
        realistic=realistic,
    )
    g.expose_mv = expose_mv
    g.labels.update(labels or {})
    m = g.run()
    m["opp_list"] = g.opp_list_id
    if record:
        return m, g.events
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
    ft = [r["us_ft"] for r in rows if r.get("us_ft")]
    if ft:  # the fundamental turn: the first time we untap with a threat on the board
        out["fundamental turn (first untap with a threat), mean"] = round(statistics.mean(ft), 2)
        out["untapped with a threat by our T5 %"] = pct(lambda r: r.get("us_ft", 99) <= 5)
    if any(r.get("us_postures") for r in rows):  # control and adaptive: how the turns were played
        for p in strategy.POSTURES:
            out[f"turns in posture {p}"] = avg(lambda r, p=p: (r.get("us_postures") or {}).get(p, 0))
    return out
