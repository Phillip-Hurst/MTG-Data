#!/usr/bin/env python3
"""
check_dc_banlist.py - hold config/bans.json to the Duel Commander committee's
published list, and check scraped decks against it.

Duel Commander's ban list belongs to the DC committee, not Wizards, and it
lives at https://www.duelcommander.org/banlist/. It has three kinds of ban
that a 60-card format doesn't:

  banned in deck         can't be in the 99 or the command zone
  banned as commander    legal in the 99, never in the command zone
  banned as companion    legal anywhere except as a companion

config/bans.json carries all three on the newest "Duel Commander" entry
("banned", "banned_as_commander", "banned_as_companion"). The committee
reviews the list every two months, so this compares the live page to that
entry and says exactly what moved. It never edits bans.json: that file is
reviewed like code, and an announcement needs a dated entry with its reason.

With --audit it also reads the format's scraped decks (mtgtop8 events and the
MTGO stores) and lists any deck running a deck-banned card, or a
banned-as-commander card in its command zone.

Usage
  python mtg.py check-dc-banlist             compare the site to bans.json
  python mtg.py check-dc-banlist --audit     ...and check the scraped decks

Exit codes: 0 the list matches (and the audit is clean), 1 the page couldn't
be fetched or parsed, 2 something differs or a deck breaks the list.
"""
import argparse
import glob
import html as _html
import json
import os
import re
import sys
import urllib.request

from mtg_data.core import era as _era
from mtg_data.core.paths import resolve_data_dir

URL = "https://www.duelcommander.org/banlist/"
FORMAT = "Duel Commander"
UA = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
      "(KHTML, like Gecko) Chrome/124.0.0.0 Safari/537.36")

# The page's grid ids, and the bans.json key each one is held against.
GRIDS = {
    "banned-cards": "banned",
    "offensive-cards": "banned",
    "banned-commanders": "banned_as_commander",
    "banned-companions": "banned_as_companion",
}


def fetch(url=URL, timeout=30):
    try:
        req = urllib.request.Request(url, headers={"User-Agent": UA})
        with urllib.request.urlopen(req, timeout=timeout) as r:
            return r.read().decode("utf-8", errors="replace")
    except Exception as e:
        print(f"  could not fetch {url}: {e}", file=sys.stderr)
        return None


def parse_banlist(page):
    """{grid_id: [card, ...], "last_updated": str|None} from the banlist page."""
    out = {}
    for gid in list(GRIDS) + ["unbanned-cards"]:
        i = page.find(f'id="{gid}"')
        if i < 0:
            out[gid] = None
            continue
        j = page.find("</section>", i)
        seg = page[i:j if j > 0 else None]
        out[gid] = [_html.unescape(n).strip() for n in
                    re.findall(r'class="ban-item[^"]*"[^>]*data-card-name="([^"]+)"', seg)]
    m = re.search(r"Last Updated:</strong>\s*([^<]+)<", page)
    out["last_updated"] = m.group(1).strip() if m else None
    return out


def config_entry():
    """The newest Duel Commander entry in bans.json that carries the full list."""
    for _dt, ann in _era.load_bans(FORMAT):
        if "banned_as_commander" in ann:
            return ann
    return None


def _norm(names):
    return {n.strip().lower() for n in names}


def compare(site, entry):
    """[(key, missing_from_config, extra_in_config), ...] for keys that differ."""
    diffs = []
    for key in sorted(set(GRIDS.values())):
        live = set()
        for gid, k in GRIDS.items():
            if k == key:
                live |= set(site.get(gid) or [])
        have = set(entry.get(key, [])) if entry else set()
        missing = sorted(n for n in live if n.lower() not in _norm(have))
        extra = sorted(n for n in have if n.lower() not in _norm(live))
        if missing or extra:
            diffs.append((key, missing, extra))
    return diffs


def _front(name):
    return name.split(" // ")[0].strip().lower()


def audit_decks(data_dir, entry):
    """Decks that break the list: [(source, event, date, player, why), ...], and a count."""
    deck_ban = {_front(n) for n in entry.get("banned", [])}
    cmd_ban = {_front(n) for n in entry.get("banned_as_commander", [])}
    hits, n = [], 0
    stores = (glob.glob(os.path.join(data_dir, "mtgtop8_*_events.json"))
              + glob.glob(os.path.join(data_dir, "mtgo_*duel_commander*_latest.json")))
    unreadable = []
    for path in stores:
        try:
            with open(path, encoding="utf-8") as f:
                events = json.load(f)
        except (OSError, ValueError) as e:
            unreadable.append((path, str(e)))
            continue
        for ev in events:
            for d in ev.get("decks", []):
                n += 1
                cards = {_front(c) for c in (d.get("mainboard") or {})}
                cz = {_front(c) for c in d.get("commanders", [])}
                why = sorted(cards & deck_ban) + sorted(f"{c} (as commander)" for c in cz & cmd_ban)
                why += sorted(cz & deck_ban)
                if why:
                    hits.append((os.path.basename(path), ev.get("name"), ev.get("date"),
                                 d.get("player"), why))
    return hits, n, stores, unreadable


def main():
    ap = argparse.ArgumentParser(description="Compare config/bans.json to duelcommander.org/banlist.")
    ap.add_argument("--format", default=FORMAT,
                    help="accepted so the scrape script can pass it; must be Duel Commander")
    ap.add_argument("--audit", action="store_true",
                    help="also check the scraped Duel Commander decks against the list")
    args = ap.parse_args()
    if args.format.strip().lower() != FORMAT.lower():
        print(f"  check-dc-banlist only knows {FORMAT}, not {args.format!r}.", file=sys.stderr)
        return 1

    page = fetch()
    if not page:
        return 1
    site = parse_banlist(page)
    empty = [g for g in GRIDS if not site.get(g)]
    if empty:
        print(f"  Parsed nothing from: {', '.join(empty)}. The page layout may have "
              "changed; nothing was compared.", file=sys.stderr)
        return 1
    print(f"duelcommander.org banlist, last updated {site['last_updated'] or '?'}: "
          f"{len(site['banned-cards'])} banned in deck, {len(site['offensive-cards'])} "
          f"for content, {len(site['banned-commanders'])} as commander, "
          f"{len(site['banned-companions'])} as companion")
    if site.get("unbanned-cards"):
        print(f"  recently unbanned: {', '.join(site['unbanned-cards'])}")

    entry = config_entry()
    status = 0
    if entry is None:
        print("  bans.json has no Duel Commander entry with a full list. Add one.")
        return 2
    print(f"bans.json Duel Commander entry effective {entry.get('effective')}")
    diffs = compare(site, entry)
    if diffs:
        status = 2
        print("  The published list has moved. Add a dated entry to config/bans.json:")
        for key, missing, extra in diffs:
            if missing:
                print(f"    {key}: on the site, not in bans.json: {', '.join(missing)}")
            if extra:
                print(f"    {key}: in bans.json, not on the site: {', '.join(extra)}")
    else:
        print("  bans.json matches the published list.")

    if args.audit:
        data_dir = resolve_data_dir(FORMAT)
        hits, n, stores, unreadable = audit_decks(data_dir, entry)
        print(f"\nAudit: {n} deck(s) in {len(stores)} store(s) under {data_dir}")
        for path, err in unreadable:
            print(f"  ! unreadable: {path}: {err}")
        if not stores or unreadable:
            status = max(status, 1 if not stores else 2)
        for src, ev, date, player, why in hits:
            print(f"  {date}  {ev}  {player}: {', '.join(why)}  [{src}]")
        if hits:
            status = 2
            print(f"  {len(hits)} deck(s) break the current list. A deck from before a "
                  "ban was legal when it was played; check the date against the entry.")
        elif stores:
            print("  No deck breaks the current list.")
    return status


if __name__ == "__main__":
    sys.exit(main())
