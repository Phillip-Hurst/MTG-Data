"""
data-check: do the tools agree with each other, format by format?

    python mtg.py data-check

`status` says whether the data is fresh. This says whether everything that reads it is reading the same thing: the
Format page, the written reports, the card report, the lists on file, the last snapshot, and the play ledger's names.

Exit codes: 0 they agree, 1 two of them don't, 2 something was made before the data it describes.
"""

import argparse
import collections
import datetime as dt
import glob
import json
import os
import sys

from mtg_data.analyze import card_signal, format_view
from mtg_data.analyze import pool as pools
from mtg_data.core import cardnames, store
from mtg_data.core.paths import find_workspace
from mtg_data.core.stats import normalize, spelling
from mtg_data.ingest.refresh import folders
from mtg_data.quality.status import MARK

LEDGER = "play_log.jsonl"


def _stored(data_dir, since):
    """Every different list on file since a date, counted straight from the files: {site: how many}."""
    out, seen = collections.Counter(), set()
    for path in glob.glob(os.path.join(data_dir, "mtgo_*latest.json")) + glob.glob(os.path.join(data_dir, "mtgtop8_*_events.json")):
        site = "mtgtop8" if os.path.basename(path).startswith("mtgtop8") else "mtgo"
        for ev in store.read(path, []):
            if (ev.get("date") or "") >= since:
                for d in map(cardnames.deck, ev.get("decks", [])):
                    this = (site, ev.get("url"), d.get("url") or d.get("d_id"), str(sorted((d.get("mainboard") or {}).items())))
                    out[site] += this not in seen
                    seen.add(this)
    return out


def _records(data_dir, since):
    """Decided matches in MTGO's records, counted straight from the files: wins in the events that publish everybody."""
    won = 0
    for path in glob.glob(os.path.join(data_dir, "mtgo_*challenge_latest.json")):
        for ev in store.read(path, []):
            decks = [d for d in ev.get("decks", []) if d.get("wins") is not None and d.get("losses") is not None]
            size = int(ev["players"]) if str(ev.get("players") or "").isdigit() else 0
            if "bracket" in ev and size and len(decks) >= pools.WHOLE * size and ev["date"] >= since:
                won += sum(int(d["wins"]) for d in decks)
    return won


def _counted_twice(pool):
    """[(event, event)] in the pool that are one event: nine in ten of the smaller one's players are in the other, and half
    of them with the same cards. Told by who played what, whatever the two are called and dated, because that's how it goes
    wrong: mtgo.com moves a Challenge to another address and mtgtop8 types some in twice."""
    who = collections.defaultdict(dict)
    for x in pool.lists:
        if x.player:
            who[x.event_url][x.player.strip().lower()] = x.main
    rows = sorted((len(p), url, p) for url, p in who.items() if len(p) >= 8)
    out = []
    for i, (n, url, mine) in enumerate(rows):
        for _n, other, theirs in rows[i + 1:]:
            both = mine.keys() & theirs.keys()
            if len(both) >= 0.9 * n and 2 * sum(mine[p] == theirs[p] for p in both) >= n:
                out.append((url, other))
    return out


def one_format(fmt, data_dir, notes_dir):
    """[(state, text)] for one format."""
    out = []
    page = format_view.build(fmt, data_dir)
    view, pool = format_view.report(fmt, data_dir)
    since = page["window"]["since"]
    t = page["totals"]

    # the page and the reports
    mine, theirs = ({r["name"]: (r["wins"], r["losses"], r["share"]) for r in v["decks"]} for v in (page, view))
    off = [d for d, r in mine.items() if theirs.get(d) != r]
    if t["matches"] != view["totals"]["matches"] or off:
        out.append(("broken", f"The Format page and the written reports differ on {len(off)} deck(s): {', '.join(off[:5])}"))
    else:
        out.append(("ok", f"The Format page and the written reports count the same {t['matches']:,} matches and {len(mine)} decks"))

    # the lists on file and the ones the pool has
    stored, sites = _stored(data_dir, since), collections.Counter(x.site for x in pool.lists)
    if sites["mtgo"] != stored["mtgo"]:
        out.append(("broken", f"{stored['mtgo']:,} MTGO lists are on file and the tools read {sites['mtgo']:,}"))
    else:
        both = stored["mtgtop8"] - sites["mtgtop8"]
        out.append(("ok", f"All {stored['mtgo']:,} MTGO lists on file are read, with {sites['mtgtop8']:,} from mtgtop8 "
                          f"({both} more are the same list on both sites) and {sites['melee']:,} from melee.gg"))  # fmt: skip
    twice = _counted_twice(pool)
    if twice:
        out.append(("broken", f"{len(twice)} event(s) are counted twice, first {' and '.join(twice[0])}: "
                              f"python mtg.py fetch-mtgo --format \"{fmt}\""))  # fmt: skip
    else:
        out.append(("ok", "No event is counted twice"))
    cards = len(card_signal.collect_decks(data_dir, since, fmt))
    if cards != len(pool.lists):
        out.append(("broken", f"card-signal reads {cards:,} lists and the pool has {len(pool.lists):,}"))
    else:
        out.append(("ok", f"card-signal reads the same {cards:,} lists, {sum(not x.name for x in pool.lists):,} of them unnamed"))

    # MTGO's records, counted without the pool. An unnamed deck's record has no row to go in, so the page may hold fewer.
    raw, used = _records(data_dir, since), sum(r[3] for r in pool.records)
    if used > raw or (raw and used < 0.8 * raw):
        out.append(("broken", f"MTGO's files hold {raw:,} wins and the tools count {used:,}"))
    elif raw:
        out.append(("ok", f"MTGO's files hold {raw:,} wins; {used:,} count, and the other {raw - used:,} are by decks with no name"))

    # what was written down, against the data it describes
    newest = max(filter(None, (t["newest"], t["newest_list"])), default=None)
    paths = glob.glob(os.path.join(data_dir, "baselines", "meta_baseline_*.json"))
    snaps = [s for p in paths if "mtgtop8" not in os.path.basename(p) for s in store.read(p, {}).get("snapshots", [])]
    last = max((s for s in snaps if s.get("era_start") == since), key=lambda s: s["date"], default=None)
    if last and last.get("pool") != "format-page":
        out.append(("stale", f"The last snapshot, {last['date']}, counted melee.gg alone ({last.get('total_players_with_deck')} players): "
                             "python mtg.py build-baseline --label ..."))  # fmt: skip
    elif last and newest and last["date"] < newest:
        out.append(("stale", f"The last snapshot is from {last['date']}, and there's data from {newest}: python mtg.py refresh"))
    elif last:
        out.append(("ok", f"The last snapshot, {last['date']}, was taken from this pool"))

    out += _ledger(notes_dir, fmt, pool)
    return out


def _ledger(notes_dir, fmt, pool):
    """Are the decks in the play ledger called what the field's are? An opponent under another name can't be looked up."""
    path = os.path.join(notes_dir, LEDGER)
    if not os.path.exists(path):
        return []
    try:
        with open(path, encoding="utf-8") as fh:
            rows = [json.loads(line) for line in fh if line.strip()]
    except (OSError, ValueError) as e:
        return [("broken", f"{LEDGER} can't be read ({e})")]
    rows = [r for r in rows if (r.get("format") or "").lower() == fmt.lower() and (r.get("date") or "") >= pool_since(pool)]
    if not rows:
        return [("ok", "No games in the play ledger from this era yet, so nothing to compare your record with")]
    known = {spelling(x.name) for x in pool.lists if x.name}
    faced = collections.Counter(normalize(r.get("their_deck") or "") for r in rows)
    lost = [d for d in faced if d and spelling(d) not in known]
    if lost:
        return [("stale", f"{sum(faced[d] for d in lost)} of {len(rows)} ledger games are against names the field doesn't use: {', '.join(lost[:5])}")]
    return [("ok", f"All {len(rows)} ledger games from this era are against decks the field has under the same name")]


def pool_since(pool):
    return min((x.date for x in pool.lists), default="9999")


def main(argv=None):
    ap = argparse.ArgumentParser(prog="mtg data-check", description="Do the tools agree with each other?")
    ap.add_argument("--format", action="append", help="one format (repeat for more). Default: all the workspace names")
    args = ap.parse_args(argv)
    from mtg_data.ingest.refresh import tracked

    seen = []
    print(f"data-check, {dt.date.today()}, workspace {find_workspace() or 'none'}")
    for fmt in args.format or tracked():
        print(f"\n{fmt}")
        for state, text in sorted(one_format(fmt, *folders(fmt)), key=lambda r: ("broken", "stale", "ok").index(r[0])):
            print(MARK[state] + text)
            seen.append(state)
    print("\n" + ("Two tools disagree. That's a bug: they should all read analyze/pool.py." if "broken" in seen
                  else "The tools agree. The lines marked STALE describe older data." if "stale" in seen else "The tools agree."))  # fmt: skip
    return 1 if "broken" in seen else 2 if "stale" in seen else 0


if __name__ == "__main__":
    sys.exit(main())
