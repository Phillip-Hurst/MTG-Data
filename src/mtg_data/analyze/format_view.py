"""
The format at a glance: what's being played, what's winning, what beats what, and how sure any of it is.

    python mtg.py format-view --format Standard                  the table, on the console
    python mtg.py format-view --format Standard --since last     the era before this one as well
    python mtg.py format-view --format Standard --csv out        decks, matchups and events as CSV files

The Format page of Matchup Lab shows the same numbers (sim/lab_server.py asks build() for them).

The events and lists come from analyze/pool.py, which Matchup Lab and deck-sim read too.

Four things here differ from the older reports, and each is a mistake a reader would otherwise make:

    now         the share of the last two weeks, beside the whole window's. A set's first big event can hold most of its
                results for a month after nobody plays that field any more.
    share       counts players, not matches. A deck that wins keeps playing rounds, so a share of matches flatters it.
    range       allows for one pilot playing many rounds. Ten rounds by one player say less than one round by ten.
    estimate    pulls a win rate toward the field's by how little is behind it. The 2026-11-23 tier list put nine decks
                in its top tier, and six of them had ranges that reached down to 51% or lower: the top of any table
                sorted on raw win rate is where the small samples are.

Matchups get the same treatment: the estimate starts from the two decks' overall strength and moves with the matches
they've played against each other.
"""

import argparse
import collections
import csv
import datetime as dt
import glob
import json
import math
import os
import re
import sys

from mtg_data.analyze import builds
from mtg_data.analyze import pool as pools
from mtg_data.classify import card_rules
from mtg_data.core import cardnames, left_out, store
from mtg_data.core import era as mtg_era
from mtg_data.core import events as event_index
from mtg_data.core.paths import CONFIG_DIR, ROOT_DIR, resolve_data_dir
from mtg_data.core.stats import only_colours, spelling, wilson_interval
from mtg_data.sim import formats

SHOW_SHARE = 1.0  # % of players: decks under it, and under SHOW_MATCHES, are summed as Other
SHOW_LISTS = 1.5  # or this share of the named published lists
SHOW_MATCHES = 40
MAX_DECKS = 40
TOP_CUT_FROM = 32  # events this size have a top 8 worth counting
DAY = r"\d{4}-\d\d-\d\d"
STALE_DAYS = 14
USUAL_SPREAD = 0.035  # how far a format's decks usually stray from 50%: one standard deviation
SURE = 85  # %: when naming by likeness agrees with known names less often than this, the page warns rather than notes
THIN_MATCHES = 400  # fewer decided matches than this in the window and the page says so


# ------------------------------------------------------------------------------------------------- the arithmetic


def effective(clusters):
    """(wins, losses, matches this sample is worth) from [(wins, losses)] per pilot. Pilots who win or lose together make a
    sample worth fewer matches than it has; it's never counted as worth more."""
    w, l = sum(c[0] for c in clusters), sum(c[1] for c in clusters)
    n, k = w + l, len(clusters)
    if n == 0:
        return 0, 0, 0.0
    p = w / n
    if k < 2 or p in (0, 1):
        return w, l, float(min(n, 2 * k))
    var = sum((cw - p * (cw + cl)) ** 2 for cw, cl in clusters) / n**2 * k / (k - 1)
    return w, l, float(min(n, p * (1 - p) / var)) if var > 0 else float(n)


def interval(w, l, worth):
    """The 95% range of a win rate whose sample is worth `worth` matches, in percent."""
    n = w + l
    if not n or not worth:
        return 0.0, 100.0
    return wilson_interval(w / n * worth, l / n * worth)


def spread(rates):
    """How far decks' true win rates differ from each other, as a variance, from [(rate, matches worth)]: each possible
    spread weighted by how well it explains the results, and by how usual it is. A method that only compares the scatter
    with what luck gives (DerSimonian and Laird's) was swamped by the many decks with a handful of matches: it read
    Standard's Star Trek results as 1.5 points, where this reads 3.0, and two eras together, with 5 times the matches, 3.3."""
    rates = [(p, n) for p, n in rates if n >= 5]
    if len(rates) < 3:
        return USUAL_SPREAD**2
    grid, score = [i / 1000 for i in range(2, 121, 2)], []
    for t in grid:
        ws = [1 / (t * t + 0.25 / n) for _p, n in rates]
        mean = sum(w * p for w, (p, _n) in zip(ws, rates, strict=True)) / sum(ws)
        fit = sum(0.5 * math.log(w) - 0.5 * w * (p - mean) ** 2 for w, (p, _n) in zip(ws, rates, strict=True))
        score.append(fit - 0.5 * math.log(sum(ws)) + math.log(t) - t * t / (2 * USUAL_SPREAD**2))
    top = max(score)
    ws = [math.exp(x - top) for x in score]
    return sum(w * t * t for w, t in zip(ws, grid, strict=True)) / sum(ws)


def shrink(p, n, tau2, centre=0.5):
    """(estimate, its standard error): p pulled toward centre by how little n is behind it."""
    if n <= 0:
        return centre, math.sqrt(tau2)
    var = 0.25 / n
    k = tau2 / (tau2 + var)
    return centre + k * (p - centre), math.sqrt(tau2 * var / (tau2 + var))


def _logit(p):
    p = min(0.98, max(0.02, p))
    return math.log(p / (1 - p))


def expected(a, b):
    """What a deck that wins at rate a against the field should win against one that wins at rate b."""
    return 1 / (1 + math.exp(_logit(b) - _logit(a)))


def matchup(w, l, k, a, b):
    """(estimate, its standard error) for a deck against another: w wins and l losses between them, and the two decks'
    (estimate, standard error) against the field, worth k matches as a guess. A guess built on two uncertain strengths is
    less sure than k matches would be, so their errors come through by as much as the guess still counts."""
    m, n = expected(a[0], b[0]), w + l
    p = (w + k * m) / (n + k)
    lean = k / (n + k)
    return p, math.sqrt(p * (1 - p) / (n + k + 1) + lean**2 * (a[1] ** 2 + b[1] ** 2))


def above_half(est, se):
    """The chance the true rate is over 50%."""
    return 0.5 * (1 + math.erf((est - 0.5) / (se * math.sqrt(2)))) if se > 0 else float(est > 0.5)


# ------------------------------------------------------------------------------------------------- reading the pool


def _published(fmt, since, until):
    """Match results between decks kept in config/real_results_<format>.json: ([(a, b, a wins, b wins)], file) or ([], None)."""
    path = os.path.join(CONFIG_DIR, f"real_results_{fmt.lower().replace(' ', '-')}.json")
    try:
        with open(path, encoding="utf-8") as fh:
            d = json.load(fh)
    except (OSError, ValueError):
        return [], None
    if d.get("to", "") < since or (until and d.get("from", "") >= until):
        return [], dict(d, outside=True)
    return [tuple(m[:4]) for m in d.get("matches", [])], d


WINDOWS = ("era", "last", "month", "all")  # the ones with a name; any date does too
_first = {}  # a store of lists -> (when it last changed, its oldest event)


def asked(since):
    """Is this a stretch of time a reader can ask for?"""
    return since in WINDOWS or mtg_era.parse_date(since) is not None


def oldest(fmt, data_dir):
    """The day of the oldest result or list on file, or None."""
    try:
        days = [e.get("date") or "" for e in event_index.load(data_dir, fmt).values()]
    except store.Unreadable:  # the page says so elsewhere
        days = []
    for path in glob.glob(os.path.join(data_dir, "mtgo_*latest.json")) + glob.glob(os.path.join(data_dir, "mtgtop8_*_events.json")):
        try:
            stamp = os.stat(path).st_mtime_ns
            if _first.get(path, (None,))[0] != stamp:
                _first[path] = stamp, min((d for e in store.read(path, []) if re.fullmatch(DAY, d := e.get("date") or "")), default="")
        except (OSError, store.Unreadable):
            continue
        days.append(_first[path][1])
    return min((d for d in days if re.fullmatch(DAY, d)), default=None)


def windows(fmt, data_dir=None):
    """The stretches a reader can ask for: this era, then further back one set or ban at a time for as long as there's
    something on file, all of it, and the last four weeks."""
    if data_dir:
        mtg_era.DATA_DIR = data_dir  # sets_seen.json and a format's own bans.json live there
    now, *past = mtg_era.eras(fmt)
    first = oldest(fmt, data_dir) if data_dir else None
    out = [dict(id="era", since=now["start_str"], label=now["label"][:1].upper() + now["label"][1:], why=now["reason"])]
    month = (dt.date.today() - dt.timedelta(weeks=4)).isoformat()
    if (dt.date.fromisoformat(month) - now["start"].date()).days >= 7:  # any closer and it's the era again
        out.append(dict(id="month", since=month, label="The last four weeks", why=""))
    for i, e in enumerate(past):
        if i and (not first or e["start_str"] <= first):  # nothing on file is older than this, so it's all of it
            break
        opened = " and ".join(filter(None, (e["set_name"] if "set" in e["anchor"] else "", "a ban list change" if e["ban"] else "")))
        out.append(dict(id="last" if not i else e["start_str"], since=e["start_str"], label=f"Since {e['start_str']}: {opened} on",
                        why=f"{('Two', 'Three', 'Four', 'Five', 'Six')[i] if i < 5 else i + 2} eras together: more results, some from before the format last changed"))  # fmt: skip
    if first and first < out[-1]["since"]:
        out.append(dict(id="all", since=first, label=f"Everything on file, since {first}", why="Every result on file, across every change to the format"))
    ships = _published(fmt, "", None)[1]  # results kept in config/, when every stretch above starts after they end
    if ships and ships.get("to", "") < min(w["since"] for w in out):
        out.append(dict(id=ships["from"], since=ships["from"], label=f"Since {ships['from']}: the last results on file",
                        why=f"Played {ships['from']} to {ships['to']}, before the last change to the format"))  # fmt: skip
    return out


# ------------------------------------------------------------------------------------------------- putting it together


def window(fmt, data_dir, since):
    """(the stretch asked for, every stretch on offer). since: a window id, a date, or None for the era."""
    ws = windows(fmt, data_dir)
    win = next((w for w in ws if w["id"] == (since or "era")), None)
    if win is None and since in WINDOWS:  # one that isn't on offer today: "all" when the last one goes back that far
        win = max(ws, key=lambda w: w["since"]) if since == "month" else min(ws, key=lambda w: w["since"])
    return win or dict(id=since, since=since, label=f"Since {since}", why=""), ws


def read(fmt, data_dir=None, since=None, until=None, level="all", memo=None):
    """The pool behind a view: hand it to build() and deck() to read the files once."""
    data_dir = data_dir or resolve_data_dir(fmt, ROOT_DIR)
    return pools.load(data_dir, fmt, window(fmt, data_dir, since)[0]["since"], until, level, memo)


def slug(fmt):
    return fmt.lower().replace(" ", "-")


def tables(view):
    """The counts behind a view, by deck, for the reports that print them: (games, wins, losses, draws, mirrors, beat).
    games counts seats, so a mirror is two; beat[a][b] is how often a beat b."""
    games, wins, losses, draws, mirrors = ({} for _ in range(5))
    for r in view["decks"]:
        d = r["name"]
        wins[d], losses[d], draws[d], mirrors[d] = r["wins"], r["losses"], r["draws"], 2 * r["mirrors"]
        games[d] = r["wins"] + r["losses"] + r["draws"] + mirrors[d]
    beat = {a: collections.Counter({b: c[0] for b, c in row.items() if a != b and c[0]}) for a, row in view["grid"].items()}
    return games, wins, losses, draws, mirrors, beat


def report(fmt, data_dir=None, since=None):
    """The view the written reports are made from: the Format page's own, with every deck in it. Until 4.1.0
    winrate-analysis, matchup-matrix, update-archetypes and build-baseline counted melee.gg alone, by their own
    arithmetic: on 2026-12-24 they had Boros Pixie as the most played deck of a 679-match format, while the page had it
    at 0.5% of the last two weeks of a 2,276-match one."""
    data_dir = data_dir or resolve_data_dir(fmt, ROOT_DIR)
    pool = read(fmt, data_dir, since)
    return build(fmt, data_dir, since, pool=pool, every=True), pool


def sources_line(view):
    """One line saying what a report was made from."""
    t = view["totals"]
    line = (f"{t['matches']:,} decided {view['format']} matches from {t['events']} events since {view['window']['since']}: "
            f"{t['paper']['events']} paper (newest {t['paper']['newest'] or 'none'}) and {t['mtgo']['events']} MTGO "
            f"(newest {t['mtgo']['newest'] or 'none'})")
    return line + ". The same pool and the same numbers as the Format page."


def build(fmt, data_dir=None, since=None, until=None, level="all", today=None, pool=None, every=False, keep=()):
    """Everything the page shows, as plain data. since: a date, or a window id from windows(). level: whose results, one of
    pool.SOURCES. every: keep the decks too rare for the page. keep: names to keep however rare: somebody's playing it."""
    data_dir = data_dir or resolve_data_dir(fmt, ROOT_DIR)
    today = today or dt.date.today().isoformat()
    win, ws = window(fmt, data_dir, since)
    since = win["since"]
    pool = pool or pools.load(data_dir, fmt, since, until, level)
    entries, events, lists, notes = pool.entries, pool.events, pool.lists, pool.notes
    pairs, published = _published(fmt, since, until) if level != "mtgo" else ([], None)

    names = collections.Counter(e["deck"] for e in entries.values())
    for m in pool.matches + pool.bracket:
        names[m[3]] += 1
        names[m[5]] += 1
    names.update(x.name for x in lists)
    for a, b, _w, _l in pairs:
        names[a] += 1
        names[b] += 1
    names.pop(None, None)
    one = pools.one_spelling(names)  # the pool has done its own; this is for the published counts

    # deck -> pilot -> [won, lost]. One pilot is one sample however many events they play: MTGO has people who play daily.
    clusters = collections.defaultdict(lambda: collections.defaultdict(lambda: [0, 0]))
    split = collections.defaultdict(lambda: dict(paper=[0, 0], mtgo=[0, 0]))
    head = collections.defaultdict(lambda: [0, 0])  # (a, b) -> [a's wins, b's wins]
    draws, mirrors = collections.Counter(), collections.Counter()
    decided = 0
    for tid, _date, p1, d1, p2, d2, how in pool.matches:
        d1, d2 = one[d1], one[d2]
        where = "mtgo" if events[tid]["level"] == "mtgo" else "paper"
        if how == "mirror" or d1 == d2:
            mirrors[d1] += 1
            continue
        if how == "draw":
            draws[d1] += 1
            draws[d2] += 1
            continue
        decided += 1
        won, lost = ((d1, p1), (d2, p2)) if how == "p1" else ((d2, p2), (d1, p1))
        clusters[won[0]][won[1].lower()][0] += 1
        clusters[lost[0]][lost[1].lower()][1] += 1
        split[won[0]][where][0] += 1
        split[lost[0]][where][1] += 1
        head[won[0], lost[0]][0] += 1
        head[lost[0], won[0]][1] += 1
    for m in pool.bracket:  # their records, below, already count these: here they say who beat whom
        d1, d2 = one[m[3]], one[m[5]]
        if d1 != d2:
            head[d1, d2][0] += 1
            head[d2, d1][1] += 1
    won_online = 0
    for _tid, who, d, w, l in pool.records:
        d = one[d]
        for i, k in enumerate((w, l)):
            clusters[d][who.lower()][i] += k
            split[d]["mtgo"][i] += k
        won_online += w
    decided += won_online
    now = pools.now(pool)
    late = _late(pool, one, now["since"]) if now else {}
    from mtg_data.analyze import prep  # which reads this module

    told = {one.get(r["name"], r["name"]) for r in (prep.moved(pool, now) or {}).get("decks", [])}
    totals = {}
    for d, by in clusters.items():
        totals[d] = effective([tuple(c) for c in by.values()])
    for a, b, w, l in pairs:  # published head to head counts: no pilots recorded, so nothing to correct for
        a, b = one[a], one[b]
        decided += w + l
        for x, y, xw, yw in ((a, b, w, l), (b, a, l, w)):
            split[x]["paper"][0] += xw
            split[x]["paper"][1] += yw
            head[x, y][0] += xw
            head[x, y][1] += yw
            tw, tl, tn = totals.get(x, (0, 0, 0.0))
            totals[x] = (tw + xw, tl + yw, tn + xw + yw)

    base, share_from = pools.field(pool)
    base = _fold(base, one)
    field = _fold(collections.Counter(e["deck"] for e in entries.values() if e["deck"]), one)
    unnamed = sum(1 for e in entries.values() if not e["deck"])
    online_lists = [x for x in lists if x.site != "melee"]
    seen_lists = _fold(collections.Counter(x.name for x in online_lists if x.name), one)
    lists_unnamed = sum(1 for x in online_lists if not x.name)
    total = sum(base.values()) or 1

    tau2 = spread([(w / (w + l), n) for w, l, n in totals.values() if w + l])
    est = {d: shrink(w / (w + l) if w + l else 0.5, n, tau2) for d, (w, l, n) in totals.items()}
    weeks = _weeks(entries, pools.countable(online_lists), one, now["of"] if now else share_from)
    cuts, cut_rate = _cuts(entries, events, one)
    had = collections.Counter(x.name for x in lists if x.name)
    guessed = collections.Counter(x.name for x in lists if x.name and not x.sure)

    rows = []
    online = sum(seen_lists.values()) if sum(seen_lists.values()) >= 60 else 0
    for d in set(base) | set(totals) | set(seen_lists):
        w, l, n = totals.get(d, (0, 0, 0.0))
        share = 100 * base[d] / total
        # a deck that's all over MTGO belongs in the table before it has a paper result
        popular = online and 100 * seen_lists[d] / online >= SHOW_LISTS or now and now["share"].get(d, 0) >= SHOW_LISTS
        rare = share < SHOW_SHARE and w + l < SHOW_MATCHES and not popular
        if rare and not every and d not in keep:
            continue
        e, se = est.get(d, (0.5, math.sqrt(tau2)))
        lo, hi = interval(w, l, n)
        slo, shi = wilson_interval(base[d], total - base[d])
        rows.append(dict(
            name=d, vague=only_colours(d), players=field[d], lists=seen_lists[d], share=round(share, 1),
            share_lo=round(slo, 1), share_hi=round(shi, 1), wins=w, losses=l, draws=draws[d], mirrors=mirrors[d],
            worth=round(n), rate=round(100 * w / (w + l), 1) if w + l else None, lo=round(lo, 1), hi=round(hi, 1),
            est=round(100 * e, 1), se=round(100 * se, 1), good=round(100 * above_half(e, se)) if w + l else None,
            paper=split[d]["paper"], mtgo=split[d]["mtgo"], late=late.get(d, [0, 0]) if now else None,
            now=round(now["share"].get(d, 0), 1) if now else None,
            move=round(now["share"].get(d, 0) - now["was"].get(d, 0), 1) if now and now["was"] else None,
            told=d in told, cuts=cuts[d][0], cut_of=cuts[d][1], weeks=[x.get(d, 0) for _w, _n, x in weeks],
            guess=round(100 * guessed[d] / had[d]) if had[d] else 0, made=pool.working.get(d), rare=rare,
        ))  # fmt: skip
    rows.sort(key=lambda r: (-r["share"], -r["lists"], r["name"]))
    rows = rows if every else rows[:MAX_DECKS] + [r for r in rows[MAX_DECKS:] if r["name"] in keep]
    shown = [r["name"] for r in rows]

    # Measured from the page's own decks, whoever's asking: a rare deck somebody looked at moved every estimate on it.
    k = _matchup_prior(head, est, [r["name"] for r in [r for r in rows if not r["rare"]][:MAX_DECKS]])
    grid = {}
    unknown = (0.5, math.sqrt(tau2))
    for a in shown:
        for b in shown:
            w, l = head.get((a, b), (0, 0))
            p, se = matchup(w, l, k, est.get(a, unknown), est.get(b, unknown)) if a != b else (0.5, 0.0)
            grid.setdefault(a, {})[b] = [w, l, round(100 * p, 1), round(100 * se, 1)]

    dates = [e["date"] for e in events.values()]
    sizes = collections.Counter("mtgo" if events[t]["level"] == "mtgo" else "paper" for t, _w in entries)
    out = dict(
        format=fmt, players=(formats.profile(fmt) or {}).get("players", 2), built=dt.datetime.now().isoformat(timespec="seconds"), window=win, windows=ws, until=until, level=level,
        share_from=share_from, now={k: now[k] for k in ("since", "n", "before", "of")} if now else None,
        totals=dict(events=len(events), players=sum(field.values()) + unnamed, people=len({who.lower() for _t, who in entries}),
                    unnamed=unnamed, matches=decided, average=_average(totals),
                    paper=dict(events=sum(e["level"] != "mtgo" for e in events.values()), players=sizes["paper"],
                               newest=max((e["date"] for e in events.values() if e["level"] != "mtgo"), default=None)),
                    mtgo=dict(events=sum(e["level"] == "mtgo" for e in events.values()), players=sizes["mtgo"],
                              whole=sum(e["level"] == "mtgo" and e["whole"] for e in events.values()),
                              largest=max((e["players"] or 0 for e in events.values() if e["level"] == "mtgo" and e["whole"]), default=0),
                              newest=max((e["date"] for e in events.values() if e["level"] == "mtgo"), default=None)),
                    lists=len(online_lists), lists_unnamed=lists_unnamed, lists_alike=pool.alike,
                    alike_agrees=pool.agrees and pool.agrees[0], alike_answers=pool.agrees and pool.agrees[1],
                    other=round(100 * sum(base[d] for d in base if d not in shown) / total, 1),
                    newest=max(dates, default=None), newest_list=max((x.date for x in online_lists), default=None),
                    cut_rate=round(100 * cut_rate, 1)),
        decks=rows, grid=grid, weeks=[dict(start=w, n=n) for w, n, _x in weeks],
        **on_file(pool, data_dir),
        left_out={k: n for k, n in notes.items() if k in ("outside the window", "ruled out by the validator")}, undated=pool.undated,
        unreadable=[k.partition(": ")[2] for k in notes if k.startswith("unreadable: ")], no_paper="no paper" in notes,
        never_validated=notes["never validated"],
        published=None if not published or published.get("outside") else dict(
            sources=published.get("sources", []), start=published.get("from"), end=published.get("to")),
        model=dict(spread=round(100 * math.sqrt(tau2), 1), matchup_prior=round(k)),
    )  # fmt: skip
    out.update(_names(fmt, pool, now, data_dir))
    out["warnings"] = _warnings(out, data_dir, today)
    return out


def on_file(pool, data_dir):
    """Every event on file: events are the ones with match results, others the ones that only have lists, and kept_out the
    ones somebody has left out."""
    rows, names = collections.Counter(), {}
    for x in pool.lists:
        rows[x.event_url.lower()] += 1
        names.setdefault(x.event_url.lower(), x)
    played = [dict(e, lists=rows.pop(e["url"].lower(), 0)) for e in pool.events.values()]
    others = [dict(id=x.event_url, name=f"MTGO {x.event}" if x.site == "mtgo" else x.event, date=x.date, players=x.of, matches=0, whole=False,
                   level="league" if pools.league(x) else x.site, url=x.event_url, lists=rows[u]) for u, x in names.items() if u in rows and u]  # fmt: skip
    def newest(e):
        return e["date"], e["players"] or 0, e["name"]
    return dict(events=sorted(played, key=lambda e: newest(e)[:2], reverse=True), others=sorted(others, key=newest, reverse=True) if pool.source == "all" else [],
                kept_out=sorted(left_out.load(data_dir).values(), key=lambda e: (e["when"], e["date"]), reverse=True))  # fmt: skip


def event(pool, id_, data_dir):
    """One event up close: who played what and how they did, the best first. by_hand: a person has named that list."""
    hand, want = pools._by_hand(data_dir), str(id_).lower()
    ev = next((e for e in pool.events.values() if e["id"].lower() == want), None)
    url = (ev["url"] if ev else str(id_)).lower()
    got = {}
    for x in pool.lists:
        if x.event_url.lower() == url:
            place = "" if pools.league(x) else re.sub(r"\s*-\s*", "–", x.place)
            got[x.player.strip().lower(), x.url.lower()] = dict(player=x.player, deck=x.name, place=place, record="5-0" if pools.league(x) else "", url=x.url,
                                                                cards=bool(x.main), guess=not x.sure)  # fmt: skip
            ev = ev or dict(id=str(id_), name=x.event, date=x.date, players=x.of, matches=0, url=x.event_url, level=x.site, whole=False)
    for (tid, who), e in pool.entries.items():
        if ev and tid == ev["id"]:
            key = who.strip().lower(), (e["url"] or "").lower()
            row = got.setdefault(key, dict(player=who, deck=e["deck"], place="", record="", url=e["url"], cards=bool(e["main"]), guess=False))
            row.update(place=str(e["rank"]) if e.get("rank") else row["place"], record=e.get("record") or row["record"])
    if ev is None:
        raise ValueError("that event isn't in these results")

    def best(r):
        m = re.match(r"\d+", r["place"])
        return int(m.group()) if m else 9999, r["player"].lower()

    rows = [dict(r, by_hand=(r["url"] or "").lower() in hand) for r in sorted(got.values(), key=best)]
    return dict(event=ev, rows=rows, decks=[n for n, _k in collections.Counter(r["deck"] for r in rows if r["deck"]).most_common()])


def _names(fmt, pool, now, data_dir):
    """What the page says about the names themselves: the ones that look like one deck, the ones that hold two builds, and
    the few questions worth a person's time."""
    if pools.is_commander(fmt):  # a deck is its commander there, whatever else is in it
        return dict(alike=[], builds={}, questions=[], merged={}, rules=[])
    alike = [x for x in pools.lookalikes(pool.lists) if not (pool.rules and pool.rules.differ(x[1], x[2]))]
    recent = [x for x in pools.countable(pool.lists) if now and x.name and x.site != "melee" and x.date >= now["since"]]
    two = builds.look(pool, pool.cards, recent)
    return dict(alike=[list(x) for x in alike], builds=two, questions=builds.questions(two, alike, now), merged=pool.merged,
                rules=[card_rules.describe(r) for r in card_rules.mine(data_dir)])  # fmt: skip


def _fold(counter, one):
    out = collections.Counter()
    for d, n in counter.items():
        out[one[d]] += n
    return out


def _matchup_prior(head, est, shown):
    """How many matches the two decks' overall strength is worth as a guess at their matchup: many when real matchups land
    close to it, few when they stray. How far they stray is measured from this format's matches, starting from 7 points
    either way: a dozen thin matchups can't settle it alone."""
    num, den = 400 * 0.07**2, 400.0
    for i, a in enumerate(shown):
        for b in shown[i + 1 :]:
            w, l = head.get((a, b), (0, 0))
            n = w + l
            if n < 8:
                continue
            m = expected(est.get(a, (0.5, 0))[0], est.get(b, (0.5, 0))[0])
            num += n * ((w / n - m) ** 2 - m * (1 - m) / n)
            den += n
    return min(120.0, max(12.0, 0.25 / max(num / den, 1e-6) - 1))


def _late(pool, one, since):
    """{deck: [won, lost] since a day}. Four-Color Control was 214-174 over Star Trek on 2026-12-26, and 49-60 in the two weeks
    a player would go by."""
    out = collections.defaultdict(lambda: [0, 0])
    for _tid, date, _p1, d1, _p2, d2, how in pool.matches:
        if date >= since and how in ("p1", "p2") and one[d1] != one[d2]:
            out[one[d1]][how == "p2"] += 1
            out[one[d2]][how == "p1"] += 1
    for tid, _who, d, w, l in pool.records:
        if pool.events[tid]["date"] >= since:
            out[one[d]][0] += w
            out[one[d]][1] += l
    return dict(out)


def _average(totals):
    """What the decks here win between them, in %. It isn't 50: MTGO leaves out its events' last few players, and a deck with
    no name has no row, and both lose more than they win."""
    w, l = (sum(t[i] for t in totals.values()) for i in (0, 1))
    return round(100 * w / (w + l), 1) if w + l else None


def _weeks(entries, lists, one, share_from):
    """[(week's Monday, decks that week, {deck: % of them})], the last eight."""
    by = collections.defaultdict(collections.Counter)
    rows = ((e["date"], e["deck"]) for e in entries.values()) if share_from == "players" else ((x.date, x.name) for x in lists)
    for date, deck in rows:
        if deck:
            d = dt.date.fromisoformat(date)
            by[(d - dt.timedelta(days=d.weekday())).isoformat()][one[deck]] += 1
    out = []
    for w in sorted(by)[-8:]:
        n = sum(by[w].values())
        out.append((w, n, {d: round(100 * k / n, 1) for d, k in by[w].items()}))
    return out


def _cuts(entries, events, one):
    """{deck: [top 8s, players]} over events with a top 8 worth counting, and the field's rate."""
    out = collections.defaultdict(lambda: [0, 0])
    size = collections.Counter(t for t, _p in entries)
    ranked = {t for (t, _p), e in entries.items() if e.get("rank")}
    top = all_ = 0
    for (tid, _p), e in entries.items():
        if size[tid] < TOP_CUT_FROM or tid not in ranked or tid not in events:
            continue
        all_ += 1
        top += (e.get("rank") or 99) <= 8
        if e["deck"]:
            out[one[e["deck"]]][1] += 1
            out[one[e["deck"]]][0] += (e.get("rank") or 99) <= 8
    return out, top / all_ if all_ else 0.0


def _warnings(v, data_dir, today):
    """What a reader has to know before quoting a number, worst first."""
    out, t = [], v["totals"]
    age = lambda d: (dt.date.fromisoformat(today) - dt.date.fromisoformat(d)).days
    for source, st in sorted(event_index.load_status(data_dir).items()):
        if not st.get("ok"):
            ran, good = st.get("ran") or "", st.get("last_ok") or ""
            since = "" if not good else f" An earlier one that day, at {good[11:16]}, worked." if good[:10] == ran[:10] else (
                f" Its last good run was {good[:10]}.")  # fmt: skip
            out.append(dict(kind="bad", text=f"The last {source} fetch failed on {st.get('ran', '')[:10]}: {st.get('detail')}.{since}"))
        elif st.get("gap"):
            out.append(dict(kind="warn", text=f"On {st.get('ran', '')[:10]} {st['gap']}. Run: python mtg.py refresh --format \"{v['format']}\""))
    for name in v["unreadable"]:
        out.append(dict(kind="bad", text=f"{name} is on disk but can't be read, so nothing in it is counted here. Restore it, or move "
                                         "it aside and scrape again."))  # fmt: skip
    if v["no_paper"]:
        out.append(dict(kind="bad", text="No paper results are counted until that's fixed: they need it to know which events belong, when "
                                         "they were played and what the decks are called."))  # fmt: skip
    if v["never_validated"]:
        out.append(dict(kind="bad", text=f"The {v['never_validated']} paper events here were never checked for the right format and era: "
                                         f"python mtg.py validate-events --format \"{v['format']}\""))  # fmt: skip
    newest = max(filter(None, (t["newest"], t["newest_list"])), default=None)
    if newest is None:
        out.append(dict(kind="bad", text=f"Nothing in this window. Scrape {v['format']}, or pick a wider window."))
        return out
    if t["newest"] and age(t["newest"]) > STALE_DAYS and v["until"] is None:
        out.append(dict(kind="warn", text=f"The newest event with match results was played {t['newest']}, {age(t['newest'])} days ago."
                                          + (" The last two weeks here are the two before that." if v["now"] else "")))  # fmt: skip
    elif t["paper"]["newest"] and age(t["paper"]["newest"]) > STALE_DAYS and v["until"] is None:
        out.append(dict(kind="warn", text=f"The newest paper event was played {t['paper']['newest']}, {age(t['paper']['newest'])} days ago. Every "
                                          "result since is from MTGO."))  # fmt: skip
    online = sum(sum(d["mtgo"]) for d in v["decks"])
    if t["mtgo"]["whole"] and online > sum(sum(d["paper"]) for d in v["decks"]):
        alone = " Read paper alone with the From box." if t["paper"]["events"] else ""
        out.append(dict(kind="info", text=f"Most of these records are from {t['mtgo']['whole']} MTGO events of up to {t['mtgo']['largest']} players, "
                                          f"the only ones that publish nearly everybody.{alone}"))  # fmt: skip
    if t["average"] and t["average"] >= 50.5:
        out.append(dict(kind="info", text=f"The average deck here wins {t['average']}%, not 50%: the few players MTGO leaves out finished last, and "
                                          "lists with no name lose more than they win."))  # fmt: skip
    if not t["matches"]:
        out.append(dict(kind="info", text="No match results in this window, so there are no win rates: only what's being played."))
    elif t["matches"] < THIN_MATCHES:
        out.append(dict(kind="warn", text=f"Only {t['matches']:,} decided matches in this window. Trust the ranges, not the order."))
    if t["players"] and t["unnamed"] / t["players"] > 0.1:
        out.append(dict(kind="warn", text=f"{t['unnamed']:,} of {t['players']:,} entries have no deck on record, and aren't in any share."))
    if t["lists"] and t["lists_unnamed"] / t["lists"] > 0.25:
        out.append(dict(kind="warn", text=f"{t['lists_unnamed']:,} of {t['lists']:,} MTGO lists match no known deck. The references are "
                                          "behind the format: run build-mtgtop8-baseline, then classify-decks."))  # fmt: skip
    if t["lists_alike"]:
        sure = (f" Tried on the lists other people named, that gives the same name {t['alike_agrees']}% of the time, and none for "
                f"{100 - t['alike_answers']}% of them.") if t["alike_agrees"] else ""  # fmt: skip
        used = "MTGO records are filed under those names. Paper ones keep the name the event gave, unless it only gave colors or the cards are another deck's." if t["mtgo"]["players"] else "Win rates don't use them."
        sound = t["alike_agrees"] is None or t["alike_agrees"] >= SURE
        out.append(dict(kind="info" if sound else "warn", text=f"{t['lists_alike']:,} of {t['lists']:,} published lists came with no deck name and took "
                                          f"the closest named list's from the same era.{sure} {used}"))  # fmt: skip
    if v["share_from"] == "lists":
        out.append(dict(kind="info", text="Share counts published lists here, which are mostly top finishes: what's winning, not the whole field."))
    vague = sum(d["share"] for d in v["decks"] if d["vague"])
    if vague >= 5:
        out.append(dict(kind="info", text=f"{vague:.0f}% of the field is named by its colours alone. Those rows hold more than one deck."))
    if v["undated"]:
        out.append(dict(kind="info", text=f"{len(v['undated'])} scraped event(s) have no date on record and are left out. Run "
                                          f"melee-scraper --dates-only {' '.join(v['undated'])}"))  # fmt: skip
    return out


# ------------------------------------------------------------------------------------------------- one deck, and the field


def deck(fmt, name, view, data_dir=None, limit=400, pool=None):
    """One deck up close: its usual list (how many decks play each card, and how many copies), one real list to build, and
    its best finishes."""
    if pool is None:
        data_dir = data_dir or resolve_data_dir(fmt, ROOT_DIR)
        pool = pools.load(data_dir, fmt, view["window"]["since"], view.get("until"), view.get("level", "all"))
    want = spelling(name)
    mine = [x for x in pool.lists if x.name and spelling(x.name) == want]
    built = sorted((x for x in mine if x.main), key=lambda x: x.date, reverse=True)
    best, seen = [], set()
    for (tid, who), e in pool.entries.items():
        if e["deck"] and spelling(e["deck"]) == want and e.get("rank"):
            ev = pool.events[tid]
            seen.add((e["url"] or "").lower())
            best.append(dict(rank=e["rank"], place=str(e["rank"]), of=ev["players"], record=e.get("record") or "", player=who, event=ev["name"],
                             date=ev["date"], level=ev["level"], url=e["url"] or ev["url"], list=bool(e["main"])))  # fmt: skip
    for x in mine:
        league = pools.league(x)  # a place there is a line on the page: everybody on it went 5-0
        m = None if league else re.match(r"\d+", x.place)
        if x.site != "melee" and x.url.lower() not in seen:
            best.append(dict(rank=int(m.group()) if m else None, place="" if league else re.sub(r"\s*-\s*", "–", x.place), of=x.of,
                             record="5-0" if league else "", player=x.player, event=x.event, date=x.date,
                             level="mtgo" if x.site == "mtgo" else "event", url=x.url, list=bool(x.main)))  # fmt: skip
    order = {"pro": 0, "major": 1, "event": 2, "mtgo": 2}
    best.sort(key=lambda b: b["date"], reverse=True)
    best.sort(key=lambda b: (order[b["level"]], b["rank"] or 999))
    two = builds.sides(pool, mine[0].name, pool.cards)[1] if mine and not pools.is_commander(fmt) else []
    return dict(name=name, builds=[stock(sorted(rows, key=lambda x: x.date, reverse=True)[:limit]) for _l, _p, rows in two], lists=len(built), main=_consensus([x.main for x in built[:limit]]),
                side=_consensus([x.side for x in built[:limit]]), best=best[:25], stock=stock(built[:limit]))  # fmt: skip


def stock(lists):
    """The list to build when you want to play against a deck: a real one, the closest of them all to the rest. An average
    of many lists is a pile nobody has registered."""
    whole = [x for x in lists if sum(x.main.values()) >= 60 and (sum(x.side.values()) in (0, 1, 2, 15))]
    whole = ([x for x in whole if sum(x.side.values()) == 15] or whole)[:150]  # the newest: enough to know the middle
    if not whole:
        return None
    cards = [pools.tokens(x.main) | {("side", *t) for t in pools.tokens(x.side)} for x in whole]
    fit = [sum(len(a & b) for b in cards) / len(cards) / max(1, len(a)) for a in cards]
    i = max(range(len(whole)), key=lambda i: (round(fit[i], 4), whole[i].date))
    x = whole[i]
    return dict(player=x.player, event=x.event, date=x.date, place=x.place, url=x.url, main=x.main, side=x.side,
                text=as_text(x.main, x.side), mtgo=as_text(*({cardnames.mtgo(c): n for c, n in b.items()} for b in (x.main, x.side))),
                like=round(100 * fit[i]), of=len(whole))  # fmt: skip


def as_text(main, side):
    """A list as Arena, MTGO, Moxfield and Matchup Lab all read it. MTGO wants its own names for some cards."""
    rows = [f"{n} {c}" for c, n in main.items()]
    return "\n".join(rows + (["", "Sideboard"] + [f"{n} {c}" for c, n in side.items()] if side else [])) + "\n"


def _consensus(boards):
    """[{card, in (% of lists), copies (average when played)}], most played first."""
    boards = [b for b in boards if b]
    if not boards:
        return []
    n, seen, copies = len(boards), collections.Counter(), collections.Counter()
    for b in boards:
        fronts = collections.Counter()  # one site prints both faces of a card and another one: it's one card
        for card, k in b.items():
            fronts[pools.front(card)] += int(k)
        for card, k in fronts.items():
            seen[card] += 1
            copies[card] += k
    out = [dict(card=c, share=round(100 * s / n), copies=round(copies[c] / s, 1)) for c, s in seen.items() if s / n >= 0.1]
    return sorted(out, key=lambda x: (-x["share"], -x["copies"], x["card"]))


def against(view, field):
    """[(deck, expected win %, its standard error)] against a field {deck: share}, best first: each matchup's estimate, weighted
    by how often it's met. The page does the same sum as its sliders move. How strong the deck itself is comes into every
    one of its matchups, so that part of the error adds up straight; the rest is each matchup's own."""
    tot = sum(v for v in field.values() if v > 0) or 1
    own, k = {d["name"]: d["se"] for d in view.get("decks", [])}, view.get("model", {}).get("matchup_prior", 0)
    out = []
    for a, row in view["grid"].items():
        parts = [(v / tot, row[b], k / (row[b][0] + row[b][1] + k) if k and b != a else 0) for b, v in field.items() if v > 0 and b in row]
        if parts:
            seen, s = sum(w for w, _c, _lean in parts), own.get(a, 0)
            shared = (s * sum(w * lean for w, _c, lean in parts)) ** 2
            rest = sum(w * w * max(0, c[3] ** 2 - (lean * s) ** 2) for w, c, lean in parts)
            out.append((a, sum(w * c[2] for w, c, _lean in parts) / seen, math.sqrt(shared + rest) / seen))
    return sorted(out, key=lambda x: -x[1])


def write_csv(view, folder):
    """decks.csv, matchups.csv and events.csv, for a spreadsheet."""
    os.makedirs(folder, exist_ok=True)
    tag = slug(view["format"])
    paths = []

    def write(kind, head, rows):
        path = os.path.join(folder, f"{tag}_{kind}.csv")
        with open(path, "w", newline="", encoding="utf-8-sig") as fh:  # the mark tells Excel it's UTF-8
            w = csv.writer(fh)
            w.writerow(head)
            w.writerows(rows)
        paths.append(path)

    keys = ("name", "players", "lists", "share", "share_lo", "share_hi", "wins", "losses", "draws", "mirrors", "rate", "lo",
            "hi", "est", "good", "cuts", "cut_of", "now", "move")  # fmt: skip
    write("decks", (*keys, "paper_wins", "paper_losses", "mtgo_wins", "mtgo_losses", "recent_wins", "recent_losses"),
          [[*(d[k] for k in keys), *d["paper"], *d["mtgo"], *(d["late"] or ("", ""))] for d in view["decks"]])  # fmt: skip
    write("matchups", ("deck", "opponent", "wins", "losses", "estimate", "standard_error"),
          [[a, b, *c] for a, row in view["grid"].items() for b, c in row.items() if a != b])  # fmt: skip
    write("events", ("id", "date", "name", "level", "players", "matches", "url"),
          [[e[k] for k in ("id", "date", "name", "level", "players", "matches", "url")] for e in view["events"]])  # fmt: skip
    return paths


def console(v):
    t = v["totals"]
    out = [f"{v['format']}: {v['window']['label']}",
           f"  {t['events']} events, {t['players']:,} entries by {t['people']:,} players, {t['matches']:,} decided matches, "
           f"{t['lists']:,} published lists"]  # fmt: skip
    out += [f"  {'!' if w['kind'] != 'info' else '-'} {w['text']}" for w in v["warnings"]]
    if v["now"]:
        out.append(f"  - now: share of the {v['now']['n']:,} {v['now']['of']} since {v['now']['since']}, its move on the weeks before (* where it's "
                   "more than luck would do), and the record since then")  # fmt: skip
    if v["decks"]:
        out += ["", f"  {'deck':<34}{'share':>7}{'now':>13}{'now W-L':>9}{'W-L':>11}{'win %':>8}{'95% range':>12}{'estimate':>10}{'over 50%':>10}{'top 8s':>9}"]
    for d in sorted(v["decks"], key=lambda d: -(d["now"] or 0)):  # busiest lately first, as on the page
        rec = f"{d['wins']}-{d['losses']}" if d["rate"] is not None else ""
        rng = f"{d['lo']:.0f}-{d['hi']:.0f}" if d["rate"] is not None else ""
        cut = f"{d['cuts']}/{d['cut_of']}" if d["cut_of"] else ""
        late = f"{d['late'][0]}-{d['late'][1]}" if d["late"] and sum(d["late"]) else ""
        now = f"{d['now']:.1f}%" + (f" {d['move']:+.1f}{'*' if d['told'] else ' '}" if d["move"] is not None else "") if d["now"] is not None else ""
        out.append(f"  {d['name'][:33]:<34}{d['share']:>6.1f}%{now:>13}{late:>9}{rec:>11}{d['rate'] if d['rate'] is not None else '':>8}{rng:>12}"
                   f"{d['est'] if d['rate'] is not None else '':>10}{str(d['good']) + '%' if d['good'] is not None else '':>10}{cut:>9}")  # fmt: skip
    return "\n".join(out)


def main(argv=None):
    p = argparse.ArgumentParser(prog="mtg format-view", description=__doc__.split("\n\n")[0],
                                formatter_class=argparse.RawDescriptionHelpFormatter)  # fmt: skip
    p.add_argument("--format", default=os.environ.get("MTG_FORMAT", "Standard"))
    p.add_argument("--since", default="era", help="era (default), last (this era and the one before), month, all, or YYYY-MM-DD")
    p.add_argument("--level", choices=pools.SOURCES, default="all",
                   help="whose results: all, paper (melee.gg), top (pro and major paper events) or mtgo")  # fmt: skip
    p.add_argument("--csv", metavar="DIR", help="also write decks, matchups and events as CSV")
    p.add_argument("--json", action="store_true", help="print everything as JSON instead")
    a = p.parse_args(argv)
    if formats.profile(a.format) is None:
        p.error(f"no format called {a.format!r}. Known: {', '.join(formats.known())}")
    since = a.since
    if not asked(since):
        p.error(f"--since takes era, last, month, all or a date like 2026-11-10, not {since!r}")
    view = build(a.format, since=since, level=a.level)
    print(json.dumps(view, ensure_ascii=False) if a.json else console(view))
    if a.csv:
        for path in write_csv(view, a.csv):
            print(f"  wrote {path}", file=sys.stderr if a.json else sys.stdout)
    return 0 if view["decks"] else 1


if __name__ == "__main__":
    sys.exit(main())
