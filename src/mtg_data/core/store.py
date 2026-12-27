"""
Reading and writing the files that accumulate: decklists, rulings, references, the event index, notes.

Two rules, for every file a run adds to:

    a file that can't be read stops the run      Missing means empty. Unreadable doesn't. Until 4.0.0 several stores
                                                 took a failed read for an empty store and wrote the run's few new
                                                 entries over months of old ones. A synced folder makes that likely:
                                                 a file that lives only in the cloud is listed, and won't open.
    a write lands whole or not at all            It goes to a neighbour first and is renamed over the old file, so a
                                                 killed run leaves the last good copy. Each write has a neighbour of its
                                                 own: a scheduled scrape and one started by hand can meet here.
"""

import json
import os
import tempfile
import time


class Unreadable(SystemExit):
    """A store that exists and can't be read. Uncaught, it ends the command with the reason and exit code 1."""


def read(path, default):
    """The JSON at path, or default when there's no such file. Raises Unreadable for one that won't open or parse."""
    try:
        with open(path, encoding="utf-8") as fh:
            return json.load(fh)
    except FileNotFoundError:
        return default
    except (OSError, ValueError) as e:
        raise Unreadable(
            f"{path} exists and can't be read ({e}). Nothing was written, so nothing is lost. If it's in OneDrive or "
            "another synced folder, mark the folder 'Always keep on this device'. If it's damaged, move it aside and "
            "run again."
        ) from e


def write(path, obj, indent=1):
    """Replace path with obj as JSON, whole or not at all."""
    write_text(path, json.dumps(obj, indent=indent, ensure_ascii=False))


def write_text(path, text, newline="\n"):
    """Replace path with this text, whole or not at all. newline is what ends its lines on disk."""
    folder = os.path.dirname(path)
    if folder:
        os.makedirs(folder, exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=folder or ".", prefix=os.path.basename(path) + ".", suffix=".part")
    try:
        with open(fd, "w", encoding="utf-8", newline=newline) as fh:
            fh.write(text)
        move(tmp, path)
    finally:
        if os.path.exists(tmp):
            os.remove(tmp)


def move(old, new):
    """os.replace, waiting out Windows: a reader, a virus scanner or OneDrive can have either one open for a moment."""
    for wait in (0.1, 0.3, 1, 3, None):
        try:
            return os.replace(old, new)
        except PermissionError:
            if wait is None:
                raise
            time.sleep(wait)
