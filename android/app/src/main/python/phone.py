"""What the app asks Python for. Every answer is JSON: {"ok": true, ...}, or {"ok": false, "said": "what went wrong"}.

The tool runs as it does on a PC: lab.zip (see android/pack.py) is unpacked into the app's own folder, and Matchup
Lab's server is started on 127.0.0.1 for the app's own browser. An update is refresh.py, in a second process of the
app's (UpdateService.kt), so the pages keep working beside it and Android can take its memory back when it ends.
"""

import contextlib
import functools
import hashlib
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
BY_HAND = ("archetype_overrides.json", "deck_rules.json", "left_out.json")  # what somebody has told a format's data
STAMP = "stamp.txt"
LOCK = "refresh.lock"  # held by the process an update runs in for as long as it's alive
SLOW = 60  # seconds an update has to get going before it's taken for one that never started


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


def _read_at(data):
    """When the results in a folder were last read from the sites, as pack.py says it for the ones in the app."""
    with contextlib.suppress(OSError, ValueError, AttributeError), open(os.path.join(data, "scrape_status.json")) as fh:
        return max((s.get("ran") or "" for s in json.load(fh).values()), default="")
    return ""


def _workspace(lab, roots):
    """The list of formats, with the app's own added to it. One you've added stays, and so does taking one off."""
    path, got = os.path.join(lab, "mtg_workspace.json"), {}
    with contextlib.suppress(OSError, ValueError), open(path) as fh:
        got = json.load(fh)
    known, gone = got.get("formats") or {}, got.get("removed") or {}
    for fmt, r in roots.items():
        if fmt not in gone:
            where = {"root": r, "scrapes": os.path.join(r, "scrapes"), "insights": os.path.join(r, "insights")}
            known[fmt] = {**(known.get(fmt) or {}), **where}
    with open(path, "w") as fh:
        json.dump({**got, "default_format": next(iter(known)), "formats": known}, fh)


def unpack(archive, home, stamp):
    """The tool, new with every install, and the results it came with where they're newer than the phone's own. What
    you've made on the phone stays: your notes, runs and games have folders of their own, and what you've told the data
    (BY_HAND) isn't written over. Returns what's in pack.json."""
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
            ahead = {fmt for fmt, r in roots.items() if _read_at(os.path.join(r, "scrapes")) > about["formats"][fmt]}
            mine = {f"{fmt}/{n}": os.path.join(root, "scrapes", n) for fmt, root in roots.items() for n in BY_HAND}
            keep = {n for n, path in mine.items() if os.path.exists(path) and not _same(path, packed.get(n))}
            shutil.rmtree(code, ignore_errors=True)
            for fmt, root in roots.items():
                os.makedirs(os.path.join(root, "insights"), exist_ok=True)
                os.makedirs(data := os.path.join(root, "scrapes"), exist_ok=True)
                if fmt in ahead:
                    continue
                for old in os.scandir(data):
                    if old.is_file() and f"{fmt}/{old.name}" not in keep:
                        os.remove(old.path)
            for name in z.namelist():
                if name.startswith("code/"):
                    z.extract(name, lab)
                elif name.startswith("data/"):
                    _data, fmt, rest = name.split("/", 2)
                    if fmt in ahead:
                        continue
                    if rest in BY_HAND:
                        packed[f"{fmt}/{rest}"] = hashlib.sha256(z.read(name)).hexdigest()
                    if f"{fmt}/{rest}" in keep:
                        continue
                    to = os.path.join(roots[fmt], "scrapes", *rest.split("/"))
                    os.makedirs(os.path.dirname(to), exist_ok=True)
                    with z.open(name) as src, open(to, "wb") as out:
                        shutil.copyfileobj(src, out)
            _workspace(lab, roots)
            with open(mark, "w") as fh:
                json.dump({"stamp": stamp, "by_hand": packed}, fh)
    return dict(about, lab=lab, code=code)


def _tool(lab, code, home):
    """Make this process one the tool runs in."""
    os.environ["HOME"] = os.path.join(home, "home")
    os.makedirs(os.environ["HOME"], exist_ok=True)
    os.chdir(lab)
    sys.path.insert(0, os.path.join(code, "src"))
    # A card file a week old would be replaced with the whole of MTGJSON's, which a phone can't open. An update has its
    # own way of fetching it (fetch_cards.py), so here it's never a week old.
    from mtg_data.core import workspace
    from mtg_data.ingest import fetch_cards

    for meta in workspace.formats().values():
        with contextlib.suppress(OSError):
            fetch_cards.scripts(meta["scrapes"])  # the app comes with one copy for all of them
        with contextlib.suppress(OSError):
            os.utime(os.path.join(meta["scrapes"], "mtgjson_AtomicCards.json.gz"))


@answers
def start(archive, home, stamp):
    """Unpack, start the server, and read the first format's numbers once, which is what the Format page waits for.
    Every screen that needs the server asks, so whichever comes first starts it, and the rest are told where it is."""
    with STARTING:
        t0 = time.time()
        if not UP:
            threading.stack_size(16 * 1024 * 1024)  # Android gives a thread 1 MB, and a PC gives it 8
            about = unpack(archive, home, stamp)
            _tool(about["lab"], about["code"], home)
            from mtg_data import __version__
            from mtg_data.sim import lab_data, lab_server

            lab_data.ELSEWHERE = functools.partial(_launch, home)
            lab = lab_server.Lab()
            httpd = lab_server.Server(("127.0.0.1", 0), lab_server.handler_for(lab))
            threading.Thread(target=httpd.serve_forever, daemon=True).start()
            UP.update(home=home, port=httpd.server_address[1], lab=lab, version=__version__)
        t1, decks, fmt = time.time(), 0, next(iter(UP["lab"].format_list()), None)
        if fmt:
            decks = len(UP["lab"].view(fmt)[0]["decks"])
        about = dict(port=UP["port"], version=UP["version"], format=fmt, formats=_through())
        return dict(about, decks=decks, unpacked=round(t1 - t0, 1), read=round(time.time() - t1, 1), peak=peak_mb())


def _through():
    """{format: hours since its results were last read}, for the first screen. None: never, or it's being filled."""
    return {f["name"]: f["hours"] for f in UP["lab"].desk.state()["formats"] if not f["paused"]}


# ----------------------------------------------------------------------------------------------------- an update


class Away:
    """An update in the app's other process. lab_data.Desk expects a program: poll() is None while it runs."""

    def __init__(self, path):
        self.path, self.asked, self.seen, self.code = path, time.time(), False, None

    def poll(self):
        if self.code is None:
            going = _held(self.path)
            self.seen = self.seen or going
            if not going and (self.seen or time.time() - self.asked > SLOW):
                self.code = 0 if self.seen else 1
        return self.code

    def wait(self):
        while self.poll() is None:
            time.sleep(0.5)
        return self.code


def _held(path):
    import fcntl  # not at the top: the tests of the rest of this file run on Windows too

    try:
        with open(path, "a") as fh:
            fcntl.flock(fh, fcntl.LOCK_EX | fcntl.LOCK_NB)
        return False
    except OSError:
        return True


def _launch(home, argv, env, log):
    """Ask the app to run an update. Only what refresh is told goes along: the other process has its own of the rest."""
    from java import jclass

    lock = os.path.join(home, LOCK)
    lab = os.path.join(home, "lab")
    ask = dict(argv=argv, env={k: v for k, v in env.items() if k.startswith("MTG_RUN_")}, log=log, home=home, lab=lab)
    app = jclass("com.chaquo.python.Python").getPlatform().getApplication()
    jclass("app.matchuplab.UpdateService").start(app, json.dumps(ask))
    return Away(lock)


@answers
def update(asked, glass):
    """What the other process does: refresh, as on a PC, with the app's window in place of Playwright's browser."""
    import fcntl

    ask = json.loads(asked)
    UP["held"] = held = open(os.path.join(ask["home"], LOCK), "a")  # noqa: SIM115
    fcntl.flock(held, fcntl.LOCK_EX)  # until the process ends, so the next one never finds this one on its way out
    with open(ask["log"], "w", encoding="utf-8", buffering=1) as log:
        _tool(ask["lab"], os.path.join(ask["lab"], "code"), ask["home"])
        os.environ.update(ask["env"])
        import window

        window.install(glass)
        from mtg_data.ingest import refresh

        code = []
        threading.stack_size(16 * 1024 * 1024)
        with contextlib.redirect_stdout(log), contextlib.redirect_stderr(log):
            work = threading.Thread(target=lambda: code.append(_ends(refresh.main, ask["argv"])))
            work.start()
            work.join()
        return dict(code=code[0], peak=peak_mb())


def _ends(main, argv):
    try:
        return main(argv)
    except SystemExit as e:
        return e.code
    except Exception:
        traceback.print_exc()
        return 1


@answers
def report(lines=60):
    """How the last update went, step by step, and the end of its log: what to send when something isn't working."""
    from mtg_data.ingest import run_state
    from mtg_data.sim import lab_data

    r = run_state.read()
    if not r:
        return dict(text="No update has been run.")
    out = [f"Update of {r['started']}, " + ("going now" if r["live"] else f"code {r.get('code')}")]
    for s in r["steps"]:
        took = f", {s['took']} s" if s.get("took") is not None else ""
        out.append(f"  {s['state']:<9}{s['format']}: {s['cmd']}{took}. {s.get('text') or ''}".rstrip(". "))
    said = [x.replace(UP["home"], "") for x in lab_data._tail(r.get("log"), lines)]
    return dict(text="\n".join([*out, "", *said]))
