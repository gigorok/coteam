// ---------- composer: drafts, sending, attachments, commands ----------
// Before you change this, read docs/dev/chat.md.
// `leave` tells the plugins the composer is no longer the human's for what they were doing: once each time an open composer changes or closes.
// plugLeave is the one place that emits it (composerWas: the composer was open and nobody has said so yet), so the several calls of one
// switch (a topic and a reply, a team and its draft, a Settings tab with no chat open) make one event or none; composerCheck, at each draw, sets it open again.
let composerWas = false;
function plugLeave() { if (composerWas) plugEmit("leave"); composerWas = false; }
function composerCheck() {
  const m = members.find(x => x.name === current), open = view === "team" && tab === "chat" && !!m && !readOnly(m, teamOf(team));
  if (open) composerWas = true; else plugLeave();
}
// Unsent text and files stay with the member they were written for. draftKey: whose are in the composer now.
// shortcut: memory only, a reload drops drafts; the reply-to quote is not kept (select clears it).
const drafts = new Map();
let draftKey = null;
function swapDraft(key) {
  if (key === draftKey) return;
  plugLeave();
  if (draftKey) drafts.set(draftKey, { text: $("msg").value, files: pending });
  const d = drafts.get(key);
  draftKey = key; $("msg").value = d?.text || ""; pending = d?.files || []; showChips(); $("cmds").hidden = true;
}

// A plugin's coteam.draft: the text goes into that chat's box, after what is there, and the chat opens. Nothing is sent.
function offerDraft(t, name, text) {
  // the open chat is judged by its own member: the assistant's too, which teams() leaves out, and never a shut box
  const here = view === "team" && t === team && name === current && members.find(m => m.name === name);
  if (here && readOnly(here, teamOf(t))) throw new Error("this chat is read-only");
  if (!here && !plugTeams().find(x => x.id === t)?.members.some(m => m.name === name)) throw new Error(`no member "${name}" in a team "${t}"`);
  // a dictation ends first, its words kept (`typed`: `leave` would drop them), or it would rewrite the box over the offered text
  plugEmit("typed");
  // shortcut: offered while a send of this chat is in flight, the sent text stays in the box (sendMessage clears only an unchanged one).
  const key = chatKey(t, name), add = was => [was, text].filter(Boolean).join("\n\n");
  if (key === draftKey) { $("msg").value = add($("msg").value); fit(); }  // already in the box, on screen or not
  else { const d = drafts.get(key); drafts.set(key, { text: add(d?.text), files: d?.files || [] }); }
  location.hash = `#/teams/${t}/chat/${name}`;
  setTimeout(() => $("msg").focus());  // once the route has shown that chat: the text is there to read and send
}

// Forget a draft, in the composer too: its member was fired, or its team archived (a restored team's lead is a new one).
function dropDraft(key) {
  drafts.delete(key); retrySpoken.delete(key);
  if (key === draftKey) { $("msg").value = ""; pending = []; showChips(); }
}
const dropTeamDrafts = t => [draftKey, ...drafts.keys()].forEach(k => k?.startsWith(`${t}/`) && dropDraft(k));

// Every /api/say from the page: the plugins' `send` handlers add their fields (`plugins: {id: {...}}`, nothing when none gave any) and `sent` says how it ended.
// by: where it came from (form, choice, palette, compact).
async function postSay(by, body, t) {
  const info = { by, team: t, member: body.name, topic: body.topic || "", text: body.text };
  const extra = plugFields(info);
  try { await inRunQ(() => api("/api/say", { ...body, ...extra }, t)); }
  catch (e) { plugEmit("sent", { ...info, ok: false, error: e.message }); throw e; }
  plugEmit("sent", { ...info, ok: true });
}
// The one way a message is sent (the composer and the Cmd+K palette).
// topic: an id, "" for no label by choice, or none: the member picks (a Reply or a choice's answer is labelled like the entry it answers).
// spoken: the plugin that sent it from what it heard (coteam.submit()); the personal assistant's lead gets it as `via`, which makes its prompt say so.
async function sendTo(t, name, text, files = [], topic, by = "palette", spoken = null) {
  await postSay(by, { name, text, files, ...typeof topic === "string" && { topic }, ...spoken && t === "assistant" && name === "lead" && { via: spoken } }, t);
}

let spokenBy = null;  // while a plugin's coteam.submit() runs: its id (read once, at the start of sendMessage)
const retrySpoken = new Map();  // draft key -> {text, by} of a spoken send that failed: sent again unchanged by hand, it is still spoken. Any edit or other send of that draft ends it
const inputs = new Map();  // draft key -> input events so far: a send that fails after one was made restores no spoken mark
// the draft was edited by hand (the box's input event): a failed spoken send is no longer what the box holds
function spokenEdited() {
  inputs.set(draftKey, (inputs.get(draftKey) || 0) + 1);
  const r = retrySpoken.get(draftKey); if (r && r.text !== $("msg").value.trim()) retrySpoken.delete(draftKey);
}
let sending = false;  // the text clears only once the server answers: a second Enter meanwhile must not send it again
$("say").onsubmit = guard(async ev => {
  ev.preventDefault();
  if (!$("msg").value.trim() && !pending.length) return;
  if (sending) return;
  sending = true;
  try { await sendMessage(); } finally { sending = false; }
});
async function sendMessage() {
  const name = current, t = team, key = draftKey, typed = $("msg").value, sent = [...pending], reply = replyTo;  // the page may switch, and the draft change, meanwhile
  let text = $("msg").value.trim();
  const retry = retrySpoken.get(key); retrySpoken.delete(key);
  const spoken = spokenBy || (retry?.text === text ? retry.by : null);
  const edits = inputs.get(key) || 0;
  const failed = e => { if (spoken && (inputs.get(key) || 0) === edits) retrySpoken.set(key, { text: typed.trim(), by: spoken }); return e; };
  if ((!text && !sent.length) || !name) return;
  // a reply is labelled like its entry (a command quotes nothing, so isn't one), else by the composer's Label: a filter's label, or what you picked
  const rev = pickRev;  // the pick this send consumes: a later pick, even to the same value, is the next message's
  const into = reply && !text.startsWith("/") ? topicOf(reply.topic)?.id ?? "" : composerLabel();  // a label of this chat, closed or not; "" no label (a reply to an unlabelled entry too); null auto
  if (replyTo && !text.startsWith("/") && text) text = quoted(replyTo, text);
  let files;
  try {
    if (sent.reduce((n, f) => n + f.size, 0) > 25 * 2 ** 20) throw new Error("files are over 25 MB");
    files = await Promise.all(sent.map(async f => ({ name: f.name, data: await b64(f) })));
  } catch (e) {  // no `send` came: `sent` says it failed, with the fields a postSay one has
    plugEmit("sent", { by: "form", team: t, member: name, topic: into || "", text, ok: false, error: e.message });
    throw failed(e);
  }
  try { await sendTo(t, name, text, files, into, "form", spoken); } catch (e) { throw failed(e); }
  // take out only what was sent: text or files added since stay
  const here = draftKey === key, d = here ? { text: $("msg").value, files: pending } : drafts.get(key);
  const left = d && { text: d.text === typed ? "" : d.text, files: d.files.filter(f => !sent.includes(f)) };
  if (here) {
    $("msg").value = left.text; pending = left.files; fit(); $("cmds").hidden = true; showChips();
    if (replyTo === reply) { replyTo = null; setReply(); }  // sent, not cancelled: a conversation goes on
    toBottom();
  } else if (left) drafts.set(key, left);
  if (pickRev === rev && current === name && team === t) { labelPick = undefined; drawLabelBtn(); }  // the pick is for one message: not the next one's, picked while this was out
  loadLog();
  loadMembers();
}

// Reply: the original travels as leading "> " lines of the message text; there is no thread model.
let replyTo = null;
function setReply(who, text, id) {  // id: the entry's topic, where the answer to it goes, from All too
  if (who || replyTo) plugLeave();  // a plugin's work was meant for the old target
  replyTo = who ? { ...replyRef(who, text), topic: id } : null;
  const into = who && topicOf(id)?.name;  // the label the answer will carry
  $("replyto").replaceChildren(...(replyTo ? [el("span", "", `Replying to ${shownAs(who)}${into ? ` in ${into}` : ""}: ${first(brief(replyTo.text)).slice(0, 120)}`),
    h("button", { type: "button", "aria-label": "Cancel reply", onclick: () => { setReply(); $("msg").focus(); } }, "×")] : []));
  if (replyTo) $("msg").focus();
}
function replyRef(who, text) {  // a reply to a reply quotes its own words, not the older quote
  const [old, own] = quoteParts(text);
  return { who, text: old?.className === "quote reply" && own ? own : text };
}
function quoted(r, text) {  // shortcut: cuts at 300 characters, not at a word
  const q = r.text.length > 300 ? r.text.slice(0, 300) + "…" : r.text;
  return [`[${r.who}]`, ...q.split("\n")].map(l => "> " + l).join("\n") + "\n\n" + text;
}

// The composer's label: "Label: auto ▾". Unpicked it is the filter's label ("No label" under that one), else auto, or No label while the chat's
// auto switch is off. labelPick: undefined (unpicked), null (auto), "" (No label) or an id; one message's, dropped by openChat and a send.
let labelPick, pickRev = 0;  // pickRev: bumped by every pick and reset
const filterLabel = () => topic === NONE ? "" : topic || undefined;  // undefined: All
function composerLabel() {  // what the next message carries: an id, "" or null (the member picks)
  const m = members.find(x => x.name === current), auto = m?.auto_label !== false;
  const ok = labelPick === "" || (labelPick === null && auto) || (typeof labelPick === "string" && labelPick && topicOf(labelPick));
  if (ok) return labelPick;
  return filterLabel() ?? (auto ? null : "");
}
// The CLI's guess at the next prompt, shown as the empty composer's placeholder; Tab takes it. It is the chosen label's (your pick, else the
// filter); under All, or with "auto" picked, the newest of any.
function drawSuggestion() {
  const m = members.find(x => x.name === current), label = labelPick !== undefined && composerLabel() === labelPick ? labelPick : filterLabel();
  suggestion = m && !m.busy && !m.queued ? (typeof label === "string" ? m.suggestions?.[label] : m.suggestion) || "" : "";
  if ($("msg").placeholder !== hint()) fit();  // not on every poll: refitting would jump a scrolled box
}
function drawLabelBtn() {
  drawSuggestion();
  const m = members.find(x => x.name === current), btn = $("lblbtn"), list = topicsOf(current), ro = !m || readOnly(m, teamOf(team));
  btn.hidden = ro || !list.length;
  if (btn.hidden) return;
  const now = composerLabel(), x = topicOf(now);
  btn.replaceChildren(el("span", "", "Label: "), el("b", "", now === null ? "auto" : x?.name ?? "No label"), el("span", "", " ▾"));
  btn.title = "The label of your next message";
}
$("lblbtn").onclick = ev => {
  const m = members.find(x => x.name === current), now = composerLabel(), set = v => () => { labelPick = v; pickRev++; drawLabelBtn(); $("msg").focus(); };
  const row = (v, name, dot) => menuRow(set(v), h("span", { class: "g" }, v === now ? "✓" : ""), dot, el("span", "tn", name));
  fillMenu(ev.currentTarget, [el("div", "hd", "Label of your next message"), ...m?.auto_label !== false ? [row(null, `Auto: ${nameOf(current)} picks`, h("i", { class: "tp-dot", style: "background: none" }))] : [],
    ...topicsOf(current).filter(x => !x.closed || x.id === now).map(x => row(x.id, x.name, dotEl(x.id))), row("", "No label", dotEl(""))]);
};

// The composer's tool row and the line under it: this member's model and effort, context used, folder, branch, sandbox.
const folderOf = m => m.branch ? "worktree" : m.repo ? m.workdir : "team folder";
function drawTools(m, ot) {
  const run = $("runbtn"), ring = $("ctxring"), c = m?.context, cut = c?.limit || c?.window;
  run.hidden = !m; ring.hidden = !c;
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
  const own = isAssistant(ot);  // its folder and branch are none of the human's business: the sandbox line stays
  $("under").replaceChildren(...(m ? [!own && h("span", { title: m.workdir }, folderOf(m)), !own && m.branch && h("span", { title: m.branch }, m.branch),
    ot && h("span", {}, ot.allow_domains ? "sandbox on" : "no sandbox")].filter(Boolean) : []));
}
// Context used, in words: for the ring's tooltip and its panel.
function ctxText(m) {
  const c = m.context, cut = c.limit || c.window, n = x => x.toLocaleString("en-US");
  return { pct: cut ? Math.min(100, Math.round(c.tokens / cut * 100)) : 0, count: cut ? `${n(c.tokens)} of ${n(cut)} tokens` : `${n(c.tokens)} tokens`,
    note: cut ? m.cli !== "claude" ? "The context window" : "Compacts automatically at this size" : "" };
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
    ...effortIgnored(row.cli, set) ? [el("p", "muted", `${effortIgnored(row.cli, set)}.`)] : [],
    el("p", "", `Applies from ${row.display}'s next turn.`));
  if (had) (pop.querySelector(`[data-key="${had}"]`) || pop.querySelector("button:not(:disabled)"))?.focus();  // "clear" and an expired Switch go
}
// What the context ring says, with a button that sends /compact as the message box would (Codex's exec and agy's headless turn have no such command).
function drawCtx() {
  const pop = $("ctxpop"), name = pop._name, t = pop._team, m = members.find(x => x.name === name);
  if (!m?.context) return closePanels();
  const { pct, count, note } = ctxText(m), band = ctxBand(m.context), off = $("runbtn").disabled;  // read-only, like the model button
  const sig = JSON.stringify([count, note, m.cli, off]);
  if (sig === pop._sig) return;
  pop._sig = sig;
  const had = pop.contains(document.activeElement) && document.activeElement !== pop;
  pop.replaceChildren(...[h("h3", {}, "Context"), note && h("p", { class: `big${band ? ` ctx-${band}` : ""}` }, `${pct}% used`), el("p", "", count),
    note && el("p", "muted", `${note}.`), m.cli === "claude" && h("button", { type: "button", disabled: off,
      title: "Sends /compact. While the member is working, it waits in the queue", onclick: guard(async () => {
        closePanels(); $("ctxring").focus();  // closed first: a second click can't send it twice
        await postSay("compact", { name, text: "/compact", files: [], ...typeof filterLabel() === "string" && { topic: filterLabel() } }, t);  // under a filter it gets the filter's label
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
  const short = $("msg").clientWidth < 480, own = isAssistant(teamOf(team));  // the hint has a short form when narrow
  const base = (short ? MSG_SHORT : MSG_HINT).replace(own ? ", @ members" : "", "");  // it has no members to mention
  return base;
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
  spokenEdited(); plugEmit("typed");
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

let modelList = { cli: {} };  // /api/models
