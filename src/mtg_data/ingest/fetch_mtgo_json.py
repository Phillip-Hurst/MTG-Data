#!/usr/bin/env python3
"""
fetch_mtgo_json.py - MTGO decklists without a browser.

mtgo.com embeds each event's full data as `window.MTGO.decklists.data = {...}`
in the server-rendered HTML, and the month listings (/decklists/YYYY/MM) carry
plain anchors. So a stdlib HTTP fetch gets every list, card, wins count and
the command zone, with no browser to install or time out. `fetch-mtgo` runs
this first for every format and only opens a browser when it comes back with
nothing. Events already on file are skipped.

Writes the stores everything downstream reads:
  mtgo_<tag>5-0_latest.json        leagues
  mtgo_<tag>challenge_latest.json  challenges / qualifiers / showcases / other
  mtgo_<tag>deck_log.csv           one row per deck

For commander formats the deck name is the command zone ("A + B"), which is
how mtgtop8 and the DC community name decks.

Usage
  python mtg.py fetch-mtgo-json --format "Duel Commander" --since 2026-08-15
  python mtg.py fetch-mtgo-json --format "Duel Commander"   # weeks_window back
  python mtg.py fetch-mtgo-json --format Standard           # the current era
"""

import argparse
import csv
import functools
import json
import os
import re
import sys
import time
import urllib.request
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta

from mtg_data.core import cardnames, store
from mtg_data.core import era as mtg_era
from mtg_data.core import events as event_index
from mtg_data.core.paths import resolve_data_dir, resolve_output_dir
from mtg_data.ingest.run_notes import append_run_note

UA = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
      "(KHTML, like Gecko) Chrome/124.0.0.0 Safari/537.36")
COMMANDER_FORMATS = {"duel-commander", "commander", "cedh"}
PASSES = ((2, 10), (2, 10), (1, 40), (1, 40))  # (goes at a page, seconds to wait for each), pass by pass
LISTING_WAITS = (60, 120, 180)  # seconds between goes at a month that wouldn't list
LOG_FIELDS = ["date", "event", "event_type", "place", "deck_name", "player", "wins", "url"]


def get(url, tries=2, timeout=45, quiet=False):
    for i in range(tries):
        try:
            req = urllib.request.Request(url, headers={"User-Agent": UA})
            with urllib.request.urlopen(req, timeout=timeout) as r:
                return r.read().decode("utf-8", errors="replace")
        except Exception as e:
            if i == tries - 1:
                if not quiet:
                    print(f"  ! {url}: {e}")
                break
            time.sleep(1.5 * (i + 1))
    return None


def month_range(since, until):
    y, m = since.year, since.month
    while (y, m) <= (until.year, until.month):
        yield y, m
        m += 1
        if m > 12:
            y, m = y + 1, 1


def default_since(fmt, slug, data_dir, today=None):
    """How far back to read. A commander format keeps weeks_window (its field is thin and barely rotates). Any other
    goes back to the start of the era, and no further than mtgo_days_window: validate-events clears older lists out
    of the store, so reading past that would fetch them again on every run."""
    today = today or datetime.now()
    try:
        with open(os.path.join(data_dir, "mtg_config.json"), encoding="utf-8") as f:
            cfg = json.load(f)
    except (OSError, ValueError):
        cfg = {}
    if slug in COMMANDER_FORMATS:
        return (today - timedelta(weeks=int(cfg.get("weeks_window", 13)))).strftime("%Y-%m-%d")
    since = (today - timedelta(days=int(cfg.get("mtgo_days_window", 45)))).strftime("%Y-%m-%d")
    try:
        return max(since, mtg_era.resolve_era(fmt)["start_str"])
    except Exception as e:  # the era narrows the window; without one the window stands
        print(f"  no era for {fmt} ({e}); reading from {since}")
        return since


def append_log(path, events):
    """Add these events' decks to the running log. It outlives the store, which is cleared era by era, so it is only
    ever added to."""
    rows, seen = [], set()
    if os.path.exists(path):
        with open(path, encoding="utf-8", newline="") as f:
            rows = list(csv.DictReader(f))
        seen = {(r.get("url") or "").lower() for r in rows}
    for ev in events:
        for d in ev["decks"]:
            if d["url"].lower() not in seen:
                seen.add(d["url"].lower())
                rows.append(dict(date=ev["date"], event=ev["name"], event_type=ev["event_type"], place=d["place"],
                                 deck_name=d["deck"], player=d["player"], wins=d.get("wins"), url=d["url"]))
    with open(path, "w", encoding="utf-8", newline="") as f:
        w = csv.DictWriter(f, fieldnames=LOG_FIELDS, extrasaction="ignore", restval="")
        w.writeheader()
        w.writerows(rows)


def listing(y, m, tries=6, today=None):
    """One month's listing page, or "" when the site wouldn't give it. For minutes at a time mtgo.com answers a listing
    with the page and none of its events. /decklists is this month's page at a second address, and often answers when
    the first doesn't."""
    today = today or datetime.now()
    urls = [f"https://www.mtgo.com/decklists/{y}/{m:02d}"]
    if (y, m) == (today.year, today.month):
        urls.append("https://www.mtgo.com/decklists")
    for attempt in range(tries):
        page = get(urls[attempt % len(urls)], timeout=20) or ""
        if f"-{y}-{m:02d}-" in page and "/decklist/" in page:
            return page
        print(f"  listing {y}-{m:02d} came back empty, asking again ({attempt + 1} of {tries})", flush=True)
        time.sleep(3 + 2 * attempt)
    return ""


def list_events(slug, since, until, months=None):
    """(events, months whose listing never came). A month that's missing isn't a quiet month: on 2026-12-24 December's
    page came back empty 6 times, the run said mtgo.com was fine, and 6 events with 140 decks were left behind."""
    out, seen, missing = [], set(), []
    for y, m in months or month_range(since, until):
        page = listing(y, m)
        if not page and (y, m, 1) != (until.year, until.month, until.day):  # a month's first day may have nothing yet
            missing.append((y, m))
        for href in re.findall(r'href="(/decklist/' + re.escape(slug) + r'-[^"]+)"', page):
            if href in seen:
                continue
            seen.add(href)
            dm = re.search(r"(\d{4}-\d{2}-\d{2})", href)
            if not dm:
                continue
            d = dm.group(1)
            if not (since.strftime("%Y-%m-%d") <= d <= until.strftime("%Y-%m-%d")):
                continue
            out.append({"url": "https://www.mtgo.com" + href, "date": d})
    return sorted(out, key=lambda e: e["date"], reverse=True), missing


# ------------------------------------------------------------------------------------------------- pages with no lists

SETTLED_DAYS = 7  # an event this old has its lists up, if it's ever going to
ASKED_DAYS = 3  # asked on this many different days before a page is left alone


def blank_path(data_dir, tag):
    return os.path.join(data_dir, f"mtgo_{tag}blank_pages.json")


def left_alone(blank):
    """The pages not worth asking for again: listed by mtgo.com, over a week old, and empty on three different days."""
    return {u for u, b in blank.items() if len(b["asked"]) >= ASKED_DAYS and b["settled"]}


def note_blank(path, blank, failed, got, today):
    """Remember which pages had no lists today, and forget the ones that have them now."""
    before = json.dumps(blank, sort_keys=True)
    for ev in got:
        blank.pop(ev["url"], None)
    for e in failed:
        b = blank.setdefault(e["url"], {"date": e["date"], "asked": []})
        if today not in b["asked"]:
            b["asked"].append(today)
        old = datetime.strptime(today, "%Y-%m-%d") - datetime.strptime(e["date"], "%Y-%m-%d")
        b["settled"] = old.days > SETTLED_DAYS
    if json.dumps(blank, sort_keys=True) != before:
        store.write(path, blank)


def event_type(name):
    n = name.lower()
    if "league" in n:
        return "5-0"
    if any(k in n for k in ("challenge", "qualifier", "showcase")):
        return "challenge"
    return "other"


def read_event(url, commander, tries=2, timeout=10):
    """One event with its decks, or None. mtgo.com often hangs on the first request for a page, or answers it with the
    event's name and none of its decks, and gives it in full a second or a few minutes later. So: short waits, ask
    twice, and let main() come back to the ones that didn't answer. Until 4.0.0 an empty answer was logged as "no
    data": 22 of 46 Standard events on 2026-12-23. On a bad evening a page takes 16 seconds, and the site gives up on
    one after 30, so the last passes wait that out."""
    for i in range(tries):
        ev = parse_event(url, get(url, tries=1, timeout=timeout, quiet=True), commander)
        if ev and ev["decks"]:
            return ev
        if i < tries - 1:
            time.sleep(1.5)
    return None


def _count(x):
    """A number from mtgo.com, which sends them as strings, or None."""
    try:
        return int(x)
    except (TypeError, ValueError):
        return None


def parse_event(url, html, commander):
    html = html or ""
    i = html.find("window.MTGO.decklists.data")
    if i < 0:
        return None
    try:
        data, _ = json.JSONDecoder().raw_decode(html[i:].split("=", 1)[1].lstrip())
    except ValueError:
        return None
    # Challenges carry final_rank, standings and winloss (Swiss and top 8 together) keyed by loginid, and the top 8 as
    # a bracket. Leagues carry a record on each list, always 5-0.
    rank = {r["loginid"]: r["rank"] for r in data.get("standings") or []}
    rank.update({r["loginid"]: r["rank"] for r in data.get("final_rank") or []})
    wl = {r["loginid"]: r for r in data.get("winloss") or []}
    decks = []
    for i, dl in enumerate(data.get("decklists", []), 1):
        main, side = {}, {}
        for c in dl.get("main_deck", []):
            n = c["card_attributes"]["card_name"]
            main[n] = main.get(n, 0) + int(c.get("qty", 1))
        for c in dl.get("sideboard_deck", []):
            n = c["card_attributes"]["card_name"]
            side[n] = side.get(n, 0) + int(c.get("qty", 1))
        main, side = cardnames.board(main), cardnames.board(side)
        cmdrs = sorted(side) if commander else []
        lid = dl.get("loginid")
        own = dl.get("wins")  # a league list's own record: {"wins": "5", "losses": "0"}, and once just "5"
        won = wl.get(lid) or (own if isinstance(own, dict) else {"wins": own})
        decks.append({
            "place": str(rank.get(lid, i)),
            "losses": _count(won.get("losses")),
            "deck": " + ".join(cmdrs) if cmdrs else "Unknown",
            "commanders": cmdrs,
            "player": dl.get("player", ""),
            "wins": _count(won.get("wins")),
            "url": f"{url}#deck_{dl.get('player', '')}",
            "mainboard": main,
            "sideboard": side,
        })
    name = data.get("name") or data.get("description") or ""
    dm = re.search(r"(\d{4}-\d{2}-\d{2})", url)
    date = (data.get("publish_date") or (data.get("starttime") or "")[:10]
            or (dm.group(1) if dm else ""))
    if rank:
        decks.sort(key=lambda d: int(d["place"]) if str(d["place"]).isdigit() else 999)
    bracket = []
    for stage in data.get("brackets") or []:
        for m in stage.get("matches") or []:
            a, b = ([*(m.get("players") or []), {}, {}])[:2]
            if a.get("player") and b.get("player") and bool(a.get("winner")) != bool(b.get("winner")):
                won, lost = (a, b) if a.get("winner") else (b, a)
                bracket.append({"winner": won["player"], "loser": lost["player"],
                                "games": [_count(won.get("wins")), _count(lost.get("wins"))]})
    return {"name": name, "url": url, "date": date, "players": _count((data.get("player_count") or {}).get("players")),
            "event_type": event_type(name), "source": "mtgo.com (embedded json)",
            "bracket": bracket, "decks": decks}


def complete(ev):
    """Does this event on file have everything the page gives? One read by the browser fetcher, or before 4.0.0, has the
    lists and not the field's size or the bracket."""
    return bool(ev.get("decks")) and (ev.get("event_type") == "5-0" or "bracket" in ev)


def merge(path, events):
    """Add events to the store at path, newest first. Returns everything in it."""
    known = {e["url"]: e for e in store.read(path, []) if isinstance(e, dict)}
    for e in known.values():
        for d in e.get("decks", []):
            cardnames.deck(d)
    known.update({e["url"]: e for e in events})
    merged = sorted(known.values(), key=lambda e: e.get("date", ""), reverse=True)
    if events or not os.path.exists(path):
        store.write(path, merged)
    return merged


def _months(months):
    return ", ".join(f"{y}-{m:02d}" for y, m in months)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--format", default=os.environ.get("MTG_FORMAT", "Standard"))
    ap.add_argument("--since", default=None,
                    help="YYYY-MM-DD (default: the era start, or weeks_window back for a commander format)")
    ap.add_argument("--until", default=None, help="YYYY-MM-DD (default today)")
    ap.add_argument("--delay", type=float, default=0.4, help="seconds each reader waits between pages")
    ap.add_argument("--workers", type=int, default=4, help="pages read at once, up to 6")
    ap.add_argument("--refetch", action="store_true", help="re-pull events already on file")
    args = ap.parse_args()

    data_dir = resolve_data_dir(args.format)
    slug = re.sub(r"[^a-z0-9]+", "-", args.format.lower()).strip("-")
    tag = "" if slug == "standard" else slug.replace("-", "_") + "_"
    args.since = args.since or default_since(args.format, slug, data_dir)
    since = datetime.strptime(args.since, "%Y-%m-%d")
    until = datetime.strptime(args.until, "%Y-%m-%d") if args.until else datetime.now()

    events, missing = list_events(slug, since, until)
    print(f"{args.format}: {len(events)} MTGO event(s) {args.since} .. {until:%Y-%m-%d}")
    if not events:
        event_index.note_status(data_dir, "mtgo.com", False, f"no {args.format} events listed since {args.since}", 0)
        sys.exit("Nothing listed. Check the format slug against mtgo.com/decklists.")

    p5 = os.path.join(data_dir, f"mtgo_{tag}5-0_latest.json")
    pc = os.path.join(data_dir, f"mtgo_{tag}challenge_latest.json")
    have = {e["url"] for p in (p5, pc) for e in store.read(p, []) if not args.refetch and complete(e)}
    blank = {} if args.refetch else store.read(blank_path(data_dir, tag), {})
    skip = left_alone(blank)
    todo = [e for e in events if e["url"] not in have and e["url"] not in skip]
    never = sum(e["url"] in skip for e in events)
    print(f"  {len(events) - len(todo) - never} already on file, {len(todo)} to fetch"
          + (f", {never} left alone (mtgo.com never put lists on them; --refetch asks again)" if never else ""))

    def read_one(e, tries, timeout):
        ev = read_event(e["url"], slug in COMMANDER_FORMATS, tries, timeout)
        time.sleep(args.delay)
        return e, ev

    got, unread, unsaved = [], [], []

    def save():  # as we go, so a killed run keeps what it fetched
        for path, leagues in ((p5, True), (pc, False)):
            merge(path, [ev for ev in unsaved if (ev["event_type"] == "5-0") is leagues])
        unsaved.clear()

    # A few pages at a time, like a browser with a few tabs, then back to the ones that came up empty: by then the site
    # has often built them.
    with ThreadPoolExecutor(max_workers=max(1, min(6, args.workers))) as pages:
        def read_all(todo):
            for again, (tries, timeout) in enumerate(PASSES):
                if again and todo:
                    print(f"  {len(todo)} came back empty: asking again", flush=True)
                failed = []
                for e, ev in pages.map(functools.partial(read_one, tries=tries, timeout=timeout), todo):
                    if not ev:
                        failed.append(e)
                        continue
                    got.append(ev)
                    unsaved.append(ev)
                    if len(unsaved) >= 8:
                        save()
                    print(f"  {ev['date']}  {ev['name'][:34]:34s} {len(ev['decks'])} deck(s)", flush=True)
                todo = failed
            unread.extend(todo)

        try:
            read_all(todo)
            for wait in LISTING_WAITS:  # a listing that failed while the events were read has often come back by now
                if not missing:
                    break
                print(f"  no listing for {_months(missing)} yet: waiting {wait}s", flush=True)
                time.sleep(wait)
                late, missing = list_events(slug, since, until, months=missing)
                late = [e for e in late if e["url"] not in have and e["url"] not in skip]
                if late:
                    print(f"  {len(late)} more to fetch")
                    read_all(late)
        finally:
            pages.shutdown(wait=False, cancel_futures=True)
            save()
    failed = unread
    note_blank(blank_path(data_dir, tag), blank, failed, got, f"{datetime.now():%Y-%m-%d}")
    m5, mc = merge(p5, []), merge(pc, [])

    append_log(os.path.join(data_dir, f"mtgo_{tag}deck_log.csv"), got)

    n = sum(len(e["decks"]) for e in got)
    if got:
        seen = Counter(d["deck"] for e in got for d in e["decks"]).most_common()
        append_run_note(
            os.path.join(resolve_output_dir(args.format), f"mtgo_{tag}deck_log.md"),
            title=f"MTGO deck log: {args.format}",
            intro=(f"MTGO {args.format} 5-0 league lists and Challenge finishers, "
                   "appended by `python mtg.py fetch-mtgo-json` on every run that "
                   f"adds events. Data: mtgo_{tag}5-0_latest.json and "
                   f"mtgo_{tag}challenge_latest.json in the scrapes folder."),
            fmt=args.format, run_date=datetime.now(), events=got, decks=seen)
    print(f"\nDone. {len(got)} event(s), {n} deck(s) this run. "
          f"On file: {len(m5)} league(s), {len(mc)} other event(s).")
    ok = bool(got or have)
    what = f"{len(got)} new event(s), {len(m5) + len(mc)} on file" if ok else "no event could be read"
    gaps = [f"mtgo.com wouldn't list {_months(missing)}, so newer events may be missing"] if missing else []
    late = sum(e["date"] < f"{datetime.now():%Y-%m-%d}" and e["url"] not in left_alone(blank) for e in failed)
    if late:  # today's may not be up yet
        gaps.append(f"{late} event(s) mtgo.com lists wouldn't load")
    gap = "; ".join(gaps) or None
    event_index.note_status(data_dir, "mtgo.com", ok, what, len(got), gap=gap)
    if gap:
        print(f"  ! {gap}. Run it again in an hour or so.")
    if failed:
        asked = sum(tries for tries, _wait in PASSES)
        print(f"  {len(failed)} event(s) had no decks on the page after {asked} tries; the next run asks again:")
        for e in failed[:10]:
            print(f"    {e['url']}")
        if len(failed) > 10:
            print(f"    and {len(failed) - 10} more")
    return 0 if (got or have) else 1


if __name__ == "__main__":
    sys.exit(main())
