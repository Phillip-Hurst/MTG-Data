"""
Card data for the simulator: MTGJSON AtomicCards, cached in the format's data
folder, plus the decklist parser and the legality check.

Scryfall's API refuses unattended fetches from some hosts, so the simulator
reads MTGJSON's atomic file instead. It carries oracle text, costs, colour
identity and per-format legality in one download.
"""

import gzip
import json
import os
import re
import time
import unicodedata
import urllib.request

ATOMIC_URL = "https://mtgjson.com/api/v5/AtomicCards.json.gz"
CACHE_NAME = "mtgjson_AtomicCards.json.gz"
MAX_AGE_DAYS = 7
BASICS = {
    "Plains",
    "Island",
    "Swamp",
    "Mountain",
    "Forest",
    "Wastes",
    "Snow-Covered Plains",
    "Snow-Covered Island",
    "Snow-Covered Swamp",
    "Snow-Covered Mountain",
    "Snow-Covered Forest",
}


def norm(name):
    s = unicodedata.normalize("NFKD", name).encode("ascii", "ignore").decode()
    return re.sub(r"\s+", " ", s).strip().lower()


def load_atomic(data_dir, refresh=False):
    """Return MTGJSON's atomic card data, downloading it when the cache is missing or stale."""
    path = os.path.join(data_dir, CACHE_NAME)
    fresh = os.path.exists(path) and (time.time() - os.path.getmtime(path)) < MAX_AGE_DAYS * 86400
    if refresh or not fresh:
        try:
            req = urllib.request.Request(ATOMIC_URL, headers={"User-Agent": "mtg-data deck-sim"})
            with urllib.request.urlopen(req, timeout=120) as r:
                blob = r.read()
            tmp = path + ".part"
            with open(tmp, "wb") as fh:
                fh.write(blob)
            os.replace(tmp, path)
        except OSError as e:
            if not os.path.exists(path):
                raise RuntimeError(f"no card data: download failed ({e}) and there is no cache at {path}") from e
            print(
                f"deck-sim: card data download failed ({e}); using the cache from "
                f"{time.strftime('%Y-%m-%d', time.localtime(os.path.getmtime(path)))}"
            )
    with gzip.open(path, "rt", encoding="utf-8") as fh:
        return json.load(fh)["data"]


class Index:
    """Resolve the names decklists use onto MTGJSON's atomic keys."""

    def __init__(self, atomic):
        self.atomic = atomic
        self.by_norm = {}
        for key in atomic:  # a card's own name wins over another card's face name (Lightning Bolt, Swords)
            self.by_norm.setdefault(norm(key), key)
        for key, faces in atomic.items():
            if " // " in key:
                self.by_norm.setdefault(norm(key.split(" // ")[0]), key)
                self.by_norm.setdefault(norm(key.replace(" // ", "/")), key)
            for f in faces:
                if f.get("faceName"):
                    self.by_norm.setdefault(norm(f["faceName"]), key)

    def resolve(self, name):
        n = norm(name)
        return self.by_norm.get(n) or self.by_norm.get(n.split(" // ")[0]) or self.by_norm.get(n.split("/")[0].strip())

    def subset(self, keys):
        return {k: self.atomic[k] for k in keys if k in self.atomic}


_LINE = re.compile(r"^\s*(\d+)x?\s+(.+?)\s*(?:\(\w+\)\s*[\w-]*)?\s*(?:\*F\*|\*E\*)?\s*$")
_HEADERS = {
    "commander": "commander",
    "commanders": "commander",
    "deck": "main",
    "main": "main",
    "mainboard": "main",
    "sideboard": "side",
    "companion": "side",
    "maybeboard": "maybe",
    "considering": "maybe",
    "tokens": "maybe",
}


def parse_decklist(text):
    """
    Parse a Moxfield, MTGO or Arena text export.

    Returns {'main': {name: n}, 'side': {...}, 'commander': [names], 'blocks': [...]}.
    Moxfield's plain export puts the commander after a blank line at the end
    with no header, so the trailing block is kept for the caller to judge.
    """
    out = {"main": {}, "side": {}, "commander": [], "blocks": []}
    section = "main"
    block = []
    for raw in text.splitlines():
        line = raw.strip()
        head = line.rstrip(":").lower()
        if not line:
            if block:
                out["blocks"].append(block)
                block = []
            continue
        if head in _HEADERS:
            section = _HEADERS[head]
            if block:
                out["blocks"].append(block)
                block = []
            continue
        if head.startswith("sideboard"):
            section = "side"
            continue
        m = _LINE.match(line)
        if not m:
            continue
        n, name = int(m.group(1)), m.group(2).strip()
        block.append((section, name, n))
        if section == "commander":
            out["commander"].append(name)
        elif section in ("main", "side"):
            out[section][name] = out[section].get(name, 0) + n
    if block:
        out["blocks"].append(block)
    return out


def split_trailing_commander(parsed, index):
    """Moxfield: a final block of one or two legendary cards after a blank line is the commander."""
    if parsed["commander"] or len(parsed["blocks"]) < 2:
        return parsed
    last = parsed["blocks"][-1]
    if not 1 <= len(last) <= 2 or any(sec != "main" or n != 1 for sec, _, n in last):
        return parsed
    for _, name, _ in last:
        key = index.resolve(name)
        f = index.atomic[key][0] if key else {}
        if "Legendary" not in f.get("supertypes", []):
            return parsed
    for _, name, _ in last:
        parsed["commander"].append(name)
        parsed["main"][name] -= 1
        if parsed["main"][name] <= 0:
            del parsed["main"][name]
    return parsed


def check_deck(main, commanders, prof, index):
    """
    Problems that make the simulation meaningless, as a list of strings.
    An empty list means the deck is legal for the profile as far as MTGJSON knows.
    """
    problems = []
    total = sum(main.values()) + len(commanders)
    size = prof["deck_size"]
    if prof["exact_size"] and total != size:
        problems.append(f"deck has {total} cards with the commander; {prof['name']} needs exactly {size}")
    if not prof["exact_size"] and total < size:
        problems.append(f"deck has {total} cards; {prof['name']} needs at least {size}")
    if prof["commander"] and not commanders:
        problems.append("no commander found; pass --commander or put it under a Commander header")
    unknown = [n for n in list(main) + list(commanders) if not index.resolve(n)]
    if unknown:
        problems.append(f"no card data for: {', '.join(sorted(unknown))}")
    ident = set()
    for c in commanders:
        key = index.resolve(c)
        if key:
            ident |= set(index.atomic[key][0].get("colorIdentity", []))
    for name, n in sorted(main.items()):
        key = index.resolve(name)
        if not key:
            continue
        f = index.atomic[key][0]
        legal = (f.get("legalities") or {}).get(prof["legality"])
        if legal not in ("Legal", "Restricted"):
            problems.append(f"{name} is {legal or 'not legal'} in {prof['name']}")
        limit = 1 if legal == "Restricted" else prof["max_copies"]
        unlimited = name in BASICS or "A deck can have any number of cards named" in (f.get("text") or "")
        if n > limit and not unlimited:
            problems.append(f"{n} copies of {name}; the limit is {limit}")
        if prof["commander"] and commanders and not set(f.get("colorIdentity", [])) <= ident:
            problems.append(f"{name} is outside the commander's colour identity")
    for c in commanders:
        key = index.resolve(c)
        if key:
            legal = (index.atomic[key][0].get("legalities") or {}).get(prof["legality"])
            if legal not in ("Legal", "Restricted"):
                problems.append(f"commander {c} is {legal or 'not legal'} in {prof['name']}")
    return problems


def colour_identity(main, commanders, index):
    cards = commanders or list(main)
    ident = set()
    for n in cards:
        key = index.resolve(n)
        if key:
            ident |= set(index.atomic[key][0].get("colorIdentity", []))
    return "".join(c for c in "WUBRG" if c in ident)
