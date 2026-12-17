// Before you change this, read docs/dev/topics.md.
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
