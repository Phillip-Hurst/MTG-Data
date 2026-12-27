"""The rotation report: which side of it a card is on, what a deck loses, and one vote a pilot.

Cards are placeholders, except where a real card's printings are the point."""

import json

import pytest

from mtg_data.analyze import rotation as rot
from mtg_data.analyze.pool import Decklist

TURN = dict(
    name="Next Set",
    tabletop="2027-01-29",
    arena="2027-02-02",
    leaves=["OLD", "BIG"],
    stays=["COR", "NEW"],
    joins=["NXT"],
)


def _card(printings, type="Creature", text="", mv=2, colors=("B",), makes=(), legal=True, cost="{1}{B}"):
    return [
        dict(
            printings=list(printings),
            type=type,
            text=text,
            manaValue=mv,
            colors=list(colors),
            colorIdentity=list(colors) or list(makes),
            producedMana=list(makes),
            legalities={"standard": "Legal"} if legal else {},
            manaCost=cost,
        )
    ]


ATOMIC = {
    "Placeholder Leaves": _card(["OLD"]),
    "Placeholder Stays": _card(["NEW"]),
    "Placeholder Reprinted": _card(["OLD", "COR"]),
    "Placeholder In Commander Deck": _card(["OLD", "TDC", "SOA"]),
    "Placeholder Coming Back": _card(["OLD", "NXT"]),
    "Placeholder Elsewhere": _card(["XYZ"], legal=False),
    "Placeholder Front // Placeholder Back": _card(["OLD"]) + _card(["OLD"]),
    "Kill Leaves": _card(["OLD"], "Instant", "Destroy target creature or planeswalker."),
    "Kill Stays": _card(["NEW"], "Sorcery", "Destroy target creature or planeswalker."),
    "Kill Small Stays": _card(["NEW"], "Instant", "Destroy target creature with mana value 2 or less."),
    "Kill White Stays": _card(["NEW"], "Instant", "Destroy target creature.", colors=("W",)),
    "Killer Creature": _card(["NEW"], "Creature", "When this enters, destroy target creature."),
    "Orb Leaves": _card(["BIG"], "Artifact", "Creatures entering don't cause abilities to trigger.", colors=()),
    "Karn Stays": _card(
        ["NEW"],
        "Artifact Creature",
        "Artifacts and creatures entering the battlefield don't cause abilities to trigger.",
        colors=(),
    ),
    "Kill Outlaws Not": _card(["OLD"], "Instant", "Destroy target non-outlaw creature."),
    "Spree Counter": _card(
        ["OLD"], "Instant", "Spree\n+ {1}{U} \u2014 Counter target spell.\n+ {3} \u2014 Copy.", 1, ("U",), cost="{U}"
    ),
    "Jace Counter": _card(
        ["NEW"],
        "Instant",
        "As an additional cost to cast this spell, behold a Jace or pay {1}.\nCounter target spell.",
        2,
        ("U",),
        cost="{U}{U}",
    ),
    "Kill Or Pay Four": _card(
        ["NEW"],
        "Sorcery",
        "As an additional cost to cast this spell, pay {4} or sacrifice a creature.\nDestroy target creature.",
        1,
        cost="{B}",
    ),
    "Land UB Leaves": _card(["OLD"], "Land", "", 0, (), ("U", "B")),
    "Land UB Stays": _card(["NEW"], "Land", "", 0, (), ("U", "B")),
    "Land One Colour": _card(["OLD"], "Land", "", 0, (), ("U",)),
    "Swamp": _card(["OLD", "NEW"], "Basic Land", "", 0, (), ("B",)),
}


@pytest.fixture
def cards():
    return rot.Cards(ATOMIC, TURN)


def _list(name, player, main, side=None, date="2026-12-20"):
    return Decklist(name, date, "Event", "1", player, f"u/{player}/{date}", main, side or {})


def test_a_card_stays_only_for_a_printing_in_a_set_that_stays(cards):
    assert cards.side("Placeholder Leaves") == "leaves"
    assert cards.side("Placeholder Reprinted") == "stays"
    assert (
        cards.side("Placeholder In Commander Deck") == "leaves"
    )  # Bitter Triumph's case: four newer printings, none of them legal here
    assert cards.side("Placeholder Coming Back") == "stays"
    assert cards.side("Swamp") == "basic"


def test_a_card_nothing_places_is_unknown_not_staying(cards):
    assert cards.side("Placeholder Elsewhere") == "unknown"
    assert cards.side("Placeholder Nobody Printed") == "unknown"


def test_a_double_faced_card_goes_by_either_name(cards):
    assert cards.side("Placeholder Front") == cards.side("Placeholder Front // Placeholder Back") == "leaves"


def test_spells_lands_and_sideboard_are_counted_apart(cards):
    got = rot.loses({"Kill Leaves": 4, "Kill Stays": 4, "Land UB Leaves": 3, "Swamp": 9}, {"Orb Leaves": 2}, cards)
    assert got == dict(spells=4, lands=3, side=2)


def test_a_busy_pilot_counts_once(cards):
    """Twelve lists by one pilot who lost 8, and one each by two who lost none."""
    busy = [
        _list("Deck", "Busy", {"Placeholder Leaves": 4, "Kill Leaves": 4}, date=f"2026-12-{d:02}") for d in range(1, 13)
    ]
    rows = rot.deck_rows(busy + [_list("Deck", p, {"Placeholder Stays": 8}) for p in ("A", "B")], cards)
    assert (rows[0]["lists"], rows[0]["pilots"], rows[0]["spells"]) == (14, 3, 2.7)


def test_a_deck_needs_ten_pilots_to_be_ranked(cards):
    lists = [_list("Few", f"F{i}", {"Placeholder Leaves": 4}) for i in range(9)] + [
        _list("Enough", f"E{i}", {"Placeholder Leaves": 1}) for i in range(10)
    ]
    assert {r["name"]: r["ranked"] for r in rot.deck_rows(lists, cards)} == {"Few": False, "Enough": True}


def test_a_list_with_no_sideboard_on_file_says_nothing_about_sideboards(cards):
    lists = [
        _list("Deck", "A", {"Placeholder Stays": 4}, {"Orb Leaves": 2}),
        _list("Deck", "B", {"Placeholder Stays": 4}),
    ]
    assert rot.deck_rows(lists, cards)[0]["side"] == 2


def test_a_decks_colours_are_what_half_its_pilots_play(cards):
    lists = [_list("Deck", p, {"Kill Leaves": 4}) for p in "ABC"] + [
        _list("Deck", "D", {"Kill Leaves": 4, "Kill White Stays": 4})
    ]
    assert rot.deck_rows(lists, cards)[0]["colours"] == "B"


def test_jobs_read_the_rules_text(cards):
    assert cards.jobs("Kill Leaves") == cards.jobs("Kill Stays") == ["Kills any creature, 2 mana or less"]
    assert cards.jobs("Kill Small Stays") == cards.jobs("Killer Creature") == cards.jobs("Kill Outlaws Not") == []
    assert cards.jobs("Orb Leaves") == cards.jobs("Karn Stays") == ["Stops enters triggers"]


@pytest.mark.parametrize(
    "text,sweeps",
    [
        ("Destroy all creatures.", True),
        ("Destroy those creatures.", True),
        ("Exile all artifacts and creatures with mana value 2 or less.", True),
        ("Fire deals 1 damage to each creature.", True),
        ("Destroy all creatures with flying.", False),
        ("Then destroy all other creatures if its power is exactly 20.", False),  # Amalia
    ],
)
def test_what_counts_as_a_sweeper(text, sweeps):
    cards = rot.Cards({"Placeholder": _card(["OLD"], "Sorcery", text)}, TURN)
    assert ("Sweeps the board" in cards.jobs("Placeholder")) is sweeps


def test_a_job_shows_who_stays_to_do_it(cards):
    lists = [_list("Deck", "A", {"Orb Leaves": 3, "Karn Stays": 1})]
    row = next(r for r in rot.job_rows(lists, cards) if r["job"] == "Stops enters triggers")
    assert (row["leaving"], row["gone"], row["left"]) == (75, ["Orb Leaves"], ["Karn Stays"])


def test_a_stand_in_has_to_fit_the_decks_colours(cards):
    copies = {"Kill Stays": 1.0, "Kill White Stays": 3.0}
    assert rot.instead("Kill Leaves", {"B"}, cards, copies) == ["Kill Stays"]
    assert rot.instead("Kill Leaves", {"B", "W"}, cards, copies) == ["Kill White Stays", "Kill Stays"]
    assert rot.instead("Placeholder Leaves", {"B"}, cards, copies) == []


def test_mana_counts_copies_and_the_lands_left(cards):
    lists = [_list("Deck", "A", {"Land UB Leaves": 3, "Land UB Stays": 1, "Land One Colour": 4})]
    row = next(r for r in rot.mana_rows(lists, cards) if r["pair"] == "UB")
    assert (row["leaving"], row["lands_now"], row["lands_after"], row["left"]) == (75, 2, 1, ["Land UB Stays"])


def test_your_own_list(cards):
    got = rot.own(
        "4 Kill Leaves\n4 Placeholder Reprinted\n3 Land UB Leaves\n9 Swamp\n1 Placeholder Nobody Printed\n\nSideboard\n2 Orb Leaves",
        cards,
        {"Kill Stays": 1, "Karn Stays": 1},
    )
    assert (got["spells"], got["lands"], got["side"]) == (4, 3, 2)
    assert got["wrong"] == {"Placeholder Nobody Printed": "not a card on file"}
    assert [r["instead"] for r in got["rows"]] == [["Kill Stays"], [], ["Karn Stays"]]
    assert "Kill Stays" in rot.own_console(got, TURN)


def test_the_next_rotation_is_the_one_that_hasnt_happened(tmp_path):
    path = tmp_path / "rotations.json"
    path.write_text(
        json.dumps({"formats": {"Standard": [dict(TURN, name="Later", tabletop="2028-01-28"), TURN]}}), encoding="utf-8"
    )
    assert rot.upcoming("standard", "2026-12-27", path)["name"] == "Next Set"
    assert rot.upcoming("Standard", "2027-06-01", path)["name"] == "Later"
    assert rot.upcoming("Standard", "2030-01-01", path)["name"] == "Later"
    with pytest.raises(rot.NoRotation):
        rot.upcoming("Modern", "2026-12-27", path)


def test_no_set_is_on_both_sides_of_the_shipped_rotation():
    t = rot.upcoming("Standard", "2026-12-27")
    assert not set(t["leaves"]) & (set(t["stays"]) | set(t["joins"]))
    assert {"DSK", "BIG"} <= set(t["leaves"]) and "FDN" in t["stays"]


def test_the_console_names_what_it_couldnt_place(cards):
    from types import SimpleNamespace

    lists = [
        _list("Deck", f"P{i}", {"Placeholder Leaves": 4, "Placeholder Elsewhere": 1, "Land UB Leaves": 4})
        for i in range(10)
    ]
    v = rot.build("Standard", SimpleNamespace(lists=lists), cards)
    assert v["unknown"] == ["Placeholder Elsewhere"] and v["field"] == pytest.approx(88.9)
    text = rot.console(v)
    assert "Placeholder Elsewhere" in text and "Next Set" in text
    assert "| Deck | 10 | 4.0 |" in rot.note(v)


def test_a_cost_is_what_it_takes_to_do_the_job(cards):
    """Until the second review Three Steps Ahead was a 1-mana counter and Deadly Precision 1-mana removal."""
    says = "counter target spell"
    assert rot.asks(cards.face("Spree Counter"), says) == 3
    assert rot.asks(cards.face("Jace Counter"), says) == 3
    assert cards.jobs("Spree Counter") == cards.jobs("Jace Counter") == ["Counters any spell, 3 mana or less"]
    assert cards.jobs("Kill Or Pay Four") == []


def test_a_list_says_what_it_couldnt_use(cards):
    got = rot.own("4 Kill Leaves\n0 Placeholder Leaves\n-4 Orb Leaves\n2 Placeholder Elsewhere\n12 Swamp", cards, {})
    assert [r["card"] for r in got["rows"]] == ["Kill Leaves"]
    assert got["wrong"] == {"Placeholder Elsewhere": "not legal in Standard"}
    assert got["unread"] == ["-4 Orb Leaves"]
    text = rot.own_console(got, TURN)
    assert "not legal in Standard" in text and "-4 Orb Leaves" in text


def test_a_deck_is_found_however_its_hyphenated():
    rows = [dict(name="Mono Green Landfall"), dict(name="Jund Sacrifice")]
    assert rot.find(rows, "mono-green landfall")[0]["name"] == "Mono Green Landfall"
    assert rot.find(rows, "Jund Sacrifise") == (None, ["Jund Sacrifice"])


@pytest.mark.parametrize("encoding", ["utf-8", "utf-8-sig", "utf-16", "cp1252"])
def test_a_list_reads_however_windows_saved_it(tmp_path, monkeypatch, encoding):
    """PowerShell's > writes UTF-16, and the command turned the file away."""
    from io import BytesIO
    from types import SimpleNamespace

    raw = "4 K\u00edli the Resourceful\r\n12 Swamp\r\n".encode(encoding)
    path = tmp_path / "my list.txt"
    path.write_bytes(raw)
    monkeypatch.setattr("sys.stdin", SimpleNamespace(buffer=BytesIO(raw)))
    assert rot._read(str(path)) == rot._read("-") == "4 K\u00edli the Resourceful\r\n12 Swamp\r\n"


def test_a_list_with_no_sideboard_heading_still_has_a_sideboard(cards):
    """MTGO's text export: until the third review its 15 sideboard cards were counted as maindeck."""
    got = rot.own("4 Kill Leaves\n56 Swamp\n\n4 Orb Leaves\n11 Kill Stays", cards, {})
    assert (got["spells"], got["side"], got["size"]) == (4, 4, 60)


def test_the_spells_column_counts_the_maindeck_alone(cards):
    """Boros Dwarves showed 4 Chainsaw beside 5.9 spells lost: half of them were sideboard."""
    from types import SimpleNamespace

    lists = [_list("Deck", f"P{i}", {"Kill Leaves": 1, "Placeholder Leaves": 3}, {"Kill Leaves": 3}) for i in range(10)]
    v = rot.build("Standard", SimpleNamespace(lists=lists), cards)
    assert next(g for g in v["decks"][0]["gone"] if g["card"] == "Kill Leaves")["main"] == 1
    assert "3 Placeholder Leaves, 1 Kill Leaves" in rot.console(v)


def test_every_leaving_card_is_shown_or_counted(cards):
    from types import SimpleNamespace

    lists = [_list("Deck", f"P{i}", {"Placeholder Leaves": 4, "Kill Leaves": 4}) for i in range(200)]
    lists.append(_list("Deck", "Odd", {"Placeholder Front": 1}))
    v = rot.build("Standard", SimpleNamespace(lists=lists), cards)
    assert [r["seen"] for r in v["cards"]] == [True, True, False]
    assert "and 1 more that somebody plays" in rot.console(v, top=300)


def test_the_page_gets_your_list_the_stand_ins_and_the_sets_by_name(cards, monkeypatch):
    from types import SimpleNamespace

    from mtg_data.sim import lab_server

    lists = [_list("Deck", f"P{i}", {"Kill Leaves": 4, "Kill Stays": 2}) for i in range(10)]
    pool = SimpleNamespace(lists=lists)
    app = SimpleNamespace(turns={}, mine={"Standard": dict(deck="Deck", list="4 Kill Leaves\n56 Swamp", cards=None)}, stamp=lambda f: 1,
                          view=lambda f: ({}, pool), format_data=lambda f: SimpleNamespace(atomic=ATOMIC))  # fmt: skip
    monkeypatch.setattr(rot, "upcoming", lambda *_a, **_k: dict(TURN, names={"OLD": "The Old Set"}))
    got = lab_server._rotation(app, dict(format="Standard"))
    assert (got["own"]["spells"], got["deck"], got["instead"]["Kill Leaves"]) == (4, "Deck", ["Kill Stays"])
    assert got["sets"] == ["The Old Set", "BIG"]
    app.mine["Standard"]["list"] = "nothing anybody could read"
    assert lab_server._rotation(app, dict(format="Standard"))["own"] is None


def test_every_format_that_rotates_says_which_sets_leave_by_name():
    for fmt in rot.on_file():
        t = rot.upcoming(fmt, "2026-12-27")
        assert not [n for n in rot.set_names(t) if n in t["leaves"]]
