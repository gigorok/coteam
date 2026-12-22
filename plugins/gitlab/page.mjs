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
  function close(back = true) {
    if (!open) return;
    open = false; pick = null; panel.hidden = true; held = null; button.setAttribute("aria-expanded", "false");
    if (back) button.focus();
    look();  // the comments just seen are gone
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
    look();  // the comments just seen are gone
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
  }
  coteam.on("chat", async () => {
    const c = coteam.chat();
    if (!c.shown) closeChat(false);
    if (chatOf(c) !== of) { closeChat(false); refs = []; of = chatOf(c); drawChat(); return readLinks(); }
    drawChat();  // another label: no request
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
  coteam.on("tick", async () => {
    coteam.poll(readLinks)();
    if (++ticks % EVERY) return;
    await Promise.all([refresh(), announce()]);
  });
  drawBar();
  look();
}
