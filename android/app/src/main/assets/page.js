// What window.py puts in melee.gg's page before the page's own scripts: it notes what the page asks its server for and what comes
// back, which is where the scraper finds the rounds, and finds things on the page the way Playwright does. The app only reads
// what's here. Nothing in the page can call the app.
(() => {
  if (window.__lab || window.top !== window) return;
  const log = [], done = {};
  let pending = 0, quiet = Date.now(), ours = false;  // ours: the scraper is asking, and gets the answer itself
  const began = () => { pending++; }, ended = () => { pending--; quiet = Date.now(); };
  const full = url => { try { return new URL(url, location.href).href; } catch (e) { return String(url); } };
  const note = (kind, more) => { log.push({ kind, ...more }); };

  const open = XMLHttpRequest.prototype.open, send = XMLHttpRequest.prototype.send, get = window.fetch;
  XMLHttpRequest.prototype.open = function (method, url, ...rest) { this.__url = full(url); return open.call(this, method, url, ...rest); };
  XMLHttpRequest.prototype.send = function (body) {
    const url = this.__url;
    note("request", { url, body: typeof body === "string" ? body : null });
    began();
    this.addEventListener("loadend", () => {
      ended();
      const type = this.getResponseHeader("content-type") || "";
      if (/json/.test(type) && (this.responseType === "" || this.responseType === "text")) note("response", { url, status: this.status, type, body: this.responseText });
    });
    return send.call(this, body);
  };
  window.fetch = function (what, o) {
    const url = full(what && what.url || what);
    note("request", { url, body: o && typeof o.body === "string" ? o.body : null });
    began();
    const mine = ours;
    return get.call(this, what, o).then(r => {
      ended();
      const type = r.headers.get("content-type") || "";
      if (!mine && /json/.test(type)) r.clone().text().then(body => note("response", { url, status: r.status, type, body }), () => {});
      return r;
    }, e => { ended(); throw e; });
  };

  // Every element a selector finds. On top of CSS it knows the two of Playwright's that the scraper uses.
  const said = el => (el.textContent || "").replace(/\s+/g, " ").trim();
  function all(selector) {
    const out = new Set();
    for (const part of selector.match(/(?:\([^)]*\)|\[[^\]]*\]|[^,])+/g) || []) {
      const [, css, how, , text] = /^(.*?):(has-text|text-is)\((['"])(.*)\3\)$/.exec(part.trim()) || [null, part.trim()];
      for (const el of document.querySelectorAll(css)) if (!how || (how === "text-is" ? said(el) === text : said(el).toLowerCase().includes(text.toLowerCase()))) out.add(el);
    }
    return [...out];
  }
  const shown = el => el.getClientRects().length > 0 && getComputedStyle(el).visibility !== "hidden";

  window.__lab = {
    all, shown,
    take: () => log.splice(0),
    // Nothing asked for or on its way for half a second.
    still: () => document.readyState === "complete" && pending <= 0 && Date.now() - quiet > 500,
    // Work something out that may take a while. The answer waits here, as text, to be read a piece at a time.
    run: (id, f) => {
      Promise.resolve().then(() => { ours = true; try { return f(); } finally { ours = false; } }).then(v => ({ ok: v === undefined ? null : v }), e => ({ wrong: String(e && e.message || e) })).then(got => { done[id] = JSON.stringify(got); });
    },
    size: id => (id in done ? done[id].length : -1),
    piece: (id, from, to) => done[id].slice(from, to),
    drop: id => { delete done[id]; },
  };
})();
