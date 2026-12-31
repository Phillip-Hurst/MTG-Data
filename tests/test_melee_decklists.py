"""Reading decklists from melee.gg: a few at a time from one open page, on a PC and on the phone.

A page here is a stand-in that answers as melee.gg would for each list. test_android.py reads the same lists through a
real browser, as the phone's window does.
"""

import pytest

from mtg_data.classify import build_refs_from_melee as lists
from mtg_data.core import progress

FULL = {"mainboard": {"Island": 60}, "sideboard": {"Negate": 15}}


class Page:
    """melee.gg as the reader sees it. answer(url, ask) -> what that list's fetch came to; ask counts turns from 1."""

    def __init__(self, answer, opens=200):
        self.answer, self.opens, self.turns, self.shown, self.went = answer, opens, [], [], []

    def goto(self, url, **_how):
        self.went.append(url)
        return type("Response", (), {"status": self.opens})()

    def evaluate(self, code, arg):
        assert "DOMParser" in code and "fetch(url" in code, "the lists are asked for from inside the page"
        self.turns.append(arg)
        return [self.answer(url, len(self.turns)) for url in arg["urls"]]

    def show_progress(self, done, total, what):
        self.shown.append((done, total, what))


def _asked(n, prefix="id"):
    return {f"https://melee.gg/Decklist/View/{prefix}-{i}": dict(archetype="Red Deck", player=f"P{i}", tournament="7")
            for i in range(n)}  # fmt: skip


@pytest.fixture(autouse=True)
def quick(monkeypatch):
    monkeypatch.setattr(lists, "save_cache", lambda cache: None)
    monkeypatch.setattr(lists.time, "sleep", lambda s: None)
    monkeypatch.setattr(progress, "EVERY", 0)


def test_lists_come_a_turn_at_a_time_and_say_how_far_they_have_got(capsys):
    page, cache = Page(lambda url, turn: {"cards": FULL}), {}
    assert lists.scrape_new_urls(_asked(40), cache, page) == (40, 0, 0)
    assert [len(t["urls"]) for t in page.turns] == [16, 16, 8] and {t["atOnce"] for t in page.turns} == {lists.AT_ONCE}
    assert len(page.went) == 1, "one page opened, and every list asked for from it"
    assert all(not c["failed"] and c["mainboard"] == {"Island": 60} for c in cache.values())
    assert page.shown == [(0, 40, "Reading decklists"), (16, 40, "Reading decklists"), (32, 40, "Reading decklists"),
                          (40, 40, "Reading decklists")]  # fmt: skip
    said = [progress.read(x) for x in capsys.readouterr().out.splitlines() if progress.read(x)]
    assert said[0] == (0, 40, "Reading decklists") and said[-1] == (40, 40, "Reading decklists"), "for the Data page"


def test_a_list_melee_hasnt_got_is_put_down_for_good_and_one_it_didnt_answer_isnt(capsys):
    def answer(url, turn):
        n = int(url.rsplit("-", 1)[1])
        return [{"cards": FULL}, {"status": 404}, {"cards": {"mainboard": {}, "sideboard": {}}},
                {"error": "no answer"}, {"status": 429} if turn == 1 else {"cards": FULL}][n]  # fmt: skip

    asked, cache = _asked(5), {}
    assert lists.scrape_new_urls(asked, cache, Page(answer)) == (2, 2, 1)
    urls = list(asked)
    assert cache[urls[0]]["failed"] is False
    assert cache[urls[1]]["gone"] and cache[urls[2]]["gone"], "a 404 and a page with no list: private or deleted"
    assert urls[3] not in cache, "asked twice and never answered: it's asked for again next update, not written off"
    assert cache[urls[4]]["failed"] is False, "a 429 gets another go at the end of the run"
    assert "1 not answered: next time" in capsys.readouterr().out


def test_melee_turning_most_of_a_turn_away_slows_it_down_then_leaves_the_rest(capsys):
    page, cache = Page(lambda url, turn: {"status": 403}), {}
    assert lists.scrape_new_urls(_asked(20), cache, page) == (0, 0, 20)
    assert cache == {}, "nothing is put down as private because melee.gg was busy or suspicious"
    assert [t["atOnce"] for t in page.turns] == [lists.AT_ONCE] + [1] * len(lists.PATIENCE)
    assert "melee.gg stopped answering (403). 20 lists are left for the next update." in capsys.readouterr().out


def test_a_turn_that_comes_good_after_a_wait_keeps_what_came_the_first_time():
    def answer(url, turn):
        return {"cards": FULL} if turn > 1 or url.endswith("-0") else {"status": 429}

    page, cache = Page(answer), {}
    assert lists.scrape_new_urls(_asked(6), cache, page) == (6, 0, 0)
    assert len(page.turns[1]["urls"]) == 5, "the one that came isn't asked for twice"


def test_a_page_that_wont_open_reads_nothing_and_writes_nothing_off():
    page, cache = Page(lambda url, turn: pytest.fail("nothing asked"), opens=403), {}
    assert lists.scrape_new_urls(_asked(5), cache, page) == (0, 0, 5)
    assert cache == {} and len(page.went) == 3


def test_an_old_failure_gets_one_more_go_and_a_list_melee_said_was_gone_doesnt():
    import datetime as dt

    today = dt.date(2026, 12, 31)
    old = dict(failed=True, scraped_at="2026-11-01")
    assert lists.retry(old, today), "before 2026-12-31 a list melee.gg turned away was written off as private"
    assert not lists.retry(dict(old, scraped_at="2026-12-28"), today), "not every update"
    assert not lists.retry(dict(old, gone=True), today) and not lists.retry(dict(failed=False), today)
    url_map = _asked(2)
    a, b = url_map
    cache = {a: dict(old, archetype="Red Deck"), b: dict(old, gone=True, archetype="Red Deck")}
    assert list(lists.prioritize_urls(url_map, cache, 10)) == [a]


def test_a_progress_line_reads_back_and_the_log_gets_one_a_second(monkeypatch, capsys):
    monkeypatch.setattr(progress, "EVERY", 60)
    progress._last.clear()
    for i in range(5):
        progress.tell(i, 5, "Reading events")
    progress.tell(5, 5, "Reading events")
    lines = capsys.readouterr().out.splitlines()
    assert lines == ["[progress] 0/5 Reading events", "[progress] 5/5 Reading events"], "the first, then the last"
    assert progress.read(lines[1]) == (5, 5, "Reading events") and progress.read("Read 3 decklists.") is None
