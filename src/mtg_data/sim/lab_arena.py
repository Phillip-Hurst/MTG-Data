"""
What Matchup Lab's Your games tab asks: your Arena matches, the simulator set against them, one game to watch, and a note about it.

Fetching a match list and playing every turn of it take from seconds to a minute, so each goes on a thread, one at a time, and the
page asks how it's going. review/arena.py keeps the games and sim/side_by_side.py plays them; lab_server.py checks that a request
came from its own pages.
"""

import datetime as dt
import os
import re
import threading
import time
import traceback

from mtg_data.core import bin as bin_
from mtg_data.core import store
from mtg_data.core.paths import resolve_output_dir
from mtg_data.review import arena as games_
from mtg_data.sim import side_by_side, strategy

SURE = 0.7  # of its tries: what the simulator does this often from a turn is worth a line in a note about the game


class Job:
    """What's being fetched or played now, or how the last one ended."""

    def __init__(s):
        s.lock = threading.Lock()
        s.now = None

    def going(s):
        return bool(s.now and s.now["finished"] is None)

    def start(s, kind, fmt, work):
        """work(tell, stop) -> what to say when it's done, or None."""
        job = dict(kind=kind, format=fmt, done=0, total=0, what="", said=None, error=None, started=time.time(), finished=None, stop=threading.Event())

        def tell(done, total, what=""):
            job.update(done=done, total=total, what=what)

        def go():
            try:
                job["said"] = work(tell, job["stop"])
            except (ValueError, SystemExit) as e:  # a sentence for whoever asked
                job["error"] = str(e)
            except Exception as e:  # shown on the page rather than lost on a console nobody watches
                job["error"] = f"{type(e).__name__}: {e}"
                traceback.print_exc()
            finally:
                job["finished"] = time.time()

        with s.lock:
            if s.going():
                raise games_.NotDone("Your games are being worked on already.")
            s.now = job
        threading.Thread(target=go, daemon=True).start()

    def state(s):
        return s.now and dict({k: v for k, v in s.now.items() if k != "stop"}, running=s.going(), stopping=s.now["stop"].is_set())


def arena(app, what, req):
    fmt = next((f for f in app.format_list() if f == req.get("format")), None)
    if fmt is None:
        raise games_.NotDone("That format isn't on your list.")
    if what == "state":
        return dict(job=app.arena.state())
    if what == "list":
        return _list(app, fmt)
    if what == "get":
        if req.get("link"):
            games_.set_profile(fmt, req["link"])
        elif games_.profile(fmt) is None:
            raise games_.NotDone("Paste the address of your untapped.gg profile first.")
        app.arena.start("get", fmt, lambda tell, stop: _get(fmt, tell, stop))
        return _list(app, fmt)
    if what == "check":
        policy = strategy.playstyle(req.get("policy") or strategy.DEFAULT)
        if app.run and app.run["status"] == "running":
            raise games_.NotDone("A simulation is using the processor. Do this when it's done.")
        app.arena.start("check", fmt, lambda tell, stop: _check(app, fmt, policy, tell, stop))
        return _list(app, fmt)
    if what == "stop":
        if app.arena.going():
            app.arena.now["stop"].set()
        return dict(job=app.arena.state())
    if what == "cards":
        got = side_by_side.last(fmt)
        if got is None:
            raise games_.NotDone("The simulator hasn't played your games yet.")
        return side_by_side.table(got, req.get("deck") or None)
    if what == "open":
        return _open(app, fmt, str(req["id"]), int(req["game"]))
    if what == "watch":
        got = side_by_side.last(fmt)
        r = side_by_side.watch(fmt, app.format_data(fmt), str(req["id"]), int(req["game"]), int(req["turn"]), int(req["seed"]), got["policy"] if got else strategy.DEFAULT)
        for e in r["events"]:  # their hand was dealt to fill the seat: it isn't what they had
            e["state"] = dict(e["state"], them=dict(e["state"]["them"], hand=[dict(hidden=True)] * len(e["state"]["them"]["hand"])))
        return dict(events=r["events"], missing=r["missing"])
    if what == "delete":
        binned = games_.delete(fmt, str(req["id"]))
        return dict(_list(app, fmt), binned=binned)
    if what == "restore":
        games_.put_back(fmt, str(req["id"]))
        return _list(app, fmt)
    if what == "empty":
        bin_.empty(games_.folder(fmt), req.get("id"))
        return _list(app, fmt)
    if what == "note":
        return dict(note=_note(app, fmt, str(req["id"])))
    return None


def _list(app, fmt):
    card, got = games_.index(fmt), side_by_side.last(fmt)
    return dict(
        on_arena=fmt in games_.ON_ARENA,
        link=games_.link(games_.profile(fmt)),
        matches=card["matches"],
        asked=max(card["sets"].values(), default=None),
        bin=bin_.kept(games_.folder(fmt)),
        check=got and dict({k: got[k] for k in ("when", "policy", "tries", "old")}, turns=len(got["records"])),
        job=app.arena.state(),
    )


def _get(fmt, tell, stop):
    got = games_.get(fmt, progress=tell, stop=stop)
    said = f"{got['new']} new match{'' if got['new'] == 1 else 'es'}." if got["new"] else "No new matches."
    return " ".join([said, *got["skipped"][:4]])


def _check(app, fmt, policy, tell, stop):
    tell(0, 0, "Reading the format's cards and decks")
    fd = app.format_data(fmt)
    side_by_side.check(fmt, fd, policy, progress=lambda d, t: tell(d, t, ""), stop=stop)
    return None


# ------------------------------------------------------------------------------------------------- one game, as the replay draws it


def _open(app, fmt, match_id, n):
    m = next((m for m in games_.index(fmt)["matches"] if m["id"] == match_id), None)
    game = next((g for g in games_.load(fmt, match_id) if g["n"] == n), None) if m else None
    if game is None:
        raise games_.NotDone("That game isn't on file any more.")
    fd, got = app.format_data(fmt), side_by_side.last(fmt)
    names = {}

    def full(face):
        if face not in names:
            names[face] = (fd.index.resolve(face) if face else None) or face
        return names[face]

    done = set()
    for e in game["events"]:
        if e["state"] is not None and id(e["state"]) not in done:
            done.add(id(e["state"]))
            _dress(e["state"], full)
    here = {r["turn"]: r for r in got["records"] if r["id"] == match_id and r["game"] == n} if got else {}
    turns = [dict(turn=t["turn"], at=t["at"], cast=t["cast"], lands=t["lands"], used=t["used"], **{k: here[t["turn"]][k] for k in ("sim", "missing") if t["turn"] in here}) for t in game["turns"]]
    return dict(match=m, game=n, games=len(m["games"]), first=game["first"], result=game["result"], events=game["events"], turns=turns,
                theirs=next((r["theirs"] for r in here.values()), None) or side_by_side.their_list(game["theirs"], fd.pools, fd.index)[0],
                tries=got["tries"] if got else None, policy=got["policy"] if got else None)  # fmt: skip


def _dress(state, full):
    """The parts of a table the replay looks for that an Arena log doesn't have, and each card's whole name for its picture."""
    for side in ("us", "them"):
        P = state[side]
        P.update(commander=None, rocks=[], monarch=False, posture=None)
        P["hand"] = [dict(name=full(c["face"]), face=c["face"]) if c.get("face") else dict(hidden=True) for c in P["hand"]]
        for zone in ("graveyard", "exile", "lands", "board"):
            for c in P[zone]:
                c["name"] = None if c.get("token") else full(c.get("printed") or c["face"])


# ------------------------------------------------------------------------------------------------- a note about a match


def _note(app, fmt, match_id):
    """Start a review of a match: a heading a game, and under it the turns the simulator plays another way. Returns the note's id."""
    m = next((m for m in games_.index(fmt)["matches"] if m["id"] == match_id), None)
    if m is None:
        raise games_.NotDone("That match isn't on file any more.")
    got, day = side_by_side.last(fmt), dt.datetime.fromisoformat(m["when"]).astimezone().date().isoformat()
    folder, slug = resolve_output_dir(fmt), re.sub(r"[^a-z0-9]+", "-", fmt.lower())
    called = " ".join(re.sub(r'[\\/:*?"<>|\x00-\x1f]', "-", m["deck"]).split()).strip(". ") or "Unnamed"
    base, n = f"VOD Review - {called} {day}", 1
    id_ = f"{base}.md"
    while os.path.exists(os.path.join(folder, id_)):
        with open(os.path.join(folder, id_), encoding="utf-8") as fh:
            if match_id in fh.read():
                return id_  # this match's note already
        n += 1
        id_ = f"{base} ({n}).md"
    out = ["---", "type: note", f"date: {day}", f"written: {dt.date.today().isoformat()}", f"tags: [mtg, {slug}, vod-review]", f"source: untapped:{match_id}", "---", "",
           f"# {m['deck']}, {day}", "", f"{'Won' if m['result'] == 'W' else 'Lost'} the match, {m['games'].count('W')}-{m['games'].count('L')} in games.", ""]  # fmt: skip
    for g in games_.load(fmt, match_id):
        out += [f"## Game {g['n']}: {'won' if g['result'] == 'W' else 'lost'}, on the {'play' if g['first'] == 'us' else 'draw'}", ""]
        rows = []
        for r in got["records"] if got else ():
            if r["id"] == match_id and r["game"] == g["n"]:
                cast, times, *_ = r["sim"][0]
                if cast != r["cast"] and times >= SURE * got["tries"]:
                    rows.append(f"- **Turn {r['turn']}.** You {_did(r['cast'])}. The simulator {_did(cast)}, {times} tries in {got['tries']}.")
        out += rows + ([""] if rows else [])
    store.write_text(os.path.join(folder, id_), "\n".join(out).rstrip() + "\n")
    return id_


def _did(cast):
    return "cast " + " and ".join([", ".join(cast[:-1]), cast[-1]] if len(cast) > 1 else cast) if cast else "cast nothing"
