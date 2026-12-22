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
| `--policy` | `greedy` taps out every turn. `hold` keeps counter mana up once a threat is down. `plan` weighs each cast against what holding an answer is worth on their next turn. `control` and `adaptive` choose a posture each turn (below). `both` runs greedy and hold; `all` runs greedy, hold and plan |
| `--hold-weight` | `plan` only. How much a held answer counts against casting now. 1 by default; a comma list sweeps it (`0.5,1,1.5,2`). At 0 the planner plays exactly like greedy |
| `--one-layer` | The 2.6.0 response window: one counter per spell, no counter wars, no protection spells. For comparing old and new on the same seeds |
| `--opponents-plan` | The opponents use the planner too, so control pilots keep their counters up |
| `--respect-deadpool` | Against a Deadpool commander still in the command zone, hold creatures of 3+ mana and play control. Off by default: on a Kefka list it lost 28% → 12% against Deadpool (2026-12-20) |
| `--goldfish` | No opponent. Reports mulligans, land drops, threat timing and the commander on curve |
| `--games`, `--turns` | 1,000 games and 10 turns by default. 10,000 games settles a 1-point difference between variants |
| `--opponents`, `--min-lists`, `--since` | The top N pools, the smallest pool worth playing, and the date opponents' lists start (the era start by default) |
| `--pool` | A JSON pool to use instead of the scrapes: `{name: [{id, cards, commander}]}` |
| `--trace K` | Writes K turn-by-turn games per matchup into the report. Read a few before trusting a number |
| `--coverage` | Plays no games. Reports which cards the engine plays in full, for our list and each opponent pool |

It writes `[C] deck-sim <deck> <date>.md` and `deck_sim_<deck>_<date>.json` to
the format's insights folder. The exit code is 0 when it ran, 1 when it couldn't,
and 2 when it found a problem: an illegal deck, or no opponents to play.

## Playstyles and postures (3.2.0)

Read `docs/strategy-lens.md` before choosing a playstyle or explaining a result: role,
the fundamental turn and life as a resource are the terms every write-up uses. How a
card's behaviour is decided, and what "played in full" means, is in `docs/card-fidelity.md`.

A playstyle is set per matchup (Matchup Lab: the Playstyle column; `--vs "Brigid=control"`).
`control` and `adaptive` choose a **posture** every turn from the game in front of them
(`sim/strategy.py`). `adaptive` decides the **role** first, each turn: whoever's board kills first
is the beatdown; with no clock on either side, the list with more creature damage per card.

| Posture | When | What it changes |
|---|---|---|
| survive | their board kills us within two turns | recorded; plays as develop |
| control | a sweeper castable this turn or next, they're the creature deck, there's something to wipe, and their board is worth at least ours | holds back creatures the sweeper would kill; wipes for two or more, or one worth 8, or when low on life |
| race | we're the beatdown | as greedy: deploy and attack |
| protect | we're the control and have a threat that wins on its own (Sheoldred) | keeps answer mana up, as `hold` |
| defend | we're the control without one | creatures stay home when attacking lets more of their crack-back through; a threat goes down only with one answer still up, unless their clock is three turns or less |
| develop | `control` playstyle, nothing to wipe | as greedy |

In every posture but race, the defender takes even trades on blocks. `control` uses only the
control posture. Reports add "turns in posture X" and the **fundamental turn**: the first turn
we untap with a threat on the board, with how often that's by our turn 5.

**Measured on the Kefka list (2,000 games a matchup, 3.2.0 engine, 2026-12-22):** greedy 45.6%
wins and 30.5% losses; adaptive 41.5% and 30.2%. Adaptive spends about 3.5 turns a game in
defend and 3.7 in race, and reaches its fundamental turn a quarter turn later (4.9 against 4.65).
Most of the gap is the threat waiting for protection: without that rule adaptive scored 44.6% and
30.1%. At 14 turns greedy still leads, 60.3% to 58.4%. Greedy stays the default; the postures are
a framework to refine, and each change gets measured against greedy here before it's trusted.

## Matchup Lab: the same games in the browser

`python mtg.py matchup-lab`, or double-click `Matchup Lab.bat` on Windows, starts a
small server on this machine (`127.0.0.1:8765`, nothing leaves it but Scryfall image
lookups) and opens the page in the browser. It runs deck-sim's games with no time
limit and every core but one, and stops a few minutes after its last tab closes:

1. **Format:** the two-player formats with scraped lists on disk. Opponents are
   the scrapes since the era start, or a pool file (`{name: [{id, cards, commander}]}`).
2. **Your list:** open or paste a text export; it's checked for legality.
3. **Matchups:** the full meta (top N by share) or the decks picked, each with its
   own playstyle.
4. **Variants:** each variant is one or more swaps played together in the same library
   slots.
5. **Run:** games per matchup, playstyle, turns, cores. Results compare each variant to
   the list as is on the same seeds, with a 95% margin on the change, and list the games
   that came out differently.
6. **Replay:** any game, as is or with a variant, played again step by step on a table
   with the real card images (both hands shown), and the game log beside it. Read a few
   before trusting a number; it's the fastest way to spot a card the engine misplays.

The report goes to the format's insights folder as `[C] matchup-lab <deck> <date>.md`
with its JSON. Games are played in chunks of 200 and saved under `~/.mtg-data/lab`:
Stop keeps them, and any later run with the same list or swap, opponent lists,
playstyle and engine reuses them (more games, an added matchup, the list as is beside
a new swap). An engine change starts afresh. The numbers equal deck-sim's for the same
seeds. `--no-gui` runs it from the command line (`--vs` a matchup by name, repeatable);
`--port` and `--no-browser` change how the page is served.

When the user brings a matchup-lab report, read it like a deck-sim report: coverage
first, then variants against each other.

## Before running

1. **Check the era** (`python mtg.py era`). Opponents come from lists since the
   era start. If `config/bans.json` is behind a ban, the pool includes decks
   that can't be registered anymore. In Duel Commander, run
   `python mtg.py check-dc-banlist` first.
2. **Check the scrape is fresh.** `fetch-mtgo-json` and `fetch-mtgtop8-events`
   feed the pools. If the newest list is weeks old, say so.
3. **Verify every card you write about on Scryfall** (the plugin's hard rule 1).
   The sim's card data comes from MTGJSON and Forge's card scripts, and the
   report quotes them, but a claim in your write-up still needs checking.
4. **Forge's scripts need git and a network the first time.** deck-sim fetches
   them into `forge_cards.json.gz` in the format's data folder and refreshes
   weekly. Without them it says so and falls back to the oracle-text tagger,
   and coverage drops sharply. `--no-forge` forces the fallback, to compare.

## What it models, and what it doesn't

Models:

- London mulligan, keeping 2 to 5 lands with a cheap spell. No free first mulligan in any format, Duel Commander included (confirmed 2026-12-22).
- Land entry rules read from oracle text: shocks, fetches, checklands, fastlands, pathways, MDFCs, bouncelands, and Starting Town (untapped on your first three turns; its 1 life per coloured mana isn't charged).
- Commander tax.
- A stack on every spell: both players answer in turn until both pass, so counters get countered. Counters keep their real restrictions (mana value, colour, "not cast from its owner's hand", colourless only, only spells that target your permanents). Soft counters are paid at resolution if the controller can. "Can't be countered" is honoured.
- Protection cast in response: Veil of Summer, Surge of Salvation, Flare of Fortitude, phasing (Slip Out the Back, Galadriel's Dismissal), protection from a colour (Reverent Mantra, Brave the Elements). Removal locks its target when cast and fizzles if the target turned illegal.
- Targeted discard with its real restriction: Duress takes a noncreature, nonland card, Inquisition of Kozilek one with mana value 3 or less, and Dreams of Steel and Oil an artifact or creature, which it exiles along with one from the graveyard. A cast that finds nothing legal counts as a whiff.
- Ward paid in life (Hexing Squelcher), "spells you control can't be countered", Chaos Defiler's Battle Cannon on entering and dying, and The Wondrous Wasp's tap-and-blank.
- Instant removal before combat and at the end step, and sweepers when they kill more of the opponent's board. A sweeper with a choice (Toxic Deluge's X, Fire Magic's kicker, Extinction Event's odd or even) kills by the option it paid for.
- Card abilities from Forge's card scripts (see Card coverage): spells, modes, triggers, statics, replacements, equipment, protection from the board, tutors and reanimation, with Forge's own filters and amount formulas (Flow State's count, Fatal Push's Revolt).
- Zone events every card goes through: one graveyard move (`bury`), so Dauthi Voidwalker and Rest in Peace exile instead; one library search, so Opposition Agent takes what an opponent fetches.
- Planeswalkers: starting loyalty from the card; one loyalty ability a turn at sorcery speed, the one worth most now, with a loyalty point worth a point and a minus that would kill the walker charged the walker. Attackers that can finish a walker attack it unless the attack is lethal, and burn finishes one with that much loyalty or less.
- Activated abilities of permanents, from their scripts: costs in mana, tapping, sacrificing itself, life or a discard, once each a turn in the main phase when the effect is worth the cost, keeping up the mana an instant in hand needs. Pithing Needle names the opposing permanent with abilities worth most and stops it.
- Collective Brutality escalated with a spare card; Extinction Event by odd or even (both hand-coded).
- Evoke and pitch costs, delve, and "costs {N} less" clauses.
- Combat by the damage rules: first strike and double strike in their own damage step, deathtouch, indestructible, trample, lifelink, evasion and monarch. Attackers tap unless they have vigilance; defenders don't attack. Through 3.1.0 attacking was free and first strike was ignored.
- Under `plan`: holding a counter or removal for the opponent's next turn, judged from their commander, their hand size and the cards not yet seen; mana kept for Deadpool's sacrifice or Phoenix's bestow.

Doesn't model:

- Sideboarded games: it plays game 1 only.
- Multiplayer.
- Partner commanders.
- Holding a counter on purpose to protect our own spell. The stack will use leftover mana to fight for it, but the planner doesn't plan for that.
- Activated abilities at instant speed (all are used in our main phase), from hand or graveyard (channel, ninjutsu, unearth), or with costs beyond mana, tapping, self-sacrifice, life and a discard (sacrificing another permanent, removing counters). Planeswalker minus-X abilities (Ugin), and emblems.
- Attacks at a planeswalker that can't finish it, and blocks to protect one.
- Responses to activated and triggered abilities beyond Stifle-style trigger counters on Kefka.
- Player hexproof (Veil stops targeted discard in real games; here it doesn't).
- Combat tricks and bluffs.
- Menace attackers blocked by two creatures, and chump blocks before lethal is on board.
- What a hand-coded card's register entry lists under `missing` (`python mtg.py card-audit`).
- Opposing combo kills, and Uro or Phlage escape loops. Win rates against combo and control decks come out too high because of this.
- Life paid for mana: painlands, City of Brass, Starting Town. The mana is free here.
- Most activated abilities of lands and of repeatable permanents on the opponent's side: Maze of Ith, creature lands, Parallax Wave.
- Triggers with a condition checked as they resolve ("if a card left your graveyard this turn": Gau). They're skipped, and coverage counts the card as partial.

A card nothing reads plays as a plain permanent or a spell that does nothing.
Read the traces when a result looks odd.

## Card coverage

Every report opens with a coverage section, and the matchup table has a
"Their cards in full" column. Each nonland card gets one status:

| Status | Means |
|---|---|
| hand-coded | The engine names the card (an override, a SPECIAL entry or a branch of its own) and `config/hand_coded.json` records its code was checked against the card's text |
| hand-coded (unchecked) | The same, not yet checked. Not counted as played in full |
| read | Every block in the card's Forge script is played |
| partial | Some blocks are played; the report lists the rest by name (`api:TapAll`, `trig:Phase`, `ab:Pump`, `amount:X`, `param:...`, `temporary exile`) |
| ignored | None of its effects are played: a spell that does nothing, a blank permanent, a creature played as a body, or a planeswalker with loyalty and no abilities |

A card with no Forge script is read by the oracle-text tagger and marked so.

A pool where under 60% of the copies are played in full is flagged `(low)`,
and the run says so on the console. **Before trusting a matchup, read its
coverage.** A win rate against a low-coverage pool measures the engine's blind
spots as much as the deck.

**How cards are read (3.0.0).** `sim/forge.py` translates each Forge script
block by block into the engine's card fields and effect atoms, which
`Game.run_atoms` plays. Filters (`Creature.cmcLE3+YouCtrl`) and amounts
(`Count$Compare ...`) are read, not guessed: a condition it doesn't know never
matches, and an amount it can't evaluate is listed. Narrowing parameters it
doesn't handle (`Condition...`, `TargetValid...`) mark the card partial.
An exile that comes back later (Flickerwisp) isn't played as removal.

**Hand-coded cards (3.2.0).** A card `engine.py` names plays from that code, not its Forge
script, and until 3.2.0 that code was written from memory and never checked: Preordain played as
"look at three, take the best". `python mtg.py card-audit` lists every hand-coded card with its
oracle text, what Forge's script would play instead, and its `config/hand_coded.json` entry, and
exits 2 when the two drift. To retire hand-code: the audit marks cards whose script reads in full;
check the script plays the same, delete the code and the entry, add a test. To keep it: read the
oracle text against the code, fix any difference, and set `checked` to the date.

**Growing it.** Run `python mtg.py card-census --format "Duel Commander" --pool
<pool.json>`: it ranks untranslated blocks by the cards that need them and by
copies in the field, and reports the newest sets. Translate from the top: a new
branch in `forge.effect_atoms`, `_trigger_when`, `_static` or `_replacement`,
with its atom in `run_atoms` if it's new. Never write a branch for one card when
a block would do. Tests use scripts written for the tests in Forge's syntax
(`tests/fixtures/forge_scripts.txt`): Forge is GPL-3, so nothing of theirs is
copied into this repo.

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
- **3.2.0 changed every matchup number.** Combat follows the damage rules, attackers tap, blockers
  chump when facing lethal and stay home when attacking would lose the race. More games reach turn
  10 undecided, so wins and losses both fall: the Kefka list went from 58.2% to 43.2% wins with the
  same ranking of its variants. Rerun both sides of any comparison.
- **2.7.0 changed every matchup number.** The stack and the planner's
  damage term moved the Kefka field about 1 point. Don't compare a 2.7.0
  run with a 2.6.0 one; rerun both variants, or pass `--one-layer`.
- **Check the coverage before the number.** A swap that adds an ignored card
  measures a body or a blank, not the card. Run `--coverage` with the swap's
  card in the list first.
- **3.0.0 reads cards from Forge and plays planeswalkers.** Against the Kefka
  list the field went from 57.5% to 53.3% wins and 23.0% to 26.5% losses
  (2.7.2 to 3.0.0). Most of the drop is opposing planeswalkers that now act:
  Teferi, Time Raveler's static and bounce, Oko and Ugin. Rerun anything older.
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
