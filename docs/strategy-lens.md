# The strategy lens

How this plugin thinks and talks about Magic, from seven articles we treat as the
foundation. Every skill reads this before analysing a matchup, grading a play or
advising on a list. Each idea comes with what we count and where the code uses it.
Paraphrased; read the originals (links at the end).

## 1. Role is decided by the matchup, and rechecked every turn

Mike Flores, *Who's the Beatdown?* (1999). In a matchup, the deck with more damage
usually has to be the beatdown; the deck with more removal, or more counters and
card draw, usually has to be control. The player who takes the wrong role usually
loses. An aggressive deck can be the control deck against a faster one.

- **Count:** from both lists before the game, damage density (creature power plus
  burn), removal, and counters plus card draw. That gives a role prior per matchup.
- **Code:** `sim/strategy.py` chooses postures from the role, and the posture is
  rechecked every turn: a board can flip who has to be the beatdown.
- **Say:** every matchup write-up names who's the beatdown and why, in a line.

## 2. The fundamental turn

Zvi Mowshowitz, *Clear the Land and the Fundamental Turn* (2000). A deck's
fundamental turn (FT) is the turn it reliably wins; for control, the turn its plan
starts working and the early disadvantage stops mattering. Disruption is worth most
just before the opponent's FT, and a card that moves the opponent's FT up a turn is
close to unplayable. FTs can be fractional.

- **Our definition for control** (and for a midrange list like Kefka played as
  control): the FT is the turn we **untap with our threat on the board**. Before it we
  hold answers. When we have to, we tap out, or deploy with only one piece of
  protection behind the threat.
- **Count:** for proactive lists, the kill-turn distribution from goldfish runs
  (median and 25th percentile). For control, the first turn we untap with a threat
  down.
- **Code:** disruption is held for the turn before the opponent's FT. Reports show
  both FTs per matchup.
- **Say:** "their FT is 5, ours is 6: we need one turn of disruption to win."

## 3. Two currencies: cards and time

*Tempo and Card Advantage* (The Dojo, 1999). A player draws one card and plays one
land a turn, so there are two things to be ahead on: cards, and time (mana). Decks
lean toward one. A card that buys time (Memory Lapse) and one that buys cards but
costs time (Power Sink) suit different decks, and misreading which one your deck
trades in is how good cards get misplayed.

- **Count:** per turn, card parity (hand plus board) and mana used against mana
  available, for both players.
- **Code:** decisions move from one score (`card_value`) to a ledger in cards, mana
  and life (see 4), with the exchange rate set by the role.
- **Say:** a swap result names its currency: what it buys and what it costs.

## 4. Life is a currency

Mike Flores after Adrian Sullivan, *The Philosophy of Fire* (2004). Cards can be
counted in units of the opponent's life, so a card that died after dealing five can
have won its trade. Your own life is spent on purpose: fetches, Thoughtseize,
Necropotence. And a deck that always wins one turn late is a losing deck.

- **Count:** reach (burn in hand plus damage on board against their life), and life
  paid per game by source.
- **Code:** burn to the face or a creature, chump or take it, pay life or discard: all
  priced in the same ledger.
- **Say:** "a turn late" is a diagnosis. Losses that cluster one turn after our FT
  call for one turn of speed or one turn of disruption.

## 5. Hand disruption runs on a clock

Reid Duke, *Thoughtseize You* (2013). Thoughtseize trades one for one, doesn't
touch the board and costs life. It's strong against decks built on a few key pieces
and weak against redundant decks and once hands are empty. Cast it just before the
opponent can use the card, after your own time-sensitive plays. Look for a hole to
exploit; failing that, take the most powerful card.

- **Count:** the share of a game's cards that were in the opening hand, per matchup;
  and how redundant the opponent's key effects are.
- **Code:** discard is timed for the turn before their FT, after our threats, and
  targets the hole first, then power.
- **Say:** whether a discard spell is a combo-matchup card or a blank in topdeck mode.

## 6. Cantrips get better with patience

AJ Sacher, *Pondering Brainstorm* (2010). Brainstorm gains from every turn of
information you wait for; casting it on turn 1 is usually a mistake. Cast it with a
shuffle available and two cards you want gone, sooner when behind and later when
ahead. When discard is coming, put back what you need soonest on top.

- **Count:** turn cast, whether a shuffle was available, what went back and whether
  it was shuffled away.
- **Code:** Brainstorm, Ponder and Preordain get timing rules from that checklist.
- **Say:** vod-review grades cantrip timing against the same checklist.

## 7. Play rate is about people

Patrick Chapin, *Information Cascades in Magic* (2006). Players copy what earlier
players chose, so a deck's share can climb with no edge behind it. Copying is a good
bet for one player and a bad one for the group, and a weaker deck can be the right
pick when it beats the popular one.

- **Count:** share and results side by side per archetype over the era. Share rising
  while win rate or conversion stays flat is a cascade flag.
- **Code:** reports give win rates unweighted and weighted by meta share, side by
  side, so share can't hide a bad matchup.
- **Say:** a deck's popularity is never evidence that it's good.

## Sources

- Mike Flores, Who's the Beatdown? https://articles.starcitygames.com/articles/whos-the-beatdown/
- Zvi Mowshowitz, Clear the Land and the Fundamental Turn. https://articles.starcitygames.com/articles/clear-the-land-and-the-fundamental-turn/
- Tempo and Card Advantage (The Dojo). https://articles.starcitygames.com/articles/tempo-and-card-advantage/
- Mike Flores, The Philosophy of Fire. https://articles.starcitygames.com/articles/the-philosophy-of-fire/
- Reid Duke, Thoughtseize You. https://articles.starcitygames.com/articles/thoughtseize-you/
- AJ Sacher, Pondering Brainstorm. https://articles.starcitygames.com/articles/scg-classic-pondering-brainstorm/
- Patrick Chapin, Information Cascades in Magic. https://articles.starcitygames.com/articles/information-cascades-in-magic/
