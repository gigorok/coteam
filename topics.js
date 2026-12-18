// Before you change this, read docs/dev/topics.md.
// ---------- labels (the code says topic) ----------
// A label sorts one member's chat (the member's `topics` in /api/members); the member has one session and memory. It is on your messages and their answers; the tabs only filter the chat you read, All shows it whole. The composer, its draft and the unread mark are the chat's, not a tab's.
let naming = null, tpInput = null;  // naming: {id} of the tab being renamed, id "" for a new one
const topicsOf = name => members.find(m => m.name === name)?.topics || [];
const topicOf = id => topicsOf(current).find(x => x.id === id);  // of the chat shown; none for another member's id on a line
const chatKey = (t, name, id) => id ? `${t}/${name}/${id}` : `${t}/${name}`;
const openTopicId = id => { const x = topicOf(id); return x && !x.closed ? x.id : undefined; };  // a label the server takes
const topicQuery = () => topic ? `&topic=${topic}` : "";
function openTopic(id) {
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
  el("span", "when", x.closed || x.created ? pinWhen(x.closed || x.created) : ""));

// The tabs under the chat's head, and what the open one changes around the log: the empty log's note.
function drawTopics() {
  const m = members.find(x => x.name === current), ro = !m || readOnly(m, teamOf(team)), list = topicsOf(current);
  const strip = $("topics");
  $("log").classList.toggle("has-topics", !!list.length && !ro);  // the Move buttons show only where there is a topic to move to
  strip.hidden = !list.length && !naming;
  $("tp-new").hidden = ro || !strip.hidden;
  composerCheck();
  const [a, b] = $("tp-empty").querySelectorAll("span");
  a.textContent = b.textContent = m ? nameOf(m.name) : "";
  const k = JSON.stringify([team, current, topic, naming?.id, ro, strip.clientWidth, list.map(x => [x.id, x.name, x.closed])]);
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
      el("span", "tn", x.name), x.closed ? el("span", "tp-tag", "closed") : null);
    tabs.set(x.id, on && !ro ? h("span", { class: "tp-open" }, t, button("tp-dots", "dots", { popovertarget: "tp-menu", "aria-label": `Rename or close ${x.name}`, onclick: ev => fillMenu(ev.currentTarget,
      [menuRow(() => startNaming(x), "Rename"), menuRow(guard(() => setClosed(x.id, !x.closed)), x.closed ? "Reopen" : "Close label")]) }, "⋯")) : t);
  }
  const hidden = [];
  const more = button("tp aux", "more", { popovertarget: "tp-menu", onclick: ev => fillMenu(ev.currentTarget, [...hidden.map(topicRow),
    ...closed.length ? [el("div", "hd", "Closed"), ...closed.map(topicRow)] : []]) });
  const label = () => {
    more.hidden = !hidden.length && !closed.length;
    more.textContent = hidden.length ? `${hidden.length} more ▾` : "Closed ▾";
  };
  label();
  strip.replaceChildren(...[button(`tp${topic ? "" : " on"}`, "all", { "aria-current": topic ? null : "true", title: "The whole chat", onclick: () => openTopic("") }, "All"),
    ...tabs.values(), naming && !naming.id ? input() : null, more, ro ? null : button("tp aux", "new", { onclick: () => startNaming() }, "+ New label")].filter(Boolean));
  // What doesn't fit goes into the menu, the oldest first; the open tab stays.
  const spare = open.filter(x => x.id !== topic && x.id !== naming?.id).sort((p, q) => p.created.localeCompare(q.created));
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
// A message of yours can move into an open label, or out of any, by its turn (every line of its answer goes with it).
function moveRows(e) {
  const here = topicOf(e.topic)?.id || "", row = (id, name) => menuRow(guard(() => moveTurn(e, id)), h("span", { class: "g" }, id === here ? "✓" : ""), el("span", "tn", name));
  return [el("div", "hd", "Move to"), row("", "No label"), ...topicsOf(current).filter(x => !x.closed || x.id === here).map(x => row(x.id, x.name))];
}
async function moveTurn(e, id) {
  if (id === (topicOf(e.topic)?.id || "")) return;
  await api("/api/move", { name: current, turn: e.turn, topic: id }, team);
  await loadMembers(); loadLog();  // the new moves number: the log is read again
}
