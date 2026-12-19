// ---------- members: the CLI switch (the composer's menu) and hiring ----------
// Moving a member between CLIs starts a new session, so a pick is only armed, and Switch (within 8 s) does it.
// The composer's menu offers it, only to a CLI that is on and installed.
// Before you change this, read docs/dev/page.md and docs/dev/live.md.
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
  const r = await api("/api/hire", { name: $("h-name").value, role: $("h-role").value, cli: $("h-cli").value, model: $("h-model").value || "default", effort: $("h-effort").value || "default", icon: $("h-icon").value.trim(), permanent: $("h-perm").checked, repo: $("h-repo").value, groups: $("h-groups").value });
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
  if (!cfgErr) { cfg = c.value; if (tplMembers) drawTplMembers(); }  // the New team form's "→ Claude" marks follow it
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

// ---------- live page (#/live): the last hour, a lane per member, and the messages between them ----------
// Turns and messages come from /api/live; who is stuck right now comes from the overview.
// shortcut: 1 h only, and queued or blocked show from the last turn's end (when they began isn't recorded)
let liveData = null, liveBusy = false, liveWait = 0, lvCard = null;  // liveWait: when the oldest unanswered poll was asked, 0 once answered
let lvTeam = "", lvAll = false, lvOnly = "";  // until a reload: a team id or "f:<folder>"; idle members too; only those in this state
const lvOpen = new Set();  // teams whose idle members show
let lvSeq = 0;  // numbers the card's asks: an answer older than the one it shows is dropped
$("lv-team").onchange = e => { lvTeam = e.target.value; drawLive(); };
$("lv-all").onchange = e => { lvAll = e.target.checked; drawLive(); };
function lvStale() {
  const text = liveWait && Date.now() - liveWait > 8e3 ? "Data is stale: no fresh answer for 10 s" : "";
  if ($("lv-stale").textContent !== text) $("lv-stale").textContent = text;  // a live region: not rewritten every poll
}
// the card's member as /api/members has them now: their running turn's pid and tokens
const lvMember = c => api("/api/members", undefined, c.t.id).then(list => list.find(x => x.name === c.m.name));
async function loadLive() {
  if (view !== "live") return;
  liveWait ||= Date.now();
  lvStale();
  if (liveBusy) return;  // one request at a time: a slow one isn't overtaken by the next poll
  liveBusy = true;
  try {
    const c = $("lv-card").open ? lvCard : null, seq = ++lvSeq, now = c && !c.done ? await lvMember(c).catch(() => null) : null;  // before the turns: see openTurn
    const d = await api("/api/live?since=60", undefined, null);
    liveWait = 0;
    lvStale();
    if (view !== "live") return;
    liveData = d;
    drawLive();
    if (c && c === lvCard) lvFill(c, seq, d, now);
  } finally { liveBusy = false; }
}
// where a time is across the lanes, in %: `since` at the left edge, "now" a little short of the right one
function lvScale(d) {
  const a = Date.parse(d.since), b = Date.parse(d.now) + 132e3;
  return ts => Math.min(100, Math.max(0, (Date.parse(ts) - a) / (b - a) * 100));
}
// how a turn's bar looks and what it says; a schedule's message starts with the prefix post() puts (schedules.py)
function lvTurn(u) {
  const auto = !!u.text?.startsWith("[schedule] ");
  const answered = !!(u.to_you && u.end && u.outcome !== "failed");  // a failed turn has its own right edge
  return { from: auto ? "automation" : u.from, text: auto ? u.text.slice(11) : u.text || "", answered,
    cls: ["tb", !u.end && "working", u.outcome === "failed" && "failed", auto ? "auto" : u.from === "you" && "you", answered && "foryou"].filter(Boolean).join(" ") };
}
// a member (from the overview) at the right edge: the glyph, the label's note and, when stuck, the hatched span up to now
function lvState(m) {
  const need = m.name === "lead" && needsOf(m.status_text), working = m.state === "working";
  const kind = working ? "" : need ? "needs" : m.state === "blocked" || m.state === "queued" ? m.state : "";
  return { st: need ? "needs" : m.state, kind,
    note: need ? "needs you" : working ? (m.since ? span(m.since.ts) : "working") : m.queued ? `${m.queued} queued` : m.state === "idle" ? "" : m.state,
    text: kind === "needs" ? `Needs you: ${need}` : kind === "blocked" ? m.status : kind ? `${m.queued} message${m.queued > 1 ? "s wait" : " waits"}` : "" };
}
// by the turns, which can be newer than the overview's state
const lvRuns = m => m.turns.length > 0 && !m.turns.at(-1).end;
// What a lane is doing, for its Now cell and whether it shows: the glyph's state, but a turn the overview hasn't caught up
// with runs, and a finished one whose answer went to you is told apart from done and idle.
// shortcut: "answer for you" lasts until the member's next turn or the hour is up, read or not
const lvKind = (m, s) => s.st !== "needs" && lvRuns(m) ? "working" : (s.st === "done" || s.st === "idle") && m.turns.length && lvTurn(m.turns.at(-1)).answered ? "answer" : s.st;
const bare = s => (s || "").replace(/^(blocked|done)\b:?\s*/i, "") || s;  // the second line or the glyph says which
// The Now cell's two lines: `top` with how long (`fig`), then `sub` with the plan and queue figures
function lvNow({ m, om, s, kind }, o) {
  if (kind === "working") {
    const u = lvRuns(m) ? m.turns.at(-1) : null, start = u?.start || om?.since?.ts, c = compacting(om), stall = !c && stalled(om), plan = om?.plan;
    return { tone: "work", top: u && lvTurn(u).text || first(om?.since?.text) || "working", fig: start && span(start),
      sub: c ? `compacting context, ${span(c)}` : stall ? stall.textContent : om?.step, subTone: (c || stall) && "work",
      plan: !c && !stall && plan?.length ? `plan ${doneIn(plan)}/${plan.length}` : "", queued: om?.queued ? `${om.queued} queued` : "" };
  }
  const stuck = (top, ts, tone, sub) => ({ top, fig: ts && span(ts), tone, sub, subTone: tone });
  if (kind === "needs") return stuck(needsOf(om.status_text), om.status_ts, "work", "needs you");
  if (kind === "blocked") return { ...stuck(bare(om.status), om.status_ts, "block", "blocked"), full: om.status };
  if (kind === "failed") return { top: first(om.error?.text), full: om.error?.text, fig: om.error && ago(om.error.ts), tone: "block", sub: "failed", subTone: "block" };
  if (kind === "queued") return { top: s.text, sub: o.over && !o.archived && (spendUnknown(o) ? "usage unknown" : "daily limit reached"), subTone: "queue" };
  if (kind === "answer") {
    // the overview's answer only if it is from the marked turn: it can be a later one, to a peer, or an earlier one
    const u = m.turns.at(-1), at = Date.parse(om?.answer?.ts), a = !(at < Date.parse(u.start)) && at <= Date.parse(u.end) ? om.answer : null;
    return { top: first(a?.text) || lvTurn(u).text, full: a?.text, fig: ago(u.end), tone: "foryou", sub: "answer for you", subTone: "foryou" };
  }
  if (kind === "done") return { quiet: true, top: bare(om.status) || "done", full: om.status, fig: om.status_ts && ago(om.status_ts) };
  return { quiet: true, top: m.fired ? "fired" : "idle" };
}
// agent text often has markdown marks: paired ones go, a glob's stars (src/**/test) and what is in backticks stay
const unmark = s => s.replace(/(`[^`]*`)|(?<![\w/*])\*\*(?![\s/*])(.+?)(?<![\s/*])\*\*(?![\w/*])/g, "$1$2").replace(/`([^`]*)`/g, "$1");
// a click opens the chat, as the name does: not a second tab stop
function lvCell(t, r, o) {
  const v = lvNow(r, o), line = (cls, text, ...figs) => h("span", {}, el("span", cls, text), figs);
  const fig = (text, tone) => text && el("span", `nw-f ${tone || ""}`, text);
  return h("a", { class: v.quiet ? "nw quiet" : "nw", href: `#/teams/${t.id}/chat/${r.m.name}`, tabindex: "-1", title: [v.full || v.top, v.sub].filter(Boolean).join("\n") },
    line("nw-t", unmark(v.top || ""), fig(v.fig, v.tone)),
    (v.sub || v.plan || v.queued) && line(`nw-s ${v.subTone || ""}`, v.sub || "", fig(v.plan), fig(v.queued, "queue")));
}
// a long name keeps its end ("Integration tests 2"), which tells two apart
const lvName = s => h("span", { class: "lv-nm" }, s.length > 14 ? [el("span", "", s.slice(0, -6)), el("span", "end", s.slice(-6))] : el("span", "", s));
// Where a lane's turns are drawn, [left, width] in %. Right to left: a bar ends no later than the next one begins (the last
// no later than now) and is at least `min` wide for the pointer, so a short one grows leftward.
// shortcut: a burst of short turns spreads back from when it happened; group them if that misleads. `min` follows a window resize only at the next redraw.
function lvSpans(turns, X, now, min) {
  let limit = now;
  return [...turns].reverse().map(u => {
    const right = Math.min(u.end ? X(u.end) : now, limit), left = Math.max(0, Math.min(u.start ? X(u.start) : 0, right - min));
    limit = left;
    return [left, Math.max(min, right - left)];
  }).reverse();
}
function lvBar(t, m, u, [left, width]) {
  const v = lvTurn(u);
  const label = `${m.display}: ${u.start ? time(u.start, true) : "earlier"} to ${u.end ? time(u.end, true) : "now"}, ${u.end ? u.outcome || "turn" : "working"}${v.answered ? ", answer for you" : ""}${v.text ? `: ${v.text}` : ""}`;
  return h("button", { type: "button", class: v.cls, style: `left:${left}%;width:${width}%`, title: label, "aria-label": label, "data-k": `tb:${t.id}/${m.name}/${u.start}`,
    onclick: () => openTurn(t, m, u) });
}
const lvSvg = (tag, attrs, ...kids) => {
  const e = document.createElementNS("http://www.w3.org/2000/svg", tag);
  for (const k in attrs) e.setAttribute(k, attrs[k]);
  e.append(...kids);
  return e;
};
// from the sender's lane (y px) down or up to the start of the receiver's turn; x in % (only lines, circles and nested svgs take that)
function lvArrow(x, from, to) {
  const down = to > from, y1 = from + (down ? 12 : -12), y2 = to + (down ? -12 : 12);
  return [lvSvg("line", { x1: x, x2: x, y1, y2: y2 + (down ? -4 : 4) }), lvSvg("circle", { cx: x, cy: y1, r: 2.6 }),
    lvSvg("svg", { x, y: y2, overflow: "visible" }, lvSvg("path", { d: `M0 0l-4 ${down ? -7 : 7}h8z` }))];
}
// The arrows are faint. The member under the pointer, or with the keyboard's focus if a key was used last, shows theirs in
// full, and the members at the other ends get a mark. A redraw applies it again; by member, so it doesn't flicker.
let lvHover = "", lvKeys = true, lvShown = null;  // lvShown: whose arrows are lit, null after a redraw
function lvMark() {
  const box = $("lv-tl"), f = document.activeElement, peers = new Set();
  const key = lvKeys && box.contains(f) && f.closest("[data-lane]")?.dataset.lane || lvHover;
  if (key === lvShown) return;  // every pointer move and keypress comes here
  lvShown = key;
  for (const a of box.querySelectorAll(".lv-arrow")) {
    const { from, to } = a.dataset, on = from === key || to === key;
    a.classList.toggle("on", on);
    if (on) peers.add(from === key ? to : from);
  }
  for (const row of box.querySelectorAll("[data-lane]")) row.classList.toggle("peer", peers.has(row.dataset.lane));
}
const lvPoint = e => { lvHover = e.target.closest?.("[data-lane]")?.dataset.lane || ""; lvMark(); };
$("lv-tl").onpointerover = lvPoint;  // also when a scroll brings another lane under a resting pointer
$("lv-tl").onpointermove = e => { lvKeys = false; lvPoint(e); };
$("lv-tl").onpointerdown = () => { lvKeys = false; lvMark(); };
$("lv-tl").onpointerleave = () => { lvHover = ""; lvMark(); };
$("lv-tl").addEventListener("focusin", lvMark);
$("lv-tl").addEventListener("focusout", lvMark);
document.addEventListener("keydown", () => { lvKeys = true; lvMark(); });
function drawLive() {
  if (view !== "live" || !liveData || !over) return;
  const d = liveData, working = over.teams.some(t => t.members.some(m => m.state === "working"));
  if (unchanged("live", working, lvTeam, lvAll, lvOnly, [...lvOpen], d.teams, d.messages, over.teams)) return;  // not `now`: with nobody working, once a minute is enough
  const w = $("lv-tl").clientWidth - 2, track = w - 150 - Math.min(320, Math.max(200, .26 * w));  // app.css's columns
  const X = lvScale(d), now = X(d.now), min = 800 / Math.max(100, track), ids = allTeams().map(t => t.id), lanes = {}, sections = [];
  const listed = d.teams.filter(t => t.id !== ASSISTANT || !t.archived).sort((a, b) => ordAt(ids, a.id) - ordAt(ids, b.id)), pick = $("lv-team");
  const folders = byFolder(teamsOnly(over.teams).filter(t => !t.archived && listed.some(x => x.id === t.id))).map(g => g[0]).filter(Boolean);
  const sig = JSON.stringify([folders, listed.map(t => [t.id, teamName(t)])]);
  if (!(lvTeam.startsWith("f:") ? folders.includes(lvTeam.slice(2)) : listed.some(t => t.id === lvTeam))) lvTeam = "";  // gone from the page: all teams again
  if (pick.dataset.sig !== sig) {  // only when the teams change: a redraw would disturb an open list
    pick.dataset.sig = sig;
    const option = (value, text) => h("option", { value, selected: value === lvTeam }, text), teamOptions = teamsOnly(listed).map(t => option(t.id, teamName(t)));
    pick.replaceChildren(option("", "Everyone"), ...listed.filter(isAssistant).map(t => option(t.id, teamName(t))), ...folders.length ? [h("optgroup", { label: "Folders" }, folders.map(f => option(`f:${f}`, f))), h("optgroup", { label: "Teams" }, teamOptions)] : teamOptions);
  }
  const folderOf = id => { const o = over.teams.find(x => x.id === id); return o && !o.archived && !isAssistant(o) && o.folder || ""; };
  const teams = listed.filter(t => !lvTeam || t.id === lvTeam || lvTeam === `f:${folderOf(t.id)}`).map(t => {
    const o = over.teams.find(x => x.id === t.id);
    return { t, o, list: t.members.map(m => {
      const om = o?.members.find(x => x.name === m.name), s = om ? lvState(om) : { st: "idle", note: m.fired ? "fired" : "" };
      return { m, om, s, kind: lvKind(m, s) };
    }) };
  });
  const stuck = { needs: "need you", blocked: "blocked", failed: "failed", queued: "queued" };
  const counts = Object.entries(stuck).flatMap(([k, what]) => {
    const n = teams.reduce((sum, x) => sum + x.list.filter(r => r.kind === k).length, 0);
    return n || lvOnly === k ? [h("button", { type: "button", class: "lv-count", "aria-pressed": String(lvOnly === k), "data-k": `n:${k}`, onclick: () => { lvOnly = lvOnly === k ? "" : k; drawLive(); } },
      h("span", { class: `st ${k}`, "aria-hidden": "true" }), `${n} ${n === 1 && k === "needs" ? "needs you" : what}`)] : [];
  });
  let y = 28, shown = 0;  // the axis row; the heights are app.css's, for the arrows
  for (const { t, o, list } of teams) {
    const own = isAssistant(t), on = r => lvOnly ? r.kind === lvOnly : own || lvAll || !["done", "idle"].includes(r.kind);  // the assistant's lane always shows
    const active = list.filter(on), idle = lvOnly ? [] : list.filter(r => !on(r)), open = lvOpen.has(t.id);
    if (lvOnly && !active.length) continue;
    const name = t.archived ? `${t.name} (archived)` : t.name;
    const note = t.unreadable ? "unreadable files" : o?.over && !o.archived ? `${spendUnknown(o) ? "" : "daily limit reached: "}${o.over}, new turns wait` : "";
    const sums = ["working", ...Object.keys(stuck)].flatMap(k => {
      const n = list.filter(r => r.kind === k).length;
      return n ? [h("span", { class: "nw-n", title: `${n} ${k === "needs" ? (n === 1 ? "needs you" : "need you") : k}` }, st(k), String(n))] : [];
    });
    const head = own && list.length ? "" : name;  // the assistant's lane says who: a heading is only for its cap or bad files
    const rows = own && list.length && !note ? [] : [h("div", { class: "lv-row lv-grp" }, h("div", { class: "lv-name", title: head }, lvName(head)), h("div", { class: "nw" }, h("span", {}, sums)),
      h("div", { class: "lv-track" }, note && (t.unreadable ? h("span", { class: "lv-cap", title: note }, note) : h("a", { class: "lv-cap", title: note, href: capHref(t.id), "data-k": `cap:${t.id}`, onclick: toCap(t.id) }, note))))];
    y += 28 * rows.length;
    const lane = r => {
      const { m, s, kind } = r, state = kind === "answer" ? s.st : kind, spans = lvSpans(m.turns, X, now, min), bars = m.turns.map((u, i) => lvBar(t, m, u, spans[i]));
      const last = m.turns.at(-1)?.end, from = last ? X(last) : 0;
      if (kind === s.kind && !lvRuns(m) && now > from) bars.push(h("span", { class: `sp ${s.kind}`, style: `left:${from}%;width:${now - from}%`, title: s.text }));
      if (lvRuns(m)) bars.push(h("span", { class: "lv-end", style: `left:${now}%;${spin("working") || ""}` }));
      rows.push(h("div", { class: "lv-row", "data-lane": `${t.id}/${m.name}` }, h("a", { class: "lv-name", href: `#/teams/${t.id}/chat/${m.name}`, "data-k": `ln:${t.id}/${m.name}`, title: m.display, "aria-label": [m.display, state, state === s.st && s.note !== s.st && s.note].filter(Boolean).join(", ") },
        st(state), lvName(m.display)), lvCell(t, r, o), h("div", { class: "lv-track" }, bars)));
      lanes[`${t.id}/${m.name}`] = y + 20;
      y += 40;
      shown++;
    };
    active.forEach(lane);
    if (idle.length) {
      rows.push(h("div", { class: "lv-row lv-fold" }, h("button", { type: "button", class: "lv-name", "aria-expanded": String(open), "data-k": `li:${t.id}`, onclick: () => { open ? lvOpen.delete(t.id) : lvOpen.add(t.id); drawLive(); } },
        el("span", "chev", open ? "▾" : "▸"), `${idle.length} idle`), h("div", { class: "nw" }), h("div", { class: "lv-track" })));
      y += 28;
      if (open) idle.forEach(lane);
    }
    sections.push(h("div", { class: "lv-sec" }, rows));  // its heading sticks while its rows scroll by
  }
  const ticks = [], times = [];
  for (let ts = Math.ceil(Date.parse(d.since) / 6e5) * 6e5; ts < Date.parse(d.now); ts += 6e5) {
    const iso = new Date(ts).toISOString(), left = `left:${X(iso)}%`;
    ticks.push(h("span", { class: "lv-tick", style: left }));
    if (Date.parse(d.now) - ts > 12e4) times.push(h("span", { class: "lv-time", style: left }, time(iso, true)));  // else the edge cuts it
  }
  // shortcut: a message to or from a folded or filtered member has no arrow; point it at the "idle" row if that's missed
  const arrows = d.messages.flatMap(x => {
    const a = `${x.from_team ?? x.team}/${x.from}`, b = `${x.team}/${x.to}`, from = lanes[a], to = lanes[b];  // from_team: a sender in another team
    return from && to ? [lvSvg("g", { class: "lv-arrow", "data-from": a, "data-to": b }, ...lvArrow(`${X(x.t)}%`, from, to))] : [];
  });
  const layer = h("div", { class: "lv-layer", "aria-hidden": "true" }, ticks, lvSvg("svg", { width: "100%", height: y }, lvSvg("g", { transform: "translate(6 0)" }, ...arrows)),
    h("span", { class: "lv-now", style: `left:${now}%` }));
  const count = teams.reduce((n, x) => n + x.list.length, 0);
  const axis = h("div", { class: "lv-row lv-axis" }, h("div", { class: "lv-name", title: `${teamsOnly(teams.map(x => x.t)).length} team${teamsOnly(teams.map(x => x.t)).length === 1 ? "" : "s"}` }, `${shown === count ? "" : `${shown} of `}${count} member${count === 1 ? "" : "s"}`),
    h("div", { class: "nw" }, el("b", "", `Now ${time(d.now, true)}`)), h("div", { class: "lv-track", "aria-hidden": "true" }, times));
  keepFocus($("lv-stuck"), () => $("lv-stuck").replaceChildren(...counts.flatMap((b, i) => i ? [el("span", "muted", "·"), b] : [b])));
  keepFocus($("lv-tl"), () => $("lv-tl").replaceChildren(sections.length ? h("div", { class: "lv-box" }, layer, axis, sections) : el("p", "empty", lvOnly ? "No members match." : "No teams yet.")));
  lvShown = null; lvMark();
}
// The card of a bar: who asked, what, when; Open chat, and Stop while it runs. It follows the polls while open.
const lvWhen = u => u.end ? `${u.start ? time(u.start) : "earlier"} to ${time(u.end)}${u.outcome ? `, ${u.outcome}` : ""}` : u.start ? `working ${span(u.start)}, since ${time(u.start)}` : "working";
// What a later /api/live answer says about the card's turn. `seq`: when it was asked (lvSeq); `now`: the member as asked before it.
function lvFill(c, seq, d, now) {
  if (seq < c.seq) return;
  c.seq = seq;
  const turns = d.teams.find(x => x.id === c.t.id)?.members.find(x => x.name === c.m.name)?.turns, last = turns?.at(-1);
  // shortcut: two turns with the same sender and text starting in the same second look alike; add a turn id to /api/live if that happens
  const u = turns?.find(x => x.start === c.u.start && x.from === c.u.from && x.text === c.u.text);
  const noStop = () => { if (c.stop) { if (document.activeElement === c.stop) c.close.focus(); c.stop.remove(); c.stop = null; } };
  // a long turn whose start left the log tail can't be told from a later one any more: no tokens or Stop for it
  if (!u && last && !last.end && !last.start) { c.tok.textContent = ""; return noStop(); }
  if (u) c.when.textContent = lvWhen(u);
  else if (!c.done) c.when.textContent = "ended";
  if (u && u === last && !u.end) {
    const out = outTok(now);  // "↓ 1.2k tokens"; "" for Codex and before the model's first
    c.tok.textContent = out ? `This turn: ${out.slice(2)} out` : "";
    if (c.stop) { c.pid = now?.turn; c.stop.disabled = !c.pid; }
  } else {
    c.done = true;
    c.tok.textContent = "";
    noStop();
  }
}
// where focus goes when a bar, a lane or an Idle row is gone (its member folded or was filtered): the lane, the team's Idle row, the Team filter
function lvNear(key) {
  const [, t, m] = /^(?:tb|ln|li):([^/]+)\/?([^/]*)/.exec(key);
  const all = [...$("lv-tl").querySelectorAll("a, button")];
  return [key, `ln:${t}/${m}`, `li:${t}`].map(k => all.find(e => e.dataset.k === k)).find(Boolean) || $("lv-team");
}
function openTurn(t, m, u) {
  const box = $("lv-card"), v = lvTurn(u), err = el("p", "lv-err"), close = () => box.close();
  err.setAttribute("role", "alert");
  // pid: the turn the card was opened on, so a late Stop leaves the next one alone
  const c = lvCard = { t, m, u, done: !!u.end, pid: null, when: el("p", "muted", lvWhen(u)), tok: el("p", "lv-tok"), close: h("button", { type: "button", onclick: close }, "Close") };
  c.stop = !u.end && u.start && h("button", { type: "button", disabled: true, onclick: async () => {
    try { await api("/api/stop", { name: m.name, turn: c.pid }, t.id); } catch (e) { err.textContent = e.message; return; }
    close();
    await poll(loadOverview)(); await poll(loadLive)();
  } }, "Stop");
  // Armed only for the card's own turn. The pid first, then the running turn: a turn is one stretch of time, so if the card's
  // still runs at the second answer it did at the first, and the pid is its own.
  // The output tokens are read the same way, so they are never a later turn's.
  if (!c.done) (async () => {
    const seq = ++lvSeq, now = await lvMember(c), d = await api("/api/live?since=60", undefined, null);
    lvFill(c, seq, d, now);
  })().catch(e => { err.textContent = e.message; });
  const from = v.from && (t.members.find(x => x.name === v.from)?.display || v.from);
  box.replaceChildren(
    h("h2", { id: "lv-h" }, [inTeam(t), m.display].filter(Boolean).join(" / ")),
    c.when,
    ...from ? [h("p", {}, "Asked by ", h("b", {}, from))] : [],
    ...v.text ? [h("p", { class: "lv-text" }, v.text)] : [], c.tok, err,
    h("div", { class: "actions" }, c.close, h("a", { class: "btn", href: `#/teams/${t.id}/chat/${m.name}`, onclick: close }, "Open chat"), c.stop || ""));
  // the poll may have replaced the bar that opened the card: focus its successor, or what is nearest
  box.onclose = () => lvNear(`tb:${t.id}/${m.name}/${u.start}`).focus({ preventScroll: true });
  box.showModal();
}
