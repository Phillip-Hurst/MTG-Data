"use strict";
// What every page shares: making elements, asking the server, saying something, the days, and the tabs. Each page loads it first.
// The scripts are plain ones that see each other's names, so nothing here is defined a second time further on.

const $ = (q, el = document) => el.querySelector(q);
const $$ = (q, el = document) => [...el.querySelectorAll(q)];

function addTo(el, kids) {
  for (const kid of kids.flat(Infinity)) if (kid !== null && kid !== undefined && kid !== false) el.append(kid instanceof Node ? kid : String(kid));
  return el;
}
function h(tag, attrs = {}, ...kids) {
  const el = document.createElement(tag);
  for (const [k, v] of Object.entries(attrs || {})) {
    if (v === null || v === undefined || v === false) continue;
    if (k === "class") el.className = v;
    else if (k === "style") Object.assign(el.style, v);
    else if (k.startsWith("on")) el.addEventListener(k.slice(2), v);
    else el.setAttribute(k, v === true ? "" : v);
  }
  return addTo(el, kids);
}
function s(tag, attrs, ...kids) {
  const el = document.createElementNS("http://www.w3.org/2000/svg", tag);
  for (const [k, v] of Object.entries(attrs || {})) if (v !== null && v !== undefined) el.setAttribute(k, v);
  return addTo(el, kids);
}
const fill = (el, ...kids) => { el.replaceChildren(); return addTo(el, kids); };

// In the Android app (see phone.js), and what a sentence calls the thing the page is on.
const PHONE = document.documentElement.classList.contains("phone"), DEVICE = PHONE ? "phone" : "PC";
const WIDER = PHONE ? "Pick a wider one above." : "Pick a wider one above, or update your data.";
// What the numbers under it are. On a phone that's half the screen, so it waits for a tap.
const lead = (...kids) => (PHONE ? h("details", { class: "lead" }, h("summary", {}, "How to read this"), h("p", {}, kids)) : h("p", { class: "lead" }, kids));

const N = n => Number(n).toLocaleString("en-US");
const and = xs => (xs.length > 1 ? `${xs.slice(0, -1).join(", ")} and ${xs[xs.length - 1]}` : xs[0] || "");
const short = name => (name || "").split(" // ")[0];

// What this browser remembers. A private window may keep nothing, and the page works without it.
const keep = {
  get(k, otherwise) { try { return JSON.parse(localStorage.getItem(k)) ?? otherwise; } catch (e) { return otherwise; } },
  set(k, v) { try { if (v === null) localStorage.removeItem(k); else localStorage.setItem(k, JSON.stringify(v)); } catch (e) { /* private window */ } },
};

// ---------------------------------------------------------------------------------------- the server
// An error's message is fit to show. gone: nothing answered. data: what came with it.
async function api(path, body) {
  let r;
  try { r = await fetch(path, body === undefined ? {} : { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body) }); }
  catch (e) { throw Object.assign(new Error("The lab server has stopped. Start Matchup Lab again, then reload this page."), { gone: true }); }
  const data = await r.json().catch(() => null);
  if (!r.ok) throw Object.assign(new Error((data && data.error) || `The lab server answered ${r.status} ${r.statusText}.`), { data });
  return data;
}

function toast(msg, ok = false, ms = 7000) {
  const t = $("#toast");
  t.textContent = msg; t.className = `toast${ok ? " ok" : ""}`;
  clearTimeout(toast.timer); toast.timer = setTimeout(() => t.classList.add("hidden"), ms);
}
// A fault in the page itself is said once. A page that quietly stops working is worse than one that says so.
for (const kind of ["error", "unhandledrejection"]) addEventListener(kind, e => {
  if (!(e.error || e.reason) || toast.broke) return;  // a picture that didn't load has neither
  toast.broke = true;
  toast("Something on this page broke. Reload it. If it happens again, the browser's console says what went wrong.", false, 15000);
});

// ---------------------------------------------------------------------------------------- days
const MONTHS = ["January", "February", "March", "April", "May", "June", "July", "August", "September", "October", "November", "December"];
const dayName = (d, brief = false) => `${+d.slice(8, 10)} ${brief ? MONTHS[+d.slice(5, 7) - 1].slice(0, 3) : MONTHS[+d.slice(5, 7) - 1]}`;
// 27 Dec, and the year when it isn't this one
const onDay = d => (/^\d{4}-\d\d-\d\d/.test(d || "") ? `${dayName(d, true)}${d.slice(0, 4) === String(new Date().getFullYear()) ? "" : ` ${d.slice(0, 4)}`}` : d || "");
// A sentence from the server, with its days the way the page says them
const inDays = text => (text || "").replace(/\b\d{4}-\d\d-\d\d\b/g, onDay);

// ---------------------------------------------------------------------------------------- tabs
// A row of tabs and the panels they open, as the keyboard and a screen reader expect them: the arrows go along the row, and Tab
// goes on into the panel.
function tabRow(row, open) {
  for (const b of $$("[role=tab]", row)) {
    const panel = $(`#tab-${b.dataset.tab}`);
    b.id = `to-${b.dataset.tab}`; b.setAttribute("aria-controls", panel.id);
    panel.setAttribute("role", "tabpanel"); panel.setAttribute("aria-labelledby", b.id);
    b.addEventListener("click", () => open(b.dataset.tab));
  }
  row.addEventListener("keydown", e => {
    const all = $$("[role=tab]", row).filter(b => !b.classList.contains("hidden")), i = all.indexOf(document.activeElement);
    const to = { ArrowRight: i + 1, ArrowLeft: i - 1, Home: 0, End: all.length - 1 }[e.key];
    if (i < 0 || to === undefined) return;
    e.preventDefault();
    const b = all[(to + all.length) % all.length];
    open(b.dataset.tab); b.focus();
  });
  showTab($("[role=tab].on", row).dataset.tab);
}
function showTab(name) {
  for (const b of $$("[role=tab]")) {
    const on = b.dataset.tab === name;
    b.classList.toggle("on", on); b.setAttribute("aria-selected", String(on)); b.tabIndex = on ? 0 : -1;
    if (on && PHONE) { b.scrollIntoView({ block: "nearest", inline: "center" }); scrollTo(0, 0); }
  }
  document.body.dataset.at = name;  // which one is open, for phone.css
  for (const t of $$(".tab")) t.classList.toggle("on", t.id === `tab-${name}`);
}

// Grey bars where the numbers will be: so many rows, with a bar for each of these widths (in %).
const ghostRows = (rows, ...wide) => h("div", { class: "waiting", "aria-hidden": "true" }, Array.from({ length: rows }, (_, i) =>
  h("div", {}, wide.map((w, k) => h("i", { style: { width: `${k ? w : w - 3 * (i % 3)}%` } })))));
