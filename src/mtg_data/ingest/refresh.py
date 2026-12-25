"""
refresh: bring every format in the workspace up to date, and say plainly what didn't come.

    python mtg.py refresh                       every format the workspace names
    python mtg.py refresh --format Standard     one of them
    python mtg.py refresh --dry-run             the steps, without running them

It's what the scheduled task runs too (scripts/run_scheduled.ps1), so a run by hand and a run at 5pm do the same things
in the same order. Until 4.1.0 the schedule covered Standard alone, and Duel Commander's data was as old as the last time
somebody ran its scrape.bat.

Exit codes: 0 everything came. 1 a step failed that the numbers rest on. 2 it ran, and something is missing or needs a look.
The result is also written to "[C] Data Refresh.md" in the first format's notes folder: every scheduled run from 26 November
to 21 December 2026 failed, and said so only in a log.
"""

import argparse
import datetime as dt
import importlib.util
import json
import os
import subprocess
import sys
from typing import NamedTuple

from mtg_data.core import events as event_index
from mtg_data.core.paths import (
    ROOT_DIR,
    find_workspace,
    format_configured,
    resolve_data_dir,
    resolve_output_dir,
    subprocess_env,
)

NOTE = "[C] Data Refresh.md"


class Step(NamedTuple):
    cmd: str
    args: tuple = ()
    needs: tuple = ()  # steps that have to have worked
    soft: bool = False  # a failure is worth saying and doesn't spoil the rest
    look: tuple = ()  # exit codes that mean "read this", not "broken"
    fine: tuple = (0,)  # exit codes that mean it worked


def can_browse():
    """melee.gg only answers a real browser window, which takes Playwright. Nothing else here does."""
    return importlib.util.find_spec("playwright") is not None


def steps(fmt, notes_dir, today=None):
    """What one format needs, in order."""
    from mtg_data.analyze.pool import is_commander

    if is_commander(fmt):
        # Paper results come from mtgtop8 here. melee.gg has next to none, and its search wants a browser window.
        return [
            Step("check-dc-banlist", ("--audit",), soft=True, look=(2,)) if fmt.lower() == "duel commander" else None,
            Step("build-card-pool", soft=True),
            Step("fetch-mtgtop8-events", soft=True),
            Step("build-mtgtop8-baseline", ("--max-archetypes", "60", "--decks-per-archetype", "3"), soft=True),
            Step("fetch-mtgo-json"),
        ]
    label = f"Auto {today or dt.date.today().isoformat()}"
    return [
        Step("fetch-mtgtop8-events", soft=True),
        Step("fetch-mtgo"),
        # Without a browser, the events on file still have to be judged: a new set or a ban changes which ones count.
        Step("fetch-melee") if can_browse() else Step("validate-events", fine=(0, 2)),
        # After melee.gg, whose fetch rebuilds the pool these read. They stand on MTGO alone when it fails.
        Step("build-refs-from-melee", ("--max-per-arch", "10"), needs=("fetch-melee",), soft=True),
        Step("classify-decks", needs=("fetch-mtgo",)),
        Step("build-baseline", ("--label", label, "--md-dir", os.path.join(notes_dir, "Snapshots")), soft=True),
        Step("update-archetypes"),
    ]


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
    """The formats the workspace names, or the one the environment does."""
    try:
        with open(find_workspace() or "", encoding="utf-8") as fh:
            got = list(json.load(fh).get("formats", {}))
    except (OSError, ValueError):
        got = []
    return got or [(os.environ.get("MTG_FORMAT") or "Standard").strip()]


def run(argv, env):
    return subprocess.run([sys.executable, "-u", "-m", "mtg_data", *argv], cwd=ROOT_DIR, env=env).returncode


def one_format(fmt, dry_run=False, runner=run):
    """[(step, state, text)] with state ok, look, failed or skipped."""
    data, notes = folders(fmt)
    env = subprocess_env(dict(os.environ, MTG_DATA_DIR=data, MTG_OUTPUT_DIR=notes, MTG_FORMAT=fmt, PYTHONUTF8="1"))
    out, worked = [], set()
    for s in filter(None, steps(fmt, notes)):
        argv = [s.cmd, *([] if s.cmd in NO_FORMAT_FLAG else ["--format", fmt]), *s.args]
        if dry_run:
            print(f"  {fmt}: {' '.join(argv)}")
            continue
        unmet = [n for n in s.needs if n not in worked]
        if unmet == ["fetch-melee"] and not can_browse():
            continue  # said once, below
        if unmet:
            print(f"--- {fmt}: {s.cmd} skipped, because {', '.join(unmet)} failed ---", flush=True)
            out.append((s.cmd, "skipped", f"{', '.join(unmet)} failed"))
            continue
        print(f"\n--- {fmt}: {' '.join(argv)} ---", flush=True)
        code = runner(argv, env)
        if code in s.fine:
            worked.add(s.cmd)
            out.append((s.cmd, "ok", ""))
        elif code in s.look:
            worked.add(s.cmd)
            out.append((s.cmd, "look", f"exit code {code}: it found something to read above"))
        else:
            out.append((s.cmd, "look" if s.soft else "failed", f"exit code {code}"))
    if not dry_run:
        if not can_browse() and any(s == "validate-events" for s, _state, _t in out):
            out.append(("melee.gg", "look", "not read: Playwright isn't installed on this PC, so paper events are as old as the last run on one that has it"))
        for source, st in sorted(event_index.load_status(data).items()):
            if st.get("gap"):
                out.append((source, "look", st["gap"]))
    return out


def summary(results):
    """(exit code, lines) from {format: [(step, state, text)]}."""
    states = [state for rows in results.values() for _s, state, _t in rows]
    code = 1 if "failed" in states else 2 if "look" in states or "skipped" in states else 0
    lines = []
    for fmt, rows in results.items():
        bad = [(s, state, text) for s, state, text in rows if state != "ok"]
        lines.append(f"{fmt}: {sum(state == 'ok' for _s, state, _t in rows)} step(s) worked" + ("." if not bad else ", and:"))
        lines += [f"  {state:<8}{s}: {text}" for s, state, text in bad]
    return code, lines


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
    first = (os.environ.get("MTG_FORMAT") or "").strip().lower()
    fmts = sorted(fmts, key=lambda f: f.lower() != first)  # the scheduled format first, the rest as listed
    unknown = [f for f in fmts if not format_configured(f) and f.lower() != first]
    if unknown and find_workspace():
        print(f"The workspace has no {', '.join(unknown)}. It has: {', '.join(tracked())}.")
        return 1
    results = {f: one_format(f, args.dry_run) for f in fmts}
    if args.dry_run:
        return 0
    code, lines = summary(results)
    print("\n" + "=" * 60)
    print("\n".join(lines))
    print(f"Note: {write_note(folders(fmts[0])[1], code, lines)}")
    return code


if __name__ == "__main__":
    sys.exit(main())
