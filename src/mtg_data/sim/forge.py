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


def filters_in(x, seen=None):
    """Every Filter somewhere inside x (rules, fields, atoms)."""
    seen = set() if seen is None else seen
    if id(x) in seen:
        return
    seen.add(id(x))
    if isinstance(x, Filter):
        yield x
    elif isinstance(x, dict):
        for v in x.values():
            yield from filters_in(v, seen)
    elif isinstance(x, (list, tuple, set, frozenset)):
        for v in x:
            yield from filters_in(v, seen)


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

    def unreadable(self):
        """Conditions of this filter the engine can't read. Such a filter matches nothing, so coverage reports it."""
        blank = dict(types=(), sub=(), mv=0, colors=(), kw=set(), p=0, tough=0, face="", name="")
        known, self.unknown = self.unknown, set()
        for _base, conds in self.alts:
            for cond in conds:
                self._cond(cond, blank, set(), (), lambda e: 0)
        out, self.unknown = self.unknown, known
        return out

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
        if word.startswith("with") and word[4:5].isupper():
            return (
                re.sub(r"(?<=[a-z])(?=[A-Z])", " ", word[4:]).capitalize() in {k.capitalize() for k in c.get("kw", ())}
            ) != neg
        if word == "Colorless":
            return (not c.get("colors")) != neg
        if word in ("Token", "token"):
            return ("token" in rel or c.get("name") == "token") != neg
        if cond in ("YouCtrl", "YouOwn"):
            return "you" in rel
        if cond in ("OppCtrl", "OppOwn"):
            return "opp" in rel
        if cond == "Other":
            return "self" not in rel
        if cond in ("Self", "StrictlySelf"):
            return "self" in rel
        if cond in ("token", "Token"):
            return "token" in rel or c.get("name") == "token"
        if cond == "modified":  # a counter, an Equipment or an Aura on it
            return "modified" in rel
        m = re.fullmatch(r"counters_GE1_(\w+)", cond)
        if m:
            return m.group(1) in rel  # Game.rel names the counters on a permanent
        if cond.startswith("named"):  # Card.namedThe Underworld Cookbook
            return cond[5:] in (c.get("face"), c.get("name"))
        m = re.fullmatch(r"totalPT_(LE|LT|GE|GT|EQ)(\d+)", cond)
        if m:  # Cut Down
            return CMP[m.group(1)]((c.get("p") or 0) + (c.get("tough") or 0), int(m.group(2)))
        if cond == "hasKeywordFlash":
            return "Flash" in c.get("kw", ())
        if cond in ("attacking", "blocking", "tapped", "untapped"):
            return cond in rel  # Game.removal_target says which are true
        if cond == "wasCastByYou":  # The Sibsig Ceremony: not the token it makes
            return "token" not in rel and c.get("name") != "token" and c.get("_was_cast", True)
        if cond == "wasCastFromHand":
            return "from_hand" in rel  # Wash Away: "that wasn't cast from its owner's hand"
        if cond == "TopGraveyardCreature":
            return True  # Shallow Grave: Game.reanimate_pick looks at the top creature card only
        if cond.startswith(("inZone", "inRealZone")) or cond in ("IsRemembered", "wasCast", "ChosenCard", "nonToken"):
            return cond != "nonToken" or "token" not in rel
        if cond in ("NotDefinedTriggeredTarget", "StrictlyOther"):
            return "self" not in rel
        if cond == "AdventureCard":
            return bool(c.get("adventure") or c.get("adventure_face"))
        if word == "Permanent":
            return bool(types & {"Instant", "Sorcery"}) == neg
        if word == "Outlaw":
            return bool(types & {"Assassin", "Mercenary", "Pirate", "Rogue", "Warlock"}) != neg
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
    if base in (
        "PlayerCountRegisteredOpponents$HasPropertyLostLifeThisTurn",
        "PlayerCountOpponents$HasPropertyLostLifeThisTurn",
    ):
        return env.get("opp_lost_life", 0)  # Kaito's 0: one opponent, who lost life this turn or didn't
    if base == "Targeted$AllTypes":
        return env.get("target_types", 3)  # Embiggen
    if base == "Sacrificed$CardManaCost":
        return env.get("sacrificed_mv", 0)
    if base == "Count$xPaid":
        return env.get("x_paid", 0)
    if base in ("Targeted$CardManaCost", "RememberedLKI$CardManaCost", "Remembered$CardManaCost"):
        return env.get("targeted_mv", 0)
    if base in ("Targeted$CardPower", "ParentTargeted$CardPower"):
        return env.get("targeted_power", 0)  # Swords to Plowshares: its controller gains that much life
    if base == "TriggerCount$Amount":
        return env.get("amount", 1)
    if base == "Remembered$Amount":
        return len(env.get("remembered", ()))
    m = re.fullmatch(r"Remembered\$Valid (.+)", base)
    if m:
        flt = Filter(m.group(1), svars)
        return sum(1 for c in env.get("remembered", ()) if flt.match(c, ("you",)))
    m = re.fullmatch(r"Count\$ThisTurnCast_(.+)", base)
    if m:
        flt = Filter(m.group(1), svars)
        return sum(1 for mine, c in env.get("cast_log", ()) if flt.match(c, ("you",) if mine else ("opp",)))
    if base == "Sacrificed$CardPower":
        return env.get("sacrificed_power", 0)
    if base == "PlayerCountPropertyYou$SacrificedThisTurn Permanent":
        return env.get("sacrificed", 0)
    if base == "PlayerCountPropertyYou$LifeLostThisTurn":
        return env.get("lost", 0)
    if base == "TriggeredCard$CastTotalManaSpent":
        return env.get("cast_spent", 0)  # Colorstorm Stallion, Molten-Core Maestro
    if base in ("TriggeredSpellAbility$CardManaCostLKI", "TriggeredCard$CardManaCost"):
        return env.get("cast_mv", 0)
    if base == "TriggeredCard$CardPower":
        return env.get("entered_power", 0)
    if base == "TriggerCount$DamageAmount":
        return env.get("damage", 0)
    if not base.startswith("Count$"):
        env["unknown"] = base
        return 1
    body = base[6:]
    m = re.fullmatch(r"Compare (\w+) (LE|LT|GE|GT|EQ|NE)(-?\w+)\.(-?\w+)\.(-?\w+)", body)
    if m:
        left = evaluate(m.group(1), svars, env, depth + 1)
        right = evaluate(m.group(3), svars, env, depth + 1)
        return evaluate(m.group(4) if CMP[m.group(2)](left, right) else m.group(5), svars, env, depth + 1)
    m = re.fullmatch(r"Valid(Graveyard|Hand|Battlefield|Exile|Library)? ([^$]+)", body)
    if m:
        zone = {"Graveyard": "gy", "Hand": "hand", "Battlefield": "board", None: "board", "Library": "lib"}.get(
            m.group(1)
        )
        if zone is None:
            env["unknown"] = body
            return 0
        flt = Filter(m.group(2), svars)
        n = sum(1 for c in env.get(zone, ()) if flt.match(c, ("you",)))
        if zone == "board":  # the battlefield is both players': Tithe, Fire Covenant's targets, Massacre
            n += sum(1 for c in env.get("opp_board", ()) if flt.match(c, ("opp",)))
        return n
    m = re.fullmatch(r"Revolt\.(\d+)\.(\d+)", body)
    if m:
        return int(m.group(1)) if env.get("revolt") else int(m.group(2))
    m = re.fullmatch(r"(Landfall|IfCastInOwnMainPhase|" + "|".join(OPTIONAL_COSTS) + r")\.(\d+)\.(\d+)", body)
    if m:  # Groundswell, Might of Old Krosa; Burst Lightning's kicker, Torch the Tower's bargain
        return int(m.group(2) if env.get(m.group(1)) else m.group(3))
    if body in ("LifeOppsLostThisTurn", "LifeYouLostThisTurn"):
        return env.get("opp_lost" if "Opps" in body else "lost", 0)
    if body == "ThisTurnEntered_Graveyard_from_Battlefield_Creature.YouCtrl":
        return env.get("died", 0)
    m = re.fullmatch(r"CardCounters\.(QUEST|REV|P1P1|M1M1)", body)  # the kinds a permanent here keeps count of
    if m:
        return env.get("counters", {}).get(m.group(1), 0)
    m = re.fullmatch(r"Valid ([^$]+)\$GreatestCardManaCost", body)
    if m:
        flt = Filter(m.group(1), svars)
        mine = [c.get("mv", 0) for c in env.get("board", ()) if flt.match(c, ("you",))]
        theirs = [c.get("mv", 0) for c in env.get("opp_board", ()) if flt.match(c, ("opp",))]
        return max(mine + theirs, default=0)  # Break Under Pressure: the greatest among *their* permanents
    m = re.fullmatch(r"(Delirium|Metalcraft|Threshold)\.(\d+)\.(\d+)", body)
    if m:
        return int(m.group(2) if ability_word(m.group(1), env) else m.group(3))
    m = re.fullmatch(r"ValidGraveyard Card\.YouOwn\$CardTypes", body)
    if m:
        return len({t for c in env.get("gy", ()) for t in c.get("types", ())})
    if body == "Domain":
        return len(set(env.get("land_types", ())) & {"Plains", "Island", "Swamp", "Mountain", "Forest"})
    if body == "Converge":
        return env.get("converge", 1)
    if body == "CastTotalManaSpent":
        return env.get("spent", 0)  # Memory Deluge
    if body == "LifeYouGainedThisTurn":
        return env.get("gained", 0)
    if body == "YourCountersEnergy":
        return env.get("energy", 0)
    if body == "CardPower":
        return env.get("power", 0)
    if body == "YourLifeTotal":
        return env.get("life", 20)
    env["unknown"] = body
    return 1


# Optional costs: the words a card's script uses for "if it was paid". Game.pay_extras pays them when it's worth it and
# notes the word on the card.
OPTIONAL_COSTS = ("Kicked", "OptionalGenericCostPaid", "PromisedGift", "Bargain", "Teamwork")


def ability_word(word, env):
    """Delirium, metalcraft and threshold: is it on for the player env describes?"""
    if word == "Delirium":
        return len({t for c in env.get("gy", ()) for t in c.get("types", ())}) >= 4
    if word == "Threshold":
        return len(env.get("gy", ())) >= 7
    return env.get("artifacts", 0) >= 3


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
    "Delve", "Evoke", "Affinity", "Equip", "Living Weapon", "For Mirrodin", "Enchant", "etbCounter", "Impending",
    "CARDNAME can be your commander.", "Devoid",
}  # fmt: skip
# Params that narrow when or what an effect hits. One the translator doesn't handle for that effect type
# makes the card partial instead of being dropped without a word.
NARROWING = ("Condition", "TargetValid", "TargetsWith", "TargetRestriction", "Unless")
HANDLED_NARROWING = {
    "Counter": {"UnlessCost", "UnlessPayer", "TargetValidTargeting"},
    "Destroy": {"ConditionDefined", "ConditionPresent", "ConditionCompare"},
    # Esper Sentinel: "draw unless that player pays X" plays as a draw; opponents rarely pay
    "Draw": {
        "ConditionDefined",
        "ConditionPresent",
        "ConditionCompare",
        "UnlessCost",
        "UnlessPayer",
        "UnlessSwitched",
        "UnlessResolveSubs",
    },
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
        self.last = []  # the atoms of the chain being read, so far
        self.reads_own_cost = False  # the engine reads this card's "costs {X} less" from its text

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
    if (
        len(steps) > 1
        and "OppCtrl" not in start
        and _api(steps[0]) == "ChangeZone"
        and _api(steps[1]) == "ChangeZone"
        and steps[0].get("Origin") == "Library" == steps[0].get("Destination")
        and steps[1].get("Destination") == "Hand"
    ):
        steps = steps[1:]  # Intuition: reveal three, one of them to hand
    atoms, ok = [], True
    for step in steps:
        t.last = atoms
        cond = step_condition(step, svars)
        got = effect_atoms(step, svars, t, ctxkind)
        if got and ctxkind == "trigger" and "AB" in step:  # "you may pay ...; if you do"
            fee = _fee(step.get("Cost", ""))
            if fee is None:
                got = None
            else:
                got = fee + got
        if got is None:
            t.unsupported.append("api:" + str(_api(step)))
            ok = False
        if cond is None:  # an "if" we can't read: leave the effect out rather than give it away
            t.unsupported.append(f"if:{_api(step)}")
            ok = False
        elif cond and got:
            got = [("if", tuple(cond), tuple(got))]
        atoms += (got or []) if cond is not None else []
    if temporary(steps):
        kept = [a for a in atoms if not (a[0] == "removal" and a[1].get("kind") == "exile")]
        if len(kept) < len(atoms):
            t.unsupported.append("temporary exile")
            ok = False
        atoms = kept
    return atoms, ok


def _fee(cost):
    """An optional cost inside a trigger -> atoms that stop the rest when it isn't paid. None if we can't pay it."""
    if not cost or cost == "0":
        return []
    m = re.fullmatch(r"Discard<(\d+)/Card(/card)?>", cost)
    if m:
        return [("may_discard", int(m.group(1)))]
    m = re.fullmatch(r"PayEnergy<(\d+)>", cost)
    if m:
        return [("may_energy", int(m.group(1)))]
    m = re.fullmatch(r"PayLife<(\d+)>", cost)
    if m:
        return [("may_life", int(m.group(1)))]
    if re.match(r"Sac<1/", cost):
        return []  # may_sac, added by translate
    mana = _forge_cost(cost)
    return [("may_mana", mana)] if mana else None


def step_condition(p, svars):
    """The condition on one step of a chain, as tuples for Game.cond_ok: [] for none, None for one we can't read.
    A condition on the spell's own target narrows the target instead (effect_atoms)."""
    if not any(k.startswith("Condition") and k != "ConditionDescription" for k in p):
        return []
    api = _api(p)
    word = p.get("Condition")
    if word in ("Kicked", "Bargain"):
        return [("paid", word)]
    if word in ("Blessing", "Escaped", "Buyback", "Surge"):
        return [("never",)]  # costs the engine doesn't pay
    if word in ("Delirium", "Metalcraft", "Threshold"):
        return [("word", word)]
    if word:
        return None
    out = []
    if p.get("ConditionCheckSVar"):
        m = re.fullmatch(r"(LE|LT|GE|GT|EQ|NE)(-?\w+)", p.get("ConditionSVarCompare", "GE1"))
        e = amount(p["ConditionCheckSVar"], svars)
        if not m or not expr_ok(e):
            return None
        out.append(("svar", e, m.group(1), amount(m.group(2), svars)))
    want = p.get("ConditionPresent") or p.get("ConditionNotPresent")
    if want:
        if api == "Sacrifice" and want == "Card.Self+escaped":
            return []
        m = re.fullmatch(r"(LE|LT|GE|GT|EQ|NE)(\d+)", p.get("ConditionCompare", "GE1"))
        if not m:
            return None
        op, n = (m.group(1), int(m.group(2))) if p.get("ConditionPresent") else ("EQ", 0)
        who = p.get("ConditionDefined", "")
        if who.startswith("Targeted") and api in ("Destroy", "ChangeZone") and p.get("ValidTgts"):
            pass  # Fatal Push, Prismatic Ending: what it can hit
        elif who == "Self" and want in ("Card.wasCastFromYourHand", "Card.wasCastFromGraveyard"):
            out.append(("from_gy", (want.endswith("Graveyard")) == CMP[op](1, n)))  # Twinned Vision, Esper Origins
        elif who.startswith(("Remembered", "Targeted", "ParentTarget", "Imprinted")):
            out.append(("handled", Filter(want, svars), op, n))
        elif who:
            return None
        elif re.fullmatch(r"Card\.Self\+counters_(LE|LT|GE|GT|EQ)\d+_\w+", want):
            m = re.fullmatch(r"Card\.Self\+counters_(LE|LT|GE|GT|EQ)(\d+)_(\w+)", want)
            out.append(("counters", m.group(3), m.group(1), int(m.group(2))))  # Earthbender Ascension
        else:
            zone = {"Graveyard": "gy", "Hand": "hand", "Battlefield": "board"}.get(
                p.get("ConditionZone", "Battlefield")
            )
            if zone is None or "Self" in want:
                return None
            out.append(("present", Filter(want, svars), zone, op, n))
    return out


TOKEN_KW = {"flying": "Flying", "vigilance": "Vigilance", "deathtouch": "Deathtouch", "lifelink": "Lifelink",
            "haste": "Haste", "trample": "Trample", "menace": "Menace", "reach": "Reach", "defender": "Defender",
            "firststrike": "First strike", "first": "First strike", "indestructible": "Indestructible",
            "hexproof": "Hexproof", "doublestrike": "Double strike"}  # fmt: skip


def _pump(p, svars, tgt, defined, kws):
    """+X/+Y and keywords until end of turn on one creature of ours: ("pump", who, x, y, keywords). x "double"
    doubles its power (Tifa Lockhart). None for a pump the engine doesn't play."""
    a, d = p.get("NumAtt", "0").lstrip("+"), p.get("NumDef", "0").lstrip("+")
    if a.startswith("-") or d.startswith("-") or p.get("Duration") or "OppCtrl" in tgt:
        return None
    words = [k.strip() for k in kws.split("&") if k.strip()]
    if any(k not in KEYWORDS_PLAYED for k in words) or (a == "0" and d == "0" and not words):
        return None
    if defined == "Equipped":
        who = "equipped"
    elif tgt.startswith("Creature"):
        who = "target"
    elif defined in ("", "Self") and not tgt:
        who = "self"
    else:
        return None
    return [("pump", who, "double" if a == "Double" else amount(a, svars), amount(d, svars), tuple(words))]


NAMED_TOKENS = {  # scripts whose name doesn't say what they are
    "boo": (1, 1, ("Trample", "Haste"), ("Boo", ("R",))),
}
MINOR_WORDS = {"firebending", "1", "crewbuff", "crewsaddlebuff", "lonely", "changeling"}  # token text of little weight
CREATURE_TYPES = set()  # every creature type in the scripts, lower case: set_types()


def creature_types(scripts):
    """Every creature type in the scripts, lower case."""
    out = set()
    for faces in (scripts or {}).values():
        for f in faces:
            words = (f.get("types") or "").split()
            if "Creature" in words:
                out.update(w.lower() for w in words[words.index("Creature") + 1 :])
    return out


def set_types(types):
    """Creature types, so a token's second type (cat_warrior) isn't read as a keyword. Given on their own to a
    worker that gets only some of the scripts."""
    CREATURE_TYPES.clear()
    CREATURE_TYPES.update(types)


def token_words(script):
    """The words of a token script name after its colours, power and toughness: (artifact?, name words)."""
    words = script.split("_")[3:]
    return (True, words[1:]) if words and words[0] == "a" else (False, words)


def token_keywords(script):
    """Keywords from a token script name, w_4_4_angel_flying -> (Flying,). None if a word isn't one we play."""
    words = token_words(script)[1][1:]
    words = [w for w in words if w in TOKEN_KW or w not in CREATURE_TYPES and w not in MINOR_WORDS]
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


LAND_WORDS = {"Land", "Plains", "Island", "Swamp", "Mountain", "Forest"}
# artifact tokens with an ability of their own: Game.trinket makes them, Game.use_trinkets cracks them
TRINKETS = {"c_a_clue": "Clue", "c_a_lander": "Lander", "c_a_map": "Map", "c_a_mutagen": "Mutagen"}


def effect_atoms(p, svars, t, ctxkind):
    """One effect step -> atoms (or None if not played). ctxkind: 'spell' or 'trigger'."""
    api = _api(p)
    for k in p:
        if k.startswith("Condition"):
            continue  # step_condition reads those
        if k.startswith(NARROWING) and k not in HANDLED_NARROWING.get(api, ()):
            t.unsupported.append(f"param:{api}.{k}")
    defined = p.get("Defined", "")
    tgt = p.get("ValidTgts", "")
    n = lambda key, d=1: amount(p.get(key, d), svars)  # noqa: E731
    if api in NOOP_API:
        return []
    if api == "Shuffle" and defined in ("", "You") or api == "TargetOnly":
        return []
    if api == "ImmediateTrigger" and p.get("Execute") in svars and not any(k.startswith("Unless") for k in p):
        got, ok = chain_atoms(svars[p["Execute"]], svars, t, ctxkind)
        return got if got and ok else None  # "when you do"
    if api == "PutCounterAll" and p.get("CounterType") == "P1P1" and "targetedBy" not in p.get("ValidCards", ""):
        spec = p.get("ValidCards", "")
        if tgt == "Player" and spec == "Creature":
            spec = "Creature.YouCtrl"  # Practiced Offense: we target ourselves
        return [("counters_all", n("CounterNum"), Filter(spec, svars))] if "YouCtrl" in spec else None
    if api == "PutCounterAll" and "targetedBy" in p.get("ValidCards", "") and p.get("CounterType") == "P1P1":
        kw = p.get("CounterType2", "").capitalize()
        return [("boost_attacker", n("CounterNum"), (kw,) if kw in {k.capitalize() for k in KEYWORDS_PLAYED} else ())]
    if api == "PutCounter" and tgt == "Creature.attacking" and p.get("CounterType") == "P1P1":
        q = params(svars.get(p.get("SubAbility", ""), ""))
        if _api(q) == "Pump" and q.get("ConditionCheckSVar"):  # Obsessive Pursuit: lifelink at three
            m = re.fullmatch(r"GE(\d+)", q.get("ConditionSVarCompare", "GE1"))
            return [("boost_attacker", n("CounterNum"), (q.get("KW", ""),), int(m.group(1)) if m else 1)]
        return [("boost_attacker", n("CounterNum"), ())]  # Inti
    if api == "Pump" and defined == "Targeted" and p.get("ConditionCheckSVar") and ctxkind == "trigger" and any(
        a[0] == "boost_attacker" for a in t.last
    ):
        return []  # the lifelink half of the line above
    if api == "PeekAndReveal" and p.get("NoReveal") == "True":
        return []  # a look the engine makes nothing of
    if api == "DelayedTrigger" and p.get("Phase") == "Upkeep" and p.get("NextTurn") == "True":
        q = params(svars.get(p.get("Execute", ""), ""))
        if _api(q) == "Draw" and q.get("Defined") == "You":
            return [("draw_later", amount(q.get("NumCards", 1), svars))]  # Mishra's Bauble
        return None
    if api == "CopySpellAbility":
        t.stack_tgt = tgt  # Narset's Reversal: the copy isn't played; its return-to-hand reads this target
        return None
    if (
        api == "ChooseCard"
        and p.get("ChooseEach")
        and defined == "Player"
        and p.get("SubAbility") in svars
        and "nonChosenCard" in svars[p["SubAbility"]]
        and "SacrificeAll" in svars[p["SubAbility"]]
    ):
        # Cataclysm: each player keeps one permanent of each listed type and sacrifices the rest
        return [("keep_one_each", tuple(x.strip() for x in p["ChooseEach"].split("&")))]
    if api == "SacrificeAll" and p.get("UnlessCost") and "Remembered" in str(p):
        t.unsupported[:] = [x for x in t.unsupported if not x.startswith("param:SacrificeAll.Unless")]
        return []  # Flash: put_in sacrifices it (the rest of its cost is never paid)
    if api == "SacrificeAll" and "nonChosenCard" in p.get("ValidCards", ""):
        return []  # the sacrifice half of keep_one_each
    if api == "UntapAll" and p.get("ValidCards", "").startswith("Land"):
        return [("untap_lands",)]
    if api == "ChooseCard" and "Opponent" in tgt and p.get("Choices", "").startswith("Creature"):
        return [("removal", dict(kind="edict", flt=Filter("Creature", svars)))]  # they pick one of theirs
    if api == "Draw":
        if p.get("UnlessCost") and p.get("UnlessSwitched") != "True":
            t.approx("draw-unless-pay played as a draw (the payment isn't offered)")  # Esper Sentinel
        if defined in ("Targeted", "TargetedPlayer") and not tgt:
            return []  # the targeted player draws: Vendilion Clique's replacement card, played by take_bottom
        if p.get("UnlessSwitched") == "True":
            m = re.fullmatch(r"Sac<1/(\w+)>", p.get("UnlessCost", ""))
            if m:
                t.unsupported[:] = [x for x in t.unsupported if not x.startswith("param:Draw.Unless")]
                return [("may_sac", Filter(m.group(1), svars)), ("draw", n("NumCards"))]  # Witherbloom Charm
            m = re.fullmatch(r"Discard<(\d+)/Card>", p.get("UnlessCost", ""))
            if not m:
                return None
            return [("may_discard", int(m.group(1))), ("draw", n("NumCards"))]  # Quintorius: "if you do", draw
        if str(p.get("NumCards", "")) in svars and "Remembered$Amount" in svars[p["NumCards"]]:
            return []  # "draw that many": played by self_discard_draw
        if defined in ("", "You", "Self") or "Player" in tgt:
            return [("draw", n("NumCards"))]
        if defined in ("TargetedController", "Opponent", "Player.Opponent"):
            return [("their_draw", n("NumCards"))]  # Ertai Resurrected
        if defined == "Player":
            return [("draw", n("NumCards")), ("their_draw", n("NumCards"))]
        return None
    if api == "Dig":
        dest = p.get("DestinationZone", "Hand")
        if dest == "Hand":
            # ChangeNum "Any": every card that passes ChangeValid (Dihada's legendaries); the rest go to the
            # bottom unless DestinationZone2 says the graveyard (Malevolent Rumble, Dihada)
            many = str(p.get("ChangeNum", "")) in ("Any", "All")
            keep = n("DigNum") if many else n("ChangeNum")
            flt = Filter(p["ChangeValid"], svars) if p.get("ChangeValid") else None
            rest = (
                "gy"
                if p.get("DestinationZone2") == "Graveyard"
                else ("top" if p.get("LibraryPosition2") == "0" else "bottom")
            )
            return [("dig", n("DigNum"), keep, flt, rest)]
        if dest == "Exile" and p.get("RememberChanged"):
            q = params(svars.get(p.get("SubAbility", ""), ""))
            if str(p.get("ChangeNum")) in ("All", "Any") or q.get("Duration") == "UntilTheEndOfYourNextTurn":
                later = q.get("Duration") == "UntilTheEndOfYourNextTurn"
                return [("impulse", n("DigNum"), later)]  # Emberheart Challenger; Tasha Yar until the end of our next turn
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
        if tgt == "Player":  # Restless Reef: whoever it helps us to mill. Witherbloom Command: us, to find the land
            back = params(svars.get(p.get("SubAbility", ""), ""))
            return [("mill_self" if back.get("Origin") == "Graveyard" else "mill_them", n("NumCards"))]
        if defined in ("", "You"):
            return [("mill_self", n("NumCards"))]
        return None
    if api == "Counter" and defined.startswith("Triggered") and not tgt:
        return None  # Lavinia: a triggered counter of the spell that set it off, not a counterspell to hold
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
        if p.get("DividedAsYouChoose") and tgt.startswith("Creature") and "Player" not in tgt:
            spec = ",".join(x for x in tgt.split(",") if x.startswith(("Creature", "Planeswalker")))
            return [("removal", dict(kind="damage", n=amt, flt=Filter(spec, svars), divided=True))]  # Pyrokinesis
        if p.get("DividedAsYouChoose"):
            t.approx("damage divided among targets played as one target")
        if defined in ("Opponent", "Player.Opponent", "TriggeredPlayer", "TriggeredActivator") or tgt in (
            "Opponent",
            "Player.Opponent",
        ):
            return [("burn", amt)]
        if tgt in ("Any", "Creature,Player,Planeswalker,Battle") or tgt.startswith("Creature") or tgt == "Any":
            players = tgt in ("Any", "Creature,Player,Planeswalker,Battle") or "Player" in tgt
            spec = ",".join(x for x in tgt.split(",") if x.startswith(("Creature", "Planeswalker"))) or "Creature"
            return [("ping", amt, Filter(spec, svars), players, "ReplaceDyingDefined" in p)]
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
    if api == "Sacrifice" and defined in ("", "Self") and p.get("SacValid", "Self") == "Self" and not tgt:
        m = re.fullmatch(r"PayEnergy<(\d+)>", p.get("UnlessCost", ""))
        if m:
            t.unsupported.remove(
                "param:Sacrifice.UnlessCost"
            ) if "param:Sacrifice.UnlessCost" in t.unsupported else None
            t.unsupported.remove(
                "param:Sacrifice.UnlessPayer"
            ) if "param:Sacrifice.UnlessPayer" in t.unsupported else None
            return [("rent_energy", int(m.group(1)))]  # Static Prison
        if p.get("ConditionNotPresent") == "Card.Self+escaped":
            return [("noop",)]  # Phlage, Uro: Game.enter sacrifices it unless it escaped
        return None
    if api == "Sacrifice" and defined == "Player" and p.get("SacValid", "Creature").startswith("Creature"):
        flt = Filter(p.get("SacValid", "Creature"), svars)  # Innocent Blood: each player sacrifices one
        return [("removal", dict(kind="edict", flt=flt)), ("self_edict", flt)]
    if api == "Sacrifice":
        theirs = defined.startswith("Opponent") or "Player" in tgt or "Opponent" in tgt
        big = re.search(r"cmcEQ(\w+)", p.get("SacValid", ""))
        if big and "GreatestCardManaCost" in svars.get(big.group(1), "") and (theirs or defined == "Player.Opponent"):
            what = re.sub(r"\.cmcEQ\w+", "", p["SacValid"])  # Break Under Pressure: the greatest mana value
            return [("removal", dict(kind="edict", top=True, flt=Filter(what, svars)))]
        if theirs or p.get("Defined") == "Player.Opponent":
            return [("removal", dict(kind="edict", flt=Filter(p.get("SacValid", "Creature"), svars)))]
        return None
    if api == "ChangeZone":
        org, dst = p.get("Origin", ""), p.get("Destination", "")
        if (
            org == "Library"
            and dst == "Battlefield"
            and p.get("AttachedTo") == "Self"
            and "Aura" in p.get("ChangeType", "")
        ):
            return [("aura_search",)]  # Light-Paws: an Aura of that mana value or less, onto it
        if org == "Stack" and not tgt and not p.get("TargetType") and defined in ("", "Parent", "Self"):
            return []  # the spell itself to exile or the library: the self_dest field
        if set(org.split(",")) == {"Stack", "Battlefield"} and dst in ("Hand", "Library") and tgt:
            # Sink into Stupor: "target spell or nonland permanent": a counter that returns it, and a bounce
            spell = "Card" if "Card.inZoneStack" in tgt else tgt  # Jeskai Revelation: any spell
            tgt = re.sub(r",?Card\.inZoneStack", "", tgt)
            t.fields.setdefault("counter_alts", []).append(dict(flt=Filter(spell, svars), remand=True))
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
        if (
            org == "Battlefield"
            and dst == "Exile"
            and "YouOwn" in tgt
            and "Remembered" in svars.get(p.get("SubAbility", ""), "")
        ):
            return [("blink", Filter(tgt.replace("+YouOwn", "").replace(".YouOwn", ""), svars))]  # Aminatou, Ephemerate
        if (
            org == "Battlefield"
            and dst == "Exile"
            and tgt == "Creature.YouCtrl"
            and "WithCountersType$ P1P1" in svars.get(p.get("SubAbility", ""), "")
        ):
            return [("blink", Filter("Creature", svars), 1)]  # Daydream: back with a +1/+1 counter
        if org == "Exile" and dst == "Battlefield" and defined == "Remembered" and "blink" in str(svars) + "blink":
            return []  # the return half of a blink
        if org == "Battlefield" and tgt and p.get("ConditionPresent") and p.get("ConditionDefined") == "Targeted":
            both = [x.strip() for x in tgt.split(",")]  # Prismatic Ending: mana value at most the colours spent
            tgt = ",".join(x + ("+" if "." in x else ".") + p["ConditionPresent"].split(".", 1)[1] for x in both)
            if "Count$Converge" in svars.values():
                t.fields["converge"] = True
        if org == "Battlefield" and dst == "Hand" and tgt and all(re.search("YouCtrl|YouOwn", x) for x in tgt.split(",")):
            return [("rebuy", Filter(tgt, svars))]  # Nurturing Pixie: one of our own, to play again
        if org == "Battlefield" and tgt:
            kind = {"Exile": "exile", "Hand": "bounce", "Graveyard": "destroy"}.get(dst)
            until = {"until": True} if p.get("Duration") == "UntilHostLeavesPlay" and kind == "exile" else {}
            return [("removal", dict(kind=kind, flt=Filter(tgt, svars), **until))] if kind else None
        if org == "Library" and dst == "Graveyard" and defined in ("", "You"):
            return [("entomb", n("ChangeNum"), Filter(p.get("ChangeType", "Card"), svars))]
        if org == "Library" and dst in ("Hand", "Library"):
            where = "hand" if dst == "Hand" else "top"
            many = n("ChangeNum")
            some = (many,) if where == "hand" and many != 1 else ()  # Brightglass Gearhulk: up to two
            return [("tutor", where, Filter(p.get("ChangeType", "Card"), svars), *some)]
        if (
            org == "Library"
            and dst == "Battlefield"
            and "Land" not in p.get("ChangeType", "Land")
            and n("ChangeNum") == 1
        ):
            # Green Sun's Zenith, Eldritch Evolution, Natural Order: one card straight onto the battlefield
            return [("tutor", "battlefield", Filter(p.get("ChangeType", "Creature"), svars))]
        if org == "Library" and dst == "Battlefield" and p.get("ChangeType", "").split(".")[0] in LAND_WORDS:
            who = p.get("DefinedPlayer", "You")  # Erode: its controller may find a basic
            if who not in ("You", "TargetedController", "TargetedOwner"):
                return None
            return [("land_search", who == "You", n("ChangeNum"), Filter(p["ChangeType"], svars), p.get("Tapped") == "True")]
        if org == "All" and dst == "Battlefield" and defined == "Remembered" and p.get("WithCountersType") == "P1P1":
            return []  # the return half of that
        if org == "Graveyard" and dst == "Battlefield" and p.get("WithTotalCMC", "").isdigit():
            return [("reanimate_total", n("ChangeNum"), int(p["WithTotalCMC"]), Filter(p.get("ChangeType", "Creature"), svars))]
        if org == "Graveyard" and dst == "Battlefield" and p.get("DefinedPlayer") == "Player":
            return [("exhume",)]
        if org == "Hand" and dst == "Library" and p.get("Chooser") == "You" and "Player" in tgt:
            return [("take_bottom",)]  # Vendilion Clique
        if (
            org == "Graveyard"
            and dst == "Battlefield"
            and p.get("UnlessCost", "").startswith("PayEnergy")
            and p.get("UnlessSwitched") == "True"
        ):
            t.unsupported[:] = [x for x in t.unsupported if not x.startswith("param:ChangeZone.Unless")]
            spec = tgt if tgt else "Creature"
            if defined.startswith("Targeted") and not tgt:
                spec = (
                    next(
                        (params(v).get("ValidTgts") for v in svars.values() if "Graveyard" in v and "ValidTgts" in v),
                        None,
                    )
                    or "Creature"
                )
            return [("reanimate_energy", Filter(spec, svars))]  # Jolted Awake
        itself = not defined.startswith(("Targeted", "ParentTarget", "Enchanted", "Remembered"))
        if org == "Graveyard" and dst == "Battlefield" and not tgt and not p.get("ChangeType") and itself:
            return None  # the card itself (Enduring Curiosity, Forsaken Miner), not any creature card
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
            nxt = params(svars.get(p.get("SubAbility", ""), ""))
            if _api(nxt) == "SacrificeAll" and nxt.get("UnlessCost"):
                return [("put_in", Filter(p["ChangeType"], svars), "sacrifice")]  # Flash: it enters, then it's gone
            if _api(nxt) == "Animate" and nxt.get("AtEOT") in ("Sacrifice", "Exile", "Hand"):
                return [("put_in", Filter(p["ChangeType"], svars), "fleeting")]  # Sneak Attack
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
        if org == "Graveyard" and dst == "Library" and "Player" in tgt:
            return [("gy_bottom",)]  # Endurance
        if "Graveyard" in org and dst == "Exile":
            return [("gy_exile",)]  # Strategic Betrayal also exiles its chosen creature: the edict did that
        if org == "Battlefield" and dst == "Hand":
            return [("bounce_all", Filter(p.get("ChangeType", "Creature"), svars))]  # Sunderflock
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
        words = [k.strip() for k in p.get("KW", "").split("&") if k.strip()]
        if "YouCtrl" in p.get("ValidCards", "") and all(k in KEYWORDS_PLAYED for k in words):
            x, y = amount(p.get("NumAtt", "0").lstrip("+"), svars), amount(d.lstrip("+"), svars)
            return [("pump_all", Filter(p["ValidCards"], svars), x, y, tuple(words))]
        return None
    if api == "Pump":
        d = p.get("NumDef", "0")
        if d.startswith("-") and tgt:
            return [("removal", dict(kind="shrink", n=amount(d[1:], svars), flt=Filter(tgt, svars)))]
        kws = p.get("KW", "")
        if p.get("KWChoice") and re.fullmatch(r"Creature|(Creature|[A-Z][a-z]+)\.YouCtrl", tgt):
            only = tgt.split(".")[0]  # Manifold Mouse: a Mouse
            who = "target" if only == "Creature" else ("of", only)
            return [("pump", who, 0, 0, (p["KWChoice"].split(",")[0],))]  # Steel Seraph, Practiced Offense
        if (
            ("YouCtrl" in tgt or defined == "Targeted")
            and ctxkind == "spell"
            and re.search(r"Hexproof|Indestructible", kws)
        ):
            pr = t.fields.setdefault("protect", {})
            pr["hexproof_one" if "Hexproof" in kws else "indestructible_one"] = True
            up = p.get("NumAtt", "0").lstrip("+")
            return [("pump", "target", amount(up, svars), amount(d.lstrip("+"), svars), ())] if up not in ("", "0") else []
        if defined == "ParentTarget" and any(a[0] == "counters_on" for a in t.last):
            return [("pump", "last", 0, 0, tuple(k.strip() for k in kws.split("&") if k.strip() in KEYWORDS_PLAYED))]
        return _pump(p, svars, tgt, defined, kws)
    if api == "BecomeMonarch" and defined in ("", "You"):
        return [("monarch",)]
    if api == "TakeInitiative" and defined in ("", "You"):
        return [("initiative",)]
    if api == "Earthbend":  # a land becomes a 0/0 haste creature with N +1/+1 counters; it comes back if it dies
        return [("earthbend", n("Num"))]
    if api == "Empower" and p.get("Type") == "Jace":
        return [("empower", n("Num"))]
    if api == "Tap" and tgt.startswith(("Creature", "Permanent")) and defined == "":
        q = params(svars.get(p.get("SubAbility", ""), ""))
        stun = _api(q) == "PutCounter" and q.get("CounterType") == "STUN"
        many = n("TargetMax") if p.get("TargetMax") else 1
        return [("tap", many, 1 if stun else 0)]
    if api == "PutCounter" and defined == "Targeted" and p.get("CounterType") == "STUN":
        return []  # the stun half of the tap before it
    if api == "Fight":
        if "TriggeredCard" in defined or defined == "Self":
            return [("fight", "self")]  # Wolverine
        if defined in ("Enchanted", "ParentTarget"):
            return [("fight", "enchanted" if defined == "Enchanted" else "best")]
        return None
    if api == "AlterAttribute" and p.get("Attributes") == "Prepared" and defined in ("", "Self"):
        return [("prepare",)]
    if api == "RemoveCounter" and defined == "Self" and p.get("CounterType") == "M1M1":
        return [("shed", n("CounterNum"))]  # Bristlebane Battler
    if api == "Explore" and defined in ("", "Self"):
        return [("explore",)]
    if api == "MultiplyCounter" and p.get("CounterType") == "P1P1" and defined in ("", "Self") and not tgt:
        return [("double_counters",)]  # Mossborn Hydra
    if api == "Token" and p.get("TokenScript") in NAMED_TOKENS and p.get("TokenOwner", "You") == "You":
        return [("token", n("TokenAmount"), *NAMED_TOKENS[p["TokenScript"]])]
    if api == "Token" and p.get("TokenScript") == "c_0_0_a_construct_total_artifacts":
        return [("construct",)] if p.get("TokenOwner", "You") == "You" else None  # Urza
    if api == "Token":
        script = p.get("TokenScript", "")
        thing = next((v for k, v in TRINKETS.items() if script.startswith(k)), None)
        if thing:
            who = p.get("TokenOwner", "You")
            if who not in ("You", "TargetedController", "TargetedOwner"):
                return None
            return [("trinket", thing, n("TokenAmount"), who == "You")]
        extra = next((w for w in ("prowess", "attack_lifegain") if script.endswith("_" + w)), "")
        if extra:
            script = script[: -len(extra) - 1]
        m = re.match(r"^[wubrgc]+_(\d+)_(\d+)_", script)
        if m:
            kws = token_keywords(script)
            if kws is None:
                return None
            pw, tg = int(m.group(1)), int(m.group(2))
            artifact, words = token_words(script)
            words = [w for i, w in enumerate(words) if not i or w in CREATURE_TYPES and w not in TOKEN_KW]
            tname = " ".join(words).replace("-", " ").title() or "Token"
            tcols = tuple(ch.upper() for ch in script.split("_")[0] if ch in "wubrg")
            look = (tname, tcols) + ((True,) if artifact else ())  # its name and colours, for the replay's art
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
            return [("token", n("TokenAmount"), pw, tg, kws, look, *((extra,) if extra else ()))]
        if script == "c_a_treasure_sac" and p.get("TokenOwner", "You") == "You":
            return [("treasure", n("TokenAmount"), p.get("TokenTapped") == "True")]
        if script == "c_a_food_sac" and p.get("TokenOwner", "You") == "You":
            return [("food", n("TokenAmount"))]
        return None
    if api == "Investigate" and defined in ("", "You"):
        return [("trinket", "Clue", n("Num"), True)]
    if api == "GainLife":
        if defined in ("", "You"):
            return [("gain", n("LifeAmount"))]
        if defined in ("TargetedController", "TargetedOwner", "Opponent", "Player.Opponent"):
            return [("their_gain", n("LifeAmount"))]  # Oust: the creature's controller gains 3
        return None
    if api == "LoseLife":
        if defined in ("", "You") and "Opponent" not in tgt and "Player" not in tgt:
            return [("lose", n("LifeAmount"))]
        if "Opponent" in defined or "Player" in tgt or "Opponent" in tgt or defined in ("Targeted", "TargetedController"):
            return [("burn", n("LifeAmount"), "lose")]  # Archon of Cruelty: "the targeted opponent loses 3 life"
        return None
    if api == "Discard":
        mode = p.get("Mode", "TgtChoose")
        if defined == "Player":  # each player discards: Liliana of the Veil's +1
            return [("their_discard", n("NumCards")), ("loot_discard", n("NumCards"))]
        if defined in ("", "You") and "Player" not in tgt and "Opponent" not in tgt:
            if mode == "Hand":
                return [("loot_discard", 99)]
            if mode == "Random":
                return [("random_discard", n("NumCards"))]  # Gamble
            if p.get("UnlessType"):  # Steamcore Scholar: discard two, or one that passes the filter
                t.unsupported[:] = [x for x in t.unsupported if x != "param:Discard.UnlessType"]
                return [("discard_unless", n("NumCards"), Filter(p["UnlessType"], svars))]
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
        if p.get("CounterType") in ("QUEST", "REV", "LOYALTY") and defined in ("", "Self") and not tgt:
            return [("mark", p["CounterType"], n("CounterNum"))]  # Anthropological Mission, Chainsaw, Ral
        if p.get("CounterType") == "P1P1" and defined.startswith("TriggeredCard"):
            only = Filter("Creature." + defined.split(".", 1)[1], svars) if "." in defined else None
            return [("counters_entered", n("CounterNum"), only)]  # Aunt May: if it's a Spider
        if p.get("CounterType") == "M1M1" and tgt.startswith("Creature") and p.get("IsCurse"):
            return [("shrink_one", n("CounterNum"))]  # Yawgmoth: a -1/-1 counter on up to one creature
        if p.get("CounterType") == "ENERGY" and defined in ("", "You"):
            return [("energy", n("CounterNum"))]
        return None
    if (
        api == "Animate"
        and defined == "Remembered"
        and "Haste" in p.get("Keywords", "")
        and p.get("AtEOT") in ("Exile", "Sacrifice")
    ):
        return [("fleeting", p["AtEOT"])]  # Goryo's Vengeance: haste, and gone at the next end step
    if api == "Animate":
        pw, tg = p.get("Power", ""), p.get("Toughness", "")
        if p.get("RemoveAllAbilities") == "True" and pw.isdigit() and tg.isdigit() and "Creature" in tgt:
            return [("vanilla", int(pw), int(tg), Filter(tgt, svars))]  # Oko's +1: their best creature becomes a 3/3
        if ctxkind == "spell" and "YouCtrl" in tgt and pw.isdigit() and tg.isdigit() and not p.get("Duration"):
            return [("pump", "base", int(pw), int(tg), ())]  # Scale Up: base 6/4 until end of turn
        return None
    if api == "Effect":
        for tg in p.get("Triggers", "").split(","):
            q = params(svars.get(tg.strip(), ""))
            if q.get("CombatDamage") == "True" and "BecomeMonarch" in svars.get(q.get("Execute", ""), ""):
                return [("monarch_on_hit",)]  # Forth Eorlingas!
        stx = p.get("StaticAbilities", "")
        for s_name in stx.split(","):
            sp = params(svars.get(s_name.strip(), ""))
            if sp.get("Mode") == "CantPreventDamage":
                return []  # Impractical Joke: nothing here prevents it
            if (
                sp.get("Mode") == "CantBeCast"
                and sp.get("ValidCard", "Card") == "Card"
                and (sp.get("Caster") == "Opponent" or sp.get("Caster") == "Player.IsRemembered" and "Player" in tgt)
            ):
                return [("silence",)]  # Silence; Orim's Chant names its target
            if (
                sp.get("MayPlay") == "True"
                and sp.get("AffectedZone") == "Exile"
                and "IsRemembered" in sp.get("Affected", "")
            ):
                if sp.get("MayPlayPlayer") == "CardOwner":  # Soul Partition: the owner, not us, may cast it back
                    t.approx("the exiled card's owner may cast it from exile")
                return []  # "you may play the exiled card this turn": the dig before it keeps that card playable
        return None
    if api == "Repeat" and p.get("RepeatSubAbility") in svars:
        atoms, ok = chain_atoms(svars[p["RepeatSubAbility"]], svars, t, ctxkind)
        if p.get("RepeatCheckSVar") or p.get("RepeatCount"):
            t.approx("a repeated effect played once")  # Grist's insect and mill
        return atoms if atoms else None
    if api == "Charm" and ctxkind == "trigger":
        modes, bad = [], False
        for ch in [c.strip() for c in p.get("Choices", "").split(",") if c.strip()]:
            got, ok = chain_atoms(svars.get(ch, ""), svars, t, ctxkind)
            modes.append(tuple(got))
            bad = bad or not ok
        n_ = p.get("CharmNum", "1")
        return [("charm", tuple(modes), int(n_) if n_.isdigit() else 1)] if any(modes) else None
    if api == "Charm":
        return None  # handled by translate()
    if api == "CopyPermanent" and defined == "Self" and not p.get("AtEOT") and "AB" not in p:
        return [("copy_self",)]  # Colorstorm Stallion
    if api == "CopyPermanent" and "YouCtrl" in tgt and tgt.startswith("Creature"):
        later = " ".join(svars.values())
        tgt = tgt.split(",")[0]  # Three Steps Ahead: an artifact or a creature
        rent = "PayEnergy<" in later and "SacrificeAll" in later
        if not rent and "AtEOT" in p:
            return None
        t.rules["copies"] = True
        return [
            (
                "copy_token",
                Filter(tgt.replace("+Other", "").replace("!token+", ""), svars),
                p.get("TokenAttacking") == "True",
                "energy" if rent else None,
            )
        ]
    if api == "DigUntil" and p.get("Valid", "").startswith("Creature") and p.get("FoundDestination") == "Battlefield":
        return [("dig_until", Filter(p["Valid"], svars), "Attacking" in str(p))]
    return None


def translate(face, card):
    """Forge face -> Translation. card is the engine card (types, kw) being built."""
    t = Translation()
    t.reads_own_cost = bool(card.get("reduce"))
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
            elif kind == "P1P1" and amt in svars and cond.startswith("no Condition") and expr_ok(amount(amt, svars)):
                t.rules["etb_counters_by"] = amount(amt, svars)  # Callous Sell-Sword
                ok = True
            elif kind == "Hexproof" and amt == "1":
                t.rules["etb_shield"] = "Hexproof"  # Leatherhead
                ok = True
            elif kind == "P1P1" and svars.get(amt) == "Count$xPaid" and not cond:
                t.fields["x_creature"] = face["cost"].split().count("X") or 1  # Walking Ballista
                ok = True
        elif name == "ETBReplacement" and kw.split(":")[-1] in svars and "NameCard" in svars[kw.split(":")[-1]]:
            ok = True  # names a card as it enters: the engine names the opponent's commander
        elif name == "AlternateAdditionalCost":
            # "discard a card or pay 3 life" (Bitter Triumph): the caster pays whichever option it can afford
            opts = []
            for part in kw.split(":")[1:]:
                m = re.fullmatch(r"PayLife<(\d+)>|Discard<(\d+)/Card>", part.strip())
                if m:
                    opts.append(("life", int(m.group(1))) if m.group(1) else ("discard", int(m.group(2))))
            m = re.fullmatch(r"AlternateAdditionalCost:Behold<1/(\w+)>:(\d+)", kw)
            if m:
                t.fields["behold_or"] = (m.group(1), int(m.group(2)))  # Countersculpt
            if opts:
                t.fields["extra_cost"] = opts
            ok = bool(opts or m)
        else:
            ok = ok or _keyword(kw, name, t, card, svars)
        t.block("kw:" + name, ok)

    for a in face["A"]:
        p = params(a)
        api = _api(p)
        if "SP" in p and api == "Charm":
            t.block("api:Charm", _charm(p, svars, t))
            continue
        if "SP" in p and api == "Mana":
            cols = mana_colours(p)
            if cols:
                t.fields["ritual"] = tuple(cols)  # Dark Ritual: Game.burst casts it for a spell it reaches
            t.block("api:Mana", bool(cols) and p.get("Amount", "1").isdigit())
            continue
        if "SP" in p:
            if "Count$xPaid" in svars.values():
                t.fields["x_spell"] = True  # Green Sun's Zenith: the mana left goes into X
            for sv in svars.values():  # where the spell itself goes: "Shuffle Green Sun's Zenith into its
                q = params(sv)  # owner's library", "Exile Eldritch Evolution"
                if (
                    _api(q) == "ChangeZone"
                    and q.get("Origin") == "Stack"
                    and not q.get("TargetType")
                    and not q.get("ValidTgts")
                    and q.get("Defined", "Parent") in ("Parent", "Self")
                ):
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
        if (
            api == "Mana"
            and "AB" in p
            and "Land" not in face["types"]
            and not (p.get("PlayerTurn") == "True" and svars.get(p.get("Amount", ""), "").strip() == "Count$CardPower")
        ):
            t.block("api:Mana", _mana(p, svars, t))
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
        if api == "ChooseColor" and p.get("Cost") == "WP T" and "Hexproof:ChosenColor" in str(svars):
            t.rules["protector"] = dict(cost="tap", other=True, life=2)  # Skrelv
            t.block("ab:ChooseColor", True)
            continue
        if api == "Protection" and p.get("Gains") == "Choice":
            cost = p.get("Cost", "")
            other = "Other" in p.get("ValidTgts", "")
            t.rules["protector"] = dict(cost="tap" if cost.startswith("T") else "sac", other=other)
            t.block("api:Protection", cost.strip() == "T" or cost.startswith("Sac"))
            continue
        cost = ability_cost(p.get("Cost", ""))
        zone = p.get("ActivationZone", "Battlefield")
        if api == "Untap" and p.get("Cost") == "T" and p.get("ValidTgts") == "Forest":
            t.special["ramp"] = "G"  # Arbor Elf
            t.rules["needs_forest"] = True
            t.block("ab:Untap", True)
            continue
        if api == "Untap" and p.get("Cost") == "AddCounter<1/M1M1>" and p.get("Defined", "Self") == "Self":
            t.rules["untap_shrink"] = True  # Devoted Druid
            t.block("ab:Untap", True)
            continue
        if api == "ChangeZone" and p.get("Cost") == "SubCounter<1/FADE>" and p.get("ValidTgts") in ("Land", "Opponent"):
            t.rules["parallax_" + ("land" if p["ValidTgts"] == "Land" else "hand")] = True  # Parallax Tide and Nexus
            t.block("ab:ChangeZone", True)
            continue
        if (
            api == "ChangeZone"
            and p.get("Cost") == "SubCounter<1/FADE>"
            and p.get("Origin") == "Battlefield"
            and p.get("Destination") == "Exile"
            and p.get("ValidTgts", "").startswith("Creature")
        ):
            t.rules["parallax"] = Filter(p["ValidTgts"], svars)
            t.block("ab:ChangeZone", True)
            continue
        if (
            api == "Effect"
            and p.get("Cost") == "T"
            and "Artifact.YouOwn" in p.get("ValidTgts", "")
            and p.get("TgtZone", "Graveyard") == "Graveyard"
        ):
            t.rules["gy_cast"] = Filter("Artifact", svars)  # Emry: cast it from the graveyard this turn
            t.block("ab:Effect", True)
            continue
        if cost is None or zone != "Battlefield" or "Land" in face["types"]:
            t.block("ab:" + str(api), False)  # a cost the engine can't pay, or an ability from hand or graveyard
            continue
        atoms, ok = chain_atoms(a, svars, t, "ability")
        if atoms:
            if p.get("Boast") == "True":
                cost["boast"] = True
            if p.get("ActivationLimit"):
                cost["limit"] = int(p["ActivationLimit"]) if p["ActivationLimit"].isdigit() else 1
            if p.get("CheckSVar") or p.get("IsPresent"):  # Hired Claw: only if an opponent lost life this turn
                need = conditions(p, svars)
                if need is None:
                    t.block("ab:" + str(api) + "(if)", False)
                    continue
                cost["needs"] = tuple(need)
            t.rules.setdefault("activated", []).append(dict(cost, atoms=atoms))
        t.block("ab:" + str(api), bool(atoms) and ok)

    for tr in face["T"]:
        p = params(tr)
        if (
            p.get("Mode") == "ChangesZoneAll"
            and p.get("Destination") == "Graveyard"
            and "counters_GE1_M1M1" in p.get("IsPresent", "")
            and "Permanent.YouOwn" in p.get("ValidCards", "")
        ):
            t.rules["gy_shed"] = True  # Moonshadow: a permanent card to our graveyard removes a -1/-1 counter
            t.block("trig:ChangesZoneAll", True)
            continue
        if (
            p.get("Mode") == "ChangesZoneAll"
            and p.get("Origin") == "Graveyard"
            and p.get("Execute") in svars
            and p.get("ValidCards", "") in ("Card.YouOwn", "Card.YouCtrl")
        ):  # Quintorius: cards left our graveyard
            atoms, ok = chain_atoms(svars[p["Execute"]], svars, t, "trigger")
            if atoms:
                t.rules["left_gy"] = atoms
            t.block("trig:ChangesZoneAll", bool(atoms) and ok)
            continue
        if (
            p.get("Mode") == "Phase"
            and p.get("Phase") == "Upkeep"
            and p.get("ValidPlayer") == "Player"
            and "fading" in t.rules
            and "ChooseCard" in svars.get(p.get("Execute", ""), "")
        ):
            t.rules["tangle"] = True  # Tangle Wire: Mechanics.wires
            t.block("trig:Phase", True)
            continue
        if p.get("Mode") == "TapsForMana" and card.get("ramp"):
            t.block("trig:TapsForMana", True)  # Wild Growth: the extra mana is the card's ramp
            continue
        if p.get("Mode") == "TapsForMana" and p.get("ValidCard") == "Creature":
            t.rules["dork_bonus"] = "G"  # Badgermole Cub: creatures tapped for mana make one more
            t.block("trig:TapsForMana", True)
            continue
        if (
            p.get("Mode") == "ChangesZone"
            and p.get("Origin") == "Battlefield"
            and p.get("ValidCard") == "Card.Self"
            and re.search(r"ExiledWith|Defined\$ Imprinted", svars.get(p.get("Execute", ""), ""))
        ):
            t.block(
                "trig:ChangesZone", any(k.startswith("parallax") for k in t.rules)
            )  # leaves: what it exiled comes back (Game.release)
            continue
        when = _trigger_when(p)
        exe = p.get("Execute")
        cond = conditions(p, svars)
        if cond is None:  # an "if" this can't read: better not to play it than to play it unconditionally
            t.block("trig:" + p.get("Mode", "?") + "(if)", False)
            continue
        if when is None or not exe or exe not in svars:
            t.block("trig:" + p.get("Mode", "?"), False)
            continue
        atoms, ok = chain_atoms(svars[exe], svars, t, "trigger")
        m = re.search(r"Sac<1/([^/>]+)", params(svars[exe]).get("Cost", ""))
        if atoms and m and m.group(1) != "CARDNAME":
            what = Filter(m.group(1).replace(";", ","), svars)
            atoms = [("may_sac", what)] + atoms  # Sephiroth: "you may sacrifice ... if you do"
        t.block("trig:" + p.get("Mode", "?"), bool(atoms) or ok)
        if atoms and cond:
            atoms = [("if", tuple(cond), tuple(atoms))]
        if atoms and p.get("ActivationLimit") == "1":
            atoms = [("once", tuple(atoms))]  # "triggers only once each turn"
        if atoms and when == "creature_in":
            atoms = [("entered", Filter(p["ValidCard"], svars), tuple(atoms))]  # Guide of Souls
        if atoms and when == "self_or_in":
            rest = ",".join(x for x in p["ValidCard"].split(",") if x != "Card.Self")
            t.rules.setdefault("etb", []).extend(atoms)
            atoms, when = [("entered", Filter(rest, svars), tuple(atoms))], "creature_in"
        if atoms and when in ("sacrificed", "opp_cast"):
            atoms = [("of", Filter(p["ValidCard"], svars), tuple(atoms))]
        if atoms and when == "attack_with":
            atoms = [("of", Filter(p["ValidAttackers"], svars), tuple(atoms))]
        if atoms and when == "cast_of":
            atoms = [("cast_of", Filter(p["ValidCard"], svars), tuple(atoms))]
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
        dict(kind="damage", n=x[1], flt=x[2], exile=len(x) > 4 and x[4]) for x in sp if x[0] == "ping"
    ]
    if rem and is_spell and not t.rules.get("modes"):
        t.fields["removal"] = rem[0]
    sweeps = [x for x in sp if x[0] in ("sweep", "sweep_dmg")]
    if sweeps and is_spell:
        t.fields["sweep"] = sweeps[0]
    return t


def mana_colours(p):
    """What one activation makes: a colour string for each mana, any one of its letters. () if we can't read it."""
    prod = p.get("Produced", "")
    if "Any" in prod or "ColorIdentity" in prod or "Chosen" in prod:
        one = ["WUBRG"]
    elif prod.startswith("Combo"):
        one = ["".join(ch for ch in prod[5:] if ch in "WUBRGC")]
    elif prod.startswith("Special"):
        return []
    else:
        one = [ch for ch in prod.split() if ch in ("W", "U", "B", "R", "G", "C")]
    n = p.get("Amount", "1")
    return [x for x in one if x] * (int(n) if n.isdigit() else 1)


def _mana(p, svars, t):
    """A permanent's or a card's mana ability -> SPECIAL ramp (and ramp_n, ramp_by), or a one-shot field."""
    cost, cols = p.get("Cost", ""), mana_colours(p)
    if p.get("Planeswalker") == "True":
        m = re.search(r"AddCounter<(\d+)/LOYALTY>", cost)
        if not m or not cols:
            return False
        t.rules.setdefault("loyalty", []).append(dict(delta=int(m.group(1)), atoms=[("mana", tuple(cols))], ult=False))
        return True
    if not cols and p.get("Produced", "").startswith("Special EachColorAmong"):
        t.special["ramp"], t.special["ramp_by"] = "WUBRG", "colours"  # Bloom Tender
        return True
    if not cols:
        return False
    if p.get("Each") in svars or p.get("Amount") in svars:
        e = amount(p.get("Each") or p.get("Amount"), svars)
        if not expr_ok(e) or cost != "T":
            return False
        t.special["ramp"], t.special["ramp_by"] = cols[0], e  # Brigid's other face, Priest of Titania
        return True
    if "ExileFromHand<1/CARDNAME>" in cost:
        t.fields["hand_mana"] = tuple(cols)  # Simian Spirit Guide
        return True
    if "Sac<1/CARDNAME>" in cost:
        if cost.replace("Sac<1/CARDNAME>", "").strip() == "1 T" and "Draw" in str(svars):
            t.rules.setdefault("activated", []).append(
                dict(mana="", tap=False, sac_self=True, life=0, discard=0, atoms=[("draw", 1)])
            )
            return True  # Chromatic Star: {1} in, one mana and a card out
        if cost.replace("Sac<1/CARDNAME>", "").strip() not in ("", "T"):
            return False
        t.fields["one_shot"] = tuple(cols)  # Lotus Petal, Tinder Wall
        return True
    if cost.strip() == "T tapXType<1/Permanent>":  # Gene Pollinator: something else untapped, too (Player.dorks)
        t.special["ramp"], t.rules["needs_other"] = cols[0], True
        return True
    if cost.strip() == "tapXType<1/Artifact>":
        t.special["ramp_by"], t.special["ramp"] = "artifacts", cols[0]  # Urza
        return True
    if "tapXType<1/Creature" in cost:
        t.special["ramp"], t.rules["needs_creature"] = cols[0], True  # Springleaf Drum
        return True
    if cost.strip() not in ("T", "AddCounter<1/M0M1>"):
        m = re.fullmatch(r"(\d) T", cost.strip())
        if m and len(cols) > int(m.group(1)):  # a Signet: one mana in, two out
            t.special["ramp"], t.special["ramp_n"] = "".join(cols), len(cols) - int(m.group(1))
            return True
        return False
    if p.get("IsPresent"):
        big = conditions(p, svars)
        if big:
            t.special["ramp_big"] = (big, len(cols))  # Fanatic of Rhonas: four mana with a big creature
        return bool(big)
    if p.get("RestrictValid") == "Spell.Legendary":
        t.special["ramp"] = "CL"  # Delighted Halfling: colourless, or any colour for a legendary spell
        return True
    if p.get("RestrictValid") in ("Spell.Instant,Spell.Sorcery", "Instant,Sorcery") and t.special.get("ramp"):
        t.special["ramp_is"] = cols[0]  # Tablet of Discovery: one mana, or two for an instant or sorcery
        return len(cols) == 2
    if p.get("RestrictValid"):
        t.approx("restricted mana played as unrestricted")
    old = t.special.get("ramp", "") if len(cols) == 1 else ""
    t.special["ramp"] = "".join(sorted(set(old + cols[0])))
    if len(cols) > 1:
        t.special["ramp_n"] = len(cols)
    return True


def _keyword(kw, name, t, card, svars):
    """Keywords with rules of their own. True if this one is played."""
    parts = kw.split(":")
    if name == "Mobilize" and parts[1].isdigit():
        t.rules.setdefault("attack", []).append(("token_attacking", int(parts[1]), 1, 1, (), ("Warrior", ("R",))))
        return True
    if name == "Fading" and parts[1].isdigit():
        t.rules["fading"] = int(parts[1])
        return True
    if name in ("TypeCycling", "Landcycling") or name == "Cycling":
        cost = parts[-1]
        kinds = parts[1].split(",") if name == "TypeCycling" else []
        m = re.fullmatch(r"PayLife<(\d+)>", cost)
        mana = _forge_cost(cost)
        if not m and not mana:
            return False
        pay = _split_cost(mana)
        if name == "Cycling":
            t.fields["cycling"] = (int(m.group(1)) if m else 0, pay)
            return True
        kinds = tuple(k for k in kinds if k in ("Plains", "Island", "Swamp", "Mountain", "Forest"))
        if not kinds and "Basic" not in kw and "Land" not in kw:
            return False  # wizardcycling and the like
        t.fields["landcycle"] = (pay, kinds)
        return True
    if name == "Escape":
        m = re.fullmatch(r"(.+?) ExileFromGrave<(\d+)/Card\.Other/other>", parts[1])
        mana = _forge_cost(m.group(1)) if m else ""
        if not mana:
            return False
        t.fields["escape"] = (_split_cost(mana), int(m.group(2)))
        return True
    if name in ("Flashback", "Harmonize"):
        cost = parts[1] if len(parts) > 1 else ""
        life = re.search(r"PayLife<(\d+)>", cost)
        if "Discard<1/Card>" in cost:
            t.fields["flashback_discard"] = 1  # Twinned Vision
            cost = cost.replace("Discard<1/Card>", "")
        mana = _forge_cost(re.sub(r"PayLife<\d+>", "", cost))
        if not mana and not life:
            return False
        t.fields["flashback_cost"] = (*_split_cost(mana), int(life.group(1)) if life else 0)
        if name == "Harmonize":
            t.fields["harmonize"] = True
        return True
    if name == "Suspend" and len(parts) > 2 and parts[1].isdigit():
        mana = _forge_cost(parts[2]) or ("{0}" if parts[2] == "0" else "")
        if not mana:
            return False
        t.fields["suspend"] = (int(parts[1]), _split_cost(mana))
        return True
    if name == "Ward" and len(parts) > 1:
        if parts[1].isdigit():
            t.fields["ward_mana"] = int(parts[1])
            return True
        return parts[1].startswith("PayLife")  # the tagger's ward_life
    if name == "Madness":
        mana = _forge_cost(parts[1])
        if mana:
            t.fields["madness"] = _split_cost(mana)
        return bool(mana)
    if name == "Prototype" and len(parts) == 4 and _forge_cost(parts[1]):
        t.fields["prototype"] = (_split_cost(_forge_cost(parts[1])), int(parts[2]), int(parts[3]))
        return True
    if name == "Warp" and _forge_cost(parts[1]):
        t.fields["warp"] = _split_cost(_forge_cost(parts[1]))
        return True
    if name == "Kicker" and len(parts) == 2 and _forge_cost(parts[1]):
        t.fields["kicker"] = _split_cost(_forge_cost(parts[1]))
        return True
    if name == "Offspring" and _forge_cost(parts[1]):
        t.fields["offspring"] = _split_cost(_forge_cost(parts[1]))
        return True
    if name == "Bargain":
        t.fields["bargain"] = True
        return True
    if name == "Teamwork" and parts[1].isdigit():
        t.fields["teamwork"] = int(parts[1])
        return True
    if name == "Gift" and "1_1_fish" in svars.get("GiftAbility", ""):
        t.fields["gift"] = (1, 1, (), "Fish", ("U",))
        return True
    if name == "Plot" and _forge_cost(parts[1]):
        t.fields["plot"] = _split_cost(_forge_cost(parts[1]))
        return True
    if name == "Spree":
        t.fields["spree"] = True
        return True
    if name == "Crew" and parts[1].isdigit():
        t.rules["crew"] = int(parts[1])
        return True
    if name == "Chapter" and len(parts) > 2:
        chapters, ok = [], True
        for x in parts[2].split(","):
            atoms, fine = chain_atoms(svars.get(x.strip(), ""), svars, t, "chapter") if x.strip() in svars else ([], False)
            chapters.append(tuple(atoms))
            ok = ok and fine
        t.rules["chapters"] = chapters
        return ok
    if name == "MayEffectFromOpeningHand" and "Destination$ Battlefield" in svars.get(parts[-1], ""):
        t.fields["leyline"] = True
        return True
    if name == "Increment":
        t.rules["increment"] = True  # Game.on_cast
        return True
    if name == "ETBReplacement" and "Prepared" in svars.get(parts[-1], ""):
        t.fields["prepares"] = True
        return True
    if name == "ETBReplacement" and "ETB$ True" in svars.get(parts[-1], "") and "ConditionPlayerTurn$ False" in svars[parts[-1]]:
        t.fields["tapped_off_turn"] = True  # Eddymurk Crab
        return True
    if name == "Umbra armor":
        t.rules["umbra"] = True
        return True
    if name == "Modular" and parts[1].isdigit():
        t.rules["etb_counters"] = (int(parts[1]), int(parts[1]), "P1P1", int(parts[1]))
        t.approx("modular's counters don't move when it dies")
        return True
    if name in ("Improvise", "Convoke"):
        return True  # engine.cost_of
    if name == "ETBReplacement" and "ChooseColor" in svars.get(parts[-1], ""):
        return True  # the colour matters only to abilities listed on their own
    if name == "Prowess":
        t.rules.setdefault("cast", []).append(("pump", "self", 1, 1, ()))
        return True
    return False


def _split_cost(mana):
    """'{1}{R}' -> (1, ['R'])"""
    g, pips = 0, []
    for x in re.findall(r"\{([^}]+)\}", mana):
        if x.isdigit():
            g += int(x)
        else:
            pips.append(x)
    return g, pips


def ability_cost(cost):
    """An activated ability's cost -> dict(mana, tap, sac_self, life, discard), or None when part of it isn't
    one the engine pays (tapping other permanents, exiling cards, X). sac (a Filter), p1p1 and energy only when
    the cost has them."""
    out = dict(mana="", tap=False, sac_self=False, life=0, discard=0)
    for part in re.findall(r"[^\s<]+<[^>]*>|\S+", cost):
        if re.fullmatch(r"\d+|[WUBRGC]", part):
            out["mana"] += "{" + part + "}"
        elif re.fullmatch(r"[WUBRG]P", part):
            out["mana"] += "{" + part[0] + "/P}"
        elif re.fullmatch(r"Sac<1/(Creature|Artifact)(\.Other)?([;,](Creature|Artifact)(\.Other)?)*(/[^>]*)?>", part):
            out["sac"] = Filter(part[6:-1].split("/")[0].replace(";", ","))
        elif re.fullmatch(r"Sac<\d/Food>", part):
            out["food"] = int(part[4])
        elif part in ("Discard<1/Creature>", "Discard<1/Artifact>"):
            out["discard"], out["discard_type"] = 1, part[10:-1]
        elif part == "SubCounter<1/P1P1>":
            out["p1p1"] = 1
        elif re.fullmatch(r"PayEnergy<\d+>", part):
            out["energy"] = int(part[10:-1])
        elif part == "T":
            out["tap"] = True
        elif re.fullmatch(r"Sac<1/CARDNAME(/[^>]*)?>", part):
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
    t.block("pw:" + str(api), bool(atoms) and ok)


def _forge_cost(cost):
    """'1 R' -> '{1}{R}'; '' when it isn't plain mana."""
    parts = cost.strip().split()
    if not parts or not all(re.fullmatch(r"\d+|[WUBRGC]|[WUBRG]{2}", x) for x in parts):
        return ""
    return "".join("{" + (x if len(x) == 1 or x.isdigit() else "/".join(x)) + "}" for x in parts)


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
    prices = [params(svars.get(ch, "")).get("ModeCost") for ch in choices]
    if any(prices):  # spree
        t.rules["mode_cost"] = [_split_cost(_forge_cost(x or "") or "") for x in prices]
    t.rules["modes"] = modes
    t.rules["choose"] = int(n) if n.isdigit() else 1
    t.rules["repeat"] = p.get("CanRepeatModes") == "True"
    return any(modes)


def _trigger_when(p):
    mode, vc = p.get("Mode"), p.get("ValidCard", "")
    if mode == "ChangesZone":
        if p.get("Destination") == "Battlefield" and vc == "Land.YouCtrl":
            return "landfall"
        if p.get("Destination") == "Battlefield" and vc == "Aura.YouCtrl+wasCastByYou":
            return "aura_cast"  # Light-Paws, Emperor's Voice
        if p.get("Destination") == "Battlefield" and vc in ("Card.Self", "Creature.Self", "Permanent.Self"):
            return "etb"
        if p.get("Destination") == "Battlefield" and vc == "Card.Self+wasCastByYou":
            return "etb"  # with a condition of its own: conditions()
        if p.get("Destination") == "Battlefield" and vc.startswith("Card.Self,") and "YouCtrl" in vc:
            return "self_or_in"  # Haliya: it, or another creature or artifact of ours
        kinds = vc.split(",")
        if (
            p.get("Destination") == "Battlefield"
            and p.get("Origin", "Any") == "Any"
            and all(".Other+YouCtrl" in x and x[:1].isupper() and not x.startswith(("Land", "Card")) for x in kinds)
        ):
            return "creature_in"  # Kíli: another Dwarf or Equipment
        if (
            p.get("Destination") == "Battlefield"
            and vc.startswith("Creature")
            and "YouCtrl" in vc
            and p.get("Origin") != "Graveyard"
        ):
            return "creature_in"
        if p.get("Origin") == "Battlefield" and p.get("Destination") == "Graveyard":
            if vc in ("Card.Self", "Creature.Self", "Card.Self+Creature", "Card.Self+!token"):
                return "dies"
            if vc in ("Card.EquippedBy", "Creature.EquippedBy"):
                return "equip_dies"
        return None
    if mode == "Attacks" and vc in ("Card.Self", "Creature.Self"):
        return "attack"
    if mode == "AttackersDeclared" and p.get("AttackingPlayer", "You") == "You" and p.get("ValidAttackers"):
        return "attack_with" if "YouCtrl" in p["ValidAttackers"] and "ValidAttackersAmount" not in p else None
    if mode == "Sacrificed" and p.get("ValidPlayer") == "You":
        return "sacrificed"
    if mode == "LifeGained" and p.get("ValidPlayer") == "You":
        return "life_gain"
    if mode == "CommitCrime" and p.get("ValidPlayer") == "You":
        return "crime"
    if mode == "Drawn" and vc in ("Card.OppOwn", "Card.OppCtrl") and not p.get("Number"):
        return "opp_drew"
    if mode == "Drawn" and vc in ("Card.YouCtrl", "Card.YouOwn") and p.get("Number") == "2":
        return "second_draw"
    if mode == "ChangesZoneAll" and p.get("Origin") == "Battlefield" and p.get("Destination") == "Graveyard":
        return "any_dies" if p.get("ValidCards") == "Creature" else None
    if mode == "BecomesTarget":
        if p.get("ValidTarget") == "Card.Self" and p.get("ValidSource") == "SpellAbility.YouCtrl" and p.get("Valiant"):
            return "valiant"
        if p.get("ValidTarget", "").startswith("Creature.YouCtrl") and p.get("ValidSource") == "SpellAbility.OppCtrl":
            return "aimed_at"
        return None
    if mode == "DamageAll" and p.get("ValidTarget") == "Opponent" and p.get("CombatDamage") == "False":
        return "burned"
    if (
        mode == "AttackersDeclared"
        and p.get("AttackingPlayer") == "You"
        and not p.get("ValidAttackers")
        and p.get("TriggerZones") == "Battlefield"
    ):
        return "attack_any"
    if mode == "DiscardedAll" and p.get("ValidPlayer") == "You" and vc in ("", "Card"):
        return "discarded_all"
    if mode == "Discarded" and vc in ("Card.YouOwn", "Card.YouCtrl"):
        return "discarded"
    if mode == "DamageDone" and p.get("ValidSource") in ("Creature.EquippedBy", "Card.EquippedBy"):
        if p.get("CombatDamage") == "True" and p.get("ValidTarget", "").startswith(("Player", "Opponent")):
            return "equip_hit"  # the Swords
        return None
    if mode == "DamageDone" and p.get("ValidSource") == "Creature.YouCtrl":
        if p.get("CombatDamage") == "True" and p.get("ValidTarget", "").startswith(("Player", "Opponent")):
            return "any_hit"  # Enduring Curiosity
        return None
    if mode == "DamageDone" and p.get("ValidSource") in ("Card.Self", "Creature.Self"):
        if p.get("CombatDamage") == "True" and p.get("ValidTarget", "").startswith(("Player", "Opponent")):
            return "hit"
        return None
    if mode == "SpellCast":
        who = p.get("ValidActivatingPlayer", "")
        if vc == "Card.Self":
            return "cast_self"  # Sage of the Skies
        if not who and "," not in vc and vc.endswith("+YouCtrl"):  # Ral, Crackling Wit
            who, vc = "You", vc[: -len("+YouCtrl")]
        if who in ("Opponent", "Player.Opponent") and vc and not p.get("ActivatorThisTurnCast"):
            return "opp_cast"  # Scalding Viper
        if who == "You" and "Aura" in vc.split(","):
            return "aura_cast"  # Kor Spiritdancer, Sram: played as the Aura resolves
        if who == "You" and vc in ("Card.nonCreature",):
            return "cast"
        if who == "You" and vc in ("Instant,Sorcery", "Card.Instant,Card.Sorcery"):
            return "cast_is"
        if who in ("Opponent", "Player.Opponent") and vc == "Card.nonCreature" and p.get("ActivatorThisTurnCast"):
            return "opp_first_noncreature"
        if who == "You" and vc in ("Card.YouCtrl", "Card") and p.get("ActivatorThisTurnCast") == "EQ2":
            return "second_spell"  # Cori-Steel Cutter: our second spell each turn
        if who == "You" and vc and not p.get("ActivatorThisTurnCast") and "TargetsValid" not in p:
            return "cast_of"  # Sai: an artifact spell
        return None
    if mode == "Phase" and p.get("ValidPlayer") == "Opponent" and p.get("Phase") == "Draw":
        return "opp_draw"  # The Theorist: a card at the beginning of each opponent's draw step
    if mode == "Phase" and p.get("Phase") == "Upkeep" and p.get("TriggerZones") == "Graveyard":
        return "gy_upkeep"  # Squee, Goblin Nabob
    if mode == "Phase" and p.get("ValidPlayer") == "You":
        return {
            "Upkeep": "upkeep",
            "BeginCombat": "combat",
            "End of Turn": "end",
            "End Of Turn": "end",
            "Main1": "main1",
        }.get(p.get("Phase"))
    if mode == "SearchedLibrary" and p.get("ValidPlayer") == "Opponent":
        return "opp_search"
    return None


def conditions(p, svars):
    """What a trigger or static needs to be true, as tuples for Game.cond_ok. [] for none, None for one we can't
    read."""
    out = []
    word = p.get("Condition")
    if word in ("Delirium", "Metalcraft", "Threshold"):
        out.append(("word", word))
    elif word == "PlayerTurn":
        out.append(("your_turn",))
    elif word:
        return None
    if p.get("Mode") == "ChangesZone" and "wasCastByYou" in p.get("ValidCard", "") and "Card.Self" in p["ValidCard"]:
        out.append(("was_cast",))  # Bringer of the Last Gift: "if you cast it"
    if p.get("OpponentTurn") == "True":
        out.append(("their_turn",))  # Fire Nation Occupation
    if p.get("PlayerTurn") == "True":
        out.append(("your_turn",))  # Starfleet Security
    for w in ("Delirium", "Metalcraft", "Threshold"):
        if p.get(w) == "True":
            out.append(("word", w))  # Tersa Lightshatter
    if p.get("CheckSVar"):
        m = re.fullmatch(r"(LE|LT|GE|GT|EQ|NE)(\w+)", p.get("SVarCompare", "GE1"))
        e = amount(p["CheckSVar"], svars)
        if not m or not expr_ok(e):
            return None
        out.append(("svar", e, m.group(1), amount(m.group(2), svars)))
    for a, b, z in (("IsPresent", "PresentCompare", "PresentZone"), ("IsPresent2", "PresentCompare2", "PresentZone2")):
        if not p.get(a):
            continue
        if p[a] in ("Card.Self", "Card.StrictlySelf"):
            continue  # "if it's on the battlefield"
        mine = re.fullmatch(r"Card\.Self\+counters_(LE|LT|GE|GT|EQ)(\d+)_(\w+)", p[a])
        if mine:
            out.append(("counters", mine.group(3), mine.group(1), int(mine.group(2))))
            continue
        m = re.fullmatch(r"(LE|LT|GE|GT|EQ|NE)(\d+)", p.get(b, "GE1"))
        zone = {"Graveyard": "gy", "Hand": "hand", "Battlefield": "board"}.get(p.get(z, "Battlefield"))
        if not m or not zone or "ExiledWith" in p[a] or "counters" in p[a]:
            return None
        out.append(("present", Filter(p[a], svars), zone, m.group(1), int(m.group(2))))
    return out


def _bonus(p, t, svars):
    """A continuous bonus to the permanent itself or to a group of our creatures: rules["buff"]."""
    aff = p.get("Affected", "")
    if p.get("AffectedDefined") == "Self" or aff in ("Card.Self", "Creature.Self"):
        who = "self"
    elif aff.startswith("Creature") and all("YouCtrl" in x for x in aff.split(",")) and "counters" not in aff:
        who = Filter(aff, svars)
    else:
        return False
    add, tough = p.get("AddPower", "0"), p.get("AddToughness", "0")
    words = [k.strip().capitalize() for k in p.get("AddKeyword", "").split("&") if k.strip()]
    played = {k.capitalize(): k for k in KEYWORDS_PLAYED}
    x, y = amount(add, svars), amount(tough, svars)
    cond = conditions(p, svars)
    known = {"Mode", "Affected", "AffectedDefined", "AddPower", "AddToughness", "AddKeyword", "Condition", "CheckSVar",
             "SVarCompare", "IsPresent", "PresentCompare", "PresentZone", "Description", "Secondary"}  # fmt: skip
    if cond is None or not expr_ok(x) or not expr_ok(y) or p.keys() - known or p.get("EffectZone"):
        return False
    if x == 0 and y == 0 and not any(k in played for k in words):
        return False
    t.rules.setdefault("buff", []).append(
        dict(who=who, p=x, t=y, kw=tuple(played[k] for k in words if k in played), cond=cond)
    )
    return all(k in played for k in words)


def _protection(words):
    """Protection an Aura gives, as engine.protected_from reads it: colour letters, "creatures", "chosen"."""
    out = set()
    for w in words.split("&"):
        w = w.strip()
        if not w.startswith("Protection"):
            continue
        if "ChosenColor" in w:
            out.add("chosen")
        elif w == "Protection:Creature":
            out.add("creatures")
        else:
            out |= {v for k, v in COLOR.items() if k.lower() in w.lower()}
    return tuple(sorted(out))


def _static(p, t, svars):
    mode = p.get("Mode")
    if (
        mode == "CantAttack"
        and p.get("ValidCard", "").startswith("Creature.powerGT")
        and svars.get(p["ValidCard"][16:], "") == "Count$ValidHand Card.YouOwn"
    ):
        t.rules.setdefault("static", []).append(("bridge",))  # Ensnaring Bridge
        return True
    if mode == "Continuous" and "Umbra armor" in p.get("AddKeyword", ""):
        t.rules["umbra"] = True
        return True
    if mode == "CantBlock" and p.get("ValidCard") in ("Creature.Self", "Card.Self"):
        t.rules["cant_block"] = True
        return True
    if mode == "Continuous" and p.get("AdjustLandPlays", "").isdigit() and p.get("Affected") == "You":
        t.rules["land_drops"] = t.rules.get("land_drops", 0) + int(p["AdjustLandPlays"])
        return True
    if (
        mode == "Continuous"
        and p.get("AffectedZone") == "Graveyard"
        and p.get("MayPlay") == "True"
        and p.get("Affected", "").startswith("Land.You")
    ):
        t.rules["gy_lands"] = True
        return True
    if mode == "Continuous" and p.get("AffectedZone") == "Library" and "TopLibrary" in p.get("Affected", ""):
        if p.get("MayPlay") != "True":
            return True  # looking at it any time
        aff = ",".join(re.sub(r"\+?(TopLibrary|YouCtrl|YouOwn)", "", x).replace(".+", ".").rstrip(".+")
                       for x in p["Affected"].split(","))  # fmt: skip
        if conditions(p, svars) != [] or p.get("MayPlayAltManaCost") or p.get("MayPlayLimit"):
            return False
        only = p.get("ValidAfterStack", "").partition(".")[2]
        if only:  # Glarb: lands, and spells with mana value 4 or greater
            aff = ",".join(x if x.startswith("Land") else x + ("+" if "." in x else ".") + only for x in aff.split(","))
        t.rules.setdefault("top_play", []).append(Filter(aff, svars))
        return True
    if (
        mode == "Continuous"
        and p.get("Affected") == "Land.nonBasic"
        and p.get("AddType") == "Mountain"
        and p.get("RemoveLandTypes") == "True"
    ):
        t.rules.setdefault("static", []).append(("moon",))
        return True
    if mode == "Continuous" and p.get("AddKeyword") == "UntapAdjust:Land:1" and p.get("Affected") == "Player":
        t.rules.setdefault("static", []).append(("orb",))  # Winter Orb
        return True
    if (
        mode == "Continuous"
        and p.get("EffectZone") == "Graveyard"
        and p.get("AddKeyword") == "Haste"
        and p.get("Affected") == "Creature.YouCtrl"
    ):
        t.rules["gy_haste"] = Filter(p.get("IsPresent", "Card"), svars)  # Anger
        return True
    if (
        mode == "Continuous"
        and "Card.Self" not in p.get("Affected", "Card.Self")
        and "AddPower" not in p
        and "AddKeyword" in p
        and "Ward:PayLife" in p["AddKeyword"]
    ):
        return True  # Hexing Squelcher's ward for the others: the tagger's grant_ward_life
    if mode == "Continuous" and p.get("CharacteristicDefining") == "True" and (p.get("SetPower") or p.get("SetToughness")):
        x, y = (amount(p[k], svars) if p.get(k) else None for k in ("SetPower", "SetToughness"))
        if not all(e is None or expr_ok(e) for e in (x, y)):
            return False
        t.rules["cda"] = (x, y)  # Lumbering Worldwagon
        return True
    if mode == "OptionalCost" and p.get("ValidCard") == "Card.Self":
        m = re.fullmatch(r"(Blight|CollectEvidence)<(\d+)>", p.get("Cost", ""))
        if m:
            t.fields["optional_cost"] = (m.group(1), int(m.group(2)))  # Requiting Hex, Deadly Cover-Up
        return bool(m)
    if mode == "CantGainLife" and p.get("ValidPlayer") == "Player":
        t.rules.setdefault("static", []).append(("no_gain",))
        return True
    if mode == "CantPreventDamage":
        return True  # nothing here prevents damage from a source of theirs
    if mode == "CantBlockBy" and p.get("ValidAttacker") == "Creature.Self":
        m = re.fullmatch(r"Creature\.powerLT(\w+)", p.get("ValidBlocker", ""))
        if m and svars.get(m.group(1)) == "Count$CardPower":
            t.rules["skulks_up"] = True  # Elusive Otter: creatures with less power can't block it
            return True
        return False
    if mode == "MinMaxBlocker" and p.get("Max") == "1":
        t.rules["one_blocker"] = True
        return True
    if mode == "MustAttack":
        return True  # an attack the engine would make anyway, or nearly
    if (
        mode == "Continuous"
        and p.get("AffectedDefined") == "Enchanted"
        and p.get("RemoveCardTypes") == "True"
        and "Vehicle" in p.get("AddType", "")
        and "Creature" not in p.get("AddType", "")
    ):
        t.rules["uncreature"] = True  # Swift Reconfiguration: it stops being a creature
        return True
    if mode == "Continuous" and p.get("AffectedDefined", "Self") == "Self" and _bonus(p, t, svars):
        return True
    if mode == "Continuous" and p.get("AffectedDefined") == "Enchanted":
        add, tough = p.get("AddPower", "0"), p.get("AddToughness", "0")
        if (
            add.startswith("-")
            or tough.startswith("-")
            or "aura" in t.rules
            or p.get("Condition")
            or p.get("IsPresent")
        ):
            return False
        words = [k.strip().capitalize() for k in p.get("AddKeyword", "").split("&") if k.strip()]
        played = {k.capitalize(): k for k in KEYWORDS_PLAYED}
        x, y = amount(add, svars), amount(tough, svars)
        if add == "0" and tough == "0" and not any(k in played or k.startswith("Protection") for k in words):
            return False
        t.rules["aura"] = dict(
            p=x, t=y, kw=tuple(k for k in words if k in played), pro=_protection(p.get("AddKeyword", ""))
        )
        return expr_ok(x) and expr_ok(y) and all(k in played or k.startswith(("Protection", "Umbra")) for k in words)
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
    if mode == "RaiseCost" and "ValidSpell" in p:
        return False  # a tax on activated abilities (Anointed Peacekeeper's second line)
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
        if cost.startswith("Discard<1/Card.SharesColorWith"):
            t.rules["halls"] = True  # Dream Halls
            return True
        if "PlayerCountPropertyYou$CardsDiscardedThisTurn" in svars.get(p.get("CheckSVar", ""), ""):
            return True  # Asmoranomardicadaistinaculdacar: engine.castable
        if re.fullmatch(r"PayLife<4>", cost) and p.get("IsPresent", "").startswith("Swamp"):
            t.fields["free_swamp"] = True  # Snuff Out
            return True
        if cost == "Return<1/Island>":
            t.fields["free_island"] = True  # Daze
            return True
        # pitch costs (Force of Will, Solitude): the engine reads them from the oracle text
        if cost == "GainLife<3/Player.Opponent>" and p.get("IsPresent") == "Forest.YouCtrl":
            t.fields["free_forest"] = True  # Invigorate
            return True
        return bool(re.fullmatch(r"(PayLife<\d+> )?ExileFromHand<1/Card\.\w+(\+Other)?>( PayLife<\d+>)?", cost))
    if mode == "ReduceCost":
        if "Self" in p.get("ValidCard", "") and p.get("EffectZone") == "All" and t.reads_own_cost:
            return True  # engine.cost_reduction reads it from the text
        if (
            p.get("Condition") == "PlayerTurn"
            and p.get("SVarCompare") == "EQ0"
            and svars.get(p.get("CheckSVar", ""), "") == "Count$ThisTurnCast_" + p.get("ValidCard", "")
            and p.get("Amount", "").isdigit()
        ):  # Momo: the first such spell on each of our turns
            flt = Filter(p["ValidCard"], svars)
            t.rules.setdefault("static", []).append(("discount", int(p["Amount"]), flt, "you", "first"))
            return True
        if p.get("ValidSpell") == "Activated.Equip" and p.get("ValidTarget") == "Card.Self" and p.get("Amount", "").isdigit():
            t.rules["equip_off"] = int(p["Amount"])  # Dwarven Mauler
            return True
        whole = set(p) <= {"Mode", "ValidCard", "Type", "Activator", "Amount", "Description", "Secondary"}
        if (
            whole
            and p.get("Type") == "Spell"
            and p.get("Amount", "").isdigit()
            and "Self" not in p.get("ValidCard", "")
        ):
            who = "you" if p.get("Activator") == "You" else "all"
            if "Activator" not in p or who == "you":
                flt = Filter(p.get("ValidCard", "Card"), svars)
                t.rules.setdefault("static", []).append(("discount", int(p["Amount"]), flt, who))
                return True
        return bool(t.fields.get("_reduce_read"))
    return False


def _replacement(p, t):
    ev = p.get("Event")
    if ev == "DrawCards" and p.get("ValidPlayer") == "You" and p.get("SVarCompare") == "LE1":
        t.rules["draw_extra"] = 1  # Quantum Riddler: with one or fewer cards in hand, one more
        return True
    if ev == "AddCounter" and p.get("ValidCounterType") == "P1P1" and p.get("ValidCard", "").startswith("Creature.YouCtrl"):
        t.rules["more_counters"] = 1  # Michelangelo, Weirdness to 11
        return True
    if ev == "DamageDone" and p.get("ReplaceWith") == "Healing" and p.get("ValidTarget") == "Card.Self":
        return True  # Wolverine: damage doesn't add up over a turn here for anything
    if ev == "Counter" and p.get("ValidCard", p.get("ValidSA", "")) in ("Card.Self", "Spell.YouCtrl"):
        return True  # "can't be countered": the tagger reads both forms from the text
    if ev == "Counter" and p.get("ValidSA", p.get("ValidCard", "")) == "Spell.Creature+YouCtrl":
        t.fields["unc_static"] = "creature"
        return True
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
