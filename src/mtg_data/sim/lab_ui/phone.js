"use strict";
// What the Android app adds to every page: a bar along the bottom to go between them, a card's picture when you tap its name,
// the phone's own clipboard and files, and what Back does. lab_server.py puts this right after ui.js, on a phone and nowhere
// else, so the page's own scripts find it laid out this way. How it looks is in phone.css.

// ---------------------------------------------------------------------------------------- the phone itself
// Copying, pasting and saving a file, which a web page can't do in an app's window. LabActivity.kt answers.
const Native = (() => {
  const waiting = {}, there = window.Device;
  let last = 0;
  if (there) there.onmessage = e => { const got = JSON.parse(e.data), done = waiting[got.id]; waiting[got.id] = null; if (done) done(got); };
  return { ask: (what, more = {}) => new Promise((ok, no) => {
    if (!there) return no(new Error("This phone's browser is too old for that. Update Android System WebView in the Play Store."));
    waiting[++last] = got => (got.ok ? ok(got) : no(new Error(got.said)));
    there.postMessage(JSON.stringify({ id: last, do: what, ...more }));
  }) };
})();

// melee.gg's window only opens while the app's on screen, and a new format's comes four minutes after you ask for it, when most
// phones have locked. So the screen stays on for an update that has yet to read melee.gg. data.js says when.
let lit = null;
function stayOn(on) {
  if (on === lit) return;
  lit = on;
  Native.ask("awake", { on }).catch(() => {});
}

// ---------------------------------------------------------------------------------------- getting about
// The bar goes to each page in place of the one that's open, so Back doesn't walk through every page you've looked at.
$(".pages").append(h("a", { href: "guide.html", "aria-current": /guide/.test(location.pathname) ? "page" : null }, "How to"));
for (const a of $$(".pages a")) a.addEventListener("click", e => {
  e.preventDefault();
  if (a.hasAttribute("aria-current")) scrollTo({ top: 0, behavior: "smooth" }); else location.replace(a.href);
});
// Back closes whatever's open. Failing that it goes back a page, then to the first one. False: there's nothing left, so the
// app closes this screen. can: there's a page to go back to.
function goBack(can) {
  if ($("dialog[open]")) { $("dialog[open]").close(); return true; }
  if ($("#menu, .sheet:not(.shut), .drawer:not(.hidden)")) { document.dispatchEvent(new KeyboardEvent("keydown", { key: "Escape", bubbles: true })); return true; }
  if (can) { history.back(); return true; }
  if (/format\.html$/.test(location.pathname) || location.search === "?first") return false;  // ?first: How to use the app, opened from the app's first screen
  location.replace("format.html");
  return true;
}

// ---------------------------------------------------------------------------------------- a card
// A phone has no pointer to rest on a name, so a tap shows the card. The pages' own previews are for a mouse: they never hear of it.
const CARD = ".cardref, .mc[data-card], .chip[data-card], .card-ref[data-card]";
const onCard = e => (e.target.closest ? e.target.closest(CARD) : null);
for (const kind of ["mouseover", "focusin"]) addEventListener(kind, e => { if (onCard(e)) e.stopPropagation(); }, true);
addEventListener("click", e => {
  const el = onCard(e);
  if (!el) return;
  e.preventDefault(); e.stopPropagation();
  showCard(el.dataset.card);
}, true);
async function showCard(name) {
  const pics = h("div", { class: "pics" }, h("p", { class: "muted" }, "Getting its picture…"));
  const box = h("dialog", { class: "cardup", "aria-label": short(name) }, pics, h("div", { class: "acts" },
    h("a", { href: `https://scryfall.com/search?q=${encodeURIComponent(`!"${name}"`)}`, target: "_blank", rel: "noopener" }, "See it on Scryfall"), h("button", { type: "button", onclick: () => box.close() }, "Close")));
  box.addEventListener("close", () => box.remove());
  box.addEventListener("click", e => { if (e.target === box || e.target.closest(".pics")) box.close(); });
  document.body.append(box); box.showModal();
  const got = await api("/api/cards", { names: [name] }).catch(() => ({})), faces = ((got[name] || {}).faces || []).filter(f => f.normal);
  if (faces.length) fill(pics, faces.map(f => h("img", { src: f.normal, alt: f.name })));
  else fill(pics, h("p", {}, h("b", {}, short(name))), h("p", { class: "muted" }, "Its picture comes from Scryfall, which didn't answer."));
}

// ---------------------------------------------------------------------------------------- Simulate
// On a PC the list and the run sit beside the matchups. Here they're the first tab, and Run stays above the bar.
if ($(".setup")) {
  const tabs = $(".work .tabs"), grid = $(".run-panel .grid2"), rail = $(".setup");
  $("[role=tab].on", tabs).classList.remove("on"); $(".work .tab.on").classList.remove("on");
  tabs.prepend(h("button", { type: "button", role: "tab", "data-tab": "setup", class: "on" }, "Set up"));
  tabs.after(h("div", { class: "tab on", id: "tab-setup" }, $$(".panel", rail)));
  $(".work").after($(".run-dock"));
  rail.remove();
  grid.before(h("p", { class: "against" }, "Against ", $("#opp-count"), " decks. ", h("button", { type: "button", class: "link", onclick: () => tab("matchups") }, "Choose them")));
  const how = h("details", { class: "more" }, h("summary", {}, "Playstyle and turns"));
  grid.before(how); how.append(grid);
  for (const [i, n] of [100, 200, 500, 1000].entries()) { const b = $$("#games-seg button")[i]; b.dataset.v = n; b.textContent = N(n); }  // a phone's cores are slower than a PC's, and it has 3 for games
}

// ---------------------------------------------------------------------------------------- the Format page's lists
// The Decks tab: a row a deck, and the rest of its numbers a tap away. rows are in order; sort: the one they're in.
function deckList(v, rows, sort) {
  const lately = !!v.now, some = v.totals.matches > 0, names = { now: "Played lately", share: "Most played", est: "Win rate", cut: "Top 8s" };
  const keys = [lately ? "now" : null, "share", some ? "est" : null, some ? "cut" : null].filter(Boolean);
  const facts = d => {
    if (sort === "cut") return d.cut_of ? `${d.cuts} of ${d.cut_of} made a top 8` : "No event that shows it";
    if (lately && sort !== "share") return [`${P(d.now)} lately`, d.move !== null && d.told ? h("span", { class: d.move > 0 ? "up" : "down" }, ` ${signed(d.move)}`) : null];
    return `${P(d.share)} of the field${some ? "" : `, ${count(d.lists, "lists")}`}`;
  };
  return [keys.length > 1 ? h("div", { class: "chips", role: "group", "aria-label": "Put them in order of" }, keys.map(k => h("button", { type: "button", "aria-pressed": String(k === sort), onclick: () => { S.sort = k; decks(); } }, names[k]))) : null,
    h("ul", { class: "decklist" }, rows.map(d => h("li", {}, h("button", { type: "button", onclick: () => openDeck(d.name) },
      h("span", { class: "who" }, h("b", {}, short(d.name)), h("span", { class: "muted" }, facts(d))),
      d.rate === null ? null : h("span", { class: "how" }, h("span", {}, h("span", { class: "muted" }, `${d.wins}–${d.losses} `), h("b", {}, P(d.est))), rangePlot(d, 110))))))];
}
// The Matchups tab: one deck's, down the page. The grid of everybody's is wider than any phone.
function matchupList(v, whole) {
  const able = v.decks.filter(d => d.rate !== null), mine = [S.whose, yourDeck()].find(n => able.some(d => d.name === n)) || able[0].name;
  const rows = able.filter(d => d.name !== mine).map(d => { const [won, lost, p, se] = v.grid[mine][d.name]; return { name: d.name, won, lost, p, se }; }).sort((a, b) => b.won + b.lost - a.won - a.lost);
  return [h("div", { class: "bar-row" }, h("select", { "aria-label": "Whose matchups", onchange: e => { S.whose = e.target.value; matchups(); } }, able.map(d => h("option", { value: d.name, selected: d.name === mine }, short(d.name)))),
      h("button", { type: "button", class: "link", onclick: whole }, "See everyone's")),
    h("ul", { class: "decklist" }, rows.map(r => h("li", { class: r.won + r.lost < 10 ? "thin" : "" }, h("button", { type: "button", onclick: () => openDeck(r.name) },
      h("span", { class: "who" }, h("b", {}, short(r.name)), h("span", { class: "muted" }, r.won + r.lost ? `${r.won}–${r.lost} so far` : "Never met")),
      h("span", { class: "how" }, h("span", {}, h("b", {}, P(r.p, 0)), h("span", { class: "muted" }, ` ± ${(1.96 * r.se).toFixed(0)}`)), estPlot(r))))))];
}
