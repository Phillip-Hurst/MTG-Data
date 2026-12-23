"""
One name per card, whichever site printed it.

MTGO and Arena sell the Marvel's Spider-Man cards as Through the Omenpaths, under other names: Superior Spider-Man is
Kavaero, Mind-Bitten there. mtgtop8, melee.gg, Scryfall and MTGJSON use the paper names, so until 4.0.0 the same deck
from two sites looked like two decks: 1 MTGO list in 6 had such a card, 81 lists were dropped from the simulator's
opponents as unreadable, and a list pasted from MTGO was turned away as having an unknown card in it.

config/mtgo_card_names.json holds the pairs, from Scryfall's own record of the set. Everything that stores or reads a
list passes it through board().
"""

import functools
import json
import os

from mtg_data.core.paths import CONFIG_DIR


@functools.cache
def _names():
    with open(os.path.join(CONFIG_DIR, "mtgo_card_names.json"), encoding="utf-8") as fh:
        return {k.lower(): v for k, v in json.load(fh)["names"].items()}


def paper(name):
    """The name a card has on paper. Any other name comes back as it was."""
    return _names().get(name.lower(), name)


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
