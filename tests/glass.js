// A window for window.py to look through in the tests, in place of the phone's: one Chromium page, told what to do a line of JSON at
// a time. test_android.py starts it. site: a file with the pages to serve in melee.gg's place, or "live" for melee.gg itself.
// node glass.js <playwright> <page.js> <site> [headed]
const [from, script, site, headed] = process.argv.slice(2), fs = require("fs");
const { chromium } = require(from);
(async () => {
  const browser = await chromium.launch({ headless: !headed }).catch(() => chromium.launch({ headless: !headed, channel: "chrome" })).catch(e => { console.log(JSON.stringify({ none: e.message.split("\n")[0] })); process.exit(3); });
  const context = await browser.newContext({ viewport: { width: 384, height: 700 }, isMobile: true, hasTouch: true });
  await context.grantPermissions([], { origin: "https://melee.gg" });
  await context.addInitScript({ path: script });
  if (site !== "live") {
    const pages = JSON.parse(fs.readFileSync(site, "utf8"));
    await context.route("**/*", r => {
      const q = r.request(), url = new URL(q.url()), round = /roundId=(\d+)/i.exec(q.postData() || ""), key = url.pathname + (round ? `#${round[1]}` : ""), got = pages[key];
      if (got === undefined) return r.fulfill({ status: 404, body: "" });
      if (typeof got === "string") return r.fulfill({ contentType: "text/html", body: got });
      const at = +(/(?:^|&)start=(\d+)/.exec(q.postData() || "") || [0, 0])[1], size = +(/(?:^|&)length=(\d+)/.exec(q.postData() || "") || [0, 25])[1];
      return r.fulfill({ contentType: "application/json", body: JSON.stringify({ recordsTotal: got.length, data: got.slice(at, at + size) }) });
    });
  }
  let page = null, status = 0, loading = false, error = "";
  const does = {
    open: async () => { if (!page) { page = await context.newPage(); page.on("response", r => { if (r.request().isNavigationRequest() && r.frame() === page.mainFrame()) status = r.status(); }); } return state(); },
    go: async url => { status = 0; loading = true; error = ""; page.goto(url, { waitUntil: "load" }).catch(e => { if (!/ERR_ABORTED|interrupted/.test(e.message)) error = e.message.split("\n")[0]; }).finally(() => { loading = false; }); return state(); },
    js: async code => { try { return JSON.stringify(await page.evaluate(code)) || "null"; } catch (e) { if (/navigation|destroyed/.test(e.message)) return "null"; throw e; } },
    state: async () => state(), say: async () => "", close: async () => "",
  };
  const state = () => JSON.stringify({ loading, status, error });
  console.log(JSON.stringify({ ready: true }));
  for await (const line of require("readline").createInterface({ input: process.stdin })) {
    const { what, arg } = JSON.parse(line);
    if (what === "end") break;
    try { console.log(JSON.stringify({ got: await does[what](arg) })); } catch (e) { console.log(JSON.stringify({ wrong: e.message.split("\n")[0] })); }
  }
  await browser.close();
})();
