"""A card's other names: Paths of the Dead is Cavern of Souls. No test here reaches Scryfall."""

import json
import os
import urllib.error

import pytest

from mtg_data.analyze import prep
from mtg_data.core import cardnames
from mtg_data.core.paths import CONFIG_DIR
from mtg_data.ingest import fetch_card_names as names
from mtg_data.sim import cardpool, lab_server


@pytest.fixture(autouse=True)
def _as_they_were():
    cardnames.forget()
    yield
    cardnames._SOME.clear()
    cardnames.forget()


def _printing(name, flavor=None, printed=None, layout="normal", faces=None):
    out = dict(name=name, layout=layout, lang="en", flavor_name=flavor, printed_name=printed)
    return dict(out, card_faces=[dict(name=n, flavor_name=f) for n, f in faces]) if faces else out


NEW = _printing("Llanowar Elves", "Elves of a Set Yet to Come")


@pytest.fixture
def scryfall(monkeypatch):
    """Answers with NEW, and keeps what it was asked."""
    asked = []
    monkeypatch.setattr(names, "_down", [0.0])
    monkeypatch.setattr(names, "_get_json", lambda url, **kw: asked.append(url) or dict(data=[NEW]))
    return asked


def test_a_card_from_somebody_elses_world_is_the_card_it_is():
    """Phill's list had the Lord of the Rings printing of Cavern of Souls, and Prep said it wasn't a card."""
    assert cardnames.paper("Paths of the Dead") == "Cavern of Souls"
    assert cardnames.paper("Bridge of Khazad-dum") == cardnames.paper("Bridge of Khazad-d\u00fbm") == "Ensnaring Bridge"
    assert cardnames.paper("You\u2019re Gonna Need a Bigger Boat") == "Abrade"
    assert cardnames.paper("Rick, Steadfast Leader") == "Greymond, Avacyn's Stalwart", "printed before the card's own"
    assert cardnames.paper("Colonel John Jameson /// Man-Wolf") == "Huntmaster of the Fells // Ravager of the Fells"
    assert cardnames.paper("Colonel John Jameson") == "Huntmaster of the Fells"
    assert cardnames.paper("Fire/Ice") == "Fire // Ice" and cardnames.paper("Lightning Bolt") == "Lightning Bolt"


def test_the_simulator_and_prep_both_read_one():
    text = "4 Paths of the Dead (LTC) 392z\n56 Forest\n"
    index = cardpool.Index({"Cavern of Souls": [dict(name="Cavern of Souls")]})
    assert index.resolve("Paths of the Dead") == "Cavern of Souls"
    assert prep.read_list(text)["main"] == {"Cavern of Souls": 4, "Forest": 56}


def test_what_ships_never_renames_a_card_to_itself_or_leaves_one_name_for_two():
    with open(os.path.join(CONFIG_DIR, "card_names.json"), encoding="utf-8") as fh:
        got = json.load(fh)["names"]
    assert len(got) > names.FEWEST
    assert not [k for k, v in got.items() if cardnames.plain(k) == cardnames.plain(v)]
    by = {}
    for k, v in got.items():
        by.setdefault(cardnames.plain(k), set()).add(v)
    assert not {k: v for k, v in by.items() if len(v) > 1}


def test_reading_scryfalls_printings():
    got = names.named([
        _printing("Cavern of Souls", "Paths of the Dead"),
        _printing("Anger", printed="ANGER"),
        _printing("Beast", "Some Token", layout="token"),
        _printing("Bird // Bird", faces=[("Bird", "African Swallow"), ("Bird", "European Swallow")]),
        _printing("Front // Back", faces=[("Front", "Other Front"), ("Back", "Other Back")]),
        dict(_printing("Opt", "\u4e0d\u601d\u8b70 (x)"), lang="ja"),
    ])  # fmt: skip
    assert got == {"Paths of the Dead": "Cavern of Souls", "African Swallow": "Bird", "Other Front": "Front",
                   "Other Front // Other Back": "Front // Back"}  # fmt: skip


def test_a_name_thats_another_cards_own_isnt_taken(monkeypatch):
    many = [_printing(f"Card {i}", f"Name {i}") for i in range(names.FEWEST + 1)] + [_printing("Abrade", "Opt")]
    monkeypatch.setattr(names, "_get_json", lambda url, **kw: dict(data=["Opt"] if "catalog" in url else many))
    monkeypatch.setattr(names, "REQUEST_GAP_S", 0)
    got = names.every()
    assert "Opt" not in got and got["Name 3"] == "Card 3"
    monkeypatch.setattr(names, "_get_json", lambda url, **kw: dict(data=[]))
    with pytest.raises(ValueError, match="listed 0"):
        names.every()


def test_a_name_nobody_knows_is_looked_up_once_and_kept(scryfall):
    assert cardnames.paper("Elves of a Set Yet to Come") == "Elves of a Set Yet to Come"
    assert names.look_up(["Elves of a Set Yet to Come", "Lihgtning Bolt"]) is True
    assert cardnames.paper("elves of a set yet to come") == "Llanowar Elves"
    assert cardnames.paper("Paths of the Dead") == "Cavern of Souls", "and the ones that ship still count"
    assert names.look_up(["Elves of a Set Yet to Come", "Lihgtning Bolt"]) is False and len(scryfall) == 1
    cardnames.forget()
    assert cardnames.paper("Elves of a Set Yet to Come") == "Llanowar Elves", "from the file, the next time it starts"


def test_with_no_answer_the_list_still_reads(monkeypatch):
    asked = []

    def gone(url, **kw):
        asked.append(url)
        raise OSError("no network")

    monkeypatch.setattr(names, "_down", [0.0])
    monkeypatch.setattr(names, "_get_json", gone)
    assert names.look_up(["Some Card"]) is False and names.look_up(["Another Card"]) is False
    assert len(asked) == 1, "one wait, and it's left alone for a while"
    assert prep.read_list("4 Some Card\n")["main"] == {"Some Card": 4}


def test_scryfall_knowing_none_of_them_is_an_answer(monkeypatch):
    def none(url, **kw):
        raise urllib.error.HTTPError(url, 404, "none", {}, None)

    monkeypatch.setattr(names, "_down", [0.0])
    monkeypatch.setattr(names, "_get_json", none)
    assert names.look_up(["Lihgtning Bolt"]) is False and names._down == [0.0]


def test_simulate_looks_one_up_before_it_turns_the_list_away(scryfall):
    class Format:
        index = cardpool.Index({"Llanowar Elves": [dict(name="Llanowar Elves")]})

        def deck(s, text):
            return [s.index.resolve(n) for n in cardpool.parse_decklist(text)["main"]]

    assert lab_server._deck(Format(), "4 Elves of a Set Yet to Come\n") == ["Llanowar Elves"]
    assert len(scryfall) == 1
    lab_server._deck(Format(), "4 Llanowar Elves\n")
    assert len(scryfall) == 1, "a list it can read asks nothing"
