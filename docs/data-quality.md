# Data quality rules

Every number this project prints comes out of a pool of scraped tournament
results, and scraped results are dirty. Events get tagged with the wrong
format. Pre-ban results sit next to post-ban ones under the same file names. The
same deck turns up under five names. A win rate computed on that pool still
prints to one decimal place, and it still reads like a fact.

So the pool has rules. Each one below has an ID, the code that enforces it, the
tests that pin it, and the failure that made it necessary. A rule with no test is
marked as a gap.

## The failure that started this

On 2026-08-27 the melee.gg fetcher logged "Window start: 2026-08-10, post-ban"
and then scraped events that didn't belong. Among them were a pre-ban Standard
event (660 matches), a Modern team event (184 matches) and an Artisan side event
whose every card is Standard-legal. All of it landed in the combined Standard
files. The weekly snapshot reported Izzet Prowess at 6.8% of a "post-ban"
metagame, 17 days after Stormchaser's Talent, one of its cards, was banned.

Every script exited 0. In that pool, 1,316 of 1,708 pairing rows didn't belong.

## Rules

| ID | Rule | Enforced in | Pinned by |
|---|---|---|---|
| DQ-01 | Results are only compared within one **era**. An era starts at the later of the newest set release and the newest ban for the format; a ban and a release within 14 days count as one reset, on the earlier date. It's the same for every format. Until 4.3.1 all but Standard used a rolling window of weeks. The shipped set and ban lists always count, even when a data folder carries its own copy. | `core/era.py` `resolve_era` | `test_ban_and_set_release_within_a_fortnight_merge_to_the_earlier_date`, `test_star_trek_is_the_current_standard_era`, `test_a_set_the_shipped_file_misses_still_opens_an_era`, `test_banned_as_of_respects_the_window_start`, `test_every_formats_era_ends_on_a_set_or_a_ban` |
| DQ-02 | Discovery admits an event only if it has a parseable date inside the window and a matching format. Undated, unparseable and future events are skipped, never admitted by default. | `ingest/melee_search.py` | `test_an_event_with_no_readable_date_is_left_out_and_named`, `test_events_outside_the_window_unfinished_small_or_of_another_format_stay_out` |
| DQ-03 | An event is **off-format** if fewer than 50% of its cached decks are legal, where a deck is legal when at least 95% of its cards are in the format's card pool. The cards decide whether an event passes; an event's name can only add a reason to quarantine it (DQ-05, and melee.gg's own demo events). | `quality/validate_events.py` `judge_deck`, `validate_event` | `test_off_format_event_is_quarantined`, `test_clean_standard_event_passes`, `test_melee_demo_events_are_dropped` |
| DQ-04 | An event is **pre-era** if it was played before the window start, by the date melee gives it, or if 10% or more of its decks run a card banned as of the window start. One stale list is a player error; a tenth of the field is the wrong tournament. The ban test runs even when no card pool is cached. | `quality/validate_events.py`, `core/events.py` | `test_pre_ban_event_is_quarantined`, `test_one_stale_list_does_not_condemn_an_event`, `test_with_no_card_pool_a_pre_ban_event_is_still_caught` |
| DQ-05 | A **variant** event (Artisan, Pauper, Brawl, prerelease) is quarantined even though its cards pass, because its metagame is a different one. So is an event where almost no deck plays a rare, whatever it is called. | `quality/validate_events.py` `VARIANT_EVENT_RE` | `test_a_variant_event_is_quarantined_even_when_every_card_is_legal` |
| DQ-06 | A mixed-format team event keeps its in-format **seat** when per-player results exist, and is dropped whole when they don't. | `quality/validate_events.py`, `quality/combine_events.py` | `test_mixed_format_team_event_salvages_the_standard_seat`, `test_team_event_without_individual_results_is_dropped_entirely`, `test_the_seat_filter_drops_a_cross_format_pairing` |
| DQ-07 | Fewer than 5 cached decklists is too little evidence. The event is kept and flagged **unverified**, never silently confirmed. | `quality/validate_events.py` `MIN_DECKS_TO_JUDGE` | `test_thin_event_is_flagged_not_dropped` |
| DQ-08 | The combined pool is **derived**. One writer rebuilds it from the per-event files with the verdicts applied; nothing edits it in place, and a rebuild of unchanged input is byte-identical. | `quality/combine_events.py` `rebuild` | `test_rebuild_reads_the_per_event_files_not_the_previous_output`, `test_a_second_run_produces_an_identical_file`, `test_a_second_validation_run_does_not_shrink_the_pool` |
| DQ-09 | Quarantine is **reversible and sticky**. Files are renamed, never deleted; a re-scrape can't bring a quarantined event back, and neither can losing the verdicts; reversing a verdict restores it. | `quality/validate_events.py` `quarantine_event_files`, `quality/combine_events.py` | `test_a_scrape_cannot_reinstate_a_quarantined_event`, `test_a_quarantined_file_stays_out_when_its_verdict_is_lost`, `test_a_reversed_verdict_puts_the_live_file_back_in`, `test_quarantined_event_files_leave_the_matchup_glob` |
| DQ-10 | An **unreadable** input fails the step. The combined pool refuses to write; validation exits 1 and names the files, even when it also quarantined something. A missing file is absent, which is different. | `quality/combine_events.py`, `quality/validate_events.py` `read_csv` | `test_an_unreadable_file_refuses_the_write`, `test_an_unreadable_file_means_the_pool_was_not_judged`, `test_unjudged_beats_quarantined` |
| DQ-11 | Older results stay on file and the window leaves them out, so a reader can ask for them. The source caches lose only what the cards rule out: an MTGO event dated in this era that runs cards banned before it, and cached decks with banned or off-format cards that aren't from an older era's events. What's taken out is archived. | `quality/validate_events.py` `clean_source_caches`, `bring_back`, `analyze/format_view.py` `windows` | `test_an_older_entry_stays_for_a_reader_who_looks_further_back`, `test_deck_cache_drops_decks_running_a_banned_card`, `test_what_was_cleared_by_date_comes_back_and_what_went_for_its_cards_doesnt`, `test_removed_entries_are_archived_not_deleted`, `test_clean_source_caches_covers_every_file_a_consumer_reads`, `test_a_reader_can_look_as_far_back_as_theres_something_on_file` |
| DQ-12 | **Counting rules.** Byes and rows missing a deck are dropped. Win rate is wins over decided games; draws are excluded. A row whose winner matches neither player is dropped, never counted as a draw. A mirror match is a neutral entry: it counts toward the deck's games and meta share, and toward neither its win rate nor its match-win %. | `core/stats.py` `classify_row`, `win_pct`; `analyze/winrate_analysis.py` | `test_bye_is_dropped`, `test_draw_is_a_draw`, `test_unparseable_winner_is_dropped_not_a_draw`, `test_win_pct_excludes_draws`, `test_mirrors_move_neither_the_win_rate_nor_the_record`, `test_the_report_leaves_mirrors_out_of_match_win` |
| DQ-13 | **One alias table.** Every source's spellings fold together through one table, an alias may only point at a name in `config/archetype_names.json`, and no alias points at another alias. A name with no alias passes through as written. | `core/stats.py` `ARCHETYPE_ALIASES` | `test_aliases_resolve_to_names_the_vault_actually_uses`, `test_no_alias_target_is_itself_aliased`, `test_aliases_are_applied_to_every_source` |
| DQ-14 | **Label precedence:** a human ruling, then a confident classifier verdict, then the organizer's text, then dropped. Every drop is counted and reported. | `classify/deck_labels.py` | `test_override_beats_the_classifier`, `test_classifier_beats_organizer_text`, `test_unconfident_deck_falls_back_to_organizer_text_and_says_so`, `test_drops_are_reported_not_silent` |
| DQ-15 | A human correction reaches the columns the numbers are computed from, and survives the next scrape. | `classify/apply_corrections.py` | `test_corrections_reach_the_columns_the_matchup_matrix_reads` |
| DQ-16 | Archetype references have **one writer**. Malformed entries are rejected, pinned entries are never overwritten, and a full replace has to be asked for and backs up first. | `classify/refs_store.py` `save` | `test_no_script_writes_the_refs_file_directly`, `test_malformed_entries_are_rejected_not_written`, `test_pinned_references_are_never_overwritten`, `test_save_replace_needs_asking_for_and_backs_up` |
| DQ-17 | A week-over-week change is only reported when the two snapshots are comparable: enough players, and event pools that overlap. | `classify/deck_labels.py` `delta_is_honest` | `test_delta_refused_when_the_event_pools_barely_overlap`, `test_delta_refused_on_a_thin_sample` |
| DQ-18 | No snapshot is written from a pool that was never validated, was validated under another era, or was rescraped since. | `analyze/build_baseline.py` `validation_status` | `test_a_snapshot_is_refused_when_the_pool_was_never_validated`, `test_a_snapshot_is_refused_for_a_pool_validated_under_another_era`, `test_a_snapshot_is_refused_after_a_rescrape` |
| DQ-19 | Win rates carry their **uncertainty**: a 95% Wilson interval in the win-rate tracker, the archetype notes and the tier list. Matchup cells under 10 decided games aren't printed. | `core/stats.py` `wilson_interval` | `test_wilson_interval_matches_the_textbook_values`, `test_wilson_interval_at_the_matchup_floor_is_wide` |
| DQ-20 | **Same input, same output.** Ties break on a stable key, never on dictionary or set order. | `classify/cluster_shells.py`, `analyze/winrate_analysis.py`, `analyze/card_signal.py` | `test_a_shells_core_cards_break_ties_on_the_name`, `test_a_second_run_produces_an_identical_file`, and `scripts/check_determinism.py` against real data |
| DQ-21 | **Draft rounds are not the format.** The six draft rounds of a Pro Tour or World Championship carry no deck, so they count toward nothing. | `core/stats.py` `draft_rounds`, `settle_decks` | `test_draft_rounds_carry_no_deck`, `test_rounds_named_by_colour_with_the_same_lists_are_not_a_draft` |
| DQ-22 | **A source that didn't answer is a failure.** A fetch that can't read its page exits non-zero and records it in `scrape_status.json`, which `status` and the Format page show. An empty answer is never reported as a quiet week. | `core/events.py` `note_status`, `ingest/melee_search.py`, `ingest/fetch_mtgo.py`, `quality/status.py` | `test_a_page_with_no_cards_is_a_broken_scrape_and_says_so`, `test_a_failed_fetch_is_remembered_beside_the_data`, `test_status_says_what_is_broken_and_what_is_old` |
| DQ-23 | **One pool.** The Format page, Matchup Lab, `deck-sim`, `card-use` and `sim-check` read results and lists through one module, so a deck has one name and one share wherever it's shown. | `analyze/pool.py` | `test_the_lab_and_the_page_call_every_deck_the_same_thing`, `test_sim_check_reads_the_same_results_as_the_page` |
| DQ-24 | **A record counts only from a whole field.** An MTGO event counts for records when 90% or more of its players' lists are up. From a larger one only the top 8 bracket counts. League lists don't count toward a share, since MTGO picks them to differ. An unnamed list is named after its own era's lists, so a deck's record doesn't depend on the window a reader picks. | `analyze/pool.py` `_mtgo`, `countable` | `test_a_whole_mtgo_event_gives_records_and_its_bracket_only_matchups`, `test_the_top_32_of_a_larger_event_gives_no_records`, `test_league_lists_dont_count_toward_a_share_when_there_are_others`, `test_a_deck_has_one_name_whatever_window_is_asked_for` |
| DQ-25 | **One name per card.** MTGO sells the Spider-Man cards under other names: Superior Spider-Man is Kavaero, Mind-Bitten there. Other sets print a card under a name from somebody else's world: Paths of the Dead is Cavern of Souls. Every list is stored and read under the card's own paper name. A name that isn't on file is looked up on Scryfall. | `core/cardnames.py`, `config/mtgo_card_names.json`, `config/card_names.json`, `ingest/fetch_card_names.py` | `test_mtgos_name_for_a_card_is_the_papers`, `test_a_stored_list_is_read_under_paper_names`, `test_a_card_from_somebody_elses_world_is_the_card_it_is`, `test_a_name_nobody_knows_is_looked_up_once_and_kept` |
| DQ-26 | **A store that can't be read is never written over**, and never taken for an empty one. The step stops and names the file; the Format page says which file it couldn't count, and leaves out every paper result when the one it can't read says which events belong, when they were played or what their decks are. Each write goes to a file of its own and is swapped in. | `core/store.py`, `analyze/pool.py` `PAPER_NEEDS` | `test_a_store_that_cannot_be_read_is_never_written_over`, `test_a_file_that_wont_open_is_not_an_empty_one`, `test_a_damaged_index_costs_the_paper_results_and_says_so`, `test_two_runs_can_write_one_store_at_once` |
| DQ-27 | **A name has to hold one deck.** Sites agreeing on a name isn't evidence that it's right: all of them filed 126 Dimir Uldaros lists as Dimir Control. Two groups under one name that share less than half their cards are named apart, and two names no card tells apart are one. In between, a person is asked, if it matters. | `analyze/builds.py`, `analyze/pool.py` `one_deck` | `test_two_decks_under_one_name_are_named_apart_with_nobody_asked`, `test_two_names_for_the_same_cards_are_one_deck_unless_a_person_says_not`, `test_never_more_than_three_questions` |
| DQ-28 | **A name can't claim a color the deck doesn't play.** | `classify/colours.py` | `test_a_name_cant_claim_a_colour_the_deck_doesnt_play` |
| DQ-29 | **Nothing is a ruling until a person makes one.** A review note's lines start empty, and an empty line rules on nothing. | `classify/build_refs_from_melee.py`, `classify/apply_corrections.py` | `test_an_untouched_mislabel_note_rules_on_nothing` |
| DQ-30 | **A list with no sideboard on file says nothing about sideboards.** Our own mtgtop8 reader dropped every sideboard until 4.2.0, so 83 of the 672 Standard lists from two weeks in December 2026 had none. A share of sideboards is of the lists that came with one. | `analyze/card_use.py`, `analyze/prep.py` `_with` | `test_a_list_with_no_sideboard_on_file_says_nothing_about_sideboards` |
| DQ-31 | **An event counts once, however many pages it has.** mtgtop8 copies MTGO's events by hand, and did one twice. A page there whose players are nine in ten another event's is that event: MTGO's copy stays, since it has the records, or the newer of two pages when mtgo.com has none. | `analyze/pool.py` `_copies` | `test_an_event_mtgtop8_put_up_twice_is_one_event` |
| DQ-32 | **One player's name for a deck is checked against the cards.** Names on paper events are typed by hand. A list that shares 55% or less with the rest of its deck and 80% or more with another goes to the other, unless a person has ruled on it. | `analyze/pool.py` `_refiled` | `test_one_players_wrong_name_is_put_right` |
| DQ-33 | **An MTGO event is its number, whatever day its address says.** mtgo.com lists a Challenge under the day it was posted and moves it to the day it was played. Three were on file and counted twice. `data-check` compares who played what in every pair of events, so a double from any site shows up. | `ingest/fetch_mtgo_json.py` `one_each`, `quality/data_check.py` `_counted_twice` | `test_an_event_that_moves_to_another_address_is_still_one_event` |
| DQ-34 | **A page that can still change is read again.** An MTGO league gains lists after its day, so it's asked for until it's been read two days later. A Challenge that came without the size of its field is asked for too, because nobody's Swiss rounds count without it. After three weeks both are left as they are. | `ingest/fetch_mtgo_json.py` `complete` | `test_a_league_is_read_again_until_its_page_has_stopped_growing` |
| DQ-35 | **A site that's down or half up takes nothing away.** A copy with fewer lists never replaces one with more, a list that didn't load keeps what's on file, a month's listing is settled when two answers agree, and a second go that fails leaves the first one's result standing. | `ingest/fetch_mtgtop8_events.py`, `ingest/fetch_mtgo_json.py` `one_each` and `list_events`, `ingest/refresh.py` | `test_events_on_file_arent_fetched_again`, `test_an_event_that_moves_to_another_address_is_still_one_event`, `test_a_month_thats_over_is_listed_once`, `test_what_mtgo_left_out_is_asked_for_again_later_in_the_run` |
| DQ-36 | **The tool isn't checked against its own answers.** How often a name by likeness is right is measured on names an editor, an organizer or a person gave, and it says how many of those it couldn't name. | `analyze/pool.py` `by_likeness` | `test_an_unnamed_list_takes_the_closest_named_lists_name` |
| DQ-37 | **A fallback writes what its source would have.** Until 4.3.1 the MTGGoldfish fallback saved events with no cards, dates nothing could read, and dropped every event over 45 days old. Now a list with no cards isn't saved, dates are checked on the way in and on the way out, both routes go through one writer, and MTGO's copy replaces the stand-in. | `ingest/fetch_mtgo_json.py` `merge` and `read_store`, `ingest/fetch_mtgo.py` `goldfish_events` | `test_goldfish_stands_in_for_mtgo_with_cards_dates_and_nothing_lost`, `test_mtgos_own_copy_takes_the_stand_ins_place`, `test_what_the_old_fallback_left_behind_is_put_right` |
| DQ-38 | **One failure costs one thing.** A source that's down leaves the later steps working from what's on file, a format that breaks leaves the others, and the note is written either way. It's marked as a failure once the source has been out for three days. | `ingest/refresh.py` | `test_a_source_thats_down_leaves_the_rest_working_from_whats_on_file`, `test_one_format_that_breaks_doesnt_take_the_others_or_the_note_with_it` |

Paths are under `src/mtg_data/`. Tests are in `tests/`; `pytest -k <name>` runs one.

## What a run leaves behind

Each validation writes a report, and each rebuild writes a sidecar describing the
pool it produced. Between them you can answer "what's in this number" without
rerunning anything.

**`event_quarantine_<format>.json`** records when the run happened, the window it
judged against, the banned list at the window start, the thresholds it used, and a
verdict with a reason for every event.

**`melee_<format>_all_coverage.json`** records how many rows were available, how
many were kept, which events were dropped and why, and any files that couldn't be
read.

**Every archetype reference** carries how many decklists it was built from, where
they came from (melee.gg cache, MTGO classifications, mtgtop8 or a manual entry)
and the date it was last updated. That is what lets a merge decide which version
of a reference to keep.

Here is the coverage sidecar from a real run on 2026-10-12:

| | Pairings | Standings |
|---|---:|---:|
| Events in the folder | 53 | 41 |
| Events kept | 36 | 30 |
| Rows available | 2,877 | 2,976 |
| Rows kept | 1,795 | 585 |
| Dropped as off-format | 15 events | 9 events |
| Dropped as variant | 2 events | 2 events |

38% of the pairing rows that run scraped never reached a win rate.

## Gaps

These are the places the rules above don't reach yet.

- **The combined files carry no event date.** Each event's date is in
  `melee_events_<format>.json` since 4.0.0, and the validator and the Format page read it
  from there. The CSVs themselves still have a tournament ID and no date, so a reader
  that wants a window has to join the two.
- **No raw snapshots.** The scrapers parse as they go. If melee.gg changes what a
  page returns, there is no stored copy of the original response to diff against
  or re-parse.
- **1,094 pairing seats had no deck URL** in the pool as of 2026-10-12, so the
  scraper captured nothing to name them by. They're counted and reported as unnamed, and
  they shrink every sample.
- **The card pool fallback is permissive.** With no card pool cached, validation
  runs the ban test alone and says so, but off-format events get through. Setup
  builds the pool, so this only bites a hand-made data folder.
- **The determinism check needs real data.** `scripts/check_determinism.py` found
  the tie-breaking defects, and it runs against scraped data that isn't in the
  repo, so it isn't in CI.
