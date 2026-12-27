"""
deck-rule: settle what a deck is called, once, for every list like it.

    python mtg.py deck-rule                                            what's worth asking, and what's been settled
    python mtg.py deck-rule "Izzet (Sanar, Unfinished Genius)" --call "Izzet Ramp"
    python mtg.py deck-rule "Red Deck Wins" --same-as "Mono-Red Aggro"
    python mtg.py deck-rule "Izzet Control" --not-same "Izzet Lessons"
    python mtg.py deck-rule "Dimir Uldaros" --plays "Uldaros, Grim Arisen" "Superior Spider-Man" --from "Dimir Control"
    python mtg.py deck-rule "Izzet Prowess" --theme "Burn" --plays "Flow State" "Vibrant Outburst"
    python mtg.py deck-rule "Dimir Control" --never "Superior Spider-Man"
    python mtg.py deck-rule --undo                                     take back the newest

The tool names decks by itself, and asks only when an answer would move a deck by a point or more of what's being played
now. This is where an answer goes, from the Format page's buttons or from here, and where a name it got wrong is put
right. The rules are kept with the format's data (deck_rules.json) and apply to lists scraped later too.

A ruling on one list is apply-corrections' job.
"""

import argparse
import datetime as dt
import os
import sys

from mtg_data.classify import card_rules
from mtg_data.core.paths import ROOT_DIR, resolve_data_dir
from mtg_data.core.stats import normalize, spelling


class NoSuchName(card_rules.NotARule):
    """What was asked for isn't in this format's data."""


class Unlike(ValueError):
    """Two names for what the cards say are two decks. It can be done, by somebody who means it."""


def _deck(pool, name):
    """The deck as the pool spells it."""
    want = spelling(name or "")
    have = {spelling(x.name): x.name for x in pool.lists if x.name}
    if want not in have:
        raise NoSuchName(f"no deck called {name!r} here")
    return have[want]


def _new_name(pool, name):
    """A name to give: an existing deck's own spelling when it has one, else as typed."""
    name = normalize(" ".join((name or "").split()))
    if not name:
        raise NoSuchName("give the deck a name")
    try:
        return _deck(pool, name)
    except NoSuchName:
        return name


def _cards(pool, cards):
    """Cards as the lists print them. A card nobody plays would make a rule that never applies, and nothing would say so."""
    have = {card_rules.front(c): c.split(" // ")[0].strip() for x in pool.lists for c in x.main}
    lost = [c for c in cards if card_rules.front(c) not in have]
    if lost:
        raise NoSuchName(f"no list here plays {' or '.join(lost)}")
    return [have[card_rules.front(c)] for c in cards]


def called(pool, deck, name, sure=False):
    """The rule that calls a deck something else. A deck the tool named itself is known by its cards, because the name it
    was given can change as more lists come in; any other is known by its name."""
    deck, name = _deck(pool, deck), _new_name(pool, name)
    if deck == name:
        raise NoSuchName(f"it's already called {name}")
    made = pool.working.get(deck)
    like = None if sure else _like(pool, deck, name)
    if like is not None and like < 50 and not (made and made["was"] == name):
        raise Unlike(f"{deck} and {name} share {like}% of their cards. This would count them as one deck, with one record.")
    if not made:
        return {"name": name, "same_as": [deck, *(k for k, v in pool.merged.items() if v == deck and k != name)]}
    if made["was"] == name:  # they're one deck after all
        return {"name": name, "theme": made["plays"][0], "plays": made["plays"][:2], "called": deck}
    return {"name": name, "plays": made["plays"][:2], "called": deck, **({"from": [made["was"]]} if made["was"] else {"unnamed": True})}


def _like(pool, a, b):
    """The share of their cards two decks have in common, in %, or None when one of them has no lists."""
    from mtg_data.analyze import builds
    from mtg_data.analyze import pool as pools

    one, two = ([pools.tokens(x.main) for x in builds._some([x for x in pool.lists if x.name == n and x.main])] for n in (a, b))
    return round(100 * builds._alike(one, two)) if one and two else None


def answer(pool, view, qid, choice, name=None):
    """The rule for an answer to one of the page's questions: choice is one or two."""
    q = next((q for q in view["questions"] if q["id"] == qid), None)
    if q is None:
        raise NoSuchName("that question has been settled already, or the data has moved on. Reload the page.")
    if choice not in ("one", "two"):
        raise NoSuchName("the answer is one deck or two")
    if q["kind"] == "same":
        return {"name": q["deck"], "same_as" if choice == "one" else "not_same": [q["other"]]}
    plays = q["builds"][1]["plays"][:2]
    if choice == "one":
        return {"name": q["deck"], "theme": plays[0], "plays": plays}
    new = _new_name(pool, name) if (name or "").strip() else _working(pool, q["deck"], plays)
    if new == q["deck"]:
        raise NoSuchName("two decks need two names")
    return {"name": new, "from": [q["deck"]], "plays": plays}


def _working(pool, deck, plays):
    """A name for the second deck when nobody gives one, made the way the pool makes them."""
    from mtg_data.analyze import builds
    from mtg_data.analyze import pool as pools

    those = [x for x in pool.lists if x.name == deck and builds.plays_all(x, plays)]
    return pools.working_name(those, pool.lists, pool.cards, plays)


def keep(data_dir, rule):
    """Save a rule. Returns it in words."""
    return card_rules.describe(card_rules.add(data_dir, rule, dt.date.today().isoformat()))


def ask(q):
    """A question in words."""
    if q["kind"] == "same":
        return f"Are {q['deck']} and {q['other']} one deck? {q['shared']}% of their cards are the same."
    a, b = q["builds"]
    first = f"{a['lists']} lists play {_and(a['plays'])}" if a["plays"] else f"{a['lists']} lists don't"
    return f"Is {q['deck']} one deck or two? {b['lists']} lists play {_and(b['plays'])}; {first}."


def _and(cards):
    return " and ".join([", ".join(cards[:-1]), cards[-1]] if len(cards) > 1 else cards)


def main(argv=None):
    ap = argparse.ArgumentParser(prog="mtg deck-rule", description=__doc__.split("\n\n")[0],
                                 epilog=__doc__.split("\n\n", 1)[1], formatter_class=argparse.RawDescriptionHelpFormatter)  # fmt: skip
    ap.add_argument("deck", nargs="?", help="the deck the rule is about; leave it out to see the questions and the rules")
    ap.add_argument("--format", default=os.environ.get("MTG_FORMAT", "Standard"))
    ap.add_argument("--call", metavar="NAME", help="call it this instead")
    ap.add_argument("--sure", action="store_true", help="with --call: yes, count two decks with different cards as one")
    ap.add_argument("--same-as", nargs="+", metavar="NAME", help="these names are this deck too")
    ap.add_argument("--not-same", nargs="+", metavar="NAME", help="these are different decks, however alike they look")
    ap.add_argument("--plays", nargs="+", metavar="CARD", help="the cards that make it this deck (or this theme, with --theme)")
    ap.add_argument("--from", dest="was", nargs="+", metavar="NAME", help="with --plays: what those lists are called now")
    ap.add_argument("--theme", metavar="NAME", help="with --plays: a build of the deck, not a deck of its own")
    ap.add_argument("--never", nargs="+", metavar="CARD", help="a list playing any of these isn't this deck")
    ap.add_argument("--undo", nargs="?", type=int, const=1, metavar="N", help="take back rule N, the newest by default")
    a = ap.parse_args(argv)
    from mtg_data.analyze import format_view

    data = resolve_data_dir(a.format, ROOT_DIR)
    try:
        if a.undo:
            print(f"Taken back: {card_rules.describe(card_rules.undo(data, a.undo - 1))}")
            return 0
        pool = format_view.read(a.format, data)
        if not a.deck:
            return _show(a.format, data, pool)
        if a.call:
            rule = called(pool, a.deck, a.call, a.sure)
        else:
            rule = {"name": _new_name(pool, a.deck), "theme": a.theme, "same_as": a.same_as, "not_same": a.not_same,
                    "plays": _cards(pool, a.plays or ()), "never": _cards(pool, a.never or ()), "from": a.was}  # fmt: skip
        print(f"Saved: {keep(data, rule)}. python mtg.py deck-rule --undo takes it back.")
    except Unlike as e:
        print(f"Nothing saved: {e} Add --sure if that's right.")
        return 1
    except ValueError as e:
        print(f"Nothing saved: {e}.")
        return 1
    return 0


def _show(fmt, data, pool):
    from mtg_data.analyze import format_view

    view, mine = format_view.build(fmt, data, pool=pool), card_rules.mine(data)
    print(f"{fmt}: {len(view['questions']) or 'no'} question{'s' * (len(view['questions']) != 1)} worth asking")
    for q in view["questions"]:
        print(f"  {ask(q)} It decides {q['moves']} points of what's being played.")
    if mine:
        print("Settled here, newest first:")
        for i, r in enumerate(mine, 1):
            print(f"  {i}. {card_rules.describe(r)} ({r.get('ruled', '')})")
    print(f"Shipped with the plugin: {len(card_rules.shipped())} (config/archetype_rules.json)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
