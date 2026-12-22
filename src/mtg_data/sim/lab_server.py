"""
Matchup Lab: a small web app served on this computer and opened in the browser.

    python mtg.py matchup-lab          serves it on 127.0.0.1 and opens it (Matchup Lab.bat does the same)

Nothing leaves the machine except card images, which the page loads from Scryfall's image server; this
process asks Scryfall's API once per card name for where those images live and keeps the answer in
~/.mtg-data/scryfall_cards.json. Without a connection the page shows card names in place of art.

The games themselves are matchup_lab's: same engine, same seeds, chunks saved under ~/.mtg-data/lab. A run
goes on a background thread; the page polls /api/run for progress. A replay plays one of the run's games
again with a board state at every step (matchup_lab.replay).

Only 127.0.0.1 is served, and only the files under lab_ui/ and the JSON API below.
"""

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
from mtg_data.sim import matchup_lab as lab

UI = os.path.join(os.path.dirname(os.path.abspath(__file__)), "lab_ui")
HOME = os.path.join(os.path.expanduser("~"), ".mtg-data")
SETTINGS = os.path.join(HOME, "lab_settings.json")
CARD_CACHE = os.path.join(HOME, "scryfall_cards.json")
POOLS = os.path.join(HOME, "lab_pools")
TYPES = {".html": "text/html; charset=utf-8", ".js": "text/javascript; charset=utf-8",
         ".css": "text/css; charset=utf-8", ".svg": "image/svg+xml", ".png": "image/png"}  # fmt: skip
SCRYFALL = "https://api.scryfall.com/cards/collection"


BETTER = {"LW", "OW", "LO"}  # as is -> with the variant, for one seed
WORSE = {"WL", "WO", "OL"}

class Lab:
    """Everything the page works on: loaded formats, the run in progress and its results."""

    def __init__(s):
        s.lock = threading.Lock()
        s.formats = None
        s.loaded = {}  # (format, pool file) -> FormatData
        s.loading = {}  # (format, pool file) -> error text, or None while it loads
        s.run = None  # the run in progress or last finished: dict, see start()
        s.cards = _read_json(CARD_CACHE, {})
        s.card_lock = threading.Lock()
        s.seen = None  # when the page last asked anything: the server goes when no page has for a while

    # ------------------------------------------------------------------ formats and lists
    def format_list(s):
        if s.formats is None:
            s.formats = [name for name, _d in lab.available_formats()]
        return s.formats

    def format_data(s, fmt, pool=None):
        key = (fmt, pool)
        with s.lock:
            if key in s.loaded:
                return s.loaded[key]
        fd = lab.FormatData(fmt, top=30, pool_file=pool, log=lambda m: None)
        with s.lock:
            s.loaded[key] = fd
        return fd

    def check(s, fmt, pool, text):
        fd = s.format_data(fmt, pool)
        try:
            d = fd.deck(text)
        except lab.LabError as e:
            return dict(ok=False, error=str(e), problems=e.problems)
        cards = {}
        for n, k in d["main"].items():
            key = fd.index.resolve(n)
            f = fd.atomic[key][0] if key in fd.atomic else {}
            cards[key or n] = dict(count=k, types=f.get("types", []), mv=f.get("manaValue", 0))
        return dict(
            ok=True,
            commander=d["cmd"],
            size=d["size"],
            side=d["side"],
            ident=d["ident"],
            cards=cards,
        )

    # ------------------------------------------------------------------ runs
    def start(s, req):
        with s.lock:
            if s.run and s.run["status"] == "running":
                raise lab.LabError("a run is already going: stop it first")
        fd = s.format_data(req["format"], req.get("pool"))
        deck = fd.deck(req["deck"])
        variants = fd.variants(deck, [x for x in req.get("swaps", []) if x.strip()])
        opps = [o for o in req.get("opponents", []) if o in fd.pools] or list(fd.pools)[: int(req.get("top", 10))]
        policy = req.get("policy", "greedy")
        styles = {o: p for o, p in (req.get("styles") or {}).items() if o in opps and p != policy}
        turns = max(4, min(20, int(req.get("turns", 10))))
        games = max(1, min(100000, int(req.get("games", 1000))))
        workers = max(1, min(os.cpu_count() or 2, int(req.get("workers") or max(1, (os.cpu_count() or 2) - 1))))
        state = fd.state(deck, variants, opps, policy, turns, policies=styles)
        run = dict(status="running", done=0, total=len(variants) * len(opps) * games, resumed=None,
                   started=time.time(), finished=None, error=None, state=state, fd=fd, games=games,
                   deck_name=req.get("deck_name") or _deck_name(deck), out=None, report=None,
                   stop=threading.Event(), id=int(time.time() * 1000))  # fmt: skip

        def progress(done, total, v, o):
            if run["resumed"] is None:
                run["resumed"] = done
            run["done"], run["total"] = done, total

        def go():
            try:
                out = lab.run(state, games, workers=workers, on_progress=progress, stop=run["stop"])
                run["out"] = out
                run["report"], _j = lab.write_report(fd, state, run["deck_name"], games, out)
                run["status"] = "done" if out["complete"] else "stopped"
            except Exception as e:  # shown on the page rather than lost on a console nobody watches
                run["status"], run["error"] = "error", f"{type(e).__name__}: {e}"
                traceback.print_exc()
            finally:
                run["finished"] = time.time()

        with s.lock:
            s.run = run
        threading.Thread(target=go, daemon=True).start()
        return s.progress()

    def progress(s):
        r = s.run
        if r is None:
            return dict(status="idle")
        took = round((r["finished"] or time.time()) - r["started"], 1)
        out = dict(status=r["status"], done=r["done"], total=r["total"], resumed=r["resumed"] or 0,
                   elapsed=took, error=r["error"], id=r["id"])  # fmt: skip
        if r["status"] in ("done", "stopped") and r["out"] is not None:
            out["results"] = s.results()
        return out

    def stop(s):
        if s.run and s.run["status"] == "running":
            s.run["stop"].set()
        return s.progress()

    def results(s):
        r = s.run
        if not r or r["out"] is None:
            return None
        st, out = r["state"], r["out"]
        res, outc, shares = out["results"], out["outcomes"], st["shares"]
        base = res.get("as is", {})
        rows = []
        for o in st["pools"]:
            b = base.get(o)
            if not b:
                continue
            seq = outc["as is"].get(o, "")
            lists = st["pools"][o]["lists"]
            row = dict(opponent=o, commander=lists[0].get("commander") if lists else None,
                       share=shares[o], policy=st["policies"][o], games=b["games"], win=b[lab.WIN], loss=b[lab.LOSS],
                       open=round(100 - b[lab.WIN] - b[lab.LOSS], 1), margin=_margin(b[lab.WIN], b["games"]),
                       stats=_stats(b), variants={})  # fmt: skip
            for v in st["order"][1:]:
                other = outc.get(v, {}).get(o)
                pr = lab.paired(seq, other) if other else None
                if pr:
                    d, m, n = pr
                    changed = [i for i in range(n) if seq[i] != other[i]]
                    row["variants"][v] = dict(delta=d, margin=m, games=n, win=res[v][o][lab.WIN],
                                              loss=res[v][o][lab.LOSS], changed=len(changed),
                                              better=[i for i in changed if seq[i] + other[i] in BETTER][:200],
                                              worse=[i for i in changed if seq[i] + other[i] in WORSE][:200],
                                              after="".join(other[:5000]))  # fmt: skip
            row["seq"] = seq[:5000]
            rows.append(row)
        field = {}
        for v in st["order"]:
            if res.get(v):
                field[v] = dict(win=lab.field(res[v], shares, lab.WIN), loss=lab.field(res[v], shares, lab.LOSS))
        fdelta = {}
        for v in st["order"][1:]:
            parts = [(shares[r["opponent"]], r["variants"][v]) for r in rows if v in r["variants"]]
            tot = sum(w for w, _ in parts)
            if tot:
                d = sum(w * x["delta"] for w, x in parts) / tot
                m = (sum((w / tot) ** 2 * x["margin"] ** 2 for w, x in parts)) ** 0.5
                fdelta[v] = dict(delta=round(d, 2), margin=round(m, 2))
        return dict(
            deck=r["deck_name"], commander=st["cmd"], format=st["prof"]["name"], games=r["games"], turns=st["turns"],
            complete=out["complete"], played=out["games_played"], resumed=out["resumed"], report=r["report"],
            variants=st["order"], rows=rows, field=field, field_delta=fdelta, since=st["since"],
            elapsed=round((r["finished"] or time.time()) - r["started"], 1),
        )  # fmt: skip

    def replay(s, variant, opp, seed):
        r = s.run
        if not r or r["state"] is None:
            raise lab.LabError("run some games first: a replay plays one of them again")
        st = r["state"]
        if variant not in st["variants"] or opp not in st["pools"]:
            raise lab.LabError("that game isn't in the last run")
        out = lab.replay(st, variant, opp, int(seed))
        out.update(variant=variant, opponent=opp, seed=int(seed), turns=st["turns"], policy=st["policies"][opp],
                   our_commander=st["cmd"])  # fmt: skip
        return out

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
                for n in batch:
                    s.cards[n] = found.get(n) or found.get(n.split(" // ")[0]) or {}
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


def _images(c):
    faces = []
    for f in c.get("card_faces") or [c]:
        iu = f.get("image_uris") or c.get("image_uris") or {}
        faces.append(dict(name=f.get("name", c["name"]), art=iu.get("art_crop"), normal=iu.get("normal"),
                          small=iu.get("small"), type=f.get("type_line", c.get("type_line")),
                          cost=f.get("mana_cost", c.get("mana_cost"))))  # fmt: skip
    return dict(name=c["name"], faces=faces, colors=c.get("color_identity", []), uri=c.get("scryfall_uri"))


def _margin(pct, n):
    p = pct / 100
    return round(100 * 1.96 * (p * (1 - p) / max(1, n)) ** 0.5, 1)


def _stats(summary):
    keep = ("mulligan %", "land drop 4 by turn 4 %", "threat down by our T3 %", "our commander resolved by T5 %",
            "fundamental turn (first untap with a threat), mean", "untapped with a threat by our T5 %",
            "their commander countered %")  # fmt: skip
    names = {"fundamental turn (first untap with a threat), mean": "first turn untapping with a threat, average"}
    return {names.get(k, k): (round(summary[k], 1) if k.endswith("mean") else summary[k]) for k in keep if k in summary}


def _deck_name(deck):
    return deck["cmd"].split(" // ")[0].split(",")[0] if deck.get("cmd") else "deck"


def _read_json(path, default):
    try:
        with open(path, encoding="utf-8") as fh:
            return json.load(fh)
    except (OSError, ValueError):
        return default


def _write_json(path, obj):
    try:
        os.makedirs(os.path.dirname(path), exist_ok=True)
        tmp = path + ".part"
        with open(tmp, "w", encoding="utf-8") as fh:
            json.dump(obj, fh)
        os.replace(tmp, path)
    except OSError:
        pass


def _open_path(path):
    if sys.platform.startswith("win"):
        os.startfile(path)  # a report the lab wrote, or its folder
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
            for k, v in extra:
                self.send_header(k, v)
            self.end_headers()
            self.wfile.write(data)

        def _body(self):
            n = int(self.headers.get("Content-Length") or 0)
            return json.loads(self.rfile.read(n) or b"{}") if n else {}

        def do_GET(self):
            path = urllib.parse.urlparse(self.path).path
            app.seen = time.time()
            try:
                if path == "/api/info":
                    return self._send(200, dict(version=__version__, formats=app.format_list(),
                                                settings=_read_json(SETTINGS, {}), cores=os.cpu_count() or 2,
                                                policies=list(lab.POLICIES)))  # fmt: skip
                if path == "/api/run":
                    return self._send(200, app.progress())
                if path in ("/", "/index.html"):
                    path = "/index.html"
                f = os.path.normpath(os.path.join(UI, path.lstrip("/")))
                if not f.startswith(UI + os.sep) or not os.path.isfile(f):
                    return self._send(404, {"error": "not found"})
                with open(f, "rb") as fh:
                    return self._send(200, fh.read(), TYPES.get(os.path.splitext(f)[1], "application/octet-stream"))
            except Exception as e:
                traceback.print_exc()
                return self._send(500, {"error": f"{type(e).__name__}: {e}"})

        def do_POST(self):
            path = urllib.parse.urlparse(self.path).path
            app.seen = time.time()
            try:
                req = self._body()
                if path == "/api/format":
                    fd = app.format_data(req["format"], _pool_path(req.get("pool")))
                    pools = [dict(name=k, share=p["share"], lists=p["count"],
                                  commander=(p["lists"][0].get("commander") if p["lists"] else None))
                             for k, p in fd.pools.items()]  # fmt: skip
                    return self._send(200, dict(format=fd.prof["name"], pools=pools, since=fd.since,
                                                lists=fd.report.get("lists_read"), min_lists=fd.min_lists,
                                                commander=bool(fd.prof["commander"])))  # fmt: skip
                if path == "/api/pool":  # an opponent pool file the page read: kept so runs can name it
                    os.makedirs(POOLS, exist_ok=True)
                    name = os.path.basename(req["name"]) or "pool.json"
                    json.loads(req["text"])  # it has to be JSON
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
                    return self._send(200, app.replay(req["variant"], req["opponent"], req["seed"]))
                if path == "/api/cards":
                    return self._send(200, app.card_info(req.get("names", [])))
                if path == "/api/tokens":
                    return self._send(200, app.token_info(req.get("tokens", [])))
                if path == "/api/settings":
                    _write_json(SETTINGS, req)
                    return self._send(200, {"ok": True})
                if path == "/api/open":
                    r = app.run
                    if r and r.get("report"):
                        _open_path(r["report"] if req.get("what") != "folder" else os.path.dirname(r["report"]))
                        return self._send(200, {"ok": True})
                    return self._send(400, {"error": "no report yet"})
                return self._send(404, {"error": "not found"})
            except lab.LabError as e:
                return self._send(400, {"error": str(e), "problems": e.problems})
            except (KeyError, ValueError, TypeError) as e:
                return self._send(400, {"error": f"bad request: {e}"})
            except Exception as e:
                traceback.print_exc()
                return self._send(500, {"error": f"{type(e).__name__}: {e}"})

    return H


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


IDLE_EXIT = 180  # seconds with no page open (the page asks every few seconds) before the server stops


def _running_lab(port):
    """The URL of a Matchup Lab already serving on this port, else None."""
    try:
        with urllib.request.urlopen(f"http://127.0.0.1:{port}/api/info", timeout=1.5) as fh:
            if "MatchupLab" in (fh.headers.get("Server") or ""):
                return f"http://127.0.0.1:{port}/"
    except (OSError, ValueError):
        return None
    return None


def serve(port=None, open_browser=True, idle_exit=IDLE_EXIT):
    """Serve the page. A second launch finds the first and opens it instead of starting another server. With
    no page asking anything for idle_exit seconds (and no run going), the server stops: started from
    Matchup Lab.bat it has no console to close."""
    existing = _running_lab(port or 8765)
    if existing:
        print(f"Matchup Lab is already open: {existing}", flush=True)
        if open_browser:
            webbrowser.open(existing)
        return 0
    app = Lab()
    port = port if port is not None else _free_port()
    httpd = ThreadingHTTPServer(("127.0.0.1", port), handler_for(app))
    url = f"http://127.0.0.1:{httpd.server_address[1]}/"
    print(f"Matchup Lab: {url}  (it stops a few minutes after its last browser tab closes)", flush=True)
    if open_browser:
        threading.Timer(0.4, lambda: webbrowser.open(url)).start()

    def watch():
        start = time.time()
        while True:
            time.sleep(10)
            busy = app.run is not None and app.run["status"] == "running"
            last = app.seen or start
            if idle_exit and not busy and time.time() - last > idle_exit:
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
