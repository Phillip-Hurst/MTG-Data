"""
What is known about each melee.gg event: its name, date, size and tags.

The pairing files name an event and say who beat whom. They carry no date, so until 4.0.0 the era split after
discovery rested on the cards alone, and no number could be shown by week. Discovery and the scraper both write what
they saw here, in melee_events_<format>.json beside the pairings; the validator and the format page read it.
"""

import json
import os
from datetime import datetime

from mtg_data.core import store

FIELDS = ("name", "date", "players", "tags", "organizer")


def index_path(data_dir, fmt):
    return os.path.join(data_dir, f"melee_events_{fmt.lower()}.json")


def load(data_dir, fmt):
    """{event id: {name, date (YYYY-MM-DD), players, tags, organizer}}, or {} when nothing has been recorded. Raises
    store.Unreadable for a file that won't open: without its dates, no event can be put in or out of an era."""
    return store.read(index_path(data_dir, fmt), {}).get("events", {})


def record(data_dir, fmt, seen):
    """Merge what a run saw into the index. A field a run didn't see keeps its old value. Returns the merged index."""
    path = index_path(data_dir, fmt)
    known = store.read(path, {}).get("events", {})
    for tid, facts in seen.items():
        old = known.setdefault(str(tid), {})
        old.update({k: facts[k] for k in FIELDS if facts.get(k) not in (None, "", [])})
    if not seen:
        return known
    updated = datetime.now().isoformat(timespec="seconds")
    store.write(path, {"format": fmt, "updated": updated, "events": dict(sorted(known.items()))})
    return known


def status_path(data_dir):
    return os.path.join(data_dir, "scrape_status.json")


def load_status(data_dir):
    try:
        with open(status_path(data_dir), encoding="utf-8") as fh:
            got = json.load(fh)
    except (OSError, ValueError):
        return {}
    return got if isinstance(got, dict) else {}


def note_status(data_dir, source, ok, detail, found=None, gap=None):
    """Remember how a source's last fetch went, so a scrape that stopped working shows up where the numbers are read.
    melee.gg moved its event search in late November 2026 and every run after it failed into a log nobody opened.
    gap: what a fetch that otherwise worked couldn't get."""
    now = datetime.now().isoformat(timespec="seconds")
    all_ = load_status(data_dir)
    mine = all_.setdefault(source, {})
    mine.update(ran=now, ok=bool(ok), detail=detail, found=found, gap=gap)
    if ok:
        mine["last_ok"] = now
    _save_status(data_dir, all_)
    return mine


def put_status(data_dir, source, status):
    """Put a source's status back as it was: a second go that failed says nothing about the first."""
    _save_status(data_dir, dict(load_status(data_dir), **{source: status}))


def _save_status(data_dir, all_):
    try:
        os.makedirs(data_dir, exist_ok=True)
        with open(status_path(data_dir), "w", encoding="utf-8") as fh:
            json.dump(all_, fh, indent=1)
    except OSError as e:
        print(f"  ! couldn't write scrape_status.json ({e})")
