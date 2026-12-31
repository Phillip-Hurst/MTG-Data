"""
refresh: bring every format in the workspace up to date, and say plainly what didn't come.

    python mtg.py refresh                       every format the workspace names
    python mtg.py refresh --format Standard     one of them
    python mtg.py refresh --dry-run             the steps, without running them

It's what the scheduled task runs too (scripts/run_scheduled.ps1), so a run by hand and a run at 5pm do the same things
in the same order. Until 4.1.0 the schedule covered Standard alone, and Duel Commander's data was as old as the last time
somebody ran its scrape.bat.

A format with nothing on file yet gets a first fill: the cards that are legal in it, mtgtop8's decks to name others by, and
two weeks of MTGO, which is enough to open its page on. The usual steps follow.

A paused format is skipped unless it's named. While one refresh is going, a second one says so and stops: two of them write
the same files. How far it has got is in refresh_run.json beside the data (ingest/run_state.py), and Matchup Lab shows it.

What it does when something doesn't come, so one bad night doesn't cost a day:

    no connection yet     a scheduled run waits up to half an hour for one: a PC woken for it can start before its network has
    a source is down      its own fallbacks first (fetch-mtgo and fetch-melee say theirs), then the later steps carry on with
                          what's on file. It counts as a failure once the source hasn't answered for STANDS days
    a scheduled run       goes back to whatever failed half an hour after the rest is done
    a step hangs          it's stopped after STEP_LIMIT
    a step breaks         the other steps and the other formats still run, and the note is still written

Exit codes: 0 everything came. 1 a step failed that the numbers rest on. 2 it ran, and something is missing or needs a look.
The result is also written to "[C] Data Refresh.md" in the first format's notes folder: every scheduled run from 26 November
to 21 December 2026 failed, and said so only in a log.
"""

import argparse
import datetime as dt
import functools
import glob
import importlib.util
import json
import os
import re
import subprocess
import sys
import time
import urllib.error
import urllib.request
from typing import NamedTuple

from mtg_data.core import commands, workspace
from mtg_data.core import events as event_index
from mtg_data.core.paths import (
    PHONE,
    ROOT_DIR,
    find_workspace,
    format_configured,
    mtgo_files,
    resolve_data_dir,
    resolve_output_dir,
    subprocess_env,
)
from mtg_data.ingest import run_state

NOTE = "[C] Data Refresh.md"
PROBES = ("https://www.mtgo.com", "https://mtgtop8.com", "https://melee.gg")  # any of them answering anything is a connection
STEP_LIMIT = 3 * 3600  # seconds. Above fetch-melee's own limit on its scraper, so that one goes first and tidies up
LATE_WAIT = 30 * 60  # seconds before a scheduled run's second go at what failed
STANDS = 3  # days a source can be down before the numbers resting on it are called failed and not just older
SOURCE = {"fetch-melee": "melee.gg", "fetch-mtgo": "mtgo.com", "fetch-mtgo-json": "mtgo.com", "fetch-mtgtop8-events": "mtgtop8",
          "fetch-named-lists": "mtgtop8 names", "fetch-cards": "", "build-card-pool": "", "build-mtgtop8-baseline": "", "check-dc-banlist": ""}  # fmt: skip


MELEE = ("fetch-melee", "build-refs-from-melee")  # the steps that open melee.gg's pages


class Step(NamedTuple):
    cmd: str
    args: tuple = ()
    needs: tuple = ()  # steps that have to have worked
    soft: bool = False  # a failure is worth saying and doesn't spoil the rest
    look: tuple = ()  # exit codes that mean "read this", not "broken"
    fine: tuple = (0,)  # exit codes that mean it worked
    gap: str = ""  # a source: do this only if it left something out this run


def can_browse():
    """melee.gg only answers a real browser window, which takes Playwright. Nothing else here does. The Android app has one."""
    return PHONE or browser_python() is not None


@functools.lru_cache(1)
def browser_python():
    """A Python on this computer that has Playwright: this one, or another the Windows launcher knows of. None if none has.

    A PC can have two of them. On 2026-12-26 "python" was one without it, the launcher's was one with it, and every
    refresh typed by hand said melee.gg couldn't be read here."""
    if importlib.util.find_spec("playwright"):
        return sys.executable
    if os.name != "nt":
        return None
    try:
        known = subprocess.run(["py", "-0p"], capture_output=True, text=True, timeout=20).stdout
    except (OSError, subprocess.SubprocessError):
        return None
    for exe in dict.fromkeys(re.findall(r"[A-Za-z]:\\.*?python\.exe", known, re.I)):
        try:
            if subprocess.run([exe, "-c", "import playwright"], capture_output=True, timeout=30).returncode == 0:
                return exe
        except (OSError, subprocess.SubprocessError):
            continue
    return None


def steps(fmt, notes_dir, today=None):
    """What one format needs, in order."""
    out = _steps(fmt, notes_dir, today)
    if PHONE:  # the app has to stay on screen for melee.gg's window, so that comes while whoever pressed Update is still there
        # With melee.gg's steps gone from between them, the second go at mtgo.com would come straight after the first, which has
        # been back to every page six times itself. On 2026-12-31 the two took 35 of an update's 43 minutes.
        out = sorted((s for s in out if not s or not s.gap), key=lambda s: not s or s.cmd not in MELEE)
    return [Step("fetch-cards", soft=True), *out]


def _steps(fmt, notes_dir, today):
    from mtg_data.analyze.pool import is_commander

    if is_commander(fmt):
        # Paper results come from mtgtop8 here. melee.gg has next to none, and its search wants a browser window.
        # Commander itself is four players: nothing on mtgo.com, and mtgtop8 has its tournaments, as cEDH.
        duel = fmt.lower() == "duel commander"
        return [
            Step("check-dc-banlist", ("--audit",), soft=True, look=(2,)) if duel else None,
            Step("build-card-pool", soft=True),
            Step("fetch-mtgtop8-events", soft=duel),
            Step("build-mtgtop8-baseline", ("--max-archetypes", "60", "--decks-per-archetype", "3"), soft=True),
            Step("fetch-mtgo-json") if duel else None,
        ]
    label = f"Auto {today or dt.date.today().isoformat()}"
    return [
        Step("fetch-mtgtop8-events", soft=True),
        Step("fetch-named-lists", soft=True),
        Step("fetch-mtgo"),
        # Without a browser, the events on file still have to be judged: a new set or a ban changes which ones count.
        Step("fetch-melee") if can_browse() else Step("validate-events", fine=(0, 2)),
        # After melee.gg, whose fetch rebuilds the pool these read. Without a browser it's still worth doing: it reads the lists
        # on file, and skipping it left the PC without one calling the Izzet Mission deck Izzet Control.
        Step("build-refs-from-melee", ("--max-per-arch", "10"), needs=("fetch-melee",) if can_browse() else (), soft=True, look=(2,)),
        # mtgo.com's pages come and go by the minute. On 2026-12-26 two of the five that wouldn't load at 22:50 did by 23:10.
        Step("fetch-mtgo", soft=True, gap="mtgo.com"),
        Step("classify-decks", needs=("fetch-mtgo",)),
        Step("build-baseline", ("--label", label, "--md-dir", os.path.join(notes_dir, "Snapshots")), soft=True),
        Step("update-archetypes"),
    ]


def is_new(data_dir):
    """Has this format yet to be filled? It has no published list on file, or nothing to name one by: a first fill that was
    stopped halfway is done again."""
    lists = glob.glob(os.path.join(data_dir, "mtgo_*latest.json")) or glob.glob(os.path.join(data_dir, "mtgtop8_*_events.json"))
    return not lists or not os.path.exists(os.path.join(data_dir, "archetype_refs.json"))


def todo(fmt, notes_dir, first=False, today=None):
    """steps(), and before them what a format with nothing on file needs. The legal cards go first: every scraped event is
    checked against them. After fetch-mtgo-json there's enough for the format's page to open on."""
    usual = [s for s in steps(fmt, notes_dir, today) if s]
    if not first:
        return usual
    usual = [s._replace(args=()) if s.cmd == "check-dc-banlist" else s for s in usual]  # there are no decks to check yet
    have = {s.cmd for s in usual}
    fortnight = ((today and dt.date.fromisoformat(today)) or dt.date.today()) - dt.timedelta(days=14)
    fill = [Step("build-card-pool"), Step("build-mtgtop8-baseline", soft=True), Step("fetch-mtgo-json", ("--since", fortnight.isoformat()), soft=True)]
    cards, early = [[s for s in usual if s.cmd == cmd] for cmd in ("fetch-cards", "fetch-mtgtop8-events")]
    fill = [s for s in fill if s.cmd not in have]
    early += [s for s in usual if PHONE and s.cmd in MELEE]
    rest = [s for s in usual if s not in cards + early]
    return cards + fill[:2] + early + fill[2:] + rest if "fetch-mtgo" in have else usual


NO_FORMAT_FLAG = {"classify-decks", "build-refs-from-melee", "build-baseline", "update-archetypes"}  # they read MTG_FORMAT


def folders(fmt):
    """(data, notes) for a format. MTG_DATA_DIR speaks only for the format MTG_FORMAT names: a scheduled run sets both for
    its own format, and the others go where the workspace says."""
    mine = (os.environ.get("MTG_FORMAT") or "").strip().lower() == fmt.lower()
    kept = {} if mine else {k: os.environ.pop(k) for k in ("MTG_DATA_DIR", "MTG_OUTPUT_DIR") if k in os.environ}
    try:
        return resolve_data_dir(fmt, ROOT_DIR), resolve_output_dir(fmt, ROOT_DIR)
    finally:
        os.environ.update(kept)


def tracked():
    """The formats the workspace names and nobody has paused, or the one the environment does."""
    try:
        with open(find_workspace() or "", encoding="utf-8") as fh:
            every = json.load(fh).get("formats", {})
        if every:
            return [n for n, m in every.items() if not m.get("paused")]
    except (OSError, ValueError, AttributeError):
        pass
    return [(os.environ.get("MTG_FORMAT") or "Standard").strip()]


def run(argv, env):
    exe = browser_python() if argv[0] in ("fetch-melee", "fetch-mtgo") and not PHONE else None  # mtgo.com's a browser only when it's stuck
    try:
        return commands.run(argv, env, STEP_LIMIT, exe or workspace.console_python())
    except subprocess.TimeoutExpired:
        print(f"{argv[0]} was still going after {STEP_LIMIT // 3600} hours, so it was stopped.", flush=True)
        return 124


def online(tries=1, wait=60, watch=None, pause=time.sleep):
    """Does anything answer? An error page is an answer: this is about the connection, not the sites."""
    for i in range(tries):
        for url in PROBES:
            try:
                urllib.request.urlopen(urllib.request.Request(url, method="HEAD", headers={"User-Agent": "Mozilla/5.0"}), timeout=10).close()
                return True
            except urllib.error.HTTPError:
                return True
            except (OSError, ValueError):
                continue
        if i < tries - 1 and not (watch and watch.stopping()):
            print(f"No connection yet: asking again in {wait} s ({i + 1} of {tries})", flush=True)
            pause(wait)
    return False


def _carries_on(cmd, fmt, data, env, runner, began):
    """A fetch failed. Can the steps after it work from what's on file? For melee.gg that takes events judged since the step
    began: a new set or a ban changes which ones count, and fetch-melee does that itself unless it broke."""
    if cmd == "fetch-mtgo":
        return any(map(os.path.exists, mtgo_files(data, fmt)[:2]))
    if cmd == "fetch-mtgtop8-events":
        return bool(glob.glob(os.path.join(data, "mtgtop8_*_events.json")))
    if cmd != "fetch-melee" or not glob.glob(os.path.join(data, f"melee_{fmt.lower()}_*_pairings*.csv")):
        return False
    report = os.path.join(data, f"event_quarantine_{fmt.lower()}.json")
    if os.path.exists(report) and os.path.getmtime(report) >= began:
        return True
    print(f"--- {fmt}: validate-events, for the events on file ---", flush=True)
    try:
        return runner(["validate-events", "--format", fmt], env) in (0, 2)
    except OSError:
        return False


def _last_good(data, cmd, now=None):
    """The day this step's source last answered, if that's recent enough for the numbers to stand on, or None."""
    good = (event_index.load_status(data).get(SOURCE.get(cmd) or "") or {}).get("last_ok") or ""
    try:
        return good[:10] if (now or dt.datetime.now()) - dt.datetime.fromisoformat(good) < dt.timedelta(days=STANDS) else None
    except ValueError:
        return None


def one_format(fmt, dry_run=False, runner=run, first=False, watch=None, *, again=None):
    """[(step, state, text)] with state ok, look, ask, failed or skipped. first: fill it from nothing. watch: a run_state.Run
    to tell how it's going. again: the fetches to have a second go at. The others came the first time, and aren't repeated."""
    data, notes = folders(fmt)
    watch = watch or run_state.Silent()
    env = subprocess_env(dict(os.environ, MTG_DATA_DIR=data, MTG_OUTPUT_DIR=notes, MTG_FORMAT=fmt, PYTHONUTF8="1"))
    out, worked, on_file = [], set(), set()
    for s in todo(fmt, notes, first):
        argv = [s.cmd, *([] if s.cmd in NO_FORMAT_FLAG else ["--format", fmt]), *s.args]
        if dry_run:
            print(f"  {fmt}: {' '.join(argv)}" + (f"   (again, if {s.gap} left something out)" if s.gap else ""))
            continue
        if watch.stopping():
            out.append((s.cmd, "skipped", "stopped before it"))
            watch.end(fmt, s.cmd, "skipped", "stopped before it")
            continue
        if again is not None and s.cmd in SOURCE and s.cmd not in again:
            worked.add(s.cmd)
            continue
        source = event_index.load_status(data).get(s.gap) or {}
        if s.gap and source.get("ok") and not source.get("gap"):
            watch.end(fmt, s.cmd, "unneeded")
            continue
        if s.cmd == "validate-events" and not glob.glob(os.path.join(data, f"melee_{fmt.lower()}_*_pairings*.csv")):
            watch.end(fmt, s.cmd, "unneeded")  # a format with no paper events on file has none to judge
            continue
        unmet = [n for n in s.needs if n not in worked | on_file]
        if unmet:
            print(f"--- {fmt}: {s.cmd} skipped, because {', '.join(unmet)} failed ---", flush=True)
            out.append((s.cmd, "skipped", f"{', '.join(unmet)} failed"))
            watch.end(fmt, s.cmd, "skipped", f"{', '.join(unmet)} failed")
            continue
        print(f"\n--- {fmt}: {' '.join(argv)} ---", flush=True)
        watch.begin(fmt, s.cmd)
        began, why = time.time(), ""
        try:
            code = runner(argv, env)
        except OSError as e:
            code, why = 1, f"it couldn't be run: {e}"
        why = why or f"exit code {code}"
        if s.gap:  # a second go: it can put the first one right, and has nothing to add to it
            if code not in s.fine:
                watch.end(fmt, s.cmd, "look", "no better the second time")
                if source.get("ok"):
                    event_index.put_status(data, s.gap, source)
                continue
            out = [row for row in out if row[0] != s.cmd]
        if code in s.fine:
            worked.add(s.cmd)
            out.append((s.cmd, "ok", ""))
        elif code in s.look:
            worked.add(s.cmd)
            out.append((s.cmd, "look", f"exit code {code}: it found something to read above"))
        else:
            good = _last_good(data, s.cmd)
            if not s.soft and _carries_on(s.cmd, fmt, data, env, runner, int(began)):
                on_file.add(s.cmd)
                why += ". The steps after it used what's on file" + (f", which was up to date on {good}" if good else "")
            out.append((s.cmd, "look" if s.soft or good and s.cmd in on_file else "failed", why))
        watch.end(fmt, *out[-1])
    if not dry_run:
        try:
            out += [("names", "ask", q) for q in questions(fmt, data)]
        except (Exception, SystemExit) as e:  # Unreadable is a SystemExit. The page reads the same files, so it's worth saying
            out.append(("format page", "failed", f"it can't be put together: {type(e).__name__}: {e}"))
        if not can_browse() and any(s.cmd == "validate-events" for s in steps(fmt, notes) if s):
            out.append(("melee.gg", "look", "not read: no Python on this PC has Playwright, so paper events are as old as the last run on one that has it"))
        for source, st in sorted(event_index.load_status(data).items()):
            if st.get("gap"):
                out.append((source, "look", st["gap"]))
    return out


def questions(fmt, data_dir):
    """What the new data leaves worth asking about deck names, in words: three at most, and usually none."""
    from mtg_data.analyze import format_view
    from mtg_data.classify import deck_rule

    return [deck_rule.ask(q) + " Answer on the Format page, or leave it." for q in format_view.build(fmt, data_dir)["questions"]]


def summary(results):
    """(exit code, lines) from {format: [(step, state, text)]}. A question about a name (state ask) is said and isn't a
    problem: the numbers stand either way."""
    states = [state for rows in results.values() for _s, state, _t in rows]
    code = 1 if "failed" in states else 2 if "look" in states or "skipped" in states else 0
    lines = []
    for fmt, rows in results.items():
        bad = [(s, state, text) for s, state, text in rows if state != "ok"]
        lines.append(f"{fmt}: {sum(state == 'ok' for _s, state, _t in rows)} step(s) worked" + ("." if not bad else ", and:"))
        lines += [f"  {state:<8}{s}: {text}" for s, state, text in bad]
    return code, lines


def failed_fetches(rows):
    """The fetches among a format's results that are worth asking again."""
    return {cmd for cmd, state, text in rows if cmd in SOURCE and state in ("failed", "look") and not text.endswith("read above")}


def second_go(results, watch, first, runner=None, pause=time.sleep):
    """Go back to what failed, once the rest is done and some time has passed: these sites come and go by the hour. Returns the
    results with the second go's in place of the first's."""
    late = {f: got for f, rows in results.items() if (got := failed_fetches(rows))}
    if not late:
        return results
    print(f"\nGoing back in {LATE_WAIT // 60} minutes to: " + "; ".join(f"{f}: {', '.join(sorted(c))}" for f, c in late.items()), flush=True)
    for _ in range(LATE_WAIT // 10):
        if watch.stopping():
            return results
        pause(10)
    if not online():
        return results
    out = dict(results)
    for fmt, cmds in late.items():
        watch.more([(fmt, s.cmd) for s in todo(fmt, folders(fmt)[1], first[fmt]) if s.cmd not in SOURCE or s.cmd in cmds])
        rows = safely(fmt, watch, first[fmt], again=cmds, **({"runner": runner} if runner else {}))
        out[fmt] = [r for r in results[fmt] if r[0] in SOURCE and r[0] not in cmds] + rows
    return out


def safely(fmt, watch, first, **kw):
    """one_format, with whatever breaks in it kept to this format. Until 4.3.1 one format's trouble ended the whole run, with
    nothing in the note."""
    try:
        return one_format(fmt, first=first, watch=watch, **kw)
    except (Exception, SystemExit) as e:
        print(f"--- {fmt} stopped: {type(e).__name__}: {e} ---", flush=True)
        return [("refresh", "failed", f"it stopped on an error: {type(e).__name__}: {e}")]


def write_note(folder, code, lines, now=None):
    now = now or dt.datetime.now()
    verdict = {0: "Everything came.", 1: "Something failed that the numbers rest on.", 2: "It ran, and something needs a look."}
    body = ["---", "author: claude", "type: note", "project: MTG Tournament Analysis Skill", f"date: {now:%Y-%m-%d}",
            "tags: [mtg, scraper, status]", "---", "", "# Data refresh", "",
            f"Last run {now:%Y-%m-%d %H:%M}. **{verdict[code]}**", "", "```", *lines, "```", "",
            "`python mtg.py status` says how fresh each source is, and `python mtg.py data-check` whether the tools agree.",
            ""]  # fmt: skip
    os.makedirs(folder, exist_ok=True)
    path = os.path.join(folder, NOTE)
    with open(path, "w", encoding="utf-8", newline="\n") as fh:
        fh.write("\n".join(body))
    return path


def main(argv=None):
    ap = argparse.ArgumentParser(prog="mtg refresh", description="Bring every format's data and reports up to date.")
    ap.add_argument("--format", action="append", help="one format (repeat for more). Default: all the workspace names")
    ap.add_argument("--dry-run", action="store_true", help="print the steps and stop")
    args = ap.parse_args(argv)
    fmts = args.format or tracked()
    lead = (os.environ.get("MTG_FORMAT") or "").strip().lower()
    fmts = sorted(fmts, key=lambda f: f.lower() != lead)  # the scheduled format first, the rest as listed
    unknown = [f for f in fmts if not format_configured(f) and f.lower() != lead]
    if unknown and find_workspace():
        print(f"The workspace has no {', '.join(unknown)}. It has: {', '.join(tracked())}.")
        return 1
    if not fmts:
        print("Every format in the workspace is paused. Name one with --format, or take one up again in Matchup Lab.")
        return 2
    first = {f: is_new(folders(f)[0]) for f in fmts}
    watch = None
    if not args.dry_run:
        going = run_state.read()
        if going and going["live"]:
            print(f"A refresh is going already, since {going['started'][11:16]}{'' if going['here'] else ' on ' + str(going['host'])}. "
                  "Two at once write the same files, so this one stops here.")  # fmt: skip
            return 2
        watch = run_state.Run([(f, s.cmd) for f in fmts for s in todo(f, folders(f)[1], first[f])], by=os.environ.get("MTG_RUN_BY") or "hand",
                              run_id=os.environ.get("MTG_RUN_ID"), log=os.environ.get("MTG_RUN_LOG"))  # fmt: skip
    if args.dry_run:
        for f in fmts:
            one_format(f, True, first=first[f])
        return 0
    scheduled = os.environ.get("MTG_RUN_BY") == "schedule"
    try:
        if online(tries=30 if scheduled else 2, wait=60 if scheduled else 5, watch=watch):
            results = {f: safely(f, watch, first[f]) for f in fmts}
            if scheduled:
                results = second_go(results, watch, first)
        else:
            results = {f: [("connection", "failed", "there was none, so nothing was asked for. What's on file is as it was")] for f in fmts}
    except BaseException as e:  # somebody stopped it
        watch.finish(1, [f"It stopped on an error: {type(e).__name__}: {e}"])
        raise
    code, lines = summary(results)
    watch.finish(code, lines)
    print("\n" + "=" * 60)
    print("\n".join(lines))
    try:
        print(f"Note: {write_note(folders(fmts[0])[1], code, lines)}")
    except OSError as e:
        print(f"The note couldn't be written: {e}")
    return code


if __name__ == "__main__":
    sys.exit(main())
