"""
Card data for the simulator: MTGJSON AtomicCards, cached in the format's data
folder, plus the decklist parser and the legality check.

Scryfall's API refuses unattended fetches from some hosts, so the simulator
reads MTGJSON's atomic file instead. It carries oracle text, costs, colour
identity and per-format legality in one download.
"""

import gzip
import html
import json
import os
import re
import time
import urllib.request

from mtg_data.core import cardnames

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


norm = cardnames.plain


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
                why = getattr(e, "reason", None) or e
                raise RuntimeError(
                    f"Card data wouldn't download from mtgjson.com ({why}), and there's no earlier copy to use. "
                    "Check the connection, then try again."
                ) from e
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
        n = norm(cardnames.paper(name.strip()))
        return self.by_norm.get(n) or self.by_norm.get(n.split(" // ")[0]) or self.by_norm.get(n.split("/")[0].strip())

    def subset(self, keys):
        return {k: self.atomic[k] for k in keys if k in self.atomic}


# Three digits of copies at most: "999999999 Island" was read, and filled the memory with Islands.
# After the name come the set, the collector number ("(SLD) 1★"), a foil mark and Moxfield's #tags, in that order.
_LINE = re.compile(
    r"^\s*(\d{1,3})x?\s+(?:\[\w+(?:[:#]\w+)?\]\s*)?(.+?)\s*(?:<[^>]*>\s*)?(?:[(\[]\w+[)\]]\s*[^\s#*\[]*)?\s*(?:\*\w+\*\s*)*(?:\s#.*)?$"
)
_SB = re.compile(r"^SB:\s*", re.I)
_HEADERS = {
    "commander": "commander",
    "commanders": "commander",
    "deck": "main",
    "main": "main",
    "mainboard": "main",
    "main deck": "main",
    "maindeck": "main",
    "sideboard": "side",
    "side": "side",
    "sb": "side",
    "companion": "companion",
    "maybeboard": "maybe",
    "considering": "maybe",
    "tokens": "maybe",
}

# "Creatures (24)" over a block of cards says what they are, and the section goes on.
_KINDS = re.compile(
    r"(creature|instant|sorcer|artifact|enchantment|planeswalker|land|battle|spell|other|non-?creature)\w*( spells?)?",
    re.I,
)


_SIDEBOARD = re.compile(r"side ?board[\s:(\[-]*\d*\s*(cards?)?[\s:)\]]*")  # and "Sideboard notes: ..." is a note


def _card(line):
    """The match for a card's line, or None. Nothing longer than a card's name and printing gets as far as the pattern:
    a line padded with 1,200 spaces held the page up for 25 seconds."""
    line = " ".join(line.split())
    return _LINE.match(line) if len(line) <= 250 else None


def _heading(line):
    """(what a line opens, or "" for a heading that opens nothing, or None when it isn't one)."""
    bare = re.sub(r"\s*[(\[]\d+[)\]]\s*$", "", line.lstrip("/# ").rstrip(": ")).rstrip(": ").lower()
    if bare in _HEADERS:
        return _HEADERS[bare]
    if _SIDEBOARD.fullmatch(bare):
        return "side"
    return "" if _KINDS.fullmatch(bare) else None


def plain(text):
    """An MTGO .dek file (XML), or a Forge or XMage .dck one, as the plain text every other export is."""
    main, side = [], []
    if "<Cards " in text:
        for tag in re.findall(r"<Cards\s([^>]*)", text):
            got = {k.lower(): html.unescape(v) for k, v in re.findall(r'(\w+)="([^"]*)"', tag)}
            if got.get("name") and got.get("quantity", "").isdigit():
                where = side if got.get("sideboard", "").lower() == "true" else main
                where.append(f"{got['quantity']} {got['name']}")
        return "\n".join([*main, "", "Sideboard", *side])
    printed = re.findall(r"^\s*(SB:)?\s*(\d+)\s+\[\w+:\w+\]\s*(.+?)\s*$", text, re.M)  # XMage: "SB: 2 [XLN:65] Opt"
    if printed:
        for sb, n, name in printed:
            (side if sb else main).append(f"{n} {name}")
        return "\n".join([*main, "", "Sideboard", *side])
    if re.search(r"^\[(main|sideboard|commander)\]\s*$", text, re.I | re.M):
        text = re.sub(r"^\[metadata\]\s*$.*?(?=^\[|\Z)", "", text, flags=re.I | re.M | re.S)
        text = re.sub(r"^\[(\w+)\]\s*$", r"\n\1", text, flags=re.M)
        return re.sub(r"\|.*$", "", text, flags=re.M)  # "4 Opt|XLN|1": the set and the printing
    return text


def parse_decklist(text):
    """
    Parse a Moxfield, MTGO or Arena text export, an MTGO .dek file or a Forge .dck one.

    Returns {'main': {name: n}, 'side': {...}, 'commander': [names], 'blocks': [...]}.
    Moxfield's plain export puts the commander after a blank line at the end
    with no header, so the trailing block is kept for the caller to judge.
    """
    out = {"main": {}, "side": {}, "commander": [], "blocks": []}
    section = "main"
    block = []
    for raw in plain(text).splitlines():
        line = raw.strip()
        head = _heading(line) if line else None
        if head == "":
            continue
        if not line or head:
            if block:
                out["blocks"].append(block)
                if section in ("commander", "companion"):
                    section = "main"  # one card, a blank line, then the deck
            block = []
            section = head or section
            continue
        sb = _SB.match(line)  # "SB: 2 Negate", the way older exports mark a sideboard
        m = _card(line[sb.end() :] if sb else line)
        if not m:
            continue
        n, name, where = int(m.group(1)), m.group(2).strip(), "side" if sb or section == "companion" else section
        block.append((where, name, n))
        if where == "commander":
            out["commander"].append(name)
        elif where in ("main", "side"):
            out[where][name] = out[where].get(name, 0) + n
    if block:
        out["blocks"].append(block)
    return out


def unread(text):
    """The lines of a pasted list that aren't a card, a heading or a note, as typed: likely cards nobody counted."""
    out = []
    for raw in plain(text).splitlines():
        line = raw.strip()
        if not line or _heading(line) is not None or line.lower().startswith(("//", "#", "about", "name ")):
            continue  # Arena's export opens with "About" and "Name <deck>"
        sb = _SB.match(line)
        if not _card(line[sb.end() :] if sb else line):
            out.append(line)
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


def split_trailing_sideboard(parsed):
    """MTGO's text export, and most lists copied off a page: the maindeck, a blank line, the sideboard, and nothing to
    say so. For a format with sideboards: in the others the last card alone is the commander.

    The blank line to split at is the one with 60 cards above it, or 80. When none has, the count is off by a card or
    two and the nearest to 60 is it. A maindeck typed in blocks comes to 60 all together, and stays as it is."""
    blocks, total = parsed["blocks"], sum(parsed["main"].values())
    if parsed["side"] or len(blocks) < 2 or total <= 60 or any(sec != "main" for b in blocks for sec, _name, _k in b):
        return parsed
    sizes = [sum(k for _sec, _name, k in b) for b in blocks]
    cuts = [(sum(sizes[:i]), i) for i in range(1, len(blocks)) if 1 <= sum(sizes[i:]) <= 17]
    exact = [i for above, i in cuts if above in (60, 80)]
    near = [(abs(above - 60), i) for above, i in cuts if abs(above - 60) <= 5] if total >= 66 and total != 80 else []
    if not exact and not near:
        return parsed
    at = exact[0] if exact else min(near)[1]
    parsed["main"], parsed["side"] = {}, {}
    for i, b in enumerate(blocks):
        board = parsed["main" if i < at else "side"]
        for _sec, name, k in b:
            board[name] = board.get(name, 0) + k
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


def swap_cards(ours, line, prof, index, ident=None):
    """(label, cards) for one variant of a list. A line is 'OUT -> IN', or several joined with ';'. A number swaps that
    many copies: '2 Spell Pierce -> 2 Spell Snare', or '2 Spell Pierce -> Spell Snare'. Each card goes into the slot of
    the one it replaces, so every variant sees the same shuffles. ValueError says what's wrong with the line."""
    v, labels, brought = list(ours), [], set()
    for sw in (p.strip() for p in line.split(";")):
        if not sw:
            continue
        if "->" not in sw:
            raise ValueError(f"a swap needs 'OUT -> IN', got {sw!r}")
        (n_out, out_n), (n_in, in_n) = (_counted(x.strip(), index) for x in sw.split("->", 1))
        if n_out and n_in and n_out != n_in:
            raise ValueError(f"{sw!r} takes out {n_out} and puts in {n_in}; the list has to stay the same size")
        n = n_out or n_in or 1
        ok, ik = index.resolve(out_n), index.resolve(in_n)
        if ok not in v:
            raise ValueError(f"can't swap out {out_n!r}: it isn't in the list")
        if v.count(ok) < n:
            raise ValueError(f"can't swap out {n} {out_n}: the list has {v.count(ok)}")
        if not ik:
            raise ValueError(f"can't swap in {in_n!r}: no card by that name")
        f = index.atomic[ik][0]
        legal = (f.get("legalities") or {}).get(prof["legality"])
        if legal not in ("Legal", "Restricted"):
            raise ValueError(f"{in_n} is {legal or 'not legal'} in {prof['name']}")
        if prof["commander"] and ident and not set(f.get("colorIdentity", [])) <= set(ident):
            raise ValueError(f"{in_n} is outside the commander's colour identity")
        for _ in range(n):
            v[v.index(ok)] = ik
        brought.add((ik, in_n, 1 if legal == "Restricted" else prof["max_copies"]))
        labels.append(f"{n} {in_n} for {n} {out_n}" if n > 1 else f"{in_n} for {out_n}")
    for ik, name, limit in brought:  # once the whole variant is made: one swap can make room for another
        text = index.atomic[ik][0].get("text") or ""
        if v.count(ik) > limit and name not in BASICS and "A deck can have any number of cards named" not in text:
            raise ValueError(f"that makes {v.count(ik)} copies of {name}; the limit is {limit}")
    return " + ".join(labels), v


def _counted(text, index):
    """('2 Spell Pierce') -> (2, 'Spell Pierce'). A name that starts with a number stays whole."""
    m = re.match(r"(\d+)x?\s+(.+)", text)
    if m and not index.resolve(text):
        return int(m.group(1)), m.group(2)
    return 0, text


def colour_identity(main, commanders, index):
    cards = commanders or list(main)
    ident = set()
    for n in cards:
        key = index.resolve(n)
        if key:
            ident |= set(index.atomic[key][0].get("colorIdentity", []))
    return "".join(c for c in "WUBRG" if c in ident)
