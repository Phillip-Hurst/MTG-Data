"""
The data behind Matchup Lab's pages, as something you can look after from the page: which formats are tracked, how fresh each
source is, and the Update button, which runs `python mtg.py refresh` on this computer.

The page never says what to run, only which formats: a request can't name a command, a file or an address. refresh keeps its own
account of how it's going (ingest/run_state.py), so a run started from a terminal or by Task Scheduler shows here as well, and
one started here goes on when the page and this server are closed.
"""

import collections
import contextlib
import datetime as dt
import json
import os
import re
import subprocess
import threading
import time

from mtg_data.core import events as event_index
from mtg_data.core import progress, store, workspace
from mtg_data.core.paths import ROOT_DIR, resolve_data_dir, subprocess_env
from mtg_data.ingest import refresh, run_state

HOME = os.path.dirname(run_state.STOP)
SETTINGS = os.path.join(HOME, "data_settings.json")
LOGS = os.path.join(HOME, "logs")
STALE = 24  # hours before opening the page brings the data up to date by itself, for somebody who asked for that
WEEKS = 8  # how far back the strip of days goes
KEEP_LOGS = 20
SOURCES = ("mtgo.com", "melee.gg", "mtgtop8")
ELSEWHERE = None  # in the Android app, which can't start a program: how it runs refresh instead. Takes (argv, env, log)

# What each step is, for somebody who has never seen the command: (where it reads, what it does).
WORDS = {
    "check-dc-banlist": ("duelcommander.org", "The ban list"),
    "fetch-cards": ("mtgjson.com", "Every card's text"),
    "build-card-pool": ("Scryfall", "Legal cards"),
    "build-mtgtop8-baseline": ("mtgtop8", "What each deck is called"),
    "fetch-mtgtop8-events": ("mtgtop8", "Top finishes and their lists"),
    "fetch-named-lists": ("mtgtop8", "Lists its editors have named"),
    "fetch-mtgo": ("mtgo.com", "Challenges and leagues"),
    "fetch-mtgo-json": ("mtgo.com", "Challenges and leagues"),
    "fetch-melee": ("melee.gg", "Paper rounds"),
    "validate-events": ("", "Checking the events on file"),
    "build-refs-from-melee": ("melee.gg", "Learning the decks"),
    "classify-decks": ("", "Naming every list"),
    "build-baseline": ("", "This week's snapshot"),
    "update-archetypes": ("", "Writing the reports"),
}


class Busy(ValueError):
    """Something's being updated already. The message is for a person."""


def _read(path, default):
    try:
        with open(path, encoding="utf-8") as fh:
            return json.load(fh)
    except (OSError, ValueError):
        return default


def _age(stamp, now):
    """Hours since a time as refresh writes them, or None."""
    try:
        return (now - dt.datetime.fromisoformat(stamp)).total_seconds() / 3600
    except (TypeError, ValueError):
        return None


class Desk:
    """One per server."""

    def __init__(s):
        s.lock = threading.RLock()
        s.proc = None  # the refresh this server started, until it ends
        s.run_id = None
        s.next = []  # formats added while something else was going
        s.trouble = None  # why the last one didn't start
        s.browser = None  # can this PC read melee.gg? None until it's known: asking takes a second or two on Windows
        s.asked = False

    def _look_for_browser(s):
        s.browser = refresh.can_browse()

    # ------------------------------------------------------------------------------------------- what there is
    def state(s, now=None):
        """Everything the page shows about the data, except the strips, which take reading the lists for."""
        now = now or dt.datetime.now()
        if not s.asked:
            s.asked = True
            threading.Thread(target=s._look_for_browser, daemon=True).start()
        ws, got = workspace.load()
        run, known = s.run(now), workspace.formats()
        rows = [s._format(name, meta, now) for name, meta in known.items()]
        return dict(
            formats=rows,
            available=[dict(name=f, since=workspace.CARDS_FROM.get(f), to=workspace.CARDS_TO.get(f), back=f in (got.get("removed") or {})) for f in workspace.KNOWN_FORMATS if f not in known],
            run=run,
            next=list(s.next),
            trouble=s.trouble,
            auto=bool(_read(SETTINGS, {}).get("auto")),
            due=[r["name"] for r in rows if s._due(r)],
            browser=s.browser,
            folder=workspace.home(),
            setup=bool(ws),
        )

    @staticmethod
    def _due(row):
        return not row["paused"] and (row["hours"] is None or row["hours"] > STALE)

    def _format(s, name, meta, now):
        folder = meta.get("scrapes") or resolve_data_dir(name)
        status = event_index.load_status(folder)
        src = [dict(name=n, ran=st.get("ran"), ok=bool(st.get("ok")), detail=st.get("detail"), gap=st.get("gap"), last_ok=st.get("last_ok"))
               for n, st in sorted(status.items(), key=lambda kv: SOURCES.index(kv[0]) if kv[0] in SOURCES else 9)]  # fmt: skip
        ages = [a for a in (_age(x["ran"], now) for x in src) if a is not None]
        ran = max((x["ran"] for x in src if x["ran"]), default=None)
        return dict(name=name, paused=bool(meta.get("paused")), new=refresh.is_new(folder), sources=src, ran=ran, hours=round(min(ages), 2) if ages else None)

    # ------------------------------------------------------------------------------------------- the run
    def _file(s, now=None):
        return run_state.read(now=now)

    def run(s, now=None):
        """The run going now, or the last one, in the page's words. None before the first."""
        now = now or dt.datetime.now()
        r = s._file(now)
        ours = s.proc is not None and s.proc.poll() is None
        if ours and (r is None or r["id"] != s.run_id):  # it's started and hasn't written anything yet
            return dict(id=s.run_id, live=True, here=True, by="page", steps=[], left=None, started=now.isoformat(timespec="seconds"), elapsed=0, stopping=False)
        if r is None:
            return None
        took, steps = r.get("took") or {}, []
        told = _progress(r) if r["live"] and r["here"] else None
        for x in r["steps"]:
            if x["state"] == "unneeded":
                continue
            where, what = WORDS.get(x["cmd"], ("", x["cmd"]))
            if x["cmd"] == "fetch-mtgo-json" and any(y["format"] == x["format"] and y["cmd"] == "fetch-mtgo" for y in r["steps"]):
                what = "The last two weeks"  # a new format's quick look, before the rest of the era
            again = any(y["format"] == x["format"] and y["cmd"] == x["cmd"] for y in steps)
            steps.append(dict(format=x["format"], cmd=x["cmd"], where=where, what="What didn't load before" if again else what, state=x["state"], text=_why(x),
                              took=x.get("took"), started=x.get("started"), usual=_usual(took, x["format"], x["cmd"]), maybe=again and x["state"] == "waiting"))  # fmt: skip
            if told and x["state"] == "running":
                steps[-1].update(done=told[0], of=told[1], doing=told[2])
        live = r["live"]
        end = now if live else dt.datetime.fromisoformat(r.get("finished") or r["beat"])
        return dict(id=r["id"], live=live, here=r["here"], host=r.get("host"), by=r.get("by"), started=r["started"], finished=r.get("finished"), code=r.get("code"),
                    cut=not live and not r.get("finished"), stopping=bool(r.get("stopping")), elapsed=round((end - dt.datetime.fromisoformat(r["started"])).total_seconds()),
                    steps=steps, left=_left(steps, now) if live else None, lines=r.get("lines") or [], says=_last_line(r) if live and r["here"] else None,
                    log=bool(r["here"] and r.get("log") and os.path.isfile(r["log"])))  # fmt: skip

    def working_on(s, fmt):
        """The id of a run that's still changing this format's files, or None."""
        ours = s.proc is not None and s.proc.poll() is None
        r = s._file()
        if r is None or not r["live"] and not (ours and r["id"] == s.run_id):
            return None
        return r["id"] if any(x["format"].lower() == fmt.lower() and x["state"] in ("waiting", "running") for x in r["steps"]) else None

    @property
    def going(s):
        return s.proc is not None and s.proc.poll() is None or bool(s.next)

    def start(s, formats=None, by="page", only_due=False):
        """Run refresh on these formats, or on every one that isn't paused."""
        with s.lock:
            r = s.run()
            if r and r["live"]:
                raise Busy("An update is going already." if r["here"] else f"{r['host']} is updating the same files now. Wait for it to finish.")
            known = {n.lower(): n for n in workspace.formats()}
            if only_due:
                formats = [x["name"] for x in s.state()["formats"] if s._due(x)]
            elif not formats:
                formats = [n for n, m in workspace.formats().items() if not m.get("paused")]
            unknown = [f for f in formats if str(f).lower() not in known]
            if unknown:
                raise workspace.NotDone(f"{unknown[0]} isn't on the list.")
            if not formats:
                raise workspace.NotDone("There's nothing to update: every format is paused.")
            s._launch([known[f.lower()] for f in formats], by)

    def _launch(s, formats, by):
        os.makedirs(LOGS, exist_ok=True)
        for old in sorted(os.listdir(LOGS))[:-KEEP_LOGS]:
            with contextlib.suppress(OSError):
                os.remove(os.path.join(LOGS, old))
        stamp = dt.datetime.now().strftime("%Y-%m-%d_%H%M%S")
        s.run_id, log, s.trouble = f"page-{stamp}-{os.getpid()}", os.path.join(LOGS, f"refresh_{stamp}.log"), None
        env = subprocess_env(dict(os.environ, MTG_RUN_ID=s.run_id, MTG_RUN_BY=by, MTG_RUN_LOG=log, PYTHONUTF8="1"))
        asked = [x for f in formats for x in ("--format", f)]
        if ELSEWHERE:
            s.proc = ELSEWHERE(asked, env, log)
        else:
            s.proc = _program(asked, env, log)
        threading.Thread(target=s._wait, args=(s.proc, s.run_id, log), daemon=True).start()

    def _wait(s, proc, run_id, log):
        code = proc.wait()
        r = run_state.read()
        if r is None or r["id"] != run_id or not r.get("finished"):  # it died before it could say how it went
            said = _tail(log, 1)
            how = "Android closed the update before it was done" if ELSEWHERE else f"The update stopped by itself (exit code {code})"
            s.trouble = f"{how}. The last thing it said: {said[0] if said else 'nothing'}"
            if r and r["id"] == run_id:
                with contextlib.suppress(OSError):
                    store.write(run_state.path(), {**{k: v for k, v in r.items() if k not in ("here", "live")}, "finished": dt.datetime.now().isoformat(timespec="seconds"), "code": 1, "lines": [s.trouble]})
        with s.lock:
            waiting, s.next = s.next, []
            still = [f for f in waiting if f in workspace.formats()]
            if still:
                s._launch(still, "page")

    def stop(s):
        """Stop when the step it's on is done, and don't start on what was to come next."""
        r = s.run()
        if not r or not r["live"]:
            raise workspace.NotDone("Nothing's being updated.")
        if not r["here"]:
            raise workspace.NotDone(f"It's {r['host']}'s update, and it can only be stopped there.")
        with s.lock:
            s.next = []
        run_state.ask_to_stop(r["id"])

    # ------------------------------------------------------------------------------------------- the formats
    def change(s, req):
        """Add, pause, take up or take off one format. A new one starts filling at once, or as soon as the run that's going ends."""
        if req.get("add"):
            workspace.add(req["add"])
            name = next(f for f in workspace.KNOWN_FORMATS if f.lower() == req["add"].strip().lower())
            with s.lock:
                if s.proc is not None and s.proc.poll() is None:
                    s.next.append(name)
                    return
            with contextlib.suppress(Busy):  # another PC's at it: the format's on the list, and the next update fills it
                s.start([name])
            return
        for what in ("pause", "resume", "remove"):
            if req.get(what):
                if s.working_on(req[what]):
                    raise Busy(f"{req[what]} is being updated. Stop that first, or wait for it.")
                workspace.change(req[what], paused=what == "pause", remove=what == "remove")
                return
        raise workspace.NotDone("Nothing to change.")

    def set_auto(s, on):
        store.write(SETTINGS, {**_read(SETTINGS, {}), "auto": bool(on)})

    def log(s, lines=400):
        r = s._file()
        return _tail(r["log"], lines) if r and r["here"] and r.get("log") else []


def _program(asked, env, log):
    argv = [workspace.console_python(), "-u", "-m", "mtg_data", "refresh", *asked]
    own = dict(creationflags=subprocess.CREATE_NO_WINDOW) if os.name == "nt" else dict(start_new_session=True)
    with open(log, "w", encoding="utf-8") as out:
        return subprocess.Popen(argv, cwd=ROOT_DIR, env=env, stdin=subprocess.DEVNULL, stdout=out, stderr=subprocess.STDOUT, **own)


def _why(step):
    """What went wrong with a step, without the names of commands and their exit codes: those are in the log."""
    text = step.get("text") or ""
    if step.get("cmd") == "build-refs-from-melee" and step["state"] == "look" and text.startswith("exit code 2"):
        return "melee.gg stopped answering partway. The decklists it didn't give come with the next update."
    if text.startswith("exit code"):
        return "It stopped on an error. The log has it." if step["state"] == "failed" else "It didn't finish. The other steps don't need it." if step["state"] == "look" and ":" not in text else "It found something to read: see the log."
    for cmd, (_where, what) in WORDS.items():
        if text == f"{cmd} failed":
            return f"It needs {what[:1].lower()}{what[1:]}, which failed."
    return text


def _usual(took, fmt, cmd):
    """How long a step took last time: this format's, else the longest any other one's did."""
    mine = (took.get(fmt) or {}).get(cmd)
    return mine if mine is not None else max((t[cmd] for t in took.values() if cmd in t), default=None)


def _left(steps, now):
    """Seconds to go, from how long each step took last time. None while there's one nobody has timed."""
    left = 0
    for x in steps:
        if x["maybe"] or x["state"] not in ("waiting", "running"):
            continue
        if x["usual"] is None:
            return None
        spent = (now - dt.datetime.fromisoformat(x["started"])).total_seconds() if x["state"] == "running" else 0
        if x.get("done") and x.get("of"):  # it says how far it's got: that beats last time's clock
            left += max(spent * (x["of"] - x["done"]) / x["done"], 5)
        else:
            left += max(x["usual"] - spent, 5 if x["state"] == "running" else 0)
    return round(left)


def _tail(path, lines):
    """The last lines of a log, without reading a long one whole."""
    try:
        with open(path, "rb") as fh:
            fh.seek(0, os.SEEK_END)
            fh.seek(max(0, fh.tell() - 400 * lines - 4000))
            text = fh.read().decode("utf-8", "replace")
    except (OSError, TypeError):
        return []
    return [x.rstrip() for x in text.splitlines() if x.strip()][-lines:]


def _progress(r):
    """(done, total, what) from the newest progress line of the step that's going now (core/progress.py), or None."""
    for line in reversed(_tail(r.get("log"), 40)):
        if line.startswith("--- "):  # what's above this is the step before's
            return None
        got = progress.read(line)
        if got and got[1] > 0:
            return got
    return None


def _last_line(r):
    """The last thing the step that's going now said, without the paths and addresses."""
    for line in reversed(_tail(r.get("log"), 12)):
        if line.startswith("--- "):  # what's above this is the step before's
            return None
        if progress.read(line):  # the bar says that
            continue
        text = " ".join(line.strip(" -=!>\u2500").split())
        if text and not re.search(r"[A-Za-z]:\\|://|(^|\s)/\w+/", text):
            return text[:160]
    return None


def days(pool, view, today=None):
    """[[date, MTGO lists, paper lists, [paper events]]] for the last WEEKS weeks, every day of them: the strip under a format.
    Counts every list in the pool on the day it was played, so a day with nothing on file is a gap you can see."""
    today = today or dt.date.today()
    online, paper, names = collections.Counter(), collections.Counter(), collections.defaultdict(collections.Counter)
    for x in pool.lists:
        if x.site == "mtgo" or x.event.lower().startswith("mtgo"):
            online[x.date] += 1
        else:
            paper[x.date] += 1
            names[x.date][x.event] += 1
    span = [(today - dt.timedelta(days=i)).isoformat() for i in range(7 * WEEKS - 1, -1, -1)]
    t = view["totals"]
    return dict(days=[[d, online[d], paper[d], [n for n, _k in names[d].most_common(3)]] for d in span], since=view["window"]["since"], label=view["window"]["label"],
                why=view["window"].get("why"), lists=t["lists"], matches=t["matches"], decks=len(view["decks"]),
                newest=max(filter(None, (t["newest"], t["newest_list"])), default=None), newest_paper=max((d for d in paper), default=None))  # fmt: skip


def wait_until_quiet(desk, seconds=5):
    """For tests: let the thread behind a run finish its bookkeeping."""
    end = time.time() + seconds
    while desk.going and time.time() < end:
        time.sleep(0.02)
