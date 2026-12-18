"""
Rules profiles: what changes between formats as far as the simulator cares.

A profile names the deck size, the copy limit, the starting life, whether a
commander sits in the command zone, and which MTGJSON legality key to check.
Everything else in the engine is shared. Multiplayer formats are listed so a
user hears "not modelled" rather than "unknown format".
"""

_BASE = {
    "life": 20,
    "life_floor": 5,
    "commander": False,
    "commander_tax": 2,
    "deck_size": 60,
    "exact_size": False,
    "max_copies": 4,
    "players": 2,
    "mulligan": "london",
}

FORMATS = {
    "standard": {"name": "Standard", "legality": "standard"},
    "pioneer": {"name": "Pioneer", "legality": "pioneer"},
    "modern": {"name": "Modern", "legality": "modern"},
    "legacy": {"name": "Legacy", "legality": "legacy"},
    "vintage": {"name": "Vintage", "legality": "vintage"},
    "pauper": {"name": "Pauper", "legality": "pauper"},
    "premodern": {"name": "Premodern", "legality": "premodern"},
    "duel commander": {
        "name": "Duel Commander",
        "legality": "duel",
        "commander": True,
        "deck_size": 100,
        "exact_size": True,
        "max_copies": 1,
    },
    "commander": {
        "name": "Commander",
        "legality": "commander",
        "commander": True,
        "deck_size": 100,
        "exact_size": True,
        "max_copies": 1,
        "life": 40,
        "players": 4,
    },
    "cedh": {
        "name": "cEDH",
        "legality": "commander",
        "commander": True,
        "deck_size": 100,
        "exact_size": True,
        "max_copies": 1,
        "life": 40,
        "players": 4,
    },
}

ALIASES = {
    "dc": "duel commander",
    "duel": "duel commander",
    "duel-commander": "duel commander",
    "french commander": "duel commander",
    "edh": "commander",
    "multiplayer commander": "commander",
}


def profile(name):
    """The rules profile for a format name, or None if the simulator doesn't know it."""
    key = (name or "").strip().lower().replace("_", " ")
    key = ALIASES.get(key, key)
    if key not in FORMATS:
        return None
    out = dict(_BASE)
    out.update(FORMATS[key])
    out["key"] = key
    return out


def known():
    return sorted(FORMATS[k]["name"] for k in FORMATS)
