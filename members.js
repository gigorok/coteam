// ---------- members tab ----------
// Active rows come from the overview (live state), fired ones from /api/members. The filter is remembered in this browser.
const SHOW = "coteam.membershow";
let memShow = "active"; try { memShow = localStorage.getItem(SHOW) || "active"; } catch (e) {}
$("m-show").onchange = () => { memShow = $("m-show").value; try { localStorage.setItem(SHOW, memShow); } catch (e) {} const t = teamOf(team); if (t) drawMembersTab(t); };
function drawMembersTab(t) {
  const show = t.archived ? "all" : memShow;  // everyone is fired on an archived team; the saved choice stays as it is
  $("m-show").value = show; $("m-show").disabled = !!t.archived;
  const fired = show === "active" ? [] : members.filter(m => m.state === "fired").map(m => ({ ...m, fired: true }));
  const rows = [...(show === "fired" ? [] : t.members), ...fired];
  setRows($("m-rows"), rows.map(m => {
    const u = t.by_member[m.name], live = !m.fired && !t.archived;
    const now = [m.state === "working" && "working", m.queued && `${m.queued} queued`, subs(m)].filter(Boolean).join(" · ");
    return h("tr", { class: m.fired ? "fired" : "", "data-key": `${t.id}/${m.name}` },
      h("td", null, h("b", null, avatar(m), m.display), permTag(m), h("div", { class: "role", title: members.find(x => x.name === m.name)?.role || m.role }, first(m.role))),  // two lines (CSS); the overview has only the first line, /api/members all of it
      h("td", null, live ? runsOn(t.id, m) : badge(m)),
      h("td", null, m.fired ? el("span", "state", m.fired_at ? `fired ${time(m.fired_at)}` : "fired")
        : [h("span", { class: "state" }, st(m.state), m.state === "failed" ? first(m.error.text) : headline(m.status || m.state, asOf(m.status, teamState(m.name, m.state, t.members), m.status_ts))), now && el("div", "role", now)]),
      el("td", "num", String(u?.turns ?? 0)),
      h("td", { class: "num", title: u?.estimate ? ESTIMATE : null }, !u ? "" : m.cli !== "codex" ? usd(u.cost_usd, u.estimate) : u.cost_usd ? `${usd(u.cost_usd, u.estimate)} · ${tok(u.tokens_in + u.tokens_out)} tokens` : `${tok(u.tokens_in + u.tokens_out)} tokens`),
      el("td", "mono", m.branch || (m.fired && !m.repo ? "team folder" : "own worktree")),
      h("td", { class: "acts" }, h("a", { class: "btn small", "data-focus": "chat", href: `#/teams/${t.id}/chat/${m.name}` }, m.fired ? "History" : "Chat"),
        live && m.state === "working" && h("button", { class: "small danger", type: "button", "data-focus": "stop", "aria-label": `Stop ${m.display}`, title: "Stops the running turn and drops the queued messages", onclick: guard(async () => {  // the turn the page shows, as in the chat's Stop
          const turn = members.find(x => x.name === m.name)?.turn;
          if (!turn) throw new Error("The turn changed; try again.");
          await api("/api/stop", { name: m.name, turn }, t.id);
          loadMembers(); poll(loadOverview)();
        }) }, "Stop")));
  }).concat(rows.length ? [] : [h("tr", null, h("td", { colspan: 7, class: "muted" }, show === "fired" ? "No one has been fired." : "No members."))]));
}
// Moving a member between claude and codex starts a new session, so a pick is only armed, and Switch (within 8 s) does it.
// The composer's menu and the Members rows both offer it, only to a CLI that is on and installed.
const CLI_NAMES = { claude: "Claude", codex: "Codex" };
// The CLIs a member's switch shows, their own included; none when there is nowhere to go (or no config yet).
const cliChoices = cur => { const to = Object.keys(CLI_NAMES).filter(k => k === cur || cliOn(k)); return to.length > 1 ? to : []; };
let cliArm = null;  // {team, name, to, who, session, timer}: the one armed switch, for the menu and the Members row alike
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
function drawCliArm() {  // wherever the arm shows: the composer's menu or the Members tab
  if (!$("runpop").hidden) drawRuns();
  const t = view === "team" && tab === "members" && teamOf(team);
  if (t) drawMembersTab(t);
}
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
// The Members row's "Runs on": the badge, a picker where there is somewhere to go, and the armed switch's confirmation.
function cliPicker(t, m) {
  const arm = armedCli(t, m.name), to = cliChoices(m.cli), busy = cliBusy(t, m);
  if (!to.length) return [badge({ cli: m.cli }), null];
  const sel = h("select", { class: `badge ${m.cli}`, "data-focus": "cli", disabled: !!busy, "aria-label": `CLI for ${m.display}`, title: busy || "Switching starts a new session" },
    to.map(k => h("option", { value: k, selected: k === (arm || m.cli) }, CLI_NAMES[k])));
  sel.onchange = () => { armCli(t, m.name, sel.value === m.cli ? null : sel.value); if (!cliArm) sel.value = m.cli; };  // a kept cell must not show what isn't armed
  return [sel, arm && h("div", { class: "cliarm", role: "status" }, h("span", {}, cliWarning(m)),
    h("button", { type: "button", class: "small primary", "data-focus": "cligo", onclick: guard(() => switchCli(t, m.name, arm)) }, "Switch"))];
}
// A row's model or effort choice. set: the roster's own value (none: the CLI's default).
function picker(m, key, set) {
  const t = team, model = key === "model", unset = model && unsetModel(m.cli, !set && m.ran);
  const { dflt, levels } = model ? {} : effortChoices(m.cli, m.model_set, m.ran, set), shown = set || dflt || "";
  const choices = model ? modelChoices(m.cli, set) : levels.map(v => [v, v === dflt ? `${v} · default` : v]);
  // no pick would get back to the default: it is unknown, not among the levels, or the level already selected (no change event)
  if (!model && set && (set === dflt || !levels.includes(dflt))) choices.push(["default", "clear"]);
  const sel = h("select", { "data-focus": key, "aria-label": `${key} for ${m.display}`, title: `${key[0].toUpperCase() + key.slice(1)}: ${set || (unset || dflt ? `default (${unset || dflt})` : `default ${key}`)}. A change applies from ${m.display}'s next turn` },  // the value too, in full: the label is short
    model ? h("option", { value: "" }, unset ? `${modelLabel(m.cli, unset)} (default)` : "default model")
      : !levels.includes(shown) && h("option", { value: "", selected: true, disabled: true, hidden: true }, "effort"),  // unknown default: none picked
    choices.map(([v, n]) => h("option", { value: v, selected: v === shown }, n)));
  sel.onchange = guard(async () => {
    try { await saveRun(key, m.name, !model && sel.value === dflt ? "default" : sel.value, t, m.cli); }
    catch (e) { sel.value = shown; throw e; }
    finally { loadMembers(); await poll(loadOverview)(); }
  });
  return sel;
}
function runsOn(t, m) {
  const [cli, confirm] = cliPicker(t, m);
  return [h("div", { class: "runs" }, cli, picker(m, "model", m.model_set), picker(m, "effort", m.effort)), confirm];
}
// Redraws only the cells that changed: polls must not close an open picker or take focus (or a click) from a button.
function setRows(body, rows) {
  const old = new Map([...body.children].map(r => [r.dataset.key, r]));
  const next = rows.map(r => {
    const o = r.dataset.key && old.get(r.dataset.key);
    if (!o) return r;
    o.className = r.className;
    [...r.children].forEach((cell, i) => {
      const was = o.children[i];
      if (was.isEqualNode(cell)) return;
      const key = was.contains(document.activeElement) && document.activeElement.dataset.focus;
      was.replaceWith(cell);
      const at = k => cell.querySelector(`[data-focus="${k}"]:not(:disabled)`);
      if (key) (at(key) || key === "cligo" && at("cli") || o.querySelector('[data-focus="chat"]'))?.focus({ preventScroll: true });  // an expired Switch leaves focus on its picker, a vanished Stop on Chat
    });
    return o;
  });
  for (const r of [...body.children]) if (!next.includes(r)) r.remove();  // first, so the rows that stay needn't move (moving one drops its focus)
  next.forEach((r, i) => { if (body.children[i] !== r) body.insertBefore(r, body.children[i] || null); });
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
function showHire(show) {
  $("hire-panel").hidden = !show; $("hire-toggle").setAttribute("aria-expanded", String(show));
  if (show) $("h-name").focus(); else $("hire").reset();
}
$("hire-toggle").onclick = () => showHire($("hire-panel").hidden);
$("hire-cancel").onclick = () => showHire(false);
// "default" = the CLI's own, over the app default the form started with
$("hire").onsubmit = guard(async ev => {
  ev.preventDefault();
  const r = await api("/api/hire", { name: $("h-name").value, role: $("h-role").value, cli: $("h-cli").value, model: $("h-model").value || "default", effort: $("h-effort").value || "default", icon: $("h-icon").value.trim(), permanent: $("h-perm").checked, repo: $("h-repo").value, groups: $("h-groups").value });
  showHire(false);
  wantMember = r.note;  // hire answers with the new member's id
  location.hash = `#/teams/${team}/chat/${r.note}`;
  await loadMembers(); poll(loadOverview)();
});
function showModels(set = $("h-model").value) { $("h-model").replaceChildren(...modelOptions($("h-cli").value, set, "CLI default")); $("h-model").value = set; }
let effortList = { claude: [], codex: [] };
function showEfforts() { $("h-effort").replaceChildren(h("option", { value: "" }, "CLI default"), ...(effortList[$("h-cli").value] || []).map(x => h("option", { value: x }, x))); }
let cfg = {}, cfgErr = "";  // /api/config: per CLI {on, path, installed, model, effort}; cfgErr: why it didn't load (cfg stays the last good one)
async function loadCfg() {  // each on its own: a failed config keeps the model and effort lists
  const [c, m, e] = await Promise.allSettled(["/api/config", "/api/models", "/api/efforts"].map(u => api(u, null, null)));
  if (m.status === "fulfilled") modelList = m.value;
  if (e.status === "fulfilled") effortList = e.value;
  cfgErr = c.status === "fulfilled" ? "" : c.reason.message;
  if (!cfgErr) { cfg = c.value; if (tplMembers) drawTplMembers(); }  // the New team form's "→ Claude" marks follow it
}
function hireClis(first) {  // only the CLIs that are on; the human's picks stay unless their CLI went off
  const s = $("h-cli"), was = s.value, on = [["claude", "Claude Code"], ["codex", "Codex"]].filter(([k]) => cfg[k]?.on !== false);
  s.replaceChildren(...on.map(([k, n]) => h("option", { value: k }, n)));
  const keep = on.some(([k]) => k === was);
  if (keep) s.value = was;
  $("h-submit").disabled = !on.length; $("h-off").hidden = !!on.length;
  if (first || !keep) hireDefaults();
}
function hireDefaults() { const c = cfg[$("h-cli").value] || {}; showModels(c.model || ""); showEfforts(); $("h-effort").value = c.effort || ""; }
$("h-cli").onchange = hireDefaults;  // a Claude model makes no sense for Codex: the new CLI's defaults
$("hire").onreset = () => setTimeout(hireDefaults);  // reset puts "Runs on" back to the first CLI
guard(async () => { await loadCfg(); hireClis(true); delete lastDraw.members; loadMembers(); })();  // the Members tab's pickers list them

// ---------- activity page (#/activity[/<team>]): every team's journal, merged by day ----------
// journal: per team {t, members, lines: [{l, day}] entries newest first, err}; journalTeam: the team filter ("" = all); journalSig: the teams it was loaded for
// shortcut: every team's log.md is fetched whole on each open; give /api/journal a line limit when that gets slow
let journal = [], journalTeam = "", journalSig = null, journalSeq = 0;
// shared with the Artifacts page below: both load every team on opening and filter by a team named in the URL
const teamsSig = () => over.teams.map(t => `${t.id} ${!!t.archived}`).join();
const allTeams = () => byFolder(over.teams).flatMap(([, list]) => list);
const teamName = t => t.archived ? `${t.name} (archived)` : t.name;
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
  $(select).replaceChildren(h("option", { value: "" }, "All teams"), ...loaded.map(x => h("option", { value: x.t.id, selected: x === one }, teamName(x.t))));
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
    return { t, members: list.value || [], lines: lines.reverse(), err: log.reason?.message };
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
  for (const m of picked.flatMap(j => j.members).sort((a, b) => (a.state === "fired") - (b.state === "fired"))) if (!byName.has(m.name)) byName.set(m.name, m);
  $("a-who").replaceChildren(h("option", { value: "" }, "Everyone"),
    ...[...byName.values()].map(m => h("option", { value: m.name, selected: m.name === prev }, m.state === "fired" ? `${m.display} (fired)` : m.display)));
  const who = $("a-who").value, mode = $("a-mode").value;
  $("a-mode").disabled = !who;
  // mentioning: every picked journal, a team without that member too. A whole word, so "front" is not named by "front-chatfont"
  // (names are letters, digits, spaces, "-" and "_", so nothing to escape)
  const names = new Set([who, ...picked.flatMap(j => j.members).filter(m => m.name === who).map(m => m.display)]);
  const named = who && mode === "named" && new RegExp(`(?<![\\w-])(${[...names].join("|")})(?![\\w-])`, "i");
  const lines = picked.flatMap(j => j.lines.filter(({ l }) => !who || (named ? named.test(l) : journalLine(l, j.members).by?.name === who)).map(x => ({ ...x, j })))
    .sort((a, b) => b.day.localeCompare(a.day));  // stable: within a day each team's own order, teams in the rail's
  let last;  // the day of the heading above
  const draw = ({ l, day, j }) => {
    const { text, by, len } = journalLine(l, j.members), chips = s => mentions(s, j.members, j.t.id);
    const head = day !== last && h("li", { class: "day" }, el("h3", "", day ? dayLabel(day) : "No date"));
    last = day;
    return [head, h("li", null, h("a", { class: "jteam", href: `#/teams/${j.t.id}` }, teamName(j.t)),
      by ? [mention(by.name, text.slice(0, len), j.t.id), chips(text.slice(len))] : chips(text))].filter(Boolean);
  };
  const rows = paged("journal", journalTeam + "|" + who + "|" + mode, lines, draw, drawJournal, "li").flat();  // even when empty: a filter change resets the count
  $("a-note").textContent = note;
  $("journal").replaceChildren(...(lines.length ? rows
    : [el("li", "muted", !over.teams.length ? "No teams yet." : loading ? "Loading…" : who ? `No lines ${mode === "named" ? "name" : "by"} this member.` : "No journal lines yet.")]));
}

// ---------- artifacts page (#/artifacts[/<team>]): every team's files and links, newest first ----------
// what the team wrote or named in answers, and URLs from the chats (found and labelled by the server, never fetched)
// artifacts: per team {t, items, err}; artTeam, artSig, artSeq: as for the journal
// shortcut: every open fetches all teams' file and link lists; give the endpoints a limit when that gets slow
let artifacts = [], artTeam = "", artSig = null, artSeq = 0;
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
  drawArtifacts();
  if (opening || artSig !== teamsSig()) poll(loadArtifacts)();
}
$("f-kind").onchange = () => drawArtifacts();
$("f-team").onchange = () => {
  artTeam = $("f-team").value;
  teamInUrl("artifacts", artTeam);
  drawArtifacts();
};
function drawArtifacts() {
  const { picked, note, loading } = teamPick("f-team", artifacts, artTeam), kind = $("f-kind").value;
  const items = picked.flatMap(a => a.items.filter(x => !kind || x.kind === kind).map(x => ({ ...x, t: a.t })))
    .sort((a, b) => new Date(b.ts) - new Date(a.ts));
  const draw = f => {
    const by = (f.t.members || []).find(m => m.name === f.by)?.display || f.by;
    const who = (...text) => h("div", { class: "role" }, h("a", { class: "jteam", href: `#/teams/${f.t.id}` }, teamName(f.t)), ...text);
    if (f.kind === "links") return h("div", { class: "file" }, h("div", null,
      h("a", { class: "ext", href: f.url, target: "_blank", rel: "noopener" }, f.label),
      h("div", { class: "role" }, h("a", { class: "ext mono", href: f.url, target: "_blank", rel: "noopener" }, f.url)),
      who(`${by}, ${ago(f.ts)}`)));
    const url = fileUrl(f, f.t.id);
    return h("div", { class: `file${f.exists ? "" : " gone"}` },
      f.exists && IMG.test(f.path)
        ? h("a", { href: url, target: "_blank", rel: "noopener", onclick: viewImage }, h("img", { src: url, alt: f.path.split("/").pop(), loading: "lazy" })) : null,
      h("div", null,
        f.exists ? h("a", { class: "mono", href: url, target: "_blank", rel: "noopener", onclick: IMG.test(f.path) ? viewImage : null }, f.path) : el("span", "mono", f.path),
        who(`${by}, ` + (f.exists ? `${f.size < 1024 ? f.size + " B" : f.size < 2 ** 20 ? Math.round(f.size / 1024) + " kB" : (f.size / 2 ** 20).toFixed(1) + " MB"}, ${ago(f.ts)}` : `missing, last seen ${ago(f.ts)}`))));
  };
  $("f-note").textContent = note;
  const rows = paged("files", artTeam + "|" + kind, items, draw, drawArtifacts);  // even when empty: a filter change resets the count
  $("f-list").replaceChildren(...(items.length ? rows
    : [el("p", "muted", !over.teams.length ? "No teams yet." : loading ? "Loading…" : "Nothing yet. Files show up when a member writes them with an edit tool or names them in an answer; links when someone mentions one in a chat.")]));
}
