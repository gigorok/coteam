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
        out = self.page(r"""
members = [{ name: "lead" }];
const show = n => n.localName === "a" ? `<${n.getAttribute("href")}|${n.textContent}>` : n.localName === "button" ? "@" + n.textContent : n.textContent ?? n;
return ["https://h/api is the endpoint, ask @lead", "'https://a.com/x'.", "[see https://a.com/x]", "*https://a.com*", "[w](https://en.wikipedia.org/wiki/Foo_(bar))",
  "[x](javascript:alert(1))", "(https://a.com/b)."].map(s => inline(s).map(show).join(""));""")
        self.assertEqual(out, ["<https://h/api|https://h/api> is the endpoint, ask @@lead", "'<https://a.com/x|https://a.com/x>'.", "[see <https://a.com/x|https://a.com/x>]",
                               "*<https://a.com|https://a.com>*", "<https://en.wikipedia.org/wiki/Foo_(bar)|w>", "[x](javascript:alert(1))", "(<https://a.com/b|https://a.com/b>)."])

    def test_page_draft_is_the_last_entry_until_the_full_answer_is_drawn(self):
        out = self.page("""
team = "t"; current = "rita"; members = [{ name: "rita" }, { name: "bob" }];
const log = $("log"), out = [], kinds = () => [...log.children].map(c => c.classList.contains("draft") ? "draft" : "answer").join(), answer = () => log.append(el("div", "entry msg"));
log.scrollHeight = 500; log.clientHeight = 100;
const scrolled = () => { const to = log.scrollTop; log.scrollTop = 0; return to; };
drawDraft({ text: "Hel", ts: "t" }); out.push(kinds(), scrolled());  // shown, and follows the bottom
const box = log.lastChild; drawDraft({ text: "Hel", ts: "t" }); out.push(log.lastChild === box && scrolled() === 0);  // same text: the same node, untouched (focus stays)
box.remove(); answer(); drawDraft({ text: "Hel", ts: "t" }); out.push(log.lastChild === box, kinds());  // loadLog drew an entry: the same node goes back last
drawDraft({ text: "Hello", ts: "t" }); out.push(log.lastChild !== box, kinds(), log.lastChild.textContent);  // new text: a new node, last
pin(false); out.push($("newmsg").textContent); scrolled(); answer(); drawDraft({ text: "Hello!", ts: "t" });
out.push(scrolled(), kinds(), $("newmsg").textContent);  // a reader who is up isn't scrolled, but "New messages" shows: the draft is below the view
log.lastChild.remove(); answer(); drawDraft(null); out.push(kinds(), draftBox);  // the response with the full answer has no draft: only the answer, no duplicate; a later answer revives nothing
drawDraft({ text: "x", ts: "t" }); current = "bob"; drawDraft({ text: "x", ts: "t" }); out.push(kinds(), log.lastChild.querySelector(".who").textContent, draftBox._who);  // another member's chat: its own node, never rita's
tab = "members"; drawDraft({ text: "x", ts: "t" }); out.push(kinds(), draftBox);  // not the chat tab
return out;""")
        self.assertEqual(out, ["draft", 500, True, True, "answer,draft", True, "answer,draft", "ritawriting…Hello", "↓", 0, "answer,answer,draft", "New messages ↓",
                               "answer,answer,answer", None, "answer,answer,answer,draft", "bob", "t/bob", "answer,answer,answer", None])

    def test_page_chat_a_send_that_fails_before_posting_still_says_sent(self):
        # files over 25 MB or one that can't be read: no `send` comes, so the plugins get `sent` with ok: false and the fields of any other (voice input stops the mic on it)
        out, emitted, posted = self.page("""
let posted = 0; const emitted = [], out = [];
plugEmit = (ev, info) => { if (ev === "sent") emitted.push([ev, info]); };
sendTo = async () => { posted++; }; loadLog = () => {}; loadMembers = () => {};
window.FileReader = class { readAsDataURL(f) { Promise.resolve().then(() => { if (f.bad) { this.error = new Error("unreadable"); this.onerror(); } else { this.result = "data:x,eA=="; this.onload(); } }); } };
team = "t"; current = "lead"; swapDraft("t/lead"); $("msg").value = "  hello ";
for (const file of [{ name: "big", size: 26 * 2 ** 20 }, { name: "a", size: 1, bad: true }, { name: "a", size: 1 }]) {
  pending = [file];
  try { await sendMessage(); out.push("ok"); } catch (e) { out.push(e.message); }
}
return [out, emitted, posted];""")
        info = {"by": "form", "team": "t", "member": "lead", "topic": "", "text": "hello", "ok": False}
        self.assertEqual(out, ["files are over 25 MB", "unreadable", "ok"])
        self.assertEqual(emitted, [["sent", {**info, "error": "files are over 25 MB"}], ["sent", {**info, "error": "unreadable"}]])  # the posted one is sendTo's business
        self.assertEqual(posted, 1)

    def test_page_plugin_tokens(self):
        out = self.page("""
team = "t"; current = "rita"; members = [{ name: "rita" }, { name: "lead" }]; loadLog = loadMembers = () => {};
const log = $("log"), rec = { id: "p", name: "P", state: "started", on: {}, nodes: [] }, co = plugApi(rec), out = {};
plug.run.set("p", rec);
const URL_ = "https://x.test/browse/AB-1";
const text = `AB-1, **AB-2** and \\x60AB-3\\x60 [AB-4](https://x.test/4) AB-5-x feature/AB-6 ${URL_} https://x.test/?k=AB-7\n- AB-8\n\n|h|\n|-|\n|AB-9|\n\\x60\\x60\\x60\nAB-10\n\\x60\\x60\\x60`;
const e = { ts: "2026-01-01T10:00:00+00:00", from: "lead", kind: "msg", text };
draw([e], log, "rita", "t", []);
const box = log.querySelector(".entry"), html = () => box.outerHTML, plain = html();
const words = () => [...log.querySelectorAll(".jk")].map(n => n.textContent), calls = [];
const spec = { pattern: /AB-\\d+|https:\\/\\/x\\.test\\/browse\\/AB-\\d+/, draw: w => el("i", "jk", w), under: w => { calls.push(w); return el("span", "", w.join()); } };
co.tokens(spec);  // drawn before the plugin set them
out.words = words(); out.under = calls.slice(); out.last = box.querySelector(":scope > .under").textContent;
const set = html();
log.replaceChildren(); draw([e], log, "rita", "t", []);
out.same = log.querySelector(".entry").outerHTML === set;  // drawn with them: the same
drawDraft({ text: "see AB-2", ts: "t" }); out.draft = [log.lastChild.querySelectorAll(".jk").length, !!log.lastChild.querySelector(".under"), calls.length];
draftBox.remove(); draftBox = null;
log.replaceChildren(); const b = (draw([e], log, "rita", "t", []), log.querySelector(".entry"));
co.tokens(); out.dropped = b.outerHTML === plain;
// two plugins at once; one throws; no g flag and an empty match do not hang
const other = { id: "q", name: "Q", state: "started", on: {}, nodes: [] }; plug.run.set("q", other);
co.tokens({ pattern: /x*/, draw: () => el("i", "jk", "never") });
plugApi(other).tokens({ pattern: /AB-8/y, draw: () => { throw new Error("boom"); } });
out.empty = [words(), rec.state, fake.error()];
co.tokens({ pattern: /AB-[18]/, draw: w => el("i", "jk", w) });
plugApi(other).tokens({ pattern: /AB-9/, draw: w => el("i", "jk", w), under: () => { throw new Error("under"); } });
out.two = words(); fake.error();
const many = Array.from({ length: 3000 }, (_, i) => `LONG-${i} LONG-${i % 5}`).join(" "), seen = [];
co.tokens({ pattern: /LONG-\\d+/, draw: w => el("i", "jk", w), under: w => (seen.push(new Set(w).size), el("i", "")) });
log.replaceChildren(); draw([{ ...e, text: many }], log, "rita", "t", []);
out.many = [log.querySelectorAll(".jk").length, [...seen]];
log.replaceChildren(); draw([{ ...e, text: "LONG-1 ".repeat(5000) }], log, "rita", "t", []);
out.repeats = log.querySelectorAll(".jk").length;
const one = el("i", "jk", "same");
co.tokens({ pattern: /TWO-\\d/, draw: () => one });
log.replaceChildren(); draw([{ ...e, text: "TWO-1 and TWO-2" }], log, "rita", "t", []);
out.twice = log.querySelector(".body").textContent;
// the chat the text belongs to: the log drawn for another than the open one, kept nodes on a set change, a status's notes
const ats = [];
co.tokens({ pattern: /AT-\\d/, draw: (w, at) => (ats.push(`${at.team}/${at.member}`), el("i", "jk", w)), under: (w, at) => (ats.push(`under ${at.team}/${at.member}`), el("i", "")) });
log.replaceChildren(); draw([{ ...e, text: "AT-1" }], log, "bo", "u", []);
team = "other"; current = "zed";
saved.set("k", { nodes: [...log.childNodes] }); log.replaceChildren(); co.tokens({ pattern: /AT-\\d/, draw: (w, at) => (ats.push(`again ${at.team}/${at.member}`), el("i", "jk", w)) });
saved.clear();
team = "t"; const s = el("div"); $("tab-chat").append(s);
co.tokens({ pattern: /AT-\\d/, draw: (w, at) => (ats.push(`status ${at.team}/${at.member}`), el("i", "jk", w)) });
isOpen.lead = true; drawStatus(s, { name: "lead", status: "working\\nAT-2" }, {}, "lead");
out.ats = ats;
log.replaceChildren(b);
plugClean(rec); plugClean(other); out.gone = b.outerHTML === plain;
try { co.tokens({ pattern: "AB", draw() {} }); } catch (x) { out.bad = x.message; }
return out;""")
        self.assertEqual(out["words"], ["AB-1", "AB-2", "https://x.test/browse/AB-1", "AB-8", "AB-9"])
        self.assertEqual(out["under"], [out["words"]])
        self.assertEqual(out["last"], ",".join(out["words"]))
        self.assertTrue(out["same"])
        self.assertEqual(out["draft"], [1, False, 2])
        self.assertTrue(out["dropped"])
        self.assertEqual(out["empty"][0], [])
        self.assertIn("boom", out["empty"][2])
        self.assertEqual(out["two"], ["AB-1", "AB-8", "AB-9"])
        # 60 different words; the repeats of the first five stay tokens all along
        self.assertEqual(out["many"], [60 + 150, [60]])  # 300 matches, 150 pairs: the first 60 new words, and every repeat
        self.assertEqual(out["repeats"], 300)
        self.assertEqual(out["twice"], "same and TWO-2")
        self.assertEqual(out["ats"], ["u/bo", "under u/bo", "again u/bo", "status t/lead"])
        self.assertTrue(out["gone"])
        self.assertIn("RegExp", out["bad"])

    def test_page_chat_composer_draft_stays_with_its_member(self):
        out, sent, into = self.page("""
let release; const sent = [], into = [], out = [];
fake.answer = (url, body) => {
  if (url !== "/api/say") return new Promise(() => {});
  into.push(body.topic ?? null); sent.push([body.team, body.name, body.text, body.files.map(f => f.name)]);
  return new Promise(ok => release = () => ok({}));
};
loadLog = () => {}; loadMembers = () => {};
window.FileReader = class { readAsDataURL() { Promise.resolve().then(() => { this.result = "data:x,eA=="; this.onload(); }); } };
members = [{ name: "a" }, { name: "b", topics: [{ id: "0c0ffee0", name: "Deploy" }] }];
const go = (t, n) => { swapDraft(n && `${t}/${n}`); team = t; current = n; };
const show = () => [$("msg").value, pending.map(f => f.name)], type = text => { $("msg").value = text; };
const send = async (meanwhile = () => {}) => { const p = sendMessage(); meanwhile(); await fake.settle(); release(); await p; };
go("t", "a"); type("for a"); pending.push({ name: "f", size: 1 });
go("t", "b"); out.push(show()); type("for b");
go("u", "a"); out.push(show());  // the same name in another team
go("t", "a"); out.push(show());
await send(() => go("t", "b"));  // switched while the files are being read
out.push(show()); go("t", "a"); out.push(show()); go("t", "b"); out.push(show());
await send();
go("t", "a"); go("t", "b"); out.push(show());
// a topic filter is not another draft: the box keeps its text, what it sends carries the filter's label, and the view stays
const opened = []; openChat = (n, id) => { opened.push([n, id]); topic = id; };
type("plain"); topic = "0badcafe"; out.push(show()); type("in the topic");
await send();
out.push(show(), opened.splice(0), topic);
// a reply goes into its entry's topic (a command quotes nothing, so gets the filter's), a closed topic's label too
replyTo = { who: "lead", text: "q", topic: "0c0ffee0" };
for (const text of ["yes", "/compact", "here"]) { type(text); await send(); }
members[1].topics[0].closed = "x"; replyTo = { who: "lead", text: "q", topic: "0c0ffee0" }; type("late"); await send();
return [out, sent.slice(0, 3), into];""")
        self.assertEqual(out, [["", []], ["", []], ["for a", ["f"]], ["for b", []], ["", []], ["for b", []], ["", []], ["plain", []], ["", []], [], "0badcafe"])
        self.assertEqual(sent, [["t", "a", "for a", ["f"]], ["t", "b", "for b", []], ["t", "b", "in the topic", []]])
        self.assertEqual(into, [None, None, "0badcafe", "0c0ffee0", "0badcafe", "0badcafe", "0c0ffee0"])  # the last: a reply into a closed label is labelled
        src = page_text()
        self.assertIn("setReply(sentName(e.from), e.text, e.topic)", src)
        self.assertIn("stash(); swapDraft(null); team = t;", src)
        self.assertIn("stash(); swapDraft(name && chatKey(team, name)); current = name;", src)  # the draft is the chat's, whichever filter is open

    def test_page_chat_filter_keeps_a_reply_and_a_send_stays_in_the_filter(self):
        out = self.page("""
const out = [], banner = () => $("replyto").children?.[0]?.textContent ?? "";
loadLog = () => {}; loadMembers = () => {}; arm = () => true; render = () => {}; drawRail = () => {};
team = "t"; members = [{ name: "a", topics: [{ id: "0c0ffee0", name: "Design" }, { id: "0badcafe", name: "Old", closed: "x" }] }, { name: "b" }];
current = "a";
setReply("a", "q", "0c0ffee0"); out.push(banner());
openChat("a", "0c0ffee0"); out.push(!!replyTo, replyTo?.topic);  // a tab click is a filter: the Reply being written stays, with its label
openChat("a", ""); out.push(!!replyTo);
openChat("b", ""); out.push(replyTo);  // another chat drops it
// a closed topic's entry: its label too
current = "a"; setReply("a", "q", "0badcafe"); out.push(banner());
// sent from a filter: the view stays, the message carries the filter's label
setReply(); current = "a"; openChat("a", ""); stash(); openChat("a", "0c0ffee0"); $("msg").value = "hello";
const says = []; fake.answer = (u, b) => (says.push(b?.topic), {}); await sendMessage(); out.push(topic, says);
return out;""")
        self.assertEqual(out[0], "Replying to a in Design: q")
        self.assertEqual(out[1:4], [True, "0c0ffee0", True])
        self.assertEqual(out[4], None)
        self.assertEqual(out[5], "Replying to a in Old: q")
        self.assertEqual(out[6:], ["0c0ffee0", ["0c0ffee0"]])

    def test_page_chat_send_and_fire_leave_newer_drafts_and_other_chats_alone(self):
        out = self.page("""
let release; const calls = [], out = [];
fake.answer = url => url.startsWith("/api/members") ? [{ name: "ann", cli: "claude" }] : (calls.push(url), new Promise(ok => release = () => ok({})));
arm = () => true; loadLog = () => {}; loadMembers = async () => {}; loadOverview = () => {};
window.FileReader = class { readAsDataURL() { Promise.resolve().then(() => { this.result = "data:x,eA=="; this.onload(); }); } };
const go = (t, n) => { swapDraft(n && `${t}/${n}`); team = t; current = n; logKey = n && `${t}/${n}`; };
const show = () => [$("msg").value, pending.map(f => f.name)], file = name => ({ name, size: 1 }), type = text => { $("msg").value = text; };
const during = async (start, meanwhile) => { const p = start(); await fake.settle(); meanwhile(); release(); await p; };
// a follow-up typed after switching away and back, then left behind before the send completes
go("t", "ann"); type("first"); pending.push(file("a"));
await during(sendMessage, () => { go("t", "bob"); go("t", "ann"); type("follow-up"); pending.push(file("b")); go("t", "bob"); });
go("t", "ann"); out.push(show());
// the same, still in the box when it completes
await during(sendMessage, () => { go("t", "bob"); go("t", "ann"); type("again"); pending.push(file("c")); });
out.push(show());
// an archived team's drafts go, in the box and stored; other teams keep theirs
go("tt", "lead"); type("kept"); go("t", "bob"); type("bob"); go("t", "lead"); type("old lead");
dropTeamDrafts("t"); out.push(show()); go("t", "bob"); out.push(show()); go("tt", "lead"); out.push(show());
// a late Fire answer: another team's member of that name is on screen
go("t", "ann"); type("bye"); saved.set("t/ann", 1); saved.set("u/ann", 2);
await during($("fire").onclick, () => { go("u", "ann"); type("hi"); });
out.push([team, current, logKey, [...saved.keys()], ...show()]); go("t", "ann"); out.push(show());
await during($("fire").onclick, () => {});
out.push([current, logKey]);
// a message sent while a model or effort save is pending goes after it, so it can't run with the old settings
go("t", "ann"); calls.length = 0; saveRun("model", "ann", "opus", "t", "claude"); type("after the pick");
const p = sendMessage(); await fake.settle(); out.push([...calls]);
release(); await fake.settle(); release(); await p; out.push([...calls, $("msg").value]);
return out;""")
        self.assertEqual(out.pop(), ["/api/model", "/api/say", ""])
        self.assertEqual(out.pop(), ["/api/model"])
        self.assertEqual(out, [["follow-up", ["b"]], ["again", ["c"]], ["", []], ["", []], ["kept", []],
                               ["u", "ann", "u/ann", ["u/ann"], "hi", []], ["", []], [None, None]])
        self.assertIn("if (t.archived) dropTeamDrafts(t.id);", page_text())

    def test_page_stale_working_headline(self):
        out = self.page("""
const ts = new Date(Date.now() - 2 * 3600e3).toISOString();
return [["working: x", "idle", ts], ["Working: x", "failed", ts], ["working: x", "idle", null],
  ["working: x", "working", ts], ["working: x", "queued", ts], ["done: x", "idle", ts], ["", "idle", ts]].map(a => asOf(...a));""")
        self.assertEqual(out, [" · as of 2 h ago", " · as of 2 h ago", "", None, None, None, None])

    def test_page_lead_working_headline_is_fresh_while_anyone_works(self):
        out = self.page("""
team = "t";
const out = [], box = el("div"), lead = { name: "lead", status: "working: x", status_ts: new Date(Date.now() - 180e3).toISOString() };
const age = () => { drawStatus(box, lead, { state: "idle" }, "lead"); return box.querySelector(".age")?.textContent ?? null; };
for (const other of [{ busy: true }, { queued: 1 }, { busy: false, queued: 0 }]) { members = [lead, other]; out.push(age()); }
members = [lead, { busy: false }]; over = { teams: [{ id: "t", members: [{ name: "rita", state: "working" }] }] };  // the overview saw the start first
out.push(age());
return [...out, teamState("lead", "idle", [{ state: "working" }]), teamState("lead", "idle", [{ state: "done" }]), teamState("qa", "idle", [{ busy: true }])];""")
        self.assertEqual(out, [None, None, " · as of 3 min ago", None, "working", "idle", "idle"])

    def test_page_status_notes_label_lines_become_rows(self):
        rows, all_notes, same, table, chat = self.page("""
const notes = ["**Now:** nothing", "- **Item:** x", "**Needs you:** none.", "**Needs you:** merge x", "**`PATH`:** y",
  "```", "**In:** code", "```", "**one two three four:** long", "**Open:**"].join("\\n");
const table = ["a | b", "--- | ---", "**Build:** package | ok", "plain | row"].join("\\n");
const html = nodes => nodes.map(n => n.outerHTML ?? n).join("");
return [md(notes, true).filter(r => r.className?.startsWith("kv")).map(r => [r.className, ...[...r.children].map(k => k.innerHTML)]),
  html(md(notes, true)), html(md(table, true)) === html(md(table)), html(md(table, true)), html(md(notes)).includes('"kv')];""")
        self.assertEqual(rows, [["kv", "Now", "nothing"], ["kv", "Needs you", "none."], ["kv kvyou", "Needs you", "merge x"],
                                ["kv", "<code>PATH</code>", "y"]])
        self.assertIn("<code>**In:** code</code>", all_notes)
        self.assertTrue(same)  # a pipe-less table's bold-label row stays in the table
        self.assertIn("<b>Build:</b> package</td>", table)
        self.assertFalse(chat)  # chat messages get no rows

    def test_page_status_notes_plain_lines(self):
        labels = ["Needs you: OK to push", "!13656 (target master): pushed", "DAPI-13739: MR", "Go-live list (before debit_enabled): a, b",
                  "!13795 DAPI-13753: closed", "Needs you: none",
                  "Needs you : approve", "Needs you:\tapprove", "Needs you:approve"]
        plain = ["Tax-rules conflicts on hold; #34 pending.", "The pipeline is green except one job: lint", "Done. Next: review", "http://x.test/a: down",
                 "see http://x.test: down", "#49: shots", "> Note: x", "| Note: x", "1) Note: x", "(see note: x) later", "Run `a: b` now", "Open:", "A" * 33 + ": x",
                 "Go (" + "x" * 48 + "): y",
                 "[Build: logs](https://example.test/jobs)"]
        rows, chat, blocks = self.page(f"""
const text = {json.dumps(chr(10).join(labels + [""] + plain))};
return [md(text, true).map(r => [r.className, r.className === "ln" ? r.textContent : r.firstChild.textContent]), md(text).map(n => n.textContent ?? n).join(""), md(text).filter(n => n.localName && !["code", "a"].includes(n.localName)).length];""")
        shown = lambda s: re.sub(r"`|\[(.*)\]\(.*\)", r"\1", s)  # noqa: E731  (what the reader sees of `code` and a link)
        self.assertEqual(rows, [["kv kvyou" if x.startswith("Needs") and not x.endswith("none") else "kv", "Needs you" if x.startswith("Needs") else x.split(": ")[0]] for x in labels]
                         + [["ln", shown(x)] for x in plain])
        self.assertEqual((chat, blocks), ("\n".join(labels + [""] + [shown(x) for x in plain]), 0))  # chat messages stay one run of text

    def test_page_status_panel_is_not_rebuilt_when_the_stale_age_ticks(self):
        out = self.page("""
team = "t"; isOpen.member = true;
const box = el("div"), out = [], min = n => new Date(Date.now() - n * 60e3).toISOString();
let line;
for (const [state, ts] of [["idle", null], ["idle", min(2)], ["idle", min(4)], ["working", min(4)]]) {
  drawStatus(box, { status: "working: x", status_ts: ts }, { state }, "member");
  out.push([box.firstChild === line, box.querySelector(".age")?.textContent ?? null]); line = box.firstChild;
}
return out;""")
        self.assertEqual(out, [[False, ""], [True, " · as of 2 min ago"], [True, " · as of 4 min ago"], [False, None]])

    def test_page_member_status_panel_gets_no_live_line_on_the_lead_tab(self):
        page = page_text()  # a live line alone would unhide an empty panel
        self.assertIn('drawStatus($("status"), other, other && state(other.name), "member")', page)
        self.assertIn('const other = m?.name === "lead" ? null : m;', page)

    def test_page_ctx_shows_the_compaction_limit(self):
        page = page_text()  # the composer's ring; "ctx 48k of 200k" in its tooltip
        self.assertIn("`ctx ${tok(c.tokens)} of ${tok(cut)}: ", page)
        self.assertNotIn("c.tokens / c.window", page)

    def test_page_a_fired_members_mention_is_plain_text_in_a_live_team_only(self):
        import shutil
        if not shutil.which("node"):
            self.skipTest("node not installed")
        page = page_text()
        js = """const h = (tag, p, ...k) => ({ tag, text: k.join("") }), teams = { live: {}, old: { archived: 1 } }, teamOf = id => teams[id], team = "live", members = [];
""" + page[page.index("const listedIn ="):page.index("\n", page.index("const listedIn ="))] + "\n" + page[page.index("const mention = "):page.index("function link(")] + """
const list = [{ name: "ann", state: "idle" }, { name: "rita", state: "fired" }], show = (id) => mentions("hi @ann and @rita", list, id).map(x => typeof x === "string" ? x : x.tag);
console.log(JSON.stringify([show(), show("old")]));"""
        out = json.loads(subprocess.run(["node", "-e", js], capture_output=True, text=True, check=True).stdout)
        self.assertEqual(out[0], ["hi ", "button", " and ", "@rita", ""])  # rita: plain text
        self.assertEqual(out[1], ["hi ", "button", " and ", "button", ""])  # an archived team: everyone is fired and still linked

    def test_page_turns_member_names_into_mention_chips(self):
        page = page_text()
        fn = page[page.index("const mention = "):page.index("function inline")]
        self.assertIn("list.find(x => x.name === t.slice(1) && listedIn(x, id || team))", fn)  # only real, listed members
        self.assertIn("(?<=\\W)", fn)  # word start only: a@qa.com stays text
        self.assertIn('class: "mention"', fn)
        self.assertIn("mention(m.name, t, id)", fn)
        self.assertIn('onclick: () => { location.hash = `#/teams/${t || team}/chat/${name}`; }', fn)  # a link, from Activity too
        journal = page[page.index("function drawJournal"):]
        self.assertIn("[mention(by.name, own ? by.display : text.slice(0, len), j.t.id), chips(text.slice(len))] : chips(text)", journal)  # Activity lines use the same chips
        self.assertIn("named ? named.test(l) : journalLine(l, j.members).by?.name === who", journal)  # by author, unless "mentioning" is picked
        self.assertNotIn("innerHTML", fn)
        self.assertIn("mentions(p)", page[page.index("function inline"):page.index("// Copy:")])  # code spans are split out first
        self.assertTrue((ROOT / "lead.md").read_text().count("@name (e.g. @qa)"))

    def test_page_report_card(self):
        out = self.page(r"""
team = "t"; view = "team"; members = [{ name: "rita" }];
const up = "/x/uploads/front/20260101-120000-abcdef-b.png";
const full = `Branch: \`coteam/front-x\`\nCommit: 4d86ae5f00\nTests: Ran 321 tests in 20s OK (skipped=1)\nScreenshots: /tmp/a.png, ${up}, /tmp/run.log\nNot checked: WebKit\n\nWhat changed:\n- a card`;
const report = reportOf(full), none = [
  "Done.\nBranch: x", "Tests: 3 passed\n\nmore", "Commit: message wording fixed", "Branch: new parser for reports", " Branch: x", "branch: x", "Branch:", "Not checked: x\n"].map(reportOf);
const card = reportCard(report, new Date().toISOString()), all = (n, sel) => [...n.querySelectorAll(sel)];
const chips = all(card, ".rc-chip").map(c => [c.localName, c.textContent]), shots = () => card.querySelector(".rc-shots").children, tags = [...shots()].map(k => k.localName);
all(shots()[1], "img")[0].onerror();  // another team's upload: the picture is a 404
let files = [{ path: "/tmp/run.log", exists: true }, { path: "/tmp/a.png", exists: false }];
fake.answer = () => files;
const waits = () => thumbWait.map(w => w.path), wait = [waits()];
await showThumbs(); wait.push(waits());
const early = shots()[0].localName;
files[1].exists = true;
await showThumbs(); wait.push(waits());
const prose = s => { const c = reportCard({ Branch: "x", Tests: s }, "").querySelector(".prose"); return [c.title === s, [...c.lastChild.childNodes].map(k => k.localName ? [k.localName, k.textContent] : k.textContent)]; };
// as the log draws it: agents' words only
const log = el("div"), say = (from, kind) => { draw([{ ts: "2026-01-01T00:00:00Z", from, kind, text: full }], log, "rita", "t", []); return !!log.lastChild.querySelector(".rc"); };
return { report, none, chips, tags, wait, early, late: [shots()[0].localName, shots()[0].title], log: shots()[2].localName, gone: [shots()[1].localName, shots()[1].className, shots()[1].textContent],
  nc: card.querySelector(".rc-nc").textContent, crlf: reportOf("Branch: x\r\nCommit: 4d86ae5\r\n\r\ndone"), drawn: [say("rita", "msg"), say("qa", "reply"), say("you", "msg"), say("coteam", "msg"), say("rita", "result")],
  prose: ["`./check.sh` green", "./tools/check.sh green, build `proto/build/obby-yard-slice-long-name.rbxl` ok", "x".repeat(59) + "` tail", "x".repeat(59) + "`tail`", "x".repeat(55) + "`code`", "one ` stray", "ask @rita, see [log](https://a.com/x)"].map(prose),
  tests: ["Ran 5 tests in 1s\n OK", "Ran 214 tests FAILED (failures=1, errors=1, skipped=2, expected failures=3)", "2 failed, 212 passed", "212 passed / 0 failed, 1 skipped", "12 passed, 1 error", "Ran 5 tests in 1s OK (expected failures=2)"].map(testResult),
  unsure: ["all green", "212/214 passed", "2 of 214 failed", "1,214 passed", "3 passed and 4 passed", "Ran 3 tests OK; lint: 1 failed", "Ran 3 tests OK, Ran 4 tests FAILED (failures=1)", "Ran 3 tests FAILED", "5 passed, FAIL",
    "5 passed, 1 failure", "5 passed, 2 of 7 failed", "Ran 3 tests OK; 1 failure in lint", "5 passed, 1 timed out"].map(testResult) };""")
        up = "/x/uploads/front/20260101-120000-abcdef-b.png"
        self.assertEqual(out["report"], {"Branch": "coteam/front-x", "Commit": "4d86ae5f00", "Tests": "Ran 321 tests in 20s OK (skipped=1)", "Not checked": "WebKit",
                                         "Screenshots": f"/tmp/a.png, {up}, /tmp/run.log", "rest": "What changed:\n- a card"})
        self.assertEqual(out["none"], [None] * 8)  # anything else stays plain text
        self.assertEqual(out["chips"], [["span", "coteam/front-x"], ["button", "4d86ae5"], ["span", "320 passed1 skipped"], ["span", "/tmp/a.png"], ["span", "/tmp/run.log"]])
        self.assertEqual(out["tags"], ["span", "a", "span"])  # an upload is a thumbnail at once
        self.assertEqual(out["wait"], [["/tmp/a.png"], ["/tmp/a.png"], []])  # looked for until it is there, then no more; a .log never
        self.assertEqual(out["gone"], ["span", "rc-chip path", up])  # not a dead link
        self.assertEqual(out["crlf"], {"Branch": "x", "Commit": "4d86ae5", "rest": "done"})
        self.assertEqual((out["early"], out["late"], out["log"]), ("span", ["a", "/tmp/a.png"], "span"))  # a team file once the list has it; a .log is never a picture
        self.assertEqual(out["nc"], "Not checked: WebKit")
        self.assertEqual(out["drawn"], [True, True, False, False, False])  # not yours, coteam's or a tool's
        self.assertEqual(out["tests"], [{"ok": "5 passed", "skipped": 0}, {"bad": "2 of 214 failed", "skipped": 2}, {"bad": "2 of 214 failed", "skipped": 0},
                                        {"ok": "212 passed", "skipped": 1}, {"bad": "1 of 13 failed", "skipped": 0}, {"ok": "3 passed", "skipped": 0}])
        self.assertEqual(out["unsure"], [None] * 13)  # never a green badge on a guess
        self.assertEqual(out["prose"], [[True, [["code", "./check.sh"], " green"]],  # words it can't read: text, with `code` as code
                                        [True, ["./tools/check.sh green, build ", ["code", "proto/build/obby-yard-slice-l"], "…"]],  # the cut closes its code span
                                        [True, ["x" * 59 + "`", "…"]],  # a stray one, with none past the cut, stays
                                        [True, ["x" * 59, "…"]], [True, ["x" * 55, ["code", "code"], "…"]], [True, ["one ` stray"]],
                                        [True, ["ask @rita, see ", "log"]]])  # no chips or links in a badge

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
        out = self.page("""
const log = $("log"), box = el("div", "entry"), out = [];
log.append(box); box.offsetTop = 100; Object.assign(log, { scrollHeight: 400, clientHeight: 500 });
showEntry(box); out.push(pinned);  // fits: the message is in view at the bottom
log.scrollHeight = 1500; Object.defineProperty(log, "scrollTop", { get: () => 94, set() {} });
showEntry(box); out.push(pinned);  // a taller log, jumped to the middle
return out;""")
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
const team = "a", teamOf = () => ov, members = [], isAssistant = () => false;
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
// the team's facts: a line in the team's header, labelled rows in the panel
const facts = { kids: [], replaceChildren(...k) { this.kids = k; this.textContent = k.map(text).join(" "); } }, $ = () => facts;
let dock = false; const ASSISTANT = "assistant", docked = () => dock, todayText = () => "Today 5k";
""" + fn("drawFacts") + r"""
ov = { repo: "/x/web", base: "origin/main", allow_domains: ["a", "b"], members: [1, 2], last: "t" };
drawFacts(); out.line = [facts.kids.map(text), facts.title === facts.textContent];
dock = true; drawFacts();
const dl = facts.kids[0]; out.panel = [dl.tag, dl.kids.map(text), facts.title];
ov = { ...ov, repo: null, base: null, allow_domains: null }; drawFacts(); out.bare = facts.kids[0].kids.map(text);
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
        self.assertEqual(out["line"], [["sandbox on", "web @ origin/main", "2 members", "Today 5k", "active 4 min ago"], True])
        self.assertEqual(out["panel"], ["dl", ["Repo", "web @ origin/main", "Sandbox", "on, 2 domains allowed", "Members", "2", "Usage", "Today 5k"], ""])
        self.assertEqual(out["bare"], ["Repo", "none", "Sandbox", "off", "Members", "2", "Usage", "Today 5k"])
        self.assertEqual(out["pin"], ["doc by @back at https://z.io. c", ["b", "code"]])

    def test_page_inspector_moves_the_status_pins_and_facts_beside_the_chat_and_back(self):
        out = self.page("""
const calls = { render: 0, fit: 0 }; render = () => calls.render++; fit = () => calls.fit++; drawFacts = () => {}; effortChoices = () => ({ dflt: "high" });
// the chat of an open team, its gear beside the chat's head as route() leaves it; what a poll would show is shown
for (const id of ["v-team", "lead-status", "bg", "status"]) $(id).hidden = false;
$("inspbtn").before($("t-actions"));
const tname = $("t-name").parentNode, conv = $("tab-chat").querySelector(".conv");
const MOVE = ["conv", "insp", "conv-head", "lead-status", "bg", "status", "logbox", "pins", "log", "insp-member", "insp-team", "t-name", "t-facts"];
const kids = n => [...n.children].map(c => c.id || c.className).filter(x => MOVE.includes(x)).join(" ");
const where = () => [kids($("tab-chat")), kids(conv), kids($("logbox")), kids($("insp")), kids($("insp-team")), kids(tname)];
const state = () => [docked(), $("insp").hidden, $("pins").hidden, $("pinbtn").hidden, $("inspbtn").hidden, $("inspbtn").getAttribute("aria-expanded")];
const out = { open: isOpen.lead }, TS = "2026-12-14T10:00:00+00:00";
pins = [{ key: "k", who: "you", ts: TS, text: "x" }];
const home = where();
drawInsp(); out.docked = [where(), state()];
out.stamp = $("pins").querySelector(".meta").title === stamp(TS);
drawInsp(); out.same = calls.render;
$("inspbtn").onclick(); out.folded = [String(where()) === String(home), state(), localStorage.getItem("coteam.insp"), calls.fit];
$("inspbtn").onclick(); out.again = [docked(), localStorage.getItem("coteam.insp")];
// a window resize docks and folds the panel: the composer is measured again, and focus stays on what moved
const toggle = $("lead-status").appendChild(el("button", "toggle"));
const at = () => document.activeElement.id || document.activeElement.className.split(" ")[0];
const listen = () => dispatchEvent(new Event("resize"));
const resize = (small, on) => { on.focus(); const fits = calls.fit; innerWidth = small ? 900 : 1100; listen(); return [at(), calls.fit - fits]; };
out.moved = [resize(true, toggle), resize(false, toggle), resize(true, $("insp-set")), resize(false, $("t-gear"))]; innerWidth = 1100; listen();
const pinned = () => [...$("pins").querySelectorAll("li")], focused = () => [pinned().findIndex(li => li.contains(document.activeElement)), document.activeElement.className.split(" ")[0] || document.activeElement.id];
out.folds = resize(true, pinned()[0].querySelector(".small"))[0] === "pinbtn"; innerWidth = 1100; listen();
// Unpin goes on to the next pin, else the previous one, else the composer
const pin = key => ({ key, who: "you", ts: TS, text: key }), unpin = (i, cls = ".small") => { pinned()[i].querySelector(cls).focus(); pins = pins.filter((_, j) => j !== i); drawPins(); return focused(); };
pins = ["a", "b", "c"].map(pin); drawPins(); out.unpin = [unpin(0), unpin(1), unpin(0, ".jump")];
tab = "settings"; drawInsp(); out.settings = [String(where()) === String(home), $("inspbtn").getAttribute("aria-expanded")];
tab = "chat"; innerWidth = 900; listen(); out.narrow = [docked(), $("inspbtn").hidden];
innerWidth = 1100; textSize.ui = 16; drawInsp(); out.zoomed = [docked(), $("inspbtn").hidden];
innerWidth = 1280; drawInsp(); out.zoomed.push(docked()); textSize.ui = 13;
// the spend link moves back to the team's header with the facts; where that header is hidden, the gear takes the focus
const spend = $("t-facts").appendChild(h("a", { id: "t-spend" }));
out.spend = [false, true].map(gone => { innerWidth = 1100; listen(); spend.focus(); $("t-head").hidden = gone; innerWidth = 900; listen(); return document.activeElement.id; });
$("t-head").hidden = false; innerWidth = 1100; listen();
const about = $("insp-member"), m = { cli: "claude", model: "opus", effort: null, context: { tokens: 1000, limit: 10000 }, workdir: "/w/qa", repo: "/r", branch: "b", groups: [] };
const o = { model_set: "opus" }, rows = () => [...about.lastElementChild.children];
drawAbout(m, o, "2 turns"); out.about = rows().map(r => r.textContent);
const model = rows()[1], words = model.firstChild;
drawAbout(m, o, "3 turns"); out.kept = [rows()[1] === model, model.firstChild === words, rows().at(-1).textContent];
drawAbout(null, null, ""); out.none = [about.hidden, rows().length];
return out;""")
        self.assertEqual((out["open"], out["stamp"]), (False, True))  # folded above the chat; a pin's full date on hover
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
                                        "Folder", "worktree", "Branch", "b", "Tokens", "2 turns"])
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
const filterLabel = () => undefined, isAssistant = () => false, teamOf = () => ({ members: [row, { ...row, name: "lead" }] }), m = (id, alias, name) => ({ id, alias, name }), modelList = { cli: { claude: { models: [m("claude-opus-5-5", "opus", "Opus 5.5"), m("claude-sonnet-5-5", "sonnet", "Sonnet 5.5")], default: null } } }, effortList = { claude: ["low", "medium", "high"] };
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
        # loadLog/older/draw in the whole page (LOG_PAGE): the first load is the last 200 lines, Show older puts the
        # 200 before them above (in order, the message the reader had stays at the same height), the button goes at line 0, a poll appends
        src = page_text()
        out = self.page(LOG_PAGE + r"""
const entry = i => ({ ts: "t" + i, from: i % 3 === 0 ? "you" : "lead", kind: i % 3 === 1 ? "tool" : "msg", text: (i % 3 === 0 ? "q" : "r") + i });
const label = b => b.cls.includes("older") ? "BTN" : b.cls.includes("tools") ? "tools" : b.kids[b.kids.length - 2];  // the entry's text, before its thumbs box
const shown = () => boxes().map(label);
const msgs = () => shown().filter(x => /^[qr]\d+$/.test(x)).map(x => +x.slice(1));
const reset = n => { log.replaceChildren(); seen = {}; since = null; next = 0; oldest = 0; lastIn = null; pinned = true; LOG = Array.from({ length: n }, (_, i) => entry(i)); };
const out = {};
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
  reset(450); await loadLog(); calls = 0; await jumpPin({ key: pinKey(entry(99)) });  // a pin older than the window: one page back finds it
  out.pinFound = [calls, pinGone, oldest, !![...log.children].find(b => b._key === pinKey(entry(99)))];
  reset(450); await loadLog(); calls = 0; await Promise.all([older(), older()]);  // a second Show older shares the request in flight
  out.shared = [calls, oldest];
  reset(450); await loadLog(); const o = older(); pinGone = ""; await jumpPin({ key: pinKey(entry(99)) }); await o;  // a pin jump waits for a pending page, no "no longer in the chat"
  out.pinPending = [pinGone, oldest];
  reset(450); await loadLog(); pinGone = "x"; const j = jumpPin({ key: pinKey(entry(9)) }); current = "other"; await j; current = "lead";  // left mid-jump: pins untouched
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
  await older(); out.beyondOlder = [lines().length, boxes()[boxes().findIndex(b => b.cls === "unread-line") + 1].kids[1]._e.ts];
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
  // a filter open, Settings, then ← Chat: the chat is whole again
  await fresh(); await go("#/teams/t/chat/lead"); openChat("lead", "0c0ffee0"); await wait(); const was_ = topic; await go("#/teams/t/settings"); const stays = topic; await go("#/teams/t/chat/lead"); out.backWhole = [was_, stays, topic];
  await fresh(); await go("#/teams/t/chat/qa"); say("lead", ...Array.from({ length: 30 }, (_, i) => "t4" + (10 + i)));
  await go("#/teams/t/chat/lead"); out.cachedMore = [lines()[0], lines().length];  // one unread drawn, more to fetch: the divider stays in view
  await fresh(); await go("#/teams/t/chat/qa"); await go("#/teams/t/settings/lead"); out.notShown = seen["t/lead"];  // picked, but Settings shows
  await fresh(); await go("#/teams/t/chat"); pinned = false; log.scrollTop = lastTop = 0; say("lead", ...Array.from({ length: 30 }, (_, i) => "t5" + (10 + i))); await loadLog();
  out.scrolledUp = [log.scrollTop, lines().map(l => l[0])];  // scrolled up after the return: the next poll leaves the reader there
  // reopened on a divider with a screenful below it, then New messages ↓ while the load is pending: the reader stays at the bottom
  await fresh(); say("lead", ...Array.from({ length: 30 }, (_, i) => "t4" + (10 + i))); tab = "chat"; els["tab-chat"].hidden = true; await loadLog(); await go("#/teams/t/chat/qa");
  say("lead", "t5"); location.hash = "#/teams/t/chat/lead"; route(); const atLine = [lines()[0][1], pinned]; toBottom(); await wait();
  out.jumped = [...atLine, pinned, log.scrollTop === log.scrollHeight - 500, lines().length];
  LOGS = {}; members.find(m => m.name === "lead").display = "Assistant"; reset(3); await loadLog();  // Reply names the sender as the log does
  out.replyTo = boxes().map(b => b.querySelector(".reply-btn")?.props["aria-label"]).filter(Boolean);
  // the assistant's hint (app.css shows it on #log[data-nomsg]): [while loading, loaded]
  const hinted = async open => { open(); const before = log.hasAttribute("data-nomsg"); await wait(); return [before, log.hasAttribute("data-nomsg")]; };
  saved.clear(); current = logKey = null; next = 0; log.replaceChildren();
  LOGS = { lead: [{ ts: "t1", from: "coteam", kind: "event", text: "hired by you" }], qa: [] };
  out.hint = [await hinted(() => select("lead"))];  // only the hire event
  LOGS.lead.push({ ts: "t2", from: "you", kind: "msg", text: "q" }); await loadLog(); out.hint.push(log.hasAttribute("data-nomsg"));  // the first message
  out.hint.push(await hinted(() => select("qa")), await hinted(() => select("lead")));  // an empty log; back to the one with a message
  // topics: a tab has its own log (?topic=) and kept nodes, All draws a line where the topic changes, the tab comes back with
  // the chat, and a search hit or pin outside the open topic opens All
  saved.clear(); current = logKey = null; next = 0; log.replaceChildren(); tpStore = {};
  const e = (ts, text, topic) => ({ ts, from: "you", kind: "msg", text, ...topic && { topic } });
  LOGS = { lead: [e("t1", "plain"), e("t2", "one", "d"), e("t3", "two", "d"), { ts: "t4", from: "coteam", kind: "event", text: "note" }, e("t5", "after")], qa: [] };
  members = [{ name: "lead", topics: [{ id: "d", name: "Design" }] }, { name: "qa" }];
  const drawn = () => boxes().map(b => b._e?.text).filter(Boolean);
  select("lead"); await wait(); const all = drawn();
  openTopic("d"); await wait(); const inTopic = [drawn(), urls.at(-1)];
  calls = 0; openTopic(""); const kept = [drawn().length, calls];  // drawn from what was kept, before the poll answers
  await wait(); openTopic("d"); select("qa"); await wait(); const other = topic; select("lead"); await wait(); const back = topic;
  await pickHit({ ts: "t1", from: "you", text: "plain" });  // as a click on the search hit: opening All closes the search, and still jumps
  out.topics = [all, inTopic, kept, other, back, boxes().find(b => b.cls.includes(" hl"))?._e.text, topic];
  // read = drawn: the chat's one mark follows the drawn answers, in All and under a filter; no mark per label
  const a = (ts, topic) => ({ ts, from: "lead", kind: "msg", text: "a" + ts, ...topic && { topic } });
  saved.clear(); current = logKey = null; next = 0; since = null; log.replaceChildren(); topic = ""; seen = {};
  LOGS = { lead: [a("t100", "d"), ...Array.from({ length: 200 }, (_, i) => a("t" + (200 + i)))], qa: [] };
  select("lead"); await wait(); await loadLog(); out.read_ = [seen["t/lead"] || null];
  openTopic("d"); await wait(); await loadLog(); out.read_.push(seen["t/lead"] || null, Object.keys(seen));
  return out;""")
        self.assertEqual(out["otherLink"], ["t1", ["qat3"], "t1", "t3"])
        self.assertEqual(out["cached"], [["leadt4"], "t4", "t3"])
        self.assertEqual(out["reread"], [[], "t4", "t3"])
        self.assertEqual(out["teamBack"], ["t1", ["leadt4"], "t4", "t2"])
        self.assertEqual(out["backWhole"], ["0c0ffee0", "0c0ffee0", ""])  # Settings leaves the filter; the way back opens All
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
        self.assertEqual(all_, ["plain", "one", "two", "note", "after"])
        self.assertEqual(in_topic[0], ["one", "two"])
        self.assertTrue(in_topic[1].endswith("limit=200&topic=d"), in_topic[1])
        self.assertEqual([kept[0], other, back, hit, topic], [5, "", "", "plain", ""])  # back in the chat it left in a topic: it opens whole
        self.assertEqual(out["read_"], ["t399", "t399", ["t/lead"]])
        self.assertEqual(out["earlier"], ["r452"])
        self.assertEqual(out["scrolled"], ["r452", 10, False])
        self.assertEqual(out["same"], [100, 0])
        self.assertEqual(out["deferred"], [True, "r401", 10, False])
        self.assertEqual(out["once"], 0)  # a later return keeps the reader's place
        self.assertEqual(out["stale"], [0, "t440", "r443"])
        self.assertIn("openSeq++; lineWait = null;", page_text())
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
        out = self.page("""
let left = 0; const out = [];
plugEmit = ev => { if (ev === "leave") left++; };
render = () => {};  // what a members poll draws: none has answered yet
team = "t"; current = "lead"; members = [{ name: "lead", state: "active" }];
const go = h => { location.hash = h; route(); };
go("#/teams/t/chat/lead"); out.push(left);          // the chat opens: nothing left yet
go("#/teams/t/settings"); out.push(left);           // the gear: left once
go("#/teams/t/chat/lead"); go("#/teams/t/settings"); out.push(left);  // back to the chat and away again, no draw between: left again
go("#/teams/t/chat/lead"); go("#/settings"); out.push(left);          // and to another page
go("#/automations"); out.push(left);                // nothing open: nothing left
return out;""")
        self.assertEqual(out, [0, 1, 2, 3, 3])

    def test_page_leave_fires_once_when_the_composer_closes(self):
        # a fired member closes the composer: `leave` once, not on each redraw; a plugLeave() already told them. A closed topic doesn't close it
        out = self.page("""
let left = 0, state = "active"; const out = [];
plugEmit = ev => { if (ev === "leave") left++; };
team = "t"; current = "a"; view = "team"; tab = "chat"; topic = "x";
members = [{ name: "a", get state() { return state; }, topics: [{ id: "x", closed: "x" }] }];
const draw = n => { for (let i = 0; i < n; i++) composerCheck(); out.push(left); };
draw(2);                       // open, even in a closed topic: nothing
state = "fired"; draw(3);      // the member fired, composer gone: once
state = "active"; draw(1); state = "fired"; draw(2);  // back and gone again: once more
state = "active"; draw(1); plugLeave(); state = "fired"; draw(2);  // a leave already fired by plugLeave: not twice
state = "active"; composerCheck(); plugLeave(); plugLeave(); plugLeave(); out.push(left);  // a team switch with a reply (swapDraft, setReply): one event
composerCheck(); view = "settings"; plugLeave(); composerCheck(); composerCheck(); plugLeave(); plugLeave(); out.push(left);  // the chat goes: once; polls and Settings tabs after it: none
view = "team"; composerCheck(); view = "settings"; composerCheck(); composerCheck(); out.push(left);  // the chat is drawn under another view and closes: once
return out;""")
        self.assertEqual(out, [0, 1, 1, 2, 2, 3, 4, 5, 6])  # after each run of draws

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
        fns = src[src.index("const stalled ="):src.index("// Plan limits (over.limits")]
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
        out = self.page("""
const ago = s => new Date(Date.now() - s * 1000).toISOString();
const draw = (now, n, c) => { drawState(now, { since: { ts: ago(13 * 60) } }, { out_tokens: n, compacting: c }); return $("cstate").textContent; };
return [[0, 950, 1000, 1234, 9949, 9950, 12345, 1234567].map(n => outTok({ out_tokens: n }).split(" ")[1]),
  draw("working", 1234), draw("working", null), draw("working", undefined), draw("idle", 5),
  draw("working", 1234, ago(42)), draw("idle", 0, ago(42)), draw("working", null, null), [5, 3723, 600].map(s => mmss(ago(s)))];""")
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

    def test_page_markdown(self):
        # md(), quoteParts() and a Reply's chip in the whole page: what they draw as bare tags, text escaped
        out = self.page("""
const up = "/t/uploads/lead/20261210-120000-0a1b2c-";
const ser = n => typeof n === "string" ? n.replace(/</g, "&lt;") : n.localName ? "<" + n.localName + ">" + [...n.childNodes].map(ser).join("") + "</" + n.localName + ">" : ser(n.data);
// the assistant's chat, its team named Pip: its lead is drawn by that name and written as "Assistant"
team = ASSISTANT; over = { teams: [{ id: ASSISTANT, name: "Pip", members: [] }] }; current = "lead";
members = ["qa", "lead", "web-dev"].map(name => ({ name, display: name, topics: name === "lead" ? [{ id: "d", name: "Design" }] : [] }));
const t = s => md(s).map(ser).join("");
return [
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
  [undefined, "d"].map(id => (setReply("lead", "hi", id), [replyTo.topic || "", ser($("replyto").firstChild)])),
  (setReply("Assistant", "hi"), [replyTo.who, ser($("replyto").firstChild)])];""")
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

    def test_page_suggested_prompt_hides_the_placeholder_it_is_drawn_over(self):
        # two copies show as soon as the textarea moves (a sideways swipe in WebKit). The overlay and the textarea aren't
        # adjacent (#sugdesc is between), so the rule needs a combinator that reaches it
        html, css = (ROOT / "index.html").read_text(), (ROOT / "app.css").read_text()
        between = html[html.index('<div id="suggested"'):html.index('<textarea id="msg"')]
        combinator = re.search(r"#suggested:not\(\[hidden\]\) ([+~]) textarea::placeholder \{ color: transparent; \}", css)[1]
        self.assertEqual(combinator, "~" if "<span" in between.split("</div>", 1)[1] else "+")

    def test_page_choices(self):
        # an agent's ```choice blocks in the whole page: parsing, answering with a click, closing once you wrote
        out = self.page("""
let sent = [], fail = false; const printed = [], print = x => printed.push(x);
sendTo = async (...a) => { if (fail) throw new Error("no"); sent.push(a); };
toBottom = () => {}; loadLog = () => {}; loadMembers = () => {};
team = "t"; current = "lead"; members = [{ name: "lead", display: "lead", groups: [], state: "active" }];
const home = over = { teams: [{ id: "t", members: [], by_member: {} }] };
const show = (...nodes) => $("log").replaceChildren(...nodes), text = n => n.textContent;
// an entry of the log that only is what you wrote
const mineSays = (_mine, topic, quote = "") => Object.assign(el("div", "entry"), { _mine, _e: { topic, text: quote + _mine } });  // quote: the question it answers
const one = "```choice\\n\\nWhich limit?\\n- 60 a minute (recommended)\\n- 120 a minute\\n```";
const two = "Two things.\\n```choice\\nShip?\\n- Yes\\n- Yes, with logs\\n```\\nand\\n```choice\\nTag?\\n- Yes\\n- No\\n```";
const bad = ["Two?\\n- a (recommended)\\n- b (recommended)", "- a\\n- b", "Only one?\\n- a", "Prose?\\n- a\\n- b\\nmore", "", "Empty?\\n- \\n- b"].map(b => "```choice\\n" + b + "\\n```")
  .concat("```choice\\nOpen?\\n- a\\n- b");  // the fence never closes
const parse = (t, on = true) => { const asks = [], out = md(t, false, on ? asks : null); return { asks, out }; };
const seen = a => a.map(x => [x.q, x.options.map(o => [o.text, o.rec])]);
print([seen(parse(one).asks), seen(parse(two).asks), parse(one).asks[0].buttons.map(text),
  [...bad.map(b => parse(b)), parse(one, false)].map(r => [r.asks.length, r.out.map(n => n.className)])]);
const entry = (t, name = "lead") => { const box = el("div", "entry"), { asks, out } = parse(t); box.append(...out); wireChoices(box, asks, name, t, "lead", "t"); return box; };
const state = box => box._choices.map(a => a.buttons.map(b => `${b.disabled ? "off" : "on"}${b.classList.contains("chosen") ? " chosen" : ""}`));
const off = () => [...$("log").querySelectorAll("fieldset.choice")].map(f => f.disabled);
const a = entry(one), seq = [];
await a._choices[0].buttons[1].onclick(); await a._choices[0].buttons[0].onclick();  // the second click sends nothing
seq.push(sent.map(x => x.slice(0, 3)), state(a), !!a._send);
sent = [];
const b = entry(two), [q1, q2] = b._choices;
seq.push(b._send.hidden, q2.node.nextSibling === b._send);
await q1.buttons[0].onclick(); await q2.buttons[1].onclick(); await q1.buttons[1].onclick();  // a pick can be changed
seq.push(sent.length, b._send.hidden, q1.buttons.map(x => x.getAttribute("aria-pressed")));
fail = true; await b._send.onclick(); fake.error(); seq.push(state(b), b._send.hidden);  // a failed send opens them again
fail = false; await b._send.onclick(); seq.push(sent[0][2].split("\\n\\n").pop(), state(b), b._send.hidden);
print(seq);
// your next message in the log closes the choices before it, not after it
const old = entry(two), typed = entry(one), late = entry(one);
show(old, mineSays("Ship?: Yes\\nTag?: No", undefined, old._quote), typed, el("div", "entry"), mineSays("Which limit? 120 a minute, or not?"), late);
settleChoices();
print([state(old), state(typed), state(late)]);
const pick = (own, one) => pickedIn({ q: "Q", options: ["Yes", "No"].map(text => ({ text })) }, own, one);
print([pick("No", true), pick("Yes and No both have trade-offs. Can you clarify?", true), pick("yes", true),
  pick("Q: No\\nR: Yes", false), pick("No", false)]);
// a queued message of yours closes every question (the one it quotes marks its pick); taking it back opens them; a read-only chat disables all
const w = entry(one), other = entry(two);
queuedMine = [{ text: "hello" }, { text: w._quote + "120 a minute" }]; show(w, other); settleChoices();
const read = [off()[0]]; home.teams[0].archived = true; settleChoices(); read.push(off()[0]);
const closed = [state(w), state(other), read];
home.teams[0].archived = false; queuedMine = [{ text: "hello" }]; settleChoices(); const kept = [state(w), state(other)];
queuedMine = []; settleChoices(); const turnStarted = [state(w), state(other)];  // its turn took it off the queue, its log line comes a poll later: still closed
settleChoices(true);  // Remove: taken back
print([closed, kept, [state(w), state(other)], turnStarted]);
// a click answers into the question's topic; a closed topic's buttons stay on; any later message of yours closes, whatever its label
sent = [];
members[0].topics = [{ id: "aaaaaaaa" }, { id: "bbbbbbbb", closed: "2026-01-01T00:00:00+00:00" }];
const asked = entry(one), elsewhere = entry(one), shut = entry(one);
asked._e = { topic: "aaaaaaaa" }; elsewhere._e = {}; shut._e = { topic: "bbbbbbbb" };
show(asked); settleChoices();
const open = [state(asked), off()[0]];
await asked._choices[0].buttons[1].onclick();
show(asked, elsewhere, shut, mineSays("no", "bbbbbbbb")); settleChoices();  // typed in another label, no quote
const typed_ = [asked, elsewhere, shut].map(state);
const fresh = entry(one); show(mineSays("unlabelled"), fresh); settleChoices();  // before the question: it stays open
const after = state(fresh);
// under a label filter your other messages aren't drawn: the server's ts of the last one closes the older questions
const [oldq, newq] = ["2026-01-01T00:00:00+00:00", "2026-01-03T00:00:00+00:00"].map(ts => Object.assign(entry(one), { _e: { ts } }));
ownTs = "2026-01-02T00:00:00+00:00"; show(oldq, newq); settleChoices();
// sent before the question was logged: it doesn't close it (a message queued while the member worked), nor marks a pick
const qs = () => Object.assign(entry(one), { _e: { ts: "t5" } }), sentAt = (text, _sent, q) => Object.assign(mineSays(text, undefined, q._quote), { _sent });
ownTs = ""; const early_ = qs(), late_ = qs(), both = qs(), queued_ = qs(), queuedLate = qs(), early2 = qs();
const mark = (...b) => { show(...b); settleChoices(); return b.filter(x => x._choices).map(state); };
const sentFirst = [mark(early_, sentAt("120 a minute", "t3", {_quote: ""})), mark(late_, sentAt("120 a minute", "t7", late_)), mark(both, sentAt("120 a minute", "t3", {_quote: ""}), sentAt("No", "t9", { _quote: "" }))];
queuedMine = [{ text: "x", ts: "t3" }]; const qa1 = mark(queued_); queuedMine = [{ text: "x", ts: "t3" }, { text: queuedLate._quote + "120 a minute", ts: "t8" }]; const qa2 = mark(queuedLate); queuedMine = [];
// the same question in two labels: a reply closes both but marks only the one it quotes (its label); an automation's message is nobody's answer
const [la, lb] = ["aaaaaaaa", "bbbbbbbb"].map(topic => Object.assign(entry(one), { _e: { topic, ts: "t5" } }));
show(la, lb, Object.assign(mineSays("120 a minute", "aaaaaaaa", la._quote), { _sent: "t7" })); settleChoices(); const twins = [state(la), state(lb)];
const scratch = h("div"); draw([{ ts: "t9", from: "you", kind: "msg", text: "[schedule] daily", turn: "Tz", incoming: true }, { ts: "t9", from: "you", kind: "msg", text: "typed", turn: "Ty", incoming: true }], scratch, "lead", "t", []);
print([open, sent[0].slice(3), typed_, after, [state(oldq), state(newq)], [sentFirst, qa1, qa2], twins, [...scratch.children].map(b => b._mine !== undefined)]);
// the assistant renamed: the answer it got is still queued for the rebuilt question, and reads with the new name
team = ASSISTANT; over = null; members[0].topics = undefined; sent = [];  // answered on a direct load: no overview yet
const early = quoteParts("> [Assistant]\\n> hi\\n\\nok")[0].className;
await entry(one, sentName("lead"))._choices[0].buttons[1].onclick();
over = { teams: [{ id: ASSISTANT, name: "Pip", members: [], by_member: {} }] };
const again = entry(one, sentName("lead")); queuedMine = [{ text: sent[0][2] }]; show(again); settleChoices();
const [quote, rest] = quoteParts(sent[0][2]);
// and render() rewrites a quote already on screen
const shown = text(quote).split(":")[0]; over.teams[0].name = "Vimes"; again.append(quote);
render();
print([sent[0][2].split("\\n")[0], state(again), quote.className, shown, text(quote).split(":")[0], rest, early]);
return printed;""")
        src = page_text()
        parsed, answered, settled, picked, queued, topics, renamed = out
        self.assertEqual(renamed, ["> [Assistant]", [["off", "off chosen"]], "quote reply", "Pip", "Vimes", "120 a minute", "quote reply"])
        for call in ("setReply(sentName(e.from), ", "wireChoices(box, asks, sentName(e.from), "):  # what draw() writes into a Reply
            self.assertIn(call, src)
        on, off1 = [["on", "on"]], [["off", "off"]]
        self.assertEqual(topics, [[on, False], [[], "aaaaaaaa", "choice"], [off1] * 3, on, [off1, on], [[[on], [[["off", "off chosen"]]], [off1]], [on], [[["off", "off chosen"]]]], [[["off", "off chosen"]], [["off", "off"]]], [False, True]])  # a choice answer is labelled like its question; sent before the question: no close, no pick; twins; the automation's line is not yours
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
        self.assertEqual(queued, [[[off], [off1[0], off1[0]], [False, True]], [off1, [off1[0], off1[0]]], [[on[0]], [on[0], on[0]]], [off1, [off1[0], off1[0]]]])  # [queued, kept by another, taken back, queue emptied by its turn: still closed]

    def test_page_ownts_keeps_the_newest_over_the_polls(self):
        # the server's "mine" (your last message, any label) closes older questions; a tail poll without it, or Show older, doesn't move it back
        out = self.page(LOG_PAGE + r"""
const ask = (ts, who = "lead") => ({ ts, from: who, kind: "msg", text: "```choice\nOk?\n- a\n- b\n```" });
const state = () => boxes().filter(b => b._choices).map(b => b._choices[0].buttons[0].disabled);
const fill = n => Array.from({ length: n }, (_, i) => ({ ts: "t" + String(i).padStart(3, "0"), from: "lead", kind: "msg", text: "r" + i }));
const inner = api; let MINE = "";
api = async (url, body) => { const d = await inner(url, body); if (!url.includes("before=")) d.mine = MINE; return d; };  // the server's value
LOG = [...fill(250), ask("u100"), ask("u300")]; LOG.forEach((e, i) => { if (i < 250) e.ts = "a" + e.ts; });
log.replaceChildren(); seen = {}; since = null; next = 0; oldest = 0; lastIn = null; pinned = true; ownTs = "";
MINE = "u200"; await loadLog();  // the first load
const out = { first: [state(), ownTs] };
LOG.push(ask("u400")); MINE = ""; await loadLog();  // a tail poll: nothing new of yours
out.tail = [state(), ownTs];
MINE = "u500"; await loadLog(); out.newer = [state(), ownTs];  // your message of another label, no new entry drawn: the poll settles anyway
await older(); out.older = [oldest, ownTs, state()];  // Show older: no value, nothing moves
return out;""")
        self.assertEqual(out["first"], [[True, False], "u200"])  # the older question closed, the newer open
        self.assertEqual(out["tail"], [[True, False, False], "u200"])
        self.assertEqual(out["newer"], [[True, True, True], "u500"])
        self.assertEqual(out["older"][1:], ["u500", [True, True, True]])

    def test_page_search(self):
        # search in a chat: the snippet, hits that are too old to pick, and the jump to a hit's entry
        swift = (ROOT / "app" / "main.swift").read_text()
        self.assertIn('evaluateJavaScript("window.coteamFind?.()")', swift)  # the Mac app's ⌘F
        self.assertNotRegex(swift, "NSSearchField|findNext")  # and no whole-page find of its own
        snips, seq, when = self.page(r"""
team = "t"; current = "lead"; view = "team"; tab = "chat"; $("v-team").hidden = false;
const long = "a".repeat(50) + "\n\nThe Rate  limit is 60 (a+b)." + "z".repeat(300), s = snippet(long, "rate limit");
const snips = [[s[0], s[1], s[2].slice(0, 12), s[2].length], snippet("see (A+B) here", "(a+b)"), snippet("Straße", "strasse"), snippet("short x1 y", "x1")];
const hit = text => ({ ts: "2026-01-01T00:00:00Z", from: "lead", kind: "msg", text }), log = $("log"), seq = [];
const rows = () => [...$("searchhits").children].map(li => [li.querySelector(".meta").textContent, li.querySelector(".snip").textContent, li.querySelector("mark").textContent, li.getAttribute("aria-selected")]);
const type = v => { $("searchq").value = v; $("searchq").oninput(); }, enter = () => $("searchq").onkeydown({ key: "Enter", preventDefault() {} });
const show = (...es) => { log.replaceChildren(); draw(es, log, "lead", "t", []); }, jumped = () => [...log.querySelectorAll(".hl")].map(b => b._e.text);
let answer; fake.answer = () => new Promise(r => answer = r);
const search = async (q, hits, more = false, meanwhile = () => {}) => { const p = runSearch(q); meanwhile(); answer({ hits, more }); await p; };
await search("x y&", [hit("an x y& one"), hit("x Y& two")], true);
seq.push(fake.asked.splice(0), rows(), $("searchnote").textContent, $("searchq").getAttribute("aria-activedescendant"));
// the member, the team and the words each outdate an answer on its way
for (const leave of [() => current = "rita", () => team = "u", () => closeSearch()]) {
  await search("two", [hit("two")], false, leave);
  seq.push(rows().length);
  current = "lead"; team = "t";
}
await search("none", []); seq.push($("searchnote").textContent);
// typing on drops the old words' hits at once: neither shown nor picked by Enter, and the new ones are asked for once, later
await search("old", [hit("old")]);
show(hit("old")); fake.run(); fake.asked.length = 0; type("olde"); type("older"); enter(); await fake.settle();
seq.push([rows().length, jumped(), fake.asked.length]); fake.run(); seq.push(fake.asked.splice(0));
// two messages with one pin key (same second, same sender, colliding hashes): the hit picks its own
const aa = hit("Roadmap Aa"), bb = hit("Roadmap BB");
show(aa, bb); await search("road", [bb, aa]); enter(); await fake.settle();
seq.push([pinKey(aa) === pinKey(bb), jumped()]);
// a hit far back loads older pages up to it, and closing the search stops the loading
for (const close of [false, true]) {
  let loads = 0; oldest = 600;
  log.replaceChildren(el("button", "older"));
  older = async () => { oldest -= 200; if (++loads === 3) draw([hit("far back")], log, "lead", "t", []); if (close) hideSearch(); };
  await search("far", [hit("far back")]); $("search").hidden = false; enter(); await fake.settle();
  seq.push([loads, jumped(), $("search").hidden, $("searchnote").textContent]);
}
// ⌘F and the Mac app's menu: the chat's search where a chat is shown, else nothing
seq.push([coteamFind(), $("search").hidden, document.activeElement.id], (tab = "hire", coteamFind()), (tab = "chat", view = "dash", coteamFind()));
return [snips, seq, pinWhen(hit("").ts)];""")
        self.assertEqual(snips[0], ["…" + "a" * 25 + " The ", "Rate limit", " is 60 (a+b)", 160])
        self.assertEqual(snips[1:], [["see ", "(A+B)", " here"], ["Straße", "", ""], ["short ", "x1", " y"]])
        self.assertRegex(when, r"\d")  # a day, as the locale writes it
        self.assertEqual(seq[0], [["/api/search/lead?q=x%20y%26&team=t"]])
        self.assertEqual(seq[1], [[f"lead {when}", "an x y& one", "x y&", "true"], [f"lead {when}", "x Y& two", "x Y&", "false"]])
        self.assertEqual(seq[2:9], ["The 2 newest matches; there are more.", "hit-0", 2, 2, 0, "No matches.", [0, [], 0]])
        self.assertEqual(seq[9], [["/api/search/lead?q=older&team=t"]])
        self.assertEqual(seq[10], [True, ["Roadmap BB"]])
        self.assertEqual(seq[11], [3, ["far back"], True, ""])  # loaded back, jumped, the search closed
        self.assertEqual(seq[12], [1, [], True, ""])  # closed meanwhile: one page, no jump
        self.assertEqual(seq[13:], [[True, False, "searchq"], False, False])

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
        # a tick is a message of the human's; peers', coteam's and the member's own incoming entries get none and don't take the answer,
        # the first thing the member says after it; one tick is tabbable; an open popover gets the answer that arrives
        out = self.page(r"""
team = "t"; $("v-team").hidden = false;
const log = $("log"), map = $("turnmap"), pop = () => [...$("turnpop").children].map(x => x.textContent);
Object.assign(log, { scrollHeight: 1000, clientHeight: 100 });
const say = (top, from, text, more) => { draw([{ ts: "2026-01-01T00:00:00Z", kind: "msg", from, text, ...more }], log, "me", "t", []); log.lastChild.offsetTop = top; return log.lastChild; };
const own = { incoming: true };
say(0, "me", "before any message"); say(10, "you", "> [me]\n> old\n\nnew q"); say(20, "coteam", "task stopped", own); say(30, "qa", "peer, no mark"); say(40, "me", "note to self", own);
say(50, "me", " first answer "); say(60, "me", "more"); say(300, "you", "unanswered", own); const third = say(600, "you", "third");
const out = [turnsOf(log.children).map(t => [t.from, t.text, t.reply])], tabs = () => [...map.children].map(b => `${b.tabIndex},${b.getAttribute("aria-current") || ""}`);
drawTurns(); out.push(tabs());
log.scrollTop = 600; markTurn(); out.push(tabs());
showTurn(third); out.push(pop());
say(950, "me", "done"); drawTurns(); out.push(pop());
const auto = say(0, "you", "[schedule] morning check", own); log.prepend(auto); drawTurns(); showTurn(auto); out.push([auto._tick.getAttribute("aria-label"), pop()]);
return out;""")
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
        # your message's words, apart from the uploads listed at its end
        out, fast, failed = self.page(r"""
const up = n => "/my home/uploads/lead/20261210-120000-0a1b2c-" + n, list = "\n\nAttached files:\n- " + up("é a.png") + "\n- " + up("b.txt");
const out = [attached("look" + list), attached(list), attached("see\n\nAttached files:\n- /u/a.png"),
  attached("Attached files:\n- " + up("a.png") + "\nand more text"), [brief("look" + list), brief(list), brief("plain")],
  attached("see\n\nAttached files:\n- project/uploads/lead/20261210-120000-0a1b2c-r.txt"), attached(list + "\n")[1].length];
// many blank lines (a pasted log): linear, where a regex retried at each newline took seconds
const long = "x" + "\n".repeat(200000) + "y", t0 = Date.now();
attached(long); attached(long + list);
const fast = Date.now() - t0 < 2000;
// a sent picture that fails to load, after a switch to another team: its chip still links to the team it was sent in
team = "alpha"; const box = el("div"); box.append(thumb({ path: "/p.png", upload: true })); team = "beta"; box.querySelector("img").onerror();
return [out, fast, [box.firstChild.className, box.firstChild.getAttribute("href")]];""")
        self.assertEqual((fast, failed), (True, ["fchip", "/api/file?team=alpha&path=%2Fp.png"]))
        up = "/my home/uploads/lead/20261210-120000-0a1b2c-"
        self.assertEqual(out, [["look", [up + "é a.png", up + "b.txt"]], ["", [up + "é a.png", up + "b.txt"]],
                               ["see\n\nAttached files:\n- /u/a.png", []], [f"Attached files:\n- {up}a.png\nand more text", []],
                               ["look", "é a.png, b.txt", "plain"],
                               ["see\n\nAttached files:\n- project/uploads/lead/20261210-120000-0a1b2c-r.txt", []], 2])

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
