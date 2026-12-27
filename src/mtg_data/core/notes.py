"""
A format's notes: Markdown files in its notes folder, listed, read and changed for Matchup Lab's Notes page.

They're ordinary files and stay where they were, so Obsidian or any editor still opens them. None is needed: until 4.3.0 the only
way to read a note or change one was a second program.

Two hands write in them. A refresh rewrites its own parts (a deck's `## Matchup data`, the numbers of a snapshot) and whole notes
of its own (the play profile, the logs). Everything else is somebody's words. This module knows which is which, so the page can
let one be edited and say of the other that it isn't worth it, and so a refresh replaces its own part and nothing around it.
Until 4.3.0 a refresh cut a deck's note off at the first heading that began with Matchup data and wrote its table there. A
section written below the table went at the next refresh, and so did the numbers frozen when a ban landed.
"""

import datetime as dt
import hashlib
import os
import re

from mtg_data.core import bin as bin_
from mtg_data.core import store
from mtg_data.core.stats import spelling

DECKS, WEEKS = "Archetypes", "Snapshots"
LIVE = "Matchup data"
SNAPSHOT_HEADS = ("Headline", "Tier list", "Most-played decks", "Biggest matchup edges", "High-volume decks without an archetype file", "Data caveats")
WEEKLY = re.compile(r"\d{4}-\d\d-\d\d \(")
LOGS = re.compile(r"(\[C\] (Data Refresh|Standings-Only Events|Unnamed Shells .*)|melee_win_rate_tracker|mtgo_\w*deck_log|mtgtop8_[\w-]+_event_log)\.md")
MOST = 2**20  # bytes. A note is a few kilobytes
KINDS = ("deck", "review", "profile", "snapshot", "report", "other", "log")


class NotDone(ValueError):
    """Something to say to whoever asked, as a sentence."""


class Changed(NotDone):
    """The note isn't what it was when it was read."""


# ------------------------------------------------------------------------------------------------- one note's parts


def split(text):
    """(front matter, [(heading or None, text)]): the parts of a note, which put together again are the note. The first part is what comes
    before any `## ` heading. One inside a code block isn't a heading."""
    m = re.match(r"---\r?\n.*?\r?\n---[ \t]*(\r?\n|$)", text, re.S)
    front = m.group() if m else ""
    parts, fence = [[None, ""]], None
    for line in text[len(front) :].splitlines(keepends=True):
        f = re.match(r"\s{0,3}(```+|~~~+)", line)
        if f:
            fence = None if fence and f.group(1).startswith(fence) else fence or f.group(1)
        h = None if fence else re.match(r"## +(.+?)\s*#*\s*$", line)
        if h:
            parts.append([h.group(1), ""])
        parts[-1][1] += line
    return front, [tuple(p) for p in parts]


def _join(front, parts):
    return front + "".join(p[1] for p in parts)


def _end(text):
    """Text that a heading can follow."""
    return text.rstrip() + "\n\n" if text.strip() else ""


def _tail(raw):
    """The rule and blank lines at the end of a part: they separate it from the next one and aren't what it says."""
    return re.search(r"(\s*\n---[ \t]*)?\s*$", raw).group()


def set_part(text, heading, new):
    """The note with its part under this exact heading replaced, and nothing else touched. Added at the end when it has none."""
    front, parts = split(text)
    for i, (h, raw) in enumerate(parts):
        if h == heading:
            last = i == len(parts) - 1
            parts[i] = (h, new.rstrip() + ("\n" if last else _tail(raw) if raw.strip() != f"## {heading}" else "\n\n"))
            return _join(front, parts)
    return _join(front, parts).rstrip() + "\n\n---\n\n" + new.rstrip() + "\n"


def keep_own(old, new, tools):
    """new, with the parts of old that whoever is writing new didn't write: tools(heading) says which ones it does."""
    own = [raw for h, raw in split(old)[1] if h and not tools(h)]
    return new.rstrip() + "\n\n" + "".join(map(_end, own)).rstrip() + "\n" if own else new


def is_snapshot_part(heading):
    return heading is None or heading.startswith(SNAPSHOT_HEADS)


def _tools(kind, id_):
    """Which parts of this note a refresh writes: a function of the heading, None for the part above them all."""
    if kind in ("profile", "log"):
        return lambda h: True
    if kind == "deck":
        return lambda h: h == LIVE
    if kind == "snapshot":
        return (lambda h: h is None or bool(WEEKLY.match(h))) if id_.startswith(WEEKS) else is_snapshot_part
    return lambda h: False


# ------------------------------------------------------------------------------------------------- the list


def kind_of(id_):
    folder, name = os.path.split(id_)
    if folder == DECKS:
        return "deck" if name.startswith("[C] ") else "other"
    if folder == WEEKS or name.startswith("[C] Meta Snapshot"):
        return "snapshot"
    if re.match(r"(\[C\] )?VOD Review\b", name):
        return "review"
    if re.fullmatch(r"\[C\] Play Profile( - .+)?\.md", name):
        return "profile"
    if name.startswith("[C] matchup-lab "):
        return "report"
    return "log" if LOGS.fullmatch(name) else "other"


def title_of(id_):
    return re.sub(r"^\[C\]\s*", "", os.path.basename(id_)[:-3]).strip()


def file_name(deck):
    """What a deck's note is called. A commander by its front face, and no character that a file name can't have."""
    name = " + ".join(p.split(" // ")[0].strip() for p in deck.split(" + "))
    return "[C] " + " ".join(re.sub(r"[^\w .,'()+&-]", "-", name).split()) + ".md"


def _ids(folder):
    for sub in ("", DECKS, WEEKS):
        try:
            names = os.listdir(os.path.join(folder, sub))
        except OSError:
            continue
        for n in sorted(names):
            if n.endswith(".md") and not n.startswith("."):
                yield f"{sub}/{n}" if sub else n


def _path(folder, id_):
    """The file a page's request names. Only one that's on the list: an id is somebody else's text until then."""
    if id_ not in set(_ids(folder)):
        raise NotDone("That note isn't there any more.")
    return os.path.join(folder, *id_.split("/"))


_seen = {}  # path -> (when it changed, its size, its text): the list reads every note, and few of them have changed


def _text(path):
    st = os.stat(path)
    had = _seen.get(path)
    if not had or had[:2] != (st.st_mtime_ns, st.st_size):
        if st.st_size > MOST:
            raise NotDone("It's too long to show here.")
        with open(path, encoding="utf-8-sig", newline="") as fh:
            had = _seen[path] = (st.st_mtime_ns, st.st_size, fh.read())
    return had[2]


def _plain(md):
    """A line of Markdown as a person would say it."""
    md = re.sub(r"!?\[\[+(?:\[C\] ?)?([^\]|]*)(?:\|([^\]]*))?\]+", lambda m: m.group(2) or m.group(1), md)
    md = re.sub(r"\[([^\]]*)\]\([^)]*\)", r"\1", md)
    return re.sub(r"[*_`|]+", "", md).strip()


def lead(text):
    """The first thing a note says, in a line: skipping its title, its tables and the numbers a refresh puts there."""
    for h, raw in split(text)[1]:
        if h == LIVE:
            continue
        for para in re.split(r"\n\s*\n", raw.replace("\r", "")):
            para = " ".join(x for x in para.splitlines() if not re.match(r"\s*(#|\||---|```|>|[-*] |\d+\. )", x)).strip()
            if len(para) > 25:
                return _plain(para)[:220]
    return ""


def listing(folder):
    """Every note, as dict(id, kind, title, edited, written, size, lead, tool): tool is True when all of it is a refresh's."""
    out = []
    for id_ in _ids(folder):
        path, kind = os.path.join(folder, *id_.split("/")), kind_of(id_)
        try:
            st, text = os.stat(path), _text(path)
        except (OSError, ValueError):  # in the cloud and not on this PC, or not text
            out.append(dict(id=id_, kind=kind, title=title_of(id_), edited=None, size=0, lead="It won't open on this PC.", tool=True, written=None, closed=True))
            continue
        out.append(dict(id=id_, kind=kind, title=title_of(id_), edited=dt.datetime.fromtimestamp(st.st_mtime).isoformat(timespec="seconds"),
                        size=len(text), lead=lead(text), tool=kind in ("profile", "log"), written=_written(id_, kind, split(text)[0], path)))  # fmt: skip
    return out


def find(folder, q):
    """{id: the words around the first place it says q}, any case. A note whose title matches is in it too."""
    want, out = " ".join(q.lower().split()), {}
    if len(want) < 2:
        return out
    for id_ in _ids(folder):
        try:
            text = "\n".join(raw for _h, raw in split(_text(os.path.join(folder, *id_.split("/"))))[1])
            text = " ".join(_plain(re.sub(r"^\s*((#{1,6}|[-*+>]|\d+[.)])\s+|[|:-]+\s*$)", "", text, flags=re.M)).split())
        except (OSError, ValueError):
            text = ""
        at = text.lower().find(want)
        if at >= 0:
            a = max(0, text.rfind(" ", 0, max(0, at - 40)) + 1)
            out[id_] = ("…" if a else "") + text[a : at + len(want) + 90]
        elif want in title_of(id_).lower():
            out[id_] = ""
    return out


# ------------------------------------------------------------------------------------------------- reading and writing one


def _facts(front):
    return {m.group(1): m.group(2).strip().strip('"') for m in re.finditer(r"^([\w-]+):[ \t]*(.+?)\r?$", front, re.M)}


def _written(id_, kind, front, path):
    """The day somebody last wrote in it, or None: a refresh changes a deck's file twice a week, so for one of those the file's own
    date says nothing and save() keeps it in the front matter."""
    said = _facts(front).get("written")
    if said or kind in ("deck", "snapshot", "profile", "log"):
        return said
    m = re.search(r"\d{4}-\d\d-\d\d", os.path.basename(id_)) if kind == "review" else None
    return m.group() if m else dt.date.fromtimestamp(os.path.getmtime(path)).isoformat()


def _stamped(front, day):
    """The front matter with its date and the day it was written in."""
    front = re.sub(r"^date:.*$", f"date: {day}", front, count=1, flags=re.M)
    if re.search(r"^written:", front, re.M):
        return re.sub(r"^written:.*$", f"written: {day}", front, count=1, flags=re.M)
    return re.sub(r"\n---[ \t]*(\n|$)", lambda m: f"\nwritten: {day}{m.group()}", front, count=1)


def _version(front, parts, tools):
    """What the parts a person writes say. A refresh that only changed its own doesn't get in the way of an edit."""
    mine = re.sub(r"^(date|written):.*$", "", front, flags=re.M) + "".join(raw for h, raw in parts if not tools(h))
    return hashlib.sha256("\n".join(x.rstrip() for x in mine.splitlines()).strip().encode()).hexdigest()[:16]


def read(folder, id_):
    """One note: dict(id, kind, title, facts, parts, whole, version, edited, path). parts: dict(heading, text, tool)."""
    path = _path(folder, id_)
    text, kind = _text(path), kind_of(id_)
    tools = _tools(kind, id_)
    front, parts = split(text.replace("\r\n", "\n"))
    return dict(
        id=id_, kind=kind, title=title_of(id_), facts=_facts(front), version=_version(front, parts, tools), path=path,
        parts=[dict(heading=h, text=raw, tool=tools(h)) for h, raw in parts],
        whole="".join(f"## {h}\n\n" if tools(h) and h else "" if tools(h) else raw for h, raw in parts).lstrip("\n"),
        edited=dt.datetime.fromtimestamp(os.path.getmtime(path)).isoformat(timespec="seconds"), written=_written(id_, kind, front, path),
    )  # fmt: skip


def save(folder, id_, version, text, part=None):
    """Change a note's words: one part of it (its place in read's parts; empty text takes it out; one past the last adds one), or the
    whole of it, where a part that's a refresh's is only its heading. Raises Changed when the note has moved on from version."""
    path = _path(folder, id_)
    raw, kind = _text(path), kind_of(id_)
    tools = _tools(kind, id_)
    front, parts = split(raw.replace("\r\n", "\n"))
    if _version(front, parts, tools) != version:
        raise Changed("This note changed while you were writing: another window, another program or the other PC saved it. Copy your text, then reload the note.")
    text = text.replace("\r\n", "\n")
    if len(text) > MOST:
        raise NotDone("That's far longer than a note.")
    if part is None:
        parts = _whole(parts, text, tools)
    elif not 0 <= part <= len(parts):
        raise NotDone("That part of the note isn't there.")
    elif part == len(parts):
        if any(tools(h) for h, _raw in split(text)[1] if h):
            raise NotDone(f"A refresh writes the part called {LIVE}. Call this one something else.")
        parts = _added(parts, _end(text), tools if kind == "deck" else lambda h: False)
    else:
        if tools(parts[part][0]):
            raise NotDone("A refresh writes that part, and would write over yours.")
        if any(tools(h) for h, _raw in split(text)[1] if h):
            raise NotDone("A refresh writes a part with that name. Call this one something else.")
        last = part == len(parts) - 1
        parts[part] = (parts[part][0], "" if not text.strip() else _start(parts) * (part == 0) + text.strip("\n").rstrip() + ("\n" if last else _tail(parts[part][1]) or "\n\n"))
    out = _join(_stamped(front, dt.date.today().isoformat()), parts).rstrip() + "\n"
    store.write_text(path, out, "\r\n" if "\r\n" in raw else "\n")
    return read(folder, id_)


def _start(parts):
    """The blank lines between a note's front matter and its first word."""
    return parts[0][1][: len(parts[0][1]) - len(parts[0][1].lstrip("\n"))]


def _added(parts, text, tools):
    """A new part goes above the numbers at the end of a deck's note, where a reader meets it first, and last in any other."""
    at = next((i for i, (h, _raw) in enumerate(parts) if h and tools(h) and all(tools(x) for x, _r in parts[i:])), len(parts))
    before, rule = parts[:at], ""
    if before and before[-1][1].strip():
        rule = "---\n\n" if "---" in _tail(before[-1][1]) and at < len(parts) else ""  # the rule above the numbers stays above them
        words = before[-1][1]
        before[-1] = (before[-1][0], _end(words[: len(words) - len(_tail(words))] if rule else words))
    return [*before, (None, text + rule), *parts[at:]]


def _whole(parts, text, tools):
    """The parts of a note somebody has written all of, with a refresh's own put back under their headings."""
    theirs = {h: raw for h, raw in parts if h and tools(h)}
    out = []
    for h, raw in split(_start(parts) + text.lstrip("\n"))[1]:
        if h and tools(h):
            if raw.split("\n", 1)[-1].strip().strip("-").strip():
                raise NotDone(f"A refresh writes everything under {h}. Put what you wrote there under a heading of its own.")
            if h in theirs:
                out.append((h, _end(theirs.pop(h))))
            continue
        out.append((h, raw))
    top = [raw for h, raw in parts[:1] if tools(None)]  # a snapshot's title and its numbers' dates
    if top:
        out = [(None, top[0]), *out]
    if theirs and out:
        out[-1] = (out[-1][0], _end(out[-1][1]))
    return out + [(h, _end(raw)) for h, raw in theirs.items()]


def new(folder, title, kind="note", fmt="Standard", numbers=None):
    """Start a note. A deck's gets the headings the others have, and its numbers when there are any. Returns it as read does."""
    title = " ".join(str(title or "").split())
    if not title:
        raise NotDone("Give the note a name.")
    today = dt.date.today().isoformat()
    slug = re.sub(r"[^a-z0-9]+", "-", fmt.lower())
    if kind == "deck":
        id_, tags = f"{DECKS}/{file_name(title)}", f"[mtg, {slug}, archetype]"
        name = title_of(id_)
        body = f"# {name}\n\n## Game plan\n\n## Key cards\n\n## Sideboard notes\n" + (f"\n---\n\n{numbers.rstrip()}\n" if numbers else "")
        front = f"---\ntype: note\ndate: {today}\nwritten: {today}\narchetype: {name}\ntags: {tags}\n---\n\n"
    else:
        name = " ".join(re.sub(r'[\\/:*?"<>|\x00-\x1f]', "-", title).split()).strip(". ")[:120]
        if not name or name.startswith("[C]"):
            raise NotDone("Give the note a name of its own.")
        id_ = f"{name}.md"
        front, body = f"---\ntype: note\ndate: {today}\nwritten: {today}\ntags: [mtg, {slug}]\n---\n\n", f"# {title}\n"
    if any(x.lower() == id_.lower() for x in _ids(folder)):
        raise NotDone(f"There's a note called {title_of(id_)} already.")
    store.write_text(os.path.join(folder, *id_.split("/")), front + body)
    return read(folder, id_)


def for_deck(folder, deck):
    """The id of a deck's note, or None."""
    want = spelling(title_of(file_name(deck)))
    return next((x for x in _ids(folder) if kind_of(x) == "deck" and spelling(title_of(x)) == want), None)


def delete(folder, id_):
    """To the bin. Returns what it's called there."""
    _path(folder, id_)
    return bin_.drop(folder, [id_], title_of(id_))


def rename(folder, id_, title):
    """Call a note something else, and point the notes that link to it at the new name, as Obsidian does. Returns its new id."""
    old, kind = _path(folder, id_), kind_of(id_)
    title = " ".join(str(title or "").split())
    if kind in ("profile", "log", "snapshot"):
        raise NotDone("A refresh writes this one, and finds it by its name.")
    if not title or title.startswith("[C]"):
        raise NotDone("Give the note a name.")
    here, name = os.path.split(id_)
    new_name = file_name(title) if kind == "deck" else ("[C] " if name.startswith("[C] ") else "") + re.sub(r'[\\/:*?"<>|]', "-", title)[:120].strip(". ") + ".md"
    new_id = f"{here}/{new_name}" if here else new_name
    if new_id == id_:
        return id_
    if any(x.lower() == new_id.lower() != id_.lower() for x in _ids(folder)):
        raise NotDone(f"There's a note called {title_of(new_id)} already.")
    store.move(old, os.path.join(folder, *new_id.split("/")))
    link = re.compile(r"\[\[" + re.escape(name[:-3]) + r"(?=[\]|#])")
    for other in _ids(folder):
        path = os.path.join(folder, *other.split("/"))
        try:
            text = _text(path)
        except (OSError, ValueError):
            continue
        if link.search(text):
            store.write_text(path, link.sub(lambda m: "[[" + new_name[:-3], text).replace("\r\n", "\n"), "\r\n" if "\r\n" in text else "\n")
    return new_id
