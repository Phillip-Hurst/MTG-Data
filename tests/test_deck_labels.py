"""
Tests for deck_labels.py and the baseline's use of it.

Every case here pins a failure that actually reached a published note:
organizer free text counted as three decks, a result with no decklist counted
anyway, and a share delta drawn between two snapshots built from different
event pools.

Fixture names are deliberately fake (guardrail 10) so a real archetype gaining
an alias can't quietly change what these assert.
"""
import os

from mtg_data.classify import deck_labels

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

PLACEHOLDER_REF = {
    "Placeholder Aggro": {
        "mainboard": {"Test Card A": 4, "Test Card B": 4, "Test Card C": 4,
                      "Test Card D": 4, "Test Card E": 4},
    },
}

CACHED_MAIN = {"Test Card A": 4, "Test Card B": 4, "Test Card C": 4,
               "Test Card D": 4, "Test Card E": 4}


def resolver(cache=None, overrides=None, refs=None):
    return deck_labels.Resolver(
        data_dir=ROOT,
        cache=cache if cache is not None else {},
        overrides=overrides if overrides is not None else {},
        refs=refs if refs is not None else PLACEHOLDER_REF,
    )


# ── dropping ─────────────────────────────────────────────────────────────────

def test_result_with_no_decklist_is_dropped():
    """Phill's rule, 2026-09-07: a finish with no list tells us nothing."""
    r = resolver(cache={})
    label = r.resolve("https://example.invalid/Decklist/View/999999", "Some Deck")
    assert label.name is None
    assert label.source == "no_decklist"
    assert r.counts["no_decklist"] == 1
    assert r.kept == 0


def test_result_with_no_deck_url_is_dropped_separately():
    r = resolver()
    assert r.resolve("", "Some Deck").source == "no_url"
    assert r.counts["no_url"] == 1


def test_cached_entry_with_empty_mainboard_counts_as_no_decklist():
    """A failed scrape leaves the URL in the cache with nothing in it. An
    absent value is not a passing value (guardrail 1)."""
    r = resolver(cache={"u": {"mainboard": {}, "failed": True}})
    assert r.resolve("u", "Some Deck").source == "no_decklist"


def test_drops_are_reported_not_silent():
    r = resolver(cache={})
    r.resolve("u1", "A")
    r.resolve("", "B")
    text = "\n".join(r.report_lines())
    assert "rows dropped:    2" in text
    assert "no decklist 1" in text
    assert "no deck url 1" in text


# ── resolution order ─────────────────────────────────────────────────────────

def test_override_beats_the_classifier():
    r = resolver(
        cache={"u": {"mainboard": CACHED_MAIN, "archetype": "Placeholder Aggro"}},
        overrides={"u": {"archetype": "Placeholder Combo", "decided": "2026-09-07"}},
    )
    label = r.resolve("u", "Placeholder Aggro")
    assert label.name == "Placeholder Combo"
    assert label.source == "override"


def test_classifier_beats_organizer_text():
    r = resolver(cache={"u": {"mainboard": CACHED_MAIN, "archetype": "Untitled Pile"}})
    label = r.resolve("u", "Untitled Pile")
    assert label.name == "Placeholder Aggro"
    assert label.source == "classifier"


def test_unconfident_deck_falls_back_to_organizer_text_and_says_so():
    """We know what they played, we just can't name the shell. The row stays."""
    r = resolver(cache={"u": {"mainboard": {"Unknown Card": 60},
                              "archetype": "Placeholder Brew"}})
    label = r.resolve("u", "Placeholder Brew")
    assert label.name == "Placeholder Brew"
    assert label.source == "organizer"


def test_junk_organizer_name_is_dropped_not_counted_as_a_deck():
    r = resolver(cache={"u": {"mainboard": {"Unknown Card": 60}, "archetype": "Decklist"}})
    assert r.resolve("u", "Decklist").name is None
    assert r.counts["junk_name"] == 1


def test_aliases_are_applied_to_every_source():
    """The whole point of the change: one deck, one name, whichever layer
    produced it."""
    from mtg_data.core.stats import ARCHETYPE_ALIASES
    alias, canonical = next(iter(ARCHETYPE_ALIASES.items()))
    r = resolver(cache={"u": {"mainboard": {"Unknown Card": 60}, "archetype": alias}})
    assert r.resolve("u", alias).name == canonical

    r2 = resolver(cache={"u": {"mainboard": CACHED_MAIN}},
                  overrides={"u": {"archetype": alias}})
    assert r2.resolve("u", "").name == canonical


def test_verdicts_are_memoised_per_url():
    r = resolver(cache={"u": {"mainboard": CACHED_MAIN}})
    r.resolve("u", "")
    r.resolve("u", "")
    assert len(r._verdicts) == 1
    assert r.counts["classifier"] == 2


def test_missing_refs_are_reported_rather_than_silently_unnaming_everything():
    r = deck_labels.Resolver(data_dir=ROOT, cache={}, overrides={}, refs={})
    assert any("archetype_refs" in p for p in r.problems)


# ── delta honesty ────────────────────────────────────────────────────────────

def snap(players, events, archetypes=None):
    return {"total_players_with_deck": players,
            "event_ids": [str(i) for i in events],
            "archetypes": archetypes or {}}


def test_delta_refused_when_the_event_pools_barely_overlap():
    """2026-08-31 covered 23 events and 369 players; 2026-09-07 covered 20 and
    78. Subtracting those measured the folder, not the format."""
    ok, why = deck_labels.delta_is_honest(snap(369, range(0, 23)),
                                          snap(78, range(50, 70)))
    assert ok is False
    assert "share only" in why


def test_delta_refused_on_a_thin_sample():
    ok, why = deck_labels.delta_is_honest(snap(369, range(0, 23)),
                                          snap(12, range(0, 23)))
    assert ok is False
    assert "12 players" in why


def test_delta_allowed_when_pools_and_sizes_line_up():
    ok, why = deck_labels.delta_is_honest(snap(300, range(0, 20)),
                                          snap(320, range(0, 22)))
    assert ok is True
    assert why is None


def test_delta_refused_when_a_snapshot_predates_event_ids():
    old = {"total_players_with_deck": 369, "archetypes": {}}
    ok, why = deck_labels.delta_is_honest(old, snap(300, range(0, 20)))
    assert ok is False
    assert "event_ids" in why


def test_no_previous_snapshot_is_not_a_delta():
    ok, why = deck_labels.delta_is_honest(None, snap(300, range(0, 20)))
    assert ok is False
