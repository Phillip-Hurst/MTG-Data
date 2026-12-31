#!/usr/bin/env python3
"""
The other names cards are printed under, from Scryfall: Paths of the Dead is Cavern of Souls, and Ken, Burning Brawler
is Aisha of Sparks and Smoke.

    python mtg.py fetch-card-names            bring this computer's copy up to date
    python mtg.py fetch-card-names --ship     write config/card_names.json, before a release

config/card_names.json comes with the tool. Two things keep up with what's printed after it: build-card-pool runs this
when it fetches a format's cards, and a pasted list with a name nobody knows has that name looked up (look_up). Both
write to ~/.mtg-data/card_names.json, and core/cardnames.py reads the two together.

Scryfall calls the name on a card's own printing flavor_name for most sets, and printed_name for the Secret Lairs that
came out before the card had a name of its own.
"""

import argparse
import datetime as dt
import os
import re
import threading
import time
import urllib.error
import urllib.parse

from mtg_data.core import cardnames, store
from mtg_data.core.paths import CONFIG_DIR
from mtg_data.ingest.build_card_pool import REQUEST_GAP_S, SCRYFALL_SEARCH, _get_json

SHIPPED = os.path.join(CONFIG_DIR, "card_names.json")
CATALOG = "https://api.scryfall.com/catalog/card-names"
EVERY = ("has:flavorname", "lang:en has:printedname")
WEEK = 7
FEWEST = 400  # there were 811 on 2026-12-31, so a lot fewer is a search that went wrong
MOST = 12  # names asked about at once: past that it isn't a decklist
QUIET = 300  # seconds to leave Scryfall alone after it didn't answer
NOT_CARDS = {"token", "double_faced_token", "art_series", "emblem"}

ABOUT = (
    "The other names cards are printed under, and their own. From Scryfall, by `python mtg.py fetch-card-names`. "
    "core/cardnames.py reads it."
)

_asked, _lock, _down = set(), threading.Lock(), [0.0]


def named(cards):
    """{the name on the card: the card's own name} for each printing that has one. A two-sided card goes by both names
    or by its front's, since that's how sites write one."""
    out = {}
    for c in cards:
        if c.get("layout") in NOT_CARDS or c.get("lang", "en") != "en":
            continue
        faces, real = c.get("card_faces") or [], c["name"].split(" // ")
        if len(set(real)) == 1:  # the same card on both sides
            real = real[:1]
        for key in ("flavor_name", "printed_name"):
            if c.get(key):
                out[c[key]] = " // ".join(real)
            on = [f.get(key) for f in faces]
            if on and on[0]:
                out[on[0]] = real[0]
                if len(real) > 1 and all(on):
                    out[" // ".join(on)] = " // ".join(real)
    plain = cardnames.plain
    return {k: v for k, v in out.items() if re.search("[a-z]", plain(k)) and plain(k) != plain(v)}


def _url(q):
    return f"{SCRYFALL_SEARCH}?" + urllib.parse.urlencode(dict(q=q, unique="prints", include_extras="true"))


def _search(q):
    url, out = _url(q), []
    while url:
        got = _get_json(url)
        out += got.get("data", [])
        url = got.get("next_page")
        time.sleep(REQUEST_GAP_S)
    return out


def every():
    """All of them. A name that's also some other card's own is left out: that card is the one people mean."""
    real = {cardnames.plain(x) for n in _get_json(CATALOG)["data"] for x in (n, *n.split(" // "))}
    out = {k: v for q in EVERY for k, v in named(_search(q)).items() if cardnames.plain(k) not in real}
    if len(out) < FEWEST:
        raise ValueError(f"Scryfall listed {len(out)} other names, and there are more than {FEWEST}")
    return dict(sorted(out.items()))


def _write(path, names, read):
    store.write(path, dict(about=ABOUT, read=read, names=names))


def age(path=None):
    """Days since this computer's copy, or the one that came with the tool, was read from Scryfall."""
    read = max(str(cardnames.on_file(p).get("read") or "2000-01-01") for p in (SHIPPED, path or cardnames.LEARNED))
    return (dt.date.today() - dt.date.fromisoformat(read[:10])).days


def update(max_age_days=WEEK):
    """Read them all again if it's been a week. How many there are, or None when it's too soon to ask."""
    if age() < max_age_days:
        return None
    names = every()
    with _lock:
        _write(cardnames.LEARNED, names, dt.date.today().isoformat())
        cardnames.forget()
    return len(names)


def look_up(names):
    """Ask Scryfall what these are, for a printing newer than the names on file. True if it knew one. Asked once each: a
    misspelled card would otherwise be asked about every time its list is read."""
    with _lock:
        new = [n for n in dict.fromkeys(names) if n not in _asked]
        ask = [n for n in new if cardnames.plain(n) and not re.search(r'["\\]', n)][:MOST]
        if not ask or time.time() < _down[0]:
            return False
        try:
            url = _url(" or ".join(f'!"{n}"' for n in ask))
            cards = _get_json(url, attempts=1, timeout=8).get("data", [])
        except urllib.error.HTTPError as e:
            if e.code != 404:  # which is how it says no card has any of these names
                _down[0] = time.time() + QUIET
                return False
            cards = []
        except (OSError, ValueError):
            _down[0] = time.time() + QUIET
            return False
        _asked.update(ask)
        want = {cardnames.plain(n) for n in ask}
        want -= {cardnames.plain(x) for c in cards if c.get("layout") not in NOT_CARDS for x in c["name"].split(" // ")}
        found = {k: v for k, v in named(cards).items() if cardnames.plain(k) in want}
        if not found:
            return False
        had = cardnames.on_file(cardnames.LEARNED)
        kept = dict(sorted({**had.get("names", {}), **found}.items()))
        try:
            _write(cardnames.LEARNED, kept, had.get("read") or "2000-01-01")
        except OSError:
            cardnames.also(found)  # nowhere to keep them, so they're good until this stops
            return True
        cardnames.forget()
        return True


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--ship", action="store_true", help="write config/card_names.json, the copy that ships")
    a = ap.parse_args(argv)
    try:
        if a.ship:
            names = every()
            _write(SHIPPED, names, dt.date.today().isoformat())
            n, path = len(names), SHIPPED
        else:
            n, path = update(max_age_days=0), cardnames.LEARNED
    except (OSError, ValueError, KeyError) as e:
        raise SystemExit(f"fetch-card-names: {e}. The names on file are as they were.") from e
    print(f"{n} other names for cards: {path}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
