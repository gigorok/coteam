// Shared by every view: element builders, API calls, formatters, theme and fold, unread marks, the overview poll.
// Before you change this, read docs/dev/page.md.
const $ = id => document.getElementById(id);
const first = s => (s || "").split("\n")[0];
// Builds elements from text nodes only: everything agents write is untrusted, so no innerHTML anywhere.
function h(tag, props, ...kids) {
  const e = document.createElement(tag);
  for (const [k, v] of Object.entries(props || {})) {
    if (k === "class") e.className = v;
    else if (k.startsWith("on")) e[k] = v;
    else if (v != null && v !== false) e.setAttribute(k, v === true ? "" : v);
  }
  e.append(...kids.flat(Infinity).filter(k => k != null && k !== false && k !== ""));
  return e;
}
const el = (tag, cls, text) => h(tag, cls ? { class: cls } : null, text);

// Image viewer: a plain click on an image link opens it here; Cmd/Ctrl/Shift/middle click keep the link's own behaviour.
// The set to flip through is read from the DOM at that moment: the image links shown in the message the link is in (a chat entry or
// a queued message, the Artifacts preview), one per URL, in the order shown; no wrap-around. A redraw while it is open doesn't change the
// set; closing puts the focus back on the link clicked, else on that file's shown link in the same message (found by its key: an entry's own,
// a queued message's text, the Artifacts preview's id), else on the only shown link to it, else on the message box or the Artifacts sort button.
// shortcut: a message gone while the file shows in two others gets no link of its own, and a queued message's text is its key, so two equal ones tie.
let lightbox, lightFrom, lightKey;
const BOX = ".entry:not(.doc), #queue li, #f-prev";  // .doc: the preview's own body, which is replaced with it
const boxKey = b => b.id || b._key || b.textContent;
const imgName = a => (new URL(a.href).searchParams.get("path") || a.pathname).split("/").pop();
function viewImage(e) {
  if (e.button || e.metaKey || e.ctrlKey || e.shiftKey || e.altKey) return;
  e.preventDefault();
  const a = e.currentTarget, box = a.closest(BOX);
  const all = box ? [...box.querySelectorAll("a:has(> img)")].filter(x => x.getClientRects().length) : [];  // not the hidden card or original
  const set = all.filter((x, i) => all.findIndex(y => y.href === x.href) === i);
  let at = set.findIndex(x => x.href === a.href);
  if (at < 0) { set.splice(0, set.length, a); at = 0; }
  lightFrom = a; lightKey = box && boxKey(box);
  if (!lightbox) {
    lightbox = h("dialog", { id: "lightbox", "aria-label": "Image" });
    // a click on the backdrop closes: not one on the image or the bar
    lightbox.onclick = ev => { if (ev.target === lightbox || ev.target.className === "stage") lightbox.close(); };
    lightbox.onclose = () => {
      lightbox.replaceChildren();
      const shown = x => x.getClientRects().length;
      const links = [...document.querySelectorAll(BOX)].flatMap(b => [...b.querySelectorAll("a")].filter(x => x.href === lightFrom.href && shown(x)).map(x => [b, x]));
      const from = lightFrom.isConnected && shown(lightFrom) ? lightFrom : (links.find(([b]) => boxKey(b) === lightKey) || (links.length === 1 && links[0]))?.[1]
        || [$("msg"), $("f-when")].find(shown) || document.body;
      from.focus({ preventScroll: true });
      let p = from.parentElement;
      while (p && !/auto|scroll/.test(getComputedStyle(p).overflowY)) p = p.parentElement;
      const r = from.getBoundingClientRect(), c = p ? p.getBoundingClientRect() : { top: 0, bottom: innerHeight };
      if (r.bottom < c.top || r.top > c.bottom) from.scrollIntoView({ block: "nearest" });  // only if it is out of sight
    };
    document.body.append(lightbox);
  }
  const close = h("button", { type: "button", "aria-label": "Close", onclick: () => lightbox.close() }, "×");
  const count = el("span", "of"), stage = el("div", "stage");
  // aria-disabled, not disabled: the button the focus is on may become the dead end and must keep it (and the arrow keys with it)
  const nav = (d, label, mark) => h("button", { type: "button", class: `nav ${d < 0 ? "prev" : "next"}`, "aria-label": label, onclick: () => step(d) }, mark);
  const prev = nav(-1, "Previous image", "‹"), nextB = nav(1, "Next image", "›");
  function show() {
    const cur = set[at], name = imgName(cur), img = h("img", { src: cur.href, alt: name });
    img.onerror = () => img.replaceWith(h("p", null, `Could not load ${name}.`));  // a late answer of an earlier image lands on a node that is gone
    lightFrom = cur.href === a.href ? a : cur;  // closing goes back to the link clicked unless the viewer moved on
    bar.firstChild.textContent = name; bar.firstChild.title = name;
    count.textContent = `${at + 1} / ${set.length}`;
    prev.setAttribute("aria-disabled", at === 0); nextB.setAttribute("aria-disabled", at === set.length - 1);
    stage.firstChild.replaceWith(img);  // the buttons stay, so the focus on one of them does too
  }
  function step(d) { if (at + d >= 0 && at + d < set.length) { at += d; show(); } }
  const bar = h("div", { class: "bar" }, el("span"), set.length > 1 && count, close);
  lightbox.onkeydown = ev => {
    if (ev.altKey || ev.ctrlKey || ev.metaKey || ev.shiftKey || ev.key !== "ArrowLeft" && ev.key !== "ArrowRight") return;
    ev.preventDefault(); ev.stopPropagation();  // the page behind doesn't hear them
    step(ev.key === "ArrowLeft" ? -1 : 1);
  };
  stage.append(el("span"), ...set.length > 1 ? [prev, nextB] : []);
  lightbox.replaceChildren(bar, stage);
  show();
  lightbox.showModal();
  close.focus();
}

let view = "dash", team = null, tab = "chat", over = null;  // over: the last /api/overview
let lastIn = null, current = null, topic = "", next = 0, members = [], loadingLog = false, wantMember = null;  // topic: the open topic tab of that chat, "" is All
let suggestion = "";  // the current member's suggested next prompt
const MSG_HINT = $("msg").placeholder, MSG_SHORT = "Message (/ skills, @ members)";
let flash = "";  // a message for the next page, shown after the route change clears the error line

async function api(url, body, t = team, signal) {  // t: a request that must stay with one team even if the page switches meanwhile
  if (!body && t) url += (url.includes("?") ? "&" : "?") + "team=" + encodeURIComponent(t);
  const r = await fetch(url, body ? { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ team: t, ...body }), signal } : { signal });
  const data = await r.json();
  if (!r.ok) throw new Error(data.error || r.statusText);
  return nameAssistant(url, t, data);
}
const guard = fn => async (...a) => { try { $("err").textContent = ""; await fn(...a); } catch (e) { $("err").textContent = e.message; $("err").scrollIntoView({ block: "nearest" }); } };
// A background refresh shows its error, and clears it on its next success, but only while #err still holds that very text:
// a failed action's message (guard) is never cleared by a poll, or it would vanish within a second.
const live = fn => () => { if (!document.hidden) return fn(); };  // timers do nothing while the page is hidden
const pollErr = new Map();  // poller -> the text it wrote, so one poller's success never hides another's lasting failure
const poll = fn => async () => {
  try { await fn(); if (pollErr.get(fn) === $("err").textContent) $("err").textContent = ""; pollErr.delete(fn); }
  catch (e) { $("err").textContent = e.message; pollErr.set(fn, e.message); }
};

// The server's flat token list (over.tokens: cli, model, team, member, new[7], cached[7], the last day today), summed any way it is shown.
// From day i on: {n: new tokens, c: cached}. The number is the new ones, with the cached beside it.
const tokSum = (rows, i = 0) => rows.reduce((s, r) => ({ n: s.n + r.new.slice(i).reduce((a, x) => a + x, 0), c: s.c + r.cached.slice(i).reduce((a, x) => a + x, 0) }), { n: 0, c: 0 });
const tokText = ({ n, c }) => tok(n) + (c ? ` (+${tok(c)} cached)` : "");
const tok = n => n >= 1e6 ? `${(n / 1e6).toFixed(1)}M` : n >= 1e3 ? `${Math.round(n / 1e3)}k` : String(n);
// A member's colour: the fixed index /api/members gives them, else (none there) a hash of the name.
// 12 hues, closer together where the eye tells them apart better; listed 5 steps round the wheel at a time, so slots 0, 1, 2... look far apart.
const HUES = [212, 25, 165, 320, 95, 245, 45, 188, 0, 135, 280, 62];
const hueOf = m => HUES[(typeof m.hue === "number" ? m.hue : [...m.name].reduce((a, c) => (a * 31 + c.charCodeAt(0)) | 0, 0) >>> 0) % HUES.length];
// The member's emoji, no tint behind it.
const avatar = m => h("span", { class: "mav", "aria-hidden": "true" }, m.icon || "👤");
// Model names come from the table in /api/models (modelList, composer.js). modelName is for an id it doesn't list: "claude-opus-5-5" reads "Opus 5.5".
const modelName = v => v.replace(/^claude-([a-z]+)-(\d+(?:-\d{1,2})*)(?:-\d{8})?(\[.*\])?$/, (_, f, n, rest = "") => `${f[0].toUpperCase()}${f.slice(1)} ${n.replaceAll("-", ".")}${rest}`);
const modelEntry = (cli, v) => { const c = modelList.cli?.[cli]; return v && c ? [...c.models, c.default].find(x => x && (x.alias === v || x.id === v)) : undefined; };
const modelLabel = (cli, v) => v && v !== "default" ? modelEntry(cli, v)?.name || modelName(v) : "Default";
// What a member with no model set shows: the configured default, else what it last ran.
const unsetModel = (cli, ran) => modelList.cli?.[cli]?.default?.id || ran || "";
// The model a member's labels show: what it last ran, else (live, o its overview row) what its next turn runs.
const shownModel = (m, o) => !o ? m.model || "" : o.ran || o.model_set || unsetModel(m.cli);
// A menu's [value, name] pairs: alias or id, a member's own value on top if it is neither. An exact id beside the alias that
// means the same model today reads "pinned": the id stays at the next release, the alias moves.
function modelChoices(cli, set) {
  const models = modelList.cli?.[cli]?.models || [], list = models.map(x => [x.alias || x.id, x.name]);
  if (set && !list.some(([v]) => v === set)) list.unshift([set, modelLabel(cli, set)]);
  return list.map(([v, n]) => [v, models.some(x => x.alias && x.alias !== v && x.name === n) ? `${n} · pinned` : n]);
}
// A model <select>'s options: none (value "", nothing set), then modelChoices.
const modelOptions = (cli, set, none) => [h("option", { value: "" }, none), ...modelChoices(cli, set).map(([v, n]) => h("option", { value: v, selected: v === set }, n))];
// agy keeps the effort in the model's slug (gemini-helium-high): with no model, or one that already ends in a level, a separate effort does
// nothing. The reason, or "" where an effort counts.
const effortIgnored = (cli, model) => cli !== "agy" ? "" : !model ? "Pick a model to set effort" : (effortList.agy || []).includes(model.split("-").at(-1)) ? "Set by the model" : "";
// A member's effort menu: the levels its model takes (else the CLI's), and dflt, the one it runs at with none set (null:
// unknown). The model is the one set, else the default, else the last it ran. A level set that the model lacks goes on top.
function effortChoices(cli, set, ran, effort) {
  const v = set || unsetModel(cli, ran), x = modelEntry(cli, v) || modelEntry(cli, v.replace(/\[.*\]$/, ""));
  const levels = x?.efforts || effortList[cli] || [];
  return { dflt: x?.effort || null, levels: effort && !levels.includes(effort) ? [effort, ...levels] : levels };
}
const badge = (m, v = m.model) => el("span", `badge ${m.cli}`, (CLI_NAMES[m.cli] || "Claude") + (v || v === "" ? ` ${modelLabel(m.cli, v)}` : "") + (m.effort ? ` · ${m.effort}` : ""));
const lineIcon = (size, d) => {
  const svg = (tag, attrs) => { const e = document.createElementNS("http://www.w3.org/2000/svg", tag); for (const k in attrs) e.setAttribute(k, attrs[k]); return e; };
  const icon = svg("svg", { viewBox: `0 0 ${size} ${size}`, "aria-hidden": "true" });
  icon.append(svg("path", { d }));
  return icon;
};
// A working dot turns (app.css). A redraw replaces its node, so each is set to the clock's phase and goes on where the old one was; 2400 is the turn's length there.
const spin = s => s === "working" && `animation-delay: ${-(Date.now() % 2400)}ms`;
const st = s => h("span", { class: `st ${s}`, role: "img", "aria-label": s, style: spin(s) });
const doneIn = plan => plan.filter(i => i.status === "completed").length;  // a member's plan: [{text, status}], only while its turn runs
const nameOf = id => members.find(m => m.name === id)?.display ?? id;  // log entries carry ids
const teamOf = id => over?.teams.find(t => t.id === id);
// 24-hour clock, whatever the locale. stamp: date and time in full, for tooltips
const stamp = ts => new Date(ts).toLocaleString([], { hourCycle: "h23" });
// time of day; with the date too (year only if not this one) when the local day isn't today. clock=true: never the date
const time = (ts, clock) => {
  const d = new Date(ts), now = new Date(), o = { hour: "2-digit", minute: "2-digit", hourCycle: "h23" };
  if (clock || d.toDateString() === now.toDateString()) return d.toLocaleTimeString([], o);
  return d.toLocaleString([], { month: "short", day: "numeric", ...(d.getFullYear() === now.getFullYear() ? {} : { year: "numeric" }), ...o });
};
function ago(ts) {
  if (!ts) return "never";
  const s = (Date.now() + skew - new Date(ts)) / 1000;
  return s < 60 ? "just now" : s < 3600 ? `${Math.round(s / 60)} min ago` : s < 86400 ? `${Math.round(s / 3600)} h ago` : `${Math.round(s / 86400)} d ago`;
}
const agoShort = ts => ago(ts).replace(/ ago$/, "");  // for a column of times, where "ago" only repeats
// A poll skips its draws when its answer and what it draws from are the same as last time. The clock still moves them:
// every poll while something runs (seconds show), else once a minute ("5 min ago", the tape's now).
const lastDraw = Object.create(null);
function unchanged(k, live, ...v) {
  const s = JSON.stringify([v, live ? Date.now() : Math.floor(Date.now() / 60000)]);
  return lastDraw[k] === s || (lastDraw[k] = s, false);
}
function span(ts) {  // how long since ts, for things happening now: "8 s", "12 min", "1 h 5 min"
  const s = Math.max(0, Math.round((Date.now() + skew - new Date(ts)) / 1000));
  return s < 60 ? `${s} s` : s < 3600 ? `${Math.floor(s / 60)} min` : `${Math.floor(s / 3600)} h ${Math.floor(s % 3600 / 60)} min`;
}
// A working member's status file is only rewritten at the end of a turn, so show live progress instead.
// A turn with no new log line for 10 minutes and nothing running in the background may be stuck (or in one long command: the step says which).
const stalled = o => o?.state === "working" && !o.bg_running && o.last && Date.now() + skew - new Date(o.last) > 6e5 ? el("span", "stall", `no step for ${span(o.last)}`) : null;
const workingFor = o => `working${o.since ? ` for ${span(o.since.ts)}` : ""}`;
let skew = 0;  // server clock minus this one (ms), from the overview's now: ages count from server times (ago, span, stalled, mmss), and a LAN client's clock can be off
const mmss = ts => { const s = Math.max(0, Math.round((Date.now() + skew - Date.parse(ts)) / 1000)); return `${s >= 3600 ? `${Math.floor(s / 3600)}:${String(Math.floor(s % 3600 / 60)).padStart(2, "0")}` : Math.floor(s / 60)}:${String(s % 60).padStart(2, "0")}`; };
const compacting = (m, o) => { const c = m && m.compacting !== undefined ? m.compacting : o?.compacting; return c && !isNaN(Date.parse(c)) ? c : null; };  // when Claude began compacting the context (ISO time), else null: the member's own answer wins even as null (the overview's is older), and a time that doesn't parse is none
// Output tokens of the running turn, "↓ 1.2k tokens"; out_tokens is null when idle or without a live count (Codex).
const outTok = m => typeof m?.out_tokens !== "number" ? "" : `↓ ${m.out_tokens >= 1e3 && m.out_tokens < 9950 ? `${(m.out_tokens / 1e3).toFixed(1)}k` : tok(m.out_tokens)} tokens`;
const progress = o => o?.state === "working" ? [workingFor(o), o.last && ", ", stalled(o) || o.last && `last step ${span(o.last)} ago`].filter(Boolean) : null;
// Plan limits (over.limits, from the last turns' CLI output) in a status bar at the bottom of the window, by % left (and who is working).
// The one colour rule: low under 20% left, mid under 40%, ok otherwise.
const limLvl = left => left < 20 ? "low" : left < 40 ? "mid" : "ok";
// Every window of the three CLIs. Reset time and usage are independent: gone = a known reset already passed (the figure is stale),
// soon = a known reset still ahead; left (% left, rounded for display) only while used is known and the window isn't gone.
// The colour comes from the unrounded value, so 19.9% left is still red.
function limitWins() {
  return [["claude", "Claude"], ["codex", "Codex"], ["agy", "agy"]].flatMap(([k, tool]) => Object.entries(over?.limits?.[k] || {}).filter(([, w]) => w && typeof w === "object").map(([id, w]) => {
    const known = w.resets != null, gone = known && w.resets * 1000 <= Date.now(), raw = gone || w.used == null ? null : Math.max(0, 100 - w.used);
    // key: the source window (two labels can both shorten to "overage"); label: for display only
    const o = { tool, key: `${k} ${id}`, label: /overage/.test(w.label) ? "overage" : w.label, left: raw == null ? null : Math.round(raw), gone, soon: known && !gone,
      resets: w.resets, at: w.at, raw, model: w.model || null, lvl: raw == null ? "stale" : limLvl(raw) };
    // the texts are made once, so the redraw check (drawLimits) sees exactly what is shown, even a date appearing after midnight
    return { ...o, title: winTitle(o), in: o.soon ? until(o.resets) : null };
  }));
}
// A CLI's item in the bar shows its tightest window (least left, a model's own window counts); the panel and the dashboard's card show every one.
const cap = t => (t = String(t ?? "")).charAt(0).toUpperCase() + t.slice(1);  // junk in limits.json must not break the panel
const winName = w => w.model ? `${cap(w.model)} only` : { "5h": "5 hours" }[w.label] || cap(w.label);
const tightest = wins => wins.reduce((a, w) => w.raw != null && (!a || w.raw < a.raw) ? w : a, null);
const winTitle = w => `${w.tool} ${w.label}: ` + [w.left != null && `${w.left}% left`, w.gone ? `reset at ${time(w.resets * 1000)}, no new figure yet` : w.left == null && "no figure yet",
  w.soon && `resets ${time(w.resets * 1000)}`].filter(Boolean).join(", ") + (w.at ? ` (as of ${time(w.at)})` : "");
const until = r => { const s = r - Date.now() / 1000; return s < 3600 ? `${Math.max(1, Math.round(s / 60))} min` : s < 86400 ? `${Math.round(s / 3600)} h` : `${Math.round(s / 86400)} d`; };
let limOpen = null, limSig = "", limHeld = false;  // what shows above the bar: "limits <CLI>" (its panel), "working" (who is) or "awake"
// At the bar's right end: how many members are working now, in all live teams; a click shows who in a panel above the bar.
function workingItem(who) {
  return h("button", { type: "button", class: who.length ? "limwork" : "limwork muted", "data-lim": "working", "aria-expanded": String(limOpen === "working"), "aria-controls": limOpen === "working" && "limpanel",
    onclick: () => { limOpen = limOpen === "working" ? null : "working"; drawLimits(); } },
    h("span", { class: `st ${who.length ? "working" : "idle"}`, "aria-hidden": "true", style: spin(who.length && "working") }), el("span", "", `${who.length} working`));
}
function workingPanel(who) {
  return h("div", { class: "limnote limpanel", id: "limpanel", role: "region", "aria-label": "Who is working" }, who.length ? who.map(w => h("a", { href: `#/teams/${w.team}/chat/${w.name}`, "data-lim": `working ${w.team}/${w.name}`,
    // closed after the click: a link taken off the page during it isn't followed
    onclick: () => setTimeout(() => { limOpen = null; drawLimits(); }) },
    st("working"), el("b", "", w.display), w.teamName && el("span", "", `· ${w.teamName}`), w.step && h("span", { class: "step", title: w.step }, w.step))) : h("span", { role: "status" }, "Nobody is working."));
}
// "Keep computer awake" (the app setting `awake`, over.awake from /api/overview), right of the working count.
const AWAKE_OPTS = [["on", "On", "Keep this computer awake while coteam runs"], ["agent", "Agent", "Stay awake while a member is working"], ["off", "Off", "Allow normal system sleep"]];
const awakeName = mode => AWAKE_OPTS.find(o => o[0] === mode)?.[1] || mode;
function awakeItem(a) {
  const open = limOpen === "awake" && a.supported;
  return h("button", { type: "button", class: `limawake${!a.supported || a.mode === "off" ? " muted" : ""}${a.active ? " active" : ""}`, "data-lim": "awake", disabled: !a.supported,
    title: a.supported ? `Keep computer awake: ${awakeName(a.mode)}, ${a.active ? "active" : "inactive"}` : "Keeping the computer awake isn't available on this system",
    "aria-expanded": String(open), "aria-controls": open && "limpanel", onclick: () => { limOpen = limOpen === "awake" ? null : "awake"; drawLimits(); } },
    h("span", { "aria-hidden": "true" }, "☾"), el("span", "", `Awake: ${awakeName(a.mode)}`));
}
function awakePanel(a) {
  return h("div", { class: "limnote limpanel", id: "limpanel", role: "group", "aria-label": "Keep computer awake" },
    h("div", { class: "awakehead" }, el("b", "", "Keep computer awake"), h("span", { role: "status" }, `${awakeName(a.mode)} · ${a.active ? "Active" : "Inactive"}`)),
    AWAKE_OPTS.map(([mode, name, what]) => h("button", { type: "button", class: "awakeopt", "data-lim": `awake ${mode}`, "aria-pressed": String(a.mode === mode), onclick: () => setAwake(mode) },
      h("i", { "aria-hidden": "true" }), h("span", {}, el("b", "", name), el("small", "", what)))));
}
// saves go one after another, so the last click wins; then the overview is read again (it drops an overtaken answer itself)
let awakeQ = Promise.resolve();
const setAwake = guard(async mode => { await (awakeQ = awakeQ.catch(() => {}).then(() => api("/api/config", { awake: mode }, null))); await loadOverview(); });
// a member's model or effort (the composer's menu and the Members pickers): one save after another, so the last pick wins
// Sends (Compact now too) wait in the same line: one that got in before a pending save could run with the old settings.
let runQ = Promise.resolve();
const inRunQ = send => runQ = runQ.catch(() => {}).then(send);
// cli: the one the menu was drawn for. The member may have switched since (another tab, the command line): read it again
// at the save's turn, so one CLI's model or level is never saved on the other.
// shortcut: a switch between that read and the post still slips through; have the server check the cli if it bites.
const saveRun = (key, name, value, t, cli) => inRunQ(async () => {
  const now = (await api("/api/members", null, t)).find(m => m.name === name)?.cli;
  if (now !== cli) throw new Error(`${name} switched to ${CLI_NAMES[now] || "Claude"}: nothing was saved`);
  return api(`/api/${key}`, { name, [key]: value }, t);
});
function drawLimits() {
  if (limHeld) return;  // a press is in progress: replacing the button now would lose its click; pointerup draws again
  const ws = limitWins(), tools = [...new Set(ws.map(w => w.tool))];
  if (limOpen?.startsWith("limits ") && !tools.includes(limOpen.slice(7))) limOpen = null;  // a refresh took that CLI's last window
  const foc = document.activeElement?.dataset?.lim;
  const st0 = $("lims").querySelector(".limpanel")?.scrollTop || 0;
  const who = (over?.teams || []).filter(t => !t.archived && !t.unreadable)
    .flatMap(t => t.members.filter(m => m.state === "working")
      // steps only while they show: closed, a new step must not rebuild the bar
      .map(m => ({ team: t.id, teamName: inTeam(t), name: m.name, display: m.display || m.name, step: limOpen === "working" ? first(m.step) : "" })));
  const row = h("div", { class: "limrow" }, ws.length ? el("span", "limhead", "Plan left") : null, tools.map(t => limItem(t, ws.filter(w => w.tool === t))));
  $("lims").hidden = !over;
  const awake = over?.awake;
  const sig = JSON.stringify([ws, limOpen, who, !over, awake]);  // same picture: keep the buttons
  if (sig === limSig) return;
  limSig = sig;
  const panel = over && limOpen === "working" ? workingPanel(who) : limOpen === "awake" && awake?.supported ? awakePanel(awake) : limOpen?.startsWith("limits ") ? limPanel(ws) : null;
  // plug.bar stays where it is (a redraw would take the focus out of a plugin's control): the rest goes in around it
  const lims = $("lims");
  for (const c of [...lims.children]) if (c !== plug.bar) c.remove();
  if (plug.bar.parentNode !== lims) lims.append(plug.bar);
  plug.bar.before(row, ...(over ? [workingItem(who)] : []), ...(awake ? [awakeItem(awake)] : []));
  plug.bar.after(...(panel ? [panel] : []));
  limPlace();
  if (panel) panel.scrollTop = st0;  // and a long list of workers, once it has its height
  // a redraw keeps keyboard focus; a worker's link that is gone leaves it on the count
  if (foc && !limFocus(foc) && foc.startsWith("working ")) limFocus("working");
}
// What is open sits above the item that opened it, kept inside the window (the bar spans it), no taller than the room there.
function limPlace() {
  const note = $("lims").querySelector(".limnote"), at = note && [...$("lims").querySelectorAll("[data-lim]")].find(b => b.dataset.lim === limOpen);
  if (!at) return;
  const z = uiZoom(), bar = $("lims").getBoundingClientRect(), r = at.getBoundingClientRect(), x = (r.left - bar.left) / z;
  note.style.maxHeight = `min(calc(60 * var(--vh)), ${bar.top / z - 8}px)`;
  note.style.left = `${Math.max(8, Math.min(x, (bar.width - note.getBoundingClientRect().width) / z - 8))}px`;
}
function limFocus(key) {
  const b = [...$("lims").querySelectorAll("[data-lim]")].find(b => b.dataset.lim === key);
  b?.focus({ preventScroll: true });  // not jumping the page to the top
  return b;
}
// One CLI: a button with its tightest window: "Claude 71% week ↻2 d", the meter a line under it (app.css, --left); "Plan left" is said
// once, in front of them. Red is outlined and says "resets in" in words; nothing left: "used up", "back in". A click opens the panel with
// this CLI's windows, above the item. The accessible name has the full words; the title the times.
function limItem(tool, wins) {
  const w = tightest(wins), key = `limits ${tool}`, zero = w?.left === 0, low = w?.lvl === "low";
  // a window with a reset ahead but no figure (Claude's fallback event) must not hide behind a calm number; and the same words as the panel when all have reset
  const pend = wins.filter(x => x.soon && x.left == null).sort((a, b) => a.resets - b.resets)[0];
  const turn = t => [" ", h("span", { class: "turn", "aria-hidden": "true" }, "↻"), t];
  const none = wins.length && wins.every(x => x.gone) ? "reset, no new figure" : "no figure yet";
  const pendText = () => h("span", { class: "muted" }, `${pend.label} no figure`, turn(pend.in));
  const name = [w && `${zero ? "used up" : `${w.left}% left`}, ${w.label}${w.soon ? `, ${zero ? "back" : "resets"} in ${w.in}` : ""}`,
    pend && `${pend.label} no figure, resets in ${pend.in}`].filter(Boolean).join(", ") || none;
  return h("button", { type: "button", class: `lim ${w ? w.lvl : "stale"}`, style: w && `--left:${w.left}%`, title: w ? [w.title, pend?.title].filter(Boolean).join("\n") : pend?.title || `${tool}: no figure yet`, "aria-label": `${tool}: ${name}`, "data-lim": key, "aria-expanded": String(key === limOpen), "aria-controls": key === limOpen && "limpanel",
    onclick: () => { limOpen = limOpen === key ? null : key; drawLimits(); } }, el("span", "", tool),
    w ? [el("b", "", zero ? "used up" : `${w.left}%`),
      h("span", { class: "muted" }, w.label, w.soon && (low ? `, ${zero ? "back" : "resets"} in ${w.in}` : turn(w.in))),
      pend && pendText()] : pend ? pendText() : el("span", "muted", none));
}
// The same rows in the panel and the dashboard's card: a heading per CLI, a row per window, a model's own window set in under it.
function planRows(ws) {
  return [...new Set(ws.map(w => w.tool))].flatMap(t => [el("b", "planhd", t), ...ws.filter(w => w.tool === t).sort((a, b) => !!a.model - !!b.model).map(w =>
    h("div", { class: `planwin${w.model ? " model" : ""}`, title: w.title }, el("span", "", winName(w)),
      h("div", { class: "meter", "aria-hidden": "true" }, w.left != null && h("i", { class: { mid: "warn", low: "over" }[w.lvl] || "", style: `width:${w.left}%` })),
      el("span", w.lvl === "ok" || w.left == null ? "" : `lvl ${w.lvl}`, w.left != null ? `${w.left}% left` : w.gone ? "reset, no new figure" : "no figure yet"),
      el("span", "muted", w.soon ? `in ${w.in} · ${time(w.resets * 1000)}` : "")))]);
}
function limPanel(ws) {  // the clicked CLI's windows only
  return h("div", { class: "limnote limpanel limplan", id: "limpanel", role: "region", "aria-label": "Plan limits" }, planRows(ws.filter(w => `limits ${w.tool}` === limOpen)),
    el("p", "muted", "Amber: under 40% left. Red: under 20% left. A CLI that isn't running shows the figures from its last turn, which can be out of date."));
}
// What is open above the bar floats over the page, so it closes like a popover: on Escape, a click or tap outside, focus
// moving out and a change of page.
function limClose() { if (limOpen) { limOpen = null; drawLimits(); } }
// A dialog, or a field that took the key (the composer's command list), keeps its Escape.
function limEscape(e) {
  if (e.key !== "Escape" || !limOpen || e.defaultPrevented || e.isComposing || document.querySelector("dialog[open]")) return;
  e.preventDefault();
  // back to the button that opened it; also from nowhere (Safari doesn't focus a clicked button), never out of another field
  const was = limOpen, at = document.activeElement, back = !at || at === document.body || $("lims").contains(at);
  limClose();
  if (back) limFocus(was);
}
// composedPath, as the bar's own buttons are replaced on a redraw
function limOutside(e) { if (!e.composedPath().includes($("lims"))) limClose(); }
// no relatedTarget: a redraw removing the focused node, or focus going nowhere (a click there is limOutside's)
function limLeave(e) { if (e.relatedTarget && !$("lims").contains(e.relatedTarget)) limClose(); }
// the bar covers the bottom of the window: main keeps its height clear (padding, the chat view's height, the settings save bar)
new ResizeObserver(() => { document.body.style.setProperty("--limh", `${$("lims").offsetHeight}px`); limPlace(); }).observe($("lims"));
// --saytop: how far the message box's top is above the window's bottom edge (0: no box in view), for what floats over the page and
// must leave the box clear. CSS anchoring can't say it: WebKit doesn't follow a page that scrolls (narrow windows).
const sayTop = () => { const r = $("say").getBoundingClientRect(); document.body.style.setProperty("--saytop", `${r.height ? Math.max(0, innerHeight - r.top) / uiZoom() : 0}px`); };
const sayWatch = new ResizeObserver(sayTop);
sayWatch.observe($("say")); sayWatch.observe(document.body);  // the box grows; on a narrow page what is above moves it
window.addEventListener("scroll", sayTop, { passive: true }); window.addEventListener("resize", sayTop);
window.addEventListener("resize", limPlace);  // the window's height alone leaves the bar's size, and the observer, as they were
document.addEventListener("keydown", limEscape);
$("lims").addEventListener("focusout", limLeave);
window.addEventListener("hashchange", limClose);
window.addEventListener("click", limOutside, true);  // capture: a handler that stops the event can't keep it open
$("lims").addEventListener("pointerdown", () => { limHeld = true; });
// Tab to a window half out of a narrow row: Chrome leaves it cut off. Keys only: a press must not move the button it is on.
for (const t of ["pointerup", "pointercancel", "blur"]) window.addEventListener(t, () => { if (limHeld) { limHeld = false; setTimeout(drawLimits); } });  // after the click, which comes right after pointerup; blur: released in another tab or window

const todayText = t => t.unreadable ? "unreadable files" : `Today ${tok(t.day_tokens)}`;

// Fold the teams tree; the choice is remembered. Only the class on <html> carries the state, so re-renders can't lose it.
const fold = document.getElementById("fold");
function drawFold() {
  const f = document.documentElement.classList.contains("folded");
  fold.setAttribute("aria-expanded", String(!f)); fold.setAttribute("aria-label", f ? "Unfold the teams tree" : "Fold the teams tree");
}
fold.onclick = () => {
  const f = document.documentElement.classList.toggle("folded");
  try { localStorage.setItem("coteam.fold", f ? "1" : "0"); } catch (e) {}
  drawFold();
};
drawFold();

// The tree's width: drag its right edge, or ←/→ on it; double-click puts it back. Kept here; index.html sets it before paint.
const sizer = $("treesize");
const sizerNow = () => sizer.setAttribute("aria-valuenow", $("tree").offsetWidth);
function setTreeWidth(w) {  // null: the default, app.css's
  const css = document.documentElement.style;
  if (w == null) css.removeProperty("--treew"); else css.setProperty("--treew", `${w = Math.round(Math.min(480, Math.max(200, w)))}px`);
  try { w == null ? localStorage.removeItem("coteam.treew") : localStorage.setItem("coteam.treew", w); } catch (e) {}
  sizerNow(); fit();  // the composer's height depends on the width left to it
}
sizer.onfocus = sizerNow;
sizer.onpointerdown = e => { if (e.button) return; e.preventDefault(); sizer.focus(); sizer.setPointerCapture(e.pointerId); sizer.classList.add("drag"); };
sizer.onpointermove = e => { if (sizer.hasPointerCapture(e.pointerId)) setTreeWidth((e.clientX - $("tree").getBoundingClientRect().left) / uiZoom()); };
sizer.onlostpointercapture = () => sizer.classList.remove("drag");
sizer.ondblclick = () => setTreeWidth(null);
sizer.onkeydown = e => {
  const d = e.key === "ArrowLeft" ? -1 : e.key === "ArrowRight" ? 1 : 0;
  if (!d || e.metaKey || e.ctrlKey || e.altKey) return;  // ⌘← is the browser's Back
  e.preventDefault();
  setTreeWidth($("tree").offsetWidth + d * 16);
};

// Unread answers are remembered in this browser. The first visit counts everything as read.
const SEEN = "coteam.seen";
let seen = JSON.parse(localStorage.getItem(SEEN) || "null");
const unread = (t, m) => m.answer && seen && (!seen[`${t.id}/${m.name}`] || seen[`${t.id}/${m.name}`] < m.answer.ts);
const unreadForYou = (t, m) => unread(t, m) && (m.name === "lead" || (m.answer.to ?? "you") === "you");  // unknown (long turn) counts as you: a stray dot beats a lost answer
// Nothing is read while the page is hidden; the poll on becoming visible marks it.
function markSeen(teamId, name, ts) {
  if (document.hidden || !ts || !seen || (seen[`${teamId}/${name}`] || "") >= ts) return;
  seen[`${teamId}/${name}`] = ts; try { localStorage.setItem(SEEN, JSON.stringify(seen)); } catch (e) {}
}

// Toast when another team's lead answers. Last answer ts per team is kept in memory; the first poll that sees a team only records.
// In the Mac app a toast is a native notification (app/main.swift), sent while the page is hidden too; in a browser, a card.
const leadTs = Object.create(null);  // team ids are keys: "constructor" is a valid one
const appNotify = () => window.webkit?.messageHandlers?.notify;
function toast(t, m, prev) {
  const app = appNotify();
  const card = () => toastCard(t.name, first(m.answer.text), `#/teams/${t.id}/chat/${m.name}`);
  if (!app) return card();
  app.postMessage({ title: t.name, body: first(m.answer.text), hash: `#/teams/${t.id}/chat/${m.name}` })
    .catch(() => false).then(shown => {
      if (shown) return;
      if (!document.hidden) return card();
      // not allowed, and a card would expire unseen: as if not toasted, so the next poll asks again or shows the card
      if (leadTs[t.id] === m.answer.ts) leadTs[t.id] = prev;
    });
}
function toastCard(title, body, hash) {
  const card = h("div", { class: "toast" });
  let timer;
  const close = () => { clearTimeout(timer); card.remove(); };
  const arm = () => { clearTimeout(timer); timer = setTimeout(close, 6000); };
  card.append(
    h("button", { class: "go", type: "button", onclick: () => { location.hash = hash; close(); } },
      h("i", { class: "av", "aria-hidden": "true" }, ([...title][0] || "").toUpperCase()), el("b", "", title), el("span", "", body)),
    h("button", { class: "btn x", type: "button", "aria-label": "Close", onclick: close }, "×"));
  card.onmouseenter = () => clearTimeout(timer); card.onmouseleave = arm;
  const box = $("toasts");
  if (box.children.length >= 3) box.firstChild.remove();  // the oldest goes first: a burst never runs down the page
  box.append(card); arm();
}
// A plugin's coteam.notify: the Mac app's notification, in a browser (or refused there) the card.
// shortcut: the app wants a hash, so a click brings coteam to the front where it was; a plugin that must lead somewhere takes one here.
function notify(title, body) {
  const app = appNotify(), hash = location.hash || "#/", card = () => toastCard(title, body, hash);
  if (!app) return card();
  // shortcut: refused while the window is hidden, the card can expire unseen (toast() waits for the next poll; a plugin has none).
  app.postMessage({ title, body, hash }).catch(() => false).then(shown => shown || card());
}
// A plugin's coteam.teams(): the live teams and their members, from what the Teams tree holds (no fired member, no assistant).
const plugTeams = () => teamsOnly(over?.teams || []).filter(t => !t.archived && !t.unreadable)
  .map(t => ({ id: t.id, name: t.name, members: t.members.map(({ name, display, state }) => ({ name, display, state })) }));
function toastLeads() {
  // visible isn't looked at: the user may work in another app beside this window
  const looking = !document.hidden && document.hasFocus();
  for (const t of over.teams) {
    if (t.unreadable) continue;  // no members to read: an empty baseline would toast the old answer on recovery
    const m = t.members.find(m => m.name === "lead"), prev = leadTs[t.id], ts = m?.answer?.ts;
    // hidden (the app's 10 s refresh): a card would expire unseen, so the poll on return toasts; a notification waits
    if (document.hidden && prev !== undefined && !appNotify()) continue;
    leadTs[t.id] = ts || prev || "";  // a baseline for every team seen, so a first answer later still toasts
    if (ts && prev !== undefined && ts > prev && !(looking && view === "team" && team === t.id)) toast(t, m, prev);
  }
}

// Quick switcher (command palette): Cmd+K (Ctrl+K off Mac) goes to a page, a live team or an active member, and sends
// "@member text" to one. With nothing typed, members who need you (needsYou() in rail.js) come first.
const PAGES = [["Dashboard", "#/"], ["Teams", "#/teams"], ["Activity", "#/activity"], ["Artifacts", "#/artifacts"], ["Automations", "#/automations"], ["Plugins", "#/plugins"], ["Settings", "#/settings"], ["New team", "#/new"]];
// to: {team, name} of the member Tab picked, as members of many teams share a name (every lead)
// shortcut: substring match, no fuzzy ranking
function switchItems(q, to) {
  const teams = (over?.teams || []).filter(t => !t.archived), urgent = needsYou(teams).filter(n => ["needs", "failed", "blocked"].includes(n.st));
  const items = [...PAGES.map(([name, href]) => ({ href, name, sub: "page", texts: [name] })),
    ...asstFirst(byFolder(teams).flatMap(([, list]) => list)).flatMap(t => [...isAssistant(t) ? [] : [{ href: `#/teams/${t.id}`, name: t.name, sub: "team", texts: [t.name] }],
      ...t.members.map(m => ({ m, t, href: `#/teams/${t.id}/chat/${m.name}`, name: m.display, sub: inTeam(t), mark: urgent.find(n => n.m === m)?.st, texts: [t.name, m.name, m.display] }))])];
  const [, at, body] = /^\s*@(\S*)(\s[\s\S]*)?$/.exec(q) || [];
  const s = (at ?? q).trim().toLowerCase(), has = (i, texts) => texts.some(x => x.toLowerCase().includes(s));
  if (body !== undefined) {  // "@name " and on: that member only, the open team's first
    const here = view === "team" ? team : null, text = body.trim();
    return items.filter(i => i.m && i.m.name === s && (to?.name !== s || to.team === i.t.id))
      .sort((a, b) => (b.t.id === here) - (a.t.id === here))
      .map(i => text ? { ...i, name: `Message ${i.name}`, text } : i);
  }
  if (at !== undefined) return items.filter(i => i.m && has(i, [i.m.name, i.m.display]));
  if (s) return items.filter(i => has(i, i.texts));
  const rank = i => (urgent.findIndex(n => n.m === i.m) + 1) || urgent.length + 1;  // pages and teams have no m: never found
  return items.sort((a, b) => rank(a) - rank(b));
}
const MARKS = { needs: "needs you", failed: "failed", blocked: "blocked" };
let switcher, swSending = false;  // one send at a time, across openings
function openSwitcher() {
  if (!switcher) {
    switcher = h("dialog", { id: "switcher", class: "modal", "aria-label": "Go to or message" });
    switcher.onclick = e => {  // the backdrop only: the dialog's own padding has the same target
      const r = switcher.getBoundingClientRect();
      if (e.target === switcher && (e.clientX < r.left || e.clientX > r.right || e.clientY < r.top || e.clientY > r.bottom)) switcher.close();
    };
    switcher.onmousedown = e => { if (e.target === switcher) e.preventDefault(); };  // a press on the padding must not take focus from the input
    document.body.append(switcher);
  }
  // shortcut: the list is made on opening and on typing, not by the 3 s poll; redraw from loadOverview if it ever stays open that long
  let items = [], pick = 0, to = null, token;  // token: the name typed after @
  const go = i => {
    if (i.text) return message(i);
    switcher.close(); location.hash = canon(i.href);
  };
  // the palette stays open, with the text, until the server has it: a failed send loses nothing
  const message = async i => {
    if (swSending) return;
    swSending = true;
    input.readOnly = true;  // nothing typed meanwhile is lost when the send closes the palette
    const open = () => switcher.open && input.isConnected;  // not closed, or reopened, meanwhile
    try {
      await sendTo(i.t.id, i.m.name, i.text);
      if (open()) switcher.close();
      toast(i.t, { name: i.m.name, answer: { text: `Sent to ${i.m.display}` } });
    } catch (e) {
      if (open()) none.textContent = e.message;
      else $("err").textContent = `Not sent to ${i.m.display}: ${e.message}`;
    } finally { swSending = input.readOnly = false; }
  };
  const input = h("input", { type: "text", role: "combobox", "aria-label": "Go to or message", "aria-controls": "sw-list", "aria-expanded": "true", "aria-autocomplete": "list", placeholder: "Go to or message… (@name text sends)", autocomplete: "off", spellcheck: "false" });
  const list = h("ul", { id: "sw-list", role: "listbox", "aria-label": "Pages, teams and members" }), none = h("p", { class: "muted", role: "status" });
  const select = n => {
    pick = n;
    [...list.children].forEach((li, i) => li.setAttribute("aria-selected", String(i === n)));
    if (!items.length) return input.removeAttribute("aria-activedescendant");
    input.setAttribute("aria-activedescendant", `sw-${n}`);
    list.children[n].scrollIntoView({ block: "nearest" });
  };
  const draw = keep => {  // keep: the member to leave selected
    items = switchItems(input.value, to);
    list.replaceChildren(...items.map((i, n) => h("li", { id: `sw-${n}`, role: "option", onclick: () => go(i), onmousedown: e => e.preventDefault() },  // focus stays in the input
      i.m ? st(i.m.state) : i.sub === "page" ? h("span", { class: "sw-page", "aria-hidden": "true" }, "→") : el("span", "sw-team"), el("b", "", i.name), el("span", "muted", i.sub), i.mark && el("span", `tag ${i.mark}`, MARKS[i.mark]))));
    none.textContent = items.length ? "" : "Nothing matches.";
    select(Math.max(0, items.findIndex(i => keep?.m && i.m?.name === keep.m.name && i.t.id === keep.t.id)));
  };
  // another name after @ drops Tab's pick and the selection; the text after it keeps both, so an edit never changes the recipient
  input.oninput = () => {
    const was = token;
    token = /^\s*@(\S*)/.exec(input.value)?.[1].toLowerCase();
    const same = token !== undefined && token === was;
    if (!same) to = null;
    draw(same ? items[pick] : null);
  };
  input.onkeydown = e => {
    const m = e.key === "Tab" && !e.shiftKey && !input.readOnly && items[pick]?.m && items[pick];
    if (m) {  // Tab on a member: write to them
      e.preventDefault(); to = { team: m.t.id, name: token = m.m.name };
      input.value = `@${m.m.name} ${/^\s*@\S*\s+([\s\S]*)$/.exec(input.value)?.[1] ?? ""}`; draw(m); return;
    }
    if (e.key === "ArrowDown" || e.key === "ArrowUp") { e.preventDefault(); if (items.length) select((pick + (e.key === "ArrowDown" ? 1 : items.length - 1)) % items.length); }
    else if (e.key === "Enter" && !e.isComposing && e.keyCode !== 229) { e.preventDefault(); if (items[pick]) go(items[pick]); }  // 229: WebKit's Enter that ends an IME composition
  };
  switcher.replaceChildren(input, list, none);
  switcher.showModal();  // focus trap, Esc and the focus going back on close are the browser's
  draw();
  input.focus();
}
// Mac: Cmd only (Ctrl+K deletes to the end of the line in a text field there).
const MAC = /Mac|iP/.test(navigator.platform);
$("kbar").onclick = openSwitcher;
$("kbar").append(h("kbd", null, MAC ? "⌘K" : "Ctrl K"));
document.addEventListener("keydown", e => {
  if (e.isComposing) return;
  // e.code: a non-Latin layout types another letter on the K key
  if (!(MAC ? e.metaKey && !e.ctrlKey : e.ctrlKey && !e.metaKey) || e.altKey || e.shiftKey || !(e.key.toLowerCase() === "k" || e.code === "KeyK" && !/^[a-z]$/i.test(e.key))) return;
  e.preventDefault();
  if (switcher?.open) switcher.close();
  else if (!document.querySelector("dialog[open]")) openSwitcher();  // never on top of another dialog
});

// ‹ › and ⌘[ ⌘]: the browser's history, which the Mac app has no buttons for.
$("hist-back").onclick = () => history.back();
$("hist-fwd").onclick = () => history.forward();
$("hist-back").title = `Back (${MAC ? "⌘[" : "Ctrl ["})`; $("hist-fwd").title = `Forward (${MAC ? "⌘]" : "Ctrl ]"})`;
document.addEventListener("keydown", e => {
  if (e.isComposing || !(MAC ? e.metaKey && !e.ctrlKey : e.ctrlKey && !e.metaKey) || e.altKey || e.shiftKey) return;
  const code = /^[^\x00-\x7f]$/.test(e.key) ? e.code : "";  // a non-Latin layout types a letter on a bracket key
  const step = e.key === "[" || code === "BracketLeft" ? -1 : e.key === "]" || code === "BracketRight" ? 1 : 0;
  if (!step) return;
  e.preventDefault();  // the browser has the same keys: one step, not two
  if (!document.querySelector("dialog[open]")) history.go(step);
});

// Text sizes (index.html sets them before paint): ⌘+ ⌘− ⌘0 here (Ctrl off the Mac), both sizes in Settings > General.
function chooseTextSize(k, v) {
  setTextSize(k, v);
  try { localStorage.setItem(`coteam.${k}size`, textSize[k]); } catch (e) {}
  const radio = $(`${k}size-${textSize[k]}`); if (radio) radio.checked = true;  // the Settings page may be showing
  sizerNow(); window.dispatchEvent(new Event("resize"));  // as for a resized window: the composer refits, popovers close
}
document.addEventListener("keydown", e => {
  if (e.isComposing || !(MAC ? e.metaKey && !e.ctrlKey : e.ctrlKey && !e.metaKey) || e.altKey) return;
  const k = /^[^\x00-\x7f]$/.test(e.key) ? e.code : e.key;  // a non-Latin layout: go by the key's place
  const d = ["+", "=", "Equal"].includes(k) ? 1 : ["-", "Minus"].includes(k) ? -1 : ["0", "Digit0"].includes(k) ? 0 : null;
  if (d === null) return;
  e.preventDefault();  // instead of the browser's own zoom
  chooseTextSize("ui", d ? TEXT_SIZES.ui[Math.max(0, Math.min(TEXT_SIZES.ui.indexOf(textSize.ui) + d, TEXT_SIZES.ui.length - 1))] : TEXT_SIZES.ui[0]);
});

// The personal assistant: stored as a team, shown as one member. Its row is above the teams and its lead's chat has Pip for a face.
// shortcut: the team id is hardcoded; make it a setting if another team should be the assistant.
const ASSISTANT = "assistant";
const isAssistant = t => t?.id === ASSISTANT && !t.archived;
// What it is called: its team's name. One made by `coteam new-team assistant` has only its id for a name.
const asstName = (t = teamOf(ASSISTANT)) => t && t.name !== t.id ? t.name : "Assistant";
// Two rules show it as one member. Its `lead` goes by the assistant's name: set here, as members are loaded (the overview
// with its feed, a team's members). And "in which team" is empty for it, lists of teams leave it out: the three below.
function nameAssistant(url, t, data) {
  const path = url.split("?")[0], one = path === "/api/members";
  const a = one ? t === ASSISTANT && teamOf(t) : path === "/api/overview" && data.teams?.find(isAssistant);
  if (!isAssistant(a)) return data;
  const name = asstName(a);
  for (const m of one ? data : a.members) if (m.name === "lead") m.display = name;
  for (const e of data.feed || []) if (e.team === a.id && e.member === "lead") e.who = name;
  return data;
}
const inTeam = t => isAssistant(t) ? "" : t.name;
const teamsOnly = list => list.filter(t => t.id !== ASSISTANT);  // off, it is listed nowhere: its tab has Turn on
const asstFirst = list => [...list.filter(isAssistant), ...teamsOnly(list)];
// What all the teams are doing, by what the human should hear of first: a lead asks, then the busy states.
const pipState = teams => {
  const live = teams.filter(t => !t.archived), any = f => live.some(t => t.members.some(f));
  return any(m => m.name === "lead" && needsOf(m.status_text)) ? "needs"
    : any(m => compacting(null, m)) ? "compact"
    : any(m => m.state === "working") ? "working" : "idle";
};
const PIP_SAYS = { needs: "a lead needs you", compact: "compacting", working: "working", idle: "idle" };
const pipArt = pose => $("pip-art").content.querySelector(`[class="pet pip ${pose}"]`).cloneNode(true);  // a pipState, or the face: "av", "av idle"

// The lead's "Needs you:" line (bold markers and a leading "- " allowed), for the folded summary and the "Needs you" marks; "" when absent or none.
const needsOf = s => {
  for (const l of (s || "").split("\n")) {
    const m = /^\s*(?:- +)?(?:\*\*)?needs you(?:\*\*)?\s*:\s*(?:\*\*)?(.*)$/i.exec(l);
    if (m) { const t = m[1].replace(/\*\*|`/g, "").trim(); return /^(?:(?:none|nothing)\b.*|[-—]?\.?)$/i.test(t) ? "" : t; }
  }
  return "";
};

// ---------- plugins: the loader, the `coteam` object each gets, the four places and the events (design/plugins/PLAN.md, section 2) ----------
// plug.run: id -> {state: starting | started | failed | off, mod (what its start returned), on (handlers by event), nodes (what it added), host, settings, found, err, last}.
// Nothing here knows what a plugin does. Chat code calls plugEmit/plugFields at its places; a plugin that is off or broke is skipped.
const plug = { list: [], error: null, theme: undefined, themeReads: 0, run: new Map(), shown: new Set(), off: new URLSearchParams(location.search).get("plugins") === "off", bar: el("span", "limplug"),
  q: Promise.resolve(),  // the Plugins calls queue up here: one at a time
  imp: url => import(url) };  // imp: the one import, so a test can hand modules over
const PLUG_EVENTS = ["send", "sent", "leave", "typed", "chat", "members", "tick", "settings", "plugins", "off"];
const PLUG_PLACES = { composer: () => $("plug-composer"), status: () => plug.bar, rail: () => $("plug-rail"), chat: () => $("plug-chat"), settings: rec => rec.host };
const plugRedraw = () => typeof plugPaint === "function" && plugPaint();  // settings.js: the Plugins page and "Colours", if open
// A plugin's error shows once (per message, a few hundred at most) in the error line with its name, and stays on its row of the Plugins page.
function plugBad(rec, e, what) {
  rec.last = `${what}: ${e?.message ?? e}`;
  const k = rec.id + rec.last;
  if (!plug.shown.has(k) && plug.shown.size < 300) { plug.shown.add(k); $("err").textContent = `Plugin “${rec.name}” ${rec.last}`; }
  plugRedraw();
}
// Tells every started plugin (or only `only`) what happened; one that throws, or whose async handler rejects, never stops the rest.
const plugCall = (rec, ev, arg) => { for (const fn of [...rec.on[ev] || []]) try { Promise.resolve(fn(arg)).catch(e => plugBad(rec, e, ev)); } catch (e) { plugBad(rec, e, ev); } };
function plugEmit(ev, arg, only) {
  for (const rec of [...plug.run.values()]) if (rec.state === "started" && (!only || rec === only)) plugCall(rec, ev, arg);
}
// What `send` handlers return, per plugin: {plugins: {id: {...}}} for /api/say, or {} when none gave anything. Only a plain JSON object counts.
function plugFields(info) {
  const out = {};
  for (const rec of [...plug.run.values()]) if (rec.state === "started") for (const fn of [...rec.on.send || []]) try {
    const v = fn(info);
    if (typeof v?.then === "function") { Promise.resolve(v).catch(e => plugBad(rec, e, "send")); continue; }  // a promise is junk, but its failure is shown
    const f = v && typeof v === "object" ? JSON.parse(JSON.stringify(v)) : null;
    if (f && typeof f === "object" && !Array.isArray(f) && Object.keys(f).length) out[rec.id] = { ...out[rec.id], ...f };
  } catch (e) { plugBad(rec, e, "send"); }
  return Object.keys(out).length ? { plugins: out } : {};
}
function plugClean(rec) {  // what a plugin added goes: its controls, its style, its handlers
  rec.nodes.forEach(n => n.remove()); rec.nodes = []; rec.style?.remove(); rec.style = null; rec.on = {};
  if (typeof tokenSets === "object" && tokenSets.delete(rec.id)) retokenize();  // md.js, which a test of this core alone leaves out
}
// The values the page keeps for a plugin follow the server's list in place (a plugin may hold the objects); true when they changed.
function plugFill(rec, p) {
  const was = JSON.stringify([rec.settings, rec.found]);
  rec.name = p.name;
  for (const o of [rec.settings, rec.found]) for (const k of Object.keys(o)) delete o[k];
  for (const s of p.settings) { rec.settings[s.key] = s.value; rec.found[s.key] = s.found; }
  return JSON.stringify([rec.settings, rec.found]) !== was;
}
function plugList(d) {  // the server's whole list (GET /api/plugins, POST /api/plugin)
  plug.list = d.plugins; plug.error = d.error;
  for (const p of d.plugins) { const rec = plug.run.get(p.id); if (rec && plugFill(rec, p)) plugEmit("settings", undefined, rec); }
  plugTheme();
  document.querySelectorAll?.(".via").forEach(paintVia);  // a chat drawn before the names were known (tests run this without a DOM)
}
// The colour theme that is on ("" none). A change since the last list takes the colours at once: /theme.css is read again under a new
// address, the old sheet staying until the new one is in (no flash). With ?plugins=off the page has no theme link.
// shortcut: a theme whose plugin.json is edited while it stays on shows after a reload; compare its colours when that bites.
function plugTheme() {
  const id = plug.list.find(p => p.on && p.parts.includes("theme"))?.id || "", was = plug.theme;
  plug.theme = id;
  if (id === was) return;  // the first list reads it too: the theme may have changed since the page was painted
  const link = $("theme-css");
  if (link) link.href = `/theme.css?${++plug.themeReads}`;
  plugRedraw();
}
function plugApi(rec) {
  const live = () => { if (rec.state !== "starting" && rec.state !== "started") throw new Error("this plugin is not running"); };
  const post = (url, body, signal) => fetch(url, { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body), signal });
  return {
    h, el, guard, poll,
    add(place, node) {
      live();
      const host = PLUG_PLACES[place]?.(rec);
      if (!host) throw new Error(`no place called "${place}"`);
      host.append(node); rec.nodes.push(node);
      return node;
    },
    on(ev, fn) {
      live();
      if (!PLUG_EVENTS.includes(ev) || typeof fn !== "function") throw new Error(`no event called "${ev}"`);
      (rec.on[ev] ||= []).push(fn);
    },
    // Words of the chat this plugin draws itself; one set, a new call replaces it, none drops it (docs/dev/plugins.md).
    tokens(spec) {
      live();
      if (!spec) { if (tokenSets.delete(rec.id)) retokenize(); return; }
      const { pattern, draw, under } = spec;
      if (!(pattern instanceof RegExp) || typeof draw !== "function") throw new Error("tokens needs a RegExp `pattern` and a `draw` function");
      tokenSets.set(rec.id, { rec, re: new RegExp(pattern.source, `${pattern.flags.replace(/[gy]/g, "")}g`), draw, under });
      retokenize();
    },
    // its own program: JSON, or a Blob for an audio reply; an error is the server's text
    async call(name, args, signal) {
      const r = await post("/api/plugin-call", { id: rec.id, call: name, args }, signal);
      if (r.ok && /^audio\//.test(r.headers.get("Content-Type") || "")) return r.blob();
      const d = await r.json();
      if (!r.ok) throw new Error(d.error || r.statusText);
      return d;
    },
    feed: after => api(`/api/plugin-feed?id=${encodeURIComponent(rec.id)}${after == null ? "" : `&after=${encodeURIComponent(after)}`}`, null, null),  // {next, items}, the plugin's own feed
    settings: rec.settings, found: rec.found,
    chat: () => {  // the open chat; writable: its box takes messages
      const m = members.find(x => x.name === current);
      return { team, member: current, topic, shown: view === "team" && tab === "chat" && !document.hidden, writable: !!m && !readOnly(m, teamOf(team)) };
    },
    links: (kind, member, t) => api(`/api/${kind}-links/${encodeURIComponent(member)}`, null, t),  // what a chat mentions: {links: [{url, labels}]}
    members: () => members.filter(listed).map(m => m.display),
    assistant: () => asstName(),  // the personal assistant's name
    notify(title, body) { live(); notify(String(title), String(body)); },
    teams: () => plugTeams(),
    draft(t, name, text) { live(); offerDraft(t, name, String(text)); },  // never sent
    text(v) { if (v === undefined) return $("msg").value; $("msg").value = String(v); fit(); },
    submit() { spokenBy = rec.id; try { $("say").requestSubmit(); } finally { spokenBy = null; } },  // sent by the plugin from what it heard: composer.js marks it
    get: id => { const r = plug.run.get(id); return r?.state === "started" ? r.mod : undefined; },  // not safe while starting: the other may come later, or never
  };
}
// Loads one plugin that is on: its style and its page.mjs together, the module's default export called with its `coteam`. It never throws.
// shortcut: a 404 for page.mjs or page.css (a plugin with only the other) is told apart by a request of its own; GET /api/plugins could list the files.
// shortcut: the style is a <style> from the fetched text, so a relative url() in it doesn't resolve against the plugin's folder; use a <link> when one needs it.
async function plugStart(p) {
  const rec = { id: p.id, name: p.name, state: "starting", on: {}, nodes: [], host: el("div", "plug-host"), settings: {}, found: {}, err: "", last: "" };
  plug.run.set(p.id, rec); plugFill(rec, p); plugRedraw();
  const get = async name => {
    const r = await fetch(`/plugins/${p.id}/${name}`);
    if (r.status === 404) return null;
    if (!r.ok) throw new Error(`${name}: ${r.status} ${r.statusText}`);
    return r;
  };
  try {
    const [css, js] = await Promise.all([get("page.css").then(r => r && r.text()), get("page.mjs")]);
    if (rec.state !== "starting") return;  // switched off while its files came: it started nothing
    if (css) { rec.style = h("style", { "data-plugin": p.id }, css); document.head.append(rec.style); }
    if (js) {
      const mod = await plug.imp(`/plugins/${p.id}/page.mjs`);
      if (rec.state !== "starting") return plugClean(rec);  // switched off while it was imported: its function never runs
      if (typeof mod.default !== "function") throw new Error("page.mjs has no default function");
      rec.began = true;  // from here a switch off gives it `off`
      const made = await mod.default(plugApi(rec));
      if (rec.state === "starting") rec.mod = made;
    }
    if (rec.state === "starting") rec.state = "started";
    else plugClean(rec);  // turned off while it started
  } catch (e) {
    if (rec.state !== "starting") return plugClean(rec);
    rec.state = "failed"; rec.err = e?.message ?? String(e); plugClean(rec); plugBad(rec, e, "failed to start");
  }
  if (rec.state !== "off") { plugEmit("plugins"); plugRedraw(); }
}
const plugBack = e => { e.preventDefault(); location.href = location.pathname + location.hash; };  // this page again, without ?plugins=off
async function plugLoad() {  // when the page's scripts are done
  if (plug.off) return void plug.bar.append(h("a", { class: "limawake muted", href: "#/plugins", title: "Opened with ?plugins=off: no plugin is loaded. Click for the Plugins page" }, "Plugins off"));
  await plugRead();  // then from the newest list, which a switch made meanwhile may have changed
  plug.list.filter(p => p.on && p.parts.includes("page") && !plug.run.has(p.id)).forEach(p => plugStart(p));  // all at once; a slow one holds up nobody
}
// The Plugins calls: a read, a switch and a save. All answer with the whole list, which the page follows. One at a time, each after the one
// before whether that failed or not, so the replies come in the order the server saw them and the last holds the newest state (numbering the
// replies by send order doesn't: a delayed POST reaches the server after a later GET). A call that gets no answer in PLUG_WAIT fails and frees the queue.
const PLUG_WAIT = 15000;
function plugAsk(url, body) {
  const run = plug.q.then(async () => plugList(await api(url, body, null, AbortSignal.timeout(PLUG_WAIT))));
  plug.q = run.catch(() => {});
  return run;
}
const plugRead = () => plugAsk("/api/plugins", null);
async function plugSwitch(id, on, theme) {  // theme: what was pressed said "only colours"; the server refuses a folder that holds code now
  let err = null;
  try { await plugAsk("/api/plugin", { id, on, theme }); }
  catch (e) { try { await plugRead(); } catch (x) { throw e; } err = e; }  // the switch goes back to what the server says (a call that timed out may have landed); no list, no change here
  const p = plug.list.find(x => x.id === id), rec = plug.run.get(id);
  const now = err ? !!p?.on : on;  // after a failed call, what the list says
  if (!now && (rec?.state === "started" || rec?.state === "starting")) {
    if (rec.began) plugCall(rec, "off");  // its last event (the handlers it has so far); then its controls go
    rec.state = "off"; plugClean(rec); plugEmit("plugins");
  } else if (now && p?.on && p.parts.includes("page") && !rec && !plug.off) plugStart(p);  // a module starts once per page load: a second time needs a reload
  plugRedraw();
  if (err && now !== on) throw err;  // the list shows what was asked for: nothing to report
}
const plugSave = (id, settings) => plugAsk("/api/plugin", { id, settings });  // "" clears a setting
