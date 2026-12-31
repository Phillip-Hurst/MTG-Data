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
  python mtg.py fetch-mtgo-json --format "Duel Commander"   # this era and the one before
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
from mtg_data.core.paths import PHONE, load_config, resolve_data_dir, resolve_output_dir
from mtg_data.ingest.run_notes import append_run_note

UA = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
      "(KHTML, like Gecko) Chrome/124.0.0.0 Safari/537.36")
COMMANDER_FORMATS = {"duel-commander", "commander", "cedh"}
# Seconds to wait for a page, pass by pass, each page asked once a pass. On 2026-12-31 most pages with their lists came
# in 1 second and a few in 11 to 22, and most empty ones came as fast. Waits of 4, 14 and 35 seconds got 3, 2 and 2
# pages in the same time, so there's some of each: short ones cost little, and long ones get the slow pages.
PASSES = (4, 14, 4, 14, 4, 40)
APART = 10  # seconds from the start of one pass to the next, for the site to build what was empty
FEW, MANY = 0.04, 20  # with a time limit, two passes in a row that got under this share of this many or more end it
LEAGUE_DAYS = 2  # a league's page is read until it's been read this long after its day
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


def default_since(fmt, data_dir, today=None):
    """How far back to read: era.reach, so the page has the era before this one to show as well. An event on file isn't
    read again, so only a format's first run takes the time."""
    mtg_era.DATA_DIR = data_dir
    return mtg_era.reach(fmt, int(load_config(data_dir)["weeks_window"]), today)


def append_log(path, events):
    """Add these events' decks to the running log. It outlives the store, which is cleared era by era, so it is only
    ever added to."""
    rows, seen = [], set()
    if os.path.exists(path):
        with open(path, encoding="utf-8", newline="") as f:
            rows = list(csv.DictReader(f))
        for r in rows:  # the browser fallback wrote its rows without the wins, so each address sat one column early
            if not r.get("url") and str(r.get("wins") or "").startswith("http"):
                r["url"], r["wins"] = r["wins"], ""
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


def list_events(slug, since, until, months=None, keep=None):
    """(events, months whose listing never came). A month that's missing isn't a quiet month: on 2026-12-24 December's
    page came back empty 6 times, the run said mtgo.com was fine, and 6 events with 140 decks were left behind.
    keep: a file for the listings of months that are over, which are asked for until two days' answers agree: a page can
    come half built. On 2026-12-26 a run spent six minutes on September to November, got none of them, and said newer
    events may be missing. So the months are asked for side by side, one that's on file gets two goes and not six, and
    one that came today isn't asked for again until tomorrow, when its answer can settle it."""
    out, seen, missing = [], set(), []
    kept = store.read(keep, {}) if keep else {}
    today, wanted = f"{datetime.now():%Y-%m-%d}", list(months or month_range(since, until))
    known = {}
    for y, m in wanted:
        had = kept.get(f"{y}-{m:02d}")
        if not (isinstance(had, dict) and {"events", "sure", "day"} <= had.keys()):  # none yet, or another version's
            had = dict(events=[], sure=False, day="")
        known[y, m] = had
    ask = [ym for ym, had in known.items() if not had["sure"] and had["day"] != today]
    with ThreadPoolExecutor(max_workers=4) as pool:
        pages = {ym: pool.submit(listing, *ym, tries=2 if known[ym]["events"] else 6) for ym in ask}
    for y, m in wanted:
        had = known[y, m]
        hrefs = had["events"]
        if (y, m) in pages:
            page = pages[y, m].result()
            # A month's first day may have nothing yet.
            if not page and (y, m, 1) != (until.year, until.month, until.day):
                missing.append((y, m))
            found = re.findall(r'href="(/decklist/' + re.escape(slug) + r'-[^"]+)"', page)
            over = datetime(y + m // 12, m % 12 + 1, 1) + timedelta(days=SETTLED_DAYS)
            now, before = ({event_key(h): h for h in hs} for hs in (found, hrefs))
            hrefs = sorted({**before, **now}.values())  # one moved to another day is at its new address
            if keep and found and min(until, datetime.now()) >= over:
                sure = now.keys() == before.keys()
                kept[f"{y}-{m:02d}"] = dict(events=hrefs, sure=sure, day=today)
                store.write(keep, kept)
        for href in hrefs:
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
ASKED_DAYS = 3  # asked on this many different days before a page is asked for once a week


def blank_path(data_dir, tag):
    return os.path.join(data_dir, f"mtgo_{tag}blank_pages.json")


def left_alone(blank, today):
    """The pages not worth asking for today: listed by mtgo.com, over a week old, empty on three different days, and
    asked for in the last week."""
    recent = _later(today, -6)
    done = (u for u, b in blank.items() if len(b["asked"]) >= ASKED_DAYS and b["settled"] and max(b["asked"]) >= recent)
    return set(done)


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
    event's name and none of its decks, and gives it in full a second or a few minutes later. So: short waits, and let
    main() come back to the ones that didn't answer. Until 4.0.0 an empty answer was logged as "no data": 22 of 46
    Standard events on 2026-12-23. On a bad evening a page takes 16 seconds, and the site gives up on one after 30, so
    the last pass waits that out."""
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
    lists and not the field's size or the bracket. The page itself sometimes comes without the size: two of the nine
    Challenges read on 2026-12-26 did, and gave it another day. Without it nobody's Swiss rounds count. And a league's
    page keeps growing after its day: the one for 2026-12-07 had 8 lists that afternoon and has 10 now."""
    if not ev.get("decks") or not ev.get("date"):
        return False
    if ev.get("event_type") == "5-0":
        return ev.get("read", "") >= _later(ev["date"], LEAGUE_DAYS)
    return "bracket" in ev and bool(ev.get("players"))


def _later(day, days):
    return f"{datetime.strptime(day, '%Y-%m-%d') + timedelta(days=days):%Y-%m-%d}"


def event_key(url):
    """What tells one event from another. A Challenge's address is its date and its own number, and mtgo.com changes the
    date: first the day it was posted, later the day it was played. Until 4.2.0 the address was the event, and three of
    December's Challenges were on file and counted twice. A league keeps one number all season, and each day of it is an
    event."""
    m = re.search(r"\d{4}-\d\d-\d\d(\d+)$", url or "")
    return m.group(1) if m and "-league-" not in url else url


def _instead(new, old):
    """Is this copy of an event the one to keep? The fuller one is, since a page can come half built: by any list for a
    league, and by a tenth of them for a Challenge, where one list short with everyone's record beats one without. Then
    the one that has everything, then the one under the day it was played, then the later."""
    a, b = (sum(bool(isinstance(d, dict) and d.get("mainboard")) for d in e.get("decks") or []) for e in (new, old))
    if min(a, b) < (0.9 if "bracket" in new else 1) * max(a, b):
        return a > b
    worth = [(complete(e), (e.get("date") or "?") in e["url"], n) for e, n in ((new, a), (old, b))]
    return worth[0] >= worth[1]


STAND_IN = "mtggoldfish"  # the source of a copy read from there while mtgo.com was down


def _pilots(ev):
    return {str(d.get("player") or "").strip().lower() for d in ev.get("decks") or []} - {""}


def _same_event(copy, real):
    """Is a stand-in this event? Another site's address says nothing, so: a day apart at most, and half the players."""
    try:
        apart = abs((datetime.strptime(copy["date"], "%Y-%m-%d") - datetime.strptime(real["date"], "%Y-%m-%d")).days)
    except (KeyError, TypeError, ValueError):
        return False
    who = _pilots(copy)
    return apart <= 1 and bool(who) and 2 * len(who & _pilots(real)) >= len(who)


def one_each(events):
    """[event], one of each: see event_key and _instead. A stand-in goes once mtgo.com's own copy is here."""
    kept = {}
    for new in events:
        key = event_key(new["url"])
        if key not in kept or _instead(new, kept[key]):
            kept[key] = new
    real = [e for e in kept.values() if e.get("source") != STAND_IN]
    return [e for e in kept.values() if e.get("source") != STAND_IN or not any(_same_event(e, r) for r in real)]


def iso(text):
    """A date as every store writes it, YYYY-MM-DD, or "" for one that can't be read."""
    for pattern in ("%Y-%m-%d", "%b %d, %Y", "%B %d, %Y", "%m/%d/%Y"):
        try:
            return datetime.strptime((text or "").strip(), pattern).strftime("%Y-%m-%d")
        except ValueError:
            pass
    return ""


def read_store(path):
    """The events in a store. Until 4.3.1 the MTGGoldfish fallback saved its events with no cards, under dates like
    "Dec 28, 2026", and every fetch after it stopped on the date. Those are put right here, or left out when there's
    nothing in them to keep."""
    out = []
    for e in store.read(path, []):
        if not isinstance(e, dict) or not e.get("url"):
            continue
        if e.get("source") == STAND_IN:
            e = dict(e, date=iso(e.get("date")))
            if not e["date"] or not any(d.get("mainboard") for d in e.get("decks") or []):
                continue
        out.append(e)
    return out


def merge(path, events):
    """Add events to the store at path, newest first. Returns everything in it."""
    known = read_store(path)
    healed = known != store.read(path, [])
    for e in known:
        for d in e.get("decks", []):
            cardnames.deck(d)
    twice = len(known) - len(one_each(known))
    if twice:
        print(f"  {twice} event(s) in {os.path.basename(path)} were there twice, under two addresses: one kept")
    merged = sorted(one_each([*known, *events]), key=lambda e: e.get("date", ""), reverse=True)
    if events or twice or healed or not os.path.exists(path):
        store.write(path, merged)
    return merged


def _months(months):
    return ", ".join(f"{y}-{m:02d}" for y, m in months)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--format", default=os.environ.get("MTG_FORMAT", "Standard"))
    ap.add_argument("--since", default=None,
                    help="YYYY-MM-DD (default: the start of the era before this one, and at least weeks_window back)")
    ap.add_argument("--until", default=None, help="YYYY-MM-DD (default today)")
    ap.add_argument("--delay", type=float, default=0.4, help="seconds each reader waits between pages")
    ap.add_argument("--workers", type=int, default=4, help="pages read at once, up to 6")
    ap.add_argument("--refetch", action="store_true", help="re-pull events already on file")
    ap.add_argument("--minutes", type=float, default=12 if PHONE else 0,
                    help="stop asking for more after this long, newest first, or sooner if mtgo.com barely answers; "
                         "the next run goes on from there")
    args = ap.parse_args()
    ends = time.monotonic() + args.minutes * 60 if args.minutes else float("inf")  # the listings are in it too

    data_dir = resolve_data_dir(args.format)
    slug = re.sub(r"[^a-z0-9]+", "-", args.format.lower()).strip("-")
    tag = "" if slug == "standard" else slug.replace("-", "_") + "_"
    args.since = args.since or default_since(args.format, data_dir)
    since = datetime.strptime(args.since, "%Y-%m-%d")
    until = datetime.strptime(args.until, "%Y-%m-%d") if args.until else datetime.now()

    listings = None if args.refetch else os.path.join(data_dir, f"mtgo_{tag}listings.json")
    events, missing = list_events(slug, since, until, keep=listings)
    print(f"{args.format}: {len(events)} MTGO event(s) {args.since} .. {until:%Y-%m-%d}")
    if not events:
        event_index.note_status(data_dir, "mtgo.com", False, f"no {args.format} events listed since {args.since}", 0)
        sys.exit("mtgo.com isn't giving its listing right now. It comes and goes: try again in an hour." if missing
                 else f"mtgo.com lists no {args.format} events since {args.since}. Is that how it spells the format?")

    p5 = os.path.join(data_dir, f"mtgo_{tag}5-0_latest.json")
    pc = os.path.join(data_dir, f"mtgo_{tag}challenge_latest.json")
    stored = [e for p in (p5, pc) for e in read_store(p)]
    on_file = {event_key(e["url"]) for e in stored if e.get("decks")}
    # Three weeks on, a page has given what it's going to.
    today, old = f"{datetime.now():%Y-%m-%d}", f"{datetime.now() - timedelta(days=21):%Y-%m-%d}"
    have = {event_key(e["url"]) for e in stored
            if complete(e) or e.get("decks") and e["date"] < old and ("bracket" in e or e.get("event_type") == "5-0")}
    have = set() if args.refetch else have
    blank = {} if args.refetch else store.read(blank_path(data_dir, tag), {})
    skip = {u for u in left_alone(blank, today) if event_key(u) not in have}
    todo = [e for e in events if event_key(e["url"]) not in have and e["url"] not in skip]
    never = sum(e["url"] in skip for e in events)
    again = sum(event_key(e["url"]) in on_file for e in todo)
    print(f"  {len(events) - len(todo) - never} already on file, {len(todo)} to fetch"
          + (f" ({again} of them on file, and may have more now)" if again else "")
          + (f", {never} asked for once a week (empty every time so far)" if never else ""))

    unasked = object()  # in place of an event there was no time to ask for

    def read_one(e, timeout):
        if time.monotonic() > ends:
            return e, unasked
        ev = read_event(e["url"], slug in COMMANDER_FORMATS, 1, timeout)
        time.sleep(args.delay)
        return e, ev

    got, unread, unsaved = [], [], []
    left = []  # what there was no time for

    def save():  # as we go, so a killed run keeps what it fetched
        for path, leagues in ((p5, True), (pc, False)):
            merge(path, [ev for ev in unsaved if (ev["event_type"] == "5-0") is leagues])
        unsaved.clear()

    # A few pages at a time, like a browser with a few tabs, then back to the ones that came up empty: by then the site
    # has often built them.
    with ThreadPoolExecutor(max_workers=max(1, min(6, args.workers))) as pages:
        def read_all(todo):
            began, poor = 0, 0
            for again, timeout in enumerate(PASSES):
                if again and todo:
                    if poor > 1:
                        print(f"  mtgo.com is barely answering: leaving {len(todo)} for next time", flush=True)
                        left.extend(todo)
                        return
                    print(f"  {len(todo)} came back empty: asking again", flush=True)
                    time.sleep(max(0, APART - (time.monotonic() - began)))
                began = time.monotonic()
                failed, answers = [], pages.map(functools.partial(read_one, timeout=timeout), todo)
                for e, ev in answers:  # all of them: a page that came while a slow one was waited for is kept
                    if ev is unasked:
                        left.append(e)
                    elif ev:
                        ev["read"] = today
                        got.append(ev)
                        unsaved.append(ev)
                        if len(unsaved) >= 8:
                            save()
                        print(f"  {ev['date']}  {ev['name'][:34]:34s} {len(ev['decks'])} deck(s)", flush=True)
                    else:
                        failed.append(e)
                if time.monotonic() > ends:
                    left.extend(failed)
                    return
                if args.minutes and len(todo) >= MANY:
                    poor = poor + 1 if len(todo) - len(failed) < FEW * len(todo) else 0
                todo = failed
            unread.extend(todo)

        try:
            read_all(todo)
            listed = store.read(listings, {}) if listings else {}
            stale = [(y, m) for y, m in missing if f"{y}-{m:02d}" in listed]
            if stale:  # there may be nothing new in it, and the next run asks again
                print(f"  {_months(stale)} didn't list, so that's from an earlier day's answer")
            missing = [ym for ym in missing if ym not in stale]
            for wait in LISTING_WAITS:  # a listing that failed while the events were read has often come back by now
                if not missing or time.monotonic() + wait > ends:
                    break
                print(f"  no listing for {_months(missing)} yet: waiting {wait}s", flush=True)
                time.sleep(wait)
                late, missing = list_events(slug, since, until, months=missing, keep=listings)
                late = [e for e in late if event_key(e["url"]) not in have and e["url"] not in skip]
                if late:
                    print(f"  {len(late)} more to fetch")
                    read_all(late)
        finally:
            pages.shutdown(wait=False, cancel_futures=True)
            save()
    failed = [e for e in unread if event_key(e["url"]) not in on_file]
    note_blank(blank_path(data_dir, tag), blank, failed, got, today)
    m5, mc = merge(p5, []), merge(pc, [])

    append_log(os.path.join(data_dir, f"mtgo_{tag}deck_log.csv"), got)

    loaded = bool(got)
    if again and not args.refetch:
        had = {event_key(e["url"]): len(e["decks"]) for e in stored}
        more = [len(e["decks"]) - had[event_key(e["url"])] for e in got if event_key(e["url"]) in had]
        print(f"  asked again about {again} event(s) on file: {len(more)} loaded, with {sum(n for n in more if n > 0)} "
              "more list(s)")
        got = [e for e in got if event_key(e["url"]) not in had]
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
    ok = bool(loaded or on_file)
    what = f"{len(got)} new event(s), {len(m5) + len(mc)} on file" if ok else "no event could be read"
    what += f", {len(left)} left for next time" if left else ""
    gaps = [f"mtgo.com wouldn't list {_months(missing)}, so newer events may be missing"] if missing else []
    late = sum(e["date"] < today and e["url"] not in left_alone(blank, today) for e in failed)
    if late:  # today's may not be up yet
        gaps.append(f"{late} event{'s' * (late != 1)} on mtgo.com wouldn't load")
    gap = "; ".join(gaps) or None
    event_index.note_status(data_dir, "mtgo.com", ok, what, len(got), gap=gap)
    if gap:
        print(f"  ! {gap}. Run it again in an hour or so.")
    if left:
        print(f"  {len(left)} event(s) left for the next run: that's all there was time for")
    if failed:
        print(f"  {len(failed)} event(s) had no decks on the page after {len(PASSES)} tries; the next run asks again:")
        for e in failed[:10]:
            print(f"    {e['url']}")
        if len(failed) > 10:
            print(f"    and {len(failed) - 10} more")
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
