#!/usr/bin/env python3
"""
build_baseline.py — append a meta snapshot to the current set's baseline file.

Recreated 2026-06-10. The original lived in a Cowork session outputs folder
and was lost when the session was wiped. This version lives next to the
scrapers so it survives.

The players, their decks' names and their finishes come from the pool every
other tool reads (analyze/pool.py): paper events and the MTGO events that
publish everybody. Until 4.1.0 this counted the melee.gg standings alone.

Writes:
  baselines/meta_baseline_<set_slug>.json — appends one entry to snapshots[]

Usage:
  python mtg.py build-baseline --label "Week 7 — post-Spotlight"
  python mtg.py build-baseline --label "..." --dry-run     # print, don't write
  python mtg.py build-baseline --label "..." --date 2026-06-10
  python mtg.py build-baseline --label "..." --md-dir "<project>/Snapshots"

--md-dir also appends a human-readable section to a weekly markdown note,
one file per ISO week (Mon-Sun), named "[C] Meta Snapshot — Week of
<monday>.md". Both scheduled runs in a week (Mon 7pm, Thu 2am) land in the
same file; a new week starts a new file. The vault accumulates one note per
week for week-over-week comparison.

Notes:
  - Top 8 = final rank <= 8.
  - The share's denominator is players whose deck has a name.
  - A snapshot from before 4.1.0 covers other events, so the first delta
    after it is refused rather than printed (deck_labels.delta_is_honest).
"""

import argparse
import glob
import json
import os
import re
import sys
from datetime import date, datetime, timedelta

from mtg_data.analyze import format_view
from mtg_data.classify import deck_labels
from mtg_data.core import era as mtg_era
from mtg_data.core.paths import default_data_dir

# Windows consoles default to cp1252 and choke on box-drawing and accented
# characters in deck and player names. Force UTF-8 where the stream supports it.
for _stream in (sys.stdout, sys.stderr):
    try:
        _stream.reconfigure(encoding="utf-8")
    except (AttributeError, ValueError):
        pass

# Data is read from MTG_DATA_DIR (defaults to the checkout root, the flat
# single-format workflow). setup_workspace.py points it at a per-format folder.
DATA_DIR = default_data_dir()



# Combined standings file is tagged by format (melee_scraper.py writes it that
# way) so formats never share a filename.
_FMT_SLUG = (os.environ.get("MTG_FORMAT", "Standard").strip() or "Standard").lower()
STANDINGS = os.path.join(DATA_DIR, f"melee_{_FMT_SLUG}_all_standings.csv")
BASELINE_DIR = os.path.join(DATA_DIR, "baselines")


def slugify(name):
    return re.sub(r"[^a-z0-9]+", "-", name.lower()).strip("-")


def current_set():
    sets = [s for s in mtg_era.load_sets() if s.get("release_date")]
    if not sets:
        sys.exit("set_releases.json has no sets with release dates.")
    sets.sort(key=lambda s: s["release_date"])
    return sets[-1]


def current_era():
    """The era this snapshot belongs to (see era.py).

    A ban opens a new era, and a new era means a new baseline file. Mixing
    pre-ban and post-ban snapshots in one snapshots[] array would make the
    run-over-run delta meaningless the week a ban lands — the decks in the
    previous entry no longer exist."""
    fmt = os.environ.get("MTG_FORMAT", "Standard").strip() or "Standard"
    return mtg_era.resolve_era(fmt=fmt)


def build_snapshot(pool, snap_date, label):
    """
    One meta-share snapshot from the pool (analyze/pool.py): every player in an event whose whole field is known, paper
    and MTGO, under the name the Format page gives their deck. A player with no name for their deck leaves the sample.

    Until 4.1.0 this counted the melee.gg standings alone, under names of its own.
    """
    archetypes, counted, names = {}, set(), {}
    unnamed = no_list = 0
    for (tid, _player), e in pool.entries.items():
        names[tid] = pool.events[tid]["name"]
        if not e["deck"]:
            unnamed += 1
            continue
        no_list += not e["main"]
        where = "mtgo" if pool.events[tid]["level"] == "mtgo" else "paper"
        a = archetypes.setdefault(e["deck"], {"player_count": 0, "top8_appearances": 0, "by_source": {}})
        a["player_count"] += 1
        a["by_source"][where] = a["by_source"].get(where, 0) + 1
        a["top8_appearances"] += 1 <= (e.get("rank") or 99) <= 8
        counted.add(tid)

    total = sum(a["player_count"] for a in archetypes.values())
    for a in archetypes.values():
        a["meta_share_pct"] = round(100 * a["player_count"] / total, 1) if total else 0.0

    return {
        "date": snap_date,
        "label": label,
        # Events that contributed a counted player, not every event in the pool.
        "events_covered": len(counted),
        "events_in_pool": len(names),
        "event_ids": sorted(counted),
        "total_players_with_deck": total,
        "pool": "format-page",  # tells these from the melee-only snapshots before 4.1.0
        "label_provenance": {"unnamed": unnamed, "named_without_a_list": no_list},
        "archetypes": dict(sorted(archetypes.items())),
    }, names


def week_monday(d):
    """Monday of the ISO week containing d."""
    return d - timedelta(days=d.weekday())


def write_weekly_md(md_dir, snap, baseline, set_name, era=None, again=False):
    """Append this snapshot to the current week's markdown note.

    One file per ISO week; every run that week appends a dated section to the
    same file. Delta column compares against the snapshot immediately before
    this one in the baseline (run-over-run) — and because a ban starts a new
    baseline file, the first run of a new era shows every deck as "new" rather
    than a fake delta against decks that got banned out of the format."""
    snap_date = date.fromisoformat(snap["date"])
    monday = week_monday(snap_date)
    os.makedirs(md_dir, exist_ok=True)
    path = os.path.join(md_dir, f"[C] Meta Snapshot — Week of {monday.isoformat()}.md")

    snaps = baseline.get("snapshots", [])
    prev = snaps[-2] if len(snaps) >= 2 else None
    # A delta is only honest when both snapshots describe the same kind of
    # pool. When they don't, the column says why instead of printing a number
    # nobody can act on.
    comparable, why_not = deck_labels.delta_is_honest(prev, snap)

    lines = []
    if not os.path.exists(path):
        lines += [
            "---",
            "author: claude",
            "type: note",
            "project: MTG Tournament Analysis Skill",
            f"week_of: {monday.isoformat()}",
            f"set: {set_name}",
            f"era: {era['slug'] if era else set_name}",
            "tags: [mtg, meta, snapshot]",
            "---",
            "",
            f"# Meta snapshot, week of {monday.isoformat()}",
            "",
            f"Set: {set_name}. Era: {era['label'] if era else set_name}.",
            "One section per scrape run; share deltas are vs the previous run in this era.",
        ]

    prov = snap.get("label_provenance") or {}
    top = sorted(snap["archetypes"].items(), key=lambda kv: (-kv[1]["player_count"], kv[0]))[:12]
    lines += [
        "",
        f"## {snap['date']} ({snap['label']}{', taken again' if again else ''})",
        "",
        f"Events: {snap['events_covered']} of {snap.get('events_in_pool', snap['events_covered'])} "
        f"in the pool | players counted: {snap['total_players_with_deck']}",
        "",
        f"{prov.get('unnamed', 0)} player(s) left out, their deck unknown. "
        f"{prov.get('named_without_a_list', 0)} counted on the organizer's name for a deck whose list isn't on file.",
    ]
    if not comparable:
        lines += ["", f"No share deltas this run: {why_not}."]
    lines += [
        "",
        "| Archetype | Players | Share | vs prev | Top 8 | Players from |",
        "|---|---|---|---|---|---|",
    ]
    for name, a in top:
        if not comparable:
            delta = "n/a"
        elif name in prev.get("archetypes", {}):
            d = a["meta_share_pct"] - prev["archetypes"][name]["meta_share_pct"]
            delta = f"{d:+.1f}"
        else:
            delta = "new"
        by = a.get("by_source") or {}
        src = ", ".join(f"{k} {v}" for k, v in sorted(by.items())) or "-"
        lines.append(f"| {name} | {a['player_count']} | {a['meta_share_pct']}% | "
                     f"{delta} | {a['top8_appearances']} | {src} |")

    with open(path, "a", encoding="utf-8") as f:
        f.write("\n".join(lines) + "\n")
    print(f"Weekly note: appended to {os.path.basename(path)}")


def validation_status(era):
    """
    Return a reason string when the pool isn't safe to snapshot, else None.

    Three ways this fails: the validator has never run, it ran against a
    different era than the one we're about to label, or the pool has been
    rescraped since it last ran.
    """
    report_path = os.path.join(DATA_DIR, f"event_quarantine_{_FMT_SLUG}.json")
    if not os.path.isfile(report_path):
        paper = glob.glob(os.path.join(DATA_DIR, f"melee_{_FMT_SLUG}_*_pairings*.csv"))
        if not paper and not os.path.isfile(STANDINGS):
            return None  # no paper events on file, so nothing to judge: MTGO's are the format's own
        return "the event pool has never been validated (no event_quarantine file)"
    try:
        with open(report_path, encoding="utf-8") as f:
            report = json.load(f)
    except (OSError, ValueError):
        return "the event_quarantine file could not be read"

    if report.get("window_start") != era["start_str"]:
        return (f"the pool was validated for a window starting "
                f"{report.get('window_start')}, but the current era starts "
                f"{era['start_str']}")

    if os.path.isfile(STANDINGS):
        try:
            validated_at = datetime.fromisoformat(report["validated"]).timestamp()
            if os.path.getmtime(STANDINGS) > validated_at + 1:
                return "the standings file has been rescraped since the last validation"
        except (OSError, ValueError, KeyError, TypeError):
            return "the validation timestamp could not be compared to the standings file"

    return None


def main():
    p = argparse.ArgumentParser()
    p.add_argument("--label", required=True, help='Snapshot label, e.g. "Week 7 — post-Spotlight"')
    p.add_argument("--date", default=date.today().isoformat())
    p.add_argument("--dry-run", action="store_true")
    p.add_argument("--md-dir", default=None,
                   help="Folder for the weekly markdown snapshot notes (skip if omitted)")
    p.add_argument("--skip-validation-check", action="store_true",
                   help="Write a snapshot from an unvalidated pool. Not recommended.")
    args = p.parse_args()

    cs = current_set()
    era = current_era()

    if not args.skip_validation_check:
        stale = validation_status(era)
        if stale:
            print(f"\nRefusing to write a snapshot: {stale}")
            print("  Run:  python mtg.py validate-events")
            print("  Then re-run this. On 2026-08-27 an unvalidated pool produced a "
                  '"post-ban era" snapshot reporting decks that had been banned 17 days '
                  "earlier — the check exists to stop that reaching a note.")
            print("  To override anyway: --skip-validation-check")
            sys.exit(1)
    # Era slug, not set slug. For a set-only era the two are the same string, so
    # baselines written before eras existed keep their filename and keep meaning
    # the pre-ban stretch they actually cover.
    baseline_path = os.path.join(BASELINE_DIR, f"meta_baseline_{era['slug']}.json")

    pool = format_view.read(os.environ.get("MTG_FORMAT", "").strip() or "Standard", DATA_DIR)
    snap, tournaments = build_snapshot(pool, args.date, args.label)
    snap["era"] = era["slug"]
    snap["era_start"] = era["start_str"]

    print(f"Set: {cs['name']} (released {cs['release_date']})")
    print(f"Era: {era['label']} — data from {era['start_str']} onward")
    print("Events contributing: "
          f"{snap['events_covered']} of {snap['events_in_pool']} | "
          f"players counted: {snap['total_players_with_deck']}")

    if snap["total_players_with_deck"] == 0:
        print("\nNo event in this era has a field on file, so there is nothing to snapshot.")
        print("  Run:  python mtg.py refresh   (then re-run this)")
        sys.exit(2)

    top = sorted(snap["archetypes"].items(), key=lambda kv: (-kv[1]["player_count"], kv[0]))[:10]
    for name, a in top:
        print(f"  {name:30s} {a['player_count']:4d} players  "
              f"{a['meta_share_pct']:5.1f}%  top8 {a['top8_appearances']}")

    if args.dry_run:
        print("\n--dry-run: nothing written.")
        return

    os.makedirs(BASELINE_DIR, exist_ok=True)
    if os.path.exists(baseline_path):
        with open(baseline_path, encoding="utf-8") as f:
            baseline = json.load(f)
    else:
        baseline = {"set_name": cs["name"], "set_release": cs["release_date"],
                    "era": era["slug"], "era_label": era["label"],
                    "era_start": era["start_str"], "era_anchor": era["anchor"],
                    "era_reason": era["reason"],
                    "tournament_names": [], "notes": "", "snapshots": [],
                    "event_top8s": {}, "matchups": {}}
        if era.get("ban"):
            baseline["ban"] = {k: era["ban"].get(k) for k in
                               ("effective", "banned", "restricted", "decks_hit", "url")}

    # A day has one snapshot. One counted from melee.gg alone, before 4.1.0, describes another field, and a day's second
    # refresh has read more than its first: either way this one takes its place. One that a person labelled stays.
    same = [s for s in baseline.get("snapshots", []) if s.get("date") == args.date]
    if any(s.get("pool") == snap["pool"] and s.get("label") != args.label for s in same):
        print(f"\nA snapshot dated {args.date} already exists under another label, so this one isn't kept. "
              f"Use --date to disambiguate or edit the file.")
        return
    if same:
        baseline["snapshots"] = [s for s in baseline["snapshots"] if s not in same]
        print(f"\nTaking the {args.date} snapshot again: this one replaces it.")

    baseline.setdefault("snapshots", []).append(snap)
    names = set(baseline.get("tournament_names", [])) | set(tournaments.values())
    baseline["tournament_names"] = sorted(n for n in names if n)

    with open(baseline_path, "w", encoding="utf-8") as f:
        json.dump(baseline, f, indent=2, ensure_ascii=False)
    print(f"\nAppended snapshot '{args.label}' ({args.date}) to {os.path.basename(baseline_path)}")

    if args.md_dir:
        write_weekly_md(args.md_dir, snap, baseline, cs["name"], era, again=bool(same))


if __name__ == "__main__":
    main()
