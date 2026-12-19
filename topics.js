// Before you change this, read docs/dev/topics.md.
// ---------- labels (the code says topic) ----------
// A label sorts one member's chat (the member's `topics` in /api/members); the member has one session and memory. It is on your messages and their answers; the tabs only filter the chat you read, All shows it whole. The composer, its draft and the unread mark are the chat's, not a tab's.
let naming = null, tpInput = null;  // naming: {id} of the label being renamed, id "" for a new one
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
    const sep = p?.classList.contains("tsep") ? p : null, label = id === at ? null : x ? x.name : "No label";
    at = id;
    if (label === null) sep?.remove();
    else if (sep?.textContent !== label) {
      const line = h("div", { class: "tsep" }, x ? h("button", { type: "button", title: "Show this label", onclick: () => openTopic(id) }, label) : el("span", "", label));
      sep ? sep.replaceWith(line) : n.before(line);
    }
  }
}

function startNaming(x) {  // x: the topic to rename; none: a new one
  naming = { id: x?.id || "" };
  tpInput = h("input", { maxlength: "80", placeholder: "Label name", "aria-label": "Label name (Enter saves, Escape cancels)", autocomplete: "off", onkeydown: ev => {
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
  // shortcut: a server error still says "topic" (e.g. "no such topic"); back's step 4 words them as labels
  try { r = await api("/api/topic", n.id ? { id: n.id, name: text } : { member: name, name: text }, t); }
  catch (e) { n.busy = false; throw e; }
  const m = members.find(m => m.name === name);
  if (naming === n && m) {  // else the chat was left meanwhile
    naming = null;
    if (n.id) { const x = topicOf(n.id); if (x) x.name = text; drawTopics(); focusTab(); }
    else {  // shown at once; the next poll brings the server's
      m.topics = [...m.topics || [], { id: r.id, name: text, member: name, created: "", closed: null }];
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
const topicRow = x => menuRow(() => { openTopic(x.id); focusTab(); }, el("span", `tn${x.closed ? " muted" : ""}`, x.name),
  el("span", "when", String(topicCounts.get(chatKey(team, current))?.by[x.id] ?? "")));

// The row under the chat's head: "Show", a chip per filter (All, the open labels, No label) with its count, + New label, Edit labels. A chip only changes what you read.
function drawTopics() {
  const m = members.find(x => x.name === current), ro = !m || readOnly(m, teamOf(team)), list = topicsOf(current);
  const strip = $("topics"), counts = topicCounts.get(chatKey(team, current)), n = id => counts ? (id === "" ? counts.all : id === NONE ? counts.none : counts.by[id] ?? 0) : null;
  $("log").classList.toggle("has-topics", !!list.length && !ro);  // the Move buttons show only where there is a topic to move to
  strip.hidden = !list.length && !naming;
  $("tp-new").hidden = ro || !strip.hidden;
  composerCheck();
  const [a, b] = $("tp-empty").querySelectorAll("span");
  a.textContent = b.textContent = m ? nameOf(m.name) : "";
  const k = JSON.stringify([team, current, topic, naming?.id, ro, strip.clientWidth, counts, list.map(x => [x.id, x.name, x.closed])]);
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
    if (naming?.id === x.id) { tabs.set(x.id, input()); continue; }
    tabs.set(x.id, chip(x.id, x.name, dotOf(x.id), x.closed ? el("span", "tp-tag", "closed") : null));
  }
  const hidden = [];
  let tight = false;  // too narrow even so: "+ New label" is the first entry of More
  const more = button("tp aux", "more", { popovertarget: "tp-menu", onclick: ev => fillMenu(ev.currentTarget, [...tight ? [menuRow(() => startNaming(), "+ New label")] : [], ...hidden.map(topicRow),
    ...closed.length ? [el("div", "hd", "Closed"), ...closed.map(topicRow)] : []]) });
  const label = () => {
    more.hidden = !hidden.length && !closed.length && !tight;
    more.textContent = hidden.length ? `${hidden.length} more ▾` : closed.length ? "Closed ▾" : "More ▾";
  };
  label();
  // Edit labels, until its dialog (F4): the rename and close the tabs' ⋯ menu had
  const edit = button("tp aux edit", "edit", { popovertarget: "tp-menu", onclick: ev => fillMenu(ev.currentTarget, list.flatMap(x =>
    [menuRow(() => startNaming(x), `Rename ${x.name}`), menuRow(guard(() => setClosed(x.id, !x.closed)), `${x.closed ? "Reopen" : "Close"} ${x.name}`)])) }, "Edit labels");
  const show = el("span", list.length ? "tp-show" : "tp-hint", list.length ? "Show" : "Labels sort this chat's messages, yours and their answers, such as a feature or a release. Name the first one (Enter adds it):");
  const newField = naming && !naming.id ? input() : null;
  const newBtn = ro || !list.length || (naming && !naming.id) ? null : button("tp aux", "new", { onclick: () => startNaming() }, "+ New label");
  strip.replaceChildren(...[show,
    ...list.length ? [chip("", "All"), ...tabs.values()] : [], newField,
    ...list.length ? [chip(NONE, "No label", NONE)] : [], more, newBtn, list.length && !ro ? edit : null].filter(Boolean));
  // What doesn't fit goes into the menu, the oldest first; the open chip stays, unless a new label's field is being typed in: it takes the room.
  const spare = open.filter(x => (x.id !== topic || newField) && x.id !== naming?.id).sort((p, q) => p.created.localeCompare(q.created));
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
  // the open chip, and the naming field (a new label's, or the renamed one's), take what is left
  if (tooWide()) for (const c of [tabs.get(topic), tabs.get(naming?.id), newField]) if (c) Object.assign(c.style, { flexShrink: 1, minWidth: "96px" });
  hidden.sort((p, q) => list.indexOf(p) - list.indexOf(q));
  strip.dataset.last = hidden.at(-1)?.id || "";
  const tabAt = f => strip.querySelector(`[data-f="${CSS.escape(f)}"]`);
  // a hidden More takes no focus: the chip that was in it, or All
  if (had) (had === "input" ? tpInput : (had !== "more" && tabAt(had)) || (!more.hidden && more) || tabAt(wasLast || "all"))?.focus({ preventScroll: true });
}
$("tp-new").onclick = () => startNaming();
new ResizeObserver(() => drawTopics()).observe($("topics"));  // a new width: fit the tabs again

// Read = drawn: the chat's one mark (the tree's and the dashboard's dot) goes up to the last answer drawn, in a filter too.
function readLog() {
  if (!current || !$("log").offsetParent) return;
  const last = [...$("log").children].filter(n => n._answer).at(-1);
  if (last) markSeen(team, current, last._answer);
}

// Where a moved message is now, for the line by it: in the topic it went to ("here") or in All.
function filedMark(f) {
  const to = topicOf(f.to), from = topicOf(f.from)?.name ?? "No label", you = f.by === "you";
  const what = topic ? (you ? "Moved here by you" : "Filed here automatically") : `${you ? "Moved to" : "Filed in"} ${to?.name ?? "No label"}${you ? " by you" : " automatically"}`;
  return `${what} · from ${from}`;
}
// A message of yours can move into any label (open ones first, then closed ones), or out of any, by its turn (every line of its answer goes with it).
function moveRows(e) {
  const here = topicOf(e.topic)?.id || "", row = (id, name) => menuRow(guard(() => moveTurn(e, id)), h("span", { class: "g" }, id === here ? "✓" : ""), el("span", "tn", name));
  return [el("div", "hd", "Move to"), row("", "No label"), ...[false, true].flatMap(shut => topicsOf(current).filter(x => !!x.closed === shut).map(x => row(x.id, shut ? `${x.name} (closed)` : x.name)))];
}
async function moveTurn(e, id) {
  if (id === (topicOf(e.topic)?.id || "")) return;
  await api("/api/move", { name: current, turn: e.turn, topic: id }, team);
  await loadMembers(); loadLog();  // the new moves number: the log is read again
}
