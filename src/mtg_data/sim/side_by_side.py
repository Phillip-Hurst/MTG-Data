"""
The simulator in your seat: what it does with the turns you really played.

Each turn of yours in a kept Arena game (review/arena.py) is a position: your hand, both boards, both graveyards, both life totals.
Here the simulator is set down in that position and plays the turn, TRIES times, with the cards nobody could see dealt afresh each
time. What it cast is then held against what you cast from the same cards.

    chance    a turn that began with the card in your hand and the mana to cast it
    you       the share of those chances you took
    sim       the share of tries the simulator took, over the same chances
    apart     the difference is more than chance: each game is one piece of evidence, because the turns in a game lean on each other

A difference is a question, not a mistake. You knew the matchup and what they'd shown you. The simulator knows the rules and the
habits it was given. What it's for: finding the cards the simulator pilots wrong, which would skew every run with them in, and the
turns of yours worth a second look.

Not in a position, because the log doesn't say or the engine has no place for it: what was cast face down, what an exiled card is
exiled with, and abilities a card has gained. Cards the engine doesn't know are left out of the position, and the turn says so.
"""

import collections
import concurrent.futures as cf
import datetime as dt
import gzip
import json
import os
import random
import sys

from mtg_data.review import arena
from mtg_data.sim import engine, matchup_lab, standard, strategy

TRIES = 20
FEW = 8  # chances under this say too little to call either way
ELSEWHERE = ("from the graveyard", "from the command zone", "from suspend", "for free", "without paying", "prepared spell", "adventure")
_W = {}


_BLANK = dict(name="token", face="", creature=False, types=(), sub=(), sup=(), kw=set(), mv=0, colors=(), roles=set(), p=None, tough=None, pw=False,
              legendary=False, inst_sorc=False, instant=False, land=None, mdfc=None, text="", g=0, pips=[])  # fmt: skip


class Unplaced(Exception):
    """A position the engine couldn't be put in."""


class _Seat(engine.Game):
    """A game that notes what we cast from hand on our own turn. The engine tells every cast, and not every one goes through on_cast."""

    from_hand = ()

    def tell(s, P, verb, *rest, kind=None):
        if kind == "cast" and verb == "casts" and P is s.us and s.active is P and not any(x in str(y) for y in rest[1:] for x in ELSEWHERE):
            said = str(rest[0])
            name = max((c["face"] for z in (P.hand, P.gy, P.exile, P.lib, [b["card"] for b in P.board]) for c in z if said.startswith(c["face"])), key=len, default=said)
            s.from_hand = (*s.from_hand, name)
        super().tell(P, verb, *rest, kind=kind)


def _land(g, P, x, index, ident, missing):
    key = index.resolve(x["face"])
    if key is None or key not in engine.DB:
        missing.add(x["face"])
        return
    c = engine.card_for(key, ident)
    info = next(iter(c["land"] or ()), None) or c.get("mdfc")
    if c["land"] and len(c["land"]) > 1:  # a pathway: the side that's up
        names = key.split(" // ")
        info = c["land"][names.index(x["face"])] if x["face"] in names else info
    if info is None:
        missing.add(x["face"])
        return
    if info.get("chooses"):
        info = g.choose_basic(P, info)
    if info.get("names_type"):
        info = g.name_type(P, info)
    P.lands.append(dict(info=info, ready=P.turn if x["ready"] else P.turn + 1, name=x["face"], card=c, since=-1))


def _card(face, index, ident):
    """The engine's card by any name it goes by, or None. A back face alone isn't a card anybody can hold."""
    key = index.resolve(face)
    return engine.card_for(key, ident) if key is not None and key in engine.DB else None


def _permanent(g, P, b, index, ident, missing, uids):
    size = dict(p=b["p"] if b["p"] is not None else 0, t=b["t"] if b["t"] is not None else 0)
    common = dict(sick=bool(b["sick"]), token=bool(b["token"]), cmd=False, uid=g.next_uid(), since=-1)
    if b["token"] and not b["creature"]:
        kind = next((k for k in standard.WORTH if k in (b["face"], *b["subs"])), None)
        if b["face"] == "Food":
            P.foods += 1
        elif kind:
            P.board.append(dict(common, card=dict(_BLANK, face=kind, types=("Artifact",), sub=(kind,)), p=0, t=0, kw=set(), loyalty=None, trinket=kind, tapped=bool(b["tapped"])))
        elif b["pw"]:
            card = dict(_BLANK, face=b["face"], types=("Planeswalker",), sub=tuple(b["subs"]), mv=1, colors=tuple(b["colors"]), roles={"threat"}, pw=True)
            P.board.append(dict(common, card=card, p=0, t=0, kw=set(), loyalty=b["loyalty"] or 1))
        else:
            missing.add(f"{b['face']} token")
        return
    c = _card(b["face"], index, ident)
    if c is None and not b["token"]:
        missing.add(b["face"])
        return
    if c is None or not (c["creature"] or c["pw"] or "threat" in c["roles"] or c.get("ramp")) and b["token"]:
        card = dict(_BLANK, face=b["face"], creature=True, types=tuple(b["types"]) or ("Creature",), sub=tuple(b["subs"]), colors=tuple(b["colors"]), roles={"threat"},
                    p=b["base"][0], tough=b["base"][1])  # fmt: skip
        P.board.append(dict(common, card=card, kw=set(), loyalty=None, **size))
        return
    if b["creature"] and not c["creature"]:  # an animated land or artifact: a body for the turn, not a card the engine has as one
        missing.add(b["face"])
        return
    sp = engine.SPECIAL.get(c["face"], {})
    ramp = sp.get("ramp") or c.get("ramp")
    if ramp and not c["creature"]:
        P.rocks += [(ramp, P.turn + bool(b["tapped"]))] * sp.get("ramp_n", 1)
        P.rock_cards += [c] * sp.get("ramp_n", 1)
        if not c["pw"]:
            return
    if b["printed"]:  # Superior Spider-Man as something else
        was = _card(b["printed"], index, ident)
        c = dict(c, orig=was, p=b["base"][0], tough=b["base"][1]) if was else c
    if not c["creature"]:
        size = dict(p=c["p"] or 1, t=c["tough"] or 2)
    P.board.append(dict(common, card=c, kw=set(c["kw"]), loyalty=(b["loyalty"] or c.get("loyalty") or c["mv"] + 1) if c["pw"] else None, ramp=ramp if c["creature"] else None,
                        goyf_base=None, **size))  # fmt: skip
    if b["counters"]:
        P.board[-1]["counters"] = dict(b["counters"])
    if b["tapped"]:
        P.board[-1]["tapped"] = True
    if engine.AUTO.get(c["face"], {}).get("chapters"):
        P.board[-1]["chapter"] = max(1, min(3, (b["counters"] or {}).get("LORE", 1)))
    uids[b["uid"]] = (P, P.board[-1], b.get("attached"))


def _fill(P, side, deck, ident, index, rng, missing):
    """Hand, graveyard, exile and library: what's known, and the rest of the list shuffled for what isn't."""
    left = collections.Counter(deck)

    def known(rows):
        out = []
        for x in rows:
            if x.get("face") is None:
                continue
            c = _card(x["face"], index, ident)
            if c is None:
                missing.add(x["face"])
            else:
                out.append(c)
                left[c["name"]] -= 1
        return out

    hand, gy, exile = known(side["hand"]), known(side["graveyard"]), known(side["exile"])
    for x in side["lands"] + side["board"]:
        key = None if x.get("token") else index.resolve(x.get("printed") or x["face"])
        if key:
            left[key] -= 1
    rest = [engine.card_for(n, ident) for n, k in sorted(left.items()) for _ in range(max(0, k)) if n in engine.DB]
    rng.shuffle(rest)
    blind = sum(1 for x in side["hand"] if x.get("face") is None)
    P.hand, P.gy, P.exile = hand + rest[:blind], gy, exile
    P.lib = rest[blind : blind + side["library"]]
    P.had_library = True


def place(game, turn, deck, theirs, profile, index, seed, policy=strategy.DEFAULT, record=False):
    """(a Game standing at main phase 1 of that turn, the names it couldn't place). deck: your list for this game, by the engine's names."""
    at = turn["position"]
    if at is None:
        raise Unplaced("the log doesn't have this turn's main phase")
    ident = theirs["_ident"]
    g = _Seat(dict(cards=deck, commander=None, ident=ident), theirs, profile, seed, policy=policy, record=record, realistic=True, turns=99)
    g.labels["them"] = "Opponent"
    P, V, missing, uids = g.us, g.op, set(), {}
    g.on_play = g.m["on_play"] = game["first"] == "us"
    for X, side in ((P, at["us"]), (V, at["them"])):
        X.turn = side["turn"]
        X.life = max(1, side["life"])
    for X, side, cards in ((P, at["us"], deck), (V, at["them"], theirs["cards"])):
        _fill(X, side, cards, ident if X is P else theirs["ident"], index, g.rng, missing)
    g.turn_id, g.active = P.turn + V.turn, P
    for X, side in ((P, at["us"]), (V, at["them"])):
        who = ident if X is P else theirs["ident"]
        for x in side["lands"]:
            _land(g, X, x, index, who, missing)
        for b in side["board"]:
            _permanent(g, X, b, index, who, missing, uids)
    for X, me, host in uids.values():  # what wears what, once everything is there
        if host in uids:
            _V, on, _h = uids[host]
            if "Aura" in (me["card"].get("sub") or ()):
                on.setdefault("auras", []).append(me["card"])
                X.board = [b for b in X.board if b is not me]
            elif "Equipment" in (me["card"].get("sub") or ()):
                me["attached"] = on
    g.refresh_statics()
    for X, _me, _h in uids.values():
        for b in X.board:
            b.pop("just_in", None)
    g.events, g.log, g.pending_bounce = [], [], None
    P.untapped, V.untapped = P.sources(), V.sources()
    return g, missing


def could_cast(g, P):
    """The faces in P's hand it has the mana for this turn, with the land it could play."""
    pools = [P.untapped] + [P.untapped + [info["c"]] * info.get("n", 1) for _c, info, ent, _life, _t in g.land_opts(P) if ent == "untapped"]
    return {c["face"] for c in P.hand if not c["land"] and any(engine.castable(P, c, x) for x in pools)}


def play(game, turn, deck, theirs, profile, index, seed, policy=strategy.DEFAULT, record=False):
    """The simulator's turn from there: dict(cast: [names], lands: [names], missing, events, won)."""
    g, missing = place(game, turn, deck, theirs, profile, index, seed, policy, record)
    P, V = g.us, g.op
    before, could = len(P.lands), could_cast(g, P)
    g.live, won = True, False
    if record:
        g.say("The turn as it stood", who=P, kind="turn")
    try:
        g.from_main(P, V)
    except engine.GameOver:
        won = V.life <= 0
    g.live = False
    if record:
        g.settle()
    return dict(cast=list(g.from_hand), could=could, lands=[x["name"] for x in P.lands[before:]], missing=sorted(missing), won=won, events=g.events)


# ------------------------------------------------------------------------------------------------- every turn of every game


class _Names:
    """What the workers need of the card index: each name in these games, and the card it is."""

    def __init__(s, keys):
        s.keys = keys

    def resolve(s, name):
        return s.keys.get(name)


def _faces(game):
    """Every card name a game's positions hold."""
    out = set(game["main"]) | set(game["side"])
    for t in game["turns"]:
        for side in ("us", "them") if t["position"] else ():
            z = t["position"][side]
            for x in z["hand"] + z["graveyard"] + z["exile"] + z["lands"] + z["board"]:
                out |= {x.get("face"), x.get("printed")}
    return out - {None}


def their_list(theirs, pools, index, sets=None):
    """(the deck on file that holds the most of what they showed, that list), to deal them the cards nobody saw. sets: _card_sets(pools)."""
    seen = {index.resolve(c) for c in theirs} - {None}
    sets = sets or _card_sets(pools)
    best = max(((len(seen & cards) / (len(seen) or 1), pools[name]["share"], name, i) for name, i, cards in sets), default=None)
    if best is None:
        return None, None
    return best[2], pools[best[2]]["lists"][best[3]]


def _card_sets(pools):
    return [(name, i, set(x["cards"])) for name, p in pools.items() for i, x in enumerate(p["lists"])]


def _start(state, names, games, policy):
    matchup_lab._load(state)
    _W.update(index=_Names(names), games=games, policy=policy, prof=state["prof"])


def _seed(i, n):
    return n * 7919 + i


def _turn(job):
    """One turn, every try: (job, dict(sim: [[cast, tries, a seed that does it]], could, missing)), or (job, why not)."""
    k, i, tries = job
    game, turn = _W["games"][k], _W["games"][k]["turns"][i]
    got, missing, could = {}, set(), set()
    for n in range(tries):
        try:
            r = play(game, turn, game["_deck"], game["_theirs"], _W["prof"], _W["index"], _seed(i, n), _W["policy"])
        except Unplaced as e:
            return job, str(e)
        got.setdefault(tuple(sorted(set(r["cast"]))), [0, _seed(i, n)])[0] += 1
        could |= r["could"]
        missing |= set(r["missing"])
    sim = sorted(([list(c), n, seed] for c, (n, seed) in got.items()), key=lambda x: (-x[1], x[0]))
    return job, dict(sim=sim, could=sorted(could), missing=sorted(missing))


def ready(fd, games):
    """The games with the engine's names on them, and what a worker needs: (games, state, names). games: [dict from arena.read, plus id]."""
    faces = set().union(*(_faces(g) for g in games)) if games else set()
    names = {n: k for n in faces if (k := fd.index.resolve(n))}
    keys, out, sets = set(names.values()), [], _card_sets(fd.pools)
    for g in games:
        deck, theirs = their_list(g["theirs"], fd.pools, fd.index, sets)
        mine = [names[c] for c, n in sorted(g["main"].items()) if c in names for _ in range(n)]
        ident = "".join(sorted({c for n in mine for f in fd.atomic[n] for c in f.get("colorIdentity", ())}))
        lst = dict(theirs or dict(cards=mine, ident=ident, commander=None, id=None), _ident=ident)
        keys |= set(lst["cards"])
        out.append(dict(g, _deck=mine, _theirs=lst, _names=sorted({f["faceName"] if f.get("faceName") else n for n in {*mine} for f in fd.atomic[n][:1]}), their_deck=deck))
    db, forge = fd.card_data(keys)
    return out, dict(prof=fd.prof, db=db, forge=forge, types=fd.creature_types()), names


def play_all(fd, games, tries=TRIES, policy=strategy.DEFAULT, workers=None, progress=None, stop=None):
    """(the games made ready, [a record for each turn], [the turns that wouldn't go]). See check()."""
    games, state, names = ready(fd, games)
    jobs = [(k, i, tries) for k, g in enumerate(games) for i, t in enumerate(g["turns"]) if t["position"] and not _cut_short(g, t)]
    out, failed = [], []
    slim = [dict({k: g[k] for k in ("n", "first", "_deck", "_theirs")}, turns=[dict(position=t["position"]) for t in g["turns"]]) for g in games]  # not the replay
    with cf.ProcessPoolExecutor(workers or max(1, (os.cpu_count() or 2) - 1), initializer=_start, initargs=(state, names, slim, policy)) as pool:
        for n, (job, got) in enumerate(pool.map(_turn, jobs, chunksize=4)):
            g, t = games[job[0]], games[job[0]]["turns"][job[1]]
            if isinstance(got, str):
                failed.append((g["id"], g["n"], t["turn"], got))
            else:
                cast = sorted({c for c in t["cast"] if c in g["_names"]})
                out.append(dict(got, id=g["id"], game=g["n"], turn=t["turn"], deck=g["deck"], theirs=g["their_deck"], cast=cast))
            if progress:
                progress(n + 1, len(jobs))
            if stop is not None and stop.is_set():
                pool.shutdown(cancel_futures=True)
                break
    return games, out, failed


def _cut_short(game, turn):
    """The game ended during this turn: somebody conceded, or it was won, and what was still to be cast never was."""
    return turn is game["turns"][-1] and next((e["who"] for e in reversed(game["events"]) if e["kind"] == "turn"), None) == "us"


# ------------------------------------------------------------------------------------------------- where you and it part ways


def compare(records, waits=()):
    """[{card, chances, games, you, sim, apart, p, turns}], the clearest difference first, from check()'s records. waits: the cards
    that can be cast on the other player's turn. They're left out: not casting one on your own turn may be a plan, on either side."""
    by = collections.defaultdict(list)
    for n, r in enumerate(records):
        tries = sum(x[1] for x in r["sim"])
        share = collections.Counter()
        for cast, times, *_ in r["sim"]:
            for c in cast:
                share[c] += times / tries
        for card in {*r["could"], *r["cast"], *share} - set(waits):
            by[card].append((n, card in r["cast"], round(share[card], 3)))
    rows = []
    for card, turns in by.items():
        per = collections.defaultdict(float)
        for n, you, sim in turns:
            per[records[n]["id"], records[n]["game"]] += you - sim
        n = len(turns)
        rows.append(dict(card=card, chances=n, games=len(per), you=sum(t[1] for t in turns) / n, sim=sum(t[2] for t in turns) / n,
                         p=_flips(list(per.values())), turns=sorted(turns, key=lambda t: (-abs(t[1] - t[2]), t[0]))))  # fmt: skip
    _mark(rows)
    rows.sort(key=lambda r: (not r["apart"], r["chances"] < FEW, r["p"], -r["chances"], r["card"]))
    return rows


def _flips(d, most=4000):
    """How often a total this far from nothing turns up when each game's difference is as likely to point the other way."""
    d = [x for x in d if abs(x) > 1e-9]
    total = abs(sum(d))
    if not d:
        return 1.0
    if len(d) <= 12:
        signs = range(2 ** len(d))
        return sum(abs(sum(x if m >> i & 1 else -x for i, x in enumerate(d))) >= total - 1e-9 for m in signs) / 2 ** len(d)
    rng = random.Random(len(d))
    return (1 + sum(abs(sum(x if rng.random() < 0.5 else -x for x in d)) >= total - 1e-9 for _ in range(most))) / (most + 1)


def _mark(rows, false=0.1):
    """apart: the difference stands once every card has been looked at. About one in ten that's marked will be luck (Benjamini and Hochberg)."""
    asked = sorted((r for r in rows if r["chances"] >= FEW), key=lambda r: r["p"])
    last = max((i for i, r in enumerate(asked, 1) if r["p"] <= false * i / len(asked)), default=0)
    for i, r in enumerate(asked, 1):
        r["apart"] = i <= last
    for r in rows:
        r.setdefault("apart", False)


# ------------------------------------------------------------------------------------------------- a check, kept


def _path(fmt):
    return os.path.join(arena.folder(fmt), "check.json.gz")


def last(fmt):
    """The last check(), or None. old: why it no longer describes today's simulator or games, as a sentence, or None."""
    try:
        with gzip.open(_path(fmt), "rt", encoding="utf-8") as fh:
            got = json.load(fh)
    except (OSError, ValueError, EOFError):
        return None
    have = {m["id"] for m in arena.index(fmt)["matches"]}
    fresh = len(have - set(got["matches"]))
    got["records"] = [r for r in got["records"] if r["id"] in have]
    got["old"] = ("The simulator has changed since." if got["engine"] != matchup_lab._engine_hash() else
                  f"{fresh} match{'es have' if fresh > 1 else ' has'} come in since." if fresh else None)  # fmt: skip
    return got


def games_of(fmt, matches):
    return [dict(g, id=m["id"], deck=m["deck"]) for m in matches for g in arena.load(fmt, m["id"])]


def check(fmt, fd, policy=strategy.DEFAULT, tries=TRIES, workers=None, progress=None, stop=None):
    """Play every turn on file and keep what came of it. The records: dict(id, game, turn, deck, theirs, cast, could, sim, missing)."""
    matches = arena.index(fmt)["matches"]
    if not matches:
        raise arena.NotDone("There are no games on file yet.")
    games, records, failed = play_all(fd, games_of(fmt, matches), tries, policy, workers, progress, stop)
    if stop is not None and stop.is_set():
        return None
    faces = sorted({c for r in records for c in (*r["could"], *r["cast"])})
    first = {c: fd.atomic[k][0] for c in faces if (k := fd.index.resolve(c)) in fd.atomic}
    out = dict(when=dt.datetime.now().isoformat(timespec="minutes"), engine=matchup_lab._engine_hash(), policy=policy, tries=tries, matches=[m["id"] for m in matches],
               waits=[c for c, f in first.items() if "Instant" in f.get("types", ()) or "Flash" in (f.get("keywords") or ())],
               ignored=fd.cover([fd.index.resolve(c) for c in first])[1], failed=failed, records=records)  # fmt: skip
    path = _path(fmt)
    with open(path + ".part", "wb") as fh:
        fh.write(gzip.compress(json.dumps(out, ensure_ascii=False, separators=(",", ":")).encode(), 6, mtime=0))
    os.replace(path + ".part", path)
    return last(fmt)


def table(got, deck=None):
    """What the page and the terminal show of a check: dict(rows, turns, games, same, asked), for one deck or all of them."""
    records = [r for r in got["records"] if not deck or r["deck"] == deck]
    rows = [r for r in compare(records, got["waits"]) if r["chances"] >= FEW]
    for r in rows:
        r["ignored"] = r["card"] in got["ignored"]
        r["turns"] = [dict({k: records[n][k] for k in ("id", "game", "turn", "theirs")}, you=you, sim=sim) for n, you, sim in r["turns"]]
    alike = [sum(n for c, n, _s in r["sim"] if c == r["cast"]) / sum(n for _c, n, _s in r["sim"]) for r in records]
    return dict(rows=rows, turns=len(records), games=len({(r["id"], r["game"]) for r in records}), same=sum(alike) / len(alike) if alike else None)


def watch(fmt, fd, match_id, n, turn, seed, policy=strategy.DEFAULT):
    """The simulator's version of one turn, for the replay: dict(cast, events, missing)."""
    m = next((m for m in arena.index(fmt)["matches"] if m["id"] == match_id), None)
    game = next((g for g in games_of(fmt, [m]) if g["n"] == n), None) if m else None
    at = next((t for t in game["turns"] if t["turn"] == turn), None) if game else None
    if at is None:
        raise arena.NotDone("That turn isn't on file any more.")
    (game,), state, names = ready(fd, [game])
    with matchup_lab.using(state["db"], state["forge"], state["types"]):
        r = play(game, at, game["_deck"], game["_theirs"], fd.prof, _Names(names), int(seed), policy, record=True)
    return dict(cast=r["cast"], events=r["events"], missing=r["missing"])


def command(fmt, a):
    """python mtg.py arena check"""
    fd = matchup_lab.FormatData(fmt, log=lambda m: print(m, file=sys.stderr))
    policy = strategy.playstyle(a.policy or strategy.DEFAULT)
    got = last(fmt)
    if got is None or got["old"] or got["policy"] != policy:
        got = check(fmt, fd, policy)
    t = table(got, next((r["deck"] for r in got["records"] if a.deck and r["deck"].lower() == a.deck.lower()), a.deck))
    if a.json:
        print(json.dumps(dict(t, when=got["when"], policy=policy, failed=got["failed"]), ensure_ascii=False))
        return 0
    if a.card:
        row = next((r for r in t["rows"] if r["card"].lower() == a.card.lower()), None)
        if row is None:
            print(f"arena: {a.card} had fewer than {FEW} chances, or can be cast on their turn, so it isn't compared.", file=sys.stderr)
            return 1
        print(f"{row['card']}: you {row['you']:.0%}, the simulator {row['sim']:.0%}, of {row['chances']} chances in {row['games']} games")
        print("\n".join(f"  {x['id']} game {x['game']} turn {x['turn']:<3} you {'cast it' if x['you'] else 'held it':<8} simulator cast it {x['sim']:.0%}" for x in row["turns"]))
        return 0
    print(f"{t['turns']} turns of yours in {t['games']} games, each played {got['tries']} times by the simulator from the same cards ({strategy.playstyle(policy)}).")
    print(f"It casts exactly what you cast {t['same']:.0%} of the time.\n\n  {'':<34}{'you':>6}{'sim':>6}{'chances':>9}{'games':>7}")
    for r in t["rows"]:
        print(f"{'*' if r['apart'] else ' '} {r['card'][:33]:<34}{r['you']:>6.0%}{r['sim']:>6.0%}{r['chances']:>9}{r['games']:>7}{'  the simulator does not play this card' if r['ignored'] else ''}")
    print("\n* more than chance, with every card here looked at. Instants and flash aren't compared. A difference is a question: neither of you is the answer.")
    return 0
