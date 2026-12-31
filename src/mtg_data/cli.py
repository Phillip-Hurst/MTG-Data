"""
One entry point for every pipeline step.

    python mtg.py <command> [options]     from a checkout, no install needed
    mtg <command> [options]               after `pip install -e .`
    python -m mtg_data <command> [...]    what the pipeline uses for subprocesses

Each command is a module with a main() that parses its own options, so
`python mtg.py <command> --help` shows them. A command's name is its module's
name with hyphens: card_signal.py is `card-signal`.

The commands are listed in the order data moves through them. Ingest pulls raw
results, quality decides what is allowed into the pool, classify puts an
archetype name on every deck, analyze turns the pool into numbers, and review
works on one player's own games.
"""
import difflib
import importlib
import os
import sys

from mtg_data import __version__
from mtg_data.core.paths import CONFIG_DIR
from mtg_data.core.stats import naming

# (command, module, summary), grouped by pipeline stage.
STAGES = {
    "ingest": [
        ("refresh", "mtg_data.ingest.refresh",
         "Bring every format's data and reports up to date; what the scheduled task runs"),
        ("fetch-melee", "mtg_data.ingest.fetch_melee",
         "Find this era's melee.gg events and scrape them, then validate"),
        ("melee-scraper", "mtg_data.ingest.melee_scraper",
         "Scrape pairings and standings for given melee.gg event IDs"),
        ("fetch-mtgo", "mtg_data.ingest.fetch_mtgo",
         "Pull MTGO Challenge and 5-0 league decklists"),
        ("fetch-mtgo-json", "mtg_data.ingest.fetch_mtgo_json",
         "Pull MTGO decklists over plain HTTP, any date range, no browser"),
        ("fetch-mtgtop8-events", "mtg_data.ingest.fetch_mtgtop8_events",
         "Pull an mtgtop8 window's events with standings and decklists"),
        ("fetch-named-lists", "mtg_data.ingest.fetch_named_lists",
         "Pull the lists mtgtop8's editors have named, to name everyone else's by"),
        ("fetch-cards", "mtg_data.ingest.fetch_cards",
         "The simulator's card file with one format's cards in it, small enough for a phone"),
        ("build-card-pool", "mtg_data.ingest.build_card_pool",
         "Cache the format's legal card pool from Scryfall"),
        ("fetch-card-names", "mtg_data.ingest.fetch_card_names",
         "The other names cards are printed under: Paths of the Dead is Cavern of Souls"),
        ("build-mtgtop8-baseline", "mtg_data.ingest.build_mtgtop8_baseline",
         "Seed archetype references and meta share from mtgtop8"),
        ("fetch-vocabulary", "mtg_data.ingest.fetch_vocabulary",
         "Refresh the published archetype names from MTGGoldfish"),
        ("fetch-transcripts", "mtg_data.ingest.fetch_transcripts",
         "Pull YouTube transcripts for coverage, deck techs and VODs"),
    ],
    "quality": [
        ("status", "mtg_data.quality.status",
         "Is this install working, and is each format's data fresh enough to quote?"),
        ("data-check", "mtg_data.quality.data_check",
         "Do the page, the reports, the card report and the ledger agree with each other?"),
        ("era", "mtg_data.core.era",
         "Print the current format era: where results stop being comparable"),
        ("validate-events", "mtg_data.quality.validate_events",
         "Judge every event by its decklists; quarantine what doesn't belong"),
        ("combine-events", "mtg_data.quality.combine_events",
         "Rebuild the combined pool from per-event files (the one writer)"),
        ("check-dc-banlist", "mtg_data.quality.check_dc_banlist",
         "Compare bans.json to duelcommander.org; --audit checks scraped decks"),
        ("audit-refs", "mtg_data.quality.audit_refs",
         "Check archetype references are in-era, in-format and distinct"),
        ("archive-era", "mtg_data.quality.archive_era",
         "Move a closed era's data aside so it leaves the live numbers"),
    ],
    "classify": [
        ("classify-decks", "mtg_data.classify.classify_decks",
         "Classify MTGO decklists against the archetype references"),
        ("build-refs-from-melee", "mtg_data.classify.build_refs_from_melee",
         "Build archetype references from labelled melee.gg decklists"),
        ("refine-refs", "mtg_data.classify.refine_refs",
         "Derive signature cards and gates that separate close references"),
        ("cluster-shells", "mtg_data.classify.cluster_shells",
         "Group unclassified decks into candidate archetypes for review"),
        ("apply-corrections", "mtg_data.classify.apply_corrections",
         "Apply human label rulings everywhere the numbers read them"),
        ("deck-rule", "mtg_data.classify.deck_rule",
         "Settle what a deck is called, for every list like it; alone, the questions worth asking"),
        ("freeze-archetypes", "mtg_data.classify.freeze_archetypes",
         "Stamp archetype notes with the era that just ended"),
    ],
    "analyze": [
        ("format-view", "mtg_data.analyze.format_view",
         "Share, win rates, matchups and top finishes, with how sure each number is; --csv exports"),
        ("prep", "mtg_data.analyze.prep",
         "Before you play: your deck against the field, what's moved, and your list beside everyone else's"),
        ("card-use", "mtg_data.analyze.card_use",
         "Which cards the format plays, main and side, and which are rising or falling"),
        ("rotation", "mtg_data.analyze.rotation",
         "What the next rotation takes from the format, each deck and your list"),
        ("winrate-analysis", "mtg_data.analyze.winrate_analysis",
         "Win rates per archetype over the validated pool"),
        ("matchup-matrix", "mtg_data.analyze.matchup_matrix",
         "Head-to-head matchup matrix over the validated pool"),
        ("card-signal", "mtg_data.analyze.card_signal",
         "Card-level signal: rogue picks, deviations, trends, adoption"),
        ("build-baseline", "mtg_data.analyze.build_baseline",
         "Append a meta-share snapshot for week-over-week comparison"),
        ("update-archetypes", "mtg_data.analyze.update_archetypes",
         "Write matchup data into archetype notes and a meta snapshot"),
    ],
    "simulate": [
        ("deck-sim", "mtg_data.sim.deck_sim",
         "Play your list against the format's top decks, or goldfish it"),
        ("matchup-lab", "mtg_data.sim.matchup_lab",
         "Matchup Lab and the Format page in your browser; --no-gui plays from the terminal"),
        ("sim-check", "mtg_data.sim.sim_check",
         "Play the format's decks against each other and compare with real match results"),
        ("card-audit", "mtg_data.sim.card_audit",
         "Every hand-coded card with its oracle text, and whether its Forge script could replace it"),
        ("card-census", "mtg_data.sim.card_census",
         "How much of a format deck-sim reads, and the unread templates to teach it next"),
    ],
    "review": [
        ("arena", "mtg_data.review.arena",
         "Your Arena games, and the cards you and the simulator play differently"),
        ("untapped-log", "mtg_data.review.untapped_log",
         "Pull Arena match logs from untapped.gg and parse them"),
        ("play-profile", "mtg_data.review.play_profile",
         "Count the play ledger into leaks and strengths"),
        ("migrate-play-log-format", "mtg_data.review.migrate_play_log_format",
         "One-off: stamp a format onto every play ledger row"),
        ("rules-lookup", "mtg_data.review.rules_lookup",
         "Quote the current Comprehensive Rules by number or keyword"),
    ],
}

COMMANDS = {cmd: module for rows in STAGES.values() for cmd, module, _ in rows}


def usage() -> str:
    width = max(len(cmd) for cmd in COMMANDS)
    lines = [f"mtg-data {__version__}", "",
             "usage: python mtg.py <command> [options]",
             "       python mtg.py <command> --help", ""]
    for stage, rows in STAGES.items():
        lines.append(f"{stage}:")
        lines += [f"  {cmd:<{width}}  {summary}" for cmd, _, summary in rows]
        lines.append("")
    return "\n".join(lines)


def main(argv=None) -> int:
    # Card and player names are full of accents, and several reports draw with
    # box characters. A Windows console or pipe defaults to cp1252 and raises on
    # them, so every command gets UTF-8 with replacement from here.
    for stream in (sys.stdout, sys.stderr):
        try:
            stream.reconfigure(encoding="utf-8", errors="replace")
        except (AttributeError, ValueError):
            pass

    argv = list(sys.argv[1:] if argv is None else argv)
    if not argv or argv[0] in ("-h", "--help", "help"):
        print(usage())
        return 0
    if argv[0] in ("-V", "--version"):
        print(__version__)
        return 0

    if not os.path.isdir(CONFIG_DIR):
        # The era, the ban list and the archetype vocabulary all live in
        # config/. Without it the era quietly falls back to a rolling window,
        # which is the failure the whole era split exists to prevent.
        print(f"mtg: no config folder at {CONFIG_DIR}", file=sys.stderr)
        print("     mtg-data runs from its checkout. Install it with "
              "`pip install -e .` from the repo, or run `python mtg.py`.", file=sys.stderr)
        return 2

    cmd, rest = argv[0], argv[1:]
    module_name = COMMANDS.get(cmd)
    if module_name is None:
        print(f"mtg: unknown command {cmd!r}", file=sys.stderr)
        close = difflib.get_close_matches(cmd, COMMANDS, n=3)
        if close:
            print(f"     did you mean: {', '.join(close)}", file=sys.stderr)
        print("     run `python mtg.py --help` for the list", file=sys.stderr)
        return 2

    # Each command parses sys.argv itself, so hand it a clean one before import:
    # a few modules read their format from the command line at import time.
    sys.argv = [f"mtg {cmd}", *rest]
    with naming(rest[rest.index("--format") + 1] if "--format" in rest[:-1] else ""):
        result = importlib.import_module(module_name).main()
    return result if isinstance(result, int) else 0


if __name__ == "__main__":
    sys.exit(main())
