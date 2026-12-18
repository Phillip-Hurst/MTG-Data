#!/usr/bin/env python3
"""
fetch_mtgo_json.py - MTGO decklists without a browser.

mtgo.com embeds each event's full data as `window.MTGO.decklists.data = {...}`
in the server-rendered HTML, and the month listings (/decklists/YYYY/MM) carry
plain anchors. So a stdlib HTTP fetch gets every list, card, wins count and
the command zone in well under a second per event, where the Playwright
fetcher takes 5-30s. Use this for long back-fills (a 3-month Duel Commander
pull is ~90 leagues).

Writes the same stores fetch_mtgo.py does, so everything downstream reads it:
  mtgo_<tag>5-0_latest.json        leagues
  mtgo_<tag>challenge_latest.json  challenges / qualifiers / showcases / other
  mtgo_<tag>deck_log.csv           one row per deck

For commander formats the deck name is the command zone ("A + B"), which is
how mtgtop8 and the DC community name decks.

Usage
  python mtg.py fetch-mtgo-json --format "Duel Commander" --since 2026-08-15
  python mtg.py fetch-mtgo-json --format "Duel Commander"   # weeks_window back
"""

import argparse
import csv
import json
import os
import re
import sys
import time
import urllib.request
from collections import Counter
from datetime import datetime, timedelta

from mtg_data.core.paths import resolve_data_dir, resolve_output_dir
from mtg_data.ingest.run_notes import append_run_note

UA = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
      "(KHTML, like Gecko) Chrome/124.0.0.0 Safari/537.36")
COMMANDER_FORMATS = {"duel-commander", "commander", "cedh"}


def get(url, tries=2):
    for i in range(tries):
        try:
            req = urllib.request.Request(url, headers={"User-Agent": UA})
            with urllib.request.urlopen(req, timeout=45) as r:
                return r.read().decode("utf-8", errors="replace")
        except Exception as e:
            if i == tries - 1:
                print(f"  ! {url}: {e}")
            time.sleep(1.5 * (i + 1))
    return None


def month_range(since, until):
    y, m = since.year, since.month
    while (y, m) <= (until.year, until.month):
        yield y, m
        m += 1
        if m > 12:
            y, m = y + 1, 1


def list_events(slug, since, until):
    out, seen = [], set()
    for y, m in month_range(since, until):
        page = ""
        for attempt in range(4):
            page = get(f"https://www.mtgo.com/decklists/{y}/{m:02d}") or ""
            if "/decklist/" in page:
                break
            print(f"  listing {y}-{m:02d} came back empty, retrying ({attempt + 1}/4)")
            time.sleep(3)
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
    return sorted(out, key=lambda e: e["date"], reverse=True)


def event_type(name):
    n = name.lower()
    if "league" in n:
        return "5-0"
    if any(k in n for k in ("challenge", "qualifier", "showcase")):
        return "challenge"
    return "other"


def parse_event(url, html, commander):
    html = html or ""
    i = html.find("window.MTGO.decklists.data")
    if i < 0:
        return None
    try:
        data, _ = json.JSONDecoder().raw_decode(html[i:].split("=", 1)[1].lstrip())
    except ValueError:
        return None
    # Challenges carry final_rank / standings / winloss keyed by loginid;
    # leagues carry neither (every list there is a 5-0).
    rank = {r["loginid"]: r["rank"] for r in data.get("standings") or []}
    rank.update({r["loginid"]: r["rank"] for r in data.get("final_rank") or []})
    wl = {r["loginid"]: (r.get("wins"), r.get("losses")) for r in data.get("winloss") or []}
    decks = []
    for i, dl in enumerate(data.get("decklists", []), 1):
        main, side = {}, {}
        for c in dl.get("main_deck", []):
            n = c["card_attributes"]["card_name"]
            main[n] = main.get(n, 0) + int(c.get("qty", 1))
        for c in dl.get("sideboard_deck", []):
            n = c["card_attributes"]["card_name"]
            side[n] = side.get(n, 0) + int(c.get("qty", 1))
        cmdrs = sorted(side) if commander else []
        lid = dl.get("loginid")
        w, losses = wl.get(lid, (dl.get("wins"), None))
        decks.append({
            "place": str(rank.get(lid, i)),
            "losses": losses,
            "deck": " + ".join(cmdrs) if cmdrs else "Unknown",
            "commanders": cmdrs,
            "player": dl.get("player", ""),
            "wins": w,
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
    players = (data.get("player_count") or {}).get("players")
    return {"name": name, "url": url, "date": date, "players": players,
            "event_type": event_type(name), "source": "mtgo.com (embedded json)",
            "decks": decks}


def merge(path, events):
    store = {}
    if os.path.exists(path):
        try:
            with open(path, encoding="utf-8") as f:
                store = {e["url"]: e for e in json.load(f) if isinstance(e, dict)}
        except (OSError, ValueError):
            pass
    for e in events:
        store[e["url"]] = e
    merged = sorted(store.values(), key=lambda e: e.get("date", ""), reverse=True)
    with open(path, "w", encoding="utf-8") as f:
        json.dump(merged, f, indent=2, ensure_ascii=False)
    return merged


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--format", default=os.environ.get("MTG_FORMAT", "Standard"))
    ap.add_argument("--since", default=None,
                    help="YYYY-MM-DD (default: today minus weeks_window from mtg_config.json)")
    ap.add_argument("--until", default=None, help="YYYY-MM-DD (default today)")
    ap.add_argument("--delay", type=float, default=0.4)
    ap.add_argument("--refetch", action="store_true", help="re-pull events already on file")
    args = ap.parse_args()

    data_dir = resolve_data_dir(args.format)
    slug = re.sub(r"[^a-z0-9]+", "-", args.format.lower()).strip("-")
    tag = "" if slug == "standard" else slug.replace("-", "_") + "_"
    if not args.since:
        weeks = 13
        cfg = os.path.join(data_dir, "mtg_config.json")
        if os.path.exists(cfg):
            with open(cfg, encoding="utf-8") as f:
                weeks = int(json.load(f).get("weeks_window", weeks))
        args.since = (datetime.now() - timedelta(weeks=weeks)).strftime("%Y-%m-%d")
    since = datetime.strptime(args.since, "%Y-%m-%d")
    until = datetime.strptime(args.until, "%Y-%m-%d") if args.until else datetime.now()

    events = list_events(slug, since, until)
    print(f"{args.format}: {len(events)} MTGO event(s) {args.since} .. {until:%Y-%m-%d}")
    if not events:
        sys.exit("Nothing listed. Check the format slug against mtgo.com/decklists.")

    p5 = os.path.join(data_dir, f"mtgo_{tag}5-0_latest.json")
    pc = os.path.join(data_dir, f"mtgo_{tag}challenge_latest.json")
    have = set()
    for p in (p5, pc):
        if os.path.exists(p) and not args.refetch:
            with open(p, encoding="utf-8") as f:
                have |= {e["url"] for e in json.load(f)}
    todo = [e for e in events if e["url"] not in have]
    print(f"  {len(events) - len(todo)} already on file, {len(todo)} to fetch")

    got, failed = [], []
    for e in todo:
        t0 = time.time()
        ev = parse_event(e["url"], get(e["url"]), slug in COMMANDER_FORMATS)
        time.sleep(args.delay)
        if not ev or not ev["decks"]:
            failed.append(e["url"])
            print(f"  {e['date']}  no data ({time.time() - t0:.1f}s)")
            continue
        got.append(ev)
        # write as we go so a killed run keeps what it fetched
        merge(p5 if ev["event_type"] == "5-0" else pc, [ev])
        print(f"  {ev['date']}  {ev['name'][:34]:34s} {len(ev['decks'])} deck(s)  {time.time() - t0:.1f}s")

    m5 = merge(p5, [])
    mc = merge(pc, [])

    log = os.path.join(data_dir, f"mtgo_{tag}deck_log.csv")
    with open(log, "w", encoding="utf-8", newline="") as f:
        w = csv.writer(f)
        w.writerow(["date", "event", "event_type", "place", "deck_name", "player", "wins", "url"])
        for ev in m5 + mc:
            for d in ev["decks"]:
                w.writerow([ev["date"], ev["name"], ev["event_type"], d["place"],
                            d["deck"], d["player"], d.get("wins"), d["url"]])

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
    if failed:
        print(f"  {len(failed)} event(s) had no embedded data:")
        for u in failed[:10]:
            print(f"    {u}")
    return 0 if (got or have) else 1


if __name__ == "__main__":
    sys.exit(main())
