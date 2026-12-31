"""
Finding events on melee.gg's Find Events page.

melee retired /Tournament/Index in late November 2026: it answers 400 for everyone. Its replacement, /Search, takes
its filters as base64url JSON in ?q= and shows cards, eight at a time, with a "Show more tournaments" link. This reads
the cards a visitor sees: date, name, organizer, enrolled players, status and tags.

The page is ordered by relevance with dates only roughly descending, so the walk goes on past the window start for a
while before it stops (PAGES_PAST).
"""

import base64
import json
import re
import time
from datetime import datetime

SEARCH_URL = "https://melee.gg/Search"
CARD = "#search-results-tournaments .home-tournament-search-item"
COOKIES = "#necessaryOnlyButton, button:has-text('Necessary cookies only')"
MORE = ".home-tournament-show-more-tournaments-button"
ID_RE = re.compile(r"/Tournament/View/(\d+)", re.I)
DATE_RE = re.compile(r"\b(\d{1,2}/\d{1,2}/\d{4})\b")
PLAYERS_RE = re.compile(r"([\d,]+)\s+Enrolled Players?", re.I)
STATUS_RE = re.compile(r"^(Ended|In Progress|Registration.*|Open|Cancell?ed|Upcoming)$", re.I)
MAX_PAGES = 150
PAGES_PAST = 8  # pages in a row with nothing inside the window before the walk stops
PAUSE = 1.0  # seconds between pages


class SearchChanged(RuntimeError):
    """The page answered but isn't the page this module knows."""


class SearchStalled(RuntimeError):
    """The list stopped partway, with more to show. seen: the cards it gave first, {id: card}."""

    def __init__(self, why, seen):
        super().__init__(why)
        self.seen = seen


def search_url(fmt, past=True):
    """The Find Events address for a format's Magic events."""
    q = {"context": 2, "game": "MagicTheGathering", "search": None, "filters": ["Past"] if past else [],
         "formats": [fmt]}  # fmt: skip
    raw = json.dumps(q, separators=(",", ":")).encode()
    return f"{SEARCH_URL}?q={base64.urlsafe_b64encode(raw).decode().rstrip('=')}"


def parse_card(href, text):
    """{id, name, date, players, status, tags, organizer} from one card's link and visible text, or None without an id.
    date is None when the card shows none this can read: the caller leaves such an event out and says so."""
    m = ID_RE.search(href or "")
    if not m:
        return None
    lines = [x.strip() for x in (text or "").splitlines() if x.strip()]
    status = next((x for x in lines[:2] if STATUS_RE.match(x)), "")
    rest = [x for x in lines if x != status]
    at = next((i for i, x in enumerate(rest) if DATE_RE.search(x)), None)
    date = None
    if at is not None:
        try:
            date = datetime.strptime(DATE_RE.search(rest[at]).group(1), "%m/%d/%Y")
        except ValueError:
            date = None
    after = rest[at + 1 :] if at is not None else rest
    n = next((i for i, x in enumerate(after) if PLAYERS_RE.search(x)), None)
    players = int(PLAYERS_RE.search(after[n]).group(1).replace(",", "")) if n is not None else None
    head = after[:n] if n is not None else after[:2]
    return dict(
        id=m.group(1),
        name=head[0] if head else f"Tournament {m.group(1)}",
        organizer=head[1] if len(head) > 1 else "",
        date=date.strftime("%Y-%m-%d") if date else None,
        players=players,
        status=status,
        tags=after[n + 1 :] if n is not None else [],
    )


def admit(card, cutoff, fmt, min_players, today=None):
    """"" when the event belongs in the scrape, else why it doesn't."""
    today = today or datetime.now().strftime("%Y-%m-%d")
    if not card["date"]:
        return "undated"
    if card["date"] > today or card["status"] and not card["status"].lower().startswith("ended"):
        return "not finished"
    if cutoff and card["date"] < cutoff.strftime("%Y-%m-%d"):
        return "before the window"
    tags = [t.lower() for t in card["tags"]]
    if tags and fmt.lower() not in tags:
        return "another format"
    if card["players"] is not None and card["players"] < min_players:
        return "too small"
    return ""


def decline_cookies(page, wait=8):
    """Answer melee's cookie notice with the least it offers, once it has slid in. Nothing happens when there's none."""
    button = page.locator(COOKIES).first
    try:
        page.wait_for_selector(f"{COOKIES}, {CARD}", state="visible", timeout=wait * 1000)
        if button.is_visible():
            button.click()
            time.sleep(1)
            return True
    except Exception:
        pass  # no notice, or one that went away by itself
    return False


def _cards(page):
    got = page.eval_on_selector_all(
        CARD, "els => els.map(e => [(e.querySelector('a[href*=\"/Tournament/View/\"]') || {}).href || '', e.innerText])"
    )
    return [c for c in (parse_card(h, t) for h, t in got) if c]


def walk(page, fmt, cutoff, log=print, max_pages=MAX_PAGES, wait=30):
    """Every card from the first page back past the window start: {id: card}. Raises SearchChanged when the page has no
    cards at all, which is a broken scrape and not a quiet week, and SearchStalled when it stops giving them with its
    link for more still up. On the last page the link goes. Any wait that ran out used to be taken for the last page: on
    2026-12-31 a phone read 24 of 184 events, found none of the 5 it wanted, and said melee.gg was fine."""
    url = search_url(fmt)
    log(f"Loading: {SEARCH_URL} (past {fmt} events)")
    resp = page.goto(url, wait_until="domcontentloaded", timeout=45000)
    if resp is not None and resp.status >= 400:
        raise SearchChanged(f"melee.gg answered {resp.status} for its event search")
    decline_cookies(page)  # the list doesn't load until the notice is answered
    try:
        page.wait_for_selector(CARD, timeout=wait * 1000)
    except Exception as e:
        why = f"no event cards on melee.gg's search page after {wait} s: its layout may have changed"
        raise SearchChanged(why) from e
    seen, dry, pages, floor = {}, 0, 0, cutoff.strftime("%Y-%m-%d") if cutoff else ""
    while pages < max_pages:
        pages += 1
        cards = _cards(page)
        new = [c for c in cards if c["id"] not in seen]
        seen.update({c["id"]: c for c in new})
        dry = 0 if any((c["date"] or "") >= floor for c in new) else dry + 1
        more = page.locator(MORE).first
        if dry >= PAGES_PAST or more.count() == 0 or not more.is_visible():
            break
        have = page.locator(CARD).count()
        more.click()
        try:
            page.wait_for_function(
                "([s, n, m]) => document.querySelectorAll(s).length > n || !document.querySelector(m)",
                arg=[CARD, have, MORE], timeout=wait * 1000,
            )  # fmt: skip
        except Exception as e:
            why = f"melee.gg's event search stopped after {len(seen)} events, with more to come"
            raise SearchStalled(why, seen) from e
        time.sleep(PAUSE)
    else:
        log(f"  Stopped after {max_pages} pages: older events in the window may be missing.")
    log(f"  Read {len(seen)} events over {pages} pages")
    return seen
