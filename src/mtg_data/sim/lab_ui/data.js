"use strict";
// The header both pages share: the format menu, with every format you could add in it, and the state of your data, with the
// button that updates it. And the sheet behind that button: how a run is going, what's on file day by day, and what's tracked.
// It asks lab_data.py for everything. A page says what to do with a change by handing over a few functions: see Lab.start.

const Lab = (() => {
  const $ = (q, el = document) => el.querySelector(q);
  function h(tag, attrs = {}, ...kids) {
    const el = document.createElement(tag);
    for (const [k, v] of Object.entries(attrs || {})) {
      if (v === null || v === undefined || v === false) continue;
      if (k === "class") el.className = v;
      else if (k === "style") Object.assign(el.style, v);
      else if (k.startsWith("on")) el.addEventListener(k.slice(2), v);
      else el.setAttribute(k, v === true ? "" : v);
    }
    for (const kid of kids.flat(3)) if (kid !== null && kid !== undefined && kid !== false) el.append(kid instanceof Node ? kid : String(kid));
    return el;
  }
  function s(tag, attrs, ...kids) {
    const el = document.createElementNS("http://www.w3.org/2000/svg", tag);
    for (const [k, v] of Object.entries(attrs || {})) if (v !== null && v !== undefined) el.setAttribute(k, v);
    el.append(...kids.flat());
    return el;
  }
  // A word about something that was done, with the way back from it.
  function offer(text, label, go) {
    const t = $("#toast"), done = () => t.classList.add("hidden");
    t.className = "toast ok with";
    t.replaceChildren(h("span", {}, text), h("button", { type: "button", class: "link", onclick: () => { done(); go(); } }, label), h("button", { type: "button", class: "shut", "aria-label": "Close", onclick: done }, icon(ICONS.close, 13)));
    clearTimeout(offer.timer); offer.timer = setTimeout(done, 12000);
  }
  const N = n => Number(n).toLocaleString("en-US");
  const and = xs => (xs.length > 1 ? `${xs.slice(0, -1).join(", ")} and ${xs[xs.length - 1]}` : xs[0] || "");
  const icon = (d, size = 16) => s("svg", { viewBox: "0 0 16 16", width: size, height: size, "aria-hidden": "true", class: "ico" }, s("path", { d, fill: "none", stroke: "currentColor", "stroke-width": 1.6, "stroke-linecap": "round", "stroke-linejoin": "round" }));
  const ICONS = { pen: "M3 13l.8-3.2 7-7 2.4 2.4-7 7L3 13zM9.4 4.2l2.4 2.4", bin: "M3 4.5h10M6.5 4.5V3h3v1.5M4.5 4.5l.6 8.5h5.8l.6-8.5", back: "M9.5 3.5 5 8l4.5 4.5", find: "M7 11.5a4.5 4.5 0 1 0 0-9 4.5 4.5 0 0 0 0 9zM10.3 10.3 14 14", undo: "M6 3 3 6l3 3M3 6h6.5a3.5 3.5 0 0 1 0 7H6", out: "M9.5 3h3.5v3.5M13 3 7.5 8.5M11.5 9.5V13H3V4.5h3.5", chevron: "M4 6.5 8 10.5 12 6.5", check: "M3.5 8.5 6.5 11.5 12.5 4.5", plus: "M8 3.5v9M3.5 8h9", close: "M4 4l8 8M12 4l-8 8", again: "M13 8a5 5 0 1 1-1.6-3.7M13 2.5v2.6h-2.6", look: "M8 4v5M8 11.8v.1", skip: "M4 8h8" };

  const D = { data: null, days: {}, hooks: null, timer: null, open: false, menu: false, adding: null, asking: null, log: null, was: null, error: null, tried: false, list: false, back: null, made: {}, shown: {} };

  async function api(path, body) {
    let r;
    try { r = await fetch(path, body === undefined ? {} : { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body) }); }
    catch (e) { throw new Error("The lab server has stopped. Start Matchup Lab again, then reload this page."); }
    const got = await r.json().catch(() => null);
    if (!r.ok) throw new Error((got && got.error) || `${r.status} ${r.statusText}`);
    return got;
  }

  // ---------------------------------------------------------------------------------------- times, in words
  const at = iso => iso.slice(11, 16);
  const DAY = 864e5, midnight = d => new Date(d.getFullYear(), d.getMonth(), d.getDate()).getTime();
  function when(iso) {
    const t = new Date(iso), ago = Math.round((midnight(new Date()) - midnight(t)) / DAY);
    return ago <= 0 ? `today at ${at(iso)}` : ago === 1 ? `yesterday at ${at(iso)}` : ago < 7 ? `${ago} days ago` : `on ${dayName(iso.slice(0, 10))}`;
  }
  const MONTHS = ["January", "February", "March", "April", "May", "June", "July", "August", "September", "October", "November", "December"];
  const dayName = (d, short = false) => `${+d.slice(8, 10)} ${short ? MONTHS[+d.slice(5, 7) - 1].slice(0, 3) : MONTHS[+d.slice(5, 7) - 1]}`;
  const weekday = d => ["Sun", "Mon", "Tue", "Wed", "Thu", "Fri", "Sat"][new Date(`${d}T12:00`).getDay()];
  const long = sec => (sec < 60 ? `${Math.max(1, Math.round(sec))} s` : sec < 3600 ? `${Math.round(sec / 60)} min` : `${Math.floor(sec / 3600)} h ${Math.round(sec % 3600 / 60)} min`);

  // ---------------------------------------------------------------------------------------- what the data's like
  const format = name => (D.data ? D.data.formats.find(f => f.name === name) : null);
  const running = () => !!(D.data && D.data.run && D.data.run.live);
  const steps = (run, fmt) => run.steps.filter(x => !fmt || x.format === fmt);
  const busy = f => running() && steps(D.data.run, f).some(x => ["waiting", "running"].includes(x.state));
  // good: came lately and whole. look: something's missing, or it's a few days old. bad: a source failed, or it's too old to quote.
  function health(f) {
    if (!f || f.hours === null) return "none";
    if (f.sources.some(x => !x.ok) || f.hours > 14 * 24) return "bad";
    return f.hours > 4 * 24 || f.sources.some(x => x.gap) ? "look" : "good";
  }
  const progress = run => {
    const all = run.steps.filter(x => !x.maybe), over = all.filter(x => !["waiting", "running"].includes(x.state)), now = all.find(x => x.state === "running");
    const timed = all.every(x => x.usual), w = x => (timed ? x.usual : 1), tot = all.reduce((a, x) => a + w(x), 0) || 1;  // by the clock when every step's been timed before, else by the step
    const spent = now && timed ? Math.min(0.9, (Date.now() - new Date(now.started)) / 1000 / w(now)) * w(now) : 0;
    return { of: all.length, n: Math.min(all.length, over.length + 1), done: over.length, part: Math.min(1, (over.reduce((a, x) => a + w(x), 0) + spent) / tot), now };
  };

  // ---------------------------------------------------------------------------------------- asking
  async function look() {
    clearTimeout(D.timer);
    try { take(await api("/api/data")); D.error = null; }
    catch (e) { D.error = e.message; paint(); }
    clearTimeout(D.timer);
    D.timer = setTimeout(look, running() || D.data && D.data.next.length ? 1500 : 45000);
  }
  function take(d) {
    const before = D.data;
    D.data = d;
    if (D.log !== null && running()) readLog();
    for (const f of d.formats) {
      const was = before && before.formats.find(x => x.name === f.name), then = before && before.run && before.run.live && steps(before.run, f.name).some(x => ["waiting", "running"].includes(x.state));
      const over = then && !busy(f.name), ready = was && was.new && !f.new;
      if (over || ready) finished(f, ready && !over);
    }
    const names = x => JSON.stringify(x.formats.map(f => [f.name, f.new]));
    if (before && names(before) !== names(d)) D.hooks.formats();
    if (!D.tried) {
      D.tried = true;
      if (d.auto && d.due.length && !running()) act("/api/data/update", { due: true });
      if (!d.formats.length) { D.list = true; openSheet(); }
    }
    paint();
  }
  // A format's done, or it has enough to open on: what's new on the strip grows into place, and the page behind reads it again.
  async function finished(f, partly) {
    const old = D.days[f.name];
    delete D.days[f.name];
    if (D.open) await loadDays(f.name, old);
    if (partly) say(`${f.name} has enough to open now. The rest is still coming.`, true);
    else D.hooks.fresh(f.name);
  }
  async function act(path, body, done) {
    try { D.asking = null; take(await api(path, body)); if (done) done(); }
    catch (e) { say(e.message); paint(); }
    clearTimeout(D.timer); D.timer = setTimeout(look, 900);
  }
  const update = formats => act("/api/data/update", formats ? { formats } : {});
  function say(text, ok) { D.hooks.say(text, ok); }

  async function loadDays(name, old = null) {
    if (D.days[name]) return;
    D.days[name] = { loading: true };
    try { D.days[name] = await api("/api/data/days", { format: name }); if (old && old.days) D.days[name].old = Object.fromEntries(old.days.map(x => [x[0], x[1] + x[2]])); }
    catch (e) { D.days[name] = { error: e.message }; }
    paint();
  }
  async function readLog() {
    try { D.log = (await api("/api/data/log")).lines; } catch (e) { D.log = [e.message]; }
    const box = D.pre;
    if (box) { const end = box.scrollHeight - box.scrollTop - box.clientHeight < 40; box.textContent = D.log.join("\n"); if (end) box.scrollTop = box.scrollHeight; }
  }

  // ---------------------------------------------------------------------------------------- the header
  function control() {
    const box = $("#data-control"), f = format(D.hooks.format()), run = D.data && D.data.run;
    if (!D.data) return box.replaceChildren(D.error ? h("span", { class: "state bad" }, "No answer") : "");
    const toggle = { type: "button", id: "data-open", "aria-haspopup": "dialog", "aria-expanded": String(D.open), onclick: () => (D.open ? closeSheet() : openSheet()) };
    if (running()) {
      const p = progress(run), who = run.here ? "" : ` on ${run.host}`;
      return keep(box, h("button", { ...toggle, class: "going" }, ring(p.part),
        h("span", { class: "doing" }, h("b", {}, p.now ? `Updating ${p.now.format}` : "Starting the update"), h("span", {}, p.of ? `Step ${p.n} of ${p.of}${run.left ? `, about ${long(run.left)} left` : ""}${who}` : "Reading the list of formats"))));
    }
    const text = !f ? "No data yet" : f.new ? `${f.name} is empty` : f.hours === null ? "Never updated" : `Updated ${when(f.ran)}`;
    keep(box, h("button", { ...toggle, class: "state" }, h("i", { class: `dot ${health(f)}` }), h("span", {}, text)),
      h("button", { type: "button", class: "update", id: "data-update", disabled: !D.data.formats.some(x => !x.paused), title: "Read every source again, for every format you track", onclick: () => { update(); openSheet(); } }, icon(ICONS.again), "Update data"));
  }
  function ring(part, size = 26) {
    const r = size / 2 - 2.5, c = 2 * Math.PI * r, mid = size / 2;
    return s("svg", { width: size, height: size, viewBox: `0 0 ${size} ${size}`, class: "ring", role: "img", "aria-label": `${Math.round(100 * part)}% done` },
      s("circle", { cx: mid, cy: mid, r, class: "all" }), s("circle", { cx: mid, cy: mid, r, class: "part", "stroke-dasharray": `${(c * part).toFixed(1)} ${c.toFixed(1)}`, transform: `rotate(-90 ${mid} ${mid})` }));
  }
  // Draw again without taking the keyboard away from whatever it was on.
  function keep(box, ...kids) {
    const had = box.contains(document.activeElement) ? document.activeElement.id : null;
    box.replaceChildren(...kids.flat(3).filter(Boolean));
    if (had && $(`#${had}`)) $(`#${had}`).focus({ preventScroll: true });
  }

  // ---------------------------------------------------------------------------------------- the format menu
  function picker() {
    const box = $("#pick"), name = D.hooks.format();
    const open = h("button", { type: "button", id: "pick-open", class: "pick-open", "aria-haspopup": "true", "aria-expanded": String(D.menu), onclick: () => (D.menu ? closeMenu() : openMenu()) },
      h("span", {}, name || "Pick a format"), icon(ICONS.chevron));
    keep(box, open, D.menu && D.data ? menu(name) : null);
  }
  function menu(name) {
    const d = D.data, rows = d.formats.map((f, i) => {
      const on = f.name === name, step = busy(f.name) ? steps(d.run, f.name).find(x => x.state === "running") : null;
      const note = step ? step.what : busy(f.name) || d.next.includes(f.name) ? "Waiting its turn" : f.new ? "Empty" : f.paused ? "Paused" : f.hours === null ? "" : when(f.ran);
      return h("button", { type: "button", class: `row${on ? " on" : ""}`, id: `pick-${i}`, "aria-current": on ? "true" : null, disabled: f.new && !on, onclick: () => { closeMenu(); if (!on) D.hooks.pick(f.name); } },
        h("span", { class: "tick" }, on ? icon(ICONS.check) : null), h("span", { class: "nm" }, f.name), h("span", { class: "nt" }, note, step || busy(f.name) ? h("i", { class: "dot busy" }) : h("i", { class: `dot ${health(f)}` })));
    });
    return h("div", { class: "menu", id: "menu", role: "group", "aria-label": "Formats" }, rows,
      d.available.length ? [h("div", { class: "part" }, "Add a format"), adder("menu")] : h("p", { class: "all" }, "Every format there are results for is on your list."));
  }
  const YEARS = [1993, new Date().getFullYear() + 1];
  // Each format you could add, with the stretch of Magic's history it's played with.
  function adder(where) {
    const d = D.data, w = 118, x = y => (y - YEARS[0]) / (YEARS[1] - YEARS[0]) * w;
    return h("div", { class: "adder" }, d.available.map((f, i) => {
      const from = f.since || YEARS[1] - 3, open = D.adding === f.name, id = `add-${where}-${i}`;
      const bar = s("svg", { width: w, height: 8, viewBox: `0 0 ${w} 8`, "aria-hidden": "true" }, s("rect", { x: 0, y: 3, width: w, height: 2, rx: 1, class: "all" }), s("rect", { x: x(from), y: 1, width: w - x(from), height: 6, rx: 2, class: "has" }));
      return h("div", { class: `can${open ? " open" : ""}` },
        h("button", { type: "button", class: "row", id, "aria-expanded": String(open), onclick: () => { D.adding = open ? null : f.name; paint(); } }, h("span", { class: "tick" }, icon(ICONS.plus)), h("span", { class: "nm" }, f.name), bar,
          h("span", { class: "nt" }, f.since ? `${f.since} on` : "Last 3 years")),
        open ? h("div", { class: "about" }, about(f).map(t => h("p", {}, t)), h("div", { class: "acts" }, h("button", { type: "button", class: "primary", id: `${id}-go`, onclick: () => add(f.name) }, f.back ? `Put ${f.name} back` : `Add ${f.name}`))) : null);
    }));
  }
  function about(f) {
    if (f.back) return ["It was on your list before. Its files are still here, and it picks up from them."];
    const out = [`The first fill reads ${f.name === "Duel Commander" ? "duelcommander.org, Scryfall, mtgtop8 and mtgo.com" : "Scryfall, mtgtop8, mtgo.com and melee.gg"} and can take half an hour. You can open ${f.name} as soon as the first lists are in.`];
    if (!["Standard", "Duel Commander"].includes(f.name)) out.push("The Format page works for every format, and says when a deck's name is a guess. The simulator plays 96% of Standard's cards as written and about 60% of Modern's, so hold its numbers here loosely.");
    return out;
  }
  function add(name) {
    const queued = running();
    act("/api/data/formats", { add: name }, () => { D.adding = null; D.list = false; closeMenu(); openSheet(); if (queued) say(`${name} is on your list. It's filled when this update is done.`, true); });
  }
  function openMenu() { D.menu = true; paint(); const on = $("#menu .row.on") || $("#menu .row"); if (on) on.focus({ preventScroll: true }); }
  function closeMenu(focus = true) { if (!D.menu) return; D.menu = false; D.adding = null; paint(); if (focus) $("#pick-open").focus({ preventScroll: true }); }

  // ---------------------------------------------------------------------------------------- the sheet
  function openSheet() {
    if (!D.open) D.back = document.activeElement;
    D.open = true; D.menu = false;
    document.body.classList.add("sheet-open");
    $("#sheet").classList.remove("shut"); $("#sheet").inert = false;
    paint();
    for (const f of D.data ? D.data.formats : []) if (!f.new) { loadDays(f.name); loadMade(f.name); }
    $("#sheet-close").focus({ preventScroll: true });
  }
  function closeSheet() {
    if (!D.open) return;
    D.open = false; D.asking = null; D.log = null; $("#tip").classList.add("hidden");
    document.body.classList.remove("sheet-open");
    $("#sheet").classList.add("shut"); $("#sheet").inert = true;
    paint();
    const to = D.back && D.back.isConnected && D.back !== document.body ? D.back : $("#data-open");
    if (to) to.focus({ preventScroll: true });
  }

  function verdict() {
    const d = D.data, fs = d.formats.filter(f => !f.paused && !f.new);
    if (!d.formats.length) return "Pick a format to start with. Its results are read from the sites that publish them and kept on this computer.";
    if (running()) return d.run.here ? "You can close this and keep working. Each page keeps the numbers it had, and changes once when its format is done." : `${d.run.host} is updating the files you share. This page changes when it's done.`;
    if (!fs.length) return "Nothing's on file yet.";
    const failed = fs.flatMap(f => f.sources.filter(x => !x.ok).map(x => `${x.name} for ${f.name}`)), gaps = fs.flatMap(f => f.sources.filter(x => x.gap).map(x => `${f.name}: ${x.gap}`));
    const old = fs.reduce((a, b) => (b.hours > a.hours ? b : a));
    if (failed.length) return `The last read of ${and(failed)} failed. Update to try again.`;
    if (old.hours > 7 * 24) return `${old.name} was last read ${Math.round(old.hours / 24)} days ago. mtgtop8 only lists its newest 20 events, so some may have dropped off since.`;
    if (gaps.length) return `Last read ${when(old.ran)}. ${gaps.map(g => `${g}.`).join(" ")} Pages like that often load an hour later.`;
    return `Everything came, ${fs.length > 1 ? "for every format, " : ""}${when(old.ran)}.`;
  }

  function sheet() {
    const box = $("#sheet-body"), d = D.data;
    if (!D.open || !d) return;
    const top = box.scrollTop, tracked = d.formats.filter(f => !f.paused).length;
    keep(box,
      h("p", { class: "verdict-line", "aria-live": "polite" }, verdict()),
      d.trouble && !running() ? h("p", { class: "trouble" }, d.trouble) : null,
      d.run && (running() || recent(d.run)) ? runBlock(d.run) : null,
      !running() && d.formats.length ? h("div", { class: "go" }, h("button", { type: "button", class: "primary", id: "all-update", disabled: !tracked, onclick: () => update() }, icon(ICONS.again), tracked > 1 ? `Update ${tracked === 2 ? "both" : `all ${tracked}`} formats` : "Update now"),
        h("span", { class: "muted" }, needs(d))) : null,
      d.formats.length ? h("section", { class: "shelf" }, h("div", { class: "title" }, h("h3", {}, "On file, day by day"), h("span", { class: "key" }, h("i", { class: "mtgo" }), "MTGO lists", h("i", { class: "paper" }), "Paper lists")), d.formats.map(shelf)) : null,
      madeBy(d),
      d.available.length ? h("section", { class: "more-formats" }, !d.formats.length ? null : h("button", { type: "button", class: "opener", id: "list-open", "aria-expanded": String(D.list), onclick: () => { D.list = !D.list; D.adding = null; paint(); } }, icon(ICONS.plus), "Add a format"), D.list ? adder("sheet") : null) : null,
      d.formats.length ? auto(d) : null,
      h("p", { class: "where" }, "Kept in ", h("span", { class: "path" }, d.folder)));
    box.scrollTop = top;
  }
  function needs(d) {
    const last = d.run && d.run.code !== null && d.run.code !== undefined && !d.run.stopping ? `Last time it took ${long(d.run.elapsed)}. ` : "", melee = d.formats.some(f => !f.paused && f.name !== "Duel Commander");
    return `${last}${!melee ? "" : d.browser === false ? "This PC can't read melee.gg yet, so paper results wait: it needs Playwright, which setup.bat installs." : "A Chrome window opens for melee.gg and closes by itself."}`;
  }
  const recent = run => run.finished ? Date.now() - new Date(run.finished) < 12 * 36e5 : run.cut;

  // ---------------------------------------------------------------------------------------- how a run is going
  function runBlock(run) {
    const p = progress(run), live = run.live, fmts = [...new Set(run.steps.map(x => x.format))], who = { schedule: "Started by the schedule", opened: "Started when the lab opened", hand: "Started from a terminal" }[run.by];
    const head = live ? (run.stopping ? "Stopping after this step" : p.now ? `Updating ${p.now.format}` : "Starting") : run.cut ? "The last update was cut off" : run.stopping ? "Stopped" : run.code === 1 ? "Some of it failed" : `Updated in ${long(run.elapsed)}`;
    const side = live ? (run.left ? `About ${long(run.left)} left` : run.elapsed > 5 ? `${long(run.elapsed)} so far` : "") : run.finished ? when(run.finished).replace(/^t/, "T").replace(/^y/, "Y") : "";
    const quiet = !live && D.log === null && !D.steps;
    return h("section", { class: `run${live ? " live" : ""}` },
      h("div", { class: "title" }, h("h3", {}, head), h("span", { class: "muted" }, side)),
      live ? h("div", { class: "track", role: "progressbar", "aria-valuemin": 0, "aria-valuemax": 100, "aria-valuenow": Math.round(100 * p.part), "aria-label": "The update" }, h("i", { style: { width: `${(100 * p.part).toFixed(1)}%` } })) : null,
      quiet ? null : fmts.map(f => h("div", { class: "of" }, fmts.length > 1 ? h("h4", {}, f) : null, h("ol", {}, steps(run, f).filter(x => !x.maybe || live).map(x => stepRow(x, run))))),
      D.log !== null ? logBox() : null,
      h("div", { class: "acts" }, who ? h("span", { class: "muted" }, who) : null,
        !live && run.steps.length ? h("button", { type: "button", class: "link", id: "run-steps", onclick: () => { D.steps = !D.steps; paint(); } }, D.steps ? "Hide the steps" : "Show the steps") : null,
        run.log ? h("button", { type: "button", class: "link", id: "run-log", onclick: () => { if (D.log === null) { D.log = []; paint(); readLog(); } else { D.log = null; paint(); } } }, D.log === null ? "Show the log" : "Hide the log") : null,
        live && run.here && !run.stopping ? h("button", { type: "button", class: "link", id: "run-stop", title: "What's read so far is kept", onclick: () => act("/api/data/stop", {}) }, "Stop after this step") : null));
  }
  const logBox = () => (D.pre = D.pre || h("pre", { id: "log-text", tabindex: 0, "aria-label": "What the scripts said" }));  // the same one every time, or it'd scroll back to the top
  function stepRow(x, run) {
    const mark = { ok: icon(ICONS.check, 14), look: icon(ICONS.look, 14), failed: icon(ICONS.close, 14), skipped: icon(ICONS.skip, 14) }[x.state] || h("i", x.state === "running" ? { class: "spin", style: { animationDelay: `-${Date.now() % 1100}ms` } } : { class: "wait" });
    const took = x.state === "running" ? long((Date.now() - new Date(x.started)) / 1000) : x.took ? long(x.took) : x.state === "waiting" && x.usual && !x.maybe ? `about ${long(x.usual)}` : x.maybe ? "if needed" : "";
    const word = { ok: "Done", look: "Worked, with something missing", failed: "Failed", skipped: "Skipped", running: "Going now", waiting: "Waiting" }[x.state];
    return h("li", { class: x.state }, h("span", { class: "mark", title: word, role: "img", "aria-label": word }, mark), h("span", { class: "what" }, x.what, x.where ? h("span", { class: "from" }, x.where) : null,
      x.state === "running" && run.says ? h("span", { class: "says" }, run.says) : ["failed", "skipped", "look"].includes(x.state) && x.text ? h("span", { class: "says" }, x.text) : null), h("span", { class: "took" }, took));
  }

  // ---------------------------------------------------------------------------------------- one format, day by day
  function shelf(f, i) {
    const k = D.days[f.name], going = busy(f.name), asked = D.asking === f.name;
    const facts = f.new ? (going ? "Being filled. It opens as soon as the first lists are in." : D.data.next.includes(f.name) ? "It's filled when this update is done." : "Nothing on file. Update it to fill it.") : !k || k.loading ? "Reading its lists…" : k.error ? k.error
      : [h("b", {}, N(k.lists)), " published lists", k.matches ? [" and ", h("b", {}, N(k.matches)), " matches"] : "", ` since ${dayName(k.since)}`];
    const b = (id, text, go, extra = {}) => h("button", { type: "button", class: "link", id: `${id}-${i}`, onclick: go, ...extra }, text);
    return h("article", { class: `fmt-row${f.paused ? " paused" : ""}` },
      h("div", { class: "title" }, h("h4", {}, f.name), h("span", { class: "muted" }, facts)),
      k && k.days ? drawn(k, f.name) : h("div", { class: "strip-none" }),  // one drawing for as long as its numbers stand, so a pointer on it isn't lost every second
      h("div", { class: "feet" }, h("span", { class: "srcs" }, f.sources.map(x => h("span", { title: x.detail || "" }, h("i", { class: `dot ${!x.ok ? "bad" : x.gap ? "look" : f.hours > 96 ? "look" : "good"}` }), `${x.name.split(" ")[0]} ${x.ok ? "" : "failed "}${when(x.ran).replace("today at ", "")}`))),
        asked ? h("span", { class: "sure" }, "Its files stay on this PC. ", b("yes", `Take ${f.name} off`, () => act("/api/data/formats", { remove: f.name })), b("no", "Leave it", () => { D.asking = null; paint(); }))
          : h("span", { class: "acts" }, f.paused ? b("resume", "Resume updates", () => act("/api/data/formats", { resume: f.name })) : [running() ? null : b("up", "Update", () => update([f.name]), { "aria-label": `Update ${f.name}` }), going ? null : b("pause", "Pause", () => act("/api/data/formats", { pause: f.name }), { title: "Keep its data and leave it out of updates", "aria-label": `Pause updates of ${f.name}` })],
            going || D.data.formats.length < 2 ? null : b("remove", "Remove", () => { D.asking = f.name; paint(); }, { "aria-label": `Remove ${f.name} from your list` }))));
  }
  function drawn(k, name) {
    const w = Math.max(300, Math.min(584, $("#sheet-body").clientWidth - (innerWidth > 560 ? 56 : 36)));
    if (!k.svg || k.wide !== w) { k.svg = strip(k, name, w); k.wide = w; }
    return k.svg;
  }
  // Every day of the last eight weeks, so a day nothing came is a gap you can see. Same weeks for every format, each to its own scale.
  function strip(k, name, W) {
    const H = 58, gap = 2, all = k.days, w = W / all.length, most = Math.max(...all.map(x => x[1] + x[2]), 1), y = n => (n ? Math.max(2, n / most * (H - 14)) : 0);
    const start = all.findIndex(x => x[0] >= k.since), peak = all.reduce((a, x, i) => (x[1] + x[2] > all[a][1] + all[a][2] ? i : a), 0), fresh = k.old;
    const svg = s("svg", { viewBox: `0 0 ${W} ${H + 16}`, class: "strip", tabindex: 0, role: "img", "aria-label": `${name}: lists on file by day. Most on ${dayName(all[peak][0])}, ${all[peak][1] + all[peak][2]}. ${all.slice(Math.max(0, start)).filter(x => !x[1] && !x[2]).length} days since ${dayName(k.since)} have none.` });
    if (start > 0) svg.append(s("rect", { x: 0, y: 0, width: start * w - 1, height: H, class: "before" }));
    all.forEach(([d, a, b], i) => {
      const x = i * w + 1, wide = w - gap, ya = y(a), yb = y(b), cut = a && b ? gap : 0, up = fresh && a + b > (fresh[d] || 0);
      const g = s("g", { class: up ? "up" : null, style: up ? `animation-delay:${Math.min(600, 12 * i)}ms` : null });
      if (a) g.append(s("rect", { x, y: H - ya, width: wide, height: ya, rx: Math.min(1.5, ya / 2), class: "mtgo" }));
      if (b) g.append(s("rect", { x, y: H - ya - cut - yb, width: wide, height: yb, rx: Math.min(1.5, yb / 2), class: "paper" }));
      if (!a && !b && i >= start) g.append(s("rect", { x: x + wide / 2 - 1, y: H - 2, width: 2, height: 2, rx: 1, class: "nil" }));
      svg.append(g);
    });
    const mark = (i, text, anchor) => s("text", { x: i, y: H + 12, "text-anchor": anchor, class: "lab" }, text);
    svg.append(s("line", { x1: 0, x2: W, y1: H + .5, y2: H + .5, class: "base" }), mark(W, "Today", "end"));
    if (start > 0) svg.append(s("line", { x1: start * w, x2: start * w, y1: 0, y2: H + 4, class: "since" }), mark(start * w, dayName(k.since, true), start < 4 ? "start" : "middle"));
    if (start !== 0 && start * w > 70 || start <= 0) svg.append(mark(0, dayName(all[0][0], true), "start"));
    const px = peak * w + w / 2, top = H - y(all[peak][1]) - y(all[peak][2]) - (all[peak][1] && all[peak][2] ? gap : 0);
    svg.append(s("text", { x: Math.min(W - 10, Math.max(10, px)), y: Math.max(9, top - 3), "text-anchor": "middle", class: "peak" }, all[peak][1] + all[peak][2]));
    const over = s("rect", { width: w, height: H, y: 0, class: "over", visibility: "hidden" });
    svg.append(over);
    let at_ = null;
    const show = i => {
      at_ = Math.max(0, Math.min(all.length - 1, i));
      const [d, a, b, names] = all[at_], r = svg.getBoundingClientRect(), t = $("#tip");
      over.setAttribute("x", at_ * w); over.setAttribute("visibility", "visible");
      t.replaceChildren(h("b", {}, `${weekday(d)} ${dayName(d)}`), ...(d < k.since ? [h("div", {}, "Before this era")] : [a ? h("div", {}, h("i", { class: "mtgo" }), `${N(a)} from MTGO`) : null, b ? h("div", {}, h("i", { class: "paper" }), `${N(b)} from paper: ${and(names)}`) : null, !a && !b ? h("div", {}, "Nothing on file") : null].filter(Boolean)));
      t.classList.remove("hidden");
      const mid = r.left + (at_ + .5) * r.width / all.length;
      Object.assign(t.style, { left: `${Math.max(8, Math.min(innerWidth - t.offsetWidth - 8, mid - t.offsetWidth / 2))}px`, top: `${r.top - t.offsetHeight - 6 < 8 ? r.bottom + 2 : r.top - t.offsetHeight - 6}px` });
    };
    const hide = () => { over.setAttribute("visibility", "hidden"); $("#tip").classList.add("hidden"); at_ = null; };
    svg.addEventListener("pointermove", e => { const r = svg.getBoundingClientRect(); show(Math.floor((e.clientX - r.left) / r.width * all.length)); });
    svg.addEventListener("pointerleave", hide); svg.addEventListener("blur", hide);
    svg.addEventListener("keydown", e => { if (e.key === "ArrowLeft" || e.key === "ArrowRight") { e.preventDefault(); show(at_ === null ? all.length - 1 : at_ + (e.key === "ArrowLeft" ? -1 : 1)); } });
    if (fresh) setTimeout(() => svg.querySelectorAll(".up").forEach(g => g.removeAttribute("class")), 1700);  // once is enough
    return svg;
  }

  // ---------------------------------------------------------------------------------------- changed by hand
  async function loadMade(name) {
    try { D.made[name] = await api("/api/changes/list", { format: name }); } catch (e) { D.made[name] = null; }
    paint();
  }
  // Everything somebody has told the data: an event to leave out, what a deck is called, what one list is. Each with its way back.
  function madeBy(d) {
    const rows = d.formats.map(f => [f.name, D.made[f.name]]).filter(([, m]) => m && m.events.length + m.rules.length + m.lists.length);
    if (!rows.length) return null;
    const undo = (fmt, kind, x, text) => act2("/api/changes/undo", { format: fmt, kind, id: x.id }, m => { D.made[fmt] = m; D.hooks.fresh(fmt, `Taken back: ${text}.`); });
    return h("section", { class: "made" }, h("h3", {}, "Changed by you"), rows.map(([fmt, m], k) => {
      const all = [...m.events.map(x => ["event", x, "Left out", x.name, x.date ? dayName(x.date) : ""]), ...m.rules.map(x => ["rule", x, "Named", x.id, ""]),
        ...m.lists.map(x => ["list", x, "One list", `${x.player || "A list"} is on ${x.name}`, x.event || ""])], n = D.shown[fmt] ? all.length : 4;
      return h("div", { class: "of" }, rows.length > 1 ? h("h4", {}, fmt) : null,
        h("ul", {}, all.slice(0, n).map(([kind, x, what, text, more], i) => h("li", {}, h("span", { class: "what" }, what), h("span", { class: "text" }, text, more ? h("span", { class: "muted" }, ` ${more}`) : null),
          h("button", { type: "button", class: "link", id: `undo-${k}-${i}`, disabled: busy(fmt), title: busy(fmt) ? "When this update is done" : null, onclick: () => undo(fmt, kind, x, kind === "event" ? `${text} counts again` : text) }, kind === "event" ? "Put back" : "Undo")))),
        all.length > n || D.shown[fmt] && all.length > 4 ? h("button", { type: "button", class: "link", id: `made-${k}`, onclick: () => { D.shown[fmt] = !D.shown[fmt]; paint(); } }, D.shown[fmt] ? "Show fewer" : `Show all ${all.length}`) : null);
    }));
  }
  async function act2(path, body, done) { try { done(await api(path, body)); } catch (e) { say(e.message); } paint(); }

  // ---------------------------------------------------------------------------------------- by itself
  function auto(d) {
    const one = (on, title, text) => h("label", { class: d.auto === on ? "on" : "" }, h("input", { type: "radio", name: "auto", id: `auto-${on}`, checked: d.auto === on, onchange: () => act("/api/data/auto", { on }) }), h("span", {}, h("b", {}, title), h("span", {}, text)));
    return h("section", { class: "auto" }, h("h3", {}, "When to update"),
      h("div", { class: "either" }, one(false, "When I press the button", "Nothing runs unless you ask."), one(true, "When I open the lab", "If a format's more than a day old, it starts by itself.")),
      h("p", { class: "muted" }, "Nothing updates while the lab is closed. Leave it no longer than a week: mtgtop8 lists only its newest 20 events, about 9 days of Standard, and the ones that drop off can't be read later."));
  }

  // ---------------------------------------------------------------------------------------- start
  // Everything's drawn again when something changes, which is every second or so in a run. Never between a button going down and
  // coming up: the one that was pressed would be gone, and the click with it.
  function paint() {
    if (D.down) { D.later = true; return; }
    D.later = false;
    control(); picker(); sheet();
  }
  function hold(on) {
    D.down = on;
    if (!on) setTimeout(() => { if (D.later) paint(); });
  }
  // hooks: format() the one on screen, pick(name), formats() the list changed, fresh(name) its data did, say(text, ok) a toast.
  function start(hooks) {
    D.hooks = hooks;
    document.body.append(h("div", { class: "scrim", onclick: closeSheet }),
      h("aside", { id: "sheet", class: "sheet shut", role: "dialog", "aria-label": "Your data" }, h("header", {}, h("h2", {}, "Your data"), h("button", { type: "button", id: "sheet-close", class: "x", "aria-label": "Close", onclick: closeSheet }, icon(ICONS.close, 18))), h("div", { id: "sheet-body" })),
      h("div", { id: "tip", class: "tip hidden", role: "status" }));
    $("#sheet").inert = true;
    document.addEventListener("pointerdown", () => hold(true), true);
    for (const up of ["pointerup", "pointercancel", "dragend"]) document.addEventListener(up, () => hold(false), true);
    document.addEventListener("pointerdown", e => { if (D.menu && !$("#pick").contains(e.target)) closeMenu(false); });
    document.addEventListener("keydown", e => {
      if (e.key === "Escape") { if (D.menu) { e.stopPropagation(); closeMenu(); } else if (D.open) { e.stopPropagation(); closeSheet(); } }
      if (D.menu && (e.key === "ArrowDown" || e.key === "ArrowUp")) {
        const rows = [...document.querySelectorAll("#menu button:not(:disabled)")], i = rows.indexOf(document.activeElement);
        e.preventDefault(); rows[(i + (e.key === "ArrowDown" ? 1 : -1) + rows.length) % rows.length].focus();
      }
    }, true);
    addEventListener("resize", () => { if (D.open) paint(); });
    addEventListener("focus", look);  // back from another window: the schedule may have run since
    paint(); look();
  }
  return { h, s, api, icon, ICONS, N, dayName, when, offer, start, paint, open: openSheet, update: name => { if (!running()) update([name]); openSheet(); }, running };
})();
