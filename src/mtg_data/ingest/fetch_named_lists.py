"""
fetch-named-lists: the lists mtgtop8's editors have put a name to, to name everyone else's by.

    python mtg.py fetch-named-lists --format Standard
    python mtg.py fetch-named-lists --format Standard --minutes 2    stop asking after two minutes; the rest next time

MTGO publishes thousands of lists and names none of them. mtgtop8 has a page for each deck it knows, with up to 20 recent
lists its editors filed there. This keeps those, in mtgtop8_<format>_named.json, and analyze/pool.py names a list after
the ones closest to it. They vote on names and count toward nothing else: 20 lists of every deck says nothing about how
often any of them is played.

A list already on file isn't asked for again, so the first run takes a few minutes and later ones much less.
"""

import argparse
import datetime as dt
import html as _html
import os
import re
import sys
import time

from mtg_data.core import era, store
from mtg_data.core import events as event_index
from mtg_data.core.paths import ROOT_DIR, resolve_data_dir
from mtg_data.ingest import build_mtgtop8_baseline as mtgtop8

SOURCE = "mtgtop8 names"
ROW = re.compile(
    r"event\?e=(?P<e>\d+)&(?:amp;)?d=(?P<d>\d+)&(?:amp;)?f=\w+[^>]*>\s*(?P<label>[^<]+?)\s*</a>"
    r"(?P<rest>.*?)(?P<date>\d\d/\d\d/\d\d)\b", re.S | re.I)  # fmt: skip


def path(data_dir, fmt):
    return os.path.join(data_dir, f"mtgtop8_{fmt.lower().replace(' ', '-')}_named.json")


def rows(html):
    """[dict(d_id, label, player, event, date)] from a deck's page, newest first."""
    out, seen = [], set()
    for m in ROW.finditer(html):
        if m["d"] in seen:
            continue
        seen.add(m["d"])
        links = [_html.unescape(x.strip()) for x in re.findall(r"<a[^>]*>\s*([^<]*?)\s*</a>", m["rest"])]
        d, mo, y = m["date"].split("/")
        out.append(dict(d_id=m["d"], label=_html.unescape(m["label"]), player=links[0] if links else "",
                        event=links[1] if len(links) > 1 else "", date=f"20{y}-{mo}-{d}"))  # fmt: skip
    return out


def fetch(fmt, data_dir, since, keep=None, minutes=8.0, delay=0.7, get=mtgtop8.fetch, clock=time.monotonic, wait=time.sleep):
    """Bring the file up to date. Returns (ok, detail, lists on file)."""
    code, stop = mtgtop8.FORMAT_CODES.get(fmt), clock() + 60 * minutes
    if not code or code in mtgtop8.COMMANDER_CODES:
        return True, f"nothing to do: mtgtop8 names no decks in {fmt}", 0
    kept = store.read(path(data_dir, fmt), {}).get("lists", {})
    kept = {i: x for i, x in kept.items() if x["date"] >= (keep or since)}  # an older era's lists are named by its own
    _n, decks = mtgtop8.parse_metagame(get(f"{mtgtop8.BASE}/format?f={code}") or "")
    if not decks:
        return False, "mtgtop8's format page wouldn't load, or its layout has changed", len(kept)
    want, dead = {}, 0
    for a in decks:
        if clock() > stop:
            break
        wait(delay)
        page = get(a["href"])
        dead += not page
        want.update({r["d_id"]: r for r in rows(page or "") if r["date"] >= since})
    if not want:
        return False, f"none of mtgtop8's {len(decks)} deck pages gave a list", len(kept)
    for i, r in want.items():
        if i in kept:  # an editor can change a name
            kept[i]["label"] = r["label"]
    new = [r for i, r in want.items() if i not in kept]
    got = 0
    for r in new:
        if clock() > stop:
            break
        wait(delay)
        main = mtgtop8.parse_decklist(get(f"{mtgtop8.BASE}/mtgo?d={r['d_id']}") or "")["mainboard"]
        if sum(main.values()) >= 40:
            kept[r["d_id"]] = {**{k: r[k] for k in ("label", "player", "event", "date")}, "mainboard": main}
            got += 1
    store.write(path(data_dir, fmt), {"source": mtgtop8.BASE, "fetched": dt.date.today().isoformat(), "lists": kept})
    left = len(new) - got
    detail = f"{len(kept)} named lists of {len({x['label'] for x in kept.values()})} decks, {got} of them new"
    return True, detail + (f"; {left} more to ask for next time" if left else "") + (f"; {dead} page(s) wouldn't load" if dead else ""), len(kept)


def main(argv=None):
    ap = argparse.ArgumentParser(prog="mtg fetch-named-lists", description=__doc__.split("\n\n")[0])
    ap.add_argument("--format", default=os.environ.get("MTG_FORMAT", "Standard"))
    ap.add_argument("--since", help="YYYY-MM-DD: leave out lists played before this. Default: the start of the era")
    ap.add_argument("--minutes", type=float, default=8.0, help="stop asking after this long; the rest wait for the next run")
    a = ap.parse_args(argv)
    data = resolve_data_dir(a.format, ROOT_DIR)
    era.DATA_DIR = data
    since = a.since or era.resolve_era(a.format)["start_str"]
    ok, detail, n = fetch(a.format, data, since, None if a.since else min(era.boundaries(a.format) or [since]), a.minutes)
    event_index.note_status(data, SOURCE, ok, detail, found=n)
    print(f"{a.format}: {detail}")
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
