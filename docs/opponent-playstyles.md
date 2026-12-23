# How the opponents are piloted

Since 4.0.0 deck-sim and Matchup Lab play each opponent the way its pilots do, instead of tapping
out and attacking every turn. This page is the evidence and what the engine does with it. The table
is `OPPONENTS` in `sim/strategy.py`; the decisions are `Game.pilot` and `Game.go_for_lethal`.

## What we read (2026-12-22)

- **Duel Commander, 36 transcripts:** CoolStuffCon Dallas top 8, Duel for the Duals top 8, Relic Fest
  2026 feature matches, Dueling Grounds matches and podcast, DuelCast deck techs with leagues.
  YouTube rate-limited the rest of the list, all the French coverage included.
- **Duel Commander primers:** mtgcommand.app for Aragorn, Atraxa, Brigid, Deadpool, Glarb, Phelia,
  Slimefoot and Tifa; Cardsrealm on blue staples; the 2024 MTGO format guide.
- **Standard:** about 400,000 words of commentary already on file: SCG CON Portland and Milwaukee
  (US Regional Championships) and Pro Tour feature matches. Magic.gg's Pro Tour Lorwyn Eclipsed top 8.
- **Modern:** Magic.gg's Pro Tour Edge of Eternities top 8 only. No Modern broadcast was read, so
  Modern is the thin part of this page.

Transcripts were searched for pacing decisions (tapping out, mana up, playing around, sweepers, end
step) and those passages read. They weren't read end to end.

## What pilots do

| Habit | Evidence | In the engine |
|---|---|---|
| Wait for the shields to drop | "Cast it while they're tapped out" is the most repeated line in the Duel Commander footage. Aragorn's primer waits a turn against four open mana and a hand; Atraxa's waits against an open counterspell; Tifa and Brigid cast into tapped mana. The Pro Tour Edge of Eternities semifinal was decided by two players waiting for an opening | `patience`: a key spell (commander, planeswalker, threat of 3+ mana) waits 1 turn, or 2 for Atraxa, when the chance we hold a castable counterspell is 35% or more |
| Aggro doesn't wait | Cloud's pilots: "we play into every counter". Regional Championship commentary praises tapping out for the threat over sitting behind one | `patience` 0 for Cloud, Deadpool, Phelia, Slimefoot, Terra |
| Free spells aren't played around | Pilots say it of Subtlety and Force Spike, though several leave one mana for Force Spike or Mana Tithe when it costs nothing. Cardsrealm calls playing around Force Spike wrong in this format | Counterspells that need no mana don't count |
| Behind, play around nothing | Said in several matches | No waiting at 8 life or less, or facing a 3-turn clock |
| Hold creatures against sweepers | Phelia's primer: two threats, not three. Brigid, Slimefoot and Deadpool say the same against Atraxa and Tasigur. RC commentary: "he didn't overextend" | `hold_back` 3, or 2 for Phelia, only against a list with 2+ sweepers |
| Blue decks pass with mana up | Aragorn's primer: pass, decide at end step. Glarb, Atraxa and Satya play the same way | `adaptive` pacing |
| Protection stays up behind the threat | Tifa, Light-Paws | `guard` |
| Role changes with the matchup | Every primer read | `midrange` position rereads the role each turn |

A deck with no entry is read off its list: counterspells, sweepers, creatures and what they cost, and protection. Cheap
creatures make it a beatdown deck; creatures at 4 and 5 mana make it midrange, however many there are.
`strategy.pilot` has the cut-offs.

## Does it make the sim more accurate?

`python mtg.py sim-check` plays the decks against each other and compares with 1,487 real matches over 123
pairings (`config/real_results_duel-commander.json`: getpaird's Relic Fest events, 30 October to 1 November
2026). A game rate is turned into a best-of-three match rate first. Fit is log-likelihood against calling every
match a coin flip: higher is better, 0 is a coin flip.

| Duel Commander, 1,487 matches | Average miss by deck | Deck correlation | Right favourite | Fit |
|---|---:|---:|---:|---:|
| The pilots alone | 13.4 points | +0.12 | 43% | -448 |
| With the rules and mana fixed | 9.9 points | +0.26 | 56% | -176 |
| 4.0.0 | 10.0 points | +0.33 | 60% | -150 |

| Standard, 805 matches | Average miss by deck | Deck correlation | Right favourite | Fit |
|---|---:|---:|---:|---:|
| 3.1.0 (23% played in full) | 13.5 points | +0.17 | 48% | -303 |
| An unreleased build, before its cards were read (36%) | 17.7 points | -0.59 | 39% | -285 |
| 4.0.0 (97% played in full) | 11.2 points | -0.05 | 57% | -185 |

The Standard rows are 24 games a pairing. At the default 100, 3.1.0 gets 13.1 points, 53% and -327, and 4.0.0 gets
11.7 points, 55% and -211, which is what `sim-check` prints. About 5 points of the miss is luck: that's what a perfect simulator would show against 805 matches.
Two fixes did most of the work after the cards themselves. Nobody at 5 life or less could aim a removal spell, and
removal went to the biggest creature instead of the one that was winning the game.

- **The cards did the work, again.** Fixing affinity alone took Emry from 14% to 27%. The pilots are close to
  neutral.
- **A matchup percentage is still not a forecast.** However far the numbers are pulled toward 50%, they don't
  beat a coin flip. Real pairings mostly sit near 50/50 with 5 to 50 matches each, and past real results
  don't predict them either. A perfect simulator would only correlate about 0.43 with this data.
- **Correct rules and a better fit aren't the same thing.** Halfway through that work the deck correlation was +0.46.
  It fell when the evoke, menace and mana fixes went in, which are right by the rules. Some errors had been
  hiding others. With 16 decks a swing that size is also within noise.

| Too strong here | Sim | Real | | Too weak here | Sim | Real |
|---|---:|---:|---|---|---:|---:|
| Satya | 73% | 51% | | Emry | 23% | 52% |
| Aragorn | 69% | 52% | | Glarb | 32% | 51% |
| Deadpool | 66% | 49% | | Asmoranomardicadaistinaculdacar | 37% | 50% |

The strong ones are three-colour piles of good cards, which play well with simple decisions. The weak ones win
through sequencing the engine doesn't do well. Matchup Lab marks them.

Tried and dropped: making a guarded threat wait a turn for protection (Tifa fell 8 points, and pilots
cast her on turn 2 anyway), and sacrificing a creature wearing Deadpool's text early (Deadpool got better).

## Sources

- https://mtgcommand.app/primer/duel-commander/ (aragorn-king-of-gondor, atraxa-grand-unifier,
  brigid-clachan-s-heart, deadpool-trading-card, glarb-calamity-s-augur, phelia-exuberant-shepherd,
  slimefoot-and-squee, tifa-lockhart)
- https://mtg.cardsrealm.com/en-bz/articles/duel-commander-top-10-blue-staples-best-mana-base
- https://www.mtgo.com/news/mtgo-duel-commander-10102024
- https://magic.gg/news/the-top-8-of-pro-tour-edge-of-eternities
- https://magic.gg/news/the-top-8-of-pro-tour-lorwyn-eclipsed
- https://mwapl.github.io/dc-metagame/ (matchup matrix, read 2026-12-22)
- Transcripts: `transcripts/` (gitignored), by video ID
