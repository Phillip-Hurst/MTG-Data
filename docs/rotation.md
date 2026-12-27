# Rotation: what it counts, and what it won't tell you

`python mtg.py rotation` says what leaves, what each deck loses, and what stays to do each job.
It doesn't say which decks survive or which cards will rise. We tried to make it. This page is
what happened.

## What it counts

- **Leaving.** A card with a printing in a set that leaves and none in a set that stays or
  arrives. `config/rotations.json` names the sets. Commander decks, Special Guests and Mystical
  Archive don't make a card legal, so Bitter Triumph leaves with four newer printings behind it,
  and Escape Tunnel stays because it was in Teenage Mutant Ninja Turtles.
- **One vote a pilot.** Someone with 12 lists counts once.
- **Spells, then lands.** Decks rank on the nonland cards they lose. A deck needs 10 pilots.
- **Jobs.** Read from rules text by pattern: graveyard hate, sweepers, cheap counters. A card costs
  what it asks for to do the job, so Three Steps Ahead is a 3-mana counter. Check the cards it
  names before you build on one.
- **Shares.** Of lists, with one vote a player. More players than that have tried a card once.

## What we tested

Method fixed before looking, after a separate review of the first draft. The rotations of 2020,
2021, 2022, 2024 and 2025, with bans on 2020-08-03, 2022-10-10, 2025-06-30, 2025-11-10 and
2026-08-10, from a public archive of MTGO and melee.gg results. Windows stop at bans. An event
counts as after the rotation by what its lists hold, because online play rotates days before paper.

| Idea | Pass mark | Result |
|---|---|---|
| Decks that lose more spells lose more of their share | Negative in both 2024 and 2025, at 3 matching thresholds | **Failed.** -0.08 to -0.20 in 2024, 0.00 to -0.10 in 2025 |
| Cards rise into the slots that open: same color, type and mana value | Better than prior play alone in 4 of 5 rotations, p < 0.01 | **Failed.** 3 of 5, p of about 0.09. It helped in 2024 and 2025 |
| Decks rise when their bad matchups leave | Right direction in 75% of 10 windows, p < 0.01 | **Failed.** 2 of 10, p = 0.86 |

Two checks were added after those failed, so treat them as looking around, not as tests:

- **Decks shelved earlier that keep their cards.** One case in 2024 and 2025. It didn't return.
- **Does any leaving answer beat a deck?** 210 deck and answer pairs since the August 2026 ban,
  13,013 matches, compared inside the same opposing deck. 11 cleared 5% alone, luck would give 10
  or 11, and 6 of the 11 went the wrong way. None survived correction. The usual margin is 15
  points either way, so only a very big effect could have shown up.

**2022 is the exception to the first row.** Its correlation was -0.60 to -0.80, and that wasn't part
of the pass mark. 2020 and 2021 were near zero, like 2024 and 2025. To see what noise looks like,
we ran the same sum on six set releases where nothing left, pretending this rotation's cards had. It
gave anything from -0.39 to +0.37. So 2022 looks real, and the other four can't be told from nothing.

## What held up

| | Typical deck keeps | Most played deck |
|---|---|---|
| 2024 rotation (28% of played cards left) | 49% of its share | 13% to 5% |
| 2025 rotation (22% left) | 45% | 15% to 13% |
| Six set releases with no rotation, 2025 to 2026 | 62 to 80% | fell in 3, held or rose in 3 |

At all three matching thresholds, the rotations gave 41 to 56% and the releases 58 to 86%.

The two-year rotations of 2020 to 2022 took 42 to 47% of played cards, so they're a poor guide.
Their typical decks kept 39%, 47% and 73%. This rotation takes 25%.

## Limits

- A new set arrives the same day. Nothing here can tell "rose because X left" from "rose because
  Y arrived."
- After a rotation, a list is matched to the old deck whose surviving cards it shares most, and at
  least 40% of.
- Five rotations is a small sample, and only two are like this one.
