# Scope and limitations

What the numbers are good for, how to read them, and where they stop.

## What it's for

A player reading a Magic format's tournament metagame: what's winning, what the
matchups look like, which cards the field is adopting. And the same player
reviewing their own games: which decisions decided them, and which habits keep
turning up. Personal, non-commercial use. Nothing here should drive a
decision bigger than which deck to register on Saturday.

## The conditions the numbers hold for

| | In scope | Out of scope |
|---|---|---|
| Format | Standard, built and tested on it. Other constructed formats run through the same code with far less data behind them. | Limited (draft, sealed) |
| Sources | melee.gg events with published decklists; MTGO Challenge and 5-0 league lists; mtgtop8 meta share; Scryfall for card legality | Arena ladder win rates, except the player's own games in `vod-review` and Your games |
| Time | One format era: from the latest set release or ban to now | Comparisons across a ban or a rotation |

Outside those conditions the commands still run. The numbers stop meaning what the
docs say they mean.

## How to read a win rate

**Win rate is wins over decided games.** Draws are excluded from it; byes and
rows missing a deck name are dropped before counting. Match-win %, printed beside
it, counts a draw as half a win.

**Every win rate carries a 95% range** (a Wilson score interval). If the range
straddles 50%, this sample can't tell the deck from a coin flip. Ten decided games
at 60% runs from 31% to 83%, and that's what most single-matchup cells look like
inside one era.

**Cells under 10 decided games aren't printed**, and the archetype notes mark
anything under 20 as a small sample.

**Mirror matches are a neutral entry.** When both players are on the same deck,
the match counts toward that deck's games and meta share, and toward neither its
win rate nor its match-win %. Counted as a win and a loss, a mirror pulls a deck
toward 50%, and the most-played decks play the most mirrors. On the pool in the
author's checkout, 74 mirror matches had held the most-played deck at 60.2%; as
neutral entries it reads 62.7%.

In the win-rate tracker and the tier list the range is optimistic, for two reasons.
The Format page and `format-view` correct the first:

- **Matches aren't independent.** One player plays several rounds, so a strong
  pilot lifts their deck's number for every round they play. The Format page counts
  that and its ranges are wider for it. Swiss pairing also matches records against
  similar records, and nothing here corrects for that.
- **Only published lists are in the sample.** Events without decklists can't be
  labelled, and 1,094 pairing seats in the pool as of 2026-10-12 had no deck URL
  at all.

**MTGO records count only where nearly everyone's is there.** MTGO prints the top 32 of
a Challenge with each player's record. When 90% or more of the field is in that, the
records count. The few missing are the ones who did worst, and so are most of the lists nobody
can name. In Star Trek's first seven weeks 17 of 636 players weren't published and 32 had
no deck name, so the average deck wins 51.6% of its matches in those events and 51.0%
overall. The page says the figure when it's half a point or more off 50%. In a larger event
only the top 8 bracket counts, because each of its matches has a winner and a loser on file.
Leagues print 5-0 lists and nothing else, so they never count.

**MTGO records include mirrors, and paper ones don't.** MTGO publishes each player's total,
not who they played. A deck that's 10% of the field has about a tenth of its record
against itself, which pulls its MTGO win rate toward 50% by about that much.

**MTGO decks are named by this tool.** A list with no name takes the name of the lists most
like it, and the record goes with it. Tried on the lists an editor or an organizer
named, it gives a name to 89% and the same one 94% of the time. Some of the rest is two
sites calling one deck two things.

**A record over the whole era isn't today's deck.** On 2026-12-26 Four-Color Control was
214-174 since the set came out and 49-60 in the last two weeks. The Decks tab, `prep` and
`format-view` show both. Two weeks is a small sample, so read it as a reason to doubt the
long record, not as the new one.

**A few people play a lot of it.** 859 entries this era were 555 players at most, since one
person can have a name on MTGO and another on melee.gg. The ranges count
a pilot's matches as less than that many separate ones. Shares don't: someone who enters
ten events counts ten times.

## Known limits

**Scrapers break when sites change.** melee.gg retired the address this tool listed
events from in late November 2026, and every scheduled run for a month found nothing.
A fetch that can't read its source now exits non-zero and leaves a note that `status`
and the Format page both show. It still needs someone to look, and a fix when it
happens.

**melee.gg's terms.** They don't allow copying the site's content without written
permission, and its API needs the organizer's. This tool reads pages in your own
browser for your own use. Anything beyond that, a team, a website, a paid product,
needs melee's say-so first.

**The classifier falls behind a new set.** Seven weeks after Star Trek it was sure of 517 of
2,359 MTGO Standard lists. The Format page and Matchup Lab name lists by likeness instead,
so they don't wait for it, and so does `card-signal` since 4.1.0.

**Decks are named without anyone checking.** That's on purpose, and some names will be wrong.
A name that 4 of the 5 closest lists agree on matches the one a person gave 97% of the time,
and a best guess 77%. A deck needs 20 lists before its name is checked for a second one, so
a new deck can hide under an old name for its first week or so. Rename it on the Format page when you see it.

**One matchup is a small sample.** Star Trek's first seven weeks had 993 matches between the
decks on the page, spread over 343 pairings, and the most-played pairing had 20. Expect 15 points
either way on a matchup and 5 on a deck against the field. Forty matches of practice take
that from 5.3 to 4.9.

**The simulator can't predict a matchup.** It plays 97% of the top Standard decks' cards
in full, and against 805 real Standard matches a deck's win rate misses by 11.7 points on
average. Matchup by matchup it picks the right favourite 55% of the time, which is a coin flip.
Part of that is the evidence: most real pairings have fewer than 10 matches. Part is the
simulator. It plays game 1 only, and more than half of real games are played after
sideboarding. Creature decks do better in it than in real events (Selesnya Michelangelo by
25 points, Mono Green Landfall by 26) and some decks that win by sequencing do worse (Izzet
Mission by 58, on 35 matches; Jund Sacrifice by 22). Decks under half a percent of the
field have fewer of their cards coded. Matchup Lab shows how much of each deck it plays, and
each opponent's real and simulated win rate side by side. What it's for is comparing versions of one list, with the same opponents
and the same shuffles for each. `python mtg.py sim-check --format <format>` repeats the check
on your own data.

**Setting it beside your own games finds its mistakes as well as yours.** Over 89 of the author's
Arena games it cast exactly the same cards 55 to 59% of the time, depending on the playstyle it's
given. The biggest gap was the simulator's: it threw Superior Spider-Man out with nothing worth
copying. The opponent's unseen cards are dealt from the nearest list on file, 20 times over, so a
line that was right against what they really held can look wrong. It needs 8 chances with a card
before it says anything about it, and it never grades a turn. Arena only, and untapped.gg's feed
is unofficial: if they change it, the games you've fetched stay and new ones stop.

**Jeskai Artifacts loses every game in it.** Against real Dimir Uldaros decks it won 62% of 82
matches. The engine doesn't make Simulacrum Synthesizer's tokens or play United Battlefront, and
that's most of how the deck wins. Skip that matchup until it does.

**Some decks are only as named as the organizer made them.** A paper list with only its
colours for a name ("Dimir") goes with the lists most like it. When there are none, it keeps
its row, which can hold more than one deck, and the page marks it.

**Pro Tours, World Championships and team events have to be added by number.** melee's
search doesn't list an event with several formats under any one of them. See the
[user guide](user-guide.md#pull-data).

**mtgo.com goes quiet for minutes at a time.** A month's listing can come back with no events
in it, and then every new event is missing. A run asks for up to 6 minutes, at both of the
listing's addresses, and says so if it never came. It can't get what the site won't serve.

**The classifier hasn't been tested on held-out data.** Its 93% agreement figure
was measured on the same decks its thresholds were tuned on. See
[the classifier](classifier.md#how-well-it-works).

**The agent layer is held to its rules by instructions.** The skills tell Claude
which command answers which question and forbid quoting a number without checking
the era and the pool first. Nothing in code stops a model from writing a number it
didn't get from a command, and there are no automated evaluations of the skills'
behaviour yet. The tests check the skill files' structure only.

**Scraping etiquette stops at pacing.** The browser scrapers pause between
page actions and the Scryfall client backs off on a 429, but nothing reads
robots.txt or caps requests per minute. Scraped data stays on the machine that
scraped it: `.gitignore` keeps it out of the repo and the plugin bundle is built
from an allow-list.

**The play profile is one player's evidence.** A habit needs 3 occurrences across
2 sessions. That bar keeps one bad night from becoming a habit; it's a rule of
thumb with no statistical test behind it. Findings
come from a model's reading of the game and the player's own answers, so the
profile measures what the reviews found. It can't see what they missed.

**Some of the code is older than its standards.** `sim/engine.py` is one class in one file
of 7,400 lines, with the rarer mechanics in mixins beside it, and `review/play_profile.py` is 2,200. Splitting the engine by phase is the
next structural job; its tests cover behaviour, so they'd survive it. Most functions have no type hints and there's no type
checker in CI. Several modules resolve their data folder at import time, which is why
the tests patch module attributes. Config lookups differ between modules: some
check the working directory first, some the data folder, some only `config/`.

**One maintainer.** Built by one person, with Claude as a pair programmer
throughout.
