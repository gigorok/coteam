// ---------- settings: the team's settings panel, and the same fields on the new-team page ----------
// Before you change this, read docs/dev/page.md, docs/dev/settings.md, docs/dev/schedules.md and docs/dev/plugins.md.
const FIELDS = [
  ["context", "Team context", "Every member reads it on every turn.", "textarea", "What the team works on, rules to follow, useful links"],
  ["lead_instructions", "Extra instructions for the lead", "", "textarea", "e.g. keep at most 3 members; ask me before firing anyone"],
  ["repo", "Default repo", "Members hired without one get a worktree from it.", "input", "~/code/myrepos/project"],
  ["base", "Start new worktrees from", "Branch or commit, e.g. origin/master. Default: what the repo has checked out.", "input", ""],
  ["autocompact", "Auto-compact at (tokens)", "Claude members summarize their session at this size, 50000 to 1000000. Lower: cheaper turns, more frequent summaries. Applies from each member's next turn; Codex and Antigravity aren't affected.", "number", "400000"],
  ["sandbox", "Sandbox members' commands", "Off: Claude members as before, Codex and Antigravity members unsandboxed (they can commit). On (Antigravity can't be hired or switched to while it is on): writes only in the member's worktree and the team folder (not its settings, roster or git and CLI config), network only to the domains below plus any your own Claude settings allow (sandbox allowedDomains, WebFetch domain rules; coteam can't clear them), never localhost, no WebFetch, and members can't change these settings. MCP tools aren't covered. Applies from each member's next turn.", "checkbox"],
  ["allow_domains", "Allowed domains", "With the sandbox on. One per line, e.g. github.com or *.npmjs.org.", "textarea", "github.com\n*.npmjs.org"],
  ["unsandboxed", "Commands outside the sandbox", "With the sandbox on, Claude only. One per line, e.g. docker *. coteam say, hire and fire always run outside.", "textarea", "docker *"],
  ["mcp", "Servers", "Which of the MCP servers Claude knows for this team its members get. Fewer servers: a faster turn start and fewer tokens for tool lists. Applies from each member's next turn.", "mcp"],
  ["folder", "Folder", "Teams with the same folder are listed together in the side list. Empty: no folder.", "input", "e.g. Work"],
];
// Settings groups, folded unless open; each shows a one-line summary of its values. Every FIELDS key (and name) must be in one.
const nLines = t => t.split("\n").filter(l => l.trim()).length;
const GROUPS = [
  ["General", true, ["name", "folder"], v => [v.name, v.folder ? "folder " + v.folder : "no folder"].filter(Boolean).join(" · ")],
  ["Instructions", true, ["context", "lead_instructions"], v => [v.context && `context ${v.context.length} chars`, v.lead_instructions && "lead has extra instructions"].filter(Boolean).join(" · ") || "none"],
  ["Repo & worktrees", false, [["repo", "base"]], v => v.repo ? v.repo + (v.base ? " from " + v.base : "") : "no default repo"],
  ["Limits", false, ["autocompact"], v => v.autocompact ? "compact at " + v.autocompact : "default"],
  ["Security", false, ["sandbox", ["allow_domains", "unsandboxed"]], v => v.sandbox === "on" ? `sandbox on · ${nLines(v.allow_domains)} domains · ${nLines(v.unsandboxed)} commands outside` : "sandbox off"],
  ["MCP servers", false, ["mcp"], v => v.mcp === "" ? "all servers" : v.mcp === "none" ? "no servers" : `${nLines(v.mcp)} server${nLines(v.mcp) === 1 ? "" : "s"}`],
];
// The inputs by key; over[key] = [label, help] words them differently (the assistant's tab). The groups put them together.
function fieldNodes(prefix, over = {}) {
  const f = ([k, label, help, kind, ph]) => { [label = label, help = help] = over[k] || [];
    return kind === "mcp" ? mcpField(prefix + k, label, help) : kind === "checkbox" ? h("label", { class: "check hint" }, h("input", { id: prefix + k, type: "checkbox" }), h("span", null, label, el("small", "", help))) : h("label", null, label, help ? el("small", "", help) : null,
      kind === "textarea" ? h("textarea", { id: prefix + k, rows: k === "context" ? 6 : 3, placeholder: ph })
        : h("input", { id: prefix + k, placeholder: ph, ...(k === "folder" ? { list: "folders" } : {}), ...(kind === "number" ? { type: "number", min: 0, step: 1 } : {}) })); };
  return Object.fromEntries(FIELDS.map(x => [x[0], f(x)]));
}
// One folded group; read() gives the values its summary says. d.refresh() draws it again.
function group(by, [title, open, keys, sum], read) {
  const span = el("span", "muted", ""), d = h("details", { class: "grp", open }, h("summary", null, el("b", "", title), span),
    h("div", { class: "body" }, keys.map(k => Array.isArray(k) ? h("div", { class: "two" }, k.map(x => by[x])) : by[k])));
  d.refresh = () => { span.textContent = sum(read()); };
  return d;
}
function fields(prefix, name) {
  const by = fieldNodes(prefix);
  by.name = name;
  return GROUPS.map(g => group(by, g, () => ({ ...values(prefix), name: $(prefix + "name").value })));
}
let mcpList = [], asstMcp = [];  // /api/mcp for the team in the settings panel, and for the assistant: [{name, source}]
const MCP_NAME = /^[A-Za-z0-9_-]{1,100}$/;  // the server's rule; other names (claude.ai connectors, spaces) can't be picked one by one
// The mcp setting as a field: its value ("" every server, "none", or names one per line) lives in the radios and checkboxes,
// so values(), setField() and a form reset treat it like any input.
function mcpField(id, label, help) {
  const box = h("div", { class: "mcp-list" }), radios = [["all", "All servers"], ["none", "None"], ["only", "Only these"]].map(([v, t]) =>
    h("label", null, h("input", { type: "radio", name: id, value: v, checked: v === "all", oninput: () => {  // Only these starts from every server it can pick
      if (v !== "only") { add.value = ""; check(); }
      if (v === "only" && !box.querySelector("input:checked")) box.querySelectorAll("input:not(:disabled)").forEach(i => { i.checked = true; }); } }), t));
  const add = h("textarea", { class: "mcp-add", rows: 2, "aria-label": "Add servers by name", placeholder: "Add servers by name: one per line or comma-separated (letters, digits, - and _)", onchange: () => {
    const typed = add.value.split(/[\n,]/).map(n => n.trim()).filter(Boolean), cur = w.value;
    draw([...new Set([...cur && cur !== "none" ? cur.split("\n") : [], ...typed.filter(n => MCP_NAME.test(n))])].join("\n") || "none");
    add.value = typed.filter(n => !MCP_NAME.test(n)).join("\n"); check();  // refused names stay in sight and block the form's submit
    w.dispatchEvent(new Event("input", { bubbles: true }));  // the group summary
  } });
  const err = el("small", "ferr", ""), check = () => {  // the box holds only refused names (onchange moves the rest out)
    const no = add.value.split(/[\n,]/).map(n => n.trim()).filter(Boolean), m = no.length ? `Not a server name: ${no.join(", ")}. Use letters, digits, - and _ only.` : "";
    err.textContent = m; add.setCustomValidity(m); };
  const w = h("div", { id, class: "mcp" }, h("div", { class: "seg", role: "radiogroup", "aria-label": label }, ...radios), box, add, err);
  const mode = () => w.querySelector("input[type=radio]:checked")?.value || "all";
  const draw = v => {
    check();  // a redraw (setField, the /api/mcp list arriving) keeps the error while refused text is left
    const known = id === "s-mcp" ? mcpList : id === "as-mcp" ? asstMcp : [], names = v && v !== "none" ? v.split("\n") : [];  // a new team has no list yet
    w.querySelector(`input[type=radio][value=${v === "" ? "all" : v === "none" ? "none" : "only"}]`).checked = true;
    // stored names first, in their stored order (a name the list lost is kept, so a save doesn't drop it), so the value reads back unchanged
    const rows = [...names.map(n => known.find(m => m.name === n) || { name: n, source: id === "n-mcp" ? "by name" : "not found" }), ...known.filter(m => !names.includes(m.name))];
    const off = m => m.source === "claude.ai" || !MCP_NAME.test(m.name);
    box.replaceChildren(...rows.map(m => h("label", { class: "check" }, h("input", { type: "checkbox", value: m.name, checked: names.includes(m.name), disabled: off(m) }),
      m.name, el("small", "", m.source))),
      ...rows.length ? [] : [el("small", "", id === "n-mcp" ? "No servers named yet." : "No servers found for this team.")],
      ...rows.some(off) ? [el("small", "", "Greyed out: claude.ai connectors and names with other characters than letters, digits, - and _ can't be picked one by one; they come only with All servers.")] : []);
  };
  Object.defineProperty(w, "value", { get: () => mode() === "all" ? "" : mode() === "none" ? "none" : [...box.querySelectorAll("input:checked")].map(i => i.value).join("\n") || "none", set: draw });
  draw("");
  return h("div", { class: "field" }, label, el("small", "", help), w);
}
const setField = (id, v) => { const e = $(id); if (e.type === "checkbox") e.checked = /^(on|true|yes|1)$/i.test(v ?? ""); else e.value = v ?? ""; };
const values = (prefix, keys = FIELDS.map(f => f[0])) => Object.fromEntries(keys.map(k => [k, $(prefix + k).type === "checkbox" ? ($(prefix + k).checked ? "on" : "off") : $(prefix + k).value]));
const refresh = form => form.querySelectorAll(".grp").forEach(d => d.refresh?.());
const foldForm = (form, title, sum) => { const span = el("span", "muted", sum);  // a group around a separate form (templates, groups)
  $("tab-settings").append(h("details", { class: "grp", id: form.id + "-grp" }, h("summary", null, el("b", "", title), span), h("div", { class: "body" }, form))); return span; };
$("settings-form").append(...fields("s-", h("label", null, "Team name", el("small", "", "Shown in the lists and header. The team's id and folders don't change."),
    h("input", { id: "s-name", required: true, maxlength: 60 }))), h("div", { class: "actions savebar" }, h("button", { class: "primary" }, "Save settings")));
$("new-form").append(...fields("n-", $("n-name").parentNode), h("div", { class: "actions" }, h("button", { class: "primary" }, "Create team"), h("a", { class: "btn", href: "#/teams" }, "Cancel")));
for (const f of [$("settings-form"), $("new-form")]) { f.oninput = () => refresh(f); refresh(f); }
// a required field in a folded group can't be focused: open the group so the browser can show its message
document.addEventListener("invalid", e => e.target.closest("details")?.setAttribute("open", ""), true);
let tplNames = [];
const tplLabel = () => { $("tpl-save").textContent = tplNames.includes($("tpl-name").value.trim().toLowerCase().replace(/[ _-]+/g, "-")) ? "Overwrite template" : "Save as template"; };
$("tpl-form").append(
  h("label", null, "Template name", el("small", "", "New teams can start from it with these settings and the ticked members. The repo isn't saved. An existing name is overwritten."),
    h("input", { id: "tpl-name", required: true, pattern: "[A-Za-z0-9][A-Za-z0-9 _\\-]{0,47}", placeholder: "e.g. Web feature team", oninput: tplLabel })),
  h("div", { id: "tpl-members", class: "grid" }),
  h("div", { class: "actions" }, h("button", { class: "primary", id: "tpl-save" }, "Save as template")));
foldForm($("tpl-form"), "Templates", "start new teams from this setup");
// Member groups (groups/<group>.md; "mg" keeps them apart from the folded GROUPS above): a form per group, then a new one.
const mgMembers = g => g.members.length ? "Members: " + g.members.join(", ") : "No members";
function mgForm(g, t) {  // t: Save goes to the team the box was drawn for, even if the page has switched since
  const text = h("textarea", { rows: 5 }), save = h("button", { class: "small" }, "Save group");
  text.defaultValue = g.text;  // value !== defaultValue marks an unsaved draft
  return h("form", { class: "grid", "data-group": g.name, onsubmit: guard(async ev => {
    ev.preventDefault();
    const sent = text.value;
    await api("/api/group-save", { name: g.name, text: sent }, t);
    text.defaultValue = sent;  // saved: the next fill may replace it
    save.textContent = "Saved"; setTimeout(() => { save.textContent = "Save group"; }, 1500);
  }) }, h("label", null, g.name, el("small", "", mgMembers(g)), text), h("div", { class: "actions" }, save));
}
$("mg-box").append(
  h("p", { class: "muted", style: "margin:0" }, "A group's text goes to each of its members on every turn, from groups/<name>.md in the team folder. Choose a member's groups when you hire them, or with coteam groups."),
  h("div", { id: "mg-list" }),
  h("form", { class: "grid", id: "mg-new" },
    h("label", null, "New group", el("small", "", "Letters, digits, spaces, - and _, starting with a letter."),
      h("input", { id: "mg-name", required: true, pattern: "[A-Za-z][A-Za-z0-9 _\\-]{0,47}", placeholder: "e.g. backend" })),
    h("label", null, "Group text", h("textarea", { id: "mg-text", rows: 3, required: true, placeholder: "Rules this sub-team shares: its repo, test commands, don'ts" })),
    h("div", { class: "actions" }, h("button", { class: "small" }, "Create group"))));
const mgSum = foldForm($("mg-box"), "Groups", "");
$("tab-settings").insertBefore($("mg-box-grp"), $("tpl-form-grp"));  // right under the settings that hold Team context
const mgCount = () => { const n = $("mg-list").querySelectorAll("form").length; mgSum.textContent = n ? `${n} group${n === 1 ? "" : "s"}` : "none"; };
// A refill of the same team keeps the boxes with unsaved text; fillSettings empties the list on a team change.
const mgDrafts = () => new Map([...$("mg-list").querySelectorAll("form")].filter(f => { const x = f.querySelector("textarea"); return x.value !== x.defaultValue; }).map(f => [f.dataset.group, f]));
async function fillMemberGroups(stale) {
  const t = team;
  try {  // its own errors stay in the section: the rest of the tab must load without it
    const list = await api("/api/groups", undefined, t);
    if (stale()) return;
    const drafts = mgDrafts();
    $("mg-list").replaceChildren(...list.map(g => {
      const box = drafts.get(g.name);
      if (box) box.querySelector("small").textContent = mgMembers(g);
      return box || mgForm(g, t);
    }));
    mgCount();
  } catch (e) {
    if (stale()) return;
    mgSum.textContent = "couldn't load";
    $("mg-list").replaceChildren(el("p", "mg-err", "Couldn't load the groups: " + e.message), ...mgDrafts().values());
  }
}
$("mg-new").onsubmit = guard(async ev => {
  ev.preventDefault();
  const t = team, name = $("mg-name").value, text = $("mg-text").value, r = await api("/api/group-save", { name, text, new: true }, t);
  const g = (await api("/api/groups", undefined, t)).find(x => x.name === r.name);
  if (t !== team) return;
  if ($("mg-name").value === name && $("mg-text").value === text) $("mg-new").reset();  // not a newer draft
  // only the new box is drawn: redrawing the list would drop unsaved text in the others
  const box = mgForm(g, t), old = $("mg-list").querySelector(`[data-group="${g.name}"]`);  // listed already: a member's group with no file yet
  old ? old.replaceWith(box) : $("mg-list").append(box);
  mgCount();
});
$("tab-settings").append($("dzone"));  // last, after the groups foldForm appended
let setFor = null;  // the team whose values the settings forms hold
let setSeq = 0, was = {};  // was: the values last filled (or saved); a field that differs holds an unsaved edit
const formValues = () => ({ ...values("s-"), name: $("s-name").value });
// A disabled submit button stops Enter too; unlike inert (drawTeamHead's) it leaves the fields focusable.
const lock = (on, ...ids) => ids.forEach(id => { $(id).querySelector(".primary").disabled = on; });
async function fillSettings() {
  const t = team, n = ++setSeq, stale = () => n !== setSeq || t !== team;
  try { await drawSettings(t, stale); }
  catch (e) { if (!stale()) throw e; }  // a dropped load's error isn't this page's
}
async function drawSettings(t, stale) {
  lock(true, "tpl-form");  // on every load: a failed one must not leave the old member list savable
  if (setFor !== t) {  // another team's values: gone and unsavable until this team's are in
    setFor = t; lock(true, "settings-form", "tpl-form");
    for (const id of ["settings-form", "tpl-form", "mg-new"]) $(id).reset();
    mcpList = []; setField("s-mcp", "");  // not the last team's servers while this team's load
    refresh($("settings-form"));
    for (const id of ["tpl-members", "mg-list"]) $(id).replaceChildren();
    mgSum.textContent = ""; tplNames = []; tplLabel();
    was = formValues();
  }
  fillMemberGroups(stale);  // not awaited, and it catches its own errors
  if (stale()) return;
  const cur = await api("/api/settings", undefined, t);
  if (stale()) return;
  const now = formValues();
  for (const k of ["name", ...FIELDS.map(f => f[0])]) if (now[k] === was[k]) { setField("s-" + k, cur[k]); was[k] = formValues()[k]; }
  refresh($("settings-form"));
  lock(false, "settings-form");
  // its own member list: the page's may not have loaded for this team yet, and a template saved without it has no members
  const [tpls, list, mcp] = await Promise.all([api("/api/templates", undefined, t), api("/api/members", undefined, t), api("/api/mcp", undefined, t).catch(() => [])]);
  if (stale()) return;
  mcpList = mcp; $("s-mcp").value = $("s-mcp").value;  // redraw the list, keeping the picks
  tplNames = tpls.map(x => x.name); tplLabel();
  const off = new Set([...$("tpl-members").querySelectorAll("input:not(:checked)")].map(i => i.value));
  $("tpl-members").replaceChildren(...list.filter(m => m.name !== "lead" && m.state === "active").map(m =>
    h("label", { class: "check" }, h("input", { type: "checkbox", value: m.name, checked: !off.has(m.name) }), h("span", null, m.display, permTag(m)))));
  lock(false, "tpl-form");
}
$("tpl-form").onsubmit = guard(async ev => {
  ev.preventDefault();
  const t = team, body = { name: $("tpl-name").value, members: [...$("tpl-members").querySelectorAll("input:checked")].map(i => i.value) };  // as clicked: the queue may start it after a team switch
  const r = await tplWrite(() => api("/api/template-save", body, t));
  tplNames = [...new Set([...tplNames, r.name])];
  const b = $("tpl-save"); b.textContent = "Saved"; setTimeout(tplLabel, 1500);
});
$("settings-form").onsubmit = guard(async ev => {
  ev.preventDefault();
  // Only the edited fields: the others may be behind what is stored (a domain allowed in the chat).
  const t = team, sent = Object.fromEntries(Object.entries(formValues()).filter(([k, v]) => v !== was[k]));
  if ("repo" in sent) sent.base = $("s-base").value;  // the server checks the base against a new repo only when it gets it
  await api("/api/settings", sent, t);
  $("err").textContent = ""; poll(loadOverview)();
  if (t === team) {
    Object.assign(was, sent);  // what the field differs from now is an edit, typed back to the old value too
    poll(fillSettings)();  // drops a load in flight, which may hold the values from before this save
  }
  const b = $("settings-form").querySelector(".primary");
  b.textContent = "Saved"; setTimeout(() => { b.textContent = "Save settings"; }, 1500);
});
const cliOk = c => cfg[c]?.on !== false && cfg[c]?.installed !== false;  // as new_team: on and installed (unknown until the config loads)
let tplMembers = null;  // members of the picked template that are still in; sent as the override
function drawTplMembers() {
  const box = $("n-members");
  box.hidden = !tplMembers;
  box.replaceChildren(...(tplMembers || []).map(m => h("li", null,
    h("span", null, h("b", null, m.name), permTag(m), " ", el("span", "muted", first(m.role))),
    el("span", "muted", [m.cli, m.model && modelLabel(m.cli || "claude", m.model)].filter(Boolean).join(" ") + (m.cli in cfg && m.cli !== "claude" && !cliOk(m.cli) && cliOk("claude") ? ` → Claude (${cfg[m.cli].on ? "not installed" : "off"})` : "")),  // new_team's rule: it hires it on Claude
    h("button", { type: "button", class: "small", "aria-label": `Remove ${m.name}`, onclick: () => { tplMembers = tplMembers.filter(x => x !== m); drawTplMembers(); } }, "×"))));
  if (tplMembers && !tplMembers.length) box.append(el("li", "muted", "No members besides the lead."));
}
async function loadTemplates() {
  const list = await api("/api/templates"), sel = $("n-template");
  sel.replaceChildren(h("option", { value: "" }, "No template"), ...list.map(t => h("option", { value: t.name }, `${t.name} (${t.members} member${t.members === 1 ? "" : "s"})`)));
  return list;
}
async function drawNewTeam() {
  $("new-form").reset(); setField("n-mcp", "");  // reset() would bring back the MCP list's checks and leave its error
  refresh($("new-form")); tplMembers = null; drawTplMembers(); disarm("tpl-del"); $("tpl-del").hidden = true;
  setTimeout(() => $("n-name").focus());
  await Promise.all([poll(loadTemplates)(), poll(loadCfg)()]);  // the config may have changed since: the marks need it fresh
}
let tplSeq = 0;  // Create waits for the newest template pick: it would send the fields from before it
$("n-template").onchange = guard(async () => {
  const name = $("n-template").value, n = ++tplSeq;
  $("tpl-del").hidden = !name; disarm("tpl-del");
  lock(true, "new-form");
  try {
    const t = name ? await api("/api/template?name=" + encodeURIComponent(name)) : { settings: {}, members: null };
    if (n !== tplSeq) return;
    for (const [k] of FIELDS) setField("n-" + k, t.settings[k]);
    refresh($("new-form"));
    tplMembers = t.members; drawTplMembers();
  } finally { if (n === tplSeq) lock(false, "new-form"); }
});
$("tpl-del").onclick = guard(async () => {
  if (!arm("tpl-del", "Delete? (click again)")) return;
  const name = $("n-template").value;
  try { await tplWrite(() => api("/api/template-delete", { name })); }
  finally { await drawNewTeam(); }  // also when it was already gone: refresh the list
});
$("new-form").onsubmit = guard(async ev => {
  ev.preventDefault();
  team = null;
  const tpl = $("n-template").value ? { template: $("n-template").value, members: tplMembers } : {};
  const r = await api("/api/teams", { name: $("n-name").value, ...values("n-"), ...tpl });
  await loadOverview();
  location.hash = `#/teams/${r.id}`;
});

// ---------- app settings (#/settings): the theme (this browser) and each CLI (/api/config, every team) ----------
$("app-form").onsubmit = e => e.preventDefault();  // each field saves on its own
// #/settings: General; #/settings/assistant: its name and character; #/settings/templates: the list; #/settings/templates/<name>: its editor (+new: a new one; "+" is never in a name)
let setOpen = 0;  // opening number: a load that finds a newer opening draws nothing
async function openAppSettings(sub, name) {  // on opening only: nothing here changes behind the page's back
  const n = ++setOpen;
  const tpls = sub === "templates", asst = sub === "assistant", editing = tpls && name != null;
  const at = tpls ? "#/settings/templates" : asst ? "#/settings/assistant" : "#/settings";
  $("set-tabs").querySelectorAll("a").forEach(a => a.setAttribute("aria-selected", String(a.getAttribute("href") === at)));
  $("set-lede").hidden = asst;
  $("set-asst").hidden = $("set-asst").inert = !asst;  // inert: a save that fails after its tab was left says so on the page's line
  $("app-form").hidden = tpls || asst; $("set-auto").hidden = tpls || asst; $("set-tpl").hidden = !tpls; $("tpl-lists").hidden = editing; $("tpl-edhead").hidden = !editing;
  if (!editing) tplClose();
  if (asst) drawAsst(true);
  else if (!tpls) {
    $("app-form").inert = true;  // the previous tab's form can't be used under this tab's name while its config loads (app.css dims it after a moment, so a fast load shows no flash)
    await loadCfg();
    if (n !== setOpen || view !== "settings") return;  // another tab or page was opened meanwhile
    $("app-form").inert = false; drawAppSettings(); hireClis(); readColours();
  } else if (!editing) poll(drawTplList)();
  else if (!ed || ed.old !== (name === "+new" ? null : name)) await guard(openTpl)(name === "+new" ? null : name);
  else ++tplOpen;  // already open (its own save renamed it, or Back to it): keep it, but a load still on its way must not replace it
}
async function saveCfg(k, what, v, field, err) {  // the form stays as the human left it; only the CLI's state follows the answer
  const n = ++cfgSent; err.textContent = "";
  try {
    const r = await cfgSave(api("/api/config", k === "terminal" ? { terminal: v } : { [k]: { [what]: v } }, null));
    if (n < cfgDone) return;
    cfgDone = n; cfg = r; paintUpdDot();
  } catch (e) {
    saveFailed(err, `the ${k} setting`, e);
    field[what === "on" ? "checked" : "value"] = what === "on" ? !!cfg[k]?.on : (k === "terminal" ? cfg.terminal : cfg[k]?.[what]) || ""; return; }
  if (k === "terminal") return;
  cliState(k); hireClis();
}
function saveFailed(err, what, e) { if (view === "settings" && err.isConnected && !err.closest("[inert]")) err.textContent = e.message; else $("err").textContent = `Couldn't save ${what}: ${e.message}`; }  // its page was left, or its form is gone or inert (another tab): the page's error line
// "Your models": ids offered besides the built-in ones (config.json). Saves go one at a time: each starts from the list the last one left.
let ownQ = Promise.resolve();
function ownModels(k) {
  const example = { claude: "claude-opus-5-6", codex: "gpt-6.3", agy: "gemini-helium" }[k];  // a made-up id, to show the shape
  const list = h("ul", { class: "own" }), err = el("span", "ferr", "");
  const input = h("input", { id: `cfg-${k}-newmodel`, "aria-label": "Model id to add", placeholder: example });
  const draw = () => list.replaceChildren(...(cfg.models?.[k] || []).map(id => h("li", null, el("span", "mono", id),
    h("button", { type: "button", class: "small", "aria-label": `Remove ${id}`, onclick: () => save(ids => ids.filter(x => x !== id), () => input.focus()) }, "Remove"))));
  const save = (change, done) => cfgSave(ownQ = ownQ.then(async () => {
    const n = ++cfgSent; err.textContent = "";
    try {
      // read again first: another tab or window may have changed the list since this page drew it
      // shortcut: a save between this read and the post is still lost; send add/remove to the server if that bites
      const now = await api("/api/config", null, null);
      const r = await api("/api/config", { models: { [k]: change(now.models?.[k] || []) } }, null);
      if (n >= cfgDone) { cfgDone = n; cfg = r; }
      draw(); done();
      modelList = await api("/api/models", null, null);
    } catch (e) { saveFailed(err, `the ${k} models`, e); return; }
    const sel = $(`cfg-${k}-model`), v = sel?.value;  // none once the form is gone
    if (sel) sel.replaceChildren(h("option", { value: "" }, "CLI default"), ...modelChoices(k, v).map(([x, name]) => h("option", { value: x, selected: x === v }, name)));
    showModels();
  }));
  const add = () => { const id = input.value.trim(); if (id) save(ids => [...new Set([...ids, id])], () => { if (input.value.trim() === id) input.value = ""; }); };
  input.onkeydown = e => e.key === "Enter" && add();
  draw();
  return h("div", { class: "ownbox" },
    h("label", { for: `cfg-${k}-newmodel` }, "Your models", el("small", "", `Add a model id the moment it's released, e.g. ${example}`)),
    list, h("div", { class: "addrow" }, input, h("button", { type: "button", class: "small", onclick: add }, "Add")), err);
}
// ---------- CLI versions: what the daily check saw (cfg[k].version), Update for a native install, Check now ----------
const cliUpdating = k => cfg[k]?.version?.update?.state === "running";
// a dot on the Settings link while a CLI that is on has a newer version out
function paintUpdDot() {
  const a = document.querySelector('nav a[data-view="settings"]'), n = Object.keys(CLI_NAMES).filter(k => cfg[k]?.on && cfg[k]?.version?.available);
  if (!a) return;
  a.classList.toggle("upd", n.length > 0);
  a.title = n.length ? `Update available: ${n.map(k => CLI_NAMES[k]).join(", ")}` : "";
}
function versionKids(k) {
  const v = cfg[k]?.version;
  if (!v) return [];
  const u = v.update, running = u?.state === "running", native = v.method === "native";
  const line = ["Version " + (v.installed || "unknown"), v.available ? `${v.latest} available` : v.installed && v.latest ? "up to date" + (v.checked ? `, checked ${ago(v.checked * 1000)}` : "") : v.checked ? `checked ${ago(v.checked * 1000)}` : ""].filter(Boolean).join(" · ");
  const state = running ? `Updating since ${time(u.at * 1000)}…` : u?.state === "done" ? `Updated${u.at ? ` ${ago(u.at * 1000)}` : ""}.` : u?.state === "failed" ? "Update failed." : "";
  return [h("div", { class: "vline" }, h("span", { id: `cfg-${k}-vline`, tabindex: "-1" }, line),
      v.available && native && !running && h("button", { type: "button", class: "small", id: `cfg-${k}-update`, onclick: guard(async () => { await api("/api/cli-update", { cli: k }, null); watchVersions(); }) }, "Update")),
    v.installed && !native && h("small", { class: "muted" }, v.method === "custom" ? "Custom path: update it where it was installed." : `Installed with ${v.method}: update it there.`),
    state && h("div", { class: `vstate${u.state === "failed" ? " ferr" : ""}`, role: "status" }, state),
    u?.out ? h("details", { class: "vout" }, h("summary", { id: `cfg-${k}-out` }, "Output"), el("pre", "", u.out)) : null,
    v.source && h("small", { class: "muted" }, `Latest version from ${v.source}`)].filter(Boolean);  // replaceChildren would print false and null
}
function checkKids() {
  return [h("span", { id: "cfg-chktext", tabindex: "-1" }, "CLI versions are checked once a day in the background."),
    h("button", { type: "button", class: "small", id: "cfg-check", disabled: !!cfg.checking, onclick: guard(async () => { await api("/api/cli-check", {}, null); watchVersions(); }) }, cfg.checking ? "Checking…" : "Check now")];
}
function drawVersions() {
  const focus = document.activeElement?.id;  // a redraw keeps the focus and the Output that was open
  for (const k of Object.keys(CLI_NAMES)) {
    const box = $(`cfg-${k}-ver`);
    if (!box) continue;
    const open = box.querySelector("details")?.open;
    box.replaceChildren(...versionKids(k));
    const d = box.querySelector("details");
    if (d && open) d.open = true;
  }
  $("cfg-chkrow")?.replaceChildren(...checkKids());
  // the focused control may be gone (Update while running) or disabled (Check now while checking): a stable text of its own block takes the focus
  const back = focus && ($(focus) && !$(focus).disabled ? $(focus) : $(focus === "cfg-check" ? "cfg-chktext" : `cfg-${focus.split("-")[1]}-vline`));
  back?.focus?.({ preventScroll: true });
  paintUpdDot();
}
// after Check now or Update: read the config again every 2 s until nothing is running; one watcher at a time, stopped when Settings is left
let verWatch = false;
async function watchVersions() {
  if (verWatch) return;
  verWatch = true;
  try {
    for (;;) {
      await loadCfg(); drawVersions();
      if (view !== "settings" || !(cfg.checking || Object.keys(CLI_NAMES).some(cliUpdating))) break;
      await new Promise(r => setTimeout(r, 2000));
    }
  } catch (e) { /* the next poll shows a broken config */ } finally { verWatch = false; }
}
function cliState(k) {  // the block's summary and installed pill
  const c = cfg[k] || {}, sum = $(`cfg-${k}-sum`);
  if (!sum) return;  // a save can end after its tab was left
  sum.textContent = c.on ? (c.installed ? "on" : "on, not found") : "off";
  $(`cfg-${k}-state`).className = `cli-state ${!c.installed && c.on ? "warn" : "muted"}`;
  $(`cfg-${k}-state`).textContent = c.installed ? "installed" : "not found";
}
// ---------- the Assistant tab: everything about it, kept in its team.json (/api/settings, team=assistant), its model and effort in the roster ----------
// The team form's fields, worded for one member; nothing about folders, repos, members or templates.
const ASST_KEYS = ["lead_instructions", "autocompact", "mcp"];  // no context field (below) and no sandbox (never on)
const asstBy = fieldNodes("as-", {
  lead_instructions: ["Instructions", "What it should know about you and how it should work."],
  autocompact: ["Auto-compact at (tokens)", "It summarizes its chat at this size, 50000 to 1000000. Lower: cheaper turns, more frequent summaries. Applies from its next turn; Codex and Antigravity aren't affected."],
  mcp: ["Servers", "Which of the MCP servers Claude knows it gets. Fewer servers: a faster turn start and fewer tokens for tool lists. Applies from its next turn."],
});
// Limits: Auto-compact, folded in Advanced
asstBy.advanced = h("details", { class: "adv" }, el("summary", "", "Advanced"), asstBy.autocompact);
const asstGroups = [["Limits", false, ["advanced"], GROUPS.find(g => g[0] === "Limits")[3]], GROUPS.find(g => g[0] === "MCP servers")];
let asstWas = {}, asstSeq = 0, asstRun = null, asstSig = "";  // as `was` above: a field that differs holds an unsaved edit
const runSel = (id, label, help) => h("label", null, label, h("small", { id: `${id}-note` }, help), h("select", { id }));
const asstValues = () => ({ name: $("as-name").value, character: $("as-character").value, model: $("as-model").value, effort: $("as-effort").value, ...values("as-", ASST_KEYS) });
// The assistant has one member and its context and instructions both go into every turn, so there is no Team context field: a context someone
// wrote (not just shared.md's default heading) is put after the instructions in their box, with a note, and Save sends both fields in one request.
// Until then nothing on disk changes and shared.md is read each turn as before.
const asstNote = el("small", "", "Team context is now part of Instructions; Save to keep it here.");
asstNote.hidden = true;
asstBy.lead_instructions.append(asstNote);
$("as-card").append(asstBy.lead_instructions);
let asstCtx = "";  // the context text the box was prefilled with, until a save
const DEFAULT_HEADING = "# Shared context for every member";  // what shared.md starts with (roster.py): not something anyone wrote
const contextText = c => { const [first, ...rest] = (c || "").trim().split("\n"); return (first.trimEnd() === DEFAULT_HEADING ? rest : [first, ...rest]).join("\n").trim(); };
{
  const runs = group({ model: runSel("as-model", "Model", "The same as the button under its chat."), effort: runSel("as-effort", "Effort", "How long it thinks before it answers.") },
    ["Runs on", true, [["model", "effort"]], v => [CLI_NAMES[asstRun?.cli] || "", v.model ? modelLabel(asstRun?.cli, v.model) : "default model", v.effort].filter(Boolean).join(", ")], asstValues);
  const gs = [runs, ...asstGroups.map(g => group(asstBy, g, asstValues))];
  $("asst-form").insertBefore(h("div", { class: "grid" }, gs), $("asst-form").querySelector(".actions"));
  $("asst-form").oninput = () => refresh($("asst-form"));
}
asstWas = asstValues();  // every field empty: the first load fills them all
// The model and effort menus, from its lead's row: what it can run depends on its CLI. An edit stays; the rest follows the row.
// The effort menu for the model picked (its levels and its default differ): the pick stays if the new menu has it.
function drawAsstEfforts(row, model, want) {
  const e = $("as-effort"), { dflt, levels } = effortChoices(row.cli, model, row.ran, row.effort);
  e.replaceChildren(h("option", { value: "" }, `Default${dflt ? ` (${dflt})` : ""}`), ...levels.map(x => h("option", { value: x }, x)));  // "" follows the model's default; a level is a pick, the default's too
  e.value = [...e.options].some(o => o.value === want) ? want : "";
  $("as-effort-note").textContent = effortIgnored(row.cli, model) || "How long it thinks before it answers.";  // agy: the model's slug decides
  return dflt;
}
$("as-model").onchange = () => { if (asstRun) { drawAsstEfforts(asstRun, $("as-model").value, $("as-effort").value); refresh($("asst-form")); } };
function drawAsstRuns() {
  const row = teamOf(ASSISTANT)?.members.find(m => m.name === "lead");
  if (!row) return;
  const m = $("as-model"), e = $("as-effort"), { dflt, levels } = effortChoices(row.cli, row.model_set, row.ran, row.effort), dm = unsetModel(row.cli, row.ran);
  const sig = JSON.stringify([row.cli, row.model_set, row.ran, row.effort, dflt, levels, modelChoices(row.cli, row.model_set)]);
  if (sig === asstSig) return;  // a redraw would close an open menu
  asstSig = sig;
  const setE = row.effort || "", same = !asstRun || asstRun.cli === row.cli;  // another CLI's menus: an unsaved pick is of the other's, so it goes
  asstRun = { ...row };  // a copy: the overview may mutate its row in place
  const mv = same && m.value !== asstWas.model ? m.value : row.model_set || "", ev = same && e.value !== asstWas.effort ? e.value : setE;
  m.replaceChildren(...modelOptions(row.cli, mv, `Default${dm ? ` (${modelLabel(row.cli, dm)})` : ""}`)); m.value = mv;
  drawAsstEfforts(row, mv, ev);
  asstWas.model = row.model_set || ""; asstWas.effort = setE;
  refresh($("asst-form"));
}
async function fillAsst() {
  const n = ++asstSeq, [cur, mcp] = await Promise.all([api("/api/settings", undefined, ASSISTANT), api("/api/mcp", undefined, ASSISTANT).catch(() => [])]);
  if (n !== asstSeq) return;  // a newer load, or a save, since
  const now = asstValues(), got = { name: cur.name === ASSISTANT ? "Assistant" : cur.name, character: cur.character || "", ...Object.fromEntries(ASST_KEYS.map(k => [k, cur[k] ?? ""])) };
  // shortcut: the move clears whatever context is on disk at Save, even if it changed after this tab opened; upgrade if anything else starts writing the assistant's context
  const ctx = contextText(cur.context), stored = got.lead_instructions;
  if (ctx) got.lead_instructions = stored ? `${stored}\n\n${ctx}` : ctx;
  const edited = now.lead_instructions !== asstWas.lead_instructions;
  for (const k in got) if (now[k] === asstWas[k]) { setField("as-" + k, got[k]); asstWas[k] = asstValues()[k]; }
  if (ctx && !edited) asstWas.lead_instructions = stored;  // the box holds more than is stored, so Save has something to send
  asstCtx = ctx; asstNote.hidden = !ctx;
  asstSig = "";
  asstMcp = mcp; $("as-mcp").value = $("as-mcp").value;  // redraw the list, keeping the picks
  drawAsstRuns();
  $("asst-form").querySelector(".primary").disabled = false;
}
// On opening, and when the overview changes: the form, or one line on why there is none.
function drawAsst(opened) {
  if (!over || $("set-asst").hidden) return;  // the first overview calls again
  const t = teamOf(ASSISTANT), state = !t ? "none" : t.archived ? "off" : t.unreadable ? "unreadable" : "";
  const form = $("asst-form"), line = $("asst-off"), appeared = !state && form.hidden;
  form.hidden = !!state; line.hidden = !state; $("asst-offzone").hidden = !!state;
  const shown = state + (t?.turned_off ? "!" : "");  // its words differ with turned_off
  if (line.dataset.state !== shown) {  // only on a change: a redraw would take the button's focus
    line.dataset.state = shown;
    line.replaceChildren(...state === "none" ? ["There is no assistant yet. ", h("button", { class: "small", type: "button", onclick: guard(setupAssistant) }, "Set up assistant")]
      : state === "off" ? [`${asstName(t)} is off. ${t.turned_off ? "Turn on continues the same conversation; nothing was deleted." : "Turn on brings it back with its chat and files, as a new conversation."} `, h("button", { class: "small primary", type: "button", id: "asst-on", onclick: guard(turnOnAssistant) }, "Turn on")]
      : state ? ["The assistant's files can't be read."] : []);
  }
  if (!state && !appeared && !opened) drawAsstRuns();
  if (!state && (opened || appeared)) poll(fillAsst)();
}
// While a request runs its button is off: a second press would be refused ("not archived") after the first one's success.
const whileBusy = async (b, f) => { b.disabled = true; try { await f(); } finally { b.disabled = false; } };
const turnOnAssistant = ev => whileBusy(ev.currentTarget, async () => { await api("/api/restore", {}, ASSISTANT); await poll(loadOverview)(); await loadMembers(); });
$("asst-offbtn").onclick = guard(async () => {
  if (!arm("asst-offbtn", "Turn off? Click again")) return;
  await whileBusy($("asst-offbtn"), async () => { await api("/api/archive", { team: ASSISTANT }, null); await poll(loadOverview)(); await loadMembers(); });
});
$("asst-form").onsubmit = async ev => {
  ev.preventDefault();
  const err = $("as-err"), sent = Object.fromEntries(Object.entries(asstValues()).filter(([k, v]) => v !== asstWas[k])), runs = ["model", "effort"].filter(k => k in sent);
  const cli = asstRun?.cli;  // the CLI these menus were for when Save was pressed: saveRun refuses if it is another by the time it asks
  err.textContent = "";
  if (asstCtx) Object.assign(sent, { lead_instructions: asstValues().lead_instructions, context: "" });  // the context moves into the instructions in one request
  if (Object.keys(sent).length) {
    try {
      const { model, effort, ...rest } = sent;
      if (Object.keys(rest).length) await api("/api/settings", rest, ASSISTANT);
      Object.assign(asstWas, rest);  // what the field differs from now is an edit, typed back to the old value too
      if (asstCtx) { asstCtx = ""; asstNote.hidden = true; }
      for (const k of runs) { await saveRun(k, "lead", k === "effort" ? sent[k] || "default" : sent[k], ASSISTANT, cli); asstWas[k] = sent[k]; }
    } catch (e) { saveFailed(err, "the assistant", e); return; }
    poll(loadOverview)(); poll(fillAsst)();  // drops a load from before the save
  }
  const b = $("asst-form").querySelector(".primary");
  b.textContent = "Saved"; setTimeout(() => { b.textContent = "Save"; }, 1500);
};

// ---------- Plugins (#/plugins): a card per plugin that opens in a dialog with its details, from GET /api/plugins; core's side is app.js ----------
const PLUG_TRUST = "A plugin can do everything you can: its page part runs inside coteam's page and can call every API, starting agents included, and its program runs as your user. Turn on only plugins you trust.";
const PLUG_COLOURS = "Only colours, checked by coteam: a theme runs no code.";
// What the window does with a plugin that is on: nodes for its state line.
function plugStateNodes(p) {
  const r = plug.run.get(p.id), reload = h("button", { type: "button", class: "small", onclick: () => location.reload() }, "Reload");
  if (p.error || !p.parts.includes("page")) return p.on && !p.parts.includes("theme") && !p.run ? ["On. It has no page part."] : [];  // its program's state says it
  if (plug.off) return p.on ? ["Not loaded in this window: it was opened with ?plugins=off."] : [];
  if (r?.state === "failed") return [el("span", "ferr", `Failed to start: ${r.err}`)];
  if (r?.state === "starting") return ["Starting…"];
  if (r?.state === "started") return [p.on ? p.run?.state === "running" ? "" : "Running." : ["Turned off elsewhere, still running here. ", reload], r.last && el("span", "ferr", ` Last error: ${r.last}`)];
  return p.on ? ["Turned on: reload the page to start it. ", reload] : [];  // never loaded here, or turned off and on again (a module can't be unloaded)
}
const plugIsTheme = p => p.parts.includes("theme");
let plugBox, plugId = "", plugOpenedAt = 0;  // the dialog every plugin opens in (made on first use), and the id of the plugin in it
// A card's foot, short: [the mark, the words, in trouble]; the dialog says it all.
function plugCardState(p) {
  const r = plug.run.get(p.id), s = p.settings.find(q => q.value && !q.found);
  if (p.error) return ["failed", "Can't be used", true];
  if (!p.on) return [];
  if (plugIsTheme(p)) return ["done", "In use"];
  if (s) return ["failed", `${s.label}: not found`, true];
  if (p.run?.state === "waiting") return ["blocked", p.run.next ? `Stopped. Starts again at ${time(p.run.next, true)}` : "Stopped", true];
  if (r?.state === "failed") return ["failed", "Failed to start", true];
  if (r?.last) return ["failed", "Hit an error", true];
  if (r?.state === "starting") return ["queued", "Starting…"];
  if (p.parts.includes("page") && r?.state !== "started") return plug.off ? ["idle", "Not loaded in this window"] : ["queued", "Reload the page to start it"];
  if (p.run?.state === "locked") return ["idle", "Another coteam runs its program"];
  return p.run || p.parts.includes("page") ? ["done", "Running"] : ["done", "On"];
}
// What the server says about a program that stays (`run`); nothing while the plugin is off.
function plugRunText(p) {
  const r = p.on && p.run;
  if (r?.state === "running") return "Its program is running.";
  if (r?.state === "waiting") return r.next ? `Its program stopped. Starts again at ${time(r.next, true)}.` : "Its program stopped.";
  return r?.state === "locked" ? "Another coteam runs its program." : "";
}
const plugShow = (n, text) => { if (n.textContent !== text) n.textContent = text; };  // unchanged: not announced again, a selection stays
// A card as it should be now, and the open plugin's dialog (when it is that one).
function plugRow(p) {
  const card = $(`plug-card-${p.id}`);
  if (!card) return;  // not drawn yet
  const [mark, text = "", bad] = plugCardState(p), key = `${mark}|${text}|${bad}`, st = $(`plug-cs-${p.id}`);
  card.className = `pcard ${p.on ? "on" : "off"}${p.error || bad ? " bad" : ""}`;
  if (st.dataset.k !== key) {  // only when it says something else: the list is read again every 10 s
    st.dataset.k = key; st.className = `pc-state${bad ? " bad" : ""}`;
    st.replaceChildren(...mark ? [el("span", `st ${mark}`, ""), el("span", "", text)] : []);
  }
  for (const b of document.querySelectorAll("input[data-plug]")) {  // the card's switch and the dialog's; a disabled one is waiting for its own answer
    if (b.dataset.plug !== p.id || b.disabled && !p.error) continue;
    b.checked = p.on; b.disabled = !!p.error; b.parentNode.lastChild.textContent = p.on ? "On" : "Off";
  }
  if (plugId === p.id) plugDlgPaint(p);
}
function plugRows() {
  plug.list.forEach(plugRow);
  const n = $("plug-count");
  if (n) n.textContent = `${plug.list.filter(p => p.on).length} of ${plug.list.length} on`;
}
// What changes while a plugin is open: the trust text's weight, the state lines, the controls its page part adds.
function plugDlgPaint(p) {
  const first = !p.on && !plugIsTheme(p) && !p.error;  // code is never switched on with this text unseen
  const trust = $(`plug-trust-${p.id}`);
  if (first && !trust.classList.contains("first")) plugBox.scrollTop = 0;  // turned off in here: the warning is back on top, in view
  trust.classList.toggle("first", first);
  plugShow($(`plug-first-${p.id}`), first ? "Not switched on yet: switch it on above." : "");
  const text = plugRunText(p);
  plugShow($(`plug-run-${p.id}`), text); plugShow($(`plug-lines-${p.id}`), text && p.run.lines.join("\n"));
  const state = $(`plug-state-${p.id}`), nodes = plugStateNodes(p).flat().filter(Boolean);
  if (state.textContent !== nodes.map(n => n.textContent ?? n).join("")) state.replaceChildren(...nodes);  // a focused Reload stays
  const r = plug.run.get(p.id), slot = $(`plug-set-${p.id}`), want = r && r.state !== "off" && r.state !== "failed" ? [r.host] : [];
  if (slot.childNodes.length !== want.length || want.some((n, i) => slot.childNodes[i] !== n)) slot.replaceChildren(...want);  // a host in place stays (it may hold the focus)
}
function plugDlgOpen(id) {
  const p = plug.list.find(x => x.id === id);
  if (!p) return;
  if (!plugBox) {  // like Archive's: Esc closes, the browser keeps the focus in it
    plugBox = h("dialog", { class: "modal pdlg", "aria-labelledby": "plug-h" });
    plugBox.onclose = () => {
      if (plugBox.open) return;  // the event comes late: the dialog was opened again meanwhile, and that one stays
      const was = plugId; plugId = ""; plugBox.replaceChildren(); if (document.activeElement === document.body) $(`plug-open-${was}`)?.focus();
    };
    document.body.append(plugBox);
    addEventListener("hashchange", () => plugBox.open && plugBox.close());
  }
  plugId = id; plugOpenedAt = performance.now();
  plugBox.replaceChildren(...plugDetails(p));
  plugBox.showModal(); plugRow(p);
  plugBox.scrollTop = 0;  // the dialog is reused: not at the offset it was closed at, where the trust text would be out of view
  if (!p.on && !plugIsTheme(p) && !p.error) $(`plug-trust-${id}`).focus();  // the warning first, not the switch
}
// The switch: a checkbox, with On or Off in a word too.
function plugSw(p, id, desc) {
  const flip = guard(async e => {
    const box = e.target;
    // code is never switched on with its trust text unseen: a card's switch only opens it, with the text on top, and the dialog's switch turns it on
    if (box.checked && !plugIsTheme(p) && !box.closest("dialog")) { box.checked = false; return plugDlgOpen(p.id); }
    // a double click on a card's switch: the dialog's switch comes under the pointer, and the second click is too soon to have read anything
    if (box.checked && box.closest("dialog") && e.timeStamp - plugOpenedAt < 500) return void (box.checked = false);
    box.parentNode.lastChild.textContent = box.checked ? "On" : "Off"; box.disabled = true;
    try { await plugSwitch(p.id, box.checked, plugIsTheme(p)); }
    finally {  // in place from the list (a failed save shows what the server says): the card is not drawn again
      const q = plug.list.find(x => x.id === p.id);
      box.disabled = false;
      if (q && plugIsTheme(q) !== plugIsTheme(p)) { plugBox?.open && plugBox.close(); drawPlugins(); }  // the folder changed under the card: drawn again for the right trust text and group
      else if (q) plugRow(q);
      if (document.activeElement === document.body) (box.isConnected ? box : $(`plug-on-${p.id}`))?.focus();  // a disabled box lost the focus; one typed elsewhere meanwhile keeps it
    }
  });
  return h("label", { class: "sw" }, h("input", { type: "checkbox", role: "switch", id, "data-plug": p.id, checked: p.on, disabled: !!p.error, "aria-label": p.name, "aria-describedby": desc, onchange: flip }), el("i", "", ""), el("span", "", p.on ? "On" : "Off"));
}
// A theme as two small pages, light and dark, in its own colours (checked #hex values from its plugin.json).
function plugLook(p) {
  const half = c => {
    const d = h("div", null, el("span", "r", ""), h("span", { class: "p" }, h("span", null, el("span", "l", ""), el("span", "l", "")), h("span", { class: "d" }, el("i", "", ""), el("i", "", ""), el("i", "", ""), el("b", "", ""))));
    for (const [k, v] of Object.entries(c || {})) if (/^#[0-9a-f]{3,8}$/i.test(v)) d.style.setProperty(`--t-${k}`, v);
    return d;
  };
  return h("div", { class: "pc-look", role: "img", "aria-label": `${p.name}: its light and dark colours` }, half(p.look?.light), half(p.look?.dark));
}
const plugCard = p => h("article", { class: "pcard", id: `plug-card-${p.id}` },
  h("header", null, h("h3", null, h("button", { type: "button", class: "pc-open", id: `plug-open-${p.id}`, "aria-haspopup": "dialog", onclick: () => plugDlgOpen(p.id) }, p.name)), plugSw(p, `plug-on-${p.id}`)),
  plugIsTheme(p) && plugLook(p), el("p", "pc-about", p.error || p.about),
  h("footer", null, h("span", { class: "pc-state", id: `plug-cs-${p.id}` }), el("span", "pc-from", p.shipped ? "Shipped" : "Your own")));
function plugDetails(p) {  // the dialog's parts: its head and body
  const found = (s, v) => !v ? "not set" : s.found ? "found" : "not found";
  const fields = p.settings.map(s => {
    // the id: a prefix no row part has, and a key holds no "-", so the last one splits id from key
    const id = `plugf-${p.id}-${s.key}`, secret = s.type === "secret";
    let sent = s.value;  // the last value sent (or what the server has): a value typed again after another went out is still sent
    const err = el("span", "ferr", ""), mark = s.type !== "text" && el("span", "", "");  // a line of text is neither found nor missing
    const have = () => plug.list.find(q => q.id === p.id)?.settings.find(q => q.key === s.key) || s;
    const paint = now => {
      if (secret) {  // the server never says the value, only whether there is one
        mark.textContent = now.set ? "set" : "not set"; mark.className = "plug-found";
        input.placeholder = now.set ? "Paste a new one to replace it" : ""; clear.hidden = !now.set;
      } else if (mark) { mark.textContent = found(now, now.value); mark.className = `plug-found${now.value && !now.found ? " ferr" : ""}`; }
    };
    const save = async v => {
      err.textContent = "";
      try { await plugSave(p.id, { [s.key]: v }); } catch (x) {
        await plugRead().catch(() => {});  // back to what the server has: a save that timed out may have landed, which is then no error
        if (secret ? v || have().set : have().value !== v) err.textContent = x.message;  // a new secret can't be read back to check
      }
      paint(have()); plugRedraw();  // the program starts again after a save
    };
    let sending = null;  // the secret on its way: not sent twice
    const sendSecret = async box => {
      const v = box.value.trim();
      if (!v || v === sending) return;  // emptying the field is not Clear
      sending = v;
      await save(v);
      if (sending === v) sending = null;
      if (!err.textContent && box.value.trim() === v) box.value = "";  // a refused one stays; not over what was typed meanwhile
    };
    const input = h("input", { id, value: secret ? null : s.value, disabled: !!p.error, placeholder: s.default || "", maxlength: s.type === "text" ? "500" : null,
      // a secret: not filled by the browser, nor offered to a password manager (the last four are theirs)
      ...secret && { type: "password", autocomplete: "new-password", spellcheck: "false", "data-1p-ignore": true, "data-lpignore": "true", "data-bwignore": true, "data-form-type": "other",
        // `change` comes only for an edit: after a refusal Enter tries the same text again (and stands in for the browser's own `change`)
        onkeydown: e => {
          if (e.key !== "Enter" || !err.textContent) return;
          e.preventDefault();
          if (!e.repeat) return sendSecret(e.target);
        } },
      onchange: async e => {
        if (secret) return sendSecret(e.target);
        const v = e.target.value.trim();
        e.target.value = v;
        if (v === sent) return;
        sent = v;
        await save(v);
        if (e.target.value === v) e.target.value = have().value;  // not over what was typed meanwhile
        if (sent === v) sent = have().value;
      } });
    const clear = secret && h("button", { type: "button", class: "small", disabled: !!p.error, "aria-label": `Clear ${s.label}`, onclick: async () => {
      await save("");
      if (clear.hidden && [clear, document.body].includes(document.activeElement)) input.focus();  // the button is gone with the secret
    } }, "Clear");
    paint(s);
    const name = h("span", null, s.label, " ", mark), hint = s.hint && el("small", "", s.hint);
    if (!secret) return h("label", null, name, hint, input, err);
    return h("div", { class: "field" }, h("label", { for: id }, name), hint, h("div", { class: "addrow" }, input, clear), err);  // a button in a label would take its clicks
  });
  const r = plug.run.get(p.id), slot = h("div", { class: "plug-set", id: `plug-set-${p.id}` }, r && r.state !== "off" && r.state !== "failed" ? r.host : null);
  return [
    h("div", { class: "ps-head" }, h("h2", { id: "plug-h" }, p.name), plugSw(p, `plug-dlg-${p.id}`, `plug-trust-${p.id}`), h("button", { type: "button", class: "small x", "aria-label": "Close", onclick: () => plugBox.close() }, "×")),
    h("div", { class: "ps-body" },
      h("div", { class: "ps-trust", id: `plug-trust-${p.id}`, tabindex: "-1" }, plugIsTheme(p) ? PLUG_COLOURS : PLUG_TRUST, h("b", { id: `plug-first-${p.id}`, role: "status" })),
      plugIsTheme(p) && plugLook(p), p.about && el("p", "", p.about), p.note && el("p", "muted", p.note),
      p.error && h("div", { class: "ps-state bad" }, el("div", "", `Can't be used: ${p.error}`)),
      h("div", { class: "ps-state" }, h("div", { id: `plug-state-${p.id}`, role: "status" }), h("div", { id: `plug-run-${p.id}`, role: "status" }), h("pre", { class: "plug-lines", id: `plug-lines-${p.id}` })),
      h("section", { class: "ps-set" }, h("h3", null, "Settings", el("span", "", "Saved as you change them")), h("form", { class: "grid", onsubmit: e => e.preventDefault() }, ...fields, slot)),
      h("div", { class: "ps-path" }, h("div", null, p.shipped ? "Shipped with coteam" : "Your own plugin", el("span", "mono", p.path)))),
  ];
}
function drawPlugins() {
  if (view !== "plugins") return;
  const themes = plug.list.filter(plugIsTheme), code = plug.list.filter(p => !plugIsTheme(p));
  const list = ps => ps.length && h("div", { class: "pcards" }, ps.map(plugCard));
  $("v-plugins").replaceChildren(...[
    h("div", { class: "head" }, h("div", null, el("h1", "", "Plugins"), el("p", "lede", "For every team. Each is off until you switch it on.")), h("span", { class: "muted", id: "plug-count" })),
    plug.off && h("p", { class: "muted" }, "Plugins are off in this window: it was opened with ?plugins=off. ", h("a", { href: "/", onclick: plugBack }, "Open it with plugins")),
    plug.error && el("p", "ferr", plug.error),
    !plug.list.length && el("p", "muted", "No plugins yet. A plugin is a folder with a plugin.json: copy it into the plugins folder of coteam's home (~/coteam, unless COTEAM_HOME says otherwise), then open this page again."),
    list(code),
    themes.length && el("h2", "folder-h", "Colour themes"),
    themes.length && h("p", { class: "muted" }, "Colours only. You can also choose one in ", h("a", { href: "#/settings" }, "Settings > General > Colours"), "."),
    list(themes)].filter(Boolean));
  plugRows();
}
let plugsSeq = 0;
async function openPlugins() {  // on opening: the list is read again
  const n = ++plugsSeq, v = $("v-plugins");
  v.inert = true;  // what was drawn last time can't be typed in meanwhile, only to be drawn over
  try { await plugRead(); } catch (e) { $("err").textContent = e.message; }
  if (n !== plugsSeq) return;
  v.inert = false; drawPlugins();
}
function plugPaint() {  // a plugin started, failed or went off, or hit an error: only the cards' words and the open plugin's state lines, so a field being typed in stays
  paintColours();
  if (view === "plugins") plugRows();
}
// While the page is open and a plugin with a program that stays is on, the list is read again (index.html's pollers, every 10 s).
let readingRuns = false;  // a slow server gets no second read behind the first
async function readRuns() {
  if (readingRuns || view !== "plugins" || !plug.list.some(p => p.on && p.run)) return;
  readingRuns = true;
  try { await plugRead(); } finally { readingRuns = false; }
  plugPaint();
}
// Settings > General, "Colours": coteam's own or a theme plugin, the same switch as on the Plugins page. No row without a theme.
let colourQ = Promise.resolve(), colourPicks = 0;  // switches go one at a time; while any is on its way the radios keep what was picked
function paintColours() {
  const box = $("colours");  // only while General is drawn
  if (!box) return;
  const themes = plug.list.filter(p => p.parts.includes("theme") && !p.error), drawn = JSON.stringify(themes.map(p => [p.id, p.name]));
  box.hidden = !themes.length;
  if (box.drawn !== drawn) {  // drawn again only when the themes change, so the focus stays in it
    box.drawn = drawn;
    box.replaceChildren(...["Colours",
      h("small", null, "For every browser, unlike the rest here."),  // the server keeps the switch
      h("div", { class: "seg", role: "radiogroup", "aria-label": "Colours" }, [["", "coteam's own"], ...themes.map(p => [p.id, p.name])].map(([id, name]) =>
        h("label", null, h("input", { type: "radio", name: "colours", id: `colours-${id}`, value: id, onchange: () => pickColours(id) }), name))),
      plug.off && h("small", null, "Themes are off in this window (?plugins=off): a choice here shows in other windows. ", h("a", { href: "/", onclick: plugBack }, "Open it with them"))].filter(Boolean));
  }
  if (!colourPicks) for (const i of box.querySelectorAll("input")) i.checked = i.value === (plug.theme || "");
}
const pickColours = guard(id => {
  colourPicks++;
  const run = colourQ.then(async () => {
    if (id) return plugSwitch(id, true, true);  // the server turns the other themes off
    await plugRead();  // another window may have switched meanwhile
    while (plug.theme) await plugSwitch(plug.theme, false);  // a hand-edited plugins.json can have a second one on behind it
  });
  colourQ = run.catch(() => {});
  return run.finally(() => { colourPicks--; paintColours(); });
});
// Another window may have switched: read again on coming back to this one, and as General opens (a new theme folder shows then).
const readColours = poll(async () => { if (!document.hidden) { await plugRead(); paintColours(); } });
addEventListener("focus", readColours); addEventListener("visibilitychange", readColours);
function drawAppSettings() {
  const pref = document.documentElement.dataset.pref;
  const grp = (title, sum, k, ...body) => h("details", { class: "grp", open: true }, h("summary", null, el("b", "", title), h("span", { class: "muted", id: k ? `cfg-${k}-sum` : null }, sum)), h("div", { class: "body" }, ...body));
  const theme = h("div", { class: "seg", role: "radiogroup", "aria-label": "Theme" }, [["auto", "Auto"], ["light", "Light"], ["dark", "Dark"]].map(([p, n]) =>
    h("label", null, h("input", { type: "radio", name: "theme", id: `theme-${p}`, value: p, checked: p === pref, onchange: () => {
      applyTheme(p); try { localStorage.setItem("coteam.theme", p); } catch (e) {} } }), n)));
  const sizes = (k, name, note, labels) => h("div", { class: "field" }, name, note && el("small", "", note), h("div", { class: "seg", role: "radiogroup", "aria-label": name }, TEXT_SIZES[k].map((v, i) =>
    h("label", null, h("input", { type: "radio", name: `${k}size`, id: `${k}size-${v}`, value: v, checked: v === textSize[k], onchange: () => chooseTextSize(k, v) }), labels[i]))));
  const mod = MAC ? "⌘" : "Ctrl ";
  const look = [h("div", { class: "field" }, "Theme", theme), h("div", { class: "field", id: "colours", hidden: true }),
    sizes("ui", "Interface size", `The whole page. Also ${mod}+, ${mod}−, ${mod}0.`, ["Small 13", "Medium 14", "Large 15", "Extra large 16"]),
    sizes("chat", "Chat text", "Messages and the box you type in.", TEXT_SIZES.chat.map(String)),
    h("div", { class: "field" }, "Chat background", h("div", { class: "seg", role: "radiogroup", "aria-label": "Chat background" }, [["", "None"], ...Object.entries(CHAT_BGS)].map(([v, n]) =>
      h("label", null, h("input", { type: "radio", name: "chatbg", id: `chatbg-${v || "none"}`, value: v, checked: v === chatBg, onchange: () => {
        setChatBg(v); try { localStorage.setItem("coteam.chatbg", v); } catch (e) {} } }), n))))];
  const cli = (k, name) => {
    const c = cfg[k] || {}, err = el("span", "ferr", ""), save = what => e => saveCfg(k, what, what === "on" ? e.target.checked : e.target.value, e.target, err);
    const path = e => { e.target.value = e.target.value.trim(); if (e.target.value !== (cfg[k]?.path || "")) save("path")(e); };
    const choose = (what, choices, v) => h("select", { id: `cfg-${k}-${what}`, onchange: save(what) },
      h("option", { value: "" }, "CLI default"), ...choices.map(([x, n]) => h("option", { value: x, selected: x === v }, n)));
    const efforts = [...new Set([...effortList[k] || [], ...c.effort ? [c.effort] : []])].map(x => [x, x]);
    const model = choose("model", modelChoices(k, c.model), c.model), effort = choose("effort", efforts, c.effort);
    const syncEffort = () => { note.textContent = effortIgnored(k, cfg[k]?.model) || "For new hires."; };
    const note = el("small", "", "For new hires.");
    model.onchange = async e => { await save("model")(e); syncEffort(); }; syncEffort();
    return grp(name, "", k,
      h("label", { class: "check" }, h("input", { type: "checkbox", id: `cfg-${k}-on`, checked: !!c.on, onchange: save("on") }), h("span", null, "On"),
        h("span", { id: `cfg-${k}-state` })),
      h("label", null, "Path", el("small", "", `For the Mac app, which doesn't see the shell's PATH. Empty: ${k} from PATH.`),
        h("input", { id: `cfg-${k}-path`, value: c.path || "", placeholder: k, onchange: path, onkeydown: e => e.key === "Enter" && path(e) })),
      h("div", { class: "two" },
        h("label", null, "Default model", el("small", "", "For new hires."), model),
        h("label", null, "Default effort", note, effort)),
      h("div", { class: "ver", id: `cfg-${k}-ver` }, ...versionKids(k)),
      ownModels(k),
      err);
  };
  const termErr = el("span", "ferr", "");
  const term = grp("Terminal", "", "", h("label", null, "App for the Terminal button", el("small", "", "macOS only; on Linux the first terminal found is used."),
    h("select", { id: "cfg-terminal", onchange: e => saveCfg("terminal", "terminal", e.target.value, e.target, termErr)}, [["", "Auto"], ...["Terminal", "iTerm", "Ghostty", "Alacritty"].map(x => [x, x])].map(([v, n]) => h("option", { value: v, selected: v === (cfg.terminal || "") }, n))), termErr));
  $("app-form").replaceChildren(grp("Appearance", "for this browser", "", ...look), ...cfgErr ? [] : [term, h("div", { class: "chkrow muted", id: "cfg-chkrow" }, ...checkKids())],
    ...cfgErr ? [el("p", "ferr", `Can't load the CLI settings: ${cfgErr}`)] : [cli("claude", "Claude Code"), cli("codex", "Codex"), cli("agy", "Antigravity")]);
  if (!cfgErr) for (const k of Object.keys(CLI_NAMES)) cliState(k);
  if (cfg.checking || Object.keys(CLI_NAMES).some(cliUpdating)) watchVersions();  // opened while one runs
  paintUpdDot();
  paintColours();
}

// ---------- templates (#/settings): the list, and an editor for one; a save writes the whole template (/api/template-put) ----------
let tplList = [], tplOpen = 0, ed = null, tplQ = Promise.resolve(), tplLoads = 0, tplDrawn = 0, tplTimer;  // ed: the open editor {old: its saved name (null: new), settings: as loaded, busy, next}
const tplWrite = job => (tplQ = tplQ.then(() => job(), () => job()));  // every template write on the page, one after another: a reopened editor can't overtake an older save
function memRow(m = {}) {  // one editable member; read back by tplMem
  const role = h("textarea", { "data-k": "role", rows: 3, required: true, placeholder: "What this member does" });
  role.value = m.role || "";
  const cli = h("select", { "data-k": "cli" }, Object.keys(CLI_NAMES).map(c => h("option", { value: c, selected: c === (m.cli || "claude") }, c))), model = h("select", { "data-k": "model" });
  const showModel = () => { const set = cli.value === (m.cli || "claude") && m.model || ""; model.replaceChildren(...modelOptions(cli.value, set, "CLI default")); model.value = set; };  // a model makes no sense for the other CLI
  const effort = h("input", { "data-k": "effort", value: m.effort || "", placeholder: "CLI default" }), effortNote = el("small", "", "");
  const syncEffort = () => { effortNote.textContent = effortIgnored(cli.value, model.value || cfg[cli.value]?.model); };  // a blank model is the app default for that CLI, which hires use
  cli.onchange = () => { showModel(); syncEffort(); }; model.onchange = syncEffort; showModel(); syncEffort();
  const r = h("div", { class: "tpl-row" },
    h("div", { class: "two" },
      h("label", null, "Name", h("input", { "data-k": "name", value: m.name || "", required: true, pattern: "[A-Za-z0-9][A-Za-z0-9 _\\-]{0,47}", placeholder: "e.g. dev" })),
      h("label", null, "CLI", cli)),
    h("label", null, "Role", role),
    h("div", { class: "two" },
      h("label", null, "Model", model),
      h("label", null, "Effort", effortNote, effort)),
    h("div", { class: "two" },
      h("label", null, "Groups", el("small", "", "Comma-separated."), h("input", { "data-k": "groups", value: (m.groups || []).join(", "), placeholder: "e.g. backend" })),
      h("label", null, "Icon", el("small", "", "One emoji, optional."), h("input", { "data-k": "icon", value: m.icon || "" }))),
    h("div", { class: "actions" },
      h("label", { class: "check hint" }, h("input", { "data-k": "permanent", type: "checkbox", checked: !!m.permanent }), h("span", null, "Permanent", el("small", "", "The lead can't fire it."))),
      h("button", { type: "button", class: "small", onclick: () => r.remove() }, "Remove member")));
  return r;
}
const tplMem = r => { const v = k => r.querySelector(`[data-k=${k}]`);
  return { name: v("name").value.trim(), role: v("role").value, cli: v("cli").value, model: v("model").value.trim(), effort: v("effort").value.trim(),
    groups: v("groups").value.split(",").map(g => g.trim()).filter(Boolean), permanent: v("permanent").checked, icon: v("icon").value.trim() }; };
function tplBody(e) {  // the editor as it stands; settings it doesn't edit (repo, base, any other) go back as loaded
  const { repo, base, ...edited } = values("e-");
  return { name: $("e-name").value.trim(), settings: { ...e.settings, ...edited }, members: [...$("e-mems").children].map(tplMem) };
}
async function tplSave(e) {  // queued by tplWrite; Saves of e meanwhile only update e.next, so the latest one goes; answers touch only e's editor
  try {
    while (e.next) {
      const body = { ...e.next, ...e.old ? { old_name: e.old } : {} }, at = tplHash(e.old);  // old_name renames (the same name just overwrites)
      e.next = null;
      try { e.old = (await api("/api/template-put", body, null)).name; }
      catch (x) { if (e === ed && !e.next) $("tpl-err").textContent = x.message; continue; }
      poll(drawTplList)();  // whichever editor is open now
      if (e === ed && location.hash === at) { $("tpl-title").textContent = e.old; history.replaceState(history.state, "", tplHash(e.old)); }  // no hashchange: the editor stays as it is
      if (e === ed && !e.next) { const b = $("tpl-ed").querySelector(".primary"); $("tpl-ed-del").hidden = false;
        b.textContent = "Saved"; clearTimeout(tplTimer); tplTimer = setTimeout(() => { b.textContent = "Save template"; }, 1500); }
    }
  } finally { e.busy = false; }
}
const tplHash = name => "#/settings/templates/" + (name == null ? "+new" : encodeURIComponent(name));
function tplClose() { ++tplOpen; ed = null; $("tpl-ed").hidden = true; }
async function drawTplList() {
  const n = ++tplLoads, l = await api("/api/templates", undefined, null);
  if (n < tplDrawn) return;  // an older load answering late would bring back a renamed or deleted one
  tplDrawn = n; tplList = l;
  $("tpl-list").replaceChildren(...tplList.map(t => h("li", null, h("span", null, h("b", null, t.name)), el("span", "muted", `${t.members} member${t.members === 1 ? "" : "s"}`),
    h("a", { class: "btn small", "aria-label": `Edit ${t.name}`, href: tplHash(t.name) }, "Edit"))));
  if (!tplList.length) $("tpl-list").append(el("li", "muted", "No templates yet."));
}
async function openTpl(name) {  // name null: a new, empty one
  tplClose(); const n = tplOpen;  // the one open before isn't editable under this URL, even if this load fails
  $("tpl-title").textContent = name || "New template";
  await tplQ.catch(() => {});  // load what the writes before it leave
  if (n !== tplOpen) return;
  const [t] = await Promise.all([name ? api("/api/template?name=" + encodeURIComponent(name), undefined, null) : { settings: {}, members: [] }, poll(loadCfg)()]);  // the model menus need /api/models
  if (n !== tplOpen) return;
  ed = { old: name, settings: t.settings, busy: false, next: null };
  $("tpl-ed").reset(); $("tpl-err").textContent = ""; clearTimeout(tplTimer); $("tpl-ed").querySelector(".primary").textContent = "Save template"; disarm("tpl-ed-del");
  for (const [k] of FIELDS) setField("e-" + k, t.settings[k]);
  $("e-name").value = name || "";
  $("e-mems").replaceChildren(...t.members.map(memRow));
  $("tpl-title").textContent = name || "New template";
  $("tpl-ed-del").hidden = !name; $("tpl-ed").hidden = false; refresh($("tpl-ed"));
  $("e-name").focus();
}
$("set-tpl").append(h("form", { class: "grid", id: "tpl-lists", onsubmit: e => e.preventDefault() }, h("p", { class: "lede" }, "New teams can start from one."), h("ul", { id: "tpl-list", class: "tpl-members" }),
    h("div", { class: "actions" }, h("a", { class: "btn", href: "#/settings/templates/+new" }, "New template"))),
  h("form", { class: "grid", id: "tpl-ed", hidden: true }));
$("tpl-ed").append(...fields("e-", h("label", null, "Template name", el("small", "", "Letters, digits, spaces, - and _."),
    h("input", { id: "e-name", required: true, pattern: "[A-Za-z0-9][A-Za-z0-9 _\\-]{0,47}", placeholder: "e.g. Web feature team" }))),
  h("details", { class: "grp", open: true }, h("summary", null, el("b", "", "Members"), el("span", "muted", "besides the lead")),
    h("div", { class: "body" }, h("div", { id: "e-mems", class: "grid" }), h("div", { class: "actions" }, h("button", { type: "button", onclick: () => $("e-mems").append(memRow()) }, "Add member")))),
  h("div", { class: "actions savebar" }, h("button", { class: "primary" }, "Save template"), h("button", { type: "button", class: "danger", id: "tpl-ed-del" }, "Delete template"),
    h("a", { class: "btn", href: "#/settings/templates" }, "Close"), el("span", "ferr", "")));
$("tpl-ed").querySelector(".ferr").id = "tpl-err";
$("tpl-ed").querySelector(".grp summary b").textContent = "Name & folder";  // "General" would read as the app's General tab
$("e-repo").closest(".grp").hidden = true;  // a template has no repo or base; kept in the DOM so values() reads it
$("tpl-ed").oninput = () => refresh($("tpl-ed"));
$("tpl-ed").onsubmit = ev => { ev.preventDefault(); $("tpl-err").textContent = ""; ed.next = tplBody(ed); if (!ed.busy) { const e = ed; e.busy = true; tplWrite(() => tplSave(e)); } };
$("tpl-ed-del").onclick = () => {
  const e = ed;
  if (!arm("tpl-ed-del", "Delete? (click again)")) return;
  tplWrite(async () => {  // after the saves before it, so e.old is the name they left
    try { await api("/api/template-delete", { name: e.old }, null); } catch (x) { if (e === ed) $("tpl-err").textContent = x.message; return; }
    poll(drawTplList)();
    // Back must not open the deleted one: return to the list it was opened from, else the list takes its place
    if (e === ed) history.state?.from === "#/settings/templates" ? history.back() : location.replace("#/settings/templates");
  });
};

// ---------- Automations (#/automations): every team's, from one store; the running `coteam ui` sends each at its local time (once a day, late if it was down) ----------
let autoSeq = 0, autoBox, autoSig = null, autoDue = Infinity;  // autoSig: the live teams and members the list was drawn for; autoDue: when a shown next run passes
const running = new Set();  // ids of the Run now requests in flight: a redrawn button stays disabled
const liveIds = () => over.teams.filter(t => !t.archived).map(t => t.id).join();
// a hire, fire or rehire changes what a row can run (its `error` is the server's), so the members count too
const autoKey = () => over.teams.filter(t => !t.archived).map(t => `${t.id}:${t.members.map(m => m.name)}`).join(";");
const autoStale = () => autoKey() !== autoSig || Date.now() >= autoDue;
// "today, 09:00" / "tomorrow, 09:00" / "Thu 10 Dec, 09:00" in the browser's time, from the API's "YYYY-MM-DDTHH:MM+HH:MM"
function nextRun(next) {
  const d = new Date(next), now = new Date(), tomorrow = new Date(now.getFullYear(), now.getMonth(), now.getDate() + 1);
  const [wd, mon, day] = d.toDateString().split(" ");
  return `${d.toDateString() === now.toDateString() ? "today" : d.toDateString() === tomorrow.toDateString() ? "tomorrow" : `${wd} ${+day} ${mon}`}, ${d.toTimeString().slice(0, 5)}`;
}
async function drawAutomations() {
  const n = ++autoSeq, teams = asstFirst(over.teams.filter(t => !t.archived));
  autoSig = autoKey(); autoDue = Infinity;
  const { list = [], err } = await api("/api/schedules", undefined, null).then(list => ({ list }), e => ({ err: e.message }));
  // by team, member and id: a topic of another member's chat isn't this automation's label (the server sends it unlabelled); a team that can't be read: its rows say why
  const topics = new Map((await Promise.all([...new Set(list.filter(x => x.topic).map(x => x.team))]
    .map(id => api("/api/members", undefined, id).then(ms => ms.flatMap(m => m.topics.map(t => [`${id}/${m.name}/${t.id}`, t])), () => [])))).flat());
  if (n !== autoSeq || view !== "automations") return;
  const due = list.filter(x => x.next).map(x => Date.parse(x.next));
  if (due.length) autoDue = Math.max(Math.min(...due), Date.now() + 3e4);  // a due run goes within a minute: look again, but not on every poll
  // by team: the live ones in their order, then archived and missing ones that still have some
  const groups = [...new Set([...teams.map(t => t.id), ...list.map(x => x.team)])]
    .map(id => ({ t: teamOf(id) ?? { id, name: id, members: [] }, mine: list.filter(x => x.team === id) })).filter(g => g.mine.length);
  const make = h("button", { class: "primary", type: "button", disabled: !teams.length, onclick: () => openAutomation(teams) }, "New automation");
  $("v-automations").replaceChildren(
    h("div", { class: "head" }, h("div", null, el("h1", "", "Automations"),
      el("p", "lede", list.length ? `${list.length} automation${list.length > 1 ? "s" : ""}, sent while coteam runs.` : err ? "" : "Nothing scheduled.")), make),
    err ? el("p", "muted", `Could not load: ${err}`) : groups.length ? h("div", { class: "autos" }, groups.flatMap(g => [el("h2", "folder-h", isAssistant(g.t) ? asstName(g.t) : g.t.name), h("ul", { class: "tpl-members" }, g.mine.map(x => h("li", { class: x.paused ? "paused" : false },
      h("span", null, h("b", null, x.name || first(x.text)), el("span", "muted", [inTeam(g.t), isAssistant(g.t) && x.to === "lead" ? "" : g.t.members.find(m => m.name === x.to)?.display ?? x.to, x.days, x.at].filter(Boolean).join(" · ") + inTopic(topics.get(`${x.team}/${x.to}/${x.topic}`))),
        x.error ? el("span", "muted", x.error) : null),  // why it won't run
      x.next ? el("span", "muted", "next run " + nextRun(x.next)) : null,
      x.paused ? el("span", "ptag", "paused") : null,
      h("button", { type: "button", class: "small", disabled: running.has(x.id) || !!x.error, "aria-label": `Run now: ${x.name || first(x.text)}`, onclick: guard(async e => {
        const b = e.currentTarget; b.disabled = true; running.add(x.id);
        try {
          const r = await api("/api/schedule-run", { id: x.id });
          const t = teamOf(r.team) ?? (r.team ? { id: r.team, name: r.team } : g.t);  // r.team: it may have moved since the list was drawn
          const to = isAssistant(t) && r.to === "lead" ? asstName(t) : r.to;
          toast(t, { name: r.to, answer: { text: r.started ? `Sent to ${to}` : `Queued for ${to}; couldn't start them` } });
        } finally { running.delete(x.id); b.disabled = false; await drawAutomations(); }  // what ran, or why not, may differ from the row
      }) }, "Run now"),
      h("button", { type: "button", class: "small", disabled: !teams.length, onclick: () => openAutomation(teams, x) }, "Edit"),
      h("button", { type: "button", class: "small", onclick: guard(async () => { await api("/api/schedule-pause", { id: x.id, paused: !x.paused }); await drawAutomations(); }) }, x.paused ? "Resume" : "Pause"),
      h("button", { type: "button", class: "small", "aria-label": `Remove automation: ${x.name || first(x.text)}`, onclick: guard(async () => { await api("/api/schedule-rm", { id: x.id }); await drawAutomations(); }) }, "Remove"))))]))
    : h("div", { class: "empty" }, el("p", "", "An automation is a message sent to a member at a set local time, while coteam runs."), h("button", { class: "primary", type: "button", disabled: !teams.length, onclick: () => openAutomation(teams) }, "New automation")));
}
const inTopic = t => t ? ` · in ${t.name}${t.closed ? " (archived)" : ""}` : "";
// The dialog keeps its text when Create fails; the member list follows the team.
// The name an automation gets from its prompt: the first line, markdown marks stripped, cut at a word boundary near 50 characters.
function autoName(text) {
  const t = first(text.trim()).replace(/!?\[([^\]]*)\]\([^)]*\)/g, "$1").replace(/^\s*(#+|>|[-*+]|\d+\.)\s+/, "").replace(/[*_`~#]/g, "").replace(/\s+/g, " ").trim();
  return t.length <= 50 ? t : t.slice(0, 50).replace(/\s+\S*$/, "") || t.slice(0, 50);
}
function openAutomation(teams, edit) {  // teams: the live ones; edit: an automation as /api/schedules serves it
  if (!autoBox) {
    autoBox = h("dialog", { class: "modal autodlg", "aria-labelledby": "auto-h" });
    autoBox.onclose = () => autoBox.replaceChildren();
    document.body.append(autoBox);
  }
  const text = h("textarea", { id: "auto-text", required: true, placeholder: "What the member should do" }), err = h("p", { class: "autoerr", role: "alert" });
  let typed = false;  // the human wrote a name: the prompt stops filling it
  const name = h("input", { class: "autoname", placeholder: "Automation name", "aria-label": "Automation name", oninput: () => { typed = true; relabel(); } });
  const tsel = h("select", { required: true }, teams.map(t => h("option", { value: t.id }, isAssistant(t) ? asstName(t) : t.name))), msel = h("select", { required: true }), at = h("input", { type: "time", value: "09:00", required: true });
  const kind = h("select", null, [["daily", "Daily"], ["mon-fri", "Weekdays (mon-fri)"], ["sat-sun", "Weekends (sat-sun)"], ["", "Custom"]].map(([v, l]) => h("option", { value: v }, l)));
  const days = h("input", { placeholder: "mon,wed or mon-fri", "aria-label": "Custom days", hidden: true });
  // Topic: none, one of the member's open ones (or the kept one, closed, missing or not), or a new one named after the automation.
  const tps = h("select", null), fresh = h("option", { value: "new" });
  const got = new Map(), latest = new Map();  // team id -> its /api/members; -> the only request for it whose answer counts
  let topic = edit?.topic ?? "";
  const newName = () => [...(name.value.trim() || autoName(text.value) || first(text.value.trim()))].slice(0, 80).join("");  // 80: the server's limit
  const relabel = () => { fresh.textContent = ["New label", newName()].filter(Boolean).join(": "); };
  const dropTopic = () => { if (topic !== "new") topic = ""; };  // another team's or member's chat
  const fillTopics = () => {
    const all = got.get(tsel.value), list = all?.find(m => m.name === msel.value)?.topics ?? [];
    const opts = list.filter(t => !t.closed || t.id === topic || t.id === edit?.topic).map(t => [t.id, t.closed ? `${t.name} (archived)` : t.name]);
    // not offered, or not loaded yet: it stays picked until the human picks another, so a Save can't quietly move it to All
    if (topic && topic !== "new" && !opts.some(([v]) => v === topic)) opts.unshift([topic, all ? "Missing label" : "Loading…"]);
    tps.replaceChildren(h("option", { value: "" }, "No label"), ...opts.map(([v, l]) => h("option", { value: v }, l)), fresh);
    tps.value = topic;
  };
  const loadTopics = () => {
    const id = tsel.value;
    fillTopics();
    if (!id || got.has(id)) return;
    const req = api("/api/members", undefined, id);
    latest.set(id, req);
    req.then(list => { if (latest.get(id) === req) { got.set(id, list); fillTopics(); } },
      e => { if (latest.get(id) === req && tsel.value === id) err.textContent = `Could not load labels: ${e.message}`; });
  };
  tps.onchange = () => { topic = tps.value; };
  text.oninput = () => { if (!typed) name.value = autoName(text.value); relabel(); };
  if (teamOf(team) && !teamOf(team).archived) tsel.value = team;
  if (edit) { tsel.value = edit.team; err.textContent = edit.error ?? ""; }  // a team that isn't live has no option: one must be picked
  let who = edit?.to;  // the member wanted: stays selected across team changes where the team has that name
  const fillMembers = () => {
    const list = teamOf(tsel.value)?.members ?? [];
    msel.replaceChildren(...list.map(m => h("option", { value: m.name }, m.display)));
    if (list.some(m => m.name === who)) msel.value = who;
    mlab.hidden = isAssistant(teamOf(tsel.value)) && list.length < 2;  // "To" already says who
  };
  tsel.onchange = () => { err.textContent = ""; fillMembers(); dropTopic(); loadTopics(); };  // the error was about the other team
  msel.onchange = () => { who = msel.value; dropTopic(); fillTopics(); };
  const lab = (t, c) => h("label", null, t, c), mlab = lab("Member", msel); fillMembers();
  if (edit) {
    text.value = edit.text; name.value = edit.name ?? ""; typed = name.value !== autoName(edit.text); at.value = edit.at; msel.value = edit.to;
    const known = ["daily", "mon-fri", "sat-sun"].includes(edit.days);
    kind.value = known ? edit.days : ""; days.value = known ? "" : edit.days; days.hidden = known;
  }
  relabel(); loadTopics();
  kind.onchange = () => { days.hidden = kind.value !== ""; if (!days.hidden) days.focus(); };
  const save = h("button", { class: "primary" }, edit ? "Save" : "Create");
  const form = h("form", { method: "dialog" },
    h("header", null, h("h2", { id: "auto-h" }, edit ? "Edit automation" : "Create automation"), h("button", { type: "button", class: "small", "aria-label": "Close", onclick: () => autoBox.close() }, "×")),
    h("div", { class: "autobody" },
      h("div", null, name, lab("Prompt", text), el("p", "muted", "Sent to the member as a message; skills and @members work like in the chat.")),
      h("div", { class: "autoside" }, lab("To", tsel), mlab, lab("Label", tps), lab("Schedule", [kind, days]), lab("Time", at))),
    err,
    h("footer", null, el("span", "muted", "Once saved, it runs at that time until paused or removed."),
      h("div", { class: "actions" }, h("button", { type: "button", onclick: () => autoBox.close() }, "Cancel"), save)));
  form.onsubmit = async ev => {
    ev.preventDefault();
    if (save.disabled) return;  // one is on its way: a second would make a second topic and automation
    save.disabled = true; err.textContent = "";
    try {
      const tm = tsel.value, body = { name: name.value, to: msel.value, at: at.value, days: kind.value || days.value, text: text.value, topic };
      if (topic === "new") {
        if (!text.value.trim()) throw new Error("empty message");  // the server would refuse it after the topic was made
        // shortcut: if the save then fails, the empty topic stays; it is picked here, so a retry uses it
        body.topic = (await api("/api/topic", { member: body.to, name: newName() }, tm)).id;
        if (topic === "new" && tsel.value === tm && msel.value === body.to) topic = body.topic;  // else the human has moved on
        got.delete(tm); latest.delete(tm); loadTopics();  // an answer asked for before the topic was made doesn't count
      }
      // the third argument is sent as `team`, the automation's own: another one picked on edit moves it
      await api(edit ? "/api/schedule-edit" : "/api/schedule-add", edit ? { id: edit.id, ...body } : body, tm);
      if (form.isConnected) autoBox.close();  // closed, or another one opened, meanwhile: that one is left alone
      await drawAutomations();
    } catch (e) {
      if (form.isConnected) err.textContent = e.message;
      else $("err").textContent = `Automation not saved: ${e.message}`;
    } finally { save.disabled = false; }
  };
  autoBox.replaceChildren(form);
  autoBox.showModal(); (edit ? text : name).focus();
}
