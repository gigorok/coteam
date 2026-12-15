// ---------- chat tab ----------
let memSeq = 0, memAt = 0;  // memAt: the request the list in members came from
async function loadMembers() {
  if (view !== "team" || !team) return;
  const t = team, n = ++memSeq, list = await api("/api/members");
  if (t !== team || n !== memSeq) return;  // switched team, or a newer load started meanwhile  // the team was switched while this was loading
  members = list; memAt = n;
  if (wantMember && members.some(m => m.name === wantMember)) { select(wantMember); wantMember = null; }
  if (!members.some(m => m.name === current)) select(members.find(listed)?.name ?? null);
  const ot = teamOf(team), live = ot?.members.some(m => m.state === "working") || members.some(m => m.busy || m.background?.length);
  if (topic && !topicOf(topic)) openChat(current, "");  // gone from the list
  if (!unchanged("members", live, list, ot, team, current, tab, seen, blkGone, modelList, isAssistant(ot) && pipSays(pipState(over.teams), over.teams))) render();  // ot: rows show the overview's state too; Pip shows every team's
  noteAsks(); drawTopics(); drawSeps();
  plugEmit("members");
  loadTails();
}
// The open member's answer while it is being written, as the log's last entry: an answer's look, dimmed, with "writing…". It is the draft of the /api/log
// response being drawn, read by the server after its entries, so a snapshot never has the answer and its draft both. Partial markdown is safe in md().
// shortcut: it refreshes once a second (the log poll), and stays as it was while log requests fail.
let draftBox = null;  // the node, kept while loadLog moves it (a same-text draft is the same node: focus stays)
function drawDraft(dr) {  // dr: the response's draft, {text, ts} or null
  const log = $("log"), m = members.find(m => m.name === current), who = `${team}/${current}`, gone = () => { draftBox?.remove(); draftBox = null; };
  if (!dr || !m || tab !== "chat") return gone();
  if (draftBox?._who !== who || draftBox._text !== dr.text) {
    gone();
    draftBox = h("div", { class: "entry msg draft" }, h("div", { class: "meta" }, el("span", "who", whoOf(m.name)), el("span", "writing", "writing…")), md(dr.text));
    draftBox._text = dr.text; draftBox._who = who;
  }
  if (draftBox.parentNode !== log || draftBox.nextSibling) {
    log.append(draftBox);
    if (pinned) toBottom();
    else if (!unseen) { unseen = true; drawJump(); }  // a reader who scrolled up is left where they are, but told: the draft is below the view
  }
}
// Opened background commands (by [team, member, task id]) show their output's last lines, fetched with each members poll.
const bgOpen = new Set(), tails = new Map();
const tailKey = (t, n, id) => JSON.stringify([t, n, id]);
function drawTail(e, t, k) {
  const open = bgOpen.has(k), tail = tails.get(k);
  e.classList.toggle("open", open);
  e.querySelector("button.d").setAttribute("aria-expanded", open);
  let box = e.querySelector(".out");
  if (!open) return box?.remove();
  box = box || e.appendChild(h("div", { class: "out" }, h("div", { class: "cmd" }), h("pre")));
  const [cmd, pre] = box.children, text = tail === undefined ? "loading…" : tail || "no output yet";
  cmd.textContent = t.command ? `$ ${t.command}` : "";  // above the scrolling lines, so it stays in view
  if (pre.textContent !== text) { pre.textContent = text; pre.scrollTop = pre.scrollHeight; }  // the newest lines in view
}
async function loadTails() {
  const t0 = team, name = current, m = members.find(m => m.name === name);
  await Promise.all((m?.background || []).filter(t => t.id && bgOpen.has(tailKey(t0, name, t.id))).map(async t => {
    const k = tailKey(t0, name, t.id);
    try { tails.set(k, (await api(`/api/bgtail?name=${encodeURIComponent(name)}&id=${encodeURIComponent(t.id)}`, null, t0)).text); }
    catch (e) { tails.set(k, `(${e.message})`); }  // not the error line: the task may just have ended
    const e = $("bg").querySelector(`.task[data-id="${CSS.escape(t.id)}"]`);
    if (e && t0 === team && name === current) drawTail(e, t, k);
  }));
}
// /api/members lists fired members too (their chats are read-only); the one opened by default is an active one, except in an archived team where everyone is fired.
const listed = m => m.state === "active" || !!teamOf(team)?.archived;

// Status panels start folded to their headline; the choice is remembered, one for the lead's summary and one for all member panels.
// In the inspector there is room, so nothing folds there. Storage that fails means folded.
const openKey = { lead: "coteam.leadopen", member: "coteam.memberopen" }, isOpen = {};
for (const w in openKey) { try { isOpen[w] = localStorage.getItem(openKey[w]) === "1"; } catch (e) { isOpen[w] = false; } }
function toggleStatus(w) {
  isOpen[w] = !isOpen[w];
  try { localStorage.setItem(openKey[w], isOpen[w] ? "1" : "0"); } catch (e) {}
  render();
}
// Fill a status panel from a member; redraws only when the text changed, so polling keeps scroll and selection.
// o: the member in the overview; the icon and border follow its live state, not what the text says. which: "lead" or "member", whose headline (outside the inspector) is a button that folds the panel to one line. Only the lead's shows "Needs you".
// The team status names its members: each such row gets that member's state icon, kept current in place.
function mateIcons(box, list) {
  for (const k of box.querySelectorAll(".notes > .kv > .k")) {
    const name = k.textContent.replace(/\([^)]*\)/g, "").trim().replace(/^@/, "").toLowerCase();
    const m = list.find(x => x.name === name || x.display?.toLowerCase() === name);
    const i = k.querySelector(".st");
    if (!m) { i?.remove(); continue; }  // fired or renamed: no state to show
    // a changed state gets a new dot, not a new class: its turn is timed as it is made
    if (!i) k.prepend(st(m.state));
    else if (i.getAttribute("aria-label") !== m.state) i.replaceWith(st(m.state));
  }
}
function drawStatus(box, m, o, which) {
  const [head, ...rest] = (m?.status || "").trim().split("\n"), notes = rest.join("\n").trim();
  const sc = m ? liveState(m, o) : "", age = asOf(head, teamState(m?.name, sc, teamOf(team)?.members || members), m?.status_ts), live = m && progress(o);
  const dock = box.parentNode?.id === "insp";
  // in the panel the heading dates the status; above the log only a stale "working" is dated, after its headline
  const when = dock && head && m?.status_ts ? `as of ${ago(m.status_ts)}` : "";
  const folded = !dock && !isOpen[which], need = folded && which === "lead" ? needsOf(m?.status) : "";
  const k = JSON.stringify([head, notes, dock, folded, sc, age != null]);  // need comes from head and notes
  box.hidden = !head && !live;
  if (box.dataset.k !== k) {  // the live line and the stale age tick, so they're updated in place below, outside the key
    const had = box.contains(document.activeElement);  // a click on the fold button redraws it: keep the focus
    box.dataset.k = k; box.className = `status ${sc}${folded ? " sfolded" : ""}`;
    const line = h(dock ? "div" : "button", { class: "sfold", type: !dock && "button", "aria-expanded": !dock && String(!folded), title: folded ? head + (need && `  Needs you: ${need}`) : false, onclick: !dock && (() => toggleStatus(which)) },
      !dock && el("span", "chev", folded ? "▸" : "▾"), sc && st(sc), headline(head || (which === "lead" ? "team status" : "status"), dock && age != null ? "" : age), need && el("span", "tag", "Needs you"), need && el("span", "nt", need));
    box.replaceChildren(...[dock && h("div", { class: "shead" }, "Team status", el("span", "when")), line,
      !folded && el("div", "live ticker"), !folded && notes && h("div", { class: "notes entry" }, ...md(notes, true))].filter(Boolean));
    if (had) box.querySelector("button")?.focus();
  }
  const a = !dock && age != null && box.querySelector(".age"), w = dock && box.querySelector(".when");
  if (a) a.textContent = age;
  if (w) w.textContent = when;
  if (which === "lead") mateIcons(box, teamOf(team)?.members || []);
  const l = box.querySelector(".ticker");
  if (l) { l.replaceChildren(...live || []); l.hidden = !live; }
}

// The inspector, right of the chat, shows what otherwise sits above the log and under the team's name: the same nodes move
// there and back, so nothing is drawn twice, and with it folded (or on another panel, or narrow) nothing is lost.
const INSP = "coteam.insp";
const noDock = () => innerWidth <= 1000 * uiZoom();  // app.css's one-column layout, at the interface size
let inspShut = false; try { inspShut = localStorage.getItem(INSP) === "0"; } catch (e) {}
const docked = () => $("tab-chat").classList.contains("docked");
function drawInsp() {
  const on = tab === "chat" && !inspShut && !noDock(), at = document.activeElement;  // read first: a moved node blurs
  $("inspbtn").hidden = noDock();
  $("inspbtn").setAttribute("aria-expanded", String(!inspShut));
  $("insp").hidden = !on;
  if (on === docked()) return;  // only on a change: a moved node loses focus
  $("tab-chat").classList.toggle("docked", on);
  if (on) { $("insp-member").before($("lead-status")); $("insp-team").before($("bg"), $("pins")); $("insp-team").append($("t-facts")); }
  else { $("conv-head").after($("lead-status")); $("status").before($("bg")); $("logbox").prepend($("pins")); $("t-name").after($("t-facts")); }
  pinsOpen = false; drawPins();
  if (!on && at === $("insp-set")) $("t-gear").focus();  // the panel's Settings link hid with it
  else if (on && at === $("t-gear")) $("insp-set").focus();  // and the gear hides when docked
  else if (at && at !== document.activeElement && at.isConnected) {
    at.focus({ preventScroll: true });  // before render(): drawStatus keeps the focus it finds
    if (at !== document.activeElement && $("pins").contains(at)) $("pinbtn").focus({ preventScroll: true });  // the pins folded into their button
    else if (at !== document.activeElement && $("t-facts").contains(at)) $("t-gear").focus({ preventScroll: true });  // the facts hid with the team's header
  }
  drawFacts();  // after the focus above: it keeps the spend link's
  render(); fit();  // fit: the composer's width changed (on a window resize, after the resize handler measured)
}
$("inspbtn").onclick = () => {
  inspShut = !inspShut; try { localStorage.setItem(INSP, inspShut ? "0" : "1"); } catch (e) {}
  drawInsp();
};
window.addEventListener("resize", drawInsp);  // a new interface size fires this too
// The inspector's "This member": what the header, the composer's tools and the line under it know, as rows.
function drawAbout(m, o, usage) {
  const box = $("insp-member"), c = m?.context, cut = c?.limit || c?.window, dflt = o && effortChoices(m.cli, o.model_set, o.ran).dflt;
  const rows = m ? [["Runs on", [`${CLI_NAMES[m.cli]}, ${modelLabel(m.cli, shownModel(m, o))}`, m.effort || dflt && `${dflt} (default)`].filter(Boolean).join(" · ")],
    c && ["Context", cut ? `${tok(c.tokens)} of ${tok(cut)} (${ctxText(m).pct}%)` : `${tok(c.tokens)} tokens`],
    ["Folder", folderOf(m), m.workdir], m.branch && ["Branch", m.branch],
    m.groups.length && ["Groups", m.groups.join(", ")], usage && ["Spent", usage]].filter(Boolean) : [];
  box.hidden = !m;
  const since = compacting(m, o), cbox = $("compact"), was = cbox.querySelector(".ctime")?.dataset.since;
  cbox.hidden = !since;
  if (since && was !== since) cbox.firstChild.replaceChildren("Compacting context… ", ctime(since));  // not on every poll: the bar's animation would restart
  const dl = box.lastElementChild;
  rows.flatMap(([name, v, title]) => [["dt", name], ["dd", v, title]]).forEach(([tag, text, title], i) => {
    const e = dl.children[i] || dl.appendChild(el(tag));
    if (e.textContent !== text) e.textContent = text;  // only what changed: a poll must not drop a selection
    e.title = title || "";
  });
  while (dl.children.length > 2 * rows.length) dl.lastElementChild.remove();
}

// The shown member's plan (Claude's TodoWrite, Codex's update_plan), from /api/members; it lasts as long as the turn.
// In Details it is a section of its own; with them shut, a line above the composer that opens to the list.
let planOpen = false;
try { planOpen = localStorage.getItem("coteam.planopen") === "1"; } catch (e) {}
function planMark(s) {
  const [cls, label] = s === "completed" ? ["ck", "done"] : s === "in_progress" ? ["st working", "in progress"] : ["st idle", "not started"];
  return h("span", { class: cls, role: "img", "aria-label": label, style: s === "in_progress" && spin("working") });
}
// Where the plan is: the step in progress, else (a Codex plan never has one) the first not completed.
const currentStep = plan => plan.find(i => i.status === "in_progress") || plan.find(i => i.status !== "completed");
const planList = plan => h("ol", { class: "plan", "aria-label": "Plan" }, plan.map(i => h("li", { class: i.status }, planMark(i.status), el("span", "", i.text))));
const planCount = plan => `${doneIn(plan)} of ${plan.length} done`;
// Redrawn only on a change: a poll must not reset the list's scroll, a selection or the focus.
function fillPlan(box, plan, parts) {
  const who = `${team}/${current}`, k = plan.length ? JSON.stringify([who, plan, planOpen]) : "";
  box.hidden = !plan.length;
  // a hidden list loses its scroll when rebuilt: the same member's waits until the chat is back
  if (box.dataset.k === k || (k && box._who === who && (view !== "team" || tab !== "chat"))) return;
  box.dataset.k = k;
  const at = box.contains(document.activeElement) && document.activeElement.tagName.toLowerCase();
  const kept = box._who === who ? box.querySelector("ol")?.scrollTop : undefined;  // read before the list goes
  box._who = who;
  box.replaceChildren(...plan.length ? parts() : []);
  const list = box.querySelector("ol");
  if (list && list.scrollHeight > list.clientHeight) list.tabIndex = 0;  // a capped list scrolls from the keyboard too
  const now = list && kept === undefined && list.children[plan.indexOf(currentStep(plan))];
  if (kept !== undefined && list) list.scrollTop = kept;
  else if (now) list.scrollTop = now.offsetTop - list.children[0].offsetTop;  // a list that just opened shows where the plan is
  if (at) (box.querySelector(at) || box.querySelector("button"))?.focus({ preventScroll: true });
}
// A press on the line: a redraw now would swap the button and lose its click, so it waits for the release (as the limits strip does).
let planHeld = false;
$("plan").addEventListener("pointerdown", () => { planHeld = true; });
for (const t of ["pointerup", "pointercancel", "blur"]) window.addEventListener(t, () => { if (planHeld) { planHeld = false; setTimeout(render); } });  // after the click
function drawPlan(plan) {
  if (planHeld) return;
  plan = plan || [];  // none: absent, null or empty
  const dock = docked();
  fillPlan($("insp-plan"), dock ? plan : [], () => [h("div", { class: "shead" }, "Plan", el("span", "when", planCount(plan))), planList(plan)]);
  fillPlan($("plan"), dock ? [] : plan, () => {
    const now = currentStep(plan);
    const line = h("button", { class: "sfold", type: "button", "aria-expanded": String(planOpen), onclick: () => {
      planOpen = !planOpen;
      try { localStorage.setItem("coteam.planopen", planOpen ? "1" : "0"); } catch (e) {}
      drawPlan(plan);
    } }, el("span", "chev", planOpen ? "▾" : "▸"), el("b", "", "Plan"), el("span", "cnt", planCount(plan)),
      !planOpen && now ? [planMark(now.status), h("span", { class: "cur", title: now.text }, now.text)] : null);
    return planOpen ? [line, planList(plan)] : [line];
  });
}

// Sandbox blocks: the server logs a "block" entry (domain, then the command) when a turn's command hit a domain not on allow_domains.
// A block is open while its domain isn't allowed and it's newer than the last Dismiss (kept in this browser, like unread).
const BLK = "coteam.blockgone";
let blkGone = {}; try { blkGone = JSON.parse(localStorage.getItem(BLK) || "{}") || {}; } catch (e) {}
const domOk = (list, d) => list.some(p => p === d || (p.startsWith("*.") && d.endsWith(p.slice(1))));
const gone = (t, name, d, ts) => (blkGone[`${t}/${name}/${d}`] || "") >= ts;
const openBlocks = (t, m) => !t.allow_domains || t.archived ? [] : (m.blocks || []).filter(b => !domOk(t.allow_domains, b.domain) && !gone(t.id, m.name, b.domain, b.ts));
const nBlocked = (t, m) => new Set(openBlocks(t, m).map(b => b.domain)).size;
const bdot = () => h("i", { class: "bdot", role: "img", title: "a command was blocked by the sandbox", "aria-label": "a command was blocked by the sandbox" });
async function setDomains(t, fn) {  // the page's only write: one line of allow_domains, through the settings API
  const cur = ((await api("/api/settings", null, t)).allow_domains || "").split(/[\n,]/).map(x => x.trim()).filter(Boolean), list = fn(cur);
  await api("/api/settings", { allow_domains: list.join("\n") }, t);
  const ot = teamOf(t); if (ot) ot.allow_domains = list;
}
const redraw = () => { paintBlocks(); render(); drawRail(); };  // function declarations below are hoisted
function paintBlock(box) {
  const { t, name, domain, cmd, ts } = box._blk, ot = teamOf(t), mem = nameOf(name);
  if (!ot?.allow_domains) { box.hidden = true; return; }  // sandbox off now: an old notice means nothing
  box.hidden = false;
  const allowed = domOk(ot.allow_domains, domain), undo = box._until > Date.now() && !ot.archived;
  const quiet = gone(t, name, domain, ts) || ot.archived;  // an archived team is read-only: no buttons
  box.className = "entry block" + (allowed ? (undo ? " ok" : " quiet") : quiet ? " quiet" : "");
  const act = (label, fn, cls) => h("button", { class: "small " + cls, type: "button", onclick: guard(fn) }, label);
  if (allowed && undo) {
    box.replaceChildren(el("span", "", "✓ "), h("span", null, h("b", null, domain), ` allowed - applies from ${mem}'s next turn`),
      h("span", { class: "acts" }, act("Undo", async () => { box._until = 0; await setDomains(t, l => l.filter(x => x !== domain)); redraw(); })));
    setTimeout(paintBlocks, 8100);
  } else if (allowed) box.replaceChildren(h("span", null, h("b", null, domain), " was blocked, allowed now"));
  else if (quiet) box.replaceChildren(h("span", null, h("b", null, domain), ot.archived ? " was blocked by the sandbox" : " was blocked, dismissed"));
  else box.replaceChildren(el("span", "", "⛔ "), h("span", null, h("b", null, domain), " blocked by the sandbox ", el("span", "muted", `(${mem}, `), el("span", "mono muted", cmd.slice(0, 80)), el("span", "muted", ")")),
    h("span", { class: "acts" },
      act(`Allow ${domain}`, async () => { await setDomains(t, l => l.includes(domain) ? l : [...l, domain]); box._until = Date.now() + 8000; redraw(); }, "primary"),
      act("Dismiss", async () => { blkGone[`${t}/${name}/${domain}`] = ts; try { localStorage.setItem(BLK, JSON.stringify(blkGone)); } catch (e) {} redraw(); }, "")));
}
// The "spend cap reached" note that holds the member's turns gets the raise buttons: the latest one, with no turn after it,
// while a message of theirs still waits.
function paintCap() {
  const log = $("log"), last = [...log.querySelectorAll(".entry.capnote, .entry.msg:not(.draft), .entry.reply, .entry.tool")].pop();
  const t = teamOf(team), waiting = t?.members.find(m => m.name === current)?.queued;
  for (const box of log.querySelectorAll(".entry.capnote")) {
    const acts = box === last && waiting ? capActs(t) : [], sig = acts.map(a => a.textContent).join();
    if ((box._cap || "") === sig) continue;  // unchanged: a rebuild would drop focus
    box._cap = sig;
    box.querySelector(".capacts")?.remove();
    if (sig) box.append(h("span", { class: "capacts" }, acts));
  }
}
const paintBlocks = () => { document.querySelectorAll("#log .entry.block").forEach(paintBlock); paintCap(); };
const liveState = (m, o) => o?.state || (m.busy ? "working" : m.queued ? "queued" : "idle");  // before the overview has them, and for fired members
const subs = m => m.subagents ? `${m.subagents} subagent${m.subagents > 1 ? "s" : ""}` : "";  // a turn's running subagents: a count only, they are not members
// The header's state: how long it has been working and how much the model has written, so long thinking doesn't look stuck.
// Compacting the context says so instead (Claude gives no progress figure, only when it began); its clock ticks on its own (below).
function drawState(now, o, m) {
  const n = now === "working" && outTok(m), c = now === "working" && compacting(m, o);
  $("cstate").className = now;
  $("cstate").replaceChildren(...c ? ["compacting ", ctime(c)] : [now === "working" && o?.since ? `working ${span(o.since.ts)}` : now,
    ...n ? [h("span", { class: "muted", title: "output tokens generated in this turn" }, ` · ${n}`)] : []]);
}
const ctime = ts => h("span", { class: "ctime", "data-since": ts, "aria-hidden": "true" }, mmss(ts));  // the ticking time stays out of the live region: "compacting" is announced once
setInterval(() => document.querySelectorAll(".ctime").forEach(e => { e.textContent = mmss(e.dataset.since); }), 1000);
// The assistant chat's pet, all teams at once. Every redraw makes a new node, so the arm's tip goes on by the clock (6000: app.css).
function pipHead(state) {
  const art = pipArt(state), label = `All teams: ${pipSays(state, over.teams)}`, wave = art.querySelector(".wave");
  if (wave) wave.style.animationDelay = `-${Date.now() % 6000}ms`;
  return h("span", { class: "pipbox", role: "img", title: label, "aria-label": label }, art);
}
const whoOf = from => from === "lead" && isAssistant(teamOf(team)) ? "Assistant" : nameOf(from);  // the log's and header's name for it
function render() {
  const ot = teamOf(team), state = n => ot?.members.find(m => m.name === n);
  const m = members.find(m => m.name === current), u = m && ot?.by_member[m.name];
  // the composer's model button implies the CLI and names the model; where the composer is hidden (app.css: read-only), the badge does
  const noComposer = readOnly(m, ot);
  lockChoices(); composerCheck();
  const pet = m?.name === "lead" && isAssistant(ot) ? pipState(over.teams) : null;
  $("conv-head").classList.toggle("asst", !!pet);  // its name stands alone, with no team before it (app.css)
  $("title").replaceChildren(...(m ? [pet ? pipHead(pet) : avatar(m), whoOf(m.name), ...(noComposer ? [" ", badge(m, shownModel(m, state(m.name)))] : []), m.state === "fired" ? el("span", "muted", ` fired${m.fired_at ? " " + time(m.fired_at) : ""}`) : ""] : ["No members"]));
  $("title").title = m ? whoOf(m.name) : "";  // truncated in a narrow header
  const o = m && state(m.name), now = m && m.state !== "fired" && !ot?.archived ? liveState(m, o) : "";
  drawState(now, o, m);
  $("say").closest(".conv").classList.toggle("ro", m?.state === "fired");  // a fired member's chat is read-only
  const usage = u ? [`${u.turns} turn${u.turns === 1 ? "" : "s"}`, `${tok(u.tokens_in + u.tokens_out)} tokens`, (m.cli !== "codex" || u.cost_usd) && usd(u.cost_usd, u.estimate)].filter(Boolean).join(", ") : "";
  // folder and branch sit under the composer; a read-only chat has none, so there they stay up here
  const front = m ? [m.state === "fired" && (m.branch || (m.repo ? m.workdir : "team folder")), m.groups.length ? `groups: ${m.groups.join(", ")}` : "", usage].filter(Boolean).join("   ") : "";
  $("where").replaceChildren(...(front ? [el("span", "", front)] : []));
  drawAbout(m, o, usage);
  drawTools(m, ot);
  // Background commands and subagents of the running turn: they go on after the member has replied. A background Bash
  // command (one with an id) gets its own Stop. A task's node stays put while it runs (a replaced button loses its click); times update in place.
  // shortcut: a task listed before the pressed Stop that ends mid-click still shifts it, so that click is lost; pin positions if it bites.
  const bg = m?.background || [], box = $("bg"), name = current, t0 = team, who = JSON.stringify([t0, name]);
  const key = (t, i) => JSON.stringify([t.id || i, t.description, t.since]), keys = new Set(bg.map(key));  // no id (no Stop): by position, so rows stay distinct
  box.hidden = !bg.length;
  box.title = bg.map(t => `${t.description} (${span(t.since)})`).join(", ");
  if (box.dataset.k !== who) { box.dataset.k = who; box.replaceChildren(el("span", "n")); }  // another member: start over
  box.querySelectorAll(".task").forEach(e => keys.has(e.dataset.k) || e.remove());
  bg.forEach((t, i) => {
    const k = t.id && tailKey(t0, name, t.id);
    const e = box.querySelector(`.task[data-k="${CSS.escape(key(t, i))}"]`) || box.appendChild(h("span", { class: "task", "data-k": key(t, i), "data-id": t.id || null },
      t.id ? h("button", { class: "d", type: "button", title: "Show its latest output", onclick: () => {
        bgOpen.has(k) ? bgOpen.delete(k) : bgOpen.add(k);
        const e = $("bg").querySelector(`.task[data-id="${CSS.escape(t.id)}"]`);
        if (e) drawTail(e, t, k);
        if (bgOpen.has(k)) loadTails(); }}, t.description) : el("span", "d", t.description), el("span", "t"), el("span", "s"),
      t.id && h("button", { class: "small", type: "button", title: "Stop this background command; the member is told you stopped it", onclick: guard(async () => {
        if (name !== current || t0 !== team) return;  // drawn for another member or team
        await api("/api/bgstop", { name, id: t.id }, t0); loadMembers(); }) }, "Stop")));
    e.querySelector(".t").textContent = span(t.since);
    e.querySelector(".s").textContent = t.step || "";  // a subagent's latest tool call
    if (k) drawTail(e, t, k);
  });
  box.firstChild.textContent = bg.length;  // app.css words it: "2 running:", or the panel's heading with the count
  drawPlan(m?.plan);
  drawTopics();
  // The lead's status is the panel on top of the Chat tab, so the member header skips it.
  const lead = members.find(m => m.name === "lead");
  drawStatus($("lead-status"), lead, state("lead"), "lead");
  const other = m?.name === "lead" ? null : m;  // the lead's status is the top panel
  drawStatus($("status"), other, other && state(other.name), "member");
  $("stop").disabled = !m?.busy || !m.turn;  // between turns there is no turn to name
  $("stop").hidden = !m;
  $("terminal").hidden = !m || m.state === "fired" || !!ot?.archived;  // like Fire: an active member of a live team
  $("fire").hidden = !m || m.name === "lead";
  $("searchbtn").hidden = !m;
  // The CLI's guess at the next prompt, shown as the empty composer's placeholder; Tab takes it.
  suggestion = m && !m.busy && !m.queued ? m.suggestion || "" : "";
  if ($("msg").placeholder !== hint()) fit();  // not on every poll: refitting would jump a scrolled box
}

function select(name) {
  if (name !== current) openChat(name, savedTab(name));
}
// A member's chat, or one topic of it: each keeps its own log nodes, scroll place and draft.
function openChat(name, id) {
  const key = name && chatKey(team, name, id);
  stash(); swapDraft(key); current = name; topic = id; naming = null; $("tp-menu").hidePopover?.(); $("log").removeAttribute("data-empty"); next = 0; oldest = 0; disarm("fire"); setReply(); closePanels(); closeSearch();
  pins = []; drawPins(); $("log").replaceChildren(); $("log").removeAttribute("data-nomsg"); $("queue").hidden = true; $("queue").dataset.k = ""; queuedMine = []; thumbWait = []; pin(true); lastIn = null;
  const old = key && saved.get(key);
  if (old) {  // back to a chat we left: same nodes (open tool groups, loaded thumbnails), the loadLog below catches up from old.next
    $("log").replaceChildren(...old.nodes); next = old.next; oldest = old.oldest; thumbWait = old.thumbWait; lastTop = old.lastTop; pin(old.pinned); lastIn = [...old.nodes].reverse().find(n => n._in) || null;
    unseen = old.newmsg; drawJump(); restoreScroll();  // the saved place only: logKey is still null
  }
  logKey = key;
  const stale = $("log").querySelector(":scope > .unread-line");  // the last visit's
  // removed after the restore, so the browser's scroll anchoring keeps the reader's message in place: take its new position
  if (stale) { stale.remove(); if ($("log").offsetParent) lastTop = $("log").scrollTop; }
  since = null; openSeq++; lineWait = null;
  if (name && view === "team" && tab === "chat") history.replaceState(null, "", `#/teams/${team}/chat/${name}`);
  drawRail();  // the tree marks the member on screen
  render();
  fit();  // the restored draft's height
  restoreScroll();  // after render, which can resize the log; if the log is hidden, drawPanel gets here once it shows
  poll(loadCommands)();
  loadLog();
}

// Chat background (app.css .bg-*), this browser's like the theme: none, or one class on the log. Set as this script loads, before the log can show.
const CHAT_BGS = { dots: "Dots", grid: "Grid", plus: "Plus", fade: "Fade" };
let chatBg = "";
function setChatBg(v) { chatBg = Object.hasOwn(CHAT_BGS, v) ? v : ""; $("log").className = chatBg && `bg-${chatBg}`; }
try { setChatBg(localStorage.getItem("coteam.chatbg")); } catch (e) {}
// Thumbnails under replies. A reply can be drawn before the page has the file list (the list grows when a turn ends),
// so replies naming an image stay pending and the list is fetched again on the next polls for a minute.
let thumbWait = [], thumbsBusy = false, pinned = true;  // pinned: the log was at the bottom
// pinned changes only here: a scroll event that moved the log up unpins it,
// unless the browser did the moving: it clamped scrollTop because the content got shorter (a reader a little above the bottom, a
// draft gone), which leaves the log at its bottom, so pinned. Told by lastTop being past the new maximum; the 1 px is rounding.
// A move down pins at the bottom. Layout changes alone never flip it.
let lastTop = 0;
// Chats we left, by team/member, so coming back continues where the reader was.
// shortcut: memory only, a reload starts every chat at the bottom; persist it if that becomes a complaint.
const saved = new Map();
let logKey = null;  // whose nodes are in #log now
function stash() {  // lastTop, not scrollTop: the log is hidden (scrollTop 0) on other tabs and views
  draftBox?.remove(); draftBox = null;  // a stale draft must not come back with the nodes
  if (logKey) saved.set(logKey, { nodes: [...$("log").childNodes], next, oldest, thumbWait, pinned, lastTop, newmsg: unseen });
  logKey = null;
}
// Only once the log is shown and laid out; a no-op while it is hidden, drawPanel tries again when chat shows.
function restoreScroll() {
  const l = $("log");
  if (l.offsetParent) {
    if (pinned) toBottom();
    else { const want = lastTop; l.scrollTop = want; if (want - l.scrollTop > 1) toBottom(); else lastTop = l.scrollTop; }  // clamped: the content is shorter now, so it is the bottom
    if (logKey && tab === "chat") catchUp(l);  // no logKey during a team switch; route() sets tab before the DOM follows
    if (lineWait?.isConnected) { toBottom(); showFrom(lineWait); }
    lineWait = null;
  }
}
// The one place for "this member's chat is on screen" (opened, fresh or cached, or back on the Chat tab): unless a divider is
// there already, one goes before the first drawn answer not yet read; then what is drawn is read.
function catchUp(l) {
  const answers = [...l.children].filter(n => n._answer);
  if (seen && since === null && !l.querySelector(":scope > .unread-line")) {
    // read before markSeen; the next load places the divider if no drawn answer is newer
    since = (seen[logKey] || "").split("#")[0];  // a topic's mark carries a count too
    const box = answers.find(b => b._answer > since);
    if (box) box.before(lineWait = unreadLine());
  }
  readLog();
}
// Read = drawn. The member's own mark (the tree's and the dashboard's dot) goes up to the last answer in the log, but waits
// while a topic, or All, still has unread ones: it would pass them.
function readLog() {
  const list = members.find(x => x.name === current);  // not loaded yet: its topics aren't known
  if (!list || !$("log").offsetParent || topicsOf(current).some(x => tpCount(x)) || allCount(list)) return;
  const last = [...$("log").children].filter(n => n._answer).at(-1);
  if (last) markSeen(team, current, last._answer);
}
// A topic's answers are read on its own tab, or in All once every unread one is inside the drawn window; so are the ones
// with no topic ("all"), in All only.
// known: [id, answer times] from before the log request, so what it drew holds them.
function readTopics(known) {
  const from = !topic && oldest ? [...$("log").children].map(nodeEntry).find(Boolean)?.ts : "";  // All: what is above this isn't drawn
  // shortcut: a result is stamped after its message, so one just across the window's edge counts as drawn
  for (const [id, times] of known) {
    const fresh = unreadTimes(times, seen?.[`${team}/${current}/${id}`]);
    if (fresh.length && !(fresh.at(-1) < from)) markSeen(team, `${current}/${id}`, tpMarkAt(times));
  }
}
const unreadLine = () => h("div", { class: "unread-line", role: "separator", "aria-label": "New" }, "New");
let lineWait = null;  // a divider drawn while the log was hidden: scrolled to once it shows
// From the bottom: brings box's top near the top of the log; stays put if it is already in clear view.
function showFrom(box) {
  const l = $("log"), gap = () => box.getBoundingClientRect().top - l.getBoundingClientRect().top;
  if (gap() >= 10) return;
  l.scrollTop += gap() / uiZoom() - 10;
  lastTop = l.scrollTop;
  unseen = true; pin(false);
}
// The button under the log: shown whenever it isn't at the bottom; a round ↓, or "New messages ↓" once something arrived meanwhile.
let unseen = false;
function drawJump() {
  const b = $("newmsg");
  b.hidden = pinned; b.classList.toggle("round", !unseen);
  b.textContent = unseen ? "New messages ↓" : "↓";
  unseen ? b.removeAttribute("aria-label") : b.setAttribute("aria-label", "Jump to the latest message");
}
function pin(v) { pinned = v; if (v) unseen = false; drawJump(); }
function toBottom() { const l = $("log"); l.scrollTop = l.scrollHeight; lastTop = l.scrollTop; pin(true); }
$("log").onscroll = ev => {
  const l = ev.target, dist = l.scrollHeight - l.scrollTop - l.clientHeight, up = l.scrollTop < lastTop, clamped = lastTop - (l.scrollHeight - l.clientHeight) > 1;
  // No movement: the event of our own toBottom/restore, delivered after the layout changed (a row appeared, the log got shorter),
  // so dist looks like a scroll away from the bottom. Not the reader's doing: leave pinned alone, and if it was at the bottom
  // go back there (the box may have been taller only for a moment inside one task, which the ResizeObserver below never sees).
  if (l.scrollTop !== lastTop) { lastTop = l.scrollTop; pin(up && !clamped ? pinned && dist < 1 : dist < 4); }
  else if (pinned && dist >= 1) toBottom();
  markSoon();
};
// A pinned log stays at the bottom when its box changes height (status, queue or Pinned rows appearing).
new ResizeObserver(() => { if (pinned && $("log").offsetParent) toBottom(); }).observe($("log"));
$("newmsg").onclick = () => { toBottom(); };
function thumb(f, chip = f.upload && fileChip(f.path)) {
  const url = fileUrl(f);  // both made now: an image can fail after a switch to another team
  const a = h("a", { href: url, target: "_blank", rel: "noopener", onclick: viewImage },
    h("img", { src: url, alt: fileName(f.path), loading: "lazy",
      onload: () => { if (pinned) toBottom(); }, onerror: () => chip ? a.replaceWith(chip) : a.remove() }));  // a sent file stays reachable; a report's path stays readable
  return a;
}
// A message of yours ends with the server's "Attached files:" list (attach() in messages.py). Agents need the paths; the page shows the files.
// Only absolute paths named as attach() names uploads count, so a list typed by hand stays text.
const UPLOAD = /^- \/.*\/uploads\/[^/]+\/\d{8}-\d{6}-[0-9a-f]{6}-[^/]*$/;  // one line of that list
function attached(text) {  // [the words, the paths]; found from the end, as one regex over the whole text is quadratic in its newlines
  const head = "Attached files:\n", at = text.lastIndexOf(head);
  if (at < 0 || at && text[at - 1] !== "\n") return [text, []];
  const lines = text.slice(at + head.length).replace(/\n$/, "").split("\n");
  if (!lines.every(l => UPLOAD.test(l))) return [text, []];
  let end = at;
  while (text[end - 1] === "\n") end--;
  return [text.slice(0, end), lines.map(l => l.slice(2))];
}
const fileName = p => p.split("/").pop().replace(/^\d{8}-\d{6}-[0-9a-f]{6}-/, "");
const brief = text => { const [words, paths] = attached(text); return words || paths.map(fileName).join(", "); };  // where a message shows in short
const fileChip = path => h("a", { class: "fchip", href: fileUrl({ path }), target: "_blank", rel: "noopener", title: path }, fileName(path));
const attachment = path => IMG.test(path) ? thumb({ path, upload: true }) : fileChip(path);
async function showThumbs() {
  if (thumbsBusy || !thumbWait.length || view !== "team") return;
  thumbsBusy = true;
  const t = team;
  try {
    const files = await api(`/api/files?team=${encodeURIComponent(t)}`);
    if (t !== team) return;
    thumbWait = thumbWait.filter(p => {
      const found = p.path ? files.filter(f => f.path === p.path && f.exists) : chatImages(p.text, files);
      if (!p.path) p.box.replaceChildren(...found.map(f => thumb(f)));
      else if (found.length) p.chip.replaceWith(shot(p.path));  // a report card's screenshot
      return !found.length && Date.now() - Date.parse(p.ts) < 60000;
    });
    if (pinned) toBottom();
  } finally { thumbsBusy = false; }
}

// Messages waiting for the selected member, above the composer. Not in the log until their turn starts.
let queueOpen = false, qAll = new Set(), qBusy = false;
let queuedMine = [];  // your messages waiting for the member shown, {text, topic}: one that quotes a question of its topic answers it
try { queueOpen = localStorage.getItem("coteam.queueopen") === "1"; } catch (e) {}
function drawQueue(items) {
  const m = members.find(x => x.name === current), here = topic ? items.filter(e => e.topic === topic) : items;
  const open = topic ? tpQueueOpen : queueOpen, running = m?.topics?.find(x => x.running), one = new Set(items.map(e => e.topic)).size === 1 && topicOf(items[0]?.topic);
  const box = $("queue"), name = current, t = team, k = JSON.stringify([here, open, [...qAll], topic, m?.busy, running?.name, m?.topics?.map(x => x.name)]);
  box.hidden = !here.length;
  if (box.dataset.k === k) return;  // polls redraw only on change: scroll and selection survive
  box.dataset.k = k;
  const had = box.contains(document.activeElement);
  const why = topic ? m?.busy && ` · waits until ${nameOf(name)} finishes its turn${running && running.id !== topic ? ` in ${running.name}` : ""}` : one && ` in ${one.name}`;
  const fold = h("button", { class: "sfold", type: "button", "aria-expanded": String(open), onclick: () => {
    if (topic) tpQueueOpen = !tpQueueOpen;
    else {
      queueOpen = !queueOpen;
      try { localStorage.setItem("coteam.queueopen", queueOpen ? "1" : "0"); } catch (e) {}
    }
    drawQueue(items);
  } }, el("span", "chev", open ? "▾" : "▸"), `${here.length} queued${topic ? " here" : ""}`, why ? el("span", "qwhy", why) : null);
  box.replaceChildren(fold, ...(open ? [h("ol", null, ...here.map(e => {
    const [words, paths] = attached(e.text), key = `${e.ts}|${e.text}`, all = qAll.has(key), long = words.length > 200 || words.split("\n").length > 3;
    const into = !topic && !one && topicOf(e.topic);
    return h("li", null, h("div", { class: "meta" }, el("b", "", nameOf(e.from)), e.ts && ` · ${time(e.ts)}`, into ? ` · in ${into.name}` : null),
      words && el("div", `qt${all ? " all" : ""}`, words), paths.length > 0 && h("div", { class: "thumbs" }, ...paths.map(attachment)),
      long && h("button", { class: "small", type: "button", onclick: () => { all ? qAll.delete(key) : qAll.add(key); drawQueue(items); } }, all ? "Show less" : "Show all"),
      h("button", { class: "small", type: "button", onclick: guard(async () => {
        if (name !== current || t !== team) return;  // drawn for another member or team
        await api("/api/queue-drop", { name, id: e.id || "", ts: e.ts || "", from: e.from, text: e.text, topic: e.topic || "" }, t);
        if (name !== current || t !== team) return;  // switched meanwhile: this log and queue are another chat's
        queuedMine = queuedMine.filter(x => x.text !== e.text || x.topic !== (e.topic || ""));  // an answer taken back opens its question
        const known = new Set(topicsOf(name).map(x => x.id));  // a question in another topic isn't the one it answered
        for (const b of $("log").children) if (b._quote && e.text.startsWith(b._quote) && (known.has(b._e?.topic) ? b._e.topic : "") === (e.topic || "")) openAsks(b);
        settleChoices();
        await loadMembers(); await loadQueue();
      }) }, "Remove"));
  }))] : []));
  if (had) box.querySelector("button")?.focus();
}
async function loadQueue() {
  const name = current, t = team, m = members.find(x => x.name === name);
  if (view !== "team" || tab !== "chat" || !m || qBusy || (!m.queued && !queuedMine.length && $("queue").hidden)) return;  // hidden may only mean: none for this topic
  qBusy = true;
  try {
    const items = m.queued ? await api(`/api/queue/${name}`) : [];
    if (name !== current || t !== team) return;  // a late answer for the member we left is dropped
    queuedMine = items.filter(e => e.from === "you").map(e => ({ text: e.text, topic: e.topic || "" }));
    drawQueue(items); settleChoices();
  } finally { qBusy = false; }
}

// Which options your message picked: only what the buttons send, the option itself (one block) or its "question: option" line (several).
const pickedIn = (ask, own, one) => ask.options.map(o => o.text).filter(o => one ? own === o : own.split("\n").includes(`${ask.q}: ${o}`));
function closeAsks(box, own) {  // box: an entry with ```choice blocks; own: what you wrote
  if (box._send) box._send.hidden = true;
  for (const ask of box._choices) {
    const picked = pickedIn(ask, own.trim(), box._choices.length === 1);
    ask.buttons.forEach((b, i) => { b.disabled = true; b.classList.toggle("chosen", picked.includes(ask.options[i].text)); });
  }
  box._closed = true;
}
function openAsks(box) {  // the send failed, or the queued answer was removed
  for (const b of box._choices.flatMap(a => a.buttons)) { b.disabled = false; b.classList.remove("chosen"); }
  if (box._send) box._send.hidden = Object.keys(box._picks).length < box._choices.length;
  box._closed = false;
}
// Makes the blocks of one message answer it, as a Reply. One block: a click sends the option. Several: a click picks, then Send.
function wireChoices(box, asks, who, text, name, t) {
  const picks = box._picks = [];
  box._quote = quoted(replyRef(who, text), "");  // what an answer to this message starts with
  const answer = async words => {
    if (box._closed) return;
    closeAsks(box, words);  // at once: a second click must not send twice
    try { await sendTo(t, name, box._quote + words, [], topicOf(box._e?.topic)?.id, true, "choice"); }  // into the question's topic, from All too
    catch (e) { openAsks(box); throw e; }
    if (name === current && t === team) toBottom();
    loadLog(); loadMembers();
  };
  box._choices = asks;
  if (asks.length > 1) {
    box._send = h("button", { type: "button", class: "primary choice-send", onclick: guard(() => answer(asks.map((a, i) => `${a.q}: ${picks[i]}`).join("\n"))) }, "Send");
    box._send.hidden = true;
    asks[asks.length - 1].node.after(box._send);
  }
  asks.forEach((ask, i) => ask.buttons.forEach((b, j) => b.onclick = guard(async () => {
    if (!box._send) return answer(ask.options[j].text);
    picks[i] = ask.options[j].text;
    ask.buttons.forEach(x => x.setAttribute("aria-pressed", String(x === b)));
    box._send.hidden = Object.keys(picks).length < asks.length;
    if (pinned) toBottom();
  })));
}
// A message's choices close once you have written after it (your next message in the log marks what it picked),
// or while an answer quoting it is still queued.
function settleChoices() {
  const mine = new Map(), topics = new Set(members.find(m => m.name === current)?.topics?.map(x => x.id));
  for (const b of [...$("log").children].reverse()) {
    const id = topics.has(b._e?.topic) ? b._e.topic : "";  // an answer in another topic is none to this question
    if (b._mine !== undefined) mine.set(id, b._mine);
    else if (b._choices) {
      const waiting = queuedMine.find(x => x.topic === id && x.text.startsWith(b._quote))?.text;
      if (mine.has(id)) closeAsks(b, mine.get(id));
      else if (waiting) closeAsks(b, waiting.slice(b._quote.length));
    }
  }
  lockChoices();
}
const readOnly = (m, ot) => m?.state === "fired" || !!ot?.archived || !!ot?.unreadable;  // a chat that takes no messages
function lockChoices() {  // disabled, not only dimmed: Enter on a focused button must not send
  const m = members.find(m => m.name === current), ro = readOnly(m, teamOf(team)), shut = new Set(m?.topics?.filter(x => x.closed).map(x => x.id));
  for (const f of $("log").querySelectorAll("fieldset.choice")) f.disabled = ro || shut.has(f.closest?.(".entry")?._e?.topic);
}

// Consecutive tool entries share one <details>; the last group in the log takes the next step. Closed unless the reader opened it.
function foldTool(log, box, text) {
  let g = log.lastElementChild;
  if (!g?.classList.contains("tools")) { g = h("details", { class: "tools" }, el("summary", "", "")); log.append(g); }
  g.append(box);
  g.firstChild.textContent = `${g.children.length - 1} step${g.children.length > 2 ? "s" : ""} · ${text.split("\n")[0]}`;
}

// A long message from another member shows its first lines and a Show more button.
function foldPeer(box, log) {
  let body = box.querySelector(":scope > .body");  // a report has its text there already, under the card
  if (!body) box.querySelector(".acts").after(body = h("div", { class: "body" }, ...[...box.childNodes].filter(n => !n.classList?.contains("meta") && !n.classList?.contains("acts") && !n.classList?.contains("thumbs"))));
  body.classList.add("fold");
  log.append(box);  // measured in place; the caller's append of a node already here just moves it to the same spot
  const line = parseFloat(getComputedStyle(body).lineHeight) || 20;  // hide only when the rest is worth a click: more than a line
  if (body.scrollHeight <= body.clientHeight + line) return body.classList.remove("fold");
  const b = h("button", { class: "small more", type: "button", "aria-expanded": "false", onclick: () => {
    b.setAttribute("aria-expanded", String(body.classList.toggle("fold") === false));
    b.textContent = body.classList.contains("fold") ? "Show more" : "Show less";
  } }, "Show more");
  body.after(b);
}

// The member's seen ts when the chat was opened or shown again (catchUp), until the next load is drawn; null = nothing armed.
let since = null, openSeq = 0;  // openSeq: bumped on every open, so an earlier open's answer is told apart
// Draws log entries into `log` (the real log, or a wrapper for older ones being put above): answer tags and tool groups follow the order they come in.
// Turn ticks (end of file): a turn starts at an entry the log marks `incoming` (a coteam notice or the member's own message to itself among them); older
// entries have no mark, there it is anyone else's message. Its answer is the first thing the member says after it (_said).
const startsTurn = (e, from) => !!e.incoming || from !== "" && ["msg", "reply"].includes(e.kind);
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
// What a drawn entry was drawn from, to tell what a later read of the log changes (reread).
const sigOf = e => `${e.ts}|${JSON.stringify([e.from, e.kind, e.topic ?? "", e.turn ?? "", e.filed ?? 0, e.moved ?? 0, e.text])}`;
// Where a moved message is now, for the line by it: in the topic it went to ("here") or in All.
function filedMark(f) {
  const to = topicOf(f.to), from = topicOf(f.from)?.name ?? "No topic", you = f.by === "you";
  const what = topic ? (you ? "Moved here by you" : "Filed here automatically") : `${you ? "Moved to" : "Filed in"} ${to?.name ?? "No topic"}${you ? " by you" : " automatically"}`;
  return `${what} · from ${from}`;
}
// Where the topic it was sent in shows a moved message: one line with a link to it. Alone: no answer, no Reply or Pin.
// shortcut: topic names in the lines are as they were when drawn; a rename shows once the log is drawn again
function stubOf(e) {
  const to = topicOf(e.moved.to), words = quoteParts(brief(e.text)), start = (words[1] || words[0].textContent || words[0]).trim();
  const box = h("div", { class: "entry stub" }, h("span", { class: "stub-t" }, start), " ", h("span", { class: "stub-to" }, "↪ moved to ",
    h("button", { class: "link", type: "button", onclick: guard(() => showMoved(e)) }, to?.name ?? "No topic"), e.moved.by === "you" ? " by you" : ""));
  box._stub = e;
  return box;
}
// Opens the topic a message was moved to (All for none) at the message.
async function showMoved(e) {
  openTopic(e.moved.to || "");
  const at = openSeq;  // this open's: another chat opened while it loads takes nothing of this jump
  for (let i = 0; i < 100 && (loadingLog || !next); i++) await new Promise(ok => setTimeout(ok, 50));
  if (at !== openSeq) return;
  const b = await entryOf(x => x._e && x._e.ts === e.ts && x._e.from === e.from && x._e.text === e.text, () => () => at === openSeq);
  if (b) showEntry(b);
}
// A message of yours can move into an open topic, or out of any, by its turn (every line of its answer goes with it).
function moveRows(e) {
  const here = topicOf(e.topic)?.id || "", row = (id, name) => menuRow(guard(() => moveTurn(e, id)), h("span", { class: "g" }, id === here ? "✓" : ""), el("span", "tn", name));
  return [el("div", "hd", "Move to"), row("", "No topic"), ...topicsOf(current).filter(x => !x.closed || x.id === here).map(x => row(x.id, x.name))];
}
async function moveTurn(e, id) {
  if (id === (topicOf(e.topic)?.id || "")) return;
  await api("/api/move", { name: current, turn: e.turn, topic: id }, team);
  await loadMembers(); loadLog();  // the new moves number: the log is read again
}
function draw(entries, log, name, t, fresh, unseenAfter = null) {  // unseenAfter: put the divider before the first answer newer than this
  for (const e of entries) {
    const from = e.from === "you" ? " you" : e.from === name || e.from === "coteam" ? "" : " peer";
    if (e.kind === "block") {
      const [domain, cmd = ""] = e.text.split("\n"), box = el("div", "entry block");
      box._blk = { t, name, domain, cmd: cmd.replace(/^\w+: /, ""), ts: e.ts }; box._key = pinKey(e); box._sig = sigOf(e); box._core = coreOf(e);
      log.append(box); paintBlock(box);
      continue;
    }
    if (e.moved && e.kind === "msg") { const box = stubOf(e); box._sig = sigOf(e); box._core = coreOf(e); log.append(box); continue; }
    const thumbs = el("div", "thumbs");
    const report = from !== " you" && e.from !== "coteam" && ["msg", "reply"].includes(e.kind) && reportOf(e.text), told = report ? report.rest : e.text;  // the card shows its own screenshots
    if (from !== " you" && ["msg", "reply"].includes(e.kind) && /\.(png|jpe?g|gif|webp|bmp)\b/i.test(told)) thumbWait.push({ box: thumbs, text: told, ts: e.ts });
    const [words, paths] = e.from === "you" && e.kind === "msg" ? attached(e.text) : [e.text, []];
    thumbs.append(...paths.map(attachment));  // uploads: no files list to wait for
    const who = whoOf(e.from);
    const author = e.from !== "coteam" && members.find(m => m.name === e.from);  // none for you, nor for coteam (a member may have that name)
    const parts = e.from === "you" ? quoteParts(words) : [words], asks = [];
    const asking = from !== " you" && e.from !== "coteam" && ["msg", "reply"].includes(e.kind) && asks;  // an agent's own words
    if (report) report.asks = asks;
    const box = h("div", { class: `entry ${e.kind}${from}`, style: author && `--hue: ${hueOf(author)}` },
      h("div", { class: "meta" }, el("span", "who", who), time(e.ts)),
      ["msg", "reply", "error"].includes(e.kind) && h("div", { class: "acts" }, h("button", { class: "reply-btn", type: "button", "aria-label": `Reply to ${who}`, onclick: () => setReply(who, e.text, e.topic) }, "Reply"),
        e.from === "you" && e.kind === "msg" && e.incoming && e.turn && h("button", { class: "mv-btn", type: "button", popovertarget: "tp-menu", "aria-label": "Move to a topic", onclick: ev => fillMenu(ev.currentTarget, moveRows(e)) }, "Move"),  // shown while the chat has topics (CSS)
        h("button", { class: "pin-btn", type: "button", onclick: ev => togglePin(ev.currentTarget, e) }, "Pin")),
      e.filed && e.kind === "msg" && h("div", { class: "filed" }, filedMark(e.filed)),
      ...report ? reportParts(report, e.text, e.ts) : parts.map(k => typeof k === "string" && ["msg", "reply", "error"].includes(e.kind) ? md(k, false, asking) : k), thumbs);
    if (asks.length) wireChoices(box, asks, who, e.text, name, t);
    if (e.from === "you" && e.kind === "msg") box._mine = parts[parts.length - 1];  // without the quote, which repeats the options
    if (from === " peer" && ["msg", "reply"].includes(e.kind)) { foldPeer(box, log); if (name === "lead") box.classList.add("quiet"); }  // the lead reads member reports and summarises them; entries are drawn once, so the open state stays
    if (e.kind === "msg" && (name === "lead" ? e.from === "you" : e.from !== name && e.from !== "coteam")) {
      const q = quoteParts(brief(e.text));  // the person's own words, not the quote they replied to
      box._ask = { text: (q[1] || q[0].textContent || q[0]).trim() };
    }
    if (startsTurn(e, from)) box._turn = e;  // for the turn ticks
    if (from !== "" && ["msg", "reply"].includes(e.kind)) { box._in = e; lastIn = box; }  // an incoming entry waits for the member's first own entry
    else if (e.kind === "msg" && e.from === name && lastIn) {  // only the first own entry of a turn answering someone is tagged
      const src = lastIn, words = src._ask ? src._ask.text : src._in.text.trim();
      if (!src._open) box.querySelector(".acts").after(h("button", { class: "answers", type: "button", onclick: () => src.scrollIntoView({ block: "center" }) }, `↳ ${name === "lead" && src._in.from !== "you" ? "after " : ""}${nameOf(src._in.from)}: ${words.length > 60 ? words.slice(0, 60) + "…" : words}`));
      src._open = true;
    }
    if (e.kind === "event" && e.from === "coteam" && e.text.startsWith("spend cap reached")) box.classList.add("capnote");
    box._key = pinKey(e); box._e = e; box._sig = sigOf(e); box._core = coreOf(e);  // _e: pinKey is a short hash, a search hit is matched by the entry itself
    if (unseenAfter !== null && e.kind === "msg" && e.from === name && e.ts > unseenAfter) {
      log.append(unreadLine());
      unseenAfter = null;
    }
    if (e.kind === "tool") foldTool(log, box, e.text);
    else log.append(box);
    if (from !== " you" && ["msg", "reply"].includes(e.kind)) fresh.push(box);
    if (e.kind === "msg" && e.from === name) {
      box._answer = e.ts; box._said = e.text;  // _said: for the turn ticks
    }
  }
  paintCap();
}
// The log shows its last WINDOW lines; Show older loads the WINDOW before the oldest drawn one and puts them above it.
// shortcut: a tool group or an answer tag cut by the boundary stays as it was (two groups, one entry less tagged); a reload starts at the bottom again.
const WINDOW = 200;
let oldest = 0, loadingOlder = null;  // oldest: the log line the first drawn entry starts at, 0 = nothing older; loadingOlder: the request in flight (a second caller waits for it)
function older() {
  const k = chatKey(team, current, topic);
  if (loadingOlder?.k !== k) { const p = loadOlder().finally(() => { if (loadingOlder === p) loadingOlder = null; }); p.k = k; loadingOlder = p; }
  return loadingOlder;
}
async function loadOlder() {
  const name = current, t = team, log = $("log"), btn = log.querySelector(":scope > .older"), key = logKey;
  if (!btn) return;
  let d, was;
  do {
    was = movesSeen.get(key);
    d = await api(`/api/log/${name}?limit=${WINDOW}&before=${oldest}${topicQuery()}`);
    if (name !== current || t !== team || !btn.isConnected || view !== "team" || tab !== "chat") return;  // left meanwhile (a hidden log has no scroll position to keep)
  } while (movesSeen.get(key) !== was);  // a reread drew a move meanwhile: these lines are older than it, so ask again (from the same oldest)
  const top = btn.nextElementSibling, y = top?.getBoundingClientRect().top, w = h("div", { style: "display: contents" }), keep = lastIn;
  btn.after(w); lastIn = null;  // drawn in place (foldPeer measures there), in a wrapper that adds no box
  draw(d.entries, w, name, t, []);
  lastIn = keep;
  w.replaceWith(...w.childNodes);
  settleChoices(); drawSeps();
  oldest = d.start;
  if (!oldest) btn.remove();
  pin(false);  // reading history: new messages say so instead of pulling the log down
  if (top) { log.scrollTop += (top.getBoundingClientRect().top - y) / uiZoom(); lastTop = log.scrollTop; }  // the same message stays where it was
  drawPins(); showThumbs();
}

// A move changes lines already drawn, so the drawn log can be older than the server's moves (the number /api/members has): the open chat
// reads from its first drawn line again (reread) and draws only from where the lines differ. Not while a text is selected in the log or the
// Move menu is open: it would be lost; the next poll tries again (so it does for an answer that finds one begun, or Show older done, meanwhile).
const movesSeen = new Map();  // chatKey: the moves number the drawn log was read at
const movesNow = () => members.find(m => m.name === current)?.moves;
const selecting = () => { const x = getSelection(); return !!x && !x.isCollapsed && $("log").contains(x.anchorNode); };
const holding = () => selecting() || $("tp-menu").matches(":popover-open");
const behind = () => movesNow() !== undefined && movesSeen.has(logKey) && movesSeen.get(logKey) !== movesNow();  // the drawn log is older than the moves
const rereadable = () => !!next && behind() && !holding();
const coreOf = e => `${e.ts}|${e.from}|${e.kind}|${e.text}`;  // the same message, moved or not
const coreAt = n => (n.classList.contains("tools") ? n.children[1] : n)?._core;  // of a node in #log
const drawnBoxes = () => [...$("log").children].flatMap(n => n.classList.contains("tools") ? [...n.children].slice(1) : [n]).filter(b => b._sig);
// fresh: the log's entries from its first drawn line on. Removes what is drawn from the first difference on; returns {redo: what to
// draw in its place, tail: what is new since the last poll (trailing entries of no drawn message), restore: after drawing, puts the
// reader's place back}, or null when nothing differs.
// shortcut: from the first difference on is drawn again, so an open tool group or a loaded thumbnail below it starts over, and so does
// the New line there; a topic's lines moved in from before the first drawn one aren't shown (Show older brings them)
function cut(fresh) {
  const log = $("log"), have = drawnBoxes();
  let i = 0;
  while (i < fresh.length && i < have.length && have[i]._sig === sigOf(fresh[i])) i++;
  if (i === have.length && i === fresh.length) return null;
  const group = have[i]?.closest(".tools"), from = group || have[i];  // a tool group is redrawn whole
  if (group) i = have.indexOf(group.children[1]);
  const seen = new Set(have.map(b => b._core));
  let k = fresh.length;
  while (k > i && !seen.has(coreOf(fresh[k - 1]))) k--;
  const top = log.getBoundingClientRect().top, y = n => n.getBoundingClientRect().top - top;
  const anchor = pinned ? null : [...log.children].find(n => coreAt(n) && n.getBoundingClientRect().bottom > top), off = anchor && y(anchor), at = anchor && coreAt(anchor);
  draftBox?.remove();
  if (from) [...log.children].slice([...log.children].indexOf(group || from)).forEach(n => n.remove());
  const kids = [...log.children];
  lastIn = kids.reverse().find(n => n._in) || null;
  if (lastIn) lastIn._open = [...log.children].slice([...log.children].indexOf(lastIn) + 1).some(n => n._answer);
  const restore = () => {
    const same = anchor && !anchor.isConnected && [...log.children].find(n => coreAt(n) === at);
    if (same) { log.scrollTop += (y(same) - off) / uiZoom(); lastTop = log.scrollTop; }
  };
  return { redo: fresh.slice(i, k), tail: fresh.slice(k), restore };
}
async function loadLog() {
  if (view !== "team" || tab !== "chat" || !current || loadingLog) return;
  loadQueue();
  loadPins();
  showThumbs();  // still-pending replies: the list may have caught up
  loadingLog = true;
  const name = current, t = team, after = next, opened = openSeq, key = logKey, gen = movesNow(), re = rereadable(), from = oldest;
  const all = { id: "all", answers: members.find(x => x.name === current)?.answers };  // those with no topic, drawn only in All
  const known = (topic ? [topicOf(topic)] : [...topicsOf(current), all]).filter(Boolean).map(x => [x.id, x.answers || []]);  // before the request: its response holds these
  try {
    const d = await api(`/api/log/${name}?${re ? `after=${oldest}` : after ? `after=${after}` : `limit=${WINDOW}`}${topicQuery()}`);  // the first load: only the last WINDOW lines
    if (name !== current || t !== team || opened !== openSeq || after !== next) return;  // opened: left and came back meanwhile
    if (re && (oldest !== from || holding())) return;  // Show older, a selection or the menu came meanwhile: what was read starts from a line no longer the first
    const log = $("log"), was = pinned, first = next === 0, fresh = [], seenAt = since;
    if (first && d.start > 0) { oldest = d.start; log.prepend(h("button", { class: "small older", type: "button", onclick: guard(older) }, "Show older")); }
    if (first || re) movesSeen.set(key, gen);
    const had = log.querySelector(":scope > .unread-line");  // catchUp's, over what was drawn before
    // left above the view (New messages ↓, or a scroll to the bottom): this load doesn't go back to it
    const passed = had && had.getBoundingClientRect().top < log.getBoundingClientRect().top;
    let entries = d.entries, redo = [], restore;  // entries: the new ones; redo: what a move changed, drawn again first
    if (re) ({ redo, tail: entries, restore } = cut(d.entries) || { redo: [], tail: [] });
    if (entries.length) draftBox?.remove();  // new entries go after the older ones, then the same draft node is put back last
    draw(redo, log, name, t, []);
    draw(entries, log, name, t, fresh, had ? null : since);
    restore?.();
    if (entries.length || redo.length) { settleChoices(); drawSeps(); if (redo.length) { drawPins(); if (was) toBottom(); } }
    const line = since !== null && !passed && log.querySelector(":scope > .unread-line");
    since = null;  // answers arriving while the chat is shown get no divider
    // shortcut: when the whole window is unseen, the first unread answer may be older than it: the divider goes on top and stays there after Show older
    if (line && first && d.start > 0 && entries[0].ts > seenAt) log.querySelector(":scope > .older").after(line);
    next = d.next;
    if (entries.length && (was || (line && !had))) {  // a reader who scrolled up from an earlier placement stays put
      toBottom();
      // the divider (unless all below it is in view), or else a message taller than the log, stops with its top in view
      const stop = line || (!first && fresh.find(b => b.offsetHeight > log.clientHeight));
      if (line && !log.offsetParent) lineWait = line;  // another tab is shown: nothing to measure yet
      else if (stop) showFrom(stop);
    } else if (entries.length) { unseen = true; drawJump(); }  // not pinned: say so, leave the log alone
    drawDraft(d.draft);
    if (talk?.send) poll(voiceTick)();  // a conversation's mic waits for a feed read after its turn ended: no need to wait for the timer
    if (log.offsetParent) { if (!behind()) readTopics(known); readLog(); }  // topics: not while a move is undrawn (its answer would be marked read); a hidden log reads nothing, catchUp marks it once shown
    // For the assistant's hint (app.css): set only once loaded, while there is no message.
    log.toggleAttribute("data-nomsg", !topic && !log.querySelector(":scope > .msg") && !log.querySelector(":scope > .reply") && !log.querySelector(":scope > .older"));
    log.toggleAttribute("data-empty", !!topic && !log.firstElementChild);
    showThumbs();
  } finally {
    loadingLog = false;
    if (current !== name || team !== t || opened !== openSeq) poll(loadLog)();  // switched member mid-request: load the new one now, not on the next poll
  }
}

// ---------- voice answers ----------
// One switch for the whole page (Voice in the status bar, localStorage coteam.voiceon, off at first). Its state goes with every message
// (sendTo), so the server asks for a spoken summary of the answer, and every team's summaries come from one feed, GET /api/spoken,
// read here one after another wherever the human is: another chat, team or page changes nothing. What is read is the browser's voice
// (Settings, coteam.voice) or, for a `say:Silero <name>` voice, one the server renders (/api/speak) and one Audio element plays.
// The feed is followed from the moment the switch is on (spokenAt: its cursor, null until that first read), nothing older.
// shortcut: an answer that came before the very first read of the cursor (a turn ending within that one request) isn't heard.
// shortcut: two windows with the switch on read one at a time (a Web Lock: the other waits and takes over from "now" when it ends;
// a conversation started in the waiting one steals it, so that one reads); the app and a browser have storage of their own, so each reads what it is asked for.
// A window that loses the lock stops at once (what it was reading and what waited in it is dropped, a read in flight is ignored): no
// message between windows, so the new one's mic may overlap the last few ms of the old one's voice, and what waited is lost.
const synth = window.speechSynthesis, VOICE_ON = "coteam.voiceon";
let reading = null, voiceQ = [], spokenAt = null, voiceGen = 0, feeding = null, discard = false;  // reading: the utterance being read, held until it ends (a cancelled one may never say so)
synth?.getVoices();  // WebKit has no list until it was first asked: ask now, so the first summary gets the chosen voice
const player = new Audio();  // one for all
const SPEAK_WAIT = 80000, FEED_WAIT = 12000;
let sayBlocked = false, voiceHeld = false, voiceAsked = null, voiceFree = null;  // voiceHeld: this window reads the feed
const voiceOn = () => { try { return !!synth && localStorage.getItem(VOICE_ON) === "1"; } catch (e) { return false; } };
const voiceBusy = () => !!reading || voiceQ.length > 0;  // something is read or waits: Stop voice shows
// Stops what is being read; the next waits for the mic or its turn. Also where the browser may go on talking (a reload).
function hush() { if (reading) { reading = null; synth.cancel(); player.pause(); } drawLimits(); }
// `leave` tells the plugins the composer is no longer the human's for what they were doing: once each time an open composer changes or closes.
// plugLeave is the one place that emits it (composerWas: the composer was open and nobody has said so yet), so the several calls of one
// switch (a topic and a reply, a team and its draft, a Settings tab with no chat open) make one event or none; composerCheck, at each draw, sets it open again.
let composerWas = false;
function plugLeave() { if (composerWas) plugEmit("leave"); composerWas = false; }
function composerCheck() {
  const m = members.find(x => x.name === current), open = view === "team" && tab === "chat" && !!m && !readOnly(m, teamOf(team)) && !topicOf(topic || replyTo?.topic)?.closed;
  if (open) composerWas = true; else plugLeave();
}
function leaveChat() { unmic(); plugLeave(); }  // the mic is the chat's; what is read goes on
// Stop voice: this one and everything that waits, and what a read in flight brings. That is `discard`: kept until a read succeeds and moves
// the cursor, so a read that times out and is asked again from the old cursor doesn't bring it back (a summary that came between the click and that read is dropped too).
function stopVoice() { if (feeding) discard = true; voiceQ = []; hush(); }
function setVoice(on) { try { localStorage.setItem(VOICE_ON, on ? "1" : "0"); } catch (e) {} voiceSync(); }
function voiceSync() {  // the switch changed, here or in another window; also the page's start
  voiceGen++; spokenAt = null; discard = false;
  if (voiceOn()) { voiceLock(); poll(voiceTick)(); }  // read the feed's end now: a send soon after must find it read
  else { voiceAsked?.abort(); voiceAsked = null; voiceFree?.(); voiceFree = null; voiceHeld = false; stopVoice(); unmic(); }  // off: as Stop voice, a conversation too
  drawLimits();
}
// steal: a conversation starts here, so this window reads, and the one that did goes back to waiting (it takes over again from "now")
function voiceLock(steal) {
  if (voiceHeld || voiceAsked && !steal) return;
  if (!navigator.locks) { voiceHeld = true; return; }
  voiceAsked?.abort();
  const ctl = voiceAsked = new AbortController();
  navigator.locks.request("coteam-voice", steal ? { steal: true } : { signal: ctl.signal }, () => new Promise(free => {
    voiceAsked = null;
    if (!voiceOn()) return free();  // turned off while it waited
    voiceHeld = true; spokenAt = null; discard = false; voiceFree = free;
    poll(voiceTick)();
  })).catch(() => {
    if (ctl.signal.aborted) return;  // a newer request took its place
    voiceHeld = false; voiceFree = null; voiceAsked = null;  // another window stole it: this one stops at once
    voiceGen++; stopVoice(); unmic();  // a conversation here can no longer hear its answers
    if (voiceOn()) voiceLock();
  });
}
addEventListener("storage", e => { if (e.key === VOICE_ON) voiceSync(); });
addEventListener("pagehide", hush);  // some browsers go on talking through a reload

// New summaries into the queue, then read. A failed read keeps the cursor: the next one asks again. A conversation's mic waits for a
// read that started after its turn ended (`sent.read`), which has that turn's summary in it.
async function voiceTick() {
  if (!voiceOn() || !voiceHeld || feeding) return;
  const me = feeding = {}, gen = voiceGen, sent = spokenAt !== null && turnOver();
  let timer;
  try {
    // a read that never answers is given up (the race has settled: its late answer is nobody's), and the next tick asks again from the same cursor
    const d = await Promise.race([api(spokenAt === null ? "/api/spoken" : `/api/spoken?after=${spokenAt}`, null, null),
      new Promise((_, no) => { timer = setTimeout(() => no(new Error("The spoken answers didn't come.")), FEED_WAIT); })]);
    if (gen !== voiceGen) return;  // switched off, or on again, meanwhile
    spokenAt = d.next;
    if (discard) discard = false; else voiceQ.push(...d.items || []);  // Stop voice since the last good read: the cursor moves on, what it brought isn't read
    if (sent && sent === talk?.send) sent.read = true;
    pump(); listenAgain();
  } finally { clearTimeout(timer); if (feeding === me) feeding = null; }
}
// The one being read ends (or fails), the mic stops, a summary comes: read the next, unless the mic is recording (it would be heard).
function pump() {
  if (reading || mic?.capturing || !voiceOn() || !voiceHeld || !voiceQ.length) return;
  const it = voiceQ.shift();
  // who speaks comes first, unless that member's chat is the one open and in view
  const here = !document.hidden && view === "team" && tab === "chat" && team === it.team && current === it.member;
  const u = new SpeechSynthesisUtterance(`${here ? "" : `${it.team_name || it.team}, ${it.display || it.member}. `}${it.text}`);
  let want = ""; try { want = localStorage.getItem("coteam.voice"); } catch (x) {}
  const over = () => { if (reading !== u) return; reading = null; drawLimits(); pump(); listenAgain(); };
  u.onend = u.onerror = over;
  const silero = want?.startsWith("say:") && want.slice(4);
  const speak = () => {
    if (reading !== u) return;  // hushed while waiting for the list
    const v = synth.getVoices().find(v => v.voiceURI === want);  // none, or one that is gone: the system's
    if (v) u.voice = v;
    synth.speak(u);
    // a browser that never says end or error: not speaking and nothing pending a few seconds on means it is over
    const t0 = Date.now(), iv = setInterval(() => {
      if (reading !== u) clearInterval(iv);
      else if (Date.now() - t0 > 5000 && !synth.speaking && !synth.pending) { clearInterval(iv); over(); }
    }, 1000);
  };
  reading = u; drawLimits();
  if (silero) playSilero(u, silero, speak, over);
  else if (!want || synth.getVoices().length) speak();
  else new Promise(ok => { synth.addEventListener("voiceschanged", ok, { once: true }); setTimeout(ok, 1000); }).then(speak);  // the list isn't in yet
}
// Silero's voice: fetched, then played; fallback (the browser's own voice) when it can't render, over when it has played.
async function playSilero(u, voice, fallback, over) {
  let url;
  const ctl = new AbortController(), cut = setTimeout(() => ctl.abort(), SPEAK_WAIT);  // the server gives up after 70 s at most; then the browser's voice
  try {
    const r = await fetch("/api/speak", { method: "POST", signal: ctl.signal, headers: { "Content-Type": "application/json" }, body: JSON.stringify({ voice, text: u.text }) });
    if (r.ok) url = URL.createObjectURL(await r.blob());
  } catch (e) {}
  clearTimeout(cut);
  if (reading === u) {
    if (!url) fallback();  // the server can't: the browser's own voice, whose end is over
    else {
      await new Promise(done => {
        // one element for all: a pause of an earlier, stopped sound may arrive late, so only its own end, really paused or ended, counts
        player.onended = player.onpause = () => { if (player.src === url && (player.paused || player.ended)) done(); };
        player.onerror = () => { if (player.src === url && player.error) done(); };  // a decode error leaves it neither paused nor ended
        player.src = url;
        player.play().catch(e => {
          // no click on the page yet, most likely: say so once
          if (reading === u && !sayBlocked) { sayBlocked = true; $("err").textContent = `Can't play the spoken answer: ${e.message}`; }
          done();
        });
      });
      over();
    }
  }
  if (url) URL.revokeObjectURL(url);
}
function drawVoice(m, off) {
  if (off) unmic();  // a read-only chat has no composer
  const hears = Recognition || whisperOn();
  $("micbtn").hidden = !m || !hears || off;
  $("talkbtn").hidden = !m || !hears || !synth || off;
}

// ---------- mic ----------
// Speak instead of typing: what is heard goes into the box, after what was typed, and is sent once it stops listening. The browser
// does the hearing, unless Whisper is set up in Settings: then the page records and this Mac's whisper.cpp writes the text.
const Recognition = window.SpeechRecognition || window.webkitSpeechRecognition;
const MIC_ERRORS = {
  "not-allowed": "The microphone isn't allowed: allow it for this page, or in System Settings > Privacy & Security.",
  "service-not-allowed": "Speech recognition isn't available: on a Mac, turn on Dictation or Siri and allow Speech Recognition in System Settings > Privacy & Security.",
  "no-speech": "Didn't hear anything.",
  network: "Speech recognition needs the network and couldn't reach it.",
};
let mic = null;  // {r, before, capturing}: the recognition or recording going on (r.abort() drops it), the box as it was, and whether it still hears
// Recognise on this machine where the browser can say so, and the audio stays here; a missing language is fetched for next time.
// Elsewhere it is the browser's way: WebKit stays on the machine by itself where macOS can.
async function preferLocal(r) {
  const options = { langs: [r.lang], processLocally: true };
  try {
    const state = await Recognition.available(options);
    if (state === "available") r.processLocally = true;
    else if (state === "downloadable" && mic?.r === r) Recognition.install(options).catch(() => {});
  } catch (e) {}  // it can't say: the browser's service
}
// The language to listen for: the one picked in Settings, else the chosen voice's, else the browser's (in the Mac app, macOS's own).
// Read from storage only: a wait at click time could lose the click, and the browser may not have its voices yet.
// shortcut: a voice chosen before its language was saved with it counts as none, until picked again in Settings
function micLang() {
  const saved = k => { try { return localStorage.getItem(k); } catch (e) { return null; } };
  return saved("coteam.miclang") || saved("coteam.voicelang") || navigator.language;
}
// The chosen voice's language, which the spoken summary is written in ("" with the browser's default voice: no request).
// A Silero voice saved before its language was kept with it is Russian all the same.
function voiceLang() {
  const saved = k => { try { return localStorage.getItem(k) || ""; } catch (e) { return ""; } };
  return saved("coteam.voicelang") || (saved("coteam.voice").startsWith("say:Silero ") ? "ru-RU" : "");
}
// The chosen voice's gender, "f" or "m" ("" for none), which the summary's first person follows. Only Silero's names tell it.
// shortcut: browser voices don't give their gender, so they send none; a list of names if that is felt
function voiceGender() {
  let v = ""; try { v = localStorage.getItem("coteam.voice") || ""; } catch (e) {}
  return { "say:Silero xenia": "f", "say:Silero baya": "f", "say:Silero kseniya": "f", "say:Silero aidar": "m" }[v] || "";
}
// note: what a Whisper recording is doing
function drawMic(note = "") { $("micbtn").setAttribute("aria-pressed", String(!!mic)); $("micnote").textContent = note; }
// What is heard, into the box after what was typed.
function showHeard(me, s) { $("msg").value = [me.before, s].filter(Boolean).join(/\s$/.test(me.before) ? "" : " "); fit(); }
// Nothing is sent. keep: leave the box as it is now (typed in), or "sent": it is being sent, so a conversation goes on.
// Every other way of cancelling the mic ends a conversation too, the mic on or not.
function unmic(keep) {
  if (talk && keep !== "sent") { talk = null; drawTalk(); }  // what is read goes on: only Stop voice, Escape and the talk button cut it
  if (!mic) return;
  const { r, before } = mic;
  mic = null; r.abort(); drawMic(); pump();
  if (!keep) { $("msg").value = before; fit(); }
}
// The mic is done, with these words: they are sent as the Send button does it, so topic, files and reply go along.
function heard(me, text) {
  mic = null; drawMic(); pump();
  if (!text) return unmic();  // nothing said ends a conversation; what was heard stays in the box, unsent
  showHeard(me, text);
  $("say").requestSubmit();
}
function micFail(message, keep) { unmic(keep); $("err").textContent = message; $("err").scrollIntoView({ block: "nearest" }); }

// ---------- mic with Whisper ----------
const whisperOn = () => !!cfg.whisper?.ok && !!navigator.mediaDevices?.getUserMedia && !!window.MediaRecorder;
// RMS above which it is speech; a pause that ends it; how long to wait for any; the longest recording; how often the words so far are asked for.
// shortcut: a fixed level and pauses; measure the room's noise, or make them settings, if speech is missed or a noisy room never goes quiet
const LOUD = 0.01, PAUSE = 1700, NOBODY = 8000, LONGEST = 60000, EVERY = 1800;  // a chunk comes each second: every second one
// Whisper may be set up or turned off in another window: the config is read again on coming back, not at click time (a wait there could lose the click).
// shortcut: a change made while this page stays focused is seen only on the next return to it; poll the config if that matters
const reloadCfg = async () => { if (!document.hidden) { await loadCfg(); delete lastDraw.members; } };  // the next members poll redraws the mic buttons
addEventListener("focus", reloadCfg); addEventListener("visibilitychange", reloadCfg);
// One AudioContext for the page, made in a click: WebKit keeps one made elsewhere silent, and a conversation reopens the mic with no click.
let ears;
// Settles once the transcription under way is done, this recording's or an earlier one's: the server takes one at a time.
// One that never answers is given up after ASK_WAIT (over the server's 60 s for whisper), or no later recording gets its turn.
const ASK_WAIT = 70000;
let asking = null;
function oneAsk(job) {
  let timer;
  const late = new Promise((_, no) => { timer = setTimeout(() => no(new Error("The transcription timed out.")), ASK_WAIT); });
  const done = Promise.race([job, late]).finally(() => clearTimeout(timer));
  asking = done.catch(() => {}).then(() => { asking = null; });
  return done;
}
// Listen until a pause, then ask the server for the words, and meanwhile for those so far. Every cancel is unmic: it lets the mic go, and what comes later is dropped.
async function record() {
  ears ||= new AudioContext(); ears.resume();
  let stream, source, timer;
  const release = () => { clearInterval(timer); source?.disconnect(); stream?.getTracks().forEach(t => t.stop()); };
  const me = { r: { abort: release }, before: $("msg").value, capturing: true };
  const lost = () => { if (mic === me) micFail("The recording broke off: nothing was sent."); };
  mic = me; drawMic("Listening…");
  try {
    stream = await navigator.mediaDevices.getUserMedia({ audio: true });
    if (mic !== me) return release();  // cancelled while asked
    const meter = ears.createAnalyser(), samples = new Float32Array(meter.fftSize);
    const rec = new MediaRecorder(stream), chunks = [], began = Date.now();
    // loud: when it was last; asked: when words were last asked for (before the first time: when speech began);
    // wanted: whether the meter stopped the recording, as any other end would send half a dictation
    let loud = 0, asked = 0, wanted = false;
    const words = async () => {  // of all that is recorded so far
      const audio = await wav16k(new Blob(chunks, { type: rec.mimeType }));
      if (mic !== me) return "";  // cancelled: not sent
      const prompt = members.filter(listed).map(m => m.display).join(", ").slice(0, 500);  // so it spells their names
      return (await api("/api/transcribe", { audio, lang: micLang(), prompt }, null)).text.trim();
    };
    rec.onerror = lost;
    stream.getTracks().forEach(t => { t.onended = lost; });  // unplugged, or taken away
    source = ears.createMediaStreamSource(stream); source.connect(meter);
    // shortcut: every pass is the whole recording, so a long one shows its words later; a browser that can't decode an
    // unfinished recording shows none until the end
    rec.ondataavailable = e => {
      chunks.push(e.data);
      const now = Date.now();
      if (rec.state === "inactive" || asking || loud <= asked || now - asked < EVERY) return;
      asked = now;
      oneAsk(words()).then(text => { if (mic === me && text) showHeard(me, text); }, () => {});  // "busy:" and the like: the next pass will do
    };
    rec.onstop = async () => {
      release();  // the mic is let go once it has heard
      if (mic !== me) return;
      if (!wanted) return lost();
      me.capturing = false;  // a summary may be read while the words are written
      pump();
      if (!loud) return heard(me, "");  // silence isn't sent: whisper makes words up
      drawMic("Transcribing…");
      try {
        // "busy:" here is another window's recording: ask again, for as long as one may take
        let text;
        for (const until = Date.now() + ASK_WAIT; text === undefined;) {
          while (asking) await asking;  // a second request meanwhile would be refused as busy
          if (mic !== me) return;
          try { text = await oneAsk(words()); } catch (e) {
            if (!e.message.startsWith("busy:") || Date.now() > until) throw e;
            await new Promise(r => setTimeout(r, 1000));
          }
        }
        if (mic === me) heard(me, text);
      } catch (e) { if (mic === me) micFail(e.message, true); }  // the box keeps the words shown so far
    };
    rec.start(1000);
    timer = setInterval(() => {
      meter.getFloatTimeDomainData(samples);
      const now = Date.now();
      if (Math.hypot(...samples) / Math.sqrt(samples.length) > LOUD) { asked ||= now; loud = now; }
      if (loud ? now - loud > PAUSE || now - began > LONGEST : now - began > NOBODY) { clearInterval(timer); wanted = true; rec.stop(); }
    }, 100);
  } catch (e) {
    if (mic === me) micFail(e.name === "NotAllowedError" ? MIC_ERRORS["not-allowed"] : `The microphone failed: ${e.message}`);
  }
}
// A recording as whisper wants it, in base64: a 16 kHz mono 16-bit WAV. The offline context resamples and mixes down.
async function wav16k(blob) {
  const audio = await ears.decodeAudioData(await blob.arrayBuffer());
  const off = new OfflineAudioContext(1, Math.ceil(audio.duration * 16000), 16000), src = off.createBufferSource();
  src.buffer = audio; src.connect(off.destination); src.start();
  const pcm = (await off.startRendering()).getChannelData(0), wav = new DataView(new ArrayBuffer(44 + pcm.length * 2));
  const tag = (at, s) => [...s].forEach((c, i) => wav.setUint8(at + i, c.charCodeAt(0)));
  tag(0, "RIFF"); wav.setUint32(4, 36 + pcm.length * 2, true); tag(8, "WAVEfmt ");
  wav.setUint32(16, 16, true); wav.setUint16(20, 1, true); wav.setUint16(22, 1, true);  // PCM, one channel
  wav.setUint32(24, 16000, true); wav.setUint32(28, 32000, true); wav.setUint16(32, 2, true); wav.setUint16(34, 16, true);
  tag(36, "data"); wav.setUint32(40, pcm.length * 2, true);
  pcm.forEach((v, i) => wav.setInt16(44 + i * 2, Math.max(-1, Math.min(1, v)) * 32767, true));
  return b64(new Blob([wav]));
}

async function listen() {
  if (sending) return;  // the box still holds what is on its way: it would go twice
  hush();  // so it doesn't hear itself
  if (whisperOn()) return record();
  const r = new Recognition(), me = { r, before: $("msg").value, capturing: true };
  let final = "", quiet;
  // WebKit need not stop by itself: stop after a pause, so it is sent
  // shortcut: fixed pauses; make them a setting if they cut people off
  const wait = ms => { clearTimeout(quiet); quiet = setTimeout(() => { if (mic === me) r.stop(); }, ms); };
  r.interimResults = true; r.continuous = false;
  r.onresult = e => {
    if (mic !== me) return;
    const parts = [...e.results], text = list => list.map(x => x[0].transcript).join("").trim();
    final = text(parts.filter(x => x.isFinal));
    showHeard(me, text(parts));
    wait(2000);
  };
  r.onerror = e => {
    if (mic !== me || e.error === "aborted") return;  // what WebKit says when stopped with nothing heard
    micFail(MIC_ERRORS[e.error] || `Speech recognition failed: ${e.error}`);
  };
  r.onend = () => {
    clearTimeout(quiet);
    if (mic === me) heard(me, final);
  };
  mic = me; drawMic();
  r.lang = micLang();
  if (Recognition.available) await preferLocal(r);
  if (mic !== me) return;  // cancelled meanwhile
  try { r.start(); } catch (e) { unmic(); throw e; }
  wait(8000);  // nothing said at all
}
$("micbtn").onclick = guard(() => mic ? unmic() : listen());
addEventListener("keydown", e => {  // on window, so it comes last: whatever is open takes its Escape first
  if (e.key !== "Escape" || !mic && !talk || e.defaultPrevented || e.isComposing || document.querySelector("dialog[open], [popover]:popover-open")) return;
  e.preventDefault(); hush(); unmic(); pump();  // the one being read first, then the mic: what waits goes on
});

// ---------- conversation ----------
// Hands-free: the mic, what is heard is sent, the answer's summary is spoken, the mic again. unmic ends it.
// shortcut: turning it off leaves voice answers on
let talk = null;  // while on: {send: the last one, until the mic is back: {at: memSeq once posted, read}}
function drawTalk() { $("talkbtn").setAttribute("aria-pressed", String(!!talk)); }
// The last send, if its turn has ended: by a members list asked for after it (an older one may not know of it yet).
// shortcut: busy stays true while background tasks run, so the mic waits for them too
function turnOver() {
  const send = talk?.send, m = memAt > send?.at && members.find(m => m.name === current);
  return m && !m.busy && !m.queued ? send : null;
}
// Listen again once the turn has ended, its summary (voiceTick: `read`) is queued and nothing is read or waits.
function listenAgain() {
  if (!talk?.send?.read || turnOver() !== talk.send || mic || voiceBusy() || sending) return;
  delete talk.send;
  poll(listen)();
}
$("talkbtn").onclick = guard(async () => {
  if (talk) { hush(); unmic(); return pump(); }
  if (sending) return;
  const mine = talk = {}; drawTalk();
  try {
    const started = mic || listen();  // at once, from the click
    if (!voiceOn()) setVoice(true);  // a conversation is spoken answers: the switch comes on
    voiceLock(true);  // and this window reads, whichever did before: its mic waits for the feed
    await started;
  } catch (e) { if (talk === mine) unmic(); throw e; }  // a late failure leaves a newer conversation alone
});

// Unsent text and files stay with the member they were written for. draftKey: whose are in the composer now.
// shortcut: memory only, a reload drops drafts; the reply-to quote is not kept (select clears it).
const drafts = new Map();
let draftKey = null;
function swapDraft(key) {
  if (key === draftKey) return;
  unmic();  // what is heard belongs to the chat it was started in
  plugLeave();
  if (draftKey) drafts.set(draftKey, { text: $("msg").value, files: pending });
  const d = drafts.get(key);
  draftKey = key; $("msg").value = d?.text || ""; pending = d?.files || []; showChips(); $("cmds").hidden = true;
}

// Forget a draft, in the composer too: its member was fired, or its team archived (a restored team's lead is a new one).
function dropDraft(key) {
  drafts.delete(key);
  if (key === draftKey) { $("msg").value = ""; pending = []; showChips(); }
}
const dropTeamDrafts = t => [draftKey, ...drafts.keys()].forEach(k => k?.startsWith(`${t}/`) && dropDraft(k));

// Every /api/say from the page: the plugins' `send` handlers add their fields (`plugins: {id: {...}}`, nothing when none gave any) and `sent` says how it ended.
// by: where it came from (form, choice, palette, compact).
async function postSay(by, body, t) {
  const info = { by, team: t, member: body.name, topic: body.topic || "", fixed: !!body.fixed, text: body.text };
  const extra = plugFields(info);
  try { await inRunQ(() => api("/api/say", { ...body, ...extra }, t)); }
  catch (e) { plugEmit("sent", { ...info, ok: false, error: e.message, at: memSeq }); throw e; }
  plugEmit("sent", { ...info, ok: true, at: memSeq });  // at: only a members list asked for after this counts (chat().at is greater)
}
// The one way a message is sent (the composer and the Cmd+K palette).
// fixed: a Reply or a choice's answer, which stays in its topic; the others are filed by the member into the right one.
async function sendTo(t, name, text, files = [], topic, fixed, by = "palette") {
  const lang = voiceLang(), gender = voiceGender();
  const mine = t === team && name === current && talk, send = {};
  if (mine) mine.send = send;  // from now on the send before this one can't restart the mic
  try { await postSay(by, { name, text, files, ...topic && { topic }, ...fixed && { fixed: true }, ...lang && { lang }, ...gender && { gender }, voice: voiceOn() }, t); }
  catch (e) { if (mine && talk === mine) unmic(); throw e; }  // no answer will come: the conversation ends
  send.at = memSeq;  // only a members list asked for from now on counts
}

let sending = false;  // the text clears only once the server answers: a second Enter meanwhile must not send it again
$("say").onsubmit = guard(async ev => {
  ev.preventDefault();
  if (!$("msg").value.trim() && !pending.length) return;  // nothing to send: a mic or a conversation stays as it is
  unmic("sent");  // sent by hand while listening: once
  if (sending) return;
  sending = true;
  try { await sendMessage(); } catch (e) { unmic(); throw e; } finally { sending = false; }
});
async function sendMessage() {
  const name = current, t = team, key = draftKey, typed = $("msg").value, sent = [...pending], reply = replyTo;  // the page may switch, and the draft change, meanwhile
  let text = $("msg").value.trim();
  if ((!text && !sent.length) || !name) return;
  // the draft's key names its topic; from All a reply goes into its entry's (a command quotes nothing, so isn't one)
  const into = key?.split("/")[2] || !text.startsWith("/") && topicOf(reply?.topic)?.id;
  const fixed = !!replyTo && !text.startsWith("/");  // any Reply, a file alone too
  if (fixed && text) text = quoted(replyTo, text);
  if (sent.reduce((n, f) => n + f.size, 0) > 25 * 2 ** 20) throw new Error("files are over 25 MB");
  const files = await Promise.all(sent.map(async f => ({ name: f.name, data: await b64(f) })));
  await sendTo(t, name, text, files, into, fixed, "form");
  // take out only what was sent: text or files added since stay
  const here = draftKey === key, d = here ? { text: $("msg").value, files: pending } : drafts.get(key);
  const left = d && { text: d.text === typed ? "" : d.text, files: d.files.filter(f => !sent.includes(f)) };
  if (here) {
    $("msg").value = left.text; pending = left.files; fit(); $("cmds").hidden = true; showChips();
    if (replyTo === reply) { replyTo = null; setReply(); }  // sent, not cancelled: a conversation goes on
    toBottom();
  } else if (left) drafts.set(key, left);
  loadLog(); loadMembers();
}

// Pins: kept on the server per member (so the phone and the Mac agree). A message has no id; its key is ts|from|text hash,
// which only collides for the same sender repeating the same text within one second (both get pinned together).
// A pin older than the drawn window is loaded back to (jumpPin), so every message that still exists can be jumped to.
let pins = [], pinsOpen = false, pinGone = "";
const pinWhen = ts => {
  const d = new Date(ts), now = new Date(), year = d.getFullYear() === now.getFullYear() ? {} : { year: "numeric" };
  return d.toDateString() === now.toDateString() ? time(ts) : d.toLocaleDateString([], { month: "short", day: "numeric", ...year });
};
const pinKey = e => { let x = 0; for (const c of e.text) x = (x * 31 + c.codePointAt(0)) | 0; return `${e.ts}|${e.from}|${x}`; };
function drawPins() {
  for (const b of $("log").querySelectorAll(".pin-btn")) {
    const on = pins.some(p => p.key === b.parentNode.parentNode._key);
    b.textContent = on ? "Unpin" : "Pin";
  }
  if (!pins.length) pinsOpen = false;  // the next first pin must not pop the panel open
  const box = $("pins"), btn = $("pinbtn"), k = JSON.stringify([pins, pinGone]), dock = docked();  // in the inspector: always listed, no button
  const at = document.activeElement, had = $("pins").contains(at) || (at === btn && !pins.length);  // focus this redraw would lose
  btn.hidden = dock || !pins.length;
  btn.textContent = `📌 ${pins.length}`;
  btn.setAttribute("aria-label", `Pinned messages (${pins.length})`); btn.title = "Pinned messages";
  btn.setAttribute("aria-expanded", String(pinsOpen));
  box.hidden = dock ? !pins.length : !pinsOpen;
  if (box.dataset.k === k) return;
  box.dataset.k = k; box.dataset.n = pins.length;
  const i = had ? [...box.querySelectorAll("li")].findIndex(li => li.contains(at)) : -1;
  box.replaceChildren(h("ul", null, ...pins.map(p => h("li", null,
    h("button", { class: "jump", type: "button", onclick: guard(() => jumpPin(p)) },
      h("div", { class: "meta", title: stamp(p.ts) }, el("b", "", p.who), ` ${pinWhen(p.ts)}${pinGone === p.key ? " · no longer in the chat" : ""}`), h("span", null, inline(p.text, true))),
    h("button", { class: "small", type: "button", "aria-label": `Unpin: ${p.text.slice(0, 40)}`, onclick: guard(() => setPin(p, false)) }, "Unpin")))));
  if (had) {  // the focused button was redrawn away; in the inspector, go on to the same button of the pin now in its place, or the last
    const li = dock && i >= 0 && box.querySelectorAll("li")[Math.min(i, pins.length - 1)];
    (li ? li.querySelector(at.classList.contains("small") ? ".small" : ".jump") : pins.length && !dock ? btn : $("msg")).focus({ preventScroll: true });
  }
}
function closePins() {
  const at = document.activeElement, back = !at || at === document.body || $("pins").contains(at);  // never out of another field
  pinsOpen = false; drawPins();
  if (back && pins.length) $("pinbtn").focus({ preventScroll: true });
}
$("pinbtn").onclick = () => { pinsOpen = !pinsOpen; if (pinsOpen) hideSearch(); drawPins(); };
// A dialog, or a field that took the key (the composer's command list), keeps its Escape.
document.addEventListener("keydown", e => {
  if (e.key !== "Escape" || !pinsOpen || !$("pins").offsetParent || e.defaultPrevented || e.isComposing || document.querySelector("dialog[open]")) return;
  e.preventDefault(); closePins();
});
async function loadPins() {
  const name = current, t = team, d = await api(`/api/pins/${name}`);
  if (name === current && t === team) { pins = d; drawPins(); }
}
async function setPin(p, on) {
  const name = current, t = team, r = await api("/api/pin", { name, ...p, on });
  if (name === current && t === team) { pins = r.note; drawPins(); }
}
const togglePin = guard((btn, e) => setPin({ key: pinKey(e), who: nameOf(e.from), ts: e.ts, text: brief(e.text) }, btn.textContent === "Pin"));
// The log's entry that `match` picks, loading older pages back to it. null: not in the chat; undefined: the chat was left,
// or cancelled, meanwhile. watch() starts a check that turns false once the jump isn't wanted any more.
async function entryOf(match, watch = () => () => true) {
  const l = $("log"), name = current, t = team, find = () => [...l.children].find(match), live = watch();
  while (!find() && oldest > 0 && l.querySelector(":scope > .older")) {  // older than the window: load back to it
    const was = oldest;
    await older();
    if (name !== current || t !== team || view !== "team" || tab !== "chat" || !live()) return;
    if (oldest === was) break;
  }
  if (!find() && topic) {  // it may be another topic's: All has everything
    openTopic("");  // closes the search, which is no cancel: watched again from here
    const still = watch();
    for (let i = 0; i < 100 && (loadingLog || !next); i++) await new Promise(ok => setTimeout(ok, 50));
    if (name !== current || t !== team || view !== "team" || tab !== "chat" || !still()) return;
    return entryOf(match, watch);
  }
  return find() || null;
}
function showEntry(b) {  // scrolls the log to it and flashes it
  const l = $("log");
  l.scrollTop = b.offsetTop - l.offsetTop - 6;
  lastTop = l.scrollTop; pin(l.scrollHeight - l.scrollTop - l.clientHeight < 1);  // a log that fits is still at its bottom: no ↓
  b.classList.add("hl"); setTimeout(() => b.classList.remove("hl"), 1500);
}
async function jumpPin(p) {
  const b = await entryOf(x => x._key === p.key);
  if (b === undefined) return;  // this chat's jump is over
  pinGone = b ? "" : p.key; drawPins();
  if (!b) return;  // the panel stays open to say so
  closePins(); showEntry(b);
}

// Search in this chat: /api/search reads the member's whole log, and picking a hit jumps to it as a pin does.
let hits = [], hitAt = 0, searchSeq = 0, searchTimer = 0;
function snippet(text, q) {  // [before, match, after] on one line, around the first match
  const line = text.replace(/\s+/g, " ").trim(), m = new RegExp(q.replace(/\s+/g, " ").replace(/[.*+?^${}()|[\]\\]/g, "\\$&"), "iu").exec(line);
  if (!m) return [line.slice(0, 160), "", ""];  // the server folds case further than a RegExp does (ß, SS)
  const from = Math.max(0, m.index - 30), end = m.index + m[0].length;
  return [(from ? "…" : "") + line.slice(from, m.index), m[0], line.slice(end, end + 160)];
}
function selectHit(i) {
  const box = $("searchq"), items = [...$("searchhits").children];
  hitAt = i;
  items.forEach((li, n) => li.setAttribute("aria-selected", String(n === i)));
  if (!items[i]) return box.removeAttribute("aria-activedescendant");
  box.setAttribute("aria-activedescendant", `hit-${i}`);
  items[i].scrollIntoView({ block: "nearest" });
}
function drawHits(found = [], more = false, q = "") {
  hits = found;
  $("searchhits").replaceChildren(...hits.map((p, i) => {
    const [before, match, after] = snippet(p.text, q);
    return h("li", { id: `hit-${i}`, role: "option", onclick: () => pickHit(p), onmousedown: e => e.preventDefault() },  // focus stays in the field
      h("div", { class: "meta", title: stamp(p.ts) }, el("b", "", nameOf(p.from)), ` ${pinWhen(p.ts)}`),
      h("div", { class: "snip" }, before, match && el("mark", "", match), after));
  }));
  $("searchnote").textContent = more ? `The ${hits.length} newest matches; there are more.` : q && !hits.length ? "No matches." : "";
  selectHit(0);
}
async function runSearch(q) {
  const seq = searchSeq, name = current, t = team;
  const r = await api(`/api/search/${name}?q=${encodeURIComponent(q)}`);
  if (seq === searchSeq && name === current && t === team) drawHits(r.hits, r.more, q);  // not one for older words or a chat we left
}
const pickHit = guard(async p => {
  const b = await entryOf(x => x._e?.ts === p.ts && x._e.from === p.from && x._e.text === p.text, () => { const seq = searchSeq; return () => seq === searchSeq; });
  if (b === undefined) return;  // left, closed or typed on while older pages loaded
  if (!b) { $("searchnote").textContent = "That message is no longer in the chat."; return; }
  hideSearch(); $("searchbtn").focus({ preventScroll: true }); showEntry(b);
});
function hideSearch() {  // the words stay for the next ⌘F in this chat
  clearTimeout(searchTimer); searchSeq++;
  $("search").hidden = true; $("searchbtn").setAttribute("aria-expanded", "false");
}
function closeSearch() { hideSearch(); $("searchq").value = ""; drawHits(); }  // another chat
function openSearch() {
  pinsOpen = false; drawPins();  // they share the top of the log
  $("search").hidden = false; $("searchbtn").setAttribute("aria-expanded", "true");
  $("searchq").focus(); $("searchq").select();
  $("searchq").oninput();  // again: there may be new messages
}
$("searchbtn").onclick = () => $("search").hidden ? openSearch() : hideSearch();
$("searchq").oninput = () => {
  clearTimeout(searchTimer); searchSeq++;
  drawHits();  // the old words' hits must not be picked while the new ones are on their way
  const q = $("searchq").value.trim();
  if ([...q].length >= 2) searchTimer = setTimeout(guard(() => runSearch(q)), 250);
};
$("searchq").onkeydown = e => {
  if (e.isComposing || e.keyCode === 229) return;  // 229: WebKit's Enter that ends an IME composition
  const step = e.key === "ArrowDown" ? 1 : e.key === "ArrowUp" ? -1 : 0;
  if (!step && e.key !== "Enter") return;
  e.preventDefault();
  if (!hits.length) return;
  if (step) selectHit((hitAt + step + hits.length) % hits.length);
  else pickHit(hits[hitAt]);
};
$("searchbtn").title = `Search this chat (${MAC ? "⌘F" : "Ctrl F"})`;
// ⌘F searches the chat while one is shown; elsewhere it stays the browser's find. The Mac app's Find menu asks here too (app/main.swift).
function coteamFind() {
  if (view !== "team" || tab !== "chat" || !current || document.querySelector("dialog[open]")) return false;
  openSearch();
  return true;
}
document.addEventListener("keydown", e => {
  if (e.isComposing || !(MAC ? e.metaKey && !e.ctrlKey : e.ctrlKey && !e.metaKey) || e.altKey || e.shiftKey || !(e.key.toLowerCase() === "f" || e.code === "KeyF" && !/^[a-z]$/i.test(e.key))) return;
  if (coteamFind()) e.preventDefault();
});
document.addEventListener("keydown", e => {
  if (e.key !== "Escape" || $("search").hidden || !$("search").offsetParent || e.defaultPrevented || e.isComposing || document.querySelector("dialog[open]")) return;
  e.preventDefault();
  const at = document.activeElement, back = !at || at === document.body || $("search").contains(at);  // never out of another field
  hideSearch();
  if (back) $("searchbtn").focus({ preventScroll: true });
});

// Reply: the original travels as leading "> " lines of the message text; there is no thread model.
let replyTo = null;
function setReply(who, text, id) {  // id: the entry's topic, where the answer to it goes, from All too
  if (who || replyTo) { unmic(); plugLeave(); }  // what is being heard was meant for the old target
  replyTo = who ? { ...replyRef(who, text), topic: id } : null;
  const into = who && !topic && topicOf(id)?.name;  // a topic's own tab already says where you write
  $("replyto").replaceChildren(...(replyTo ? [el("span", "", `Replying to ${who}${into ? ` in ${into}` : ""}: ${first(brief(replyTo.text)).slice(0, 120)}`),
    h("button", { type: "button", "aria-label": "Cancel reply", onclick: () => { setReply(); $("msg").focus(); } }, "×")] : []));
  drawShut();
  if (replyTo) $($("say").classList.contains("shut") ? "tp-reopen" : "msg").focus();
}
function replyRef(who, text) {  // a reply to a reply quotes its own words, not the older quote
  const [old, own] = quoteParts(text);
  return { who, text: old?.className === "quote reply" && own ? own : text };
}
function quoted(r, text) {  // shortcut: cuts at 300 characters, not at a word
  const q = r.text.length > 300 ? r.text.slice(0, 300) + "…" : r.text;
  return [`[${r.who}]`, ...q.split("\n")].map(l => "> " + l).join("\n") + "\n\n" + text;
}
// md(text): the few markdown forms members write (tables, **bold**, `code`, # headings, lists, ``` fences) as DOM nodes.
// Links: [text](http(s) url) and bare http(s) URLs; anything else stays text.
// shortcut: no nested inline marks beyond bold-around-code, lists nest one level, no list continuation lines.
// @name of a team member (only at a word start, whole names) becomes a chip that opens their chat.
// The chip itself: it navigates like a link (route() selects the member), so Back returns to the chat it was in.
const mention = (name, text, t) => h("button", { type: "button", class: "mention", onclick: () => { location.hash = `#/teams/${t || team}/chat/${name}`; } }, text);
function mentions(p, list = members, id) {  // list, id: another team's members and id
  return p.split(/((?:^|(?<=\W))@\w+(?:-\w+)*)/).map(t => {
    const m = t[0] === "@" && list.find(x => x.name === t.slice(1));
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
// The status file's first line is the state ("working: ...", "done: ..."); anything else gets the plain look.
const ctxBand = c => { const d = c?.limit || c?.window, r = d ? c.tokens / d : -1; return r < 0 ? "" : r < .5 ? "done" : r < .7 ? "queue" : r < .9 ? "work" : "block"; };
const stateOf = s => (/^\s*(working|done|blocked|failed|idle)\b/i.exec(s) || [])[1]?.toLowerCase() || "";
// A "working" headline outlives a stopped or crashed turn: null while it can be true, else the age to show after it ("" if unknown).
const asOf = (head, state, ts) => stateOf(head) !== "working" || state === "working" || state === "queued" ? null : ts ? ` · as of ${ago(ts)}` : "";
// The lead's status describes the team, so its "working" holds while anyone is at work. list: the overview's members (state, queued), the same snapshot as the icons; /api/members (busy, queued) only before it.
const teamState = (name, state, list) => name === "lead" && list.some(x => x.busy || x.queued || x.state === "working" || x.state === "queued") ? "working" : state;
// A status headline; a stale one is muted, its age kept apart so a cut-off line still shows it.
const headline = (text, age) => age == null ? el("span", "sh", text) : h("span", { class: "stale muted" }, el("span", "sh", text), el("span", "age", age));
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
function quoteParts(text) {  // [quote block, rest] for a message that starts with "> " lines; a Reply's ("> [who]" first, a name Reply writes) is drawn as one line
  const lines = text.split("\n"); let n = 0;
  while (n < lines.length && lines[n].startsWith("> ")) n++;
  if (!n) return [text];
  const q = lines.slice(0, n).map(l => l.slice(2)), who = ["you", "coteam", whoOf("lead"), ...members.map(m => m.display)].find(w => q[0] === `[${w}]`);
  // your quoted message keeps its attachment list: its lines aren't shown, nor the one quoted() cut short with "…"
  const listed = (l, i) => l !== undefined && (UPLOAD.test(l) || i === q.length - 1 && l.endsWith("…") && (l.startsWith("- /") || "- /".startsWith(l.slice(0, -1))));
  const at = who === "you" ? q.findIndex((l, i) => l === "Attached files:" && listed(q[i + 1], i + 1)) : -1;
  if (at > 0) {
    let end = at + 1;
    while (listed(q[end], end)) end++;
    q.splice(at, end - at);
    if (!q.slice(1).some(l => l)) q.push("(files)");
  }
  const words = q.slice(1).filter(l => l && !l.startsWith("> ") && !l.startsWith("```"));  // a reply to a reply: its own words, not what it had quoted; no ``` lines
  const quote = el("div", who ? "quote reply" : "quote", who ? `${who}: ${(words.length ? words : q.slice(1)).join(" ")}` : q.join("\n"));
  if (who) quote.title = q.slice(1).join("\n");  // the line is cut with an ellipsis
  return [quote, lines.slice(n).join("\n").replace(/^\n/, "")];
}

// The composer's tool row and the line under it: this member's model and effort, context used, folder, branch, sandbox.
const folderOf = m => m.branch ? "worktree" : m.repo ? m.workdir : "team folder";
function drawTools(m, ot) {
  const run = $("runbtn"), ring = $("ctxring"), c = m?.context, cut = c?.limit || c?.window;
  run.hidden = !m; ring.hidden = !c;
  drawVoice(m, !!m && (m.state === "fired" || !!ot?.archived));
  if (m) {
    run.disabled = m.state === "fired" || !!ot?.archived || !ot?.members.some(x => x.name === m.name);
    const o = ot?.members.find(x => x.name === m.name), v = shownModel(m, o), dflt = o && effortChoices(m.cli, o.model_set, o.ran).dflt;
    run.textContent = [modelLabel(m.cli, v), m.effort || dflt].filter(Boolean).join(" · ");
    run.title = `Model: ${modelEntry(m.cli, v)?.id || v || "default"} · effort: ${m.effort || (dflt ? `default (${dflt})` : "default")}. A change applies from ${m.display}'s next turn`;
  }
  if (c) {
    const { pct, count, note } = ctxText(m);
    ring.className = ctxBand(c) && `ctx-${ctxBand(c)}`;
    ring.style.setProperty("--p", pct);
    ring.title = cut ? `ctx ${tok(c.tokens)} of ${tok(cut)}: ${count} (${pct}%). ${note}` : `ctx ${count}`;
    ring.setAttribute("aria-label", ring.title);
  }
  const open = [$("runpop"), $("ctxpop")].find(p => !p.hidden);  // a poll may bring a change while a panel is open
  if (open) {  // never another member's
    if (open._name !== m?.name || open._team !== team || (open.id === "runpop" ? run.disabled : !c)) closePanels();
    else open.id === "runpop" ? drawRuns() : drawCtx();
  }
  $("under").replaceChildren(...(m ? [h("span", { title: m.workdir }, folderOf(m)), m.branch && h("span", { title: m.branch }, m.branch),
    ot && h("span", {}, ot.allow_domains ? "sandbox on" : "no sandbox")].filter(Boolean) : []));
}
// Context used, in words: for the ring's tooltip and its panel.
function ctxText(m) {
  const c = m.context, cut = c.limit || c.window, n = x => x.toLocaleString("en-US");
  return { pct: cut ? Math.min(100, Math.round(c.tokens / cut * 100)) : 0, count: cut ? `${n(c.tokens)} of ${n(cut)} tokens` : `${n(c.tokens)} tokens`,
    note: cut ? m.cli === "codex" ? "The context window" : "Compacts automatically at this size" : "" };
}
// Send is off with nothing to send; a suggested prompt gets a "Tab" key badge: it is drawn over the (then unseen) placeholder.
function syncBox() {
  const v = $("msg").value;
  $("send").disabled = !v.trim() && !pending.length;
  const show = !!suggestion && !v;
  $("suggested").hidden = !show;
  $("sugtext").textContent = suggestion;
  $("sugdesc").textContent = show ? `Suggestion: ${suggestion}. Press Tab to insert it.` : "";
  if (show) $("msg").setAttribute("aria-describedby", "sugdesc"); else $("msg").removeAttribute("aria-describedby");
}

// Model and effort of the member being chatted with, in a menu above its button; saved through the same API as the command line.
function drawRuns() {
  const pop = $("runpop"), name = pop._name, t = pop._team, row = teamOf(t)?.members.find(x => x.name === name);
  if (!row) return closePanels();
  const set = row.model_set, { dflt, levels } = effortChoices(row.cli, set, row.ran, row.effort), unset = unsetModel(row.cli, !set && row.ran);
  const choices = modelChoices(row.cli, set), listed = ["", ...choices.map(c => c[0])];
  const names = [unset && modelLabel(row.cli, unset), ...choices.map(([v, n]) => v === set && !modelEntry(row.cli, v) ? modelName(row.ran || v) : n)];
  const arm = armedCli(t, name), clis = cliChoices(row.cli), busy = cliBusy(t, row);
  const sig = JSON.stringify([row.cli, row.display, set, row.effort, names, levels, dflt, clis, arm, busy]);
  if (sig === pop._sig) return;  // rebuilt only for a change, so a poll doesn't eat a press or the scroll position
  pop._sig = sig;
  const had = pop.contains(document.activeElement) ? document.activeElement.dataset.key : null;
  const group = (key, title, cls, picked, list, label) => [h("h3", { id: `run-${key}` }, title), h("div", { role: "group", class: cls, "aria-labelledby": `run-${key}` },
    list.map((v, i) => h("button", { type: "button", "data-key": `${key}:${v}`, "aria-pressed": String(v === (picked || "")),
      onclick: guard(async () => {
        try { await saveRun(key, name, key === "effort" && v === dflt ? "default" : v, t, row.cli); }  // the default one: back to following it
        finally { await poll(loadOverview)(); await loadMembers(); }  // the redraw is drawTools', and only for the member still shown
      }) }, label(v, i))))];
  pop.replaceChildren(...clis.length ? [h("h3", { id: "run-cli" }, "Runs on"), h("div", { role: "group", class: "seg", "aria-labelledby": "run-cli", title: busy },
      clis.map(k => h("button", { type: "button", "data-key": `cli:${k}`, class: k === arm ? "armed" : null, "aria-pressed": String(k === row.cli), disabled: !!busy, title: busy || "Switching starts a new session",
        onclick: () => armCli(t, name, k === row.cli ? null : k) }, CLI_NAMES[k])))] : [],
    ...arm ? [h("div", { class: "cliarm", role: "status" }, h("span", {}, cliWarning(row)),
      h("button", { type: "button", class: "go", "data-key": "cli-go", onclick: guard(() => switchCli(t, name, arm)) }, "Switch"))] : [],
    ...group("model", "Model", null, set, listed, (v, i) => v ? names[i] : names[i] ? [names[i], h("span", { class: "muted" }, "· default")] : "Default"),
    // a default that is unknown or not among the levels has no button to get back to it: "clear" then
    ...levels.length ? group("effort", "Effort", "seg", row.effort || dflt, row.effort && !levels.includes(dflt) ? [...levels, "default"] : levels,
      v => v === dflt ? [v, h("small", {}, "default")] : v === "default" ? "clear" : v) : [],
    el("p", "", `Applies from ${row.display}'s next turn.`));
  if (had) (pop.querySelector(`[data-key="${had}"]`) || pop.querySelector("button:not(:disabled)"))?.focus();  // "clear" and an expired Switch go
}
// What the context ring says, with a button that sends /compact as the message box would (Codex's exec has no such command).
function drawCtx() {
  const pop = $("ctxpop"), name = pop._name, t = pop._team, m = members.find(x => x.name === name);
  if (!m?.context) return closePanels();
  const { pct, count, note } = ctxText(m), band = ctxBand(m.context), off = $("runbtn").disabled;  // read-only, like the model button
  const sig = JSON.stringify([count, note, m.cli, off]);
  if (sig === pop._sig) return;
  pop._sig = sig;
  const had = pop.contains(document.activeElement) && document.activeElement !== pop;
  pop.replaceChildren(...[h("h3", {}, "Context"), note && h("p", { class: `big${band ? ` ctx-${band}` : ""}` }, `${pct}% used`), el("p", "", count),
    note && el("p", "muted", `${note}.`), m.cli !== "codex" && h("button", { type: "button", disabled: off,
      title: "Sends /compact. While the member is working, it waits in the queue", onclick: guard(async () => {
        closePanels(); $("ctxring").focus();  // closed first: a second click can't send it twice
        await postSay("compact", { name, text: "/compact", files: [], voice: voiceOn() }, t);
        loadLog(); loadMembers();
      }) }, "Compact now")].filter(Boolean));
  if (had) pop.querySelector("button")?.focus();
}

// The two panels above the message box's tool row: one at a time, for the member shown when it was opened.
const PANELS = [["runpop", "runbtn", drawRuns], ["ctxpop", "ctxring", drawCtx]];
function openPanel(id, btn, draw) {
  closePanels(); dropCliArm();  // a reopened menu starts unarmed
  const pop = $(id), r = $(btn).getBoundingClientRect();
  Object.assign(pop, { _name: current, _team: team, _sig: "", hidden: false });
  $(btn).setAttribute("aria-expanded", "true");
  pop.style.right = `${(document.documentElement.clientWidth - r.right) / uiZoom()}px`;
  pop.style.bottom = `${(window.innerHeight - r.top) / uiZoom() + 6}px`;
  draw();
  (pop.querySelector('[aria-pressed="true"]:not([data-key^="cli:"])') || pop.querySelector("button:not(:disabled)") || pop).focus();
}
function closePanels() {
  if (!$("runpop").hidden) dropCliArm();  // a confirmation doesn't outlive the menu it was made in
  for (const [id, btn] of PANELS) { $(id).hidden = true; $(btn).setAttribute("aria-expanded", "false"); }
}
for (const [id, btn, draw] of PANELS) {
  $(btn).onclick = () => $(id).hidden ? openPanel(id, btn, draw) : closePanels();
  $(id).addEventListener("keydown", ev => {
    const all = [...$(id).querySelectorAll("button")].filter(b => !b.disabled), at = document.activeElement, i = all.indexOf(at);
    // The panels sit at the end of the form: tabbing past either end goes back to the panel's button (Tab then goes on from there).
    if (ev.key === "Tab" && (!all.length || i === (ev.shiftKey ? 0 : all.length - 1))) { closePanels(); $(btn).focus(); if (ev.shiftKey) ev.preventDefault(); return; }
    const step = { ArrowUp: -1, ArrowLeft: -1, ArrowDown: 1, ArrowRight: 1 }[ev.key];
    if (!step) return;
    // Left/Right walk a segmented row (CLI, effort); Up/Down walk the list, each row counting as one stop (the focused or chosen button)
    const seg = b => /^(cli|effort):/.exec(b?.dataset?.key || "")?.[1], across = ev.key === "ArrowLeft" || ev.key === "ArrowRight";
    const stop = r => seg(at) === r ? at : all.find(b => seg(b) === r && b.getAttribute("aria-pressed") === "true") || all.find(b => seg(b) === r);
    const list = across ? all.filter(b => seg(at) && seg(b) === seg(at)) : all.filter(b => !seg(b) || b === stop(seg(b)));
    if (!list.length) return;
    ev.preventDefault(); list[(list.indexOf(at) + step + list.length) % list.length].focus();
  });
  $(id).addEventListener("focusout", ev => {  // tabbed away; a redraw removing the focused button has no relatedTarget
    // an already closed panel has no say: Safari leaves focus in it when the other button is clicked, and it moves on from there
    if (!$(id).hidden && ev.relatedTarget && ev.relatedTarget !== $(btn) && !$(id).contains(ev.relatedTarget)) closePanels();
  });
}
// They close like the status bar's panels: Escape, a click or tap outside, focus moving out, and (their place being measured
// once, for one page) a resize or a change of page.
document.addEventListener("keydown", ev => {
  const open = PANELS.find(([id]) => !$(id).hidden);
  if (ev.key !== "Escape" || !open || ev.defaultPrevented || ev.isComposing || document.querySelector("dialog[open]")) return;
  ev.preventDefault(); closePanels(); $(open[1]).focus();
});
window.addEventListener("click", ev => {
  const p = ev.composedPath();
  if (!PANELS.some(([id, btn]) => p.includes($(id)) || p.includes($(btn)))) closePanels();
}, true);
for (const type of ["resize", "hashchange"]) window.addEventListener(type, closePanels);

// Attachments: picked, pasted or dropped files wait as chips and go with the next message.
let pending = [];
const size = n => n >= 2 ** 20 ? `${(n / 2 ** 20).toFixed(1)} MB` : `${Math.max(1, Math.round(n / 1024))} KB`;
function addFiles(list) { pending.push(...list); showChips(); }
function showChips() {
  syncBox();
  $("chips").replaceChildren(...pending.map((f, i) => h("span", { class: "chip" }, `${f.name}, ${size(f.size)}`,
    h("button", { type: "button", "aria-label": `Remove ${f.name}`, onclick: () => { pending.splice(i, 1); showChips(); $("msg").focus(); } }, "×"))));
}
const b64 = f => new Promise((ok, fail) => {
  const r = new FileReader();
  r.onload = () => ok(r.result.split(",", 2)[1] ?? "");
  r.onerror = () => fail(r.error);
  r.readAsDataURL(f);
});
$("attach").onclick = () => $("files").click();
$("files").onchange = () => { addFiles($("files").files); $("files").value = ""; };
$("msg").onpaste = ev => { const fs = [...ev.clipboardData.files]; if (fs.length) { ev.preventDefault(); addFiles(fs); } };
$("say").ondragover = ev => { if (ev.dataTransfer.types.includes("Files")) { ev.preventDefault(); $("say").classList.add("drop"); } };
$("say").ondragleave = () => $("say").classList.remove("drop");
$("say").ondrop = ev => { ev.preventDefault(); $("say").classList.remove("drop"); addFiles(ev.dataTransfer.files); };
// a file dropped anywhere else would make the browser open it and leave the page
window.addEventListener("dragover", ev => ev.preventDefault());
window.addEventListener("drop", ev => ev.preventDefault());

// Skills and commands autocomplete: "/" at the start of a message lists what the member's session can run.
let cmdList = [], cmdPick = 0;
async function loadCommands() {
  const name = current, t0 = team;
  cmdList = [];
  const list = name ? await api(`/api/commands?name=${encodeURIComponent(name)}`) : [];
  if (name === current && t0 === team) cmdList = list;  // a late answer for another team's member of that name
}
function cmdMatches() {
  const m = $("msg"), v = m.value, at = /(^|\s)@(\S*)$/.exec(v.slice(0, m.selectionStart));  // "@" at the start or after whitespace, so me@example.com opens nothing
  if (at) {
    const q = at[2].toLowerCase(), end = m.selectionStart, start = end - at[2].length - 1;
    const hit = x => `${x.name} ${x.display}`.toLowerCase().includes(q);
    return members.filter(x => x.state === "active" && hit(x)).map(x => ({ label: "@" + x.name + (x.display !== x.name ? `  ${x.display}` : ""), start, end, text: `@${x.name} ` }));
  }
  const typed = /^\/(\S*)$/.exec(v);  // only while typing the first word
  if (!typed) return [];
  const q = typed[1].toLowerCase();
  const starts = cmdList.filter(c => c.toLowerCase().startsWith(q));
  return [...starts, ...cmdList.filter(c => !starts.includes(c) && c.toLowerCase().includes(q))]
    .map(c => ({ label: "/" + c, start: 0, end: v.length, text: `/${c} ` }));
}
function showCmds() {
  const list = cmdMatches(), ul = $("cmds");
  ul.hidden = !list.length;
  cmdPick = Math.min(cmdPick, Math.max(list.length - 1, 0));
  ul.replaceChildren(...list.map((c, i) => h("li", { id: `cmd-${i}`, role: "option", "aria-selected": String(i === cmdPick),
    onmousedown: ev => { ev.preventDefault(); pickCmd(c); } }, c.label)));  // mousedown: before the textarea loses focus
  if (list.length) $("msg").setAttribute("aria-activedescendant", `cmd-${cmdPick}`); else $("msg").removeAttribute("aria-activedescendant");
  ul.children[cmdPick]?.scrollIntoView({ block: "nearest" });
}
function pickCmd(c) {
  const m = $("msg"), rest = m.value.slice(c.end), text = /^\s/.test(rest) ? c.text.trimEnd() : c.text;  // no second space before existing whitespace
  const pos = c.start + text.length;
  m.value = m.value.slice(0, c.start) + text + rest;
  m.setSelectionRange(pos, pos); fit(); $("cmds").hidden = true; m.removeAttribute("aria-activedescendant"); m.focus();
}
// The textarea is two rows and grows with its text (CSS caps it at 30vh, then it scrolls); call after any programmatic change of the text.
let ghost;
const hint = () => {
  if (suggestion) return suggestion;
  const base = $("msg").clientWidth < 480 ? MSG_SHORT : MSG_HINT, in_ = topic && topicOf(topic);  // the hint has a short form when narrow
  return in_ ? base.replace(/^Message/, `Message in ${in_.name}`) : base;
};
function fit() {
  const m = $("msg");
  syncBox();
  if (!m.offsetParent) return;  // chat tab hidden: nothing to measure
  m.placeholder = hint();
  if (m.value) { m.style.height = "auto"; m.style.height = `${m.scrollHeight + m.offsetHeight - m.clientHeight}px`; }
  else {  // empty: grow to the whole placeholder, which scrollHeight ignores, so measure it as text in a hidden copy (never touch the real value)
    ghost = ghost || Object.assign(m.cloneNode(false), { id: "", value: "" });
    ghost.style.cssText = `position:absolute;visibility:hidden;height:auto;width:${m.offsetWidth}px`;
    m.after(ghost); ghost.value = suggestion ? `${m.placeholder}  [Tab]` : m.placeholder;  // room for the badge
    m.style.height = `${ghost.scrollHeight + m.offsetHeight - m.clientHeight}px`;
    ghost.remove();
  }
  if (pinned) toBottom();  // the log shrank under the bottom
}
window.addEventListener("resize", fit);
$("msg").oninput = () => {
  unmic(true);  // typing takes the box back
  plugEmit("typed");
  cmdPick = 0; showCmds(); fit();
  const at = `${team}/${current}`;  // a new member's list comes with its first turn; a late answer shows only where it was asked
  if ($("msg").value === "/" && !cmdList.length) poll(loadCommands)().then(() => { if (document.activeElement === $("msg") && at === `${team}/${current}`) showCmds(); });
};
$("msg").onblur = () => { $("cmds").hidden = true; };
$("msg").onkeydown = ev => {
  const list = $("cmds").hidden ? [] : cmdMatches();
  if (list.length) {
    if (ev.key === "ArrowDown" || ev.key === "ArrowUp") {
      ev.preventDefault(); cmdPick = (cmdPick + (ev.key === "ArrowDown" ? 1 : list.length - 1)) % list.length; showCmds(); return;
    }
    if (ev.key === "Tab" || (ev.key === "Enter" && !ev.shiftKey && !ev.isComposing)) { ev.preventDefault(); pickCmd(list[cmdPick]); return; }
    if (ev.key === "Escape") { ev.preventDefault(); $("cmds").hidden = true; return; }
  }
  if (ev.key === "Tab" && !ev.shiftKey && suggestion && !$("msg").value) { ev.preventDefault(); $("msg").value = suggestion; fit(); return; }
  if (ev.key === "Enter" && !ev.shiftKey && !ev.isComposing) { ev.preventDefault(); $("say").requestSubmit(); }
};

// Two clicks within 5 s confirm a destructive button; browser dialogs can be blocked silently.
const armed = {};
function arm(id, question) {
  if (armed[id]) { disarm(id); return true; }
  armed[id] = { label: $(id).textContent, timer: setTimeout(() => disarm(id), 5000) };
  $(id).textContent = question;
  return false;
}
function disarm(id) { if (!armed[id]) return; clearTimeout(armed[id].timer); $(id).textContent = armed[id].label; delete armed[id]; }

$("stop").onclick = guard(async () => {  // the turn the page shows: a Stop arriving after it ended leaves the next one alone
  const turn = members.find(m => m.name === current)?.turn;
  if (turn) await api("/api/stop", { name: current, turn });
  loadMembers();
});
$("terminal").onclick = guard(() => api("/api/terminal", { name: current }));
$("fire").onclick = guard(async () => {
  if (!arm("fire", `Fire ${nameOf(current)}? Click again`)) return;
  const name = current, t = team, label = nameOf(name), key = `${t}/${name}`, r = await api("/api/fire", { name }, t);
  $("err").textContent = r.note ? `Fired ${label}: ${r.note}` : "";
  // a rehired member of the same name starts a fresh chat and an empty composer, in every topic
  for (const k of [key, logKey, draftKey, ...saved.keys(), ...drafts.keys()]) if (k === key || k?.startsWith(`${key}/`)) {
    saved.delete(k); dropDraft(k);
    if (logKey === k) logKey = null;
  }
  if (team === t && current === name) current = null;  // the page may show another chat by now: leave that one alone
  await loadMembers(); poll(loadOverview)();
});
// Archive asks first in a modal: Cancel or Esc closes it, focus starts on Cancel.
let archiveBox;
$("archive").onclick = () => {
  const id = team, name = teamOf(id)?.name ?? id;  // the team named in the dialog, even if the page moves on while it is open
  if (!archiveBox) {
    archiveBox = h("dialog", { class: "modal", "aria-labelledby": "archive-h" });
    archiveBox.onclose = () => { archiveBox.replaceChildren(); if (!$("dzone").hidden) $("archive").focus(); };
    document.body.append(archiveBox);
  }
  const cancel = h("button", { type: "button", onclick: () => archiveBox.close() }, "Cancel");
  archiveBox.replaceChildren(h("h2", { id: "archive-h" }, `Archive ${name}?`),
    el("p", "", "Everyone on the team is fired, the lead too. Their files, logs and branches are kept."),
    el("p", "", "The team moves to Archived in the side list, where you can still read it, and Restore brings it back with a new lead."),
    h("div", { class: "actions" }, cancel, h("button", { class: "danger", type: "button", onclick: guard(async () => {
      archiveBox.close();
      const r = await api("/api/archive", { team: id });
      await poll(loadOverview)();
      $("err").textContent = r.notes.length ? `Archived ${name}. ${r.notes.join("; ")}` : "";
      await loadMembers();
    }) }, "Archive")));
  archiveBox.showModal(); cancel.focus();
};
$("restore").onclick = guard(async () => { await api("/api/restore", {}); await poll(loadOverview)(); await loadMembers(); });

let modelList = { cli: {} };  // /api/models

// Turn ticks in the log's right gutter, one per message of the human's that is drawn (Show older adds more; an
// automation's counts as theirs, and reads "automation: …"): the one in
// view is longer, hover or focus shows the message and the start of the answer, a click scrolls the message to the top.
// shortcut: past a couple of hundred turns the shrunk ticks run together; group them if that becomes a complaint.
function turnsOf(nodes) {
  const out = [];
  for (const n of nodes) {
    // other incoming entries (peers, coteam, a message to itself) get no tick and are no answer
    if (n._turn) {
      if (n._turn.from !== "you") continue;
      const auto = n._turn.text.startsWith("[schedule] "), text = (n._ask ? n._ask.text : n._turn.text).trim();  // the prefix post() puts (schedules.py)
      out.push({ box: n, from: auto ? "automation" : "you", text: auto ? text.replace(/^\[schedule\] /, "") : text, reply: "" });
    }
    else if (n._said && out.length && !out.at(-1).reply) out.at(-1).reply = n._said.trim();
  }
  return out;
}
const MIN_TURNS = 3;
// turns: the drawn log's, read again only when it changes; turnShown: the message box whose popover is up;
// curTick: the tick in view (aria-current); tabTick: the gutter's one Tab stop.
let turns = [], turnShown = null, curTick = null, tabTick = null, turnFrame = 0, markFrame = 0;
const turnsSoon = () => { turnFrame ||= requestAnimationFrame(drawTurns); };
const markSoon = () => { markFrame ||= requestAnimationFrame(markTurn); };
function turnTick(t) {
  const words = t.text.replace(/\s+/g, " ");
  return h("button", { type: "button", class: "tick", tabindex: "-1", "aria-label": `${nameOf(t.from)}: ${words.length > 60 ? words.slice(0, 60) + "…" : words}`,
    onpointerenter: () => showTurn(t.box), onfocus: () => showTurn(t.box), onclick: () => jumpTurn(t.box) });
}
function drawTurns() {
  turnFrame = 0;
  const l = $("log"), map = $("turnmap");
  turns = turnsOf(l.children);
  map.hidden = turns.length < MIN_TURNS || !l.offsetParent;
  if (map.hidden || !turns.some(t => t.box === turnShown)) hideTurn();
  if (map.hidden) return;
  // clear of the scrollbar, an overlay one (no width of its own) included
  map.style.right = `${Math.max(11, l.offsetWidth - l.clientWidth) + 1}px`;
  const ticks = turns.map(t => t.box._tick ||= turnTick(t));
  if (ticks.length !== map.children.length || ticks.some((b, i) => map.children[i] !== b)) {  // else left alone: focus stays
    const at = document.activeElement;
    map.replaceChildren(...ticks);
    if (ticks.includes(at)) at.focus({ preventScroll: true });
  }
  markTurn();
  if (turnShown) showTurn(turnShown);  // its answer may have arrived
}
function setTab(b) {
  if (tabTick) tabTick.tabIndex = -1;
  tabTick = b;
  if (b) b.tabIndex = 0;
}
// Also on every scroll: the last message at or above the top is in view, the last one at the very bottom.
function markTurn() {
  markFrame = 0;
  const l = $("log"), map = $("turnmap");
  if (map.hidden) return;
  let lo = 1, hi = turns.length;
  if (l.scrollHeight - l.scrollTop - l.clientHeight < 2) lo = hi;
  while (lo < hi) { const m = (lo + hi) >> 1; if (turns[m].box.offsetTop - l.offsetTop <= l.scrollTop + 60) lo = m + 1; else hi = m; }
  const tick = turns[lo - 1].box._tick;
  if (tick !== curTick) { curTick?.removeAttribute("aria-current"); tick.setAttribute("aria-current", "true"); curTick = tick; }
  if (!map.contains(document.activeElement)) setTab(curTick);  // inside, the focused tick keeps it
}
function showTurn(box) {
  const t = turns.find(t => t.box === box), p = $("turnpop"), map = $("turnmap");
  if (!t) return;
  turnShown = box;
  p.replaceChildren(el("div", "q", (t.from === "you" ? "" : "automation: ") + t.text.slice(0, 300)), ...(t.reply ? [el("div", "a", t.reply.slice(0, 400))] : []));
  p.hidden = false;
  p.style.right = `${parseFloat(map.style.right) + map.offsetWidth + 6}px`;
  const mid = map.offsetTop + box._tick.offsetTop + box._tick.offsetHeight / 2;
  p.style.top = `${Math.max(4, Math.min(mid - p.offsetHeight / 2, $("logbox").clientHeight - p.offsetHeight - 4))}px`;
}
function hideTurn() { turnShown = null; $("turnpop").hidden = true; }
function jumpTurn(box) {
  const l = $("log"), top = box.offsetTop - l.offsetTop - 6;
  if (top < l.scrollHeight - l.clientHeight - 4) pin(false);  // a poll must not pull the log back down meanwhile
  l.scrollTo({ top, behavior: matchMedia("(prefers-reduced-motion: reduce)").matches ? "auto" : "smooth" });
}
$("turnmap").onpointerleave = hideTurn;
$("turnmap").addEventListener("focusin", ev => setTab(ev.target));
$("turnmap").addEventListener("focusout", ev => { if (!$("turnmap").contains(ev.relatedTarget)) { hideTurn(); setTab(curTick); } });  // no onfocusin/onfocusout properties in browsers
$("turnmap").onkeydown = ev => {  // arrows, Home and End move between the ticks; Enter is the button's click
  if (ev.key === "Escape") return hideTurn();
  const ticks = [...$("turnmap").children], i = ticks.indexOf(ev.target), to = { ArrowUp: i - 1, ArrowDown: i + 1, Home: 0, End: ticks.length - 1 }[ev.key];
  if (to === undefined) return;
  ev.preventDefault();
  ticks[Math.max(0, Math.min(to, ticks.length - 1))].focus();
};
// the ticks are beside the log, not in it: a wheel over one must still scroll it (deltaMode 1: lines)
$("turnmap").addEventListener("wheel", ev => $("log").scrollBy(0, ev.deltaMode === 1 ? ev.deltaY * 16 : ev.deltaY), { passive: true });
new MutationObserver(turnsSoon).observe($("log"), { childList: true });
new ResizeObserver(turnsSoon).observe($("log"));  // shown again, or a new height

// ---------- topics ----------
// Your threads inside one member's chat (the member's `topics` in /api/members). The member has one session and memory; topics only sort.
// All is the whole chat and what you write there has no topic. Kept here per chat: the open tab and the topics with an open question.
const TOPICS = "coteam.topics";
let tpStore = {}; try { tpStore = JSON.parse(localStorage.getItem(TOPICS) || "{}") || {}; } catch (e) {}
let naming = null, tpInput = null, tpQueueOpen = true;  // naming: {id} of the tab being renamed, id "" for a new one
function saveTopic(t, name, patch) {
  tpStore[`${t}/${name}`] = { ...tpStore[`${t}/${name}`], ...patch };
  try { localStorage.setItem(TOPICS, JSON.stringify(tpStore)); } catch (e) {}
}
const topicsOf = name => members.find(m => m.name === name)?.topics || [];
const topicOf = id => topicsOf(current).find(x => x.id === id);  // of the chat shown; none for another member's id on a line
const savedTab = name => topicsOf(name).find(x => x.id === tpStore[`${team}/${name}`]?.open)?.id || "";
const chatKey = (t, name, id) => id ? `${t}/${name}/${id}` : `${t}/${name}`;
const topicQuery = () => topic ? `&topic=${topic}` : "";
const tpAsked = x => !x.closed && !!tpStore[`${team}/${current}`]?.ask?.includes(x.id);
// A topic's read mark: the last read answer's time and how many carried that second ("<time>#02"), as two can share one.
const tpMarkAt = times => `${times[0]}#${String(times.filter(t => t === times[0]).length).padStart(2, "0")}`;
function unreadTimes(times = [], mark = "") {  // times newest first, as the server sends them
  const [at, n = 0] = mark.split("#");
  let more = times.filter(t => t === at).length - n;
  return times.filter(t => t > at || (t === at && more-- > 0));
}
// The server sends the last 20 times, so 20 unread means "20+".
const tpCount = x => seen ? unreadTimes(x.answers, seen[`${team}/${current}/${x.id}`]).length : 0;
// All's count: the member's answers with no topic, by a mark of its own (reading a newer topic answer moves the member's mark
// past them). It starts at what the member's mark has passed. That is a message's time and a result is stamped just after its
// message, so 1 s is allowed: times are whole seconds, and no further turn fits in it.
// shortcut: a result stamped later than that shows as unread once; needs a time the two marks share
function allCount(m) {
  if (!seen || !m?.answers || !m.topics?.length || readOnly(m, teamOf(team))) return 0;  // read-only: none served, and a restore brings them back
  const key = `${team}/${m.name}/all`, at = Date.parse(seen[`${team}/${m.name}`]);
  const read = m.answers.filter(t => Date.parse(t) <= at + 1000);  // no member mark: NaN, nothing
  const mark = seen[key] ?? (read.length ? tpMarkAt(read) : "0");
  markSeen(team, `${m.name}/all`, mark);
  return unreadTimes(m.answers, mark).length;
}
const tpMark = x => tpAsked(x) ? st("needs") : x.running ? st("working") : x.queued ? st("queued") : null;
const tpBadge = (n, plus = n >= 20) => { const s = `${n}${plus ? "+" : ""}`; return n ? h("span", { class: "tp-n", role: "img", "aria-label": `${s} unread` }, s) : null; };

function openTopic(id) {
  if (!current) return;
  saveTopic(team, current, { open: id });
  if (id !== topic) openChat(current, id);
  else if (naming) { naming = null; drawTopics(); }
}

// Every members poll: which topics have an open question is noted from the drawn log.
function noteAsks() {
  const list = topicsOf(current);
  // !next: the log isn't drawn yet (a poll in flight is no reason: both polls fire together)
  if (!list.length || view !== "team" || tab !== "chat" || !next) return;
  // shortcut: a question in a topic not loaded since (or older than the window) shows only as unread; needs a server field to do better
  const open = [...$("log").children].filter(b => b._choices && !b._closed).map(b => b._e?.topic);
  const was = tpStore[`${team}/${current}`]?.ask || [];
  const ask = list.map(x => x.id).filter(id => (topic && id !== topic ? was : open).includes(id));
  if (`${ask}` !== `${was}`) saveTopic(team, current, { ask });
}

const nodeEntry = n => (n.classList.contains("tools") ? n.children[1] : n)?._e;  // of a node in #log; a tool group gives its first

// In All, a line wherever the topic changes. A pass of its own, not drawn with the entries: Show older and a rename move or change the lines.
function drawSeps() {
  if (topic) return;
  let at = "";
  for (const n of [...$("log").children]) {
    const e = nodeEntry(n);
    if (!e || (!e.topic && e.from === "coteam")) continue;  // coteam's own notes belong to no turn
    const x = topicOf(e.topic), id = x?.id || "";
    let p = n.previousElementSibling;
    if (p?.classList.contains("unread-line")) p = p.previousElementSibling;
    const sep = p?.classList.contains("tsep") ? p : null, label = id === at ? null : x ? x.name : "No topic";
    at = id;
    if (label === null) sep?.remove();
    else if (sep?.textContent !== label) {
      const line = h("div", { class: "tsep" }, x ? h("button", { type: "button", title: "Open this topic", onclick: () => openTopic(id) }, label) : el("span", "", label));
      sep ? sep.replaceWith(line) : n.before(line);
    }
  }
}

function startNaming(x) {  // x: the topic to rename; none: a new one
  naming = { id: x?.id || "" };
  tpInput = h("input", { maxlength: "80", placeholder: "Topic name", "aria-label": "Topic name (Enter saves, Escape cancels)", autocomplete: "off", onkeydown: ev => {
    if (ev.key === "Escape") { ev.preventDefault(); endNaming(); }
    else if (ev.key === "Enter" && !ev.isComposing) { ev.preventDefault(); guard(saveName)(); }
  } });
  tpInput.value = x?.name || "";
  drawTopics(); tpInput.focus(); tpInput.select();
}
const focusTab = () => ($("topics").hidden ? $("tp-new") : $("topics").querySelector("button.on"))?.focus({ preventScroll: true });
function endNaming() { naming = null; drawTopics(); focusTab(); }
async function saveName() {
  const n = naming, text = tpInput.value.trim(), t = team, name = current;
  if (!text) return endNaming();
  if (n.busy) return;  // a second Enter must not create it twice
  n.busy = true;
  let r;
  try { r = await api("/api/topic", n.id ? { id: n.id, name: text } : { member: name, name: text }, t); }
  catch (e) { n.busy = false; throw e; }
  const m = members.find(m => m.name === name);
  if (naming === n && m) {  // else the chat was left meanwhile
    naming = null;
    if (n.id) { const x = topicOf(n.id); if (x) x.name = text; drawTopics(); focusTab(); }
    else {  // shown at once; the next poll brings the server's
      m.topics = [...m.topics || [], { id: r.id, name: text, member: name, created: "", closed: null, last: null, queued: 0, running: false }];
      openTopic(r.id); $("msg").focus();
    }
  }
  await loadMembers();
}
async function setClosed(id, closed) { await api("/api/topic", { id, closed }, team); await loadMembers(); }

// The menu is a popover: the browser toggles it from its button (popovertarget) and closes it on Escape or a click outside.
function fillMenu(btn, items) {
  const menu = $("tp-menu"), r = btn.getBoundingClientRect(), z = uiZoom();
  menu.replaceChildren(...items);
  menu.style.left = `${Math.max(8, Math.min(r.left / z, document.documentElement.clientWidth / z - 278))}px`;
  menu.style.top = `${r.bottom / z + 4}px`;
}
const menuRow = (run, ...kids) => h("button", { class: "row", type: "button", onclick: () => { $("tp-menu").hidePopover(); run(); } }, ...kids);
const topicRow = x => menuRow(() => { openTopic(x.id); focusTab(); }, h("span", { class: "g" }, tpMark(x)), el("span", `tn${x.closed ? " muted" : ""}`, x.name), tpBadge(tpCount(x)),
  el("span", "when", x.closed || x.last ? pinWhen(x.closed || x.last) : ""));

// A closed topic takes nothing: on its tab, or for a reply from All to one of its messages, a Reopen bar replaces the composer.
function drawShut() {
  const m = members.find(x => x.name === current), ro = !m || readOnly(m, teamOf(team));
  const x = topicOf(topic || replyTo?.topic), shut = !!x?.closed, reply = shut && !topic;
  if (shut) unmic();  // the mic goes with the composer
  composerCheck();
  $("say").classList.toggle("shut", shut);
  $("say").classList.toggle("byreply", reply);  // the other messages keep their Reply
  $("tp-shut").hidden = !shut;
  $("tp-shut").firstElementChild.textContent = !shut ? "" : reply ? `“${x.name}” is closed${ro ? "." : "; reopen it to send this reply."}`
    : `Closed ${pinWhen(x.closed)}. Its messages stay in All${ro ? "." : "; reopen it to write here."}`;
  $("tp-reopen").hidden = ro;
  $("tp-cancel").hidden = !reply;
}

// The tabs under the chat's head, and what the open one changes around the log: the chip by Send, the closed topic's bar, the empty log's note.
function drawTopics() {
  const m = members.find(x => x.name === current), ro = !m || readOnly(m, teamOf(team)), list = topicsOf(current);
  const cur = topic ? topicOf(topic) : null, strip = $("topics");
  $("log").classList.toggle("has-topics", !!list.length && !ro);  // the Move buttons show only where there is a topic to move to
  strip.hidden = !list.length && !naming;
  $("tp-new").hidden = ro || !strip.hidden;
  $("tpin").hidden = !cur;
  $("tpin").lastElementChild.textContent = cur?.name || "";
  drawShut();
  const [a, b] = $("tp-empty").querySelectorAll("span");
  a.textContent = b.textContent = m ? nameOf(m.name) : "";
  const k = JSON.stringify([team, current, topic, naming?.id, ro, strip.clientWidth, list.map(x => [x.id, x.name, x.closed, x.running, x.queued, x.last, tpAsked(x), tpCount(x)]), allCount(m)]);
  if (strip.dataset.k === k) return;  // polls redraw only on a change
  strip.dataset.k = k;
  if (strip.hidden) return strip.replaceChildren();
  const at = document.activeElement, had = strip.contains(at) && (at === tpInput ? "input" : at.dataset.f);
  const wasLast = strip.dataset.last;  // the last tab More held
  const button = (cls, f, props, ...kids) => h("button", { class: cls, type: "button", "data-f": f, ...props }, ...kids);
  const input = () => h("span", { class: "tp on" }, tpInput);
  const open = list.filter(x => !x.closed || x.id === topic), closed = list.filter(x => x.closed && x.id !== topic), tabs = new Map();
  for (const x of open) {
    if (naming?.id === x.id) { tabs.set(x.id, input()); continue; }
    const on = x.id === topic;
    const t = button(`tp${on ? " on" : ""}`, x.id, { title: x.name, "aria-current": on ? "true" : null, onclick: () => openTopic(x.id) },
      tpMark(x), el("span", "tn", x.name), x.closed ? el("span", "tp-tag", "closed") : null, !on ? tpBadge(tpCount(x)) : null);
    tabs.set(x.id, on && !ro ? h("span", { class: "tp-open" }, t, button("tp-dots", "dots", { popovertarget: "tp-menu", "aria-label": `Rename or close ${x.name}`, onclick: ev => fillMenu(ev.currentTarget,
      [menuRow(() => startNaming(x), "Rename"), menuRow(guard(() => setClosed(x.id, !x.closed)), x.closed ? "Reopen" : "Close topic")]) }, "⋯")) : t);
  }
  const hidden = [];
  const more = button("tp aux", "more", { popovertarget: "tp-menu", onclick: ev => fillMenu(ev.currentTarget, [...hidden.map(topicRow),
    ...closed.length ? [el("div", "hd", "Closed"), ...closed.map(topicRow)] : []]) });
  const label = () => {
    more.hidden = !hidden.length && !closed.length;
    const counts = [...hidden, ...closed].map(tpCount);
    more.replaceChildren(...[hidden.some(tpAsked) ? st("needs") : null, hidden.length ? `${hidden.length} more ▾` : "Closed ▾", tpBadge(counts.reduce((a, n) => a + n, 0), counts.some(n => n >= 20))].filter(Boolean));
  };
  label();
  strip.replaceChildren(...[button(`tp${topic ? "" : " on"}`, "all", { "aria-current": topic ? null : "true", title: "The whole chat", onclick: () => openTopic("") }, "All", topic ? tpBadge(allCount(m)) : null),
    ...tabs.values(), naming && !naming.id ? input() : null, more, ro ? null : button("tp aux", "new", { onclick: () => startNaming() }, "+ New topic")].filter(Boolean));
  // What doesn't fit goes into the menu, the least recently used first; the open tab stays.
  const spare = open.filter(x => x.id !== topic && x.id !== naming?.id).sort((p, q) => (p.last || p.created).localeCompare(q.last || q.created));
  // + 1: at a zoomed interface size WebKit can round scrollWidth 1px above clientWidth with all the room free
  while (strip.scrollWidth > strip.clientWidth + 1 && spare.length) {
    const x = spare.shift();
    tabs.get(x.id).remove(); hidden.push(x); label();
  }
  hidden.sort((p, q) => list.indexOf(p) - list.indexOf(q));
  strip.dataset.last = hidden.at(-1)?.id || "";
  const tabAt = f => strip.querySelector(`[data-f="${CSS.escape(f)}"]`);
  // a hidden More takes no focus: the tab that was in it, or All
  if (had) (had === "input" ? tpInput : (had !== "more" && tabAt(had)) || (!more.hidden && more) || tabAt(wasLast || "all"))?.focus({ preventScroll: true });
}
$("tp-new").onclick = () => startNaming();
$("tp-reopen").onclick = guard(async () => { await setClosed(topic || replyTo?.topic, false); $("msg").focus(); });
$("tp-cancel").onclick = () => { setReply(); $("msg").focus(); };
new ResizeObserver(() => drawTopics()).observe($("topics"));  // a new width: fit the tabs again
