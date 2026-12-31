"""
How far a long step has got, for whoever is watching it.

A step that reads hundreds of pages says so a line at a time, "[progress] 37/412 Reading decklists". refresh keeps
everything a step prints in its log, and the Data page reads the newest of these lines for the step that's going
(sim/lab_data.py). On the phone, melee.gg's window shows the same: a page that has somewhere to show it (window.py's)
is told directly.
"""

import re
import time

PREFIX = "[progress]"
EVERY = 1.0  # seconds between lines in the log: the page looks every second or so, and the log is read by people too
_LINE = re.compile(rf"^{re.escape(PREFIX)} (\d+)/(\d+) ?(.*)$")
_last = {}  # what -> when its last line was printed


def tell(done, total, what, page=None):
    """done of total, what in a few words ("Reading decklists"). The last of a series always gets its line."""
    show = getattr(page, "show_progress", None)  # the phone's window has a bar for it. Playwright's page hasn't
    if show is not None:
        show(done, total, what)
    now = time.monotonic()
    if done >= total or now - _last.get(what, 0.0) >= EVERY:
        _last[what] = now
        print(f"{PREFIX} {done}/{total} {what}", flush=True)


def read(line):
    """(done, total, what) from a line tell() printed, else None."""
    m = _LINE.match(line.strip())
    return (int(m[1]), int(m[2]), m[3].strip()) if m else None
