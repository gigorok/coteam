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
const members = [{ name: "lead", busy: true, topics: [{ id: "a", name: "Design", answers: ["2"] }, { id: "b", name: "Bugs" }] }];
const markSeen = (t, n, ts) => { if (ts && (seen[`${t}/${n}`] || "") < ts) seen[`${t}/${n}`] = ts; }, localStorage = { setItem() {}, getItem: () => null };
const st = s => s, h = (tag, props, ...kids) => ({ tag, props, kids: kids.filter(Boolean), setAttribute() {} }), el = (tag, cls, text) => h(tag, { class: cls }, text);
const log = { offsetParent: true, children: [] }, els = { log, msg: { focus() {} } };
const $ = id => els[id] ||= { dataset: {}, contains: () => false, querySelector: () => null, replaceChildren(...k) { this.kids = k; } };
const document = {}, guard = f => f, attached = s => [s, []], attachment = s => s, nameOf = s => "Lead", time = () => "T";
const api = async (url, body) => { sent.push(body); return { id: "n" }; }, loadMembers = async () => {}, drawTopics = () => {};
const openChat = (name, id) => { topic = id; opened.push(id); };
let reopened = []; const saved = new Map(); let logKey = null; const settleChoices = () => reopened.push("settled"), loadQueue = async () => {};
""" + cut("let naming", "function startNaming") + cut("const focusTab", "// The menu is a popover") + cut("let queueOpen", "async function loadQueue") + r"""
(async () => {
  const [a] = members[0].topics, out = [];
  // the queue panel is the chat's: the same under All and under a filter
  queueOpen = true;
  const items = [{ from: "you", ts: "1", text: "x", topic: "a" }, { from: "you", ts: "2", text: "y", topic: "b" }, { from: "qa", ts: "3", text: "z" }];
  const text = n => typeof n === "string" ? n : (n?.kids || []).map(text).join("");
  for (const id of ["", "a"]) { topic = id; drawQueue(items); out.push(els.queue.kids.map(text)); }
  topic = ""; opened = [];
  // a new name: one request for two Enters, the topic is shown at once and opened; an empty name cancels
  naming = {}; tpInput = { value: " New one " }; await Promise.all([saveName(), saveName()]);
  out.push([sent.splice(0), opened.splice(0), members[0].topics.at(-1).name, naming]);
  naming = {}; tpInput = { value: "  " }; await saveName(); await setClosed("a", true);
  out.push([sent.slice(), a.name, naming]);
  // removing a queued message: the questions are settled again (any label), and nothing happens if the chat changed meanwhile
  topic = ""; queueOpen = true;
  const remove = () => els.queue.kids[1].kids[0].kids.find(k => k.tag === "button").props.onclick();
  for (const leave of [false, true]) {
    queuedMine = [{ id: "1", text: "> q yes" }, { id: "2", text: "> q yes" }]; reopened = []; current = "lead";
    saved.clear(); for (const k of [chatKey(team, "lead"), chatKey(team, "lead", "a"), chatKey(team, "leader"), chatKey(team, "qa")]) saved.set(k, {});
    drawQueue([{ id: "1", from: "you", ts: "1", text: "> q yes", topic: "b" }]);
    const gone = remove(); if (leave) current = "qa"; await gone; out.push(reopened, queuedMine.map(x => x.id), [...saved.keys()].map(k => k.split("/").slice(1).join("/")));
  }
  console.log(JSON.stringify(out));
})();
"""
        out = json.loads(subprocess.run(["node", "-e", js], capture_output=True, text=True, check=True).stdout)
        in_all, in_topic, created, renamed, removed, kept, saved, left, kept2, saved2 = out
        self.assertEqual([removed, kept, saved, left, kept2, saved2], [["settled"], ["2"], ["leader", "qa"], [], ["1", "2"], ["lead", "lead/a", "leader", "qa"]])  # that one only (by id: the other is a twin); this chat's other filters are read again, other chats stay; left meanwhile: nothing
        self.assertEqual(in_all[0], "▾3 queued")
        self.assertEqual(in_topic, in_all)  # not per topic: no "queued here", no "in Design"
        self.assertEqual([("in Design" in in_all[1]), ("in Bugs" in in_all[1])], [False, False])
        self.assertEqual(created, [[{"member": "lead", "name": "New one"}], ["n"], "New one", None])
        self.assertEqual(renamed, [[{"id": "a", "closed": True}], "Design", None])

    def test_page_chat_topics_one_unread_mark_per_chat(self):
        # the chat has one mark, `t/name`: a filter reads what it shows into it, and writes no mark of its own; the row has no counts or marks
        out = self.page("""
const T = n => `2026-12-14T10:00:${String(n).padStart(2, "0")}+00:00`;
const m = { name: "lead", state: "active", topics: [{ id: "a", name: "Design", answers: [T(40)], queued: 1, running: true }], answers: [T(41), T(10)], moves: 0 };
team = "t"; current = "lead"; view = "team"; tab = "chat"; topic = "a"; seen = {}; members = [m];
$("v-team").hidden = false; loadQueue = loadPins = showThumbs = () => {};
$("log").append(Object.assign(el("div", "entry msg"), { _e: { ts: T(30) }, _answer: T(40) }));
fake.answer = () => ({ entries: [], next: 1, start: 0 });
await loadLog(); const out = [Object.keys(seen), seen["t/lead"] === T(40)];  // under a filter: the chat's mark, the drawn answer
// the unread line of a chat opened under a filter goes by the chat's mark too
seen = { "t/lead": T(35), "t/lead/a": T(5) }; since = null; catchUp($("log"));
out.push(since === T(35), !!$("log").querySelector(":scope > .unread-line"));
return out;""")
        self.assertEqual(out, [["t/lead"], True, True, True])
        src = page_text()
        for gone in ("tpCount", "allCount", "tpBadge", "tpMark", "tpAsked", "readTopics", "noteAsks", "unreadTimes", "stubOf", "showMoved", "tpStore", ".entry.stub"):
            self.assertNotIn(gone, src + (ROOT / "app.css").read_text(), gone)

    def test_page_calls_topics_labels(self):
        # the human's word is label, wherever the page shows one; the code and the API keep topic
        src, html = page_text(), (ROOT / "index.html").read_text()
        for word in ("+ New label", 'aria-label="Labels"', "Label name", "No label", "Edit labels", "Label of this message", 'lab("Label", tps)', "New label"):
            self.assertIn(word, src, word)
        for old in ("New topic", "No topic", "Close topic", "Topic name", "Move to a topic", 'lab("Topic"', 'aria-label="Topics"', "Missing topic", "load topics"):
            self.assertNotIn(old, src, old)

    def test_page_chat_topics_focus_moves_to_more(self):
        # drawTopics under node with a strip 40 px a child: the focused tab moves into More on a narrower strip, More takes the focus
        import shutil
        if not shutil.which("node"):
            self.skipTest("node not installed")
        src = page_text()
        cut = lambda a, b: src[src.index(a):src.index(b)]
        js = r"""
let team = "t", current = "lead", topic = "", width = 1000, seen = {}, replyTo = null;
const members = [{ name: "lead", topics: [{ id: "a", name: "A", created: "1" }, { id: "b", name: "B", created: "2" }] }];
const HUES = [1, 2, 3], document = {}, CSS = { escape: s => s }, localStorage = { setItem() {}, getItem: () => null };
const node = (props = {}) => ({ props, style: {}, addEventListener() {}, kids: [], dataset: { f: props["data-f"] }, classList: { toggle() {} }, firstElementChild: {}, lastElementChild: {},
  focus() { document.activeElement = this; }, remove() { strip.kids = strip.kids.filter(k => k !== this); }, replaceChildren(...k) { this.kids = k; }, querySelectorAll: () => [{}, {}] });
const h = (tag, props) => node(props || {}), el = h, st = () => null, readOnly = () => false, composerCheck = () => {}, drawLabelBtn = () => {}, teamOf = () => null, nameOf = s => s, pinWhen = s => s;
const strip = Object.assign(node(), { contains: n => strip.kids.includes(n), querySelector: s => strip.kids.find(k => s === `[data-f="${k.props["data-f"]}"]`) || null });
Object.defineProperty(strip, "clientWidth", { get: () => width }); Object.defineProperty(strip, "scrollWidth", { get: () => strip.kids.length * 40 });
const els = { topics: strip }, $ = id => els[id] ||= node();
""" + cut("let naming", "function openTopic") + cut("// The row under the chat's head", '$("tp-new").onclick') + r"""
const tabs = () => strip.kids.map(k => k.props["data-f"]), out = [];
drawTopics(); strip.querySelector('[data-f="a"]').focus();
for (width of [999, 300, 998]) { drawTopics(); if (width === 998) out.push(document.activeElement.props["data-f"]); else out.push([tabs(), document.activeElement.props["data-f"]]); }
// one topic, never opened: 1 px of WebKit's rounding under zoom keeps its tab, a real overflow doesn't
members[0].topics.length = 1; for (width of [279, 278]) { drawTopics(); out.push(tabs()); }
// a long open label on a narrow strip: the others go to More first, then Show goes and + New label moves into More, last the open chip shrinks; More and Edit labels stay
members[0].topics.push({ id: "b", name: "B", created: "2" }); topic = "b";
for (width of [999, 100]) { drawTopics(); const on = strip.kids.find(k => k.props["data-f"] === "b"); out.push([tabs(), { ...on.style }]); }
// naming a new label on a narrow strip: its field replaces + New label and, last, shrinks; More and Edit labels stay
topic = ""; naming = {}; tpInput = node();
for (width of [999, 150]) { drawTopics(); out.push([strip.kids.map(k => k.props["data-f"] || k.props.class || null), { ...strip.kids.find(k => k.props.class === "tp on" && !k.props["data-f"]).style }]); }
console.log(JSON.stringify(out));
"""
        out = json.loads(subprocess.run(["node", "-e", js], capture_output=True, text=True, check=True).stdout)
        # the first child is the word "Show"
        self.assertEqual(out, [[[None, "all", "a", "b", "none", "more", "new", "edit"], "a"], [[None, "all", "b", "none", "more", "new", "edit"], "more"], "a",
                               [None, "all", "a", "none", "more", "new", "edit"], [None, "all", "none", "more", "new", "edit"],
                               [[None, "all", "a", "b", "none", "more", "new", "edit"], {}], [["all", "b", "none", "more", "edit"], {"flexShrink": 1, "minWidth": "96px"}],
                               [[None, "all", "a", "b", "tp on", "none", "more", "edit"], {}], [["all", "tp on", "none", "more", "edit"], {"flexShrink": 1, "minWidth": "96px"}]])

    def test_page_chat_labels_row_shows_counts_and_a_no_label_chip_and_filters_by_none(self):
        import shutil
        if not shutil.which("node"):
            self.skipTest("node not installed")
        src = page_text()
        cut = lambda a, b: src[src.index(a):src.index(b)]
        js = r"""
let team = "t", current = "lead", topic = "", seen = {}, replyTo = null;
const members = [{ name: "lead", topics: [{ id: "aaaa1111", name: "Checkout", created: "1" }, { id: "bbbb2222", name: "Delivery", created: "2", closed: "3" }] }];
const HUES = [10, 20], document = {}, CSS = { escape: s => s }, localStorage = { setItem() {}, getItem: () => null };
const h = (tag, props, ...kids) => ({ tag, props: props || {}, kids: kids.flat(Infinity).filter(k => k != null && k !== false), dataset: { f: (props || {})["data-f"] }, addEventListener() {}, classList: { toggle() {} }, firstElementChild: {}, lastElementChild: {}, remove() {}, replaceChildren(...k) { this.kids = k; }, querySelectorAll: () => [{}, {}], contains: () => false, scrollWidth: 0, clientWidth: 999 });
const el = (tag, cls, text) => h(tag, { class: cls }, text), readOnly = () => false, composerCheck = () => {}, drawLabelBtn = () => {}, teamOf = () => null, nameOf = s => s, pinWhen = s => s;
const els = {}, $ = id => els[id] ||= h("div", {});
""" + cut("let naming", "function openTopic") + cut("// The row under the chat's head", '$("tp-new").onclick') + r"""
const text = n => typeof n === "string" ? n : n.kids.map(text).join(" "), chips = () => $("topics").kids.map(k => [k.props["data-f"] || text(k), text(k).trim()]);
drawTopics(); const bare = chips().map(c => c[1]);
topicCounts.set("t/lead", { all: 7, none: 2, by: { aaaa1111: 3, bbbb2222: 2 } });
$("topics").dataset.k = ""; drawTopics(); const counted = chips().map(c => c[1]);
topic = NONE; $("topics").dataset.k = ""; drawTopics();
console.log(JSON.stringify([bare, counted, [topicQuery(), $("topics").kids.filter(k => k.props.class?.includes(" on")).map(k => text(k).trim())]]));"""
        bare, counted, none = json.loads(subprocess.run(["node", "-e", js], capture_output=True, text=True, check=True).stdout)
        self.assertEqual(bare, ["Show", "All", "Checkout", "No label", "", "+ New label", "Edit labels"])  # no counts before the server's; Delivery is closed: in the menu
        self.assertEqual(counted, ["Show", "All 7", "Checkout 3", "No label 2", "", "+ New label", "Edit labels"])  # the counts add up to All
        self.assertEqual(none, ["&topic=none", ["No label 2"]])
        page = page_text()
        self.assertIn('topic && topic !== NONE && !topicOf(topic)', page)  # "none" is no id: a poll keeps the filter
        self.assertIn("d.counts ? topicCounts.set(", page)

    def test_page_chat_topics_naming_field(self):
        # New topic and Rename type into a field that looks like a tab: no box or ring of its own, one underline as wide as it
        css = (ROOT / "app.css").read_text()
        rule = re.search(r"^  \.tp input \{(.*)\}$", css, re.M)[1]
        for d in ("border: 0;", "background: none;"):
            self.assertIn(d, rule)
        self.assertNotIn("outline", rule)  # forced colors would paint it as a box on a field without focus
        self.assertIn(".tp input:focus { outline: 2px solid transparent; outline-offset: -2px; }", css)
        self.assertIn(".tp:has(input) { padding: 0; }", css)
        self.assertIn(".tp:has(input:not(:focus)) { border-color: var(--muted); }", css)

    def test_page_chat_topics_forced_colors_underline(self):
        # forced colors paint a transparent border: the tabs that aren't open take the page's colour, so only the open one is marked
        css = (ROOT / "app.css").read_text()
        self.assertIn("@media (forced-colors: active) { .tp.on { border-color: Highlight; outline: 1px solid Highlight; } }", css)

    def test_page_chat_moved_messages(self):
        # a message filed into another topic (by the member, or moved by the human): the mark where it is now, no stub where it was sent, the
        # Move menu, the label on a Reply, the log read again when /api/members' moves changes, and the voice answer of a turn that went elsewhere
        out = self.page(LOG_PAGE + r"""
Object.assign($("tp-menu"), { matches: () => menuOpen, hidePopover() { menuOpen = false; } });
let menuOpen = false, picked = false, menu = [];
window.getSelection = () => ({ isCollapsed: !picked, anchorNode: log.children[0] }), fillMenu = (b, items) => { menu = items; };
drawTopics = () => {};
let RAW = [], MOVES = {}, hold = null, failWhole = false; const urls_ = [], posts = [];
const held = () => { let free; hold = new Promise(ok => free = ok); return free; };  // the next log request answers when this is called
const mem = () => members[0];
const serve = tid => RAW.flatMap(e0 => {  // the server's read_log for these lines
  const mv = MOVES[e0.turn], was = e0.topic || "", now = mv ? mv.topic : was, e = { ...e0 };
  if (mv) { delete e.topic; if (now) e.topic = now; }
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
const rows = () => boxes().map(b => b.cls.includes("tools") ? "tools" : b.cls.includes("older") ? "older" : b.querySelector(".who")?.textContent + ": " + b.kids.filter(k => typeof k !== "string" && !k.cls.match(/meta|acts|filed|thumbs/)).map(k => k.textContent).join(""));
const open = async id => { topic = id; log.replaceChildren(); next = 0; oldest = 0; lastIn = null; pinned = true; unseen = false; logKey = id ? "t/lead/" + id : "t/lead"; movesSeen.clear(); heardSeq = -1; await loadLog(); };
const out = {};
  RAW = [you(1, "old q", "a"), lead(1, "old a", "a"), you(2, "fix the login", "a"), tool(2, "a"), lead(2, "on it", "a")];
  await open("a");
  const first = boxes();
  out.drawn = [rows(), first.map(b => !!b.querySelector?.(".lb-btn")), first.map(b => b.querySelector?.(".lb-btn")?.textContent ?? null)];  // the chip: your own messages only
  const scratch = h("div"); draw([{ ts: "x1", from: "you", kind: "msg", text: "no turn" }, { ts: "x2", from: "you", kind: "msg", text: "no incoming", turn: "Tx" }, { ts: "x3", from: "you", kind: "msg", text: "ok", turn: "Ty", incoming: true }], scratch, "lead", "t", []);
  out.moveBtn = [...scratch.children].map(b => b.querySelector(".lb-btn")?.textContent ?? null);  // an older log has no turn to move by: no menu, and with no label no chip
  // old server: no moves number, so no reread however the log changed
  mem().moves = undefined; urls_.length = 0; MOVES.T2 = { topic: "b", by: "auto" }; await loadLog(); out.old = [rereadable(), urls_.splice(0)];
  // the member filed turn 2 into Bugs; the members list brings the new number
  mem().moves = 2; urls_.length = 0; movesSeen.set(logKey, 1);
  picked = true; await loadLog(); out.selected = [urls_.length, rows().length];  // a text selected in the log: not now
  picked = false; menuOpen = true; await loadLog(); out.menuOpen = [urls_.length, rows().length]; menuOpen = false;  // the Move menu open: not now
  await loadLog();
  const now = boxes();
  out.stub = [rows(), urls_[0], now[0] === first[0] && now[1] === first[1], unseen];
  urls_.length = 0; await loadLog(); out.settled = [urls_.slice(), rows().length];  // read once, then quiet until it changes again
  // the same message in Bugs, and in All
  await open("b"); out.bugs = [rows(), boxes()[0].querySelector(".lb-btn").textContent];
  MOVES.T1 = { topic: "", by: "you" }; mem().moves++; await open("");
  out.all = [boxes().map(b => b.querySelector?.(".lb-btn")?.textContent || null), rows().length];
  // the Move menu of a message that is in Design now: No topic and the open topics, a closed one only where it is; ✓ where it is
  MOVES = {}; mem().moves = 5; await open("a");
  const mine = boxes()[2]._e; let n;
  boxes()[2].querySelector(".lb-btn").props.onclick({ currentTarget: boxes()[2] });
  out.menu = menu.map(r => r.textContent);
  await menu[2].props.onclick(); await menu[1].props.onclick(); await menu[3].props.onclick();  // Bugs, then Design (already: nothing), then No label
  out.moves = posts.splice(0);
  // a Reply carries its entry's label, a message from the composer none
  draftKey = "t/lead/a"; pending = []; $("msg").value = "plain"; await sendMessage();
  replyTo = { who: "Lead", text: "on it", topic: "a" }; $("msg").value = "reply"; await sendMessage();
  out.say = posts.splice(0).map(p => [p.text.split("\n").at(-1), p.topic ?? null]);
  await new Promise(r => setTimeout(r, 20));  // what sendMessage left running
  // a Reply with only a file is labelled too
  posts.length = 0; draftKey = "t/lead/a"; pending = []; replyTo = { who: "Lead", text: "on it", topic: "a" }; $("msg").value = ""; pending = [{ name: "f.txt", size: 1 }]; window.FileReader = class { readAsDataURL() { this.result = ","; Promise.resolve().then(this.onload); } };
  await sendMessage(); out.fileReply = posts.splice(0).map(p => [p.text, p.topic ?? null, "fixed" in p]);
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
  return out;""")
        # Move on the human's own sent messages only; no mark on a message that was not moved
        self.assertEqual(out["drawn"][1:], [[True, False, True, False, False], ["Design", None, "Design", None, None]])
        self.assertEqual(out["moveBtn"], [None, None, "+ Label"])
        # an older server (no moves number) never reads again; a selection or the open Move menu defers it (an ordinary poll only)
        self.assertEqual(out["old"], [False, ["/api/log/lead?after=5&topic=a"]])
        self.assertEqual((out["selected"], out["menuOpen"]), ([1, 5], [2, 5]))
        # then the log is read from its first line, the lines before the move stay the same nodes, the moved turn is gone from this topic
        # (the server's stub is dropped), with nothing counted unread, and the next poll goes back to after=
        self.assertEqual(out["stub"], [["you: ", "lead: ↳ you: old q"], "/api/log/lead?after=2&topic=a", True, False])
        self.assertEqual(out["settled"], [["/api/log/lead?after=2&topic=a"], 2])
        # the chip says where each message is now (a moved one has no label: "+ Label"), in a label and in All alike
        self.assertEqual(out["bugs"], [["you: ", "tools", "lead: ↳ you: fix the login"], "Bugs"])
        self.assertEqual([x for x in out["all"][0] if x], ["+ Label", "Bugs"])
        # the menu: the open labels, No label, a check where it is; a move to where it is posts nothing
        self.assertEqual(out["menu"], ["Label of this message and its answer", "✓Design", "Bugs", "No label", ""])
        self.assertEqual(out["moves"], [{"name": "lead", "turn": "T2", "topic": "b"}, {"name": "lead", "turn": "T2", "topic": ""}])
        self.assertEqual(out["say"], [["plain", "a"], ["reply", "a"]])  # a filter's label goes on what you write; a reply carries its entry's label
        self.assertEqual(out["fileReply"], [["", "a", False]])  # a Reply with a file only is labelled too; no `fixed` is posted
        # the answer of a request that the page has moved on from is dropped, the next poll tries again: Show older loaded lines above it
        # (they stay, with no button), a selection or the Move menu begun meanwhile, another chat opened under a stub's jump
        self.assertEqual(out["late"], ["older", 201, 230, 230, "you: ", "/api/log/lead?limit=200&before=30&topic=a", 228, "lead: ↳ you: q113"])
        self.assertEqual(out["back"], [["you: ", "lead: ↳ you: q1"], 228, False, 2, True])
        keep, drawn = ["you: ", "lead: ↳ you: q1", "you: ", "lead: ↳ you: q2"], ["you: ", "lead: ↳ you: q1"]
        self.assertEqual((out["held_pick"], out["held_menu"]), ([keep, drawn], [keep, drawn]))
        # the reader's place: the message at the top stays there (here two boxes higher: the moved turn is gone, no stub is left)
        self.assertEqual(out["scroll"][:3], [0, False, False])

    def test_page_chat_label_chip_shows_auto_picks_and_the_menu_makes_a_label(self):
        # the chip: dashed "auto" for the member's pick, a quiet "+ Label" for none, a static one (no menu) on a line with no turn to move by, none when it has no
        # label; the menu names the member's pick; "New label…" makes the label, then moves the turn there; a rename redraws the chip
        out = self.page(LOG_PAGE + r"""
let menu = [], posts = [];
Object.assign($("tp-menu"), { matches: () => false, hidePopover() {} });
fillMenu = (b, items) => { menu = items; };
members = [{ name: "lead", display: "lead", topics: [{ id: "a", name: "Design" }, { id: "b", name: "Bugs" }] }];
api = async (url, body) => { posts.push([url, body]); if (url === "/api/topic") members[0].topics.push({ id: "n" + members[0].topics.length, name: body.name }); return url === "/api/topic" ? { id: members[0].topics.at(-1).id } : {}; };  // the next poll brings the label
loadMembers = async () => {}; loadLog = () => posts.push("reread");
const mk = e => { const box = h("div", { class: "entry" }, h("div", { class: "acts" }, labelChip(e))); box._e = e; return box; };
const base = { from: "you", kind: "msg", text: "t", turn: "T1", incoming: true };
const out = {}, auto = mk({ ...base, topic: "a", pick: { by: "auto" } }), by = mk({ ...base, topic: "b", pick: { by: "you", auto: "a" } }), none = mk({ ...base });
out.chips = [auto, by, none].map(b => { const c = b.querySelector(".lb-btn"); return [c.textContent, c.cls]; });
out.noTurn = [mk({ ...base, turn: undefined, topic: "a" }).querySelector(".lb-btn")?.cls, mk({ ...base, turn: undefined }).querySelector(".lb-btn")];
by.querySelector(".lb-btn").props.onclick({ currentTarget: by });
out.note = menu.at(-1).textContent;
out.autoNote = (auto.querySelector(".lb-btn").props.onclick({ currentTarget: auto }), menu.at(-1).textContent);
menu.find(r => r.cls === "tp-field").kids[0].value = "  Ship it ";
const enter = () => menu.find(r => r.cls === "tp-field").kids[0].props.onkeydown({ key: "Enter", preventDefault() {}, isComposing: false });
await Promise.all([enter(), enter()]);  // a second Enter while the first runs does nothing
out.made = posts.splice(0);
// a move that fails leaves the label made: the retry (any case) finds it by its name and only moves
by.querySelector(".lb-btn").props.onclick({ currentTarget: by });
const okApi = api; let fail = true;
api = async (url, body) => { if (url === "/api/move" && fail) { fail = false; throw new Error("down"); } return okApi(url, body); };
menu.find(r => r.cls === "tp-field").kids[0].value = "Retry me";
by.querySelector(".lb-btn").props.onclick({ currentTarget: by });
menu.find(r => r.cls === "tp-field").kids[0].value = "Retry me";
await enter(); fake.error(); posts.push("err");
menu.find(r => r.cls === "tp-field").kids[0].value = "retry ME";
await enter();
out.retry = posts.splice(0);
// an automation's message and a fired member's chat show the label, with no menu
out.static = [mk({ ...base, topic: "a", text: "[schedule] daily" }).querySelector(".lb-btn").cls];
// a peer's labelled message shows its label too; the member's own answers don't
out.peer = [mk({ ...base, from: "front", topic: "a" }).querySelector(".lb-btn")?.cls, mk({ ...base, from: "front" }).querySelector(".lb-btn")?.cls, mk({ ...base, from: "lead", topic: "a" }).querySelector(".lb-btn")?.cls];
members[0].state = "fired"; out.static.push(mk({ ...base, topic: "a" }).querySelector(".lb-btn").cls, mk({ ...base }).querySelector(".lb-btn")); members[0].state = undefined;
members[0].topics[0].name = "Look"; current = "lead"; log.replaceChildren(auto); drawChips();
out.renamed = log.children[0].querySelector(".lb-btn").textContent;
return out;""")
        self.assertEqual(out["chips"], [["Designauto", "lb-btn auto"], ["Bugs", "lb-btn"], ["+ Label", "lb-btn none"]])
        self.assertEqual(out["noTurn"], ["lb-btn static", None])
        self.assertEqual(out["note"], "lead picked Design. A label you choose stays.")
        self.assertEqual(out["autoNote"], "lead picked Design. A label you choose stays.")
        self.assertEqual(out["made"], [["/api/topic", {"member": "lead", "name": "Ship it"}], ["/api/move", {"name": "lead", "turn": "T1", "topic": "n2"}], "reread"])
        self.assertEqual(out["renamed"], "Lookauto")
        self.assertEqual(out["retry"], [["/api/topic", {"member": "lead", "name": "Retry me"}], "err",
                                        ["/api/move", {"name": "lead", "turn": "T1", "topic": "n3"}], "reread"])
        self.assertEqual(out["static"], ["lb-btn static", "lb-btn static", None])
        self.assertEqual(out["peer"], ["lb-btn static", None, None])

    def test_page_chat_label_menu_opens_above_when_there_is_no_room_below(self):
        import shutil
        if not shutil.which("node"):
            self.skipTest("node not installed")
        src = page_text()
        js = r"""
let menuFor = { isConnected: true, getBoundingClientRect: () => rect }, rect, listener, vh = 620;
const uiZoom = () => 1, window = { get innerHeight() { return vh; } };
const menu = { style: {}, offsetHeight: 0, addEventListener: (t, f) => listener = f };
const $ = () => menu;
""" + src[src.index("// Once it is shown"):src.index("const menuRow")] + r"""
const run = (top, bottom, height) => { rect = { top, bottom }; menu.style = {}; menu.offsetHeight = height; listener({ newState: "open", target: menu }); return { ...menu.style }; };
console.log(JSON.stringify([run(100, 120, 300), run(560, 580, 300), run(560, 580, 900), run(30, 50, 900)]));
"""
        out = json.loads(subprocess.run(["node", "-e", js], capture_output=True, text=True, check=True).stdout)
        # room below: stays; none below but above: its bottom edge sits on the button; neither fits: the larger side, scrolling
        self.assertEqual(out[0], {"maxHeight": "372px"})
        self.assertEqual(out[1], {"maxHeight": "372px", "top": "256px"})
        self.assertEqual(out[2], {"maxHeight": "372px", "top": "184px"})
        self.assertEqual(out[3], {"maxHeight": "372px"})

    def test_page_composer_label_defaults_to_the_filter_and_is_for_one_message(self):
        # "Label: auto ▾": unpicked it is the filter's label (No label under that one), else auto, or No label while the chat's auto switch is
        # off (and then there is no auto item); a pick is for one message; a command under a filter gets the filter's label; the view stays
        out = self.page("""
const says = [], out = [];
loadLog = () => {}; loadMembers = () => {}; arm = () => true; render = () => {}; drawRail = () => {};
team = "t"; members = [{ name: "a", topics: [{ id: "0c0ffee0", name: "Design" }, { id: "0badcafe", name: "Old", closed: "x" }] }];
current = "a"; fake.answer = (u, b) => (u === "/api/say" && says.push(b.topic ?? null), {});
const btn = () => $("lblbtn").textContent, menu = () => (menuBtnClick(), shown.map(r => r.textContent));
let shown = []; fillMenu = (b, items) => { shown = items; }; const menuBtnClick = () => $("lblbtn").onclick({ currentTarget: $("lblbtn") });
const send = async text => { $("msg").value = text; await sendMessage(); };
openChat("a", ""); drawLabelBtn(); out.push(btn(), $("lblbtn").hidden, menu().length);
openChat("a", "0c0ffee0"); drawLabelBtn(); out.push(btn());
openChat("a", "none"); drawLabelBtn(); out.push(btn());
openChat("a", "0c0ffee0"); await send("hi"); await send("/compact"); out.push(topic);
labelPick = ""; drawLabelBtn(); out.push(btn()); await send("no label"); drawLabelBtn(); out.push(btn());  // a pick is for one message
openChat("a", ""); labelPick = "0badcafe"; drawLabelBtn(); out.push(btn()); await send("into a closed one");
members[0].auto_label = false; openChat("a", ""); drawLabelBtn(); out.push(btn(), menu().length); await send("auto is off");
labelPick = null; out.push(composerLabel());  // auto is off: no auto
members[0].auto_label = true; openChat("a", ""); await send("auto");
// a Reply to an unlabelled entry stays unlabelled whatever is picked; a pick made while a send is out is not cleared when it returns
labelPick = "0c0ffee0"; replyTo = { who: "lead", text: "q", topic: "" }; await send("reply"); out.push(labelPick);
members.push({ name: "b", topics: [{ id: "bbbb2222", name: "Other" }] });
labelPick = undefined; let release; fake.answer = (u, b) => u === "/api/say" ? (says.push(b.topic ?? null), new Promise(ok => release = () => ok({}))) : {};
$("msg").value = "from a"; const sending = sendMessage(); await fake.settle(); openChat("b", ""); labelPick = ""; release(); await sending; out.push(labelPick);
// the same value picked again under B while the first send is out is B's pick, not that send's
labelPick = ""; pickRev++; $("msg").value = "from b"; const again = sendMessage(); await fake.settle();
menuBtnClick(); shown.at(-1).onclick(); release(); await again; out.push(labelPick);
return [out, says];""")
        # menu: header, auto, 1 label (the closed one only when picked), No label; with auto off, no auto item
        self.assertEqual(out[0], ["Label: auto ▾", False, 4, "Label: Design ▾", "Label: No label ▾", "0c0ffee0", "Label: No label ▾", "Label: Design ▾",
                                  "Label: Old ▾", "Label: No label ▾", 3, "", None, "", ""])
        self.assertEqual(out[1], ["0c0ffee0", "0c0ffee0", "", "0badcafe", "", None, "", None, ""])

    def test_page_edit_labels_dialog_renames_archives_deletes_and_switches_auto(self):
        out = self.page("""
const calls = [], dlg = $("lbl-dlg"); dlg.showModal = () => dlg.setAttribute("open", "");
team = "t"; current = "lead"; loadMembers = async () => {}; topic = "";
members = [{ name: "lead", display: "lead", auto_label: false, topics: [{ id: "aaaa1111", name: "Checkout" }, { id: "bbbb2222", name: "Returns", closed: "x" }] }];
topicCounts.set(chatKey("t", "lead"), { all: 4, none: 0, by: { aaaa1111: 3, bbbb2222: 1 } });
api = async (url, body) => { calls.push([url, body]); return {}; };
const btn = t => [...dlg.querySelectorAll("button")].find(n => n.textContent === t), fire = (n, type) => n.dispatchEvent(new Event(type, { bubbles: true })), tick = () => fake.settle();
openLabelsDialog();
const out = [dlg.textContent.replace(/\\s+/g, " ")];
const name = dlg.querySelector(".lbl-name"); name.value = "  Cart "; fire(name, "change"); await tick();  // rename in place
btn("Archive").click(); await tick(); btn("Restore").click(); await tick();
btn("Delete").click(); await tick(); out.push(btn("Delete it?") ? "armed" : "no", calls.length); btn("Delete it?").click(); await tick();
const box = dlg.querySelector("#lbl-auto"); box.checked = true; fire(box, "change"); await tick();
const add = [...dlg.querySelectorAll(".lbl-name")].find(n => n.getAttribute("placeholder") === "New label"); add.value = "Promo"; btn("Add").click(); await tick();
out.push(calls);
// focus stays on the control through a redraw (Delete, then its confirmation), a failed call is said in the dialog and the list read again
for (let n = dlg; n; n = n.parentElement) n.removeAttribute("hidden");
const reads = []; loadMembers = async () => { reads.push(1); };
btn("Delete").focus();  btn("Delete").click(); await tick(); out.push(document.activeElement.textContent);
api = async () => { throw new Error("no such label in this chat"); };
btn("Delete it?").click(); await tick(); out.push(dlg.textContent.includes("no such label in this chat"), !btn("Delete it?"), reads.length, document.activeElement.textContent);
const typed = [...dlg.querySelectorAll(".lbl-name")].find(n => n.getAttribute("placeholder") === "New label"); typed.value = "Promo 2"; typed.dispatchEvent(new Event("input")); btn("Add").click(); await tick();
out.push([...dlg.querySelectorAll(".lbl-name")].find(n => n.getAttribute("placeholder") === "New label").value);  // a failed Add keeps the name
const edit = h("button", { "data-f": "edit" }, "Edit labels"); $("topics").hidden = false; $("topics").append(edit); dlg.removeAttribute("open"); dlg.dispatchEvent(new Event("close")); out.push(document.activeElement.textContent);
return out;""")
        self.assertEqual([x if len(str(x)) < 70 else "BODY" for x in out[4:]], ["Delete it?", True, True, 1, "Delete", "Promo 2", "Edit labels"])
        self.assertIn("Labels of this chat", out[0])
        self.assertIn("3 messages", out[0])
        self.assertIn("1 messageRestore", out[0])
        self.assertIn("Archived: out of the filter", out[0])
        self.assertIn("lead labels new messages itself", out[0])
        self.assertEqual(out[1:3], ["armed", 3])  # the first Delete click sends nothing
        self.assertEqual(out[3], [["/api/topic", {"id": "aaaa1111", "name": "Cart"}], ["/api/topic", {"id": "aaaa1111", "closed": True}],
                                  ["/api/topic", {"id": "bbbb2222", "closed": False}], ["/api/topic", {"id": "aaaa1111", "delete": True}],
                                  ["/api/topic-auto", {"name": "lead", "on": True}], ["/api/topic", {"member": "lead", "name": "Promo"}]])

    def test_page_chat_topics_closed_topic_has_no_reopen_bar(self):
        # the composer is the chat's: a closed topic's tab and a reply to its entries don't replace it with a Reopen bar, and the reply is
        # labelled like any other (the server takes a closed label); no stub filter and no open/closed check of a label is left
        src, html, css = page_text(), (ROOT / "index.html").read_text(), (ROOT / "app.css").read_text()
        for gone in ("tp-shut", "tp-reopen", "tp-cancel", "tpin", "drawShut", "savedTab", "tpQueueOpen", "openTopicId", "unmoved"):
            self.assertNotIn(gone, src + html + css, gone)
        self.assertNotIn("#say.shut", css)

    def test_topics_create_rename_close(self):
        self.coteam("hire", "bob", "--role", "x")
        self.background_api()
        self.assertEqual(next(m for m in self.get_api("/api/members") if m["name"] == "lead")["topics"], [])
        a = self.new_topic("  Deploy\n plan ")
        self.assertRegex(a, "^[0-9a-f]{8}$")
        t = self.lead_topics()[a]
        self.assertEqual((t["name"], t["member"], t["closed"]), ("Deploy plan", "lead", None))
        self.assertEqual(set(t), {"id", "name", "member", "created", "closed"})  # no per-topic marks: counts, last, queued, running
        for body in ({"member": "lead"}, {"member": "lead", "name": " "}, {"member": "lead", "name": "x" * 81}, {"member": "nobody", "name": "x"},
                     {"member": "../lead", "name": "x"}, {"name": "x"}, {"id": "00000000", "name": "x"}, {"id": a, "name": ""}, {"id": a, "closed": "false"}):
            self.assertEqual(self.post("/api/topic", body)[0], 400, body)
        self.assertEqual(self.post("/api/topic", {"id": a, "name": "Release", "closed": True}), (200, {"ok": True, "id": a}))
        self.assertEqual(self.lead_topics()[a]["name"], "Release")
        self.assertTrue(self.lead_topics()[a]["closed"])
        self.assertEqual(self.post("/api/topic", {"id": a, "closed": False})[0], 200)
        self.assertEqual((self.lead_topics()[a]["name"], self.lead_topics()[a]["closed"]), ("Release", None))
        self.assertEqual(self.post("/api/topic", {"id": a, "closed": True})[0], 200)
        # a topic belongs to one chat: say refuses another's and an unknown one, and keeps nothing
        files = [{"name": "a.txt", "data": ""}]
        for body in ({"name": "bob", "text": "hi", "topic": a}, {"name": "lead", "text": "hi", "topic": "00000000", "files": files},
                     *({"name": "lead", "text": "hi", "topic": v} for v in (1, 0, False, [], {}))):
            self.assertEqual(self.post("/api/say", body), (400, {"error": "no such label in this chat"}), body)
        self.assertFalse((self.home / "uploads").exists())
        self.assertEqual(self.post("/api/say", {"name": "lead", "text": "plain", "topic": None})[0], 200)  # null is no topic, like no key
        self.wait_idle("lead")
        # a closed label labels what is sent into it (a Reply to its entry); nothing reopens it
        status, out = self.post("/api/say", {"name": "lead", "text": "hi", "topic": a})
        self.assertEqual(status, 200, out)
        self.wait_for(lambda: any(e.get("turn") == out["turn"] and e["kind"] == "result" for e in self.log("lead")), "the reply to run")
        self.assertEqual(next(e for e in self.log("lead") if e.get("turn") == out["turn"] and e.get("incoming"))["topic"], a)
        self.assertTrue(self.lead_topics()[a]["closed"])
        self.wait_idle("lead")
        self.assertEqual(self.post("/api/topic", {"id": a, "closed": False})[0], 200)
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
        # nested too deep to parse (RecursionError): read as no topics, never saved over, and a schedule's run is still sent, unlabelled
        deep = "[" * 100000 + "]" * 100000
        store.write_text(deep)
        self.assertEqual(next(m for m in self.get_api("/api/members") if m["name"] == "lead")["topics"], [])
        self.assertEqual(self.post("/api/topic", {"member": "lead", "name": "x"})[0], 400)
        self.assertEqual(store.read_text(), deep)
        mod, _ = self.in_process()
        with self.assertRaisesRegex(mod.Err, "can't read the labels"):
            mod.schedule_add("lead", "09:00", "daily", "ping", topic="0a1b2c3d")
        mod.post("lead", "ping", topic="0a1b2c3d")
        self.assertNotIn("topic", json.loads((self.home / "queue" / "lead.jsonl").read_text().splitlines()[-1]))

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

    def test_the_switch_and_no_label_at_sending(self):
        self.background_api()
        a = self.new_topic("Deploy")
        lead = lambda: next(m for m in self.get_api("/api/members") if m["name"] == "lead")  # noqa: E731
        note = "coteam: the human sorts this chat"
        self.assertIs(lead()["auto_label"], True)  # absent means on
        # topic "": no label by the human's choice: no note although the switch is on, and the tag is not read
        turn = self.say(f"PICK {a} none", "")
        self.assertNotIn(note, self.calls_list()[-1]["prompt"])
        self.assertEqual(self.entries(a), [])
        self.assertTrue(next(e for e in self.log("lead") if e.get("turn") == turn and e.get("incoming")).get("topic") is None)
        # null or absent: auto, with the note
        self.say(f"PICK {a} auto")
        self.assertIn(note, self.calls_list()[-1]["prompt"])
        self.assertEqual(len(self.entries(a)) > 0, True)
        # switch off: no note, the tag is not read, labels already picked stay
        for bad in ({"name": "lead"}, {"name": "lead", "on": "no"}, {"name": "nobody", "on": False}):
            self.assertEqual(self.post("/api/topic-auto", bad)[0], 400, bad)
        self.assertEqual(self.post("/api/topic-auto", {"name": "lead", "on": False})[0], 200)
        self.assertIs(lead()["auto_label"], False)
        before = len(self.entries(a))
        self.say(f"PICK {a} off")
        self.assertNotIn(note, self.calls_list()[-1]["prompt"])
        self.assertEqual(len(self.entries(a)), before)
        self.assertEqual(self.say("x", a) and self.entries(a)[-1]["topic"], a)  # the human's own label still works
        self.assertEqual(self.post("/api/say", {"name": "lead", "text": "x", "topic": "00000000"})[0], 400)
        self.assertEqual(self.post("/api/topic-auto", {"name": "lead", "on": True})[0], 200)
        self.assertIs(lead()["auto_label"], True)

    def test_creating_a_label_with_an_existing_name_returns_that_label(self):
        self.background_api()
        a = self.new_topic("Check  out")
        self.post("/api/topic", {"id": a, "closed": True})  # archived ones count
        self.assertEqual([self.new_topic(n) for n in (" check out ", "CHECK OUT", "Check  out")], [a] * 3)
        self.coteam("hire", "bob", "--role", "x")
        other = self.new_topic("Check out", "bob")  # another chat's label is another label
        self.assertNotEqual(other, a)
        self.assertEqual(len(self.get_api("/api/members")[0]["topics"]) + len(self.get_api("/api/members")[1]["topics"]), 2)

    def test_the_switch_is_saved_when_its_log_note_cant_be_written(self):
        mod = load_coteam("coteam_sauto")
        mod.core.ROOT = self.root
        mod.use_team("main")
        with unittest.mock.patch.dict(mod.set_auto_label.__globals__, log=unittest.mock.Mock(side_effect=OSError("read-only"))):
            mod.set_auto_label("lead", False)  # no error: the answer matches the saved state
        self.assertIs(mod.member("lead").get("auto_label"), False)

    def test_each_label_keeps_its_own_suggestion(self):
        self.background_api()
        a, b = self.new_topic("Deploy"), self.new_topic("Docs")
        lead = lambda: next(m for m in self.get_api("/api/members") if m["name"] == "lead")  # noqa: E731
        def turn(text, topic=None, kind="result"):
            status, out = self.post("/api/say", {"name": "lead", "text": text, "topic": topic})
            self.assertEqual(status, 200, out)
            self.wait_for(lambda: any(e.get("turn") == out["turn"] and e["kind"] == kind for e in self.log("lead")), text)
            self.wait_idle("lead")
            return out["turn"]
        kept = lambda: (lead()["suggestions"], lead()["suggestion"])  # noqa: E731
        self.assertEqual(kept(), ({}, ""))  # a roster from before has only `suggestion`
        turn("y", "")
        turn("x", a)
        filed = turn(f"PICK {b} please")  # an auto message filed by the member: its label is the one it ends in, and No label keeps its own
        self.assertEqual(kept()[0], {a: "run the tests", b: "run the tests", "": "run the tests"})
        turn("FAIL", "", "error")  # only its own label's goes
        self.assertEqual(kept(), ({a: "run the tests", b: "run the tests"}, ""))
        self.assertEqual(self.post("/api/move", {"name": "lead", "turn": filed, "topic": a})[0], 200)
        self.assertEqual(kept()[0], {a: "run the tests"})  # moved away: the old label shows nothing of it
        self.assertEqual(self.post("/api/topic", {"id": a, "delete": True})[0], 200)
        self.assertEqual(kept()[0], {})
        turn("z", "")  # and the next turn drops it from the roster
        self.assertNotIn(a, json.loads((self.home / "roster.json").read_text())["lead"]["suggestions"])

    def test_page_the_suggestion_follows_the_chosen_label(self):
        out = self.page("""
loadLog = () => {}; loadMembers = () => {}; drawRail = () => {};
team = "t"; view = "team"; tab = "chat"; $("v-team").hidden = false;
members = [{ name: "a", state: "active", groups: [], suggestion: "newest", suggestions: { "0c0ffee0": "for design", "": "unlabelled" },
  topics: [{ id: "0c0ffee0", name: "Design", created: "1" }, { id: "0badcafe", name: "jira", created: "2" }] }];
const out = [], seen = () => out.push([suggestion, $("msg").placeholder === suggestion, $("suggested").hidden]);
for (const f of ["", "0c0ffee0", "0badcafe", "none"]) { openChat("a", f); fit(); seen(); }
openChat("a", ""); labelPick = "0c0ffee0"; drawLabelBtn(); seen();  // a pick in the composer, at once
labelPick = null; drawLabelBtn(); seen();  // auto: the newest
$("msg").value = "typed"; openChat("a", "0badcafe"); out.push($("msg").value);
members[0].busy = true; openChat("a", "0c0ffee0"); seen();
return out;""")
        shown = lambda s: [s, True, False]  # noqa: E731
        self.assertEqual(out[:6], [shown("newest"), shown("for design"), ["", False, True], shown("unlabelled"), shown("for design"), shown("newest")])
        self.assertEqual(out[6], "typed")
        self.assertEqual(out[7][0], "")

    def test_auto_topic_files_the_turn(self):
        self.background_api()
        a, b, c = self.new_topic("Deploy"), self.new_topic("Docs"), self.new_topic("Old")
        self.assertEqual(self.post("/api/topic", {"id": c, "closed": True})[0], 200)
        gen = lambda: next(m for m in self.get_api("/api/members") if m["name"] == "lead")["moves"]  # noqa: E731
        before = gen()
        # sent plain, filed in b: the note lists the open labels (not the closed one) and no "where it was sent"
        turn = self.say(f"PICK {b} please")
        prompt = self.calls_list()[-1]["prompt"]
        self.assertIn(f"[coteam: the human sorts this chat by labels:\n- {a}: Deploy\n- {b}: Docs\nBefore anything else, before any tool call, if this message "
                      "clearly belongs to one of them, begin your answer with <topic>ID</topic> (the 8-character id) and go on as usual. "
                      "If none fits, write no tag. Never invent an id.]", prompt)
        self.assertNotIn("Old", prompt)
        self.assertNotIn("sent", prompt.split("\n\n[coteam")[1])
        self.assertEqual(self.calls_list()[-1]["topic"], "")  # the CLI started with no label
        shown = self.entries(b)
        incoming = shown[0]
        self.assertEqual((incoming["text"], incoming["turn"], incoming["topic"], incoming["pick"]), (f"PICK {b} please", turn, b, {"by": "auto"}))
        self.assertTrue(all(e["topic"] == b and e["turn"] == turn for e in shown))
        self.assertTrue(all(e["text"].startswith("echo: ") for e in shown if e["from"] == "lead" and e["kind"] == "msg"))  # the tag is cut from the log
        self.assertEqual(self.entries(a), [])  # no stub where it was sent: it was sent to the chat
        self.assertEqual({k for t in self.lead_topics().values() for k in t}, {"id", "name", "member", "created", "closed"})  # no marks per label
        self.assertNotIn("answers", next(m for m in self.get_api("/api/members") if m["name"] == "lead"))
        self.assertNotEqual(gen(), before)  # the page reads the open chat's log again
        # All shows the whole turn, in its new topic
        self.assertEqual({e["topic"] for e in self.entries() if e.get("turn") == turn}, {b})
        self.assertNotIn("topic", next(e for e in self.log("lead") if e.get("turn") == turn and e.get("incoming")))  # the log keeps where it was sent: nowhere
        self.assertEqual((self.root / "teams" / ".run-main" / "lead.topic").read_text(), f"\n{turn}")  # where it started and its id; the move is in moves
        # from All: filed into a topic the same way; the tag only in the result counts too
        turn = self.say(f"PICKR {a} again")
        self.assertEqual([e["text"] for e in self.entries(a) if e.get("turn") == turn][:1], [f"PICKR {a} again"])
        self.assertEqual(next(e for e in self.entries(a) if e.get("incoming") and e["turn"] == turn)["pick"], {"by": "auto"})
        self.assertTrue(all(e["text"].startswith("echo: ") for e in self.entries(a) if e["from"] == "lead" and e["kind"] == "msg"))
        self.assertEqual([e["text"] for e in self.entries(a) if e["from"] == "lead" and e["kind"] == "msg"], [f"echo: {self.calls_list()[-1]['prompt']}"])
        self.assertEqual(self.entries(b)[-1]["turn"], self.entries(b)[0]["turn"])  # b has just the first turn
        # a tag is only a request: a bad id, a closed topic, the topic it is in, no tag and a second tag all leave it where it was sent
        for text, where in ((f"PICK 00000000 x", a), (f"PICK {c} x", a), (f"PICK {a} x", a), ("plain", b)):
            turn = self.say(text, where)
            self.assertEqual({e["topic"] for e in self.entries(where) if e.get("turn") == turn}, {where}, text)
            self.assertFalse(any("filed" in e or "moved" in e for e in self.entries(where)[-4:]), text)
        # no note: a reply or choice answer (it has its entry's label), a slash command, no open topic, someone else's chat, not from the page
        self.say("reply", a)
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
        # a turn the member didn't file (no tag) moves too; nothing is left where it was sent
        turn = self.say("plain", a)
        self.assertEqual(move(turn, b)[0], 200)
        self.assertEqual(self.entries(b)[0]["pick"]["by"], "you")
        self.assertEqual(self.entries(a), [])
        # to none: it shows in All with no topic
        self.assertEqual(move(turn, "")[0], 200)
        self.assertEqual(self.entries(b), [])
        self.assertEqual(self.entries(a), [])
        first = next(e for e in self.entries() if e.get("turn") == turn and e.get("incoming"))
        self.assertEqual((first.get("topic"), first["pick"]["by"]), (None, "you"))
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
        self.assertEqual(move(turn, b)[0], 200)  # a closed label takes a turn too (it only sorts)
        self.assertEqual(move(turn, a)[0], 200)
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
        self.addCleanup(hold.touch)  # a failed test must not leave the held turn running
        with unittest.mock.patch.dict(self.env, {"FAKE_GATE": str(gate), "FAKE_HOLD": str(hold)}):  # the server's turns need them
            self.background_api()
            a, b = self.new_topic("a"), self.new_topic("b")
            # the draft hides the tag and follows the pick: a plain message is in no label until then
            status, out = self.post("/api/say", {"name": "lead", "text": f"STREAM1 PICK {b}"})
            self.wait_for(lambda: self.get_api(f"/api/log/lead?topic={b}")["draft"], "the draft in the topic it is filed in")
            self.assertEqual(self.get_api(f"/api/log/lead?topic={b}")["draft"]["text"], "Hel")
            self.assertIsNone(self.get_api(f"/api/log/lead?topic={a}")["draft"])
            gate.touch()
            self.wait_for(lambda: self.log("lead")[-1]["kind"] == "result", "the turn's end")
            self.assertEqual(self.entries(b)[0]["pick"]["by"], "auto")
            # the human moves a turn before the member's tag comes: the tag is cut, the choice stays
            status, out = self.post("/api/say", {"name": "lead", "text": f"HOLDTAG PICK {b}"})
            turn = out["turn"]
            self.wait_for(lambda: any(e.get("turn") == turn and e.get("incoming") for e in self.log("lead")), "the message to be logged")
            self.assertEqual(self.post("/api/move", {"name": "lead", "turn": turn, "topic": a})[0], 200)
            hold.touch()
            self.wait_for(lambda: any(e.get("turn") == turn and e["kind"] == "result" for e in self.log("lead")), "the turn's end")
        self.assertEqual([e["text"] for e in self.entries(b) if e.get("turn") == turn], [])
        shown = [e for e in self.entries() if e.get("turn") == turn]
        self.assertEqual((shown[0]["pick"], shown[-1]["topic"], shown[-1]["text"].startswith("echo: ")), ({"by": "you", "auto": b}, a, True))
        self.assertEqual(json.loads((self.root / "teams" / ".run-main" / "lead.moves.json").read_text())[turn], {"topic": a, "by": "you", "auto": b})  # the pick that came after the choice is kept beside it
        pick = next(e for e in self.entries() if e.get("turn") == turn and e.get("incoming"))["pick"]
        self.assertEqual(pick, {"by": "you", "auto": b})
        # a move back to where it was sent is a choice too: a later tag doesn't change it
        self.assertEqual(self.post("/api/move", {"name": "lead", "turn": turn, "topic": ""})[0], 200)
        self.assertEqual(json.loads((self.root / "teams" / ".run-main" / "lead.moves.json").read_text())[turn], {"topic": "", "by": "you", "auto": b})
        self.assertTrue(all("moved" not in e and "filed" not in e for e in self.entries() if e.get("turn") == turn))

    def test_the_members_pick_is_kept_beside_the_humans_choice(self):
        self.background_api()
        a, b, c = self.new_topic("a"), self.new_topic("b"), self.new_topic("c")
        t1, t2, t3 = "1" * 12, "2" * 12, "3" * 12
        log = self.home / "logs" / "lead.jsonl"
        log.parent.mkdir(exist_ok=True)
        log.write_text("".join(json.dumps({"ts": "t", "from": "you", "kind": "msg", "text": t[0], "turn": t, "incoming": True}) + "\n" for t in (t1, t2, t3)))
        moves = self.root / "teams" / ".run-main" / "lead.moves.json"
        saved = lambda: json.loads(moves.read_text())  # noqa: E731
        pick = lambda t: next(e for e in self.get_api("/api/log/lead")["entries"] if e["turn"] == t).get("pick")  # noqa: E731
        mod, _ = self.in_process()
        # you after auto: the member's pick is kept as auto
        self.assertTrue(mod.move("lead", t1, a, "auto"))
        self.assertEqual(pick(t1), {"by": "auto"})
        self.assertTrue(mod.move("lead", t1, b, "you"))
        self.assertEqual(saved()[t1], {"topic": b, "by": "you", "auto": a})
        self.assertEqual(pick(t1), {"by": "you", "auto": a})
        self.assertTrue(mod.move("lead", t1, c, "you"))  # moved again: the member's pick is still the first one
        self.assertEqual(saved()[t1], {"topic": c, "by": "you", "auto": a})
        self.assertTrue(mod.move("lead", t1, a, "you"))  # onto the pick itself: nothing to say about it
        self.assertEqual(pick(t1), {"by": "you"})
        # auto after you: stored as auto, the choice stays; a second pick changes nothing
        self.assertTrue(mod.move("lead", t2, a, "you"))
        self.assertEqual(pick(t2), {"by": "you"})
        self.assertFalse(mod.move("lead", t2, b, "auto"))
        self.assertEqual(saved()[t2], {"topic": a, "by": "you", "auto": b})
        self.assertFalse(mod.move("lead", t2, c, "auto"))
        self.assertEqual(saved()[t2], {"topic": a, "by": "you", "auto": b})
        # a pick whose label is gone is not served; a damaged auto key is no pick, the record stays
        self.post("/api/topic", {"id": b, "delete": True})
        self.assertEqual(pick(t2), {"by": "you"})
        moves.write_text(json.dumps({**saved(), t3: {"topic": a, "by": "you", "auto": "zz"}}))
        self.assertEqual(mod.read_moves("lead")[t3], {"topic": a, "by": "you"})
        self.assertEqual(pick(t3), {"by": "you"})
        # an old two-key record reads as before, and a turn with no record has no pick
        moves.write_text(json.dumps({t1: {"topic": a, "by": "auto"}}))
        self.assertEqual(pick(t1), {"by": "auto"})
        self.assertIsNone(pick(t2))

    def test_topic_tag_with_voice(self):
        gate = self.tmp / "gate"
        with unittest.mock.patch.dict(self.env, {"FAKE_GATE": str(gate)}):
            self.background_api()
        self.voice_plugin()
        self.coteam("hire", "rita", "--role", "x")
        a, b = self.new_topic("a", "rita"), self.new_topic("b", "rita")
        feed = lambda: [i["text"] for i in self.get_api(f"/api/plugin-feed?id={self.VOICE}&after=0")["items"]]
        turn = self.say(f"VOICEBLOCK PICK {b}", name="rita", plugins=self.ASK)
        answer = [e for e in self.entries(b, "rita") if e["kind"] == "msg" and e["from"] == "rita"][-1]
        self.assertEqual((answer["text"].startswith("echo: "), "voice" in answer, feed()), (True, False, ["All done."]))
        self.assertNotIn("<", answer["text"].replace("<topic>", "", 0).split("[coteam")[0])  # no tag, no block
        # the tag in the result, the block after it
        self.say(f"VOICERESULT PICKR {a}", name="rita", plugins=self.ASK)
        self.assertEqual((self.entries(a, "rita")[-1]["text"].startswith("echo: VOICERESULT"), feed()[-1]), (True, "At the end."))  # only the feed has it
        # the draft: the tag is cut first, then the block
        self.assertEqual(self.post("/api/say", {"name": "rita", "text": f"STREAM1 STREAMVOICE PICK {b}", "plugins": self.ASK})[0], 200)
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
        self.assertEqual(len([e for e in self.entries(a) if isinstance(e.get("turn"), str) and e.get("incoming")]), 1)  # the forged "xyz" (no stub of the moved turn)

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
    def test_stop_notice_follows_the_topic_the_turn_is_in_now(self):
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
        (self.home / "logs" / "lead.draft.json").write_text(json.dumps({"text": "Hel", "ts": "t", "topic": a, "turn": turn}))
        self.assertEqual([bool(self.get_api(f"/api/log/lead?topic={t}")["draft"]) for t in (a, b)], [False, True])
        self.assertEqual(self.post("/api/stop", {"name": "lead", "turn": cli})[0], 200)
        self.wait_for(lambda: not self.alive(cli), "the CLI to die")
        self.assertEqual(self.get_api("/api/queue/lead"), [])  # both are dropped, whatever their topic
        self.wait_idle("lead")
        self.assertFalse(any(c["prompt"].startswith("SLOW q") for c in self.calls_list()))
        stopped = [e for e in self.log("lead") if e["text"].startswith("stopped by")][-1]
        self.assertEqual((stopped.get("topic"), stopped.get("turn")), (b, turn))
        # the notice follows the turn when it is moved on again
        self.assertEqual(self.post("/api/move", {"name": "lead", "turn": turn, "topic": a})[0], 200)
        self.assertIn("stopped by you; 2 queued messages dropped", [e["text"] for e in self.entries(a) if e.get("turn") == turn])

    def test_the_queue_lists_a_queued_turn_in_the_topic_it_is_in_now(self):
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
        self.assertEqual([q.get("topic") for q in self.get_api("/api/queue/lead")], [b, a])
        self.assertEqual(self.post("/api/stop", {"name": "lead", "turn": cli})[0], 200)
        self.wait_for(lambda: not self.alive(cli), "the CLI to die")
        self.assertEqual(self.get_api("/api/queue/lead"), [])  # both dropped
        self.wait_idle("lead")
        self.assertFalse(any(c["prompt"].startswith(("old again", "SLOW qa")) for c in self.calls_list()))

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
            self.wait_idle("lead")  # bob's answer gives the lead a turn, which writes lead.topic
        # --team: another team's run folder has no turn of the sender's
        load_coteam("coteam_sayteam")
        turns = sys.modules["coteam_lib.turns"]
        (run / "lead.topic").unlink(missing_ok=True) if not (run / "lead.topic").is_dir() else (run / "lead.topic").rmdir()
        (run / "lead.topic").write_text(b)
        with unittest.mock.patch.dict(os.environ, {**env, "COTEAM_TEAM": "elsewhere"}), unittest.mock.patch.object(turns.core, "TEAM", "main"):
            self.assertEqual(turns.say_topic(), a)
        with unittest.mock.patch.dict(os.environ, {**env, "COTEAM_MEMBER": "you"}):
            self.assertIsNone(turns.say_topic())

    def test_stop_drops_every_queued_message_and_logs_it(self):
        self.background_api()
        a, b = self.new_topic("a"), self.new_topic("b")
        run = self.root / "teams" / ".run-main"
        for running, waiting in ((a, [a, b, None]), (None, [a, None])):
            self.assertEqual(self.post("/api/say", {"name": "lead", "text": "SLOW", "topic": running})[0], 200)
            self.wait_for(lambda: (run / "lead.pid").exists() and (run / "lead.pid").read_text(), "the turn")
            cli = int((run / "lead.pid").read_text().split()[0])
            for i, t in enumerate(waiting):
                self.assertEqual(self.post("/api/say", {"name": "lead", "text": f"SLOW q{i}", "topic": t})[0], 200)
            self.assertEqual([q.get("topic") for q in self.get_api("/api/queue/lead")], waiting)
            self.assertEqual(self.post("/api/stop", {"name": "lead", "turn": cli})[0], 200)
            self.wait_for(lambda: not self.alive(cli), "the CLI to die")
            self.wait_idle("lead")
            self.assertEqual([(e["text"], e.get("topic")) for e in self.log("lead") if e["text"].startswith("stopped by")][-1],
                             (f"stopped by you; {len(waiting)} queued messages dropped", running))
            self.assertEqual(self.get_api("/api/queue/lead"), [])
            self.assertFalse((self.home / "queue" / "lead.jsonl").exists())
            self.assertFalse(any(c["prompt"].startswith("SLOW q") for c in self.calls_list()))  # none of them ran
        # shutdown's note is the running turn's too
        turn = self.post("/api/say", {"name": "lead", "text": "SLOW", "topic": b})[1]["turn"]
        self.wait_for(lambda: (run / "lead.pid").exists() and (run / "lead.pid").read_text().split(), "the turn")
        self.coteam("shutdown")
        self.assertEqual((self.log("lead")[-1]["text"], self.log("lead")[-1].get("topic"), self.log("lead")[-1].get("turn")), ("stopped: app closed", b, turn))

    def test_an_old_log_with_moves_shows_the_same_labels(self):
        # written as before this change: lines with `topic` (where it was sent), a stub-era moves.json; nothing is migrated
        self.background_api()
        a, b = self.new_topic("a"), self.new_topic("b")
        line = lambda n, who, kind, topic, **more: json.dumps({"ts": f"t{n}", "from": who, "kind": kind, "text": f"{who} {n}", **({"topic": topic} if topic else {}), **more}) + "\n"
        t1, t2, t3 = "1" * 12, "2" * 12, "3" * 12
        log = self.home / "logs" / "lead.jsonl"
        log.parent.mkdir(exist_ok=True)
        log.write_text(line(1, "you", "msg", a, turn=t1, incoming=True) + line(2, "lead", "msg", a, turn=t1)
                       + line(3, "you", "msg", a, turn=t2, incoming=True) + line(4, "lead", "msg", a, turn=t2)
                       + line(5, "you", "msg", None, turn=t3, incoming=True) + line(6, "lead", "msg", None, turn=t3))
        (self.root / "teams" / ".run-main" / "lead.moves.json").write_text(json.dumps({t2: {"topic": b, "by": "auto"}, t3: {"topic": a, "by": "you"}}))
        texts = lambda topic=None: [(e["text"], e.get("topic"), e.get("pick")) for e in self.entries(topic)]
        self.assertEqual(texts(a), [("you 1", a, None), ("lead 2", a, None), ("you 5", a, {"by": "you"}), ("lead 6", a, None)])
        self.assertEqual(texts(b), [("you 3", b, {"by": "auto"}), ("lead 4", b, None)])  # and no stub of it left in a
        self.assertEqual([(e["text"], e.get("topic")) for e in self.entries()], [("you 1", a), ("lead 2", a), ("you 3", b), ("lead 4", b), ("you 5", a), ("lead 6", a)])

    def test_the_log_says_when_you_last_wrote_in_any_label(self):
        # a label filter doesn't draw your other messages, but the page closes questions older than the last one: "mine", a ts (the page has no line numbers of the other labels' lines)
        self.background_api()
        a = self.new_topic("a")
        line = lambda n, who, kind, topic=None, **more: json.dumps({"ts": f"t{n}", "from": who, "kind": kind, "text": f"{who} {n}", **({"topic": topic} if topic else {}), **more}) + "\n"
        log = self.home / "logs" / "lead.jsonl"
        log.parent.mkdir(exist_ok=True)
        log.write_text(line(1, "you", "msg", a) + line(2, "lead", "msg", a) + line(3, "you", "msg") + line(4, "lead", "msg", a) + line(5, "you", "note"))
        mine = lambda q="": self.get_api(f"/api/log/lead?{q}").get("mine")  # noqa: E731
        self.assertEqual([mine(), mine(f"topic={a}"), mine("topic=none")], ["t3"] * 3)  # an unlabelled message, seen under the filter
        self.assertEqual([mine("after=3"), mine(f"topic={a}&after=3&limit=0")], ["", ""])  # a tail poll: only what is new (the page keeps the newest)
        self.assertEqual(mine("after=2"), "t3")
        self.assertEqual(mine(f"limit=2&topic={a}"), "t3")  # the first load of a filtered chat reads every line
        self.assertEqual(mine("limit=2"), "")  # the window's lines only
        self.assertIsNone(mine("limit=2&before=4"))  # Show older: no value, so it can't move the page's back
        # when it was sent, not when its turn began: queued before the question, started after it
        log.write_text(line(1, "you", "msg", a, sent="t0") + line(2, "lead", "msg", a) + line(3, "you", "msg", incoming=True, sent="t1"))
        self.assertEqual(mine(), "t1")
        self.assertEqual(mine(f"topic={a}"), "t1")
        log.write_text(line(1, "you", "msg", a) + line(2, "you", "msg", None, text="[schedule] daily"))  # an automation's message is nobody's answer
        self.assertEqual(mine(), "t1")

    def test_a_label_not_of_this_chat_reads_as_none_and_counts_add_up(self):
        self.background_api()
        self.coteam("hire", "bob", "--role", "x")
        a, b, other = self.new_topic("a"), self.new_topic("b"), self.new_topic("c", "bob")
        gone = "deadbeef"  # an id that is in no list (a deleted label)
        t = lambda n: str(n) * 12  # noqa: E731
        line = lambda n, topic=None, **more: json.dumps({"ts": f"t{n}", "from": "you", "kind": "msg", "text": str(n), **({"topic": topic} if topic else {}), **more}) + "\n"
        log = self.home / "logs" / "lead.jsonl"
        log.parent.mkdir(exist_ok=True)
        log.write_text(line(1, a, turn=t(1), incoming=True) + line(2, a, turn=t(1)) + line(3, other, turn=t(3), incoming=True)
                       + line(4, gone, turn=t(4), incoming=True) + line(5, b, turn=t(5), incoming=True) + line(6, None, turn=t(6), incoming=True)
                       + line(7, None) + line(8, gone))  # the last two: no turn, a note and a stray label
        (self.root / "teams" / ".run-main" / "lead.moves.json").write_text(json.dumps({t(6): {"topic": b, "by": "auto"}}))
        self.post("/api/topic", {"id": b, "closed": True})  # archived labels count too
        got = self.get_api("/api/log/lead")
        self.assertEqual(got["counts"], {"all": 5, "none": 2, "by": {a: 1, b: 2}})
        self.assertEqual([(e["text"], e.get("topic")) for e in got["entries"]],
                         [("1", a), ("2", a), ("3", None), ("4", None), ("5", b), ("6", b), ("7", None), ("8", None)])
        none = lambda q="": [e["text"] for e in self.get_api(f"/api/log/lead?topic=none{q}")["entries"]]  # noqa: E731
        self.assertEqual(none(), ["3", "4", "7", "8"])
        self.assertEqual(none("&limit=2"), ["7", "8"])
        self.assertEqual(none("&limit=2&before=6"), ["3", "4"])
        self.assertNotIn("counts", self.get_api("/api/log/lead?before=5&limit=2"))  # Show older
        self.assertEqual(self.get_api("/api/log/lead?topic=none")["counts"]["all"], 5)
        self.assertEqual(self.get_api("/api/log/bob")["counts"], {"all": 0, "none": 0, "by": {other: 0}})

    def test_label_counts_on_a_large_log(self):
        mod, _ = self.in_process()
        ids = {"aaaaaaaa", "bbbbbbbb"}
        lines = [json.dumps({"ts": "t", "from": "you", "kind": "msg", "text": "x" * 80, "turn": f"{i:012x}", "incoming": True, "topic": "aaaaaaaa"}) if i % 5 == 0
                 else json.dumps({"ts": "t", "from": "lead", "kind": "tool", "text": "y" * 80}) for i in range(20000)]
        got = mod.label_counts(lines, {}, ids)
        self.assertEqual(got, {"all": 4000, "none": 0, "by": {"aaaaaaaa": 4000, "bbbbbbbb": 0}})

    def test_deleting_a_label_leaves_its_messages_under_none(self):
        self.background_api()
        a, b = self.new_topic("a"), self.new_topic("b")
        t1, t2 = "1" * 12, "2" * 12
        line = lambda n, topic, **more: json.dumps({"ts": f"t{n}", "from": "you", "kind": "msg", "text": str(n), "topic": topic, **more}) + "\n"  # noqa: E731
        log = self.home / "logs" / "lead.jsonl"
        log.parent.mkdir(exist_ok=True)
        log.write_text(line(1, a, turn=t1, incoming=True) + line(2, b, turn=t2, incoming=True))
        self.assertEqual(self.get_api("/api/log/lead")["counts"], {"all": 2, "none": 0, "by": {a: 1, b: 1}})
        self.assertEqual(self.post("/api/topic", {"id": a, "delete": True})[0], 200)
        got = self.get_api("/api/log/lead")
        self.assertEqual(got["counts"], {"all": 2, "none": 1, "by": {b: 1}})
        self.assertEqual([(e["text"], e.get("topic")) for e in got["entries"]], [("1", None), ("2", b)])
        self.assertEqual([e["text"] for e in self.get_api("/api/log/lead?topic=none")["entries"]], ["1"])
        self.assertEqual(self.post("/api/move", {"name": "lead", "turn": t1, "topic": a})[0], 400)  # a move into it is refused
        self.assertEqual(self.post("/api/say", {"name": "lead", "text": "x", "topic": a})[0], 400)
        for bad in ({"id": a, "delete": True}, {"id": "nope", "delete": True}, {"delete": True, "name": "x", "member": "lead"}, {"id": b, "delete": "yes"}):
            self.assertEqual(self.post("/api/topic", bad)[0], 400, bad)
        self.assertEqual(self.post("/api/topic", {"id": b, "delete": False, "name": "B2"})[0], 200)  # delete false is a plain rename
        # a damaged sibling record: a delete would drop it with the rewrite, so it is refused and the file stays as it was
        f = self.root / "teams" / ".run-main" / "topics.json"
        saved = json.loads(f.read_text())
        f.write_text(json.dumps([*saved, {"id": "zz", "name": 5}]))
        was = f.read_text()
        status, out = self.post("/api/topic", {"id": b, "delete": True})
        self.assertEqual((status, "damaged" in out["error"], f.read_text()), (400, True, was))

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
        was = log.read_text()
        with log.open("a") as f:  # a line too deep to parse is skipped
            f.write('{"topic": ' + "[" * 100000 + "\n")
        self.assertEqual(page("")[0], ["0", "3", "5"])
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
