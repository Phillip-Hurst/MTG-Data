"""
The events somebody has left out of a format's numbers, in left_out.json with its data.

Deleting an event's files wouldn't do it: the next refresh reads the event again. And it would do too much. mtgtop8
lists only its newest 20 events, so one that's deleted and wanted back can't be read a second time. So the files stay,
analyze/pool.py skips the event, and every page, report and simulated opponent that reads the pool goes without it until
it's put back.

An event is known by its number on melee.gg, and by its address on mtgo.com and mtgtop8.
"""

import datetime as dt
import os

from mtg_data.core import store

NAME = "left_out.json"


def load(data_dir):
    """{an event's id, in lower case: dict(id, name, date, when)}"""
    got = store.read(os.path.join(data_dir, NAME), {})
    return got.get("events", {}) if isinstance(got, dict) else {}


def change(data_dir, id_, out=True, name="", date=""):
    """Leave an event out, or put it back. Returns its entry."""
    have, key = dict(load(data_dir)), str(id_).strip().lower()
    if not key:
        raise ValueError("which event?")
    entry = have.pop(key, None) or dict(id=str(id_), name=name, date=date)
    if out:
        have[key] = {**entry, "when": dt.date.today().isoformat()}
    store.write(os.path.join(data_dir, NAME), {"events": have})
    return entry
