// ---------- members tab ----------
// Active rows come from the overview (live state), fired ones from /api/members. The filter is remembered in this browser.
const SHOW = "coteam.membershow";
let memShow = "active"; try { memShow = localStorage.getItem(SHOW) || "active"; } catch (e) {}
$("m-show").onchange = () => { memShow = $("m-show").value; try { localStorage.setItem(SHOW, memShow); } catch (e) {} const t = teamOf(team); if (t) drawMembersTab(t); };
function drawMembersTab(t) {
  const show = t.archived ? "all" : memShow;  // everyone is fired on an archived team; the saved choice stays as it is
  $("m-show").value = show; $("m-show").disabled = !!t.archived;
  const fired = show === "active" ? [] : members.filter(m => m.state === "fired").map(m => ({ ...m, role: first(m.role), fired: true }));
  const rows = [...(show === "fired" ? [] : t.members), ...fired];
  $("m-rows").replaceChildren(...rows.map(m => {
    const u = t.by_member[m.name];
    return h("tr", { class: m.fired ? "fired" : "" },
      h("td", null, h("b", null, avatar(m), m.display), permTag(m), el("div", "role", m.role)),
      h("td", null, badge(m)),
      h("td", null, m.fired ? el("span", "state", m.fired_at ? `fired ${time(m.fired_at)}` : "fired")
        : h("span", { class: "state" }, st(m.state), m.state === "failed" ? first(m.error.text) : headline(m.status || m.state, asOf(m.status, teamState(m.name, m.state, t.members), m.status_ts)), subs(m) && ` · ${subs(m)}`)),
      el("td", "num", String(u?.turns ?? 0)),
      h("td", { class: "num", title: u?.estimate ? ESTIMATE : null }, !u ? "" : m.cli !== "codex" ? usd(u.cost_usd, u.estimate) : u.cost_usd ? `${usd(u.cost_usd, u.estimate)} · ${tok(u.tokens_in + u.tokens_out)} tokens` : `${tok(u.tokens_in + u.tokens_out)} tokens`),
      el("td", "mono", m.branch || (m.fired && !m.repo ? "team folder" : "own worktree")),
      h("td", { class: "acts" }, h("a", { class: "btn small", href: `#/teams/${t.id}/chat/${m.name}` }, m.fired ? "History" : "Chat")));
  }), ...(rows.length ? [] : [h("tr", null, h("td", { colspan: 7, class: "muted" }, show === "fired" ? "No one has been fired." : "No members."))]));
}
// Newest PAGE items of a list plus a "Show more" footer. The shown count survives redraws (polls) and resets when `key` (team + filter) changes.
const PAGE = 50, shown = {};
function paged(id, key, items, draw, redraw, tag = "div") {
  if (shown[id]?.key !== key) shown[id] = { key, n: PAGE };
  const n = shown[id].n;
  const more = items.length > n && h("button", { class: "small", onclick: () => { shown[id].n += PAGE; redraw(); } }, `Show ${Math.min(PAGE, items.length - n)} more`);
  return [...items.slice(0, n).map(draw), ...(items.length > PAGE ? [h(tag, { class: "muted pager" }, `Showing ${Math.min(n, items.length)} of ${items.length}`, more)] : [])];
}
// ---------- files & links tab: what the team wrote or named in answers, and URLs from the chats (found and labelled by the server, never fetched), newest first ----------
let teamFiles = [], teamLinks = [];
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
const fileUrl = f => `/api/file?team=${encodeURIComponent(team)}&path=${encodeURIComponent(f.path)}`;
async function loadFiles() {
  const q = encodeURIComponent(team), [f, l] = await Promise.all([api(`/api/files?team=${q}`), api(`/api/links?team=${q}`)]);
  teamFiles = f; teamLinks = l; drawFiles();
}
$("f-who").onchange = $("f-kind").onchange = () => drawFiles();
function drawFiles() {
  const names = new Map((teamOf(team)?.members || []).map(m => [m.name, m.display])), prev = $("f-who").value, kind = $("f-kind").value;
  const all = [...teamFiles.map(f => ({ ...f, kind: "files" })), ...teamLinks.filter(l => /^https?:\/\//.test(l.url)).map(l => ({ ...l, kind: "links" }))]
    .filter(x => !kind || x.kind === kind).sort((a, b) => new Date(b.ts) - new Date(a.ts));
  const by = [...new Set(all.map(x => x.by))];
  $("f-who").replaceChildren(h("option", { value: "" }, "Everyone"), ...by.map(n => h("option", { value: n, selected: n === prev }, names.get(n) || n)));
  const who = $("f-who").value, items = all.filter(x => !who || x.by === who), url = fileUrl;  // re-read: a member with nothing of this kind is no longer an option
  $("f-list").replaceChildren(
    items.length ? [] : el("p", "muted", "Nothing yet. Files show up when a member writes them with an edit tool or names them in an answer; links when someone mentions one in a chat."),
    ...paged("files", team + "|" + who + "|" + kind, items, f => f.kind === "links" ? h("div", { class: "file" }, h("div", null,
      h("a", { class: "ext", href: f.url, target: "_blank", rel: "noopener" }, f.label),
      h("div", { class: "role" }, h("a", { class: "ext mono", href: f.url, target: "_blank", rel: "noopener" }, f.url)),
      el("div", "role", `${names.get(f.by) || f.by}, ${ago(f.ts)}`))) : h("div", { class: `file${f.exists ? "" : " gone"}` },
      f.exists && IMG.test(f.path)
        ? h("a", { href: url(f), target: "_blank", rel: "noopener", onclick: viewImage }, h("img", { src: url(f), alt: f.path.split("/").pop(), loading: "lazy" })) : null,
      h("div", null,
        f.exists ? h("a", { class: "mono", href: url(f), target: "_blank", rel: "noopener", onclick: IMG.test(f.path) ? viewImage : null }, f.path) : el("span", "mono", f.path),
        el("div", "role", `${names.get(f.by) || f.by}, ` + (f.exists ? `${f.size < 1024 ? f.size + " B" : f.size < 2 ** 20 ? Math.round(f.size / 1024) + " kB" : (f.size / 2 ** 20).toFixed(1) + " MB"}, ${ago(f.ts)}` : `missing, last seen ${ago(f.ts)}`)))), drawFiles));
}
function showHire(show) {
  $("hire-panel").hidden = !show; $("hire-toggle").setAttribute("aria-expanded", String(show));
  if (show) $("h-name").focus(); else $("hire").reset();
}
$("hire-toggle").onclick = () => showHire($("hire-panel").hidden);
$("hire-cancel").onclick = () => showHire(false);
$("hire").onsubmit = guard(async ev => {
  ev.preventDefault();
  const r = await api("/api/hire", { name: $("h-name").value, role: $("h-role").value, cli: $("h-cli").value, model: $("h-model").value, effort: $("h-effort").value, icon: $("h-icon").value.trim(), permanent: $("h-perm").checked, repo: $("h-repo").value, groups: $("h-groups").value });
  showHire(false);
  wantMember = r.note;  // hire answers with the new member's id
  location.hash = `#/teams/${team}/chat/${r.note}`;
  await loadMembers(); poll(loadOverview)();
});
function showModels() { $("models").replaceChildren(...options(modelList[$("h-cli").value] || [])); }
let effortList = { claude: [], codex: [] };
function showEfforts() { $("h-effort").replaceChildren(h("option", { value: "" }, "CLI default"), ...(effortList[$("h-cli").value] || []).map(x => h("option", { value: x }, x))); }
$("h-cli").onchange = () => { $("h-model").value = ""; showModels(); showEfforts(); };  // a Claude model makes no sense for Codex
$("hire").onreset = () => setTimeout(() => { showModels(); showEfforts(); });  // reset puts "Runs on" back to Claude
guard(async () => { modelList = await api("/api/models"); showModels(); effortList = await api("/api/efforts"); showEfforts(); })();

// ---------- activity tab ----------
async function loadJournal() {
  const { text } = await api("/api/journal");
  const lines = text.split("\n").filter(l => l.trim() && !l.startsWith("# ")).reverse();
  $("journal").replaceChildren(...(lines.length ? paged("journal", team, lines, l => el("li", "", l.replace(/^[-*] /, "")), loadJournal, "li")
    : [el("li", "muted", "The lead hasn't written anything yet.")]));
}
