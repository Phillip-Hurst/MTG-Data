"""
Regression tests for the 2026-08-27 contamination bug.

What went wrong: fetch_melee.py printed "Window start: 2026-08-10 — post-ban",
then admitted Sydney Standard Spectacular 100K (pre-ban) and NRG Series $10k
Team Trios (Modern) into the Standard pool. Two causes:

  1. every date filter in _extract_from_api sat behind `if date_val`, so a row
     melee returned with no date skipped the window check entirely
  2. the format filter accepted any value containing "magic", and melee's
     GameDescription is "MagicTheGathering" on every event of every format

Discovery reads melee's Find Events cards since 4.0.0, and its half of these
tests is in test_melee_ingest.py. The validator that catches whatever still
gets through is pinned here.
"""
import json
import os
import sys
import types
from datetime import datetime

import pytest

SCRIPT_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

# mtg_fetch imports playwright at module scope; the extraction helpers under
# test don't touch a browser, so stub it rather than requiring the install.
if "playwright" not in sys.modules:
    pw = types.ModuleType("playwright")
    sync_api = types.ModuleType("playwright.sync_api")
    sync_api.sync_playwright = lambda: None
    sync_api.TimeoutError = type("TimeoutError", (Exception,), {})
    pw.sync_api = sync_api
    sys.modules["playwright"] = pw
    sys.modules["playwright.sync_api"] = sync_api

# These imports have to follow the playwright stub above.
from mtg_data.core import era as mtg_era  # noqa: E402
from mtg_data.quality import validate_events as ve  # noqa: E402

# ── era anchors ───────────────────────────────────────────────────────────────

def test_ban_and_set_release_within_a_fortnight_merge_to_the_earlier_date(monkeypatch):
    """
    The Hobbit released 2026-08-14, four days after the 2026-08-10 bans.
    Anchoring on the set would throw away three days of post-ban results.

    Pinned to the sets on file as of The Hobbit, because resolve_era reads the
    latest set and Reality Fracture (2026-09-29) has since become the current era.
    """
    sets = [s for s in mtg_era.load_sets() if s["release_date"] <= "2026-08-14"]
    monkeypatch.setattr(mtg_era, "load_sets", lambda: sets)
    era = mtg_era.resolve_era(fmt="Standard")
    assert era["start_str"] == "2026-08-10"
    assert era["anchor"] == "ban+set-release"
    assert "Hobbit" in era["label"]


def test_star_trek_is_the_current_standard_era():
    """Out on Arena 2026-11-10. The file missed it until 2026-12-23, and the pool ran two sets together."""
    era = mtg_era.resolve_era(fmt="Standard")
    assert era["start_str"] == "2026-11-10"
    assert era["anchor"] == "set-release"
    assert "Star Trek" in era["label"]


def test_a_set_the_shipped_file_misses_still_opens_an_era(tmp_path, monkeypatch):
    """build-card-pool writes the sets it found to sets_seen.json; the shipped entry wins when both name one."""
    seen = [{"name": "Star Trek", "code": "TRK", "release_date": "2026-11-13"},
            {"name": "Placeholder Set", "code": "PLH", "release_date": "2026-12-05"}]  # fmt: skip
    (tmp_path / "sets_seen.json").write_text(json.dumps({"sets": seen}), encoding="utf-8")
    monkeypatch.setattr(mtg_era, "DATA_DIR", str(tmp_path))
    assert mtg_era.resolve_era(fmt="Standard")["start_str"] == "2026-12-05"
    trek = [s for s in mtg_era.load_sets() if s["name"] == "Star Trek"]
    assert [s["release_date"] for s in trek] == ["2026-11-10"]


def test_the_hobbit_is_on_file():
    names = {s["name"] for s in mtg_era.load_sets()}
    assert "The Hobbit" in names, "set_releases.json must carry every Standard-legal set"


# ── the validator ─────────────────────────────────────────────────────────────

STANDARD_POOL = {"llanowar elves", "icetill explorer", "mightform harmonizer",
                 "sazh's chocobo", "forest", "island", "swamp",
                 "enduring curiosity", "kaito, bane of nightmares",
                 "badgermole cub", "stormchaser's talent"}
BANNED = {"badgermole cub", "stormchaser's talent", "gran-gran"}


def deck(*cards):
    return {"mainboard": {c: 4 for c in cards}}


def pairing(p1, p2, url1, url2, winner):
    return {"tournament_id": "1", "tournament_name": "Test", "round": "1",
            "player1": p1, "player1_deck": "", "player1_deck_url": url1,
            "player2": p2, "player2_deck": "", "player2_deck_url": url2,
            "result": "", "winner": winner}


def build_event(specs, name="Test Event", individual_results=True):
    """specs: list of (player, [cards]). Returns (rows, cache)."""
    cache, rows = {}, []
    for i, (_player, cards) in enumerate(specs):
        cache[f"url{i}"] = deck(*cards)
    names = [s[0] for s in specs]
    for i in range(0, len(names) - 1, 2):
        rows.append(pairing(names[i], names[i + 1], f"url{i}", f"url{i+1}",
                            names[i] if individual_results else ""))
    for r in rows:
        r["tournament_name"] = name
    return rows, cache


def test_clean_standard_event_passes():
    rows, cache = build_event([(f"p{i}", ["llanowar elves", "icetill explorer", "forest"])
                               for i in range(10)])
    rec = ve.validate_event("1", "Standard RCQ", rows, cache, STANDARD_POOL, BANNED)
    assert rec["verdict"] == "ok"


def test_pre_ban_event_is_quarantined():
    """Sydney's shape: legal cards, but a third of the field runs a banned one."""
    specs = [(f"p{i}", ["llanowar elves", "forest", "badgermole cub"]) for i in range(4)]
    specs += [(f"q{i}", ["llanowar elves", "icetill explorer", "forest"]) for i in range(6)]
    rows, cache = build_event(specs)
    rec = ve.validate_event("439208", "Sydney Standard Spectacular 100K",
                            rows, cache, STANDARD_POOL, BANNED)
    assert rec["verdict"] == "pre-era"
    assert rec["banned_share"] >= ve.EVENT_BANNED_THRESHOLD


def test_one_stale_list_does_not_condemn_an_event():
    """A single player on a banned card is a player error, not the wrong event."""
    specs = [("stale", ["llanowar elves", "forest", "badgermole cub"])]
    specs += [(f"q{i}", ["llanowar elves", "icetill explorer", "forest"]) for i in range(19)]
    rows, cache = build_event(specs)
    rec = ve.validate_event("1", "Standard RCQ", rows, cache, STANDARD_POOL, BANNED)
    assert rec["verdict"] == "ok"


def test_off_format_event_is_quarantined():
    rows, cache = build_event([(f"p{i}", ["goryo's vengeance", "atraxa, grand unifier",
                                          "flooded strand"]) for i in range(10)],
                              name="NRG Series: Magic $10k Team Trios Showdown")
    rec = ve.validate_event("437430", "NRG Series: Magic $10k Team Trios Showdown",
                            rows, cache, STANDARD_POOL, BANNED)
    assert rec["verdict"] == "off-format"


def test_mixed_format_team_event_salvages_the_standard_seat():
    """
    Phill's rule: if the event publishes each seat's own record, keep the
    Standard seat and drop the rest.
    """
    specs = [(f"std{i}", ["llanowar elves", "icetill explorer", "forest"]) for i in range(10)]
    specs += [(f"mod{i}", ["goryo's vengeance", "atraxa, grand unifier", "flooded strand"])
              for i in range(14)]
    rows, cache = build_event(specs, name="Team Trios", individual_results=True)
    rec = ve.validate_event("999", "Team Trios", rows, cache, STANDARD_POOL, BANNED)
    assert rec["verdict"] == "seat"
    assert len(rec["keep_players"]) == 10
    assert all(p.startswith("std") for p in rec["keep_players"])


def test_team_event_without_individual_results_is_dropped_entirely():
    """No per-seat record means no way to know which seat won. Exclude it."""
    specs = [(f"std{i}", ["llanowar elves", "icetill explorer", "forest"]) for i in range(10)]
    specs += [(f"mod{i}", ["goryo's vengeance", "atraxa, grand unifier", "flooded strand"])
              for i in range(14)]
    rows, cache = build_event(specs, name="Team Trios", individual_results=False)
    rec = ve.validate_event("999", "Team Trios", rows, cache, STANDARD_POOL, BANNED)
    assert rec["verdict"] == "off-format"
    assert "per-player results" in rec["reason"]


def test_rewrite_keeps_only_the_seat_and_drops_quarantined_events(tmp_path):
    """
    End to end on the real rewrite: a quarantined event disappears, a salvaged
    event keeps only its own seat, and a Standard player paired against a
    Modern player is dropped because that match never happened.

    2026-09-08: the fixture now writes per-event CSVs rather than a combined
    one. The combined files became derived artifacts, rebuilt from the
    per-event files with the verdicts applied, because filtering the combined
    file in place meant every run filtered an already-filtered file and rows
    could never come back. See tests/test_combine_events.py.
    """
    import csv

    from mtg_data.quality import combine_events as ce

    def write_event(tid, rows):
        with open(tmp_path / f"melee_standard_{tid}_pairings.csv", "w",
                  newline="", encoding="utf-8") as f:
            w = csv.DictWriter(f, fieldnames=ce.FIELDS["pairings"],
                               extrasaction="ignore")
            w.writeheader()
            w.writerows(rows)

    seat_rows = [
        pairing("std0", "std1", "a", "b", "std0"),      # seat event, both in seat
        pairing("std0", "mod0", "a", "c", "std0"),      # seat event, cross-format
    ]
    for i, r in enumerate(seat_rows):
        r["tournament_id"] = "999"
        r["table_num"] = str(i + 1)
    clean = pairing("clean1", "clean2", "d", "e", "clean1")
    clean["tournament_id"] = "111"
    bad = pairing("bad1", "bad2", "f", "g", "bad1")
    bad["tournament_id"] = "437430"

    write_event("999", seat_rows)
    write_event("111", [clean])
    write_event("437430", [bad])

    verdicts = [
        {"tournament_id": "999", "verdict": "seat", "keep_players": ["std0", "std1"]},
        {"tournament_id": "111", "verdict": "ok"},
        {"tournament_id": "437430", "verdict": "off-format"},
    ]
    summary = ve.rewrite_combined(str(tmp_path), "Standard", verdicts)

    assert summary["pairings"]["before"] == 4, \
        "before is what the per-event files offered, not what the file held"
    assert summary["pairings"]["after"] == 2
    assert summary["pairings"]["removed"] == 2

    path = tmp_path / "melee_standard_all_pairings.csv"
    with open(path, encoding="utf-8") as f:
        kept = list(csv.DictReader(f))
    assert {r["tournament_id"] for r in kept} == {"999", "111"}
    assert all(r["player2"] != "mod0" for r in kept)


def test_a_second_validation_run_does_not_shrink_the_pool(tmp_path):
    """
    The 2026-09-08 bug, pinned at the validator level.

    rewrite_combined read the combined CSV, filtered it, and wrote it back, so
    the second run filtered the first run's output. On the live pool that took
    melee_standard_all_standings.csv from 553 rows to 312 to 241 while 27
    per-event files sat on disk. Running the validator twice must now leave the
    same pool both times.
    """
    import csv

    from mtg_data.quality import combine_events as ce

    rows = [pairing(f"p{i}", f"q{i}", "a", "b", f"p{i}") for i in range(6)]
    for i, r in enumerate(rows):
        r["tournament_id"] = "111"
        r["table_num"] = str(i + 1)
    with open(tmp_path / "melee_standard_111_pairings.csv", "w", newline="",
              encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=ce.FIELDS["pairings"], extrasaction="ignore")
        w.writeheader()
        w.writerows(rows)

    verdicts = [{"tournament_id": "111", "verdict": "ok"}]
    first = ve.rewrite_combined(str(tmp_path), "Standard", verdicts)
    second = ve.rewrite_combined(str(tmp_path), "Standard", verdicts)

    assert first["pairings"]["after"] == 6
    assert second["pairings"]["after"] == 6, \
        "a second run must not filter the first run's output"


def test_thin_event_is_flagged_not_dropped():
    rows, cache = build_event([(f"p{i}", ["llanowar elves", "forest"]) for i in range(2)])
    rec = ve.validate_event("1", "Tiny FNM", rows, cache, STANDARD_POOL, BANNED)
    assert rec["verdict"] == "unverified"


def test_melee_demo_events_are_dropped():
    # "How it works" left this list in 2.0.1: it is an SCG description heading
    # the old scraper saved as the name. test_melee_ingest pins the new handling.
    for name in ("Melee Mobile build 40 test",):
        rows, cache = build_event([(f"p{i}", ["llanowar elves", "forest"]) for i in range(10)],
                                  name=name)
        rec = ve.validate_event("1", name, rows, cache, STANDARD_POOL, BANNED)
        assert rec["verdict"] == "off-format", name


def test_banned_as_of_respects_the_window_start():
    before = mtg_era.parse_date("2026-08-01")
    after = mtg_era.parse_date("2026-08-29")
    assert ve.banned_as_of("Standard", before) == set()
    assert "badgermole cub" in ve.banned_as_of("Standard", after)


# ── corrections reaching the matchup data ─────────────────────────────────────

def test_corrections_reach_the_columns_the_matchup_matrix_reads(tmp_path):
    """
    mtg_stats.classify_row reads player1_deck / player2_deck off the CSV row,
    not the decklist cache. A correction that only touches the cache never
    shows up in a matchup check.
    """
    import csv

    from mtg_data.classify import apply_corrections as ac
    from mtg_data.core import stats as mtg_stats

    path = tmp_path / "melee_standard_500001_pairings.csv"
    fields = ["tournament_id", "tournament_name", "round", "table_num",
              "player1", "player1_deck", "player1_deck_url",
              "player2", "player2_deck", "player2_deck_url", "result", "winner"]
    row = dict(zip(fields, ["500001", "Test RCQ", "1", "1",
                            "Alice", "Selesnya Aggro", "url-a",
                            "Bob", "Izzet", "url-b", "Alice won 2-1-0", "Alice"],
                   strict=True))
    with open(path, "w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=fields)
        w.writeheader()
        w.writerow(row)

    # Deliberately using canonical names with no alias entry, so this tests the
    # CSV write rather than incidentally re-testing ARCHETYPE_ALIASES.
    overrides = {"url-a": {"archetype": "Mono Green Landfall"},
                 "url-b": {"archetype": "Izzet Spellementals"}}
    files, cells = ac.apply_to_pairings(str(tmp_path), overrides)
    assert files == 1 and cells == 2

    with open(path, encoding="utf-8") as f:
        got = next(csv.DictReader(f))
    assert mtg_stats.classify_row(got) == ("Mono Green Landfall", "Izzet Spellementals", "p1")


def test_aliases_resolve_to_names_the_vault_actually_uses():
    """
    An alias pointing at a name the Archetypes folder doesn't carry splits a
    deck instead of merging it. That's how "Izzet" first got mapped to "Izzet
    Elementals", which has no note, while "Izzet Spellementals" does.
    """
    from mtg_data.core.stats import ARCHETYPE_ALIASES

    # archetype_names.json is the shipped vocabulary. The notes that used to
    # carry it are one person's working notes and left the repo in 1.10.0; a
    # fresh clone has none of them, so the manifest is what this checks.
    manifest = os.path.join(SCRIPT_DIR, "config", "archetype_names.json")
    if not os.path.exists(manifest):
        pytest.fail("archetype_names.json is missing: nothing defines the "
                    "canonical vocabulary, so every alias is unverifiable")
    with open(manifest, encoding="utf-8") as fh:
        known = set(json.load(fh)["names"])

    targets = set(ARCHETYPE_ALIASES.values())
    unknown = {t for t in targets if t not in known}
    assert not unknown, (
        f"alias target(s) missing from archetype_names.json: {sorted(unknown)}. "
        "Either add the name there or point the alias at a name it carries.")


def test_no_alias_target_is_itself_aliased():
    """A -> B -> C means normalize() is order-dependent. Keep the table flat."""
    from mtg_data.core.stats import ARCHETYPE_ALIASES
    chained = {v for v in ARCHETYPE_ALIASES.values() if v in ARCHETYPE_ALIASES}
    assert not chained, f"alias chain via {sorted(chained)}"


def test_quarantined_event_files_leave_the_matchup_glob(tmp_path):
    """
    matchup_matrix.py globs melee_*_pairings.csv and skips _all_pairings.csv,
    so cleaning only the combined file leaves the matrix reading bad events.
    """
    import glob as _glob
    for tid in ("500001", "437430"):
        (tmp_path / f"melee_standard_{tid}_pairings.csv").write_text("tournament_id\n", encoding="utf-8")

    verdicts = [{"tournament_id": "500001", "verdict": "ok"},
                {"tournament_id": "437430", "verdict": "off-format"}]
    hidden, restored = ve.quarantine_event_files(str(tmp_path), "Standard", verdicts)

    assert hidden == ["melee_standard_437430_pairings.csv"]
    visible = [os.path.basename(p) for p in
               _glob.glob(os.path.join(str(tmp_path), "melee_*_pairings.csv"))]
    assert visible == ["melee_standard_500001_pairings.csv"]

    # And a reversed verdict brings it back.
    verdicts[1]["verdict"] = "ok"
    hidden, restored = ve.quarantine_event_files(str(tmp_path), "Standard", verdicts)
    assert restored == ["melee_standard_437430_pairings.quarantined.csv"]
    assert len(_glob.glob(os.path.join(str(tmp_path), "melee_*_pairings.csv"))) == 2


def test_resolved_notes_are_archived_and_unresolved_ones_stay(tmp_path):
    """The review folder is the to-do list, so a finished day has to leave it."""
    from mtg_data.classify import apply_corrections as ac

    def note(name, entries):
        body = f"# Review {name}\n\n---\n\n"
        for player, url, decision in entries:
            body += (f"### {player} — Test RCQ\nURL: {url}\n"
                     f"Melee label : **Old**  (1/60 slots, 1%)\n"
                     f"Card match  : **New**  (2/60 slots, 2%)\n\n"
                     f"Decision: {decision}\n\n---\n\n")
        p = tmp_path / name
        p.write_text(body, encoding="utf-8")
        return str(p)

    done = note("[C] Mislabeled Decks 2026-08-30.md",
                [("Alice", "url-a", "New"), ("Bob", "url-b", "New")])
    partial = note("[C] Mislabeled Decks 2026-08-31.md",
                   [("Carol", "url-c", "New"), ("Dave", "url-d", "skip")])

    overrides = {"url-a": {"archetype": "New"}, "url-b": {"archetype": "New"},
                 "url-c": {"archetype": "New"}}
    resolved = ac.archive_resolved_notes([done, partial], overrides, str(tmp_path))

    assert resolved == ["[C] Mislabeled Decks 2026-08-30.md"]
    assert not os.path.exists(done)
    assert os.path.exists(partial), "one skip keeps the whole note in the queue"
    assert os.path.exists(tmp_path / ac.RESOLVED_DIRNAME / os.path.basename(done))


# ── the sibling-awareness rule ────────────────────────────────────────────────

def test_every_skill_in_this_plugin_names_its_siblings():
    """
    Standing rule: a multi-skill plugin gives each SKILL.md a Related skills
    table. Adding a skill means updating the others.

    This used to also glob a root SKILL.md. That file moved into
    skills/mtg-tournament-analysis/ on 2026-08-30, so the special-casing it
    needed is gone. test_plugin_structure.py checks it stays moved, and checks
    the table doesn't name skills that ship somewhere else.
    """
    import glob as _glob
    skill_files = _glob.glob(os.path.join(SCRIPT_DIR, "skills", "*", "SKILL.md"))
    assert len(skill_files) >= 2, "expected at least two skills in this plugin"

    names = {os.path.basename(os.path.dirname(p)) for p in skill_files}

    for path in skill_files:
        text = open(path, encoding="utf-8").read()
        assert "Related skills in this plugin" in text, f"{path} has no Related skills table"
        self_name = os.path.basename(os.path.dirname(path))
        for other in names - {self_name}:
            assert other in text, f"{path} never mentions sibling {other}"


def test_shipped_shell_scripts_are_strictly_ascii():
    """
    Windows PowerShell 5.1 reads a BOM-less file as ANSI, so a UTF-8 em dash
    decodes into three bytes that include a quote-like character and the parser
    dies mid-string. It killed every scheduled scrape on 2026-06-11/12, and it
    killed the push script on 2026-08-29 the same way.

    The comment at the top of Run-MtgScrapes.ps1 says so. A comment is not a
    guard; this is.
    """
    import glob as _glob
    scripts = []
    for pat in ("*.bat", "*.ps1", "*.cmd"):
        scripts.extend(_glob.glob(os.path.join(SCRIPT_DIR, pat)))
        scripts.extend(_glob.glob(os.path.join(SCRIPT_DIR, "scripts", pat)))
    if not scripts:
        pytest.skip("no shell scripts in the repo")

    offenders = []
    for path in scripts:
        try:
            raw = open(path, "rb").read()
        except OSError:
            continue
        bad = [(i, b) for i, b in enumerate(raw) if b > 127]
        if bad:
            i, b = bad[0]
            context = raw[max(0, i - 30):i + 10].decode("utf-8", "replace")
            offenders.append(f"{os.path.basename(path)}: {len(bad)} non-ASCII byte(s), "
                             f"first {b:#x} near ...{context}...")
    assert not offenders, (
        "PowerShell 5.1 will mis-parse these. Replace the character with ASCII:\n  "
        + "\n  ".join(offenders))


@pytest.mark.local_data
def test_card_pool_cache_is_present_and_sane():
    pool, meta = ve.build_card_pool.load_pool("Standard", SCRIPT_DIR)
    if pool is None:
        pytest.skip("no card_pool_standard.json — run python mtg.py build-card-pool")
    assert len(pool) > 1000
    assert "llanowar elves" in pool
    assert "goryo's vengeance" not in pool, "Modern-only card must not be in the Standard pool"


# ── dates and rarities (4.0.0) ────────────────────────────────────────────────

def _event(n=8, cards=("forest", "llanowar elves")):
    rows, cache = [], {}
    for i in range(0, n, 2):
        urls = [f"u{i}", f"u{i + 1}"]
        cache.update({u: {"mainboard": dict.fromkeys(cards, 4)} for u in urls})
        rows.append({"player1": f"P{i}", "player1_deck_url": urls[0], "player2": f"P{i + 1}",
                     "player2_deck_url": urls[1], "round": "1", "result": "", "winner": ""})  # fmt: skip
    return rows, cache


def test_an_event_played_before_the_era_is_out_whatever_its_cards():
    rows, cache = _event()

    def judge(date):
        cut = datetime(2026, 11, 10)
        return ve.validate_event("1", "RCQ", rows, cache, STANDARD_POOL, BANNED, date=date, cutoff=cut)

    assert judge("2026-11-08")["verdict"] == "pre-era" and judge("2026-11-08")["by_date"]
    assert judge("2026-11-10")["verdict"] == "ok"
    assert judge(None)["verdict"] == "ok"  # no date known: the cards decide, as before


def test_an_event_where_nobody_plays_a_rare_is_a_variant():
    """Prada's Cup (2026-11): commons and uncommons of one set, 102 pairings, and nothing in its name says so."""
    rows, cache = _event()
    rares = {"icetill explorer"}
    got = ve.validate_event("1", "Some Cup", rows, cache, STANDARD_POOL, BANNED, rares=rares)
    assert got["verdict"] == "variant" and "commons" in got["reason"]
    rows, cache = _event(cards=("forest", "icetill explorer"))
    assert ve.validate_event("1", "Some Cup", rows, cache, STANDARD_POOL, BANNED, rares=rares)["verdict"] == "ok"
    old_pool = ve.validate_event("1", "Some Cup", rows, cache, STANDARD_POOL, BANNED, rares=set())
    assert old_pool["verdict"] == "ok"  # a pool file from before 4.0.0 has no rarities


def test_pauper_events_are_pauper_and_not_a_variant_of_it():
    """12 of the 13 paper events read for Pauper were put out of it: for their names, and for playing no rares."""
    rows, cache = _event()
    ask = rows, cache, STANDARD_POOL, BANNED

    def judge(name, fmt):
        return ve.validate_event("1", name, *ask, rares={"icetill explorer"}, fmt=fmt)["verdict"]

    for name in ("Pauper Autumn 1k Showdown", "FINAL MPL - Mont Pauper League", "St. Paupi 1"):
        assert judge(name, "Pauper") == "ok" and judge(name, "Standard") == "variant", name
    assert judge("Pauper Artisan Cup", "Pauper") == "variant", "another format's name still counts"


def test_planar_in_a_shops_name_is_not_a_variant():
    """Mont Planar Championship, 2026-11-21: 71 players of ordinary Standard, thrown out for its host's name."""
    from mtg_data.quality.validate_events import VARIANT_EVENT_RE

    assert not VARIANT_EVENT_RE.search("Mont Planar Championship")
    assert VARIANT_EVENT_RE.search("Mid-Month Madness #3 - Planar Standard")
