"""
The one pool: every result and every published list for a format, dated, named and filtered the same way for whoever asks.

    results     melee.gg pairings (paper), and MTGO events that publish their field: who won, who lost, on what
    lists       MTGO, mtgtop8 and melee.gg decklists

The Format page, Matchup Lab and deck-sim all read this. Until 4.0.0 the page and the lab each read the files their own
way and named the same lists differently: 13 of the 28 Standard decks on the page weren't in the lab under any name.

Three kinds of result, told apart because they can support different claims:

    a melee.gg event                 every pairing. Counts for shares, records and matchups.
    a whole MTGO event               90% or more of its players' lists are published, each with a match record. Counts for
                                     shares and records. Its top 8 bracket also counts for matchups.
    the top 32 of a larger one       the players who did worst are missing, so a record there flatters every deck. Only its
                                     top 8 bracket counts, where each match has a winner and a loser both on file.
"""

import bisect
import collections
import csv
import datetime as dt
import functools
import glob
import itertools
import json
import os
import re
from typing import NamedTuple

from mtg_data.classify import card_rules, colours
from mtg_data.core import cardnames, left_out, store
from mtg_data.core import era as mtg_era
from mtg_data.core import events as event_index
from mtg_data.core.paths import CONFIG_DIR
from mtg_data.core.stats import classify_row, naming, normalize, only_colours, spelling

LIKE = 0.75  # share of a list's nonbasic cards another must have before the two can be the same deck
LIKE_OF, LIKE_AGREE = 5, 0.6  # look at this many of the closest lists, and need this share of them on one name
SURE_OF = 4  # this many of those few on one name makes it a name; fewer makes it a guess, and the page says so
SAME = 90  # %: two names whose lists share this many cards are one deck, and are counted as one
TELLS = 0.5  # and so are two alike ones that no card separates: none is played by this much more of one than of the other
LIKE_MOST = 0.35  # when those few disagree: the share of every list that close that one name needs
BASICS = {"Plains", "Island", "Swamp", "Mountain", "Forest", "Wastes"}
RECENT = 14  # days: "now", as against everything since the window opened
ENOUGH = 100  # lists on each side of that line before a share, or a move in one, is worth showing
ENOUGH_PLAYERS = 300  # or players: under this the published lists say it better, though they lean to the winners
WHOLE = 0.9  # an MTGO event with at least this share of its players' lists up is read as the whole field

# An event's level, by its name first and then its size.
PRO = re.compile(r"world championship|pro tour|arena championship|players tour", re.I)
MAJOR = re.compile(r"spotlight|regional championship(?! qualif)|nationals?\b|\bopen\b|grand prix|聚光灯|european championship", re.I)  # fmt: skip
PAPER_NEEDS = ("event_quarantine_{fmt}.json", "melee_events_{fmt}.json", "archetype_refs.json", "archetype_overrides.json",
               "melee_deck_cache.json")  # fmt: skip
SOURCES = ("all", "paper", "top", "mtgo")  # what a reader can ask for; top: pro and major paper events


class Decklist(NamedTuple):
    """One published list. name is None until something names it; site: mtgo, mtgtop8 or melee."""

    name: str | None
    date: str
    event: str
    place: str
    player: str
    url: str
    main: dict
    side: dict
    site: str = "mtgo"
    event_url: str = ""
    of: int | None = None  # how many played the event
    likeness: bool = False  # named after the closest named list rather than by an editor, an organizer or the classifier
    sure: bool = True  # by likeness, SURE_OF of the closest LIKE_OF agreed; otherwise the name is a best guess
    votes: tuple = ()  # what those few are called
    ours: bool = False  # the classifier's name: read from the cards, so it's no check on a name read from the cards


class Pool(NamedTuple):
    matches: list  # (event id, date, player, deck, player, deck, how): how is p1, p2, draw or mirror
    bracket: list  # the same, from whole MTGO events: for matchups only, their records already count these
    records: list  # (event id, player, deck, wins, losses): whole MTGO events
    entries: dict  # (event id, player) -> dict(deck, date, url, main, side, rank, record): fields known in full
    events: dict  # event id -> dict(id, name, date, players, matches, level, url, whole)
    lists: list  # [Decklist], every list that isn't a second copy of one
    notes: collections.Counter  # events left out, by reason
    undated: list  # melee.gg events on disk with no date
    source: str  # which of SOURCES the results are from
    alike: int  # lists named by likeness
    agrees: tuple | None  # that method on the lists other people named: % it gives the same name, and % it names at all
    working: dict = {}  # names this module gave: name -> dict(was, plays). was: the name it was filed under, or None
    rules: card_rules.Rules | None = None  # what's been settled about which deck is which
    eras: tuple = ()  # the dates each era starts on
    cards: dict = {}  # what the format's cards are, where that's on file
    merged: dict = {}  # name -> the name it's counted under, because the two are one deck by their cards


def level_of(name, players):
    if PRO.search(name or ""):
        return "pro"
    if MAJOR.search(name or "") or (players or 0) >= 200:
        return "major"
    return "event"


@functools.cache
def front(card):
    """A card by its front face: MTGO prints "A // B" where melee.gg may print "A"."""
    return card.split(" // ")[0].strip()


def _named(data_dir, fmt, early, late, eras, commander):
    """Every paper result and published list from early to late, each under its deck's name, before a window is cut from them.
    It's where nearly all the time goes, and it's the same for every window in an era."""
    attrs = {} if commander else _attributes(data_dir, fmt)
    matches, entries, events, notes, undated = _melee(data_dir, fmt, early, late, attrs)
    cache = _read(os.path.join(data_dir, "melee_deck_cache.json"), {}, notes)
    for (tid, who), e in entries.items():
        e["deck"] = e.pop("decks").most_common(1)[0][0] if e["decks"] else None  # the name most of their rounds carry
        got = cache.get(e["url"]) or {}
        e["main"], e["side"] = cardnames.board(got.get("mainboard")), cardnames.board(got.get("sideboard"))
        e["event"], e["player"] = events[tid]["name"], who
    rules = card_rules.Rules(data_dir)
    published = _published_lists(data_dir, early, late, commander, notes, rules)
    paper = [
        Decklist(e["deck"], e["date"], e["event"], str(e.get("rank") or ""), who, e["url"], e["main"], e["side"], "melee",
                 events[tid]["url"] if tid in events else "")
        for (tid, who), e in entries.items() if e["main"]
    ]  # fmt: skip
    lists, agrees, working, merged = _one_name_a_card(published + paper, entries), None, {}, {}
    if not commander:
        more = _named_elsewhere(data_dir, early, late, notes, rules)
        before = lists
        lists, _named, agrees = by_likeness(lists, eras, more, rules, attrs)
        # A paper deck its organizer only gave colours is what its cards say, and so is its record. In Premodern melee.gg
        # calls Goblins "Mono-Red" and Stiflenought "Mono-Blue": 92% of the matches on 2026-12-31 had a side like that.
        vague = {x.url.lower(): x.name for was, x in zip(before, lists, strict=True)
                 if x.site == "melee" and x.url and was.name and x.name != was.name}  # fmt: skip
        matches = _renamed(vague, matches, entries)
        lists, working = _working_names(lists, eras, attrs)
        lists, apart, matches = _named_apart(lists, eras, attrs, rules, more, _ruled(data_dir), matches, entries)
        working = {**working, **apart}
        lists, matches, merged = _merged(lists, eras, rules, more, matches, entries)
        lists, matches = _refiled(lists, eras, rules, attrs, _ruled(data_dir), matches, entries)
    return Pool(_mirrors(matches), [], [], entries, events, lists, notes, undated, "all", 0, agrees, working, rules, tuple(eras), attrs, merged)


def load(data_dir, fmt, since, until=None, source="all", memo=None):
    """The pool from since (YYYY-MM-DD) up to but not including until. source is one of SOURCES and says whose results to
    read; the lists are always everyone's. memo: a dict to keep the named lists in between calls, for a reader who asks for one
    window after another. It's the caller's to throw away when the files change."""
    commander = is_commander(fmt)
    # A list is named after the ones built from the same cards: its own era's, whatever window was asked for. With the
    # window's lists alone, a deck's MTGO record changed when a reader widened the window, because its lists' names did.
    mtg_era.DATA_DIR = data_dir  # a data folder can know of sets the shipped list doesn't
    eras = [] if commander else mtg_era.boundaries(fmt)
    early = max((d for d in eras if since and d <= since), default=since)
    late = min((d for d in eras if until and d >= until), default=until)
    memo, key = {} if memo is None else memo, (data_dir, fmt, early, late)
    if key not in memo:
        with naming(fmt):
            memo[key] = _named(data_dir, fmt, early, late, eras, commander)
    kept = memo[key]
    matches, events, notes = list(kept.matches), dict(kept.events), kept.notes.copy()
    entries, lists = {k: dict(e) for k, e in kept.entries.items()}, kept.lists
    outside = {t for t, e in events.items() if not _within(e["date"], since, until)}
    if outside:
        notes["outside the window"] += len(outside)
        events = {t: e for t, e in events.items() if t not in outside}
        entries = {k: e for k, e in entries.items() if k[0] not in outside}
        matches = [m for m in matches if m[0] not in outside]
    if "never validated" in notes:
        notes["never validated"] = len(events)
    lists = [x for x in lists if _within(x.date, since, until)]
    alike = sum(x.likeness for x in lists)
    records, bracket = [], []
    if source in ("all", "mtgo"):
        _mtgo(data_dir, since, until, lists, matches, bracket, records, entries, events)
    if source != "all":
        keep = {
            "paper": lambda lv: lv != "mtgo",
            "mtgo": lambda lv: lv == "mtgo",
            "top": lambda lv: lv in ("pro", "major"),
        }[source]
        gone = {t for t, e in events.items() if not keep(e["level"])}
        if gone:
            notes["not asked for"] += len(gone)
        events = {t: e for t, e in events.items() if t not in gone}
        entries = {k: e for k, e in entries.items() if k[0] not in gone}
        matches = [m for m in matches if m[0] not in gone]
    return _one_name_each(kept._replace(matches=matches, bracket=bracket, records=records, entries=entries, events=events, lists=lists,
                                        notes=notes, source=source, alike=alike))  # fmt: skip


def now(pool):
    """What's been played in the last two weeks: {since, n, before, of, share: {deck: %}, was: the same for the weeks before, or None}.
    Of players if enough whole fields are that recent, else of published lists; None when there aren't enough of those. The first weeks of a
    set can hold most of its results: on 2026-12-23 the top deck by share of paper players was one the World Championship
    had been full of six weeks earlier, and 0.6% of that fortnight's lists."""
    rows = {"players": [(e["date"], e["deck"]) for e in pool.entries.values() if e["deck"]],
            "lists": [(x.date, x.name) for x in countable(pool.lists) if x.name and x.site != "melee"
                      and pool.source in ("all", "mtgo")]}  # fmt: skip
    newest = max((d for got in rows.values() for d, _n in got), default=None)
    if newest is None:
        return None
    since = (dt.date.fromisoformat(newest) - dt.timedelta(days=RECENT - 1)).isoformat()
    for of, got in rows.items():
        late, early = (collections.Counter(n for d, n in got if (d >= since) is side) for side in (True, False))
        n, before = sum(late.values()), sum(early.values())
        if n >= (ENOUGH_PLAYERS if of == "players" else ENOUGH):
            return dict(since=since, n=n, before=before, of=of, share={d: 100 * k / n for d, k in late.items()},
                        was={d: 100 * k / before for d, k in early.items()} if before >= ENOUGH else None)  # fmt: skip
    return None


def one_spelling(names):
    """{name: the commonest way its letters are written}, so Mono Green Combo and Mono-Green Combo are one deck."""
    by = collections.defaultdict(collections.Counter)
    for n, k in names.items():
        by[spelling(n)][n] += k
    return {n: max(by[spelling(n)].items(), key=lambda kv: (kv[1], kv[0]))[0] for n in names}


def _one_name_each(pool):
    """The same pool with every deck under one spelling, wherever it's named."""
    names = collections.Counter(e["deck"] for e in pool.entries.values())
    names.update(x.name for x in pool.lists)
    for m in pool.matches + pool.bracket:
        names.update((m[3], m[5]))
    names.pop(None, None)
    settled = pool.rules.one_name if pool.rules else lambda n: n
    one = {n: settled(new) for n, new in one_spelling(names).items() if n != settled(new)}
    if not one:
        return pool
    for e in pool.entries.values():
        e["deck"] = one.get(e["deck"], e["deck"])

    def fix(rows):
        return _mirrors([(*m[:3], one.get(m[3], m[3]), m[4], one.get(m[5], m[5]), m[6]) for m in rows])

    return pool._replace(
        matches=fix(pool.matches), bracket=fix(pool.bracket), records=[(*r[:2], one.get(r[2], r[2]), *r[3:]) for r in pool.records],
        lists=[x._replace(name=one[x.name]) if x.name in one else x for x in pool.lists])  # fmt: skip


def one_deck(lists, rules=None, more=()):
    """{name: the one it's counted under} for names that are one deck: their lists are as alike as either one's own, and SAME
    the same cards or without a single card that tells them apart. A person who says they're two decks is right.

    melee.gg calls it Selesnya Michelangelo and mtgtop8 has come to call it Selesnya Aggro. While both were counted, 56 lists
    changed sides in one refresh on 2026-12-26 and took their records with them. The name kept is one from
    config/archetype_names.json before any other, then the one more people gave: neither moves with the next few lists."""
    by = collections.defaultdict(list)
    for x in lists:
        if x.name and x.main:
            by[x.name].append(x)
    given = collections.Counter(x.name for x in [*lists, *more] if x.name and not x.likeness)

    def rank(n):
        return n in known_names(), given[n], len(by[n]), n

    out = {}
    for q, a, b in lookalikes(lists):  # the closest first
        a, b = out.get(a, a), out.get(b, b)
        if a == b or rules and rules.differ(a, b) or q < SAME and _told_apart(by[a], by[b]) > TELLS:
            continue
        a, b = sorted((a, b), key=rank, reverse=True)
        out = {k: a if v == b else v for k, v in out.items()} | {b: a}
    return out


def _told_apart(a, b):
    """How far apart two decks are on the card that separates them best, as a share of lists playing it."""
    one, two = ({c: k / len(rows) for c, k in _everywhere(rows).items() if c not in BASICS} for rows in (a, b))
    return max((abs(one.get(c, 0) - two.get(c, 0)) for c in {*one, *two}), default=0)


@functools.cache
def known_names():
    with open(os.path.join(CONFIG_DIR, "archetype_names.json"), encoding="utf-8") as fh:
        return frozenset(json.load(fh)["names"])


def _merged(lists, eras, rules, more, matches, entries):
    """Two names for one deck (one_deck) brought under one, in the lists and the paper results. Each era by itself, and from
    all its lists: a deck's name can't depend on the window a reader asks for. Returns (lists, matches, {name: its new one})."""
    by = {}
    for when in {bisect.bisect_right(eras, x.date) for x in lists}:
        era = [[x for x in rows if bisect.bisect_right(eras, x.date) == when] for rows in (lists, more)]
        by[when] = one_deck(era[0], rules, era[1])
    if not any(by.values()):
        return lists, matches, {}

    def new(name, date):
        return by.get(bisect.bisect_right(eras, date), {}).get(name, name)

    for e in entries.values():
        e["deck"] = new(e["deck"], e["date"])
    def settle(x):  # two names for one deck split a vote that was never in doubt
        name = new(x.name, x.date)
        return x._replace(name=name, sure=x.sure or [new(v, x.date) for v in x.votes].count(name) >= SURE_OF)

    return ([settle(x) for x in lists],
            [(*m[:3], new(m[3], m[1]), m[4], new(m[5], m[1]), m[6]) for m in matches],
            {b: a for _when, same in sorted(by.items()) for b, a in same.items()})  # fmt: skip


STRAY, HOME = 0.55, 0.80  # of its cards: a list this unlike the rest of its deck and this like another one was filed wrong


def _refiled(lists, eras, rules, attrs, ruled, matches, entries):
    """A list that's under one deck's name and plays another's cards goes to the other. Names on paper events are typed by hand,
    one player at a time: on 2026-12-26 three players on Izzet Mission were down as Izzet Control, and three on Temur Prowess as
    Temur Aggro. builds.apart needs a group to see it, and one wrong name is no group. A person's ruling stands."""
    groups = collections.defaultdict(lambda: [0, collections.Counter()])
    cards = [tokens(x.main) if x.name and x.main and not only_colours(x.name) else None for x in lists]
    when = [bisect.bisect_right(eras, x.date) for x in lists]
    for x, c, w in zip(lists, cards, when, strict=True):
        if c:
            groups[w, x.name][0] += 1
            groups[w, x.name][1].update(c)

    def like(c, key, itself=0):
        n, seen = groups[key]
        return (sum(seen[t] for t in c) - itself * len(c)) / ((n - itself) * len(c)) if n > itself else 0

    out, new = [], {}
    for x, c, w in zip(lists, cards, when, strict=True):
        if c and x.url.lower() not in ruled and groups[w, x.name][0] >= 2 and like(c, (w, x.name), 1) <= STRAY:
            best = max(((like(c, k), k[1]) for k, (n, _seen) in groups.items() if k[0] == w and n >= 3 and k[1] != x.name), default=(0, None))
            fits = colours.fits(best[1], x.main, x.side, attrs) or not colours.fits(x.name, x.main, x.side, attrs) if best[1] else False
            if best[0] >= HOME and fits and rules.settle(best[1], x.main) == best[1]:
                x = x._replace(name=best[1])
                if x.site == "melee" and x.url:
                    new[x.url.lower()] = best[1]
        out.append(x)
    return out, _renamed(new, matches, entries)


def _renamed(new, matches, entries):
    """The paper results with {a list's address: its deck} applied, in entries in place and in the matches returned."""
    if not new:
        return matches
    now = {}
    for k, e in entries.items():
        if (e["url"] or "").lower() in new:
            now[k] = e["deck"] = new[e["url"].lower()]
    return [(*m[:3], now.get((m[0], m[2]), m[3]), m[4], now.get((m[0], m[4]), m[5]), m[6]) for m in matches]


def _mirrors(matches):
    return [(*m[:6], "mirror") if m[3] == m[5] else m for m in matches]


def _within(date, since, until):
    return (not since or date >= since) and (not until or date < until)


def field(pool, floor=60):
    """(Counter of decks, "players" or "lists"): what share is a share of. Players, wherever enough fields are known in
    full; otherwise published lists, which are mostly winners."""
    decks = collections.Counter(e["deck"] for e in pool.entries.values() if e["deck"])
    if sum(decks.values()) >= floor:
        return decks, "players"
    return collections.Counter(x.name for x in countable(pool.lists) if x.name and x.site != "melee"), "lists"


def league(x):
    """Is a list from MTGO's 5-0 leagues? They have no standings: a place there is a line on a page. A shop's weekly league is
    an event like any other."""
    name = x.event.lower()
    return "league" in name if x.site == "mtgo" else x.site == "mtgtop8" and name.startswith("mtgo") and "league" in name


def countable(lists):
    """The lists a share can be a share of. MTGO picks which 5-0 league lists it prints, so that they differ, and how often
    a deck turns up among them says little: they're left out wherever there are enough others."""
    rest = [x for x in lists if not league(x)]
    return rest if len(rest) >= ENOUGH else lists


def _one_name_a_card(lists, entries):
    """The lists, and the paper players' in entries, with each card under one name (cardnames.one_accent)."""
    names = {c for x in lists for b in (x.main, x.side) for c in b}
    real = cardnames.one_accent(names)
    if not real:
        return lists

    def fix(board):
        if board.keys().isdisjoint(real):
            return board
        out = {}
        for c, k in board.items():
            out[real.get(c, c)] = out.get(real.get(c, c), 0) + k
        return out

    for e in entries.values():
        e["main"], e["side"] = fix(e["main"]), fix(e["side"])
    return [x._replace(main=fix(x.main), side=fix(x.side)) for x in lists]


# ------------------------------------------------------------------------------------------------- melee.gg


def is_commander(fmt):
    from mtg_data.sim import formats

    return bool((formats.profile(fmt) or {}).get("commander"))


def _read(path, default, notes):
    """The JSON at path. A file that's there and won't open, or holds something else, is counted in notes: it isn't the
    same as no file."""
    try:
        got = store.read(path, default)
    except store.Unreadable:
        got = None
    if not isinstance(got, type(default)):
        notes[f"unreadable: {os.path.basename(path)}"] = 1
        return default
    return got


def _number(x):
    return int(x) if str(x or "").isdigit() else None


def _read_csv(path, notes):
    try:
        with open(path, newline="", encoding="utf-8") as fh:
            return list(csv.DictReader(fh))
    except (OSError, ValueError, csv.Error):
        notes[f"unreadable: {os.path.basename(path)}"] = 1
        return None


def _melee(data_dir, fmt, since, until, attrs=None):
    """The melee.gg half: (matches, entries, events, notes, undated). Reads the per-event files with the validator's
    verdicts, and takes an event ruled out only for its date when the window asked for covers that date."""
    from mtg_data.classify import deck_labels
    from mtg_data.quality import combine_events as ce

    # Which events belong, when they were played and what their decks are called: without any one of these a paper record
    # is a guess, so none is given, and the reader is told which file it was.
    notes = collections.Counter()
    for name in PAPER_NEEDS:
        _read(os.path.join(data_dir, name.format(fmt=fmt.lower())), {}, notes)
    if notes:
        notes["no paper"] = 1
        return [], {}, {}, notes, []
    verdicts, vpath = ce.load_verdicts(data_dir, fmt)
    index, left = event_index.load(data_dir, fmt), left_out.load(data_dir)
    files = {t: p for t, p, _q in ce._event_files(data_dir, fmt, "pairings")}
    tables = {t: p for t, p, _q in ce._event_files(data_dir, fmt, "standings")}
    matches, entries, events, undated = [], {}, {}, []
    if not files:
        return matches, entries, events, notes, undated
    resolver = deck_labels.Resolver(data_dir)
    resolver.attrs = attrs or {}
    for tid, path in files.items():
        if tid.lower() in left:
            continue
        v = verdicts.get(tid) or {}
        if v.get("verdict") in ce.DROP_VERDICTS and not v.get("by_date"):
            notes["ruled out by the validator"] += 1
            continue
        facts = index.get(tid, {})
        date = facts.get("date")
        if not date:
            undated.append(tid)
            continue
        if not _within(date, since, until):
            notes["outside the window"] += 1
            continue
        rows = _read_csv(path, notes)
        if rows is None:
            continue
        rows = [r for r in rows if ce._keep_row(r, "pairings", v)]
        name = facts.get("name") or (rows[0].get("tournament_name") if rows else "") or tid
        rows, _stats = deck_labels.resolve_pairing_decks(rows, resolver=resolver, date=date)
        played = 0
        for r in rows:
            for side in ("player1", "player2"):
                who, deck = (r.get(side) or "").strip(), (r.get(f"{side}_deck") or "").strip()
                if who and who.lower() not in ("bye", "-bye-"):
                    e = entries.setdefault((tid, who), dict(decks=collections.Counter(), date=date, url=""))
                    if deck:
                        e["decks"][normalize(deck)] += 1
                    e["url"] = e["url"] or (r.get(f"{side}_deck_url") or "").strip()
            c = classify_row(r)
            if c:
                played += 1
                how = _who_won(r) if c[2] == "mirror" else c[2]  # it may not be one, once the names are settled
                matches.append((tid, date, r["player1"].strip(), c[0], r["player2"].strip(), c[1], how))
        events[tid] = dict(id=tid, name=name, date=date, players=facts.get("players"), matches=played,
                           level=level_of(name, facts.get("players")), whole=True,
                           url=f"https://melee.gg/Tournament/View/{tid}")  # fmt: skip
        if tid in tables:
            _finishes(_read_csv(tables[tid], notes) or [], tid, entries)
    if not vpath:
        notes["never validated"] = len(events)
    return matches, entries, events, notes, undated


def _who_won(row):
    winner = (row.get("winner") or "").strip()
    return "p1" if winner == row["player1"].strip() else "p2" if winner == row["player2"].strip() else "draw"


def _finishes(rows, tid, entries):
    """Each player's final rank, from the last round that ranks everyone."""
    order = {"quarterfinals": 1001, "semifinals": 1002, "finals": 1003}

    def key(name):
        m = re.search(r"\d+", name)
        return order.get(name.strip().lower(), int(m.group()) if m else 0)

    last = max((r.get("round") or "" for r in rows), key=key, default=None)
    for r in rows:
        if (r.get("round") or "") == last and (r.get("rank") or "").isdigit():
            e = entries.get((tid, (r.get("player") or "").strip()))
            if e is not None:
                e["rank"] = int(r["rank"])
                e["record"] = r.get("match_record") or ""


# ------------------------------------------------------------------------------------------------- published lists


def _spelled(text):
    """A name as it's spelled. mtgtop8 writes its pages in Windows-1252 and says they're ISO-8859-1, so until 4.2.0 Lukáš was
    stored with a control character for the š."""
    return re.sub("[\x80-\x9f]", lambda m: m.group().encode("latin-1").decode("cp1252", "ignore"), text or "")


def _copies(events):
    """{an mtgtop8 page: (site, address) of the event it's another page for}, from [(site, event)]. Nine in ten of its players
    are in the other one, and most of them with the same cards: the same few people can play a league and a Challenge on one day.
    mtgtop8 copies MTGO's events by hand and sometimes does one twice. A 48-player Challenge had two pages, and on one of them
    the player who came fifth was first."""
    days, out = collections.defaultdict(list), {}
    for site, ev in events:
        who = {_spelled(d.get("player")).strip().lower(): d.get("mainboard") or {} for d in ev.get("decks", [])}
        who.pop("", None)
        days[ev["date"]].append((site, ev.get("url") or "", ev.get("players"), who))
    for rows in days.values():
        for site, url, players, who in rows:
            if site != "mtgtop8" or len(who) < 3:
                continue
            same = [(len(who.keys() & theirs.keys()), n == players, s, u, theirs) for s, u, n, theirs in rows
                    if s == "mtgo" or s == site and n == players and len(theirs) == len(who) and _page(u) > _page(url)]  # fmt: skip
            same = [x for x in same if x[0] >= 0.9 * len(who) and 2 * sum(_alike(who[p], x[4][p]) for p in who.keys() & x[4].keys()) >= x[0]]
            if same:  # MTGO's own page before a second one of mtgtop8's, and of those the newest is the correction
                _n, _players, s, u, _who = max(same, key=lambda x: (x[2] == "mtgo", *x[:2], _page(x[3]), x[3]))
                out[url] = (s, u)
    return out


def _alike(a, b):
    """Are two maindecks one list? Within a card or two, since one site types Kíli and the other Kili."""
    a, b = (tokens({cardnames.plain(c): k for c, k in x.items()}) for x in (a, b))
    return not a or not b or len(a & b) >= 0.95 * max(len(a), len(b))


def _page(url):
    m = re.search(r"e=(\d+)", url)
    return int(m.group(1)) if m else 0


def _published_lists(data_dir, since, until, commander, notes, rules=None):
    """MTGO's and mtgtop8's lists, one row each. mtgtop8 first: its editors name every deck, and it carries many of the
    MTGO events too. One player's list on one day at both sites is one list, under whichever name is better."""
    classes, ruled = _trusted_classes(data_dir, notes)
    by_hand = _by_hand(data_dir)
    rules = rules or card_rules.Rules()
    out, seen, top8 = [], set(), collections.defaultdict(list)
    paths = [("mtgtop8", p) for p in sorted(glob.glob(os.path.join(data_dir, "mtgtop8_*_events.json")))]
    paths += [("mtgo", p) for p in sorted(glob.glob(os.path.join(data_dir, "mtgo_*latest.json")))]
    events = [(site, ev) for site, path in paths for ev in _read(path, [], notes)
              if re.fullmatch(r"\d{4}-\d\d-\d\d", ev.get("date") or "") and _within(ev["date"], since, until)]  # fmt: skip
    copies = _copies(events)
    left = left_out.load(data_dir)
    if left:  # and mtgtop8's copy of an MTGO event goes with it, or it'd come back in under the other site's name
        events = [(site, ev) for site, ev in events if not {(ev.get("url") or "").lower(), copies.get(ev.get("url") or "", ("", ""))[1].lower()} & left.keys()]
    for site, ev in events:
        date = ev["date"]
        if site == "mtgtop8" and copies.get(ev.get("url") or "", ("",))[0] == "mtgtop8":
            continue
        for d in map(cardnames.deck, ev.get("decks", [])):
            url = d.get("url") or f"{ev.get('url')}&d={d.get('d_id')}"
            # A player with two 5-0s in one league has two lists at one address: the same list twice is one, and a
            # different one is another.
            this = (url.lower(), frozenset((d.get("mainboard") or {}).items()))
            if this in seen:
                continue
            seen.add(this)
            ours = False
            if commander:
                cmds = d.get("commanders") or []
                name = " + ".join(sorted(cmds)) if cmds else None  # partners come in either order
            else:
                key = f"{ev.get('url')};{d.get('url')}".lower()
                name = classes.get(key)
                ours = bool(name) and key not in ruled
                if not name:  # mtgtop8 calls it a label
                    name = next((n for n in (d.get("label"), d.get("deck")) if (n or "").lower() not in ("", "unknown")), None)
                if name and key not in ruled:  # a person's word on one list is the last one
                    name = rules.settle(normalize(name), d.get("mainboard"))
                if url.lower() in by_hand:
                    name, ours = by_hand[url.lower()], False
            x = Decklist(name, date, _spelled(ev.get("name")), str(d.get("place") or d.get("rank") or ""),
                         _spelled(d.get("player")), url, d.get("mainboard") or {}, d.get("sideboard") or {}, site,
                         ev.get("url") or "", _number(ev.get("players")), ours=ours)  # fmt: skip
            pilot = (date, x.player.strip().lower())
            if site == "mtgtop8":
                if pilot[1]:
                    top8[pilot].append(len(out))
            else:  # the MTGO copy stays: it has the record. mtgtop8's name serves when ours is missing.
                i = _twin(x, top8.get(pilot, ()), out)
                if i is not None:
                    twin = out[i]
                    out[i] = None
                    top8[pilot].remove(i)
                    x = x._replace(name=x.name or twin.name, main=x.main or twin.main, side=x.side or twin.side)
            out.append(x)
    return [x for x in out if x is not None and (x.site == "mtgo" or x.event_url not in copies)]


def _twin(x, those, out):
    """Which of a pilot's mtgtop8 lists from that day is this MTGO one, or None. The cards say: someone who plays a league
    and a Challenge on one day has two lists, and until 4.2.0 the league's took the Challenge's twin and it counted twice."""
    return next((i for i in those if _alike(x.main, out[i].main)), None)


def _named_elsewhere(data_dir, since, until, notes, rules):
    """[Decklist] from mtgtop8's archetype pages (ingest/fetch_named_lists.py): up to 20 recent lists for each deck, named by
    its editors. They're here to name other lists by. They don't count toward any share: 20 of everything says nothing
    about how much of anything there is."""
    out = []
    for path in sorted(glob.glob(os.path.join(data_dir, "mtgtop8_*_named.json"))):
        for d in _read(path, {}, notes).get("lists", {}).values():
            if _within(d.get("date") or "", since, until) and d.get("mainboard") and (d.get("label") or ""):
                main = cardnames.board(d["mainboard"])
                name = rules.settle(normalize(d["label"]), main)
                out.append(Decklist(name, d["date"], d.get("event") or "", "", d.get("player") or "", "", main, {}, "mtgtop8"))
    return out


def _attributes(data_dir, fmt):
    from mtg_data.ingest import build_card_pool  # here: it fetches, and nothing else in this module does

    return build_card_pool.load_attributes(fmt, data_dir)


def _trusted_classes(data_dir, notes):
    """({"event url;deck url": name}, the ones a person named): the classifier's confident names and a person's. When the references know which era they were built
    in, a name resting on an older one is left out: a short list from last season explains almost anything."""
    classes = _read(os.path.join(data_dir, "mtgo_classifications.json"), {}, notes)
    refs = _read(os.path.join(data_dir, "archetype_refs.json"), {}, notes).get("archetypes", {})
    newest = max((r.get("era") or "" for r in refs.values() if isinstance(r, dict)), default="")
    out, ruled = {}, set()
    for key, c in classes.items():
        if c.get("status") == "human-override":
            out[key.lower()] = c["archetype"]
            ruled.add(key.lower())
        elif c.get("status") == "confident":
            ref = refs.get(c.get("archetype")) or {}
            if not newest or ref.get("pinned") or (ref.get("era") or "") >= newest:
                out[key.lower()] = c["archetype"]
    return out, ruled


def _by_hand(data_dir):
    """{a list's address: the name a person gave that one list}"""
    got = _read(os.path.join(data_dir, "archetype_overrides.json"), {}, collections.Counter()).get("overrides", {})
    return {u.lower(): r["archetype"] for u, r in got.items() if isinstance(r, dict) and r.get("archetype")}


def _ruled(data_dir):
    """The addresses of the lists a person has named one by one."""
    return _by_hand(data_dir).keys() | {k.rpartition(";")[2] for k in _trusted_classes(data_dir, collections.Counter())[1]}


def tokens(main):
    """A list as a set of single cards, basics left out: the overlap of two is the cards they share, copies counted."""
    return frozenset((front(card), i) for card, k in (main or {}).items() if card not in BASICS for i in range(int(k)))


def _closest(cards, pilot, known):
    """The name most of the closest known lists carry, or None. See _vote."""
    return _vote(cards, pilot, known)[0]


def _vote(cards, pilot, known, could=None):
    """(the name most of the closest known lists carry or None, whether that's more than a guess, their names). The pilot's own other
    lists don't vote, and neither do decks of a colour this one doesn't play: could is the colours it does. Where the sites
    call one deck two or three things the closest few split, and the name most of all the lists this close go by is taken."""
    if not cards:
        return None, False, ()
    near, size, least = [], len(cards), LIKE * len(cards)
    fits = {n for n in {k[0] for k in known} if colours.claimed(n) <= set(could)} if could else None
    for n, c, p in known:
        if p == pilot or len(c) < least or (fits is not None and n not in fits):  # too short to share enough of its cards
            continue
        q = len(cards & c) / max(size, len(c))
        if q >= LIKE:
            near.append((q, n))
    near.sort(reverse=True)
    votes, few = collections.Counter(), tuple(n for _q, n in near[:LIKE_OF])
    for q, n in near[: len(few)]:
        votes[n] += q
    if not votes:
        return None, False, ()
    name, top = min(votes.items(), key=lambda kv: (-kv[1], kv[0]))
    if top >= LIKE_AGREE * sum(votes.values()):
        return name, few.count(name) >= SURE_OF, few
    votes = collections.Counter(n for _q, n in near)
    name, top = min(votes.items(), key=lambda kv: (-kv[1], kv[0]))
    return (name if top >= LIKE_MOST * sum(votes.values()) else None), False, few


def by_likeness(lists, eras=(), more=(), rules=None, attrs=None):
    """Name the lists nobody named, or named by colours only, after the closest named list of the same era. eras: the
    dates each one starts on.

    MTGO publishes no deck names, and six weeks into Star Trek the classifier's references knew 1 list in 4. A list that
    shares three quarters of its cards with one an editor or an organizer named is that deck. more: lists that vote and
    aren't in the pool. Returns (lists, how many were named here, and (how often the same method agrees with a name an editor,
    an organizer or a person gave, how often it gives one at all), in %). Until 4.2.0 the check counted the classifier's own
    names, which are read from the cards too: 98% was the tool agreeing with itself, and with people it was 94%."""
    rules = rules or card_rules.Rules()
    known, seen, theirs = collections.defaultdict(list), set(), []  # era -> [(name, cards, pilot)]
    for i, x in enumerate([*lists, *more]):
        if x.name and x.main and not only_colours(x.name) and colours.fits(x.name, x.main, x.side, attrs):
            when, cards, pilot = bisect.bisect_right(eras, x.date), tokens(x.main), x.player.strip().lower()
            if i >= len(lists) and (when, cards, pilot) in seen:  # a list that's in the pool has its vote already
                continue
            seen.add((when, cards, pilot))
            known[when].append((x.name, cards, pilot))
            if not x.ours:
                theirs.append((when, *known[when][-1]))
    out, named = [], 0
    for x in lists:
        if x.name and not only_colours(x.name):
            out.append(x)
            continue
        could = colours.played(x.main, x.side, attrs or {})
        got, sure, votes = _vote(tokens(x.main), x.player.strip().lower(), known[bisect.bisect_right(eras, x.date)], could)
        got = rules.settle(got, x.main) or rules.unnamed(x.main)
        named += bool(got)
        out.append(x._replace(name=got, likeness=True, sure=sure, votes=votes) if got else x)
    if not named:
        return lists, 0, None
    tried = [(n, _closest(c, p, known[when])) for when, n, c, p in theirs]
    gave = [(n, g) for n, g in tried if g]
    return out, named, (round(100 * sum(n == g for n, g in gave) / len(gave)), round(100 * len(gave) / len(tried))) if gave else None


NEW_LISTS, NEW_PILOTS, NEW_LIKE = 3, 2, 0.6  # lists and pilots before a deck nobody has named is one, and how alike they are


def _working_names(lists, eras, attrs):
    """Name the decks no site has a name for, after their colours and a card the rest of the field doesn't play: a group of
    alike lists from more than one pilot is a deck, whether or not anybody has christened it. Returns (lists, {name:
    dict(was=None, plays=[the cards that make it])}). Without card data there's no telling a colour or a land, so nothing is
    named."""
    if not attrs:
        return lists, {}
    groups = []  # [era, the first list's cards, [index]]
    for i, x in enumerate(lists):
        cards, when = tokens(x.main), bisect.bisect_right(eras, x.date)
        if cards and (not x.name or only_colours(x.name)):  # a list of nothing but basics has none
            near = max((g for g in groups if g[0] == when), key=lambda g: len(cards & g[1]) / max(len(cards), len(g[1])), default=None)
            if near and len(cards & near[1]) >= NEW_LIKE * max(len(cards), len(near[1])):
                near[2].append(i)
            else:
                groups.append((when, cards, [i]))
    out, made = list(lists), {}
    everywhere = _everywhere(lists)
    for _when, _cards, rows in groups:
        those = [lists[i] for i in rows]
        if len(those) < NEW_LISTS or len({x.player.strip().lower() for x in those}) < NEW_PILOTS:
            continue
        cards = _its_own(those, everywhere, attrs)
        if not cards:
            continue
        name = working_name(those, lists, attrs, cards[:1])
        made.setdefault(name, dict(was=None, plays=_its_own(those, everywhere, attrs, 0.9)[:2] or cards[:1]))
        for i in rows:
            out[i] = out[i]._replace(name=name, likeness=True, sure=False)
    return out, made


def _everywhere(lists):
    return collections.Counter(front(c) for x in lists for c in x.main)


def _its_own(those, everywhere, attrs, most=0.7):
    """The spells this many of these lists play, the ones the rest of the field plays least first."""
    here = collections.Counter(front(c) for x in those for c in x.main)
    spells = [c for c, k in here.items() if k >= most * len(those) and c not in BASICS and not colours.is_land(c, attrs)]
    return sorted(spells, key=lambda c: (-here[c] / everywhere[c], -here[c], c))


def working_name(those, lists, attrs, among):
    """Izzet (Colorstorm Stallion): what these lists' colours are called, and whichever of these cards is most their own."""
    everywhere = _everywhere(lists)
    card = next((c for c in _its_own(those, everywhere, attrs) if c in among), among[0])
    return f"{colours.called([x.main for x in those], attrs)} ({card})"


def _named_apart(lists, eras, attrs, rules, more, ruled, matches, entries):
    """Two decks under one name, named apart (builds.apart), in the lists and in the paper results behind them."""
    from mtg_data.analyze import builds  # here: it reads this module

    out, made = builds.apart(lists, eras, attrs, rules, more, ruled)
    new = {b.url.lower(): b.name for a, b in zip(lists, out, strict=True) if a.name != b.name and a.site == "melee" and a.url}
    return out, made, _renamed(new, matches, entries)


def lookalikes(lists, least=0.75, sample=25):
    """[(share of cards in common, deck, deck)]: decks under two names whose lists are as alike as either one's own are.
    Said, not merged: naming a deck is a person's call, and deck-check is where it's made."""
    by = collections.defaultdict(list)
    for x in lists:
        if x.name and x.main and not only_colours(x.name):
            by[x.name].append(tokens(x.main))
    some = {n: c[:: max(1, len(c) // sample)][:sample] for n, c in by.items() if len(c) >= 3}

    def alike(a, b):
        got = sorted(len(x & y) / max(len(x), len(y), 1) for x in a for y in b if x is not y)
        return got[len(got) // 2] if got else 0.0

    own = {n: alike(c, c) for n, c in some.items()}
    out = []
    for a, b in itertools.combinations(sorted(some), 2):
        if any(len(x & y) >= 0.6 * max(len(x), len(y)) for x in some[a][:3] for y in some[b][:3]):  # else don't bother
            q = alike(some[a], some[b])
            if q >= least and q >= 0.95 * min(own[a], own[b]):
                out.append((round(100 * q), *sorted((a, b), key=lambda n: -len(by[n]))))
    return sorted(out, reverse=True)


# ------------------------------------------------------------------------------------------------- MTGO results


def _mtgo(data_dir, since, until, lists, matches, bracket, records, entries, events):
    """Add the MTGO events that publish records and a bracket (fetch_mtgo_json keeps both) to the pool, in place."""
    named, left = {x.url.lower(): x for x in lists if x.site == "mtgo"}, left_out.load(data_dir)
    for path in sorted(glob.glob(os.path.join(data_dir, "mtgo_*challenge_latest.json"))):
        for ev in _read(path, [], collections.Counter()):  # one that won't open was noted when its lists were read
            date, size = ev.get("date") or "", _number(ev.get("players")) or 0
            if not date or not _within(date, since, until) or "bracket" not in ev or ev["url"].lower() in left:
                continue
            eid, decks, played = ev["url"], {}, 0
            for d in ev.get("decks", []):
                x = named.get((d.get("url") or "").lower())
                if x is not None:
                    decks[x.player.strip().lower()] = x.name
            kept = [d for d in ev.get("decks", []) if d.get("wins") is not None and d.get("losses") is not None]
            whole = bool(size) and len(kept) >= WHOLE * size
            if whole:
                for d in kept:
                    who, w, lost = d["player"].strip(), int(d["wins"]), int(d["losses"])
                    x = named.get((d.get("url") or "").lower())
                    deck = decks.get(who.lower())
                    played += w
                    entries[eid, who] = dict(deck=deck, date=date, url=d.get("url") or "", main=x.main if x else {},
                                             side=x.side if x else {}, rank=int(d["place"]) if str(d.get("place")).isdigit() else None,
                                             record=f"{w}-{lost}", event=ev["name"], player=who)  # fmt: skip
                    if deck and w + lost:
                        records.append((eid, who, deck, w, lost))
            for m in ev.get("bracket") or []:
                a, b = decks.get(m["winner"].strip().lower()), decks.get(m["loser"].strip().lower())
                if a and b:
                    row = (eid, date, m["winner"].strip(), a, m["loser"].strip(), b, "mirror" if a == b else "p1")
                    (bracket if whole else matches).append(row)
                    played += not whole
            if played:
                events[eid] = dict(id=eid, name=f"MTGO {ev['name']}", date=date, players=size or None, matches=played,
                                   level="mtgo", whole=whole, url=eid)  # fmt: skip
