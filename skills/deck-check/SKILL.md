---
name: deck-check
description: Settle what a Magic tournament deck is called, and push that name into the data the win-rate and matchup numbers are built from. Use when the user wants to rename a deck, split one name into two decks, merge two names, answer the Format page's questions about names, name an unnamed shell, or correct one mislabeled list. Trigger on phrasings like "this deck is labelled wrong", "is that one deck or two", "those are the same deck", "rename this deck", "X is really Y", "decks that play this card are X", "fix the mislabeled decks", "name these uncategorized decks", "apply my label corrections", or any request pairing deck archetype names with a correction.
---

# deck-check

One job: get every deck under the right archetype name, and make that name the one the win-rate and matchup numbers use.

## Related skills in this plugin

| Skill | What it's for | Hand off when |
|---|---|---|
| `mtg-tournament-analysis` | Meta reads: shares, win rates, matchup matrices, what changed, and card-level signal across the field (`python mtg.py card-signal`) | The user wants to know about the format rather than fix a label. Settle a name they've called wrong first: a matchup matrix built on wrong labels is worse than none |
| `vod-review` | Reviews the user's own games and finds the decisions that decided them | An opponent's deck has been named and the question becomes how the match was played |
| `rules-check` | Quotes the Comprehensive Rules. Priority, the stack, triggers, state-based actions, layers | A ruling is needed. Naming a deck is a judgement call about what a deck *is*; this is the skill for what the rules *say* |
| `deck-sim` | Plays the user's own list against the format's top decks, or alone, and compares versions of it | The user wants to test their list. Its 60-card pools are grouped by the same names, so a wrong one puts the wrong decks in a pool |

`mtg-price-check` prices a Moxfield binder against Face to Face Games. It is a separate skill and does not ship in this plugin, so point the user at it by name rather than assuming it is installed.

`mtg-tournament-analysis` does **not** categorize decks. It reports which cards are performing in uncategorized decks and stops there. Naming them is this skill's job, and it's the only thing that turns those cards into an archetype with a win rate.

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

---
## The tool names the decks. You settle the exceptions.

Since 4.2.0 there's no queue to clear. The pool names every list after the closest named ones, checks that each name holds
one deck, and marks what it isn't sure of. Don't hand the user a list of decks to work through: they came to learn their
deck and the format.

`python mtg.py deck-rule` prints the questions worth asking (three at most, usually none) and every rule made so far. The
Format page asks the same ones, with buttons. When the user says something about a deck's identity, turn it into a rule:

| They say | Run |
|---|---|
| "That one's Izzet Ramp" | `deck-rule "Izzet (Sanar, Unfinished Genius)" --call "Izzet Ramp"` |
| "Those two are the same deck" | `deck-rule "Red Deck Wins" --same-as "Mono-Red Aggro"` |
| "No, they're different decks" | `deck-rule "Izzet Control" --not-same "Izzet Lessons"` |
| "Dimir with Superior Spider-Man is Uldaros" | `deck-rule "Dimir Uldaros" --plays "Superior Spider-Man" --from "Dimir Control"` |
| "That's only a build of Izzet Prowess" | `deck-rule "Izzet Prowess" --theme "Burn" --plays "Flow State" "Vibrant Outburst"` |
| "Dimir Control never plays that" | `deck-rule "Dimir Control" --never "Superior Spider-Man"` |

One rule settles every list like it, now and in later scrapes. `deck-rule --undo` takes back the newest. Use the
narrowest rule that says what they said, and tell them how many lists it moved.

- **A name in parentheses is the tool's own**, made of the deck's colours and a card. It can change as lists come in.
- **Two builds under one name** are shown in the deck's panel on the page. Two that share less than half their cards have
  already been named apart.
- Rules are kept in `deck_rules.json` beside the data and beat `config/archetype_rules.json`, which ships with the plugin.
  A ruling on one list beats both.

## Ruling on one list at a time

The quickest way is the page: Matchup Lab, Format, Events, open the event, Rename. It writes the same ruling, and Your data lists every one with an Undo. The rest of this section does it from a file.

For a list that's wrong by itself, or when the user asks to go through them. Neither note is written unless it's asked for.

```
build-refs-from-melee --rebuild-only --mislabels   →  [C] Mislabeled Decks YYYY-MM-DD.md
                                      ↓
                            you type names on Decision: lines, in any editor
                                      ↓
apply-corrections         →  archetype_overrides.json  (the durable ruling)
                                      ↓
              melee_*_pairings.csv · melee_*_standings.csv     ← win rates, matchups
              melee_deck_cache.json · mtgo_classifications.json ← shares, references
```

`classify-decks --queue` writes the MTGO one, `[C] MTGO Review Queue.md`: every deck no reference fits, with the name the
page uses for each on its `format_page:` line. `classify-decks --apply-reviews <note>` reads it back. Nothing is applied
from a deck whose `archetype:` line still has only the hint.

## Better references

The classifier's references name a list before likeness is tried. Each reason it gives for not naming one has its own fix:

| reason | what it means | what to do |
|---|---|---|
| `coverage` | no reference is close | `cluster-shells` groups those decks by shared cards; name the shells and it writes references |
| `containment` | the reference explains too little of the deck | it's thin: feed it more decklists |
| `margin` | two references are too close | `refine-refs --gates`, or alias them together |
| `no eligible reference` | every reference is gated out | check the `requires` / `excludes` lists |

`cluster-shells` proposes names and never decides. It looks in `config/archetype_vocabulary.json`, the format's published
names with the cards that define each (one card in three is flagged weak: Deceit defines two archetypes), then in what
organizers typed for lists with a similar core.

## Reading the note

Each flagged deck carries an empty `Decision:` line:

```markdown
### RobinVahland — Brussels Destination Qualifier
URL: https://melee.gg/Decklist/View/65772f10-...
Melee label : **Bant Combo**  (21/60 slots, 38%)
Card match  : **W-U-R-G Combo**  (58/60 slots, 97%)

Top mainboard: 4x Badgermole Cub, 4x Bloom Tender, 4x Brightglass Gearhulk

Decision:
```

| What you want | What to do |
|---|---|
| Card match is right | Leave it: the numbers go by it already. Type it to make it last |
| Melee label was right | Type the melee label |
| Neither | Type the archetype you want |
| Not sure | Leave it, or write `skip` |

An empty line rules on nothing.

## Running it

```bash
python mtg.py apply-corrections             # read notes, apply everywhere
python mtg.py apply-corrections --dry-run   # see what would change
python mtg.py apply-corrections --list      # what's already been ruled on
python mtg.py apply-corrections --reapply   # after a scrape, restore the rulings
python mtg.py build-refs-from-melee --rebuild-only   # feed rulings into future matching
```

Reads every note it finds, skips entries already recorded, safe to re-run. It prints each folder it searched with a count and **exits non-zero when it finds nothing**, rather than reporting success on an empty run.

Notes written before 2026-08-29 have no `Decision:` line. Add them, pre-filled:

```bash
python mtg.py apply-corrections --backfill --dry-run
python mtg.py apply-corrections --backfill
```

## Where a correction lands, and why that matters

| Written to | Read by |
|---|---|
| `archetype_overrides.json` | This script, on every `--reapply` |
| **`melee_*_pairings.csv` / `*_standings.csv`** | **`analyze/pool.py`, and so the Format page, every report, Matchup Lab and `deck-sim`** |
| `melee_deck_cache.json` | `build-refs-from-melee`, archetype references |
| `mtgo_classifications.json` | `analyze/pool.py`, for the MTGO half of the same numbers |

The bolded row is the point of this skill. `mtg_stats.classify_row` reads `player1_deck` / `player2_deck` straight off the CSV row and never touches the decklist cache, so a correction that only reaches the cache leaves the matchup matrix reporting the old label forever.

Because it writes all four, the next win-rate or matchup check uses the corrected labels with no rescrape.

## Where references come from

Three sources, in order of how much work they cost:

| Source | Command | Gives you |
|---|---|---|
| **mtgtop8** | `python mtg.py build-mtgtop8-baseline --format Standard` | Meta share plus real decklists for the top archetypes, server-rendered HTML, stdlib fetch, no browser. **Start here.** |
| local melee cache | `python mtg.py build-refs-from-melee --rebuild-only` | References for whatever your own scrapes have covered. Better lists, far narrower coverage. |
| MTGGoldfish | — | Fetchable for meta share, but duplicates what mtgtop8 gives and its decklists sit behind more layers. Cross-check only. |

mtgdecks.net returns HTTP 403 behind Cloudflare. Don't build on it.

**Every write to `archetype_refs.json` goes through `classify/refs_store.py`, and merging is the default.** A run only builds references for archetypes it has enough cached decks for, so replacing the whole set meant everything below the bar vanished, silently, exit 0. Now a label absent from a run's output is kept, and a label present is only overwritten when this run has at least as many decklists behind it. Refs from another era or another format are still rejected before they land.

The write reports added / updated / kept / untouched, plus the total decklists behind the references. **That total should climb scrape over scrape.** If it falls, something replaced instead of merging.

Two controls matter:

- `--replace-refs` on `build-refs-from-melee` or `classify-decks --build-refs` discards everything and keeps only this run's output. That's a reset, not a rebuild. It backs up to `archetype_refs.pre-replace.json` first, and nothing should reach for it on a schedule.
- `"pinned": true` on an entry means no automated rebuild touches it. Use it when a reference is anchored on a list no scrape will ever produce. `Four-Color Control (Black Base)` is anchored on Deriu's MTGGoldfish 75, so it's pinned until enough of the field is cached.

**A reference can require a card.** `"requires": ["Inevitable Defeat"]` makes a deck ineligible for that reference unless it plays one of the named cards, whatever its slot overlap says. Slot overlap can't see a colour: three-colour Jeskai Control shares Jeskai Revelation, Tablet of Discovery, Consult the Star Charts, Stock Up and most of a manabase with four-colour Jeskai Tablet, so it scored 30-40 against the wrong reference on every run. Reach for this when two archetypes keep tying and one card genuinely separates them.

**Re-seed after every ban and every set release.** That's what keeps the unnamed share down. On 2026-08-29, seeding from mtgtop8 took it from 42% to 24% in one command.

## Auditing the references

```bash
python mtg.py audit-refs                      # full report
python mtg.py audit-refs --strict             # exit 1 on any error
python mtg.py audit-refs --apply-aliases --dry-run
python mtg.py audit-refs --apply-aliases      # collapse duplicates
```

`fetch-melee` runs the report after every scrape. What it catches:

- **banned / off-format references.** A reference built from the wrong era renames live decks to something that can't be registered.
- **collisions.** Two references sharing 60%+ of their slots produce near-tied match scores, and `classify_decks` picks on raw slot overlap with no margin — so a tie resolves by dictionary order. When one card genuinely separates the pair, `"requires"` settles it; when nothing does, they're one archetype and want an alias.
- **the evidence total.** `Decklists behind them` is the number that should grow. A drop means a writer replaced instead of merging.
- **thin references.** Under 8 cards will over-match anything in its colours.
- **coverage.** How much of the live field has no archetype at all.

`--apply-aliases` collapses labels that `mtg_stats.ARCHETYPE_ALIASES` says are one deck, keeping whichever reference was built from more lists, and backs up to `archetype_refs.pre-alias.json`. Re-run `classify-decks --rerun` afterwards so live decks pick up the merged names.

**The canonical name is always one carried by `config/archetype_names.json`.** That file is the vocabulary the matchup tables, snapshots and win-rate numbers are written in. Adding an alias for a name it doesn't carry splits a deck instead of merging it, and a test fails if you try.

The archetype notes are the user's own, in `Archetypes/` in the format's insights folder (`mtg_workspace.json` has the path, and Matchup Lab's Notes page shows them). A fresh install has the names and none of the notes. Never treat a missing note as a missing archetype.

So naming a new deck is two steps, not one: write the note, then add the alias.

A collision the aliases don't resolve is a real question about what a deck *is*, and that's the user's call. Report it; don't invent an answer.

## Naming an unnamed shell

`card-signal --lens unnamed`, run by `mtg-tournament-analysis`, reports shells it can't name — a group of decks sharing a core, with a pilot count and a finishing record:

```
37 decks / 30 pilots  avg finish 16.0, 9 top 8s
  core: wan shi tong librarian, tishana's tidebinder, dream beavers,
        spyglass siren, kaito bane of nightmares, floodpits drowner
```

That's one archetype with no name, not 37 brews. To bring it in:

1. **Name it** by what the deck does, not by its colours. mtgtop8 filed the Amalia deck as "Orzhov Aggro"; it gains life, so it's Orzhov Lifegain.
2. **Add the name to `config/archetype_names.json`**, then **write the note** as `Archetypes/[C] <name>.md` in the format's insights folder, never inside the plugin: an update replaces the plugin's folder. The manifest is what ships and what the alias test checks; the note is the local detail. Card text from Scryfall — a note describing cards from memory reads as authoritative and isn't. Say which cards are unverified rather than guessing.
3. **Add the alias** in `core/stats.py` so every source's spelling resolves to the new name.
4. `python mtg.py build-refs-from-melee --rebuild-only` picks it up once enough decks carry the label. Or skip steps 2 to 4 and run `deck-rule "<the tool's name for it>" --call "<yours>"`, which works at once.

A shell finishing better than the field with 10+ pilots is worth naming this week. One with 4 pilots and a worse-than-field record can wait.

## Retiring resolved notes

When every deck in a note has been ruled on, the note moves to `Mislabel Review Resolved/`. One `skip` or empty line keeps the whole note where it is.

The folder is the to-do list. What's left in it is what still needs a decision, instead of a note per scrape piling up forever. `--delete-resolved` removes them instead of archiving; archiving is the default because these are vault notes and a wrong call should cost a move, not a recovery.

## Rules

- **Never hand-edit `melee_deck_cache.json`.** A rescrape refetches the deck and overwrites the archetype with no record a human ruled on it. That was the old instruction, and it's why the same decks kept coming back.
- **Don't rule on a deck unless asked.** What a deck *is* is the user's call; they play the format. Surface the disagreement — melee label, card match, top of the mainboard — and let them decide.
- **Do point out consistency.** If 8 flagged decks share one mainboard, say so; they want one answer, not eight.
- **A "new" archetype name is often an old one.** Check whether the 75 already exists under a different label before adding a reference.
