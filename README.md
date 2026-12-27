# MTG Data

[![ci](https://github.com/Phillip-Hurst/MTG-Data/actions/workflows/ci.yml/badge.svg?branch=main)](https://github.com/Phillip-Hurst/MTG-Data/actions/workflows/ci.yml)

Magic: The Gathering tournament results, from the scrape to a meta read you can
check, plus a reviewer for your own games that asks before it grades. A Python
pipeline pulls results from melee.gg, MTGO, mtgtop8 and Scryfall, decides which of
them belong, labels every deck, and turns what's left into win rates with their
uncertainty attached. It ships as a Claude plugin with five skills that run the
pipeline and explain what it found.

![The Format page: every deck's share, its last two weeks, record, 95% range and estimate](docs/img/format-page.png)

## The problem

Tournament results are public and they are dirty. An event index says Standard and
the decklists say Modern. Pre-ban results sit in the same files as post-ban ones,
under the same names. One deck is filed under five names by five sites. A win rate
computed on that pool still prints to one decimal place, and it still reads like a
fact.

That happened here. In August 2026, 1,316 of 1,708 pairing rows in a "post-ban
Standard" pool didn't belong, among them a pre-ban event, a Modern team event and
an Artisan side event. Every script exited 0. A published note put a deck at 6.8%
of the metagame 17 days after one of its cards was banned.

Most of this repo is the answer to that.

## How a number earns its place

**Events are judged by their decklists.** Every scraped event is checked against
the format's legal card pool and the ban list as of the era's start. Events that
fail are quarantined with a reason and kept on disk. On a run on 2026-10-12, 17 of
53 events were quarantined and 1,082 of 2,877 pairing rows never reached a win
rate.

**The pool is rebuilt from its sources every time.** One module writes the
combined pool, from the per-event files, with the verdicts applied. A rebuild of
the same input is byte-identical.

**Decks get named without a queue to clear.** A list nobody named takes the name of the
lists closest to it. Then the name itself is checked: if it holds two groups of lists that
share less than half their cards, they're two decks, whatever the sites say. You get asked
only when an answer would move a deck by a point or more of what's being played, and one
answer settles every list like it.

**Win rates carry a 95% range.** Ten decided games at 60% runs from 31% to 83%, and
every table prints that beside the number. The Format page goes further: its ranges
allow for one pilot playing many rounds, and its estimates pull a small sample toward
the field, so the top of the table isn't whoever got lucky in 12 matches.

**One pool.** The Format page, `prep`, `format-view`, `card-use`, Matchup Lab and the simulator
read one module (`analyze/pool.py`), which decides what each source can support. So do the
written reports and `card-signal` since 4.1.0, and `python mtg.py data-check` tests that they agree. A
melee.gg event has every pairing, so it counts for everything. MTGO prints the top 32: in
a 32-player event that's the whole field and every record counts, and in a 90-player one
those records would flatter every deck, so only the top 8 bracket does.

**Validation and snapshots fail closed.** Validation exits non-zero when it can't
read an event file. A snapshot is refused from a pool that was never validated,
was validated for another era, or was rescraped since. Each one says why.

**Same data, same output.** `scripts/check_determinism.py` runs 28 offline
commands twice on a copy of real data under different hash seeds and compares
exit codes, output and every file written. Building it turned up three commands
that broke ties by set order, so the same data printed a different ranking each
run. All 28 runs match now.

Thirty-six rules like these are written down in [data quality](docs/data-quality.md),
each traced to the code that enforces it and the tests that pin it.

## What's been checked, and what came back

| Claim | Check | Result |
|---|---|---|
| A 95% range holds the truth 95% of the time | Made-up formats with known matchups, 200 of them, in five shapes | 95% on matchups in a format like Standard, 94% on a deck against the field. 89% when matchups are far more lopsided than Standard's. |
| Unnamed MTGO lists get the right deck name | Hide the name of every list an editor or an organizer named, and guess it from the rest | On the lists people named: it names 89% of them, and 94% of those names match. 71% and 71% with the era before included. The page warns under 85%. |
| Paper records are counted right | The Format page against the older win-rate report, written separately | The same wins and losses on all 27 decks both list |
| Same data, same output | 28 commands run twice under different hash seeds | Identical |
| The simulator plays Standard's cards | The top 22 decks, card by card, weighted by how much each is played | 97% play in full. The rest are named, with what's missing. |
| The simulator's decks win as often as the real ones | 805 real Standard matches, 1,487 Duel Commander ones | A deck's win rate misses by 11.7 points on average in Standard and 10.0 in Duel Commander. With that many matches, about 5 of those points are luck. |
| The simulator predicts a matchup | The same matches | No. It picks the right favourite 55% of the time in Standard. The Format page has the real results for that. |

## Reviewing your own games

The other half of the plugin looks at one player instead of the field.
`vod-review` reads a game from an untapped.gg match log, a YouTube VOD, a pasted
log or screenshots, and finds the few decisions that decided it.

**It asks before it grades.** For each decision it flags, it asks what the read
was and what the player was playing around, at most three questions a match. A
sound read whose line still lost is graded correct, and only the player's answer
can show that.

**It judges the decision on what was known at the time.** A play that loses to the
one card that beats it is often right. A play that wins because the opponent had
nothing is often a punt.

**It counts habits instead of remembering them.** Every finding names one of 31
patterns in a fixed registry (`config/play_patterns.json`) and is appended to a
play ledger, one line per game. A pattern becomes a habit at 3 occurrences across 2
sessions; one bad night is one bad night. Strengths clear the same bar as leaks,
and a fixed leak stays visible as fixed.

**It flags its own confirmation bias.** The profile is read at the start of a
review and written at the end, which makes it easy to find the habit you expected.
A pattern found mostly because the profile predicted it is marked as such and is
never offered as the thing to work on.

Pace is measured from VOD timestamps or game durations, or declared unmeasurable;
it's never inferred from a loss. The ledger and the profile stay on the player's
machine.

## Getting started

You need Python 3.10 or newer and git. Nothing has to be installed first.

```
git clone https://github.com/Phillip-Hurst/MTG-Data
cd MTG-Data
python scripts/setup_workspace.py
```

Setup asks which formats to track, builds a folder for each one beside the clone, and
pulls the legal card pool, the current metagame, the newest tournament lists and the last
two weeks of MTGO with every player's record. Allow ten minutes a format, a little more
for one with a deep card pool: Scryfall limits how fast it can be asked, and mtgo.com is
slow. Setup also offers to install Playwright, which only the melee.gg scrape needs. Then:

| Next step | Command | What it needs |
|---|---|---|
| Open the Format page and Matchup Lab | `Matchup Lab.bat`, or `python mtg.py matchup-lab` | Nothing. MTGO's win rates are there at once; paper's come with a scrape. |
| Get paper results and matchups | `scrape.bat` or `./scrape.sh` in the format's folder | A browser: melee.gg only answers a visible Chrome window |
| Check it's all working | `python mtg.py status` | Nothing. Says what's stale or broken, and the command that fixes it. |
| Ask about the format | the `mtg-tournament-analysis` skill | A scrape, or the mtgtop8 lists for a first read |
| Review a game | the `vod-review` skill with a log, VOD or screenshots | Nothing. The ledger needs the workspace. |
| Look up a rule | the `rules-check` skill | Nothing |

Every pipeline step is also a command: `mtg --help` lists them in the order data
moves through them, and `python mtg.py --help` does the same with no install. The
[user guide](docs/user-guide.md) covers each one.

To add the skills to Claude:

```
/plugin marketplace add Phillip-Hurst/MTG-Data
/plugin install mtg-data@mtg-data
```

The plugin brings the skills; the clone holds your data. Keep both. A plugin update
replaces the plugin's own folder.

To work on the code, `pip install -e ".[dev]"` adds pytest and ruff.

## The Format page

One page for "what do I need to know before I start testing", served from your own
machine:

- **Prep**, where it opens: pick your deck or paste your list. You get your matchups against the
  field with what each one is worth to you, your list beside the ones people are playing now,
  the cards your deck's pilots are changing, and the newest good results with what each one
  changed. It remembers your deck.
- **Decks**: share by players, and share now. A set's first big event can fill its window:
  in late December 2026 the most-played deck in Star Trek's paper events was one the World
  Championship had been full of six weeks earlier, and 0.6% of that fortnight's lists. Then the win
  rate with its range, an estimate that discounts small samples, top 8s, and the trend by
  week. Click a deck for its paper and MTGO records, its matchups, the cards every list
  plays, and one real list to build, ready to copy.
- **Matchups**: the head-to-head grid, each cell with the matches behind it.
- **Cards**: what the format plays, main and side, in which decks, and what's rising.
- **What to play**: set the field you expect and every deck's expected result against
  it updates.
- **Test plan**: pick your deck and how many matches you have time for. It splits them by
  how often you'll meet each deck and how unsettled the matchup is, and downloads the
  lists to sleeve up and a log sheet.
- **Events**: what went in, what was left out, and why.

![The Prep tab: a deck's matchups against the field, a list beside everyone else's, and what its pilots are changing](docs/img/prep.png)

![The Test plan tab: practice matches split across the expected field](docs/img/test-plan.png)

It warns when a scrape stopped working, when results are old, when a file can't be read and
when a sample is too thin to rank. You can read paper alone, pro and major events alone, or
MTGO alone. Everything exports to CSV, and `python mtg.py format-view` prints the same
numbers in a terminal. `python mtg.py prep` does that for the Prep tab.

## The five skills

| Skill | What it does |
|---|---|
| `mtg-tournament-analysis` | Reads the format: meta share, win rates, matchup matrix, what moved week over week, and card-level signal across the field. |
| `deck-check` | Puts every deck under the right archetype name and pushes that name into the files the numbers are built from. |
| `deck-sim` | Plays your own list against the format's top decks, or alone, in any two-player constructed format, and compares swaps and ways of playing it. `Matchup Lab.bat` opens the same games in the browser, beside the Format page: pick a format, your list, matchups or the full meta, the games per matchup and variants, then replay any game step by step. |
| `vod-review` | Reviews your own games, interviews you about the decisions it flags, and keeps a play profile of your habits. |
| `rules-check` | Answers a rules question by quoting the current Comprehensive Rules with the rule number. |

[`CLAUDE.md`](CLAUDE.md) is the router between them.

## Architecture

```mermaid
flowchart LR
    src["melee.gg, MTGO,<br/>mtgtop8, Scryfall"] --> ingest["ingest"]
    ingest --> quality["quality<br/>judge, quarantine, rebuild"]
    quality --> classify["classify<br/>label or abstain"]
    classify -- abstains --> human["human ruling"]
    human --> classify
    classify --> analyze["analyze<br/>win rates with a 95% range"]
    analyze --> page["Format page and<br/>Matchup Lab"]
    analyze --> skills["Claude skills<br/>explain the result"]
    games["your Arena games,<br/>VODs, logs"] --> review["review<br/>ledger and profile"]
    review --> skills
```

Code computes every number. The skills decide which command answers a question,
read the files it writes, and explain the result. That keeps the arithmetic
testable.

More in [architecture](docs/architecture.md).

## Documentation

| | |
|---|---|
| [Architecture](docs/architecture.md) | The pipeline, where Claude sits, and the design decisions behind it |
| [Data quality](docs/data-quality.md) | The rules a result has to pass, traced to code and tests |
| [The classifier](docs/classifier.md) | How a deck gets its name, how well that works, and what it would take to trust it further |
| [Scope and limitations](docs/limitations.md) | What the numbers hold for, how to read them, and where they stop |
| [User guide](docs/user-guide.md) | Install, scrape, eras, baselines, the play profile, rules lookups |
| [The play profile](skills/vod-review/reference/play-profile.md) | The ledger's schema, the pattern registry, and the trend bar |
| [Changelog](CHANGELOG.md) | Every release, and the defect behind most of them |

## Limitations, briefly

The classifier's 93% agreement was measured on the decks its thresholds were tuned
on; there's no held-out test set yet. Most single matchups have under 15 matches behind
them inside one era, and the page shows how little that settles. The simulator is good for
comparing versions of a list whose cards it plays, and no good for predicting a matchup.
The scrapers break when melee.gg or MTGO redesign a page; `status` says so when they do.
[The full list](docs/limitations.md).

## Credits and legal

Card names, costs and oracle text come from [Scryfall](https://scryfall.com). If
you extend the card-lookup code, keep to their
[API guidelines](https://scryfall.com/docs/api).

deck-sim reads card abilities from [Forge](https://github.com/Card-Forge/forge)'s
card scripts, fetched with git at run time into the data folder and never copied
into this repo: Forge is GPL-3. The translator in `src/mtg_data/sim/forge.py` is
this repo's own.

Tournament data is read from melee.gg, MTGO, mtgtop8 and MTGGoldfish for personal,
non-commercial analysis. It stays on the machine that scraped it. melee.gg's terms
don't allow copying its content without written permission, and its API is for
organizers, so ask melee before using this for a team, a site or anything paid. Check
each site's terms before redistributing anything.

Magic: The Gathering is © Wizards of the Coast. This is unofficial Fan Content
permitted under the
[Wizards of the Coast Fan Content Policy](https://company.wizards.com/en/legal/fancontentpolicy).
Not approved or endorsed by Wizards. Portions of the materials used are property
of Wizards of the Coast LLC.

Code is released under the MIT License. See [LICENSE](LICENSE).
