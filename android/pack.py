"""Put the tool, and the results of a format or more, where the Android build picks them up.

    python android/pack.py                                          every format you track
    python android/pack.py --format Standard --format "Duel Commander"
    python android/pack.py --format "Standard=path/to/scrapes"      results from somewhere else
    python android/pack.py --public                                 no results: an app for anybody

It writes android/app/src/main/assets/lab.zip, which git ignores. Your notes, your games and your home folder's settings
don't go in. The results do, with the names you've corrected, so think before you pass the finished app on.

--public is the one to pass on. It has the tool, as git has it, and the cards of every format, and nothing of yours:
whoever installs it picks their formats, and the phone gathers the results. Build it with ./gradlew assembleRelease
-Ppublic, which gives it a name of its own, so it goes beside your app and not over it. README.md has the rest of what a
release takes.

Either way the app says which commit it's from, on its first screen and in a report, and has a page with the licence of
everything in it.
"""

import argparse
import gzip
import html
import json
import os
import subprocess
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
# What's in the app, what it is, and the file with its licence. Each of these asks for its licence to go along.
LICENCES = (
    ("Matchup Lab", "The app, its pages and the tool behind them.", "LICENSE"),
    ("Forge's card scripts", "What each card does, for the simulator. From https://github.com/Card-Forge/forge, split "
     "into fields and put in one file. The originals are there, with Forge's own source.", "android/forge/COPYING"),
    ("Python 3.13", "The language the tool is written in.", "android/licences/Python"),
    ("Chaquopy", "It runs Python inside an Android app.", "android/licences/Chaquopy"),
    ("AndroidX, Kotlin, kotlinx.coroutines, JSpecify, Guava's ListenableFuture and OpenSSL", "The app's libraries, and "
     "the one that keeps its connections private.", "android/licences/Apache-2.0"),
    ("bzip2", "Part of Python.", "android/licences/bzip2"),
    ("libffi", "Part of Python.", "android/licences/libffi"),
    ("liblzma, from XZ Utils", "Part of Python.", "android/licences/liblzma"),
    ("The pages' font", "", "src/mtg_data/sim/lab_ui/fonts/LICENSE.md"),
)  # fmt: skip
LICENCES_AT = "code/src/mtg_data/sim/lab_ui/licences.html"  # beside guide.html, which links to it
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


def licences():
    """The page in the app with every licence on it."""
    out = []
    for name, what, path in LICENCES:
        with open(os.path.join(ROOT, path), encoding="utf-8") as fh:
            text = html.escape(fh.read().strip())
        about = f"<p>{html.escape(what)}</p>" if what else ""
        out.append(f"<details><summary>{html.escape(name)}</summary>{about}<pre>{text}</pre></details>")
    return f"""<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>Licences, Matchup Lab</title>
<link rel="stylesheet" href="app.css">
<link rel="stylesheet" href="data.css">
<link rel="stylesheet" href="format.css">
<style>
  .licences summary {{ padding: 13px 0; font-weight: 600; }}
  .licences details {{ border-top: 1px solid var(--line); }}
  .licences pre {{ white-space: pre-wrap; overflow-wrap: anywhere; font: 12px/1.5 monospace; }}
</style>
</head>
<body>
<header class="top"><nav class="pages" aria-label="Pages"><a href="format.html">Format</a>\
<a href="index.html">Simulate</a><a href="notes.html">Notes</a></nav><h1>Licences</h1></header>
<main class="guide licences">
<p>What's in the app, and the terms each part comes under. Tap one to read it.</p>
{"".join(out)}
<p>SQLite, which is part of Python, is in the public domain. The list of certificate authorities is Mozilla's, \
under the <a href="https://www.mozilla.org/MPL/2.0/">Mozilla Public License 2.0</a>.</p>
</main>
<div class="toast hidden" id="toast" role="alert"></div>
<script defer src="ui.js"></script>
</body>
</html>
"""


def commit():
    """The commit this is packed from, and whether anything has changed since. "" where there's no git."""

    def git(*ask):
        return subprocess.run(["git", "-C", ROOT, *ask], capture_output=True, check=True, text=True).stdout.strip()

    try:
        at = git("rev-parse", "--short=7", "HEAD")
        return at + (" and changes" if git("status", "--porcelain", "--untracked-files=no") else "")
    except (OSError, subprocess.CalledProcessError):
        return ""


def tracked():
    """The tool's files, as git knows them. One that git doesn't know could be somebody's own, so it stays here."""

    def git(*more):
        argv = ["git", "-C", ROOT, "ls-files", "-z", *more, "--", *CODE]
        done = subprocess.run(argv, capture_output=True, check=True)
        return [n for n in done.stdout.decode("utf-8").split("\0") if n]

    try:
        names, new = git(), git("--others", "--exclude-standard")
    except (OSError, subprocess.CalledProcessError) as e:
        raise SystemExit("pack: --public packs what git has, so it needs git and a checkout. Nothing written.") from e
    if new:
        print(f"pack: left out, because git doesn't have them: {', '.join(new)}")
    return [n for n in names if os.path.exists(os.path.join(ROOT, n)) and not SKIP & set(n.split("/"))]


def every_card(tmp, folders):
    """(the card file with every format's cards, Forge's scripts), from a folder that has them, or fetched."""
    made, best = os.path.join(tmp, cardpool.CACHE_NAME), {}
    for name in (cardpool.CACHE_NAME, forge.CACHE_NAME):
        have = [p for p in (os.path.join(d, name) for d in folders) if os.path.exists(p)]
        best[name] = max(have, key=os.path.getmtime, default=None)
    whole, scripts = best.values()
    if not whole:
        whole = os.path.join(tmp, "whole", cardpool.CACHE_NAME)
        os.makedirs(os.path.dirname(whole))
        cardpool.load_atomic(os.path.dirname(whole))
    if not scripts:
        scripts = os.path.join(tmp, forge.CACHE_NAME)
        forge.fetch_scripts(scripts)
    try:
        with gzip.open(whole, "rt", encoding="utf-8") as fh:
            fetch_cards.write(fh, made, None)
    except ValueError as e:
        raise SystemExit(f"pack: {whole}: {e}. Nothing written.") from e
    return made, scripts


def public(folders):
    """The app for anybody: see the top of this file."""
    names, at = tracked(), commit()
    with tempfile.TemporaryDirectory() as tmp:
        cards_file, scripts = every_card(tmp, folders)
        with gzip.open(cards_file, "rt", encoding="utf-8") as fh:
            known = [{k for f in faces for k in f.get("legalities") or {}} for faces in json.load(fh)["data"].values()]
        counts = {fmt: sum(formats.profile(fmt)["legality"] in k for k in known) for fmt in workspace.KNOWN_FORMATS}
        short = [fmt for fmt, n in counts.items() if n < fetch_cards.FEWEST]
        if short:  # a phone's file, or an earlier pack's, has one format's cards
            raise SystemExit(f"pack: that card file hasn't got the cards of {', '.join(short)}. Nothing written.")
        os.makedirs(os.path.dirname(OUT), exist_ok=True)
        with zipfile.ZipFile(OUT, "w", zipfile.ZIP_DEFLATED) as z:
            for n in names:
                z.write(os.path.join(ROOT, n), f"code/{n}")
            for path in (cards_file, scripts):
                z.write(path, f"{fetch_cards.CAME_WITH}/{os.path.basename(path)}")
            for path in files(os.path.join(HERE, "forge")):  # Forge's licence, and where the scripts are from
                z.write(path, f"{fetch_cards.CAME_WITH}/forge/{os.path.basename(path)}")
            z.writestr(LICENCES_AT, licences())
            z.writestr("pack.json", json.dumps({"formats": {}, "commit": at}))
        made = fetch_cards.dated(cards_file)
    for fmt, n in counts.items():
        print(f"pack: {fmt}, {n:,} cards")
    print(f"pack: cards from {made}, and no results. From {at}")
    print(f"pack: {len(names)} of the tool's files, {os.path.getsize(OUT) / 1e6:.1f} MB: {shown(OUT)}")
    return 0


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
    ap.add_argument("--public", action="store_true", help="an app for anybody: every format's cards, and no results")
    ap.add_argument("--cards", help="with --public, a folder with the card files, in place of your formats' ones")
    a = ap.parse_args(argv)
    if a.public:
        if a.format:
            raise SystemExit("pack: --public has no results in it, so there's no --format to give.")
        return public([a.cards] if a.cards else [m.get("scrapes") or "" for m in workspace.formats().values()])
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
        z.writestr(LICENCES_AT, licences())
        read = {fmt: read_at(folder) for fmt, (folder, *_) in ready.items()}
        z.writestr("pack.json", json.dumps({"formats": read, "commit": commit()}))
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
