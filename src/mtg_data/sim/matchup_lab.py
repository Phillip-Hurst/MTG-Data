"""
matchup-lab: deck-sim's games, run from a page in the browser served from this machine.

    python mtg.py matchup-lab              opens the page (Matchup Lab.bat does the same)
    python mtg.py matchup-lab --no-gui --format "Duel Commander" --deck list.txt --vs Teferi --vs Uro --games 5000

Pick a format with scraped lists on disk, give it your list, choose matchups
or the full meta, and set the games per matchup. Swaps and a playstyle are
optional. The games are deck-sim's: same engine, same seeds, so a run here and
a deck-sim run with the same settings give the same numbers.

What's different is how it runs: the games are cut into chunks of 200 and
spread over every core but one, and each finished chunk is saved under
~/.mtg-data/lab. Any game already played with the same list (or swap), opponent lists,
playstyle and engine is reused: a stopped run picks up where it stopped, more
games adds to what's there, and adding a swap replays only the swap. A change to the engine starts afresh, and
chunks untouched for 30 days are cleared. The report lands in the format's insights
folder as [C] matchup-lab <deck> <date>.md, with its JSON beside it.

Game 1 only, and only the combos in combos.py are played: compare variants with
this; don't read its win rates as predictions (sim-check measures how far off they are).
"""

import argparse
import collections
import concurrent.futures as cf
import contextlib
import datetime
import glob
import gzip
import hashlib
import json
import multiprocessing as mp
import os
import random
import re
import shutil
import sys
import threading
import time

from mtg_data import __version__
from mtg_data.core.paths import CONFIG_DIR as _CONFIG
from mtg_data.core.paths import format_configured, resolve_data_dir, resolve_output_dir
from mtg_data.sim import cardpool, coverage, engine, formats, opponents, strategy
from mtg_data.sim import forge as forgemod

CHUNK = 200  # games per job: the unit of progress and of resuming. Changing it orphans saved chunks.
POLICIES = strategy.PLAYSTYLES  # position-pacing, e.g. midrange-cautious: see strategy.py
CHECKPOINTS = os.path.join(os.path.expanduser("~"), ".mtg-data", "lab")
KEEP_DAYS = 30
FIT_OFF = 0.12  # a deck whose match win rate the sim misses by this much is flagged
FIT_MATCHES = 30  # real matches it takes to say so: a win rate good to about 9 points either way
_SIM = os.path.dirname(os.path.abspath(__file__))


class LabError(Exception):
    """Something the user has to fix before a run: the message says what. .problems lists deck problems."""

    def __init__(self, msg, problems=()):
        super().__init__(msg)
        self.problems = list(problems)


def available_formats():
    """Two-player formats with scraped lists on disk: [(name, data folder)], in the order formats.py lists them."""
    out, seen = [], set()
    for key in formats.FORMATS:
        prof = formats.profile(key)
        if prof["players"] > 2 or prof["name"] in seen:
            continue
        if not (format_configured(prof["name"]) or os.environ.get("MTG_DATA_DIR")):
            continue
        d = resolve_data_dir(prof["name"])
        if glob.glob(os.path.join(d, "mtgo_*latest.json")) or glob.glob(os.path.join(d, "mtgtop8_*_events.json")):
            seen.add(prof["name"])
            out.append((prof["name"], d))
    return out


def _slug(s):
    return re.sub(r"[^a-z0-9]+", "-", s.lower()).strip("-") or "deck"


class FormatData:
    """A format loaded once: its card data, Forge scripts, era and opponent pools (the top `top`)."""

    def __init__(s, fmt, top=30, min_lists=3, since=None, pool_file=None, refresh=False, log=print):
        s.prof = formats.profile(fmt)
        s.min_lists = min_lists
        if s.prof is None:
            raise LabError(f"unknown format {fmt!r}. Known: {', '.join(formats.known())}")
        if s.prof["players"] > 2:
            raise LabError(f"{s.prof['name']} is a {s.prof['players']}-player format; the engine plays two")
        s.data_dir = resolve_data_dir(s.prof["name"])
        try:
            s.atomic = cardpool.load_atomic(s.data_dir, refresh=refresh)
        except RuntimeError as e:
            raise LabError(str(e)) from e
        s.index = cardpool.Index(s.atomic)
        s.scripts = forgemod.load_scripts(s.data_dir, refresh=refresh, quiet=True)
        if not s.scripts:
            log("matchup-lab: no Forge card scripts: the oracle-text tagger reads cards, and coverage will be low")
        s.since, s.pools_note, era = since, "", None
        if not s.since and not pool_file:
            try:
                from mtg_data.core.era import resolve_era

                era = resolve_era(s.prof["name"])["start_str"]
            except Exception as e:  # the era is advice here, not a gate
                log(f"matchup-lab: no era for {s.prof['name']} ({e}); using every list on disk")
        if era:
            s.pools, s.report, s.since, s.pools_note = opponents.load_current(
                s.prof, s.data_dir, s.index, era, top=top, min_lists=min_lists
            )
            if s.pools_note:
                log(f"matchup-lab: {s.pools_note}")
        else:
            s.pools, s.report = opponents.load_pools(
                s.prof, s.data_dir, s.index, since=s.since, top=top, min_lists=min_lists, pool_file=pool_file
            )
        if not s.pools:
            raise LabError(f"no opponent pools with {min_lists}+ lists in {s.data_dir}. Run the format's scrape first.")

    def deck(s, text, commander=None):
        """Parse and check a list. Returns dict(main, commanders, cmd, ours, ident); LabError if it isn't legal."""
        parsed = cardpool.parse_decklist(text)
        if s.prof["commander"]:
            parsed = cardpool.split_trailing_commander(parsed, s.index)
            if commander:
                parsed["commander"] = [commander]
                parsed["main"].pop(commander, None)
        else:
            parsed = cardpool.split_trailing_sideboard(parsed)
        main = parsed["main"]
        if not main:
            raise LabError("no cards in the list")
        cmds = parsed["commander"] if s.prof["commander"] else []
        problems = cardpool.check_deck(main, cmds, s.prof, s.index)
        if not s.prof["commander"] and sum(parsed["side"].values()) > 15:
            problems.append(f"the sideboard has {sum(parsed['side'].values())} cards; the limit is 15")
        if len(cmds) > 1:
            problems.append("two commanders: partners are not modelled yet")
        if problems:
            raise LabError("the deck isn't legal as entered", problems)
        ours = [s.index.resolve(n) for n, k in main.items() for _ in range(k)]
        return dict(
            main=main,
            commanders=cmds,
            cmd=s.index.resolve(cmds[0]) if cmds else None,
            ours=ours,
            ident=cardpool.colour_identity(main, cmds, s.index),
            size=sum(main.values()) + len(cmds),
            side=sum(parsed["side"].values()),
        )

    def variants(s, deck, swaps=()):
        """[(label, cards)]: the list as is, then one variant per line (cardpool.swap_cards)."""
        try:
            return [("as is", deck["ours"])] + [
                cardpool.swap_cards(deck["ours"], line, s.prof, s.index, deck["ident"])
                for line in swaps
                if line.strip(" ;")
            ]
        except ValueError as e:
            raise LabError(str(e)) from e

    def pilot(s, key):
        """How the opponents under this pool key are piloted, in words (strategy.pilot on its first list)."""
        done = s.__dict__.setdefault("_pilots", {})
        if key in done:
            return done[key]
        lst = s.pools[key]["lists"][0]
        with using(s.atomic, s.scripts):
            cards = [engine.card_for(c, lst["ident"]) for c in lst["cards"]]
            cmd = engine.card_for(lst["commander"], lst["ident"]) if lst.get("commander") else None
            done[key] = strategy.describe(strategy.pilot(cmd and cmd["face"], cards))
        return done[key]

    def face(s, key):
        """The card to picture a deck by: its commander, else the nonland card its lists play and others' don't."""
        if "_faces" not in s.__dict__:
            cards = {k: [c for lst in p["lists"] for c in set(lst["cards"])] for k, p in s.pools.items()}
            seen = {k: collections.Counter(c) for k, c in cards.items()}
            total = sum(seen.values(), collections.Counter())
            s._faces = {}
            for k, p in s.pools.items():
                spells = [c for c in seen[k] if c in s.atomic and "Land" not in s.atomic[c][0].get("types", [])]
                best = max(spells, key=lambda c: (seen[k][c] ** 2 / total[c], c), default=None)
                s._faces[k] = (p["lists"][0].get("commander") if p["lists"] else None) or best
        return s._faces.get(key)

    def cover(s, cards, cmd=None):
        """(% of a list's nonland cards the engine plays in full, the names it ignores: bodies and blanks)."""
        with using(s.atomic, s.scripts):
            got = coverage.summarise([*cards, *([cmd] if cmd else [])], s.atomic)
        ignored = [n.split(" // ")[0] for n, e in got["not_in_full"].items() if e["status"] == "ignored"]
        return round(got["played_in_full_pct"]), ignored

    def played_in_full(s, key):
        """The share of this opponent's nonland cards the engine plays in full, in %, over its first dozen lists."""
        done = s.__dict__.setdefault("_cover", {})
        if key not in done:
            some = dict(s.pools[key], lists=s.pools[key]["lists"][:12])
            with using(s.atomic, s.scripts):
                done[key] = round(coverage.pool_summary(some, s.atomic)["played_in_full_pct"])
        return done[key]

    def creature_types(s):
        if "_types" not in s.__dict__:
            s._types = sorted(forgemod.creature_types(s.scripts))
        return s._types

    def fit_file(s):
        """sim-check's saved fit for this format, or {}: one against your own scrapes before the one that ships."""
        if "_fit" not in s.__dict__:
            s._fit = {}
            for folder in (_CONFIG, s.data_dir):
                try:
                    with open(os.path.join(folder, f"sim_fit_{_slug(s.prof['name'])}.json"), encoding="utf-8") as fh:
                        s._fit = json.load(fh)
                except (OSError, ValueError):
                    pass
        return s._fit

    def fit(s, key):
        """How this opponent's win rate in the sim compares with real results (sim-check --save): dict(sim, real,
        matches, off), or None without FIT_MATCHES real ones. off: "strong" or "weak" when the sim misses by FIT_OFF."""
        d = s.fit_file().get("decks", {}).get(key)
        if not d or d["matches"] < FIT_MATCHES:
            return None
        gap = d["sim"] - d["real"]
        return dict(d, off="strong" if gap >= FIT_OFF else "weak" if gap <= -FIT_OFF else "")

    def match(s, names):
        """Pool keys for the names given: exact first, else every pool whose name contains it (any case)."""
        keys = []
        for n in names:
            hit = [k for k in s.pools if k.lower() == n.lower()] or [k for k in s.pools if n.lower() in k.lower()]
            if not hit:
                raise LabError(f"no matchup called {n!r}. Pools: {', '.join(s.pools)}")
            keys += [k for k in hit if k not in keys]
        return keys

    def card_data(s, keys):
        """(the card data, the Forge scripts) for these cards alone: what goes to a worker."""
        db, forge = s.index.subset(keys), {}
        for k in db:
            for name in {k, k.split(" // ")[0], *(f.get("faceName") for f in s.atomic[k] if f.get("faceName"))}:
                if name in s.scripts:
                    forge[name] = s.scripts[name]
        return db, forge

    def state(
        s, deck, variants, opps, policy=strategy.DEFAULT, turns=15, hold_weight=1.0, policies=None, realistic=True
    ):
        """What every worker needs, small enough to send once: the card data for these cards only.
        realistic: opponents are piloted as their decks are in coverage (strategy.pilot); False: they tap out.
        policy is the playstyle for every matchup; policies {opponent: playstyle} overrides it per matchup."""
        try:
            policy = strategy.playstyle(policy)
            policies = {o: strategy.playstyle((policies or {}).get(o, policy)) for o in opps}
        except ValueError as e:
            raise LabError(str(e)) from e
        keys = set(deck["ours"]) | ({deck["cmd"]} if deck["cmd"] else set())
        for _l, v in variants:
            keys |= set(v)
        for o in opps:
            for lst in s.pools[o]["lists"]:
                keys |= set(lst["cards"]) | ({lst["commander"]} if lst["commander"] else set())
        db, forge = s.card_data(keys)
        return dict(
            prof=s.prof,
            db=db,
            forge=forge,
            types=s.creature_types(),
            variants=dict(variants),
            order=[v[0] for v in variants],
            pools={o: s.pools[o] for o in opps},
            shares={o: s.pools[o]["share"] for o in opps},
            cmd=deck["cmd"],
            ident=deck["ident"],
            policy=policy,
            policies=policies,
            turns=turns,
            hold_weight=hold_weight,
            realistic=realistic,
            since=s.since,
        )


# ------------------------------------------------------------------------------------------- running

_W = {}
_ENGINE = threading.RLock()


@contextlib.contextmanager
def using(db, scripts, types=None):
    """The engine holds one format's cards at a time, and the page's requests run in threads: a pasted list checked
    while a format loaded found the cards half swapped, and one of the two failed with a card's name for an error."""
    with _ENGINE:
        if engine.LOADED[0] is not db or engine.LOADED[1] is not scripts:
            engine.set_db(db)
            engine.set_forge(scripts, types)
        yield


def _load(state, halt=None):
    """A worker's start: the run's cards and lists. halt, an Event shared with the run, is set when Stop is pressed."""
    engine.set_db(state["db"])
    engine.set_forge(state["forge"], state.get("types"))
    _W.clear()
    _W.update(state)
    _W["halt"] = halt


def _job(job, halt=None):
    """Play one chunk: (variant, opponent, first seed, games) -> (job, rows). The seeds are deck-sim's. halt() is
    asked before each game, and a chunk it stops is None: a chunk is saved whole or not at all."""
    vname, opp, start, n = job
    if halt is None and _W.get("halt") is not None:  # a PC's worker: the run's Stop, shared between processes
        halt = _W["halt"].is_set
    us = {"cards": _W["variants"][vname], "commander": _W["cmd"], "ident": _W["ident"]}
    lists = _W["pools"][opp]["lists"]
    rows = []
    for seed in range(start, start + n):
        if halt is not None and halt():
            return None
        lst = lists[random.Random(seed * 7919 + 17).randrange(len(lists))]
        rows.append(
            engine.play(us, lst, _W["prof"], seed, policy=_W["policies"][opp], hold_weight=_W["hold_weight"],
                        turns=_W["turns"], stack=True, realistic=_W["realistic"])
        )  # fmt: skip
    return job, rows


def _engine_hash():
    """The engine's own code: saved games from another version of it don't mix with this one's."""
    h = hashlib.sha256()
    for f in ("engine.py", "attacks.py", "combos.py", "mechanics.py", "staples.py", "signatures.py", "forge.py",
              "standard.py", "standard_cards.py", "tricks.py", "cardpool.py", "strategy.py",
              "matchup_lab.py"):  # fmt: skip
        with open(os.path.join(_SIM, f), "rb") as fh:
            h.update(fh.read())
    return h.hexdigest()


def run_key(state):
    """The folder saved games go in: engine code, format, commander and turns. A chunk inside it is named by
    its variant's cards, its opponent's lists, the playstyle it was played with and its first seed, so any
    later run that plays the same pairing reuses it: more games, another matchup added, the list as is next
    to a new swap, or one matchup's playstyle changed while the rest stay."""
    h = hashlib.sha256(_engine_hash().encode())
    h.update(json.dumps([state["prof"], state["forge"]], sort_keys=True, default=str).encode())  # rules text can change
    h.update(json.dumps(
        [__version__, state["prof"]["name"], state["cmd"], state["turns"], state["hold_weight"], state["realistic"]]
    ).encode())  # fmt: skip
    return h.hexdigest()[:16]


def _chunk_path(folder, job, state):
    v, o, start, n = job
    tag = hashlib.sha256(json.dumps(
        [list(state["variants"][v]), o, state["policies"][o],
         [[lst["id"], lst["commander"], lst["cards"]] for lst in state["pools"][o]["lists"]]]
    ).encode()).hexdigest()[:20]  # fmt: skip
    return os.path.join(folder, f"{tag}_{start}_{n}.json.gz")


def _read_chunk(path):
    """A saved chunk's games, or None when there isn't one: never played, or cut off mid-write and played again."""
    try:
        with gzip.open(path, "rt", encoding="utf-8") as fh:
            return json.load(fh)
    except (OSError, ValueError, EOFError):
        return None


def _write_chunk(path, rows):
    """Saved whole or not at all: a chunk on disk is always a finished one, whichever process is reading."""
    tmp = path + ".part"
    with gzip.open(tmp, "wt", encoding="utf-8") as fh:
        json.dump(rows, fh)
    os.replace(tmp, path)


def prune(checkpoints=CHECKPOINTS, days=KEEP_DAYS):
    """Clear saved runs untouched for `days`."""
    cutoff = time.time() - days * 86400
    for d in glob.glob(os.path.join(checkpoints, "*")):
        try:
            if os.path.isdir(d) and os.path.getmtime(d) < cutoff:
                shutil.rmtree(d, ignore_errors=True)
        except OSError:
            pass


def run(state, games, workers=None, on_progress=None, stop=None, checkpoints=CHECKPOINTS, away=None):
    """Play every variant against every matchup in state, `games` each.

    on_progress(done_games, total_games, variant, opponent) is called as chunks finish; stop is a
    threading.Event. Returns dict(results={variant: {opponent: summary}}, complete=bool, games_played,
    resumed, folder). Finished chunks are saved as they come and kept for KEEP_DAYS. With away (an Away), the
    games are played by `workers` of the app's other processes instead of this one's."""
    prune(checkpoints)
    # seed-major, so a stopped run leaves every variant and matchup with about the same games played
    jobs = [
        (v, o, start, min(CHUNK, games - start))
        for start in range(0, games, CHUNK)
        for o in state["pools"]
        for v in state["order"]
    ]
    folder = os.path.join(checkpoints, run_key(state))
    os.makedirs(folder, exist_ok=True)
    rows = {}
    todo = []
    resumed = 0
    for job in jobs:
        got = _read_chunk(_chunk_path(folder, job, state))
        if got is None:
            todo.append(job)
        else:
            rows[job] = got
            resumed += job[3]
    total = sum(j[3] for j in jobs)
    done = resumed
    if on_progress:
        on_progress(done, total, None, None)

    def finished(job, rs, saved=False):
        nonlocal done
        rows[job] = rs
        if not saved:
            _write_chunk(_chunk_path(folder, job, state), rs)
        done += job[3]
        if on_progress:
            on_progress(done, total, job[0], job[1])

    if workers is None:
        workers = max(1, (os.cpu_count() or 2) - 1)
    if todo and away is not None:  # a phone's: other processes of the app play them, and save each chunk themselves
        for job, rs in away.play(state, folder, todo, workers, stop, done=done, total=total):
            finished(job, rs, saved=True)
    elif todo and workers <= 1:
        for job in todo:
            if stop is not None and stop.is_set():
                break
            with _ENGINE:  # let go between chunks, for a list checked or a game replayed meanwhile
                if _W.get("variants") is not state["variants"] or engine.LOADED[0] is not state["db"]:
                    _load(state)
                got = _job(job, halt=None if stop is None else stop.is_set)
            if got is None:  # Stop, partway through a chunk
                break
            finished(*got)
    elif todo:
        # Stop reaches every worker before its next game. Until 2026-12-31 they each played out the chunk they were on,
        # up to CHUNK games, after the run had said it was stopped, and what they played was thrown away.
        ctx = mp.get_context("spawn")  # as on Windows, everywhere: the server's threads make fork() unsafe on Linux
        halt = ctx.Event()
        ex = cf.ProcessPoolExecutor(max_workers=workers, mp_context=ctx, initializer=_load, initargs=(state, halt))
        pending = {ex.submit(_job, j) for j in todo}
        try:
            while pending and not (stop is not None and stop.is_set()):
                over, pending = cf.wait(pending, timeout=0.5, return_when=cf.FIRST_COMPLETED)
                for f in over:
                    got = f.result()
                    if got is not None:
                        finished(*got)
        finally:
            halt.set()  # done, stopped or broken: nobody starts another game
            ex.shutdown(wait=True, cancel_futures=True)
        for f in pending:  # a chunk that ended as Stop was pressed is kept like any other
            if f.done() and not f.cancelled() and f.exception() is None and f.result() is not None:
                finished(*f.result())
    complete = all(j in rows for j in jobs)
    results, outcomes = {}, {}
    for v in state["order"]:
        results[v], outcomes[v] = {}, {}
        for o in state["pools"]:
            mine = sorted((j for j in jobs if j[0] == v and j[1] == o and j in rows), key=lambda j: j[2])
            rs = [r for j in mine for r in rows[j]]
            if rs:
                results[v][o] = engine.summarise(rs, state["prof"]["commander"])
                # one letter a game, by seed (game i is seed i): W, L or O (still going at the last turn). Only
                # the seeds from 0 up without a gap, so variants line up game for game after a stop
                seq, nxt = [], 0
                for j in mine:
                    if j[2] != nxt:
                        break
                    seq += [RESULT_CODE.get(r.get("result"), "O") for r in rows[j]]
                    nxt = j[2] + j[3]
                outcomes[v][o] = "".join(seq)
    os.utime(folder)
    return dict(results=results, outcomes=outcomes, complete=complete, games_played=done - resumed,
                resumed=resumed, folder=folder)  # fmt: skip


# ------------------------------------------------------------------------------------------ games in other processes
# A phone can't start programs, so a run there can't use ProcessPoolExecutor, and the app's own process is frozen when
# somebody switches to another app. So the app has processes of its own for games (SimService.kt), which Android keeps
# going off screen, and which play the same chunks a PC's workers would. They share nothing but files in one folder:
#
#   ask.json        the chunks to play, and where they go
#   state.pickle    what a PC's worker gets from ProcessPoolExecutor (_load's state)
#   worker<n>.lock  held by worker n for as long as it's playing
#   claims/<i>      held by whoever is playing chunk i. A lock goes with its process, so a chunk Android took
#                   away mid-game is free again, and another worker plays it
#   stop            there when the page's Stop was pressed
#   worker<n>.err   what went wrong, when a worker's games broke
#
# The page's server follows the chunks as they land on disk, the way it follows its own when it plays them.

AWAY_POLL = 1.0  # seconds between looks at the folder
AWAY_SLOW = 120  # seconds the workers have to get going: each starts Python and reads the state
AWAY_WAIT = 2.0  # seconds a worker with nothing to claim waits before it looks again


def _held(path):
    """Is a worker holding this lock? Android's kind of lock (and Linux's), the only kind the app ever takes."""
    import fcntl  # not at the top: a PC on Windows imports this file, and never plays away

    try:
        with open(path, "a") as fh:
            fcntl.flock(fh, fcntl.LOCK_EX | fcntl.LOCK_NB)
        return False
    except OSError:
        return True


def _take(path):
    """The lock at path, held until the file it returns is closed, or None when somebody else has it."""
    import fcntl

    fh = open(path, "a")  # noqa: SIM115
    try:
        fcntl.flock(fh, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except OSError:
        fh.close()
        return None
    return fh


class Away:
    """A run's games, played by the app's other processes. base is their folder; launch(ask_path, workers) starts them.
    The run the page asked for is remembered here too, so a server Android closed can pick it up again."""

    def __init__(self, base, launch):
        self.base, self.launch = base, launch

    def path(self, *name):
        return os.path.join(self.base, *name)

    def alive(self):
        return [p for p in glob.glob(self.path("worker*.lock")) if _held(p)]

    # the page's request, for as long as its games are going
    def remember(self, req):
        os.makedirs(self.base, exist_ok=True)
        with open(self.path("run.json.part"), "w", encoding="utf-8") as fh:
            json.dump(req, fh)
        os.replace(self.path("run.json.part"), self.path("run.json"))

    def remembered(self):
        with contextlib.suppress(OSError, ValueError), open(self.path("run.json"), encoding="utf-8") as fh:
            return json.load(fh)
        return None

    def forget(self):
        with contextlib.suppress(OSError):
            os.remove(self.path("run.json"))

    def _ask(self, state, folder, todo, workers, done, total):
        """Everything the workers read, put in place while none of them is going."""
        os.makedirs(self.base, exist_ok=True)
        for old in [self.path("stop"), *glob.glob(self.path("worker*.err"))]:
            with contextlib.suppress(OSError):
                os.remove(old)
        shutil.rmtree(self.path("claims"), ignore_errors=True)
        os.makedirs(self.path("claims"))
        import pickle

        with open(self.path("state.pickle.part"), "wb") as fh:
            pickle.dump(state, fh, protocol=pickle.HIGHEST_PROTOCOL)
        os.replace(self.path("state.pickle.part"), self.path("state.pickle"))
        jobs = [list(j) for j in todo]
        ask = dict(folder=folder, jobs=jobs, state="state.pickle", workers=workers, done=done, total=total)
        with open(self.path("ask.json.part"), "w", encoding="utf-8") as fh:
            json.dump(ask, fh)
        os.replace(self.path("ask.json.part"), self.path("ask.json"))
        return self.path("ask.json")

    def play(self, state, folder, todo, workers, stop=None, done=0, total=0):
        """Yield (job, rows) as each chunk in todo lands on disk, until all have, Stop was pressed, or the workers are
        gone. Workers still going from a run before this one (a server Android closed and started again) are waited
        for: they may be playing these very chunks."""
        left = {tuple(j): _chunk_path(folder, j, state) for j in todo}
        launched = seen = None
        stopping = False
        while left:
            # The workers first, then the disk: one that's gone by this look saved its chunks before it went.
            alive = self.alive()
            for job, p in list(left.items()):
                rows = _read_chunk(p) if os.path.exists(p) else None
                if rows is not None:
                    del left[job]
                    seen = seen or launched
                    yield job, rows
            if not left:
                break
            if stop is not None and stop.is_set() and not stopping:
                stopping = True
                with open(self.path("stop"), "w"):
                    pass
            if alive:
                seen = seen or launched
            elif stopping:
                break
            elif launched is None:
                launched = time.time()
                before = total - sum(j[3] for j in left)
                self.launch(self._ask(state, folder, list(left), workers, before, total), workers)
            else:
                said = [_last_line(p) for p in sorted(glob.glob(self.path("worker*.err")))]
                if said:
                    raise LabError(f"the games broke: {said[0]}")
                if seen:
                    break  # Android stopped them first. What they played is saved, and Run again goes on from there
                if time.time() - launched > AWAY_SLOW:
                    raise LabError("the app's games never started. Close the app, open it again, and run again.")
            time.sleep(AWAY_POLL)


def _last_line(path):
    with contextlib.suppress(OSError), open(path, encoding="utf-8") as fh:
        lines = [x.strip() for x in fh if x.strip()]
        return lines[-1] if lines else "no reason given"
    return "no reason given"


def share(ask_path, n, say=None):
    """A worker's part of a run: claim a chunk nobody's playing, play it, save it, and again until every chunk is on
    disk or Stop is pressed. Several workers run this at once, each in a process of its own. say(text), when given, is
    told how far the whole run has got after each chunk this one plays: the notification. Returns dict(played=games
    this worker played, left=chunks of the run not on disk as it ends: 0 when the run is all played)."""
    base = os.path.dirname(ask_path)
    me = _take(os.path.join(base, f"worker{n}.lock"))
    if me is None:  # this worker is going already: Android started it twice
        return dict(played=0, left=None)
    try:
        import pickle

        with open(ask_path, encoding="utf-8") as fh:
            ask = json.load(fh)
        with open(os.path.join(base, ask["state"]), "rb") as fh:
            state = pickle.load(fh)
        _load(state)
        jobs = [tuple(j) for j in ask["jobs"]]
        paths = [_chunk_path(ask["folder"], j, state) for j in jobs]
        stop = os.path.join(base, "stop")

        def halt():
            return os.path.exists(stop)

        played = 0
        while not halt():
            left = [i for i, p in enumerate(paths) if not os.path.exists(p)]
            if not left:
                break
            took = False
            for i in left[n - 1 :] + left[: n - 1]:  # each worker starts at a different chunk
                claim = None if halt() else _take(os.path.join(base, "claims", str(i)))
                if claim is None:
                    continue
                try:
                    if os.path.exists(paths[i]):
                        continue
                    got = _job(jobs[i], halt=halt)
                    if got is None:
                        break
                    _write_chunk(paths[i], got[1])
                    played += jobs[i][3]
                    took = True
                finally:
                    claim.close()
                if say is not None:
                    on_disk = sum(j[3] for j, p in zip(jobs, paths, strict=True) if os.path.exists(p))
                    with contextlib.suppress(Exception):  # it's only the notification
                        say(f"{ask['done'] + on_disk:,} of {ask['total']:,} games")
            if not took and not halt():
                time.sleep(AWAY_WAIT)  # every chunk left is being played: one of those workers may yet be stopped
        return dict(played=played, left=sum(not os.path.exists(p) for p in paths))
    except Exception:
        import traceback

        with contextlib.suppress(OSError), open(os.path.join(base, f"worker{n}.err"), "w", encoding="utf-8") as fh:
            traceback.print_exc(file=fh)
        raise
    finally:
        me.close()


RESULT_CODE = {"win": "W", "loss": "L", "open": "O"}


def paired(base, other):
    """A swap's effect on the win rate from the same games (game i has the same seed in both): (delta in points,
    95% margin in points, games). Pairing cancels the shuffle luck both sides share, so the margin is the
    honest one for a comparison; it's tighter than comparing two independent win rates would give."""
    n = min(len(base), len(other))
    if n < 2:
        return None
    d = [(other[i] == "W") - (base[i] == "W") for i in range(n)]
    mean = sum(d) / n
    var = sum((x - mean) ** 2 for x in d) / (n - 1)
    return round(100 * mean, 2), round(100 * 1.96 * (var / n) ** 0.5, 2), n


def replay(state, variant, opp, seed):
    """Play game `seed` of (variant, opponent) again with a board state at every step: the same game the run
    played, list and shuffles included. Returns dict(result, on_play, list_id, events)."""
    lists = state["pools"][opp]["lists"]
    lst = lists[random.Random(seed * 7919 + 17).randrange(len(lists))]
    us = {"cards": state["variants"][variant], "commander": state["cmd"], "ident": state["ident"]}
    # "Opponent", not their commander's name: "Deadpool swaps Deadpool's text box" read as nonsense
    them = "Opponent"
    with using(state["db"], state["forge"], state.get("types")):
        m, events = engine.play(us, lst, state["prof"], seed, policy=state["policies"][opp],
                                hold_weight=state["hold_weight"], turns=state["turns"], stack=True, record=True,
                                labels={"them": them}, realistic=state["realistic"])  # fmt: skip
    return dict(result=m.get("result"), on_play=m.get("on_play"), list_id=lst.get("id"),
                opp_commander=lst.get("commander"), events=events, us_life=m.get("us_life"),
                op_life=m.get("op_life"), end_turn=m.get("end_turn"))  # fmt: skip


# ------------------------------------------------------------------------------------------- report

WIN, LOSS = "we win by the last turn %", "they win by the last turn %"


def field(results, shares, key):
    ws = [(shares[o], r[key]) for o, r in results.items() if r.get(key) is not None]
    if not any(w for w, _ in ws):  # only decks nobody has played lately: weigh them alike
        ws = [(1, v) for _, v in ws]
    tot = sum(w for w, _ in ws)
    return round(sum(w * v for w, v in ws) / tot, 2) if tot else None


def forecast_words(fit, fmt="this format"):
    """What sim-check found when it read matchup percentages as forecasts, as a sentence."""
    if not fit.get("matches"):
        return f" Nobody has checked these percentages against real {fmt} results yet: sim-check --save does."
    if fit.get("forecasts"):
        return ""
    return f" Against {fit['matches']:,} real matches, matchup percentages from here did no better than a coin flip."


def cover_words(fd, shares, ours=100):
    """How much of the opponents, and of our own list (a %), the engine really plays. "" when it's most of them."""
    tot = sum(shares.values())
    full = sum(fd.played_in_full(o) * (w if tot else 1) for o, w in shares.items()) / (tot or len(shares) or 1)
    out = ""
    if full < coverage.LOW_COVERAGE:
        out = (
            f" Only {full:.0f}% of these opponents' cards play in full (the rest are bodies, or do part of what they "
            "say), so they're rough sketches of the real decks."
        )
    if ours < coverage.LOW_COVERAGE:
        out += f" {ours}% of your own list does: a swap between cards the engine only half reads says nothing."
    return out


def fit_words(f):
    """How an opponent's sim win rate compares with real results, in words."""
    if not f:
        return "no real results to check"
    how = {"strong": "too strong here", "weak": "too weak here", "": "about right"}[f["off"]]
    return (
        f"{how}: wins {100 * f['sim']:.0f}% of matches in the sim, {100 * f['real']:.0f}% of {f['matches']} real ones"
    )


def report(fd, state, deck_name, games, out):
    """(the report in Markdown, its numbers for a program)"""
    ours = list(state["variants"]["as is"]) + ([state["cmd"]] if state["cmd"] else [])
    with using(state["db"], state["forge"], state.get("types")):
        cov_ours = coverage.summarise(ours, fd.atomic, state["ident"])
        cov_pools = {o: coverage.pool_summary(p, fd.atomic) for o, p in state["pools"].items()}
    shares = state["shares"]
    ours = fd.cover(state["variants"]["as is"], state["cmd"])[0]
    res = out["results"]
    stamp = datetime.date.today().isoformat()
    name = _slug(deck_name)
    base = res.get("as is", {})
    fits = {o: fd.fit(o) for o in state["pools"]}
    lines = [
        f"# matchup-lab: {name}, {fd.prof['name']}, {stamp}",
        "",
        f"{games} games per matchup per variant, {state['turns']} turns each, "
        + (
            f"playstyle {strategy.label(next(iter(set(state['policies'].values()))))}"
            if len(set(state["policies"].values())) == 1
            else "a playstyle per matchup (in the table)"
        )  # fmt: skip
        + f"{'' if out['complete'] else ' (STOPPED before the end: the numbers cover the games played)'}. "
        f"Opponents' lists since {state['since'] or 'the start'}, "
        f"{'piloted as in coverage' if state['realistic'] else 'tapping out every turn'}. Game 1 only. "
        "Compare variants; don't read win rates as predictions."
        + cover_words(fd, shares, ours) + forecast_words(fd.fit_file(), fd.prof["name"]),
        "",
        *coverage.report_lines(cov_ours, cov_pools),
    ]
    for v in state["order"]:
        r = res.get(v, {})
        if not r:
            continue
        lines += [
            f"## {v}",
            "",
            f"**Field, weighted by meta share:** we win {field(r, shares, WIN)}%, they win {field(r, shares, LOSS)}%",
            "",
        ]
        kept = {o: x for o, x in r.items() if not (fits[o] or {}).get("off")}
        if len(kept) < len(r) and kept:
            lines += [
                f"**Leaving out {len(r) - len(kept)} decks the sim plays too strong or too weak:** we win "
                f"{field(kept, shares, WIN)}%, they win {field(kept, shares, LOSS)}%",
                "",
            ]
        delta = v != "as is" and base
        head = "| Opponent | Playstyle | Share | Games | We win | They win | Still going | Against real results |"
        rule = "|---|---|---:|---:|---:|---:|---:|---|"
        if delta:
            head += " Win vs as is | Loss vs as is |"
            rule += "---:|---:|"
        lines += [head, rule]
        for o, s in r.items():
            row = (
                f"| {o} | {strategy.label(state['policies'][o])} | {shares[o]}% | {s['games']} | {s[WIN]}% | "
                f"{s[LOSS]}% | {round(100 - s[WIN] - s[LOSS], 1)}% | {fit_words(fits[o])} |"
            )
            if delta and o in base and base[o]["games"] == s["games"]:
                row += f" {s[WIN] - base[o][WIN]:+.1f} | {s[LOSS] - base[o][LOSS]:+.1f} |"
            elif delta:
                row += " | |"  # unequal games after a stop: not comparable
            lines.append(row)
        lines.append("")
    payload = {
        "format": fd.prof["name"],
        "deck": deck_name,
        "commander": state["cmd"],
        "games": games,
        "complete": out["complete"],
        "turns": state["turns"],
        "policies": state["policies"],
        "realistic": state["realistic"],
        "since": state["since"],
        "variants": state["order"],
        "shares": shares,
        "coverage": {"ours": cov_ours, "opponents": cov_pools},
        "results": res,
        "fit": fits,
        "field": {v: {k: field(r, shares, k) for k in next(iter(r.values()))} for v, r in res.items() if r},
    }
    return "\n".join(lines), payload


def write_report(fd, state, deck_name, games, out, out_dir=None):
    """The report and its JSON, in the format's insights folder. Returns (markdown path, json path)."""
    text, payload = report(fd, state, deck_name, games, out)
    out_dir = out_dir or resolve_output_dir(fd.prof["name"])
    os.makedirs(out_dir, exist_ok=True)
    name, stamp = _slug(deck_name), datetime.date.today().isoformat()
    mpath = os.path.join(out_dir, f"[C] matchup-lab {name} {stamp}.md")
    jpath = os.path.join(out_dir, f"matchup_lab_{name}_{stamp}.json")
    with open(jpath, "w", encoding="utf-8") as fh:
        json.dump(payload, fh, indent=1, ensure_ascii=False)
    with open(mpath, "w", encoding="utf-8") as fh:
        fh.write(text)
    return mpath, jpath


# ------------------------------------------------------------------------------------------- command line


def _args(argv=None):
    p = argparse.ArgumentParser(
        prog="mtg matchup-lab", description=__doc__, formatter_class=argparse.RawTextHelpFormatter
    )
    p.add_argument("--no-gui", action="store_true", help="run from the command line instead of the page")
    p.add_argument("--port", type=int, help="the page's local port (default: the first free one from 8765)")
    p.add_argument("--no-browser", action="store_true", help="serve the page without opening a browser tab")
    p.add_argument("--format", help="format, e.g. 'Duel Commander' (--no-gui)")
    p.add_argument("--deck", help="text export of your list (--no-gui)")
    p.add_argument("--commander", help="commander name, if the export doesn't mark it")
    p.add_argument(
        "--vs",
        action="append",
        default=[],
        help="a matchup by name, optionally with its playstyle: 'Brigid=control-cautious' (repeat); "
        "default: the full meta",
    )
    p.add_argument("--top", type=int, default=10, help="full meta: the top N pools (default 10)")
    p.add_argument("--games", type=int, default=1000, help="games per matchup per variant (default 1000)")
    p.add_argument(
        "--policy",
        default=strategy.DEFAULT,
        help=f"playstyle where --vs gives none: {', '.join(POLICIES)} (default {strategy.DEFAULT})",
    )
    p.add_argument("--turns", type=int, default=15, help="turns each (default 15; 10 before 4.0)")
    p.add_argument("--simple-opponents", action="store_true", help="opponents tap out every turn, as before 4.0")
    p.add_argument("--swap", action="append", default=[], help="a variant 'OUT -> IN' (repeat)")
    p.add_argument("--workers", type=int, help="processes (default: every core but one)")
    p.add_argument("--max-seconds", type=int, help="stop after this long, keeping what's played; run again to go on")
    p.add_argument("--pool", help="JSON opponent pool instead of the scrapes")
    p.add_argument("--since", help="only opponents' lists from this date (default: the era start)")
    p.add_argument("--out", help="folder for the report (default: the format's insights folder)")
    return p.parse_args(argv)


def main(argv=None):
    a = _args(argv)
    if not a.no_gui:
        from mtg_data.sim import lab_server

        return lab_server.serve(port=a.port, open_browser=not a.no_browser)
    if not a.format or not a.deck:
        print("matchup-lab: --no-gui needs --format and --deck", file=sys.stderr)
        return 1
    try:
        fd = FormatData(a.format, top=max(a.top, 30), since=a.since, pool_file=a.pool)
        with open(a.deck, encoding="utf-8") as fh:
            text = fh.read()
        deck = fd.deck(text, a.commander)
        variants = fd.variants(deck, a.swap)
        named = [v.split("=", 1) for v in a.vs]
        opps, styles = [], {}
        for nv in named:
            for o in fd.match([nv[0].strip()]):
                if o not in opps:
                    opps.append(o)
                if len(nv) > 1:
                    styles[o] = nv[1].strip()
        opps = opps or list(fd.pools)[: a.top]
        state = fd.state(deck, variants, opps, a.policy, a.turns, policies=styles, realistic=not a.simple_opponents)
    except (LabError, OSError) as e:
        print(f"matchup-lab: {e}", file=sys.stderr)
        for pr in getattr(e, "problems", ()):
            print(f"  - {pr}", file=sys.stderr)
        return 2 if getattr(e, "problems", None) else 1
    total = len(variants) * len(opps) * a.games
    print(f"matchup-lab: {len(variants)} variant(s) x {len(opps)} matchup(s) x {a.games} games = {total}")
    t0 = time.time()
    last = [0.0]

    def progress(done, tot, v, o):
        if time.time() - last[0] > 5 or done == tot:
            last[0] = time.time()
            print(f"  {done}/{tot} games, {round(time.time() - t0)}s", flush=True)

    stop = threading.Event()
    if a.max_seconds:
        threading.Timer(a.max_seconds, stop.set).start()
    out = run(state, a.games, workers=a.workers, on_progress=progress, stop=stop)
    stop.set()
    if not out["complete"]:
        print(f"matchup-lab: stopped after {out['games_played']} games; run the same command again to go on")
    name = os.path.splitext(os.path.basename(a.deck))[0]
    mpath, jpath = write_report(fd, state, name, a.games, out, a.out)
    print(f"matchup-lab: wrote {mpath}\n             and {jpath}")
    if out["results"].get("as is"):
        from mtg_data.sim import runs  # here: it reads this module

        asked = dict(deck=text, deck_name=name, swaps=a.swap, opponents=opps, styles=styles, policy=a.policy,
                     games=a.games, turns=a.turns, realistic=not a.simple_opponents)  # fmt: skip
        runs.keep(fd, state, out, asked, round(time.time() - t0, 1), by="terminal")
        print("             It's under Past runs in Matchup Lab, with its replays.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
