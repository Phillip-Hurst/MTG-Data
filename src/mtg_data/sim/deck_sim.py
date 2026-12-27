"""
deck-sim: play your list against its format's top decks, or goldfish it.

    python mtg.py deck-sim --format "Duel Commander" --deck my_deck.txt
    python mtg.py deck-sim --format Standard --deck list.txt --goldfish
    python mtg.py deck-sim --format Modern --deck list.txt --swap "Spell Pierce -> Spell Snare" --policy both

The deck is a Moxfield, MTGO or Arena text export. Opponents come from the
format's scraped lists since the era start (python mtg.py era): mtgo_*latest.json
and mtgtop8_*_events.json in the data folder, grouped by commander or by
archetype. Each variant plays the same seeds, so the difference between two
variants is the cards, not the shuffles.

Game 1 only. Sideboarded games and multiplayer formats are not modelled, and
opposing combo kills and escape loops are not either, so win rates against
combo decks run high. Compare variants with this; don't predict results with it.

Exit codes: 0 ran, 1 could not run, 2 ran and found a problem (illegal deck,
no opponents to play).
"""

import argparse
import datetime
import json
import os
import random
import re
import sys

from mtg_data.core.paths import resolve_data_dir, resolve_output_dir
from mtg_data.sim import cardpool, coverage, engine, formats, opponents, strategy
from mtg_data.sim import forge as forgemod


def _args(argv=None):
    p = argparse.ArgumentParser(prog="mtg deck-sim", description=__doc__.split("\n\n")[0])
    p.add_argument("--format", required=True, help="Standard, Modern, Duel Commander, ...")
    p.add_argument("--deck", required=True, help="text export of your list")
    p.add_argument("--commander", help="commander name, if the export doesn't mark it")
    p.add_argument("--goldfish", action="store_true", help="no opponent: mana, curve and threat timing only")
    p.add_argument("--opponents", type=int, default=10, help="how many of the top decks to play (default 10)")
    p.add_argument("--min-lists", type=int, default=3, help="smallest pool worth playing (default 3)")
    p.add_argument("--games", type=int, default=1000, help="games per matchup per variant (default 1000)")
    p.add_argument("--turns", type=int, default=15, help="turns each (default 15; 10 before 4.0)")
    p.add_argument(
        "--policy",
        default=strategy.DEFAULT,
        help="position-pacing. Position: aggro, midrange (reads the role each turn), control. Pacing: tapout, "
        "cautious (an answer up behind a threat), adaptive (weighs holding an answer each turn). "
        "E.g. midrange-cautious. both = aggro tapout and cautious; all = aggro at the three pacings; "
        "grid = all nine",
    )
    p.add_argument(
        "--hold-weight",
        default="1",
        help="adaptive pacing only: how much a held answer counts against casting now. A comma list sweeps it",
    )
    p.add_argument(
        "--one-layer",
        action="store_true",
        help="the 2.6.0 response window: one counter per spell, no counter wars, no protection spells",
    )
    p.add_argument(
        "--simple-opponents",
        action="store_true",
        help="opponents tap out and attack every turn, as before 4.0, instead of playing as in coverage",
    )
    p.add_argument(
        "--opponents-plan",
        action="store_true",
        help="opponents use the planner too, so they hold up counters the way their pilots do",
    )
    p.add_argument(
        "--respect-deadpool",
        action="store_true",
        help="against a Deadpool commander, hold creatures of 3+ mana until it's cast (unless a counter stays up)",
    )
    p.add_argument(
        "--swap",
        action="append",
        default=[],
        metavar="'OUT -> IN'",
        help="a variant to compare against the list as it is; '2 A -> 2 B' swaps two copies, 'A -> B; C -> D' "
        "makes one variant of two swaps; repeatable",
    )
    p.add_argument("--since", help="only opponents' lists from this date (default: the era start)")
    p.add_argument("--pool", help="JSON opponent pool instead of the scrapes: {name: [{id, cards, commander}]}")
    p.add_argument("--trace", type=int, default=0, help="write this many turn-by-turn games per matchup")
    p.add_argument("--seed", type=int, default=0, help="first seed (default 0)")
    p.add_argument(
        "--refresh-cards", action="store_true", help="download MTGJSON data and Forge's card scripts even if cached"
    )
    p.add_argument(
        "--no-forge",
        action="store_true",
        help="read cards with the oracle-text tagger only, not Forge's scripts (to compare the two)",
    )
    p.add_argument("--out", help="folder for the report (default: the format's insights folder)")
    p.add_argument(
        "--coverage",
        action="store_true",
        help="only report which cards the engine plays in full, for our list and each opponent pool; no games",
    )
    return p.parse_args(argv)


def _slug(s):
    return re.sub(r"[^a-z0-9]+", "-", s.lower()).strip("-")


def _weighted(results, shares, key):
    ws = [(shares[o], r[key]) for o, r in results.items() if r.get(key) is not None]
    if not any(w for w, _ in ws):  # only decks nobody has played lately: weigh them alike
        ws = [(1, v) for _, v in ws]
    tot = sum(w for w, _ in ws)
    return round(sum(w * v for w, v in ws) / tot, 2) if tot else None


def _write_coverage(a, prof, cov_ours, cov_pools, shares):
    """--coverage: the coverage section on its own, as a report and JSON, without playing any games."""
    out_dir = a.out or resolve_output_dir(prof["name"])
    os.makedirs(out_dir, exist_ok=True)
    stamp = datetime.date.today().isoformat()
    name = _slug(os.path.splitext(os.path.basename(a.deck))[0])
    lines = [f"# deck-sim coverage: {name}, {prof['name']}, {stamp}", "", *coverage.report_lines(cov_ours, cov_pools)]
    mpath = os.path.join(out_dir, f"[C] deck-sim coverage {name} {stamp}.md")
    jpath = os.path.join(out_dir, f"deck_sim_coverage_{name}_{stamp}.json")
    with open(mpath, "w", encoding="utf-8") as fh:
        fh.write("\n".join(lines))
    with open(jpath, "w", encoding="utf-8") as fh:
        json.dump({"ours": cov_ours, "opponents": cov_pools, "shares": shares}, fh, indent=1, ensure_ascii=False)
    print("\n".join(lines))
    print(f"\ndeck-sim: wrote {mpath}\n          and {jpath}")
    return 0


def main(argv=None):
    a = _args(argv)
    prof = formats.profile(a.format)
    if prof is None:
        print(f"deck-sim: unknown format {a.format!r}. Known: {', '.join(formats.known())}", file=sys.stderr)
        return 1
    if prof["players"] > 2 and not a.goldfish:
        print(
            f"deck-sim: {prof['name']} is a {prof['players']}-player format and the engine plays two. "
            "Run --goldfish for mana and curve numbers.",
            file=sys.stderr,
        )
        return 1
    data_dir = resolve_data_dir(prof["name"])
    try:
        with open(a.deck, encoding="utf-8") as fh:
            text = fh.read()
        atomic = cardpool.load_atomic(data_dir, refresh=a.refresh_cards)
    except (OSError, RuntimeError) as e:
        print(f"deck-sim: {e}", file=sys.stderr)
        return 1
    index = cardpool.Index(atomic)

    parsed = cardpool.parse_decklist(text)
    if prof["commander"]:
        parsed = cardpool.split_trailing_commander(parsed, index)
        if a.commander:
            parsed["commander"] = [a.commander]
            parsed["main"].pop(a.commander, None)
    else:
        parsed = cardpool.split_trailing_sideboard(parsed)
    main_cards = parsed["main"]
    commanders = parsed["commander"] if prof["commander"] else []
    problems = cardpool.check_deck(main_cards, commanders, prof, index)
    if len(commanders) > 1:
        problems.append("two commanders: partners are not modelled yet")
    if problems:
        print("deck-sim: the deck isn't legal as entered, so nothing was simulated:", file=sys.stderr)
        for pr in problems:
            print(f"  - {pr}", file=sys.stderr)
        return 2
    if parsed["side"]:
        print(f"deck-sim: {sum(parsed['side'].values())} sideboard cards ignored (game 1 only).")

    scripts = {} if a.no_forge else forgemod.load_scripts(data_dir, refresh=a.refresh_cards)
    engine.set_forge(scripts)
    if not scripts and not a.no_forge:
        print("deck-sim: no Forge card scripts: cards are read by the oracle-text tagger, and coverage will be low")
    ours = [index.resolve(n) for n, k in main_cards.items() for _ in range(k)]
    cmd = index.resolve(commanders[0]) if commanders else None
    ident = cardpool.colour_identity(main_cards, commanders, index)

    variants = [("as is", ours)]
    for sw in a.swap:
        try:
            variants.append(cardpool.swap_cards(ours, sw, prof, index, ident))
        except ValueError as e:
            print(f"deck-sim: {e}", file=sys.stderr)
            return 1

    pools, report = {}, {}
    if not a.goldfish:
        since, era, note = a.since, None, ""
        if not since and not a.pool:
            try:
                from mtg_data.core.era import resolve_era

                era = resolve_era(prof["name"])["start_str"]
            except Exception as e:  # the era is advice here, not a gate
                print(f"deck-sim: no era for {prof['name']} ({e}); using every list on disk")
        if era:
            pools, report, since, note = opponents.load_current(
                prof, data_dir, index, era, top=a.opponents, min_lists=a.min_lists
            )
        else:
            pools, report = opponents.load_pools(
                prof, data_dir, index, since=since, top=a.opponents, min_lists=a.min_lists, pool_file=a.pool
            )
        if note:
            print(f"deck-sim: {note}")
        print(
            f"deck-sim: {report['lists_read']} lists read since {since or 'the start'}, "
            f"{report['lists_in_pools']} in the top {len(pools)} pools; skipped {report['skipped'] or 'none'}"
        )
        if not pools:
            print(
                f"deck-sim: no opponent pools with {a.min_lists}+ lists in {data_dir}. "
                "Run the format's scrape first, pass --pool, or use --goldfish.",
                file=sys.stderr,
            )
            return 2

    keys = set(ours) | ({cmd} if cmd else set())
    for v in variants:
        keys |= set(v[1])
    for p in pools.values():
        for lst in p["lists"]:
            keys |= set(lst["cards"]) | ({lst["commander"]} if lst["commander"] else set())
    engine.set_db(index.subset(keys))

    cov_ours = coverage.summarise(ours + ([cmd] if cmd else []), atomic, ident)
    cov_pools = {k: coverage.pool_summary(p, atomic) for k, p in pools.items()}
    ignored = [n.split(" // ")[0] for n, e in cov_ours["not_in_full"].items() if e["status"] == "ignored"]
    print(
        f"deck-sim: {cov_ours['played_in_full_pct']}% of our nonland cards are played in full"
        + (f"; ignored: {', '.join(ignored)}" if ignored else "")
    )
    for k, cv in cov_pools.items():
        if cv["played_in_full_pct"] < coverage.LOW_COVERAGE:
            print(f"deck-sim: low coverage against {k}: {cv['played_in_full_pct']}% of their cards played in full")
    if a.coverage:
        return _write_coverage(a, prof, cov_ours, cov_pools, {k: v["share"] for k, v in pools.items()})

    sets = {"both": strategy.PLAYSTYLES[:2], "all": strategy.PLAYSTYLES[:3], "grid": strategy.PLAYSTYLES}
    try:
        policies = sets.get(a.policy) or [strategy.playstyle(a.policy)]
    except ValueError as e:
        print(f"deck-sim: {e}", file=sys.stderr)
        return 1
    try:
        weights = [float(w) for w in str(a.hold_weight).split(",") if w.strip()]
    except ValueError:
        print(f"deck-sim: --hold-weight needs numbers, got {a.hold_weight!r}", file=sys.stderr)
        return 1
    if not weights:
        weights = [1.0]
    runs = []
    for pol in policies:
        if pol.endswith("-adaptive"):
            runs += [(f"{pol} w={w:g}" if len(weights) > 1 else pol, pol, w) for w in weights]
        else:
            runs.append((pol, pol, 1.0))
    kw = dict(
        turns=a.turns,
        adapt=a.respect_deadpool,
        opp_plan=a.opponents_plan,
        stack=not a.one_layer,
        realistic=not (a.simple_opponents or a.opponents_plan),
    )
    results, traces = {}, []
    for label, cards in variants:
        us = {"cards": cards, "commander": cmd, "ident": ident}
        for run_name, pol, hw in runs:
            tag = f"{label} | {run_name}" if len(runs) > 1 else label
            if a.goldfish:
                rows = [
                    engine.play(us, None, prof, s, policy=pol, hold_weight=hw, **kw)
                    for s in range(a.seed, a.seed + a.games)
                ]
                results[tag] = {"goldfish": engine.summarise(rows, prof["commander"], goldfish=True)}
                continue
            results[tag] = {}
            for opp_key, pool in pools.items():
                rows = []
                for s in range(a.seed, a.seed + a.games):
                    lst = pool["lists"][random.Random(s * 7919 + 17).randrange(len(pool["lists"]))]
                    rows.append(engine.play(us, lst, prof, s, policy=pol, hold_weight=hw, **kw))
                results[tag][opp_key] = engine.summarise(rows, prof["commander"])
                if a.trace and label == "as is" and run_name == runs[0][0]:
                    for s in range(a.seed, a.seed + a.trace):
                        lst = pool["lists"][random.Random(s * 7919 + 17).randrange(len(pool["lists"]))]
                        m, log = engine.play(us, lst, prof, s, policy=pol, hold_weight=hw, trace=True, **kw)
                        traces.append((opp_key, s, m, log))

    out_dir = a.out or resolve_output_dir(prof["name"])
    os.makedirs(out_dir, exist_ok=True)
    stamp = datetime.date.today().isoformat()
    name = _slug(os.path.splitext(os.path.basename(a.deck))[0])
    shares = {k: v["share"] for k, v in pools.items()}
    payload = {
        "format": prof["name"],
        "deck": a.deck,
        "commander": cmd,
        "games": a.games,
        "turns": a.turns,
        "policies": [r[0] for r in runs],
        "opponents_plan": a.opponents_plan,
        "stack": not a.one_layer,
        "variants": [v[0] for v in variants],
        "opponent_report": report,
        "shares": shares,
        "coverage": {"ours": cov_ours, "opponents": cov_pools},
        "results": results,
        "field": {
            tag: {k: _weighted(r, shares, k) for k in next(iter(r.values()))}
            for tag, r in results.items()
            if not a.goldfish
        },
    }
    jpath = os.path.join(out_dir, f"deck_sim_{name}_{stamp}.json")
    with open(jpath, "w", encoding="utf-8") as fh:
        json.dump(payload, fh, indent=1, ensure_ascii=False)

    lines = [
        f"# deck-sim: {name}, {prof['name']}, {stamp}",
        "",
        f"{a.games} games per {'run' if a.goldfish else 'matchup'} per variant, {a.turns} turns each, "
        f"policy {', '.join(r[0] for r in runs)}"
        f"{', opponents planning' if a.opponents_plan else ''}{', one-layer responses' if a.one_layer else ''}. "
        "Game 1 only. "
        "Compare variants; don't read win rates as predictions.",
        "",
        *coverage.report_lines(cov_ours, cov_pools),
    ]
    for tag, r in results.items():
        lines += [f"## {tag}", ""]
        if a.goldfish:
            lines += [f"- {k}: {v}" for k, v in r["goldfish"].items()]
        else:
            lines += ["**Field, weighted by meta share:**", ""]
            lines += [f"- {k}: {v}" for k, v in payload["field"][tag].items()]
            lines += [
                "",
                "| Opponent | Share | We win | They win | Threat by T5 | Answer up turns | Their cards in full |",
                "|---|---:|---:|---:|---:|---:|---:|",
            ]
            for o, s in r.items():
                cp = cov_pools[o]["played_in_full_pct"]
                lines.append(
                    f"| {o} | {shares[o]}% | {s['we win by the last turn %']}% | "
                    f"{s['they win by the last turn %']}% | {s['threat down by our T5 %']}% | "
                    f"{s['turns from T4 with a threat down AND an answer up']} | "
                    f"{cp}%{' (low)' if cp < coverage.LOW_COVERAGE else ''} |"
                )
        lines.append("")
    for opp_key, s, m, log in traces:
        lines += [
            f"### Trace: vs {opp_key}, seed {s}, {'on the play' if m['on_play'] else 'on the draw'}",
            "```",
            *log,
            f"END: {m['result']}, life {m['us_life']} to {m['op_life']}",
            "```",
            "",
        ]
    mpath = os.path.join(out_dir, f"[C] deck-sim {name} {stamp}.md")
    with open(mpath, "w", encoding="utf-8") as fh:
        fh.write("\n".join(lines))
    print("\n".join(lines[:60]))
    print(f"\ndeck-sim: wrote {mpath}\n          and {jpath}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
