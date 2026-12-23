// ---------- text to nodes: markdown, links, choices, report cards ----------
// Before you change this, read docs/dev/chat.md.
// md(text): the few markdown forms members write (tables, **bold**, `code`, # headings, lists, ``` fences) as DOM nodes.
// Links: [text](http(s) url) and bare http(s) URLs; anything else stays text.
// shortcut: no nested inline marks beyond bold-around-code, lists nest one level, no list continuation lines.
// @name of a team member (only at a word start, whole names) becomes a chip that opens their chat.
// The chip itself: it navigates like a link (route() selects the member), so Back returns to the chat it was in.
const mention = (name, text, t) => h("button", { type: "button", class: "mention", onclick: () => { location.hash = `#/teams/${t || team}/chat/${name}`; } }, text);
function mentions(p, list = members, id) {  // list, id: another team's members and id
  return p.split(/((?:^|(?<=\W))@\w+(?:-\w+)*)/).map(t => {
    const m = t[0] === "@" && list.find(x => x.name === t.slice(1) && listedIn(x, id || team));  // a fired member is plain text
    return m ? mention(m.name, t, id) : t;
  });
}
function link(href, text) { return h("a", { class: "ext", href, target: "_blank", rel: "noopener noreferrer" }, text); }
function inline(s, flat) {  // odd parts are what the split captured; the rest is plain text. flat: inside a button, so links and @names stay words
  return s.split(/(`[^`\n]+`|\*\*[^*\n]+?\*\*|\[[^\]\n]+\]\(https?:\/\/(?:[^\s()]|\([^\s()]*\))+\)|https?:\/\/[^\s<>]+)/).map((p, i) => {
    if (p[0] === "`" && p.length > 2) return el("code", "", p.slice(1, -1));
    if (p.startsWith("**") && p.length > 4) return h("b", null, inline(p.slice(2, -2), flat));
    const m = i % 2 && p.match(/^\[([^\]]+)\]\((https?:\/\/.+)\)$/);
    if (m) return flat ? m[1] : link(m[2], m[1]);
    if (flat) return p;
    if (i % 2 && /^https?:\/\/./.test(p)) {  // trailing punctuation is not part of the URL; ")" only if the URL has no "("
      const u = p.replace(p.includes("(") ? /[.,:;!?'"\]*_>]+$/ : /[.,:;!?'"\]*_>)]+$/, "");
      return [link(u, u), p.slice(u.length)];
    }
    return mentions(p);
  }).flat(2);
}
// A plugin's words in the chat (coteam.tokens, docs/dev/plugins.md). They are put into what md() drew, so a chat drawn before the
// plugin set them ends up the same, and dropping them gives the plain nodes back. With none set the log is untouched.
const tokenSets = new Map();  // plugin id -> {rec, re (global), draw, under}
const TOKEN_EDGE = /[\p{L}\p{N}_\/-]/u;  // a match beside one of these is part of something longer (SHOP-36-x, feature/SHOP-36)
const TOKEN_MAX = 60;  // different words of one message that become tokens: thousands would be as many nodes and lines
const TOKEN_MATCHES = 300;  // matches of one message looked at, repeats too: one key 24,000 times would be 24,000 nodes
const TOKEN_SKIP = ".meta, .acts, .thumbs, .under, .rc, .original, .quote, .tok, button, code, pre, a";  // not plain text
// What `text` becomes, or null: the plugins' matches in it, in order, the first of two that overlap. whole: text is a bare URL, taken only as a whole.
function tokensIn(text, whole, took, msg) {  // msg: what one message has used up so far (words, nodes, left) and its chat
  const found = [];
  for (const set of tokenSets.values()) for (const m of text.matchAll(set.re)) {
    if (msg.left <= 0) break;
    const end = m.index + m[0].length;
    if (!m[0] || (whole ? m[0] !== text : TOKEN_EDGE.test(text[m.index - 1] || "") || TOKEN_EDGE.test(text[end] || ""))) continue;
    msg.left--;
    found.push({ at: m.index, end, set });
  }
  const out = [];
  let done = 0;
  for (const { at, end, set } of found.sort((a, b) => a.at - b.at)) {
    const word = text.slice(at, end);
    if (at < done || msg.words.size >= TOKEN_MAX && !msg.words.has(word)) continue;
    let node = null;
    try { node = set.draw(word, msg.chat); } catch (e) { plugBad(set.rec, e, "tokens draw"); }
    if (!(node instanceof Node) || node.parentNode || msg.nodes.has(node)) continue;  // a node handed out twice would move, and a word vanish
    msg.nodes.add(node);
    out.push(text.slice(done, at), node);
    msg.words.add(word);
    done = end;
    if (!took.has(set)) took.set(set, []);
    took.get(set).push(word);
  }
  return done ? [...out, text.slice(done)].filter(x => x !== "") : null;
}
// Puts the tokens into one drawn message (or a status panel's notes); under: then each plugin's `under` adds its node below the text.
// chat: {team, member} it belongs to, kept on the node: it is redrawn here when a set changes, open or not.
function tokenize(root, under = true, chat = root._chat) {
  root._chat = chat;
  if (!tokenSets.size) return;
  const took = new Map(), msg = { words: new Set(), nodes: new Set(), left: TOKEN_MATCHES, chat }, sel = getSelection(), held = n => sel && !sel.isCollapsed && sel.containsNode?.(n, true);
  const put = (n, got) => {  // one wrapper per replaced node: untoken() puts that node back
    if (!got) return;
    const w = h("span", { class: "tok" }, got);
    w._was = n; n.replaceWith(w);
  };
  const walk = from => {
    for (const n of [...from.childNodes]) {
      // shortcut: a selected piece keeps its plain text until the message is drawn again; it would lose the selection
      if (held(n) && !n.childNodes?.length) continue;
      if (n.nodeType === 3) put(n, tokensIn(n.textContent, false, took, msg));
      else if (n.matches("a.ext") && n.textContent === n.getAttribute("href")) { if (!held(n)) put(n, tokensIn(n.textContent, true, took, msg)); }
      else if (!n.matches(TOKEN_SKIP)) walk(n);
    }
  };
  walk(root);
  if (!under || !took.size) return;
  const box = el("div", "under");
  for (const [set, words] of took) {
    try { const node = set.under?.(words, chat); if (node instanceof Node) box.append(node); } catch (e) { plugBad(set.rec, e, "tokens under"); }
  }
  if (box.firstChild) root.insertBefore(box, root.querySelector(":scope > .thumbs"));  // below the text, outside "Show more"'s fold
}
function untoken(root) {
  for (const w of [...root.querySelectorAll(".tok")]) w.replaceWith(w._was);
  root.querySelector(":scope > .under")?.remove();
}

// Copy: navigator.clipboard, else a temporary textarea (the Mac app's WKWebView may not offer it).
async function copyText(t) {
  try { await navigator.clipboard.writeText(t); return; } catch (e) {}
  const ta = h("textarea", { style: "position:fixed;opacity:0" }); ta.value = t;
  document.body.append(ta); ta.select();
  try { if (!document.execCommand("copy")) throw 0; } finally { ta.remove(); }
}
function codeBox(code) {
  const b = el("button", "copy", "Copy"); b.type = "button";
  b.onclick = async () => {
    try { await copyText(code); b.textContent = "Copied"; } catch (e) { b.textContent = "Failed"; }
    setTimeout(() => { b.textContent = "Copy"; }, 1500);  // a detached button (chat re-rendered) is harmless
  };
  return h("div", { class: "codebox" }, h("pre", null, el("code", "", code)), b);
}
// An agent's ```choice block: a question, then 2+ "- " options, at most one ending " (recommended)". null: not that, so it stays a code block.
function choiceOf(lines) {
  const [q, ...rest] = lines.map(l => l.trim()).filter(Boolean);
  if (!q || q.startsWith("- ") || rest.length < 2 || !rest.every(l => l.startsWith("- "))) return null;
  const options = rest.map(l => {
    const all = l.slice(2).trim(), text = all.replace(/ \(recommended\)$/, "");
    return { text: text.trim(), rec: text !== all };
  });
  return options.filter(o => o.rec).length > 1 ? null : { q, options };
}
function choiceBox(c) {  // c gets its node and buttons; wireChoices() makes them answer
  c.buttons = c.options.map(o => h("button", { type: "button", class: o.rec && "recommended" }, h("span", null, inline(o.text, true)), o.rec && el("span", "rec", "recommended")));
  return c.node = h("fieldset", { class: "choice", "aria-label": c.q }, h("div", { class: "q" }, inline(c.q)), c.buttons);
}

// labels (status notes only): a "**Label:** text" or "Label: text" line is a two-column row, any other plain line a block of its own.
function labelOf(l) {
  const m = /^\*\*([^\s*:]+(?: [^\s*:]+){0,2}):\*\* +(\S.*)$/.exec(l);
  if (m) return m;
  const p = /^(needs you)\s*:\s*(\S.*)$/i.exec(l)  // any spacing, as needsOf takes it
    || /^(?![-#|>*\s]|\d+[.)] )([^*[]+?): +(\S.*)$/.exec(l);  // up to the first ": "; no "[", so a link's caption isn't cut
  if (!p) return null;
  // short: 3 words and 32 characters beside a "(note)", 48 with it; sentence punctuation, a URL or a cut "(" or code span means prose
  const short = p[1].replace(/\([^()]*\)/g, " ").trim();
  return p[1].length <= 48 && short && short.length <= 32 && short.split(/\s+/).length <= 3 && !/[.;,!?] |:\/\/|[()]/.test(short) && p[1].split("`").length % 2 ? p : null;
}
function md(text, labels, asks) {  // asks: a list that gets the ```choice blocks, drawn as buttons; without it they are code
  const lines = text.split("\n"), out = [];
  let buf = [], i = 0;
  const flush = () => { if (buf.length) out.push(inline(buf.join("\n"))); buf = []; };
  const cells = row => row.replace(/`[^`]*`/g, m => m.replace(/\|/g, "\0")).trim().replace(/^\||\|$/g, "").split("|").map(c => c.replace(/\0/g, "|").trim());
  const isSep = l => l != null && l.includes("|") && /^\s*\|?\s*:?-+:?\s*(\|\s*:?-+:?\s*)*\|?\s*$/.test(l);
  const item = /^(\s*)([-*]|\d+\.) +(.*)/;
  while (i < lines.length) {
    const l = lines[i];
    let m;
    if (l.startsWith("```")) {
      flush(); const code = [];
      for (i++; i < lines.length && !lines[i].startsWith("```"); i++) code.push(lines[i]);
      const ask = asks && lines[i]?.trim() === "```" && l.slice(3).trim() === "choice" && choiceOf(code);  // an unclosed fence stays code
      i++;
      if (ask) asks.push(ask);
      out.push(ask ? choiceBox(ask) : codeBox(code.join("\n")));
    } else if (l.includes("|") && isSep(lines[i + 1])) {
      flush(); const al = cells(lines[i + 1]).map(c => c.endsWith(":") ? (c.startsWith(":") ? "center" : "right") : "");
      const row = (tag, r) => h("tr", null, cells(r).map((c, j) => h(tag, { style: al[j] && `text-align:${al[j]}` }, inline(c))));
      const rows = []; i += 2;
      while (i < lines.length && lines[i].includes("|") && lines[i].trim()) rows.push(row("td", lines[i++]));
      out.push(h("div", { class: "tbl" }, h("table", null, h("thead", null, row("th", l)), h("tbody", null, rows))));
    } else if ((m = /^#{1,3} +(.*)/.exec(l))) {
      flush(); out.push(h("div", null, h("b", null, inline(m[1])))); i++;
    } else if (labels && (m = labelOf(l))) {
      flush(); const need = m[1].toLowerCase() === "needs you" && needsOf(l);
      out.push(h("div", { class: need ? "kv kvyou" : "kv" }, h("b", { class: "k" }, inline(m[1])), h("div", { class: "v" }, inline(m[2])))); i++;
    } else if (item.test(l)) {
      flush(); const items = [];
      for (; i < lines.length && (m = item.exec(lines[i])); i++) {
        const sub = m[1].length >= 2 && items.length;
        if (!sub && items.length && items[0].o !== /\d/.test(m[2])) break;  // bullets then numbers: a new list
        (sub ? items[items.length - 1].kids : items).push({ n: m[3], o: /\d/.test(m[2]), kids: [] });
      }
      const list = its => h(its[0].o ? "ol" : "ul", null, its.map(x => h("li", null, inline(x.n), x.kids && x.kids.length ? list(x.kids) : null)));
      out.push(list(items));
    } else if (labels) {
      if (l.trim()) out.push(h("div", { class: "ln" }, inline(l)));
      i++;
    } else { buf.push(l); i++; }
  }
  flush();
  return out.flat();
}

// A report of finished work starts with labelled lines (the member prompt asks for them): the chat shows those as a card.
const REPORT = /^(Branch|Commit|Tests|Screenshots|Not checked):(.*)$/;
function reportOf(text) {  // {Branch, ..., rest}, or null: no Branch or Commit among its first lines
  const lines = text.split(/\r?\n/), r = {};
  let i = 0;
  for (; i < lines.length; i++) {
    const [, k, raw = ""] = REPORT.exec(lines[i]) || [];
    let v = raw.trim();
    if (k === "Branch" || k === "Commit") v = v.replace(/^`(.*)`$/, "$1");
    if (!k || k in r || !v || k === "Branch" && /\s/.test(v) || k === "Commit" && !/^[0-9a-f]{7,40}$/i.test(v)) break;
    r[k] = v;
  }
  r.rest = lines.slice(i).join("\n").replace(/^\n+/, "").trimEnd();
  return r.Branch || r.Commit ? r : null;
}
// {ok} or {bad}, with the skipped count, from a test run's summary; null: wording not known for sure, so it is shown as written.
// Green only when no other failure is mentioned: a false green is the one thing the badge must never do.
// shortcut: one unittest run or one "X passed, Y failed"; add wordings when members use others
function testResult(s) {
  const clean = !/fail|error|crash|abort|timed?[ -]?out|interrupt/i.test(
    s.replace(/\bexpected failures=\d+|(?<!\d[/.,]|of )\b0 (failed|failures?|errors?)\b/g, ""));
  const all = re => [...s.matchAll(re)];
  const skipped = +(/\bskipped=(\d+)/.exec(s)?.[1] ?? /\b(\d+) skipped\b/.exec(s)?.[1] ?? 0);
  const ran = all(/\bRan (\d+) tests?\b/g);
  if (ran.length > 1) return null;  // several runs: which one counts?
  if (ran.length) {
    const n = +ran[0][1], failed = /\bFAILED \(([^)]*)\)/.exec(s);
    if (failed) {
      const k = [...failed[1].matchAll(/(?:^|, )(?:failures|errors|unexpected successes)=(\d+)/g)].reduce((a, m) => a + +m[1], 0);
      return k ? { bad: `${k} of ${n} failed`, skipped } : null;
    }
    const expected = +(/\bexpected failures=(\d+)/.exec(s)?.[1] ?? 0);  // they failed, as the test said they would
    return /\bOK\b/.test(s) && clean ? { ok: `${n - skipped - expected} passed`, skipped } : null;
  }
  const count = word => {  // not the "214" of "212/214 passed", "2 of 214 failed" or "1,214 passed"
    const m = all(new RegExp(`(?<!\\d[/.,]|of )\\b(\\d+) ${word}\\b`, "g"));
    return m.length > 1 ? NaN : m.length ? +m[0][1] : null;
  };
  const passed = count("passed"), failed = count("failed"), errors = count("errors?");
  if (passed === null || [passed, failed, errors].some(Number.isNaN)) return null;
  if (failed + errors) return { bad: `${failed + errors} of ${passed + failed + errors} failed`, skipped };
  return passed && clean ? { ok: `${passed} passed`, skipped } : null;
}
// A screenshot the page may load (an upload, or one of the team's files): showThumbs() puts it in place of the path chip.
// Another team's upload looks the same and is a 404: then the path is shown, not a dead link.
const shot = path => { const a = thumb({ path, upload: true }, el("span", "rc-chip path", path)); a.title = path; a.append(el("span", "", fileName(path))); return a; };
// A Tests line testResult can't read is the member's words: the page's font, `code` as code. A code span the cut opened is closed;
// a stray backtick, with none past the cut, stays as written.
function proseTests(s) {
  let cut = s.slice(0, 60);
  if (s.indexOf("`", 60) >= 0 && cut.split("`").length % 2 === 0) cut = cut.endsWith("`") ? cut.slice(0, -1) : cut + "`";
  return h("span", { class: "rc-chip prose", title: s }, el("i", "", "Tests"), h("span", null, inline(cut, true), s.length > 60 && "…"));
}
function reportCard(r, ts) {
  const t = r.Tests && testResult(r.Tests), sha = r.Commit && el("span", "", r.Commit.slice(0, 7));
  const copy = async () => {
    try { await copyText(r.Commit); sha.textContent = "Copied"; } catch (e) { sha.textContent = "Failed"; }
    setTimeout(() => { sha.textContent = r.Commit.slice(0, 7); }, 1500);
  };
  const tests = !r.Tests ? null : !t ? proseTests(r.Tests)
    : h("span", { class: `rc-chip t${t.bad ? " bad" : ""}`, title: r.Tests }, h("span", { class: `st ${t.bad ? "failed" : "done"}`, "aria-hidden": "true" }), t.bad || t.ok, t.skipped > 0 && el("i", "", `${t.skipped} skipped`));
  const shots = (r.Screenshots || "").split(", ").map(p => p.trim().replace(/^`(.*)`$/, "$1")).filter(Boolean).map(path => {
    if (IMG.test(path) && UPLOAD.test(`- ${path}`)) return shot(path);
    const chip = el("span", "rc-chip path", path);
    if (IMG.test(path)) thumbWait.push({ chip, path, ts });
    return chip;
  });
  const row = [r.Branch && h("span", { class: "rc-chip" }, lineIcon(12, "M3 1.5v9M3 7.5c0-2 6-1 6-4M9 1.5v2"), r.Branch),
    r.Commit && h("button", { class: "rc-chip", type: "button", title: `Copy the full sha: ${r.Commit}`, "aria-label": `Copy commit ${r.Commit}`, onclick: copy }, sha, lineIcon(12, "M4.5 4.5h6v6h-6zM2 7.5h-.5v-6h6V2")),
    tests];
  return h("div", { class: "rc" }, h("div", { class: "rc-row" }, row), shots.length > 0 && h("div", { class: "rc-shots" }, shots),
    r["Not checked"] && h("div", { class: "rc-nc" }, el("b", "", "Not checked:"), ` ${r["Not checked"]}`));
}
// The card, the rest of the report, and a button that shows the message as it was written instead.
function reportParts(r, text, ts) {
  const b = h("button", { class: "small more orig", type: "button", title: "Show the message as it was written", onclick: () => {
    b.textContent = b.closest(".entry").classList.toggle("as-written") ? "Card" : "Original";
  } }, "Original");
  return [reportCard(r, ts), h("div", { class: "body" }, md(r.rest, false, r.asks)), el("div", "original", text), b];
}
