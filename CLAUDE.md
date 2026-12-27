# mtg-data — plugin guide

Read this before opening a SKILL.md. It's deliberately small. Detail lives in the
skills and their reference folders, not here.

**What this is:** a web app for getting ready to play Magic (`python mtg.py matchup-lab`, served from the
user's own machine), and five skills that read the same data. The user can do nearly everything on
the page: updating, prep, simulations, their Arena games, notes. Point them at it when seeing beats telling.

**Every step is a command.** Run `python mtg.py <command>` from the plugin root;
`python mtg.py --help` lists them in pipeline order. The code is in
`src/mtg_data/`, one subpackage per stage. A command is its module's name with
hyphens: `card_signal.py` is `card-signal`.

---

## Which skill answers this?

| You want to know | Skill | Because |
|---|---|---|
| What's winning, what moved, what's the matchup matrix | `mtg-tournament-analysis` | It reads the field. It never names a deck. |
| I'm playing this deck, what should I know | `mtg-tournament-analysis` | `prep`: matchups by what they're worth, your list beside the others, what's moved. The Format page opens on it |
| The numbers for that, at a glance | `mtg-tournament-analysis` | `format-view` prints them, `--csv` exports, and the Format page in Matchup Lab shows them. Its ranges and estimates allow for sample size |
| What does rotation take from the format, this deck, my list | `mtg-tournament-analysis` | `rotation`. It counts losses; it doesn't forecast, and `docs/rotation.md` says why |
| Is the data fresh, did a scrape break | any skill | `python mtg.py status`: what's stale or broken, and the command that fixes it |
| Bring the data up to date | any skill | `python mtg.py refresh`: every format, the steps the scheduled task runs. Or the Update data button in Matchup Lab, which runs it |
| Add, pause or remove a format | any skill | The format menu in Matchup Lab, or `scripts/setup_workspace.py` to add one. `core/workspace.py` writes the list |
| What do I know about a deck, what did I simulate | any skill | The user's notes: `Archetypes/` and the rest of the insights folder. Their past runs: `simulations/` in the format's folder. Matchup Lab shows and edits both |
| Leave an event out, or put one list's name right | any skill | The Events tab in Matchup Lab: `left_out.json` and `archetype_overrides.json` beside the data |
| Do the tools agree | any skill | `python mtg.py data-check`: one pool behind the page, the reports, the card report and the ledger |
| Which cards are quietly performing | `mtg-tournament-analysis` | `card-signal`, five lenses: rogue, deviation, trend, adoption, unnamed |
| What the field is boarding, week by week | `mtg-tournament-analysis` | `card-signal --lens adoption`. Reads sideboards, which nothing did before 2026-09-08 |
| This deck is under the wrong name | `deck-check` | It's the only thing that writes a label into the files the numbers read |
| Name this unnamed shell | `deck-check` | Analysis hands it over on purpose |
| Is this one deck or two, rename this deck | `deck-check` | `deck-rule`: one answer settles every list like it. The Format page asks the few that matter |
| Why did I lose that game | `vod-review` | Untapped.gg replay, YouTube VOD, or a pasted log |
| Which cards do I play differently from the simulator | `vod-review` | `arena get`, then `arena check`, or Your games in Matchup Lab. A gap is a question for the interview, never a grade |
| Was that the right line on turn 4 | `vod-review` | It grades decisions against the information you had at the time, after asking you what you were thinking |
| What are my recurring habits, am I rushing | `vod-review` | `play_log.jsonl` and `[C] Play Profile.md` in the insights folder, counted rather than remembered |
| Does this trigger go on the stack before or after | `rules-check` | The Comprehensive Rules, quoted with the rule number |
| Can my opponent respond to that | `rules-check` | Priority and the stack, `reference/rules-and-the-stack.md` |
| How does my list play, does this swap help, tap out or hold up mana | `deck-sim` | Seeded games against the format's top lists, or a goldfish. Compares variants; it doesn't predict results. `matchup-lab` runs the same games from a window, resumable |
| What does this card cost, what does it do | any skill, but verify on Scryfall | Hard rule below |
| What's a card worth | `mtg-price-check` | Separate skill. Not in this plugin. Point at it by name. |

**When two skills could answer, order matters.** A matchup matrix built on wrong
labels is worse than no matrix, so `deck-check` runs before analysis. A VOD review
that hangs on a rules question stops and asks `rules-check` rather than guessing at
priority.

---

## The data stack

Data flows one direction, and every stage writes a file the next stage reads. That
sounds obvious and it's the source of most of this project's bugs, so it's written
down.

```
melee.gg ──> fetch-melee ──> melee_<fmt>_<id>_pairings.csv   <- source of truth
                              melee_<fmt>_<id>_standings.csv
                              melee_deck_cache.json
                              melee_events_<fmt>.json      <- each event's date, size, name
MTGO     ──> fetch-mtgo       ──> mtgo_<tag>challenge_latest.json
             (plain HTTP)         mtgo_<tag>5-0_latest.json   (tag empty for Standard)
mtgtop8  ──> build-mtgtop8-baseline ──> archetype_refs.json
                                        baselines/meta_baseline_mtgtop8_<fmt>.json
         ──> fetch-mtgtop8-events   ──> mtgtop8_<fmt>_events.json, _standings.csv
         ──> fetch-named-lists      ──> mtgtop8_<fmt>_named.json   votes on names, counts toward nothing
duelcommander.org ──> check-dc-banlist  compares config/bans.json, --audit checks the decks
                                   |
                        validate-events   judges each event, renames the losers
                        audit-refs        checks the references are in-era and distinct
                                   |
                        combine-events    THE ONE WRITER of melee_<fmt>_all_*.csv
                                          rebuilds from the per-event files,
                                          verdicts applied, never in place
                                   |
    format-view, prep─┐
    winrate-analysis  │
    matchup-matrix    │
    update-archetypes ├─> analyze/pool.py: melee.gg events with their verdicts, MTGO records,
    build-baseline    │   every published list, one name per deck and per card.
    card-signal       │   The reports print format_view's numbers and do no counting of their own.
    card-use          │
    matchup-lab       │
    deck-sim          │
    sim-check        ─┘
```

**The combined CSVs are derived. Rebuild them; never edit them.**
`combine-events` is the only thing that writes `melee_<fmt>_all_*.csv`. It
reads the per-event files, applies the quarantine's verdicts and the seat
filter, and writes `melee_<fmt>_all_coverage.json` beside them saying which
events made it in. Before 2026-09-08 three scripts wrote that file with three
different definitions, and `validate_events` filtered it in place so each run
filtered the previous run's output: the standings file went 553 rows to 312 to
241 while 27 per-event files sat on disk.

**Every pairing consumer speaks the classifier's vocabulary.**
`classify/deck_labels.py` is the one place a tournament result becomes an archetype name:
override > classifier > organizer text > dropped. `resolve_pairing_decks` puts
the matchup layer on it too, which took distinct labels from 122 to 104 and
matchup cells at the 10-match floor from 8 to 14. For standings, a result whose
decklist isn't in the cache leaves the sample; for pairings, organizer text is
kept and counted separately, because a row records who beat whom.

**A pairing seat with no name and no deck URL cannot be recovered.** 775 of the
783 unnamed seats have neither, so the scraper captured nothing to look them up
by. That is a `melee_scraper.py` gap, not a naming one.

### Which file does a given consumer actually read?

| Consumer | Reads |
|---|---|
| `combine-events` | the per-event `melee_<fmt>_<id>_*.csv`, live and `.quarantined.csv` |
| `deck_labels` | `melee_deck_cache.json`, `archetype_refs.json`, `archetype_overrides.json` |
| `build-refs-from-melee` | `melee_deck_cache.json` |
| MTGO shares | `mtgo_classifications.json` |
| `format-view`, `prep`, the Format page, `winrate-analysis`, `matchup-matrix`, `update-archetypes`, `build-baseline`, `card-signal`, `card-use`, Matchup Lab, `deck-sim`, `sim-check` | `analyze/pool.py`, which reads the per-event files with their verdicts, `melee_events_<fmt>.json` for dates, `melee_deck_cache.json`, both kinds of published list, and `mtgo_classifications.json` |
| `play-profile` | `play_log.jsonl`, split on `format`, and it rewrites `[C] Play Profile.md` |

**This table is the whole point.** Fixing data means fixing the file the consumer
reads, not the one that looks canonical. On 2026-08-29 a correction that reached only
the deck cache would have left the matchup matrix reporting the old label forever,
because `mtg_stats.classify_row` reads deck names straight off the CSV row.

---

## Hard rules

**1. Verify every card on Scryfall before writing about it.** Every card, not just
unfamiliar ones. The cards you "know" from coverage or from a vault note are the
dangerous ones. Confident and wrong is worse than asking.

**2. Check the era before quoting a number.** Run `python mtg.py era`. An era is the
stretch over which results are comparable, and it ends on a set release or a ban. A
ban is the dangerous one: filenames don't change, archetype names don't change, and a
62% win rate against a deck that can't be registered still reads like a fact.

**3. Check the pool before quoting a number.** `python mtg.py status` says whether it
was validated for this era and when each source last answered. If anything is BROKEN,
say so and run the command it names instead of reporting the number.

**4. Card legality is necessary and not sufficient.** An Artisan side event passes
every card test and is not the format you're analyzing. So does a Modern team-trios
event on the seat records. Judge events by what they are.

**5. `config/archetype_names.json` is the vocabulary.** Those are the canonical names every
source resolves onto, through `mtg_stats.ARCHETYPE_ALIASES`. Point an alias at a name
the manifest doesn't carry and you split a deck instead of merging it. A test fails if
you try. The archetype notes are the user's, in `Archetypes/` in the insights folder. Not in the
plugin: an update replaces its folder. A refresh owns one section of each, `## Matchup data`,
and `core/notes.py` says which parts of any note are a refresh's. Code that writes one goes through
`notes.set_part` or `notes.keep_own`: until 4.3.0 a refresh cut off everything below its table.

**The tool names decks without asking.** `analyze/pool.py` names a list after the closest named ones, and
`analyze/builds.py` checks each name holds one deck. A person's answer is a rule: `deck_rules.json` beside the data
(`deck-rule`), over `config/archetype_rules.json`, which ships. A rule beats what a site called the list, and a ruling on
one list beats both. Don't build a queue for anyone to clear.

**6. Naming a deck is three steps.** Add the name to the manifest, write the note,
then add the alias. Never fewer.

**7. Shell scripts are strictly ASCII.** Windows PowerShell 5.1 reads a BOM-less file
as ANSI, and one em dash kills string termination. This has broken the pipeline twice.
A test now fails on any byte above 127 in a `.bat`, `.ps1` or `.cmd`.

**8. A script that does nothing looks exactly like one that worked.** Every data
defect in this project's history exited 0. Fail closed, and report the count of what
you processed.

---

## Adding a skill

The layout is `skills/<name>/SKILL.md`, so adding one moves nothing else. Two things
are required and both are enforced by tests:

1. **Every SKILL.md carries a `## Related skills in this plugin` table** naming every
   sibling and when to hand off. Adding a skill means updating all the others.
2. **The table names only actual siblings.** A skill that ships separately gets
   mentioned in prose, outside the table. `mtg-price-check` is the standing example.

Then add it to `REQUIRED` in `scripts/build_plugin.py` so a bundle missing it fails the build
rather than installing quietly, and to the table at the top of this file.

Run `pytest` and `ruff check .` before committing; CI runs both. `tests/test_plugin_structure.py` and the
sibling test in `tests/test_event_validation.py` discover skills from the folder, so
they'll tell you what you forgot.

---

## Where detail lives

| Topic | File |
|---|---|
| What it is, and why the numbers can be trusted | `README.md` and `docs/` |
| Install, setup, scraping, the full pipeline | `docs/user-guide.md` |
| Reading the format | `skills/mtg-tournament-analysis/SKILL.md` |
| Fixing labels | `skills/deck-check/SKILL.md` |
| Reviewing your own games | `skills/vod-review/SKILL.md` |
| The play ledger, the trend bar, what pace can be measured | `skills/vod-review/reference/play-profile.md` |
| Rules and the stack | `skills/rules-check/SKILL.md` and its `reference/` |
| Simulating your list | `skills/deck-sim/SKILL.md` |
| How we think and talk about Magic (role, fundamental turn, life as a resource) | `docs/strategy-lens.md` |
| How the sim decides what a card does | `docs/card-fidelity.md` |
| The canonical archetype names | `config/archetype_names.json` |
| What rotation tells you, and the forecasts that failed | `docs/rotation.md` |
| Version history | `CHANGELOG.md` |

**Keep this file under 2,000 tokens.** If an edit pushes past that, move something
into a skill instead. A router that grew into a manual stops routing.
