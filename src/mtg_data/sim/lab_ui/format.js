"use strict";
// The Format page: what's played, what wins, what beats what. The numbers come from analyze/format_view.py by way of
// lab_server.py; the only sums done here are those of "What to play" and "Test plan", which follow what's typed in them.

const $ = (s, el = document) => el.querySelector(s);
const $$ = (s, el = document) => [...el.querySelectorAll(s)];
function h(tag, attrs = {}, ...kids) {
  const el = document.createElement(tag);
  for (const [k, v] of Object.entries(attrs || {})) {
    if (v === null || v === undefined || v === false) continue;
    if (k === "class") el.className = v;
    else if (k === "style") Object.assign(el.style, v);
    else if (k.startsWith("on")) el.addEventListener(k.slice(2), v);
    else el.setAttribute(k, v === true ? "" : v);
  }
  for (const kid of kids.flat()) if (kid !== null && kid !== undefined && kid !== false) el.append(kid instanceof Node ? kid : String(kid));
  return el;
}
const NS = "http://www.w3.org/2000/svg";
function s(tag, attrs, ...kids) {
  const el = document.createElementNS(NS, tag);
  for (const [k, v] of Object.entries(attrs || {})) el.setAttribute(k, v);
  el.append(...kids);
  return el;
}
const fill = (el, ...kids) => el.replaceChildren(...h("div", {}, ...kids).childNodes);  // replaceChildren itself writes "null" for a null
const N = n => Number(n).toLocaleString("en-US");
const P = (x, d = 1) => (x === null || x === undefined ? "" : `${Number(x).toFixed(d)}%`);
const short = n => (n || "").split(" // ")[0];
const keep = { get(k, d) { try { return JSON.parse(localStorage.getItem(k)) ?? d; } catch (e) { return d; } },
               set(k, v) { try { localStorage.setItem(k, JSON.stringify(v)); } catch (e) { /* private window */ } } };

async function api(path, body) {
  let r;
  try {
    r = await fetch(path, body === undefined ? {} : { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body) });
  } catch (e) { throw new Error("The lab server has stopped. Start it again with Matchup Lab.bat, then reload this page."); }
  const data = await r.json().catch(() => null);
  if (!r.ok) throw new Error((data && data.error) || `${r.status} ${r.statusText}`);
  return data;
}
function toast(msg) {
  const t = $("#toast");
  t.textContent = msg; t.className = "toast";
  clearTimeout(toast.timer); toast.timer = setTimeout(() => t.classList.add("hidden"), 7000);
}

const S = { view: null, sort: "now", size: keep.get("fv-size", 14), field: null, asked: 0,
  cards: null, find: "", board: "either", kind: "", order: "either",  // the Cards tab
  mine: null, matches: keep.get("fv-matches", 40) };                 // the Test plan tab

// ------------------------------------------------------------------------------------------ loading
async function boot() {
  const q = new URLSearchParams(location.search);
  try {
    const info = await api("/api/info");
    const all = info.formats.length ? info.formats : ["Standard"];
    $("#format").append(...all.map(f => h("option", { value: f }, f)));
    const want = q.get("format") || keep.get("fv-format", all[0]);
    $("#format").value = all.includes(want) ? want : all[0];
  } catch (e) { return fail(e.message); }
  $("#level").value = keep.get("fv-level", "all");
  if (!$("#level").value) $("#level").value = "all";
  $("#format").addEventListener("change", () => { $("#window").replaceChildren(); load(); });
  $("#window").addEventListener("change", load);
  $("#level").addEventListener("change", load);
  $("#csv").addEventListener("click", exportCsv);
  $$(".tabs button").forEach(b => b.addEventListener("click", () => tab(b.dataset.tab)));
  document.addEventListener("keydown", e => { if (e.key === "Escape") closeDeck(); });
  setInterval(() => fetch("/api/info").catch(() => {}), 60000);  // the server stops when no page has asked anything for a while
  tab(location.hash.slice(1) || "decks");
  load();
}

function tab(name) {
  if (!$(`#tab-${name}`)) name = "decks";
  $$(".tabs button").forEach(b => { b.classList.toggle("on", b.dataset.tab === name); b.setAttribute("aria-selected", b.dataset.tab === name); });
  $$(".tab").forEach(t => t.classList.toggle("on", t.id === `tab-${name}`));
  history.replaceState(null, "", `#${name}`);
}

function fail(text) { $("#fresh").replaceChildren(h("ul", {}, h("li", { class: "bad" }, text))); }

async function load() {
  const fmt = $("#format").value, since = $("#window").value || "era", level = $("#level").value, mine = ++S.asked;
  keep.set("fv-format", fmt); keep.set("fv-level", level);
  closeDeck();
  $("#fresh").replaceChildren(h("span", { class: "muted" }, `Reading ${fmt}…`));
  let v;
  try { v = await api("/api/format-view", { format: fmt, since, level }); } catch (e) { if (mine === S.asked) fail(e.message); return; }
  if (mine !== S.asked) return;
  S.view = v; S.cards = null;
  S.mine = keep.get(`fv-mine-${fmt}`, null);
  $("#window").replaceChildren(...v.windows.map(w => h("option", { value: w.id }, w.label)));
  $("#window").value = v.window.id;
  S.field = null;
  paint();
}

function paint() { fresh(); decks(); matchups(); cards(); field(); plan(); events(); }

function fresh() {
  const v = S.view, t = v.totals, bits = [];
  const part = (k, name) => (t[k].events ? `${N(t[k].events)} ${name}` : "");
  if (t.events) bits.push(h("b", {}, `${N(t.players)} players`), " in ", [part("paper", "paper"), part("mtgo", "MTGO")].filter(Boolean).join(" and "),
    ` event${t.events === 1 ? "" : "s"}, `, h("b", {}, `${N(t.matches)} matches`));
  else if (t.matches) bits.push(h("b", {}, `${N(t.matches)} matches`));
  if (t.lists) bits.push(bits.length ? ", " : "", h("b", {}, `${N(t.lists)} published lists`));
  const newest = [t.newest, t.newest_list].filter(Boolean).sort().pop();
  fill($("#fresh"),
    h("span", { class: "sum" }, ...bits, newest ? `. Newest: ${newest}.` : ""),
    v.window.why ? h("span", { class: "why" }, v.window.why) : null,
    v.warnings.length ? h("ul", {}, v.warnings.map(w => h("li", { class: w.kind }, w.text))) : null);
}

// ------------------------------------------------------------------------------------------ decks
const LO = 35, HI = 65, W = 190;
const X = p => (Math.min(HI, Math.max(LO, p)) - LO) / (HI - LO) * W;
function rangePlot(d) {
  if (d.rate === null) return h("span", { class: "muted" }, "no match results");
  const svg = s("svg", { width: W, height: 20, viewBox: `0 0 ${W} 20`, role: "img",
    "aria-label": `Won ${d.rate}%, 95% range ${d.lo} to ${d.hi}, estimate ${d.est}` });
  svg.append(s("line", { x1: X(50), x2: X(50), y1: 1, y2: 19, stroke: "#4a5366", "stroke-dasharray": "2 3" }),
    s("rect", { x: X(d.lo), y: 8, width: Math.max(2, X(d.hi) - X(d.lo)), height: 4, rx: 2, fill: "#4a5468" }),
    s("line", { x1: X(d.rate), x2: X(d.rate), y1: 5, y2: 15, stroke: "#c9cdd8", "stroke-width": 1.5 }),
    s("circle", { cx: X(d.est), cy: 10, r: 4.5, fill: d.est - 1.96 * d.se > 50 ? "#3dbb7f" : d.est + 1.96 * d.se < 50 ? "#e2605f" : "#e3b553" }));
  return svg;
}
function spark(d, weeks) {
  const pts = d.weeks.map((y, i) => [i, y]).filter((_, i) => weeks[i].n >= 25);
  if (pts.length < 2) return h("span", { class: "muted" }, "");
  const top = Math.max(...pts.map(p => p[1]), 1), w = 64, hgt = 18;
  const xy = pts.map(([, y], i) => `${(i / (pts.length - 1) * (w - 4) + 2).toFixed(1)},${(hgt - 2 - y / top * (hgt - 4)).toFixed(1)}`);
  const a = pts[0][1], b = pts[pts.length - 1][1];
  return s("svg", { width: w, height: hgt, role: "img", "aria-label": `Share by week, ${a}% to ${b}%` },
    s("polyline", { points: xy.join(" "), fill: "none", stroke: "#6aa3ff", "stroke-width": 1.5 }));
}
const SORTS = {
  share: ["Share", d => d.share], now: ["Last 2 weeks", d => d.now ?? -1], est: ["Win rate", d => d.est - (d.rate === null ? 100 : 0)], good: ["Over 50%", d => d.good ?? -1],
  cut: ["Top 8s", d => (d.cut_of >= 8 ? d.cuts / d.cut_of : -1)],
};
function decks() {
  const v = S.view, box = $("#tab-decks");
  if (!v.decks.length) return box.replaceChildren(h("div", { class: "empty" }, "No results in this window. Pick a wider one above, or scrape the format first."));
  const by = v.share_from === "players" ? "of players" : "of published lists";
  const top = Math.max(...v.decks.map(d => d.share));
  const now = v.now, moved = x => (x > 0 ? `+${x.toFixed(1)}` : x.toFixed(1));
  if (!now && S.sort === "now") S.sort = "share";
  const th = (key, cls) => h("th", { class: cls, "aria-sort": S.sort === key ? "descending" : null },
    h("button", { type: "button", class: S.sort === key ? "on" : "", onclick: () => { S.sort = key; decks(); } }, SORTS[key][0]));
  const rows = [...v.decks].sort((a, b) => SORTS[S.sort][1](b) - SORTS[S.sort][1](a) || b.share - a.share);
  fill(box,
    h("p", { class: "lead" }, `Share is ${by}. In the win-rate column the tick is the record as played, the bar its 95% range, and the dot the estimate, `
      + "which leans toward 50% when there's little behind it. Green and red dots are the decks whose results say more than luck would."
      + (now ? ` Last 2 weeks is of the ${N(now.n)} ${now.of === "players" ? "players" : "published lists, mostly winners,"} since ${now.since}, with the change from the weeks before.` : "")),
    h("table", { class: "fmt-t" },
      h("thead", {}, h("tr", {}, h("th", {}, "Deck"), th("share"), now ? th("now", "num") : null, h("th", {}, "By week"), h("th", { class: "num" }, "Record"), th("est"),
        h("th", { class: "num" }, "Estimate"), th("good", "num"), th("cut", "num"))),
      h("tbody", {}, rows.map(d => h("tr", { onclick: () => openDeck(d.name) },
        h("td", {}, h("button", { type: "button", class: "name" }, short(d.name)), d.vague ? h("span", { class: "tag", title: "Organizers typed only the colours: this row holds more than one deck" }, "colours only") : null),
        h("td", { title: `${N(v.share_from === "players" ? d.players : d.lists)} ${v.share_from}; 95% range ${d.share_lo} to ${d.share_hi}%` },
          h("span", { class: "sharebar" }, h("i", { style: { width: `${100 * d.share / top}%` } })), P(d.share)),
        now ? h("td", { class: "num" }, P(d.now), d.move === null ? null : h("span", { class: `move ${d.move > 1.5 ? "up" : d.move < -1.5 ? "down" : "muted"}` }, moved(d.move))) : null,
        h("td", {}, spark(d, v.weeks)),
        h("td", { class: "num", title: halves(d) }, d.rate === null ? "" : `${d.wins}–${d.losses}`),
        h("td", {}, rangePlot(d)),
        h("td", { class: "num" }, d.rate === null ? "" : P(d.est)),
        h("td", { class: "num", title: "The chance this deck really wins more than half its matches" }, d.good === null ? "" : `${d.good}%`),
        h("td", { class: "num", title: d.cut_of ? `${d.cuts} of ${d.cut_of} pilots; the field makes it ${v.totals.cut_rate}% of the time` : "" },
          d.cut_of ? `${d.cuts} of ${d.cut_of}` : "")))) ),
    v.totals.other > 0 ? h("p", { class: "foot" }, `Another ${P(v.totals.other)} is on decks too rare to list.`) : null);
}

const part = ([w, l]) => `${w}–${l} (${(100 * w / (w + l)).toFixed(1)}%)`;
function halves(d) {
  return [["paper", "Paper"], ["mtgo", "MTGO"]].filter(([k]) => d[k][0] + d[k][1]).map(([k, n]) => `${n} ${part(d[k])}`).join(", ");
}

// ------------------------------------------------------------------------------------------ matchups
function shade(p) {
  const d = Math.max(-1, Math.min(1, (p - 50) / 18)), c = d >= 0 ? "61,187,127" : "226,96,95";
  return `rgba(${c},${(0.7 * Math.abs(d)).toFixed(2)})`;
}
function matchups() {
  const v = S.view, box = $("#tab-matchups");
  const names = v.decks.filter(d => d.rate !== null).sort((a, b) => b.wins + b.losses - a.wins - a.losses).slice(0, S.size).map(d => d.name);
  if (names.length < 2) return box.replaceChildren(h("div", { class: "empty" }, "No match results in this window yet, so there are no matchups to show."));
  const pick = h("select", { id: "size", onchange: e => { S.size = +e.target.value; keep.set("fv-size", S.size); matchups(); } },
    [10, 14, 20, 30].map(n => h("option", { value: n, selected: n === S.size }, `${n} most-played decks`)));
  box.replaceChildren(
    h("div", { class: "bar-row" }, h("label", { for: "size" }, "Show"), pick),
    h("p", { class: "lead" }, "How often the row deck beats the column deck. The big number is the estimate: it starts from how strong the two decks are overall "
      + `and moves with their matches against each other, counting for half of it after about ${v.model.matchup_prior}. The record is underneath. Grey numbers have fewer than 10 matches behind them.`),
    h("div", { class: "scroll" }, h("table", { class: "heat" },
      h("thead", {}, h("tr", {}, h("th"), names.map(b => h("th", { scope: "col" }, h("div", {}, short(b)))))),
      h("tbody", {}, names.map(a => h("tr", {}, h("th", { scope: "row" }, short(a)), names.map(b => {
        if (a === b) return h("td", { class: "self" }, "");
        const [w, l, p, se] = v.grid[a][b], n = w + l;
        return h("td", { class: n < 10 ? "thin" : "", style: n < 10 ? {} : { background: shade(p) },
          title: `${short(a)} against ${short(b)}: estimate ${p}% (give or take ${(1.96 * se).toFixed(0)}), ${w} wins and ${l} losses` },
          p.toFixed(0), h("small", {}, n ? `${w}–${l}` : ""));
      })))))));
}

// ------------------------------------------------------------------------------------------ cards
async function cards() {
  const v = S.view, box = $("#tab-cards");
  if (!S.cards) {
    box.replaceChildren(h("p", { class: "muted" }, "Counting cards…"));
    try { S.cards = await api("/api/format-cards", { format: v.format, since: v.window.id, level: v.level }); }
    catch (e) { return box.replaceChildren(h("div", { class: "empty" }, e.message)); }
    if (v !== S.view) return;  // the format or window changed while it was counting
  }
  const k = S.cards;
  if (!k.cards.length) return box.replaceChildren(h("div", { class: "empty" }, "No published lists in this window."));
  const moved = k.cards.some(c => c.change !== null), body = h("tbody"), none = h("p", { class: "foot" });
  const orders = { either: "Most played", up: "Rising", down: "Falling" }, sign = x => (x > 0 ? `+${x.toFixed(1)}` : x.toFixed(1));
  const redo = () => {
    const want = S.find.trim().toLowerCase();
    const rows = k.cards.filter(c => (!want || c.card.toLowerCase().includes(want)) && (!S.kind || c.kind === S.kind) && c[S.board] >= (want ? 0.1 : 2));
    rows.sort((a, b) => (S.order === "up" ? b.change - a.change : S.order === "down" ? a.change - b.change : b[S.board] - a[S.board]) || b.either - a.either);
    body.replaceChildren(...rows.slice(0, 120).map(c => h("tr", {},
      h("td", {}, h("a", { class: "name", href: `https://scryfall.com/search?q=${encodeURIComponent(`!"${c.card}"`)}`, target: "_blank", rel: "noopener" }, c.card),
        h("span", { class: "tag" }, c.kind + (c.mv !== null && c.kind !== "Land" ? ` ${c.mv}` : ""))),
      h("td", { class: "num" }, c.main ? P(c.main) : ""), h("td", { class: "num" }, c.side ? P(c.side) : ""), h("td", { class: "num" }, c.copies.toFixed(1)),
      moved ? h("td", { class: `num ${c.change > 1.5 ? "up" : c.change < -1.5 ? "down" : "muted"}` }, sign(c.change)) : null,
      h("td", { class: "muted" }, c.decks.slice(0, 3).map(d => `${short(d.name)} ${d.plays}%`).join(", ")))));
    none.textContent = rows.length ? (rows.length > 120 ? `The first 120 of ${N(rows.length)}.` : "") : "No card like that in 2% of lists.";
  };
  const pick = (label, key, options) => h("select", { "aria-label": label, onchange: e => { S[key] = e.target.value; redo(); } },
    Object.entries(options).map(([val, text]) => h("option", { value: val, selected: S[key] === val }, text)));
  if (!moved) S.order = "either";
  const kinds = [...new Set(k.cards.map(c => c.kind).filter(Boolean))].sort();
  box.replaceChildren(
    h("p", { class: "lead" }, `Share of the ${N(k.lists)} published lists that play each card. These lists are mostly winners. Copies is the average when it's played, main and side together.`
      + (moved ? ` Change compares the ${N(k.recent)} lists since ${k.since} with the ${N(k.before)} before them, in points.` : "")),
    h("div", { class: "bar-row" }, h("input", { type: "search", placeholder: "Find a card", value: S.find, "aria-label": "Find a card", oninput: e => { S.find = e.target.value; redo(); } }),
      pick("Which board", "board", { either: "Main or side", main: "Maindeck", side: "Sideboard" }),
      pick("Card type", "kind", { "": "Every type", ...Object.fromEntries(kinds.map(x => [x, x])) }), moved ? pick("Order", "order", orders) : null),
    h("table", { class: "fmt-t still" }, h("thead", {}, h("tr", {}, h("th", {}, "Card"), h("th", { class: "num" }, "Main"), h("th", { class: "num" }, "Side"), h("th", { class: "num" }, "Copies"),
      moved ? h("th", { class: "num" }, "Change") : null, h("th", {}, "Most in, and how much of that deck plays it"))), body), none);
  redo();
}

// ------------------------------------------------------------------------------------------ what to play
// The field to start from: the last two weeks' when there's enough of them, else the whole window's.
function baseField(from = S.view.now ? "now" : "share") {
  const f = {}, by = S.view.decks.filter(d => !d.vague && d[from] > 0).sort((a, b) => b[from] - a[from]);
  for (const d of by.slice(0, 12)) f[d.name] = d[from];
  return f;
}
// How much of a matchup's estimate still rests on the two decks' overall strength. That part of the error is shared by
// every matchup a deck has, so across a field it adds up instead of averaging out.
const lean = (a, b) => (a === b ? 0 : S.view.model.matchup_prior / (S.view.grid[a][b][0] + S.view.grid[a][b][1] + S.view.model.matchup_prior));
function rankField(f) {
  const tot = Object.values(f).reduce((a, b) => a + b, 0) || 1, out = [];
  for (const d of S.view.decks) {
    if (d.rate === null || d.vague) continue;
    let p = 0, v = 0, shared = 0, best = null, worst = null;
    for (const [b, w] of Object.entries(f)) {
      if (!w || !S.view.grid[d.name][b]) continue;
      const [, , m, se] = S.view.grid[d.name][b], k = w / tot, own = lean(d.name, b) * d.se;
      p += k * m; shared += k * own; v += k * k * Math.max(0, se * se - own * own);
      if (b !== d.name && k >= 0.03) {
        if (!best || m > best[1]) best = [b, m];
        if (!worst || m < worst[1]) worst = [b, m];
      }
    }
    out.push({ name: d.name, p, se: Math.sqrt(v + shared * shared), best, worst, n: d.wins + d.losses });
  }
  return out.sort((a, b) => b.p - a.p);
}
function field() {
  const v = S.view, box = $("#tab-field");
  if (v.decks.filter(d => d.rate !== null && !d.vague).length < 3)
    return box.replaceChildren(h("div", { class: "empty" }, "This needs match results for at least three decks. Pick a wider window above."));
  S.field = S.field || baseField();
  const out = h("tbody");
  const redo = () => {
    plan();
    if (!Object.values(S.field).some(x => x > 0)) return out.replaceChildren(h("tr", {}, h("td", { colspan: 5, class: "muted" }, "Give at least one deck a share.")));
    out.replaceChildren(...rankField(S.field).slice(0, 18).map((r, i) => h("tr", { onclick: () => openDeck(r.name) },
      h("td", { class: "pos num" }, i + 1), h("td", {}, h("button", { type: "button", class: "name" }, short(r.name))),
      h("td", { class: "num" }, h("b", {}, P(r.p)), h("span", { class: "muted" }, ` ± ${(1.96 * r.se).toFixed(1)}`)),
      h("td", { class: "muted" }, r.best && r.best[1] > 50 ? `${short(r.best[0])} ${r.best[1].toFixed(0)}%` : ""),
      h("td", { class: "muted" }, r.worst && r.worst[1] < 50 ? `${short(r.worst[0])} ${r.worst[1].toFixed(0)}%` : ""))));
  };
  const row = name => {
    const num = h("input", { type: "number", min: 0, max: 100, step: 0.5, value: S.field[name], "aria-label": `${short(name)}, share` });
    const sl = h("input", { type: "range", min: 0, max: 40, step: 0.5, value: S.field[name], "aria-label": `${short(name)}, share`, tabindex: -1 });
    const set = (x, from) => { S.field[name] = Math.max(0, +x || 0); if (from !== num) num.value = S.field[name]; if (from !== sl) sl.value = S.field[name]; redo(); };
    num.addEventListener("input", () => set(num.value, num)); sl.addEventListener("input", () => set(sl.value, sl));
    return h("div", { class: "row" }, h("span", {}, short(name)), sl, num);
  };
  const rest = v.decks.filter(d => !(d.name in S.field) && !d.vague);
  box.replaceChildren(h("div", { class: "play" },
    h("section", {}, h("h2", {}, "The field you expect"),
      h("p", { class: "sub" }, `Starts as ${v.now ? "the last two weeks'" : "the format's own"}. Change it to the room you're walking into; the numbers needn't add to 100.`),
      h("div", {}, Object.keys(S.field).map(row)),
      h("div", { class: "acts" },
        rest.length ? h("select", { "aria-label": "Add a deck", onchange: e => { if (e.target.value) { S.field[e.target.value] = 5; field(); } } },
          h("option", { value: "" }, "Add a deck…"), rest.map(d => h("option", { value: d.name }, short(d.name)))) : null,
        v.now ? h("button", { type: "button", onclick: () => { S.field = null; field(); } }, "The last two weeks") : null,
        h("button", { type: "button", onclick: () => { S.field = baseField("share"); field(); } }, "The whole window"))),
    h("section", {}, h("h2", {}, "Expected match wins"),
      h("p", { class: "sub" }, "Each deck's matchup estimates, weighted by that field. Decks within each other's ± aren't told apart by these results, and none of this knows how well you play them."),
      h("table", { class: "fmt-t rank" }, h("thead", {}, h("tr", {}, h("th"), h("th", {}, "Deck"), h("th", { class: "num" }, "Wins"), h("th", {}, "Best against"), h("th", {}, "Worst against"))), out))));
  redo();
}

// ------------------------------------------------------------------------------------------ the test plan
// Practice matches go by how often a deck will be met times how unsettled the matchup is, which is how a survey splits its
// sample between groups. Rounded so the parts add up, with the largest remainders first.
function share(rows, matches) {
  const tot = rows.reduce((a, r) => a + r.w * r.se, 0) || 1;
  for (const r of rows) { r.exact = matches * r.w * r.se / tot; r.n = Math.floor(r.exact); }
  let left = matches - rows.reduce((a, r) => a + r.n, 0);
  for (const r of [...rows].sort((a, b) => (b.exact - b.n) - (a.exact - a.n))) if (left-- > 0) r.n++;
}
// The give or take on the deck's win rate against the whole field, before those matches and after them. `cov` is what isn't
// known about its matchups: each one's own doubt, plus the doubt about the deck itself, which they share.
function doubt(rows, own) {
  const cov = rows.map((r, i) => rows.map((q, j) => r.lean * q.lean * own * own + (i === j ? Math.max(0, r.se ** 2 - (r.lean * own) ** 2) : 0)));
  const total = () => Math.sqrt(Math.max(0, rows.reduce((a, r, i) => a + r.w * rows.reduce((b, q, j) => b + q.w * cov[i][j], 0), 0)));
  const before = total();
  rows.forEach((r, k) => {
    if (!r.n) return;
    const col = cov.map(row => row[k]), d = col[k] + 0.25 / r.n;  // 0.25: the variance of one match between even decks
    for (let i = 0; i < rows.length; i++) for (let j = 0; j < rows.length; j++) cov[i][j] -= col[i] * col[j] / d;
  });
  return [before, total()];
}
function plan() {
  const v = S.view, box = $("#tab-plan"), able = v.decks.filter(d => !d.vague);
  if (able.length < 3 || !v.totals.matches) return box.replaceChildren(h("div", { class: "empty" }, "This needs match results. Pick a wider window above."));
  const f = S.field || baseField(), ranked = rankField(f);
  if (!Object.values(f).some(x => x > 0)) return box.replaceChildren(h("div", { class: "empty" }, "The field in What to play is empty: give at least one deck a share there."));
  if (!able.some(d => d.name === S.mine)) S.mine = (ranked[0] || able[0]).name;
  const mine = S.mine, tot = Object.values(f).reduce((a, b) => a + b, 0) || 1;
  const rows = Object.entries(f).filter(([b, w]) => w > 0 && b !== mine && v.grid[mine][b]).map(([b, w]) => {
    const [won, lost, p, se] = v.grid[mine][b];
    return { name: b, w: w / tot, won, lost, p, se: Math.max(0.5, se) / 100, lean: lean(mine, b) };
  });
  share(rows, S.matches);
  const [before, after] = doubt(rows, able.find(d => d.name === mine).se / 100);
  rows.sort((a, b) => b.n - a.n || b.w - a.w);
  const me = ranked.find(r => r.name === mine), known = r => (r.se < 0.04 ? "Well known" : r.se < 0.065 ? "Roughly known" : "Mostly a guess");
  const deckSel = h("select", { id: "mine", onchange: e => { S.mine = e.target.value; keep.set(`fv-mine-${v.format}`, S.mine); plan(); } },
    able.map(d => h("option", { value: d.name, selected: d.name === mine }, short(d.name))));
  const count = h("input", { type: "number", id: "matches", min: 5, max: 400, step: 5, value: S.matches,
    onchange: e => { S.matches = Math.max(5, Math.min(400, Math.round(+e.target.value) || 40)); keep.set("fv-matches", S.matches); plan(); } });
  const most = Math.max(...rows.map(r => r.n), 1);
  box.replaceChildren(
    h("div", { class: "bar-row" }, h("label", { for: "mine" }, "Your deck"), deckSel, h("label", { for: "matches" }, "Practice matches you have time for"), count,
      h("button", { type: "button", onclick: e => gauntlet(rows, e.target) }, "Download the lists"), h("button", { type: "button", onclick: () => logSheet(rows) }, "Download a log sheet")),
    h("p", { class: "lead" }, "What's known before you sleeve anything up, against the field in What to play. Matches are split by how often you'll meet a deck and how unsettled the matchup is. "
      + (me && me.p ? `Results so far put ${short(mine)} at ${P(me.p)} against that field, give or take ${(196 * before).toFixed(1)}. ${N(S.matches)} practice matches would only take that to ${(196 * after).toFixed(1)}: `
        + "play them to learn the matchups and the sideboarding, and leave the win rate to the results." : "")),
    h("table", { class: "fmt-t plan" },
      h("thead", {}, h("tr", {}, h("th", {}, "Play against"), h("th", { class: "num" }, "Of the field"), h("th", { class: "num" }, "Your estimate"), h("th", { class: "num" }, "Record so far"), h("th", {}, "How well known"), h("th", {}, "Matches to play"))),
      h("tbody", {}, rows.map(r => h("tr", { onclick: () => openDeck(r.name) },
        h("td", {}, h("button", { type: "button", class: "name" }, short(r.name))),
        h("td", { class: "num" }, P(100 * r.w)),
        h("td", { class: "num" }, h("b", {}, P(r.p, 0)), h("span", { class: "muted" }, ` ± ${(196 * r.se).toFixed(0)}`)),
        h("td", { class: "num" }, r.won + r.lost ? `${r.won}–${r.lost}` : ""),
        h("td", { class: "muted" }, known(r)),
        h("td", {}, h("span", { class: "sharebar" }, h("i", { style: { width: `${100 * r.n / most}%` } })), r.n))))),
    h("p", { class: "foot" }, "Best of three, sideboards in, swapping who's on the play: that's what these estimates are of. A partner who doesn't know the other deck makes your side look better than it is."));
}
const save = (name, text, type = "text/plain") => {
  const a = h("a", { href: URL.createObjectURL(new Blob([text], { type })), download: name });
  a.click(); setTimeout(() => URL.revokeObjectURL(a.href), 5000);
};
const csvText = rows => "\ufeff" + rows.map(r => r.map(x => {
  const t = x === null || x === undefined ? "" : String(x);
  return /[",\n]/.test(t) ? `"${t.replace(/"/g, '""')}"` : t;
}).join(",")).join("\r\n");
const slug = x => x.toLowerCase().replace(/[^a-z0-9]+/g, "-");
async function gauntlet(rows, button) {
  const v = S.view, out = [], none = [];
  button.disabled = true;
  try {
    for (const r of rows) {
      const k = await api("/api/format-deck", { format: v.format, since: v.window.id, level: v.level, name: r.name });
      if (!k.stock) { none.push(short(r.name)); continue; }
      const st = k.stock;
      out.push(`// ${short(r.name)}: ${P(100 * r.w)} of the field, ${r.n} matches to play\n// ${st.player}, ${st.event}, ${st.date}. ${st.url}\n${st.text}`);
    }
  } catch (e) { toast(e.message); return; } finally { button.disabled = false; }
  save(`${slug(v.format)}-gauntlet-${v.window.since}.txt`, out.join("\n\n"));
  toast(`Saved ${out.length} lists in one file.${none.length ? ` No full list on file for ${none.join(", ")}.` : ""}`);
}
function logSheet(rows) {
  const v = S.view, head = ["match", "opponent", "on the play in game 1", "game 1", "game 2", "game 3", "match result", "card that decided it", "sideboard notes"];
  const out = rows.flatMap(r => Array.from({ length: r.n }, () => r.name)).map((name, i) => [i + 1, short(name), i % 2 ? "them" : "you", "", "", "", "", "", ""]);
  save(`${slug(S.mine)}-log-${v.window.since}.csv`, csvText([head, ...out]), "text/csv");
  toast(`Saved a sheet with a row for each of the ${out.length} matches.`);
}

// ------------------------------------------------------------------------------------------ events
function events() {
  const v = S.view, box = $("#tab-events"), names = { pro: "Pro", major: "Major", event: "Local or qualifier", mtgo: "MTGO" };
  if (!v.events.length) return box.replaceChildren(h("div", { class: "empty" }, v.published
    ? `Match results here come from ${v.published.sources.join("; ")}.` : "No events with match results in this window."));
  const out = Object.entries(v.left_out).map(([k, n]) => `${n} ${k}`).join(", ");
  const partial = v.events.filter(e => !e.whole).length;
  fill(box, partial ? h("p", { class: "lead" }, `MTGO publishes the top 32. Where that's the whole field, or nearly, everyone's record counts. In the ${partial} larger one${partial === 1 ? "" : "s"} marked `
    + "top 8, only the bracket does: the records of the best 32 of 90 players would flatter every deck.") : null, h("table", { class: "fmt-t" },
    h("thead", {}, h("tr", {}, h("th", {}, "Date"), h("th", {}, "Event"), h("th", {}, "Level"), h("th", { class: "num" }, "Players"), h("th", { class: "num", title: "Every match on file, draws and mirrors included. The total above counts only the ones that say which deck won." }, "Matches"))),
    h("tbody", {}, v.events.map(e => h("tr", { onclick: () => window.open(e.url, "_blank", "noopener") }, h("td", {}, e.date),
      h("td", {}, h("a", { href: e.url, target: "_blank", rel: "noopener", class: "name", style: { color: "inherit" }, onclick: x => x.stopPropagation() }, e.name)),
      h("td", { class: "muted" }, names[e.level]), h("td", { class: "num" }, e.players ? N(e.players) : ""), h("td", { class: "num" }, N(e.matches), e.whole ? "" : h("span", { class: "tag" }, "top 8")))))),
    out ? h("p", { class: "foot" }, `Left out: ${out}.`) : null);
}

// ------------------------------------------------------------------------------------------ one deck
async function openDeck(name) {
  const box = $("#drawer"), v = S.view, d = v.decks.find(x => x.name === name), mine = (openDeck.n = (openDeck.n || 0) + 1);
  const head = h("div", { class: "head" }, h("div", {}, h("h2", {}, short(name)),
    h("div", { class: "muted" }, `${P(d.share)} of ${v.share_from}` + (d.rate !== null ? `, ${d.wins}–${d.losses}, estimate ${P(d.est)}` : ""))),
    h("button", { type: "button", onclick: closeDeck, "aria-label": "Close" }, "Close"));
  const body = h("div", {}, h("p", { class: "muted" }, "Reading its lists…"));
  const lab = h("p", {}, h("a", { href: `index.html?format=${encodeURIComponent(v.format)}&vs=${encodeURIComponent(name)}` }, "Play against it in Matchup Lab"));
  box.replaceChildren(head, lab, body);
  box.classList.remove("hidden");
  $("button", box).focus();
  let k;
  try { k = await api("/api/format-deck", { format: v.format, since: v.window.id, level: v.level, name }); }
  catch (e) { if (mine === openDeck.n) body.replaceChildren(h("p", { class: "muted" }, e.message)); return; }
  if (mine !== openDeck.n) return;
  const cards = list => h("div", { class: "cards" }, list.map(c => h("div", { class: c.share < 80 ? "flex" : "" },
    h("span", { class: "q" }, Number.isInteger(c.copies) ? c.copies : c.copies.toFixed(1)), h("span", {}, short(c.card)), h("span", { class: "p" }, `${c.share}%`))));
  const st = k.stock, twins = (v.alike || []).filter(x => x.includes(name)).map(([q, a, b]) => `${short(a === name ? b : a)} (${q}%)`);
  const mus = Object.entries(v.grid[name] || {}).filter(([b, c]) => b !== name && c[0] + c[1] >= 5).sort((a, b) => b[1][0] + b[1][1] - a[1][0] - a[1][1]).slice(0, 12);
  fill(body,
    halves(d).includes(",") ? h("p", { class: "muted" }, `${halves(d)}.`) : null,
    twins.length ? h("p", { class: "muted" }, `Its lists are nearly the same cards as ${twins.join(" and ")}: possibly one deck under two names.`) : null,
    st ? h("h3", {}, "The list to test against") : null,
    st ? h("p", { class: "sub" }, `${st.of > 1 ? `Of ${N(st.of)} full lists, the one most like the rest. ` : ""}`, h("a", { href: st.url, target: "_blank", rel: "noopener" }, st.player || "The list"), `, ${st.event}, ${st.date}.`) : null,
    st ? h("div", { class: "acts" }, h("button", { type: "button", onclick: () => copyText(st.text, st.mtgo === st.text ? "Copied. It pastes into Moxfield, MTGO, Arena and Matchup Lab." : "Copied, with the names cards have on paper. It pastes into Moxfield and Matchup Lab.") }, "Copy the list"),
      st.mtgo !== st.text ? h("button", { type: "button", title: "MTGO sells the Spider-Man cards under other names", onclick: () => copyText(st.mtgo, "Copied, with MTGO's names for the Spider-Man cards.") }, "Copy for MTGO") : null,
      h("button", { type: "button", onclick: () => save(`${slug(short(name))}.txt`, st.text) }, "Download")) : null,
    mus.length ? h("h3", {}, "Its most-played matchups") : null,
    mus.length ? h("table", { class: "fmt-t" }, h("tbody", {}, mus.map(([b, c]) => h("tr", { onclick: () => openDeck(b) }, h("td", {}, h("button", { type: "button", class: "name" }, short(b))),
      h("td", { class: "num" }, `${c[0]}–${c[1]}`), h("td", { class: "num" }, h("b", {}, `${c[2].toFixed(0)}%`), h("span", { class: "muted" }, ` ± ${(1.96 * c[3]).toFixed(0)}`)))))) : null,
    k.lists ? h("h3", {}, `The usual list, from ${N(k.lists)}`) : h("p", { class: "muted" }, "No decklists on file for it in this window."),
    k.lists ? h("p", { class: "sub" }, "Average copies when played, and the share of lists playing it. Dimmer cards are the ones pilots disagree on.") : null,
    k.main.length ? cards(k.main) : null,
    k.side.length ? h("h3", {}, "Sideboard") : null, k.side.length ? cards(k.side) : null,
    k.best.length ? h("h3", {}, "Best finishes") : null,
    k.best.length ? h("ul", {}, k.best.slice(0, 12).map(b => h("li", {}, h("a", { href: b.url, target: "_blank", rel: "noopener" }, b.rank ? `${b.rank}${b.of ? ` of ${N(b.of)}` : ""}` : "List"),
      ` ${b.player}`, h("span", { class: "muted" }, `, ${b.event}, ${b.date}${b.record ? `, ${b.record}` : ""}`)))) : null);
}
async function copyText(text, done) {
  try { await navigator.clipboard.writeText(text); toast(done); }
  catch (e) { toast("The browser wouldn't copy it. Use Download instead."); }
}
function closeDeck() { openDeck.n = (openDeck.n || 0) + 1; $("#drawer").classList.add("hidden"); }

// ------------------------------------------------------------------------------------------ export
function exportCsv() {
  const v = S.view;
  if (!v) return;
  const name = kind => `${slug(v.format)}_${kind}_${v.window.since}.csv`;
  const keys = ["name", "players", "lists", "share", "share_lo", "share_hi", "wins", "losses", "draws", "mirrors", "rate", "lo", "hi", "est", "good", "cuts", "cut_of", "now", "move"];
  const halfs = d => [...d.paper, ...d.mtgo];
  save(name("decks"), csvText([[...keys, "paper_wins", "paper_losses", "mtgo_wins", "mtgo_losses"], ...v.decks.map(d => [...keys.map(k => d[k]), ...halfs(d)])]), "text/csv");
  setTimeout(() => save(name("matchups"), csvText([["deck", "opponent", "wins", "losses", "estimate", "standard_error"],
    ...Object.entries(v.grid).flatMap(([a, row]) => Object.entries(row).filter(([b]) => b !== a).map(([b, c]) => [a, b, ...c]))]), "text/csv"), 400);
  toast("Saved two files: decks and matchups.");
}

boot();
