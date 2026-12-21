---
name: deck-sim
description: Simulate the user's own Magic deck in any two-player constructed format, either against the format's top decks or alone (a goldfish), and compare versions of the list or ways of playing it. Reads a Moxfield, MTGO or Arena text export, checks it is legal, builds opponents from the real tournament lists this plugin scrapes, and plays thousands of seeded games with land drops, a response window for counters, removal, sweepers and simple combat. Use when the user wants to know how their list plays, whether a swap helps, how often they hit land drops or cast their commander on curve, which matchups are worst, or whether tapping out or holding up mana works better. Trigger on phrasings like "simulate my deck", "run 1000 hands", "goldfish this list", "test this swap", "is Spell Snare better than Force Spike in my deck", "how does my deck do against the top decks", "how often do I hit my land drops", "run it to turn 10", "should I tap out or hold up counters", or a decklist paired with a sim, test, or comparison.
---

# deck-sim

One job: play the user's list many times and say what changes when a card or a
play policy changes.

It doesn't predict match results. The opponents play simple rules and don't
combo off, so it's only good for comparing one version of the list against
another. Say that every time a win rate appears.

## Related skills in this plugin

| Skill | What it's for | Hand off when |
|---|---|---|
| `mtg-tournament-analysis` | Meta share, win rates, matchup matrices and card-level signal across the field | The user wants to know what the field is, not how their list plays in it. It's also the source of truth for which decks are "top": deck-sim reads the same scrapes, so run the analysis first if the scrape is old |
| `deck-check` | Gives mislabeled or unnamed decks the right archetype name | Standard and other 60-card pools are grouped by archetype name, so a pool full of "Unknown" means `deck-check` should run before this does |
| `vod-review` | Reviews the user's real games | The question moves from "how does this list play" to "how did I play it". The sim shows how often an answer was up; only a review shows whether it was used well |
| `rules-check` | Quotes the Comprehensive Rules | An interaction the sim relies on needs a ruling, for example whether Wash Away can counter a commander. Never settle one from memory |

`mtg-price-check` prices a Moxfield binder against Face to Face Games. It is a
separate skill and does not ship in this plugin, so point the user at it by name
rather than assuming it is installed.

---

## Run it

```bash
python mtg.py deck-sim --format "Duel Commander" --deck my_list.txt
python mtg.py deck-sim --format Modern --deck list.txt --swap "Spell Pierce -> Spell Snare"
python mtg.py deck-sim --format Standard --deck list.txt --goldfish --games 10000
python mtg.py deck-sim --format "Duel Commander" --deck list.txt --policy both --turns 10 --trace 3
```

| Flag | What it does |
|---|---|
| `--format` | Standard, Pioneer, Modern, Legacy, Vintage, Pauper, Premodern, Duel Commander. Commander and cEDH are four-player, so they run `--goldfish` only |
| `--deck` | The text export. A Moxfield plain export puts the commander after a blank line at the end, and that's read correctly. Otherwise pass `--commander` |
| `--swap 'OUT -> IN'` | A variant. Repeat it for several. Each swap goes into the same library slot, so every variant sees the same shuffles |
| `--policy` | `greedy` taps out every turn. `hold` keeps counter mana up once a threat is down. `plan` weighs each cast against what holding an answer is worth on their next turn. `both` runs greedy and hold; `all` runs all three |
| `--hold-weight` | `plan` only. How much a held answer counts against casting now. 1 by default; a comma list sweeps it (`0.5,1,1.5,2`). At 0 the planner plays exactly like greedy |
| `--one-layer` | The 2.6.0 response window: one counter per spell, no counter wars, no protection spells. For comparing old and new on the same seeds |
| `--opponents-plan` | The opponents use the planner too, so control pilots keep their counters up |
| `--respect-deadpool` | Against a Deadpool commander still in the command zone, hold creatures of 3+ mana and play control. Off by default: on a Kefka list it lost 28% → 12% against Deadpool (2026-12-20) |
| `--goldfish` | No opponent. Reports mulligans, land drops, threat timing and the commander on curve |
| `--games`, `--turns` | 1,000 games and 10 turns by default. 10,000 games settles a 1-point difference between variants |
| `--opponents`, `--min-lists`, `--since` | The top N pools, the smallest pool worth playing, and the date opponents' lists start (the era start by default) |
| `--pool` | A JSON pool to use instead of the scrapes: `{name: [{id, cards, commander}]}` |
| `--trace K` | Writes K turn-by-turn games per matchup into the report. Read a few before trusting a number |

It writes `[C] deck-sim <deck> <date>.md` and `deck_sim_<deck>_<date>.json` to
the format's insights folder. The exit code is 0 when it ran, 1 when it couldn't,
and 2 when it found a problem: an illegal deck, or no opponents to play.

## Before running

1. **Check the era** (`python mtg.py era`). Opponents come from lists since the
   era start. If `config/bans.json` is behind a ban, the pool includes decks
   that can't be registered anymore. In Duel Commander, run
   `python mtg.py check-dc-banlist` first.
2. **Check the scrape is fresh.** `fetch-mtgo-json` and `fetch-mtgtop8-events`
   feed the pools. If the newest list is weeks old, say so.
3. **Verify every card you write about on Scryfall** (the plugin's hard rule 1).
   The sim's card data comes from MTGJSON, and the report quotes it, but a claim
   in your write-up still needs checking.

## What it models, and what it doesn't

Models:

- London mulligan, keeping 2 to 5 lands with a cheap spell.
- Land entry rules read from oracle text: shocks, fetches, checklands, fastlands, pathways, MDFCs, bouncelands, and Starting Town (untapped on your first three turns; its 1 life per coloured mana isn't charged).
- Commander tax.
- A stack on every spell: both players answer in turn until both pass, so counters get countered. Counters keep their real restrictions (mana value, colour, "not cast from its owner's hand", colourless only, only spells that target your permanents). Soft counters are paid at resolution if the controller can. "Can't be countered" is honoured.
- Protection cast in response: Veil of Summer, Surge of Salvation, Flare of Fortitude, phasing (Slip Out the Back, Galadriel's Dismissal), protection from a colour (Reverent Mantra, Brave the Elements). Removal locks its target when cast and fizzles if the target turned illegal.
- Targeted discard with its real restriction: Duress takes a noncreature, nonland card, Inquisition of Kozilek one with mana value 3 or less, and Dreams of Steel and Oil an artifact or creature, which it exiles along with one from the graveyard. A cast that finds nothing legal counts as a whiff.
- Ward paid in life (Hexing Squelcher), "spells you control can't be countered", Chaos Defiler's Battle Cannon on entering and dying, and The Wondrous Wasp's tap-and-blank.
- Instant removal before combat and at the end step, and sweepers when they kill more of the opponent's board. A sweeper with a choice (Toxic Deluge's X, Fire Magic's kicker, Extinction Event's odd or even) kills by the option it paid for.
- Card selection by its text: Brainstorm draws 3 and puts back the 2 least useful cards (cast at their end step with spare mana, or on your turn with no land in hand; a fetch shuffles them away). Flow State takes 1 of 3, or 2 with an instant and a sorcery in the graveyard.
- Change the Equation's red-or-green mode, Narset's Reversal as a Remand for instants and sorceries (the copy isn't modelled), Appetite for Brains (mana value 4+, exiled), Strategic Betrayal (edict plus graveyard exile), and Collective Brutality escalated with a spare card.
- Evoke and pitch costs, delve, and "costs {N} less" clauses.
- Simple combat with evasion, deathtouch, lifelink and monarch.
- Under `plan`: holding a counter or removal for the opponent's next turn, judged from their commander, their hand size and the cards not yet seen; mana kept for Deadpool's sacrifice or Phoenix's bestow.

Doesn't model:

- Sideboarded games: it plays game 1 only.
- Multiplayer.
- Partner commanders.
- Holding a counter on purpose to protect our own spell. The stack will use leftover mana to fight for it, but the planner doesn't plan for that.
- Responses to activated and triggered abilities beyond Stifle-style trigger counters on Kefka.
- Player hexproof (Veil stops targeted discard in real games; here it doesn't).
- Combat tricks and bluffs.
- Opposing combo kills, and Uro or Phlage escape loops. Win rates against combo and control decks come out too high because of this.

Planeswalkers use simplified abilities. A card the tagger can't read plays as a
plain permanent. Read the traces when a result looks odd.

## Reading the numbers

- **Compare variants against each other; never quote a win rate as a prediction.**
  "Spell Snare counters Phelia 2.8 points more often" is a finding. "You win 49%"
  isn't one.
- **A single swap moves numbers by fractions of a point**, because one card is in
  about 1 opening draw in 10. Use 10,000 games before calling a difference
  under 1 point real.
- **Field numbers are weighted by meta share** among the pools played, not by the
  whole format.
- **On the planner (2026-12-21, Kefka list):** `plan` at weight 1 tied greedy
  on wins, lost 1.5 points less often and countered the commander 10 points
  more. Weight 0.5 was +0.4 on wins, inside the noise. Above 1 it held too
  much and lost wins. Greedy stays the default until a list shows `plan`
  winning more. The new lines (mana left up, answers used, end-step flash
  plays) show what a policy changed.
- **2.7.0 changed every matchup number.** The stack and the planner's
  damage term moved the Kefka field about 1 point. Don't compare a 2.7.0
  run with a 2.6.0 one; rerun both variants, or pass `--one-layer`.
- **2.7.2 changed every number again.** MTGJSON's Secrets of Strixhaven
  prepare cards made Lightning Bolt and Swords to Plowshares resolve to the
  wrong card once the card data was refreshed. Toxic Deluge and Fire Magic
  killed by the last option weighed, Brainstorm was never cast, and Flow
  State always took 2. Rerun anything that used those cards or a card cache
  downloaded after the prepare cards were added.
- **2.7.1 fixed discard.** Through 2.7.0, Dreams of Steel and Oil played as
  Thoughtseize, and Duress and Inquisition ignored their restrictions. A list
  with none of the three gives the same numbers on both versions; a list with
  any of them needs rerunning.
- **Goldfish land and mulligan numbers are the most reliable output**, because they
  depend on the fewest heuristics. Matchup numbers depend on the most.

## Tests

`tests/test_deck_sim.py` pins the checks the method passed before anyone read
a number from it:

- The land reader agrees with a hand-built manabase table.
- The mulligan rate matches an exact hypergeometric count.
- The same seeds give the same numbers.
- A same-slot swap changes nothing else.
- An illegal deck exits 2 without writing anything.
- The planner keeps Wash Away up against a castable Deadpool, taps out when
  nothing it holds can hit, reserves {3} for the Deadpool sacrifice, and at
  hold weight 0 plays greedy's games exactly.
- The planner deploys a blocker instead of holding when holding gets us
  killed.
- Counter wars, Veil of Summer, Surge of Salvation, Rebuff the Wicked,
  phasing, uncounterable removal and soft counters each have a fixed
  position. Nobody answers a stack that's already going their way.
- Each discard restriction takes only what it may and whiffs on a hand with
  nothing legal; Dreams exiles from hand and graveyard. Squelcher's ward,
  the Defiler's trigger and the Wasp's blank each have a fixed position.
