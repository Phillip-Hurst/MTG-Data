"""
The win-rate report: every deck's record with its 95% range, and the head-to-head matrix, as one note.

The numbers are the Format page's (format_view.report), written out: paper matches, whole MTGO events and top 8 brackets,
one name to a deck. Until 4.1.0 this counted melee.gg alone, with its own arithmetic, and disagreed with the page.

    decks       10 or more matches. Draws and mirrors count as matches and toward neither side of the rate.
    matchups    10 or more decided matches
"""

import argparse
import os
import sys
from datetime import datetime

from mtg_data.analyze import format_view
from mtg_data.core.paths import default_data_dir, default_output_dir
from mtg_data.core.stats import wilson_interval, win_pct

# Windows consoles default to cp1252 and choke on box-drawing and accented
# characters in deck names. Force UTF-8 where the stream supports it.
for _stream in (sys.stdout, sys.stderr):
    try:
        _stream.reconfigure(encoding="utf-8")
    except (AttributeError, ValueError):
        pass

# Data (the scraped CSVs) is read from MTG_DATA_DIR; defaults to the checkout
# root, the flat single-format workflow. setup_workspace.py points this at a
# per-format folder so formats don't cross-contaminate.
DATA_DIR = default_data_dir()
# Win-rate report written next to the data by default.
# Set MTG_OUTPUT_DIR to write it elsewhere (e.g. your vault project folder).
_OUTPUT_DIR = default_output_dir()
VAULT_NOTE  = os.path.join(_OUTPUT_DIR, "melee_win_rate_tracker.md")
FORMAT = os.environ.get("MTG_FORMAT", "Standard").strip() or "Standard"

MIN_DECK_GAMES = 10
MIN_MATCHUP_GAMES = 10


def write_report(view):
    today = datetime.now().strftime("%Y-%m-%d")
    deck_games, deck_wins, deck_losses, deck_draws, deck_mirrors, matchup_wins = format_view.tables(view)
    ranges = {r["name"]: (r["lo"], r["hi"]) for r in view["decks"]}

    lines = []
    lines.append("---")
    lines.append("author: claude")
    lines.append("type: solution")
    lines.append("project: MTG Tournament Analysis Skill")
    lines.append(f"date: {today}")
    lines.append(f"tags: [mtg, {format_view.slug(FORMAT)}, winrates]")
    lines.append("---")
    lines.append("")
    lines.append(f"# {FORMAT} win-rate tracker")
    lines.append("")
    lines.append(f"Last updated: {today}")
    lines.append(f"Source: {format_view.sources_line(view)}")
    lines.append("")
    lines.append("## Tournaments in dataset")
    lines.append("")
    lines.append("| Date | Event | Level | Players | Matches counted |")
    lines.append("|---|---|---|---:|---:|")
    for e in view["events"]:
        lines.append(f"| {e['date']} | {e['name'].replace('|', '/')[:70]} | {e['level']} | {e['players'] or ''} | {e['matches']:,} |")
    lines.append("")
    lines.append(f"## Deck win rates (min {MIN_DECK_GAMES} games)")
    lines.append("")
    lines.append("Win % = wins / decided games (wins + losses). A draw is neither a win nor a loss, so it is excluded from that rate. Match-win %, shown for reference, counts a draw as half a win.")
    lines.append("")
    lines.append("M is mirror matches, counted once per seat. A mirror is a neutral entry: it counts toward Games and meta share, and toward neither rate. Counted as a win and a loss, it would pull every popular deck toward 50%. MTGO publishes each player's record and not who they played, so its mirrors can't be told apart and sit in W and L.")
    lines.append("")
    lines.append("The 95% range allows for one pilot playing many of the matches, as on the Format page. Where it straddles 50%, this sample can't tell the deck from a coin flip yet.")
    lines.append("")
    lines.append("| Deck | Games | W | L | D | M | Win % | 95% range | Match-win % |")
    lines.append("|---|---:|---:|---:|---:|---:|---:|---:|---:|")

    ranked = []
    for deck, games in deck_games.items():
        if games < MIN_DECK_GAMES:
            continue
        wins = deck_wins[deck]
        losses = deck_losses[deck]
        draws = deck_draws[deck]
        mirrors = deck_mirrors[deck]
        wr = win_pct(wins, losses)
        non_mirror = games - mirrors
        mwr = (wins + 0.5 * draws) / non_mirror * 100 if non_mirror else 0
        ranked.append((deck, games, wins, losses, draws, mirrors, wr, mwr))
    ranked.sort(key=lambda x: (-x[6], x[0]))
    for deck, games, wins, losses, draws, mirrors, wr, mwr in ranked:
        lo, hi = ranges[deck]
        lines.append(f"| {deck} | {games} | {wins} | {losses} | {draws} | {mirrors} | {wr:.1f}% "
                     f"| {lo:.0f}-{hi:.0f}% | {mwr:.1f}% |")
    lines.append("")

    lines.append(f"## Head-to-head matchup matrix (min {MIN_MATCHUP_GAMES} games per pairing)")
    lines.append("")
    lines.append("Read as: row deck's win rate vs column deck. Symmetric data — both perspectives counted.")
    lines.append("")

    # Keep the matrix manageable: decks with 30+ total games, top 18 by volume.
    big_decks = [d for d, games, *_ in ranked if games >= 30]
    big_decks = sorted(big_decks, key=lambda d: (-deck_games[d], d))[:18]

    # Header row
    header = "| Matchup |" + "|".join(f" {d[:14]} " for d in big_decks) + "|"
    sep = "|---|" + "|".join("---:" for _ in big_decks) + "|"
    lines.append(header)
    lines.append(sep)
    for row_deck in big_decks:
        cells = [f"**{row_deck[:18]}**"]
        for col_deck in big_decks:
            if row_deck == col_deck:
                cells.append(" — ")
                continue
            row_wins = matchup_wins.get(row_deck, {}).get(col_deck, 0)
            col_wins = matchup_wins.get(col_deck, {}).get(row_deck, 0)
            decided = row_wins + col_wins
            if decided < MIN_MATCHUP_GAMES:
                cells.append(" · ")
            else:
                wr = row_wins / decided * 100
                cells.append(f"{wr:.0f}% ({decided})")
        lines.append("| " + " | ".join(cells) + " |")
    lines.append("")

    lines.append("## Most-played head-to-head pairings")
    lines.append("")
    lines.append("Decided games only (draws excluded). A win % is from Deck A's side.")
    lines.append("")
    lines.append("| Deck A | Deck B | A wins | B wins | Decided | A win % | 95% range |")
    lines.append("|---|---|---:|---:|---:|---:|---:|")
    seen_pairs = set()
    top_matchups = []
    for d1 in list(matchup_wins):
        for d2 in list(matchup_wins[d1]):
            key = frozenset((d1, d2))
            if key in seen_pairs or d1 == d2:
                continue
            seen_pairs.add(key)
            a_wins = matchup_wins[d1].get(d2, 0)
            b_wins = matchup_wins.get(d2, {}).get(d1, 0)
            total = a_wins + b_wins
            if total < MIN_MATCHUP_GAMES:
                continue
            wr = a_wins / total * 100 if total else 0
            top_matchups.append((d1, d2, a_wins, b_wins, total, wr))
    top_matchups.sort(key=lambda x: (-x[4], x[0], x[1]))
    for d1, d2, aw, bw, total, wr in top_matchups[:30]:
        lo, hi = wilson_interval(aw, bw)
        lines.append(f"| {d1} | {d2} | {aw} | {bw} | {total} | {wr:.1f}% | {lo:.0f}-{hi:.0f}% |")
    lines.append("")

    with open(VAULT_NOTE, "w", encoding="utf-8") as f:
        f.write("\n".join(lines))
    print(f"\nWin-rate report updated: {VAULT_NOTE}")
    print(f"  Decks with {MIN_DECK_GAMES}+ games: {len(ranked)}")
    print(f"  Matchup pairings with {MIN_MATCHUP_GAMES}+ games: {len(top_matchups)}")


def main():
    argparse.ArgumentParser(
        prog="mtg winrate-analysis",
        description="Win rates per archetype, from the Format page's pool: paper and MTGO. "
                    "Reads MTG_DATA_DIR and writes melee_win_rate_tracker.md to "
                    "MTG_OUTPUT_DIR.").parse_args()
    view, _pool = format_view.report(FORMAT, DATA_DIR)
    if not view["totals"]["matches"]:
        print(f"\nNo match results for {FORMAT} in:\n  {DATA_DIR}")
        print(f"Run: python mtg.py refresh --format \"{FORMAT}\"")
        return 1
    os.makedirs(_OUTPUT_DIR, exist_ok=True)
    print(format_view.sources_line(view))
    for w in view["warnings"]:
        if w["kind"] != "info":
            print(f"  ! {w['text']}")
    write_report(view)


if __name__ == "__main__":
    main()
