// ---------- overview: rail, dashboard, teams list, team header ----------
// Before you change this, read docs/dev/page.md.
let overSeq = 0;
async function loadOverview() {
  const n = ++overSeq, d = await api("/api/overview");
  if (n !== overSeq) return;  // a newer load started meanwhile (a poll, the refresh on return): its data wins
  over = d;
  const sv = Date.parse(d.now);
  if (!isNaN(sv)) skew = sv - Date.now();
  for (const t of over.teams) if (t.archived) dropTeamDrafts(t.id);  // however it was archived: this page, another, the CLI
  if (!seen) {  // first visit: start with nothing unread
    seen = {};
    for (const t of over.teams) for (const m of t.members) if (m.answer) seen[`${t.id}/${m.name}`] = m.answer.ts;
    try { localStorage.setItem(SEEN, JSON.stringify(seen)); } catch (e) {}
  }
  if (document.hidden) plugEmit("tick");  // Coteam.app asks for this every 10 s while hidden, when page timers may be slowed
  if (view === "team" && tab === "chat" && logKey) readLog();  // back on a page that was hidden; logKey is null while the chat switches
  toastLeads();
  drawLimits();  // first: its own check (limSig) keeps the same picture, and a reset passing mid-minute must show
  if (view === "automations" && autoStale()) poll(drawAutomations)();  // not on every poll: only when the live teams changed or a shown next run passed
  if (view === "dash") poll(loadNext)();  // throttles itself
  if (view === "activity" && journalSig !== teamsSig()) poll(loadJournal)();  // the journals load on opening, not on every poll
  if (view === "artifacts" && artSig !== teamsSig()) poll(loadArtifacts)();  // so do the file lists
  if (unchanged("over", d.teams.some(t => t.members.some(m => m.state === "working")), { ...d, now: 0 }, view, tab, team, current, seen, blkGone, limitWins())) return;  // now: the server clock, every answer has a new one; route, member, read marks and dismissed blocks are in the key
  $("ver").replaceChildren(h("span", {}, d.version || ""));
  paintBlocks();  // allow_domains may have changed elsewhere (Settings, another client)
  $("folders").replaceChildren(...[...new Set(over.teams.filter(t => !t.archived && t.folder).map(t => t.folder))].sort((a, b) => a.localeCompare(b)).map(f => h("option", { value: f })));  // suggestions for the Folder fields
  drawRail();
  if (view === "dash") drawDash();
  if (view === "teams") drawTeams();
  if (view === "live") drawLive();  // who is stuck now comes from the overview
  if (view === "team") drawTeamHead();
  if (view === "settings") drawAsst();
}

// Teams by folder: no folder first, then folders in the dragged order (the rest by name), archived teams last. Folded folders and the order are remembered in this browser.
const FOLDED = "coteam.folded", ORDER = "coteam.order";  // ORDER: {folders: [names], teams: [ids]}
// shortcut: order is per browser, not shared with other browsers or the Mac app; move to the server if that bites
let order = { folders: [], teams: [] }; try { const o = JSON.parse(localStorage.getItem(ORDER)); if (Array.isArray(o?.folders) && Array.isArray(o?.teams)) order = o; } catch (e) {}
const ordAt = (list, k) => { const i = list.indexOf(k); return i < 0 ? list.length : i; };  // not in the order: after the ones that are (sorts are stable: today's order)
const ARCH = " Archived", FAVS = " Favorites";  // the groups that are no folder: the server trims folder names, so none starts with a space
let folded = Object.create(null); try { Object.assign(folded, JSON.parse(localStorage.getItem(FOLDED) || "{}")); } catch (e) {}
function byFolder(teams) {
  const m = new Map();
  for (const t of [...teams].sort((a, b) => ordAt(order.teams, a.id) - ordAt(order.teams, b.id))) { const k = t.archived ? ARCH : t.folder || ""; m.set(k, [...(m.get(k) || []), t]); }
  const rank = k => k === "" ? 0 : k === ARCH ? 2 : 1;
  return [...m].sort((a, b) => rank(a[0]) - rank(b[0]) || ordAt(order.folders, a[0]) - ordAt(order.folders, b[0]) || a[0].localeCompare(b[0]));
}
// Drag and drop in the rail: a team within or into a folder, a folder among the folders. d: {el, pos: before|after|in, folder, id?}, the drop point.
let drag = null, heldPtr = false, heldKey = false, dragLate = false, dropMark = null, saving = false, drawn = [];  // drawn: the teams the rail last drew, what a drop is resolved against (a poll may have changed `over` since); saving: a drop's folder save is in flight  // drag: {kind: team|folder, id}; heldPtr, heldKey: the mouse button, or Space, is down on the tree. A redraw during any of them waits (it would replace the element)
function placeOrder(dr, d) {  // the order after the drop (pure)
  const live = drawn.filter(t => !t.archived), groups = byFolder(live);
  if (dr.kind === "folder") {
    const fs = groups.map(g => g[0]).filter(f => f && f !== dr.id);
    fs.splice(fs.indexOf(d.folder) + (d.pos === "after"), 0, dr.id);
    return { ...order, folders: fs };
  }
  const ids = groups.flatMap(g => g[1].map(t => t.id)).filter(i => i !== dr.id), folderOf = i => live.find(t => t.id === i).folder || "";
  const first = ids.findIndex(i => folderOf(i) === d.folder);  // "in": the top of that folder
  ids.splice(d.id ? ids.indexOf(d.id) + (d.pos === "after") : first < 0 ? ids.length : first, 0, dr.id);
  return { ...order, teams: ids };
}
function dropAt(e) {  // where the dragged item would land, or null
  if (!drag) return null;
  const half = r => e.clientY < r.top + r.height / 2 ? "before" : "after", on = s => e.target.closest?.(s);
  if (drag.kind === "folder") {
    const g = on(".fgroup"), f = g?.querySelector("button.folder").dataset.folder;
    return g && f !== ARCH && f !== FAVS && f !== drag.id ? { el: g, pos: half(g.getBoundingClientRect()), folder: f } : null;
  }
  const a = on("a[data-t]"), t = a && drawn.find(x => x.id === a.dataset.t), g = on(".fgroup.favs"), dragged = g && drawn.find(x => x.id === drag.id);
  // Dropped on Favorites, a team is starred, not moved (an unreadable one has no star, so gets none). A starred one only
  // trades places there with a team of its own folder.
  // shortcut: Favorites is ordered by folder, then the saved order; give it an order of its own if that's not enough
  if (g && !dragged?.favorite) return dragged && !dragged.unreadable ? { el: g, pos: "in", folder: FAVS } : null;
  if (g && !(t && (t.folder || "") === (dragged.folder || ""))) return null;
  if (on("#rail-group")) return { el: $("rail-group"), pos: "in", folder: "" };
  if (t) return !t.archived && t.id !== drag.id ? { el: a, pos: half(a.getBoundingClientRect()), folder: t.folder || "", id: t.id, fav: !!g } : null;
  const b = on("button.folder");
  return b && b.dataset.folder !== ARCH ? { el: b, pos: "in", folder: b.dataset.folder } : null;
}
function dragEnd() {
  dropMark?.classList.remove("drop-before", "drop-after", "drop-in"); dropMark = null;
  document.querySelector("#tree .dragging")?.classList.remove("dragging");
  drag = null; heldPtr = false;  // a native drag ends the press, whether or not the engine sent pointercancel
  if (dragLate) { dragLate = false; drawRail(); }
}
const dropTeam = guard(async (dr, d) => {  // a failed folder save shows its error and leaves the order as it was
  // A reorder inside Favorites never moves a team: if one of the two left that folder during the drag, nothing happens.
  if (d.fav && [dr.id, d.id].some(id => { const x = drawn.find(y => y.id === id); return !x || (x.folder || "") !== d.folder; })) return;
  const t = drawn.find(x => x.id === dr.id), moved = dr.kind === "team" && (t.folder || "") !== d.folder;
  saving = true;
  try {
    if (d.folder === FAVS) await api("/api/settings", { favorite: true }, t.id);  // starred, not moved
    else {
      if (moved) await api("/api/settings", { folder: d.folder }, t.id);
      order = placeOrder(dr, d);
      try { localStorage.setItem(ORDER, JSON.stringify(order)); } catch (e) {}
    }
    if (dr.kind === "team" && !d.fav && d.folder && folded[d.folder]) { folded[d.folder] = false; try { localStorage.setItem(FOLDED, JSON.stringify(folded)); } catch (e) {} }  // the team shows up where it was dropped, and keeps focus
    delete lastDraw.over;  // every view that uses byFolder (rail, Teams page) redraws, even if a poll already saw the new folder
    await loadOverview();
  } finally { saving = false; }
});
{
  const nav = $("tree");
  nav.addEventListener("dragstart", e => {
    const a = e.target.closest?.("a[data-t]"), b = e.target.closest?.("button.folder"), t = a && drawn.find(x => x.id === a.dataset.t);
    if (saving) return e.preventDefault();  // the last drop is still saving
    if (!(t && !t.archived) && !(b && b.dataset.folder !== ARCH)) return;
    drag = t ? { kind: "team", id: t.id } : { kind: "folder", id: b.dataset.folder };
    e.dataTransfer.effectAllowed = "move"; e.dataTransfer.setData("text/plain", drag.id);  // Firefox starts no drag without data
    setTimeout(() => (a || b).classList.add("dragging"));
  });
  nav.addEventListener("dragover", e => {
    const d = dropAt(e);
    dropMark?.classList.remove("drop-before", "drop-after", "drop-in"); dropMark = null;
    if (!d) return;
    e.preventDefault(); e.dataTransfer.dropEffect = "move";
    (dropMark = d.el).classList.add("drop-" + d.pos);
  });
  nav.addEventListener("drop", e => { const d = dropAt(e), dr = drag; if (!d || saving) return; e.preventDefault(); dragEnd(); dropTeam(dr, d); });
  nav.addEventListener("dragend", dragEnd);
  // a click is lost if its element is replaced between press and release, and the poll redraws the tree
  nav.addEventListener("pointerdown", e => { if (!e.button) heldPtr = true; });
  nav.addEventListener("keydown", e => { if (e.key === " ") heldKey = true; });
  const release = () => setTimeout(() => { if (dragLate) { dragLate = false; drawRail(); } });  // after the click, which follows the release
  for (const t of ["pointerup", "pointercancel", "contextmenu"]) window.addEventListener(t, () => { heldPtr = false; release(); });
  window.addEventListener("pointermove", e => { if (heldPtr && !e.buttons) { heldPtr = false; release(); } });  // its pointerup was missed
  window.addEventListener("keyup", e => { if (e.key === " ") { heldKey = false; release(); } });  // no other key ends a Space press
  window.addEventListener("blur", () => { heldPtr = heldKey = false; release(); });
}
const setFav = guard(async (id, on) => { await api("/api/settings", { favorite: on }, id); await loadOverview(); });
// A team is unread when its lead has an answer not yet seen (archived teams never are); the tab title counts them.
const leadUnread = t => !t.archived && t.members.some(m => m.name === "lead" && unread(t, m));
const sbx = t => t.allow_domains && !t.unreadable ? h("i", { class: "sbx", role: "img", title: "sandbox on: network only to allowed domains", "aria-label": "sandbox on: network only to allowed domains" }, "sandbox") : null;  // allow_domains is null with the sandbox off
let baseTitle = "coteam";
function setTitle(b) { baseTitle = b || baseTitle; const n = (over?.teams || []).filter(leadUnread).length; document.title = (n ? `(${n}) ` : "") + baseTitle; }
// One mark per team or folded folder: how many "Needs you" items it has, coloured by the worst one.
const ATTN = { failed: "red", blocked: "red", queued: "amber", needs: "amber", unread: "blue" };
function attn(teams) {
  const items = needsYou(teams);
  if (!items.length) return null;
  const color = ["red", "amber", "blue"].find(c => items.some(i => ATTN[i.st] === c));
  const why = `${items.length} need${items.length > 1 ? "" : "s"} you: ${items.map(i => teams.length > 1 ? `${i.what} in ${i.t.name}` : i.what).join(", ")}`;
  return h("i", { class: `attn ${color}`, role: "img", title: why, "aria-label": why }, String(items.length));
}
// The tree beside the icon rail: every team by folder, each with its members. A team is open if you opened it, or it is the one
// on screen and you haven't folded it; the choice is remembered in this browser. idleOpen, firedOpen: teams whose idle or
// fired members show.
const TREE = "coteam.treefold";
let treeShut = Object.create(null); try { Object.assign(treeShut, JSON.parse(localStorage.getItem(TREE) || "{}")); } catch (e) {}
const saveTree = () => { try { localStorage.setItem(TREE, JSON.stringify(treeShut)); } catch (e) {} };
const idleOpen = new Set(), firedOpen = new Set();
const onChat = t => view === "team" && tab === "chat" && team === t.id;
// One member, one line: state, name, and the short of what's going on. Model, effort and the status line are in the tooltip.
// o: from the overview; a fired one has only its name and icon there.
function memberRow(t, o) {
  const on = onChat(t) && current === o.name, need = o.name === "lead" && needsOf(o.status_text), nb = o.state ? nBlocked(t, o) : 0;
  const fresh = !t.archived && !on && unreadForYou(t, o), stall = stalled(o);
  const what = [need && "needs you", ["failed", "blocked"].includes(o.state) && o.state, o.plan?.length && `${doneIn(o.plan)}/${o.plan.length}`, o.state === "working" && !stall && o.since && span(o.since.ts),
    o.queued && `${o.queued} queued`, o.bg && `${o.bg} bg`, subs(o)].filter(Boolean).join(" · ") || (o.cli === "codex" ? "codex" : o.cli === "agy" ? CLI_NAMES.agy : "");
  const tip = [o.state && [modelLabel(o.cli, shownModel(o, o)), o.effort].filter(Boolean).join(" · "), o.state === "working" ? o.step : o.worked && `worked ${ago(o.worked)}`].filter(Boolean).join(", ");
  const status = o.status && o.status + (asOf(o.status, teamState(o.name, o.state, t.members), o.status_ts) || "");  // "working" outlives a stopped turn
  const note = [stall?.textContent, what].filter(Boolean).join(" · ");  // the row can cut it: the tooltip has it whole
  return h("a", { class: need || fresh ? "m un" : "m", href: `#/teams/${t.id}/chat/${o.name}`, "data-k": `m:${t.id}/${o.name}`, "aria-current": on ? "page" : false, title: [o.display, note, tip, o.state === "working" && (compacting(null, o) ? "compacting context" : outTok(o)), status].filter(Boolean).join("\n") },
    st(o.state || "idle"), h("span", { class: o.display.length <= 5 ? "nm short" : "nm" }, o.display), permTag(o),
    h("span", { class: "n" }, stall, what && (stall ? ` · ${what}` : what)),
    nb ? h("span", { class: "mbadge", role: "img", title: "blocked by the sandbox", "aria-label": `${nb} blocked by the sandbox` }, `⛔ ${nb}`) : null,
    fresh && !nb ? h("span", { class: "dot", role: "img", "aria-label": "unread" }) : null);
}
// A team's rows under its name. In a live team: the members with something going on (the lead always), the other done and
// idle ones folded, + Hire, then the fired folded (their chats are read-only). The one on screen shows anyway. In an
// archived one everybody is fired, so they just show.
function teamRows(t) {
  const row = o => memberRow(t, o), fired = t.fired || [];
  if (t.archived) return fired.map(row);
  const here = o => onChat(t) && current === o.name;
  const quiet = o => o.name !== "lead" && ["done", "idle"].includes(o.state) && !here(o) && !nBlocked(t, o) && !unreadForYou(t, o);
  const fold = (k, set, label, list) => {
    const open = set.has(t.id);
    return list.length ? [h("button", { class: "act", type: "button", "data-k": `${k}:${t.id}`, "aria-expanded": String(open), onclick: () => { open ? set.delete(t.id) : set.add(t.id); drawRail(); } },
      el("span", "chev", open ? "▾" : "▸"), `${label} (${list.length})`),
      ...list.filter(o => open || here(o)).map(row)] : [];
  };
  return [...t.members.filter(o => !quiet(o)).map(row), ...fold("i", idleOpen, "Idle", t.members.filter(quiet)),
    t.unreadable ? null : h("a", { class: "act", href: `#/teams/${t.id}/hire`, "data-k": `h:${t.id}` }, "+ Hire"),
    ...fold("x", firedOpen, "Fired", fired)];
}
// The assistant's own card, above folders and teams: Pip (awake while its lead works or it needs you) and its state in words.
function asstRow(t) {
  const lead = t.members.find(m => m.name === "lead"), awake = lead?.state === "working", mark = attn([t]);
  const words = mark ? "Needs you" : awake ? `Working${lead.since ? `, ${span(lead.since.ts)}` : ""}` : "Personal assistant";
  return h("a", { class: mark ? "m asst un" : "m asst", href: `#/teams/${t.id}/chat/lead`, "data-k": `t:${t.id}`, title: `${asstName(t)}: ${words}`,
    "aria-current": view === "team" && team === t.id && tab === "chat" && current === "lead" ? "page" : false },
    pipArt(awake || mark ? "av" : "av idle"), h("span", { class: "a2" }, el("span", "nm", asstName(t)), h("small", null, !mark && awake && el("span", "st working", ""), words)),
    mark, t.members.some(m => openBlocks(t, m).length) && bdot());
}
// One team per press: a poll redraws the button while the request is out. The id the name gives (ASSISTANT) is what hands its lead the assistant's rules.
let settingUp = false;
async function setupAssistant() {
  if (settingUp) return;
  settingUp = true;
  try {
    const { id } = await api("/api/teams", { name: "Assistant" }, null);
    await poll(loadOverview)();  // its failure must not keep the chat from opening: the next poll catches up
    location.hash = `#/teams/${id}/chat/lead`;
  } finally { settingUp = false; }
}
// The slot above the "Teams" heading: the assistant's row, a button to set one up while there is none, a link to its tab
// ("<name> is off") while it is turned off.
function asstSlot(all) {
  const t = all.find(isAssistant), off = all.find(x => x.id === ASSISTANT && x.archived);
  const top = t ? asstRow(t) : off ? h("a", { class: "m asst off", href: "#/settings/assistant", "data-k": `t:${ASSISTANT}`, title: "Turn it on in Settings" }, pipArt("av idle"), h("span", { class: "a2" }, el("span", "nm", asstName(off)), el("small", "", "Turned off")))
    : over && h("button", { class: "small asst-setup", type: "button", "data-k": `t:${ASSISTANT}`, onclick: guard(setupAssistant) }, "Set up assistant");  // the row's data-k: focus moves to it when it takes the button's place
  return top ? [top] : [];
}
const favLabel = on => on ? "Remove from favorites" : "Add to favorites";
function teamNode(t) {
  const working = t.members.filter(m => m.state === "working").length, mark = attn([t]);
  const shut = treeShut[t.id] ?? t.id !== team, fav = !!t.favorite;
  return h("div", { class: shut ? "team" : "team open" },  // only an open team has a rule under it
    h("div", { class: "th" },
      h("button", { class: "tw", type: "button", "data-k": `c:${t.id}`, "aria-expanded": String(!shut), "aria-label": `Members of ${t.name}`, onclick: () => { treeShut[t.id] = !shut; saveTree(); drawRail(); } }, shut ? "▸" : "▾"),
      h("a", { href: `#/teams/${t.id}`, title: t.name, "data-t": t.id, "data-k": `t:${t.id}`, draggable: t.archived ? "false" : "true", class: mark ? "un" : false,
        // "you are here": its settings or hire form, or its chat with the member on show folded away
        "aria-current": view === "team" && team === t.id && (tab !== "chat" || shut) ? "page" : false },
        h("span", "", el("span", "nm", t.name), mark), t.members.some(m => openBlocks(t, m).length) && bdot(), el("span", "n", working ? `${working} working` : "")),
      t.archived || t.unreadable ? null : h("button", { class: "fav", type: "button", "data-k": `s:${t.id}`, "aria-pressed": String(fav), "aria-label": `Favorite ${t.name}`, title: favLabel(fav), onclick: () => setFav(t.id, !fav) }, fav ? "★" : "☆")),
    shut ? null : teamRows(t));
}
// a redraw replaces every node: keep keyboard focus on the same link or button, found by its data-k
function keepFocus(box, redraw) {
  const was = box.contains(document.activeElement) ? document.activeElement : null, had = was?.dataset.k, pressed = was?.ariaPressed;
  redraw();
  if (!had) return;
  const find = k => [...box.querySelectorAll("a, button")].find(e => e.dataset.k === k);
  let to = find(had);
  if (!to && had.startsWith("s:")) to = box.querySelector("button");  // starred or unstarred into a folded group: the tree's top
  // a member folded under Idle, or the Idle row left with its last member: the Idle row, else the team's arrow
  const id = /^[mi]:([^/]+)/.exec(had)?.[1];
  if (!to && id) to = find(`i:${id}`) || find(`c:${id}`);
  if (!to && /^(tb|ln|li):/.test(had)) to = lvNear(had);  // Live
  to?.focus({ preventScroll: true });
  // starred or unstarred: the star went elsewhere in the tree, maybe off screen. A plain redraw leaves the scroll alone.
  if (to && had.startsWith("s:") && to.ariaPressed !== pressed) to.scrollIntoView({ block: "nearest" });
}
function drawRail() {
  if (drag || heldPtr || heldKey) { dragLate = true; return; }
  const all = over?.teams || [], teams = drawn = teamsOnly(all), out = [], slot = $("rail-asst");
  keepFocus(slot, () => slot.replaceChildren(...asstSlot(all)));
  const groups = byFolder(teams), favs = groups.flatMap(([f, list]) => f === ARCH ? [] : list.filter(t => t.favorite));  // in the tree's order
  // A starred live team shows in Favorites only. Its folder keeps its heading even when that leaves it empty: it is a drop target.
  const rest = groups.map(([f, list]) => [f, f === ARCH ? list : list.filter(t => !t.favorite)]);
  for (const [f, list] of favs.length ? [[FAVS, favs], ...rest] : rest) {
    if (!f) { out.push(...list.map(t => teamNode(t))); continue; }
    const shut = f === ARCH ? folded[f] ?? true : folded[f];  // Archived starts folded
    const working = list.reduce((n, t) => n + t.members.filter(m => m.state === "working").length, 0), mark = shut ? attn(list) : null;
    out.push(h("div", { class: f === ARCH ? "fgroup archived" : f === FAVS ? "fgroup favs" : "fgroup" },
      h("button", { class: mark ? "folder un" : "folder", draggable: f === ARCH || f === FAVS ? "false" : "true", "aria-expanded": String(!shut), "data-folder": f, "data-k": `f:${f}`, onclick: () => { folded[f] = !shut; try { localStorage.setItem(FOLDED, JSON.stringify(folded)); } catch (e) {} drawRail(); } },
        el("span", "chev", shut ? "▸" : "▾"), h("span", "", f === ARCH ? `Archived (${list.length})` : f.trim(), mark), el("span", "n", shut && working ? `${working} working` : "")),
      list.filter(t => !shut || (view === "team" && team === t.id)).map(t => teamNode(t))));
  }
  const rt = $("rail-teams");  // redrawn by a toggle and by the 3 s poll
  keepFocus(rt, () => rt.replaceChildren(...out));
  setTitle();
  const here = view !== "team" ? view : isAssistant(teamOf(team)) ? "" : "teams";  // its chat is no part of Teams
  for (const a of document.querySelectorAll("a[data-view]")) a.dataset.view === here ? a.setAttribute("aria-current", "page") : a.removeAttribute("aria-current");
}

function needsYou(teams = over.teams) {
  const items = [];
  for (const t of teams) {
    if (t.archived) continue;
    for (const m of t.members) {
      const need = m.name === "lead" && needsOf(m.status_text);
      if (need) items.push({ st: "needs", t, m, what: `${m.display} needs you`, when: m.status_ts, quote: need });
      if (unreadForYou(t, m)) items.push({ st: "unread", t, m, what: `${m.display} answered`, when: m.answer.ts, quote: first(m.answer.text) });
      if (m.state === "failed") items.push({ st: "failed", t, m, what: `${m.display}'s turn failed`, when: m.error.ts, quote: first(m.error.text) });
      if (m.state === "blocked") items.push({ st: "blocked", t, m, what: `${m.display} is blocked`, when: m.last, quote: m.status });
    }
    const waiting = t.members.reduce((n, m) => n + m.queued, 0);
    if (t.over && waiting) items.push({ st: "queued", t, what: spendUnknown(t) ? "Spend unknown" : "Spend cap reached", when: t.last, quote: `${t.over}. ${waiting} message${waiting > 1 ? "s are" : " is"} waiting to start.`, settings: true });
  }
  return items.sort((a, b) => (b.when || "").localeCompare(a.when || ""));
}

// the feed's time column is narrow: the clock today, only the short date before, never the year (the title has it all)
function feedTime(ts) {
  const d = new Date(ts), now = new Date();
  return d.toDateString() === now.toDateString() ? time(ts) : d.toLocaleDateString([], { month: "short", day: "numeric" });
}

// Next automations: every team's, as the Automations page reads them. Not on every overview poll: when the
// dashboard opens, when the live teams change, else once a minute.
// shortcut: a change made elsewhere (the CLI, a member) shows within a minute
let nextGot = null, nextSig = null, nextDue = 0, nextSeq = 0;
async function loadNext() {
  const sig = liveIds();
  if (sig === nextSig && Date.now() < nextDue) return;
  nextSig = sig; nextDue = Date.now() + 6e4;
  const n = ++nextSeq;
  const got = await api("/api/schedules", undefined, null).then(list => ({ list }), e => ({ err: e.message }));
  if (n !== nextSeq) return;
  nextGot = got;
  const old = $("next-card"); if (!old) return;
  const card = nextCard();
  if (card.textContent !== old.textContent) keepFocus($("v-dash"), () => old.replaceWith(card));
}
function nextCard() {
  const { list = [], err } = nextGot || {};  // next is null for one that won't run
  const rows = list.filter(x => x.next).sort((a, b) => Date.parse(a.next) - Date.parse(b.next)).slice(0, 5);
  return h("section", { class: "panel", id: "next-card", "aria-labelledby": "next-h" },
    h("h2", { id: "next-h" }, "Next automations"),
    rows.map(x => {
      const at = new Date(x.next), t = teamOf(x.team);
      return h("a", { class: "nx", href: "#/automations", "data-k": `nx:${x.team}/${x.id}`, title: `${nextRun(x.next)}: ${x.name}` },
        el("span", "mono", at - Date.now() < 864e5 ? at.toTimeString().slice(0, 5) : at.toLocaleDateString([], { weekday: "short" })),
        h("span", { class: "what" }, el("b", "", x.name), el("small", "muted", [`to ${t?.members.find(m => m.name === x.to)?.display ?? x.to}`, t ? inTeam(t) : x.team].filter(Boolean).join(", "))),
        el("span", "muted", at > Date.now() ? `in ${until(at / 1000)}` : "due now"));
    }),
    !nextGot ? el("p", "muted", "Loading…") : err ? el("p", "muted", "Could not load automations") : rows.length ? null
      : h("p", { class: "muted" }, list.length ? "Nothing coming up. " : "No automations yet. ", h("a", { href: "#/automations", "data-k": "nx:all" }, list.length ? "See automations" : "Create one")));
}

// What the bottom status bar shows, as a card (limitWins, app.js).
function planCard() {
  const ws = limitWins();
  return ws.length ? h("section", { class: "panel", "aria-labelledby": "plan-h" }, h("h2", { id: "plan-h" }, "Plan left"),
    ws.map((w, i) => h("div", { class: "planrow", title: w.title },
      el("b", "", ws[i - 1]?.tool === w.tool ? "" : w.tool), el("span", "muted", w.label),
      h("div", { class: "meter", "aria-hidden": "true" }, w.left != null && h("i", { class: { mid: "warn", low: "over" }[w.lvl] || "", style: `width:${w.left}%` })),
      el("span", "", [w.left != null ? `${w.left}%` : w.gone ? "reset" : "no figure yet", w.soon && `resets in ${w.in}`].filter(Boolean).join(", "))))) : null;
}

const tokOpen = new Set();  // the Tokens card's rows that are open, kept across polls
let allTapes = false;  // the 24 hours card lists the eight most recent until asked
// What the spend meter measures: everything ever spent, against each cap
const capText = t => [t.cap_usd != null && `${usd(t.total.cost_usd, t.total.estimate)} of ${usd(t.cap_usd)}`,
  t.cap_tokens != null && `${tok(capTokens(t))} of ${tok(t.cap_tokens)} tokens`].filter(Boolean).join(", ");
function drawDash() {
  const v = $("v-dash"), teams = over.teams;
  const hour = new Date().getHours();
  const greet = hour < 12 ? "Good morning" : hour < 18 ? "Good afternoon" : "Good evening";
  if (!teams.length) {
    keepFocus(v, () => v.replaceChildren(h("div", { class: "head" }, h("div", null, el("h1", "", greet))),
      h("div", { class: "empty" }, el("p", "", "No teams yet. A team starts with its own lead, who hires the rest."), h("a", { class: "btn primary", href: "#/new", "data-k": "new" }, "Create a team"))));
    return;
  }
  const all = teams.flatMap(t => t.members.map(m => ({ ...m, t })));
  const needs = needsYou(), working = all.filter(m => m.state === "working").length, waiting = all.reduce((n, m) => n + m.queued, 0);
  const lede = [needs.length ? `${needs.length} thing${needs.length > 1 ? "s need" : " needs"} you.` : "Nothing needs you.",
    working ? `${working} member${working === 1 ? " is" : "s are"} working` : "No one is working", waiting ? `, ${waiting} message${waiting > 1 ? "s are" : " is"} waiting.` : "."].join(" ").replace(/ (?=[,.])/, "");
  const order = { working: 0, queued: 1, failed: 2, blocked: 3, done: 4, idle: 5 };
  const tapes = all.filter(m => m.tape.some(Boolean) || m.state === "working" || m.state === "queued").sort((a, b) => order[a.state] - order[b.state] || (b.last || "").localeCompare(a.last || ""));
  const recent = m => m.state === "working" ? "9" : m.last || "";  // "9" sorts after any date: a working member is never left out
  const latest = new Set([...tapes].sort((a, b) => recent(b).localeCompare(recent(a))).slice(0, 8));
  const start = new Date(Date.parse(over.now) - 864e5);
  const scale = [0, 12].map(hh => time(new Date(start.getTime() + hh * 36e5), true));
  // a feed row's focus key counts that member's rows from the oldest: it holds when a newer answer joins the row
  const feedKey = new Map(), count = {};
  for (const e of [...over.feed].reverse()) { const k = `${e.team}/${e.member}/${e.kind}`; feedKey.set(e, `fd:${k}/${count[k] = (count[k] || 0) + 1}`); }
  keepFocus(v, () => v.replaceChildren(
    h("div", { class: "head" }, h("div", null, el("h1", "", greet), el("p", "lede", lede))),
    h("div", { class: "dash" },
      h("div", { class: "col" },
        h("section", { class: "card", "aria-labelledby": "needs-h" },
          h("h2", { id: "needs-h" }, "Needs you", needs.length ? el("span", needs.some(n => ["failed", "blocked", "queued"].includes(n.st)) ? "count bad" : "count", String(needs.length)) : null),
          needs.length ? h("div", { class: "list" }, needs.map(n => { const where = n.m && isAssistant(n.t) ? "" : `in ${n.t.name}`; return h("div", { class: "need" },  // a spend cap has no member to name it
            st(n.st), h("div", { title: where ? `${n.what} ${where}` : n.what }, el("span", "what", n.what), " ", el("span", "muted", where)),
            h("div", { class: "quote", title: n.quote }, n.quote), h("span", { class: "when", title: n.when ? stamp(n.when) : false }, agoShort(n.when)),
            n.settings
              ? h("span", { class: "capacts" }, capActs(n.t))
              : h("a", { class: "btn small", href: `#/teams/${n.t.id}/chat/${n.m.name}`, "data-k": `n:${n.st}:${n.t.id}/${n.m.name}` }, "Open chat")); }))
          : h("div", { class: "empty" }, el("p", "", "Nothing needs you right now. A lead’s “Needs you” line, unread answers for you, blocked members, failed turns and spend caps show up here."))),
        h("section", { class: "card", "aria-labelledby": "tapes-h" },
          h("div", { class: "cardh" }, h("h2", { id: "tapes-h" }, "The last 24 hours"),
            h("div", { class: "legend" }, [["var(--work)", "working"], ["var(--done)", "answered"], ["var(--block)", "failed"]]
              .map(([c, t]) => h("span", null, h("i", { style: `background:${c}` }), t)))),
          tapes.length ? h("div", { class: "list" }, tapes.filter(m => allTapes || latest.has(m)).map(m => h("a", { class: "tape-row", href: `#/teams/${m.t.id}/chat/${m.name}`, "data-k": `tp:${m.t.id}/${m.name}` },
            h("div", { class: "tape-who", title: [m.display, inTeam(m.t)].filter(Boolean).join(", ") }, st(m.state), h("b", null, m.display), el("span", "", inTeam(m.t))),
            h("div", { class: "tape", "aria-hidden": "true" }, m.tape.map((c, i) => h("i", { class: (c + (m.state === "working" && i === 47 ? " live" : "")).trim() || false }))),
            m.state === "working" ? h("div", { class: "now" }, h("div", null, stalled(m) || `working ${m.since ? span(m.since.ts) : ""}`), m.step && h("div", { class: "step", title: m.step }, m.step))
              : el("div", "now", m.state === "queued" ? `${m.queued} waiting` : m.state))))
            : h("div", { class: "empty" }, el("p", "", "Nobody worked in the last 24 hours.")),
          h("div", { class: "tape-scale" }, el("span", ""), h("div", null, scale.map(s => el("span", "", s)), el("span", "", "now")), el("span", "")),
          tapes.length > latest.size ? h("button", { class: "allrow", type: "button", "data-k": "tp:all", "aria-expanded": String(allTapes), onclick: () => { allTapes = !allTapes; drawDash(); } },
            allTapes ? "Show fewer" : `Show all ${tapes.length}`) : null),
        h("section", { class: "card feed", "aria-labelledby": "feed-h" },
          h("h2", { id: "feed-h" }, "Recent activity"),
          over.feed.length ? h("ol", { class: "list" }, over.feed.slice(0, 15).map(e => h("li", null,
            h("time", { datetime: e.ts, title: stamp(e.ts) }, feedTime(e.ts)),
            h("a", { href: `#/teams/${e.team}/chat/${e.member}`, "data-k": feedKey.get(e) }, h("b", null, e.who), " ", el("span", "muted", isAssistant(teamOf(e.team)) ? "" : e.team_name)),
            h("span", { class: `txt ${e.kind}` }, e.n > 1 ? el("b", "", `${e.n} answers: `) : null,
              e.kind === "block" ? `blocked: ${e.text}` : e.text))))
          : h("div", { class: "empty" }, el("p", "", "No answers or failures yet.")))),
      h("aside", { class: "col" },
        tokensCard(),
        planCard(),
        h("section", { class: "panel", "aria-labelledby": "today-h" },
          h("h2", { id: "today-h" }, "Today"),
          h("div", { class: "fig" },
            h("div", null, h("b", null, String(over.today.turns)), el("span", "", "turns")),
            h("div", null, h("b", null, String(over.today.from_you)), el("span", "", "from you")),
            h("div", null, h("b", null, String(over.today.failed)), el("span", "", "failed")))),
        nextCard()))));
}

// The Tokens card: new tokens a day as bars, then a row per model that opens to its teams, and a team to its members.
function tokensCard() {
  const rows = over.tokens || [], days = over.days || [], daily = days.map((_, i) => rows.reduce((a, r) => a + r.new[i], 0)), max = Math.max(...daily, 1);
  const week = tokSum(rows), name = id => teamOf(id)?.name || id;
  const cell = s => h("span", { class: "tk-n" }, tok(s.n), s.c ? h("small", null, `+${tok(s.c)} cached`) : null);
  const numbers = list => [cell(tokSum(list, 6)), cell(tokSum(list))];
  const group = (list, key, label, kids, cls) => h("details", { class: `tk ${cls}`, open: tokOpen.has(key), ontoggle: e => { e.target.open ? tokOpen.add(key) : tokOpen.delete(key); } },
    h("summary", { "data-k": `tk:${key}` }, h("span", { class: "tk-who", title: label }, label), ...numbers(list)), kids);
  const by = (list, f) => [...Map.groupBy ? Map.groupBy(list, f) : list.reduce((m, r) => m.set(f(r), [...m.get(f(r)) || [], r]), new Map())].sort((a, b) => tokSum(b[1]).n - tokSum(a[1]).n);
  const models = by(rows, r => `${r.cli}|${r.model || ""}`).map(([mk, list]) => {
    const { cli, model } = list[0];
    return group(list, mk, model ? modelLabel(cli, model) : `${CLI_NAMES[cli] || cli}, model not recorded`, by(list, r => r.team).map(([t, ts]) =>
      group(ts, `${mk}/${t}`, name(t), by(ts, r => r.member).map(([m, ms]) => h("div", { class: "tk tk-m" }, el("span", "tk-who", teamOf(t)?.members.find(x => x.name === m)?.display || m), ...numbers(ms))), "tk-t")), "tk-mod");
  });
  return h("section", { class: "panel", "aria-labelledby": "spend-h" },
    h("h2", { id: "spend-h" }, "Tokens"),
    h("div", { class: "total" }, h("b", null, tok(week.n)), el("span", "muted", `${week.c ? `(+${tok(week.c)} cached) ` : ""}in the last 7 days`)),
    h("div", { class: "bars", role: "img", "aria-label": `New tokens per day: ${daily.map(tok).join(", ")}` },
      days.map((d, i) => h("span", { class: i === days.length - 1 ? "today" : "", style: `height:${daily[i] / max * 100}%`, title: `${d}: ${tok(daily[i])} new tokens` }))),
    h("div", { class: "days" }, days.map((d, i) => el("span", "", i === days.length - 1 ? "Today" : new Date(d + "T12:00").toLocaleDateString([], { weekday: "short" })))),
    models.length ? h("div", { class: "tk-list" }, h("div", { class: "tk tk-h" }, el("span", "tk-who", "Model"), el("span", "tk-n", "Today"), el("span", "tk-n", "7 days")), models) : el("p", "muted", "No turns in the last 7 days."));
}

function drawTeams() {
  const teams = teamsOnly(over.teams);
  $("v-teams").replaceChildren(
    h("div", { class: "head" }, h("div", null, el("h1", "", "Teams"),
      el("p", "lede", teams.length ? `${teams.length} team${teams.length > 1 ? "s" : ""}, ${teams.reduce((n, t) => n + t.members.length, 0)} members.` : "No teams yet.")),
      h("a", { class: "btn primary", href: "#/new" }, "New team")),
    teams.length ? h("div", { class: "teams" }, byFolder(teams).flatMap(([f, list]) => [f ? el("h2", "folder-h", f.trim()) : null, ...list.map(t => h("a", { class: "trow", href: `#/teams/${t.id}` },
      h("div", null, h("h3", null, t.name, sbx(t)), el("p", "ctx", first(t.context) || "No team context yet"),
        t.repo ? el("div", "mono muted", `${t.repo.split("/").pop()}${t.base ? ` @ ${t.base}` : ""}`) : null),
      h("div", { class: "roster" }, t.members.map(m => h("span", null, st(m.state), m.display))),
      h("div", null, el("div", t.unreadable ? "muted" : "", spendText(t)), meter(t)),
      el("span", "ago", t.archived ? `archived ${ago(t.archived)}` : `active ${ago(t.last)}`)))]))
    : h("div", { class: "empty" }, el("p", "", "A team starts with its own lead, who hires the rest."), h("a", { class: "btn primary", href: "#/new" }, "Create a team")));
}

// The spend, linking to the cap field in Settings (plain text in an archived team: its settings are read-only).
const capHref = id => id === ASSISTANT ? "#/settings/assistant" : `#/teams/${id}/settings`;  // its settings are one tab of the app's
function spendFact(t) {
  const none = t.cap_usd == null && t.cap_tokens == null, href = capHref(t.id);
  const p = capUsed(t), low = !t.over && !t.archived && Math.round(p * 100) >= 70;  // the meter's amber threshold
  const left = low ? `${Math.round(p * 100) < 100 ? 100 - Math.round(p * 100) : "<1"}% left` : "";
  const full = spendText(t) + (t.over ? `, ${spendUnknown(t) ? t.over : "cap reached"}: new turns wait` : none ? ", no cap" : " cap") + (left && `, ${left}`);
  // short on screen: whole dollars from $100, no "cap"; the title has the sentence
  const note = t.over ? (spendUnknown(t) ? t.over : "turns wait") : none ? "no cap" : left;
  const text = spendText(t).replace(/(\$\d{3,})\.\d\d/g, "$1") + (note && ` · ${note}`);
  const cls = t.over ? "over" : low || none && !t.archived && t.total.cost_usd > 50 ? "warn" : "";
  if (t.archived) return h("span", { class: cls, title: full }, text);
  return h("span", null, h("a", { id: "t-spend", class: cls, href, title: full, onclick: toCap(t.id) }, text));
}
// A plain click on a link to a team's cap: opens its Settings, with the field focused.
const toCap = id => e => {
  if (e.metaKey || e.ctrlKey || e.shiftKey) return;  // open in a new tab or window as any link
  e.preventDefault();
  const at = id === ASSISTANT ? view === "settings" && !$("set-asst").hidden : view === "team" && team === id && tab === "settings";
  if (!at) {  // already open: route() would reload the forms over unsaved edits
    history.pushState(null, "", capHref(id));
    route();  // now, not on hashchange: the field must be visible to take focus
  }
  showCap(id);
};
// A reached spend cap can be raised where it's reported. +$ goes above what is spent, so turns run even after an overshoot.
// No +$ for a reached token cap or an unreadable ledger: more dollars can't help there.
const usdHelps = t => !!t?.over && !t.archived && !spendUnknown(t) && !(t.cap_tokens != null && capTokens(t) >= t.cap_tokens);
function capActs(t) {
  if (!t?.over || t.archived) return [];
  const id = t.id;
  const raise = n => h("button", { class: "small", type: "button", title: `Set the cap to $${n} more than is spent`, "data-k": `cap:${id}:${n}`, onclick: guard(async () => {
    // This page may be behind (a cap raised elsewhere), so read again: a click never lowers the cap.
    // shortcut: a save between these two requests is overwritten; have the server add to the cap if that ever happens
    const now = (await api("/api/overview", undefined, null)).teams.find(x => x.id === id);
    if (usdHelps(now)) await api("/api/settings", { cap_usd: String(Math.round((Math.max(now.cap_usd ?? 0, now.total.cost_usd) + n) * 100) / 100) }, id);  // this key only
    poll(loadOverview)();
  }) }, `+$${n}`);
  return [...usdHelps(t) ? [raise(20), raise(50)] : [], h("a", { class: "btn small", href: capHref(id), "data-k": `cap:${id}`, onclick: toCap(id) }, "Settings")];
}

// The team's facts: a line beside its name, or, in the chat's Details panel, labelled rows with the spend's meter.
function drawFacts() {
  const t = teamOf(team), box = $("t-facts");
  if (!t) return;
  const dock = docked(), spendFocused = document.activeElement?.id === "t-spend";
  const sandbox = t.allow_domains && { title: "network only to allowed domains" }, n = t.allow_domains?.length;
  const repo = t.repo && el("span", "mono", `${t.repo.split("/").pop()}${t.base ? ` @ ${t.base}` : ""}`);
  const sandboxRow = ["Sandbox", sandbox ? h("span", sandbox, `on, ${n || "no"} domain${n === 1 ? "" : "s"} allowed`) : "off"];
  const spend = [spendFact(t), (t.cap_usd != null || t.cap_tokens != null || t.over) && meter(t)];
  const rows = dock && !t.unreadable && (t.id === ASSISTANT ? [sandboxRow, ["Cap", spend]] : [  // what it has of a team's: no repo, no members; its spend is above, in "About"
    ["Repo", repo || "none"], sandboxRow,
    ["Members", `${t.members.length}`],
    ["Spend", spend]]);
  box.replaceChildren(...t.unreadable ? [el("span", "muted", "unreadable files")] : rows ? [h("dl", null, rows.map(([k, v]) => [el("dt", "", k), h("dd", null, v)]))] : [
    sandbox ? h("span", sandbox, "sandbox on") : el("span", "muted", "no sandbox"),
    repo || el("span", "", "No default repo"),
    el("span", "", `${t.members.length} member${t.members.length === 1 ? "" : "s"}`),
    spendFact(t),
    el("span", "", `active ${ago(t.last)}`)]);
  box.title = rows ? "" : box.textContent;  // truncated in a narrow row
  if (spendFocused) $("t-spend")?.focus({ preventScroll: true });  // a poll's redraw keeps keyboard focus
}

let missingTeam = null;  // the open team, while the overview doesn't have it
function drawTeamHead() {
  const t = teamOf(team);
  const appeared = !!t && missingTeam === team;
  missingTeam = over && !t ? team : null;
  $("v-team").classList.toggle("missing", !!over && !t);  // the panels still hold the last team's values: hide them all
  if (!t) {
    $("t-name").textContent = over ? `No team ${team}` : ""; $("t-facts").replaceChildren();
    $("dzone").hidden = $("restore").hidden = $("archived-note").hidden = $("t-fav").hidden = true;  // not the last team's
    return;
  }
  if (t.archived && t.id === ASSISTANT) return void location.replace("#/settings/assistant");  // turned off: its tab is the one place for it
  $("t-name").textContent = $("t-name").title = $("c-team").textContent = $("c-team").title = t.name; setTitle(`${t.name} · coteam`);
  $("v-team").classList.toggle("unreadable", !!t.unreadable);  // nothing to hire into or archive
  inspPlace();  // the overview may come after the chat was drawn
  drawFacts();
  const old = !!t.archived;
  if ($("v-team").classList.contains("archived") !== old) { $("v-team").classList.toggle("archived", old); setGear(); render(); }  // the chat list depends on it
  const fav = $("t-fav"), starred = !!t.favorite;
  fav.hidden = old || !!t.unreadable || t.id === ASSISTANT; fav.textContent = starred ? "★" : "☆"; fav.title = favLabel(starred);
  fav.setAttribute("aria-pressed", String(starred)); fav.setAttribute("aria-label", `Favorite ${t.name}`);
  $("dzone").hidden = old || !!t.unreadable || t.id === ASSISTANT; $("restore").hidden = $("archived-note").hidden = !old;
  $("archived-note").textContent = old ? `Archived ${new Date(t.archived).toLocaleDateString([], { year: "numeric", month: "short", day: "numeric" })}` : "";
  $("settings-form").inert = $("mg-box").inert = old || !!t.unreadable;
  if (tab === "hire" && (old || t.unreadable)) location.replace(`#/teams/${team}/chat`);  // nothing to hire into
  else if (appeared) drawPanel();  // load the open panel: its first load found no team
}

$("t-fav").onclick = () => setFav(team, $("t-fav").getAttribute("aria-pressed") !== "true");

// ---------- routing: #/  #/teams  #/new  #/teams/<id>[/<chat|settings|hire>[/<member>]] ----------
// A chat's one URL names its member. Another spelling of the one on screen (the tree's team link) is no place to go: Back would stand still.
const canon = hash => view === "team" && tab === "chat" && current && (hash === `#/teams/${team}` || hash === `#/teams/${team}/chat`) ? `#/teams/${team}/chat/${current}` : hash;
document.addEventListener("click", e => {
  const href = e.target.closest?.('a[href^="#/"]')?.getAttribute("href");
  if (href && !e.metaKey && !e.ctrlKey && !e.shiftKey && !e.altKey && canon(href) === location.hash) e.preventDefault();
});

function route() {
  const hash = location.hash.slice(1);
  const [, page = "", id, tb = "chat", member] = hash.split("/").map(s => { try { return decodeURIComponent(s); } catch (e) { return s; } });  // a stray % stays as typed: not found
  if (page === "teams" && id === ASSISTANT && (tb === "settings" || tb === "hire")) return location.replace("#/settings/assistant");  // no team form, no hiring: its settings are one tab
  const was = view, wasTab = tab;
  view = page === "teams" && id ? "team" : page === "teams" ? "teams" : page === "new" ? "new" : page === "settings" ? "settings" : page === "automations" ? "automations" : page === "plugins" ? "plugins" : page === "activity" ? "activity" : page === "live" ? "live" : page === "artifacts" ? "artifacts" : "dash";
  for (const v of ["dash", "teams", "new", "settings", "automations", "plugins", "activity", "live", "artifacts", "team"]) $(`v-${v}`).hidden = v !== view;
  $("err").textContent = flash; flash = "";
  setTitle("coteam");
  if (view === "team") {
    if (id !== team) switchTeam(id);
    tab = TEAM_PANELS.includes(tb) ? tb : "chat";
    if (member && member !== current) members.some(m => m.name === member) ? select(member) : (wantMember = member);
    if (tab === "chat" && !(was === "team" && wasTab === "chat") && topic && current) openChat(current, "");  // a chat opens whole, back from Settings too
    drawPanel();  // after select: showing the log reads it, so the member must be the one that ends up shown
  } else team = null;
  if (view !== "team" || tab !== "chat") plugLeave();  // at once
  else composerCheck();  // the chat is shown again (from Settings, Hire or another page, or another team): its composer is open with no draw to say so
  if (view === "team" && tab === "chat" && !member && current) history.replaceState(null, "", `#/teams/${team}/chat/${current}`);  // as select() spells it
  $("main").classList.toggle("chat", view === "team" && tab === "chat");
  $("main").classList.toggle("arts-page", view === "artifacts");  // its layout (app.css)
  for (const p of ["activity", "artifacts"]) $(`nav-${p}`).href = view === "team" ? `#/${p}/${id}` : `#/${p}`;  // from a team, its own first
  if (view === "activity") journalTeam = id || "";
  if (view === "live") poll(loadLive)(); else { liveWait = 0; $("lv-card").close?.(); }  // Back under an open card must not leave it modal and unseen; an unanswered poll isn't stale data on return
  if (view === "artifacts") artTeam = id || "";
  if (view === "new") drawNewTeam();
  if (view === "plugins") openPlugins();
  if (view === "settings") openAppSettings(id, id === "templates" && hash.split("/").length > 3 ? tb : null);  // loaded when it opens, not polled
  if (over) { paintBlocks(); drawRail(); if (view === "automations") poll(drawAutomations)(); if (view === "activity") showJournal(was !== view); if (view === "artifacts") showArtifacts(was !== view); if (view === "dash") { if (was !== view) { nextDue = 0; nextGot = null; } drawDash(); poll(loadNext)(); } if (view === "teams") drawTeams(); if (view === "team") drawTeamHead(); }
  window.scrollTo(0, 0);
}
window.addEventListener("hashchange", route);
// Each history entry remembers the page it was opened from (settings.js goes Back to a template list only if it is there).
if (!history.state) history.replaceState({}, "");  // the one the page was loaded with came from nowhere
window.addEventListener("hashchange", e => { if (!history.state) history.replaceState({ from: new URL(e.oldURL).hash }, ""); });

// The team page shows one of these: the chat, or in its place the settings (the header's gear) or the hire form (the tree's + Hire).
// The chat has one header line, so the gear, Restore and the archived note move into it from the team's.
const TEAM_PANELS = ["chat", "settings", "hire"];
// All its settings are a tab of the app's Settings: its chat's gear (the panel's link when docked) goes there.
function setGear() {
  const own = team === ASSISTANT, gear = $("t-gear");
  gear.href = $("insp-set").href = own ? "#/settings/assistant" : `#/teams/${team}/settings`;
  gear.title = own ? "Assistant settings" : "Team settings"; gear.setAttribute("aria-label", gear.title);
}
function drawPanel() {
  const chat = `#/teams/${team}/chat`, back = $("t-back");
  const from = document.activeElement, was = $("v-team").dataset.tab;
  setGear();
  $("c-team").href = `#/teams/${team}/chat/lead`;
  $("t-gear").setAttribute("aria-current", tab === "settings" ? "page" : "false");
  back.href = chat; back.hidden = tab === "chat";
  for (const x of TEAM_PANELS) $(`tab-${x}`).hidden = x !== tab;
  $("v-team").dataset.tab = tab;
  const acts = $("t-actions");
  if ((acts.parentNode === $("conv-head")) !== (tab === "chat")) {  // only on a change: a moved node loses focus
    tab === "chat" ? $("inspbtn").before(acts) : $("t-head").append(acts);
    if (acts.contains(from)) from.focus();
  }
  drawInsp();
  // ← Chat and Cancel hide with their panel: focus goes back to what opened it. + Hire is gone if its team is folded
  // (then its chevron), and nothing in a folded tree takes focus (then the gear).
  if (tab === "chat" && (from === back || from === $("hire-cancel"))) {
    const link = was === "hire" && ["h", "c"].map(k => $("rail-teams").querySelector(`[data-k="${k}:${team}"]`)).find(e => e?.getClientRects().length);
    (link || $(docked() ? "insp-set" : "t-gear")).focus();  // docked: the gear gives way to the panel's Settings link
  }
  if (tab === "chat") { fit(); restoreScroll(); }
  if (tab === "settings") poll(fillSettings)();
  if (tab === "hire") $("h-name").focus();
}

function switchTeam(t) {
  stash(); swapDraft(null); team = t; $("hire").reset();  // a half-filled hire form is not the next team's
  $("queue").hidden = true; delete $("queue").dataset.k;  // the old team's queue must not stay clickable
  members = []; current = null; topic = ""; next = 0; wantMember = null; setReply();
  $("log").replaceChildren(); pin(true);  // pin() hides the ↓ button
  pins = []; drawPins();  // nor its pins
  closeSearch();
  render();
  guard(loadMembers)();
}
