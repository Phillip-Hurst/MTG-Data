# MTG Data

[![ci](https://github.com/Phillip-Hurst/MTG-Data/actions/workflows/ci.yml/badge.svg?branch=main)](https://github.com/Phillip-Hurst/MTG-Data/actions/workflows/ci.yml)

A web app for getting ready to play competitive Magic. It reads tournament results from
melee.gg, MTGO and mtgtop8 and tells you what you'll face, how your deck does against it, and
how far to trust that. Then it plays your list against the field thousands of times, and goes
through your own Arena games turn by turn.

It runs on your computer and opens in your browser. Your lists, notes and games stay with you.

![The page it opens on: your deck, the field you'll meet, your list beside the others, and what its pilots are changing](docs/img/prep.png)

## Start it

You need Python 3.10 or newer, and git.

```
git clone https://github.com/Phillip-Hurst/MTG-Data
cd MTG-Data
python mtg.py matchup-lab
```

On Windows you can double-click `Matchup Lab.bat` in place of the last line. Then pick a format.
It opens once the first lists are in, about 10 minutes, and the rest keeps coming behind it.

![The first time: pick a format to start with](docs/img/first-run.png)

MTGO's results come with that. Paper results come from melee.gg, which only answers a real
browser, so install one for it once:

```
pip install -e .
playwright install chromium
```

## How to use it

| You want to | Go to |
|---|---|
| Know what you'll face on Saturday | [Format, on the Prep tab](#prep-for-an-event) |
| See what's winning, and how sure that is | [Format, on the Decks and Matchups tabs](#read-the-format) |
| Find out if a swap helps your deck | [Simulate](#test-your-list) |
| Go back over your own Arena games | [Simulate, on Your games](#go-over-your-own-games) |
| Write down what you've learned | [Notes](#keep-notes) |
| Know what rotation takes from your deck | [Format, on the Rotation tab](#get-ahead-of-rotation) |
| Add a format, or bring it all up to date | [The format menu and Update data](#keep-it-up-to-date) |
| Take it with you | [The Android app](#on-your-phone) |

### Prep for an event

That's the picture at the top. Pick your deck, or paste your list and it works out which deck
you're on. It remembers both.

- **The field you'll meet:** how often you'll see each deck, your matchup with its range, and what
  that matchup is worth to you. The costliest is on top.
- **Your list beside the others:** staples you don't have, cards few people play, and where your
  numbers differ.
- **What its pilots are changing,** and the newest good results with what each one changed.

When you know the field, **Test plan** splits the practice matches you have time for. You play
more against decks you'll see often and matchups that aren't settled. It downloads a real list
for each one, and a log sheet.

![Test plan: 40 practice matches split across the expected field](docs/img/test-plan.png)

### Read the format

**Decks** has every deck's share, its last two weeks, its record and the range the true win rate
probably sits in. Click one for its matchups, the cards every list plays, and a real list to copy.

![Decks: share, last two weeks, record, 95% range and estimate](docs/img/format-page.png)

**Matchups** is the head-to-head grid with the matches behind each cell. **Cards** is what's
being played and what's rising. On **What to play** you set the field you expect, and every deck's
expected result moves with it. **Events** lists what went in and what was left out, with the reason.

### Test your list

This is the simulator. It plays your 60 against real lists people registered, with both sides
making plays, and shows you every game.

1. **Paste your list.** Moxfield, MTGO and Arena exports all work, and it checks the list is legal.
2. **Pick opponents.** The top of the field by share, or only the decks you tick.
3. **Add a swap.** Each variant is played with the same shuffles as your list, so what changes is
   the card.
4. **Press Run.** 1,000 games against 10 decks, with one swap, took 6 minutes on 4 cores.

![Setting up a run: your list, a swap, and the field to play against](docs/img/lab-setup.png)

The results give you the change with its margin. Here, a second Erode over Seam Rip costs 0.7 points,
and that's more than luck. The yellow lines are the simulator telling on itself: those decks win
more or less in it than they do in real events.

![Results: each matchup, and what the swap changed](docs/img/lab-results.png)

Open a matchup for how the games went. Every square is a game.

![One matchup opened: how the games went, and every game to click](docs/img/lab-games.png)

Click one to watch it. The arrow keys step through it, and Shift jumps a turn. Read a few before you
trust a number.

![A replay: the table, both hands, and the game log](docs/img/replay.png)

**Past runs** keeps all of them with their replays. Name one, say what you took from it, open it again
or set it up again.

![Past runs: each run's matchups on one scale](docs/img/past-runs.png)

**What it's good for:** comparing two versions of your list. It can't call a matchup. It picks the
right favourite 55% of the time, so take matchups from the Format page.

### Go over your own games

Paste your [untapped.gg](https://mtga.untapped.gg) profile link once, and it fetches your Standard and
Pioneer matches from Arena. Then it puts the simulator in your seat for every turn you played, with
the cards you had, and shows you where the two of you differ.

![The cards the simulator plays differently, with yours and its rate for each](docs/img/your-games-cards.png)

Open a card to see the turns, and a turn to see the table. What the simulator did is in the log
beside what you did.

![A turn from a real game, with the simulator's choice beside it](docs/img/your-games.png)

A gap is a question. The simulator can't see your plan or your bluff, and sometimes it's the one
that's wrong. Your opponents' names are never kept.

### Keep notes

A note for each deck, with its results at the top, beside your match reviews and play profile. The
decks people play most come first, so you can see which ones you haven't written about. They're
Markdown files on your computer, and Obsidian or any other editor opens them too.

![Notes: the field on the left, and a deck's note with its results at the top](docs/img/notes.png)

### Get ahead of rotation

It counts the spells and lands your list is about to lose, names cards that stay and do the same job,
and does it for every deck in the format. It won't guess who survives: we tested 3 ways of forecasting
that on 5 past rotations, and [all 3 failed](docs/rotation.md).

![Rotation: what leaves, what your list loses, and what each deck loses](docs/img/rotation.png)

### Keep it up to date

Press **Update data**. It reads every source again for every format you track, and shows each step.
You can close the page while it runs. The bars are the lists on file for each day, so a gap is
something you can see.

![Your data: each format's lists by day](docs/img/your-data.png)

Update at least every two weeks, because that's as far back as mtgtop8's list of events goes. The page
can do it by itself when you open it, if you turn that on.

You can also leave an event out of the numbers, or fix the name on one list. Your data lists what
you've changed, each with an undo.

### On your phone

There's an Android app in [android/](android/README.md), still a test app that you build yourself. It carries
the whole tool and the results you pack into it on your PC, and it updates on the phone the way the PC does.
A run's games go on when you leave the app, on three cores, with a notification while they play and when
they're done. While it reads melee.gg it shows how far it's got, and the page itself only if melee.gg asks
whether you're a person.

## New in 4.3

This started as scrapers that Claude read. 4.0 added pages to look at. With 4.3 you run the whole
thing from them.

- **Add formats and update data from the page.** You don't need a terminal once it's open.
- **Notes,** with search, editing and your results in them.
- **Past runs:** every simulation is kept, with its replays.
- **Your games:** your Arena matches, with the simulator in your seat.
- **Rotation:** what's leaving, for your list and every deck.

The [changelog](CHANGELOG.md) has the rest.

## With Claude

Everything above works by itself. If you use Claude, the plugin adds five skills that read the same
data and explain it.

```
/plugin marketplace add Phillip-Hurst/MTG-Data
/plugin install mtg-data@mtg-data
```

| Skill | What it does | Ask it |
|---|---|---|
| `mtg-tournament-analysis` | Reads the format: shares, win rates, matchups, what moved, and which cards are quietly performing | "What should I play this weekend?" |
| `deck-sim` | Runs the simulator and reads the results with you | "Is Spell Snare better than Force Spike in my deck?" |
| `vod-review` | Finds the decisions that decided a game. It asks what you were thinking before it grades one, and keeps a profile of your habits | "Why did I lose that match?" |
| `deck-check` | Fixes a deck that's under the wrong name | "This deck's labelled wrong" |
| `rules-check` | Quotes the Comprehensive Rules, with the rule number | "Can I respond to that?" |

Keep the clone as well: it holds your data, and a plugin update replaces the plugin's own folder.
[`CLAUDE.md`](CLAUDE.md) says which skill answers what.

## Why you can trust a number here

Tournament results are public and they are dirty. An event index says Standard and
the decklists say Modern. Pre-ban results sit in the same files as post-ban ones,
under the same names. One deck is filed under five names by five sites. A win rate
computed on that pool still prints to one decimal place, and it still reads like a
fact.

That happened here. In August 2026, 1,316 of 1,708 pairing rows in a "post-ban
Standard" pool didn't belong, among them a pre-ban event, a Modern team event and
an Artisan side event. Every script exited 0. A published note put a deck at 6.8%
of the metagame 17 days after one of its cards was banned.

Most of the code under the page is the answer to that.

### What it does about that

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

**Same data, same output.** `scripts/check_determinism.py` runs 29 offline
commands twice on a copy of real data under different hash seeds and compares
exit codes, output and every file written. Building it turned up three commands
that broke ties by set order, so the same data printed a different ranking each
run. All 29 match now.

Thirty-six rules like these are written down in [data quality](docs/data-quality.md),
each traced to the code that enforces it and the tests that pin it.

### What's been checked, and what came back

| Claim | Check | Result |
|---|---|---|
| A 95% range holds the truth 95% of the time | Made-up formats with known matchups, 200 of them, in five shapes | 95% on matchups in a format like Standard, 94% on a deck against the field. 89% when matchups are far more lopsided than Standard's. |
| Unnamed MTGO lists get the right deck name | Hide the name of every list an editor or an organizer named, and guess it from the rest | On the lists people named: it names 89% of them, and 94% of those names match. 71% and 71% with the era before included. The page warns under 85%. |
| Paper records are counted right | The Format page against the older win-rate report, written separately | The same wins and losses on all 27 decks both list |
| Same data, same output | 29 commands run twice under different hash seeds | Identical |
| The simulator plays Standard's cards | The top 22 decks, card by card, weighted by how much each is played | 97% play in full. The rest are named, with what's missing. |
| The simulator's decks win as often as the real ones | 805 real Standard matches, 1,487 Duel Commander ones | A deck's win rate misses by 11.7 points on average in Standard and 10.0 in Duel Commander. With that many matches, about 5 of those points are luck. |
| The simulator predicts a matchup | The same matches | No. It picks the right favourite 55% of the time in Standard. The Format page has the real results for that. |

### When the numbers are thin

It warns when a scrape stopped working, when results are old, when a file can't be read and
when a sample is too thin to rank. You can read paper alone, pro and major events alone, or
MTGO alone. Everything exports to CSV, and `python mtg.py format-view` prints the same
numbers in a terminal. `python mtg.py prep` does that for the Prep tab.

## From a terminal

Every step is also a command. `python mtg.py --help` lists them in the order data moves through them,
and the [user guide](docs/user-guide.md) covers each one. The ones you'd use most:

| | |
|---|---|
| `python mtg.py status` | What's stale or broken, and the command that fixes it |
| `python mtg.py refresh` | The same thing Update data does, for a schedule |
| `python mtg.py prep --list mylist.txt` | The Prep tab, as text |
| `python mtg.py rotation --list mylist.txt` | The Rotation tab, as text |
| `python scripts/setup_workspace.py` | Setup by questions, if you want your data somewhere else |

To work on the code, start with [CONTRIBUTING.md](https://github.com/Phillip-Hurst/MTG-Data/blob/main/CONTRIBUTING.md).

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
| [User guide](docs/user-guide.md) | Every page and command: install, updating, prep, testing a list, eras, the play profile |
| [The play profile](skills/vod-review/reference/play-profile.md) | The ledger's schema, the pattern registry, and the trend bar |
| [The Android app](android/README.md) | Building it, putting it on a phone, and how it differs from a PC |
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
