"""Turns, queues, Stop, shutdown, background tasks, drafts: python3 tests/par.py -k test_turns."""
# Before you change this, read docs/dev/tests.md and docs/dev/turns.md.
import ast

from base import *


class TurnsTest(CoteamTest):
    def test_resume_and_shutdown_skip_a_team_with_a_corrupt_roster(self):
        self.coteam("new-team", "bad")
        (self.root / "teams" / "bad" / "roster.json").write_text("{nope")
        (self.home / "queue" / "lead.jsonl").write_text(json.dumps({"from": "you", "kind": "msg", "text": "kick"}) + "\n")
        res = self.coteam("resume")
        self.assertIn("skipping team bad", res.stderr)
        self.wait_for(lambda: self.calls_list(), "the good team's turn")
        self.assertIn("skipping team bad", self.coteam("shutdown").stderr)

    def test_shutdown_and_resume(self):
        self.coteam("new-team", "other")
        other = self.root / "teams" / "other"
        pids = self.slow_turn(self.home) + self.slow_turn(other, team="other")
        for team, text in (("main", "next up"), ("other", "other next")):
            self.coteam("--team", team, "say", "lead", text)
        out = self.coteam("shutdown", COTEAM_TEAM="no-such-team").stdout  # all teams, whatever team is set
        self.assertIn("stopped 2 turn(s)", out)
        self.wait_for(lambda: not any(self.alive(p) for p in pids), "drains and CLIs to die")
        for home, text in ((self.home, "next up"), (other, "other next")):
            log = [json.loads(line) for line in (home / "logs" / "lead.jsonl").read_text().splitlines()]
            self.assertEqual((log[-1]["text"], log[-1]["outcome"]), ("stopped: app closed", "stopped"))
            self.assertEqual(json.loads((home / "queue" / "lead.jsonl").read_text())["text"], text)
        time.sleep(0.5)  # the dead drains don't pop the next message
        self.assertFalse(any(c["prompt"].endswith("next up") or c["prompt"].endswith("other next") for c in self.calls_list()))
        self.coteam("resume")
        self.wait_for(lambda: sum(c["prompt"].endswith(("next up", "other next")) for c in self.calls_list()) == 2, "the queues to run")
        self.wait_for(lambda: not (self.home / "queue" / "lead.jsonl").read_text(), "the queue to empty")
        self.assertIn("stopped 0 turn(s)", self.coteam("shutdown").stdout)  # idle: nothing to do, and quickly

    def test_late_drainer_after_shutdown_leaves_the_queue(self):
        kicked = time.time()  # a drainer kicked now but slow to start
        self.coteam("say", "lead", "late", CODEX_SANDBOX="1")  # queues without kicking
        self.coteam("shutdown")
        self.coteam("_drain", "lead", str(kicked))  # runs to completion: must return at once
        self.assertEqual(self.calls_list(), [])
        self.assertIn("late", (self.home / "queue" / "lead.jsonl").read_text())
        self.coteam("_drain", "lead", str(time.time()))  # kicked after the shutdown: runs
        self.assertTrue(any(c["prompt"].endswith("late") for c in self.calls_list()))

    def test_shutdown_refused_for_members(self):
        _, cli = self.slow_turn(self.home)
        res = self.coteam("shutdown", ok=False, COTEAM_MEMBER="rita")
        self.assertNotEqual(res.returncode, 0)
        self.assertIn("members can't run it", res.stderr)
        time.sleep(0.5)
        self.assertTrue(self.alive(cli))
        self.coteam("shutdown")

    def test_shutdown_force_kills_a_stubborn_cli(self):
        _, cli = self.slow_turn(self.home, text="SLOW stubborn")
        self.wait_for(self.calls_list, "the fake to set its handler")  # it records the call after that
        self.coteam("shutdown", COTEAM_KILL_GRACE="0.5")
        self.wait_for(lambda: not self.alive(cli), "the CLI to be force-killed")

    def test_shutdown_ignores_stale_pid_files(self):
        victim = subprocess.Popen(["sleep", "60"], start_new_session=True)  # stands in for whatever reused the pid after a reboot
        self.addCleanup(victim.wait)
        self.addCleanup(victim.kill)
        for f in ("lead.pid", "lead.drain"):
            (self.root / "teams" / ".run-main").mkdir(parents=True, exist_ok=True)
            (self.root / "teams" / ".run-main" / f).write_text(str(victim.pid))
        self.assertIn("stopped 0 turn(s)", self.coteam("shutdown").stdout)
        time.sleep(0.2)
        self.assertIsNone(victim.poll())

    def test_queue_endpoint(self):
        q = self.home / "queue"
        with socket.socket() as s:
            s.bind(("127.0.0.1", 0))
            port = s.getsockname()[1]
        server = subprocess.Popen([sys.executable, str(COTEAM), "ui", "--port", str(port)], env=self.env, stdout=subprocess.PIPE, text=True)
        self.addCleanup(server.kill)
        server.stdout.readline()

        def get(url):
            try:
                with urllib.request.urlopen(f"http://127.0.0.1:{port}{as_main(url)[0]}") as r:
                    return r.status, json.loads(r.read())
            except urllib.error.HTTPError as e:
                return e.code, json.loads(e.read())

        q.mkdir(exist_ok=True)  # seeded after startup: its resume would start a drainer that pops while we read
        (q / "lead.jsonl").write_text(
            json.dumps({"ts": "2020-01-01T00:00:00+00:00", "from": "you", "kind": "msg", "text": "<b>one</b>\nline"}) + "\n"
            + "{not json\n" + json.dumps({"from": "bob", "kind": "msg", "text": "two"}) + "\n")
        before = (q / "lead.jsonl").read_text()
        status, items = get("/api/queue/lead?team=main")
        self.assertEqual(status, 200)
        self.assertEqual([(i["from"], i["text"]) for i in items], [("you", "<b>one</b>\nline"), ("bob", "two")])  # in order, bad line skipped
        self.assertEqual(items[0]["ts"], "2020-01-01T00:00:00+00:00")
        self.assertEqual((q / "lead.jsonl").read_text(), before)  # reading changes nothing
        (q / "lead.jsonl").write_text("")
        self.assertEqual(get("/api/queue/lead?team=main"), (200, []))
        self.assertEqual(get("/api/queue/nobody?team=main")[0], 400)

    def test_latest_answer_is_the_last_result_mark_to_the_human(self):
        mod = load_coteam("coteam_mod_latest")
        mod.core.ROOT, mod.core.HOME = self.root, self.home
        mod.use_team("main")
        p = self.home / "logs" / "lead.jsonl"
        p.parent.mkdir(exist_ok=True)
        mark = lambda to, **more: {"ts": "t", "from": "lead", "kind": "result", "text": "x", "to": to, **more}  # noqa: E731
        self.assertIsNone(mod.latest_answer("lead"))  # no log
        for rows, want in (([mark("you", answer="0123456789ab")], "0123456789ab"),
                           ([mark("you", answer="0123456789ab"), mark("rita", answer="ba9876543210")], "0123456789ab"),  # to a member: no answer to the human
                           ([mark("you", answer="0123456789ab"), mark("you")], None),  # the latest has no id (an older coteam's)
                           ([mark("you", answer="0123456789ab"), {"ts": "t", "from": "lead", "kind": "msg", "text": "said on"}], "0123456789ab"),
                           ([mark("you", answer="0123456789AB")], None), ([mark("you", answer=["0123456789ab"])], None)):
            p.write_text("".join(json.dumps(r) + "\n" for r in rows))
            self.assertEqual(mod.latest_answer("lead"), want, rows)

    def test_queue_drop(self):
        mod = load_coteam("coteam_mod_drop")
        mod.core.ROOT, mod.core.HOME = self.root, self.home
        mod.use_team("main")
        q = self.home / "queue" / "lead.jsonl"
        q.parent.mkdir(exist_ok=True)
        rows = [{"ts": f"t{i}", "from": f, "kind": "msg", "text": x} for i, (f, x) in enumerate([("you", "same"), ("bob", "other"), ("you", "same"), ("you", "last")])]
        q.write_text("".join(json.dumps(r) + "\n" for r in rows))
        left = lambda: [json.loads(l)["ts"] for l in q.read_text().splitlines()]  # noqa: E731
        mod.drop("lead", "", "t2", "you", "same")  # same text, other ts: only that one goes
        self.assertEqual(left(), ["t0", "t1", "t3"])
        with self.assertRaises(mod.Err):
            mod.drop("lead", "", "t2", "you", "same")
        with self.assertRaises(mod.Err):
            mod.drop("lead", "", "t1", "you", "other")  # wrong sender
        self.assertEqual(mod.pop("lead")["ts"], "t0")  # interleaved with pop: nothing lost or doubled
        mod.drop("lead", "", "t3", "you", "last")
        self.assertEqual(left(), ["t1"])
        self.assertEqual(mod.pop("lead")["ts"], "t1")
        last = json.loads((self.home / "logs" / "lead.jsonl").read_text().splitlines()[-1])
        self.assertEqual((last["from"], last["text"]), ("coteam", "removed from queue (you): last"))
        q.write_text(json.dumps({"from": "you", "kind": "msg", "text": "no ts"}) + "\n")  # old lines have no ts
        mod.drop("lead", "", "", "you", "no ts")
        self.assertEqual(q.read_text(), "")

    def test_queue_drop_notice_shows_file_names(self):
        import base64
        mod = load_coteam("coteam_qnames")
        mod.core.ROOT, mod.core.HOME = self.root, self.home
        mod.use_team("main")
        files = [{"name": n, "data": base64.b64encode(b"x").decode()} for n in ("dash-board.png", "log.txt")]
        typed = "see\n\nAttached files:\n- /tmp/notes.txt"  # not an upload: left as typed
        stamped = "x\n\nAttached files:\n- /tmp/20261210-120000-abcdef-notes.txt"  # stamped, but not under uploads/
        odd = "hi\n\nAttached files:\n- /t/uploads/lead\u2028x/20261210-120000-abcdef-a.txt"  # U+2028 is no line break here
        for text, want in ((mod.attach("lead", "look at this", files), "look at this [dash-board.png, log.txt]"),
                           (stamped, " ".join(stamped.split())), (odd, "hi [a.txt]"),
                           (mod.attach("lead", "", files[:1]), "[dash-board.png]"),
                           (mod.attach("lead", "y" * 300, files[1:]), "y" * 200 + "… [log.txt]"),
                           (typed, " ".join(typed.split())), ("z" * 300, "z" * 200 + "…"), ("z" * 200, "z" * 200),
                           ("fix:\n\n```py\n\tx = 1\n```\u2028| a |", "fix: ```py x = 1 ``` | a |"),
                           ("row one\n" * 40, ("row one " * 25) + "…"),
                           ("hi\n\nAttached files:\n- /t/uploads/lead/20261210-120000-abcdef-a\rb\u2028c.txt", "hi [a b c.txt]")):
            with unittest.mock.patch.object(mod.messages, "kick"):
                mod.send("lead", text, "you")
            e = mod.queue_list("lead")[0]
            mod.drop("lead", e["id"], e["ts"], e["from"], e["text"])
            last = json.loads((self.home / "logs" / "lead.jsonl").read_text().splitlines()[-1])
            self.assertEqual(last["text"], "removed from queue (you): " + want)

    def test_queue_drop_by_id_and_fired(self):
        mod = load_coteam("coteam_mod_drop2")
        mod.core.ROOT, mod.core.HOME = self.root, self.home
        mod.use_team("main")
        self.coteam("hire", "rita", "--role", "x")
        q = self.home / "queue" / "rita.jsonl"
        with unittest.mock.patch.object(mod.messages, "kick"):
            mod.send("rita", "same", frm="you")
            mod.send("rita", "same", frm="you")
        first, second = [i["id"] for i in mod.queue_list("rita")]
        self.assertNotEqual(first, second)
        mod.pop("rita")  # the first starts; its Remove button is stale
        with self.assertRaises(mod.Err):
            mod.drop("rita", first, "", "you", "same")
        self.assertEqual([i["id"] for i in mod.queue_list("rita")], [second])
        mod.drop("rita", second, "", "bob", "wrong text")  # the id decides; the notice names what was really removed
        self.assertEqual(json.loads((self.home / "logs" / "rita.jsonl").read_text().splitlines()[-1])["text"], "removed from queue (you): same")
        with unittest.mock.patch.object(mod.messages, "kick"):
            mod.send("rita", "same", frm="you")
        second = mod.queue_list("rita")[0]["id"]
        self.coteam("fire", "rita")
        with self.assertRaises(mod.Err):  # a drop after fire must not recreate the queue
            mod.drop("rita", second, "", "you", "same")
        self.assertFalse(q.exists())

    def test_a_busy_probe_does_not_turn_away_a_drainer(self):
        mod, _ = self.in_process()
        rmod = sys.modules["coteam_lib.roster"]
        self.coteam("say", "lead", "hi", CODEX_SANDBOX="1")  # queued, no drainer
        with mod.locked("lead.run", shared=True):  # another probe
            self.assertFalse(mod.busy("lead"))

        # a probe holds the run lock; it lets go only once the drainer has found it taken and waits
        probe = mod.locked("lead.run")
        probe.__enter__()
        held = [probe]
        def release(_):
            if held:
                held.pop().__exit__(None, None, None)
        with unittest.mock.patch.dict(os.environ, self.env), unittest.mock.patch.object(rmod.time, "sleep", release):
            mod.drain("lead")
        self.assertFalse(held, "never waited for the lock")
        self.assertEqual([c["prompt"] for c in self.calls_list()], ["hi"])
        # a holder that stays (a real drainer) still makes a second one give up, and its message stays queued
        self.coteam("say", "lead", "later", CODEX_SANDBOX="1")
        with mod.locked("lead.run"), unittest.mock.patch.object(sys.modules["coteam_lib.turns"], "PROBE_WAIT", 0.05):
            mod.drain("lead")
        self.assertEqual(mod.queued("lead"), 1)
        # one from before a shutdown that gets the lock while halt() is at work leaves the turn's pid file to it
        turns = sys.modules["coteam_lib.turns"]
        turns.run_file("lead.pid").write_text("12345\n")
        mod.write_safe(self.root / "shutdown", str(time.time()))
        mod.drain("lead", "1")
        self.assertTrue(turns.run_file("lead.pid").exists())


    def halting(self, mod, turns):
        """A turn's CLI and its drain (stand-ins), recorded as a running drainer would: (pid file, CLI)."""
        pidfile, cli, drain = mod.run_file("lead.pid"), self.cli_stand_in(), self.cli_stand_in()
        pidfile.write_text(f"{cli.pid}\n{turns.started(cli.pid)}")
        mod.run_file("lead.drain").write_text(str(drain.pid))
        return pidfile, cli


    def test_halt_reads_the_turns_pid_file_once(self):
        mod, turns = self.in_process()
        pidfile, cli = self.halting(mod, turns)
        real = Path.read_text

        def read_text(p, *a, **kw):
            text = real(p, *a, **kw)
            if p == pidfile:  # gone right after one read
                p.unlink()
            return text
        with unittest.mock.patch.object(Path, "read_text", read_text), contextlib.redirect_stderr(None):
            got = mod.halt("lead")
        self.assertIsNotNone(got)  # checked by its start time, so shutdown can KILL it if it ignores the TERM
        self.assertEqual(cli.wait(timeout=5), -signal.SIGTERM)


    def test_halt_leaves_a_later_drainers_turn_alone(self):
        mod, turns = self.in_process()
        pidfile, _ = self.halting(mod, turns)
        later, real = self.cli_stand_in(), turns.locked
        record = f"{later.pid}\n{turns.started(later.pid)}"

        @contextlib.contextmanager
        def locked(name, *a, **kw):
            with real(name, *a, **kw) as got:
                yield got
            if name == "lead.queue":  # a drainer that waited for the run lock records its turn as soon as halt() lets go
                pidfile.write_text(record)
        with unittest.mock.patch.object(sys.modules["coteam_lib.stop"], "locked", locked), contextlib.redirect_stderr(None):
            mod.halt("lead")
        self.assertEqual(pidfile.read_text() if pidfile.exists() else None, record)  # Stop can still find it

    def test_halt_sees_a_cli_recorded_after_its_read(self):
        mod, turns = self.in_process()
        with unittest.mock.patch.object(mod.messages, "kick"):
            mod.send("lead", "hi", frm="you")
        reached, go, pidfile = self.home / "reached", self.home / "go", mod.run_file("lead.pid")
        # a drainer that waits, its CLI started, until halt() has read .pid
        code = ("import importlib, os, runpy, sys, time; sys.path.insert(0, os.path.dirname(sys.argv[1])); "
                "t = importlib.import_module('coteam_lib.turns'); real, reached, go = t.started, sys.argv[2], sys.argv[3]\n"
                "def started(pid):\n open(reached, 'w').close()\n while not os.path.exists(go): time.sleep(0.01)\n return real(pid)\n"
                "t.started = started; sys.argv = [sys.argv[1], '_drain', 'lead']; runpy.run_path(sys.argv[0], run_name='__main__')")
        drainer = subprocess.Popen([sys.executable, "-c", code, str(COTEAM), str(reached), str(go)], env=self.env)
        self.addCleanup(lambda: (drainer.poll() is None and drainer.kill(), drainer.wait()))
        self.wait_for(reached.exists, "the drainer between its CLI's start and its record")
        real = turns.read_turn

        def read_turn(p):  # nothing on record yet; the drainer goes on right after this read
            got = real(p)
            go.touch()
            end = time.monotonic() + 1
            while not pidfile.exists() and time.monotonic() < end:  # it records now, if nothing holds it off
                time.sleep(0.01)
            return got
        with unittest.mock.patch.object(sys.modules["coteam_lib.stop"], "read_turn", read_turn):
            mod.halt("lead")
        drainer.wait(timeout=5)
        self.wait_for(self.calls_list, "the CLI's exit")
        self.assertEqual([c["prompt"] for c in self.calls_list()], [""])  # never prompted: stdin closed with the drainer

    def test_send_never_reopens_the_queue(self):
        import threading
        mod = load_coteam("coteam_mod_fifo")
        mod.core.ROOT, mod.core.HOME = self.root, self.home
        mod.use_team("main")
        q = self.home / "queue" / "lead.jsonl"
        q.write_text(json.dumps({"id": "a", "from": "you", "kind": "msg", "text": "old"}) + "\n")
        real = mod.messages.open_safe
        def swap(p, mode="w"):  # a member swaps a fifo in right after coteam's checked open
            f = real(p, mode)
            if Path(p) == q:
                os.unlink(q)
                os.mkfifo(q)
            return f
        t = threading.Thread(target=lambda: mod.send("lead", "new", frm="you"), daemon=True)
        with unittest.mock.patch.object(mod.messages, "open_safe", swap), unittest.mock.patch.object(mod.messages, "kick"):
            t.start()
            t.join(3)
        hung = t.is_alive()
        if hung:  # let the blocked read go
            os.close(os.open(q, os.O_WRONLY | os.O_NONBLOCK))
        self.assertFalse(hung)
        # a queue already ending in a partial line (a crash mid-write): the next message starts a new line and survives
        q.unlink()
        q.write_text('{"id": "x", "ts')
        with unittest.mock.patch.object(mod.messages, "kick"):
            mod.send("lead", "after", frm="you")
        self.assertEqual(mod.pop("lead")["text"], "after")

    def test_queue_drop_endpoint(self):
        q = self.home / "queue"
        with socket.socket() as s:
            s.bind(("127.0.0.1", 0))
            port = s.getsockname()[1]
        server = subprocess.Popen([sys.executable, str(COTEAM), "ui", "--port", str(port)], env=self.env, stdout=subprocess.PIPE, text=True)
        self.addCleanup(server.kill)
        server.stdout.readline()
        q.mkdir(exist_ok=True)  # seeded after startup: its resume would drain the queue
        (q / "lead.jsonl").write_text(json.dumps({"id": "i1", "ts": "t1", "from": "you", "kind": "msg", "text": "a"}) + "\n")

        def post(body):
            req = urllib.request.Request(f"http://127.0.0.1:{port}/api/queue-drop", json.dumps({"team": "main", "name": "lead", **body}).encode(),
                                         {"Content-Type": "application/json"})
            try:
                with urllib.request.urlopen(req) as r:
                    return r.status
            except urllib.error.HTTPError as e:
                return e.code

        self.assertEqual(post({"id": "i2", "ts": "t1", "from": "you", "text": "a"}), 400)
        self.assertEqual(post({"id": "i1", "ts": "t1", "from": "you", "text": "a"}), 200)
        self.assertEqual((q / "lead.jsonl").read_text(), "")
        self.assertEqual(post({"id": "i1", "ts": "t1", "from": "you", "text": "a"}), 400)  # already gone
        lines = [json.dumps({"from": "you", "kind": "msg", "text": "a", **t}) + "\n" for t in ({"topic": "aaaaaaaa"}, {"topic": "bbbbbbbb"}, {}, {})]
        (q / "lead.jsonl").write_text("".join(lines))  # no id, no ts: only the topic tells the first two apart
        self.assertEqual(post({"from": "you", "text": "a", "topic": "bbbbbbbb"}), 200)
        self.assertEqual((q / "lead.jsonl").read_text(), "".join([lines[0], *lines[2:]]))
        self.assertEqual(post({"from": "you", "text": "a"}), 400)  # two alike, with no topic: neither goes
        self.assertEqual((q / "lead.jsonl").read_text(), "".join([lines[0], *lines[2:]]))

    def test_first_turn_died_after_session_created(self):
        self.coteam("hire", "ghost", "--role", "x")
        sid = json.loads((self.home / "roster.json").read_text())["ghost"]["session_id"]
        t = Path(self.env["CLAUDE_CONFIG_DIR"]) / "projects" / "x" / f"{sid}.jsonl"
        t.parent.mkdir(parents=True)
        t.write_text("{}\n")  # the CLI made the session, then coteam lost the first turn
        self.coteam("say", "ghost", "hello")
        self.wait_for(lambda: len(self.calls_list()) == 1, "turn")
        self.assertIn("--resume", self.calls_list()[0]["argv"])

    def test_a_working_member_shows_its_draft_until_the_full_message(self):
        self.coteam("hire", "rita", "--role", "x", "--repo", str(self.repo))
        gate = self.tmp / "gate"
        self.env["FAKE_GATE"] = str(gate)
        self.coteam("say", "rita", "STREAM", COTEAM_MEMBER="lead")
        self.background_api()
        member = self.api_member
        self.wait_for(lambda: member()["draft"], "the draft")
        # the subagent's delta is left out, and the one right behind "lo" is throttled; ts says when it was written
        self.wait_for(lambda: (member()["draft"] or {}).get("text") == "Hello", "the draft with both written deltas")
        time.sleep(0.5)
        d = member()["draft"]
        self.assertEqual((d["text"], isinstance(d["ts"], str)), ("Hello", True))
        self.assertTrue((self.home / "logs" / "rita.draft.json").exists())
        # /api/log carries the draft too (the page draws from it alone): on the first load and the tail poll, not on Show older
        log = lambda q: json.loads(urllib.request.urlopen(f"http://127.0.0.1:{self.api_port}/api/log/rita?team=main&{q}").read())
        self.assertEqual(log("after=0")["draft"]["text"], "Hello")
        self.assertEqual(log("limit=200")["draft"]["text"], "Hello")
        self.assertNotIn("draft", log("limit=200&before=1"))
        gate.write_text("")  # the full message arrives: the draft is gone while the turn goes on
        # one request never shows the answer and its draft together: the draft file goes before the full message is logged, and is read after the entries
        snaps = []
        self.wait_for(lambda: snaps.append(log("after=0")) or any(e["kind"] == "msg" and e["text"].startswith("echo:") for e in snaps[-1]["entries"]), "the answer in /api/log")
        self.assertIsNone(snaps[-1]["draft"])
        self.assertTrue(all(s["draft"] is None for s in snaps if any(e["kind"] == "msg" and e["text"].startswith("echo:") for e in s["entries"])))
        self.wait_for(lambda: any(e["kind"] == "msg" and e["text"] == "echo: [from lead]\nSTREAM" for e in self.log("rita")), "the full message")
        self.assertFalse((self.home / "logs" / "rita.draft.json").exists())
        self.wait_idle("rita")
        self.assertIsNone(member()["draft"])
        # a file left behind (a crash, or a member's own writing) counts for nothing: not working, or not in shape
        for text in ('{"text": "old", "ts": "t"}', "{nope", '{"text": 3, "ts": "t"}'):
            (self.home / "logs" / "rita.draft.json").write_text(text)
            self.assertIsNone(member()["draft"])

    def test_a_working_member_counts_its_output_tokens(self):
        self.coteam("hire", "rita", "--role", "x", "--repo", str(self.repo))
        self.coteam("hire", "bob", "--role", "x", "--repo", str(self.repo), "--cli", "codex")
        gate = self.tmp / "gate"
        self.env["FAKE_GATE"] = str(gate)
        self.coteam("say", "rita", "TOKENS", COTEAM_MEMBER="lead")
        self.background_api()
        get = lambda q: json.loads(urllib.request.urlopen(f"http://127.0.0.1:{self.api_port}/api/{q}").read())
        count = lambda: self.api_member()["out_tokens"]
        # 640 (the first message's exact figure) + the one being written: 50 thinking (not its 400 characters too) + (400 + 40) / 4
        self.wait_for(lambda: count() == 800, "the count while working")
        overview = {m["name"]: m["out_tokens"] for m in get("overview")["teams"][0]["members"]}
        self.assertEqual(overview, {"lead": None, "rita": 800, "bob": None})
        f = self.home / "logs" / "rita.tokens.json"
        for bad in ('"750"', "true", "-1", "1.5", "9" * 100, "[" * 100, "{nope"):  # the member can write it
            f.write_text(bad)
            self.assertIsNone(count(), bad)
        f.write_text("800")
        pid = self.root / "teams" / ".run-main" / "rita.pid"
        saved = pid.read_text()
        pid.unlink()  # busy, but no CLI on record: a file left by an earlier crash must not show
        self.assertIsNone(count())
        pid.write_text(saved)
        gate.write_text("")
        self.wait_idle("rita")
        self.assertIsNone(count())
        self.assertFalse(f.exists())
        # Codex gives no live count, working or not
        gate.unlink()
        self.coteam("say", "bob", "TODOS", COTEAM_MEMBER="lead")  # the fake codex holds the turn
        bob = lambda: next(m for m in get("members?team=main") if m["name"] == "bob")
        self.wait_for(lambda: bob()["plan"], "bob working")
        (self.home / "logs" / "bob.tokens.json").write_text("5")  # a codex member has no count, whatever its file says
        self.assertEqual((bob()["busy"], bob()["out_tokens"]), (True, None))
        self.assertIsNone(next(m for m in get("overview")["teams"][0]["members"] if m["name"] == "bob")["out_tokens"])
        gate.write_text("")
        self.wait_idle("bob")

    def test_a_member_compacting_its_context_says_since_when(self):
        self.coteam("hire", "rita", "--role", "x", "--repo", str(self.repo))
        self.coteam("hire", "bob", "--role", "x", "--repo", str(self.repo), "--cli", "codex")
        gate = self.tmp / "gate"
        self.env["FAKE_GATE"] = str(gate)
        self.coteam("say", "rita", "/compact")  # from the human: the CLI gets the bare command
        self.background_api()
        get = lambda q: json.loads(urllib.request.urlopen(f"http://127.0.0.1:{self.api_port}/api/{q}").read())
        since = lambda: self.api_member()["compacting"]
        self.wait_for(since, "compaction started")
        started = since()
        self.assertRegex(started, r"^\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d\+00:00$")
        overview = {m["name"]: m["compacting"] for m in get("overview")["teams"][0]["members"]}
        self.assertEqual(overview, {"lead": None, "rita": started, "bob": None})
        f = self.home / "logs" / "rita.compacting.json"
        for bad in ("3", "true", "null", '"x' + "9" * 100 + '"', '"not a time"', '"-"', '"2026-99-99T99:99:99+00:00"', '"2026-12-11 22:26:24+00:00"', "[" * 100, "{nope"):  # the member can write it
            f.write_text(bad)
            self.assertIsNone(since(), bad)
        f.write_text(json.dumps(started))
        pid = self.root / "teams" / ".run-main" / "rita.pid"
        saved = pid.read_text()
        pid.unlink()  # busy, but no CLI on record: a file left by an earlier crash must not show
        self.assertIsNone(since())
        pid.write_text(saved)
        gate.write_text("")
        self.wait_idle("rita")
        self.assertIsNone(since())
        self.assertFalse(f.exists())
        self.assertTrue(any(e.get("outcome") == "compacted" and e["text"].startswith("context compacted (manual)") for e in self.log("rita")))
        # a file left behind by a crash counts for nothing once the member isn't working; Codex has none whatever its file says
        f.write_text(json.dumps(started))
        (self.home / "logs" / "bob.compacting.json").write_text(json.dumps(started))
        self.assertIsNone(since())
        gate.unlink()
        self.coteam("say", "bob", "TODOS", COTEAM_MEMBER="lead")
        bob = lambda: next(m for m in get("members?team=main") if m["name"] == "bob")
        self.wait_for(lambda: bob()["plan"], "bob working")
        self.assertEqual((bob()["busy"], bob()["compacting"]), (True, None))
        gate.write_text("")
        self.wait_idle("bob")
        # the next turn starts clean: no old file survives it
        self.env.pop("FAKE_GATE")
        self.coteam("say", "rita", "hello", COTEAM_MEMBER="lead")
        self.wait_idle("rita")
        self.assertFalse(f.exists())

    def test_a_bare_status_event_ends_compaction_while_the_turn_goes_on(self):
        self.coteam("hire", "rita", "--role", "x", "--repo", str(self.repo))
        gate, gate2 = self.tmp / "gate", self.tmp / "gate2"
        self.env.update(FAKE_GATE=str(gate), FAKE_GATE2=str(gate2), FAKE_BARE="1")  # {status: null} and no compact_result or boundary; the CLI stays alive
        self.coteam("say", "rita", "/compact")
        self.background_api()
        self.wait_for(lambda: self.api_member()["compacting"], "compaction started")
        gate.write_text("")
        self.wait_for(lambda: self.api_member()["compacting"] is None, "the bare status event")
        self.assertTrue(self.api_member()["busy"])  # the turn is still running
        gate2.write_text("")
        self.wait_idle("rita")

    def test_a_result_between_messages_keeps_the_token_count(self):
        self.coteam("hire", "rita", "--role", "x", "--repo", str(self.repo))
        gate = self.tmp / "gate"
        self.env["FAKE_GATE"] = str(gate)
        self.coteam("say", "rita", "TOKENS3", COTEAM_MEMBER="lead")
        self.background_api()
        # 640 + 160 (the second message) + the third's 80 thinking characters and 40 of text, / 4 each
        self.wait_for(lambda: self.api_member()["out_tokens"] == 830, "the count after a result")
        gate.write_text("")
        self.wait_idle("rita")

    def test_a_turn_with_streamed_messages_and_no_result_still_fails(self):
        self.coteam("hire", "rita", "--role", "x", "--repo", str(self.repo))
        self.coteam("say", "rita", "TOKENSDIE", COTEAM_MEMBER="lead")
        self.wait_for(lambda: any("(turn failed" in c["prompt"] for c in self.calls_list()), "the failure reply to the sender")
        self.wait_idle("rita")
        self.assertTrue(any(e.get("outcome") == "failed" and e["text"].startswith("turn failed (exit 3)") for e in self.log("rita")), self.log("rita"))

    def test_a_bad_draft_file_never_fails_a_turn(self):
        # a folder where the draft goes (a member can plant one in logs/): no draft, but the turn, its answer and its end are fine
        self.coteam("hire", "rita", "--role", "x", "--repo", str(self.repo))
        (self.home / "logs" / "rita.draft.json").mkdir()
        (self.home / "logs" / "rita.draft.json" / "x").write_text("")  # not even an empty folder
        gate = self.tmp / "gate"
        gate.write_text("")
        self.env["FAKE_GATE"] = str(gate)
        self.coteam("say", "rita", "STREAM", COTEAM_MEMBER="lead")
        self.wait_idle("rita")
        log = self.log("rita")
        self.assertTrue(any(e["kind"] == "msg" and e["text"] == "echo: [from lead]\nSTREAM" for e in log))
        self.assertFalse(any(e["kind"] == "error" for e in log), log)
        self.assertTrue((self.home / "logs" / "rita.draft.json").is_dir())  # left alone

    def test_a_draft_is_bounded_and_only_shown_for_a_turn_with_a_cli(self):
        self.coteam("hire", "rita", "--role", "x", "--repo", str(self.repo))
        gate = self.tmp / "gate"
        self.env["FAKE_GATE"] = str(gate)
        self.coteam("say", "rita", "STREAM", COTEAM_MEMBER="lead")
        self.background_api()
        member = self.api_member
        self.wait_for(lambda: (member()["draft"] or {}).get("text") == "Hello", "the draft")
        time.sleep(0.5)  # the throttled delta is dropped: the turn writes nothing more until the gate opens
        f = self.home / "logs" / "rita.draft.json"
        good = json.dumps({"text": "x" * 30000, "ts": "t"})
        f.write_text(good)
        self.assertEqual(len(member()["draft"]["text"]), 20000)  # the tail
        for text in ("Привет " * 3000, "😀" * 20000):  # json.dumps writes 6 and 12 bytes a character: the file is far over 64 KiB, and still a draft
            f.write_text(json.dumps({"text": text, "ts": "t"}))
            self.assertEqual(member()["draft"]["text"], text[-20000:])
        for bad in (json.dumps({"text": "x" * 300000, "ts": "t"}),  # bigger than a turn writes: not read whole
                    "[" * 100000,  # nested deeper than the parser's stack
                    json.dumps({"text": "x", "ts": "t" * 100}), json.dumps({"text": "x", "ts": 5})):
            f.write_text(bad)
            self.assertIsNone(member()["draft"], bad[:30])
        f.write_text(good)
        pid = self.root / "teams" / ".run-main" / "rita.pid"
        saved = pid.read_text()
        pid.unlink()  # busy, but no CLI on record: a file left by an earlier crash must not show
        self.assertTrue(member()["busy"])
        self.assertIsNone(member()["draft"])
        pid.write_text(saved)
        self.assertIsNotNone(member()["draft"])
        gate.write_text("")
        self.wait_idle("rita")

    def test_a_draft_ends_with_its_message(self):
        # message_stop with no full text after it (the turn then fails): the draft is gone while the CLI is still running
        self.coteam("hire", "rita", "--role", "x", "--repo", str(self.repo))
        gate = self.tmp / "gate"
        self.env["FAKE_GATE"] = str(gate)
        self.coteam("say", "rita", "STREAMERR", COTEAM_MEMBER="lead")
        self.background_api()
        f = self.home / "logs" / "rita.draft.json"
        self.wait_for(lambda: self.api_member()["busy"] and self.log("rita"), "the turn")
        self.wait_for(lambda: gate.with_name("gate.reached").exists() and not f.exists(), "no draft after message_stop")
        time.sleep(0.3)  # the draft may still be in the pipe when the fake reaches its gate: it must not appear
        self.assertFalse(f.exists())
        self.assertIsNone(self.api_member()["draft"])
        gate.write_text("")
        self.wait_idle("rita")
        self.assertTrue(any(e["kind"] == "error" for e in self.log("rita")))

    def test_the_first_delta_is_drafted(self):
        self.coteam("hire", "rita", "--role", "x", "--repo", str(self.repo))
        gate = self.tmp / "gate"
        self.env["FAKE_GATE"] = str(gate)
        self.coteam("say", "rita", "STREAM1", COTEAM_MEMBER="lead")
        self.background_api()
        self.wait_for(lambda: (self.api_member()["draft"] or {}).get("text") == "Hel", "the first delta")
        leftovers = [p.name for p in (self.home / "logs").iterdir() if p.name.startswith("rita.draft")]
        self.assertEqual(leftovers, ["rita.draft.json"])  # written whole through a tmp file, which is renamed away
        self.assertNotIn("topic", json.loads((self.home / "logs" / "rita.draft.json").read_text()))
        gate.write_text("")
        self.wait_idle("rita")
        gate.unlink()
        a = self.new_topic(member="rita")
        self.assertEqual(self.post("/api/say", {"name": "rita", "text": "STREAM1", "topic": a})[0], 200)
        self.wait_for(lambda: (self.api_member()["draft"] or {}).get("text") == "Hel", "the delta in a topic")
        self.assertEqual(json.loads((self.home / "logs" / "rita.draft.json").read_text())["topic"], a)
        self.assertEqual(self.get_api(f"/api/log/rita?topic={a}")["draft"]["text"], "Hel")
        gate.write_text("")
        self.wait_idle("rita")

    def test_only_the_leads_reply_is_answered(self):
        result = lambda name: [e["to"] for e in self.log(name) if e["kind"] == "result"]  # noqa: E731
        self.coteam("hire", "rita", "--role", "x")
        self.coteam("hire", "bob", "--role", "x")
        # two members: a message, its answer, and nothing after it
        self.coteam("say", "rita", "ping", COTEAM_MEMBER="bob")
        self.wait_for(lambda: len(self.calls_list()) == 2, "rita's turn and bob's reply turn")
        time.sleep(0.5)
        self.wait_idle("bob")
        self.assertEqual([c["member"] for c in self.calls_list()], ["rita", "bob"])
        self.assertEqual((result("rita"), result("bob")), (["bob"], ["you"]))
        # a failed turn on the lead's reply is reported to the lead like any other
        queue = self.home / "queue" / "rita.jsonl"
        queue.write_text(json.dumps({"ts": "t", "from": "lead", "kind": "reply", "text": "do it\nFAIL"}) + "\n")
        self.coteam("resume")
        self.wait_for(lambda: len(self.calls_list()) == 4, "rita's turn and the lead's")
        time.sleep(0.5)
        self.wait_idle("lead")
        lead = self.calls_list()[-1]
        self.assertEqual((len(self.calls_list()), lead["member"]), (4, "lead"))
        self.assertTrue(lead["prompt"].startswith("[reply from rita]\n(turn failed: "), lead["prompt"])
        self.assertEqual(result("lead"), ["you"])
        # and one that goes well is marked as the lead's, not the human's
        queue.write_text(json.dumps({"ts": "t", "from": "lead", "kind": "reply", "text": "do it"}) + "\n")
        self.coteam("resume")
        self.wait_for(lambda: len(self.calls_list()) == 6, "rita's turn and the lead's")
        self.wait_idle("rita")
        self.wait_idle("lead")
        self.assertEqual(result("rita"), ["bob", "lead"])

    def test_a_queue_that_cant_be_read_isnt_rewritten(self):
        if os.geteuid() == 0:
            self.skipTest("root reads a chmod 0 file")
        mod, q = self.in_process()[0], self.home / "queue" / "lead.jsonl"
        q.parent.mkdir(exist_ok=True)
        q.write_text('{"id": "a", "ts": "t", "from": "you", "kind": "msg", "text": "pending"}\n')
        q.chmod(0)  # a failed read, not a missing file
        self.addCleanup(q.chmod, 0o600)
        with self.assertRaises(mod.Err):  # it used to read as empty, so the queue became just the new message
            mod.send("lead", "next up", frm="coteam", first=True, held=True)
        q.chmod(0o600)
        self.assertIn("pending", q.read_text())
        self.assertNotIn("next up", q.read_text())
        q.unlink()
        mod.send("lead", "next up", frm="coteam", first=True, held=True)  # a missing queue is just empty
        self.assertIn("next up", q.read_text())

    def test_every_result_is_its_own_reply(self):
        # a background command ending after the first result makes claude emit a second one in the same run
        self.coteam("hire", "rita", "--role", "x", "--repo", str(self.repo))
        replies = lambda: [e["text"] for e in self.log("lead") if e["from"] == "rita" and e["kind"] == "reply"]  # noqa: E731
        for text, want in [
                ("ping", ["echo: [from lead]\nping"]),                       # normal turn: unchanged
                ("TWO", ["echo: [from lead]\nTWO", "second report"]),        # both, in order, no interim text
                ("SAME", ["echo: [from lead]\nSAME"]),                       # a repeated result is sent once
                ("LATERFAIL", ["echo: [from lead]\nLATERFAIL"])]:            # a later error keeps the report
            before = len(replies())
            self.coteam("say", "rita", text, COTEAM_MEMBER="lead")
            self.wait_for(lambda: len(replies()) == before + len(want), f"replies to {text}")
            self.assertEqual(replies()[before:], want)
        self.wait_for(lambda: any("a later result failed" in e["text"] and e["outcome"] == "failed-after" for e in self.log("rita") if e["kind"] == "error"), "later error")
        rows = [json.loads(x) for x in (self.home / "usage.jsonl").read_text().splitlines()]
        self.assertEqual(sum(r["turns"] for r in rows if r["member"] == "rita"), 4)  # four messages, six results
        self.assertEqual(sum(e["text"] == "second report" and e["kind"] != "result" for e in self.log("rita")), 1)  # logged, though no text event said it

    def test_an_error_before_a_good_answer_does_not_fail_the_turn(self):
        self.coteam("hire", "rita", "--role", "x", "--repo", str(self.repo))
        self.coteam("hire", "cody", "--role", "x", "--repo", str(self.repo), "--cli", "codex")
        mod = load_coteam("coteam_mod_err")
        replies = lambda who: [e["text"] for e in self.log("lead") if e["from"] == who and e["kind"] == "reply"]  # noqa: E731
        for who, text, answer, error in [("cody", "RECONNECT", "codex: RECONNECT", "Reconnecting... 1/5"),
                                         ("cody", "LATENOTICE", "codex: LATENOTICE", "model at capacity"),
                                         ("rita", "ERRFIRST", "second report", "echo: [from lead]\nERRFIRST")]:
            before = len(replies(who))
            self.coteam("say", who, text, COTEAM_MEMBER="lead")
            self.wait_for(lambda: len(replies(who)) > before, f"{who}'s reply to {text}")
            self.wait_idle(who)
            log = self.log(who)
            self.assertEqual(replies(who)[before:], [answer])
            self.assertEqual([e for e in log if e["kind"] == "error"], [])
            self.assertEqual([e["text"] for e in log if e["from"] == "coteam" and e["kind"] == "event"][-1], f"an error before the answer: {error}")
            self.assertEqual(mod.log_turns(who, log, False)[-1]["outcome"], "done")
        # still failures: nothing at all to say after the error, and a turn the CLI says failed
        for text, failure in [("NOTEXT", "Reconnecting... 1/5"), ("TURNFAILED", "stream lost")]:
            self.coteam("say", "cody", text, COTEAM_MEMBER="lead")
            self.wait_for(lambda: f"(turn failed: {failure})" in replies("cody"), f"the failure reply to {text}")
            self.wait_idle("cody")
            self.assertEqual(mod.log_turns("cody", self.log("cody"), False)[-1]["outcome"], "failed")

    def test_reply_arrives_before_the_process_ends(self):
        gate = self.bg_turn()
        self.assertTrue(self.alive(int((self.root / "teams" / ".run-main" / "rita.pid").read_text().split()[0])))
        self.assertEqual(self.rita_replies(), ["echo: [from lead]\nBGRUN"])
        self.assertIn("made.txt", (self.root / "teams" / ".run-main" / "files.json").read_text())  # recorded with the first result, like the usage row
        usage = lambda: [json.loads(x)["turns"] for x in (self.home / "usage.jsonl").read_text().splitlines() if '"rita"' in x]  # noqa: E731
        self.assertEqual(usage(), [1])
        # still running: a new message waits in the queue instead of starting a second process in the session
        self.coteam("say", "rita", "next")
        self.assertRegex(self.coteam("ls").stdout, r"rita\b.* busy ")
        self.assertIn('"next"', (self.home / "queue" / "rita.jsonl").read_text())
        time.sleep(0.3)
        rita_calls = lambda: [c for c in self.calls_list() if c["member"] == "rita"]  # noqa: E731
        self.assertEqual(len(rita_calls()), 1)
        self.assertEqual(self.rita_replies(), ["echo: [from lead]\nBGRUN"])
        gate.write_text("")
        self.wait_for(lambda: self.rita_replies()[1:] == ["second report"], "the follow-up")
        self.assertEqual(usage()[:2], [1, 0])  # the follow-up costs money but isn't another turn
        self.wait_for(lambda: len(rita_calls()) == 2, "the queued message's turn")
        self.assertEqual(self.rita_replies(), ["echo: [from lead]\nBGRUN", "second report"])  # the human's "next" gets no reply
        self.assertFalse(any(e["kind"] == "error" for e in self.log("rita")))

    def test_background_tasks_listed_while_running(self):
        gate = self.bg_turn()
        background = self.background_api()
        self.wait_for(lambda: background(), "the task")
        (task,) = background()
        self.assertEqual(task["description"], "rspec spec/models")
        self.assertTrue(task["since"])
        self.wait_for(lambda: background()[0].get("id") == "bg1", "the id that makes it stoppable")
        gate.write_text("")  # the command ends: the CLI's list empties, then the process exits
        self.wait_for(lambda: not (self.root / "teams" / ".run-main" / "rita.pid").exists(), "exit")
        self.assertEqual(background(), [])
        self.assertFalse((self.home / "logs" / "rita.background.json").exists())  # cleared at exit

    def bgtail(self, id):
        try:
            with urllib.request.urlopen(f"http://127.0.0.1:{self.api_port}/api/bgtail?team=main&name=rita&id={id}", timeout=5) as r:
                return r.status, json.loads(r.read())
        except urllib.error.HTTPError as e:
            return e.code, json.loads(e.read())

    def test_background_output_tail(self):
        gate = self.bg_turn()
        background = self.background_api()
        self.wait_for(lambda: background() and background()[0].get("id"), "the task")
        (task,) = background()
        self.assertEqual(task["command"], "bundle exec rspec spec/models")  # the Bash call's own input, matched by tool_use id
        out = Path(task["out"])
        self.assertEqual(self.bgtail("bg1"), (200, {"text": ""}))  # nothing written yet: the page says "no output yet"
        with open(out, "a") as f:  # a big file: only its last 16 KB are read; colours and a progress bar's redraws go
            f.write("x" * 100000 + "\n" + "".join(f"line {i}\n" for i in range(30)) + "10%\r50%\r\x1b[32m100%\x1b]0;title\x07 done\x1b[0m\n\n")
        code, body = self.bgtail("bg1")
        self.assertEqual(code, 200, body)
        self.assertEqual(body["text"].split("\n"), [f"line {i}" for i in range(16, 30)] + ["100% done"])
        self.assertEqual(self.bgtail("nope"), (400, {"error": "that background task isn't running any more"}))
        # what the member could put in the file's place: a symlink, a hard link, a fifo; none is read
        secret = self.tmp / "secret"
        secret.write_text("secret")
        out.rename(out.with_name("saved"))
        for make in (lambda: out.symlink_to(secret), lambda: os.link(secret, out), lambda: os.mkfifo(out)):
            make()
            self.assertEqual(self.bgtail("bg1"), (400, {"error": "can't read that task's output"}))
            out.unlink()
        (out.parent / "saved").rename(out)
        # a symlink at any folder below the temp root: claude-<uid>, the workdir's, the session's, tasks
        for d in (out.parents[3], out.parents[2], out.parents[1], out.parent):
            d.rename(d.with_name("moved"))
            d.symlink_to(d.with_name("moved"))
            self.assertEqual(self.bgtail("bg1"), (400, {"error": "can't read that task's output"}), d)
            d.unlink()
            d.with_name("moved").rename(d)
        out.write_text("not via a link")
        # a background.json the member rewrote: a file with the right ending outside the derived folder, a climb, a relative path
        bgfile = self.home / "logs" / "rita.background.json"
        saved = bgfile.read_text()
        elsewhere = self.tmp / "elsewhere" / out.parents[1].name / "tasks" / "bg1.output"
        elsewhere.parent.mkdir(parents=True)
        elsewhere.write_text("secret")
        for p in (str(secret), str(elsewhere), str(out.parent / ".." / ".." / out.parents[1].name / "tasks" / "bg1.output"), "tasks/bg1.output"):
            bgfile.write_text(json.dumps([{**task, "out": p}]))
            self.assertEqual(self.bgtail("bg1"), (400, {"error": "that task's output isn't in the CLI's tasks folder"}), p)
        bgfile.write_text(saved)
        self.assertEqual(self.bgtail("bg1"), (200, {"text": "not via a link"}))
        # the temp root swapped for a link to another tree after the first read: the walk still starts in the original
        tmp, other = Path(self.env["CLAUDE_CODE_TMPDIR"]), self.tmp / "other tmp"
        (other / out.relative_to(os.path.realpath(tmp))).parent.mkdir(parents=True)
        (other / out.relative_to(os.path.realpath(tmp))).write_text("from the other tree")
        tmp.rename(self.tmp / "orig tmp")
        tmp.symlink_to(other)
        self.assertEqual(self.bgtail("bg1"), (200, {"text": "not via a link"}))
        tmp.unlink()
        (self.tmp / "orig tmp").rename(tmp)
        gate.write_text("")
        self.wait_for(lambda: not (self.root / "teams" / ".run-main" / "rita.pid").exists(), "exit")
        self.assertEqual(self.bgtail("bg1")[0], 400)  # not running any more

    def test_a_working_member_shows_its_plan_until_the_turn_ends(self):
        self.env.pop("CLAUDE_CODE_ENABLE_TODO_TOOLS", None)
        self.env.pop("CLAUDE_CODE_ENABLE_TASKS", None)
        self.env["FAKE_GATE"] = str(self.tmp / "gate")
        self.coteam("hire", "rita", "--role", "x", "--repo", str(self.repo))
        self.coteam("hire", "cody", "--role", "x", "--cli", "codex", "--repo", str(self.repo))
        self.background_api()
        get = lambda p: json.loads(urllib.request.urlopen(f"http://127.0.0.1:{self.api_port}{p}").read())  # noqa: E731
        rows = lambda: {m["name"]: m["plan"] for m in get("/api/members?team=main")}  # noqa: E731
        tree = lambda: {m["name"]: m["plan"] for t in get("/api/overview")["teams"] for m in t["members"]}  # noqa: E731
        claude = [{"text": "Read the code", "status": "completed"}, {"text": "Fixing it", "status": "in_progress"},
                  {"text": "Test it", "status": "pending"}]
        codex = [{"text": "Read the code", "status": "completed"}, {"text": "Fix it", "status": "pending"}]
        for name in ("rita", "cody"):
            self.coteam("say", name, "TODOS", COTEAM_MEMBER="lead")
        self.wait_for(lambda: rows()["rita"] == claude and rows()["cody"] == codex, "both plans")
        self.assertEqual((tree()["rita"], tree()["cody"], tree()["lead"]), (claude, codex, []))
        (self.tmp / "gate").write_text("")
        for name in ("rita", "cody"):
            self.wait_idle(name)
            self.assertFalse((self.home / "logs" / f"{name}.plan.json").exists())
            self.assertEqual((rows()[name], tree()[name]), ([], []))
        # a file left behind (a crash, or a member's own writing) counts for nothing while it isn't working
        (self.home / "logs" / "rita.plan.json").write_text('[{"text": "old", "status": "pending"}]')
        self.assertEqual(rows()["rita"], [])

    def test_background_tasks_after_a_crash_or_stale_file(self):
        self.bg_turn("BGDIE")
        self.wait_for(lambda: len(self.rita_replies()) == 2, "the notice")
        self.assertFalse((self.home / "logs" / "rita.background.json").exists())
        # a file a hard kill left behind: not busy, so nothing shows; the next turn starts clean
        stale = self.home / "logs" / "rita.background.json"
        stale.write_text(json.dumps([{"description": "old", "since": "2020-01-01T00:00:00+00:00"}]))
        self.assertEqual(self.background_api()(), [])
        self.coteam("say", "rita", "ping", COTEAM_MEMBER="lead")
        self.wait_for(lambda: len(self.rita_replies()) == 3, "the next reply")
        self.assertFalse(stale.exists())

    def stop_bg_task(self):
        """Starts a background task, stops it from the page's API; returns the task's and the decoys' pids."""
        self.gate = self.bg_turn()
        background = self.background_api()
        self.wait_for(lambda: background() and background()[0].get("id"), "the stoppable task")
        pids = json.loads(Path(str(self.calls) + ".bg").read_text())
        self.cli = int((self.root / "teams" / ".run-main" / "rita.pid").read_text().split()[0])
        self.coteam("say", "rita", "later", COTEAM_MEMBER="lead")  # already waiting: the notice goes ahead of it
        self.assertEqual(self.bgstop("nope"), (400, {"error": "that background task isn't running any more, or can't be stopped"}))
        self.assertFalse(any("stopped" in e["text"] for e in self.log("rita")))  # nothing logged or queued for a failed stop
        self.assertNotIn("coteam", (self.home / "queue" / "rita.jsonl").read_text())
        code, body = self.bgstop("bg1")
        self.assertEqual(code, 200, body)
        return pids

    def bgstop(self, id):
        return self.post("/api/bgstop", {"team": "main", "name": "rita", "id": id})

    def test_stop_and_shutdown_log_before_the_next_turn_can_start(self):
        mod, _ = self.live_in_process()
        turns = sys.modules["coteam_lib.turns"]
        real, seen = turns.log_quietly, []

        def spy(name, text, kind="event", **extra):
            with mod.locked(f"{name}.queue", block=False) as got:  # the next turn's pop needs it
                seen.append((text.split()[0], not got))
            real(name, text, kind, **extra)
        for end in (turns.stop, turns.halt):
            self.slow_turn(self.home)
            with unittest.mock.patch.object(sys.modules["coteam_lib.stop"], "log_quietly", spy):
                end("lead")
            self.wait_idle("lead")
        self.assertEqual(seen, [("stopped", True), ("stopped:", True)])

    @unittest.skipUnless(shutil.which("lsof"), "needs lsof")
    def test_stop_one_background_task(self):
        self.env["COTEAM_TOPIC"] = topic = "0a0a0a0a"  # the turn, and so its notice, is in a topic
        pids = self.stop_bg_task()
        self.wait_for(lambda: not self.alive(pids["task"]), "the task's shell to die")
        self.wait_for(lambda: self.rita_replies()[1:2] == ["second report"], "the turn going on after the stop")
        # read after the report: the fake CLI writes it once its poll sees the shell dead, before that second result
        self.assertEqual(Path(str(self.calls) + ".bgexit").read_text(), "-15")  # SIGTERM was enough
        # in the same turn, a reader of the task's file and a writer of another tasks dir's bg1.output were left alone
        self.assertEqual(json.loads(Path(str(self.calls) + ".decoys").read_text()), [None, None])
        self.wait_for(lambda: not self.alive(self.cli), "the CLI to end")
        self.wait_for(lambda: len(self.rita_replies()) == 3, "the queued message's turn")
        prompts = [c["prompt"] for c in self.calls_list() if c["member"] == "rita"]
        self.assertTrue(prompts[1].startswith("[from coteam]\nThe human stopped your background task 'rspec spec/models'"), prompts)
        self.assertEqual(prompts[2], "[from lead]\nlater")
        self.assertEqual(self.rita_replies()[2], "echo: [from lead]\nlater")  # the notice's answer goes to nobody
        self.assertIn("background task stopped by you: rspec spec/models", [e["text"] for e in self.log("rita") if e["kind"] == "event"])
        self.assertEqual([c["topic"] for c in self.calls_list() if c["member"] == "rita"], [topic] * 3)
        self.assertEqual({e.get("topic") for e in self.log("rita") if e["text"].startswith("background task stopped")}, {topic})
        self.assertFalse(any(e["kind"] == "error" for e in self.log("rita")))
        self.assertFalse(self.gate.exists())
        self.wait_idle("rita")
        self.assertEqual(self.bgstop("bg1"), (400, {"error": "rita isn't working"}))

    @unittest.skipUnless(shutil.which("lsof"), "needs lsof")
    def test_stopped_task_is_killed_even_if_its_notice_cant_be_queued(self):
        if os.geteuid() == 0:
            self.skipTest("root reads a chmod 0 file")
        self.env["FAKE_BG_STUBBORN"] = "1"
        self.gate = self.bg_turn()
        background = self.background_api()
        self.wait_for(lambda: background() and background()[0].get("id"), "the stoppable task")
        q = self.home / "queue" / "rita.jsonl"
        q.write_text("")
        q.chmod(0)  # the notice's strict prepend raises after the TERM
        self.addCleanup(q.chmod, 0o600)
        code, body = self.bgstop("bg1")
        self.assertEqual(code, 400, body)
        child = int(Path(str(self.calls) + ".stubborn").read_text())
        self.wait_for(lambda: not self.alive(child), "the SIGKILL")
        q.chmod(0o600)
        self.gate.write_text("")
        self.wait_idle("rita")

    @unittest.skipUnless(shutil.which("lsof"), "needs lsof")
    def test_stop_background_task_ignoring_sigterm(self):
        self.env["FAKE_BG_STUBBORN"] = "1"
        pids = self.stop_bg_task()  # returns at once; the SIGKILL comes a second later, off the request
        child = int(Path(str(self.calls) + ".stubborn").read_text())  # ignores SIGTERM, outlives its shell, no longer the CLI's descendant
        self.wait_for(lambda: Path(str(self.calls) + ".bgexit").exists(), "the shell to die")
        self.assertEqual(Path(str(self.calls) + ".bgexit").read_text(), "-15")
        self.assertTrue(self.alive(child))
        self.wait_for(lambda: not self.alive(child), "the SIGKILL")
        self.assertEqual(json.loads(Path(str(self.calls) + ".decoys").read_text()), [None, None])
        self.wait_for(lambda: len(self.rita_replies()) == 3, "the turn's end and the queued message")

    def test_task_procs_signals_what_it_checked(self):
        load_coteam("coteam_mod_tp")
        turns = sys.modules["coteam_lib.turns"]
        f = "/x/tasks/a.output"
        res = {"ps": "".join(f" {p} {pp} Tue Nov 24 10:00:0{p % 10} 2026   \n" for p, pp in ((1, 0), (10, 1), (11, 10), (12, 10), (13, 10), (14, 10))) + "\n junk\n",  # 10 is the CLI; a blank and an odd row
               "lsof": "".join(f"p{p}\nf1\na{a}\nn{f}\n" for p, a in ((10, "w"), (11, "w"), (12, "w"), (13, "w"), (14, "r")))}
        groups = {11: iter([11, 10]), 13: iter([10, 13])}  # a second call would get another group (10: the CLI's)

        def getpgid(p):
            if p not in groups:
                raise ProcessLookupError(p)  # 12 exited while we looked
            return next(groups[p])
        with unittest.mock.patch.object(sys.modules["coteam_lib.stop"], "tool_out", lambda cmd: res[cmd[0]]), unittest.mock.patch.object(turns.os, "getpgid", getpgid):
            # 11 leads its own group: the group; 13 is in the CLI's group: itself alone; 12 gone, 14 only reads, 10 is the CLI
            self.assertEqual(turns.task_procs(10, f), {(os.killpg, 11), (os.kill, 13)})
        res = 'Command running in background with ID: x. Output is being written to: /a "b" \\c/tasks/x.output. You will be notified'
        e = {"type": "user", "message": {"content": [{"type": "tool_result", "tool_use_id": "tu", "content": [{"type": "text", "text": res}]}]}, "tool_use_result": {"backgroundTaskId": "x"}}
        self.assertEqual(list(sys.modules["coteam_lib.clis"].claude_events(e))[:1], [("bash_bg", ("x", '/a "b" \\c/tasks/x.output', "tu"))])  # text blocks, raw path, the call's id
        e["message"]["content"].insert(0, {"type": "tool_result", "tool_use_id": "other", "content": "file read"})  # a grouped message: the matching result's id
        self.assertEqual(list(sys.modules["coteam_lib.clis"].claude_events(e))[:1], [("bash_bg", ("x", '/a "b" \\c/tasks/x.output', "tu"))])

    def test_stop_after_first_reply(self):
        self.bg_turn()
        pid = int((self.root / "teams" / ".run-main" / "rita.pid").read_text().split()[0])
        self.coteam("stop", "rita")
        self.wait_for(lambda: not self.alive(pid), "the CLI to die")
        self.coteam("say", "rita", "after", COTEAM_MEMBER="lead")  # runs only once the stopped turn is finished
        self.wait_for(lambda: len(self.rita_replies()) == 2, "the next turn's reply")
        self.assertEqual(self.rita_replies(), ["echo: [from lead]\nBGRUN", "echo: [from lead]\nafter"])  # no "after stop"
        self.assertFalse(any(e["text"] == "after stop" for e in self.log("rita")))

    def stop_leaves_nothing(self, *cmd, break_log=False, break_queue=False):
        """A turn whose background commands outlive a TERMed CLI, one ignoring TERM: `cmd` must end them all."""
        self.env["FAKE_KEEP_BG"] = self.env["FAKE_BG_STUBBORN"] = "1"
        self.env["COTEAM_KILL_GRACE"] = "0.5"  # the stubborn child sits out the whole grace
        self.bg_turn()
        stubborn, bg = Path(str(self.calls) + ".stubborn"), Path(str(self.calls) + ".bg")
        self.wait_for(lambda: stubborn.exists() and stubborn.read_text().strip() and bg.exists(), "the background command")
        bg = json.loads(bg.read_text())
        pids = [int((self.root / "teams" / ".run-main" / "rita.pid").read_text().split()[0]), bg["task"], *bg["decoys"], int(stubborn.read_text())]
        if break_log:  # a member can break its own log: the stop's event line fails, the KILL must still come
            log = self.home / "logs" / "rita.jsonl"
            log.unlink()
            log.mkdir()
        if break_queue:  # dropping the queue fails after the TERM: the KILL must still come
            q = self.home / "queue" / "rita.jsonl"
            q.unlink(missing_ok=True)
            q.mkdir()
        self.coteam(*cmd, ok=not break_queue)
        self.wait_for(lambda: not any(self.alive(p) for p in pids), "the turn's processes to die")

    def test_stop_ends_the_turns_background_commands(self):
        self.stop_leaves_nothing("stop", "rita")

    def test_shutdown_ends_the_turns_background_commands(self):
        self.stop_leaves_nothing("shutdown")

    def test_stop_kills_even_when_the_log_fails(self):
        self.stop_leaves_nothing("stop", "rita", break_log=True)

    def test_shutdown_kills_even_when_the_log_fails(self):
        self.stop_leaves_nothing("shutdown", break_log=True)

    def test_stop_kills_even_when_the_queue_cant_be_dropped(self):
        self.stop_leaves_nothing("stop", "rita", break_queue=True)

    def test_kill_grace_takes_only_a_sane_value(self):
        from coteam_lib import turns
        with unittest.mock.patch.dict(os.environ):
            for value, want in (("0.5", 0.5), ("0", 0), ("", 5), ("abc", 5), ("-1", 5), ("nan", 5), ("inf", 5), ("1e300", 5)):
                os.environ["COTEAM_KILL_GRACE"] = value
                self.assertEqual(turns.kill_grace(5), want, value)

    def test_each_stop_waits_its_default_grace(self):
        """From the call sites, on a fake clock: Stop and a background task's Stop give 1 s before the KILL, shutdown 5 s."""
        from coteam_lib import core, turns
        clock, slept, killed = [1000.0], [], []

        def sleep(s):
            slept.append(s)
            clock[0] += s

        class Now:  # a Thread that runs its target right away
            def __init__(self, target, **kw):
                self.start = target
        tasks = self.tmp / "tasks.json"
        tasks.write_text(json.dumps([{"id": "bg1", "description": "d", "since": "t", "out": "/x"}]))
        nothing = lambda *a, **k: None  # noqa: E731
        fakes = {n: nothing for n in ("member", "run_file", "write_safe", "unlink_safe", "log", "log_quietly", "send", "task_procs", "halt")}
        fakes.update(turn_state=lambda n, strict=False: (None, None), busy=lambda n: True, read_pid=lambda p: 99, read_turn=lambda p: (99, "then"), stop_turn=lambda *a: (set(), {}),
                     kill_turn=lambda *a: killed.append(clock[0]), locked=lambda *a, **k: contextlib.nullcontext(True),
                     path=lambda *a: tasks, read=lambda *a, **k: tasks.read_text(), signal_all=lambda targets, sig: {1}, writers=lambda *a: set(),
                     teams=lambda: [{"id": "t"}], team_members=lambda t: ["a"], lingering=lambda seen: [])
        for value in (None, "abc"):
            with unittest.mock.patch.dict(os.environ), unittest.mock.patch.object(core, "ROOT", self.tmp), \
                    unittest.mock.patch.multiple(sys.modules["coteam_lib.stop"], **fakes), unittest.mock.patch.object(threading, "Thread", Now), \
                    unittest.mock.patch.object(time, "sleep", sleep), unittest.mock.patch.object(time, "time", lambda: clock[0]), \
                    contextlib.redirect_stdout(None):
                os.environ.pop("COTEAM_KILL_GRACE", None)
                if value:
                    os.environ["COTEAM_KILL_GRACE"] = value
                for stop in (lambda: turns.stop("a"), lambda: turns.stop_task("a", "bg1")):
                    slept.clear()
                    stop()
                    self.assertEqual(slept, [1])
                killed.clear()
                began = clock[0]
                turns.shutdown()  # the turn never ends, so it runs to its deadline
                self.assertEqual(len(killed), 1)
                self.assertTrue(5 < killed[0] - began <= 5.3, killed[0] - began)

    def test_wait_idle_waits_for_a_drainer_without_the_lock(self):
        err = self.home / "logs" / "lead.stderr"
        with open(err, "a") as f:  # like a drainer: this stderr, no run lock
            drainer = subprocess.Popen([sys.executable, "-c", "import sys; sys.stdin.read()"], stdin=subprocess.PIPE, stderr=f)
        self.addCleanup(drainer.wait)
        ended = threading.Event()
        timer = threading.Timer(0.6, lambda: (ended.set(), drainer.stdin.close()))
        timer.start()
        self.addCleanup(timer.join)
        self.wait_idle("lead")
        self.assertTrue(ended.is_set())

    def test_git_settings_from_the_environment_are_dropped(self):
        real = self.tmp / "real"  # stands for the repo a hook's variables point at
        config, kept = self.tmp / "outside.gitconfig", "[core]\n\thooksPath = /keep\n"
        config.write_text(kept)  # GIT_CONFIG: the file `git config` writes to
        env = {**os.environ, "GIT_CONFIG": str(config), "GIT_DIR": str(real / "git"), "GIT_WORK_TREE": str(real),
               "GIT_INDEX_FILE": str(real / "index"),
               "GIT_OBJECT_DIRECTORY": str(real / "objects"), "GIT_ALTERNATE_OBJECT_DIRECTORIES": str(real / "alternates"),
               "GIT_COMMON_DIR": str(real / "common"), "GIT_NAMESPACE": "hook", "GIT_CONFIG_COUNT": "1",
               "GIT_CONFIG_KEY_0": "commit.gpgsign", "GIT_CONFIG_VALUE_0": "true", "GIT_CONFIG_PARAMETERS": "'gpg.program'='false'"}
        repo = str(self.tmp / "signed")
        code = ("import subprocess, base\n"
                f"for a in (['init', '-q', {repo!r}], ['-C', {repo!r}, 'commit', '-q', '--allow-empty', '-m', 'x'],\n"
                f"          ['-C', {repo!r}, 'config', 'core.hooksPath', 'changed']):\n"
                "    subprocess.run(['git', *a], check=True)\n")
        res = subprocess.run([sys.executable, "-c", code], cwd=ROOT / "tests", env=env, capture_output=True, text=True)
        self.assertEqual(res.returncode, 0, res.stderr)
        self.assertTrue((Path(repo) / ".git").is_dir())
        self.assertFalse(real.exists())
        self.assertEqual(config.read_text(), kept)

    def cli_stand_in(self):
        cli = subprocess.Popen(["sleep", "60"], start_new_session=True)  # stands in for a turn's CLI
        self.addCleanup(cli.wait)
        self.addCleanup(cli.kill)
        return cli

    def test_a_turns_start_time_reads_the_same_in_any_zone(self):
        mod, turns = self.in_process()
        cli = self.cli_stand_in()
        with unittest.mock.patch.dict(os.environ, {"TZ": "America/New_York", "LC_ALL": "fr_FR.UTF-8"}):
            start = turns.started(cli.pid)
        with unittest.mock.patch.dict(os.environ, {"TZ": "Asia/Tokyo", "LC_ALL": "C"}):  # Stop from another shell
            self.assertIsNotNone(turns.stop_turn(cli.pid, start))
        self.assertEqual(cli.wait(timeout=5), -signal.SIGTERM)

    def fake_ps(self, turns, answer):
        """Stands in for the `ps -o lstart=` that reads a CLI's start time; any other command runs."""
        real = subprocess.run
        return unittest.mock.patch.object(turns.subprocess, "run", lambda cmd, *a, **kw: answer(cmd, kw) if cmd[:3] == ["ps", "-o", "lstart="] else real(cmd, *a, **kw))

    def test_a_turn_runs_where_ps_gives_no_start_time(self):
        mod, turns = self.in_process()

        def missing(cmd, kw):  # python:3.12-slim has no procps
            raise FileNotFoundError(cmd[0])

        def busybox(cmd, kw):  # Alpine's ps has no -p or lstart
            return subprocess.CompletedProcess(cmd, 1, "", "ps: unrecognized option: p\n")
        for ps in (missing, busybox):
            with unittest.mock.patch.dict(os.environ, self.env), self.fake_ps(turns, ps):
                mod.run_turn("lead", {"from": "you", "kind": "msg", "text": f"hi {ps.__name__}"})
            self.assertTrue(any(c["prompt"] == f"hi {ps.__name__}" for c in self.calls_list()))
            self.assertEqual(self.log("lead")[-1]["text"], f"echo: hi {ps.__name__}")
        cli, drain = self.cli_stand_in(), self.cli_stand_in()
        mod.run_file("lead.pid").write_text(f"{cli.pid}\n")  # what such a turn records
        with mod.locked("lead.run"):  # busy
            with self.assertRaisesRegex(mod.Err, "lead's turn can't be stopped here: it needs ps with -p and -o lstart"):
                mod.stop("lead")
        self.assertTrue(self.alive(cli.pid))
        mod.run_file("lead.drain").write_text(str(drain.pid))
        mod.halt("lead")  # shutdown still ends it
        self.assertEqual(cli.wait(timeout=5), -signal.SIGTERM)

    def test_every_event_of_a_cli_has_its_method(self):
        kinds = set()
        for n in ast.walk(ast.parse((ROOT / "coteam_lib" / "clis.py").read_text())):  # yield "kind", value; also "a" if x else "b", and a generator's
            pair = n.value if isinstance(n, ast.Yield) else n.value.elt if isinstance(n, ast.YieldFrom) else None
            if pair:
                kind = pair.elts[0]
                kinds |= {k.value for k in ([kind.body, kind.orelse] if isinstance(kind, ast.IfExp) else [kind])}
        turn = self.in_process()[1].Turn
        self.assertTrue({"text", "done", "error", "tool", "ran", "blocked"} <= kinds)
        self.assertEqual(kinds, {a[3:] for a in vars(turn) if a.startswith("on_")})

    def test_a_ps_timeout_puts_the_message_back(self):
        mod, turns = self.in_process()
        self.coteam("hire", "bob", "--role", "x")
        self.coteam("say", "lead", "first", COTEAM_MEMBER="bob", CODEX_SANDBOX="1")  # queued, no drainer
        self.coteam("say", "lead", "second", CODEX_SANDBOX="1")
        q = self.home / "queue" / "lead.jsonl"
        before, waits = q.read_text(), []

        def slow(cmd, kw):  # a busy machine
            waits.append(kw["timeout"])
            raise subprocess.TimeoutExpired(cmd, kw["timeout"])
        with unittest.mock.patch.dict(os.environ, self.env), self.fake_ps(turns, slow), \
                unittest.mock.patch.object(turns, "rewrite", wraps=turns.rewrite) as rw, self.assertRaises(SystemExit):
            mod.drain("lead")  # ends instead of popping the message again
        rw.assert_called_once()  # the requeue is an atomic replace, not an in-place write
        self.assertEqual(len(waits), 1)
        self.assertGreaterEqual(waits[0], 3)  # not the 1 s of a Stop's lookups
        self.assertEqual(q.read_text(), before)  # the same message, still first
        self.assertFalse(any(c["prompt"].endswith("first") for c in self.calls_list()))  # killed before it read the prompt
        self.assertFalse(mod.run_file("lead.pid").exists())
        self.assertIn("the message is back in the queue", self.log("lead")[-1]["text"])
        bob = self.home / "queue" / "bob.jsonl"
        self.assertNotIn("turn failed", bob.read_text() if bob.exists() else "")  # the sender isn't told it failed

    def test_ps_that_cant_start_puts_the_message_back(self):  # e.g. EAGAIN at the process limit
        mod, turns = self.in_process()
        self.coteam("hire", "bob", "--role", "x")
        self.coteam("say", "lead", "first", COTEAM_MEMBER="bob", CODEX_SANDBOX="1")
        q, bob = self.home / "queue" / "lead.jsonl", self.home / "queue" / "bob.jsonl"
        before = q.read_text()

        def no_fork(cmd, kw):
            raise BlockingIOError(errno.EAGAIN, "Resource temporarily unavailable")
        with unittest.mock.patch.dict(os.environ, self.env), self.fake_ps(turns, no_fork), self.assertRaises(SystemExit):
            mod.drain("lead")
        self.assertEqual(q.read_text(), before)
        self.assertFalse(any(c["prompt"].endswith("first") for c in self.calls_list()))
        self.assertNotIn("turn failed", bob.read_text() if bob.exists() else "")

    def test_the_requeue_note_carries_the_turn_id(self):
        mod, turns = self.in_process()
        self.coteam("say", "lead", "mine", CODEX_SANDBOX="1")  # the human's: it has a turn id
        q = self.home / "queue" / "lead.jsonl"
        mid = json.loads(q.read_text().splitlines()[0])["id"]

        def no_fork(cmd, kw):
            raise BlockingIOError(errno.EAGAIN, "Resource temporarily unavailable")
        with unittest.mock.patch.dict(os.environ, self.env), self.fake_ps(turns, no_fork), self.assertRaises(SystemExit):
            mod.drain("lead")
        last = self.log("lead")[-1]
        self.assertEqual(("back in the queue" in last["text"], last.get("turn"), last["outcome"]), (True, mid, "requeued"))

    def test_a_ps_timeout_with_a_broken_log_still_puts_the_message_back(self):
        mod, turns = self.in_process()
        self.coteam("hire", "bob", "--role", "x")
        self.coteam("say", "lead", "first", COTEAM_MEMBER="bob", CODEX_SANDBOX="1")
        q, bob = self.home / "queue" / "lead.jsonl", self.home / "queue" / "bob.jsonl"
        before, log, waits, failed = q.read_text(), mod.messages.log, [], []

        def broken(name, who, text, *a, **kw):  # a log the member broke
            if "back in the queue" in text:
                failed.append(text)
                raise OSError(errno.EISDIR, "Is a directory")
            return log(name, who, text, *a, **kw)

        def slow(cmd, kw):
            waits.append(cmd)
            if len(waits) > 1:  # the drainer went on and retried: end it rather than loop forever
                raise SystemExit
            raise subprocess.TimeoutExpired(cmd, kw["timeout"])
        with unittest.mock.patch.dict(os.environ, self.env), self.fake_ps(turns, slow), \
                unittest.mock.patch.object(mod.messages, "log", broken), self.assertRaises(SystemExit):
            mod.drain("lead")  # the note goes through log_quietly, in messages
        self.assertEqual((len(waits), len(failed)), (1, 1))
        self.assertEqual(q.read_text(), before)
        self.assertNotIn("turn failed", bob.read_text() if bob.exists() else "")

    def test_a_result_mark_that_cant_be_written_still_delivers_the_reply(self):
        mod, turns = self.in_process()
        self.coteam("hire", "bob", "--role", "x")
        self.coteam("say", "lead", "question", COTEAM_MEMBER="bob", CODEX_SANDBOX="1")  # queued, no drainer
        log, failed = turns.log, []

        def broken(name, who, text, *a, **kw):
            if a[:1] == ("result",):
                failed.append(text)
                raise OSError(errno.ENOSPC, "No space left on device")
            return log(name, who, text, *a, **kw)
        with unittest.mock.patch.dict(os.environ, self.env), unittest.mock.patch.object(turns, "log", broken):
            mod.drain("lead")
        self.assertEqual(len(failed), 1)
        self.wait_for(lambda: any(e["kind"] == "reply" for e in self.log("bob")), "the reply")
        self.wait_idle("bob")
        replies = [e["text"] for e in self.log("bob") if e["kind"] == "reply"]
        self.assertEqual(len(replies), 1)
        self.assertIn("echo:", replies[0])
        self.assertNotIn("turn failed", replies[0])
        self.assertEqual([e for e in self.log("lead") if e["kind"] == "error"], [])

    def test_shutdown_terms_the_cli_when_ps_fails(self):
        mod, turns = self.in_process()
        cli, drain = self.cli_stand_in(), self.cli_stand_in()
        mod.run_file("lead.drain").write_text(str(drain.pid))
        mod.run_file("lead.pid").write_text(f"{cli.pid}\n{turns.started(cli.pid)}")

        def timeout():
            raise mod.Err("ps timed out; try again")
        with unittest.mock.patch.object(sys.modules["coteam_lib.stop"], "ps_table", timeout):
            mod.halt("lead")
        self.assertEqual(cli.wait(timeout=5), -signal.SIGTERM)  # not left running with its pid file gone

    def test_a_stop_that_misses_keeps_the_reply(self):
        mod, turns = self.in_process()
        self.coteam("hire", "bob", "--role", "x")
        self.coteam("say", "lead", "NAP", COTEAM_MEMBER="bob")  # a reply goes back to bob
        pidfile = mod.run_file("lead.pid")
        self.wait_for(lambda: pidfile.exists() and len(pidfile.read_text().split("\n")) == 2, "lead's turn")

        def late(pid, start):  # the CLI finishes its answer between Stop's check and its TERM
            time.sleep(2)
            return None
        with unittest.mock.patch.object(sys.modules["coteam_lib.stop"], "stop_turn", late), self.assertRaisesRegex(mod.Err, "lead isn't working"):
            mod.stop("lead")
        self.wait_for(lambda: any(e["text"] == "echo: [from bob]\nNAP" for e in self.log("bob")), "the reply to bob")
        self.wait_for(lambda: not pidfile.exists(), "lead's pid file to go")

    def test_stop_drops_nothing_when_the_term_misses(self):
        mod = load_coteam("coteam_mod_stop")
        mod.core.ROOT, mod.core.HOME = self.root, self.home
        mod.use_team("main")
        turns = sys.modules["coteam_lib.turns"]
        cli = subprocess.Popen(["sleep", "60"], start_new_session=True)  # stands in for the turn's CLI
        self.addCleanup(cli.wait)
        self.addCleanup(cli.kill)
        pidfile, q = mod.run_file("lead.pid"), self.home / "queue" / "lead.jsonl"
        pidfile.write_text(f"{cli.pid}\n" + subprocess.run(["ps", "-o", "lstart=", "-p", str(cli.pid)], capture_output=True, text=True).stdout.strip())
        q.parent.mkdir(exist_ok=True)
        q.write_text(json.dumps({"from": "you", "kind": "msg", "text": "next"}) + "\n")

        def gone(*_):
            raise ProcessLookupError  # the CLI exited between the check and the TERM
        with mod.locked("lead.run"), unittest.mock.patch.object(turns.os, "killpg", gone):  # busy
            with self.assertRaisesRegex(mod.Err, "lead isn't working"):
                mod.stop("lead")
        self.assertIn("next", q.read_text())
        self.assertTrue(pidfile.exists())

    def test_stop_with_a_damaged_queue(self):
        self.background_api()
        a = self.new_topic()
        queue = self.home / "queue" / "lead.jsonl"
        run = self.root / "teams" / ".run-main"

        def turn(text, topic=None):
            self.assertEqual(self.post("/api/say", {"name": "lead", "text": text, "topic": topic})[0], 200)
            self.wait_for(lambda: (run / "lead.pid").exists() and (run / "lead.pid").read_text().split(), "the turn")
            return int((run / "lead.pid").read_text().split()[0])

        # a line too deeply nested to parse is a damaged line: it doesn't break Stop halfway, nor the queue's readers
        cli = turn("SLOW", a)
        self.assertEqual(self.post("/api/say", {"name": "lead", "text": "dropped", "topic": a})[0], 200)
        with queue.open("a") as f:
            f.write("[" * 100000 + "\n")
        self.assertEqual(self.post("/api/say", {"name": "lead", "text": "SLOW next"})[0], 200)
        self.assertEqual([q["text"] for q in self.get_api("/api/queue/lead")], ["dropped", "SLOW next"])
        self.assertEqual(self.lead_topics()[a]["queued"], 1)
        self.assertEqual(self.post("/api/queue-drop", {"name": "lead", "id": "nope"}), (400, {"error": "already started or gone"}))
        self.assertEqual(self.post("/api/stop", {"name": "lead", "turn": cli})[0], 200)
        self.wait_for(lambda: self.calls_list()[-1]["prompt"].startswith("SLOW next"), "the plain message to run")
        texts = [e["text"] for e in self.log("lead")]
        self.assertIn("stopped by you", texts)
        self.assertTrue(any(t.startswith("dropped a damaged queue line") for t in texts))
        self.assertNotIn("dropped", [c["prompt"] for c in self.calls_list()])
        self.coteam("stop", "lead")
        self.wait_idle("lead")
        # a queue that can't be read at all never blocks Stop (a member could make itself unstoppable), and is left alone
        cli = turn("SLOW")
        queue.unlink(missing_ok=True)
        queue.mkdir()
        status, out = self.post("/api/stop", {"name": "lead", "turn": cli})
        self.assertEqual(status, 400)
        self.assertIn("not a plain file", out["error"])
        self.wait_for(lambda: not self.alive(cli), "the CLI to die")
        self.assertEqual(self.log("lead")[-1]["text"], "stopped by you")
        self.assertTrue(queue.is_dir())
        queue.rmdir()

    def test_bad_values_in_background_tasks_are_dropped(self):
        mod = load_coteam("coteam_bgsafe")
        mod.core.ROOT, mod.core.HOME = self.root, self.home
        mod.use_team("main")
        f = self.home / "logs" / "lead.background.json"
        f.parent.mkdir(exist_ok=True)
        good = {"description": "build", "since": "2020-01-01T00:00:00+00:00", "agent": False}
        with unittest.mock.patch.object(mod.views, "busy", lambda name: True):
            f.write_text('[{"description": "build", "since": "2020-01-01T00:00:00+00:00", "agent": false, "id": NaN, "out": [1], "step": 1e999},'
                         ' {"description": Infinity, "since": "x"}, {"since": "x"}, 7, "x", null]')
            self.assertEqual(mod.background("lead"), [good])
            f.write_text(json.dumps([{**good, "agent": "false", "id": True, "out": False, "command": True, "step": True}]))
            self.assertEqual(mod.background("lead"), [{"description": "build", "since": good["since"]}])
            for text in ("Infinity", "{}", "[" * 100000):
                f.write_text(text)
                self.assertEqual(mod.background("lead"), [], text[:20])

    def test_background_stop_survives_a_damaged_tasks_file(self):
        mod = load_coteam("coteam_bgstopsafe")
        mod.core.ROOT, mod.core.HOME = self.root, self.home
        mod.use_team("main")
        f = self.home / "logs" / "lead.background.json"
        f.parent.mkdir(exist_ok=True)
        with unittest.mock.patch.object(sys.modules["coteam_lib.stop"], "busy", lambda name: True), unittest.mock.patch.object(sys.modules["coteam_lib.stop"], "read_pid", lambda p: 1):
            for text in ("[" * 100000, '[{"id": "bg1", "out": "x"}]', "{}"):
                f.write_text(text)
                with self.assertRaisesRegex(mod.Err, "can't be stopped"):
                    mod.stop_task("lead", "bg1")

    def test_stop_checks_the_turn_before_dropping_the_queue(self):
        self.coteam("hire", "bob", "--role", "x")
        self.coteam("say", "bob", "waiting", CODEX_SANDBOX="1")  # queued, no drainer: bob is idle
        self.assertIn("bob isn't working", self.coteam("stop", "bob", ok=False).stderr)
        self.assertIn("waiting", (self.home / "queue" / "bob.jsonl").read_text())  # a failed Stop drops nothing
        _, cli = self.slow_turn(self.home)
        self.coteam("say", "lead", "next up")
        self.background_api()
        with urllib.request.urlopen(f"http://127.0.0.1:{self.api_port}/api/members?team=main") as r:
            self.assertEqual(next(m for m in json.loads(r.read()) if m["name"] == "lead")["turn"], cli)
        # every team-scoped call names its team (the page always does): no default team
        self.assertEqual(self.post("/api/stop", {"team": "", "name": "lead"}), (400, {"error": "no team given"}))
        with self.assertRaises(urllib.error.HTTPError) as e:
            urllib.request.urlopen(f"http://127.0.0.1:{self.api_port}/api/members")
        self.assertEqual((e.exception.code, json.loads(e.exception.read())), (400, {"error": "no team given"}))
        # the page saw an earlier turn: this Stop came late and must leave the running turn and its queue alone
        self.assertEqual(self.post("/api/stop", {"name": "lead", "turn": cli + 1}), (400, {"error": "that turn already ended; lead is on the next one"}))
        self.assertTrue(self.alive(cli))
        self.assertIn("next up", (self.home / "queue" / "lead.jsonl").read_text())
        # the page's Stop must name a turn (between turns it has none); `coteam stop` needn't
        self.assertEqual(self.post("/api/stop", {"name": "lead"}), (400, {"error": "no turn to stop yet; try again in a moment"}))
        self.assertTrue(self.alive(cli))
        self.assertIn("next up", (self.home / "queue" / "lead.jsonl").read_text())
        self.assertEqual(self.post("/api/stop", {"name": "lead", "turn": cli})[0], 200)
        self.wait_for(lambda: not self.alive(cli), "the CLI to die")
        self.assertFalse((self.home / "queue" / "lead.jsonl").exists())

    def test_process_dying_after_first_reply(self):
        self.bg_turn("BGDIE")
        self.wait_for(lambda: len(self.rita_replies()) == 2, "the notice")
        self.assertEqual(self.rita_replies()[0], "echo: [from lead]\nBGDIE")  # kept, and sent once
        self.assertIn("exit 3", self.rita_replies()[1])
        self.assertIn("exit 3", [e for e in self.log("rita") if e["kind"] == "error"][-1]["text"])

    def test_failed_turn_tells_the_member_who_sent_it(self):
        self.coteam("hire", "rita", "--role", "x", "--repo", str(self.repo))
        errs = lambda: [e["text"] for e in self.log("rita") if e["kind"] == "error"]  # noqa: E731
        replies = lambda: [e["text"] for e in self.log("lead") if e["from"] == "rita" and e["kind"] == "reply"]  # noqa: E731
        self.coteam("say", "rita", "FAIL", COTEAM_MEMBER="lead")  # the CLI reports an error
        self.wait_for(replies, "the failure reply")
        self.assertIn("turn failed", replies()[0])
        self.wait_idle("rita")  # or its drainer, with the working CLI, takes the next messages
        # the lead's own turn on that reply too: when it ends, its drainer kicks any member with queued messages, with the lead's
        # working CLI, so a message sent while it runs could be answered by the working CLI instead of failing to start
        self.wait_idle("lead")
        # the CLI can't even start: the drainer survives, logs it, tells the sender, and goes on to the next message
        gone = str(self.tmp / "no-such-cli")
        self.coteam("say", "rita", "one", COTEAM_MEMBER="lead", COTEAM_CLAUDE=gone)
        self.coteam("say", "rita", "two", COTEAM_MEMBER="lead", COTEAM_CLAUDE=gone)
        self.wait_for(lambda: len(replies()) == 3, "both start failures")
        self.assertTrue(all("FileNotFoundError" in r for r in replies()[1:]), replies())
        self.assertEqual(sum("FileNotFoundError" in e for e in errs()), 2)
        self.coteam("say", "rita", "FAIL")  # the human's message: logged, nobody is pinged
        self.wait_for(lambda: len(errs()) == 4, "the human's failure")
        time.sleep(0.5)
        self.assertEqual(len(replies()), 3)

    def test_a_crash_mid_turn_stops_that_cli_before_the_next_message(self):
        self.coteam("hire", "rita", "--role", "x", "--repo", str(self.repo))
        replies = lambda: [e["text"] for e in self.log("lead") if e["from"] == "rita" and e["kind"] == "reply"]  # noqa: E731
        self.coteam("say", "rita", "BADLINE", COTEAM_MEMBER="lead")
        self.wait_for(lambda: any("AttributeError" in r for r in replies()), "the crash reply")
        old = int(Path(str(self.calls) + ".pid").read_text())
        self.wait_for(lambda: not self.alive(old), "the old CLI to be gone")
        self.assertFalse((self.root / "teams" / ".run-main" / "rita.pid").exists())
        self.assertTrue(any("AttributeError" in e["text"] for e in self.log("rita") if e["kind"] == "error"))
        self.coteam("say", "rita", "ping", COTEAM_MEMBER="lead")
        self.wait_for(lambda: "echo: [from lead]\nping" in replies(), "the next message's turn")


if __name__ == "__main__":
    unittest.main()
