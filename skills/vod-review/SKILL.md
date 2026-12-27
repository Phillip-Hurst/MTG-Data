---
name: vod-review
description: Review Magic gameplay and find the decisions that decided the game, interviewing the player about their reasoning rather than guessing at it, and building a play profile of their habits over time. Works from an untapped.gg match log, a YouTube gameplay VOD, a pasted MTGA or MTGO game log, or screenshots. Use when the user wants their own play reviewed, wants to know why they lost a match, wants a line second-guessed, wants a pro's VOD broken down, or wants to know what their recurring habits and leaks are. Trigger on phrasings like "review this match", "why did I lose that game", "was that the right line", "go through my untapped replay", "review my games from last night", "what should I have done on turn 4", "break down this VOD", "did I punt", "review my mulligan decisions", "what are my bad habits", "what do I keep getting wrong", "am I playing too fast", "what should I work on", "show me my play profile", or any request pairing a game, a replay link, or a game log with a question about how it was played.
---

# vod-review

One job: find the decisions that actually decided the game, and say what the better
line was and why. Everything else in a game is noise.

Two things make this a review rather than a lecture. The player gets asked what they
were thinking before anything gets graded, and every finding gets logged so the
habits show up across sessions instead of dying in one note.

## Related skills in this plugin

| Skill | What it's for | Hand off when |
|---|---|---|
| `rules-check` | What the Comprehensive Rules say. Priority, the stack, layers, state-based actions, timing | A line's legality or timing is the question, **or a finding rests on when a condition is evaluated.** Never guess at whether a response was possible, or at whether an "if" is an intervening-if; go get the rule and cite its number |
| `mtg-tournament-analysis` | Meta share, win rates, matchup matrices, card-level signal across the field | The review turns into "is this deck even good" or "what's the field like", or you need the matchup's real win rate to judge how a game *should* have gone. Also where the archetype notes and `python mtg.py card-signal` live, which is where the "was this card in the picture?" question in Step 4 gets its card |
| `deck-check` | Assigns the right archetype name and pushes it into the win-rate data | The opponent's deck needs a name before you can look up the matchup |
| `deck-sim` | Plays the user's list thousands of times against the top decks and compares swaps and policies | A finding turns into "would a different card or a different habit fix this across many games". The sim measures how often an answer is up; the review judges whether it was used well |

`mtg-price-check` prices a Moxfield binder against Face to Face Games. It is a
separate skill and does not ship in this plugin, so point the user at it by name
rather than assuming it is installed.

---

## Running a command

Commands here are written `python mtg.py <command>`. Pick the `mtg.py` that sits
with the user's data:

1. **A workspace from setup.** Find `mtg_workspace.json` (setup writes it at the
   workspace root). Run `python "<skill_dir>/mtg.py" <command>` from inside the
   format's folder, using the `skill_dir` path from that file, so every command
   finds that format's data.
2. **A clone with data in it.** Run its `mtg.py` from the clone's root.
3. **Neither.** `python "${CLAUDE_PLUGIN_ROOT}/mtg.py" era` still works, because
   it needs no local data. For anything else, say there's no local data yet and
   point the user at `python scripts/setup_workspace.py` in a clone of the repo.
   Don't scrape into the plugin's own folder: an update replaces it.

A review itself needs no setup: a pasted log, a VOD or screenshots are enough.
The play ledger does. With no workspace and no clone there's nowhere durable to
append findings, so review the game, say the findings won't count toward a
profile yet, and point at setup.

---
## The rule that makes a review worth reading

The terms a review uses (who was the beatdown, the fundamental turn, life spent as a
resource, when a discard spell or a cantrip was worth casting) come from
`docs/strategy-lens.md`. Read it before grading a line.

**Judge the decision on the information available when it was made.** Not on what the
top of the library turned out to be.

A play that loses to the one card that beats it is often correct. A play that wins
because the opponent had nothing is often a punt. Reviewing on outcome teaches the
wrong lesson, and it's the default failure of every review that starts with "well,
you lost."

So every note follows the same shape:

> At this point you knew X. You didn't know Y. Given that, line A wins against
> N of the opponent's likely hands and line B wins against M. You took the smaller
> number.

If you can't fill in the count, you don't have a finding. Say the decision looked
close and move on.

**Say when a game was unwinnable.** Some are. A review that manufactures a mistake in
every game is worse than one that says "you got run over on the play by a hand you
beat 70% of the time, nothing here."

---

## Step 1: Get the game

Before touching a source, ask two questions: what deck are you on, and what are you
up against. Don't infer either from the game log by default; the user's answer is
faster and more reliable, and it's needed before Step 2 can pull the right archetype
notes. If the user genuinely doesn't know the opponent's deck yet (game still in
progress, or they forgot), fall back to reading it off the reveals in Step 2.

**Load the play profile now, and don't read the pattern list yet.** `[C] Play Profile.md`
in the insights folder holds the running picture of how this player plays. It gets
checked in Step 5, after the findings are formed from the game, for the reason spelled
out in `reference/play-profile.md`. If there's no profile yet, this is the first
review and Step 7 creates one.

Three sources. They give different things, so ask which one the user has rather than
assuming.

### Untapped.gg (best for your own Arena games)

**Read the logs. Never step the replay viewer.** The viewer costs one browser round
trip per game state and a three-game match runs to several hundred of them, while the
log is one fetch that holds strictly more: mana payments, priority order, counters
added, revealed hands, mulligans, both decklists, and every sideboard swap without
asking the user to remember it. **Read `reference/untapped-sources.md` before touching
either endpoint.** It carries the fetch recipe, the field map, the rate limits, and the
five traps, three of which have already put a wrong finding into a shipped review.

| Source | What it is | Use it for |
|---|---|---|
| **The index** | `api.mtga.untapped.gg/api/v1/games/users/<userId>/players/<playerTag>/?card_set=<CODE>` | Enumerating matches, results, durations, mulligan counts |
| **The log** | `api.mtga.untapped.gg/api/v1/upload-log/<shortId>` | Every finding in the review |

**Start with `untapped-log`.** Neither endpoint needs a sign-in (checked
2026-10-17 from a guest session and from the sandbox with plain HTTP), so the script
pulls and parses without a browser:

```bash
python mtg.py untapped-log matches --user <userId> --player <playerTag> --set FRA --constructed
python mtg.py untapped-log fetch --from-matches --constructed --since 2026-10-01
python mtg.py untapped-log parse --from-matches --constructed --since 2026-10-01
```

`parse` writes `<shortId>.txt` (a hand and board snapshot at the start of every turn,
then every draw, land, cast, attack, block, damage and life change) and
`<shortId>.games.json` (per game: result, play/draw, every hand offered, the kept hand
with a suggested composition, seconds per turn, and the boarding diff with
`size_change`). Everything lands in `untapped_logs/`, which is gitignored: it is the
user's games and the opponents' names. The two-pass rule below still applies; the
script is pass one.

If the sandbox can't reach the API on a given day, fall back to the browser recipe:
fetch from the page context of any `mtga.untapped.gg` page.

1. Ask the user for the profile or deck URL. Its path segments are the `userId`,
   `playerTag` and `friendly_deck_id` the index needs, so one pasted deck URL
   enumerates every match played with that deck.
2. Open that page with the browser tools and pull the index. That's the whole match
   list with per-game results, durations and mulligan counts, in one call, without a
   single log fetch.
3. Pull one log per match, throttled. The endpoint 429s under a sustained pull, and a
   batch outlives the 45-second evaluate timeout, so park the run on `window` and poll
   it. The reference note has both recipes.
4. **A sign-in is not normally needed.** If an endpoint answers 401 or 403, or a page
   shows a login wall, say so and ask the user to sign in rather than working around
   it.
5. Read the whole match, every game, before commenting on any of it. A turn-3 decision
   often only looks wrong once you know what was in the deck.

**Two passes, and the split is what keeps a large cluster affordable.** Pass one turns
every game into a line-per-event digest and produces *candidates only*. Pass two
re-parses one match and prints the annotation stream, tap state, `ManaPaid` and any
`RevealedCard*` for the two or three turns in question. A candidate becomes a finding
only after that trace, and the trace kills roughly half of them.

**Verify the mana before writing the finding.** "He was tapped out" and "she could
have paid the {3}" are the sentences reviews turn on, and each one is a specific set
of lands and nonland sources in a specific message. `isTapped` is omitted rather than
set false, so a merged object map reports every land as tapped forever. Print the
sources, count them, cross-check against the `TappedUntappedPermanent` and `ManaPaid`
annotations, then write.

**Label plays by the card's owner, not by the active player.** `turnInfo.activePlayer`
marks every instant the opponent casts on your turn as yours, which has already put an
opponent's removal spell into a review as the player's own play. Track `ownerSeatId`
from `gameObjects[]` and carry it across `ObjectIdChanged`.

The replay viewer opens for one reason only: the user asked to see a board, or the log
endpoint 404s on an incomplete upload. Say which one it is.

#### Let the simulator pick the turns to look at

`python mtg.py arena get` keeps the user's Arena games in the format's `arena/` folder (their profile link
once, `--profile`), and `python mtg.py arena check` plays every turn of theirs 20 times from the
position they had. Run both at the start of a batch review. The user has the same thing on Matchup
Lab's Your games tab, and "Write about it" there starts the note this skill finishes.

- **It finds candidates, never findings.** The simulator plays the cards and a general playstyle. It
  doesn't know the matchup, the bluff or the plan. A gap goes to the interview as a question.
- **Check whose mistake it is first.** Superior Spider-Man was the biggest gap in the first 41
  matches, and the simulator was the one getting him wrong. Watch a turn or two on the page before
  asking about it, and if the engine's wrong, say so and leave it out of the review.
- **Only the marked cards are bigger than luck.** `--card "<name>"` lists the turns behind one.
- Instants and flash aren't compared, so holding up mana still needs you to read the log.

### YouTube gameplay VOD

Same transcript path `mtg-tournament-analysis` uses for caster recaps, pointed at
gameplay instead. The difference is that timestamps matter here, because the user
wants to jump back to the turn.

```bash
python mtg.py fetch-transcripts "<URL>" --timestamps
```

**Keep the timestamps.** `--timestamps` writes `transcripts/<id>.ts.txt`, one caption
per line with its start time (`[14:32] ...`), so every finding can cite the moment and
the user can go look. Without the flag you get the flat text a recap wants.

If it reports `IpBlocked` or HTTP 429, YouTube is blocking the address it ran from;
run it on the user's own machine (Desktop Commander), not the sandbox.

**A VOD transcript is a weak source for board state.** Auto-captions mangle card names
constantly, and a camera on a playmat is not a game log. Treat the transcript as the
commentary track and say plainly when a claim rests on it. If the player narrates
their reasoning out loud, that's the good part: you get to review the thinking, not
just the play.

### Pasted log or screenshots

MTGO writes a game log the user can copy out. Arena's log is harder to get at, so
screenshots are common. Both work.

- **A pasted log** is the cleanest input after untapped. Parse it turn by turn.
- **Screenshots** are a snapshot, not a game. Ask what happened before and after, and
  don't infer a sequence from one image. If the user drops several, ask for the order.

Do not guess at a card from a blurry image. Ask, or say which card you couldn't read.

---

### Reviewing a batch

A profile link, a deck link or "review my games from last night" is a batch, not a
match. The steps are the same; the order and the budget change.

1. **Enumerate and agree the scope first.** List the matches with `python mtg.py untapped-log
   matches`, then ask which slice: one session, one deck, the losses, or everything
   constructed since a date. Draft and sealed are out unless asked for.
2. **Read everything before asking anything.** Parse every match, then do pass one
   per match: the keep for every game, the boarding, the turn each loss was lost, and
   up to three candidate decisions with a tentative grade. A batch big enough to split
   goes to subagents by deck, each told the governing rule (judge on the information
   at the time) and to return candidates, not verdicts.
3. **Pick the questions across the whole batch.** Losses first, then the candidates
   most likely to be punts, then anything that repeats across matches, since one
   repeated habit is worth more than six one-offs. Twelve questions in total at most,
   three per match at most, in one round. A card that keeps beating the player across
   matches gets one question for the batch, not one per match.
4. **Interview after the read, grade after the interview.** Every grade stays
   tentative until the answer is in, the same as a single match. Matches days old
   will draw "I don't remember" more often; record it and grade the line on its merits.
5. **One review note per batch**, grouped by deck, with every kept hand in a table at
   the end. One ledger row per game, as always.

## Step 2: Establish what each player was playing

Before any judgement, name both decks. A line that's wrong against Dimir Midrange is
often right against Mono-Green Landfall, and the review is worthless without knowing
which one you were facing.

1. Use the deck names the user gave you in Step 1. If they didn't say, read the
   user's deck off the game and ask them to confirm.
2. Name the opponent's deck from what they revealed, unless the user already told
   you. If the cards don't resolve to a known archetype, hand it to `deck-check`
   rather than inventing a name.
3. **Use the meta's names, for both decks.** The user's deck gets an archetype name
   too, not the title it has in their client ("New Deck (5)", "Spidey Control"). In
   order: `config/archetype_names.json` (the canonical list), then
   `config/archetype_vocabulary.json` (MTGGoldfish's names and defining cards), then
   untapped's archetype names for Arena-only shells ("Jeskai Superfriends", "Mono-Blue
   Jace"). Only when none fits does a deck go in as `Unnamed (<five-word shell>)`, and
   it goes to `deck-check` in the same breath. The profile splits on these names, so
   one deck under two names is two decks with half a record each.
4. Pull the archetype note, `Archetypes/[C] <deck>.md` in the insights folder, for both. That's where the
   game plan, the key cards, and the known matchup numbers live.
5. **Check the era.** Run `python mtg.py era`. A review of a game from a dead format
   is a history lesson, which is fine, and it should say so. A matchup number quoted
   from before a ban is not fine.

**Verify every card on Scryfall before writing about it.** Same hard rule as the rest
of the plugin. This matters more in a review than anywhere else, because a review
turns on exact costs and exact text: whether the counterspell could have been held
up, whether the removal spell answered the threat, whether the trigger was optional.

### Reading a card is not the same as reading its text

Oracle text gets you the words. A finding needs the words applied to the actual game
state at the actual moment, and that's where reviews go wrong. Four checks, in order:

1. **Split a conditional ability into one clause per condition, and evaluate each
   against the state at the moment it's checked.** A card that reads "do A if X, do B
   if Y, do C if Z" is three independent questions, not one. Beza, the Bounding Spring
   has four, and in the 2026-09-04 Boros Dragons review two of them were graded as a
   block, which produced a wrong finding twice in a row.
2. **Work out when the condition is read.** An "if" immediately after the trigger
   condition is an intervening-if and is checked twice, on trigger and on resolution
   (CR 603.4). An "if" anywhere else is ordinary English, read once as the ability
   resolves and follows its instructions in written order (CR 608.2c). The difference
   decides whether an action taken earlier in the turn mattered.
3. **Ask what the player could still have done afterwards.** Land drops are the one
   that gets missed: CR 305.1 allows a land any time its controller has priority in
   their main phase with the stack empty, so "cast the spell, resolve it, then play
   the land" is legal and is often the line. A trigger that counts lands or cards in
   hand is decided by that order.
4. **Count mana from `ManaPaid`, never from lands in play.** See trap 0 in
   `reference/untapped-sources.md`. Stun counters, colourless-only lands and lands
   that entered tapped this turn all break the naive count.

**Hand it to `rules-check` when the finding rests on the rule rather than the read.**
Anything involving an intervening-if, a replacement effect, priority, layers, or a
state-based action goes there before the grade is written, and the review cites the
rule number it got back. A grade built on a remembered rule is the one kind of error
the player has no way to check.

### Build the card list before you grade anything

The archetype note's **Key cards** and **Key tricks and interactions** tables are the
review's working memory. Read them and hold them open: they say which of the
opponent's cards the line had to respect, and a grade written without them is a grade
written against a deck you didn't look up.

1. **List the cards that were actually in the picture.** Everything the opponent
   revealed across the match, plus anything the archetype note flags that they had
   mana for and hadn't shown yet. Verify each on Scryfall.
2. **Write down the interaction, not the name.** "Hydro-Man" is a name. "Becomes a
   land at his end step until his next turn, so it isn't a creature during your turn
   and sorcery-speed removal can never target it" is the thing that decided the game.
   The review's **Cards that mattered** section carries these, one line each.
3. **A card that decided a game and isn't in the archetype note goes into the note.**
   Append it to Key cards with its verified text and the date, and say in the review
   that you did. This is the whole reason the notes exist: the next review of that
   matchup starts knowing what this one had to learn the hard way.
   The same goes for an interaction the note doesn't spell out: it earns a line in
   **Key tricks and interactions**. Card text and interactions are general facts about
   the format, so they belong in the shipped note.
4. **If no archetype note exists for the opponent's deck**, say so plainly and build
   the card list from the reveals alone. Don't fabricate an archetype's contents from
   the name. **This is the normal state on a fresh install**: the notes are local
   working notes and the plugin ships none of them, only the canonical names in
   `config/archetype_names.json`. A review with no note behind it is still a review; it just
   says which cards it had to learn from the game itself, and writes the note
   afterwards so the next one starts ahead.

The card that decided the game is the same card the interview's third question is
about, so this step feeds Step 4 directly.

### Writing matchup experience back, without pretending it's data

A reviewed match is one data point about a matchup and a real observation about how it
plays. Both of those are worth keeping, and they go to different places.

**Card text, interactions, and play patterns go in the archetype note.** They're facts
about the format and they're true regardless of who was holding the cards.

**Your record in the matchup goes in the deck profile**, where `play-profile`
counts it and labels it. Under 20 games it prints as an anecdote, in that word.

**A short personal-experience section in the archetype note is fine, and it is never
data.** Append it under the existing matchup table, never inside it, in this shape:

```markdown
## Personal experience (small sample, not tournament data)

**Sample: 3 games, 1 match, 2026-09-01. On UW Control.** The matchup table above is
built on a much larger pool and overrides anything here.

- Hydro-Man went the distance in game 3. Sorcery-speed removal never had a legal
  window and Day of Judgment can't kill him at all.
- Disdainful Stroke was blank: their board comes down at two and three mana.
```

Three rules, all of them hard:

- **Never touch the `## Matchup data` table with personal results.** That table is the
  field's number. `mtg-tournament-analysis` owns it and rebuilds it from CSVs.
- **Never state a personal win rate.** "1-2 in one match" is a record. "33%" is a
  claim, and three games can't support one.
- **Where personal experience and the matchup table disagree, the table wins**, and
  the note says so in the section header. Large-sample tournament data beats how it
  felt every time.

Leave opponent handles out. The observation is about the deck, not the person.

---

## Step 3: Find the decision points

Most turns have no decision worth reviewing. Look for these.

| Decision point | The question to ask |
|---|---|
| **Mulligan** | What did the hand need to function, and how many of the deck's cards provided it? Count them. Write the hand down card for card first (see below). |
| **Play or draw** | Did the choice match the matchup, or the default? |
| **Sequencing lands** | Which land was held back, and did it cost a colour or a untapped mana later? |
| **Holding up mana vs deploying** | What were you representing, and could the opponent see through it? |
| **Trading vs going wide** | Did the trade progress your plan or just clear a board you were winning? |
| **Removal timing** | Was the spell spent on the first target or saved for the real one? Name the real one. |
| **Combat math** | The attack that was and wasn't made. Show the numbers. |
| **Sideboarding** | Which cards came out, and did the plan match what the opponent actually showed? **Every post-board game is its own decision.** Game 2 and game 3 are boarded separately, off different information, so grade them separately. A card cut for game 2 and brought back for game 3 is the player correcting themselves mid-match, and that only shows up if both games got looked at. |
| **The turn the game was lost** | Usually two or three turns before the game ended. Find it. |

**The turn the game was lost is rarely the last turn.** By the time the lethal attack
comes, the decision was made a while ago. Work backwards from the loss until you find
the turn where a different choice changes the outcome, then review that one.

### Write the kept hand down first

**Before anything else in the game, record the hand that was kept, card for card.**
Untapped shows it at the mulligan state and then it's gone; a pasted log has it at the
top; from screenshots, ask. Record the count kept (7, 6, 5), the lands in it, the
cards in Scryfall spelling, and whether the player was on the play.

Do this for every game, win or loss, not only the games with a mulligan finding. Two
reasons:

- **A mulligan grade needs the hand to be arguable.** "That was a keep" is an opinion.
  "You kept a 6 with two lands and four spells at three or more, on 27 lands" is a
  review, and it's a review the player can disagree with using the same numbers.
- **The hands accumulate into an index.** Across a dozen reviews the ledger answers
  "what am I actually keeping against this deck" with a count instead of an
  impression. `python mtg.py play-profile --hands` prints it.

**Record what the hand was made of, not just lands and spells.** `composition` puts
every card in one slot: `lands`, `threats`, `interaction`, `card_advantage`, `other`.
`untapped-log` suggests a split from card types and rules text; check it, because a
card that does two jobs goes where the deck uses it (Deceit cast for its triggers is
interaction). The `shape` follows from the composition and the script derives it, so
leave `shape` out unless the hand had `no-early-play`, the one shape a count can't see.

Record what the draw did afterwards (`outcome`) as a separate field, and set it from
the draws: an untapped log has every one, so `unknown` there is a gap in the review.
`neither` means the mana worked. Keeping shape and outcome apart is what stops a hand
being graded by how it turned out: a `balanced` keep that came out `screwed` is
variance, `land-light` that came out `neither` is still a bad keep that got bailed
out. Both vocabularies are fixed and live in `reference/play-profile.md`.

**Note every decision that spent life, and say whether it cost the game.** Paying 3
for Bitter Triumph with a spare land in hand, a shock land untapped, casting Stock Up
and taking the big attack: all of it is the life total used as a resource. Usually
right. The finding carries `"life": {"spent": N, "cost_the_game": true|false}`
whatever its pattern, and a decision whose whole question was the payment goes under
`spends-life-as-a-resource`. The profile's Life total section counts how often the
life spent was the margin.

**Note the pace tells as you read, and measure pace if the source lets you.** A VOD
gives real seconds per turn from the timestamps. Untapped gives each game's
`game_duration_seconds` from the index, divided by the log's turn count. A pasted log gives nothing, and that's a fine answer. The tells worth
recording (tapped the wrong mana, cast a spell before the land drop that would have
enabled a better one, missed a trigger, attacked before the pump was available) are
listed in `reference/play-profile.md`. One tell is noise.

---

## Step 4: Ask what he was thinking

A review that skips this is guessing at the reasoning and grading the guess. The
player knows something the log doesn't: what they saw, what they feared, and what they
had already decided two turns earlier.

**Interview before grading.** The answers move grades, and a grade published before
the question was asked is one you'll have to walk back.

### The three questions

Ask about the decisions Step 3 flagged. Nothing else.

**1. What was the read?**

> Turn 4 you had Torch and Opt up, and you cast Opt. What were you seeing there?

Open question, no leading. If the reasoning was sound and the line still lost, that's
a `correct` grade and the interview is what proved it.

**2. What were you playing around?**

> You held two mana through their whole turn. What was that for?

Then check the answer against the line. If they name a card and the mana they held
doesn't actually beat that card, the finding isn't the read, it's the execution. Those
are different problems and they need different practice, so say which one it was.

**3. Was this card in the picture?**

Pick one card from the opponent's archetype and ask whether it factored in. This is
the question that teaches, because it surfaces cards the deck plays that the player
didn't know to fear.

Where the card comes from:

- The **Notable cards** and **Key tricks and interactions** tables in the archetype
  note, `Archetypes/[C] <deck>.md` in the insights folder.
- The rogue and deviation lenses of `card-signal`, for cards showing up in that
  archetype's current lists without being in the note yet. That's the good version of
  this question: a card the field has started playing and the note hasn't caught up
  to.

Three conditions before asking, all of them:

- **The archetype actually plays it.** From the note or from current data, verified on
  Scryfall. Never a card invented to make an interesting question.
- **It was live at that moment.** Right mana available, not already seen, not already
  answered. A card that couldn't have been there is trivia.
- **It changes the line.** If knowing about the card doesn't change what the right play
  was, there's no question to ask.

If no card clears all three, skip the question. A manufactured trap teaches the player
to distrust the review.

### How to run it

- **Batch the questions into one round.** Ask all of them at once, then grade. A
  turn-by-turn interrogation across ten messages gets abandoned halfway.
- **Cap it at three questions per match**, and twelve across a batch. More than that
  and the review stops being worth the time it costs.
- **Use the multiple-choice tool where the options are enumerable** (which card were
  you playing around, was this in the picture yes or no) and plain text where the
  answer is a read.
- **"I don't remember" is an answer, and an informative one.** Record it. A decision
  that left no memory of the reasoning behind it is usually a fast one, and that's a
  pace signal, not a character flaw.
- **Testimony is not evidence.** What the player says they were thinking goes in the
  note as their account. Where the account and the line disagree, say so plainly.
  Softening that is the one thing that makes the whole exercise pointless.

---

## Step 5: Grade honestly

Three buckets. Use them sparingly; most plays are fine.

- **Punt.** A clearly better line existed with the information available at the time.
  Say what it was and why, in that order.
- **Close.** Two lines were defensible. Say which you'd take and what would tip it.
  Most "mistakes" live here, and calling them punts is how a review loses credibility.
- **Correct, lost anyway.** The line was right and the deck or the draw let it down.
  Say it plainly. This is the most useful category and the most under-used one.

Never bucket a play by whether it worked.

**On mulligans specifically:** count. "That was a keep" is an opinion. "That hand had
two lands and four four-drops, and you're on 24 lands, so you're keeping a hand that
needs to hit two of the next three draws" is a review. Do the counting.

### What the interview does to a grade

| The answer | Effect |
|---|---|
| Sound read, line matched it, lost anyway | `correct`. The interview is the proof |
| Sound read, line didn't account for the card they named | Stays a punt, and the finding is execution rather than judgement. Say which |
| Hadn't considered a card that was live and changes the line | A real punt, and the most teachable one. Name the card |
| "I don't remember" | Grade the line on its merits. Log the non-answer as a pace signal, not as a mistake |

### Now check the profile

Findings are formed. Open `[C] Play Profile.md` and check its pattern list against this
match. Anything the profile predicted and this game supports gets `prompted_by_profile`
in the ledger, so the count can be discounted later for confirmation bias.

**Say it when the profile is wrong about this game.** "Your profile says you tap out
into open mana, and this game doesn't show it" is a useful sentence, and a profile
nothing can contradict has stopped being a measurement.

---

## Step 6: Write it up

Save to the insights folder as `[C] VOD Review - {opponent deck or event} {YYYY-MM-DD}.md`. If the user
started one from Matchup Lab (`VOD Review - {their deck} {date}.md`, no `[C]`), that's their note: ask before
writing in it.

```markdown
---
author: claude
type: solution
project: MTG Tournament Analysis Skill
date: YYYY-MM-DD
tags: [mtg, vod-review, {your-deck-slug}]
source: {untapped:<shortId> per match | YouTube video ID | pasted log}
era: {output of python mtg.py era}
---

# {Your deck} vs {Their deck} — {date}

**Result:** {2-1, 0-2, etc.} · **Source:** {where this came from}

## The short version

{Two or three sentences. The one decision that mattered most, and the pattern if
there is one across games. If the games were fine, say that.}

## Cards that mattered

{One line per card, from the archetype notes plus what the match revealed, verified
on Scryfall. The interaction, not the name: what it does that the line had to
respect. Mark any card that wasn't in the archetype note and has now been added to
it.}

## Opening hands

| Game | Kept at | Lands | On the | Hand | Outcome |
|---|---|---|---|---|---|
| 1 | 6 | 2 | play | {card, card, card, ...} | screwed |

{One line under the table per hand worth arguing about: what it needed, how many
cards in the deck provided it, and whether the keep was right on what was knowable.}

## Game 1

**Turn {N} — {Punt | Close | Correct}**

You knew: {what was visible and known}
You didn't know: {what was hidden}
You played: {the line}
You said: {their stated reasoning, or "not asked" / "didn't remember"}
Playing around: {the card they named, and whether the line actually beat it}
The alternative: {the other line}
Why it matters: {the count, or the mechanical reason}

## Game 2
...

## Pace

{The measurement and its source, or "not measurable from a pasted log". Any tells,
with the turn they happened on. Nothing here if there's nothing to say.}

## Sideboarding

{Say where the lists came from. A diff of the decklists in the log is evidence; what
the player remembers boarding is testimony, and the two disagree more often than
you'd think.}

**Game 2, in:** {cards} **Out:** {cards}

**Game 3, in:** {cards} **Out:** {cards}

**Game 2 — {Punt | Close | Correct}** {The swap against what the opponent had shown
by the end of game 1. Name the cut that's worth arguing about, and the honest case for
the card they kept instead. Reference the archetype note's sideboard section if there
is one.}

**Game 3 — {Punt | Close | Correct}** {Same, against what game 2 added. If a card
came back in, say whether it did anything, and grade the correction rather than
re-grading the original cut.}

**One graded block per post-board game.** Two games boarded off different information
are two decisions, and collapsing them into one paragraph hides the case where the
player already fixed it themselves. If a game's boarding genuinely has nothing to
grade, say that in a line rather than dropping the heading.

## The pattern

{Optional. Only if the same mistake shows up more than once. One repeated habit is
worth more than six one-off notes.}

## What to practise

{One thing. Not a list.}
```

**One thing to practise, not a list.** A review that ends in nine action items gets
read once and changes nothing.

---

## Step 7: Update the play profile

The review is written. Now make it count toward the next one.

**Append to the ledger, then run the script. Don't count by hand.** `play-profile`
does the arithmetic, applies the bar, and rewrites the profile notes. Counting from
memory across a dozen review notes is how a habit list turns into a vibe.

**The prose you just wrote stays in the review note.** The ledger line carries ids,
enums, counts and a `review_note` pointer, and the profile cites the note rather than
quoting it. Copying the account of a decision into the ledger and then into two
profile notes on top of that is what made the profile 59% quoted play-by-play.

**The citation has to work in both directions, so the note names its pattern ids
too.** Write the `pattern_id` in backticks in the heading or the first line of each
graded decision, and write the filename with a plain hyphen: `[C] VOD Review - Boros
Dragons 2026-09-04.md`. The profile points at the note and the note points back at
the pattern; without the return leg the only join is prose-matching by game and turn,
and 12 of the first 46 findings were mulligans and boarding calls that carry no turn
at all. That is how the 1.15.0 grade audit had to be done by hand, and how a grade
drifts between the note and the ledger with nothing able to notice.

1. **Append one line per game to `play_log.jsonl`** in the insights folder. One object
   per game, not per match. The full schema is in `reference/play-profile.md`.

   **Every finding names a `pattern_id` from `config/play_patterns.json`.** That registry is
   the vocabulary the profile counts, and an id that isn't in it gets the line
   rejected rather than counted under a name nothing else uses. If the behaviour you
   found genuinely isn't in the registry, add it there first, with a `kind`, a
   `label`, a `description` and a `polarity`, and say in the review that you did.
   Never invent one inline.

   **`kind` is not the thing that counts.** It's the coarse category and it has to
   match the pattern's own kind. Counting kinds measures how much Magic someone has
   been playing, because every game contains removal-timing decisions.

   **Every finding carries a `phase`**: `mulligan-blind`, `mulligan-post-board`,
   `sideboard`, or `in-game`. A `turn` belongs on `in-game` findings only, and it
   has to be a real turn number. The phase has to agree with the game number, and
   the script checks: a blind mulligan is game 1, and boarding happens between
   games.

   **The two mulligans are two different decisions, so grade them differently.** A
   game 1 keep is made in the dark and can only be judged against the format. A
   game 2 or 3 keep is made knowing the matchup, and the same six cards can be a
   keep in one and a ship in the other. The 2026-09-01 Izzet Spellementals punt
   exists only because two games had already shown that their whole battlefield
   costs two and three: blind, bottoming Erode is a close call. **A finding whose
   argument rests on information the player didn't have yet is a blind keep graded
   as an informed one.**

   **Every line carries its `hand`** — the cards kept, the land count, the shape, and
   the outcome. The script rejects a hand whose card list disagrees with `kept_at`,
   and it needs `lands`. Count them off the card list with every card's type
   verified, because a hand transcribed wrong still gets counted. A game whose source
   genuinely never showed the opening hand is the only line that ships without one,
   and the review says which game that was.

   **Games two and three carry `sideboard`** — what came in, what went out. That's how
   "this card comes in every time and has never mattered" becomes a countable claim
   instead of a feeling. Diff the decklists in the log rather than trusting either
   player's memory, and check the counts balance: an in-list shorter than the out-list
   means a card got missed.

   **Games two and three each carry their own `sideboarding` finding** when there's
   something to grade, on the game whose boarding it was. One finding per post-board
   game, never one per match. Two games are boarded off different information, so a
   single row hides both the second decision and the case where the player corrected
   the first one. Where they did correct it, the game 2 row is where the finding goes,
   and the `note` says the correction landed in game 3 — that keeps one decision at
   one occurrence instead of counting it twice.

   **`session_id` and `match_id` are recorded, not derived.** `session_id` is the date
   plus an ordinal (`2026-09-04.1`), so a second sitting the same day is `.2` rather
   than collapsing into the first. `match_id` is the untapped shortId, `yt:<videoId>`,
   or anything stable for a pasted log, and `(match_id, game)` has to be unique across
   the ledger.

   **Every line carries its `format`.** Standard, Historic, Modern, whatever was
   actually played. The ledger had no format field until 2026-09-08, and because
   the insights folder is per format, 29 Historic games and 12 Standard games
   were rolling up into one Standard profile: a Historic deck and its matchup
   record sat in the folder a Standard question reads.

   The split the script makes, and the reason to get this field right: **a deck,
   a matchup record and a kept hand belong to one format. A habit does not.**
   Decks and matchups count that format's games; habits count every game in the
   ledger, because how someone plays travels with them and a fortnight in
   another format is not evidence that a leak got fixed. The run prints which
   sample each number came from.

   A ledger written before the field existed still validates: `format` is
   optional and inferred from the era slug. `python mtg.py migrate-play-log-format
   --dry-run` shows what it would stamp, and writes a `.pre-format.jsonl` backup
   when you let it run.

2. **Run the rollup.** It reads the ledger and rewrites `[C] Play Profile.md` plus one
   `[C] Play Profile - {deck}.md` per deck in the ledger.

   **Two layers, on purpose.** The deck note holds that deck's patterns, its matchup
   record, its boarding, and its kept hands. The cross-deck note holds only what has
   shown up with two or more decks, because a habit seen on one deck might be the
   archetype rather than the player. When the cross-deck note is thin and the deck
   notes aren't, that's the system working. Say which layer a finding came from when
   you report it.

   ```bash
   python mtg.py play-profile                 # roll up, write the profiles
   python mtg.py play-profile --validate      # check the ledger, write nothing
   python mtg.py play-profile --dry-run       # print the profile, write nothing
   python mtg.py play-profile --json          # the counts, for answering a question
   python mtg.py play-profile --hands         # the kept-hand index, card by card
   ```

3. **Read the exit code and repeat what it said.** `0` clean, `1` couldn't run,
   `2` ran and found ledger lines it couldn't use. On `2`, fix the lines it named and
   run it again, and say in the review that the counts understate until then.
   **A rejected line is not a game that lacked the data.** The validator says which
   is which, and repeating that distinction is the point of reading the output.
4. **Report what moved.** How many games the ledger holds now, and which patterns
   changed bucket. A silent update looks exactly like one that didn't happen.

**Never hand-edit a profile note.** It's a view of the ledger, regenerated on every
run, and an edit to it is gone the next time the script runs. Corrections go into the
ledger line.

### What the script decides, so the review doesn't have to

One pattern lands in exactly one bucket. Nothing appears twice.

| Bucket | Rule |
|---|---|
| **Leak** | Cleared the bar, and `punt` and `close` outnumber `correct` |
| **Strength** | Cleared the bar, and `correct` outnumbers `punt` and `close` |
| **Mixed** | Cleared the bar, and the two tie |
| **Watching** | 2 or more occurrences that didn't clear the bar. Counted, not concluded |
| **Below the bar** | 1 occurrence. Stays in the review note, never reaches the profile |
| **Faded** | Cleared the bar once, then absent from the last 2 sessions **in which that deck was played** |

Both profile notes open with an **At a glance** table: one row per pattern that
cleared the bar, with its classification, its count and its grade split. That
table is the answer to "what am I good at and what am I bad at", and the sections
under it carry the argument and the citations.

| Other rule | Value |
|---|---|
| The bar | 3 or more occurrences across 2 or more sessions |
| Deck pattern | Cleared the bar with one deck. Lives in that deck's note only |
| Player pattern | Cleared the bar **and** appeared with 2 or more decks |
| Personal matchup record | An anecdote under 20 games. Never a win rate, never beats the archetype note's table |
| Discount flag | More than half a pattern's findings were `prompted_by_profile` |
| What to work on | The leak with the highest problem score, where a `punt` counts double a `close`. Ties break on occurrences, then `pattern_id`. A strength is never eligible, nor is a flagged pattern |
| Registry conflict | A pattern declared `leak` that grades as a strength, or the reverse. Printed and named, because one of the two is wrong |

Two occurrences on one night is one bad night, which is why sessions are counted
separately from games. A deck sitting in its box doesn't fade its habits, which is why
fade is measured against the sessions where that deck was actually played.

**Three rankings for the work-on line have failed here, so don't reinvent it.** Raw
occurrences promoted the best habit to the top of the list of things to fix, because a
decision type someone keeps getting right accumulates occurrences fastest. Unweighted
punt-and-close then named a pattern with 6 closes and 0 punts. Grouping by `kind` made
every label read "removal-timing decisions (16 wordings)" and put the same row under
trends and strengths at once. When no leak has cleared the bar, the line says so and
names nothing.

**The ledger and the profile notes don't ship and don't go in the repo.** They're the
user's play history and the repo is public. `scripts/build_plugin.py` and `.gitignore` both exclude
them, with a test pinning it. `config/play_patterns.json` does ship: it's a vocabulary of how
Magic decisions go wrong, true regardless of who was holding the cards.

---

## When the review turns into something else

- **"Is this deck actually good?"** goes to `mtg-tournament-analysis`. A review can
  tell you the line was right; only the field data tells you the deck was.
- **"Could they have responded to that?"** goes to `rules-check`. Never answer a
  priority or timing question from memory in a review. The whole finding rests on it.
- **"What is my opponent even playing?"** goes to `deck-check` if the cards don't
  resolve to a known archetype.

---

## Asked for the profile with no game attached

"What are my bad habits", "what should I work on", "am I playing too fast" are all
answerable straight from the ledger. Skip Steps 1 through 6 and run the rollup:

```bash
python mtg.py play-profile --json
```

"What do I keep", "am I keeping too many two-landers", "what did I keep against that
deck" are the same move against the hand index:

```bash
python mtg.py play-profile --hands
```

Answer from those counts rather than from the profile note's prose, and rather than
from memory of previous sessions.

Two things to hold to. Report the sample size in the first sentence, because a habit
list off 4 games and one off 40 are different objects. And if the ledger is empty or
thin, say that instead of producing a profile from nothing: the honest answer to "what
are my leaks" after two reviewed games is that there isn't enough here yet, and here's
what's being watched. The script says `Sample is thin` under 5 games, and that line is
meant to be passed on rather than smoothed over.

---

## Rules

- **No outcome bias.** Judge on information available at the time. This is the rule
  the whole skill exists to enforce.
- **Interview before grading.** Ask what the player was thinking, then grade. A grade
  published before the question was asked is one you'll walk back.
- **Testimony is not evidence.** Record what they said as their account. Where the
  account and the line disagree, say so.
- **No pace claim without a measurement.** A timestamp, a duration, something they
  said, or two tells in one game. Losing is not evidence about speed.
- **No pattern without a count.** Three occurrences across two sessions, or it hasn't
  cleared the bar yet. Two is Watching and one stays in the review note.
- **A pattern, not a sentence.** Every finding names a `pattern_id` from
  `config/play_patterns.json`. A behaviour described in fresh words each time cannot be
  counted, and the profile ends up printing every wording it saw.
- **Don't manufacture mistakes.** Some games are unwinnable and some lines are just
  right. Say so. The same goes for habits: a clean profile is a legitimate result.
- **Cite the turn.** Every finding names a turn number, and a timestamp too when the
  source is a VOD.
- **Record the hand.** Every game, card for card, before grading the mulligan. A
  mulligan finding without the hand behind it is unarguable, and the hand is the one
  part of a game that can't be recovered later.
- **Name the interaction, not the card.** A card that decided a game gets its actual
  text in the review, and gets added to the archetype note if it wasn't there.
- **Verify cards on Scryfall.** A review that misstates a card's cost is wrong in the
  one way a review cannot afford.
- **No mana claim without the tap trace.** Whether someone was tapped out, held a
  counter up, or could have paid a tax is a specific set of lands in a specific
  message. Print them and count them. `reference/untapped-sources.md` has the trap
  that makes every land look tapped, and the annotations that overrule it.
- **Ask before inferring.** A screenshot with no context, an unreadable card, a
  paywalled panel: ask rather than filling the gap.
- **The user plays the game.** Present the count and the alternative. Where two lines
  are genuinely close, say which you'd take and let them disagree.
