// Runs in melee.gg's own page, the way melee_scraper.py does on a PC: open the event, press a round, see what the page asks its
// server for, and ask the same with a bigger page. It's put in before the page's own scripts so it can see what they ask.
// The app reads window.__lab.out. Nothing in the page can call the app.
(() => {
  if (window.__lab || window.top !== window) return;
  const asked = [], lab = window.__lab = { out: { step: "Opening the page", done: false } };
  const open = XMLHttpRequest.prototype.open, send = XMLHttpRequest.prototype.send, get = window.fetch;
  XMLHttpRequest.prototype.open = function (method, url, ...rest) { this.__url = String(url); return open.call(this, method, url, ...rest); };
  XMLHttpRequest.prototype.send = function (body) { asked.push([this.__url || "", typeof body === "string" ? body : ""]); return send.call(this, body); };
  window.fetch = function (url, o) { asked.push([String(url.url || url), o && typeof o.body === "string" ? o.body : ""]); return get.call(this, url, o); };

  const wait = ms => new Promise(r => setTimeout(r, ms));
  const until = async (f, ms) => { for (const end = Date.now() + ms; Date.now() < end; await wait(200)) { const v = f(); if (v) return v; } return null; };
  const say = step => { lab.out.step = step; };
  const body = part => { const a = asked.filter(([u, b]) => u.includes(part) && b).pop(); return a ? a[1] : ""; };
  const visible = el => el && el.getClientRects().length > 0;

  function paged(text, start, length) {  // paging.py: melee sends the window flat, or inside variables[...]
    if (!text) return `draw=1&start=${start}&length=${length}`;
    for (const [name, v] of [["start", start], ["length", length]]) {
      const key = new RegExp(`(^|&)((?:variables(?:%5B|\\[))?${name}(?:%5D|\\])?)=-?\\d*`);
      text = key.test(text) ? text.replace(key, `$1$2=${v}`) : `${text}&${name}=${v}`;
    }
    return text;
  }
  async function rows(what, url, text) {
    const r = await get.call(window, url, { method: "POST", headers: { "Content-Type": "application/x-www-form-urlencoded; charset=UTF-8" }, body: paged(text, 0, 500) });
    if (!r.ok) throw new Error(`melee.gg answered ${r.status} for the ${what}`);
    const d = await r.json();
    return d.data || [];
  }
  async function cookies() {
    const b = await until(() => [...document.querySelectorAll("#necessaryOnlyButton, button")].find(x => visible(x) && (x.id === "necessaryOnlyButton" || /^necessary cookies only$/i.test(x.textContent.trim()))), 5000);
    if (b) { b.click(); await wait(800); }
  }

  lab.event = async () => {
    const out = lab.out = { part: "event", step: "Waiting for the rounds", done: false };
    try {
      await cookies();
      const tab = await until(() => [...document.querySelectorAll("button, a")].find(x => x.textContent.trim() === "Round 1"), 20000);
      out.title = document.title;
      if (!tab) throw new Error("the page opened with no rounds on it");
      say("Reading round 1");
      const before = asked.length;
      tab.click();
      const id = await until(() => { for (const [u, b] of asked.slice(before)) { const m = /GetRoundStandings/.test(u) ? /(?:^|&)roundId=(\d+)/i.exec(b) : /GetRoundMatches\/(\d+)/.exec(u); if (m) return m[1]; } return null; }, 15000);
      if (!id) throw new Error("pressing Round 1 didn't ask for a round");
      const matches = await rows("matches", `/Match/GetRoundMatches/${id}`, body("GetRoundMatches"));
      out.matches = matches.length;
      const text = body("GetRoundStandings");
      out.players = text ? (await rows("standings", "/Standing/GetRoundStandings", text.replace(/(^|&)(roundId=)\d+/i, `$1$2${id}`))).length : 0;
      say("Reading a decklist");
      const deck = (JSON.stringify(matches).match(/"DecklistId":\s*"?([\w-]{6,})/) || [])[1] || (document.body.innerHTML.match(/\/Decklist\/View\/([\w-]+)/) || [])[1];
      if (deck) {
        const r = await get.call(window, `/Decklist/View/${deck}`), page = new DOMParser().parseFromString(await r.text(), "text/html");
        out.cards = [...page.querySelectorAll(".decklist-record")].reduce((n, x) => n + (parseInt((x.querySelector(".decklist-record-quantity") || {}).textContent, 10) || 0), 0);
        out.deck = r.status;
      }
    } catch (e) { out.wrong = String(e.message || e); }
    out.done = true;
  };

  lab.search = async () => {
    const out = lab.out = { part: "search", step: "Looking for events", done: false };
    try {
      await cookies();
      const card = "#search-results-tournaments .home-tournament-search-item";
      await until(() => document.querySelector(card), 20000);
      out.events = document.querySelectorAll(card).length;
      if (!out.events) throw new Error("the event search came up empty");
    } catch (e) { out.wrong = String(e.message || e); }
    out.done = true;
  };
})();
