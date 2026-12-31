#!/usr/bin/env python3
"""
era.py — resolve the current "format era" for a format.

An era is the stretch of time over which tournament results are comparable.
Two things end an era:

  1. A set release (set_releases.json). New cards, new format.
  2. A banned and restricted announcement (bans.json). Same cards minus a few,
     but the top of the metagame is gone and old win rates stop describing
     anything that still exists.

The era start is whichever of those two happened most recently. Everything in
the skill that used to anchor on "latest set release" anchors here instead, so
a ban splits the data the same way a rotation does.

Stdlib only. Imported by fetch_melee.py, build_baseline.py and archive_era.py;
also runs standalone:

    python mtg.py era                    # current Standard era
    python mtg.py era --format Modern
    python mtg.py era --json

Era slug rules (these become filenames, so they have to stay stable):
  - set-only era      → "marvel-super-heroes"
  - era after a ban   → "marvel-super-heroes-post-ban-2026-08-10"

A set-only slug is the same string the skill used before eras existed, so
baselines written before this change keep working and keep meaning what they
meant: the pre-ban era.
"""
import argparse
import json
import os
import re
import sys
from datetime import datetime, timedelta

from mtg_data.core.paths import CONFIG_DIR, default_data_dir, load_config

DATA_DIR = default_data_dir()

# A ban and a set release this close together are one format reset. Splitting
# them produces a second era only a few days long, and drops the results that
# fall between the two dates.
MERGE_ANCHOR_DAYS = 14

# Formats a new set adds nothing to: Premodern is Fourth Edition to Scourge, and only its ban list moves.
CLOSED = {"premodern"}

DATE_PATTERNS = [
    "%Y-%m-%d",
    "%Y-%m-%dT%H:%M:%SZ",
    "%Y-%m-%dT%H:%M:%S",
    "%B %d, %Y",
    "%b %d, %Y",
    "%m/%d/%Y",
]


def parse_date(text):
    if not text:
        return None
    text = str(text).strip()
    for pat in DATE_PATTERNS:
        try:
            return datetime.strptime(text, pat)
        except ValueError:
            continue
    try:
        return datetime.fromisoformat(text.replace("Z", "+00:00")).replace(tzinfo=None)
    except ValueError:
        return None


def slugify(name):
    return re.sub(r"[^a-z0-9]+", "-", str(name).lower()).strip("-")


def _read_entries(path, key):
    if not os.path.exists(path):
        return []
    try:
        with open(path, encoding="utf-8") as f:
            return json.load(f).get(key, []) or []
    except (OSError, ValueError) as e:
        print(f"  ! couldn't read {os.path.basename(path)} ({e}) — ignoring it.",
              file=sys.stderr)
        return []


def _entry_key(entry):
    if not isinstance(entry, dict):
        return json.dumps(entry, sort_keys=True)
    if "release_date" in entry or "code" in entry:
        return ("set", (entry.get("code") or entry.get("name") or "").lower())
    return ("ban", entry.get("effective"), (entry.get("format") or "").lower())


def _load(name, key):
    """The shipped list in config/, plus whatever a data folder adds.

    Until 2.0.0 a copy in the data folder replaced the shipped one outright,
    and setup put a copy of set_releases.json in every format's folder. So a
    workspace set up in August never heard about a set released in September,
    and its era never moved. Now both are read: an entry the data folder
    carries wins over the shipped entry with the same set code (or the same
    ban date and format), and every other shipped entry still counts.
    """
    merged = {}
    for path in (os.path.join(CONFIG_DIR, name), os.path.join(DATA_DIR, name)):
        for entry in _read_entries(path, key):
            merged[_entry_key(entry)] = entry
    return list(merged.values())


def load_sets():
    """[{name, code, release_date}, ...] from set_releases.json, plus any set build-card-pool has seen come out since.

    The shipped entry wins when both name a set: it carries the Arena date, a few days before Scryfall's paper one."""
    listed = _load("set_releases.json", "sets")
    names = {(s.get("name") or "").lower() for s in listed}
    codes = {(s.get("code") or "").lower() for s in listed} - {""}
    seen = _read_entries(os.path.join(DATA_DIR, "sets_seen.json"), "sets")
    return listed + [s for s in seen if s["name"].lower() not in names and s["code"].lower() not in codes]


def load_bans(fmt=None):
    """B&R announcements from bans.json, newest first.

    Filtered to one format when fmt is given. Entries with no 'format' key
    apply to every format — that's the escape hatch for a change that hits
    everything at once."""
    out = []
    for a in _load("bans.json", "announcements"):
        dt = parse_date(a.get("effective", ""))
        if not dt:
            continue
        a_fmt = (a.get("format") or "").strip()
        if fmt and a_fmt and a_fmt.lower() != fmt.lower():
            continue
        out.append((dt, a))
    out.sort(key=lambda x: x[0], reverse=True)
    return out


def resolve_era(fmt="Standard", since_override=None, today=None):
    """The era a format is in, or was in on a given day (today, a datetime).

    Returns a dict:
      start        datetime — window start, and the point the data splits at
      start_str    'YYYY-MM-DD'
      anchor       'override' | 'ban' | 'set-release' | 'ban+set-release' | 'fallback'
      slug         filename-safe era id
      label        human sentence for notes and console output
      set_name     the set the era sits in, when there is one
      ban          the announcement dict, when a ban opened the era
      reason       one line explaining why the window starts where it does

    Every format's era ends the same two ways. Until 4.3.1 only Standard's ended on a set release: the others showed a
    rolling eight weeks, whatever had come out in the middle of them.
    """
    if since_override:
        dt = parse_date(since_override)
        if dt:
            return {
                "start": dt, "start_str": dt.strftime("%Y-%m-%d"),
                "anchor": "override",
                "slug": f"since-{dt.strftime('%Y-%m-%d')}",
                "label": f"since {dt.strftime('%Y-%m-%d')} (manual override)",
                "set_name": None, "ban": None,
                "reason": "--since override on the command line",
            }

    today = today or datetime.now()  # a set or a ban that's announced and not here yet hasn't changed anything
    dated = [] if fmt.lower() in CLOSED else [(parse_date(s.get("release_date", "")), s) for s in load_sets()]
    set_dt, set_meta = max(((d, s) for d, s in dated if d and d <= today), key=lambda x: x[0], default=(None, None))
    ban_dt, ban_meta = next(((d, a) for d, a in load_bans(fmt) if d <= today), (None, None))

    # Two anchors inside the same fortnight are one reset, not two. The
    # 2026-08-10 bans and The Hobbit's 2026-08-14 release are 4 days apart;
    # anchoring on the later one would throw away three days of post-ban
    # results and open a second, near-empty era. Take the earlier start so no
    # data is lost, and name the era after both.
    if ban_dt and set_dt and abs((set_dt - ban_dt).days) <= MERGE_ANCHOR_DAYS:
        return _merged_era(ban_dt, ban_meta, set_dt, set_meta, fmt)

    if ban_dt and (set_dt is None or ban_dt > set_dt):
        return _ban_era(ban_dt, ban_meta, set_meta, fmt)

    if set_dt:
        return {
            "start": set_dt, "start_str": set_dt.strftime("%Y-%m-%d"),
            "anchor": "set-release",
            "slug": slugify(set_meta["name"]),
            "label": f"{set_meta['name']} ({set_dt.strftime('%Y-%m-%d')} onward)",
            "set_name": set_meta["name"], "ban": None,
            "reason": f"{set_meta['name']} released {set_dt.strftime('%Y-%m-%d')}, "
                      f"no later B&R change for {fmt}",
        }

    fallback = today - timedelta(weeks=12)
    return {
        "start": fallback, "start_str": fallback.strftime("%Y-%m-%d"),
        "anchor": "fallback",
        "slug": f"{slugify(fmt)}-last-12-weeks",
        "label": f"{fmt}, last 12 weeks (no set or ban dates on file)",
        "set_name": None, "ban": None,
        "reason": f"bans.json has no {fmt} announcement, and new sets add nothing to it" if fmt.lower() in CLOSED
                  else "set_releases.json has no dates — run python mtg.py fetch-melee --fetch-sets",
    }


def what_changed(ban_meta):
    """One announcement in words: "banned A and B; unbanned C". Duel Commander's entries carry the whole published list
    under "banned", and what moved under "changes"."""
    said = []
    source = ban_meta.get("changes") or ban_meta
    for key in ("banned", "banned_as_commander", "restricted", "unbanned", "unbanned_as_commander"):
        words, cards = key.replace("_", " "), source.get(key) or []
        if cards:
            said.append(f"{words} {', '.join(cards[:-1]) + ' and ' if len(cards) > 1 else ''}{cards[-1]}")
    return "; ".join(said) or "no card changes listed"


def _merged_era(ban_dt, ban_meta, set_dt, set_meta, fmt):
    """One era for a ban and a set release that land within MERGE_ANCHOR_DAYS."""
    start = min(ban_dt, set_dt)
    date_str = start.strftime("%Y-%m-%d")
    tag = slugify(ban_meta.get("label") or "post-ban")
    changed_str = what_changed(ban_meta)
    return {
        "start": start, "start_str": date_str,
        "anchor": "ban+set-release",
        "slug": f"{slugify(set_meta['name'])}-{tag}-{date_str}",
        "label": f"{set_meta['name']}, {ban_meta.get('label', 'post-ban')} ({date_str} onward)",
        "set_name": set_meta["name"],
        "ban": ban_meta,
        "reason": (f"B&R effective {ban_dt.strftime('%Y-%m-%d')} for {fmt} ({changed_str}) and "
                   f"{set_meta['name']} released {set_dt.strftime('%Y-%m-%d')} — "
                   f"{abs((set_dt - ban_dt).days)} days apart, treated as one reset "
                   f"starting {date_str}"),
    }


def _ban_era(ban_dt, ban_meta, set_meta, fmt):
    date_str = ban_dt.strftime("%Y-%m-%d")
    tag = slugify(ban_meta.get("label") or "post-ban")
    base = slugify(set_meta["name"]) if set_meta and fmt.lower() == "standard" else slugify(fmt)  # names a file
    changed_str = what_changed(ban_meta)
    set_part = f"{set_meta['name']}, " if set_meta else ""
    return {
        "start": ban_dt, "start_str": date_str,
        "anchor": "ban",
        "slug": f"{base}-{tag}-{date_str}",
        "label": f"{set_part}{ban_meta.get('label', 'post-ban')} ({date_str} onward)",
        "set_name": set_meta["name"] if set_meta else None,
        "ban": ban_meta,
        "reason": f"B&R effective {date_str} for {fmt}: {changed_str}",
    }


def previous_era(fmt="Standard", current=None):
    """The era before the current one, or before the one given; None when nothing on file opened it.

    This is what a cross-era comparison reads: the frozen reference the current
    numbers get measured against."""
    current = current or resolve_era(fmt)
    if current["anchor"] in ("override", "fallback"):
        return None
    before = resolve_era(fmt, today=current["start"] - timedelta(days=1))
    return None if before["anchor"] == "fallback" else before


def eras(fmt="Standard", today=None):
    """Every era on file up to today, newest first."""
    out = [resolve_era(fmt, today=today)]
    while before := previous_era(fmt, out[-1]):
        out.append(before)
    return out


def boundaries(fmt="Standard"):
    """Every date an era of this format started on, oldest first, as 'YYYY-MM-DD'. Two lists
    between the same pair of
    dates were built from the same cards."""
    return [e["start_str"] for e in reversed(eras(fmt, datetime.max)) if e["anchor"] != "fallback"]


def reach(fmt="Standard", weeks=8, today=None):
    """How far back the fetchers read, as 'YYYY-MM-DD': the start of the era before this one, and at least this many
    weeks. The page opens on the current era. This is so there's something behind it for a reader who looks further."""
    before = previous_era(fmt, resolve_era(fmt, today=today)) or resolve_era(fmt, today=today)
    least = (today or datetime.now()) - timedelta(weeks=weeks)
    return min(before["start"], least).strftime("%Y-%m-%d")


def main():
    p = argparse.ArgumentParser(description="Show the current format era.")
    p.add_argument("--format", default=None, help="Format (default: from mtg_config.json)")
    p.add_argument("--json", action="store_true", help="Machine-readable output")
    args = p.parse_args()

    cfg = load_config(DATA_DIR)

    fmt = args.format or cfg["format"]

    era = resolve_era(fmt)
    prev = previous_era(fmt)

    if args.json:
        def clean(e):
            if not e:
                return None
            return {k: (v.strftime("%Y-%m-%d") if isinstance(v, datetime) else v)
                    for k, v in e.items()}
        print(json.dumps({"format": fmt, "current": clean(era), "previous": clean(prev)},
                         indent=2, ensure_ascii=False))
        return

    print(f"\nFormat: {fmt}")
    print(f"Current era: {era['label']}")
    print(f"  starts    {era['start_str']}  (anchor: {era['anchor']})")
    print(f"  slug      {era['slug']}")
    print(f"  why       {era['reason']}")
    if era.get("ban"):
        b = era["ban"]
        if b.get("banned"):
            print(f"  banned    {', '.join(b['banned'])}")
        if b.get("restricted"):
            print(f"  restricted {', '.join(b['restricted'])}")
        if b.get("decks_hit"):
            print(f"  decks hit {', '.join(b['decks_hit'])}")
    if prev:
        print(f"Previous era: {prev['label']}  (slug {prev['slug']})")
    else:
        print("Previous era: none on file")
    print()


if __name__ == "__main__":
    main()
