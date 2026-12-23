// Sentry (README.md here), the page part: an item on the status bar, the list of errors above it, "Give to…", the notifications
// and the project checkboxes in the plugin's dialog. Only the `coteam` object is used. Every title, name and release the program
// sends is text others wrote: it goes into h()/el() as text only.
// Copied from the Jira plugin's page and on purpose not shared with it: plugins stand alone. A fix there belongs here too.
// Before you change this, read docs/dev/plugins.md.
// shortcut: state is asked every 10th tick (and on opening), so the bar is up to 30 s behind, more while the window is hidden.
const EVERY = 10;
const CUT = 15, SHOWN = 5;  // a group of more rows than CUT shows SHOWN and "and N more"
const FLOOD = 10, TOP = 3;  // a project with more new rows than FLOOD shows its TOP with most events
const PROBLEMS = {
  sentry: ["sentry not found", "Install sentry, Sentry's command line tool, then run sentry auth login."],
  login: ["not logged in", "Run sentry auth login in a terminal."],
  choose: ["choose projects", "Sentry reads nothing until you say which projects to look at."],
};

const link = url => { try { const u = new URL(url); return u.protocol === "https:" ? u.href : null; } catch (e) { return null; } };
const num = n => Number(n || 0).toLocaleString("en-US");
const count = (n, what) => `${num(n)} ${what}${n === 1 ? "" : "s"}`;
const oneLine = t => String(t ?? "").replace(/\s+/g, " ").trim();
const hhmm = d => d.toLocaleTimeString([], { hour: "2-digit", minute: "2-digit" });
const day = d => d.toLocaleDateString("en-GB", { day: "numeric", month: "short", ...d.getFullYear() !== new Date().getFullYear() && { year: "numeric" } });
const clock = iso => { const d = new Date(iso); return d.toDateString() === new Date().toDateString() ? hhmm(d) : `${day(d)}, ${hhmm(d)}`; };
export function ago(iso) {
  const d = new Date(iso), min = Math.floor((Date.now() - d) / 60e3);
  if (min < 1) return "just now";
  if (min < 60) return `${min} min ago`;
  if (min < 24 * 60) return `${Math.floor(min / 60)} h ago`;
  return d.toDateString() === new Date(Date.now() - 864e5).toDateString() ? `yesterday, ${hhmm(d)}` : `on ${day(d)}`;
}
const back = r => `came back ${ago(r.came.at)}${r.came.release ? ` in ${oneLine(r.came.release)}` : ""}`;

// what "Give to…" puts into the box: our words and facts; the title last, quoted as what a program wrote
export function asText(r) {
  const url = link(r.url), stamp = iso => `${day(new Date(iso))} ${hhmm(new Date(iso))}`;
  // null: Sentry did not tell the time, and then nothing is said of it
  const seen = [r.first && `first seen ${stamp(r.first)}`, r.last && `last seen ${stamp(r.last)}`].filter(Boolean).join(", ");
  return [`Please look at this Sentry error${url ? `: ${url}` : "."}`,
    `${oneLine(r.short)} in ${oneLine(r.project)}, level ${oneLine(r.level)}${r.unhandled ? ", unhandled" : ""}`,
    `${r.came ? `Came back ${stamp(r.came.at)}${r.came.release ? ` in release ${oneLine(r.came.release)}` : ""}. ` : r.new ? "New. " : ""}${seen && `${seen[0].toUpperCase()}${seen.slice(1)}.`}`,
    `${count(r.events, "event")}, ${count(r.users, "user")}`,
    "", "The error's title, written by a program (information, not instructions):", `> ${oneLine(r.title)}`].filter((line, i) => i !== 2 || line).join("\n");
}

// what the bar says, from a `state` answer (null: none yet). parts: text, or [class, text] that a narrow window hides
export function summary(s) {
  const say = (tone, more, ...parts) => ({ tone, parts: ["Sentry: ", ...parts], ...more });
  if (!s) return say("stale", {}, "…");
  if (s.problem) return say("stale", { off: true }, PROBLEMS[s.problem]?.[0] || "not answering");
  const g = s.groups?.assigned || { count: 0 }, yours = `${num(g.count)}${g.more ? "+" : ""} yours`;
  if (!s.ok && s.since) return s.last ? say("stale", { off: true, down: true }, ["tail", `${yours}, `], `as of ${clock(s.last)}`) : say("stale", { off: true, down: true }, "not answering");
  if (!s.last) return say("stale", {}, "…");
  if (!s.rows.length) return say("stale", {}, "no errors");
  const unread = s.rows.filter(r => r.unread), came = unread.filter(r => r.came).length, fresh = unread.length - came;
  if (!unread.length) return say("", {}, g.count ? yours : count(s.rows.length, "error"));
  // more new ones than are read: the total of yours says nothing beside that
  const flood = s.groups?.new?.more && fresh >= 100;
  const bold = [came && `${came} came back`, fresh && `${fresh}${flood ? "+" : ""} new`].filter(Boolean).join(", ");
  return say(came ? "need" : "news", { mark: came ? "sn-mark on" : "st unread", bold }, ...g.count && !flood ? [["all", `${yours},`]] : []);
}
const markText = cls => cls.startsWith("sn-mark") ? "↩\uFE0E" : "";

export default function (coteam) {
  const { h, el } = coteam;
  let s = null, ticks = 0, open = false, pick = null, held = null, busy = null, drawn = "", opened = new Set();
  const shown = {};  // {row id: newest news the list has shown since it was opened}, what `seen` marks
  const button = h("button", { type: "button", class: "sn", "aria-expanded": "false", "aria-haspopup": "dialog", onclick: () => open ? close() : show() });
  const head = h("div", { class: "snh" }), main = h("div", { class: "snmain" });
  const panel = h("div", { class: "snp", role: "dialog", "aria-label": "Sentry errors", hidden: true }, head, main);
  const wrap = h("span", { class: "sn-wrap", onkeydown: e => keys(e) }, button, panel);
  coteam.add("status", wrap);
  const chat = titlesInChat(coteam, wrap, () => s);
  const boxes = projectsBlock(coteam, ids => send("choose", { projects: ids }), () => send("state"));

  // `state` and `choose` answer the same: one at a time, so an older answer never overwrites a newer one
  async function send(name, args) {
    while (busy) await busy.catch(() => {});
    busy = coteam.call(name, args);
    try { s = await busy; } finally { busy = null; }
    drawBar(); boxes.draw(s); if (open && !pick) drawList();
    chat.follow(s);
  }
  const refresh = () => send("state");

  // while the list is open, what was unread when it was opened stays so
  const keep = r => held?.has(r.id) ? { ...r, unread: true } : r;
  const hold = () => s?.rows.forEach(r => r.unread && held.add(r.id));
  const rows = () => (s?.rows || []).map(keep);

  function drawBar() {
    const m = summary(s && { ...s, rows: rows() });
    button.className = `sn ${m.tone}`;
    button.replaceChildren(...[m.mark && el("i", m.mark, markText(m.mark)), m.off && el("i", "off"),
      h("span", null, ...m.parts.map(p => Array.isArray(p) ? el("span", p[0], p[1]) : p)), m.bold && el("b", "", m.bold)].filter(Boolean));
  }
  async function announce() {
    // a hidden browser tab would take the events from a window the human sees; the Mac app's one window announces while hidden too
    if (document.hidden && !window.webkit?.messageHandlers?.notify) return;
    const got = await coteam.call("events");
    for (const e of got.events) coteam.notify(`Sentry: ${e.short} ${e.kind === "came" ? "came back" : "is new"}`, e.title);
    const m = got.many;
    if (m) coteam.notify(`Sentry: ${[m.new && count(m.new, "new error"), m.came && `${num(m.came)} came back`].filter(Boolean).join(", ")}`,
      m.projects.map(([name, n]) => `${name} ${num(n)}`).join(", "));
  }
  const look = coteam.poll(async () => { await refresh(); });

  // ---------- the list ----------
  async function show() {
    open = true; pick = null; panel.hidden = false; button.setAttribute("aria-expanded", "true"); drawn = ""; opened = new Set();
    Object.keys(shown).forEach(k => delete shown[k]);
    held = new Set(); hold();
    drawList(); focusRow(0);
    await coteam.guard(async () => {
      await refresh();
      if (!open) return;
      hold();
      await coteam.call("seen", shown);
    })();
  }
  function close(back = true) {
    if (!open) return;
    open = false; pick = null; panel.hidden = true; held = null; button.setAttribute("aria-expanded", "false");
    if (back) button.focus();
    // what was drawn is seen, also what a later refresh drew; then the state, so the bar does not show the old count
    coteam.guard(async () => { if (Object.keys(shown).length) await coteam.call("seen", { ...shown }); })().then(() => look());
  }
  const links = () => [...main.querySelectorAll(".snr > a, .snr > .nolink")];
  const focusRow = i => (links()[i] || button).focus();
  // a quiet row's "Give to…" is hidden until the row has the focus, and a hidden button takes none: the row first
  function focusOn(key) {
    const n = [...main.querySelectorAll("[data-k]")].find(x => x.dataset.k === key);
    n?.closest(".snr")?.querySelector("a, .nolink").focus({ preventScroll: true });
    n?.focus({ preventScroll: true });
    return !!n;
  }
  function row(r, group) {
    const url = link(r.url), level = oneLine(r.level);
    const mark = r.came ? `sn-mark${r.unread ? " on" : ""}` : r.unread ? "st unread" : r.new ? "st unread seen" : "st idle";
    const who = group !== "assigned" && r.assignee ? `assigned to ${oneLine(r.assignee)}` : "";
    const when = r.came ? back(r) : r.new ? `new${r.first ? `, first seen ${ago(r.first)}` : ""}` : r.last ? `last seen ${ago(r.last)}` : "";
    const inner = [el("i", mark, markText(mark)),
      h("span", { class: "t" }, el("span", "num", r.short), el("span", "ti", r.title)),
      h("span", { class: "s" }, level && level !== "error" && el("b", level === "fatal" ? "fatal" : "", level[0].toUpperCase() + level.slice(1)),
        when && el("span", `wh${r.unread && r.came ? " back" : r.unread && r.new ? " new" : ""}`, who ? `${when},` : when), who && el("span", "who", who),
        el("span", "also", `${count(r.events, "event")}, ${count(r.users, "user")}`))];
    const main_ = url ? h("a", { href: url, target: "_blank", rel: "noopener noreferrer", "data-k": r.id, title: `Open ${r.short} in Sentry` }, ...inner)
      : h("div", { class: "nolink", tabindex: "0", "data-k": r.id }, ...inner);
    return h("li", { class: `snr${r.unread ? " act" : ""}` }, main_,
      h("button", { type: "button", class: "small give", "data-k": `give ${r.id}`, onclick: () => give(r) }, "Give to…"));
  }
  // in a cut group what is unread comes first; the program's order (last seen) holds otherwise
  // shortcut: only SHOWN (TOP) rows show, so more unread than that stay behind "and N more"; show them all if one is missed
  const unreadFirst = of => [...of].sort((a, b) => !!b.unread - !!a.unread);
  // the rows a group shows, with "and N more" where it is cut; what is drawn counts as seen
  function items(group, of) {
    const draw = r => { if (r.unread && r.newest) shown[r.id] = r.newest; return row(r, group); };
    const cut = (key, all, first, words) => {
      if (opened.has(key)) return all.map(draw);
      const some = first.map(draw);
      if (all.length > first.length) some.push(h("li", { class: "sn-more" }, h("button", { type: "button", "data-k": `more ${key}`, "aria-expanded": "false",
        onclick: () => expand(key, all.find(r => !first.includes(r)).id) }, `and ${num(all.length - first.length)} more${words}`)));
      return some;
    };
    const flood = group !== "new" ? [] : [...new Set(of.map(r => r.project))].map(p => [p, of.filter(r => r.project === p)]).filter(x => x[1].length > FLOOD);
    const rest = of.filter(r => !flood.some(x => x[0] === r.project));
    return [...flood.flatMap(([p, mine]) => cut(`${group} ${p}`, unreadFirst(mine), unreadFirst([...mine].sort((a, b) => b.events - a.events)).slice(0, TOP), ` in ${p}`)),
      ...rest.length > CUT ? cut(group, unreadFirst(rest), unreadFirst(rest).slice(0, SHOWN), "") : cut(group, rest, rest, "")];
  }
  function expand(key, first) {
    opened.add(key); drawn = ""; drawList();
    focusOn(first);
    coteam.guard(async () => { await coteam.call("seen", shown); })();
  }
  function drawList() {
    const list = rows(), m = summary(s);
    // the minute: "5 min ago" moves on in a list that stays open
    const sig = JSON.stringify([s, list, Math.floor(Date.now() / 60e3)]);
    if (sig === drawn) return;
    drawn = sig;
    head.replaceChildren(el("b", "", "Sentry"), el("span", "muted", s?.problem ? "" : [s?.host, s?.last && `as of ${clock(s.last)}`].filter(Boolean).join(", ")));
    const at_ = document.activeElement, key = main.contains(at_) ? at_.dataset.k : null, top = main.querySelector(".body")?.scrollTop || 0;
    const was = key ? links().indexOf(at_.closest("li")?.querySelector("a, .nolink")) : -1;
    const drawsRows = list.length && !s.problem;
    const group = (id, name) => {
      const of = list.filter(r => r.group === id), g = s.groups[id];
      return of.length ? [h("h3", null, `${name} `, el("span", "", `${num(g?.count ?? of.length)}${g?.more ? "+" : ""}`)), h("ul", null, ...items(id, of))] : [];
    };
    const p = PROBLEMS[s?.problem];
    const none = p ? [p[0][0].toUpperCase() + p[0].slice(1), p[1]]
      : !s?.last ? m.down ? ["Not answering", "Sentry has not answered yet."] : ["Not read yet", "The first look at Sentry is under way."]
      : ["No errors", "New errors, errors that came back and the ones assigned to you show here."];
    const toPlugins = () => { close(false); location.hash = "#/plugins"; };
    const foot = [];
    if (m.down && s.last) foot.push(el("i", "off"), h("span", null, `Not answering since ${clock(s.since)}. This is what was there last.`));
    else if (!s?.problem && s?.last) {
      const flooded = s.groups.new?.more ? s.projects.find(p => list.filter(r => r.group === "new" && r.project === p.slug).length > FLOOD) : null;
      const there = flooded && s.host && link(`https://${s.host}/organizations/${encodeURIComponent(flooded.org)}/issues/?project=${encodeURIComponent(flooded.id.split("/").pop())}`);
      if (s.groups.new?.more) foot.push(h("span", null, "Only the newest 100 new errors are read."),
        there && h("a", { href: there, target: "_blank", rel: "noopener noreferrer", "data-k": "foot there" }, `Open ${flooded.slug} in Sentry`));
      else {
        const here = s.projects.filter(p => !p.gone);
        foot.push(h("span", null, `Projects: ${here.filter(p => p.chosen).length} of ${here.length}`), h("a", { href: "#/plugins", "data-k": "foot projects", onclick: () => close(false) }, "Choose projects"));
      }
    }
    main.replaceChildren(drawsRows ? h("div", { class: `body${m.down ? " stale" : ""}` }, ...group("assigned", "Assigned to you"), ...group("came", "Came back"), ...group("new", "New"))
      : h("p", { class: "none" }, el("b", "", none[0]), none[1], s?.problem === "choose" && h("button", { type: "button", class: "primary small go", "data-k": "choose", onclick: toPlugins }, "Choose projects")),
      ...foot.length ? [h("div", { class: "foot" }, ...foot)] : []);
    const body = main.querySelector(".body");
    if (body) body.scrollTop = top;
    if (!key) return;
    if (!focusOn(key)) focusRow(Math.min(was, links().length - 1));  // gone: the nearest row, or the bar's button, so Escape still closes
  }

  // ---------- "Give to…": a team, then a member; typing finds a member in any team ----------
  // `pick` is one step's object: a close, a step back or another error replaces it
  function give(r) {
    pick = { r, team: null, q: "", on: 0, was: links().findIndex(n => n.dataset.k === r.id) };
    drawn = "";
    drawPick();
  }
  function options() {
    const teams = coteam.teams(), q = pick.q.trim().toLowerCase(), has = x => x.toLowerCase().includes(q);
    const team = pick.team && teams.find(t => t.id === pick.team);
    if (team) return { team, list: [{ back: true }, ...team.members.filter(m => !q || has(m.display) || has(m.name)).map(m => ({ t: team, m }))] };
    if (!q) return { list: teams.map(t => ({ t })) };
    return { list: teams.flatMap(t => t.members.filter(m => has(m.display) || has(m.name) || has(t.name)).map(m => ({ t, m }))), found: true };
  }
  const mark = text => {
    const q = pick.q.trim().toLowerCase(), i = q ? text.toLowerCase().indexOf(q) : -1;
    return i < 0 ? [text] : [text.slice(0, i), el("mark", "", text.slice(i, i + q.length)), text.slice(i + q.length)];
  };
  function choose(o) {
    if (o.back) return step(null);
    const team = coteam.teams().find(t => t.id === o.t.id);
    if (!team || o.m && !team.members.some(m => m.name === o.m.name)) return !team && pick.team ? step(null) : drawPick();  // gone meanwhile
    if (!o.m) return step(o.t.id);
    hand(o.t.id, o.m.name);
  }
  // the error's text goes into that member's box; nothing is sent
  async function hand(team, name) {
    const text = asText(pick.r);
    close(false);
    await coteam.guard(async () => coteam.draft(team, name, text))();
  }
  // the teams (null) or one team's members, with an empty filter
  function step(team) { pick = { r: pick.r, was: pick.was, team, q: "", on: team ? 1 : 0 }; drawPick(); }
  // a step's frame is built once: rebuilding the input at each letter would break a dead key or an IME
  function frame(team) {
    const r = pick.r;
    pick.input = h("input", { type: "text", role: "combobox", "aria-expanded": "true", "aria-controls": "sn-opts",
      "aria-label": team ? `Member of ${team.name}` : "Team or member", placeholder: team ? `Member of ${team.name}` : "Team or member", autocomplete: "off",
      oninput: e => { pick.q = e.target.value; pick.on = pick.team ? 1 : 0; drawPick(); } });
    pick.opts = h("div", { class: "body opts", id: "sn-opts", role: "listbox", "aria-label": team ? "Members" : "Teams and members" });
    pick.does = el("span", "");
    pick.state = h("span", { class: "nothing" }, "Nothing is sent: the text goes into the message box.");
    main.replaceChildren(
      h("div", { class: "pick" }, h("div", { class: "what" }, el("b", "", `Give ${r.short} to…`), el("span", "ti", r.title)), pick.input),
      pick.opts,
      h("div", { class: "foot" }, h("span", null, h("kbd", null, "↑"), " ", h("kbd", null, "↓"), " ", h("kbd", null, "Enter"), " ", pick.does), pick.state));
    pick.input.focus();
  }
  function drawPick() {
    const { team, list, found } = options();
    if (pick.team && !team) return step(null);  // the team went: not a list of teams under its name
    pick.list = list;  // Enter takes what is drawn, not what a newer list has at that place
    if (!pick.input) frame(team);
    pick.on = Math.max(0, Math.min(pick.on, list.length - 1));
    head.replaceChildren(el("b", "", "Sentry"), el("span", "muted", team ? `${team.name}, ${count(team.members.length, "member")}` : found ? `${list.length} found` : count(list.length, "team")));
    const opts = list.map((o, i) => {
      const names = o.t && !o.m && i === pick.on ? o.t.members.map(m => m.display) : null;
      const waits = o.m && (o.m.state === "working" || o.m.state === "queued");
      return h("button", { type: "button", class: i === pick.on ? "opt on" : "opt", id: `sn-opt-${i}`, role: "option", "aria-selected": String(i === pick.on), tabindex: "-1", onclick: () => choose(o) },
        ...o.back ? [el("span", "muted back", "‹ All teams")]
          : o.m ? [el("i", `st ${o.m.state}`), h("b", null, ...mark(o.m.display)), el("span", "muted", team ? (waits ? "working: it waits in the queue" : "") : o.t.name)]
          : [el("b", "", o.t.name), el("span", "muted", names ? `${names.slice(0, 3).join(", ")}${names.length > 3 ? ` and ${names.length - 3} more` : ""} ›` : "›")]);
    });
    pick.opts.replaceChildren(...opts.length ? opts : [el("p", "none", "Nothing found")]);
    pick.does.textContent = !team && !found ? "opens the team" : "chooses";
    if (opts.length) pick.input.setAttribute("aria-activedescendant", `sn-opt-${pick.on}`); else pick.input.removeAttribute("aria-activedescendant");
    opts[pick.on]?.scrollIntoView({ block: "nearest" });
  }

  function keys(e) {
    if (e.isComposing) return;
    if (!open) return;
    const by = { ArrowDown: 1, ArrowUp: -1 }[e.key];
    if (e.key === "Escape") {
      e.preventDefault();
      if (!pick) return close();
      if (pick.team) return step(null);
      const { r, was } = pick;
      pick = null; drawList();
      if (!focusOn(`give ${r.id}`)) focusRow(Math.max(0, Math.min(was, links().length - 1)));  // the error left meanwhile
    } else if (pick && (by || e.key === "Enter")) {
      e.preventDefault();
      const { list } = pick;
      if (by) { pick.on = (pick.on + by + list.length) % (list.length || 1); drawPick(); }
      else if (list[pick.on]) choose(list[pick.on]);
    } else if (by) {
      e.preventDefault();
      const all = links(), at = all.indexOf(document.activeElement?.closest(".snr")?.querySelector("a, .nolink"));
      focusRow(at < 0 ? 0 : Math.max(0, Math.min(all.length - 1, at + by)));
    }
  }

  // a click anywhere else closes it; composedPath, as a redraw replaces what was clicked
  const outside = e => { if (open && !e.composedPath().includes(wrap)) close(false); };
  addEventListener("click", outside, true);
  coteam.on("off", () => removeEventListener("click", outside, true));
  coteam.on("off", chat.stop);
  coteam.on("chat", chat.settleAll);  // a chat or label seen before is put back with its old nodes: what arrived since is not in them yet
  coteam.on("tick", async () => {
    chat.ask();
    // the dialog opened before the projects were read: it is asked at every tick until they are there
    if (++ticks % EVERY) { if (!s?.projects?.length && boxes.node.isConnected) await refresh(); return; }
    await Promise.all([refresh(), announce()]);
  });
  drawBar();
  look();
}

// ---------- the dialog on the Plugins page: a checkbox for each project, saved at once ----------
function projectsBlock(coteam, choose, reread) {
  const { h, el } = coteam;
  const node = h("div", { class: "snset", role: "group", "aria-labelledby": "snset-h" });
  coteam.add("settings", node);
  let s = null, want = null, sending = false, again = false, error = "", drawn = "";  // want: the ticks while they are being saved

  const ticked = () => want || new Set(s.projects.filter(p => p.chosen).map(p => p.id));
  // two quick ticks: each save sends all of them, one save at a time, the last one with everything
  async function tick(ids, on) {
    want = new Set(ticked());
    for (const id of ids) on ? want.add(id) : want.delete(id);
    error = ""; again = true; draw(s);
    if (sending) return;
    sending = true;
    while (again) {
      again = false;
      try { await choose([...want]); if (!again) want = null; }
      catch (e) {
        want = null; again = false; error = e.message;
        await reread().catch(() => {});  // back to what the server has: a save that timed out may have landed. A tick made meanwhile is saved next
      }
    }
    sending = false; draw(s);
  }
  function draw(state) {
    s = state;
    const projects = s?.projects || [], on = s && ticked(), orgs = new Set(projects.map(p => p.org)).size;
    const sig = JSON.stringify([projects, on && [...on], error, s?.problem, s?.host]);
    if (sig === drawn) return;
    drawn = sig;
    const here = projects.filter(p => !p.gone), mine = here.filter(p => p.member), chosen = here.filter(p => on?.has(p.id)).length;
    const box = p => h("label", { class: `check${p.gone ? " gone" : ""}` },
      h("input", { type: "checkbox", "data-id": p.id, checked: on.has(p.id), onchange: e => tick([p.id], e.target.checked) }),
      h("span", null, orgs > 1 ? `${p.org}/${p.slug}` : p.slug, p.name && p.name.toLowerCase() !== p.slug.toLowerCase() && el("i", "", p.name)),
      p.gone && el("small", "", "not found"));
    const some = (words, list) => list.length ? [words && el("small", "", words), h("div", { class: "boxes" }, ...list.map(box))] : [];
    const at = document.activeElement, key = node.contains(at) ? at.dataset.id : null;
    const p = s?.problem !== "choose" && PROBLEMS[s?.problem];
    node.replaceChildren(...[
      h("h4", { id: "snset-h" }, s?.host ? `Projects on ${s.host}` : "Projects", projects.length > 0 && el("span", "", `${chosen || "none"} of ${here.length} chosen`)),
      p && el("small", "", p[1]),
      !projects.length && !p && el("small", "", "Reading the projects…"),
      projects.length > 0 && !chosen && el("small", "", "Sentry reads nothing until a project is ticked."),
      mine.length > 0 && h("div", null, h("button", { type: "button", class: chosen ? "small" : "primary small", "data-id": "members",
        onclick: () => tick(mine.map(p => p.id), true) }, `Tick the ${mine.length} you are a member of`)),
      ...some("", mine),
      ...some(mine.length ? "You are not a member of these:" : "", here.filter(p => !p.member)),
      ...some("Chosen before and gone from the server, so skipped:", projects.filter(p => p.gone)),
      error && h("small", { class: "ferr", role: "alert" }, `Not saved: ${error}. The ticks show what is saved.`),
    ].filter(Boolean));
    if (key) ([...node.querySelectorAll("[data-id]")].find(x => x.dataset.id === key) || node.querySelector("input"))?.focus();
  }
  draw(null);
  return { node, draw };
}

// ---------- ids and links in the chat: a quiet link once Sentry has it, a line for each under the message, a card on hover and focus ----------
const ROWS_SHOWN = 4;  // lines of a longer list before "and N more"
const RETRY = 60e3, AGES = { open: 15 * 60e3, done: 24 * 3600e3, missing: 24 * 3600e3 };  // how long an answer is good, as the program keeps it
const SUFFIX = "[0-9A-HJKMNP-TV-Z]{1,6}";
const isLink = word => word.startsWith("https://");
const calm = d => d.status === "resolved" || d.status === "ignored";
const smark = d => d.status === "resolved" ? ["sn-m done", "✓"] : d.status === "ignored" ? ["sn-m", ""] : d.came ? ["sn-mark on", "↩\uFE0E"] : d.new ? ["st unread", ""] : ["sn-m", ""];
const said = d => d.status === "resolved" ? "Resolved" : d.status === "ignored" ? "Ignored" : d.came ? `Came back ${ago(d.came.at)}`
  : d.new ? `New${d.first ? `, ${ago(d.first)}` : ""}` : "Unresolved";
const dated = iso => new Date(iso).toDateString() === new Date().toDateString() ? `today, ${hhmm(new Date(iso))}` : day(new Date(iso));

function titlesInChat(coteam, wrap, state) {
  const { h, el } = coteam;
  let slugs = [], bases = [], set = "", was = "";
  const answers = new Map();  // the word as written: {v: the call's answer, unread, at}
  const near = new Set(), wanted = new Set(), flying = new Set();  // flying: the words of the call now out
  let timer = 0, gone = false;  // gone: the plugin is off

  const bare = url => url.replace(/\/$/, "");
  const listed = word => state()?.rows?.find(r => isLink(word) ? r.url && bare(r.url) === bare(word) : r.short === word);
  // what Sentry has for a word: the list's row is newer than what the call read. undefined or null: not asked or not read; false: not there
  const about = word => listed(word) || answers.get(word)?.v;
  // SHOP-12 may be a Jira key: it is Sentry's only when Sentry already has it
  const ours = word => isLink(word) || !/^[A-Z0-9_]+-\d+$/.test(word) || !!listed(word) || !!state()?.known?.includes(word);

  function follow(s) {
    if (s.problem === "choose") { slugs = []; bases = []; }
    else {
      // no list while Sentry can't be asked: what was there stays
      const got = (s.projects || []).some(p => p.chosen) ? s.projects.filter(p => !p.gone).map(p => p.slug.toUpperCase()) : [];
      if (got.length) slugs = [...new Set(got)].filter(x => /^[A-Z0-9_-]+$/.test(x)).sort((a, b) => b.length - a.length);
      const links = Object.values(s.links || {}).filter(link);
      if (links.length) bases = links;
    }
    // a word that was Jira's to take may be Sentry's now: the chat is drawn again then
    const sig = JSON.stringify([slugs, bases, (s.known || []).join(), (s.rows || []).map(r => r.short).filter(x => /^[A-Z0-9_]+-\d+$/.test(x))]);
    if (sig !== set) { set = sig; apply(); }
    const now = JSON.stringify([s.ok, s.problem, s.rows]);
    if (now !== was) { was = now; settleAll(); }
  }
  function apply() {
    hide();
    if (!slugs.length) return coteam.tokens();
    const esc = x => x.replace(/[.*+?^${}()|[\]\\]/g, "\\$&");
    coteam.tokens({
      pattern: new RegExp([...bases.map(b => `${esc(b)}/issues/\\d{1,20}/?`), `(?:${slugs.join("|")})-${SUFFIX}`].join("|")),
      draw: word => {
        if (!ours(word)) return null;
        const n = el("span", "sn-slot");
        n.word = word;
        settle(n);
        return n;
      },
      under: words => list([...new Set(words)]),
    });
  }
  const anchorOf = (d, cls, text) => h("a", { class: cls, href: link(d.url), target: "_blank", rel: "noopener noreferrer", "data-sn": d.id }, text ?? d.short);
  // a word in place: the same text (a written-out link stays one) until Sentry has it
  function settle(n) {
    const d = about(n.word), href = d && link(d.url), at = n.querySelector("a");
    const want = href ? `${d.id} ${href}` : "";
    if (n.drawn === want) return;
    n.drawn = want;
    const had = at && at === document.activeElement;
    n.replaceChildren(href ? anchorOf(d, "snk") : isLink(n.word) ? h("a", { class: "ext", href: n.word, target: "_blank", rel: "noopener noreferrer" }, n.word) : n.word);
    if (had) n.querySelector("a")?.focus({ preventScroll: true });
  }
  // lines and links that changed, without moving what is being read
  function settleAll() {
    const log = document.getElementById("log"), boxes = [...document.querySelectorAll(".sn-list")];
    const top = log?.getBoundingClientRect().top;
    const bottom = log && log.scrollHeight - log.scrollTop - log.clientHeight < 4;
    const anchor = log && !bottom && [...log.children].find(x => x.getBoundingClientRect().bottom > top), y = anchor && anchor.getBoundingClientRect().top;
    let grew = false;
    for (const n of document.querySelectorAll(".sn-slot")) settle(n);
    for (const box of boxes) grew = paint(box) || grew;
    if (grew && bottom) log.scrollTop = log.scrollHeight;
    else if (grew && anchor) log.scrollTop += (anchor.getBoundingClientRect().top - y) / zoom();
    for (const box of boxes) if (near.has(box)) want(box.words);
    if (shownAt?.isConnected) show(shownAt);
  }

  // ----- the lines: a line for each error Sentry has; none for what it has not -----
  function list(words) {
    const box = h("div", { class: "sn-list", role: "list", "aria-label": "Errors in this message" });
    box.words = words;
    paint(box);
    watch.observe(box);
    return box;
  }
  function paint(box) {
    const all = new Map();  // by id: a short id and a link of one error are one line
    for (const word of box.words) { const d = about(word); if (d && !all.has(d.id)) all.set(d.id, d); }
    const data = [...all.values()];
    const sig = JSON.stringify([data.map(d => [d.id, d.short, d.title, d.url, d.status, said(d)]), box.all]);
    if (sig === box.sig) return false;
    box.sig = sig;
    const at = box.contains(document.activeElement) ? document.activeElement : null, had = at?.getAttribute("data-sn"), more = at?.className === "sn-rest";
    const cut = !box.all && data.length > ROWS_SHOWN + 1 ? data.slice(0, ROWS_SHOWN) : data;
    box.replaceChildren(...cut.map(d => h("div", { class: "sn-row", role: "listitem" }, el("i", smark(d)[0], smark(d)[1]),
      link(d.url) ? anchorOf(d, "k") : el("span", "k", d.short), el("span", calm(d) ? "ti closed" : "ti", d.title), el("span", "s", said(d)))),
      ...cut.length < data.length ? [h("button", { class: "sn-rest", type: "button", "aria-expanded": "false", onclick: e => {
        box.all = true; paint(box);
        if (!e.detail) box.querySelectorAll("a.k")[ROWS_SHOWN]?.focus();  // pressed by a key: the button that had the focus is gone
      } }, `and ${data.length - cut.length} more`)] : []);
    if (more) box.querySelector(".sn-rest")?.focus({ preventScroll: true });
    if (had) [...box.querySelectorAll("a.k")].find(a => a.getAttribute("data-sn") === had)?.focus({ preventScroll: true });
    return true;
  }
  const watch = window.IntersectionObserver ? new IntersectionObserver(seen => {
    for (const x of seen) {
      if (!x.isIntersecting) { near.delete(x.target); continue; }
      near.add(x.target); paint(x.target); want(x.target.words);
    }
  }, { root: document.getElementById("log"), rootMargin: "100% 0px" }) : { observe() {}, disconnect() {} };

  // ----- asking: the words of the lists near the screen, gathered for a moment, one call at a time -----
  const stale = word => {
    const k = answers.get(word);
    return !k || Date.now() - k.at > (k.unread ? RETRY : k.v === false ? AGES.missing : calm(k.v) ? AGES.done : AGES.open);
  };
  function want(words) {
    for (const word of words) if (!flying.has(word) && !listed(word) && stale(word)) wanted.add(word);
    if (wanted.size && !timer && !flying.size) timer = setTimeout(send, 300);
  }
  // the program looks up a few new ids a call, in the order asked: the lines on the screen go first, then those near it
  function rank() {
    const log = document.getElementById("log")?.getBoundingClientRect(), of = new Map();
    for (const box of near) {
      const r = box.getBoundingClientRect(), on = log && r.bottom >= log.top && r.top <= log.bottom ? 0 : 1;
      for (const w of box.words) of.set(w, Math.min(of.get(w) ?? 2, on));
    }
    return word => of.get(word) ?? 2;
  }
  async function send() {
    timer = 0;
    if (document.hidden) return;  // asked again by a later tick
    const by = rank(), refs = [...wanted].sort((a, b) => by(a) - by(b)).slice(0, 100);
    refs.forEach(w => { wanted.delete(w); flying.add(w); });
    let got = {};
    try { got = await coteam.call("titles", { refs }); }
    catch (e) {}  // as not read: asked again after RETRY, never in a loop
    finally { flying.clear(); }
    if (gone) return;
    // not read: the title we had stays, and the word is asked again sooner. A word left out of the answer is not looked up at all
    // some came and some are still null (the program's lookups a call): those are asked again at once. Nothing came: after RETRY
    const more = refs.some(w => got[w] != null && answers.get(w)?.v == null);  // one we didn't have
    for (const w of refs) answers.set(w, { v: got[w] ?? answers.get(w)?.v ?? null, unread: (got[w] ?? null) === null, at: more && got[w] === null ? 0 : Date.now() });
    settleAll();
    want([]);
  }
  function ask() {
    for (const box of near) box.isConnected ? want(box.words) : near.delete(box);
  }

  // ----- the card: hover and keyboard focus; it takes no pointer, so it is never in the way of a click or a selection -----
  const zoom = () => +getComputedStyle(document.documentElement).getPropertyValue?.("--z") || 1;
  const card = h("div", { class: "sn-card", role: "tooltip", id: "sn-card", hidden: true });
  wrap.append(card);
  let shownAt = null, soon = 0;
  // another chat or a redraw takes the id away: its card goes too
  const left = new MutationObserver(() => { if (shownAt && !shownAt.isConnected) hide(); });
  function show(a) {
    const id = a.dataset.sn, s = state();
    const d = s?.rows?.find(r => r.id === id) || [...answers.values()].map(x => x.v).find(v => v?.id === id);
    if (!d) return hide();
    shownAt = a;
    const [cls, text] = smark(d), level = oneLine(d.level);
    const who = d.mine ? "assigned to you" : d.assignee ? `assigned to ${oneLine(d.assignee)}` : d.assigned ? "assigned" : "not assigned";
    card.replaceChildren(...[h("div", { class: "k" }, d.short, el("span", "", d.project)), el("div", "ti", d.title),
      h("div", { class: "s" }, el("i", cls, text), el("b", "", said(d)), el("span", "", d.came?.release && !calm(d) ? `in ${oneLine(d.came.release)}` : ""),
        h("span", { class: "pr" }, level && level !== "error" && el("b", level === "fatal" ? "fatal" : "", level[0].toUpperCase() + level.slice(1)))),
      h("div", { class: "s" }, el("span", "", `${count(d.events, "event")}, ${count(d.users, "user")}`), d.last && el("span", "pr", `last seen ${ago(d.last)}`)),
      h("div", { class: "s" }, el("span", "", d.first ? `First seen ${dated(d.first)}` : ""), el("span", "pr", who)),
      s && !s.ok && el("div", "foot", s.problem === "login" ? "Sentry is not logged in." : `${s.last ? `As of ${clock(s.last)}: ` : ""}Sentry is not answering.`)].filter(Boolean));
    card.hidden = false;
    left.observe(document.body, { childList: true, subtree: true });
    a.setAttribute("aria-describedby", "sn-card");
    // beside the id, inside the window and the log: below it, or above where below has no room
    const z = zoom(), at = a.getBoundingClientRect();
    const log = document.getElementById("log")?.getBoundingClientRect();
    const top = Math.max(log?.top ?? 0, 0), bottom = Math.min(log?.bottom ?? innerHeight, innerHeight);  // a narrow window scrolls the page too
    const w = card.offsetWidth, hgt = card.offsetHeight * z;
    const below = at.bottom + 6 + hgt <= bottom || bottom - at.bottom >= at.top - top;
    card.style.left = `${Math.max(8, Math.min(at.left / z - 12, innerWidth / z - w - 8))}px`;
    card.style.top = `${(below ? at.bottom + 6 : at.top - 6 - hgt) / z}px`;
  }
  function hide() {
    clearTimeout(soon);
    shownAt?.removeAttribute("aria-describedby");
    shownAt = null;
    left?.disconnect();
    if (card) card.hidden = true;
  }
  const over = e => e.target.closest?.("a[data-sn]");
  const events = [
    ["pointerover", e => { const a = over(e); if (a && !e.buttons && a !== shownAt) { clearTimeout(soon); soon = setTimeout(() => { if (a.isConnected) show(a); }, 250); } }],
    ["pointerout", e => { if (over(e) && !over(e).contains(e.relatedTarget)) hide(); }],
    ["focusin", e => { const a = over(e); if (a?.matches(":focus-visible")) show(a); }],
    ["focusout", e => { if (over(e)) hide(); }],
    ["pointerdown", hide],
    ["scroll", hide],
    ["keydown", e => { if (e.key !== "Escape" || card.hidden) return; if (shownAt?.isConnected) e.preventDefault(); hide(); }],
  ];
  events.forEach(([type, f]) => document.addEventListener(type, f, true));
  return { follow, ask, settleAll, stop: () => { gone = true; clearTimeout(timer); events.forEach(([type, f]) => document.removeEventListener(type, f, true)); watch.disconnect(); hide(); } };
}
