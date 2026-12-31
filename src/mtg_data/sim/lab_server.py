"""
Matchup Lab: a small web app served on this computer and opened in the browser.

    python mtg.py matchup-lab          serves it on 127.0.0.1 and opens it (Matchup Lab.bat does the same)

Nothing leaves the machine except card images, which the page loads from Scryfall's image server; this
process asks Scryfall's API once per card name for where those images live and keeps the answer in
~/.mtg-data/scryfall_cards.json. Without a connection the page shows card names in place of art.

The games themselves are matchup_lab's: same engine, same seeds, chunks saved under ~/.mtg-data/lab. A run
goes on a background thread; the page polls /api/run for progress. A replay plays one of the run's games
again with a board state at every step (matchup_lab.replay).

The data behind the pages is looked after from them too (lab_data.py): the formats tracked, how fresh each source is, and the
Update button, which runs refresh here. While it runs, a format's pages keep the numbers they had, and change once when that
format is done: a page made halfway through a scrape would mix this week's results with last week's names.

Only 127.0.0.1 is served, and only the files under lab_ui/ and the JSON API below. Being local isn't enough on its own:
any web page the user has open can send requests to their own machine. So a request has to name this server as its host
(which stops a hostile domain pointed at 127.0.0.1), and one that changes anything has to come from this server's own
pages and say it's JSON (which a foreign form can't).
"""

import contextlib
import glob
import json
import os
import socket
import subprocess
import sys
import threading
import time
import traceback
import urllib.error
import urllib.parse
import urllib.request
import webbrowser
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

from mtg_data import __version__
from mtg_data.analyze import card_use, format_view, prep, rotation
from mtg_data.analyze.pool import SOURCES
from mtg_data.classify import card_rules, deck_rule
from mtg_data.core import bin as bin_
from mtg_data.core import notes, workspace
from mtg_data.core.paths import PHONE, resolve_data_dir, resolve_output_dir
from mtg_data.core.stats import name_for
from mtg_data.ingest import fetch_card_names
from mtg_data.review import arena
from mtg_data.sim import cardpool, formats, lab_arena, lab_data, lab_notes, runs, strategy
from mtg_data.sim import matchup_lab as lab

UI = os.path.join(os.path.dirname(os.path.abspath(__file__)), "lab_ui")
HOME = os.path.join(os.path.expanduser("~"), ".mtg-data")
SETTINGS = os.path.join(HOME, "lab_settings.json")
CARD_CACHE = os.path.join(HOME, "scryfall_cards.json")
POOLS = os.path.join(HOME, "lab_pools")
TYPES = {".html": "text/html; charset=utf-8", ".js": "text/javascript; charset=utf-8",
         ".css": "text/css; charset=utf-8", ".svg": "image/svg+xml", ".png": "image/png", ".woff2": "font/woff2"}  # fmt: skip
SCRYFALL = "https://api.scryfall.com/cards/collection"
LOCAL = {"127.0.0.1", "localhost"}
# On a PC each one after the first is another program playing games. A phone can't start programs: its games are played by
# the app's own processes for them (SimService.kt and its helpers), and AndroidManifest.xml declares 3 of those.
CORES = min(3, os.cpu_count() or 1) if PHONE else os.cpu_count() or 2
MAX_BODY = 32 * 2**20  # an opponent pool file is the largest thing the page sends
CSP = ("default-src 'self'; img-src 'self' https://*.scryfall.io https://*.scryfall.com data:; style-src 'self' 'unsafe-inline'; "
       "base-uri 'none'; form-action 'none'; frame-ancestors 'none'")  # fmt: skip


class Lab:
    """Everything the page works on: loaded formats, the run in progress and its results."""

    def __init__(s):
        s.lock = threading.Lock()
        s.loaded = {}  # (format, pool file) -> (when its files last changed, FormatData)
        s.load_lock = threading.Lock()  # one load at a time: a first load downloads and takes minutes
        s.busy = 0  # requests being answered now: the server never stops under one
        s.run = None  # the run in progress or last finished: dict, see start()
        s.cards = _read_json(CARD_CACHE, {})
        s.card_lock = threading.Lock()
        s.views = {}  # (format, window, level), and the deck when it's too rare for everybody's page -> (when its files last changed, the page's numbers, the pool behind them)
        s.memo = {}  # format -> (when its files last changed, what pool.load keeps between windows)
        s.mine = {}  # format -> the deck and list somebody gave, where the home folder wouldn't take them
        s.card_names = {}  # format -> (when its files last changed, every card on file in it)
        s.view_lock = threading.Lock()
        s.turns = {}  # format -> (when its files last changed, the cards, what rotation takes, copies played now)
        s.desk = lab_data.Desk()
        s.arena = lab_arena.Job()  # your Arena games being fetched, or played by the simulator
        s.held = {}  # format -> when its files last changed, as it was when an update started on them
        s.seen = None  # when the page last asked anything: the server goes when no page has for a while
        s.away = None  # a phone's: matchup_lab.Away, the app's processes that play its games (phone.py sets it)

    # ------------------------------------------------------------------ formats and lists
    def format_list(s):
        """The formats with something on file, asked each time: one can be added while this is up. Commander is four players,
        which the simulator can't play, and every other page works for it."""
        four = [f for f, m in workspace.formats().items() if _players(f) > 2 and glob.glob(os.path.join(m.get("scrapes") or "", "mtgtop8_*_events.json"))]
        return [name for name, _d in lab.available_formats()] + four

    def stamp(s, fmt):
        """_stamp(), standing still while an update is changing this format's files."""
        if s.desk.working_on(fmt) is None:
            s.held.pop(fmt, None)
            return _stamp(fmt)
        return s.held.setdefault(fmt, (s.memo.get(fmt) or (None,))[0] or _stamp(fmt))

    def format_data(s, fmt, pool=None):
        """The format's cards and opponents, read again when a scrape has changed the files under them."""
        if _players(fmt) > 2:
            raise lab.LabError(f"{fmt} is played by four people at once, and the simulator plays two. The Format page has its decks, their lists and their finishes.")
        if PHONE and not os.path.exists(os.path.join(resolve_data_dir(fmt), cardpool.CACHE_NAME)):  # the loader would fetch all of MTGJSON's
            raise lab.LabError(f"The cards {fmt} is played with haven't come yet. They're the first thing an update reads, so update {fmt} and try again.")
        key = (fmt, pool)
        with s.load_lock:  # a paste during a load waits for that load instead of downloading again
            stamp, had = s.loaded.get(key, (None, None))
            if stamp is None or stamp != s.stamp(fmt):
                if PHONE:  # one format's cards at a time: Android closes an app that holds two
                    had = None
                    s.loaded.clear()
                    s.turns.clear()  # the Rotation tab's hold the cards too
                had = lab.FormatData(fmt, top=30, pool_file=pool, log=lambda m: None)
                s.loaded[key] = (s.stamp(fmt), had)  # read again: a first load saves card data in the folder
            return had

    def view(s, fmt, since="era", level="all"):
        """(the Format page's numbers, the pool behind them), worked out again only when the data has changed."""
        if not isinstance(fmt, str) or formats.profile(fmt) is None:
            raise lab.LabError(f"unknown format {fmt!r}")
        since = since or "era"
        if not isinstance(since, str) or not format_view.asked(since):
            raise lab.LabError(f"no stretch of time called {since!r}")
        key, stamp = (fmt, since, level if level in SOURCES else "all"), s.stamp(fmt)
        with s.view_lock:
            folder = resolve_data_dir(fmt)
            if s.views.get(key, (None,))[0] != stamp:
                if s.memo.get(fmt, (None,))[0] != stamp:
                    s.memo[fmt] = (stamp, {})
                    s.views = {k: v for k, v in s.views.items() if k[0] != fmt}  # made from files that have changed since
                pool = format_view.read(fmt, folder, since, level=key[2], memo=s.memo[fmt][1])
                s.views[key] = (stamp, format_view.build(fmt, folder, since, level=key[2], pool=pool), pool)
            _stamp_, view, pool = s.views[key]
            mine = s.mine.get(fmt) or prep.saved(fmt)  # the deck somebody's playing is on the page however rare it is
            deck = prep.find(pool, mine["deck"], mine["cards"], pool.cards)
            if deck and all(d["name"] != deck for d in view["decks"]):
                rare = (*key, deck)
                if rare not in s.views:
                    s.views[rare] = (stamp, format_view.build(fmt, folder, since, level=key[2], pool=pool, keep=(deck,)), pool)
                view = s.views[rare][1]
            return dict(view, stamp=str(stamp)), pool

    def prep(s, req):
        """The Prep tab: your deck and list, kept between visits, and what the results say about them."""
        fmt = req["format"]
        view, pool = s.view(fmt, req.get("since"), req.get("level"))
        change = {k: req[k] for k in ("deck", "list") if k in req}
        if any(v is not None and not isinstance(v, str) for v in change.values()):
            raise ValueError("a deck and a list are text")
        if len(change.get("list") or "") > prep.MOST:
            raise prep.TooLong("That's far longer than a decklist.")
        mine = {**(s.mine.get(fmt) or prep.saved(fmt)), **change}
        if "deck" in change:
            mine["cards"] = None
        got = prep.build(fmt, view, pool, mine["deck"], mine["list"], resolve_data_dir(fmt), resolve_output_dir(fmt), mine["cards"])
        listed = change.get("list") and "deck" not in change and got["commander"] and got["list"]["commanders"]
        if listed and got["deck"] and got["list"]["reads"]["deck"] != got["deck"]:  # its commander is the deck, not one picked before
            mine["deck"] = mine["cards"] = None
            got = prep.build(fmt, view, pool, None, mine["list"], resolve_data_dir(fmt), resolve_output_dir(fmt))
        got["stamp"] = view["stamp"]
        if change.get("list") and not got["list"]["main"] + got["list"]["side"]:
            raise lab.LabError("There's no card in that. Each line needs a number and a name, like 4 Opt.")
        if change:
            if not mine["deck"]:  # a list by itself says which deck it is, and it's that deck from here on
                change["deck"] = got["deck"]
            stock = got["copy"] and prep.read_list(got["copy"]["text"])["main"]
            with s.lock:
                try:
                    prep.keep(fmt, **change, cards=stock)
                    s.mine.pop(fmt, None)
                except OSError:
                    s.mine[fmt] = {**mine, **change, "cards": stock}
                    got["unkept"] = True
        return got

    def begin(s):
        with s.lock:
            s.busy += 1
            s.seen = time.time()

    def end(s):
        with s.lock:
            s.busy -= 1
            s.seen = time.time()

    def idle(s, start, limit):
        """True when nothing has been asked for `limit` seconds, no request is open and no run is going."""
        if s.busy or s.desk.going or s.arena.going() or (s.run is not None and s.run["status"] == "running"):
            return False
        return time.time() - (s.seen or start) > limit

    def check(s, fmt, pool, text):
        fd = s.format_data(fmt, pool)
        try:
            d = _deck(fd, text)
        except lab.LabError as e:
            return dict(ok=False, error=str(e), problems=e.problems)
        cards = {}
        for n, k in d["main"].items():
            key = fd.index.resolve(n)
            f = fd.atomic[key][0] if key in fd.atomic else {}
            cards[key or n] = dict(count=k, types=f.get("types", []), mv=f.get("manaValue", 0))
        full, ignored = fd.cover(d["ours"], d["cmd"])
        return dict(
            ok=True,
            full=full,
            ignored=ignored,
            plain=cardpool.plain(text),  # a .dek or .dck file, as a list a person can read and edit
            commander=d["cmd"],
            size=d["size"],
            side=d["side"],
            ident=d["ident"],
            cards=cards,
        )

    # ------------------------------------------------------------------ runs
    def start(s, req):
        fd = s.format_data(req["format"], req.get("pool"))
        deck = _deck(fd, req["deck"])
        variants = fd.variants(deck, [x for x in req.get("swaps", []) if x.strip()])
        opps = list(req.get("opponents") or []) or list(fd.pools)[: int(req.get("top", 10))]
        gone = [o for o in opps if o not in fd.pools]
        if gone:  # a scrape moved the format on while the page was open. Never play other decks than the ones asked for.
            raise lab.LabError(f"no longer among the opponents: {', '.join(map(str, gone[:3]))}. Reload the page to see who is.")
        policy = strategy.playstyle(req.get("policy") or strategy.DEFAULT)
        styles = {o: strategy.playstyle(p) for o, p in (req.get("styles") or {}).items() if o in opps}
        turns = max(4, min(20, int(req.get("turns", 15))))
        games = max(1, min(100000, int(req.get("games", 1000))))
        if s.away:  # a phone's page has no Cores box: every process the app has for games
            workers = CORES
        else:
            workers = 1 if PHONE else max(1, min(CORES, int(req.get("workers") or CORES - 1)))
        state = fd.state(
            deck, variants, opps, policy, turns, policies=styles, realistic=req.get("realistic", True) is not False
        )
        run = dict(status="running", done=0, total=len(variants) * len(opps) * games, resumed=None, workers=workers,
                   started=time.time(), finished=None, error=None, state=state, results=None, kept=None, unkept=None,
                   stop=threading.Event(), id=int(time.time() * 1000))  # fmt: skip
        setup = dict(req, games=games, turns=turns, opponents=opps, styles=styles, policy=policy, deck_name=req.get("deck_name") or _deck_name(deck))

        def progress(done, total, v, o):
            if run["resumed"] is None:
                run["resumed"] = done
            run["done"], run["total"] = done, total

        def go():
            try:
                out = lab.run(state, games, workers=workers, on_progress=progress, stop=run["stop"], away=s.away)
                took = round(time.time() - run["started"], 1)
                run["results"] = runs.results(fd, state, out, setup["deck_name"], games, took)
                if run["results"]["rows"]:  # stopped before a game was over, there's nothing to keep
                    try:
                        run["kept"] = runs.keep(fd, state, out, setup, took)
                    except (Exception, SystemExit) as e:  # a full disk, or a folder that won't be written to: the numbers still show
                        run["unkept"] = f"It couldn't be saved to Past runs: {e}"
                        traceback.print_exc()
                run["status"] = "done" if out["complete"] else "stopped"
            except Exception as e:  # shown on the page rather than lost on a console nobody watches
                run["status"], run["error"] = "error", f"{type(e).__name__}: {e}"
                traceback.print_exc()
            finally:
                run["finished"] = time.time()
                if s.away:
                    s.away.forget()

        with s.lock:  # checked and taken in one step: two clicks can't start two runs
            if s.run and s.run["status"] == "running":
                raise lab.LabError("a run is already going: stop it first")
            s.run = run
        if s.away:  # Android may close this process while the games go on in others: carry_on() picks the run up again
            s.away.remember(req)
        threading.Thread(target=go, daemon=True).start()
        return s.progress()

    def carry_on(s):
        """A phone's: the run that was going when Android closed the app, followed again, or collected once its games are
        all played. Same request, same chunks: nothing is played twice."""
        req = s.away.remembered() if s.away else None
        if not req:
            return
        try:
            s.start(req)
        except Exception:  # its format or its list has moved on since: Run starts it again from the page
            if not (s.run and s.run["status"] == "running"):  # and one somebody started meanwhile is theirs to keep
                s.away.forget()
            traceback.print_exc()

    def progress(s):
        r = s.run
        if r is None:
            return dict(status="idle")
        took = round((r["finished"] or time.time()) - r["started"], 1)
        out = dict(status=r["status"], done=r["done"], total=r["total"], resumed=r["resumed"] or 0,
                   elapsed=took, error=r["error"], id=r["id"], workers=r.get("workers", 1))  # fmt: skip
        if r["status"] in ("done", "stopped") and r["results"] is not None:
            out["results"] = dict(r["results"], run=r["kept"], unkept=r["unkept"], replays=True)
        return out

    def stop(s):
        if s.run and s.run["status"] == "running":
            s.run["stop"].set()
            if s.away:  # straight away: a run that was stopped never comes back with the app
                s.away.forget()
        return s.progress()

    def replay(s, req):
        """A game of the last run, or of a past one when the page names it."""
        variant, opp, seed, r = req["variant"], req["opponent"], int(req["seed"]), s.run
        if req.get("run") and not (r and r["kept"] == req["run"]):
            out = runs.replay(req["format"], req["run"], variant, opp, seed)
        else:
            if not r or r["state"] is None:
                raise lab.LabError("run some games first: a replay plays one of them again")
            st = r["state"]
            if variant not in st["variants"] or opp not in st["pools"]:
                raise lab.LabError("that game isn't in the last run")
            out = lab.replay(st, variant, opp, seed)
            out.update(turns=st["turns"], policy=st["policies"][opp], our_commander=st["cmd"])
        return dict(out, variant=variant, opponent=opp, seed=seed)

    # ------------------------------------------------------------------ card images
    def card_info(s, names):
        """{name: {art, normal, small, faces}} for each name, from the cache or Scryfall's collection API
        (75 names a request, a tenth of a second apart, as Scryfall asks). Unknown or offline: left out."""
        names = [n for n in dict.fromkeys(n for n in names if n and isinstance(n, str))][:600]
        with s.card_lock:
            todo = [n for n in names if n not in s.cards]
            for i in range(0, len(todo), 75):
                batch = todo[i : i + 75]
                ids = [{"name": n.split(" // ")[0]} for n in batch]
                try:
                    req = urllib.request.Request(
                        SCRYFALL, data=json.dumps({"identifiers": ids}).encode(),
                        headers={"Content-Type": "application/json", "Accept": "application/json",
                                 "User-Agent": f"mtg-data-matchup-lab/{__version__}"},
                    )  # fmt: skip
                    with urllib.request.urlopen(req, timeout=20) as fh:
                        data = json.load(fh)
                except (urllib.error.URLError, OSError, ValueError):
                    break  # offline: the page shows names, and we ask again next time
                found = {}
                for c in data.get("data", []):
                    info = _images(c)
                    found[c["name"]] = info
                    found[c["name"].split(" // ")[0]] = info
                    for f in c.get("card_faces") or []:
                        found.setdefault(f["name"], info)
                found = {k.lower(): v for k, v in found.items()}  # a note's cards are asked for in lower case
                for n in batch:
                    s.cards[n] = found.get(n.lower()) or found.get(n.lower().split(" // ")[0]) or {}
                time.sleep(0.1)
            if todo:
                _write_json(CARD_CACHE, s.cards)
        return {n: s.cards[n] for n in names if s.cards.get(n)}

    def token_info(s, tokens):
        """{key: images} for tokens [{name, p, t, colors}]: a real token printing from Scryfall with that name,
        power, toughness and colour, so the art never shows other numbers than the game's. key 'Bird|2|2|U'."""
        out = {}
        with s.card_lock:
            asked = 0
            for tk in tokens[:60]:
                name, p, t = str(tk.get("name") or ""), tk.get("p"), tk.get("t")
                cols = "".join(c for c in "WUBRG" if c in (tk.get("colors") or []))
                key = f"{name}|{p}|{t}|{cols}"
                if key in s.cards:
                    if s.cards[key]:
                        out[key] = s.cards[key]
                    continue
                if not name or name == "Creature" or asked >= 12:
                    continue
                q = f'!"{name}" t:token pow={p} tou={t} c={cols.lower() or "c"}'
                url = "https://api.scryfall.com/cards/search?" + urllib.parse.urlencode({"q": q, "order": "released"})
                try:
                    hdr = {"Accept": "application/json", "User-Agent": f"mtg-data-matchup-lab/{__version__}"}
                    req = urllib.request.Request(url, headers=hdr)
                    with urllib.request.urlopen(req, timeout=15) as fh:
                        data = json.load(fh)
                    hit = next((c for c in data.get("data", []) if (c.get("image_uris") or {}).get("normal")), None)
                except urllib.error.HTTPError as e:
                    hit = None if e.code == 404 else False  # 404: Scryfall has no such token
                except (urllib.error.URLError, OSError, ValueError):
                    hit = False  # offline: ask again next time
                asked += 1
                time.sleep(0.1)
                if hit is False:
                    continue
                s.cards[key] = _images(hit) if hit else {}
                if s.cards[key]:
                    out[key] = s.cards[key]
            if asked:
                _write_json(CARD_CACHE, s.cards)
        return out


def _players(fmt):
    return (formats.profile(fmt) or {}).get("players", 2)


def _stamp(fmt):
    """When anything this format's pages rest on last changed: its data folder, and the day, which moves the windows."""
    folder = resolve_data_dir(fmt)
    files = os.scandir(folder) if os.path.isdir(folder) else ()
    return max((f.stat().st_mtime for f in files if f.is_file()), default=0), time.strftime("%Y-%m-%d")


def _images(c):
    faces = []
    for f in c.get("card_faces") or [c]:
        iu = f.get("image_uris") or c.get("image_uris") or {}
        faces.append(dict(name=f.get("name", c["name"]), art=iu.get("art_crop"), normal=iu.get("normal"),
                          small=iu.get("small"), type=f.get("type_line", c.get("type_line")),
                          cost=f.get("mana_cost", c.get("mana_cost"))))  # fmt: skip
    return dict(name=c["name"], faces=faces, colors=c.get("color_identity", []), uri=c.get("scryfall_uri"))


def _deck(fd, text):
    """fd.deck(), once any card it doesn't know has been looked up: it can be a new printing's name for one it does."""
    got = cardpool.parse_decklist(text)
    fetch_card_names.look_up([n for part in ("main", "commander") for n in got[part] if fd.index.resolve(n) is None])
    return fd.deck(text)


def _deck_name(deck):
    return deck["cmd"].split(" // ")[0].split(",")[0] if deck.get("cmd") else "Your list"


def _read_json(path, default):
    try:
        with open(path, encoding="utf-8") as fh:
            return json.load(fh)
    except (OSError, ValueError):
        return default


def _settings():
    """The page's saved settings, with playstyles named before 4.0 brought up to date and unknown ones dropped."""
    st = _read_json(SETTINGS, {})

    def style(x):
        try:
            return strategy.playstyle(x)
        except ValueError:
            return None

    st["policy"] = style(st.get("policy")) or strategy.DEFAULT
    st["styles"] = {o: style(p) for o, p in (st.get("styles") or {}).items() if style(p)}
    return st


def _write_json(path, obj):
    try:
        os.makedirs(os.path.dirname(path), exist_ok=True)
        tmp = path + ".part"
        with open(tmp, "w", encoding="utf-8") as fh:
            json.dump(obj, fh)
        os.replace(tmp, path)
    except OSError:
        pass


def on_a_phone(page):
    """A page as the Android app shows it: phone.css and phone.js go on top, for a small screen and a thumb. phone.js comes
    right after ui.js, so the other scripts find the page the way it leaves it."""
    for old, new in (('<html lang="en">', '<html lang="en" class="phone">'),
                     ("</head>", '<link rel="stylesheet" href="phone.css">\n</head>'),
                     ('<script defer src="ui.js"></script>', '<script defer src="ui.js"></script>\n<script defer src="phone.js"></script>')):  # fmt: skip
        page = page.replace(old.encode(), new.encode(), 1)
    return page


def open_path(path):
    """A folder of the lab's own, in this computer's file manager."""
    if sys.platform.startswith("win"):
        os.startfile(path)
    elif sys.platform == "darwin":
        subprocess.Popen(["open", path])
    else:
        subprocess.Popen(["xdg-open", path])


# ---------------------------------------------------------------------------------------------- HTTP


def handler_for(app):
    class H(BaseHTTPRequestHandler):
        server_version = f"MatchupLab/{__version__}"

        def log_message(self, *a):  # quiet: the console is for errors
            pass

        def _send(self, code, body, ctype="application/json; charset=utf-8", extra=()):
            data = body if isinstance(body, bytes) else json.dumps(body, default=str).encode()
            self.send_response(code)
            self.send_header("Content-Type", ctype)
            self.send_header("Content-Length", str(len(data)))
            self.send_header("Cache-Control", "no-store" if ctype.startswith("application/json") else "no-cache")
            self.send_header("X-Content-Type-Options", "nosniff")
            self.send_header("Content-Security-Policy", CSP)
            self.send_header("Referrer-Policy", "no-referrer")
            for k, v in extra:
                self.send_header(k, v)
            with contextlib.suppress(ConnectionError):  # a tab closed before its answer came
                self.end_headers()
                self.wfile.write(data)

        def _body(self):
            n = int(self.headers.get("Content-Length") or 0)
            if n > MAX_BODY:
                raise ValueError("that's too much to read at once")
            req = json.loads(self.rfile.read(n) or b"{}") if n else {}
            if not isinstance(req, dict):
                raise ValueError("expected a JSON object")
            return req

        def _ours(self, changes):
            """Is this request from this server's own pages? See the module's note."""
            host = (self.headers.get("Host") or "").rsplit(":", 1)[0].strip("[]").lower()
            if host not in LOCAL:
                return False
            origin = self.headers.get("Origin")
            if origin and (urllib.parse.urlparse(origin).hostname or "") not in LOCAL:
                return False
            return not changes or (self.headers.get("Content-Type") or "").startswith("application/json")

        def do_GET(self):
            if not self._ours(changes=False):
                return self._send(403, {"error": "this server only answers its own pages"})
            app.begin()
            try:
                self._get()
            finally:
                app.end()

        def do_POST(self):
            if not self._ours(changes=True):
                return self._send(403, {"error": "this server only answers its own pages"})
            app.begin()
            try:
                self._post()
            finally:
                app.end()

        def _get(self):
            path = urllib.parse.urlparse(self.path).path
            try:
                if path == "/api/info":
                    return self._send(200, dict(version=__version__, formats=app.format_list(),
                                                settings=_settings(), cores=CORES,
                                                positions=strategy.POSITIONS, pacings=strategy.PACINGS,
                                                rotates=rotation.on_file()))  # fmt: skip
                if path == "/api/run":
                    return self._send(200, app.progress())
                if path == "/api/data":
                    return self._send(200, app.desk.state())
                if path == "/api/data/log":
                    return self._send(200, dict(lines=app.desk.log()))
                if path in ("/", "/index.html"):
                    path = "/index.html"
                f = os.path.normpath(os.path.join(UI, path.lstrip("/")))
                if not f.startswith(UI + os.sep) or not os.path.isfile(f):
                    return self._send(404, {"error": "not found"})
                with open(f, "rb") as fh:
                    got, kind = fh.read(), os.path.splitext(f)[1]
                if PHONE and kind == ".html":
                    got = on_a_phone(got)
                return self._send(200, got, TYPES.get(kind, "application/octet-stream"))
            except SystemExit as e:  # store.Unreadable, as below
                return self._send(500, {"error": str(e)})
            except Exception as e:
                traceback.print_exc()
                return self._send(500, {"error": f"{type(e).__name__}: {e}"})

        def _post(self):
            path = urllib.parse.urlparse(self.path).path
            try:
                req = self._body()
                name_for(req.get("format") if isinstance(req, dict) and isinstance(req.get("format"), str) else "")
                if path == "/api/format":
                    fd = app.format_data(req["format"], _pool_path(req.get("pool")))
                    pools = [dict(name=k, share=p["share"], lists=p["count"],
                                  commander=(p["lists"][0].get("commander") if p["lists"] else None),
                                  pilot=fd.pilot(k), fit=fd.fit(k), full=fd.played_in_full(k),
                                  face=fd.face(k))
                             for k, p in fd.pools.items()]  # fmt: skip
                    return self._send(200, dict(format=fd.prof["name"], pools=pools, since=fd.since, note=fd.pools_note,
                                                lists=fd.report.get("lists_read"), min_lists=fd.min_lists,
                                                shares_of=fd.report.get("shares_of"),
                                                commander=bool(fd.prof["commander"])))  # fmt: skip
                if path == "/api/format-view":
                    return self._send(200, app.view(req["format"], req.get("since"), req.get("level"))[0])
                if path == "/api/format-deck":
                    v, pool = app.view(req["format"], req.get("since"), req.get("level"))
                    return self._send(200, format_view.deck(req["format"], str(req["name"]), v, pool=pool))
                if path == "/api/prep":
                    return self._send(200, app.prep(req))
                if path == "/api/data/days":
                    v, pool = app.view(req["format"])
                    return self._send(200, lab_data.days(pool, v))
                if path == "/api/data/update":
                    app.desk.start(req.get("formats"), by="opened" if req.get("due") else "page", only_due=bool(req.get("due")))
                    return self._send(200, app.desk.state())
                if path == "/api/data/stop":
                    app.desk.stop()
                    return self._send(200, app.desk.state())
                if path == "/api/data/formats":
                    app.desk.change(req)
                    return self._send(200, app.desk.state())
                if path == "/api/data/auto":
                    app.desk.set_auto(req.get("on"))
                    return self._send(200, app.desk.state())
                if path == "/api/name-rule":
                    return self._send(200, dict(saved=_name_rule(app, req)))
                if path == "/api/format-cards":
                    _v, pool = app.view(req["format"], req.get("since"), req.get("level"))
                    return self._send(200, card_use.table(req["format"], pool))
                if path == "/api/pool":  # an opponent pool file the page read: kept so runs can name it
                    os.makedirs(POOLS, exist_ok=True)
                    name = os.path.basename(req["name"]) or "pool.json"
                    got = json.loads(req["text"])
                    if not isinstance(got, dict) or not all(isinstance(v, list) for v in got.values()):
                        raise ValueError("a pool file is {deck name: [lists]}: see the user guide")
                    dest = os.path.join(POOLS, name)
                    with open(dest, "w", encoding="utf-8") as fh:
                        fh.write(req["text"])
                    return self._send(200, dict(pool=name))
                if path == "/api/deck":
                    return self._send(200, app.check(req["format"], _pool_path(req.get("pool")), req["text"]))
                if path == "/api/run":
                    req["pool"] = _pool_path(req.get("pool"))
                    return self._send(200, app.start(req))
                if path == "/api/stop":
                    return self._send(200, app.stop())
                if path == "/api/replay":
                    return self._send(200, app.replay(req))
                if path == "/api/cards":
                    return self._send(200, app.card_info(req.get("names", [])))
                if path == "/api/tokens":
                    return self._send(200, app.token_info(req.get("tokens", [])))
                if path == "/api/settings":
                    _write_json(SETTINGS, req)
                    return self._send(200, {"ok": True})
                for part in ("notes", "runs", "event", "changes"):
                    if path.startswith(f"/api/{part}/"):
                        got = getattr(lab_notes, part)(app, path.rpartition("/")[2], req)
                        if got is not None:
                            return self._send(200, got)
                if path.startswith("/api/arena/"):
                    got = lab_arena.arena(app, path.rpartition("/")[2], req)
                    if got is not None:
                        return self._send(200, got)
                if path == "/api/rotation":
                    return self._send(200, _rotation(app, req))
                return self._send(404, {"error": "not found"})
            except lab.LabError as e:
                return self._send(400, {"error": str(e), "problems": e.problems})
            except notes.Changed as e:
                return self._send(409, {"error": str(e), "changed": True})
            except (prep.TooLong, workspace.NotDone, lab_data.Busy, notes.NotDone, runs.NotDone, bin_.NotThere, arena.NotDone, rotation.NoRotation) as e:
                return self._send(400, {"error": str(e)})
            except deck_rule.Unlike as e:
                return self._send(409, {"error": str(e), "sure": True})
            except card_rules.NotARule as e:
                return self._send(400, {"error": f"{str(e)[:1].upper()}{str(e)[1:]}."})
            except SystemExit as e:  # store.Unreadable: a data file that's there and won't open. It says which, and what to do
                return self._send(500, {"error": str(e)})
            except (KeyError, ValueError, TypeError) as e:
                return self._send(400, {"error": f"bad request: {e}"})
            except Exception as e:
                traceback.print_exc()
                return self._send(500, {"error": f"{type(e).__name__}: {e}"})

    return H


def _rotation(app, req):
    """What the next rotation takes from the format, from each deck, and from the list kept on the Prep tab."""
    fmt = req["format"]
    turn, stamp = rotation.upcoming(fmt), app.stamp(fmt)
    if app.turns.get(fmt, (None,))[0] != stamp:
        _view, pool = app.view(fmt)
        cards = rotation.Cards(app.format_data(fmt).atomic, turn, fmt)
        app.turns[fmt] = (stamp, cards, rotation.build(fmt, pool, cards), rotation.played(pool))
    _stamp_, cards, view, copies = app.turns[fmt]
    mine, own = app.mine.get(fmt) or prep.saved(fmt), None
    if mine["list"]:
        with contextlib.suppress(ValueError):  # a list that can't be read any more: Prep says so
            own = rotation.own(mine["list"], cards, copies)
    stays = {c["card"]: rotation.instead(c["card"], set("WUBRG"), cards, copies) for c in view["cards"] if c["seen"]}
    return dict(view, own=own, deck=mine["deck"], instead=stays, sets=rotation.set_names(turn))


def _name_rule(app, req):
    """An answer to one of the Format page's questions, or a name put right there: kept as a rule, and said back in words."""
    data = resolve_data_dir(req["format"])
    if req.get("undo"):
        return "Taken back: " + card_rules.describe(card_rules.undo(data))
    view, pool = app.view(req["format"], req.get("since"), req.get("level"))
    if req.get("question"):
        rule = deck_rule.answer(pool, view, req["question"], req.get("choice"), req.get("name"))
    elif req.get("apart"):
        rule = {"name": req["deck"], "not_same": [req["apart"]]}
    else:
        rule = deck_rule.called(pool, req["deck"], req.get("name"), sure=bool(req.get("sure")))
    return "Saved: " + deck_rule.keep(data, rule)


def _pool_path(name):
    if not name:
        return None
    p = os.path.join(POOLS, os.path.basename(name))
    if not os.path.isfile(p):
        raise lab.LabError(f"the pool file {name} isn't there any more: pick it again")
    return p


def _free_port(start=8765):
    for port in range(start, start + 40):
        with socket.socket() as sk:
            try:
                sk.bind(("127.0.0.1", port))
                return port
            except OSError:
                continue
    return 0


OPENS = "format.html"  # the page a launch opens: the Prep tab. Matchup Lab is a click away, at the top of it
IDLE_EXIT = 180  # seconds with no page open (the page asks every few seconds) before the server stops


def _running_lab(port):
    """The URL of a Matchup Lab of this version already serving on this port, else None. After an update the old one may
    still be up: it's left to stop by itself, and this one takes the next port."""
    try:
        with urllib.request.urlopen(f"http://127.0.0.1:{port}/api/info", timeout=1.5) as fh:
            if (fh.headers.get("Server") or "").split(" ")[0] == f"MatchupLab/{__version__}":
                return f"http://127.0.0.1:{port}/"
    except (OSError, ValueError):
        return None
    return None


class Server(ThreadingHTTPServer):
    # How many connections can wait to be picked up. A page asks for everything it needs at once, and Python's own number is 5:
    # past that, Windows refuses the rest, and the page comes up without some of its scripts.
    request_queue_size = 128

    def handle_error(self, request, client_address):
        """A tab closed before its answer came is nobody's error."""
        if not isinstance(sys.exc_info()[1], ConnectionError):
            super().handle_error(request, client_address)


def serve(port=None, open_browser=True, idle_exit=IDLE_EXIT):
    """Serve the page. A second launch finds the first and opens it instead of starting another server. With
    no page asking anything for idle_exit seconds (and no run going), the server stops: started from
    Matchup Lab.bat it has no console to close."""
    existing = _running_lab(port or 8765)
    if existing:
        print(f"Matchup Lab is already open: {existing}", flush=True)
        if open_browser:
            webbrowser.open(existing + OPENS)
        return 0
    app = Lab()
    port = port if port is not None else _free_port()
    httpd = Server(("127.0.0.1", port), handler_for(app))
    url = f"http://127.0.0.1:{httpd.server_address[1]}/"
    print(f"Matchup Lab: {url}  (it stops a few minutes after its last browser tab closes)", flush=True)
    if open_browser:
        threading.Timer(0.4, lambda: webbrowser.open(url + OPENS)).start()

    def watch():
        start = then = time.time()
        while True:
            time.sleep(10)
            now, before = time.time(), then
            then = now
            if now - before > 60 and app.seen:  # the computer was asleep, and its open page gets a chance to ask again
                app.seen = now
            if idle_exit and app.idle(start, idle_exit):
                httpd.shutdown()
                return

    threading.Thread(target=watch, daemon=True).start()
    try:
        httpd.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        if app.run and app.run["status"] == "running":
            app.run["stop"].set()
        httpd.server_close()
    return 0
