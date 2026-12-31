"""What the app asks Python for. Every answer is JSON: {"ok": true, ...}, or {"ok": false, "said": "what went wrong"}.

The tool runs as it does on a PC: lab.zip (see android/pack.py) is unpacked into the app's own folder, and Matchup
Lab's server is started on 127.0.0.1 for the app's own browser. The rest is what this test app is here to find out:
which sites answer a phone.
"""

import contextlib
import functools
import hashlib
import io
import json
import os
import re
import shutil
import sys
import threading
import time
import traceback
import zipfile

UP = {}  # the server once it's going: port, lab, format
STARTING = threading.Lock()
ONE = threading.Lock()  # one site at a time, because what the tool prints while it reads one says why it failed
BY_HAND = ("archetype_overrides.json", "deck_rules.json", "left_out.json")  # what somebody has told a format's data
STAMP = "stamp.txt"


def answers(fn):
    @functools.wraps(fn)
    def told(*args):
        try:
            return json.dumps(dict(fn(*args), ok=True))
        except (Exception, SystemExit) as e:
            traceback.print_exc()
            said = str(e) if type(e) is RuntimeError else f"{type(e).__name__}: {e}"  # those are this file's own words
            return json.dumps(dict(ok=False, said=said[:300]))

    return told


def peak_mb():
    """The most memory this app has held so far, or None where the system doesn't say."""
    with contextlib.suppress(OSError), open("/proc/self/status") as fh:
        m = re.search(r"VmHWM:\s+(\d+) kB", fh.read())
        return int(m[1]) // 1024 if m else None
    return None


# ------------------------------------------------------------------------------------------------------- starting


def _same(path, packed):
    """Is this file as an earlier version of the app put it there?"""
    with contextlib.suppress(OSError), open(path, "rb") as fh:
        return hashlib.sha256(fh.read()).hexdigest() == packed
    return False


def unpack(archive, home, stamp):
    """The tool and the results it came with, new with every install. What you've made on the phone stays: your notes,
    runs and games have folders of their own, and what you've told the data (BY_HAND) isn't written over. Returns
    what's in pack.json."""
    lab = os.path.join(home, "lab")
    code, mark = os.path.join(lab, "code"), os.path.join(lab, STAMP)
    with zipfile.ZipFile(archive) as z:
        about = json.loads(z.read("pack.json"))
        roots = {fmt: os.path.join(lab, fmt) for fmt in about["formats"]}
        had = {}
        with contextlib.suppress(OSError, ValueError), open(mark) as fh:
            had = json.load(fh)
        had = had if isinstance(had, dict) else {}  # the first version wrote a bare number
        if had.get("stamp") != stamp:
            packed = had.get("by_hand") or {}
            mine = {f"{fmt}/{n}": os.path.join(root, "scrapes", n) for fmt, root in roots.items() for n in BY_HAND}
            keep = {n for n, path in mine.items() if os.path.exists(path) and not _same(path, packed.get(n))}
            shutil.rmtree(code, ignore_errors=True)
            for fmt, root in roots.items():
                os.makedirs(os.path.join(root, "insights"), exist_ok=True)
                os.makedirs(data := os.path.join(root, "scrapes"), exist_ok=True)
                for old in os.scandir(data):
                    if old.is_file() and f"{fmt}/{old.name}" not in keep:
                        os.remove(old.path)
            for name in z.namelist():
                if name.startswith("code/"):
                    z.extract(name, lab)
                elif name.startswith("data/"):
                    _data, fmt, rest = name.split("/", 2)
                    if rest in BY_HAND:
                        packed[f"{fmt}/{rest}"] = hashlib.sha256(z.read(name)).hexdigest()
                    if f"{fmt}/{rest}" in keep:
                        continue
                    to = os.path.join(roots[fmt], "scrapes", *rest.split("/"))
                    os.makedirs(os.path.dirname(to), exist_ok=True)
                    with z.open(name) as src, open(to, "wb") as out:
                        shutil.copyfileobj(src, out)
            with open(os.path.join(lab, "mtg_workspace.json"), "w") as fh:
                json.dump({"default_format": next(iter(roots)), "formats": {
                    fmt: {"root": r, "scrapes": os.path.join(r, "scrapes"), "insights": os.path.join(r, "insights")}
                    for fmt, r in roots.items()}}, fh)  # fmt: skip
            with open(mark, "w") as fh:
                json.dump({"stamp": stamp, "by_hand": packed}, fh)
    # A card file a week old gets replaced with the whole thing, which a phone can't open. So it's never a week old.
    for root in roots.values():
        with contextlib.suppress(OSError):
            os.utime(os.path.join(root, "scrapes", "mtgjson_AtomicCards.json.gz"))
    return dict(about, format=next(iter(roots)), lab=lab, code=code)


@answers
def start(archive, home, stamp):
    """Unpack, start the server, and read the first format's numbers once, which is what the Format page waits for.
    Every screen that needs the server asks, so whichever comes first starts it, and the rest are told where it is."""
    with STARTING:
        t0 = time.time()
        if not UP:
            threading.stack_size(16 * 1024 * 1024)  # Android gives a thread 1 MB, and a PC gives it 8
            about = unpack(archive, home, stamp)
            os.environ["HOME"] = os.path.join(home, "home")
            os.makedirs(os.environ["HOME"], exist_ok=True)
            os.chdir(about["lab"])
            sys.path.insert(0, os.path.join(about["code"], "src"))
            from mtg_data import __version__
            from mtg_data.sim import lab_server

            lab = lab_server.Lab()
            httpd = lab_server.Server(("127.0.0.1", 0), lab_server.handler_for(lab))
            threading.Thread(target=httpd.serve_forever, daemon=True).start()
            UP.update(about, port=httpd.server_address[1], lab=lab, version=__version__)
        t1 = time.time()
        view, _pool = UP["lab"].view(UP["format"])
        said = {k: UP[k] for k in ("port", "version", "format", "formats")}
        read = round(time.time() - t1, 1)
        return dict(said, decks=len(view["decks"]), unpacked=round(t1 - t0, 1), read=read, peak=peak_mb())


# ------------------------------------------------------------------------------------------------------- the sites


def _mtgo(fmt):
    from datetime import datetime, timedelta

    from mtg_data.ingest import fetch_mtgo_json as mtgo

    now, slug = datetime.now(), re.sub(r"[^a-z0-9]+", "-", fmt.lower())
    page = ""
    for day in (now, now.replace(day=1) - timedelta(days=1)):  # last month's too, for the first days of this one
        page = mtgo.listing(day.year, day.month, tries=2, today=now)
        found = sorted(set(re.findall(rf'href="(/decklist/{slug}-[^"]+)"', page)), reverse=True)
        if found:
            break
    else:
        raise RuntimeError("the list of events came back empty" if page else "it didn't give its list of events")
    for href in found[:3]:
        ev = mtgo.read_event("https://www.mtgo.com" + href, False)
        if ev:
            read = f"Read {ev['name']}, {ev['date']}: {len(ev['decks'])} lists"
            return f"{len(found)} {fmt} events listed. {read}"
    raise RuntimeError(f"{len(found)} events listed, and none of the first 3 would open")


def _mtgtop8(fmt):
    from mtg_data.ingest import build_mtgtop8_baseline as top8
    from mtg_data.ingest import fetch_mtgtop8_events as events

    _url, found = events.list_events(top8.FORMAT_CODES[fmt], None)
    if not found:
        raise RuntimeError("it didn't give its list of events")
    new = found[0]
    page = top8.fetch(f"{top8.BASE}/event?e={new['e_id']}&f={top8.FORMAT_CODES[fmt]}", waits=(2,))
    _players, decks = events.parse_event(page or "")
    if not decks:
        raise RuntimeError(f"{len(found)} events listed, and the newest wouldn't open")
    text = top8.fetch(f"{top8.BASE}/mtgo?d={decks[0]['d_id']}", waits=(2,)) or ""
    cards = sum(top8.parse_decklist(text)["mainboard"].values())
    read = f"Read {new['name']}, {new['date']}: {len(decks)} decks, with {cards} cards in the first"
    return f"{len(found)} events listed. {read}"


def _scryfall(_fmt):
    import urllib.request

    from mtg_data.ingest.build_card_pool import SCRYFALL_SETS, USER_AGENT

    req = urllib.request.Request(SCRYFALL_SETS, headers={"User-Agent": USER_AGENT, "Accept": "application/json"})
    with urllib.request.urlopen(req, timeout=30) as r:
        return f"{len(json.load(r)['data']):,} sets listed"


def _mtgjson(fmt):
    """The card file, a format at a time. The whole one is the file a phone can't open."""
    import gzip
    import urllib.request

    url = f"https://mtgjson.com/api/v5/{fmt.replace(' ', '')}Atomic.json.gz"
    req = urllib.request.Request(url, headers={"User-Agent": "mtg-data deck-sim"})
    with urllib.request.urlopen(req, timeout=60) as r:
        blob = r.read()
    with gzip.open(io.BytesIO(blob), "rt", encoding="utf-8") as fh:
        n = len(json.load(fh)["data"])
    return f"{n:,} {fmt} cards, a {len(blob) / 1e6:.0f} MB download"


SITES = {"mtgo.com": _mtgo, "mtgtop8.com": _mtgtop8, "scryfall.com": _scryfall, "mtgjson.com": _mtgjson}


@answers
def site(name):
    log = io.StringIO()
    try:
        with ONE:
            t0 = time.time()
            with contextlib.redirect_stdout(log):
                said = SITES[name](UP["format"])
    except Exception as e:
        first = next((x.strip() for x in log.getvalue().splitlines() if "rror" in x or "failed" in x), "")
        raise RuntimeError(f"{e}" + (f" ({first[:160]})" if first else "")) from e
    return dict(said=said, took=round(time.time() - t0, 1), peak=peak_mb())


@answers
def on_file(tid):
    """How many matches a PC's copy of this melee.gg event has in round 1, to hold the phone's reading against."""
    import csv
    import glob

    from mtg_data.core.paths import resolve_data_dir

    for path in glob.glob(os.path.join(resolve_data_dir(UP["format"]), f"melee_*_{tid}_pairings*.csv")):
        with open(path, encoding="utf-8", newline="") as fh:
            rows = list(csv.DictReader(fh))
        return dict(name=rows[0]["tournament_name"], matches=sum(r["round"] in ("1", "Round 1") for r in rows))
    return dict(name="", matches=None)
