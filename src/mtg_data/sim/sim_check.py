"""
sim-check: how well does the simulator agree with real tournament results?

    python mtg.py sim-check                                   Duel Commander, 100 games a pairing
    python mtg.py sim-check --games 300 --min-matches 8       fewer pairings, tighter numbers
    python mtg.py sim-check --simple-opponents                both decks tap out every turn
    python mtg.py sim-check --format Standard                 any format with results in its data folder
    python mtg.py sim-check --games 200 --save                keep the fit for matchup-lab to show

Plays the format's scraped decks against each other, both piloted as in coverage, and compares with real match
results: config/real_results_<format>.json where there is one, else the era's results in the format's data folder,
the ones the Format page counts. Three questions, easiest first:

    decks      does a deck that wins in real life win here? One row a deck, over the pairings both have.
    pairings   does it call the right favourite, and by how much, pairing by pairing?
    ceiling    the correlation a perfect simulator would get against results this thin. Most pairings have
               5 to 30 real matches, so even perfect numbers wouldn't line up.

A game win rate is turned into a match win rate (best of three) before comparing. Games still going at the
turn limit count as half a win each.

Exit codes: 0 ran, 1 could not run.
"""

import argparse
import concurrent.futures as cf
import datetime as dt
import json
import math
import os
import random
import sys
import time

from mtg_data import __version__
from mtg_data.core.paths import CONFIG_DIR, resolve_data_dir
from mtg_data.sim import engine, strategy
from mtg_data.sim import matchup_lab as lab

CHUNK = 20
LISTS_BACK = 8  # weeks of lists before the first real result: what the players in it could have been on
FORECAST = 3.0  # log-likelihood over a coin flip before a matchup percentage counts as a forecast


def results_path(fmt):
    return os.path.join(CONFIG_DIR, f"real_results_{fmt.lower().replace(' ', '-')}.json")


def real_results(fmt, data_dir, since=None):
    """dict(matches=[(a, b, a's wins, b's wins)], from, to, best_of, shipped), or None when there are none."""
    try:
        with open(results_path(fmt), encoding="utf-8") as fh:
            return dict(json.load(fh), shipped=True)
    except FileNotFoundError:
        pass
    from mtg_data.analyze import format_view

    pool = format_view.read(fmt, data_dir, since=since)
    won, days = {}, set()
    for _event, day, _p1, a, _p2, b, how in pool.matches + pool.bracket:
        if how in ("p1", "p2") and a != b:
            key = (a, b) if a < b else (b, a)
            won.setdefault(key, [0, 0])[(a > b) ^ (how == "p2")] += 1
            days.add(day)
    if not won:
        return None
    rows = [(a, b, w, lost) for (a, b), (w, lost) in won.items()]
    return {"matches": rows, "from": min(days), "to": max(days), "best_of": 3, "shipped": False}


def match_rate(g, best_of=3):
    """The chance of winning the match from the chance of winning a game."""
    return g * g * (3 - 2 * g) if best_of == 3 else g


def _init(state, keep):
    lab._load(state)
    if keep is not None:
        full = strategy.pilot

        def some(commander, cards):  # an ablation: only the named habits, the rest as the old opponents
            st, off = full(commander, cards), strategy.Style("aggro", "tapout", 0, False, None)
            return strategy.Style(*(getattr(st if f in keep else off, f) for f in strategy.Style._fields))

        strategy.pilot = some


def _job(job):
    a, b, start, n, realistic, turns = job
    pools, w, l, o = lab._W["pools"], 0, 0, 0
    for seed in range(start, start + n):
        r = random.Random(f"{a}|{b}|{seed}")
        x, y = r.choice(pools[a]["lists"]), r.choice(pools[b]["lists"])
        res = engine.play(x, y, lab._W["prof"], seed, turns=turns, realistic="both" if realistic else False)["result"]
        w, l, o = w + (res == "win"), l + (res == "loss"), o + (res == "open")
    return a, b, w, l, o


def play_pairs(fd, pairs, games=100, turns=15, realistic=True, workers=None, keep=None, progress=None):
    """{(a, b): [a's wins, b's wins, unfinished]} for the pairs, both decks piloted alike."""
    any_deck = next(iter(fd.pools))
    lst = fd.pools[any_deck]["lists"][0]
    deck = dict(ours=lst["cards"], cmd=lst["commander"], ident=lst["ident"])
    state = fd.state(deck, [("as is", [])], sorted({x for p in pairs for x in p}))
    jobs = [(a, b, s, min(CHUNK, games - s), realistic, turns) for s in range(0, games, CHUNK) for a, b in pairs]
    out = {p: [0, 0, 0] for p in pairs}
    workers = workers or max(1, (os.cpu_count() or 2) - 1)
    with cf.ProcessPoolExecutor(workers, initializer=_init, initargs=(state, keep)) as pool:
        done = pool.map(_job, jobs, chunksize=4)  # a worker that fails to start raises here instead of looping
        for i, (a, b, w, l, o) in enumerate(done):
            for k, v in enumerate((w, l, o)):
                out[a, b][k] += v
            if progress:
                progress(i + 1, len(jobs))
    return out


def _wcorr(xs, ys, ws):
    n = sum(ws)
    mx, my = (sum(v * w for v, w in zip(vs, ws)) / n for vs in (xs, ys))
    cov = sum(w * (x - mx) * (y - my) for x, y, w in zip(xs, ys, ws))
    vx, vy = (sum(w * (v - m) ** 2 for v, w in zip(vs, ws)) for vs, m in ((xs, mx), (ys, my)))
    return cov / math.sqrt(vx * vy) if vx and vy else 0.0


def compare(real, sim, best_of=3):
    """real: [(a, b, wins, losses)]; sim: play_pairs' counts. The fit, as a dict."""
    rows, decks = [], {}
    for a, b, w, l in real:
        sw, sl, so = sim[a, b]
        g = (sw + so / 2 + 1) / (sw + sl + so + 2)  # a small pull to 50%, so 0 of 100 isn't "never"
        q = match_rate(g, best_of)
        rows.append(dict(a=a, b=b, n=w + l, real=w / (w + l), sim=q, game=g, open=so / max(1, sw + sl + so), w=w, l=l))
        for d, s_, r_ in ((a, q, w), (b, 1 - q, l)):
            z = decks.setdefault(d, [0.0, 0, 0])
            z[0] += s_ * (w + l)
            z[1] += r_
            z[2] += w + l
    ws = [r["n"] for r in rows]
    total = sum(ws)
    ll = sum(r["w"] * math.log(r["sim"]) + r["l"] * math.log(1 - r["sim"]) for r in rows) + total * math.log(2)
    # what the real numbers would do to a perfect simulator: observed variance = true variance + sampling noise
    mean = sum(r["real"] * r["n"] for r in rows) / total
    obs = sum(r["n"] * (r["real"] - mean) ** 2 for r in rows) / total
    noise = len(rows) * mean * (1 - mean) / total
    ceiling = math.sqrt(max(0.0, obs - noise) / obs) if obs else 0.0
    decided = [r for r in rows if r["real"] != 0.5]
    # pulled toward 50% by the factor that suits it best, does the sim say anything a coin flip doesn't?
    odds = lambda k: [match_rate(1 / (1 + (1 / r["game"] - 1) ** k), best_of) for r in rows]
    shrunk = max((sum(r["w"] * math.log(q) + r["l"] * math.log(1 - q) for r, q in zip(rows, odds(k))) + total * math.log(2), k)
                 for k in (0.0, 0.1, 0.2, 0.3, 0.4, 0.5, 0.7, 1.0))  # fmt: skip
    dk = [dict(deck=d, sim=z[0] / z[2], real=z[1] / z[2], n=z[2]) for d, z in decks.items()]
    big = [d for d in dk if d["n"] >= 40]
    return dict(
        rows=rows,
        decks=sorted(dk, key=lambda d: -d["n"]),
        matches=total,
        pairings=len(rows),
        corr=_wcorr([r["sim"] for r in rows], [r["real"] for r in rows], ws),
        ceiling=ceiling,
        miss=sum(r["n"] * abs(r["sim"] - r["real"]) for r in rows) / total,
        loglik=ll,
        best_loglik=shrunk[0],
        best_pull=shrunk[1],
        favourite=sum(r["n"] for r in decided if (r["sim"] - 0.5) * (r["real"] - 0.5) > 0)
        / max(1, sum(r["n"] for r in decided)),
        deck_corr=_wcorr([d["sim"] for d in big], [d["real"] for d in big], [d["n"] for d in big])
        if len(big) > 2
        else 0.0,
        deck_miss=sum(d["n"] * abs(d["sim"] - d["real"]) for d in big) / max(1, sum(d["n"] for d in big)),
    )


def fit_path(fmt, folder=None):
    return os.path.join(folder or CONFIG_DIR, f"sim_fit_{fmt.lower().replace(' ', '-')}.json")


def save_fit(fmt, fit, data, games, data_dir=None):
    """Each deck's match win rate in the sim and in real results over the same pairings: what matchup-lab shows
    next to an opponent. A fit against results that ship with the repo ships too; one against your own scrapes stays
    with them."""
    out = dict(
        _note="Written by sim-check --save. sim and real: the deck's share of matches won over the same pairings.",
        version=__version__,
        games=games,
        results_from=data.get("from"),
        results_to=data.get("to"),
        matches=fit["matches"],
        deck_miss=round(fit["deck_miss"], 4),
        favourite=round(fit["favourite"], 4),
        loglik=round(fit["loglik"], 1),
        best_loglik=round(fit["best_loglik"], 1),
        forecasts=fit["best_loglik"] >= FORECAST,
        decks={d["deck"]: dict(sim=round(d["sim"], 3), real=round(d["real"], 3), matches=d["n"]) for d in fit["decks"]},
    )
    path = fit_path(fmt) if data.get("shipped", True) else fit_path(fmt, data_dir)
    with open(path + ".part", "w", encoding="utf-8", newline="\n") as fh:
        json.dump(out, fh, indent=1, ensure_ascii=False)
    os.replace(path + ".part", path)
    return path


def report(fit, verbose=False):
    out = [
        f"{fit['pairings']} pairings, {fit['matches']} real matches",
        f"  decks      average miss {100 * fit['deck_miss']:.1f} points, correlation {fit['deck_corr']:+.2f}",
        f"  pairings   correlation {fit['corr']:+.2f} (a perfect simulator would get about {fit['ceiling']:.2f}), "
        f"right favourite {100 * fit['favourite']:.0f}%, average miss {100 * fit['miss']:.1f} points, "
        f"fit against a coin flip {fit['loglik']:+.1f}",
        "  as a forecast: "
        + (
            f"pulled {100 * (1 - fit['best_pull']):.0f}% of the way to even, it beats a coin flip by {fit['best_loglik']:.1f}"
            if fit["best_loglik"] >= FORECAST
            else "however far it's pulled toward 50%, no better than a coin flip"
        ),
        "",
        f"  {'deck':<34}{'sim':>6}{'real':>6}{'matches':>9}",
    ]
    out += [f"  {d['deck'][:33]:<34}{100 * d['sim']:>5.0f}%{100 * d['real']:>5.0f}%{d['n']:>9}" for d in fit["decks"]
            if verbose or d["n"] >= 40]  # fmt: skip
    if verbose:
        out += ["", f"  {'pairing':<52}{'sim':>6}{'real':>6}{'matches':>9}{'unfinished':>12}"]
        for r in sorted(fit["rows"], key=lambda r: -r["n"] * abs(r["sim"] - r["real"]))[:40]:
            out.append(f"  {r['a'][:24] + ' v ' + r['b'][:24]:<52}{100 * r['sim']:>5.0f}%{100 * r['real']:>5.0f}%{r['n']:>9}"
                       f"{100 * r['open']:>11.0f}%")  # fmt: skip
    return "\n".join(out)


def _args(argv=None):
    p = argparse.ArgumentParser(prog="mtg sim-check", description=__doc__,
                                formatter_class=argparse.RawDescriptionHelpFormatter)  # fmt: skip
    p.add_argument("--format", default="Duel Commander")
    p.add_argument("--games", type=int, default=100, help="games per pairing (default 100)")
    p.add_argument("--turns", type=int, default=15, help="turns each (default 15)")
    p.add_argument("--since", help="with results from the data folder: era (default), last or YYYY-MM-DD")
    p.add_argument("--min-matches", type=int, default=5, help="smallest real pairing to compare (default 5)")
    p.add_argument("--simple-opponents", action="store_true", help="both decks tap out and attack every turn")
    p.add_argument("--workers", type=int)
    p.add_argument("--verbose", action="store_true", help="every deck, and the 40 pairings furthest off")
    p.add_argument(
        "--save",
        action="store_true",
        help="keep the per-deck fit where matchup-lab reads how far to trust each opponent",
    )
    p.add_argument("--keep", help=argparse.SUPPRESS)  # an ablation: the habits kept, comma-separated
    return p.parse_args(argv)


def main(argv=None):
    a = _args(argv)
    data_dir = resolve_data_dir(a.format)
    data = real_results(a.format, data_dir, a.since)
    if data is None:
        print(f"sim-check: no real results for {a.format}: nothing in config/, and no matches in {data_dir}. "
              "Scrape the format first.", file=sys.stderr)  # fmt: skip
        return 1
    try:
        # Lists from the weeks the results were played in, not today's era: the check has to mean the same thing
        # after a ban or a set as it did before one.
        back = LISTS_BACK if data["shipped"] else 0
        since = (dt.date.fromisoformat(data["from"]) - dt.timedelta(weeks=back)).isoformat()
        fd = lab.FormatData(a.format, top=100, min_lists=2, since=since, log=lambda m: None)
    except lab.LabError as e:
        print(f"sim-check: {e}", file=sys.stderr)
        return 1
    real = [r for r in data["matches"] if r[2] + r[3] >= a.min_matches and r[0] in fd.pools and r[1] in fd.pools]
    if not real:
        print("sim-check: none of those decks have 2+ scraped lists", file=sys.stderr)
        return 1
    t0 = time.time()
    keep = None if a.keep is None else tuple(x for x in a.keep.split(",") if x)
    sim = play_pairs(fd, [(r[0], r[1]) for r in real], a.games, a.turns, not a.simple_opponents, a.workers, keep)
    fit = compare(real, sim, data.get("best_of", 3))
    print(report(fit, a.verbose))
    if a.save:
        path = save_fit(a.format, fit, data, a.games, data_dir)
        print(f"  saved to {path}")
    print(f"\n  {a.games} games a pairing, {a.turns} turns each, {time.time() - t0:.0f}s. "
          f"Real results {data.get('from')} to {data.get('to')}.")  # fmt: skip
    return 0


if __name__ == "__main__":
    sys.exit(main())
