"use strict";
// The Format page: what's played, what wins, what beats what. The numbers come from analyze/format_view.py by way of
// lab_server.py; the only sums done here are those of "What to play" and "Test plan", which follow what's typed in them.

const P = (x, d = 1) => (x === null || x === undefined ? "" : `${Number(x).toFixed(d)}%`);
const count = (n, many) => `${N(n)} ${n === 1 ? many.replace(/s$/, "") : many}`;
const ordinal = n => `${n}${n % 100 > 10 && n % 100 < 14 ? "th" : ["th", "st", "nd", "rd"][n % 10] || "th"}`;
// 1st, 5th–8th for a place, and 5–0 for a record
const placed = (p, record = false) => String(p).replace(/-/g, "–").split("–").map(x => (!record && /^\d+$/.test(x) ? ordinal(+x) : x)).join("–");
const signed = (x, d = 1) => { const t = Math.abs(x).toFixed(d); return +t ? `${x > 0 ? "+" : "−"}${t}` : t; };
const S = { view: null, sort: "now", size: keep.get("fv-size", 14), asked: 0, failed: false,
  field: null, custom: false, left: {},                              // custom: somebody has set the field. left: decks of it these results don't have
  cards: null, find: "", board: "either", kind: "", order: "either",  // the Cards tab
  matches: keep.get("fv-matches", 40),                               // the Test plan tab
  info: null };

// ------------------------------------------------------------------------------------------ loading
async function boot() {
  const q = new URLSearchParams(location.search);
  try {
    const info = S.info = await api("/api/info");
    const all = info.formats.length ? info.formats : ["Standard"];
    $("#format").append(...all.map(f => h("option", { value: f }, f)));
    const want = q.get("format") || keep.get("fv-format", all[0]);
    $("#format").value = all.includes(want) ? want : all[0];
    S.none = !info.formats.length;
    Lab.start({ format: () => (S.none ? null : $("#format").value), pick: pickFormat, formats: newFormats, fresh: (name, said) => (said ? (name === $("#format").value && load(true), toast(said, true)) : name === $("#format").value ? came(name) : toast(`${name} is up to date.`, true)), say: toast });
  } catch (e) { return fail(e.message); }
  $("#level").value = keep.get("fv-level", "all");
  if (!$("#level").value) $("#level").value = "all";
  $("#window").addEventListener("change", () => {
    if ($("#window").value !== "pick") return load();
    $("#window").value = S.view ? S.view.window.id : "era";  // until there's a day to go by
    const day = $("#from");
    day.max = new Date().toISOString().slice(0, 10); day.value = S.view ? S.view.window.since : "";
    day.classList.remove("hidden"); day.focus();
  });
  $("#from").addEventListener("change", () => {
    const day = $("#from").value;
    if (!/^20\d\d-\d\d-\d\d$/.test(day)) return;  // half typed
    $("#window").prepend(h("option", { value: day }, `Since ${onDay(day)}`)); $("#window").value = day;
    load();
  });
  $("#level").addEventListener("change", load);
  $("#csv").addEventListener("click", exportCsv);
  tabRow($(".tabs [role=tablist]"), tab);
  document.addEventListener("keydown", e => { if (e.key === "Escape") closeDeck(); });
  setInterval(() => fetch("/api/info").catch(() => {}), 60000);  // the server stops when no page has asked anything for a while
  addEventListener("hashchange", () => tab(location.hash.slice(1)));
  tab(location.hash.slice(1) || "prep");
  S.first = q.get("deck");  // from a note about it
  if (S.none) return $("#tab-prep").replaceChildren(h("div", { class: "empty" }, "There's no format here yet. ", h("button", { type: "button", onclick: () => Lab.open() }, "Pick one")));
  load();
}

function pickFormat(name) { $("#format").value = name; $("#window").replaceChildren(); Lab.paint(); load(); }
// The list of formats changed in the header's menu. One that's gone from it isn't on the page any more either.
async function newFormats() {
  const all = (await api("/api/info").catch(() => S.info)).formats, had = $("#format").value;
  if (S.none && all.length) return location.reload();
  $("#format").replaceChildren(...all.map(f => h("option", { value: f }, f)));
  if (all.includes(had)) $("#format").value = had; else if (all.length) pickFormat(all[0]);
  Lab.paint();
}
// An update has finished with the format on screen: read it again and say what it brought.
async function came(name) {
  const t = S.view && S.view.format === name ? S.view.totals : null;
  await load(true);
  const n = S.view && S.view.totals, more = t && n ? [[n.lists - t.lists, "new lists"], [n.matches - t.matches, "new matches"]].filter(([k]) => k > 0).map(([k, what]) => count(k, what)) : [];
  toast(`${name} is up to date${t ? (more.length ? `: ${more.join(" and ")}` : ". Nothing new since last time") : ""}.`, true);
}

function tab(name) {
  if (!/^[a-z]+$/.test(name) || !$(`#tab-${name}`)) name = "prep";
  showTab(name);
  history.replaceState(null, "", `#${name}`);
  for (const el of [$("#window"), $("#level")]) el.classList.toggle("hidden", name === "rotation");
  $("#from").classList.toggle("away", name === "rotation");  // it's always this era, from everywhere
  if (name === "rotation") Rotation.show();
}

// Until a format's numbers come there's nothing to show, so every tab says where they'll be. A narrower or wider look at the same
// format keeps the last one on screen, dimmed.
function waiting(fmt) {
  if (S.view && S.view.format === fmt) return $(".fv").classList.add("rereading");
  $("#window").disabled = $("#csv").disabled = true;
  if (!$("#window").options.length) $("#window").append(h("option", {}, "This era"));
  for (const t of $$(".fv .tab")) if (t.id !== "tab-rotation") t.replaceChildren(ghostRows(12, 24, 12, 9, 9, 26, 8));
}
function ready() {
  $(".fv").classList.remove("rereading"); $("#tab-prep").classList.remove("busy");
  $("#window").disabled = false; $("#csv").disabled = !S.view;
  if (!S.view) for (const t of $$(".fv .tab")) if ($(".waiting", t)) t.replaceChildren();
}

function fail(text) { S.failed = true; $("#fresh").replaceChildren(h("ul", {}, h("li", { class: "bad" }, text))); }

async function load(again = false) {  // again: the same view with something new in it, so keep what's on screen until it comes
  const fmt = $("#format").value, since = $("#window").value || "era", level = $("#level").value, mine = ++S.asked;
  keep.set("fv-format", fmt); keep.set("fv-level", level);
  closeDeck();
  if (again !== true) {
    $("#fresh").replaceChildren(h("span", { class: "muted spinning" }, `Reading ${fmt}'s results…`));
    waiting(fmt);
  }
  const ask = { format: fmt, since, level }, picked = PREP.asked;
  let v, yours;
  try { [v, yours] = await Promise.all([api("/api/format-view", ask), api("/api/prep", ask).catch(e => e)]); }
  catch (e) {
    if (mine !== S.asked) return;
    fail(e.message); ready();
    if (S.view) pickers(S.view);  // what's on screen is still the last one that came
    return;
  }
  if (mine !== S.asked) return;
  S.view = v; S.cards = null;
  ready();
  if (S.shown && S.shown !== fmt) { S.saved = S.doubt = null; PREP.editing = false; }
  S.shown = fmt;
  takePrep(yours);
  pickers(v);
  if (S.custom && S.of === fmt) {  // the room somebody expects is the same room whatever results it's read from
    const all = Object.entries({ ...S.left, ...S.field }), here = ([n]) => !!v.grid[n];
    S.field = Object.fromEntries(all.filter(here)); S.left = Object.fromEntries(all.filter(x => !here(x)));
    if (!Object.keys(S.field).length) setField(null);
  } else setField(null);
  S.of = fmt;
  paint();
  if (picked !== PREP.asked || PREP.saving) loadPrep();  // a deck was picked while this was on its way
  if (S.first) { const name = S.first; S.first = null; if (v.decks.some(d => d.name === name)) openDeck(name); }
}

function pickers(v) {
  $("#format").value = v.format; $("#level").value = v.level;
  const own = !v.windows.some(w => w.id === v.window.id);  // a day somebody picked
  $("#window").replaceChildren(...[...v.windows, ...(own ? [v.window] : [])].map(w => h("option", { value: w.id }, inDays(w.label))), h("option", { value: "pick" }, "Pick a date…"));
  $("#window").value = v.window.id;
  $("#from").classList.toggle("hidden", !own);
}

// Commander is four to a table and nobody publishes who beat whom, so there are no win rates in it, and the simulator plays two.
const duels = v => v.players < 3;
function onlyDuels() {
  const v = S.view, on = $(".tabs [role=tab].on");
  for (const t of ["matchups", "field", "plan"]) $(`.tabs [data-tab="${t}"]`).classList.toggle("hidden", !duels(v));
  if (on.classList.contains("hidden")) tab("prep");
}

function paint() { onlyDuels(); fresh(); asks(); prepTab(); decks(); matchups(); cards(); field(); plan(); events(); Rotation.fresh(); }

function fresh() {
  const v = S.view, t = v.totals, bits = [];
  S.failed = false;
  const part = (k, name) => (t[k].events ? `${N(t[k].events)} ${name}` : "");
  if (t.events) bits.push(h("b", {}, `${N(t.people)} players`), ` with ${N(t.players)} entries in `, [part("paper", "paper"), part("mtgo", "MTGO")].filter(Boolean).join(" and "),
    ` event${t.events === 1 ? "" : "s"}, `, h("b", {}, `${N(t.matches)} matches`));
  else if (t.matches) bits.push(h("b", {}, `${N(t.matches)} matches`));
  if (t.lists) bits.push(bits.length ? ", " : "", h("b", {}, count(t.lists, "published lists")));
  const newest = [t.newest, t.newest_list].filter(Boolean).sort().pop();
  if (PHONE) {  // one line, and the rest a tap away
    const bad = v.warnings.filter(w => w.kind === "bad"), more = v.warnings.filter(w => w.kind !== "bad"), sizes = [t.matches ? count(t.matches, "matches") : "", t.lists ? count(t.lists, "lists") : ""].filter(Boolean);
    return fill($("#fresh"), bad.length ? h("ul", {}, bad.map(noteLine)) : null,
      h("details", {}, h("summary", {}, `${and(sizes)}${newest ? `, to ${onDay(newest)}` : ""}`), h("p", { class: "sum" }, ...bits, "."), v.window.why ? h("p", { class: "why" }, `${inDays(v.window.why)}.`) : null, more.length ? h("ul", {}, more.map(noteLine)) : null));
  }
  fill($("#fresh"),
    h("span", { class: "sum" }, ...bits, newest ? `. Newest: ${onDay(newest)}.` : ""),
    v.window.why ? h("span", { class: "why" }, inDays(v.window.why)) : null,
    notes(v.warnings));
}
// What's wrong is said outright. What's worth knowing about the numbers is a click away: it's the same four lines every day.
function noteLine(w) {  // what a terminal would be told to type is a button here
  const [text, cmd] = inDays(w.text).split(/ Run: python mtg\.py refresh/);
  return h("li", { class: w.kind }, text, cmd === undefined ? null : [" ", h("button", { type: "button", class: "link", onclick: () => Lab.update(S.view.format) }, `Update ${S.view.format}`)]);
}
function notes(all) {
  const loud = all.filter(w => w.kind !== "info"), quiet = all.filter(w => w.kind === "info"), open = keep.get("fv-notes", false), line = noteLine;
  return all.length ? h("ul", {}, loud.map(line), open ? quiet.map(line) : null, quiet.length ? h("li", { class: "fold" }, h("button", { type: "button", class: "link", "aria-expanded": String(open),
    onclick: () => { keep.set("fv-notes", !open); fresh(); } }, open ? "Hide the notes on these numbers" : `${quiet.length} note${quiet.length === 1 ? "" : "s"} on these numbers`)) : null) : null;
}

// ------------------------------------------------------------------------------------------ names
// The page names decks by itself. These are the few it would rather ask about: at most three, and only when the answer
// moves a deck by a point or more. An answer is kept as a rule for every list like it.
async function settle(body, button) {
  const v = S.view;
  if (button) button.disabled = true;
  try { S.saved = (await api("/api/name-rule", { format: v.format, since: v.window.id, level: v.level, ...body })).saved; }
  catch (e) {
    if (button) button.disabled = false;
    if (!e.data || !e.data.sure) return toast(e.message);
    S.doubt = { text: e.message, body: { ...body, sure: true } };  // it can be done, by somebody who means it
    closeDeck(); asks(); $("#ask button").focus();
    return;
  }
  S.undone = !!body.undo; S.doubt = null;
  load();
}
function asks() {
  const v = S.view, box = $("#ask"), key = `fv-skipped-${v.format}`, skipped = keep.get(key, []);
  const open = (v.questions || []).filter(q => !skipped.includes(q.id));
  const skip = q => h("button", { type: "button", class: "ghost", onclick: () => { keep.set(key, [...skipped, q.id].slice(-50)); asks(); } }, "Skip");
  const weight = q => `It decides ${P(q.moves)} of the last two weeks.`;
  const one = q => {
    if (q.kind === "same") return h("div", { class: "q" }, h("p", {}, h("b", {}, `Are ${short(q.deck)} and ${short(q.other)} one deck?`), ` ${q.shared}% of their cards are the same. ${weight(q)}`),
      h("div", { class: "acts" }, h("button", { type: "button", onclick: e => settle({ question: q.id, choice: "one" }, e.target) }, `One deck: ${short(q.deck)}`),
        h("button", { type: "button", onclick: e => settle({ question: q.id, choice: "two" }, e.target) }, "Two decks"), skip(q)));
    const [a, b] = q.builds, name = h("input", { type: "text", placeholder: "The second deck's name, if it has one", "aria-label": "The second deck's name", maxlength: 60 });
    const two = h("button", { type: "button", onclick: e => settle({ question: q.id, choice: "two", name: name.value }, e.target) }, "Two decks");
    name.addEventListener("keydown", e => { if (e.key === "Enter") two.click(); });
    return h("div", { class: "q" }, h("p", {}, h("b", {}, `Is ${short(q.deck)} one deck or two?`), ` ${N(b.lists)} lists play ${and(b.plays.map(short))}. The other ${N(a.lists)} ${a.plays.length ? `play ${and(a.plays.map(short))}` : "don't"}. ${weight(q)}`),
      h("div", { class: "acts" }, h("button", { type: "button", onclick: e => settle({ question: q.id, choice: "one" }, e.target) }, "One deck"), two, name, skip(q)));
  };
  const doubt = S.doubt ? h("div", { class: "q" }, h("p", {}, S.doubt.text), h("div", { class: "acts" }, h("button", { type: "button", onclick: () => { S.doubt = null; asks(); } }, "Leave them apart"),
    h("button", { type: "button", class: "ghost", onclick: e => settle(S.doubt.body, e.target) }, "Count them as one"))) : null;
  box.classList.toggle("hidden", !open.length && !S.saved && !doubt);
  const said = open.map(one), folded = PHONE && open.length  // they'd fill the screen, and none of them is why you came
    ? h("details", { open: !!S.asking, ontoggle: e => { S.asking = e.target.open; } }, h("summary", {}, `${count(open.length, open.length === 1 ? "question" : "questions")} about deck names`), said) : said;
  fill(box, doubt, folded, S.saved ? h("p", { class: "saved" }, S.saved, ". ", S.undone ? null : h("button", { type: "button", class: "link", onclick: e => settle({ undo: true }, e.target) }, "Undo")) : null);
}
// What the drawer says about a deck's name, its builds, and how to put either right.
function buildsOf(d, stocks) {
  const two = (S.view.builds || {})[d.name];
  if (!two) return null;
  const rest = d.wins + d.losses - two.reduce((n, b) => n + b.wins + b.losses, 0);
  const line = (b, i) => h("tr", {}, h("td", {}, b.label ? h("b", {}, b.label) : null, b.label && b.plays.length ? ": " : "", b.plays.length ? and(b.plays.map(short)) : b.label ? "" : "The rest"),
    h("td", { class: "num" }, count(b.lists, "lists")), h("td", { class: "num" }, b.wins + b.losses ? `${b.wins}–${b.losses}` : ""), h("td", { class: "num" }, b.now === null ? "" : P(b.now)),
    h("td", { class: "num" }, stocks[i] ? h("button", { type: "button", title: `${stocks[i].player}, ${stocks[i].event}, ${onDay(stocks[i].date)}`, onclick: () => copyText(stocks[i].text, "Copied that build's list.") }, "Copy a list") : null));
  return [h("h3", {}, "Two builds"), h("p", { class: "sub" }, `${two[0].shared ? `They share ${two[0].shared}% of their cards. ` : ""}The cards only that build plays, its lists, its record and its last two weeks.${rest > 0 ? ` Another ${N(rest)} of the deck's matches were played by people whose list isn't on file.` : ""}`),
    h("table", { class: "fmt-t still" }, h("tbody", {}, two.map(line)))];
}
function nameOf(d) {
  const v = S.view, name = d.name, made = d.made, was = made && made.was;
  const input = h("input", { type: "text", placeholder: "What it's called", "aria-label": `Another name for ${short(name)}`, maxlength: 60 });
  const go = h("button", { type: "button", onclick: e => (input.value.trim() ? settle({ deck: name, name: input.value }, e.target) : input.focus()) }, "Rename");
  input.addEventListener("keydown", e => { if (e.key === "Enter") go.click(); });
  const under = Object.entries(v.merged || {}).filter(([, to]) => to === name).map(([from]) => from);
  const why = was ? `It was filed under ${short(was)}, whose other lists share less than half its cards, so it has a row of its own. The name is its colours and a card only it plays.`
    : made ? "No site has a name for this deck yet, so it goes by its colours and a card the rest of the field doesn't play."
    : d.guess >= 25 ? `${d.guess}% of its lists are here on a best guess: the closest named lists didn't agree.` : null;
  return [h("h3", {}, "The name"), why ? h("p", { class: "sub" }, why) : null,
    ...under.map(u => h("p", { class: "sub" }, `Counts the lists filed as ${short(u)}: they're the same cards, as far as its own lists are. `, h("button", { type: "button", class: "link", onclick: e => settle({ deck: name, apart: u }, e.target) }, "They're different decks"))),
    h("div", { class: "acts" }, input, go, was ? h("button", { type: "button", onclick: e => settle({ deck: name, name: was }, e.target) }, `Same deck as ${short(was)}`) : null)];
}

// ------------------------------------------------------------------------------------------ decks
const LO = 35, HI = 65, W = 190;
function rangePlot(d, wide = W) {
  if (d.rate === null) return h("span", { class: "muted" }, "no match results");
  const X = p => (Math.min(HI, Math.max(LO, p)) - LO) / (HI - LO) * wide;
  const svg = s("svg", { width: wide, height: 20, viewBox: `0 0 ${wide} 20`, role: "img",
    "aria-label": `Won ${d.rate}%, 95% range ${d.lo} to ${d.hi}, estimate ${d.est}` });
  svg.append(s("line", { x1: X(50), x2: X(50), y1: 1, y2: 19, stroke: "#4a5366", "stroke-dasharray": "2 3" }),
    s("rect", { x: X(d.lo), y: 8, width: Math.max(2, X(d.hi) - X(d.lo)), height: 4, rx: 2, fill: "#4a5468" }),
    PHONE ? "" : s("line", { x1: X(d.rate), x2: X(d.rate), y1: 5, y2: 15, stroke: "#c9cdd8", "stroke-width": 1.5 }),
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
  if (!v.decks.length) return box.replaceChildren(h("div", { class: "empty" }, `No results in this window. ${WIDER}`));
  const by = v.share_from === "players" ? "of entries" : "of published lists";
  const top = Math.max(...v.decks.map(d => d.share));
  const now = v.now, moved = signed;
  if (!now && S.sort === "now") S.sort = "share";
  const th = (key, cls) => h("th", { class: cls, "aria-sort": S.sort === key ? "descending" : null },
    h("button", { type: "button", class: S.sort === key ? "on" : "", onclick: () => { S.sort = key; decks(); } }, SORTS[key][0]));
  const rows = [...v.decks].sort((a, b) => SORTS[S.sort][1](b) - SORTS[S.sort][1](a) || b.share - a.share);
  const other = v.totals.other > 0 ? h("p", { class: "foot" }, `Another ${P(v.totals.other)} is on decks too rare to list.`) : null;
  if (PHONE) return fill(box, deckList(v, rows, S.sort), other,
    lead(`Share is ${by}. "Lately" is the last two weeks, with the change from the weeks before when it's more than luck would do. Beside each deck is its record and its win rate, leaning toward 50% when there's little behind it. The bar is how far off that could be, and the dot is green or red once the bar clears 50%.`));
  fill(box,
    lead(`Share is ${by}. In the win-rate column the tick is the record as played, the bar its 95% range, and the dot the estimate, `
      + "which leans toward 50% when there's little behind it. Green and red dots are the decks whose results say more than luck would."
      + (now ? ` Last 2 weeks is of the ${N(now.n)} ${now.of === "players" ? "players" : "published lists, mostly winners,"} since ${onDay(now.since)}, with the change from the weeks before, in color when it's more than luck would do.` : "")),
    h("table", { class: "fmt-t" },
      h("thead", {}, h("tr", {}, h("th", {}, "Deck"), th("share"), now ? th("now", "num") : null, h("th", { class: "byweek" }, "By week"), h("th", { class: "num" }, "Record"), now ? h("th", { class: "num" }, "2-week record") : null, th("est"),
        h("th", { class: "num" }, "Estimate"), th("good", "num"), th("cut", "num"))),
      h("tbody", {}, rows.map(d => h("tr", { onclick: () => openDeck(d.name) },
        h("td", {}, h("button", { type: "button", class: "name" }, short(d.name)), d.vague ? h("span", { class: "tag", title: "Organizers typed only the colours: this row holds more than one deck" }, "colours only") : d.made ? h("span", { class: "tag", title: d.made.was ? `Filed under ${d.made.was} until its cards said otherwise` : "No site has named this deck yet" }, "our name")
          : d.guess >= 50 ? h("span", { class: "tag", title: `${d.guess}% of its lists are here on a best guess` }, "best guess") : null),
        h("td", { title: `${count(v.share_from === "players" ? d.players : d.lists, v.share_from)}; 95% range ${d.share_lo} to ${d.share_hi}%` },
          h("span", { class: "sharebar" }, h("i", { style: { width: `${100 * d.share / top}%` } })), P(d.share)),
        now ? h("td", { class: "num" }, P(d.now), d.move === null ? null : h("span", { class: `move ${!d.told ? "muted" : d.move > 0 ? "up" : "down"}`, title: d.told ? null : "Luck, or a few busy players, could move it this much" }, moved(d.move))) : null,
        h("td", { class: "byweek" }, spark(d, v.weeks)),
        h("td", { class: "num", title: halves(d) }, d.rate === null ? "" : `${d.wins}–${d.losses}`),
        now ? h("td", { class: "num", title: "The same record, the last two weeks alone" }, d.late[0] + d.late[1] ? `${d.late[0]}–${d.late[1]}` : "") : null,
        h("td", {}, rangePlot(d)),
        h("td", { class: "num" }, d.rate === null ? "" : P(d.est)),
        h("td", { class: "num", title: "The chance this deck really wins more than half its matches" }, d.good === null ? "" : `${d.good}%`),
        h("td", { class: "num", title: d.cut_of ? `${d.cuts} of ${d.cut_of} pilots; the field makes it ${v.totals.cut_rate}% of the time` : "" },
          d.cut_of ? `${d.cuts} of ${d.cut_of}` : "")))) ),
    other);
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
  if (PHONE && !S.whole) return fill(box, matchupList(v, () => { S.whole = true; matchups(); }),
    lead("How often your deck beats each of these. The number is an estimate: it starts from how strong the two decks are overall, and moves with their matches against each other. The dot is green or red once the bar clears 50%. Dimmed: fewer than 10 matches."));
  box.replaceChildren(
    h("div", { class: "bar-row" }, h("label", { for: "size" }, "Show"), pick, PHONE ? h("button", { type: "button", class: "link", onclick: () => { S.whole = false; matchups(); } }, "Back to one deck") : ""),
    lead("How often the row deck beats the column deck. The big number is the estimate: it starts from how strong the two decks are overall "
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
  const orders = { either: "Most played", up: "Rising", down: "Falling" }, sign = signed;
  const redo = () => {
    const want = S.find.trim().toLowerCase();
    const rows = k.cards.filter(c => (!want || c.card.toLowerCase().includes(want)) && (!S.kind || c.kind === S.kind) && c[S.board] >= (want ? 0.1 : 2));
    rows.sort((a, b) => (S.order === "up" ? b.change - a.change : S.order === "down" ? a.change - b.change : b[S.board] - a[S.board]) || b.either - a.either);
    body.replaceChildren(...rows.slice(0, 120).map(c => h("tr", {},
      h("td", {}, h("a", { class: "name cardref", "data-card": c.card, href: `https://scryfall.com/search?q=${encodeURIComponent(`!"${c.card}"`)}`, target: "_blank", rel: "noopener" }, c.card),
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
    lead(`Share of the ${N(k.lists)} published lists that play each card. These lists are mostly winners. ${k.whole < k.lists ? `Sideboard numbers are of the ${N(k.whole)} that came with one. ` : ""}Copies is the average when it's played, main and side together.`
      + (moved ? ` Change compares the ${N(k.recent)} lists since ${onDay(k.since)} with the ${N(k.before)} before them, in points.` : "")),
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
// A deck's part of the field as it's shown: its real share, or for a field somebody set, its part of the total they typed.
const ofField = (f, n) => (S.custom ? 100 * f[n] / (Object.values(f).reduce((a, b) => a + b, 0) || 1) : f[n]);
const setField = (f, custom = false) => { S.field = f; S.custom = custom; S.left = {}; };  // null: the last two weeks'
const ownField = () => { setField(null); field(); };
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
    plan(); prepTab();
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
    const set = (x, from) => { S.field[name] = Math.max(0, +x || 0); S.custom = true; if (from !== num) num.value = S.field[name]; if (from !== sl) sl.value = S.field[name]; redo(); };
    num.addEventListener("input", () => set(num.value, num)); sl.addEventListener("input", () => set(sl.value, sl));
    return h("div", { class: "row" }, h("span", {}, short(name)), sl, num);
  };
  const rest = v.decks.filter(d => !(d.name in S.field) && !d.vague);
  box.replaceChildren(h("div", { class: "play" },
    h("section", {}, h("h2", {}, "The field you expect"),
      h("p", { class: "sub" }, `Starts as ${v.now ? "the last two weeks'" : "the format's own"}. Change it to the room you're walking into; the numbers needn't add to 100.${Object.keys(S.left).length ? ` Not in these results, and left out: ${and(Object.keys(S.left).map(short))}.` : ""}`),
      h("div", {}, Object.keys(S.field).map(row)),
      h("div", { class: "acts" },
        rest.length ? h("select", { "aria-label": "Add a deck", onchange: e => { if (e.target.value) { S.field[e.target.value] = 5; S.custom = true; field(); } } },
          h("option", { value: "" }, "Add a deck…"), rest.map(d => h("option", { value: d.name }, short(d.name)))) : null,
        v.now ? h("button", { type: "button", onclick: ownField }, "The last two weeks") : null,
        h("button", { type: "button", onclick: () => { setField(baseField("share"), true); field(); } }, "The whole window"))),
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
  const mine = able.some(d => d.name === yourDeck()) ? yourDeck() : (ranked[0] || able[0]).name, tot = Object.values(f).reduce((a, b) => a + b, 0) || 1;
  const rows = Object.entries(f).filter(([b, w]) => w > 0 && b !== mine && v.grid[mine][b]).map(([b, w]) => {
    const [won, lost, p, se] = v.grid[mine][b];
    return { name: b, w: w / tot, won, lost, p, se: Math.max(0.5, se) / 100, lean: lean(mine, b) };
  });
  share(rows, S.matches);
  const [before, after] = doubt(rows, able.find(d => d.name === mine).se / 100);
  rows.sort((a, b) => b.n - a.n || b.w - a.w);
  const me = ranked.find(r => r.name === mine), known = r => (r.se < 0.04 ? "Well known" : r.se < 0.065 ? "Roughly known" : "Mostly a guess");
  const deckSel = h("select", { id: "mine", onchange: e => setDeck(e.target.value) },
    able.map(d => h("option", { value: d.name, selected: d.name === mine }, short(d.name))));
  const count = h("input", { type: "number", id: "matches", min: 5, max: 400, step: 5, value: S.matches,
    onchange: e => { S.matches = Math.max(5, Math.min(400, Math.round(+e.target.value) || 40)); keep.set("fv-matches", S.matches); plan(); } });
  const most = Math.max(...rows.map(r => r.n), 1);
  box.replaceChildren(
    h("div", { class: "bar-row" }, h("label", { for: "mine" }, "Your deck"), deckSel, h("label", { for: "matches" }, "Practice matches you have time for"), count,
      h("button", { type: "button", onclick: e => gauntlet(rows, e.target) }, "Download the lists"), h("button", { type: "button", onclick: () => logSheet(mine, rows) }, "Download a log sheet")),
    lead("What's known before you sleeve anything up, against the field in What to play. Matches are split by how often you'll meet a deck and how unsettled the matchup is. "
      + (me && me.p ? `Results so far put ${short(mine)} at ${P(me.p)} against that field, give or take ${(196 * before).toFixed(1)}. ${N(S.matches)} practice matches would only take that to ${(196 * after).toFixed(1)}: `
        + "play them to learn the matchups and the sideboarding, and leave the win rate to the results." : "")),
    h("table", { class: "fmt-t plan" },
      h("thead", {}, h("tr", {}, h("th", {}, "Play against"), h("th", { class: "num" }, "Of the field"), h("th", { class: "num" }, "Your estimate"), h("th", { class: "num" }, "Record so far"), h("th", {}, "How well known"), h("th", {}, "Matches to play"))),
      h("tbody", {}, rows.map(r => h("tr", { onclick: () => openDeck(r.name) },
        h("td", {}, h("button", { type: "button", class: "name" }, short(r.name))),
        h("td", { class: "num" }, P(ofField(f, r.name))),
        h("td", { class: "num" }, h("b", {}, P(r.p, 0)), h("span", { class: "muted" }, ` ± ${(196 * r.se).toFixed(0)}`)),
        h("td", { class: "num" }, r.won + r.lost ? `${r.won}–${r.lost}` : ""),
        h("td", { class: "muted" }, known(r)),
        h("td", {}, h("span", { class: "sharebar" }, h("i", { style: { width: `${100 * r.n / most}%` } })), r.n))))),
    h("p", { class: "foot" }, "Best of three, sideboards in, swapping who's on the play: that's what these estimates are of. A partner who doesn't know the other deck makes your side look better than it is."));
}
// said: what to tell somebody once it's saved. A phone asks where to put the file, so there it can take a while, or not happen.
const save = (name, text, type = "text/plain", said = "") => {
  if (PHONE) return Native.ask("save", { name, text, type }).then(() => toast(said || `Saved ${name}.`, true), e => toast(e.message));
  if (said) toast(said, true);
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
      out.push(`// ${short(r.name)}: ${P(ofField(S.field || baseField(), r.name))} of the field, ${r.n} matches to play\n// ${st.player}, ${st.event}, ${onDay(st.date)}. ${st.url}\n${st.text}`);
    }
  } catch (e) { toast(e.message); return; } finally { button.disabled = false; }
  if (!out.length) return toast(`There's no full list on file for ${none.join(", ")}.`);
  save(`${slug(v.format)}-gauntlet-${v.window.since}.txt`, out.join("\n\n"), "text/plain", `Saved ${out.length} lists in one file.${none.length ? ` No full list on file for ${none.join(", ")}.` : ""}`);
}
function logSheet(mine, rows) {
  const v = S.view, head = ["match", "opponent", "on the play in game 1", "game 1", "game 2", "game 3", "match result", "card that decided it", "sideboard notes"];
  const out = rows.flatMap(r => Array.from({ length: r.n }, () => r.name)).map((name, i) => [i + 1, short(name), i % 2 ? "them" : "you", "", "", "", "", "", ""]);
  save(`${slug(mine)}-log-${v.window.since}.csv`, csvText([head, ...out]), "text/csv", `Saved a sheet with a row for each of the ${out.length} matches.`);
}

// ------------------------------------------------------------------------------------------ events
const LEVELS = { pro: "Pro", major: "Major", event: "Local or qualifier", mtgo: "MTGO", league: "MTGO league", mtgtop8: "From mtgtop8", melee: "Paper" };
function events() {
  const v = S.view, box = $("#tab-events"), all = [...v.events, ...(v.others || [])].sort((a, b) => b.date.localeCompare(a.date) || (b.players || 0) - (a.players || 0)), kept = v.kept_out || [];
  const out = Object.entries(v.left_out).map(([k, n]) => `${n} ${k}`).join(", "), partial = v.events.filter(e => !e.whole).length;
  const theirs = kept.length ? h("section", { class: "kept-out" }, h("h3", {}, "Left out by you"), h("ul", {}, kept.map(e => h("li", {}, h("span", {}, e.name || e.id), h("span", { class: "muted" }, onDay(e.date)), h("button", { type: "button", class: "link", onclick: x => leaveOut(e, false, x.target) }, "Put back"))))) : null;
  if (!all.length) return fill(box, h("div", { class: "empty" }, v.published ? `Match results here come from ${v.published.sources.join("; ")}.` : "No events in this window."), theirs);
  fill(box, lead("Everything on file. Open an event to see who played what, put a deck's name right, or leave the event out of the numbers."
      + (partial ? ` MTGO publishes the top 32. Where that's the whole field, or nearly, everyone's record counts. In the ${partial} larger one${partial === 1 ? "" : "s"} marked top 8, only the bracket does: the records of the best 32 of 90 players would flatter every deck.` : "")),
    theirs,
    h("table", { class: "fmt-t" },
      h("thead", {}, h("tr", {}, h("th", {}, "Date"), h("th", {}, "Event"), h("th", { class: "extra" }, "Level"), h("th", { class: "num extra" }, "Players"), h("th", { class: "num" }, "Lists"), h("th", { class: "num", title: "Every match on file, draws and mirrors included. The total above counts only the ones that say which deck won." }, "Matches"))),
      h("tbody", {}, all.map(e => h("tr", { onclick: () => openEvent(e) }, h("td", { class: "day" }, onDay(e.date)), h("td", {}, h("button", { type: "button", class: "name" }, e.name)),
        h("td", { class: "muted extra" }, LEVELS[e.level]), h("td", { class: "num extra" }, e.players ? N(e.players) : ""), h("td", { class: "num" }, e.lists ? N(e.lists) : ""),
        h("td", { class: "num" }, e.matches ? N(e.matches) : h("span", { class: "muted" }, "none"), !e.matches || e.whole ? "" : h("span", { class: "tag" }, "top 8")))))),
    out ? h("p", { class: "foot" }, `Left out by the tool: ${out}.`) : null);
}
const place = p => (p ? placed(p) : "");
// One event in the drawer: who played what. Naming a list here is about that list; naming the deck, in its own drawer, is about all of them.
async function openEvent(e) {
  const v = S.view, box = $("#drawer"), mine = (openDeck.n = (openDeck.n || 0) + 1), site = (/^https?:\/\/(?:www\.)?([^/]+)/.exec(e.url || "") || [])[1];
  if (box.classList.contains("hidden")) openDeck.from = document.activeElement;
  const body = h("div", {}, h("p", { class: "muted" }, "Reading its lists…")), one = h("button", { type: "button", onclick: x => leaveOut(e, true, x.target) }, "Leave this event out");
  box.replaceChildren(h("div", { class: "head" }, h("div", {}, h("h2", {}, e.name), h("div", { class: "muted" }, [weekdayOf(e.date), e.players ? `${N(e.players)} players` : null, LEVELS[e.level].replace(/^F/, "f")].filter(Boolean).join(", "))), h("button", { type: "button", onclick: closeDeck, "aria-label": "Close" }, "Close")),
    h("div", { class: "acts" }, one, site ? h("a", { class: "btn", href: e.url, target: "_blank", rel: "noopener" }, `See it on ${site}`) : null), body);
  box.classList.remove("hidden"); $("button", box).focus();
  let d;
  try { d = await api("/api/event/open", { format: v.format, since: v.window.id, level: v.level, id: e.id }); } catch (x) { if (mine === openDeck.n) body.replaceChildren(h("p", { class: "muted" }, x.message)); return; }
  if (mine !== openDeck.n) return;
  const known = new Set(v.decks.map(x => x.name)), scored = d.rows.some(r => r.record), ranked = d.rows.some(r => r.place), commander = /Commander/.test(v.format);
  const deckCell = r => {
    const cell = h("td", {}), show = () => cell.replaceChildren(r.deck ? known.has(r.deck) ? h("button", { type: "button", class: "name", onclick: () => openDeck(r.deck) }, short(r.deck)) : h("span", { class: "name" }, short(r.deck)) : h("span", { class: "muted" }, "No name"),
      ...[r.by_hand ? h("span", { class: "tag" }, "named by you") : r.guess ? h("span", { class: "tag", title: "Named after the closest lists, which don't all agree" }, "a guess") : null, r.url && !commander ? h("button", { type: "button", class: "pen", "aria-label": `Name ${r.player}'s list`, onclick: ask }, "Rename") : null].filter(Boolean));
    const ask = () => {
      const t = h("input", { type: "text", list: "ev-decks", value: "", placeholder: short(r.deck) || "Its deck", maxlength: 60, "aria-label": `What ${r.player} played`, onkeydown: x => { if (x.key === "Escape") { x.stopPropagation(); show(); } } });
      cell.replaceChildren(h("form", { class: "rename", onsubmit: async x => { x.preventDefault(); if (!t.value.trim()) return show(); const b = $("button", x.target); b.disabled = true;
        try { const got = await api("/api/event/name", { format: v.format, since: v.window.id, level: v.level, id: e.id, url: r.url, name: t.value, event: e.name }); await load(true); toast(`${r.player}'s list is ${got.name} from here on. It's under Changed by you in Your data.`, true); openEvent(e); } catch (y) { b.disabled = false; toast(y.message); } } }, t, h("button", { type: "submit" }, "Save")));
      t.focus();
    };
    show();
    return cell;
  };
  fill(body, h("datalist", { id: "ev-decks" }, d.names.map(n => h("option", { value: n }))),
    h("table", { class: "fmt-t still players" }, h("thead", {}, h("tr", {}, ranked ? h("th", {}, "Place") : null, h("th", {}, "Player"), h("th", {}, "Deck"), scored ? h("th", { class: "num" }, "Record") : null)),
      h("tbody", {}, d.rows.map(r => h("tr", {}, ranked ? h("td", { class: "muted" }, place(r.place)) : null, h("td", {}, r.cards && r.url ? h("a", { href: r.url, target: "_blank", rel: "noopener" }, r.player) : r.player), deckCell(r), scored ? h("td", { class: "num" }, r.record.replace(/-/g, "–")) : null)))));
}
const weekdayOf = d => { const t = new Date(`${d}T12:00`); return `${t.toLocaleDateString("en-GB", { weekday: "long" })} ${t.getDate()} ${t.toLocaleDateString("en-GB", { month: "long" })}`; };
async function leaveOut(e, out, button) {
  button.disabled = true; button.textContent = out ? "Leaving it out…" : "Putting it back…";
  const send = o => api("/api/event/out", { format: S.view.format, id: e.id, name: e.name, date: e.date, out: o });
  try {
    await send(out);
    await load(true);
    if (out) Lab.offer(`${e.name} is out of every number.`, "Put it back", async () => { try { await send(false); await load(true); } catch (x) { toast(x.message); } }); else toast(`${e.name} counts again.`, true);
  } catch (x) { button.disabled = false; button.textContent = out ? "Leave this event out" : "Put back"; toast(x.message); }
}

// ------------------------------------------------------------------------------------------ one deck
async function openDeck(name) {
  const box = $("#drawer"), v = S.view, d = v.decks.find(x => x.name === name), mine = (openDeck.n = (openDeck.n || 0) + 1);
  const head = h("div", { class: "head" }, h("div", {}, h("h2", {}, short(name)),
    h("div", { class: "muted" }, `${P(d.share)} of ${v.share_from}` + (d.rate !== null ? `, ${d.wins}–${d.losses}, estimate ${P(d.est)}` : ""))),
    h("button", { type: "button", onclick: closeDeck, "aria-label": "Close" }, "Close"));
  const body = h("div", {}, h("p", { class: "muted" }, "Reading its lists…"));
  const lab = h("p", { class: "links" }, duels(v) ? h("a", { href: `index.html?format=${encodeURIComponent(v.format)}&vs=${encodeURIComponent(name)}` }, "Simulate this matchup") : null,
    name === yourDeck() ? h("span", { class: "muted" }, "Your deck") : d.vague ? null : link("Make it your deck", () => { closeDeck(); setDeck(name); tab("prep"); }));
  if (box.classList.contains("hidden")) openDeck.from = document.activeElement;  // and the keyboard goes back there after
  const yours = h("div", { class: "your-note" });
  box.replaceChildren(head, lab, yours, body);
  noteFor(name, yours, () => mine === openDeck.n);
  box.classList.remove("hidden");
  $("button", box).focus();
  let k;
  try { k = await api("/api/format-deck", { format: v.format, since: v.window.id, level: v.level, name }); }
  catch (e) { if (mine === openDeck.n) body.replaceChildren(h("p", { class: "muted" }, e.message)); return; }
  if (mine !== openDeck.n) return;
  const cards = list => h("div", { class: "cards" }, list.map(c => h("div", { class: c.share < 80 ? "flex" : "" },
    h("span", { class: "q" }, Number.isInteger(c.copies) ? c.copies : c.copies.toFixed(1)), cardRef(c.card), h("span", { class: "p" }, `${c.share}%`))));
  const st = k.stock, twins = (v.alike || []).filter(x => x.includes(name)).map(([q, a, b]) => `${short(a === name ? b : a)} (${q}%)`);
  const mus = Object.entries(v.grid[name] || {}).filter(([b, c]) => b !== name && c[0] + c[1] >= 5).sort((a, b) => b[1][0] + b[1][1] - a[1][0] - a[1][1]).slice(0, 12);
  fill(body,
    halves(d).includes(",") ? h("p", { class: "muted" }, `${halves(d)}.`) : null,
    twins.length ? h("p", { class: "muted" }, `Its lists are nearly the same cards as ${twins.join(" and ")}: possibly one deck under two names.`) : null,
    buildsOf(d, k.builds || []),
    d.made ? nameOf(d) : null,
    st ? h("h3", {}, k.builds && k.builds.length ? "The list closest to all of them" : "The list to test against") : null,
    st ? h("p", { class: "sub" }, `${st.of > 1 ? `Of ${N(st.of)} full lists since ${onDay(v.window.since)}, the one most like the rest. ` : ""}`, h("a", { href: st.url, target: "_blank", rel: "noopener" }, st.player || "The list"), `, ${st.event}, ${onDay(st.date)}.`) : null,
    st ? h("div", { class: "acts" }, h("button", { type: "button", onclick: () => copyList(st) }, "Copy the list"),
      st.mtgo !== st.text ? h("button", { type: "button", title: "MTGO sells the Spider-Man cards under other names", onclick: () => copyList(st, true) }, "Copy for MTGO") : null,
      h("button", { type: "button", onclick: () => save(`${slug(short(name))}.txt`, st.text) }, "Download")) : null,
    mus.length ? h("h3", {}, "Its most-played matchups") : null,
    mus.length ? h("table", { class: "fmt-t" }, h("tbody", {}, mus.map(([b, c]) => h("tr", { onclick: () => openDeck(b) }, h("td", {}, h("button", { type: "button", class: "name" }, short(b))),
      h("td", { class: "num" }, `${c[0]}–${c[1]}`), h("td", { class: "num" }, h("b", {}, `${c[2].toFixed(0)}%`), h("span", { class: "muted" }, ` ± ${(1.96 * c[3]).toFixed(0)}`)))))) : null,
    k.lists ? h("h3", {}, `The usual list, from ${N(k.lists)}`) : h("p", { class: "muted" }, "No decklists on file for it in this window."),
    k.lists ? h("p", { class: "sub" }, "Average copies when played, and the share of lists playing it. Dimmer cards are the ones pilots disagree on.") : null,
    k.main.length ? cards(k.main) : null,
    k.side.length ? h("h3", {}, "Sideboard") : null, k.side.length ? cards(k.side) : null,
    k.best.length ? h("h3", {}, "Best finishes") : null,
    k.best.length ? h("ul", {}, k.best.slice(0, 12).map(b => h("li", {}, h("a", { href: b.url, target: "_blank", rel: "noopener" }, b.place ? `${placed(b.place)}${b.of ? ` of ${N(b.of)}` : ""}` : b.record ? b.record.replace("-", "–") : "List"),
      ` ${b.player}`, h("span", { class: "muted" }, `, ${b.event}, ${onDay(b.date)}${b.record && b.place ? `, ${b.record.replace(/-/g, "–")}` : ""}`)))) : null,
    v.builds && !d.made ? nameOf(d) : null);
}
const copyList = (st, mtgo = false) => (mtgo ? copyText(st.mtgo, "Copied, with MTGO's names for the Spider-Man cards.")
  : copyText(st.text, st.mtgo === st.text ? "Copied. It pastes into Moxfield, MTGO, Arena and Simulate." : "Copied, with the names cards have on paper. It pastes into Moxfield and Simulate."));
// What you've written about a deck, the start of it, with the way to the rest.
async function noteFor(name, box, still) {
  const f = S.view.format, to = id => `notes.html?format=${encodeURIComponent(f)}#${encodeURIComponent(id)}`;
  let id, list;
  try {
    list = (await api("/api/notes/decks", { format: f })).decks;
    const d = list.find(x => x.name === name);
    id = d && d.note;
    if (!still()) return;
    if (!d) return;
    if (!id) return fill(box, h("p", { class: "muted" }, "No note yet. ", h("button", { type: "button", class: "link", onclick: async () => { try { const n = await api("/api/notes/new", { format: f, kind: "deck", title: name }); location.href = to(n.id); } catch (e) { toast(e.message); } } }, "Start one")));
    const n = (await api("/api/notes/list", { format: f })).notes.find(x => x.id === id);
    if (still() && n) fill(box, h("h3", {}, "Your note"), h("p", {}, n.lead || "It has no words yet.", " ", h("a", { href: to(id) }, "Read all of it")));
  } catch (e) { /* the deck's results are what the drawer is for */ }
}
async function copyText(text, done) {
  try { await (PHONE ? Native.ask("copy", { text }) : navigator.clipboard.writeText(text)); toast(done, true); }
  catch (e) { toast(PHONE ? e.message : "The browser wouldn't copy it. Use Download instead."); }
}
function closeDeck() {
  const box = $("#drawer"), had = box.contains(document.activeElement);
  openDeck.n = (openDeck.n || 0) + 1; box.classList.add("hidden");
  if (had && openDeck.from && openDeck.from.isConnected) openDeck.from.focus({ preventScroll: true });
}

// ------------------------------------------------------------------------------------------ export
function exportCsv() {
  const v = S.view;
  if (!v) return;
  const name = kind => `${slug(v.format)}_${kind}_${v.window.since}.csv`;
  if ($("#tab-rotation").classList.contains("on")) {
    const got = Rotation.csv();
    if (!got) return;
    save(name("rotation_cards"), csvText(got.cards), "text/csv");
    setTimeout(() => save(name("rotation_decks"), csvText(got.decks), "text/csv"), 400);
    return toast("Saved two files: the leaving cards, and what each deck loses.", true);
  }
  const keys = ["name", "players", "lists", "share", "share_lo", "share_hi", "wins", "losses", "draws", "mirrors", "rate", "lo", "hi", "est", "good", "cuts", "cut_of", "now", "move"];
  const halfs = d => [...d.paper, ...d.mtgo, ...(d.late || ["", ""])];
  save(name("decks"), csvText([[...keys, "paper_wins", "paper_losses", "mtgo_wins", "mtgo_losses", "recent_wins", "recent_losses"], ...v.decks.map(d => [...keys.map(k => d[k]), ...halfs(d)])]), "text/csv");
  setTimeout(() => save(name("matchups"), csvText([["deck", "opponent", "wins", "losses", "estimate", "standard_error"],
    ...Object.entries(v.grid).flatMap(([a, row]) => Object.entries(row).filter(([b]) => b !== a).map(([b, c]) => [a, b, ...c]))]), "text/csv"), 400);
  toast("Saved two files: decks and matchups.", true);
}

addEventListener("DOMContentLoaded", boot);  // when every script on the page is in
