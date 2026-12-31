"""
The card file the simulator plays from, with one format's cards in it and only what the tool reads of them.

    python mtg.py fetch-cards --format Modern
    python mtg.py fetch-cards --format Modern --refresh

The Android app needs this: MTGJSON's whole file takes 770 MB to open, and Android closes an app for less. So it's read
a card at a time as it downloads, and what's left is written to the same place under the same name (sim/cardpool.py
reads it). A PC keeps the whole one, which cardpool fetches by itself.

It's 8 MB for Standard and up to 53 for the formats with every card, so it's only fetched again when there's a reason
to: a set or a ban since, or a month gone by.
"""

import argparse
import datetime as dt
import glob
import gzip
import json
import os
import re
import shutil
import sys
import urllib.request

from mtg_data.core import era, workspace
from mtg_data.core.paths import resolve_data_dir
from mtg_data.sim import cardpool, forge, formats

URL = "https://mtgjson.com/api/v5/{}.json.gz"
OWN = {"standard", "pioneer", "modern", "legacy", "vintage", "pauper"}  # a file each. The rest are in AtomicCards
KEEP_DAYS = 30
FEWEST = 500  # cards. Fewer means something's wrong with the file, and the one on disk stays
# Nothing in the tool reads these, and they're most of the file.
UNREAD = {"foreignData", "rulings", "purchaseUrls", "identifiers", "leadershipSkills", "relatedCards", "edhrecRank",
          "edhrecSaltiness", "convertedManaCost", "faceConvertedManaCost"}  # fmt: skip


def slim(faces, key):
    """A card with only what the tool reads, or None when this format has never had it. One that's banned stays, so a
    list that plays it is told so."""
    if not any(key in (f.get("legalities") or {}) for f in faces):
        return None
    out = [{k: v for k, v in f.items() if k not in UNREAD} for f in faces]
    for f in out:
        f["legalities"] = {k: v for k, v in (f.get("legalities") or {}).items() if k == key}
    return out


def entries(text, chunk=2**20):
    """What's in an open MTGJSON file's "meta", then each (name, faces), with one card in memory at a time."""
    decode, buf, at = json.JSONDecoder().raw_decode, "", 0
    space = re.compile(r"[\s,:]*")

    def more():
        nonlocal buf, at
        got = text.read(chunk)
        buf, at = buf[at:] + got, 0
        return bool(got)

    def value():
        nonlocal at
        while True:
            start = space.match(buf, at).end()
            try:
                got, end = decode(buf, start)
                if end < len(buf):  # a number could go on into the next piece, and nothing here ends the file
                    at = end
                    return got
            except ValueError:
                pass
            if not more():
                raise ValueError("the card file ends in the middle")

    def next_mark():
        nonlocal at
        while True:
            start = space.match(buf, at).end()
            if start < len(buf):
                return buf[start], start
            if not more():
                raise ValueError("the card file ends in the middle")

    mark, at = next_mark()
    if mark != "{":
        raise ValueError("that isn't MTGJSON's card file")
    at += 1
    meta = {}
    while next_mark()[0] != "}":
        name = value()
        if name != "data":
            got = value()
            meta = got if name == "meta" else meta
            continue
        yield meta
        at = next_mark()[1] + 1
        while next_mark()[0] != "}":
            yield value(), value()
        return
    raise ValueError("the card file has no cards in it")


def write(source, dest, key):
    """Read an open, unpacked card file and write the slim one. Returns how many cards it has."""
    part, n = dest + ".part", 0
    rows = entries(source)
    try:
        with gzip.open(part, "wt", encoding="utf-8", compresslevel=6) as out:
            out.write('{"meta": ' + json.dumps(next(rows)) + ', "data": {')
            for name, faces in rows:
                faces = slim(faces, key)
                if faces:
                    card = json.dumps({name: faces}, ensure_ascii=False)[1:-1]
                    out.write(("," if n else "") + card)
                    n += 1
            out.write("}}")
        if n < FEWEST:
            raise ValueError(f"the card file has {n} cards for this format, so something's wrong with it")
        os.replace(part, dest)
    finally:
        if os.path.exists(part):
            os.remove(part)
    return n


def dated(path):
    """The day MTGJSON made the file this one came from, or None."""
    try:
        with gzip.open(path, "rt", encoding="utf-8") as fh:
            m = re.search(r'"date":\s*"(\d{4}-\d\d-\d\d)"', fh.read(300))
        return m[1] if m else None
    except (OSError, EOFError):
        return None


def wanted(path, fmt, today=None):
    """Why this file is worth fetching again, or ""."""
    today = today or dt.date.today()
    made = dated(path)
    if not made:
        return "there's none on file" if not os.path.exists(path) else "it doesn't say how old it is"
    if (today - dt.date.fromisoformat(made)).days > KEEP_DAYS:
        return f"it's from {made}"
    changed = era.resolve_era(fmt, today=dt.datetime.combine(today, dt.time()))["start_str"]
    return f"the format changed on {changed}" if made < changed else ""


def scripts(data_dir):
    """Forge's card scripts, which the simulator plays from, come from another format's folder when this one has none:
    every folder's copy is the same, and a phone hasn't got git to fetch them with."""
    mine = os.path.join(data_dir, forge.CACHE_NAME)
    if os.path.exists(mine):
        return False
    folders = [m.get("scrapes") or "" for m in workspace.formats().values()]
    others = [p for d in folders for p in glob.glob(os.path.join(d, forge.CACHE_NAME))]
    if others:
        shutil.copyfile(max(others, key=os.path.getmtime), mine)
    return bool(others)


def main():
    p = argparse.ArgumentParser(prog="mtg fetch-cards", description=__doc__.split("\n")[1])
    p.add_argument("--format", default=os.environ.get("MTG_FORMAT", "Standard"))
    p.add_argument("--refresh", action="store_true", help="fetch it whether it needs it or not")
    a = p.parse_args()
    prof, data_dir = formats.profile(a.format), resolve_data_dir(a.format)
    if not prof:
        sys.exit(f"No format called {a.format}. There are {', '.join(formats.known())}.")
    if scripts(data_dir):
        print("Forge's card scripts copied from another format's folder.")
    path = os.path.join(data_dir, cardpool.CACHE_NAME)
    why = "it was asked for" if a.refresh else wanted(path, a.format)
    if not why:
        print(f"The card file is from {dated(path)}, and nothing has changed since.")
        os.utime(path)  # cardpool fetches the whole one over a file a week old
        return 0
    name = f"{prof['key'].title()}Atomic" if prof["key"] in OWN else "AtomicCards"
    print(f"Fetching {name} from mtgjson.com, because {why}", flush=True)
    try:
        req = urllib.request.Request(URL.format(name), headers={"User-Agent": "mtg-data deck-sim"})
        with urllib.request.urlopen(req, timeout=60) as r, gzip.open(r, "rt", encoding="utf-8") as fh:
            n = write(fh, path, prof["legality"])
    except (OSError, EOFError, ValueError) as e:
        if os.path.exists(path):
            os.utime(path)
        print(f"  ! it didn't come: {e}." + (" The one on file stays." if os.path.exists(path) else ""))
        return 1
    print(f"{n:,} {a.format} cards, {os.path.getsize(path) / 1e6:.1f} MB")
    return 0


if __name__ == "__main__":
    sys.exit(main())
