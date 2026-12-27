"""
What Matchup Lab's pages ask about the things a person keeps: notes, past runs, one event, and the changes made to the data.

Each function here answers one family of addresses (/api/notes/..., /api/runs/..., /api/event/..., /api/changes/...) for lab_server.py,
which checks that a request came from its own pages. The work is done where it belongs: core/notes.py, sim/runs.py, core/left_out.py,
classify/apply_corrections.py and classify/card_rules.py. None is returned for an address that isn't one of these.

Nothing here deletes a result. An event is left out and a name is given, and both are on a list with a way back. Notes and runs go to a
bin. The only things that can't be undone are the two that say so: emptying a bin.
"""

import glob
import os

from mtg_data.analyze import format_view, update_archetypes
from mtg_data.analyze import prep as prep_
from mtg_data.classify import apply_corrections, card_rules, deck_rule
from mtg_data.core import bin as bin_
from mtg_data.core import cardnames, left_out, store
from mtg_data.core import notes as notes_
from mtg_data.core.paths import resolve_data_dir, resolve_output_dir
from mtg_data.core.stats import spelling
from mtg_data.ingest import build_card_pool
from mtg_data.sim import formats
from mtg_data.sim import runs as runs_

BASICS = {"plains", "island", "swamp", "mountain", "forest", "wastes"}


def _format(app, req):
    """The format a request names, as it's spelled on the list."""
    name = next((f for f in app.format_list() if f == req.get("format")), None)
    if name is None:
        raise notes_.NotDone("That format isn't on your list.")
    return name


# ------------------------------------------------------------------------------------------------- notes


def notes(app, what, req):
    fmt = _format(app, req)
    folder = resolve_output_dir(fmt)
    if what == "list":
        return _shelf(folder)
    if what == "decks":
        return dict(decks=_decks(app, fmt, folder))
    if what == "find":
        return dict(found=notes_.find(folder, str(req.get("q") or "")))
    if what == "read":
        return _with_cards(app, fmt, notes_.read(folder, req["id"]))
    if what == "save":
        part = req.get("part")
        if not isinstance(req["text"], str) or not (part is None or type(part) is int):
            raise ValueError("a note is text")
        return _with_cards(app, fmt, notes_.save(folder, req["id"], req["version"], req["text"], part))
    if what == "new":
        numbers, title = None, str(req.get("title") or "")
        if req.get("kind") == "deck":
            view, _pool = app.view(fmt)
            deck = next((d["name"] for d in view["decks"] if spelling(d["name"]) == spelling(title)), None)
            numbers = deck and update_archetypes.matchup_section(deck, view)
            if deck and notes_.for_deck(folder, deck):
                raise notes_.NotDone(f"There's a note for {deck} already.")
        return _with_cards(app, fmt, notes_.new(folder, title, "deck" if req.get("kind") == "deck" else "note", fmt, numbers))
    if what == "rename":
        return dict(id=notes_.rename(folder, req["id"], req["title"]))
    if what == "delete":
        binned = notes_.delete(folder, req["id"])
        return dict(_shelf(folder), binned=binned)
    if what == "restore":
        back = bin_.put_back(folder, str(req["id"]))
        return dict(_shelf(folder), back=back)
    if what == "empty":
        bin_.empty(folder, req.get("id"))
        return _shelf(folder)
    return None


def _shelf(folder):
    return dict(notes=notes_.listing(folder), bin=bin_.kept(folder), folder=folder)


def _with_cards(app, fmt, note):
    """The note, and which cards it names: the page shows a picture of each."""
    text = "\n".join(p["text"] for p in note["parts"]).lower().replace("’", "'")
    return dict(note, cards=[c for c in _card_names(app, fmt) if c in text])


def _card_names(app, fmt):
    """Every card on file for a format, in lower case, by each name it goes by: the ones legal in it, and the ones its lists play."""
    data, stamp = resolve_data_dir(fmt), app.stamp(fmt)
    had = app.card_names.get(fmt)
    if not had or had[0] != stamp:
        names = set(build_card_pool.load_attributes(fmt, data))
        for path in glob.glob(os.path.join(data, "mtgtop8_*_events.json")) + glob.glob(os.path.join(data, "mtgo_*latest.json")):
            try:
                for ev in store.read(path, []):
                    for d in ev.get("decks", []):
                        names.update(c.lower() for k in ("mainboard", "sideboard") for c in cardnames.board(d.get(k)))
                        names.update(c.lower() for c in d.get("commanders") or ())
            except (store.Unreadable, AttributeError):
                continue  # the page that needs this file says so
        faces = {f.strip() for n in names for f in n.split(" // ")} - BASICS
        had = app.card_names[fmt] = (stamp, sorted((n for n in faces if len(n) > 2), key=lambda n: (-len(n), n)))
    return had[1]


def _decks(app, fmt, folder):
    """The decks people are playing, each with its note if it has one: what the results say goes at the top of a note about it."""
    view, pool = app.view(fmt)
    known = {spelling(notes_.title_of(n)): n for n in notes_._ids(folder) if notes_.kind_of(n) == "deck"}
    commander = bool((formats.profile(fmt) or {}).get("commander"))
    lists = {}
    for x in pool.lists:
        lists.setdefault(x.name, []).append(x)
    out = []
    for d in view["decks"]:
        note = known.get(spelling(notes_.title_of(notes_.file_name(d["name"]))))
        out.append(dict({k: d[k] for k in ("name", "share", "now", "move", "wins", "losses", "rate", "lo", "hi", "lists", "vague")},
                        note=note, face=prep_._face(pool, d["name"], lists.get(d["name"], []), pool.cards, commander)))  # fmt: skip
    return out


# ------------------------------------------------------------------------------------------------- past runs


def runs(app, what, req):
    fmt = _format(app, req)
    top = runs_.folder(fmt)
    if what == "list":
        return _runs(fmt)
    if what == "open":
        card, results = runs_.load(fmt, req["id"])
        return dict(results=results, setup=card.get("setup"))
    if what == "describe":
        runs_.describe(fmt, req["id"], req.get("title"), req.get("comment"))
        return _runs(fmt)
    if what == "delete":
        r = app.run
        runs_.delete(fmt, req["id"])
        if r and r.get("kept") == req["id"]:
            r["kept"] = None
        return _runs(fmt)
    if what == "restore":
        where = resolve_output_dir(fmt) if req.get("old") else top
        bin_.put_back(where, str(req["id"]))
        return _runs(fmt)
    if what == "empty":
        bin_.empty(top, req.get("id"))
        return _runs(fmt)
    if what == "note":
        return dict(note=runs_.as_note(fmt, req["id"]))
    if what == "folder":
        from mtg_data.sim.lab_server import open_path

        runs_._find(fmt, req["id"])
        open_path(top if os.path.isdir(top) else resolve_output_dir(fmt))
        return dict(ok=True)
    return None


def _runs(fmt):
    return dict(runs=[{k: v for k, v in r.items() if k not in ("setup", "key")} | {"again": bool(r.get("setup"))} for r in runs_.listing(fmt)],
                bin=bin_.kept(runs_.folder(fmt)), folder=runs_.folder(fmt))  # fmt: skip


# ------------------------------------------------------------------------------------------------- one event


def _still(app, fmt):
    if app.desk.working_on(fmt) is not None:
        raise notes_.NotDone(f"{fmt} is being updated. Make this change when that's done.")


def event(app, what, req):
    fmt = _format(app, req)
    data = resolve_data_dir(fmt)
    if what == "open":
        _view, pool = app.view(fmt, req.get("since"), req.get("level"))
        return dict(format_view.event(pool, req["id"], data), names=sorted({x.name for x in pool.lists if x.name}))
    if what == "out":
        _still(app, fmt)
        left_out.change(data, req["id"], bool(req.get("out", True)), str(req.get("name") or "")[:200], str(req.get("date") or "")[:10])
        return dict(ok=True)
    if what == "name":
        _still(app, fmt)
        view, pool = app.view(fmt, req.get("since"), req.get("level"))
        row = next((r for r in format_view.event(pool, req["id"], data)["rows"] if r["url"] and r["url"] == req["url"]), None)
        if row is None:
            raise notes_.NotDone("That list isn't in this event any more.")
        name = deck_rule._new_name(pool, req.get("name"))
        if name == row["deck"]:
            raise notes_.NotDone(f"It's called {name} already.")
        apply_corrections.name_one(data, row["url"], name, row["deck"], row["player"], req.get("event") or "")
        return dict(name=name)
    return None


# ------------------------------------------------------------------------------------------------- what's been changed by hand


def changes(app, what, req):
    fmt = _format(app, req)
    data = resolve_data_dir(fmt)
    if what == "undo":
        _still(app, fmt)
        if req["kind"] == "event":
            left_out.change(data, req["id"], False)
        elif req["kind"] == "list":
            apply_corrections.take_back(data, req["id"])
        else:
            have = card_rules.mine(data)
            i = next((i for i, r in enumerate(have) if card_rules.describe(r) == req["id"]), None)
            if i is None:
                raise notes_.NotDone("That name isn't on the list any more.")
            card_rules.undo(data, i)
    elif what != "list":
        return None
    single = apply_corrections.load_overrides(data)["overrides"]
    return dict(
        events=[dict(id=k, name=e.get("name") or e.get("id"), date=e.get("date"), when=e.get("when")) for k, e in left_out.load(data).items()],
        rules=[dict(id=card_rules.describe(r), when=r.get("ruled")) for r in card_rules.mine(data)],
        lists=[dict(id=u, name=r["archetype"], was=r.get("was"), player=r.get("player"), event=r.get("tournament"), when=r.get("decided"))
               for u, r in sorted(single.items(), key=lambda kv: kv[1].get("decided") or "", reverse=True)],
    )  # fmt: skip
