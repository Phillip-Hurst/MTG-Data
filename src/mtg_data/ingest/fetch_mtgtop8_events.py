#!/usr/bin/env python3
"""
fetch_mtgtop8_events.py - pull every event in an mtgtop8 metagame window,
with standings and full decklists.

Built for Duel Commander, where the paper scene (France, Italy, Czechia) lives
on mtgtop8 rather than melee, and the format page's commander meta-share is
the only aggregate. This pulls the events behind that share so placings and
lists are on disk, not just percentages.

Writes to the format's data folder (MTG_DATA_DIR, else the workspace manifest):
  mtgtop8_<slug>_events.json      one entry per event: name, date, players,
                                  url, decks[{rank, player, label, d_id,
                                  commanders, mainboard}]
  mtgtop8_<slug>_standings.csv    one row per deck, flat, for spreadsheets

Usage
  python mtg.py fetch-mtgtop8-events --format "Duel Commander"             # meta 130
  python mtg.py fetch-mtgtop8-events --format "Duel Commander" --meta 209  # 6 months
  python mtg.py fetch-mtgtop8-events --format "Duel Commander" --since 2026-08-15

Re-running merges by event id, so it accumulates, and fetches only events that
aren't on file yet. Standard library only.
"""

import argparse
import csv
import html as _html
import os
import re
import sys
import time
from datetime import datetime

from mtg_data.core import events as event_index
from mtg_data.core import store
from mtg_data.core.paths import resolve_data_dir, resolve_output_dir
from mtg_data.ingest.build_mtgtop8_baseline import (
    BASE,
    COMMANDER_CODES,
    FORMAT_CODES,
    FORMAT_META,
    fetch,
    parse_decklist,
)
from mtg_data.ingest.run_notes import append_run_note

SOURCE = "mtgtop8"  # what scrape_status.json calls it
EVENT_ROW_RE = re.compile(
    r'href=event\?e=(\d+)&(?:amp;)?f=(\w+)>([^<]+)</a>.*?class=S12>([\d/]+)<', re.S)
DECK_ROW_RE = re.compile(
    r'<div[^>]*class=S14>([^<]{1,12})</div>\s*'                 # rank
    r'<div[^>]*>.*?</div>\s*'                                   # thumbnail
    r'<div style="flex:1;">\s*<div[^>]*><a href=\?e=\d+&(?:amp;)?d=(\d+)&(?:amp;)?f=\w+>([^<]+)</a>'
    r'.*?class=player href=search\?player=[^>]*>([^<]*)</a>',
    re.S)


def slugify(s):
    return re.sub(r"[^a-z0-9]+", "-", s.lower()).strip("-")


def parse_date(d):
    for fmt in ("%d/%m/%y", "%d/%m/%Y"):
        try:
            return datetime.strptime(d, fmt)
        except ValueError:
            pass
    return None


TABLE_RE = re.compile(r"LAST 20 EVENTS|Events \d+ to \d+")
FIRST_PAGES = {"cEDH": 3}  # how many pages a first fill reads. Commander has no other source; the rest have MTGO too
MOST_PAGES = 5


def list_events(code, meta, known=(), delay=0.7):
    """(the page's address, its events, newest first). Twenty to a page, and it goes back page by page to the ones in
    known (ids on file). Through 4.3.2 it read the first alone, and a week without an update lost whatever had dropped
    off it."""
    url = f"{BASE}/format?f={code}" + (f"&meta={meta}" if meta else "")
    out, seen = [], set()
    for n in range(1, (MOST_PAGES if known else FIRST_PAGES.get(code, 1)) + 1):
        if n > 1:
            time.sleep(delay)
        page = fetch(url + (f"&cp={n}" if n > 1 else "")) or ""
        # The table of everything in the window. The "LAST MAJOR EVENTS" table above it repeats the top few.
        at = TABLE_RE.search(page)
        rows = [r for r in EVENT_ROW_RE.findall(page[at.start():] if at else page) if r[0] not in seen]
        if n > 1 and not at:
            break
        for e_id, _f, name, d in rows:
            if e_id in seen:
                continue
            seen.add(e_id)
            out.append({"e_id": e_id, "name": _html.unescape(name).strip(),
                        "date_raw": d, "date": (parse_date(d) or datetime.min).strftime("%Y-%m-%d")})
        if not rows or any(r[0] in known for r in rows):
            break
    return url, out


def parse_event(page):
    players = None
    m = re.search(r"(\d+)\s+players", page)
    if m:
        players = int(m.group(1))
    decks, seen = [], set()
    for rank, d_id, label, player in DECK_ROW_RE.findall(page):
        if d_id in seen:
            continue
        seen.add(d_id)
        decks.append({"rank": rank.strip(), "d_id": d_id,
                      "label": _html.unescape(label).strip(),
                      "player": _html.unescape(player).strip()})
    return players, decks


def whole(d):
    """Is a list on file all there? One read before 4.2.0 has no sideboard: it was thrown away."""
    return bool(d.get("mainboard")) and ("commanders" in d or "sideboard" in d)


def main():
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[1])
    ap.add_argument("--format", default=os.environ.get("MTG_FORMAT", "Duel Commander"))
    ap.add_argument("--meta", default=None)
    ap.add_argument("--since", default=None, help="YYYY-MM-DD; drop events before this")
    ap.add_argument("--until", default=None, help="YYYY-MM-DD; drop events after this")
    ap.add_argument("--no-lists", action="store_true", help="standings only, skip decklists")
    ap.add_argument("--delay", type=float, default=0.7)
    ap.add_argument("--max-events", type=int, default=0, help="only the newest N events not on file yet")
    ap.add_argument("--refresh", action="store_true", help="pull events that are already on file again")
    args = ap.parse_args()

    code = FORMAT_CODES.get(args.format)
    if not code:
        sys.exit(f"No mtgtop8 code for {args.format!r}. Known: {', '.join(FORMAT_CODES)}")
    meta = args.meta or FORMAT_META.get(args.format)
    slug = slugify(args.format)

    data_dir = resolve_data_dir(args.format)
    store_path = os.path.join(data_dir, f"mtgtop8_{slug}_events.json")
    known = {e["e_id"]: e for e in store.read(store_path, [])}
    src, events = list_events(code, meta, known)
    print(f"{args.format}: {len(events)} event(s) listed at {src}")
    if not events:
        event_index.note_status(data_dir, SOURCE, False, "it listed no events: it's down, or its layout has changed", 0)
    if args.since:
        events = [e for e in events if e["date"] >= args.since]
        print(f"  {len(events)} on or after {args.since}")
    if args.until:
        events = [e for e in events if e["date"] <= args.until]
        print(f"  {len(events)} on or before {args.until}")
    if not events:
        sys.exit("mtgtop8 listed nothing. It's down, or its layout has changed. Nothing written.")

    if not args.refresh:  # an event's lists don't change once they're up: only fetch what's missing
        have = {
            k for k, e in known.items()
            if e.get("decks") and (args.no_lists or all(whole(d) for d in e["decks"]))
        }  # fmt: skip
        new = [e for e in events if e["e_id"] not in have]
        if len(new) < len(events):
            print(f"  {len(events) - len(new)} already on file")
        if not new:
            print("Nothing new.")
            event_index.note_status(data_dir, SOURCE, True, f"nothing new, {len(known)} event(s) on file", 0)
            return 0
        events = new
    if args.max_events:
        events = events[: args.max_events]

    n_decks = n_lists = n_short = 0
    listed, events = events, []
    for ev in listed:
        ev_url = f"{BASE}/event?e={ev['e_id']}&f={code}"
        page = fetch(ev_url) or ""
        time.sleep(args.delay)
        players, decks = parse_event(page)
        had = {d["d_id"]: d for d in (known.get(ev["e_id"]) or {}).get("decks", [])}
        if len(decks) < len(had):  # the site's down or half up, and what's on file came from the same page
            print(f"  ! {ev['date']} {ev['name']}: its page shows {len(decks)} of {len(had)}. The copy on file stays")
            continue
        if not decks:
            print(f"  ! {ev['date']} {ev['name']}: no deck rows parsed")
        if not args.no_lists:
            for d in decks:
                txt = fetch(f"{BASE}/mtgo?d={d['d_id']}")
                time.sleep(args.delay)
                parsed = parse_decklist(txt or "", keep_commanders=code in COMMANDER_CODES)
                if not parsed["mainboard"]:  # nothing came, or a page that says it's busy
                    d.update({k: v for k, v in had.get(d["d_id"], {}).items() if k not in d})
                    n_short += not d.get("mainboard")
                    continue
                d.update(parsed)  # mainboard, and the sideboard or the commanders
                n_lists += 1
        n_decks += len(decks)
        ev.update({"url": ev_url, "players": players or (known.get(ev["e_id"]) or {}).get("players"), "decks": decks,
                   "source": "mtgtop8.com", "meta": meta, "format": args.format})
        known[ev["e_id"]] = ev
        events.append(ev)
        print(f"  {ev['date']}  {ev['name'][:48]:48s} players={players}  decks={len(decks)}")

    merged = sorted(known.values(), key=lambda e: e["date"], reverse=True)
    store.write(store_path, merged, indent=2)

    csv_path = os.path.join(data_dir, f"mtgtop8_{slug}_standings.csv")
    with open(csv_path, "w", encoding="utf-8", newline="") as f:
        w = csv.writer(f)
        w.writerow(["event_id", "event", "date", "players", "rank", "player",
                    "deck", "commanders", "deck_id", "deck_url"])
        for ev in merged:
            for d in ev["decks"]:
                w.writerow([ev["e_id"], ev["name"], ev["date"], ev.get("players"),
                            d["rank"], d["player"], d["label"],
                            " + ".join(d.get("commanders", [])), d["d_id"],
                            f"{BASE}/event?e={ev['e_id']}&d={d['d_id']}&f={code}"])

    if n_decks:
        from collections import Counter

        def name(d):
            return " + ".join(d["commanders"]) if d.get("commanders") else d["label"]
        seen = Counter(name(d) for e in events for d in e["decks"]).most_common()
        append_run_note(
            os.path.join(resolve_output_dir(args.format), f"mtgtop8_{slug}_event_log.md"),
            title=f"mtgtop8 event log: {args.format}",
            intro=(f"{args.format} events from mtgtop8 with standings and lists, "
                   f"appended by `python mtg.py fetch-mtgtop8-events` (meta={meta}). "
                   f"Data: mtgtop8_{slug}_events.json and _standings.csv in the "
                   "scrapes folder. A re-run that refetches an event counts its "
                   "decks again here; the JSON merges by event id."),
            fmt=args.format, run_date=datetime.now(), events=events, decks=seen)

    gap = f"{n_short} list(s) on mtgtop8 wouldn't load" if n_short else None  # the next run asks for them again
    what = f"{len(events)} new event(s), {len(merged)} on file"
    if not n_decks:
        what = f"none of {len(listed)} event page(s) gave a deck"
    event_index.note_status(data_dir, SOURCE, bool(n_decks), what, len(events), gap=gap)
    print(f"\nDone. {len(events)} event(s), {n_decks} deck(s), {n_lists} list(s) this run; "
          f"{len(merged)} event(s) on file.")
    print(f"  {store_path}\n  {csv_path}")
    return 0 if n_decks else 1


if __name__ == "__main__":
    sys.exit(main())
