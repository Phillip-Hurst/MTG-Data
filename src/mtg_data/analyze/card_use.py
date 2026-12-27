"""
Which cards the format plays, maindeck and sideboard, and which way each is going.

    python mtg.py card-use --format Standard                  the 40 most-played cards
    python mtg.py card-use --format Standard --sort rising    what's being picked up
    python mtg.py card-use --format Standard --card "Fatal Push"

Read this before building a sideboard, or before deciding what a new deck has to beat. It counts every list in the pool
(analyze/pool.py): MTGO, mtgtop8 and melee.gg, mostly lists that did well. MTGO's league lists are left out, since it
picks those to differ from each other. The change column compares the last two weeks with the weeks before them, and
stays empty until both have enough lists to compare.

card-signal asks a different question, which cards win more than their deck does, and reads MTGO alone.
"""

import argparse
import collections
import datetime as dt
import json
import os
import sys

from mtg_data.analyze import pool as pools
from mtg_data.core import era
from mtg_data.core.paths import ROOT_DIR, resolve_data_dir
from mtg_data.core.stats import only_colours
from mtg_data.ingest import build_card_pool
from mtg_data.sim import formats

FLOOR = 2.0  # % of lists: a card under it, main and side together, isn't listed
KINDS = ("Creature", "Planeswalker", "Instant", "Sorcery", "Artifact", "Enchantment", "Battle", "Land")


def kind(type_line):
    """The one type to file a card under: an artifact creature is a creature."""
    return next((k for k in KINDS if k in (type_line or "")), "")


def table(fmt, pool, data_dir=None, today=None):
    """{lists, recent, before, cards: [{card, kind, mv, main, side, either, copies, change, decks}]}, most-played first.
    main, side and either are % of lists; change is either's move in points over the last two weeks, or None. Some sites
    have a deck's maindeck and not its sideboard: that list counts for main, and says nothing about the rest."""
    data_dir = data_dir or resolve_data_dir(fmt, ROOT_DIR)
    attrs = build_card_pool.load_attributes(fmt, data_dir)
    lists = pools.countable([x for x in pool.lists if x.main])
    newest = max((x.date for x in lists), default=None)
    line = (dt.date.fromisoformat(newest) - dt.timedelta(days=pools.RECENT - 1)).isoformat() if newest else ""
    whole = lists if pools.is_commander(fmt) else [x for x in lists if x.side] or lists
    recent = sum(x.date >= line for x in whole)
    before = len(whole) - recent
    seen = collections.defaultdict(collections.Counter)
    homes = collections.defaultdict(collections.Counter)  # card -> how many of each deck's lists play it
    named = collections.Counter(x.name for x in whole if x.name and not only_colours(x.name))
    for x in lists:
        for card in _fronts(x.main).keys() - pools.BASICS:
            seen[card]["main"] += 1
    for x in whole:
        main, side = _fronts(x.main), _fronts(x.side)
        for card in main.keys() | side.keys():
            if card in pools.BASICS:
                continue
            c = seen[card]
            c["side"] += card in side
            c["both"] += 1
            c["recent"] += x.date >= line
            c["copies"] += main.get(card, 0) + side.get(card, 0)
            if x.name in named:
                homes[card][x.name] += 1
    out, n = [], len(lists)
    for card, c in seen.items():
        either = 100 * c["both"] / len(whole)
        if either < FLOOR:
            continue
        a = attrs.get(card.lower()) or {}
        change = None
        if min(recent, before) >= pools.ENOUGH:
            change = round(100 * c["recent"] / recent - 100 * (c["both"] - c["recent"]) / before, 1)
        # the decks it belongs to: most of its lists, and how much of that deck plays it
        decks = [dict(name=d, plays=round(100 * k / named[d])) for d, k in homes[card].most_common(4)]
        main, side = round(100 * c["main"] / n, 1), round(100 * c["side"] / len(whole), 1)
        copies = round(c["copies"] / c["both"], 1)
        out.append(dict(card=card, kind=kind(a.get("type_line")), mv=a.get("cmc"), main=main, side=side,
                        either=round(either, 1), copies=copies, change=change, decks=decks))  # fmt: skip
    out.sort(key=lambda r: (-r["either"], r["card"]))
    return dict(lists=n, whole=len(whole), recent=recent, before=before, since=line, newest=newest, cards=out)


def _fronts(board):
    out = collections.Counter()
    for card, k in (board or {}).items():
        out[pools.front(card)] += int(k)
    return out


def main(argv=None):
    from mtg_data.analyze import format_view

    p = argparse.ArgumentParser(prog="mtg card-use", description=__doc__.split("\n\n")[0],
                                formatter_class=argparse.RawDescriptionHelpFormatter)  # fmt: skip
    p.add_argument("--format", default=os.environ.get("MTG_FORMAT", "Standard"))
    p.add_argument("--since", default="era", help="era (default), last (this era and the one before), month or a date")
    p.add_argument("--sort", choices=("played", "main", "side", "rising", "falling"), default="played")
    p.add_argument("--card", help="one card, by name or the start of it")
    p.add_argument("--top", type=int, default=40)
    p.add_argument("--json", action="store_true")
    a = p.parse_args(argv)
    if formats.profile(a.format) is None:
        p.error(f"no format called {a.format!r}. Known: {', '.join(formats.known())}")
    if a.since not in ("era", "last", "month") and era.parse_date(a.since) is None:
        p.error(f"--since takes era, last, month or a date like 2026-11-10, not {a.since!r}")
    got = table(a.format, format_view.read(a.format, since=a.since))
    rows = got["cards"]
    if a.card:
        rows = [r for r in rows if r["card"].lower().startswith(a.card.lower())]
    by = {"main": lambda r: -r["main"], "side": lambda r: -r["side"], "rising": lambda r: -(r["change"] or 0),
          "falling": lambda r: r["change"] or 0, "played": lambda r: -r["either"]}[a.sort]  # fmt: skip
    rows = sorted(rows, key=by)[: a.top]
    if a.json:
        print(json.dumps(dict(got, cards=rows), ensure_ascii=False))
        return 0 if rows else 1
    if not rows:
        none = f"No card like that in 2% of {a.format}'s lists." if a.card else f"No {a.format} lists in that window."
        print(none, file=sys.stderr)
        return 1
    print(f"{a.format}: {got['lists']:,} lists to {got['newest']}, {got['recent']:,} of them since {got['since']}\n")
    print(f"  {'card':<36}{'main':>7}{'side':>7}{'copies':>8}{'2 weeks':>9}  most in")
    for r in rows:
        move = f"{r['change']:+.0f}" if r["change"] is not None else ""
        where = ", ".join(f"{d['name']} ({d['plays']}%)" for d in r["decks"][:2])
        print(f"  {r['card'][:35]:<36}{r['main']:>6.0f}%{r['side']:>6.0f}%{r['copies']:>8}{move:>9}  {where}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
