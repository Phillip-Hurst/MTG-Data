#!/usr/bin/env python3
"""
melee_scraper.py — scrape round pairings and standings from melee.gg.

Intercepts melee.gg's API calls as round tabs are clicked to discover all
RoundIds, then uses page.evaluate() to fetch the full paginated data for
each round (GetRoundMatches + GetRoundStandings, length=1000).

Usage:
    python mtg.py melee-scraper 393283 339227
    python mtg.py melee-scraper 393283 --headed     # watch the browser
    python mtg.py melee-scraper 393283 --debug      # print API activity
    python mtg.py melee-scraper 393283 --dump-json  # save raw API responses

Output (every file tagged with the format slug, e.g. "standard"):
    melee_{fmt}_{id}_pairings.csv   — one row per match, per round
    melee_{fmt}_{id}_standings.csv  — one row per player (final standings)
    melee_{fmt}_all_pairings.csv    — combined across all tournaments
    melee_{fmt}_all_standings.csv   — combined across all tournaments
"""

import argparse
import csv
import glob
import json
import os
import re
import sys
import time

from playwright.sync_api import TimeoutError as PWTimeout
from playwright.sync_api import sync_playwright

from mtg_data.core import events as event_index
from mtg_data.core.paths import ROOT_DIR, resolve_data_dir, resolve_output_dir
from mtg_data.core.stats import settle_decks
from mtg_data.ingest.browser import launch as launch_browser
from mtg_data.ingest.paging import row_key, set_paging
from mtg_data.quality import combine_events

# Windows consoles default to cp1252 and choke on the ✓/✗/→ and accented
# characters printed below. Force UTF-8 where the stream supports it. This runs
# before any print() and matters doubly because fetch_melee.py launches this as a
# subprocess — an encode crash here would surface only as an opaque exit code.
for _stream in (sys.stdout, sys.stderr):
    try:
        _stream.reconfigure(encoding="utf-8")
    except (AttributeError, ValueError):
        pass

# ── config ─────────────────────────────────────────────────────────────────────

# Format this run is scraping (fetch_melee.py passes MTG_FORMAT via subprocess
# env). Every output file is tagged with the slug so formats never share a
# filename, even when they share a folder.
_MTG_FORMAT  = os.environ.get("MTG_FORMAT", "Standard").strip() or "Standard"
_FMT_SLUG    = _MTG_FORMAT.lower()
# Where scraped CSVs are read and written: MTG_DATA_DIR if set (the generated
# scrape.bat does this), else the per-format folder from mtg_workspace.json if
# setup_workspace.py built one, else the checkout root. So a by-hand run still sorts into
# the right format folder.
DATA_DIR     = resolve_data_dir(_MTG_FORMAT, ROOT_DIR)
# Project folder (where [C] *.md notes live), resolved the same way.
PROJECT_DIR  = resolve_output_dir(_MTG_FORMAT, ROOT_DIR)
BASE_URL     = "https://melee.gg/Tournament/View/{}"
PLAYOFF_TABS = ["Quarterfinals", "Semifinals", "Finals"]
MAX_ROUNDS   = 20

# Player floor that lets an event onto melee in the first place (mirrors
# MIN_PLAYERS in fetch_melee.py). Used only to flag whether a decklist-less
# event was big enough to be worth chasing lists for later.
MELEE_MIN_PLAYERS = 30

# Pagination: melee's DataTables endpoints page on start/length. A single
# length=1000 POST silently truncates any round bigger than that (it has
# happened on 1k+ player opens). Page through on recordsTotal instead.
PAGE_LEN     = 500
MAX_PAGES    = 50   # hard ceiling: 25k rows/round, can never spin forever

PAIRING_FIELDS = [
    "tournament_id", "tournament_name", "round", "table_num",
    "player1", "player1_deck", "player1_deck_url",
    "player2", "player2_deck", "player2_deck_url",
    "result", "winner",
]
STANDING_FIELDS = [
    "tournament_id", "tournament_name", "round",
    "rank", "player", "deck_name", "deck_url",
    "match_record", "game_record", "points",
    "omw_pct", "tgw_pct", "ogw_pct",
]


# ── cookie consent ─────────────────────────────────────────────────────────────

def dismiss_cookie_banner(page):
    for sel in [
        "#necessaryOnlyButton", "button:has-text('Necessary cookies only')",
        "button:has-text('Accept All')", "button:has-text('Accept all')",
        "button:has-text('Accept')",     "button:has-text('I Agree')",
        "button:has-text('Agree')",      "button:has-text('OK')",
        "[class*='consent'] button",     "[class*='cookie'] button",
    ]:
        try:
            btn = page.locator(sel).first
            if btn.is_visible(timeout=1000):
                btn.click()
                time.sleep(0.8)
                print("  Cookie banner dismissed.")
                return
        except Exception:
            continue


# ── tab helpers ────────────────────────────────────────────────────────────────

def visible_tabs(page):
    found = []
    for i in range(1, MAX_ROUNDS + 1):
        label = f"Round {i}"
        if page.locator(f"button:text-is('{label}'), a:text-is('{label}')").count() > 0:
            found.append(label)
    for label in PLAYOFF_TABS:
        if page.locator(f"button:text-is('{label}'), a:text-is('{label}')").count() > 0:
            found.append(label)
    return found


def click_tab(page, label):
    page.locator(f"button:text-is('{label}'), a:text-is('{label}')").first.click()
    try:
        page.wait_for_load_state("networkidle", timeout=6000)
    except PWTimeout:
        pass
    time.sleep(1.2)


# ── response capture ───────────────────────────────────────────────────────────

class _RequestBodies(dict):
    """url -> last POST body, plus `.log`, every (url, body) in order.

    The dict alone keeps one body per URL, and every standings request goes to
    the same URL, so it can't say which round a tab click asked for. The log
    can: see _round_ids_from_requests.
    """

    def __init__(self):
        super().__init__()
        self.log = []


def setup_capture(page, debug=False):
    """Capture all JSON responses from melee.gg and POST bodies for standings."""
    responses = []
    request_bodies = _RequestBodies()   # url → post_data string, plus .log

    # NOTE: these run as playwright event callbacks on the asyncio loop.
    # When a page navigates or closes mid-flight, resp.json() raises
    # asyncio.CancelledError, which subclasses BaseException (not Exception)
    # in Python 3.8+. A bare `except Exception` lets it escape and crash the
    # whole run. Catch BaseException here so a single in-flight response can
    # never take down the scrape.
    def on_request(req):
        if "melee.gg" in req.url:
            try:
                body = req.post_data or ""
                request_bodies[req.url] = body
                request_bodies.log.append((req.url, body))
            except BaseException:
                pass

    def on_response(resp):
        if "melee.gg" not in resp.url:
            return
        try:
            ct = resp.headers.get("content-type", "")
            if "json" not in ct or resp.status != 200:
                return
            data = resp.json()
            responses.append({"url": resp.url, "data": data})
            if debug:
                print(f"    [net] {resp.url}")
        except BaseException:
            pass

    page.on("request",  on_request)
    page.on("response", on_response)
    return responses, request_bodies


# ── paginated API fetchers (run inside the page for auth/cookies) ──────────────

def _set_paging(body_template, start, length):
    """Return a DataTables POST body with start/length set to the given values.

    Reuses the captured request body so every column param melee expects is
    preserved; only the paging window changes, in whichever shape melee sent
    it (see mtg_data.ingest.paging).
    """
    return set_paging(body_template, start, length)


def _paginate_post(page, url, body_template, debug=False, label=""):
    """POST to a melee DataTables endpoint, paging on recordsTotal.

    Loops start += PAGE_LEN until a short page comes back or recordsTotal is
    reached, capped at MAX_PAGES so a malformed response can't spin forever.
    Runs inside the page so melee's auth cookies ride along.
    """
    all_rows = []
    seen_keys = set()
    start = 0
    for _ in range(MAX_PAGES):
        body = _set_paging(body_template, start, PAGE_LEN)
        try:
            result = page.evaluate("""async ([url, body]) => {
                const resp = await fetch(url, {
                    method: 'POST',
                    headers: {'Content-Type': 'application/x-www-form-urlencoded; charset=UTF-8'},
                    body: body
                });
                if (!resp.ok) return null;
                return await resp.json();
            }""", [url, body])
        except Exception as e:
            if debug:
                print(f"    {label} start={start} failed: {e}")
            break

        rows  = result.get("data", []) if result else []
        total = result.get("recordsTotal") if result else None
        if not rows:
            break
        # Every row of a round shares its RoundId, so identity is the whole
        # row. A page with nothing new is melee ignoring the paging window:
        # stop rather than write the first page out twice.
        fresh = [r for r in rows if row_key(r, keys=()) not in seen_keys]
        if not fresh:
            print(f"\n    WARNING: {label} start={start} repeated a page already "
                  f"read; stopping at {len(all_rows)} of {total} rows.")
            break
        seen_keys.update(row_key(r, keys=()) for r in fresh)
        all_rows.extend(fresh)
        if debug:
            print(f"    {label} start={start} → {len(rows)} rows "
                  f"(have {len(all_rows)}/{total})")

        # Advance by rows actually returned (melee may cap length server-side),
        # and stop on recordsTotal — or a short page when no total is given.
        start += len(rows)
        try:
            total_int = int(total) if total is not None else None
        except (ValueError, TypeError):
            total_int = None
        if total_int is not None:
            if start >= total_int:
                break
        elif len(rows) < PAGE_LEN:
            break
    return all_rows


def fetch_round_matches(page, round_id, post_body_template, debug=False):
    """
    Call GetRoundMatches as a POST (DataTables), paging through every match.
    post_body_template is captured from a round tab click — the round_id is in
    the URL path, not the body, so the same template works for all rounds.
    Returns the raw data[] list across all pages.
    """
    url = f"https://melee.gg/Match/GetRoundMatches/{round_id}"
    return _paginate_post(page, url, post_body_template, debug=debug,
                          label=f"GetRoundMatches/{round_id}")


_ROUND_ID_RE = re.compile(r"(^|&)(roundId=)\d+", re.IGNORECASE)


def with_round_id(body, round_id):
    """``body`` with its roundId set to ``round_id``, or None if it has none.

    The standings round lives in the POST body, not the URL. Until 2.0.1 the
    one captured body (whichever tab was clicked last, usually Finals) was
    replayed for every round, so each round's "standings" were the same round
    again: AC13 wrote 176 rows x 11 rounds, and the Spotlight, whose Finals
    standings are empty, wrote none at all.
    """
    if not body or not _ROUND_ID_RE.search(body):
        return None
    return _ROUND_ID_RE.sub(lambda m: f"{m.group(1)}{m.group(2)}{round_id}", body)


def _round_ids_from_requests(log):
    """roundId values found in captured GetRoundStandings request bodies."""
    out = []
    for url, body in log:
        if "GetRoundStandings" not in url:
            continue
        m = re.search(r"(?:^|&)roundId=(\d+)", body or "", re.IGNORECASE)
        if m:
            out.append(int(m.group(1)))
    return out


def fetch_round_standings(page, post_body_template, round_id, debug=False):
    """
    Replay the GetRoundStandings POST for one round, paging through every
    player. post_body_template is the raw POST string from a captured request,
    which preserves all DataTables column params; the roundId and the paging
    window are rewritten.
    """
    body = with_round_id(post_body_template, round_id)
    if body is None:
        print(f"\n    WARNING: no roundId in the captured standings body; "
              f"skipping standings for round {round_id}.")
        return []
    return _paginate_post(page, "https://melee.gg/Standing/GetRoundStandings",
                          body, debug=debug,
                          label=f"GetRoundStandings round={round_id}")


# ── JSON parsers (field names confirmed from api_dump.json) ────────────────────

def parse_match(item, tid, name):
    """
    Parse one match object from GetRoundMatches.

    Structure (confirmed):
      item.Competitors[0].Team.Players[0].DisplayName  → player1
      item.Competitors[0].Decklists[0].DecklistName    → deck1
      item.Competitors[0].Decklists[0].DecklistId      → deck1 uuid
      item.ResultString                                 → "NeilsonZhang won 2-1-0"
      item.TableNumber                                  → 1
      item.RoundName                                    → "Finals"
      item.RoundNumber                                  → 17
    """
    try:
        comps = item.get("Competitors", [])
        if len(comps) < 1:
            return None

        def get_player(comp):
            players = comp.get("Team", {}).get("Players", [])
            return players[0].get("DisplayName", "") if players else ""

        def get_deck_name(comp):
            decks = comp.get("Decklists", [])
            return decks[0].get("DecklistName", "") if decks else ""

        def get_deck_url(comp):
            decks = comp.get("Decklists", [])
            uid = decks[0].get("DecklistId", "") if decks else ""
            return f"https://melee.gg/Decklist/View/{uid}" if uid else ""

        p1 = get_player(comps[0]) if len(comps) > 0 else ""
        p2 = get_player(comps[1]) if len(comps) > 1 else ""
        d1 = get_deck_name(comps[0])
        d2 = get_deck_name(comps[1]) if len(comps) > 1 else ""
        u1 = get_deck_url(comps[0])
        u2 = get_deck_url(comps[1]) if len(comps) > 1 else ""

        result = item.get("ResultString", "")
        round_label = item.get("RoundName") or str(item.get("RoundNumber", "?"))
        table_num   = str(item.get("TableNumber", ""))

        # Winner from ResultString (starts with winning player's name)
        winner = ""
        r_lower = result.lower()
        if p1 and r_lower.startswith(p1.lower()):
            winner = p1
        elif p2 and r_lower.startswith(p2.lower()):
            winner = p2

        return {
            "tournament_id":    tid,
            "tournament_name":  name,
            "round":            round_label,
            "table_num":        table_num,
            "player1":          p1,
            "player1_deck":     d1,
            "player1_deck_url": u1,
            "player2":          p2,
            "player2_deck":     d2,
            "player2_deck_url": u2,
            "result":           result,
            "winner":           winner,
        }
    except Exception:
        return None


def parse_standing(item, tid, name):
    """
    Parse one standing object from GetRoundStandings.

    Structure (confirmed):
      item.Team.Players[0].DisplayName        → player
      item.Rank                               → rank
      item.Points                             → points
      item.MatchRecord                        → "14-3-0"
      item.GameRecord                         → "31-13-0"
      item.OpponentMatchWinPercentage         → OMW%
      item.TeamGameWinPercentage              → TGW%
      item.OpponentGameWinPercentage          → OGW%
      item.Decklists[0].DecklistName          → deck name
      item.Decklists[0].DecklistId            → deck uuid
      item.Round                              → "Finals"
      item.RoundId                            → 1381255
    """
    try:
        players = item.get("Team", {}).get("Players", [])
        player  = players[0].get("DisplayName", "") if players else ""

        decks     = item.get("Decklists", [])
        deck_name = decks[0].get("DecklistName", "") if decks else ""
        deck_id   = decks[0].get("DecklistId",   "") if decks else ""
        deck_url  = f"https://melee.gg/Decklist/View/{deck_id}" if deck_id else ""

        round_label = item.get("Round") or str(item.get("RoundNumber", "?"))

        return {
            "tournament_id":   tid,
            "tournament_name": name,
            "round":           round_label,
            "rank":            str(item.get("Rank",   "")),
            "player":          player,
            "deck_name":       deck_name,
            "deck_url":        deck_url,
            "match_record":    item.get("MatchRecord", ""),
            "game_record":     item.get("GameRecord",  ""),
            "points":          str(item.get("Points",  "")),
            "omw_pct":         str(item.get("OpponentMatchWinPercentage", "")),
            "tgw_pct":         str(item.get("TeamGameWinPercentage",      "")),
            "ogw_pct":         str(item.get("OpponentGameWinPercentage",  "")),
        }
    except Exception:
        return None


# ── event name ─────────────────────────────────────────────────────────────────

# Headings organizers write into the event description. The old scraper took
# the first h1 on the page as the event name, and SCG opens every CON event
# description with "How it works" (or "SCG CON ... Event Structure"). Every
# SCG CON RCQ since August was saved as "How it works", and the validator then
# quarantined them as melee demo events: 6 Hartford events, ~370 players, on
# 2026-10-26 alone. The page title and og:title carry the real name.
DESCRIPTION_HEADING_RE = re.compile(
    r"^(how it works|event details|description|registration|decklists?|pairings|"
    r"matches|eligibility|prizes?|prize payout|schedule|rules|questions\??|contact)$"
    r"|event structure$",
    re.IGNORECASE,
)
_SITE_SUFFIX_RE = re.compile(r"\s*\|\s*melee(\.gg)?\s*$", re.IGNORECASE)


def _clean_name(text):
    text = _SITE_SUFFIX_RE.sub("", (text or "").strip()).strip()
    if not text or len(text) <= 3 or "cookie" in text.lower():
        return ""
    if text.lower() in ("melee", "melee.gg") or DESCRIPTION_HEADING_RE.search(text):
        return ""
    return text


def pick_event_name(tid, og_title="", doc_title="", headings=()):
    """The event's real name, from the most trustworthy source that has one.

    og:title and the document title are set from the tournament record, so
    they come first. Page headings are a last resort, and description
    headings ("How it works") are never taken as a name.
    """
    for cand in (og_title, doc_title, *headings):
        name = _clean_name(cand)
        if name:
            return name
    return f"Tournament {tid}"


def _page_name_sources(page):
    og = ""
    try:
        loc = page.locator("meta[property='og:title']")
        if loc.count():
            og = loc.first.get_attribute("content") or ""
    except Exception:
        pass
    try:
        title = page.title() or ""
    except Exception:
        title = ""
    headings = []
    for sel in ("h3 a[href*='/Tournament/View/']", "h1", "h2", "h3"):
        try:
            for loc in page.locator(sel).all()[:10]:
                headings.append(loc.inner_text())
        except Exception:
            continue
    return og, title, headings


FACT_DATE_RE = re.compile(r"\b(\d{1,2})/(\d{1,2})/(\d{4})\s+\d{1,2}:\d{2}\s*[AP]M", re.I)
FACT_PLAYERS_RE = re.compile(r"([\d,]+)\s+(?:of\s+[\d,]+\s+)?Enrolled Players?", re.I)


def page_facts(text):
    """{date, players} from the header of an event's page, whatever it shows of them."""
    out = {}
    m = FACT_DATE_RE.search(text or "")
    if m:
        out["date"] = f"{m.group(3)}-{int(m.group(1)):02d}-{int(m.group(2)):02d}"
    m = FACT_PLAYERS_RE.search(text or "")
    if m:
        out["players"] = int(m.group(1).replace(",", ""))
    return out


SIGN_UPS_RE = re.compile(r"registration only|Format:[^|\n]*\|\s*Registration\s*\|", re.I)


def signups_only(text):
    """Did the organizer only take sign-ups on melee, and run the rounds somewhere else? The event's status says so:
    it's still "Registration" weeks after the day, where one that was played there is "Ended"."""
    return bool(SIGN_UPS_RE.search(text or ""))


def _is_registration_only(page):
    try:
        return signups_only(page.locator("body").inner_text())
    except Exception:
        return False


# ── main tournament scraper ────────────────────────────────────────────────────

def read_facts(page, tid):
    """Record an event's name, date and size from the page that is open. Returns (name, facts)."""
    name = pick_event_name(tid, *_page_name_sources(page))
    print(f"  Name: {name}")
    try:
        facts = page_facts(page.locator("body").inner_text()[:6000])
    except Exception:
        facts = {}
    event_index.record(DATA_DIR, _MTG_FORMAT, {tid: dict(facts, name=name)})
    return name, facts


def date_events(page, tids):
    """Only the header of each event's page: what an event scraped before 4.0.0 needs to be placed in an era."""
    dated = 0
    for tid in tids:
        print(f"\n→ {BASE_URL.format(tid)}")
        try:
            page.goto(BASE_URL.format(tid), wait_until="domcontentloaded", timeout=45000)
            time.sleep(2)
            dismiss_cookie_banner(page)
            time.sleep(1)
            _name, facts = read_facts(page, tid)
        except Exception as e:
            print(f"  ! {type(e).__name__}: {e}")
            continue
        dated += bool(facts.get("date"))
        print(f"  Played: {facts.get('date') or 'no date on the page'}   players: {facts.get('players') or '?'}")
    print(f"\nDated {dated} of {len(tids)} event(s). Run `python mtg.py validate-events` to place them.")
    return dated


def scrape_tournament(page, tid, debug=False, dump=False):
    url = BASE_URL.format(tid)
    print(f"\n→ {url}")

    responses, request_bodies = setup_capture(page, debug=debug)

    page.goto(url, wait_until="networkidle", timeout=45000)
    time.sleep(2)
    dismiss_cookie_banner(page)
    time.sleep(1)

    name, _facts = read_facts(page, tid)

    # Click all tabs to trigger API calls and discover RoundIds
    tabs = visible_tabs(page)
    if not tabs:
        print("  No tabs on first load — reloading...")
        page.reload(wait_until="networkidle")
        time.sleep(3)
        tabs = visible_tabs(page)
    if not tabs:
        if _is_registration_only(page):
            print("  No rounds: the organizer only took sign-ups here and ran the event somewhere else, "
                  "so there's nothing to read.")
        else:
            print("  ! No rounds found on the page. If the event has them on melee.gg, the page has changed.")
        return [], []

    print(f"  Tabs: {tabs}")
    print("  Clicking tabs to discover round IDs...")

    # Which roundId each tab click asked for, read from the request body. A
    # round whose standings come back empty (the Spotlight's Finals) never
    # shows up in the responses, so the request is the only record of its id.
    tab_round_ids = {}
    for tab in tabs:
        print(f"  [{tab}]", end=" ", flush=True)
        n_before = len(request_bodies.log)
        try:
            click_tab(page, tab)
            new_ids = _round_ids_from_requests(request_bodies.log[n_before:])
            if new_ids:
                tab_round_ids[tab] = new_ids[-1]
            print("✓", end=" ", flush=True)
        except Exception:
            print("✗", end=" ", flush=True)
    print()

    if dump:
        path = os.path.join(DATA_DIR, f"melee_{_FMT_SLUG}_{tid}_api_dump.json")
        with open(path, "w", encoding="utf-8") as f:
            json.dump(responses, f, indent=2)
        print(f"  Raw responses saved → {os.path.basename(path)}")

    # ── Extract RoundIds from captured standings responses ─────────────────────
    round_ids_seen = {}   # round_label → round_id
    standings_post_body = ""

    for item in responses:
        if "GetRoundStandings" in item["url"]:
            data_rows = item["data"].get("data", [])
            if data_rows:
                first = data_rows[0]
                rid   = first.get("RoundId")
                rlabel = first.get("Round") or str(first.get("RoundNumber", ""))
                if rid and rlabel and rlabel not in round_ids_seen:
                    round_ids_seen[rlabel] = rid
                    if debug:
                        print(f"  Discovered RoundId {rid} → {rlabel}")

    # Rounds the responses missed, from the ids the tab clicks requested.
    known_ids = set(round_ids_seen.values())
    for tab, rid in tab_round_ids.items():
        if tab not in round_ids_seen and rid not in known_ids:
            round_ids_seen[tab] = rid
            known_ids.add(rid)
            if debug:
                print(f"  Discovered RoundId {rid} → {tab} (from the request)")
    missing = [t for t in tabs if t not in round_ids_seen]
    if missing:
        print(f"  WARNING: no round id for {missing}; those rounds are not in this scrape.")

    # Get the POST body template for standings (from first captured request)
    for url_key, body in request_bodies.items():
        if "GetRoundStandings" in url_key and body:
            standings_post_body = body
            break

    # Get the POST body template for matches (captured from Finals tab click)
    matches_post_body = ""
    for url_key, body in request_bodies.items():
        if "GetRoundMatches" in url_key and body:
            matches_post_body = body
            break

    if not round_ids_seen:
        print("  No round IDs discovered from standings responses.")
        return [], []

    print(f"  Discovered {len(round_ids_seen)} rounds: {list(round_ids_seen.keys())}")

    # ── Fetch complete data for every round ────────────────────────────────────
    all_pairings  = []
    all_standings = []

    for round_label, round_id in sorted(round_ids_seen.items(),
                                        key=lambda x: x[1]):  # sort by round_id
        print(f"  Fetching {round_label} (id={round_id})...", end=" ", flush=True)

        # Full pairings
        match_rows = fetch_round_matches(page, round_id, matches_post_body, debug=debug)
        for item in match_rows:
            r = parse_match(item, tid, name)
            if r:
                all_pairings.append(r)

        # Full standings
        standing_rows = fetch_round_standings(page, standings_post_body, round_id, debug=debug)
        for item in standing_rows:
            r = parse_standing(item, tid, name)
            if r:
                all_standings.append(r)

        print(f"matches={len(match_rows)}  standings={len(standing_rows)}")

    drafts = settle_decks(all_pairings, all_standings)
    if drafts:
        names = ", ".join(sorted(drafts, key=_round_key))
        print(f"  {len(drafts)} rounds were booster draft, so their decks are left out: {names}")
    return all_pairings, all_standings


def _round_key(name):
    m = re.search(r"\d+", name)
    return (int(m.group()) if m else 999, name)


# ── output ─────────────────────────────────────────────────────────────────────

def write_csv(rows, path, fields):
    if not rows:
        print(f"  (no data for {path})")
        return
    with open(path, "w", newline="", encoding="utf-8") as f:
        writer = csv.DictWriter(f, fieldnames=fields, extrasaction="ignore")
        writer.writeheader()
        writer.writerows(rows)
    print(f"  ✓  {path}  ({len(rows)} rows)")


def rebuild_all_csv(kind):
    """
    Rebuild one combined CSV from the per-tournament files on disk.

    Delegates to combine_events, which is the one writer of these files.

    This function used to do the combining itself, with no verdict filter,
    while validate_events filtered the same file in place and
    winrate_analysis rebuilt it a third way. Three definitions of one pool
    meant the contents depended on which script ran last. Quarantined events
    now stay out because combine_events reads the verdicts, so a scrape can no
    longer put an off-format event back into the pool it was removed from.
    """
    return combine_events.rebuild(DATA_DIR, _FMT_SLUG, kind)


def update_standings_only_bucket():
    """
    Some organizers post results to melee but never attach decklists (F2FTour
    is the recurring example). Those events carry real standings — finishing
    order, records, tiebreakers, the round-by-round match graph — but zero deck
    data, so they add nothing to the win-rate math and shouldn't be mistaken
    for a scrape failure.

    Scan every per-tournament standings CSV on disk, find the ones with players
    but no deck names anywhere, and keep a growing registry of them in
    standings_only_events.json. Driven from disk truth like rebuild_all_csv: an
    event that later gains decklists simply stops qualifying and drops out, but
    first_seen dates are preserved across runs. A human-readable mirror lands in
    the project folder as [C] Standings-Only Events.md.
    """
    today   = time.strftime("%Y-%m-%d")
    reg_path = os.path.join(DATA_DIR, "standings_only_events.json")
    try:
        with open(reg_path, encoding="utf-8") as f:
            prior = {e["tournament_id"]: e for e in json.load(f).get("events", [])}
    except (FileNotFoundError, ValueError, KeyError):
        prior = {}

    current = {}
    for p in sorted(glob.glob(os.path.join(DATA_DIR, f"melee_{_FMT_SLUG}_*_standings.csv"))):
        if "_all_" in os.path.basename(p):
            continue
        m = re.search(rf"melee_{re.escape(_FMT_SLUG)}_(\d+)_standings\.csv", os.path.basename(p))
        if not m:
            continue
        tid = m.group(1)
        try:
            with open(p, encoding="utf-8") as f:
                rows = list(csv.DictReader(f))
        except Exception as e:
            print(f"  ! standings-only scan couldn't read {p}: {e}")
            continue
        if not rows:
            continue
        players  = {r.get("player", "") for r in rows if r.get("player")}
        decks    = sum(1 for r in rows if (r.get("deck_name") or "").strip())
        if players and decks == 0:
            name = next((r.get("tournament_name", "") for r in rows
                         if r.get("tournament_name")), "")
            n = len(players)
            current[tid] = {
                "tournament_id":   tid,
                "tournament_name": name,
                "players":         n,
                "meets_threshold": n >= MELEE_MIN_PLAYERS,
                "first_seen":      prior.get(tid, {}).get("first_seen", today),
                "last_seen":       today,
            }

    bucket = sorted(current.values(),
                    key=lambda e: (not e["meets_threshold"], -e["players"]))
    with open(reg_path, "w", encoding="utf-8") as f:
        json.dump({"updated": today,
                   "min_players": MELEE_MIN_PLAYERS,
                   "events": bucket}, f, indent=2, ensure_ascii=False)
    print(f"  ✓  standings_only_events.json  ({len(bucket)} deck-less events; "
          f"{sum(1 for e in bucket if e['meets_threshold'])} at/over {MELEE_MIN_PLAYERS}p)")

    # Human-readable mirror in the project folder.
    worth = [e for e in bucket if e["meets_threshold"]]
    small = [e for e in bucket if not e["meets_threshold"]]
    lines = [
        "---", "author: claude", "type: note",
        "project: MTG Tournament Analysis Skill",
        f"updated: {today}", "tags: [mtg, scraper, coverage, standings-only]",
        "---", "",
        "# Standings-only events",
        "",
        "Events that posted results to melee.gg but never attached decklists. "
        "We have finishing order, match and game records, tiebreakers, and the "
        "round-by-round match graph for these. We do not have what anyone "
        "played, not even the archetype. They are correctly excluded from the "
        "win-rate math, not a scrape failure.",
        "",
        "Auto-maintained by melee_scraper.py on every run. An event drops off "
        "this list automatically if it later gains decklists. If we want the "
        "archetypes, the lists have to come from another source.",
        "",
        f"## Worth chasing ({MELEE_MIN_PLAYERS}+ players)",
        "",
    ]
    if worth:
        lines += ["| Event | ID | Players | First seen |",
                  "|---|---|---:|---|"]
        lines += [f"| {e['tournament_name']} | {e['tournament_id']} | "
                  f"{e['players']} | {e['first_seen']} |" for e in worth]
    else:
        lines.append("_None right now._")
    lines += ["", "## Below threshold (noise)", ""]
    if small:
        lines += ["| Event | ID | Players | First seen |",
                  "|---|---|---:|---|"]
        lines += [f"| {e['tournament_name']} | {e['tournament_id']} | "
                  f"{e['players']} | {e['first_seen']} |" for e in small]
    else:
        lines.append("_None right now._")
    lines.append("")

    md_path = os.path.join(PROJECT_DIR, "[C] Standings-Only Events.md")
    try:
        with open(md_path, "w", encoding="utf-8") as f:
            f.write("\n".join(lines))
        print(f"  ✓  {md_path}")
    except Exception as e:
        print(f"  ! couldn't write standings-only note: {e}")


# ── entry point ────────────────────────────────────────────────────────────────

def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("ids",         nargs="+",        help="melee.gg tournament IDs")
    parser.add_argument("--dates-only", action="store_true",
                        help="Record each event's name, date and size, and scrape no rounds")
    parser.add_argument("--debug",     action="store_true", help="Print API activity")
    parser.add_argument("--dump-json", action="store_true", help="Save raw API JSON")
    args = parser.parse_args()

    all_pairings  = []
    all_standings = []

    with sync_playwright() as pw:
        # melee.gg 403s headless browsers (2026-06-10) — must run headful Chrome.
        browser = launch_browser(pw, headless=False)
        ctx = browser.new_context(
            viewport={"width": 1440, "height": 900},
        )
        page = ctx.new_page()

        if args.dates_only:
            date_events(page, args.ids)
            browser.close()
            return

        for tid in args.ids:
            # One failed tournament must never abort the whole run. Catch
            # everything (including BaseException-derived errors like
            # CancelledError), log it, try to recover the page, and move on.
            # The per-tournament CSVs already written stay on disk, and the
            # rebuild step below still runs from disk truth.
            try:
                p, s = scrape_tournament(page, tid,
                                         debug=args.debug,
                                         dump=args.dump_json)
                all_pairings.extend(p)
                all_standings.extend(s)
                write_csv(p, os.path.join(DATA_DIR, f"melee_{_FMT_SLUG}_{tid}_pairings.csv"),  PAIRING_FIELDS)
                write_csv(s, os.path.join(DATA_DIR, f"melee_{_FMT_SLUG}_{tid}_standings.csv"), STANDING_FIELDS)
            except BaseException as e:
                print(f"  ! Error scraping tournament {tid}: {type(e).__name__}: {e}")
                print("    Skipping to next tournament — data already on disk is kept.")
                # If the page/browser died, stand up a fresh one so the rest of
                # the queue isn't lost to one bad event.
                try:
                    if page.is_closed():
                        page = ctx.new_page()
                except BaseException:
                    try:
                        ctx  = browser.new_context(viewport={"width": 1440, "height": 900})
                        page = ctx.new_page()
                    except BaseException:
                        print("    Browser unrecoverable — stopping scrape early; "
                              "will still rebuild combined CSVs from disk.")
                        break
                continue

        try:
            browser.close()
        except BaseException:
            pass

    # Rebuild the combined CSVs from EVERY per-tournament file on disk, not
    # just the ones we scraped this run. This preserves prior baselines instead
    # of overwriting them.
    # Every format tags its combined files, so two formats never collide even in
    # a shared folder. (Standard used to keep un-prefixed names; that shared
    # filename was the cross-contamination path, and it's gone.)
    print("\nRebuilding combined CSVs from per-tournament files on disk...")
    # combine_events globs per format, so one format's per-event files can never
    # be folded into another's combined CSV even when the two share a folder.
    # It also applies the quarantine's verdicts, so a fresh scrape can't put a
    # previously quarantined event back into the pool.
    summaries = combine_events.rebuild_all(DATA_DIR, _FMT_SLUG)
    print(f"  Pool coverage: {os.path.basename(summaries['coverage'])}")

    # Refresh the standings-only bucket from disk truth (deck-less events).
    print("\nUpdating standings-only bucket...")
    update_standings_only_bucket()

    print(f"\nDone — this run added {len(all_pairings)} pairing rows, {len(all_standings)} standing rows")


if __name__ == "__main__":
    main()
