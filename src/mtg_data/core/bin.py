"""
What's deleted from Matchup Lab waits in a bin, and comes back from it as it was.

One folder a deletion, .bin/<when>/, beside whatever it held: a format's notes have a bin and its simulations have another.
Files keep their place inside it, so putting them back is a move. Obsidian and every glob in this package skip a folder that
starts with a dot, so nothing in there is read, counted or refreshed. It's emptied by hand and never by itself: a note is a few
kilobytes, and the day somebody wants one back isn't known when it goes.
"""

import datetime as dt
import os
import re
import shutil

from mtg_data.core import store

FOLDER = ".bin"
CARD = "deleted.json"


class NotThere(ValueError):
    """Something to say to whoever asked, as a sentence."""


def drop(root, paths, what):
    """Move paths, each given from root, to the bin as one deletion. what says what it is, for the list. Returns its id."""
    now = dt.datetime.now()
    gone = [p for p in paths if os.path.exists(os.path.join(root, p))]
    if not gone:
        raise NotThere("It's gone already.")
    base = tag = now.strftime("%Y%m%d-%H%M%S")
    n = 1
    while os.path.exists(os.path.join(root, FOLDER, tag)):
        n += 1
        tag = f"{base}-{n}"
    box = os.path.join(root, FOLDER, tag)
    store.write(os.path.join(box, CARD), {"what": what, "when": now.isoformat(timespec="seconds"), "files": gone})
    for p in gone:
        dest = os.path.join(box, "files", p)
        os.makedirs(os.path.dirname(dest), exist_ok=True)
        store.move(os.path.join(root, p), dest)
    return tag


def kept(root):
    """[dict(id, what, when, files)], the newest first."""
    out = []
    folder = os.path.join(root, FOLDER)
    for tag in os.listdir(folder) if os.path.isdir(folder) else ():
        try:
            card = store.read(os.path.join(folder, tag, CARD), None)
        except store.Unreadable:
            continue  # a folder still syncing from the other PC: it's listed when it opens
        if card and re.fullmatch(r"[\d-]+", tag):
            out.append({"id": tag, **card})
    return sorted(out, key=lambda x: x["id"], reverse=True)


def _box(root, tag):
    card = next((x for x in kept(root) if x["id"] == tag), None)
    if card is None:
        raise NotThere("That isn't in the bin any more.")
    return card, os.path.join(root, FOLDER, tag)


def put_back(root, tag):
    """Every file of one deletion, back where it was. Refuses when something else has taken the place of one. Returns them."""
    card, box = _box(root, tag)
    taken = [p for p in card["files"] if os.path.exists(os.path.join(root, p))]
    if taken:
        raise NotThere(f"There's another {os.path.basename(taken[0])} there now. Rename or delete that one first.")
    for p in card["files"]:
        dest = os.path.join(root, p)
        os.makedirs(os.path.dirname(dest), exist_ok=True)
        store.move(os.path.join(box, "files", p), dest)
    shutil.rmtree(box, ignore_errors=True)
    return card["files"]


def empty(root, tag=None):
    """Delete one deletion for good, or all of them. Returns how many went."""
    those = [tag] if tag else [x["id"] for x in kept(root)]
    for t in those:
        shutil.rmtree(_box(root, t)[1])
    return len(those)
