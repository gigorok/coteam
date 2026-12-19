// Before you change this, read docs/dev/topics.md.
// ---------- labels (the code says topic) ----------
// A label sorts one member's chat (the member's `topics` in /api/members); the member has one session and memory. It is on your messages and their answers; the tabs only filter the chat you read, All shows it whole. The composer, its draft and the unread mark are the chat's, not a tab's.
let naming = null, tpInput = null;  // naming: {busy} while a new label is being named (renaming is the Edit labels dialog's)
const topicCounts = new Map();  // chatKey(team, name) -> the server's {all, none, by: {id: n}} from the last read of that chat
const dotOf = id => `hsl(${HUES[parseInt(id.slice(0, 4), 16) % HUES.length]} 62% 52%)`;  // a label's colour, from its id as a member's from its name
const NONE = "none";  // the filter for messages with no label (an id is 8 hex)
const topicsOf = name => members.find(m => m.name === name)?.topics || [];
const topicOf = id => topicsOf(current).find(x => x.id === id);  // of the chat shown; none for another member's id on a line
const chatKey = (t, name, id) => id ? `${t}/${name}/${id}` : `${t}/${name}`;
const topicQuery = () => topic ? `&topic=${topic}` : "";
function openTopic(id) {  // id: "", a label or NONE
  if (!current) return;
  if (id !== topic) openChat(current, id);
  else if (naming) { naming = null; drawTopics(); }
}

const nodeEntry = n => (n.classList.contains("tools") ? n.children[1] : n)?._e;  // of a node in #log; a tool group gives its first

function startNaming() {
  naming = {};
  tpInput = h("input", { maxlength: "80", placeholder: "Label name", "aria-label": "Label name (Enter saves, Escape cancels)", autocomplete: "off", onkeydown: ev => {
    if (ev.key === "Escape") { ev.preventDefault(); endNaming(); }
    else if (ev.key === "Enter" && !ev.isComposing) { ev.preventDefault(); guard(saveName)(); }
  } });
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
  // shortcut: a server error still says "topic" (e.g. "no such topic"); back's step 4 words them as labels
  try { r = await api("/api/topic", { member: name, name: text }, t); }
  catch (e) { n.busy = false; throw e; }
  const m = members.find(m => m.name === name);
  if (naming === n && m) {  // else the chat was left meanwhile
    naming = null;
    // shown at once; the next poll brings the server's
    m.topics = [...m.topics || [], { id: r.id, name: text, member: name, created: "", closed: null }];
    openTopic(r.id); $("msg").focus();
  }
  await loadMembers();
}
async function setClosed(id, closed) { await api("/api/topic", { id, closed }, team); await loadMembers(); }

// The menu is a popover: the browser toggles it from its button (popovertarget) and closes it on Escape or a click outside.
let menuFor = null;  // the button the open menu hangs from
function fillMenu(btn, items) {
  const menu = $("tp-menu"), r = btn.getBoundingClientRect(), z = uiZoom();
  menuFor = btn;
  menu.replaceChildren(...items);
  menu.style.left = `${Math.max(8, Math.min(r.left / z, document.documentElement.clientWidth / z - 278))}px`;
  menu.style.top = `${r.bottom / z + 4}px`;
}
// Once it is shown (it has a height only then): above its button when below is too small and above is larger, scrolling if neither fits.
$("tp-menu").addEventListener("toggle", ev => {
  if (ev.newState !== "open" || !menuFor?.isConnected) return;
  const menu = ev.target, r = menuFor.getBoundingClientRect(), z = uiZoom(), vh = window.innerHeight / z;
  const below = vh - r.bottom / z - 12, above = r.top / z - 12;
  menu.style.maxHeight = "";
  const up = menu.offsetHeight > below && above > below, room = Math.max(120, up ? above : below);
  const cap = Math.min(room, vh * 0.6);
  menu.style.maxHeight = `${cap}px`;
  if (up) menu.style.top = `${Math.max(8, r.top / z - 4 - Math.min(menu.offsetHeight, cap))}px`;
});
const menuRow = (run, ...kids) => h("button", { class: "row", type: "button", onclick: () => { $("tp-menu").hidePopover(); run(); } }, ...kids);
const topicRow = x => menuRow(() => { openTopic(x.id); focusTab(); }, el("span", `tn${x.closed ? " muted" : ""}`, x.name),
  el("span", "when", String(topicCounts.get(chatKey(team, current))?.by[x.id] ?? "")));

// The row under the chat's head: "Show", a chip per filter (All, the open labels, No label) with its count, + New label, Edit labels. A chip only changes what you read.
function drawTopics() {
  const m = members.find(x => x.name === current), ro = !m || readOnly(m, teamOf(team)), list = topicsOf(current);
  const strip = $("topics"), counts = topicCounts.get(chatKey(team, current)), n = id => counts ? (id === "" ? counts.all : id === NONE ? counts.none : counts.by[id] ?? 0) : null;
  $("log").classList.toggle("has-topics", !!list.length);  // the chips show only where the chat has labels
  strip.hidden = !list.length && !naming;
  $("tp-new").hidden = ro || !strip.hidden;
  composerCheck(); drawLabelBtn();
  const [a, b] = $("tp-empty").querySelectorAll("span");
  a.textContent = b.textContent = m ? nameOf(m.name) : "";
  const k = JSON.stringify([team, current, topic, !!naming, ro, strip.clientWidth, counts, list.map(x => [x.id, x.name, x.closed])]);
  if (strip.dataset.k === k) return;  // polls redraw only on a change
  strip.dataset.k = k;
  if (strip.hidden) return strip.replaceChildren();
  const at = document.activeElement, had = strip.contains(at) && (at === tpInput ? "input" : at.dataset.f);
  const wasLast = strip.dataset.last;  // the last chip More held
  const button = (cls, f, props, ...kids) => h("button", { class: cls, type: "button", "data-f": f, ...props }, ...kids);
  const input = () => h("span", { class: "tp on" }, tpInput);
  const chip = (id, name, dot, ...more) => {  // dot: a label's colour, NONE for the ring, none for All
    const on = id === topic, c = n(id);
    return button(`tp${on ? " on" : ""}`, id || "all", { title: id === "" ? "The whole chat" : name, "aria-current": on ? "true" : null, onclick: () => openTopic(id) },
      dot ? h("i", { class: `tp-dot${dot === NONE ? " none" : ""}`, style: dot === NONE ? "" : `background:${dot}` }) : null, el("span", "tn", name), c === null ? null : el("span", "tp-n", String(c)), ...more);
  };
  const open = list.filter(x => !x.closed || x.id === topic), closed = list.filter(x => x.closed && x.id !== topic), tabs = new Map();
  for (const x of open) {
    tabs.set(x.id, chip(x.id, x.name, dotOf(x.id), x.closed ? el("span", "tp-tag", "archived") : null));
  }
  const hidden = [];
  let tight = false;  // too narrow even so: "+ New label" is the first entry of More
  const more = button("tp aux", "more", { popovertarget: "tp-menu", onclick: ev => fillMenu(ev.currentTarget, [...tight ? [menuRow(() => startNaming(), "+ New label")] : [], ...hidden.map(topicRow),
    ...closed.length ? [el("div", "hd", "Archived"), ...closed.map(topicRow)] : []]) });
  const label = () => {
    more.hidden = !hidden.length && !closed.length && !tight;
    more.textContent = hidden.length ? `${hidden.length} more ▾` : closed.length ? "Archived ▾" : "More ▾";
  };
  label();
  const edit = button("tp aux edit", "edit", { onclick: openLabelsDialog }, "Edit labels");
  const show = el("span", list.length ? "tp-show" : "tp-hint", list.length ? "Show" : "Labels sort this chat's messages, yours and their answers, such as a feature or a release. Name the first one (Enter adds it):");
  const newField = naming ? input() : null;
  const newBtn = ro || !list.length || naming ? null : button("tp aux", "new", { onclick: () => startNaming() }, "+ New label");
  strip.replaceChildren(...[show,
    ...list.length ? [chip("", "All"), ...tabs.values()] : [], newField,
    ...list.length ? [chip(NONE, "No label", NONE)] : [], more, newBtn, list.length && !ro ? edit : null].filter(Boolean));
  // What doesn't fit goes into the menu, the oldest first; the open chip stays, unless a new label's field is being typed in: it takes the room.
  const spare = open.filter(x => (x.id !== topic || newField)).sort((p, q) => p.created.localeCompare(q.created));
  // + 1: at a zoomed interface size WebKit can round scrollWidth 1px above clientWidth with all the room free
  while (strip.scrollWidth > strip.clientWidth + 1 && spare.length) {
    const x = spare.shift();
    tabs.get(x.id).remove(); hidden.push(x); label();
  }
  // still too wide (a long open label, a narrow chat): "Show" goes, "+ New label" moves into More, then the open chip gives way with its
  // name ellipsized, so More and Edit labels stay in reach. shortcut: below ~430 px of row Edit labels is clipped; a narrower column needs a wrapped row
  const tooWide = () => strip.scrollWidth > strip.clientWidth + 1;
  if (list.length && tooWide()) show.remove();
  if (newBtn && tooWide()) { newBtn.remove(); tight = true; label(); }
  // the open chip, and the new label's naming field, take what is left
  if (tooWide()) for (const c of [tabs.get(topic), newField]) if (c) Object.assign(c.style, { flexShrink: 1, minWidth: "96px" });
  hidden.sort((p, q) => list.indexOf(p) - list.indexOf(q));
  strip.dataset.last = hidden.at(-1)?.id || "";
  const tabAt = f => strip.querySelector(`[data-f="${CSS.escape(f)}"]`);
  // a hidden More takes no focus: the chip that was in it, or All
  if (had) (had === "input" ? tpInput : (had !== "more" && tabAt(had)) || (!more.hidden && more) || tabAt(wasLast || "all"))?.focus({ preventScroll: true });
}
// "Edit labels": one dialog for the chat's whole list: rename in place, the count, Archive/Restore, Delete (a second click confirms) and the
// member's auto switch. It is drawn again after each change; a members poll doesn't touch it (shortcut: it can show a name that another tab renamed).
let sure = null, dlgError = "", addDraft = "";  // addDraft: the typed new name, kept through redraws until Add succeeds  // sure: the id whose Delete waits for its second click; dlgError: what the last call said (shown in the dialog, which hides #err)
$("lbl-dlg").addEventListener("close", () => ($("topics").querySelector('[data-f="edit"]') || $("tp-new")).focus({ preventScroll: true }));  // its opener may have been drawn again
function openLabelsDialog() {
  const dlg = $("lbl-dlg");
  sure = null; dlgError = ""; addDraft = ""; drawLabelsDialog(); dlg.showModal(); dlg.querySelector(".primary")?.focus();  // not in a name field, where a stray key would rename
}
function drawLabelsDialog() {
  const dlg = $("lbl-dlg"), m = members.find(x => x.name === current), list = topicsOf(current), by = topicCounts.get(chatKey(team, current))?.by || {};
  const k = document.activeElement, key = dlg.contains(k) && k.dataset.k;  // the control that has focus is found again by its key after the redraw
  // a failed call (a label already gone, say) is said here and the list read again: the row it was about is stale
  const act = f => async () => {
    dlgError = ""; sure = null;
    try { await f(); } catch (e) { dlgError = e.message; }
    try { await loadMembers(); } catch (e) { dlgError ||= e.message; }
    drawLabelsDialog();
  };
  const row = x => {
    const shut = !!x.closed, field = h("input", { class: "lbl-name", "data-k": `name:${x.id}`, maxlength: "80", "aria-label": `Name of ${x.name}`, autocomplete: "off", onkeydown: ev => { if (ev.key === "Enter" && !ev.isComposing) { ev.preventDefault(); field.blur(); } },
      onchange: act(async () => { const t = field.value.trim(); if (t && t !== x.name) await api("/api/topic", { id: x.id, name: t }, team); }) });
    field.value = x.name;
    const c = by[x.id], del = sure === x.id;
    return h("div", { class: "lbl-row" }, h("i", { class: "tp-dot", style: `background: ${shut ? "var(--muted)" : dotOf(x.id)}` }), field,
      el("span", "lbl-n", c === undefined ? "" : `${c} message${c === 1 ? "" : "s"}`),
      h("button", { type: "button", "data-k": `arch:${x.id}`, onclick: act(() => setClosed(x.id, !shut)) }, shut ? "Restore" : "Archive"),
      h("button", { type: "button", class: "danger", "data-k": `del:${x.id}`, onclick: del ? act(() => api("/api/topic", { id: x.id, delete: true }, team)) : () => { sure = x.id; dlgError = ""; drawLabelsDialog(); } }, del ? "Delete it?" : "Delete"));
  };
  const open = list.filter(x => !x.closed), shut = list.filter(x => x.closed);
  const add = h("input", { class: "lbl-name", "data-k": "add", maxlength: "80", placeholder: "New label", "aria-label": "New label", autocomplete: "off", oninput: () => { addDraft = add.value; } });
  add.value = addDraft;
  const make = act(async () => { const t = add.value.trim(); if (t) { await api("/api/topic", { member: current, name: t }, team); addDraft = ""; } });
  add.onkeydown = ev => { if (ev.key === "Enter" && !ev.isComposing) { ev.preventDefault(); make(); } };
  const auto = h("input", { type: "checkbox", id: "lbl-auto", "data-k": "auto", onchange: act(() => api("/api/topic-auto", { name: current, on: auto.checked }, team)) });
  auto.checked = m?.auto_label !== false;
  dlg.replaceChildren(h("h2", { id: "lbl-h" }, "Labels of this chat"), h("p", { class: "muted" }, `A label is a tag on your message and its answer. It only sorts what you read: ${nameOf(current)} still sees the whole chat.`),
    ...dlgError ? [h("p", { class: "ferr", role: "alert" }, dlgError)] : [],
    h("div", { class: "lbl-list" }, ...open.map(row), h("div", { class: "lbl-row" }, h("i", { class: "tp-dot none" }), add, h("span"), h("button", { type: "button", "data-k": "addbtn", onclick: make }, "Add"))),
    ...shut.length ? [el("p", "lbl-hd muted", `Archived: out of the filter, and ${nameOf(current)} no longer picks them`), h("div", { class: "lbl-list" }, ...shut.map(row))] : [],
    h("label", { class: "lbl-auto", for: "lbl-auto" }, auto, h("span", {}, h("b", {}, `${nameOf(current)} labels new messages itself`),
      el("small", "muted", "It picks one of these labels when it clearly fits, and never makes a new one. You can change its pick on any message."))),
    h("div", { class: "actions" }, h("button", { type: "button", class: "primary", "data-k": "done", onclick: () => dlg.close() }, "Done")));
  if (key) (dlg.querySelector(`[data-k="${CSS.escape(key)}"]`) || dlg.querySelector(".primary")).focus({ preventScroll: true });  // a deleted row's control: Done
}
$("tp-new").onclick = () => startNaming();
new ResizeObserver(() => drawTopics()).observe($("topics"));  // a new width: fit the tabs again

// Read = drawn: the chat's one mark (the tree's and the dashboard's dot) goes up to the last answer drawn, in a filter too.
function readLog() {
  if (!current || !$("log").offsetParent) return;
  const last = [...$("log").children].filter(n => n._answer).at(-1);
  if (last) markSeen(team, current, last._answer);
}

// The label on a message of yours (no menu on one that has no turn to move: an older log's): a dot and its name, dashed with "auto" while it is the member's pick, a quiet "+ Label" for none.
// Its menu moves the message and every line of its answer (by its turn); "New label…" makes a label and moves it there.
const dotEl = id => h("i", { class: `tp-dot${id ? "" : " none"}`, style: id ? `background: ${dotOf(id)}` : null });
function labelChip(e) {
  if (e.from !== "you" && (e.from === current || e.from === "coteam")) return null;  // the member's own answers and coteam's notes carry none; a peer's message shows its label
  const m = members.find(m => m.name === current);
  // an archived team's or a fired member's chat, and an automation's message (the "[schedule] " prefix, schedules.py), show the label and can't change it
  const x = topicOf(e.topic), auto = e.pick?.by === "auto" && x, mine = e.from === "you" && e.incoming && e.turn && !e.text.startsWith("[schedule] ") && m && !readOnly(m, teamOf(team));
  const kids = x ? [dotEl(x.id), el("span", "tn", x.name), auto ? el("span", "auto", "auto") : null] : ["+ Label"];
  const cls = `lb-btn${x ? "" : " none"}${auto ? " auto" : ""}`;
  const key = JSON.stringify([x?.id, x?.name, auto, !!mine, topicsOf(current).map(t => [t.id, t.name, t.closed]), e.pick?.auto]);
  if (!mine) return x ? h("span", { class: `${cls} static`, "data-k": key }, ...kids) : null;
  return h("button", { class: cls, type: "button", popovertarget: "tp-menu", "aria-label": `Label of this message: ${x?.name ?? "none"}`, "data-k": key,
    onclick: ev => fillMenu(ev.currentTarget, labelRows(e)) }, ...kids);
}
// Names changed, a label closed or the pick moved: the chips are made again, only where their key differs.
function drawChips() {
  for (const n of $("log").children) {
    const e = n._e, old = n.querySelector?.(".lb-btn");
    if (!e || e.kind !== "msg") continue;
    const c = labelChip(e);
    if (c && old) {
      if (old.dataset.k === c.dataset.k) continue;
      old.replaceWith(c);
      if (menuFor === old && $("tp-menu").matches(":popover-open")) { $("tp-menu").hidePopover(); c.focus?.({ preventScroll: true }); }  // its menu is stale now
    }
    else if (c) n.querySelector(".acts")?.prepend(c);
    else old?.remove();
  }
}
function labelRows(e) {
  const here = topicOf(e.topic)?.id || "", pickName = topicOf(e.pick?.auto || (e.pick?.by === "auto" ? e.topic : ""))?.name;
  const row = (id, name) => menuRow(guard(() => moveTurn(e, id)), h("span", { class: "g" }, id === here ? "✓" : ""), dotEl(id), el("span", "tn", name));
  let busy = false;
  const field = h("input", { class: "tp-new", placeholder: "New label…", maxlength: "80", "aria-label": "New label (Enter makes it and puts it on this message)", autocomplete: "off", onkeydown: guard(async ev => {
    if (ev.key !== "Enter" || ev.isComposing || !field.value.trim()) return;
    ev.preventDefault();
    if (busy) return;  // a second Enter must not make it twice
    busy = true;
    try {
      const t = team, name = current, text = field.value.trim().toLowerCase();
      // a name this chat has (open or archived, any case) is that label: a retry after a failed move, or a typo of an existing one, makes no twin
      const id = topicsOf(name).find(x => x.name.toLowerCase() === text)?.id ?? (await api("/api/topic", { member: name, name: field.value.trim() }, t)).id;
      await api("/api/move", { name, turn: e.turn, topic: id }, t);
      $("tp-menu").hidePopover();
      await loadMembers(); loadLog();
    } finally { busy = false; }
  }) });
  return [el("div", "hd", "Label of this message and its answer"), ...topicsOf(current).filter(x => !x.closed || x.id === here).map(x => row(x.id, x.name)), row("", "No label"),
    h("div", { class: "tp-field" }, field), pickName ? el("div", "tp-note", `${nameOf(current)} picked ${pickName}. A label you choose stays.`) : null].filter(Boolean);
}
async function moveTurn(e, id) {
  if (id === (topicOf(e.topic)?.id || "")) return;
  await api("/api/move", { name: current, turn: e.turn, topic: id }, team);
  await loadMembers(); loadLog();  // the new moves number: the log is read again
}
