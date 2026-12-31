#!/usr/bin/env python3
"""
build_card_pool.py — cache the legal card pool for a format from Scryfall.

Why this exists
---------------
On 2026-08-27 the scrape pulled a Modern team-trios event and a pre-ban paper
event into the Standard folder, and nothing downstream noticed. Deck *names*
can't catch that ("Dimir Midrange" exists in both formats), but the cards can:
a Modern deck is full of cards that have never been Standard-legal.

validate_events.py uses this pool to score each scraped event. Refresh it
whenever a set rotates in or out, or whenever a ban lands:

    python mtg.py build-card-pool                  # format from mtg_config.json
    python mtg.py build-card-pool --format Modern
    python mtg.py build-card-pool --max-age-days 0 # force refresh

Output: card_pool_<format>.json in the format's data folder.
Names are stored lowercase, with the front face of a split/DFC also indexed,
because melee and MTGO disagree on how they print "Roaring Furnace // Steaming
Sauna".
"""
import argparse
import gzip
import json
import os
import time
import urllib.error
import urllib.parse
import urllib.request
from datetime import datetime, timezone

from mtg_data.core import store
from mtg_data.core.paths import ROOT_DIR, load_config, resolve_data_dir

SCRYFALL_SEARCH = "https://api.scryfall.com/cards/search"
SCRYFALL_SETS = "https://api.scryfall.com/sets"
# A set counts as part of the format once this many cards of the pool were last printed in it.
SET_MIN_CARDS = 60
USER_AGENT = "mtg-tournament-analysis/1.6 (github.com/Phillip-Hurst/MTG-Data)"
REQUEST_GAP_S = 0.55  # Scryfall allows two searches a second and locks an address out for 30 seconds past that


# Scryfall's legality key where it isn't just the lower-cased format name.
# `legal:duel` also applies the Duel Commander committee's ban list, which
# bans.json doesn't carry.
SCRYFALL_KEYS = {"duel commander": "duel"}


def scryfall_key(fmt):
    return SCRYFALL_KEYS.get(fmt.lower(), fmt.lower())


def pool_path(fmt, data_dir):
    return os.path.join(data_dir, f"card_pool_{fmt.lower()}.json")


def _get_json(url, attempts=5, timeout=30):
    """
    One Scryfall page, with backoff on a 429 or a 5xx.

    Scryfall rate-limits by IP, so a shared address can 429 even at the
    documented gap. Without this the crawl dies partway and `build` raises,
    which on a scheduled run means the pool silently stops being refreshed and
    validate_events keeps scoring events against a stale card list. Retrying a
    throttle is the difference between slow and broken.
    """
    req = urllib.request.Request(url, headers={
        "User-Agent": USER_AGENT,
        "Accept": "application/json",
        "Accept-Encoding": "gzip",  # a page is 1 MB plain, and Pioneer is 88 of them
    })
    delay = 1.0
    for attempt in range(1, attempts + 1):
        try:
            with urllib.request.urlopen(req, timeout=timeout) as resp:
                body = resp.read()
            return json.loads(gzip.decompress(body) if body[:2] == b"\x1f\x8b" else body)
        except urllib.error.HTTPError as e:
            retryable = e.code == 429 or 500 <= e.code < 600
            if not retryable or attempt == attempts:
                raise
            wait = float(e.headers.get("Retry-After") or 0) or delay
            print(f"    HTTP {e.code} from Scryfall, waiting {wait:.0f}s "
                  f"(attempt {attempt} of {attempts})")
            time.sleep(wait)
            delay = min(delay * 2, 30)
        except urllib.error.URLError as e:
            if attempt == attempts:
                raise
            print(f"    {e.reason}, retrying in {delay:.0f}s "
                  f"(attempt {attempt} of {attempts})")
            time.sleep(delay)
            delay = min(delay * 2, 30)


def _attributes(card):
    """
    The few fields a metagame question needs, off a card Scryfall already sent.

    Kept deliberately small. This file is read on every validation run, and a
    full Scryfall object per card would take it from 200 KB to tens of MB for
    fields nothing asks about.

    A double-faced card has its cost and type on the faces rather than the top
    level, so fall through to the front face. `cmc` stays top-level either way.
    """
    faces = card.get("card_faces") or []
    front = faces[0] if faces else card
    return {
        "cmc": card.get("cmc", front.get("cmc")),
        "colors": sorted(front.get("colors") or card.get("colors") or []),
        "color_identity": sorted(card.get("color_identity") or []),
        "type_line": card.get("type_line") or front.get("type_line") or "",
        # Rare or mythic: validate_events reads an event where nobody plays one as commons-and-uncommons only.
        "rare": card.get("rarity") in ("rare", "mythic"),
        "set": card.get("set") or "",
    }


def fetch_pool(fmt):
    """
    Page through Scryfall for every card legal in this format.

    Returns (names, attrs). `names` is the flat lowercase list
    validate_events.py has always read; `attrs` maps the same keys to the few
    card properties a metagame question needs.

    Why attrs exists
    ----------------
    The pool held 5,365 names and nothing else, so the tool could count how
    often a card appeared and could say nothing about what kind of card it was.
    "Blue decks are packing more cheap counterspells", "board wipes are showing
    up because creature decks won last week" and "Flashfreeze is up because red
    and green overperformed" are all colour, mana-value and type questions, and
    none of them could be asked.

    Phill scoped `color_identity` on 2026-09-07 as the blocker for sideboard
    splash weight. `cmc` and `type_line` come along because they cost nothing
    extra: the cards are already in hand, and the alternative is a second full
    crawl the first time somebody asks about two-drops.
    """
    query = f"legal:{scryfall_key(fmt)}"
    url = f"{SCRYFALL_SEARCH}?{urllib.parse.urlencode({'q': query, 'unique': 'cards'})}"
    names = set()
    attrs = {}
    pages = 0
    while url:
        try:
            data = _get_json(url)
        except urllib.error.HTTPError as e:
            if e.code == 404 and pages == 0:
                raise SystemExit(f"Scryfall knows no cards for '{query}'. Check the format name.") from e
            raise
        pages += 1
        for card in data.get("data", []):
            name = card.get("name", "")
            if not name:
                continue
            props = _attributes(card)
            names.add(name.lower())
            attrs.setdefault(name.lower(), props)
            if " // " in name:
                # MTGO prints the full split name, melee often prints the front face.
                for face in name.split(" // "):
                    face = face.strip().lower()
                    names.add(face)
                    attrs.setdefault(face, props)
        if pages % 10 == 0 or not data.get("next_page"):
            print(f"  {pages} of {-(-data.get('total_cards', 0) // 175)} pages: {len(names):,} names", flush=True)
        url = data.get("next_page")
        if url:
            time.sleep(REQUEST_GAP_S)
    return sorted(names), attrs


def pool_from_mtgjson(fmt, data_dir):
    """(names, attrs) as fetch_pool gives them, from the card file the simulator keeps (sim/cardpool.py). For a day
    Scryfall won't answer: a pool that's missing a new set's cards fails every deck that plays them.

    That file has no rarity and no newest set, so those carry over from the pool on file. A new card has neither."""
    from mtg_data.sim import cardpool

    atomic = cardpool.load_atomic(data_dir)
    age = time.time() - os.path.getmtime(os.path.join(data_dir, cardpool.CACHE_NAME))
    if age > cardpool.MAX_AGE_DAYS * 86400:
        raise OSError("MTGJSON didn't answer either, and its copy on file is old")
    before, key, attrs = load_attributes(fmt, data_dir), scryfall_key(fmt), {}
    for name, faces in atomic.items():
        front = faces[0]
        if (front.get("legalities") or {}).get(key) not in ("Legal", "Restricted"):
            continue
        for n in [name, *(name.split(" // ") if " // " in name else ())]:
            n = n.strip().lower()
            had = before.get(n) or {}
            attrs.setdefault(n, {
                "cmc": front.get("manaValue"),
                "colors": sorted(front.get("colors") or []),
                "color_identity": sorted(front.get("colorIdentity") or []),
                "type_line": front.get("type") or "",
                "rare": bool(had.get("rare")),
                "set": had.get("set") or "",
            })
    return sorted(attrs), attrs


def released_sets(attrs, fmt, today=None):
    """[{name, code, release_date}] for the main sets that are out and in this pool, oldest first.
    draft_innovation is Modern Horizons and its like, which change the older formats and never reach Standard.

    era.py reads these next to config/set_releases.json, so a new set opens a new era when it comes out. The shipped
    file is edited by hand, and for six weeks after Star Trek's release (2026-11-10) nobody did.
    """
    today = today or datetime.now().strftime("%Y-%m-%d")
    count = {}
    for a in attrs.values():
        count[a.get("set")] = count.get(a.get("set"), 0) + 1
    out = [
        {"name": s["name"], "code": s["code"].upper(), "release_date": s["released_at"]}
        for s in _get_json(SCRYFALL_SETS).get("data", [])
        if s.get("set_type") in ("expansion", "core", "draft_innovation") and not s.get("digital")
        and (s.get("released_at") or "9999") <= today and count.get(s["code"], 0) >= SET_MIN_CARDS
    ]  # fmt: skip
    return sorted(out, key=lambda s: s["release_date"])


def is_stale(path, max_age_days):
    if not os.path.isfile(path):
        return True
    if max_age_days is None:
        return False
    try:
        with open(path, encoding="utf-8") as f:
            pool = json.load(f)
        fetched = pool.get("fetched", "")
        if pool.get("standby"):  # Scryfall's is fuller: ask for it again tomorrow
            max_age_days = min(max_age_days, 1)
        age = (datetime.now(timezone.utc) - datetime.fromisoformat(fetched)).days
    except (OSError, ValueError, TypeError):
        return True
    return age >= max_age_days


def build(fmt, data_dir, max_age_days=14, quiet=False):
    path = pool_path(fmt, data_dir)
    if not is_stale(path, max_age_days):
        if not quiet:
            print(f"Card pool for {fmt} is current: {path}")
        return path
    if not quiet:
        print(f"Fetching the {fmt} card pool from Scryfall...")
    standby = False
    try:
        names, attrs = fetch_pool(fmt)
    except (OSError, ValueError) as e:
        print(f"  ! Scryfall didn't answer ({e}). Trying MTGJSON.")
        try:
            names, attrs = pool_from_mtgjson(fmt, data_dir)
        except (OSError, ValueError, KeyError, RuntimeError) as also:
            print(f"  ! {also}")
            raise e from also
        standby = True
    if len(names) < 100:
        raise SystemExit(f"Only {len(names)} cards came back for {fmt}. Refusing to write a pool that small.")
    payload = {
        "format": fmt,
        "fetched": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "source": "MTGJSON AtomicCards" if standby else f"{SCRYFALL_SEARCH}?q=legal:{scryfall_key(fmt)}",
        **({"standby": True} if standby else {}),
        "count": len(names),
        # `cards` stays a flat list of names. validate_events.py reads it that
        # way on every run, and Phill's 2026-09-07 constraint was to add the
        # attributes as a separate map rather than reshape this.
        "cards": names,
        "attributes": attrs,
    }
    store.write(path, payload)
    try:
        sets = None if standby else released_sets(attrs, fmt)
    except (OSError, ValueError, KeyError) as e:
        print(f"  ! couldn't read Scryfall's set list ({e}): a new set won't open a new era until it can.")
    else:
        if sets is not None:
            store.write(os.path.join(data_dir, "sets_seen.json"), {"fetched": payload["fetched"], "sets": sets})
    if not quiet:
        print(f"Wrote {len(names)} legal card names to {path}")
    if not standby:
        from mtg_data.ingest import fetch_card_names

        try:
            n = fetch_card_names.update()
        except (OSError, ValueError, KeyError) as e:
            print(f"  ! couldn't read the other names cards are printed under ({e}): the ones on file still count.")
        else:
            if n and not quiet:
                print(f"  {n} other names cards are printed under")
    return path


def load_pool(fmt, data_dir):
    """Return (set_of_lowercase_names, meta) or (None, None) if there's no cache."""
    path = pool_path(fmt, data_dir)
    if not os.path.isfile(path):
        return None, None
    try:
        with open(path, encoding="utf-8") as f:
            payload = json.load(f)
    except (OSError, ValueError):
        return None, None
    cards = payload.get("cards") or []
    if not cards:
        return None, None
    # "attributes" is excluded alongside "cards": meta is stamped onto the
    # quarantine report, and a 5,000-entry map does not belong in it.
    meta = {k: v for k, v in payload.items() if k not in ("cards", "attributes")}
    return set(cards), meta


def load_attributes(fmt, data_dir):
    """
    name -> {cmc, colors, color_identity, type_line}, lowercase keys.

    Returns {} when the pool file is missing or predates attributes being
    stored. That is a real state and callers must say so rather than reporting
    a colour or curve answer built on nothing: a pool cached before 2026-09-08
    has names only. `python mtg.py build-card-pool --max-age-days 0` refills it.
    """
    path = pool_path(fmt, data_dir)
    try:
        with open(path, encoding="utf-8") as f:
            payload = json.load(f)
    except (OSError, ValueError):
        return {}
    attrs = payload.get("attributes")
    return attrs if isinstance(attrs, dict) else {}


def main():
    parser = argparse.ArgumentParser(description="Cache a format's legal card pool from Scryfall.")
    parser.add_argument("--format", default=None, help="Format name. Overrides mtg_config.json.")
    parser.add_argument("--max-age-days", type=int, default=14,
                        help="Refetch if the cache is at least this old. 0 forces a refresh.")
    args = parser.parse_args()

    config = load_config()
    fmt = (args.format or config.get("format", "Standard")).strip()
    data_dir = resolve_data_dir(fmt, ROOT_DIR)
    build(fmt, data_dir, max_age_days=args.max_age_days)


if __name__ == "__main__":
    main()
