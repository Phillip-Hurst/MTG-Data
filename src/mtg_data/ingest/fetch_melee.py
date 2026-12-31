#!/usr/bin/env python3
"""
fetch_melee.py — find tournaments on melee.gg since the current era started.

The format defaults to Standard; change it in mtg_config.json or with --format.
The search window opens at the start of the current format era: the later of
the newest set release (set_releases.json) and the newest B&R announcement for
this format (bans.json). See era.py. Formats with neither fall back to
twelve weeks, when neither is on file.

Usage:
    python mtg.py fetch-melee                       # Standard since the era started
    python mtg.py fetch-melee --format Modern       # Modern instead of Standard
    python mtg.py fetch-melee --fetch-sets          # update set_releases.json from WotC, then run
    python mtg.py fetch-melee --since 2026-03-07    # override window start manually
    python mtg.py fetch-melee --dry-run             # show what it found, skip scraping
    python mtg.py fetch-melee --debug               # print all network activity

Output:
    Same as melee_scraper.py — pairings + standings CSVs in this folder.

Deps:
    pip install playwright
    playwright install chromium
"""

import argparse
import glob
import json
import os
import re
import subprocess
import sys
import time
from datetime import datetime, timedelta

from playwright.sync_api import sync_playwright

from mtg_data.core import commands
from mtg_data.core import era as mtg_era
from mtg_data.core import events as event_index
from mtg_data.core.paths import (
    PHONE,
    ROOT_DIR,
    config_path,
    default_data_dir,
    load_config,
    resolve_data_dir,
    resolve_output_dir,
    subprocess_env,
)
from mtg_data.ingest import build_card_pool, melee_search
from mtg_data.ingest.browser import launch as launch_browser

# Scheduled-task console is cp1252; box-drawing chars in prints crash it.
if sys.stdout.encoding and sys.stdout.encoding.lower() != "utf-8":
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    sys.stderr.reconfigure(encoding="utf-8", errors="replace")

# ── config ─────────────────────────────────────────────────────────────────────

WOTC_STANDARD_URL  = "https://magic.wizards.com/en/formats/standard"
# Data is written to MTG_DATA_DIR (defaults to the checkout root, the flat
# single-format workflow). setup_workspace.py sets it per format, and it
# propagates to the melee_scraper.py subprocess via the inherited environment.
DATA_DIR           = default_data_dir()


SET_RELEASES_PATH  = config_path("set_releases.json", DATA_DIR)
MIN_PLAYERS        = 30    # 30+ players only
SEARCH_WAITS       = (20, 90)  # seconds before each further go at the event search
SCRAPE_LIMIT       = 2 * 3600  # seconds. A browser that hangs would otherwise hold the whole refresh
SETTLED_DAYS       = 3     # after its start, an event's results are final
MOST_AT_ONCE       = 25 if PHONE else None  # events, newest first: about 10 minutes of somebody's screen. The rest wait

DATE_PATTERNS = [
    "%B %d, %Y",   # January 15, 2026
    "%b %d, %Y",   # Jan 15, 2026
    "%Y-%m-%dT%H:%M:%SZ",  # ISO 8601 with Z
    "%Y-%m-%dT%H:%M:%S",   # ISO 8601 no Z
    "%Y-%m-%d",    # 2026-01-15
    "%m/%d/%Y",    # 01/15/2026
    "%d %B %Y",    # 15 January 2026
]


# ── helpers ────────────────────────────────────────────────────────────────────

def parse_date(text):
    if not text:
        return None
    text = text.strip()
    # Match the literal patterns as written (no surgery on the format string).
    # DATE_PATTERNS already includes the ISO-with-Z and ISO-no-Z forms.
    for pat in DATE_PATTERNS:
        try:
            return datetime.strptime(text, pat)
        except ValueError:
            continue
    # Final fallback: ISO 8601 with a trailing Z or numeric offset.
    try:
        return datetime.fromisoformat(text.replace("Z", "+00:00")).replace(tzinfo=None)
    except ValueError:
        return None


# ── set release window ─────────────────────────────────────────────────────────

def load_set_releases():
    """Load set_releases.json. Returns list of {name, code, release_date} dicts."""
    if not os.path.exists(SET_RELEASES_PATH):
        return []
    with open(SET_RELEASES_PATH, encoding="utf-8") as f:
        data = json.load(f)
    return data.get("sets", [])


def save_set_releases(sets):
    existing = {}
    if os.path.exists(SET_RELEASES_PATH):
        with open(SET_RELEASES_PATH, encoding="utf-8") as f:
            existing = json.load(f)
    existing["sets"] = sets
    with open(SET_RELEASES_PATH, "w", encoding="utf-8") as f:
        json.dump(existing, f, indent=2)


def get_window_start(since_override=None, fmt="Standard"):
    """
    Returns the datetime to use as the search window start.

    The window opens at the start of the current format era, which era.py
    resolves as whichever came last: the newest set release (set_releases.json)
    or the newest B&R announcement for this format (bans.json). A ban ends an
    era the same way a rotation does — the decks that defined the old numbers
    are gone, so the results before it belong to a different format.

    Priority:
      1. --since override from CLI
      2. Era start: latest set release or latest ban, whichever is later
      3. Fallback, with no set or ban on file: 12 weeks ago
    """
    era = mtg_era.resolve_era(fmt=fmt, since_override=since_override)
    print(f"  Window start: {era['start_str']} — {era['label']}")
    print(f"  Why: {era['reason']}")
    if era["anchor"] == "fallback":
        print("  Run: python mtg.py fetch-melee --fetch-sets   to auto-populate from WotC.")
    return era["start"]


def fetch_set_dates_from_wotc(page):
    """
    Scrape magic.wizards.com/en/formats/standard to find currently legal sets
    and their release dates. Updates set_releases.json.
    """
    print(f"\nFetching set list from {WOTC_STANDARD_URL} ...")
    try:
        page.goto(WOTC_STANDARD_URL, wait_until="networkidle", timeout=30000)
        time.sleep(2)
        content = page.inner_text("body")
    except Exception as e:
        print(f"  Failed to load WotC page: {e}")
        return

    # Look for set name + date patterns like "Set Name — Released Month DD, YYYY"
    # or "Set Name (released Month YYYY)"
    pattern = re.compile(
        r'([A-Z][A-Za-z0-9 \':]+?)'         # set name
        r'[\s\-–—]+(?:Released?|released?)[\s:]+' # "Released"
        r'(\w+ \d{1,2},? \d{4})',            # date
        re.IGNORECASE
    )
    matches = pattern.findall(content)

    # Also look for lines that pair a set name with a year (broader fallback)
    date_near_name = re.compile(
        r'([A-Z][A-Za-z \']{4,40})\s*[\|\-–—:]\s*(\w+ \d{1,2},? \d{4})',
        re.IGNORECASE
    )
    matches += date_near_name.findall(content)

    existing = {s["name"]: s for s in load_set_releases()}
    new_count = 0

    for raw_name, raw_date in matches:
        name = raw_name.strip().rstrip("-–— ")
        dt = parse_date(raw_date.strip())
        if not dt or len(name) < 4:
            continue
        if name not in existing:
            existing[name] = {"name": name, "code": "", "release_date": dt.strftime("%Y-%m-%d")}
            print(f"  + {name}  ({dt.strftime('%Y-%m-%d')})")
            new_count += 1
        else:
            # Update date if it was blank
            if not existing[name].get("release_date"):
                existing[name]["release_date"] = dt.strftime("%Y-%m-%d")
                print(f"  ~ {name}  ({dt.strftime('%Y-%m-%d')})  [date updated]")
                new_count += 1

    if new_count:
        save_set_releases(list(existing.values()))
        print(f"  set_releases.json updated ({new_count} change(s)).")
    else:
        print("  No new dates found — you may need to add them manually to set_releases.json.")
        print("  Page text excerpt:")
        print(f"    {content[:600]}")


# ── discovery ─────────────────────────────────────────────────────────────────

def find_tournaments(page, since_dt, fmt="Standard", debug=False):
    """Finished events of this format since the window opened: [(id, name, date)], newest first.

    Fails closed: an event whose date can't be read can't be placed in an era, so it's listed and left out.
    Everything seen, kept or not, goes into the event index, which is where dates and sizes come from later.
    """
    try:
        cards = melee_search.walk(page, fmt, since_dt)
    except melee_search.SearchStalled as e:  # what it did give is kept, for known_events
        event_index.record(resolve_data_dir(fmt, ROOT_DIR), fmt, e.seen)
        raise
    event_index.record(resolve_data_dir(fmt, ROOT_DIR), fmt, cards)
    found, left = [], {}
    for c in cards.values():
        why = melee_search.admit(c, since_dt, fmt, MIN_PLAYERS)
        if why:
            left.setdefault(why, []).append(c)
            if debug:
                print(f"  skip {c['id']}  {c['date']}  {c['name'][:50]}: {why}")
        else:
            found.append((c["id"], c["name"], c["date"]))
    if left:
        print("  Left out: " + ", ".join(f"{len(v)} {k}" for k, v in sorted(left.items())))
    for c in left.get("undated", [])[:12]:
        print(f"    undated: {c['id']}  {c['name'][:52]}")
    if left.get("undated"):
        print("  An event we can't date can't be placed in an era. To pull one anyway:")
        print(f"    python mtg.py melee-scraper {' '.join(c['id'] for c in left['undated'][:6])}")
    return sorted(found, key=lambda x: x[2], reverse=True)


def known_events(data_dir, fmt, since_dt):
    """[(id, name, date)] from the event index: what has been seen listed. For when the search won't load, since an
    event's own page is another address. melee moved its search in November 2026 and kept its events."""
    blank = dict(name="", date=None, players=None, tags=[], organizer="", status="")
    cards = [dict(blank, **facts, id=tid) for tid, facts in event_index.load(data_dir, fmt).items()]
    found = [(c["id"], c["name"], c["date"]) for c in cards if not melee_search.admit(c, since_dt, fmt, MIN_PLAYERS)]
    return sorted(found, key=lambda x: x[2], reverse=True)


def on_file(data_dir, fmt, results):
    """The ids among these events whose pairings were read once the event was over, so there's nothing more to get.
    One scraped sooner may have been mid-tournament, and is read again."""
    out = set()
    for tid, _name, date in results:
        stem = os.path.join(data_dir, f"melee_{fmt.lower()}_{tid}_pairings")
        path = next((p for p in (stem + ".csv", stem + ".quarantined.csv") if os.path.exists(p)), None)
        if path:
            scraped = datetime.fromtimestamp(os.path.getmtime(path))
            if scraped >= datetime.strptime(date, "%Y-%m-%d") + timedelta(days=SETTLED_DAYS):
                out.add(tid)
    return out


# ── entry point ────────────────────────────────────────────────────────────────

def main():
    parser = argparse.ArgumentParser(
        description="Find Standard tournaments on melee.gg and scrape them."
    )
    parser.add_argument("--since",       default=None,
                        help="Override window start date (YYYY-MM-DD). Default: latest set release.")
    parser.add_argument("--fetch-sets",  action="store_true",
                        help="Update set_releases.json from WotC Standard page, then run")
    parser.add_argument("--dry-run",     action="store_true",
                        help="Print found IDs but do not run the scraper")
    parser.add_argument("--debug",       action="store_true",
                        help="Say why each event was left out")
    parser.add_argument("--format",      default=None,
                        help="Format to scrape (e.g. Standard, Modern, Pioneer). "
                             "Overrides mtg_config.json.")
    parser.add_argument("--refresh",     action="store_true",
                        help="Scrape events again even when their results are on file")
    parser.add_argument("--no-validate", action="store_true",
                        help="Skip the post-scrape event check. Not recommended.")
    args = parser.parse_args()

    config = load_config(DATA_DIR)
    fmt = (args.format or config.get("format", "Standard")).strip()

    print(f"\nSearching melee.gg for {fmt} tournaments...\n")

    data_dir = resolve_data_dir(fmt, ROOT_DIR)
    # The card pool says which sets are out, so it's refreshed before the era is read. It sat unrefreshed from October
    # to December 2026, and Star Trek's cards would have failed every deck that played them.
    try:
        build_card_pool.build(fmt, data_dir, max_age_days=7)
    except (OSError, SystemExit) as e:
        print(f"  ! couldn't refresh the card pool ({e}); using the one on disk.")
    since_dt = get_window_start(since_override=args.since, fmt=fmt)

    with sync_playwright() as pw:
        # melee.gg's bot protection 403s every headless mode (probed 2026-06-10);
        # only real headful Chrome gets through. Spoofed UA removed for the same
        # reason — a mismatched fingerprint makes the block more likely.
        try:
            browser = launch_browser(pw, headless=False)
        except SystemExit as e:  # said where the numbers are read, and not only in the log
            event_index.note_status(data_dir, "melee.gg", False, str(e).splitlines()[0])
            raise
        ctx = browser.new_context(
            viewport={"width": 1440, "height": 900},
        )
        # The search page asks for a location and lists nothing until it's answered: say no.
        ctx.grant_permissions([], origin="https://melee.gg")
        page = ctx.new_page()

        if args.fetch_sets:
            fetch_set_dates_from_wotc(page)
            since_dt = get_window_start(since_override=args.since, fmt=fmt)

        results, trouble = None, ""
        for wait in (*SEARCH_WAITS, None):
            try:
                results = find_tournaments(page, since_dt, fmt=fmt, debug=args.debug)
                break
            except SystemExit as e:  # in the app: somebody closed the window, or never came back to it
                event_index.note_status(data_dir, "melee.gg", False, str(e))
                raise
            except Exception as e:  # the page changed, or the connection went, which Playwright raises in its own words
                trouble = (str(e).splitlines() or [type(e).__name__])[0].rstrip(".")
                print(f"  ! {trouble}." + (f" Asking again in {wait} s." if wait else ""), flush=True)
                if wait:
                    time.sleep(wait)
                    page = ctx.new_page()

        browser.close()

    if results is None:
        results = known_events(data_dir, fmt, since_dt)
        print(f"\nThe event search didn't finish. Going on with the {len(results)} event(s) it has listed so far: "
              "anything else has to wait.")  # fmt: skip
    else:
        trouble = ""

    print(f"\n{'─' * 50}")
    print(f"Tournaments found: {len(results)}")
    for tid, name, date in results:
        print(f"  {tid}  {date:>14}  —  {name[:50]}")
    print(f"{'─' * 50}\n")

    if not results:
        print(f"No finished {fmt} events of {MIN_PLAYERS}+ players since {since_dt.date()}. For a wider window:")
        print("  python mtg.py fetch-melee --since YYYY-MM-DD")
    have = set() if args.refresh else on_file(data_dir, fmt, results)
    ids = [tid for tid, _, __ in results if tid not in have]
    ids, later = ids[:MOST_AT_ONCE], ids[MOST_AT_ONCE:] if MOST_AT_ONCE else []
    if have:
        print(f"{len(have)} of them are on file already (--refresh reads them again).")
    if later:
        print(f"Reading the {len(ids)} newest. The next update goes on with the other {len(later)}.")

    if args.dry_run:
        print("--dry-run." + (f" To scrape manually:\n  python mtg.py melee-scraper {' '.join(ids)}" if ids else ""))
        sys.exit(1 if trouble else 0)

    env = os.environ.copy()
    env["MTG_FORMAT"] = fmt
    # Route the scraper's output to this format's folder. resolve_* returns the
    # env var if already set (the generated scrape.bat path), else the per-format
    # folder from mtg_workspace.json, else the checkout root — so a by-hand run still
    # sorts into the right place.
    env["MTG_DATA_DIR"] = data_dir
    env["MTG_OUTPUT_DIR"] = resolve_output_dir(fmt, ROOT_DIR)
    env = subprocess_env(env)
    if ids:
        print(f"Running python mtg.py melee-scraper with {len(ids)} tournament(s)...\n")
        try:
            code = commands.run(["melee-scraper", *ids], env, SCRAPE_LIMIT)
        except subprocess.TimeoutExpired:
            code = f"nothing after {SCRAPE_LIMIT // 3600} hours"
        if code:  # what it did read still has to be judged
            trouble = trouble or f"the event scraper hit errors ({code})"
            print("\nScraper hit errors — check output above.")
    # Being listed isn't having results: two of the four on 2026-12-26 had only taken sign-ups, and each run called
    # them new.
    came = sum(bool(glob.glob(os.path.join(data_dir, f"melee_{fmt.lower()}_{tid}_pairings*.csv"))) for tid in ids)
    empty = f", {len(ids) - came} with no rounds on melee.gg" if came < len(ids) else ""
    detail = f"{len(results)} event(s) listed, {came} new{empty}"
    if later:
        detail += f", {len(later)} left for next time"
    if trouble:
        detail = f"{trouble}; {came} event(s) read all the same"
    event_index.note_status(data_dir, "melee.gg", not trouble, detail, came)
    if not glob.glob(os.path.join(data_dir, f"melee_{fmt.lower()}_*_pairings*.csv")):
        pass  # nothing scraped, now or before: nothing to judge
    elif args.no_validate:
        print("\n--no-validate: skipping the event check. The pool may contain "
              "off-format or pre-era events.")
    else:
        judge(fmt, env)
    if trouble:
        sys.exit(1)


def judge(fmt, env):
    """Check the events on file, put back what a person ruled, and look over the references."""
    # ── Validate before anything downstream reads this ────────────────────────
    # Even with nothing new: a set or a ban since the last run changes what the events on file count for.
    # The window filters above trust melee's metadata. This pass trusts the
    # cards instead, and quarantines anything that doesn't belong. Exit code 2
    # means it removed something, which is a normal outcome, not a failure.
    print(f"\n{'─' * 50}")
    print("Validating scraped events...")
    code = commands.run(["validate-events", "--format", fmt], env)
    if code == 2:
        print("\nSome events were quarantined. The combined CSVs have been "
              "rewritten without them; their files are kept as *.quarantined.csv.")
    elif code:
        print("\nValidation could not run. Treat the combined CSVs as unverified "
              "until it does.")
        sys.exit(code)

    # ── Reapply human deck-label rulings ──────────────────────────────────────
    # A scrape refetches decklists and overwrites their archetype with whatever
    # the classifier says, which used to silently undo every correction made by
    # hand. The overrides file survives that; this puts it back.
    print(f"\n{'─' * 50}")
    print("Reapplying deck-label corrections...")
    commands.run(["apply-corrections", "--format", fmt, "--reapply"], env)

    # ── Audit the references ──────────────────────────────────────────────────
    # References are what every live deck gets matched against, so a bad one
    # renames real decks quietly. Reporting only: a finding here is for a human
    # to resolve, not something to fix mid-run.
    print(f"\n{'─' * 50}")
    commands.run(["audit-refs", "--format", fmt], env)


if __name__ == "__main__":
    main()
