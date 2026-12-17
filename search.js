// ---------- search and pins ----------
// Before you change this, read docs/dev/chat.md.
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
