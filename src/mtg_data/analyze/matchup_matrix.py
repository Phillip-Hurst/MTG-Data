"""
Render the melee.gg matchup matrix, and with --compare two decks side by side into the same opponents.

Reads the validated pool through combine_events and names every deck through
deck_labels, so the matrix speaks the same vocabulary as the meta-share table
rather than whatever each organizer typed.
"""
import argparse
import collections
import os
import sys

from mtg_data.classify import deck_labels
from mtg_data.core.paths import default_data_dir, default_output_dir
from mtg_data.core.stats import classify_row
from mtg_data.quality import combine_events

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
# Format slug tags the combined CSVs so two formats never share a filename.
FMT_SLUG   = (os.environ.get("MTG_FORMAT", "Standard").strip() or "Standard").lower()

MIN_MATCHUP_GAMES = 10

def load_pairings():
    """
    The validated pairing pool, through the one loader.

    This used to glob the per-event CSVs directly, which skipped the seat
    filter and read a different pool from the one build_baseline.py reports
    meta share on. Whichever script had last written the combined file decided
    what a reader saw, and event_quarantine_<fmt>.json stayed dated and in-era
    either way.
    """
    rows, summary = combine_events.load_pool(DATA_DIR, FMT_SLUG, "pairings",
                                            resolve_names=True)
    return rows, summary

def compute(rows):
    """Tally per-deck games and decided matchup wins via the shared classifier.

    deck_games counts every decided game and draw a deck played (used only to
    order and size the matrix). matchup_wins[a][b] is how many times a beat b,
    so cell win rates run over decided games and draws never inflate a
    denominator; byes are dropped entirely.
    """
    deck_games   = collections.Counter()
    matchup_wins = collections.defaultdict(collections.Counter)
    for r in rows:
        c = classify_row(r)
        if not c:
            continue
        d1, d2, outcome = c
        deck_games[d1] += 1
        deck_games[d2] += 1
        if outcome == "p1":
            matchup_wins[d1][d2] += 1
        elif outcome == "p2":
            matchup_wins[d2][d1] += 1
        # a draw or a mirror still counts toward deck_games (sample size), no
        # win for either; the matrix has no cell for a deck against itself
    return deck_games, matchup_wins

# ── Render helpers ──────────────────────────────────────────────────────────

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
            w = matchup_wins[row].get(col, 0)
            decided = w + matchup_wins[col].get(row, 0)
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
        return matchup_wins[a].get(b, 0) + matchup_wins[b].get(a, 0)

    # All opponents either deck has 10+ decided games against
    opponents = set()
    for c in pair:
        for opp in deck_games:
            if opp != c and decided(c, opp) >= MIN_MATCHUP_GAMES:
                opponents.add(opp)
    opponents = sorted(opponents, key=lambda d: -deck_games[d])

    # Header
    header = f"{'Opponent':<26} | " + " | ".join(f"{c[:18]:>20}" for c in pair)
    out.append(header)
    out.append("-" * len(header))

    for opp in opponents:
        row = [f"{opp[:20]} ({deck_games[opp]:>4})"]
        for c in pair:
            n = decided(c, opp)
            w = matchup_wins[c].get(opp, 0)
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
        total_w = sum(matchup_wins[c].get(o, 0) for o in deck_games if decided(c, o) >= MIN_MATCHUP_GAMES)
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
        description="Head-to-head matchup matrix over the validated melee.gg "
                    "pool. Reads MTG_DATA_DIR.")
    ap.add_argument("--compare", nargs=2, metavar=("DECK", "DECK"),
                    help='two decks side by side, e.g. --compare "Dimir Control" "Azorius Control"')
    args = ap.parse_args()
    rows, summary = load_pairings()
    if not rows:
        print(f"No melee pairing rows in:\n  {DATA_DIR}")
        print("Run the melee scraper first (scrape.bat / scrape.sh, or "
              "python mtg.py fetch-melee), then python mtg.py validate-events, then try again.")
        return 1
    print(f"Pool: {combine_events.describe_pool(summary)}")
    for line in deck_labels.pairing_report_lines(summary["label_stats"]):
        print(line)
    dg, mw = compute(rows)
    pair = []
    for want in args.compare or ():
        name = next((d for d in dg if d.lower() == want.lower()), None)
        if name is None:
            print(f"No matches for {want!r} in the pool. Decks go by the names in the matrix.", file=sys.stderr)
            return 1
        pair.append(name)

    # 18 most-played decks
    big = [d for d,n in dg.most_common(18)]
    out_lines = [matrix_table(big, dg, mw)] + ([comparison(pair, dg, mw)] if pair else [])

    text = "\n".join(out_lines)
    os.makedirs(os.path.dirname(OUT_TXT), exist_ok=True)
    with open(OUT_TXT, "w", encoding="utf-8") as f:
        f.write(text)
    print(text)

if __name__ == "__main__":
    main()
