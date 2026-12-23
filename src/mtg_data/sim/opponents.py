"""
Opponents built from the scrapes this plugin already collects.

The lists, their names and each deck's share come from analyze/pool.py, so an opponent here is the deck of that name
on the Format page. This module only turns lists into something the engine can play: card names it knows, one commander,
and nothing banned since. Every list left out is counted with its reason.
"""

import collections
import datetime as dt
import json

from mtg_data.analyze import pool as pooled

ENOUGH = 8  # opponents the default field wants; an era with fewer borrows the lists just before it
REACH = 8  # weeks before the era to borrow from, before giving up and reading everything


def _legal(index, prof, name):
    """False when the card data says this card can't be played in the format. An unknown card passes."""
    r = index.resolve(name)
    if not r:
        return True
    return (index.atomic[r][0].get("legalities") or {}).get(prof["legality"]) in ("Legal", "Restricted")


def load_current(prof, data_dir, index, era, top=10, min_lists=3):
    """
    The pools for the current era, or, when it is too young to have a field, for the era and the weeks
    before it. The day a set or a ban lands there are no lists since it: an empty opponents' table then
    is worse than last month's decks with the banned cards' lists left out. Returns (pools, report,
    since, note); note is one sentence for the reader, or "" when the era stood on its own.
    """
    pools, report = load_pools(prof, data_dir, index, since=era, top=top, min_lists=min_lists)
    if len(pools) >= min(ENOUGH, top):
        return pools, report, era, ""
    reach = (dt.date.fromisoformat(era) - dt.timedelta(weeks=REACH)).isoformat()
    had = len(pools)
    for since in (reach, None):
        wider, rep = load_pools(prof, data_dir, index, since=since, top=top, min_lists=min_lists, legal_only=True)
        if len(wider) > len(pools):
            pools, report, best = wider, rep, since
            if len(pools) >= min(ENOUGH, top):
                break
    if len(pools) == had:
        return pools, report, era, ""
    few = f"only {had} deck{'s have' if had != 1 else ' has'}" if had else "no deck has"
    note = (
        f"{few[0].upper()}{few[1:]} {min_lists}+ lists since the format last changed ({era}), so these go back "
        f"{'to ' + best if best else 'as far as the data does'}. Lists with cards banned since are left out."
    )
    return pools, report, best, note


def load_pools(prof, data_dir, index, since=None, top=10, min_lists=3, pool_file=None, legal_only=False):
    """
    Returns (pools, report). pools: {key: {'share', 'lists': [{id, cards, commander, ident}]}}
    sorted by share. report: counts of decks used and skipped, by reason.
    """
    skipped = collections.Counter()
    share, shares_of = None, ""
    if pool_file:
        with open(pool_file, encoding="utf-8") as fh:
            groups = {k: [dict(d) for d in v] for k, v in json.load(fh).items()}
    else:
        pool = pooled.load(data_dir, prof["name"], since or "")
        skipped.update({k: n for k, n in pool.notes.items() if k.startswith("unreadable")})
        groups = collections.defaultdict(list)
        for x in pool.lists:
            if not x.name:
                skipped["no commander recorded" if prof["commander"] else "no archetype name"] += 1
                continue
            if prof["commander"] and " + " in x.name:
                skipped["no single commander (partners are not modelled)"] += 1
                continue
            if not x.main:
                continue
            cards = [n for n, k in x.main.items() for _ in range(int(k)) if not (prof["commander"] and n == x.name)]
            groups[x.name].append({"id": x.url, "cards": cards, "commander": x.name if prof["commander"] else None})
        recent = pooled.now(pool)  # who you'd meet today, which is what the page's own field starts from
        if recent:
            share = recent["share"]
            shares_of = f"the {recent['n']:,} {recent['of']} since {recent['since']}"
        else:
            decks, of = pooled.field(pool)
            share = {k: 100 * n / sum(decks.values()) for k, n in decks.items()}
            shares_of = f"the {sum(decks.values()):,} {of} on file"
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
            if legal_only and any(not _legal(index, prof, n) for n in {*resolved, lst.get("commander")} - {None}):
                skipped["a card that is no longer legal"] += 1
                continue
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
    if share is None:  # a pool file: all there is to go on is how many lists each deck has in it
        share = {k: 100 * len(v) / total for k, v in groups.items()} if total else {}
    ranked = sorted(pools.items(), key=lambda kv: (-share.get(kv[0], 0), -kv[1]["count"], kv[0]))[:top]
    kept = sum(v["count"] for _, v in ranked)
    out = {k: dict(v, share=round(share.get(k, 0), 1)) for k, v in ranked}
    report = {"lists_read": total, "lists_in_pools": kept, "pools": len(out), "skipped": dict(skipped),
              "shares_of": shares_of}  # fmt: skip
    return out, report
