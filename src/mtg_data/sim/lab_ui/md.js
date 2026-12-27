"use strict";
// Markdown, read into plain arrays: [tag, attributes, children]. Nothing here makes HTML out of what a note says, so a note can't put
// a script or a picture from somewhere else on the page: whoever draws the arrays makes the elements, and knows every kind there is.
// It reads what these notes and Obsidian write: headings, lists inside lists, tasks, tables, quotes and callouts, code, [[links]].
// ctx.cards: the card names to mark, in lower case. ctx.find: a [[link]]'s words -> the note they mean, or null.

const Md = (() => {
  const RULE = /^ {0,3}([-*_])(?:\s*\1){2,}\s*$/, ITEM = /^(\s*)([-*+]|\d{1,3}[.)])(\s+)(.*)$/, ROW = /^\s*\|?[\s:|-]*-[\s:|-]*\|[\s:|-]*$/;

  // ---------------------------------------------------------------------------------------- inside a line
  const INLINE = new RegExp([
    "\\\\([\\\\`*_{}\\[\\]()#+.!|>~=-])",                                            // 1 a mark that isn't one
    "(`+)([\\s\\S]*?[^`])\\2(?!`)",                                                  // 2, 3 code
    "!?\\[\\[((?:\\[C\\] ?)?[^\\]|]+)(?:\\|([^\\]]+))?\\]\\]",                       // 4, 5 a link to a note
    "!?\\[([^\\]]*)\\]\\(<?([^()\\s>]*(?:\\([^()]*\\))?[^()\\s>]*)>?(?:\\s+\"[^\"]*\")?\\)",  // 6, 7 a link
    "<?(https?:\\/\\/[^\\s<>\\])]*[^\\s<>\\]).,;:!?'\"])>?",                          // 8 an address by itself
    "\\*\\*(?=\\S)([\\s\\S]+?)\\*\\*(?!\\*)|(?<!\\w)__(?=\\S)([\\s\\S]+?)__(?!\\w)",  // 9, 10 bold
    "\\*(?=[^\\s*])([^*]+?)\\*(?!\\*)|(?<!\\w)_(?=\\S)([^_]+?)_(?!\\w)",              // 11, 12 italic
    "~~(?=\\S)([\\s\\S]+?)~~",                                                       // 13 struck out
    "==(?=\\S)([\\s\\S]+?)==",                                                       // 14 marked
    "\\{(\\d{1,2}|[XWUBRGCTSQE]|[2CWUBRG]\\/[WUBRGP])\\}",                               // 15 mana
  ].join("|"), "g");

  function inline(text, ctx = {}) {
    const out = [];
    let at = 0, m;
    const re = new RegExp(INLINE.source, "g"), plain = t => { if (t) out.push(...cards(t, ctx, out.length || at ? null : ctx.start)); };
    while ((m = re.exec(text))) {
      plain(text.slice(at, m.index));
      at = re.lastIndex;
      const deeper = t => inline(t, { ...ctx, start: true });
      if (m[1]) out.push(m[1]);
      else if (m[2]) out.push(["code", {}, [m[3].trim()]]);
      else if (m[4]) out.push(["note", { to: ctx.find ? ctx.find(m[4]) : null }, [(m[5] || m[4].replace(/^\[C\] ?/, "")).trim()]]);
      else if (m[7] !== undefined) { const ok = /^https?:\/\//i.test(m[7]); out.push(ok ? ["a", { href: m[7] }, inline(m[6] || m[7], {})] : ["span", {}, inline(m[6], ctx)]); }
      else if (m[8]) out.push(["a", { href: m[8] }, [m[8].replace(/^https?:\/\/(www\.)?/, "").replace(/\/$/, "")]]);
      else if (m[9] || m[10]) out.push(["strong", {}, deeper(m[9] || m[10])]);
      else if (m[11] || m[12]) out.push(["em", {}, deeper(m[11] || m[12])]);
      else if (m[13]) out.push(["s", {}, inline(m[13], ctx)]);
      else if (m[14]) out.push(["mark", {}, inline(m[14], ctx)]);
      else if (m[15]) out.push(["mana", { of: m[15] }, [m[15]]]);
    }
    plain(text.slice(at));
    return out;
  }

  // Card names in running text. One of a single word is a card when it's written like a name: with a capital, and not only because it
  // starts a sentence. "Pull ahead on turn four" isn't about Pull.
  function cards(text, ctx, start) {
    if (!ctx.cards || !ctx.cards.length) return [text];
    if (!ctx.cardRe) ctx.cardRe = new RegExp(`(?<![\\w'’])(${ctx.cards.map(c => c.replace(/[.*+?^${}()|[\]\\]/g, "\\$&").replace(/'/g, "['’]")).join("|")})(?![\\w]|['’][a-rt-z])`, "gi");
    const out = [];
    let at = 0, m;
    ctx.cardRe.lastIndex = 0;
    while ((m = ctx.cardRe.exec(text))) {
      const name = m[1], before = text.slice(0, m.index), one = !/[ -]/.test(name);
      const opens = /(^|[.!?:;]["”’)]?\s+|\n)$/.test(before) && !(before === "" && start);
      if (one && (name[0] === name[0].toLowerCase() || opens)) continue;
      if (m.index > at) out.push(text.slice(at, m.index));
      out.push(["card", { name: name.toLowerCase().replace(/’/g, "'") }, [name]]);
      at = m.index + name.length;
    }
    if (at < text.length) out.push(text.slice(at));
    return out;
  }

  // ---------------------------------------------------------------------------------------- line by line
  function cells(line) {
    const out = [""], s = line.trim().replace(/^\|/, "").replace(/\|\s*$/, "");
    let code = false, link = 0;
    for (let i = 0; i < s.length; i++) {
      const c = s[i];
      if (c === "\\" && s[i + 1] === "|") { out[out.length - 1] += "|"; i++; continue; }
      if (c === "`") code = !code;
      if (s.startsWith("[[", i)) link++;
      if (s.startsWith("]]", i) && link) link--;
      if (c === "|" && !code && !link) out.push(""); else out[out.length - 1] += c;
    }
    return out.map(x => x.trim());
  }

  function blocks(lines, ctx = {}) {
    const out = [];
    let i = 0;
    while (i < lines.length) {
      const line = lines[i];
      let m;
      if (!line.trim()) { i++; continue; }
      if (/^\s*<!--/.test(line)) { while (i < lines.length && !/-->/.test(lines[i])) i++; i++; continue; }
      if ((m = /^(\s{0,3})(```+|~~~+)\s*(\S*)/.exec(line))) {
        const body = [];
        for (i++; i < lines.length && !lines[i].trim().startsWith(m[2]); i++) body.push(lines[i]);
        i++;
        out.push(["pre", {}, [body.join("\n")]]);
        continue;
      }
      if ((m = /^(#{1,6})\s+(.+?)\s*#*\s*$/.exec(line))) { out.push([`h${m[1].length}`, { text: m[2] }, inline(m[2], ctx)]); i++; continue; }
      if (RULE.test(line)) { out.push(["hr", {}, []]); i++; continue; }
      if (/^\s{0,3}>/.test(line)) {
        const body = [];
        for (; i < lines.length && lines[i].trim() && (/^\s{0,3}>/.test(lines[i]) || !starts(lines[i])); i++) body.push(lines[i].replace(/^\s{0,3}>\s?/, ""));
        const call = /^\[!(\w+)\][+-]?\s*(.*)$/.exec(body[0] || "");
        out.push(call ? ["callout", { kind: call[1].toLowerCase(), title: call[2] || call[1] }, blocks(body.slice(1), ctx)] : ["blockquote", {}, blocks(body, ctx)]);
        continue;
      }
      if (line.includes("|") && i + 1 < lines.length && ROW.test(lines[i + 1])) {
        const head = cells(line), side = cells(lines[i + 1]).map(c => (/^:-+:$/.test(c) ? "center" : /-:$/.test(c) ? "right" : null)), rows = [];
        for (i += 2; i < lines.length && lines[i].trim() && lines[i].includes("|"); i++) rows.push(cells(lines[i]));
        out.push(["table", { side, words: [head, ...rows] }, [head.map(c => inline(c, { ...ctx, start: true })), ...rows.map(r => head.map((_, k) => inline(r[k] || "", { ...ctx, start: true })))]]);
        continue;
      }
      if (ITEM.test(line)) { const [node, next] = list(lines, i, ctx); out.push(node); i = next; continue; }
      const para = [line];
      for (i++; i < lines.length && lines[i].trim() && !starts(lines[i]) && !(lines[i].includes("|") && ROW.test(lines[i + 1] || "")); i++) para.push(lines[i]);
      out.push(["p", {}, broken(para, ctx)]);
    }
    return out;
  }
  const starts = l => /^\s{0,3}(#{1,6}\s|>|```|~~~)/.test(l) || RULE.test(l) || (ITEM.test(l) && !/^\s*\d+[.)]/.test(l)) || /^\s*1[.)]\s/.test(l);
  // Lines of one paragraph run on, except where one ends in two spaces or a backslash.
  function broken(lines, ctx) {
    const out = [];
    let held = "";
    lines.forEach((l, k) => {
      const last = k === lines.length - 1, hard = !last && /( {2,}|\\)$/.test(l);
      held += l.trim().replace(/\\$/, hard ? "" : "\\");
      if (hard) { out.push(...inline(held, ctx), ["br", {}, []]); held = ""; } else if (!last) held += " ";
    });
    return [...out, ...inline(held, ctx)];
  }
  const width = s => s.replace(/\t/g, "    ").length;
  function list(lines, i, ctx) {
    const first = ITEM.exec(lines[i]), base = width(first[1]), many = /\d/.test(first[2]), items = [];
    let loose = false;
    while (i < lines.length) {
      const m = ITEM.exec(lines[i]);
      if (!m || width(m[1]) < base || width(m[1]) > base + 1 || /\d/.test(m[2]) !== many || RULE.test(lines[i])) break;
      const inner = [m[4]], deep = width(m[1]) + m[2].length + 1;
      for (i++; i < lines.length; i++) {
        const l = lines[i], blank = !l.trim();
        if (blank) {
          const next = lines.slice(i + 1).find(x => x.trim());
          if (next === undefined || width(/^\s*/.exec(next)[0]) < deep && !(ITEM.test(next) && width(/^\s*/.exec(next)[0]) >= base)) break;
          if (width(/^\s*/.exec(next)[0]) < deep) { loose = true; break; }
          inner.push("");
          continue;
        }
        const w = width(/^\s*/.exec(l)[0]);
        if (w < deep && (starts(l) || ITEM.test(l))) break;
        inner.push(w >= deep ? l.replace(/\t/g, "    ").slice(Math.min(w, deep)) : l.trim());
      }
      while (i < lines.length && !lines[i].trim() && lines.slice(i).some(x => x.trim()) && loose) i++;
      const task = /^\[([ xX])\]\s+/.exec(inner[0]);
      if (task) inner[0] = inner[0].slice(task[0].length);
      const kids = blocks(inner, { ...ctx, start: true });
      items.push(["li", task ? { task: task[1] !== " " } : {}, kids.length && kids[0][0] === "p" ? [...kids[0][2], ...kids.slice(1)] : kids]);
    }
    return [[many ? "ol" : "ul", many && first[2].replace(/\D/g, "") !== "1" ? { start: first[2].replace(/\D/g, "") } : {}, items], i];
  }
  const read = (text, ctx = {}) => blocks(String(text).replace(/\r/g, "").split("\n"), ctx);
  return { read, inline };
})();
if (typeof module !== "undefined") module.exports = Md;
