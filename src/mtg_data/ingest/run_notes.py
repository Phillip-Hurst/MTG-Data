"""
The run-log notes a fetcher appends to the format's insights folder.

Same shape fetch-mtgo has written to mtgo_deck_log.md since 2026-05: front
matter, a short header, then one "## YYYY-MM-DD HH:MM" entry per run with the
counts and the decks seen. Shared here so the newer fetchers write notes that
read the same as the Standard ones beside them, with the format in the tags
and the text rather than "standard" hardcoded.
"""
import os
import re


def slug(fmt):
    return re.sub(r"[^a-z0-9]+", "-", fmt.lower()).strip("-")


def append_run_note(path, *, title, intro, fmt, run_date, events, decks, unit="deck"):
    """Append one run entry to the note at `path`, creating it with a header first.

    events  the events this run processed
    decks   [(deck_name, count), ...] for the decks this run added, most first
    """
    lines = [
        f"\n## {run_date.strftime('%Y-%m-%d %H:%M')}",
        "",
        f"- Events processed: {len(events)}",
        f"- New {unit} entries: {sum(c for _, c in decks)}",
    ]
    dated = sorted(e.get("date", "") for e in events if e.get("date"))
    if dated:
        lines.append(f"- Event dates: {dated[0]} to {dated[-1]}")
    lines += ["", "### Decks seen:"]
    lines += [f"- {name}: {count}" for name, count in decks[:15]] or ["- none"]
    if len(decks) > 15:
        lines.append(f"- ...and {len(decks) - 15} more")
    lines.append("")

    if not os.path.exists(path):
        header = (
            "---\n"
            "author: claude\n"
            "type: solution\n"
            "project: MTG Tournament Analysis Skill\n"
            f"date: {run_date.strftime('%Y-%m-%d')}\n"
            f"tags: [mtg, {slug(fmt)}, decklists]\n"
            "---\n\n"
            f"# {title}\n\n"
            f"{intro}\n\n"
            "---\n"
        )
        os.makedirs(os.path.dirname(path) or ".", exist_ok=True)
        with open(path, "w", encoding="utf-8") as f:
            f.write(header)
    with open(path, "a", encoding="utf-8") as f:
        f.write("\n".join(lines))
    print(f"  Run note updated: {path}")
