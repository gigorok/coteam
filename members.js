// ---------- members: the CLI switch (the composer's menu) and hiring ----------
// Moving a member between CLIs starts a new session, so a pick is only armed, and Switch (within 8 s) does it.
// The composer's menu offers it, only to a CLI that is on and installed.
// Before you change this, read docs/dev/page.md.
const CLI_NAMES = { claude: "Claude", codex: "Codex", agy: "Antigravity" };  // agy: Google's Antigravity CLI, off until switched on in Settings
// The CLIs a member's switch shows, their own included; none when there is nowhere to go (or no config yet).
const cliChoices = cur => { const to = Object.keys(CLI_NAMES).filter(k => k === cur || cliOn(k)); return to.length > 1 ? to : []; };
let cliArm = null;  // {team, name, to, who, session, timer}: the one armed switch
const cliRow = (t, name) => teamOf(t)?.members.find(x => x.name === name);
const cliWho = m => JSON.stringify([m.session, m.cli, m.worked]);  // a rehire, a switch made elsewhere or a turn since: not what was confirmed
const cliWorking = (t, m) => m.state === "working" || t === team && !!members.find(x => x.name === m.name)?.busy;  // the chat's poll may know of a turn before the overview does
const cliBusy = (t, m) => cliWorking(t, m) ? `${m.display} is working; stop them first` : null;
const cliWarning = m => `Starts a new session: ${m.display} won't remember this conversation.`;
const cliOn = k => !!(cfg[k]?.on && cfg[k]?.installed);
function dropCliArm() { clearTimeout(cliArm?.timer); cliArm = null; }
// The CLI armed for this member. An arm that no longer holds is dropped for good, not just hidden.
function armedCli(t, name) {
  if (cliArm?.team !== t || cliArm.name !== name) return null;
  const m = cliRow(t, name);
  if (m && !cliWorking(t, m) && cliWho(m) === cliArm.who && cliChoices(m.cli).includes(cliArm.to)) return cliArm.to;
  dropCliArm();
  return null;
}
function drawCliArm() { if (!$("runpop").hidden) drawRuns(); }
function armCli(t, name, to) {  // to: null disarms
  dropCliArm();
  const m = cliRow(t, name);
  if (to && m) {
    cliArm = { team: t, name, to, who: cliWho(m), session: m.session, timer: setTimeout(() => { dropCliArm(); drawCliArm(); }, 8000) };
    guard(async () => {  // the config may have changed in another tab
      await loadCfg(); drawCliArm();
      if (!cliOn(to)) throw new Error(`${CLI_NAMES[to]} is off or not installed`);
    })();
  }
  drawCliArm();
}
// In the queue of the model and effort saves; the server checks the session, which can change while the request waits.
// Read again after, so the menus take the new CLI's models and levels.
// shortcut: once a CLI turned off has removed a picker, turning it on in another tab doesn't bring the picker back; a reload does.
async function switchCli(t, name, cli) {
  const arm = armedCli(t, name) === cli && cliArm;
  armCli(t, name, null);
  if (!arm) return;  // a stale button never sends
  try { await inRunQ(() => api("/api/cli", { name, cli, session: arm.session }, t)); }
  finally { await poll(loadOverview)(); await loadMembers(); }
  if (t === team && name === current) await poll(loadCommands)();  // the old session's slash commands are gone
}
// Newest PAGE items of a list plus a "Show more" footer. The shown count survives redraws (polls) and resets when `key` (team + filter) changes.
const PAGE = 50, shown = {};
function paged(id, key, items, draw, redraw, tag = "div") {
  if (shown[id]?.key !== key) shown[id] = { key, n: PAGE };
  const n = shown[id].n;
  const more = items.length > n && h("button", { class: "small", onclick: () => { shown[id].n += PAGE; redraw(); } }, `Show ${Math.min(PAGE, items.length - n)} more`);
  return [...items.slice(0, n).map(draw), ...(items.length > PAGE ? [h(tag, { class: "muted pager" }, `Showing ${Math.min(n, items.length)} of ${items.length}`, more)] : [])];
}
// ---------- images and files, for the chat thumbnails and the Artifacts page ----------
// Image paths a message names, found like the server's named_files: absolute paths only, trailing .,:;) dropped, normalised.
// A path counts only if it is on the team's list as an existing safe image (no SVG); that list is what the server serves from.
const IMG = /\.(png|jpe?g|gif|webp|bmp)$/i;
function chatImages(text, files) {
  const named = new Set((text.match(/(?<![\w/.~-])\/[\w.@+/-]+/g) || []).map(p => {
    const out = [];
    for (const s of p.replace(/[.,:;)]+$/, "").split("/")) s === ".." ? out.pop() : s && s !== "." && out.push(s);
    return "/" + out.join("/");
  }));
  return files.filter(f => f.exists && IMG.test(f.path) && named.has(f.path));
}
const fileUrl = (f, t = team) => `/api/file?team=${encodeURIComponent(t)}&path=${encodeURIComponent(f.path)}`;
$("hire-cancel").onclick = () => { $("hire").reset(); location.hash = `#/teams/${team}/chat`; };
// "default" = the CLI's own, over the app default the form started with
$("hire").onsubmit = guard(async ev => {
  ev.preventDefault();
  const t = team;
  const r = await api("/api/hire", { name: $("h-name").value, role: $("h-role").value, cli: $("h-cli").value, model: $("h-model").value || "default", effort: $("h-effort").value || "default", icon: $("h-icon").value.trim(), repo: $("h-repo").value, groups: $("h-groups").value });
  if (t === team) {  // a late answer leaves another team's form and page alone
    $("hire").reset();
    wantMember = r.note;  // hire answers with the new member's id
    location.hash = `#/teams/${team}/chat/${r.note}`;
    await loadMembers();
  }
  poll(loadOverview)();
});
function hireEffort() { $("h-effort-note").textContent = effortIgnored($("h-cli").value, $("h-model").value) || "Optional."; }  // agy: where the model's slug decides, a hint
function showModels(set = $("h-model").value) { $("h-model").replaceChildren(...modelOptions($("h-cli").value, set, "CLI default")); $("h-model").value = set; hireEffort(); }
let effortList = { claude: [], codex: [], agy: [] };
function showEfforts() { $("h-effort").replaceChildren(h("option", { value: "" }, "CLI default"), ...(effortList[$("h-cli").value] || []).map(x => h("option", { value: x }, x))); hireEffort(); }
let cfg = {}, cfgErr = "";  // /api/config: per CLI {on, path, installed, model, effort}; cfgErr: why it didn't load (cfg stays the last good one)
let cfgSent = 0, cfgDone = 0, cfgLoad = 0;  // save numbers (settings.js): an answer older than one already applied is stale; load numbers: the same
let cfgLast = null;  // the newest load's promise
const cfgSaving = new Set();  // saves on their way (settings.js): a load's GET goes out only after them, so it can't be answered from the old config
const cfgSave = p => { const q = p.finally(() => cfgSaving.delete(q)); cfgSaving.add(q); return q; };  // a save never waits for a load, so no deadlock
async function loadCfg() {
  const n = ++cfgLoad;
  return cfgLast = (async () => {
    let late = false, t;  // a save that never answers can't lock the forms: after 5 s in all, the GET goes anyway
    const stop = new Promise(r => t = setTimeout(r, 5000)); stop.then(() => late = true);
    while (!late && cfgSaving.size) await Promise.race([Promise.allSettled([...cfgSaving]), stop]);
    clearTimeout(t); return loadCfgNow(n, cfgSent);
  })();
}
async function loadCfgNow(n, sent) {  // each on its own: a failed config keeps the model and effort lists
  const [c, m, e] = await Promise.allSettled(["/api/config", "/api/models", "/api/efforts"].map(u => api(u, null, null)));
  if (n !== cfgLoad) return cfgLast;  // a newer load: its caller waits for that one, so it draws from fresh data
  if (sent !== cfgSent) return;  // a save was sent after this load: its answer may predate what cfg holds or will hold
  if (m.status === "fulfilled") modelList = m.value;
  if (e.status === "fulfilled") effortList = e.value;
  cfgErr = c.status === "fulfilled" ? "" : c.reason.message;
  if (!cfgErr) { cfg = c.value; paintUpdDot(); if (tplMembers) drawTplMembers(); }  // the New team form's "→ Claude" marks follow it
}
function hireClis(first) {  // only the CLIs that are on; the human's picks stay unless their CLI went off
  const s = $("h-cli"), was = s.value, on = Object.entries(CLI_NAMES).filter(([k]) => k === "agy" ? cfg.agy?.on : cfg[k]?.on !== false).map(([k, n]) => [k, k === "claude" ? "Claude Code" : n]);  // agy: off unless on
  s.replaceChildren(...on.map(([k, n]) => h("option", { value: k }, n)));
  const keep = on.some(([k]) => k === was);
  if (keep) s.value = was;
  $("h-submit").disabled = !on.length; $("h-off").hidden = !!on.length;
  if (first || !keep) hireDefaults();
}
function hireDefaults() { const c = cfg[$("h-cli").value] || {}; showModels(c.model || ""); showEfforts(); $("h-effort").value = c.effort || ""; hireEffort(); }
$("h-model").onchange = hireEffort;
$("h-cli").onchange = hireDefaults;  // a Claude model makes no sense for Codex: the new CLI's defaults
$("hire").onreset = () => setTimeout(hireDefaults);  // reset puts "Runs on" back to the first CLI
guard(async () => { await loadCfg(); hireClis(true); delete lastDraw.members; loadMembers(); })();  // the composer's menu lists them
// A CLI may be turned on or off in another window: the config is read again on coming back to this one.
// shortcut: a change made while this page stays focused is seen only on the next return to it; poll the config if that matters
const reloadCfg = poll(async () => { if (!document.hidden) { await loadCfg(); hireClis(); delete lastDraw.members; } });
addEventListener("focus", reloadCfg); addEventListener("visibilitychange", reloadCfg);
setInterval(reloadCfg, 300000);  // a daily version check can end while the page stays focused: the Settings dot follows within 5 min

// ---------- activity page (#/activity[/<team>]): every team's journal, merged by day ----------
// journal: per team {t, members, lines: [{l, day}] entries newest first, err}; journalTeam: the team filter ("" = all); journalSig: the teams it was loaded for
// shortcut: every team's log.md is fetched whole on each open; give /api/journal a line limit when that gets slow
let journal = [], journalTeam = "", journalSig = null, journalSeq = 0;
// shared with the Artifacts page below: both load every team on opening and filter by a team named in the URL
const teamsSig = () => over.teams.map(t => `${t.id} ${!!t.archived} ${t.members.map(m => m.name)}`).join();  // + who is active: a fired author's chip goes
const allTeams = () => asstFirst(byFolder(over.teams).flatMap(([, list]) => list));
const teamName = t => isAssistant(t) ? asstName(t) : t.archived ? `${t.name} (archived)` : t.name;
// loads each team with one(t) and shows what there is as each arrives, so a slow team holds up only itself; old: kept on screen until replaced
async function loadTeams(old, one, show) {
  const teams = allTeams(), got = teams.map(t => old.find(x => x.t.id === t.id)), put = () => show(got.filter(Boolean));
  await Promise.all(teams.map(async (t, i) => { got[i] = await one(t); put(); }));
  put();  // with no teams nothing above did
}
// fills the team select from what is loaded ([{t, err}]); id: the filter ("" = all). picked: the entries to show; note: what is wrong; loading: not there yet
function teamPick(select, loaded, id) {
  loaded = loaded.filter(x => over.teams.some(t => t.id === x.t.id));  // a team deleted since it was loaded is gone at once
  const one = loaded.find(x => x.t.id === id), unknown = id && !over.teams.some(t => t.id === id);
  $(select).replaceChildren(h("option", { value: "" }, "Everyone"), ...loaded.map(x => h("option", { value: x.t.id, selected: x === one }, teamName(x.t))));
  const picked = id && !unknown ? loaded.filter(x => x === one) : loaded, bad = picked.filter(x => x.err);
  const note = [unknown && `No team "${id}": showing all teams.`, bad.length && `Not loaded: ${bad.map(x => `${x.t.name} (${x.err})`).join(", ")}`].filter(Boolean).join(" ");
  return { picked, note, loading: id && !unknown ? !one : loaded.length < over.teams.length };
}
const teamInUrl = (page, id) => history.replaceState(null, "", id ? `#/${page}/${id}` : `#/${page}`);  // a reload keeps the filter
async function loadJournal() {
  const seq = ++journalSeq;
  journalSig = teamsSig();
  await loadTeams(journal, async t => {
    // an unreadable team has no member list: its lines still show, without author chips
    const [log, list] = await Promise.allSettled(["/api/journal", "/api/members"].map(u => api(u, undefined, t.id)));
    // an entry is a dated line, a bullet or a heading, with the other lines under it; one without a date has the day above it
    const lines = [];
    let day = "";
    for (const l of (log.value?.text || "").split("\n").filter(l => l.trim() && !l.startsWith("# "))) {
      const d = journalLine(l, []).day;
      if (lines.length && !d && !/^([-*]|#+) /.test(l)) lines[lines.length - 1].l += "\n" + l;
      else lines.push({ l, day: day = d || day });
    }
    return { t, members: (list.value || []).filter(m => m.state !== "fired" || t.archived), lines: lines.reverse(), err: log.reason?.message };
  }, got => {
    if (seq !== journalSeq) return;  // a newer load started meanwhile
    journal = got;
    drawJournal();
  });
}
// a route change within the page draws at once from what is loaded; opening the page, or other teams, loads
function showJournal(opening) {
  drawJournal();
  if (opening || journalSig !== teamsSig()) poll(loadJournal)();
}
$("a-who").onchange = $("a-mode").onchange = () => drawJournal();
$("a-team").onchange = () => {
  journalTeam = $("a-team").value;
  teamInUrl("activity", journalTeam);
  drawJournal();
};
function dayLabel(day) {
  const d = new Date(day + "T12:00"), y = new Date(); y.setDate(y.getDate() - 1);
  return d.toDateString() === new Date().toDateString() ? "Today" : d.toDateString() === y.toDateString() ? "Yesterday"
    : d.toLocaleDateString([], { weekday: "short", year: "numeric", month: "short", day: "numeric" });
}
// A line's day, the text after it, and for a dated line its author: the longest id or display name ("Build QA") that starts the text and is followed by ":" or a space.
// shortcut: a space ends an author too (prose like "human spotted ..."), so "QA team: x" counts as QA's; require ":" if log.md ever gets one format
function journalLine(l, list) {  // list: the members of the line's team
  const [, day, text = l.replace(/^[-*] /, "")] = /^(?:[-*] )?(\d{4}-\d\d-\d\d) ([^]*)/.exec(l) || [];
  const [by, len] = !day ? [] : list.flatMap(x => [x.name, x.display].map(n => [x, n.length, n]))
    .filter(([, len, n]) => text.slice(0, len).toLowerCase() === n.toLowerCase() && /[: ]/.test(text.charAt(len)))
    .sort((a, b) => b[1] - a[1])[0] || [];
  return { day, text, by, len };
}
function drawJournal() {
  const { picked, note, loading } = teamPick("a-team", journal, journalTeam), prev = $("a-who").value, byName = new Map();  // one entry per name across teams, an active one if any
  // beside teams, the assistant's lead is not "a lead": it is picked by the first filter, by its own name
  const pool = picked.length > 1 ? picked.filter(j => !isAssistant(j.t)) : picked;
  for (const m of pool.flatMap(j => j.members).sort((a, b) => (a.state === "fired") - (b.state === "fired"))) if (!byName.has(m.name)) byName.set(m.name, m);
  $("a-who").replaceChildren(h("option", { value: "" }, "All members"),
    ...[...byName.values()].map(m => h("option", { value: m.name, selected: m.name === prev }, m.state === "fired" ? `${m.display} (fired)` : m.display)));
  const who = $("a-who").value, mode = $("a-mode").value;
  $("a-mode").disabled = !who;
  // mentioning: every picked journal, the assistant's and a team without that member too. A whole word, so "front" is not named by
  // "front-chatfont". The assistant's name may hold anything: it is escaped, and no boundary is asked past an end that is no letter
  const names = new Set([who, ...pool.flatMap(j => j.members).filter(m => m.name === who).map(m => m.display)]);
  const word = "[\\p{L}\\p{N}_-]", inWord = c => new RegExp(word, "u").test(c);
  const whole = n => (inWord(n[0]) ? `(?<!${word})` : "") + n.replace(/[.*+?^${}()|[\]\\]/g, "\\$&") + (inWord(n.at(-1)) ? `(?!${word})` : "");
  const named = who && mode === "named" && new RegExp([...names].map(whole).join("|"), "iu");
  const lines = (who && !named ? pool : picked).flatMap(j => j.lines.filter(({ l }) => !who || (named ? named.test(l) : journalLine(l, j.members).by?.name === who)).map(x => ({ ...x, j })))
    .sort((a, b) => b.day.localeCompare(a.day));  // stable: within a day each team's own order, teams in the rail's
  let last;  // the day of the heading above
  const draw = ({ l, day, j }) => {
    const { text, by, len } = journalLine(l, j.members), chips = s => mentions(s, j.members, j.t.id);
    const head = day !== last && h("li", { class: "day" }, el("h3", "", day ? dayLabel(day) : "No date"));
    last = day;
    const own = by && isAssistant(j.t) && by.name === "lead";  // its name once: as the author, with no team before it
    return [head, h("li", null, !own && h("a", { class: "jteam", href: `#/teams/${j.t.id}` }, teamName(j.t)),
      by ? [mention(by.name, own ? by.display : text.slice(0, len), j.t.id), chips(text.slice(len))] : chips(text))].filter(Boolean);
  };
  const lineRows = () => $("journal").querySelectorAll("li:not(.day, .pager)");
  // the pager button was replaced: focus goes to the first new line, to its team's link or, the assistant's own having none, its author
  const more = () => { const n = lineRows().length; drawJournal(); lineRows()[n]?.querySelector("a, button").focus(); };
  const rows = paged("journal", journalTeam + "|" + who + "|" + mode, lines, draw, more, "li").flat();  // even when empty: a filter change resets the count
  $("a-note").textContent = note;
  $("journal").replaceChildren(...(lines.length ? rows
    : [el("li", "muted", !over.teams.length ? "No teams yet." : loading ? "Loading…" : who ? `No lines ${mode === "named" ? "name" : "by"} this member.` : "No journal lines yet.")]));
}

// ---------- artifacts page (#/artifacts[/<team>]): every team's files and links in a table, and a preview of the one picked ----------
// what the team wrote or named in answers, and URLs from the chats (found and labelled by the server, never fetched)
// artifacts: per team {t, items, err}; artTeam, artSig, artSeq: as for the journal; artOld: oldest first;
// artSel: the key of the picked row; artRows: the rows on screen by key; artShown: what the preview was drawn for
// shortcut: every open fetches all teams' file and link lists; give the endpoints a limit when that gets slow
let artifacts = [], artTeam = "", artSig = null, artSeq = 0, artOld = false, artSel = null, artShown = "", artRows = new Map(), artKind = "";
async function loadArtifacts() {
  const seq = ++artSeq;
  artSig = teamsSig();
  await loadTeams(artifacts, async t => {
    const [files, links] = await Promise.allSettled(["/api/files", "/api/links"].map(u => api(u, undefined, t.id)));
    return { t, err: (files.reason || links.reason)?.message,
      items: [...(files.value || []).map(f => ({ ...f, kind: "files" })), ...(links.value || []).filter(l => /^https?:\/\//.test(l.url)).map(l => ({ ...l, kind: "links" }))] };
  }, got => {
    if (seq !== artSeq) return;
    artifacts = got;
    drawArtifacts();
  });
}
function showArtifacts(opening) {
  if (opening) artShown = null;  // a file may have been edited in place since: fetch the preview again
  drawArtifacts();
  if (opening || artSig !== teamsSig()) poll(loadArtifacts)();
}
$("f-kind").onclick = e => {
  const kind = e.target.dataset?.kind;
  if (kind == null) return;
  artKind = kind;
  for (const b of e.currentTarget.children) b.setAttribute("aria-pressed", String(b === e.target));
  drawArtifacts();
};
$("f-team").onchange = () => {
  artTeam = $("f-team").value;
  teamInUrl("artifacts", artTeam);
  drawArtifacts();
};
$("f-when").onclick = () => { artOld = !artOld; drawArtifacts(); };
// on the document: WebKit does not focus a clicked button, so the key can come from body. A dialog or a text field keeps its Escape.
document.addEventListener("keydown", e => {
  if (e.key !== "Escape" || view !== "artifacts" || $("f-prev").hidden || e.defaultPrevented || e.isComposing || document.querySelector("dialog[open]") || e.target.matches?.("input, textarea")) return;
  e.preventDefault(); closePreview();
});
const artKey = f => `${f.t.id} ${f.path || f.url}`;
// a link the server could only name by its host ("docs.google.com") is named by the end of its path
const artName = f => {
  if (!f.url) return f.path.split("/").pop();
  try {
    const u = new URL(f.url), parts = u.pathname.split("/").filter(s => s && !/^(d|edit|view|preview)$/.test(s));  // a Google doc ends in /d/<id>/edit
    return f.label === u.hostname && parts.length ? parts.slice(-2).join("/") : f.label;
  } catch (e) { return f.label; }
};
const artBy = f => (f.t.members || []).find(m => m.name === f.by)?.display || f.by;
const fileSize = n => n < 1024 ? `${n} B` : n < 2 ** 20 ? `${Math.round(n / 1024)} kB` : `${(n / 2 ** 20).toFixed(1)} MB`;
const artTeamLink = f => h("a", { class: "jteam", href: `#/teams/${f.t.id}` }, teamName(f.t));
function drawArtifacts() {
  const { picked, note, loading } = teamPick("f-team", artifacts, artTeam);
  const items = picked.flatMap(a => a.items.filter(x => !artKind || x.kind === artKind).map(x => ({ ...x, t: a.t })))
    .sort((a, b) => (new Date(b.ts) - new Date(a.ts)) * (artOld ? -1 : 1));
  artRows = new Map();
  const draw = f => {
    const key = artKey(f), name = artName(f), btn = h("button", { type: "button", class: "aname" }, name);  // its click reaches the row's
    const ext = f.url ? "link" : name.includes(".") ? name.split(".").pop().toUpperCase() : "file";
    const tr = h("tr", { class: f.exists === false ? "gone" : null, "aria-current": key === artSel && "true", onclick: e => { if (!e.target.closest("a")) pickArtifact(f); } },
      h("td", { title: f.path || f.url }, h("div", { class: "nm" }, h("span", { class: "kind", role: "img", "aria-label": ext }, f.url ? "↗" : ext.slice(0, 3)), btn,
        f.exists === false && el("span", "miss", "missing"),
        el("span", "where mono muted", f.url ? f.url.replace(/^https?:\/\//, "") : f.path.split("/").slice(-3, -1).join("/") + "/"))),
      isAssistant(f.t) ? h("td") : h("td", { title: teamName(f.t) }, artTeamLink(f)),
      h("td", { title: artBy(f) }, artBy(f)),
      el("td", "num", f.url || !f.exists ? "" : fileSize(f.size)),
      h("td", { class: "num", title: stamp(f.ts) }, agoShort(f.ts)));
    artRows.set(key, { tr, btn });
    return tr;
  };
  $("f-note").textContent = note;
  $("f-count").textContent = loading && !items.length ? "" : `${items.length} item${items.length === 1 ? "" : "s"}`;
  $("f-th-when").setAttribute("aria-sort", artOld ? "ascending" : "descending");
  $("f-when").textContent = artOld ? "When ↑" : "When ↓";
  const more = () => { const n = artRows.size; drawArtifacts(); [...artRows.values()][n]?.btn.focus(); };  // the pager button was replaced
  const rows = paged("files", artTeam + "|" + artKind + "|" + artOld, items, draw, more);  // even when empty: a filter change resets the count
  $("f-more").replaceChildren(...(items.length > PAGE ? rows.splice(-1) : []));  // the pager can't be a table row
  $("f-list").replaceChildren(...rows);
  $("f-table").hidden = !items.length;
  $("f-empty").hidden = !!items.length;
  $("f-empty").textContent = items.length ? "" : !over.teams.length ? "No teams yet." : loading ? "Loading…" : "Nothing yet. Files show up when a member writes them with an edit tool or names them in an answer; links when someone mentions one in a chat.";
  drawPreview(items.find(f => artKey(f) === artSel));
}
function pickArtifact(f) {
  artSel = f ? artKey(f) : null;
  for (const [key, { tr }] of artRows) key === artSel ? tr.setAttribute("aria-current", "true") : tr.removeAttribute("aria-current");
  drawPreview(f);
}
function closePreview() {
  const row = artRows.get(artSel);
  pickArtifact(null);
  (row?.btn || $("f-when")).focus();  // sorting can move the picked row off the page
}
function drawPreview(f) {
  const key = f ? JSON.stringify([artKey(f), f.ts, f.size, f.exists, teamName(f.t)]) : "";
  if (key === artShown) return;  // a redraw keeps the panel's scroll and text selection
  artShown = key;
  const box = $("f-prev");
  box.hidden = !f;
  if (!f) return box.replaceChildren();
  const url = f.url || fileUrl(f, f.t.id), img = !f.url && IMG.test(f.path), body = h("div", { class: "entry doc" });  // .entry styles md()
  const row = (k, ...v) => [el("dt", "", k), h("dd", null, ...v)];
  const today = new Date(f.ts).toDateString() === new Date().toDateString();
  const inTeam = !f.url && f.path.startsWith(`${f.t.home}/`);  // a file in the team folder is shown from there, as <id>/...
  if (f.exists === false) body.append(el("p", "muted", `This file is missing, last seen ${ago(f.ts)}.`));
  else if (img) body.append(h("a", { href: url, target: "_blank", rel: "noopener", onclick: viewImage },
    h("img", { src: url, alt: artName(f), onerror: e => e.target.parentNode.replaceWith(el("p", "muted", "Could not load the image.")) })));
  else if (!f.url) {
    if (!/\.(md|csv|html)$/i.test(f.path)) body.append(el("p", "muted", "No preview for this kind of file."));
    // shortcut: up to 1 MB is sent for a few first lines, so a bigger file has no preview; ask for a range if that matters
    else if (f.size > 2 ** 20) body.append(el("p", "muted", "Too big to preview."));
    else { body.append(el("p", "muted", "Loading…")); previewText(url, body, /\.md$/i.test(f.path)); }
  }
  box.replaceChildren(
    h("div", { class: "bar" }, h("h2", { title: artName(f) }, artName(f)),
      f.exists !== false && h("a", { class: "btn small", href: url, target: "_blank", rel: "noopener", onclick: img ? viewImage : null }, "Open"),
      h("button", { type: "button", class: "small", "aria-label": "Close preview", onclick: closePreview }, "×")),
    h("dl", null, isAssistant(f.t) ? null : row("Team", artTeamLink(f)), row(f.url ? "Shared by" : "Written by", h("span", { title: stamp(f.ts) }, `${artBy(f)}, ${today ? "today " : ""}${time(f.ts)}`)),
      f.url ? row("URL", h("a", { class: "ext mono", href: url, title: url, target: "_blank", rel: "noopener" }, url))
        : row("Path", h("span", { class: "mono", title: f.path }, inTeam ? f.t.id + f.path.slice(f.t.home.length) : f.path)),
      !f.url && f.exists && row("Size", fileSize(f.size))),
    ...(f.url ? [] : [body]));  // a link has nothing to show beyond its URL
}
// the first lines of a text file, from the endpoint Open uses; a late answer lands in a panel no longer shown
async function previewText(url, body, markdown) {
  try {
    const r = await fetch(url);
    if (!r.ok) throw new Error((await r.json()).error);
    // the listed size may be old: the file can have grown since
    if (+r.headers.get("Content-Length") > 2 ** 20) { r.body.cancel(); return body.replaceChildren(el("p", "muted", "Too big to preview.")); }
    const all = await r.text(), text = all.split("\n", 30).join("\n").slice(0, 4000);
    // no blank line after a heading; the odd parts are code fences, left as they are
    const tight = () => text.split(/^(```[^]*?(?:^```|(?![^])))/m).map((s, i) => i % 2 ? s : s.replace(/^(#{1,3} .*)\n\n+/gm, "$1\n")).join("");
    body.replaceChildren(...(markdown ? md(tight()) : [el("pre", "", text || "(empty)")]), ...(text.length < all.length ? [el("p", "muted", "First lines of the file.")] : []));
    body.querySelectorAll(".mention").forEach(b => b.replaceWith(b.textContent));  // md() chips name the open team's members, not this file's
  } catch (e) { body.replaceChildren(el("p", "muted", `Could not load: ${e.message}`)); }
}
