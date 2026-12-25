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
import glob
import itertools
import os
import re
from typing import NamedTuple

from mtg_data.core import cardnames, store
from mtg_data.core import era as mtg_era
from mtg_data.core import events as event_index
from mtg_data.core.stats import classify_row, normalize, only_colours, spelling

LIKE = 0.75  # share of a list's nonbasic cards another must have before the two can be the same deck
LIKE_OF, LIKE_AGREE = 5, 0.6  # look at this many of the closest lists, and need this share of them on one name
LIKE_MOST = 0.35  # when those few disagree: the share of every list that close that one name needs
BASICS = {"Plains", "Island", "Swamp", "Mountain", "Forest", "Wastes"}
RECENT = 14  # days: "now", as against everything since the window opened
ENOUGH = 100  # lists on each side of that line before a share, or a move in one, is worth showing
ENOUGH_PLAYERS = 300  # or players: under this the published lists say it better, though they lean to the winners
WHOLE = 0.9  # an MTGO event with at least this share of its players' lists up is read as the whole field

# An event's level, by its name first and then its size.
PRO = re.compile(r"world championship|pro tour|arena championship|players tour", re.I)
MAJOR = re.compile(r"spotlight|regional championship(?! qualif)|nationals?\b|\bopen\b|grand prix|聚光灯|european championship", re.I)  # fmt: skip
LEVELS = {"pro": "Pro", "major": "Major", "event": "Local and qualifier", "mtgo": "MTGO"}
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
    agrees: int | None  # how often that method agrees with a name we do have, in %


def level_of(name, players):
    if PRO.search(name or ""):
        return "pro"
    if MAJOR.search(name or "") or (players or 0) >= 200:
        return "major"
    return "event"


def front(card):
    """A card by its front face: MTGO prints "A // B" where melee.gg may print "A"."""
    return card.split(" // ")[0].strip()


def load(data_dir, fmt, since, until=None, source="all"):
    """The pool from since (YYYY-MM-DD) up to but not including until. source is one of SOURCES and says whose results to
    read; the lists are always everyone's."""
    commander = is_commander(fmt)
    # A list is named after the ones built from the same cards: its own era's, whatever window was asked for. With the
    # window's lists alone, a deck's MTGO record changed when a reader widened the window, because its lists' names did.
    mtg_era.DATA_DIR = data_dir  # a data folder can know of sets the shipped list doesn't
    eras = [] if commander else mtg_era.boundaries(fmt)
    early = max((d for d in eras if since and d <= since), default=since)
    late = min((d for d in eras if until and d >= until), default=until)
    matches, entries, events, notes, undated = _melee(data_dir, fmt, early, late)
    cache = _read(os.path.join(data_dir, "melee_deck_cache.json"), {}, notes)
    for (tid, who), e in entries.items():
        e["deck"] = e.pop("decks").most_common(1)[0][0] if e["decks"] else None  # the name most of their rounds carry
        got = cache.get(e["url"]) or {}
        e["main"], e["side"] = cardnames.board(got.get("mainboard")), cardnames.board(got.get("sideboard"))
        e["event"], e["player"] = events[tid]["name"], who
    published = _published_lists(data_dir, early, late, commander, notes)
    paper = [
        Decklist(e["deck"], e["date"], e["event"], str(e.get("rank") or ""), who, e["url"], e["main"], e["side"], "melee")
        for (_t, who), e in entries.items() if e["main"]
    ]  # fmt: skip
    lists, _named, agrees = (published + paper, 0, None) if commander else by_likeness(published + paper, eras)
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
    return _one_name_each(Pool(matches, bracket, records, entries, events, lists, notes, undated, source, alike, agrees))


def now(pool):
    """What's been played in the last two weeks: {since, n, of, share: {deck: %}, was: the same for the weeks before, or None}.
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
            return dict(since=since, n=n, of=of, share={d: 100 * k / n for d, k in late.items()},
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
    one = {n: new for n, new in one_spelling(names).items() if n != new}
    if not one:
        return pool
    for e in pool.entries.values():
        e["deck"] = one.get(e["deck"], e["deck"])

    def fix(rows):
        return [(*m[:3], one.get(m[3], m[3]), m[4], one.get(m[5], m[5]), m[6]) for m in rows]

    return pool._replace(
        matches=fix(pool.matches), bracket=fix(pool.bracket), records=[(*r[:2], one.get(r[2], r[2]), *r[3:]) for r in pool.records],
        lists=[x._replace(name=one[x.name]) if x.name in one else x for x in pool.lists])  # fmt: skip


def _within(date, since, until):
    return (not since or date >= since) and (not until or date < until)


def field(pool, floor=60):
    """(Counter of decks, "players" or "lists"): what share is a share of. Players, wherever enough fields are known in
    full; otherwise published lists, which are mostly winners."""
    decks = collections.Counter(e["deck"] for e in pool.entries.values() if e["deck"])
    if sum(decks.values()) >= floor:
        return decks, "players"
    return collections.Counter(x.name for x in countable(pool.lists) if x.name and x.site != "melee"), "lists"


def countable(lists):
    """The lists a share can be a share of. MTGO picks which 5-0 league lists it prints, so that they differ, and how often
    a deck turns up among them says little: they're left out wherever there are enough others."""
    rest = [x for x in lists if "league" not in x.event.lower()]
    return rest if len(rest) >= ENOUGH else lists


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


def _melee(data_dir, fmt, since, until):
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
    index = event_index.load(data_dir, fmt)
    files = {t: p for t, p, _q in ce._event_files(data_dir, fmt, "pairings")}
    tables = {t: p for t, p, _q in ce._event_files(data_dir, fmt, "standings")}
    matches, entries, events, undated = [], {}, {}, []
    if not files:
        return matches, entries, events, notes, undated
    resolver = deck_labels.Resolver(data_dir)
    for tid, path in files.items():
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
        rows, _stats = deck_labels.resolve_pairing_decks(rows, resolver=resolver)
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
                matches.append((tid, date, r["player1"].strip(), c[0], r["player2"].strip(), c[1], c[2]))
        events[tid] = dict(id=tid, name=name, date=date, players=facts.get("players"), matches=played,
                           level=level_of(name, facts.get("players")), whole=True,
                           url=f"https://melee.gg/Tournament/View/{tid}")  # fmt: skip
        if tid in tables:
            _finishes(_read_csv(tables[tid], notes) or [], tid, entries)
    if not vpath:
        notes["never validated"] = len(events)
    return matches, entries, events, notes, undated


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


def _published_lists(data_dir, since, until, commander, notes):
    """MTGO's and mtgtop8's lists, one row each. mtgtop8 first: its editors name every deck, and it carries many of the
    MTGO events too. One player's list on one day at both sites is one list, under whichever name is better."""
    classes = _trusted_classes(data_dir, notes)
    out, seen, top8 = [], set(), collections.defaultdict(list)
    paths = [("mtgtop8", p) for p in sorted(glob.glob(os.path.join(data_dir, "mtgtop8_*_events.json")))]
    paths += [("mtgo", p) for p in sorted(glob.glob(os.path.join(data_dir, "mtgo_*latest.json")))]
    for site, path in paths:
        for ev in _read(path, [], notes):
            date = ev.get("date") or ""
            if not re.fullmatch(r"\d{4}-\d\d-\d\d", date) or not _within(date, since, until):
                continue
            for d in map(cardnames.deck, ev.get("decks", [])):
                url = d.get("url") or f"{ev.get('url')}&d={d.get('d_id')}"
                # A player with two 5-0s in one league has two lists at one address: the same list twice is one, and a
                # different one is another.
                this = (url.lower(), frozenset((d.get("mainboard") or {}).items()))
                if this in seen:
                    continue
                seen.add(this)
                if commander:
                    cmds = d.get("commanders") or []
                    name = " + ".join(sorted(cmds)) if cmds else None  # partners come in either order
                else:
                    name = classes.get(f"{ev.get('url')};{d.get('url')}".lower())
                    if not name:  # mtgtop8 calls it a label
                        name = next((n for n in (d.get("label"), d.get("deck")) if (n or "").lower() not in ("", "unknown")), None)
                    name = normalize(name) if name else None
                x = Decklist(name, date, ev.get("name") or "", str(d.get("place") or d.get("rank") or ""),
                             d.get("player") or "", url, d.get("mainboard") or {}, d.get("sideboard") or {}, site,
                             ev.get("url") or "", _number(ev.get("players")))  # fmt: skip
                pilot = (date, x.player.strip().lower())
                if site == "mtgtop8":
                    if pilot[1]:
                        top8[pilot].append(len(out))
                elif top8.get(pilot):  # the MTGO copy stays: it has the record. mtgtop8's name serves when ours is missing.
                    twin = out[top8[pilot][0]]
                    out[top8[pilot].pop(0)] = None
                    x = x._replace(name=x.name or twin.name, main=x.main or twin.main, side=x.side or twin.side)
                out.append(x)
    return [x for x in out if x is not None]


def _trusted_classes(data_dir, notes):
    """{"event url;deck url": name}, the classifier's confident names. When the references know which era they were built
    in, a name resting on an older one is left out: a short list from last season explains almost anything."""
    classes = _read(os.path.join(data_dir, "mtgo_classifications.json"), {}, notes)
    refs = _read(os.path.join(data_dir, "archetype_refs.json"), {}, notes).get("archetypes", {})
    newest = max((r.get("era") or "" for r in refs.values() if isinstance(r, dict)), default="")
    out = {}
    for key, c in classes.items():
        if c.get("status") == "human-override":
            out[key.lower()] = c["archetype"]
        elif c.get("status") == "confident":
            ref = refs.get(c.get("archetype")) or {}
            if not newest or ref.get("pinned") or (ref.get("era") or "") >= newest:
                out[key.lower()] = c["archetype"]
    return out


def tokens(main):
    """A list as a set of single cards, basics left out: the overlap of two is the cards they share, copies counted."""
    return frozenset((front(card), i) for card, k in (main or {}).items() if card not in BASICS for i in range(int(k)))


def _closest(cards, pilot, known):
    """The name most of the closest known lists carry, or None. The pilot's own other lists don't vote. Where the sites
    call one deck two or three things the closest few split, and the name most of all the lists this close go by is taken."""
    if not cards:
        return None
    near = sorted(((len(cards & c) / max(len(cards), len(c)), n) for n, c, p in known if p != pilot), reverse=True)
    votes = collections.Counter()
    for q, n in near[:LIKE_OF]:
        if q >= LIKE:
            votes[n] += q
    if not votes:
        return None
    name, top = min(votes.items(), key=lambda kv: (-kv[1], kv[0]))
    if top >= LIKE_AGREE * sum(votes.values()):
        return name
    votes = collections.Counter(n for q, n in near if q >= LIKE)
    name, top = min(votes.items(), key=lambda kv: (-kv[1], kv[0]))
    return name if top >= LIKE_MOST * sum(votes.values()) else None


def by_likeness(lists, eras=()):
    """Name the lists nobody named, or named by colours only, after the closest named list of the same era. eras: the
    dates each one starts on.

    MTGO publishes no deck names, and six weeks into Star Trek the classifier's references knew 1 list in 4. A list that
    shares three quarters of its cards with one an editor or an organizer named is that deck. Nothing is written back:
    the classifier's files stay deck-check's. Returns (lists, how many were named here, and how often the same method
    agrees with a name we do have, in %)."""
    known = collections.defaultdict(list)  # era -> [(name, cards, pilot)]
    for x in lists:
        if x.name and x.main and not only_colours(x.name):
            known[bisect.bisect_right(eras, x.date)].append((x.name, tokens(x.main), x.player.strip().lower()))
    out, named = [], 0
    for x in lists:
        got = None if x.name and not only_colours(x.name) else _closest(tokens(x.main), x.player.strip().lower(), known[bisect.bisect_right(eras, x.date)])
        named += bool(got)
        out.append(x._replace(name=got, likeness=True) if got else x)
    if not named:
        return lists, 0, None
    tried = [(n, _closest(c, p, same)) for same in known.values() for n, c, p in same]
    tried = [(n, g) for n, g in tried if g]
    return out, named, round(100 * sum(n == g for n, g in tried) / len(tried)) if tried else None


def lookalikes(lists, least=0.75, sample=9):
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
    named = {x.url.lower(): x for x in lists if x.site == "mtgo"}
    for path in sorted(glob.glob(os.path.join(data_dir, "mtgo_*challenge_latest.json"))):
        for ev in _read(path, [], collections.Counter()):  # one that won't open was noted when its lists were read
            date, size = ev.get("date") or "", _number(ev.get("players")) or 0
            if not date or not _within(date, since, until) or "bracket" not in ev:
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
