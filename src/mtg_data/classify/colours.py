"""
colours: what colours a deck's name says it is, and what its cards say.

A name can't claim a colour the deck doesn't play. With only the current set's references to go by, the classifier read
90 lists of Mono Green Landfall as Selesnya Landfall on 2026-12-26: the two share 85% of their cards, and the 15% is every
white card there is.
"""

import functools
import re

NAMES = {
    "W": "Mono-White", "U": "Mono-Blue", "B": "Mono-Black", "R": "Mono-Red", "G": "Mono-Green", "WU": "Azorius", "UB": "Dimir",
    "BR": "Rakdos", "RG": "Gruul", "WG": "Selesnya", "WB": "Orzhov", "UR": "Izzet", "BG": "Golgari", "WR": "Boros", "UG": "Simic",
    "WUB": "Esper", "UBR": "Grixis", "BRG": "Jund", "WRG": "Naya", "WUG": "Bant", "WBG": "Abzan", "WUR": "Jeskai", "UBG": "Sultai",
    "WBR": "Mardu", "URG": "Temur", "WUBRG": "Five-Color", "": "Colorless",
}  # fmt: skip
_SAYS = {v.lower(): set(k) for k, v in NAMES.items() if k and k != "WUBRG"} | {
    "white": {"W"}, "blue": {"U"}, "black": {"B"}, "red": {"R"}, "green": {"G"}, "ur": {"U", "R"}, "uw": {"U", "W"}, "ub": {"U", "B"},
}  # fmt: skip


def front(card):
    return card.split(" // ")[0].strip()


def facts(card, attrs):
    return attrs.get(card.lower()) or attrs.get(front(card).lower()) or {}


def is_land(card, attrs):
    return "Land" in facts(card, attrs).get("type_line", "")


@functools.cache  # naming one format asks it 1.6 million times, about 100 names
def claimed(name):
    """The colours a deck's name says it is: {"W", "G"} for Selesnya Landfall, nothing for Omniscience Combo."""
    words = re.sub(r"[^a-z]+", " ", re.sub(r"\(.*?\)", "", (name or "").lower())).split()
    if words[:1] == ["mono"]:
        words = words[1:]
    return frozenset(_SAYS.get(words[0], ())) if words else frozenset()


def played(main, side, attrs, sure=False):
    """{colour: copies} over a deck's 75. sure: leave out the cards with another half in another colour. A red deck plays
    Callous Sell-Sword for its red half, and that doesn't make it black."""
    n = {}
    for board in (main, side):
        for card, k in (board or {}).items():
            f = facts(card, attrs)
            if sure and set(f.get("color_identity") or ()) - set(f.get("colors") or ()):
                continue
            for c in facts(card, attrs).get("colors") or ():
                n[c] = n.get(c, 0) + int(k)
    return n


def fits(name, main, side, attrs):
    """False when the name says a colour that none of the 75 cards are. Without card data there's nothing to say."""
    says = claimed(name)
    return not (says and attrs and main) or says <= set(played(main, side, attrs))


def called(lists, attrs):
    """What a group of [main] is called by its colours: the ones its spells come to four copies of a list."""
    n = {}
    for main in lists:
        for c, k in played(main, None, attrs, sure=True).items():
            n[c] = n.get(c, 0) + k
    got = "".join(c for c in "WUBRG" if n.get(c, 0) >= 4 * len(lists))
    return NAMES.get(got) or "Four-Color"
