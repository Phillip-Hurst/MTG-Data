"""
What the next rotation takes: from the format, from each deck, and from your list.

    python mtg.py rotation --format Standard                 what leaves, which decks lose most and least, mana, answers
    python mtg.py rotation --list mydeck.txt                 what your own list loses, and who stays to do each job
    python mtg.py rotation --deck "Dimir Midrange"           the same for one deck, from its players' lists
    python mtg.py rotation --csv out                         every leaving card and every deck, as CSV files
    python mtg.py rotation --write                           save it as a note

config/rotations.json names the sets. Card printings come from MTGJSON (the file deck-sim keeps), so a card reprinted in
a set that stays is counted as staying, and one reprinted only in a Commander deck isn't.

Three choices here, each because the obvious way misleads:

    one vote each   a pilot who posts 12 lists counts once. On 2026-12-27 the deck losing the most cards was 34 lists by
                    six people, so a deck needs TEN pilots to be ranked.
    spells first    decks rank on the nonland cards they lose. Lands are beside them: most have another land to step
                    in, and Dimir Uldaros loses more lands than spells.
    no forecast     it doesn't say which decks survive or which cards will rise. Tested on the five rotations from 2020 to 2025,
                    neither the number of cards a deck lost, nor the slots left open, nor its matchups told them apart
                    well enough to publish (docs/rotation.md).
"""

import argparse
import collections
import csv
import datetime as dt
import difflib
import json
import os
import re
import sys

from mtg_data.analyze import format_view
from mtg_data.analyze import pool as pools
from mtg_data.core import era
from mtg_data.core.paths import CONFIG_DIR, ROOT_DIR, resolve_data_dir, resolve_output_dir
from mtg_data.core.stats import only_colours
from mtg_data.sim import cardpool, formats

TEN = 10  # pilots a deck needs before it's ranked
CORE = 0.5  # a card this share of a deck's pilots play is part of the deck
SHOWN = 1.0  # % of players: a leaving card under it is in the CSV and not on the screen
PAIRS = ("WU", "UB", "BR", "RG", "WG", "WB", "UR", "BG", "WR", "UG")

# What a card is there to do, read from its rules: (job, what the text says, the most mana it can ask for, the types that
# count). Each is a thing decks plan around, so what matters is whether anything that stays does it for the same mana.
SPELL = ("Instant", "Sorcery")
JOBS = (
    ("Stops enters triggers", r"entering(?: the battlefield)? don't cause", None, None),
    (
        "Graveyard hate",
        r"exile all graveyards|exile each opponent's graveyard|exile target card from a graveyard|exile target player's graveyard|graveyard from anywhere, exile it instead|exiles? [^.]*their graveyard",
        3,
        None,
    ),
    (
        "Kills any creature, 2 mana or less",
        r"(?:destroy|exile) (?:up to one )?target (?:creature|nonland permanent)(?: or planeswalker|, enchantment, or planeswalker)?(?: an opponent controls)?\.",
        2,
        SPELL,
    ),
    ("Counters any spell, 3 mana or less", r"counter target spell(?: unless|\.)", 3, SPELL),
    ("Counters big spells and nothing else", r"counter target spell with mana value [4-9] or greater", 3, SPELL),
    (
        "Sweeps the board",
        r"(?:destroy|exile) (?:all|each) (?:other )?(?:artifacts and )?(?:creatures?|nonland permanents?)\b(?! with flying| if)|destroy those creatures|airbend all other creatures|damage to each creature(?! with flying)|each creature gets -|all creatures get -",
        None,
        None,
    ),
    (
        "Makes your spells uncounterable",
        r"(?:spells you control|that spell|spells you cast|spell you cast this turn|spells and abilities) can't be countered",
        None,
        None,
    ),
    ("Stops lifegain", r"players can't gain life|opponents can't gain life", None, None),
    (
        "Punishes nonbasic lands",
        r"number of nonbasic lands|nonbasic lands? (?:enter|don't untap|are )|destroy target nonbasic land",
        None,
        None,
    ),
)
_MANA = re.compile(r"\{([^}]+)\}")


def _worth(cost):
    """The mana in a cost: {1}{U} is 2. X is nothing until somebody pays for it."""
    return sum(int(x) if x.isdigit() else 0 if x == "X" else 1 for x in _MANA.findall(cost or ""))


def asks(face, says):
    """The mana a card asks for to do what says matches. Three Steps Ahead is printed at {U} and counters a spell for {U}
    plus {1}{U}; Countersculpt wants a Jace or {1} more. The dearer way counts, since the other isn't always there."""
    text, base = (face.get("text") or "").lower(), _worth(face.get("manaCost"))
    if "spree" in text:
        ways = re.findall(r"\+ ((?:\{[^}]+\})+) \u2014 ([^\n]*)", text)
        return base + min((_worth(c.upper()) for c, does in ways if re.search(says, does)), default=0)
    more = re.search(r"as an additional cost to cast this spell, [^.]*?pay ((?:\{[^}]+\})+)", text)
    return base + (_worth(more[1].upper()) if more and "you may" not in more[0] else 0)


class NoRotation(Exception):
    pass


def _on_file(path=None):
    with open(path or os.path.join(CONFIG_DIR, "rotations.json"), encoding="utf-8") as fh:
        return json.load(fh)["formats"]


def on_file():
    """The formats that rotate, of the ones this plugin has."""
    return list(_on_file())


def set_names(turn):
    """The leaving sets, by name where the set list has one."""
    known = {s["code"]: s["name"] for s in era.load_sets() if s.get("code")}
    return [known.get(c) or (turn.get("names") or {}).get(c) or c for c in turn["leaves"]]


def upcoming(fmt, today=None, path=None):
    """The rotation to report on: the next one, or the latest if none is ahead."""
    got = _on_file(path)
    rows = next((v for k, v in got.items() if k.lower() == fmt.lower()), None)
    if not rows:
        raise NoRotation(f"{fmt} has no rotation on file. config/rotations.json has {', '.join(got)}.")
    today = today or dt.date.today().isoformat()
    rows = sorted(rows, key=lambda r: r["tabletop"])
    return next((r for r in rows if r["tabletop"] >= today), rows[-1])


class Cards:
    """The format's cards and which side of the rotation each is on."""

    def __init__(self, atomic, turn, fmt="Standard"):
        self.index, self.turn, self.fmt = cardpool.Index(atomic), turn, fmt.lower()
        self.out, self.stay = set(turn["leaves"]), set(turn["stays"]) | set(turn.get("joins") or ())
        self._side = {}

    def face(self, name):
        key = self.index.resolve(name)
        return self.index.atomic[key][0] if key else None

    def faces(self, name):
        key = self.index.resolve(name)
        return self.index.atomic[key] if key else []

    def side(self, name):
        """leaves, stays, basic, or unknown: a card we can't place is never quietly counted as staying."""
        if name not in self._side:
            self._side[name] = self._place(name)
        return self._side[name]

    def _place(self, name):
        if name in cardpool.BASICS:
            return "basic"
        sets = {s for f in self.faces(name) for s in f.get("printings") or ()}
        return "stays" if sets & self.stay else "leaves" if sets & self.out else "unknown"

    def leaves(self, name):
        return self.side(name) == "leaves"

    def land(self, name):
        return "Land" in ((self.face(name) or {}).get("type") or "")

    def pair(self, name):
        """The two colours a land makes, as one of PAIRS, or None."""
        f = self.face(name) or {}
        made = set(f.get("producedMana") or ()) & set("WUBRG")
        return next((p for p in PAIRS if set(p) == made), None) if "Land" in (f.get("type") or "") else None

    def jobs(self, name):
        faces = self.faces(name)
        text = " ".join((f.get("text") or "") for f in faces).replace("\n", " ").lower()
        types = (faces[0].get("type") or "") if faces else ""
        return [
            job
            for job, says, most, kinds in JOBS
            if re.search(says, text)
            and (kinds is None or any(k in types for k in kinds))
            and (most is None or min(asks(f, says) for f in faces) <= most)
        ]

    def cost(self, name):
        """The most mana any of its jobs asks for."""
        faces, jobs = self.faces(name), self.jobs(name)
        return max((min(asks(f, says) for f in faces) for job, says, _m, _k in JOBS if job in jobs), default=0)

    def standing(self, name):
        """legal, banned, not legal here, or not a card we know."""
        f = self.face(name)
        if f is None:
            return "not a card on file"
        got = (f.get("legalities") or {}).get(self.fmt)
        return (
            "legal"
            if got == "Legal" or name in cardpool.BASICS
            else "banned"
            if got == "Banned"
            else f"not legal in {self.fmt.title()}"
        )

    def legal(self):
        """Every card legal today, by name."""
        return [k for k, fs in self.index.atomic.items() if (fs[0].get("legalities") or {}).get(self.fmt) == "Legal"]


# ------------------------------------------------------------------------------------------------- counting


def _votes(lists):
    """[(list, weight)]: each pilot's lists share one vote."""
    n = collections.Counter(_who(x) for x in lists)
    return [(x, 1 / n[_who(x)]) for x in lists]


def _who(x):
    return x.player.strip().lower() if x.player else x.url


def _rates(lists):
    """({card: % of pilots, main or side}, {card: main}, {card: side}, {card: copies a pilot}, pilots)"""
    either, main, side, copies = (collections.Counter() for _ in range(4))
    votes = _votes(lists)
    n = sum(w for _x, w in votes)
    for x, w in votes:
        a, b = _fronts(x.main), _fronts(x.side)
        for c in a.keys() | b.keys():
            either[c] += w
            copies[c] += w * (a.get(c, 0) + b.get(c, 0))
        for c in a:
            main[c] += w
        for c in b:
            side[c] += w
    pct = lambda got: {c: 100 * v / n for c, v in got.items()} if n else {}  # noqa: E731
    return pct(either), pct(main), pct(side), {c: v / n for c, v in copies.items()} if n else {}, round(n)


def _fronts(board):
    out = collections.Counter()
    for card, k in (board or {}).items():
        out[pools.front(card)] += int(k)
    return out


def loses(main, side, cards):
    """What one list loses: {spells, lands, side} in copies."""
    main, side = _fronts(main), _fronts(side)
    gone = {c: k for c, k in main.items() if cards.leaves(c)}
    lands = sum(k for c, k in gone.items() if cards.land(c))
    return dict(spells=sum(gone.values()) - lands, lands=lands, side=sum(k for c, k in side.items() if cards.leaves(c)))


def _mean(got, key):
    """The average of one of loses()'s counts over [(counts, weight)]."""
    total = sum(w for _g, w in got)
    return round(sum(g[key] * w for g, w in got) / total, 1) if total else 0.0


def deck_rows(lists, cards):
    """[{name, lists, pilots, spells, lands, side, low, high, ranked, gone}], most nonland copies lost first."""
    by = collections.defaultdict(list)
    for x in lists:
        if x.name and x.main and not only_colours(x.name):
            by[x.name].append(x)
    rows = []
    for name, those in by.items():
        votes = _votes(those)
        n = sum(w for _x, w in votes)
        got = [(loses(x.main, x.side, cards), w) for x, w in votes]
        boarded = [g for g, (x, _w) in zip(got, votes, strict=True) if x.side]  # some sites have a maindeck and no more
        each = sorted(g["spells"] for g, _w in got)
        rows.append(
            dict(
                name=name,
                lists=len(those),
                pilots=round(n),
                spells=_mean(got, "spells"),
                lands=_mean(got, "lands"),
                side=_mean(boarded, "side"),
                low=each[len(each) // 10],
                high=each[-1 - len(each) // 10],
                ranked=n >= TEN - 1e-9,
                colours=_deck_colours(votes, n, cards),
                gone=_gone(votes, n, cards),
            )
        )
    rows.sort(key=lambda r: (-r["spells"], -r["lands"], r["name"]))
    return rows


def _deck_colours(votes, n, cards):
    """The colours of the spells at least half a deck's pilots play: one pilot's splash isn't the deck's."""
    plays = collections.Counter()
    for x, w in votes:
        for c in _fronts(x.main):
            plays[c] += w
    return "".join(sorted(_colours([c for c, k in plays.items() if k >= CORE * n], cards), key="WUBRG".index))


def _gone(votes, n, cards):
    """The leaving cards a deck's pilots play: [{card, plays: %, copies, land, board}], the most copies first."""
    plays, copies, where = collections.Counter(), collections.Counter(), collections.defaultdict(collections.Counter)
    for x, w in votes:
        for board, name in ((x.main, "main"), (x.side, "side")):
            for c, k in _fronts(board).items():
                if cards.leaves(c):
                    copies[c] += w * k
                    where[c][name] += w * k
        for c in _fronts(x.main).keys() | _fronts(x.side).keys():
            if cards.leaves(c):
                plays[c] += w
    out = [
        dict(
            card=c,
            plays=round(100 * plays[c] / n),
            copies=round(k / n, 1),
            main=round(where[c]["main"] / n, 1),
            land=cards.land(c),
            board=where[c].most_common(1)[0][0],
        )
        for c, k in copies.items()
    ]
    return sorted(out, key=lambda r: (-r["copies"], r["card"]))


def card_rows(lists, recent, cards):
    """Every leaving card anybody plays, most-played first, with the decks it's in."""
    either, main, side, copies, _n = _rates(lists)
    now = _rates(recent)[0]
    homes = collections.defaultdict(collections.Counter)
    for x, w in _votes(lists):
        for c in _fronts(x.main).keys() | _fronts(x.side).keys():
            if x.name and cards.leaves(c):
                homes[c][x.name] += w
    out = []
    for c, share in either.items():
        if not cards.leaves(c):
            continue
        f = cards.face(c) or {}
        out.append(
            dict(
                card=c,
                sets=sorted(set(f.get("printings") or ()) & cards.out),
                type=f.get("type") or "",
                cost=f.get("manaCost") or "",
                land=cards.land(c),
                play=round(share, 1),
                seen=share >= SHOWN,
                main=round(main.get(c, 0), 1),
                side=round(side.get(c, 0), 1),
                now=round(now.get(c, 0), 1),
                copies=round(copies[c], 2),
                decks=[d for d, _k in homes[c].most_common(3)],
            )
        )
    return sorted(out, key=lambda r: (-r["play"], r["card"]))


def mana_rows(lists, cards):
    """For each colour pair: the copies of its two-colour lands played now, the share that leaves, and the lands on each side."""
    copies = _rates(lists)[3]
    legal = collections.defaultdict(lambda: ([], []))
    for name in cards.legal():
        p = cards.pair(name)
        if p:
            legal[p][cards.leaves(name)].append(name)
    out = []
    for p in PAIRS:
        played = {c: k for c, k in copies.items() if cards.pair(c) == p}
        total, gone = sum(played.values()), sum(k for c, k in played.items() if cards.leaves(c))
        top = lambda leave: [c for c in sorted(played, key=lambda c: (-played[c], c)) if cards.leaves(c) is leave]  # noqa: E731, B023
        out.append(
            dict(
                pair=p,
                copies=round(total, 2),
                leaving=round(100 * gone / total) if total else None,
                lands_now=sum(map(len, legal[p])),
                lands_after=len(legal[p][0]),
                gone=top(True),
                left=top(False),
            )
        )
    return sorted(out, key=lambda r: -(r["leaving"] or 0))


def job_rows(lists, cards):
    """For each job: copies a pilot plays now, the share that leaves, and what stays to do it, played or not."""
    copies = _rates(lists)[3]
    does = collections.defaultdict(list)
    for name in sorted({pools.front(c) for c in cards.legal()} | copies.keys()):
        for job in cards.jobs(name):
            does[job].append(name)
    out = []
    for job, _says, _most, _kinds in JOBS:
        those = does[job]
        total, gone = sum(copies.get(c, 0) for c in those), sum(copies.get(c, 0) for c in those if cards.leaves(c))
        order = sorted(those, key=lambda c: (-copies.get(c, 0), c))
        out.append(
            dict(
                job=job,
                copies=round(total, 2),
                leaving=round(100 * gone / total) if total else None,
                gone=[c for c in order if cards.leaves(c) and copies.get(c)],
                left=[c for c in order if cards.side(c) == "stays" and copies.get(c)],
                unplayed=sorted(c for c in those if cards.side(c) == "stays" and not copies.get(c)),
            )
        )
    return out


def instead(card, colours, cards, copies, most=3):
    """Cards that stay, do one of the same jobs for no more than a mana extra, and fit the deck's colours: most played first."""
    jobs = set(cards.jobs(card))
    if not jobs:
        return []
    can = [
        c
        for c in copies
        if cards.side(c) == "stays"
        and jobs & set(cards.jobs(c))
        and set((cards.face(c) or {}).get("colorIdentity") or ()) <= colours
        and cards.cost(c) <= cards.cost(card) + 1
    ]
    return sorted(can, key=lambda c: (-copies[c], c))[:most]


def _colours(board, cards):
    return {c for card in board if not cards.land(card) for c in (cards.face(card) or {}).get("colors") or ()}


def own(text, cards, copies):
    """What a pasted list loses: {spells, lands, side, rows: [{n, card, board, land, instead}], wrong, unread}. wrong: cards
    that can't be played now, whatever rotates, and why. unread: lines nobody could read, so nothing goes missing quietly."""
    got = cardpool.split_trailing_sideboard(cardpool.parse_decklist(text))  # MTGO's export has no Sideboard line
    for board in ("main", "side"):
        got[board] = {c: n for c, n in got[board].items() if n > 0}
    if not got["main"]:
        raise ValueError("there's no maindeck in that")
    colours, rows = _colours(got["main"], cards), []
    for board in ("main", "side"):
        for card, n in got[board].items():
            name = pools.front(card)
            if cards.leaves(name):
                rows.append(
                    dict(
                        n=n,
                        card=name,
                        board=board,
                        land=cards.land(name),
                        instead=instead(name, colours, cards, copies),
                    )
                )
    stands = {c: cards.standing(pools.front(c)) for b in ("main", "side") for c in got[b]}
    return dict(
        loses(got["main"], got["side"], cards),
        rows=rows,
        wrong={c: why for c, why in sorted(stands.items()) if why != "legal"},
        unread=cardpool.unread(text),
        size=sum(got["main"].values()),
    )


def played(pool):
    """{card: copies a player plays now, main or side}: what instead() ranks by."""
    return _rates(pools.countable([x for x in pool.lists if x.main]))[3]


def build(fmt, pool, cards):
    """Everything above for one format's pool."""
    lists = pools.countable([x for x in pool.lists if x.main])
    oldest, newest = (f((x.date for x in lists), default=None) for f in (min, max))
    line = (dt.date.fromisoformat(newest) - dt.timedelta(days=pools.RECENT - 1)).isoformat() if newest else ""
    recent = [x for x in lists if x.date >= line]
    played = gone = 0
    for x, w in _votes(lists):
        for c, k in _fronts(x.main).items():
            if cards.side(c) != "basic":
                played, gone = played + w * k, gone + w * k * cards.leaves(c)
    unknown = sorted({c for x in lists for c in (*_fronts(x.main), *_fronts(x.side)) if cards.side(c) == "unknown"})
    legal = cards.legal()
    return dict(
        format=fmt,
        turn=cards.turn,
        lists=len(lists),
        pilots=len({_who(x) for x in lists}),
        oldest=oldest,
        newest=newest,
        since=line,
        legal=len(legal),
        leaving=sum(cards.leaves(c) for c in legal),
        field=round(100 * gone / played, 1) if played else None,
        cards=card_rows(lists, recent, cards),
        decks=deck_rows(lists, cards),
        mana=mana_rows(lists, cards),
        jobs=job_rows(lists, cards),
        unknown=unknown,
    )


# ------------------------------------------------------------------------------------------------- printing


def _some(names, most=4):
    return (
        ", ".join(names[:most]) + (f" and {len(names) - most} more" if len(names) > most else "")
        if names
        else "nothing"
    )


def console(v, top=30):
    t = v["turn"]
    out = [
        f"{v['format']}: rotation with {t['name']}, {t['tabletop']} on paper and {t['arena']} on Arena",
        f"  {v['leaving']:,} of {v['legal']:,} legal cards leave ({', '.join(t['leaves'])}), and {v['field']}% of the nonbasic cards in maindecks",
        f"  from {v['lists']:,} lists by {v['pilots']:,} players, {v['oldest']} to {v['newest']}. Each player counts once, so a card's share is of lists with one vote a player.",
        "",
        f"  {'leaving':<30}{'players':>8}{'main':>7}{'side':>7}{'2 weeks':>9}  most in",
    ]
    shown = [r for r in v["cards"] if r["seen"]]
    out += [
        f"  {r['card'][:29]:<30}{r['play']:>7.0f}%{r['main']:>6.0f}%{r['side']:>6.0f}%{r['now']:>8.0f}%  {', '.join(r['decks'][:2])}"
        for r in shown[:top]
    ]
    more = len(v["cards"]) - len(shown[:top])
    if more:
        out.append(f"  and {more} more that somebody plays: --csv writes them all")
    out += ["", f"  {'deck':<32}{'players':>8}{'spells lost':>12}{'lands':>7}{'side':>6}  the spells"]
    for r in (r for r in v["decks"] if r["ranked"]):
        core = [
            f"{g['main']:.0f} {g['card']}"
            for g in sorted(r["gone"], key=lambda g: (-g["main"], g["card"]))
            if not g["land"] and g["main"] >= 0.5 and g["plays"] >= 100 * CORE
        ]
        out.append(
            f"  {r['name'][:31]:<32}{r['pilots']:>8}{r['spells']:>12}{r['lands']:>7}{r['side']:>6}  {_some(core, 3)}"
        )
    few = [r for r in v["decks"] if not r["ranked"] and r["lists"] >= 10]
    if few:
        out.append(
            f"  Under {TEN} players, so not ranked: "
            + ", ".join(f"{r['name']} ({r['pilots']}, loses {r['spells']})" for r in few)
        )
    out += ["", f"  {'mana':<8}{'leaves':>7}  gone, then what's left"]
    out += [
        f"  {r['pair']:<8}{r['leaving']:>6}%  {_some(r['gone'], 3)}; {_some(r['left'], 3)}"
        for r in v["mana"]
        if r["leaving"] is not None
    ]
    out += ["", f"  {'job':<38}{'leaves':>7}  what stays"]
    out += [
        f"  {r['job']:<38}{str(r['leaving']) + '%' if r['leaving'] is not None else '-':>7}  {_some(r['left'], 3)}"
        for r in v["jobs"]
    ]
    if v["unknown"]:
        out += ["", f"  ! Not counted either way, because no printing on file places them: {_some(v['unknown'], 8)}"]
    return "\n".join(out)


def own_console(r, turn, name="Your list"):
    out = [
        f"{name} loses {r['spells']} spells and {r['lands']} lands of its {r['size']}, and {r['side']} of its sideboard, on {turn['tabletop']} ({turn['arena']} on Arena).",
        "",
    ]
    for g in r["rows"]:
        where = " (side)" if g["board"] == "side" else ""
        out.append(
            f"  {g['n']} {g['card']}{where}"
            + (f"   stays and does the job: {', '.join(g['instead'])}" if g["instead"] else "")
        )
    if r["wrong"]:
        out += ["", "  ! Can't be played now: " + "; ".join(f"{c} ({why})" for c, why in r["wrong"].items())]
    if r["unread"]:
        out += ["", "  ! Couldn't read, so not counted: " + "; ".join(repr(line[:60]) for line in r["unread"][:8])]
    return "\n".join(out)


def deck_console(r, cards, copies, turn):
    """One deck's losses, from its players' lists."""
    out = [
        f"{r['name']} loses {r['spells']} spells and {r['lands']} lands of its maindeck, and {r['side']} of its sideboard, on {turn['tabletop']}.",
        f"  {r['lists']} lists by {r['pilots']} players; most lose {r['low']} to {r['high']} spells.",
        "",
    ]
    colours = set(r["colours"])
    for g in r["gone"]:
        if g["plays"] < 10:
            continue
        also = instead(g["card"], colours, cards, copies)
        out.append(
            f"  {g['copies']:>4} {g['card']:<30}{g['plays']:>4}%{' side' if g['board'] == 'side' else '':<6}"
            + (f"stays and does the job: {', '.join(also)}" if also else "")
        )
    return "\n".join(line.rstrip() for line in out)


def note(v):
    """The same as a note for the vault."""
    t = v["turn"]
    out = [
        "---",
        "author: claude",
        "type: solution",
        f"date: {dt.date.today().isoformat()}",
        "tags: [mtg, rotation]",
        "---",
        "",
        f"# {v['format']} rotation, {t['name']}",
        "",
        f"{t['tabletop']} on paper, {t['arena']} on Arena. {v['leaving']:,} of {v['legal']:,} legal cards leave, and {v['field']}% of the nonbasic cards in maindecks. "
        f"From {v['lists']:,} lists by {v['pilots']:,} players, {v['oldest']} to {v['newest']}; each player counts once.",
        "",
        "## Decks, most nonland cards lost first",
        "",
        "| Deck | Players | Spells lost | Most lists | Lands | Side |",
        "|---|---:|---:|---:|---:|---:|",
    ]
    out += [
        f"| {r['name']} | {r['pilots']} | {r['spells']} | {r['low']}-{r['high']} | {r['lands']} | {r['side']} |"
        for r in v["decks"]
        if r["ranked"]
    ]
    out += [
        "",
        "## Leaving cards",
        "",
        "| Card | Set | Players | Main | Side | 2 weeks | Most in |",
        "|---|---|---:|---:|---:|---:|---|",
    ]
    out += [
        f"| {r['card']} | {'/'.join(r['sets'])} | {r['play']}% | {r['main']}% | {r['side']}% | {r['now']}% | {', '.join(r['decks'][:2])} |"
        for r in v["cards"]
        if r["seen"]
    ]
    out += ["", "## Two-colour lands", "", "| Pair | Played copies leaving | Gone | Left |", "|---|---:|---|---|"]
    out += [
        f"| {r['pair']} | {r['leaving']}% | {_some(r['gone'])} | {_some(r['left'])} |"
        for r in v["mana"]
        if r["leaving"] is not None
    ]
    out += ["", "## Jobs", "", "| Job | Played copies leaving | Gone | Stays |", "|---|---:|---|---|"]
    out += [
        f"| {r['job']} | {r['leaving']}% | {_some(r['gone'])} | {_some(r['left'])} |"
        for r in v["jobs"]
        if r["leaving"] is not None
    ]
    return "\n".join(out) + "\n"


def _read(path):
    """A list as text, from a file or, for -, from what's piped in. PowerShell's > writes UTF-16, and an old Notepad file is
    cp1252, where one accent stops UTF-8."""
    if path == "-":
        raw = getattr(sys.stdin, "buffer", sys.stdin).read()
    else:
        with open(path, "rb") as fh:
            raw = fh.read()
    if isinstance(raw, str):
        return raw
    if raw.startswith((b"\xff\xfe", b"\xfe\xff")):
        return raw.decode("utf-16")
    try:
        return raw.decode("utf-8-sig")
    except UnicodeDecodeError:
        return raw.decode("cp1252", errors="replace")


def find(rows, name):
    """(the deck by that name, however it's hyphenated, or None; the closest names if there isn't one)."""
    key = lambda n: re.sub(r"[^a-z0-9]+", " ", n.lower()).strip()  # noqa: E731
    by = {key(r["name"]): r for r in rows}
    if key(name) in by:
        return by[key(name)], []
    return None, [by[k]["name"] for k in difflib.get_close_matches(key(name), by, n=3, cutoff=0.5)]


def write_csv(v, folder):
    os.makedirs(folder, exist_ok=True)
    slug, paths = format_view.slug(v["format"]), []
    for name, rows, cols in (
        ("cards", v["cards"], ("card", "sets", "type", "cost", "play", "main", "side", "now", "copies", "decks")),
        ("decks", v["decks"], ("name", "lists", "pilots", "ranked", "spells", "low", "high", "lands", "side")),
    ):
        path = os.path.join(folder, f"rotation_{slug}_{name}.csv")
        with open(path, "w", newline="", encoding="utf-8-sig") as fh:
            w = csv.writer(fh)
            w.writerow(cols)
            w.writerows([["; ".join(r[c]) if isinstance(r[c], list) else r[c] for c in cols] for r in rows])
        paths.append(path)
    return paths


def main(argv=None):
    p = argparse.ArgumentParser(
        prog="mtg rotation", description=__doc__.split("\n\n")[0], formatter_class=argparse.RawDescriptionHelpFormatter
    )
    p.add_argument("--format", default=os.environ.get("MTG_FORMAT", "Standard"))
    p.add_argument("--since", default="era", help="era (default), last (this era and the one before), month or a date")
    one = p.add_mutually_exclusive_group()
    one.add_argument("--deck", help="one deck's losses")
    one.add_argument("--list", metavar="FILE", help="your own list's losses (- reads what you paste)")
    p.add_argument("--top", type=int, default=30, help="how many leaving cards to print")
    p.add_argument("--csv", metavar="DIR", help="also write every leaving card and deck as CSV")
    p.add_argument("--json", action="store_true")
    p.add_argument("--write", action="store_true", help="save [C] Rotation <set>.md")
    a = p.parse_args(argv)
    if formats.profile(a.format) is None:
        p.error(f"no format called {a.format!r}. Known: {', '.join(formats.known())}")
    if a.since not in ("era", "last", "month") and era.parse_date(a.since) is None:
        p.error(f"--since takes era, last, month or a date like 2026-11-10, not {a.since!r}")
    if a.top < 1:
        p.error("--top takes 1 or more")
    data_dir = resolve_data_dir(a.format, ROOT_DIR)
    try:
        cards = Cards(cardpool.load_atomic(data_dir), upcoming(a.format), a.format)
    except (NoRotation, RuntimeError) as e:
        print(f"rotation: {e}", file=sys.stderr)
        return 1
    pool = format_view.read(a.format, data_dir, since=a.since)
    v = build(a.format, pool, cards)
    if not v["lists"]:
        print(f'No {a.format} lists in that window. Run: python mtg.py refresh --format "{a.format}"', file=sys.stderr)
        return 1
    copies = played(pool)
    if a.list is not None:
        try:
            text = _read(a.list)
            got = own(text, cards, copies)
        except (OSError, ValueError) as e:
            print(f"rotation: can't read that list: {e}", file=sys.stderr)
            return 1
        print(json.dumps(got, ensure_ascii=False) if a.json else own_console(got, v["turn"]))
        return 0
    if a.deck is not None:
        row, close = find(v["decks"], a.deck)
        if row is None:
            most = [r["name"] for r in sorted(v["decks"], key=lambda r: (-r["pilots"], r["name"]))[:12]]
            hint = f"Did you mean {' or '.join(close)}?" if close else f"The most played: {', '.join(most)}"
            print(f"No deck called {a.deck!r}. {hint}", file=sys.stderr)
            return 1
        print(json.dumps(row, ensure_ascii=False) if a.json else deck_console(row, cards, copies, v["turn"]))
        return 0
    print(json.dumps(v, ensure_ascii=False) if a.json else console(v, a.top))
    if v["turn"]["tabletop"] < dt.date.today().isoformat():
        print(
            f"rotation: that one happened on {v['turn']['tabletop']}. Add the next to config/rotations.json.",
            file=sys.stderr,
        )
    try:
        return _save(v, a)
    except OSError as e:
        print(f"rotation: couldn't write that: {e}", file=sys.stderr)
        return 1


def _save(v, a):
    if a.csv:
        for path in write_csv(v, a.csv):
            print(f"  wrote {path}", file=sys.stderr if a.json else sys.stdout)
    if a.write:
        path = os.path.join(
            resolve_output_dir(a.format, ROOT_DIR), f"[C] Rotation {re.sub(r'[^A-Za-z0-9 ]', '', v['turn']['name'])}.md"
        )
        with open(path, "w", encoding="utf-8", newline="\n") as fh:
            fh.write(note(v))
        print(f"  wrote {path}", file=sys.stderr if a.json else sys.stdout)
    return 0


if __name__ == "__main__":
    sys.exit(main())
