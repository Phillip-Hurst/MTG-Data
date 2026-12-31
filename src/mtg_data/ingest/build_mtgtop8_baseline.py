#!/usr/bin/env python3
"""
build_mtgtop8_baseline.py — seed a format's archetype baseline from mtgtop8.

Why this exists
---------------
On a fresh install the local pipeline has no archetype reference data, so
classify_decks.py has nothing to match a scraped MTGO list against and the
skill has no meta-share starting point. melee and MTGO can't be reached
without the browser scrapers, but mtgtop8 serves plain HTML that any HTTP
client can read. This script fetches the current metagame for a format from
mtgtop8 and writes:

  archetype_refs.json                          (in MTG_DATA_DIR)
      modal mainboard per archetype, the dictionary classify_decks.py matches
      MTGO lists against.

  baselines/meta_baseline_mtgtop8_<format>.json
      the meta-share snapshot: which archetypes, what share, sample size,
      the date it was pulled. The cross-reference point for "what's winning"
      before the user has scraped anything themselves.

It's meant to run once per format at setup time (setup_workspace.py calls it), and can
be re-run any time to refresh the baseline from the current mtgtop8 metagame.

Design notes
------------
- Standard library only. urllib does the fetching; mtgtop8 is server-rendered,
  so no browser is needed (unlike melee). Keeps the one-dependency story.
- The modal-mainboard aggregation is reused from classify_decks.build_ref_from_decks
  so card-name normalization stays identical across every reference builder.
  Do not reimplement it here.
- mtgtop8 groups several builds under one umbrella archetype ("Izzet Control"
  holds Izzet Lesson, Izzet Spellementals, ...). The deck-level label is the
  useful granularity and matches the vault's archetype names, so refs are keyed
  by the deck label, not the umbrella. The umbrella + share goes in the snapshot.
- Every fetch is wrapped and rate-limited. A failure on one archetype or one
  decklist degrades the result, it doesn't crash setup. With zero decklists
  parsed you still get the meta-share snapshot.

Usage
-----
  python mtg.py build-mtgtop8-baseline --format Standard
  python mtg.py build-mtgtop8-baseline --format Modern --max-archetypes 10 --decks-per-archetype 4
  python mtg.py build-mtgtop8-baseline --format Standard --dry-run --verbose
"""

import argparse
import html as _html
import json
import os
import re
import sys
import time
import urllib.request
from datetime import date

from mtg_data.classify import refs_store

# The one modal-aggregation and DFC normalization, shared with classify_decks
# so reference keys never diverge between builders.
from mtg_data.classify.classify_decks import build_ref_from_decks
from mtg_data.core import era as _era
from mtg_data.core.paths import default_data_dir
from mtg_data.ingest import build_card_pool
from mtg_data.quality import validate_events as ve

# Windows consoles default to cp1252 and choke on accented card/player names.
for _stream in (sys.stdout, sys.stderr):
    try:
        _stream.reconfigure(encoding="utf-8")
    except (AttributeError, ValueError):
        pass

DATA_DIR = default_data_dir()


# MTG format name -> mtgtop8 format code. Matches setup_workspace.py's KNOWN_FORMATS.
FORMAT_CODES = {
    "Standard": "ST",
    "Modern": "MO",
    "Pioneer": "PI",
    "Legacy": "LE",
    "Pauper": "PAU",
    "Vintage": "VI",
    "Premodern": "PREM",
    "Duel Commander": "EDH",
    "Commander": "cEDH",
}

# mtgtop8 metagame window per format. Omitted = the site's default (last two
# weeks for most formats). Duel Commander runs on far fewer events, so it reads
# "Last Major Events (3 Months)", meta=130, to get a usable sample. --meta
# overrides it for one run.
FORMAT_META = {
    "Duel Commander": "130",
    "Commander": "263",  # Last 2 Months. Its default for shares is every deck since 2010
}

# Commander formats name a deck by its command zone, list it as 99 + 1 with the
# commander under "Sideboard" in the text export, and load their meta list from
# a separate endpoint (parse_commander_metagame).
COMMANDER_CODES = {"EDH", "cEDH"}

BASE = "https://www.mtgtop8.com"
USER_AGENT = (
    "mtg-tournament-analysis baseline builder "
    "(personal, non-commercial; https://github.com/Phillip-Hurst/MTG-Data)"
)


def fetch(url, timeout=20, waits=(2, 8)):
    """GET a URL, return decoded text or None. mtgtop8 says ISO-8859-1 and serves Windows-1252.
    waits: seconds before each further go. Until 4.3.1 it was asked once, and one dropped connection lost the event."""
    req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
    for wait in (*waits, None):
        try:
            with urllib.request.urlopen(req, timeout=timeout) as resp:
                raw = resp.read()
            break
        except Exception as e:
            gone = getattr(e, "code", None) in (400, 404, 410)
            if wait is None or gone:
                print(f"  fetch failed: {url}\n    {e}")
                return None
            time.sleep(wait)
    for enc in ("utf-8", "cp1252", "iso-8859-1"):
        try:
            return raw.decode(enc)
        except UnicodeDecodeError:
            continue
    return raw.decode("utf-8", errors="replace")


def parse_metagame(html):
    """From a format page, return (sample_size, [archetype, ...]).

    Each archetype: {name, a_id, meta, f, share_pct, href}. Share is paired to
    each archetype link positionally: the percentage that follows the link in
    document order is that archetype's share. The group-header percentages
    (AGGRO 51%, CONTROL 42%) sit *before* their first archetype link, so they're
    never consumed as an archetype share.
    """
    sample = None
    m = re.search(r"(\d+)\s+decks", html)
    if m:
        sample = int(m.group(1))

    # Tokenize archetype links and percentages in document order.
    # mtgtop8 uses unquoted href attributes (href=archetype?a=...>), so
    # no closing " before >.
    # Percentage pattern requires at least one space before % so CSS values
    # like width:48% are not mistaken for archetype share values (which mtgtop8
    # renders as "20 %" with a space).
    token_re = re.compile(
        r'archetype\?a=(\d+)&(?:amp;)?meta=(\d+)&(?:amp;)?f=(\w+)[^>]*>([^<]+)</a>'
        r'|(\d+(?:\.\d+)?)\s+%'
    )

    archetypes = []
    pending = None  # the last archetype link still waiting for its percentage
    seen_ids = set()
    for t in token_re.finditer(html):
        if t.group(1):  # an archetype link
            a_id, meta, f, name = t.group(1), t.group(2), t.group(3), t.group(4).strip()
            pending = {
                "name": name,
                "a_id": a_id,
                "meta": meta,
                "f": f,
                "share_pct": None,
                "href": f"{BASE}/archetype?a={a_id}&meta={meta}&f={f}",
            }
        elif t.group(5) is not None and pending is not None:
            pending["share_pct"] = float(t.group(5))
            # The same archetype can be listed once; dedupe on (a_id) keeping first.
            if pending["a_id"] not in seen_ids:
                seen_ids.add(pending["a_id"])
                archetypes.append(pending)
            pending = None

    return sample, archetypes


def parse_commander_metagame(html):
    """Commander formats: return (sample_size, [archetype, ...]) like parse_metagame.

    mtgtop8 doesn't put the commander list in the format page. The page loads
    it from /cEDH_decks over XHR, and gives each commander's share in
    per-mille, not percent. So parse_metagame finds nothing there, and this
    reads the endpoint's HTML instead.
    """
    sample = None
    m = re.search(r"(\d+)\s+decks", html)
    if m:
        sample = int(m.group(1))
    row_re = re.compile(
        r'archetype\?a=(\d+)&(?:amp;)?meta=(\d+)&(?:amp;)?f=(\w+)[^>]*>([^<]+)</a>'
        r'.*?(\d+(?:\.\d+)?)\s*<span class=O14>&permil;',
        re.S,
    )
    out, seen = [], set()
    for a_id, meta, f, name, permille in row_re.findall(html):
        if a_id in seen:
            continue
        seen.add(a_id)
        out.append({
            "name": _html.unescape(name.strip()),
            "a_id": a_id, "meta": meta, "f": f,
            "share_pct": round(float(permille) / 10, 1),
            "href": f"{BASE}/archetype?a={a_id}&meta={meta}&f={f}",
        })
    return sample, out


def commander_meta_url(code, meta):
    return (f"{BASE}/cEDH_decks?f={code}&show=pop&cid=&meta={meta or ''}"
            "&gamerid1=&gamerid2=&cEDH_cp=1")


def parse_archetype_decks(html):
    """From an archetype page, return ordered unique [{d_id, label}].

    Rows look like: event?e=NNN&d=MMM&f=ST">Izzet Lesson</a>. The page is sorted
    newest-first, so order is preserved for "take the most recent K".
    """
    row_re = re.compile(
        r'event\?e=\d+&(?:amp;)?d=(\d+)&(?:amp;)?f=\w+[^>]*>\s*([^<]+?)\s*</a>',
        re.I,
    )
    decks, seen = [], set()
    for m in row_re.finditer(html):
        d_id, label = m.group(1), _html.unescape(m.group(2).strip())
        if d_id in seen:
            continue
        # Skip the metagame-breakdown archetype links (those are archetype?a=,
        # not event?e=&d=), already excluded by the pattern. Guard empty labels.
        if not label:
            continue
        seen.add(d_id)
        decks.append({"d_id": d_id, "label": label})
    return decks


def parse_decklist(text, keep_commanders=False):
    """Parse the mtgo plaintext export into {mainboard: {card: count}, sideboard: the same}.

    Lines are 'COUNT Cardname' until a 'Sideboard' line. DFC names arrive as
    'Front/Back'; front-face them so keys match MTGO-sourced refs (which use
    'Front // Back', front-faced the same way downstream).

    keep_commanders: in a commander export the "Sideboard" section is the
    command zone. Return it as {"commanders": [...]} alongside the mainboard.

    Until 4.2.0 the sideboard was read and thrown away, and the tools took mtgtop8 for a site that doesn't have them."""
    mainboard, sideboard = {}, {}
    commanders = []
    in_side = False
    for line in text.splitlines():
        line = line.strip()
        if not line:
            continue
        if line.lower() == "sideboard":
            in_side = True
            continue
        m = re.match(r"(\d+)\s+(.*)", line)
        if not m:
            continue
        if in_side and keep_commanders:
            commanders.append(m.group(2).strip())
            continue
        count = int(m.group(1))
        name = m.group(2).strip()
        # Normalize single-slash DFC to the front face and collapse to the
        # ' // ' form build_ref_from_decks expects.
        name = name.split("/")[0].strip()
        board = sideboard if in_side else mainboard
        board[name] = board.get(name, 0) + count
    out = {"mainboard": mainboard}
    if keep_commanders:
        out["commanders"] = commanders
    else:
        out["sideboard"] = sideboard
    return out


def build(fmt, max_archetypes, decks_per_archetype, delay, verbose, dry_run, meta=None):
    code = FORMAT_CODES.get(fmt)
    if not code:
        print(f"  No mtgtop8 format code for '{fmt}'. Known: {', '.join(FORMAT_CODES)}.")
        print("  Skipping baseline for this format.")
        return False

    print(f"  Fetching {fmt} metagame from mtgtop8 ...")
    meta = meta or FORMAT_META.get(fmt)
    url = f"{BASE}/format?f={code}" + (f"&meta={meta}" if meta else "")
    print(f"  {url}")
    html = fetch(url)
    if not html:
        print("  Could not reach mtgtop8. Baseline skipped (you can re-run later).")
        return False

    if code in COMMANDER_CODES:
        sample, archetypes = parse_commander_metagame(fetch(commander_meta_url(code, meta)) or "")
    else:
        sample, archetypes = parse_metagame(html)
    if not archetypes:
        print("  Parsed no archetypes from the metagame page. mtgtop8's layout may "
              "have changed — please open an issue. Baseline skipped.")
        return False

    archetypes.sort(key=lambda a: a["share_pct"] or 0, reverse=True)
    chosen = archetypes[:max_archetypes]
    print(f"  Found {len(archetypes)} archetypes ({sample or '?'} decks). "
          f"Pulling lists for the top {len(chosen)}.")

    refs = {}                 # deck label -> list of {mainboard}
    label_meta = {}           # deck label -> umbrella archetype name
    for arch in chosen:
        if verbose:
            print(f"    {arch['name']:24s} {arch['share_pct']}%")
        page = fetch(arch["href"])
        time.sleep(delay)
        if not page:
            continue
        decks = parse_archetype_decks(page)[:decks_per_archetype]
        for d in decks:
            dl = fetch(f"{BASE}/mtgo?d={d['d_id']}")
            time.sleep(delay)
            if not dl:
                continue
            parsed = parse_decklist(dl, keep_commanders=code in COMMANDER_CODES)
            if not parsed["mainboard"]:
                continue
            refs.setdefault(d["label"], []).append(parsed)
            label_meta.setdefault(d["label"], arch["name"])

    # Build modal refs per deck label (reusing the shared aggregator).
    archetype_refs = {}
    for label, decks in refs.items():
        mainboard = build_ref_from_decks(decks)
        if not mainboard:
            continue
        archetype_refs[label] = refs_store.make_entry(
            mainboard,
            notes=f"Baseline from mtgtop8 ({label_meta.get(label, '?')} umbrella), "
                  f"{len(decks)} list(s), {date.today().isoformat()}",
            decks=len(decks),
            source="mtgtop8",
        )

    snapshot = {
        "source": "mtgtop8.com",
        "fetched": date.today().isoformat(),
        "format": fmt,
        "sample_size": sample,
        "mtgtop8_url": url,
        "mtgtop8_meta": meta,
        "umbrella_archetypes": [
            {"name": a["name"], "share_pct": a["share_pct"]} for a in archetypes
        ],
        "labels_sampled": {
            label: {"decks": len(decks), "umbrella": label_meta.get(label)}
            for label, decks in refs.items()
        },
        "note": "Meta-share baseline pulled from mtgtop8 at setup. Re-run "
                "build_mtgtop8_baseline.py to refresh. mtgtop8 data is © Wizards "
                "of the Coast; stored locally for personal, non-commercial analysis.",
    }

    print(f"  Built refs for {len(archetype_refs)} deck labels "
          f"from {sum(len(v) for v in refs.values())} lists.")

    if dry_run:
        print("  --dry-run: nothing written.")
        if verbose:
            print(json.dumps(snapshot, indent=2, ensure_ascii=False)[:2000])
        return True

    _write_refs(archetype_refs, fmt)
    _write_snapshot(snapshot, fmt)
    return True


def _era_guard(fmt):
    """
    (pool, banned) for the current era, or (None, set()) when unavailable.

    mtgtop8's "last 2 weeks" window is not era-aware. Run this the morning
    after a B&R and half the decks it returns are built around a card that is
    no longer legal, which then becomes a reference that live decks get matched
    against. It happened to be clean on 2026-08-29 only because the ban was 19
    days earlier — luck, not a guarantee.
    """
    try:
        e = _era.resolve_era(fmt=fmt)
        pool, _meta = build_card_pool.load_pool(fmt, DATA_DIR)
        return pool, ve.banned_as_of(fmt, e.get("start"))
    except Exception as exc:
        # Building without the guard lets off-format and banned decks into the
        # references. That used to happen silently; now it says so.
        print(f"WARNING: era guard unavailable ({exc}). References built on this "
              "run are not filtered for format or bans.", file=sys.stderr)
        return None, set()


def _ref_belongs(ref, pool, banned):
    names = {str(c).strip().lower() for c in (ref.get("mainboard") or {})}
    if not names:
        return False, "empty mainboard"
    hits = names & banned
    if hits:
        return False, "banned: " + ", ".join(sorted(hits))
    if pool is None:
        return True, ""
    illegal = names - pool
    if len(illegal) / len(names) > 0.05:
        return False, f"{len(illegal)}/{len(names)} off-format"
    return True, ""


def _write_refs(new_refs, fmt="Standard"):
    """Merge into archetype_refs.json without clobbering existing entries.

    Anything from another era or another format is dropped before it can
    become something live decks are classified against.
    """
    pool, banned = _era_guard(fmt)
    if pool is None:
        print("  NOTE: no card pool on file, so off-format references can't be "
              "filtered. Run python mtg.py build-card-pool.")
    kept, rejected = {}, []
    for label, ref in new_refs.items():
        ok, why = _ref_belongs(ref, pool, banned)
        (kept.__setitem__(label, ref) if ok else rejected.append((label, why)))
    if rejected:
        print(f"  Rejected {len(rejected)} reference(s) that don't belong in this era:")
        for label, why in rejected[:8]:
            print(f"    {label} — {why}")
    new_refs = kept

    # Merge through the shared store. The old rule here was "add only if the
    # label is missing", which meant a 3-deck mtgtop8 seed outranked a 40-deck
    # local rebuild forever. refs_store compares deck counts instead, so a seed
    # fills a gap and then gets superseded the moment local data beats it.
    os.makedirs(DATA_DIR, exist_ok=True)
    path = os.path.join(DATA_DIR, "archetype_refs.json")
    refs_store.save(path, new_refs, source="mtgtop8")
    print(f"  -> {path}")


def _write_snapshot(snapshot, fmt):
    bdir = os.path.join(DATA_DIR, "baselines")
    os.makedirs(bdir, exist_ok=True)
    slug = re.sub(r"[^a-z0-9]+", "-", fmt.lower()).strip("-")
    path = os.path.join(bdir, f"meta_baseline_mtgtop8_{slug}.json")
    with open(path, "w", encoding="utf-8") as f:
        json.dump(snapshot, f, indent=2, ensure_ascii=False)
    print(f"  meta snapshot -> {path}")


def main():
    p = argparse.ArgumentParser(description="Seed a format's archetype baseline from mtgtop8.")
    p.add_argument("--format", default=os.environ.get("MTG_FORMAT", "Standard"),
                   help="MTG format name (Standard, Modern, ...). Default: Standard or $MTG_FORMAT.")
    p.add_argument("--max-archetypes", type=int, default=12,
                   help="How many top archetypes to pull lists for (default 12).")
    p.add_argument("--decks-per-archetype", type=int, default=4,
                   help="Lists to sample per archetype for the modal build (default 4).")
    p.add_argument("--delay", type=float, default=0.7,
                   help="Seconds between requests, to be polite to mtgtop8 (default 0.7).")
    p.add_argument("--meta", default=None,
                   help="mtgtop8 metagame window id. Default per format "
                        "(Duel Commander: 130, last major events, 3 months).")
    p.add_argument("--verbose", action="store_true")
    p.add_argument("--dry-run", action="store_true", help="Fetch and parse, but write nothing.")
    args = p.parse_args()

    print(f"mtgtop8 baseline — {args.format}")
    ok = build(args.format, args.max_archetypes, args.decks_per_archetype,
               args.delay, args.verbose, args.dry_run, meta=args.meta)
    sys.exit(0 if ok else 1)


if __name__ == "__main__":
    main()
