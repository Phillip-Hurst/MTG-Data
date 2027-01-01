#!/usr/bin/env python3
"""
validate_events.py — check every scraped event actually belongs in this pool.

The 2026-08-27 failure
----------------------
fetch_melee.py logged "Window start: 2026-08-10 — post-ban" and then scraped
Sydney Standard Spectacular 100K (660 matches, pre-ban) and NRG Series $10k
Team Trios (184 matches, Modern). Both landed in melee_standard_all_*.csv,
build_baseline.py averaged them in, and the weekly snapshot reported Izzet
Prowess at 6.8% in a note headed "post-ban era" — 17 days after Stormchaser's
Talent was banned.

The scraper trusted melee's tournament index. This script trusts the cards.

Two tests, both run against the cached decklists rather than deck names,
because "Dimir Midrange" is a real deck in three different formats:

  format purity — what share of an event's decks are built entirely from
                  cards legal in the target format (card_pool_<fmt>.json)
  era purity    — what share contain a card banned as of the window start

Verdicts
--------
  ok            passes both tests
  off-format    too few decks are legal in the target format
  pre-era       played before the window start, or too many decks run cards
                banned at it
  variant       a variant format on the same card pool (Artisan, Pauper,
                Brawl, or an event where nobody plays a rare) — the cards
                pass, the metagame isn't this one
  seat          mixed-format event, but a clean single-format seat exists
                inside it and per-player results are published, so that
                seat's matches are kept and the rest dropped
  unverified    not enough cached decklists to judge — kept, but flagged

Effect
------
Writes event_quarantine.json, then hands the verdicts to combine_events, which
rebuilds melee_<fmt>_all_pairings.csv and melee_<fmt>_all_standings.csv from
the per-event files with those verdicts applied. The combined files are
derived: they are never filtered in place, so a bad run is repaired by the next
rebuild instead of compounding. The previous copies are kept as
*.pre-rebuild.csv and the resulting pool is described in
melee_<fmt>_all_coverage.json.

Nothing is deleted; a quarantined event's own per-event CSVs stay on disk under
*.quarantined.csv so a verdict can be reviewed and overridden.

Usage
-----
    python mtg.py validate-events                  # validate and rewrite
    python mtg.py validate-events --dry-run        # report only
    python mtg.py validate-events --since 2026-08-10
    python mtg.py validate-events --allow 437430   # force-keep an event

Exit codes: 0 clean, 2 something was quarantined, 1 could not run.
"""
import argparse
import csv
import glob
import json
import os
import re
import shutil
import sys
from datetime import datetime

from mtg_data.core import cardnames, store
from mtg_data.core import era as mtg_era
from mtg_data.core import events as event_index
from mtg_data.core.paths import ROOT_DIR, load_config, mtgo_files, resolve_data_dir
from mtg_data.ingest import build_card_pool
from mtg_data.quality import combine_events

# A deck counts as legal if this share of its distinct mainboard cards sit in
# the format's card pool. Not 100%: melee decklists carry the odd typo, and a
# brand-new set can land on melee a day before Scryfall's legality flips.
DECK_LEGAL_THRESHOLD = 0.95
# An event is off-format if fewer than this share of its cached decks are legal.
EVENT_LEGAL_THRESHOLD = 0.50
# An event is pre-era if at least this share of its cached decks run a card
# banned as of the window start. One stale list is a player error; a tenth of
# the field is the wrong tournament.
EVENT_BANNED_THRESHOLD = 0.10
# Below this many cached decklists there isn't enough evidence to judge.
MIN_DECKS_TO_JUDGE = 5
# A salvageable seat needs at least this many clean decks to be worth keeping.
MIN_SEAT_DECKS = 8
# Commons and uncommons only: at most this share of the event's decks play a rare. Every real deck plays rares, if only
# its lands.
RARE_DECK_FLOOR = 0.10

EVENT_CSV_RE = re.compile(r"^melee_(?:[a-z0-9-]+_)?(\d+)_(pairings|standings)\.csv$", re.IGNORECASE)

# melee.gg's own demo and QA tournaments show up in the public index with real
# pairings. They are not tournaments. "Melee Mobile build 40 test" landed in the
# 2026-08-27 Standard pool.
#
# "How it works" used to be on this list. It was never an event name: it is the
# first heading of every SCG CON event description, and the scraper took the
# first h1 as the name. Matching it here quarantined every SCG CON RCQ since
# August as a demo, the 2026-10-23..25 Hartford RCQs included. A description
# heading in the name column now means "rescrape this", and the event is judged
# on its cards like any other.
DEMO_EVENT_RE = re.compile(
    r"melee mobile|build \d+ test|\bsandbox\b|\bdemo\b|\btest event\b|"
    r"^enjoy yourself|^startuem",
    re.IGNORECASE,
)

# Description headings that the pre-2.0.1 scraper saved in place of the name.
HEADING_NAME_RE = re.compile(
    r"^(how it works|event details|description|registration|decklists?|pairings|"
    r"matches|eligibility|prizes?|schedule|rules)$|event structure$",
    re.IGNORECASE,
)

# Variant formats built on the same card pool. Every card in a Standard Artisan
# deck is Standard-legal, so the card test passes them, but a commons-and-
# uncommons field is not the Standard metagame. After the 2026-08-27 cleanup,
# "Welcome to the Standard Artisan Cup" was the single largest surviving event
# at 16% of the pool, which would have skewed every share in the snapshot.
# "Planar" alone is not one: the Mont Planar Championship (2026-11-21, 71 players) is ordinary Standard.
VARIANT_EVENT_RE = re.compile(
    r"\bartisan\b|\bpauper\b|\bpeasant\b|\bsingleton\b|\bbrawl\b|\bplanar standard\b|"
    r"\bbudget\b|\bblock\b|\bpandemonium\b|\bpre-?release\b",
    re.IGNORECASE,
)
COMMONS_ONLY = {"pauper"}  # formats where nobody playing a rare is how it's meant to be


def names_a_variant(name, fmt):
    """Does an event's name say it's some other format on these cards? This format's own name doesn't: until 2026-12-31
    "Pauper" in a name put 12 of Pauper's 13 paper events out of Pauper."""
    return bool(VARIANT_EVENT_RE.search(re.sub(rf"\b{re.escape(fmt)}\b", " ", name or "", flags=re.IGNORECASE)))


def load_deck_cache(data_dir):
    for cand in (os.path.join(data_dir, "melee_deck_cache.json"),
                 os.path.join(ROOT_DIR, "melee_deck_cache.json")):
        if os.path.isfile(cand):
            try:
                with open(cand, encoding="utf-8") as f:
                    return json.load(f)
            except (OSError, ValueError):
                pass
    return {}


def banned_as_of(fmt, cutoff_dt):
    """Every card banned in this format at the window start: the announcements up to it, played oldest first, so a card
    that was banned and then let back in is in. Until 4.1.0 unbans were ignored, and Duel Commander's Uro decks were
    turned away for a month after Uro came back.

    mtg_era.load_bans returns (datetime, announcement) pairs, newest first.
    """
    banned = set()
    for eff, ann in reversed(mtg_era.load_bans(fmt)):
        if cutoff_dt and eff > cutoff_dt:
            continue
        banned |= {str(card).strip().lower() for card in ann.get("banned") or []}
        banned -= {str(card).strip().lower() for card in ann.get("unbanned") or []}
    return banned


def deck_names(entry):
    """Distinct lowercase card names in a cached decklist's mainboard."""
    mb = entry.get("mainboard") or {}
    if isinstance(mb, dict):
        names = list(mb.keys())
    else:
        names = list(mb)
    return {cardnames.paper(str(n).strip()).lower() for n in names if str(n).strip()}


def judge_deck(cards, pool, banned):
    """Return (is_legal, runs_banned_card, offending_cards)."""
    if not cards:
        return None, False, []
    hits = sorted(cards & banned)
    if pool is None:
        return None, bool(hits), hits
    off = sorted(cards - pool)
    legal_share = 1.0 - (len(off) / len(cards))
    return legal_share >= DECK_LEGAL_THRESHOLD, bool(hits), (hits or off[:6])


def event_players(pairings_rows):
    """player -> decklist url, from an event's pairing rows."""
    out = {}
    for r in pairings_rows:
        for who, url_key in (("player1", "player1_deck_url"), ("player2", "player2_deck_url")):
            name = (r.get(who) or "").strip()
            url = (r.get(url_key) or "").strip()
            if name and url:
                out.setdefault(name, url)
    return out


def has_individual_results(pairings_rows):
    """
    True when the event publishes per-player match results.

    A team event that only reports the team's result is unusable: there's no
    way to know which seat won. One that reports each seat's own match can be
    split back apart.
    """
    return any((r.get("winner") or "").strip() and (r.get("player2") or "").strip()
               for r in pairings_rows)


def validate_event(tid, name, pairings_rows, cache, pool, banned, date=None, cutoff=None, rares=None, fmt="Standard"):
    """One event's verdict. date: when it was played, from the event index. rares: names printed at rare or mythic in
    this pool; None or empty when the pool file predates 4.0.0, and the test is skipped."""
    rares = None if fmt.lower() in COMMONS_ONLY else rares
    players = event_players(pairings_rows)
    legal, illegal, banned_players, unknown = [], [], [], []
    with_rares = 0
    samples = {}
    for player, url in players.items():
        entry = cache.get(url)
        if not entry:
            unknown.append(player)
            continue
        cards = deck_names(entry)
        is_legal, runs_banned, offenders = judge_deck(cards, pool, banned)
        if is_legal is None and pool is not None or not cards:
            unknown.append(player)
            continue
        if is_legal is None:
            # No card pool cached: legality can't be judged, bans still can.
            # Until 2.0.0 these decks went to `unknown`, so with no pool the
            # ban test never saw a single deck and a pre-ban event passed as
            # unverified while the console said it had fallen back to the ban
            # test. Count the deck as format-legal so the ban test runs.
            is_legal = True
        with_rares += bool(rares) and any(c.lower() in rares for c in cards)
        if runs_banned:
            banned_players.append(player)
        (legal if is_legal else illegal).append(player)
        if offenders and len(samples) < 8:
            samples[player] = offenders

    judged = len(legal) + len(illegal)
    rec = {
        "tournament_id": tid,
        "tournament_name": name,
        "players": len(players),
        "decks_cached": judged,
        "legal_decks": len(legal),
        "illegal_decks": len(illegal),
        "banned_card_decks": len(banned_players),
        "sample_offenders": samples,
    }

    if HEADING_NAME_RE.search((name or "").strip()):
        # Not evidence of anything about the event. Flag it so the report
        # says to rescrape, and judge the event on its decks below.
        rec["name_is_heading"] = True

    if DEMO_EVENT_RE.search(name or ""):
        rec["verdict"] = "off-format"
        rec["reason"] = "melee demo or QA event, not a real tournament"
        return rec

    if names_a_variant(name, fmt):
        rec["verdict"] = "variant"
        rec["reason"] = ("variant format built on the same card pool (Artisan, Pauper, "
                         "Brawl and friends) — legal cards, but not this format's metagame")
        return rec

    if date:
        rec["date"] = date
    if date and cutoff and date < cutoff.strftime("%Y-%m-%d"):
        # The cards can't always tell: a deck with nothing banned in it and nothing new in it is legal on both sides.
        rec["verdict"] = "pre-era"
        rec["by_date"] = True
        rec["reason"] = f"played {date}, before the era opened on {cutoff.strftime('%Y-%m-%d')}"
        return rec

    if rares and judged >= MIN_DECKS_TO_JUDGE and with_rares <= RARE_DECK_FLOOR * judged:
        rec["verdict"] = "variant"
        rec["reason"] = (f"{judged - with_rares} of {judged} decks play no rare or mythic: a commons-and-uncommons "
                         "event, whatever its name says")
        return rec

    if judged < MIN_DECKS_TO_JUDGE:
        rec["verdict"] = "unverified"
        rec["reason"] = (f"only {judged} decklists cached, need {MIN_DECKS_TO_JUDGE}. "
                         "Kept, but do not treat as confirmed.")
        return rec

    legal_share = len(legal) / judged
    banned_share = len(banned_players) / judged
    rec["legal_share"] = round(legal_share, 3)
    rec["banned_share"] = round(banned_share, 3)

    if legal_share < EVENT_LEGAL_THRESHOLD:
        # Mixed-format or wrong-format. Can a clean seat be salvaged?
        if len(legal) >= MIN_SEAT_DECKS and has_individual_results(pairings_rows):
            rec["verdict"] = "seat"
            rec["keep_players"] = sorted(legal)
            rec["reason"] = (f"{len(legal)} of {judged} decks are {pool and 'in-format' or 'clean'}; "
                             "per-player results are published, so that seat is kept and "
                             "the rest of the event dropped.")
        else:
            rec["verdict"] = "off-format"
            why = (f"only {legal_share:.0%} of decks are legal in this format")
            if len(legal) >= MIN_SEAT_DECKS:
                why += ", and no per-player results to split seats apart"
            elif has_individual_results(pairings_rows):
                why += f", and the in-format seat is only {len(legal)} decks"
            rec["reason"] = why
        return rec

    if banned_share >= EVENT_BANNED_THRESHOLD:
        rec["verdict"] = "pre-era"
        rec["reason"] = (f"{banned_share:.0%} of decks run a card banned as of the window start "
                         "— this event predates the current era")
        return rec

    rec["verdict"] = "ok"
    return rec


UNREADABLE = []


def read_csv(path):
    """
    Read a CSV, recording anything that couldn't be opened.

    A file that can't be read must not be mistaken for a file with nothing
    wrong in it. OneDrive placeholders and locked files both surface as OSError
    here, and silently returning [] would let an unjudged event keep its
    per-event CSV visible to the matchup matrix.
    """
    try:
        with open(path, newline="", encoding="utf-8") as f:
            return list(csv.DictReader(f))
    except FileNotFoundError:
        # Absent is not unreadable: before the first rebuild there is no
        # combined file yet. Since unreadable now fails the run, the two can't
        # share a branch.
        return []
    except OSError as e:
        UNREADABLE.append((os.path.basename(path), str(e)))
        return []


def discover_events(data_dir, fmt):
    """
    tournament_id -> list of pairing rows, from every source on disk.

    Both sources have to be read, because two different consumers read two
    different files: build_baseline.py reads the combined CSV, while
    matchup_matrix.py and winrate_analysis.py glob the per-event CSVs and
    explicitly skip the combined one.

    Reading only the combined file also makes validation non-idempotent. After
    the first clean pass the bad events are gone from it, so a second run sees
    nothing wrong and never renames the per-event files — leaving a quarantined
    event invisible to the snapshot and fully visible to the matchup matrix.
    Already-quarantined files are included too, so a verdict that reverses can
    put them back.
    """
    events = {}

    def absorb(rows):
        for r in rows:
            tid = (r.get("tournament_id") or "").strip()
            if tid:
                events.setdefault(tid, []).append(r)

    absorb(read_csv(combine_events.combined_path(data_dir, fmt, "pairings")))

    for path in sorted(glob.glob(os.path.join(data_dir, "melee_*.csv"))):
        base = os.path.basename(path)
        if "_all_" in base or base.endswith(".raw.csv"):
            continue
        stem = base[:-len(".quarantined.csv")] + ".csv" if base.endswith(".quarantined.csv") else base
        m = EVENT_CSV_RE.match(stem)
        if not m or m.group(2).lower() != "pairings":
            continue
        tid = m.group(1)
        if tid in events:
            continue  # already have this event's rows from the combined file
        absorb(read_csv(path))

    return events


def quarantine_event_files(data_dir, fmt, verdicts, dry_run=False):
    """
    Hide quarantined events from the per-event glob, and unhide ones that pass.

    Cleaning the combined CSVs used not to be enough. matchup_matrix.py,
    winrate_analysis.py and update_archetypes.py each globbed
    `melee_*_pairings.csv` and skipped `_all_pairings.csv`, so they read the
    per-event files directly and a quarantined event stayed invisible to the
    snapshot and fully visible to the matchup matrix.

    Since 2026-09-08 all three read the pool through combine_events, which
    applies the verdicts itself, so the rename is no longer the only thing
    keeping a bad event out. It is kept because it makes the state visible on
    disk: a file named `.quarantined.csv` says what happened to it without
    anyone having to open the JSON.

    Renaming to `*.quarantined.csv` takes them out of that glob (the pattern
    requires the name to end `_pairings.csv`) without deleting anything.
    """
    drop = {v["tournament_id"] for v in verdicts
            if v["verdict"] in ("off-format", "pre-era", "variant")}
    keep = {v["tournament_id"] for v in verdicts
            if v["verdict"] in ("ok", "seat", "unverified")}
    hidden, restored = [], []

    for path in glob.glob(os.path.join(data_dir, "melee_*.csv")):
        base = os.path.basename(path)
        if "_all_" in base:
            continue
        quarantined = base.endswith(".quarantined.csv")
        stem = base[:-len(".quarantined.csv")] + ".csv" if quarantined else base
        m = EVENT_CSV_RE.match(stem)
        if not m:
            continue
        tid = m.group(1)

        if tid in drop and not quarantined:
            target = path[:-len(".csv")] + ".quarantined.csv"
            if not dry_run:
                try:
                    os.replace(path, target)
                except OSError:
                    continue
            hidden.append(base)
        elif tid in keep and quarantined:
            # A verdict changed (--allow, a corrected era, a refreshed pool).
            target = os.path.join(data_dir, stem)
            if not dry_run:
                try:
                    os.replace(path, target)
                except OSError:
                    continue
            restored.append(base)

    return hidden, restored


def rewrite_combined(data_dir, fmt, verdicts, dry_run=False):
    """
    Rebuild the combined CSVs from the per-event files, verdicts applied.

    Delegates to combine_events, which is now the only writer of these files.

    This used to read the combined CSV, filter it, and write it back over
    itself, so every run filtered an already-filtered file. Rows could leave
    and could never come back: melee_standard_all_standings.csv went 553 rows
    in August to 312 to 241 while 27 per-event files sat on disk. The .raw.csv
    backup was guarded by `if not os.path.isfile(raw)`, so it froze on the
    first run and was 11 days stale by 2026-09-08.

    Two other scripts rebuilt the same files from the per-event glob with no
    verdict filter, so which rows a consumer saw depended on run order while
    the quarantine file stayed dated, in-era and post-scrape either way. All
    three now go through combine_events.rebuild_all.
    """
    verdict_map = {str(v.get("tournament_id") or "").strip(): v
                   for v in verdicts if v.get("tournament_id")}
    summaries = combine_events.rebuild_all(data_dir, fmt, verdicts=verdict_map,
                                           dry_run=dry_run, quiet=True)
    summary = {}
    for kind in ("pairings", "standings"):
        s = summaries[kind]
        # "before" is what the per-event files offered this run, not what the
        # file happened to hold last time. That makes the removed count mean
        # the same thing on every run.
        summary[kind] = {
            "before": s["rows_available"],
            "after": s["rows"],
            "removed": s["rows_dropped_by_verdict"] + s["rows_seat_trimmed"],
            "events_in_folder": s["events_in"],
            "events_kept": s["events_kept"],
            "dropped_by_verdict": s["dropped_by_verdict"],
            "unjudged_events": sorted(s["unjudged_events"]),
            "previous_rows": s["previous_rows"],
        }
        for name, err in s["unreadable_files"]:
            if (name, err) not in UNREADABLE:
                UNREADABLE.append((name, err))
    return summary


# ── source caches ─────────────────────────────────────────────────────────────
#
# The CSVs are not the only thing an analysis reads, and for a long time they
# were the only thing this script cleaned.
#
# Found 2026-08-30, and it is the same shape as every other data bug here: every
# consumer reads its own file, so cleaning one cleans one. The era split shipped
# on 2026-08-15 and was enforced against the melee CSVs. Meanwhile
# mtgo_classifications.json still held classifications dated 2026-06-03, both
# MTGO dumps still carried events from 2026-08-08 and 08-09 (the era opens
# 08-10), and melee_deck_cache.json still held 71 decks running Badgermole Cub.
# build_refs_from_melee.py works around the dirty cache with a read-time
# era_filter(), which is why the references came out clean and nothing looked
# wrong. The next consumer that reads those files without its own guard inherits
# the whole problem.
#
# Two different tests, because the files carry different information:
#   - the MTGO files have a real event date, so the pool leaves out what's older
#     by itself and the older entries stay for a wider look. Only an event whose
#     cards say it's older than its date is taken out here.
#   - melee_deck_cache.json has no event date at all (open problem: discovery
#     knows each event's date and throws it away), so cards decide, using the
#     same judge_deck predicate the event validator and the reference builder
#     already trust.

def dated_files(fmt):
    """{file: its shape}: the files with a date on each entry that this format's analysis reads."""
    return {"mtgo_classifications.json": "mapping",  # {url: {..., "date": "YYYY-MM-DD"}}
            **{os.path.basename(p): "list" for p in mtgo_files("", fmt)[:2]}}  # [{"date": ..., "decks": [...]}, ...]


def _archive_dir(data_dir, cutoff):
    """Where removed entries go. Matches archive_era.py's layout on purpose."""
    stamp = cutoff.strftime("%Y-%m-%d") if cutoff else "unknown"
    return os.path.join(data_dir, "archive", f"through-{stamp}")


def _stash(dropped, data_dir, cutoff, filename, dry_run):
    """Park removed entries in the era archive, merging with an earlier run.

    Nothing is deleted. A wrong call here should cost a file move, not a
    rescrape, and the pre-era decks stay readable for cross-era questions.
    """
    if dry_run or not dropped:
        return None
    dest_dir = _archive_dir(data_dir, cutoff)
    os.makedirs(dest_dir, exist_ok=True)
    dest = os.path.join(dest_dir, filename.replace(".json", ".pre-era.json"))
    existing = {}
    if os.path.isfile(dest):
        try:
            with open(dest, encoding="utf-8") as f:
                existing = json.load(f)
        except (OSError, ValueError):
            existing = {}
    if isinstance(dropped, dict):
        if not isinstance(existing, dict):
            existing = {}
        existing.update(dropped)
        merged = existing
    else:
        merged = (existing if isinstance(existing, list) else []) + list(dropped)
    with open(dest, "w", encoding="utf-8") as f:
        json.dump(merged, f, indent=1, ensure_ascii=False)
    return dest


def _load_json(path):
    try:
        with open(path, encoding="utf-8") as f:
            return json.load(f)
    except (OSError, ValueError) as exc:
        UNREADABLE.append((os.path.basename(path), str(exc)))
        return None


def _write_json(path, data, dry_run):
    """Write, keeping a one-time .bak of whatever was there first."""
    if dry_run:
        return
    bak = path + ".bak"
    if not os.path.isfile(bak) and os.path.isfile(path):
        shutil.copy2(path, bak)
    store.write(path, data)


def _event_runs_banned(entry, banned):
    """Share of an MTGO event's decks that register a card banned in this era.

    An MTGO decklist dump is stamped with its *publication* date, and a league
    dump published on the morning of a ban is a record of games played the week
    before it. The 2026-08-10 Standard League dump is the worked example: three
    of its six lists run Badgermole Cub, which nobody could register that day.

    So the date is evidence and the cards are proof. Where they disagree, the
    cards win. Same reasoning as judging events by decklists instead of by name.
    """
    decks = entry.get("decks") if isinstance(entry, dict) else None
    if not banned or not isinstance(decks, list) or not decks:
        return 0.0
    hits = 0
    for deck in decks:
        if not isinstance(deck, dict):
            continue
        if deck_names(deck) & banned:
            hits += 1
    return hits / len(decks)


def _entry_deck_runs_banned(entry, banned):
    """True when a classification records the *deck* running a banned card.

    `new_cards` is what this deck ran that its reference didn't, so a banned
    card there came off the decklist. `cuts` is the mirror: cards the reference
    has and the deck doesn't, so a banned card there says the reference is
    stale, not that the deck is illegal. Reading `cuts` as deck evidence would
    delete 23 perfectly good post-ban Jeskai Lessons classifications.
    """
    if not banned or not isinstance(entry, dict):
        return False
    for item in (entry.get("new_cards") or []):
        card = item.get("card") if isinstance(item, dict) else item
        if str(card).strip().lower() in banned:
            return True
    return False


def clean_by_cards(path, shape, cutoff, dry_run=False, data_dir=None, banned=None):
    """Drop entries dated in this era whose cards say they were played before it.

    An older entry stays. The pool cuts its own window by date, and until 4.3.1 clearing the file by date as well left
    nothing on MTGO for a reader who asked for a wider one.

    Returns a summary dict, or None when there is nothing to judge against.
    """
    name = os.path.basename(path)
    data = _load_json(path)
    if data is None or cutoff is None:
        return None
    if shape == "mapping" and isinstance(data, dict):
        rows, played_before = data.items(), lambda e: _entry_deck_runs_banned(e, banned)
    elif shape == "list" and isinstance(data, list):
        rows, played_before = enumerate(data), lambda e: _event_runs_banned(e, banned) > EVENT_BANNED_THRESHOLD
    else:
        return None

    def date(entry):
        return entry.get("date") if isinstance(entry, dict) else None

    def drop(entry):
        when = mtg_era.parse_date(date(entry)) if date(entry) else None
        return not (when and when < cutoff) and played_before(entry)

    dropped = {k: e for k, e in rows if drop(e)}
    if dropped:
        mapping = shape == "mapping"
        kept = {k: e for k, e in data.items() if k not in dropped} if mapping else [e for e in data if not drop(e)]
        _stash(dropped if mapping else list(dropped.values()), data_dir, cutoff, name, dry_run)
        _write_json(path, kept, dry_run)
    dates = [d for e in dropped.values() if (d := date(e))]
    return {
        "file": name,
        "test": "decks running a card banned before this era",
        "before": len(data),
        "after": len(data) - len(dropped),
        "removed": len(dropped),
        "removed_by_banned_cards": len(dropped),
        "oldest_removed": min(dates, default=None),
        "newest_removed": max(dates, default=None),
    }


def bring_back(data_dir, fmt, older=frozenset()):
    """Put back what cleaning by date took out of this format's files before 4.3.1, from archive/through-*/.
    Returns how many entries came back. The archive keeps its copy. older: addresses of the decks from events
    played before this era."""
    from mtg_data.ingest import fetch_mtgo_json  # here: it's the one writer of the MTGO stores

    came = 0
    stores = [p for p in mtgo_files(data_dir, fmt)[:2] if os.path.isfile(p)]
    maps = [os.path.join(data_dir, n) for n in ("mtgo_classifications.json", "melee_deck_cache.json")]
    for path in stores + [p for p in maps if os.path.isfile(p)]:
        name = os.path.basename(path)
        parks = os.path.join(data_dir, "archive", "through-*", name.replace(".json", ".pre-era.json"))
        for parked in sorted(glob.glob(parks)):
            opened, old = os.path.basename(os.path.dirname(parked))[len("through-"):], _load_json(parked)
            if path in stores:  # by its date. One that went for its cards is dated in the era it was taken out of
                old = [e for e in old or [] if isinstance(e, dict) and "" < (e.get("date") or "") < opened]
                had = fetch_mtgo_json.read_store(path)
                known = {fetch_mtgo_json.event_key(e["url"]) for e in had if e.get("url")}
                old = [e for e in old if e.get("url") and fetch_mtgo_json.event_key(e["url"]) not in known]
                came += len(fetch_mtgo_json.merge(path, old)) - len(had) if old else 0
                continue
            now = _load_json(path)
            if not isinstance(old, dict) or not isinstance(now, dict):
                continue
            old = {k: e for k, e in old.items() if k not in now and isinstance(e, dict)
                   and (k in older if "deck_cache" in name else "" < (e.get("date") or "") < opened)}  # fmt: skip
            if old:
                store.write(path, {**old, **now})
                came += len(old)
    return came


def decks_before(events, verdicts):
    """The addresses of the decks in events ruled out only because they were played before this era."""
    early = {v["tournament_id"] for v in verdicts if v.get("by_date")}
    rows = [r for t in early for r in events.get(t, ())]
    return {(r.get(f"{side}_deck_url") or "").strip() for r in rows for side in ("player1", "player2")} - {""}


def clean_deck_cache(path, pool, banned, cutoff, dry_run=False, data_dir=None, older=frozenset()):
    """Drop cached decks that are off-format or run a card banned in this era, except those from an older era's events.

    Judged on cards because the cache carries no event date. Same predicate as
    judge_deck, so a deck this drops is a deck the event validator would also
    have refused.
    """
    name = os.path.basename(path)
    data = _load_json(path)
    if data is None or not isinstance(data, dict):
        return None
    if pool is None and not banned:
        return {"file": name, "test": "skipped: no card pool and no ban list",
                "before": len(data), "after": len(data), "removed": 0,
                "banned_decks": 0, "off_format_decks": 0}

    kept, dropped = {}, {}
    n_banned = n_off = 0
    for key, entry in data.items():
        if not isinstance(entry, dict) or entry.get("failed") or key in older:
            kept[key] = entry
            continue
        cards = deck_names(entry)
        if not cards:
            kept[key] = entry            # nothing to judge; never drop blind
            continue
        legal, runs_banned, _ = judge_deck(cards, pool, banned)
        if runs_banned:
            n_banned += 1
            dropped[key] = entry
        elif legal is False:
            n_off += 1
            dropped[key] = entry
        else:
            kept[key] = entry

    if dropped:
        _stash(dropped, data_dir, cutoff, name, dry_run)
        _write_json(path, kept, dry_run)
    return {
        "file": name,
        "test": "runs a banned card, or under "
                f"{int(DECK_LEGAL_THRESHOLD * 100)}% format-legal",
        "before": len(data),
        "after": len(kept),
        "removed": len(dropped),
        "banned_decks": n_banned,
        "off_format_decks": n_off,
    }


def clean_source_caches(data_dir, fmt, cutoff, pool, banned, dry_run=False, older=frozenset()):
    """Apply the bans to every cache an analysis reads, not just the CSVs."""
    results = []
    for filename, shape in dated_files(fmt).items():
        for base in (data_dir, ROOT_DIR):
            path = os.path.join(base, filename)
            if os.path.isfile(path):
                rec = clean_by_cards(path, shape, cutoff, dry_run=dry_run, data_dir=data_dir, banned=banned)
                if rec:
                    results.append(rec)
                break

    for base in (data_dir, ROOT_DIR):
        path = os.path.join(base, "melee_deck_cache.json")
        if os.path.isfile(path):
            rec = clean_deck_cache(path, pool, banned, cutoff, dry_run=dry_run, data_dir=data_dir, older=older)
            if rec:
                results.append(rec)
            break
    return results


def main():
    parser = argparse.ArgumentParser(description="Quarantine scraped events that don't belong in this pool.")
    parser.add_argument("--format", default=None, help="Format to validate. Overrides mtg_config.json.")
    parser.add_argument("--since", default=None, help="Window start (YYYY-MM-DD). Default: current era.")
    parser.add_argument("--dry-run", action="store_true", help="Report only; don't rewrite anything.")
    parser.add_argument("--allow", nargs="*", default=[], help="Tournament IDs to keep regardless of verdict.")
    parser.add_argument("--refresh-pool", action="store_true", help="Refetch the card pool from Scryfall first.")
    parser.add_argument("--skip-caches", action="store_true",
                        help="Validate events only; leave the deck and MTGO caches alone.")
    args = parser.parse_args()

    config = load_config()
    fmt = (args.format or config.get("format", "Standard")).strip()
    data_dir = resolve_data_dir(fmt, ROOT_DIR)
    mtg_era.DATA_DIR = data_dir  # the sets and the window this format's own folder knows of
    config = load_config(data_dir)

    era = mtg_era.resolve_era(fmt=fmt, since_override=args.since)
    cutoff = era.get("start") if isinstance(era, dict) else None
    if isinstance(cutoff, str):
        cutoff = mtg_era.parse_date(cutoff)
    label = (era.get("label") if isinstance(era, dict) else None) or "current era"

    print(f"\nValidating {fmt} events in {data_dir}")
    print(f"  Era: {label}")
    print(f"  Window start: {cutoff.date() if cutoff else 'none'}")

    if args.refresh_pool:
        build_card_pool.build(fmt, data_dir, max_age_days=0)
    pool, pool_meta = build_card_pool.load_pool(fmt, data_dir)
    if pool is None:
        print(f"\n  No card_pool_{fmt.lower()}.json. Run: python mtg.py build-card-pool")
        print("  Falling back to the ban test only — off-format events will NOT be caught.")
    else:
        print(f"  Card pool: {pool_meta.get('count')} names, fetched {pool_meta.get('fetched', '?')[:10]}")

    banned = banned_as_of(fmt, cutoff)
    print(f"  Banned as of window start: {', '.join(sorted(banned)) or 'none'}")

    cache = load_deck_cache(data_dir)
    print(f"  Decklist cache: {len(cache)} lists")
    index = event_index.load(data_dir, fmt)
    rares = {n for n, a in build_card_pool.load_attributes(fmt, data_dir).items() if a.get("rare")}
    if not rares:
        print("  This card pool has no rarities, so commons-only events can't be told apart. "
              "Run: python mtg.py build-card-pool --max-age-days 0")

    events = discover_events(data_dir, fmt)
    if not events:
        print(f"\nNo rows in melee_{fmt.lower()}_all_pairings.csv and no per-event CSVs. "
              "Nothing to validate.")
        return 1
    print(f"  Events in pool: {len(events)}")

    allow = set(args.allow)
    verdicts = []
    for tid, rows in sorted(events.items()):
        name = rows[0].get("tournament_name", "") if rows else ""
        rec = validate_event(tid, name, rows, cache, pool, banned, date=index.get(tid, {}).get("date"),
                             cutoff=cutoff, rares=rares, fmt=fmt)
        if tid in allow and rec["verdict"] in ("off-format", "pre-era", "variant"):
            rec["overridden"] = rec["verdict"]
            rec["verdict"] = "ok"
            rec["reason"] = f"forced clean by --allow (was {rec['overridden']})"
        verdicts.append(rec)

    order = {"off-format": 0, "pre-era": 1, "variant": 2, "seat": 3, "unverified": 4, "ok": 5}
    verdicts.sort(key=lambda v: (order.get(v["verdict"], 9), -v["players"]))

    print(f"\n{'verdict':12s} {'id':>8s} {'plyrs':>6s} {'legal':>6s} {'ban':>5s}  event")
    print("-" * 78)
    for v in verdicts:
        print(f"{v['verdict']:12s} {v['tournament_id']:>8s} {v['players']:6d} "
              f"{v.get('legal_share', '-'):>6} {v.get('banned_share', '-'):>5}  {v['tournament_name'][:34]}")
        if v["verdict"] != "ok":
            print(f"{'':12s} └─ {v['reason']}")
        if v.get("name_is_heading"):
            print(f"{'':12s} └─ name is a page heading, not the event name. Rescrape: "
                  f"python mtg.py melee-scraper {v['tournament_id']}")

    bad = [v for v in verdicts if v["verdict"] in ("off-format", "pre-era", "variant")]
    seats = [v for v in verdicts if v["verdict"] == "seat"]
    summary = rewrite_combined(data_dir, fmt, verdicts, dry_run=args.dry_run)
    hidden, restored = quarantine_event_files(data_dir, fmt, verdicts, dry_run=args.dry_run)
    caches = []
    if not args.skip_caches:
        older = decks_before(events, verdicts)
        came = 0 if args.dry_run else bring_back(data_dir, fmt, older)
        if came:
            print(f"\n  {came} older entr{'y' if came == 1 else 'ies'} put back from the archive, for a wider look")
        caches = clean_source_caches(data_dir, fmt, cutoff, pool, banned, dry_run=args.dry_run, older=older)

    report = {
        "validated": datetime.now().isoformat(timespec="seconds"),
        "format": fmt,
        "era_label": label,
        "window_start": cutoff.strftime("%Y-%m-%d") if cutoff else None,
        "card_pool": pool_meta,
        "banned_as_of_window_start": sorted(banned),
        "thresholds": {
            "deck_legal": DECK_LEGAL_THRESHOLD,
            "event_legal": EVENT_LEGAL_THRESHOLD,
            "event_banned": EVENT_BANNED_THRESHOLD,
            "min_decks_to_judge": MIN_DECKS_TO_JUDGE,
            "min_seat_decks": MIN_SEAT_DECKS,
        },
        "rows": summary,
        "caches": caches,
        "unreadable_files": UNREADABLE,
        "events": verdicts,
    }
    out = os.path.join(data_dir, f"event_quarantine_{fmt.lower()}.json")
    if not args.dry_run:
        with open(out, "w", encoding="utf-8") as f:
            json.dump(report, f, indent=1)

    print()
    for kind, s in summary.items():
        print(f"  {kind}: {s['before']} rows → {s['after']} ({s['removed']} removed)")
    if hidden:
        print(f"  per-event files hidden from the matchup glob: {len(hidden)} "
              "(renamed *.quarantined.csv)")
    if restored:
        print(f"  per-event files restored: {len(restored)}")

    if caches:
        print("\n  Source caches (every analysis reads one of these, not just the CSVs):")
        for c in caches:
            note = ""
            if c.get("banned_decks") or c.get("off_format_decks"):
                note = (f"  [{c.get('banned_decks', 0)} banned, "
                        f"{c.get('off_format_decks', 0)} off-format]")
            elif c.get("oldest_removed"):
                note = f"  [{c['oldest_removed']} to {c['newest_removed']}]"
            print(f"    {c['file']:32s} {c['before']:5d} → {c['after']:5d} "
                  f"({c['removed']} removed){note}")
        moved = sum(c["removed"] for c in caches)
        if moved and not args.dry_run:
            print(f"    {moved} entr(ies) parked in "
                  f"archive/through-{cutoff.strftime('%Y-%m-%d') if cutoff else 'unknown'}/"
                  " and .bak kept beside each file")

    if UNREADABLE:
        print(f"\n  WARNING: {len(UNREADABLE)} file(s) could not be read, so the events "
              "in them were never judged:")
        for name, err in UNREADABLE[:8]:
            print(f"    {name}  ({err.split(':')[0]})")
        if len(UNREADABLE) > 8:
            print(f"    ...and {len(UNREADABLE) - 8} more")
        print("    On OneDrive this usually means cloud-only placeholders. Mark the "
              "data folder 'Always keep on this device' and re-run.")
    if args.dry_run:
        print("\n--dry-run: nothing written.")
    else:
        print(f"  Report: {out}")
        print(f"  Previous combined files kept as "
              f"melee_{fmt.lower()}_all_*.pre-rebuild.csv")
        print(f"  Pool coverage written to melee_{fmt.lower()}_all_coverage.json")

    if bad or seats:
        print(f"\n{len(bad)} event(s) quarantined, {len(seats)} salvaged as a single seat.")
    if UNREADABLE:
        # An event nobody could read was never judged. Until 2.0.0 this run
        # still printed "All events passed" and exited 0 (or 2, when something
        # else was quarantined), so the pipeline carried on as if the pool were
        # clean. Unjudged beats quarantined: the caller has to stop.
        print(f"\nNot all events were judged: {len(UNREADABLE)} file(s) unreadable.")
        return 1
    if bad or seats:
        return 2
    print("\nAll events passed.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
