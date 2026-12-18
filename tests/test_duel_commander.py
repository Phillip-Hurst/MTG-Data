"""
Duel Commander ingest: the mtgtop8 commander meta list, the command zone in a
decklist export, mtgtop8 event standings, and MTGO's embedded event JSON.

All fixtures are static strings with obviously-fake names, no network. The
markup mirrors what mtgtop8 and mtgo.com served on 2026-11-15.
"""
import json
from datetime import datetime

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
    assert d["wins"] == "5"


def test_mtgo_challenge_takes_name_date_rank_and_record_from_its_own_keys():
    ev = mj.parse_event("https://www.mtgo.com/decklist/x-2026-08-3112853213", _mtgo_page(CHALLENGE), True)
    assert ev["name"] == "Duel Commander Challenge 16"
    assert ev["date"] == "2026-08-31"
    assert ev["event_type"] == "challenge" and ev["players"] == "2"
    assert [(d["place"], d["player"], d["wins"], d["losses"]) for d in ev["decks"]] == [
        ("1", "first-pilot", "5", "0"), ("2", "second-pilot", "3", "2")]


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
    # The page's own footer on 2026-11-16: 80 in deck, 27 as commander. Plus 7 for content.
    assert len(entry["banned"]) == 87
    assert len(entry["banned_as_commander"]) == 27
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
