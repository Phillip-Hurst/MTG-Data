# User guide

How to install MTG Data, use each page, and run each part of the pipeline by hand. For a
quick look start at the [README](../README.md), and for how it works, the
[architecture](architecture.md).

## Install

You need Python 3.10 or newer, and git.

### 1. Open the page

```
git clone https://github.com/Phillip-Hurst/MTG-Data
cd MTG-Data
python mtg.py matchup-lab          # or double-click Matchup Lab.bat on Windows; python3 on macOS and Linux
```

It opens in your browser, at an address only your computer can reach. Pick a format and it makes the folders, fills it, and opens once the first lists are in, about 10 minutes.

![The first time: pick a format to start with](img/first-run.png)

Your data goes in a folder called `MTG Data` beside the clone. To put it somewhere else, or to answer questions in a terminal instead, run `python scripts/setup_workspace.py`. Details in [Set up local scraping](#set-up-local-scraping) below.

### 2. Add paper results

melee.gg only answers a real browser, so its scraper drives one. Install it once, and the next update reads paper events too:

```
pip install -e .
playwright install chromium
```

### 3. Add the skills to Claude (optional)

```
/plugin marketplace add Phillip-Hurst/MTG-Data
/plugin install mtg-data@mtg-data
```

Keep the clone. The plugin's own copy is replaced on every update, so your data can't live there, and the skills read what the clone has. Without any data they can still look up a rule or review a game you paste, and every question about the format comes back "no local data."

`python mtg.py status` says what you have, how old it is, and what to run next.

Prefer a file? `python scripts/build_plugin.py` builds `mtg-data.plugin`, a zip of the plugin layout, for installing from a local checkout.

---

## Local-first: where the clean data comes from

The scrapers run on your own machine. They pull the cleanest, most complete data (full melee round data, MTGO Challenge and 5-0 lists), and Claude reads what they produce.

| Source | What it gives | How it's fetched |
|---|---|---|
| melee.gg | Every round's pairings: win rates and matchups, on paper | A visible Chrome window |
| MTGO | Challenge and league lists, each Challenge player's record, and the top 8 bracket | Plain HTTP; a browser only if that returns nothing |
| mtgtop8 | Top finishers and their lists, paper and online | Plain HTTP |
| Scryfall | The legal card pool, rarities, and the list of sets | Plain HTTP |

What a session can fetch live, with no local data:

- **mtgtop8** renders as plain HTML, so it's the reliable live source: archetype meta share, the current decks to beat, and aggregate decklists. `scripts/setup_workspace.py` seeds a per-format baseline from it.
- **MTGO decklists and magic.gg results are JavaScript-rendered.** A page reader gets a loading shell instead of cards. The local MTGO fetch reads the data the page embeds, so card-level data comes from there.
- **melee.gg** pairings and standings, the data behind the matchup matrix and head-to-head win rates, are JavaScript-rendered and the API is OAuth-gated. They come only from the local scraper, which drives a real browser.

## Requirements

- Python 3.10 or newer.
- One third-party package: Playwright, which drives the browser for melee.gg. Everything else is the standard library. `scripts/setup_workspace.py` offers to install it, or do it yourself:

  ```
  pip install -e .
  playwright install chromium
  ```

- `pip install -e ".[dev]"` adds pytest and ruff, for the test suite and the lint check.

## Set up local scraping

**Windows**: double-click `scripts\setup.bat`, or run `python scripts/setup_workspace.py`.
**macOS / Linux**: `python3 scripts/setup_workspace.py`.

Setup will:

1. Check your Python version.
2. Offer to install Playwright and Chromium (melee.gg needs it, nothing else does).
3. Let you pick which formats to track. Type numbers or names, comma-separated (`1,2` or `Standard, Modern`).
4. Build a folder tree, one branch per format:

   ```
   <workspace>/
     Standard/
       scrapes/        melee + MTGO data lands here
         baselines/
       insights/       your notes and the tool's ([C] *.md, win-rate tracker, matrix)
         Archetypes/
         Snapshots/
         transcripts/
       simulations/    the runs Matchup Lab has played, one folder each
       scrape.bat / scrape.sh    one-click fetch for this format
     Modern/
       ...
   ```

5. Write an `mtg_workspace.json` manifest at the root so Claude knows where each format's data lives.
6. Fill each format (optional, asks first): the legal card pool, mtgtop8's archetype baseline and newest events, and the last two weeks of MTGO. That's enough for the Format page to open with shares, lists and MTGO win rates.

The workspace sits beside the clone by default, and every command run from the clone finds it there.

To add a format later, open Matchup Lab and pick it from the format menu, or re-run `scripts/setup_workspace.py`. Neither one clobbers a config you've tuned.

## Pull data

Press **Update data** in Matchup Lab. It brings every format you track up to date, and shows each step as it goes.

![Your data: each format's lists by day](img/your-data.png)

| On the sheet | What it tells you |
|---|---|
| The run | Each step, where it reads, how long it took last time and about how long is left. A step that reads hundreds of pages, the decklists or the events on melee.gg, shows its percentage and count, and the time left comes from how fast it's going. You can close the page: the update carries on. "Stop after this step" keeps what's been read. |
| On file, day by day | The lists on file for each of the last eight weeks' days, MTGO and paper apart. A dot is a day with nothing. The shaded part is before this era started. |
| Update, Pause, Remove | One format at a time. A paused format keeps its pages and is left out of updates. Removing one leaves its files on your computer. |
| Add a format | Makes its folders and fills it from nothing. It opens once the first lists are in, about 10 minutes, and the rest can take another half hour. mtgo.com turns a lot of pages away, so expect to update it again an hour later. |
| When to update | By hand, or by itself when you open the lab and a format's more than a day old. |

Your pages keep the numbers they had until a format is done, then change once.

**Don't leave it longer than two weeks.** That's how far back mtgtop8's list of events goes, and one that drops off before you update can't be read later. An update goes back page by page to the last event you have. MTGO and melee.gg keep theirs, so those catch up. If you don't open the lab that often, keep the schedule below.

**What each format has.** Standard, Modern, Pioneer, Legacy, Pauper, Vintage, and Premodern have MTGO, mtgtop8 and melee.gg. Duel Commander has MTGO and mtgtop8. Commander means cEDH tournaments, from mtgtop8 alone, which has the finishes and not who beat whom. So its pages show what's played, the lists, and how high they finished, with no matchups or win rates, and the simulator can't play it. Premodern's cards never change, so its results go back to its last ban.

The same thing in a terminal:

```
python mtg.py refresh
python mtg.py refresh --format Standard     # or just one
```

It ends with what worked and what didn't, and writes the same thing to `[C] Data Refresh.md` in your notes. Exit code 0 means everything came, 1 that a step failed, and 2 that it ran and something's missing.

**When a site's down**, each source has somewhere else to go:

| Source | If it doesn't answer |
|---|---|
| mtgo.com | The same site in a browser, then MTGGoldfish. Its copies have no records or bracket, and MTGO's own replaces them once it's back |
| melee.gg | It searches again after 20 and 90 seconds. Then it reads the events an earlier search listed and didn't get to. New events wait for the search |
| mtgtop8 | Each page is asked for three times. There's no second site for these |
| Scryfall | MTGJSON's card file, if the simulator has downloaded it lately, until Scryfall answers the next day |

The steps after a source that failed still run on what's on file. If that source last worked within three days, the run exits 2 and says so. Longer than that and it exits 1. A format that breaks doesn't stop the others, and a step that hangs is stopped after three hours.

To run the fetchers alone, open a format's folder and use its scrape script:

```
scrape.bat          (Windows)
./scrape.sh         (macOS / Linux)
```

It reads mtgtop8, then melee.gg, then MTGO, then validates what it got (below) and audits the archetype references. Data accumulates, so you don't re-scrape what you already have.

melee.gg asks two things the first time a browser opens it, its cookie notice and your location. The scraper takes necessary cookies only and declines the location.

**Events with more than one format** (the World Championship, a Pro Tour, a team event) aren't listed under any one format in melee's search, so add those by the number in the event's address:

```
python mtg.py melee-scraper 471980
```

Their draft rounds are recognised and left out.

**Unattended, on Windows**: `scripts\run_scheduled.ps1` is the version for Task Scheduler. It finds Python, keeps a log, and runs `refresh`: the format you give it first, then the others in the workspace. It waits up to 30 minutes for a connection, for a PC that's just woken up. If a site didn't answer, it goes back to that site 30 minutes after the rest is done. Only one refresh runs at a time. If you've pressed Update when the schedule comes round, the scheduled one says so and stops.

Under the hood the script sets three environment variables and calls the fetchers:

- `MTG_DATA_DIR` where scraped data is read and written
- `MTG_OUTPUT_DIR` where analysis notes are written
- `MTG_FORMAT` the format name melee.gg and MTGO expect (`Standard`, `Modern`, ...)

To run a fetcher directly, set those yourself. With none of them set, data and notes land in the checkout root, which `.gitignore` keeps out of the repo:

```
python mtg.py fetch-melee --format Modern --since 2026-05-01
python mtg.py fetch-mtgo --format Modern
```

`fetch-melee` flags: `--format`, `--since YYYY-MM-DD`, `--dry-run`, `--fetch-sets`.

## Prep for an event

Double-click `Matchup Lab.bat`, or run `python mtg.py matchup-lab`. The page opens on **Prep**. Pick your deck, or paste your list and it works out which deck you're on. Both are kept on your computer (`~/.mtg-data/prep.json`), one of each per format, so next time it opens on your deck.

![The Prep tab with a deck and a list in it](img/prep.png)

| Panel | What it tells you |
|---|---|
| The field you'll meet | Each deck you should expect, how often, and your matchup with its range. **Worth to you** is how much that matchup adds to or takes from 50%, given how often you'll see it, and they add up to your expected win rate. The costliest is on top. Green and red are for matchups whose whole range is on one side of 50%, and most weeks few are. |
| Your list beside the others | Cards most of them play and you don't, cards you play and few do, and where your numbers differ. It reads the last two weeks' lists when there are 12 or more. If the deck has two builds, you're set beside the one you're nearer to. |
| What its pilots are changing | Cards the deck has picked up or dropped in the last two weeks. |
| Newest good results | Top 8s and league 5-0s, each with what it changed from the consensus list: the 60 and the 15 the deck's pilots agree on most. "Copy it" gives you a real list somebody registered, the one most like the rest. |
| What's moved in the format | Decks and cards on their way up or down. |

A move is only shown when it's bigger than luck usually makes, so some weeks a panel says nothing has changed. With fewer than 3 lists on file there's no usual list to compare yours with, and it says that too.

The field starts as the last two weeks'. "Change the field" takes you to What to play, where you set the room you expect, and Prep follows. If you log your games with `vod-review`, your own record against each deck gets a column.

In a terminal:

```
python mtg.py prep --format Standard --deck "Azorius Momo"
python mtg.py prep --list mylist.txt                    works out which deck it is
python mtg.py prep                                      the deck and list the page has
```

## Test your list

The **Simulate** page plays your 60 against real lists from your data, and shows you every game. It's best at one question: is this version of my list better than that one?

![Setting up a run: your list, a swap, and the field to play against](img/lab-setup.png)

| Step | What to know |
|---|---|
| Your list | Paste or open a Moxfield, MTGO or Arena export. It checks the list is legal. It plays game 1, so the sideboard sits out. |
| Matchups | The top of the field by share, or tick the decks you want. Set your playstyle for one matchup here if it's different there. |
| Variants | Each one swaps cards into the same places in the library, so every version sees the same shuffles. `+ swap` puts 2 changes in one variant. |
| Run | More games make a smaller margin: about 3 points either way on a matchup at 1,000. With one swap against 10 decks that took 6 minutes on 4 cores. Before you press it, the page says how many games that is and about how long they'll take, from the last run's pace on each core. You can close the tab and come back. Stop stops every core before its next game. |
| How you play | Position is who's the beatdown: Aggro, Midrange or Control. Pacing is Tapout (spend it all every turn), Cautious (keep an answer up) or Adaptive (choose each turn). |

### Read the results

![Results: each matchup, and what the swap changed](img/lab-results.png)

- **Start with the variant's card.** It's the change over the whole field, with its margin, and it says when that's inside the noise.
- **Yellow lines are decks the simulator gets wrong,** from checking it against real events. The first card has your win rate without them.
- **Click a matchup** for how its games went and a square for each one. Under those are the games the swap turned around, which are the quickest way to see what a card did.

![One matchup opened: how the games went, and every game to click](img/lab-games.png)

### Watch a game

![A replay: the table, both hands, and the game log](img/replay.png)

The arrow keys step, Shift and an arrow jumps a turn, and Space plays it through. Hold the pointer over a card to read it. You see both hands, so it's easy to spot a card the simulator plays badly. If you find one, that number's worth less.

## Notes

The third page, **Notes**, has everything written about a format: a note for each deck, your match reviews, your play profile and the snapshots. They're Markdown files in the format's `insights/` folder. You don't need another program to read or change them, and Obsidian still opens the same files if you like it.

![A deck's note, with its results at the top](img/notes.png)

| On the page | What it does |
|---|---|
| Decks people play | The field in order of share. A picture means you have a note, a plus starts one. The bar on top is how much of the field you've written about. |
| A deck's note | Its share and record are read from today's results. Hold the pointer over a card's name to see the card. |
| Edit | Every section has its own, and "Edit the whole note" shows what it'll look like beside what you type. Ctrl+S saves. What you've typed survives a closed tab. |
| Rewritten at every update | The matchup table. An update replaces that section and nothing else in the note, so write under any other heading. |
| Find | Every word of every note. Press / to get there. |
| Delete | Goes to the bin at the bottom of the list, and comes back from there. Nothing empties it but you. |

If another program or the other PC changed a note while you were writing in it, saving says so and writes nothing.

## Past runs

Simulate keeps every run under **Past runs**: what you asked for, the results, and the replays. They're drawn on one scale, so you can hold one against another.

![Past runs, each with its matchups on one scale](img/past-runs.png)

- **Open** puts it back on the Results tab as it was. Click a game to replay it.
- **Set up again** fills in the list, swaps and options. The opponents' lists are the current ones, so the numbers can move.
- **Name or comment** is for what you were testing and what you took from it.
- **Keep the report as a note**, under the results, puts it with your notes.

Runs are in `simulations/` in the format's folder. A longer run of the same thing takes the place of the shorter one. Reports from before 4.3.0 are on the list too, without replays.

## Your games

Simulate has a **Your games** tab for Standard and Pioneer, the formats Arena has. It reads your games from untapped.gg, so you need their tracker running when you play.

1. Open your profile on mtga.untapped.gg and copy the address. It looks like `mtga.untapped.gg/profile/…/…`.
2. Paste it on the tab and press **Get my games**. The first time takes the newest two sets, about 2 seconds a match. After that it only reads what's new.

![The cards the simulator plays differently, with yours and its rate for each](img/your-games-cards.png)

| On the tab | What it does |
|---|---|
| Play my turns | Puts the simulator in your seat for every turn on file and plays each one 20 times. 41 matches took half a minute. |
| Cards the simulator plays differently | How often each of you casts a card when it's in hand with the mana there. The ones on top are apart by more than luck would do over that many games. Open a card to see the turns. |
| Matches | Press W or L to replay that game with your real draws. Beside each of your turns is what the simulator did there, and you can watch that too. |
| Write about it | Starts a review in your notes, with the turns the simulator played another way already in it. |
| Delete | Goes to the bin, and stays deleted at the next fetch. |

![One turn from an Arena game, with what the simulator did in the same seat](img/your-games.png)

**A gap is a question.** The simulator can't see a plan, a bluff or what you were playing around. It isn't told what the opponent held, and neither were you. Instants and flash cards aren't compared, because holding one for their turn looks the same as not casting it. Neither are turns the game ended in.

Everything stays in the format's `arena/` folder on your computer: about 15 KB a match, and no opponents' names. In a terminal:

```
python mtg.py arena get --profile <your profile link>    then just: arena get
python mtg.py arena list
python mtg.py arena check                                 --card "Superior Spider-Man" goes through one card turn by turn
```

## When a rotation's coming

The **Rotation** tab on the Format page counts what's about to leave: the sets, how much of the format goes, what your list loses, what each deck loses, and the jobs with nobody left to do them. Your list is the one on your Prep tab. Next to each card you lose is one that stays and does the same job. Check it before you build on it: the jobs are read from rules text.

![The Rotation tab](img/rotation.png)

It counts, and stops there. [What rotation tells you](rotation.md) has the three forecasts that failed.

## Put the data right

- **Leave an event out.** On the Format page, open **Events**, then the event. It's out of every number, on every page and in the simulator's opponents, until you put it back.
- **Rename one list.** Same place: hold the pointer over a deck's name and press Rename. To rename a deck everywhere, open the deck.
- **See what you've changed.** **Your data** lists it all, each with an Undo.

Nothing here deletes a result. The next update would read it again, and mtgtop8's list only goes back two weeks, so one you deleted might not come back.

## Read the format

```
python mtg.py matchup-lab                               the page (Matchup Lab.bat on Windows)
python mtg.py format-view --format Standard             the same table in the terminal
python mtg.py format-view --since last --csv out        this era and the one before, as CSV files (or all, or a date)
python mtg.py format-view --level paper                 melee.gg alone; also top (pro and major) and mtgo
python mtg.py card-use --sort rising                    the cards being picked up, and the decks they're in
python mtg.py rotation                                  what the next rotation takes from the format and each deck
python mtg.py rotation --list mylist.txt                what it takes from yours, and who stays to do each job
```

How to read a row:

| Column | What it is |
|---|---|
| Share | Of entries, not matches. A deck that wins keeps playing, so a share of matches flatters it. Someone who enters ten events counts ten times. |
| Last 2 weeks | Share now, and its move on the weeks before. Of entries when 300 or more are that recent, else of published lists. The move is in color when it's more than luck would do. Start here: the window's share is dominated by whatever big event opened the set. |
| 2-week record | Wins and losses in the same two weeks. If it's nothing like the whole record, the deck or the field has moved since. |
| Win % and range | The record, and where the true rate probably sits. The range counts a pilot's rounds as less than that many separate matches. |
| Estimate | The win rate after allowing for the sample. A deck at 70% over 10 matches lands near the field; one at 56.5% over 480 is put at 53.3%. |
| Over 50% | The chance the deck is a favourite against the field at all. |
| Top 8s | Out of its pilots who played an event of 32 or more. |

**Where a record comes from.** A deck's page splits it into paper and MTGO. An MTGO event counts for records when 90% or more of its players' lists are published. From a larger one, only the top 8 bracket counts, and the Events tab marks it. [Limitations](limitations.md#how-to-read-a-win-rate) has the reasons.

**The test plan.** Set the field you expect on What to play, then pick your deck on Test plan and say how many matches you have time for. The split follows how often you'll meet a deck times how unsettled the matchup is. "Download the lists" saves one real list for each, the one most like the rest, in a format Arena, MTGO and Moxfield read. "Download a log sheet" saves a row per match.

**How far back.** Every format opens on its results since the last set or ban. The first menu on the page looks further: one set or ban further back at a time, everything on file, or a day you pick. A wider range has more matches, and some of its decks can't be played any more.

**Right after a set or a ban** the era has little in it. Look further back with the menu. Simulate borrows lists from the weeks before, leaves out any with cards that are no longer legal, and says so.

### How far to trust the simulator

Simulate plays your list against these decks. Beside each one it shows how much of the deck the engine plays in full, when that's under 60%, and how its win rate there compares with real results, when that's been checked:

```
python mtg.py sim-check --format Standard --min-matches 1 --save
```

That plays the format's decks against each other and compares with the matches in your data folder. In December 2026 a Standard deck's win rate missed the real one by 11.7 points on average, and a Duel Commander deck's by 10.0. Single matchups are no better than a coin flip, so take those from the Format page.

Use the simulator for questions about your own list: does a swap help, how often do you have your third land and a play on turn 2, does holding up mana pay. Compare two versions, run enough games that the margin is smaller than the change, and trust a change that shows up against most of the field over one that rests on a single opponent. A swap can move several copies: `2 Spell Pierce -> 2 Spell Snare`.

---

## The pool has to be right before the numbers mean anything

Three things run automatically after a scrape. Each exists because the alternative failed quietly.

**`validate-events`** judges every event by its decklists. An event's name or metadata can add a reason to quarantine it, never a reason to keep it. Verdicts are `off-format`, `pre-era`, `variant`, `seat`, `unverified` or `ok`. Anything that fails is quarantined out of the combined CSVs and its per-event files are renamed to `*.quarantined.csv`; the previous combined files are kept as `*.pre-rebuild.csv`.

That guard is not hypothetical. In August 2026, 1,316 of 1,708 pairing rows in a Standard pool didn't belong: a pre-ban paper event, an entirely Modern team-trios event, and an Artisan side event whose every card is Standard-legal. Card legality is necessary and not sufficient. Every script exited 0, and a published note reported a banned deck at 6.8% of a "post-ban" metagame 17 days after the ban.

**`build-card-pool`** caches a format's legal cards from Scryfall, which is what the validator judges against.

**`fetch-cards`** writes the simulator's card file with only what the tool reads of each card: 4 MB, where MTGJSON's is 53. One download does for every format on a PC. The Android app keeps one format's cards at a time.

**`fetch-card-names`** reads the other names cards are printed under, so a list with Paths of the Dead in it is a list with Cavern of Souls. `build-card-pool` runs it too. When you paste a list with a name that's newer than your copy, Prep and Simulate look it up on Scryfall and remember it.

**`audit-refs`** checks `archetype_refs.json` is in-era, in-format, and free of labels that collide with each other. `--strict` exits non-zero. `--apply-aliases` collapses confirmed duplicates and backs up first.

```
python mtg.py validate-events --format Standard
python mtg.py build-card-pool --format Standard
python mtg.py audit-refs --strict
```

`build-baseline` refuses to write a snapshot when the quarantine report is missing, was built for a different era, or predates the last scrape. `--skip-validation-check` overrides it, and you should have a reason.

## Format eras, and what happens when cards get banned

The search window opens at the start of the current **era**: the later of the newest set release (`config/set_releases.json`, topped up from Scryfall whenever the card pool refreshes) and the newest banned and restricted announcement (`config/bans.json`). A ban and a set release inside 14 days count as one reset, anchored on the earlier date.

```
python mtg.py era
```

That prints where the window starts and why. A set release is the obvious break. A ban is the sneaky one, because the files keep their names, the archetype labels keep their spelling, and a win rate against a deck that no longer exists still reads like a fact.

When a B&R announcement lands:

```
python mtg.py refresh                   # opens the new era
```

Add the announcement to `config/bans.json` yourself first (effective date, format, cards, decks hit, the WotC link). Nothing auto-fetches it, and the whole split depends on that file being right.

Nothing needs moving. Older results stay on file, out of the new era's numbers, and the page can still show them.

MTGO is read back to the start of the era before this one, and at least `weeks_window` weeks (8, or 13 for Duel Commander) from the format's `mtg_config.json`. melee.gg is read from the start of this era, since each event takes minutes, and keeps what it has already read. To add older paper events:

```
python mtg.py fetch-melee --format Modern --since 2026-10-01
```

`archive-era` still moves a format's scraped files into `archive/through-YYYY-MM-DD/`, for when you want them gone. The page can't look back at what's in there.

## Build a meta baseline

Two ways, answering different questions.

**From mtgtop8, no scrape needed.** `scripts/setup_workspace.py` runs this, and you can re-run it any time:

```
python mtg.py build-mtgtop8-baseline --format Standard
```

It pulls the current metagame from mtgtop8 (server-rendered, no browser): archetype share into `baselines/meta_baseline_mtgtop8_<format>.json`, and a modal decklist per archetype into `archetype_refs.json` so the classifier has references on a fresh install. It's additive, so it never clobbers a reference you've refined locally. Re-seed after every ban and every set release.

On one run it took the unnamed share of a post-ban field from 42% to 24%.

**From your own scrape:**

```
python mtg.py build-baseline --label "Week 4, post-Spotlight"
```

Takes every player whose event's whole field is known, paper and MTGO, and appends a snapshot to `baselines/meta_baseline_<era_slug>.json`. A ban starts a new baseline file, so a week-over-week delta can't compare live decks against banned ones.

## Your play profile

`vod-review` does two things a one-off review can't. It asks, and it remembers.

**It asks.** Before grading a decision it flagged, it asks what the read was, what you were playing around, and whether a particular card was in the picture. That third question names a real card from the opponent's archetype, either from your own archetype note if you have built one or from `card-signal`'s rogue lens for cards the field has started playing that the note hasn't caught up to. It only asks if the deck actually plays the card, the card was live at that moment, and knowing about it changes the line. Otherwise it skips the question, because a manufactured trap teaches you to distrust the review.

The answers move grades, which is why they're collected first. A sound read whose line still lost is graded `correct`, and your answer is what proves it. Naming the right card and then making a play that ignores it is an execution problem rather than a judgement problem, and those need different practice.

**It remembers.** Every finding is appended to `play_log.jsonl`, one object per game, and `play-profile` counts it:

```
python mtg.py play-profile                 # roll up, rewrite the profile note
python mtg.py play-profile --validate      # check the ledger, write nothing
python mtg.py play-profile --dry-run       # print the profile, write nothing
python mtg.py play-profile --json          # the counts, for answering a question
```

What the counting buys you:

- **A habit needs 3 occurrences across 2 sessions before it's called a trend.** Two occurrences on one night is one bad night, so sessions are counted separately from games. Two go in a Watching section, named and counted with no conclusion drawn.
- **Every line carries its count and its dates.** "You're impatient with removal" is a vibe. "Spent removal on the first legal target 3 times across 3 sessions, 2 punts and a close, turns 3, 4 and 6" is something you can argue with.
- **Strengths clear the same bar.** A profile listing only leaks is the default failure of automated review and the reason people stop reading them. A habit that stops appearing moves to Faded with the date last seen, so a fixed leak stays visible as fixed.
- **Pace is measured or declared unmeasurable.** A YouTube VOD gives real seconds per turn from its timestamps; an untapped replay gives duration over turn count; a pasted log gives nothing and says so. MTGO and Arena logs carry no usable timing and none gets derived. Beyond that there are six proxy tells (tapped the wrong mana, cast before the land drop, missed trigger, and so on): one is noise, two in a game is a signal. Losing is never evidence about speed.
- **A count that is mostly confirmation says so.** The profile is read at the start of a review and written at the end, which makes it easy to find the habit you expected. Findings are formed from the game first, the profile is checked second, and anything found only on that second pass is flagged. A habit whose count is mostly flagged gets discounted in the note and is never offered as the thing to work on.

`kind` comes from a fixed vocabulary of ten decision types, for the same reason archetype names do: free text splits one habit spelled three ways into three habits. A line using anything else is rejected and reported rather than counted under a name nothing else uses, and the exit code says so (`0` clean, `1` couldn't run, `2` found lines it couldn't use).

**Your ledger and your profile stay on your machine.** They're a record of your own games. `.gitignore` and `scripts/build_plugin.py` both exclude them, and a test fails if that ever stops being true. The schema and the vocabularies are in [`skills/vod-review/reference/play-profile.md`](../skills/vod-review/reference/play-profile.md).

## Rules lookups

`rules-check` quotes the Comprehensive Rules rather than reciting them. `rules-lookup` finds the current dated CR text file on the WotC rules page, caches it in the checkout root, and refreshes after 14 days or when a newer one is published.

```
python mtg.py rules-lookup 117.3b            # one rule, verbatim
python mtg.py rules-lookup 704               # a whole section
python mtg.py rules-lookup --search "split second"
python mtg.py rules-lookup --glossary "deathtouch"
python mtg.py rules-lookup --version         # what's cached, and how old
```

Stdlib only, no browser. Every result prints the CR version alongside it, because the rules are revised with every set and an answer you can't date is an answer you can't re-check.

## Archetype names are a fixed vocabulary

`config/archetype_names.json` carries the canonical names. They *are* the vocabulary every source's deck names resolve onto, through `mtg_data.core.stats.ARCHETYPE_ALIASES`.

Point an alias at a name the manifest doesn't carry and you split a deck instead of merging it. A test fails if you try, and another fails if the alias table ever chains A to B to C.

**The archetype notes themselves don't ship.** `Archetypes/` in the format's insights folder starts empty. The notes are one person's reading of a metagame at a moment, they go stale the week the format moves, and you need none of them to run the plugin. `mtg-tournament-analysis` writes your own as you scrape; `deck-check` adds the name to the manifest when it names a new deck.

## Data freshness

Run `python mtg.py status`. It reports, for each format, when each source last answered, the date of the newest results, whether the pool was validated for the current era, and the command that fixes anything stale. More than 2 weeks old, run the scrape script. The Format page prints the same warnings above its table.

Data scraped before 4.0.0 has no event dates. A `fetch-melee` run dates most of it from melee's search; the Format page names what's left with the command for it (`melee-scraper --dates-only <ids>`).
