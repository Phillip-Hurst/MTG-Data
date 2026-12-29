"""The source caches get the era applied too, not just the CSVs.

Every one of these tests is a defect that was live on 2026-08-30, three weeks
after the era mechanism supposedly shipped:

  - mtgo_classifications.json held classifications dated 2026-06-03, two months
    before the era opened.
  - mtgo_challenge_latest.json and mtgo_5-0_latest.json held events dated
    2026-08-08 and 08-09; the era opens 08-10.
  - melee_deck_cache.json held 71 decks running Badgermole Cub, 41 running
    Stormchaser's Talent, 33 running Gran-Gran.

Everything exited 0 the whole time, which is the reason these are tests and not
a note.
"""

import datetime as dt
import json
import os

from mtg_data.quality import validate_events as ve

CUTOFF = dt.datetime(2026, 8, 10)
POOL = {"lightning bolt", "island", "mountain", "opt"}
BANNED = {"badgermole cub"}


def _write(tmp_path, name, payload):
    p = tmp_path / name
    p.write_text(json.dumps(payload), encoding="utf-8")
    return str(p)


# ── an older entry stays ──────────────────────────────────────────────────────

def test_an_older_entry_stays_for_a_reader_who_looks_further_back(tmp_path):
    """Until 4.5.0 these were cleared by date, so "this era and the one before" had no MTGO lists from the one before."""
    rows = {"pre": {"date": "2026-06-03", "new_cards": [{"card": "Badgermole Cub"}]}, "open": {"date": "2026-08-10"}, "nodate": {}}
    path = _write(tmp_path, "mtgo_classifications.json", rows)
    assert ve.clean_by_cards(path, "mapping", CUTOFF, data_dir=str(tmp_path), banned=BANNED)["removed"] == 0
    events = [{"date": "2026-08-08", "decks": [{"mainboard": {"Badgermole Cub": 4}}]}, {"date": "2026-08-16", "decks": []}]
    path = _write(tmp_path, "mtgo_challenge_latest.json", events)
    assert ve.clean_by_cards(path, "list", CUTOFF, data_dir=str(tmp_path), banned=BANNED)["removed"] == 0
    assert json.loads(open(path, encoding="utf-8").read()) == events


def test_what_was_cleared_by_date_comes_back_and_what_went_for_its_cards_doesnt(tmp_path):
    def ev(n, date):
        return dict(name="Standard League", url=f"https://www.mtgo.com/decklist/standard-league-{date}{n}", date=date,
                    event_type="5-0", players=1, decks=[dict(player=f"p{n}", url=f"u{n}", mainboard={"Opt": 60})])

    old, junk, now = ev(1, "2026-06-03"), ev(2, "2026-08-10"), ev(3, "2026-08-20")
    path = _write(tmp_path, "mtgo_5-0_latest.json", [now])
    cache = _write(tmp_path, "melee_deck_cache.json", {"new": {"mainboard": {"Opt": 4}}})
    classes = _write(tmp_path, "mtgo_classifications.json", {"x": {"archetype": "Mine", "date": "2026-08-20"}})
    park = tmp_path / "archive" / "through-2026-08-10"
    park.mkdir(parents=True)
    _write(park, "mtgo_5-0_latest.pre-era.json", [old, junk])
    _write(park, "melee_deck_cache.pre-era.json", {"theirs": {"mainboard": {"Badgermole Cub": 4}}, "modern": {"mainboard": {"Ragavan": 4}}})
    _write(park, "mtgo_classifications.pre-era.json", {"y": {"archetype": "Old", "date": "2026-06-03"}, "x": {"archetype": "No", "date": "2026-06-03"}})
    assert ve.bring_back(str(tmp_path), "Standard", {"theirs"}) == 3 and ve.bring_back(str(tmp_path), "Standard", {"theirs"}) == 0
    assert [e["date"] for e in json.loads(open(path, encoding="utf-8").read())] == ["2026-08-20", "2026-06-03"]
    assert set(json.loads(open(cache, encoding="utf-8").read())) == {"new", "theirs"}
    assert json.loads(open(classes, encoding="utf-8").read())["x"]["archetype"] == "Mine"
    ve.clean_deck_cache(cache, POOL, BANNED, CUTOFF, data_dir=str(tmp_path), older={"theirs"})
    assert set(json.loads(open(cache, encoding="utf-8").read())) == {"new", "theirs"}, "its event is still on file"


def test_the_decks_of_events_from_before_this_era():
    events = {"1": [dict(player1_deck_url="a", player2_deck_url="")], "2": [dict(player1_deck_url="b")]}
    assert ve.decks_before(events, [dict(tournament_id="1", by_date=True), dict(tournament_id="2", verdict="off-format")]) == {"a"}


# ── the publication-date trap ─────────────────────────────────────────────────
#
# An MTGO dump is stamped with the date it was published, not the date the games
# were played. The real 2026-08-10 Standard League dump is stamped on the ban
# date and three of its six lists run Badgermole Cub. A date-only filter admits
# it, because 08-10 is "in the era".

def test_an_in_era_event_full_of_banned_cards_is_still_pre_era(tmp_path):
    path = _write(tmp_path, "mtgo_5-0_latest.json", [
        {"name": "Standard League", "date": "2026-08-10", "decks": [
            {"player": "WOLF2222", "mainboard": {"Badgermole Cub": 4}},
            {"player": "BLASPHEMOUSACT", "mainboard": {"Badgermole Cub": 4}},
            {"player": "CLEAN", "mainboard": {"Opt": 4}},
        ]},
        {"name": "Standard League", "date": "2026-08-23", "decks": [
            {"player": "LATER", "mainboard": {"Opt": 4}},
        ]},
    ])
    rec = ve.clean_by_cards(path, "list", CUTOFF, data_dir=str(tmp_path),
                              banned=BANNED)
    assert rec["removed"] == 1
    assert rec["removed_by_banned_cards"] == 1
    kept = json.loads(open(path, encoding="utf-8").read())
    assert [e["date"] for e in kept] == ["2026-08-23"]


def test_a_clean_in_era_event_survives(tmp_path):
    path = _write(tmp_path, "mtgo_challenge_latest.json", [
        {"name": "Challenge 32", "date": "2026-08-16", "decks": [
            {"player": "A", "mainboard": {"Opt": 4}},
            {"player": "B", "mainboard": {"Lightning Bolt": 4}},
        ]},
    ])
    rec = ve.clean_by_cards(path, "list", CUTOFF, data_dir=str(tmp_path),
                              banned=BANNED)
    assert rec["removed"] == 0


def test_new_cards_is_deck_evidence_and_cuts_is_not(tmp_path):
    """`cuts` names cards the *reference* runs and the deck doesn't. Reading it
    as deck evidence would have deleted 23 good post-ban Jeskai Lessons rows."""
    path = _write(tmp_path, "mtgo_classifications.json", {
        "deck_ran_it": {"archetype": "Mono Green Landfall", "date": "2026-08-10",
                        "new_cards": [{"card": "Badgermole Cub", "count": 4}]},
        "stale_ref": {"archetype": "Jeskai Lessons", "date": "2026-08-16",
                      "cuts": [{"card": "Gran-Gran", "ref_count": 4}]},
    })
    rec = ve.clean_by_cards(path, "mapping", CUTOFF, data_dir=str(tmp_path),
                              banned=BANNED)
    assert rec["removed"] == 1 and rec["removed_by_banned_cards"] == 1
    assert set(json.loads(open(path, encoding="utf-8").read())) == {"stale_ref"}


def test_card_check_is_skipped_when_no_ban_list_is_supplied(tmp_path):
    path = _write(tmp_path, "mtgo_5-0_latest.json", [
        {"date": "2026-08-16", "decks": [{"mainboard": {"Badgermole Cub": 4}}]},
    ])
    rec = ve.clean_by_cards(path, "list", CUTOFF, data_dir=str(tmp_path))
    assert rec["removed"] == 0, "no ban list means no card verdict"


# ── card-based cleaning ───────────────────────────────────────────────────────

def test_deck_cache_drops_decks_running_a_banned_card(tmp_path):
    path = _write(tmp_path, "melee_deck_cache.json", {
        "a": {"archetype": "Izzet Prowess",
              "mainboard": {"Badgermole Cub": 4, "Island": 20}},
        "b": {"archetype": "Dimir Midrange",
              "mainboard": {"Lightning Bolt": 4, "Island": 20}},
    })
    rec = ve.clean_deck_cache(path, POOL, BANNED, CUTOFF, data_dir=str(tmp_path))
    assert rec["banned_decks"] == 1 and rec["removed"] == 1
    assert set(json.loads(open(path, encoding="utf-8").read())) == {"b"}


def test_deck_cache_drops_off_format_decks(tmp_path):
    """The 2026-08-29 rebuild produced 6 Modern references off this cache."""
    path = _write(tmp_path, "melee_deck_cache.json", {
        "modern": {"archetype": "Boros Energy",
                   "mainboard": {"Ragavan, Nimble Pilferer": 4,
                                 "Guide of Souls": 4, "Ocelot Pride": 4}},
        "std": {"archetype": "Dimir Midrange",
                "mainboard": {"Lightning Bolt": 4, "Opt": 4}},
    })
    rec = ve.clean_deck_cache(path, POOL, BANNED, CUTOFF, data_dir=str(tmp_path))
    assert rec["off_format_decks"] == 1
    assert set(json.loads(open(path, encoding="utf-8").read())) == {"std"}


def test_deck_cache_keeps_entries_it_cannot_judge(tmp_path):
    path = _write(tmp_path, "melee_deck_cache.json", {
        "failed": {"archetype": None, "failed": True, "mainboard": {}},
        "empty": {"archetype": "Unknown", "mainboard": {}},
    })
    rec = ve.clean_deck_cache(path, POOL, BANNED, CUTOFF, data_dir=str(tmp_path))
    assert rec["removed"] == 0, "never drop a deck blind"


def test_deck_cache_skips_when_it_has_nothing_to_judge_against(tmp_path):
    """No card pool and no ban list means no basis for a verdict. Say so and
    change nothing, rather than emptying the cache."""
    path = _write(tmp_path, "melee_deck_cache.json", {
        "a": {"mainboard": {"Badgermole Cub": 4}}})
    rec = ve.clean_deck_cache(path, None, set(), CUTOFF, data_dir=str(tmp_path))
    assert rec["removed"] == 0 and "skipped" in rec["test"]
    assert set(json.loads(open(path, encoding="utf-8").read())) == {"a"}


# ── safety ────────────────────────────────────────────────────────────────────

def test_dry_run_writes_nothing(tmp_path):
    payload = {"a": {"archetype": "X", "date": "2026-08-10", "new_cards": [{"card": "Badgermole Cub"}]}}
    path = _write(tmp_path, "mtgo_classifications.json", payload)
    rec = ve.clean_by_cards(path, "mapping", CUTOFF, dry_run=True,
                              data_dir=str(tmp_path), banned=BANNED)
    assert rec["removed"] == 1, "it still reports what it would do"
    assert json.loads(open(path, encoding="utf-8").read()) == payload
    assert not os.path.exists(path + ".bak")
    assert not os.path.isdir(os.path.join(str(tmp_path), "archive"))


def test_removed_entries_are_archived_not_deleted(tmp_path):
    path = _write(tmp_path, "mtgo_classifications.json", {
        "old": {"archetype": "Izzet Prowess", "date": "2026-08-10", "new_cards": [{"card": "Badgermole Cub"}]},
        "new": {"archetype": "Dimir Midrange", "date": "2026-08-20"},
    })
    ve.clean_by_cards(path, "mapping", CUTOFF, data_dir=str(tmp_path), banned=BANNED)
    dest = os.path.join(str(tmp_path), "archive", "through-2026-08-10",
                        "mtgo_classifications.pre-era.json")
    assert os.path.isfile(dest), "pre-era data must stay readable"
    assert set(json.loads(open(dest, encoding="utf-8").read())) == {"old"}


def test_the_original_is_backed_up_once(tmp_path):
    path = _write(tmp_path, "mtgo_classifications.json", {
        "old": {"archetype": "X", "date": "2026-08-10", "new_cards": [{"card": "Badgermole Cub"}]},
        "new": {"archetype": "Y", "date": "2026-08-20"},
    })
    ve.clean_by_cards(path, "mapping", CUTOFF, data_dir=str(tmp_path), banned=BANNED)
    bak = path + ".bak"
    assert os.path.isfile(bak)
    assert set(json.loads(open(bak, encoding="utf-8").read())) == {"old", "new"}
    first = open(bak, encoding="utf-8").read()
    ve.clean_by_cards(path, "mapping", CUTOFF, data_dir=str(tmp_path), banned=BANNED)
    assert open(bak, encoding="utf-8").read() == first, \
        "a second run must not overwrite the backup with already-cleaned data"


def test_unreadable_cache_is_reported_not_swallowed(tmp_path):
    p = tmp_path / "mtgo_classifications.json"
    p.write_text("{ this is not json", encoding="utf-8")
    before = len(ve.UNREADABLE)
    rec = ve.clean_by_cards(str(p), "mapping", CUTOFF, data_dir=str(tmp_path))
    assert rec is None
    assert len(ve.UNREADABLE) == before + 1


def test_no_cutoff_means_no_date_cleaning(tmp_path):
    """Without a resolved era there is no window, so there is no verdict."""
    payload = {"a": {"archetype": "X", "date": "2020-01-01"}}
    path = _write(tmp_path, "mtgo_classifications.json", payload)
    assert ve.clean_by_cards(path, "mapping", None, data_dir=str(tmp_path)) is None
    assert json.loads(open(path, encoding="utf-8").read()) == payload


# ── the orchestrator ──────────────────────────────────────────────────────────

def test_clean_source_caches_covers_every_file_a_consumer_reads(tmp_path):
    """The bug was scope, not logic. If a file drops off this list, an analysis
    silently reads decks from before a ban again. Each format has its own."""
    cub = {"Badgermole Cub": 4}
    _write(tmp_path, "mtgo_classifications.json", {"a": {"date": "2026-08-10", "new_cards": [{"card": "Badgermole Cub"}]}})
    for name in ("challenge", "5-0"):
        _write(tmp_path, f"mtgo_modern_{name}_latest.json", [{"date": "2026-08-10", "decks": [{"mainboard": cub}]}])
    _write(tmp_path, "melee_deck_cache.json", {"x": {"mainboard": cub}, "y": {"mainboard": {"Opt": 4}}})
    results = ve.clean_source_caches(str(tmp_path), "Modern", CUTOFF, POOL, BANNED)
    assert {r["file"] for r in results} == {"mtgo_classifications.json", "mtgo_modern_challenge_latest.json",
                                            "mtgo_modern_5-0_latest.json", "melee_deck_cache.json"}  # fmt: skip
    assert sum(r["removed"] for r in results) == 4
