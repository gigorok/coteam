// Jira (README.md here), the page part: an item on the status bar, the list of tickets above it, "Give to…" and the notifications.
// Only the `coteam` object is used. Every title and name the program sends is Jira's text: it goes into h()/el() as text only.
// Copied from the GitLab plugin's page and on purpose not shared with it: plugins stand alone. A fix there belongs here too.
// Before you change this, read docs/dev/plugins.md.
// shortcut: state is asked every 10th tick (and on opening), so the bar is up to 30 s behind, more while the window is hidden.
const EVERY = 10;

const link = url => { try { const u = new URL(url); return u.protocol === "https:" ? u.href : null; } catch (e) { return null; } };
const count = (n, what) => `${n} ${what}${n === 1 ? "" : "s"}`;
const doing = r => r.category === "indeterminate";
const hasNews = r => !!(r.assigned || r.was || r.comments > 0 || r.activity);
const news = r => [r.assigned && "assigned to you", r.was && `was ${r.was}`, r.comments > 0 && count(r.comments, "new comment"), r.activity && "new activity"].filter(Boolean).join(", ");
const clock = iso => {
  const d = new Date(iso), t = d.toLocaleTimeString([], { hour: "2-digit", minute: "2-digit" });
  return d.toDateString() === new Date().toDateString() ? t : `${d.toLocaleDateString([], { month: "short", day: "numeric" })}, ${t}`;
};

// what the bar says, from a `state` answer (null: none yet). parts: text, or [class, text] that a narrow window hides
export function summary(s) {
  const say = (tone, more, ...parts) => ({ tone, parts: ["Jira: ", ...parts], ...more });
  if (!s) return say("stale", {}, "…");
  if (s.problem) return say("stale", { off: true }, s.problem === "acli" ? "acli not found" : "not logged in");
  const n = s.rows.length, many = count(n, "ticket");
  if (!s.ok && s.since) return s.last ? say("stale", { off: true, down: true }, ["tail", `${many}, `], `as of ${clock(s.last)}`) : say("stale", { off: true, down: true }, "not answering");
  if (!s.last) return say("stale", {}, "…");
  if (!n) return say("stale", {}, "no tickets");
  const fresh = s.rows.filter(hasNews).length, going = s.rows.filter(doing).length;
  if (fresh) return say("news", { mark: "st unread", bold: `${fresh} new` }, ["all", `${many},`]);
  return say("", {}, many, ...going ? [["tail", `, ${going} in progress`]] : []);
}

export default function (coteam) {
  const { h, el } = coteam;
  let s = null, ticks = 0, open = false, pick = null, held = null, busy = null, drawn = "";
  const shown = {};  // {row key: newest news id the list has shown since it was opened}, what `seen` marks
  const button = h("button", { type: "button", class: "ji", "aria-expanded": "false", "aria-haspopup": "dialog", onclick: () => open ? close() : show() });
  const head = h("div", { class: "jih" }), main = h("div", { class: "jimain" });
  const panel = h("div", { class: "jip", role: "dialog", "aria-label": "Jira tickets", hidden: true }, head, main);
  const wrap = h("span", { class: "ji-wrap", onkeydown: e => keys(e) }, button, panel);
  coteam.add("status", wrap);
  const tickets = titlesInChat(coteam, wrap);

  // while the list is open, the news there was when it was opened stays
  const keep = r => {
    const k = held?.get(r.key);
    return k ? { ...r, assigned: r.assigned || k.assigned, was: k.was || r.was, comments: Math.max(r.comments || 0, k.comments || 0), activity: r.activity || k.activity } : r;
  };
  const hold = () => s?.rows.forEach(r => held.set(r.key, keep(r)));
  // rows with news first, as the program sends them: a held row does not drop away once it counts as seen
  const rows = () => (s?.rows || []).map(keep).sort((a, b) => hasNews(b) - hasNews(a));

  function drawBar() {
    const m = summary(s && { ...s, rows: rows() });
    button.className = `ji ${m.tone}`;
    button.replaceChildren(...[m.mark && el("i", m.mark), m.off && el("i", "off"),
      h("span", null, ...m.parts.map(p => Array.isArray(p) ? el("span", p[0], p[1]) : p)), m.bold && el("b", "", m.bold)].filter(Boolean));
  }
  async function refresh() {
    // one at a time: an older answer must not overwrite a newer one
    while (busy) await busy.catch(() => {});
    busy = coteam.call("state");
    try { s = await busy; } finally { busy = null; }
    drawBar(); if (open && !pick) drawList();
    tickets.follow(s);
  }
  async function announce() {
    // a hidden browser tab would take the events from a window the human sees; the Mac app's one window announces while hidden too
    if (document.hidden && !window.webkit?.messageHandlers?.notify) return;
    const got = await coteam.call("events");
    for (const [i, e] of got.events.entries()) {
      const more = got.more > 0 && i === got.events.length - 1 ? `, and ${got.more} more` : "";  // in the title, which a toast doesn't cut
      const what = e.kind === "comment" ? count(e.count || 1, "new comment") : e.kind === "assigned" ? "assigned to you" : "status changed";
      coteam.notify(`Jira: ${what}${more}`, e.kind === "status" ? `${e.key} → ${e.status}: ${e.title}` : `${e.key} ${e.title}`);
    }
  }
  const look = coteam.poll(async () => { await refresh(); });

  // ---------- the list ----------
  async function show() {
    open = true; pick = null; panel.hidden = false; button.setAttribute("aria-expanded", "true"); drawn = "";
    Object.keys(shown).forEach(k => delete shown[k]);
    held = new Map(); hold();
    drawList(); focusRow(0);
    await coteam.guard(async () => {
      await refresh();
      if (!open) return;
      hold();
      await coteam.call("seen", shown);
    })();
  }
  function close(back = true) {
    if (!open) return;
    open = false; pick = null; panel.hidden = true; held = null; button.setAttribute("aria-expanded", "false");
    if (back) button.focus();
    // what was drawn is seen, also what a later refresh drew; then the state, so the bar does not show the old count
    coteam.guard(async () => { if (Object.keys(shown).length) await coteam.call("seen", { ...shown }); })().then(() => look());
  }
  const links = () => [...main.querySelectorAll(".jir > a, .jir > .nolink")];
  const focusRow = i => (links()[i] || button).focus();
  // a quiet row's "Give to…" is hidden until the row has the focus, and a hidden button takes none: the row first
  function focusOn(key) {
    const n = [...main.querySelectorAll("[data-k]")].find(x => x.dataset.k === key);
    n?.closest(".jir").querySelector("a, .nolink").focus({ preventScroll: true });
    n?.focus({ preventScroll: true });
    return !!n;
  }
  function row(r) {
    const url = link(r.url), said = news(r);
    const inner = [el("i", hasNews(r) ? "st unread" : doing(r) ? "jm" : "st idle"),
      h("span", { class: "t" }, el("span", "num", r.key), el("span", "ti", r.title)), el("span", "pr", r.priority || ""),
      h("span", { class: "s" }, el("b", "", r.status), said && el("span", "news", said), el("span", "also", r.type || ""))];
    const main_ = url ? h("a", { href: url, target: "_blank", rel: "noopener noreferrer", "data-k": r.key, title: `Open ${r.key} in Jira` }, ...inner)
      : h("div", { class: "nolink", tabindex: "0", "data-k": r.key }, ...inner);
    return h("li", { class: `jir${hasNews(r) ? " act" : ""}` }, main_,
      url && h("button", { type: "button", class: "small give", "data-k": `give ${r.key}`, onclick: () => give(r) }, "Give to…"));
  }
  function drawList() {
    const list = rows(), m = summary(s);
    const sig = JSON.stringify([s, list]);
    if (sig === drawn) return;
    drawn = sig;
    head.replaceChildren(el("b", "", "Jira"), el("span", "muted", [s?.site, s?.last && `as of ${clock(s.last)}`].filter(Boolean).join(", ")));
    const at_ = document.activeElement, key = main.contains(at_) ? at_.dataset.k : null, top = main.querySelector(".body")?.scrollTop || 0;
    const group = (name, of) => of.length ? [h("h3", null, `${name} `, el("span", "", String(of.length))), h("ul", null, ...of.map(row))] : [];
    const none = s?.problem === "acli" ? ["acli not found", "Install acli, Atlassian's command line tool, then run acli jira auth login."]
      : s?.problem === "login" ? ["Not logged in", "Run acli jira auth login in a terminal."]
      : !s?.last ? m.down ? ["Not answering", "Jira has not answered yet."] : ["Not read yet", "The first look at Jira is under way."]
      : ["No open tickets", "The open tickets assigned to you show here."];
    const foot = m.down && s.last ? [h("div", { class: "foot" }, el("i", "off"), h("span", null, `Not answering since ${clock(s.since)}. This is what was there last.`))] : [];
    const was = key ? links().indexOf(at_.closest(".jir").querySelector("a, .nolink")) : -1;
    const drawsRows = list.length && !s.problem;
    if (drawsRows) for (const r of list) if (r.newest) shown[r.key] = r.newest;  // only what is read counts as seen
    main.replaceChildren(drawsRows ? h("div", { class: `body${m.down ? " stale" : ""}` }, ...group("In progress", list.filter(doing)), ...group("To do", list.filter(r => !doing(r))))
      : h("p", { class: "none" }, el("b", "", none[0]), none[1]), ...foot);
    const body = main.querySelector(".body");
    if (body) body.scrollTop = top;
    if (!key) return;
    if (!focusOn(key)) focusRow(Math.min(was, links().length - 1));  // gone: the nearest row, or the bar's button, so Escape still closes
  }

  // ---------- "Give to…": a team, then a member; typing finds a member in any team ----------
  // `pick` is one step's object: a close, a step back or another ticket replaces it, and a late `describe` answer is dropped
  function give(r) {
    pick = { r, team: null, q: "", on: 0, was: links().findIndex(n => n.dataset.k === r.key) };
    drawn = "";
    drawPick();
  }
  function options() {
    const teams = coteam.teams(), q = pick.q.trim().toLowerCase(), has = x => x.toLowerCase().includes(q);
    const team = pick.team && teams.find(t => t.id === pick.team);
    if (team) return { team, list: [{ back: true }, ...team.members.filter(m => !q || has(m.display) || has(m.name)).map(m => ({ t: team, m }))] };
    if (!q) return { list: teams.map(t => ({ t })) };
    return { list: teams.flatMap(t => t.members.filter(m => has(m.display) || has(m.name) || has(t.name)).map(m => ({ t, m }))), found: true };
  }
  const mark = text => {
    const q = pick.q.trim().toLowerCase(), i = q ? text.toLowerCase().indexOf(q) : -1;
    return i < 0 ? [text] : [text.slice(0, i), el("mark", "", text.slice(i, i + q.length)), text.slice(i + q.length)];
  };
  function choose(o) {
    if (pick.reading) return;  // frozen until the answer: only Escape steps back
    if (o.back) return step(null);
    const team = coteam.teams().find(t => t.id === o.t.id);
    if (!team || o.m && !team.members.some(m => m.name === o.m.name)) return !team && pick.team ? step(null) : drawPick();  // gone meanwhile
    if (!o.m) return step(o.t.id);
    hand(o.t.id, o.m.name);
  }
  // the ticket's text is read now (about a second), then goes into that member's box; nothing is sent
  async function hand(team, name) {
    const mine = pick;
    mine.reading = true; mine.failed = false; drawPick();
    let got;
    try { got = await coteam.call("describe", { key: mine.r.key }); }
    catch (e) { got = null; }
    if (pick !== mine) return;
    mine.reading = false;
    if (typeof got?.text !== "string") { mine.failed = true; return drawPick(); }
    close(false);
    await coteam.guard(async () => coteam.draft(team, name, got.text))();
  }
  // the teams (null) or one team's members, with an empty filter
  function step(team) { pick = { r: pick.r, was: pick.was, team, q: "", on: team ? 1 : 0 }; drawPick(); }
  // a step's frame is built once: rebuilding the input at each letter would break a dead key or an IME
  function frame(team) {
    const r = pick.r;
    pick.input = h("input", { type: "text", role: "combobox", "aria-expanded": "true", "aria-controls": "ji-opts",
      "aria-label": team ? `Member of ${team.name}` : "Team or member", placeholder: team ? `Member of ${team.name}` : "Team or member", autocomplete: "off",
      oninput: e => { pick.q = e.target.value; pick.on = pick.team ? 1 : 0; drawPick(); } });
    pick.opts = h("div", { class: "body opts", id: "ji-opts", role: "listbox", "aria-label": team ? "Members" : "Teams and members" });
    pick.does = el("span", "");
    pick.state = h("span", { class: "nothing", role: "status" });
    main.replaceChildren(
      h("div", { class: "pick" }, h("div", { class: "what" }, el("b", "", `Give ${r.key} to…`), el("span", "ti", r.title)), pick.input),
      pick.opts,
      h("div", { class: "foot" }, h("span", null, h("kbd", null, "↑"), " ", h("kbd", null, "↓"), " ", h("kbd", null, "Enter"), " ", pick.does), pick.state));
    pick.input.focus();
  }
  function drawPick() {
    const { team, list, found } = options();
    if (pick.team && !team) return step(null);  // the team went: not a list of teams under its name
    pick.list = list;  // Enter takes what is drawn, not what a newer list has at that place
    if (!pick.input) frame(team);
    pick.on = Math.max(0, Math.min(pick.on, list.length - 1));
    head.replaceChildren(el("b", "", "Jira"), el("span", "muted", team ? `${team.name}, ${count(team.members.length, "member")}` : found ? `${list.length} found` : count(list.length, "team")));
    const opts = list.map((o, i) => {
      const names = o.t && !o.m && i === pick.on ? o.t.members.map(m => m.display) : null;
      const waits = o.m && (o.m.state === "working" || o.m.state === "queued");
      return h("button", { type: "button", class: i === pick.on ? "opt on" : "opt", id: `ji-opt-${i}`, role: "option", "aria-selected": String(i === pick.on), tabindex: "-1", onclick: () => choose(o) },
        ...o.back ? [el("span", "muted back", "‹ All teams")]
          : o.m ? [el("i", `st ${o.m.state}`), h("b", null, ...mark(o.m.display)), el("span", "muted", team ? (waits ? "working: it waits in the queue" : "") : o.t.name)]
          : [el("b", "", o.t.name), el("span", "muted", names ? `${names.slice(0, 3).join(", ")}${names.length > 3 ? ` and ${names.length - 3} more` : ""} ›` : "›")]);
    });
    pick.opts.replaceChildren(...opts.length ? opts : [el("p", "none", "Nothing found")]);
    pick.opts.setAttribute("aria-busy", String(!!pick.reading));
    pick.input.readOnly = !!pick.reading;
    pick.does.textContent = !team && !found ? "opens the team" : "chooses";
    pick.state.textContent = pick.reading ? "Reading the ticket…" : pick.failed ? "Could not read the ticket. Nothing was put into the box." : "Nothing is sent: the text goes into the message box.";
    pick.state.className = pick.failed ? "nothing failed" : "nothing";
    if (opts.length) pick.input.setAttribute("aria-activedescendant", `ji-opt-${pick.on}`); else pick.input.removeAttribute("aria-activedescendant");
    opts[pick.on]?.scrollIntoView({ block: "nearest" });
  }

  function keys(e) {
    if (e.isComposing) return;
    if (!open) return;
    const by = { ArrowDown: 1, ArrowUp: -1 }[e.key];
    if (e.key === "Escape") {
      e.preventDefault();
      if (!pick) return close();
      if (pick.team) return step(null);
      const { r, was } = pick;
      pick = null; drawList();
      if (!focusOn(`give ${r.key}`)) focusRow(Math.max(0, Math.min(was, links().length - 1)));  // the ticket left meanwhile
    } else if (pick && (by || e.key === "Enter")) {
      e.preventDefault();
      const { list, reading } = pick;
      if (reading) return;  // the highlight stays on who was chosen
      if (by) { pick.on = (pick.on + by + list.length) % (list.length || 1); drawPick(); }
      else if (list[pick.on]) choose(list[pick.on]);
    } else if (by) {
      e.preventDefault();
      const all = links(), at = all.indexOf(document.activeElement?.closest(".jir")?.querySelector("a, .nolink"));
      focusRow(at < 0 ? 0 : Math.max(0, Math.min(all.length - 1, at + by)));
    }
  }

  // a click anywhere else closes it; composedPath, as a redraw replaces what was clicked
  const outside = e => { if (open && !e.composedPath().includes(wrap)) close(false); };
  addEventListener("click", outside, true);
  coteam.on("off", () => removeEventListener("click", outside, true));
  coteam.on("off", tickets.stop);
  coteam.on("tick", async () => {
    tickets.ask();
    if (++ticks % EVERY) return;
    await Promise.all([refresh(), announce()]);
  });
  drawBar();
  look();
}

// ---------- ticket titles in the chat: a key is a quiet link, a line for each under the message, a card on hover and focus ----------
const SHOWN = 4;  // rows of a longer list before "and N more"
const RETRY = 60e3, AGES = { found: 15 * 60e3, done: 24 * 3600e3, missing: 3600e3 };  // how long an answer is good, as the program keeps it
const STORE = "coteam.jira";  // the site and its project keys, so a page load links keys before the program answers
const markOf = d => !d ? ["jk-m none", ""] : d.category === "done" ? ["jk-m done", "✓"] : [d.category === "indeterminate" ? "jk-m doing" : "jk-m", ""];
const said = d => d === false ? "not found, or no access" : "…";

function titlesInChat(coteam, wrap) {
  const { h, el } = coteam;
  let where = { site: "", projects: [] }, out = false, set = "";  // out: not logged in, the links stay and the lines go
  try { where = { site: "", projects: [], ...JSON.parse(localStorage.getItem(STORE)) }; } catch (e) {}
  const known = new Map();  // key: {v: the call's answer, unread, at}
  const near = new Set(), wanted = new Set(), flying = new Set();  // flying: the keys of the call now out
  let timer = 0, gone = false;  // gone: the plugin is off

  const href = key => `https://${where.site}/browse/${key}`;
  const keyLink = (key, cls) => h("a", { class: cls, href: href(key), target: "_blank", rel: "noopener noreferrer", "data-jk": key }, key);
  function apply() {
    const sig = JSON.stringify([where, out]);
    if (sig === set) return;
    set = sig;
    hide();
    if (!/^[A-Za-z0-9.-]+$/.test(where.site) || !where.projects.length) return coteam.tokens();
    const projects = new Set(where.projects);
    coteam.tokens({
      pattern: new RegExp(`https://${where.site.replace(/\./g, "\\.")}/browse/[A-Z][A-Z0-9_]{1,9}-[1-9]\\d{0,6}|\\b[A-Z][A-Z0-9_]{1,9}-[1-9]\\d{0,6}\\b`),
      draw: word => { const key = word.slice(word.lastIndexOf("/") + 1); return projects.has(key.slice(0, key.lastIndexOf("-"))) ? keyLink(key, "jk") : null; },
      under: words => out ? null : list([...new Set(words.map(w => w.slice(w.lastIndexOf("/") + 1)))]),
    });
  }
  function follow(s) {
    out = !!s.problem;
    const site = s.site || where.site, projects = s.projects?.length ? s.projects : site === where.site ? where.projects : [];
    if (site !== where.site) known.clear();
    where = { site, projects };
    try { localStorage.setItem(STORE, JSON.stringify(where)); } catch (e) {}
    apply();
  }

  // ----- the lines: there at once, in rows of one height, so titles arriving move nothing -----
  function list(keys) {
    const box = h("div", { class: "jk-list", role: "list", "aria-label": "Tickets in this message" });
    box.keys = []; box.cells = [];
    const rows = some => some.forEach(key => {
      const c = { key, mark: el("i", "jk-m none"), ti: el("span", "ti"), s: el("span", "s") };
      box.keys.push(key); box.cells.push(c);
      box.append(h("div", { class: "jk-row", role: "listitem" }, c.mark, keyLink(key, "k"), c.ti, c.s));
    });
    const rest = keys.length > SHOWN + 1 ? keys.slice(SHOWN) : [];
    rows(rest.length ? keys.slice(0, SHOWN) : keys);
    if (rest.length) {
      const more = h("button", { class: "jk-more", type: "button", "aria-expanded": "false", onclick: e => {
        more.remove(); rows(rest); paint(box); want(box.keys);
        if (!e.detail) box.querySelectorAll("a.k")[SHOWN].focus();  // pressed by a key: the button that had the focus is gone
      } }, `and ${rest.length} more`);
      box.append(more);
    }
    paint(box);
    watch.observe(box);
    return box;
  }
  function paint(box) {
    for (const c of box.cells) {
      const d = known.get(c.key)?.v, [cls, text] = markOf(d);
      c.mark.className = cls; c.mark.textContent = text;
      c.ti.textContent = d ? d.title : said(d); c.ti.title = "";
      c.ti.className = !d || d.category === "done" ? "ti closed" : "ti";
      c.s.textContent = d ? d.status : "";
    }
  }
  const watch = window.IntersectionObserver ? new IntersectionObserver(seen => {
    for (const x of seen) {
      if (!x.isIntersecting) { near.delete(x.target); continue; }
      near.add(x.target); paint(x.target); want(x.target.keys);
    }
  }, { root: document.getElementById("log"), rootMargin: "100% 0px" }) : { observe() {}, disconnect() {} };

  // ----- asking: what is near the screen, gathered for a moment, one call at a time -----
  const stale = key => {
    const k = known.get(key);
    return !k || Date.now() - k.at > (k.unread ? RETRY : k.v === false ? AGES.missing : k.v.category === "done" ? AGES.done : AGES.found);
  };
  function want(keys) {
    for (const key of keys) if (!flying.has(key) && stale(key)) wanted.add(key);
    if (wanted.size && !timer && !flying.size) timer = setTimeout(send, 300);
  }
  async function send() {
    timer = 0;
    if (out || document.hidden) return;  // asked again by a later tick
    const keys = [...wanted].slice(0, 100), site = where.site;
    keys.forEach(k => { wanted.delete(k); flying.add(k); });
    let got = {};
    try { got = await coteam.call("titles", { keys }); }
    catch (e) {}  // as not read: asked again after RETRY, never in a loop
    finally { flying.clear(); }
    if (gone) return;
    if (site !== where.site) return want([]);
    // not read: the title we had stays, and the key is asked again sooner
    for (const key of keys) known.set(key, { v: got[key] ?? known.get(key)?.v ?? null, unread: (got[key] ?? null) === null, at: Date.now() });
    for (const box of document.querySelectorAll(".jk-list")) paint(box);
    if (shownAt) show(shownAt);
    want([]);
  }
  function ask() {
    for (const box of near) box.isConnected ? want(box.keys) : near.delete(box);
  }

  // ----- the card: hover and keyboard focus; it takes no pointer, so it is never in the way of a click or a selection -----
  const card = h("div", { class: "jk-card", role: "tooltip", id: "jk-card", hidden: true });
  wrap.append(card);
  let shownAt = null, soon = 0;
  // another chat or a redraw takes the key away: its card goes too
  const left = new MutationObserver(() => { if (shownAt && !shownAt.isConnected) hide(); });
  function show(a) {
    const key = a.dataset.jk, d = known.get(key)?.v;
    shownAt = a; want([key]);
    const foot = text => el("div", "foot", text);
    card.replaceChildren(el("div", "k", key), ...out ? [foot("Jira is not logged in: the title is not known. The link still opens the ticket.")]
      : d ? [el("div", "ti", d.title), h("div", { class: "s" }, el("i", markOf(d)[0], markOf(d)[1]), el("b", "", d.status), el("span", "", d.type || ""), el("span", "pr", d.priority || ""))]
      : [foot(d === false ? "Not found in Jira, or you have no access to it." : "Reading the ticket…")]);
    card.hidden = false;
    left.observe(document.body, { childList: true, subtree: true });
    a.setAttribute("aria-describedby", "jk-card");
    // beside the key, inside the window and the log: below it, or above where below has no room
    // shortcut: the page's zoom is read from its --z; if the card drifts, ask the page for it
    const z = +getComputedStyle(document.documentElement).getPropertyValue?.("--z") || 1, r = a.getBoundingClientRect();
    const log = document.getElementById("log")?.getBoundingClientRect();
    const top = Math.max(log?.top ?? 0, 0), bottom = Math.min(log?.bottom ?? innerHeight, innerHeight);  // a narrow window scrolls the page too
    const w = card.offsetWidth, hgt = card.offsetHeight * z;
    const below = r.bottom + 6 + hgt <= bottom || bottom - r.bottom >= r.top - top;
    card.style.left = `${Math.max(8, Math.min(r.left / z - 12, innerWidth / z - w - 8))}px`;
    card.style.top = `${(below ? r.bottom + 6 : r.top - 6 - hgt) / z}px`;
  }
  function hide() {
    clearTimeout(soon);
    shownAt?.removeAttribute("aria-describedby");
    shownAt = null;
    left.disconnect();
    if (card) card.hidden = true;
  }
  const at = e => e.target.closest?.("a[data-jk]");
  const events = [
    ["pointerover", e => { const a = at(e); if (a && !e.buttons && a !== shownAt) { clearTimeout(soon); soon = setTimeout(() => { if (a.isConnected) show(a); }, 250); } }],
    ["pointerout", e => { if (at(e) && !at(e).contains(e.relatedTarget)) hide(); }],
    ["focusin", e => { const a = at(e); if (a?.matches(":focus-visible")) show(a); }],
    ["focusout", e => { if (at(e)) hide(); }],
    ["pointerdown", hide],
    ["scroll", hide],
    ["keydown", e => { if (e.key !== "Escape" || card.hidden) return; if (shownAt?.isConnected) e.preventDefault(); hide(); }],
  ];
  events.forEach(([type, f]) => document.addEventListener(type, f, true));
  apply();
  return { follow, ask, stop: () => { gone = true; clearTimeout(timer); events.forEach(([type, f]) => document.removeEventListener(type, f, true)); watch.disconnect(); hide(); } };
}
