"""
Card abilities from Forge's card scripts (github.com/Card-Forge/forge, forge-gui/res/cardsfolder).

Forge writes every card in a few hundred building blocks: effect types (`SP$ Draw`, `DB$ Counter`),
trigger modes (`T:Mode$ ChangesZone`), static modes (`S:Mode$ CantBeCast`), replacement events
(`R:Event$ Moved`) and keywords. This module reads those scripts and translates the blocks deck-sim
plays into the engine's card fields and effect atoms; any block it doesn't play is listed, so
coverage and card-census can say exactly what a card is missing.

The scripts are GPL-3 and this repo is MIT, so nothing of Forge's is copied in: `load_scripts`
fetches the folder with git into a temporary directory at run time and keeps a parsed cache
(`forge_cards.json.gz`) in the data folder, like the MTGJSON cache. Without git or a network the
engine falls back to its oracle-text tagger, and the run says so.

Atoms are the tuples engine.Game.run_atoms plays (see its docstring). Amounts may be an int or an
("expr", text, svars) to evaluate when the effect resolves.
"""

import gzip
import json
import os
import re
import shutil
import stat
import subprocess
import tempfile
import time

REPO = "https://github.com/Card-Forge/forge.git"
SUBDIR = "forge-gui/res/cardsfolder"
CACHE_NAME = "forge_cards.json.gz"
MAX_AGE_DAYS = 7

# ------------------------------------------------------------------------------------------ fetching


def _rm_tree(path):
    def onerror(func, p, _exc):
        os.chmod(p, stat.S_IWRITE)
        func(p)

    shutil.rmtree(path, onerror=onerror)


def fetch_scripts(dest_json):
    """Sparse-clone the card folder into a temp dir, parse every script, write the gz cache."""
    tmp = tempfile.mkdtemp(prefix="forge-cards-")
    try:
        repo = os.path.join(tmp, "forge")
        run = dict(check=True, capture_output=True, text=True, timeout=600)
        subprocess.run(["git", "clone", "--depth", "1", "--filter=blob:none", "--sparse", REPO, repo], **run)
        subprocess.run(["git", "-C", repo, "sparse-checkout", "set", SUBDIR], **run)
        rev = subprocess.run(["git", "-C", repo, "log", "-1", "--format=%h %cI"], **run).stdout.strip()
        cards = {}
        root = os.path.join(repo, SUBDIR)
        for d, _, files in os.walk(root):
            for fn in files:
                if fn.endswith(".txt"):
                    with open(os.path.join(d, fn), encoding="utf-8", errors="replace") as fh:
                        faces = parse_script(fh.read())
                    if faces:
                        cards[faces[0]["name"]] = faces
        if not cards:
            raise RuntimeError("the Forge card folder was empty")
        part = dest_json + ".part"
        with gzip.open(part, "wt", encoding="utf-8") as fh:
            json.dump({"source": REPO, "revision": rev, "cards": cards}, fh)
        os.replace(part, dest_json)
        return len(cards)
    finally:
        _rm_tree(tmp)


_LOADED = {}


def load_scripts(data_dir, refresh=False, quiet=False):
    """{card name: [face, ...]} from the cache, refreshed by age. {} when there's no cache and no fetch."""
    path = os.path.join(data_dir, CACHE_NAME)
    fresh = os.path.exists(path) and (time.time() - os.path.getmtime(path)) < MAX_AGE_DAYS * 86400
    if refresh or not fresh:
        try:
            n = fetch_scripts(path)
            if not quiet:
                print(f"deck-sim: fetched {n} Forge card scripts")
        except (OSError, subprocess.SubprocessError, RuntimeError) as e:
            if not quiet:
                msg = "using the cached scripts" if os.path.exists(path) else "falling back to the oracle-text tagger"
                print(f"deck-sim: couldn't fetch Forge's card scripts ({type(e).__name__}: {e}); {msg}")
    if not os.path.exists(path):
        return {}
    key = (path, os.path.getmtime(path))
    if key not in _LOADED:
        with gzip.open(path, "rt", encoding="utf-8") as fh:
            _LOADED.clear()
            _LOADED[key] = json.load(fh)["cards"]
    return _LOADED[key]


# ------------------------------------------------------------------------------------------- parsing


def params(text):
    """'SP$ Draw | NumCards$ 3' -> {'SP': 'Draw', 'NumCards': '3'}. Keys keep Forge's spelling."""
    out = {}
    for part in text.split("|"):
        part = part.strip()
        if "$" not in part:
            continue
        k, _, v = part.partition("$")
        out[k.strip()] = v.strip()
    return out


def parse_script(text):
    """A Forge card script -> list of faces: name, cost, types, pt, K, A, T, S, R, svars."""
    faces = []
    for chunk in re.split(r"\n\s*ALTERNATE\s*\n", text):
        f = dict(name=None, cost="", types="", pt="", K=[], A=[], T=[], S=[], R=[], svars={}, alt="")
        for line in chunk.split("\n"):
            line = line.rstrip("\r")
            if not line or ":" not in line:
                continue
            tag, _, rest = line.partition(":")
            if tag == "Name":
                f["name"] = rest.strip()
            elif tag == "ManaCost":
                f["cost"] = rest.strip()
            elif tag == "Types":
                f["types"] = rest.strip()
            elif tag == "PT":
                f["pt"] = rest.strip()
            elif tag == "AlternateMode":
                f["alt"] = rest.strip()
            elif tag in ("K", "A", "T", "S", "R"):
                f[tag].append(rest.strip())
            elif tag == "SVar":
                k, _, v = rest.partition(":")
                f["svars"][k.strip()] = v.strip()
        if f["name"]:
            faces.append(f)
    return faces


# -------------------------------------------------------------------------------- values and filters

COLOR = {"White": "W", "Blue": "U", "Black": "B", "Red": "R", "Green": "G"}
CMP = {"LE": lambda a, b: a <= b, "LT": lambda a, b: a < b, "GE": lambda a, b: a >= b,
       "GT": lambda a, b: a > b, "EQ": lambda a, b: a == b, "NE": lambda a, b: a != b}  # fmt: skip


def amount(v, svars):
    """An amount param: an int now, or ("expr", text, svars) to evaluate at resolution."""
    if v is None or v == "":
        return 1
    v = str(v)
    if re.fullmatch(r"-?\d+", v):
        return int(v)
    if v in ("All", "Any"):
        return 99
    return ("expr", v, svars)


class Filter:
    """A Forge card filter ('Creature.cmcLE3+YouCtrl,Artifact') as a predicate over engine cards.

    match(card, rel) takes rel = set of {"you", "opp", "self", "token"} describing the card's
    relation to the source; ctx, when given, evaluates variables (cmcLEX)."""

    def __init__(self, spec, svars=None):
        self.spec = spec or "Card"
        self.svars = svars or {}
        self.unknown = set()
        self.alts = []
        for alt in self.spec.split(","):
            base, _, cond = alt.strip().partition(".")
            self.alts.append((base, [c for c in cond.split("+") if c]))

    def match(self, c, rel=(), ctx=None):
        return any(self._one(base, conds, c, rel, ctx) for base, conds in self.alts)

    def _one(self, base, conds, c, rel, ctx):
        types = set(c.get("types", ())) | set(c.get("sub", ())) | set(c.get("sup", ()))
        if base not in ("Card", "Spell", "Permanent", "Any", "") and base not in types:
            return False
        if base == "Permanent" and c.get("inst_sorc"):
            return False
        return all(self._cond(cond, c, types, rel, ctx) for cond in conds)

    def _cond(self, cond, c, types, rel, ctx):
        m = re.fullmatch(r"(cmc|power|toughness)(LE|LT|GE|GT|EQ|NE)(\w+)", cond)
        if m:
            what = {"cmc": c.get("mv", 0), "power": c.get("p") or 0, "toughness": c.get("tough") or 0}[m.group(1)]
            n = m.group(3)
            n = int(n) if n.isdigit() else (ctx(("expr", n, self.svars)) if ctx else 99)
            return CMP[m.group(2)](what, n)
        if cond.startswith("!"):
            return not self._cond(cond[1:], c, types, rel, ctx)
        if cond in ("YouDontCtrl", "TargetedPlayerCtrl", "TargetedPlayerOwn", "OppCtrl", "OppOwn"):
            return "opp" in rel
        neg = cond.startswith("non")
        word = cond[3:] if neg else cond
        if word in COLOR:
            return (COLOR[word] in c.get("colors", ())) != neg
        if word in ("Creature", "Land", "Artifact", "Enchantment", "Instant", "Sorcery", "Planeswalker", "Legendary"):
            return (word in types) != neg
        if word == "Colorless":
            return (not c.get("colors")) != neg
        if word == "Token":
            return ("token" in rel) != neg
        if cond in ("YouCtrl", "YouOwn"):
            return "you" in rel
        if cond in ("OppCtrl", "OppOwn"):
            return "opp" in rel
        if cond == "Other":
            return "self" not in rel
        if cond in ("Self", "StrictlySelf"):
            return "self" in rel
        if cond in ("token", "Token"):
            return "token" in rel
        if cond == "wasCastFromHand":
            return "from_hand" in rel  # Wash Away: "that wasn't cast from its owner's hand"
        if cond.startswith(("inZone", "inRealZone")) or cond in ("IsRemembered", "wasCast", "ChosenCard", "nonToken"):
            return cond != "nonToken" or "token" not in rel
        if word[:1].isupper() and word.isalpha():
            return (word in types) != neg  # a type or subtype: Equipment, Aura, Human, Elf
        self.unknown.add(cond)
        return False  # a condition we can't read never matches: better a miss than any card at all


# -------------------------------------------------------------------------------------- formulas


def evaluate(text, svars, env, depth=0):
    """Forge's amount formulas, the common forms. env: gy, hand, board, opp_board (card lists), life,
    revolt (bool), power. A form it doesn't know counts as 1 and sets env["unknown"]."""
    t = str(text).strip()
    if re.fullmatch(r"-?\d+", t):
        return int(t)
    if depth > 8:
        env["unknown"] = t
        return 1
    if t in svars:
        return evaluate(svars[t], svars, env, depth + 1)
    base, *ops = t.split("/")
    v = _count(base, svars, env, depth)
    for op in ops:
        m = re.fullmatch(r"(Plus|Minus|Times|LimitMax|LimitMin|Twice|HalfDown|HalfUp|Negative)\.?(.*)", op)
        if not m:
            env["unknown"] = op
            continue
        name, arg = m.group(1), m.group(2)
        n = evaluate(arg, svars, env, depth + 1) if arg else 0
        if name == "Plus":
            v += n
        elif name == "Minus":
            v -= n
        elif name == "Times":
            v *= n
        elif name == "LimitMax":
            v = min(v, n)
        elif name == "LimitMin":
            v = max(v, n)
        elif name == "Twice":
            v *= 2
        elif name == "HalfDown":
            v //= 2
        elif name == "HalfUp":
            v = (v + 1) // 2
        else:
            v = -v
    return v


def _count(base, svars, env, depth):
    if re.fullmatch(r"-?\d+", base):
        return int(base)
    if base.startswith("SVar$"):
        return evaluate(base[5:], svars, env, depth + 1)
    if base in svars:
        return evaluate(svars[base], svars, env, depth + 1)
    if base in ("PlayerCountRegisteredOpponents$HasPropertyLostLifeThisTurn",
                "PlayerCountOpponents$HasPropertyLostLifeThisTurn"):
        return env.get("opp_lost_life", 0)  # Kaito's 0: one opponent, who lost life this turn or didn't
    if base == "Sacrificed$CardManaCost":
        return env.get("sacrificed_mv", 0)
    if base == "Count$xPaid":
        return env.get("x_paid", 0)
    if base in ("Targeted$CardManaCost", "RememberedLKI$CardManaCost", "Remembered$CardManaCost"):
        return env.get("targeted_mv", 0)
    if not base.startswith("Count$"):
        env["unknown"] = base
        return 1
    body = base[6:]
    m = re.fullmatch(r"Compare (\w+) (LE|LT|GE|GT|EQ|NE)(-?\w+)\.(-?\w+)\.(-?\w+)", body)
    if m:
        left = evaluate(m.group(1), svars, env, depth + 1)
        right = evaluate(m.group(3), svars, env, depth + 1)
        return evaluate(m.group(4) if CMP[m.group(2)](left, right) else m.group(5), svars, env, depth + 1)
    m = re.fullmatch(r"Valid(Graveyard|Hand|Battlefield|Exile)? (.+)", body)
    if m:
        zone = {"Graveyard": "gy", "Hand": "hand", "Battlefield": "board", None: "board"}.get(m.group(1))
        if zone is None:
            env["unknown"] = body
            return 0
        flt = Filter(m.group(2), svars)
        return sum(1 for c in env.get(zone, ()) if flt.match(c, ("you",)))
    m = re.fullmatch(r"Revolt\.(\d+)\.(\d+)", body)
    if m:
        return int(m.group(1)) if env.get("revolt") else int(m.group(2))
    if body == "CardPower":
        return env.get("power", 0)
    if body == "YourLifeTotal":
        return env.get("life", 20)
    env["unknown"] = body
    return 1


def expr_ok(x):
    """Can evaluate() read this amount? Checked when a card is translated, so coverage can say so."""
    if not isinstance(x, tuple):
        return True
    env = dict(gy=[], hand=[], board=[], opp_board=[], life=20, revolt=False, power=0)
    evaluate(x[1], x[2], env)
    return "unknown" not in env


# ------------------------------------------------------------------------------------- translation

# Blocks the translator plays. Anything else on a card is listed as unsupported.
KEYWORDS_PLAYED = {
    "Flying", "First Strike", "Double Strike", "Trample", "Haste", "Vigilance", "Lifelink", "Deathtouch",
    "Menace", "Reach", "Hexproof", "Indestructible", "Shadow", "Flash", "Defender",
    # costs and alternative costs the engine reads from the cost line
    "Delve", "Evoke", "Affinity", "Equip", "Living Weapon", "For Mirrodin", "Enchant", "etbCounter",
}  # fmt: skip
# Params that narrow when or what an effect hits. One the translator doesn't handle for that effect type
# makes the card partial instead of being dropped without a word.
NARROWING = ("Condition", "TargetValid", "TargetsWith", "TargetRestriction", "Unless")
HANDLED_NARROWING = {
    "Counter": {"UnlessCost", "UnlessPayer", "TargetValidTargeting"},
    "Destroy": {"ConditionDefined", "ConditionPresent", "ConditionCompare"},
    # Esper Sentinel: "draw unless that player pays X" plays as a draw; opponents rarely pay
    "Draw": {"ConditionDefined", "ConditionPresent", "ConditionCompare", "UnlessCost", "UnlessPayer",
             "UnlessSwitched", "UnlessResolveSubs"},
}
# Bookkeeping steps with no game effect of their own. Attach and ChooseColor were here through 3.1.0, which
# claimed every Aura's attach and every colour choice as played.
NOOP_API = {"Cleanup", "StoreSVar", "RevealHand", "Reveal", "ChangeZoneResolve"}


class Translation:
    def __init__(self):
        self.fields = {}  # engine card fields: removal, counter, draw, look, discard, ...
        self.rules = {}  # AUTO rules: etb, dies, attack, hit, cast, upkeep, static, spell, modes, ...
        self.special = {}  # engine SPECIAL keys (trigger_counter, ramp, ...)
        self.blocks = []  # every block on the card
        self.unsupported = []  # the blocks not played
        self.played = 0  # how many blocks are played
        self.stack_tgt = ""

    def approx(self, what):
        """An effect played close to its text but not exactly: named, and the card counts as partial."""
        self.unsupported.append("approx:" + what)

    def block(self, label, ok):
        self.blocks.append(label)
        if ok:
            self.played += 1
        else:
            self.unsupported.append(label)
        return ok


def chain(start, svars, t):
    """Follow an ability and its SubAbility$ chain. Yields (params) for each step."""
    seen = set()
    p = params(start)
    while p is not None:
        yield p
        nxt = p.get("SubAbility")
        if not nxt or nxt in seen or nxt not in svars:
            return
        seen.add(nxt)
        p = params(svars[nxt])


def _api(p):
    return p.get("SP") or p.get("DB") or p.get("AB")


def temporary(steps):
    """A chain that exiles and brings the card back later (Flickerwisp) isn't removal: playing it as
    removal would overstate the card, so its exile is dropped and listed as not played."""
    return any(_api(st) == "DelayedTrigger" for st in steps)


def chain_atoms(start, svars, t, ctxkind="spell"):
    """Atoms for a whole SubAbility chain, and whether every step was played."""
    steps = list(chain(start, svars, t))
    atoms, ok = [], True
    for step in steps:
        got = effect_atoms(step, svars, t, ctxkind)
        if got is None:
            t.unsupported.append("api:" + str(_api(step)))
            ok = False
        atoms += got or []
    if temporary(steps):
        kept = [a for a in atoms if not (a[0] == "removal" and a[1].get("kind") == "exile")]
        if len(kept) < len(atoms):
            t.unsupported.append("temporary exile")
            ok = False
        atoms = kept
    return atoms, ok


TOKEN_KW = {"flying": "Flying", "vigilance": "Vigilance", "deathtouch": "Deathtouch", "lifelink": "Lifelink",
            "haste": "Haste", "trample": "Trample", "menace": "Menace", "reach": "Reach", "defender": "Defender",
            "firststrike": "First strike", "first": "First strike", "indestructible": "Indestructible",
            "hexproof": "Hexproof", "doublestrike": "Double strike"}  # fmt: skip


def token_keywords(script):
    """Keywords from a token script name, w_4_4_angel_flying -> (Flying,). None if a word isn't one we play."""
    words = script.split("_")[4:]
    kws = []
    i = 0
    while i < len(words):
        w = words[i]
        if w in ("first", "double") and i + 1 < len(words) and words[i + 1] == "strike":
            w, i = w + "strike", i + 1
        if w not in TOKEN_KW:
            return None
        kws.append(TOKEN_KW[w])
        i += 1
    return tuple(kws)


def effect_atoms(p, svars, t, ctxkind):
    """One effect step -> atoms (or None if not played). ctxkind: 'spell' or 'trigger'."""
    api = _api(p)
    for k in p:
        if k.startswith(NARROWING) and k not in HANDLED_NARROWING.get(api, ()):
            t.unsupported.append(f"param:{api}.{k}")
    defined = p.get("Defined", "")
    tgt = p.get("ValidTgts", "")
    n = lambda key, d=1: amount(p.get(key, d), svars)  # noqa: E731
    if api in NOOP_API:
        return []
    if api == "CopySpellAbility":
        t.stack_tgt = tgt  # Narset's Reversal: the copy isn't played; its return-to-hand reads this target
        return None
    if api == "ChooseCard" and p.get("ChooseEach") and defined == "Player" and p.get("SubAbility") in svars \
            and "nonChosenCard" in svars[p["SubAbility"]] and "SacrificeAll" in svars[p["SubAbility"]]:
        # Cataclysm: each player keeps one permanent of each listed type and sacrifices the rest
        return [("keep_one_each", tuple(x.strip() for x in p["ChooseEach"].split("&")))]
    if api == "SacrificeAll" and "nonChosenCard" in p.get("ValidCards", ""):
        return []  # the sacrifice half of keep_one_each
    if api == "ChooseCard" and "Opponent" in tgt and p.get("Choices", "").startswith("Creature"):
        return [("removal", dict(kind="edict", flt=Filter("Creature", svars)))]  # they pick one of theirs
    if api == "Draw":
        if p.get("UnlessCost") and p.get("UnlessSwitched") != "True":
            t.approx("draw-unless-pay played as a draw (the payment isn't offered)")  # Esper Sentinel
        if defined in ("Targeted", "TargetedPlayer") and not tgt:
            return []  # the targeted player draws: Vendilion Clique's replacement card, played by take_bottom
        if p.get("UnlessSwitched") == "True":
            m = re.fullmatch(r"Discard<(\d+)/Card>", p.get("UnlessCost", ""))
            if not m:
                return None
            return [("loot_discard", int(m.group(1))), ("draw", n("NumCards"))]  # Quintorius: discard, then draw
        if str(p.get("NumCards", "")) in svars and "Remembered$Amount" in svars[p["NumCards"]]:
            return []  # "draw that many": played by self_discard_draw
        if defined in ("", "You", "Self") or "Player" in tgt:
            return [("draw", n("NumCards"))]
        return None
    if api == "Dig":
        dest = p.get("DestinationZone", "Hand")
        if dest == "Hand":
            # ChangeNum "Any": every card that passes ChangeValid (Dihada's legendaries); the rest go to the
            # bottom unless DestinationZone2 says the graveyard (Malevolent Rumble, Dihada)
            many = str(p.get("ChangeNum", "")) in ("Any", "All")
            keep = n("DigNum") if many else n("ChangeNum")
            flt = Filter(p["ChangeValid"], svars) if p.get("ChangeValid") else None
            rest = "gy" if p.get("DestinationZone2") == "Graveyard" else (
                "top" if p.get("LibraryPosition2") == "0" else "bottom")
            return [("dig", n("DigNum"), keep, flt, rest)]
        if dest == "Exile" and p.get("RememberChanged"):
            return [("dig", 1, 1, None, "top", "turn")]  # Expressive Iteration: exiled, may be played this turn
        if dest == "Library":
            return [("dig_bottom", n("DigNum"), n("ChangeNum"))]  # the worst of them to the bottom
        return None
    if api == "RearrangeTopOfLibrary":  # Ponder: reorder, and shuffle away three bad cards
        return [("scry_like", n("NumCards"), p.get("MayShuffle") == "True")]
    if api == "Scry" and defined in ("", "You"):  # Preordain, and about 450 others
        return [("scry", n("ScryNum"))]
    if api == "Surveil" and defined in ("", "You"):  # Consider, and about 250 others
        return [("surveil", n("Amount"))]
    if api == "Mill":
        if defined in ("", "You"):
            return [("mill_self", n("NumCards"))]
        return None
    if api == "Counter":
        got = None
        for tt in p.get("TargetType", "Spell").split(","):
            if tt.startswith("Spell"):
                spec = tgt or "Card"
                if "." in tt:  # "Spell.Colorless": the spell's own restriction
                    spec = ",".join(f"{alt}.{tt.split('.', 1)[1]}" if "." not in alt else f"{alt}+{tt.split('.', 1)[1]}"
                                    for alt in spec.split(",") if alt != "Emblem")  # fmt: skip
                k = dict(flt=Filter(spec, svars))
                if p.get("Cost") and p.get("PrecostDesc"):  # Wash Away's cleave: another mode at another cost
                    k["cost"] = _forge_cost(p["Cost"])
                    k["label"] = p["PrecostDesc"].lower()
                if p.get("UnlessCost"):
                    m = re.fullmatch(r"(\d+)", p["UnlessCost"])
                    if m:
                        k["soft"] = int(m.group(1))
                if p.get("TargetValidTargeting", "").startswith("Permanent.YouCtrl"):
                    k["targets_mine"] = True  # Rebuff the Wicked
                dest = p.get("Destination", "Graveyard")
                where = {"Graveyard": None, "Hand": "hand", "TopOfLibrary": "top", "BottomOfLibrary": "bottom",
                         "Exile": "exile"}  # fmt: skip
                if dest not in where:
                    return None
                if where[dest] == "hand":
                    k["remand"] = True  # Remand: the spell goes back to its owner's hand
                elif where[dest]:
                    k["dest"] = where[dest]  # Memory Lapse: on top of the library
                t.fields.setdefault("counter_alts", []).append(k)
                got = [("counter_mode",)]
            elif tt in ("Activated", "Triggered"):
                t.special["trigger_counter"] = True
                got = got or []
        return got
    if api == "DealDamage":
        amt = n("NumDmg")
        if p.get("DividedAsYouChoose"):
            t.approx("damage divided among targets played as one target")  # Fury
        if defined in ("Opponent", "Player.Opponent") or tgt in ("Opponent", "Player.Opponent"):
            return [("burn", amt)]
        if tgt in ("Any", "Creature,Player,Planeswalker,Battle") or tgt.startswith("Creature") or tgt == "Any":
            players = tgt in ("Any", "Creature,Player,Planeswalker,Battle") or "Player" in tgt
            spec = ",".join(x for x in tgt.split(",") if x.startswith(("Creature", "Planeswalker"))) or "Creature"
            return [("ping", amt, Filter(spec, svars), players)]
        if tgt.startswith("Player") or defined.startswith("Player"):
            return [("burn", amt)]
        return None
    if api == "Destroy":
        if not tgt:
            return None
        spec = tgt
        if p.get("ConditionPresent") and p.get("ConditionDefined") == "Targeted":  # Fatal Push: mana value cap
            spec = p["ConditionPresent"]
        return [("removal", dict(kind="destroy", flt=Filter(spec, svars)))]
    if api == "Sacrifice":
        theirs = defined.startswith("Opponent") or "Player" in tgt or "Opponent" in tgt
        if theirs or p.get("Defined") == "Player.Opponent":
            return [("removal", dict(kind="edict", flt=Filter(p.get("SacValid", "Creature"), svars)))]
        return None
    if api == "ChangeZone":
        org, dst = p.get("Origin", ""), p.get("Destination", "")
        if org == "Stack" and not tgt and not p.get("TargetType") and defined in ("", "Parent", "Self"):
            return []  # the spell itself to exile or the library: the self_dest field
        if set(org.split(",")) == {"Stack", "Battlefield"} and dst in ("Hand", "Library") and tgt:
            # Sink into Stupor: "target spell or nonland permanent": a counter that returns it, and a bounce
            t.fields.setdefault("counter_alts", []).append(dict(flt=Filter(tgt, svars), remand=True))
            return [("counter_mode",), ("removal", dict(kind="bounce", flt=Filter(tgt, svars)))]
        if org == "Battlefield" and p.get("Hidden") and p.get("Chooser") in ("Targeted", "TargetedPlayer"):
            return [("removal", dict(kind="edict", flt=Filter(p.get("ChangeType", "Creature"), svars)))]
        if org == "Battlefield" and tgt and dst == "Library":
            # Oust: second from the top. Unexpectedly Absent: beneath the top X. -1 is the bottom.
            pos = p.get("LibraryPosition", "0")
            if not re.fullmatch(r"-?\d+", pos):
                t.approx(f"library position {pos} played as the top")
                pos = "0"
            return [("removal", dict(kind="tuck", pos=int(pos), flt=Filter(tgt, svars)))]
        if org == "Battlefield" and tgt:
            kind = {"Exile": "exile", "Hand": "bounce", "Graveyard": "destroy"}.get(dst)
            return [("removal", dict(kind=kind, flt=Filter(tgt, svars)))] if kind else None
        if org == "Library" and dst in ("Hand", "Library"):
            where = "hand" if dst == "Hand" else "top"
            return [("tutor", where, Filter(p.get("ChangeType", "Card"), svars))]
        if org == "Library" and dst == "Battlefield" and "Land" not in p.get("ChangeType", "Land") \
                and n("ChangeNum") == 1:
            # Green Sun's Zenith, Eldritch Evolution, Natural Order: one card straight onto the battlefield
            return [("tutor", "battlefield", Filter(p.get("ChangeType", "Creature"), svars))]
        if org == "Graveyard" and dst == "Battlefield" and p.get("DefinedPlayer") == "Player":
            return [("exhume",)]
        if org == "Hand" and dst == "Library" and p.get("Chooser") == "You" and "Player" in tgt:
            return [("take_bottom",)]  # Vendilion Clique
        if org == "Graveyard" and dst == "Battlefield":
            who = "own" if ("YouCtrl" in tgt or "YouOwn" in tgt) else "any"
            spec = tgt or p.get("ChangeType", "Creature")
            if defined == "Enchanted":
                spec, who = "Creature", "any"
            return [("reanimate", who, Filter(spec, svars))]
        if org == "Graveyard" and dst == "Hand":
            return [("regrow", Filter(tgt or p.get("ChangeType", "Card"), svars))]
        if org == "Graveyard" and dst == "Exile" and (tgt or p.get("Chooser") == "Targeted"):
            spec = p.get("ChangeType", "Card") if p.get("Chooser") == "Targeted" else tgt
            return [("gy_exile_one", Filter(spec, svars))]  # Ghost Vacuum, Deathrite Shaman, Scrabbling Claws
        if org == "Hand" and dst == "Battlefield" and p.get("ChangeType"):
            return [("put_in", Filter(p["ChangeType"], svars))]  # Stoneforge Mystic
        if org == "Hand" and dst == "Library":
            return [("putback", n("ChangeNum"))]
        theirs = "Player" in tgt or "Opponent" in tgt or p.get("DefinedPlayer") == "Targeted"
        if org == "Hand" and dst == "Exile" and p.get("Chooser") == "You" and theirs:
            return [("take_exile", Filter(p.get("ChangeType", "Card"), svars))]
        if org == "Stack" and dst == "Hand" and (p.get("TargetType") == "Spell" or p.get("Defined") == "Targeted"):
            spec = tgt or getattr(t, "stack_tgt", "") or "Card"
            t.fields.setdefault("counter_alts", []).append(dict(flt=Filter(spec, svars), remand=True))
            return [("counter_mode",)]
        return None
    if api == "ChangeZoneAll":
        org, dst = p.get("Origin", ""), p.get("Destination", "")
        if "Graveyard" in org and dst == "Exile":
            return [("gy_exile",)]  # Strategic Betrayal also exiles its chosen creature: the edict did that
        if org == "Battlefield" and dst in ("Exile", "Graveyard"):
            kind = "exile" if dst == "Exile" else "destroy"
            return [("sweep", kind, Filter(p.get("ChangeType", "Creature"), svars))]
        return None
    if api == "DestroyAll":
        return [("sweep", "destroy", Filter(p.get("ValidCards", "Creature"), svars))]
    if api == "DamageAll":
        return [("sweep_dmg", n("NumDmg"), Filter(p.get("ValidCards", "Creature"), svars))]
    if api == "PumpAll":
        d = p.get("NumDef", "0")
        if d.startswith("-"):
            return [("sweep_dmg", amount(d[1:], svars), Filter(p.get("ValidCards", "Creature"), svars))]
        return None
    if api == "Pump":
        d = p.get("NumDef", "0")
        if d.startswith("-") and tgt:
            return [("removal", dict(kind="shrink", n=amount(d[1:], svars), flt=Filter(tgt, svars)))]
        kws = p.get("KW", "")
        if "YouCtrl" in tgt and re.search(r"Hexproof|Indestructible", kws):
            pr = t.fields.setdefault("protect", {})
            pr["hexproof_one" if "Hexproof" in kws else "indestructible_one"] = True
            return []
        return None
    if api == "Token":
        script = p.get("TokenScript", "")
        m = re.match(r"^[wubrgc]+_(\d+)_(\d+)_", script)
        if m:
            kws = token_keywords(script)
            if kws is None:
                return None
            pw, tg = int(m.group(1)), int(m.group(2))
            words = script.split("_")
            tname = words[3].replace("-", " ").title() if len(words) > 3 else "Token"
            tcols = tuple(ch.upper() for ch in words[0] if ch in "wubrg")
            look = (tname, tcols)  # what the token is called and its colours, for the replay's art
            owner = p.get("TokenOwner", "You")
            if owner in ("TargetedController", "TargetedOwner", "Opponent"):
                return [("opp_token", n("TokenAmount"), pw, tg, kws, look)]  # Strix Serenade: its controller's Bird
            if owner != "You":
                return None
            if p.get("TokenAttacking") == "True":
                if p.get("AtEOT", "ExileCombat") not in ("ExileCombat", "Exile", "Sacrifice"):
                    return None
                # Geist of Saint Traft: tapped and attacking, gone at end of combat (Exile/Sacrifice: end of turn)
                return [("token_attacking", n("TokenAmount"), pw, tg, kws, look)]
            if p.get("AtEOT"):
                return None  # a token that leaves at end of turn isn't modelled outside combat
            return [("token", n("TokenAmount"), pw, tg, kws, look)]
        # Food and Clue tokens are played as what they become: 3 life, a card. Their {2} isn't charged.
        if script.startswith(("c_a_food", "c_a_clue")):
            t.approx("Food or Clue played as its result now; its {2} isn't paid")
        if script.startswith("c_a_food"):
            amt = n("TokenAmount")
            return [("gain", 3 * amt)] if isinstance(amt, int) else None
        if script.startswith("c_a_clue"):
            return [("draw", n("TokenAmount"))]
        return None
    if api == "GainLife":
        if defined in ("", "You"):
            return [("gain", n("LifeAmount"))]
        if defined in ("TargetedController", "TargetedOwner", "Opponent", "Player.Opponent"):
            return [("their_gain", n("LifeAmount"))]  # Oust: the creature's controller gains 3
        return None
    if api == "LoseLife":
        if defined in ("", "You"):
            return [("lose", n("LifeAmount"))]
        if "Opponent" in defined or "Player" in tgt or "Opponent" in tgt or defined == "Targeted":
            return [("burn", n("LifeAmount"), "lose")]  # Archon of Cruelty: "the targeted opponent loses 3 life"
        return None
    if api == "Discard":
        mode = p.get("Mode", "TgtChoose")
        if defined == "Player":  # each player discards: Liliana of the Veil's +1
            return [("their_discard", n("NumCards")), ("loot_discard", n("NumCards"))]
        if defined == "You":
            if p.get("Optional") == "True" and p.get("RememberDiscarded"):
                return [("self_discard_draw", n("NumCards"))]  # Tersa: discard up to N, draw that many
            return [("loot_discard", n("NumCards"))]
        if mode in ("RevealYouChoose", "TgtChooseYou", "LookYouChoose"):
            return [("take_flt", Filter(p.get("DiscardValid", "Card.nonLand"), svars))]
        if mode == "Random":
            return [("their_discard_random", n("NumCards"))]
        return [("their_discard", n("NumCards"))]
    if api == "PutCounter":
        if p.get("CounterType") == "P1P1" and tgt.startswith("Creature") and "OppCtrl" not in tgt:
            return [("counters_on", n("CounterNum"), Filter(tgt, svars))]  # The Wandering Emperor, Minsc & Boo
        if p.get("CounterType") == "P1P1" and defined in ("", "Self"):
            return [("counters", n("CounterNum"))]
        return None
    if api == "Animate":
        pw, tg = p.get("Power", ""), p.get("Toughness", "")
        if p.get("RemoveAllAbilities") == "True" and pw.isdigit() and tg.isdigit() and "Creature" in tgt:
            return [("vanilla", int(pw), int(tg), Filter(tgt, svars))]  # Oko's +1: their best creature becomes a 3/3
        return None
    if api == "Effect":
        stx = p.get("StaticAbilities", "")
        for s_name in stx.split(","):
            sp = params(svars.get(s_name.strip(), ""))
            if sp.get("Mode") == "CantBeCast" and sp.get("Caster") == "Opponent":
                return [("silence",)]
            if sp.get("MayPlay") == "True" and sp.get("AffectedZone") == "Exile" \
                    and "IsRemembered" in sp.get("Affected", ""):
                return []  # "you may play the exiled card this turn": the dig before it keeps that card playable
        return None
    if api == "Repeat" and p.get("RepeatSubAbility") in svars:
        atoms, ok = chain_atoms(svars[p["RepeatSubAbility"]], svars, t, ctxkind)
        if p.get("RepeatCheckSVar") or p.get("RepeatCount"):
            t.approx("a repeated effect played once")  # Grist's insect and mill
        return atoms if atoms else None
    if api == "Charm":
        return None  # handled by translate()
    return None


def translate(face, card):
    """Forge face -> Translation. card is the engine card (types, kw) being built."""
    t = Translation()
    svars = face["svars"]
    is_spell = "Instant" in face["types"] or "Sorcery" in face["types"]

    for kw in face["K"]:
        name = kw.split(":")[0].strip()
        ok = name in KEYWORDS_PLAYED
        if name == "Equip":
            cost = kw.split(":")[1] if ":" in kw else ""
            t.rules.setdefault("equip", {})["cost"] = _forge_cost(cost)
            ok = bool(t.rules["equip"]["cost"])
        elif name in ("Living Weapon", "For Mirrodin"):
            germ, rebel = (0, 0, (), "Phyrexian Germ", ("B",)), (2, 2, (), "Rebel", ("R",))
            t.rules["equip_token"] = germ if name == "Living Weapon" else rebel
        elif name == "etbCounter" and "instant and sorcery" in kw:
            t.rules["delve_counters"] = True
        elif name == "etbCounter":
            # "enters with N +1/+1 (or -1/-1) counters": its size. Through 3.1 this was counted as played and
            # ignored, so Moonshadow ({B}, six -1/-1 counters) played as a 7/7.
            parts = kw.split(":")
            kind, amt = (parts + ["", ""])[1:3]
            cond = parts[3] if len(parts) > 3 else ""
            step = {"P1P1": (1, 1), "M1M1": (-1, -1), "P1P0": (1, 0), "P0P1": (0, 1)}.get(kind)
            ok = bool(step) and amt.isdigit() and (not cond or cond.startswith("no Condition") and amt.isdigit())
            if ok:
                n_ = int(amt)
                t.rules["etb_counters"] = (step[0] * n_, step[1] * n_, kind, n_)
        elif name == "ETBReplacement" and kw.split(":")[-1] in svars and "NameCard" in svars[kw.split(":")[-1]]:
            ok = True  # names a card as it enters: the engine names the opponent's commander
        elif name == "AlternateAdditionalCost":
            # "discard a card or pay 3 life" (Bitter Triumph): the caster pays whichever option it can afford
            opts = []
            for part in kw.split(":")[1:]:
                m = re.fullmatch(r"PayLife<(\d+)>|Discard<(\d+)/Card>", part.strip())
                if m:
                    opts.append(("life", int(m.group(1))) if m.group(1) else ("discard", int(m.group(2))))
            if opts:
                t.fields["extra_cost"] = opts
            ok = bool(opts)
        t.block("kw:" + name, ok)

    for a in face["A"]:
        p = params(a)
        api = _api(p)
        if "SP" in p and api == "Charm":
            t.block("api:Charm", _charm(p, svars, t))
            continue
        if "SP" in p:
            if "Count$xPaid" in svars.values():
                t.fields["x_spell"] = True  # Green Sun's Zenith: the mana left goes into X
            for sv in svars.values():  # where the spell itself goes: "Shuffle Green Sun's Zenith into its
                q = params(sv)  # owner's library", "Exile Eldritch Evolution"
                if _api(q) == "ChangeZone" and q.get("Origin") == "Stack" and not q.get("TargetType") \
                        and not q.get("ValidTgts") and q.get("Defined", "Parent") in ("Parent", "Self"):
                    dest = {"Library": "library", "Exile": "exile"}.get(q.get("Destination", ""))
                    if dest:
                        t.fields["self_dest"] = dest
            m = re.search(r"Sac<1/(\w+)>", p.get("Cost", ""))
            if m:
                t.fields["sac_cost"] = m.group(1)  # Eldritch Evolution: sacrifice a creature as it's cast
            atoms, ok = chain_atoms(a, svars, t)
            t.block("api:" + str(api), ok)
            if atoms:
                t.rules.setdefault("spell", []).extend(atoms)
            continue
        # activated abilities
        if p.get("Planeswalker") == "True":
            _loyalty(a, p, svars, t)
            continue
        if api == "Mana":
            if p.get("Amount") and not p["Amount"].isdigit():
                # Vivi Ornitier: mana equal to its power, once a turn on our turn
                power = svars.get(p["Amount"], "").strip() == "Count$CardPower"
                cols = "".join(ch for ch in p.get("Produced", "") if ch in "WUBRG")
                if power and p.get("PlayerTurn") == "True" and cols:
                    t.rules["mana_power"] = cols
                t.block("ab:Mana(variable)", bool(t.rules.get("mana_power")))
                continue
            if "Land" not in face["types"]:
                prod = p.get("Produced", "")
                fixed = "Combo" not in prod and "Any" not in prod
                cols = "".join(ch for ch in prod if ch in "WUBRGC") if fixed else "Any"
                t.special["ramp"] = cols or "C"
            t.block("api:Mana", True)
            continue
        if api == "Protection" and p.get("Gains") == "Choice":
            cost = p.get("Cost", "")
            other = "Other" in p.get("ValidTgts", "")
            t.rules["protector"] = dict(cost="tap" if cost.startswith("T") else "sac", other=other)
            t.block("api:Protection", cost.strip() == "T" or cost.startswith("Sac"))
            continue
        cost = ability_cost(p.get("Cost", ""))
        zone = p.get("ActivationZone", "Battlefield")
        if cost is None or zone != "Battlefield" or "Land" in face["types"]:
            t.block("ab:" + str(api), False)  # a cost the engine can't pay, or an ability from hand or graveyard
            continue
        atoms, ok = chain_atoms(a, svars, t, "ability")
        if atoms:
            t.rules.setdefault("activated", []).append(dict(cost, atoms=atoms))
        t.block("ab:" + str(api), bool(atoms) and ok)

    for tr in face["T"]:
        p = params(tr)
        if (p.get("Mode") == "ChangesZoneAll" and p.get("Destination") == "Graveyard"
                and "counters_GE1_M1M1" in p.get("IsPresent", "") and "Permanent.YouOwn" in p.get("ValidCards", "")):
            t.rules["gy_shed"] = True  # Moonshadow: a permanent card to our graveyard removes a -1/-1 counter
            t.block("trig:ChangesZoneAll", True)
            continue
        when = _trigger_when(p)
        exe = p.get("Execute")
        if when is None or not exe or exe not in svars:
            t.block("trig:" + p.get("Mode", "?"), False)
            continue
        atoms, ok = chain_atoms(svars[exe], svars, t, "trigger")
        m = re.search(r"Sac<1/([^/>]+)", params(svars[exe]).get("Cost", ""))
        if atoms and m and m.group(1) != "CARDNAME":
            atoms = [("may_sac", Filter(m.group(1), svars))] + atoms  # Sephiroth: "you may sacrifice ... if you do"
        t.block("trig:" + p.get("Mode", "?"), bool(atoms) or ok)
        if atoms:
            t.rules.setdefault(when, []).extend(atoms)

    for st in face["S"]:
        p = params(st)
        mode = p.get("Mode")
        got = _static(p, t, svars)
        t.block("static:" + str(mode), got)

    for r in face["R"]:
        p = params(r)
        ok = _replacement(p, t)
        t.block("repl:" + str(p.get("Event")), ok)

    for when, atoms in list(t.rules.items()):
        seq = atoms if isinstance(atoms, list) else []
        if when == "modes":
            seq = [a for m in atoms if m for a in m]
        if when in ("loyalty", "activated"):
            seq = [a for ab in atoms for a in ab["atoms"]]
        for a in seq:
            exprs = [x for x in a if isinstance(x, tuple) and x and x[0] == "expr"] if isinstance(a, tuple) else []
            bad = [x for x in exprs if not expr_ok(x)]
            if bad:
                t.unsupported.append("amount:" + bad[0][1])
    # fields the engine casts and targets by, from the spell's atoms
    sp = t.rules.get("spell", [])
    if t.fields.get("counter_alts"):
        t.fields["counter"] = dict(alts=t.fields.pop("counter_alts"))
    rem = [x[1] for x in sp if x[0] == "removal"] + [
        dict(kind="damage", n=x[1], flt=x[2]) for x in sp if x[0] == "ping"
    ]
    if rem and is_spell and not t.rules.get("modes"):
        t.fields["removal"] = rem[0]
    sweeps = [x for x in sp if x[0] in ("sweep", "sweep_dmg")]
    if sweeps and is_spell:
        t.fields["sweep"] = sweeps[0]
    return t


def ability_cost(cost):
    """An activated ability's cost -> dict(mana, tap, sac_self, life, discard), or None when part of it isn't
    one the engine pays (tapping other permanents, exiling cards, counters, X)."""
    out = dict(mana="", tap=False, sac_self=False, life=0, discard=0)
    for part in cost.split():
        if re.fullmatch(r"\d+|[WUBRGC]", part):
            out["mana"] += "{" + part + "}"
        elif part == "T":
            out["tap"] = True
        elif part == "Sac<1/CARDNAME>":
            out["sac_self"] = True
        elif re.fullmatch(r"PayLife<\d+>", part):
            out["life"] = int(part[8:-1])
        elif re.fullmatch(r"Discard<\d+/Card>", part):
            out["discard"] = int(part[8:].split("/")[0])
        else:
            return None
    return out


def _loyalty(a, p, svars, t):
    """A planeswalker's loyalty ability: its loyalty change, and its effects."""
    api = _api(p)
    m = re.search(r"(Add|Sub)Counter<(\w+)/LOYALTY>", p.get("Cost", ""))
    if not m or not m.group(2).isdigit():
        t.block("pw:" + str(api) + "(X)", False)  # Ugin's -X
        return
    delta = int(m.group(2)) * (1 if m.group(1) == "Add" else -1)
    atoms, ok = chain_atoms(a, svars, t, "ability")
    t.rules.setdefault("loyalty", []).append(dict(delta=delta, atoms=atoms, ult=p.get("Ultimate") == "True"))
    t.block("pw:" + str(api), bool(atoms) or ok)


def _forge_cost(cost):
    """'1 R' -> '{1}{R}'; '' when it isn't plain mana."""
    parts = cost.strip().split()
    if not parts or not all(re.fullmatch(r"\d+|[WUBRGC]", x) for x in parts):
        return ""
    return "".join("{" + x + "}" for x in parts)


def _charm(p, svars, t):
    choices = [c.strip() for c in p.get("Choices", "").split(",") if c.strip()]
    modes = []
    for ch in choices:
        if ch not in svars:
            modes.append(None)
            continue
        atoms, ok = chain_atoms(svars[ch], svars, t)
        modes.append(atoms if ok else None)
        if not ok:
            t.unsupported.append("mode:" + ch)
    n = p.get("CharmNum", "1")
    texts = []
    for ch in choices:
        m = re.search(r"SpellDescription\$\s*([^|]+)", svars.get(ch, ""))
        texts.append(m.group(1).strip() if m else None)
    t.rules["mode_text"] = texts  # what each mode says, for the log
    t.rules["modes"] = modes
    t.rules["choose"] = int(n) if n.isdigit() else 1
    t.rules["repeat"] = p.get("CanRepeatModes") == "True"
    return any(modes)


def _trigger_when(p):
    mode, vc = p.get("Mode"), p.get("ValidCard", "")
    if mode == "ChangesZone":
        if p.get("Destination") == "Battlefield" and vc in ("Card.Self", "Creature.Self", "Permanent.Self"):
            return "etb"
        if p.get("Origin") == "Battlefield" and p.get("Destination") == "Graveyard":
            if vc in ("Card.Self", "Creature.Self"):
                return "dies"
            if vc in ("Card.EquippedBy", "Creature.EquippedBy"):
                return "equip_dies"
        return None
    if mode == "Attacks" and vc in ("Card.Self", "Creature.Self"):
        return "attack"
    if mode == "DamageDone" and p.get("ValidSource") in ("Card.Self", "Creature.Self"):
        if p.get("CombatDamage") == "True" and p.get("ValidTarget", "").startswith(("Player", "Opponent")):
            return "hit"
        return None
    if mode == "SpellCast":
        who = p.get("ValidActivatingPlayer", "")
        if who == "You" and vc in ("Card.nonCreature",):
            return "cast"
        if who == "You" and vc in ("Instant,Sorcery", "Card.Instant,Card.Sorcery"):
            return "cast_is"
        if who in ("Opponent", "Player.Opponent") and vc == "Card.nonCreature" and p.get("ActivatorThisTurnCast"):
            return "opp_first_noncreature"
        if who == "You" and vc in ("Card.YouCtrl", "Card") and p.get("ActivatorThisTurnCast") == "EQ2":
            return "second_spell"  # Cori-Steel Cutter: our second spell each turn
        return None
    if mode == "Phase" and p.get("ValidPlayer") == "Opponent" and p.get("Phase") == "Draw":
        return "opp_draw"  # The Theorist: a card at the beginning of each opponent's draw step
    if mode == "Phase" and p.get("ValidPlayer") == "You":
        return {"Upkeep": "upkeep", "BeginCombat": "combat"}.get(p.get("Phase"))
    if mode == "SearchedLibrary" and p.get("ValidPlayer") == "Opponent":
        return "opp_search"
    return None


def _static(p, t, svars):
    mode = p.get("Mode")
    if mode == "Continuous" and (p.get("AffectedDefined") == "Equipped" or "EquippedBy" in p.get("Affected", "")):
        e = t.rules.setdefault("equip", {})
        e["p"] = int(p.get("AddPower", "0")) if re.fullmatch(r"-?\d+", p.get("AddPower", "0")) else 0
        e["t"] = int(p.get("AddToughness", "0")) if re.fullmatch(r"-?\d+", p.get("AddToughness", "0")) else 0
        e["kw"] = tuple(k for k in p.get("AddKeyword", "").split(" & ") if k in KEYWORDS_PLAYED)
        return True
    if mode == "CantBeCast" and p.get("Caster") == "Opponent":
        if "wasCastFromTheirHand" in p.get("ValidCard", ""):
            t.rules.setdefault("static", []).append(("hand_only",))
            return True
        if p.get("Condition") == "PlayerTurn" or (p.get("OnlySorcerySpeed") == "True" and p.get("ValidCard") == "Card"):
            # Teferi, Time Raveler's sorcery speed is played as "not on my turn": 1v1, that's most of it
            if p.get("OnlySorcerySpeed") == "True":
                t.approx("sorcery speed played as no spells on our turn")
            t.rules.setdefault("static", []).append(("not_on_my_turn",))
            return True
        if p.get("ValidCard") in ("Card", "Card.nonCreature") and not p.get("Condition"):
            return False
    if mode == "CantBeCast" and p.get("NumLimitEachTurn") == "1" and p.get("Caster") in ("Player", None):
        what = "noncreature" if "nonCreature" in p.get("ValidCard", "") else "all"
        t.rules.setdefault("static", []).append(("one_spell", what))
        return True
    if mode == "CantBeActivated":
        vc = p.get("ValidCard", "Card")
        who = "opp" if p.get("Activator") == "Opponent" else "all"
        if "NamedCard" in vc:  # Pithing Needle: names a card as it enters
            t.rules.setdefault("static", []).append(("no_activate", None, who, True))
        else:
            t.rules.setdefault("static", []).append(("no_activate", Filter(vc, svars), who, False))
        return True
    if mode == "RaiseCost" and p.get("Type", "Spell") == "Spell" and re.fullmatch(r"\d+", p.get("Amount", "")):
        what = "noncreature" if "nonCreature" in p.get("ValidCard", "") else "all"
        who = "opp" if p.get("Activator") == "Opponent" else "all"
        if "ValidCard" in p and p["ValidCard"] not in ("Card", "Card.nonCreature"):
            if "NamedCard" in p["ValidCard"]:
                t.rules.setdefault("static", []).append(("name_tax", int(p["Amount"])))
                return True
            return False
        t.rules.setdefault("static", []).append(("tax", int(p["Amount"]), what, who))
        return True
    if mode == "Continuous" and p.get("ControlOpponentsSearchingLibrary"):
        return True  # Opposition Agent: the search_steal replacement plays it
    if mode == "AlternativeCost":
        cost = p.get("Cost", "")
        if cost == "Return<1/Island>":
            t.fields["free_island"] = True  # Daze
            return True
        # pitch costs (Force of Will, Solitude): the engine reads them from the oracle text
        return bool(re.fullmatch(r"(PayLife<\d+> )?ExileFromHand<1/Card\.\w+(\+Other)?>( PayLife<\d+>)?", cost))
    if mode == "ReduceCost":
        return bool(t.fields.get("_reduce_read"))
    return False


def _replacement(p, t):
    ev = p.get("Event")
    if ev == "Moved":
        vc = p.get("ValidCard", "")
        if (
            p.get("Destination") == "Graveyard"
            and p.get("ReplaceWith")
            and "Exile" in p.get("ReplaceWith", "")
            or (p.get("Destination") == "Graveyard" and "OppOwn" in vc)
        ):
            t.rules.setdefault("static", []).append(("gy_to_exile", "opp" if "OppOwn" in vc else "all"))
            return True
        if p.get("Destination") == "Battlefield" and "!wasCast" in vc and p.get("ReplaceWith"):
            t.rules.setdefault("static", []).append(("no_cheat",))  # Containment Priest
            return True
        if p.get("Destination") == "Battlefield" and "Graveyard" in p.get("Origin", "") and p.get("Prevent"):
            t.rules.setdefault("static", []).append(("no_gy_enter",))  # Grafdigger's Cage
            return True
        if p.get("FoundSearchingLibrary") == "True":
            t.rules.setdefault("static", []).append(("search_steal",))
            return True
        if vc in ("Card.Self",) and p.get("Destination") == "Battlefield":
            return True  # enters tapped, or with a choice the engine doesn't make
    return False
