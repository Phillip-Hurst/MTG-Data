"""
Past simulations: every run Matchup Lab plays is kept, with what it was asked, what it found and what a replay needs.

A run used to live in the server's memory and in one report named after the deck and the day. The next run took its place on the
page, a second one that day wrote over its report, and closing the lab ended its replays. Its games were kept for 30 days under names
nothing could read back.

One folder a run, under simulations/ in the format's folder (~/.mtg-data/simulations/<format> without a workspace), so both PCs that
share a workspace see the same list:

    run.json          what the list shows: the deck, when, the options, each matchup's result, the name and the comment you gave it
    report.md         the report, for reading in any program, or by Claude
    results.json.gz   everything the Results tab draws
    state.json.gz     the lists and card data a replay plays with

It's kept until it's deleted, and a deleted one waits in the bin beside it. Playing the same thing again with more games takes the
place of the shorter run and keeps its name and comment. Reports from before 4.3.0 are listed too, without their replays.
"""

import datetime as dt
import gzip
import hashlib
import json
import os
import re

from mtg_data import __version__
from mtg_data.core import bin as bin_
from mtg_data.core import store, workspace
from mtg_data.core.paths import resolve_output_dir
from mtg_data.sim import matchup_lab as lab

HOME = os.path.join(os.path.expanduser("~"), ".mtg-data", "simulations")
FOLDER = "simulations"
OLD = re.compile(r"matchup_lab_(.+)_(\d{4}-\d\d-\d\d)\.json")
BETTER = {"LW", "OW", "LO"}  # as is -> with the variant, for one seed
WORSE = {"WL", "WO", "OL"}
SETUP = ("deck", "deck_name", "swaps", "opponents", "styles", "policy", "realistic", "games", "turns", "pool")


class NotDone(ValueError):
    """Something to say to whoever asked, as a sentence."""


def folder(fmt):
    root = workspace.formats().get(fmt, {}).get("root")
    return os.path.join(root, FOLDER) if root and os.path.isdir(root) else os.path.join(HOME, re.sub(r"[^\w -]", "-", fmt))


# ------------------------------------------------------------------------------------------------- what a run found


def results(fd, state, out, deck_name, games, elapsed):
    """What the Results tab draws, from what matchup_lab.run returned."""
    res, outc, shares = out["results"], out["outcomes"], state["shares"]
    base = res.get("as is", {})
    rows = []
    for o in state["pools"]:
        b = base.get(o)
        if not b:
            continue
        seq = outc["as is"].get(o, "")
        lists = state["pools"][o]["lists"]
        row = dict(opponent=o, commander=lists[0].get("commander") if lists else None,
                   share=shares[o], policy=state["policies"][o], games=b["games"], win=b[lab.WIN], loss=b[lab.LOSS],
                   open=round(100 - b[lab.WIN] - b[lab.LOSS], 1), margin=_margin(b[lab.WIN], b["games"]),
                   stats=_stats(b), variants={}, fit=fd.fit(o), full=fd.played_in_full(o), face=fd.face(o))  # fmt: skip
        for v in state["order"][1:]:
            other = outc.get(v, {}).get(o)
            pr = lab.paired(seq, other) if other else None
            if pr:
                d, m, n = pr
                changed = [i for i in range(n) if seq[i] != other[i]]
                row["variants"][v] = dict(delta=d, margin=m, games=n, win=res[v][o][lab.WIN],
                                          loss=res[v][o][lab.LOSS], changed=len(changed),
                                          better=[i for i in changed if seq[i] + other[i] in BETTER][:200],
                                          worse=[i for i in changed if seq[i] + other[i] in WORSE][:200],
                                          after="".join(other[:5000]))  # fmt: skip
        row["seq"] = seq[:5000]
        rows.append(row)
    field = {}
    for v in state["order"]:
        if res.get(v):
            field[v] = dict(win=lab.field(res[v], shares, lab.WIN), loss=lab.field(res[v], shares, lab.LOSS))
    sound = {o: b for o, b in base.items() if not (fd.fit(o) or {}).get("off")}
    trusted = None
    if sound and len(sound) < len(base):
        trusted = dict(win=lab.field(sound, shares, lab.WIN), loss=lab.field(sound, shares, lab.LOSS),
                       decks=len(sound), left_out=len(base) - len(sound))  # fmt: skip
    return dict(
        deck=deck_name, commander=state["cmd"], format=state["prof"]["name"], games=games, turns=state["turns"],
        complete=out["complete"], played=out["games_played"], resumed=out["resumed"],
        realistic=state["realistic"], variants=state["order"], rows=rows, field=field, trusted=trusted,
        caution=lab.forecast_words(fd.fit_file(), state["prof"]["name"]),
        cover=lab.cover_words(fd, {o: w for o, w in shares.items() if o in base},
                              fd.cover(state["variants"]["as is"], state["cmd"])[0]).strip(),
        field_delta=_field_delta(rows, state["order"][1:]), since=state["since"], elapsed=elapsed,
    )  # fmt: skip


def _field_delta(rows, variants):
    out = {}
    for v in variants:
        parts = [(r["share"], r["variants"][v]) for r in rows if v in r["variants"]]
        if not any(w for w, _ in parts):
            parts = [(1, x) for _, x in parts]
        tot = sum(w for w, _ in parts)
        if tot:
            d = sum(w * x["delta"] for w, x in parts) / tot
            m = (sum((w / tot) ** 2 * x["margin"] ** 2 for w, x in parts)) ** 0.5
            out[v] = dict(delta=round(d, 2), margin=round(m, 2))
    return out


def _margin(pct, n):
    p = pct / 100
    return round(100 * 1.96 * (p * (1 - p) / max(1, n)) ** 0.5, 1)


def _stats(summary):
    keep = ("mulligan %", "land drop 4 by turn 4 %", "threat down by our T3 %", "our commander resolved by T5 %",
            "fundamental turn (first untap with a threat), mean", "untapped with a threat by our T5 %",
            "we countered their commander %")  # fmt: skip
    names = {"fundamental turn (first untap with a threat), mean": "first turn untapping with a threat, average"}
    return {names.get(k, k): (round(summary[k], 1) if k.endswith("mean") else summary[k]) for k in keep if k in summary}


# ------------------------------------------------------------------------------------------------- keeping one


def keep(fd, state, out, setup, elapsed, by="page"):
    """Write a run down. setup is what was asked for, as the page sends it. Returns its id."""
    fmt, name, games = state["prof"]["name"], setup.get("deck_name") or "deck", setup["games"]
    R = results(fd, state, out, name, games, elapsed)
    top = folder(fmt)
    now = dt.datetime.now()
    key = _key(state)
    played = sum(r["games"] for r in R["rows"])
    card = dict(
        format=fmt, deck=name, title="", comment="", commander=state["cmd"], when=now.isoformat(timespec="seconds"), by=by, version=__version__,
        key=key, games=games, played=played, turns=state["turns"], complete=out["complete"], elapsed=elapsed, variants=state["order"],
        realistic=state["realistic"], since=state["since"], face=state["cmd"] or _own_face(fd, state), field=R["field"], field_delta=R["field_delta"],
        trusted=R["trusted"], rows=[[r["opponent"], r["share"], r["win"], r["loss"], r["games"]] for r in R["rows"]],
        setup={k: os.path.basename(setup[k]) if k == "pool" and setup[k] else setup[k] for k in SETUP if k in setup},
    )  # fmt: skip
    old = next((r for r in _kept(fmt) if r.get("key") == key and r["played"] <= played), None)
    if old:  # the same thing, played further
        card.update(title=old["title"], comment=old["comment"])
    id_ = old["id"] if old else _free(top, f"{now:%Y-%m-%d %H%M%S} {re.sub(r'[^A-Za-z0-9]+', ' ', name).strip()[:40]}".strip())
    box = os.path.join(top, id_)
    os.makedirs(box, exist_ok=True)
    text, _payload = lab.report(fd, state, name, games, out)
    store.write_text(os.path.join(box, "report.md"), text)
    _zip(os.path.join(box, "results.json.gz"), R)
    _zip(os.path.join(box, "state.json.gz"), state)
    store.write(os.path.join(box, "run.json"), card)  # last: a run without it was never finished being written, and isn't listed
    return id_


def _key(state):
    """What was played, whatever number of games: the same lists, opponents, playstyles and options."""
    pools = {o: [[lst["cards"], lst.get("commander")] for lst in p["lists"]] for o, p in state["pools"].items()}
    what = [lab.run_key(state), state["variants"], state["order"], pools, state["policies"]]
    return hashlib.sha256(json.dumps(what, sort_keys=True, default=str).encode()).hexdigest()[:16]


def _own_face(fd, state):
    """A card to picture your list by: the nonland card it plays most of that the fewest opponents do."""
    ours = {}
    for c in state["variants"]["as is"]:
        ours[c] = ours.get(c, 0) + 1
    theirs = [set(lst["cards"]) for p in state["pools"].values() for lst in p["lists"]]
    spells = [c for c in ours if c in fd.atomic and "Land" not in fd.atomic[c][0].get("types", [])]
    return max(spells, key=lambda c: (min(4, ours[c]) - 4 * sum(c in t for t in theirs) / max(1, len(theirs)), c), default=None)


def _free(top, name):
    n, id_ = 1, name
    while os.path.exists(os.path.join(top, id_)):
        n += 1
        id_ = f"{name} {n}"
    return id_


def _zip(path, obj):
    tmp = path + ".part"
    with gzip.open(tmp, "wt", encoding="utf-8", compresslevel=6) as fh:
        json.dump(obj, fh, ensure_ascii=False)
    store.move(tmp, path)


def _unzip(path):
    try:
        with gzip.open(path, "rt", encoding="utf-8") as fh:
            return json.load(fh)
    except FileNotFoundError:
        raise NotDone("That part of the run isn't on this PC.") from None
    except (OSError, ValueError, EOFError) as e:
        raise NotDone("That run's files won't open. If they're in OneDrive, they may still be on their way to this PC.") from e


# ------------------------------------------------------------------------------------------------- the list


def _kept(fmt):
    top, out = folder(fmt), []
    for id_ in sorted(os.listdir(top), reverse=True) if os.path.isdir(top) else ():
        if id_.startswith("."):
            continue
        try:
            card = store.read(os.path.join(top, id_, "run.json"), None)
        except store.Unreadable:
            continue
        if isinstance(card, dict) and "rows" in card:
            out.append({**card, "id": id_})
    return sorted(out, key=lambda r: r["when"], reverse=True)


def _reports(fmt):
    """Runs from before they were kept: the JSON beside each report."""
    top, out = resolve_output_dir(fmt), []
    for n in sorted(os.listdir(top), reverse=True) if os.path.isdir(top) else ():
        m = OLD.fullmatch(n)
        if not m:
            continue
        try:
            d = store.read(os.path.join(top, n), {})
        except store.Unreadable:
            continue
        base = d.get("results", {}).get("as is") if isinstance(d, dict) else None
        if not base or d.get("format") != fmt:
            continue
        out.append(dict(
            id=n, old=True, format=fmt, deck=d["deck"], title="", comment="", commander=d.get("commander"), when=f"{m.group(2)}T12:00:00", by="report",
            games=d["games"], played=sum(b["games"] for b in base.values()), turns=d["turns"], complete=d["complete"], elapsed=None,
            variants=d["variants"], realistic=d.get("realistic", True), since=d.get("since"), face=d.get("commander"), trusted=None,
            field={v: dict(win=x[lab.WIN], loss=x[lab.LOSS]) for v, x in d["field"].items()}, field_delta={}, setup=None,
            rows=[[o, d["shares"].get(o, 0), b[lab.WIN], b[lab.LOSS], b["games"]] for o, b in base.items()],
        ))  # fmt: skip
    return out


def listing(fmt):
    return sorted([*_kept(fmt), *_reports(fmt)], key=lambda r: r["when"], reverse=True)


def _find(fmt, id_):
    got = next((r for r in listing(fmt) if r["id"] == id_), None)
    if got is None:
        raise NotDone("That run isn't there any more.")
    return got


def load(fmt, id_):
    """(its card, what the Results tab draws)"""
    card = _find(fmt, id_)
    R = _from_report(fmt, card) if card.get("old") else _unzip(os.path.join(folder(fmt), id_, "results.json.gz"))
    return card, dict(R, run=id_, when=card["when"], title=card["title"], comment=card["comment"], replays=not card.get("old"))


def _from_report(fmt, card):
    """The Results tab's numbers from an old report. It kept each version's win rate and not each game's result, so what a variant
    changed is the difference of two rates, with the wider margin that has."""
    d = store.read(os.path.join(resolve_output_dir(fmt), card["id"]), {})
    res, base, rows = d["results"], d["results"]["as is"], []
    for o, b in base.items():
        row = dict(opponent=o, commander=o if d.get("commander") else None, share=d["shares"].get(o, 0), policy=d["policies"].get(o), games=b["games"],
                   win=b[lab.WIN], loss=b[lab.LOSS], open=round(100 - b[lab.WIN] - b[lab.LOSS], 1), margin=_margin(b[lab.WIN], b["games"]),
                   stats=_stats(b), variants={}, fit=(d.get("fit") or {}).get(o), full=None, face=o if d.get("commander") else None, seq="")  # fmt: skip
        for v in d["variants"][1:]:
            x = res.get(v, {}).get(o)
            if x:
                m = (_margin(x[lab.WIN], x["games"]) ** 2 + row["margin"] ** 2) ** 0.5
                row["variants"][v] = dict(delta=round(x[lab.WIN] - b[lab.WIN], 1), margin=round(m, 1), games=x["games"], win=x[lab.WIN],
                                          loss=x[lab.LOSS], changed=0, better=[], worse=[], after="")  # fmt: skip
        rows.append(row)
    return dict(deck=d["deck"], commander=d.get("commander"), format=d["format"], games=d["games"], turns=d["turns"], complete=d["complete"],
                played=card["played"], resumed=0, realistic=d.get("realistic", True), variants=d["variants"], rows=rows, field=card["field"],
                trusted=None, caution="", cover="", field_delta=_field_delta(rows, d["variants"][1:]), since=d.get("since"), elapsed=None)  # fmt: skip


def replay(fmt, id_, variant, opp, seed):
    """One of its games again, from the lists and cards it was played with. `then` is how it came out at the time, in one letter:
    the simulator is the one installed now, and it may play a card differently than it did."""
    card = _find(fmt, id_)
    if card.get("old"):
        raise NotDone("This run is from an old report, which didn't keep its games.")
    state = _unzip(os.path.join(folder(fmt), id_, "state.json.gz"))
    if variant not in state["variants"] or opp not in state["pools"]:
        raise NotDone("That game isn't in this run.")
    out = lab.replay(state, variant, opp, seed)
    row = next((r for r in load(fmt, id_)[1]["rows"] if r["opponent"] == opp), {})
    seq = row.get("seq", "") if variant == "as is" else row.get("variants", {}).get(variant, {}).get("after", "")
    return dict(out, turns=state["turns"], policy=state["policies"][opp], our_commander=state["cmd"],
                then=seq[seed] if seed < len(seq) else None)  # fmt: skip


# ------------------------------------------------------------------------------------------------- changing one


def describe(fmt, id_, title=None, comment=None):
    """Give a run a name, or a comment of your own."""
    if _find(fmt, id_).get("old"):
        raise NotDone("This one is an old report. Its words are in the note beside it.")
    path = os.path.join(folder(fmt), id_, "run.json")
    card = store.read(path, {})
    if title is not None:
        card["title"] = " ".join(str(title).split())[:80]
    if comment is not None:
        card["comment"] = str(comment).strip()[:2000]
    store.write(path, card)


def delete(fmt, id_):
    card = _find(fmt, id_)
    what = f"{card['title'] or card['deck']}, {card['when'][:10]}"
    if card.get("old"):
        note = f"[C] matchup-lab {OLD.fullmatch(id_).group(1)} {card['when'][:10]}.md"
        return bin_.drop(resolve_output_dir(fmt), [id_, note], what)
    return bin_.drop(folder(fmt), [id_], what)


def as_note(fmt, id_):
    """The report as a note among the others. Returns the note's id: its file name in the notes folder."""
    card = _find(fmt, id_)
    if card.get("old"):
        return f"[C] matchup-lab {OLD.fullmatch(id_).group(1)} {card['when'][:10]}.md"
    try:
        with open(os.path.join(folder(fmt), id_, "report.md"), encoding="utf-8") as fh:
            text = fh.read()
    except OSError as e:
        raise NotDone("Its report isn't on this PC.") from e
    top = resolve_output_dir(fmt)
    called = " ".join(re.sub(r'[\\/:*?"<>|]', "-", card["title"] or card["deck"]).split()).strip(". ")
    base = f"[C] matchup-lab {called} {card['when'][:10]}"
    name, n = f"{base}.md", 1
    while os.path.exists(os.path.join(top, name)):
        with open(os.path.join(top, name), encoding="utf-8") as fh:
            if fh.read().strip() == text.strip():
                return name
        n += 1
        name = f"{base} ({n}).md"
    store.write_text(os.path.join(top, name), text)
    return name
