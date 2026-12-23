// ---------- chat tab ----------
// Before you change this, read docs/dev/chat.md and docs/dev/topics.md.
let memSeq = 0;
async function loadMembers() {
  if (view !== "team" || !team) return;
  const t = team, n = ++memSeq, list = await api("/api/members");
  if (t !== team || n !== memSeq) return;  // switched team, or a newer load started meanwhile  // the team was switched while this was loading
  members = list;
  const want = wantMember && members.find(m => m.name === wantMember);  // a fired one is dropped, not kept for a rehire
  if (want && (want.state !== "fired" || teamOf(team))) { if (listed(want)) select(want.name); wantMember = null; }  // a fired one waits until the overview says whether the team is archived
  if (!members.some(m => m.name === current && listed(m))) select(members.find(listed)?.name ?? null);
  const ot = teamOf(team), live = ot?.members.some(m => m.state === "working") || members.some(m => m.busy || m.background?.length);
  if (topic && topic !== NONE && !topicOf(topic)) openChat(current, "");  // gone from the list
  if (!unchanged("members", live, list, ot, team, current, tab, seen, blkGone, modelList, isAssistant(ot) && PIP_SAYS[pipState(over.teams)])) render();  // ot: rows show the overview's state too; Pip shows every team's
  drawTopics(); drawChips();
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
    tokenize(draftBox, false, { team, member: current });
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
// /api/members lists fired members too, but the page opens and lists only active ones; in an archived team everyone is fired and they all show (read-only).
const listedIn = (m, t) => m.state !== "fired" || !!teamOf(t)?.archived;  // t: a team id; no optional argument: Array callbacks (filter, find) pass an index
const listed = m => listedIn(m, team);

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
    box.replaceChildren(...[dock && h("div", { class: "shead" }, isAssistant(teamOf(team)) ? "Status" : "Team status", el("span", "when")), line,
      !folded && el("div", "live ticker"), !folded && notes && h("div", { class: "notes entry" }, ...md(notes, true))].filter(Boolean));
    const drawn = box.querySelector(".notes");
    if (drawn) tokenize(drawn, false, { team, member: m.name });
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
  inspPlace();
  if (on === docked()) return;  // only on a change: a moved node loses focus
  $("tab-chat").classList.toggle("docked", on);
  if (on) { $("insp-member").before($("lead-status")); $("insp-team").before($("bg"), $("pins")); inspPlace(on); }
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
// The assistant has one part in Details, "About <name>", with the Settings link and the facts in it; a team's has "This member" and "Team".
// Run on each draw: the chat of another team may be next. Docked: whether the facts are inside the panel now.
function inspPlace(dock = docked()) {
  const own = isAssistant(teamOf(team)), mem = $("insp-member");
  mem.classList.toggle("own", own); $("insp-team").hidden = own;
  $("insp-mh").firstChild.textContent = own ? `About ${asstName()}` : "This member";
  const link = $("insp-set"), want = own ? $("insp-mh") : $("insp-th");
  if (link.parentNode !== want) { const f = document.activeElement === link; want.append(link); if (f) link.focus(); }
  if (dock) { const to = own ? mem : $("insp-team"); if ($("t-facts").parentNode !== to) to.append($("t-facts")); }
}
// The inspector's "This member": what the header, the composer's tools and the line under it know, as rows.
function drawAbout(m, o, usage) {
  const own = isAssistant(teamOf(team)), box = $("insp-member"), c = m?.context, cut = c?.limit || c?.window, dflt = o && effortChoices(m.cli, o.model_set, o.ran).dflt;
  const rows = m ? [["Runs on", [`${CLI_NAMES[m.cli]}, ${modelLabel(m.cli, shownModel(m, o))}`, m.effort || dflt && `${dflt} (default)`].filter(Boolean).join(" · ")],
    c && ["Context", cut ? `${tok(c.tokens)} of ${tok(cut)} (${ctxText(m).pct}%)` : `${tok(c.tokens)} tokens`],
    !own && ["Folder", folderOf(m), m.workdir], !own && m.branch && ["Branch", m.branch],
    !own && m.groups.length && ["Groups", m.groups.join(", ")], usage && ["Tokens", usage]].filter(Boolean) : [];
  box.hidden = !m;
  const since = compacting(m, o), cbox = $("compact"), was = cbox.querySelector(".ctime")?.dataset.since;
  cbox.hidden = !since;
  if (since && was !== since) cbox.firstChild.replaceChildren("Compacting context… ", ctime(since));  // not on every poll: the bar's animation would restart
  const dl = box.querySelector("dl");  // the first: the assistant's facts are another, after it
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
const paintBlocks = () => { document.querySelectorAll("#log .entry.block").forEach(paintBlock); };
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
  const art = pipArt(state), label = `All teams: ${PIP_SAYS[state]}`, wave = art.querySelector(".wave");
  if (wave) wave.style.animationDelay = `-${Date.now() % 6000}ms`;
  return h("span", { class: "pipbox", role: "img", title: label, "aria-label": label }, art);
}
const whoOf = from => from === "lead" && isAssistant(teamOf(team)) ? asstName(teamOf(team)) : nameOf(from);  // the log's and header's name for it
// What a Reply writes and reads back stays "Assistant" for the assistant's lead, so a rename breaks no match; shownAs is it on the page.
const sentName = from => from === "lead" && team === ASSISTANT ? "Assistant" : nameOf(from);  // by id: the overview may not be in yet
const shownAs = who => who === sentName("lead") ? whoOf("lead") : who;
function render() {
  const ot = teamOf(team), state = n => ot?.members.find(m => m.name === n);
  const m = members.find(m => m.name === current);
  // the composer's model button implies the CLI and names the model; where the composer is hidden (app.css: read-only), the badge does
  const noComposer = readOnly(m, ot);
  lockChoices(); composerCheck();
  const pet = m?.name === "lead" && isAssistant(ot) ? pipState(over.teams) : null;
  $("conv-head").classList.toggle("asst", !!pet);  // its name stands alone, with no team before it (app.css)
  $("title").replaceChildren(...(m ? [pet ? pipHead(pet) : avatar(m), whoOf(m.name), ...(noComposer ? [" ", badge(m, shownModel(m, state(m.name)))] : []), m.state === "fired" ? el("span", "muted", ` fired${m.fired_at ? " " + time(m.fired_at) : ""}`) : ""] : ["No members"]));
  $("title").title = m ? whoOf(m.name) : "";  // truncated in a narrow header
  if (isAssistant(ot)) {  // renamed since drawn
    const put = (n, text) => { if (n.textContent !== text) n.textContent = text; };  // only a change: a write drops a selection
    for (const n of $("log").querySelectorAll('.who[data-from="lead"]')) put(n.firstChild, whoOf("lead"));
    for (const n of $("log").querySelectorAll(".quote[data-lead]")) put(n, `${whoOf("lead")}: ${n.getAttribute("data-lead")}`);
  }
  const o = m && state(m.name), now = m && m.state !== "fired" && !ot?.archived ? liveState(m, o) : "";
  drawState(now, o, m);
  $("say").closest(".conv").classList.toggle("ro", m?.state === "fired");  // a fired member's chat is read-only
  const mine = m && ot && (over?.tokens || []).filter(r => r.team === team && r.member === m.name);  // the member's tokens, new ones: today and the last 7 days
  const usage = mine ? `today ${tok(tokSum(mine, 6).n)}, 7 days ${tok(tokSum(mine).n)}` : "";
  // folder and branch sit under the composer; a read-only chat has none, so there they stay up here
  const front = m ? [m.state === "fired" && (m.branch || (m.repo ? m.workdir : "team folder")), m.groups.length ? `groups: ${m.groups.join(", ")}` : "", usage].filter(Boolean).join("   ") : "";
  $("where").replaceChildren(...(front ? [h("span", { title: front }, front)] : []));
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
  drawSuggestion();
}

function select(name) {
  if (name !== current) openChat(name, "");  // a chat opens whole
}
// A member's chat, or one topic of it (a filter): each keeps its own log nodes and scroll place; the draft is the chat's.
function openChat(name, id) {
  const key = name && chatKey(team, name, id), same = name === current;  // only the filter changes: a Reply being written stays
  stash(); swapDraft(name && chatKey(team, name)); current = name; topic = id; labelPick = undefined; pickRev++; naming = null; $("tp-menu").hidePopover?.(); $("log").removeAttribute("data-empty"); next = 0; oldest = 0; disarm("fire"); if (!same) setReply(); closePanels(); closeSearch();
  pins = []; drawPins(); $("log").replaceChildren(); $("log").removeAttribute("data-nomsg"); $("queue").hidden = true; $("queue").dataset.k = ""; queuedMine = []; ownTs = ""; thumbWait = []; pin(true); lastIn = null;
  const old = key && saved.get(key);
  if (old) {  // back to a chat we left: same nodes (open tool groups, loaded thumbnails), the loadLog below catches up from old.next
    $("log").replaceChildren(...old.nodes); next = old.next; ownTs = old.ownTs; oldest = old.oldest; thumbWait = old.thumbWait; lastTop = old.lastTop; pin(old.pinned); lastIn = [...old.nodes].reverse().find(n => n._in) || null;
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
  plugEmit("chat");  // another chat, or another of its labels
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
  if (logKey) saved.set(logKey, { nodes: [...$("log").childNodes], ownTs, next, oldest, thumbWait, pinned, lastTop, newmsg: unseen });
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
    since = seen[chatKey(team, current)] || "";  // the chat's one mark, in a filter too
    const box = answers.find(b => b._answer > since);
    if (box) box.before(lineWait = unreadLine());
  }
  readLog();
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
let queuedMine = [];  // {id, text, ts, topic} of your messages waiting for the member shown: one sent after a question closes it
let ownTs = "";  // ts of your last message in the chat, of any label, as the server read it: the newest over the polls
try { queueOpen = localStorage.getItem("coteam.queueopen") === "1"; } catch (e) {}
// Where a message of yours came from, when not this page: `via` is a plugin's id, text from outside.
function viaMark(e) {
  if (e.from !== "you" || typeof e.via !== "string" || !e.via || e.via.length > 40) return null;
  const mark = h("span", { class: "via", "data-via": e.via });
  paintVia(mark);
  return mark;
}
// "via <name>" on it; the plugin's id where the page doesn't know its name.
function paintVia(n) { n.textContent = n.title = `via ${plug.list.find(p => p.id === n.dataset.via)?.name || n.dataset.via}`; }
function drawQueue(items) {
  const open = queueOpen, box = $("queue"), name = current, t = team, k = JSON.stringify([items, open, [...qAll]]);
  box.hidden = !items.length;
  if (box.dataset.k === k) return;  // polls redraw only on change: scroll and selection survive
  box.dataset.k = k;
  const had = box.contains(document.activeElement);
  const fold = h("button", { class: "sfold", type: "button", "aria-expanded": String(open), onclick: () => {
    queueOpen = !queueOpen;
    try { localStorage.setItem("coteam.queueopen", queueOpen ? "1" : "0"); } catch (e) {}
    drawQueue(items);
  } }, el("span", "chev", open ? "▾" : "▸"), `${items.length} queued`);
  box.replaceChildren(fold, ...(open ? [h("ol", null, ...items.map(e => {
    const [words, paths] = attached(e.text), key = `${e.ts}|${e.text}`, all = qAll.has(key), long = words.length > 200 || words.split("\n").length > 3;
    const via = viaMark(e);
    return h("li", null, h("div", { class: "meta" }, el("b", "", nameOf(e.from)), e.ts && ` · ${time(e.ts)}`, via && " · ", via),
      words && el("div", `qt${all ? " all" : ""}`, words), paths.length > 0 && h("div", { class: "thumbs" }, ...paths.map(attachment)),
      long && h("button", { class: "small", type: "button", onclick: () => { all ? qAll.delete(key) : qAll.add(key); drawQueue(items); } }, all ? "Show less" : "Show all"),
      h("button", { class: "small", type: "button", onclick: guard(async () => {
        if (name !== current || t !== team) return;  // drawn for another member or team
        await api("/api/queue-drop", { name, id: e.id || "", ts: e.ts || "", from: e.from, text: e.text, topic: e.topic || "" }, t);
        if (name !== current || t !== team) return;  // switched meanwhile: this log and queue are another chat's
        queuedMine = queuedMine.filter(x => (x.id || x.ts) !== (e.id || e.ts));  // by id: two identical messages are two
        const base = chatKey(t, name);
        for (const k of [...saved.keys()]) if (k !== logKey && (k === base || k.startsWith(`${base}/`))) saved.delete(k);  // this chat under other filters: read again
        settleChoices(true);  // taken back: the questions it alone closed open again
        await loadMembers(); await loadQueue();
      }) }, "Remove"));
  }))] : []));
  if (had) box.querySelector("button")?.focus();
}
async function loadQueue() {
  const name = current, t = team, m = members.find(x => x.name === name);
  if (view !== "team" || tab !== "chat" || !m || qBusy || (!m.queued && !queuedMine.length && $("queue").hidden)) return;
  qBusy = true;
  try {
    const items = m.queued ? await api(`/api/queue/${name}`) : [];
    if (name !== current || t !== team) return;  // a late answer for the member we left is dropped
    queuedMine = items.filter(e => e.from === "you").filter(e => !e.text.startsWith("[schedule] ")).map(e => ({ id: e.id, text: e.text, ts: e.ts, topic: e.topic || "" }));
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
    try { await sendTo(t, name, box._quote + words, [], topicOf(box._e?.topic)?.id, "choice"); }  // labelled like the question, closed or not, from All too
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
// A message's choices close once you have written anything after it, in any label (your next message in the log marks what it
// picked), or while a message of yours is queued. "After" is when it was sent, not when its turn began: a message queued before
// the question was seen doesn't answer it. ownTs covers your messages of other labels, which a label filter doesn't draw.
// A queued message's turn empties the queue a poll before its log line: the buttons stay closed; only taking it back (taken) opens them.
function settleChoices(taken) {
  const owns = [];  // your later messages, nearest last
  for (const b of [...$("log").children].reverse()) {
    if (b._mine !== undefined) owns.push(b);
    else if (b._choices) {
      const ts = b._e?.ts, hit = (text, topic) => text.startsWith(b._quote) && (topic || "") === (b._e?.topic || "");  // it quotes this question, in its label
      const sees = (text, topic, sent) => !ts || sent > ts || hit(text, topic), of = o => [o._e?.text ?? "", o._e?.topic];
      const own = owns.filter(o => sees(...of(o), o._sent)).pop(), later = own || (ownTs && ts < ownTs);
      const waiting = queuedMine.filter(x => sees(x.text, x.topic, x.ts));
      const pick = own ? (hit(...of(own)) ? own._mine : "") : waiting.find(x => hit(x.text, x.topic))?.text.slice(b._quote.length) ?? "";  // only the question it answers is marked
      if (later || waiting.length) { closeAsks(b, pick); b._q = !later; }
      else if (b._q && taken) { openAsks(b); b._q = false; }
    }
  }
  lockChoices();
}
const readOnly = (m, ot) => m?.state === "fired" || !!ot?.archived || !!ot?.unreadable;  // a chat that takes no messages
function lockChoices() {  // disabled, not only dimmed: Enter on a focused button must not send
  const ro = readOnly(members.find(m => m.name === current), teamOf(team));
  for (const f of $("log").querySelectorAll("fieldset.choice")) f.disabled = ro;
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
// What a drawn entry was drawn from, to tell what a later read of the log changes (reread).
const sigOf = e => `${e.ts}|${JSON.stringify([e.from, e.kind, e.topic ?? "", e.turn ?? "", e.pick ?? 0, e.text])}`;
// Talk's phrases and answers, kept in the assistant's chat (docs/dev/talk.md): one folded row a talk, found again by its id as the talk goes on,
// so a row that is open stays open and the lines are added where they belong by time. Not messages: no Reply, Pin, unread, answer tick or search hit.
// shortcut: the phrase count and span are of the lines drawn (Show older may add earlier ones); after a move's reread the row stays above the redrawn messages.
let seqHi = 0, seqLo = 0;  // a talk line's place in the log, to order lines of one second: later reads count up, Show older's count down
function talkLine(e, log, t) {
  const root = $("log");
  let row = [...root.querySelectorAll(".talk")].find(r => r.dataset.talk === e.talk);
  if (!row) {
    const note = el("p", "tk-fail"), del = h("button", { type: "button", class: "small danger", onclick: () => deleteTalk(row, del, note, t) }, "Delete this talk");
    row = h("details", { class: "entry talk", "data-talk": e.talk }, h("summary", null),
      el("p", "tk-note", "The assistant is told what was said before its next answer. Talk hears everyone in the room: pause Talk, or delete the talk, when others speak."),
      el("div", "tk-lines"), h("div", { class: "tk-acts" }, del, note));
    row._es = [];
    // a new row goes by the time of its first line among what is drawn (a reread may bring one older than the messages below); Show older's wrapper is read in order
    const after = log === root && [...root.children].find(n => (nodeEntry(n)?.ts ?? n._es?.[0].ts) > e.ts);
    let at = after || null;
    while (at?.previousElementSibling?.matches(".unread-line")) at = at.previousElementSibling;  // the unread line belongs to the node under it
    at ? at.before(row) : log.append(row);
  }
  if (row._stale) { row._es = []; row._stale = false; }  // a reread brings every line again; each line is one entry, however alike
  e._at ??= ++seqHi;
  row._es.push(e); row._es.sort((a, b) => a.ts < b.ts ? -1 : a.ts > b.ts ? 1 : a._at - b._at);
  const n = row._es.filter(x => x.from === "you").length;
  row.firstElementChild.textContent = `Talk ${time(row._es[0].ts, true)}–${time(row._es.at(-1).ts, true)} · ${n} ${n === 1 ? "phrase" : "phrases"}`;
  row.querySelector(".tk-lines").replaceChildren(...row._es.map(x => el("div", "tk-line", `${x.from === "you" ? "You (heard)" : whoOf(x.from)}: ${x.text}`)));
}
// A second click within 4 s deletes; a failure is said in the row, where the button was.
async function deleteTalk(row, del, note, t) {
  if (!del._arm) {
    del.textContent = "Delete this talk? Click again";
    del._arm = setTimeout(() => { del._arm = 0; del.textContent = "Delete this talk"; }, 4000);
    return;
  }
  clearTimeout(del._arm); del._arm = 0; del.disabled = true; note.textContent = "";
  try { await api("/api/talk-delete", { talk: row.dataset.talk }, t); row.remove(); }
  catch (err) { del.disabled = false; del.textContent = "Delete this talk"; note.textContent = `Couldn't delete: ${err.message}`; }
}
function draw(entries, log, name, t, fresh, unseenAfter = null) {  // unseenAfter: put the divider before the first answer newer than this
  for (const e of entries) {
    if (e.kind === "talk") { if (e.talk && name === "lead" && isAssistant(teamOf(t))) talkLine(e, log, t); continue; }
    const from = e.from === "you" ? " you" : e.from === name || e.from === "coteam" ? "" : " peer";
    if (e.kind === "block") {
      const [domain, cmd = ""] = e.text.split("\n"), box = el("div", "entry block");
      box._blk = { t, name, domain, cmd: cmd.replace(/^\w+: /, ""), ts: e.ts }; box._key = pinKey(e); box._sig = sigOf(e); box._core = coreOf(e);
      log.append(box); paintBlock(box);
      continue;
    }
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
    const via = viaMark(e);
    const box = h("div", { class: `entry ${e.kind}${from}`, style: author && `--hue: ${hueOf(author)}` },
      h("div", { class: "meta" }, h("span", { class: "who", "data-from": e.from }, who, via && " ", via), time(e.ts)),
      ["msg", "reply", "error"].includes(e.kind) && h("div", { class: "acts" }, h("button", { class: "reply-btn", type: "button", "aria-label": `Reply to ${who}`, onclick: () => setReply(sentName(e.from), e.text, e.topic) }, "Reply"),
        e.kind === "msg" && labelChip(e),  // shown while the chat has labels (CSS)
        h("button", { class: "pin-btn", type: "button", onclick: ev => togglePin(ev.currentTarget, e) }, "Pin")),
      ...report ? reportParts(report, e.text, e.ts) : parts.map(k => typeof k === "string" && ["msg", "reply", "error"].includes(e.kind) ? md(k, false, asking) : k), thumbs);
    if (asks.length) wireChoices(box, asks, sentName(e.from), e.text, name, t);
    if (e.from === "you" && e.kind === "msg" && !e.text.startsWith("[schedule] ")) { box._mine = parts[parts.length - 1]; box._sent = e.sent || e.ts; }  // without the quote, which repeats the options
    if (from === " peer" && ["msg", "reply"].includes(e.kind)) { foldPeer(box, log); if (name === "lead") box.classList.add("quiet"); }  // the lead reads member reports and summarises them; entries are drawn once, so the open state stays
    if (["msg", "reply", "error"].includes(e.kind)) tokenize(box, true, { team: t, member: name });  // after the fold, which would take `under` into it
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
}
// A plugin set or dropped its tokens: what is drawn, here and of the chats kept, takes them in place, so menus, open rows and
// a typed draft stay as they are, and the message being read stays where it is.
function retokenize() {
  const log = $("log"), top = log.getBoundingClientRect().top;
  const anchor = !pinned && log.offsetParent && [...log.children].find(n => n.getBoundingClientRect().bottom > top), y = anchor && anchor.getBoundingClientRect().top;
  for (const n of [log, ...[...saved.values()].flatMap(s => s.nodes)].flatMap(n => n === log ? [...n.children] : [n])) {
    if (!n.matches?.(".entry.msg, .entry.reply, .entry.error")) continue;
    untoken(n);
    tokenize(n, !n.classList.contains("draft"));
  }
  for (const n of document.querySelectorAll(".status .notes")) { untoken(n); tokenize(n, false); }
  // shortcut: the other chats kept in `saved` don't have their reading place held: switching a plugin is rare
  // shortcut: a hidden log (another tab) can't be measured, so a reader who had scrolled up may come back a few lines off
  if (pinned && log.offsetParent) toBottom();
  else if (anchor) { log.scrollTop += (anchor.getBoundingClientRect().top - y) / uiZoom(); lastTop = log.scrollTop; }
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
    const q = topicQuery();  // before the await: the filter may change meanwhile
    d = await api(`/api/log/${name}?limit=${WINDOW}&before=${oldest}${q}`);
    if (name !== current || t !== team || !btn.isConnected || view !== "team" || tab !== "chat") return;  // left meanwhile (a hidden log has no scroll position to keep)
  } while (movesSeen.get(key) !== was);  // a reread drew a move meanwhile: these lines are older than it, so ask again (from the same oldest)
  const top = btn.nextElementSibling, y = top?.getBoundingClientRect().top, w = h("div", { style: "display: contents" }), keep = lastIn;
  btn.after(w); lastIn = null;  // drawn in place (foldPeer measures there), in a wrapper that adds no box
  d.entries.forEach((e, i) => { e._at = seqLo - d.entries.length + i; }); seqLo -= d.entries.length;  // before every line read so far
  draw(d.entries, w, name, t, []);
  lastIn = keep;
  w.replaceWith(...w.childNodes);
  settleChoices(); drawChips();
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
const movesNow = () => { const m = members.find(m => m.name === current); return m?.deleted === undefined ? m?.moves : `${m.moves}/${m.deleted}`; };  // a deleted talk (the assistant's lead) is a change to the lines drawn too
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
  if (from) [...log.children].slice([...log.children].indexOf(group || from)).filter(n => !n.classList.contains("talk")).forEach(n => n.remove());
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
  const name = current, t = team, after = next, opened = openSeq, key = logKey, gen = movesNow(), re = rereadable(), from = oldest, q = topicQuery();
  try {
    const d = await api(`/api/log/${name}?${re ? `after=${oldest}` : after ? `after=${after}` : `limit=${WINDOW}`}${q}`);  // the first load: only the last WINDOW lines
    if (name !== current || t !== team || opened !== openSeq || after !== next) return;  // opened: left and came back meanwhile
    if (re && (oldest !== from || holding())) return;  // Show older, a selection or the menu came meanwhile: what was read starts from a line no longer the first
    const own0 = ownTs; if (d.mine > ownTs) ownTs = d.mine;
    const log = $("log"), was = pinned, first = next === 0, fresh = [], seenAt = since;
    if (first && d.start > 0) { oldest = d.start; log.prepend(h("button", { class: "small older", type: "button", onclick: guard(older) }, "Show older")); }
    if (first || re) movesSeen.set(key, gen);
    const had = log.querySelector(":scope > .unread-line");  // catchUp's, over what was drawn before
    // left above the view (New messages ↓, or a scroll to the bottom): this load doesn't go back to it
    const passed = had && had.getBoundingClientRect().top < log.getBoundingClientRect().top;
    let entries = d.entries, redo = [], restore;  // entries: the new ones; redo: what a move changed, drawn again first
    if (re) {  // talk entries aren't drawn boxes: not compared, and their rows stay, then take their lines from this read (a row with none is gone)
      for (const r of log.querySelectorAll(".talk")) r._stale = true;
      ({ redo, tail: entries, restore } = cut(d.entries.filter(e => e.kind !== "talk")) || { redo: [], tail: [] });
      entries = [...entries, ...d.entries.filter(e => e.kind === "talk")];
    }
    if (entries.length) draftBox?.remove();  // new entries go after the older ones, then the same draft node is put back last
    draw(redo, log, name, t, []);
    draw(entries, log, name, t, fresh, had ? null : since);
    if (re) [...log.querySelectorAll(".talk")].filter(r => r._stale).forEach(r => r.remove());
    restore?.();
    if (entries.length || redo.length || ownTs !== own0) { settleChoices(); drawChips(); if (redo.length) { drawPins(); if (was) toBottom(); } }
    const line = since !== null && !passed && log.querySelector(":scope > .unread-line");
    since = null;  // answers arriving while the chat is shown get no divider
    // shortcut: when the whole window is unseen, the first unread answer may be older than it: the divider goes on top and stays there after Show older
    if (line && first && d.start > 0 && entries[0].ts > seenAt) log.querySelector(":scope > .older").after(line);
    next = d.next;
    d.counts ? topicCounts.set(chatKey(t, name), d.counts) : topicCounts.delete(chatKey(t, name)); drawTopics();
    if (entries.length && (was || (line && !had))) {  // a reader who scrolled up from an earlier placement stays put
      toBottom();
      // the divider (unless all below it is in view), or else a message taller than the log, stops with its top in view
      const stop = line || (!first && fresh.find(b => b.offsetHeight > log.clientHeight));
      if (line && !log.offsetParent) lineWait = line;  // another tab is shown: nothing to measure yet
      else if (stop) showFrom(stop);
    } else if (entries.some(e => e.kind !== "talk")) { unseen = true; drawJump(); }  // not pinned (a talk going on, in the assistant's chat, doesn't ask to be read): say so, leave the log alone
    drawDraft(d.draft);
    readLog();  // a hidden log reads nothing, catchUp marks it once shown
    // For the assistant's hint (app.css): set only once loaded, while there is no message.
    log.toggleAttribute("data-nomsg", !topic && !log.querySelector(":scope > .msg") && !log.querySelector(":scope > .reply") && !log.querySelector(":scope > .older"));
    log.toggleAttribute("data-empty", !!topic && topic !== NONE && !log.firstElementChild);
    showThumbs();
  } finally {
    loadingLog = false;
    if (current !== name || team !== t || opened !== openSeq) poll(loadLog)();  // switched member mid-request: load the new one now, not on the next poll
  }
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
function quoteParts(text) {  // [quote block, rest] for a message that starts with "> " lines; a Reply's ("> [who]" first, a name Reply writes) is drawn as one line
  const lines = text.split("\n"); let n = 0;
  while (n < lines.length && lines[n].startsWith("> ")) n++;
  if (!n) return [text];
  const q = lines.slice(0, n).map(l => l.slice(2)), who = ["you", "coteam", sentName("lead"), ...members.flatMap(m => [m.display, m.name])].find(w => q[0] === `[${w}]`);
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
  const said = (words.length ? words : q.slice(1)).join(" ");
  const quote = el("div", who ? "quote reply" : "quote", who ? `${shownAs(who)}: ${said}` : q.join("\n"));
  if (who === "Assistant") quote.setAttribute("data-lead", said);  // for a rename (render)
  if (who) quote.title = q.slice(1).join("\n");  // the line is cut with an ellipsis
  return [quote, lines.slice(n).join("\n").replace(/^\n/, "")];
}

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
