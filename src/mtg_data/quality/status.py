"""
status: is this install working, and is each format's data fresh enough to quote?

    python mtg.py status

One line per check, worst first within each format. Exit codes: 0 all good, 1 something is broken, 2 something is stale.
"""

import argparse
import datetime as dt
import glob
import json
import os
import re
import sys

from mtg_data import __version__
from mtg_data.analyze.pool import WHOLE
from mtg_data.core import era as mtg_era
from mtg_data.core import events as event_index
from mtg_data.core import store
from mtg_data.core.paths import ROOT_DIR, find_workspace, resolve_data_dir
from mtg_data.ingest import refresh

STALE_DAYS = 14
MARK = {"ok": "  ok     ", "stale": "  STALE  ", "broken": "  BROKEN "}


def _age(day, today):
    return (today - dt.date.fromisoformat(day[:10])).days


def _json(path):
    try:
        with open(path, encoding="utf-8") as fh:
            return json.load(fh)
    except (OSError, ValueError):
        return None


def install():
    """[(state, text)] about the machine and the workspace."""
    out = []
    v = sys.version_info
    out.append(("ok" if v >= (3, 10) else "broken", f"Python {v.major}.{v.minor}" + ("" if v >= (3, 10) else ": 3.10 or newer is needed")))
    exe = refresh.browser_python()
    if exe:
        other = "" if exe == sys.executable else f", in {exe}. refresh uses that one for melee.gg"
        out.append(("ok", f"Playwright is installed (melee.gg needs it){other}"))
    else:
        out.append(("stale", "Playwright isn't installed, so melee.gg can't be scraped: python scripts/setup_workspace.py offers to add it"))
    ws = find_workspace()
    out.append(("ok", f"Workspace: {ws}") if ws else ("broken", "No workspace yet: python scripts/setup_workspace.py"))
    return out


def one_format(fmt, data_dir, today=None):
    """[(state, text)] about one format's data."""
    today = today or dt.date.today()
    out = []
    mtg_era.DATA_DIR = data_dir
    out.append(("ok", f"Era: {mtg_era.resolve_era(fmt)['label']}"))
    pool = _json(os.path.join(data_dir, f"card_pool_{fmt.lower()}.json"))
    scraped = glob.glob(os.path.join(data_dir, f"melee_{fmt.lower()}_*_pairings*.csv"))
    if pool is None:
        out.append(("broken" if scraped else "stale", f"No card pool, so scraped events can't be checked: python mtg.py build-card-pool --format \"{fmt}\""))
    else:
        old = _age(pool.get("fetched", "2000-01-01"), today)
        out.append(("stale" if old > 30 else "ok", f"Card pool: {pool.get('count', 0):,} names, {old} days old"
                    + (f": python mtg.py build-card-pool --format \"{fmt}\" --max-age-days 0" if old > 30 else "")))  # fmt: skip
    for source, st in sorted(event_index.load_status(data_dir).items()):
        if not st.get("ok"):
            good = f" (last worked {st['last_ok'][:10]})" if st.get("last_ok") else ""
            out.append(("broken", f"{source}: the last fetch, {st.get('ran', '')[:10]}, failed{good}: {st.get('detail')}"))
        elif st.get("gap"):
            out.append(("stale", f"{source}, {st.get('ran', '')[:10]}: {st['gap']}: python mtg.py refresh --format \"{fmt}\""))
    for path in sorted(glob.glob(os.path.join(data_dir, "*.json"))):
        try:
            store.read(path, None)
        except store.Unreadable:
            out.append(("broken", f"{os.path.basename(path)} is there and can't be read: restore it, or move it aside and scrape again"))
    try:
        index = event_index.load(data_dir, fmt)
    except store.Unreadable:
        index = {}
    dates = [e["date"] for t, e in index.items()
             if e.get("date") and glob.glob(os.path.join(data_dir, f"melee_{fmt.lower()}_{t}_pairings*.csv"))]  # fmt: skip
    online = _mtgo_records(data_dir)
    if online:
        old = _age(online[-1], today)
        out.append(("stale" if old > STALE_DAYS else "ok", f"MTGO results: {len(online)} events with nearly every player's record, newest {online[-1]}"
                    + (f": python mtg.py fetch-mtgo --format \"{fmt}\"" if old > STALE_DAYS else "")))  # fmt: skip
    if dates:
        old = _age(max(dates), today)
        melee = event_index.load_status(data_dir).get("melee.gg") or {}
        asked = melee.get("ok") and _age(melee["ran"], today) <= 3
        text = f"Paper results: {len(dates)} dated melee.gg events, newest {max(dates)}"
        if old > STALE_DAYS:
            text += (f". melee.gg was read {melee['ran'][:10]} and lists nothing newer of 30+ players with results" if asked
                     else f": python mtg.py fetch-melee --format \"{fmt}\"")  # fmt: skip
        nothing_newer = asked and online and _age(online[-1], today) <= STALE_DAYS  # and there's something fresh to quote
        out.append(("stale" if old > STALE_DAYS and not nothing_newer else "ok", text))
        out += _judged(data_dir, fmt)
    elif scraped:
        out.append(("stale", "Match results are on disk with no event dates: the next fetch-melee records them"))
    else:
        out.append(("ok", "No paper results scraped yet" + ("" if online else ", so shares and lists only")))
    lists = [ev.get("date") for p in glob.glob(os.path.join(data_dir, "mtgo_*latest.json")) + glob.glob(os.path.join(data_dir, "mtgtop8_*_events.json"))
             for ev in (_json(p) or []) if re.fullmatch(r"\d{4}-\d\d-\d\d", ev.get("date") or "")]  # fmt: skip
    if lists:
        old = _age(max(lists), today)
        out.append(("stale" if old > STALE_DAYS else "ok", f"Published lists: {len(lists)} events, newest {max(lists)}"
                    + (f": python mtg.py fetch-mtgo --format \"{fmt}\"" if old > STALE_DAYS else "")))  # fmt: skip
    else:
        out.append(("broken", f"No decklists on disk: python mtg.py fetch-mtgtop8-events --format \"{fmt}\""))
    return out


def _mtgo_records(data_dir):
    """The dates of the MTGO events the pool takes records from, oldest first: see analyze/pool.py."""
    out = []
    for path in glob.glob(os.path.join(data_dir, "mtgo_*challenge_latest.json")):
        for ev in _json(path) or []:
            size = int(ev["players"]) if str(ev.get("players") or "").isdigit() else 0
            known = sum(d.get("wins") is not None and d.get("losses") is not None for d in ev.get("decks", []))
            if size and "bracket" in ev and known >= WHOLE * size and ev.get("date"):
                out.append(ev["date"])
    return sorted(out)


def _judged(data_dir, fmt):
    """Was the pool validated, and for this era? Every win-rate report assumes so."""
    fix = f"python mtg.py validate-events --format \"{fmt}\""
    report = _json(os.path.join(data_dir, f"event_quarantine_{fmt.lower()}.json"))
    if not report:
        return [("broken", f"The scraped events were never validated: {fix}")]
    start = mtg_era.resolve_era(fmt)["start_str"]
    if fmt.lower() == "standard" and report.get("window_start") != start:
        return [("broken", f"The pool was validated for the era from {report.get('window_start')}, and this one opened {start}: {fix}")]
    kept = sum(e.get("verdict") in ("ok", "unverified", "seat") for e in report.get("events", []))
    return [("ok", f"Validated {(report.get('validated') or '')[:10]}: {kept} of {len(report.get('events', []))} events count")]


def main(argv=None):
    argparse.ArgumentParser(prog="mtg status", description=__doc__.split("\n\n")[0]).parse_args(argv)
    seen = []

    def show(rows):
        for state, text in sorted(rows, key=lambda r: ("broken", "stale", "ok").index(r[0])):
            print(MARK[state] + text)
            seen.append(state)

    print(f"mtg-data {__version__}, in {ROOT_DIR}\n")
    show(install())
    ws = find_workspace()
    for fmt in (_json(ws) or {}).get("formats", {}) if ws else ():
        print(f"\n{fmt}")
        show(one_format(fmt, resolve_data_dir(fmt)))
    print()
    if "broken" in seen:
        print("Something above is broken. The line says what to run.")
    elif "stale" in seen:
        print("It works. The lines marked STALE are too old to quote.")
    else:
        print("All good.")
    return 1 if "broken" in seen else 2 if "stale" in seen else 0


if __name__ == "__main__":
    sys.exit(main())
