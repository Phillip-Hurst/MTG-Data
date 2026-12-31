#!/usr/bin/env python3
"""
fetch_mtgo.py — pull MTGO results from MTGO.com directly, with MTGGoldfish fallback.

The format defaults to Standard; change it in mtg_config.json or with --format.

Primary source: https://www.mtgo.com/decklists, over plain HTTP (fetch_mtgo_json.py)
  Everything listed under the target format (Challenges, League 5-0 dumps, etc.)

Fallbacks, in order, each only when the one before returned nothing:
  the same site in a browser, then the MTGGoldfish tournament search

Outputs (Standard keeps existing names for backward compat):
  mtgo_5-0_latest.json        — most recent 5-0 / league decks
  mtgo_challenge_latest.json  — most recent Standard Challenge results
  mtgo_deck_log.csv           — cumulative card/archetype tracking (appended)

Outputs (non-Standard, e.g. --format Modern):
  mtgo_modern_5-0_latest.json
  mtgo_modern_challenge_latest.json
  mtgo_modern_deck_log.csv

Usage:
  python mtg.py fetch-mtgo                  # fetch latest data (format from mtg_config.json)
  python mtg.py fetch-mtgo --format Modern  # override format for this run
  python mtg.py fetch-mtgo --dry-run        # show URLs to fetch without writing
  python mtg.py fetch-mtgo --since 2026-04-24  # limit to events after date
  python mtg.py fetch-mtgo --browser        # skip the plain fetch and open a browser
  python mtg.py fetch-mtgo --goldfish       # force MTGGoldfish fallback only

Deps: none for the plain fetch; playwright for the two fallbacks
"""

import argparse
import os
import re
import sys
import time
from collections import Counter
from datetime import datetime

try:
    from playwright.sync_api import TimeoutError as PWTimeout
    from playwright.sync_api import sync_playwright
except ImportError:  # only the browser fallbacks need it
    PWTimeout, sync_playwright = TimeoutError, None

from mtg_data.core import cardnames
from mtg_data.core import events as event_index
from mtg_data.core.paths import (
    PHONE,
    ROOT_DIR,
    default_data_dir,
    load_config,
    mtgo_files,
    resolve_data_dir,
    resolve_output_dir,
)
from mtg_data.ingest import fetch_mtgo_json
from mtg_data.ingest.browser import launch as launch_browser
from mtg_data.ingest.run_notes import append_run_note

# Scheduled-task console is cp1252; unicode in prints can crash it.
if sys.stdout.encoding and sys.stdout.encoding.lower() != "utf-8":
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    sys.stderr.reconfigure(encoding="utf-8", errors="replace")

# Primary: MTGO's own decklist site — format filter built into the URL.
MTGO_DECKLISTS_URL = "https://www.mtgo.com/decklists?filter=Standard"


def parse_args():
    p = argparse.ArgumentParser()
    p.add_argument("--dry-run", action="store_true")
    p.add_argument("--since", default=None, help="YYYY-MM-DD cutoff date")
    p.add_argument("--until", default=None,
                   help="YYYY-MM-DD: skip events after this, to run a long pull in chunks")
    p.add_argument("--browser", action="store_true", help="Skip the plain HTTP fetch and open a browser")
    p.add_argument("--goldfish", action="store_true", help="Skip MTGO.com and use MTGGoldfish only")
    p.add_argument("--debug-cards", action="store_true",
                   help="Dump raw innerHTML of the first .decklist element to debug_deck.html "
                        "so you can inspect the DOM and verify card selectors")
    p.add_argument("--format", default=None,
                   help="Format to scrape (e.g. Standard, Modern, Pioneer). "
                        "Overrides mtg_config.json.")
    return p.parse_args()


# ─────────────────────────────────────────────
# PRIMARY SOURCE: MTGO.com
# ─────────────────────────────────────────────

URL_SLUG = "standard"   # set in main(): "duel-commander", "modern", ...
SITE_ANSWERED = False    # a listing page showed at least one event, of any format


def _month_urls(since_date):
    """Listing URLs for every month from since_date to now.

    mtgo.com's bare /decklists page lists only the current month. Older months
    live at /decklists/YYYY/MM. Without this, a back-fill silently stops at the
    1st of the month and still exits 0.
    """
    base = MTGO_DECKLISTS_URL
    if not since_date:
        return [base]
    q = base.split("?", 1)[1] if "?" in base else ""
    urls, y, m = [], since_date.year, since_date.month
    now = datetime.now()
    while (y, m) <= (now.year, now.month):
        urls.append(f"https://www.mtgo.com/decklists/{y}/{m:02d}" + (f"?{q}" if q else ""))
        m += 1
        if m > 12:
            y, m = y + 1, 1
    return urls


def fetch_mtgo_site_events(page, since_date=None):
    events, seen = [], set()
    months = _month_urls(since_date)
    for url in months:
        for e in _fetch_mtgo_listing(page, url, since_date):
            if e["url"] not in seen:
                seen.add(e["url"])
                events.append(e)
    events.sort(key=lambda e: e.get("date", ""), reverse=True)
    print(f"  {len(events)} {URL_SLUG} event(s) across {len(months)} month page(s)")
    return events


def _fetch_mtgo_listing(page, listing_url, since_date=None, retry=True):
    """
    Scrape mtgo.com/decklists?filter=Standard for Standard events.

    With user-agent set, the listing page renders anchor tags directly:
      /decklist/standard-league-2026-05-0610660
      /decklist/standard-challenge-32-2026-05-0412841388
    Filter to Standard events, extract URL + date from anchor text.
    """
    print(f"Loading MTGO.com: {listing_url}")
    try:
        page.goto(listing_url, wait_until="domcontentloaded", timeout=30000)
        page.wait_for_selector(f"a[href*='/decklist/{URL_SLUG}-']", timeout=12000)
    except PWTimeout:
        print("  Timeout — will try DOM anyway")

    # Let any in-flight navigation settle before evaluate (race condition fix)
    try:
        page.wait_for_load_state("networkidle", timeout=15000)
    except PWTimeout:
        pass
    page.wait_for_timeout(1500)

    # With UA set, Standard event anchors render as real links — grab them directly.
    # href format: /decklist/standard-league-2026-05-0610660 (date + event ID in slug)
    eval_script = """(slug) => {
        var results = [];
        var links = document.querySelectorAll('a[href*="/decklist/' + slug + '-"]');
        for (var i = 0; i < links.length; i++) {
            var href = links[i].getAttribute('href') || '';
            var text = (links[i].innerText || '').trim();
            results.push({href: href, text: text});
        }
        return results;
    }"""
    try:
        anchors = page.evaluate(eval_script, URL_SLUG)
    except Exception as e:
        print(f"  evaluate raced with navigation ({e}) — retrying after stabilization")
        page.wait_for_timeout(3000)
        try:
            page.wait_for_load_state("networkidle", timeout=10000)
        except PWTimeout:
            pass
        anchors = page.evaluate(eval_script, URL_SLUG)

    # Every listing carries every format's events, so a page with none at all didn't load. That looks the
    # same as a quiet month unless it is counted (2026-12-23: one timeout, "0 new entries", exit 0).
    global SITE_ANSWERED
    any_format = page.evaluate("""() => document.querySelectorAll('a[href*="/decklist/"]').length""")
    if any_format:
        SITE_ANSWERED = True
    elif retry:
        print("  The listing came back empty; loading it once more")
        page.wait_for_timeout(5000)
        return _fetch_mtgo_listing(page, listing_url, since_date, retry=False)

    print(f"  {URL_SLUG} anchor tags found: {len(anchors)}")
    for a in anchors[:6]:
        print(f"    {a['href']!r:55s} | {a['text'][:40]!r}")

    events = []
    seen_urls = set()

    for a in anchors:
        href = a["href"]
        text = a["text"]

        if not href or href in seen_urls:
            continue
        seen_urls.add(href)

        full_url = f"https://www.mtgo.com{href}" if href.startswith("/") else href

        # Name: first line of anchor text
        name = text.split("\n")[0].strip()
        if not name:
            continue

        # Date from URL slug — it's always YYYY-MM-DD embedded before the event ID
        date_str = ""
        dm = re.search(r"(\d{4}-\d{2}-\d{2})", href)
        if dm:
            date_str = dm.group(1)

        # Filter by since_date
        if since_date and date_str:
            try:
                if datetime.strptime(date_str, "%Y-%m-%d") < since_date:
                    continue
            except ValueError:
                pass

        events.append({
            "name": name,
            "url": full_url,
            "date": date_str,
            "event_type": fetch_mtgo_json.event_type(name),
            "source": "mtgo.com",
        })

    print(f"  Found {len(events)} {URL_SLUG} events on this page")
    return events


def fetch_mtgo_site_decklists(page, event_url):
    """
    Scrape an individual MTGO.com decklist event page.

    MTGO event pages have a tabbed layout: Bracket / Decklists / Standings.
    The Decklists tab content is what we want — actual deck rows inside the
    decklist container. The prior selector ('.decklist-index li,
    .decklist-index-entry') was too broad and picked up the tab anchors
    themselves plus page-chrome links (Discord, Twitch, Mozilla footer).

    Returns list of {place, deck, player, url}.
    """
    print(f"  Loading: {event_url}")
    try:
        page.goto(event_url, wait_until="domcontentloaded", timeout=30000)
    except PWTimeout:
        print("    Timeout loading event page")
        return []

    # Let any in-flight navigation settle
    try:
        page.wait_for_load_state("networkidle", timeout=20000)
    except PWTimeout:
        pass
    page.wait_for_timeout(2000)

    # Diagnostic: show what the DOM contains after load
    dom_info = page.evaluate("""() => ({
        title: document.title,
        url: window.location.href,
        deckSections: document.querySelectorAll('[id^="deck_"]').length,
        decklistPlayers: document.querySelectorAll('.decklist-player').length,
        decklistEls: document.querySelectorAll('.decklist').length,
        bodySnippet: (document.body.innerText || '').slice(0, 120).replace(/\\n/g, ' ')
    })""")
    print(f"    DOM: sections={dom_info['deckSections']} players={dom_info['decklistPlayers']} "
          f"decklists={dom_info['decklistEls']} | {dom_info['bodySnippet'][:80]!r}")

    # If decklists didn't render, click the Decklists tab via JS and wait
    if dom_info['decklistPlayers'] == 0:
        try:
            page.evaluate("""() => {
                // Find and click a tab/link that reveals the decklist content
                const tabs = [...document.querySelectorAll('a, button')];
                const dlTab = tabs.find(el => /^decklists?$/i.test((el.innerText || '').trim()));
                if (dlTab) dlTab.click();
            }""")
            page.wait_for_timeout(3000)
        except Exception:
            pass

    # Wait for deck player rows to be attached (they may be in a hidden tab panel)
    try:
        page.wait_for_selector(
            ".decklist .decklist-player, [id^='deck_'] .decklist-player",
            timeout=30000,
            state="attached",
        )
    except PWTimeout:
        print("    Timeout waiting for deck rows — event may not be published yet")
        return []

    decks = page.evaluate(r"""() => {

        // ── Card parser ───────────────────────────────────────────────────────
        // Tries multiple strategies in order; returns {mainboard:{}, sideboard:{}}.
        // Called once per div.decklist element so card data travels with each deck.
        function parseCards(deckEl) {
            const main = {}, side = {};

            // Strategy 1: June 2026 layout (verified against live DOM 2026-06-13).
            // Each deck section is a <section class="decklist" id="deck_PLAYER">.
            // The "sort by type" tab pane has class decklist-sort-type.
            // Cards: .decklist-category-card > a.decklist-card-link, text = "N CardName".
            // Sideboard: a .decklist-category-list that also has class decklist-sideboard.
            const sortType = deckEl.querySelector('.decklist-sort-type');
            if (sortType) {
                const sideList = sortType.querySelector('.decklist-sideboard');
                let found = 0;
                for (const card of sortType.querySelectorAll('.decklist-category-card')) {
                    const link = card.querySelector('.decklist-card-link');
                    if (!link) continue;
                    const txt = (link.innerText || link.textContent || '').trim();
                    const m = txt.match(/^(\d+)\s+(.+)$/);
                    if (!m) continue;
                    const qty = parseInt(m[1]);
                    const name = m[2].trim();
                    if (!qty || !name || name.length > 80) continue;
                    const t = (sideList && sideList.contains(card)) ? side : main;
                    t[name] = (t[name] || 0) + qty;
                    found++;
                }
                if (found > 0) return { mainboard: main, sideboard: side };
            }

            // Strategy 2: pre-2026 structured elements — count + name in separate nodes.
            const cardEls = deckEl.querySelectorAll(
                '.deck-card, .card-row, .card-item, [class*="card-row"], [class*="deckcard"]'
            );
            let sideGroups = new Set();
            deckEl.querySelectorAll(
                '[data-group], .deck-group, .deck-section, [class*="deck-group"]'
            ).forEach(g => {
                const title = (
                    g.getAttribute('data-group') ||
                    (g.querySelector('.group-name, .section-header, [class*="group-title"]') || {}).innerText ||
                    ''
                ).toLowerCase();
                if (title.includes('sideboard') || title.includes('side')) sideGroups.add(g);
            });

            let found2 = 0;
            for (const c of cardEls) {
                const qEl = c.querySelector(
                    '.deck-card-count, .card-count, .quantity, .count, ' +
                    '[class*="count"], [class*="qty"], [class*="quantity"]'
                );
                const nEl = c.querySelector(
                    '.deck-card-name, .card-name, .name, ' +
                    '[class*="cardname"], [class*="card-name"], [class*="name"]'
                );
                if (!qEl || !nEl) continue;
                const qty = parseInt((qEl.innerText || qEl.textContent || '').trim()) || 0;
                const name = (nEl.innerText || nEl.textContent || '').trim();
                if (!qty || !name || name.length > 80) continue;

                let inSide = false;
                for (const sg of sideGroups) { if (sg.contains(c)) { inSide = true; break; } }
                const t = inSide ? side : main;
                t[name] = (t[name] || 0) + qty;
                found2++;
            }
            if (found2 > 0) return { mainboard: main, sideboard: side };

            // Strategy 3: innerText line-by-line fallback.
            // Sideboard section is delimited by a line reading exactly "Sideboard".
            const SECTION_HEADERS = new Set([
                'creatures', 'instants', 'sorceries', 'enchantments',
                'artifacts', 'planeswalkers', 'lands', 'battles',
                'spells', 'noncreature spells',
            ]);
            let inSide3 = false;
            const txt = (deckEl.innerText || deckEl.textContent || '');
            for (const raw of txt.split('\n')) {
                const line = raw.trim();
                if (!line) continue;
                if (/^sideboard$/i.test(line)) { inSide3 = true; continue; }
                if (SECTION_HEADERS.has(line.toLowerCase())) continue;
                const m2 = line.match(/^(\d+)\s+(.{2,60})$/);
                if (!m2) continue;
                const qty = parseInt(m2[1]);
                const name = m2[2].trim();
                if (/^(bracket|decklists|standings|pairings|overview|discord|twitch)$/i.test(name)) continue;
                const t = inSide3 ? side : main;
                t[name] = (t[name] || 0) + qty;
            }

            return { mainboard: main, sideboard: side };
        }

        // ── June 2026 inline layout ───────────────────────────────────────────
        // Every deck renders as div.decklist with .decklist-player and a.decklist-link.
        // MTGO pages don't carry archetype names in the DOM, so deck stays 'Unknown'
        // until classify_decks.py runs. The URL fragment is the dedup key.
        {
            const inline = document.querySelectorAll('.decklist');
            const results = [];
            for (const d of inline) {
                const playerEl = d.querySelector('.decklist-player');
                const linkEl = d.querySelector('a.decklist-link');
                if (!playerEl || !linkEl) continue;
                const raw = (playerEl.innerText || '').trim();
                // Challenges: "JTL005 (1ST PLACE)"; leagues: "ALEFUNES84 (5-0)"
                const m = raw.match(/^(.*?)\s*\((?:(\d+)(?:ST|ND|RD|TH)\s+PLACE|\d+-\d+)\)\s*$/i);
                const href = linkEl.getAttribute('href') || '';
                if (!href.startsWith('#')) continue;
                const cards = parseCards(d);
                results.push({
                    place: (m && m[2]) ? m[2] : String(results.length + 1),
                    deck: 'Unknown',
                    player: m ? m[1].trim() : raw,
                    url: location.origin + location.pathname + href,
                    mainboard: cards.mainboard,
                    sideboard: cards.sideboard,
                });
            }
            if (results.length > 0) return results;
        }

        // Pre-2026 layouts below, kept as fallback.
        // Known noise labels: section tabs and footer chrome.
        const NOISE = new Set([
            'bracket', 'decklists', 'standings', 'overview', 'pairings',
            'discord', 'twitch', 'mozilla', 'facebook', 'twitter', 'youtube',
            'instagram', 'tiktok', '', 'follow us', 'magic online'
        ]);

        // Prefer the most specific containers first; fall back progressively.
        const containerSelectors = [
            'ul.decklist-index',
            'ul.decklist-list',
            '.decklist-index',
            '.decklist',
        ];

        let entries = [];
        for (const sel of containerSelectors) {
            const containers = document.querySelectorAll(sel);
            for (const c of containers) {
                // Direct children only — avoids matching nav anchors that
                // happen to live elsewhere in the DOM.
                const kids = c.querySelectorAll(':scope > li, :scope > .decklist-list-item, :scope > article');
                kids.forEach(k => entries.push(k));
            }
            if (entries.length > 0) break;
        }

        // Last-ditch fallback: any element that wraps an /deck/ link
        if (entries.length === 0) {
            const deckLinks = document.querySelectorAll("a[href*='/deck/']");
            const wrappers = new Set();
            deckLinks.forEach(a => {
                let p = a.closest('li, article, .decklist-list-item, .deck');
                if (p) wrappers.add(p);
            });
            entries = Array.from(wrappers);
        }

        const results = [];
        for (let i = 0; i < entries.length; i++) {
            const el = entries[i];
            const text = (el.innerText || '').trim();
            const lines = text.split('\n').map(l => l.trim()).filter(Boolean);

            // Reject pure-nav entries
            const firstLine = (lines[0] || '').toLowerCase();
            if (NOISE.has(firstLine)) continue;

            // Require a deck-detail link inside this entry
            const link = el.querySelector("a[href*='/deck/'], a[href*='show=deck']");
            if (!link) continue;

            const href = link.getAttribute('href') || '';
            // Reject obviously-broken or self-referential links
            if (href === '#' || href.startsWith('javascript:')) continue;

            const cards = parseCards(el);
            results.push({
                place: String(results.length + 1),
                deck: lines[0] || 'Unknown',
                player: lines[1] || '',
                url: href.startsWith('http') ? href : ('https://www.mtgo.com' + href),
                mainboard: cards.mainboard,
                sideboard: cards.sideboard,
            });
        }
        return results;
    }""")

    if not decks:
        print("    No deck rows matched — page structure may have changed; "
              "re-probe with --dry-run or inspect the event URL manually")
    return decks


# ─────────────────────────────────────────────
# LAST RESORT: MTGGoldfish, which mirrors MTGO
# ─────────────────────────────────────────────

GOLDFISH = "https://www.mtggoldfish.com"


def _place(text, n):
    m = re.match(r"\s*(\d+)", text or "")
    return m.group(1) if m else str(n)


def goldfish_events(page, url, since_date=None, limit=10):
    """[event] from one of MTGGoldfish's tournament searches, newest first, dated the way every store dates them."""
    print(f"Loading: {url}")
    try:
        page.goto(url, wait_until="domcontentloaded", timeout=30000)
        page.wait_for_selector("table.table tbody tr", timeout=12000)
    except PWTimeout:
        print("  MTGGoldfish's table didn't appear, so there may be nothing here")
    out = []
    for row in page.query_selector_all("table.table tbody tr"):
        cells = row.query_selector_all("td")
        texts = [c.inner_text().strip() for c in cells]
        link = next((a for a in (c.query_selector("a[href*='/tournament/']") for c in cells) if a), None)
        date = next(filter(None, map(fetch_mtgo_json.iso, texts)), "")
        if not link or not date or (since_date and date < f"{since_date:%Y-%m-%d}"):
            continue
        name, href = link.inner_text().strip(), link.get_attribute("href") or ""
        out.append({"name": name, "url": GOLDFISH + href if href.startswith("/") else href, "date": date,
                    "event_type": fetch_mtgo_json.event_type(name), "source": fetch_mtgo_json.STAND_IN})  # fmt: skip
    print(f"  Found {len(out)} event(s)")
    return out[:limit]


def parse_download(text):
    """(mainboard, sideboard) from a deck download: "4 Opt" to a line, and the sideboard after the first blank one."""
    main, side = {}, {}
    into = main
    for line in (text or "").strip().splitlines():
        m = re.match(r"\s*(\d{1,3})\s+(\S.*?)\s*$", line)
        if m:
            into[m.group(2)] = into.get(m.group(2), 0) + int(m.group(1))
        elif main:
            into = side
    return cardnames.board(main), cardnames.board(side)


def goldfish_decks(page, event_url, pause=0.4):
    """An event's decks with their cards. One whose cards don't come is left out: a list with no cards says nothing, and
    until 4.3.1 those were all this fallback ever saved."""
    print(f"  Loading: {event_url}")
    try:
        page.goto(event_url, wait_until="domcontentloaded", timeout=30000)
        page.wait_for_selector("table.table-tournament tbody tr", timeout=12000)
    except PWTimeout:
        pass  # read whatever loaded
    rows = []
    for row in page.query_selector_all("table.table-tournament tbody tr"):
        cells = row.query_selector_all("td")
        link = cells[1].query_selector("a[href*='/deck/']") if len(cells) > 1 else None
        got = re.search(r"/deck/(\d+)", (link.get_attribute("href") or "") if link else "")
        if got:
            rows.append((got.group(1), cells[0].inner_text(), link.inner_text().strip(),
                         cells[2].inner_text().strip() if len(cells) > 2 else ""))  # fmt: skip
    decks = []
    for n, (deck_id, place, name, player) in enumerate(rows, 1):
        try:
            answer = page.context.request.get(f"{GOLDFISH}/deck/download/{deck_id}", timeout=20000)
            main, side = parse_download(answer.text() if answer.ok else "")
        except Exception as e:  # one deck that won't load isn't the event
            print(f"    deck {deck_id}: {e}")
            continue
        time.sleep(pause)
        if sum(main.values()) >= 40:
            decks.append({"place": _place(place, n), "deck": name or "Unknown", "player": player,
                          "url": f"{GOLDFISH}/deck/{deck_id}", "mainboard": main, "sideboard": side})  # fmt: skip
    if len(decks) < len(rows):
        print(f"    {len(rows) - len(decks)} of {len(rows)} decks came without their cards and were left out")
    return decks


def main():
    args = parse_args()

    # Resolve format from --format flag or mtg_config.json, then reassign the
    # module-level path + URL constants so downstream functions pick up the
    # right format without extra parameters.
    global MTGO_DECKLISTS_URL, URL_SLUG

    fmt = (args.format or load_config(default_data_dir())["format"]).strip()
    data_dir, out_dir = resolve_data_dir(fmt, ROOT_DIR), resolve_output_dir(fmt, ROOT_DIR)
    config = load_config(data_dir)
    fmt_slug = fmt.lower()
    URL_SLUG = re.sub(r"[^a-z0-9]+", "-", fmt_slug).strip("-")

    # The plain fetch first: no browser to install, start or time out (the headless one gave up on a slow
    # mtgo.com on 2026-12-21 and again on 12-23, and the run called it a quiet week).
    if not (args.goldfish or args.browser or args.debug_cards):
        argv = ["fetch-mtgo-json", "--format", fmt]
        argv += [x for flag, v in (("--since", args.since), ("--until", args.until)) if v for x in (flag, v)]
        if args.dry_run:
            print("Dry run: would run " + " ".join(argv))
            return
        before, sys.argv = sys.argv, argv
        try:
            code = fetch_mtgo_json.main()
        except SystemExit as e:
            code = e.code
        finally:
            sys.argv = before
        if not code:
            return
        if isinstance(code, str):
            print(code)
        if URL_SLUG in fetch_mtgo_json.COMMANDER_FORMATS:
            # The browser fetcher can't read the command zone, so its lists would land in the pool with no commander.
            sys.exit(1)
        print("\nThe plain fetch came back with nothing. Trying the same site in a browser.")

    if PHONE:  # these two pages are read by a browser made to look like another one, and the app's goes by its own name
        sys.exit("mtgo.com isn't giving its events right now. It comes and goes: update again in an hour.")
    if sync_playwright is None:
        sys.exit("A browser needs Playwright, which this Python doesn't have: pip install playwright, then "
                 "playwright install chromium.")

    challenges, leagues, log = mtgo_files(data_dir, fmt)

    # MTGO.com is the primary source and is rich for every format. MTGGoldfish is
    # only a fallback mirror; build its URLs from the format so a non-Standard run
    # can never write Standard data.
    MTGO_DECKLISTS_URL = f"https://www.mtgo.com/decklists?filter={fmt}"
    goldfish_url = ("https://www.mtggoldfish.com/tournament_searches/create?utf8=%E2%9C%93"
                           f"&tournament_type%5B%5D=magic_online&format%5B%5D={fmt_slug}"
                           "&date_range=&commit=Search")

    since = args.since or fetch_mtgo_json.default_since(fmt, URL_SLUG, data_dir)
    since_date = datetime.strptime(since, "%Y-%m-%d")

    if args.dry_run:
        print(f"Dry run -- {fmt} -- URLs to fetch:")
        print(f"  Primary (MTGO.com):    {MTGO_DECKLISTS_URL}")
        print(f"  Fallback (Goldfish):   {goldfish_url}")
        return

    if args.debug_cards:
        # Navigate to the most recently seen challenge URL and dump the raw
        # innerHTML of the first .decklist element to debug_deck.html so you
        # can verify the card selector strategy without a full scrape run.
        debug_out = os.path.join(data_dir, "debug_deck.html")
        print(f"debug-cards: loading {MTGO_DECKLISTS_URL} to find a recent event...")
        UA = (
            "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
            "AppleWebKit/537.36 (KHTML, like Gecko) "
            "Chrome/124.0.0.0 Safari/537.36"
        )
        with sync_playwright() as pw:
            browser = launch_browser(pw, headless=False, prefer_chrome=False)  # headed so you can watch
            ctx = browser.new_context(user_agent=UA)
            page = ctx.new_page()
            page.add_init_script("Object.defineProperty(navigator,'webdriver',{get:()=>undefined});")
            events = fetch_mtgo_site_events(page)
            if events:
                evt = events[0]
                print(f"debug-cards: loading first event: {evt['url']}")
                page.goto(evt["url"], wait_until="domcontentloaded", timeout=30000)
                try:
                    page.wait_for_load_state("networkidle", timeout=15000)
                except Exception:
                    pass
                html = page.evaluate("""() => {
                    const el = document.querySelector('.decklist');
                    return el ? el.innerHTML : 'No .decklist element found on this page.';
                }""")
                with open(debug_out, "w", encoding="utf-8") as f:
                    f.write(html)
                print(f"debug-cards: wrote {debug_out}")
                print("Open debug_deck.html in a browser or text editor to inspect the card structure.")
            else:
                print("debug-cards: no events found on MTGO.com -- check the selector.")
            ctx.close()
            browser.close()
        return

    # Only what isn't on file. Reading an event again here would be 25 seconds for a copy with no records.
    stored = [e for p in (challenges, leagues) for e in fetch_mtgo_json.read_store(p)]
    have = {fetch_mtgo_json.event_key(e["url"]) for e in stored if e.get("decks")}
    got, unread = [], 0

    UA = (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
        "AppleWebKit/537.36 (KHTML, like Gecko) "
        "Chrome/124.0.0.0 Safari/537.36"
    )

    with sync_playwright() as pw:
        browser = launch_browser(pw, headless=True, prefer_chrome=False)
        ctx = browser.new_context(user_agent=UA)
        page = ctx.new_page()

        page.add_init_script("""
            Object.defineProperty(navigator, 'webdriver', {get: () => undefined});
        """)

        use_goldfish = args.goldfish

        # ── PRIMARY: MTGO.com ──────────────────────────────────────────────
        if not use_goldfish:
            print(f"\n=== MTGO.com — {fmt} events ===")
            try:
                mtgo_events = fetch_mtgo_site_events(page, since_date)
            except Exception as e:  # no connection isn't a timeout: until 4.3.1 it ended the run right here
                print(f"  mtgo.com: {str(e).splitlines()[0]}")
                mtgo_events = []
            if args.until:
                mtgo_events = [e for e in mtgo_events
                               if not e.get("date") or e["date"] <= args.until]
                print(f"  {len(mtgo_events)} event(s) on or before {args.until}")

            fresh = [e for e in mtgo_events if fetch_mtgo_json.event_key(e["url"]) not in have]
            unread = len(fresh)
            for evt in fresh[:int(config.get("mtgo_max_events", 20))]:
                try:
                    evt["decks"] = fetch_mtgo_site_decklists(page, evt["url"])
                except Exception as e:
                    print(f"    {str(e).splitlines()[0]}")
                    continue
                if evt["decks"]:
                    got.append(evt)
                    print(f"  {evt['name']}: {len(evt['decks'])} decks")
            if not got and (unread or not mtgo_events):
                print("  mtgo.com gave nothing new. Trying MTGGoldfish, which mirrors it")
                use_goldfish = True

        # ── LAST RESORT: MTGGoldfish ───────────────────────────────────────
        if use_goldfish:
            print(f"\n=== MTGGoldfish — {fmt} on MTGO ===")
            for url in (goldfish_url, goldfish_url.replace("&commit=", "&tournament_name=league&commit=")):
                try:
                    for evt in goldfish_events(page, url, since_date):
                        if evt["url"] in have or (args.until and evt["date"] > args.until):
                            continue
                        have.add(evt["url"])
                        evt["decks"] = goldfish_decks(page, evt["url"])
                        if evt["decks"]:
                            got.append(evt)
                            print(f"  {evt['date']} {evt['name']}: {len(evt['decks'])} decks")
                except Exception as e:  # what came before it is kept
                    print(f"  MTGGoldfish: {str(e).splitlines()[0]}")

        ctx.close()
        browser.close()

    # ── Write outputs, by the plain fetch's own hand: one store, one log, one note ─────────────────
    for path, is_league in ((leagues, True), (challenges, False)):
        fetch_mtgo_json.merge(path, [e for e in got if (e["event_type"] == "5-0") is is_league])
    decks = sum(len(e["decks"]) for e in got)
    if got:
        fetch_mtgo_json.append_log(log, got)
        append_run_note(
            os.path.join(out_dir, os.path.basename(log).replace(".csv", ".md")), title=f"MTGO deck log: {fmt}",
            intro=f"MTGO {fmt} 5-0 league lists and Challenge finishers, appended by every run that adds events.",
            fmt=fmt, run_date=datetime.now(), events=got,
            decks=Counter(d["deck"] for e in got for d in e["decks"]).most_common())  # fmt: skip
    mirrored = sum(e.get("source") == fetch_mtgo_json.STAND_IN for e in got)
    print(f"\nDone. {len(got)} event(s), {decks} deck(s) this run, {mirrored} of the events from MTGGoldfish.")

    if got or (SITE_ANSWERED and not unread):
        what = f"{len(got)} new event(s), read in a browser" if got else f"no new {fmt} events listed"
        gap = "mtgo.com only answered a browser, so its new events came without records"
        if mirrored:
            gap = f"mtgo.com didn't answer, so {mirrored} event(s) came from MTGGoldfish, without records"
        event_index.note_status(data_dir, "mtgo.com", True, what, len(got), gap=gap if got else None)
    else:
        event_index.note_status(data_dir, "mtgo.com", False, "neither mtgo.com nor MTGGoldfish gave any lists", 0)
        print("  ! Nothing answered: this run read no lists from either site.")
        sys.exit(1)


if __name__ == "__main__":
    main()
