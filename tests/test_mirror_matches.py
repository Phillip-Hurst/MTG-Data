"""
Mirror matches are a neutral entry.

When both seats play the same deck, the deck gets one win and one loss from the
same match. Counted that way, as it was before 2.0.0, every mirror pulls the
deck's win rate toward 50%, and the most-played decks play the most mirrors, so
the decks people most want a number for got the most flattened one. A mirror
now counts toward a deck's games and meta share and toward neither its win rate
nor its match-win %.
"""
import pytest
from test_format_view import _event

from mtg_data.analyze import format_view, update_archetypes, winrate_analysis
from mtg_data.core import era, stats

DECK = "Placeholder Deck A"
OTHER = "Placeholder Deck B"


def pairing(d1, d2, winner="p1", p1="Ann", p2="Bo"):
    result = {"p1": f"{p1} won 2-1-0", "p2": f"{p2} won 2-1-0", "draw": "1-1-1 Draw",
              "junk": "something odd"}[winner]
    who = {"p1": p1, "p2": p2}.get(winner, "")
    return {"player1": p1, "player2": p2, "player1_deck": d1, "player2_deck": d2,
            "result": result, "winner": who, "tournament_id": "1"}


# ── classify_row ─────────────────────────────────────────────────────────────

def test_a_decided_mirror_is_a_mirror_whoever_won():
    assert stats.classify_row(pairing(DECK, DECK, "p1")) == (DECK, DECK, "mirror")
    assert stats.classify_row(pairing(DECK, DECK, "p2")) == (DECK, DECK, "mirror")


def test_a_drawn_mirror_is_a_mirror():
    assert stats.classify_row(pairing(DECK, DECK, "draw")) == (DECK, DECK, "mirror")


def test_a_mirror_with_an_unparseable_result_is_still_dropped():
    assert stats.classify_row(pairing(DECK, DECK, "junk")) is None


def test_two_spellings_of_one_deck_make_a_mirror():
    """The check runs after alias folding, so 'Izzet Elementals' against
    'Izzet Spellementals' is the same deck playing itself."""
    got = stats.classify_row(pairing("Izzet Elementals", "Izzet Spellementals"))
    assert got == ("Izzet Spellementals", "Izzet Spellementals", "mirror")


def test_a_non_mirror_is_unchanged():
    assert stats.classify_row(pairing(DECK, OTHER, "p1")) == (DECK, OTHER, "p1")


# ── the reports, which all read format_view.tables ───────────────────────────

@pytest.fixture
def view(tmp_path, monkeypatch):
    """DECK: 3 wins and 1 loss against OTHER, plus 2 mirrors and a drawn mirror."""
    monkeypatch.setattr(era, "DATA_DIR", str(tmp_path))
    rows = [(DECK, OTHER, 1)] * 3 + [(DECK, OTHER, 2), (DECK, DECK, 1), (DECK, DECK, 2), (DECK, DECK, 0)]
    _event(tmp_path, "1", "2026-12-01", [(f"A{i}", a, f"B{i}", b, won) for i, (a, b, won) in enumerate(rows)])
    return format_view.report("Standard", str(tmp_path), "2026-11-10")[0]


def test_mirrors_move_neither_the_win_rate_nor_the_record(view):
    games, wins, losses, draws, mirrors, beat = format_view.tables(view)
    assert (wins[DECK], losses[DECK], draws[DECK]) == (3, 1, 0)
    assert mirrors[DECK] == 6, "three mirror matches, two seats each"
    assert games[DECK] == 4 + 6 and sum(games.values()) // 2 == 7, "seven matches in, seven out"
    assert DECK not in beat[DECK] and beat[DECK][OTHER] == 3


def test_the_report_leaves_mirrors_out_of_match_win(view, tmp_path, monkeypatch):
    monkeypatch.setattr(winrate_analysis, "VAULT_NOTE", str(tmp_path / "tracker.md"))
    winrate_analysis.write_report(view)
    text = (tmp_path / "tracker.md").read_text(encoding="utf-8")
    line = next(ln for ln in text.splitlines() if ln.startswith(f"| {DECK} |"))
    cells = [c.strip() for c in line.strip("|").split("|")]
    # Deck | Games | W | L | D | M | Win % | 95% range | Match-win %
    assert cells[1:6] == ["10", "3", "1", "0", "6"]
    assert cells[6] == "75.0%"
    assert cells[8] == "75.0%", "match-win % over the 4 non-mirror games"


def test_archetype_notes_count_mirrors_the_same_way(view):
    section = update_archetypes.matchup_section(DECK, view)
    assert "3W-1L-0D" in section
    assert "3 mirror match(es), counted in games only" in section
    assert "Win rate 75.0%" in section
    assert "match-win % incl. draws as 0.5: 75.0%" in section
