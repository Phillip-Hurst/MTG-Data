"use strict";
// The Prep tab: your deck against the field, your list beside everyone else's, and what's moved. The page opens on it.
// What it says about a deck comes from analyze/prep.py. The sums over the field are rankField's, the same as What to play.
// Loaded before format.js, whose helpers it uses once the page is up.

const PREP = { data: null, key: null, asked: 0, saving: 0, line: Promise.resolve(), error: null, editing: false, drafts: {}, sort: "worth", all: new Set() };

const prepKey = () => (S.view ? `${S.view.format}|${S.view.window.id}|${S.view.level}` : null);

// Ask for the tab's numbers. change: {deck} or {list}, kept on this PC for next time.
async function loadPrep(change = null) {
  const v = S.view, mine = ++PREP.asked, key = prepKey();
  $("#tab-prep").classList.add("busy");
  const ask = () => api("/api/prep", { format: v.format, since: v.window.id, level: v.level, ...(change || {}) });
  let got;
  if (change) PREP.saving++;
  try {
    if (change) PREP.line = PREP.line.then(ask, ask);  // one at a time, so the last deck picked is the one that's kept
    got = await (change ? PREP.line : ask());
  } catch (e) {
    if (mine !== PREP.asked) return false;
    $("#tab-prep").classList.remove("busy");
    if (change) toast(e.message); else PREP.error = e.message;
    prepTab();
    return false;
  }
  finally { if (change) PREP.saving--; }
  if (mine !== PREP.asked) return change && !PREP.saving ? loadPrep() : true;  // what was asked since may have been answered before this was saved
  if (S.view.stamp !== got.stamp) { await load(true); return true; }  // a scrape has changed the files since the page was drawn
  if (key !== prepKey()) return loadPrep();  // the format or the window changed while it was on its way
  $("#tab-prep").classList.remove("busy");
  if (S.failed) fresh();  // the server's back
  takePrep(got);
  if (got.unkept) toast("Your deck couldn't be saved here, so it'll be gone the next time this starts.");
  if (got.deck && !v.decks.some(d => d.name === got.deck)) { await load(true); return true; }  // too rare for the page until now
  prepTab(); plan();
  return true;
}
// What came back goes with the numbers on the page, or it's why nothing did.
function takePrep(got) {
  if (PREP.key !== prepKey()) PREP.all.clear();
  PREP.key = prepKey();
  PREP.error = got instanceof Error ? got.message : null;
  PREP.data = PREP.error ? null : got;
}
const setDeck = name => loadPrep({ deck: name || null });
const yourDeck = () => (PREP.data && PREP.key === prepKey() ? PREP.data.deck : null);

// ------------------------------------------------------------------------------------------ the tab
function prepTab() {
  const box = $("#tab-prep"), had = box.contains(document.activeElement) ? document.activeElement : null;
  draw(box);
  if (!had || box.contains(document.activeElement)) return;
  const same = had.id ? $(`#${had.id}`) : $$("button", box).find(b => b.textContent === had.textContent);  // it's all drawn again, and a keyboard is still where it was
  if (same) same.focus({ preventScroll: true });
}
function draw(box) {
  const v = S.view, p = PREP.data;
  if (PREP.error) return fill(box, h("div", { class: "empty" }, PREP.error, " ", h("button", { type: "button", onclick: () => loadPrep() }, "Try again")));
  if (!p) return fill(box, h("div", { class: "empty" }, "Reading your deck…"));
  const d = p.deck ? v.decks.find(x => x.name === p.deck) : null;
  if (!v.decks.length) return fill(box, h("div", { class: "empty" }, `Nothing in this window. ${WIDER}`));
  fill(box, h("div", { class: "prep" }, d ? band(d, p) : own(p) || chooser(p),
    h("div", { class: "main" }, fieldPanel(d, p), d ? finishPanel(d, p) : null),
    h("div", { class: "aside" }, d ? [p.list ? listPanel(p) : null, latelyPanel(d, p)] : null, movedPanel(p))));
  paintArt(p.face);
}

function deckPicker(chosen) {
  const v = S.view, p = PREP.data, key = v.now ? "now" : "share";
  const top = v.decks.filter(d => !d.vague).sort((a, b) => (b[key] || 0) - (a[key] || 0)).map(d => d.name), rest = p.decks.filter(n => !top.includes(n));
  const opt = n => h("option", { value: n, selected: n === chosen }, short(n));
  return h("select", { id: "prep-deck", "aria-label": "Your deck", onchange: e => setDeck(e.target.value) },
    h("option", { value: "", selected: !chosen }, !chosen ? "Pick a deck…" : p.list ? "The deck my list is" : "No deck"),
    h("optgroup", { label: v.now ? "Busiest lately" : "Most played" }, top.map(opt)), rest.length ? h("optgroup", { label: "Rarer" }, rest.map(opt)) : null);
}

function chooser(p) {
  return h("section", { class: "you pick" }, h("div", { class: "deckline" },
    h("h2", {}, p.was ? `There's no ${short(p.was)} in these results` : "What are you playing?"),
    h("p", { class: "sub" }, p.was ? "It's still your deck. Read other results above, or pick another deck here." : `Pick a deck, or paste your list and it works out which one you're on. It's kept on this ${DEVICE}.`),
    p.list ? [h("p", { class: "note" }, unread(p.list)), p.list.problems.map(x => h("p", { class: "note" }, `${x}.`))].flat() : null,
    h("div", { class: "line" }, deckPicker(null)), editor(p)));
}
// A list that's no deck on file: a commander nobody's played in these results, or a brew. It's kept, and it's still your deck.
// There are no results to set it beside, so Simulate, which plays it against the field, is where its numbers come from.
function own(p) {
  const l = p.list;
  if (p.deck || !l || !l.main) return null;
  const cmd = l.commanders || [], name = cmd.length ? cmd.map(short).join(" + ") : "Your own list";
  const why = `${cmd.length ? `No one has played ${name} in these results, so there's nothing to set it beside.` : unread(l)}${duels(S.view) ? " Simulate plays it against the decks that are here." : ""}`;
  return h("section", { class: "you own" }, h("div", { class: "art", id: "prep-art" }), h("div", { class: "deckline" }, h("div", { class: "eyebrow" }, "Your deck"),
    h("h2", { class: "owndeck" }, name),
    h("div", { class: "line" }, deckPicker(null),
      PREP.editing ? null : h("button", { type: "button", onclick: () => { PREP.editing = true; prepTab(); $("#prep-list").focus(); } }, "Edit your list"),
      duels(S.view) ? h("button", { type: "button", class: "primary", onclick: () => toLab(l.text) }, "Simulate it") : null),
    h("p", { class: "have" }, `Your list: ${count(l.main, "cards")}${l.side ? ` and ${l.side} in the sideboard` : ""}. It's kept on this ${DEVICE}.`),
    h("p", { class: "note" }, why), l.problems.map(x => h("p", { class: "note" }, `${x}.`))), PREP.editing ? editor(p) : null);
}
// Simulate is another page: the list goes over in this tab's session storage, and the page takes it once it's read the format.
function toLab(text) {
  sessionStorage.setItem("prep-list", text);
  location.href = `index.html?format=${encodeURIComponent(S.view.format)}&mine=1`;
}
const unread = l => (!l.main ? null : l.reads.nearest && l.reads.like >= 20 ? `Your list isn't close to any deck on file. ${short(l.reads.nearest)} comes nearest, with ${l.reads.like}% of its cards.`
  : "Your list doesn't match a deck on file.");

function band(d, p) {
  const v = S.view, f = S.field || baseField(), rank = rankField(f), me = rank.find(r => r.name === d.name), t = v.totals;
  const tile = (label, big, small, title) => h("div", { class: "tile", title }, h("div", { class: "k" }, label), h("div", { class: "n" }, big), h("div", { class: "s" }, small));
  const busy = [...v.decks].sort((a, b) => (b.now || 0) - (a.now || 0)).indexOf(d) + 1, before = d.now === null || d.move === null || !d.now && !d.move ? "" : `, ${P(Math.max(0, d.now - d.move))} before`;
  const tiles = [
    me && Object.values(f).some(x => x > 0) ? tile("Against this field", [P(me.p), h("small", {}, ` ± ${(1.96 * me.se).toFixed(1)}`)], standing(me, rank),
      `Its matchup estimates, weighted by the field: ${ordinal(rank.indexOf(me) + 1)} of ${rank.length} if you don't ask how sure they are.`) : null,
    d.rate !== null ? tile("Record", `${N(d.wins)}–${N(d.losses)}`, [`${P(d.rate)}, range ${d.lo.toFixed(0)} to ${d.hi.toFixed(0)}`,
      d.late && d.late[0] + d.late[1] ? [h("br"), `${d.late[0]}–${d.late[1]} in the last 2 weeks`] : ""].flat(), halves(d)) : null,
    d.now !== null ? tile("Last 2 weeks", P(d.now), [d.now > 0 ? (busy === 1 ? "most played" : `${ordinal(busy)} most played`) : "none", before], `Of the ${v.now.of === "players" ? "players" : "published lists, mostly winners,"} since ${onDay(v.now.since)}`)
      : tile(v.share_from === "players" ? "Share of players" : "Share of lists", P(d.share), count(v.share_from === "players" ? d.players : d.lists, v.share_from)),
    d.cut_of >= 8 ? tile("Top 8s", `${d.cuts} of ${d.cut_of}`, `the field makes ${P(t.cut_rate, 0)}`, "Of its players in events of 32 or more where everybody's deck is known. A top 8 from any other event isn't counted, since there's no telling how many missed.") : null,
  ];
  const l = p.list, said = [];
  if (p.was) said.push(h("p", { class: "note" }, `${short(p.was)} goes by ${short(p.deck)} in these results. `, link("Got it", () => setDeck(p.deck))));
  if (d.guess >= 50) said.push(h("p", { class: "have" }, `${d.guess}% of its lists are here on a best guess: nobody named them, and the closest named lists didn't agree.`));
  if (l) {
    const reads = l.reads.deck;
    said.push(h("p", { class: "have" }, `Your list: ${count(l.main, "cards")}${l.side ? ` and ${l.side} in the sideboard` : ""}. `,
      reads && reads !== p.deck ? ["It reads as ", h("b", {}, short(reads)), ". ", link(`Switch to ${short(reads)}`, () => setDeck(reads))] : reads ? null : unread(l)));
    for (const x of l.problems) said.push(h("p", { class: "note" }, `${x}.`));
  }
  return h("section", { class: "you" }, h("div", { class: "art", id: "prep-art" }), h("div", { class: "deckline" }, h("div", { class: "eyebrow" }, "Your deck"), h("div", { class: "line" }, deckPicker(d.name),
    PREP.editing ? null : h("button", { type: "button", onclick: () => { PREP.editing = true; prepTab(); $("#prep-list").focus(); } }, l ? "Edit your list" : "Add your list"),
    h("button", { type: "button", class: "ghost", onclick: () => openDeck(d.name) }, "Everything on it")), said), h("div", { class: "tiles" }, tiles), PREP.editing ? editor(p) : null);
}
// How it does beside the other decks, as far as their ranges can say. A rank by itself made 51.4 and 51.3 look like an order.
function standing(me, rank) {
  const far = r => (me.p - r.p) / Math.hypot(me.se, r.se), others = rank.filter(r => r !== me);
  const over = others.filter(r => far(r) > 1.96).length, under = others.filter(r => far(r) < -1.96).length;
  return over || under ? [over ? `clear of ${over}` : "", over && under ? ", " : "", under ? `behind ${under}` : "", ` of ${others.length} others`] : `too close to call with the other ${others.length}`;
}
const link = (text, go, title) => h("button", { type: "button", class: "link", title, onclick: go }, text);

function editor(p) {
  const v = S.view, st = (S.info && S.info.settings) || {}, lab = st.format === v.format && (st.deck || "").trim() ? st.deck : null;
  const area = h("textarea", { id: "prep-list", spellcheck: "false", rows: PHONE && !p.list ? 5 : 11, "aria-label": "Your list", placeholder: p.commander ? "Commander\n1 Kefka, Court Mage\n\n1 Force of Will\n1 Island\n…" : "4 Lightning Strike\n3 Torch the Tower\n…\n\nSideboard\n2 Negate",
    oninput: e => { PREP.drafts[v.format] = e.target.value; } });
  area.value = PREP.drafts[v.format] ?? (p.list ? p.list.text : "");
  const file = h("input", { type: "file", accept: ".txt,.dek,.dck", class: "hidden", onchange: async e => { if (e.target.files[0]) { area.value = PREP.drafts[v.format] = await e.target.files[0].text(); area.focus(); } } });
  const done = async (list, button) => {
    button.disabled = true;
    if (await loadPrep({ list })) { delete PREP.drafts[v.format]; PREP.editing = false; if (PREP.data) prepTab(); }
    else button.disabled = false;
  };
  const save = h("button", { type: "button", class: PHONE ? null : "primary", onclick: e => (area.value.trim() ? done(area.value, e.target) : area.focus()) }, "Save the list");
  area.addEventListener("keydown", e => { if (e.key === "Enter" && (e.ctrlKey || e.metaKey)) save.click(); });
  const paste = async () => {
    let text;
    try { text = (await Native.ask("paste")).text; } catch (e) { return toast(e.message); }
    if (!text.trim()) return toast("There's nothing copied. Copy your list first, then tap Paste.");
    area.value = PREP.drafts[v.format] = text;
    done(text, save);
  };
  return h("div", { class: "editor" }, area, h("div", { class: "line" }, PHONE ? h("button", { type: "button", class: "primary", onclick: paste }, "Paste your list") : null, save, h("button", { type: "button", onclick: () => file.click() }, "Open a file…"), file,
    lab && lab !== area.value ? h("button", { type: "button", onclick: () => { area.value = PREP.drafts[v.format] = lab; area.focus(); } }, "Use the one on Simulate") : null,
    p.list ? h("button", { type: "button", class: "ghost", onclick: e => done(null, e.target) }, "Remove it") : null,
    p.deck || p.list ? h("button", { type: "button", class: "ghost", onclick: () => { delete PREP.drafts[v.format]; PREP.editing = false; prepTab(); } }, "Cancel") : null,
    h("span", { class: "muted" }, "Moxfield, MTGO and Arena exports all work.")));
}

// ------------------------------------------------------------------------------------------ the field
const PREP_SORTS = { share: ["Of the field", (a, b) => b.w - a.w], p: ["Your matchup", (a, b) => a.p - b.p], worth: ["Worth to you", (a, b) => a.worth - b.worth] };
function fieldPanel(d, p) {
  const v = S.view, f = S.field || baseField(), names = Object.keys(f).filter(n => f[n] > 0 && v.grid[n]), tot = names.reduce((a, n) => a + f[n], 0);
  const known = !!d && d.rate !== null && !d.vague, games = p.games || {}, yours = names.some(n => games[n]);
  if (!names.length) return panel("The field", null, h("p", { class: "muted" }, "No deck in it has a share. "), h("div", { class: "acts" }, h("button", { type: "button", onclick: () => tab("field") }, "Set the field")));
  const rows = names.map(n => {
    const [won, lost, est, se] = d ? v.grid[d.name][n] : [0, 0, 50, 0], w = f[n] / tot;
    return { name: n, w, won, lost, p: est, se, worth: w * (est - 50), mirror: d && n === d.name };
  });
  const by = known ? PREP.sort : "share";
  rows.sort((a, b) => (a.mirror ? 1 : 0) - (b.mirror ? 1 : 0) || PREP_SORTS[by][1](a, b) || b.w - a.w);
  const most = Math.max(...rows.map(r => Math.abs(r.worth)), 1), big = Math.max(...rows.map(r => r.w));
  const th = key => h("th", { "aria-sort": by === key ? (key === "share" ? "descending" : "ascending") : null }, known
    ? h("button", { type: "button", class: by === key ? "on" : "", onclick: () => { PREP.sort = key; prepTab(); } }, PREP_SORTS[key][0]) : PREP_SORTS[key][0]);
  const out = Object.keys(S.left).map(short), covers = S.custom ? [` This is the field you set${out.length ? `, without ${and(out)}: ${out.length === 1 ? "it isn't" : "they aren't"} in these results` : ""}. `, link(v.now ? "Go back to the last two weeks'" : "Go back to the format's own", ownField)]
    : [` These ${names.length} decks are ${P(tot, 0)} of ${v.now ? "the last two weeks'" : "the window's"} ${(v.now ? v.now.of : v.share_from) === "players" ? "players" : "published lists, mostly winners"}.${known ? " The rest aren't in the sum." : ""}`];
  const mine = n => { const g = games[n]; return g ? `${g[0]}–${g[1]}` : ""; };
  return panel("The field you'll meet",
    [!duels(v) ? "How often you'll meet each deck. Four players share a table here and nobody publishes who beat whom, so there are no win rates."
      : known ? "What each matchup adds to or takes from 50%, by how often you'll meet it."
      : d ? `There are no match results for ${short(d.name)} in this window, so there's no telling how it does against these.`
      : p.list && p.list.main ? h("span", {}, "Your deck has no results here. ", link("Simulate", () => toLab(p.list.text)), " plays it against these.") : "Pick your deck and this shows how it does against each.", ...covers],
    h("table", { class: "fmt-t fieldt" }, h("thead", {}, h("tr", {}, h("th", {}, "Deck"), th("share"), known ? [th("p"), h("th", { class: "num" }, "Record"), yours ? h("th", { class: "num", title: "From your play ledger" }, "Your games") : null, th("worth")] : null)),
      h("tbody", {}, rows.map(r => h("tr", { onclick: () => openDeck(r.name), class: r.mirror ? "mirror" : "" },
        h("td", {}, h("button", { type: "button", class: "name" }, r.mirror ? "The mirror" : short(r.name))),
        h("td", {}, h("span", { class: "sharebar" }, h("i", { style: { width: `${100 * r.w / big}%` } })), P(ofField(f, r.name))),
        known ? [h("td", { class: r.won + r.lost < 10 ? "thin" : "" }, r.mirror ? "" : [estPlot(r), h("span", { class: "est" }, `${r.p.toFixed(0)}%`), h("span", { class: "narrow muted" }, ` ± ${(1.96 * r.se).toFixed(0)}`)]),
          h("td", { class: "num" }, r.won + r.lost ? `${r.won}–${r.lost}` : ""), yours ? h("td", { class: "num" }, mine(r.name)) : null,
          h("td", {}, r.mirror ? "" : worth(r, most))] : null)))),
    known ? h("p", { class: "foot" }, `An estimate starts from how strong the two decks are overall. Their matches against each other count for half of it after about ${v.model.matchup_prior}. `,
      h("span", { class: "wide" }, "The bar is its 95% range, and it's green or red once that clears 50%. "), h("span", { class: "narrow" }, "± is its 95% range. "), "Dimmed: fewer than 10 matches.") : null,
    h("div", { class: "acts" }, h("button", { type: "button", onclick: () => tab("field") }, "Change the field"), known ? h("button", { type: "button", onclick: () => tab("plan") }, "Split your practice matches") : null));
}
const EST = [25, 75, 150];
function estPlot(r) {
  const [lo, hi, w] = EST, x = q => (Math.min(hi, Math.max(lo, q)) - lo) / (hi - lo) * w, a = r.p - 1.96 * r.se, b = r.p + 1.96 * r.se;
  const svg = s("svg", { width: w, height: 18, viewBox: `0 0 ${w} 18`, role: "img", "aria-label": `Estimate ${r.p}%, range ${a.toFixed(0)} to ${b.toFixed(0)}` });
  svg.append(s("line", { x1: x(50), x2: x(50), y1: 1, y2: 17, stroke: "#4a5366", "stroke-dasharray": "2 3" }),
    s("rect", { x: x(a), y: 7, width: Math.max(2, x(b) - x(a)), height: 4, rx: 2, fill: "#4a5468" }),
    s("circle", { cx: x(r.p), cy: 9, r: 4.5, fill: ["#e2605f", "#e3b553", "#3dbb7f"][sureOf(r) + 1] }));
  return svg;
}
const sureOf = r => (r.p - 1.96 * r.se > 50 ? 1 : r.p + 1.96 * r.se < 50 ? -1 : 0);
function worth(r, most) {
  const x = r.worth, t = Math.abs(x) < 0.05 ? "0.0" : `${x > 0 ? "+" : "−"}${Math.abs(x).toFixed(1)}`, w = 50 * Math.min(1, Math.abs(x) / most);
  return h("span", { class: "worth" }, h("span", { class: "axis" }, h("i", { class: ["minus", "", "plus"][sureOf(r) + 1], style: x > 0 ? { left: "50%", width: `${w}%` } : { right: "50%", width: `${w}%` } })), h("span", {}, t));
}

// ------------------------------------------------------------------------------------------ the panels
function panel(title, sub, ...kids) { return h("section", { class: "card" }, h("h2", {}, title), sub ? h("p", { class: "sub" }, sub) : null, ...kids); }
// A long list shows its first few, and the rest when asked.
function some(id, rows, n, draw) {
  const open = PREP.all.has(id), left = rows.length - n;
  return [draw(open ? rows : rows.slice(0, n)), left > 0 ? h("p", { class: "more" }, link(open ? "Show fewer" : `Show ${left} more`, () => { open ? PREP.all.delete(id) : PREP.all.add(id); prepTab(); })) : null];
}
const cardRef = name => h("a", { class: "cardref", "data-card": name, href: `https://scryfall.com/search?q=${encodeURIComponent(`!"${name}"`)}`, target: "_blank", rel: "noopener" }, short(name));
const board = b => (b === "side" ? h("span", { class: "tag" }, "side") : null);
const lists = n => count(n, "lists");

function listPanel(p) {
  const c = p.compare, u = p.usual;
  if (!c || c.n < 3) return panel("Your list beside the others", null, h("p", { class: "muted" }, c && c.n ? `There ${c.n === 1 ? "is 1 list" : `are ${c.n} lists`} on file, too few to say what's usual.` : "There are no lists on file to compare it with."));
  const from = u.of === "lately" ? `${lists(c.n)} from the last two weeks` : `${lists(c.n)} since ${onDay(u.since)}`;
  const of = (r, many, share) => (r.of >= 20 ? `${r[share]}%` : `${r[many]} of ${r.of}`);  // six lists aren't a percentage
  const which = u.build ? `, the build with ${and((u.build.plays || []).slice(0, 2).map(short)) || u.build.label || "the most lists"}` : "";
  const row = (r, tail) => h("tr", {}, h("td", {}, cardRef(r.card), board(r.board)), h("td", {}, tail));
  const table = (title, id, rows, tail) => (rows.length ? [h("h3", {}, title), ...some(id, rows, 7, xs => h("table", { class: "lines" }, h("tbody", {}, xs.map(r => row(r, tail(r))))))] : null);
  const else_ = r => (r.other ? `, and yours ${r.other === 1 ? "is" : "are"} in the ${r.board === "main" ? "sideboard" : "main"}` : "");
  const lands = c.lands && c.lands.mine !== c.lands.usual && c.lands.agree >= 40 ? h("p", { class: "landline" }, `You play ${c.lands.mine} lands. The usual number is ${c.lands.usual}.`) : null;
  const nothing = !c.missing.length && !c.rare.length && !c.counts.length && !lands;
  return panel("Your list beside the others", `${from}${which}.${p.list.side || p.commander ? "" : " You haven't given a sideboard, so this is the maindeck."}`,
    nothing ? h("p", { class: "muted" }, "Nothing out of the ordinary: every card is one most of them play, in the usual number.") : null, lands,
    table("Most play it and you don't", "missing", c.missing, r => `${of(r, "plays", "share")} do, usually ${r.copies}${else_(r)}`),
    table("You play it and few do", "rare", c.rare, r => `you play ${r.mine}, ${r.plays ? `${of(r, "plays", "share")} do` : "no one else does"}`),
    table("You play a different number", "counts", c.counts, r => `you play ${r.mine}, ${of(r, "times", "agree")} play ${r.copies}`));
}

function latelyPanel(d, p) {
  const l = p.lately, had = p.list && p.list.cards;
  const title = "What its pilots are changing", span = `${lists(l.recent)} since ${onDay(l.since)}, against ${l.before} before.`;
  if (!l.cards) return panel(title, null, h("p", { class: "muted" }, `Too few lists to say: ${l.recent} since ${onDay(l.since)}, and ${l.before} before that.`));
  if (!l.cards.length) return panel(title, span, h("p", { class: "muted" }, "Nothing's moved by more than luck would move it."));
  const you = r => { const n = had && had[r.board][r.card]; return had ? h("td", { class: "num muted" }, n ? `you: ${n}` : "") : null; };
  return panel(title, `${span} The share of them playing each card.`, ...some("lately", l.cards, 8, xs => h("table", { class: "lines" }, h("tbody", {}, xs.map(r => h("tr", {},
    h("td", {}, cardRef(r.card), board(r.board)), h("td", { class: "num" }, fromTo(r.was, r.now, 0), lastWeek(r)), you(r)))))));
}
const lastWeek = r => (r.week === null ? null : h("div", { class: "muted" }, `${P(r.week, 0)} in the last week`));
const fromTo = (a, b, d) => [h("span", { class: "muted" }, P(a, d)), h("span", { class: b > a ? "arrow up" : "arrow down", "aria-label": b > a ? "up to" : "down to" }, b > a ? " ↗ " : " ↘ "), P(b, d)];

function finishPanel(d, p) {
  if (!p.finishes.length) return panel("Newest good results", null, h("p", { class: "muted" }, "No top 8s or league 5–0s with a list on file."));
  const part = (label, c) => (c && (c.up.length || c.down.length) ? h("div", { class: "chgs" }, h("span", { class: "tag" }, label),
    [...c.up.map(([n, card]) => [`+${n} `, card]), ...c.down.map(([n, card]) => [`−${n} `, card])].map(([n, card], i, all) => [h("span", { class: "nb" }, n, cardRef(card), i < all.length - 1 ? "," : ""), " "]).flat()) : null);
  const one = f => {
    const c = f.changes, none = x => !x || !x.up.length && !x.down.length, same = c && none(c.main) && none(c.side);
    const lots = c && [...c.main.up, ...c.main.down].reduce((a, [n]) => a + n, 0) > 24;
    return h("li", {}, h("div", {}, h("b", {}, f.place ? `${placed(f.place)}${f.of ? ` of ${N(f.of)}` : ""}` : placed(f.record, true)), " ", h("a", { href: f.url, target: "_blank", rel: "noopener" }, f.player || "A list"),
      h("span", { class: "muted" }, `, ${f.event}, ${onDay(f.date)}`)),
      f.also.length ? h("div", { class: "chgs muted" }, `The same list, card for card: ${and(f.also.map(a => `${a.player} (${a.place ? placed(a.place) : placed(a.record, true)}${a.event === f.event && a.date === f.date ? "" : `, ${onDay(a.date)}`})`))}`) : null, !c ? null : same ? h("div", { class: "chgs muted" }, c.side || p.commander ? "The consensus list, card for card" : "The consensus maindeck, card for card. There's no sideboard on file.") : lots ? h("div", { class: "chgs muted" }, "A long way from the consensus list") : [part("main", c.main), part("side", c.side), c.side || p.commander ? null : h("div", { class: "chgs muted" }, "No sideboard on file.")]);
  };
  const c = p.copy, whose = c ? h("a", { href: c.url, target: "_blank", rel: "noopener" }, `${c.player || "one"}'s`) : null;
  return panel("Newest good results", [p.usual.n >= 3 ? "What each changed from the consensus list, the cards most of them agree on. " : "", c ? [c.of < 3 ? (c.of === 1 ? "There's one full list on file, " : "There are two full lists on file. One is ")
    : p.usual.of === "lately" ? "Of the last two weeks' real lists, the one most like the rest is " : `Of the real lists since ${onDay(p.usual.since)}, the one most like the rest is `, whose, ". ",
    link("Copy it", () => copyList(c)), c.mtgo !== c.text ? [" or ", link("copy it for MTGO", () => copyList(c, true), "MTGO sells the Spider-Man cards under other names")] : null, "."] : null].flat(2),
    h("ul", { class: "results" }, p.finishes.map(one)));
}

function movedPanel(p) {
  const m = p.moved, cards = p.adopted || [];
  const title = "What's moved in the format";
  if (!m) return panel(title, null, h("p", { class: "muted" }, "There isn't enough from the last two weeks, or from before them, to say."));
  const sub = `${N(m.n)} ${m.of} since ${onDay(m.since)}, against ${N(m.before)} before. Only moves bigger than luck usually makes.`;
  if (!m.decks.length && !cards.length) return panel(title, sub, h("p", { class: "muted" }, "Nothing has."));
  return panel(title, sub,
    m.decks.length ? some("decks", m.decks, 6, xs => h("table", { class: "lines" }, h("tbody", {}, xs.map(r => h("tr", {}, h("td", {}, S.view.decks.some(d => d.name === r.name) ? link(short(r.name), () => openDeck(r.name)) : short(r.name)), h("td", { class: "num" }, fromTo(r.was, r.now, 1))))))) : null,
    cards.length ? [h("h3", {}, "Cards decks have added or cut"), h("p", { class: "sub" }, "The share of each deck's lists playing it. The ones that touch most of the field come first."),
      h("table", { class: "lines" }, h("tbody", {}, cards.map(r => h("tr", {}, h("td", {}, cardRef(r.card), board(r.board), r.decks.map(x => h("div", { class: "muted by" }, short(x.name)))),
        h("td", { class: "num" }, h("div", {}, "\u00a0"), r.decks.map(x => h("div", { class: "by" }, fromTo(x.was, x.now, 0), x.week === null ? null : h("span", { class: "muted" }, `, ${P(x.week, 0)} last week`))))))))] : null);
}

// ------------------------------------------------------------------------------------------ pictures of cards
const Peek = { info: {}, asked: new Map(), timer: null };
async function cardInfo(name) {
  if (!Peek.asked.has(name)) Peek.asked.set(name, api("/api/cards", { names: [name] }).then(got => { Peek.info[name] = got[name] || null; }).catch(() => { Peek.asked.delete(name); }));
  await Peek.asked.get(name);
  const c = Peek.info[name];
  return c ? c.faces[0] : null;
}
async function paintArt(name) {
  const el = $("#prep-art");
  if (!el || !name) return;
  const f = await cardInfo(name);
  if (f && f.art && el.isConnected) { el.style.backgroundImage = `url("${f.art}")`; el.classList.add("on"); }
}
const peek = e => {
  const el = e.target.closest ? e.target.closest(".cardref") : null, z = $("#peek");
  clearTimeout(Peek.timer);
  if (!el) return z.classList.add("hidden");
  Peek.timer = setTimeout(async () => {
    const f = await cardInfo(el.dataset.card);
    if (!f || !f.normal || !el.matches(":hover, :focus-visible")) return;
    const r = el.getBoundingClientRect(), W = 244, H = 340;
    $("img", z).src = f.normal; $("img", z).alt = f.name || el.dataset.card;
    Object.assign(z.style, { left: `${r.right + W + 24 < innerWidth ? r.right + 12 : Math.max(8, r.left - W - 12)}px`, top: `${Math.min(Math.max(8, r.top - 60), Math.max(8, innerHeight - H - 8))}px` });
    z.classList.remove("hidden");
  }, 130);
};
addEventListener("DOMContentLoaded", () => {  // once format.js is in as well: they use its $
  document.addEventListener("mouseover", peek);
  document.addEventListener("focusin", peek);
  document.addEventListener("scroll", () => { clearTimeout(Peek.timer); $("#peek").classList.add("hidden"); }, true);
});
