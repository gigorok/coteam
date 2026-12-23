// GitLab (README.md here), the page part: an item on the status bar, the list of merge requests above it, "Give to…" and the notifications.
// Only the `coteam` object is used. Every title, name and path the program sends is GitLab's text: it goes into h()/el() as text only.
// Before you change this, read docs/dev/plugins.md.
// shortcut: state is asked every 10th tick (and on opening), so the bar is up to 30 s behind, more while the window is hidden.
const EVERY = 10, JOBS = 5, JOB_CHARS = 60;
const MARK = { failed: "st failed", conflict: "st blocked", review: "st needs", comments: "st unread", running: "st working", ready: "st done", open: "st idle", draft: "st idle" };
const WORD = { failed: "Pipeline failed", conflict: "Conflict", review: "Review wanted", running: "Pipeline running", ready: "Ready to merge", approved: "Approved", yours: "You approved", draft: "Draft", open: "Open" };
const TONE = { failed: "fail", conflict: "fail", review: "warn" };
const RANK = ["failed", "conflict", "review", "comments", "running", "ready", "approved", "yours", "draft", "open"];
const PIPE = { failed: "pipeline failed", running: "pipeline running", passed: "pipeline passed", warnings: "passed with warnings" };
const EVENT = { pipeline: "pipeline failed", comment: "new comments", review: "review wanted", conflict: "conflict" };

// the row's main state: the first that holds, in the order of RANK
const kind = r => r.mine
  ? r.pipeline === "failed" ? "failed" : r.conflict ? "conflict" : r.comments > 0 ? "comments" : r.pipeline === "running" ? "running" : r.ready ? "ready" : r.approvals > 0 ? "approved" : r.draft ? "draft" : "open"
  : r.review && !r.approved_by_me ? "review" : r.approved_by_me ? "yours" : r.draft ? "draft" : "open";
const needs = r => RANK.indexOf(kind(r)) <= RANK.indexOf("comments");
const byNeed = (a, b) => RANK.indexOf(kind(a)) - RANK.indexOf(kind(b));
const comments = n => `${n} new comment${n > 1 ? "s" : ""}`;
// what is said quietly beside the main state
function rest(r, k) {
  const out = [];
  if (r.conflict && k !== "conflict") out.push("conflict");
  if (r.comments > 0 && k !== "comments") out.push(comments(r.comments));
  if (PIPE[r.pipeline] && k !== r.pipeline) out.push(PIPE[r.pipeline]);
  if (r.mine && r.approvals > 0 && k !== "approved") out.push(`approved by ${r.approvals}`);
  return out.join(", ");
}
const link = url => { try { const u = new URL(url); return u.protocol === "https:" ? u.href : null; } catch (e) { return null; } };
const jobs = list => (list || []).map(j => String(j).replace(/[^\p{L}\p{N} ._:/-]/gu, "").slice(0, JOB_CHARS)).filter(Boolean).slice(0, JOBS);
// our own words, the link and the job names: no title and no comment text of GitLab's goes into a member's message box
export function offer(r, url) {
  const k = kind(r), names = jobs(r.jobs);
  return k === "failed" ? `Pipeline failed on ${url}${names.length ? ` (jobs: ${names.join(", ")})` : ""}.`
    : k === "conflict" ? `${url} has a conflict. Please resolve it.` : k === "comments" ? `${url} has new comments. Please look at them.`
    : k === "review" ? `Please review ${url}.` : `Please look at ${url}.`;
}
const clock = iso => {
  const d = new Date(iso), t = d.toLocaleTimeString([], { hour: "2-digit", minute: "2-digit" });
  return d.toDateString() === new Date().toDateString() ? t : `${d.toLocaleDateString([], { month: "short", day: "numeric" })}, ${t}`;
};
const newest = hosts => hosts.map(x => x.last).filter(Boolean).sort().pop();

// what the bar says and the panel holds, from a `state` answer (null: none yet)
export function summary(s) {
  if (!s) return { tone: "stale", text: "GitLab: …", rows: [] };
  if (s.problem) return { tone: "stale", off: true, text: `GitLab: ${s.problem === "glab" ? "glab not found" : "not logged in"}`, rows: [] };
  if (!s.hosts.length) return { tone: "stale", text: "GitLab: …", rows: [] };
  const down = s.hosts.every(x => !x.ok), ok = new Set(s.hosts.filter(x => x.ok || down).map(x => x.host));
  return words(s.rows.filter(r => ok.has(r.host)), down, newest(s.hosts), "GitLab: ");
}
// the bar's words for these rows, and the chip's in a chat's header
export function words(rows, down, at, prefix) {
  const n = rows.length, many = `${prefix}${n} MR${n === 1 ? "" : "s"}`;
  const failed = rows.filter(r => r.mine && r.pipeline === "failed").length, wait = rows.filter(needs).length;
  if (down) {
    return { tone: "stale", off: true, down, rows, text: at ? [n ? many : `${prefix}no MRs`, failed ? `${failed} failed` : "", `as of ${clock(at)}`].filter(Boolean).join(", ") : `${prefix}not answering` };
  }
  if (!n) return { tone: "stale", text: `${prefix}no MRs`, rows };
  if (failed) return { tone: "fail", mark: "st failed", text: `${many},`, bold: `${failed} failed`, rows };
  if (wait) return { tone: "need", mark: "st needs", text: `${many},`, bold: `${wait} need you`, rows };
  return { tone: "", text: many, rows };
}

export default function (coteam) {
  const { h, el } = coteam;
  let s = null, ticks = 0, open = false, pick = null, held = null, busy = null, drawn = "";
  const shown = {};  // {row key: newest comment id the list has shown since it was opened}, what `seen` marks
  const button = h("button", { type: "button", class: "gl", "aria-expanded": "false", "aria-haspopup": "dialog", onclick: () => open ? close() : show() });
  const head = h("div", { class: "glh" }), main = h("div", { class: "glmain" });
  const panel = h("div", { class: "glp", role: "dialog", "aria-label": "GitLab merge requests", hidden: true }, head, main);
  const wrap = h("span", { class: "gl-wrap", onkeydown: e => keys(e) }, button, panel);
  coteam.add("status", wrap);
  const inChat = titlesInChat(coteam, wrap, () => s);

  // while the list is open, the comments that were new when it was opened stay
  const rows = () => (summary(s).rows || []).map(r => held ? { ...r, comments: Math.max(r.comments, held.get(r.key) || 0) } : r);
  // the bar's item and the chat's chip
  function paint(b, m, extra) {
    b.className = `gl ${extra}${m.tone}`;
    b.replaceChildren(...[m.mark && el("i", m.mark), m.off && el("i", "off"), el("span", "", m.text), m.bold && el("b", "", m.bold)].filter(Boolean));
  }
  function drawBar() {
    paint(button, summary(s && { ...s, rows: s.rows.map(r => held ? { ...r, comments: Math.max(r.comments, held.get(r.key) || 0) } : r) }), "");
    drawChat();
  }
  async function refresh() {
    // one at a time: an older answer must not overwrite a newer one
    while (busy) await busy.catch(() => {});
    busy = coteam.call("state");
    try { s = await busy; } finally { busy = null; }
    drawBar(); if (open && !pick) drawList();
    inChat.follow(s);
  }
  async function announce() {
    // a hidden browser tab would take the events from a window the human sees; the Mac app's one window announces while hidden too
    if (document.hidden && !window.webkit?.messageHandlers?.notify) return;
    const got = await coteam.call("events");
    for (const [i, e] of got.events.entries()) {
      const more = got.more > 0 && i === got.events.length - 1 ? `, and ${got.more} more` : "";  // in the title, which a toast doesn't cut
      const what = e.kind === "comment" ? comments(e.count || 1) : EVENT[e.kind] || "news";
      const names = e.kind === "pipeline" ? jobs(e.jobs).join(", ") : "";
      coteam.notify(`GitLab: ${what}${more}`, `!${e.number} ${String(e.project).split("/").pop()}: ${e.title}${names ? ` (${names})` : ""}`);
    }
  }
  const look = coteam.poll(async () => { await refresh(); });

  // ---------- the list ----------
  async function show() {
    closeChat(false);
    open = true; pick = null; panel.hidden = false; button.setAttribute("aria-expanded", "true"); drawn = "";
    await look_at(() => { drawList(); focusRow(0); }, () => open);
  }
  // A list was opened, the bar's or the chat's: the comments new now stay while it is, and what it showed is marked seen.
  async function look_at(draw, still) {
    Object.keys(shown).forEach(k => delete shown[k]);
    held = new Map((s?.rows || []).map(r => [r.key, r.comments]));
    draw();
    await coteam.guard(async () => {
      await refresh();
      if (!still()) return;
      for (const r of s.rows) held.set(r.key, Math.max(r.comments, held.get(r.key) || 0));
      await coteam.call("seen", shown);
    })();
  }
  // a list closed: what was drawn is seen, also what a later refresh drew; then the state, so the bar does not show the old count
  const leave = () => coteam.guard(async () => { if (Object.keys(shown).length) await coteam.call("seen", { ...shown }); })().then(() => look());
  function close(back = true) {
    if (!open) return;
    open = false; pick = null; panel.hidden = true; held = null; button.setAttribute("aria-expanded", "false");
    if (back) button.focus();
    leave();
  }
  const links = () => [...main.querySelectorAll(".glr > a, .glr > .nolink")];
  const focusRow = i => (links()[i] || button).focus();
  // a quiet row's button is hidden until the row has the focus, and a hidden button takes none: the row first
  function focusOn(box, key) {
    const n = [...box.querySelectorAll("[data-k]")].find(x => x.dataset.k === key);
    n?.closest(".glr").querySelector("a, .nolink").focus({ preventScroll: true });
    n?.focus({ preventScroll: true });
    return !!n;
  }
  // act: the button beside a row with a link, {label, run(row, url)}
  function row(r, act = { label: "Give to…", run: give }) {
    const k = kind(r), url = link(r.url), also = rest(r, k), names = k === "failed" ? (r.jobs || []).join(", ") : "";
    const word = k === "comments" ? comments(r.comments) : WORD[k];
    const inner = [k === "approved" || k === "yours" ? el("span", "mk", "✓") : el("i", MARK[k]),
      h("span", { class: "t" }, el("span", "num", `!${r.number}`), el("span", "ti", r.title)), el("span", "pr", String(r.project).split("/").pop()),
      h("span", { class: "s" }, el("b", "", names ? `${word}:` : word), names && el("span", "jobs", names), r.author && el("span", "jobs", `by ${r.author}`), also && el("span", "also", also))];
    const main_ = url ? h("a", { href: url, target: "_blank", rel: "noopener noreferrer", "data-k": r.key, title: `Open !${r.number} in GitLab` }, ...inner)
      : h("div", { class: "nolink", tabindex: "0", "data-k": r.key }, ...inner);
    return h("li", { class: `glr ${TONE[k] || ""}${needs(r) ? " act" : ""}` }, main_,
      url && act && h("button", { type: "button", class: "small give", "data-k": `give ${r.key}`, onclick: () => act.run(r, url) }, act.label));
  }
  function drawList() {
    const m = summary(s), list = rows();
    const sig = JSON.stringify([s, list]);
    if (sig === drawn) return;
    drawn = sig;
    for (const r of list) if (r.newest) shown[r.key] = r.newest;
    const hosts = s?.hosts || [], at = newest(hosts);
    head.replaceChildren(el("b", "", "GitLab"), el("span", "muted", [hosts.length === 1 ? hosts[0].host : hosts.length ? `${hosts.length} hosts` : "", at && `as of ${clock(at)}`].filter(Boolean).join(", ")));
    const at_ = document.activeElement, key = main.contains(at_) ? at_.dataset.k : null, top = main.querySelector(".body")?.scrollTop || 0;
    const group = (name, of) => of.length ? [h("h3", null, `${name} `, el("span", "", String(of.length))),
      h("ul", null, ...of.sort(byNeed).map(r => row(r)))] : [];
    const none = s?.problem === "glab" ? ["glab not found", "Install glab, GitLab's command line tool, then log in with glab auth login."]
      : s?.problem === "login" ? ["Not logged in", "Run glab auth login in a terminal."]
      : !hosts.length ? ["Not read yet", "The first look at GitLab is under way."]
      : ["No open merge requests", "Yours, and the ones waiting for your review, show here."];
    const out = m.down ? [] : hosts.filter(x => !x.ok);
    const foot = out.map(x => h("div", { class: "foot" }, el("i", "off"), h("span", null, el("b", "", x.host),
      ` ${x.why === "login" ? "is not logged in" : "is not answering"}${x.since ? ` since ${clock(x.since)}` : ""}. Its merge requests are not in this list.`)));
    if (m.down) foot.push(h("div", { class: "foot" }, el("i", "off"), h("span", null, `Not answering${hosts[0].since ? ` since ${clock(hosts[0].since)}` : ""}. This is what was there last.`)));
    const was = key ? links().indexOf(at_.closest(".glr").querySelector("a, .nolink")) : -1;
    main.replaceChildren(list.length ? h("div", { class: `body${m.down ? " stale" : ""}` }, ...group("Mine", list.filter(r => r.mine)), ...group("To review", list.filter(r => !r.mine)))
      : h("p", { class: "none" }, el("b", "", none[0]), none[1]), ...foot);
    const body = main.querySelector(".body");
    if (body) body.scrollTop = top;
    if (!key) return;
    if (!focusOn(main, key)) focusRow(Math.min(was, links().length - 1));  // gone: the nearest row, or the bar's button, so Escape still closes
  }

  // ---------- "Give to…": a team, then a member; typing finds a member in any team ----------
  function give(r, url) {
    pick = { r, url, team: null, q: "", on: 0, was: links().findIndex(n => n.dataset.k === r.key) };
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
    if (o.back) return step(null);
    const team = coteam.teams().find(t => t.id === o.t.id);
    if (!team || o.m && !team.members.some(m => m.name === o.m.name)) return !team && pick.team ? step(null) : drawPick();  // gone meanwhile
    if (!o.m) return step(o.t.id);
    else {
      const { r, url } = pick;
      close(false);
      coteam.guard(async () => coteam.draft(o.t.id, o.m.name, offer(r, url)))();
    }
  }
  // the teams (null) or one team's members, with an empty filter
  function step(team) { pick = { r: pick.r, url: pick.url, was: pick.was, team, q: "", on: team ? 1 : 0 }; drawPick(); }
  // a step's frame is built once: rebuilding the input at each letter would break a dead key or an IME
  function frame(team) {
    const r = pick.r;
    pick.input = h("input", { type: "text", role: "combobox", "aria-expanded": "true", "aria-controls": "gl-opts",
      "aria-label": team ? `Member of ${team.name}` : "Team or member", placeholder: team ? `Member of ${team.name}` : "Team or member", autocomplete: "off",
      oninput: e => { pick.q = e.target.value; pick.on = pick.team ? 1 : 0; drawPick(); } });
    pick.opts = h("div", { class: "body opts", id: "gl-opts", role: "listbox", "aria-label": team ? "Members" : "Teams and members" });
    pick.does = el("span", "");
    main.replaceChildren(
      h("div", { class: "pick" }, h("div", { class: "what" }, el("b", "", `Give !${r.number} to…`), el("span", "ti", `${String(r.project).split("/").pop()}, ${(WORD[kind(r)] || comments(r.comments)).toLowerCase()}`)), pick.input),
      pick.opts,
      h("div", { class: "foot" }, h("span", null, h("kbd", null, "↑"), " ", h("kbd", null, "↓"), " ", h("kbd", null, "Enter"), " ", pick.does),
        el("span", "nothing", "Nothing is sent: the text goes into the message box.")));
    pick.input.focus();
  }
  function drawPick() {
    const { team, list, found } = options();
    if (pick.team && !team) return step(null);  // the team went: not a list of teams under its name
    pick.list = list;  // Enter takes what is drawn, not what a newer list has at that place
    if (!pick.input) frame(team);
    pick.on = Math.max(0, Math.min(pick.on, list.length - 1));
    const count = (n, what) => `${n} ${what}${n === 1 ? "" : "s"}`;
    head.replaceChildren(el("b", "", "GitLab"), el("span", "muted", team ? `${team.name}, ${count(team.members.length, "member")}` : found ? `${list.length} found` : count(list.length, "team")));
    const opts = list.map((o, i) => {
      const names = o.t && !o.m && i === pick.on ? o.t.members.map(m => m.display) : null;
      const waits = o.m && (o.m.state === "working" || o.m.state === "queued");
      return h("button", { type: "button", class: i === pick.on ? "opt on" : "opt", id: `gl-opt-${i}`, role: "option", "aria-selected": String(i === pick.on), tabindex: "-1", onclick: () => choose(o) },
        ...o.back ? [el("span", "muted back", "‹ All teams")]
          : o.m ? [el("i", `st ${o.m.state}`), h("b", null, ...mark(o.m.display)), el("span", "muted", team ? (waits ? "working: it waits in the queue" : "") : o.t.name)]
          : [el("b", "", o.t.name), el("span", "muted", names ? `${names.slice(0, 3).join(", ")}${names.length > 3 ? ` and ${names.length - 3} more` : ""} ›` : "›")]);
    });
    pick.opts.replaceChildren(...opts.length ? opts : [el("p", "none", "Nothing found")]);
    pick.does.textContent = !team && !found ? "opens the team" : "chooses";
    if (opts.length) pick.input.setAttribute("aria-activedescendant", `gl-opt-${pick.on}`); else pick.input.removeAttribute("aria-activedescendant");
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
      if (!focusOn(main, `give ${r.key}`)) focusRow(Math.max(0, Math.min(was, links().length - 1)));  // the merge request left meanwhile
    } else if (pick && (by || e.key === "Enter")) {
      e.preventDefault();
      const { list } = pick;
      if (by) { pick.on = (pick.on + by + list.length) % (list.length || 1); drawPick(); }
      else if (list[pick.on]) choose(list[pick.on]);
    } else if (by) {
      e.preventDefault();
      const all = links(), at = all.indexOf(document.activeElement?.closest(".glr")?.querySelector("a, .nolink"));
      focusRow(at < 0 ? 0 : Math.max(0, Math.min(all.length - 1, at + by)));
    }
  }
  // ---------- the open chat's merge requests: a chip in its header, and its list ----------
  const chip = h("button", { type: "button", class: "gl glhd", "aria-expanded": "false", "aria-haspopup": "dialog", hidden: true, onclick: () => copen ? closeChat() : showChat() });
  const list = h("div", { class: "glmain" }), pop = h("div", { class: "glp glhp", role: "dialog", "aria-label": "Merge requests in this chat", hidden: true }, list);
  const cwrap = h("span", { class: "gl-wrap", onkeydown: e => chatKeys(e) }, chip, pop);
  coteam.add("chat", cwrap);
  let refs = [], of = "", copen = false, cdrawn = "";  // of: whose chat `refs` are
  const chatOf = c => c.team && c.member ? `${c.team}/${c.member}` : "";
  // the rows whose link the open chat mentions under the chosen label ("" All, "none" unlabelled)
  function mentioned() {
    const c = coteam.chat();
    if (chatOf(c) !== of) return [];
    const urls = new Set(refs.filter(l => !c.topic || l.labels.includes(c.topic === "none" ? "" : c.topic)).map(l => l.url));
    return rows().filter(r => urls.has(r.url));
  }
  function drawChat() {
    const mine = mentioned(), m = s && summary(s);
    chip.hidden = !mine.length;
    if (!mine.length) return closeChat(false);
    const said = words(mine, m.down, newest(s.hosts), "");
    paint(chip, said, `glhd ${said.text.length > 8 || said.bold ? "long " : ""}`);
    chip.title = chip.textContent;  // a narrow header cuts it
    if (!copen) return;
    const writable = coteam.chat().writable, sig = JSON.stringify([mine, m.down, writable]);
    if (sig === cdrawn) return;
    cdrawn = sig;
    for (const r of mine) if (r.newest) shown[r.key] = r.newest;
    const at = document.activeElement, key = list.contains(at) ? at.dataset.k : null, was = key ? clinks().indexOf(at.closest(".glr").querySelector("a, .nolink")) : -1;
    const top = list.querySelector(".body")?.scrollTop || 0, act = writable ? { label: "Ask here", run: ask } : null;
    const down = s.hosts.filter(x => !x.ok && mine.some(r => r.host === x.host));
    list.replaceChildren(h("div", { class: `body${m.down ? " stale" : ""}` }, h("ul", null, ...[...mine].sort(byNeed).map(r => row(r, act)))),
      ...down.map(x => h("div", { class: "foot" }, el("i", "off"), h("span", null, `${x.host} is not answering${x.since ? ` since ${clock(x.since)}` : ""}. This is what was there last.`))));
    list.querySelector(".body").scrollTop = top;
    if (!key) return;
    if (!focusOn(list, key)) (clinks()[Math.max(0, Math.min(was, clinks().length - 1))] || chip).focus();
  }
  const clinks = () => [...list.querySelectorAll(".glr > a, .glr > .nolink")];
  async function showChat() {
    close(false);
    copen = true; cdrawn = ""; pop.hidden = false; chip.setAttribute("aria-expanded", "true");
    await look_at(() => {
      drawChat();
      pop.style.setProperty("--gl-at", `${chip.offsetLeft}px`);  // under the chip; page.css keeps it inside the header at any width
      clinks()[0]?.focus();
    }, () => copen);
  }
  function closeChat(back = true) {
    if (!copen) return;
    copen = false; pop.hidden = true; held = null; chip.setAttribute("aria-expanded", "false");
    if (back) chip.focus();
    leave();
  }
  function ask(r, url) {
    const c = coteam.chat();
    closeChat(false);
    coteam.guard(async () => coteam.draft(c.team, c.member, offer(r, url)))();
  }
  // another chat drops what was read for the last one; only the latest request's answer is taken
  let reads = 0;
  async function readLinks() {
    const c = coteam.chat(), key = chatOf(c);
    if (!key || !c.shown) return;
    const n = ++reads, got = await coteam.links("mr", c.member, c.team);
    if (n !== reads || chatOf(coteam.chat()) !== key) return;
    refs = got.links; of = key; drawChat();
    inChat.links(key, refs);  // one read of the chat's links, for the chip and for the numbers in the text
  }
  coteam.on("chat", async () => {
    const c = coteam.chat();
    if (!c.shown) closeChat(false);
    if (chatOf(c) !== of) { closeChat(false); refs = []; of = chatOf(c); inChat.moved(); drawChat(); inChat.settleAll(); return readLinks(); }
    drawChat();  // another label: no request
    inChat.settleAll();  // its nodes are the ones kept from before: what arrived since is not in them yet
  });
  coteam.on("members", () => drawChat());  // fired, or its team archived
  coteam.poll(readLinks)();  // a chat already open when the plugin loads
  function chatKeys(e) {
    if (e.isComposing || !copen) return;
    const by = { ArrowDown: 1, ArrowUp: -1 }[e.key];
    if (e.key === "Escape") { e.preventDefault(); closeChat(); }
    else if (by) {
      e.preventDefault();
      const all = clinks(), at = all.indexOf(document.activeElement?.closest(".glr")?.querySelector("a, .nolink"));
      all[at < 0 ? 0 : Math.max(0, Math.min(all.length - 1, at + by))]?.focus();
    }
  }

  // a click anywhere else closes it; composedPath, as a redraw replaces what was clicked
  const outside = e => {
    const path = e.composedPath();
    if (open && !path.includes(wrap)) close(false);
    // focus goes back to the chip, unless what was clicked took it (the message box, say)
    if (copen && !path.includes(cwrap)) closeChat(!document.activeElement || document.activeElement === document.body || cwrap.contains(document.activeElement));
  };
  addEventListener("click", outside, true);
  coteam.on("off", () => removeEventListener("click", outside, true));
  coteam.on("off", inChat.stop);
  coteam.on("tick", async () => {
    inChat.ask();
    coteam.poll(readLinks)();
    if (++ticks % EVERY) return;
    await Promise.all([refresh(), announce()]);
  });
  drawBar();
  look();
}

// ---------- merge requests named in the chat: a number is a link, a line for each under the message, a card on hover and focus ----------
const SHOWN = 4;  // rows of a longer list before "and N more"
const RETRY = 60e3, AGES = { open: 15 * 60e3, done: 24 * 3600e3, missing: 3600e3 };  // how long an answer is good, as the program keeps it
const STORE = "coteam.gitlab";  // the hosts, so a page load knows its links before the program answers
const MR_URL = /^https:\/\/([^/]+)\/(.+)\/-\/merge_requests\/(\d+)$/;
const urlOf = r => `https://${r.host}/${r.path}/-/merge_requests/${r.n}`;
const idOf = r => `${r.host}/${r.path}!${r.n}`;
const sameChat = c => `${c?.team}/${c?.member}`;

// The project of at least 80 percent of the different merge requests the chat links, with at least 3 of them; else null.
const mains = new WeakMap();  // once for each read of a chat's links: it is asked for every bare number
export function mainProject(refs) {
  if (!mains.has(refs)) mains.set(refs, countMain(refs));
  return mains.get(refs);
}
function countMain(refs) {
  const count = new Map();
  for (const r of refs) count.set(`${r.host}/${r.path}`, (count.get(`${r.host}/${r.path}`) || 0) + 1);
  const top = [...count].sort((a, b) => b[1] - a[1])[0];
  return top && top[1] >= 3 && top[1] * 5 >= refs.length * 4 ? refs.find(r => `${r.host}/${r.path}` === top[0]) : null;
}
// Which merge request a word of a chat means: {host, path, n, guess: why it is only probably that one} or null (it stays text).
// refs: the different merge requests the chat links (null: not read yet); rows: the open list's.
export function meant(word, hosts, refs, rows) {
  const url = MR_URL.exec(word);
  if (url) return { host: url[1], path: url[2], n: url[3] };
  const [path, n] = word.split("!");
  if (path) {  // group/project!123: the host of the links to that project, else the only one there is
    const linked = new Set((refs || []).filter(r => r.path === path).map(r => r.host));
    const host = linked.size > 1 ? null : linked.size ? [...linked][0] : hosts.length === 1 ? hosts[0] : null;
    return host ? { host, path, n } : null;
  }
  if (!refs) return null;
  const same = refs.filter(r => r.n === n);
  if (same.length) return same.length === 1 ? same[0] : null;  // two projects have that number in this chat: nobody can tell
  const main = mainProject(refs);
  if (main) return { host: main.host, path: main.path, n, guess: `No link to !${n} in this chat. Most merge requests linked here are in ${main.path}.` };
  const open = rows.filter(r => String(r.number) === n && hosts.includes(r.host));
  return open.length === 1 ? { host: open[0].host, path: open[0].project, n, guess: `No link to !${n} in this chat, and it has no main project. Your open list has one !${n}.` } : null;
}

function titlesInChat(coteam, wrap, state) {
  const { h, el } = coteam;
  let hosts = [], set = "";
  try { hosts = JSON.parse(localStorage.getItem(STORE)).hosts.filter(x => /^[A-Za-z0-9.-]+(:\d+)?$/.test(x)); } catch (e) {}
  const chats = new Map();  // "team/member": the different merge requests that chat links
  let read = "";  // the links last settled with, and whose
  // shortcut: links are read for the open chat alone, and titles for lists alone: in a status panel or the answer being
  // written a number may stay text
  const known = new Map();  // "host/path!n": {v: the call's answer, unread, at}
  const near = new Set(), wanted = new Set(), flying = new Set();  // flying: the refs of the call now out
  let timer = 0, gone = false;  // gone: the plugin is off

  const down = host => !!state()?.problem || state()?.hosts?.some(x => x.host === host && !x.ok);
  const listed = r => (state()?.rows || []).find(x => x.url === urlOf(r));  // open, yours or to review: pipeline and approvals
  const resolve = (word, chat) => meant(word, hosts, chats.get(sameChat(chat)) || null, state()?.rows || []);
  // what is shown for a word: a link and a line, or nothing. A guess only once the merge request is known to be there.
  const shownAs = (word, chat) => { const r = resolve(word, chat); return r && (!r.guess || known.get(idOf(r))?.v || listed(r)) ? r : null; };

  function apply() {
    const sig = JSON.stringify(hosts);
    if (sig === set) return;
    set = sig;
    hide();
    if (!hosts.length) return coteam.tokens();
    // a path is taken from its start only, and is bounded: else a long run of slashes is read again from every place in it
    const any = hosts.map(x => x.replace(/\./g, "\\.")).join("|");
    coteam.tokens({
      pattern: new RegExp(`https://(?:${any})/[A-Za-z0-9_./-]+?/-/merge_requests/\\d{1,7}|(?<![A-Za-z0-9_./-])(?:[A-Za-z0-9_.-]{1,100}/){1,8}[A-Za-z0-9_.-]{1,100}![1-9]\\d{0,6}|![1-9]\\d{0,6}`),
      draw: (word, chat) => {
        const n = el("span", "gk-slot", word);
        n.word = word; n.chat = chat;
        settle(n);
        return n;
      },
      under: (words, chat) => list([...new Set(words)], chat),
    });
  }
  function follow(s) {
    // the hosts remembered stay only while there is no list to give: nothing polled yet, or no glab
    if (s.hosts.length && s.problem !== "glab") hosts = s.hosts.filter(x => x.last).map(x => x.host);  // one that never answered: `titles` drops it
    try { localStorage.setItem(STORE, JSON.stringify({ hosts })); } catch (e) {}
    apply();
    settleAll();
  }
  function links(key, found) {
    const seen = new Map();
    for (const l of found) { const m = MR_URL.exec(l.url); if (m) seen.set(l.url, { host: m[1], path: m[2], n: m[3] }); }
    const now = JSON.stringify([key, [...seen.keys()].sort()]);
    if (now === read) return;  // nothing new: every tick reads them
    read = now;
    chats.set(key, [...seen.values()]);
    settleAll();
  }

  // a word in place: the same text, a link or not. A written-out link is its number either way.
  function settle(n) {
    const r = shownAs(n.word, n.chat), href = r ? urlOf(r) : "", at = n.querySelector("a");
    if ((at?.getAttribute("href") || "") === href) {
      // the same merge request, now certain (a link came) or only a guess: the node and its focus stay
      if (at && r.guess) at.setAttribute("data-why", r.guess); else at?.removeAttribute("data-why");
      return;
    }
    const text = MR_URL.test(n.word) ? `!${r.n}` : n.word;
    n.replaceChildren(r ? h("a", { class: "gk", href, target: "_blank", rel: "noopener noreferrer", "data-gk": idOf(r), "data-why": r.guess || false }, text) : text);
  }
  // lines and links that changed, without moving what is being read
  function settleAll() {
    const log = document.getElementById("log"), boxes = [...document.querySelectorAll(".gk-list")];
    const top = log?.getBoundingClientRect().top;
    const bottom = log && log.scrollHeight - log.scrollTop - log.clientHeight < 4;
    const anchor = log && !bottom && [...log.children].find(x => x.getBoundingClientRect().bottom > top), y = anchor && anchor.getBoundingClientRect().top;
    let grew = false;
    for (const n of document.querySelectorAll(".gk-slot")) settle(n);
    for (const box of boxes) grew = paint(box) || grew;
    if (grew && bottom) log.scrollTop = log.scrollHeight;
    else if (grew && anchor) log.scrollTop += (anchor.getBoundingClientRect().top - y) / zoom();
    for (const box of boxes) if (near.has(box)) want(box);
    if (shownAt?.isConnected) show(shownAt);
  }

  // ----- the lines: rows of one height; a certain one is there at once, a guessed one when it is found -----
  function list(words, chat) {
    const box = h("div", { class: "gk-list", role: "list", "aria-label": "Merge requests in this message" });
    box.words = words; box.chat = chat;
    paint(box);
    watch.observe(box);
    return box;
  }
  const markOf = (r, d, row) => !d ? ["gk-m none", ""] : d.state === "merged" ? ["gk-m done", "✓"] : d.state === "closed" ? ["gk-m done", "×"]
    : row && ["failed", "conflict", "review", "comments", "running", "ready"].includes(kind(row)) ? [MARK[kind(row)], ""] : ["gk-m", ""];
  // what the mark says: with a row its kind decides, and "Draft" is one only when nothing else holds
  const saidOf = (d, row) => d.state === "merged" ? "Merged" : d.state === "closed" ? "Closed" : d.state === "locked" ? "Locked"
    : !row ? d.draft ? "Draft" : "Open" : kind(row) === "comments" ? comments(row.comments) : WORD[kind(row)];
  // what is known of it: the open list's row is newer than what the call read
  function about(r) {
    const read = known.get(idOf(r))?.v, row = listed(r) || (read?.mine === undefined ? undefined : read);  // the call may know your own before the list does
    const d = row ? { ...read, title: row.title, state: "opened", draft: row.draft, author: row.author ?? read?.author } : read;
    return [d, row];
  }
  function paint(box) {
    const all = [], seen = new Set();
    for (const word of box.words) {
      const r = shownAs(word, box.chat);
      if (r && hosts.includes(r.host) && !seen.has(idOf(r))) { seen.add(idOf(r)); all.push(r); }
    }
    const refs = chats.get(sameChat(box.chat)), main = mainProject(refs || []);
    // the project: only where it says something
    const proj = new Set(all.map(r => `${r.host}/${r.path}`)).size > 1 || all.some(r => r.guess || refs && (!main || r.path !== main.path || r.host !== main.host));  // links unread: not said yet
    const data = all.map(r => { const [d, row] = about(r); return { r, d, row, wait: down(r.host) }; });
    const sig = JSON.stringify([data.map(x => [idOf(x.r), x.r.guess, x.d, x.row, x.wait]), proj, box.all]);
    if (sig === box.sig) return false;
    box.sig = sig;
    const at = box.contains(document.activeElement) ? document.activeElement : null, had = at?.getAttribute("data-gk"), more = at?.className === "gk-more";
    const cut = !box.all && data.length > SHOWN + 1 ? data.slice(0, SHOWN) : data;
    box.className = proj ? "gk-list proj" : "gk-list";
    box.replaceChildren(...cut.map(({ r, d, row, wait }) => {
      const [cls, text] = markOf(r, d, row);
      return h("div", { class: "gk-row", role: "listitem" }, el("i", cls, text),
        h("a", { class: "k", href: urlOf(r), target: "_blank", rel: "noopener noreferrer", "data-gk": idOf(r), "data-why": r.guess || false }, `!${r.n}`),
        el("span", !d || d.state !== "opened" ? "ti closed" : "ti", d ? d.title : d === false ? "not found, or no access" : wait ? "GitLab is not answering" : "…"),
        el("span", "s", d ? saidOf(d, row) : ""), proj && el("span", "p", `${r.guess ? "probably " : ""}${r.path.split("/").pop()}`));
    }), ...cut.length < data.length ? [h("button", { class: "gk-more", type: "button", "aria-expanded": "false", onclick: e => {
      box.all = true; paint(box); want(box);
      if (!e.detail) box.querySelectorAll("a.k")[SHOWN]?.focus();  // pressed by a key: the button that had the focus is gone
    } }, `and ${data.length - cut.length} more`)] : []);
    if (more) box.querySelector(".gk-more")?.focus({ preventScroll: true });
    if (had) [...box.querySelectorAll("a.k")].find(a => a.getAttribute("data-gk") === had)?.focus({ preventScroll: true });
    return true;
  }
  const watch = window.IntersectionObserver ? new IntersectionObserver(seen => {
    for (const x of seen) {
      if (!x.isIntersecting) { near.delete(x.target); continue; }
      near.add(x.target); paint(x.target); want(x.target);
    }
  }, { root: document.getElementById("log"), rootMargin: "100% 0px" }) : { observe() {}, disconnect() {} };

  // ----- asking: what the lists near the screen could mean, gathered for a moment, one call at a time -----
  const stale = id => {
    const k = known.get(id);
    return !k || Date.now() - k.at > (k.unread ? RETRY : k.v === false ? AGES.missing : k.v.state === "opened" ? AGES.open : AGES.done);
  };
  function queue(ids) {
    for (const id of ids) if (hosts.includes(id.slice(0, id.indexOf("/"))) && !flying.has(id) && stale(id)) wanted.add(id);  // another host is never asked
    if (wanted.size && !timer && !flying.size) timer = setTimeout(send, 300);
  }
  const want = box => queue(box.words.map(w => resolve(w, box.chat)).filter(r => r && !listed(r)).map(idOf));
  async function send() {
    timer = 0;
    if (document.hidden) return;  // asked again by a later tick
    const refs = [...wanted].slice(0, 100);
    refs.forEach(id => { wanted.delete(id); flying.add(id); });
    let got = {};
    try { got = await coteam.call("titles", { refs }); }
    catch (e) {}  // as not read: asked again after RETRY, never in a loop
    finally { flying.clear(); }
    if (gone) return;
    // not read: the title we had stays, and it is asked again sooner
    for (const id of refs) known.set(id, { v: got[id] ?? known.get(id)?.v ?? null, unread: (got[id] ?? null) === null, at: Date.now() });
    settleAll();
    queue([]);
  }
  function ask() {
    for (const box of near) box.isConnected ? want(box) : near.delete(box);
  }

  // ----- the card: hover and keyboard focus; it takes no pointer, so it is never in the way of a click or a selection -----
  const zoom = () => +getComputedStyle(document.documentElement).getPropertyValue?.("--z") || 1;
  const card = h("div", { class: "gk-card", role: "tooltip", id: "gk-card", hidden: true });
  wrap.append(card);
  let shownAt = null, soon = 0;
  // another chat or a redraw takes the number away: its card goes too
  const left = new MutationObserver(() => { if (shownAt && !shownAt.isConnected) hide(); });
  function show(a) {
    const id = a.dataset.gk, why = a.getAttribute("data-why"), [, host, path, n] = /^([^/]+)\/(.+)!(\d+)$/.exec(id);
    const r = { host, path, n }, [d, row] = about(r), wait = down(host);
    shownAt = a; queue(row ? [] : [id]);
    const foot = text => el("div", "foot", text), host_ = state()?.hosts?.find(x => x.host === host);
    const [cls, text] = markOf(r, d, row);
    card.replaceChildren(...[h("div", { class: "k" }, `!${n}`, el("span", "", `${why ? "probably " : ""}${path}`)),
      ...d ? [el("div", "ti", d.title),
        h("div", { class: "s" }, el("i", cls, text), el("b", "", saidOf(d, row)), row?.mine && row.jobs?.length && kind(row) === "failed" ? el("span", "jobs", row.jobs.join(", ")) : el("span", "", row?.mine && row.pipeline !== kind(row) && PIPE[row.pipeline] || "")),
        h("div", { class: "s" }, el("span", "", row?.mine || d.author ? `${d.state === "opened" ? "Open, by" : "By"} ${row?.mine ? "you" : d.author}` : ""), el("span", "pr", row?.mine && row.approvals > 0 ? `approved by ${row.approvals}` : ""))]
        : [foot(d === false ? "Not found in GitLab, or you have no access to it." : wait ? "GitLab is not answering: the title is not known. The link still opens it." : !hosts.includes(host) ? "The title is not known. The link still opens it." : "Reading the merge request…")],
      why && foot(why), d && wait && foot(`${host_?.last ? `As of ${clock(host_.last)}: ` : ""}GitLab is not answering.`)].filter(Boolean));
    card.hidden = false;
    left.observe(document.body, { childList: true, subtree: true });
    a.setAttribute("aria-describedby", "gk-card");
    // beside the number, inside the window and the log: below it, or above where below has no room
    const z = zoom(), at = a.getBoundingClientRect();
    const log = document.getElementById("log")?.getBoundingClientRect();
    const top = Math.max(log?.top ?? 0, 0), bottom = Math.min(log?.bottom ?? innerHeight, innerHeight);  // a narrow window scrolls the page too
    const w = card.offsetWidth, hgt = card.offsetHeight * z;
    const below = at.bottom + 6 + hgt <= bottom || bottom - at.bottom >= at.top - top;
    card.style.left = `${Math.max(8, Math.min(at.left / z - 12, innerWidth / z - w - 8))}px`;
    card.style.top = `${(below ? at.bottom + 6 : at.top - 6 - hgt) / z}px`;
  }
  function hide() {
    clearTimeout(soon);
    shownAt?.removeAttribute("aria-describedby");
    shownAt = null;
    left?.disconnect();
    if (card) card.hidden = true;
  }
  const over = e => e.target.closest?.("a[data-gk]");
  const events = [
    ["pointerover", e => { const a = over(e); if (a && !e.buttons && a !== shownAt) { clearTimeout(soon); soon = setTimeout(() => { if (a.isConnected) show(a); }, 250); } }],
    ["pointerout", e => { if (over(e) && !over(e).contains(e.relatedTarget)) hide(); }],
    ["focusin", e => { const a = over(e); if (a?.matches(":focus-visible")) show(a); }],
    ["focusout", e => { if (over(e)) hide(); }],
    ["pointerdown", hide],
    ["scroll", hide],
    ["keydown", e => { if (e.key !== "Escape" || card.hidden) return; if (shownAt?.isConnected) e.preventDefault(); hide(); }],
  ];
  events.forEach(([type, f]) => document.addEventListener(type, f, true));
  apply();
  return { follow, links, ask, settleAll, moved: () => { read = ""; }, stop: () => { gone = true; clearTimeout(timer); events.forEach(([type, f]) => document.removeEventListener(type, f, true)); watch.disconnect(); hide(); } };
}
