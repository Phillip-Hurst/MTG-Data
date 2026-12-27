"""Your Arena games: what's read from a log, what's kept, and the simulator set down in one of your turns.

The log is made here, message by message, in the shape Arena writes. The cards are test_mechanics_and_combos', whose rules the engine
knows. Nothing here reaches untapped.gg."""

import gzip
import json
import os
import threading
import urllib.error

import pytest
import test_mechanics_and_combos as base
import test_standard as std
from test_lab_data import home  # noqa: F401

from mtg_data.core import bin as bin_
from mtg_data.core import notes
from mtg_data.review import arena, untapped_log
from mtg_data.sim import engine, formats, lab_arena, side_by_side, standard_cards, strategy
from mtg_data.sim import matchup_lab as lab

ME, OTHER = 1, 2
NAMES = {1: "Island", 2: "Leaf Elf", 3: "Bolt Card", 4: "Unknown Relic", 5: "Mountain"}
TYPES = {1: [5], 2: [2], 3: [4], 4: [1], 5: [5]}
KIND = {1: "CardType_Land", 2: "CardType_Creature", 3: "CardType_Instant", 4: "CardType_Artifact", 5: "CardType_Land"}
CARDS = untapped_log.Cards([dict(grpid=g, titleId=g, types=TYPES[g], abilities=[], power="1", toughness="1") for g in NAMES], [dict(id=g, text=n) for g, n in NAMES.items()])
HAND, BOARD, GRAVE, LIB, STACK, HAND2, LIB2 = 31, 28, 33, 32, 27, 35, 36


class Log:
    """One match's upload log, written a change at a time."""

    def __init__(s):
        s.out, s.zones = [], {HAND: [], BOARD: [], GRAVE: [], LIB: [], STACK: [], HAND2: [], LIB2: []}
        s.objs, s.turn = {}, None
        s._raw({"matchGameRoomStateChangedEvent": {"gameRoomInfo": {"gameRoomConfig": {"reservedPlayers": [
            {"userId": "me", "systemSeatId": ME}, {"userId": "them", "systemSeatId": OTHER, "playerName": "Somebody Real"}]}}}})  # fmt: skip

    def _raw(s, obj):
        s.out.append(f"[UnityCrossThreadLogger]x\n{json.dumps(obj)}\n")

    def card(s, i, grp, zone, seat=ME, public=True, **more):
        s.zones[zone].append(i)
        if grp:
            s.objs[i] = dict(instanceId=i, grpId=grp, type="GameObjectType_Card", ownerSeatId=seat, controllerSeatId=seat, cardTypes=[KIND[grp]],
                             visibility="Visibility_Public" if public else "Visibility_Private", overlayGrpId=grp, **({"power": {"value": 1}, "toughness": {"value": 1}} if grp == 2 else {}), **more)  # fmt: skip
        return s

    def move(s, i, frm, to, how):
        s.zones[frm].remove(i)
        s.zones[to].append(i)
        return dict(affectedIds=[i], type=["AnnotationType_ZoneTransfer"], details=[dict(key="zone_src", valueInt32=[frm]), dict(key="zone_dest", valueInt32=[to]), dict(key="category", valueString=[how])])

    def send(s, *notes, game=None, turn=None, active=None, phase=None, life=None, results=None):
        owner = {HAND: ME, GRAVE: ME, LIB: ME, HAND2: OTHER, LIB2: OTHER}
        kind = {HAND: "Hand", BOARD: "Battlefield", GRAVE: "Graveyard", LIB: "Library", STACK: "Stack", HAND2: "Hand", LIB2: "Library"}
        gs = dict(zones=[dict(zoneId=z, type=f"ZoneType_{kind[z]}", objectInstanceIds=list(ids), **({"ownerSeatId": owner[z]} if z in owner else {})) for z, ids in s.zones.items()],
                  gameObjects=list(s.objs.values()), annotations=list(notes))  # fmt: skip
        info = {**({"gameNumber": game} if game else {}), **({"results": results} if results else {})}
        if info:
            gs["gameInfo"] = info
        if turn or phase:
            gs["turnInfo"] = {**({"turnNumber": turn, "activePlayer": active} if turn else {}), **({"phase": phase} if phase else {})}
        if life:
            gs["players"] = [dict(systemSeatNumber=k, lifeTotal=v) for k, v in life.items()]
        s._raw({"greToClientEvent": {"greToClientMessages": [dict(type="GREMessageType_GameStateMessage", gameStateMessage=gs)]}})
        return s

    def doc(s):
        deck = dict(mainDeck=[1] * 30 + [2] * 20 + [3] * 10, sideboard=[4])
        return dict(playerId="me", decks=[dict(game=1, deck=deck)], log="".join(s.out))


def _match(concede=False):
    """Two turns of mine: I play an Island and cast nothing, then draw and cast Leaf Elf off the second Island."""
    g = Log()
    for i, grp in ((100, 1), (101, 1), (102, 2), (103, 3)):
        g.card(i, grp, HAND, public=False)
    for i in range(110, 130):
        g.card(i, None, LIB)
        g.card(i + 100, None, LIB2, OTHER)
    g.card(190, None, HAND2, OTHER)
    g.send(game=1, life={ME: 20, OTHER: 20})
    g.send(turn=1, active=ME)
    g.send(phase="Phase_Main1", turn=1, active=ME)
    g.send(g.move(100, HAND, BOARD, "PlayLand"))
    g.send(turn=2, active=OTHER)
    g.send(g.move(210, LIB2, HAND2, "Draw"))
    g.send(life={ME: 17, OTHER: 20})
    g.send(turn=3, active=ME)
    note = g.move(110, LIB, HAND, "Draw")
    g.objs[110] = dict(instanceId=110, grpId=2, type="GameObjectType_Card", ownerSeatId=ME, controllerSeatId=ME, cardTypes=[KIND[2]], visibility="Visibility_Private", overlayGrpId=2)
    g.send(note)
    g.send(phase="Phase_Main1", turn=3, active=ME)
    g.send(g.move(101, HAND, BOARD, "PlayLand"))
    g.send(g.move(102, HAND, STACK, "CastSpell"))
    g.send(g.move(102, STACK, BOARD, "Resolve"))
    if not concede:
        g.send(turn=4, active=OTHER)
    g.send(results=[dict(scope="MatchScope_Game", winningTeamId=ME, reason="ResultReason_Concede")])
    return g.doc()


# ------------------------------------------------------------------------------------------------- reading a log


def test_a_log_becomes_plays_in_words_with_the_table_after_each():
    (g,) = arena.read(_match(), CARDS)
    assert [e["text"] for e in g["events"]] == ["Your turn 1", "You play Island", "Opponent's turn 1", "Opponent draws a card", "You lose 3 life", "Your turn 2",
                                                "You draw Leaf Elf", "You play Island", "You cast Leaf Elf", "Opponent's turn 2", "The opponent loses by conceding"]  # fmt: skip
    after = {e["text"]: e["state"] for e in g["events"]}
    assert after["You lose 3 life"]["us"]["life"] == 17 and after["Your turn 2"]["us"]["life"] == 17
    assert len(after["You play Island"]["us"]["lands"]) == 2 and after["Opponent's turn 2"]["us"]["board"][0]["face"] == "Leaf Elf"
    assert (g["result"], g["first"], g["main"]) == ("W", "us", {"Island": 30, "Leaf Elf": 20, "Bolt Card": 10})


def test_a_turn_keeps_the_position_it_was_chosen_from():
    turns = arena.read(_match(), CARDS)[0]["turns"]
    assert [(t["turn"], t["drew"], t["lands"], t["cast"]) for t in turns] == [(1, [], ["Island"], []), (2, ["Leaf Elf"], ["Island"], ["Leaf Elf"])]
    at = turns[1]["position"]  # after the draw, before the land
    assert sorted(c["face"] for c in at["us"]["hand"]) == ["Bolt Card", "Island", "Leaf Elf", "Leaf Elf"]
    assert (len(at["us"]["lands"]), at["us"]["turn"], at["them"]["turn"], at["us"]["life"]) == (1, 2, 1, 17)


def test_nobody_elses_name_and_no_card_that_wasnt_seen_is_kept():
    games = arena.read(_match(), CARDS)
    assert "Somebody Real" not in json.dumps(games)
    hand = games[0]["turns"][1]["position"]["them"]["hand"]
    assert len(hand) == 2 and all(c["face"] is None for c in hand)


@pytest.mark.parametrize("event,fmt", [("Ladder", "Standard"), ("Traditional_Ladder", "Standard"), ("Play", "Standard"), ("Traditional_Explorer_Ladder", "Pioneer"),
                                       ("Historic_Ladder", "Historic"), ("PremierDraft_FRA_20260929", None), ("DirectGameTournamentMode", "?")])  # fmt: skip
def test_which_format_an_event_is(event, fmt):
    assert arena.event_format(event) == fmt


# ------------------------------------------------------------------------------------------------- fetching and keeping

LINK = "https://mtga.untapped.gg/profile/11111111-2222-3333-4444-555555555555/ABCDEF0123456789"


def _row(sid, day, event="Ladder"):
    return dict(short_id=sid, match_start=1797000000000 + day * 86400000, event_name=event, friendly_deck_name="My Deck", winning_team_id=ME, friendly_team_id=ME, friendly_system_seat_id=ME)


@pytest.fixture
def untapped(home, monkeypatch):  # noqa: F811
    """untapped.gg, answered from here: what it's asked, and one match list and log for each set."""
    asked, web = [], {"NEW": [_row("matchnew1", 2), _row("draft1", 3, "QuickDraft_NEW")], "OLD": [_row("matchold1", 0), _row("historic1", 1, "Historic_Ladder")]}

    def _matches(user, player, code):
        asked.append(code)
        if isinstance(web.get(code), Exception):
            raise web[code]
        return web.get(code, [])

    def _get(url, **_k):
        asked.append(url.rsplit("/", 1)[-1])
        if web.get(asked[-1]):
            raise web[asked[-1]]
        return json.dumps(_match()).encode()

    monkeypatch.setattr(untapped_log, "fetch_matches", _matches)
    monkeypatch.setattr(untapped_log, "_get", _get)
    monkeypatch.setattr(untapped_log, "load_cards", lambda *_: CARDS)
    monkeypatch.setattr(arena, "PAUSE", 0)
    monkeypatch.setattr(arena.era, "load_sets", lambda: [dict(name=n, code=c, release_date=d) for n, c, d in (("Old", "OLD", "2026-08-01"), ("New", "NEW", "2026-11-01"), ("Older", "OLDER", "2026-05-01"), ("Next", "NEXT", "2099-01-01"))])
    return asked, web


def _fetch(**kw):
    return arena.get("Standard", pause=0, **kw)


def test_the_first_fetch_takes_two_sets_and_only_this_formats_matches(untapped):
    asked, _web = untapped
    arena.set_profile("Standard", LINK)
    assert _fetch() == dict(new=2, matches=2, skipped=[])
    assert asked == ["NEW", "OLD", "matchnew1", "matchold1"]  # the newest first, and neither the draft nor the Historic one
    assert [m["id"] for m in arena.index("Standard")["matches"]] == ["matchnew1", "matchold1"]
    assert arena.load("Standard", "matchnew1")[0]["turns"][1]["cast"] == ["Leaf Elf"]
    asked.clear()
    assert _fetch()["new"] == 0 and asked == ["NEW", "OLD"]  # nothing's downloaded twice


def test_a_set_untapped_wont_list_is_said_and_the_rest_still_comes(untapped):
    _asked, web = untapped
    web["OLD"] = urllib.error.HTTPError("u", 403, "no", {}, None)
    arena.set_profile("Standard", LINK)
    got = _fetch()
    assert got["new"] == 1 and got["skipped"] == ["untapped wouldn't list your OLD matches (403)."]
    assert "OLD" not in arena.index("Standard")["sets"]  # so it's asked about again
    web["NEW"] = web["OLD"]
    with pytest.raises(arena.NotDone, match="still here"):
        _fetch()
    assert len(arena.index("Standard")["matches"]) == 1


def test_stopping_keeps_what_came(untapped):
    arena.set_profile("Standard", LINK)
    stop = threading.Event()
    assert _fetch(stop=stop, progress=lambda done, total, what: stop.set() if what.startswith("My Deck") else None)["matches"] == 1
    assert _fetch()["matches"] == 2


def test_a_deleted_match_stays_away_until_its_put_back(untapped):
    arena.set_profile("Standard", LINK)
    _fetch()
    tag = arena.delete("Standard", "matchnew1")
    assert _fetch()["matches"] == 1
    with pytest.raises(arena.NotDone):
        arena.load("Standard", "matchnew1")
    arena.put_back("Standard", tag)
    assert [m["id"] for m in arena.index("Standard")["matches"]] == ["matchnew1", "matchold1"] and not arena.index("Standard")["out"]


def test_a_link_that_isnt_a_profile_and_a_format_arena_doesnt_have(untapped):
    with pytest.raises(arena.NotDone, match="profile link"):
        arena.set_profile("Standard", "https://mtga.untapped.gg/decks/abc")
    with pytest.raises(arena.NotDone, match="Paste"):
        _fetch()
    with pytest.raises(arena.NotDone, match="Duel Commander"):
        arena.get("Duel Commander")
    with pytest.raises(arena.NotDone):
        arena.load("Standard", "../../secrets")


# ------------------------------------------------------------------------------------------------- the simulator in your seat


@pytest.fixture
def cards():
    engine.set_db({**base.ATOMIC, **std.LANDS, **{n: a for n, a, _f in std.CARDS}})
    engine.set_forge({n: f for n, _a, f in std.CARDS})
    yield side_by_side._Names({n: n for n in (*base.ATOMIC, *std.LANDS, *(c[0] for c in std.CARDS))})
    engine.set_forge({})


def _side(turn, life=20, hand=(), lands=(), board=(), gy=(), library=30):
    return dict(life=life, turn=turn, hand=[dict(face=c) for c in hand], library=library, graveyard=[dict(face=c) for c in gy], exile=[],
                lands=[dict(face=c, ready=True) for c in lands], board=list(board), mana=len(lands), sources=len(lands))  # fmt: skip


def _perm(face, p=1, t=1, uid=1, **more):
    return {**dict(face=face, printed=None, token=False, types=["Creature"], creature=True, pw=False, p=p, t=t, base=[p, t], loyalty=None, tapped=False, sick=False, attacking=False,
                   counters={}, colors=[], subs=[], uid=uid, attached=None), **more}  # fmt: skip


def _place(cards, us, them, deck=("Island",) * 40, seed=1, **kw):
    theirs = dict(cards=["Island"] * 40, commander=None, ident="WUBRG", id=None, _ident="WUBRG")
    game, turn = dict(first="us"), dict(position=dict(active="us", us=us, them=them))
    return side_by_side.place(game, turn, list(deck), theirs, formats.profile("Modern"), cards, seed, **kw)


def test_a_position_is_set_up_as_it_was(cards):
    board = [_perm("Leaf Elf", 3, 3, counters={"P1P1": 2}, tapped=True), _perm("Treasure", None, None, uid=2, token=True, types=["Artifact"], creature=False, base=[None, None]),
             _perm("Soldier", 1, 1, uid=3, token=True, colors=["W"])]  # fmt: skip
    g, missing = _place(cards, _side(4, 13, ["Island", "Quick Look"], ["Island", "Island"], board, ["Warp Sphinx"]), _side(3, 9, [None, None, None], ["Island"]), deck=["Island"] * 20 + ["Quick Look"] * 4)
    P, V = g.us, g.op
    assert (P.life, V.life, P.turn, V.turn, len(P.lib), len(V.hand)) == (13, 9, 4, 3, 20, 3)
    assert [c["face"] for c in P.hand] == ["Island", "Quick Look"] and [c["face"] for c in P.gy] == ["Warp Sphinx"]
    elf = next(b for b in P.board if b["card"]["face"] == "Leaf Elf")
    assert (elf["p"], elf["t"], elf["counters"], elf["tapped"]) == (3, 3, {"P1P1": 2}, True)
    assert len(P.untapped) == 3 and not missing  # two Islands and the Treasure


def test_nothing_happens_when_a_position_is_set_up(cards):
    """The Sphinx draws a card as it enters. It entered turns ago."""
    g, _missing = _place(cards, _side(6, hand=["Island"], lands=["Island"] * 5, board=[_perm("Warp Sphinx", 4, 6)]), _side(5))
    assert len(g.us.hand) == 1 and len(g.us.lib) == 30


def test_a_card_the_engine_doesnt_know_is_named_not_guessed(cards):
    _g, missing = _place(cards, _side(3, hand=["Nobody Knows This"], lands=["Island"]), _side(2))
    assert missing == {"Nobody Knows This"}


def _record(n, you, sim, card="Leaf Elf", tries=20, game=1):
    k = round(sim * tries)
    return dict(id=f"m{n}", game=game, turn=3, deck="D", theirs="T", cast=[card] if you else [], could=[card], missing=[],
                sim=[x for x in ([[card], k, 1], [[], tries - k, 2]) if x[1]])  # fmt: skip


def test_a_difference_in_every_game_stands_out_and_one_in_a_few_doesnt():
    rows = side_by_side.compare([_record(n, True, 0.1) for n in range(12)] + [_record(n, n % 2, 0.5, "Quick Look") for n in range(12)])
    assert [(r["card"], r["apart"]) for r in rows] == [("Leaf Elf", True), ("Quick Look", False)]
    assert rows[0]["you"] == 1 and rows[0]["sim"] == pytest.approx(0.1)
    assert not side_by_side.compare([_record(1, True, 0.0, game=1) for _ in range(12)])[0]["apart"]  # twelve turns of one game are one piece of evidence


def test_what_can_be_held_for_their_turn_isnt_compared():
    assert not side_by_side.compare([_record(n, False, 1.0, "Bolt Card") for n in range(10)], waits=["Bolt Card"])


def test_a_turn_the_game_ended_in_isnt_counted():
    """Conceding before casting isn't choosing not to."""
    whole, cut = (arena.read(_match(concede), CARDS)[0] for concede in (False, True))
    assert [side_by_side._cut_short(whole, t) for t in whole["turns"]] == [False, False]
    assert [side_by_side._cut_short(cut, t) for t in cut["turns"]] == [False, True]


# ------------------------------------------------------------------------------------------------- what the first comparison found


def _spider(gy, hand=(), turn=4, life=20):
    prof = std._game()
    g, P, Q = prof
    P.turn, P.life = turn, life
    P.gy, P.hand = [std._c(c) for c in gy], [std._c(c) for c in (standard_cards.SPIDER_MAN, *hand)]
    return g, P, Q, P.hand[0]


def test_spider_man_waits_for_something_to_copy(cards):
    g, P, Q, c = _spider([])
    assert g.does_nothing(P, Q, c) and not g.precombat(P, Q, c)
    g, P, Q, c = _spider(["Warp Sphinx"])  # flies, and draws as it enters
    assert not g.does_nothing(P, Q, c) and g.precombat(P, Q, c)


def test_spider_man_doesnt_wait_when_the_game_wont(cards):
    for change in (dict(turn=9), dict(life=5)):
        g, P, Q, c = _spider([], **change)
        assert not g.does_nothing(P, Q, c)


def test_uldaros_in_the_graveyard_is_worth_the_spells_it_would_copy(cards):
    g, P, Q, _c = _spider([])
    uldaros = dict(std._c("Warp Sphinx"), face=standard_cards.THEORIX)
    P.gy = [uldaros]
    alone = g.copy_worth(P, Q, uldaros)
    P.gy = [uldaros, std._c("Quick Look"), std._c("Leaf Elf")]
    assert g.copy_worth(P, Q, uldaros) > alone + 1
    assert uldaros not in g.theorix_pick(P, Q, uldaros)[0]  # Spider-Man exiles what he copies: it can't copy itself too


# ------------------------------------------------------------------------------------------------- the page's side of it


class _App:
    def __init__(s):
        s.arena, s.run = lab_arena.Job(), None

    def format_list(s):
        return ["Standard", "Duel Commander"]


def _wait(app):
    for _ in range(200):
        if not app.arena.going():
            return app.arena.state()
        threading.Event().wait(0.02)
    raise AssertionError("still going")


def test_the_page_fetches_lists_and_writes_about_a_match(untapped):
    app, F = _App(), dict(format="Standard")
    assert lab_arena.arena(app, "list", F)["link"] is None
    with pytest.raises(arena.NotDone, match="Paste"):
        lab_arena.arena(app, "get", F)
    lab_arena.arena(app, "get", dict(F, link=LINK))
    assert _wait(app)["said"] == "2 new matches."
    got = lab_arena.arena(app, "list", F)
    assert got["link"] == LINK and got["check"] is None and [m["result"] for m in got["matches"]] == ["W", "W"]
    note = lab_arena.arena(app, "note", dict(F, id="matchnew1"))["note"]
    assert note.startswith("VOD Review - My Deck ") and lab_arena.arena(app, "note", dict(F, id="matchnew1"))["note"] == note  # one a match
    with open(os.path.join(lab_arena.resolve_output_dir("Standard"), note), encoding="utf-8") as fh:
        text = fh.read()
    assert "## Game 1: won, on the play" in text and "untapped:matchnew1" in text
    assert notes.kind_of(note) == "review"
    d = lab_arena.arena(app, "delete", dict(F, id="matchnew1"))
    assert len(d["matches"]) == 1 and d["binned"] in [b["id"] for b in d["bin"]]
    assert len(lab_arena.arena(app, "restore", dict(F, id=d["binned"]))["matches"]) == 2
    assert lab_arena.arena(app, "list", dict(format="Duel Commander"))["on_arena"] is False


def test_what_goes_wrong_while_fetching_is_said_on_the_page(untapped):
    _asked, web = untapped
    web["NEW"] = web["OLD"] = urllib.error.URLError("offline")
    app = _App()
    lab_arena.arena(app, "get", dict(format="Standard", link=LINK))
    assert "still here" in _wait(app)["error"]


def test_only_one_thing_at_a_time():
    job, hold = lab_arena.Job(), threading.Event()
    job.start("get", "Standard", lambda tell, stop: hold.wait(5) and None)
    with pytest.raises(arena.NotDone, match="already"):
        job.start("check", "Standard", lambda tell, stop: None)
    hold.set()


def test_a_check_is_kept_and_says_when_its_old(untapped, monkeypatch):
    arena.set_profile("Standard", LINK)
    _fetch()
    path = side_by_side._path("Standard")
    kept = dict(when="2026-12-27T15:00", engine=lab._engine_hash(), policy=strategy.DEFAULT, tries=20, matches=["matchnew1", "matchold1"], waits=[], ignored=[], failed=[],
                records=[dict(_record(1, True, 0.5), id="matchnew1"), dict(_record(2, True, 0.5), id="gone")])  # fmt: skip
    with open(path, "wb") as fh:
        fh.write(gzip.compress(json.dumps(kept).encode()))
    got = side_by_side.last("Standard")
    assert got["old"] is None and [r["id"] for r in got["records"]] == ["matchnew1"]  # a deleted match's turns don't count
    monkeypatch.setattr(lab, "_engine_hash", lambda: "another")
    assert "changed" in side_by_side.last("Standard")["old"]
    with open(path, "wb") as fh:
        fh.write(b"half a file")
    assert side_by_side.last("Standard") is None
    assert bin_.kept(arena.folder("Standard")) == []
