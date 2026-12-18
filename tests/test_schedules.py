"""Automations: python3 tests/par.py -k test_schedules."""
# Before you change this, read docs/dev/tests.md and docs/dev/schedules.md.
from base import *


class SchedulesTest(CoteamTest):
    def test_page_edit_automation_picks_its_team(self):
        import shutil
        if not shutil.which("node"):
            self.skipTest("node not installed")
        page = page_text()
        code = page[page.index("function autoName"):page.index("\n}\n", page.index("function openAutomation")) + 3]
        js = """
let autoBox, team = null, calls = [], fail = false, drawn = 0, made = [], sent = [], topics = [], held = null;
const topic = (id, name, closed = null) => ({id, name, closed});
const server = {a: [{name: "rita", topics: [topic("t1", "Nightly"), topic("t2", "Old", "2026-12-01")]}, {name: "lead", topics: []}], constructor: [{name: "rita", topics: [topic("c1", "Own")]}]};
const h = (tag, a, ...kids) => {
  const n = {tag, a: a || {}, kids: kids.flat(Infinity).filter(Boolean), value: "", isConnected: true, append() {}, focus() {}, showModal() {}, close() { this.closed = true; }, replaceChildren(...k) { this.kids = k; }};
  if (tag === "select") {  // as a real one: only a listed value sticks, a refill selects the first
    let v = n.kids[0]?.a.value ?? "";
    Object.defineProperty(n, "value", {get: () => v, set: x => v = n.kids.some(o => o.a.value === x) ? x : ""});
    n.replaceChildren = (...k) => { n.kids = k; v = k[0]?.a.value ?? ""; };
  }
  made.push(n); return n;
};
const el = (tag, cls, text) => h(tag, {class: cls}, text), first = s => s.split("\\n")[0], document = {body: {append() {}}}, page_ = {}, $ = () => page_;
const T = (id, ...m) => ({id, name: id, members: m.map(name => ({name, display: name}))});
const teams = [T("a", "lead", "rita"), T("b", "lead", "rita"), T("c", "lead", "bob"), T("constructor", "lead", "rita")], teamOf = id => teams.find(t => t.id === id);
const api = async (url, body, t) => {
  if (!body) { const now = structuredClone(server[t] ?? []); return held ? new Promise((res, rej) => held.push({answer: () => res(now), rej})) : now; }  // held: answered later, as the server was then
  if (url === "/api/topic") { topics.push([body.member, body.name, t]); const id = `t${2 + topics.length}`; server[t][0].topics.push(topic(id, body.name)); return {id}; }
  calls.push([url.slice(14), t, body.to]); sent.push(body.topic); if (fail) throw new Error("no"); };
const drawAutomations = async () => drawn++;
""" + page_assistant(page) + code + """
const open = x => { made = []; autoBox = null; calls = []; drawn = 0; openAutomation(teams, {id: "1", team: "a", to: "rita", at: "09:00", days: "daily", text: "go", error: null, ...x});
  const [tsel, msel, , tps] = made.filter(n => n.tag === "select"), form = made.find(n => n.tag === "form"), err = made.find(n => n.a.class === "autoerr");
  return {tsel, msel, tps, err, form, save: made.find(n => n.tag === "button" && n.a.class === "primary"), opts: () => tps.kids.map(o => o.textContent ?? o.kids[0]), pick: v => { tps.value = v; tps.onchange(); }, box: autoBox, go: t => { tsel.value = t; tsel.onchange(); }, submit: () => form.onsubmit({preventDefault() {}}), picked: () => [tsel.value, msel.value]}; };
(async () => {
  const out = [];
  let d = open(); out.push([d.tsel.a.disabled ?? false, d.tsel.a.required, d.msel.a.required, d.picked()]);
  d.go("c"); const other = d.msel.value; d.go("b"); out.push([other, d.msel.value]);  // not there: the first; back where there is one: kept
  d.go("a"); await d.submit(); out.push(calls);
  d = open(); d.go("b"); await d.submit(); out.push([calls, d.box.closed, drawn]);
  fail = true; d = open(); d.go("b"); await d.submit(); out.push([d.err.textContent, !!d.box.closed]); fail = false;
  // a team that isn't live, or a fired member: nothing is picked for the human, and the reason shows
  d = open({team: "gone", error: "no team named gone"}); out.push([d.picked(), d.err.textContent]); d.go("b"); out.push(d.picked());
  out.push(open({to: "olga"}).picked());
  // the answer to a Save arrives after its dialog is gone (closed, or another one open): that one stays, the list still redraws
  d = open(); d.form.isConnected = false; await d.submit(); out.push([!!d.box.closed, drawn]);
  fail = true; d = open(); d.form.isConnected = false; await d.submit(); out.push([d.err.textContent, page_.textContent]);
  // the Topic field
  const wait = () => new Promise(setImmediate), tp = [];
  fail = false; sent = []; d = open({topic: "t1"}); tp.push([d.tps.value, d.opts()]); await d.submit(); tp.push(sent.splice(0));  // saved before the names came: kept
  d = open({topic: "t1"}); await wait(); tp.push([d.tps.value, d.opts()]);  // a closed one isn't offered
  d.msel.value = "lead"; d.msel.onchange(); await d.submit(); tp.push([d.opts(), sent.splice(0)]);  // another member's: none
  d = open({topic: "t1"}); await wait(); d.pick(""); await d.submit(); tp.push(sent.splice(0));
  d = open({topic: "t2"}); await wait(); tp.push([d.tps.value, d.opts()]);  // the kept one stays, closed or not
  d = open({name: "Night check"}); await wait(); d.pick("new"); fail = true; await d.submit(); await wait(); fail = false; await d.submit();
  tp.push([topics.slice(), sent.splice(0), d.tps.value]);  // the save failed: the retry uses the topic already made
  d = open({text: " "}); await wait(); d.pick("new"); await d.submit(); tp.push([topics.length, sent.slice(), d.err.textContent]);
  // a saved topic the chat hasn't got stays picked, so another edit can't move the automation to All
  d = open({topic: "gone1"}); await wait(); tp.push([d.tps.value, d.opts().slice(0, 2)]); await d.submit();
  d.go("b"); await wait(); tp.push([sent.splice(0), d.tps.value]);  // another team is another chat
  d = open(); d.go("constructor"); await wait(); tp.push(d.opts());
  // a second submit while the first is on its way does nothing; after a failure Save works again
  d = open(); await wait(); d.pick("new"); const two = [d.submit(), d.submit()], off = d.save.disabled; await Promise.all(two);
  tp.push([off, d.save.disabled, topics.length, sent.splice(0).length]);
  // names asked for before the topic was made come in late: they don't unpick it, before the fresh ones or after
  const late_ = [];
  for (const order of [[0, 1], [1, 0]]) {
    held = []; d = open({name: "Slow"}); d.pick("new"); fail = true; await d.submit(); fail = false;
    const made_ = sent.splice(0)[0], got_ = [];
    for (const i of order) { held[i].answer(); await wait(); got_.push(d.tps.value === made_); }
    held = null; await d.submit(); late_.push([got_, sent.splice(0)[0] === made_, d.opts().includes("Slow")]);
  }
  tp.push(late_);
  // the member changed while the topic was being made: the next save makes one in the new chat
  d = open(); await wait(); d.pick("new"); fail = true; const moving = d.submit(); d.msel.value = "lead"; d.msel.onchange(); await moving; fail = false; tp.push(d.tps.value);
  // a load that fails says so only while its team is the one picked
  held = []; d = open(); d.go("b"); held[0].rej(new Error("boom")); await wait(); const stale_ = d.err.textContent;
  d = open(); held[2].rej(new Error("boom")); await wait(); const shown = d.err.textContent; d.go("b"); tp.push([stale_, shown, d.err.textContent]); held = null;
  console.log(JSON.stringify([out, tp]));
})();"""
        out, tp = json.loads(subprocess.run(["node", "-e", js], capture_output=True, text=True, check=True).stdout)
        early, early_sent, loaded, other, none, closed, new, empty, missing, moved_off, own, twice, slow, moved_on, load_errors = tp
        self.assertEqual(missing, ["gone1", ["No label", "Missing label"]])
        self.assertEqual(moved_off, [["gone1"], ""])
        self.assertIn("Own", own)
        self.assertEqual(twice, [True, False, 2, 1])
        self.assertEqual(slow, [[[True, True], True, True]] * 2)
        self.assertEqual(moved_on, "new")
        self.assertEqual(load_errors, ["", "Could not load labels: boom", ""])
        self.assertEqual(early, ["t1", ["No label", "Loading…", "New label: go"]])
        self.assertEqual(early_sent, ["t1"])
        self.assertEqual(loaded, ["t1", ["No label", "Nightly", "New label: go"]])
        self.assertEqual(other, [["No label", "New label: go"], [""]])
        self.assertEqual(none, [""])
        self.assertEqual(closed, ["t2", ["No label", "Nightly", "Old (closed)", "New label: go"]])
        self.assertEqual(new, [[["rita", "Night check", "a"]], ["t3", "t3"], "t3"])
        self.assertEqual(empty, [1, [], "empty message"])
        enabled, members, same, moved, failed, gone, then, fired, late, late_failed = out
        self.assertEqual((late, late_failed), ([False, 1], ["", "Automation not saved: no"]))
        self.assertEqual(enabled, [False, True, True, ["a", "rita"]])
        self.assertEqual(members, ["lead", "rita"])
        self.assertEqual(same, [["edit", "a", "rita"]])
        self.assertEqual(moved, [[["edit", "b", "rita"]], True, 1])  # the picked team goes as `team` (api's third argument)
        self.assertEqual(failed, ["no", False])
        self.assertEqual(gone, [["", ""], "no team named gone"])
        self.assertEqual(then, ["b", "rita"])
        self.assertEqual(fired, ["a", ""])

    def test_page_automations_list_every_team_from_one_request(self):
        import shutil
        if not shutil.which("node"):
            self.skipTest("node not installed")
        page = page_text()
        self.assertIn('href="#/automations"', page)
        self.assertIn("autoStale()) poll(drawAutomations)", page)  # no reload on every overview poll
        self.assertIn("/api/schedule-edit", page)
        self.assertIn("x.name || first(x.text)", page)
        self.assertNotIn("sch-form", page)  # the team Settings tab has no schedules any more
        code = page[page.index("let autoSeq = 0"):page.index("// The dialog keeps its text")]
        js = """
const $ = () => ({ replaceChildren(...k) { this.kids = k; } }), first = s => s.split("\\n")[0], guard = f => f;
const opened = [], openAutomation = (teams, x) => opened.push([teams.map(t => t.id), x.id]);
const toasts = [], toasted = [], toast = (t, m) => { toasts.push(m.answer.text); toasted.push(t.id); }; let release;
const h = (tag, p, ...k) => ({ tag, p, kids: k.flat(9).filter(x => x != null && x !== false) }), el = (tag, cls, text) => h(tag, { class: cls }, text);
const txt = n => typeof n === "string" ? n : (n.kids || []).map(txt).join("|");
let view = "automations", asked = [];
const over = { teams: [{ id: "a", name: "A", members: [{ name: "lead", display: "Lead" }] }, { id: "b", name: "B", members: [] }, { id: "c", name: "C", archived: 1, members: [{ name: "lead", display: "Chief" }] }, { id: "d", name: "D", members: [] }] };
const teamOf = id => over.teams.find(t => t.id === id);
let fail = false;
const sc = (id, team, error, o) => ({ id, team, to: "lead", at: "09:00", days: "daily", text: "go\\nmore", last: null, next: null, error, topic: tps[id] ?? null, ...o });
let tps = {}; const inChat = { a: { id: "t1", name: "Nightly", closed: null }, c: { id: "t2", name: "Old", closed: "2026-12-01" } };
const api = async (url, body, t) => { if (url === "/api/schedule-run") return new Promise(r => release = r); asked.push([url, t]); if (fail) throw new Error("boom");
  if (url === "/api/members") { if (!inChat[t]) throw new Error("no team"); return [{ topics: [inChat[t]] }]; }
  return [sc("3", "gone", "no team named gone"), sc("2", "c", "team c is archived"), sc("1", "a", null, { paused: true, next: nxt })]; };
let nxt = null, now = 0; Date.now = () => now;
""" + page_assistant(page) + code + """
(async () => {
  await drawAutomations(); const first_ = [asked.slice(), txt(drawn)], stale = [];
  now = Date.parse("2026-12-09T08:00"); stale.push(autoStale());  // nothing shown has a next run
  nxt = "2026-12-09T09:00"; await drawAutomations(); stale.push(autoStale());
  now = Date.parse(nxt); stale.push(autoStale());  // it passed: redraw
  await drawAutomations(); stale.push(autoStale()); now += 3e4; stale.push(autoStale());  // not sent yet: again in 30 s, not on every poll
  nxt = null; await drawAutomations(); const hired = [autoStale()];  // a hire or a rehire, then a fire
  over.teams[1].members.push({ name: "bob", display: "Bob" }); hired.push(autoStale()); await drawAutomations();
  over.teams[1].members.pop(); hired.push(autoStale()); nxt = "2026-12-09T09:00";
  // Run now in flight: a redraw draws its button disabled; the answer enables the new one
  const find = n => n?.p?.["aria-label"]?.startsWith("Run now") ? n : (n?.kids || []).map(find).find(Boolean), off = [find(drawn).p.disabled];
  const run = find(drawn).p.onclick({ currentTarget: { isConnected: false } });
  await drawAutomations(); off.push(find(drawn).p.disabled);
  release({ to: "lead", started: false }); await run; off.push(find(drawn).p.disabled);
  // moved elsewhere meanwhile: the toast (and its chat link) take the team from the answer, and the list is read again
  const before = asked.length, again = find(drawn).p.onclick({ currentTarget: {} }); release({ to: "lead", started: true, team: "b" }); await again;
  const ran = [toasted, asked.length - before]; asked.length = 1;
  const all = (n, f) => [...(f(n) ? [n] : []), ...(n.kids || []).flatMap(k => all(k, f))];
  const runs = all(drawn, n => n.p?.["aria-label"]?.startsWith("Run now")).map(n => n.p.disabled);
  all(drawn, n => n.tag === "button" && txt(n) === "Edit")[1].p.onclick();
  const heads = all(drawn, n => n.tag === "h2").map(txt);
  tps = { 1: "t1", 2: "t2", 3: "t3" }; const from = asked.length; await drawAutomations(); const topical = [txt(drawn), asked.slice(from + 1).sort()]; tps = {};
  fail = true; await drawAutomations();
  console.log(JSON.stringify([...first_, stale, off, toasts, runs, opened, heads, txt(drawn), hired, ran, topical]));
})();
"""
        js = js.replace("$(\"v-automations\").replaceChildren(", "drawn = h('div', null, ").replace("let view =", "let drawn, view =")
        asked, text, stale, off, toasts, runs, opened, heads, failed, hired, ran, (topical, topic_asked) = json.loads(subprocess.run(["node", "-e", js], capture_output=True, text=True, check=True).stdout)
        self.assertEqual(stale, [False, False, True, False, True])
        self.assertEqual((off, toasts), ([False, True, False], ["Queued for lead; couldn't start them", "Sent to lead"]))
        self.assertEqual(hired, [False, True, True])
        self.assertEqual(ran, [["a", "b"], 1])  # no `team` in the answer: the row's; then the answer's, and one reload
        self.assertEqual(asked, [["/api/schedules", None]])  # one request, no team
        self.assertIn("go|A · Lead · daily · 09:00 · in Nightly|", topical)
        self.assertIn("C · Chief · daily · 09:00 · in Old (closed, a run reopens it)|", topical)
        self.assertIn("gone · lead · daily · 09:00|", topical)  # a team that can't be read: no name, the list still draws
        self.assertEqual(topic_asked, [["/api/members", "a"], ["/api/members", "c"], ["/api/members", "gone"]])
        self.assertEqual(heads, ["A", "gone", "C"])  # live teams first, then archived and missing ones that have some
        self.assertIn("3 automations", text)
        self.assertIn("go|A · Lead · daily · 09:00|", text)
        self.assertIn("paused|Run now|Edit|Resume|Remove", text)
        self.assertIn("C · Chief · daily · 09:00|team c is archived|", text)  # why it won't run
        self.assertIn("gone · lead · daily · 09:00|no team named gone|", text)
        self.assertEqual(runs, [False, True, True])
        self.assertEqual(opened, [[["a", "b", "d"], "3"]])  # one of a missing team can be edited: moved to a live one
        self.assertIn("Could not load: boom", failed)
        self.assertNotIn("Nothing scheduled", failed)

    def test_page_automation_name_comes_from_the_prompt(self):
        import shutil
        if not shutil.which("node"):
            self.skipTest("node not installed")
        page = page_text()
        code = page[page.index("function autoName"):page.index("function openAutomation")]
        js = "const first = s => (s || '').split('\\n')[0];" + code + """
console.log(JSON.stringify([autoName("## Check **the** `dashboard`\\nmore"), autoName("- [Sentry](http://x) sweep"), autoName("  "),
  autoName("Summarize everything that happened across the team today and post it to the channel"), autoName("x".repeat(80)).length]));"""
        out = json.loads(subprocess.run(["node", "-e", js], capture_output=True, text=True, check=True).stdout)
        self.assertEqual(out, ["Check the dashboard", "Sentry sweep", "", "Summarize everything that happened across the", 50])

    def test_schedule_queue_error_retries(self):
        from datetime import datetime
        mod = load_coteam("coteam_sched3")
        mod.core.ROOT, mod.core.HOME = self.root, self.home
        mod.use_team("main")
        patch = unittest.mock.patch.dict(os.environ, self.env)  # the drainer it starts needs the fake CLIs
        patch.start()
        self.addCleanup(patch.stop)
        for var in ("CODEX_SANDBOX", "COTEAM_MEMBER"):  # they suppress drainers
            os.environ.pop(var, None)
        mod.schedule_add("lead", "09:00", "daily", "go", datetime(2026, 11, 9, 8, 0))
        q = self.home / "queue" / "lead.jsonl"
        q.symlink_to(self.tmp / "elsewhere")  # the queue can't be opened: nothing queued, so not marked
        mod.run_schedules(datetime(2026, 11, 9, 9, 1))
        self.assertIsNone(mod.schedules()[0]["last"])
        self.assertIn("retrying next minute", self.log("lead")[-1]["text"])
        q.unlink()
        real_write = os.write
        def disk_full(fd, data):  # the whole record lands, only its newline doesn't: the retry must not make it two
            if b"[schedule] go" not in data:
                return real_write(fd, data)
            real_write(fd, data[:-1])
            raise OSError(28, "No space left on device")
        with unittest.mock.patch.object(mod.messages.os, "write", disk_full):
            mod.run_schedules(datetime(2026, 11, 9, 9, 2))
        self.assertIsNone(mod.schedules()[0]["last"])
        self.assertEqual(q.read_text(), "")  # cut back to what it was
        # queued but the drainer can't start: marked, and a later minute retries just the kick
        with unittest.mock.patch.object(mod.messages.subprocess, "Popen", unittest.mock.Mock(side_effect=OSError("fork failed"))):
            mod.run_schedules(datetime(2026, 11, 9, 9, 3))
        self.assertEqual([i["text"] for i in mod.queue_list("lead")], ["[schedule] go"])
        self.assertEqual(mod.schedules()[0]["last"], "2026-11-09")
        self.assertIn("queued, but no drainer started: fork failed", self.log("lead")[-1]["text"])
        with mod.locked("lead.run"):  # looks busy (e.g. a fire holding the lock) but no drainer runs: keep the flag
            mod.run_schedules(datetime(2026, 11, 9, 9, 4))
        self.assertTrue(mod.schedules()[0].get("kick"))
        mod.run_schedules(datetime(2026, 11, 9, 9, 5))
        self.wait_for(lambda: any(c["prompt"] == "[schedule] go" for c in self.calls_list()), "the scheduled turn")
        self.assertNotIn("kick", mod.schedules()[0])
        mod.run_schedules(datetime(2026, 11, 9, 9, 6))
        time.sleep(0.5)
        self.assertEqual(len(self.calls_list()), 1)  # no second copy
        # a gone member is not retried every minute
        self.coteam("hire", "rita", "--role", "x")
        mod.schedule_add("rita", "09:00", "daily", "hi", datetime(2026, 11, 9, 8, 0))
        self.coteam("fire", "rita")
        mod.run_schedules(datetime(2026, 11, 9, 9, 7))
        self.assertEqual(mod.schedules()[1]["last"], "2026-11-09")

    def test_schedules(self):
        from datetime import datetime
        mod = load_coteam("coteam_sched")
        mod.core.ROOT = self.root
        mod.use_team("main")
        patch = unittest.mock.patch.dict(os.environ, self.env)  # the drainers it starts need the fake CLIs
        patch.start()
        os.environ.pop("CODEX_SANDBOX", None)  # it suppresses drainers
        self.addCleanup(patch.stop)
        # validation: member, time, days, text
        self.coteam("schedule", "add", "ghost", "--at", "09:00", "hi", ok=False)
        for bad in ("9:00", "24:00", "09:60", "noon"):
            self.coteam("schedule", "add", "lead", "--at", bad, "hi", ok=False)
        self.coteam("schedule", "add", "lead", "--at", "09:00", "--days", "someday", "hi", ok=False)
        self.coteam("schedule", "add", "lead", "--at", "09:00", "  ", ok=False)
        self.coteam("schedule", "rm", "nope", ok=False)
        sid = self.coteam("schedule", "add", "lead", "--at", "09:00", "--days", "mon-fri", "check", "Sentry").stdout.split()[1].rstrip(":")
        self.assertIn("check Sentry", self.coteam("schedule", "ls").stdout)
        sc = {**mod.schedules()[0], "last": None}  # the CLI added it at the real time of day
        mon, sat = datetime(2026, 11, 9, 8, 59), datetime(2026, 11, 14, 10, 0)  # 2026-11-09 is a Monday
        self.assertFalse(mod.schedule_due(sc, mon))  # too early
        self.assertTrue(mod.schedule_due(sc, mon.replace(hour=9, minute=0)))
        self.assertTrue(mod.schedule_due(sc, mon.replace(hour=17)))  # catch-up later the same day
        self.assertFalse(mod.schedule_due(sc, sat))  # not a listed day
        self.assertFalse(mod.schedule_due({**sc, "last": "2026-11-09"}, mon.replace(hour=17)))  # already ran today
        self.assertTrue(mod.schedule_due({**sc, "last": "2026-11-06"}, mon.replace(hour=17)))  # earlier days aren't replayed, just today runs
        self.assertEqual(mod.check_days("sat-mon,wed"), {5, 6, 0, 2})
        # added after its time today: it waits for the next listed day instead of firing at once
        late = mod.schedule_add("lead", "09:00", "mon-fri", "late", mon.replace(hour=15))
        early = mod.schedule_add("lead", "09:00", "mon-fri", "early", mon)
        wkend = mod.schedule_add("lead", "09:00", "mon-fri", "weekend", sat)
        last = {x["id"]: x["last"] for x in mod.schedules()}
        self.assertEqual((last[late], last[early], last[wkend]), ("2026-11-09", None, None))
        for x in (late, early, wkend):
            mod.schedule_rm(x)
        # end to end: delivered once, even if checked again; an archived team is skipped
        self.coteam("new-team", "other")
        self.coteam("--team", "other", "schedule", "add", "lead", "--at", "00:00", "other team")
        mod.run_schedules(mon.replace(hour=9, minute=1))
        mod.run_schedules(mon.replace(hour=9, minute=2))
        self.wait_for(lambda: len(self.calls_list()) == 2, "both teams' turns")
        time.sleep(0.5)
        self.assertEqual(len(self.calls_list()), 2)
        self.assertEqual([e["text"] for e in self.log("lead") if e["from"] == "you"], ["[schedule] check Sentry"])
        self.assertEqual(json.loads((self.root / "automations.json").read_text())[0]["last"], "2026-11-09")
        # archived teams don't run
        self.coteam("--team", "other", "schedule", "add", "lead", "--at", "00:00", "later")
        self.wait_idle("lead", self.root / "teams" / "other")
        self.coteam("archive", "other")
        n = len(self.calls_list())
        mod.run_schedules(datetime(2026, 11, 10, 12, 0))
        self.wait_for(lambda: len(self.calls_list()) > n, "main's turn on the next day")
        time.sleep(0.5)
        self.assertEqual(len(self.calls_list()), n + 1)
        self.coteam("schedule", "rm", sid)
        self.assertNotIn(sid, self.coteam("schedule", "ls").stdout)

    def test_an_automation_of_a_turned_off_assistant_says_so(self):
        self.coteam("new-team", "assistant")
        self.coteam("new-team", "other")
        for team in ("assistant", "other"):
            self.coteam("--team", team, "schedule", "add", "lead", "--at", "09:00", f"hi {team}")
            self.coteam("archive", team)
        mod = load_coteam("coteam_mod_off")
        mod.core.ROOT, mod.core.HOME = self.root, self.home
        mod.use_team("main")
        self.assertEqual({x["text"]: x["error"] for x in mod.schedules()}, {"hi assistant": "the assistant is turned off", "hi other": "team other is archived"})

    def test_schedule_pause(self):
        from datetime import datetime
        mod = load_coteam("coteam_pause")
        mod.core.ROOT = self.root
        mod.use_team("main")
        mon = datetime(2026, 11, 9, 8, 0)  # a Monday
        sid = mod.schedule_add("lead", "09:00", "mon,tue", "ping", mon)
        self.assertFalse(mod.schedules()[0]["paused"])
        self.coteam("schedule", "pause", sid)
        self.assertIn("PAUSED", self.coteam("schedule", "ls").stdout)
        n = len(self.calls_list())
        mod.run_schedules(mon.replace(hour=9, minute=5))  # paused: nothing sent, nothing marked
        self.assertIsNone(mod.schedules()[0]["last"])
        self.assertEqual(len(self.calls_list()), n)
        mod.schedule_pause(sid, False, mon.replace(hour=12))  # resumed after today's time: today counts as done
        sc = mod.schedules()[0]
        self.assertEqual((sc["paused"], sc["last"]), (False, "2026-11-09"))
        self.assertNotIn("PAUSED", self.coteam("schedule", "ls").stdout)
        self.assertFalse(mod.schedule_due(sc, mon.replace(hour=13)))
        self.assertTrue(mod.schedule_due(sc, datetime(2026, 11, 10, 9, 0)))  # next listed day runs
        # resumed before its time: still due today
        mod.schedule_pause(sid, True)
        mod.schedule_pause(sid, False, datetime(2026, 11, 10, 8, 0))
        self.assertTrue(mod.schedule_due(mod.schedules()[0], datetime(2026, 11, 10, 9, 0)))
        # resuming one that isn't paused changes nothing: a pending late run stays pending
        mod.edit_schedules(lambda lst: lst[0].update(last=None))
        mod.schedule_pause(sid, False, datetime(2026, 11, 11, 12, 0))
        self.assertIsNone(mod.schedules()[0]["last"])
        mod.schedule_pause(sid, True)
        # API validation (the server stays quiet: it checks schedules only once a minute, and this one is paused)
        self.background_api()
        self.assertEqual(self.post("/api/schedule-pause", {"id": sid, "paused": True}), (200, {"ok": True}))
        self.assertIs(self.get_json("/api/schedules?team=main")[0]["paused"], True)
        for body in ({"id": "nope", "paused": True}, {"id": sid, "paused": "yes"}, {"id": sid}):
            self.assertEqual(self.post("/api/schedule-pause", body)[0], 400)
        self.assertIs(self.get_json("/api/schedules?team=main")[0]["paused"], True)
        self.coteam("schedule", "pause", "nope", ok=False)
        self.coteam("schedule", "resume", sid)
        self.assertIs(self.get_json("/api/schedules?team=main")[0]["paused"], False)
        mod.schedule_rm(sid)

    def test_schedule_run(self):
        mod = load_coteam("coteam_srun")
        mod.core.ROOT = self.root
        mod.use_team("main")
        self.coteam("hire", "rita", "--role", "r")
        sid, gone = mod.schedule_add("lead", "09:00", "daily", "ping"), mod.schedule_add("rita", "09:00", "daily", "x")
        mod.edit_schedules(lambda lst: lst[0].update(last="2026-01-01", paused=True))
        self.background_api()
        sent = lambda: [c for c in self.calls_list() if c["member"] == "lead" and "[schedule] ping" in json.dumps(c)]  # rita's turn quotes it too
        self.assertEqual(self.post("/api/schedule-run", {"id": sid}), (200, {"ok": True, "to": "lead", "started": True, "team": "main"}))
        self.wait_for(lambda: len(sent()) == 1, "the run")
        self.assertEqual([e for e in self.log("lead") if "[schedule] ping" in e.get("text", "")][0]["from"], "you")
        self.assertIn("sent to lead", self.coteam("schedule", "run", sid).stdout)
        self.wait_for(lambda: len(sent()) == 2, "the CLI run")
        self.assertEqual((mod.schedules()[0]["last"], mod.schedules()[0]["paused"]), ("2026-01-01", True))
        # run by a member: sent as that member, so the answer goes back to them and not to the human
        with unittest.mock.patch.dict(self.env, {"COTEAM_MEMBER": "rita"}):
            self.coteam("schedule", "run", sid)
        self.wait_for(lambda: len(sent()) == 3, "rita's run")
        self.assertEqual([e["from"] for e in self.log("lead") if e.get("incoming") and "[schedule] ping" in e["text"]][-1], "rita")
        self.wait_for(lambda: any(e.get("incoming") and e["from"] == "lead" for e in self.log("rita")), "the answer back to rita")
        self.wait_idle("rita")  # that answer is a turn of rita's: fire below refuses a working member
        self.wait_idle("lead")  # and a drainer still up would pop the message queued below
        # no drainer starts: queued, said so, and team.json untouched
        before = (self.home / "team.json").read_text()
        with unittest.mock.patch.object(mod.messages, "kick", side_effect=OSError("no fork")):
            self.assertEqual(mod.schedule_run(sid, "you"), ("lead", False))
        self.assertEqual((self.home / "team.json").read_text(), before)
        self.assertIn("[schedule] ping", (self.home / "queue" / "lead.jsonl").read_text())
        self.coteam("fire", "rita")
        for bad, why in (("nope", "no schedule nope"), (gone, "no active member named rita")):
            status, body = self.post("/api/schedule-run", {"id": bad})
            self.assertEqual((status, body["error"]), (400, why))
        self.coteam("schedule", "run", "nope", ok=False)

    def test_schedule_topic(self):
        from datetime import datetime
        mod = load_coteam("coteam_stopic")
        mod.core.ROOT = self.root
        mod.use_team("main")
        self.coteam("hire", "rita", "--role", "r")
        runs, hers = mod.save_topic(None, "Runs", "lead"), mod.save_topic(None, "Hers", "rita")
        closed = lambda: next(t for t in mod.read_topics() if t["id"] == runs)["closed"]
        for bad in (hers, "00000000", "nope"):
            with self.assertRaisesRegex(mod.Err, "the topic isn't in"):
                mod.schedule_add("lead", "09:00", "daily", "ping", topic=bad)
        sid = mod.schedule_add("lead", "09:00", "daily", "ping", topic=runs)
        # a due run: the queue line is in the topic, and a closed one is reopened
        mod.edit_schedules(lambda lst: lst[0].update(last=None))
        mod.save_topic(runs, closed=True)
        queue = self.home / "queue" / "lead.jsonl"
        with unittest.mock.patch.object(mod.messages, "kick", side_effect=OSError("no fork")):
            mod.run_schedules(datetime(2030, 1, 7, 10, 0))
            line = json.loads(queue.read_text().splitlines()[-1])
            self.assertEqual((line["text"], line["topic"], closed()), ("[schedule] ping", runs, None))
            # validate, reopen and queue are under the topic lock: a Close waits; a failed or refused send changes nothing
            sched = sys.modules["coteam_lib.schedules"]
            send, closing = sched.send, threading.Thread(target=mod.save_topic, args=(runs,), kwargs={"closed": True})

            def close_meanwhile(*a, **kw):
                closing.start()
                closing.join(0.2)
                self.assertTrue(closing.is_alive(), "Close didn't wait for the run")
                return send(*a, **kw)
            with unittest.mock.patch.object(sched, "send", close_meanwhile):
                mod.schedule_run(sid, "you")
            closing.join()
            was = closed()
            self.assertTrue(was)
            with unittest.mock.patch.object(sched, "send", side_effect=OSError("disk full")), self.assertRaises(OSError):
                mod.schedule_run(sid, "you")
            self.assertEqual(closed(), was)
            before = queue.read_text()
            with self.assertRaisesRegex(mod.Err, "the topic isn't in"):
                mod.post("lead", "ping", topic="00000000")
            self.assertEqual(queue.read_text(), before)
            # a topic that isn't there: kept and not sent, and the list says why
            before = queue.read_text()
            mod.edit_schedules(lambda lst: lst[0].update(last=None, kick=None, topic="00000000"))
            mod.run_schedules(datetime(2030, 1, 8, 10, 0))
            sc = mod.schedules()[0]
            self.assertEqual((queue.read_text(), sc["last"], sc["next"]), (before, None, None))
            self.assertEqual(sc["error"], "the topic isn't in lead's chat; pick another or none")
        mod.edit_schedules(lambda lst: lst[0].update(paused=True))  # the server's runner leaves it alone; run-now still sends
        self.background_api()
        status, body = self.post("/api/schedule-run", {"id": sid})
        self.assertEqual(status, 400)
        self.assertEqual(body["error"], "the topic isn't in lead's chat; pick another or none")
        add = {"to": "lead", "at": "09:00", "days": "daily", "text": "x"}
        for t in (hers, 5, 0, False, [], {}):
            self.assertEqual(self.post("/api/schedule-add", {**add, "topic": t})[0], 400, t)
        listed = lambda i=sid: next(x for x in self.get_api("/api/schedules") if x["id"] == i)
        self.assertIsNone(listed(self.post("/api/schedule-add", {**add, "topic": None})[1]["id"])["topic"])
        edit = lambda **kw: self.post("/api/schedule-edit", {"id": sid, **kw})[0]
        self.assertEqual((edit(topic=runs), listed()["topic"]), (200, runs))
        self.assertEqual((edit(to="rita"), edit(topic=hers), edit(topic=5)), (400, 400, 400))  # the kept topic isn't rita's
        self.assertEqual((edit(to="rita", topic=hers), edit(text="ping"), listed()["topic"]), (200, 200, hers))
        for none in (None, ""):
            self.assertEqual((edit(topic=hers), edit(topic=none), listed()["topic"]), (200, 200, None))
        self.assertEqual((edit(to="lead", topic=runs), listed()["topic"]), (200, runs))
        # run now: into the topic, reopened; a member of another team running it doesn't lose the topic
        mod.save_topic(runs, closed=True)
        got = lambda frm: [e.get("topic") for e in self.log("lead") if e.get("incoming") and e["from"] == frm and "[schedule] ping" in e["text"]]
        self.assertEqual(self.post("/api/schedule-run", {"id": sid})[0], 200)
        self.wait_for(lambda: got("you")[-1:] == [runs], "the run")
        self.assertIsNone(closed())
        self.coteam("new-team", "Other")
        self.coteam("--team", "other", "hire", "olga", "--role", "x")
        with unittest.mock.patch.dict(self.env, {"COTEAM_MEMBER": "olga", "COTEAM_TEAM": "other"}):
            self.coteam("schedule", "run", sid)
        self.wait_for(lambda: got("olga@other") == [runs], "olga's run")
        # CLI
        self.coteam("schedule", "edit", sid, "--to", "rita", ok=False)
        self.coteam("schedule", "edit", sid, "--to", "rita", "--topic", "")
        self.assertIsNone(listed()["topic"])
        self.assertIn("the topic isn't in", self.coteam("--team", "main", "schedule", "add", "lead", "--at", "09:00", "--topic", hers, "x", ok=False).stderr)
        out = self.coteam("--team", "main", "schedule", "add", "lead", "--at", "09:00", "--topic", runs, "x").stdout
        self.assertEqual(listed(out.split()[1].rstrip(":"))["topic"], runs)
        # ls: the topic by name, and why a broken one won't run; a gone topic or another member's shows its id
        for bad in ("00000000", hers):
            mod.edit_schedules(lambda lst: next(x for x in lst if x["id"] == sid).update(topic=bad, to="lead"))
            lines = {line.split()[0]: line for line in self.coteam("--team", "main", "schedule", "ls").stdout.splitlines()}
            self.assertTrue(lines[sid].endswith(f"[topic: {bad}]  ERROR: the topic isn't in lead's chat; pick another or none"), lines[sid])
        self.assertTrue(lines[out.split()[1].rstrip(":")].endswith("x  [topic: Runs]"), lines)

    def test_schedule_next_run(self):
        from datetime import datetime
        import time
        self.addCleanup(time.tzset)  # runs after the patch below is undone (cleanups: last first)
        zone = unittest.mock.patch.dict(os.environ, {"TZ": "Europe/Berlin"})
        zone.start()
        self.addCleanup(zone.stop)
        time.tzset()
        self.env["TZ"] = "Europe/Berlin"
        mod = load_coteam("coteam_snext")
        mod.core.ROOT = self.root
        mod.use_team("main")
        thu = datetime(2026, 11, 12, 12, 0)  # a Thursday
        nxt = lambda at_time=thu: mod.schedules(at_time)[0]["next"]
        sid = mod.schedule_add("lead", "15:00", "daily", "go", thu)
        self.assertEqual(nxt(), "2026-11-12T15:00+01:00")  # still ahead today
        self.assertEqual(nxt(thu.replace(hour=16)), "2026-11-12T15:00+01:00")  # due, not sent yet
        mod.schedule_edit(sid, at="09:00", at_time=thu)  # added/edited past its time: today counts as done
        self.assertEqual(nxt(), "2026-11-13T09:00+01:00")
        mod.schedule_edit(sid, days="mon,wed", at_time=thu)
        self.assertEqual(nxt(), "2026-11-16T09:00+01:00")  # the next Monday
        mod.schedule_edit(sid, days="thu", at_time=thu)
        self.assertEqual(nxt(), "2026-11-19T09:00+01:00")  # done today: a week on
        self.assertEqual(nxt(thu.replace(month=10, day=23)), "2026-10-29T09:00+01:00")  # asked in summer time: the offset is that day's
        self.assertEqual(nxt(thu.replace(month=10, day=16)), "2026-10-22T09:00+02:00")
        mod.schedule_pause(sid, True)
        self.assertIsNone(nxt())
        self.background_api()
        self.assertIsNone(self.get_json("/api/schedules?team=main")[0]["next"])
        self.assertEqual(self.post("/api/schedule-pause", {"id": sid, "paused": False})[0], 200)
        self.assertRegex(self.get_json("/api/schedules?team=main")[0]["next"], r"^\d{4}-\d\d-\d\dT09:00\+0[12]:00$")

    def test_schedule_next_is_null_when_it_would_never_be_sent(self):
        from datetime import datetime
        mod = load_coteam("coteam_snever")
        mod.core.ROOT = self.root
        mod.use_team("main")
        thu = datetime(2026, 11, 12, 12, 0)
        mod.schedule_add("lead", "15:00", "daily", "go", thu)
        good = mod.schedules(thu)[0]
        at = datetime(2026, 11, 12, 15, 0).astimezone().isoformat(timespec="minutes")
        self.assertEqual(good["next"], at)
        for k, v in (("to", "ghost"), ("to", 5), ("to", None), ("text", None), ("text", 5), ("at", 5), ("days", "someday")):
            self.assertIsNone(mod.next_run({**good, k: v}, thu), (k, v))
        for k in ("id", "to", "text", "at", "days"):
            self.assertIsNone(mod.next_run({x: y for x, y in good.items() if x != k}, thu), k)
        self.coteam("hire", "rita", "--role", "x")
        mod.schedule_edit(good["id"], to="rita")
        self.assertEqual(mod.schedules(thu)[0]["next"], at)
        self.coteam("fire", "rita")
        self.assertIsNone(mod.schedules(thu)[0]["next"])
        for bad in ("0\u0662:00", "09:0\u0660", "\uff10\uff19:00"):  # non-ASCII digits: no date the page could read
            with self.assertRaises(mod.Err):
                mod.check_at(bad)

    def test_page_automation_next_run_says_today_tomorrow_or_the_date(self):
        import shutil
        if not shutil.which("node"):
            self.skipTest("node not installed")
        page = page_text()
        code = page[page.index("function nextRun"):page.index("async function drawAutomations")]
        js = "const D = Date; Date = class extends D { constructor(...a) { super(...(a.length ? a : ['2026-12-09T12:00'])); } };" + code + """
console.log(JSON.stringify(["2026-12-09T09:00+00:00", "2026-12-10T09:00+00:00", "2026-12-17T18:30+00:00", "2026-12-10T01:00+03:00"].map(nextRun)));"""
        out = json.loads(subprocess.run(["node", "-e", js], capture_output=True, text=True, check=True, env={**os.environ, "TZ": "UTC"}).stdout)
        self.assertEqual(out, ["today, 09:00", "tomorrow, 09:00", "Thu 17 Dec, 18:30", "today, 22:00"])  # the server's offset, the browser's time

    def test_page_dashboard_next_automations_soonest_first_without_paused_ones(self):
        import shutil
        if not shutil.which("node"):
            self.skipTest("node not installed")
        page = page_text()
        cut = lambda a, b: page[page.index(a):page.index(b, page.index(a))]
        js = """
let now = 0; const D = Date; Date = class extends D { constructor(...a) { super(...(a.length ? a : [now])); } static now() { return now; } };
now = D.parse("2026-12-09T12:00");
const h = (tag, p, ...k) => ({ tag, p, kids: k.flat(9).filter(x => x != null && x !== false) }), el = (tag, cls, text) => h(tag, { class: cls }, text);
const txt = n => typeof n === "string" ? n : (n.kids || []).map(txt).join("");
const all = (n, cls) => [...(n.p?.class === cls ? [n] : []), ...(n.kids || []).flatMap(k => all(k, cls))];
let card = null, swaps = 0, asked = [], list;
const dash = { contains: () => false }, document = { activeElement: null };
const $ = id => id === "v-dash" ? dash : card && { textContent: txt(card), replaceWith: c => { card = c; swaps++; } };
const api = async (url, body, t) => { asked.push(t); if (list === "boom") throw new Error("boom"); return list; };
const over = { teams: [{ id: "a", name: "A", members: [{ name: "lead", display: "Lead" }] }, { id: "b", name: "B", members: [] }, { id: "c", name: "C", archived: 1, members: [] }] };
const teamOf = id => over.teams.find(t => t.id === id);
""" + cut("const until =", "\n") + "\n" + cut("const liveIds", "\n") + "\n" + page_assistant(page) + cut("function nextRun", "async function drawAutomations") + cut("function keepFocus", "function drawRail") + cut("// Next automations:", "// What the bottom status bar shows") + """
const sc = (team, name, next, to = "lead") => ({ id: name, team, name, to, next });
const rows = () => all(card, "nx").map(txt), notes = () => all(card, "muted").filter(n => n.tag === "p").map(txt);
(async () => {
  const out = {};
  card = nextCard(); out.loading = notes();
  list = [sc("a", "week", "2026-12-14T09:00+00:00"), sc("a", "paused", null), sc("a", "hour", "2026-12-09T09:00-05:00"), sc("a", "due", "2026-12-09T11:59+00:00", "gone"),
          sc("b", "soon", "2026-12-09T12:30+00:00"), sc("b", "tomorrow", "2026-12-10T09:00+00:00"), sc("b", "far", "2026-12-20T09:00+00:00")];
  await loadNext(); out.rows = rows(); out.asked = asked.splice(0); out.links = all(card, "nx").every(n => n.p.href === "#/automations"); out.keys = all(card, "nx").map(n => n.p["data-k"]);
  await loadNext(); now += 59e3; await loadNext(); out.early = asked.splice(0);  // not on every poll
  now += 2e3; await loadNext(); out.minute = [asked.splice(0), swaps];
  list = "boom"; now += 61e3; await loadNext(); out.failed = [rows().length, notes()];
  list = [sc("a", "paused", null)]; now += 61e3; await loadNext(); out.allPaused = [rows(), notes()];
  list = []; now += 61e3; await loadNext(); out.none = notes();
  asked.splice(0); over.teams.pop(); over.teams.pop(); await loadNext(); out.teamsChanged = asked;
  console.log(JSON.stringify(out));
})();
"""
        out = json.loads(subprocess.run(["node", "-e", js], capture_output=True, text=True, check=True, env={**os.environ, "TZ": "UTC"}).stdout)
        self.assertEqual(out["keys"], ["nx:a/due", "nx:b/soon", "nx:a/hour", "nx:b/tomorrow", "nx:a/week"])
        self.assertEqual(out["loading"], ["Loading…"])
        self.assertEqual(out["rows"], ["11:59dueto gone, Adue now", "12:30soonto lead, Bin 30 min",
                                       "14:00hourto Lead, Ain 2 h", "09:00tomorrowto lead, Bin 21 h", "Monweekto Lead, Ain 5 d"])  # 5 at most, no paused one
        self.assertEqual((out["asked"], out["links"], out["early"]), ([None], True, []))  # one request, no team
        self.assertEqual(out["minute"], [[None], 2])  # asked again; the card is replaced only when its text changed
        self.assertEqual(out["failed"], [0, ["Could not load automations"]])
        self.assertEqual(out["allPaused"], [[], ["Nothing coming up. See automations"]])
        self.assertEqual(out["none"], ["No automations yet. Create one"])
        self.assertEqual(out["teamsChanged"], [None])

    def test_page_dashboard_redraw_keeps_focus_and_a_reopened_one_drops_old_automations(self):
        import shutil
        if not shutil.which("node"):
            self.skipTest("node not installed")
        page = page_text()
        cut = lambda a, b: page[page.index(a):page.index(b, page.index(a))]
        js = """
const focused = [], node = k => ({ dataset: { k }, focus: o => focused.push([k, o.preventScroll]) });
let nodes = [node("tp:a/lead"), node("cap:a")];
const document = { activeElement: nodes[1] }, box = { contains: e => nodes.includes(e), querySelectorAll: () => nodes };
""" + cut("function keepFocus", "function drawRail") + """
keepFocus(box, () => { nodes = [node("cap:a"), node("tp:a/lead")]; });
document.activeElement = nodes[1]; keepFocus(box, () => { nodes = [node("cap:a")]; });  // gone: nothing takes focus
document.activeElement = {}; keepFocus(box, () => {});  // focus elsewhere: left alone
const plugLeave = () => {};
let topic = ""; const openChat = () => {};
let view = "automations", tab = "chat", team = null, flash = "", current = null, journalTeam, artTeam, nextDue = 9, nextGot = ["old"], over = {}, seenAtDraw;
const location = { hash: "#/" }, el = () => ({ classList: { toggle() {} } }), $ = el, window = { scrollTo() {} }, setTitle = () => {}, paintBlocks = () => {}, drawRail = () => {}, loadNext = () => {}, poll = f => f;
const drawDash = () => { seenAtDraw = [nextGot, nextDue]; };
""" + cut("function route() {", 'window.addEventListener("hashchange", route)') + """
route(); const reopened = seenAtDraw; nextGot = ["new"]; route();
console.log(JSON.stringify([focused, reopened, seenAtDraw[0]]));"""
        out = json.loads(subprocess.run(["node", "-e", js], capture_output=True, text=True, check=True).stdout)
        self.assertEqual(out, [[["cap:a", True]], [None, 0], ["new"]])
        dash = cut("function drawDash() {", "function drawTeams() {")
        links = re.findall(r'h\("a", \{[^\n]*?\},\s', dash)
        self.assertGreaterEqual(len(links), 6)
        for a in links:  # every link of the dashboard can keep focus
            self.assertIn('"data-k"', a)

    def test_schedule_kick_follows_its_member(self):
        from datetime import datetime
        mod = load_coteam("coteam_skick")
        mod.core.ROOT, mod.core.HOME = self.root, self.home
        mod.use_team("main")
        patch = unittest.mock.patch.dict(os.environ, self.env)
        patch.start()
        self.addCleanup(patch.stop)
        for var in ("CODEX_SANDBOX", "COTEAM_MEMBER"):
            os.environ.pop(var, None)
        self.coteam("hire", "rita", "--role", "x")
        sid = mod.schedule_add("lead", "09:00", "daily", "go", datetime(2026, 11, 9, 8, 0))
        with unittest.mock.patch.object(mod.messages.subprocess, "Popen", unittest.mock.Mock(side_effect=OSError("fork failed"))):
            mod.run_schedules(datetime(2026, 11, 9, 9, 1))
        self.assertEqual(mod.schedules()[0]["kick"], "lead")
        mod.schedule_edit(sid, to="rita")  # edited before the retry: the retry is still for lead's queued message
        self.coteam("new-team", "Other")
        mod.schedule_edit(sid, team="other", to="lead")  # and moved: the retry is still in the old team
        mod.run_schedules(datetime(2026, 11, 9, 9, 2))
        self.wait_for(lambda: any(c["prompt"] == "[schedule] go" for c in self.calls_list()), "lead's turn")
        self.assertNotIn("kick", mod.schedules()[0])
        self.assertEqual([e["text"] for e in self.log("rita") if e["from"] == "you"], [])
        self.assertFalse((self.root / "teams" / "other" / "queue" / "lead.jsonl").exists())

    def test_schedule_edit(self):
        from datetime import datetime
        mod = load_coteam("coteam_sedit")
        mod.core.ROOT = self.root
        mod.use_team("main")
        mon = datetime(2026, 11, 9, 8, 0)  # a Monday
        sid = mod.schedule_add("lead", "09:00", "mon-fri", "ping", mon)
        for kw in ({"to": "ghost"}, {"at": "9:00"}, {"at": "25:00"}, {"days": "someday"}, {"text": "  "}):
            with self.assertRaises(mod.Err):
                mod.schedule_edit(sid, **kw)
        with self.assertRaises(mod.Err):
            mod.schedule_edit("nope", text="x")
        self.assertEqual({k: mod.schedules()[0][k] for k in ("to", "at", "days", "text")}, {"to": "lead", "at": "09:00", "days": "mon-fri", "text": "ping"})
        mod.schedule_edit(sid, text="pong", at_time=mon)  # only the given key changes
        sc = mod.schedules()[0]
        self.assertEqual((sc["text"], sc["at"], sc["days"], sc["last"]), ("pong", "09:00", "mon-fri", None))
        mod.schedule_edit(sid, at="07:00", at_time=mon.replace(hour=12))  # new time already past today: no instant fire
        self.assertEqual(mod.schedules()[0]["last"], "2026-11-09")
        self.assertFalse(mod.schedule_due(mod.schedules()[0], mon.replace(hour=13)))
        mod.edit_schedules(lambda lst: lst[0].update(last=None))
        mod.schedule_edit(sid, at="18:00", days="MON,Tue", at_time=mon.replace(hour=12))  # still ahead today: runs today
        sc = mod.schedules()[0]
        self.assertEqual((sc["days"], sc["last"]), ("mon,tue", None))
        self.assertTrue(mod.schedule_due(sc, mon.replace(hour=18)))
        # already run today (last = today): moving the time later doesn't clear it, so it can't fire twice
        mod.schedule_edit(sid, at="09:00", at_time=mon.replace(hour=8))
        mod.edit_schedules(lambda lst: lst[0].update(last="2026-11-09"))
        mod.schedule_edit(sid, at="18:00", at_time=mon.replace(hour=12))
        self.assertEqual(mod.schedules()[0]["last"], "2026-11-09")
        self.assertFalse(mod.schedule_due(mod.schedules()[0], mon.replace(hour=18)))
        mod.edit_schedules(lambda lst: lst[0].update(last=None))
        mod.schedule_edit(sid, at="18:00", days="MON,Tue", at_time=mon.replace(hour=12))
        # API and CLI
        self.background_api()
        self.assertEqual(self.post("/api/schedule-edit", {"id": sid, "text": "api", "at": "23:59"}), (200, {"ok": True}))
        for body in ({"id": sid, "name": 5}, {"id": sid, "text": False}, {"id": sid, "to": ["lead"]}, {"id": sid, "at": 930}, {"id": sid, "days": 1}):
            self.assertEqual(self.post("/api/schedule-edit", body)[0], 400)
        self.assertEqual(self.get_json("/api/schedules?team=main")[0]["text"], "api")
        sc = self.get_json("/api/schedules?team=main")[0]
        self.assertEqual((sc["text"], sc["at"], sc["to"]), ("api", "23:59", "lead"))
        for body in ({"id": "nope", "text": "x"}, {"id": sid, "at": "bad"}, {"id": sid, "to": "ghost"}, {"id": sid, "text": " "}, {"id": sid, "days": "x"}):
            self.assertEqual(self.post("/api/schedule-edit", body)[0], 400)
        self.coteam("schedule", "edit", sid, "--at", "23:58", "--days", "daily", "--to", "lead", "--text", "cli text")
        sc = mod.schedules()[0]
        self.assertEqual((sc["at"], sc["days"], sc["text"]), ("23:58", "daily", "cli text"))
        self.coteam("schedule", "edit", sid, "--at", "bad", ok=False)
        self.coteam("schedule", "edit", "nope", "--text", "x", ok=False)
        self.coteam("schedule", "edit", sid, "--text", "- Check Sentry")
        self.assertEqual(mod.schedules()[0]["text"], "- Check Sentry")
        self.coteam("schedule", "edit", sid, "--at", "23:57", "--text=-x y")
        self.assertEqual((mod.schedules()[0]["at"], mod.schedules()[0]["text"]), ("23:57", "-x y"))
        self.coteam("schedule", "edit", sid, "stray", ok=False)

    def test_automations_store(self):
        from datetime import datetime
        mod = load_coteam("coteam_autostore")
        mod.core.ROOT = self.root
        self.coteam("new-team", "Other")
        self.coteam("--team", "other", "hire", "olga", "--role", "x")
        old = {"main": [{"id": "abc123", "to": "lead", "at": "09:00", "days": "daily", "text": "one", "last": "2026-11-09", "paused": True, "kick": "lead"},
                        {"id": "def456", "to": "lead", "at": "10:00", "days": "mon", "text": "two", "last": None, "paused": True}],
               "other": [{"id": "abc123", "to": "olga", "at": "11:00", "days": "daily", "text": "three", "last": None, "name": "Three"}]}
        for t, lst in old.items():  # where older code kept them
            f = self.root / "teams" / t / "team.json"
            f.write_text(json.dumps({**json.loads(f.read_text()), "schedules": lst}))
        store = self.root / "automations.json"
        # migration: a crash before the store is written migrates nothing, so the next use starts over
        sched = sys.modules["coteam_lib.schedules"]
        with unittest.mock.patch.object(sched, "write_json", side_effect=OSError("disk full")), self.assertRaises(OSError):
            mod.schedules()
        self.assertFalse(store.exists())
        self.assertIn("schedules", json.loads((self.home / "team.json").read_text()))
        # two processes at once: one migrates, the other finds the store; ls lists the current team's
        procs = [subprocess.Popen([sys.executable, str(COTEAM), "--team", "main", "schedule", "ls"], env=self.env, stdout=subprocess.PIPE, text=True) for _ in range(2)]
        for out in [p.communicate(timeout=30)[0] for p in procs]:
            self.assertEqual([ln.split()[-1] for ln in out.splitlines()], ["one", "two"])
        self.assertEqual([p.returncode for p in procs], [0, 0])
        got = {x["text"]: x for x in json.loads(store.read_text())}
        self.assertEqual(sorted(got), ["one", "three", "two"])
        self.assertEqual(got["one"], {**old["main"][0], "team": "main"})  # id, paused, last (and a pending kick) kept
        self.assertEqual(got["two"]["id"], "def456")
        three = got["three"]["id"]
        self.assertNotIn(three, ("abc123", "def456"))  # the clash got a new id
        self.assertEqual({**got["three"], "id": "abc123"}, {**old["other"][0], "team": "other"})
        before = store.read_text()
        mod.schedules()  # migrated once
        self.assertEqual(store.read_text(), before)
        for t in old:  # the old lists are gone, so an old coteam still running stops sending them
            info = json.loads((self.root / "teams" / t / "team.json").read_text())
            self.assertEqual((info.get("schedules"), "name" in info), (None, True))
        # a move checks the member in the new team; anything wrong changes nothing
        self.coteam("--team", "main", "hire", "rita", "--role", "x")
        for kw in ({"team": "other", "to": "rita"}, {"team": "nowhere"}, {"team": "other", "to": "olga", "at": "9:00"}, {"team": "bad/name"}):
            with self.assertRaises(mod.Err):
                mod.schedule_edit("abc123", **kw)
        self.assertEqual(store.read_text(), before)
        mon = datetime(2026, 11, 9, 12, 0)
        mod.schedule_edit("abc123", team="Other", to="olga", at_time=mon)
        moved = next(x for x in mod.schedules() if x["id"] == "abc123")
        self.assertEqual({k: moved[k] for k in ("team", "to", "at", "days", "text", "paused", "last", "error")},
                         {"team": "other", "to": "olga", "at": "09:00", "days": "daily", "text": "one", "paused": True, "last": "2026-11-09", "error": None})
        self.assertEqual(moved["kick"], {"team": "main", "who": "lead"})  # a message queued in the old team is retried there
        self.assertFalse(mod.schedule_due(moved, mon.replace(hour=13)))  # done today: not sent again after the move
        # the CLI: edit --team, under the global --team
        self.assertEqual(self.coteam("--team", "other", "schedule", "ls").stdout.count("\n"), 2)
        self.coteam("--team", "other", "schedule", "edit", "abc123", "--team", "lead-team", ok=False)
        self.coteam("--team", "other", "schedule", "edit", "abc123", "--team", "main", "--to", "lead")
        self.assertIn("one", self.coteam("--team", "main", "schedule", "ls").stdout)
        # an archived team's automation is listed with why it won't run, skipped by the runner and kept
        self.coteam("archive", "other")
        mod.run_schedules(datetime(2026, 11, 10, 11, 30))
        lst = {x["text"]: x for x in mod.schedules()}
        self.assertEqual((lst["three"]["error"], lst["three"]["next"], lst["three"]["last"]), ("team other is archived", None, None))
        self.assertFalse((self.root / "teams" / "other" / "queue" / "olga.jsonl").exists())
        # the API isn't team-scoped: the body's team is the automation's own (an edit's: where it moves), the list is every team's or ?team='s
        self.background_api()
        self.assertEqual({x["id"]: (x["team"], x["error"]) for x in self.get_json("/api/schedules")},
                         {"abc123": ("main", None), "def456": ("main", None), three: ("other", "team other is archived")})
        self.assertEqual([x["text"] for x in self.get_json("/api/schedules?team=other")], ["three"])
        code, res = self.post("/api/schedule-edit", {"team": "other", "id": "abc123", "to": "olga"})
        self.assertEqual((code, res["error"]), (400, "team other is archived"))
        self.assertEqual(self.post("/api/schedule-edit", {"team": 5, "id": "abc123"})[0], 400)
        self.assertEqual(self.post("/api/schedule-edit", {"team": "main", "id": three, "to": "rita"}), (200, {"ok": True}))  # out of an archived team
        code, res = self.post("/api/schedule-add", {"team": "main", "to": "rita", "at": "08:00", "text": "four"})
        self.assertEqual(code, 200)
        self.assertEqual(self.post("/api/schedule-pause", {"team": "other", "id": res["id"], "paused": True}), (200, {"ok": True}))  # team ignored
        self.assertEqual({x["id"]: x["team"] for x in self.get_json("/api/schedules")}, {"abc123": "main", "def456": "main", three: "main", res["id"]: "main"})
        self.assertEqual(self.post("/api/schedule-add", {"to": "lead", "at": "08:00", "text": "x", "team": ""})[0], 400)

    def test_automations_migration_keeps_what_it_cannot_clear(self):
        mod = load_coteam("coteam_autoleft")
        mod.core.ROOT = self.root
        self.coteam("new-team", "Other")
        for t in ("main", "other"):
            f = self.root / "teams" / t / "team.json"
            f.write_text(json.dumps({**json.loads(f.read_text()), "schedules": [{"id": t, "to": "lead", "at": "09:00", "days": "daily", "text": t, "last": None}]}))
        sched = sys.modules["coteam_lib.schedules"]
        real = sched.write_json
        def fail_main(p, data, *a):
            if p == self.home / "team.json":
                raise OSError("disk full")
            real(p, data, *a)
        with unittest.mock.patch.object(sched, "write_json", fail_main):
            self.assertEqual([x["id"] for x in mod.schedules()], ["main", "other"])
        self.assertIn("schedules", json.loads((self.home / "team.json").read_text()))
        self.assertNotIn("schedules", json.loads((self.root / "teams" / "other" / "team.json").read_text()))
        self.assertEqual([x["id"] for x in mod.schedules()], ["main", "other"])  # the leftover list is never read again

    def test_automation_bad_team_json_skips_the_team(self):
        from datetime import datetime
        mod = load_coteam("coteam_autobad")
        mod.core.ROOT = self.root
        mod.use_team("main")
        patch = unittest.mock.patch.dict(os.environ, self.env)
        patch.start()
        self.addCleanup(patch.stop)
        sid = mod.schedule_add("lead", "09:00", "daily", "go", datetime(2026, 11, 9, 8, 0))
        good = (self.home / "team.json").read_text()
        for bad in ("{", "[]"):  # it may say archived: don't guess
            (self.home / "team.json").write_text(bad)
            with unittest.mock.patch.object(mod.messages, "kick") as kick:
                mod.run_schedules(datetime(2026, 11, 9, 9, 1))
            kick.assert_not_called()
            self.assertFalse((self.home / "queue" / "lead.jsonl").exists())
            got = mod.schedules()[0]
            self.assertEqual((got["error"], got["next"], got["last"]), ("team main's team.json can't be read", None, None))
            with self.assertRaises(mod.Err):
                mod.schedule_add("lead", "09:00", "daily", "no", team="main")
            with self.assertRaises(mod.Err):
                mod.schedule_run(sid, "you")
        (self.home / "team.json").write_text(good)
        with unittest.mock.patch.object(mod.messages, "kick"):
            mod.run_schedules(datetime(2026, 11, 9, 9, 2))
        self.assertIn("[schedule] go", (self.home / "queue" / "lead.jsonl").read_text())

    def test_schedule_commands_by_id_need_no_team(self):
        self.coteam("schedule", "add", "lead", "--at", "09:00", "go")
        sid = json.loads((self.root / "automations.json").read_text())[0]["id"]
        self.coteam("new-team", "Other")
        self.assertIn("no team given", self.coteam("schedule", "ls", ok=False).stderr)
        for args in (("pause",), ("resume",), ("edit", "--at", "10:00"), ("run",), ("rm",)):
            self.coteam("schedule", args[0], sid, *args[1:])
        self.assertEqual(json.loads((self.root / "automations.json").read_text()), [])
        self.wait_for(lambda: any(c["prompt"] == "[schedule] go" for c in self.calls_list()), "lead's turn")

    def test_schedule_edit_same_time_keeps_todays_run(self):
        from datetime import datetime
        mod = load_coteam("coteam_ssame")
        mod.core.ROOT = self.root
        mod.use_team("main")
        self.coteam("new-team", "Other")
        sid = mod.schedule_add("lead", "09:00", "mon-fri", "go", datetime(2026, 11, 9, 8, 0))
        late = datetime(2026, 11, 9, 9, 0, 10)  # due, and the runner hasn't been by yet
        # the page sends every field on each save, also on a move to another team
        mod.schedule_edit(sid, team="other", to="lead", at="09:00", days="Mon-Fri", text="go", at_time=late)
        got = mod.schedules()[0]
        self.assertEqual((got["team"], got["days"], got["last"]), ("other", "mon-fri", None))
        self.assertTrue(mod.schedule_due(got, late))
        for kw in ({"at": "08:00", "days": "mon-fri"}, {"at": "08:00", "days": "daily"}):  # a changed one still counts today as done
            mod.schedule_edit(sid, at_time=late, **kw)
            self.assertEqual(mod.schedules()[0]["last"], "2026-11-09", kw)
            mod.core.write_json(self.root / "automations.json", [{**mod.schedules()[0], "last": None}])

    def test_schedule_run_replies_with_the_automations_team(self):
        self.coteam("new-team", "Other")
        self.coteam("--team", "other", "schedule", "add", "lead", "--at", "09:00", "go")
        sid = json.loads((self.root / "automations.json").read_text())[0]["id"]
        self.background_api()
        # a tab opened before it moved still says main
        self.assertEqual(self.post("/api/schedule-run", {"team": "main", "id": sid}), (200, {"ok": True, "to": "lead", "started": True, "team": "other"}))
        self.wait_for(lambda: any(c["prompt"] == "[schedule] go" for c in self.calls_list()), "the turn")

    def test_schedule_name(self):
        mod = load_coteam("coteam_sname")
        mod.core.ROOT = self.root
        mod.use_team("main")
        lab = lambda text: mod.label({"text": text})
        self.assertEqual(lab("check Sentry"), "check Sentry")
        self.assertEqual(lab("## **Check** `the` > dashboard\nsecond line"), "Check the dashboard")  # markdown marks, first line only
        self.assertEqual(lab("\n\n  \n# Daily report\nmore"), "Daily report")  # blank lines first
        long = lab("summarize everything that happened in the Sentry projects overnight and report")
        self.assertEqual(long, "summarize everything that happened in the Sentry…")  # word boundary, <= 50 + ellipsis
        self.assertEqual(lab("x" * 80), "x" * 50 + "…")  # no space to cut at
        self.assertEqual(lab("a" * 50), "a" * 50)
        sid = mod.schedule_add("lead", "09:00", "daily", "# Plain *text*")
        self.assertEqual(mod.schedules()[0]["name"], "Plain text")
        self.assertNotIn("name", json.loads((self.root / "automations.json").read_text())[0])  # generated, not saved
        mod.schedule_edit(sid, name="  Morning  ")
        self.assertEqual(mod.schedules()[0]["name"], "Morning")
        mod.schedule_edit(sid, text="other")  # the saved name stays
        self.assertEqual(mod.schedules()[0]["name"], "Morning")
        mod.schedule_edit(sid, name="")  # back to the generated one
        self.assertEqual(mod.schedules()[0]["name"], "other")
        for bad in ("x" * 81, "two\nlines", "bell\x07", 5):
            with self.assertRaises(mod.Err):
                mod.schedule_edit(sid, name=bad)
            with self.assertRaises(mod.Err):
                mod.schedule_add("lead", "09:00", "daily", "t", name=bad)
        mod.schedule_edit(sid, name="x" * 80)
        mod.schedule_edit(sid, name="")
        self.assertEqual(len(mod.schedules()), 1)
        # API and CLI
        self.background_api()
        code, r = self.post("/api/schedule-add", {"to": "lead", "at": "09:00", "text": "api one", "name": "Named"})
        self.assertEqual(code, 200)
        self.assertEqual(self.post("/api/schedule-add", {"to": "lead", "at": "09:00", "text": "t", "name": "x" * 81})[0], 400)
        names = {x["id"]: x["name"] for x in self.get_json("/api/schedules?team=main")}
        self.assertEqual(names, {sid: "other", r["id"]: "Named"})
        self.assertEqual(self.post("/api/schedule-edit", {"id": sid, "name": "Edited"})[0], 200)
        self.assertEqual(self.post("/api/schedule-edit", {"id": sid, "name": "a\nb"})[0], 400)
        out = self.coteam("schedule", "add", "lead", "--at", "09:00", "--name", "From CLI", "body").stdout
        self.coteam("schedule", "edit", r["id"], "--name", "CLI edit")
        ls = self.coteam("schedule", "ls").stdout
        self.assertIn("Edited", ls)
        self.assertIn("From CLI", ls)
        self.assertIn("CLI edit", ls)
        self.coteam("schedule", "add", "lead", "--at", "09:00", "--name", "y" * 81, "body", ok=False)

    def test_schedule_claims_and_shared_lock(self):
        import threading
        from datetime import datetime
        mod = load_coteam("coteam_sched2")
        mod.core.ROOT = self.root
        mod.use_team("main")
        mon = datetime(2026, 11, 9, 10, 0)
        sid = mod.schedule_add("lead", "09:00", "daily", "go", datetime(2026, 11, 9, 8, 0))
        stale = mod.schedules()  # what a second server would have read before the first one claimed it
        sent = []
        sched = sys.modules["coteam_lib.schedules"]  # run_schedules looks send and schedules up in its own module
        with unittest.mock.patch.object(sched, "send", lambda *a, **k: sent.append(a + (k,))):
            mod.run_schedules(mon)
            with unittest.mock.patch.object(sched, "schedules", lambda: stale):
                mod.run_schedules(mon)  # stale snapshot, already claimed: no second send
            self.assertEqual(len(sent), 1)
            # sent like a human's message (no reply routing to a sender called "schedule"), labelled in the text
            self.assertEqual(sent[0][:3], ("lead", "[schedule] go", "you"))
            mod.edit_schedules(lambda lst: lst[0].update(last=None))
            mod.schedule_rm(sid)
            with unittest.mock.patch.object(mod, "schedules", lambda: stale):
                mod.run_schedules(mon)  # removed after the snapshot: no send
            self.assertEqual(len(sent), 1)
        # every team.json writer takes its lock, so two saves can't erase each other's change
        done = []
        with mod.locked("team.json"):
            for fn in (lambda: mod.apply_settings({"folder": "x"}), ):
                t = threading.Thread(target=lambda: (fn(), done.append(1)))
                t.start()
            time.sleep(0.5)
            self.assertEqual(done, [])  # waiting for the lock
        t.join(5)
        self.assertEqual(done, [1])
        info = json.loads((self.home / "team.json").read_text())
        self.assertEqual(info["folder"], "x")


if __name__ == "__main__":
    unittest.main()
