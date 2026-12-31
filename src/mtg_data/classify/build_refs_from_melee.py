#!/usr/bin/env python3
"""
build_refs_from_melee.py - Build archetype_refs.json from melee.gg deck URLs.

Reads archetype name + deck URL pairs from melee pairings CSVs, scrapes the
card lists, detects mislabeled decks (where the melee label disagrees with
what the cards actually match), and writes archetype_refs.json.

Self-healing: new archetypes appear automatically as soon as melee players
start labeling their decks.

Outputs:
  archetype_refs.json                       -- archetype reference card lists
  melee_deck_cache.json                     -- scraped card data (avoids re-scraping)
  (project)/[C] Mislabeled Decks YYYY-MM-DD.md  -- with --mislabels: suspect labels to rule on

Usage:
  python mtg.py build-refs-from-melee                 # scrape new URLs, rebuild refs
  python mtg.py build-refs-from-melee --dry-run       # show what would be scraped
  python mtg.py build-refs-from-melee --rebuild-only  # rebuild from cache, no scraping
  python mtg.py build-refs-from-melee --max-per-arch 5  # cap N decks scraped per archetype
  python mtg.py build-refs-from-melee --min-decks 5   # require N cached decks to build a ref
"""

import argparse
import csv
import glob
import os
import sys
import time
from collections import Counter
from datetime import date

# NOTE: Playwright is imported lazily inside the scraping function (see
# fetch_decklists) so the --rebuild-only path and --help work without it.

if sys.stdout.encoding and sys.stdout.encoding.lower() != "utf-8":
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    sys.stderr.reconfigure(encoding="utf-8", errors="replace")


from mtg_data.classify import classifier, refs_store
from mtg_data.core import cardnames, progress, store
from mtg_data.core import era as _era
from mtg_data.core.paths import default_data_dir, default_output_dir
from mtg_data.core.stats import normalize as _alias
from mtg_data.core.stats import only_colours
from mtg_data.ingest import build_card_pool
from mtg_data.ingest.browser import launch as launch_browser
from mtg_data.quality import validate_events as ve

# Data is read from MTG_DATA_DIR (defaults to the checkout root, the flat
# single-format workflow). setup_workspace.py sets it per format.
DATA_DIR     = default_data_dir()
# Mislabeled-decks report written next to the data by default.
# Set MTG_OUTPUT_DIR to write it elsewhere (e.g. your vault project folder).
_PROJECT_DIR = default_output_dir()

REFS_FILE    = os.path.join(DATA_DIR, "archetype_refs.json")
CACHE_FILE   = os.path.join(DATA_DIR, "melee_deck_cache.json")

MIN_DECKS_FOR_REF = 3   # fewer than this and we can't reliably build a ref


# ─── I/O helpers ──────────────────────────────────────────────────────────────

def load_cache():
    return store.read(CACHE_FILE, {})


def save_cache(cache):
    store.write(CACHE_FILE, cache, indent=2)


def load_refs():
    return refs_store.load(REFS_FILE)


def save_refs(archetypes, replace=False):
    """
    Merge this run's references into the file. Never replaces the whole set.

    A rebuild only sees the archetypes it has enough cached decks for, so
    replacing meant every reference below MIN_DECKS_FOR_REF vanished on every
    run. refs_store keeps them and only overwrites a label when this run has
    at least as many decklists behind it. Pass replace=True for a deliberate
    reset; it backs the old file up first.
    """
    return refs_store.save(
        REFS_FILE, archetypes,
        source="melee-cache",
        replace=replace,
        thresholds={
            "min_coverage": classifier.MIN_COVERAGE,
            "min_containment": classifier.MIN_CONTAINMENT,
            "min_margin": classifier.MIN_MARGIN,
            "note": "Set by classifier.py. coverage = matched/reference size, "
                    "containment = matched/deck size, margin = coverage over the "
                    "runner-up. The old raw 45-of-60 rule is retired: references "
                    "range from 15 to 63 slots, so a raw bar made small ones "
                    "impossible to match.",
        },
    )


# ─── URL collection from pairings CSVs ────────────────────────────────────────

def collect_deck_urls():
    """
    Read all melee_*_pairings.csv files. Return:
      {deck_url: {archetype, player, tournament}}
    Only the first occurrence of each URL is kept (duplicates appear across rounds).
    """
    pattern = os.path.join(DATA_DIR, "melee_*_pairings.csv")
    csv_files = sorted(glob.glob(pattern))

    url_map = {}   # url -> {archetype, player, tournament}
    unreadable = []
    for path in csv_files:
        # One unreadable file used to abort the whole rebuild. OneDrive
        # placeholders and locked files both raise OSError here, and losing
        # every reference because one CSV wasn't hydrated is a bad trade.
        # Quarantined events are already invisible: validate_events.py renames
        # them *.quarantined.csv, which this glob doesn't match.
        try:
            with open(path, encoding="utf-8") as f:
                rows = list(csv.DictReader(f))
        except OSError as e:
            unreadable.append((os.path.basename(path), str(e)))
            continue
        for row in rows:
            for side in ("1", "2"):
                url  = row.get(f"player{side}_deck_url", "").strip()
                arch = row.get(f"player{side}_deck",     "").strip()
                player = row.get(f"player{side}", "").strip()
                tourn  = row.get("tournament_name", "").strip()
                if url and arch and url not in url_map:
                    url_map[url] = {
                        "archetype":   arch,
                        "player":      player,
                        "tournament":  tourn,
                    }

    read_ok = len(csv_files) - len(unreadable)
    print(f"Collected {len(url_map)} unique deck URLs from {read_ok} pairings file(s)")
    if unreadable:
        print(f"  WARNING: {len(unreadable)} file(s) could not be read and were skipped:")
        for name, err in unreadable[:6]:
            print(f"    {name}  ({err.split(':')[0]})")
        if len(unreadable) > 6:
            print(f"    ...and {len(unreadable) - 6} more")
        print("    On OneDrive this means cloud-only placeholders. Mark the data "
              "folder 'Always keep on this device' and re-run for complete refs.")
    return url_map


RETRY_DAYS = 14  # a list that failed before 2026-12-31 is asked for once more after this long


def retry(entry, today=None):
    """Is a cached list worth asking for again? Only one that failed before 2026-12-31, and long enough ago. Until then
    a list melee.gg turned away, as it does a browser it takes for a robot, was put down as private for good. Since then
    a list it says isn't there is marked gone, and one it didn't answer for isn't put down at all."""
    if not entry.get("failed") or entry.get("gone"):
        return False
    try:
        age = ((today or date.today()) - date.fromisoformat(entry.get("scraped_at") or "")).days
    except ValueError:
        return True
    return age >= RETRY_DAYS


def prioritize_urls(url_map, cache, max_per_arch):
    """
    From url_map, pick URLs not yet in cache, capped at max_per_arch per archetype.
    Archetypes are ordered by their total unique-deck count (most-played first) so
    we bootstrap the common archetypes before the long tail.

    The cap counts lists from the events in the pool now, which is the current era.
    Until 4.0.0 it counted every list ever cached, so a deck that had its ten from
    the last set never got one from this one: of 20 Selesnya Landfall lists in Star
    Trek's first events, none was fetched.

    A name that's only colours says nothing about the deck, so those lists are all read. In Premodern that's most of
    them.
    """
    arch_url_count = Counter(info["archetype"] for info in url_map.values())

    # Group uncached URLs by archetype (most-played arch first)
    arch_uncached = {}
    for url, info in url_map.items():
        if url in cache and not retry(cache[url]):
            continue
        arch = info["archetype"]
        arch_uncached.setdefault(arch, []).append((url, info))

    to_scrape = {}
    for arch in sorted(arch_uncached, key=lambda a: -arch_url_count[a]):
        slots = arch_uncached[arch]
        if max_per_arch is not None and not only_colours(arch):
            # How many of this archetype's lists from these events are already in cache?
            cached_this_arch = sum(
                1 for url, info in url_map.items()
                if info["archetype"] == arch and url in cache and not cache[url].get("failed")
            )
            remaining = max(0, max_per_arch - cached_this_arch)
            slots = slots[:remaining]
        for url, info in slots:
            to_scrape[url] = info

    return to_scrape


# ─── Reading decklists ─────────────────────────────────────────────────────────
# One melee.gg page is opened, and every list is asked for from inside it, a few at a time, as the page's own scripts
# would ask for anything. That's the browser melee.gg lets in, with its cookies, without loading a page and its pictures
# for every list. Until 2026-12-31 a PC loaded each list's page in turn and the phone asked for one at a time: a new
# format's few hundred lists took most of an hour on a phone, with its window on the first list the whole time.

AT_ONCE = 4  # lists asked for at once. A browser opening one page asks for more than this
BATCH = 16  # lists a turn: the progress line, the cache saved, and a look at how melee.gg is answering
GAP = 150  # milliseconds each of those waits between its lists: melee.gg is somebody else's server
EACH = 12000  # milliseconds a list gets before it's given up on, which keeps a turn inside window.py's minute
PATIENCE = (10, 30, 90)  # seconds to wait after a turn melee.gg mostly didn't answer, before it's left for next time
GONE = {404, 410}  # a list melee.gg says isn't there: private or deleted, and not asked for again

# Verified against melee.gg DOM 2026-06-13:
#   .decklist-category        -- one per card type section (Creature, Sorcery, ..., Sideboard)
#   .decklist-category-title  -- section heading text, e.g. "Sideboard (15)"
#   .decklist-record          -- one per card line
#   .decklist-record-quantity -- card count (span, innerText = "4")
#   .decklist-record-name     -- card name (anchor)
_PARSE_JS = r"""page => {
    const main = {}, side = {};
    let inSide = false;
    for (const cat of page.querySelectorAll('.decklist-category')) {
        const title = (cat.querySelector('.decklist-category-title')?.innerText || '').toLowerCase().trim();
        if (title.startsWith('sideboard')) inSide = true;
        for (const rec of cat.querySelectorAll('.decklist-record')) {
            const qty  = parseInt(rec.querySelector('.decklist-record-quantity')?.innerText || '0');
            const name = (rec.querySelector('.decklist-record-name')?.innerText || '').trim();
            if (!qty || !name || name.length > 80) continue;
            if (inSide) { side[name] = (side[name] || 0) + qty; }
            else        { main[name] = (main[name] || 0) + qty; }
        }
    }
    return { mainboard: main, sideboard: side };
}"""

# Each answer: {cards}, {status} for a page melee.gg wouldn't give, or {error} when nothing came back in time.
_READ_JS = r"""async ({ urls, atOnce, gap, each }) => {
    const parse = (""" + _PARSE_JS + r""");
    const out = new Array(urls.length).fill(null), pause = ms => new Promise(r => setTimeout(r, ms));
    let next = 0;
    async function one(url) {
        const quit = new AbortController(), timer = setTimeout(() => quit.abort(), each);
        try {
            const got = await fetch(url, { signal: quit.signal, credentials: "same-origin" });
            if (!got.ok) return { status: got.status };
            return { cards: parse(new DOMParser().parseFromString(await got.text(), "text/html")) };
        } catch (e) {
            return { error: String(e && e.name === "AbortError" ? "no answer" : e && e.message || e) };
        } finally { clearTimeout(timer); }
    }
    async function asker() {
        while (next < urls.length) { const i = next++; out[i] = await one(urls[i]); await pause(gap); }
    }
    await Promise.all(Array.from({ length: Math.min(atOnce, urls.length) }, asker));
    return out;
}"""


def read_decklists(page, urls, at_once=AT_ONCE):
    """[answer] for urls, in order, from a melee.gg page that's open: {cards}, {status} or {error}. All of them {error}
    when the page itself didn't answer in time."""
    # The page went, or took too long: nothing from this turn is known. window.py's Closed, for a window somebody shut,
    # isn't an Exception, and goes on up: there's nothing to try again.
    try:
        got = page.evaluate(_READ_JS, dict(urls=list(urls), atOnce=at_once, gap=GAP, each=EACH))
    except Exception as e:
        return [{"error": f"{type(e).__name__}: {e}"} for _ in urls]
    if isinstance(got, list) and len(got) == len(urls):
        return got
    return [{"error": "an answer that wasn't a list"} for _ in urls]


def _whole(got):
    """A list as the cache keeps it, or None when it's too short to be one."""
    cards = cardnames.deck(got)
    main_total = sum(cards["mainboard"].values()) if cards["mainboard"] else 0
    if main_total < 50:
        return None
    return cards


def _open(page, urls):
    """Put the page on melee.gg: the first list that opens. True when one did."""
    for url in list(urls)[:3]:
        try:
            got = page.goto(url, wait_until="domcontentloaded", timeout=30000)
        except Exception as e:  # Playwright's timeouts and window.py's aren't the same class
            print(f"  melee.gg didn't open {url[-36:]}: {type(e).__name__}")
            continue
        status = getattr(got, "status", 200) if got is not None else 200
        if status < 400:
            return True
        print(f"  melee.gg answered {status} for {url[-36:]}")
    return False


def scrape_new_urls(to_scrape, cache, page=None):
    """
    Read the lists in to_scrape ({url: info}) into cache. Returns (read, private, unread): unread are left for the
    next update, because melee.gg stopped answering. A list melee.gg says it hasn't got is noted as failed and not
    asked for again; one it didn't answer for is noted nowhere, so it's asked for next time.
    """
    if not to_scrape:
        print("Nothing new to read.")
        return 0, 0, 0
    if page is None:
        return _with_a_browser(to_scrape, cache)

    queue, total = list(to_scrape), len(to_scrape)
    read = private = 0
    at_once, troubled, missed = AT_ONCE, 0, Counter()
    print(f"\nReading {total} decklists from melee.gg, {AT_ONCE} at a time...")
    progress.tell(0, total, "Reading decklists", page)
    if not _open(page, queue):
        print("melee.gg wouldn't open a decklist page. They're left for the next update.")
        return 0, 0, total
    i = 0
    while i < len(queue):
        turn = queue[i : i + BATCH]
        unanswered = []
        for url, got in zip(turn, read_decklists(page, turn, at_once), strict=True):
            got, info = got or {}, to_scrape[url]
            if got.get("cards") is None and got.get("status") not in GONE:
                unanswered.append((url, got.get("status") or got.get("error") or "nothing"))
                continue
            # a page that came and holds no full list is a private or deleted one, as much as a 404 is
            cards = _whole(got["cards"]) if got.get("cards") else None
            kept = cards or {"mainboard": {}, "sideboard": {}}
            cache[url] = dict(archetype=info["archetype"], player=info["player"], tournament=info["tournament"],
                              mainboard=kept["mainboard"], sideboard=kept["sideboard"],
                              scraped_at=date.today().isoformat(), failed=cards is None)  # fmt: skip
            if cards is None:
                cache[url]["gone"] = True  # melee.gg said so: never asked for again
            read, private = read + bool(cards), private + (cards is None)
        if len(unanswered) * 2 > len(turn):  # mostly not answering: a rate limit, or a check for people
            troubled += 1
            left = total - read - private
            if troubled > len(PATIENCE):
                why = Counter(str(w) for _u, w in unanswered).most_common(1)[0][0]
                print(f"  melee.gg stopped answering ({why}). {left} lists are left for the next update.")
                save_cache(cache)
                return read, private, left
            print(f"  melee.gg answered {len(turn) - len(unanswered)} of {len(turn)}: one at a time from here, in "
                  f"{PATIENCE[troubled - 1]} s")  # fmt: skip
            at_once = 1
            time.sleep(PATIENCE[troubled - 1])
            queue[i : i + len(turn)] = [u for u, _w in unanswered]  # what did come is kept: the rest, again
            continue
        troubled = 0
        for url, _why in unanswered:  # a few that didn't come get one more go, at the end
            missed[url] += 1
            if missed[url] < 2:
                queue.append(url)
        i += len(turn)
        save_cache(cache)
        progress.tell(read + private, total, "Reading decklists", page)
    left = total - read - private
    tail = f", {left} not answered: next time" if left else ""
    print(f"Read {read} decklists. {private} private or deleted{tail}.")
    return read, private, left


def _with_a_browser(to_scrape, cache):
    """scrape_new_urls in a browser of its own: Playwright's on a PC, the app's window on a phone (window.py)."""
    # Lazy import so --rebuild-only and --help work without Playwright installed.
    try:
        from playwright.sync_api import sync_playwright
    except ImportError:
        sys.exit("Playwright is required to read melee.gg. Install it with:\n"
                 "    pip install playwright\n"
                 "    playwright install chromium\n"
                 "Or run setup_workspace.py, which offers to install it for you.")
    # The same browser the events are read with (melee_scraper.py): a window you can see, as melee.gg turns away one
    # nobody can (ingest/browser.py), going by its own name. On a phone, the app's own window.
    with sync_playwright() as pw:
        browser = launch_browser(pw, headless=False)
        ctx = browser.new_context()
        page = ctx.new_page()
        try:
            return scrape_new_urls(to_scrape, cache, page)
        finally:
            ctx.close()
            browser.close()


# ─── Ref building ─────────────────────────────────────────────────────────────

def build_ref_from_decks(decks):
    """
    Modal copy count per card, only for cards appearing in >50% of decks.
    Same algorithm as classify_decks.py — keep them in sync.
    """
    n = len(decks)
    if n == 0:
        return {}

    card_counts = {}
    for deck in decks:
        for card, count in deck.get("mainboard", {}).items():
            # Normalize DFC names ("Front // Back" -> "Front") so refs
            # built from melee data match MTGO exports and vice versa.
            norm = card.split(" // ")[0].strip()
            card_counts.setdefault(norm, []).append(count)

    ref = {}
    for card, counts in card_counts.items():
        if len(counts) / n > 0.5:
            ref[card] = Counter(counts).most_common(1)[0][0]

    return ref


def era_filter(fmt="Standard"):
    """
    (pool, banned) for the current era, or (None, set()) if unavailable.

    The decklist cache is never cleaned. validate_events.py quarantines events
    out of the CSVs, but the decks from those events stay cached forever, so a
    rebuild happily builds references for Modern archetypes and pre-ban builds
    and then classifies live Standard decks against them. A rebuild on
    2026-08-29 produced 45 references, 6 of them Modern (Abzan Devoted Druid
    Combo, Boros Energy, Esper Blink, Gruul Broodscale, Mono-Green Amulet
    Titan, W-U-B-G Goryo's). Filter here instead.
    """
    try:
        e = _era.resolve_era(fmt=fmt)
        cutoff = e.get("start")
        pool, _ = build_card_pool.load_pool(fmt, DATA_DIR)
        return pool, ve.banned_as_of(fmt, cutoff)
    except Exception as exc:
        # Building without the guard lets off-format and banned decks into the
        # references. That used to happen silently; now it says so.
        print(f"WARNING: era guard unavailable ({exc}). References built on this "
              "run are not filtered for format or bans.", file=sys.stderr)
        return None, set()


def deck_belongs(mainboard, pool, banned):
    """True when a cached deck is legal in the format and free of banned cards."""
    names = {str(c).strip().lower() for c in (mainboard or {})}
    if not names:
        return False
    if banned and (names & banned):
        return False
    if pool is None:
        return True
    legal = len(names & pool) / len(names)
    return legal >= 0.95


def build_refs_from_cache(cache, min_decks, fmt="Standard", current=(), era_start=None):
    """
    Group cached (non-failed) decks by archetype, build a ref for each.
    Archetypes with fewer than min_decks usable decks are skipped.

    `current`: the URLs of decks played in the current era. An archetype with
    min_decks of those is built from them alone and stamped with the era, which
    is what lets it replace a reference resting on more lists from the last set.
    Otherwise every legal list on file is used, as before.

    Decks from another format or another era are dropped first — a reference
    is what live decks get matched against, so poisoning it is worse than
    having fewer references.
    """
    pool, banned = era_filter(fmt)
    if pool is None:
        print("  NOTE: no card pool on file, so off-format decks can't be filtered "
              "out of the references. Run python mtg.py build-card-pool.")

    arch_decks, now = {}, {}
    dropped = 0
    for url, data in cache.items():
        if data.get("failed") or not data.get("mainboard"):
            continue
        if not deck_belongs(data.get("mainboard"), pool, banned):
            dropped += 1
            continue
        arch_decks.setdefault(data["archetype"], []).append(data)
        if url in current:
            now.setdefault(data["archetype"], []).append(data)

    if dropped:
        print(f"  Dropped {dropped} cached deck(s) from another format or era "
              "before building references.")

    refs = {}
    skipped = []
    for arch, decks in sorted(arch_decks.items()):
        if len(decks) < min_decks:
            skipped.append((arch, len(decks)))
            continue
        fresh = era_start is not None and len(now.get(arch, ())) >= min_decks
        decks = now[arch] if fresh else decks
        ref = build_ref_from_decks(decks)
        if ref:
            refs[arch] = refs_store.make_entry(
                ref,
                notes=f"Built from {len(decks)} melee.gg decklist(s)",
                decks=len(decks),
                source="melee-cache",
                era=era_start if fresh else None,
            )
            print(f"  {arch:40s} {len(ref):3d} core cards from {len(decks):4d} lists{'' if fresh else ' (any era)'}")

    if skipped:
        print(f"\nSkipped {len(skipped)} archetype(s) with < {min_decks} cached decks. "
              "Any that already have a reference keep it — this run just has nothing "
              "better to offer:")
        for arch, n in sorted(skipped, key=lambda x: -x[1])[:10]:
            print(f"  {arch}: {n}")
        if len(skipped) > 10:
            print(f"  ... and {len(skipped)-10} more")

    return refs


# ─── Mislabel detection ────────────────────────────────────────────────────────

def detect_mislabels(cache, refs):
    """
    Compare each cached deck's melee label against card-based classification.

    Flags two tiers:
      high  — the cards match a DIFFERENT archetype confidently
      low   — the label's own reference fits badly and another fits better

    Labels are compared after alias folding, so "Izzet" against a deck the cards
    call "Izzet Spellementals" is not a mislabel, it's the same deck under an
    organizer's shorthand. Flagging those was a large part of what made the
    queue unactionable.

    Returns sorted list of mislabel dicts (high confidence first).
    """
    mislabels = []
    no_ref_archs = set()

    for url, data in cache.items():
        if data.get("failed") or not data.get("mainboard"):
            continue

        labeled = data["archetype"]
        main    = data["mainboard"]

        canon = _alias(labeled)
        if canon not in refs:
            no_ref_archs.add(labeled)
            continue

        labeled_score, labeled_ratio, _ = classifier.score_one(main, refs[canon])

        verdict = classifier.classify(main, refs)
        card_arch, card_score, card_ratio = (
            verdict.archetype, verdict.matched, verdict.coverage)

        differs = card_arch and _alias(card_arch) != canon
        mislabel = None
        if differs and verdict.status == "confident":
            mislabel = "high"
        elif (differs
              and labeled_ratio < classifier.UNCERTAIN_COVERAGE
              and card_ratio >= classifier.UNCERTAIN_COVERAGE):
            mislabel = "low"

        if mislabel:
            mislabels.append({
                "confidence":    mislabel,
                "url":           url,
                "player":        data.get("player", ""),
                "tournament":    data.get("tournament", ""),
                "labeled_arch":  labeled,
                "labeled_score": labeled_score,
                "labeled_ratio": labeled_ratio,
                "card_arch":     card_arch,
                "card_score":    card_score,
                "card_ratio":    card_ratio,
                "mainboard":     main,
            })

    # High confidence first, then by score gap descending
    mislabels.sort(key=lambda m: (0 if m["confidence"] == "high" else 1,
                                  -(m["card_score"] - m["labeled_score"])))

    if no_ref_archs:
        print(f"  {len(no_ref_archs)} archetype(s) in cache have no ref yet "
              f"(mislabel check skipped): "
              + ", ".join(sorted(no_ref_archs)[:5])
              + ("..." if len(no_ref_archs) > 5 else ""))

    return mislabels


def write_mislabel_report(mislabels, run_date_str):
    if not mislabels:
        print("No mislabeled decks detected.")
        return None

    path = os.path.join(
        _PROJECT_DIR,
        f"[C] Mislabeled Decks {run_date_str}.md",
    )

    high = [m for m in mislabels if m["confidence"] == "high"]
    low  = [m for m in mislabels if m["confidence"] == "low"]

    lines = [
        "---",
        "author: claude",
        "type: note",
        "project: MTG Tournament Analysis Skill",
        f"date: {run_date_str}",
        "tags: [mtg, melee, mislabel-review]",
        "---",
        "",
        f"# Melee mislabeled deck review — {run_date_str}",
        "",
        "Decks where the player-assigned melee archetype label disagrees with",
        "the card-based classification against archetype_refs.json.",
        "",
        "**High confidence** — card match is confident (>=45/60 slots) to a *different* archetype.",
        "**Low confidence** — labeled archetype scores poorly (<30 slots); another fits better (30–44).",
        "",
        f"High confidence: {len(high)}  |  Low confidence: {len(low)}",
        "",
        "## How to correct these",
        "",
        "Type the right name on a deck's `Decision:` line, then run `python mtg.py apply-corrections`. A line left",
        "blank rules on nothing: until then the numbers go by the card match.",
        "",
        "When one name is wrong for a whole group of decks, `python mtg.py deck-rule` settles them all at once.",
        "",
        "Corrections are written to `archetype_overrides.json`, keyed by decklist URL,",
        "and reapplied after every scrape. Editing melee_deck_cache.json by hand does",
        "not survive a rescrape; this does.",
        "",
        "---",
        "",
    ]

    for section_label, section in [("High confidence mislabels", high),
                                    ("Low confidence flags", low)]:
        if not section:
            continue
        lines += [f"## {section_label}", ""]
        for m in section:
            top5 = ", ".join(
                f"{v}x {k}"
                for k, v in sorted(m["mainboard"].items(), key=lambda x: -x[1])[:5]
            )
            lines += [
                f"### {m['player']} — {m['tournament']}",
                f"URL: {m['url']}",
                f"Melee label : **{m['labeled_arch']}**"
                f"  ({m['labeled_score']}/60 slots, {m['labeled_ratio']*100:.0f}%)",
                f"Card match  : **{m['card_arch']}**"
                f"  ({m['card_score']}/60 slots, {m['card_ratio']*100:.0f}%)",
                "",
                f"Top mainboard: {top5}",
                "",
                "Decision:",
                "",
                "---",
                "",
            ]

    # Never overwrite a review note that already exists. It's a vault note the
    # user edits by hand, and a second run on the same day would erase every
    # Decision line typed since the first one. apply_corrections.py globs
    # "[C] Mislabeled Decks *.md", so a suffixed file is still picked up.
    if os.path.exists(path):
        n = 2
        while True:
            alt = os.path.join(
                _PROJECT_DIR, f"[C] Mislabeled Decks {run_date_str} (run {n}).md")
            if not os.path.exists(alt):
                break
            n += 1
        print(f"  A review note for {run_date_str} already exists and may carry "
              f"hand-typed decisions, so this run wrote a separate file.")
        path = alt

    with open(path, "w", encoding="utf-8") as f:
        f.write("\n".join(lines))

    print(f"Mislabel report: {os.path.basename(path)}")
    print(f"  High confidence: {len(high)},  Low confidence: {len(low)}")
    return path


# ─── main ──────────────────────────────────────────────────────────────────────

def parse_args():
    p = argparse.ArgumentParser(
        description=__doc__,
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    p.add_argument("--dry-run",      action="store_true",
                   help="Show what would be scraped; don't fetch anything")
    p.add_argument("--rebuild-only", action="store_true",
                   help="Rebuild refs from cache without any new scraping")
    p.add_argument("--max-per-arch", type=int, default=10, metavar="N",
                   help="Max new deck URLs to scrape per archetype per run (default 10)")
    p.add_argument("--min-decks",    type=int, default=MIN_DECKS_FOR_REF, metavar="N",
                   help=f"Min cached decks needed to build a ref (default {MIN_DECKS_FOR_REF})")
    p.add_argument("--mislabels",    action="store_true",
                   help="Also write a note of this era's decks whose cards disagree with their melee label, to rule on "
                        "one by one. The numbers already go by the cards, so nothing waits on it")
    p.add_argument("--no-mislabel",  action="store_true", help=argparse.SUPPRESS)  # what older scripts pass
    p.add_argument("--replace-refs", action="store_true",
                   help="Throw away every existing reference and keep only what this "
                        "run built. Backs up to archetype_refs.pre-replace.json first. "
                        "This is a reset, not a rebuild — the default merges.")
    return p.parse_args()


def main():
    args = parse_args()
    run_date_str = date.today().isoformat()

    # ── 1. Collect URLs from pairings CSVs ────────────────────────────────────
    url_map = collect_deck_urls()

    arch_url_counts = Counter(info["archetype"] for info in url_map.values())
    print("\nTop archetypes by unique deck count:")
    for arch, n in arch_url_counts.most_common(15):
        print(f"  {n:4d}  {arch}")

    # ── 2. Load cache ─────────────────────────────────────────────────────────
    cache = load_cache()
    cached_ok  = sum(1 for d in cache.values() if not d.get("failed"))
    cached_err = sum(1 for d in cache.values() if d.get("failed"))
    print(f"\nCache: {cached_ok} scraped OK, {cached_err} failed, "
          f"{sum(u not in cache for u in url_map)} of these events' lists not yet seen")

    # ── 3. Dry run ────────────────────────────────────────────────────────────
    if args.dry_run:
        to_scrape = prioritize_urls(url_map, cache, args.max_per_arch)
        print(f"\nDry run — would scrape {len(to_scrape)} URLs "
              f"(max {args.max_per_arch}/archetype):")
        prev_arch = None
        for url, info in list(to_scrape.items())[:30]:
            arch = info["archetype"]
            if arch != prev_arch:
                print(f"\n  [{arch}]")
                prev_arch = arch
            print(f"    {info['player']:25s}  {url[-36:]}")
        if len(to_scrape) > 30:
            print(f"\n  ... and {len(to_scrape) - 30} more")
        return

    # ── 4. Scrape new URLs ────────────────────────────────────────────────────
    unread = 0
    if not args.rebuild_only:
        to_scrape = prioritize_urls(url_map, cache, args.max_per_arch)
        if to_scrape:
            _read, _private, unread = scrape_new_urls(to_scrape, cache)
            save_cache(cache)
            print(f"Cache saved: {len(cache)} total entries")
        else:
            print("All URLs already cached — skipping scrape step")

    # ── 5. Build refs ─────────────────────────────────────────────────────────
    print(f"\nBuilding archetype refs (min {args.min_decks} decks required)...")
    # Until 4.0.0 every format's lists were judged by Standard's card pool here.
    fmt = os.environ.get("MTG_FORMAT", "Standard").strip() or "Standard"
    try:
        era_start = _era.resolve_era(fmt=fmt)["start_str"]
    except Exception:  # era_filter says so; without one, every list counts the same
        era_start = None
    refs = build_refs_from_cache(cache, args.min_decks, fmt=fmt, current=url_map, era_start=era_start)

    if not refs:
        print("No refs built — run without --rebuild-only or check cache.")
        return 2 if unread else 0

    # ── 6. Merge this run's refs into the file ────────────────────────────────
    save_refs(refs, replace=args.replace_refs)
    merged = load_refs()

    # ── 7. Mislabel detection ─────────────────────────────────────────────────
    # Against the merged set, not just what this run rebuilt. A deck matching a
    # reference built three scrapes ago is still mislabelled today, and checking
    # only this run's refs quietly stopped flagging it.
    if args.mislabels and merged:
        newest = max((r.get("era") or "" for r in merged.values()), default="")
        merged = {n: r for n, r in merged.items() if r.get("pinned") or (r.get("era") or "") == newest}
        cache = {u: d for u, d in cache.items() if u in url_map}
        print(f"\nChecking for mislabeled decks across this era's {len(cache)} cached decks "
              f"against {len(merged)} reference(s)...")
        mislabels = detect_mislabels(cache, merged)
        print(f"  {len(mislabels)} potential mislabel(s) found")
        write_mislabel_report(mislabels, run_date_str)
    return 2 if unread else 0  # it ran, and some lists are still to come: refresh calls that "look", and goes on


if __name__ == "__main__":
    sys.exit(main())
