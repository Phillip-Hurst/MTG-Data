"""
Opponent pools from the scrapes this plugin already collects.

Reads every `mtgo_*latest.json` and `mtgtop8_*_events.json` in the format's
data folder. A deck joins a pool under its commander (commander formats) or
its archetype (everything else: the classifier's label from
mtgo_classifications.json first, then the source's own deck name). Nothing is
merged silently: every deck left out is counted with its reason.
"""

import collections
import glob
import json
import os


def _read(path, skipped):
    try:
        with open(path, encoding="utf-8") as fh:
            return json.load(fh)
    except (OSError, ValueError) as e:
        skipped[f"unreadable file {os.path.basename(path)}: {e}"] += 1
        return None


def _decks(data_dir, skipped):
    """Yield dicts: id, date, label, commanders, mainboard, event_url, url."""
    for path in sorted(glob.glob(os.path.join(data_dir, "mtgo_*latest.json"))):
        events = _read(path, skipped) or []
        for ev in events:
            for d in ev.get("decks", []):
                yield {
                    "id": d.get("url") or f"{ev.get('url')}#{d.get('player')}",
                    "date": ev.get("date"),
                    "label": d.get("deck"),
                    "commanders": d.get("commanders") or [],
                    "mainboard": d.get("mainboard") or {},
                    "event_url": ev.get("url"),
                    "url": d.get("url"),
                }
    for path in sorted(glob.glob(os.path.join(data_dir, "mtgtop8_*_events.json"))):
        events = _read(path, skipped) or []
        for ev in events:
            for d in ev.get("decks", []):
                yield {
                    "id": f"mtgtop8:{d.get('d_id')}",
                    "date": ev.get("date"),
                    "label": d.get("label"),
                    "commanders": d.get("commanders") or [],
                    "mainboard": d.get("mainboard") or {},
                    "event_url": ev.get("url"),
                    "url": None,
                }


def load_pools(prof, data_dir, index, since=None, top=10, min_lists=3, pool_file=None):
    """
    Returns (pools, report). pools: {key: {'share', 'lists': [{id, cards, commander, ident}]}}
    sorted by share. report: counts of decks used and skipped, by reason.
    """
    skipped = collections.Counter()
    if pool_file:
        raw = _read(pool_file, skipped) or {}
        groups = {k: [dict(d) for d in v] for k, v in raw.items()}
    else:
        classes = {}
        cpath = os.path.join(data_dir, "mtgo_classifications.json")
        if os.path.exists(cpath):
            classes = _read(cpath, skipped) or {}
        groups = collections.defaultdict(list)
        seen = set()
        for d in _decks(data_dir, skipped):
            if d["id"] in seen:
                skipped["duplicate"] += 1
                continue
            seen.add(d["id"])
            if not d["date"]:
                skipped["no date"] += 1
                continue
            if since and d["date"] < since:
                skipped["before the era"] += 1
                continue
            cards = [n for n, k in d["mainboard"].items() for _ in range(int(k))]
            if prof["commander"]:
                if len(d["commanders"]) != 1:
                    skipped[
                        "no single commander (partners are not modelled)"
                        if d["commanders"]
                        else "no commander recorded"
                    ] += 1
                    continue
                key = d["commanders"][0]
                cards = [c for c in cards if c != key]
            else:
                cl = classes.get(f"{d['event_url']};{d['url']}") if d["url"] else None
                key = cl.get("archetype") if cl and cl.get("status") == "confident" else None
                key = key or (d["label"] if d["label"] and d["label"].lower() != "unknown" else None)
                if not key:
                    skipped["no archetype name"] += 1
                    continue
            groups[key].append({"id": d["id"], "cards": cards, "commander": key if prof["commander"] else None})
    pools = {}
    total = sum(len(v) for v in groups.values())
    for key, lists in groups.items():
        good = []
        for lst in lists:
            resolved, missing = [], 0
            for n in lst["cards"]:
                r = index.resolve(n)
                if r:
                    resolved.append(r)
                else:
                    missing += 1
            if missing > 0.05 * max(1, len(lst["cards"])):
                skipped["more than 5% of its cards unknown to MTGJSON"] += 1
                continue
            cmd = index.resolve(lst["commander"]) if lst.get("commander") else None
            if lst.get("commander") and not cmd:
                skipped["commander unknown to MTGJSON"] += 1
                continue
            idt = set()
            for n in [cmd] if cmd else resolved:
                idt |= set(index.atomic[n][0].get("colorIdentity", []))
            good.append(
                {"id": lst["id"], "cards": resolved, "commander": cmd, "ident": "".join(c for c in "WUBRG" if c in idt)}
            )
        if len(good) >= min_lists:
            pools[key] = {"lists": good, "count": len(good)}
    ranked = sorted(pools.items(), key=lambda kv: -kv[1]["count"])[:top]
    kept = sum(v["count"] for _, v in ranked)
    out = {k: dict(v, share=round(100 * v["count"] / total, 1) if total else 0.0) for k, v in ranked}
    report = {"lists_read": total, "lists_in_pools": kept, "pools": len(out), "skipped": dict(skipped)}
    return out, report
