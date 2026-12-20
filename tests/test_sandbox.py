"""The sandbox, and files members can write: python3 tests/par.py -k test_sandbox."""
# Before you change this, read docs/dev/tests.md and docs/dev/sandbox.md.
from base import *


class SandboxTest(CoteamTest):
    def test_sandboxed_say_waits_for_the_senders_turn(self):
        self.coteam("settings", "--sandbox", "on")
        self.coteam("hire", "bob", "--role", "x")
        self.coteam("say", "lead", "from bob", COTEAM_MEMBER="bob")  # maybe inside bob's sandbox: no drainer from there
        time.sleep(0.5)
        self.assertEqual(self.calls_list(), [])
        self.coteam("say", "bob", "hi")  # bob's turn ends, then his drainer starts the lead
        self.wait_for(lambda: any(c["prompt"].endswith("from bob") for c in self.calls_list()), "the lead's turn")

    def test_pid_files_out_of_members_reach(self):
        victim = subprocess.Popen(["sleep", "60"], start_new_session=True)  # what a member would like coteam to kill
        self.addCleanup(victim.wait)
        self.addCleanup(victim.kill)
        _, cli = self.slow_turn(self.home)
        for f in ("lead.pid", "lead.drain"):  # the team folder (locks/) is a member's to write
            (self.home / "locks" / f).write_text(str(victim.pid))
        pidfile = self.root / "teams" / ".run-main" / "lead.pid"
        real = pidfile.read_text()
        # garbage, or a pid without the start time that proves it is still the turn's CLI (a stale file while the run lock
        # is held, say a new drainer's that hasn't cleared it yet): nothing is signalled, nothing dropped
        self.coteam("say", "lead", "queued")
        for text in ("garbage", str(victim.pid), f"{victim.pid}\nMon Jan  1 00:00:00 2024"):
            pidfile.write_text(text)
            res = self.coteam("stop", "lead", ok=False)
            self.assertRegex(res.stderr, "isn't working|can't be stopped here")  # a bare pid is what a turn without ps records
            self.assertNotIn("Traceback", res.stderr)
            self.assertIsNone(victim.poll(), text)
            self.assertIn("queued", (self.home / "queue" / "lead.jsonl").read_text())
        pidfile.write_text(real)
        self.coteam("stop", "lead")
        self.wait_for(lambda: not self.alive(cli), "the turn to stop")
        self.coteam("shutdown")
        time.sleep(0.2)
        self.assertIsNone(victim.poll())

    def test_damaged_queue_lines_are_dropped_and_logged(self):
        q = self.home / "queue" / "lead.jsonl"
        good = json.dumps({"id": "a1", "ts": "x", "from": "you", "kind": "msg", "text": "good one"})
        q.write_text('{"broken\n\n[1, 2]\n{"from": "you", "text": "no kind"}\n' + good + "\n")
        self.coteam("_drain", "lead", str(time.time()))
        self.assertEqual([c["prompt"] for c in self.calls_list()], ["good one"])
        self.assertEqual(q.read_text(), "")
        errors = [e["text"] for e in self.log("lead") if e["kind"] == "error"]
        self.assertEqual(errors, ['dropped a damaged queue line: {"broken', "dropped a damaged queue line: [1, 2]",
                                  'dropped a damaged queue line: {"from": "you", "text": "no kind"}'])
        mod = load_coteam("coteam_mod_qcrash")
        mod.core.ROOT, mod.core.HOME = self.root, self.home
        mod.use_team("main")
        q.write_text("[1, 2]\n" + good + "\n")
        self.assertEqual([i["text"] for i in mod.queue_list("lead")], ["good one"])  # a JSON array line is skipped, not an error
        with unittest.mock.patch.object(mod.messages, "log", unittest.mock.Mock(side_effect=OSError("disk full"))):
            self.assertEqual(mod.pop("lead")["text"], "good one")  # a failed log can't lose the message pop took out
        # a crash while rewriting the queue keeps the old one whole
        q.write_text(good + "\n" + good + "\n")
        def half(p, text):
            with open(p, "w") as f:
                f.write(text[:10])
            raise OSError("disk full")
        with unittest.mock.patch.object(mod.core, "write_safe", half), unittest.mock.patch.object(mod.messages, "write_safe", half):
            for fn in (lambda: mod.pop("lead"), lambda: mod.send("lead", "x", first=True), lambda: mod.drop("lead", "a1", "", "", "")):
                with self.assertRaises(OSError):
                    fn()
                self.assertEqual(q.read_text(), good + "\n" + good + "\n")
        # the rewrite is staged where members can't write: a symlink a member swaps into queue/ can't become the queue
        real = mod.core.write_safe
        def swap(p, text):
            real(p, text)
            if Path(p).parent == self.home / "queue":
                os.unlink(p)
                os.symlink(self.tmp / "elsewhere", p)
        with unittest.mock.patch.object(mod.core, "write_safe", swap):
            mod.pop("lead")
        self.assertFalse(q.is_symlink())
        self.assertEqual(q.read_text(), good + "\n")

    def test_replace_safe_closes_its_folders(self):
        from coteam_lib import core
        with unittest.mock.patch.object(core, "ROOT", self.root):
            fds = len(os.listdir("/dev/fd"))
            for _ in range(3):
                with self.assertRaises(FileNotFoundError):  # the target's folder is gone after the temp was written
                    core.replace_safe(self.home / "gone" / "q.jsonl", "x", self.home / "logs" / "q.tmp")
            self.assertEqual(len(os.listdir("/dev/fd")), fds)

    def test_planted_logs_queues_and_json_files_are_not_followed(self):
        self.coteam("hire", "bob", "--role", "x")
        self.coteam("hire", "ann", "--role", "x")
        self.coteam("say", "ann", "hi")
        self.wait_for(lambda: len(self.calls_list()) == 1, "ann's first turn")
        self.wait_idle("ann")
        self.slow_turn(self.home, "bob")  # busy: its background tasks are read
        self.addCleanup(subprocess.run, [sys.executable, str(COTEAM), "stop", "bob"], env=self.env, capture_output=True)  # if it fails
        out, logs = self.tmp / "outside", self.home / "logs"
        out.mkdir()
        (out / "secret.txt").write_text("SECRET")
        entry = {"ts": "2099-01-01T00:00:00+00:00", "from": "you", "kind": "msg", "text": "SECRET https://secret.example"}
        planted = {  # where a member plants it: what coteam would show or run if it followed the link
            logs / "ann.jsonl": json.dumps(entry) + "\n", self.home / "queue" / "ann.jsonl": json.dumps({"id": "x", **entry}) + "\n",
            logs / "bob.background.json": json.dumps([{"id": "bg1", "description": "SECRET", "out": str(out / "secret.txt")}]),
            logs / "files.json": json.dumps({str(out / "secret.txt"): {"by": "ann", "ts": "2099-01-01T00:00:00+00:00"}}),
            self.home / "pins" / "ann.json": json.dumps([{"key": "k", "who": "SECRET", "ts": "t", "text": "SECRET"}]),
            logs / "ann.commands.json": json.dumps([{"name": "SECRET"}])}
        with socket.socket() as sk:
            sk.bind(("127.0.0.1", 0))
            port = sk.getsockname()[1]
        server = subprocess.Popen([sys.executable, str(COTEAM), "ui", "--port", str(port)], env=self.env, stdout=subprocess.PIPE, text=True)
        self.addCleanup(server.wait)
        self.addCleanup(server.kill)
        server.stdout.readline()

        def call(url, body=None):
            url, body = as_main(url, body)
            req = urllib.request.Request(f"http://127.0.0.1:{port}{url}", data=None if body is None else json.dumps(body).encode(),
                                         headers={"Content-Type": "application/json"} if body is not None else {})
            try:
                with urllib.request.urlopen(req, timeout=10) as r:  # a fifo read would hang here
                    return r.status, r.read().decode()
            except urllib.error.HTTPError as e:
                return e.code, e.read().decode()
        (self.home / "pins").mkdir(exist_ok=True)
        for i, plant in enumerate((os.mkfifo, None)):
            for f, text in planted.items():
                f.unlink(missing_ok=True)
                if plant:
                    plant(f)
                else:
                    (out / f"{i}-{f.name}").write_text(text)
                    f.symlink_to(out / f"{i}-{f.name}")
            for url in ("/api/members", "/api/overview", "/api/log/ann?after=0", "/api/log/ann?limit=200", "/api/queue/ann",
                        "/api/files", "/api/links", "/api/pins/ann", "/api/commands?name=ann", f"/api/file?path={out / 'secret.txt'}"):
                code, body = call(url)
                self.assertEqual(code, 404 if "/file?" in url else 200, (url, body))
                self.assertNotIn("SECRET", body, url)
            self.assertEqual(call("/api/bgstop", {"name": "bob", "id": "bg1"})[0], 400)
            self.assertIn("isn't running", call("/api/bgstop", {"name": "bob", "id": "bg1"})[1])
            subprocess.run([sys.executable, str(COTEAM), "_drain", "ann"], env=self.env, timeout=20, check=True)  # no hang, no turn
        self.assertEqual(len(self.calls_list()), 2)  # ann's first turn and bob's slow one
        self.assertFalse(any("SECRET" in c["prompt"] for c in self.calls_list()))
        self.coteam("stop", "bob")
        self.wait_idle("bob")

    def test_files_json_written_by_a_member_cant_break_turns_or_the_page(self):
        mod = load_coteam("coteam_mod2")
        mod.core.ROOT, mod.core.HOME = self.root, self.home
        f = mod.run_file("files.json")
        good = {"by": "lead", "ts": "2026-01-01T00:00:00+00:00"}
        for text, want in (("[]", None), ("nope", None), ('{"a": 1}', {}), (json.dumps({"/a.pdf": good, "/b": {"by": "../../x", "ts": "t"},
                           "/c": {"by": 1, "ts": "t"}, "/d": {"by": "lead", "ts": 5}, "/e": {"by": "lead"}}), {"/a.pdf": good})):
            f.write_text(text)
            self.assertEqual(mod.read_files(), want, text)
            mod.record_files("lead", str(self.tmp), [], "")  # a turn's record still works: a list here was a TypeError
            self.assertEqual([x["path"] for x in mod.team_files()], list(want or {}))  # nothing that would raise
        with self.assertRaises(mod.Err):  # a ".." can't walk out of the root either, whatever names the path
            mod.open_safe(mod.path("logs", "..", "..", "..", "..", "x"), "rb")
        # members can write logs/, so the list lives in the run folder: one a member writes there (or swaps in with
        # its own logs/ folder, which a lock on the file alone can't stop) lists nothing
        f.write_text(json.dumps({"/a": good}))
        (self.home / "logs" / "files.json").write_text(json.dumps({str(self.tmp / "secret"): good}))
        self.assertEqual(mod.read_files(), {"/a": good})

    def test_pins_that_cant_be_read_arent_written_over(self):
        mod, p = self.in_process()[0], self.home / "pins" / "lead.json"
        p.parent.mkdir(exist_ok=True)
        for text in ("", "  \n", "[nope"):
            p.write_text(text)
            with self.assertRaises(ValueError):
                mod.set_pin("lead", "k", "you", "t", "hi", True)
            self.assertEqual(p.read_text(), text)
        p.unlink()
        p.symlink_to(self.tmp / "elsewhere.json")
        (self.tmp / "elsewhere.json").write_text("[]")
        with self.assertRaises(mod.Err):
            mod.set_pin("lead", "k", "you", "t", "hi", True)
        self.assertTrue(p.is_symlink())
        self.assertEqual(mod.read_pins("lead"), [])  # the page still shows the chat
        p.unlink()
        self.assertEqual([x["key"] for x in mod.set_pin("lead", "k", "you", "t", "hi", True)], ["k"])

    def test_bad_pins_are_dropped_and_not_written_over(self):
        mod, p = self.in_process()[0], self.home / "pins" / "lead.json"
        p.parent.mkdir(exist_ok=True)
        good = {"key": "k", "who": "you", "ts": "t", "text": "hi"}
        bad = ['{"key": "n", "who": "you", "ts": NaN, "text": "x"}', '{"key": "i", "who": "you", "ts": "t", "text": 1e999}',
               '{"key": "l", "who": ["you"], "ts": "t", "text": "x"}', '{"key": "short"}', '"x"', "null"]
        for text, want in (("[%s]" % ", ".join([json.dumps(good), *bad]), [good]), ('{"key": "k"}', []), ("{}", []), ("Infinity", []), ("[" * 100000, [])):
            p.write_text(text)
            self.assertEqual(mod.read_pins("lead"), want, text[:40])
            with self.assertRaises(ValueError):  # an edit would lose what was dropped
                mod.set_pin("lead", "new", "you", "t", "hi", True)
            self.assertEqual(p.read_text(), text)

    def test_planted_team_files_are_not_followed(self):
        for name in ("bob", "cat", "dan"):
            self.coteam("hire", name, "--role", "x")
        roles, shared, secret = self.home / "roles", self.home / "shared.md", self.tmp / "secret"
        secret.write_text("SECRET")
        shared.unlink()
        shared.symlink_to(secret)
        for name in ("bob", "cat", "dan"):
            (roles / f"{name}.md").unlink()
        os.mkfifo(roles / "bob.md")  # an open that waits for a writer would hang the turn
        os.link(secret, roles / "cat.md")
        (roles / "dan.md").write_bytes(b"caf\xff\r\nline two\r\n")  # bad bytes don't fail it either; newlines as read_text
        system = lambda: [c["argv"][c["argv"].index("--append-system-prompt") + 1] for c in self.calls_list()]  # noqa: E731
        for i, name in enumerate(("bob", "cat", "dan")):
            self.coteam("say", name, "one")
            self.wait_for(lambda: len(self.calls_list()) == i + 1, f"{name}'s turn")
            self.assertNotIn("SECRET", system()[i])
            self.wait_idle(name)
        self.assertIn("Your role:\ncaf\ufffd\nline two\n\n", system()[2])
        with socket.socket() as sk:
            sk.bind(("127.0.0.1", 0))
            port = sk.getsockname()[1]
        server = subprocess.Popen([sys.executable, str(COTEAM), "ui", "--port", str(port)], env=self.env, stdout=subprocess.PIPE, text=True)
        self.addCleanup(server.wait)
        self.addCleanup(server.kill)
        server.stdout.readline()

        def view():
            for url in ("/api/members?team=main", "/api/settings?team=main", "/api/overview"):
                with urllib.request.urlopen(f"http://127.0.0.1:{port}{url}", timeout=10) as r:
                    body = r.read().decode()
                self.assertEqual(r.status, 200, url)
                self.assertNotIn("SECRET", body, url)
        view()
        outside = self.tmp / "outside"  # the whole folder swapped for a link
        outside.mkdir()
        for name in ("lead", "bob", "cat", "dan"):
            (outside / f"{name}.md").write_text("SECRET")
        shutil.rmtree(roles)
        roles.symlink_to(outside)
        view()

    def test_a_nested_log_line_is_damaged(self):
        self.background_api()
        a = self.new_topic()
        ts = time.strftime("%Y-%m-%dT%H:%M:%S+00:00", time.gmtime())
        line = lambda text: json.dumps({"ts": ts, "from": "you", "kind": "msg", "text": text, "topic": a, "incoming": True})  # noqa: E731
        nested = lambda text, x: line(text)[:-1] + ', "x": ' + x + "}"  # noqa: E731
        bad = [nested("needle http://github.com/o/r/pull/1", "[" * 100000),  # too deep to parse
               nested("needle http://github.com/o/r/pull/2", "[" * 990 + "]" * 990),  # parses, but could overflow the reply's encoder
               nested("needle", "{}")]
        # numbers a browser's JSON.parse refuses, so one would blank the whole chat
        numbers = [nested("needle", "Infinity"), nested("needle", "1e999")]
        log = self.home / "logs" / "lead.jsonl"
        log.parent.mkdir(exist_ok=True)
        log.write_text("".join(l + "\n" for l in [bad[2], line("needle one"), bad[1], bad[2], line("needle two http://github.com/o/r/pull/3"), *numbers, bad[0]]))  # all within the tails' 128 KB
        for url in ("/api/log/lead", f"/api/log/lead?topic={a}"):
            d = self.get_api(url)
            self.assertEqual(([e["text"][:10] for e in d["entries"]], d["next"]), (["needle one", "needle two"], 8), url)
        self.assertEqual([h["text"][:10] for h in self.get_api("/api/search/lead?q=needle")["hits"]], ["needle two", "needle one"])
        # the log tails (dashboard, Live) and the Artifacts links skip them too
        team = self.get_api("/api/overview")["teams"][0]
        self.assertNotIn("unreadable", team)
        lead = next(m for m in team["members"] if m["name"] == "lead")
        self.assertEqual(lead["last"], ts)
        self.assertEqual([t["text"][:10] for t in self.get_api("/api/live")["teams"][0]["members"][0]["turns"]], ["needle one", "needle two"])
        self.assertEqual([x["url"] for x in self.get_api("/api/links")], ["http://github.com/o/r/pull/3"])
        # a member's first line (when they joined) as well
        mod = load_coteam("coteam_nest")
        mod.core.ROOT, mod.core.HOME = self.root, self.home
        self.assertIsNone(mod.joined("lead"))
        # a queue line forged with a nested time still shows in the chat: coteam's own line for it stays flat
        queue = self.home / "queue" / "lead.jsonl"
        queue.parent.mkdir(exist_ok=True)
        queue.write_text(json.dumps({"from": "you", "kind": "msg", "text": "forged", "ts": [1]}) + "\n")
        self.coteam("resume")
        self.wait_for(lambda: any(c["prompt"] == "forged" for c in self.calls_list()), "the forged message's turn")
        self.wait_idle("lead")
        self.assertIn("forged", [e["text"] for e in self.get_api("/api/log/lead")["entries"]])

    def test_bad_values_in_slash_commands_are_dropped(self):
        self.background_api()
        f = self.home / "logs" / "lead.commands.json"
        f.parent.mkdir(exist_ok=True)
        for text, want in (('["compact", NaN, 1e999, ["x"], {"a": 1}, null, "cost"]', ["compact", "cost"]),
                           ('{"a": Infinity}', []), ("[" * 100000, [])):
            f.write_text(text)
            self.assertEqual(self.get_api("/api/commands?name=lead"), want, text[:20])

    def test_bad_id_or_time_in_a_queue_line_is_ignored(self):
        mod = load_coteam("coteam_qsafe")
        mod.core.ROOT, mod.core.HOME = self.root, self.home
        mod.use_team("main")
        q = self.home / "queue" / "lead.jsonl"
        q.parent.mkdir(exist_ok=True)
        q.write_text("".join('{"from": "you", "kind": "msg", "text": "%s", "id": %s, "ts": %s}\n' % x for x in (
            ("a", "NaN", "Infinity"), ("b", "[1]", '{"x": 1}'), ("c", "7", "1e999"))))
        items = mod.queue_list("lead")
        self.assertEqual([(i["id"], i["ts"], i["text"]) for i in items], [(None, None, t) for t in "abc"])
        for i in items:  # what the page sends back still finds the line, so it can be removed
            mod.drop("lead", "", "", i["from"], i["text"])
        self.assertEqual(q.read_text(), "")

    def test_json_files_are_replaced_whole(self):
        # team.json is written through a temp file, so no .tmp is left and a failed write keeps the old file
        self.coteam("settings", "--autocompact", "60000")
        self.assertEqual(json.loads((self.home / "team.json").read_text())["autocompact"], 60000)
        self.assertEqual([p for p in os.listdir(self.home) if p.endswith(".tmp")], [])

    def test_sandbox_setting(self):
        def last(name, text):  # one turn for the member, then its recorded call
            n = len(self.calls_list())
            self.coteam("--team", "main", "say", name, text)
            self.wait_for(lambda: len(self.calls_list()) == n + 1, f"{name}'s turn")
            return self.calls_list()[-1]
        self.coteam("hire", "ann", "--role", "x", "--repo", str(self.repo))
        self.coteam("hire", "bob", "--role", "x", "--repo", str(self.repo), "--cli", "codex")
        self.assertIn("sandbox: -", self.coteam("settings").stdout)
        # off (absent or false): Claude's argv has no sandbox flag at all
        off = last("ann", "one")
        self.assertNotIn("--settings", off["argv"])
        self.coteam("settings", "--sandbox", "off")
        self.assertEqual(last("ann", "two")["argv"][:-2], off["argv"][:-2])  # all but the session flag and id
        for bad in ("maybe", "2"):
            self.coteam("settings", "--sandbox", bad, ok=False)
        # on: Claude gets its own sandbox as --settings JSON; `coteam *` is always excluded
        self.coteam("settings", "--sandbox", "on", "--allow-domains", "example.com, *.github.com\nexample.com", "--unsandboxed", "docker *")
        out = self.coteam("settings").stdout
        self.assertIn("sandbox: true", out)
        self.assertIn("allow_domains: example.com, *.github.com", out)  # deduplicated, one per line in the file
        a = last("ann", "three")
        box = json.loads(a["argv"][a["argv"].index("--settings") + 1])["sandbox"]
        self.assertEqual((box["enabled"], box["allowUnsandboxedCommands"], box["failIfUnavailable"]), (True, False, True))
        cfg_a = json.loads(a["argv"][a["argv"].index("--settings") + 1])
        # only the coteam commands that must write the roster or start a receiver; settings stays sandboxed
        self.assertEqual(box["excludedCommands"][:2], ["docker *", "coteam say *"])
        self.assertIn("coteam hire *", box["excludedCommands"])
        self.assertIn("coteam groups *", box["excludedCommands"])
        self.assertFalse([c for c in box["excludedCommands"] if c.startswith(("coteam *", "coteam settings"))])
        # no localhost (the coteam server's API), and unlisted hosts refused outright
        self.assertEqual(box["network"], {"allowedDomains": ["example.com", "*.github.com"], "allowLocalBinding": False, "strictAllowlist": True})
        home, gitdir = self.home.resolve(), Path(self.repo, ".git").resolve()
        locked = [str(home / "team.json"), str(home / "roster.json"), str(home / "roster.json.tmp"), str(home / "worktrees" / "*" / ".git"),
                  str(home / "worktrees" / "*" / ".claude"), str(gitdir / "hooks"), str(gitdir / "config"),
                  str(gitdir / "worktrees" / "*" / "commondir")]
        # main is a team like any other: its folder is teams/main, so the root (teams/, templates, the shutdown marker) is outside it
        self.assertEqual(a["argv"][a["argv"].index("--add-dir") + 1], str(home))
        for p in locked:  # in the sandbox and for the file tools, which the sandbox doesn't cover
            self.assertIn(p, box["filesystem"]["denyWrite"])
            self.assertIn(f"Edit(/{p})", cfg_a["permissions"]["deny"])
        # a glob locks the name only: a locked folder's contents too, and the worktrees stay put (their own contents writable)
        self.assertIn(str(home / "worktrees" / "*" / ".claude" / "**"), box["filesystem"]["denyWrite"])
        self.assertNotIn(str(home / "worktrees" / "*"), box["filesystem"]["denyWrite"])  # it would lock the member's own worktree
        self.assertNotIn(f"Edit(/{home / 'worktrees' / '*'}/**)", cfg_a["permissions"]["deny"])
        self.assertIn("WebFetch", cfg_a["permissions"]["deny"])  # it would skip the domain list
        self.assertTrue(cfg_a["permissions"]["blockWritesOutsideWorkingDirectories"])
        self.assertIn("You run in a sandbox", a["argv"][a["argv"].index("--append-system-prompt") + 1])
        self.assertIn("Run coteam commands plain, as their own command: no `cd x &&`", a["argv"][a["argv"].index("--append-system-prompt") + 1])
        # members can't change a sandboxed team's settings; locally listed hosts are refused (they reach the coteam server)
        self.assertIn("can't change", self.coteam("settings", "--sandbox", "off", ok=False, COTEAM_MEMBER="ann").stderr)
        for d in ("localhost", "127.0.0.1", "*", "*.localhost", "localhost:7777", "[::1]:7777", "*.localhost:7777", "::1",
                  "0.0.0.0:80", "127.1", "2130706433", "::ffff:127.0.0.1", "LOCALHOST."):
            self.assertIn("coteam server", self.coteam("settings", "--allow-domains", f"example.com,{d}", ok=False).stderr)
        # hire takes no new repo: git there would run a member's hooks outside the sandbox
        other = self.tmp / "other"
        subprocess.run(["git", "init", "-q", str(other)], check=True)
        self.assertIn("--repo must be", self.coteam("hire", "eve", "--role", "x", "--repo", str(other), ok=False).stderr)
        self.coteam("hire", "eve", "--role", "x", "--repo", str(self.repo))
        self.assertIn("worktree kept", self.coteam("fire", "eve").stdout)  # no git in a sandboxed member's worktree
        self.assertTrue((self.home / "worktrees" / "eve").is_dir())
        # Codex: a permission profile with the same domains; the worktree's git dir is writable for commits, hooks and config are not
        (self.home / "worktrees" / "bob" / ".git").write_text(f"gitdir: {self.tmp}\n")  # roots come from the roster's repo, not this file
        b = last("bob", "four")
        cfg = [b["argv"][i + 1] for i, x in enumerate(b["argv"]) if x == "-c"]
        self.assertNotIn("--dangerously-bypass-approvals-and-sandbox", b["argv"])
        self.assertIn('default_permissions="coteam"', cfg)
        self.assertIn("features.network_proxy=true", cfg)
        fs = next(c for c in cfg if c.startswith("permissions.coteam.filesystem="))
        for w in (home, home / "worktrees" / "bob", gitdir / "worktrees" / "bob", gitdir / "objects", gitdir / "refs", gitdir / "logs"):
            self.assertIn(f'{json.dumps(str(w))}="write"', fs)
        for r in (home / "worktrees", home / "team.json", home / "worktrees" / "bob" / ".git", home / "worktrees" / "bob" / ".codex",
                  gitdir / "worktrees" / "bob" / "commondir"):  # a narrower read wins over a write root
            self.assertIn(f'{json.dumps(str(r))}="read"', fs)
        self.assertNotIn("hooks", fs)
        self.assertNotIn("*", fs)  # codex takes globs for deny only
        net = next(c for c in cfg if c.startswith("permissions.coteam.network="))
        self.assertIn('"example.com"="allow", "*.github.com"="allow"', net)
        self.assertIn('"allow_local_binding"=false', net)
        self.assertIn("You run in a sandbox", b["prompt"])
        # templates carry the settings (as text), so a new team starts sandboxed too
        self.coteam("template-save", "boxed")
        self.coteam("new-team", "Boxed", "--template", "boxed")
        out = self.coteam("--team", "boxed", "settings").stdout
        self.assertIn("sandbox: true", out)
        self.assertIn("unsandboxed: docker *", out)
        # turning it off again returns to the plain argv
        self.coteam("--team", "main", "settings", "--sandbox", "")
        self.assertNotIn("--settings", last("ann", "five")["argv"])

    def test_sandbox_locks_the_root(self):
        # Codex's :workspace makes /tmp and $TMPDIR writable, so with the root there the shared files and other teams need locks
        self.assertTrue(str(self.root.resolve()).startswith(str(Path(tempfile.gettempdir()).resolve())))
        self.coteam("new-team", "Web")
        self.coteam("--team", "main", "settings", "--sandbox", "on")
        self.coteam("--team", "main", "template-save", "boxed")
        (self.root / "teams" / ".run-web").mkdir(exist_ok=True)  # another team's pid files
        self.coteam("--team", "main", "hire", "ann", "--role", "x")
        self.coteam("--team", "main", "hire", "bob", "--role", "x", "--cli", "codex")
        for name in ("ann", "bob"):
            self.coteam("--team", "main", "say", name, "hi")
        self.wait_for(lambda: len(self.calls_list()) == 2, "two turns")
        a, b = sorted(self.calls_list(), key=lambda c: c["argv"][0].endswith("fake_codex.py"))
        r, home = self.root.resolve(), self.home.resolve()
        locked = [r / "teams" / "web", r / "teams" / ".run-web", r / "teams" / ".run-main", r / "templates", r / "shutdown", r / "limits.json", r / "cli-versions.json", r / "cli-versions.json.tmp", r / "cli-versions.json.lock", r / "config.json", r / "config.json.tmp", r / "config.json.lock",
                  ROOT.resolve() / "plugins", r / "plugins", r / "plugins.json", r / "plugins.json.tmp", r / "plugins.json.lock", r / "feeds", r / "plugin-data"]
        cfg = json.loads(a["argv"][a["argv"].index("--settings") + 1])
        deny, edit = cfg["sandbox"]["filesystem"]["denyWrite"], cfg["permissions"]["deny"]
        fs = next(b["argv"][i + 1] for i, x in enumerate(b["argv"]) if x == "-c" and b["argv"][i + 1].startswith("permissions.coteam.filesystem="))
        for p in locked:
            self.assertIn(str(p), deny)
            self.assertIn(f"Edit(/{p}/**)", edit)
            self.assertIn(f'{json.dumps(str(p))}="read"', fs)
        for p in (home, r / "teams", r):  # the own folder stays writable, and so do the folders above it
            self.assertNotIn(str(p), deny)
            self.assertNotIn(f"Edit(/{p}/**)", edit)
            self.assertNotIn(f'{json.dumps(str(p))}="read"', fs)
        self.assertIn(f'{json.dumps(str(home))}="write"', fs)
        # the plugins' secrets: no writing and no reading, in either CLI (and never through the file tools)
        for p in (r / f"plugin-secrets.json{x}" for x in ("", ".tmp", ".lock")):
            self.assertIn(str(p), deny)
            self.assertIn(str(p), cfg["sandbox"]["filesystem"]["denyRead"])
            self.assertIn(f"Read(/{p})", edit)
            self.assertIn(f"Edit(/{p})", edit)
            self.assertIn(f'{json.dumps(str(p))}="deny"', fs)

    def test_sandbox_symlinks(self):
        # coteam writes into the team folder unsandboxed, so a link a sandboxed member planted there must never be followed
        self.coteam("settings", "--sandbox", "on")
        team = (self.home / "team.json").read_bytes()
        role = '{"name":"main","sandbox":null}'
        (self.home / "roles" / "eve.md").symlink_to(self.home / "team.json")
        self.assertIn("not a plain file", self.coteam("hire", "eve", "--role", role, ok=False).stderr)
        (self.home / "roles" / "eve.md").unlink()
        os.link(self.home / "team.json", self.home / "status" / "eve.md")  # a hard link is refused too
        self.assertIn("hard link", self.coteam("hire", "eve", "--role", role, ok=False).stderr)
        self.assertEqual((self.home / "team.json").read_bytes(), team)
        self.assertNotIn("eve", json.loads((self.home / "roster.json").read_text()))
        (self.home / "status" / "eve.md").unlink()
        # a symlinked folder: no write lands in its target
        evil = self.tmp / "evil"
        evil.mkdir()
        (self.home / "queue").rename(self.home / "queue.real")
        (self.home / "queue").symlink_to(evil)
        self.assertIn("not a plain folder", self.coteam("say", "lead", "hi", ok=False).stderr)
        self.assertEqual(list(evil.iterdir()), [])
        (self.home / "queue").unlink()
        (self.home / "queue.real").rename(self.home / "queue")
        # git would check a new worktree out through a planted symlink
        self.coteam("settings", "--repo", str(self.repo))
        (self.home / "worktrees" / "eve").symlink_to(evil)
        self.assertIn("is a symlink", self.coteam("hire", "eve", "--role", "x", "--repo", str(self.repo), ok=False).stderr)
        self.assertEqual(list(evil.iterdir()), [])
        (self.home / "worktrees" / "eve").unlink()
        # planted while git checks out (a post-checkout hook stands in for the member): the rename refuses it
        hook = self.repo / ".git" / "hooks" / "post-checkout"
        subprocess.run(["git", "-C", str(self.repo), "config", "core.hooksPath", str(hook.parent)], check=True)  # over a global one
        for plant in (f"ln -s '{evil}' '{self.home}/worktrees/eve'", f"mkdir -p '{self.home}/worktrees/eve/x'"):
            hook.write_text(f"#!/bin/sh\n{plant}\n"); hook.chmod(0o755)
            self.assertIn("appeared during the checkout", self.coteam("hire", "eve", "--role", "x", "--repo", str(self.repo), ok=False).stderr)
            self.assertEqual(list(evil.iterdir()), [])
            self.assertNotIn("eve", json.loads((self.home / "roster.json").read_text()))
            p = self.home / "worktrees" / "eve"
            p.unlink() if p.is_symlink() else shutil.rmtree(p)
            stage = next((self.root / "teams").glob(".stage-*"))
            subprocess.run(["git", "-C", str(self.repo), "worktree", "remove", str(stage / "eve")], check=True)
            stage.rmdir()
        hook.unlink()
        subprocess.run(["git", "-C", str(self.repo), "config", "--unset", "core.hooksPath"], check=True)
        # a worktree swapped for a symlink would move the next turn's writable folder: the turn doesn't start
        self.coteam("hire", "ann", "--role", "x", "--repo", str(self.repo))
        wt = self.home / "worktrees" / "ann"
        self.assertTrue((wt / ".git").is_file())  # checked out in teams/.stage-*, then moved in
        self.assertEqual(list((self.root / "teams").glob(".stage-*")), [])
        wt.rename(self.tmp / "ann-real")
        wt.symlink_to(evil)
        self.coteam("say", "ann", "hi")
        self.wait_for(lambda: any(e["kind"] == "error" and "not a plain folder" in e["text"] for e in self.log("ann")), "ann's refused turn")
        self.assertEqual(self.calls_list(), [])


if __name__ == "__main__":
    unittest.main()
