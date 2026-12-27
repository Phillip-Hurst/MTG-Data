"""
builds: does one deck name hold two decks?

Sources agreeing on a name says they drew the line in the same place, and nothing about whether it's the right place. On
2026-12-25 every one of them called two different decks Dimir Control: 126 of its 205 lists were Dimir Uldaros, and the
two share under half their cards. So a name has to pass a second test, which is about the cards alone:

    split()      two groups under one name, each alike inside and unlike the other, told apart by cards one always plays
                 and the other never does
    apart()      two that share under half their cards are two decks, and are named apart with nobody asked (Phill,
                 2026-12-26: "the tool could name without my sign off using that second check")
    look()       two that share more than that stay one deck, with the builds shown inside it
    questions()  the few a person should settle: builds, or a pair of names, big enough to change what they'd prepare for

An answer is a rule (classify/card_rules.py) and settles every list like it, now and later.
"""

import bisect
import collections

from mtg_data.analyze import pool as pools
from mtg_data.classify import colours
from mtg_data.core.stats import only_colours

LEAST = 20  # lists under a name before it's tested
EACH = 8  # lists in the smaller build
PILOTS = 3  # and people playing it: one person's pet deck is a pet deck
APART = 0.2  # how much more alike a build's lists are to each other than to the other build's
SHARED = 0.7  # two builds sharing more of their cards than this are one deck with options
HALF = 0.5  # and two sharing less than this are two decks
ALWAYS, NEVER = 0.9, 0.1  # a card tells the builds apart when this many of one play it and this few of the other
SAMPLE = 25
MOVES = 1.0  # points of the last two weeks' lists: less than this and nobody's preparation changes
ASK = 3  # questions at once


def _alike(a, b):
    got = sorted(len(x & y) / max(len(x), len(y), 1) for x in a for y in b if x is not y)
    return got[len(got) // 2] if got else 0.0


def _some(rows):
    return rows[:: max(1, len(rows) // SAMPLE)][:SAMPLE]


def split(lists, attrs):
    """Two builds among one deck's lists, or None: dict(most=[index], other=[index], most_plays=[card], other_plays=[card],
    shared=how much of their cards they have in common). most is the bigger one."""
    if len(lists) < LEAST:
        return None
    cards = [pools.tokens(x.main) for x in lists]
    three = collections.Counter(pools.front(c) for x in lists for c, k in x.main.items() if int(k) >= 3)
    best = None
    for card, k in sorted(three.items()):
        if card in pools.BASICS or colours.is_land(card, attrs) or not EACH <= k <= len(lists) - EACH:
            continue
        a = [i for i, c in enumerate(cards) if (card, 2) in c]
        b = [i for i, c in enumerate(cards) if (card, 0) not in c]
        if min(len(a), len(b)) < EACH:
            continue
        sa, sb = _some([cards[i] for i in a]), _some([cards[i] for i in b])
        across = _alike(sa, sb)
        gap = min(_alike(sa, sa), _alike(sb, sb)) - across
        if across <= SHARED and gap >= APART and (best is None or gap > best[0]):
            best = (gap, sa, sb)
    if best is None:
        return None
    a, b = [], []  # one card found them; the whole list says which each is
    for i, c in enumerate(cards):
        near = [sum(len(c & y) / max(len(c), len(y), 1) for y in s) / len(s) for s in best[1:]]
        (a if near[0] >= near[1] else b).append(i)
    if len(a) < len(b):
        a, b = b, a
    if len(b) < EACH or len({lists[i].player.strip().lower() for i in b}) < PILOTS:
        return None
    tells = _tells(lists, b, a, attrs)
    if not tells:  # nothing the smaller one always plays: there's no rule to be made of it
        return None
    return dict(most=a, other=b, most_plays=_tells(lists, a, b, attrs), other_plays=tells,
                shared=round(_alike(_some([cards[i] for i in a]), _some([cards[i] for i in b])), 2))  # fmt: skip


def _tells(lists, these, those, attrs):
    """The cards nearly all of these lists play and nearly none of those do, the surest first."""

    def plays(rows):
        n = collections.Counter(c for i in rows for c in {pools.front(c) for c in lists[i].main})
        return {c: k / len(rows) for c, k in n.items()}

    here, there = plays(these), plays(those)
    sure = [c for c, k in here.items() if k >= ALWAYS and there.get(c, 0) <= NEVER and c not in pools.BASICS
            and not colours.is_land(c, attrs)]  # fmt: skip
    return sorted(sure, key=lambda c: (there.get(c, 0) - here[c], c))[:4]


def plays_all(x, plays):
    """Does a list play the cards that make a build?"""
    have = {pools.front(c).lower() for c in x.main}
    return all(c.lower() in have for c in plays)


def _themed(got, lists, themes):
    """(theme, "most" or "other") when a person has called one side of a split a theme of the deck, else None. Most of that
    side plays the theme's cards; a list a card short of them is still that build."""
    for theme, plays in themes:
        a, b = (sum(plays_all(lists[i], plays) for i in got[side]) / len(got[side]) for side in ("most", "other"))
        if max(a, b) >= 0.6 and min(a, b) <= NEVER:
            return theme, "most" if a > b else "other"
    return None


def _by_name(lists):
    """{deck: [index]}, for the names that are a deck's."""
    by = collections.defaultdict(list)
    for i, x in enumerate(lists):
        if x.name and x.main and not only_colours(x.name):
            by[x.name].append(i)
    return by


def apart(lists, eras, attrs, rules, more=(), ruled=frozenset()):
    """Name apart the builds under one name that share less than HALF their cards. The bigger one keeps the name. The other
    takes what the sites call it, when two people's lists are called something else, or its colours and a card. ruled: the
    addresses of lists a person has named, which nothing here renames. Returns (lists, {new name: dict(was, plays)})."""
    if not attrs:
        return lists, {}
    out, made = list(lists), {}
    given = [x for x in [*lists, *more] if x.name and x.main and not x.likeness and not only_colours(x.name)]
    for when in sorted({bisect.bisect_right(eras, x.date) for x in lists}):
        era = [i for i, x in enumerate(out) if bisect.bisect_right(eras, x.date) == when]
        for name, rows in sorted(_by_name([out[i] for i in era]).items()):
            rows = [era[i] for i in rows]
            for _again in range(3):  # a name can hold three
                those = [out[i] for i in rows]
                got = split(those, attrs)
                if not got or got["shared"] >= HALF or _themed(got, those, rules.themes(name)):
                    break
                side = [those[i] for i in got["other"]]
                plays = got["other_plays"]
                new = _called(given, name, plays) or pools.working_name(side, lists, attrs, plays)
                made.setdefault(new, dict(was=name, plays=plays))
                for i in got["other"]:
                    if those[i].url.lower() not in ruled:
                        out[rows[i]] = those[i]._replace(name=new, sure=False)
                rows = [rows[i] for i in got["most"]]
    return out, made


def _called(given, name, plays):
    """What the sites call the lists that play these cards, when it isn't this name and two people's lists say so."""
    who = collections.defaultdict(set)
    for x in given:
        if x.name != name and plays_all(x, plays):
            who[x.name].add(x.player.strip().lower())
    best = max(who.items(), key=lambda kv: (len(kv[1]), kv[0]), default=(None, ()))
    return best[0] if len(best[1]) >= 2 else None


def look(pool, attrs, recent=None):
    """{deck: [build, build]} for the decks that hold two: dict(label, plays, lists, pilots, now, wins, losses). label is what a
    person called it, or None. The newest era's lists alone: a deck's versions either side of a set are two sets of cards
    and one deck."""
    lists, out = _this_era(pool), {}
    for name, rows in sorted(_by_name(lists).items()):
        shared, two = sides(pool, name, attrs, [lists[i] for i in rows])
        if two:
            out[name] = [dict(_build(pool, name, rows, recent), label=label, plays=plays, shared=shared) for label, plays, rows in two]
    return out


def _this_era(pool):
    newest = max((x.date for x in pool.lists), default="")
    start = max((d for d in pool.eras if d <= newest), default="")
    return [x for x in pool.lists if x.date >= start]


def sides(pool, name, attrs, lists=None):
    """(how much of their cards the two share in % or None, [(label, the cards only it plays, its lists)] twice) for a deck
    with two builds, else (None, [])."""
    lists = [x for x in _this_era(pool) if x.name == name and x.main] if lists is None else lists
    themes, got = pool.rules.themes(name) if pool.rules else [], split(lists, attrs)
    if got:
        theme = _themed(got, lists, themes)
        return round(100 * got["shared"]), [(theme[0] if theme and theme[1] == s else None, got[f"{s}_plays"], [lists[i] for i in got[s]])
                                            for s in ("most", "other")]  # fmt: skip
    for theme, plays in themes:
        has = [x for x in lists if plays_all(x, plays)]
        if has and len(has) < len(lists):
            return None, [(None, [], [x for x in lists if not plays_all(x, plays)]), (theme, _written(plays, has), has)]
    return None, []


def _written(plays, lists):
    """Cards as they're written in the lists, from the lower case the rules keep."""
    names = {pools.front(c).lower(): pools.front(c) for x in lists for c in x.main}
    return [names.get(c, c) for c in plays]


def _build(pool, name, rows, recent):
    # Who played it where. A larger MTGO event gives only its bracket, so its players are in the lists and not in entries.
    urls = {x.url.lower() for x in rows if x.site == "melee" and x.url}
    mine = {(x.event_url, x.player.strip().lower()) for x in rows if x.site != "melee"}
    mine |= {(tid, p.strip().lower()) for (tid, p), e in pool.entries.items() if (e.get("url") or "").lower() in urls}
    won = lost = 0
    for tid, player, deck, w, l in pool.records:
        if deck == name and (tid, player.strip().lower()) in mine:
            won, lost = won + w, lost + l
    for tid, _date, p1, d1, p2, d2, how in pool.matches:
        if how in ("p1", "p2") and d1 != d2:
            for p, d, side in ((p1, d1, "p1"), (p2, d2, "p2")):
                if d == name and (tid, p.strip().lower()) in mine:
                    won, lost = won + (how == side), lost + (how != side)
    fresh = {id(x) for x in recent or ()}
    return dict(lists=len(rows), pilots=len({x.player.strip().lower() for x in rows}), wins=won, losses=lost,
                now=round(100 * sum(id(x) in fresh for x in rows) / len(fresh), 1) if fresh else None)  # fmt: skip


def questions(builds, alike, now):
    """What's worth asking, the biggest first: dict(kind, id, deck, moves, ...). kind split: is this one deck or two? kind same:
    are these two names one deck? Only the ones that would move a deck by MOVES points of what's being played now."""
    out = []
    for name, sides in builds.items():
        moves = min(b["now"] or 0 for b in sides)
        if moves >= MOVES and not any(b["label"] for b in sides):
            out.append(dict(kind="split", id=f"split:{name}:{sides[1]['plays'][0]}", deck=name, moves=moves, builds=sides))
    share = (now or {}).get("share", {})
    for q, a, b in alike:
        moves = round(min(share.get(a, 0), share.get(b, 0)), 1)
        if moves >= MOVES:
            out.append(dict(kind="same", id=f"same:{a}:{b}", deck=a, other=b, moves=moves, shared=q))
    return sorted(out, key=lambda x: (-x["moves"], x["id"]))[:ASK]
