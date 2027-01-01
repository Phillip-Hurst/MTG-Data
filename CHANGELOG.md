# Changelog

## Unreleased

- **The published Android app has a signing key of its own** (test 6). Tests 5 and 5.1 were signed with the key Android's
  tools make for trying things out, whose password everybody knows. `android/sign_release.py` makes the key and signs with
  it, and asks for the password each time. A phone won't take an app signed with another key as an update, so 5.1 has to
  come off first, this once.

## 4.4.0 - 2026-12-31

Matchup Lab is an Android app too, and reading melee.gg is several times faster on a PC. Premodern and Commander are formats
now, and Pauper keeps its paper events.

- **The published Android app is a release build, and says where it's from** (test 5.1). Test 5 went out as a debug build, with
  only Forge's licence in it, and nothing to say which commit it was. Now the first screen and a report give the version and
  the commit, How to use the app links to every licence, says what the app sends and where newer versions are, and
  `android/check_release.py` turns away an APK that isn't fit to publish. GitHub builds the published kind too, and runs
  Android's lint on it.
- **Pauper keeps its paper events.** Events with Pauper in the name, or where nobody plays a rare, are kept out of the
  other formats' numbers. They were kept out of Pauper's too: 12 of the 13 on file. The next update brings them back.
- **A melee.gg search that stops partway says so.** When the list stopped loading with more to come, that was taken for
  its last page. On 2026-12-31 a phone read 24 of 184 events, found none of the 5 it wanted, and said melee.gg was fine.
  Now the search is asked again, and if it still won't finish, the update reads the events it did list and says the rest
  have to wait. The app's melee.gg window also keeps working when you leave the app while it's open, which is what
  stopped it. And the screen stays on until an update has read melee.gg: a new format's window comes four minutes in,
  when most phones have locked, and the paper results were missed.
- **An update on the phone spends less time on mtgo.com.** The two goes at it took 35 of an update's 43 minutes. There's
  one now, and it stops at 12 minutes with the event listings counted in, or sooner when mtgo.com is barely answering.
  The next update takes up the rest. A Legacy update on the phone went from 43 minutes to 15. On a PC too, the months
  are listed side by side, and one that listed today isn't asked for again until tomorrow.
- **An Android app for anybody:** `python android/pack.py --public`. It has every format's cards and none of your
  results. Whoever installs it picks their formats, and their phone gathers the results. It goes beside your own app and
  not over it.
- **Decklists come from melee.gg several times faster, on a PC and on the phone.** One melee.gg page is opened and the
  lists are asked for from inside it, four at a time. A PC loaded a whole page for each list, and the phone asked for one
  at a time. With 0.4 seconds of network delay a list, 48 lists took 59 seconds on a PC and take 8, and 32 took 23 seconds
  through the phone's window and take 5.
- **The phone's melee.gg window shows how far it's got, not the page.** "Reading decklists, 37%, 152 of 412", with a bar.
  It sat on the first decklist for the whole of a new format's few hundred, which looked stuck. The page comes out only
  when melee.gg asks whether you're a person, so you can answer it.
- **The Data page shows how far a long step has got,** on a PC and the phone: the step's percentage and count, and the
  time left from how fast it's going, not from how long it took last time.
- **A decklist melee.gg didn't answer for isn't written off.** One it turned away, for asking too fast or for looking like
  a robot, was put down as private and never asked for again. Now only a list melee.gg says isn't there is put down, and
  the ones written off before are asked for once more. When melee.gg stops answering, the step slows down, then leaves the
  rest for the next update and says so, instead of finishing as if it had read them. On a PC the decklists are read in the
  same visible browser as the events: melee.gg turns away one nobody can see.
- **Stop on a PC stops every core before its next game.** Each one played out the chunk it was on, up to 200 games, after
  the run said it had stopped, and those games were thrown away. The games are played in processes started fresh, as
  Windows always did, where Linux copied the server and its threads.
- **Simulate says how long a run will take on a PC too, and counts the cores.** The estimate was the phone's alone, and
  it took the last run's speed without asking how many cores that run had. The tab's title shows how far a run has got,
  and the page says you can close the tab: the games go on.
- **The Android app builds with the Gradle that comes with it** (`android/gradlew`), and GitHub builds it on every change
  to it.
- **The Android app's games go on when you leave it, on 3 cores.** They were played on one core, in the app's own process,
  which Android freezes when you switch apps and closes when it wants the memory. Now 3 processes of their own play them, and a
  notification says they're going. A 40,000-game run was 2 hours and 45 minutes of somebody keeping the app open. If Android
  closes the app meanwhile, opening it again picks the run up where the games have got to.
- **A card's other printed names work.** Paste a list with Paths of the Dead, the Lord of the Rings printing of Cavern of
  Souls, and Prep said it wasn't a card. 811 of these names come with the tool now, a refresh adds the new ones, and a
  name printed since then is looked up on Scryfall when you paste it. Scraped lists are read the same way.
- **Simulate keeps a list for each format.** Your Standard list used to follow you into Duel Commander, where it's never
  legal.
- **The Android test app is laid out for a phone.** It opens on Dive in and How to use the app. Inside there's a bar along
  the bottom, tables that fit the screen, a tap for a card's picture, a replay you can follow, and a Back button that closes
  what's open.
- **The app fetches its own results.** Update reads MTGO, mtgtop8 and melee.gg on the phone, with the same scripts a PC runs, and
  carries on if you leave the app. melee.gg opens in a window of its own while it's read. The format menu adds, pauses and removes
  formats, as on a PC.
- **Premodern and Commander.** Both are in the format menu. Premodern has MTGO, mtgtop8 and melee.gg, and its results go back to
  its last ban, in January 2026, because new sets add nothing to it. Commander is cEDH tournaments from mtgtop8: what's played, the
  lists and the finishes. mtgtop8 doesn't say who beat whom, so it has no win rates.
- **Other formats keep their own deck names.** Standard's list of nicknames was applied to every format, so a Modern deck
  somebody had only called "Izzet" was counted as Izzet Spellementals.
- **A paper deck with only colors for a name goes by its cards, and so does its record.** melee.gg calls Premodern's Goblins
  "Mono-Red". 92% of the format's paper matches had a side like that, and 38% do now. The rest play a list that's like nothing
  anybody has named.
- **An update finds the mtgtop8 events it missed.** It read the newest 20 and stopped, so a week or two away lost the rest. It goes
  back page by page to the last one you have.
- **The card file is 4 MB, and there's one download for all your formats.** MTGJSON's file is 53 MB, and each format kept a copy and
  fetched it again every week. An update now keeps every card and drops what nothing reads, which is mostly what cards are called
  in other languages. Files you already have are cut down the first time. The simulator opens its cards in half a second, with
  175 MB of memory where it took 776, and plays the same games.
- **The Android app is 36 MB. It was 55.** It carried the emulator's copy of Python, and a copy of the simulator's card scripts for
  every format.
- **The photos in the docs are a third of the size.** They were two thirds of the repo, and of what installing the plugin fetches.

## 4.3.2 - 2026-12-30

A deck of your own stays your deck on Prep, even when nobody in the results plays it. And the
simulator can see the other side of the battlefield: every count of an opponent's permanents
used to read 0.

### Prep

- **A list nobody's played is still your deck.** A Duel Commander brew whose commander isn't in
  the results saved, then Prep asked "What are you playing?" again, so it looked like the save
  had failed. Now it shows your commander and its art, your list's size and anything wrong with
  it, and a **Simulate it** button that opens Simulate with your list loaded. With no results to
  set it beside, Simulate is where its numbers come from. A Standard list that matches no deck
  gets the same.
- **Your commander is found where exports put it:** under a Commander heading, in the sideboard
  (MTGO), or by itself after a blank line at the end (Moxfield). One or two cards at the end only
  count if they're legends, so a block of lands that ends on two duals keeps both. When there's
  no commander to find, Prep says so and how to fix the list.
- **In a commander format, a new list says which deck you're on.** Pick Uro, then paste a Kefka
  list, and Prep follows the list. It used to keep Uro, and set Uro's numbers beside your Kefka
  cards.
- **`python mtg.py prep` names the commander** of a list nobody's played, as the page does.
- **Simulate's check answers for the list in the box.** With two checks out at once, a list
  handed over from Prep while the old one was still being checked, say, the older answer could
  land last and stay on screen.

### The simulator

Found by checking our card coverage against phase-rs's.

- **Counts of the opponent's permanents read 0.** Forge's `Count$Valid` counted your battlefield
  only, so "if an opponent controls more lands" and "creatures they control" were always 0, and
  nothing flagged it. 131 Forge scripts use one of these counts. Tithe finds its second Plains
  now, Break Under Pressure takes the creature or planeswalker with the greatest mana value they
  control, and Fire Covenant can split its damage among every creature on the battlefield, not
  only as many as you control.
- **An exiled card its owner may cast back is named.** Soul Partition, Elite Spellbinder and
  Invasion of Gobakhan read as plain exile and counted as played in full. They still play as
  exile, and coverage lists them as partial, with the recast named.
- **Tax Collector's tax lasts until your next turn,** as printed. A spell cast in answer on the
  turn it came down used to pay nothing.
- **Mawloc** says what it doesn't play: the damage the creature it fights deals back to it.

Games saved on Simulate start afresh, as they do after any engine change.

## 4.3.1 - 2026-12-29

An overnight update failed, and that led to the rest of this. A site that's down now costs you that
site's new results and nothing else, every format opens on what's happened since it last changed,
and the page got a going-over.

### When something's down

- **One failure used to take the rest with it.** An error in one format stopped every format after
  it, and the note that says what happened never got written. Each format stands alone now, and so
  does each step: names, win rates and the page are worked out from what's on file.
- **MTGO falls back to MTGGoldfish, and it works now.** The old fallback saved decks with no cards
  and dates the tool couldn't read, and threw away every event over 45 days old. One league saved
  that way stopped every MTGO update after it. If you have any, the next update cleans them up.
- **melee.gg gets three tries at its search.** If that's no good, it reads events it already knew
  about and hadn't got to.
- **The card list can come from MTGJSON** for a day when Scryfall doesn't answer.
- **A scheduled run waits for a connection,** up to 30 minutes, and goes back to a site that failed
  half an hour later. A step that hangs is stopped after three hours.
- **A source that worked in the last three days is a warning,** not a failure. After that it's a
  failure.
- mtgtop8 shows up in the freshness list, beside the others.

### How far back

- **An era ends the same way in every format:** a new set, or a change to its ban list. Only
  Standard worked like that. The others showed the last eight weeks, whatever had come out in the
  middle of them, unless there'd been a ban.
- **Look further back from the first menu on the Format page.** It goes one set or ban at a time,
  then everything on file, or a day you pick. `--since all` does it in a terminal.
- **Older results stay.** Each update used to clear Standard's older MTGO lists out, so "this era
  and the one before" had nothing from the one before on MTGO. The next update puts back what it
  took, from the archive folder. `archive-era` is there if you want old files gone.
- **MTGO is read back to the start of the era before this one,** for every format. The first update
  takes longer for it.

### The page

- **The Notes page is fixed.** In 4.3.0 a style meant for Your games squashed the list of notes to
  one line.
- **A page can't come up half loaded on Windows.** It asks for everything at once, and the app only
  let five requests wait, so on a busy PC the rest could be turned away. Now 128 can.
- **The page with the simulator is called Simulate.** It had the app's own name, Matchup Lab.
- **Every page says it's loading.** You used to get an empty one for a few seconds. The numbers come
  in about half the time, too.
- **When card data won't download,** Simulate says so and has a Try again button. It used to print
  the error.
- **Dates read the way you'd say them,** like 27 Dec, and hyphens have lost the gaps around them.
- **It works in half a screen.** Simulate stacks up, tables drop the columns they can spare, and the
  tabs stay on one line.
- **It works from the keyboard and with a screen reader.** The arrow keys go along the tabs, every
  control has a name, and the grey text is easier to read.

### Under it

- **One of each.** Ten scripts read `mtg_config.json` their own way, and half of them ignored the
  copy in a format's folder. MTGO's three routes had a writer each, and the pages had three copies
  of the same helpers. About 20 functions nothing called are gone.
- **`archive-era --format` archives that format.** It moved Standard's MTGO files whatever you
  asked for.
- **The tests open every page in a real browser,** at three widths, with the keyboard.

## 4.3.0 - 2026-12-27

This was a set of scrapers for Claude to read. Now it's a web app you run from the page. Add a
format, update your data, test your list, go back over your Arena games and keep your notes, all in
the browser and all on your computer. Claude's skills still read the same data, and you don't need
them, a terminal or Obsidian to use it.

### Add a format

- **The format menu lists every format you could add,** with how far back its cards go. Click
  one, and it makes the folders, fills it and puts it on your list. It opens as soon as the
  first lists are in, and the rest keeps coming behind it.
- **First time here?** Matchup Lab asks which format to start with. You don't have to go through
  setup first, unless you want your data somewhere else.
- **Pause a format or remove it** from Your data. Its files stay where they are either way, and
  a format you add back picks up where it was.

### Update data

- **One button runs the same steps the schedule does.** You see each step, how long it took last
  time and about how long is left.
- **Your pages keep their numbers while it runs.** They change once, when that format is done,
  and it says how many new lists and matches came.
- **You can close the page.** The update carries on, and the page picks it up when you're back.
  "Stop after this step" keeps what's been read.
- **A run you typed or scheduled shows up too,** and so does one on another PC that shares the
  folder. Only one goes at a time, because two would write the same files.
- **It can start by itself when you open the lab,** if a format's more than a day old. That's off
  until you turn it on.

### Your data

- **Every day gets a bar,** MTGO and paper apart. A day with nothing on it is a gap you can see.
- **mtgtop8 lists only its newest 20 events.** For Standard that was 9 days on 27 December.
  Update at least once a week, by schedule or by hand, because what drops off that page is gone.
- **Leave an event out** from the Events tab, which lists every event on file now, not only the
  ones with match results. It's out of every page, report and simulated opponent until you put
  it back.
- **Rename one list** inside its event.
- **Your data lists what you've changed,** and each change has an undo. Deleted notes and runs go to
  a bin that only you empty.

### Your games

- **A new tab in Matchup Lab holds your Arena games.** Paste your untapped.gg profile link once,
  and one button fetches what's new. Open any game and replay it on the same table the simulator
  uses, with your real draws. Opponents' names are never kept.
- **The simulator plays your turns beside you.** It gets your position, with the cards you'd seen,
  and plays the turn 20 times. The list shows which cards you and it use differently, and only the
  gaps that luck wouldn't make are marked.
- **Read a gap as a question about one of you.** Over 89 games it cast exactly what I did 55% of the
  time, and the first gap it found was its own mistake (below). It can't see a plan or a bluff,
  so grading a line still takes a review.
- **Start a review from a match.** It opens a note with the turns worth a look already in it.
- `python mtg.py arena get` and `arena check` do the same from a terminal. Arena has Standard and
  Pioneer, so the tab's only there for those.

### Notes

- **A third page has everything written about a format:** a note for each deck, your match
  reviews, your play profile and the snapshots, with search across all of it.
- **The decks people play come first,** by share, with a plus beside each one you haven't written
  about. A new deck note starts with its results in it.
- **Edit one section or the whole note.** An update that lands while you're writing doesn't get in
  the way. If another program changed your words, saving says so and writes nothing.
- **Hold the pointer over a card's name** to see the card.
- **A deck's panel on the Format page** shows the start of your note.

### Past runs

- **Every run is kept,** with its options, results and replays. Name it, say what you took from it,
  open it, or set it up again. Runs from the command line go on the same list.
- **They're drawn on one scale,** each matchup a dot, so you can compare runs at a glance.
- The page doesn't write a report to your notes folder after every run any more. "Keep the report
  as a note" does it when you want one. A second run that day used to write over the first's.

### Rotation

- **A Rotation tab says what you're about to lose.** 7 sets leave Standard on January 29, or
  February 2 on Arena, and take 1,643 cards. It counts the spells and lands your list loses, and
  names a card that stays for each job one of them was doing.
- **Every deck too,** spells and lands apart, one vote a player, and nothing ranked on fewer than 10
  players. Gruul Aggro would've topped the table on 34 lists by 6 people.
- **It doesn't forecast.** Three ways of saying who survives and what rises were tested on five past
  rotations, and all three failed. The numbers are in `docs/rotation.md`.
- `python mtg.py rotation` prints it.

### The simulator

- **Superior Spider-Man waits for something worth copying.** With Uldaros or Deceit in the graveyard
  I cast him 64% of the time I could, and the simulator 28%. Now it's 74%. With neither
  there, both of us wait.
- **It knows what copying Uldaros is worth:** the instants and sorceries he'd copy with it.
- Checked on the 13 matchups with the most real results, 1,260 matches: the average miss went from
  15.8 points to 13.0. Over the whole format it's level, 12.5 to 12.9 on 549 matches. Decks without
  Spider-Man play exactly as they did. Run `sim-check --save` once to bring the
  "real" figures beside your opponents up to date.

### Changed

- The header is the same on every page. The results window and source sit with the tabs they
  change.
- `python mtg.py refresh` fills a new format from nothing, skips paused ones, and stops if
  another refresh is going.
- Setup and the page share one list of formats (`core/workspace.py`).
- **The README and the guide start from the page now,** with pictures of each part and how to use it.
- A clone opens with `python mtg.py matchup-lab` and nothing else to run first. Setup in the terminal
  is still there.

### Fixed

- **A refresh cut deck notes short.** It replaced everything from the first Matchup data heading
  down, so it took the numbers frozen at a ban and anything written below the table. It replaces
  its own section now, and a recap added to a snapshot stays too.
- **`deck-check` and `vod-review` kept notes inside the plugin,** where an update deletes them. All the
  skills use the notes folder now.
- A name given to one mtgtop8 or MTGO list applies at once, not after the next refresh.
- **Formats other than Standard refresh cleanly.** `classify-decks` was reading Standard's file
  names for every format, so Modern and Pioneer always ended with a failure. A format with only
  MTGO results gets its weekly snapshot now too.

## 4.2.0 - 2026-12-27

The page opens on your deck now. Pick what you're playing, or paste your list, and the Prep
tab has what you need to know before an event. It remembers both.

And the review queue is gone. It had 1,429 decks in it, waiting for someone to name them by
hand. That's an evening you could've spent learning your deck. The tool names them for you,
and asks a question only when your answer would change what you prepare for.

### The Prep tab

- **The field you'll meet.** Your matchup against each deck, its range, and what it's worth to
  you: how much it adds to or takes from 50%, given how often you'll see it. The costliest
  matchup is on top, and nothing's green or red until the results are sure of it.
- **Your list beside the others.** The staples you don't have, the cards few people play, and
  where your numbers differ. If your deck has two builds, you're compared with the one
  you're on.
- **What its pilots are changing.** A card that went away and came back says so. No More Lies
  fell from 92% of Azorius Momo's sideboards to 46% over 2 weeks, and it was at 61% in the
  second of them.
- **Newest good results,** each with what it changed from the consensus list.
- **What's moved in the format,** decks and cards. A move that could easily be luck stays off it.

`python mtg.py prep` prints the same thing. Give it `--deck` or `--list`.

### The tool names the decks

- **A list takes the name of the lists it's closest to.** mtgtop8's editors sort decks by
  hand, and `fetch-named-lists` now collects those lists to compare against. When 4 of the
  5 closest agree, that's the name. Otherwise it's marked as a best guess.
- **A deck nobody has named gets a working name:** its colors and the card that makes it
  different, like "Grixis (Ashling, Rekindled)".
- **A name can't claim a color the deck doesn't play.** A mono-green list won't get filed
  as Selesnya because the other 54 cards match.
- **The page says how often it's right,** measured against names people gave: 94%, and it can't
  name 11% of those lists.

### A second check on every name

Every site called Dimir Uldaros "Dimir Control", and 126 lists ended up under the wrong
deck. So the cards get a say.

- **Two decks under one name get separated.** If one group shares less than half its cards
  with the rest, it gets its own row and its own record.
- **Two names for one deck get combined.** Selesnya Michelangelo and Selesnya Aggro are the
  same cards under two sites' names, so they're one row now.
- **A paper list goes with its cards when they clearly belong to another deck.** Names at paper
  events are typed by hand. Six players on Izzet Mission were down as something else.
- **In between, you decide.** The Format page asks at most 3 questions, and only when the
  answer moves a deck by a point or more. One click settles every list like it, now and
  in later scrapes. Skip it, and the guess stands.

If a name's wrong, open the deck and rename it. Undo is right there. `deck-rule` does the
same from the command line. Rules live in `config/archetype_rules.json`, and the Format page,
the reports, Matchup Lab and the simulator all follow them.

### Five rulings

- A Dimir list with Uldaros Theorix and Superior Spider-Man is Dimir Uldaros. Dimir Control
  never plays Superior Spider-Man.
- Selesnya with Icetill Explorer and Earthbender Ascension is Selesnya Landfall.
- Red Deck Wins with Lightning Strike and Impractical Joke is Red Burn.
- UR Aggro was two decks. The one with Hired Claw and Colorstorm Stallion is Izzet Aggro, and
  the one with Tiger-Seal and Seasoned Cryomancer is Izzet Draw 2. They share 26% of their
  cards.

### Better everywhere

- **The last 2 weeks' record sits beside the whole era's.** Four-Color Control is 214-174 since
  November and 49-60 lately. You want to know both.
- **A deck's rise or fall is in color only when it's more than luck would do.**
- **Hover over a card's name to see the card.**
- **Changing the window or the results you read takes a fraction of a second.** It was 4 to 7.
  The field you set in What to play stays set while you do it.
- **Renaming a deck to one it's nothing like gets a question first.** You'd be adding two
  decks' records together.
- **More lists paste cleanly,** in Matchup Lab too. MTGO's own export marks the sideboard with a
  blank line, and that used to read as a 75-card maindeck. Now it's a sideboard, even if your
  count's a card out. Collector numbers, Moxfield tags, `SB:` lines, `Fire/Ice` and missing
  accents all work. If a line can't be read, the page tells you which one.

### Fixed: the scrapers

- **Three MTGO Challenges counted twice.** mtgo.com lists a Challenge under the day it was
  posted, then moves it to the day it was played, and we read it as another event. That was 88
  lists and 63 matches of this era. `data-check` looks for it now.
- **20 Standard lists counted twice.** mtgtop8 put one 48-player Challenge up on two pages, and
  spelled Kíli without the accent, so its copies didn't match MTGO's. Boros Dwarves looked
  like 3.1% of the last 2 weeks. It's 2.2%.
- **Every sideboard from mtgtop8 was thrown away.** The site has them and our reader dropped
  them, so the Cards tab counted those decks as boarding nothing. That was 83 of the last 2
  weeks' 672 Standard lists.
- **MTGO leagues came up short.** A league's page keeps growing after its day, and we read it
  once. The one for December 7 had 8 lists that afternoon and has 10 now. It's read again
  until 2 days have passed.
- **mtgo.com's pages come and go.** A refresh goes back near the end for the ones that wouldn't
  load, and stops asking what was on in a month that's over.
- **A site that's down or half up can't take away what's on file.**
- **A refresh on a PC without the melee.gg browser skipped a naming step,** and called the
  Izzet Mission deck Izzet Control. It runs everywhere now, and finds the browser tools if a
  second Python on the PC has them.
- **A second refresh on the same day didn't update that day's snapshot.** Now the last one
  counts. One you labelled yourself stays.

### Fixed: the page and the reports

- **Opening the mislabel note could've cost you 232 rulings.** Every line came filled in, so
  running `apply-corrections` on a note you hadn't read would've approved all of them. A
  line you cleared was read as "---". Both notes are optional now, and their lines start
  empty.
- **859 players was 859 entries by 555 players.** The page says both.
- **Playing a league and a Challenge on the same day counted one list twice.**
- **A mirror between two decks that shared a name threw the result away.** Once the names
  are separated, the match counts.
- **Decks from this set are only compared to this set's references.** 147 of the 163 on file
  were from older ones.
- **A 5-0 showed up as "7".** That was its line on MTGO's page. Leagues don't have places.
- **One list of nothing but basics could crash the page.**
- **Lukáš is spelled Lukáš now.** mtgtop8's accented names were losing letters.
- **Closing your laptop could stop the page's server,** and you'd open it to a dead tab.

## 4.1.0 - 2026-12-24

The Format page said Jund Sacrifice was the deck to beat. The weekly note said Boros
Pixie. Both came out of this tool on the same afternoon.

The page was reading everything. The written reports still counted melee.gg alone, which
hadn't listed a new event with results in a month. 4.1.0 puts every tool on the same data,
and gives you one command to keep that data current.

### One set of numbers

- **The reports print the Format page's numbers.** `winrate-analysis`, `matchup-matrix`,
  `update-archetypes`, and `build-baseline` had 679 Standard matches to work with. They have
  2,276 now, the same as the page.
- **`card-signal` reads every list, under the page's names.** It called 67% of Standard
  unnamed. It's 9%.
- **The review queue shows what the page calls each deck,** with a table at the top, so you
  can rule on a few dozen names instead of 1,500 decks.
- **Three decks stop being split in two.** Jund Aggro is Jund Sacrifice, UW Control is Azorius
  Control, and Orzhov Amalia is Orzhov Lifegain.
- **`data-check` tests all of that.** On its first run it found 2 league lists nothing was
  reading: a player with two 5-0s in one league has two lists at one address, and the pool
  kept the first.

### One refresh

- **`python mtg.py refresh` updates every format,** and the scheduled task runs the same
  thing. The schedule used to cover Standard and leave Duel Commander to whoever remembered.
- **One source going down doesn't stop the rest.** From 26 November to 21 December every
  scheduled run lost melee.gg and skipped the reports with it.
- **The result goes in your notes,** in `[C] Data Refresh.md`.

### Fixed

- **A missing month looked like a quiet one.** mtgo.com's December listing came back empty 6
  times on 24 December. The run left 6 events and 140 decks behind and `status` said ok. It
  now tries the listing's second address, comes back for it later in the run, and says so
  if it never arrives. An event that's listed and won't load gets the same treatment,
  and slow pages get 40 seconds to answer instead of 10.
- **Four dead pages failed every run.** A league page that's still empty a week later, on 3
  different days, is left alone.
- **Unbanned cards stayed banned.** Uro and Geist of Saint Traft came back to Duel Commander
  on 30 November, and references built around them were still being thrown out.
- **An untouched review queue would have been applied as 1,426 rulings.** The reader looked
  for "(closest match:" and the writer had been putting "(closest:". If you've ever run
  `classify-decks --apply-reviews`, look for references with names starting "(closest".

Snapshots from before this count different events, so the first one after it shows no
week-over-week change and says why.

## 4.0.0 - 2026-12-23

You've got an event coming up and a few evenings to test. What will you face, and
which matchups deserve those evenings?

You could get most of that out of 3.1.0 if you knew which command to run. But its
simulator only played 23% of the cards in Standard's top decks properly, so testing a
Standard list in it didn't tell you much.

4.0.0 puts the format on one page and teaches the simulator Standard's cards. It's one
release for everything since 3.1.0.

### The Format page

Open Matchup Lab and click Format. `python mtg.py format-view` prints the same numbers
in a terminal.

- **What you'll face.** Each deck's share of the field, with the last 2 weeks beside it.
- **What's winning.** Every win rate comes with a range, and the range allows for one
  strong pilot playing a lot of rounds. On 200 made-up formats where the answer was
  known, those ranges caught it 94 to 95% of the time.
- **Matchups.** Each cell shows the real matches behind it. Most have fewer than 15, and
  the page tells you when an estimate is mostly a guess.
- **A test plan.** Tell it your deck and how many matches you have time for. It splits
  them by how often you'll meet each deck and how unsettled the matchup is, then gives
  you the lists and a log sheet.

There's more behind those numbers too. MTGO publishes Challenge records and top 8
brackets, and nothing here was reading them. Star Trek went from 619 decided matches to
2,063.

### The simulator

- **It plays Standard.** 97% of the cards in the top 22 decks play in full. Warp, spree,
  plot, Sagas, and Vehicles all work, and Clues and Treasures sit on the battlefield
  until you spend them. `deck-sim --coverage` names the cards it still can't play.
- **It makes better decisions.** Blockers work together, combat tricks get cast, hands
  go back when the lands can't cast them, and removal goes at the card that's winning
  the game. (It used to stop casting removal at 5 life, which is exactly when you need
  it.)
- **Opponents play the way their decks do in coverage.** The sources are in
  [opponent playstyles](docs/opponent-playstyles.md).
- **Matchup Lab runs in your browser,** served from your own machine. Paste a list, add
  a swap, then click any game to replay it with the card images.
- **Games run to turn 15.** At turn 10, 44% of test games against Four-Color Control were
  still going.

### How far to trust it

The simulator played out the pairings from 805 real Standard matches. A deck's win rate
came out 11.7 points off on average; 3.1.0 was 13.1 off on the same test. About 5 points
of that is luck, because 805 matches can't settle it any closer.

It picks the right favourite in a single matchup 55% of the time. That's close to a coin
flip, so get your matchups from the real results on the Format page.

Where it helps is your own list. Swap 2 cards, play both versions against the same decks
with the same shuffles, and see if the change did anything.

A few hurdles to know about:

- It plays game 1 only. More than half of real games happen after sideboarding, so this
  is the biggest gap left.
- Mono Green Landfall and Selesnya Michelangelo win too much in it. Jund Sacrifice,
  Azorius Momo, and Izzet Mission win too little. Matchup Lab flags them beside the
  opponent.
- Duel Commander decks come out 10 points off on average, over 1,487 real matches.

### Fixed

- melee.gg moved its event list in late November, and every scrape after that came back
  empty. They work again.
- Events carry dates now. 24 of the 65 in the "current" Standard pool were played before
  the era started.
- MTGO sells the Spider-Man cards under other names, and 1 MTGO list in 6 had one. Each card
  goes by one name now, and so does each deck.
- A file that can't be read stops the run and gets named. It used to count as empty.

### Before you update

- Rerun both sides of any comparison. Simulator numbers from 3.1.0 don't line up with
  these, and saved Matchup Lab games start over.
- The old playstyle names (`greedy`, `hold`, and `plan`) still work.
- `python mtg.py status` tells you what's stale or broken, and which command fixes it.
- Starting fresh? Clone the repo, run `python scripts/setup_workspace.py`, and open
  `Matchup Lab.bat`. Allow 10 minutes a format, and MTGO's win rates are there when it's
  done.

## 3.1.0 - 2026-12-21

**Matchup Lab**: deck-sim's games from a window (`python mtg.py matchup-lab`,
or `Matchup Lab.bat`).

- Pick a format from those with scraped lists on disk, open or paste your list
  (checked for legality), choose matchups or the full meta, set games per
  matchup, playstyle, turns and optional swaps, and run. Results show in the
  window, field-weighted, with each swap's change per matchup; the report and
  JSON go to the format's insights folder.
- Games run in chunks of 200 over every core but one, seed-major so a stopped
  run leaves every variant even. Chunks are saved under `~/.mtg-data/lab` and
  reused by any later run that plays the same pairing: Stop then Run resumes,
  more games adds to what's there, a new swap replays only the swap. A change
  to the engine starts afresh; chunks untouched for 30 days are cleared.
- Same seeds and list picks as deck-sim, so the numbers match it.
- `--no-gui` runs it from the command line, `--vs` naming matchups.
- **Workspace paths written on another machine are found on this one.** The
  workspace file names folders under one Windows user; on a machine with
  another user folder every command fell back to the checkout. A missing path
  now resolves to the same tail under the workspace's own folders.
- 9 tests, 621 in all.

## 3.0.1 - 2026-12-21

deck-sim answers planeswalkers with the cards that can.

- **Modal removal picks its best target across modes.** Sheoldred's Edict's
  planeswalker mode was played as a creature edict, and an edict ignored what
  it may take. It now takes a planeswalker when that's the best mode.
- **"Discard a card or pay 3 life"** (Bitter Triumph) is charged as the spell
  is cast: life while that leaves 8 to spare, else the worst card in hand.
  It was free.
- Destroy removal read from oracle text hits a planeswalker only when it
  says so; Terminate killed planeswalkers.
- Kefka list, 5,000 games a matchup: Bitter Triumph for Terminate is a wash,
  -0.2 wins and +0.3 losses. In 1,200 traced games against Aragorn and
  Atraxa it killed 22 planeswalkers, against 71 commanders Terminate kills
  too.
- 611 tests.

## 3.0.0 - 2026-12-21

deck-sim reads card abilities from Forge's card scripts instead of guessing
them from rules text, says which cards it plays, and plays planeswalkers and
activated abilities. Every number changes; rerun anything older. 2.8.0 and
2.9.0 were built on the way here and never released; what they found is
folded in below.

- **Forge as the card source** (`sim/forge.py`). Forge describes every card in
  668 building blocks: effect types, trigger modes, statics, replacements,
  keywords. The translator plays them block by block: spells, modes (the
  best N for the board, Confluences repeating), triggers (enters, dies,
  attacks, combat damage, casts, upkeep, beginning of combat, an opponent's
  searches), statics (cast limits, taxes, equipment bonuses), replacements
  (graveyard-to-exile, search stealing, reanimation hate), tutors,
  reanimation, equipment, protection from the board. Filters and amount
  formulas are read from the script. Costs and alternative costs still come
  from the oracle-text tagger, which is also the fallback for a card with no
  script.
- **Fetching.** Scripts are sparse-cloned with git into a temp folder and kept
  as `forge_cards.json.gz` in the data folder (34,483 cards, about 4 MB),
  refreshed weekly. Forge is GPL-3 and this repo is MIT: nothing of Forge's is
  in the repo. `--no-forge` runs on the tagger alone.
- **Planeswalkers.** Starting loyalty from the card, not mana value plus one.
  One loyalty ability a turn, the one worth most now; a minus that would kill
  the walker has to be worth the walker. Attackers that can finish a walker
  attack it unless the attack is lethal; burn finishes one. Before, four
  walkers had a hand-written ability or two and every other walker did
  nothing, and no walker could die.
- **Activated abilities** of permanents with costs in mana, tapping,
  self-sacrifice, life or a discard: once a turn in the main phase when worth
  the cost, keeping up the mana an instant in hand needs (Ghost Vacuum,
  Stoneforge Mystic, Cathar Commando, Shorikai). Pithing Needle and other
  "can't be activated" statics stop them; before, the engine claimed to play
  those statics because nothing was activated.
- **Zone events.** Every graveyard move goes through `Game.bury` (Dauthi
  Voidwalker exiles instead) and every library search through
  `Game.search_library` (Opposition Agent takes the card; fetchlands too).
  Revolt is tracked for Fatal Push. Exile removal exiles.
- **Card coverage** (`sim/coverage.py`). Every report opens with what share of
  each list is played in full, and names, card by card, the blocks that
  aren't. Pools under 60% are flagged `(low)`. An unknown filter condition
  never matches; an unknown amount, an unhandled narrowing parameter or a
  temporary exile (Flickerwisp) marks the card partial instead of being played
  wrong. `--coverage` reports without playing.
- **`card-census`** runs every legal card in a format and ranks untranslated
  blocks by the cards that need them and by copies in a pool, and reports the
  newest sets. Duel Commander: 18.3% of 31,419 nonland cards played in full;
  the top gaps are zone-change triggers, continuous statics and other
  activated and triggered shapes.
- **Fixes on the way:** delve counters only for cards that say so (every delve
  creature got Murktide's); Consult the Star Charts kicks with spare mana and
  reaches the graveyard.
- **Removed:** the per-card code Forge now covers: Brainstorm, Flow State,
  Change the Equation, Narset's Reversal, Appetite for Brains, Strategic
  Betrayal, and the hand-written walkers (Liliana of the Veil, Jace, the Mind
  Sculptor, The Theorist, Quintorius, Ral Zarek, Kaito).
- Kefka list, 5,000 games a matchup against the post-ban top 10: 53.3% wins
  (2.7.2: 57.5%), 26.5% losses (23.0%). Matchups without planeswalkers moved
  about a point; the ones with Teferi, Time Raveler or Oko lost 4 to 7. Our
  list is 83.6% played in full: our four walkers now play their real
  abilities, and their ultimates and statics that aren't read show as
  partial where hand-written code used to count as full.
- Tests run on scripts written for them in Forge's syntax
  (`tests/fixtures/forge_scripts.txt`) and never fetch. 609 tests.

## 2.7.2 - 2026-12-21

deck-sim fixes from the Kefka candidate tests, and six more cards.

- **Card names.** A card's own name now wins over another card's face name.
  MTGJSON's Secrets of Strixhaven prepare cards carry Lightning Bolt and
  Swords to Plowshares as faces, and sort ahead of them, so a refreshed
  card cache played Lightning Bolt as Emeritus of Conflict. 13 names
  collided; 2 of them (Bolt, and Swords at 117 copies) are in the Duel
  Commander pools.
- **Sweepers kill by the option they paid for.** `try_sweeper`'s `dies()`
  was called after its loop and read the last option weighed: Toxic Deluge
  killed toughness 5 or less whatever X it paid, and Fire Magic always
  killed as if kicked twice. The pyproject note on B023 says so.
- **Brainstorm** was never cast (no window picked it up) and, when it was,
  drew 1. It now draws 3 and puts back the 2 least useful cards, better one
  on top. It's cast at the opponent's end step with spare mana, or on our
  turn with no land in hand.
- **Flow State** had both the look tag and the Ponder branch, so it always
  took 2. It takes 1, or 2 with an instant and a sorcery in the graveyard.
- **Starting Town** enters untapped on its controller's first three turns.
- **New cards:** Change the Equation (both modes, which also lets the
  opponents' copies counter Kefka), Narset's Reversal (returns an instant
  or sorcery to hand; the copy isn't modelled), Appetite for Brains,
  Strategic Betrayal, Extinction Event, Collective Brutality (escalates
  with a spare card: kill a toughness 2, take an instant or sorcery,
  drain 2).
- The land-light cantrip loop checks a card is still in hand, since
  Brainstorm can put one back.
- 13 new tests, 558 in all. 12 of them fail on 2.7.1.

## 2.7.1 - 2026-12-21

Discard plays by its own text, and deck-sim plays three new cards.

- **Discard restrictions.** Through 2.7.0, Dreams of Steel and Oil played
  as Thoughtseize, and Duress and Inquisition of Kozilek ignored their
  restrictions. Each now takes only what it may:
  - Duress: a noncreature, nonland card. A noncreature artifact is fair game.
  - Inquisition of Kozilek: a nonland card with mana value 3 or less.
  - Dreams of Steel and Oil: an artifact or creature card from hand, then
    one from the graveyard, and both are exiled, so neither can come back
    by reanimation.
  - A cast that finds nothing legal is counted as `discard_whiffs`.
  - The tagger reads these from oracle text, with the override table as
    the backstop.
- **Hexing Squelcher.** Can't be countered, ward of 2 life on itself and
  every other creature its controller has, and its controller's spells
  can't be countered. Removal that can't pay the ward isn't cast.
- **Chaos Defiler.** Battle Cannon on entering and on dying: in a 1v1
  game, destroy the opponent's best nonland permanent. It doesn't target,
  so hexproof and ward don't stop it.
- **The Wondrous Wasp.** On entering, taps the opponent's best creature,
  which loses all abilities while the Wasp stays. Tapped creatures don't
  attack; the blank lifts when the Wasp leaves.
- 13 new tests, 545 in all. Six of them fail on 2.7.0's discard.

## 2.7.0 - 2026-12-21

Spells now fight on a stack, and the planner counts the damage it takes
while holding.

- **Counter wars.** A spell goes on a stack and both players answer in
  turn until both pass, starting with the player who didn't cast it.
  - A player answers only when the stack is going against them and the
    spell at the bottom is worth a card (the old 3.5 bar, or a commander).
    They pick the cheapest response that turns it.
  - A counter can target any opposing spell on the stack, so counters get
    countered (Pyroblast on Mental Misstep, Memory Lapse on Remand).
  - The stack resolves top-down. A counter whose target is gone or can't
    be countered does nothing.
  - Soft counters (Force Spike, Mana Leak, Mana Tithe, Daze) check at
    resolution whether the controller can pay, and the controller pays if
    they can.
- **Protection in response.**
  - Veil of Summer: our spells can't be countered, hexproof from blue and
    black, and it draws if they cast a blue or black spell.
  - Surge of Salvation: hexproof, and damage from black and red sources to
    our creatures is prevented.
  - Flare of Fortitude: hexproof and indestructible.
  - Slip Out the Back and Galadriel's Dismissal phase a creature out until
    its controller's next turn.
  - Reverent Mantra and Brave the Elements give protection from the
    threatening spell's colour.
  - Rebuff the Wicked counters only a spell that targets its controller's
    permanent.
  - These are read from oracle text, so similar cards get tagged too.
- **Removal locks its target when cast** and fizzles if the target turned
  illegal by resolution. Indestructible stops destroy and damage. Instant
  removal, flashback removal, flash creatures and sweepers all go through
  the stack. Protection that covers the whole board saves creatures from
  sweepers.
- **A permanent's removal ability doesn't lock a target when the permanent
  is cast.** Liliana of the Veil's −2 reads as an edict, but nothing can
  answer it until she activates it.
- **"This spell can't be countered" is read** (Abrupt Decay, Long
  Goodbye).
- **Tagger fixes:**
  - Long Goodbye kills mana value 3 or less (it read as any creature).
  - Consign to Memory only counters colourless spells.
  - Spider-Sense only counters instants and sorceries.
- **Sweeper fix:** a soft counter on a sweeper now checks the caster's mana
  after they paid for it.
- **`--one-layer`** plays the 2.6.0 response window, for comparing old and
  new on the same seeds.
- **The planner charges for damage.** Each plan is scored with the
  opponent's next attack against the blockers it leaves, using the same
  attack rules as combat (now one function, `attack_outcome`). Held
  removal takes out the attacker it would kill. Losing life costs more the
  lower it leaves us, and a lethal attack costs 60.
- **Result on Phill's Kefka list (3,000 games per matchup, same seeds):**

  | | We win | They win | Countered their commander | Our commander by T7 |
  |---|---:|---:|---:|---:|
  | greedy, one layer (2.6.0) | 54.6% | 24.6% | 37.3% | 61.7% |
  | greedy, stack | 55.6% | 24.5% | 34.0% | 63.5% |
  | plan w=1, stack | 55.5% | 22.9% | 42.8% | 60.6% |
  | plan w=0.5, stack | 55.9% | 23.9% | 36.2% | 63.0% |

  - The stack (with the tagger fixes) gains about 0.9 points overall. Our commander resolves more
    often, because we counter their counter.
  - We counter their commander less, because their pilots now fight back.
  - The damage term alone, still with one layer, moved plan w=1 from 54.7%
    to 55.0% wins and from 23.1% to 22.6% losses.
  - About 1.6 spells per game get fought over.
- **Checks:**
  - One-layer greedy matches 2.6.0 exactly on all 10 matchups, once the
    tagger fixes and the sweeper fix are undone.
  - The count of stack fights in the summary matched a count from the
    trace logs (2,468 in 1,500 games).
  - Combat after the refactor matches 2.6.0 exactly.

## 2.6.0 - 2026-12-21

A turn planner for `deck-sim`: `--policy plan`. Each main phase weighs
casting a spell now against keeping an answer up for the opponent's next
turn.

- **How it decides.** It plays the greedy line unless a plan that casts
  fewer spells (up to 3 of the top 6 by priority) keeps something up that's
  worth more. A plan other than the greedy line can't score its spells above
  the greedy line's, so it wins only by holding. At `--hold-weight 0` the
  planner plays greedy move for move, and a test pins that.
- **What a held card is worth** comes from what a player can see:
  - their commander, if they can afford it next turn (counted at 90%), plus
    the value of our best creature when that commander is Deadpool;
  - the cards we haven't seen, weighted by their hand size, counting only
    spells the held card can legally hit (`counter_legal()` for counters,
    the removal rules for removal) and that the response window would
    bother answering;
  - a target already on their board, for held removal.
- **Mana for the end step.** Mana a hold leaves unused is valued at the
  best flash creature or instant draw it pays for, because `flash_window`
  casts one.
- **Reserves.** {3} for Deadpool's sacrifice (counted as 3 turns of its
  drain) and {R} for Phoenix's bestow, when the sim would make that play.
- **`--hold-weight`** scales every reason to leave mana up. A comma list
  sweeps it (`0.5,1,1.5,2`). `--policy all` runs greedy, hold and plan.
- **`--opponents-plan`** gives the opponents the planner too.
- **New metrics, every policy:** mana left up per turn, turns ending with an
  answer up and how many got used, flash plays at their end step.
- **Not built:** casting Kefka only when it resolves. The engine has no
  counter wars, so keeping a counter up doesn't protect our own spell.
- **Result on Phill's Kefka list (3,000 games per matchup, same seeds):**

  | Policy | We win | They win | Countered their commander |
  |---|---:|---:|---:|
  | greedy | 54.6% | 24.6% | 37.3% |
  | hold | 52.0% | 26.0% | 43.2% |
  | plan, weight 0.5 | 55.1% | 24.0% | 40.0% |
  | plan, weight 1 | 54.7% | 23.1% | 47.7% |
  | plan, weight 1.5 | 52.6% | 23.4% | 51.9% |
  | plan, weight 2 | 51.0% | 24.1% | 52.8% |

  The planner doesn't beat greedy on wins, so greedy stays the default.
  At weight 1 it ties greedy, loses 1.5 points less often, and counters
  the commander 10 points more. Greedy at 3,000 games reproduced 2.5.0's
  numbers exactly, field by field, and the commander-counter rate matched
  a count from the trace logs (146 of 400).
- Turn time is about 1.4 times greedy's.

## 2.5.0 - 2026-12-20

Deadpool threat assessment, the same for both players. These are Phill's
rules: don't chase Deadpool unless it stole something powerful; get rid of
your own swapped creature instead.

- **Removal goes at Deadpool only when the stolen text is powerful.**
  - Powerful means an engine or evasion that keeps paying the thief: Kefka's
    triggers, Sheoldred's drain, goyf size, Frog's card draw, unblockable,
    connive, monarch, Overlord's recursion, the Geist angel, double strike,
    shadow.
  - Otherwise Deadpool is ranked like any other creature.
  - Nobody spends removal on a creature wearing Deadpool's text. It's
    draining its own controller.
- **The victim gets rid of its own creature.**
  - A sweeper counts killing your own swapped creature as a gain.
  - The swapped creature attacks freely, so it trades.
  - It's sacrificed for {3} at the opponent's end step, unless a sweeper is in
    hand or it's still a big body worth swinging with (4+ power, life above
    10; e.g. Murktide keeps its counters). Below 10 life it's sacrificed
    regardless.
- **Goyf size goes with the text.** The rule giving a goyf its power and
  toughness is in its text box, so Deadpool takes it and grows each turn.
  The goyf is left a 0/1.
- **Killing Deadpool doesn't return the victim's text.** The exchange is a
  text-changing effect (CR 701.12h, 612.5); Deadpool leaving makes it a new
  object (400.7). The sim already worked this way.
- **Result on Phill's Kefka list (3,000 games per matchup):** the field
  barely moved (54.5% to 54.4%), and the Deadpool matchup went 28.4% to
  27.7%.
  - Their Deadpool steals something in 75% of games, around turn 5.
  - With a steal, Kefka wins 21%. Without one, 51%.
  - Stopping Deadpool from landing is worth far more than any response
    after.

## 2.4.1 - 2026-12-20

- **`deck-sim --respect-deadpool`** (off by default). Against a Deadpool
  commander still in the command zone, you hold creatures of 3+ mana and play
  control. Cheap creatures still come down, impending Overlords count as
  enchantments, and a creature is cast anyway if a counter for Deadpool stays
  up.
- **Off by default because it lost.** On Phill's Kefka list (3,000 games),
  wins against Deadpool fell from 28.4% to 11.9%:

  | Hold back creatures costing… | Win % vs Deadpool |
  |---|---|
  | 4+ mana | 14.7% |
  | 5+ mana | 17.2% |
  | Only hold up counters | 25.5% |

  Their 30-odd other creatures win while you wait.

## 2.4.0 - 2026-12-20

`deck-sim` plays Deadpool's text swap, Detective's Phoenix and Norman Osborn.

- **Deadpool, Trading Card swaps text boxes, for both players.**
  - As it enters, Deadpool takes the opponent's best creature's abilities
    and keywords and keeps its own 5/3 body. Enter triggers fire. That
    creature gets Deadpool's text and costs its controller 3 life each
    upkeep.
  - It's never cast into an empty board.
  - The holder of the swapped text pays {3} and sacrifices it at the
    opponent's end step when the life matters more, and the other player
    draws.
  - The printed card goes back to the graveyard or hand when it leaves.
  - Upkeep loss is now counted per creature.
  - Before this, nobody's Deadpool swapped, so every Deadpool just drained its
    own controller. On a Kefka list the Deadpool matchup moved from 49% to
    28% wins, and Geist, Phelia and Cloud gained 4 to 5 points each.
- **Detective's Phoenix** bestows from hand or graveyard for {R} plus collect
  evidence 6, onto your best creature: +2/+2, flying and haste. It becomes a
  creature when its host dies. While you have a creature, the sim bestows it
  rather than casting it as a 2/2.
- **Norman Osborn** connives on combat damage and transforms into Green
  Goblin (flying, menace) with spare mana. With Green Goblin out, a nonland
  card discarded on your turn (Kefka, connive) is cast from the graveyard for
  {2} less.
- **Tarfire** needed nothing new: its Kindred and Instant types already count
  as two for Kefka.

## 2.3.0 - 2026-12-20

Transcripts work again, and `deck-sim` plays Doctor Doom, Unrivaled.

- **`fetch-transcripts` (new command).** The plugin used to pull transcripts
  with yt-dlp's subtitle download, as commands written into the skills. From
  2026-12-18 YouTube answered every one with HTTP 429.
  - It now uses youtube-transcript-api first and falls back to yt-dlp.
  - It takes videos, IDs, playlists and channels, with `--match` and
    `--limit`. Playlists and channels are listed through yt-dlp.
  - It writes `transcripts/<id>.txt` and an `index.json` record.
  - It skips what's already on file. `--timestamps` adds per-caption start
    times for vod-review.
  - **Field result:** it fetched the 14 videos that had failed. YouTube then
    blocked the sandbox address too, and the same command worked from Windows.
    The skills now say to run it on the user's machine when it reports
    `IpBlocked` or 429.
  - Install with `pip install youtube-transcript-api yt-dlp`, the new
    `transcripts` extra.
- **Doctor Doom, Unrivaled** taps to draw at the end of the opponent's turn
  when it didn't attack on its controller's last turn.

## 2.2.3 - 2026-12-18

- **The Theorist, Jace Beleren** draws each turn and makes a 1/1 Illusion
  with its +1. Its −2 bounce isn't modelled. The 13 opposing lists that run
  it moved their matchups by 0.4 points at most.

## 2.2.2 - 2026-12-18

`deck-sim` plays impending and Overlord of the Balemurk.

- **Impending is read from oracle text.** When the full cost isn't
  affordable, the card is cast for its impending cost. It enters as a
  non-creature with N time counters, loses one at each of its controller's
  end steps, and becomes the creature when the last one comes off. Creature
  removal, sweepers and combat ignore it until then.
- **Overlord of the Balemurk** mills four when it enters or attacks, then
  returns the best non-Avatar creature card from the graveyard to hand.
- The opposing Overlords in the Duel Commander pools (Mistmoors, Boilerbilges)
  now impend too. That moved two matchups by 0.1 points.

## 2.2.1 - 2026-12-18

`deck-sim` now plays five cards it used to treat as blanks or plain bodies.
Each has a test.

- **Faerie Mastermind** draws when an opponent draws their second card in a
  turn. Draws are counted per turn for both players.
- **Malcolm, Alluring Scoundrel** loots when it deals combat damage.
- **Dark Matter Manipulator** mills 3 when it enters, and gets +2/+0 for
  every 7 cards in the graveyard.
- **Vivi's Persistence** is cast at instant speed and makes a 0/1 Wizard that
  pings for 1 whenever you cast a noncreature spell. It returns to hand for
  {2} when your commander enters or attacks.
- **Flashback** (the card) recasts a counterspell or instant removal spell
  from the graveyard in the response window. Main-phase flashback of discard
  or card draw isn't modelled, and neither is Snapcaster's flashback, so both
  are undervalued.

## 2.2.0 - 2026-12-18

A fifth skill, `deck-sim`, and the command behind it. It plays your own list,
either against the format's top decks or alone, and compares versions of the
list. It's built for comparison and doesn't predict results.

- **`deck-sim` (new command and skill).**
  - It reads a Moxfield, MTGO or Arena export and checks legality against
    MTGJSON. An illegal deck exits 2 and nothing is simulated.
  - Opponents are built from `mtgo_*latest.json` and `mtgtop8_*_events.json`
    since the era start. They're grouped by commander, or by archetype using
    the classifier's labels first. Every list left out is counted, with the
    reason.
  - It plays seeded games through turn 10. That covers land drops, a response
    window that respects each counter's restrictions, instant removal,
    sweepers and simple combat.
  - Policies: `greedy` taps out every turn, and `hold` keeps counter mana up
    once a threat is down.
  - `--swap` variants go into the same library slot, so each variant sees the
    same shuffles.
- **Any two-player constructed format.** The rules profiles cover Standard,
  Pioneer, Modern, Legacy, Vintage, Pauper, Premodern and Duel Commander.
  Commander and cEDH are four-player, so they run goldfish only.
- **Card data from MTGJSON AtomicCards**, cached in the format's data folder
  and refreshed weekly. Scryfall's API refuses unattended fetches from some
  hosts.
- **Validated before release.** The method was run on a Duel Commander list
  first.
  - The generic land reader matched a hand-built manabase table on every land.
  - Commander-on-curve rates came within 1 point of an independent
    hypergeometric count for Uro and Aragorn.
  - Two runs under different hash seeds were identical. That needed every
    loop over a set sorted.
  - `tests/test_deck_sim.py` pins these checks.
- **Lint.** 2.1.0 shipped with ruff failures in `fetch_mtgo_json.py`,
  `fetch_mtgtop8_events.py` and `tests/test_duel_commander.py`. They're fixed,
  or carry a per-file ignore with the reason. `ruff check .` is clean again.

## 2.1.0 - 2026-11-16

Duel Commander is a tracked format. The first pull, 2026-08-15 to
2026-11-15, holds 833 decklists: 200 paper decks from 9 mtgtop8 events, 393
MTGO 5-0 league lists from 89 leagues, and 40 lists from 2 MTGO Challenge 16s.

- **`fetch-mtgtop8-events` (new).** Pulls every event in an mtgtop8
  metagame window, with rank, player, commander(s) and the full list for
  each deck. It is the paper source for Duel Commander, because that scene
  lives on mtgtop8, not melee. It merges by event id, and it exits 1 when
  it parses no decks.
- **`fetch-mtgo-json` (new).** Gets MTGO decklists over plain HTTP.
  mtgo.com embeds each event as `window.MTGO.decklists.data` in the
  server-rendered page, and the month listings at `/decklists/YYYY/MM` are
  plain anchors.
  - It takes about 1s per event when mtgo.com is answering, against 5 to
    30s through Playwright.
  - It skips events already on file and writes after every event, so a
    killed run keeps what it got.
  - Challenges get their rank and W-L from `final_rank`, `standings` and
    `winloss`.
  - In a commander format the deck name is the command zone.
  - An empty or throttled page counts as "no data", never as an event with
    zero decks.
- **`build-mtgtop8-baseline` reads commander formats.**
  - The commander meta list isn't in the format page. It loads from
    `/cEDH_decks` over XHR, and gives each share in per-mille, so the
    60-card parser found nothing there and exited.
  - It now reads `/cEDH_decks`, and its decklist parser keeps the command
    zone (exported under "Sideboard").
  - `FORMAT_META` sets a per-format metagame window (Duel Commander: 130,
    "Last Major Events (3 Months)"), and `--meta` overrides it for one run.
- **`fetch-mtgo` works outside Standard and past the current month.**
  - The anchor selector was hardcoded to `/decklist/standard`, and the bare
    listing only shows the current month. A 3-month back-fill stopped at
    the 1st and still exited 0.
  - It now uses the format's slug and walks every month since `--since`.
  - New `--until` flag. The 20-event cap and the 45-day prune come from
    `mtgo_max_events` and `mtgo_days_window` in the config.
  - Non-Standard file tags no longer contain a space.
- **`build-card-pool` asks Scryfall for `legal:duel`.** That legality key
  also applies the Duel Commander committee's ban list, which
  `config/bans.json` doesn't carry.
- **The Duel Commander ban list is in `config/bans.json`.** The DC
  committee owns it, not Wizards, and publishes it at
  duelcommander.org/banlist.
  - The 2026-07-27 entry carries the whole published list: 80 cards banned
    in deck plus 7 banned for content, 27 banned as commander, and 1 banned
    as companion. A banned-as-commander card is legal in the 99, so it sits
    in its own key and never in `banned`, which every validator reads as
    banned outright. A test pins that.
  - The 2026-05-25 entry records the experimental unbans of Emry, Najeela
    and Winota.
- **`check-dc-banlist` (new)** compares the live page to that entry and
  exits 2 when the committee has moved past it. It never edits `bans.json`.
  With `--audit` it checks every scraped deck: the first pull's 633 decks
  were clean.
- **`setup_workspace.py` writes scrape scripts that work for Duel
  Commander.**
  - The scripts used to pass `--format Duel Commander` unquoted, so the
    fetchers saw `--format Duel`.
  - The format is now always quoted.
  - Each format can name its own steps (`FORMAT_STEPS`) and starting config
    (`FORMAT_CONFIG`). Duel Commander's script runs the ban check, card
    pool, mtgtop8 events, baseline, `fetch-mtgo-json` and melee, with a
    13-week window.
- **The new fetchers write run notes like `fetch-mtgo` does**:
  `mtgo_<tag>deck_log.md` and `mtgtop8_<fmt>_event_log.md` in the insights
  folder, through `ingest/run_notes.py`.
- `fetch-mtgo-json` and `fetch-mtgtop8-events` resolve their folders through
  `core.paths`, like every other command. A draft of 2.1.0 fell back to the
  module's own folder.

**Known gap:** `fetch-melee` hasn't been run for Duel Commander. It runs a
visible browser and couldn't run in the sandbox.

## 2.0.1 - 2026-10-28

The 2026-10-26 scheduled run exited 0 at every step and said "finished
cleanly". It had discovered only the last eight days of melee events, missed
Magic Spotlight: Fracture (440878, 775 players) and Arena Championship 13
(472270, 176 players), and quarantined all six Hartford RCQs (about 370
players) as melee demo events. Four bugs, one per stage, and none of them
raised anything.

- **Discovery read none of melee's list rows.** melee's search endpoint went
  camelCase (`id`, `name`, `startDate`, `formatString`, `enrolledPlayerCount`).
  Only the PascalCase keys were read, so every row had no date, the
  fail-closed date gate skipped all of them ("Skipped 2425 event(s) ... no
  usable date"), and discovery fell back to scraping 20 DOM links. Every field
  now reads both spellings, through one `_first(row, KEYS)` helper.
- **Paging walked page 1, 48 times.** The search endpoint nests its paging
  window as `variables%5Bstart%5D`. The rewrite only knew flat `start=`, so it
  appended a key the server ignores and got the same 25 rows back until the
  page cap: 1,200 rows, 25 events. `mtg_data.ingest.paging.set_paging`
  rewrites either shape. A paginator now stops, and says so, when pages come
  back identical to the first. The list's sort is also unstable across events
  that share a start time, so one walk saw 653 of 1192 rows and missed two
  in-window events; the list is now walked again (up to four passes) while a
  pass still finds rows the last one missed.
- **Event names were description headings.** The scraper took the first `h1`
  on the page as the name, and SCG opens every CON event description with
  "How it works". The name now comes from `og:title`, then the page title,
  and description headings are never taken as a name (`pick_event_name`).
- **The validator quarantined real events by that heading.** "How it works"
  was on the demo-event list. It is off it. A heading in the name column now
  flags the event for a rescrape and the event is judged on its cards.
- **Every round's standings were one round, replayed.** The standings round
  lives in the POST body (`roundId=`), and the one captured body, usually the
  last tab clicked, was sent for every round. AC13 wrote the same 176 rows 11
  times; the Spotlight, whose Finals standings are empty, wrote none. The
  roundId is now rewritten per round (`with_round_id`). Round ids are also read
  from each tab click's request, so a round whose standings come back empty
  (the Spotlight's Finals, an LA ReCQ's Round 5) is still scraped, and a round
  with no id at all is named in the log.
- Registration-only events (SCG CON side events, paired in the companion app)
  now say so instead of "No tabs found".
- **`scripts/run_scheduled.ps1`**, the unattended runner for Task Scheduler.
  `scrape.bat` ends in `pause` and runs two steps; this runs the whole chain
  (fetch-mtgo, classify-decks, fetch-melee, build-baseline, update-archetypes,
  build-refs-from-melee), logs every step, and exits 2 when a fetcher exited 0
  having fetched nothing.

Tests: 432 passing to 450. `tests/test_melee_ingest.py` pins each of the above.

## 2.0.0 - 2026-10-21

The layout changes, so every command does too. The restructure on its own
changed no numbers: 22 offline command runs, before and after it, on the same
copy of real data, exited the same way, wrote the same files and printed the
same output apart from the command hints. The fixes below then change what
they say they change.

### One package, one entry point

The 33 scripts at the repo root are now `src/mtg_data/`, in one subpackage per
pipeline stage: `ingest`, `quality`, `classify`, `analyze`, `review`, and
`core` for paths, eras and the counting rules. Every step runs through one
command:

```
python mtg.py --help                 # from a checkout, no install
python mtg.py card-signal --lens rogue
mtg card-signal --lens rogue         # after pip install -e .
```

A command is its module's name with hyphens. Two modules were renamed to drop a
redundant prefix:

| Before | Now |
|---|---|
| `python mtg_fetch.py` | `python mtg.py fetch-melee` |
| `python mtg_era.py` | `python mtg.py era` |
| `python card_signal.py ...` | `python mtg.py card-signal ...` (and so on for every script) |
| `python setup.py` | `python scripts/setup_workspace.py` |
| `python package.py` | `python scripts/build_plugin.py` |

`setup.py` had to move regardless: at the root of a project with a
`pyproject.toml`, it's the file setuptools executes on `pip install`.

**Workspaces made by an older setup need their scrape scripts regenerated.**
Re-run `python scripts/setup_workspace.py`; it keeps your config and rewrites
`scrape.bat` / `scrape.sh` to call `mtg.py`. **Scheduled tasks that call the old
script paths stop working** and need the same change.

### Config has its own folder

`bans.json`, `set_releases.json`, `archetype_names.json`,
`archetype_vocabulary.json`, `play_patterns.json` and `mtg_config.json` move to
`config/`. They are reviewed like code, because every number depends on them.
Scraped data still lands in the checkout root in the flat workflow, so an
existing setup finds its data where it left it.

### Fixed: the quality gates

- `validate-events` printed "All events passed" and exited 0 when some event
  files couldn't be read; a variable recording that was set and never used.
  With a quarantine in the same run it exited 2, which `fetch-melee` treats as
  normal. Unreadable now exits 1 either way, so `fetch-melee` stops.
- With no card pool cached, validation said it had fallen back to the ban test
  and then never ran it: every deck went to `unknown`. Twenty decks running a
  banned card came back unverified and the run passed. The ban test runs now.
- `build-refs-from-melee` and `build-mtgtop8-baseline` wrapped their era-guard
  imports in `except Exception` and, if anything failed, built references with
  no format or ban filter and said nothing. Plain imports now, and a failure in
  the guard itself prints a warning.

### Fixed: mirror matches are a neutral entry

When both seats played the same deck, the deck took a win and a loss from one
match, which pulled its rate toward 50%. The most-played decks play the most
mirrors, so the decks people most wanted a number for got the flattest one.
A mirror now counts toward a deck's games and meta share and toward neither its
win rate nor its match-win %. `classify_row` returns a new `"mirror"` outcome,
the win-rate tracker gains an M column (mirror matches, once per seat), and the
archetype notes say how many mirrors sit in the games count. On the author's
pool, 74 mirror matches had held Izzet Prowess at 60.2%; it reads 62.7%. Its
games and meta share don't move.

### Fixed: reproducibility

- Four commands ordered ties by set iteration, so the same data printed a
  different ranking on each run: `cluster-shells`, `winrate-analysis`,
  `update-archetypes` and `card-signal`. Ties break on the name now.
  `scripts/check_determinism.py` runs 22 offline commands twice under
  different hash seeds and compares exit codes, output and written files.

### Fixed: a new user's first hour

Walked end to end from a clean clone: setup with scripted answers, the
generated scrape script, then each skill's first commands from inside the
workspace.

- Ten modules, `winrate-analysis` and `matchup-matrix` among them, skipped the
  workspace manifest and looked for data in the checkout. Run by hand from a
  workspace, `winrate-analysis` found nothing while `card-signal` found the
  data. Every module resolves its folders through `core/paths` now.
- Setup copied `set_releases.json` into each format's folder, and the copy
  replaced the shipped list. A workspace set up in August never heard about a
  September set, so its era never moved. Setup stops copying, and the era reads
  the shipped list plus anything a data folder adds.
- Setup never built the card pool, so a first scrape was validated on bans
  alone. It builds it now, before the mtgtop8 seed.
- A browser that wouldn't start ended in forty lines of Playwright internals.
  It now says what to install.
- Arena logs from `untapped-log` were written beside the code, which for an
  installed plugin is a folder every update replaces. They go with the scraped
  data.
- Each skill now says which `mtg.py` to run and from where.
- Every command writes UTF-8 to the console, so a Windows pipe can't crash on a
  card name, and refuses to run without `config/` instead of falling back to a
  rolling window.

### Fixed: smaller things

- Import shims that fell back to a pasted copy of another module's code
  ("MUST stay byte-for-byte equivalent") are gone.
- `winrate-analysis`, `matchup-matrix` and `update-archetypes` ran in full when
  asked for `--help`. They take `--help` now, and exit 1 with no data instead
  of 0.
- The test that reads `archetype_refs.json` failed on a fresh clone, where the
  file doesn't exist. Tests that read the author's scraped data carry a
  `local_data` marker and skip without it.
- `requirements.txt` was matched by the `*.txt` rule in `.gitignore`, so the
  file the README told you to install from was never in the repo.
  `pyproject.toml` now carries the dependencies.
- A hint told users to run `fetch_mtgo.py --debug-cards`; that flag belongs to
  `classify-decks`.

### Added

- **A 95% range on win rates.** The win-rate tracker, the archetype notes and
  the meta snapshot's tier list print a Wilson score interval beside each win
  rate. Ten decided games at 60% runs from 31% to 83%, which is the honest
  answer for most matchup cells in one format era.
- `pyproject.toml`, a ruff rule set the tree passes, and GitHub Actions running
  lint and the suite on Ubuntu (Python 3.10, 3.13) and Windows (3.13).
- `tests/test_cli.py` and `tests/test_quality_gates.py`: every command imports,
  every module with a `main()` is reachable from the CLI, the pipeline's own
  subprocesses resolve without an install, one version number everywhere, a
  workspace is found from inside it, and every gate above has a test.
- `scripts/build_plugin.py` builds the bundle from an allow-list, and ships
  `docs/`. The deny-list it replaced leaked every new kind of local file until
  somebody named it.
- `docs/`: [architecture](docs/architecture.md), [data quality](docs/data-quality.md)
  with each rule traced to its code and tests, [the classifier](docs/classifier.md)
  and what its accuracy figure can and can't show,
  [scope and limitations](docs/limitations.md), and the
  [user guide](docs/user-guide.md) that used to be the README. The README now
  covers `vod-review` and a new user's first steps.

## 1.21.0 - 2026-10-17

Batch reviews, and three things a 26-match review on 2026-10-17 needed that the
ledger had no way to say.

### `untapped_log.py`: batch vod-review without a browser

Both untapped endpoints answered without a sign-in, from a guest browser and from
plain HTTP. `untapped_log.py matches` lists a player's games in a set, `fetch`
pulls the upload logs with a 429 backoff and skips what it already has, and
`parse` writes a turn-by-turn play-by-play plus a per-game JSON: every hand
offered, the kept hand with a suggested composition and outcome, seconds per
turn, and the boarding diff. Logs go to `untapped_logs/`, which is gitignored and
excluded from the bundle: they are the user's games and carry opponents' names.
`vod-review/SKILL.md` gains a "Reviewing a batch" section: enumerate and agree the
scope, read everything, pick at most twelve questions across the batch, interview
after the read, grade after the interview.

### Life total

New kind `life-total` with one pattern, `spends-life-as-a-resource`, and an
optional `life: {spent, cost_the_game}` on any finding. Casting Stock Up into a
big attack is a mana decision and a life decision at once, so the life part rides
on the finding instead of becoming a second one. The profile gets a Life total
section that says how often the life spent was the margin.

### Hand composition

`hand.composition` splits the kept hand into lands, threats, interaction, card
advantage and other. `shape` is now derived from it (`derive_shape`), with new
shapes `balanced` and `card-advantage-heavy`; `lands-and-spells` stays for old
rows. The profile prints the mean composition for blind keeps, post-board keeps,
and hands kept in wins and losses.

### Boarding to 61

`sideboard.size_change` records a deck that grew between games. Two real boards
went to 61 on 2026-10-17 and were set aside as miscounted. The same re-diff off
the untapped log closed the oldest open problem: the 2026-09-01 Izzet
Spellementals rows had the wrong out-list (Pyrrhic Strike for Get Lost and two
Three Steps Ahead). The ledger now validates with no problems.

### Era

Reality Fracture added to `set_releases.json` (Arena release 2026-09-29). The
card pool predated it, so `validate_events.py` had quarantined a real Reality
Fracture RCQ as off-format; the pool is refreshed. The Hobbit era test is pinned
to the sets on file at the time, and a new test pins Reality Fracture as current.
The mtg-tournament-analysis SKILL.md no longer states the era as a fact.

### Meta names

`vod-review` names both decks with the meta's names, the user's own included: the
canonical list, then MTGGoldfish's vocabulary, then untapped's archetype names,
and `Unnamed (<shell>)` plus a `deck-check` handoff only when none fits.

## 1.20.0 - 2026-09-08

Four fixes from a pre-ship review. The pool stopped shrinking, the matchup layer
learned the classifier's vocabulary, the card layer learned the sideboard, and
the play ledger learned which format it was in.

### Two pre-flight catches on the way to the commit

**The manifest never left 1.16.1.** 1.17.0, 1.18.0, 1.18.1, 1.19.0 and 1.20.0
were all written up in this file while `.claude-plugin/plugin.json` still said
`1.16.1`. An install would report 1.16.1 and `/plugin update` would see nothing
new. `test_changelog_documents_the_shipped_version` asked only whether a section
for the manifest's version exists, and 1.16.1's section does, so it passed
through all four releases. It now asserts the manifest matches the **newest**
section.

**`archetype_vocabulary.json` did not ship.** `deck-check/SKILL.md` names it as
lookup 1 for archetype suggestions, and `fetch_vocabulary.py` — the script that
refreshes it — was in the bundle without it. Everything `.json` is excluded by
default, and this one was never added to `KEEP_JSON`. Worst shape for a missing
file: the skill still runs, falls through to lookup 2 on every deck, and says
nothing. Now in `KEEP_JSON`, in `REQUIRED` so the build fails without it, and in
the must-ship test list.

### The combined CSVs only ever shrank

Three scripts wrote `melee_<fmt>_all_*.csv`, each with a different definition of
the pool: `melee_scraper` rebuilt it from the per-event glob with no verdict
filter, `winrate_analysis` rebuilt it again with no dedupe either, and
`validate_events.rewrite_combined` read the file, filtered it, and wrote it back
over itself.

That last one was the damaging half. Every run filtered an already-filtered
file, so rows could leave and never come back. **The standings file went 553
rows in August to 312 to 241 while 27 per-event files sat on disk**, and
`build_baseline.py` reads only that file, so the meta share table and the 1.19.0
honest-delta machinery were computed on 20 of 27 events. The `.raw.csv` safety
net sat behind `if not os.path.isfile(raw)` and had been frozen for 11 days.

New `combine_events.py` is the only writer. The combined CSVs are derived:
rebuilt from the per-event files every time, verdicts and the seat filter
applied at rebuild time, never edited in place. On the live pool the rebuild
recovers **1,519 pairing rows against the 501 on disk, and 502 standings against
241**.

It fails closed. When a per-event file can't be read it refuses to write and
leaves the existing pool alone, because a loud warning above a shorter file
still leaves the shorter file. That is the OneDrive case: 8 cloud-only
placeholders in the live folder would otherwise have trimmed 5 real events out
of the pool. `--allow-partial` accepts the smaller pool on purpose.

`melee_<fmt>_all_coverage.json` lands beside the CSVs saying which events made
it in, which were quarantined, which carry no verdict, and which files could not
be read. A CSV can't carry a note about what's missing from it.

An unchanged rebuild does not touch the file, so `build_baseline`'s "the
standings file has been rescraped since the last validation" guard still means
something.

### The matchup layer now speaks the classifier's vocabulary

1.19.0 moved meta share onto `deck_labels.py` and left the matchup layer reading
deck names off the CSV row, so `matchup_matrix`, `winrate_analysis` and
`update_archetypes` got aliases but never a classifier verdict. The CHANGELOG
has carried "moving them onto deck_labels is open" since.

`deck_labels.resolve_pairing_decks` closes it. On the full rebuilt pool:

    distinct deck labels        122  ->  104
    seats relabelled                     387
    populated matchup cells     604  ->  493
    cells at the 10-match floor   8  ->   14

The gain is merging. Fewer, denser cells is the point: a deck filed under three
house styles is three thin cells that each miss the floor and one real one that
clears it.

**A correction to the review that prompted this.** It claimed the 83% of pairing
rows with a blank deck name carried a `deck_url` the cache could resolve. They
don't. Of the 783 unnamed seats, **8 have a URL**; the other 775 have neither a
name nor a link, so nothing in `deck_labels` can reach them. That is a
`melee_scraper.py` gap and it is still open.

All three consumers also read the pool through `combine_events.load_pool` now,
which applies the seat filter they used to glob straight past. A Standard player
paired against a Modern player inside a team event was counting as a Standard
match.

### `card_signal.py` reads the sideboard

Every lens read `mainboard` and nothing else, so a card that lived in the 15 was
invisible to the whole card layer. Sideboards were captured on all 835 MTGO
decks in the pool the entire time.

Phill's 2026-09-07 ruling stands: the sideboard is registered and reported and
never gated on. Classification still scores mainboards only. This is the
reporting half, which was measured, agreed, and then never built.

New `adoption` lens: share of maindecks, sideboards or 75s carrying a card, by
ISO week, with the card's colour and type beside it. `trend` splits the window
in half, which flattens the shape this is looking for, because a field answers a
deck from its sideboard first and its maindeck weeks later.

On the live pool, 4 weeks, n = 286/260/132/149:

    spell snare          8.4% -> 18.1% of sideboards
    torpor orb          11.2% -> 22.8%, peaking at 37.1% in week 3
    negate              22.7% ->  8.1%
    soul-guide lantern  29.4% -> 14.8%

`--archetype` switches to average copies in that deck's 75. Dimir Midrange went
1.5 to 2.3 Flashfreeze over the same 4 weeks, which is 30 pilots independently
deciding the same thing about red and green.

Weeks under 12 decks are dropped and named. Dateless decks are dropped and
counted, which is why the melee cache is still not read here: its entries carry
no event date and no finish, so they can join neither a weekly bucket nor
anything that ranks by placing. Open problem 1 is the fix and this lens gets 393
more decks the day it lands.

### `card_pool_<fmt>.json` carries colour, mana value and type

The pool held 5,365 names and nothing else, so the tool could count a card and
say nothing about what kind of card it was. "More two-drops", "board wipes are
showing up" and "Flashfreeze is up because red and green overperformed" are
mana-value, type and colour questions, and none of them could be asked.

`build_card_pool.py` now keeps `cmc`, `colors`, `color_identity` and `type_line`
from the same Scryfall crawl it already ran. `cards` stays a flat list of names
because `validate_events.py` reads it that way, per Phill's 2026-09-07
constraint. A pool cached before today has no attributes and the lens says so
rather than printing blanks.

Scryfall pages now retry with backoff on a 429 or a 5xx. The refresh hit one
mid-crawl; without the retry the crawl dies partway and a scheduled run stops
refreshing the pool silently.

### The play ledger has a `format`

`play_log.jsonl` had no format field and `play_profile.resolve_dir` sorts the
insights notes by format, so **29 Historic games (Golgari Yawgmoth) and 12
Standard games (UW Control) were rolling up into one Standard profile**. The
`era` field recorded the difference and nothing partitioned on it, so "Golgari
Yawgmoth vs Goblin Charbelcher, 4 games" sat in the folder a Standard question
reads.

The rule now: a deck, a matchup record and a kept hand belong to one format; a
habit does not. Decks and matchups count this format's games, habits count every
game in the ledger, and the run says which sample each came from.

`migrate_play_log_format.py` stamps the field from the era slug, with a
`--dry-run` and a `.pre-format.jsonl` backup. It leaves an unparseable line byte
for byte rather than rewriting a line it could not read.

A deck note this run didn't write is now named rather than left to look current.

### Known limits

- 775 pairing seats have no deck name and no deck URL. Only a scraper change
  reaches them.
- The melee cache still has no event date, so `card_signal` is MTGO-only.
- A weekend deck recommendation still has no deck pool to choose from and no
  join from the play profile to the field. Held deliberately: the matchup data
  it would rank on is 14 cells.

## 1.19.0 - 2026-09-07

Meta share now speaks the classifier's vocabulary. It never did before.

### `build_baseline.py` was counting organizer free text

The classifier resolves a deck by its cards. `mtg_stats.ARCHETYPE_ALIASES` folds
house styles onto one name. `archetype_overrides.json` records Phill's rulings.
`build_baseline.py` used none of the three. It counted whatever a player typed
into melee at 9am, so one deck appeared under three names and the share table
disagreed with every other number in the project.

The 2026-09-07 snapshot carried **44 labels for 78 players, 27 of them
singletons**. Applying the alias table alone moved Izzet Spellementals from 6.4%
and fifth place to 10.3% and first. The tier order in the published note was
wrong, for a reason already solved thirty lines away in another file.

### New `deck_labels.py`: one name per result, with its provenance

    override    a human ruling in archetype_overrides.json. Always wins.
    classifier  a confident verdict from the cached decklist's cards.
    organizer   the list is cached but no reference is confident. Aliased text.
    dropped     no cached decklist. The row leaves the sample.

Dropping is Phill's call, 2026-09-07: *"If we have no decklist for a melee
result, that position should be discarded. Knowing someone went 2-6 or 7-1 means
nothing if we do not know what they played."* On the live pool that's 80 results
down to 59, and it takes 44 labels to 35 and singletons from 27 to 22. Bare
`Dimir`, `Azorius Tempo`, `Izzet Elementals` and `Mono-Green Landfall` stop
appearing as decks of their own.

`source` travels with every label and lands in the snapshot as `by_source`,
because an `organizer` row is a name somebody typed and a `classifier` row is a
name the cards support. 27 of the 59 kept rows are still organizer text, which
is a fair reading of how thin the current melee cache is.

Drops are counted and printed. A filter that doesn't say what it removed can't
be checked.

### A share delta now refuses when it would be dishonest

Snapshot 2026-08-31 covered 23 events and 369 players. 2026-09-03 covered 17 and
61. 2026-09-07 covered 20 and 78. Subtracting those measured which CSVs were in
the folder that morning.

Each snapshot now records `event_ids` and the players it actually counted.
`deck_labels.delta_is_honest` refuses a comparison when either snapshot is under
40 players, or when the two event pools share less than half their events, and
the weekly note prints the reason where the numbers would have gone.

`events_covered` also changed meaning: it's now events that contributed a
counted player, with `events_in_pool` alongside it. An event whose decklists are
all uncached shouldn't inflate the coverage a snapshot claims.

### Known limits

- `matchup_matrix.py` and `winrate_analysis.py` still read deck names off the
  CSV row through `mtg_stats.classify_row`. They get aliases, not classifier
  labels. Moving them onto `deck_labels` is open.
- The fix makes the sample honest, not bigger. 59 players across 11 events is
  not a tier list. A fresh melee scrape is still the thing that moves this.
- `archetype_refs.json`'s `_thresholds` block still describes the 45-of-60 slot
  model that 1.18.0 retired. Nothing reads it, and it still lies.

## 1.18.1 - 2026-09-07

Naming now comes from the format's published vocabulary, and a wrong call about
Izzet Prowess is corrected.

### Izzet Prowess was not banned out

1.18.0's notes and the 4CC archetype files said the Prowess matchup was moot
because the deck had been banned. **Stormchaser's Talent was banned; the deck was
not.** It rebuilt around Astrologian's Planisphere and sits at 1.0% of Standard
on 13 decks in MTGGoldfish's 30-day table. The local post-ban pool holds 20 decks
with its tells, none running a banned card, still appearing in September.

A ban deletes a card. Whether the deck dies or rebuilds is a question for the
data, not an inference from the announcement. Corrected in
`[C] Four-Color Control (Jeskai Base).md` and the consolidation note.

### `fetch_vocabulary.py` — archetype names from MTGGoldfish

MTGGoldfish publishes the whole vocabulary: archetype name, meta share, deck
count, and the three cards that define each one. That's a better naming
authority than the local melee cache, which inherits every typo and bare
colour-pair label a player typed at 9am, and can only ever suggest a name
somebody in your own scrape already used.

`cluster_shells.py` now names against it first and falls back to the cache. On
the live queue that took shells with a usable name suggestion from 12 of 27 to
24 of 27, and the names line up with what the rest of the format calls these
decks — Boros Dwarves, Jeskai Artifacts, Sultai Reanimator, Mardu Manufacturing.

**One defining card is not a match.** Deceit defines both Dimir Excruciator and
Golgari Midrange; Stock Up defines four control decks. Ranking a 1-of-3 hit by
meta share proposed "Azorius Control" for an Izzet deck that shared one card.
Two of three is now the bar for prefilling a name; single hits are still shown,
flagged weak, because they're a useful starting point even when wrong.

`archetype_vocabulary.json` ships seeded from the 2026-09-07 table so naming
works before the first fetch. Refresh it after any set release or ban — that
table is also the cheapest check on whether a deck actually died.

## 1.18.0 - 2026-09-07

Classification rewritten. The queue was growing because the pipeline could not
do two things it needed to do: score references of different sizes against each
other, and create a category that didn't already exist.

Measured before: **537 of 795 MTGO decks classified (68%)**, 263 queued, three
dated queue notes on disk totalling 770 KB and 1,848 entries, none of which
could ever be finished.

### Two bugs in the scoring

- **The threshold was in the wrong unit.** Confident meant "45 of 60 raw slots",
  but references are built from whatever decks are cached and ranged from 15 to
  63 total slots. A reference summing to 36 could never score 45, so every deck
  of that archetype queued forever however perfect the match. Eight of twenty-one
  references were in that state, including Mono Green Landfall — the most-played
  deck in the format.
- **Selection had no margin.** Izzet, Izzet Elementals and Izzet Spellementals
  shared 94% of their slots and scored within 1-3 of each other on the same
  decks, so the winner was dictionary order. `audit_refs.py` had been reporting
  this as an ERROR for weeks.

### New `classifier.py`, and it's the only scoring model now

`classify_decks.py` and `build_refs_from_melee.py` each carried their own copy of
`match_score` / `best_match` and had already drifted — one selected on raw slots,
the other on ratio, so the same deck could be Izzet Spellementals in one script
and Izzet Elementals in the other. Both now import `classifier`.

Three numbers instead of one: `coverage` (matched / reference size),
`containment` (matched / deck size), and a `margin` of coverage over the
runner-up. Coverage is comparable across references of different sizes, which is
the fix for the first bug; the margin is the fix for the second. Defaults 0.65 /
0.35 / 0.05, tuned on the 795-deck corpus: they agree with 446 of 481 existing
labels, and all 35 disagreements are refinements rather than errors.

Every verdict carries a **reason**, because a queue entry that doesn't say why
it's there can't be acted on. The reasons map to different fixes, and the queue
now leads with the split rather than the total.

### Card rules, so a distinction gets settled once

- **`requires`** — a deck playing none of these can't be this archetype. Both
  Four-Color Control references require Inevitable Defeat.
- **`excludes`** — a deck playing any of these can't be this archetype. Mono
  Green Landfall vs Selesnya Landfall share 61% of their slots and were 108 of
  the 109 margin ties in one run; that's one question, not 108 judgements.
- **`signature`** — cards in most of one archetype's decks and almost none of any
  rival's, derived rather than guessed. They settle a photo finish and nothing
  else: ranking on coverage-plus-bonus let a tell beat a reference that explained
  more of the deck, so signatures now apply only inside the margin band.

`refine_refs.py --signatures --gates` derives all three from the labelled decks.
Signature derivation is per-rival, not pooled: pooled, Jeskai Revelation reads as
4% "elsewhere" in a 745-deck corpus and passes as a signature of both Jeskai
Control and Four-Color Control, which is exactly backwards.

### The stage that was missing: `cluster_shells.py`

References were only ever built by grouping decks that already had a label, so a
deck whose archetype had no reference never classified, never fed a reference,
and returned every run. Nothing in the pipeline could create a category.

`cluster_shells.py` clusters the unmatched on their non-land, 2-or-more-copies
core, cross-references the melee cache for what organizers called the closest
lists, and writes a naming note. `--apply` reads the names back and builds the
references. Naming stays the user's call; the script supplies evidence.

On the first run it found 27 shells of 3+ decks covering 83% of the queue. Those
were never 200 brews — they were 20-odd decks nobody had named.

### One rolling queue

`[C] MTGO Review Queue.md`, not one dated note per run. Resolved decks drop out
by themselves, entries carry `first_seen` and `queued_because`, and the
longest-waiting sort first. The three dated notes it replaces are superseded and
can be deleted.

### Alias collapse now combines instead of picking

`audit_refs.py --apply-aliases` kept whichever side had more decklists behind it.
That threw away the better list: collapsing Orzhov, Orzhov Combo and Orzhov
Midrange kept the 4-deck 15-slot reference over the 3-deck 57-slot one, because
4 > 3. `refs_store.combine` folds them — every card weighted by the decks behind
it, best 60 slots, deck counts added. Orzhov Lifegain went 15 slots to 31.

### Where it landed

Sandbox run of the full loop on the same 795 decks: **631 classified (79%)**,
queue 263 → 164, margin ties 109 → 1, and 115 of the remaining 164 sit in 18
shells waiting for a name. That's 18 decisions instead of 164.

233 tests, up from 168.

## 1.17.0 - 2026-09-07

The references are a dataset now, not a scratch file. Three scripts wrote
`archetype_refs.json` and all three were wrong in a different direction, so the
set reset itself roughly every scrape.

### The two opposite bugs

- **`build_refs_from_melee.py` and `classify_decks.py` replaced the whole
  `archetypes` dict.** A run only builds references for archetypes it has
  `MIN_DECKS_FOR_REF` cached decks for, so everything below the bar vanished on
  every run. Caught on 2026-09-07 when a sandbox `--rebuild-only` dropped
  `Four-Color Control (Black Base)` (2 cached decks against a minimum of 3),
  printed "20 archetypes" instead of 21, and exited 0.
- **`build_mtgtop8_baseline.py` only added labels that were missing.** The
  opposite failure: a 3-deck mtgtop8 seed outranked a 40-deck local rebuild
  forever, because "already present" was the whole test.

### What replaced them

- **New `refs_store.py`. Every write to `archetype_refs.json` goes through it.**
  Merging is the default and nothing is dropped by accident. A test walks the
  package and fails on any script that opens the file for writing directly.
- **Entries carry provenance:** `decks`, `source`, `updated`, and an optional
  `pinned`. Files written by the old scripts self-heal on the first merge, with
  the deck count read out of the old `notes` string.
- **Merge policy per label:** absent from the incoming set means keep; `pinned`
  means keep; otherwise the entry with more decklists behind it wins. Retiring a
  label takes `drop=[...]`, and a full reset takes the new `--replace-refs`,
  which backs up to `archetype_refs.pre-replace.json` first.
- **The write reports what happened** — added, updated, kept, untouched — plus
  the total decklists behind the references. That total should climb scrape over
  scrape. If it falls, something replaced instead of merging.
- **`audit_refs.py` prints the same total,** plus which references are pinned and
  what wrote the file last.

### Two things that were resetting alongside it

- **`--rebuild-only` overwrote a same-day review note.** The mislabel report is a
  vault file with hand-typed `Decision:` lines, and a second run on the same day
  erased every ruling made since the first. It now writes
  `[C] Mislabeled Decks YYYY-MM-DD (run 2).md` instead, which
  `apply_corrections.py` still globs.
- **Mislabel detection ran against the current run's references only,** so a deck
  matching a reference built three scrapes ago stopped being flagged. It now runs
  against the merged set.

### References can require a card

- **`"requires": ["Card Name", ...]` gates a reference.** A deck playing none of
  those cards is ineligible whatever its slot overlap says. Slot overlap can't
  see a colour: three-colour Jeskai Control shares Jeskai Revelation, Tablet of
  Discovery, Consult the Star Charts, Stock Up and most of a manabase with
  four-colour Jeskai Tablet, so it scored 30-40 against the wrong reference and
  came back through the review queue on every run. Both Four-Color Control
  references now require Inevitable Defeat, which is the card that actually
  separates them, and the two standing false flags went away.

## 1.16.1 - 2026-09-04

Retracting a correction. 1.16.0 said 1.12.0's Spell Snare "appears nowhere in the
data". It appears in the data, and 1.12.0 was right.

### The Spell Snare is real and the record was fine

- **Boros Dragons, match `oB3ewWs8nWz2d24xDXS6Wp`.** Spell Snare goes out in
  game 2 and comes back in for game 3, where it countered Voice of Victory on
  turn 4. Both rows balance, the two games' lists differ, and the game 2 row
  carries a `cuts-the-narrow-answer-needed` finding whose note says exactly
  this. It is also in the game 3 kept hand. Four other files mention it,
  including that match's review note and the UW Control profile.
- **1.12.0's account was accurate in every particular.** The 1.16.0 entry
  claiming otherwise is withdrawn.

### Why the audit got it wrong, which is the part worth keeping

- **`Grep` respects `.gitignore`, and this repository's `.gitignore` hides all of
  the data.** `play_log*.jsonl`, the root `[C] *.md` notes, the archetype notes,
  every melee and MTGO CSV and JSON, `transcripts/` and `archive/` are invisible
  to a default ripgrep search. A repo-wide search for "Spell Snare" returned one
  hit, in `CHANGELOG.md`, and reported it as the only occurrence in the
  repository. There are 37 occurrences across 6 files.
- The rest of the 1.16.0 audit read the ledger with `json.loads` and stands. The
  one claim routed through a text search is the one that was wrong, and it was
  the one asserting an absence.
- **An absence found by a tool that filters its own input is not an absence.**
  This is guardrail 2 from `[C] Script Guardrails.md` arriving through the search
  tool rather than through a script: an unreadable file and an empty file looked
  the same, and the run reported clean. Searching this repo's data means reading
  the file, or passing the switch that turns the filter off.

## 1.16.0 - 2026-09-04

An ontology audit across the registry, the ledger, the code and the reference
note. Four conflicts, three of them things the spec asked for and nothing did.

### Every citation in the ledger was a dead pointer

- **The notes on disk carried an em dash and all 41 ledger rows wrote a
  hyphen.** 46 findings, 7 distinct citation strings, none of them resolving to
  a file. `--validate` reported no problems, because `review_note` was checked
  for being a non-empty string and nothing else, and
  `test_every_pattern_carries_a_pointer_at_the_review_note` asserted the
  pointer was truthy rather than that it landed anywhere.
- The reference note taught both spellings: the layer table used an em dash and
  the ledger example on the same page used a hyphen. Both now use the hyphen,
  the five notes on disk are renamed, and the schema section says which it is.
- **An unresolvable `review_note` is now a reported problem and the run exits
  2.** The row is kept: the finding still counts, it is the pointer that is
  broken. Cached per filename, because a 29-game cluster cites one note 29
  times.

### The sideboard balance rule was specified, contradicted by a test, and enforced nowhere

- **In and out are the same length by arithmetic, because a deck keeps its
  size.** The reference note asked for the check from 1.12.0.
  `test_sideboarding_is_recorded_per_matchup` asserted that 2 in against 1 out
  validated clean, which is the check being pinned shut.
- The live ledger has 9 in against 7 out on both post-board games of the
  2026-09-01 Izzet Spellementals match, and the two games' lists are
  byte-identical. Reported now, in both directions.
- **An unbalanced list costs the boarding data for that game and nothing else.**
  Rejecting the whole row was the first attempt and it was worse than the
  defect: on that row the findings are a post-board mulligan punt and a boarding
  call, and the mulligan punt is the case 1.15.0's blind/post-board split was
  written for. Losing it to a miscounted list is the wrong trade.

### Three of the ten kinds had no pattern at all

- `play-draw`, `combat-math` and `rules-error` were declared in `KINDS`, in the
  registry's own preamble and in the reference note, and carried zero patterns
  from 1.14.0. A reviewer who found a combat-math error had no legal
  `pattern_id`, and an invented one is rejected, so the finding was either
  dropped or filed under a pattern that did not describe it.
- Seeded one each: `attacks-into-unfavourable-blocks`,
  `chooses-the-wrong-side-of-the-die-roll` and
  `grades-a-line-on-a-remembered-rule`. **A test now fails on an empty kind**,
  which is the guard the registry needed rather than three more entries.
- `rules-error` was the sharp one: 1.12.0 made `rules-check` a required handoff
  for any finding that rests on when a condition is evaluated, and the finding
  it produces had nowhere to go.

### Smaller, and one correction to 1.12.0

- **The profile stated a count that was wrong for one of its own rows.** "8 more
  single-deck pattern(s) sit under the bar at two occurrences" covered a pattern
  with three occurrences held back by the session bar, not the occurrence bar.
  The line now reports the range it found. Every line carrying its own count is
  the standard this file holds itself to.
- ~~**1.12.0's entry cites a Spell Snare that appears nowhere in the data.**~~
  **Wrong, retracted in 1.16.1.** It is in the data, in the Boros Dragons match
  rather than the Izzet Spellementals one this entry assumed. The search that
  produced the claim was filtered by `.gitignore` and never read the ledger.
- **The review note now names its own pattern ids.** The citation ran one way
  only: 0 of 46 findings could be located in their note by identifier, so the
  join was prose-matching on game and turn, and 12 of the 46 are mulligans and
  boarding calls with no turn. That is why the 1.15.0 grade audit had to be done
  by hand.
- What the audit did **not** find, worth saying because it was checked: every
  finding's `pattern_id` resolves and its `kind` matches the registry, no phase
  disagrees with its game number, `(match_id, game)` is unique across all 41
  rows, no unrecognised keys anywhere, all 22 declared polarities agree with
  their measured grade mix, all four 1.15.0 grade changes are in the ledger, and
  the bucketing and work-on ranking reproduce exactly when computed
  independently of the script.
- **The run summary was lying by the time the fixes landed.** It printed "N
  ledger line(s) unusable and excluded from every count above", which was true
  while an unbalanced sideboard rejected its row and false the moment the row
  was kept. It now says which class of problem costs a row and which does not.
  Caught by reading the output of the fix rather than the diff.
- 3 new tests, 168 passing.

## 1.15.0 - 2026-09-04

Blind mulligans and informed mulligans are two decisions, the profile opens with
one classification table, and four grades changed after an audit against the
review notes.

### A game 1 mulligan is made in the dark

- **`phase` splits into `mulligan-blind` and `mulligan-post-board`.** A game 1 keep can only be judged against the format. A game 2 or 3 keep is judged against a deck already seen, and the same six cards can be a keep in one and a ship in the other. Grading them together averages a blind decision with an informed one and reports the mean as a habit.
- **The 2026-09-01 Izzet Spellementals punt is the case that proves it.** Bottoming Erode off a two-land six was a punt entirely because two games had already shown that their whole battlefield costs two and three. Blind, it is a close call about a one-mana instant against an unknown deck.
- **A phase has to agree with its game number**, and the script checks. A blind mulligan is game 1; boarding happens between games. A phase that disagrees means one of the two is wrong and the finding lands in the other kind's counts.
- **New `## Mulligans` section** in both profile notes, and `rollup["hands"]["by_knowledge"]` splits the kept hands into blind and post-board with their own record, mean lands, sizes and outcomes. `--hands` labels every row.
- **A pattern's own count stays whole**, and its line reports the phase mix instead. Splitting the counts as well would put a two-occurrence habit below the bar twice and report neither.
- What it surfaced on the first run: all 6 graded mulligans split 3 blind and 3 post-board, and **both punts are post-board**. Blind keeps grade 2 close and 1 correct across 25 hands; post-board keeps grade 2 punt and 1 close across 13. The 14-11 against 4-9 record split is confounded, because you only reach game 3 after a split, but the grades are not.

### One table for strengths and weaknesses

- **Both profile notes open with `## At a glance`:** one row per pattern that cleared the bar, with its classification, kind, count, grade split and deck count. Sorted leaks first. The per-bucket sections below still carry the argument and the citations.

### The grade audit

Four grades changed, each read against the five review notes rather than the
one-line ledger note. The test applied: does the note name a better line and
offer no counter-argument? Then it is a punt. Does it argue the other side? It
stays a close. Was no better line available with the cards in the 75? Then it is
correct-and-lost-anyway.

- **UW mirror g2 t10, `casts-flash-threat-on-own-turn`: close to punt.** The note says "There's no version of this turn where main-phasing her is better" and then grades it a close because Erode killed her either way. That second half is outcome reasoning, which is the one thing the skill exists to forbid.
- **UW mirror boarding, `boards-without-an-answer`: close to correct.** The note says the absence of an answer to an indestructible Captain Marvel is "true of the 75, not just the 60". If no configuration of the 75 answers it, the boarding was not the error and the deckbuilding is the finding.
- **Charbelcher g2 and g3, `cuts-the-tutor-for-the-card-brought-in`: close to punt, both.** The note names the better line, argues no other side, and records it as "a 15 you decided on rather than a slip".
- Buckets and the work-on line are unchanged by all four, which is the result you want from an audit: the grades got more honest without the conclusions moving.
- 6 new tests, 163 passing.

## 1.14.0 - 2026-09-04

The play profile counts patterns instead of decision categories. Found by
reviewing what the profile actually said after 41 games: four "trends", every
one of them labelled `removal-timing decisions (16 wordings)` or its
equivalent, with `removal-timing` listed as a trend and a strength in the same
note.

### The habit is now an entity

- **New: `play_patterns.json`**, the pattern registry. Every finding names a `pattern_id` from it, and that is what the rollup counts. 22 patterns seeded from the 46 findings already in the ledger. It ships, because a pattern is a general fact about how Magic decisions go wrong rather than a fact about one player, and `play_profile.py` exits 1 without it.
- **`kind` was never able to do this job.** Every game contains removal-timing decisions, so kind occurrences accumulate with games played rather than with mistakes made: any kind clears a three-occurrence bar within a few sessions no matter how well someone played. Kind stays as the coarse category, and a finding's kind has to match its pattern's.
- **`_label_for` is gone**, along with the two tests that pinned its fallback. A label built by guessing at the most common free-text wording can never find a majority when every finding is worded once, which is why all four headings read "(N wordings)".
- **An unknown `pattern_id` is rejected, not counted.** Same discipline as `mtg_stats.ARCHETYPE_ALIASES`, for the same reason.
- **`polarity` in the registry is checked against the grades.** A pattern declared a leak that keeps grading correct gets a **Registry disagrees with the grades** section naming it, because one of the two is wrong.

### One pattern, one bucket

- **Leak, strength, mixed, watching, below-bar or faded. Exactly one.** The old code computed "trend" and "strength" independently off the same row and could print both, which it did on 2026-09-04.
- **A punt counts double a close in the work-on ranking.** Weighting them equally named a pattern with 6 closes and 0 punts as the thing to work on. Three rankings have failed here now, so the reference note carries all three.
- **Fading is measured against the sessions where that pattern's deck was played.** Measuring against all recent sessions faded every Yawgmoth pattern the moment three UW sessions went by, which reports a habit as cured on no evidence.

### The prose stops at the review note

- **Nothing quotes the ledger any more.** A finding carries `pattern_id`, `grade`, a `review_note` pointer and an optional `note` capped at 300 characters that is never rolled up. Every profile line ends in a **Read it in:** citation instead.
- The cross-deck profile went from 11.2 KB to 6.4 KB. `--json` went from 53.4 KB to 18.5 KB, having been *larger* than the 45.9 KB ledger it summarised, and now drops single-occurrence patterns and the card-for-card hand index. `--json --full` restores them.

### The schema is closed, and it was silently dropping data

- **An unrecognised key is a problem, not a passing value.** The 2026-09-04 review wrote `opening_hand` where the schema says `hand`, for all three games of a match. Those rows validated clean, the run exited 0, and the hand count reported "35 of 41", which reads as six games whose source never showed a hand. Three of them were transcription loss. Recovered: 38 of 41 now.
- **`(match_id, game)` has to be unique.** Appending the same game twice doubled every count it touched and nothing could see it happen.
- **`session_id` is recorded, not derived from `date`.** The trend bar rests on it, and two sittings in one day used to collapse into one while a session past midnight split into two.
- **`turn` belongs to an `in-game` finding only**, with a new `phase` of `mulligan`, `sideboard` or `in-game`. It used to be a required integer with 0 for "before the game started", and the profile printed `Turns: 0, 0, 0, 0, 0, 0, 0, 0`.
- **`--validate` distinguishes a rejected row from a game that lacked the data.** Folding the two together is what made the hand gap look legitimate.
- `package.py` gains `play_patterns.json` in `KEEP_JSON` and in `REQUIRED`. Without the first, the `.json` suffix rule dropped it and the bundle installed cleanly and then refused to run.
- 29 new tests, 157 passing.

## 1.13.0 - 2026-09-04

The replay viewer is gone from `vod-review` as a reading path, and the log is the
only source. Found while reviewing a 22-match, 29-game Historic cluster in one
session, which the old flow could not have afforded.

### The replay viewer was never worth its cost

- **`vod-review` reads the logs and does not step the replay viewer.** The viewer costs one browser round trip per game state and a three-game match runs to several hundred of them. The log is one fetch and holds strictly more. Stepping the viewer to establish a fact the log already carries is now called out as the mistake it is.
- **The viewer opens for two reasons only:** the user asked to see a board, or the log endpoint 404s on an incomplete upload. The skill has to say which one it is.
- `reference/untapped-sources.md` is retitled "the index and the log", and every "default to the log" hedge is now a rule.

### New source: the games index, one call for a whole cluster

- **`api.mtga.untapped.gg/api/v1/games/users/<userId>/players/<playerTag>/?card_set=<CODE>`** enumerates every match with per-game results, `game_duration_seconds`, `active_player_id`, opening-hand counts and the bottomed card's `grpId`, without fetching a single log. A pasted deck-page URL carries the `userId`, `playerTag` and `friendly_deck_id` it needs.
- **`card_set` is required and has to be a real Arena set code.** No "all" value: anything else is a `400 Invalid card set`, a set the account can't see is a `403`. Codes come from `mtgajson.untapped.gg/v1/latest/cards.json`, newest last.
- **Pace no longer comes from parsing `[UnityCrossThreadLogger]` timestamp headers.** `game_duration_seconds` over the log's turn count is the same `untapped-duration` measure for a fraction of the work. A 0-turn game (immediate concede) gets `measure: "none"`, not a divide by zero.
- **Mulligans come from the index too.** `player_opening_hands` length greater than 1 means a mulligan, and `player_mulligan_put_on_bottom` names the card. The log's hand snapshots dedupe to the *second* seven rather than the six, so the six is reconstructed as that seven minus the bottomed card. `players[].mulliganCount` is usually absent and is no longer relied on.

### The active player is not the caster (new trap 2)

- **Labelling a `ZoneTransfer` by `turnInfo.activePlayer` marks every instant the opponent casts on your turn as yours.** A Golgari Yawgmoth digest came back showing the player casting Bitter Triumph and Lightning Axe, neither of which is in the deck. They were the opponent's removal, cast during the player's own turn.
- Label by `ownerSeatId` from `gameObjects[]`, carried across `ObjectIdChanged` alongside `grpId`. Keep the active player as separate information, because "sacrificed on their turn" and "sacrificed on my turn" are different decisions.
- Trap 4 now also warns that `CounterAdded` targets resolved from a stale id map are unreliable, which is how a +1/+1 counter gets reported as landing on a land.

### The two-pass rule, which is where the token cost lives

- **Pass one produces candidates, never findings.** One parse per match into a line-per-event digest: 40 to 250 lines per game, readable in one call, enough to see the shape of all 29 games.
- **Pass two traces only the shortlist.** Annotation stream in order, battlefield with tap state, `ManaPaid`, `TappedUntappedPermanent`, `RevealedCard*`, for the two or three turns in question.
- **A trace killed roughly half the candidates in the first cluster it ran on**, including a confident "he had the uncounterable four-drop and cast a two-drop instead" that the tap trace answered with three mana sources.

### Nonland mana sources have restrictions, and they flip findings

- Added to trap 0: **Delighted Halfling** makes any colour but only for a legendary spell, **Phyrexian Tower** makes `{C}` or `{B}{B}` and can never pay a green activation cost, and **Badgermole Cub** adds its extra `{G}` only when a creature is tapped for mana, which a sacrifice-for-mana land does not do. Each of these decided a line in the first cluster.

### Hand-reveal effects are gradeable

- **`AnnotationType_RevealedCardCreated` gives the opponent's full hand** on a Thoughtseize or a Duress, one annotation per card, followed by their `ZoneType_Hand` with the taken card gone. That is the only way to grade the choice, and it has to be graded on that hand plus their available mana, never on what they drew afterwards. A Thoughtseize that left a Goblin Charbelcher behind graded `correct` on this rule, because their revealed hand held no way to cast it.

### Operational notes that cost a session's time to learn

- **`upload-log` rate limits.** Sustained pulls return 429. Sleep about 3 seconds between logs, back off 7 on a 429, retry up to 5 times. A 429 body has a `detail` key and **no `log` field**, so check `typeof j.log === 'string'` rather than throwing on `undefined.indexOf`.
- **The browser's JavaScript call caps at about 45 seconds**, which a throttled batch outlives. Park the run on `window` with `.then()` and poll it; make the batch skip already-parsed ids so a retry after a timeout is free.
- **Strip query strings from anything echoed back.** The extension refuses a result that looks like cookie or query-string data and returns `[BLOCKED: Cookie/query string data]` instead of the value. Reading `performance.getEntriesByType('resource')` trips it. Return `host + pathname`.
- **Reset per game.** A `gameNumber` change means zeroing the turn counter and dropping the id maps, or game 2's opening hand never gets captured because the snapshot only fires while `turnNumber === 0`.

## 1.12.0 - 2026-09-04

Three defects, all found while reviewing one match, all of which had already put a
wrong line in a shipped note.

### The work-on line named a strength

- **`play_profile.py` ranks "what to work on" on `punt` and `close` occurrences, never on total occurrences.** The profile listed removal-timing as a strength, 10 correct of 12, and named it as the thing to work on, in the same note. A decision type someone keeps getting right is one they keep making, so it accumulates occurrences faster than the leak and wins a ranking built on volume. Habits flagged as a strength are now ineligible, ties break on total occurrences then `kind`, and the line prints the grade split it ranked on so a reader can argue with it.
- **When every trend that cleared the bar is a strength, the line says so and names nothing.** Filling the heading with the least-good strength makes the profile unreadable as a measurement. New `problem_occurrences` field on each habit carries the count.
- Two tests pin both behaviours, and the rule is written out in `reference/play-profile.md` and the SKILL.md decision table.

### Sideboarding was one finding per match, not one per game

- **Games two and three each get their own `sideboarding` finding.** They're boarded off different information, so they're two decisions. One row per match loses the second one, and it loses the more interesting case entirely: a player who cuts a card for game 2 and puts it back for game 3 has already found the mistake. That happened this match with a Spell Snare, and the single row missed it.
- **Build the in and out lists by diffing the decklists in the log, and check the counts balance.** An in-list shorter than its out-list means a card got missed, which is how "he cut that and never brought it back" gets written about a player who brought it back the next game. That also happened this match.
- The review template now carries a graded block per post-board game.

### Lands in play is not usable mana

- **New trap 0 in `reference/untapped-sources.md`.** A **stun counter** (`AnnotationType_CounterAdded`, `counter_type: 172`) means the land's next untap step is spent removing the counter, so it sits tapped through a turn it looks entitled to (CR 122.1d). Magmatic Hellkite and the rest of the "basic land tapped with a stun counter" family do this. A turn-11 finding in the Boros Dragons review was written as though six lands meant six mana when the real number was five.
- The note also covers colourless-only lands against coloured costs, and lands that entered tapped this turn. **The settling check is `ManaPaid` summed against the untap-step `TappedUntappedPermanent` count**, and it runs before any "he could have held X up" line.

### Reading a card is not the same as reading its text

The same turn-11 finding then went wrong a second time, in the other direction, and the
mana count wasn't the reason. Beza, the Bounding Spring has four conditional clauses and
they were graded as a block, so the review concluded the player's plan was impossible
when it was available one play later in the sequence. The player caught it.

- **New section in `SKILL.md` Step 2, four checks in order.** Split a conditional ability into one clause per condition and evaluate each against the state at the moment it's read. Work out *when* it's read: an "if" immediately after the trigger condition is an intervening-if, checked on trigger and again on resolution (CR 603.4); an "if" anywhere else is ordinary English, read once as the ability resolves in written order (CR 608.2c). Ask what the player could still do afterwards, because CR 305.1 allows the land drop any time they have priority in a main phase with the stack empty, and a trigger that counts lands or cards in hand is decided by that order. Then count mana from `ManaPaid`.
- **`rules-check` is now a required handoff, not an option.** The sibling table says to go get the rule whenever a finding rests on when a condition is evaluated, and the review cites the number it got back. A grade built on a remembered rule is the one error the player has no way to check.

## 1.11.0 - 2026-09-02

An untapped match URL is two sources, and `vod-review` now knows which one to read.

### The log, not the replay

- **New `skills/vod-review/reference/untapped-sources.md`.** The replay at `mtga.untapped.gg/replay/<shortId>` is a board viewer that steps one game state at a time; the log at `api.mtga.untapped.gg/api/v1/upload-log/<shortId>` is the raw MTGA client log the viewer is built from. A three-game match is hundreds of game states or one fetch, and the log holds strictly more: mana payments, priority order, counters added, mulligans, both decklists, and every sideboard swap without asking the player to remember it. The note carries the fetch recipe, the brace-matching extraction, the `grpId` to card-name lookup, and the field map for everything a finding needs.
- **`SKILL.md` Step 1 now names both sources and says which one findings come from.** Default is the log. The replay is for looking at a board, taking a screenshot, or checking one moment the log left ambiguous.
- **Scryfall is still the authority on cards.** Untapped's `cards.json` resolves names and nothing else. Costs, types and oracle text get verified, because that's what a finding turns on.

### Three traps, one of which already shipped a wrong finding

- **`isTapped` is omitted, not set to false.** Merging game objects across messages with `Object.assign` leaves a stale `isTapped: true` on every land that ever tapped, so every board reads as fully tapped and "he was tapped out" becomes a finding that never happened. That is exactly what happened in the 2026-09-02 UW mirror review: a turn-23 attack was graded a punt for stranding the player with no mana, when he had ended that turn with four lands untapped. Replace the object, don't merge it, and cross-check against `TappedUntappedPermanent` and `ManaPaid`.
- **The annotation stream is resolution order, not casting order.** A spell cast in response resolves before the ability already on the stack, so reading the stream top-down gets the causality backwards. When a finding turns on priority, walk the window message by message and print the annotations alongside the untapped list.
- **Object ids get reused.** A name resolved from a stale id map produces lines like "sacrificed Get Lost" for a Map token. Don't write a finding on a single strange event.

### A new rule

- **No mana claim without the tap trace.** "He was tapped out", "she had the counter up", "he could have paid the {3}" are the sentences reviews turn on, and each one is a specific set of lands in a specific message. Print them, count them, then write.

## 1.10.0 - 2026-09-01

The repo carries the plugin, not one person's metagame reading.

### The archetype notes left the repo

- **All 25 archetype notes are out of the repo and out of the bundle.** They were a reading of one metagame at one moment, written from one person's scrape. They go stale the week the format moves, and nobody needs them to run the plugin. `.gitignore` now covers `[C] *.md` inside `skills/mtg-tournament-analysis/reference/archetypes/`, and `package.py` excludes the same path while still shipping the folder's README. They stay on the author's disk, untracked.
- **New `archetype_names.json`**, and it does ship. The canonical names were carried by the note *filenames*, so deleting the notes would have deleted the vocabulary every source's deck label resolves onto through `mtg_stats.ARCHETYPE_ALIASES`. The manifest carries the names and nothing else. An end user needs the names; they do not need somebody else's notes.
- **The alias guard now checks the manifest** rather than the folder, so it holds on a fresh clone where the folder is empty. It fails loudly if the manifest is missing: nothing else defines the vocabulary, and an unverifiable alias table is how "Izzet" once resolved to an archetype that did not exist.
- **`package.py`'s REQUIRED gained the manifest and lost the notes**, so a bundle without the vocabulary fails the build instead of installing and silently merging nothing. The dry run reports canonical names in place of note count. Bundle is 43 files.
- **Naming a deck is three steps now, not two**: add the name to the manifest, write the note, add the alias. `deck-check` says so, and `CLAUDE.md`'s hard-rules list says so.
- **`vod-review` treats a missing archetype note as the normal case**, not an error. It builds the card list from what the match revealed, says which cards it had to learn from the game itself, and writes the note afterwards so the next review starts ahead.
- The folder README was rewritten from "here are the notes" to "here is what belongs here and why it arrives empty", including the precedence rule between tournament data and personal experience.
- **137 tests.** The three that pinned shipped notes now pin the opposite: the manifest exists and is populated, working notes are excluded from the bundle, and the folder README still ships.

## 1.9.0 - 2026-09-01

One profile per deck, a cross-deck layer above them, and a place to put matchup experience without pretending it's data.

### A profile per deck, and a player above the decks

- **`play_profile.py` now writes `[C] Play Profile - {deck}.md` for every deck in the ledger**, alongside the cross-deck `[C] Play Profile.md`. Deck names are sanitised into the filename, so a name with a slash in it can't write outside the insights folder.
- **A habit seen with one deck is the deck's habit, not the player's.** It could be the archetype, the matchup, or a week of practice. It stays in that deck's note, counted and named, and the cross-deck note lists it under "single-deck so far" rather than claiming it. A second deck showing the same `kind` promotes it: `MIN_DECKS_FOR_PLAYER_HABIT` is 2, on top of the ordinary trend bar. The Trends, Watching and Faded tables in the cross-deck note now hold cross-deck habits only, and every habit row carries the decks it was seen on.
- **The deck note carries what is specific to that deck**: its habits with the bias-discount and intent-mismatch lines, its matchup record, its boarding, and its kept hands.
- The confirmation-bias discount and the execution-versus-judgement line moved down to whichever note reports the habit, so a single-deck habit can't lose its caveat on the way.

### Matchup experience, filed as experience

- **New `## Matchups played (personal experience)` in each deck note.** Games reviewed, record, and the sample verdict. **Under 20 games (`MEANINGFUL_MATCHUP_GAMES`) it prints as "anecdote", in that word.** It never prints a win rate: three games cannot support a percentage.
- **The precedence rule is written into three places** so nothing can quietly forget it: the deck note's own header, `vod-review`'s Step 2, and the archetypes README. **Large-sample tournament data beats personal experience at every sample size.** Where the two disagree, the archetype note's `## Matchup data` table stands and the disagreement is worth a sentence, not an edit.
- **`vod-review` may append `## Personal experience (small sample, not tournament data)`** to an archetype note, under the matchup table and never inside it, with the sample size in the header and opponent handles left out. Cards and interactions still go in Key cards and Key tricks, because those are facts about the format rather than facts about one night.
- **`mtg-tournament-analysis` now knows those sections exist and that they are not data.** Its Related-skills section says never to fold them into `## Matchup data`, never to let them move a number, and never to quote them as field evidence.

### Sideboarding is now countable

- **New `sideboard` field on the ledger row**: what came in, what went out, per game. It rolls up per opponent archetype in the deck note, so "this card comes in every matchup and has never mattered" becomes a claim with a count behind it.
- **Boarding is counted per game, not per copy.** Four copies of one card in one game is one decision, and counting copies would report a four-of as four times the habit of a one-of.

### Honesty fixes

- **A habit whose wordings don't agree is labelled by its kind.** Seven findings written seven different ways, headlined by whichever came first, reads as a much narrower claim than the ledger supports. A single wording only earns the headline when it covers at least half the occurrences.
- **136 tests, up from 124.** New ones pin the one-deck-versus-two-decks rule, per-deck rollups, the deck-name path guard, the anecdote threshold and its wording, boarding counted per game, and the habit-label rule in both directions.

## 1.8.1 - 2026-09-01

`vod-review` writes down the hand, and looks up the opponent's cards before it grades.

### The kept hand is now evidence

- **Every reviewed game records the hand that was kept, card for card**, in a new `hand` object on the ledger row: `kept_at`, `lands`, `cards`, `shape`, `outcome`, and an optional one-line `note`. A mulligan finding without the hand behind it can't be argued with, and the hand is the one part of a game that isn't recoverable later: the replay shows it for four seconds and then it's gone.
- **`shape` is judged on what was knowable at the keep, `outcome` on what the draw did afterwards**, and they're separate fields on purpose. `lands-and-spells` that came out `screwed` is variance. `land-light` that came out `neither` is still a bad keep that got bailed out. Collapsing the two is how outcome bias gets into a mulligan grade.
- **Both vocabularies are fixed** (seven shapes, four outcomes), same rule as `kind`, with a test asserting they match the reference note.
- **The script rejects a hand whose card list disagrees with `kept_at`.** A hand transcribed wrong still gets counted, and the count is the whole point.
- **New `python play_profile.py --hands`**: the index of kept hands, newest last, card for card, with deck, result, and what the draw did. "What am I actually keeping against this deck" is now a count rather than an impression.
- **The profile gained an Opening hands section**: games by kept size with record and mean lands, the shapes kept, the screwed/flooded split, and the most-kept cards.
- `hand` is optional in the schema so ledger lines written before this stay usable, and not optional in a review: a game whose source showed the hand and got logged without one has thrown the evidence away.

### The archetype notes are the review's working memory

- **New Step 2 sub-step: build the card list before grading anything.** The archetype note's Key cards and Key tricks tables get read for both decks and held open, because a grade written without them is a grade written against a deck nobody looked up.
- **Write down the interaction, not the name.** The review's new **Cards that mattered** section carries one line per card: what it does that the line had to respect, verified on Scryfall. "Hydro-Man" is a name. "Becomes a land at his end step until his next turn, so sorcery-speed removal on your turn can never target him" is what decided the game.
- **A card that decided a game and isn't in the archetype note gets added to it**, with its verified text and the date, and the review says so. The next review of that matchup starts knowing what this one learned the hard way.
- The review template gained **Cards that mattered** and **Opening hands** sections, and the Rules list gained the two matching rules.
- **`[C] Izzet Spellementals.md` gained Hydro-Man, Fluid Felon and Colorstorm Stallion**, both Scryfall-verified, plus a Key tricks section on why Hydro-Man is structurally unanswerable by a control deck's sorcery-speed removal. Found the hard way in a 2026-09-01 ladder match.
- **124 tests, up from 114.** Ten cover the hand: storage card-for-card, counting by kept size, the card-count-versus-`kept_at` guard, the two vocabularies and their bounds, an older line with no hand staying usable, and both profile branches.

## 1.8.0 - 2026-08-31

`vod-review` asks before it grades, and remembers between sessions.

### It asks what you were thinking

- **New Step 4: the interview.** The review now asks the player about the decisions it flagged before grading any of them, because a review that skips this is guessing at the reasoning and then grading its own guess. Three questions, capped at three per match, batched into one round: what was the read, what were you playing around, and was this card in the picture.
- **The third question is the one that teaches.** It names a real card from the opponent's archetype (the note's key-cards table, or `card_signal.py`'s rogue and deviation lenses for cards the field has started playing that the note hasn't caught up to) and asks whether it factored in. Three conditions before it can be asked: the archetype actually plays it, it was live at that moment, and knowing about it changes the line. If no card clears all three, the question gets skipped. A manufactured trap teaches the player to distrust the review.
- **The interview moves grades, which is the point of doing it first.** A sound read whose line still lost is `correct`, and the interview is what proves it. A player who named the right card to play around and then made a play that didn't account for it has an execution problem rather than a judgement problem, and those need different practice.
- **"I don't remember" is recorded as an answer.** A decision that left no memory of the reasoning behind it is usually a fast one.
- **Testimony is not evidence.** What the player says goes in the note as their account, and where the account and the line disagree the review says so.

### It builds a play profile

- **New `play_profile.py`.** Reads the ledger, applies the trend bar, and rewrites the profile note. Stdlib only, like `mtg_era.py` and `rules_lookup.py`. `--validate` checks the ledger and writes nothing, `--dry-run` prints the profile it would write, `--json` gives the counts for answering a question straight, and `--min-occurrences` / `--min-sessions` move the bar without touching the counting. Exit codes carry meaning: `0` clean, `1` couldn't run, `2` ran and found ledger lines it couldn't use. **The skill no longer counts by hand**, because counting from memory across a dozen review notes is how a habit list turns back into a vibe.
- **New `play_log.jsonl` and `[C] Play Profile.md`**, both in the insights folder. The ledger is append-only, one object per game. The profile is generated, never hand-edited: an edit to it is gone on the next run, so corrections go in the ledger line.
- **`kind` comes from a fixed vocabulary** of ten decision types. This is the whole reason the ledger works: free text can't be counted, and a habit spelled three ways splits into three habits. Same failure the archetype alias table exists to prevent.
- **The bar for a trend is 3 occurrences across 2 or more sessions.** Two occurrences on one night is one bad night. Two go in a Watching section, named and counted with no conclusion drawn. Every profile line carries its count and its date range, and a line without one gets deleted rather than softened.
- **Strengths are tracked to the same bar**, and a habit that stops appearing moves to Faded with the date last seen. A profile listing only leaks is the default failure of automated review and the reason players stop reading them.
- **Pace is measured, not guessed.** A VOD gives real seconds per turn from its timestamps, untapped gives duration over turn count, a pasted log gives nothing and says so. MTGO and Arena logs carry no usable timing and none gets derived. Beyond that there are six proxy tells (tapped the wrong mana, cast before the land drop, missed trigger, and so on): one is noise, two in a game is a signal. **Losing is not evidence about speed.**
- **The confirmation-bias guard.** The profile is read at the start of a review and written at the end, which makes it easy to find the habit you expected. So findings are formed from the game first, the profile is checked second, and anything found only at that second pass is flagged `prompted_by_profile` in the ledger so its count can be discounted. Where the profile predicts a habit this game doesn't show, the review says that out loud. A profile nothing can contradict has stopped being a measurement.
- **Asking for the profile with no game attached** ("what are my bad habits", "am I playing too fast") answers straight from the ledger, reports the sample size in the first sentence, and says the sample is thin instead of inventing a profile from four games.
- Both files stay out of the repo and out of the bundle. They're the user's game history and the repo is public.

### Housekeeping

- **New `skills/vod-review/reference/play-profile.md`**: the ledger schema, the `kind` vocabulary, the pace measures and tells, the trend bar, and the profile note template. Ships under `skills/`, so `package.py` already carries it.
- **114 tests, up from 77.** `tests/test_play_profile.py` covers one test per rule the profile's credibility rests on, plus the guardrails: a clean game with no findings is valid, an unknown `kind` is rejected rather than counted, one malformed line doesn't take the ledger down and doesn't vanish either, an unreadable ledger is not an empty one (OneDrive raises `OSError` on a cloud-only placeholder that lists fine), the second run is a no-op that leaves no spurious backup, a rewrite backs up the previous note first, a missing ledger exits 1 instead of writing an empty profile, and the module is pure ASCII so a cp1252 Windows console can't die on the reporting step after the work is done. One test asserts the script's vocabularies and the reference note haven't drifted apart, because a comment is not a guard.
- `package.py` `REQUIRED` gained `play_profile.py`, so a bundle missing it fails the build rather than installing a skill whose Step 7 calls a script that isn't there.
- `vod-review` now asks which deck you were on and what you were up against before reading the source, rather than inferring both off the log. Step 2 still reads it off the reveals when the player doesn't know.
- The router table in `CLAUDE.md` gained a row for the habit question.
- **`package.py` and `.gitignore` now exclude `play_log*.jsonl`, with a test pinning it.** Caught before the ledger existed: `.jsonl` fell through every exclusion rule to `return True`, and in the flat no-setup workflow `mtg_paths.resolve_output_dir` resolves the insights folder to the script's own folder, which is the repo root. So a ledger written by the default install would have been committed to a public repo and shipped in the next bundle. Same shape as the 2026-08-29 archetype-notes bug, opposite direction.

## 1.7.0 - 2026-08-30

Two new skills, and a router note so a reader knows which of the four to open.

### Reviewing games, not just fields

- **New skill: `vod-review`.** Reviews your own play from an untapped.gg match replay, a YouTube gameplay VOD, or a pasted MTGA/MTGO log. The rule it enforces is judging a decision on the information available when it was made, rather than on what the top of the library turned out to be. Grades land in three buckets: punt, close, and correct-but-lost, and the last one is the most useful and the most under-used.
- **New skill: `rules-check`.** Answers rules questions by quoting the current Comprehensive Rules with the rule number, never from memory. `vod-review` hands priority and timing questions here rather than guessing, because a review's whole finding often rests on whether a response was possible.
- **New `rules_lookup.py`.** Scrapes the WotC rules page for the current dated CR text file, caches it beside the scripts, and refreshes after 14 days or when WotC publishes a newer one. Lookup by rule number (`117.3b`), by section (`704`), by keyword, or in the Glossary. Stdlib only, like `mtg_era.py`. It prints the CR version with every result, so an answer can be traced to a document and re-checked after the next set.
- **New `skills/rules-check/reference/rules-and-the-stack.md`.** The working summary: priority, the stack, triggered abilities, state-based actions, layers, combat, replacement effects. Verified against CR 20260819. It also draws the line the CR doesn't cover, because deck registration, missed triggers and slow play live in the tournament documents, and answering those with a CR number is a confident way to be wrong at an event.

### A router for the plugin

- **New `CLAUDE.md` at the repo root.** A routing table sending a question to the right skill, the data stack drawn as a flow, a table of which consumer reads which file, and the eight hard rules. It ships with the plugin and `package.py` fails the build without it.
- The "which consumer reads which file" table is the one worth reading. Fixing data means fixing the file the consumer reads, not the one that looks canonical, and that has caused four separate bugs here.

### The era now applies to every file an analysis reads

- **`validate_events.py` cleans the source caches, not just the CSVs.** The era mechanism shipped in 1.5.0 and was only ever enforced against melee CSVs. Three weeks later `mtgo_classifications.json` still held rows dated 2026-06-03, both MTGO dumps still held events from before the window opened, and `melee_deck_cache.json` still held 71 decks running Badgermole Cub. Every script exited 0 the whole time. `build_refs_from_melee.py` worked around the dirty cache with a read-time filter, which is exactly why the references came out clean and nothing looked wrong.
- **Two tests, because the files carry different evidence.** The MTGO files have an event date, so date decides. `melee_deck_cache.json` has no event date at all, so cards decide, using the same `judge_deck` predicate the event validator already trusts. It drops the same 188 decks the reference builder rejects at read time, which is the corroboration that the two agree.
- **The case that needed both: publication date is not play date.** An MTGO dump is stamped with the day it was published, so the league dump published on the morning of a ban is a record of games played the week before it. Three of its six lists run Badgermole Cub. A date-only filter admits all of them. Cards now override an in-era date, at the same 10% threshold the event validator uses.
- **Nothing is deleted.** Removed entries are archived to `archive/through-YYYY-MM-DD/*.pre-era.json` and a one-time `.bak` is kept beside each file. Pre-era data stays readable for cross-era questions.
- `--skip-caches` validates events only. The report gains a `caches` section, so `build_baseline.py` inherits the guarantee.
- Live result on the maintainer's data: 2,421 pre-era entries archived, **0 decks running a banned card left in any of the four files**, and a second run is a no-op.

### Housekeeping

- `package.py` `REQUIRED` gained the router, both new skills, the rules reference and `rules_lookup.py`, so a bundle missing any of them fails the build instead of installing quietly.
- **55 → 77 tests.** `tests/test_cache_cleaning.py` covers one test per defect above plus the safety properties: dry-run writes nothing, the backup is never overwritten by already-cleaned data, a deck that can't be judged is kept rather than dropped blind, and a file dropping off the covered list fails the suite.
- Both existing SKILL.md files name the two new siblings, per the standing rule. The sibling tests discover skills from the folder, so they caught this rather than a human remembering.

## 1.6.0 — 2026-08-30

Two things: the repo is a plugin with more than one skill now, and the event pool gets validated against cards instead of trusting what melee says about itself.

### Now a plugin, and built to take more skills

- **The plugin is `mtg-data`** (was `mtg-tournament-analysis`, which collided with the name of a skill inside it). Existing installs need a reinstall under the new id.
- `SKILL.md` moved from the repo root to `skills/mtg-tournament-analysis/SKILL.md`. A root `SKILL.md` alongside a `skills/` folder risked double-registering on install.
- **New skill: `deck-check`.** It assigns archetype names and pushes them into the pairing and standings CSVs the win rates are built from. `mtg-tournament-analysis` no longer categorizes anything; for a deck it can't name it reports the cards performing in it and hands off.
- **New `.claude-plugin/marketplace.json`**, so the repo installs directly: `/plugin marketplace add Phillip-Hurst/MTG-Data`. `setup.py` is still required after install, because the scrapers run on your machine rather than in a Claude session.
- **Standing rule, enforced by a test:** every skill in a multi-skill plugin carries a `## Related skills in this plugin` table naming its siblings and when to hand off. Adding a skill means updating the others, and `test_every_skill_in_this_plugin_names_its_siblings` fails if you don't.
- The 25 archetype notes ship at `skills/mtg-tournament-analysis/reference/archetypes/`. Those filenames are the canonical vocabulary that every source's deck names resolve onto.
- **`package.py` rewritten.** It builds `mtg-data.plugin` in the plugin directory layout, including `.claude-plugin/plugin.json` and everything under `skills/`. The old version decided exclusions on the bare filename, so every `.md` not literally called `SKILL.md` was dropped: all 25 archetype notes, silently. It now decides on the relative path and fails closed if the manifest, either skill, or the archetype notes come out missing.

### The event pool

- **New `validate_events.py`.** Judges events by their decklists, not their names or their metadata. Verdicts: `off-format`, `pre-era`, `variant`, `seat`, `unverified`, `ok`. Failures are quarantined out of the combined CSVs and renamed out of the per-event glob, with `*.raw.csv` preserved. Runs automatically after every scrape.
- **Two bugs in `mtg_fetch.py`, both now fail closed.** Every date filter sat behind `if date_val:`, so an undated row skipped the window check and was admitted. And the format filter matched `"magic"`, which appears in `GameDescription` on every event of every format, which is how a Modern team-trios event entered a Standard pool. Undated events are now skipped and reported with a copy-pasteable command.
- What that missed: 1,316 of 1,708 pairing rows didn't belong. A pre-ban paper event, the Modern team event, and an Artisan side event whose every card is Standard-legal. **Card legality is necessary and not sufficient.** Nothing errored, and a published note carried a banned deck at 6.8% of a "post-ban" metagame for 17 days.
- Per-event CSVs that fail validation are renamed `*.quarantined.csv`. `matchup_matrix.py` and `winrate_analysis.py` glob the per-event files and skip the combined one, so cleaning only the combined file left bad events invisible to the snapshot and fully visible to the matrix.
- Validation discovery unions the combined and per-event sources, so a second run sees what the first run saw. Reading only its own cleaned output made it non-idempotent.
- **New `build_card_pool.py`**: caches a format's legal card names from Scryfall (5,365 for Standard) into `card_pool_<format>.json`.
- **`build_baseline.py`** refuses to snapshot when the quarantine report is missing, built for a different era, or older than the last scrape. `--skip-validation-check` overrides.

### Archetype references

- **New `audit_refs.py`.** Checks `archetype_refs.json` for banned and off-format references, labels colliding on 60%+ of their slots, thin references that over-match, and coverage against the live field. `--strict` exits non-zero. `--apply-aliases` collapses confirmed duplicates, backing up to `archetype_refs.pre-alias.json` first. Runs after every scrape.
- **`build_refs_from_melee.py`** filters off-era decks out of the deck cache before building. Without it a rebuild produced 45 references, 6 of them Modern, which would then have been matched against live Standard decks. The quarantine had cleaned the CSVs and never touched the cache. It also survives an unreadable CSV instead of aborting the whole rebuild.
- **`build_mtgtop8_baseline.py`** gained the same era guard. Its "last 2 weeks" window isn't era-aware, so running it the morning after a B&R pulls in decks built around a card that's no longer legal.
- Seeding references from mtgtop8 took the unnamed share of a post-ban field from 42% to 24% in one command. `_write_refs` is additive and never clobbers a locally refined reference.
- **`mtg_stats.ARCHETYPE_ALIASES`** went from 1 entry to 13, every canonical name taken from a shipped archetype note. Two new tests: one fails if an alias points at a name with no note, another if the table ever chains A to B to C.

### Cards, corrections, eras

- **New `card_signal.py`**: tracks individual cards across the whole field through four lenses. `rogue` (under 8% of the field, pilots beating the field average), `deviation` (cards outside an archetype's goto build, ranked by how much better those pilots finished), `trend` (adoption moving across the window), `unnamed` (shells grouped by co-occurrence, handed to `deck-check`). Rows resting on fewer than 4 pilots are marked.
- **New `apply_corrections.py`**: reads `Decision:` lines from the Obsidian mislabel notes into `archetype_overrides.json`, then applies them to the deck cache, the MTGO classifications, and every pairing and standings CSV. `--dry-run`, `--list`, `--reapply`, `--backfill`. Exits non-zero when it finds nothing rather than reporting success on an empty run.
- **`mtg_era.py`** gained `MERGE_ANCHOR_DAYS = 14`: a ban and a set release inside a fortnight are one reset, anchored on the earlier date so no results are lost.
- **`set_releases.json`**: added The Hobbit (2026-08-14). It was missing, and the era window had landed on the right date by accident.

### Tests and packaging hygiene

- 26 new tests in `tests/test_event_validation.py` covering the validator, plus the alias, sibling and ASCII rules.
- `test_shipped_shell_scripts_are_strictly_ascii` fails on any `.bat`, `.ps1` or `.cmd` carrying a byte above 127, and names the character. Windows PowerShell 5.1 reads a BOM-less file as ANSI, so a UTF-8 em dash breaks string termination. That killed every scheduled scrape for two days in June and a new script in August. The rule had been a comment both times.
- `test_mtg_stats.py` fixtures switched from `"Izzet"` to `Placeholder Deck A/B`. "Izzet" stopped being a placeholder when it became an alias, which would have broken three counting tests on a naming change. `test_placeholders_are_not_aliased` now guards the fixture.
- `test_live_data_invariants` skips with a clear message when every pairing file is unreadable, instead of crashing on a OneDrive cloud-only placeholder.
- **Two `.gitignore` bugs, found by testing it rather than reading it.** `[C] *.md` read `[C]` as a character class, so it matched files starting `C ` and never ignored the review notes. Unanchored, it also matched at every level, which would have silently excluded the 25 shipped archetype notes. Now `/\[C\] *.md`, verified with `git check-ignore`.
- `.gitignore` also covers `card_pool_*.json`, `event_quarantine_*.json`, `archetype_overrides.json`, `*.quarantined.csv` and `*.raw.csv`.

## 1.5.0 — 2026-08-15

Bans end an era. The data now knows that.

### Format eras
- New `bans.json`: B&R announcements with effective date, format, cards, and the decks each one hit. Seeded with the 2026-08-10 Standard bans (Badgermole Cub, Stormchaser's Talent, Gran-Gran) plus the Legacy and Vintage changes from the same announcement.
- New `mtg_era.py`: resolves the current era for a format as the later of the newest set release and the newest ban. Exposes `resolve_era()` and `previous_era()`, and runs standalone (`python mtg_era.py`, `--json`) to print the window start, the anchor, the slug, and why. Standard library only.
- `mtg_fetch.py`'s `get_window_start()` now anchors on the era instead of reading `set_releases.json` directly, so a ban moves the search window the same way a rotation does. It prints the reason and, after a ban, points at `archive_era.py`.
- `build_baseline.py` writes to `meta_baseline_<era_slug>.json` and stamps each snapshot with its era and start date. A set-only era slugs identically to the old set slug, so baselines written before this change keep their filename and keep meaning the stretch they actually cover. The practical effect: the run-over-run delta in the weekly note can never straddle a ban and report a banned deck as "down 12 points."

### Archiving
- New `archive_era.py`: moves every scraped CSV, the MTGO dumps, the deck cache, and the closing era's baseline into `archive/through-YYYY-MM-DD/`, and writes a `manifest.json` with the era labels, the closing ban, the file list, and row counts. `--dry-run` first.
- This is the part that actually matters: `winrate_analysis.py`, `matchup_matrix.py` and `update_archetypes.py` glob `melee_*_pairings.csv` out of the data folder non-recursively and treat every hit as one pool. Correct inside an era, silently wrong across one. Moving the files down a level is the fix.
- `package.py` excludes `archive/` and now ships `bans.json`. `.gitignore` covers `archive/`.

### Docs
- SKILL.md gains a "Format eras" section: what ends an era, the four-step routine when a ban lands, how to read archived data without laundering it into live numbers, and how to talk about a metagame that's four days old. Step 0 now checks the live ban list against `bans.json` before anything else. Intra-set/cross-set framing is now intra-era/cross-era throughout, and the cross-era layer asks for the mechanism: a deck that cratered because its 4-of got banned isn't a metagame trend.

## 1.4.0 — 2026-06-29

Local-first framing, and a baseline so a fresh install starts with something.

### Archetype baseline from mtgtop8
- New `build_mtgtop8_baseline.py`: fetches a format's current metagame from mtgtop8 (server-rendered, standard-library `urllib`, no browser) and writes two things into `MTG_DATA_DIR` — `archetype_refs.json` (a modal mainboard per deck label, so `classify_decks.py` has references on a fresh install) and `baselines/meta_baseline_mtgtop8_<format>.json` (the archetype share snapshot). Keyed by the deck-level label, not the umbrella, since that's the granularity that matches the archetype files.
- The modal-mainboard aggregation is reused from `classify_decks.build_ref_from_decks`, so card-name normalization stays identical across every reference builder (no third variant).
- `setup.py` gains step 6: after building the folders it offers to seed each selected format's baseline from mtgtop8. Skippable and offline-tolerant; a failed fetch degrades gracefully and never blocks setup.
- New `tests/test_mtgtop8_baseline.py` pins the parsers (decklist export, metagame share pairing, archetype deck rows) against static fixtures, no network.

### Docs
- README and SKILL.md reframed local-first and corrected: mtgtop8 is the live source that actually renders to a plain fetch; MTGO decklists and magic.gg results are JavaScript-rendered and return a loading shell, so their card-level data comes from the local scrape (or a JS-rendering browser), not a live fetch. The earlier "works live, no setup" wording oversold sources that don't render server-side.

## 1.3.0 — 2026-06-29

Audit follow-up: clears the pre-share blockers and the major/minor issues from the v1.2.0 review.

### Data correctness
- Win rate now counts a draw as neither a win nor a loss (excluded from the denominator), ignores byes, and only counts a decided game when the winner matches one of the two players. An unparseable winner is skipped, not silently logged as a draw. Applied consistently across `winrate_analysis.py`, `matchup_matrix.py` and `update_archetypes.py` through a new shared `mtg_stats.py`. (M2, M3)
- Matchup-matrix cells and the per-archetype tables now share one decided-games denominator, so the numbers agree inside a report. (M2)
- `fetch_mtgo.py`'s MTGGoldfish fallback URLs and filters are built from the chosen format, so a non-Standard run can no longer write Standard data. MTGO.com stays the primary source. (B3)

### Multi-format separation
- Every melee output file is tagged with the format slug (per-event and combined) and the rebuild glob is format-specific, so two formats can't cross-contaminate even in one folder. (B2)
- New `mtg_paths.py` resolves each format's data/output folder from the `mtg_workspace.json` manifest, so a fetch run by hand sorts into the right format folder, not only the generated runner. `setup.py`'s default workspace is now `MTG Skill`. (B2)

### Robustness
- `melee_scraper.py` forces UTF-8 on stdout, so an accented deck or player name no longer crashes a scrape on a default Windows console (it runs as a subprocess, so the crash was previously opaque). Same guard added to the four analysis scripts. (B1)
- `update_archetypes.py` creates its `Archetypes/` folder before scanning, so a fresh install no longer reports every deck as undocumented. (M1)
- `parse_date` matches the literal date patterns instead of mangling the format string; the DOM player-count parse strips the date column so a 4-digit year can't be read as a player count; `load_config` / `merge_event_store` log when they fall back instead of swallowing the error. (minors)

### Cleanup
- Removed the dead `--dump` block in `mtg_fetch.py` and the no-op `--headed` flag; fixed the `--weeks 8` hint to `--since`. (M4, minors)
- Generated `scrape.bat` / `scrape.sh` forward extra flags (`--since`, `--dry-run`) to BOTH fetchers, not just melee. (M5)
- `classify_decks.py` review parser no longer caps card names at 60 chars, and its ref builder normalizes double-faced names to match `build_refs_from_melee.py`. (minors)
- `mtgdecks_fetch.py` (a Cloudflare-blocked experiment) is excluded from the package and gitignored. (M6)

### Project hygiene
- Added `LICENSE` (MIT), `requirements.txt` (pins Playwright, notes Python 3.10+), and Scryfall + Wizards Fan Content Policy credits in the README and SKILL.md.
- `.gitignore` now excludes personal vault notes (`[C] *.md`), the deck-log and win-rate notes, the standings-only registry, and the workspace manifest, so they can't be committed to a public repo.
- Added a `tests/` pytest suite covering the win-rate counting rules (excluded from the installed skill).

## 1.2.0 — 2026-06-24

### Guided setup + per-format workspace

- New `setup.py` (and `setup.bat` for Windows): checks Python, offers to install Playwright + Chromium, lets you pick which formats to track, and builds a per-format folder tree (`<format>/scrapes` and `<format>/insights`) with a ready-to-run `scrape.bat`/`scrape.sh` in each. Writes a `mtg_workspace.json` manifest so Cowork knows where each format's data lives.
- New `MTG_DATA_DIR` environment variable: all scripts now read and write scraped data here, defaulting to the script folder so the existing flat workflow is unchanged. The generated scrape scripts set it per format, so formats no longer cross-contaminate a shared folder (fixes the combined-CSV mixing bug).
- `build_baseline.py`, `fetch_mtgo.py`, `mtg_fetch.py` now resolve `set_releases.json` / `mtg_config.json` from the data folder first, then the shipped copy — each format can carry its own.

### Fixes

- `update_archetypes.py` no longer hardcodes the set name. The meta snapshot title and filename come from `set_releases.json` (and `MTG_FORMAT`), so a set rotation no longer mislabels output.
- Analysis scripts (`winrate_analysis.py`, `matchup_matrix.py`, `update_archetypes.py`) now print a clear "no data — run the scraper first" message instead of writing empty or degenerate output, and create their output directory before writing.
- `build_refs_from_melee.py` imports Playwright lazily, so `--rebuild-only` and `--help` work without it installed.
- `package.py` rewritten to exclude logs, scraped data, and all loose `.md` notes (keeps only `SKILL.md`), and to print a leak check. Stops personal vault notes and run logs from shipping in the public `.skill`. `mtgdecks_fetch.py` (Cloudflare-blocked orphan) and the scraped-event registry are no longer packaged.

---

## 1.1.0 — 2026-06-13

### Format config

- New `mtg_config.json` — set `format` (default `Standard`) and `weeks_window` (default `8`) once; both `mtg_fetch.py` and `fetch_mtgo.py` read it automatically
- `--format` flag added to both scripts; overrides config for a single run
- `mtg_fetch.py`: `find_tournaments`, `get_window_start`, and `_try_ui_filters` all accept the format parameter; non-Standard formats use `weeks_window` instead of `set_releases.json` for the search window
- `mtg_fetch.py`: passes `MTG_FORMAT` env var to the `melee_scraper.py` subprocess
- `fetch_mtgo.py`: builds `MTGO_DECKLISTS_URL` dynamically from the resolved format; non-Standard output files use a `mtgo_{format}_` prefix so multiple formats can coexist in the same folder
- `melee_scraper.py`: reads `MTG_FORMAT` env var; writes `melee_{format}_all_pairings.csv` / `_standings.csv` for non-Standard (Standard keeps original filenames)

---

## 1.0.0 — 2026-06-13

First public release.

### Skill
- Full Standard meta analysis: melee.gg, MTGO Challenges, 5-0 dumps, magic.gg, MTGGoldfish
- Two-layer shift analysis: intra-set drift (recent vs earlier this set) and cross-set shift (current set vs prior baseline)
- Interactive matchup matrix widget (PapaParse, client-side CSV)
- Coverage-style card commentary: role, replacement, synergy, why now, fail case
- Scryfall card verification hard rule — every card check before it's mentioned
- Set-release anchoring via `set_releases.json`

### Scripts
- `mtg_fetch.py` — finds and scrapes Standard tournaments on melee.gg since latest set release
- `melee_scraper.py` — scrapes round pairings and standings for specific tournament IDs
- `fetch_mtgo.py` — pulls MTGO Standard results (Challenges + 5-0 dumps) from mtgo.com
- `build_baseline.py` — appends a meta snapshot to the current set baseline JSON
- `matchup_matrix.py` — builds matchup win-rate tables from pairings CSV
- `winrate_analysis.py` — per-archetype win rates and head-to-head across all scraped data
- `update_archetypes.py` — writes archetype markdown files with matchup sections
- `classify_decks.py` — classifies MTGO decklists against archetype references
- `build_refs_from_melee.py` — builds archetype reference card lists from melee deck URLs
- `analyze_weekend.py` — weekend-focused trend summary

### Portability
- All vault-specific paths removed from scripts
- Output directory defaults to script folder; override with `MTG_OUTPUT_DIR` env var
