"""
card-census: how much of a whole format deck-sim plays, and which Forge blocks to translate next.

deck-sim's coverage report judges one list and its opponents. The census judges every card legal in
the format: each card's Forge script is a list of building blocks, and every block the translator
doesn't play is counted by the cards that need it (and, with --pool, by copies in the field). The top
of that list is where the next translation pays most. It also reports coverage of the newest sets:
run it when a set releases, after Forge has scripted it.

    python mtg.py card-census --format "Duel Commander"
    python mtg.py card-census --format "Duel Commander" --pool pool.json --top 60
"""

import argparse
import collections
import datetime
import json
import os
import sys
import urllib.request

from mtg_data.core.paths import resolve_data_dir, resolve_output_dir
from mtg_data.sim import cardpool, coverage, engine, formats
from mtg_data.sim import forge as forgemod

SETLIST_URL = "https://mtgjson.com/api/v5/SetList.json"
SETLIST_NAME = "mtgjson_SetList.json"
SET_TYPES = ("expansion", "core", "commander", "draft_innovation", "masters")


def _args(argv):
    p = argparse.ArgumentParser(prog="card-census", description=__doc__.split("\n\n")[0])
    p.add_argument("--format", required=True)
    p.add_argument("--pool", help="JSON opponent pool, {name: [{cards}]}: also rank blocks by copies played")
    p.add_argument("--top", type=int, default=40, help="blocks to list (default 40)")
    p.add_argument("--sets", type=int, default=6, help="newest sets to report on (default 6)")
    p.add_argument("--out", help="folder for the report (default: the format's insights folder)")
    return p.parse_args(argv)


def load_setlist(data_dir):
    path = os.path.join(data_dir, SETLIST_NAME)
    if not os.path.exists(path):
        req = urllib.request.Request(SETLIST_URL, headers={"User-Agent": "mtg-data card-census"})
        with urllib.request.urlopen(req, timeout=120) as r:
            blob = r.read()
        with open(path + ".part", "wb") as fh:
            fh.write(blob)
        os.replace(path + ".part", path)
    with open(path, encoding="utf-8") as fh:
        return json.load(fh)["data"]


def census(atomic, legality, weights=None):
    """Every legal nonland card's status, and untranslated blocks counted by cards and by copies."""
    legal = [k for k, v in atomic.items() if (v[0].get("legalities") or {}).get(legality) in ("Legal", "Restricted")]
    engine.set_db({k: atomic[k] for k in legal})
    statuses, by_cards, by_copies, example = {}, collections.Counter(), collections.Counter(), {}
    for k in legal:
        try:
            st = coverage.card_status(k, atomic)
        except Exception as e:  # a card the translator chokes on is a finding, not a crash
            st = ("ignored", [f"error: {type(e).__name__}: {e}"])
        if st is None:
            continue
        statuses[k] = st
        if st[0] in ("read", "hand-coded"):
            continue
        c = engine.card_for(k, "WUBRG")
        if st[0] == "hand-coded (unchecked)":
            blocks = {"hand-coded, unchecked (card-audit)"}
        elif st[1] and st[1][0].startswith("hand-coded; "):
            blocks = {"hand-coded, partial (card-audit)"}
        else:
            blocks = set(c.get("forge_unsupported", ())) or {"no Forge script"}
        for b in blocks:
            by_cards[b] += 1
            example.setdefault(b, k.split(" // ")[0])
            if weights:
                by_copies[b] += weights.get(k, 0)
    return statuses, by_cards, by_copies, example


def main(argv=None):
    a = _args(argv)
    prof = formats.profile(a.format)
    if prof is None:
        print(f"card-census: unknown format {a.format!r}", file=sys.stderr)
        return 1
    data_dir = resolve_data_dir(prof["name"])
    try:
        atomic = cardpool.load_atomic(data_dir)
    except (OSError, RuntimeError) as e:
        print(f"card-census: {e}", file=sys.stderr)
        return 1
    scripts = forgemod.load_scripts(data_dir)
    if not scripts:
        print("card-census: no Forge card scripts, so there is nothing to measure against", file=sys.stderr)
        return 2
    engine.set_forge(scripts)
    weights = None
    if a.pool:
        index = cardpool.Index(atomic)
        with open(a.pool, encoding="utf-8") as fh:
            pool = json.load(fh)
        weights = collections.Counter(index.resolve(c) for v in pool.values() for lst in v for c in lst["cards"])
    statuses, by_cards, by_copies, ex = census(atomic, prof["legality"], weights)
    total = collections.Counter(st for st, _ in statuses.values())
    n = sum(total.values())
    if not n:
        print("card-census: no legal nonland cards found", file=sys.stderr)
        return 2
    full = total["read"] + total["hand-coded"]
    stamp = datetime.date.today().isoformat()
    lines = [
        f"# card-census: {prof['name']}, {stamp}",
        "",
        f"{n} legal nonland cards. Played in full: {full} ({100 * full / n:.1f}%). "
        + ", ".join(f"{k} {total[k]}" for k in ("hand-coded", "hand-coded (unchecked)", "read", "partial", "ignored")),
        "",
        "## Untranslated blocks, by cards that need them",
        "",
        "Translate from the top: each block finishes or improves every card listed against it.",
        "",
        "| Cards | " + ("Copies in pool | " if weights else "") + "Block | Example |",
        "|---:|" + ("---:|" if weights else "") + "---|---|",
    ]
    order = [b for b, _ in by_cards.most_common()]
    if weights:
        order.sort(key=lambda b: (-by_copies[b], -by_cards[b]))
    for b in order[: a.top]:
        lines.append(f"| {by_cards[b]} | " + (f"{by_copies[b]} | " if weights else "") + f"{b} | {ex[b]} |")
    try:
        today = datetime.date.today().isoformat()
        sets = sorted(
            [s for s in load_setlist(data_dir) if s.get("type") in SET_TYPES and s.get("releaseDate", "9") <= today],
            key=lambda s: s["releaseDate"],
        )[-a.sets :]
    except (OSError, ValueError) as e:
        sets = []
        lines += ["", f"Newest sets: SetList unavailable ({e})."]
    if sets:
        lines += ["", "## Newest sets", "", "| Set | Released | New legal cards | Played in full |"]
        lines.append("|---|---|---:|---:|")
        for s in reversed(sets):
            ks = [k for k in statuses if atomic[k][0].get("firstPrinting") == s["code"]]
            if ks:
                ok = sum(1 for k in ks if statuses[k][0] in ("read", "hand-coded"))
                lines.append(f"| {s['name']} | {s['releaseDate']} | {len(ks)} | {100 * ok / len(ks):.0f}% |")
    out_dir = a.out or resolve_output_dir(prof["name"])
    os.makedirs(out_dir, exist_ok=True)
    mpath = os.path.join(out_dir, f"[C] card-census {stamp}.md")
    with open(mpath, "w", encoding="utf-8") as fh:
        fh.write("\n".join(lines))
    jpath = os.path.join(out_dir, f"card_census_{stamp}.json")
    payload = {
        "format": prof["name"],
        "totals": dict(total),
        "blocks": [{"block": b, "cards": by_cards[b], "copies": by_copies.get(b, 0), "example": ex[b]} for b in order],
        "statuses": {k: list(v) for k, v in statuses.items()},
    }
    with open(jpath, "w", encoding="utf-8") as fh:
        json.dump(payload, fh, ensure_ascii=False)
    print("\n".join(lines))
    print(f"\ncard-census: wrote {mpath}\n             and {jpath}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
