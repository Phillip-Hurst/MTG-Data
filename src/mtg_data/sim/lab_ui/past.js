"use strict";
// Past runs: every simulation this format has had, the newest first, each on the same 0 to 100 line so one can be held against another.
// sim/runs.py keeps them. Opening one puts it on the Results tab as it was, replays included. It loads after app.js and uses its tools.

const Past = (() => {
  const L = { runs: null, bin: [], deck: "", open: null, fmt: null, asked: 0, error: null };
  const ask = (what, body = {}) => api(`/api/runs/${what}`, { format: L.fmt, ...body });
  const day = iso => `${Lab.dayName(iso.slice(0, 10), true)}${iso.slice(0, 4) === String(new Date().getFullYear()) ? "" : ` ${iso.slice(0, 4)}`}`;
  const plural = (n, one) => `${fmtN(n)} ${one}${n === 1 ? "" : "s"}`;

  async function load() {
    const mine = ++L.asked, f = $("#format").value;
    if (!f) return;
    if (L.fmt !== f) Object.assign(L, { fmt: f, runs: null, deck: "", open: null });
    try { const d = await ask("list"); if (mine === L.asked) took(d); }
    catch (e) { if (mine === L.asked) { L.runs = L.runs || []; L.error = e.message; paint(); } }
  }
  function took(d) { L.runs = d.runs; L.bin = d.bin; L.error = null; paint(); }

  // ---------------------------------------------------------------------------------------- the list
  function paint() {
    const box = $("#tab-past"), top = box.scrollTop, badge = $('.tabs [data-tab="past"]');
    badge.replaceChildren("Past runs", ...(L.runs && L.runs.length ? [h("span", { class: "badge" }, String(L.runs.length))] : []));
    if (!L.runs) return box.replaceChildren(h("div", { class: "empty" }, "Reading past runs…"));
    const decks = [...new Set(L.runs.map(r => r.deck))].sort(), those = L.runs.filter(r => !L.deck || r.deck === L.deck);
    if (!L.runs.length) return box.replaceChildren(h("div", { class: "empty" }, L.error || `Every ${L.fmt} run is kept here, with its replays. Play one and it's the first.`), bin());
    box.replaceChildren(
      h("div", { class: "past-head" }, decks.length > 1 ? h("label", {}, "Deck ", h("select", { onchange: e => { L.deck = e.target.value; paint(); } }, h("option", { value: "" }, "All of them"), decks.map(d => h("option", { value: d, selected: d === L.deck }, d)))) : null,
        h("p", { class: "legend" }, h("span", {}, h("i", { class: "one" }), "One matchup, bigger when it's more of the field"), h("span", {}, h("i", { class: "avg" }), "The field, by share"))),
      h("div", { class: "axis", "aria-hidden": "true" }, h("span"), h("div", {}, [0, 25, 50, 75, 100].map(x => h("i", { style: { left: `${x}%` } }, `${x}%`))), h("span")),
      h("ul", { class: "past" }, those.map(row)), bin());
    box.scrollTop = top;
    paintCards(box);
  }
  function row(r) {
    const base = r.field["as is"] || { win: 0, loss: 0 }, on = S.results && S.results.run === r.id, vs = r.variants.slice(1), id = r.id.replace(/\W/g, "");
    const facts = [`${plural(r.games, "game")} against ${plural(r.rows.length, "deck")}`, vs.length ? plural(vs.length, "variant") : null, r.complete ? null : "stopped early", r.by === "terminal" ? "run by Claude or from a terminal" : r.old ? "from a report" : null].filter(Boolean).join(", ");
    const show = () => open(r), again = r.again ? h("button", { type: "button", class: "link", onclick: () => setUp(r) }, "Set up again") : null;
    return h("li", { class: on ? "on" : "" },
      h("div", { class: "id" }, artChip(r.face || r.deck), h("div", {}, h("button", { type: "button", class: "name", id: `run-${id}`, onclick: show }, r.title || r.deck), h("div", { class: "decksub" }, `${day(r.when)}${r.old ? "" : `, ${r.when.slice(11, 16)}`}`), h("div", { class: "decksub" }, facts))),
      h("button", { type: "button", class: "plot", onclick: show, tabindex: -1, "aria-hidden": "true" }, plot(r)),
      h("div", { class: "sum" }, h("b", {}, pct(base.win)), h("span", {}, `${pct(base.loss)} lost`),
        vs.map((v, i) => { const x = r.field_delta[v]; return x ? h("span", { title: v }, `Variant ${i + 1} `, deltaEl(x.delta, x.margin)) : null; })),
      L.open === r.id ? about(r) : r.comment ? h("p", { class: "said" }, r.comment) : null,
      h("div", { class: "do" }, h("button", { type: "button", class: "link", onclick: show }, "Open"), again, r.old ? null : h("button", { type: "button", class: "link", id: `about-${id}`, onclick: () => { L.open = L.open === r.id ? null : r.id; paint(); const t = $("#past-title"); if (t) t.focus(); } }, r.comment || r.title ? "Edit your words" : "Name or comment"),
        h("button", { type: "button", class: "link", onclick: () => remove(r) }, "Delete")));
  }
  function plot(r) {
    const W = 600, H = 34, most = Math.max(...r.rows.map(x => x[1]), 0.1), avg = (r.field["as is"] || {}).win;
    const el = Lab.s("svg", { viewBox: `0 0 ${W} ${H}`, preserveAspectRatio: "none" }), x = p => p / 100 * W;
    for (const p of [0, 25, 50, 75, 100]) el.append(Lab.s("line", { x1: x(p), x2: x(p), y1: 0, y2: H, class: p === 50 ? "half" : "tick", "vector-effect": "non-scaling-stroke" }));
    const dots = h("div", { class: "dots" }, el, [...r.rows].sort((a, b) => b[1] - a[1]).map(([o, share, win]) => { const d = 7 + 10 * Math.sqrt(share / most); return h("i", { title: `${short(o)}: ${pct(win)} won, ${pct(share)} of the field`, style: { left: `${win}%`, width: `${d}px`, height: `${d}px` } }); }), avg === undefined ? null : h("b", { style: { left: `${avg}%` } }));
    return dots;
  }
  function about(r) {
    const title = h("input", { type: "text", id: "past-title", value: r.title, maxlength: 80, placeholder: r.deck, "aria-label": "Its name" }), said = h("textarea", { rows: 2, maxlength: 2000, placeholder: "What you were testing, and what you took from it", "aria-label": "Your comment" });
    said.value = r.comment;
    const stop = () => { L.open = null; paint(); }, keep = async () => { try { const d = await ask("describe", { id: r.id, title: title.value, comment: said.value }); L.open = null; took(d); if (S.results && S.results.run === r.id) { Object.assign(S.results, { title: title.value.trim(), comment: said.value.trim() }); renderResults(); } } catch (e) { toast(e.message); } };
    return h("form", { class: "about", onsubmit: e => { e.preventDefault(); keep(); }, onkeydown: e => { if (e.key === "Escape") { e.stopPropagation(); stop(); } if ((e.ctrlKey || e.metaKey) && ["s", "Enter"].includes(e.key)) { e.preventDefault(); keep(); } } }, title, said, h("div", {}, h("button", { type: "submit", class: "primary" }, "Save"), h("button", { type: "button", class: "ghost", onclick: stop }, "Cancel")));
  }
  function bin() {
    if (!L.bin.length) return "";
    const box = h("details", { class: "past-bin", open: L.binOpen, ontoggle: e => { L.binOpen = e.target.open; } }, h("summary", {}, `Bin, ${plural(L.bin.length, "run")}`),
      h("ul", {}, L.bin.map(x => h("li", {}, h("span", {}, x.what), h("button", { type: "button", class: "link", onclick: () => back(x.id) }, "Put back")))),
      h("button", { type: "button", class: "ghost", onclick: e => { const b = e.target; if (b.dataset.sure) return ask("empty").then(took).catch(x => toast(x.message)); b.dataset.sure = 1; b.textContent = "Delete them for good? There's no way back"; } }, "Empty the bin"));
    return box;
  }

  // ---------------------------------------------------------------------------------------- one of them
  async function open(r) {
    try {
      const d = await ask("open", { id: r.id });
      S.results = d.results; S.openRow = null; S.replay = null;
      $("#replay").classList.add("hidden"); $("#replay-empty").classList.remove("hidden"); $("#replay-empty").textContent = "Pick a game from the results to watch it played out, step by step.";
      renderResults(); tab("results"); $("#tab-results").scrollTop = 0; paint();
    } catch (e) { toast(e.message); }
  }
  // Which run the Results tab is showing, when it isn't the one just played.
  function heading(R) {
    if (!R.when) return "";
    const r = (L.runs || []).find(x => x.id === R.run), last = S.run && S.run.results;
    return h("div", { class: "past-of" }, h("div", {}, h("b", {}, R.title || R.deck), h("span", { class: "muted" }, ` ${day(R.when)}${r && r.old ? "" : `, ${R.when.slice(11, 16)}`}`), R.comment ? h("p", {}, R.comment) : null),
      h("div", { class: "do" }, r && r.again ? h("button", { type: "button", onclick: () => setUp(r) }, "Set up again") : null, last && last.run !== R.run ? h("button", { type: "button", class: "ghost", onclick: () => { S.results = last; S.openRow = null; renderResults(); paint(); } }, "Back to the last run") : null, h("button", { type: "button", class: "ghost", onclick: () => tab("past") }, "All past runs")));
  }
  // The same list, swaps and options on the left again, to run as they were or with something changed.
  async function setUp(r) {
    let q;
    try { q = (await ask("open", { id: r.id })).setup; } catch (e) { return toast(e.message); }
    if (!q) return toast("This run didn't keep its options.");
    S.deck.name = q.deck_name || null; $("#deck-text").value = S.deck.text = q.deck || ""; S.deck.check = null;
    S.variants = (q.swaps || []).map(line => line.split(";").map(x => x.split("->")).map(([out, into]) => ({ out: out.trim(), in: (into || "").trim() })).filter(x => x.out || x.in));
    S.games = q.games || S.games; S.policy = q.policy || S.policy; S.realistic = q.realistic !== false; S.turns = q.turns || S.turns; S.styles = { ...(q.styles || {}) };
    $("#turns").value = S.turns; $("#opp-style").value = S.realistic ? "real" : "simple";
    const here = (q.opponents || []).filter(o => S.pools.some(p => p.name === o)), gone = (q.opponents || []).length - here.length;
    S.mode = "pick"; S.ticked = new Set(here); $('input[name="mode"][value="pick"]').checked = true;
    paintGames(); paintStyle(); renderVariants(); renderOpps(); tab("matchups"); await checkDeck(); save();
    toast(`Set up as it was${gone ? `, without ${plural(gone, "deck")} that nobody has played enough lately` : ""}. The opponents' lists are today's.`, true);
  }
  async function remove(r) {
    try {
      const had = new Set(L.bin.map(x => x.id)), d = await ask("delete", { id: r.id }), now = d.bin.find(x => !had.has(x.id));
      took(d);
      if (S.results && S.results.run === r.id) { S.results.run = null; if (S.results.when) { S.results = (S.run && S.run.results) || null; } renderResults(); }
      if (now) Lab.offer(`${r.title || r.deck}, ${day(r.when)}, is in the bin.`, "Put it back", () => back(now.id)); else toast(`${r.deck}, ${day(r.when)}, is in the bin on the Notes page.`, true);
    } catch (e) { toast(e.message); }
  }
  async function back(id) { try { took(await ask("restore", { id })); } catch (e) { toast(e.message); } }
  async function note(R) {
    try { const d = await api("/api/runs/note", { format: R.format, id: R.run }); Lab.offer("The report is with your notes.", "Read it", () => { location.href = `notes.html?format=${encodeURIComponent(R.format)}#${encodeURIComponent(d.note)}`; }); } catch (e) { toast(e.message); }
  }
  return { load, heading, note };
})();
