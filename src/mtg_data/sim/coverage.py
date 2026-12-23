"""
How much of each card deck-sim actually plays.

Cards are read from Forge's card scripts (forge.py). Each script is a list of building blocks, and
the translator records which ones it plays, so a card's status is exact:

    hand-coded   the engine names the card (an override, a SPECIAL entry or a branch of its own), and
                 config/hand_coded.json records that its code was checked against the card's text
    hand-coded (unchecked)  the same, not yet checked: not counted as played in full
    read         every block in its Forge script is played
    partial      some blocks are played; the rest are listed
    ignored      none of its effects are played: it is a body, a blank permanent or a spell that does nothing

A card with no Forge script falls back to the oracle-text tagger, and says so. Lands are the land
reader's job and aren't counted.
"""

import ast
import collections
import os
import re

from mtg_data.sim import card_audit, engine, staples

LOW_COVERAGE = 60  # % of an opponent's nonland copies played in full; below this the matchup is flagged

# Keys build_card always sets; anything else on a tagger-read card is something the tagger read.
BASE_KEYS = frozenset(
    {
        "name", "face", "types", "sup", "sub", "mv", "colors", "kw", "land", "mdfc", "roles", "instant",
        "inst_sorc", "creature", "pw", "legendary", "p", "tough", "loyalty", "g", "pips", "text", "star",
    }
)  # fmt: skip
_NAMED = None


def named_in_engine():
    """Every string literal in engine.py: card names among them are cards the engine handles by name."""
    global _NAMED
    if _NAMED is None:
        with open(os.path.join(os.path.dirname(os.path.abspath(__file__)), "engine.py"), encoding="utf-8") as fh:
            tree = ast.parse(fh.read())
        _NAMED = frozenset(n.value for n in ast.walk(tree) if isinstance(n, ast.Constant) and isinstance(n.value, str))
    return _NAMED


def _ability_lines(face, kws):
    """Oracle lines that aren't keyword lines, reminder text removed."""
    out = []
    for line in engine.clean(face.get("text", "")).split("\n"):
        line = line.strip()
        if not line:
            continue
        head = re.split(r"[—{,(]| \d", line)[0].strip().lower()
        if any(head == k.lower() or head.startswith(k.lower() + " ") for k in kws):
            continue
        out.append(line)
    return out


def _kind(c):
    if c["inst_sorc"]:
        return "a spell that does nothing"
    if c["creature"]:
        return "a creature played as a body"
    if c["pw"]:
        return "a planeswalker with loyalty and no abilities"
    return "a permanent with no ability read"


def card_status(name, atomic, ident="WUBRG"):
    """(status, [reasons]) for one card key. None for lands."""
    f = atomic[name][0]
    if "Land" in f["types"]:
        return None
    c = engine.card_for(name, ident)
    if c["face"] in named_in_engine() or name in named_in_engine():
        if card_audit.is_checked(c["face"]) or card_audit.is_checked(name):
            gap = card_audit.gaps(c["face"]) or card_audit.gaps(name)
            if gap:
                return "partial", ["hand-coded; not played: " + "; ".join(gap)]
            return "hand-coded", []
        return "hand-coded (unchecked)", ["engine code not yet checked against the card's text (card-audit)"]
    if c.get("forge"):
        missing = list(dict.fromkeys(c["forge_unsupported"]))
        if not missing:
            return ("hand-coded" if c["face"] in staples.CARDS else "read"), []
        if c.get("forge_played"):  # some block is played (Flying and Delve count)
            return "partial", ["not played: " + ", ".join(missing)]
        return "ignored", [_kind(c), "not played: " + ", ".join(missing)]
    lines = _ability_lines(f, f.get("keywords") or [])
    extras = {x for x in set(c) - BASE_KEYS if c.get(x)} | (c["roles"] - {"threat"})
    if not lines:
        return "read", []
    if extras:
        return "partial", ["no Forge script: read by the oracle-text tagger"]
    return "ignored", [_kind(c), "no Forge script"]


def summarise(names, atomic, ident="WUBRG"):
    """Coverage of a list of card keys (one entry per copy): counts by status and the cards behind them."""
    counts = collections.Counter()
    cards = {}
    for n in names:
        st = card_status(n, atomic, ident)
        if st is None:
            continue
        counts[st[0]] += 1
        if st[0] in ("partial", "ignored", "hand-coded (unchecked)"):
            e = cards.setdefault(n, {"status": st[0], "reasons": st[1], "copies": 0})
            e["copies"] += 1
    total = sum(counts.values())
    full = counts["read"] + counts["hand-coded"]
    return {
        "nonland": total,
        "counts": dict(counts),
        "played_in_full_pct": round(100 * full / total, 1) if total else 100.0,
        "not_in_full": dict(sorted(cards.items(), key=lambda kv: (-kv[1]["copies"], kv[0]))),
    }


def pool_summary(pool, atomic):
    """Coverage of every list in one opponent pool, copies summed."""
    names = []
    for lst in pool["lists"]:
        names += list(lst["cards"])
        if lst.get("commander"):
            names.append(lst["commander"])
    return summarise(names, atomic, pool["lists"][0].get("ident") or "WUBRG")


def report_lines(ours, pools_cov, top=6):
    """Markdown for the report's coverage section."""
    lines = [
        "## Card coverage",
        "",
        "Which cards the engine plays in full, judged block by block against their Forge scripts. An ignored "
        f"card plays as a body, a blank permanent or a spell that does nothing. Matchups below {LOW_COVERAGE}% "
        "are flagged.",
        "",
        f"**Our list:** {ours['played_in_full_pct']}% of {ours['nonland']} nonland cards played in full.",
        "",
    ]
    if ours["not_in_full"]:
        lines += ["| Our card | Status | Why |", "|---|---|---|"]
        for n, e in ours["not_in_full"].items():
            lines.append(f"| {n.split(' // ')[0]} | {e['status']} | {'; '.join(e['reasons'])} |")
        lines.append("")
    if pools_cov:
        lines += ["| Opponent | Their cards played in full | Most-played cards not in full |", "|---|---:|---|"]
        for o, cv in pools_cov.items():
            flag = " (low)" if cv["played_in_full_pct"] < LOW_COVERAGE else ""
            worst = ", ".join(
                f"{n.split(' // ')[0]} ({e['copies']}, {e['status']})" for n, e in list(cv["not_in_full"].items())[:top]
            )
            lines.append(f"| {o} | {cv['played_in_full_pct']}%{flag} | {worst} |")
        lines.append("")
    return lines
