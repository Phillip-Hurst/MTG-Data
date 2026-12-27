"""
arena: your Arena games, kept with a format's data, and the simulator set against them.

    python mtg.py arena get --profile https://mtga.untapped.gg/profile/<USER>/<PLAYER>    the first time
    python mtg.py arena get                                  what you've played since
    python mtg.py arena list                                 the matches on file
    python mtg.py arena check                                the cards you and the simulator play differently
    python mtg.py arena check --deck "Spidey Control" --card "Superior Spider-Man"        one card, turn by turn

Matchup Lab's Your games tab does the same things.

An untapped.gg upload log is the whole Arena client log for a match: about 8 MB, both players' plays and the opponent's name.
read() turns one into its games: your list for each, every play in words with the table as it stood after it, and for each turn of
yours the position you chose from and what you did. That's about 15 KB on disk, and the opponent is only "Opponent". The log itself
isn't kept. untapped-log keeps the whole thing, for the text play-by-plays a review reads.

One file a match, in arena/ in the format's folder, so both PCs that share a workspace have the same games. untapped's address for
these isn't a published one: it can change or say no, and what's on file stays readable when it does.
"""

import argparse
import collections
import datetime as dt
import gzip
import json
import os
import re
import sys
import time
import urllib.error

from mtg_data.core import bin as bin_
from mtg_data.core import era, store, workspace
from mtg_data.core.paths import resolve_data_dir
from mtg_data.review import untapped_log

VERSION = 1  # of what read() returns: a kept match from an older one is read again
YOU, THEM = "us", "them"
_WHOSE = {YOU: "Your", THEM: "Opponent's"}
_TYPES = {"CardType_Creature": "Creature", "CardType_Land": "Land", "CardType_Artifact": "Artifact", "CardType_Enchantment": "Enchantment",
          "CardType_Planeswalker": "Planeswalker", "CardType_Battle": "Battle", "CardType_Instant": "Instant", "CardType_Sorcery": "Sorcery"}  # fmt: skip
_COLOURS = {"CardColor_White": "W", "CardColor_Blue": "U", "CardColor_Black": "B", "CardColor_Red": "R", "CardColor_Green": "G"}
_P1P1, _M1M1 = 1, 2  # Arena's counter types
_ON_TABLE = ("GameObjectType_Card", "GameObjectType_Token")
_CARDS = ("GameObjectType_Card", "GameObjectType_MDFCBack", "GameObjectType_Adventure", "GameObjectType_SplitLeft", "GameObjectType_SplitRight")
# How a card moved, in words: (what's said of yours, of theirs). A move not here is told by where the card went.
_MOVES = {
    "Destroy": "{card} is destroyed",
    "SBA_Damage": "{card} dies",
    "SBA_ZeroToughness": "{card} dies",
    "SBA_ZeroLoyalty": "{card} runs out of loyalty",
    "SBA_LegendRule": "{card} goes to the legend rule",
    "Exile": "{card} is exiled",
    "Countered": "{card} is countered",
    "Mill": "{who} mill{s} {card}",
    "Discard": "{who} discard{s} {card}",
    "Sacrifice": "{who} sacrifice{s} {card}",
}
_LANDS_IN = {"Hand": "{card} returns to {whose} hand", "Battlefield": "{card} enters the battlefield", "Library": "{card} goes into {whose} library",
             "Graveyard": "{card} goes to the graveyard", "Exile": "{card} is exiled"}  # fmt: skip


def _num(x):
    return (x or {}).get("value", 0) if isinstance(x, dict) else x


class _Table:
    """The objects and zones of one game, kept up to date from the log's changes."""

    def __init__(s, cards, seat):
        s.cards, s.seat = cards, seat
        s.objs, s.zones, s.notes = {}, {}, {}
        s.life = {}
        s.turns = collections.Counter()  # player -> turns taken
        s.active = None
        s.number = 0

    def take(s, gs):
        for i in gs.get("diffDeletedInstanceIds", ()):
            s.objs.pop(i, None)
        for i in gs.get("diffDeletedPersistentAnnotationIds", ()):
            s.notes.pop(i, None)
        for z in gs.get("zones", ()):
            s.zones[z["zoneId"]] = z
        for ob in gs.get("gameObjects", ()):
            s.objs[ob["instanceId"]] = ob
        for a in gs.get("persistentAnnotations", ()):
            if {"AnnotationType_Counter", "AnnotationType_Attachment"} & set(a.get("type", ())):
                s.notes[a["id"]] = a

    def name(s, i):
        ob = s.objs.get(i)
        return s.cards.nm(ob["grpId"]) if ob else None

    def who(s, seat):
        return YOU if seat == s.seat else THEM

    def _zone(s, kind, seat=None):
        for z in s.zones.values():
            if z.get("type") == f"ZoneType_{kind}" and (seat is None or z.get("ownerSeatId") == seat):
                return z.get("objectInstanceIds") or []
        return []

    def _cards_in(s, kind, seat):
        got = [s.objs[i] for i in s._zone(kind) if i in s.objs] if kind == "Exile" else [s.objs[i] for i in s._zone(kind, seat) if i in s.objs]
        return [dict(face=s.cards.nm(o["grpId"])) for o in got if o.get("type") in _CARDS and (kind != "Exile" or o.get("ownerSeatId") == seat)]

    def _counters(s, i):
        out = {}
        for a in s.notes.values():
            if "AnnotationType_Counter" in a["type"] and i in a.get("affectedIds", ()):
                det = {x["key"]: (x.get("valueInt32") or [0])[0] for x in a.get("details", ())}
                kind = {_P1P1: "P1P1", _M1M1: "M1M1"}.get(det.get("counter_type"))
                if kind:
                    out[kind] = out.get(kind, 0) + det.get("count", 0)
        return out

    def _host(s, i):
        for a in s.notes.values():
            if "AnnotationType_Attachment" in a["type"] and a.get("affectorId") == i:
                return (a.get("affectedIds") or [None])[0]
        return None

    def _perm(s, ob):
        g, types = ob["grpId"], [_TYPES[t] for t in ob.get("cardTypes", ()) if t in _TYPES]
        token = ob["type"] == "GameObjectType_Token"
        shown = s.cards.nm(ob["overlayGrpId"]) if ob.get("overlayGrpId") and not token else None
        face, creature = s.cards.nm(g), "Creature" in types
        return dict(face=face, printed=shown if shown and shown != face else None, token=token, types=types, creature=creature, pw="Planeswalker" in types,
                    p=_num(ob.get("power")) if creature else None, t=_num(ob.get("toughness")) if creature else None, base=s.cards.base(g) if creature else [None, None],
                    loyalty=_num(ob.get("loyalty")) if "loyalty" in ob else None, tapped=bool(ob.get("isTapped")), sick=creature and bool(ob.get("hasSummoningSickness")),
                    attacking=ob.get("attackState") in ("AttackState_Attacking", "AttackState_Declared"), counters=s._counters(ob["instanceId"]),
                    colors=[_COLOURS[c] for c in ob.get("color", ()) if c in _COLOURS], subs=[x.split("_", 1)[-1] for x in ob.get("subtypes", ())],
                    uid=ob["instanceId"], attached=s._host(ob["instanceId"]))  # fmt: skip

    def _side(s, seat):
        here = [s.objs[i] for i in s._zone("Battlefield") if i in s.objs]
        mine = [o for o in here if o.get("controllerSeatId") == seat and o.get("type") in _ON_TABLE]
        plain = [o for o in mine if o.get("cardTypes") == ["CardType_Land"]]
        lands = [dict(face=s.cards.nm(o["grpId"]), ready=not o.get("isTapped")) for o in plain]
        hand = s._zone("Hand", seat)
        known = {i: s.cards.nm(s.objs[i]["grpId"]) for i in hand if i in s.objs and s.objs[i].get("type") in _CARDS}
        up = sum(x["ready"] for x in lands)
        return dict(life=s.life.get(seat, 20), turn=s.turns[s.who(seat)], hand=[dict(face=known[i]) if i in known else dict(face=None) for i in hand],
                    library=len(s._zone("Library", seat)), graveyard=s._cards_in("Graveyard", seat), exile=s._cards_in("Exile", seat),
                    lands=lands, board=[s._perm(o) for o in mine if o not in plain], mana=up, sources=len(lands))  # fmt: skip

    def state(s):
        other = next((n for n in s.life if n != s.seat), 3 - s.seat if s.seat in (1, 2) else 0)
        return dict(active=s.active, us=s._side(s.seat), them=s._side(other))


def _say(template, who, card):
    mine = who == YOU
    return template.format(who="You" if mine else "Opponent", s="" if mine else "s", whose="your" if mine else "their", card=card)


def read(doc, cards, seat=None):
    """[game] of one upload log: dict(n, first, result, reason, main, side, theirs, events, turns).

    events   [{kind, who, text, state}]: a turn's start, then each play, the table as it stood after it
    turns    each turn of yours: dict(turn, at: its event, position: the table as main phase 1 begins, drew, lands, cast from hand, used)
    """
    me = doc.get("playerId")
    lists = {d.get("game"): d.get("deck") or {} for d in doc.get("decks") or ()}
    games, g, t = [], None, None
    for _head, o in untapped_log.chunks(doc.get("log", "")):
        room = o.get("matchGameRoomStateChangedEvent")
        if room:
            for p in room.get("gameRoomInfo", {}).get("gameRoomConfig", {}).get("reservedPlayers", ()):
                if p.get("userId") == me:
                    seat = p.get("systemSeatId")
            continue
        for m in (o.get("greToClientEvent") or {}).get("greToClientMessages", ()):
            gs = m.get("gameStateMessage")
            if not gs:
                continue
            info = gs.get("gameInfo", {})
            if info.get("gameNumber") and (g is None or g["n"] != info["gameNumber"]):
                deck = lists.get(info["gameNumber"]) or {}
                g = dict(n=info["gameNumber"], first=None, result=None, reason=None, main=_names(deck.get("mainDeck"), cards), side=_names(deck.get("sideboard"), cards),
                         theirs={}, events=[], turns=[], kept=None)  # fmt: skip
                t, seen = _Table(cards, seat), set()
                games.append(g)
            if g is None:
                continue
            _step(g, t, gs, seen)
            for r in info.get("results", ()):
                if r.get("scope") == "MatchScope_Game":
                    g["result"] = "W" if r.get("winningTeamId") == seat else "L"
                    g["reason"] = r.get("reason", "").replace("ResultReason_", "")
    for g in games:
        won = g["result"] == "W"
        if g["result"]:
            how = " by conceding" if g["reason"] == "Concede" else " on time" if g["reason"] == "Timeout" else ""
            text = f"The opponent loses{how}" if won else f"You lose{how}"
            g["events"].append(dict(kind="end", who=None, text=text, state=g["events"][-1]["state"] if g["events"] else None))
    return games


def _names(ids, cards):
    return dict(collections.Counter(cards.nm(i) for i in ids or ()))


def _step(g, t, gs, seen):
    """One change of state: what happened, in words, and the table after it."""
    was = dict(t.life)
    t.take(gs)
    for p in gs.get("players", ()):
        if "lifeTotal" in p:
            t.life[p["systemSeatNumber"]] = p["lifeTotal"]
    turn = gs.get("turnInfo", {})
    said = []  # (kind, who, text)
    if turn.get("turnNumber") and turn["turnNumber"] != t.number:
        t.number, t.active = turn["turnNumber"], t.who(turn.get("activePlayer"))
        t.turns[t.active] += 1
        if g["first"] is None:
            g["first"] = t.active
            g["kept"] = [c["face"] for c in t.state()["us"]["hand"]]
        said.append(("turn", t.active, f"{_WHOSE[t.active]} turn {t.turns[t.active]}"))
    mine = g["turns"][-1] if g["turns"] and t.active == YOU and g["turns"][-1]["turn"] == t.turns[YOU] else None
    if said and t.active == YOU:
        mine = dict(turn=t.turns[YOU], at=len(g["events"]), position=None, drew=[], lands=[], cast=[], used=[])
        g["turns"].append(mine)
    hits, attack = collections.Counter(), []
    for a in gs.get("annotations", ()):
        kinds = a.get("type", ())
        det = {x["key"]: (x.get("valueInt32") or x.get("valueString") or [None])[0] for x in a.get("details", ())}
        if "AnnotationType_ZoneTransfer" in kinds:
            for i in a.get("affectedIds", ()):
                said += _moved(g, t, i, det, mine)
        elif "AnnotationType_UserActionTaken" in kinds and det.get("actionType") == 2:  # an ability somebody chose to use
            src = t.objs.get((a.get("affectedIds") or [None])[0]) or {}
            parent = t.objs.get(src.get("parentId")) or src
            card = t.cards.nm(parent.get("objectSourceGrpId") or src.get("objectSourceGrpId") or parent.get("grpId")) if parent else None
            who = t.who(a.get("affectorId"))
            if card and not card.startswith("#") and not t.cards.is_land(card):
                said.append(("ability", who, _say("{who} use{s} {card}", who, card)))
                if mine is not None and who == YOU:
                    mine["used"].append(card)
        elif "AnnotationType_DamageDealt" in kinds:
            for x in a.get("affectedIds", ()):
                if x in t.life:
                    hits[x, t.name(a.get("affectorId")) or "Something"] += det.get("damage") or 0
    for ob in gs.get("gameObjects", ()):
        i = ob["instanceId"]
        if ob.get("type") == "GameObjectType_Card" and ob.get("ownerSeatId") != t.seat and ob.get("visibility") == "Visibility_Public":
            g["theirs"].setdefault(t.cards.nm(ob["grpId"]), 0)
        if ob.get("attackState") in ("AttackState_Attacking", "AttackState_Declared") and (t.number, "a", i) not in seen:
            seen.add((t.number, "a", i))
            attack.append((t.who(ob.get("controllerSeatId")), t.cards.nm(ob["grpId"])))
        if ob.get("blockState") == "BlockState_Blocking" and (t.number, "b", i) not in seen:
            seen.add((t.number, "b", i))
            stopped = [n for n in (t.name(x) for x in (ob.get("blockInfo") or {}).get("attackerIds", ())) if n]
            who = t.who(ob.get("controllerSeatId"))
            said.append(("block", who, _say("{who} block{s} " + (", ".join(stopped) or "it") + " with {card}", who, t.cards.nm(ob["grpId"]))))
    if attack:
        said.append(("attack", attack[0][0], _say("{who} attack{s} with {card}", attack[0][0], ", ".join(n for _w, n in attack))))
    for (seat, source), n in hits.items():
        said.append(("damage", t.who(3 - seat), f"{source} deals {n} to {'you' if t.who(seat) == YOU else 'the opponent'}"))
    dealt = collections.Counter()
    for (seat, _source), n in hits.items():
        dealt[seat] += n
    for seat, now in t.life.items():
        rest = now - was.get(seat, now) + dealt[seat]
        if rest:
            who = t.who(seat)
            said.append(("life", who, _say("{who} " + ("gain" if rest > 0 else "lose") + "{s} {card} life", who, abs(rest))))
    if said:
        state = t.state()
        g["events"] += [dict(kind=k, who=w, text=x, state=state) for k, w, x in said]
    if mine is not None and mine["position"] is None and turn.get("phase") == "Phase_Main1":
        mine["position"] = t.state()


def _moved(g, t, i, det, mine):
    ob = t.objs.get(i)
    how, dest = det.get("category") or "", (t.zones.get(det.get("zone_dest")) or {}).get("type", "").replace("ZoneType_", "")
    if how == "Resolve":
        return []
    if ob is None:
        if how == "Draw":  # one of theirs: nobody sees which
            z = t.zones.get(det.get("zone_dest")) or {}
            who = t.who(z.get("ownerSeatId"))
            return [("draw", who, _say("{who} draw{s} {card}", who, "a card"))]
        return []
    if ob.get("type") not in _ON_TABLE and ob.get("type") not in _CARDS:
        return []
    card, who = t.cards.nm(ob["grpId"]), t.who(ob.get("controllerSeatId") if dest in ("Battlefield", "Stack") else ob.get("ownerSeatId"))
    if how == "Draw":
        if who == YOU and mine is not None and mine["position"] is None:
            mine["drew"].append(card)
        return [("draw", who, _say("{who} draw{s} {card}", who, card if who == YOU else "a card"))]
    if how == "PlayLand":
        if mine is not None and who == YOU:
            mine["lands"].append(card)
        return [("land", who, _say("{who} play{s} {card}", who, card))]
    if how == "CastSpell":
        if mine is not None and who == YOU and (t.zones.get(det.get("zone_src")) or {}).get("type") == "ZoneType_Hand":
            mine["cast"].append(card)
        return [("cast", who, _say("{who} cast{s} {card}", who, card))]
    words = _MOVES.get(how) or _LANDS_IN.get(dest)
    if words is None or how == "Put" and dest == "Library" and who == THEM:
        return []
    return [({"Discard": "discard", "Countered": "counter"}.get(how, "leaves"), who, _say(words, who, card))]


# ------------------------------------------------------------------------------------------------- what's kept, and where

HOME = os.path.join(os.path.expanduser("~"), ".mtg-data")
FOLDER, INDEX = "arena", "matches.json"
ON_ARENA = ("Standard", "Pioneer")  # of the formats this plugin has
BACK = 2  # sets to ask about the first time: this one and the one before
PAUSE = 1.0  # seconds between logs
_PROFILE = re.compile(r"([0-9a-f]{8}(?:-[0-9a-f]{4}){3}-[0-9a-f]{12})[/ ]+([0-9A-Z]{8,32})", re.I)
_OTHER = ("Historic", "Alchemy", "Timeless", "Brawl", "Momir", "Gladiator")


class NotDone(ValueError):
    """Something to say to whoever asked, as a sentence."""


def folder(fmt):
    root = workspace.formats().get(fmt, {}).get("root")
    return os.path.join(root, FOLDER) if root and os.path.isdir(root) else os.path.join(HOME, FOLDER, re.sub(r"[^\w -]", "-", fmt))


def index(fmt):
    """dict(profile: [user, player] or None, sets: {code: when it was last asked about}, matches: [...], out: [ids deleted])."""
    got = store.read(os.path.join(folder(fmt), INDEX), {})
    return dict(dict(profile=None, sets={}, matches=[], out=[]), **got)


def _save(fmt, card):
    os.makedirs(folder(fmt), exist_ok=True)
    store.write(os.path.join(folder(fmt), INDEX), card)


def profile(fmt):
    """Whose games these are: the profile given for this format, or for another one."""
    return next((p for p in (index(f)["profile"] for f in (fmt, *(x for x in ON_ARENA if x != fmt))) if p), None)


def link(who):
    return f"https://mtga.untapped.gg/profile/{who[0]}/{who[1]}" if who else None


def set_profile(fmt, text):
    m = _PROFILE.search(str(text or ""))
    if not m:
        raise NotDone("That isn't a profile link. On mtga.untapped.gg, open your profile and copy the address: it ends in two long codes.")
    card = index(fmt)
    card["profile"] = [m[1].lower(), m[2].upper()]
    _save(fmt, card)
    return card["profile"]


def event_format(event):
    """The format an Arena event is played in, None for limited, or "?" when the name doesn't say (a direct challenge)."""
    e = event or ""
    if any(x in e for x in untapped_log.LIMITED_MARKERS):
        return None
    if "Explorer" in e or "Pioneer" in e:
        return "Pioneer"
    if any(x in e for x in _OTHER):
        return next(x for x in _OTHER if x in e)
    return "?" if e.startswith("DirectGame") else "Standard" if untapped_log.is_constructed(e) else None


def load(fmt, match_id):
    """One match's games."""
    if not re.fullmatch(r"\w{6,40}", str(match_id)):
        raise NotDone("That isn't a match.")
    path = os.path.join(folder(fmt), f"{match_id}.json.gz")
    try:
        with gzip.open(path, "rt", encoding="utf-8") as fh:
            return json.load(fh)["games"]
    except FileNotFoundError:
        raise NotDone("That match isn't on file any more.") from None
    except (OSError, ValueError, EOFError, KeyError) as e:
        raise NotDone(f"That match's file can't be read ({e}). Delete it and get your games again.") from e


def _keep(fmt, match_id, games):
    path = os.path.join(folder(fmt), f"{match_id}.json.gz")
    raw = json.dumps(dict(version=VERSION, games=games), ensure_ascii=False, separators=(",", ":")).encode()
    with open(path + ".part", "wb") as fh:
        fh.write(gzip.compress(raw, 6, mtime=0))
    os.replace(path + ".part", path)


def delete(fmt, match_id):
    """To the bin. It stays off the list when games are next fetched, until it's put back. Returns the deletion's id."""
    card = index(fmt)
    row = next((m for m in card["matches"] if m["id"] == match_id), None)
    if row is None:
        raise NotDone("That match isn't on file any more.")
    tag = bin_.drop(folder(fmt), [f"{match_id}.json.gz"], f"{row['deck']}, {row['when'][:10]}")
    card["matches"] = [m for m in card["matches"] if m["id"] != match_id]
    card["out"] = [*card["out"], row]
    _save(fmt, card)
    return tag


def put_back(fmt, tag):
    files = bin_.put_back(folder(fmt), tag)
    card, ids = index(fmt), {f.split(".")[0] for f in files}
    card["matches"] = sorted([*card["matches"], *(m for m in card["out"] if m["id"] in ids)], key=lambda m: m["when"], reverse=True)
    card["out"] = [m for m in card["out"] if m["id"] not in ids]
    _save(fmt, card)


# ------------------------------------------------------------------------------------------------- getting them


def _sets(card, today=None):
    """The set codes to ask about: the newest BACK, and every one since the last asked about."""
    today = today or dt.date.today().isoformat()
    out = sorted((s for s in era.load_sets() if s.get("code") and s["release_date"] <= today), key=lambda s: s["release_date"], reverse=True)
    asked = [i for i, s in enumerate(out) if s["code"] in card["sets"]]
    return [s["code"] for s in out[: max(BACK, min(asked, default=0) + 1)]]


def _in_format(fmt, games, legal):
    """A challenge between friends says nothing about its format: this one's, when nearly all of the list is legal in it."""
    names = {c.lower() for g in games for c in g["main"]}
    return bool(names) and bool(legal) and sum(n in legal for n in names) >= 0.9 * len(names)


def get(fmt, sets=None, progress=None, stop=None, pause=PAUSE, cards=None):
    """Fetch what isn't on file: dict(new, matches, skipped: [sentences]). progress(done, total, what)."""
    from mtg_data.ingest import build_card_pool

    if fmt not in ON_ARENA:
        raise NotDone(f"Arena doesn't have {fmt}.")
    who = profile(fmt)
    if who is None:
        raise NotDone("Paste the address of your untapped.gg profile first.")
    card, tell, skipped = index(fmt), progress or (lambda *_: None), []
    card["profile"] = who
    have = {m["id"] for m in card["matches"] + card["out"]}
    todo, asked = [], []
    for code in sets or _sets(card):
        tell(0, 0, f"Asking about {code}")
        try:
            rows = untapped_log.fetch_matches(*who, code)
        except (urllib.error.URLError, OSError, ValueError) as e:
            skipped.append(f"untapped wouldn't list your {code} matches ({getattr(e, 'code', None) or e}).")
            continue
        asked.append(code)
        for m in rows if isinstance(rows, list) else ():
            sid, kind = m.get("short_id"), event_format(m.get("event_name"))
            if sid and sid not in have and kind in (fmt, "?") and isinstance(m.get("match_start"), (int, float)):
                have.add(sid)
                todo.append(m)
    if not asked and skipped:
        raise NotDone(" ".join(skipped) + " What's on file is still here.")
    if todo and cards is None:
        tell(0, len(todo), "Getting Arena's card names")
        cards = untapped_log.load_cards(os.path.join(HOME, "arena_cards"))
    legal = set(build_card_pool.load_attributes(fmt, resolve_data_dir(fmt))) if todo else set()
    os.makedirs(folder(fmt), exist_ok=True)
    new = 0
    for i, m in enumerate(sorted(todo, key=lambda m: m["match_start"], reverse=True)):  # the newest first, so stopping early keeps those
        if stop is not None and stop.is_set():
            break
        when = dt.datetime.fromtimestamp(m["match_start"] / 1000, tz=dt.timezone.utc)
        tell(i, len(todo), f"{m.get('friendly_deck_name') or 'A match'}, {when.date().isoformat()}")
        try:
            games = read(json.loads(untapped_log._get(f"{untapped_log.API}/upload-log/{m['short_id']}")), cards, m.get("friendly_system_seat_id"))
        except (urllib.error.URLError, OSError, ValueError, KeyError) as e:
            skipped.append(f"The match of {when.date().isoformat()} wouldn't come ({getattr(e, 'code', None) or type(e).__name__}).")
            continue
        time.sleep(pause)
        if not any(g["turns"] for g in games):
            continue  # conceded before a turn was played
        if event_format(m.get("event_name")) == "?" and not _in_format(fmt, games, legal):
            continue
        _keep(fmt, m["short_id"], games)
        card["matches"].append(dict(id=m["short_id"], when=when.isoformat(timespec="minutes"), event=m.get("event_name"), deck=m.get("friendly_deck_name") or "Unnamed",
                                    result="W" if m.get("winning_team_id") == m.get("friendly_team_id") else "L", games=[g["result"] or "?" for g in games]))  # fmt: skip
        card["matches"].sort(key=lambda x: x["when"], reverse=True)
        new += 1
        _save(fmt, card)  # each one as it lands: a stop, or a lost connection, keeps what came
    now = dt.datetime.now().isoformat(timespec="minutes")
    card["sets"].update({c: now for c in asked})
    _save(fmt, card)
    tell(len(todo), len(todo), "")
    return dict(new=new, matches=len(card["matches"]), skipped=skipped)


# ------------------------------------------------------------------------------------------------- from a terminal


def main(argv=None):
    p = argparse.ArgumentParser(prog="mtg arena", description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("what", choices=("get", "list", "check"))
    p.add_argument("--format", default=os.environ.get("MTG_FORMAT", "Standard"))
    p.add_argument("--profile", help="the address of your untapped.gg profile, kept for next time")
    p.add_argument("--set", action="append", metavar="CODE", help="get: ask about this set, by Arena's code (default: this one and the one before)")
    p.add_argument("--deck", help="list and check: only this deck, by its name on Arena")
    p.add_argument("--card", help="check: this card, turn by turn")
    p.add_argument("--policy", help="check: the playstyle the simulator pilots with (default: the page's)")
    p.add_argument("--json", action="store_true")
    a = p.parse_args(argv)
    fmt = next((f for f in ON_ARENA if f.lower() == a.format.lower()), a.format)
    try:
        if a.profile:
            set_profile(fmt, a.profile)
        if a.what == "get":
            got = get(fmt, a.set, lambda d, t, w: w and print(f"  {d + 1}/{t} {w}" if t else f"  {w}", file=sys.stderr))
            print(json.dumps(got) if a.json else f"{got['new']} new, {got['matches']} matches on file in {folder(fmt)}.")
            for x in got["skipped"]:
                print(f"  {x}", file=sys.stderr)
            return 2 if got["skipped"] else 0
        rows = [m for m in index(fmt)["matches"] if not a.deck or m["deck"].lower() == a.deck.lower()]
        if not rows:
            raise NotDone("No matches on file" + (f" with a deck called {a.deck!r}." if a.deck else ". Run: python mtg.py arena get --profile <your untapped.gg profile>"))
        if a.what == "list":
            print(json.dumps(rows) if a.json else "\n".join(f"{m['when'][:10]}  {m['result']}  {' '.join(m['games']):<6} {m['deck'][:32]:<33}{m['id']}" for m in rows))
            return 0
        from mtg_data.sim import side_by_side

        return side_by_side.command(fmt, a)
    except (NotDone, bin_.NotThere) as e:
        print(f"arena: {e}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
