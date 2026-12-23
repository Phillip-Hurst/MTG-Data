# Card fidelity

How deck-sim decides what a card does, and how a card earns "played in full".
Every rule here came from a card the engine played wrong for a release or more:
Preordain picked the best of three, Dreams of Steel and Oil played as Thoughtseize,
Kolaghan's Command never aimed at a creature, and combat ignored first strike.

## The rules

1. **The card's oracle text is the spec.** Forge's script is how we read it. Code
   in `sim/` may decide only the choices a player makes (which target, which
   mode, keep or bottom, attack or hold). It never decides what the card does.
2. **An effect we can't play exactly is named.** The translator records it as
   `approx:<what>` in the card's unsupported list, and the card counts as partial.
   A repeated effect played once, Esper Sentinel's tax never offered, Teferi's sorcery speed played as "no spells on
   our turn": each is labelled. A silent approximation is a bug.
3. **A step with no effect is the only thing that may be skipped.** `NOOP_API` holds
   bookkeeping (Cleanup, StoreSVar, Reveal). Attach and ChooseColor were on it through
   3.1.0, which claimed every Aura and every colour choice as played; they now block.
4. **A keyword counts only when the engine implements it.** `KEYWORDS_PLAYED` lists
   them. Combat follows CR 510: a first-strike damage step, double strike,
   deathtouch as lethal damage, indestructible, trample assigning lethal to the
   blocker first, lifelink on damage dealt, attackers tapping unless they have
   vigilance, defenders never attacking.
5. **Hand-coded cards are registered.** `config/hand_coded.json` names every card the
   engine plays from its own code, why, and the date that code was last checked
   against the oracle text. Until `checked` has a date, coverage reports the card as
   "hand-coded (unchecked)" and it doesn't count as played in full. A test fails if a
   card is named in the engine and missing from the register. The cards coded in
   `sim/staples.py` and `sim/standard_cards.py` carry the same note beside their code:
   a `missing` entry there makes the card partial.
6. **Retire the code when Forge can read the card.** `python mtg.py card-audit` marks
   the hand-coded cards whose Forge script now reads in full. For those, play both,
   compare, delete the special case.
7. **Cross-check where it matters.** Before a result decides a list, play two or three
   matchups in Forge's own headless sim and compare. A gap between the two is a
   fidelity finding before it's a strategy one.

## What to do when a card looks wrong in a trace

Look up the oracle text on Scryfall first (plugin hard rule 1). Then find which of
the three sources plays it: `python mtg.py deck-sim ... --coverage` names it read,
partial (with the blocks), or hand-coded. Fix the translator for a read or partial
card; fix and re-check the register entry for a hand-coded one. Add a test with the
card's real text in the fixture. Saved Matchup Lab games are keyed by the engine
hash, so any of these fixes starts their games afresh.
