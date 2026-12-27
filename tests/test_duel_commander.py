"""
Duel Commander ingest: the mtgtop8 commander meta list, the command zone in a
decklist export, mtgtop8 event standings, and MTGO's embedded event JSON.

All fixtures are static strings with obviously-fake names, no network. The
markup mirrors what mtgtop8 and mtgo.com served on 2026-11-15.
"""
import json
import sys
from datetime import datetime

import pytest

from mtg_data.ingest import build_mtgtop8_baseline as b
from mtg_data.ingest import fetch_mtgo_json as mj
from mtg_data.ingest import fetch_mtgtop8_events as me

# /cEDH_decks returns rows like this; share is per-mille, and a name can carry
# an HTML entity.
COMMANDER_META = """
<div class=S14 align=center style="margin:10px;">40 decks</div>
<div class=hover_tr><div style="display:flex;">
  <div class=S14><a href=archetype?a=9001&meta=130&f=EDH&color_id=&show=pop>Placeholder A&#039;s Heart</a></div>
  <div class=S14 align=center>750 <span class=O14>&permil;</span></div>
</div></div>
<div class=hover_tr><div style="display:flex;">
  <div class=S14><a href=archetype?a=9002&amp;meta=130&amp;f=EDH&color_id=&show=pop>Placeholder B</a></div>
  <div class=S14 align=center>250 <span class=O14>&permil;</span></div>
</div></div>
"""

COMMANDER_EXPORT = """\
1 Placeholder Land
1 Placeholder Spell
1 Placeholder Dfc/Back Face
Sideboard
1 Placeholder Commander
1 Placeholder Partner
"""

# One deck row from an mtgtop8 event page.
EVENT_PAGE = """
<div style="margin-bottom:5px;">120 players - 31/10/26</div>
<div class=hover_tr style="padding:3px 0px 3px 0px;" align=left>
  <div style="display:flex;align-items:center;">
    <div style="width:42px;" align=center class=S14>33-64</div>
    <div style="width:80px;height:40px;background:black;"><a href=?e=1&d=777001&f=EDH><img src=/metas_thumbs/blank.jpg></a></div>
    <div style="flex:1;">
      <div class=S14 style="width:100%;padding-left:4px;margin-bottom:4px;"><a href=?e=1&d=777001&f=EDH>Placeholder A &amp; Placeholder B</a> </div>
      <div style="margin-right:10px;" align=right class=G11><a class=player href=search?player=Test+Player>Test Player</a></div>
    </div>
  </div>
</div>
"""


def _card(name, side):
    return {"qty": "1", "sideboard": "true" if side else "false",
            "card_attributes": {"card_name": name}}


def _mtgo_page(data):
    return "<script>\nwindow.MTGO.decklists.data = " + json.dumps(data) + ";\n</script>"


LEAGUE = {
    "name": "Duel Commander League", "publish_date": "2026-11-10",
    "decklists": [{"loginid": "1", "player": "test-pilot", "wins": "5",
                   "main_deck": [_card("Placeholder Land", False)] * 2,
                   "sideboard_deck": [_card("Placeholder Partner", True),
                                      _card("Placeholder Commander", True)]}],
}

# Challenges have no publish_date or name; rank and W-L come keyed by loginid.
CHALLENGE = {
    "description": "Duel Commander Challenge 16", "starttime": "2026-08-31 15:00:00.0",
    "player_count": {"players": "2"},
    "decklists": [
        {"loginid": "10", "player": "second-pilot", "main_deck": [], "sideboard_deck": [_card("Placeholder B", True)]},
        {"loginid": "20", "player": "first-pilot", "main_deck": [], "sideboard_deck": [_card("Placeholder A", True)]},
    ],
    "standings": [{"loginid": "10", "rank": "2"}, {"loginid": "20", "rank": "1"}],
    "final_rank": [{"loginid": "20", "rank": "1"}],
    "winloss": [{"loginid": "10", "wins": "3", "losses": "2"}, {"loginid": "20", "wins": "5", "losses": "0"}],
}


def test_duel_commander_is_a_known_format():
    assert b.FORMAT_CODES["Duel Commander"] == "EDH"
    assert b.FORMAT_META["Duel Commander"] == "130"
    assert "EDH" in b.COMMANDER_CODES


def test_commander_meta_reads_per_mille_as_percent_and_unescapes():
    sample, arch = b.parse_commander_metagame(COMMANDER_META)
    assert sample == 40
    assert [a["name"] for a in arch] == ["Placeholder A's Heart", "Placeholder B"]
    assert [a["share_pct"] for a in arch] == [75.0, 25.0]
    assert sum(a["share_pct"] for a in arch) == 100.0


def test_the_60_card_parser_still_finds_nothing_on_a_commander_page():
    # Why the commander branch exists: parse_metagame wants "NN %".
    assert b.parse_metagame(COMMANDER_META)[1] == []


def test_command_zone_is_kept_only_when_asked():
    plain = b.parse_decklist(COMMANDER_EXPORT)
    assert "commanders" not in plain
    assert "Placeholder Commander" not in plain["mainboard"]
    cz = b.parse_decklist(COMMANDER_EXPORT, keep_commanders=True)
    assert cz["commanders"] == ["Placeholder Commander", "Placeholder Partner"]
    assert cz["mainboard"] == {"Placeholder Land": 1, "Placeholder Spell": 1, "Placeholder Dfc": 1}


def test_mtgtop8_event_rows_carry_rank_player_and_label():
    players, decks = me.parse_event(EVENT_PAGE)
    assert players == 120
    assert decks == [{"rank": "33-64", "d_id": "777001",
                      "label": "Placeholder A & Placeholder B", "player": "Test Player"}]


def test_mtgtop8_dates_are_day_first():
    assert me.parse_date("05/09/26") == datetime(2026, 9, 5)
    assert me.parse_date("not a date") is None


def test_mtgo_league_names_the_deck_by_its_command_zone():
    ev = mj.parse_event("https://www.mtgo.com/decklist/x-2026-11-1011217", _mtgo_page(LEAGUE), True)
    assert ev["event_type"] == "5-0" and ev["date"] == "2026-11-10"
    d = ev["decks"][0]
    assert d["deck"] == "Placeholder Commander + Placeholder Partner"
    assert d["mainboard"] == {"Placeholder Land": 2}
    assert d["wins"] == 5


def test_mtgo_challenge_takes_name_date_rank_and_record_from_its_own_keys():
    ev = mj.parse_event("https://www.mtgo.com/decklist/x-2026-08-3112853213", _mtgo_page(CHALLENGE), True)
    assert ev["name"] == "Duel Commander Challenge 16"
    assert ev["date"] == "2026-08-31"
    assert ev["event_type"] == "challenge" and ev["players"] == 2
    assert [(d["place"], d["player"], d["wins"], d["losses"]) for d in ev["decks"]] == [
        ("1", "first-pilot", 5, 0), ("2", "second-pilot", 3, 2)]


def test_a_page_without_embedded_data_is_none_not_an_empty_event():
    assert mj.parse_event("u", "<html>throttled</html>", True) is None
    assert mj.parse_event("u", None, True) is None


def test_month_range_crosses_the_year():
    assert list(mj.month_range(datetime(2026, 11, 20), datetime(2027, 2, 1))) == [
        (2026, 11), (2026, 12), (2027, 1), (2027, 2)]


def test_card_pool_asks_scryfall_for_the_duel_legality_key():
    from mtg_data.ingest import build_card_pool as cp
    assert cp.scryfall_key("Duel Commander") == "duel"
    assert cp.scryfall_key("Standard") == "standard"


# ── ban list ──────────────────────────────────────────────────────────────────
from mtg_data.core import era as _era
from mtg_data.quality import check_dc_banlist as bl

BANLIST_PAGE = """
<p id="update-info"><strong>Last Updated:</strong> July 27, 2026</p>
<section><div class="ban-grid" id="banned-companions" role="list">
  <div class="ban-item banned" role="listitem" data-card-name="Placeholder Companion"></div>
</div></section>
<section><div class="ban-grid" id="banned-commanders" role="list">
  <div class="ban-item banned commander-restricted" role="listitem" data-card-name="Placeholder Leader // Back Face"></div>
</div></section>
<section><div class="ban-grid" id="banned-cards" role="list">
  <div class="ban-item banned" role="listitem" data-card-name="Placeholder Rock"></div>
  <div class="ban-item banned" role="listitem" data-card-name="Placeholder &amp; Co"></div>
</div></section>
<section><div class="ban-grid" id="unbanned-cards" role="list">
  <div class="ban-item unbanned" role="listitem" data-card-name="Placeholder Returns"></div>
</div></section>
<section><div class="ban-grid" id="offensive-cards" role="list">
  <div class="ban-item banned" role="listitem" data-card-name="Placeholder Offensive"></div>
</div></section>
"""

ENTRY = {"banned": ["Placeholder Rock", "Placeholder & Co", "Placeholder Offensive"],
         "banned_as_commander": ["Placeholder Leader // Back Face"],
         "banned_as_companion": ["Placeholder Companion"]}


def test_banlist_page_parses_every_grid_and_the_date():
    site = bl.parse_banlist(BANLIST_PAGE)
    assert site["last_updated"] == "July 27, 2026"
    assert site["banned-cards"] == ["Placeholder Rock", "Placeholder & Co"]
    assert site["banned-commanders"] == ["Placeholder Leader // Back Face"]
    assert site["unbanned-cards"] == ["Placeholder Returns"]


def test_matching_list_has_no_diffs_and_a_moved_one_names_the_card():
    site = bl.parse_banlist(BANLIST_PAGE)
    assert bl.compare(site, ENTRY) == []
    moved = dict(ENTRY, banned_as_commander=[])
    assert bl.compare(site, moved) == [
        ("banned_as_commander", ["Placeholder Leader // Back Face"], [])]


def test_audit_flags_a_deck_ban_and_a_commander_ban_but_not_a_commander_ban_in_the_99(tmp_path):
    events = [{"name": "Test Event", "date": "2026-11-01", "decks": [
        {"player": "a", "commanders": ["Placeholder Leader"], "mainboard": {"Placeholder Land": 1}},
        {"player": "b", "commanders": ["Placeholder Other"], "mainboard": {"Placeholder Rock": 1}},
        {"player": "c", "commanders": ["Placeholder Other"], "mainboard": {"Placeholder Leader": 1}},
    ]}]
    (tmp_path / "mtgtop8_duel-commander_events.json").write_text(json.dumps(events))
    hits, n, stores, unreadable = bl.audit_decks(str(tmp_path), ENTRY)
    assert n == 3 and len(stores) == 1 and not unreadable
    assert [(h[3], h[4]) for h in hits] == [
        ("a", ["placeholder leader (as commander)"]), ("b", ["placeholder rock"])]


def test_bans_json_carries_the_full_duel_commander_list():
    entry = bl.config_entry()
    assert entry is not None and entry["format"] == "Duel Commander"
    # The page's own footer on 2026-12-23: 79 in deck, 26 as commander. Plus 7 for content.
    assert entry["effective"] == "2026-11-30"
    assert len(entry["banned"]) == 86
    assert len(entry["banned_as_commander"]) == 26
    # A banned-as-commander card is legal in the 99, so it must never sit in
    # "banned", which every validator reads as banned outright.
    assert not ({c.lower() for c in entry["banned_as_commander"]}
                & {c.lower() for c in entry["banned"]})


def test_duel_commander_bans_dont_leak_into_other_formats():
    assert all(a.get("format") != "Duel Commander" for _, a in _era.load_bans("Standard"))


# ── workspace scripts ─────────────────────────────────────────────────────────
import setup_workspace as sw


def _runners(tmp_path, fmt):
    d = tmp_path / fmt
    d.mkdir()
    sw.write_runners(str(d), str(d / "scrapes"), str(d / "insights"), fmt,
                     py="python", mtg="mtg.py")
    return (d / "scrape.bat").read_bytes(), (d / "scrape.sh").read_text()


def test_runner_quotes_a_format_with_a_space(tmp_path):
    bat, sh = _runners(tmp_path, "Duel Commander")
    assert b'--format "Duel Commander"' in bat and "--format Duel " not in bat.decode()
    assert '--format "Duel Commander"' in sh


def test_duel_commander_runner_runs_its_own_steps_in_order(tmp_path):
    bat, sh = _runners(tmp_path, "Duel Commander")
    order = [c for c, *_ in sw.FORMAT_STEPS["Duel Commander"]]
    text = bat.decode()
    assert [text.index(f" {c} ") for c in order] == sorted(text.index(f" {c} ") for c in order)
    assert 'check-dc-banlist --format "Duel Commander" --audit || true' in sh
    assert "fetch-mtgo " not in text  # the Playwright fetcher is Standard's


def test_standard_runner_is_unchanged_in_substance(tmp_path):
    bat, _ = _runners(tmp_path, "Standard")
    text = bat.decode()
    assert 'fetch-melee --format "Standard" %*' in text
    assert 'fetch-mtgo --format "Standard" %*' in text


def test_generated_bat_is_strictly_ascii(tmp_path):
    for fmt in ("Standard", "Duel Commander"):
        bat, _ = _runners(tmp_path, fmt)
        assert not [b for b in bat if b > 127], fmt


def test_duel_commander_config_opens_a_three_month_window(tmp_path):
    sw.write_format_config(str(tmp_path), "Duel Commander")
    cfg = json.loads((tmp_path / "mtg_config.json").read_text())
    assert cfg["weeks_window"] == 13 and cfg["mtgo_max_events"] >= 100


# ── run notes ─────────────────────────────────────────────────────────────────
from mtg_data.ingest.run_notes import append_run_note


def test_run_note_gets_a_header_once_and_an_entry_per_run(tmp_path):
    p = tmp_path / "log.md"
    for day in (1, 2):
        append_run_note(str(p), title="Test log", intro="Intro line.", fmt="Duel Commander",
                        run_date=datetime(2026, 11, day, 9, 0),
                        events=[{"date": "2026-10-31"}, {"date": "2026-11-01"}],
                        decks=[("Placeholder A", 2), ("Placeholder B", 1)])
    text = p.read_text()
    assert text.count("author: claude") == 1 and "tags: [mtg, duel-commander, decklists]" in text
    assert text.count("- New deck entries: 3") == 2
    assert "## 2026-11-02 09:00" in text and "- Event dates: 2026-10-31 to 2026-11-01" in text


def test_new_commands_resolve_folders_through_paths_not_their_own_location():
    # fetch-mtgo-json shipped in the 2.1.0 draft with a fallback to its own
    # folder, so a run without MTG_DATA_DIR wrote JSON into src/mtg_data/ingest.
    import inspect

    from mtg_data.ingest import fetch_mtgo_json, fetch_mtgtop8_events
    from mtg_data.quality import check_dc_banlist
    for mod in (fetch_mtgo_json, fetch_mtgtop8_events, check_dc_banlist):
        src = inspect.getsource(mod)
        assert "dirname(os.path.abspath(__file__))" not in src, mod.__name__
        assert "resolve_data_dir" in src, mod.__name__


# ---------------------------------------------------------------- fetch-mtgo: the plain fetch first, a browser last


def _fetch_mtgo(monkeypatch, tmp_path, answer, *argv):
    """Run fetch-mtgo with the plain fetcher answering `answer`. Returns the argument lists it was called with."""
    from mtg_data.ingest import fetch_mtgo

    calls = []

    def plain():
        calls.append(list(sys.argv))
        if isinstance(answer, str):
            sys.exit(answer)
        return answer

    monkeypatch.setattr(mj, "main", plain)
    monkeypatch.setattr(fetch_mtgo, "sync_playwright", None)  # nothing here may open a browser
    monkeypatch.setenv("MTG_DATA_DIR", str(tmp_path))
    monkeypatch.setattr(sys, "argv", ["fetch-mtgo", *argv])
    fetch_mtgo.main()
    return calls


def test_fetch_mtgo_needs_no_browser_when_the_plain_fetch_answers(monkeypatch, tmp_path):
    calls = _fetch_mtgo(monkeypatch, tmp_path, 0, "--format", "Standard", "--since", "2026-12-01")
    assert calls == [["fetch-mtgo-json", "--format", "Standard", "--since", "2026-12-01"]]


def test_fetch_mtgo_turns_to_the_browser_when_the_plain_fetch_has_nothing(monkeypatch, tmp_path, capsys):
    with pytest.raises(SystemExit, match="Playwright"):
        _fetch_mtgo(monkeypatch, tmp_path, "Nothing listed.", "--format", "Standard")
    assert "in a browser" in capsys.readouterr().out


def test_a_commander_format_never_reaches_the_browser_fetcher(monkeypatch, tmp_path, capsys):
    """It can't read the command zone and prunes the store to a window: run on Duel Commander on 2026-12-23 it
    dropped 30 leagues and both Challenges from the store."""
    with pytest.raises(SystemExit) as stop:
        _fetch_mtgo(monkeypatch, tmp_path, 1, "--format", "Duel Commander")
    assert stop.value.code == 1 and "browser" not in capsys.readouterr().out


def test_how_far_back_the_plain_fetch_reads(monkeypatch, tmp_path):
    today = datetime(2026, 12, 23)
    era = {"start_str": "2026-11-10"}
    monkeypatch.setattr(mj.mtg_era, "resolve_era", lambda fmt: era)
    assert mj.default_since("Standard", "standard", str(tmp_path), today) == "2026-11-10"
    era["start_str"] = "2026-08-01"
    assert mj.default_since("Standard", "standard", str(tmp_path), today) == "2026-11-08"  # 45 days
    assert mj.default_since("Duel Commander", "duel-commander", str(tmp_path), today) == "2026-09-23"  # 13 weeks


def test_the_deck_log_is_only_ever_added_to(tmp_path):
    log = tmp_path / "mtgo_deck_log.csv"
    log.write_text("date,event,event_type,place,deck_name,player,url\n2026-08-16,Old,challenge,1,Unknown,ANNA,m/1#deck_Anna\n",
                   encoding="utf-8")  # fmt: skip
    deck = dict(place="1", deck="Unknown", player="Ben", wins=5, url="m/2#deck_Ben")
    seen = dict(deck, url="m/1#deck_ANNA")
    event = dict(date="2026-12-01", name="New", event_type="5-0", decks=[deck, seen])
    mj.append_log(str(log), [event])
    mj.append_log(str(log), [event])
    rows = log.read_text(encoding="utf-8").splitlines()
    assert len(rows) == 3 and rows[1].startswith("2026-08-16,Old") and rows[2].endswith("Ben,5,m/2#deck_Ben")


def test_an_era_says_what_changed_and_not_the_whole_list():
    from mtg_data.core.era import what_changed

    full = dict(banned=[f"Card {i}" for i in range(80)], changes=dict(unbanned=["A"], unbanned_as_commander=["B"]))
    assert what_changed(full) == "unbanned A; unbanned as commander B"
    assert what_changed(dict(banned=["A", "B", "C"], unbanned=["D"])) == "banned A, B and C; unbanned D"
    assert what_changed({}) == "no card changes listed"


# ------------------------------------------------------------------------------ what an MTGO page says beyond its lists


def _event_page(decks=True):
    card = dict(qty="4", card_attributes=dict(card_name="Card"))
    page = dict(
        description="Placeholder Challenge 32",
        starttime="2026-12-01 10:00:00.0",
        player_count=dict(players="3"),
        winloss=[dict(loginid="1", wins="5", losses="1"), dict(loginid="2", wins="2", losses="3"), dict(loginid="3", wins="0", losses="3")],
        final_rank=[dict(loginid="1", rank="1"), dict(loginid="2", rank="2"), dict(loginid="3", rank="3")],
        brackets=[dict(index=0, matches=[dict(players=[dict(player="Ben", wins=1, winner=False), dict(player="Ann", wins=2, winner=True)]),
                                         dict(players=[dict(player="Cat", winner=False), dict(player="Dee", winner=False)])])],
    )  # fmt: skip
    if decks:
        page["decklists"] = [dict(loginid=i, player=p, main_deck=[card], sideboard_deck=[]) for i, p in (("1", "Ann"), ("2", "Ben"), ("3", "Cat"))]  # fmt: skip
    return "<script>window.MTGO.decklists.data = " + json.dumps(page) + ";</script>"


def test_an_mtgo_page_gives_records_the_field_size_and_the_bracket():
    ev = mj.parse_event("https://www.mtgo.com/decklist/x-2026-12-0112", _event_page(), False)
    assert ev["players"] == 3 and [(d["player"], d["wins"], d["losses"]) for d in ev["decks"]] == [("Ann", 5, 1), ("Ben", 2, 3), ("Cat", 0, 3)]
    assert ev["bracket"] == [dict(winner="Ann", loser="Ben", games=[2, 1])]  # and a match nobody won isn't one


def test_a_page_with_no_decks_is_asked_again(monkeypatch):
    pages = [_event_page(decks=False), _event_page()]
    monkeypatch.setattr(mj, "get", lambda url, **kw: pages.pop(0))
    monkeypatch.setattr(mj.time, "sleep", lambda s: None)
    assert len(mj.read_event("u-2026-12-01", False)["decks"]) == 3 and not pages
    monkeypatch.setattr(mj, "get", lambda url, **kw: _event_page(decks=False))
    assert mj.read_event("u-2026-12-01", False) is None


def test_a_run_comes_back_to_the_pages_that_were_empty(tmp_path, monkeypatch, capsys):
    """mtgo.com builds a page when it's first asked for and may take minutes: ask for the rest, then come back."""
    asked = {}

    def get(url, **kw):
        asked[url] = asked.get(url, 0) + 1
        return _event_page(decks="slow" not in url or asked[url] > 4) if "never" not in url else None

    events = [dict(url=f"https://x/{n}-2026-12-01", date="2026-12-01") for n in ("fast", "slow", "never")]
    monkeypatch.setattr(mj, "get", get)
    monkeypatch.setattr(mj, "list_events", lambda *a, **kw: (events, []))
    monkeypatch.setattr(mj.time, "sleep", lambda s: None)
    monkeypatch.setenv("MTG_DATA_DIR", str(tmp_path))
    monkeypatch.setenv("MTG_OUTPUT_DIR", str(tmp_path / "out"))
    monkeypatch.setattr("sys.argv", ["mtg fetch-mtgo-json", "--format", "Standard", "--since", "2026-11-30"])
    assert mj.main() == 0
    kept = json.loads((tmp_path / "mtgo_challenge_latest.json").read_text(encoding="utf-8"))
    assert {e["url"] for e in kept} == {events[0]["url"], events[1]["url"]}
    assert "1 event(s) had no decks" in capsys.readouterr().out and asked[events[0]["url"]] == 1


def test_an_event_read_before_records_were_kept_is_read_again():
    assert not mj.complete(dict(event_type="challenge", decks=[1]))
    whole = dict(event_type="challenge", date="2026-12-01", decks=[1], bracket=[], players=43)
    assert mj.complete(whole) and not mj.complete(dict(whole, players=None))  # nobody's Swiss would count
    league = dict(event_type="5-0", date="2026-12-07", decks=[1])
    assert not mj.complete(league) and not mj.complete(dict(league, read="2026-12-08"))  # it may still be growing
    assert mj.complete(dict(league, read="2026-12-09")) and not mj.complete(dict(league, read="2026-12-09", decks=[]))


def test_a_store_that_cannot_be_read_is_never_written_over(tmp_path):
    from mtg_data.core import store

    path = tmp_path / "mtgo_challenge_latest.json"
    path.write_text("[{", encoding="utf-8")  # what a half-synced file looks like
    with pytest.raises(SystemExit, match="Nothing was written"):
        mj.merge(str(path), [dict(url="u", date="2026-12-01", decks=[])])
    assert path.read_text(encoding="utf-8") == "[{"
    assert store.read(str(tmp_path / "none.json"), []) == []
    store.write(str(tmp_path / "new" / "x.json"), {"é": 1})
    assert store.read(str(tmp_path / "new" / "x.json"), None) == {"é": 1} and not list(tmp_path.glob("new/*.part"))


def test_a_persons_rulings_survive_a_failed_read(tmp_path):
    from mtg_data.classify import apply_corrections as ac

    (tmp_path / ac.OVERRIDES_NAME).write_text("\x00\x00", encoding="utf-8")
    with pytest.raises(SystemExit):
        ac.load_overrides(str(tmp_path))
