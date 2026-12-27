"use strict";
// The Rotation tab: what the next one takes from your list, from each deck and from the format, and what stays to do each job.
// analyze/rotation.py counts it. Nothing here forecasts: docs/rotation.md has the three ways that were tried and failed.
// Loaded before format.js, whose helpers it uses. It asks when the tab is opened, not with the page: it reads every card's printings.

const Rotation = (() => {
  const T = { d: null, fmt: null, stamp: null, asked: 0, open: null, all: false, find: "" };
  const box = () => $("#tab-rotation");
  const date = iso => { const t = new Date(`${iso}T12:00`); return `${t.getDate()} ${t.toLocaleDateString("en-GB", { month: "long" })}`; };
  const copies = n => (n % 1 ? n.toFixed(1) : String(n));
  const JOBS = { "Stops enters triggers": "Stop enters triggers", "Kills any creature, 2 mana or less": "Kill any creature, 2 mana or less", "Counters any spell, 3 mana or less": "Counter any spell, 3 mana or less", "Counters big spells and nothing else": "Counter big spells only", "Sweeps the board": "Sweep the board", "Makes your spells uncounterable": "Make your spells uncounterable", "Stops lifegain": "Stop lifegain", "Punishes nonbasic lands": "Punish nonbasic lands" };

  // The numbers on the page changed, or the format did: ask again if the tab's on screen, else when it's next opened.
  function fresh() {
    const has = (S.info.rotates || []).includes(S.view.format), button = $('.tabs [data-tab="rotation"]');
    button.classList.toggle("hidden", !has);
    if (!has && button.classList.contains("on")) tab("prep");
    if (T.fmt !== S.view.format) Object.assign(T, { d: null, open: null, all: false, find: "" });
    T.fmt = S.view.format; T.stamp = null;
    if (has && button.classList.contains("on")) show();
  }
  async function show() {
    if (!S.view || !(S.info.rotates || []).includes(S.view.format)) return;
    const key = `${S.view.stamp}|${PREP.data ? JSON.stringify([PREP.data.deck, PREP.data.list && PREP.data.list.text]) : ""}`, mine = ++T.asked;
    if (T.d && T.stamp === key) return;
    if (!T.d) box().replaceChildren(h("div", { class: "empty" }, "Reading every card's printings…"));
    try { const d = await api("/api/rotation", { format: S.view.format }); if (mine !== T.asked) return; T.d = d; T.stamp = key; paint(); }
    catch (e) { if (mine === T.asked) box().replaceChildren(h("div", { class: "empty" }, e.message)); }
  }

  function paint() {
    const v = T.d, t = v.turn, days = Math.ceil((new Date(`${t.tabletop}T00:00`) - Date.now()) / 864e5);
    box().replaceChildren(h("div", { class: "rot" },
      h("header", {}, h("h2", {}, days > 0 ? `${count(days, "days")} to rotation` : "Rotation has happened"),
        h("p", {}, `${t.name} comes in on ${date(t.tabletop)} on paper and ${date(t.arena)} on Arena. ${and(v.sets)} leave, and take ${N(v.leaving)} of the ${N(v.legal)} legal cards, or ${Math.round(v.field)}% of the nonbasic cards in maindecks now.`),
        h("p", { class: "muted" }, `Counted from ${N(v.lists)} lists by ${N(v.pilots)} players, ${date(v.oldest)} to ${date(v.newest)}. Each player counts once, however many lists they posted.`)),
      yours(v), decks(v), cards(v), h("div", { class: "pairs" }, jobs(v), mana(v)),
      h("p", { class: "foot" }, "This counts what leaves. It doesn't say which decks survive or which cards will rise: three ways of telling were tried on the last five rotations, and all three failed. The jobs are read from rules text by pattern, so check a card before you build on it.")));
  }

  // ---------------------------------------------------------------------------------------- your list
  function yours(v) {
    const o = v.own, name = v.deck, avg = name && v.decks.find(d => d.name === name);
    const go = words => h("button", { type: "button", class: "link", onclick: () => tab("prep") }, words);
    if (!o) return h("section", {}, h("h3", {}, "Your list"), h("p", { class: "muted" }, avg ? `The average ${name} loses ${copies(avg.spells)} spells and ${copies(avg.lands)} lands. ` : "", go("Paste your list on Prep"), " and it's counted here card by card."));
    const main = o.rows.filter(r => r.board === "main"), side = o.rows.filter(r => r.board === "side"), lose = [[o.spells, "spells"], [o.lands, "lands"]].filter(([n]) => n).map(([n, w]) => count(n, w));
    const pile = rows => h("ul", { class: "going" }, rows.map(r => h("li", {}, h("span", { class: "n" }, r.n), cardRef(r.card), r.instead.length ? h("span", { class: "stay" }, "Stays: ", r.instead.map((c, i) => [i ? ", " : "", cardRef(c)]).flat()) : null)));
    return h("section", {}, h("h3", {}, "Your list"), h("p", { class: "big" }, lose.length || o.side ? [`${name || "It"} loses `, h("b", {}, lose.length ? and(lose) : "nothing"), ` of its ${o.size} cards`, o.side ? [", and ", h("b", {}, count(o.side, "sideboard cards"))] : null, "."].flat() : `${name || "It"} loses nothing.`),
      h("div", { class: "two" }, main.length ? h("div", {}, h("h4", {}, "Maindeck"), pile(main)) : null, side.length ? h("div", {}, h("h4", {}, "Sideboard"), pile(side)) : null),
      Object.keys(o.wrong).length ? h("p", { class: "muted" }, `Can't be played now, whatever leaves: ${Object.entries(o.wrong).map(([c, why]) => `${c} (${why})`).join(", ")}.`) : null,
      h("p", { class: "muted" }, "This is the list on your Prep tab. ", go("Change it there"), "."));
  }

  // ---------------------------------------------------------------------------------------- every deck, as cards out of its 60
  function decks(v) {
    const those = v.decks.filter(d => d.ranked), few = v.decks.filter(d => !d.ranked && d.lists >= 10), most = Math.max(...those.map(d => d.spells + d.lands), 1);
    const row = d => {
      const on = T.open === d.name, core = d.gone.filter(g => !g.land && g.main >= 0.5 && g.plays >= 50).sort((a, b) => b.main - a.main);
      return h("li", { class: `${on ? "on" : ""}${d.name === v.deck ? " mine" : ""}` }, h("button", { type: "button", class: "line", "aria-expanded": String(on), onclick: () => { T.open = on ? null : d.name; again(); } },
        h("span", { class: "nm" }, d.name), h("span", { class: "stack" }, h("i", { class: "sp", style: { width: `${100 * d.spells / most}%` } }), h("i", { class: "la", style: { width: `${100 * d.lands / most}%` } }), h("b", {}, copies(d.spells)), h("span", {}, `+ ${copies(d.lands)} lands`)),
        h("span", { class: "what" }, core.length ? core.slice(0, 3).map(g => `${Math.round(g.main)} ${short(g.card)}`).join(", ") : "No playset of a spell")),
        on ? h("div", { class: "gone" }, h("p", { class: "muted" }, `${count(d.lists, "lists")} by ${count(d.pilots, "players")}. Most lose ${d.low} to ${d.high} spells, and the sideboard loses ${copies(d.side)}.`), h("ul", {}, d.gone.filter(g => g.plays >= 25).map(g => h("li", {}, h("span", { class: "n" }, copies(g.copies)), cardRef(g.card), h("span", { class: "muted" }, ` ${g.plays}% play it${g.main ? "" : ", in the sideboard"}`)))), h("button", { type: "button", class: "link", onclick: () => openDeck(d.name) }, `More about ${d.name}`)) : null);
    };
    const list = () => h("ul", { class: "losses", id: "rot-decks" }, those.map(row)), again = () => $("#rot-decks").replaceWith(list());
    return h("section", {}, h("h3", {}, "What each deck loses"), h("p", { class: "key" }, h("i", { class: "sp" }), "Spells ", h("i", { class: "la" }), "Lands ", h("span", { class: "muted" }, "Copies in an average maindeck. A deck needs 10 players to be here.")), list(),
      few.length ? h("p", { class: "muted" }, `On fewer than 10 players: ${few.map(d => `${d.name} loses ${copies(d.spells)} spells (${count(d.pilots, "players")})`).join(", ")}.`) : null);
  }

  // ---------------------------------------------------------------------------------------- the cards
  function cards(v) {
    const body = h("tbody"), more = h("p", { class: "foot" });
    const redo = () => {
      const want = T.find.trim().toLowerCase(), hit = v.cards.filter(c => (want ? c.card.toLowerCase().includes(want) : c.seen)), rows = T.all || want ? hit.slice(0, 150) : hit.slice(0, 20);
      body.replaceChildren(...rows.map(c => h("tr", {}, h("td", {}, cardRef(c.card)), h("td", { class: "num" }, P(c.play, 0)), h("td", { class: "num" }, c.main ? P(c.main, 0) : ""), h("td", { class: "num" }, c.side ? P(c.side, 0) : ""), h("td", { class: "num" }, P(c.now, 0)), h("td", {}, (v.instead[c.card] || []).map((x, i) => [i ? ", " : "", cardRef(x)]).flat()), h("td", { class: "muted" }, c.decks.slice(0, 2).map(short).join(", ")))));
      more.replaceChildren(!rows.length ? "No leaving card like that is being played." : hit.length > rows.length ? h("button", { type: "button", class: "link", onclick: () => { T.all = true; redo(); } }, `Show all ${hit.length} in 1% of lists or more`) : "");
    };
    redo();
    return h("section", {}, h("div", { class: "row" }, h("h3", {}, "The cards that leave"), h("input", { type: "search", placeholder: "Find a leaving card", value: T.find, "aria-label": "Find a leaving card", oninput: e => { T.find = e.target.value; redo(); } })),
      h("table", { class: "fmt-t still" }, h("thead", {}, h("tr", {}, h("th", {}, "Card"), h("th", { class: "num" }, "Players"), h("th", { class: "num" }, "Main"), h("th", { class: "num" }, "Side"), h("th", { class: "num" }, "Last 2 weeks"), h("th", {}, "Stays, and does the same job"), h("th", {}, "Most in"))), body), more);
  }

  // ---------------------------------------------------------------------------------------- jobs and mana
  const part = (n, label, stays) => h("li", {}, h("div", {}, h("b", {}, label), h("span", { class: "pc" }, `${n}% leaves`)), h("span", { class: "meter" }, h("i", { style: { width: `${n}%` } })), h("span", { class: "muted" }, stays));
  function jobs(v) {
    return h("section", {}, h("h3", {}, "What stays to do the job"), h("ul", { class: "meters" }, v.jobs.filter(j => j.leaving !== null).sort((a, b) => b.leaving - a.leaving).map(j => part(j.leaving, JOBS[j.job] || j.job, j.left.length ? [j.left.slice(0, 3).map((c, i) => [i ? ", " : "", cardRef(c)])].flat(2) : j.unplayed.length ? `Nobody plays them yet: ${j.unplayed.slice(0, 3).join(", ")}` : "Nothing that stays does this"))));
  }
  const PIPS = { W: "White", U: "Blue", B: "Black", R: "Red", G: "Green" };
  function mana(v) {
    return h("section", {}, h("h3", {}, "Two-color lands"), h("ul", { class: "meters" }, v.mana.filter(m => m.leaving !== null).map(m => part(m.leaving, `${PIPS[m.pair[0]]}-${PIPS[m.pair[1]].toLowerCase()}`, [m.left.slice(0, 3).map((c, i) => [i ? ", " : "", cardRef(c)])].flat(2)))));
  }
  const csv = () => T.d && { cards: [["Card", "Sets", "Players %", "Main %", "Side %", "Last 2 weeks %", "Stays and does the job", "Most in"], ...T.d.cards.map(c => [c.card, c.sets.join(" "), c.play, c.main, c.side, c.now, (T.d.instead[c.card] || []).join("; "), c.decks.join("; ")])],
    decks: [["Deck", "Lists", "Players", "Spells", "Lands", "Sideboard", "Fewest spells", "Most spells"], ...T.d.decks.map(d => [d.name, d.lists, d.pilots, d.spells, d.lands, d.side, d.low, d.high])] };
  return { fresh, show, csv };
})();
