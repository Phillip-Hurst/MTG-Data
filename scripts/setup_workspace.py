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

import json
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

KNOWN_FORMATS = ["Standard", "Modern", "Pioneer", "Legacy", "Pauper", "Vintage", "Duel Commander"]

SCRAPE_SUBDIRS = ["baselines"]
INSIGHT_SUBDIRS = ["Archetypes", "Snapshots", "transcripts"]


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
}

# Per-format starting config, over the defaults in write_format_config.
FORMAT_CONFIG = {
    # Far fewer events than Standard, so a 3-month window, and room for the
    # ~90 daily leagues that window holds.
    "Duel Commander": {"weeks_window": 13, "mtgo_days_window": 100, "mtgo_max_events": 150},
}


def build_tree(root, fmt):
    fmt_dir = os.path.join(root, fmt)
    scrapes = os.path.join(fmt_dir, "scrapes")
    insights = os.path.join(fmt_dir, "insights")
    for sub in SCRAPE_SUBDIRS:
        os.makedirs(os.path.join(scrapes, sub), exist_ok=True)
    for sub in INSIGHT_SUBDIRS:
        os.makedirs(os.path.join(insights, sub), exist_ok=True)
    os.makedirs(scrapes, exist_ok=True)
    os.makedirs(insights, exist_ok=True)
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
    }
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
    py = py or sys.executable
    mtg = mtg or os.path.join(REPO_DIR, "mtg.py")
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


def write_manifest(root, formats_meta):
    """Write mtg_workspace.json, keeping the formats an earlier run set up, and leave a copy in the checkout.

    Commands look for it up from the current directory and up from the checkout. The workspace is the checkout's
    neighbour, so until 4.0.0 a new user who opened Matchup Lab from the checkout was told there were no formats.
    """
    path = os.path.join(root, "mtg_workspace.json")
    try:
        with open(path, encoding="utf-8") as f:
            formats_meta = {**json.load(f).get("formats", {}), **formats_meta}
    except (OSError, ValueError, AttributeError):
        pass  # the first run
    manifest = {
        "_note": "Created by scripts/setup_workspace.py. Tells Claude where each "
                 "format's data lives. Re-run it to add formats.",
        "skill_dir": REPO_DIR,
        "created": date.today().isoformat(),
        "formats": formats_meta,
    }
    for dest in {path, os.path.join(REPO_DIR, "mtg_workspace.json")}:
        with open(dest, "w", encoding="utf-8") as f:
            json.dump(manifest, f, indent=2)
    return path


def seed_steps(fmt):
    """What a new format is filled with. The card pool goes first: the validator judges every scraped event against it,
    and the mtgtop8 seed uses it to keep off-format lists out of the references. Before 2.0.0 setup skipped it, so a
    fresh install's first scrape was validated on bans alone."""
    fortnight = (date.today() - timedelta(days=14)).isoformat()
    return [["build-card-pool", "--format", fmt],
            ["build-mtgtop8-baseline", "--format", fmt],
            ["fetch-mtgtop8-events", "--format", fmt, "--max-events", "8"],
            ["fetch-mtgo-json", "--format", fmt, "--since", fortnight]]  # fmt: skip


def seed_baselines(formats_meta):
    """Pull a starting metagame for each format (optional). Returns whether it was asked for."""
    hr()
    print("Step 6 of 6  —  Your first look at the format")
    print("  Four downloads per format, about 10 minutes, no browser needed:")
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
