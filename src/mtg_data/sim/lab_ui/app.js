"use strict";
// The Simulate page. Talks to lab_server.py; no framework, no build step.

const cap = s => s[0].toUpperCase() + s.slice(1);
const styleName = s => s.split("-").map(cap).join(", ");  // "midrange-cautious" -> "Midrange, Cautious"
const pct = (x, d = 1) => (x === null || x === undefined ? "–" : `${Number(x).toFixed(d)}%`);
const shortest = name => short(name).split(",")[0];
const secs = s => { s = Math.round(s); return s >= 60 ? `${Math.floor(s / 60)}m ${String(s % 60).padStart(2, "0")}s` : `${s}s`; };

// ------------------------------------------------------------------------------------------ state
const S = {
  info: null, format: null, pool: null, poolName: null, pools: [], formatInfo: null,
  deck: { text: "", check: null, name: null },
  variants: [], games: 1000, policy: "aggro-tapout", realistic: true, turns: 15, workers: 3,
  mode: "meta", top: 10, ticked: new Set(), styles: {},
  run: null, results: null, openRow: null,
  replay: null, step: 0, playing: null,
};

// ------------------------------------------------------------------------------------------ card images
const Cards = {
  info: {}, pending: new Set(), asked: new Set(), timer: null,
  get(name) { return name ? this.info[name] : null; },
  want(names) {
    for (const n of names) if (n && !this.info[n] && !this.asked.has(n)) this.pending.add(n);
    if (this.pending.size && !this.timer) this.timer = setTimeout(() => this.flush(), 30);
  },
  async flush() {
    this.timer = null;
    const names = [...this.pending];
    this.pending.clear();
    names.forEach(n => this.asked.add(n));
    try {
      const got = await api("/api/cards", { names });
      Object.assign(this.info, got);
      paintCards();
    } catch (e) { /* offline: names stay as text */ }
  },
  face(name, faceName) {
    const c = this.info[name] || this.info[faceName];
    if (!c) return null;
    return (faceName && c.faces.find(f => f.name === faceName)) || c.faces[0];
  },
};

const Tokens = {
  info: {}, pending: new Map(), asked: new Set(), timer: null,
  key(c) { return `${c.face}|${c.base?.[0] ?? c.p}|${c.base?.[1] ?? c.t}|${["W", "U", "B", "R", "G"].filter(x => (c.colors || []).includes(x)).join("")}`; },
  want(c) {
    const k = this.key(c);
    if (!this.info[k] && !this.asked.has(k)) this.pending.set(k, { name: c.face, p: c.base?.[0] ?? c.p, t: c.base?.[1] ?? c.t, colors: c.colors || [] });
    if (this.pending.size && !this.timer) this.timer = setTimeout(() => this.flush(), 60);
    return k;
  },
  async flush() {
    this.timer = null;
    const items = [...this.pending.entries()];
    this.pending.clear();
    items.forEach(([k]) => this.asked.add(k));
    try {
      Object.assign(this.info, await api("/api/tokens", { tokens: items.map(([, v]) => v) }));
      paintCards();
    } catch (e) { /* offline */ }
  },
};

// Elements waiting for an image carry data-card (and data-face); paintCards fills them in when the info arrives.
function paintCards(root = document) {
  for (const el of $$("[data-card], [data-token]", root)) {
    if (el.dataset.painted) continue;
    const tk = el.dataset.token ? Tokens.info[el.dataset.token] : null;
    const f = el.dataset.token ? (tk ? tk.faces[0] : null) : Cards.face(el.dataset.card, el.dataset.face);
    if (!f) continue;
    const kind = el.dataset.kind || "normal";
    if (kind === "art") {
      if (f.art) { el.style.backgroundImage = `url("${f.art}")`; el.classList.remove("empty-art"); el.textContent = ""; }
    } else if (f.normal) {
      const img = $("img", el);
      if (img) { img.src = f.normal; img.alt = f.name; img.classList.remove("hidden"); }
      const ph = $(".noimg", el);
      if (ph) ph.remove();
      const np = $(".nameplate", el);
      if (np) np.remove();
    }
    el.dataset.painted = "1";
  }
}

function artChip(name, cls = "chip") {
  const el = h("div", { class: `${cls} empty-art`, "data-card": name, "data-kind": "art", title: short(name) });
  Cards.want([name]);
  return el;
}

// A card on the table: the real card image from Scryfall, or (tokens, offline) a plain frame with its name.
function cardEl(c, opts = {}) {
  const token = !!c.token;
  const cls = ["mc", opts.size || "", token ? "token" : "", c.tapped ? "tapped" : "", c.sick ? "sick" : "", opts.isNew ? "new" : "",
    c.attacking ? "atk" : ""].join(" ");
  if (c.hidden) return h("div", { class: `mc back ${opts.size || ""}`, title: "A card you never saw" });
  const label = c.face || short(c.name) || "Token";
  const el = h("div", { class: cls, title: c.printed ? `${label} (printed: ${c.printed})` : label });
  if (!token && c.name) {
    el.dataset.card = c.name;
    if (c.face && c.face !== c.name) el.dataset.face = c.printed || c.face;
    el.append(h("img", { class: "hidden", alt: label, loading: "lazy", draggable: "false" }));
    el.append(h("div", { class: "noimg" }, h("div", { class: "tn" }, label), h("div", { class: "tt" }, (c.types || []).join(" "))));
    el.append(h("div", { class: "nameplate" }, label));
    Cards.want([c.name]);
  } else {
    const kw = (c.kw || []).filter(k => !["Flash"].includes(k)).join(", ");
    if (token) {
      el.dataset.token = Tokens.want(c);
      el.append(h("img", { class: "hidden", alt: label, draggable: "false" }));
    }
    el.append(h("div", { class: "noimg" },
      h("div", {}, h("div", { class: "tn" }, label), h("div", { class: "tt" }, kw)),
      h("div", { class: "tt" }, c.creature ? `${c.base?.[0] ?? c.p}/${c.base?.[1] ?? c.t}` : "")));
  }
  if (c.creature && c.p !== undefined && c.p !== null) {
    const bp = c.base && c.base[0] !== null ? c.base[0] : c.p, bt = c.base && c.base[1] !== null ? c.base[1] : c.t;
    const cls2 = c.p > bp || c.t > bt ? "buff" : c.p < bp || c.t < bt ? "hurt" : "";
    el.append(h("div", { class: `pt ${cls2}` }, `${c.p}/${c.t}`));
  }
  if (c.pw && c.loyalty !== null && c.loyalty !== undefined) el.append(h("div", { class: "loy" }, c.loyalty));
  if (opts.count && opts.count > 1) el.append(h("div", { class: "cnt" }, `×${opts.count}`));
  const ctr = c.counters || {};
  if (ctr.P1P1) el.append(h("div", { class: "ctr", title: `${ctr.P1P1} +1/+1 counter${ctr.P1P1 > 1 ? "s" : ""}` }, `+1/+1 ×${ctr.P1P1}`));
  else if (ctr.M1M1) el.append(h("div", { class: "ctr minus", title: `${ctr.M1M1} −1/−1 counter${ctr.M1M1 > 1 ? "s" : ""}` }, `−1/−1 ×${ctr.M1M1}`));
  if (c.cmd) el.append(h("div", { class: "flag" }, "CMD"));
  else if (c.blank) el.append(h("div", { class: "flag" }, "NO ABILITIES"));
  else if (c.printed) el.append(h("div", { class: "flag" }, "SWAPPED"));
  return el;
}

// hover zoom
document.addEventListener("mouseover", e => {
  const el = e.target.closest(".mc[data-card], .chip[data-card], .card-ref[data-card]");
  const z = $("#zoom");
  if (!el) { z.classList.add("hidden"); return; }
  const f = Cards.face(el.dataset.card, el.dataset.face);
  if (!f || !f.normal) return;
  $("img", z).src = f.normal;
  const r = el.getBoundingClientRect();
  const left = r.right + 260 < innerWidth ? r.right + 12 : Math.max(8, r.left - 262);
  const top = Math.min(Math.max(8, r.top - 40), innerHeight - 360);
  Object.assign(z.style, { left: `${left}px`, top: `${top}px` });
  z.classList.remove("hidden");
});

// ------------------------------------------------------------------------------------------ boot
async function boot() {
  try {
    S.info = await api("/api/info");
  } catch (e) {
    return noOpponents(e.message);
  }
  Lab.start({ format: () => $("#format").value, pick: pickFormat, formats: newFormats, fresh: (name, said) => { if (name === S.format && !S.poolName) loadFormat(); toast(said || `${name} is up to date.`, true); }, say: toast });
  const st = S.info.settings || {};
  const own = !PHONE || st.phone;  // the first version for phones kept a PC's sizes without being asked
  S.games = own && st.games || (PHONE ? 200 : 1000);
  S.policy = st.policy || "aggro-tapout";
  S.realistic = st.realistic !== false;
  $("#opp-style").value = S.realistic ? "real" : "simple";
  S.turns = (st.v >= 4 && st.turns) || 15;  // 10 was the default before 4.0, and left 44% of games against Four-Color Control going
  S.top = own && st.top || (PHONE ? 5 : 10);
  S.workers = Math.max(1, Math.min(S.info.cores, st.workers || Math.max(1, S.info.cores - 1)));
  S.styles = st.styles || {};
  S.variants = (st.variants || []).map(v => v.map(x => ({ out: x.out || "", in: x.in || "" })));
  S.deck.text = st.deck || "";
  S.deck.name = st.deck_name || null;
  S.lists = st.lists || {};
  S.poolName = st.pool || null;
  S.ticked = new Set(st.ticked || []);
  if (S.ticked.size) { S.mode = "pick"; $('input[name="mode"][value="pick"]').checked = true; }

  for (const [id, set] of [["#position", S.info.positions], ["#pacing", S.info.pacings]])
    for (const k of Object.keys(set)) $(id).append(h("option", { value: k, title: set[k] }, cap(k)));
  paintStyle();
  $("#turns").value = S.turns;
  $("#workers").value = S.workers;
  $("#workers").max = S.info.cores;
  $("#top").value = S.top;
  $("#deck-text").value = S.deck.text;
  paintGames();
  renderVariants();

  const sel = $("#format");
  sel.innerHTML = "";
  if (!S.info.formats.length) {
    $("#fmt-status").textContent = "";
    return noOpponents("No format has any lists yet. Add one from the menu at the top.");
  }
  for (const f of S.info.formats) sel.append(h("option", { value: f }, f));
  const ask = new URLSearchParams(location.search);  // from the Format page: ?format=Standard&vs=Dimir Midrange
  sel.value = [ask.get("format"), st.format, S.info.formats[0]].find(f => S.info.formats.includes(f));
  Lab.paint();
  if (S.poolName) showPool();
  setInterval(() => { if (!S.run || S.run.status !== "running") fetch("/api/run").catch(() => {}); }, 20000);  // keeps the server up, during the first load too
  if (st.format && sel.value !== st.format) swapList(st.format, sel.value);  // the list that's saved is the last format's
  const handed = ask.get("mine") && sessionStorage.getItem("prep-list");  // your list, from the Prep tab's Simulate it button
  if (handed) {  // in before the format loads, so the load checks it once and saves it, and the list that was here never races it
    sessionStorage.removeItem("prep-list");
    $("#deck-text").value = S.deck.text = handed;
    S.deck.name = "pasted list";  // checkDeck names it after its commander
    history.replaceState(null, "", `?format=${encodeURIComponent(sel.value)}`);  // a reload keeps what's on the page, not the hand-over
  }
  await loadFormat();
  if (ask.get("vs")) tickFrom(ask.get("vs"));
  pollRun(true);
}

function pickFormat(name) { $("#format").value = name; Lab.paint(); loadFormat(); }
// The list of formats changed in the header's menu. One that's gone from it isn't on the page any more either.
async function newFormats() {
  S.info.formats = (await api("/api/info").catch(() => S.info)).formats;
  const had = $("#format").value, first = !had;
  $("#format").replaceChildren(...S.info.formats.map(f => h("option", { value: f }, f)));
  if (first && S.info.formats.length) return location.reload();
  if (S.info.formats.includes(had)) $("#format").value = had; else if (S.info.formats.length) loadFormat();
  Lab.paint();
}

// One matchup, picked on the Format page. The two pages can name a deck a little differently, so spelling is ignored.
function tickFrom(name) {
  const flat = x => short(x).toLowerCase().replace(/[^a-z0-9]/g, ""), p = S.pools.find(q => flat(q.name) === flat(name));
  if (!p) return toast(`There aren't ${S.formatInfo?.min_lists || 3} full lists of ${short(name)} on file yet, so it can't be played against.`);
  S.mode = "pick"; S.ticked = new Set([p.name]);
  $('input[name="mode"][value="pick"]').checked = true;
  tab("matchups");
  renderOpps();
}

// How big the run is, before it starts. The pace is the last run's, a core at a time, so it holds when the cores change.
// A phone plays on every process the app has for games: it has no Cores box.
function sizeUp() {
  const n = S.games * chosenOpps().length * (swapLines().length + 1), pace = keep.get(`lab-pace-core-${S.format}`, 0);
  const cores = PHONE ? S.info.cores : S.workers;
  if (n && (!S.run || S.run.status !== "running")) setStatus(`${N(n)} games in all${pace ? `, about ${secs(n / (pace * cores))}` : ""}`);
}
function save() {
  sizeUp();
  api("/api/settings", {
    v: 4, phone: PHONE || undefined, format: S.format, games: S.games, policy: S.policy, realistic: S.realistic, turns: S.turns, top: S.top,
    workers: S.workers, styles: S.styles, variants: S.variants, deck: $("#deck-text").value, deck_name: S.deck.name, lists: S.lists, pool: S.poolName,
    ticked: S.mode === "pick" ? [...S.ticked] : [],
  }).catch(() => {});
}

// A first load can outlast the browser's own wait for an answer; the server is still working, so ask again.
async function askFormat() {
  for (let tries = 0; ; tries++) {
    try { return await api("/api/format", { format: S.format, pool: S.poolName }); }
    catch (e) {
      if (!e.gone || tries >= 3) throw e;
      await api("/api/info");
    }
  }
}

// Why there's nobody to play against, and the button that asks again. null takes it away.
function noOpponents(why) {
  $("#opps-empty").classList.toggle("hidden", !why); $("#opps").classList.toggle("hidden", !!why);
  if (why) fill($("#opps-empty"), h("p", {}, why), h("button", { type: "button", onclick: loadFormat }, "Try again"));
}

// Your list and its variants, kept for each format: a Standard list is never legal in Duel Commander. A format you haven't
// brought a list to starts with none.
function swapList(from, to) {
  S.lists = { ...S.lists, [from]: { deck: $("#deck-text").value, name: S.deck.name, variants: S.variants } };
  const { deck = "", name = null, variants = [] } = S.lists[to] || {};
  $("#deck-text").value = S.deck.text = deck; S.deck.name = name; S.deck.check = null; S.variants = variants;
  renderVariants();
  if (!deck.trim()) checkDeck();  // clears what it said about the last one. A list is checked once the format's cards are in
}

async function loadFormat() {
  const mine = loadFormat.n = (loadFormat.n || 0) + 1;  // a slow load the user has moved on from must not paint over the next one
  if (S.format !== $("#format").value) { if (S.format) swapList(S.format, $("#format").value); S.format = $("#format").value; Past.load(); }
  $("#fmt-status").className = "fmt-status spinning";
  $("#fmt-status").textContent = `Loading ${S.format}: card data, Forge scripts and opponents' lists. The first load downloads them and can take several minutes…`;
  noOpponents(null);
  $("#opps tbody").replaceChildren(...Array.from({ length: 8 }, (_, i) => h("tr", { class: "ghosts", "aria-hidden": "true" }, h("td", { class: "ck" }), h("td", {}, h("div", { class: "deckcell" }, h("i", { class: "chip" }), h("i", { class: "gl", style: { width: `${150 - 11 * (i % 4)}px` } }))),
    h("td", { class: "num" }, h("i", { class: "gl", style: { width: "60px" } })), h("td", { class: "num" }, h("i", { class: "gl", style: { width: "22px" } })), h("td", {}, h("i", { class: "gl", style: { width: "130px" } })))));
  try {
    const d = await askFormat();
    if (mine !== loadFormat.n) return;
    S.formatInfo = d;
    S.pools = d.pools;
    $("#fmt-status").title = d.shares_of ? `Shares are of ${d.shares_of}, as on the Format page.` : "";
    $("#fmt-status").textContent = `${d.pools.length} decks with ${d.min_lists}+ lists` +
      (d.lists ? ` · ${N(d.lists)} lists read` : "") + (d.since ? ` since ${onDay(d.since)}` : "") + (d.note ? `. ${inDays(d.note)}` : "");
  } catch (e) {
    if (mine !== loadFormat.n) return;
    S.pools = [];
    $("#fmt-status").textContent = "";
    noOpponents(e.message);
  }
  $("#fmt-status").classList.remove("spinning");
  for (const k of [...S.ticked]) if (!S.pools.some(p => p.name === k)) S.ticked.delete(k);
  if (S.mode === "pick" && !S.ticked.size) { S.mode = "meta"; $('input[name="mode"][value="meta"]').checked = true; }
  renderOpps();
  if ($("#deck-text").value.trim()) checkDeck();
  save();
}

// ------------------------------------------------------------------------------------------ deck
let checkTimer = null;
async function checkDeck() {
  const text = $("#deck-text").value;
  S.deck.text = text;
  const st = $("#deck-status");
  if (!text.trim()) {
    S.deck.check = null;
    st.className = "deck-status";
    st.textContent = "";
    paintCommander();
    return;
  }
  if (!S.deck.check) {
    $("#cmd-name").textContent = "Checking your list…";
    $("#cmd-meta").textContent = "Waits for the format to finish loading";
  }
  const fmt = S.format, stale = () => $("#deck-text").value !== text || S.format !== fmt;  // the check for what's here now is what counts
  try {
    const r = await api("/api/deck", { format: fmt, pool: S.poolName, text });
    if (stale()) return;
    S.deck.check = r;
    if (r.ok) {
      if (r.plain !== text && $("#deck-text").value === text) { $("#deck-text").value = S.deck.text = r.plain; save(); }
      const n = r.size - (r.commander ? 1 : 0);
      st.className = "deck-status ok";
      st.textContent = `Legal${r.commander ? `: ${short(r.commander)} + ${n} cards` : `: ${n} cards`}` +
        (r.side ? ` · ${r.side} sideboard cards ignored (game\u00a01)` : "") + (r.full < 60 ? ` · ${r.full}% of its cards play in full` : "");
      st.title = r.ignored?.length ? `Played as a plain body or a blank: ${r.ignored.join(", ")}` : "";
      if (r.commander && (!S.deck.name || S.deck.name === "pasted list")) S.deck.name = shortest(r.commander);
      fillDeckCards(r);
    } else {
      st.className = "deck-status bad";
      st.textContent = r.error + (r.problems || []).slice(0, 8).map(p => `\n• ${p.replace("pass --commander or put it", "put it")}`).join("");
    }
  } catch (e) {
    if (stale()) return;
    S.deck.check = null;
    st.className = "deck-status bad";
    st.textContent = e.message;
  }
  paintCommander();
  save();
}

function paintCommander() {
  const r = S.deck.check;
  const art = $("#cmd-art");
  art.removeAttribute("data-painted");
  art.style.backgroundImage = "";
  if (r && r.ok) {
    const name = r.commander;
    $("#cmd-name").textContent = name ? short(name) : (S.deck.name || "Pasted list");
    const types = {};
    for (const c of Object.values(r.cards)) {
      const t = c.types.includes("Land") ? "lands" : c.types.includes("Creature") ? "creatures" : c.types.includes("Planeswalker") ? "planeswalkers" : "spells";
      types[t] = (types[t] || 0) + c.count;
    }
    $("#cmd-meta").textContent = ["creatures", "planeswalkers", "spells", "lands"].filter(k => types[k]).map(k => `${types[k]} ${k === "spells" ? "other spells" : k}`).join(" · ");
    const key = name || Object.keys(r.cards).find(k => !r.cards[k].types.includes("Land"));
    if (key) { art.dataset.card = key; art.dataset.kind = "art"; Cards.want([key]); paintCards(art.parentElement); }
    curve(r);
  } else {
    $("#cmd-name").textContent = r ? "List needs a fix" : "No list yet";
    $("#cmd-meta").textContent = r ? "See below" : "Open or paste a Moxfield, MTGO or Arena export";
    $("#curve").innerHTML = "";
  }
}

function curve(r) {
  const bins = [0, 0, 0, 0, 0, 0, 0];
  for (const c of Object.values(r.cards)) if (!c.types.includes("Land")) bins[Math.min(6, Math.floor(c.mv))] += c.count;
  const max = Math.max(1, ...bins);
  const el = $("#curve");
  el.innerHTML = "";
  bins.forEach((n, i) => el.append(h("div", { class: "col", title: `${n} card${n === 1 ? "" : "s"} at ${i}${i === 6 ? "+" : ""}` },
    h("div", { class: "n" }, n || ""), h("div", { class: "b", style: { height: `${Math.round(30 * n / max) + 2}px` } }),
    h("div", { class: "l" }, i === 6 ? "6+" : i))));
}

function fillDeckCards(r) {
  const dl = $("#deck-cards");
  dl.innerHTML = "";
  for (const n of Object.keys(r.cards).sort()) dl.append(h("option", { value: short(n) }));
}

$("#deck-text").addEventListener("input", () => { clearTimeout(checkTimer); checkTimer = setTimeout(checkDeck, 600); });
$("#deck-toggle").addEventListener("click", () => {
  const t = $("#deck-text");
  t.classList.toggle("hidden");
  $("#deck-toggle").textContent = t.classList.contains("hidden") ? "Edit list" : "Hide list";
});
$("#deck-open").addEventListener("click", () => $("#deck-file").click());
$("#deck-file").addEventListener("change", async e => {
  const f = e.target.files[0];
  if (!f) return;
  $("#deck-text").value = await f.text();
  S.deck.name = f.name.replace(/\.[^.]+$/, "");
  e.target.value = "";
  checkDeck();
});
$("#deck-paste").addEventListener("click", async () => {
  try {
    const t = PHONE ? (await Native.ask("paste")).text : await navigator.clipboard.readText();
    if (!t.trim()) { toast("The clipboard is empty."); return; }
    $("#deck-text").value = t;
    S.deck.name = "pasted list";
    checkDeck();
  } catch (e) {
    $("#deck-text").classList.remove("hidden");
    $("#deck-toggle").textContent = "Hide list";
    $("#deck-text").focus();
    toast(PHONE ? e.message : "The browser didn't let the page read the clipboard: paste into the box with Ctrl+V.");
  }
});

// ------------------------------------------------------------------------------------------ opponents' pool file
$("#pool-pick").addEventListener("click", () => $("#pool-file").click());
$("#pool-file").addEventListener("change", async e => {
  const f = e.target.files[0];
  e.target.value = "";
  if (!f) return;
  try {
    const r = await api("/api/pool", { name: f.name, text: await f.text() });
    S.poolName = r.pool;
    showPool();
    await loadFormat();
  } catch (err) { toast(`That pool file didn't load: ${err.message}`); }
});
$("#pool-clear").addEventListener("click", async () => { S.poolName = null; showPool(); await loadFormat(); });
function showPool() {
  $("#pool-label").textContent = S.poolName ? `Opponents from ${S.poolName}.` : "Opponents from your data.";
  $("#pool-clear").classList.toggle("hidden", !S.poolName);
}
// ------------------------------------------------------------------------------------------ variants
function renderVariants() {
  const box = $("#variants");
  box.innerHTML = "";
  S.variants.forEach((v, i) => {
    const swaps = v.map((sw, j) => h("div", { class: "swap" },
      h("input", { type: "text", list: "deck-cards", placeholder: "Card out", value: sw.out, title: sw.out || "Two copies? Type 2 Spell Pierce", oninput: e => { sw.out = e.target.value; e.target.title = e.target.value; save(); } }),
      h("span", { class: "arrow" }, "→"),
      h("input", { type: "text", placeholder: "Card in", value: sw.in, title: sw.in, oninput: e => { sw.in = e.target.value; e.target.title = e.target.value; save(); } }),
      h("button", { type: "button", class: "x", title: "Remove this swap", onclick: () => {
        v.splice(j, 1);
        if (!v.length) S.variants.splice(i, 1);
        renderVariants(); save();
      } }, "×")));
    box.append(h("div", { class: "variant" },
      h("div", { class: "vh" }, h("span", {}, h("b", {}, `Variant ${i + 1}`), v.length > 1 ? ` · ${v.length} swaps together` : ""),
        h("button", { type: "button", class: "link more", onclick: () => { v.push({ out: "", in: "" }); renderVariants(); } }, "+ swap")),
      swaps));
  });
}
$("#variant-add").addEventListener("click", () => { S.variants.push([{ out: "", in: "" }]); renderVariants(); $$("#variants input")[$$("#variants input").length - 2]?.focus(); });
function swapLines() {
  return S.variants.map(v => v.filter(s => s.out.trim() && s.in.trim()).map(s => `${s.out.trim()} -> ${s.in.trim()}`).join("; ")).filter(Boolean);
}

// ------------------------------------------------------------------------------------------ run settings
function paintGames() {
  $$("#games-seg button").forEach(b => b.classList.toggle("on", Number(b.dataset.v) === S.games));
}
$$("#games-seg button").forEach(b => b.addEventListener("click", () => { S.games = Number(b.dataset.v); paintGames(); save(); }));
for (const id of ["#position", "#pacing"]) $(id).addEventListener("change", () => {
  S.policy = `${$("#position").value}-${$("#pacing").value}`;
  paintStyle(); renderOpps(); save();
});
$("#opp-style").addEventListener("change", e => { S.realistic = e.target.value === "real"; renderOpps(); save(); });
function paintStyle() {
  const [pos, pace] = S.policy.split("-");
  $("#position").value = pos;
  $("#pacing").value = pace;
  $("#style-hint").textContent = `${S.info.positions[pos]} ${S.info.pacings[pace]}`;
}
$("#turns").addEventListener("change", e => { S.turns = Math.max(4, Math.min(20, Number(e.target.value) || 15)); e.target.value = S.turns; save(); });
$("#workers").addEventListener("change", e => { S.workers = Math.max(1, Math.min(S.info.cores, Number(e.target.value) || 1)); e.target.value = S.workers; save(); });

// ------------------------------------------------------------------------------------------ matchups
// how this deck's win rate in the simulator compares with real results; shown only when it's well off
function fitText(f) {
  return `Wins ${Math.round(100 * f.sim)}% of matches here, ${Math.round(100 * f.real)}% of ${f.matches} real ones`;
}
function fitEl(f) {
  if (!f || !f.off) return null;
  return h("div", { class: `decksub fit ${f.off}`, title: "From sim-check: the simulator against real tournament results over the same pairings" },
    `${f.off === "strong" ? "Too strong here" : "Too weak here"}. ${fitText(f)}`);
}
// how much of this deck the engine really plays; said only when it's little
function fullEl(full) {
  if (full === undefined || full === null || full >= 60) return null;
  return h("div", { class: "decksub fit", title: "The rest are played as plain bodies, or do only part of what they say" }, `${full}% of its cards play in full`);
}
function chosenOpps() {
  if (S.mode === "pick") return S.pools.filter(p => S.ticked.has(p.name)).map(p => p.name);
  return S.pools.slice(0, S.top).map(p => p.name);
}
function renderOpps() {
  const tb = $("#opps tbody");
  tb.innerHTML = "";
  const max = Math.max(1, ...S.pools.map(p => p.share));
  const chosen = new Set(chosenOpps());
  for (const p of S.pools) {
    const style = S.styles[p.name];
    const sel = h("select", { class: style ? "" : "default", onchange: e => {
      if (e.target.value === "") delete S.styles[p.name]; else S.styles[p.name] = e.target.value;
      renderOpps(); save();
    } }, h("option", { value: "" }, `${styleName(S.policy)} (default)`),
      ...Object.keys(S.info.positions).map(pos => h("optgroup", { label: cap(pos) },
        Object.keys(S.info.pacings).map(pace => `${pos}-${pace}`).filter(x => x !== S.policy).map(x => h("option", { value: x }, styleName(x))))));
    sel.value = style && style !== S.policy ? style : "";
    const ck = h("input", { type: "checkbox", "aria-label": `Play ${p.name}`, onchange: e => {
      if (e.target.checked) S.ticked.add(p.name); else S.ticked.delete(p.name);
      if (S.ticked.size) { S.mode = "pick"; $$("input[name=mode]").forEach(r => (r.checked = r.value === "pick")); }
      renderOpps(); save();
    } });
    ck.checked = S.ticked.has(p.name);
    tb.append(h("tr", { class: chosen.has(p.name) ? "" : "off" },
      h("td", { class: "ck" }, ck),
      h("td", {}, h("div", { class: "deckcell" }, artChip(p.face || p.name),
        h("div", { style: { minWidth: 0 } }, h("div", { class: "deckname" }, short(p.name)),
          p.commander && short(p.commander) !== short(p.name) ? h("div", { class: "decksub" }, short(p.commander)) : null,
          p.pilot ? h("div", { class: "decksub" }, S.realistic ? p.pilot : "Taps out every turn") : null,
          fullEl(p.full), fitEl(p.fit)))),
      h("td", { class: "num" }, h("span", { class: "sharebar" }, h("i", { style: { width: `${Math.round(70 * p.share / max)}px` } }), pct(p.share))),
      h("td", { class: "num" }, p.lists),
      h("td", {}, sel)));
  }
  paintCards(tb);
  $("#opp-count").textContent = chosen.size ? `${chosen.size} of ${S.pools.length}` : "none chosen";
}
$$("input[name=mode]").forEach(r => r.addEventListener("change", e => { S.mode = e.target.value; renderOpps(); }));
$("#top").addEventListener("change", e => { S.top = Math.max(1, Math.min(30, Number(e.target.value) || 10)); e.target.value = S.top; S.mode = "meta"; $$("input[name=mode]").forEach(r => (r.checked = r.value === "meta")); renderOpps(); save(); });
$("#tick-none").addEventListener("click", () => { S.ticked.clear(); S.mode = "meta"; $$("input[name=mode]").forEach(r => (r.checked = r.value === "meta")); renderOpps(); save(); });

// ------------------------------------------------------------------------------------------ tabs
function tab(name) {
  if (name === "past") Past.load();
  if (name === "games") Games.load();
  document.body.classList.toggle("focus", name === "replay");
  showTab(name);
  if (name === "replay") sizeTable();
}
tabRow($(".tabs"), tab);

// ------------------------------------------------------------------------------------------ running
$("#run").addEventListener("click", startRun);
$("#stop").addEventListener("click", async () => {
  $("#stop").disabled = true;
  setStatus("Stopping: the games already being played finish first…");
  try { await api("/api/stop", {}); } catch (e) { toast(e.message); }
});

async function startRun() {
  if (!S.deck.check && $("#deck-text").value.trim()) await checkDeck();  // Run clicked before the check came back
  const opps = chosenOpps();
  if (!S.deck.check || !S.deck.check.ok) { toast("Your list needs to be legal before a run: open or paste one, and fix what it says."); return; }
  if (!opps.length) { toast("Tick at least one matchup, or choose the full meta."); return; }
  const half = S.variants.some(v => v.some(s => (s.out.trim() === "") !== (s.in.trim() === "")));
  if (half) { toast("A swap is missing its card in or its card out. Fill it in or remove it."); return; }
  save();
  try {
    S.run = await api("/api/run", {
      format: S.format, pool: S.poolName, deck: $("#deck-text").value, deck_name: S.deck.name, swaps: swapLines(),
      opponents: opps, styles: S.styles, policy: S.policy, realistic: S.realistic, games: S.games, turns: S.turns, workers: S.workers,
    });
  } catch (e) {
    toast(e.message + ((e.data && e.data.problems) || []).slice(0, 6).map(p => `\n• ${p}`).join(""));
    return;
  }
  paintRun();
  pollRun();
}

let pollTimer = null;
const TITLE = document.title;
async function pollRun(quiet = false) {
  clearTimeout(pollTimer);
  try { S.run = await api("/api/run"); } catch (e) { if (!quiet) setStatus("Lost the lab server: is its window still open?", true); return; }
  paintRun();
  if (quiet && S.run.status === "done") sizeUp();  // it was over before this page opened
  if (S.run.status === "running") pollTimer = setTimeout(pollRun, 700);
  else if (S.run.results && S.shown !== S.run.id) {  // a run that's over is put on screen once: after that a past one can take its place
    S.shown = S.run.id;
    S.results = S.run.results;
    renderResults();
    if (S.results.unkept) toast(S.results.unkept);
    Past.load();
    if (!quiet) tab("results");
  }
}

function setStatus(text, err = false) {
  const el = $("#run-status");
  el.textContent = text;
  el.className = "run-status" + (err ? " err" : "");
}

function paintRun() {
  const r = S.run || { status: "idle" };
  const running = r.status === "running";
  $("#run").disabled = running;
  $("#stop").disabled = !running;
  $("#run").textContent = running ? "Running…" : "Run";
  const frac = r.total ? r.done / r.total : 0;
  $("#bar").style.width = `${(running || r.status === "done" || r.status === "stopped" ? frac : 0) * 100}%`;
  document.title = running ? `${Math.floor(100 * frac)}% · ${TITLE}` : TITLE;  // a tab in the background says how far it's got
  if (r.status === "idle") { setStatus(""); sizeUp(); return; }
  if (r.status === "error") { setStatus(r.error, true); return; }
  const played = r.done - (r.resumed || 0);
  const left = running && played > 0 ? (r.total - r.done) * r.elapsed / played : null;
  let t = `${N(r.done)} / ${N(r.total)} games · ${secs(r.elapsed)}`;
  if (left !== null && r.done < r.total) t += ` · about ${secs(left)} left`;
  if (r.resumed) t += ` · ${N(r.resumed)} reused from a saved run`;
  if (running) t += PHONE ? " · You can leave the app" : " · You can close this tab";  // the games go on without it
  if (r.status === "done") { t = `Done: ${t}`; if (played > 0 && r.elapsed > 5) keep.set(`lab-pace-core-${r.results ? r.results.format : S.format}`, played / r.elapsed / (r.workers || 1)); }
  if (r.status === "stopped") t = `Stopped: ${t}. Run again with the same settings to carry on.`;
  setStatus(t);
}

// ------------------------------------------------------------------------------------------ results
function deltaEl(d, m, big = false) {
  if (!d && d !== 0) return h("span", { class: "delta flat" }, "–");
  const cls = Math.abs(d) <= m ? "flat" : d > 0 ? "up" : "down";
  return h("span", { class: `delta ${cls}`, title: `${d > 0 ? "+" : ""}${d.toFixed(2)} points, 95% margin ±${m.toFixed(2)}` },
    `${d > 0 ? "+" : d < 0 ? "−" : "±"}${Math.abs(d).toFixed(1)}`, h("small", {}, `±${m.toFixed(1)}`));
}
function verdict(d, m) {
  if (d === 0 && m === 0) return h("span", { class: "verdict flat", title: "Every game came out the same: the engine plays these cards alike, or never needed them" }, "No game changed");
  if (Math.abs(d) <= m) return h("span", { class: "verdict flat" }, "Within the noise");
  return d > 0 ? h("span", { class: "verdict up" }, "Better, beyond the noise") : h("span", { class: "verdict down" }, "Worse, beyond the noise");
}
function wlo(w, l) {
  const o = Math.max(0, 100 - w - l);
  return h("div", { class: "wlo" }, h("div", { class: "w", style: { width: `${w}%` } }), h("div", { class: "l", style: { width: `${l}%` } }), h("div", { class: "o", style: { width: `${o}%` } }));
}
function bar3(w, l) {
  const o = Math.max(0, Math.round((100 - w - l) * 10) / 10);
  const seg = (cls, v) => h("span", { class: cls, style: { width: `${v}%` }, title: `${v}%` }, v >= 9 ? `${Math.round(v)}` : "");
  return h("div", { class: "bar3" }, seg("w", w), seg("l", l), seg("o", o));
}

function renderResults() {
  const R = S.results;
  const box = $("#results");
  box.innerHTML = "";
  $("#results-empty").classList.toggle("hidden", !!R);
  if (!R) return;
  const vs = R.variants.slice(1);
  const base = R.field["as is"] || {};
  const cards = [h("div", { class: "card" },
    h("div", { class: "k", title: "Every matchup played, each weighted by its share of the format" }, `Field · as is · ${R.rows.length} ${R.rows.length === 1 ? "deck" : "decks"}, by share`),
    h("div", { class: "v" }, pct(base.win), h("small", {}, "we win")),
    h("div", { class: "d" }, `${pct(base.loss)} they win · ${pct(100 - base.win - base.loss)} still going at turn ${R.turns}`),
    wlo(base.win, base.loss),
    R.trusted ? h("div", { class: "d", title: "Decks whose match win rate here is 12 or more points from real results" },
      `${pct(R.trusted.win)} without the ${R.trusted.left_out} ${R.trusted.left_out === 1 ? "deck" : "decks"} the simulator plays too strong or too weak`) : null)];
  vs.forEach((v, i) => {
    const fd = R.field_delta[v];
    const f = R.field[v] || {};
    cards.push(h("div", { class: "card variant-card" },
      h("div", { class: "k" }, `Variant ${i + 1}`),
      h("div", { class: "name" }, v),
      h("div", { class: "v" }, fd ? `${fd.delta > 0 ? "+" : fd.delta < 0 ? "−" : ""}${Math.abs(fd.delta).toFixed(1)}` : "–", h("small", {}, fd ? `±${fd.margin.toFixed(1)} pts` : "")),
      h("div", { class: "d" }, `${pct(f.win)} win · ${pct(f.loss)} loss`),
      fd ? verdict(fd.delta, fd.margin) : null));
  });
  box.append(Past.heading(R));
  if (R.cover) box.append(h("p", { class: "rough" }, R.cover));
  box.append(h("div", { class: "summary" }, cards));

  box.append(h("div", { class: "legend" },
    h("span", {}, h("i", { style: { background: "#2f8f63" } }), "we win"),
    h("span", {}, h("i", { style: { background: "#b04b4b" } }), "they win"),
    h("span", {}, h("i", { style: { background: "#4a5670" } }), `still going at turn ${R.turns}`),
    vs.length ? h("span", {}, "Variant columns: change in our win %, in points, from the same games. ± is the 95% margin; grey is within it.") : null));

  const head = h("tr", {}, h("th", {}, "Opponent"), h("th", { class: "num" }, "Share"), h("th", { class: "num" }, "Games"),
    h("th", {}, "Result as is"), h("th", { class: "num" }, "Win"), h("th", { class: "num" }, "±"),
    ...vs.map((v, i) => h("th", { class: "num", title: v }, `Variant ${i + 1}`)));
  const tb = h("tbody");
  const rows = [...R.rows].sort((a, b) => b.share - a.share);
  for (const r of rows) {
    const tr = h("tr", { class: "clickable" + (S.openRow === r.opponent ? " sel" : ""), onclick: () => { S.openRow = S.openRow === r.opponent ? null : r.opponent; renderResults(); } },
      h("td", {}, h("div", { class: "deckcell" }, artChip(r.face || r.opponent),
        h("div", { style: { minWidth: 0 } }, h("div", { class: "deckname" }, short(r.opponent)), h("div", { class: "decksub" }, styleName(r.policy)), fullEl(r.full), fitEl(r.fit)))),
      h("td", { class: "num" }, pct(r.share)), h("td", { class: "num" }, N(r.games)),
      h("td", {}, bar3(r.win, r.loss)),
      h("td", { class: "num" }, pct(r.win)), h("td", { class: "num", style: { color: "var(--faint)" } }, `${r.margin.toFixed(1)}`),
      ...vs.map(v => h("td", { class: "num" }, r.variants[v] ? deltaEl(r.variants[v].delta, r.variants[v].margin) : "–")));
    tb.append(tr);
    if (S.openRow === r.opponent) tb.append(detailRow(r, vs));
  }
  box.append(h("table", { class: "grid res" }, h("thead", {}, head), tb));
  box.append(h("div", { class: "res-foot" },
    h("span", {}, `${N(R.games)} games a matchup, ${R.turns} turns, ${R.format}${R.since ? `, opponents' lists since ${onDay(R.since)}` : ""}. ` +
      `${R.complete ? "" : "Stopped early: the numbers cover the games played. "}Game 1 only. Compare variants and playstyles rather than reading a win rate as a prediction.${R.caution || ""}`),
    R.run ? h("button", { type: "button", onclick: () => Past.note(R) }, "Keep the report as a note") : null));
  paintCards(box);
}

const WORD = { W: "win", L: "loss", O: "still going" };

function detailRow(r, vs) {
  const stats = Object.entries(r.stats).flatMap(([k, v]) => [h("span", {}, k.replace(/ %$/, "").replace(/^./, c => c.toUpperCase())), h("span", {}, k.endsWith("%") ? pct(v) : v)]);
  const seq = r.seq || "";
  const grid = h("div", { class: "games" }, ...[...seq].slice(0, 400).map((c, i) =>
    h("button", { type: "button", class: `g ${c}`, title: `Game ${i + 1}: ${c === "W" ? "we win" : c === "L" ? "they win" : "still going"}`, onclick: e => { e.stopPropagation(); openReplay("as is", r.opponent, i); } })));
  if (!seq) return h("tr", { class: "detail" }, h("td", { colspan: 6 + vs.length }, h("h3", {}, "How the games went, as is"), h("div", { class: "kv" }, stats), h("div", { class: "note" }, "This comes from an old report, which kept the totals and not each game, so there's nothing to replay.")));
  const right = [h("h3", {}, `Games 1–${Math.min(400, seq.length)} of ${N(seq.length)}, as is: green we win, red they win, grey still going. Click one to replay it`), grid];
  vs.forEach((v, i) => {
    const x = r.variants[v];
    if (!x) return;
    const btn = (seed, up) => h("button", { type: "button", class: up ? "up" : "down", title: "Replay this game with the variant", onclick: e => { e.stopPropagation(); openReplay(v, r.opponent, seed); } },
      `#${seed + 1} ${WORD[seq[seed]]} → ${WORD[(x.after || "")[seed]] || (up ? "better" : "worse")}`);
    right.push(h("h3", { style: { marginTop: "14px" } }, `Variant ${i + 1}: ${x.changed} of ${N(x.games)} games came out differently (as is → with the variant)`));
    right.push(h("div", { class: "changed" }, ...x.better.slice(0, 12).map(sd => btn(sd, true)), ...x.worse.slice(0, 12).map(sd => btn(sd, false))));
    right.push(h("div", { class: "note" }, `Green: better with the variant (${x.better.length}); red: worse (${x.worse.length}). Each opens the variant's game; the same game number as is is one click away in the replay.`));
  });
  return h("tr", { class: "detail" }, h("td", { colspan: 6 + vs.length },
    h("div", { class: "cols" }, h("div", {}, h("h3", {}, "How the games went, as is"), h("div", { class: "kv" }, stats)), h("div", {}, right))));
}

// ------------------------------------------------------------------------------------------ replay
async function openReplay(variant, opponent, seed) {
  tab("replay");
  $("#replay-empty").textContent = "Playing the game again…";
  $("#replay-empty").classList.remove("hidden");
  $("#replay").classList.add("hidden");
  stopPlay();
  try {
    const R = await api("/api/replay", { variant, opponent, seed, run: S.results?.run, format: S.results?.format });
    S.replay = prepReplay(R);
    S.step = 0;
    const names = new Set();
    for (const ev of R.events) for (const side of [ev.state.us, ev.state.them]) {
      for (const c of [...side.board, ...side.hand, ...side.lands, ...side.rocks, ...side.graveyard, ...side.exile]) if (c.name) names.add(c.name);
      if (side.commander) names.add(side.commander.name);
    }
    Cards.want([...names]);
    renderReplay();
  } catch (e) {
    $("#replay-empty").textContent = e.message;
  }
}

function prepReplay(R) {
  const oppName = shortest(R.opp_commander || R.opponent);
  const evs = [];
  for (const ev of R.events) {
    const m = /^--- (us|them) T(\d+) life (-?\d+) hand:/.exec(ev.text);
    if (m) evs.push({ kind: "turn", who: m[1], turn: Number(m[2]), text: `${m[1] === "us" ? "Your" : "Opponent's"} turn ${m[2]}`, state: ev.state });
    else evs.push({ kind: ev.kind || "act", who: ev.who, text: ev.text, state: ev.state });
  }
  const last = evs[evs.length - 1];
  const res = R.result === "win" ? "W" : R.result === "loss" ? "L" : "O";
  const endText = res === "W" ? `You win: the opponent is at ${R.op_life}` : res === "L" ? `The opponent wins: you're at ${R.us_life}` : `Still going after turn ${R.turns}: you at ${R.us_life}, the opponent at ${R.op_life}`;
  if (last && last.kind === "end") last.text = endText;
  else evs.push({ kind: "end", text: endText, state: last ? last.state : null });
  return Object.assign(R, { evs, oppName, res });
}

function sizeTable() {
  const t = $(".table-top");
  if (!t) return;
  const hgt = t.clientHeight, wid = t.clientWidth;
  // the height budget: mid bar and paddings ~150px, then both hands and both battlefields scale with u
  const u = PHONE ? 0.62 : Math.max(0.5, Math.min(1.35, Math.min((hgt - 150) / 700, (wid - 300) / 900)));
  t.style.setProperty("--u", u);
  t.style.fontSize = "";
}
addEventListener("resize", sizeTable);

function renderReplay() {
  const R = S.replay;
  const box = $("#replay");
  $("#replay-empty").classList.add("hidden");
  box.classList.remove("hidden");
  box.innerHTML = "";
  if (R.real) box.append(Games.top(R)); else box.append(...runHead(R));

  const body = h("div", { class: "rp-body" });
  const tableTop = h("div", { class: "table-top" });
  body.append(tableTop);
  const log = h("ol");
  R.evs.forEach((ev, i) => {
    if (ev.kind === "turn") log.append(h("li", { class: `turnh ${ev.who}`, "data-i": i, onclick: () => goto(i) }, ev.text));
    else log.append(h("li", { class: `${ev.kind === "end" ? "end" : ""} k-${ev.kind}`, "data-i": i, onclick: () => goto(i) }, logLine(ev.text, "Opponent", ev.kind)));
    const it = R.real && Games.beside(R, i);
    if (it) log.append(it);
  });
  body.append(h("div", { class: "log" }, h("div", { class: "lh" }, h("span", {}, "Game log"), h("span", {}, PHONE ? "Tap a line to go to it" : "← → step · Shift jumps a turn · Space plays")), log));
  box.append(body);
  sizeTable();
  paintStep();
}

// The line above a simulated game: how it came out, and which one to watch next.
function runHead(R) {
  const variants = S.results ? S.results.variants : [R.variant];
  const opps = S.results ? S.results.rows.map(r => r.opponent) : [R.opponent];
  const vSel = h("select", {}, ...variants.map((v, i) => h("option", { value: v }, i ? `Variant ${i}: ${v}` : "As is")));
  vSel.value = R.variant;
  const oSel = h("select", {}, ...opps.map(o => h("option", { value: o }, short(o))));
  oSel.value = R.opponent;
  const seedIn = h("input", { type: "number", min: 1, value: R.seed + 1 });
  const go = () => openReplay(vSel.value, oSel.value, Math.max(0, (Number(seedIn.value) || 1) - 1));
  vSel.addEventListener("change", go); oSel.addEventListener("change", go); seedIn.addEventListener("change", go);
  const games = S.results ? (S.results.rows.find(r => r.opponent === R.opponent) || {}).games || 1 : 1;
  const head = h("div", { class: "rp-head" },
    h("span", { class: "result-pill " + R.res }, R.res === "W" ? "WIN" : R.res === "L" ? "LOSS" : "NOT FINISHED"),
    h("span", { class: "title" }, `vs ${short(R.opponent)}`),
    h("span", { class: "meta" }, `Game ${R.seed + 1} · ${R.on_play ? "you're on the play" : "you're on the draw"} · ${styleName(R.policy)} · ${R.variant === "as is" ? "your list as is" : R.variant}`),
    h("div", { class: "pick" }, vSel, oSel, h("span", { class: "meta" }, "Game"), seedIn,
      h("button", { type: "button", title: "Previous game", onclick: () => { seedIn.value = Math.max(1, R.seed); go(); } }, "‹"),
      h("button", { type: "button", title: "Next game", onclick: () => { seedIn.value = Math.min(games, R.seed + 2); go(); } }, "›")));
  return [head, R.then && R.then !== R.res ? h("p", { class: "rough" }, `When this ran, the game came out ${{ W: "a win", L: "a loss", O: "unfinished" }[R.then]}. The simulator plays some of these cards differently now.`) : ""];
}

function logLine(text, oppName, kind) {
  if (kind === "end") return text;
  const t = text;
  const m = /^(Your|You)\b/.exec(t) || new RegExp(`^(${oppName.replace(/[.*+?^${}()|[\]\\]/g, "\\$&")})('s)?\\b`).exec(t);
  if (m) return h("span", {}, h("span", { class: m[1].startsWith("You") ? "who-us" : "who-them" }, m[0]), t.slice(m[0].length));
  return t;
}

function goto(i) {
  S.step = Math.max(0, Math.min(S.replay.evs.length - 1, i));
  paintStep();
}
function turnJump(dir) {
  const evs = S.replay.evs;
  let i = S.step + dir;
  while (i > 0 && i < evs.length - 1 && evs[i].kind !== "turn") i += dir;
  goto(i);
}
function stopPlay() { clearInterval(S.playing); S.playing = null; const b = $("#play-btn"); if (b) b.textContent = "Play"; }
function togglePlay() {
  if (S.playing) { stopPlay(); return; }
  if (S.step >= S.replay.evs.length - 1) S.step = 0;
  S.playing = setInterval(() => { if (S.step >= S.replay.evs.length - 1) { stopPlay(); return; } goto(S.step + 1); }, 900);
  $("#play-btn").textContent = "Pause";
}
document.addEventListener("keydown", e => {
  if (!S.replay || !$("#tab-replay").classList.contains("on") || ["INPUT", "SELECT", "TEXTAREA"].includes(document.activeElement.tagName)) return;
  if (e.key === "ArrowRight") { e.preventDefault(); e.shiftKey ? turnJump(1) : goto(S.step + 1); }
  else if (e.key === "ArrowLeft") { e.preventDefault(); e.shiftKey ? turnJump(-1) : goto(S.step - 1); }
  else if (e.key === " ") { e.preventDefault(); togglePlay(); }
  else if (e.key === "Home") goto(0);
  else if (e.key === "End") goto(S.replay.evs.length - 1);
});

function paintStep() {
  const R = S.replay;
  const ev = R.evs[S.step];
  const prev = S.step > 0 ? R.evs[S.step - 1].state : null;
  const st = ev.state;
  const tt = $(".table-top");
  tt.innerHTML = "";
  if (!st) return;
  const act = st.active;
  const turnOf = who => st[who].turn;
  tt.append(handEl(st.them, "them"));
  tt.append(sideEl(st.them, prev && prev.them, "them", R, act === "them"));
  const cur = ev.kind === "turn" ? "Untap, upkeep and draw" : ev.text;
  tt.append(h("div", { class: "mid" },
    h("span", { class: "turn" }, act ? `${act === "us" ? "Your" : "Opponent's"} turn ${turnOf(act)}` : "Before the game"),
    h("span", { class: "what" }, cur),
    h("div", { class: "ctl" },
      h("button", { type: "button", title: "Previous turn (Shift+←)", onclick: () => turnJump(-1) }, "⏮"),
      h("button", { type: "button", title: "Back a step (←)", onclick: () => goto(S.step - 1) }, "◀"),
      h("button", { type: "button", id: "play-btn", onclick: togglePlay }, S.playing ? "Pause" : "Play"),
      h("button", { type: "button", title: "Forward a step (→)", onclick: () => goto(S.step + 1) }, "▶"),
      h("button", { type: "button", title: "Next turn (Shift+→)", onclick: () => turnJump(1) }, "⏭"),
      h("span", { class: "meta", style: { marginLeft: "8px", color: "var(--faint)", fontSize: "12px" } }, `${S.step + 1}/${R.evs.length}`))));
  tt.append(sideEl(st.us, prev && prev.us, "us", R, act === "us"));
  tt.append(handEl(st.us, "us"));
  paintCards(tt);
  for (const li of $$(".log li")) li.classList.toggle("on", Number(li.dataset.i) === S.step);
  const on = $(".log li.on");
  if (on && PHONE) on.parentElement.scrollTop = on.offsetTop - on.parentElement.offsetTop - 60;  // the log alone: the page stays on the table
  else if (on) on.scrollIntoView({ block: "nearest" });
}

function handEl(P, who) {
  const el = h("div", { class: `hand ${who}` });
  for (const c of P.hand) {
    const el2 = cardEl({ name: c.name, face: c.face, hidden: c.hidden }, { size: who === "us" ? "inhand" : "small" });
    if (c.exiled) { el2.classList.add("exiled"); el2.append(h("div", { class: "flag", title: "Exiled, and playable this turn only" }, "EXILED")); }
    el.append(el2);
  }
  if (!P.hand.length) el.append(h("div", { class: "meta", style: { color: "var(--faint)", fontSize: "12px", padding: "8px" } }, who === "us" ? "Your hand is empty" : "Their hand is empty"));
  return el;
}

function counts(list) { const m = new Map(); for (const c of list || []) m.set(c.name || c.face, (m.get(c.name || c.face) || 0) + 1); return m; }

function sideEl(P, prevP, who, R, active) {
  const isUs = who === "us";
  const lifeCls = prevP && P.life < prevP.life ? "hit" : prevP && P.life > prevP.life ? "up" : "";
  const name = isUs ? (R.our_commander ? `You · ${shortest(R.our_commander)}` : "You") : `Opponent · ${R.oppName}`;
  const tags = [active ? h("span", { class: "tag active" }, "ACTIVE") : null, P.monarch ? h("span", { class: "tag crown" }, "MONARCH") : null,
    isUs && P.posture && !R.real && !S.replay.policy.startsWith("aggro") ? h("span", { class: "tag", title: "the posture the playstyle chose this turn" }, P.posture.toUpperCase()) : null];
  const cmdName = P.commander ? P.commander.name : null;
  const whoEl = h("div", { class: "who" },
    cmdName ? artChip(cmdName, "avatar") : null,
    h("div", { class: `life ${lifeCls}` }, P.life), h("div", { class: "name" }, name), h("div", { class: "tags" }, tags),
    h("div", { class: "meta", style: { color: "var(--muted)", fontSize: "12px" } }, `Mana open: ${P.mana} of ${P.sources}`));

  // battlefield: creatures and planeswalkers nearest the middle, other permanents, then lands
  const prevCounts = counts(prevP ? prevP.board : []);
  const seen = new Map();
  const isNew = c => { const k = c.name || c.face; const n = (seen.get(k) || 0) + 1; seen.set(k, n); return prevP && n > (prevCounts.get(k) || 0); };
  const fighters = P.board.filter(c => c.creature || c.pw);
  const hosts = new Set(fighters.map(c => c.uid));
  const equips = P.board.filter(c => !(c.creature || c.pw) && c.attached && hosts.has(c.attached));
  const others = P.board.filter(c => !(c.creature || c.pw) && !equips.includes(c));
  // a creature with what's attached to it tucked behind, as on a real table: auras, then equipment
  const unit = c => {
    const extras = [...(c.auras || []).map(a => ({ name: a.name, face: a.face, label: "Aura" })),
      ...equips.filter(e => e.attached === c.uid).map(e => ({ ...e, label: "Equipped" }))];
    const main = cardEl(c, { isNew: isNew(c) });
    if (!extras.length) return main;
    main.classList.add("host");
    const u = h("div", { class: "unit" + (c.tapped ? " tapped" : "") + (c.attacking ? " atk" : ""), style: { "--n": extras.length } });
    main.classList.remove("tapped", "atk");  // the whole stack turns and steps forward together
    if (c.attacking) main.classList.add("atk-edge");
    extras.forEach((x, i) => {
      const el = cardEl({ name: x.name, face: x.face, token: x.token }, {});
      el.classList.add("attach");
      el.style.setProperty("--i", extras.length - i);
      el.title = `${x.face} (${x.label === "Aura" ? "attached to" : "equipped to"} ${c.face})`;
      u.append(el);
    });
    u.append(main);
    return u;
  };
  const rowF = h("div", { class: "row fighters" }, ...fighters.map(unit));
  const rowO = h("div", { class: "row others" }, ...others.map(c => cardEl(c, { isNew: isNew(c), size: "land" })), ...P.rocks.map(c => cardEl(c, { size: "land" })));
  // lands: one card per name with a count; how many are tapped is what the engine knows (mana open)
  const lands = new Map();
  for (const l of P.lands) { const g = lands.get(l.face) || { c: l, n: 0, late: 0 }; g.n++; if (!l.ready) g.late++; lands.set(l.face, g); }
  // mana open is spent from lands first: what's left sits in mana creatures and rocks, then lands
  const dorks = P.board.filter(c => c.ramp && !c.tapped && !c.sick).length;
  const landSources = Math.max(0, P.sources - P.rocks.length - dorks);
  let tapped = R.real && !R.sim ? 0 : Math.max(0, landSources - Math.max(0, P.mana - dorks - P.rocks.length));
  const rowL = h("div", { class: "row lands" });
  for (const [, g] of lands) {
    const t = Math.min(g.n, Math.max(g.late, 0));
    for (let i = 0; i < g.n; i++) {
      const isT = i < t || (tapped > 0 && i >= t && (tapped-- > 0));
      if (g.n > 3 && i > 0 && !isT) continue;
      rowL.append(cardEl({ name: g.c.name, face: g.c.face, tapped: isT }, { size: "land", count: g.n > 3 && !isT ? g.n - Math.min(g.n, t) : 0 }));
    }
  }
  const back = h("div", { class: "back" }, rowL, rowO.childNodes.length ? rowO : null);
  const bf = h("div", { class: "bf" }, ...(isUs ? [rowF, back] : [back, rowF]));

  const zone = (label, n, list) => h("div", { class: "zone" + (list && list.length ? " click" : ""), onclick: list && list.length ? e => zonePop(e, label, list) : null }, h("span", {}, label), h("b", {}, n));
  const zones = h("div", { class: "zones" },
    P.commander ? h("div", { class: "cmdzone" }, P.commander.in_zone ? cardEl({ name: P.commander.name, face: P.commander.face }, { size: "small" }) : null,
      h("span", {}, P.commander.in_zone ? `Command zone${P.commander.casts ? ` · tax ${P.commander.casts * 2}` : ""}` : `Commander out${P.commander.casts > 1 ? ` · cast ${P.commander.casts}×` : ""}`)) : null,
    h("div", { class: "zgrid" }, zone("Library", P.library), zone("Hand", P.hand.filter(c => !c.exiled).length), zone("Graveyard", P.graveyard.length, P.graveyard),
      zone("Exile", P.exile.length, P.exile)));
  return h("div", { class: `side ${who}` }, whoEl, bf, zones);
}

function zonePop(e, label, list) {
  e.stopPropagation();
  $$(".zone-pop").forEach(x => x.remove());
  const pop = h("div", { class: "zone-pop" }, h("div", { class: "zt" }, h("b", {}, `${label} (${list.length})`), h("button", { type: "button", class: "link", onclick: () => pop.remove() }, "Close")),
    ...[...list].reverse().map(c => cardEl(c, { size: "small" })));
  const tt = $(".table-top");
  tt.append(pop);
  const r = e.currentTarget.getBoundingClientRect(), tr = tt.getBoundingClientRect();
  pop.style.right = "14px";
  pop.style.top = `${Math.max(8, Math.min(r.top - tr.top, tr.height - 380))}px`;
  paintCards(pop);
}
document.addEventListener("click", e => { if (!e.target.closest(".zone-pop")) $$(".zone-pop").forEach(x => x.remove()); });

addEventListener("DOMContentLoaded", boot);  // when every script on the page is in
