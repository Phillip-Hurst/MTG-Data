"""
Render the matchup matrix, and with --compare two decks side by side into the same opponents.

The counts are the Format page's (format_view.report): paper matches and MTGO top 8 brackets, one name to a deck. This
only lays them out as text.
"""
import argparse
import os
import sys

from mtg_data.analyze import format_view
from mtg_data.core.paths import default_data_dir, default_output_dir

# Windows consoles default to cp1252 and choke on box-drawing and accented
# characters in deck names. Force UTF-8 where the stream supports it.
for _stream in (sys.stdout, sys.stderr):
    try:
        _stream.reconfigure(encoding="utf-8")
    except (AttributeError, ValueError):
        pass

# Scraped CSVs come from MTG_DATA_DIR (defaults to the checkout root); the
# rendered matrix is written under MTG_OUTPUT_DIR. setup_workspace.py sets both per format.
DATA_DIR   = default_data_dir()
OUTPUT_DIR = default_output_dir()
OUT_TXT    = os.path.join(OUTPUT_DIR, "transcripts", "matchup_matrix.txt")
FORMAT     = os.environ.get("MTG_FORMAT", "Standard").strip() or "Standard"

MIN_MATCHUP_GAMES = 10

# ── Render helpers ──────────────────────────────────────────────────────────

def wins_of(matchup_wins, a, b):
    return matchup_wins.get(a, {}).get(b, 0)


def matrix_table(decks, deck_games, matchup_wins):
    out = []
    col_w = 14
    out.append("\n# MATCHUP MATRIX — % win rate for ROW deck vs COLUMN deck (decided games in parens)")
    out.append(f"# Minimum {MIN_MATCHUP_GAMES} decided games to print a cell. Decks ordered by total games played.\n")

    # Header
    header = f"{'Deck (n games)':<28} | " + " | ".join(f"{d[:col_w]:>{col_w}}" for d in decks)
    out.append(header)
    out.append("-" * len(header))
    for row in decks:
        rg = deck_games[row]
        cells = []
        for col in decks:
            if row == col:
                cells.append(f"{'—':>{col_w}}")
                continue
            w = wins_of(matchup_wins, row, col)
            decided = w + wins_of(matchup_wins, col, row)
            if decided < MIN_MATCHUP_GAMES:
                cells.append(f"{'·':>{col_w}}")
            else:
                wr = w/decided*100
                cells.append(f"{wr:4.0f}% ({decided:>4d}) "[:col_w].rjust(col_w))
        out.append(f"{row[:26] + ' ('+str(rg)+')':<28} | " + " | ".join(cells))
    return "\n".join(out)

def comparison(pair, deck_games, matchup_wins):
    """Two decks side by side: how each does into every opponent either has met often enough."""
    out = []
    out.append(f"\n\n# {pair[0].upper()} vs {pair[1].upper()}, SIDE BY SIDE")
    out.append("# How each does into the same opponents.\n")

    def decided(a, b):
        return wins_of(matchup_wins, a, b) + wins_of(matchup_wins, b, a)

    # All opponents either deck has 10+ decided games against
    opponents = set()
    for c in pair:
        for opp in deck_games:
            if opp != c and decided(c, opp) >= MIN_MATCHUP_GAMES:
                opponents.add(opp)
    opponents = sorted(opponents, key=lambda d: (-deck_games[d], d))

    # Header
    header = f"{'Opponent':<26} | " + " | ".join(f"{c[:18]:>20}" for c in pair)
    out.append(header)
    out.append("-" * len(header))

    for opp in opponents:
        row = [f"{opp[:20]} ({deck_games[opp]:>4})"]
        for c in pair:
            n = decided(c, opp)
            w = wins_of(matchup_wins, c, opp)
            if n < MIN_MATCHUP_GAMES:
                row.append(f"{'·  (n='+str(n)+')':>20}")
            else:
                wr = w/n*100
                row.append(f"{wr:5.1f}%  (n={n:>3})".rjust(20))
        out.append(f"{row[0]:<26} | " + " | ".join(row[1:]))

    # Totals
    out.append("-" * len(header))
    totals = []
    for c in pair:
        total_n = sum(decided(c, o) for o in deck_games if decided(c, o) >= MIN_MATCHUP_GAMES)
        total_w = sum(wins_of(matchup_wins, c, o) for o in deck_games if decided(c, o) >= MIN_MATCHUP_GAMES)
        if total_n:
            totals.append(f"{total_w/total_n*100:5.1f}%  (n={total_n:>3})".rjust(20))
        else:
            totals.append(f"{'(no qualifying)':>20}")
    out.append(f"{'WEIGHTED AVG (10+ games)':<26} | " + " | ".join(totals))

    # Overall full record (all opponents)
    out.append("")
    out.append(f"{'OVERALL (all games)':<26} | " + " | ".join(
        f"{deck_games[c]:>5} games".rjust(20) for c in pair
    ))

    return "\n".join(out)

def main():
    ap = argparse.ArgumentParser(
        prog="mtg matchup-matrix",
        description="Head-to-head matchup matrix over the Format page's "
                    "pool: paper matches and MTGO brackets. Reads MTG_DATA_DIR.")
    ap.add_argument("--compare", nargs=2, metavar=("DECK", "DECK"),
                    help='two decks side by side, e.g. --compare "Dimir Control" "Azorius Control"')
    args = ap.parse_args()
    view, _pool = format_view.report(FORMAT, DATA_DIR)
    dg, _w, _l, _d, _m, mw = format_view.tables(view)
    if not any(mw.values()):
        print(f"No match results for {FORMAT} in:\n  {DATA_DIR}")
        print(f"Run: python mtg.py refresh --format \"{FORMAT}\"")
        return 1
    print(format_view.sources_line(view))
    pair = []
    for want in args.compare or ():
        name = next((d for d in dg if d.lower() == want.lower()), None)
        if name is None:
            print(f"No matches for {want!r} in the pool. Decks go by the names in the matrix.", file=sys.stderr)
            return 1
        pair.append(name)

    # 18 most-played decks
    big = sorted(dg, key=lambda d: (-dg[d], d))[:18]
    out_lines = [matrix_table(big, dg, mw)] + ([comparison(pair, dg, mw)] if pair else [])

    text = "\n".join(out_lines)
    os.makedirs(os.path.dirname(OUT_TXT), exist_ok=True)
    with open(OUT_TXT, "w", encoding="utf-8") as f:
        f.write(text)
    print(text)

if __name__ == "__main__":
    main()
