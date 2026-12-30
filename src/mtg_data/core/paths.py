"""
Where everything lives: the checkout, its shipped config, and each format's
scraped data and analysis output.

Three fixed locations, derived from this file's place in the checkout:

    ROOT_DIR    the checkout root. With nothing configured, scraped data and
                analysis notes land here, and .gitignore keeps them out of git.
    CONFIG_DIR  config/, the versioned reference data: set releases, the ban
                list, the archetype name vocabulary, the play pattern registry.
                These are reviewed like code because every number depends on them.
    SRC_DIR     src/, so a subprocess can import mtg_data without an install.

A format's data and output folders resolve in this order:
  1. MTG_DATA_DIR / MTG_OUTPUT_DIR environment variables. The generated
     scrape.bat / scrape.sh set these, so an explicit choice always wins.
  2. An mtg_workspace.json manifest (written by scripts/setup_workspace.py),
     found by searching up from the current directory and from ROOT_DIR. This
     routes each format to its own scrapes/insights folder, so even a fetch run
     by hand sorts into the right format folder.
  3. ROOT_DIR (the flat, no-setup workflow).

Keeping this in one place means every stage agrees on where a format's data
belongs.
"""
import json
import os
import re
import sys

PACKAGE_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SRC_DIR = os.path.dirname(PACKAGE_DIR)
ROOT_DIR = os.path.dirname(SRC_DIR)
CONFIG_DIR = os.path.join(ROOT_DIR, "config")

# In the Android app (android/). An app there can't start other programs, so whatever runs as one on a PC can't.
PHONE = hasattr(sys, "getandroidapilevel")


def _find_workspace(start_dirs):
    """Walk up from each start dir looking for an mtg_workspace.json."""
    seen = set()
    for start in start_dirs:
        d = os.path.abspath(start)
        while d not in seen:
            seen.add(d)
            cand = os.path.join(d, "mtg_workspace.json")
            if os.path.isfile(cand):
                return cand
            parent = os.path.dirname(d)
            if parent == d:
                break
            d = parent
    return None


def find_workspace():
    """The mtg_workspace.json in use, or None: up from the current directory, then up from the checkout."""
    return _find_workspace([os.getcwd(), ROOT_DIR])


def _format_meta(fmt, base_dir):
    cand = _find_workspace([os.getcwd(), base_dir])
    if not cand:
        return None
    try:
        with open(cand, encoding="utf-8") as f:
            formats = json.load(f).get("formats", {})
    except (OSError, ValueError):
        return None
    for name, meta in formats.items():
        if name.lower() == fmt.lower():
            return {k: _relocate(v, cand) if k in ("root", "scrapes", "insights") else v for k, v in meta.items()}
    return None


def _relocate(path, workspace_file):
    """A workspace path written on another machine (another user folder, another OneDrive root): the same
    path's longest tail that exists under the workspace's folder or the two above it. Unchanged when it
    exists as written, or when no tail does."""
    if not isinstance(path, str) or not path or os.path.exists(path):
        return path
    parts = [x for x in re.split(r"[\\/]+", path) if x]
    base = os.path.dirname(os.path.abspath(workspace_file))
    roots = [base, os.path.dirname(base), os.path.dirname(os.path.dirname(base))]
    for i in range(1, len(parts)):
        for r in roots:
            cand = os.path.join(r, *parts[i:])
            if os.path.exists(cand):
                return cand
    return path


def format_configured(fmt, base_dir=ROOT_DIR):
    """Does the workspace name this format?"""
    return _format_meta(fmt, base_dir) is not None


def resolve_data_dir(fmt, base_dir=ROOT_DIR):
    """Folder to read and write scraped CSVs for this format."""
    env = os.environ.get("MTG_DATA_DIR")
    if env:
        return env
    meta = _format_meta(fmt, base_dir)
    if meta and meta.get("scrapes"):
        return meta["scrapes"]
    return base_dir


def resolve_output_dir(fmt, base_dir=ROOT_DIR):
    """Folder to write analysis notes ([C] *.md) for this format."""
    env = os.environ.get("MTG_OUTPUT_DIR")
    if env:
        return env
    meta = _format_meta(fmt, base_dir)
    if meta and meta.get("insights"):
        return meta["insights"]
    return base_dir


def mtgo_files(data_dir, fmt=None):
    """(events, leagues, log) as the MTGO fetchers name them: plain for Standard, with the format's name for any other.

    Until 4.3.0 classify-decks asked every format for Standard's files, so a refresh of Modern always ended in a
    failure."""
    slug = re.sub(r"[^a-z0-9]+", "_", (fmt or _default_format()).lower()).strip("_")
    tag = "" if slug == "standard" else f"{slug}_"
    names = ("challenge_latest.json", "5-0_latest.json", "deck_log.csv")
    return tuple(os.path.join(data_dir, f"mtgo_{tag}{name}") for name in names)


def _default_format():
    return (os.environ.get("MTG_FORMAT") or "Standard").strip() or "Standard"


def default_data_dir():
    """The data folder for a module that needs one before it parses --format.

    Same order as resolve_data_dir, for MTG_FORMAT or Standard. Until 2.0.0
    half the modules read MTG_DATA_DIR and otherwise fell straight back to the
    checkout, skipping the workspace manifest. Run by hand from a workspace
    made by setup, winrate-analysis looked in the checkout and found nothing,
    while card-signal, one command over, found the data.
    """
    return resolve_data_dir(_default_format(), ROOT_DIR)


def default_output_dir():
    """The output folder, resolved the same way as default_data_dir."""
    return resolve_output_dir(_default_format(), ROOT_DIR)


def config_path(name, *search_first):
    """A shipped config file, unless a folder searched first carries its own.

    Pass the data folder (and the working directory, where a script always
    looked) to let one format override, say, its own set_releases.json.
    Falls back to CONFIG_DIR, which is where the versioned copy lives.
    """
    for d in search_first:
        if d:
            p = os.path.join(d, name)
            if os.path.exists(p):
                return p
    return os.path.join(CONFIG_DIR, name)


def load_config(data_dir=None):
    """mtg_config.json: the format's own copy in its data folder, else the working directory's, else the shipped one.

    Until 4.3.1 ten commands each read this file their own way. Half never looked in the data folder, so a format's own
    weeks_window reached the scraper and not the validator that judged what it scraped."""
    out = {"format": "Standard", "weeks_window": 8}
    path = config_path("mtg_config.json", data_dir, os.getcwd())
    try:
        with open(path, encoding="utf-8") as f:
            out.update({k: v for k, v in json.load(f).items() if not k.startswith("_")})
    except (OSError, ValueError, AttributeError) as e:
        print(f"  ! couldn't read {path} ({e}); using {out}")
    return out


def subprocess_env(env=None):
    """A copy of `env` with src/ on PYTHONPATH, for `python -m mtg_data ...`."""
    env = dict(os.environ if env is None else env)
    parts = [SRC_DIR] + [p for p in env.get("PYTHONPATH", "").split(os.pathsep) if p]
    env["PYTHONPATH"] = os.pathsep.join(dict.fromkeys(parts))
    return env
