"""
card_rules: what a person has settled about which deck is which.

mtgtop8's editors, melee's organizers and MTGO's players don't draw the same line between two decks, and a list named
after its closest neighbours inherits whichever line they drew. Phill, 2026-12-25: "Dimir Uldaros plays Uldaros and
Superior Spider-Man. Dimir Control does not play Superior Spider-Man." The sources had been filing 126 lists of the one
under the other, and the page had one deck where there were two.

A rule is about one name, and is one of these:

    plays      a list playing every card in `plays`, and called one of `from` or anything in that colour `family`, is this
               deck. With `unnamed`, so is one that nobody named and that's like nothing anybody did
    same_as    those other names are this deck
    not_same   those other names aren't, however alike the cards look: asked once, and not again
    never      a list playing any of these isn't, whatever it was called
    theme      a build of the deck that plays the cards in `plays`: still the one deck, and worth showing apart

`called` is the name it had when the rule was made, where that's a name the tool gave it.

They come from two places: config/archetype_rules.json ships, and deck_rules.json sits with a format's data and holds what
was answered on the Format page or with `python mtg.py deck-rule`. The second is read first, so a person can overrule the
first. A ruling on one list (archetype_overrides.json) still wins over both: it's about that list.
"""

import json
import os

from mtg_data.core import store
from mtg_data.core.paths import CONFIG_DIR
from mtg_data.core.stats import spelling

SHIPPED = os.path.join(CONFIG_DIR, "archetype_rules.json")
MINE = "deck_rules.json"
KINDS = ("same_as", "not_same", "theme", "never", "plays")  # looked for in this order: a theme has `plays` too


class NotARule(ValueError):
    """What was asked for can't be done. The message says why, to the person who asked."""


def front(card):
    return card.split(" // ")[0].strip().lower()


def kind(rule):
    return next((k for k in KINDS if rule.get(k)), None)


def shipped():
    with open(SHIPPED, encoding="utf-8") as fh:
        return json.load(fh)["rules"]


def mine(data_dir):
    return store.read(os.path.join(data_dir, MINE), {}).get("rules", []) if data_dir else []


class Rules:
    """The rules for one format's data. settle() is asked about every list, so what it needs is worked out once."""

    def __init__(self, data_dir=None, rules=None):
        self.rules = [*mine(data_dir), *shipped()] if rules is None else rules
        self._same, self._plays, self._never, self._differ, self._called = {}, [], {}, set(), {}
        for r in self.rules:
            k = kind(r)
            if r.get("called"):
                self._called.setdefault(r["called"], r["name"])
            if k == "same_as":
                for other in r["same_as"]:
                    self._same.setdefault(spelling(other), r["name"])
            elif k == "plays":
                self._plays.append((r["name"], {spelling(x) for x in r.get("from", ())}, (r.get("family") or "").lower(),
                                    {front(c) for c in r["plays"]}, bool(r.get("unnamed"))))  # fmt: skip
            elif k == "not_same":
                self._differ.update(frozenset((spelling(r["name"]), spelling(other))) for other in r["not_same"])
            elif k == "never":
                self._never.setdefault(r["name"], set()).update(front(c) for c in r["never"])

    def one_name(self, name):
        """The name with "these are the same deck" applied, however many steps that takes."""
        seen = set()
        while name and spelling(name) in self._same and name not in seen:
            seen.add(name)
            name = self._same[spelling(name)]
        return name

    def settle(self, name, main):
        """The name a list goes by once the rules have had their say: the same one, another, or None for a name its
        cards rule out. A list with no name comes back as it was, and one with no cards has only its name to go on."""
        name = self.one_name(name)
        if not name or not main:
            return name
        cards = {front(c) for c in main}
        for new, given, family, plays, _unnamed in self._plays:
            if (spelling(name) in given or family and name.split()[0].lower() == family) and plays <= cards:
                return self.one_name(new)
        return None if self._never.get(name, set()) & cards else name

    def unnamed(self, main):
        """The name for a list that nobody named and nothing named is like, or None."""
        cards = {front(c) for c in main or ()}
        return next((self.one_name(new) for new, _given, _family, plays, unnamed in self._plays if unnamed and plays <= cards), None)

    def renamed(self, name):
        """What a deck goes by since a person renamed it, or None: a saved name has to find its deck again."""
        return self.one_name(self._called[name]) if name in self._called else None

    def differ(self, a, b):
        """Has a person said these two names are two decks?"""
        return frozenset((spelling(a), spelling(b))) in self._differ

    def themes(self, name):
        """[(what the build is called, the cards that make it)] for a deck."""
        mine = [r for r in self.rules if kind(r) == "theme" and self.one_name(r["name"]) == name]
        return [(r["theme"], [front(c) for c in r["plays"]]) for r in mine]


def settle(name, main, data_dir=None):
    return Rules(data_dir).settle(name, main)


def check(rule):
    """The rule with only what a rule can have, or NotARule saying what's wrong with it."""
    keep = {k: rule[k] for k in ("name", "plays", "from", "family", "unnamed", "same_as", "not_same", "never", "theme", "called") if rule.get(k)}
    if not isinstance(keep.get("name"), str) or not keep["name"].strip():
        raise NotARule("a rule needs the deck's name")
    if len(keep["name"]) > 60:
        raise NotARule("a deck's name can be 60 characters at most")
    keep["name"] = " ".join(keep["name"].split())
    for k in ("plays", "from", "same_as", "not_same", "never"):
        if k in keep and not (isinstance(keep[k], list) and all(isinstance(x, str) and x.strip() for x in keep[k])):
            raise NotARule(f"{k} is a list of names")
    if kind(keep) is None:
        raise NotARule("a rule needs same_as, not_same, never, or the cards a list plays")
    if kind(keep) == "theme" and not keep.get("plays"):
        raise NotARule("a theme needs the cards that make it")
    if kind(keep) == "plays" and not (keep.get("from") or keep.get("family") or keep.get("unnamed")):
        raise NotARule("say which name the lists go by now (from), which colours (family), or that they have none (unnamed)")
    if any(spelling(x) == spelling(keep["name"]) for x in [*keep.get("same_as", ()), *keep.get("not_same", ())]):
        raise NotARule("that's the same name twice")
    return keep


def add(data_dir, rule, when):
    """Keep a rule with the format's data. Returns it as kept. The newest is read first, so a second answer to the same
    question replaces the first in effect."""
    rule = dict(check(rule), ruled=when)
    store.write(os.path.join(data_dir, MINE), {"rules": [rule, *mine(data_dir)]})
    return rule


def undo(data_dir, i=0):
    """Take back one of the kept rules, the newest by default. Returns it."""
    have = mine(data_dir)
    if not 0 <= i < len(have):
        raise NotARule("there's no rule like that to take back")
    gone = have.pop(i)
    store.write(os.path.join(data_dir, MINE), {"rules": have})
    return gone


def describe(rule):
    k, cards = kind(rule), " and ".join(rule.get("plays") or rule.get("never") or ())
    if k == "same_as":
        return f"{', '.join(rule['same_as'])} is {rule['name']}"
    if k == "not_same":
        return f"{rule['name']} and {', '.join(rule['not_same'])} are different decks"
    if k == "theme":
        return f"{rule['name']} with {cards} is its {rule['theme']} build"
    if k == "never":
        return f"{rule['name']} never plays {' or '.join(rule['never'])}"
    whose = [*rule.get("from", ()), *([f"any {rule['family']} deck"] if rule.get("family") else []), *(["an unnamed deck"] if rule.get("unnamed") else [])]
    return f"{' or '.join(whose)} with {cards} is {rule['name']}"
