"""Topics, filing and moves: python3 tests/par.py -k test_topics."""
# Before you change this, read docs/dev/tests.md and docs/dev/topics.md.
from base import *


class TopicsTest(CoteamTest):
    def test_page_chat_topics_marks_queue_and_names(self):
        # the topic tabs' data under node; the strip, menus and bars are checked in headless Chrome
        import shutil
        if not shutil.which("node"):
            self.skipTest("node not installed")
        src = page_text()
        cut = lambda a, b: src[src.index(a):src.index(b)]
        js = r"""
let team = "t", current = "lead", topic = "", view = "team", tab = "chat", next = 1, loadingLog = true, seen = {}, sent = [], opened = [];  // a log poll in flight hides nothing
const members = [{ name: "lead", busy: true, topics: [{ id: "a", name: "Design", answers: ["2"], queued: 0, running: false }, { id: "b", name: "Bugs", queued: 1, running: true }] }];
const markSeen = (t, n, ts) => { if (ts && (seen[`${t}/${n}`] || "") < ts) seen[`${t}/${n}`] = ts; }, localStorage = { setItem() {}, getItem: () => null };
const st = s => s, h = (tag, props, ...kids) => ({ tag, props, kids: kids.filter(Boolean), setAttribute() {} }), el = (tag, cls, text) => h(tag, { class: cls }, text);
const log = { offsetParent: true, children: [] }, els = { log, msg: { focus() {} } };
const $ = id => els[id] ||= { dataset: {}, contains: () => false, querySelector: () => null, replaceChildren(...k) { this.kids = k; } };
const document = {}, guard = f => f, attached = s => [s, []], attachment = s => s, nameOf = s => "Lead", time = () => "T";
const api = async (url, body) => { sent.push(body); return { id: "n" }; }, loadMembers = async () => {}, drawTopics = () => {};
const openChat = (name, id) => { topic = id; opened.push(id); };
let reopened = []; const openAsks = b => reopened.push(b._e.topic || ""), settleChoices = () => {}, loadQueue = async () => {};
""" + cut("const TOPICS", "function startNaming") + cut("const focusTab", "// The menu is a popover") + cut("let queueOpen", "async function loadQueue") + r"""
(async () => {
  const [a, b] = members[0].topics, marks = () => [tpCount(a), tpCount(b), tpMark(a), tpMark(b)], out = [marks()];
  // a question in Design (and an answered one in Bugs): needs-you on Design only; the members poll reads nothing
  log.children = [{ _choices: [], _e: { topic: "a" } }, { _choices: [], _closed: true, _e: { topic: "b" } }];
  noteAsks(); out.push(marks());
  openTopic("b"); log.children = []; noteAsks(); out.push([marks()[2], savedTab("lead"), savedTab("qa")]);  // a tab not loaded keeps its mark
  openTopic("a"); noteAsks(); out.push(marks()[2]);  // loaded, and no open question any more
  // the queue strip: All lists everything and says where each goes, a topic only its own and what it waits for
  queueOpen = true;
  const items = [{ from: "you", ts: "1", text: "x", topic: "a" }, { from: "you", ts: "2", text: "y", topic: "b" }, { from: "qa", ts: "3", text: "z" }];
  const text = n => typeof n === "string" ? n : (n?.kids || []).map(text).join("");
  for (const id of ["", "a"]) { topic = id; drawQueue(items); out.push(els.queue.kids.map(text)); }
  topic = ""; opened = [];
  // a new name: one request for two Enters, the topic is shown at once and opened; a rename; an empty name cancels
  naming = { id: "" }; tpInput = { value: " New one " }; await Promise.all([saveName(), saveName()]);
  out.push([sent.splice(0), opened.splice(0), members[0].topics.at(-1).name, naming]);
  naming = { id: "a" }; tpInput = { value: "Looks" }; await saveName();
  naming = { id: "a" }; tpInput = { value: "  " }; await saveName(); await setClosed("a", true);
  out.push([sent.slice(), a.name, naming]);
  // removing a queued answer: only its topic's question opens again, and nothing if the chat changed meanwhile
  topic = ""; queueOpen = true;
  const ask = id => ({ _quote: "> q", _e: { topic: id } }), remove = () => els.queue.kids[1].kids[0].kids.find(k => k.tag === "button").props.onclick();
  for (const leave of [false, true]) {
    log.children = [ask("a"), ask("b"), ask()]; reopened = []; current = "lead";
    drawQueue([{ from: "you", ts: "1", text: "> q yes", topic: "b" }]);
    const gone = remove(); if (leave) current = "qa"; await gone; out.push(reopened);
  }
  console.log(JSON.stringify(out));
})();
"""
        out = json.loads(subprocess.run(["node", "-e", js], capture_output=True, text=True, check=True).stdout)
        start, asked, elsewhere, loaded, in_all, in_topic, created, renamed, removed, left = out
        self.assertEqual([removed, left], [["b"], []])
        self.assertEqual(start, [1, 0, None, "working"])
        self.assertEqual(asked, [1, 0, "needs", "working"])
        self.assertEqual(elsewhere, ["needs", "b", ""])
        self.assertIsNone(loaded)
        self.assertEqual(in_all[0], "▾3 queued")
        self.assertEqual([("in Design" in in_all[1]), ("in Bugs" in in_all[1])], [True, True])
        self.assertEqual(in_topic[0], "▾1 queued here · waits until Lead finishes its turn in Bugs")
        self.assertEqual(created, [[{"member": "lead", "name": "New one"}], ["n"], "New one", None])
        self.assertEqual(renamed, [[{"id": "a", "name": "Looks"}, {"id": "a", "closed": True}], "Looks", None])

    def test_page_chat_topics_unread_count(self):
        # answers newer than what the tab or All has shown; a topic the page just made has none
        import shutil
        if not shutil.which("node"):
            self.skipTest("node not installed")
        src = page_text()
        cut = lambda a, b: src[src.index(a):src.index(b)]
        js = r"""
const team = "t", current = "lead", h = (tag, props, text) => [props["aria-label"], text];
let seen = { "t/lead/a": "05#01" };
""" + cut("// A topic's read mark", "const tpMark = x") + cut("const tpBadge", "function openTopic") + r"""
const times = n => Array.from({ length: n }, (_, i) => String(40 - i));
const out = [tpCount({ id: "a", answers: ["07", "06", "05", "04"] }), tpCount({ id: "b", answers: ["07", "05"] }), tpCount({ id: "c" })];
// two answers in one second are two: the mark says how many of that second were read
out.push(tpCount({ id: "a", answers: ["05", "05", "04"] }), tpCount({ id: "a", answers: ["06", "05", "05"] }), tpMarkAt(["07", "07", "05"]), unreadTimes(["07", "07", "05"], "07#02").length);
out.push(tpBadge(tpCount({ id: "a", answers: times(19) })), tpBadge(tpCount({ id: "a", answers: times(20) })), tpBadge(0));
seen = null; out.push(tpCount({ id: "a", answers: ["9"] }));
console.log(JSON.stringify(out));
"""
        out = json.loads(subprocess.run(["node", "-e", js], capture_output=True, text=True, check=True).stdout)
        self.assertEqual(out, [2, 2, 0, 1, 2, "07#02", 0, ["19 unread", "19"], ["20+ unread", "20+"], None, 0])

    def test_page_chat_topics_unread_count_on_all(self):
        # answers with no topic, seen from a topic tab; opening All reads them
        import shutil
        if not shutil.which("node"):
            self.skipTest("node not installed")
        src = page_text()
        cut = lambda a, b: src[src.index(a):src.index(b)]
        js = r"""
const T = n => `2026-12-14T10:00:${String(n).padStart(2, "0")}+00:00`;
let team = "t", current = "lead", topic = "a", oldest = 0, seen = { "t/lead": T(9) };
const m = { name: "lead", state: "active", topics: [{ id: "a", answers: [] }], answers: [T(10), T(5)] };
const members = [m], teamOf = () => ({}), topicsOf = () => m.topics, topicOf = () => m.topics[0];
const markSeen = (t, n, ts) => { if (ts && (seen[`${t}/${n}`] || "") < ts) seen[`${t}/${n}`] = ts; };
const log = { offsetParent: true, children: [{ _answer: T(40) }] }, $ = () => log, nodeEntry = () => ({ ts: T(30) });
""" + line_of(src, "const readOnly") + cut("// A topic's read mark", "const tpMark = x") + cut("function readLog", "const unreadLine") + r"""
const load = () => {
""" + line_of(src, "  const all = {") + line_of(src, "  const known = (topic ?") + r"""  readTopics(known); readLog();
};
const sec = v => v && v.replace(/2026-12-14T10:00:(\d\d)\+00:00/, "$1");
const at = () => [allCount(m), sec(seen["t/lead/all"]), sec(seen["t/lead"])];
const out = [at()];  // the first time: what the member's mark passed is read, its own result a second later too
m.answers = [T(20), T(10), T(5)]; load(); out.push(at());  // a topic tab reads neither, nor moves the member's mark past them
seen["t/lead"] = T(25); out.push(at());  // the member's mark moving on anyway doesn't read it
topic = ""; oldest = 1; load(); out.push(at());  // All: not while it is above the drawn window
oldest = 0; load(); out.push(at());  // Show older got there
seen = {}; out.push(at()[0]);  // never read: all of them
// first seen with two unread answers, on a topic with a newer one: opening it hides neither
seen = { "t/lead": T(9) }; topic = "a"; m.answers = [T(21), T(20), T(5)]; m.topics[0].answers = [T(30)]; load(); out.push(at());
seen = { "t/lead": T(9) }; m.answers = [T(11)]; out.push(at()[0]);  // two seconds after the read message: a later turn's
seen = { "t/lead": T(9) }; m.answers = []; out.push(at()); m.answers = [T(50)]; out.push(at()[0]);
seen = {}; m.state = "fired"; out.push(at()); m.state = "active"; m.topics = []; out.push(at());  // nothing to start a mark from
console.log(JSON.stringify(out));
"""
        out = json.loads(subprocess.run(["node", "-e", js], capture_output=True, text=True, check=True).stdout)
        self.assertEqual(out, [[0, "10#01", "09"], [1, "10#01", "09"], [1, "10#01", "25"], [1, "10#01", "25"], [0, "20#01", "40"], 3,
                               [2, "05#01", "09"], 1, [0, "0", "09"], 1, [0, None, None], [0, None, None]])
        self.assertIn('"All", topic ? tpBadge(allCount(m)) : null)', src)

    def test_page_chat_topics_focus_moves_to_more(self):
        # drawTopics under node with a strip 40 px a child: the focused tab moves into More on a narrower strip, More takes the focus
        import shutil
        if not shutil.which("node"):
            self.skipTest("node not installed")
        src = page_text()
        cut = lambda a, b: src[src.index(a):src.index(b)]
        js = r"""
let team = "t", current = "lead", topic = "", width = 1000, seen = {}, replyTo = null;
const members = [{ name: "lead", topics: [{ id: "a", name: "A", last: "1" }, { id: "b", name: "B", last: "2" }] }];
const document = {}, CSS = { escape: s => s }, localStorage = { setItem() {}, getItem: () => null };
const node = (props = {}) => ({ props, kids: [], dataset: { f: props["data-f"] }, classList: { toggle() {} }, firstElementChild: {}, lastElementChild: {},
  focus() { document.activeElement = this; }, remove() { strip.kids = strip.kids.filter(k => k !== this); }, replaceChildren(...k) { this.kids = k; }, querySelectorAll: () => [{}, {}] });
const h = (tag, props) => node(props || {}), el = h, st = () => null, readOnly = () => false, composerCheck = () => {}, teamOf = () => null, nameOf = s => s, pinWhen = s => s;
const strip = Object.assign(node(), { contains: n => strip.kids.includes(n), querySelector: s => strip.kids.find(k => s === `[data-f="${k.props["data-f"]}"]`) || null });
Object.defineProperty(strip, "clientWidth", { get: () => width }); Object.defineProperty(strip, "scrollWidth", { get: () => strip.kids.length * 40 });
const els = { topics: strip }, $ = id => els[id] ||= node();
""" + cut("const TOPICS", "function openTopic") + cut("// A closed topic takes nothing", '$("tp-new").onclick') + r"""
const tabs = () => strip.kids.map(k => k.props["data-f"]), out = [];
drawTopics(); strip.querySelector('[data-f="a"]').focus();
for (width of [999, 170, 998]) { drawTopics(); if (width === 998) out.push(document.activeElement.props["data-f"]); else out.push([tabs(), document.activeElement.props["data-f"]]); }
// one topic, never opened: 1 px of WebKit's rounding under zoom keeps its tab, a real overflow doesn't
members[0].topics.length = 1; for (width of [159, 158]) { drawTopics(); out.push(tabs()); }
console.log(JSON.stringify(out));
"""
        out = json.loads(subprocess.run(["node", "-e", js], capture_output=True, text=True, check=True).stdout)
        self.assertEqual(out, [[["all", "a", "b", "more", "new"], "a"], [["all", "b", "more", "new"], "more"], "a",
                               ["all", "a", "more", "new"], ["all", "more", "new"]])

    def test_page_chat_topics_naming_field(self):
        # New topic and Rename type into a field that looks like a tab: no box or ring of its own, one underline as wide as it
        css = (ROOT / "app.css").read_text()
        rule = re.search(r"^  \.tp input \{(.*)\}$", css, re.M)[1]
        for d in ("border: 0;", "background: none;"):
            self.assertIn(d, rule)
        self.assertNotIn("outline", rule)  # forced colors would paint it as a box on a field without focus
        self.assertIn(".tp input:focus { outline: 2px solid transparent; outline-offset: -2px; }", css)
        self.assertIn(".tp:has(input) { padding: 0; }", css)
        self.assertIn(".tp:has(input:not(:focus)) { border-bottom-color: var(--muted); }", css)

    def test_page_chat_topics_forced_colors_underline(self):
        # forced colors paint a transparent border: the tabs that aren't open take the page's colour, so only the open one is marked
        css = (ROOT / "app.css").read_text()
        self.assertIn("@media (forced-colors: active) { .tp:not(.on) { border-bottom-color: Canvas; } }", css)

    def test_page_chat_moved_messages(self):
        # a message filed into another topic (by the member, or moved by the human): the mark where it is now, a stub where it was sent, the
        # Move menu, `fixed` on a Reply, the log read again when /api/members' moves changes, and the voice answer of a turn that went elsewhere
        import shutil
        if not shutil.which("node"):
            self.skipTest("node not installed")
        src = page_text()
        row = src[src.index("const menuRow"):].split("\n")[0]
        js = chat_log_js(src).replace("const api = async", "let api = async") + row + r"""
Object.assign($("tp-menu"), { matches: () => menuOpen, hidePopover() { menuOpen = false; } });
let menuOpen = false, picked = false, menu = [];
const getSelection = () => ({ isCollapsed: !picked, anchorNode: log.children[0] }), fillMenu = (b, items) => { menu = items; };
N.prototype.closest = function (sel) { for (let n = this; n; n = n.parent) if (n.cls.split(" ").includes(sel.slice(1))) return n; return null; };
N.prototype.getBoundingClientRect = function () { const t = boxes().indexOf(this) * 50 - log.scrollTop; return { top: t, bottom: t + 50 }; };
let RAW = [], MOVES = {}, hold = null, failWhole = false; const urls_ = [], posts = [];
const held = () => { let free; hold = new Promise(ok => free = ok); return free; };  // the next log request answers when this is called
const mem = () => members[0];
const serve = tid => RAW.flatMap(e0 => {  // the server's read_log for these lines
  const mv = MOVES[e0.turn], was = e0.topic || "", now = mv ? mv.topic : was, e = { ...e0 };
  if (mv) { delete e.topic; if (now) e.topic = now; if (e.incoming && now !== was) e.filed = { by: mv.by, from: was || null, to: now || null }; }
  if (tid && was === tid && now !== tid && e.incoming) { delete e.filed; e.moved = { to: now || null, by: mv.by }; return [e]; }
  return !tid || now === tid ? [e] : [];
});
api = async (url, body) => {
  if (url === "/api/move") { posts.push(body); MOVES[body.turn] = { topic: body.topic, by: "you" }; mem().moves++; return {}; }
  if (url === "/api/say") { posts.push(body); return body.text === "hi" ? {} : { turn: "T" + (body.text.match(/\d+$/) || [body.text.slice(-1)])[0] }; }
  if (!url.startsWith("/api/log/")) return {};
  urls_.push(url);
  if (failWhole && !url.includes("topic=")) throw new Error("down");
  const q = new URLSearchParams(url.split("?")[1]), all = serve(q.get("topic")), limit = +(q.get("limit") || 0), before = q.has("before") ? Math.min(+q.get("before"), all.length) : all.length, start = limit > 0 ? Math.max(0, before - limit) : +(q.get("after") || 0);
  const res = { entries: all.slice(start, before), next: all.length, start };  // the server's snapshot, which a held request keeps while the log goes on
  const gate = hold; hold = null;
  if (gate) await gate;
  return res;
};
const you = (n, text, t) => ({ ts: "t" + n, from: "you", kind: "msg", text, turn: "T" + n, incoming: true, topic: t });
const lead = (n, text, t, more = {}) => ({ ts: "t" + n + "b", from: "lead", kind: "msg", text, turn: "T" + n, topic: t, ...more });
const tool = (n, t) => ({ ts: "t" + n + "a", from: "lead", kind: "tool", text: "Bash ls", turn: "T" + n, topic: t });
members = [{ name: "lead", moves: 1, topics: [{ id: "a", name: "Design" }, { id: "b", name: "Bugs" }, { id: "c", name: "Done", closed: "x" }] }];
const rows = () => boxes().map(b => b._stub ? "stub: " + b.textContent : b.cls.includes("tools") ? "tools" : b.cls.includes("older") ? "older" : b.querySelector(".who")?.textContent + ": " + b.kids.filter(k => typeof k !== "string" && !k.cls.match(/meta|acts|filed|thumbs/)).map(k => k.textContent).join(""));
const open = async id => { topic = id; log.kids = []; next = 0; oldest = 0; lastIn = null; pinned = true; unseen = false; logKey = id ? "t/lead/" + id : "t/lead"; movesSeen.clear(); heardSeq = -1; await loadLog(); };
const out = {};
(async () => {
  RAW = [you(1, "old q", "a"), lead(1, "old a", "a"), you(2, "fix the login", "a"), tool(2, "a"), lead(2, "on it", "a")];
  await open("a");
  const first = boxes();
  out.drawn = [rows(), first.map(b => !!b.querySelector?.(".mv-btn")), first.map(b => !!b.querySelector?.(".filed"))];  // Move: your sent messages only
  const scratch = h("div"); draw([{ ts: "x1", from: "you", kind: "msg", text: "no turn" }, { ts: "x2", from: "you", kind: "msg", text: "no incoming", turn: "Tx" }, { ts: "x3", from: "you", kind: "msg", text: "ok", turn: "Ty", incoming: true }], scratch, "lead", "t", []);
  out.moveBtn = scratch.children.map(b => !!b.querySelector(".mv-btn"));  // an older log has no turn to move by
  // old server: no moves number, so no reread however the log changed
  mem().moves = undefined; urls_.length = 0; MOVES.T2 = { topic: "b", by: "auto" }; await loadLog(); out.old = [rereadable(), urls_.splice(0)];
  // the member filed turn 2 into Bugs; the members list brings the new number
  mem().moves = 2; urls_.length = 0; movesSeen.set(logKey, 1);
  picked = true; await loadLog(); out.selected = [urls_.length, rows().length];  // a text selected in the log: not now
  picked = false; menuOpen = true; await loadLog(); out.menuOpen = [urls_.length, rows().length]; menuOpen = false;  // the Move menu open: not now
  await loadLog();
  const now = boxes();
  out.stub = [rows(), urls_[0], now[0] === first[0] && now[1] === first[1], unseen, !now[2].querySelector(".acts"), !now[2].querySelector(".reply-btn"), now[2].querySelector(".link")?.textContent];
  urls_.length = 0; await loadLog(); out.settled = [urls_.slice(), rows().length];  // read once, then quiet until it changes again
  // the same message in Bugs, and in All
  await open("b"); out.bugs = [rows(), boxes()[0].querySelector(".filed").textContent];
  MOVES.T1 = { topic: "", by: "you" }; mem().moves++; await open("");
  out.all = [boxes().map(b => b.querySelector?.(".filed")?.textContent || null), rows().length];
  // the Move menu of a message that is in Design now: No topic and the open topics, a closed one only where it is; ✓ where it is
  MOVES = {}; mem().moves = 5; await open("a");
  const mine = boxes()[2]._e; let n;
  boxes()[2].querySelector(".mv-btn").props.onclick({ currentTarget: boxes()[2] });
  out.menu = menu.map(r => r.textContent);
  await menu[3].props.onclick(); await menu[2].props.onclick(); await menu[1].props.onclick();  // Bugs, then Design (already: nothing), then No topic
  out.moves = posts.splice(0);
  // a Reply is `fixed`, a message from the composer not
  draftKey = "t/lead/a"; pending = []; $("msg").value = "plain"; await sendMessage();
  replyTo = { who: "Lead", text: "on it", topic: "a" }; $("msg").value = "reply"; await sendMessage();
  out.say = posts.splice(0).map(p => [p.text.split("\n").at(-1), p.topic, p.fixed ?? null]);
  await new Promise(r => setTimeout(r, 20));  // what sendMessage left running
  // a Reply with only a file is fixed too
  posts.length = 0; draftKey = "t/lead/a"; pending = []; replyTo = { who: "Lead", text: "on it", topic: "a" }; $("msg").value = ""; pending = [{ name: "f.txt", size: 1 }]; b64 = async () => "";
  await sendMessage(); out.fileReply = posts.splice(0).map(p => [p.text, p.fixed ?? null]);
  // a reader scrolled up stays on the message they were reading while what is above it is redrawn
  await new Promise(r => setTimeout(r, 20));
  RAW = [you(1, "old q", "a"), lead(1, "old a", "a"), you(2, "fix the login", "a"), tool(2, "a"), lead(2, "on it", "a")]; MOVES = {};
  await open("a"); pinned = false; log.scrollTop = 100; MOVES.T1 = { topic: "b", by: "auto" }; mem().moves++; await loadLog();
  out.scroll = [log.scrollTop, pinned, unseen, rows()];
  // a reread whose answer comes after Show older loaded the lines above it: dropped, the older lines and the lack of a button stay
  RAW = Array.from({ length: 115 }, (_, i) => [you(100 + i, "q" + i, "a"), lead(100 + i, "a" + i, "a")]).flat(); MOVES = {}; mem().moves = 1;  // 230 lines
  await open("a"); const drawn0 = rows().length, firstRow = rows()[0];
  MOVES.T214 = { topic: "b", by: "auto" }; mem().moves++;
  let free = held(); const reread = loadLog(); await older(); const paged = rows().length; free(); await reread;
  out.late = [firstRow, drawn0, paged, rows().length, rows()[0], urls_.at(-1)];
  await loadLog(); out.late.push(rows().length, rows().at(-1));  // the next poll reads it again, from the first line now
  // the other way round: Show older's request is out, a turn in the lines it brings is moved and the reread done, then it answers: its
  // lines are older than the moves the page has now, so they are asked for again, and the click is not lost
  RAW = Array.from({ length: 115 }, (_, i) => [you(100 + i, "q" + i, "a"), lead(100 + i, "a" + i, "a")]).flat(); MOVES = {}; mem().moves = 1;
  await open("a"); urls_.length = 0; free = held(); const click = older();
  MOVES.T100 = { topic: "b", by: "auto" }; mem().moves++; await loadLog(); free(); await click;
  out.back = [rows().slice(0, 2), rows().length, rows().includes("lead: a0"), urls_.filter(u => u.includes("before=")).length, !log.querySelector(":scope > .older")];
  // a selection or the Move menu begun while a reread is out: its answer is dropped, the next poll draws it
  for (const hold_ of ["pick", "menu"]) {
    RAW = [you(1, "q1", "a"), lead(1, "a1", "a"), you(2, "q2", "a"), lead(2, "a2", "a")]; MOVES = {}; mem().moves = 1; await open("a");
    MOVES.T2 = { topic: "b", by: "auto" }; mem().moves++;
    free = held(); const re = loadLog(); picked = hold_ === "pick"; menuOpen = hold_ === "menu"; free(); await re;
    out["held_" + hold_] = [rows()]; picked = menuOpen = false; await loadLog(); out["held_" + hold_].push(rows());
  }
  // a reread blocked by a selection: an ordinary poll doesn't mark the answer moved into this topic as read before it is drawn
  RAW = [you(1, "q1", "a"), lead(1, "a1", "a"), you(2, "q2", "b"), lead(2, "a2", "b")]; MOVES = {}; mem().moves = 1; members[0].topics[0].answers = []; delete seen["t/lead/a"]; await open("a");
  MOVES.T2 = { topic: "a", by: "you" }; mem().moves++; members[0].topics[0].answers = ["t2b"];
  next = 99;  // the server's line numbers: this turn's lines are older than the last one read, so the tail has nothing of them
  picked = true; await loadLog(); out.unread = [seen["t/lead/a"] ?? null, rows().length]; picked = false; await loadLog(); out.unread.push(seen["t/lead/a"], rows().length);
  // a stub clicked, another chat opened while the topic loads: the jump is the first chat's, so it stops
  RAW = [you(1, "q1", "a"), lead(1, "a1", "a"), you(2, "q2", "a"), lead(2, "a2", "a")]; MOVES = { T2: { topic: "b", by: "auto" } }; mem().moves = 7; await open("a");
  const stub = boxes().find(b => b._stub)._stub; urls_.length = 0; free = held(); const jump = showMoved(stub);
  current = "other"; topic = "z"; openSeq++; next = 1; free(); await jump; log.kids = [];
  out.jump = [topic, urls_.filter(u => u.includes("before=")).length]; current = "lead";
  console.log(JSON.stringify(out));
})();
"""
        r = subprocess.run(["node", "-e", js], capture_output=True, text=True, timeout=60)
        self.assertEqual(r.returncode, 0, r.stderr)
        out = json.loads(r.stdout)
        # Move on the human's own sent messages only; no mark on a message that was not moved
        self.assertEqual(out["drawn"][1:], [[True, False, True, False, False], [False] * 5])
        self.assertEqual(out["moveBtn"], [False, False, True])
        # an older server (no moves number) never reads again; a selection or the open Move menu defers it (an ordinary poll only)
        self.assertEqual(out["old"], [False, ["/api/log/lead?after=5&topic=a"]])
        self.assertEqual((out["selected"], out["menuOpen"]), ([1, 5], [2, 5]))
        # then the log is read from its first line, the lines before the move stay the same nodes, the moved turn is one stub (no acts, no
        # Reply) that names the topic it went to, with nothing counted unread, and the next poll goes back to after=
        self.assertEqual(out["stub"], [["you: ", "lead: ↳ you: old q", "stub: fix the login ↪ moved to Bugs"], "/api/log/lead?after=3&topic=a", True, False, True, True, "Bugs"])
        self.assertEqual(out["settled"], [["/api/log/lead?after=3&topic=a"], 3])
        # the mark: in the topic it went to, and in All where it names both
        self.assertEqual(out["bugs"], [["you: ", "tools", "lead: ↳ you: fix the login"], "Filed here automatically · from Design"])
        self.assertEqual([x for x in out["all"][0] if x], ["Moved to No topic by you · from Design", "Filed in Bugs automatically · from Design"])
        # the Move menu: No topic and the open topics (the closed one hidden), a check where it is; a move to where it is posts nothing
        self.assertEqual(out["menu"], ["Move to", "No topic", "✓Design", "Bugs"])
        self.assertEqual(out["moves"], [{"name": "lead", "turn": "T2", "topic": "b"}, {"name": "lead", "turn": "T2", "topic": ""}])
        # only a Reply is `fixed`
        self.assertEqual(out["say"], [["plain", "a", None], ["reply", "a", True]])
        self.assertEqual(out["fileReply"], [["", True]])  # a Reply with a file only is fixed too
        # the answer of a request that the page has moved on from is dropped, the next poll tries again: Show older loaded lines above it
        # (they stay, with no button), a selection or the Move menu begun meanwhile, another chat opened under a stub's jump
        self.assertEqual(out["late"], ["older", 201, 230, 230, "you: ", "/api/log/lead?limit=200&before=30&topic=a", 229, "stub: q114 ↪ moved to Bugs"])
        self.assertEqual(out["back"], [["stub: q0 ↪ moved to Bugs", "you: "], 229, False, 2, True])
        keep, drawn = ["you: ", "lead: ↳ you: q1", "you: ", "lead: ↳ you: q2"], ["you: ", "lead: ↳ you: q1", "stub: q2 ↪ moved to Bugs"]
        self.assertEqual((out["held_pick"], out["held_menu"]), ([keep, drawn], [keep, drawn]))
        self.assertEqual(out["unread"], [None, 2, "t2b#01", 4])  # not marked read before the moved-in answer is drawn
        self.assertEqual(out["jump"], ["z", 0])
        # the reader's place: the message at the top stays there (here one line higher, as the answer above it went)
        self.assertEqual(out["scroll"][:3], [50, False, False])

    def test_page_chat_topics_closed_reply(self):
        # a closed topic takes nothing: on its tab, and for a reply from All to one of its messages
        import shutil
        if not shutil.which("node"):
            self.skipTest("node not installed")
        src = page_text()
        js = r"""
let team = "t", current = "lead", topic = "", replyTo = null;
const members = [{ name: "lead", topics: [{ id: "a", name: "Design", closed: "1" }, { id: "b", name: "Bugs", closed: null }] }];
const node = () => ({ hidden: null, cls: {}, firstElementChild: {}, classList: { toggle(c, on) { this.o[c] = on; } } }), els = {};
const $ = id => els[id] ||= (n => (n.classList.o = n.cls, n))(node());
const topicOf = id => members[0].topics.find(x => x.id === id), readOnly = () => false, teamOf = () => null, pinWhen = s => s;
const plugEmit = () => {}, plugLeave = () => {}, composerCheck = () => {};
""" + src[src.index("// A closed topic takes nothing"):src.index("// The tabs under the chat's head")] + r"""
const out = [], see = () => { drawShut(); out.push([els.say.cls.shut, els.say.cls.byreply, els["tp-cancel"].hidden, els["tp-shut"].firstElementChild.textContent]); };
see(); replyTo = { topic: "a" }; see(); replyTo = { topic: "b" }; see(); replyTo = null; topic = "a"; see();
console.log(JSON.stringify(out));
"""
        out = json.loads(subprocess.run(["node", "-e", js], capture_output=True, text=True, check=True).stdout)
        self.assertEqual(out, [[False, False, True, ""], [True, True, False, "\u201cDesign\u201d is closed; reopen it to send this reply."],
                               [False, False, True, ""], [True, False, True, "Closed 1. Its messages stay in All; reopen it to write here."]])

    def test_topics_create_rename_close(self):
        self.coteam("hire", "bob", "--role", "x")
        self.background_api()
        self.assertEqual(next(m for m in self.get_api("/api/members") if m["name"] == "lead")["topics"], [])
        a = self.new_topic("  Deploy\n plan ")
        self.assertRegex(a, "^[0-9a-f]{8}$")
        t = self.lead_topics()[a]
        self.assertEqual((t["name"], t["member"], t["closed"], t["queued"], t["running"], t["answered"]), ("Deploy plan", "lead", None, 0, False, None))
        self.assertEqual(t["last"], t["created"])
        for body in ({"member": "lead"}, {"member": "lead", "name": " "}, {"member": "lead", "name": "x" * 81}, {"member": "nobody", "name": "x"},
                     {"member": "../lead", "name": "x"}, {"name": "x"}, {"id": "00000000", "name": "x"}, {"id": a, "name": ""}, {"id": a, "closed": "false"}):
            self.assertEqual(self.post("/api/topic", body)[0], 400, body)
        self.assertEqual(self.post("/api/topic", {"id": a, "name": "Release", "closed": True}), (200, {"ok": True, "id": a}))
        self.assertEqual(self.lead_topics()[a]["name"], "Release")
        self.assertTrue(self.lead_topics()[a]["closed"])
        self.assertEqual(self.post("/api/say", {"name": "lead", "text": "hi", "topic": a, "files": [{"name": "a.txt", "data": ""}]}),
                         (400, {"error": "reopen the topic first"}))
        self.assertFalse((self.home / "uploads").exists())
        self.assertEqual(self.post("/api/topic", {"id": a, "closed": False})[0], 200)
        self.assertEqual((self.lead_topics()[a]["name"], self.lead_topics()[a]["closed"]), ("Release", None))
        # a topic belongs to one chat: say refuses another's and an unknown one, and keeps nothing
        files = [{"name": "a.txt", "data": ""}]
        for body in ({"name": "bob", "text": "hi", "topic": a}, {"name": "lead", "text": "hi", "topic": "00000000", "files": files},
                     *({"name": "lead", "text": "hi", "topic": v} for v in (1, 0, False, "", [], {}))):
            self.assertEqual(self.post("/api/say", body), (400, {"error": "no such topic in this chat"}), body)
        self.assertFalse((self.home / "uploads").exists())
        self.assertEqual(self.post("/api/say", {"name": "lead", "text": "plain", "topic": None})[0], 200)  # null is no topic, like no key
        self.wait_idle("lead")
        # the list's lock is beside it: one in the team folder could be swapped, and two servers would each save over the other
        self.assertTrue((self.root / "teams" / ".run-main" / "topics.lock").is_file())
        self.assertFalse((self.home / "locks" / "topics").exists())
        # the list is where members can't write, and a damaged one is never saved over
        store = self.root / "teams" / ".run-main" / "topics.json"
        self.assertTrue(store.is_file())
        store.write_text("{not json")
        self.assertEqual(next(m for m in self.get_api("/api/members") if m["name"] == "lead")["topics"], [])
        self.assertEqual(self.post("/api/topic", {"member": "lead", "name": "x"})[0], 400)
        self.assertEqual(store.read_text(), "{not json")

    def test_topic_follows_a_delegated_answer(self):
        self.coteam("hire", "bob", "--role", "x")
        self.background_api()
        a = self.new_topic()
        self.assertEqual(self.post("/api/say", {"name": "lead", "text": "DELEGATE", "topic": a})[0], 200)
        replies = lambda: [c for c in self.calls_list() if c["prompt"].startswith("[reply from bob]")]  # noqa: E731
        self.wait_for(replies, "bob's answer to reach lead")
        self.wait_idle("lead")
        self.wait_idle("bob")
        self.assertEqual([(c["member"], c["topic"]) for c in self.calls_list()], [("lead", a), ("bob", a), ("lead", a)])
        for name in ("lead", "bob"):  # every line of those turns
            self.assertEqual({e.get("topic") for e in self.log(name) if e["kind"] != "event"}, {a}, name)
        t = self.lead_topics()[a]
        self.assertTrue(t["answered"])
        self.assertGreaterEqual(t["last"], t["answered"])
        # the drainers above inherited the topic in their environment: a plain message has none, and neither has the human's say
        self.coteam("say", "bob", "plain", COTEAM_TOPIC=a)
        self.wait_for(lambda: any(c["prompt"] == "plain" for c in self.calls_list()), "the plain turn")
        self.wait_idle("bob")
        self.assertEqual(self.calls_list()[-1]["topic"], "")
        self.assertNotIn("topic", self.log("bob")[-1])
        self.coteam("say", "bob", "to another team", COTEAM_MEMBER="you", COTEAM_TOPIC=a, CODEX_SANDBOX="1")
        self.assertNotIn("topic", json.loads((self.home / "queue" / "bob.jsonl").read_text()))

    def say(self, text, topic=None, name="lead", **more):
        """A page message; returns its turn id once its turn has ended."""
        status, out = self.post("/api/say", {"name": name, "text": text, "topic": topic, **more})
        self.assertEqual(status, 200, out)
        self.wait_for(lambda: any(e.get("turn") == out["turn"] and e["kind"] == "result" for e in self.log(name)), text)
        return out["turn"]

    def entries(self, topic=None, name="lead"):
        return self.get_api(f"/api/log/{name}" + (f"?topic={topic}" if topic else ""))["entries"]

    def test_auto_topic_files_the_turn(self):
        self.background_api()
        a, b, c = self.new_topic("Deploy"), self.new_topic("Docs"), self.new_topic("Old")
        self.assertEqual(self.post("/api/topic", {"id": c, "closed": True})[0], 200)
        gen = lambda: next(m for m in self.get_api("/api/members") if m["name"] == "lead")["moves"]  # noqa: E731
        before = gen()
        # sent in a, filed in b: the note lists the open topics and says where it was sent
        turn = self.say(f"PICK {b} please", a)
        prompt = self.calls_list()[-1]["prompt"]
        self.assertIn(f"- {a}: Deploy\n- {b}: Docs\n", prompt)
        self.assertNotIn("Old", prompt)
        self.assertIn(f"in the topic 'Deploy' ({a})", prompt)
        self.assertEqual(self.calls_list()[-1]["topic"], a)  # the CLI started in the topic it was sent in
        shown = self.entries(b)
        incoming = shown[0]
        self.assertEqual((incoming["text"], incoming["turn"], incoming["topic"], incoming["filed"]), (f"PICK {b} please", turn, b, {"by": "auto", "from": a, "to": b}))
        self.assertTrue(all(e["topic"] == b and e["turn"] == turn for e in shown))
        self.assertTrue(all(e["text"].startswith("echo: ") for e in shown if e["from"] == "lead" and e["kind"] == "msg"))  # the tag is cut from the log
        # the topic it was sent in keeps the message alone, as a line pointing to where it went: nothing else, and no count
        self.assertEqual([(e["text"], e["moved"]) for e in self.entries(a)], [(f"PICK {b} please", {"to": b, "by": "auto"})])
        self.assertNotIn("filed", self.entries(a)[0])
        topics = self.lead_topics()
        self.assertEqual((topics[a]["answers"], topics[a]["last"]), ([], topics[a]["created"]))
        self.assertEqual(len(topics[b]["answers"]), 1)
        self.assertEqual(next(m for m in self.get_api("/api/members") if m["name"] == "lead")["answers"], [])  # not All's own either
        self.assertNotEqual(gen(), before)  # the page reads the open chat's log again
        # All shows the whole turn, in its new topic
        self.assertEqual({e["topic"] for e in self.entries() if e.get("turn") == turn}, {b})
        self.assertEqual(next(e for e in self.log("lead") if e.get("turn") == turn and e.get("incoming"))["topic"], a)  # the log keeps where it was sent
        self.assertEqual((self.root / "teams" / ".run-main" / "lead.topic").read_text(), f"{a}\n{turn}")  # where it started and its id; the move is in moves
        # from All: filed into a topic the same way; the tag only in the result counts too
        turn = self.say(f"PICKR {a} again")
        self.assertEqual([e["text"] for e in self.entries(a) if e.get("turn") == turn][:1], [f"PICKR {a} again"])
        self.assertEqual(next(e for e in self.entries(a) if e.get("incoming") and e["turn"] == turn)["filed"], {"by": "auto", "from": None, "to": a})
        self.assertTrue(all(e["text"].startswith("echo: ") for e in self.entries(a) if e["from"] == "lead" and e["kind"] == "msg"))
        self.assertEqual([e["text"] for e in self.entries(a) if e["from"] == "lead" and e["kind"] == "msg"], [f"echo: {self.calls_list()[-1]['prompt']}"])
        self.assertEqual(self.entries(b)[-1]["turn"], self.entries(b)[0]["turn"])  # b has just the first turn
        # a tag is only a request: a bad id, a closed topic, the topic it is in, no tag and a second tag all leave it where it was sent
        for text, where in ((f"PICK 00000000 x", a), (f"PICK {c} x", a), (f"PICK {a} x", a), ("plain", b)):
            turn = self.say(text, where)
            self.assertEqual({e["topic"] for e in self.entries(where) if e.get("turn") == turn}, {where}, text)
            self.assertFalse(any("filed" in e or "moved" in e for e in self.entries(where)[-4:]), text)
        # no note: a reply or choice answer (fixed), a slash command, no open topic, someone else's chat, not from the page
        self.say("fixed", a, fixed=True)
        self.assertNotIn("coteam: the human", self.calls_list()[-1]["prompt"])
        self.assertEqual(self.post("/api/say", {"name": "lead", "text": "/compact", "topic": a})[0], 200)
        self.wait_for(lambda: any(e["text"].startswith("context compacted") for e in self.log("lead")), "compacted")
        self.assertEqual(self.calls_list()[-1]["prompt"], "/compact")
        self.coteam("say", "lead", "cli")
        self.wait_for(lambda: self.calls_list()[-1]["prompt"] == "cli", "the human's CLI")
        self.coteam("hire", "bob", "--role", "x")
        self.say("hello", name="bob")
        self.assertEqual(self.calls_list()[-1]["prompt"], "hello")
        for t in (a, b):
            self.assertEqual(self.post("/api/topic", {"id": t, "closed": True})[0], 200)
        self.wait_idle("lead")
        self.say("PICK %s closed" % a)
        self.assertEqual(self.calls_list()[-1]["prompt"], f"PICK {a} closed")  # costs nothing: no open topic, no note

    def test_topic_move_by_the_human(self):
        self.background_api()
        a, b = self.new_topic("a"), self.new_topic("b")
        move = lambda turn, topic: self.post("/api/move", {"name": "lead", "turn": turn, "topic": topic})  # noqa: E731
        # a turn the member didn't file (no tag) moves too; the topic it was sent in keeps a line
        turn = self.say("plain", a)
        self.assertEqual(move(turn, b)[0], 200)
        self.assertEqual(self.entries(b)[0]["filed"], {"by": "you", "from": a, "to": b})
        self.assertEqual(self.entries(a)[0]["moved"], {"to": b, "by": "you"})
        self.assertEqual(len(self.entries(a)), 1)
        self.assertEqual(self.lead_topics()[a]["answers"], [])
        self.assertEqual(len(self.lead_topics()[b]["answers"]), 1)
        # to none: it shows in All with no topic
        self.assertEqual(move(turn, "")[0], 200)
        self.assertEqual(self.entries(b), [])
        self.assertEqual(self.entries(a)[0]["moved"], {"to": None, "by": "you"})
        first = next(e for e in self.entries() if e.get("turn") == turn and e.get("incoming"))
        self.assertEqual((first.get("topic"), first["filed"]), (None, {"by": "you", "from": a, "to": None}))
        self.assertEqual(len(next(m for m in self.get_api("/api/members") if m["name"] == "lead")["answers"]), 1)  # All counts it now
        # back to where it was sent: no line left, and no mark
        self.assertEqual(move(turn, a)[0], 200)
        self.assertTrue(all("moved" not in e and "filed" not in e for e in self.entries(a)))
        self.assertEqual(len(self.entries(a)), len([e for e in self.log("lead") if e.get("turn") == turn]) - 1)  # without the result mark
        self.assertEqual(self.entries(b), [])
        # refusals: nothing is recorded
        for body in ({"name": "lead", "turn": "0" * 12, "topic": a}, {"name": "lead", "turn": "../x", "topic": a}, {"name": "lead", "turn": turn, "topic": "00000000"},
                     {"name": "lead", "turn": 5, "topic": a}, {"name": "lead", "topic": a}, {"name": "nobody", "turn": turn, "topic": a},
                     {"name": "lead", "turn": turn, "topic": ["x"]}):
            self.assertEqual(self.post("/api/move", body)[0], 400, body)
        self.coteam("hire", "bob", "--role", "x")  # another member's chat has none of the lead's turns, or the lead's topics
        self.assertEqual(self.post("/api/move", {"name": "bob", "turn": turn, "topic": a})[0], 400)
        self.assertEqual(self.post("/api/topic", {"id": b, "closed": True})[0], 200)
        self.assertEqual(self.post("/api/move", {"name": "lead", "turn": turn, "topic": b}), (400, {"error": "reopen the topic first"}))
        # only the human's messages: a line a member wrote with a turn id is no message to move
        forged = {"ts": "2026-01-01T00:00:00+00:00", "from": "lead", "kind": "msg", "text": "x", "turn": "1" * 12, "incoming": True}
        with open(self.home / "logs" / "lead.jsonl", "a") as f:
            f.write(json.dumps(forged) + "\n")
        self.assertEqual(self.post("/api/move", {"name": "lead", "turn": "1" * 12, "topic": a})[0], 400)
        # a damaged list isn't saved over (it would lose the human's choices), and reads as no moves
        store = self.root / "teams" / ".run-main" / "lead.moves.json"
        store.write_text("{not json")
        self.assertEqual(move(turn, a)[0], 400)
        self.assertEqual(store.read_text(), "{not json")
        self.assertEqual(self.entries(a)[0]["turn"], turn)

    def test_human_move_wins_over_the_members_pick(self):
        gate, hold = self.tmp / "gate", self.tmp / "hold"
        with unittest.mock.patch.dict(self.env, {"FAKE_GATE": str(gate), "FAKE_HOLD": str(hold)}):  # the server's turns need them
            self.background_api()
            a, b = self.new_topic("a"), self.new_topic("b")
            # the draft hides the tag and follows the pick: the topic it was sent in has none
            status, out = self.post("/api/say", {"name": "lead", "text": f"STREAM1 PICK {b}", "topic": a})
            self.wait_for(lambda: self.get_api(f"/api/log/lead?topic={b}")["draft"], "the draft in the topic it is filed in")
            self.assertEqual(self.get_api(f"/api/log/lead?topic={b}")["draft"]["text"], "Hel")
            self.assertIsNone(self.get_api(f"/api/log/lead?topic={a}")["draft"])
            self.assertEqual((self.lead_topics()[a]["running"], self.lead_topics()[b]["running"]), (False, True))  # "running" (and Stop) follow the pick
            gate.touch()
            self.wait_for(lambda: self.log("lead")[-1]["kind"] == "result", "the turn's end")
            self.assertEqual(self.entries(b)[0]["filed"]["by"], "auto")
            # the human moves a turn before the member's tag comes: the tag is cut, the choice stays
            status, out = self.post("/api/say", {"name": "lead", "text": f"HOLDTAG PICK {b}", "topic": a})
            turn = out["turn"]
            self.wait_for(lambda: any(e.get("turn") == turn and e.get("incoming") for e in self.log("lead")), "the message to be logged")
            self.assertEqual(self.post("/api/move", {"name": "lead", "turn": turn, "topic": ""})[0], 200)
            hold.touch()
            self.wait_for(lambda: any(e.get("turn") == turn and e["kind"] == "result" for e in self.log("lead")), "the turn's end")
        self.assertEqual([e["text"] for e in self.entries(b) if e.get("turn") == turn], [])
        shown = [e for e in self.entries() if e.get("turn") == turn]
        self.assertEqual((shown[0]["filed"], "topic" in shown[-1], shown[-1]["text"].startswith("echo: ")), ({"by": "you", "from": a, "to": None}, False, True))
        self.assertEqual(json.loads((self.root / "teams" / ".run-main" / "lead.moves.json").read_text())[turn], {"topic": "", "by": "you"})
        # a move back to where it was sent is a choice too: a later tag doesn't change it
        self.assertEqual(self.post("/api/move", {"name": "lead", "turn": turn, "topic": a})[0], 200)
        self.assertEqual(json.loads((self.root / "teams" / ".run-main" / "lead.moves.json").read_text())[turn], {"topic": a, "by": "you"})
        self.assertTrue(all("moved" not in e and "filed" not in e for e in self.entries(a) if e.get("turn") == turn))

    def test_topic_tag_with_voice(self):
        gate = self.tmp / "gate"
        with unittest.mock.patch.dict(self.env, {"FAKE_GATE": str(gate)}):
            self.background_api()
        self.voice_plugin()
        self.coteam("hire", "rita", "--role", "x")
        a, b = self.new_topic("a", "rita"), self.new_topic("b", "rita")
        feed = lambda: [i["text"] for i in self.get_api(f"/api/plugin-feed?id={self.VOICE}&after=0")["items"]]
        turn = self.say(f"VOICEBLOCK PICK {b}", a, name="rita", plugins=self.ASK)
        answer = [e for e in self.entries(b, "rita") if e["kind"] == "msg" and e["from"] == "rita"][-1]
        self.assertEqual((answer["text"].startswith("echo: "), "voice" in answer, feed()), (True, False, ["All done."]))
        self.assertNotIn("<", answer["text"].replace("<topic>", "", 0).split("[coteam")[0])  # no tag, no block
        # the tag in the result, the block after it
        self.say(f"VOICERESULT PICKR {a}", b, name="rita", plugins=self.ASK)
        self.assertEqual((self.entries(a, "rita")[-1]["text"].startswith("echo: VOICERESULT"), feed()[-1]), (True, "At the end."))  # only the feed has it
        # the draft: the tag is cut first, then the block
        self.assertEqual(self.post("/api/say", {"name": "rita", "text": f"STREAM1 STREAMVOICE PICK {b}", "topic": a, "plugins": self.ASK})[0], 200)
        self.wait_for(lambda: self.get_api(f"/api/log/rita?topic={b}")["draft"], "the draft")
        self.assertEqual(self.get_api(f"/api/log/rita?topic={b}")["draft"]["text"], "Hi ")
        gate.touch()
        self.wait_for(lambda: self.log("rita")[-1]["kind"] == "result", "the turn's end")

    def test_forged_turn_ids_and_many_moves(self):
        self.background_api()
        a, b = self.new_topic("a"), self.new_topic("b")
        turn = self.say("hello", a)
        self.assertEqual(self.post("/api/move", {"name": "lead", "turn": turn, "topic": b})[0], 200)
        # members write their logs: a `turn` that isn't an id must break neither the members list nor a chat
        forged = "".join(json.dumps({"ts": "2026-01-01T00:00:00+00:00", "from": "lead", "kind": "msg", "text": f"f{i}", "topic": a, "turn": t, "incoming": True}) + "\n"
                         for i, t in enumerate(([], {}, 5, None, "xyz", [turn], {"a": 1})))
        with open(self.home / "logs" / "lead.jsonl", "a") as f:
            f.write(forged)
        log = self.home / "logs" / "lead.jsonl"  # a bare string that holds the turn id, ahead of the real line
        log.write_text(json.dumps(f"x {turn}") + "\n" + json.dumps(7) + "\n" + log.read_text())
        self.assertEqual(self.post("/api/move", {"name": "lead", "turn": turn, "topic": a})[0], 200)
        self.assertEqual(self.post("/api/move", {"name": "lead", "turn": turn, "topic": b})[0], 200)
        self.assertTrue(next(m for m in self.get_api("/api/members") if m["name"] == "lead")["topics"])
        for q in ("", f"?topic={a}", f"?topic={b}"):
            self.assertGreaterEqual(len(self.get_api("/api/log/lead" + q)["entries"]), 1, q)
        # a turn moved into a topic shows there, and the other turns' lines are skipped unparsed
        self.assertEqual([e["turn"] for e in self.entries(b) if e.get("incoming")], [turn])
        self.assertEqual(len([e for e in self.entries(a) if isinstance(e.get("turn"), str) and e.get("incoming")]), 2)  # the stub and the forged "xyz"

    def test_topic_tag_pieces(self):
        load_coteam("coteam_tagpieces")
        turns = sys.modules["coteam_lib.turns"]
        self.assertEqual(turns.split_topic("<topic>0a1b2c3d</topic>\nHello"), ("Hello", "0a1b2c3d"))
        self.assertEqual(turns.split_topic(" <topic> 0a1b2c3d </topic>Hi"), ("Hi", "0a1b2c3d"))
        for text in ("Hi <topic>0a1b2c3d</topic>", "<topic>0A1B2C3D</topic>", "<topic>0a1b2c3</topic>", "`<topic>0a1b2c3d</topic>`", "x"):
            self.assertEqual(turns.split_topic(text), (text, None), text)
        for part, pending in (("", True), ("<", True), ("<top", True), ("<topic>", True), ("<topic>0a1b", True), ("<topic>0a1b2c3d</topi", True),
                              ("<topic> 0a1b2c3d </topi", True), ("  <topic>\n0a1b2c3d  ", True), ("<topic>0a1b2c3d1", False), ("<topic>0a1</topic>", False),
                              ("<topic>0a1b2c3d</topic>", False), ("<topic> 0a1b2c3d </topic> ", False), ("Hi", False), ("<b>", False), ("<topic>zz long enough to be words about it", False)):
            self.assertEqual(turns.tag_pending(part), pending, part)
    def test_stop_after_a_move_follows_the_topic_the_turn_is_in_now(self):
        self.background_api()
        a, b = self.new_topic("a"), self.new_topic("b")
        run = self.root / "teams" / ".run-main"
        status, out = self.post("/api/say", {"name": "lead", "text": "SLOW", "topic": a})
        turn = out["turn"]
        self.wait_for(lambda: (run / "lead.pid").exists() and (run / "lead.pid").read_text().split(), "the turn")
        cli = int((run / "lead.pid").read_text().split()[0])
        for text, t in (("SLOW qa", a), ("SLOW qb", b)):
            self.assertEqual(self.post("/api/say", {"name": "lead", "text": text, "topic": t})[0], 200)
        # the human moves the running turn from a to b: it is in b for Stop, "running" and the draft
        self.assertEqual(self.post("/api/move", {"name": "lead", "turn": turn, "topic": b})[0], 200)
        topics = self.lead_topics()
        self.assertEqual((topics[a]["running"], topics[b]["running"]), (False, True))
        (self.home / "logs" / "lead.draft.json").write_text(json.dumps({"text": "Hel", "ts": "t", "topic": a, "turn": turn}))
        self.assertEqual([bool(self.get_api(f"/api/log/lead?topic={t}")["draft"]) for t in (a, b)], [False, True])
        self.assertEqual(self.post("/api/stop", {"name": "lead", "turn": cli})[0], 200)
        self.wait_for(lambda: not self.alive(cli), "the CLI to die")
        self.wait_for(lambda: self.calls_list()[-1]["prompt"].startswith("SLOW qa"), "a's message to run")  # b's was dropped
        self.assertEqual(self.get_api("/api/queue/lead"), [])
        self.assertFalse(any(c["prompt"].startswith("SLOW qb") for c in self.calls_list()))
        stopped = [e for e in self.log("lead") if e["text"].startswith("stopped by")][-1]
        self.assertEqual((stopped.get("topic"), stopped.get("turn")), (b, turn))
        # the notice follows the turn when it is moved on again
        self.assertEqual(self.post("/api/move", {"name": "lead", "turn": turn, "topic": a})[0], 200)
        self.assertIn("stopped by you", [e["text"] for e in self.entries(a) if e.get("turn") == turn])
        self.wait_for(lambda: (run / "lead.pid").exists() and (run / "lead.pid").read_text().split(), "the turn")
        self.coteam("stop", "lead")
        self.wait_idle("lead")

    def test_a_move_waits_for_a_stop_in_progress(self):
        mod, _ = self.in_process()
        a, b = mod.save_topic(of="lead", name="a"), mod.save_topic(of="lead", name="b")
        done = threading.Event()
        worker = threading.Thread(target=lambda: (mod.move("lead", "0123456789ab", b, "auto"), done.set()))
        with mod.locked("lead.queue"):  # a Stop holds it from reading the turn's topic to dropping what waits in it
            worker.start()
            self.assertFalse(done.wait(0.5), "the pick landed in the middle of a Stop")
        self.assertTrue(done.wait(10))
        worker.join()
        self.assertEqual(mod.read_moves("lead")["0123456789ab"]["topic"], b)
        self.assertNotEqual(a, b)

    def test_stop_and_the_queue_use_the_topic_a_queued_turn_is_in_now(self):
        self.background_api()
        a, b = self.new_topic("a"), self.new_topic("b")
        run = self.root / "teams" / ".run-main"
        old = "0123456789ab"  # a turn that was put back in the queue after it was moved to b
        line = {"ts": "2026-01-01T00:00:00+00:00", "from": "you", "kind": "msg", "text": "old", "turn": old, "incoming": True, "topic": a}
        (self.home / "logs" / "lead.jsonl").write_text(json.dumps(line) + "\n")
        self.assertEqual(self.post("/api/move", {"name": "lead", "turn": old, "topic": b})[0], 200)
        status, out = self.post("/api/say", {"name": "lead", "text": "SLOW", "topic": a})
        self.wait_for(lambda: (run / "lead.pid").exists() and (run / "lead.pid").read_text().split(), "the turn")
        cli = int((run / "lead.pid").read_text().split()[0])
        again = {"id": old, "ts": "2026-01-01T00:00:00+00:00", "from": "you", "kind": "msg", "text": "old again", "topic": a}
        with open(self.home / "queue" / "lead.jsonl", "a") as f:
            f.write(json.dumps(again) + "\n")
        self.assertEqual(self.post("/api/say", {"name": "lead", "text": "SLOW qa", "topic": a})[0], 200)
        topics = self.lead_topics()
        self.assertEqual((topics[a]["queued"], topics[b]["queued"]), (1, 1))
        self.assertEqual([q.get("topic") for q in self.get_api("/api/queue/lead")], [b, a])
        self.assertEqual(self.post("/api/stop", {"name": "lead", "turn": cli})[0], 200)
        self.wait_for(lambda: not self.alive(cli), "the CLI to die")
        self.wait_for(lambda: any(c["prompt"].startswith("old again") for c in self.calls_list()), "the moved turn to run")
        self.assertFalse(any(c["prompt"].startswith("SLOW qa") for c in self.calls_list()))  # a's message went, b's stayed
        self.wait_idle("lead")

    def test_stop_leaves_the_queue_alone_when_it_cant_tell_the_topic(self):
        self.background_api()
        a = self.new_topic("a")
        run = self.root / "teams" / ".run-main"
        for damage in ("dir", "bad record"):
            moves = run / "lead.moves.json"
            if damage == "dir":
                moves.mkdir()
            else:
                moves.write_text(json.dumps({"0123456789ab": {"topic": "", "by": "you"}, "nonsense": 1}))
            self.assertEqual(self.post("/api/say", {"name": "lead", "text": "SLOW", "topic": a})[0], 200)
            self.wait_for(lambda: (run / "lead.pid").exists() and (run / "lead.pid").read_text().split(), "the turn")
            cli = int((run / "lead.pid").read_text().split()[0])
            self.assertEqual(self.post("/api/say", {"name": "lead", "text": "queued in a", "topic": a})[0], 200)
            self.assertEqual(self.post("/api/stop", {"name": "lead", "turn": cli})[0], 200, damage)
            self.wait_for(lambda: not self.alive(cli), "the CLI to die")
            self.wait_for(lambda: self.calls_list()[-1]["prompt"].startswith("queued in a"), "the queued message to run")  # kept
            self.wait_idle("lead")
            self.assertIn("so the queue was left alone", [e["text"] for e in self.log("lead") if e["text"].startswith("stopped by")][-1], damage)
            moves.rmdir() if moves.is_dir() else moves.unlink()

    def test_a_pick_after_a_stop_does_not_move_the_turn(self):
        mod, _ = self.in_process()
        b = mod.save_topic(of="lead", name="b")
        run = self.root / "teams" / ".run-main"
        turn = "0123456789ab"
        (run / "lead.stopped").write_text("")  # Stop's mark: it has dropped the queue of the topic the turn was in
        self.assertFalse(mod.move("lead", turn, b, "auto"))
        self.assertEqual(mod.read_moves("lead"), {})
        line = {"ts": "2026-01-01T00:00:00+00:00", "from": "you", "kind": "msg", "text": "hi", "turn": turn, "incoming": True}
        (self.home / "logs" / "lead.jsonl").write_text(json.dumps(line) + "\n")
        self.assertTrue(mod.move("lead", turn, b, "you"))  # the human's own move still goes
        self.assertEqual(mod.read_moves("lead")[turn]["topic"], b)

    def test_stop_leaves_the_queue_alone_for_a_malformed_topic_file(self):
        self.background_api()
        a = self.new_topic("a")
        run = self.root / "teams" / ".run-main"
        queued = 0
        for junk in ("not a topic\n", f"{a}\nnot a turn", "\n\nmore"):
            self.assertEqual(self.post("/api/say", {"name": "lead", "text": "SLOW", "topic": a})[0], 200)
            self.wait_for(lambda: (run / "lead.pid").exists() and (run / "lead.pid").read_text().split(), "the turn")
            cli = int((run / "lead.pid").read_text().split()[0])
            (run / "lead.topic").write_text(junk)
            self.assertEqual(self.post("/api/say", {"name": "lead", "text": "queued, no topic"})[0], 200)
            self.assertEqual(self.post("/api/stop", {"name": "lead", "turn": cli})[0], 200, junk)
            self.wait_for(lambda: not self.alive(cli), "the CLI to die")
            # the queued message of an earlier round is also the last call: wait for this round's own run
            self.wait_for(lambda: len([c for c in self.calls_list() if c["prompt"].startswith("queued, no topic")]) > queued, "the queued message to run")
            queued += 1
            self.wait_idle("lead")
            self.assertIn("so the queue was left alone", [e["text"] for e in self.log("lead") if e["text"].startswith("stopped by")][-1], junk)

    def test_a_damaged_moves_record_is_not_saved_over(self):
        mod, _ = self.in_process()
        b = mod.save_topic(of="lead", name="b")
        moves = self.root / "teams" / ".run-main" / "lead.moves.json"
        text = json.dumps({"0123456789ab": {"topic": "", "by": "you"}, "nonsense": 1})
        moves.write_text(text)
        with self.assertRaises(mod.Err):
            mod.move("lead", "ba9876543210", b, "auto")
        self.assertEqual(moves.read_text(), text)
        self.assertEqual(set(mod.read_moves("lead")), {"0123456789ab"})  # a read for display still skips it

    def test_moves_are_per_member(self):
        self.coteam("hire", "bob", "--role", "x")
        self.background_api()
        a, c = self.new_topic("a"), self.new_topic("c", "bob")
        turn = self.say("hello", a)
        # the same turn id in another member's log (queue ids are unique per queue only)
        line = {"ts": "2026-01-01T00:00:00+00:00", "from": "you", "kind": "msg", "text": "hi", "turn": turn, "incoming": True, "topic": c}
        (self.home / "logs" / "bob.jsonl").write_text(json.dumps(line) + "\n")
        gens = lambda: {m["name"]: m["moves"] for m in self.get_api("/api/members")}  # noqa: E731
        before = gens()
        b = self.new_topic("b")
        self.assertEqual(self.post("/api/move", {"name": "lead", "turn": turn, "topic": b})[0], 200)
        self.assertEqual([e["topic"] for e in self.entries(name="bob") if e.get("turn") == turn], [c])  # bob's line stays
        after = gens()
        self.assertEqual((after["bob"], after["lead"] != before["lead"]), (before["bob"], True))
        self.assertEqual(self.post("/api/move", {"name": "bob", "turn": turn, "topic": None})[0], 200)
        self.assertEqual(([e.get("topic") for e in self.entries(name="bob") if e.get("turn") == turn], {e["topic"] for e in self.entries() if e.get("turn") == turn}), ([None], {b}))

    def test_say_stays_in_the_topic_it_is_filed_in(self):
        self.background_api()
        a, b = self.new_topic("a"), self.new_topic("b")
        run = self.root / "teams" / ".run-main"
        env = {"COTEAM_MEMBER": "lead", "COTEAM_TEAM": "main", "COTEAM_TOPIC": a}
        self.coteam("hire", "bob", "--role", "x")
        # the turn's own topic, as the run folder has it once the member filed it; the environment's where that can't be read
        for setup, want in (("file", b), ("none", a), ("dir", a)):
            (run / "lead.topic").unlink(missing_ok=True)
            if (run / "lead.topic").is_dir():
                (run / "lead.topic").rmdir()
            if setup == "file":
                (run / "lead.topic").write_text(b)
            elif setup == "dir":
                (run / "lead.topic").mkdir()
            self.coteam("say", "bob", setup, **env)
            self.wait_idle("bob")
            line = next(e for e in self.log("bob") if e.get("incoming") and e["text"] == setup)
            self.assertEqual(line.get("topic"), want, setup)
        # --team: another team's run folder has no turn of the sender's
        load_coteam("coteam_sayteam")
        turns = sys.modules["coteam_lib.turns"]
        (run / "lead.topic").unlink(missing_ok=True) if not (run / "lead.topic").is_dir() else (run / "lead.topic").rmdir()
        (run / "lead.topic").write_text(b)
        with unittest.mock.patch.dict(os.environ, {**env, "COTEAM_TEAM": "elsewhere"}), unittest.mock.patch.object(turns.core, "TEAM", "main"):
            self.assertEqual(turns.say_topic(), a)
        with unittest.mock.patch.dict(os.environ, {**env, "COTEAM_MEMBER": "you"}):
            self.assertIsNone(turns.say_topic())

    def test_stop_drops_only_its_topic(self):
        self.background_api()
        a, b = self.new_topic("a"), self.new_topic("b")
        for running, waiting, left in ((a, [a, b, None], ["b", "plain"]), (None, [a, None], ["a"])):
            self.assertEqual(self.post("/api/say", {"name": "lead", "text": "SLOW", "topic": running})[0], 200)
            run = self.root / "teams" / ".run-main"
            self.wait_for(lambda: (run / "lead.pid").exists() and (run / "lead.pid").read_text(), "the turn")
            cli = int((run / "lead.pid").read_text().split()[0])
            for t in waiting:  # SLOW again, so what survives is still there to look at
                self.assertEqual(self.post("/api/say", {"name": "lead", "text": "SLOW " + ("a" if t == a else "b" if t == b else "plain"), "topic": t})[0], 200)
            queue = self.get_api("/api/queue/lead")
            self.assertEqual([q.get("topic") for q in queue], waiting)
            topics = self.lead_topics()
            self.assertEqual((topics[a]["running"], topics[a]["queued"]), (running == a, waiting.count(a)))
            # the draft shows in All and in its own topic only, by the topic in the file: not the running turn's marker, which a
            # poll may have read before the next turn (b here) began writing
            for of in (running, b):
                (self.home / "logs" / "lead.draft.json").write_text(json.dumps({"text": "Hel", "ts": "t", **({"topic": of} if of else {})}))
                self.assertEqual(self.get_api("/api/log/lead")["draft"], {"text": "Hel", "ts": "t"})
                for t in (a, b):
                    self.assertEqual(bool(self.get_api(f"/api/log/lead?topic={t}")["draft"]), of == t, (of, t))
            self.assertEqual(self.post("/api/stop", {"name": "lead", "turn": cli})[0], 200)
            self.wait_for(lambda: not self.alive(cli), "the CLI to die")
            self.assertEqual([(e["text"], e.get("topic")) for e in self.log("lead") if e["text"].startswith("stopped by")][-1], ("stopped by you", running))
            # the next of the other topics runs; stop until nothing is left
            ran = []
            while left:
                self.wait_for(lambda: self.calls_list()[-1]["prompt"].startswith("SLOW " + left[0]), left[0])
                self.wait_for(lambda: (run / "lead.pid").exists() and (run / "lead.pid").read_text().split(), "the turn")
                ran.append(left.pop(0))
                self.coteam("stop", "lead")
            self.wait_idle("lead")
            self.assertEqual(self.get_api("/api/queue/lead"), [])
        # shutdown's note is the running turn's too
        turn = self.post("/api/say", {"name": "lead", "text": "SLOW", "topic": b})[1]["turn"]
        self.wait_for(lambda: (run / "lead.pid").exists() and (run / "lead.pid").read_text().split(), "the turn")
        self.coteam("shutdown")
        self.assertEqual((self.log("lead")[-1]["text"], self.log("lead")[-1].get("topic"), self.log("lead")[-1].get("turn")), ("stopped: app closed", b, turn))

    def test_topic_lists_its_latest_answers(self):
        self.background_api()
        a, b = self.new_topic("a"), self.new_topic("b")
        log = self.home / "logs" / "lead.jsonl"
        log.parent.mkdir(exist_ok=True)
        lines = [{"ts": f"t{i:02}", "from": "lead", "kind": "result", "text": "r", "topic": a, "to": "you"} for i in range(22)]
        lines.append({"ts": "t99", "from": "lead", "kind": "result", "text": "r", "topic": a, "to": "bob"})  # not for the human
        log.write_text("".join(json.dumps(e) + "\n" for e in lines))
        t = self.lead_topics()
        self.assertEqual(t[a]["answers"], [f"t{i:02}" for i in range(21, 1, -1)])
        self.assertEqual(t[a]["answered"], "t21")
        self.assertEqual((t[b]["answers"], t[b]["answered"]), ([], None))

    def test_members_list_the_latest_answers_with_no_topic(self):
        self.coteam("hire", "bob", "--role", "x")
        self.background_api()
        a = self.new_topic("a")
        logs = self.home / "logs"
        logs.mkdir(exist_ok=True)
        answers = lambda: {m["name"]: m["answers"] for m in self.get_api("/api/members")}
        line = lambda who, kind, ts, **more: json.dumps({"ts": ts, "from": who, "kind": kind, "text": "x", **more}) + "\n"
        result = lambda who, ts, to="you", **more: line(who, "result", ts, to=to, **more)
        (logs / "lead.jsonl").write_text("".join(result("lead", f"t{i:02}") for i in range(22))
                                         + result("lead", "t90", "bob") + result("lead", "t99", topic=a))
        # whose line started the turn: only the human's count for a member, though a turn on a reply is marked "you" too
        turns = [("you", "msg", "you", "1"), ("lead", "msg", "lead", "2"), ("lead", "reply", "you", "3"),
                 ("coteam", "msg", "you", "4"), ("you", "msg", "you", "5")]
        (logs / "bob.jsonl").write_text(result("bob", "u0")  # its start is unknown
                                        + "".join(line(frm, kind, f"u{n}", incoming=True) + result("bob", f"u{n}", to) for frm, kind, to, n in turns))
        got = answers()
        self.assertEqual(got["lead"], ["t90"] + [f"t{i:02}" for i in range(21, 2, -1)])  # to anyone; none of a topic's
        self.assertEqual(got["bob"], ["u5", "u1", "u0"])
        self.assertEqual(self.lead_topics()[a]["answers"], ["t99"])
        # a log from before the mark: a reply, or someone else's message, starts a turn
        (logs / "bob.jsonl").write_text("".join(line(frm, kind, f"o{n}") + line("bob", "msg", f"o{n}") + result("bob", f"o{n}")
                                                for n, frm, kind in ((1, "you", "msg"), (2, "lead", "reply"), (3, "lead", "msg"))))
        self.assertEqual(answers()["bob"], ["o1"])
        self.coteam("fire", "bob")
        self.assertEqual(answers()["bob"], [])  # the badge has no fired members

    def test_topic_log_pages_and_queue_drop(self):
        self.background_api()
        a, b = self.new_topic("a"), self.new_topic("b")
        lines = [{"ts": f"t{i}", "from": "you", "kind": "msg", "text": str(i), **({"topic": t} if t else {})}
                 for i, t in enumerate([a, None, b, a, None, a, b])]
        lines.insert(3, {"ts": "t", "from": "lead", "kind": "result", "text": "r", "topic": a, "to": "you"})
        log = self.home / "logs" / "lead.jsonl"
        log.parent.mkdir(exist_ok=True)
        log.write_text("".join(json.dumps(e) + "\n" for e in lines) + f"quotes {a}, not JSON\n")
        page = lambda q: (lambda d: ([e["text"] for e in d["entries"]], d["start"], d["next"]))(self.get_api(f"/api/log/lead?topic={a}{q}"))  # noqa: E731
        self.assertEqual(page(""), (["0", "3", "5"], 0, 9))
        self.assertEqual(page("&limit=2"), (["3", "5"], 4, 9))  # start: where Show older goes on from
        self.assertEqual(page("&limit=2&before=4"), (["0"], 0, 9))  # nothing older of this topic
        self.assertEqual(page("&limit=3"), (["0", "3", "5"], 0, 9))
        self.assertEqual(page("&after=5"), (["5"], 5, 9))
        self.assertEqual(len(self.get_api("/api/log/lead")["entries"]), 7)  # All: everything, as before
        with self.assertRaises(urllib.error.HTTPError) as e:
            self.get_api("/api/log/lead?topic=nope")
        self.assertEqual(e.exception.code, 400)
        self.assertEqual(self.lead_topics()[a]["answered"], "t")
        # an unchanged log (size and time) isn't reread for the topic marks; a changed one is, past a line too deep to parse
        was, st = log.read_text(), log.stat()
        log.write_text(was.replace('"ts": "t", "from": "lead", "kind": "result"', '"ts": "u", "from": "lead", "kind": "result"'))
        os.utime(log, ns=(st.st_atime_ns, st.st_mtime_ns))
        self.assertEqual(self.lead_topics()[a]["answered"], "t")
        with log.open("a") as f:
            f.write('{"topic": ' + "[" * 100000 + "\n")
        self.assertEqual(self.lead_topics()[a]["answered"], "u")
        log.write_text(was)
        # a queued message of a topic removed by the human: the note stays in the topic
        self.coteam("say", "lead", "waiting", COTEAM_MEMBER="bob", COTEAM_TOPIC=b, CODEX_SANDBOX="1")
        queue = self.get_api("/api/queue/lead")
        self.assertEqual([q["topic"] for q in queue], [b])
        self.assertEqual(self.post("/api/queue-drop", {"name": "lead", "id": queue[0]["id"]})[0], 200)
        note = json.loads(log.read_text().splitlines()[-1])
        self.assertEqual((note.get("topic"), note["kind"]), (b, "event"))
        # a turn that fails, and an answer with nobody to take it, are noted in the topic too
        self.coteam("say", "lead", "x", COTEAM_MEMBER="bob", COTEAM_TOPIC=a, COTEAM_CLAUDE="/nonexistent")
        self.wait_for(lambda: "reply not delivered" in log.read_text() and "turn failed" in log.read_text(), "the errors")
        errors = [json.loads(line) for line in log.read_text().splitlines()[-2:]]
        self.assertEqual([(e["kind"], e.get("topic")) for e in errors], [("error", a)] * 2)


if __name__ == "__main__":
    unittest.main()
