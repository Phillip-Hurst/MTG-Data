"""Paging for melee.gg's DataTables POSTs, shared by discovery and the scraper.

melee sends the paging window in one of two shapes. The round endpoints use a
flat body (``start=0&length=25``). The tournament search endpoint, since its
2026 rebuild, nests it under ``variables`` and URL-encodes the brackets
(``variables%5Bstart%5D=0&variables%5Blength%5D=25``).

The old rewrite only knew the flat shape. On a nested body it matched nothing,
appended a flat ``&start=`` the server ignores, and got page 1 back every time:
1200 rows that were the same 25 events 48 times over, and nothing older than
the last eight days was ever discovered (found 2026-10-28). So the rewrite
handles both shapes, and the callers stop when a page adds nothing new.
"""

import re

# A start/length key in either shape, anchored to a parameter boundary so
# "draw_start" or "variables%5Bcolumns%5D%5B0%5D%5Bstart%5D" can't match.
_KEY = r"(?:variables(?:%5B|\[))?{name}(?:%5D|\])?"
_START_RE = re.compile(r"(^|&)(" + _KEY.format(name="start") + r")=-?\d*")
_LENGTH_RE = re.compile(r"(^|&)(" + _KEY.format(name="length") + r")=-?\d*")


def set_paging(body, start, length):
    """Return ``body`` with its paging window set to start/length.

    Rewrites the window wherever it lives, flat or nested. A body with no
    window gets a flat one appended. An empty body becomes a minimal one.
    """
    if not body:
        return f"draw=1&start={start}&length={length}"
    out, n_start = _START_RE.subn(lambda m: f"{m.group(1)}{m.group(2)}={start}", body)
    out, n_len = _LENGTH_RE.subn(lambda m: f"{m.group(1)}{m.group(2)}={length}", out)
    if not n_start:
        out += f"&start={start}"
    if not n_len:
        out += f"&length={length}"
    return out


def row_key(row, keys=("id", "ID", "Id", "TournamentId", "tournamentId")):
    """A stable identity for a row, used to notice a page that repeats.

    Falls back to the row's full repr when it carries none of the id keys, so
    two different rows are never mistaken for the same one. Pass keys=() for
    round data: every standings row in a round shares one RoundId.
    """
    if isinstance(row, dict):
        for k in keys:
            v = row.get(k)
            if v not in (None, ""):
                return f"{k}:{v}"
    return repr(row)
