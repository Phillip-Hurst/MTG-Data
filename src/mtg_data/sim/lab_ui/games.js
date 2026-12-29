"use strict";
// Your games: the Arena matches on file, and the simulator set down in your seat for every turn of them. It loads after app.js and
// uses its tools. A game opens on the Replay tab, as it was played, with what the simulator does from the same cards beside each turn.

const Games = (() => {
  const G = { d: null, fmt: null, deck: "", cards: null, open: null, all: false, asked: 0, error: null, timer: null, link: false };
  const ask = (what, body = {}) => api(`/api/arena/${what}`, { format: G.fmt, ...body });
  const plural = (n, one) => `${N(n)} ${one}${n === 1 ? "" : one.endsWith("match") ? "es" : "s"}`;
  const day = iso => { const t = new Date(iso); return `${t.getDate()} ${t.toLocaleDateString("en-GB", { month: "short" })}${t.getFullYear() === new Date().getFullYear() ? "" : ` ${t.getFullYear()}`}`; };
  const whole = x => `${Math.round(100 * x)}%`;
  const listed = xs => (xs.length > 1 ? `${xs.slice(0, -1).join(", ")} and ${xs[xs.length - 1]}` : xs[0]);

  async function load() {
    const mine = ++G.asked, f = $("#format").value;
    if (!f) return;
    if (G.fmt !== f) Object.assign(G, { fmt: f, d: null, deck: "", cards: null, open: null, all: false, link: false });
    if (!G.d) { G.error = null; paint(); }
    try { const d = await ask("list"); if (mine === G.asked) await took(d); } catch (e) { if (mine === G.asked) { G.error = e.message; paint(); } }
  }
  async function took(d) {
    const had = G.d && G.d.check && G.d.check.when;
    G.d = d; G.error = null;
    if (!d.check) G.cards = null;
    else if (!G.cards || had !== d.check.when) { try { G.cards = await ask("cards", { deck: G.deck }); } catch (e) { G.cards = null; G.error = e.message; } }
    paint();
    if (d.job && d.job.running) watchJob();
  }
  function watchJob() {
    clearTimeout(G.timer);
    G.timer = setTimeout(async () => {
      let job;
      try { ({ job } = await ask("state")); } catch (e) { G.error = e.message; return paint(); }
      if (job && job.running) { if (G.d) G.d.job = job; doing(); return watchJob(); }
      const got = job && job.kind === "get" && !job.error && !job.stopping && job.format === G.fmt;
      await load();
      if (job && (job.said || job.error)) toast(job.error || job.said, !job.error, 9000);
      if (got && G.d && G.d.matches.length && (!G.d.check || G.d.check.old)) play();  // what's new is played at once: that's what it was fetched for
    }, 700);
  }
  const run = async (what, body) => { try { await took(await ask(what, body)); } catch (e) { toast(e.message); } };
  const play = () => run("check", { policy: S.policy });

  // ---------------------------------------------------------------------------------------- the tab
  function paint() {
    const box = $("#tab-games"), top = box.scrollTop, badge = $('.tabs [data-tab="games"]'), d = G.d;
    badge.replaceChildren("Your games", ...(d && d.matches.length ? [h("span", { class: "badge" }, String(d.matches.length))] : []));
    if (!d) return box.replaceChildren(h("div", { class: "empty" }, G.error || "Reading your games…"));
    if (!d.on_arena) return box.replaceChildren(h("div", { class: "empty" }, `Arena doesn't have ${G.fmt}, so there are no games of yours to fetch. Standard and Pioneer have them.`));
    if (!d.matches.length && !(d.job && d.job.running)) return box.replaceChildren(first(d), bin());
    box.replaceChildren(head(d), h("div", { class: "doing", id: "doing" }), h("div", { class: "yours" }, h("section", { class: "apart" }, differ(d)), h("section", { class: "matches" }, matches(d), bin())));
    doing(); box.scrollTop = top; paintCards(box);
  }
  function profileForm(d, cta) {
    const at = h("input", { type: "text", id: "profile", value: d.link || "", placeholder: "https://mtga.untapped.gg/profile/…", "aria-label": "Your untapped.gg profile", spellcheck: "false" });
    return h("form", { class: "profile", onsubmit: e => { e.preventDefault(); G.link = false; run("get", { link: at.value }); } }, at, h("button", { type: "submit", class: "primary" }, cta));
  }
  function first(d) {
    return h("div", { class: "first" }, h("h2", {}, "Your Arena games, beside the simulator's"),
      h("p", {}, "The lab fetches your matches, keeps them with this format, and plays every turn of yours again from the same cards. You get the cards the simulator plays differently from you, and any game to watch."),
      profileForm(d, "Get my games"),
      h("p", { class: "sub" }, "On mtga.untapped.gg, open your profile and copy its address. It asks for this set and the one before, one match a second. Your opponents' names aren't kept."),
      G.error ? h("p", { class: "rough" }, G.error) : null);
  }
  function head(d) {
    const decks = [...new Set(d.matches.map(m => m.deck))].sort(), won = d.matches.filter(m => m.result === "W" && (!G.deck || m.deck === G.deck)).length, those = d.matches.filter(m => !G.deck || m.deck === G.deck), busy = d.job && d.job.running;
    return h("div", { class: "yours-head" }, h("label", {}, "Deck ", h("select", { id: "games-deck", onchange: async e => { G.deck = e.target.value; G.open = null; G.all = false; G.cards = null; await took(G.d); } }, h("option", { value: "" }, "All of them"), decks.map(x => h("option", { value: x, selected: x === G.deck }, x)))),
      h("span", { class: "muted" }, `${plural(those.length, "match")}, ${won}–${those.length - won}, ${those.length > 1 && day(those[those.length - 1].when) !== day(those[0].when) ? `${day(those[those.length - 1].when)} to ` : ""}${those.length ? day(those[0].when) : ""}`),
      h("div", { class: "do" }, h("button", { type: "button", class: "link", onclick: () => { G.link = !G.link; paint(); const p = $("#profile"); if (p) p.focus(); } }, G.link ? "Never mind" : "Change profile"), h("button", { type: "button", id: "games-get", disabled: busy, onclick: () => run("get") }, "Get new matches")),
      G.link ? profileForm(d, "Use this one") : null);
  }
  function doing() {
    const box = $("#doing"), j = G.d && G.d.job;
    if (!box) return;
    if (!j || !j.running) return box.replaceChildren();
    const words = j.kind === "get" ? (j.total ? `Fetching ${Math.min(j.done + 1, j.total)} of ${j.total}. ${j.what}` : j.what || "Asking untapped") : j.total ? `The simulator has played ${N(j.done)} of your ${N(j.total)} turns` : j.what || "Getting ready";
    box.replaceChildren(h("span", {}, `${words}${j.format === G.fmt ? "" : `, for ${j.format}`}`), h("div", { class: "progress" }, h("div", { class: "bar", style: { width: `${j.total ? 100 * j.done / j.total : 0}%` } })),
      h("button", { type: "button", class: "link", disabled: j.stopping, onclick: async () => { try { G.d.job = (await ask("stop")).job; doing(); } catch (e) { toast(e.message); } } }, j.stopping ? "Stopping…" : "Stop"));
  }

  // ---------------------------------------------------------------------------------------- the cards you and it play differently
  function differ(d) {
    const c = G.cards, busy = d.job && d.job.running, again = (text, cls) => h("button", { type: "button", class: cls || "", id: "games-play", disabled: busy, onclick: play }, text), title = h("h2", {}, "Cards the simulator plays differently");
    if (!d.check || !c) return [title, h("p", { class: "sub" }, busy ? "They're listed here when it's done." : G.error || "The simulator hasn't played your turns yet."), busy ? null : again("Play my turns", "primary")];
    const sure = c.rows.filter(r => r.apart), rest = c.rows.filter(r => !r.apart), few = G.all ? rest : rest.slice(0, sure.length ? 6 : 10), other = S.policy !== d.check.policy;
    const out = [title, h("p", { class: "sub" }, `It played ${plural(c.turns, "turn")} of yours ${d.check.tries} times each, from the same cards, as ${styleName(d.check.policy)}. ${c.same === null ? "" : `It cast exactly what you cast ${whole(c.same)} of the time. `}`, d.check.old ? h("b", {}, `${d.check.old} `) : null, busy || !(d.check.old || other) ? null : again(d.check.old ? "Play them again" : `Play them as ${styleName(S.policy)}`, "link"))];
    if (!c.rows.length) return [...out, h("p", { class: "sub" }, "No card has come up 8 times yet. A few more matches and there's something to compare.")];
    out.push(h("div", { class: "between-key", "aria-hidden": "true" }, h("span", {}, h("i", { class: "me" }), "You"), h("span", {}, h("i", { class: "sim" }), "The simulator"), h("span", { class: "muted" }, "How often it's cast on your own turn, when it's in hand with the mana there")),
      sure.length ? h("ul", { class: "between" }, sure.map(row)) : h("p", { class: "sub" }, "None of these differences is bigger than chance could make."));
    if (rest.length) out.push(h("h3", {}, sure.length ? "Could be chance" : "The widest"), h("ul", { class: "between dim" }, few.map(row)));
    if (rest.length > few.length) out.push(h("button", { type: "button", class: "link", onclick: () => { G.all = true; paint(); } }, `Show ${rest.length - few.length} more`));
    out.push(h("p", { class: "foot" }, "A difference is a question. You knew the matchup, and the simulator only knows the rules and the habits it was given. Instants and flash are left out: holding one for their turn is a plan."));
    return out;
  }
  function row(r) {
    const on = G.open === r.card, lo = Math.min(r.you, r.sim), wide = Math.abs(r.you - r.sim);
    return h("li", { class: on ? "on" : "" },
      h("button", { type: "button", class: "line", "aria-expanded": String(on), onclick: () => { G.open = on ? null : r.card; paint(); } },
        artChip(r.card), h("span", { class: "nm" }, h("b", {}, r.card), h("span", { class: "decksub" }, `${plural(r.chances, "chance")} in ${plural(r.games, "game")}${r.ignored ? ". The simulator doesn't play all of this card" : ""}`)),
        h("span", { class: "rail", "aria-hidden": "true" }, h("i", { class: "span", style: { left: whole(lo), width: whole(wide) } }), h("i", { class: "sim", style: { left: whole(r.sim) } }), h("i", { class: "me", style: { left: whole(r.you) } })),
        h("span", { class: "nums" }, h("b", { class: "me" }, whole(r.you)), h("b", { class: "sim" }, whole(r.sim)))),
      on ? turns(r) : null);
  }
  function turns(r) {
    const kinds = [["It cast this and you didn't", t => !t.you && t.sim >= 0.5], ["You cast this and it didn't", t => t.you && t.sim < 0.5]], when = Object.fromEntries(G.d.matches.map(m => [m.id, m.when]));
    const alike = r.turns.filter(t => !kinds.some(([, f]) => f(t))).length;
    return h("div", { class: "turns" }, kinds.map(([name, f]) => { const those = r.turns.filter(f); return those.length ? h("div", {}, h("h4", {}, `${name} (${those.length})`), h("ul", {}, those.slice(0, 8).map(t => h("li", {}, h("button", { type: "button", class: "link", onclick: () => open(t.id, t.game, t.turn) }, `Turn ${t.turn}`), ` against ${short(t.theirs) || "an unknown deck"}, ${day(when[t.id])}`))), those.length > 8 ? h("span", { class: "muted" }, `and ${those.length - 8} more`) : null) : null; }),
      alike ? h("p", { class: "muted" }, `You agree on the other ${alike}.`) : null);
  }

  // ---------------------------------------------------------------------------------------- the matches
  function matches(d) {
    const those = d.matches.filter(m => !G.deck || m.deck === G.deck);
    return [h("h2", {}, "Matches"), h("ul", { class: "mlist" }, those.map(m => h("li", {},
      h("div", {}, h("span", { class: "nm" }, m.deck), h("span", { class: "decksub" }, day(m.when))),
      h("div", { class: "pips" }, m.games.map((g, i) => h("button", { type: "button", class: `pip ${g}`, title: `Watch game ${i + 1}, a ${g === "W" ? "win" : "loss"}`, "aria-label": `Watch game ${i + 1}, a ${g === "W" ? "win" : "loss"}`, onclick: () => open(m.id, i + 1) }, g))),
      h("div", { class: "do" }, h("button", { type: "button", class: "link", onclick: () => note(m.id) }, "Write about it"), h("button", { type: "button", class: "link", onclick: () => remove(m) }, "Delete")))))];
  }
  async function remove(m) {
    try { const d = await ask("delete", { id: m.id }); G.cards = null; await took(d); Lab.offer(`${m.deck}, ${day(m.when)}, is in the bin.`, "Put it back", () => { G.cards = null; run("restore", { id: d.binned }); }); } catch (e) { toast(e.message); }
  }
  async function note(id) {
    try { const d = await ask("note", { id }); location.href = `notes.html?format=${encodeURIComponent(G.fmt)}#${encodeURIComponent(d.note)}`; } catch (e) { toast(e.message); }
  }
  function bin() {
    const b = G.d.bin;
    if (!b.length) return "";
    return h("details", { class: "past-bin", open: G.binOpen, ontoggle: e => { G.binOpen = e.target.open; } }, h("summary", {}, `Bin, ${plural(b.length, "match")}`),
      h("ul", {}, b.map(x => h("li", {}, h("span", {}, x.what), h("button", { type: "button", class: "link", onclick: () => { G.cards = null; run("restore", { id: x.id }); } }, "Put back")))),
      h("button", { type: "button", class: "ghost", onclick: e => { const t = e.target; if (t.dataset.sure) return run("empty"); t.dataset.sure = 1; t.textContent = "Delete them for good? There's no way back"; } }, "Empty the bin"));
  }

  // ---------------------------------------------------------------------------------------- one game on the Replay tab
  async function open(id, n, turn = null) {
    tab("replay"); stopPlay();
    $("#replay-empty").textContent = "Setting up the table…"; $("#replay-empty").classList.remove("hidden"); $("#replay").classList.add("hidden");
    try {
      const d = await ask("open", { id, game: n });
      d.fmt = G.fmt;
      S.replay = asReplay(d); want(S.replay.evs);
      const t = turn && d.turns.find(x => x.turn === turn);
      S.step = t ? main(d, t) : 0;
      renderReplay();
      const it = t && $$(".log li.beside").find(li => li.dataset.turn === String(t.turn));
      if (it) it.scrollIntoView({ block: "center" });  // the turn asked for, with both ways of playing it in view
    } catch (e) { $("#replay-empty").textContent = e.message; }
  }
  // The step a turn's choices are made from: after its draw, before the first play.
  function main(d, t) { let i = t.at; while (d.events[i + 1] && d.events[i + 1].kind === "draw") i++; return i; }
  const asReplay = d => ({ real: d, evs: d.events, oppName: short(d.theirs || "a deck nobody has on file"), res: d.result || "O", policy: "aggro", events: d.events });
  function want(evs) {
    const names = new Set();
    for (const e of evs) if (e.state) for (const P of [e.state.us, e.state.them]) for (const c of [...P.board, ...P.hand, ...P.lands, ...P.graveyard, ...P.exile]) if (c.name) names.add(c.name);
    Cards.want([...names]);
  }
  function top(R) {
    const d = R.real, sim = R.sim, m = d.match;
    if (sim) return h("div", { class: "rp-head real" }, h("span", { class: "result-pill SIM" }, "SIMULATOR"), h("span", { class: "title" }, `Your turn ${sim.turn}, played by the simulator`),
      h("span", { class: "meta" }, `It did this in ${sim.times} of ${d.tries} tries`, sim.missing.length ? `. The simulator doesn't know ${listed(sim.missing)}, so ${sim.missing.length > 1 ? "they aren't" : "it isn't"} on the table` : ""),
      h("div", { class: "pick" }, h("button", { type: "button", class: "primary", onclick: () => back(R) }, "Back to your turn")));
    return h("div", { class: "rp-head real" }, h("span", { class: `result-pill ${R.res}` }, R.res === "W" ? "WIN" : R.res === "L" ? "LOSS" : "NOT FINISHED"), h("span", { class: "title" }, `vs ${R.oppName}`),
      h("span", { class: "meta" }, `${m.deck}, ${day(m.when)}, game ${d.game} of ${d.games}, you're on the ${d.first === "us" ? "play" : "draw"}`),
      h("div", { class: "pick" }, h("button", { type: "button", onclick: () => note(m.id) }, "Write about it"), h("button", { type: "button", title: "Previous game", "aria-label": "Previous game", disabled: d.game < 2, onclick: () => open(m.id, d.game - 1) }, "‹"), h("button", { type: "button", title: "Next game", "aria-label": "Next game", disabled: d.game >= d.games, onclick: () => open(m.id, d.game + 1) }, "›"), h("button", { type: "button", onclick: () => tab("games") }, "All your games")));
  }
  // What goes in the log under event i: when it's the last of a turn of yours, what the simulator does with the same turn.
  function beside(R, i) {
    const d = R.real, next = d.events[i + 1];
    if (R.sim || next && next.kind !== "turn" && next.kind !== "end") return null;
    const t = [...d.turns].reverse().find(x => x.at <= i);
    if (!t || !t.sim || !t.sim.length || d.events.slice(t.at + 1, i + 1).some(e => e.kind === "turn")) return null;
    const mine = [...new Set(t.cast)].sort().join("|"), [cast, times] = t.sim[0], same = cast.join("|") === mine;
    return h("li", { class: `beside${same ? " same" : ""}`, "data-turn": t.turn }, same ? h("span", {}, `The simulator casts the same, ${times} of ${d.tries}`) : [h("span", { class: "it" }, "The simulator"),
      ...t.sim.slice(0, 2).map(([c, n, seed]) => h("div", {}, h("b", {}, c.length ? listed(c) : "Casts nothing"), h("span", { class: "muted" }, ` ${n} of ${d.tries} `), h("button", { type: "button", class: "link", onclick: e => { e.stopPropagation(); watch(R, t, n, seed); } }, "Watch")))]);
  }
  async function watch(R, t, times, seed) {
    const d = R.real;
    try {
      const got = await ask("watch", { id: d.match.id, game: d.game, turn: t.turn, seed });
      const evs = got.events.map((e, i) => (i ? { kind: e.kind || "act", who: e.who, text: e.text, state: e.state } : { kind: "turn", who: "us", text: `Your turn ${t.turn}, from the same cards`, state: e.state }));
      stopPlay(); want(evs);
      S.replay = { ...R, evs, sim: { turn: t.turn, times, missing: got.missing, back: R, step: main(d, t) } }; S.step = 0;
      renderReplay();
    } catch (e) { toast(e.message); }
  }
  function back(R) { stopPlay(); S.replay = R.sim.back; S.step = R.sim.step; renderReplay(); }
  return { load, top, beside };
})();
