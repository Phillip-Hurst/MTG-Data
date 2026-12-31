"""Put the tool, and the results of a format or more, where the Android build picks them up.

    python android/pack.py                                          every format you track
    python android/pack.py --format Standard --format "Duel Commander"
    python android/pack.py --format "Standard=path/to/scrapes"      results from somewhere else

It writes android/app/src/main/assets/lab.zip, which git ignores. Your notes, your games and your home folder's settings
don't go in. The results do, with the names you've corrected, so think before you pass the finished app on.
"""

import argparse
import gzip
import json
import os
import sys
import tempfile
import zipfile

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, os.path.join(ROOT, "src"))

from mtg_data.analyze import pool as pools  # noqa: E402
from mtg_data.core import events as event_index  # noqa: E402
from mtg_data.core import workspace  # noqa: E402
from mtg_data.core.paths import resolve_data_dir  # noqa: E402
from mtg_data.ingest import fetch_cards  # noqa: E402
from mtg_data.sim import cardpool, forge, formats  # noqa: E402

OUT = os.path.join(HERE, "app", "src", "main", "assets", "lab.zip")
CODE = ("src/mtg_data", "config")
SKIP = {"__pycache__", "archive", "arena", "simulations", "untapped_logs"}


def files(folder):
    for at, dirs, names in os.walk(folder):
        dirs[:] = sorted(d for d in dirs if d not in SKIP)
        yield from (os.path.join(at, n) for n in sorted(names) if not n.endswith((".pyc", ".bak", ".part")))


def cards(folder, fmt):
    """(how many, the card file with only this format's in it), as fetch-cards makes one on the phone."""
    whole = os.path.join(folder, cardpool.CACHE_NAME)
    if not os.path.exists(whole):
        cardpool.load_atomic(folder)
    with tempfile.TemporaryDirectory() as tmp, gzip.open(whole, "rt", encoding="utf-8") as fh:
        small = os.path.join(tmp, cardpool.CACHE_NAME)
        try:
            n = fetch_cards.write(fh, small, formats.profile(fmt)["legality"])
        except ValueError as e:
            raise SystemExit(f"pack: {fmt}: {e}. Nothing written.") from e
        with open(small, "rb") as made:
            return n, made.read()


def read_at(folder):
    """When the format's sources were last read. A phone that has read them since keeps its own results."""
    return max((s.get("ran") or "" for s in event_index.load_status(folder).values()), default="")


def newest(folder, fmt):
    """The day of the newest list on file, which the app's first screen says."""
    days = [x.date for x in pools.load(folder, fmt, "2000-01-01").lists if x.date]
    if not days:
        raise SystemExit(f"pack: no {fmt} results in {folder}. Update the format first, or say where they are.")
    return max(days)


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--format", action="append", help="a format, or Format=folder. Give it once for each")
    a = ap.parse_args(argv)
    asked = [f.partition("=")[::2] for f in a.format or workspace.formats()]
    if not asked:
        raise SystemExit("pack: no format to pack. Say which with --format.")
    where = {fmt: folder or resolve_data_dir(fmt) for fmt, folder in asked}
    ready = {fmt: (folder, newest(folder, fmt), *cards(folder, fmt)) for fmt, folder in where.items()}
    count, scripts = 0, 0
    os.makedirs(os.path.dirname(OUT), exist_ok=True)
    with zipfile.ZipFile(OUT, "w", zipfile.ZIP_DEFLATED) as z:
        for part in CODE:
            for path in files(os.path.join(ROOT, part)):
                z.write(path, "code/" + os.path.relpath(path, ROOT).replace(os.sep, "/"))
                count += 1
        for fmt, (folder, _day, _n, small) in ready.items():
            for path in files(folder):
                name = os.path.relpath(path, folder).replace(os.sep, "/")
                if name == forge.CACHE_NAME:  # every format's copy is the same, so the app shares one out (phone.py)
                    scripts += 1
                    if scripts > 1:
                        continue
                if name == cardpool.CACHE_NAME:
                    z.writestr(f"data/{fmt}/{name}", small)
                else:
                    z.write(path, f"data/{fmt}/{name}")
                count += 1
        z.writestr("pack.json", json.dumps({"formats": {fmt: read_at(folder) for fmt, (folder, *_) in ready.items()}}))
    for fmt, (_folder, day, n, _small) in ready.items():
        print(f"pack: {fmt}, {n:,} cards, results to {day}")
    print(f"pack: {count} files, {os.path.getsize(OUT) / 1e6:.1f} MB: {shown(OUT)}")
    return 0


def shown(path):
    """A path as short as it goes: from here, or whole when it's on a drive Windows can't reach from here."""
    try:
        return os.path.relpath(path)
    except ValueError:
        return path


if __name__ == "__main__":
    sys.exit(main())
