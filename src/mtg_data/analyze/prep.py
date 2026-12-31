"""
prep: what to know before you play. Your deck against the field you expect, what's moved, and your list beside everyone else's.

    python mtg.py prep --deck "Azorius Momo"
    python mtg.py prep --list mylist.txt          works out which deck it is from the cards
    python mtg.py prep                            the deck and list you gave the Prep tab

The Format page opens on this, as its Prep tab. Everything on it is measured somewhere else already: the matchups and the
field are format_view's, the names are the pool's. What's added here is the part that's about one player.

    your list    read, sized up, told apart by its cards, and set beside the lists people are doing well with now
    lately       the cards the deck's own pilots have picked up or dropped
    moved        the decks and cards on their way up or down, when it's more than luck
    finishes     the newest good results with the deck, and what each changed from the consensus list
    your games   what the play ledger holds against each deck

A difference is only shown when there's enough behind it to call it one: see told(). One pilot's five lists are one opinion.
"""

import argparse
import collections
import contextlib
import datetime as dt
import difflib
import json
import math
import os
import re
import sys

from mtg_data.analyze import pool as pools
from mtg_data.classify import colours
from mtg_data.core import cardnames, store
from mtg_data.core.stats import normalize, only_colours, spelling
from mtg_data.sim import cardpool

SAVED = os.path.join(os.path.expanduser("~"), ".mtg-data", "prep.json")
UNSEEN = re.compile("[\x00-\x08\x0b-\x1f\x7f\u00ad\u200b-\u200f\u2060\ufeff]")  # what a web page leaves in what's copied from it
UNLIMITED = {"Cid, Timeless Artificer", "Dragon's Approach", "Hare Apparent", "Nazgûl", "Persistent Petitioners", "Rat Colony", "Relentless Rats", "Seven Dwarves",
             "Shadowborn Apostle", "Slime Against Humanity", "Sphinx's Approach", "Tempest Hawk", "Templar Knight"}  # fmt: skip
MOST = 40_000  # characters of a pasted list: a hundred cards with their printings come to about 4,000
SURE = 2.6  # standard errors before a move is one. Thirty decks are looked at together, and one would pass 2 by luck
POINTS, CARD_POINTS = 1.0, 20.0  # and it has to be this big, of the field or of one deck's lists
PART = 0.2  # of a card's move that has to be one deck's doing for the deck to be named
ADOPTED = 2.0  # points of the whole field a card's own rise or fall has to come to
WEEK_POINTS = 10.0  # the last week is worth saying when it's this far from the two
SIDE = 8  # lists either side of the line before a deck's own cards are compared
USUAL = 12  # lists from the last two weeks before "the usual list" means the current one, rather than the era's
FEW, ENOUGH = 3, 20  # fewer lists than the first and there's no usual list to speak of; under the second it's "5 of 6", with no percentage
NEAR = 20  # % of cards a list has to share with a deck before it's worth naming as the nearest
STAPLE, RARE = 60, 15  # % of lists: a card this many play and you don't, or this few play and you do
AGREE = 60  # % of lists that settle on one number of copies of a card before yours is called different


# ------------------------------------------------------------------------------------------------- reading a list


def read_list(text, printed=None, commander=False):
    """What somebody pasted: dict(main, side, commanders, blocks, unread). printed: {a name as anybody might type it: as the
    lists on file print it}, so lightning strike, and an apostrophe a web page curled, are still the card."""
    text = UNSEEN.sub("", (text or "").replace("\r\n", "\n").replace("\r", "\n").replace("\u00a0", " "))
    if len(text) > MOST:
        raise TooLong("That's far longer than a decklist.")
    got, printed = cardpool.parse_decklist(text), printed or {}
    if not commander:
        got = cardpool.split_trailing_sideboard(got)

    def name(c):
        c = cardnames.paper(c)
        return printed.get(cardnames.plain(pools.front(c))) or pools.front(c)

    def board(cards):
        out = collections.Counter()
        for c, n in cards.items():
            out[name(c)] += n
        return {c: n for c, n in out.items() if n > 0}

    return dict(main=board(got["main"]), side=board(got["side"]), commanders=[name(c) for c in got["commander"]],
                blocks=[[(sec, name(c), n) for sec, c, n in b] for b in got["blocks"]], unread=cardpool.unread(text))  # fmt: skip


class TooLong(ValueError):
    """Not a decklist. The message is for the person who pasted it."""


def printed(pool, attrs):
    """{a card's name as anybody might type it: the way the lists on file print it, or "" for a card none of them play}."""
    out = {cardnames.plain(pools.front(c)): "" for c in attrs}
    for x in pool.lists:
        for board in (x.main, x.side):
            for c in board:
                out[cardnames.plain(pools.front(c))] = pools.front(c)
    return out


def problems(fmt, got, known, size, commander):
    """What's wrong with a list, in words. Said, and never in the way: a list two cards short still says a lot. known: every
    card in the format, as anybody might type it; without card data there's no telling what isn't one."""
    out = []
    n, extra = sum(got["main"].values()) + len(got["commanders"]), sum(got["side"].values())
    if not n:
        out.append("No cards in the maindeck")
    elif n < size:
        out.append(f"{_cards(n)} in the maindeck, {size - n} short of {size}")
    elif not commander and not extra and n >= size + 6 and n != 80:
        out.append(f"{n} cards, and all of them read as the maindeck. If some are the sideboard, put Sideboard on a line above them")
    elif commander and n > size:
        out.append(f"{n} cards, {n - size} over {size}")
    if commander and n and not got["commanders"]:
        out.append("No commander found: put it under a line that says Commander, or by itself after a blank line at the end")
    if not commander and extra > 15:
        out.append(f"{extra} cards in the sideboard, {extra - 15} over 15")
    most, both = 1 if commander else 4, collections.Counter(got["main"]) + collections.Counter(got["side"])
    many = [f"{k} {c}" for c, k in both.items() if k > most and c not in cardpool.BASICS | UNLIMITED]
    if many:
        out.append(f"More than {most} of a card: {_some(many)}")
    lost = strangers(got, known)
    if lost:
        out.append(f"Not in {fmt}'s card pool, or misspelled: {_some(lost)}")
    if got["unread"]:
        n = len(got["unread"])
        typed = [f"\u201c{x[:40]}\u201d" for x in got["unread"]]
        out.append(f"{n} line{'s' * (n != 1)} not read, since a card needs a number in front: {_some(typed, 3)}")
    return out


def strangers(got, known):
    """The names that aren't a card in the format."""
    cards = dict.fromkeys([*got["commanders"], *got["main"], *got["side"]])
    return [c for c in cards if known and cardnames.plain(c) not in known and c not in cardpool.BASICS]


def identify(pool, got, commander, attrs=None):
    """Which deck a list is: dict(deck, sure, like), like being the share of its cards the closest list on file has. deck is None
    when nothing's close."""
    lists = this_era(pool)
    if commander:
        return _by_commander(lists, got, attrs)[0]
    cards = pools.tokens(got["main"])
    if not cards:
        return dict(deck=None, sure=False, like=0)
    known = [(x.name, pools.tokens(x.main), "") for x in lists if x.name and x.main and not only_colours(x.name)]
    near = max(((len(cards & c) / max(len(cards), len(c), 1), n) for n, c, _p in known), default=(0, None))
    name, sure, _few = pools._vote(cards, None, known, colours.played(got["main"], got["side"], attrs or {}))
    if pool.rules:
        name = pool.rules.settle(name, got["main"]) or name
    return dict(deck=name, sure=sure, like=round(100 * near[0]), nearest=near[1])


def _by_commander(lists, got, attrs=None):
    """(which deck, its commanders): the one whose commander, or pair of partners, the list has: under a heading, in the block
    Moxfield ends with, or in the sideboard, where MTGO's export puts it. attrs: card data, to tell a legend from a card that
    only happens to sit by itself."""
    names = {frozenset(pools.front(c).lower() for c in x.name.split(" + ")): x.name for x in lists if x.name}
    last = [name for _sec, name, n in (got["blocks"][-1] if got["blocks"] else []) if n == 1]
    for those in (got["commanders"], list(got["side"]), last, [name for _s, name, n in (got["blocks"][0] if got["blocks"] else []) if n == 1]):
        key = frozenset(c.lower() for c in those)
        if len(key) <= 2 and key in names:
            return dict(deck=names[key], sure=True, like=100, nearest=names[key]), set(those)
    # A commander nobody's played here is still in one of those places. Under a heading it's whatever's there. Elsewhere it's a
    # sideboard, or a last block after others, of one or two single legends and nothing else, the way split_trailing_commander
    # reads it for Matchup Lab. A last block of lands that happens to end on two duals isn't the command zone.
    def legend(c):  # a card with no data can't be ruled out
        return "Legendary" in colours.facts(c, attrs or {}).get("type_line", "Legendary")

    def apart(cards):
        return [c for c, _n in cards] if 0 < len(cards) <= 2 and all(n == 1 and legend(c) for c, n in cards) else []

    end = got["blocks"][-1] if len(got["blocks"]) > 1 else []
    alone = [got["commanders"] if len(got["commanders"]) <= 2 else [], apart(list(got["side"].items())),
             apart([(c, n) for _sec, c, n in end]) if all(sec == "main" for sec, _c, _n in end) else []]  # fmt: skip
    return dict(deck=None, sure=False, like=0, nearest=None), set(next((x for x in alone if x), []))


# ------------------------------------------------------------------------------------------------- what's moved


def this_era(pool):
    """The newest era's lists: with two eras in view, last set's version of a deck is no guide to this one's."""
    newest = max((x.date for x in pool.lists), default="")
    start = max((d for d in pool.eras if d <= newest), default="")
    return [x for x in pool.lists if x.date >= start]


def told(k1, n1, k0, n0, copies=1.0):
    """Is k1 of n1 different from k0 of n0, by more than luck? copies: lists per pilot, because one person's four lists are
    nearer to one opinion than to four."""
    if not n1 or not n0:
        return False
    p = (k1 + k0) / (n1 + n0)
    se = math.sqrt(p * (1 - p) * (1 / n1 + 1 / n0) * max(1.0, copies))
    return se > 0 and abs(k1 / n1 - k0 / n0) >= SURE * se


def _line(lists, now):
    """The first day of "lately"."""
    if now:
        return now["since"]
    newest = max((x.date for x in lists), default=None)
    return (dt.date.fromisoformat(newest) - dt.timedelta(days=pools.RECENT - 1)).isoformat() if newest else ""


def _each(lists):
    """Lists per pilot."""
    return len(lists) / len({x.player.strip().lower() for x in lists}) if lists else 1.0


def moved(pool, now):
    """dict(since, n, before, decks=[dict(name, was, now)]) of the decks whose share has moved, the biggest move first, or None
    when there aren't enough lists on both sides to say."""
    if not now or not now["was"]:
        return None
    rows = [x for x in pools.countable(pool.lists) if x.name and x.site != "melee"]
    out = []
    for deck in {*now["share"], *now["was"]}:
        a, b = now["share"].get(deck, 0), now["was"].get(deck, 0)
        each = _each([x for x in rows if x.name == deck]) if now["of"] == "lists" else 1.0
        if abs(a - b) >= POINTS and told(a * now["n"] / 100, now["n"], b * now["before"] / 100, now["before"], each):
            out.append(dict(name=deck, was=round(b, 1), now=round(a, 1)))
    out.sort(key=lambda r: (-abs(r["now"] - r["was"]), r["name"]))
    return dict(since=now["since"], n=now["n"], before=now["before"], of=now["of"], decks=out)


def _with(lists, board):
    """The lists that can say what they play on a board. A list can be on file with a maindeck and no sideboard, and that isn't a
    list playing none of these cards."""
    return [x for x in lists if x.side] if board == "side" else lists


def adopted(pool, since, most=8):
    """[dict(card, board, points, decks=[dict(name, was, now, week)])]: the cards decks have picked up or dropped, the ones that touch most of
    the lists being played now first (that's points), with the decks that did it. Only a deck's own change counts. A card that's
    everywhere because its deck is has been moved() already, and a new deck would fill this with its whole list. week: as in
    lately()."""
    by = collections.defaultdict(lambda: ([], []))
    for x in pools.countable(this_era(pool)):
        if x.name and x.main and not only_colours(x.name):
            by[x.name][x.date < since].append(x)
    by = {d: rows for d, rows in by.items() if min(map(len, rows)) >= SIDE}
    total = sum(len(new) for new, _old in by.values())
    points, noise, who = collections.Counter(), collections.Counter(), collections.defaultdict(dict)
    for deck, (new, old) in sorted(by.items()):
        w, each = len(new) / total, _each(new + old)
        for board in ("main", "side"):
            now, was = _with(new, board), _with(old, board)
            if min(len(now), len(was)) < SIDE:
                continue
            a, b = (collections.Counter(c for x in rows for c in _fronts(getattr(x, board))) for rows in (now, was))
            week = _week(now, board)
            for card in {*a, *b} - pools.BASICS:
                move, p = a[card] / len(now) - b[card] / len(was), (a[card] + b[card]) / (len(now) + len(was))
                points[card, board] += 100 * w * move
                noise[card, board] += (100 * w) ** 2 * p * (1 - p) * (1 / len(now) + 1 / len(was)) * max(1.0, each)
                who[card, board][deck] = (100 * w * move, 100 * b[card] / len(was), 100 * a[card] / len(now), week(card))
    out = []
    for (card, board), x in points.items():
        if abs(x) >= ADOPTED and abs(x) >= SURE * math.sqrt(noise[card, board]):
            mine = sorted(who[card, board].items(), key=lambda kv: (-kv[1][0] if x > 0 else kv[1][0], kv[0]))
            did = [dict(name=d, was=round(was), now=round(now), week=week) for d, (k, was, now, week) in mine[:3] if k / x >= PART]
            out.append(dict(card=card, board=board, points=round(x, 1), decks=did))
    return sorted(out, key=lambda r: (-abs(r["points"]), r["card"]))[:most]


def _week(lists, board):
    """card -> the % of the last seven days' lists playing it, or None when they say much the same as all of these, or are few."""
    last = (dt.date.fromisoformat(max(x.date for x in lists)) - dt.timedelta(days=6)).isoformat()
    newest = [x for x in lists if x.date >= last]
    n, all_ = (collections.Counter(c for x in rows for c in _fronts(getattr(x, board))) for rows in (newest, lists))

    def share(card):
        week = 100 * n[card] / len(newest)
        return round(week) if len(newest) >= SIDE and abs(week - 100 * all_[card] / len(lists)) >= WEEK_POINTS else None

    return share


def lately(lists, since):
    """dict(recent, before, cards=[dict(card, board, was, now, week)]) for one deck: the cards its pilots have picked up or
    dropped. cards is None when there are too few lists on either side to compare. week: the last seven days alone, where they
    say something else. No More Lies went from 92% of Azorius Momo's sideboards to 32% one week and back to 59% the next, and
    "92% to 46%" told a player to stop playing around it."""
    new, old = [x for x in lists if x.date >= since], [x for x in lists if x.date < since]
    out = dict(recent=len(new), before=len(old), since=since, cards=None)
    if min(len(new), len(old)) < SIDE:
        return out
    each, out["cards"] = _each(lists), []
    for board in ("main", "side"):
        news, olds = _with(new, board), _with(old, board)
        if min(len(news), len(olds)) < SIDE:
            continue
        a, b = (collections.Counter(c for x in rows for c in _fronts(getattr(x, board))) for rows in (news, olds))
        week = _week(news, board)
        for card in sorted({*a, *b} - pools.BASICS):
            was, now = 100 * b[card] / len(olds), 100 * a[card] / len(news)
            if abs(now - was) >= CARD_POINTS and told(a[card], len(news), b[card], len(olds), each):
                out["cards"].append(dict(card=card, board=board, was=round(was), now=round(now), week=week(card)))
    out["cards"].sort(key=lambda r: (-abs(r["now"] - r["was"]), r["card"]))
    return out


# ------------------------------------------------------------------------------------------------- your list beside the others


def _fronts(board):
    out = collections.Counter()
    for card, k in (board or {}).items():
        out[pools.front(card)] += int(k)
    return out


def usual(lists, since):
    """(the lists that say what the deck plays now, "lately" or "era"): the last two weeks' when there are enough of them."""
    lists = [x for x in lists if x.main]
    new = [x for x in lists if x.date >= since]
    return (new, "lately") if len(new) >= USUAL else (lists, "era")


def _nearer(pool, deck, got, attrs, lists):
    """(the lists to compare with, what tells them apart): of a deck with two builds, the one a list is nearer to. An average of
    the two is a deck nobody plays."""
    from mtg_data.analyze import builds

    two = builds.sides(pool, deck, attrs)[1] if got else []
    if not two:
        return lists, None
    mine = pools.tokens(got["main"])
    near = [sum(len(mine & pools.tokens(x.main)) for x in rows) / len(rows) for _label, _plays, rows in two]
    label, plays, rows = two[near[1] > near[0]]
    return rows, dict(label=label, plays=plays)


def compare(got, lists, attrs):
    """Your list against theirs: dict(n, missing, rare, counts, lands). missing: cards most of them play that you don't. rare: cards
    you play that few of them do. counts: cards you both play where they agree on another number. Each says how many lists it's
    of: a sideboard's are the ones that came with one."""
    n = len(lists)
    out = dict(n=n, missing=[], rare=[], counts=[], lands=None)
    if n < FEW:
        return out
    mine = {b: _fronts(got[b]) for b in ("main", "side")}
    theirs = {b: [_fronts(getattr(x, b)) for x in _with(lists, b)] for b in ("main", "side")}
    for board in ("main", "side"):
        if len(theirs[board]) < FEW or (board == "side" and not mine["side"]):
            continue
        other = "side" if board == "main" else "main"
        copies = collections.defaultdict(collections.Counter)
        for x in theirs[board]:
            for card, k in x.items():
                copies[card][k] += 1
        for card in sorted({*copies, *mine[board]} - pools.BASICS):
            plays = sum(copies[card].values())
            share = round(100 * plays / len(theirs[board]))
            most, times = min(copies[card].items(), key=lambda kv: (-kv[1], kv[0]), default=(0, 0))
            have = mine[board][card]
            row = dict(card=card, board=board, share=share, plays=plays, of=len(theirs[board]), copies=most, mine=have, other=mine[other][card])
            if not have and share >= STAPLE:
                out["missing"].append(row)
            elif have and share <= RARE:
                out["rare"].append(row)
            elif have and have != most and 100 * times >= AGREE * len(theirs[board]):
                out["counts"].append(dict(row, times=times, agree=round(100 * times / len(theirs[board]))))
    out["missing"].sort(key=lambda r: (r["board"], -r["share"], r["card"]))
    out["rare"].sort(key=lambda r: (r["board"], r["share"], r["card"]))
    out["counts"].sort(key=lambda r: (r["board"], -abs(r["copies"] - r["mine"]), -r["agree"], r["card"]))
    if attrs:
        counts = collections.Counter(_lands(x, attrs) for x in theirs["main"])
        most, times = min(counts.items(), key=lambda kv: (-kv[1], kv[0]))
        out["lands"] = dict(mine=_lands(mine["main"], attrs), usual=most, agree=round(100 * times / n))
    return out


def _lands(main, attrs):
    return sum(k for c, k in main.items() if c in pools.BASICS or c.startswith("Snow-Covered") or colours.is_land(c, attrs))


# ------------------------------------------------------------------------------------------------- results with the deck


def consensus(lists):
    """{board: {card: copies}}: the 60 and the 15 that most of them agree on. A second Erode is in when more lists play two than
    play whatever would take its place. It's no list anybody registered. It's what a list is different from, and since it has as
    many cards as one, what's added and what's cut come out even."""
    out = {}
    for board in ("main", "side"):
        rows = [_fronts(getattr(x, board)) for x in _with(lists, board)]
        size = collections.Counter(sum(x.values()) for x in rows).most_common(1)
        copies = collections.Counter((card, i) for x in rows for card, k in x.items() for i in range(k))
        best = sorted(copies.items(), key=lambda kv: (-kv[1], kv[0][1], kv[0][0]))[: size[0][0] if size else 0]
        out[board] = dict(collections.Counter(card for (card, _i), _n in best))
    return out


def finishes(pool, lists, usual, most=5):
    """The newest good results with the deck: top 8s and league 5-0s with a list, each with what it changed from usual, the consensus().
    One a player, and one a list: somebody who's had four good weeks with it is one idea, and so are three friends who shared
    it."""
    out, seen, same = [], set(), {}
    ranks = {(e["url"] or "").lower(): e for e in pool.entries.values() if e.get("url")}
    for x in sorted(lists, key=lambda x: (x.date, -(_rank(x) or 99), x.player), reverse=True):
        league = pools.league(x)
        e = ranks.get(x.url.lower()) or {}
        if not x.main or not (league or (_rank(x) or 99) <= 8) or x.player.strip().lower() in seen:
            continue
        won, lost = ([int(n) for n in re.findall(r"\d+", e.get("record") or "")] + [0, 0])[:2]
        if lost > won:  # eighth of 31, at 2-3
            continue
        seen.add(x.player.strip().lower())
        row = dict(player=x.player, event=x.event, date=x.date, url=x.url, place="" if league else place(x.place), of=x.of,
                   record="5-0" if league else e.get("record") or "", changes=None, also=[])  # fmt: skip
        this = (frozenset(_fronts(x.main).items()), frozenset(_fronts(x.side).items()))
        if this in same:
            same[this]["also"].append(dict(player=x.player, place=row["place"], record=row["record"], event=x.event, date=x.date))
            continue
        if len(out) == most:
            break
        if usual:
            row["changes"] = {b: _changes(getattr(x, b), usual[b]) if getattr(x, b) and usual[b] else None for b in ("main", "side")}
        same[this] = row
        out.append(row)
    return out


def _rank(x):
    m = re.match(r"\d+", x.place)
    return int(m.group()) if m else None


def place(text):
    """1, or 5–8 where a site gives the range."""
    return re.sub(r"\s*-\s*", "–", (text or "").strip())


def _changes(board, stock):
    a, b = _fronts(board), _fronts(stock)
    return dict(up=[[a[c] - b[c], c] for c in sorted(a) if a[c] > b[c]], down=[[b[c] - a[c], c] for c in sorted(b) if b[c] > a[c]])


def games(notes_dir, fmt, deck, since, called=lambda name: name):
    """{opponent: [won, lost]} from the play ledger: your own games with this deck since a date. called: a name to the one the
    deck goes by here. {} when there are none. A line that can't be read costs that line, and data-check is what says so."""
    rows, out = [], {}
    with contextlib.suppress(OSError, UnicodeDecodeError), open(os.path.join(notes_dir or "", "play_log.jsonl"), encoding="utf-8") as fh:
        for line in fh:
            with contextlib.suppress(ValueError):
                rows.append(json.loads(line))
    for r in rows:
        if not isinstance(r, dict) or (r.get("format") or "").lower() != fmt.lower() or (r.get("date") or "") < since:
            continue
        if spelling(called(normalize(r.get("your_deck") or ""))) != spelling(deck) or r.get("result") not in ("W", "L"):
            continue
        out.setdefault(called(normalize(r.get("their_deck") or "")) or "Unknown", [0, 0])[r["result"] == "L"] += 1
    return out


# ------------------------------------------------------------------------------------------------- putting it together


def find(pool, name, cards=None, attrs=None):
    """The deck a saved name means now, or None. A rename, a merge or a ruling since then is followed. cards: its usual list when
    the name was saved. A name the tool made up can change with the next refresh, and the cards still say which deck it is."""
    if not name:
        return None
    have = {spelling(x.name): x.name for x in pool.lists if x.name}
    have |= {spelling(e["deck"]): e["deck"] for e in pool.entries.values() if e["deck"]}
    have = {k: n for k, n in have.items() if not only_colours(n)}  # "Gruul" is whatever an organizer didn't look at
    rules = pool.rules
    for n in (name, pool.merged.get(name), rules and rules.one_name(name), rules and rules.renamed(name)):
        n = pool.merged.get(n, n)
        if n and spelling(n) in have:
            return have[spelling(n)]
    if cards:
        return identify(pool, dict(main=cards, side={}), False, attrs)["deck"]
    return None


def build(fmt, view, pool, deck=None, text=None, data_dir=None, notes_dir=None, cards=None):
    """Everything on the Prep tab that's about one player. deck: the name chosen, or None to go by the list. Without either, only
    what's moved. cards: the deck's usual list when it was chosen (see find)."""
    from mtg_data.analyze import format_view
    from mtg_data.ingest import build_card_pool, fetch_card_names

    commander = pools.is_commander(fmt)
    attrs = pool.cards or (build_card_pool.load_attributes(fmt, data_dir) if data_dir else {})
    now = pools.now(pool)
    since = _line(pool.lists, now)
    out = dict(format=fmt, commander=commander, deck=None, was=None, list=None, moved=moved(pool, now), adopted=adopted(pool, since), lately=None,
               usual=None, compare=None, finishes=[], games={}, copy=None, face=None, decks=names_of(pool))  # fmt: skip
    got = None
    if (text or "").strip():
        names = printed(pool, attrs)
        got = read_list(text, names, commander)
        if attrs and fetch_card_names.look_up(strangers(got, names)):  # a new printing's own name for a card we know
            got = read_list(text, names, commander)
        reads = identify(pool, got, commander, attrs)
        if commander:  # the command zone is the same card in every list, so it's no part of comparing them
            zone = _by_commander(this_era(pool), got, attrs)[1]
            for board in ("main", "side"):
                got[board] = {c: n for c, n in got[board].items() if c not in zone}
            got["commanders"] = sorted(zone)
        size = format_view.formats.profile(fmt)["deck_size"]
        out["list"] = dict(text=text, main=sum(got["main"].values()) + len(got["commanders"]), side=sum(got["side"].values()),
                           problems=problems(fmt, got, names if attrs else {}, size, commander), reads=reads,
                           cards={b: got[b] for b in ("main", "side")}, commanders=got["commanders"])  # fmt: skip
    out["deck"] = find(pool, deck, None if commander else cards, attrs)
    ruled = pool.rules and (pool.rules.renamed(deck) or pool.rules.one_name(deck))
    if deck and (not out["deck"] or spelling(out["deck"]) not in (spelling(deck), spelling(ruled or ""))):
        out["was"] = deck  # and a name you gave it yourself is no news
    if not out["deck"] and got:
        out["deck"] = out["list"]["reads"]["deck"]
    if not out["deck"]:  # a list of your own, a brew say: still your deck, pictured by its commander
        if got and got["commanders"]:
            out["face"] = got["commanders"][0]
        return out
    lists = [x for x in this_era(pool) if x.name == out["deck"]]
    counted = [x for x in pools.countable(this_era(pool)) if x.name == out["deck"] and x.main]
    counted = counted if len(counted) >= FEW else [x for x in lists if x.main]  # a deck that's only been seen in leagues
    theirs, build_of = _nearer(pool, out["deck"], got, attrs, counted) if not commander else (counted, None)
    theirs = [x for x in theirs if any(x is y for y in counted)]
    theirs, which = usual(theirs, since)
    stock = format_view.stock(sorted(theirs, key=lambda x: x.date, reverse=True))
    out["lately"] = lately(counted, since)
    out["usual"] = dict(n=len(theirs), of=which, since=since if which == "lately" else min((x.date for x in lists), default=since), build=build_of)
    out["copy"] = stock and {k: stock[k] for k in ("player", "event", "date", "url", "text", "mtgo", "of")}
    out["finishes"] = finishes(pool, lists, consensus(theirs) if len(theirs) >= FEW else None)
    out["face"] = _face(pool, out["deck"], lists, attrs, commander)
    out["games"] = games(notes_dir, fmt, out["deck"], view["window"]["since"], lambda n: find(pool, n) or n)
    if got and theirs:
        lost = strangers(got, names if attrs else {})  # said already
        out["compare"] = compare({b: {c: n for c, n in got[b].items() if c not in lost} for b in ("main", "side")}, theirs, attrs)
    return out


def names_of(pool):
    """Every deck there is to pick, the most lists first."""
    n = collections.Counter(x.name for x in this_era(pool) if x.name and not only_colours(x.name))
    return [name for name, _k in sorted(n.items(), key=lambda kv: (-kv[1], kv[0]))]


def _face(pool, deck, lists, attrs, commander):
    """The card to picture a deck by: its commander, else the spell that's most its own."""
    if commander:
        return deck.split(" + ")[0]
    rows = [x for x in lists if x.main]
    own = pools._its_own(rows, pools._everywhere(pool.lists), attrs) if rows else []
    return next((c for c in own if "Creature" in colours.facts(c, attrs).get("type_line", "")), own[0] if own else None)


def saved(fmt, path=None):
    """dict(deck, list, cards) last kept for a format."""
    got = _all(path or SAVED).get(fmt)
    got = got if isinstance(got, dict) else {}
    cards = got.get("cards")
    good = isinstance(cards, dict) and all(isinstance(n, int) for n in cards.values())
    return dict({k: got.get(k) if isinstance(got.get(k), str) else None for k in ("deck", "list")}, cards=cards if good else None)


def _all(path):
    try:
        got = store.read(path, {})
    except store.Unreadable:  # it's a deck to pick again: put the damaged file aside, and don't stop anybody over it
        with contextlib.suppress(OSError):
            os.replace(path, path + ".unreadable")
        return {}
    return got if isinstance(got, dict) else {}


def keep(fmt, path=None, **change):
    """Remember a deck, a list or both for a format. cards goes with the deck: see find."""
    path = path or SAVED
    got = _all(path)
    got[fmt] = {**saved(fmt, path), **{k: v or None for k, v in change.items() if k in ("deck", "list", "cards")}}
    os.makedirs(os.path.dirname(path), exist_ok=True)
    store.write(path, got)
    return got[fmt]


def _cards(n):
    return f"{n} card{'s' * (n != 1)}"


def _some(xs, most=5):
    """All of them, or the first few and how many more."""
    return _and(xs if len(xs) <= most else [*xs[:most], f"{len(xs) - most} more"])


def _and(xs):
    return " and ".join([", ".join(xs[:-1]), xs[-1]] if len(xs) > 1 else xs)


# ------------------------------------------------------------------------------------------------- on the console


def console(d, view, field):
    """The same thing in text, for a terminal or for Claude to read out."""
    from mtg_data.analyze import format_view

    out = [f"{d['format']}: {view['window']['label']}"]
    if d["list"]:
        r = d["list"]["reads"]
        near = f"It isn't close to any deck on file: {r['nearest']} comes nearest, with {r['like']}% of its cards."
        cmd = " + ".join(d["list"].get("commanders") or [])
        own = f"Nobody has played {cmd} in these results. deck-sim plays it against the decks that are here."
        reads = (f"It reads as {r['deck']}." if r["deck"] else near if r.get("nearest") and r["like"] >= NEAR
                 else own if d["commander"] and cmd else "It doesn't match a deck on file.")  # fmt: skip
        out.append(f"  Your list: {_cards(d['list']['main'])}" + (f" and {d['list']['side']} in the sideboard" if d["list"]["side"] else "") + f". {reads}")
        out += [f"  ! {p}." for p in d["list"]["problems"]]
    if d["was"]:
        out.append(f"  ! {d['was']} goes by {d['deck']} in these results." if d["deck"] else f"  ! There's no {d['was']} in these results.")
    row = next((r for r in view["decks"] if r["name"] == d["deck"]), None)
    if d["deck"] and row and field and row["rate"] is not None:
        p, se = next((p, se) for n, p, se in format_view.against(view, field) if n == d["deck"])
        out += ["", f"{d['deck']}: {p:.1f}% expected against this field, give or take {1.96 * se:.1f}. {row['wins']}-{row['losses']} so far"
                + (f", {row['late'][0]}-{row['late'][1]} since {view['now']['since']}." if row["late"] and sum(row["late"]) else "."),
                f"  {'':<35}{'share':>6}{'to win':>12}{'record':>9}{'worth':>8}"]  # fmt: skip
        tot, mine = sum(field.values()), view["grid"][d["deck"]]
        rows = sorted((v / tot * (mine[b][2] - 50), b, v) for b, v in field.items() if b != d["deck"])
        out += [f"  {b[:34]:<35}{v:>5.1f}%{mine[b][2]:>6.0f}% ±{1.96 * mine[b][3]:>3.0f}{f'{mine[b][0]}-{mine[b][1]}':>9}{cost:>+8.2f}" for cost, b, v in rows]
        out.append("  Worth is what a matchup adds to or takes from 50%, by how often you'll meet it.")
    elif d["deck"]:
        out += ["", f"{d['deck']}: no match results in this window"]
    if d["lately"] and d["lately"]["cards"]:
        out += ["", f"Its cards since {d['lately']['since']} ({d['lately']['recent']} lists, against {d['lately']['before']} before)"]
        out += [f"  {c['card']} ({c['board']}): {_went(c)}" for c in d["lately"]["cards"]]
    c = d["compare"]
    if c and c["n"] >= FEW:
        out += ["", f"Your list beside {c['n']} of theirs"]
        out += [f"  {_share(r, 'plays', 'share')} play {r['card']} ({r['board']}), usually {r['copies']}; you don't" for r in c["missing"]]
        out += [f"  you play {r['mine']} {r['card']} ({r['board']}); {_share(r, 'plays', 'share')} do" for r in c["rare"]]
        out += [f"  you play {r['mine']} {r['card']} ({r['board']}); {_share(r, 'times', 'agree')} play {r['copies']}" for r in c["counts"]]
    if d["finishes"]:
        out += ["", "Newest good results" + (", and what each changed from the consensus list" if d["usual"]["n"] >= FEW else "")]
        for f in d["finishes"]:
            out.append(f"  {f['date']}  {f['place'] or f['record']:<5} {f['player']}, {f['event']}")
            for board, moves in (f["changes"] or {}).items():
                more = [f"{sign}{n} {card}" for sign, k in (("+", "up"), ("-", "down")) for n, card in (moves or {}).get(k, [])]
                out += [f"      {board}: {', '.join(more)}"] if more else []
    if d["moved"] and d["moved"]["decks"]:
        out += ["", f"What's moved since {d['moved']['since']}"]
        out += [f"  {r['name']}: {r['was']}% to {r['now']}%" for r in d["moved"]["decks"]]
    if d["adopted"]:
        out += ["", "Cards decks have added or cut"]
        out += [f"  {r['card']} ({r['board']}): " + "; ".join(f"{x['name']} {_went(x)}" for x in r["decks"]) for r in d["adopted"]]
    return "\n".join(out)


def _went(c):
    return f"{c['was']}% to {c['now']}%" + (f", {c['week']}% in the last week" if c["week"] is not None else "")


def _share(row, many, share):
    """85%, or 5 of 6 where a percentage would make six lists sound like a hundred."""
    return f"{row[share]}%" if row["of"] >= ENOUGH else f"{row[many]} of {row['of']}"


def field_of(view, most=12):
    """The field the page starts from: {deck: share} of the busiest decks lately, or over the window when there's no lately."""
    key = "now" if view["now"] else "share"
    rows = sorted((d for d in view["decks"] if not d["vague"] and (d[key] or 0) > 0), key=lambda d: -d[key])
    return {d["name"]: d[key] for d in rows[:most]}


def main(argv=None):
    from mtg_data.analyze import format_view
    from mtg_data.core.paths import ROOT_DIR, resolve_data_dir, resolve_output_dir
    from mtg_data.sim import formats

    p = argparse.ArgumentParser(prog="mtg prep", description=__doc__.split("\n\n")[0],
                                formatter_class=argparse.RawDescriptionHelpFormatter)  # fmt: skip
    p.add_argument("--format", default=os.environ.get("MTG_FORMAT", "Standard"))
    p.add_argument("--deck", help="the deck you're playing")
    p.add_argument("--list", metavar="FILE", help="your list, as Moxfield, MTGO or Arena exports it")
    p.add_argument("--json", action="store_true")
    a = p.parse_args(argv)
    if formats.profile(a.format) is None:
        p.error(f"no format called {a.format!r}. Known: {', '.join(formats.known())}")
    a.format = formats.profile(a.format)["name"]  # "standard" is Standard, and it's Standard's deck that was saved
    deck, text, cards = a.deck, None, None
    if a.list:
        try:
            with open(a.list, encoding="utf-8-sig", errors="replace") as fh:
                text = fh.read()
        except OSError as e:
            p.error(f"can't read {a.list}: {e.strerror}")
    if not deck and not text:
        had = saved(a.format)
        deck, text, cards = had["deck"], had["list"], had["cards"]
    data = resolve_data_dir(a.format, ROOT_DIR)
    pool = format_view.read(a.format, data)
    view = format_view.build(a.format, data, pool=pool)
    try:
        got = build(a.format, view, pool, deck, text, data, resolve_output_dir(a.format, ROOT_DIR), cards)
    except TooLong as e:
        p.error(str(e))
    if got["deck"] and all(d["name"] != got["deck"] for d in view["decks"]):  # too rare for the page until it's yours
        view = format_view.build(a.format, data, pool=pool, keep=(got["deck"],))
    print(json.dumps(got, ensure_ascii=False) if a.json else console(got, view, field_of(view)))
    if a.deck and not got["deck"]:
        names = {n.lower(): n for n in got["decks"]}
        near = [names[n] for n in difflib.get_close_matches(a.deck.lower(), names, 3, 0.65)]
        print(f"\nDid you mean {' or '.join(near)}?" if near else "\nformat-view lists the decks.", file=sys.stderr)
    return 0 if got["deck"] or not (deck or text) else 1


if __name__ == "__main__":
    sys.exit(main())
