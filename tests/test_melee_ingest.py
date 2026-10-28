"""melee.gg ingest: paging, list-row parsing, and event names.

Each test pins a failure found on 2026-10-28, when a run that exited 0 had
discovered only the last 8 days of events, missed the Hartford Spotlight and
Arena Championship 13, and quarantined six Hartford RCQs as demo events.
Fixture ids are fake (9999xx) and names are placeholders where they can be.
"""

from datetime import datetime, timedelta

from mtg_data.ingest import fetch_melee as fm
from mtg_data.ingest.melee_scraper import pick_event_name
from mtg_data.ingest.paging import row_key, set_paging
from mtg_data.quality import validate_events as ve

NESTED_BODY = (
    "ordering=StartDate&filters%5B%5D=Standard&mode=Table&variables%5Bdraw%5D=2"
    "&variables%5Bcolumns%5D%5B0%5D%5Bdata%5D=startDate"
    "&variables%5Bcolumns%5D%5B0%5D%5Bsearch%5D%5Bvalue%5D="
    "&variables%5Bstart%5D=0&variables%5Blength%5D=25"
)


# ── paging ────────────────────────────────────────────────────────────────────

def test_nested_paging_window_is_rewritten():
    out = set_paging(NESTED_BODY, 200, 100)
    assert "variables%5Bstart%5D=200" in out
    assert "variables%5Blength%5D=100" in out
    # no flat key bolted on, which melee ignores
    assert "&start=" not in out and "&length=" not in out
    # column params untouched
    assert "variables%5Bcolumns%5D%5B0%5D%5Bdata%5D=startDate" in out


def test_flat_paging_window_is_rewritten():
    out = set_paging("draw=3&columns%5B0%5D%5Bdata%5D=x&start=0&length=1000", 500, 500)
    assert "&start=500&length=500" in out
    assert out.count("start=") == 1


def test_body_without_a_window_gets_one():
    assert set_paging("draw=1", 0, 50).endswith("&start=0&length=50")
    assert set_paging("", 0, 50) == "draw=1&start=0&length=50"


class _RepeatingPage:
    """A melee that ignores the paging window: page 1, every time."""

    def __init__(self, rows, total):
        self.rows, self.total, self.calls = rows, total, 0

    def evaluate(self, _js, _args):
        self.calls += 1
        return {"data": list(self.rows), "recordsTotal": self.total}


def test_list_paging_stops_on_a_repeated_page(capsys):
    rows = [{"id": 999900 + i, "name": f"Placeholder {i}"} for i in range(25)]
    page = _RepeatingPage(rows, total=1192)
    got = fm._paginate_list_api(page, "https://example.invalid/list", NESTED_BODY)
    assert len(got) == 25, "the same page must not be counted 48 times"
    assert page.calls == 1 + fm.LIST_STALE_PAGES
    assert "Discovery is incomplete" in capsys.readouterr().out


class _OneTiedPage:
    """Page 2 repeats page 1 (an unstable sort), then page 3 is new."""

    def __init__(self):
        self.pages = [
            [{"id": 999950 + i} for i in range(25)],
            [{"id": 999950 + i} for i in range(25)],
            [{"id": 999980 + i} for i in range(10)],
        ]
        self.calls = 0

    def evaluate(self, _js, _args):
        page = self.pages[min(self.calls, len(self.pages) - 1)]
        self.calls += 1
        return {"data": page, "recordsTotal": 60}


def test_list_paging_survives_one_repeated_page():
    got = fm._paginate_list_api(_OneTiedPage(), "https://example.invalid/list", NESTED_BODY)
    assert len(got) == 35, "one repeated page must not end discovery"


class _ShuffledWalks:
    """Walk 1 sees A, A, B (C hidden by the unstable sort); walk 2 sees A, C, B."""

    def __init__(self):
        a = [{"id": 999700 + i} for i in range(25)]
        b = [{"id": 999750 + i} for i in range(25)]
        c = [{"id": 999800 + i} for i in range(25)]
        self.sequence = [a, a, b, a, c, b]
        self.calls = 0

    def evaluate(self, _js, _args):
        page = self.sequence[min(self.calls, len(self.sequence) - 1)]
        self.calls += 1
        return {"data": page, "recordsTotal": 75}


def test_list_is_walked_again_until_nothing_new(capsys):
    got = fm._paginate_list_api(_ShuffledWalks(), "https://example.invalid/list", NESTED_BODY)
    assert len(got) == 75, "a second pass must recover rows the first walk never saw"
    assert "NOTE" not in capsys.readouterr().out


def test_row_key_uses_whole_row_when_told_to():
    a = {"RoundId": 1, "Rank": 1}
    b = {"RoundId": 1, "Rank": 2}
    assert row_key(a, keys=()) != row_key(b, keys=())


# ── list rows ─────────────────────────────────────────────────────────────────

def _camel_row(tid, days_ago, players=50, fmt="Standard", status="Ended"):
    start = (datetime.now() - timedelta(days=days_ago)).strftime("%Y-%m-%dT%H:%M:%SZ")
    return {"id": tid, "name": f"Placeholder Event {tid}", "startDate": start,
            "formatString": fmt, "status": status, "enrolledPlayerCount": players}


def _extract(rows, cutoff_days=30):
    cutoff = datetime.now() - timedelta(days=cutoff_days)
    undated = []
    found, _ = fm._extract_from_api([{"url": "x", "data": {"data": rows}}],
                                    None, cutoff, [], set(), undated=undated)
    return found, undated


def test_camelcase_rows_are_dated_and_admitted():
    found, undated = _extract([_camel_row(999901, 3)])
    assert undated == []
    assert [f[0] for f in found] == ["999901"]
    assert found[0][1] == "Placeholder Event 999901"


def test_camelcase_player_count_gates_small_events():
    found, _ = _extract([_camel_row(999902, 3, players=12)])
    assert found == []


def test_camelcase_format_gates_other_formats():
    found, _ = _extract([_camel_row(999903, 3, fmt="Modern")])
    assert found == []


def test_row_with_no_date_still_fails_closed():
    row = _camel_row(999904, 3)
    del row["startDate"]
    found, undated = _extract([row])
    assert found == [] and undated == [("999904", "Placeholder Event 999904")]


# ── event names ───────────────────────────────────────────────────────────────

def test_og_title_beats_description_headings():
    name = pick_event_name("999905", "Placeholder RCQ - Saturday",
                           "Placeholder RCQ - Saturday | Melee",
                           ["How it works", "Registration"])
    assert name == "Placeholder RCQ - Saturday"


def test_description_headings_are_never_names():
    for heading in ("How it works", "SCG CON Constructed Magic Side Event Structure",
                    "Decklists", "Prizes"):
        assert pick_event_name("999906", "", "", [heading]) == "Tournament 999906", heading


def test_document_title_used_when_og_title_missing():
    assert pick_event_name("999907", "", "Placeholder Open | Melee", []) == "Placeholder Open"


# ── standings rounds ──────────────────────────────────────────────────────────

STANDINGS_BODY = ("draw=4&order%5B0%5D%5Bdir%5D=asc&start=0&length=25"
                  "&search%5Bvalue%5D=&search%5Bregex%5D=false&roundId=999448")


def test_standings_body_is_rewritten_per_round():
    from mtg_data.ingest.melee_scraper import with_round_id
    out = with_round_id(STANDINGS_BODY, 999431)
    assert out.endswith("&roundId=999431")
    assert "999448" not in out


def test_standings_body_without_round_id_is_refused():
    from mtg_data.ingest.melee_scraper import with_round_id
    assert with_round_id("draw=1&start=0&length=25", 999431) is None


def test_round_ids_come_from_request_bodies():
    from mtg_data.ingest.melee_scraper import _round_ids_from_requests
    log = [("https://melee.gg/Match/GetRoundMatches/999447", "draw=1&start=0"),
           ("https://melee.gg/Standing/GetRoundStandings", STANDINGS_BODY)]
    assert _round_ids_from_requests(log) == [999448]


# ── validator ─────────────────────────────────────────────────────────────────

def test_heading_name_is_flagged_not_quarantined():
    rec = ve.validate_event("999908", "How it works", [], {}, None, set())
    assert rec["verdict"] != "off-format"
    assert rec.get("name_is_heading") is True
