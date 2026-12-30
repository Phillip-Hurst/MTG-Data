"""Put the tool, and a format's results to start with, where the Android build picks them up.

    python android/pack.py --format Standard --deck "my list.txt"
    python android/pack.py --data path/to/scrapes --format Standard --deck "my list.txt"

It writes android/app/src/main/assets/lab.zip, which git ignores. Your notes, your games and your home folder's settings
don't go in. The results do, with the names you've corrected, so think before you pass the finished app on.
"""

import argparse
import gzip
import io
import json
import os
import sys
import zipfile

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, os.path.join(ROOT, "src"))

from mtg_data.core.paths import resolve_data_dir  # noqa: E402
from mtg_data.sim import cardpool  # noqa: E402

OUT = os.path.join(HERE, "app", "src", "main", "assets", "lab.zip")
CODE = ("src/mtg_data", "config")
SKIP = {"__pycache__", "archive", "arena", "simulations", "untapped_logs"}
UNREAD = {"foreignData", "rulings", "purchaseUrls"}  # nothing in the tool reads these, and they're most of the file


def files(folder):
    for at, dirs, names in os.walk(folder):
        dirs[:] = sorted(d for d in dirs if d not in SKIP)
        yield from (os.path.join(at, n) for n in sorted(names) if not n.endswith((".pyc", ".bak", ".part")))


def cards(folder, fmt):
    """The card file, with only this format's cards, banned ones included, and only what the tool reads of them.

    The whole one takes 770 MB to open, and Android closes an app for less.
    """
    key = fmt.lower().replace(" ", "")
    key = {"duelcommander": "duel"}.get(key, key)
    kept = {}
    for name, faces in cardpool.load_atomic(folder).items():
        if any(key in (face.get("legalities") or {}) for face in faces):
            kept[name] = [{k: v for k, v in face.items() if k not in UNREAD} for face in faces]
    if len(kept) < 500:
        raise SystemExit(f"pack: the card file has {len(kept)} {fmt} cards, so something's wrong. Nothing written.")
    out = io.BytesIO()
    with gzip.GzipFile(fileobj=out, mode="wb", mtime=0) as fh:
        fh.write(json.dumps({"data": kept}, ensure_ascii=False).encode())
    return len(kept), out.getvalue()


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--format", default="Standard")
    ap.add_argument("--data", help="the format's results folder (default: the one this tool uses)")
    ap.add_argument("--deck", required=True, help="a list to time the simulator with")
    a = ap.parse_args(argv)
    folder = a.data or resolve_data_dir(a.format)
    if not any(n.endswith("_latest.json") for n in os.listdir(folder)):
        raise SystemExit(f"pack: no results in {folder}. Update the format first, or say where they are with --data.")
    n, small = cards(folder, a.format)
    count = 0
    os.makedirs(os.path.dirname(OUT), exist_ok=True)
    with zipfile.ZipFile(OUT, "w", zipfile.ZIP_DEFLATED) as z:
        for part in CODE:
            for path in files(os.path.join(ROOT, part)):
                z.write(path, "code/" + os.path.relpath(path, ROOT).replace(os.sep, "/"))
                count += 1
        for path in files(folder):
            name = os.path.relpath(path, folder).replace(os.sep, "/")
            if name == cardpool.CACHE_NAME:
                z.writestr("data/" + name, small)
            else:
                z.write(path, "data/" + name)
            count += 1
        with open(a.deck, encoding="utf-8") as fh:
            z.writestr("deck.txt", fh.read())
        z.writestr("pack.json", json.dumps({"format": a.format}))
    size = os.path.getsize(OUT) / 1e6
    print(f"pack: {count} files and {n:,} {a.format} cards, {size:.1f} MB: {os.path.relpath(OUT)}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
