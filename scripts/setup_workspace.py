#!/usr/bin/env python3
"""
setup_workspace.py — one-time setup for the mtg-data plugin.

Run this once from a terminal:

    python scripts/setup_workspace.py       (Windows, or double-click scripts/setup.bat)
    python3 scripts/setup_workspace.py      (macOS / Linux)

What it does, walking you through each step:
  1. Checks your Python version.
  2. Offers to install Playwright + Chromium (needed for melee.gg scraping).
  3. Lets you pick which MTG formats you want to track (Standard, Modern, ...).
  4. Builds a folder tree for each format, one place for raw scrapes and one
     for analysis output:

        <workspace>/
          Standard/
            scrapes/        <- melee_*.csv, mtgo_*.json, archetype_refs.json, ...
              baselines/
            insights/       <- [C] *.md notes, win-rate tracker, matchup matrix
              Archetypes/
              Snapshots/
              transcripts/
          Modern/
            scrapes/  ...
            insights/ ...

  5. Drops a per-format config and a ready-to-run scrape script into each
     folder, and writes a workspace manifest (mtg_workspace.json) at the root.
  6. Seeds each format's archetype baseline from mtgtop8 (optional, needs
     internet) so the classifier and the meta read have a starting point
     before your first local scrape.

The scrapers and analysis scripts read the MTG_DATA_DIR / MTG_OUTPUT_DIR
environment variables. The generated scrape scripts set those for you, so each
format scrapes into its own folder and nothing cross-contaminates.

The only network calls are the optional Playwright install and the optional
mtgtop8 baseline fetch in step 6 — both ask first.
"""

import os
import subprocess
import sys
from datetime import date, timedelta

# Windows consoles default to cp1252 and choke on the box-drawing characters
# below. Force UTF-8 where the stream supports it.
for _stream in (sys.stdout, sys.stderr):
    try:
        _stream.reconfigure(encoding="utf-8")
    except (AttributeError, ValueError):
        pass

# The checkout root, one level up from scripts/. The scrape scripts this writes
# call mtg.py there, and the shipped config lives in its config/ folder.
REPO_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(REPO_DIR, "src"))

from mtg_data.core import workspace
from mtg_data.core.workspace import (  # noqa: F401 (the tests and older scripts reach for these here)
    FORMAT_STEPS,
    KNOWN_FORMATS,
    build_tree,
    write_format_config,
    write_runners,
)


def hr():
    print("-" * 64)


def ask(prompt, default=None):
    suffix = f" [{default}]" if default else ""
    try:
        ans = input(f"{prompt}{suffix}: ").strip()
    except EOFError:
        ans = ""
    return ans or (default or "")


def ask_yes_no(prompt, default=True):
    d = "Y/n" if default else "y/N"
    ans = ask(f"{prompt} ({d})")
    if not ans:
        return default
    return ans.lower().startswith("y")


def check_python():
    hr()
    print("Step 1 of 6  —  Python version")
    major, minor = sys.version_info[:2]
    print(f"  Found Python {major}.{minor} at {sys.executable}")
    if (major, minor) < (3, 10):
        print("  WARNING: this skill is built for Python 3.10 or newer.")
        print("  Some scripts may misbehave on older versions.")
        if not ask_yes_no("  Continue anyway?", default=False):
            sys.exit("Stopped. Install Python 3.10+ and run scripts/setup_workspace.py again.")
    else:
        print("  Good — that's new enough.")


def check_playwright():
    hr()
    print("Step 2 of 6  —  Playwright (melee.gg scraping)")
    print("  Melee.gg blocks plain HTTP, so its scraper drives a real browser.")
    print("  MTGO and magic.gg articles do NOT need this.")
    try:
        import playwright  # noqa: F401
        print("  Playwright is already installed.")
        return
    except ImportError:
        print("  Playwright is not installed yet.")

    if not ask_yes_no("  Install it now (pip install playwright + Chromium)?", default=True):
        print("  Skipped. You can install it later with:")
        print("      pip install playwright")
        print("      playwright install chromium")
        print("  Without it, melee.gg scraping won't run — MTGO still will.")
        return

    try:
        subprocess.run([sys.executable, "-m", "pip", "install", "playwright"], check=True)
        subprocess.run([sys.executable, "-m", "playwright", "install", "chromium"], check=True)
        print("  Playwright + Chromium installed.")
    except subprocess.CalledProcessError as e:
        print(f"  Install failed ({e}). Run these two commands by hand:")
        print("      pip install playwright")
        print("      playwright install chromium")


def choose_workspace():
    hr()
    print("Step 3 of 6  —  Where to keep your data")
    default_root = os.path.join(os.path.dirname(REPO_DIR), "MTG Data")
    older = os.path.join(os.path.dirname(REPO_DIR), "MTG Skill")  # the default before 4.0.0
    if os.path.isfile(os.path.join(older, "mtg_workspace.json")):
        default_root = older
    print("  Pick a folder to hold your scrapes and analysis. One subfolder")
    print("  per format will be created inside it.")
    root = ask("  Workspace folder", default=default_root)
    root = os.path.abspath(os.path.expanduser(root))
    os.makedirs(root, exist_ok=True)
    print(f"  Using: {root}")
    return root


def choose_formats():
    hr()
    print("Step 4 of 6  —  Which formats?")
    for i, fmt in enumerate(KNOWN_FORMATS, 1):
        print(f"    {i}. {fmt}")
    print("  Enter numbers or names, comma-separated (e.g. '1,2' or 'Standard, Modern').")
    while True:
        raw = ask("  Formats", default="Standard")
        picked = []
        for token in raw.replace(";", ",").split(","):
            token = token.strip()
            if not token:
                continue
            if token.isdigit():
                idx = int(token) - 1
                if 0 <= idx < len(KNOWN_FORMATS):
                    picked.append(KNOWN_FORMATS[idx])
                else:
                    print(f"  '{token}' is out of range — skipping.")
            else:
                match = next((f for f in KNOWN_FORMATS if f.lower() == token.lower()), None)
                if match:
                    picked.append(match)
                else:  # until 4.0.0 a typo, or an answer meant for another question, became a format of its own
                    print(f"  '{token}' isn't one of these formats — skipping.")
        # de-dupe, preserve order
        seen, ordered = set(), []
        for f in picked:
            if f not in seen:
                seen.add(f)
                ordered.append(f)
        if ordered:
            print(f"  Tracking: {', '.join(ordered)}")
            return ordered
        print("  Pick at least one format.")


def write_manifest(root, formats_meta):
    """The list of formats and their folders, in the workspace and in this checkout: see core/workspace.py."""
    return workspace.write_manifest(root, formats_meta, REPO_DIR)


def seed_steps(fmt):
    """What a new format is filled with. The card pool goes first: the validator judges every scraped event against it,
    and the mtgtop8 seed uses it to keep off-format lists out of the references. Before 2.0.0 setup skipped it, so a
    fresh install's first scrape was validated on bans alone."""
    fortnight = (date.today() - timedelta(days=14)).isoformat()
    mtgo = [] if fmt == "Commander" else [["fetch-mtgo-json", "--format", fmt, "--since", fortnight]]  # MTGO has none
    return [["build-card-pool", "--format", fmt],
            ["build-mtgtop8-baseline", "--format", fmt],
            ["fetch-mtgtop8-events", "--format", fmt, "--max-events", "8"], *mtgo]  # fmt: skip


def seed_baselines(formats_meta):
    """Pull a starting metagame for each format (optional). Returns whether it was asked for."""
    hr()
    print("Step 6 of 6  —  Your first look at the format")
    print("  Up to four downloads per format, about 10 minutes, no browser needed:")
    print("  Scryfall's list of legal cards, which every scraped event is checked")
    print("  against; mtgtop8's current metagame, so decks can be named; the")
    print("  decklists from its newest events; and the last two weeks of MTGO,")
    print("  with every player's record. The Format page and Matchup Lab open on")
    print("  the last two.")

    # The builder's own list of supported formats is the source of truth.
    try:
        from mtg_data.ingest.build_mtgtop8_baseline import FORMAT_CODES
        supported = set(FORMAT_CODES)
    except Exception:
        supported = set(KNOWN_FORMATS)

    if not ask_yes_no("  Fetch baselines now (needs internet)?", default=True):
        mtg = os.path.join(REPO_DIR, "mtg.py")
        print("  Skipped. Run these later, in this order:")
        for fmt in formats_meta:
            for step in seed_steps(fmt):
                print(f'      python "{mtg}" ' + " ".join(f'"{x}"' if " " in x else x for x in step))
        return False

    for fmt, meta in formats_meta.items():
        if fmt not in supported:
            print(f"  {fmt}: no mtgtop8 baseline for this format — skipping.")
            continue
        print(f"\n  {fmt}:", flush=True)
        env = dict(os.environ, MTG_DATA_DIR=meta["scrapes"], MTG_OUTPUT_DIR=meta["insights"], MTG_FORMAT=fmt)
        mtg = os.path.join(REPO_DIR, "mtg.py")
        for step in seed_steps(fmt):
            try:
                rc = subprocess.run([sys.executable, mtg, *step], env=env, check=False).returncode
            except OSError as e:
                rc = str(e)
            if rc != 0:
                print(f"  {fmt}: {step[0]} did not finish ({rc}). Re-run it later from "
                      f"{meta['root']} with: python \"{mtg}\" {' '.join(step)}", flush=True)
    return True


def main():
    print("=" * 64)
    print(" MTG Tournament Analysis — setup")
    print("=" * 64)

    check_python()
    check_playwright()
    root = choose_workspace()
    formats = choose_formats()

    hr()
    print("Step 5 of 6  —  Building your folders")
    formats_meta = {}
    for fmt in formats:
        fmt_dir, scrapes, insights = build_tree(root, fmt)
        write_format_config(scrapes, fmt)
        write_runners(fmt_dir, scrapes, insights, fmt)
        formats_meta[fmt] = {
            "root": fmt_dir,
            "scrapes": scrapes,
            "insights": insights,
        }
        print(f"  {fmt}: ready  ({fmt_dir})")

    manifest_path = write_manifest(root, formats_meta)

    seeded = seed_baselines(formats_meta)

    hr()
    print("All set. Here's what to do next.")
    print("")
    runner = "scrape.bat" if os.name == "nt" else "./scrape.sh"
    first = formats[0]
    mtg = f"{sys.executable} {os.path.join(REPO_DIR, 'mtg.py')}"
    lab = "double-click Matchup Lab.bat in the checkout" if os.name == "nt" else f"{mtg} matchup-lab"
    print(f"  1. Look at the format: {lab}.")
    if seeded:
        print("     The Format page has shares, lists and MTGO's win rates now. Paper results,")
        print("     and most of the matchup numbers, come with step 2.")
    else:
        print("     It's empty until the downloads above have run, or step 2 has.")
    print("")
    print(f"  2. Get match results. Open the format's folder and run {runner}:")
    print(f"        {os.path.join(formats_meta[first]['root'], 'scrape.bat' if os.name=='nt' else 'scrape.sh')}")
    print("     (Run it whenever you want fresh results. It accumulates over time.)")
    print("")
    print("  3. Or ask Claude about the format, with the plugin installed. If it asks")
    print("     where your data is, this file lists every path:")
    print(f"        {manifest_path}")
    print("")
    print(f"  Something off? {mtg} status")
    print("  Re-run scripts/setup_workspace.py any time to add another format or refresh a baseline.")
    hr()


if __name__ == "__main__":
    main()
