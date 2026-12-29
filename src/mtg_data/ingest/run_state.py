"""
How the refresh that's going now is going, for whoever wants to watch.

refresh writes it, and Matchup Lab's page reads it, so the page shows a run it started, one a person typed, and the scheduled
one the same way. It's one small file, refresh_run.json, beside the formats' folders. In a folder synced between two PCs each
one sees the other's run, which is what keeps them from writing the same files at once.

A run says it's alive every BEAT seconds. One that has gone quiet is over: killed, or on a PC that was switched off.
"""

import datetime as dt
import os
import socket
import threading

from mtg_data.core import store, workspace

NAME = "refresh_run.json"
STOP = os.path.join(os.path.expanduser("~"), ".mtg-data", "refresh_stop")
BEAT = 30
QUIET, QUIET_ELSEWHERE = 150, 20 * 60  # seconds: on this PC, and on one whose file has to sync here first


def path():
    ws, _got = workspace.load()
    beside = workspace.home() if ws else ""
    return os.path.join(beside if os.path.isdir(beside) else os.path.dirname(STOP), NAME)


def _now():
    return dt.datetime.now()


def read(where=None, now=None):
    """The last run or the one going now, or None. live says which, and here whether it's this PC's."""
    try:
        got = store.read(where or path(), None)
    except store.Unreadable:  # it's being synced, or it's damaged. The next run writes a new one
        return None
    if not isinstance(got, dict) or not isinstance(got.get("steps"), list):
        return None
    got["here"] = got.get("host") == socket.gethostname()
    try:
        quiet = ((now or _now()) - dt.datetime.fromisoformat(got["beat"])).total_seconds()
    except (KeyError, TypeError, ValueError):
        quiet = QUIET_ELSEWHERE + 1
    got["live"] = not got.get("finished") and quiet < (QUIET if got["here"] else QUIET_ELSEWHERE)
    if got["live"] and got["here"] and _asked_to_stop(got.get("id")):  # said at once: the run itself only looks between steps
        got["stopping"] = True
    return got


def _asked_to_stop(run_id):
    try:
        with open(STOP, encoding="utf-8") as fh:
            return fh.read().strip() == run_id
    except OSError:
        return False


def ask_to_stop(run_id):
    """Ask this PC's run to stop when the step it's on is done. A step cut off halfway can leave half an event behind."""
    os.makedirs(os.path.dirname(STOP), exist_ok=True)
    with open(STOP, "w", encoding="utf-8") as fh:
        fh.write(str(run_id))


class Run:
    """Written to by refresh as it goes. Nothing here may ever stop a refresh: a file that can't be written isn't."""

    def __init__(s, steps, by="hand", run_id=None, log=None, where=None, beat=BEAT):
        """steps: [(format, command)] in order."""
        s.where, s.lock, s.done = where or path(), threading.RLock(), threading.Event()
        before = read(s.where) or {}
        now = _now().isoformat(timespec="seconds")
        s.data = dict(id=run_id or f"{now}-{os.getpid()}", host=socket.gethostname(), by=by, log=log, started=now, beat=now, finished=None,
                      code=None, stopping=False, took=before.get("took") or {},
                      steps=[dict(format=f, cmd=c, state="waiting", text="") for f, c in steps])  # fmt: skip
        s.write()
        if beat:
            threading.Thread(target=s._beat, args=(beat,), daemon=True).start()

    def _beat(s, every):
        while not s.done.wait(every):
            s.write()

    def write(s):
        with s.lock:
            s.data["beat"] = _now().isoformat(timespec="seconds")
            try:
                store.write(s.where, s.data)
            except OSError:
                pass

    def _step(s, fmt, cmd):
        """The one this is about: a format can run a command twice, and the first that isn't finished is meant."""
        return next((x for x in s.data["steps"] if x["format"] == fmt and x["cmd"] == cmd and x["state"] in ("waiting", "running")), None)

    def begin(s, fmt, cmd):
        with s.lock:
            x = s._step(fmt, cmd)
            if x:
                x.update(state="running", started=_now().isoformat(timespec="seconds"))
                s.write()

    def end(s, fmt, cmd, state, text=""):
        """state: ok, look, failed, skipped, or unneeded for a second go nothing called for."""
        with s.lock:
            x = s._step(fmt, cmd)
            if not x:
                return
            if x["state"] == "running":
                x["took"] = round((_now() - dt.datetime.fromisoformat(x["started"])).total_seconds())
                if state in ("ok", "look"):
                    s.data["took"].setdefault(fmt, {})[cmd] = max(x["took"], 1)
            x.update(state=state, text=text)
            s.write()

    def more(s, steps):
        """Steps nobody planned: a second go at what failed. [(format, command)]"""
        with s.lock:
            s.data["steps"] += [dict(format=f, cmd=c, state="waiting", text="") for f, c in steps]
            s.write()

    def stopping(s):
        """Has somebody asked this run to stop?"""
        if not s.data["stopping"] and _asked_to_stop(s.data["id"]):
            s.data["stopping"] = True
            s.write()
        return s.data["stopping"]

    def finish(s, code, lines=()):
        s.done.set()
        with s.lock:
            s.data.update(finished=_now().isoformat(timespec="seconds"), code=code, lines=list(lines))
            s.write()
        if s.data["stopping"]:
            try:
                os.remove(STOP)
            except OSError:
                pass


class Silent:
    """What one_format tells when nobody's watching."""

    def begin(s, fmt, cmd): ...

    def end(s, fmt, cmd, state, text=""): ...

    def more(s, steps): ...

    def stopping(s):
        return False
