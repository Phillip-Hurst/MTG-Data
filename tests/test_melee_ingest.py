"""melee.gg ingest: paging, finding events, and event names.

Each test pins a failure found on 2026-10-28, when a run that exited 0 had
discovered only the last 8 days of events, missed the Hartford Spotlight and
Arena Championship 13, and quarantined six Hartford RCQs as demo events.
Fixture ids are fake (9999xx) and names are placeholders where they can be.
"""

import base64
import json
from datetime import datetime

import pytest

from mtg_data.core import events
from mtg_data.ingest import melee_scraper
from mtg_data.ingest import melee_search as ms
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


def test_row_key_uses_whole_row_when_told_to():
    a = {"RoundId": 1, "Rank": 1}
    b = {"RoundId": 1, "Rank": 2}
    assert row_key(a, keys=()) != row_key(b, keys=())


# ── discovery: the Find Events cards (4.0.0) ──────────────────────────────────

CARD = """Ended
11/21/2026 4:30 AM EST
Placeholder Cup
Placeholder Store
Free \u2022 1,047 Enrolled Players
Standard
Magic: The Gathering
Tabletop"""
CUT = datetime(2026, 11, 10)


def _card(tid=999901, text=CARD, **swap):
    for a, b in swap.values():
        text = text.replace(a, b)
    return ms.parse_card(f"https://melee.gg/Tournament/View/{tid}", text)


def _why(card, fmt="Standard"):
    return ms.admit(card, CUT, fmt, 30, today="2026-12-23")


def test_a_card_is_read_as_a_visitor_sees_it():
    c = _card()
    assert (c["id"], c["name"], c["date"], c["players"]) == ("999901", "Placeholder Cup", "2026-11-21", 1047)
    assert c["organizer"] == "Placeholder Store" and "Standard" in c["tags"] and _why(c) == ""


def test_an_event_with_no_readable_date_is_left_out_and_named():
    """The 2026-08-27 failure: undated rows walked past the window check and into the pool."""
    assert _why(_card(a=("11/21/2026 4:30 AM EST\n", ""))) == "undated"
    assert _why(_card(a=("11/21/2026", "99/99/2026"))) == "undated"


def test_events_outside_the_window_unfinished_small_or_of_another_format_stay_out():
    assert _why(_card(a=("11/21/2026", "11/09/2026"))) == "before the window"
    assert _why(_card(a=("11/21/2026", "11/10/2026"))) == ""
    assert _why(_card(a=("11/21/2026", "12/24/2026"))) == "not finished"
    assert _why(_card(a=("Ended", "In Progress"))) == "not finished"
    assert _why(_card(a=("1,047", "12"))) == "too small"
    assert _why(_card(a=("Standard", "Modern"))) == "another format"  # the game tag alone let a Modern event in once
    assert _why(_card(a=("\nStandard\nMagic: The Gathering\nTabletop", ""))) == ""  # untagged: the validator judges it


def test_the_search_address_carries_its_filters():
    q = ms.search_url("Duel Commander").split("?q=")[1]
    got = json.loads(base64.urlsafe_b64decode(q + "=" * (-len(q) % 4)))
    assert got["formats"] == ["Duel Commander"] and got["filters"] == ["Past"] and got["game"] == "MagicTheGathering"


class _SearchPage:
    """The search page as walk() uses it: pages of cards behind a Show more link."""

    def __init__(self, pages, status=200):
        self.pages, self.shown, self.status = pages, 1, status

    def goto(self, url, **_kw):
        return type("R", (), {"status": self.status})()

    def wait_for_selector(self, _sel, timeout=0, state=None):
        if not self.pages:
            raise TimeoutError

    def eval_on_selector_all(self, _sel, _js):
        return [c for p in self.pages[: self.shown] for c in p]

    def wait_for_function(self, _js, arg=None, timeout=0):
        pass

    def locator(self, sel):
        page = self

        class L:
            first = property(lambda s: s)

            def count(s):
                return sum(map(len, page.pages[: page.shown])) if sel == ms.CARD else int(page.shown < len(page.pages))

            def is_visible(s):
                return sel != ms.COOKIES  # no notice up

            def click(s):
                page.shown += 1

        return L()


def _pages(dates):
    url = "https://melee.gg/Tournament/View/{}"
    return [[(url.format(1000 + i), CARD.replace("11/21/2026", d))] for i, d in enumerate(dates)]


def test_the_walk_goes_past_an_old_event_because_the_list_isnt_in_order(monkeypatch):
    monkeypatch.setattr(ms, "PAUSE", 0)
    page = _SearchPage(_pages(["12/20/2026", "09/10/2026", "12/13/2026"] + ["10/01/2026"] * 30))
    seen = ms.walk(page, "Standard", CUT, log=lambda m: None)
    assert "1002" in seen, "an in-window event behind an old one was missed"
    assert len(seen) == 3 + ms.PAGES_PAST, "and the walk stops once a run of pages holds nothing newer"


def test_a_list_that_stops_partway_isnt_the_last_page(monkeypatch, tmp_path):
    """On 2026-12-31 a phone read 24 of 184 events, found none, and said melee.gg was fine."""
    from mtg_data.ingest import fetch_melee as fm

    class Stuck(_SearchPage):
        def wait_for_function(self, _js, arg=None, timeout=0):
            if self.shown > 2:
                self.shown = 2  # the link was pressed, nothing came, and it's still there
                raise TimeoutError

    monkeypatch.setattr(ms, "PAUSE", 0)
    days = ["12/20/2026", "12/13/2026", "12/06/2026"]
    with pytest.raises(ms.SearchStalled, match="stopped after 2 events") as stop:
        ms.walk(Stuck(_pages(days)), "Standard", CUT, log=lambda m: None)
    assert set(stop.value.seen) == {"1000", "1001"}
    whole = ms.walk(_SearchPage(_pages(days)), "Standard", CUT, log=lambda m: None)
    assert len(whole) == 3, "the link goes: that's all of it"
    monkeypatch.setattr(fm, "resolve_data_dir", lambda *a: str(tmp_path))
    with pytest.raises(ms.SearchStalled):
        fm.find_tournaments(Stuck(_pages(days)), CUT)
    assert set(events.load(str(tmp_path), "Standard")) == {"1000", "1001"}, "what it did give is kept"


def test_a_page_with_no_cards_is_a_broken_scrape_and_says_so():
    """melee retired its old address in late November 2026: eight runs found 0 events before anyone looked."""
    with pytest.raises(ms.SearchChanged, match="400"):
        ms.walk(_SearchPage(_pages(["12/20/2026"]), status=400), "Standard", CUT, log=lambda m: None)
    with pytest.raises(ms.SearchChanged, match="no event cards"):
        ms.walk(_SearchPage([]), "Standard", CUT, log=lambda m: None)


def test_the_event_index_keeps_what_a_later_run_doesnt_see(tmp_path):
    events.record(str(tmp_path), "Standard", {"1": {"name": "A", "date": "2026-11-21", "players": 40}})
    events.record(str(tmp_path), "Standard", {"1": {"name": "A Cup", "date": None}, "2": {"name": "B"}})
    got = events.load(str(tmp_path), "Standard")
    assert got["1"] == {"name": "A Cup", "date": "2026-11-21", "players": 40} and "2" in got


def test_a_failed_fetch_is_remembered_beside_the_data(tmp_path):
    events.note_status(str(tmp_path), "melee.gg", True, "3 event(s) found", 3)
    good = events.load_status(str(tmp_path))["melee.gg"]["last_ok"]
    events.note_status(str(tmp_path), "melee.gg", False, "melee.gg answered 400")
    now = events.load_status(str(tmp_path))["melee.gg"]
    assert not now["ok"] and now["last_ok"] == good and "400" in now["detail"]


def test_the_event_page_gives_its_date_and_size():
    text = "11/21/2026 4:30 AM EST\nPlaceholder Cup\nFormat: Standard | Ended | 47 of 48 Enrolled Players\n"
    assert melee_scraper.page_facts(text) == {"date": "2026-11-21", "players": 47}
    assert melee_scraper.page_facts("nothing here") == {}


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


def test_an_event_already_read_to_the_end_is_not_scraped_again(tmp_path):
    import os
    from datetime import datetime

    pytest.importorskip("playwright")
    from mtg_data.ingest.fetch_melee import on_file

    def scraped(tid, when, suffix=""):
        f = tmp_path / f"melee_standard_{tid}_pairings{suffix}.csv"
        f.write_text("x", encoding="utf-8")
        os.utime(f, (datetime.fromisoformat(when).timestamp(),) * 2)

    scraped("1", "2026-12-20T10:00")
    scraped("2", "2026-12-13T10:00")  # the second day of a two-day event
    scraped("3", "2026-12-20T10:00", ".quarantined")
    events = [(t, "Placeholder Open", "2026-12-12") for t in ("1", "2", "3", "4")]
    assert on_file(str(tmp_path), "Standard", events) == {"1", "3"}
