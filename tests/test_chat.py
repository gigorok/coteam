"""The page: a chat, its log, composer, report cards, search: python3 tests/par.py -k test_chat."""
# Before you change this, read docs/dev/tests.md and docs/dev/chat.md.
from base import *


class ChatTest(CoteamTest):
    def test_page_chat_links_are_http_only_built_with_h_and_open_in_a_new_tab(self):
        page = page_text()
        self.assertIn('target: "_blank", rel: "noopener noreferrer"', page)
        self.assertIn("(https?:\\/\\/.+)", page)  # [text](url) only for http(s); javascript: stays text
        self.assertIn("a.ext {", page)

    def test_page_chat_inline_links_parse_edge_cases(self):
        import shutil
        if not shutil.which("node"):
            self.skipTest("node not installed")
        src = page_text()
        a, b = src.index("function link("), src.index("// Copy: navigator")
        js = r"""
const h = (tag, props, ...kids) => ({ tag, props, kids: kids.flat(Infinity) });
const el = (tag, cls, text) => h(tag, { class: cls }, text);
const members = [{ name: "lead" }], select = () => {};
""" + src[src.index("const mention = "):b] + r"""
const out = s => inline(s).map(n => typeof n === "string" ? n : n.tag === "a" ? "<" + n.props.href + "|" + n.kids.join("") + ">" : n.tag === "button" ? "@" + n.kids[0] : n.tag + ":" + n.kids.join("")).join("");
const eq = (s, want) => { const got = out(s); if (got !== want) throw new Error(s + " -> " + got); };
eq("https://h/api is the endpoint, ask @lead", "<https://h/api|https://h/api> is the endpoint, ask @@lead");
eq("'https://a.com/x'.", "'<https://a.com/x|https://a.com/x>'.");
eq("[see https://a.com/x]", "[see <https://a.com/x|https://a.com/x>]");
eq("*https://a.com*", "*<https://a.com|https://a.com>*");
eq("[w](https://en.wikipedia.org/wiki/Foo_(bar))", "<https://en.wikipedia.org/wiki/Foo_(bar)|w>");
eq("[x](javascript:alert(1))", "[x](javascript:alert(1))");
eq("(https://a.com/b).", "(<https://a.com/b|https://a.com/b>).");
"""
        res = subprocess.run(["node", "-e", js], capture_output=True, text=True)
        self.assertEqual(res.returncode, 0, res.stderr)

    def test_page_draft_is_the_last_entry_until_the_full_answer_is_drawn(self):
        if not shutil.which("node"):
            self.skipTest("node not installed")
        src = (ROOT / "chat.js").read_text()
        fn = src[src.index("let draftBox"):src.index("\n}\n", src.index("function drawDraft")) + 3]
        js = """
const mk = (cls, extra = {}) => { const n = {cls, children: [], parentNode: null, ...extra, remove() { const p = n.parentNode; if (p) p.children.splice(p.children.indexOf(n), 1); n.parentNode = null; },
  get nextSibling() { return n.parentNode?.children[n.parentNode.children.indexOf(n) + 1] || null; }, append(c) { c.remove?.(); c.parentNode = this; this.children.push(c); } }; return n; };
const log = mk("log"), $ = () => log; let tab = "chat", team = "t", current = "rita", pinned = true, unseen = false, jumps = 0, shown = 0, members = [{name: "rita", hue: 1}, {name: "bob", hue: 2}];
const h = (tag, a, ...k) => mk((a?.class || "").includes("draft") ? "draft" : "x"), el = () => 0, md = t => t, nameOf = n => n, whoOf = n => n, hueOf = () => 1, toBottom = () => jumps++, drawJump = () => shown++;
""" + fn + """
const kinds = () => log.children.map(c => c.cls).join(), out = [];
drawDraft({text: "Hel", ts: "t"}); out.push(kinds(), jumps);              // shown, and follows the bottom
const box = draftBox; drawDraft({text: "Hel", ts: "t"}); out.push(draftBox === box && jumps === 1);  // same text: the same node, untouched (focus stays)
box.remove(); log.append(mk("answer")); drawDraft({text: "Hel", ts: "t"}); out.push(draftBox === box, kinds());  // loadLog drew an entry: the same node goes back last
drawDraft({text: "Hello", ts: "t"}); out.push(draftBox !== box, kinds());  // new text: a new node, last
pinned = false; const j = jumps; log.append(mk("answer")); drawDraft({text: "Hello!", ts: "t"}); out.push(jumps === j, kinds(), unseen, shown);  // a reader who is up isn't scrolled, but "New messages" shows: the draft is below the view
draftBox.remove(); log.append(mk("answer")); drawDraft(null); out.push(kinds(), draftBox);  // the response with the full answer has no draft: only the answer, no duplicate; a later answer revives nothing
drawDraft({text: "x", ts: "t"}); current = "bob"; drawDraft({text: "x", ts: "t"}); out.push(kinds(), draftBox._who);  // another member's chat: its own node, never rita's
current = "bob"; tab = "members"; drawDraft({text: "x", ts: "t"}); out.push(kinds(), draftBox);  // not the chat tab
console.log(JSON.stringify(out));"""
        out = json.loads(subprocess.run(["node", "-e", js], capture_output=True, text=True, check=True).stdout)
        self.assertEqual(out, ["draft", 1, True, True, "answer,draft", True, "answer,draft", True, "answer,answer,draft", True, 1, "answer,answer,answer", None, "answer,answer,answer,draft", "t/bob", "answer,answer,answer", None])

    def test_page_chat_a_send_that_fails_before_posting_still_says_sent(self):
        # files over 25 MB or one that can't be read: no `send` comes, so the plugins get `sent` with ok: false and the fields of any other (voice input ends a conversation on it)
        import shutil
        if not shutil.which("node"):
            self.skipTest("node not installed")
        src = page_text()
        part = src[src.index("async function sendMessage()"):src.index("// Pins: kept on the server")]
        js = """const box = { value: "  hello " }, $ = () => box, key = "t/lead";
let pending = [], current = "lead", team = "t", draftKey = key, replyTo = null, unreadable = false, posted = [];
const memSeq = 7, topicOf = () => null, quoted = (r, t) => t, drafts = new Map(), showChips = () => {}, fit = () => {}, setReply = () => {}, toBottom = () => {}, loadLog = () => {}, loadMembers = () => {};
const b64 = async () => { if (unreadable) throw new Error("unreadable"); return "x"; }, sendTo = async (...a) => { posted.push(a); }, emitted = [], plugEmit = (ev, info) => emitted.push([ev, info]);
""" + part + """
(async () => {
  const out = [];
  for (const [files, bad] of [[[{ name: "big", size: 26 * 2 ** 20 }], false], [[{ name: "a", size: 1 }], true], [[{ name: "a", size: 1 }], false]]) {
    pending = files; unreadable = bad;
    try { await sendMessage(); out.push("ok"); } catch (e) { out.push(e.message); }
  }
  console.log(JSON.stringify([out, emitted, posted.length]));
})();"""
        out, emitted, posted = json.loads(subprocess.run(["node", "-e", js], capture_output=True, text=True, check=True).stdout)
        info = {"by": "form", "team": "t", "member": "lead", "topic": "", "fixed": False, "text": "hello", "ok": False, "at": 7}
        self.assertEqual(out, ["files are over 25 MB", "unreadable", "ok"])
        self.assertEqual(emitted, [["sent", {**info, "error": "files are over 25 MB"}], ["sent", {**info, "error": "unreadable"}]])  # the posted one is sendTo's business
        self.assertEqual(posted, 1)

    def test_page_chat_composer_draft_stays_with_its_member(self):
        import shutil
        if not shutil.which("node"):
            self.skipTest("node not installed")
        src = page_text()
        part = src[src.index("const drafts = new Map()"):src.index("// Pins: kept on the server")]
        js = """const box = { value: "" }, say = {}, $ = id => id === "msg" ? box : id === "say" ? say : {}, guard = f => f;
let pending = [], current = null, team = "t", replyTo = null, release, sent = [];
const plugEmit = () => {}, plugLeave = () => {}, composerCheck = () => {}, plugFields = () => ({}), memSeq = 0, showChips = () => {}, fit = () => {}, setReply = () => {}, toBottom = () => {}, loadLog = () => {}, loadMembers = () => {}, quoted = () => "", b64 = async () => "", inRunQ = f => f();
const topicOf = id => id && { id };
const into = [], api = (url, body, t) => { into.push(body.topic ?? null); sent.push([t, body.name, body.text, body.files.map(f => f.name)]); return new Promise(ok => release = ok); };
""" + part + """
const go = (t, n) => { swapDraft(n && `${t}/${n}`); team = t; current = n; };
const show = () => [box.value, pending.map(f => f.name)];
(async () => {
  const out = [];
  go("t", "a"); box.value = "for a"; pending.push({ name: "f", size: 1 });
  go("t", "b"); out.push(show()); box.value = "for b";
  go("u", "a"); out.push(show());  // the same name in another team
  go("t", "a"); out.push(show());
  const p = sendMessage(); go("t", "b");  // switched while the files are being read
  await new Promise(setImmediate); release(); await p;
  out.push(show()); go("t", "a"); out.push(show()); go("t", "b"); out.push(show());
  const q = sendMessage(); await new Promise(setImmediate); release(); await q;
  go("t", "a"); go("t", "b"); out.push(show());
  // a topic of a chat has its own draft, and what it sends goes into the topic
  box.value = "plain"; swapDraft("t/b/0badcafe"); out.push(show()); box.value = "in the topic";
  const r = sendMessage(); await new Promise(setImmediate); release(); await r;
  swapDraft("t/b"); out.push(show());
  // from All a reply goes into its entry's topic; a command quotes nothing, so doesn't; a topic's tab wins
  replyTo = { topic: "0c0ffee0" };
  for (const [key, text] of [["t/b", "yes"], ["t/b", "/compact"], ["t/b/0badcafe", "here"]]) {
    swapDraft(key); box.value = text; const s = sendMessage(); await new Promise(setImmediate); release(); await s;
  }
  console.log(JSON.stringify([out, sent.slice(0, 3), into]));
})();"""
        out, sent, into = json.loads(subprocess.run(["node", "-e", js], capture_output=True, text=True, check=True).stdout)
        self.assertEqual(out, [["", []], ["", []], ["for a", ["f"]], ["for b", []], ["", []], ["for b", []], ["", []], ["", []], ["plain", []]])
        self.assertEqual(sent, [["t", "a", "for a", ["f"]], ["t", "b", "for b", []], ["t", "b", "in the topic", []]])
        self.assertEqual(into, [None, None, "0badcafe", "0c0ffee0", None, "0badcafe"])
        self.assertIn("setReply(sentName(e.from), e.text, e.topic)", src)
        self.assertIn("stash(); swapDraft(null); team = t;", src)
        self.assertIn("const key = name && chatKey(team, name, id);\n  stash(); swapDraft(key); current = name;", src)

    def test_page_chat_send_and_fire_leave_newer_drafts_and_other_chats_alone(self):
        import shutil
        if not shutil.which("node"):
            self.skipTest("node not installed")
        src = page_text()
        part = src[src.index("// a member's model or effort (the composer"):src.index("\n});\n", src.index("const saveRun =")) + 5]
        part += src[src.index("const drafts = new Map()"):src.index("// Pins: kept on the server")]
        fire = src[src.index('$("fire").onclick'):src.index("// Archive asks first")]
        js = """const els = {}, $ = id => els[id] ||= { value: "", textContent: "" }, guard = f => f;
let pending = [], current = null, team = "t", replyTo = null, logKey = null, release, loaded = 0;
const plugEmit = () => {}, plugLeave = () => {}, composerCheck = () => {}, plugFields = () => ({}), memSeq = 0, saved = new Map(), arm = () => true, nameOf = n => n, showChips = () => {}, fit = () => {}, setReply = () => {}, toBottom = () => {}, loadLog = () => {}, loadOverview = () => {}, poll = () => () => {}, quoted = () => "", b64 = async () => "", topicOf = () => undefined;
const loadMembers = async () => {};
const calls = [], api = u => u === "/api/members" ? Promise.resolve([{ name: "ann", cli: "claude" }]) : (calls.push(u), new Promise(ok => release = () => ok({})));
""" + part + fire + """
const go = (t, n) => { swapDraft(n && `${t}/${n}`); team = t; current = n; logKey = n && `${t}/${n}`; };
const box = $("msg"), show = () => [box.value, pending.map(f => f.name)], file = name => ({ name, size: 1 });
const during = async (start, meanwhile) => { const p = start(); await new Promise(setImmediate); meanwhile(); release(); await p; };
(async () => {
  const out = [];
  // a follow-up typed after switching away and back, then left behind before the send completes
  go("t", "ann"); box.value = "first"; pending.push(file("a"));
  await during(sendMessage, () => { go("t", "bob"); go("t", "ann"); box.value = "follow-up"; pending.push(file("b")); go("t", "bob"); });
  go("t", "ann"); out.push(show());
  // the same, still in the box when it completes
  await during(sendMessage, () => { go("t", "bob"); go("t", "ann"); box.value = "again"; pending.push(file("c")); });
  out.push(show());
  // an archived team's drafts go, in the box and stored; other teams keep theirs
  go("tt", "lead"); box.value = "kept"; go("t", "bob"); box.value = "bob"; go("t", "lead"); box.value = "old lead";
  dropTeamDrafts("t"); out.push(show()); go("t", "bob"); out.push(show()); go("tt", "lead"); out.push(show());
  // a late Fire answer: another team's member of that name is on screen
  go("t", "ann"); box.value = "bye"; saved.set("t/ann", 1); saved.set("u/ann", 2);
  await during($("fire").onclick, () => { go("u", "ann"); box.value = "hi"; });
  out.push([team, current, logKey, [...saved.keys()], ...show()]); go("t", "ann"); out.push(show());
  await during($("fire").onclick, () => {});
  out.push([current, logKey]);
  // a message sent while a model or effort save is pending goes after it, so it can't run with the old settings
  go("t", "ann"); calls.length = 0; saveRun("model", "ann", "opus", "t", "claude"); box.value = "after the pick";
  const p = sendMessage(); await new Promise(setImmediate); out.push([...calls]);
  release(); await new Promise(setImmediate); release(); await p; out.push([...calls, box.value]);
  console.log(JSON.stringify(out));
})();"""
        out = json.loads(subprocess.run(["node", "-e", js], capture_output=True, text=True, check=True).stdout)
        self.assertEqual(out.pop(), ["/api/model", "/api/say", ""])
        self.assertEqual(out.pop(), ["/api/model"])
        self.assertEqual(out, [["follow-up", ["b"]], ["again", ["c"]], ["", []], ["", []], ["kept", []],
                               ["u", "ann", "u/ann", ["u/ann"], "hi", []], ["", []], [None, None]])
        self.assertIn("if (t.archived) dropTeamDrafts(t.id);", src)

    def test_page_stale_working_headline(self):
        import shutil
        if not shutil.which("node"):
            self.skipTest("node not installed")
        src = page_text()
        line = lambda a: src[src.index(a):src.index("\n", src.index(a)) + 1]  # noqa: E731
        js = "const ago = ts => ts + ' ago';\n" + line("const stateOf") + line("const asOf") + """
console.log(JSON.stringify([["working: x", "idle", "2 h"], ["Working: x", "failed", "2 h"], ["working: x", "idle", null],
  ["working: x", "working", "2 h"], ["working: x", "queued", "2 h"], ["done: x", "idle", "2 h"], ["", "idle", "2 h"]].map(a => asOf(...a))));"""
        out = json.loads(subprocess.run(["node", "-e", js], capture_output=True, text=True, check=True).stdout)
        self.assertEqual(out, [" · as of 2 h ago", " · as of 2 h ago", "", None, None, None, None])

    def test_page_lead_working_headline_is_fresh_while_anyone_works(self):
        import shutil
        if not shutil.which("node"):
            self.skipTest("node not installed")
        src = page_text()
        line = lambda a: src[src.index(a):src.index("\n", src.index(a)) + 1]  # noqa: E731
        draw = src[src.index("function drawStatus"):src.index("\n}\n", src.index("function drawStatus")) + 3]
        js = """const ago = () => '3 min ago', isOpen = {}, document = {}, progress = () => null, md = () => [], st = () => 0, needsOf = () => "", mateIcons = () => {};
const h = (tag, a, ...kids) => ({ tag, cls: a?.class, kids }), el = (tag, cls, text) => ({ tag, cls, textContent: text, kids: [] });
const find = (n, c) => n && typeof n === "object" ? n.cls === c ? n : (n.kids || []).map(k => find(k, c)).find(Boolean) : undefined;
const box = { dataset: {}, kids: [], contains: () => false, querySelector(s) { return find(this, s.slice(1)); }, replaceChildren(...k) { this.kids = k; } };
let members, over; const team = 't', teamOf = () => over;
""" + "".join(line("const " + n) for n in ("stateOf", "asOf", "headline", "liveState", "teamState")) + draw + """
const out = [], lead = { name: "lead", status: "working: x", status_ts: "t" };
for (const other of [{ busy: true }, { queued: 1 }, { busy: false, queued: 0 }]) {
  members = [lead, other]; drawStatus(box, lead, { state: "idle" }, "lead"); out.push(find(box, "age")?.textContent ?? null);
}
members = [lead, { busy: false }]; over = { members: [{ name: "rita", state: "working" }] };  // the overview saw the start first
drawStatus(box, lead, { state: "idle" }, "lead"); out.push(find(box, "age")?.textContent ?? null);
out.push(teamState("lead", "idle", [{ state: "working" }]), teamState("lead", "idle", [{ state: "done" }]), teamState("qa", "idle", [{ busy: true }]));
console.log(JSON.stringify(out));"""
        out = json.loads(subprocess.run(["node", "-e", js], capture_output=True, text=True, check=True).stdout)
        self.assertEqual(out, [None, None, " · as of 3 min ago", None, "working", "idle", "idle"])

    def test_page_status_notes_label_lines_become_rows(self):
        import shutil
        if not shutil.which("node"):
            self.skipTest("node not installed")
        src = page_text()
        cut = lambda a, end: src[src.index(a):src.index(end, src.index(a)) + len(end)]  # noqa: E731
        js = """const inline = s => s.includes("`") ? "inline:" + s : s, codeBox = c => "code:" + c;
const h = (tag, a, ...kids) => ({ tag, cls: a?.class, kids });
""" + cut("const needsOf", "\n};\n") + cut("function labelOf(", "\n}\n") + cut("function md(", "\n}\n") + """
const notes = ["**Now:** nothing", "- **Item:** x", "**Needs you:** none.", "**Needs you:** merge x", "**`PATH`:** y",
  "```", "**In:** code", "```", "**one two three four:** long", "**Open:**"].join("\\n");
const table = ["a | b", "--- | ---", "**Build:** package | ok", "plain | row"].join("\\n");
const rows = md(notes, true);
console.log(JSON.stringify([rows.filter(r => r.cls?.startsWith("kv")).map(r => [r.cls, ...r.kids.map(k => k.kids[0])]), JSON.stringify(rows), JSON.stringify(md(table, true)) === JSON.stringify(md(table)), JSON.stringify(md(table, true)), JSON.stringify(md(notes)).includes('"kv')]));"""
        rows, all_notes, same, table, chat = json.loads(subprocess.run(["node", "-e", js], capture_output=True, text=True, check=True).stdout)
        self.assertEqual(rows, [["kv", "Now", "nothing"], ["kv", "Needs you", "none."], ["kv kvyou", "Needs you", "merge x"],
                                ["kv", "inline:`PATH`", "y"]])
        self.assertIn("code:**In:** code", all_notes)
        self.assertTrue(same)  # a pipe-less table's bold-label row stays in the table
        self.assertIn("**Build:** package", table)
        self.assertFalse(chat)  # chat messages get no rows

    def test_page_status_notes_plain_lines(self):
        import shutil
        if not shutil.which("node"):
            self.skipTest("node not installed")
        src = page_text()
        cut = lambda a, end: src[src.index(a):src.index(end, src.index(a)) + len(end)]  # noqa: E731
        labels = ["Needs you: OK to push", "!13656 (target master): pushed", "DAPI-13739: MR", "Go-live list (before debit_enabled): a, b",
                  "!13795 DAPI-13753: closed", "Needs you: none",
                  "Needs you : approve", "Needs you:\tapprove", "Needs you:approve"]
        plain = ["Tax-rules conflicts on hold; #34 pending.", "The pipeline is green except one job: lint", "Done. Next: review", "http://x.test/a: down",
                 "see http://x.test: down", "#49: shots", "> Note: x", "| Note: x", "1) Note: x", "(see note: x) later", "Run `a: b` now", "Open:", "A" * 33 + ": x",
                 "Go (" + "x" * 48 + "): y",
                 "[Build: logs](https://example.test/jobs)"]
        js = """const inline = s => s, codeBox = c => c;
const h = (tag, a, ...kids) => ({ tag, cls: a?.class, kids });
""" + cut("const needsOf", "\n};\n") + cut("function labelOf(", "\n}\n") + cut("function md(", "\n}\n") + f"""
const text = {json.dumps(chr(10).join(labels + [""] + plain))};
console.log(JSON.stringify([md(text, true).map(r => [r.cls, r.cls === "ln" ? r.kids[0] : r.kids[0].kids[0]]), md(text)]));"""
        rows, chat = json.loads(subprocess.run(["node", "-e", js], capture_output=True, text=True, check=True).stdout)
        self.assertEqual(rows, [["kv kvyou" if x.startswith("Needs") and not x.endswith("none") else "kv", "Needs you" if x.startswith("Needs") else x.split(": ")[0]] for x in labels] + [["ln", x] for x in plain])
        self.assertEqual(chat, ["\n".join(labels + [""] + plain)])  # chat messages stay one run of text

    def test_page_status_panel_is_not_rebuilt_when_the_stale_age_ticks(self):
        import shutil
        if not shutil.which("node"):
            self.skipTest("node not installed")
        src = page_text()
        line = lambda a: src[src.index(a):src.index("\n", src.index(a)) + 1]  # noqa: E731
        draw = src[src.index("function drawStatus"):src.index("\n}\n", src.index("function drawStatus")) + 3]
        js = """let now = '2 min ago'; const ago = () => now, isOpen = { member: true }, document = {}, progress = () => null, md = () => [], st = () => 0, needsOf = () => "", mateIcons = () => {};
const h = (tag, a, ...kids) => ({ tag, cls: a?.class, kids }), el = (tag, cls, text) => ({ tag, cls, textContent: text, kids: [] });
const find = (n, c) => n && typeof n === "object" ? n.cls === c ? n : (n.kids || []).map(k => find(k, c)).find(Boolean) : undefined;
let builds = 0; const box = { dataset: {}, kids: [], contains: () => false, querySelector(s) { return find(this, s.slice(1)); }, replaceChildren(...k) { builds++; this.kids = k; } };
""" + line("const stateOf") + line("const asOf") + line("const headline") + line("const liveState") + line("const teamState") + "const members = [], team = 't', teamOf = () => null;\n" + draw + """
const out = [], go = (state, ts) => { drawStatus(box, { status: "working: x", status_ts: ts }, { state }, "member"); out.push([builds, find(box, "age")?.textContent ?? null]); };
go("idle", null); go("idle", "t"); now = "4 min ago"; go("idle", "t"); go("working", "t");
console.log(JSON.stringify(out));"""
        out = json.loads(subprocess.run(["node", "-e", js], capture_output=True, text=True, check=True).stdout)
        self.assertEqual(out, [[1, ""], [1, " · as of 2 min ago"], [1, " · as of 4 min ago"], [2, None]])

    def test_page_member_status_panel_gets_no_live_line_on_the_lead_tab(self):
        page = page_text()  # a live line alone would unhide an empty panel
        self.assertIn('drawStatus($("status"), other, other && state(other.name), "member")', page)
        self.assertIn('const other = m?.name === "lead" ? null : m;', page)

    def test_page_ctx_shows_the_compaction_limit(self):
        page = page_text()  # the composer's ring; "ctx 48k of 200k" in its tooltip
        self.assertIn("`ctx ${tok(c.tokens)} of ${tok(cut)}: ", page)
        self.assertNotIn("c.tokens / c.window", page)

    def test_page_turns_member_names_into_mention_chips(self):
        page = page_text()
        fn = page[page.index("const mention = "):page.index("function inline")]
        self.assertIn("list.find(x => x.name === t.slice(1))", fn)  # only real members
        self.assertIn("(?<=\\W)", fn)  # word start only: a@qa.com stays text
        self.assertIn('class: "mention"', fn)
        self.assertIn("mention(m.name, t, id)", fn)
        self.assertIn('onclick: () => { location.hash = `#/teams/${t || team}/chat/${name}`; }', fn)  # a link, from Activity too
        journal = page[page.index("function drawJournal"):]
        self.assertIn("[mention(by.name, text.slice(0, len), j.t.id), chips(text.slice(len))] : chips(text)", journal)  # Activity lines use the same chips
        self.assertIn("named ? named.test(l) : journalLine(l, j.members).by?.name === who", journal)  # by author, unless "mentioning" is picked
        self.assertNotIn("innerHTML", fn)
        self.assertIn("mentions(p)", page[page.index("function inline"):page.index("// Copy:")])  # code spans are split out first
        self.assertTrue((ROOT / "lead.md").read_text().count("@name (e.g. @qa)"))

    @unittest.skipUnless(shutil.which("node"), "needs node")
    def test_page_report_card(self):
        src, members = page_text(), (ROOT / "members.js").read_text()
        js = """const h = (tag, props, ...kids) => ({ tag, ...props, kids: kids.flat(Infinity).filter(k => k != null && k !== false && k !== ""), replaceWith(n) { this.now = n; }, append(...k) { this.kids.push(...k); } });
const el = (tag, cls, text) => h(tag, { class: cls }, text), lineIcon = () => h("svg"), md = s => s, copyText = async () => {}, uiZoom = () => 1;
const fileUrl = f => f.path, viewImage = () => {}, toBottom = () => {};
let thumbWait = [], thumbsBusy = false, pinned = false, view = "team", team = "t", files = [];
const api = async () => files, chatImages = () => [];
""" + re.search(r"^const IMG = .*", members, re.M).group() + "\n" + src[src.index("function thumb("):src.index("// Messages waiting for the selected member")] \
            + src[src.index("function inline("):src.index("// Copy:")] + src[src.index("// A report of finished work"):src.index("function draw(")] + r"""
const text = c => typeof c === "string" ? c : c.kids.map(text).join("");
const find = (n, cls, out = []) => { if (n.class?.split(" ").includes(cls)) out.push(n); for (const k of n.kids || []) if (k.kids) find(k, cls, out); return out; };
const full = "Branch: `coteam/front-x`\nCommit: 4d86ae5f00\nTests: Ran 321 tests in 20s OK (skipped=1)\nScreenshots: /tmp/a.png, /x/uploads/front/20260101-120000-abcdef-b.png, /tmp/run.log\nNot checked: WebKit\n\nWhat changed:\n- a card";
const report = reportOf(full), none = [
  "Done.\nBranch: x", "Tests: 3 passed\n\nmore", "Commit: message wording fixed", "Branch: new parser for reports", " Branch: x", "branch: x", "Branch:", "Not checked: x\n"].map(reportOf);
const badge = s => testResult(s);
const card = reportCard(report, new Date().toISOString());
const chips = find(card, "rc-chip").map(c => [c.tag, text(c)]);
const waiting = thumbWait.map(p => p.path), chip = thumbWait[0].chip;
const gone = find(card, "rc-shots")[0].kids[1];  // another team's upload: the picture is a 404
gone.kids[0].onerror();
(async () => {
  await showThumbs();
  const early = [!!chip.now, thumbWait.length];
  files = [{ path: "/tmp/a.png", exists: true }];
  await showThumbs();
  const prose = s => { const c = find(reportCard({ Branch: "x", Tests: s }, ""), "prose")[0]; return [c.title === s, c.kids[1].kids.map(k => typeof k === "string" ? k : [k.tag, text(k)])]; };
  console.log(JSON.stringify({ prose: ["`./check.sh` green", "./tools/check.sh green, build `proto/build/obby-yard-slice-long-name.rbxl` ok", "x".repeat(59) + "` tail", "x".repeat(59) + "`tail`", "x".repeat(55) + "`code`", "one ` stray"].map(prose), report, none, chips, waiting, early, late: [chip.now.tag, chip.now.title, thumbWait.length], nc: text(find(card, "rc-nc")[0]),
    shots: find(card, "rc-shots")[0].kids.map(k => k.tag), gone: [gone.now.tag, gone.now.class, text(gone.now)], crlf: reportOf("Branch: x\r\nCommit: 4d86ae5\r\n\r\ndone"),
    tests: ["Ran 5 tests in 1s\n OK", "Ran 214 tests FAILED (failures=1, errors=1, skipped=2, expected failures=3)", "2 failed, 212 passed", "212 passed / 0 failed, 1 skipped", "12 passed, 1 error", "Ran 5 tests in 1s OK (expected failures=2)"].map(badge),
    unsure: ["all green", "212/214 passed", "2 of 214 failed", "1,214 passed", "3 passed and 4 passed", "Ran 3 tests OK; lint: 1 failed", "Ran 3 tests OK, Ran 4 tests FAILED (failures=1)", "Ran 3 tests FAILED", "5 passed, FAIL",
      "5 passed, 1 failure", "5 passed, 2 of 7 failed", "Ran 3 tests OK; 1 failure in lint", "5 passed, 1 timed out"].map(badge) }));
})();
"""
        out = json.loads(subprocess.run(["node", "-e", js], capture_output=True, text=True, check=True).stdout)
        self.assertEqual(out["report"], {"Branch": "coteam/front-x", "Commit": "4d86ae5f00", "Tests": "Ran 321 tests in 20s OK (skipped=1)", "Not checked": "WebKit",
                                         "Screenshots": "/tmp/a.png, /x/uploads/front/20260101-120000-abcdef-b.png, /tmp/run.log", "rest": "What changed:\n- a card"})
        self.assertEqual(out["none"], [None] * 8)  # anything else stays plain text
        self.assertEqual(out["chips"], [["span", "coteam/front-x"], ["button", "4d86ae5"], ["span", "320 passed1 skipped"], ["span", "/tmp/a.png"], ["span", "/tmp/run.log"]])
        self.assertEqual(out["shots"], ["span", "a", "span"])  # an upload is a thumbnail at once
        self.assertEqual(out["gone"], ["span", "rc-chip path", "/x/uploads/front/20260101-120000-abcdef-b.png"])  # not a dead link
        self.assertEqual(out["crlf"], {"Branch": "x", "Commit": "4d86ae5", "rest": "done"})
        self.assertEqual(out["waiting"], ["/tmp/a.png"])  # a .log is never a picture
        self.assertEqual((out["early"], out["late"]), ([False, 1], ["a", "/tmp/a.png", 0]))  # a team file once the list has it
        self.assertEqual(out["nc"], "Not checked: WebKit")
        self.assertEqual(out["tests"], [{"ok": "5 passed", "skipped": 0}, {"bad": "2 of 214 failed", "skipped": 2}, {"bad": "2 of 214 failed", "skipped": 0},
                                        {"ok": "212 passed", "skipped": 1}, {"bad": "1 of 13 failed", "skipped": 0}, {"ok": "3 passed", "skipped": 0}])
        self.assertEqual(out["unsure"], [None] * 13)  # never a green badge on a guess
        self.assertEqual(out["prose"], [[True, [["code", "./check.sh"], " green"]],  # words it can't read: text, with `code` as code
                                        [True, ["./tools/check.sh green, build ", ["code", "proto/build/obby-yard-slice-l"], "…"]],  # the cut closes its code span
                                        [True, ["x" * 59 + "`", "…"]],  # a stray one, with none past the cut, stays
                                        [True, ["x" * 59, "…"]], [True, ["x" * 55, ["code", "code"], "…"]], [True, ["one ` stray"]]])
        self.assertIn('const report = from !== " you" && e.from !== "coteam" && ["msg", "reply"].includes(e.kind) && reportOf(e.text)', src)  # agents' words only

    def test_page_folds_only_long_messages_from_other_members(self):
        page = page_text()
        self.assertIn('from === " peer" && ["msg", "reply"].includes(e.kind)) { foldPeer(', page)
        fold = page[page.index("function foldPeer"):page.index("async function loadLog")]
        self.assertIn('"aria-expanded"', fold)
        self.assertIn("scrollHeight <= body.clientHeight + line", fold)  # short ones lose the fold and get no button
        self.assertNotIn("innerHTML", fold)

    def test_page_pins_live_in_the_chat_header_and_open_over_the_log(self):
        page, css = page_text(), (ROOT / "app.css").read_text()
        self.assertRegex(page, r'id="pinbtn" type="button" aria-expanded="false" aria-controls="pins" hidden></button>\s*<button class="small" id="terminal"[^>]*>Terminal</button>\s*<button class="small" id="stop"')
        self.assertIn('<div id="logbox"><div id="pins"', page)
        self.assertIn("#pins { position: absolute;", css)  # takes no row of its own
        fn = page[page.index("function drawPins"):page.index("async function loadPins")]
        self.assertIn("btn.hidden = dock || !pins.length;", fn)
        self.assertIn("box.hidden = dock ? !pins.length : !pinsOpen;", fn)
        self.assertIn("(at === btn && !pins.length)", fn)  # the last pin removed under a focused button
        switch = page[page.index("function switchTeam"):]
        self.assertIn("pins = []; drawPins();", switch[:switch.index("\n}")])  # the old team's pins go at once
        self.assertIn("pin(true);", switch[:switch.index("\n}")])  # and its jump-down button
        self.assertIn('e.key !== "Escape" || !pinsOpen', fn)
        self.assertRegex(page[page.index("async function jumpPin"):], r"if \(!b\) return;.*\n  closePins\(\);")

    def test_page_send_is_guarded_and_poll_errors_clear_only_their_own_text(self):
        page = page_text()
        self.assertIn("if (sending) return;", page)  # a second Enter while the first is in flight
        self.assertIn("finally { sending = false; }", page)
        self.assertIn("pollErr.get(fn) === $(\"err\").textContent", page)  # a poll never clears an action's error

    def test_page_jump_button_follows_pinned_and_keeps_new_as_its_own_flag(self):
        page = page_text()
        self.assertIn("b.hidden = pinned;", page)  # shown whenever the log is scrolled up
        self.assertIn("Jump to the latest message", page)
        self.assertIn("newmsg: unseen", page)  # a chat we come back to keeps its 'new' state
        self.assertNotIn('$("newmsg").hidden', page)

    def test_page_log_pins_again_when_a_shrink_leaves_the_reader_at_the_bottom(self):
        # the scroll handler under node: a reader who went up a little is not pulled down, but when the content under them goes (a
        # draft) the browser clamps scrollTop to the new bottom, which is a scroll "up": the log is at the bottom, so the round ↓ goes
        import shutil
        if not shutil.which("node"):
            self.skipTest("node not installed")
        chat = (ROOT / "chat.js").read_text()
        js = """const els = {}, $ = id => els[id] ||= { hidden: true, classList: { toggle() {} }, setAttribute() {}, removeAttribute() {} };
let pinned = true, lastTop = 1000, tab = "chat", logKey = null, lineWait = null; const markSoon = () => {}, catchUp = () => {};
""" + chat[chat.index("function restoreScroll"):chat.index("const unreadLine")].split("// The one place")[0] + chat[chat.index("let unseen = false;"):chat.index("// A pinned log stays at the bottom")] + """
const log = $("log"), out = [];
const scroll = (top, height) => { Object.assign(log, { scrollTop: top, scrollHeight: height, clientHeight: 500 }); log.onscroll({ target: log }); out.push([pinned, !$("newmsg").hidden]); };
scroll(1000, 1500);  // at the bottom
scroll(995, 1500);   // up 5 px during a streaming answer: unpinned, the button is there
scroll(970, 1500);   // up some more
scroll(900, 1400);   // the content below went: clamped to the new bottom
scroll(895, 1400);   // up 5 again: a reader again
scroll(898, 1400);   // down to 2 px from the bottom: pinned
scroll(850, 1400);   // up
scroll(850, 1350);   // the same scrollTop: not a movement, no change
// a real one-screen-pixel move up after a jump left the log unpinned at the bottom (interface size 16: 0.625 px): stays unpinned
scroll(1000, 1500); pin(false); scroll(999.375, 1500);
// size 15: the clamp lands at 998.4 where the maximum reads 1000: still the bottom
scroll(1100, 1600); scroll(1060, 1600); scroll(998.4, 1500);
// leaving an unpinned chat above a draft and reopening it: the saved place is past the new maximum
let top = 0, max = 1000;
Object.defineProperty(log, "scrollTop", { get: () => top, set: v => { top = Math.min(v, max); } });
Object.assign(log, { offsetParent: {}, scrollHeight: 1500, clientHeight: 500 }); pin(false); lastTop = 1060; restoreScroll(); out.push([pinned, !$("newmsg").hidden, lastTop]);
pin(false); lastTop = 900; restoreScroll(); out.push([pinned, !$("newmsg").hidden, lastTop]);  // a place that still exists is kept
console.log(JSON.stringify(out));
"""
        out = json.loads(subprocess.run(["node", "-e", js], capture_output=True, text=True, check=True).stdout)
        self.assertEqual(out, [[True, False], [False, True], [False, True], [True, False], [False, True], [True, False], [False, True], [False, True],
                               [True, False], [False, True], [True, False], [False, True], [True, False], [True, False, 1000], [False, True, 900]])

    def test_page_jump_to_an_entry_keeps_a_log_that_fits_pinned(self):
        # showEntry (pins, search hits, a moved message's stub link) unpinned even when the log can't scroll, so a short chat got the ↓
        import shutil
        if not shutil.which("node"):
            self.skipTest("node not installed")
        chat = (ROOT / "chat.js").read_text()
        i = chat.index("function showEntry")
        js = """let pinned = true, lastTop = 0; const pin = v => { pinned = v; }, out = [];
""" + chat[i:chat.index("\n}\n", i) + 3] + """
const log = { offsetTop: 0, scrollTop: 0, scrollHeight: 400, clientHeight: 500 }, $ = () => log, box = { offsetTop: 100, classList: { add() {}, remove() {} } };
showEntry(box); out.push(pinned);  // fits: the message is in view at the bottom
Object.assign(log, { scrollHeight: 1500 }); Object.defineProperty(log, "scrollTop", { get() { return 94; }, set() {} });
showEntry(box); out.push(pinned);  // a taller log, jumped to the middle
console.log(JSON.stringify(out));
"""
        out = json.loads(subprocess.run(["node", "-e", js], capture_output=True, text=True, check=True).stdout)
        self.assertEqual(out, [True, False])

    def test_page_log_ignores_its_own_scroll_event_and_follows_layout_when_pinned(self):
        page = page_text()
        self.assertIn("if (l.scrollTop !== lastTop) {", page)  # a scroll with no movement never unpins
        self.assertIn("else if (pinned && dist >= 1) toBottom();", page)  # a restore measured in a taller box lands short
        self.assertIn('new ResizeObserver(() => { if (pinned && $("log").offsetParent) toBottom(); }).observe($("log"))', page)
        self.assertIn('...(noComposer ? [" ", badge(m, shownModel(m, state(m.name)))] : [])', page)  # no badge beside the model button
        self.assertIn(":root:not([data-theme=light]) #newmsg.round", page)  # dark-only contrast
        self.assertRegex(page, r"#newmsg\.round \{[^}]*justify-content: center;")  # the base button rule only centers vertically

    def test_page_answers_are_tagged_with_what_they_reply_to(self):
        page = page_text()
        self.assertIn('h("button", { class: "answers", type: "button", onclick: () => src.scrollIntoView', page)  # a keyboard-reachable button
        self.assertIn('if (name === "lead") box.classList.add("quiet")', page)  # the lead's chat dims member reports...
        self.assertNotIn('src._in.from !== "you") box.classList.add("quiet")', page)  # ...not the lead's own summaries
        self.assertIn("lastIn = [...old.nodes].reverse().find(n => n._in)", page)  # survives the chat cache
        self.assertIn(".entry.quiet", page)

    def test_page_composer_grows_to_show_its_whole_placeholder(self):
        # checked in headless Chrome: scrollHeight ignores a placeholder, so fit() measures it in a hidden copy
        # (never writing the real textarea's value: that aborts dictation/IME), and polls refit only when the hint changes
        page = page_text()
        fit = page[page.index("function fit()"):page.index('window.addEventListener("resize", fit)')]
        self.assertIn("cloneNode", fit)
        self.assertNotIn("m.value =", fit)
        self.assertIn("MSG_SHORT", page[page.index("const hint"):page.index("function fit()")])
        self.assertIn('if ($("msg").placeholder !== hint()) fit();', page)

    def test_page_chat_scroll_is_pinned_only_by_the_user(self):
        # checked in headless Chrome: only the log's own scroll events (and sending / picking a member) change `pinned`,
        # so panels, the composer and thumbnails can't move a reader; a floating button leads back down
        page = page_text()
        self.assertIn('<button id="newmsg" type="button" hidden>', page)
        self.assertNotIn("model-toggle", page)  # the chat header has no Model button; models are set at hire or with `coteam model`
        self.assertIn(".two.three { grid-template-columns: repeat(3, 1fr); }", page)  # Model, Effort, Groups in one row; stacked on phones
        self.assertIn("    .dash, .two, .two.three,", page)
        self.assertIn("form.grid select { appearance: none;", page)  # same box as an input in WebKit too, so fields line up
        self.assertEqual(page.count(" pinned = "), 2)  # the declaration and pin(): the only writer
        self.assertNotIn("scrollTop = $(", page)  # every scroll to the end goes through toBottom()

    def test_page_working_dot_turns_in_step_with_the_clock(self):
        import shutil
        if not shutil.which("node"):
            self.skipTest("node not installed")
        page = page_text()
        line = lambda a: page[page.index(a):page.index("\n", page.index(a)) + 1]  # noqa: E731
        js = """const h = (tag, a) => a.style, Date = { now: () => 10000000 + t }; let t = 0;
""" + line("const spin") + line("const st =") + """
console.log(JSON.stringify([st("working"), (t = 700, st("working")), st("idle"), spin(0)]));"""
        out = json.loads(subprocess.run(["node", "-e", js], capture_output=True, text=True, check=True).stdout)
        # a dot made 0.7 s later starts 0.7 s further into the 2.4 s turn, so both show the same angle
        self.assertEqual(out, ["animation-delay: -1600ms", "animation-delay: -2300ms", False, False])
        turn = re.search(r"\.st\.working \{ animation: spin ([\d.]+)s linear infinite", page).group(1)
        self.assertIn(f"Date.now() % {int(float(turn) * 1000)}", page)

    def test_page_details_panel_dates_the_status_marks_members_and_lists_the_team_facts(self):
        import shutil
        if not shutil.which("node"):
            self.skipTest("node not installed")
        page = page_text()
        fn = lambda name: page[page.index(f"function {name}("):page.index("\n}\n", page.index(f"function {name}(")) + 3]  # noqa: E731
        line = lambda a: page[page.index(a):page.index("\n", page.index(a)) + 1]  # noqa: E731
        js = r"""const h = (tag, a, ...kids) => ({ tag, a, cls: a?.class, kids: kids.flat(Infinity).filter(x => x != null && x !== false) }), el = (tag, cls, text) => h(tag, { class: cls }, text);
const text = n => typeof n === "string" ? n : (n.kids || []).map(text).join(""), all = n => typeof n === "string" ? [] : [n, ...n.kids.flatMap(all)];
const find = (n, c) => all(n).find(x => x.cls === c);
const ago = () => "4 min ago", isOpen = {}, document = { activeElement: null }, progress = () => null, md = () => [], needsOf = () => "";
const st = s => ({ tag: "i", cls: `st ${s}`, kids: [], "aria-label": s, getAttribute(k) { return this[k]; } });
// a status row's label: what mateIcons reads and writes
const label = textContent => ({ textContent, icon: null, querySelector() { return this.icon; }, prepend(i) { this.put(i); }, put(i) { this.icon = i; i.remove = () => { this.icon = null; }; i.replaceWith = n => this.put(n); } });
const rows = ["Back", "@qa (reviews)", "Branch"].map(label);
const box = { dataset: {}, kids: [], parentNode: { id: "insp" }, contains: () => false, replaceChildren(...k) { this.kids = k; }, querySelectorAll: () => rows, querySelector(s) { return find({ kids: this.kids }, s.slice(1)); } };
let ov = { members: [{ name: "back", display: "Back", state: "working" }, { name: "qa", display: "QA", state: "queued" }] };
const team = "a", teamOf = () => ov, members = [];
""" + "".join(line("const " + n) for n in ("stateOf", "asOf", "headline", "liveState", "teamState")) + fn("mateIcons") + fn("drawStatus") + r"""
const out = {}, lead = { name: "lead", status: "working: x\nBack: y", status_ts: "t" };
ov.members.forEach(m => m.state = "idle");
drawStatus(box, lead, { state: "idle" }, "lead");
out.heading = [text(find({ kids: box.kids }, "shead")), find({ kids: box.kids }, "when").textContent, find({ kids: box.kids }, "age").textContent ?? text(find({ kids: box.kids }, "age"))];
ov.members[0].state = "working";
drawStatus(box, lead, { state: "idle" }, "lead");
const icons = () => rows.map(r => r.icon && [r.icon.className ?? r.icon.cls, r.icon["aria-label"]]);
out.icons = icons();
// nothing folds in the panel, whatever is remembered above the log
out.fold = [find({ kids: box.kids }, "sfold").tag, !!find({ kids: box.kids }, "chev"), !!find({ kids: box.kids }, "notes entry")];
ov.members.shift(); drawStatus(box, lead, { state: "idle" }, "lead"); out.fired = icons();  // Back was fired: the icon goes
// a pin's day: the time today, else the date, with the year when it isn't this one
const time = () => "10:00", now = new Date(), early = new Date(now.getFullYear(), 0, now.getMonth() || now.getDate() > 1 ? 1 : 2, 12);
""" + page[page.index("const pinWhen"):page.index("const pinKey")] + r"""
out.when = [pinWhen(now), pinWhen(early).includes(String(now.getFullYear())), pinWhen(new Date(2001, 4, 5, 12)).includes("2001")];
// the team's facts: a line in the team's header, labelled rows with the meter in the panel
const facts = { kids: [], replaceChildren(...k) { this.kids = k; this.textContent = k.map(text).join(" "); } }, $ = () => facts;
let dock = false; const docked = () => dock, spendFact = () => h("span", null, "$1 of $2 cap"), meter = () => h("div", { class: "meter" });
""" + fn("drawFacts") + r"""
ov = { repo: "/x/web", base: "origin/main", allow_domains: ["a", "b"], members: [1, 2], cap_usd: 2, last: "t" };
drawFacts(); out.line = [facts.kids.map(text), facts.title === facts.textContent];
dock = true; drawFacts();
const dl = facts.kids[0]; out.panel = [dl.tag, dl.kids.map(text), !!find(dl, "meter"), facts.title];
ov = { ...ov, repo: null, base: null, allow_domains: null, cap_usd: null }; drawFacts(); out.bare = [facts.kids[0].kids.map(text), !!find(facts.kids[0], "meter")];
// a pin is a button: its links and @names stay words
const link = (href, t) => h("a", { href }, t), mentions = t => h("button", { class: "mention" }, t);
""" + fn("inline") + r"""
const pin = inline("**[doc](https://x.y/a)** by @back at https://z.io. `c`", true), tags = all({ kids: pin }).map(n => n.tag).filter(Boolean);
out.pin = [text({ kids: pin }), tags];
console.log(JSON.stringify(out));"""
        out = json.loads(subprocess.run(["node", "-e", js], capture_output=True, text=True, check=True).stdout)
        self.assertEqual(out["heading"], ["Team status", "as of 4 min ago", ""])  # stale: muted, the age only in the heading
        self.assertEqual(out["icons"], [["st working", "working"], ["st idle", "idle"], None])
        self.assertEqual(out["fold"], ["div", False, True])
        self.assertEqual(out["fired"], [None, ["st idle", "idle"], None])
        self.assertEqual(out["when"], ["10:00", False, True])
        self.assertEqual(out["line"], [["sandbox on", "web @ origin/main", "2 members", "$1 of $2 cap", "active 4 min ago"], True])
        self.assertEqual(out["panel"], ["dl", ["Repo", "web @ origin/main", "Sandbox", "on, 2 domains allowed", "Members", "2", "Spend", "$1 of $2 cap"], True, ""])
        self.assertEqual(out["bare"], [["Repo", "none", "Sandbox", "off", "Members", "2", "Spend", "$1 of $2 cap"], False])
        self.assertEqual(out["pin"], ["doc by @back at https://z.io. c", ["b", "code"]])

    def test_page_inspector_moves_the_status_pins_and_facts_beside_the_chat_and_back(self):
        src = (Path(__file__).parent.parent / "chat.js").read_text()
        cut = lambda a, b: src[src.index(a):src.index(b)]
        js = r"""
const els = {}, saved = {}, calls = { render: 0, fit: 0 }, document = { body: "body", activeElement: "body" };
class N {
  constructor(id) { this.id = id; this.kids = []; this.parent = null; this.dataset = {}; this.attrs = {}; this.hidden = false; this.cls = new Set(); if (id === "insp-member") this.append(new N("dl")); }
  get lastElementChild() { return this.kids.at(-1); }
  take(ns) { for (const n of ns) { if (n.contains(document.activeElement)) document.activeElement = document.body; n.parent?.kids.splice(n.parent.kids.indexOf(n), 1); n.parent = this; } return ns; }
  append(...ns) { this.kids.push(...this.take(ns)); }
  prepend(...ns) { this.take(ns); this.kids.unshift(...ns); }
  before(...ns) { const p = this.parent; p.take(ns); p.kids.splice(p.kids.indexOf(this), 0, ...ns); }
  after(...ns) { const p = this.parent; p.take(ns); p.kids.splice(p.kids.indexOf(this) + 1, 0, ...ns); }
  get children() { return this.kids; }
  get isConnected() { return true; }
  get textContent() { return this.text || ""; }
  set textContent(v) { this.text = v; this.writes = (this.writes || 0) + 1; }
  appendChild(n) { this.append(n); return n; }
  remove() { this.parent.kids.splice(this.parent.kids.indexOf(this), 1); this.parent = null; }
  get classes() { return (this.a?.class || "").split(" "); }
  replaceChildren(...k) { for (const n of this.kids) { if (n.contains(document.activeElement)) document.activeElement = document.body; n.parent = null; } this.kids = []; this.append(...k); }
  setAttribute(k, v) { this.attrs[k] = v; }
  contains(n) { return !!n && (n === this || this.kids.some(c => c.contains(n))); }
  querySelectorAll(sel) { const hit = n => sel === "li" ? n.tag === "li" : sel[0] === "." && n.classes.includes(sel.slice(1)); return this.kids.flatMap(c => [...(hit(c) ? [c] : []), ...c.querySelectorAll(sel)]); }
  querySelector(sel) { return this.querySelectorAll(sel)[0] || null; }
  addEventListener() {}
  focus() { for (let n = this; n; n = n.parent) if (n.hidden) return; document.activeElement = this; }
}
const $ = id => els[id] ||= new N(id), kids = id => $(id).kids.map(n => n.id).join(" ");
$("tab-chat").append($("conv"), $("insp"));
$("conv").append($("conv-head"), $("lead-status"), $("bg"), $("status"), $("logbox"));
$("logbox").append($("pins"), $("log"));
$("thead").append($("t-name"), $("t-facts"));
$("insp").append($("insp-member"), $("insp-team"));
const node = (tag, a, ...k) => { const n = new N(tag); n.tag = tag; n.a = a; n.classList_ = null; n.append(...k.filter(x => typeof x !== "string")); n.text = k.filter(x => typeof x === "string").join(""); return n; };
const el = (tag, cls, text) => node(tag, { class: cls }, ...(text ? [text] : [])), h = node, tok = n => `${n / 1000}k`;
const localStorage = { getItem: k => saved[k] ?? null, setItem: (k, v) => { saved[k] = v; } };
let listen; const window = { addEventListener: (t, f) => { if (t === "resize") listen = f; } };  // the plan line listens for releases too
let zoomed = 1, innerWidth = 1100; const uiZoom = () => zoomed;
Object.defineProperty(N.prototype, "classList", { get() { const n = this; return { contains: c => n.cls.has(c) || n.classes.includes(c), toggle: (c, on) => on ? n.cls.add(c) : n.cls.delete(c) }; } });
let tab = "chat"; const render = () => calls.render++, fit = () => calls.fit++, guard = f => f, time = () => "T", stamp = ts => "full " + ts, jumpPin = null, setPin = null;
const drawFacts = () => {}, inline = s => s;
const compacting = () => null, ctime = () => "t";
const CLI_NAMES = { claude: "Claude" }, modelLabel = (c, v) => v, shownModel = m => m.model, effortChoices = () => ({ dflt: "high" }), ctxText = () => ({ pct: 10 });
""" + cut('const folderOf', 'function drawTools') + cut('// The inspector, right of the chat', '// Sandbox blocks') + cut('let pins = [], pinsOpen', 'function closePins') + cut('const openKey', 'function toggleStatus') + r"""
const where = () => [kids("tab-chat"), kids("conv"), kids("logbox"), kids("insp"), kids("insp-team"), kids("thead")];
const state = () => [docked(), $("insp").hidden, $("pins").hidden, $("pinbtn").hidden, $("inspbtn").hidden, $("inspbtn").attrs["aria-expanded"]];
const out = { open: isOpen.lead };
pins = [{ key: "k", who: "you", ts: "t", text: "x" }];
const home = where();
drawInsp(); out.docked = [where(), state()];
out.stamp = $("pins").querySelectorAll(".meta")[0].a.title;
drawInsp(); out.same = calls.render;
$("inspbtn").onclick(); out.folded = [String(where()) === String(home), state(), saved["coteam.insp"], calls.fit];
$("inspbtn").onclick(); out.again = [docked(), saved["coteam.insp"]];
// a window resize docks and folds the panel: the composer is measured again, and focus stays on what moved
const status = $("lead-status"), toggle = status.appendChild(new N("toggle"));
const resize = (small, on) => { on.focus(); const fits = calls.fit; innerWidth = small ? 900 : 1100; listen(); return [document.activeElement.id || document.activeElement.classes[0], calls.fit - fits]; };
out.moved = [resize(true, toggle), resize(false, toggle), resize(true, $("insp-set")), resize(false, $("t-gear"))]; innerWidth = 1100; listen();
const pinned = () => $("pins").querySelectorAll("li"), focused = () => { const e = document.activeElement; return [pinned().findIndex(li => li.contains(e)), e.classes?.[0] || e.id]; };
out.folds = resize(true, pinned()[0].querySelector(".small"))[0] === "pinbtn"; innerWidth = 1100; listen();
// Unpin goes on to the next pin, else the previous one, else the composer
const pin = key => ({ key, who: "you", ts: "t", text: key }), unpin = (i, cls = ".small") => { pinned()[i].querySelector(cls).focus(); pins = pins.filter((_, j) => j !== i); drawPins(); return focused(); };
pins = ["a", "b", "c"].map(pin); drawPins(); out.unpin = [unpin(0), unpin(1), unpin(0, ".jump")];
tab = "settings"; drawInsp(); out.settings = [String(where()) === String(home), $("inspbtn").attrs["aria-expanded"]];
tab = "chat"; innerWidth = 900; listen(); out.narrow = [docked(), $("inspbtn").hidden];
innerWidth = 1100; zoomed = 16 / 13; drawInsp(); out.zoomed = [docked(), $("inspbtn").hidden];
innerWidth = 1280; drawInsp(); out.zoomed.push(docked()); zoomed = 1;
// the spend link moves back to the team's header with the facts; where that header is hidden, the gear takes the focus
const spend = $("t-facts").appendChild(new N("t-spend"));
out.spend = [false, true].map(gone => { innerWidth = 1100; listen(); spend.focus(); $("thead").hidden = gone; innerWidth = 900; listen(); return document.activeElement.id; });
$("thead").hidden = false; innerWidth = 1100; listen();
const about = $("insp-member"), m = { cli: "claude", model: "opus", effort: null, context: { tokens: 1000, limit: 10000 }, workdir: "/w/qa", repo: "/r", branch: "b", groups: [] };
const rows = () => about.lastElementChild.children;
drawAbout(m, {}, "2 turns"); out.about = rows().map(r => r.text);
const model = rows()[1], writes = model.writes;
drawAbout(m, {}, "3 turns"); out.kept = [rows()[1] === model, model.writes === writes, rows().at(-1).text];
drawAbout(null, null, ""); out.none = [about.hidden, rows().length];
console.log(JSON.stringify(out));
"""
        out = json.loads(subprocess.run(["node", "-e", js], capture_output=True, text=True, check=True).stdout)
        self.assertEqual((out["open"], out["stamp"]), (False, "full t"))  # folded above the chat; a pin's full date on hover
        self.assertEqual(out["docked"], [["conv insp", "conv-head status logbox", "log", "lead-status insp-member bg pins insp-team", "t-facts", "t-name"],
                                         [True, False, False, True, False, "true"]])  # pins listed, no pin button
        self.assertEqual(out["same"], 1)  # nothing moves again on a poll or another route
        self.assertEqual(out["folded"], [True, [False, True, True, False, False, "false"], "0", 2])
        self.assertEqual(out["moved"], [["toggle", 1], ["toggle", 1], ["t-gear", 1], ["insp-set", 1]])
        self.assertEqual(out["spend"], ["t-spend", "t-gear"])
        self.assertTrue(out["folds"])  # a focused pin that folds away leaves focus on the pin button
        self.assertEqual(out["unpin"], [[0, "small"], [0, "small"], [-1, "msg"]])
        self.assertEqual(out["again"], [True, "1"])
        self.assertEqual(out["settings"], [True, "true"])
        self.assertEqual(out["narrow"], [False, True])
        self.assertEqual(out["zoomed"], [False, True, True])  # 1100px at size 16 is too narrow to dock; 1280 is not
        self.assertEqual(out["about"], ["Runs on", "Claude, opus · high (default)", "Context", "1k of 10k (10%)",
                                        "Folder", "worktree", "Branch", "b", "Spent", "2 turns"])
        self.assertEqual(out["kept"], [True, True, "3 turns"])  # only the changed row is written
        self.assertEqual(out["none"], [True, 0])

    def test_page_chat_background_is_restored_and_chosen(self):
        import shutil
        if not shutil.which("node"):
            self.skipTest("node not installed")
        src = page_text()
        part = src[src.index("// Chat background (app.css"):src.index("// Thumbnails under replies.")]
        js = "const log = {}, $ = () => log, store = {}, localStorage = { getItem: k => store[k] ?? null };\n" + \
             'store["coteam.chatbg"] = process.argv[1];\n' + part + \
             'const out = [log.className]; for (const v of ["plus", "toString", ""]) { setChatBg(v); out.push(log.className); }\n' + \
             "console.log(JSON.stringify([out, Object.keys(CHAT_BGS)]));"
        run = lambda saved: json.loads(subprocess.run(["node", "-e", js, saved], capture_output=True, text=True, check=True).stdout)
        out, names = run("grid")
        self.assertEqual((out, run("nonsense")[0][0]), (["bg-grid", "bg-plus", "", ""], ""))  # only the known ones become a class
        self.assertEqual(names, ["dots", "grid", "plus", "fade"])
        css = (ROOT / "app.css").read_text()
        for name in names:
            self.assertRegex(css, rf"\.bg-{name} \{{ --ink: var\(--(bg|sunk)\);")
        # light Fade: red error text keeps 4.5:1 on the darkest the fade gets, its top
        light = dict(re.findall(r"--(\w+): #(\w{3,6})", re.search(r":root\[data-theme=light\] \{([^}]*)\}", css).group(1)))
        share = int(re.search(r"data-theme=light\] \.bg-fade \{ --ink: color-mix\(in srgb, var\(--bg\) (\d+)%, var\(--panel\)\)", css).group(1)) / 100
        rgb = lambda c: [int(c[i:i + 2], 16) for i in (0, 2, 4)] if len(c) == 6 else [int(x * 2, 16) for x in c]
        lum = lambda c: sum(k * (v / 3294.6 if v <= 10 else ((v / 255 + .055) / 1.055) ** 2.4) for k, v in zip((.2126, .7152, .0722), c))
        top = [a * share + b * (1 - share) for a, b in zip(rgb(light["bg"]), rgb(light["panel"]))]
        self.assertGreaterEqual((lum(top) + .05) / (lum(rgb(light["block"])) + .05), 4.5)
        self.assertIn("linear-gradient(var(--ink), var(--panel)", css)
        settings = (ROOT / "settings.js").read_text()
        self.assertIn('[["", "None"], ...Object.entries(CHAT_BGS)]', settings)
        self.assertIn('localStorage.setItem("coteam.chatbg", v)', settings)

    def test_page_composer_shows_the_members_model_context_and_folder(self):
        # checked in headless Chrome: one card, menu upward (keyboard, Escape, outside click), ring colours, light and dark
        import shutil
        if not shutil.which("node"):
            self.skipTest("node not installed")
        src = page_text()
        part = "\n".join([page_model_names(src),
                          src[src.index("const ctxBand"):src.index("const stateOf")],
                          src[src.index("// a member's model or effort (the composer"):src.index("\n});\n", src.index("const saveRun =")) + 4],
                          src[src.index("const CLI_NAMES"):src.index("// Newest PAGE items")],
                          src[src.index("// The composer's tool row"):src.index("// Attachments: picked, pasted or dropped files")]])
        js = """const els = {}, on = {}, listen = at => (type, f) => { on[`${at} ${type}`] = f; };
const $ = id => els[id] ||= { id, value: "", hidden: id.endsWith("pop"), attrs: {}, draws: 0, style: { setProperty(k, v) { this[k] = v; } },
  setAttribute(k, v) { this.attrs[k] = v; }, removeAttribute(k) { delete this.attrs[k]; }, replaceChildren(...k) { this.kids = k; this.draws++; },
  addEventListener: listen(id), getBoundingClientRect: () => ({ right: 1000, top: 600 }), contains: () => false, querySelector: () => null, focus() {} };
const h = (tag, a, ...kids) => ({ a: a || {}, kids, text: kids.join("") }), el = (tag, cls, text) => h(tag, { class: cls }, text), tok = n => `${Math.round(n / 1000)}k`;
const document = { activeElement: null, documentElement: { clientWidth: 1100 }, querySelector: () => null, addEventListener: listen("document") };
const window = { innerHeight: 700, addEventListener: listen("window") };
let pending = [], suggestion = "", team = "t", current = "dev", row = { name: "dev", display: "Dev", cli: "claude", session: "s1", model: "default", model_set: null, effort: "high" };
const teamOf = () => ({ members: [row, { ...row, name: "lead" }] }), m = (id, alias, name) => ({ id, alias, name }), modelList = { cli: { claude: { models: [m("claude-opus-5-5", "opus", "Opus 5.5"), m("claude-sonnet-5-5", "sonnet", "Sonnet 5.5")], default: null } } }, effortList = { claude: ["low", "medium", "high"] };
const errs = [], guard = f => (...a) => { const p = f(...a); p?.catch?.(e => errs.push(e.message)); return p; }, poll = f => () => f(), loadOverview = async () => {}, loadMembers = async () => {};
const uiZoom = () => 1;
let cfg = {}, reloaded = 0, view = "team", tab = "chat", elsewhere = null;  // elsewhere: a config change made in another tab
const loadCfg = async () => { await 0; elsewhere?.(); }, badge = () => null, loadCommands = async () => { reloaded++; };
let switched = null;  // the CLI another client moved the member to
const postSay = (by, body, t) => inRunQ(() => api("/api/say", body, t)), calls = [], done = [], api = (url, body, t) => url === "/api/members" ? Promise.resolve([{ name: "dev", cli: switched || "claude" }]) : (calls.push(body.effort ?? [url, body, t]), new Promise((ok, fail) => done.push({ ok, fail })));
let members = [], over = { teams: [] }; const loadLog = () => {};
""" + part + """
const dev = { name: "dev", display: "Dev", cli: "claude", model: "claude-opus-5-5", model_set: "opus", effort: "high", state: "active", workdir: "/w/dev", branch: "b/dev", repo: "/r", context: { tokens: 139000, window: 200000 } };
const draw = (m, ot) => { drawTools(m, ot); const r = $("runbtn"), c = $("ctxring");
  return [r.textContent, !!r.disabled, c.hidden ? null : [c.className, c.style["--p"], c.title.split(". ")[0]], $("under").kids.map(k => k.text)]; };
const out = [draw(dev, { members: [dev], allow_domains: null }), draw({ ...dev, model: "default", effort: null, branch: null, repo: null, context: null }, { members: [{ ...dev, model_set: null }], allow_domains: [] }),
  draw(dev, { members: [dev], archived: true, allow_domains: null })[1], draw({ ...dev, state: "fired" }, { members: [dev], allow_domains: null })[1]];
for (const [text, files] of [["", 0], ["  ", 0], ["hi", 0], ["", 1]]) { $("msg").value = text; pending = Array(files).fill({}); syncBox(); out.push($("send").disabled); }
for (const [s, text] of [["run the tests", ""], ["run the tests", "x"], ["", ""]]) { suggestion = s; $("msg").value = text; syncBox(); out.push([$("suggested").hidden, $("sugtext").textContent, $("msg").attrs["aria-describedby"] ?? null, $("sugdesc").textContent]); }
// the menu: it follows a change made elsewhere, is rebuilt only then, and never stays for another member, team or read-only chat
const pop = $("runpop"), buttons = () => pop.kids.flatMap(k => k.kids.flat()).filter(b => b.a?.["data-key"]), pressed = () => buttons().filter(b => b.a["aria-pressed"] === "true").map(b => b.a["data-key"]);
const label = b => b.kids.flat().filter(Boolean).map(k => k.text ?? k).join(" ");
const see = () => [pop.hidden, $("runbtn").attrs["aria-expanded"]], menu = [], show = (m = dev, ot = { members: [dev, { ...dev, name: "lead" }] }) => drawTools(m, ot);
$("runbtn").onclick(); menu.push([see(), pressed()]);
show(); row = { ...row, effort: "low" }; show(); show(); menu.push([pressed(), pop.draws]);
// names come from the table: the unset entry is what no model set runs; a member's own value takes its entry's place or goes on top
const dflt = m => modelList.cli.claude.default = m, was = row;
const named = (r, d = null) => { row = r; dflt(d); pop.hidden = true; $("runbtn").onclick(); return [buttons().map(label).filter((_, i) => buttons()[i].a["data-key"].startsWith("model:")), pressed()[0]]; };
const labels = [named(was), named(was, m("claude-sonnet-5-5", "sonnet", "Sonnet 5.5")), named({ ...was, model_set: "claude-opus-5-5" }), named({ ...was, model_set: "opus[1m]" }),
  named({ ...was, model_set: "opus[1m]", ran: "claude-opus-5-5[1m]" }), named({ ...was, model_set: "claude-fable-5-2" })];
const shows = rows => rows.map(([set, ran, d]) => { dflt(d || null); drawTools(was, { members: [{ ...was, model_set: set, ran }] }); return $("runbtn").textContent.split(" · ")[0]; });
const button = shows([[null, "claude-opus-5-4"], [null, "claude-opus-5-4", m("claude-opus-5-5[1m]", "opus[1m]", "Opus 5.5[1m]")], ["opus", null], ["opus", "claude-opus-5-5"], ["haiku", null], ["claude-opus-4-1", null]]);
dflt(null);
over = { teams: [] }; row = was; named(was); labels.push(pop.kids[3].a.class, button); pop.hidden = true; $("runbtn").onclick();
current = "lead"; show({ ...dev, name: "lead" }); menu.push(see());
for (const close of [() => { team = "u"; show(); team = "t"; }, () => show(dev, { members: [dev], archived: true }), () => on["window hashchange"](), () => on["window click"]({ composedPath: () => [] }),
  () => on["document keydown"]({ key: "Escape", preventDefault() {} })]) { current = "dev"; $("runbtn").onclick(); close(); menu.push(see()); }
$("runbtn").onclick(); on["window click"]({ composedPath: () => [pop] }); on["document keydown"]({ key: "Escape", defaultPrevented: true }); menu.push(see());
// Tab inside it stays; past either end it closes (the focused button is the first of two, then the last)
pop.querySelectorAll = () => ["a", "b"];
for (const [at, shiftKey] of [["a", false], ["b", true], ["b", false], ["a", true]]) { pop.hidden = true; $("runbtn").onclick(); document.activeElement = at; on["runpop keydown"]({ key: "Tab", shiftKey, preventDefault() {} }); menu.push(pop.hidden); }
// arrows: Up/Down walk the models and take the effort row as one stop; Left/Right walk that row
const keys = ["model:", "model:opus", "effort:", "effort:low", "effort:high"].map(k => ({ dataset: { key: k }, getAttribute: () => String(k === "effort:low"), focus() { document.activeElement = this; } }));
pop.querySelectorAll = () => keys; pop.hidden = false;
const walk = (from, ...arrows) => { document.activeElement = keys.find(b => b.dataset.key === from); return arrows.map(key => (on["runpop keydown"]({ key, preventDefault() {} }), document.activeElement.dataset.key)); };
const arrows = [walk("model:opus", "ArrowDown", "ArrowRight", "ArrowLeft", "ArrowLeft", "ArrowDown"), walk("model:", "ArrowUp", "ArrowUp"), walk("model:opus", "ArrowRight")];
// the CLI row is a stop of its own, with its own Left/Right
keys.unshift(...["claude", "codex"].map(k => ({ dataset: { key: `cli:${k}` }, getAttribute: () => String(k === "claude"), focus() { document.activeElement = this; } })));
arrows.push(walk("model:", "ArrowUp", "ArrowRight", "ArrowDown"), walk("cli:codex", "ArrowLeft", "ArrowUp"));
// the context panel: what the ring says, and Compact now sends /compact as the message box would; one panel at a time
const ctx = $("ctxpop"), compact = () => ctx.kids.find(k => k.a.onclick), text = () => ctx.kids.filter(k => !k.a.onclick).map(k => k.text);
const openCtx = (m = dev, extra = {}) => { members = [m]; current = "dev"; show(m, { members: [dev], ...extra }); ctx.hidden = true; $("ctxring").onclick(); };
pop.hidden = false; openCtx(); const panel = [[pop.hidden, ctx.hidden, $("ctxring").attrs["aria-expanded"]], text(), [compact().text, !!compact().a.disabled]];
members = [{ ...dev, context: { tokens: 20000, window: 200000 } }]; show(members[0]); panel.push(text()[1]);
openCtx({ ...dev, cli: "codex" }); panel.push([text()[3], compact() ?? null]);
openCtx({ ...dev, state: "fired" }); panel.push(!!compact().a.disabled);
openCtx(dev, { archived: true }); panel.push(!!compact().a.disabled);
openCtx(); show({ ...dev, context: null }); panel.push(ctx.hidden);
openCtx(); on["document keydown"]({ key: "Escape", preventDefault() {} }); panel.push(ctx.hidden);
openCtx(); current = "lead"; show({ ...dev, name: "lead" }); panel.push(ctx.hidden);
current = "dev";
// the model menu closed by the context button still holds the focus: its focusout leaves the new panel; an open one closes
openCtx(); on["runpop focusout"]({ relatedTarget: "compact" }); panel.push(ctx.hidden);
ctx.hidden = true; pop.hidden = false; on["runpop focusout"]({ relatedTarget: "elsewhere" }); panel.push(pop.hidden);
// the saves go one after another, a failed one included: the last pick wins
(async () => {
  const tick = () => new Promise(r => setTimeout(r));
  const first = saveRun("effort", "dev", "low", "t", "claude"); saveRun("effort", "dev", "medium", "t", "claude"); await tick();
  const before = calls.slice(); done[0].fail(new Error("no")); await first.catch(() => {}); await tick();
  done[1].ok(); await tick();
  // Compact now waits for a pending save, so it can't run with the old settings
  const n = calls.length; saveRun("effort", "dev", "max", "t", "claude"); openCtx(); compact().a.onclick(); await tick();
  const compacted = [ctx.hidden, calls.slice(n)]; done.at(-1).ok(); await tick(); compacted.push(calls.slice(n + 1));
  modelList.cli.claude.models[0] = { ...modelList.cli.claude.models[0], effort: "medium", efforts: ["low", "medium"] };
  const levels = () => buttons().filter(b => b.a["data-key"].startsWith("effort:")), efforts = [];
  current = "dev";
  for (const set of [null, "low", "max"]) { row = { ...was, model_set: "opus", effort: set }; pop.hidden = true; $("runbtn").onclick(); efforts.push([levels().map(label), pressed()[1] ?? null]); }
  for (const set of [null, "low"]) { show({ ...dev, effort: set }, { members: [{ ...dev, model_set: "opus", ran: null }] }); efforts.push($("runbtn").textContent); }
  const sent = calls.length;
  for (const at of [1, 2]) { levels()[at].a.onclick(); await tick(); done.at(-1).ok(); await tick(); }
  efforts.push(calls.slice(sent));
  row = { ...was, model_set: "my-model", effort: "low" }; pop.hidden = true; $("runbtn").onclick(); efforts.push(levels().map(label));
  levels().at(-1).a.onclick(); await tick(); efforts.push(calls.at(-1)); done.at(-1).ok(); await tick();
  // the default (medium) is not among the levels: "clear" too
  modelList.cli.claude.models[0].efforts = ["low"];
  row = { ...was, model_set: "opus", effort: "low" }; pop.hidden = true; $("runbtn").onclick(); efforts.push(levels().map(label));
  // switched to Codex since the menu was drawn: its Claude choices are not saved
  done.at(-1).ok(); await tick();  // the oks above run one behind (Compact now's say): the last save is still pending
  switched = "codex"; const kept = calls.length; let said = "";
  await levels()[0].a.onclick().catch(e => { said = e.message; }); efforts.push([said, calls.length - kept]);
  // the CLI switch: only with somewhere to go; one press arms it, Switch posts it in the saves' queue; not while working
  switched = null;
  const clis = () => buttons().filter(b => b.a["data-key"].startsWith("cli")).map(b => [b.a["data-key"], b.a["aria-pressed"] ?? null, b.a.class ?? null, !!b.a.disabled]);
  const press = k => buttons().find(b => b.a["data-key"] === k).a.onclick(), open = (set = {}) => { row = { ...was, ...set }; pop.hidden = true; $("runbtn").onclick(); }, sw = [], from = calls.length;
  cfg = { claude: { on: true, installed: true }, codex: { on: true, installed: false } }; open(); sw.push(clis());
  cfg.codex.installed = true; open(); sw.push(clis());
  press("cli:codex"); sw.push(clis(), calls.length - from);
  press("cli:claude"); sw.push(clis().length);
  press("cli:codex"); open(); sw.push(clis().length);  // reopened: unarmed
  press("cli:codex"); const going = press("cli-go"); await tick(); done.at(-1).ok(); await going; sw.push(calls.slice(from), reloaded, clis().length);
  open({ state: "working" }); sw.push(clis(), buttons().find(b => b.a["data-key"] === "cli:codex").a.title);
  members = [{ name: "dev", busy: true }]; open(); sw.push(clis()); members = [];  // the chat's poll is ahead of the overview
  // an arm ends everywhere it shows, and a button left over from it sends nothing
  const real = setTimeout; let expire; globalThis.setTimeout = (f, ms) => ms === 8000 ? (expire = f, 0) : real(f, ms);
  const arm = () => { open(); press("cli:codex"); return buttons().find(b => b.a["data-key"] === "cli-go"); }, ends = [], at = calls.length;
  const shown = () => !!armedCli("t", "dev");
  open(); press("cli:codex"); expire(); ends.push(clis().length, !!armedCli("t", "dev"));  // the menu
  let go = arm(); expire(); ends.push(shown()); await go.a.onclick();
  for (const other of [{ session: "later" }, { worked: "later" }, { cli: "codex" }]) { row = was; go = arm(); row = { ...was, ...other }; await go.a.onclick(); row = was; ends.push(shown()); }
  go = arm(); members = [{ name: "dev", busy: true }]; ends.push(shown()); members = []; ends.push(shown());
  open(); press("cli:codex"); closePanels(); ends.push(!!armedCli("t", "dev"));  // closed with its menu
  await tick(); ends.push(calls.length - at); errs.length = 0;
  // held in the saves' queue, the request still names the session that was confirmed, for the server to check
  saveRun("effort", "dev", "low", "t", "claude"); await tick(); const held = arm().a.onclick(); row = { ...was, session: "next" };
  done.at(-1).ok(); await tick(); done.at(-1).ok(); await held; ends.push(calls.at(-1)[1].session); row = was; errs.length = 0;
  pop.hidden = true; elsewhere = () => { cfg = { ...cfg, codex: { on: false, installed: true } }; }; arm(); await tick(); ends.push(shown(), errs.slice());
  globalThis.setTimeout = real;
  console.log(JSON.stringify([out, menu, before, calls.slice(0, n), labels, arrows, panel, compacted, efforts, sw, ends]));
})();"""
        out = json.loads(subprocess.run(["node", "-e", js], capture_output=True, text=True, check=True).stdout)
        out, menu, before, after, labels, arrows, panel, compacted, efforts, sw, ends = out
        self.assertEqual(ends, [2, False, False, False, False, False, False, False, False, 0, "s1", False, ["Codex is off or not installed"]])
        idle = [["cli:claude", "true", None, False], ["cli:codex", "false", None, False]]
        self.assertEqual(sw, [[], idle, [idle[0], ["cli:codex", "false", "armed", False], ["cli-go", None, "go", False]], 0, 2, 2,
                              [["/api/cli", {"name": "dev", "cli": "codex", "session": "s1"}, "t"]], 1, 2,
                              [["cli:claude", "true", None, True], ["cli:codex", "false", None, True]], "Dev is working; stop them first",
                              [["cli:claude", "true", None, True], ["cli:codex", "false", None, True]]])
        mid = "medium default"
        self.assertEqual(efforts, [[["low", mid], "effort:medium"], [["low", mid], "effort:low"], [["max", "low", mid], "effort:max"],  # a level the model lacks stays listed
                                   "Opus 5.5 · medium", "Opus 5.5 · low", ["low", "default"],  # picking the default one clears the setting
                                   ["low", "medium", "high", "clear"], "default",  # unknown default: "clear" does
                                   ["low", "clear"], ["dev switched to Codex: nothing was saved", 0]])
        self.assertEqual(compacted, [True, ["max"], [["/api/say", {"name": "dev", "text": "/compact", "files": []}, "t"]]])
        plain, opus, sonnet = "Default", "Opus 5.5", "Sonnet 5.5"
        self.assertEqual(labels, [
            [[plain, opus, sonnet], "model:"],  # no configured default: whatever the member ran last is not guessed from
            [[sonnet + " · default", opus, sonnet], "model:"],
            [[plain, opus + " · pinned", opus, sonnet], "model:claude-opus-5-5"],  # an exact id: its own row, told apart from the alias
            [[plain, "opus[1m]", opus, sonnet], "model:opus[1m]"],  # not listed: on top, as it is
            [[plain, "Opus 5.5[1m]", opus, sonnet], "model:opus[1m]"],  # until a turn says what it is
            [[plain, "Fable 5.2", opus, sonnet], "model:claude-fable-5-2"],
            "seg",
            ["Opus 5.4", "Opus 5.4", "Opus 5.5", "Opus 5.5", "haiku", "Opus 4.1"],  # the button: what it last ran, over the configured default
        ])
        self.assertEqual(arrows, [["effort:low", "effort:high", "effort:low", "effort:", "model:"], ["effort:low", "model:opus"], ["model:opus"], ["cli:claude", "cli:codex", "model:"], ["cli:claude", "effort:low"]])
        shown = ["Context", "70% used", "139,000 of 200,000 tokens", "Compacts automatically at this size."]
        self.assertEqual(panel, [[True, False, "true"], shown, ["Compact now", False], "10% used",
                                 ["The context window.", None], True, True, True, True, True, False, True])
        shut = [True, "false"]
        self.assertEqual(menu, [[[False, "true"], ["model:", "effort:high"]], [["model:", "effort:low"], 2], shut, shut, shut, shut, shut, shut, [False, "true"], False, False, True, True])
        self.assertEqual((before, after), (["low"], ["low", "medium"]))
        self.assertEqual(out, [
            ["Opus 5.5 · high", False, ["ctx-queue", 70, "ctx 139k of 200k: 139,000 of 200,000 tokens (70%)"], ["worktree", "b/dev", "no sandbox"]],
            ["Default", False, None, ["team folder", "sandbox on"]],
            True, True, True, True, False, False,
            [False, "run the tests", "sugdesc", "Suggestion: run the tests. Press Tab to insert it."], [True, "run the tests", None, ""], [True, "", None, ""]])
        html = (ROOT / "index.html").read_text()
        card = html[html.index('<div id="compose">'):html.index('<div id="under">')]
        for id in ("replyto", "chips", "msg", "files", "attach", "runbtn", "ctxring", "send"):
            self.assertIn(f'id="{id}"', card)
        for id in ("attach", "send"):  # drawn, not a "+" or arrow character: a glyph sits off the circle's centre
            self.assertRegex(card, f'id="{id}"[^>]*><svg [^>]*aria-hidden="true">')
        # the menu is shown with `hidden`, not the popover API
        self.assertIn('id="runpop" role="dialog" aria-label="Model and effort" hidden>', html)
        self.assertNotRegex(part, r"togglePopover|showPopover|:popover-open")
        self.assertIn('id="ctxpop" role="dialog" aria-label="Context used" tabindex="-1" hidden>', html)
        self.assertIn('<button type="button" id="ctxring" aria-haspopup="dialog"', card)
        self.assertIn('<span id="sugdesc" hidden></span>', card)
        self.assertIn("<kbd>Tab</kbd></div>", card)
        self.assertIn('ev.key === "Tab" && !ev.shiftKey && suggestion && !$("msg").value', src)

    def test_page_chat_position_is_kept_per_team_and_member(self):
        page = page_text()
        sel = page[page.index("function select(name)"):page.index("// Thumbnails under replies")]
        self.assertLess(sel.index("stash();"), sel.index('$("log").replaceChildren();'))  # saved before the log is cleared
        self.assertIn("saved.get(key)", sel)
        self.assertIn("closePanels();", sel)  # an open menu or panel is the last member's
        self.assertLess(page.index("stash(); swapDraft(null); team = t;"), page.index("members = []; current = null;"))
        stash = page[page.index("function stash()"):page.index("function restoreScroll()")]
        self.assertNotIn("scrollTop", stash.split("\n")[1])  # a hidden log reads 0: lastTop is the position
        self.assertIn("after !== next", page)  # a stale answer after leaving and returning is dropped
        self.assertIn("saved.delete(k); dropDraft(k);", page)  # firing forgets the chat, its topics too
        self.assertIn("shortcut: memory only", page)

    def test_page_tool_steps_fold_into_one_details_per_run(self):
        # checked in headless Chrome: consecutive tool entries share a closed <details>; its summary is the count and the latest first line
        page = page_text()
        fold = page[page.index("function foldTool"):page.index("async function loadLog")]
        self.assertIn('h("details", { class: "tools" }', fold)
        self.assertIn("textContent", fold)
        self.assertNotIn("innerHTML", fold)
        self.assertIn('if (e.kind === "tool") foldTool(log, box, e.text);', page)
        self.assertIn("details.tools > summary { display: block; overflow: hidden; white-space: nowrap; text-overflow: ellipsis;", page)

    def test_page_log_draws_the_last_window_and_puts_older_ones_above(self):
        # loadLog/older/draw from chat.js under node with a small fake DOM: the first load is the last 200 lines, Show older puts the
        # 200 before them above (in order, the message the reader had stays at the same height), the button goes at line 0, a poll appends
        import shutil
        if not shutil.which("node"):
            self.skipTest("node not installed")
        src = page_text()
        js = chat_log_js(src) + r"""
const entry = i => ({ ts: "t" + i, from: i % 3 === 0 ? "you" : "lead", kind: i % 3 === 1 ? "tool" : "msg", text: (i % 3 === 0 ? "q" : "r") + i });
const label = b => b.cls.includes("older") ? "BTN" : b.cls.includes("tools") ? "tools" : b.kids[b.kids.length - 2];  // the entry's text, before its thumbs box
const shown = () => boxes().map(label);
const msgs = () => shown().filter(x => /^[qr]\d+$/.test(x)).map(x => +x.slice(1));
const reset = n => { log.kids = []; seen = {}; since = null; next = 0; oldest = 0; lastIn = null; pinned = true; LOG = Array.from({ length: n }, (_, i) => entry(i)); };
const out = {};
(async () => {
  out.small = [];
  for (const n of [0, 5, 200]) { reset(n); await loadLog(); out.small.push([n, shown().includes("BTN"), oldest, next]); }
  reset(450); await loadLog();
  out.first = [shown()[0], msgs()[0], msgs().at(-1), oldest, next];
  const anchor = log.children[1], y = anchor.getBoundingClientRect().top;
  await older();
  const m = msgs();
  out.second = [shown()[0], oldest, anchor.getBoundingClientRect().top === y, pinned, m[0], m.at(-1), m.every((v, i) => !i || v > m[i - 1])];
  await older();
  out.third = [shown()[0], oldest, msgs()[0], msgs().length];
  LOG.push(entry(450), entry(451)); pinned = true; await loadLog();
  out.poll = [next, msgs().slice(-2), shown()[0]];
  reset(450); await loadLog(); const p = older(); current = "other"; await p;
  out.switched = [oldest, msgs()[0]];
  current = "lead";
  reset(450); await loadLog(); calls = 0; await jumpPin({ key: "t99" });  // a pin older than the window: one page back finds it
  out.pinFound = [calls, pinGone, oldest, !!log.children.find(b => b._key === "t99")];
  reset(450); await loadLog(); calls = 0; await Promise.all([older(), older()]);  // a second Show older shares the request in flight
  out.shared = [calls, oldest];
  reset(450); await loadLog(); const o = older(); pinGone = ""; await jumpPin({ key: "t99" }); await o;  // a pin jump waits for a pending page, no "no longer in the chat"
  out.pinPending = [pinGone, oldest];
  reset(450); await loadLog(); pinGone = "x"; const j = jumpPin({ key: "t9" }); current = "other"; await j; current = "lead";  // left mid-jump: pins untouched
  out.pinLeft = [pinGone, oldest];
  reset(450); await loadLog(); const q = older(); tab = "settings"; await q; tab = "chat";  // hidden chat: the page is dropped, no scroll saved
  out.hidden = [oldest, msgs()[0]];
  // the "New" divider: [what follows each divider, its top in the log, pinned]
  const lines = () => boxes().flatMap((b, i) => b.cls === "unread-line" ? [[label(boxes()[i + 1]), b.getBoundingClientRect().top, pinned]] : []);
  const open = async (n, seenAt) => { reset(n); log.scrollTop = 0; since = seenAt; await loadLog(); return lines(); };
  out.unread = await open(450, "t400");
  LOG.push(entry(450)); await loadLog(); out.stays = lines().map(l => l[0]);
  out.fits = await open(450, "t446");
  out.read = await open(450, "t449");
  LOG.push(entry(450)); await loadLog(); out.readThenNew = lines();
  out.noMemory = await open(450, null);
  out.beyond = (await open(450, "t100")).map(l => l[0]);
  await older(); out.beyondOlder = [lines().length, boxes()[boxes().findIndex(b => b.cls === "unread-line") + 1].kids[1]._key];
  // answered while another tab is shown: nothing is measured then, the scroll happens once the log shows
  reset(450); log.scrollTop = 0; since = "t400"; const away = loadLog(); tab = "settings"; await away;
  restoreScroll(); const still = lineWait !== null; tab = "chat"; restoreScroll();
  out.deferred = [still, ...lines()[0]];
  log.scrollTop = 0; pinned = false; lastTop = 0; restoreScroll(); out.once = log.scrollTop;
  // left and came back while the first request was in flight (same member, same offset): the old answer is dropped
  reset(450); since = "t400"; const stale = loadLog(); openSeq++; since = "t440"; await stale;
  const dropped = [msgs().length, since]; await loadLog();
  out.stale = [...dropped, lines()[0][0]];
  // another tab: a request still in flight draws into the hidden log; that reads nothing, the divider and the mark come with the return
  const away2 = async () => { reset(5); restoreScroll(); since = null; await loadLog(); LOG.push(entry(5)); const r = loadLog(); tab = "settings"; await r; };
  await away2(); out.hiddenDraw = [seen["t/lead"], lines().length];
  tab = "chat"; restoreScroll(); out.shown = [seen["t/lead"], lines().map(l => l[0])];
  // nothing drawn while away: the first load after the return places it, before the first of them; the next return keeps it there
  reset(450); await loadLog(); restoreScroll(); since = null; tab = "settings"; LOG.push(...[450, 451, 452, 453].map(entry)); await loadLog();
  tab = "chat"; pinned = false; lastTop = 100; log.scrollTop = 0; restoreScroll(); out.kept = [log.scrollTop, lines().length];
  await loadLog(); out.fetched = [lines().map(l => l[0]), seen["t/lead"]];
  tab = "settings"; LOG.push(entry(455)); await loadLog(); tab = "chat"; restoreScroll(); await loadLog(); out.earlier = lines().map(l => l[0]);
  // drawn while hidden and the reader had scrolled up: back on Chat it scrolls to the new divider
  reset(450); await loadLog(); LOG.push(...Array.from({ length: 30 }, (_, i) => entry(450 + i))); const r = loadLog(); tab = "settings"; pinned = false; lastTop = 100; await r;
  tab = "chat"; restoreScroll(); out.scrolled = lines()[0];
  // nothing new: the saved place stays
  reset(450); await loadLog(); pinned = false; lastTop = 100; restoreScroll(); await loadLog(); out.same = [log.scrollTop, lines().length];
  // opening chats, through route()/select()/switchTeam(): what each shows and what it marks read
  const say = (who, ...tss) => (LOGS[who] ||= []).push(...tss.map(ts => ({ ts, from: who, kind: "msg", text: who + ts })));
  const wait = () => new Promise(r => setTimeout(r)), go = async hash => { location.hash = hash; route(); await wait(); };
  const view_ = () => [lines().map(l => l[0]), seen["t/lead"], seen["t/qa"]];
  const hiddenReply = async ts => { const p = loadLog(); tab = "settings"; $("tab-chat").hidden = true; say("lead", ts); await p; };  // in flight when Settings opens
  const fresh = async () => {
    LOGS = {}; say("lead", "t1"); say("qa", "t2", "t3"); seen = { "t/lead": "t1", "t/qa": "t2" };
    saved.clear(); current = logKey = null; since = null; log.replaceChildren(); members = [{ name: "lead" }, { name: "qa" }]; pinned = true; team = "t";
    await go("#/teams/t/chat/lead"); await hiddenReply("t4"); await go("#/teams/t/settings");
  };
  await fresh(); const unshown = seen["t/lead"];
  await go("#/teams/t/chat/qa"); out.otherLink = [unshown, ...view_()];  // QA's Chat link from Settings: Lead was never shown
  await go("#/teams/t/chat/lead"); out.cached = view_();
  await go("#/teams/t/chat/qa"); await go("#/teams/t/chat/lead"); out.reread = view_();  // nothing unread: the last visit's divider is gone
  await fresh(); await go("#/teams/u/chat/x"); const away_ = seen["t/lead"];
  await go("#/teams/t/chat/lead"); members = [{ name: "lead" }]; select("lead"); await wait(); out.teamBack = [away_, ...view_()];  // as loadMembers does
  await fresh(); await go("#/teams/t/chat/qa"); say("lead", ...Array.from({ length: 30 }, (_, i) => "t4" + (10 + i)));
  await go("#/teams/t/chat/lead"); out.cachedMore = [lines()[0], lines().length];  // one unread drawn, more to fetch: the divider stays in view
  await fresh(); await go("#/teams/t/chat/qa"); await go("#/teams/t/settings/lead"); out.notShown = seen["t/lead"];  // picked, but Settings shows
  await fresh(); await go("#/teams/t/chat"); pinned = false; log.scrollTop = lastTop = 0; say("lead", ...Array.from({ length: 30 }, (_, i) => "t5" + (10 + i))); await loadLog();
  out.scrolledUp = [log.scrollTop, lines().map(l => l[0])];  // scrolled up after the return: the next poll leaves the reader there
  // reopened on a divider with a screenful below it, then New messages ↓ while the load is pending: the reader stays at the bottom
  await fresh(); say("lead", ...Array.from({ length: 30 }, (_, i) => "t4" + (10 + i))); tab = "chat"; els["tab-chat"].hidden = true; await loadLog(); await go("#/teams/t/chat/qa");
  say("lead", "t5"); location.hash = "#/teams/t/chat/lead"; route(); const atLine = [lines()[0][1], pinned]; toBottom(); await wait();
  out.jumped = [...atLine, pinned, log.scrollTop === log.scrollHeight - 500, lines().length];
  LOGS = {}; whoNames.lead = "Assistant"; reset(3); await loadLog();  // Reply names the sender as the log does
  out.replyTo = boxes().map(b => b.querySelector(".reply-btn")?.props["aria-label"]).filter(Boolean);
  // the assistant's hint (app.css shows it on #log[data-nomsg]): [while loading, loaded]
  const hinted = async open => { open(); const before = !!log["data-nomsg"]; await wait(); return [before, !!log["data-nomsg"]]; };
  saved.clear(); current = logKey = null; next = 0; log.replaceChildren();
  LOGS = { lead: [{ ts: "t1", from: "coteam", kind: "event", text: "hired by you" }], qa: [] };
  out.hint = [await hinted(() => select("lead"))];  // only the hire event
  LOGS.lead.push({ ts: "t2", from: "you", kind: "msg", text: "q" }); await loadLog(); out.hint.push(!!log["data-nomsg"]);  // the first message
  out.hint.push(await hinted(() => select("qa")), await hinted(() => select("lead")));  // an empty log; back to the one with a message
  // topics: a tab has its own log (?topic=) and kept nodes, All draws a line where the topic changes, the tab comes back with
  // the chat, and a search hit or pin outside the open topic opens All
  saved.clear(); current = logKey = null; next = 0; log.replaceChildren(); tpStore = {};
  const e = (ts, text, topic) => ({ ts, from: "you", kind: "msg", text, ...topic && { topic } });
  LOGS = { lead: [e("t1", "plain"), e("t2", "one", "d"), e("t3", "two", "d"), { ts: "t4", from: "coteam", kind: "event", text: "note" }, e("t5", "after")], qa: [] };
  members = [{ name: "lead", topics: [{ id: "d", name: "Design" }] }, { name: "qa" }];
  const drawn = () => boxes().map(b => b.cls === "tsep" ? "| " + b.textContent : b._e?.text).filter(Boolean);
  select("lead"); await wait(); const all = drawn();
  openTopic("d"); await wait(); const inTopic = [drawn(), urls.at(-1)];
  calls = 0; openTopic(""); const kept = [drawn().length, calls];  // drawn from what was kept, before the poll answers
  await wait(); openTopic("d"); select("qa"); await wait(); const other = topic; select("lead"); await wait(); const back = topic;
  await pickHit({ ts: "t1", from: "you", text: "plain" });  // as a click on the search hit: opening All closes the search, and still jumps
  out.topics = [all, inTopic, kept, other, back, boxes().find(b => b.cls.includes(" hl"))?._e.text, topic];
  // read = drawn: a topic's count clears on its tab, or in All only once its unread answers are inside the window, and
  // the member's own mark waits for that
  const a = (ts, topic) => ({ ts, from: "lead", kind: "msg", text: "a" + ts, ...topic && { topic } });
  const [design] = members[0].topics, marks = () => [seen["t/lead/d"] || null, seen["t/lead"] || null];
  saved.clear(); current = logKey = null; next = 0; since = null; log.replaceChildren(); tpStore = {}; topic = ""; seen = {};
  LOGS = { lead: [a("t100", "d"), ...Array.from({ length: 200 }, (_, i) => a("t" + (200 + i)))], qa: [] };
  design.answers = ["t100"];
  select("lead"); await wait(); await loadLog(); out.read_ = [marks()];
  openTopic("d"); await wait(); await loadLog(); out.read_.push(marks());
  openTopic(""); await wait(); await loadLog(); out.read_.push(marks());
  // and only one known before the request: not on a failed one, a chat left meanwhile, or a request already out
  const r_ = loadLog(); design.answers = ["t500", "t100"]; await r_; out.read_.push(seen["t/lead/d"]);
  down = true; await loadLog().catch(() => {}); down = false; out.read_.push(seen["t/lead/d"]);
  const q_ = loadLog(); openTopic("d"); await q_; out.read_.push(seen["t/lead/d"]);
  await loadLog(); out.read_.push(seen["t/lead/d"]);
  console.log(JSON.stringify(out));
})();
"""
        out = json.loads(subprocess.run(["node", "-e", js], capture_output=True, text=True, check=True).stdout)
        self.assertEqual(out["otherLink"], ["t1", ["qat3"], "t1", "t3"])
        self.assertEqual(out["cached"], [["leadt4"], "t4", "t3"])
        self.assertEqual(out["reread"], [[], "t4", "t3"])
        self.assertEqual(out["teamBack"], ["t1", ["leadt4"], "t4", "t2"])
        self.assertEqual(out["cachedMore"], [["leadt4", 10, False], 1])
        self.assertEqual(out["notShown"], "t1")
        self.assertEqual(out["jumped"], [10, False, True, True, 1])
        self.assertEqual(out["scrolledUp"], [0, ["leadt4"]])
        self.assertEqual(out["hiddenDraw"], ["t2", 0])  # t5 is drawn, not read
        self.assertEqual(out["shown"], ["t5", ["r5"]])
        self.assertEqual(out["kept"], [100, 0])  # the saved place, until there is something to show
        self.assertEqual(out["fetched"], [["r452"], "t452"])
        self.assertEqual(out["replyTo"], ["Reply to you", "Reply to Assistant"])
        self.assertEqual(out["hint"], [[False, True], False, [False, True], [False, False]])
        all_, in_topic, kept, other, back, hit, topic = out["topics"]
        self.assertEqual(all_, ["plain", "| Design", "one", "two", "note", "| No topic", "after"])
        self.assertEqual(in_topic[0], ["one", "two"])
        self.assertTrue(in_topic[1].endswith("limit=200&topic=d"), in_topic[1])
        self.assertEqual([kept[0], other, back, hit, topic], [7, "", "d", "plain", ""])
        self.assertEqual(out["read_"], [[None, None], ["t100#01", "t100"], ["t100#01", "t399"], "t100#01", "t100#01", "t100#01", "t500#01"])
        self.assertEqual(out["earlier"], ["r452"])
        self.assertEqual(out["scrolled"], ["r452", 10, False])
        self.assertEqual(out["same"], [100, 0])
        self.assertEqual(out["deferred"], [True, "r401", 10, False])
        self.assertEqual(out["once"], 0)  # a later return keeps the reader's place
        self.assertEqual(out["stale"], [0, "t440", "r443"])
        self.assertIn("openSeq++; lineWait = null;", src)
        self.assertEqual(out["unread"], [["r401", 10, False]])  # before the first unread answer (not the human's message), near the top
        self.assertEqual(out["stays"], ["r401"])  # a later answer neither moves it nor adds one
        self.assertEqual([[l[0], l[2]] for l in out["fits"]], [["r449", True]])  # all below it fits: stays at the bottom
        self.assertEqual([out["read"], out["readThenNew"], out["noMemory"]], [[], [], []])
        self.assertEqual(out["beyond"], ["tools"])  # the whole window unseen: on top of it
        self.assertEqual(out["beyondOlder"], [1, "t250"])
        self.assertEqual(out["small"], [[0, False, 0, 0], [5, False, 0, 5], [200, False, 0, 200]])  # empty, short, exactly a window: no button
        self.assertEqual(out["first"], ["BTN", 251, 449, 250, 450])  # button first; lines 250-449 drawn; oldest 250, next 450
        # [first box, oldest, the old top message did not move, unpinned, first and last message, ascending]
        self.assertEqual(out["second"], ["BTN", 50, True, False, 50, 449, True])
        self.assertEqual(out["third"], ["q0", 0, 0, 300])  # all 300 messages once, the button is gone
        self.assertEqual(out["poll"], [452, [449, 450], "q0"])  # new lines land at the bottom
        self.assertEqual(out["switched"], [250, 251])  # left the chat mid-request: the answer is dropped
        self.assertEqual(out["pinFound"], [1, "", 50, True])  # one page back, found, not marked gone
        self.assertEqual(out["shared"], [1, 50])  # two Show older at once: one request
        self.assertEqual(out["pinPending"], ["", 50])  # a pending page is waited for, not taken for the start of the log
        self.assertEqual(out["pinLeft"], ["x", 250])  # another chat's history isn't loaded, its pins aren't touched
        self.assertEqual(out["hidden"], [250, 251])  # a page that arrives while Chat is hidden is dropped

    def test_page_leave_fires_when_the_chat_is_shown_again_by_the_route(self):
        # Settings -> Chat and away again before any members poll draws: the real route() must leave the composer open for `leave`, or the
        # second trip away says nothing (a microphone plugin would go on recording)
        import shutil
        if not shutil.which("node"):
            self.skipTest("node not installed")
        chat, rail = (ROOT / "chat.js").read_text(), (ROOT / "rail.js").read_text()
        js = chat[chat.index("let composerWas"):chat.index("// Unsent text and files stay")] + rail[rail.index("function route()"):rail.index('window.addEventListener("hashchange", route);')] + r"""
let view = "dash", tab = "chat", team = "t", current = "lead", topic = "", replyTo = null, left = 0, flash = "", over = null, wantMember = null, journalTeam = "", liveWait = 0, artTeam = "";
const members = [{ name: "lead", state: "active" }], readOnly = () => false, teamOf = () => null, topicOf = () => undefined, plugEmit = () => left++;
const node = () => ({ hidden: false, textContent: "", classList: { toggle() {}, contains: () => false }, close() {} }), $ = () => node();
const location = { hash: "" }, history = { replaceState() {} }, window = { scrollTo() {} };
const setTitle = () => {}, switchTeam = () => {}, select = () => {}, drawPanel = () => {}, TEAM_PANELS = ["chat", "settings", "hire"], openAppSettings = () => {}, drawNewTeam = () => {}, poll = f => f, loadLive = () => {};
const go = h => { location.hash = h; route(); }, out = [];
go("#/teams/t/chat/lead"); out.push(left);          // the chat opens: nothing left yet
go("#/teams/t/settings"); out.push(left);           // the gear: left once
go("#/teams/t/chat/lead"); go("#/teams/t/settings"); out.push(left);  // back to the chat and away again, no draw between: left again
go("#/teams/t/chat/lead"); go("#/settings"); out.push(left);          // and to another page
go("#/automations"); out.push(left);                // nothing open: nothing left
console.log(JSON.stringify(out));
"""
        r = subprocess.run(["node", "-e", js], capture_output=True, text=True, timeout=20)
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(json.loads(r.stdout), [0, 1, 2, 3, 3])

    def test_page_leave_fires_once_when_the_composer_closes(self):
        # a closed topic or a fired member closes the composer: `leave` once, not on each redraw; a plugLeave() already told them
        chat = (ROOT / "chat.js").read_text()
        js = chat[chat.index("let composerWas"):chat.index("// Unsent text and files stay")] + r"""
let current = "a", topic = "", replyTo = null, team = "t", view = "team", tab = "chat", left = 0, shut = false, state = "active";
const members = [{ name: "a", get state() { return state; } }], readOnly = m => m.state === "fired", teamOf = () => null, topicOf = () => shut ? { closed: "x" } : undefined, plugEmit = () => left++;
const out = [], draw = n => { for (let i = 0; i < n; i++) composerCheck(); out.push(left); };
draw(2);                       // open: nothing
shut = true; draw(3);          // a closed topic: once
shut = false; draw(1); shut = true; draw(2);  // reopened and closed again: once more
shut = false; draw(1); plugLeave(); shut = true; draw(2);  // a leave already fired by plugLeave: not twice
shut = false; draw(1); state = "fired"; draw(3);  // the member fired, composer gone: once
state = "active"; composerCheck(); plugLeave(); plugLeave(); plugLeave(); out.push(left);  // a topic switch with a reply, a team switch (swapDraft, setReply): one event
composerCheck(); view = "settings"; plugLeave(); composerCheck(); composerCheck(); plugLeave(); plugLeave(); out.push(left);  // the chat goes: once; polls and Settings tabs after it: none
view = "team"; composerCheck(); view = "settings"; composerCheck(); composerCheck(); out.push(left);  // the chat is drawn under another view and closes: once
console.log(JSON.stringify(out));
"""
        r = subprocess.run(["node", "-e", js], capture_output=True, text=True, timeout=20)
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(json.loads(r.stdout), [0, 1, 1, 2, 2, 3, 3, 4, 5, 6, 7])  # after each run of draws

    def test_page_sent_event_says_which_members_list_it_ended_after(self):
        # `sent` carries `at`: memSeq when the post ended, so a plugin tells a members list asked for before the post (chat().at) from a later one
        chat = (ROOT / "chat.js").read_text()
        i = chat.index("async function postSay("); fn = chat[i:chat.index("\n}\n", i) + 3]
        js = fn + r"""
let memSeq = 5, fail = false, events = [];
const plugFields = () => ({}), plugEmit = (n, o) => events.push([n, o.at, o.ok]), inRunQ = f => f();
const api = async () => { memSeq = 9; if (fail) throw new Error("no"); };  // a members list was asked for while the post was out
(async () => {
  await postSay("form", { name: "a", text: "x" }, "t");
  fail = true; memSeq = 5; await postSay("form", { name: "a", text: "x" }, "t").catch(() => {});
  console.log(JSON.stringify(events));
})();
"""
        r = subprocess.run(["node", "-e", js], capture_output=True, text=True, timeout=20)
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(json.loads(r.stdout), [["sent", 9, True], ["sent", 9, False]])

    def test_page_images_open_in_a_viewer_dialog(self):
        # checked in headless Chrome: tall, wide, tiny and broken images, Esc, click outside, Close, focus return,
        # chat scroll and `pinned` untouched; real WKWebView not checked
        page = page_text()
        view = page[page.index("function viewImage(e)"):page.index('let view = "dash"')]
        self.assertIn("lightbox.showModal()", view)
        self.assertIn("e.preventDefault()", view)
        self.assertIn("e.metaKey || e.ctrlKey || e.shiftKey", view)  # modified clicks keep the link's own behaviour
        self.assertNotIn("innerHTML", view)
        self.assertIn('ev.target.className === "stage"', view)  # a click beside the image closes, one on the bar doesn\'t
        self.assertEqual(page.count("onclick: viewImage"), 2)  # chat thumbnail, Artifacts preview
        self.assertIn("onclick: img ? viewImage : null", page)  # Artifacts' Open button, images only

    def test_page_image_viewer_flips_through_the_images_of_one_message(self):
        # app.js's viewer under node with a tiny fake DOM; the look (buttons that stay put, readable over white) is checked in headless Chrome
        import shutil
        if not shutil.which("node"):
            self.skipTest("node not installed")
        app = (ROOT / "app.js").read_text()
        js = r"""
class N {
  constructor(tag) { this.tag = tag; this.kids = []; this.parentElement = null; this.className = ""; this.attrs = {}; this.focused = 0; }
  get children() { return this.kids.filter(k => typeof k !== "string"); }
  get firstChild() { return this.kids[0]; }
  get textContent() { return this.kids.map(k => typeof k === "string" ? k : k.textContent).join(""); }
  set textContent(v) { this.kids = [v]; }
  setAttribute(k, v) { this.attrs[k] = String(v); if (k === "href") { this.href = "http://x" + v; const u = new URL(this.href); this.pathname = u.pathname; } }
  contains(n) { for (; n; n = n.parentElement) if (n === this) return true; return false; }
  lose() { if (focused && this.contains(focused)) focused = null; }  // a node taken out of the page, or moved, loses the focus
  append(...ns) { for (const n of ns) { if (typeof n !== "string") { n.lose(); n.parentElement?.kids.splice(n.parentElement.kids.indexOf(n), 1); n.parentElement = this; } this.kids.push(n); } }
  replaceChildren(...ns) { for (const k of this.kids) if (typeof k !== "string") { k.lose(); k.parentElement = null; } this.kids = []; this.append(...ns); }
  replaceWith(n) { const p = this.parentElement; if (!p) return; this.lose(); p.kids.splice(p.kids.indexOf(this), 1, n); n.parentElement = p; this.parentElement = null; }
  get isConnected() { let n = this; while (n.parentElement) n = n.parentElement; return n === document.body; }
  get id() { return this.attrs.id || ""; }
  matches(s) {  // a class, an id, an li inside #queue, optionally with :not(.class)
    const m = /^(.*?)(?::not\((\.[\w-]+)\))?$/.exec(s), has = c => this.className.split(" ").includes(c.slice(1));
    if (m[2] && has(m[2])) return false;
    return m[1] === "#queue li" ? this.tag === "li" && !!this.closest("#queue") : m[1][0] === "#" ? this.id === m[1].slice(1) : has(m[1]);
  }
  closest(sel) { for (let n = this; n; n = n.parentElement) if (sel.split(", ").some(s => n.matches(s))) return n; return null; }
  getClientRects() { for (let n = this; n; n = n.parentElement) if (n.hidden) return []; return [1]; }  // display: none somewhere above
  querySelectorAll(sel) {  // the image links, every link ("a"), or the boxes (a list of selectors)
    const out = [], ok = k => sel === "a" ? k.tag === "a" : sel.includes("a:has") ? k.tag === "a" && k.children.some(c => c.tag === "img") : sel.split(", ").some(x => k.matches(x));
    const walk = n => n.children.forEach(k => { if (ok(k)) out.push(k); walk(k); }); walk(this); return out;
  }
  focus() { focused = this; }
  getBoundingClientRect() { return this.rect || { top: 0, bottom: 10 }; }
  scrollIntoView() { scrolled.push(this); }
  showModal() { this.open = true; } close() { this.open = false; this.onclose?.(); }
}
let focused = null; const scrolled = [];
const document = { body: new N("body"), createElement: tag => new N(tag), querySelectorAll: sel => document.body.querySelectorAll(sel) };
const msgBox = new N("textarea"), sortBtn = new N("button"), $ = id => id === "msg" ? msgBox : sortBtn; document.body.append(msgBox, sortBtn);
const active = () => focused && focused.isConnected ? focused : document.body;  // a node that leaves the page loses the focus, as in a browser
const drop = n => { n.parentElement.kids.splice(n.parentElement.kids.indexOf(n), 1); n.parentElement = null; };
const getComputedStyle = () => ({ overflowY: "visible" }), innerHeight = 100;
""" + app[app.index("function h("):app.index("// Image viewer")] + app[app.index("// Image viewer"):app.index('let view = "dash"')] + r"""
const link = (path, cls) => { const a = h("a", { href: "/api/file?path=" + path, class: cls || "", onclick: viewImage }, h("img")); return a; };
const click = a => a.onclick({ currentTarget: a, button: 0, preventDefault() {} });
const box = (cls, ...kids) => { const b = h("div", { class: cls }, ...kids); document.body.append(b); return b; };
const bar = () => lightbox.children[0], stage = () => lightbox.children[1];
const state = () => { const k = n => stage().children.find(c => c.className.includes(n)); return [bar().textContent, stage().children[0].tag + ":" + (stage().children[0].alt || stage().children[0].textContent), k("prev")?.attrs["aria-disabled"], k("next")?.attrs["aria-disabled"]]; };
const key = k => { const r = [false, false]; lightbox.onkeydown({ key: k, preventDefault() { r[0] = true; }, stopPropagation() { r[1] = true; } }); return r; };
const out = {};
// three images of one message in the order shown, then a report card's two shots under the same entry
const a1 = link("/t/a.png"), a2 = link("/t/b.png"), a3 = link("/t/c.png"), s1 = link("/t/d.png"), s2 = link("/t/e.png");
const msg = box("entry msg", h("div", { class: "thumbs" }, a1, a2, a3), h("div", { class: "rc-shots" }, s1, s2));
click(a2); out.open = state(); out.count = bar().children.map(c => c.className || c.attrs["aria-label"]);
out.keys = [key("ArrowRight")[0], state(), key("ArrowRight")[0], state(), key("ArrowRight")[0], state()];  // 3rd of 5: right to the end, no wrap
out.end = [key("ArrowRight")[0], state()];
const next = stage().children.find(c => c.className.includes("next")), prev = stage().children.find(c => c.className.includes("prev"));
key("ArrowLeft"); next.focus(); next.onclick(); out.focus = [active() === next, state()[3]];  // a clicked button that becomes the dead end keeps the focus ...
prev.focus(); prev.onclick(); out.focus.push(active() === prev, key("ArrowLeft")[0]);  // ... and the arrow keys go on working
prev.onclick(); prev.onclick(); prev.onclick(); prev.onclick(); out.back = state();
out.keysBack = [key("ArrowLeft")[0], state()[1]]; out.startEdge = state()[2];
lightbox.onclick({ target: lightbox }); out.closed = [lightbox.open, active() === a1];
// an image that fails to load shows the text and flips on; a late failure of an earlier one changes nothing
click(a1); const first = stage().children[0]; key("ArrowRight"); first.onerror(); out.late = state();
const cur = stage().children[0]; cur.onerror(); out.broken = state(); key("ArrowRight"); out.afterBroken = state()[1]; lightbox.close();
// a queued message: the text and the thumbs are siblings inside the li, and its three images flip too
const q1 = link("/t/q1.png"), q2 = link("/t/q2.png"), q3 = link("/t/q3.png"), other = link("/t/o.png");
const queue = box(""); queue.setAttribute("id", "queue");
const li = h("li", null, h("div", { class: "qt" }, "words"), h("div", { class: "thumbs" }, q1, q2, q3)), li2 = h("li", null, h("div", { class: "thumbs" }, other));
queue.append(li, li2);
click(q2); out.queue = [state()[0], key("ArrowRight")[0], state()[0]]; lightbox.close();
click(other); out.queue2 = [bar().children.length, stage().children.length]; lightbox.close();  // the next queued message is not in the set
// a report card whose screenshot the body names again: shown once; opened from the second copy it starts at its URL, and closing returns to that copy
const c1 = link("/t/c1.png"), c2 = link("/t/c2.png"), dup = link("/t/c1.png");
const rc = h("div", { class: "rc" }, c1, c2), original = h("div", { class: "original" }, "as written");
const card = box("entry", rc, h("div", { class: "body" }, dup), original); original.hidden = true;
click(dup); out.dup = [state()[0]]; lightbox.close(); out.dup.push(active() === dup);
click(c1); key("ArrowRight"); key("ArrowLeft"); lightbox.close(); out.dup.push(active() === c1);  // flipped back to the same URL: the clicked link
click(c2); key("ArrowLeft"); lightbox.close(); out.dup.push(active() === c1);  // moved on: the link of the image shown
// switched to Original: the card is hidden and only the visible copy counts
rc.hidden = true; original.hidden = false; click(dup); out.orig = [bar().children.length, stage().children.length]; lightbox.close();
// a lone image has no buttons, counter or arrow flipping (the keys are still kept from the page behind)
const own = link("/t/own.png"); box("entry", own);
click(own); out.own = [bar().children.length, stage().children.length, key("ArrowRight"), state()[0]]; lightbox.close();
const lone = link("/t/lone.png"); box("", lone); click(lone); out.lone = [bar().children.length, stage().children.length]; lightbox.close();
// the log redrawn while the viewer is open: the same URL in the message if it is still there, else the message box
const old = link("/t/r.png"), r2 = link("/t/r2.png"), fresh = link("/t/r.png");
const redrawn = box("entry", old, r2); click(old); old.parentElement.kids.splice(0, 1, fresh); fresh.parentElement = redrawn; old.parentElement = null; lightbox.close();
out.redraw = [active() === fresh];
const swap = (n, m) => { n.replaceWith(m); };
const gone = link("/t/g.png"), g2 = link("/t/g2.png"), goneBox = box("entry", gone, g2); click(gone); drop(goneBox); lightbox.close(); out.redraw.push(active() === msgBox);
// the whole message replaced by a redraw: the same URL in the new copy of the same message (told by its key), not in another message showing it too
const mk = (key, ...paths) => { const links = paths.map(p => link(p)), b = h("div", { class: "entry" }, ...links); b._key = key; return [b, links]; };
const [m1, [m1a, m1b]] = mk("k1", "/t/m1.png", "/t/m2.png"), [m2] = mk("k2", "/t/m2.png");
document.body.append(m1, m2); click(m1a); key("ArrowRight");  // the second image, which another message has too
const [m1n, [, m1nb]] = mk("k1", "/t/m1.png", "/t/m2.png"); swap(m1, m1n); lightbox.close(); out.entry = [active() === m1nb, active().parentElement === m1n];
// a queued message replaced: told by its text from another queued one with the same image
const ql = (words, ...paths) => h("li", null, h("div", { class: "qt" }, words), h("div", { class: "thumbs" }, ...paths.map(p => link(p))));
const qu = box(""); qu.setAttribute("id", "queue"); const qa = ql("first", "/t/n1.png", "/t/n2.png"), qb = ql("second", "/t/n2.png"); qu.append(qb, qa);
click(qa.querySelectorAll("a:has(> img)")[1]); const qa2 = ql("first", "/t/n1.png", "/t/n2.png"); swap(qa, qa2); lightbox.close(); out.queued = [active() === qa2.querySelectorAll("a:has(> img)")[1]];
// the message is gone: the one shown link to that file (a queued message that was sent is a log entry now), else, when two show it, the message box
const [sent] = mk("k3", "/t/sent.png"); swap(qa2, sent); click(sent.children[0]);
const [now] = mk("k4", "/t/sent.png"); swap(sent, now); lightbox.close(); out.sent = [active() === now.children[0]];
const [twin] = mk("k5", "/t/sent.png"); document.body.append(twin); click(now.children[0]); swap(now, mk("k6", "/t/sent.png")[0]); lightbox.close(); out.twins = [active() === msgBox];
// the Artifacts preview: the panel stays, its children are replaced; Open (or the picture) is found again in it; with the file gone the sort button, as the message box is hidden there
const fprev = box(""); fprev.setAttribute("id", "f-prev");
const open = () => h("a", { class: "btn", href: "/api/file?path=/t/art.png", onclick: viewImage }, "Open"), doc = () => h("div", { class: "entry doc" }, link("/t/art.png"));
const o1 = open(); fprev.append(o1, doc()); click(o1); const o2 = open(); fprev.replaceChildren(o2, doc()); lightbox.close(); out.art = [active() === o2];
msgBox.hidden = true; const o3 = open(); fprev.replaceChildren(o3, doc()); click(o3); fprev.replaceChildren(); lightbox.close(); out.artGone = [active() === sortBtn]; msgBox.hidden = false;
// focus goes back to the thumbnail shown last; scrolled into view only when it is out of sight
click(a1); key("ArrowRight"); key("ArrowRight"); a3.rect = { top: 500, bottom: 560 }; lightbox.close(); out.back_ = [active() === a3, scrolled.length];
a2.rect = { top: 10, bottom: 50 }; click(a1); key("ArrowRight"); lightbox.close(); out.visible = [active() === a2, scrolled.length];
console.log(JSON.stringify(out));
"""
        out = json.loads(subprocess.run(["node", "-e", js], capture_output=True, text=True, check=True).stdout)
        S = lambda name, n, what="img:", prev="false", nxt="false": [f"{name}{n} / 5\u00d7", what, prev, nxt]  # the bar's text: name, count, the close button
        self.assertEqual(out["open"], S("b.png", 2))
        self.assertEqual(out["count"], [None, "of", "Close"])
        self.assertEqual(out["keys"], [True, S("c.png", 3), True, S("d.png", 4), True, S("e.png", 5, nxt="true")])  # the report card's shots follow the thumbnails
        self.assertEqual(out["end"], [True, S("e.png", 5, nxt="true")])  # no wrap-around
        self.assertEqual(out["focus"], [True, "true", True, True])  # the focus stays on the buttons clicked, even the one that became the dead end
        self.assertEqual((out["back"], out["keysBack"], out["startEdge"]), (S("a.png", 1, prev="true"), [True, "img:"], "true"))
        self.assertEqual(out["closed"], [False, True])  # the focus is back on the thumbnail shown last
        self.assertEqual(out["late"], S("b.png", 2))  # an earlier image failing late changes nothing
        self.assertEqual((out["broken"], out["afterBroken"]), (S("b.png", 2, "p:Could not load b.png."), "img:"))  # flipped past
        self.assertEqual(out["queue"], ["q2.png2 / 3\u00d7", True, "q3.png3 / 3\u00d7"])  # a queued message's images flip, though the text sits beside them
        self.assertEqual(out["queue2"], [2, 1])  # another queued message is not in the set
        self.assertEqual(out["dup"], ["c1.png1 / 2\u00d7", True, True, True])  # one per URL; closing goes back to the link clicked unless the viewer moved on
        self.assertEqual(out["orig"], [2, 1])  # the hidden card's pictures are not in the set
        self.assertEqual(out["own"], [2, 1, [True, True], "own.png\u00d7"])  # one image: no counter or buttons, no flipping, the key doesn't reach the page
        self.assertEqual(out["lone"], [2, 1])
        self.assertEqual(out["entry"], [True, True])  # a replaced message: its copy of the same image, not the other message's
        self.assertEqual(out["queued"], [True])  # likewise a replaced queued message
        self.assertEqual((out["sent"], out["twins"]), ([True], [True]))  # the one link to the file after the message is gone; two of them: the message box
        self.assertEqual((out["art"], out["artGone"]), ([True], [True]))  # Artifacts: Open again in the redrawn panel; with the file gone, a shown element
        self.assertEqual(out["redraw"], [True, True])  # after a redraw: the same URL in the message, else the message box
        self.assertEqual((out["back_"], out["visible"]), ([True, 1], [True, 1]))  # scrolled into view only when out of sight

    def test_page_at_mentions_reuse_the_command_list(self):
        # checked in headless Chrome: @ at the start or after whitespace lists members (not me@example.com), a pick replaces
        # only the typed @part, keeps the text after the cursor and adds no second space; the / list works as before
        page = page_text()
        match = page[page.index("function cmdMatches()"):page.index("function showCmds()")]
        self.assertIn(r"/(^|\s)@(\S*)$/.exec(v.slice(0, m.selectionStart))", match)
        self.assertIn("members.filter", match)
        pick = page[page.index("function pickCmd("):page.index("// The textarea is two rows")]
        self.assertIn("m.value.slice(0, c.start) + text + rest", pick)
        self.assertIn("setSelectionRange", pick)
        self.assertIn(r"/^\s/.test(rest)", pick)

    def test_page_chat_entries_have_no_timestamp_tooltip(self):
        self.assertNotIn("title: e.ts", page_text())

    def test_page_time_label_adds_the_date_for_earlier_days(self):
        page = page_text()
        fn = page[page.index("const time = (ts, clock)"):page.index("const progress")]
        self.assertIn("d.toDateString() === now.toDateString()", fn)
        self.assertIn("d.getFullYear() === now.getFullYear()", fn)
        self.assertIn("(new Date(start.getTime() + hh * 36e5), true)", page)  # dashboard hour ticks stay clock-only

    def test_page_a_working_member_shows_its_step_and_a_stall_after_ten_quiet_minutes(self):
        if not shutil.which("node"):
            self.skipTest("node not installed")
        src = page_text()
        fns = src[src.index("const stalled ="):src.index("const spendText")]
        js = """const el = (tag, cls, text) => cls + ":" + text, span = ts => Math.round((Date.now() - ts) / 60000) + " min";
""" + fns + """
const at = min => Date.now() - min * 60000, w = { state: "working", since: { ts: at(20) }, last: at(14), step: "Bash: npm test" };
const out = [!!stalled({ ...w, last: at(9) }), progress(w), progress({ ...w, last: at(2) }), progress({ ...w, state: "idle" }), stalled({ ...w, state: "queued" })];
skew = -900000;  // this clock is 15 min ahead of the server's: a step 14 min old here is fresh there
console.log(JSON.stringify([...out, !!stalled(w), !!stalled({ ...w, last: at(30) })]));"""
        got = json.loads(subprocess.run(["node", "-e", js], capture_output=True, text=True, check=True).stdout)
        self.assertEqual(got, [False, ["working for 20 min", ", ", "stall:no step for 14 min"],
                               ["working for 20 min", ", ", "last step 2 min ago"], None, None, False, True])

    def test_page_a_working_members_header_counts_its_output_tokens(self):
        if not shutil.which("node"):
            self.skipTest("node not installed")
        src, app = page_text(), (ROOT / "app.js").read_text()
        line = lambda a: app[app.index(a):app.index("\n", app.index(a)) + 1]  # noqa: E731
        js = """const el = {replaceChildren(...k) { this.kids = k; }}, $ = () => el, span = () => "13 min", h = (tag, a, text) => text;
""" + line("const tok =") + line("const outTok") + line("let skew") + line("const mmss") + line("const compacting") + src[src.index("function drawState"):src.index("setInterval(", src.index("function drawState"))] + """
const draw = (now, n, c) => { drawState(now, {since: {ts: 1}}, {out_tokens: n, compacting: c}); return el.kids.join(""); };
const ago = s => new Date(Date.now() - s * 1000).toISOString();
console.log(JSON.stringify([[0, 950, 1000, 1234, 9949, 9950, 12345, 1234567].map(n => outTok({out_tokens: n}).split(" ")[1]),
  draw("working", 1234), draw("working", null), draw("working", undefined), draw("idle", 5),
  draw("working", 1234, ago(42)), draw("idle", 0, ago(42)), draw("working", null, null), [5, 3723, 600].map(s => mmss(ago(s)))]));"""
        out = json.loads(subprocess.run(["node", "-e", js], capture_output=True, text=True, check=True).stdout)
        self.assertEqual(out, [["0", "950", "1.0k", "1.2k", "9.9k", "10k", "12k", "1.2M"],
                               "working 13 min · ↓ 1.2k tokens", "working 13 min", "working 13 min", "idle",
                               "compacting 0:42", "idle", "working 13 min", ["0:05", "1:02:03", "10:00"]])  # compacting replaces the working time and token count

    def test_page_compaction_uses_the_members_own_answer_the_server_clock_and_ignores_a_bad_time(self):
        if not shutil.which("node"):
            self.skipTest("node not installed")
        app, rail, chat = [(ROOT / f).read_text() for f in ("app.js", "rail.js", "chat.js")]
        line = lambda a: app[app.index(a):app.index("\n", app.index(a)) + 1]  # noqa: E731
        js = line("let skew") + line("const mmss") + line("const compacting") + """
const ago = s => new Date(Date.now() - s * 1000).toISOString();
const t = ago(42), behind = new Date(Date.now() + 120000 - 42000).toISOString();  // 42 s ago by a server clock 2 min ahead of ours
const none = mmss(behind); skew = 120000;
console.log(JSON.stringify([compacting({compacting: null}, {compacting: t}), compacting({}, {compacting: t}), compacting(null, {compacting: t}),
  compacting({compacting: t}, {compacting: null}), compacting({compacting: "-"}, {compacting: t}), compacting(null, {compacting: "-"}), compacting({compacting: ""}, null),
  none, mmss(behind)]));"""
        out = json.loads(subprocess.run(["node", "-e", js], capture_output=True, text=True, check=True).stdout)
        self.assertEqual(out[:7], [None, out[1], out[1], out[3], None, None, None])
        self.assertTrue(out[1] and out[3])  # the overview's time only where the member's answer lacks the field; null wins, a time that doesn't parse is none
        self.assertEqual(out[7:], ["0:00", "0:42"])  # without the offset a slow client clock shows 0:00; with it, the real time
        js = line("let skew") + app[app.index("function ago"):app.index("const stalled")] + """
skew = -900000;  // this clock is 15 min ahead of the server's
const t = new Date(Date.now() + skew - 120000).toISOString();
console.log(JSON.stringify([span(t), ago(t)]));"""
        out = json.loads(subprocess.run(["node", "-e", js], capture_output=True, text=True, check=True).stdout)
        self.assertEqual(out, ["2 min", "2 min ago"])
        self.assertIn("skew = sv - Date.now()", rail)  # the overview's now sets it
        self.assertIn('"aria-hidden": "true" }, mmss(ts)', chat)  # the ticking time stays out of the live region

    def test_page_header_spend_warns_with_what_is_left_from_70_percent_of_a_cap(self):
        if not shutil.which("node"):
            self.skipTest("node not installed")
        src = page_text()
        cut = lambda a, b: src[src.index(a):src.index(b, src.index(a))]  # noqa: E731
        js = """const usd = n => "$" + n, tok = String, el = (tag, cls, text) => [cls, text], h = (tag, a, b) => tag === "span" ? [a.class, b, ...a.title ? [a.title] : []] : b ? [b.class, a] : a;
""" + cut("const spendText", "\n") + "\n" + cut("const capUsed", "function meter") + cut("function meter", "// Fold the teams tree") + cut("function spendFact", "function drawTeamHead").replace('return h("span", null, h("a", { id', 'return [cls, text]; h("span", null, h("a", { id') + """
const t = (cost, o) => spendFact({ id: "a", total: { cost_usd: cost, tokens_in: 900, tokens_out: 50 }, cap_usd: 100, cap_tokens: null, ...o });
console.log(JSON.stringify([t(69), t(70), t(86), t(100, { over: "$100.00 of $100.00" }), t(86, { archived: 1 }), t(1, { cap_usd: null, cap_tokens: 1000 }), t(60, { cap_usd: null }),
  t(10, { cap_tokens: 1000 }), t(80, { cap_tokens: 10000 }), t(99.6)]));
const o = { cap_usd: 8.3 }, zero = { cap_usd: 0, cap_tokens: 100, over: "$0.00 of $0.00" }, lost = { over: "spend unknown (bad ledger)" };
const m = (cost, o) => { const [cls, a] = meter({ cap_usd: 100, cap_tokens: null, total: { cost_usd: cost, tokens_in: 80, tokens_out: 0 }, ...o }); return [cls, a["aria-label"]]; };
console.log(JSON.stringify([t(5.81, o), m(5.81, o), m(0, zero), m(0, lost), t(0, lost)]));
console.log(JSON.stringify([t("872.01", { cap_usd: "1000.00" }), t("99.60"), t("1005.50", { cap_usd: "1000.00", over: "x" }), t("60.00", { cap_usd: null }), t(0, lost),
  t("123.45", { cap_usd: "150.00", archived: 1 })]));"""
        got, edge, short = map(json.loads, subprocess.run(["node", "-e", js], capture_output=True, text=True, check=True).stdout.splitlines())
        self.assertEqual(short, [["warn", "$872 of $1000 · 13% left"], ["warn", "$99.60 of $100 · <1% left"], ["over", "$1005 of $1000 · turns wait"],
                                 ["warn", "$60.00 · no cap"], ["over", "$0 of $100 · spend unknown (bad ledger)"],
                                 ["", "$123 of $150", "$123.45 of $150.00 cap"]])  # archived: no link, the cents stay in the title
        css = (ROOT / "app.css").read_text()
        self.assertNotRegex(css, r"\.facts \.warn")  # it would take the meter's <i class="warn"> out of its bar
        self.assertNotIn(".thead .facts a.warn", css)  # coloured text beside the name too, no pill
        self.assertEqual(edge, [["warn", "$5.81 of $8.3 · 30% left"], ["warn", "70% of the cap"], ["over", "100% of the cap"],
                                ["over", "spend unknown (bad ledger)"], ["over", "$0 of $100 · spend unknown (bad ledger)"]])
        self.assertEqual(got, [["", "$69 of $100"], ["warn", "$70 of $100 · 30% left"], ["warn", "$86 of $100 · 14% left"],
                               ["over", "$100 of $100 · turns wait"], ["", "$86 of $100", "$86 of $100 cap"],
                               ["warn", "$1 or 1000 tokens · 5% left"], ["warn", "$60 · no cap"],
                               ["warn", "$10 of $100 or 1000 tokens · 5% left"], ["warn", "$80 of $100 or 10000 tokens · 20% left"],
                               ["warn", "$99.6 of $100 · <1% left"]])

    def test_page_raises_a_reached_spend_cap_from_the_chat_note_and_needs_you(self):
        if not shutil.which("node"):
            self.skipTest("node not installed")
        src = page_text()
        cut = lambda a, b: src[src.index(a):src.index(b, src.index(a))]  # noqa: E731
        js = """
const h = (tag, p, ...kids) => ({ tag, ...p, textContent: kids.join("") }), guard = fn => fn, poll = fn => fn, loadOverview = () => {};
let stored;  // what the server's overview says now; null: the same as the page's
const posts = [], api = async (url, body, t) => url === "/api/overview" ? { teams: [stored || teams.a] } : void posts.push([url, body, t]);
const teams = {}, teamOf = id => teams[id];
""" + cut("const spendUnknown", "function meter") + cut("// A plain click on a link to a team's cap", "// The team's facts") + cut("// The \"spend cap reached\" note", "const paintBlocks") + """
const t = (o = {}) => teams.a = { id: "a", over: "$10.00 of $10.00", cap_usd: 10, cap_tokens: null, total: { cost_usd: 12.3456, tokens_in: 900, tokens_out: 100 }, members: [{ name: "lead", queued: 1 }], ...o };
const labels = o => capActs(t(o)).map(a => a.textContent);
console.log(JSON.stringify([labels(), labels({ cap_tokens: 5000 }), labels({ cap_tokens: 1000 }), labels({ over: "spend unknown (bad ledger)" }), labels({ over: null }), labels({ archived: true })]));
// the chat: a note keeps the buttons only while it is the latest and no turn came after it
const mk = cls => ({ cls, kids: [], querySelector() { return this.kids[0] && { remove: () => { this.kids = []; } }; }, append(k) { this.kids = [k]; } });
let entries = [];
const log = { querySelectorAll: sel => entries.filter(e => sel.replace(":not(.draft)", "").split(", ").includes(".entry." + e.cls)) }, $ = () => log, team = "a", current = "lead";
t();
const old = mk("capnote"), last = mk("capnote"), shown = () => [old, last].map(b => b.kids.length);
const seen = [];
entries = [old, last]; paintCap(); seen.push(shown());
entries = [old, last, mk("msg")]; paintCap(); seen.push(shown());
entries = [old]; paintCap(); seen.push(shown());
t({ over: null }); paintCap(); seen.push(shown());
t(); paintCap(); seen.push(shown());
t({ members: [{ name: "lead", queued: 0 }] }); paintCap(); seen.push(shown());  // the queue was emptied
console.log(JSON.stringify(seen));
(async () => {
  const click = async (page, now) => { t(page); stored = now && { ...t(now) }; t(page); await capActs(teams.a)[1].onclick(); };
  await click();
  await click({}, { cap_usd: 1000, over: null });  // raised elsewhere: no longer over, nothing to save
  await click({}, { cap_usd: 20, total: { cost_usd: 25, tokens_in: 0, tokens_out: 0 } });  // spent more since
  await click({}, { cap_usd: 5, cap_tokens: 1000 });  // now over its token cap
  console.log(JSON.stringify(posts));
})();"""
        labels, notes, posts = map(json.loads, subprocess.run(["node", "-e", js], capture_output=True, text=True, check=True).stdout.splitlines())
        both = ["+$20", "+$50", "Settings"]
        self.assertEqual(labels, [both, both, ["Settings"], ["Settings"], [], []])  # a reached token cap or unknown spend: no +$
        self.assertEqual(notes, [[0, 1], [0, 0], [1, 0], [0, 0], [1, 0], [0, 0]])
        # spent so far (as read at the click) + $50 and no other setting; nothing once the team isn't over, or $ can't help
        self.assertEqual(posts, [["/api/settings", {"cap_usd": "62.35"}, "a"], ["/api/settings", {"cap_usd": "75"}, "a"]])

    @unittest.skipUnless(shutil.which("node"), "needs node")
    def test_page_permanent_is_a_labelled_lock_not_a_word(self):
        src = page_text()
        at = src.index("const lineIcon")
        js = """const document = { createElementNS: (ns, tag) => ({ tag, a: {}, kids: [], setAttribute(k, v) { this.a[k] = v; }, append(k) { this.kids.push(k); } }) };
const h = (tag, a, ...kids) => ({ tag, a, kids });
""" + src[at:src.index("\n}", src.index("function permTag")) + 2] + """
console.log(JSON.stringify([permTag({}), permTag({ permanent: true })]));"""
        none, tag = json.loads(subprocess.run(["node", "-e", js], capture_output=True, text=True, check=True).stdout)
        self.assertEqual(none, "")
        self.assertEqual((tag["a"]["role"], tag["a"]["title"], tag["a"]["aria-label"]), ("img",) + ("Permanent: can't be fired without --force",) * 2)
        self.assertEqual([k["tag"] for k in tag["kids"]], ["svg"])  # no text: the word cut the tree row
        short = re.search(r"#tree \.m \.nm\.short \{([^}]*)\}", (ROOT / "app.css").read_text()).group(1)
        self.assertEqual(short.strip(), "min-width: 0;")  # flex: none would push a busy row's badge out of the tree

    def test_page_markdown(self):
        # md() from index.html run under node with a tiny fake DOM: tags are serialised, text is escaped
        import shutil
        if not shutil.which("node"):
            self.skipTest("node not installed")
        src = page_text()
        start = src.index("// @name of a team member")
        end = src.index("// The composer's tool row")  # md() and, after it, quoteParts()
        js = """
const document = { createElement: tag => ({ tag, kids: [], className: "", style: {}, setAttribute() {}, append(...k) { this.kids.push(...k); } }) };
const ser = n => typeof n === "string" ? n.replace(/</g, "&lt;") : "<" + n.tag + ">" + n.kids.map(ser).join("") + "</" + n.tag + ">";
function h(tag, props, ...kids) { const e = document.createElement(tag); e.append(...kids.flat(Infinity).filter(k => k != null && k !== false && k !== "")); return e; }
const el = (tag, cls, text) => Object.assign(h(tag, null, text), { className: cls || "" });
const brief = s => s, up = "/t/uploads/lead/20261210-120000-0a1b2c-";
const members = ["qa", "lead", "web-dev"].map(name => ({ name, display: name })), select = () => {}, whoOf = s => s === "lead" ? "Pip" : s, sentName = s => s === "lead" ? "Assistant" : s;
let replyTo, chip; const drawShut = () => {}, $ = () => ({ replaceChildren(k) { chip = k; }, focus() {}, classList: { contains: () => false } }), first = s => s.split("\\n")[0];
const topic = "", topicOf = id => id === "d" ? { id, name: "Design" } : undefined, plugEmit = () => {}, plugLeave = () => {}, composerCheck = () => {};
""" + src[src.index("const shownAs"):src.index("function render()")] + src[src.index("const UPLOAD"):src.index("function attached(")] + src[start:end] + src[src.index("function setReply"):src.index("function quoted")] + """
const t = s => md(s).map(ser).join("");
console.log(JSON.stringify([
  t("a **b** `c`"), t("| a | b |\\n|---|:-:|\\n| `x|y` | **z** |\\nend"), t("# H\\n- one\\n  - two\\n1. n"),
  t("```\\n| a |\\n**no** <i>\\n```"), t("<img src=x onerror=1> **open\\n| not | table"),
  t("@qa, @lead; @nobody a@qa.com @qaz `@qa` **@web-dev** x@lead"),
  ["Working: x", "done", "blocked: y", "idle", "waiting: z", "", "doneness"].map(stateOf),
  ["> [lead]\\n> one\\n> two\\n\\nok", "> npm test\\n> jest", "> [!NOTE]\\n> careful", "> [lead]\\n> > [qa]\\n> > old\\n> \\n> new\\n\\nx", "> [Assistant]\\n> hi\\n\\nok"]
    .map(s => quoteParts(s).map((q, i) => i ? q : [ser(q), q.title || ""])),
  ["> [qa]\\n> old\\n\\nnew", "> hand\\n\\ntyped", "> [qa]\\n> only a quote"].map(s => (setReply("lead", s), replyTo.text)),
  ["> [you]\\n> look\\n> \\n> Attached files:\\n> - /t/upl…\\n\\nok", "> [you]\\n> \\n> \\n> Attached files:\\n> - " + up + "a\\n\\nok",
   "> [you]\\n> look\\n> Attached files:\\n> - " + up + "a\\n> - " + up + "b\\n> then this\\n\\nok",
   "> [you]\\n> look\\n> Attached files:\\n> - " + up + "a\\n> -…\\n\\nok",
   "> [you]\\n> mine\\n> Attached files:\\n> - /etc/hosts\\n> keep\\n\\nok"].map(s => quoteParts(s)[0]).map(q => [ser(q), q.title]),
  [undefined, "d"].map(id => (setReply("lead", "hi", id), [replyTo.topic || "", ser(chip)])),
  (setReply("Assistant", "hi"), [replyTo.who, ser(chip)])]));
"""
        out = json.loads(subprocess.run(["node", "-e", js], capture_output=True, text=True, check=True).stdout)
        self.assertEqual(out[0], "a <b>b</b> <code>c</code>")
        self.assertEqual(out[1], "<div><table><thead><tr><th>a</th><th>b</th></tr></thead><tbody><tr><td><code>x|y</code></td><td><b>z</b></td></tr></tbody></table></div>end")
        self.assertEqual(out[2], "<div><b>H</b></div><ul><li>one<ul><li>two</li></ul></li></ul><ol><li>n</li></ol>")
        self.assertEqual(out[3], "<div><pre><code>| a |\n**no** &lt;i></code></pre><button>Copy</button></div>")
        self.assertEqual(out[4], "&lt;img src=x onerror=1> **open\n| not | table")
        self.assertEqual(out[5], "<button>@qa</button>, <button>@lead</button>; @nobody a@qa.com @qaz <code>@qa</code> <b><button>@web-dev</button></b> x@lead")
        self.assertEqual(out[6], ["working", "done", "blocked", "idle", "", "", ""])
        # a Reply's quote is drawn as one line, the full text on hover; one typed or pasted by hand keeps its lines
        self.assertEqual(out[7], [[["<div>lead: one two</div>", "one\ntwo"], "ok"], [["<div>npm test\njest</div>", ""], ""],
                                  [["<div>[!NOTE]\ncareful</div>", ""], ""],  # not a name Reply writes
                                  [["<div>lead: new</div>", "> [qa]\n> old\n\nnew"], "x"],  # a reply to a reply: its own words
                                  [["<div>Pip: hi</div>", "hi"], "ok"]])  # the assistant's lead: written "Assistant", drawn with its name
        self.assertEqual(out[8], ["new", "> hand\n\ntyped", "> [qa]\n> only a quote"])  # Reply leaves the older quote behind
        # your quote: only the upload list's lines go (the last may be cut short), never what follows or a list typed by hand
        self.assertEqual(out[9], [["<div>you: look</div>", "look\n"], ["<div>you: (files)</div>", "\n\n(files)"],
                                  ["<div>you: look then this</div>", "look\nthen this"], ["<div>you: look</div>", "look"],
                                  ["<div>you: mine Attached files: - /etc/hosts keep</div>", "mine\nAttached files:\n- /etc/hosts\nkeep"]])
        self.assertEqual(out[10], [["", "<span>Replying to lead: hi</span>"], ["d", "<span>Replying to lead in Design: hi</span>"]])
        self.assertEqual(out[11], ["Assistant", "<span>Replying to Pip: hi</span>"])

    def test_page_choices(self):
        # an agent's ```choice blocks (chat.js) under node with a tiny fake DOM: parsing, answering with a click, closing once you wrote
        import shutil
        if not shutil.which("node"):
            self.skipTest("node not installed")
        src, app = page_text(), (ROOT / "app.js").read_text()
        cut = lambda a, b: src[src.index(a):src.index(b)]
        js = """
const document = { createElement: tag => ({ tag, kids: [], className: "", attrs: {}, on: new Set(),
  get classList() { return { toggle: (c, v) => v ? this.on.add(c) : this.on.delete(c), remove: c => this.on.delete(c) }; },
  setAttribute(k, v) { this.attrs[k] = v; }, append(...k) { this.kids.push(...k); }, after(n) { this.next = n; } }) };
""" + app[app.index("function h("):app.index("// Image viewer")] + """
const text = n => typeof n === "string" ? n : n.kids.map(text).join("");
const members = [{ name: "lead", display: "lead" }], guard = fn => fn;
let team = "t", current = "lead", pinned = false, sent = [], fail = false, log = [], queuedMine = [], ot = {};
const fields = [{}], teamOf = () => ot, $ = () => ({ children: log, querySelectorAll: () => fields }), toBottom = () => {}, loadLog = () => {}, loadMembers = () => {};
const ASSISTANT = "assistant", isAssistant = t => !!t?.asst, asstName = t => t.name, nameOf = s => s;
const sendTo = async (...a) => { if (fail) throw new Error("no"); sent.push(a); };
const topicOf = id => members[0].topics?.find(x => x.id === id);
""" + cut("const whoOf", "function render()") + cut("// @name of a team member", "// The composer's tool row") + cut("function replyRef", "// md(text)") + cut("// Which options your", "// Consecutive tool entries") + """
const one = "```choice\\n\\nWhich limit?\\n- 60 a minute (recommended)\\n- 120 a minute\\n```";
const two = "Two things.\\n```choice\\nShip?\\n- Yes\\n- Yes, with logs\\n```\\nand\\n```choice\\nTag?\\n- Yes\\n- No\\n```";
const bad = ["Two?\\n- a (recommended)\\n- b (recommended)", "- a\\n- b", "Only one?\\n- a", "Prose?\\n- a\\n- b\\nmore", "", "Empty?\\n- \\n- b"].map(b => "```choice\\n" + b + "\\n```")
  .concat("```choice\\nOpen?\\n- a\\n- b");  // the fence never closes
const parse = (t, on = true) => { const asks = [], out = md(t, false, on ? asks : null); return { asks, out }; };
const seen = a => a.map(x => [x.q, x.options.map(o => [o.text, o.rec])]);
console.log(JSON.stringify([seen(parse(one).asks), seen(parse(two).asks), parse(one).asks[0].buttons.map(text),
  [...bad.map(b => parse(b)), parse(one, false)].map(r => [r.asks.length, r.out.map(n => n.className)])]));
const entry = (t, name = "lead") => { const box = {}, asks = parse(t).asks; wireChoices(box, asks, name, t, "lead", "t"); return box; };
const state = box => box._choices.map(a => a.buttons.map(b => `${b.disabled ? "off" : "on"}${b.on.has("chosen") ? " chosen" : ""}`));
(async () => {
  const a = entry(one), seq = [];
  await a._choices[0].buttons[1].onclick(); await a._choices[0].buttons[0].onclick();  // the second click sends nothing
  seq.push(sent.map(x => x.slice(0, 3)), state(a), !!a._send);
  sent = [];
  const b = entry(two), [q1, q2] = b._choices;
  seq.push(b._send.hidden, q2.node.next === b._send);
  await q1.buttons[0].onclick(); await q2.buttons[1].onclick(); await q1.buttons[1].onclick();  // a pick can be changed
  seq.push(sent.length, b._send.hidden, q1.buttons.map(x => x.attrs["aria-pressed"]));
  fail = true; await b._send.onclick().catch(() => {}); seq.push(state(b), b._send.hidden);  // a failed send opens them again
  fail = false; await b._send.onclick(); seq.push(sent[0][2].split("\\n\\n").pop(), state(b), b._send.hidden);
  console.log(JSON.stringify(seq));
  // your next message in the log closes the choices before it, not after it
  const old = entry(two), typed = entry(one), late = entry(one);
  log = [old, { _mine: "Ship?: Yes\\nTag?: No" }, typed, {}, { _mine: "Which limit? 120 a minute, or not?" }, late];
  settleChoices();
  console.log(JSON.stringify([state(old), state(typed), state(late)]));
  const pick = (own, one) => pickedIn({ q: "Q", options: ["Yes", "No"].map(text => ({ text })) }, own, one);
  console.log(JSON.stringify([pick("No", true), pick("Yes and No both have trade-offs. Can you clarify?", true), pick("yes", true),
    pick("Q: No\\nR: Yes", false), pick("No", false)]));
  // a queued answer that quotes a message closes it (a reload before the log has it), and only that one; a read-only chat disables all
  const w = entry(one), other = entry(two);
  const mine = (text, topic = "") => ({ text, topic });
  queuedMine = [mine("hello"), mine(w._quote + "120 a minute")]; log = [w, other]; settleChoices();
  const read = [fields[0].disabled]; ot = { archived: true }; settleChoices(); read.push(fields[0].disabled);
  console.log(JSON.stringify([state(w), state(other), read]));
  // an answer in another topic closes nothing; a click answers into the question's topic; a closed topic's buttons are off
  ot = {}; queuedMine = []; sent = [];
  members[0].topics = [{ id: "aaaaaaaa" }, { id: "bbbbbbbb", closed: "2026-01-01T00:00:00+00:00" }];
  const asked = entry(one), elsewhere = entry(one), shut = entry(one);
  asked._e = { topic: "aaaaaaaa" }; elsewhere._e = {}; shut._e = { topic: "bbbbbbbb" };
  log = [asked, elsewhere, { _mine: "no", _e: { topic: "bbbbbbbb" } }]; fields.splice(0, 1, ...[asked, shut].map(box => ({ closest: () => box })));
  settleChoices();
  const open = [state(asked), state(elsewhere), fields.map(f => f.disabled)];
  await asked._choices[0].buttons[1].onclick();
  // the same question in two topics: an answer still queued closes only its own topic's
  const two_ = ["aaaaaaaa", "cccccccc"].map(topic => Object.assign(entry(one), { _e: { topic } }));
  members[0].topics.push({ id: "cccccccc" }); queuedMine = [mine(two_[0]._quote + "120 a minute", "cccccccc")]; log = two_; fields.splice(0); settleChoices();
  console.log(JSON.stringify([open, sent[0].slice(3), two_.map(state)]));
  // the assistant renamed: the answer it got is still queued for the rebuilt question, and reads with the new name
  team = ASSISTANT; ot = undefined; members[0].topics = undefined; sent = [];  // answered on a direct load: no overview yet
  const early = quoteParts("> [Assistant]\\n> hi\\n\\nok")[0].className;
  await entry(one, sentName("lead"))._choices[0].buttons[1].onclick();
  ot = { asst: true, name: "Pip" }; const again = entry(one, sentName("lead")); log = [again]; queuedMine = [mine(sent[0][2])]; fields.splice(0); settleChoices();
  const [quote, rest] = quoteParts(sent[0][2]);
  // and render() rewrites a quote already on screen
  const shown = text(quote).split(":")[0]; ot.name = "Vimes"; quote.getAttribute = k => quote.attrs[k];
  (($) => { """ + cut("  if (isAssistant(ot)) {  // renamed since drawn", "  const o = m && state(m.name)") + """ })(() => ({ querySelectorAll: s => s.startsWith(".quote") ? [quote] : [] }));
  console.log(JSON.stringify([sent[0][2].split("\\n")[0], state(again), quote.className, shown, quote.textContent.split(":")[0], rest, early]));
})();
"""
        out = [json.loads(l) for l in subprocess.run(["node", "-e", js], capture_output=True, text=True, check=True).stdout.splitlines()]
        parsed, answered, settled, picked, queued, topics, renamed = out
        self.assertEqual(renamed, ["> [Assistant]", [["off", "off chosen"]], "quote reply", "Pip", "Vimes", "120 a minute", "quote reply"])
        for call in ("setReply(sentName(e.from), ", "wireChoices(box, asks, sentName(e.from), "):  # what draw() writes into a Reply
            self.assertIn(call, src)
        self.assertEqual(topics, [[[["on", "on"]], [["on", "on"]], [False, True]], [[], "aaaaaaaa", True, "choice"], [[["on", "on"]], [["off", "off chosen"]]]])  # a choice answer is fixed: it stays in its topic
        self.assertEqual(parsed[0], [["Which limit?", [["60 a minute", True], ["120 a minute", False]]]])
        self.assertEqual(parsed[1], [["Ship?", [["Yes", False], ["Yes, with logs", False]]], ["Tag?", [["Yes", False], ["No", False]]]])
        self.assertEqual(parsed[2], ["60 a minuterecommended", "120 a minute"])
        self.assertEqual(parsed[3], [[0, ["codebox"]]] * 8)  # malformed, or not asked for (a draft, a note): an ordinary code block
        quote = "> [lead]\n> ```choice\n> \n> Which limit?\n> - 60 a minute (recommended)\n> - 120 a minute\n> ```\n\n120 a minute"
        off = ["off", "off chosen"]
        self.assertEqual(answered, [
            [["t", "lead", quote]], [off], False,  # one block: the click sends
            True, True,  # several: Send is hidden, under the last block
            0, False, ["false", "true"],
            [["on", "on"], ["on", "on"]], False,
            "Ship?: Yes, with logs\nTag?: No", [off, off], True])
        self.assertEqual(settled, [[["off chosen", "off"], off], [["off", "off"]], [["on", "on"]]])  # other words close, nothing marked
        self.assertEqual(picked, [["No"], [], [], ["No"], []])
        self.assertEqual(queued, [[off], [["on", "on"], ["on", "on"]], [False, True]])

    def test_page_search(self):
        # search in a chat (chat.js) under node: the snippet, hits that are too old to pick, and the jump to a hit's entry
        import shutil
        if not shutil.which("node"):
            self.skipTest("node not installed")
        src, app = page_text(), (ROOT / "app.js").read_text()
        cut = lambda a, b: src[src.index(a):src.index(b)]
        swift = (ROOT / "app" / "main.swift").read_text()
        self.assertIn('evaluateJavaScript("window.coteamFind?.()")', swift)  # the Mac app's ⌘F
        self.assertNotRegex(swift, "NSSearchField|findNext")  # and no whole-page find of its own
        js = """
const document = { createElement: tag => ({ tag, kids: [], attrs: {}, set textContent(v) { this.kids = [v]; }, append(...k) { this.kids.push(...k); }, setAttribute(k, v) { this.attrs[k] = v; }, scrollIntoView() {} }),
  addEventListener() {}, querySelector: () => null };
""" + app[app.index("function h("):app.index("// Image viewer")] + """
const els = {}, $ = id => els[id] ||= { kids: [], attrs: {}, value: "", get children() { return this.kids; }, replaceChildren(...k) { this.kids = k; }, querySelector: () => true, focus() {}, select() {}, setAttribute(k, v) { this.attrs[k] = v; }, removeAttribute(k) { delete this.attrs[k]; } };
const text = n => typeof n === "string" ? n : n.kids.map(text).join("");
const nameOf = id => id, stamp = ts => ts, pinWhen = ts => ts, guard = fn => fn, drawPins = () => {}, closePins = () => {}, MAC = true;
const timers = [], setTimeout = f => timers.push(f), clearTimeout = () => timers.length = 0;
let team = "t", current = "lead", view = "team", tab = "chat", pinsOpen = false, pinGone = "", oldest = 0, lastTop = 0, answer, asked = [];
let older, jumped = []; const pin = () => {};
const api = url => (asked.push(url), new Promise(r => answer = r));
""" + cut("const pinKey", "function drawPins") + cut("async function entryOf", "// Reply:") + """
const long = "a".repeat(50) + "\\n\\nThe Rate  limit is 60 (a+b)." + "z".repeat(300);
const s = snippet(long, "rate limit"), plain = snippet("Straße", "strasse");
console.log(JSON.stringify([[s[0], s[1], s[2].slice(0, 12), s[2].length], snippet("see (A+B) here", "(a+b)"), plain, snippet("short x1 y", "x1")]));
const hit = text => ({ ts: "T", from: "lead", kind: "msg", text });
const rows = () => $("searchhits").kids.map(li => [li.kids.map(text), li.kids[1].kids.filter(k => k.tag === "mark").map(text), li.attrs["aria-selected"]]);
const type = v => { $("searchq").value = v; $("searchq").oninput(); };
const enter = () => $("searchq").onkeydown({ key: "Enter", preventDefault() {} });
const wait = () => new Promise(r => setImmediate(r));
const box = e => ({ _e: e, _key: pinKey(e), offsetTop: 0, classList: { add: () => jumped.push(e.text), remove() {} } });
(async () => {
  const seq = [];
  let p = runSearch("x y&"); answer({ hits: [hit("an x y& one"), hit("x Y& two")], more: true }); await p;
  seq.push(asked.slice(), rows(), $("searchnote").textContent, $("searchq").attrs["aria-activedescendant"]);
  // the member, the team and the words each outdate an answer on its way
  for (const leave of [() => current = "rita", () => team = "u", () => closeSearch()]) {
    p = runSearch("two"); leave(); answer({ hits: [hit("two")], more: false }); await p;
    seq.push(rows().length);
    current = "lead"; team = "t";
  }
  p = runSearch("none"); answer({ hits: [], more: false }); await p; seq.push($("searchnote").textContent);
  // typing on drops the old words' hits at once: neither shown nor picked by Enter, and the new ones are asked for once, later
  p = runSearch("old"); answer({ hits: [hit("old")], more: false }); await p;
  $("log").kids = [box(hit("old"))]; asked.length = 0; type("older"); enter(); await wait();
  seq.push([rows().length, jumped.slice(), asked.length, timers.length]);
  // two messages with one pin key (same second, same sender, colliding hashes): the hit picks its own
  const aa = hit("Roadmap Aa"), bb = hit("Roadmap BB");
  $("log").kids = [box(aa), box(bb)];
  p = runSearch("road"); answer({ hits: [bb, aa], more: false }); await p; enter(); await wait();
  seq.push([pinKey(aa) === pinKey(bb), jumped.splice(0)]);
  // a hit far back loads older pages up to it, and closing the search stops the loading
  for (const close of [false, true]) {
    let loads = 0; oldest = 600;
    $("log").kids = [];
    older = async () => { oldest -= 200; if (++loads === 3) $("log").kids = [box(hit("far back"))]; if (close) hideSearch(); };
    p = runSearch("far"); answer({ hits: [hit("far back")], more: false }); await p; $("search").hidden = false; enter(); await wait(); await wait();
    seq.push([loads, jumped.splice(0), $("search").hidden, $("searchnote").textContent]);
  }
  // ⌘F and the Mac app's menu: the chat's search where a chat is shown, else nothing
  openSearch = () => seq.push("opened");
  seq.push(coteamFind(), (tab = "hire", coteamFind()), (tab = "chat", view = "dash", coteamFind()));
  console.log(JSON.stringify(seq));
})();
"""
        out = [json.loads(l) for l in subprocess.run(["node", "-e", js], capture_output=True, text=True, check=True).stdout.splitlines()]
        snips, seq = out
        self.assertEqual(snips[0], ["…" + "a" * 25 + " The ", "Rate limit", " is 60 (a+b)", 160])
        self.assertEqual(snips[1:], [["see ", "(A+B)", " here"], ["Straße", "", ""], ["short ", "x1", " y"]])
        self.assertEqual(seq[0], ["/api/search/lead?q=x%20y%26"])
        self.assertEqual(seq[1], [[["lead T", "an x y& one"], ["x y&"], "true"], [["lead T", "x Y& two"], ["x Y&"], "false"]])
        self.assertEqual(seq[2:9], ["The 2 newest matches; there are more.", "hit-0", 2, 2, 0, "No matches.", [0, [], 0, 1]])
        self.assertEqual(seq[9], [True, ["Roadmap BB"]])
        self.assertEqual(seq[10], [3, ["far back"], True, ""])  # loaded back, jumped, the search closed
        self.assertEqual(seq[11], [1, [], True, ""])  # closed meanwhile: one page, no jump
        self.assertEqual(seq[12:], ["opened", True, False, False])

    def test_page_ctx_band(self):
        # ctxBand() from index.html under node: colour band of context use against the limit that applies
        import shutil
        if not shutil.which("node"):
            self.skipTest("node not installed")
        src = page_text()
        start = src.index("const ctxBand")
        js = src[start:src.index("\n", start)] + """
const b = (tokens, limit, window) => ctxBand({ tokens, limit, window });
console.log(JSON.stringify([b(49, 100), b(50, 100), b(69, 100), b(70, 100), b(89, 100), b(90, 100), b(500, 100),
  b(390, 400, 1000), b(50, undefined, 100), b(5, undefined, undefined), b(5, null, null), ctxBand(null), b(0, 100)]));
"""
        out = json.loads(subprocess.run(["node", "-e", js], capture_output=True, text=True, check=True).stdout)
        self.assertEqual(out, ["done", "queue", "queue", "work", "work", "block", "block", "block", "queue", "", "", "", "done"])

    def test_page_turn_ticks_list(self):
        # the turn ticks of chat.js under node: a tick is a message of the human's; peers', coteam's and the member's
        # own incoming entries get none and don't take the answer, the first thing the member says after it; one tick is tabbable; an open popover gets the answer that arrives
        import shutil
        if not shutil.which("node"):
            self.skipTest("node not installed")
        src = page_text()
        start = src.index("const startsTurn")
        code = src[start:src.index("\n", start) + 1] + src[src.index("function turnsOf"):src.index('$("turnmap").onpointerleave')]
        js = """
const el = (tag, cls, text) => ({text});
const h = (tag, props) => ({...props, tabIndex: +props.tabindex, attr: {}, offsetTop: 0, offsetHeight: 10,
  setAttribute(k, v) { this.attr[k] = v; }, removeAttribute(k) { delete this.attr[k]; }});
const log = {children: [], offsetTop: 0, offsetWidth: 0, clientWidth: 0, scrollTop: 0, scrollHeight: 1000, clientHeight: 100, offsetParent: {}};
const map = {style: {}, children: [], offsetTop: 0, offsetWidth: 22, replaceChildren(...k) { this.children = k; }, contains: n => map.children.includes(n)};
const pop = {style: {}, replaceChildren(...k) { this.shown = k.map(x => x.text); }, offsetHeight: 20};
const $ = id => ({log, turnmap: map, turnpop: pop, logbox: {clientHeight: 500}})[id];
const document = {activeElement: null}, nameOf = n => n;
""" + code + """
const msg = (top, e, from, ask) => ({offsetTop: top, ...startsTurn(e, from) && {_turn: e}, ...ask && {_ask: {text: ask}}, ...e.from === "me" && {_said: e.text}});  // as draw() marks them
const into = (from, text, more) => ({kind: "msg", from, text, ...more});
log.children = [msg(0, into("me", "before any message"), ""), msg(10, into("you", "> old\\nnew q"), " you", "new q"),
  msg(20, into("coteam", "task stopped", {incoming: true}), ""), msg(30, into("qa", "peer, no mark"), " peer"),
  msg(40, into("me", "note to self", {incoming: true}), ""), msg(50, into("me", " first answer "), ""), msg(60, into("me", "more"), ""),
  msg(300, into("you", "unanswered", {incoming: true}), " you"), msg(600, into("you", "third"), " you")];
const auto = msg(0, into("you", "[schedule] morning check", {incoming: true}), " you", "[schedule] morning check");
const out = [turnsOf(log.children).map(t => [t.from, t.text, t.reply])];
const tabs = () => map.children.map(b => [b.tabIndex, b.attr["aria-current"] || ""].join());
drawTurns(); out.push(tabs());
log.scrollTop = 600; markTurn(); out.push(tabs());
showTurn(log.children.at(-1)); out.push(pop.shown);
log.children = [...log.children, msg(950, into("me", "done"), "")]; drawTurns(); out.push(pop.shown);
log.children = [auto, ...log.children]; drawTurns(); showTurn(auto); out.push([auto._tick["aria-label"], pop.shown]);
console.log(JSON.stringify(out));
"""
        out = json.loads(subprocess.run(["node", "-e", js], capture_output=True, text=True, check=True).stdout)
        self.assertEqual(out.pop(), ["automation: morning check", ["automation: morning check", "before any message"]])  # reads apart from a typed one
        self.assertEqual(out[0], [["you", "new q", "first answer"], ["you", "unanswered", ""], ["you", "third", ""]])
        self.assertEqual(out[1], ["0,true", "-1,", "-1,"])  # at the top
        self.assertEqual(out[2], ["-1,", "-1,", "0,true"])  # scrolled: one tick in view, the one Tab stop
        self.assertEqual(out[3:], [["third"], ["third", "done"]])

    def test_page_chat_images(self):
        # chatImages() from index.html under node: only listed, existing, safe images that the text names
        import shutil
        if not shutil.which("node"):
            self.skipTest("node not installed")
        src = page_text()
        js = src[src.index("const IMG ="):src.index("const fileUrl")] + """
const f = (path, exists = true) => ({ path, exists });
const files = [f("/w/a.png"), f("/w/b b.png"), f("/w/c.svg"), f("/w/gone.png", false), f("/w/notes.txt"), f("/w/d.JPG")];
const t = s => chatImages(s, files).map(x => x.path);
console.log(JSON.stringify([t("saved `/w/a.png`."), t("see (/w/x/../a.png), /w//d.JPG:"), t("/etc/passwd /w/c.svg /w/gone.png /w/notes.txt"),
  t("/w/unlisted.png"), t("a.png ./a.png w/a.png"), t("xx/w/a.png")]));
"""
        out = json.loads(subprocess.run(["node", "-e", js], capture_output=True, text=True, check=True).stdout)
        self.assertEqual(out, [["/w/a.png"], ["/w/a.png", "/w/d.JPG"], [], [], [], []])

    def test_page_attached_files(self):
        # attached() and brief() from chat.js under node: your message's words, apart from the uploads listed at its end
        import shutil
        if not shutil.which("node"):
            self.skipTest("node not installed")
        src = page_text()
        js = src[src.index("function thumb("):src.index("const attachment")] + """
const up = (n) => "/my home/uploads/lead/20261210-120000-0a1b2c-" + n, list = "\\n\\nAttached files:\\n- " + up("é a.png") + "\\n- " + up("b.txt");
console.log(JSON.stringify([attached("look" + list), attached(list), attached("see\\n\\nAttached files:\\n- /u/a.png"),
  attached("Attached files:\\n- " + up("a.png") + "\\nand more text"), [brief("look" + list), brief(list), brief("plain")],
  attached("see\\n\\nAttached files:\\n- project/uploads/lead/20261210-120000-0a1b2c-r.txt"), attached(list + "\\n")[1].length]));
// many blank lines (a pasted log): linear, where a regex retried at each newline took seconds
const long = "x" + "\\n".repeat(200000) + "y", t0 = Date.now();
attached(long); attached(long + list);
console.log(JSON.stringify(Date.now() - t0 < 2000));
// a sent picture that fails to load, after a switch to another team: its chip still links to the team it was sent in
let team = "alpha", swapped;
const h = (tag, a, ...kids) => ({tag, a, kids, replaceWith: n => swapped = n}), fileUrl = f => team + f.path, viewImage = () => {};
const box = thumb({path: "/p.png", upload: true}); team = "beta"; box.kids[0].a.onerror();
console.log(JSON.stringify([swapped.a.class, swapped.a.href]));
"""
        out, fast, failed = map(json.loads, subprocess.run(["node", "-e", js], capture_output=True, text=True, check=True).stdout.splitlines())
        self.assertEqual((fast, failed), (True, ["fchip", "alpha/p.png"]))
        up = "/my home/uploads/lead/20261210-120000-0a1b2c-"
        self.assertEqual(out, [["look", [up + "é a.png", up + "b.txt"]], ["", [up + "é a.png", up + "b.txt"]],
                               ["see\n\nAttached files:\n- /u/a.png", []], [f"Attached files:\n- {up}a.png\nand more text", []],
                               ["look", "é a.png, b.txt", "plain"],
                               ["see\n\nAttached files:\n- project/uploads/lead/20261210-120000-0a1b2c-r.txt", []], 2])

    def test_page_needs_you(self):
        # needsOf() from app.js under node: the lead's "Needs you:" line for the folded summary
        import shutil
        if not shutil.which("node"):
            self.skipTest("node not installed")
        src = (ROOT / "app.js").read_text()
        js = src[src.index("const needsOf"):src.index("// ---------- plugins:")] + """
console.log(JSON.stringify([
  "idle\\n**Now:** x\\n**Needs you:** pick the layout.\\n**Open:** y", "working: z\\nNeeds you: plain", "idle\\n- Needs you: dash", "idle\\n- **Needs you**: both",
  "idle\\nNEEDS YOU: upper", "idle\\nneeds you: lower",
  "idle\\n**Needs you:** none", "idle\\nNeeds you: Nothing.", "idle\\nNeeds you: -", "idle\\nNeeds you:", "idle\\n**Needs you:**",
  "idle\\n**Now:** x", "", undefined, "idle\\nNeeds you nothing here", "idle\\nwe Needs you: mid-line", "idle\\n**Needs you:** a `b` **c**",
  ...["None.", "none right now (waiting for concept)", "none (optional: ...)", "nothing", "nothing for now", "—",
      "merge X", "nonexistent file fix", "nonetheless merge X", "nothingness review", "- merge X"].map(v => "Needs you: " + v)].map(needsOf)));
""" 
        out = json.loads(subprocess.run(["node", "-e", js], capture_output=True, text=True, check=True).stdout)
        self.assertEqual(out, ["pick the layout.", "plain", "dash", "both", "upper", "lower",
                               "", "", "", "", "", "", "", "", "", "", "a b c",
                               "", "", "", "", "", "",
                               "merge X", "nonexistent file fix", "nonetheless merge X", "nothingness review", "- merge X"])

    def test_page_plan(self):
        # a member's plan under node: the tree row's count, the line above the composer that opens to the list, and the Details section
        import shutil
        if not shutil.which("node"):
            self.skipTest("node not installed")
        src, app = page_text(), (ROOT / "app.js").read_text()
        cut = lambda a, b: src[src.index(a):src.index(b)]
        js = """
const find = (n, tag) => n.kids.filter(k => typeof k !== "string").reduce((hit, k) => hit || (k.tag === tag ? k : find(k, tag)), null);
const mk = tag => ({ tag, kids: [], attrs: {}, dataset: {}, scrollTop: 0, set textContent(v) { this.kids = [v]; },
  get children() { return this.kids; }, append(...k) { for (const e of k) { if (typeof e !== "string") e.offsetTop = 500 + 20 * this.kids.length; this.kids.push(e); } },
  setAttribute(k, v) { this.attrs[k] = v; }, addEventListener(t, f) { (this.on ||= {})[t] = f; }, replaceChildren(...k) { this.kids = k; }, contains: () => false, querySelector(s) { return find(this, s); } });
const document = { createElement: mk, activeElement: null }, window = mk("window");
let redraws = 0; const render = () => redraws++;
""" + app[app.index("function h("):app.index("// Image viewer")] + app[app.index("const spin"):app.index("const nameOf")] + """
const els = {}, $ = id => els[id] ||= mk("div"), store = {}, localStorage = { getItem: k => store[k] ?? null, setItem: (k, v) => store[k] = v };
let team = "t", current = "front", view = "team", tab = "chat", dock = false;
const docked = () => dock;
""" + cut("// The shown member's plan", "// Sandbox blocks:") + app[app.index("const unreadForYou"):app.index("\n", app.index("const unreadForYou")) + 1] + cut("const onChat", "// A team's rows under its name") + """
const needsOf = () => "", nBlocked = () => 0, unread = () => false, stalled = () => null, span = () => "13 min", ago = () => "", subs = () => "", permTag = () => null, modelLabel = () => "", shownModel = () => "", asOf = () => "", teamState = () => "", outTok = () => "", compacting = () => null;
const text = n => typeof n === "string" ? n : n.kids.map(text).join(" ");
const plan = [["completed", "<img src=x>"], ["completed", "two"], ["in_progress", "add the toggle"], ["pending", "four"], ["pending", "five"]].map(([status, text]) => ({ status, text }));
const row = o => memberRow({ id: "t", members: [] }, { name: "front", display: "front", state: "working", since: { ts: 1 }, ...o });
const note = o => text(row(o).kids.find(k => k.attrs.class === "n" || k.className === "n"));
const marks = box => find(box, "ol").kids.map(li => [li.className, li.kids[0].attrs["aria-label"], li.kids[1].kids[0]]);
const strip = $("plan"), side = $("insp-plan"), out = [note({ plan }), note({ plan: [] }), note({})];
drawPlan(plan); out.push([strip.hidden, side.hidden, text(strip), find(strip, "button").attrs["aria-expanded"]]);
const same = strip.kids[0]; drawPlan(plan); out.push(strip.kids[0] === same);  // a poll with nothing new keeps the nodes
find(strip, "button").onclick(); out.push([find(strip, "button").attrs["aria-expanded"], marks(strip), store["coteam.planopen"]]);
find(strip, "button").onclick(); out.push([find(strip, "ol"), store["coteam.planopen"]]);
find(strip, "button").onclick(); find(strip, "button").onclick();
const line = statuses => { drawPlan(statuses.map((status, i) => ({ status, text: "s" + i }))); const b = find(strip, "button"); return [text(b), b.kids[3]?.attrs["aria-label"] ?? null]; };
const steps = [line(["completed", "pending", "pending"]), line(["pending", "completed", "in_progress"]), line(["completed", "completed"])];
// the open list: it starts at the current step, then keeps its scroll for that member (0 too); another member starts at theirs
planOpen = true; drawPlan([]);
const at = (...statuses) => { drawPlan(statuses.map((status, i) => ({ status, text: "s" + i }))); return find(strip, "ol"); };
const D = "completed", P = "pending", W = "in_progress", tops = [at(D, D, P, P).scrollTop, at(D, D, D, P).scrollTop];
find(strip, "ol").scrollTop = 0; tops.push(at(D, D, D, W).scrollTop);
current = "back"; tops.push(at(D, P, W).scrollTop); current = "front"; tops.push(at(D, D).scrollTop);
const shown = strip.kids[0];  // the chat hidden: the same member's list is left alone
tab = "settings"; at(P); tops.push(strip.kids[0] === shown); tab = "chat"; view = "dash"; at(P); tops.push(strip.kids[0] === shown); view = "team";
strip.on.pointerdown(); const pressed = strip.kids[0]; at(D);  // a press on the line: the button stays until the release, then the chat redraws
const held = [strip.kids[0] === pressed]; window.on.pointerup(); window.on.pointerup(); await new Promise(r => setTimeout(r)); at(D);
held.push(redraws, strip.kids[0] === pressed); steps.push(held);
planOpen = false; steps.push(tops);
dock = true; drawPlan(plan); out.push([strip.hidden, side.hidden, text(side.kids[0]), marks(side).length]);
for (const none of [undefined, null, []]) { drawPlan(plan); drawPlan(none); out.push([strip.hidden, side.hidden, strip.kids.length + side.kids.length]); }
out.push(steps);
console.log(JSON.stringify(out));
"""
        out = json.loads(subprocess.run(["node", "--input-type=module", "-e", js], capture_output=True, text=True, check=True).stdout)
        current = out.pop()
        self.assertEqual(current.pop(-2), [True, 1, False])  # held while pressed, redrawn once after
        # the Details list is capped too, or scrolling it to the current step does nothing
        self.assertRegex((ROOT / "app.css").read_text(), r":is\(#plan, #insp-plan\) \.plan \{ max-height: [^;]+; overflow: auto;")
        self.assertEqual(current.pop(), [40, 40, 0, 40, 0, True, True])  # the open list's scrollTop; not rebuilt while hidden
        # The line's step: the one in progress, else the first not done (a Codex plan has none in progress)
        self.assertEqual(current, [["▸ Plan 1 of 3 done  s1", "not started"], ["▸ Plan 1 of 3 done  s2", "in progress"], ["▸ Plan 2 of 2 done", None]])
        self.assertIn("drawPlan(m?.plan);", src)  # /api/members' member, not the overview's
        self.assertEqual(out[:3], ["2/5 · 13 min", "13 min", "13 min"])
        self.assertEqual(out[3], [False, True, "▸ Plan 2 of 5 done  add the toggle", "false"])
        self.assertTrue(out[4])
        self.assertEqual(out[5], ["true", [["completed", "done", "<img src=x>"], ["completed", "done", "two"], ["in_progress", "in progress", "add the toggle"],
                                           ["pending", "not started", "four"], ["pending", "not started", "five"]], "1"])
        self.assertEqual(out[6], [None, "0"])
        self.assertEqual(out[7], [True, False, "Plan 2 of 5 done", 5])
        self.assertEqual(out[8:], [[True, True, 0]] * 3)


if __name__ == "__main__":
    unittest.main()
