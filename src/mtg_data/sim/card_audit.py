"""
card-audit: is every card deck-sim plays from its own hand-written code played the way its text says?

deck-sim reads cards from Forge's scripts (forge.py). A card engine.py names is hand-coded: its own code
wins over the script. Through 3.1.0 that code was written from memory and counted as "played in full"
without anyone checking it against the card, which is how Preordain played as "look at three, take the
best" for weeks. config/hand_coded.json is now the register of every hand-coded card:

    why      why it's hand-coded: what Forge's script can't express, or what the code adds
    checked  the date someone read the card's oracle text against the code, or null
    missing  what the text does that the code doesn't play, as found on that check ([] when nothing)

Coverage counts a hand-coded card as played in full only once it's checked with nothing missing. A
checked card with something missing is partial, and the missing list is its reason.

    python mtg.py card-audit --format "Duel Commander"

lists every hand-coded card with its oracle text, what Forge's script would play if the hand-code went,
and its register entry. It fails (exit 2) when a card engine.py names isn't in the register, or the
register names a card engine.py no longer does: a register that drifts is worse than none.

The way to retire hand-code: the audit marks cards whose Forge script reads in full. Check the script's
reading plays the same as the code, delete the code, delete the register entry, and add a test.
"""

import argparse
import datetime
import json
import os
import sys

from mtg_data.core.paths import CONFIG_DIR, resolve_data_dir, resolve_output_dir
from mtg_data.sim import cardpool, engine, formats
from mtg_data.sim import forge as forgemod

REGISTER = os.path.join(CONFIG_DIR, "hand_coded.json")
BASICS = {"Plains", "Island", "Swamp", "Mountain", "Forest", "Wastes"}


def load_register(path=REGISTER):
    """{'cards': {name: {why, checked}}, 'not_cards': [...]}; an empty register when the file is missing."""
    try:
        with open(path, encoding="utf-8") as fh:
            reg = json.load(fh)
    except (OSError, ValueError):
        return {"cards": {}, "not_cards": []}
    reg.setdefault("cards", {})
    reg.setdefault("not_cards", [])
    return reg


_REG = None


def register():
    global _REG
    if _REG is None:
        _REG = load_register()
    return _REG


def is_checked(name):
    """A hand-coded card someone has read against its code."""
    e = register()["cards"].get(name) or register()["cards"].get(name.split(" // ")[0])
    return bool(e and e.get("checked"))


def gaps(name):
    """What a checked card's text does that its code doesn't play ([] when nothing, or unchecked)."""
    e = register()["cards"].get(name) or register()["cards"].get(name.split(" // ")[0]) or {}
    return list(e.get("missing") or [])


def hand_coded_names(index, reg=None):
    """Card names engine.py names, by its string literals: the cards its own code plays."""
    reg = reg or register()
    skip = set(reg["not_cards"]) | BASICS
    out = set()
    for n in engine.named_in_engine():
        if n in skip or len(n) < 3:
            continue
        key = index.resolve(n)
        if key and (key == n or n in key.split(" // ") or any(f.get("faceName") == n for f in index.atomic[key])):
            out.add(n)  # a back face counts too (Green Goblin is Norman Osborn's)
    return out


def forge_reading(name, key, scripts):
    """What Forge's script would play if the hand-code went: ('full'|'partial'|'no script', [unplayed blocks])."""
    faces = scripts.get(name) or scripts.get(key) or scripts.get(key.split(" // ")[0])
    if not faces:
        return "no script", []
    t = forgemod.translate(faces[0], {})
    missing = list(dict.fromkeys(t.unsupported))
    return ("full" if not missing else "partial"), missing


def audit(index, atomic, scripts, reg):
    named = hand_coded_names(index, reg)
    rows = []
    for n in sorted(named):
        key = index.resolve(n)
        status, missing = forge_reading(n, key, scripts)
        e = reg["cards"].get(n, {})
        rows.append(dict(name=n, forge=status, missing=missing, why=e.get("why"), checked=e.get("checked"),
                         gaps=e.get("missing") or [],
                         registered=n in reg["cards"], text=atomic[key][0].get("text", "")))  # fmt: skip
    stale = sorted(set(reg["cards"]) - named)
    return rows, stale


def main(argv=None):
    p = argparse.ArgumentParser(
        prog="mtg card-audit", description=__doc__, formatter_class=argparse.RawTextHelpFormatter
    )
    p.add_argument("--format", default="Duel Commander", help="whose data folder holds the card data")
    p.add_argument("--out", help="folder for the report (default: the format's insights folder)")
    a = p.parse_args(argv)
    prof = formats.profile(a.format)
    if prof is None:
        print(f"card-audit: unknown format {a.format!r}", file=sys.stderr)
        return 1
    data_dir = resolve_data_dir(prof["name"])
    try:
        atomic = cardpool.load_atomic(data_dir)
    except RuntimeError as e:
        print(f"card-audit: {e}", file=sys.stderr)
        return 1
    index = cardpool.Index(atomic)
    scripts = forgemod.load_scripts(data_dir, quiet=True)
    if not scripts:
        print("card-audit: no Forge scripts in the data folder; run deck-sim once to fetch them", file=sys.stderr)
        return 1
    reg = load_register()
    rows, stale = audit(index, atomic, scripts, reg)
    unregistered = [r["name"] for r in rows if not r["registered"]]
    checked = [r for r in rows if r["checked"]]
    retire = [r for r in rows if r["forge"] == "full"]
    stamp = datetime.date.today().isoformat()
    lines = [
        f"# card-audit {stamp}",
        "",
        f"{len(rows)} hand-coded cards; {len(checked)} checked against their text; {len(retire)} whose Forge "
        "script reads in full (candidates to retire); "
        f"{len(unregistered)} not in config/hand_coded.json; {len(stale)} in it but no longer named.",
        "",
        "| Card | Checked | Code doesn't play | Forge would play | Why hand-coded |",
        "|---|---|---|---|---|",
    ]
    for r in rows:
        fr = r["forge"] if not r["missing"] else f"{r['forge']}: not {', '.join(r['missing'][:4])}"
        gaps = ("; ".join(r["gaps"]) or "nothing") if r["checked"] else "unchecked"
        why = r["why"] or "NOT REGISTERED"
        lines.append(f"| {r['name']} | {r['checked'] or 'no'} | {gaps} | {fr} | {why} |")
    lines += ["", "## Oracle text", ""]
    for r in rows:
        lines += [f"**{r['name']}**", "", "> " + r["text"].replace("\n", "\n> "), ""]
    out_dir = a.out or resolve_output_dir(prof["name"])
    os.makedirs(out_dir, exist_ok=True)
    path = os.path.join(out_dir, f"[C] card-audit {stamp}.md")
    with open(path, "w", encoding="utf-8") as fh:
        fh.write("\n".join(lines))
    print("\n".join(lines[:4]))
    print(f"card-audit: wrote {path}")
    for n in unregistered:
        print(f"card-audit: {n} is hand-coded but not in {REGISTER}", file=sys.stderr)
    for n in stale:
        print(f"card-audit: {n} is in {REGISTER} but engine.py no longer names it", file=sys.stderr)
    return 2 if unregistered or stale else 0


if __name__ == "__main__":
    sys.exit(main())
