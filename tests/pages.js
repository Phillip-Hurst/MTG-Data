// Opens every page of Matchup Lab in a real browser, at three widths, and says what's wrong with it. test_pages.py runs this against
// made-up data. To look at your own: start Matchup Lab, then node tests/pages.js http://127.0.0.1:8765 playwright
// With phone after that, the pages are the Android app's, and it looks at those: at a phone's width, with Back in place of Escape.
const [base, from, phone] = process.argv.slice(2);
const { chromium } = require(from);

const PAGES = phone ? { "format.html": "#tab-decks .decklist li", "index.html": "#fmt-status:not(.spinning)", "notes.html": ".shelf-list, .rail button", "guide.html": ".guide ol" } : { "format.html": "#tab-decks table", "index.html": "#fmt-status:not(.spinning)", "notes.html": "#rail .rows, .shelf-list, .rail li, .rail button" };
const WIDTHS = phone ? [[360, 730]] : [[1440, 900], [860, 900], [390, 844]];

// What's wrong with what's on screen now. This runs in the page.
function look() {
  const wrong = [], doc = document.documentElement, said = document.body.innerText;
  const folded = el => el.closest("details:not([open])") && !el.closest("summary");
  const seen = el => !folded(el) && (el.offsetParent !== null || getComputedStyle(el).position === "fixed");
  if (doc.scrollWidth > doc.clientWidth) wrong.push(`${doc.scrollWidth - doc.clientWidth}px of the page is off to the side`);
  for (const bad of said.match(/\bundefined\b|\bNaN\b|\[object \w+\]|Invalid Date|\b\d{4}-\d\d-\d\d\b/g) || []) wrong.push(`it says "${bad}"`);
  const ids = [...document.querySelectorAll("[id]")].map(e => e.id);
  for (const id of new Set(ids.filter((x, i) => ids.indexOf(x) !== i))) wrong.push(`two things are called #${id}`);
  for (const el of document.querySelectorAll("button, select, input, textarea, a[href]")) {
    if (!seen(el) || el.type === "file" || el.closest("[aria-hidden=true]")) continue;
    const name = el.innerText || el.getAttribute("aria-label") || el.title || (el.labels && [...el.labels].map(l => l.innerText).join("")) || el.querySelector?.("img[alt]")?.alt;
    if (!(name || "").trim()) wrong.push(`nothing names this for a screen reader: ${el.outerHTML.slice(0, 90)}`);
  }
  return wrong;
}

async function visit(browser, page, [width, height]) {
  const context = await browser.newContext({ viewport: { width, height } }), tab = await context.newPage(), wrong = [];
  tab.setDefaultTimeout(8000);
  tab.on("pageerror", e => wrong.push(`error: ${e.message}`));
  tab.on("console", m => { if (m.type() === "error" && !/Failed to load resource/.test(m.text())) wrong.push(`console: ${m.text()}`); });
  tab.on("requestfailed", r => { if (r.url().startsWith(base) && r.failure().errorText !== "net::ERR_ABORTED") wrong.push(`${r.url().slice(base.length)} never came: ${r.failure().errorText}`); });
  // card pictures come from scryfall.com, and a test doesn't ask it for any
  await tab.route(/\/api\/(cards|tokens)$/, r => r.fulfill({ contentType: "application/json", body: "{}" }));
  try {
    await tab.goto(`${base}/${page}`);
    await tab.waitForSelector(PAGES[page], { state: "attached" });
    if (!(await tab.title()).endsWith("Matchup Lab")) wrong.push(`its title is "${await tab.title()}"`);
    const tabs = await tab.$$eval("[role=tab]:not(.hidden)", all => all.map(b => b.dataset.tab));
    if (!tabs.length) wrong.push(...await tab.evaluate(look));
    if (tabs.length) await tab.focus(`[data-tab="${tabs[0]}"]`);
    for (const name of tabs) {  // along the row with the arrow key, as a keyboard would
      await tab.waitForFunction(() => document.querySelector(".tab.on").innerText.trim(), null, { timeout: 5000 }).catch(() => {});  // some ask the server first
      const at = await tab.evaluate(() => {
        const on = document.querySelector(".tab.on"), b = document.activeElement;
        return { on: on.id, focus: b.dataset.tab, selected: b.getAttribute("aria-selected"), empty: !on.innerText.trim() };
      });
      if (at.on !== `tab-${name}` || at.focus !== name || at.selected !== "true") wrong.push(`the arrow key opened ${at.on} with ${at.focus} in focus, not ${name}`);
      if (at.empty) wrong.push(`${name}: nothing in it`);
      wrong.push(...(await tab.evaluate(look)).map(x => `${name}: ${x}`));
      await tab.keyboard.press("ArrowRight");
    }
    const panel = async (name, open, there) => { await open(); await tab.waitForSelector(there); wrong.push(...(await tab.evaluate(look)).map(x => `${name}: ${x}`)); };
    // The list beside the page, before and while something's open. A style meant for another page has squashed it to one line, and one
    // that put a mark before every .reading pushed it across to where the note goes.
    const list = async when => {
      const r = await tab.$eval("aside.rail", el => el.getBoundingClientRect().toJSON());
      if (width > 860 && (r.height < 300 || r.left > 0)) wrong.push(`${when}, the list of notes is ${r.height}px tall and ${r.left}px across`);
    };
    if (page === "notes.html") {
      await list("at first");
      await panel("a new note", () => tab.click("#new"), "#page form, #page input");
      await list("with a new note open");
    }
    if (phone) {
      const back = () => tab.evaluate(() => goBack(false)), still = q => tab.$(q).then(Boolean);
      const closes = async (name, q) => { if (!(await back()) || (await still(q))) wrong.push(`Back left ${name} open`); };
      if ((await tab.$$(".pages a")).length !== 4) wrong.push("the bar along the bottom hasn't its four pages");
      if (page === "format.html") {
        await tab.click('.tabs [data-tab="decks"]');
        await panel("a deck", () => tab.click("#tab-decks .decklist button"), "#drawer h3");
        await panel("a card", () => tab.click("#drawer .cardref"), "dialog.cardup[open]");
        await closes("the card", "dialog[open]"); await closes("the deck", "#drawer:not(.hidden)");
        await panel("the menu", () => tab.click("#pick-open"), "#menu"); await closes("the menu", "#menu");
        await panel("the data", () => tab.click("#data-open"), "#sheet-body h3"); await closes("the data", ".sheet:not(.shut)");
        if (await back()) wrong.push("Back had nothing to do on the first page, and didn't say so");
        const pc = await tab.evaluate(() => (document.body.innerText.match(/.*(Update data|this PC|this computer).*/) || [])[0]);
        if (pc) wrong.push(`it's written for a PC: ${pc}`);
      } else { await back(); await tab.waitForURL(/format\.html/); }
    } else if (page === "format.html") {
      await panel("a deck", async () => { await tab.click('[data-tab="decks"]'); await tab.click("#tab-decks tbody .name"); }, "#drawer h3");
      await tab.keyboard.press("Escape");
      await panel("the data", () => tab.click("#data-control button"), "#sheet-body h3");
    }
  } catch (e) { wrong.push(e.message.split("\n").filter(x => /^page|intercepts|rror/.test(x.trim())).slice(0, 2).join(" ")); }
  await context.close();
  return wrong.map(x => `${page} at ${width}: ${x}`);
}

(async () => {
  const browser = await chromium.launch().catch(() => chromium.launch({ channel: "chrome" })).catch(e => { console.log(`no browser: ${e.message.split("\n")[0]}`); process.exit(3); });
  const got = [];
  for (const size of WIDTHS) got.push(...await Promise.all(Object.keys(PAGES).map(p => visit(browser, p, size))));
  await browser.close();
  const wrong = [...new Set(got.flat())];
  console.log(wrong.length ? wrong.join("\n") : `${got.length} looks, nothing wrong`);
  process.exit(wrong.length ? 1 : 0);
})();
