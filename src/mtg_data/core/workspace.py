"""
The workspace: which formats are tracked, and where each one's files go.

mtg_workspace.json lists them. Setup writes it (scripts/setup_workspace.py), and since 4.3.0 Matchup Lab's format menu does
too, so adding a format is a click in place of a second trip through setup.

    formats    {name: {root, scrapes, insights, paused?}}. A paused format keeps its data and its pages, and refresh skips it.
    removed    the same, for formats taken off the list. Nothing is deleted from the disk, and adding one again puts it back
               as it was: Standard's notes can live anywhere, and only this entry knows where.

There can be two copies, one beside the data and one in the checkout (setup leaves both). A change goes to both.
"""

import datetime as dt
import json
import os
import sys

from mtg_data.core import store
from mtg_data.core.paths import ROOT_DIR, _relocate, find_workspace

NAME = "mtg_workspace.json"
KNOWN_FORMATS = ["Standard", "Modern", "Pioneer", "Legacy", "Pauper", "Vintage", "Premodern", "Duel Commander", "Commander"]
# The first year whose cards each one allows, for the menu. Standard's moves with every rotation, so it isn't here.
CARDS_FROM = {"Pioneer": 2012, "Modern": 2003, "Legacy": 1993, "Pauper": 1993, "Vintage": 1993, "Premodern": 1995,
              "Duel Commander": 1993, "Commander": 1993}  # fmt: skip
CARDS_TO = {"Premodern": 2003}  # and the last, for one that's closed

SCRAPE_SUBDIRS = ["baselines"]
INSIGHT_SUBDIRS = ["Archetypes", "Snapshots", "transcripts"]

# What a format's scrape script runs, in order: (command, extra args, forward
# the script's own arguments, advisory). An advisory step can exit non-zero
# without stopping the rest (its exit 2 means "look at this", not "broken").
DEFAULT_STEPS = [
    ("fetch-mtgtop8-events", [], False, True),
    ("fetch-melee", [], True, False),
    ("fetch-mtgo", [], True, False),
]
FORMAT_STEPS = {
    # Duel Commander's paper scene is on mtgtop8, not melee, and its MTGO
    # history is only reachable fast over plain HTTP. The ban list is the DC
    # committee's, checked against config/bans.json first.
    "Duel Commander": [
        ("check-dc-banlist", ["--audit"], False, True),
        ("build-card-pool", [], False, False),
        ("fetch-mtgtop8-events", [], False, False),
        ("build-mtgtop8-baseline", ["--max-archetypes", "60", "--decks-per-archetype", "3"], False, False),
        ("fetch-mtgo-json", [], True, False),
        ("fetch-melee", [], False, False),
    ],
    # Four players to a table. mtgtop8 has its tournaments, as cEDH: the lists and the finishes, and not who beat whom.
    "Commander": [
        ("build-card-pool", [], False, False),
        ("fetch-mtgtop8-events", [], False, False),
        ("build-mtgtop8-baseline", ["--max-archetypes", "60", "--decks-per-archetype", "3"], False, False),
    ],
}

# Per-format starting config, over the defaults in write_format_config.
FORMAT_CONFIG = {
    # Far fewer events than Standard, so a 3-month window, and room for the
    # ~90 daily leagues that window holds.
    "Duel Commander": {"weeks_window": 13, "mtgo_days_window": 100, "mtgo_max_events": 150},
}


class NotDone(ValueError):
    """A change to the list of formats that can't be made. The message is for a person."""


# ------------------------------------------------------------------------------------------------- one format's folders


def build_tree(root, fmt, insights=None):
    """The folders a format needs: (its folder, scrapes, insights)."""
    fmt_dir = os.path.join(root, fmt)
    scrapes, insights = os.path.join(fmt_dir, "scrapes"), insights or os.path.join(fmt_dir, "insights")
    for folder in [scrapes, insights, *(os.path.join(scrapes, s) for s in SCRAPE_SUBDIRS), *(os.path.join(insights, s) for s in INSIGHT_SUBDIRS)]:
        os.makedirs(folder, exist_ok=True)
    return fmt_dir, scrapes, insights


def write_format_config(scrapes, fmt):
    cfg_path = os.path.join(scrapes, "mtg_config.json")
    if os.path.exists(cfg_path):
        return  # don't clobber a config the user may have tuned
    cfg = {
        "_note": "Per-format scrape config. fetch-melee and fetch-mtgo read "
                 "this when MTG_DATA_DIR points here.",
        "format": fmt,
        "weeks_window": 8,
    }  # fmt: skip
    cfg.update(FORMAT_CONFIG.get(fmt, {}))
    with open(cfg_path, "w", encoding="utf-8") as f:
        json.dump(cfg, f, indent=2)


def write_runners(fmt_dir, scrapes, insights, fmt, py=None, mtg=None):
    """Write scrape scripts that set the env vars and call the pipeline.

    py and mtg default to this interpreter and this checkout. Pass them to
    write scripts for another machine (say "python" and a path that resolves
    there). The format is always quoted: "Duel Commander" has a space, and
    before 2.1.0 the scripts passed it bare, so the fetchers saw --format Duel.
    """
    py = py or console_python()
    mtg = mtg or os.path.join(ROOT_DIR, "mtg.py")
    steps = FORMAT_STEPS.get(fmt, DEFAULT_STEPS)

    # Windows .bat
    bat = os.path.join(fmt_dir, "scrape.bat")
    with open(bat, "w", encoding="utf-8", newline="\r\n") as f:
        f.write("@echo off\r\n")
        f.write(f'set "MTG_DATA_DIR={scrapes}"\r\n')
        f.write(f'set "MTG_OUTPUT_DIR={insights}"\r\n')
        f.write(f'set "MTG_FORMAT={fmt}"\r\n')
        f.write("REM Extra flags after the script name (e.g. --since 2026-05-01,\r\n")
        f.write("REM --dry-run) are forwarded to the fetchers marked below.\r\n")
        for n, (cmd, extra, fwd, _advisory) in enumerate(steps, 1):
            f.write(f"echo [{n}/{len(steps)}] {cmd} for %MTG_FORMAT% ...\r\n")
            args = "".join(f" {a}" for a in extra) + (" %*" if fwd else "")
            f.write(f'"{py}" "{mtg}" {cmd} --format "{fmt}"{args}\r\n')
        f.write("echo Done. Data is in %MTG_DATA_DIR%\r\n")
        f.write("pause\r\n")

    # macOS / Linux .sh
    sh = os.path.join(fmt_dir, "scrape.sh")
    with open(sh, "w", encoding="utf-8", newline="\n") as f:
        f.write("#!/usr/bin/env bash\n")
        f.write("set -e\n")
        f.write(f'export MTG_DATA_DIR="{scrapes}"\n')
        f.write(f'export MTG_OUTPUT_DIR="{insights}"\n')
        f.write(f'export MTG_FORMAT="{fmt}"\n')
        f.write('# Extra flags after the script name (e.g. --since 2026-05-01,\n')
        f.write('# --dry-run) are forwarded to the fetchers marked below.\n')
        for n, (cmd, extra, fwd, advisory) in enumerate(steps, 1):
            f.write(f'echo "[{n}/{len(steps)}] {cmd} for $MTG_FORMAT ..."\n')
            args = "".join(f" {a}" for a in extra) + (' "$@"' if fwd else "")
            tail = " || true" if advisory else ""
            f.write(f'"{py}" "{mtg}" {cmd} --format "{fmt}"{args}{tail}\n')
        f.write('echo "Done. Data is in $MTG_DATA_DIR"\n')
    try:
        os.chmod(sh, 0o755)
    except OSError:
        pass


def console_python():
    """This Python with a console. Matchup Lab runs on pythonw, which has nowhere to print, and what it starts has to print."""
    folder, exe = os.path.split(sys.executable or "python")
    with_one = os.path.join(folder, exe.lower().replace("pythonw", "python"))
    return with_one if exe.lower().startswith("pythonw") and os.path.exists(with_one) else sys.executable


# ------------------------------------------------------------------------------------------------- the list of them


def write_manifest(root, formats_meta, repo=ROOT_DIR):
    """Write mtg_workspace.json, keeping the formats an earlier run set up, and leave a copy in the checkout.

    Commands look for it up from the current directory and up from the checkout. The workspace is the checkout's
    neighbour, so until 4.0.0 a new user who opened Matchup Lab from the checkout was told there were no formats.
    """
    path = os.path.join(root, NAME)
    try:
        with open(path, encoding="utf-8") as f:
            formats_meta = {**json.load(f).get("formats", {}), **formats_meta}
    except (OSError, ValueError, AttributeError):
        pass  # the first run
    manifest = {
        "_note": "Which formats are tracked and where each one's files live. Written by scripts/setup_workspace.py and by "
                 "Matchup Lab's format menu, which also adds formats.",
        "skill_dir": repo,
        "created": dt.date.today().isoformat(),
        "formats": formats_meta,
    }  # fmt: skip
    for dest in {path, os.path.join(repo, NAME)}:
        with open(dest, "w", encoding="utf-8") as f:
            json.dump(manifest, f, indent=2)
    return path


def load():
    """(path, what's in it). ("", {}) before setup. Raises store.Unreadable for one that's there and won't open: taken for
    an empty one, the next change would write over it."""
    path = find_workspace()
    got = store.read(path, {}) if path else {}
    return path or "", got if isinstance(got, dict) else {}


def formats():
    """{name: its entry, with paths that exist on this PC where they can}, in the order they were added."""
    path, got = load()
    return {n: {k: _relocate(v, path) if k in ("root", "scrapes", "insights") else v for k, v in m.items()} for n, m in (got.get("formats") or {}).items()}


def home():
    """The folder the formats' folders are in, or where setup would put it."""
    for m in formats().values():
        if m.get("root"):
            return os.path.dirname(os.path.normpath(m["root"]))
    path, _got = load()
    if path and os.path.dirname(path) != os.path.normpath(ROOT_DIR):
        return os.path.dirname(path)
    return os.path.join(os.path.dirname(ROOT_DIR), "MTG Data")


def _notes_for(fmt, root, known):
    """Where a new format's notes go: beside the others'. Somebody who moved the first one's out of the data folder, into a
    notes vault say, wants the next one's there too."""
    moved = [n for r, n in ((os.path.normpath(m.get("root") or "."), os.path.normpath(m.get("insights") or ".")) for m in known)
             if n != "." and not n.startswith(r + os.sep)]  # fmt: skip
    return os.path.join(min(moved, key=len), fmt) if moved else os.path.join(root, fmt, "insights")


def _save(path, before, after):
    """Write the list, and the copy of it that isn't the one in use. The checkout's copy is only touched when it says the
    same as this one did: somebody working in another folder has a workspace of their own there."""
    store.write(path, after, indent=2)
    data = next((os.path.dirname(os.path.normpath(_relocate(m["root"], path))) for m in after["formats"].values() if m.get("root")), None)
    for other in {os.path.join(d, NAME) for d in (data, ROOT_DIR) if d} - {path}:
        if not os.path.isfile(other):
            continue
        try:
            theirs = store.read(other, {})
        except store.Unreadable:
            continue
        if theirs.get("formats") == before.get("formats"):
            store.write(other, {**theirs, **{k: after[k] for k in ("formats", "removed") if k in after}}, indent=2)


def add(fmt):
    """Track a format: its folders, its config and its place in the list. Returns its entry. The data comes with the next
    refresh, which fills a new format from nothing."""
    name = next((f for f in KNOWN_FORMATS if f.lower() == str(fmt).strip().lower()), None)
    if name is None:
        raise NotDone(f"There's no {fmt} here. The formats with results to read are {', '.join(KNOWN_FORMATS)}.")
    path, got = load()
    known = formats()
    if name in known:
        raise NotDone(f"{name} is on the list already.")
    if not path:
        root = home()
        fmt_dir, scrapes, insights = build_tree(root, name)
        write_format_config(scrapes, name)
        write_runners(fmt_dir, scrapes, insights, name)
        write_manifest(root, {name: dict(root=fmt_dir, scrapes=scrapes, insights=insights)})
        return dict(root=fmt_dir, scrapes=scrapes, insights=insights)
    was = (got.get("removed") or {}).get(name)
    if was:
        meta = {k: v for k, v in was.items() if k != "paused"}
        os.makedirs(_relocate(meta["scrapes"], path), exist_ok=True)
    else:
        root = home()
        fmt_dir, scrapes, insights = build_tree(root, name, _notes_for(name, root, known.values()))
        write_format_config(scrapes, name)
        write_runners(fmt_dir, scrapes, insights, name)
        meta = dict(root=fmt_dir, scrapes=scrapes, insights=insights)
    after = {**got, "formats": {**(got.get("formats") or {}), name: meta}, "removed": {k: v for k, v in (got.get("removed") or {}).items() if k != name}}
    _save(path, got, after)
    return meta


def change(fmt, paused=None, remove=False):
    """Pause a format's updates, take them up again, or take it off the list. Its files stay where they are either way."""
    path, got = load()
    name = next((n for n in got.get("formats") or {} if n.lower() == str(fmt).strip().lower()), None)
    if name is None:
        raise NotDone(f"{fmt} isn't on the list.")
    rest = dict(got["formats"])
    meta = rest.pop(name)
    if remove:
        if not rest:
            raise NotDone(f"{name} is the only format you have. Add another one before you take it off.")
        after = {**got, "formats": rest, "removed": {**(got.get("removed") or {}), name: meta}}
    else:
        meta = {k: v for k, v in meta.items() if k != "paused"} | ({"paused": True} if paused else {})
        after = {**got, "formats": {n: meta if n == name else m for n, m in got["formats"].items()}}
    _save(path, got, after)
