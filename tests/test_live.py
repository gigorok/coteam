"""The Live page: python3 tests/par.py -k test_live."""
# Before you change this, read docs/dev/tests.md and docs/dev/live.md.
from base import *


class LiveTest(CoteamTest):
    def test_page_live_lanes_bars_and_states(self):
        import shutil
        if not shutil.which("node"):
            self.skipTest("node not installed")
        page = page_text()
        for part in ('href="#/live"', '["Live", "#/live"]', "[loadLive, 3000]", "/api/live?since=60", "drawLive();  // who is stuck"):
            self.assertIn(part, page)
        cut = lambda a, b: page[page.index(a):page.index(b, page.index(a))]
        js = """
const needsOf = s => (/Needs you: (.*)/.exec(s || "") || [])[1] || "";
const span = () => "5 min";
""" + cut("function lvScale", "function lvBar") + """
const out = {};
const at = u => ({ start: u[0], end: u[1] }), id = t => t;
out.spans = [[[10, 40], [50, 50.1], [50.2, 50.3], [99.9, null]], [[null, 20], [60, null]]].map(l => lvSpans(l.map(at), id, 100, 2));
out.spans = out.spans.map(l => l.map(s => s.map(n => Math.round(n * 10) / 10)));
const X = lvScale({ since: "2026-12-13T13:00:00+00:00", now: "2026-12-13T14:00:00+00:00" });
out.x = ["2026-12-13T12:00:00+00:00", "2026-12-13T13:00:00+00:00", "2026-12-13T14:00:00+00:00", "2026-12-13T15:00:00+00:00"].map(t => Math.round(X(t)));
out.turns = [{ from: "you", text: "go", end: "x", outcome: "done" }, { from: "you", text: "[schedule] daily", end: "x", outcome: "failed" }, { from: "lead", text: null, end: null }].map(lvTurn);
const m = (o) => ({ name: "rita", state: "idle", queued: 0, status: "", ...o });
out.states = [m({}), m({ state: "working", since: { ts: 1 }, queued: 1 }), m({ state: "blocked", status: "blocked: no key" }), m({ state: "queued", queued: 2 }),
  m({ name: "lead", state: "done", status_text: "Needs you: pick one" }), m({ name: "lead", state: "working", status_text: "Needs you: pick one" })].map(lvState);
out.answered = [{ from: "lead", end: "x", outcome: "done", to_you: true }, { from: "you", end: "x", outcome: "failed", to_you: true }, { from: "you", end: null, to_you: true }].map(u => lvTurn(u).cls);
console.log(JSON.stringify(out));
"""
        r = subprocess.run(["node", "-e", js], capture_output=True, text=True)
        self.assertEqual(r.returncode, 0, r.stderr)
        out = json.loads(r.stdout)
        self.assertEqual(out["x"], [0, 0, 96, 100])
        # short turns grow leftward to the minimum, never over the next one or past now (100)
        self.assertEqual(out["spans"], [[[10, 30], [46.3, 2], [48.3, 2], [98, 2]], [[0, 20], [60, 40]]])
        self.assertEqual([(u["from"], u["text"], u["cls"]) for u in out["turns"]],
                         [("you", "go", "tb you"), ("automation", "daily", "tb failed auto"), ("lead", "", "tb working")])
        self.assertEqual([(s["st"], s["kind"], s["note"]) for s in out["states"]],
                         [("idle", "", ""), ("working", "", "5 min"), ("blocked", "blocked", "blocked"), ("queued", "queued", "2 queued"),
                          ("needs", "needs", "needs you"), ("needs", "", "needs you")])
        self.assertEqual(out["states"][3]["text"], "2 messages wait")
        # the end mark: a finished turn whose answer went to you; not a failed or a running one
        self.assertEqual(out["answered"], ["tb foryou", "tb failed you", "tb working you"])

    def test_page_live_now_cells(self):
        import shutil
        if not shutil.which("node"):
            self.skipTest("node not installed")
        page = page_text()
        cut = lambda a, b: page[page.index(a):page.index(b, page.index(a))]
        js = """
const span = ts => "span:" + ts, ago = ts => "ago:" + ts, spendUnknown = () => false;
const needsOf = s => (/Needs you: (.*)/.exec(s || "") || [])[1] || "";
const first = s => (s || "").split("\\n")[0], compacting = m => m?.compacting, stalled = o => o?.stuck ? { textContent: "no step for 12 min" } : null;
const doneIn = p => p.filter(i => i.status === "completed").length;
const h = (tag, p, ...kids) => ({ tag, p: p || {}, kids: kids.flat(Infinity).filter(k => k != null && k !== false && k !== "") }), el = (tag, cls, text) => h(tag, { class: cls }, text);
""" + cut("function lvTurn", "// a long name keeps its end") + """
const running = { start: "s1", end: null, from: "lead", text: "[schedule] Fix the form" };
const mine = { start: "2026-12-13T13:00:00+00:00", end: "2026-12-13T13:05:00+00:00", from: "you", text: "go", outcome: "done", to_you: true };
const answer = (min, text) => ({ state: "done", answer: { ts: `2026-12-13T13:${min}:00+00:00`, text } });
const cell = (om, turns = [], fired, o = {}) => {
  const m = { name: "rita", turns, fired }, om2 = om && { name: "rita", state: "idle", queued: 0, status: "", ...om };
  const s = om2 ? lvState(om2) : { st: "idle" }, c = lvCell({ id: "web" }, { m, om: om2, s, kind: lvKind(m, s) }, o);
  const text = n => typeof n === "string" ? n : n.kids.map(text).join("");
  return [c.p.class, c.kids.map(line => line.kids.map(text)), c.p.title];
};
const plan = [{ status: "completed" }, { status: "pending" }];
console.log(JSON.stringify([
  cell({ state: "working", since: { ts: "t0", text: "old" }, step: "Bash: npm test", plan, queued: 2 }, [running]),
  cell({ state: "done" }, [running]),  // the turn is ahead of the overview
  cell({ state: "working", since: { ts: "t0", text: "Do it\\nlater" }, compacting: "2026-12-13T14:00:00+00:00", plan }, [mine]),
  cell({ state: "working", stuck: true, step: "Bash: sleep" }, [running]),
  cell({ name: "lead", state: "done", status_text: "Needs you: pick one", status_ts: "t1" }),
  cell({ state: "blocked", status: "blocked: no key", status_ts: "t2" }),
  cell({ state: "failed", error: { ts: "t3", text: "turn failed\\nboom" } }),
  cell({ state: "queued", queued: 2 }, [], false, { over: "$5 of $5" }),
  cell({ state: "queued", queued: 1 }),
  cell(answer("04", "**All** `green`\\nmore"), [mine]),
  cell(answer("09", "to a peer"), [mine]),  // a later answer than the marked turn's
  cell(answer("04", "src/**/test and **/*.js, `a ** b`: **ok**"), [mine]),
  cell({ state: "done", status: "done: shipped", status_ts: "t4" }, [{ ...mine, to_you: false }]),
  cell({ state: "idle", status: "working: old" }),
  cell(null, [], true),
]));
"""
        r = subprocess.run(["node", "-e", js], capture_output=True, text=True)
        self.assertEqual(r.returncode, 0, r.stderr)
        work, quiet, end = "nw", "nw quiet", "ago:2026-12-13T13:05:00+00:00"
        self.assertEqual(json.loads(r.stdout), [
            [work, [["Fix the form", "span:s1"], ["Bash: npm test", "plan 1/2", "2 queued"]], "Fix the form\nBash: npm test"],
            [work, [["Fix the form", "span:s1"]], "Fix the form"],
            [work, [["Do it", "span:t0"], ["compacting context, span:2026-12-13T14:00:00+00:00"]], "Do it\ncompacting context, span:2026-12-13T14:00:00+00:00"],
            [work, [["Fix the form", "span:s1"], ["no step for 12 min"]], "Fix the form\nno step for 12 min"],
            [work, [["pick one", "span:t1"], ["needs you"]], "pick one\nneeds you"],
            [work, [["no key", "span:t2"], ["blocked"]], "blocked: no key\nblocked"],
            [work, [["turn failed", "ago:t3"], ["failed"]], "turn failed\nboom\nfailed"],
            [work, [["2 messages wait"], ["daily limit reached"]], "2 messages wait\ndaily limit reached"],
            [work, [["1 message waits"]], "1 message waits"],
            [work, [["All green", end], ["answer for you"]], "**All** `green`\nmore\nanswer for you"],
            [work, [["go", end], ["answer for you"]], "go\nanswer for you"],
            [work, [["src/**/test and **/*.js, a ** b: ok", end], ["answer for you"]], "src/**/test and **/*.js, `a ** b`: **ok**\nanswer for you"],
            [quiet, [["shipped", "ago:t4"]], "done: shipped"],
            [quiet, [["idle"]], "idle"],
            [quiet, [["fired"]], "fired"],
        ])

    def test_page_live_shows_active_members_and_filters(self):
        import shutil
        if not shutil.which("node"):
            self.skipTest("node not installed")
        page = page_text()
        cut = lambda a, b: page[page.index(a):page.index(b, page.index(a))]
        js = """
const view = "live", span = () => "", ago = () => "", time = () => "19:59", st = s => ({ p: { st: s }, kids: [] }), spin = () => "", spendUnknown = () => false;
const first = s => (s || "").split("\\n")[0], compacting = () => null, stalled = () => null, doneIn = () => 0;
const needsOf = s => (/Needs you: (.*)/.exec(s || "") || [])[1] || "";
const order = { folders: [], teams: [] }, ARCH = " Archived";
const allTeams = () => [], teamName = t => t.name, unchanged = () => false, keepFocus = (box, redraw) => redraw(), openTurn = () => {};
const h = (tag, p, ...kids) => ({ tag, p: p || {}, kids: kids.flat(Infinity) }), el = (tag, cls, text) => h(tag, { class: cls }, text);
const document = { createElementNS: (ns, tag) => ({ tag, a: {}, setAttribute(k, v) { this.a[k] = v; }, append(...k) { this.sub = k; } }), addEventListener() {} };
const boxes = {}, $ = id => boxes[id] ||= { dataset: {}, clientWidth: 800, sets: 0, replaceChildren(...k) { this.kids = k; this.sets++; }, addEventListener() {}, contains: () => false, querySelectorAll: () => [] };
const mem = (name, state, more) => ({ name, display: name, state, queued: 0, status: "", ...more });
const over = { teams: [
  { id: "web", name: "Web", folder: "Shop", members: [mem("lead", "done", { status_text: "Needs you: pick" }), mem("Integration tests 2", "blocked"), mem("docs", "done"), mem("ux", "idle")] },
  { id: "api", name: "API", members: [mem("lead", "idle"), mem("server", "working"), mem("qa", "failed"), mem("db", "queued", { queued: 1 })] }] };
""" + line_of(page, "const ordAt =") + cut("function byFolder", "// Drag and drop") + page_assistant(page) + cut("let liveData", "async function loadLive") + cut("function lvScale", "// The card of a bar") + """
liveData = { since: "2026-12-13T13:00:00+00:00", now: "2026-12-13T14:00:00+00:00", messages: [],
  teams: over.teams.map(t => ({ id: t.id, name: t.name, members: t.members.map(m => ({ name: m.name, display: m.display, turns: [] })) })) };
const text = n => typeof n === "string" ? n : (n?.kids || []).map(text).join("");
const all = (n, f) => n?.kids ? [...f(n) ? [n] : [], ...n.kids.flatMap(k => all(k, f))] : [];
const tl = () => $("lv-tl").kids[0];
const rows = () => all(tl(), n => n.p.class === "lv-name" || n.p.class === "lv-row lv-grp" || n.p["data-k"]?.startsWith("li:")).filter(n => n.p.class !== "lv-row lv-grp")
  .map(n => n.p.href ? n.p.href.split("/").slice(2).filter(x => x !== "chat").join("/") : n.p["data-k"] ? `${n.p["data-k"]} ${text(n)} ${n.p["aria-expanded"]}` : null).filter(Boolean);
const counts = () => $("lv-stuck").kids.filter(n => n.p.class === "lv-count");
const press = k => counts().find(n => n.p["data-k"] === `n:${k}`).p.onclick();
const out = {};
const sums = () => all(tl(), n => n.p.class === "lv-row lv-grp").map(g => g.kids[1]).map(c => all(c, n => n.p.class === "nw-n").map(n => n.p.title));
const snap = key => out[key] = { axis: tl().p.class === "empty" ? text(tl()) : text(tl().kids[1].kids[0]), rows: rows(), counts: counts().map(n => text(n) + (n.p["aria-pressed"] === "true" ? "*" : "")) };
drawLive(); snap("first");
out.sums = sums();
out.head = text(tl().kids[1].kids[1]);
out.long = all(tl(), n => n.p.class === "lv-nm").map(n => n.kids.map(text)).find(k => k.length > 1);
const db = liveData.teams[1].members[3], lane = () => all(tl(), n => n.p.class === "lv-row" && n.kids[0].p["data-k"] === "ln:api/db")[0];
db.turns = [{ start: "2026-12-13T13:59:00+00:00", end: null }]; drawLive(); snap("caughtUp");  // runs by the turns, still queued in the older overview
out.db = [lane().kids[0].p["aria-label"], lane().kids[0].kids[0].p.st, all(lane(), n => n.p.class?.startsWith("sp ")).length];
db.turns = []; drawLive();
out.dbQueued = [lane().kids[0].p["aria-label"], lane().kids[0].kids[0].p.st, all(lane(), n => n.p.class?.startsWith("sp ")).map(n => n.p.class)];
const ux = liveData.teams[0].members[3];  // running by the turns, still idle in the older overview
ux.turns = [{ start: "2026-12-13T13:59:00+00:00", end: null }]; drawLive(); snap("running"); ux.turns = []; drawLive();
all(tl(), n => n.p["data-k"] === "li:web")[0].p.onclick(); snap("open");
$("lv-all").onchange({ target: { checked: true } }); snap("all");
$("lv-all").onchange({ target: { checked: false } });
press("blocked"); snap("blocked");
over.teams[0].members[1].state = "done"; drawLive(); snap("gone");  // the filtered state is over: the count stays, to clear it
press("blocked"); snap("cleared");
out.options = all($("lv-team").kids[1], n => true).map(n => n.p.label || n.p.value);
$("lv-team").onchange({ target: { value: "f:Shop" } }); snap("folder");
over.teams[0].folder = "Old"; drawLive(); snap("moved");  // the picked folder is gone: all teams again
// arrows, from the sender's lane in its own team (from_team); one with an end that has no lane (api's lead is folded) isn't drawn
const msg = (from, to, team, from_team) => ({ from, to, team, ...from_team && { from_team }, t: "2026-12-13T13:30:00+00:00" });
liveData.messages = [msg("Integration tests 2", "server", "api", "web"), msg("server", "lead", "web", "api"), msg("lead", "Integration tests 2", "web"),
  msg("lead", "lead", "web", "gone"), msg("lead", "server", "web", "api")];
drawLive();
out.arrows = all(tl(), n => n.p.class === "lv-layer")[0].kids.find(k => k.tag === "svg").sub[0].sub.map(g => [g.a["data-from"], g.a["data-to"]]);
console.log(JSON.stringify(out));
"""
        r = subprocess.run(["node", "-e", js], capture_output=True, text=True)
        self.assertEqual(r.returncode, 0, r.stderr)
        out = json.loads(r.stdout)
        # only those working, queued, blocked, failed or needing you; the rest behind one row per team. No folder comes first.
        self.assertEqual(out["sums"], [["1 needs you", "1 blocked"], ["1 working", "1 failed", "1 queued"]])
        self.assertEqual(out["head"], "Now 19:59")
        self.assertEqual(out["first"], {"axis": "5 of 8 members", "counts": ["1 needs you", "1 blocked", "1 failed", "1 queued"],
                                        "rows": ["web/lead", "web/Integration tests 2", "li:web ▸2 idle false", "api/server", "api/qa", "api/db", "li:api ▸1 idle false"]})
        self.assertEqual(out["long"], ["Integration t", "ests 2"])  # the end stays readable
        # one state per member: the counts, the glyph and the hatched span follow the turn that is already running
        self.assertEqual(out["caughtUp"]["counts"], ["1 needs you", "1 blocked", "1 failed"])
        self.assertEqual(out["db"], ["db, working", "working", 0])
        self.assertEqual(out["dbQueued"], ["db, queued, 1 queued", "queued", ["sp queued"]])
        self.assertEqual(out["running"]["rows"][:4], ["web/lead", "web/Integration tests 2", "web/ux", "li:web ▸1 idle false"])
        self.assertEqual(out["open"]["rows"][:5], ["web/lead", "web/Integration tests 2", "li:web ▾2 idle true", "web/docs", "web/ux"])
        self.assertEqual((out["all"]["axis"], len(out["all"]["rows"])), ("8 members", 8))
        self.assertEqual((out["blocked"]["rows"], out["blocked"]["counts"][1]), (["web/Integration tests 2"], "1 blocked*"))
        self.assertEqual((out["gone"]["counts"], out["gone"]["axis"]), (["1 needs you", "0 blocked*", "1 failed", "1 queued"], "No members match."))
        self.assertEqual((out["cleared"]["counts"], out["cleared"]["axis"]), (["1 needs you", "1 failed", "1 queued"], "7 of 8 members"))  # web's fold is still open
        self.assertEqual(out["options"], ["Folders", "f:Shop"])
        self.assertEqual((out["folder"]["axis"], out["folder"]["rows"][0]), ("4 members", "web/lead"))
        self.assertEqual(out["moved"]["axis"], "7 of 8 members")
        self.assertEqual(out["arrows"], [["web/Integration tests 2", "api/server"], ["api/server", "web/lead"], ["web/lead", "web/Integration tests 2"]])

    def test_page_live_arrows_show_in_full_for_the_member_pointed_at_or_focused(self):
        import shutil
        if not shutil.which("node"):
            self.skipTest("node not installed")
        page = page_text()
        cut = lambda a, b: page[page.index(a):page.index(b, page.index(a))]
        for part in ('"data-lane": `${t.id}/${m.name}`', 'class: "lv-arrow", "data-from": a, "data-to": b',
                     ".lv-arrow { opacity: .3; } .lv-arrow.on { opacity: 1; }", "\n  lvShown = null; lvMark();\n"):
            self.assertIn(part, page)
        self.assertNotIn("transition", cut("  .lv-arrow {", "  .lv-layer .lv-tick"))
        js = """
const classes = () => { const s = new Set(); return { s, toggle(c, on) { if (on === undefined) throw new Error("toggle needs a boolean"); on ? s.add(c) : s.delete(c); } }; };
const arrow = (from, to) => ({ dataset: { from, to }, classList: classes() }), row = lane => ({ dataset: { lane }, classList: classes() });
let arrows = [arrow("w/lead", "w/bob"), arrow("w/amy", "w/lead"), arrow("w/bob", "w/amy")], rows = ["w/lead", "w/bob", "w/amy", "w/sue"].map(row);
let paints = 0;
const on = {}, box = { contains: f => !!f.inBox, querySelectorAll: s => s === ".lv-arrow" ? (paints++, arrows) : rows, addEventListener: (k, f) => on[k] = f };
const keys = [], document = { activeElement: {}, addEventListener: (k, f) => keys.push(f) }, $ = () => box;
""" + cut("// The arrows are faint", "function drawLive") + """
const at = lane => ({ target: { closest: () => lane ? { dataset: { lane } } : null } });
const lit = () => [arrows.map(a => +a.classList.s.has("on")).join(""), rows.filter(r => r.classList.s.has("peer")).map(r => r.dataset.lane.slice(2)).join(" ")];
const focus = lane => { document.activeElement = { inBox: true, closest: () => lane ? { dataset: { lane } } : null }; on.focusin(); };
const out = [];
box.onpointermove(at("w/lead")); out.push(lit());
box.onpointerover(at(null)); out.push(lit());  // the axis, a team heading
box.onpointerover(at("w/sue")); out.push(lit());  // no messages
box.onpointerleave(); out.push(lit());
keys[0](); focus("w/bob"); out.push(lit());
box.onpointerover(at("w/amy")); out.push(lit());  // a redraw or scroll under a resting pointer: the keyboard keeps it
box.onpointermove(at("w/amy")); out.push(lit());  // the pointer moved: it takes over
box.onpointerdown(); box.onpointerleave(); out.push(lit());  // a clicked bar's focus doesn't stick
keys[0](); document.activeElement = {}; on.focusout(); out.push(lit());  // focus left the lanes
focus("w/bob"); arrows = [arrow("w/lead", "w/bob")]; rows = ["w/lead", "w/bob"].map(row); lvShown = null; lvMark(); out.push(lit());  // a redraw, the same member
box.onpointermove(at("w/lead")); keys[0](); out.push(lit());  // a key that leaves focus in place: back to the focused member
box.onpointermove(at("w/sue")); out.push(lit()); box.onpointerdown(); keys[0](); box.onpointerdown(); out.push(lit());
const before = paints; box.onpointermove(at("w/sue")); box.onpointerover(at("w/sue")); box.onpointerdown(); out.push(paints - before);  // same member: no repaint
console.log(JSON.stringify(out));
"""
        r = subprocess.run(["node", "-e", js], capture_output=True, text=True)
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(json.loads(r.stdout), [["110", "bob amy"], ["000", ""], ["000", ""], ["000", ""], ["101", "lead amy"],
                                                ["101", "lead amy"], ["011", "lead bob"], ["000", ""], ["000", ""], ["1", "lead"],
                                                ["1", "lead"], ["0", ""], ["0", ""], 0])

    def test_page_live_keeps_one_request_and_stops_only_the_cards_turn(self):
        import shutil
        if not shutil.which("node"):
            self.skipTest("node not installed")
        page = page_text()
        cut = lambda a, b: page[page.index(a):page.index(b, page.index(a))]
        js = """
let view = "live", asked = 0, drawn = 0, members = 0, turns = [], release, fail = false, out_tokens = 3100, clock = 1, held = false, free;
Date.now = () => clock;
const drawLive = () => drawn++, lvTurn = u => u, span = () => "a while", time = t => t, poll = f => f, document = { activeElement: null };
const el = (tag, cls, text) => ({ textContent: text, setAttribute() {} });
const h = (tag, p, ...k) => ({ tag, p: p || {}, kids: k, remove() { this.gone = true; }, get disabled() { return this.off ?? this.p.disabled; }, set disabled(v) { this.off = v; } });
let box; const card = { open: false, textContent: "", replaceChildren: (...k) => box = k, showModal() { this.open = true; }, querySelectorAll: () => [] };
const stale = { textContent: "" }, $ = id => id === "lv-stale" ? stale : card;
const api = async url => { if (url === "/api/members") { members++; return [{ name: "bob", turn: 7, out_tokens }]; }
  if (fail) throw new Error("down");
  const d = { teams: [{ id: "web", members: [{ name: "bob", turns }] }] };
  if (held) { held = false; return new Promise(r => free = () => r(d)); }  // an answer that comes late, with what was so then
  return asked++ || release === null ? d : new Promise(r => release = r); };
""" + line_of(page, "const tok =") + line_of(page, "const outTok") + page_assistant(page) + cut("let liveData", "// where a time is") + cut("const lvWhen", "  box.showModal();") + """  box.showModal();
}
""" + cut("function keepFocus", "\n}\n") + """
}
const leave = () => {
""" + line_of(page, '  if (view === "live") poll(loadLive)()') + """
};
(async () => {
  const out = [], tick = () => new Promise(r => setTimeout(r)), stop = () => box.at(-1).kids.at(-1), tokens = () => box.at(-3).textContent || "";
  const state = () => stop().gone ? "gone" : stop().disabled ? "off" : "on", bob = [{ id: "web", name: "Web", members: [] }, { name: "bob" }];
  const one = loadLive(); await loadLive(); out.push(asked);  // the second tick is skipped
  view = "dash"; release({ teams: [] }); await one; out.push(drawn);  // left Live: the answer is ignored
  view = "live"; await loadLive(); out.push(asked, drawn);
  const u = { start: "s1", from: "you", text: "go", end: null };
  for (const last of [u, { ...u, start: "s2" }, { ...u, end: "e" }]) {
    turns = [last]; openTurn(...bob, u); await tick(); out.push(state());
  }
  openTurn(...bob, { ...u, start: null }); out.push(stop());
  // a start further back than the log tail: no Stop, but the tokens; none yet (or Codex): no line
  turns = [{ ...u, start: null }]; openTurn(...bob, turns[0]); await tick(); out.push(tokens());
  out_tokens = null; openTurn(...bob, turns[0]); await tick(); out.push(tokens());
  // the open card follows the polls: the tokens, then the end and outcome, without Stop
  out_tokens = 100; turns = [u]; openTurn(...bob, u); await tick(); out.push(tokens());
  out_tokens = 200; await loadLive(); out.push([tokens(), state()]);
  turns = [{ ...u, end: "s9", outcome: "done" }]; await loadLive(); out.push([box[1].textContent, tokens(), state()]);
  members = 0; await loadLive(); out.push(members);  // a finished turn: its member isn't asked for again
  // no fresh answer for a while: a note, gone with the next one
  const note = () => stale.textContent ? "stale" : "";
  fail = true; const failed = () => loadLive().catch(() => {});
  clock = 1000; await failed(); out.push(note());
  clock = 12000; await failed(); out.push(note());
  fail = false; await loadLive(); out.push(note());
  // leaving Live drops an unanswered poll's clock: no "stale" on the way back
  clock = 20000; fail = true; await failed(); view = "dash"; leave();
  clock = 40000; view = "live"; await failed(); out.push(note()); fail = false; await loadLive();
  // the opening ask answers after a later poll: what the card shows stays
  turns = [u]; held = true; openTurn(...bob, u); await tick();
  turns = [{ ...u, end: "s9", outcome: "done" }]; await loadLive(); free(); await tick(); out.push([box[1].textContent, tokens(), state()]);
  // the turn's start left the log tail under an armed Stop
  turns = [u]; openTurn(...bob, u); await tick(); const armed = state();
  turns = [{ ...u, start: null }]; await loadLive(); out.push([armed, tokens(), state()]);
  // focus, when what had it is gone: the lane, the team's Idle row, the Team filter (all `card` here)
  let keys = []; const got = [];
  card.querySelectorAll = () => keys.map(k => ({ dataset: { k }, focus: () => got.push(k) }));
  card.focus = () => got.push("filter");
  for (keys of [["ln:web/bob", "li:web"], ["li:web"], []]) card.onclose();
  const lane = { dataset: { k: "ln:web/bob" } }; document.activeElement = lane; keys = ["li:web"];
  keepFocus({ contains: () => true, querySelectorAll: card.querySelectorAll }, () => {});
  out.push(got);
  console.log(JSON.stringify(out));
})();
"""
        r = subprocess.run(["node", "-e", js], capture_output=True, text=True)
        self.assertEqual(r.returncode, 0, r.stderr)
        line = "This turn: 3.1k tokens out"  # only on a card whose turn is still the running one
        self.assertEqual(json.loads(r.stdout), [1, 0, 2, 1, "on", "gone", "gone", "", line, "", "This turn: 100 tokens out",
                                                ["This turn: 200 tokens out", "on"], ["s1 to s9, done", "", "gone"], 0, "", "stale", "",
                                                "", ["s1 to s9, done", "", "gone"], ["on", "", "gone"], ["ln:web/bob", "li:web", "filter", "li:web"]])

    def live_server(self):
        """Starts `coteam ui`; returns a get of /api/live?<query> -> (status, body)."""
        with socket.socket() as s:
            s.bind(("127.0.0.1", 0))
            port = s.getsockname()[1]
        server = subprocess.Popen([sys.executable, str(COTEAM), "ui", "--port", str(port)], env=self.env, stdout=subprocess.PIPE, text=True)
        self.addCleanup(server.kill)
        self.assertTrue(select.select([server.stdout], [], [], 20)[0], "coteam ui didn't start")
        server.stdout.readline()

        def get(query=""):
            try:
                with urllib.request.urlopen(f"http://127.0.0.1:{port}/api/live?{query}", timeout=10) as r:
                    return r.status, json.loads(r.read())
            except urllib.error.HTTPError as e:
                return e.code, json.loads(e.read())
        return get

    def test_live_reads_real_turns(self):
        get = self.live_server()

        def lead():
            team, = get()[1]["teams"]
            member, = team["members"]
            return member["turns"]
        for text in ("hello", "FAIL"):
            self.coteam("say", "lead", text)
            self.wait_idle("lead")
        self.slow_turn(self.home)
        self.assertEqual([(t["from"], t["text"], t["outcome"], t["end"] is None) for t in lead()],
                         [("you", "hello", "done", False), ("you", "FAIL", "failed", False), ("you", "SLOW", None, True)])
        self.assertEqual([t.get("to_you") for t in lead()], [True, None, None])
        self.coteam("stop", "lead")
        self.wait_idle("lead")
        last = lead()[-1]
        self.assertEqual((last["outcome"], last["end"] is None), ("stopped", False))
        self.assertEqual([e["outcome"] for e in self.log("lead") if "outcome" in e], ["failed", "stopped"])

    def test_live_reads_fake_logs(self):
        self.coteam("new-team", "old")
        self.coteam("new-team", "bad")
        for name in ("bob", "idle"):
            self.coteam("--team", "main", "hire", name, "--role", "x")
        from datetime import datetime, timedelta, timezone
        now = datetime.now(timezone.utc)
        ago = lambda m: (now - timedelta(minutes=m)).isoformat(timespec="seconds")  # noqa: E731

        def line(m, frm, kind, text, incoming=False, **extra):
            return json.dumps({"ts": ago(m), "from": frm, "kind": kind, "text": text, **({"incoming": True} if incoming else {}), **extra}) + "\n"
        (self.home / "logs" / "lead.jsonl").write_text(
            line(200, "you", "msg", "over before the window", True) + line(199, "lead", "result", "ok")
            + line(120, "you", "msg", "long one\nsecond line", True) + line(50, "lead", "tool", "Bash: x") + line(45, "lead", "result", "ok", to="you")
            + line(44, "coteam", "error", "can't open a terminal: no")  # unrelated: changes nothing
            + line(43, "coteam", "event", "model set to default by you")
            + line(40, "bob", "msg", "from bob", True, sent=ago(44)) + line(39, "lead", "msg", "no result mark")
            + line(30, "bob", "reply", "old log, no mark") + line(29, "coteam", "error", "turn failed: FileNotFoundError: claude")
            + line(20, "you", "msg", "[schedule] daily", True) + line(20, "coteam", "error", "MCP choice may not hold")
            + line(19, "lead", "msg", "fine") + line(18, "lead", "result", "fine")
            + line(15, "you", "msg", "requeued", True) + line(15, "coteam", "error", "no ps: the message is back in the queue; retries")
            + line(10, "you", "msg", "app closed", True) + line(9, "coteam", "event", "stopped: app closed")
            + line(8, "coteam", "event", "daily limit reached (x)")
            + line(7, "you", "msg", "/compact", True) + line(6, "coteam", "event", "context compacted (manual): 9 -> 1 tokens")
            + line(5, "you", "msg", "two results", True) + line(5, "lead", "result", "first") + line(4, "coteam", "error", "a later result failed: x")
            + "not json\n" + '{"ts": "nonsense", "from": "you", "kind": "msg", "text": "x", "incoming": true}\n' + line(1, "you", "msg", "half", True).strip())
        # its turn's start is gone (rotated, or further back than the tail), then it was fired
        (self.home / "logs" / "bob.jsonl").write_text(line(25, "bob", "tool", "Read: a") + line(24, "bob", "result", "ok")
                                                      + line(23, "lead", "msg", "a task", True, sent="soon") + line(22, "bob", "result", "done", to="lead")
                                                      + line(3, "lead", "msg", "waited long", True, sent=ago(61)))
        self.coteam("--team", "main", "fire", "bob")
        (self.home / "logs" / "idle.jsonl").write_text("")
        old = self.root / "teams" / "old" / "logs" / "lead.jsonl"
        old.write_text(line(90, "you", "msg", "before it was archived", True))
        self.coteam("archive", "old")
        (self.root / "teams" / "bad" / "roster.json").write_text("{")
        get = self.live_server()

        status, body = get()
        self.assertEqual(status, 200)
        teams = {t["id"]: t for t in body["teams"]}
        self.assertEqual(set(teams), {"main", "bad"})  # old: archived, nothing in the window
        self.assertEqual((teams["bad"]["unreadable"], teams["bad"]["members"]), (True, []))
        lanes = {m["name"]: m for m in teams["main"]["members"]}
        self.assertEqual(lanes["idle"]["turns"], [])
        self.assertTrue(lanes["bob"]["fired"])
        self.assertNotIn("fired", lanes["lead"])
        self.assertEqual([(t["start"], t["end"], t["from"], t["text"], t["outcome"]) for t in lanes["lead"]["turns"]], [
            (ago(120), ago(45), "you", "long one", "done"),
            (ago(40), ago(39), "bob", "from bob", None),
            (ago(30), ago(29), "bob", "old log, no mark", "failed"),
            (ago(20), ago(18), "you", "[schedule] daily", "done"),
            (ago(10), ago(9), "you", "app closed", "stopped"),
            (ago(7), ago(6), "you", "/compact", "done"),
            (ago(5), ago(4), "you", "two results", "failed")])
        self.assertEqual([t.get("to_you") for t in lanes["lead"]["turns"]], [True] + [None] * 6)
        self.assertNotIn("to_you", lanes["bob"]["turns"][1])  # it answered the lead
        self.assertEqual([(t["start"], t["end"], t["from"], t["text"], t["outcome"]) for t in lanes["bob"]["turns"]],
                         [(None, ago(24), None, None, "done"), (ago(23), ago(22), "lead", "a task", "done"),
                          (ago(3), ago(3), "lead", "waited long", None)])
        self.assertEqual([(m["from"], m["to"], m["team"], m["t"]) for m in body["messages"]],
                         [("bob", "lead", "main", ago(44)), ("bob", "lead", "main", ago(30)), ("lead", "bob", "main", ago(23))])
        self.assertEqual(set(lanes["lead"]["turns"][0]), {"start", "end", "outcome", "from", "text", "to_you"})  # no `sent`

        for query in ("since=180", f"since={int(now.timestamp()) - 180 * 60}"):
            teams = {t["id"]: t for t in get(query)[1]["teams"]}
            self.assertEqual((teams["old"]["archived"], teams["old"]["members"][0]["turns"][0]["text"]), (True, "before it was archived"))
        for query in ("since=0", "since=-5", "since=soon"):
            self.assertEqual(get(query)[0], 400, query)

    def test_live_takes_how_a_turn_ended_from_the_field_not_the_words(self):
        mod, lead = self.live_in_process()

        def turn(text, *lines):
            mod.log("lead", "you", text, incoming=True)
            mod.log("lead", "lead", "Bash: x", "tool")
            for kind, words, extra in lines:
                mod.log("lead", "coteam", words, kind, **extra)
        said = lambda o: {"outcome": o}  # noqa: E731
        turn("failed", ("error", "it broke", said("failed")))
        turn("stopped", ("event", "halted by you", said("stopped")))
        turn("requeued", ("error", "it waits", said("requeued")))
        turn("after", ("error", "the follow-up is lost", said("failed-after")))
        turn("/compact", ("event", "summary made", said("compacted")))
        turn("old line", ("event", "stopped by you", {}))  # from before the field
        turn("unknown value", ("error", "turn failed: x", said("exploded")), ("event", "halted", said(7)))  # member-written: the words count
        turn("says nothing", ("event", "halted by you", said("done")))
        self.assertEqual([(t["text"], t["outcome"]) for t in lead()], [
            ("failed", "failed"), ("stopped", "stopped"), ("after", "failed"), ("/compact", "done"), ("old line", "stopped"),
            ("unknown value", "failed"), ("says nothing", None)])
        self.assertEqual(mod.overview()["today"]["failed"], 2)  # "failed" and "unknown value": not what went wrong after an answer

    def test_live_draws_messages_between_teams(self):
        self.coteam("new-team", "other")
        get = self.live_server()
        self.coteam("--team", "other", "say", "lead", "hi there", COTEAM_TEAM="main", COTEAM_MEMBER="lead")
        self.wait_for(lambda: len(self.calls_list()) == 2, "the other lead's turn, then ours on its answer")
        self.wait_idle("lead")
        self.wait_idle("lead", self.root / "teams" / "other")
        arrows = lambda: sorted((m["from"], m.get("from_team"), m["to"], m["team"]) for m in get()[1]["messages"])
        want = [("lead", "main", "lead", "other"), ("lead", "other", "lead", "main")]
        self.assertEqual(arrows(), want)
        # log lines are member-written: a sender no roster has draws nothing
        ts = get()[1]["now"]
        with (self.home / "logs" / "lead.jsonl").open("a") as f:
            for frm in ("ghost@other", "lead@nowhere", "lead@../other", "lead@", "lead@main", 5):
                f.write(json.dumps({"ts": ts, "from": frm, "kind": "msg", "text": "x", "incoming": True}) + "\n")
        self.assertEqual(arrows(), want)
        # a roster that is valid JSON of the wrong shape: its team's arrows go, the page still loads
        (self.root / "teams" / "other" / "roster.json").write_text("null")
        self.assertEqual(arrows(), [])

    def test_live_message_time_is_when_it_was_sent(self):
        from datetime import datetime, timedelta, timezone
        sent = (datetime.now(timezone.utc) - timedelta(minutes=5)).isoformat(timespec="seconds")
        self.coteam("hire", "bob", "--role", "x")
        (self.home / "queue" / "lead.jsonl").write_text(json.dumps({"id": "1", "ts": sent, "from": "bob", "kind": "msg", "text": "hi"}) + "\n")
        get = self.live_server()  # its start resumes the queue
        self.wait_for(lambda: len(self.calls_list()) == 3, "lead's turn, bob's on the reply, lead's on bob's answer")
        self.wait_idle("lead")
        body = get()[1]
        first, _ = [(m["from"], m["to"], m["t"]) for m in body["messages"] if m["to"] == "lead"]
        self.assertEqual(first, ("bob", "lead", sent))
        turn, _ = next(m["turns"] for m in body["teams"][0]["members"] if m["name"] == "lead")
        self.assertGreater(turn["start"], sent)

    def test_live_shows_a_crash_after_output_as_failed(self):
        mod, lead = self.live_in_process()

        def crash(name, msg):
            mod.log(name, msg["from"], msg["text"], msg["kind"], incoming=True)
            mod.log(name, name, "Bash: test", "tool")
            raise OSError("disk gone")
        (self.home / "queue" / "lead.jsonl").write_text(json.dumps({"from": "you", "kind": "msg", "text": "go"}) + "\n")
        with unittest.mock.patch.object(sys.modules["coteam_lib.turns"], "run_turn", crash):
            mod.drain("lead")
        turn, = lead()
        self.assertEqual((turn["text"], turn["outcome"]), ("go", "failed"))
        self.assertEqual(self.log("lead")[-1]["outcome"], "failed")

    def test_live_keeps_a_finished_turn_closed_while_the_drainer_is_busy(self):
        mod, lead = self.live_in_process()
        for text, answered in (("empty answer", False), ("answered", True)):
            mod.log("lead", "you", text, incoming=True)
            mod.log("lead", "lead", "Bash: x", "tool")
            if answered:
                mod.log("lead", "lead", "ok", "result", to="you")
            with mod.locked("lead.run"):  # the drainer, looking at other members' queues
                last = lead()[-1]
            self.assertEqual((last["outcome"], last["end"] is None), ("done" if answered else None, False), text)
        with mod.locked("lead.run"):  # its CLI is still there (waiting on a background command): running
            mod.run_file("lead.pid").write_text(f"{os.getpid()}\n")
            last = lead()[-1]
        self.assertEqual((last["outcome"], last["end"]), (None, None))


if __name__ == "__main__":
    unittest.main()
