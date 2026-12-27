"use strict";
// The Notes page. On the left the decks people play, the biggest first, each with your note or a place for one; then your match reviews,
// your play profile and the snapshots. On the right one note, to read and to write in. The files are Markdown in your notes folder
// (core/notes.py): md.js reads what one says, and this draws it. The parts a refresh writes are marked, and can't be edited.

const { h, s, api, icon, ICONS, N, dayName, when, offer } = Lab;
const $ = (q, el = document) => el.querySelector(q);
const $$ = (q, el = document) => [...el.querySelectorAll(q)];
const store = { get(k, d) { try { return JSON.parse(localStorage.getItem(k)) ?? d; } catch (e) { return d; } }, set(k, v) { try { v === null ? localStorage.removeItem(k) : localStorage.setItem(k, JSON.stringify(v)); } catch (e) { /* private window */ } } };
const flat = x => (x || "").split(" // ")[0].toLowerCase().normalize("NFKD").replace(/[^a-z0-9]/g, "");
const P = (x, d = 1) => `${Number(x).toFixed(d)}%`;
const ask = (what, body = {}) => api(`/api/notes/${what}`, { format: fmt(), ...body });
const fmt = () => $("#format").value;

const B = { notes: [], bin: [], decks: null, found: null, q: "", note: null, view: null, edit: null, open: store.get("notes-open", { review: true, profile: true }), art: {}, asked: 0 };

function toast(msg, ok = false) {
  const t = $("#toast");
  t.textContent = msg; t.className = `toast${ok ? " ok" : ""}`;
  clearTimeout(offer.timer); clearTimeout(toast.timer); toast.timer = setTimeout(() => t.classList.add("hidden"), 7000);
}

// ------------------------------------------------------------------------------------------ loading
async function boot() {
  const q = new URLSearchParams(location.search);
  let info;
  try { info = await api("/api/info"); } catch (e) { return $("#page").replaceChildren(h("p", { class: "empty" }, e.message)); }
  const all = info.formats;
  $("#format").append(...all.map(f => h("option", { value: f }, f)));
  const want = q.get("format") || store.get("fv-format", all[0]);
  if (all.length) $("#format").value = all.includes(want) ? want : all[0];
  Lab.start({ format: () => fmt() || null, pick, formats: async () => { const now = (await api("/api/info").catch(() => info)).formats; if (JSON.stringify(now) !== JSON.stringify(all)) location.reload(); },
    fresh: async (name, said) => { if (name === fmt()) { await shelf(); if (B.note && !B.edit) open(B.note.id, true); } toast(said || `${name} is up to date.`, true); }, say: toast });
  setInterval(() => fetch("/api/info").catch(() => {}), 60000);  // the server stops when no page has asked anything for a while
  if (!all.length) return $("#page").replaceChildren(h("p", { class: "empty" }, "There's no format here yet. ", h("button", { type: "button", onclick: () => Lab.open() }, "Pick one")));
  $("#find").addEventListener("input", seek);
  $("#new").addEventListener("click", () => leave(() => startNew("note")));
  addEventListener("hashchange", route);
  addEventListener("beforeunload", e => { if (dirty()) e.preventDefault(); });
  document.addEventListener("keydown", keys);
  await shelf();
  route();
}
function pick(name) { leave(() => { $("#format").value = name; store.set("fv-format", name); Object.assign(B, { notes: [], decks: null, found: null, q: "", note: null, view: null }); $("#find").value = ""; history.replaceState(null, "", `?format=${encodeURIComponent(name)}`); Lab.paint(); shelf().then(route); }); }

async function shelf() {
  const mine = ++B.asked;
  try {
    const d = await ask("list");
    if (mine !== B.asked) return;
    took(d);
  } catch (e) { toast(e.message); }
  ask("decks").then(d => {  // the first time, the results behind them take a few seconds to read
    if (mine !== B.asked) return;
    B.decks = d.decks; paintShelf(); if (!B.edit && (B.view === "note" || !B.view)) paintPage(true);
    art(d.decks.map(x => x.face));
  }).catch(() => { if (mine === B.asked) { B.decks = []; paintShelf(); } });
}
function took(d) { B.notes = d.notes; B.bin = d.bin; B.folder = d.folder; paintShelf(); }

// What's after the # is the note on screen, so the browser's Back goes to the one before.
function route() {
  const id = decodeURIComponent(location.hash.slice(1));
  if (B.note && id === B.note.id && B.view === "note") return;
  if (dirty() && B.note) { const to = location.hash; history.replaceState(null, "", `#${encodeURIComponent(B.note.id)}`); return leave(() => { location.hash = to; }); }
  if (id === "bin") return showBin();
  if (id === "new") return B.view === "new" ? null : startNew("note");
  if (id && B.notes.some(n => n.id === id)) return open(id);
  if (id && B.notes.length) toast("That note isn't there any more.");
  B.note = null; B.view = null; paintShelf(); paintPage();
}
const go = id => { if (decodeURIComponent(location.hash.slice(1)) === id) route(); else location.hash = encodeURIComponent(id); };

async function open(id, again = false) {
  const mine = open.n = (open.n || 0) + 1;
  B.edit = null;
  let note;
  try { note = await ask("read", { id }); } catch (e) { if (mine === open.n) toast(e.message); return; }
  if (mine !== open.n) return;
  B.note = note; B.view = "note";
  paintShelf(); paintPage(again);
  document.title = `${note.title}, Notes`;
}

// The day somebody last wrote in it: a refresh changes a deck's file twice a week, and that isn't news.
const on = day => { const t = when(`${day}T12:00:00`); return /^(today|yesterday)/.test(t) ? t.split(" ")[0] : /ago/.test(t) ? t : t + (day.slice(0, 4) === String(new Date().getFullYear()) ? "" : ` ${day.slice(0, 4)}`); };

// ------------------------------------------------------------------------------------------ pictures
const faceOf = name => { const i = B.art[name]; if (!i) return null; return i.faces.find(f => flat(f.name) === flat(name)) || i.faces[0]; };
async function art(names) {
  const need = [...new Set(names)].filter(n => n && !(n in B.art));
  if (!need.length) return;
  for (const n of need) B.art[n] = null;
  let got = {};
  try { got = await api("/api/cards", { names: need }); } catch (e) { return; }
  Object.assign(B.art, got);
  for (const el of $$("[data-art]")) paintArt(el);
}
function paintArt(el) { const f = faceOf(el.dataset.art); if (f && f.art) { el.style.backgroundImage = `url("${f.art}")`; el.classList.add("has"); } }
const picture = (name, cls) => { const el = h("i", { class: cls, "data-art": name || null, "aria-hidden": "true" }); if (name) paintArt(el); return el; };

document.addEventListener("mouseover", e => {
  const el = e.target.closest(".cardname"), box = $("#peek"), f = el && faceOf(el.dataset.card);
  if (!f || !f.normal) return box.classList.add("hidden");
  $("img", box).src = f.normal;
  const r = el.getBoundingClientRect();
  Object.assign(box.style, { left: `${r.right + 262 < innerWidth ? r.right + 12 : Math.max(8, r.left - 262)}px`, top: `${Math.min(Math.max(66, r.top - 60), innerHeight - 358)}px` });
  box.classList.remove("hidden");
});

// ------------------------------------------------------------------------------------------ the list
const GROUPS = [["review", "Match reviews"], ["profile", "Play profile"], ["snapshot", "Snapshots"], ["report", "Simulation reports"], ["other", "Other notes"], ["log", "Update logs"]];
function name(n) {
  return n.title.replace(/^(VOD Review|Play Profile|Meta Snapshot|matchup-lab)\s*[-—–]?\s*/i, "").replace(/ -(.+)-$/, " ($1)").replace(/^Week of (\d{4}-\d\d-\d\d)$/, (_, d) => `Week of ${dayName(d)}`) || "All decks";
}
const dated = n => (/(\d{4}-\d\d-\d\d)/.exec(n.title) || [])[1];
function sorted(kind, list) {
  if (kind === "review" || kind === "report") return [...list].sort((a, b) => (dated(b) || "").localeCompare(dated(a) || "") || a.title.localeCompare(b.title));
  if (kind === "snapshot") return [...list].sort((a, b) => (/Week of/.test(a.title) - /Week of/.test(b.title)) || (/Week of/.test(a.title) ? b.title.localeCompare(a.title) : (b.edited || "").localeCompare(a.edited || "")));
  return [...list].sort((a, b) => name(a).localeCompare(name(b)));
}

function paintShelf() {
  const box = $("#shelf"), top = box.scrollTop, on = B.view === "note" && B.note ? B.note.id : null, had = document.activeElement && document.activeElement.id;
  const row = (n, extra = {}) => h("a", { class: `item${n.id === on ? " on" : ""}${extra.cls || ""}`, id: `n-${flat(n.id)}`, href: `#${encodeURIComponent(n.id)}`, "aria-current": n.id === on ? "page" : null, title: extra.title || null },
    extra.pic || null, h("span", { class: "nm" }, extra.name || name(n)), extra.side ? h("span", { class: "sd" }, extra.side) : null, extra.snip ? h("span", { class: "snip" }, extra.snip) : null);
  if (B.q) box.replaceChildren(...results(row));
  else {
    const decks = B.notes.filter(n => n.kind === "deck"), played = B.decks || [], there = new Set(played.map(d => d.note).filter(Boolean)), rest = sorted("deck", decks.filter(n => !there.has(n.id)));
    const kids = [];
    if (!B.decks) kids.push(h("section", {}, h("h2", {}, "Decks people play"), h("div", { class: "ghosts", "aria-hidden": "true" }, Array.from({ length: 6 }, (_, i) => h("i", { style: { width: `${88 - 9 * (i % 4)}%` } })))));
    else if (played.length) kids.push(h("section", {}, h("h2", {}, "Decks people play"), cover(played), played.map(d => (d.note
      ? row({ id: d.note, title: d.name }, { name: d.name.split(" // ")[0], pic: picture(d.face, "pic"), side: P(d.share) })
      : h("button", { type: "button", class: "item none", id: `w-${flat(d.name)}`, title: `Start a note about ${d.name.split(" // ")[0]}`, onclick: () => leave(() => write(d.name)) }, h("i", { class: "pic hole", "aria-hidden": "true" }, icon(ICONS.plus, 13)), h("span", { class: "nm" }, d.name.split(" // ")[0]), h("span", { class: "sd" }, P(d.share)))))));
    if (rest.length) kids.push(group("older", B.decks && played.length ? "Decks that have gone quiet" : "Decks", rest, n => row(n, { pic: picture(null, "pic plain") })));
    for (const [kind, title] of GROUPS) {
      const list = sorted(kind, B.notes.filter(n => n.kind === kind));
      if (list.length) kids.push(group(kind, title, list, n => row(n, { cls: n.closed ? " shut" : "", side: kind === "review" && dated(n) ? dayName(dated(n), true) : null, name: kind === "review" ? name(n).replace(/\s*\d{4}-\d\d-\d\d$/, "") : null })));
    }
    if (!B.notes.length && B.decks && !played.length) kids.push(h("p", { class: "muted" }, "No notes yet. A note about a deck gets its results added at every update."));
    if (B.bin.length) kids.push(h("a", { class: `item binned${B.view === "bin" ? " on" : ""}`, href: "#bin", id: "to-bin" }, icon(ICONS.bin, 15), h("span", { class: "nm" }, "Bin"), h("span", { class: "sd" }, B.bin.length)));
    box.replaceChildren(...kids);
  }
  box.scrollTop = top;
  if (had && had !== "find" && $(`#${CSS.escape(had)}`)) $(`#${CSS.escape(had)}`).focus({ preventScroll: true });
}
function group(kind, title, list, row) {
  const mine = B.view === "note" && B.note && list.some(n => n.id === B.note.id), shown = B.open[kind] || mine;
  return h("section", {}, h("button", { type: "button", class: "fold", id: `g-${kind}`, "aria-expanded": String(!!shown), onclick: () => { B.open[kind] = !B.open[kind]; store.set("notes-open", B.open); paintShelf(); } }, icon(ICONS.chevron, 13), h("span", {}, title), h("span", { class: "sd" }, list.length)), shown ? list.map(row) : null);
}
// How much of the field you've written about: one block a deck, as wide as its share.
function cover(played) {
  const all = played.reduce((a, d) => a + d.share, 0) || 1, has = played.filter(d => d.note), part = has.reduce((a, d) => a + d.share, 0);
  return h("div", { class: "cover" }, h("div", { class: "blocks", role: "img", "aria-label": `You have a note on ${has.length} of these ${played.length} decks, ${part.toFixed(0)}% of the field` }, played.map(d => h("i", { class: d.note ? "yes" : "", style: { flexGrow: Math.max(0.4, 100 * d.share / all).toFixed(2) }, title: `${d.name.split(" // ")[0]}, ${P(d.share)}${d.note ? "" : ": no note"}` }))),
    h("p", {}, h("b", {}, `${part.toFixed(0)}%`), ` of the field has a note, ${has.length} of ${played.length} decks`));
}

let seekTimer = null;
function seek() {
  B.q = $("#find").value.trim(); B.found = null;
  clearTimeout(seekTimer);
  if (B.q.length > 1) seekTimer = setTimeout(async () => { const q = B.q; try { const d = await ask("find", { q }); if (q === B.q) { B.found = d.found; paintShelf(); } } catch (e) { toast(e.message); } }, 160);
  paintShelf();
}
function results(row) {
  const q = flat(B.q), titled = B.notes.filter(n => flat(n.title).includes(q)), ids = new Set(titled.map(n => n.id)), inside = B.found ? B.notes.filter(n => n.id in B.found && !ids.has(n.id)) : [];
  const said = n => (B.found && B.found[n.id] ? marked(B.found[n.id], B.q) : null);
  if (!titled.length && B.found && !inside.length) return [h("p", { class: "muted" }, `Nothing here says “${B.q}”.`)];
  return [titled.length ? h("section", {}, h("h2", {}, "By name"), titled.map(n => row(n, { snip: said(n) }))) : null, inside.length ? h("section", {}, h("h2", {}, `In the text of ${inside.length} ${inside.length === 1 ? "note" : "notes"}`), inside.map(n => row(n, { snip: said(n) }))) : null].filter(Boolean);
}
function marked(text, q) {
  const at = text.toLowerCase().indexOf(q.toLowerCase().split(/\s+/).join(" "));
  return at < 0 ? text : [text.slice(0, at), h("mark", {}, text.slice(at, at + q.length)), text.slice(at + q.length)];
}

// ------------------------------------------------------------------------------------------ a note, drawn
const deckOf = note => (note && note.kind === "deck" && B.decks ? B.decks.find(d => d.note === note.id) : null);
function find(words) {  // a [[link]]: by the note's whole name, else by its title
  const w = words.replace(/#.*$/, "").trim(), hit = B.notes.find(n => n.id.replace(/^.*\//, "").slice(0, -3) === w) || B.notes.find(n => flat(n.title) === flat(w.replace(/^\[C\]/, "")));
  return hit ? hit.id : null;
}
function draw(x) {
  if (!Array.isArray(x)) return document.createTextNode(x);
  const [tag, a, kids] = x, in_ = () => kids.map(draw);
  if (tag === "card") return h("span", { class: "cardname", "data-card": a.name }, in_());
  if (tag === "mana") return h("i", { class: `mana ${/^[WUBRG]/.test(a.of) ? a.of[0] : ""}`, title: `{${a.of}}` }, a.of === "T" ? "↷" : a.of);
  if (tag === "code" && /^\[C\] .+\.md$/.test(kids[0]) && find(kids[0].slice(0, -3))) return h("a", { href: `#${encodeURIComponent(find(kids[0].slice(0, -3)))}`, class: "to-note" }, kids[0].slice(4, -3));
  if (tag === "note") return a.to ? h("a", { href: `#${encodeURIComponent(a.to)}`, class: "to-note" }, in_()) : h("span", { class: "lost", title: "There's no note with this name" }, in_());
  if (tag === "a") return h("a", { href: a.href, target: "_blank", rel: "noopener noreferrer" }, in_());
  if (tag === "callout") return h("aside", { class: `callout ${/warn|danger|bug|fail|caution|attention/.test(a.kind) ? "look" : ""}` }, h("b", {}, a.title), in_());
  if (tag === "li") return h("li", { class: a.task === undefined ? null : `task${a.task ? " done" : ""}` }, a.task === undefined ? null : h("i", { class: "box", role: "img", "aria-label": a.task ? "Done" : "Not done" }, a.task ? icon(ICONS.check, 12) : null), in_());
  if (tag === "table") return table(a, kids);
  if (tag === "ol") return h("ol", { start: a.start || null }, in_());
  if (["h1", "h2", "h3", "h4", "h5", "h6", "p", "ul", "blockquote", "pre", "code", "strong", "em", "s", "mark", "hr", "br", "span"].includes(tag)) return h(tag, {}, in_());
  return h("span", {}, in_());
}
// A column of 95% ranges is drawn as well as written: which matchups the numbers can tell apart is hard to see in "28-72%".
function table(a, rows) {
  const heads = a.words[0].map(x => x.toLowerCase().replace(/\*/g, "")), at = heads.indexOf("95% range"), win = heads.findIndex(x => /^(match )?win ?%$/.test(x));
  const cell = (c, r, k) => {
    const side = a.side[k] ? { textAlign: a.side[k] } : null;
    const m = r && k === at ? /^(\d+)[-–](\d+)%$/.exec(a.words[r][k]) : null;
    if (m) return h("td", { class: "ranged" }, range(+m[1], +m[2], parseFloat(a.words[r][win])), h("span", {}, `${m[1]}–${m[2]}%`));
    return h(r ? "td" : "th", { style: k === at ? null : side }, c.map(draw));
  };
  return h("div", { class: "wide", tabindex: a.words[0].length > 5 ? 0 : null }, h("table", {}, h("thead", {}, h("tr", {}, rows[0].map((c, k) => cell(c, 0, k)))), h("tbody", {}, rows.slice(1).map((r, i) => h("tr", {}, r.map((c, k) => cell(c, i + 1, k)))))));
}
function range(lo, hi, at, w = 92, from = 0, to = 100) {
  const x = p => 4 + Math.max(0, Math.min(1, (p - from) / (to - from))) * (w - 8), side = lo > 50 ? "over" : hi < 50 ? "under" : "";
  return s("svg", { width: w, height: 14, viewBox: `0 0 ${w} 14`, class: `range ${side}`, "aria-hidden": "true" }, s("line", { x1: x(from), x2: x(to), y1: 7, y2: 7, class: "all" }), s("line", { x1: x(50), x2: x(50), y1: 0, y2: 14, class: "half" }), s("line", { x1: x(lo), x2: x(hi), y1: 7, y2: 7, class: "span" }), Number.isFinite(at) ? s("circle", { cx: x(at), cy: 7, r: 3.5, class: "at" }) : s("g", {}));
}

function paintPage(keep = false) {
  const page = $("#page"), top = page.scrollTop, n = B.note;
  $(".book").classList.toggle("reading", !!B.view);
  if (!n) { document.title = "Notes"; page.replaceChildren(welcome()); return; }
  const d = deckOf(n), ctx = { cards: n.cards, find };
  const parts = n.parts.map((p, i) => part(p, i, ctx)), heads = n.parts.map((p, i) => [p.heading, i, p.tool]).filter(x => x[0]);
  const editable = n.parts.some(p => !p.tool), end = n.kind !== "deck" ? -1 : n.parts.findIndex((p, i) => p.heading && p.tool && n.parts.slice(i).every(x => x.tool));
  const add = editable || n.kind === "snapshot" ? h("div", { class: "more", id: "add-part" }, B.edit && B.edit.part === n.parts.length ? editor() : h("button", { type: "button", class: "ghost", id: "add-open", onclick: () => edit(n.parts.length, "## ") }, icon(ICONS.plus, 14), "Add a section")) : null;
  parts.splice(end > 0 ? end : parts.length, 0, add);
  page.replaceChildren(h("div", { class: `sheet-of ${n.kind}` },
    head(n, d),
    B.edit && B.edit.part === null ? editor() : h("div", { class: "spread" }, h("div", { class: "text" }, parts, foot(n)), heads.length > 2 ? h("nav", { class: "outline", "aria-label": "In this note" }, heads.map(([t, i, tool]) => h("a", { href: `#part-${i}`, class: tool ? "tool" : null, onclick: e => { e.preventDefault(); $(`#part-${i}`).scrollIntoView({ block: "start", behavior: matchMedia("(prefers-reduced-motion: reduce)").matches ? "auto" : "smooth" }); } }, t))) : null)));
  page.scrollTop = keep ? top : 0;
  art([d && d.face, ...$$(".cardname", page).map(x => x.dataset.card)]);
  if (B.edit) grow($("textarea", page));
}

function head(n, d) {
  const all = !B.edit && n.kind !== "log" && n.parts.some(p => !p.tool), b = (id, ic, text, go) => h("button", { type: "button", class: "ghost", id, onclick: go }, icon(ic, 15), text);
  const sub = n.kind === "profile" ? "Counted from your reviewed games, so there's nothing to edit here" : n.kind === "log" ? "Written by every update" : n.kind === "review" ? "Match review" : n.kind === "report" ? "Simulation report" : n.kind === "snapshot" ? (/^Snapshots\//.test(n.id) ? "One entry an update" : "Written at every update") : null;
  return h("header", { class: `cap${d && d.face ? " pictured" : ""}` }, d && d.face ? picture(d.face, "banner") : null,
    h("a", { class: "to-all", href: "#" }, icon(ICONS.back, 14), "All notes"),
    B.edit && B.edit.name !== undefined ? naming() : h("h1", {}, heading(n, d)),
    h("p", { class: "meta" }, [sub, n.facts.colors && /^[WUBRG]+$/.test(n.facts.colors) ? h("span", { class: "pips", role: "img", "aria-label": `Colours: ${n.facts.colors}` }, [...n.facts.colors].map(c => h("i", { class: c }))) : null, n.written ? `Written ${on(n.written)}` : null, n.kind === "deck" && !n.written ? `Results from ${when(n.edited).replace(/^on /, "")}` : null].filter(Boolean).map(x => h("span", {}, x))),
    d ? figures(d) : null,
    h("div", { class: "acts" }, all ? b("edit-all", ICONS.pen, "Edit the whole note", () => edit(null, n.whole)) : null, n.kind === "deck" && d ? h("a", { class: "btn", href: `format.html?format=${encodeURIComponent(fmt())}&deck=${encodeURIComponent(d.name)}#decks` }, "Its results and lists") : null,
      ["deck", "review", "other", "report"].includes(n.kind) && !B.edit ? h("button", { type: "button", class: "ghost", id: "rename", onclick: () => { B.edit = { name: n.title }; paintPage(true); $("#new-name").select(); } }, "Rename") : null,
      B.edit ? null : b("delete", ICONS.bin, "Delete", () => remove(n))));
}
function heading(n, d) {
  const t = name(n);
  if (n.kind === "deck" && d) return d.name.split(" // ")[0];
  if (n.kind === "profile") return t === "All decks" ? "Your play profile" : `Your play with ${t}`;
  if (n.kind === "review" || n.kind === "report") return t.replace(/\s*\d{4}-\d\d-\d\d$/, "");
  return n.kind === "snapshot" && !/^Week of/.test(t) ? `${t} meta snapshot` : t;
}
function figures(d) {
  const fig = (v, w, ...small) => h("div", {}, h("div", {}, h("b", {}, v), h("span", {}, w)), h("div", { class: "small" }, small));
  return h("div", { class: "figs" }, fig(P(d.share), "of the field", d.move ? h("span", { class: d.move > 0 ? "up" : "down" }, `${d.move > 0 ? "+" : "−"}${Math.abs(d.move).toFixed(1)} in two weeks`) : null),
    d.rate !== null ? fig(P(d.rate), `of ${N(d.wins + d.losses)} matches won`, range(d.lo, d.hi, d.rate, 110, 30, 70), h("span", {}, `${d.lo.toFixed(0)}–${d.hi.toFixed(0)}% is the 95% range`)) : null);
}
function part(p, i, ctx) {
  const n = B.note, editing = B.edit && B.edit.part === i;
  if (editing) return h("section", { id: `part-${i}`, class: "part" }, editor());
  let tree = Md.read(p.text, ctx);
  if (!p.heading) tree = tree.filter((x, k) => !(x[0] === "h1" && k < 2 && (flat(x[1].text).includes(flat(name(n))) || flat(n.title).includes(flat(x[1].text)) || n.kind !== "other")));
  while (tree.length && tree[tree.length - 1][0] === "hr") tree.pop();
  const title = p.heading ? tree.shift() : null, bare = !tree.length;
  if (!p.heading && bare) return null;
  const pen = p.tool || B.edit ? null : h("button", { type: "button", class: "pen", id: `pen-${i}`, "aria-label": `Edit ${p.heading || "the opening"}`, onclick: () => edit(i, trimmed(p.text)) }, icon(ICONS.pen, 14), "Edit");
  return h("section", { id: `part-${i}`, class: `part${p.tool && n.kind === "deck" ? " tool" : ""}${p.heading ? "" : " opening"}` },
    title ? h("div", { class: "top-line" }, draw(["h2", {}, title[2]]), p.tool && n.kind === "deck" ? h("span", { class: "by" }, "Rewritten at every update") : pen) : pen,
    bare ? h("p", { class: "blank" }, "Nothing here yet. ", h("button", { type: "button", class: "link", id: `write-${i}`, onclick: () => edit(i, `${trimmed(p.text)}\n\n`) }, "Write it")) : tree.map(draw));
}
const trimmed = t => t.replace(/^\n+/, "").replace(/(\s*\n---[ \t]*)?\s*$/, "");
function foot(n) {
  const src = n.facts.sources;
  return h("footer", {}, src ? h("details", {}, h("summary", {}, "Sources"), h("p", {}, Md.inline(src, {}).map(draw))) : null, h("p", { class: "path" }, n.path));
}
function welcome() {
  const gap = (B.decks || []).filter(d => !d.note && !d.vague).slice(0, 3), late = B.notes.filter(n => n.written && (["deck", "review"].includes(n.kind) || n.kind === "other" && !/^\[C\]/.test(n.id))).sort((a, b) => b.written.localeCompare(a.written)).slice(0, 5);
  return h("div", { class: "welcome" }, h("h1", {}, B.notes.length ? "Your notes" : "Start a note"),
    h("p", {}, "What you know about the format, beside what the results say. Write here or in any program that opens Markdown: they're the same files."),
    gap.length ? h("section", {}, h("h2", {}, "Played a lot, and no note"), h("ul", { class: "tiles" }, gap.map(d => h("li", {}, h("button", { type: "button", id: `g-${flat(d.name)}`, onclick: () => write(d.name) }, picture(d.face, "banner"), h("b", {}, d.name.split(" // ")[0]), h("span", {}, `${P(d.share)} of the field${d.rate !== null ? `, wins ${P(d.rate, 0)}` : ""}`), h("em", {}, "Start its note")))))) : null,
    late.length ? h("section", {}, h("h2", {}, "Written lately"), h("ul", { class: "late" }, late.map(n => h("li", {}, h("a", { href: `#${encodeURIComponent(n.id)}` }, h("b", {}, name(n).replace(/\s*\d{4}-\d\d-\d\d$/, "")), h("span", { class: "muted" }, on(n.written)), h("span", { class: "say" }, n.lead)))))) : null);
}

// ------------------------------------------------------------------------------------------ writing
// B.edit: part is the place of one in the note, one past the last for a new one, or null for all of it. text is what's typed so far, and
// kept in the browser as it's typed, so a closed tab loses nothing.
const draftKey = part => `note-draft:${fmt()}:${B.note.id}:${part}`;
const dirty = () => !!(B.edit && B.edit.text !== undefined && B.edit.text.trim() !== B.edit.was.trim());
function edit(part, text) {
  leave(() => {
    const had = store.get(draftKey(part), null);
    B.edit = { part, was: text, text: had && had.text !== text ? had.text : text, saved: had ? had.when : null, from: had && had.version !== B.note.version };
    paintPage(true);
    const t = $("#page textarea");
    t.focus({ preventScroll: true }); t.setSelectionRange(t.value.length, t.value.length);
    const box = t.closest(".editor"); if (box.getBoundingClientRect().top < 70 || part === B.note.parts.length) box.scrollIntoView({ block: part === null ? "start" : "center" });
  });
}
function editor() {
  const E = B.edit, all = E.part === null, isNew = E.part === B.note.parts.length;
  const look = all ? h("div", { class: "text preview", "aria-label": "How it will look" }) : null, note = B.note;
  const show = () => { if (look) look.replaceChildren(...Md.read(E.text, { cards: note.cards, find }).map(draw)); };
  const typed = () => { E.text = t.value; store.set(draftKey(E.part), { text: t.value, version: note.version, when: new Date(Date.now() - new Date().getTimezoneOffset() * 6e4).toISOString().slice(0, 19) }); if (!all) grow(t); clearTimeout(E.timer); E.timer = setTimeout(show, 120); };
  const t = h("textarea", { spellcheck: "true", "aria-label": all ? "The whole note" : isNew ? "The new section" : `The section ${note.parts[E.part].heading || "at the top"}`, oninput: typed, onkeydown: e => {
    if ((e.ctrlKey || e.metaKey) && ["s", "Enter"].includes(e.key)) { e.preventDefault(); save(); }
    if ((e.ctrlKey || e.metaKey) && e.key === "b") { e.preventDefault(); wrap(t, "**"); }
    if ((e.ctrlKey || e.metaKey) && e.key === "i") { e.preventDefault(); wrap(t, "*"); }
    if (e.key === "Enter" && !e.shiftKey && !e.ctrlKey && !e.metaKey) carry(e, t);
    if (e.key === "Escape") { e.stopPropagation(); quit(); }
  } });
  t.value = E.text;
  if (all) t.addEventListener("scroll", () => { const p = t.scrollTop / Math.max(1, t.scrollHeight - t.clientHeight); look.scrollTop = p * (look.scrollHeight - look.clientHeight); });
  show();
  const tool = (label, title, go) => h("button", { type: "button", title, onclick: () => { go(); t.focus(); } }, label);
  return h("div", { class: `editor${all ? " all" : ""}` },
    h("div", { class: "tools" }, tool(h("b", {}, "B"), "Bold (Ctrl+B)", () => wrap(t, "**")), tool(h("i", {}, "I"), "Italic (Ctrl+I)", () => wrap(t, "*")), tool("Heading", "A heading inside this section", () => line(t, "### ")), tool("List", "A list", () => line(t, "- ")),
      tool("Table", "A table of cards", () => put(t, "\n| Card | Role |\n|---|---|\n|  |  |\n")), E.saved ? h("span", { class: "kept" }, `From ${when(E.saved)}, not saved. `, h("button", { type: "button", class: "link", onclick: () => { store.set(draftKey(E.part), null); E.text = E.was; E.saved = null; paintPage(true); } }, "Go back to the note")) : null),
    all ? h("div", { class: "both" }, t, look) : t,
    all && note.parts.some(p => p.tool && p.heading) ? h("p", { class: "muted" }, "A heading with nothing under it is a part every update writes. Leave it where you want the numbers.") : null,
    h("div", { class: "acts" }, h("button", { type: "button", class: "primary", id: "save", onclick: save }, "Save"), h("button", { type: "button", class: "ghost", onclick: quit }, "Cancel"),
      !all && !isNew && note.parts[E.part].heading ? h("button", { type: "button", class: "link cut", onclick: () => cut(E.part) }, "Take this section out") : null, h("span", { class: "muted" }, "Ctrl+S saves")));
}
const grow = t => { if (t && !t.closest(".all")) { const top = $("#page").scrollTop; t.style.height = "auto"; t.style.height = `${Math.max(120, t.scrollHeight + 2)}px`; $("#page").scrollTop = top; } };
function put(t, text) { t.setRangeText(text, t.selectionStart, t.selectionEnd, "end"); t.dispatchEvent(new Event("input")); }
function wrap(t, m) {
  const { selectionStart: a, selectionEnd: b, value: v } = t, on = v.slice(a - m.length, a) === m && v.slice(b, b + m.length) === m;
  if (on) { t.setRangeText(v.slice(a, b), a - m.length, b + m.length, "select"); } else { t.setRangeText(m + v.slice(a, b) + m, a, b, "end"); t.setSelectionRange(a + m.length, b + m.length); }
  t.dispatchEvent(new Event("input"));
}
function line(t, mark) {  // on every line that's selected, or off again when they all have it
  const v = t.value, a = v.lastIndexOf("\n", t.selectionStart - 1) + 1, e = v.indexOf("\n", t.selectionEnd), b = e < 0 ? v.length : e, rows = v.slice(a, b).split("\n"), all = rows.every(r => r.startsWith(mark));
  t.setRangeText(rows.map(r => (all ? r.slice(mark.length) : mark + r)).join("\n"), a, b, "end");
  t.dispatchEvent(new Event("input"));
}
function carry(e, t) {  // Enter in a list starts the next item, and in an empty one ends the list
  const a = t.selectionStart, from = t.value.lastIndexOf("\n", a - 1) + 1, m = /^(\s*)([-*+]|(\d+)[.)])(\s+)(\[[ xX]\]\s+)?(.*)$/.exec(t.value.slice(from, a));
  if (!m || a !== t.selectionEnd) return;
  e.preventDefault();
  if (!m[6]) { t.setRangeText("", from, a, "end"); return t.dispatchEvent(new Event("input")); }
  put(t, `\n${m[1]}${m[3] ? `${+m[3] + 1}${m[2].slice(m[3].length)}` : m[2]}${m[4]}${m[5] ? "[ ] " : ""}`);
}
async function save() {
  const E = B.edit;
  if (!E || E.busy) return;
  if (!dirty()) return quit();
  if (E.part === B.note.parts.length && !/^## +\S/m.test(E.text)) return toast("Give the section a heading: a line that starts with ## and says what it's about.");
  E.busy = true; $("#save").disabled = true;
  try {
    const note = await ask("save", { id: B.note.id, version: B.note.version, text: E.text, ...(E.part === null ? {} : { part: E.part }) });
    store.set(draftKey(E.part), null);
    clearTimeout(E.timer);
    B.note = note; B.edit = null;
    paintPage(true); toast("Saved.", true);
    ask("list").then(took).catch(() => {});
  } catch (e) { E.busy = false; const b = $("#save"); if (b) b.disabled = false; B.stale = /^This note changed/.test(e.message); toast(e.message); }
}
async function cut(i) {
  const n = B.note, was = n.whole;
  try {
    const note = await ask("save", { id: n.id, version: n.version, text: "", part: i });
    store.set(draftKey(i), null);
    B.note = note; B.edit = null; paintPage(true);
    offer(`${n.parts[i].heading} is out of the note.`, "Put it back", async () => { try { B.note = await ask("save", { id: n.id, version: note.version, text: was }); paintPage(true); } catch (e) { toast(e.message); } });
  } catch (e) { toast(e.message); }
}
function quit() { if (!B.edit) return; const f = () => { if (B.edit && B.edit.part !== undefined) store.set(draftKey(B.edit.part), null); clearTimeout(B.edit && B.edit.timer); B.edit = null; if (B.view === "note") paintPage(true); }; if (dirty()) leave(f); else f(); }
// Going somewhere else with something unsaved: ask, in the place it's being written.
function leave(then) {
  if (!dirty()) { if (B.edit && B.view === "note") B.edit = null; return then(); }
  const box = $(".editor .acts");
  if (!box || $(".sure", box)) return;
  const sure = h("div", { class: "sure", role: "alert" }, "This isn't saved.", h("button", { type: "button", class: "primary", id: "sure-save", onclick: async () => { sure.remove(); await save(); if (!B.edit) then(); } }, "Save it"), h("button", { type: "button", onclick: () => { store.set(draftKey(B.edit.part), null); clearTimeout(B.edit.timer); B.edit = null; if (B.view === "note") { if (B.stale) open(B.note.id, true); else paintPage(true); } B.stale = false; then(); } }, "Throw it away"), h("button", { type: "button", class: "ghost", onclick: () => sure.remove() }, "Keep writing"));
  box.append(sure); sure.scrollIntoView({ block: "nearest" }); $("#sure-save").focus();
}

// ------------------------------------------------------------------------------------------ new, renamed, deleted
async function write(title, kind = "deck") {
  try { const n = await ask("new", { title, kind }); await shelf(); B.note = null; go(n.id); if (kind === "deck") setTimeout(() => { const b = $("#page .blank button"); if (b) b.focus({ preventScroll: true }); }, 400); } catch (e) { toast(e.message); }
}
function startNew() {
  B.note = null; B.edit = null; B.view = "new"; paintShelf();
  $(".book").classList.add("reading");
  const names = (B.decks || []).filter(d => !d.note).map(d => d.name.split(" // ")[0]), box = h("input", { type: "text", id: "new-title", list: "deck-names", autocomplete: "off", placeholder: "Regional plan, or a deck's name", maxlength: 120, oninput: () => say() });
  const what = h("p", { class: "muted" }), say = () => { const d = (B.decks || []).find(x => flat(x.name) === flat(box.value)); what.textContent = d && d.note ? `There's a note for ${d.name} already.` : d ? "That's a deck, so its results go in the note and are kept up to date." : "A page of your own. No update touches it."; };
  $("#page").replaceChildren(h("form", { class: "welcome new", onsubmit: e => { e.preventDefault(); const d = (B.decks || []).find(x => flat(x.name) === flat(box.value)); if (d && d.note) return go(d.note); write(d ? d.name : box.value, d ? "deck" : "note"); } },
    h("a", { class: "to-all", href: "#" }, icon(ICONS.back, 14), "All notes"), h("h1", {}, "New note"), h("label", { for: "new-title" }, "What's it about?"), box, h("datalist", { id: "deck-names" }, names.map(x => h("option", { value: x }))), what, h("div", { class: "acts" }, h("button", { type: "submit", class: "primary" }, "Start writing"))));
  say(); box.focus();
  if (location.hash !== "#new") history.pushState(null, "", "#new");
}
function naming() {
  const box = h("input", { type: "text", id: "new-name", value: B.note.title, maxlength: 120, "aria-label": "The note's name" }), stop = () => { B.edit = null; paintPage(true); };
  return h("form", { class: "naming", onsubmit: async e => { e.preventDefault(); try { const { id } = await ask("rename", { id: B.note.id, title: box.value }); B.edit = null; B.note = null; await shelf(); history.replaceState(null, "", `#${encodeURIComponent(id)}`); open(id); } catch (x) { toast(x.message); } }, onkeydown: e => { if (e.key === "Escape") { e.stopPropagation(); stop(); } } },
    box, h("button", { type: "submit", class: "primary" }, "Rename"), h("button", { type: "button", class: "ghost", onclick: stop }, "Cancel"), B.note.kind === "deck" ? h("p", { class: "muted" }, "A deck's note gets the results of the deck it's named after.") : null);
}
async function remove(n) {
  try {
    const d = await ask("delete", { id: n.id });
    B.note = null; B.view = null; took(d); history.replaceState(null, "", location.pathname + location.search); paintPage();
    ask("decks").then(x => { B.decks = x.decks; paintShelf(); paintPage(); }).catch(() => {});
    offer(`${name(n)} is in the bin.`, "Put it back", () => restore(d.binned));
  } catch (e) { toast(e.message); }
}
async function restore(id) {
  try { const d = await ask("restore", { id }); took(d); await shelf(); if (B.view === "bin" && B.bin.length) showBin(); else go(d.back[0]); } catch (e) { toast(e.message); }
}
function showBin() {
  B.note = null; B.edit = null; B.view = "bin"; paintShelf();
  $(".book").classList.add("reading");
  const gone = async id => { try { took(await ask("empty", id ? { id } : {})); if (B.bin.length) showBin(); else go(""); } catch (e) { toast(e.message); } };
  const sure = (b, id, text) => { b.replaceWith(h("span", { class: "sure" }, text, h("button", { type: "button", class: "link bad", onclick: () => gone(id) }, "Delete for good"), h("button", { type: "button", class: "link", onclick: showBin }, "Keep"))); };
  $("#page").replaceChildren(h("div", { class: "welcome bin" }, h("a", { class: "to-all", href: "#" }, icon(ICONS.back, 14), "All notes"), h("h1", {}, "Bin"), h("p", {}, B.bin.length ? "Deleted notes stay here until you empty it." : "It's empty."),
    h("ul", {}, B.bin.map(x => h("li", {}, h("b", {}, x.what), h("span", { class: "muted" }, `Deleted ${when(x.when)}`), h("span", { class: "do" }, h("button", { type: "button", class: "link", onclick: () => restore(x.id) }, "Put back"), h("button", { type: "button", class: "link quiet", onclick: e => sure(e.target, x.id, "There's no way back from this. ") }, "Delete for good"))))),
    B.bin.length > 1 ? h("button", { type: "button", class: "ghost", onclick: e => sure(e.target, null, `All ${B.bin.length} go, and there's no way back. `) }, "Empty the bin") : null));
}

function keys(e) {
  const typing = /^(INPUT|TEXTAREA|SELECT)$/.test(document.activeElement.tagName);
  if (e.key === "/" && !typing) { e.preventDefault(); $("#find").focus(); $("#find").select(); }
  if (e.key === "Escape" && document.activeElement.id === "find") { $("#find").value = ""; seek(); }
  if ((e.key === "ArrowDown" || e.key === "ArrowUp") && (document.activeElement.id === "find" || document.activeElement.closest("#shelf"))) {
    const all = $$("#shelf .item, #shelf .fold"), i = all.indexOf(document.activeElement), to = all[i + (e.key === "ArrowDown" ? 1 : -1)];
    e.preventDefault(); if (to) to.focus(); else if (i === 0) $("#find").focus();
  }
}
boot();
