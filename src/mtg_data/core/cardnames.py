"""
One name per card, whichever site printed it.

MTGO and Arena sell the Marvel's Spider-Man cards as Through the Omenpaths, under other names: Superior Spider-Man is
Kavaero, Mind-Bitten there. mtgtop8, melee.gg, Scryfall and MTGJSON use the paper names, so until 4.0.0 the same deck
from two sites looked like two decks: 1 MTGO list in 6 had such a card, 81 lists were dropped from the simulator's
opponents as unreadable, and a list pasted from MTGO was turned away as having an unknown card in it.

config/mtgo_card_names.json holds the pairs, from Scryfall's own record of the set. Everything that stores or reads a
list passes it through board().

Other sets print a card under a name from somebody else's world: Cavern of Souls is Paths of the Dead in The Lord of the
Rings. Those are in config/card_names.json, and the ones printed since in ~/.mtg-data/card_names.json. Both come from
ingest/fetch_card_names.py.
"""

import functools
import json
import os
import re
import unicodedata

from mtg_data.core.paths import CONFIG_DIR

_HALVES = re.compile(r"\s*/+\s*")
_QUOTES = str.maketrans({**dict.fromkeys("\u2019\u2018\u02bc\u0060\u00b4", "'"), **dict.fromkeys("\u201c\u201d", '"'),
                         "\u00c6": "Ae", "\u00e6": "ae"})  # fmt: skip


LEARNED = os.path.join(os.path.expanduser("~"), ".mtg-data", "card_names.json")
_SOME = {}  # names found while there's nowhere to keep them


def on_file(path):
    """What's in a file of names. One that isn't there, or won't open, has none: a list still reads without them."""
    try:
        with open(path, encoding="utf-8") as fh:
            got = json.load(fh)
        return got if isinstance(got.get("names"), dict) else {}
    except (OSError, ValueError, AttributeError):
        return {}


@functools.cache
def _names():
    with open(os.path.join(CONFIG_DIR, "mtgo_card_names.json"), encoding="utf-8") as fh:
        mtgo_ = json.load(fh)["names"]
    with open(os.path.join(CONFIG_DIR, "card_names.json"), encoding="utf-8") as fh:
        printed = json.load(fh)["names"]
    learned = on_file(LEARNED).get("names", {})
    return {plain(k): v for names in (learned, printed, mtgo_, _SOME) for k, v in names.items()}


def forget():
    """Read the files again: there's something new in one."""
    _names.cache_clear()
    paper.cache_clear()


def also(names):
    """Count these too, until the tool stops."""
    _SOME.update(names)
    forget()


@functools.lru_cache(maxsize=200_000)
def paper(name):
    """The name a card goes by, whichever printing a list has. Any other name comes back as it was, with a split card's
    halves apart the way Scryfall prints them: MTGO writes Fire/Ice and Arena Fire /// Ice."""
    if "/" in name:
        apart = _HALVES.sub(" // ", name)
        return _names().get(plain(name)) or _names().get(plain(apart)) or apart
    return _names().get(plain(name), name)


def one_accent(names):
    """{name: the one with its accents} for the names some site prints without them. MTGO has Lórien Revealed where
    mtgtop8 has Lorien Revealed, and a third of the lists playing it were counted under another card."""
    by = {}
    for n in names:
        by.setdefault(plain(n), set()).add(n)
    out = {}
    for same in by.values():
        if len(same) > 1:
            real = max(sorted(same), key=lambda n: sum(ord(c) > 127 for c in n))
            out.update({n: real for n in same if n != real})
    return out


def plain(name):
    """A name as anybody might type it: no accents, no capitals, straight quotes."""
    s = name.translate(_QUOTES)
    s = unicodedata.normalize("NFKD", s).encode("ascii", "ignore").decode()
    return re.sub(r"\s+", " ", s).strip().lower()


def mtgo(name):
    """The name MTGO knows a paper card by: what a list has to say to be imported there."""
    return _online().get(name, name)


@functools.cache
def _online():
    with open(os.path.join(CONFIG_DIR, "mtgo_card_names.json"), encoding="utf-8") as fh:
        return {v: k for k, v in json.load(fh)["names"].items()}


def board(cards):
    """{card: copies} under paper names."""
    out = {}
    for name, n in (cards or {}).items():
        name = paper(name)
        out[name] = out.get(name, 0) + n
    return out


def deck(d):
    """A stored list with its cards, and any commander, under paper names. Changes d and returns it."""
    for key in ("mainboard", "sideboard"):
        if d.get(key):
            d[key] = board(d[key])
    if d.get("commanders"):
        d["commanders"] = [paper(c) for c in d["commanders"]]
    return d
