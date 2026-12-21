"""What the server gives the page: overview, dashboard, members, files, logs: python3 tests/par.py -k test_views."""
# Before you change this, read docs/dev/tests.md and docs/dev/page.md.
from base import *


class ViewsTest(CoteamTest):
    def test_version_marks_changes_and_leaves_the_index_alone(self):
        from coteam_lib import core
        repo = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, repo, True)
        git = lambda *a: subprocess.run(["git", "-C", str(repo), "-c", "user.name=t", "-c", "user.email=t@t", *a], check=True, capture_output=True)
        git("init")
        (repo / "f").write_text("x")
        git("add", "f"); git("commit", "-m", "x"); git("tag", "v1")
        self.addCleanup(core.version.cache_clear)

        def version():
            core.version.cache_clear()
            with unittest.mock.patch.object(core, "APP", repo):
                return core.version()
        (repo / "untracked").write_text("x")
        os.utime(repo / "f", (1, 1))  # touched, not changed: what makes git want to write the index
        before = (repo / ".git" / "index").stat()
        self.assertEqual(version(), "v1")
        after = (repo / ".git" / "index").stat()
        self.assertEqual((after.st_ino, after.st_mtime_ns), (before.st_ino, before.st_mtime_ns))
        (repo / "f").write_text("y")
        self.assertEqual(version(), "v1-dirty")
        git("add", "f")
        self.assertEqual(version(), "v1-dirty")  # staged
        git("commit", "-m", "y"); git("tag", "-d", "v1")
        self.assertRegex(version(), "^[0-9a-f]{7,}$")  # no tags

    def test_version_is_served_from_git_or_unknown(self):
        from coteam_lib import core
        repo = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, repo, True)
        git = lambda *a: subprocess.run(["git", "-C", str(repo), "-c", "user.name=t", "-c", "user.email=t@t", *a], check=True, capture_output=True)
        git("init"); git("commit", "--allow-empty", "-m", "x"); git("tag", "v9.9.9")
        core.version.cache_clear()
        self.addCleanup(core.version.cache_clear)
        (repo / "sub").mkdir()  # an export inside another repo has no .git of its own
        other = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, other, True)
        for app, env, want in [(repo / "sub", {}, "unknown"), (repo, {"GIT_DIR": str(other)}, "v9.9.9")]:  # a foreign GIT_DIR is ignored
            core.version.cache_clear()
            with unittest.mock.patch.object(core, "APP", app), unittest.mock.patch.dict(os.environ, env):
                self.assertEqual(core.version(), want)
        core.version.cache_clear()
        with unittest.mock.patch.object(core, "APP", repo):
            self.assertEqual(core.version(), "v9.9.9")
            repo.rename(repo.with_name(repo.name + "x"))  # cached: no second git run
            self.assertEqual(core.version(), "v9.9.9")
        core.version.cache_clear()
        with unittest.mock.patch.object(core, "APP", Path(tempfile.gettempdir()) / "no-such-dir"):
            self.assertEqual(core.version(), "unknown")
        core.version.cache_clear()
        shutil.rmtree(str(repo) + "x", True)
        trap = Path(tempfile.mkdtemp())  # a git that leaves a mark: ordinary commands must not run it, --version must
        self.addCleanup(shutil.rmtree, trap, True)
        (trap / "git").write_text(f"#!/bin/sh\ntouch {trap}/ran\ncase $* in *describe*) echo vtrap;; esac\n")
        (trap / "git").chmod(0o755)
        # macOS checks a new script on its first run: seconds when many start at once, more than version() waits. Pay that here.
        subprocess.run([str(trap / "git")], capture_output=True, check=True, timeout=30)
        (trap / "ran").unlink()
        env = {**os.environ, "PATH": f"{trap}{os.pathsep}{os.environ['PATH']}", "COTEAM_HOME": str(self.root)}
        subprocess.run([sys.executable, str(COTEAM), "ls"], env=env, capture_output=True)
        self.assertFalse((trap / "ran").exists())
        out = subprocess.run([sys.executable, str(COTEAM), "--version"], env=env, capture_output=True, text=True).stdout
        self.assertEqual(out.strip(), "vtrap")
        mod = load_coteam("coteam_modv")
        mod.core.ROOT = self.root
        self.assertTrue(mod.overview()["version"])

    def test_overview_lists_a_team_with_corrupt_files_as_unreadable(self):
        mod = load_coteam("coteam_mod3")
        mod.core.ROOT = self.root
        self.coteam("new-team", "bad")
        bad = self.root / "teams" / "bad"
        (bad / "team.json").write_text("{nope")  # tolerated: the team keeps its id as name
        (bad / "logs" / "lead.jsonl").write_text('garbage\n[1]\n"x"\n{"ts": 1}\n')
        (bad / "status" / "lead.md").unlink(missing_ok=True)
        o = mod.overview()
        self.assertEqual([(t["id"], t.get("unreadable", False)) for t in o["teams"]], [("bad", False), ("main", False)])
        (bad / "roster.json").write_text("{nope")
        o = mod.overview()
        self.assertEqual([(t["id"], t.get("unreadable", False)) for t in o["teams"]], [("bad", True), ("main", False)])
        self.assertEqual(o["teams"][1]["members"][0]["name"], "lead")
        (bad / "roster.json").write_text("[]")  # valid JSON of the wrong shape is the same corruption
        self.assertTrue(mod.overview()["teams"][0]["unreadable"])

    def test_idle_connection_does_not_block_the_server(self):
        with socket.socket() as s:
            s.bind(("127.0.0.1", 0))
            port = s.getsockname()[1]
        server = subprocess.Popen([sys.executable, str(COTEAM), "ui", "--port", str(port)], env=self.env,
                                  stdout=subprocess.PIPE, text=True)
        self.addCleanup(server.stdout.close)
        self.addCleanup(server.wait)
        self.addCleanup(server.kill)
        server.stdout.readline()
        with socket.create_connection(("127.0.0.1", port)):  # like Chrome's preconnect: opens, sends nothing
            time.sleep(0.2)
            with urllib.request.urlopen(f"http://127.0.0.1:{port}/api/overview", timeout=5) as r:
                self.assertEqual(r.status, 200)

    def test_overview_serves_the_full_status_text_of_the_lead_only(self):
        self.coteam("hire", "rita", "--role", "x")
        (self.home / "status").mkdir(exist_ok=True)
        text = "idle\nNeeds you: pick one\n" + "x" * 3000
        for who in ("lead", "rita"):
            (self.home / "status" / f"{who}.md").write_text(text)
            os.utime(self.home / "status" / f"{who}.md", (1750000000.5, 1750000000.5))
        code = "import json; from coteam_lib import views; print(json.dumps(views.overview()))"
        o = json.loads(subprocess.run([sys.executable, "-c", code], cwd=ROOT, env=self.env, capture_output=True, text=True, check=True).stdout)
        got = {m["name"]: (m["status"], m["status_text"]) for m in o["teams"][0]["members"]}
        self.assertEqual(got, {"lead": ("idle", text[:2000]), "rita": ("idle", "")})
        self.assertEqual({m["name"]: m["status_ts"] for m in o["teams"][0]["members"]}, {"lead": "2025-06-15T15:06:40+00:00", "rita": "2025-06-15T15:06:40+00:00"})
        (self.home / "status" / "rita.md").unlink()
        o = json.loads(subprocess.run([sys.executable, "-c", code], cwd=ROOT, env=self.env, capture_output=True, text=True, check=True).stdout)
        self.assertIsNone({m["name"]: m["status_ts"] for m in o["teams"][0]["members"]}["rita"])

    def test_members_serves_status_ts_for_fired_members_too(self):
        self.coteam("hire", "rita", "--role", "x")
        (self.home / "status").mkdir(exist_ok=True)
        (self.home / "status" / "rita.md").write_text("working: x")
        os.utime(self.home / "status" / "rita.md", (1750000000.5, 1750000000.5))
        self.coteam("fire", "rita")
        code = "import json; from coteam_lib import views; views.use_team('main'); print(json.dumps(views.members()))"
        got = {m["name"]: m["status_ts"] for m in json.loads(subprocess.run([sys.executable, "-c", code], cwd=ROOT, env=self.env, capture_output=True, text=True, check=True).stdout)}
        self.assertEqual(got["rita"], "2025-06-15T15:06:40+00:00")  # fired, still served

    def test_member_files(self):
        shot = self.tmp / "shot.png"
        shot.write_bytes(b"\x89PNG")
        secret = self.tmp / "secret.txt"
        secret.write_text("no")
        page = self.tmp / "page.svg"
        page.write_text("<b>")
        ancient = self.tmp / "ancient.txt"  # exists, but older than the team: only named, not made
        ancient.write_text("sys")
        os.utime(ancient, (946684800, 946684800))
        later = time.time() + 60  # the lead joins when the first turn logs; these were made after that
        os.utime(shot, (later, later))
        os.utime(page, (later, later))
        self.coteam("ls")
        self.coteam("say", "lead", f"made {shot} and {page}, ignore {self.tmp}/nope.png and {ancient}.")
        # the turn's last record_files runs before its pid file goes; writing files.json earlier loses to it
        self.wait_for(lambda: (self.root / "teams" / ".run-main" / "files.json").exists() and not (self.root / "teams" / ".run-main" / "lead.pid").exists(), "files record")
        old = self.tmp / "old.png"  # named in a past answer of a fired member
        old.write_bytes(b"x")
        (self.home / "logs" / "gone.jsonl").write_text(json.dumps(
            {"ts": "2020-01-01T00:00:00+00:00", "from": "gone", "kind": "msg", "text": f"made {old}"}) + "\n"
            + json.dumps({"ts": "2020-01-02T00:00:00+00:00", "from": "you", "kind": "msg", "text": str(secret)}) + "\n")
        os.utime(old, (1600000000, 1600000000))  # 2020-09, after the fired member joined (2020-01)
        saved = json.loads((self.root / "teams" / ".run-main" / "files.json").read_text())
        saved[str(old)] = {"by": "gone", "ts": "2020-01-01T00:00:00+00:00"}
        (self.root / "teams" / ".run-main" / "files.json").write_text(json.dumps(saved))
        with socket.socket() as s:
            s.bind(("127.0.0.1", 0))
            port = s.getsockname()[1]
        server = subprocess.Popen([sys.executable, str(COTEAM), "ui", "--port", str(port)], env=self.env,
                                  stdout=subprocess.PIPE, text=True)
        self.addCleanup(server.kill)
        server.stdout.readline()

        def get(url):
            try:
                with urllib.request.urlopen(f"http://127.0.0.1:{port}{as_main(url)[0]}") as r:
                    return r.status, r.headers, r.read()
            except urllib.error.HTTPError as e:
                return e.code, e.headers, e.read()

        files = json.loads(get("/api/files")[2])
        by = {Path(f["path"]).name: f for f in files}
        self.assertEqual(set(by), {"shot.png", "page.svg", "old.png"})  # nope.png doesn't exist; you naming secret.txt doesn't count; a .txt is source, not a deliverable
        self.assertEqual((by["shot.png"]["size"], by["shot.png"]["by"], by["old.png"]["by"]), (4, "lead", "gone"))
        self.assertEqual(files[-1]["path"], str(old))  # newest first
        q = lambda p: "/api/file?path=" + urllib.parse.quote(p)  # noqa: E731
        status, headers, body = get(q(str(shot)))
        self.assertEqual((status, headers["Content-Type"], body), (200, "image/png", b"\x89PNG"))
        status, headers, _ = get(q(by["page.svg"]["path"]))  # html never runs in our origin
        self.assertEqual((status, headers["Content-Type"]), (200, "application/octet-stream"))
        self.assertIn("attachment", headers["Content-Disposition"])
        self.assertEqual(get(q(str(secret)))[0], 404)  # exists, but not in the list
        self.assertEqual(get("/api/file?name=lead&path=/etc/passwd")[0], 404)
        self.assertIn("sandbox", headers["Content-Security-Policy"])
        svg = self.tmp / "logo.svg"  # an svg can carry a script: it downloads too
        svg.write_text('<svg xmlns="http://www.w3.org/2000/svg"><script>alert(1)</script></svg>')
        os.utime(svg, (later, later))
        saved = json.loads((self.root / "teams" / ".run-main" / "files.json").read_text())
        saved[str(svg)] = {"by": "lead", "ts": "2030-01-01T00:00:00+00:00"}
        (self.root / "teams" / ".run-main" / "files.json").write_text(json.dumps(saved))
        self.assertEqual((get(q(str(svg)))[0], get(q(str(svg)))[1]["Content-Type"]), (200, "application/octet-stream"))
        html, md = self.tmp / "concept.html", self.tmp / "report.md"  # listed now too: html is a download, never a page of ours; markdown plain text or a download
        for f in (html, md):
            f.write_text("<script>alert(1)</script>")
            os.utime(f, (later, later))
        saved = json.loads((self.root / "teams" / ".run-main" / "files.json").read_text())
        saved.update({str(f): {"by": "lead", "ts": "2030-01-01T00:00:00+00:00"} for f in (html, md)})
        (self.root / "teams" / ".run-main" / "files.json").write_text(json.dumps(saved))
        st, hd, _ = get(q(str(html)))
        self.assertEqual((st, hd["Content-Type"], hd["X-Content-Type-Options"]), (200, "application/octet-stream", "nosniff"))
        self.assertTrue(hd["Content-Disposition"].startswith("attachment"))
        self.assertIn("sandbox", hd["Content-Security-Policy"])
        st, hd, _ = get(q(str(md)))
        self.assertEqual(st, 200)
        self.assertIn(hd["Content-Type"], ("text/plain; charset=utf-8", "application/octet-stream"))  # an older mimetypes table doesn't know .md: then a download
        self.assertIn("sandbox", hd["Content-Security-Policy"])
        for sneaky in (f"{self.tmp}/../{self.tmp.name}/secret.txt", "../../../../etc/passwd", f"{shot}/../secret.txt"):  # listed names only, never a path that resolves elsewhere
            self.assertEqual(get(q(sneaky))[0], 404, sneaky)
        self.assertEqual(get("/api/file?path=/etc/passwd%00.png")[0], 404)
        self.assertEqual(get(q(str(ancient)))[0], 404)  # saved in files.json (by the reply), but older than the lead
        saved = json.loads((self.root / "teams" / ".run-main" / "files.json").read_text())
        saved[str(ancient)] = {"by": "gone", "ts": "2020-02-01T00:00:00+00:00"}  # also older than the fired member
        code = self.tmp / "code.py"  # made after the lead joined, but source: not listed
        code.write_text("x")
        os.utime(code, (later, later))
        saved[str(code)] = {"by": "lead", "ts": "2030-01-01T00:00:00+00:00"}
        saved[str(self.tmp / "missing.pdf")] = {"by": "lead", "ts": "2020-02-01T00:00:00+00:00"}
        (self.root / "teams" / ".run-main" / "files.json").write_text(json.dumps(saved))
        by = {Path(f["path"]).name: f for f in json.loads(get("/api/files")[2])}
        self.assertEqual(set(by), {"shot.png", "page.svg", "old.png", "missing.pdf", "logo.svg", "concept.html", "report.md"})
        self.assertFalse(by["missing.pdf"]["exists"])  # kept, greyed out
        self.assertEqual(get(q(str(old)))[0], 200)  # a fired member's file made after they joined

        # the person's attachments: this team's uploads folder is served too, and nothing that only looks like it
        up = self.home.resolve() / "uploads" / "lead"
        other = self.root.resolve() / "teams" / "web" / "uploads" / "lead"
        for d in (up, other):
            d.mkdir(parents=True)
            (d / "a b é.png").write_bytes(b"\x89PNG up")
        (up / "x.html").write_text("<script></script>")
        (up / "out.png").symlink_to(secret)
        (up / "dir").symlink_to(self.tmp)
        (up / "real").mkdir()
        (up / "real" / "in.png").write_bytes(b"x")
        (up / "sub").symlink_to(up / "real")  # a linked folder is refused even when it points inside uploads
        os.link(secret, up / "hard.png")
        with open(up / "big.png", "wb") as fh:
            fh.truncate(50 * 2**20 + 1)
        self.assertEqual(get(q(str(up / "big.png")))[0], 413)
        status, headers, body = get(q(str(up / "a b é.png")))
        self.assertEqual((status, headers["Content-Type"], body, headers["Content-Security-Policy"]), (200, "image/png", b"\x89PNG up", "sandbox"))
        self.assertEqual(get(q(str(up / "x.html")))[1]["Content-Type"], "application/octet-stream")
        for sneaky in (up / "hard.png", up / "out.png", up / "dir" / "secret.txt", up / "sub" / "in.png", f"{up}/./a b é.png", f"{up}/../../logs/files.json", f"{up}/../../roster.json",
                       other / "a b é.png", up, up / "no.png", "uploads/lead/a b é.png"):
            self.assertEqual(get(q(str(sneaky)))[0], 404, sneaky)
        shutil.rmtree(up.parent)
        up.parent.symlink_to(self.tmp)  # uploads itself swapped for a symlink
        self.assertEqual(get(q(str(up.parent / "secret.txt")))[0], 404)

    def test_how_a_turn_ended_is_read_from_the_field_then_the_words(self):
        mod = load_coteam("coteam_outcome")
        line = lambda kind, text, **more: mod.line_outcome({"kind": kind, "text": text, **more})  # noqa: E731
        self.assertEqual([line("error", "it broke", outcome="failed"), line("event", "halted by you", outcome="stopped")], ["failed", "stopped"])
        self.assertEqual(line("event", "stopped by you"), "stopped")  # from before the field
        self.assertEqual(line("error", "turn failed: x", outcome="exploded"), "failed")  # member-written: the words count
        self.assertIsNone(line("event", "halted", outcome=7))
        mod, _ = self.in_process()  # the dashboard's count: not a failure after an answer
        for outcome in ("failed", "failed-after", "stopped"):
            mod.log("lead", "coteam", "it broke", "error", outcome=outcome)
        mod.log("lead", "coteam", "turn failed: x", "error")
        self.assertEqual(mod.overview()["today"]["failed"], 2)

    def test_ui_on_a_busy_port_says_so_plainly(self):
        (self.home / "queue" / "lead.jsonl").write_text(json.dumps({"from": "you", "kind": "msg", "text": "waiting"}) + "\n")
        with socket.socket() as busy:
            busy.bind(("127.0.0.1", 0))
            busy.listen()
            port = busy.getsockname()[1]
            res = subprocess.run([sys.executable, str(COTEAM), "ui", "--port", str(port)], env=self.env, capture_output=True, text=True, timeout=20)
        self.assertNotEqual(res.returncode, 0)
        self.assertRegex(res.stderr, rf"^coteam: can't listen on 127.0.0.1:{port}.*is another `coteam ui` running\?")
        self.assertNotIn("Traceback", res.stderr)
        time.sleep(1)  # a failed start must not have restarted the queued message (resume runs after the bind)
        self.assertEqual(len((self.home / "queue" / "lead.jsonl").read_text().splitlines()), 1)
        self.assertEqual(self.calls_list(), [])

    def test_links(self):
        m = load_coteam("coteam_mod")
        text = ("See https://a.example/x. And (https://b.example/y), [doc](https://c.example/z) `https://d.example/q` "
                "**https://e.example/w**; https://en.wikipedia.org/wiki/Foo_(bar). http://localhost:3000/a http://127.0.0.1/b "
                "ftp://f.example/c javascript:alert(1) https://a.example/x \"https://g.example/h\"?")
        self.assertEqual(m.find_urls(text), ["https://a.example/x", "https://b.example/y", "https://c.example/z", "https://d.example/q",
                                             "https://e.example/w", "https://en.wikipedia.org/wiki/Foo_(bar)", "https://g.example/h"])
        self.assertEqual([m.link_label(u) for u in ("https://j.example/browse/ABC-12?x=1", "https://gitlab.example/g/p/-/merge_requests/7",
                                                    "https://github.com/o/r/pull/9", "https://docs.example/a/b")],
                         ["ABC-12", "MR !7", "PR #9", "docs.example"])
        for u in ("https://github.com/o/r/pull/9", "https://gitlab.x/g/p/-/merge_requests/7", "https://gitlab.x/g/p/merge_requests/7", "https://github.com/o/r/issues/3",
                  "https://github.com/o/r/commit/abc1234", "https://github.com/o/r/actions/runs/55", "https://gitlab.x/g/p/-/pipelines/8", "https://gitlab.x/g/p/-/jobs/8",
                  "https://github.com/o/r/releases/tag/v1", "https://j.example/browse/ABC-12", "https://x.atlassian.net/jira", "https://docs.google.com/document/d/1",
                  "https://www.figma.com/file/a", "https://notion.so/p", "https://linear.app/t/issue/A-1", "https://sentry.io/organizations/x/issues/1/", "https://x.atlassian.net/wiki/spaces/ENG/pages/1/T", "https://wiki.example.com/display/ENG/Plan", "https://wiki.example.com/pages/viewpage.action?pageId=5", "https://o1.ingest.sentry.io/a", "https://sentry.self.example/organizations/x/issues/123/"):
            self.assertTrue(m.work_link(u), u)
        for u in ("https://github.com/o/r", "https://docs.python.org/3/", "https://blog.example/post/12", "https://google.com/search?q=pull/9x", "https://example.com/notfigma.com", "https://notsentry.io/a", "https://example.com/display/"):
            self.assertFalse(m.work_link(u), u)
        logs = self.home / "logs"
        ev = lambda ts, frm, kind, text: json.dumps({"ts": ts, "from": frm, "kind": kind, "text": text}) + "\n"  # noqa: E731
        (logs / "gone.jsonl").write_text(ev("2020-01-01T00:00:00+00:00", "gone", "reply", "https://github.com/o/r/pull/9 and https://x.atlassian.net/browse/AB-1")
                                         + ev("2020-01-03T00:00:00+00:00", "gone", "tool", "https://tool.example/") + "not json http\n"
                                         + json.dumps({"kind": "msg", "text": "https://nokeys.example/"}) + "\n"  # missing ts and from: skipped
                                         + ev("2020-01-04T00:00:00+00:00", "you", "msg", "> https://old.example/\n> https://cut.example/ab\nthanks"))
        (logs / "lead.jsonl").write_text(ev("2020-01-02T00:00:00+00:00", "you", "msg", "again https://github.com/o/r/pull/9 https://blog.example/post https://github.com/o/r"))
        with socket.socket() as s:
            s.bind(("127.0.0.1", 0))
            port = s.getsockname()[1]
        server = subprocess.Popen([sys.executable, str(COTEAM), "ui", "--port", str(port)], env=self.env, stdout=subprocess.PIPE, text=True)
        self.addCleanup(server.kill)
        server.stdout.readline()
        with urllib.request.urlopen(f"http://127.0.0.1:{port}/api/links?team=main") as r:
            links = json.loads(r.read())
        self.assertEqual([(x["url"], x["by"], x["label"]) for x in links],
                         [("https://github.com/o/r/pull/9", "you", "PR #9"), ("https://x.atlassian.net/browse/AB-1", "gone", "AB-1")])  # blog and plain repo URLs are dropped

    def test_files_recorded_at_once(self):
        self.coteam("ls")
        script = ("import sys, importlib.util as u; from importlib.machinery import SourceFileLoader as L; l = L('c', sys.argv[1]); "
                  "m = u.module_from_spec(u.spec_from_loader('c', l)); l.exec_module(m); "
                  "m.use_team('main'); [m.record_files(sys.argv[2], '/', [sys.argv[3] + str(i)], '') for i in range(15)]")
        files = []
        for who in ("a", "b", "c"):
            for i in range(15):
                (self.tmp / f"{who}{i}").write_text("x")
        procs = [subprocess.Popen([sys.executable, "-c", script, str(COTEAM), who, str(self.tmp / who)], env=self.env)
                 for who in ("a", "b", "c")]
        self.assertEqual([p.wait() for p in procs], [0, 0, 0])
        self.assertEqual(len(json.loads((self.root / "teams" / ".run-main" / "files.json").read_text())), 45)  # nobody's entries lost

    def test_members_view_skips_the_costly_reads_for_fired_members(self):
        mod = load_coteam("coteam_mod_fired")
        mod.core.ROOT, mod.core.HOME = self.root, self.home
        self.coteam("hire", "rita", "--role", "x")
        self.coteam("fire", "rita")
        with unittest.mock.patch.object(mod.views, "context_use", return_value={"used": 1}) as cu, \
                unittest.mock.patch.object(mod.views, "busy", return_value=True), \
                unittest.mock.patch.object(mod.views, "queued", return_value=3):
            ms = {m["name"]: m for m in mod.views.members()}
        self.assertEqual(cu.call_count, 1)  # lead only
        self.assertEqual(ms["lead"]["queued"], 3)
        r = ms["rita"]
        self.assertEqual((r["state"], r["busy"], r["queued"], r["subagents"], r["background"], r["context"]), ("fired", False, 0, 0, [], None))
        self.assertEqual((r["display"], r["cli"], r["role"]), ("rita", "claude", "x"))

    def test_overview_says_when_a_member_last_worked(self):
        self.coteam("hire", "rita", "--role", "x")
        code = "import json; from coteam_lib import views; print(json.dumps({m['name']: m for m in views.overview()['teams'][0]['members']}['rita']))"
        rita = lambda: json.loads(subprocess.run([sys.executable, "-c", code], cwd=ROOT, env=self.env, capture_output=True, text=True, check=True).stdout)
        self.assertIsNone(rita()["worked"])  # "hired by" is no work
        self.coteam("say", "rita", "hi")
        self.wait_idle("rita")
        own = [e["ts"] for e in self.log("rita") if e["from"] == "rita"][-1]
        self.assertEqual(rita()["worked"], own)
        with open(self.home / "logs" / "rita.jsonl", "a") as f:
            f.write(json.dumps({"ts": "2099-01-01T00:00:00+00:00", "from": "coteam", "kind": "event", "text": "model set"}) + "\n")
        got = rita()
        self.assertEqual((got["worked"], got["last"]), (own, "2099-01-01T00:00:00+00:00"))

    def last_worked(self, name):
        code = f"from coteam_lib import views; views.use_team('main'); print(views.last_worked({name!r}, views.tail(views.path('logs', {name + '.jsonl'!r}))))"
        return subprocess.run([sys.executable, "-c", code], cwd=ROOT, env=self.env, capture_output=True, text=True, check=True).stdout.strip()

    def test_last_worked_skips_a_message_to_itself_when_the_launch_fails(self):
        self.coteam("hire", "rita", "--role", "x")
        self.coteam("say", "rita", "note to self", COTEAM_MEMBER="rita", COTEAM_TEAM="main", COTEAM_CLAUDE=str(self.tmp / "no-such-cli"))
        self.wait_for(lambda: any(e["kind"] == "error" for e in self.log("rita")), "the failed launch")
        self.assertIn(("rita", "msg", "note to self"), [(e["from"], e["kind"], e["text"]) for e in self.log("rita")])
        self.assertEqual(self.last_worked("rita"), "None")

    def test_last_worked_skips_coteams_lines_for_a_member_named_coteam(self):
        self.coteam("hire", "coteam", "--role", "x")
        self.assertEqual(self.log("coteam")[-1]["from"], "coteam")  # "hired by you"
        self.assertEqual(self.last_worked("coteam"), "None")

    def test_members_serves_worked_for_an_archived_teams_chat(self):
        self.coteam("hire", "rita", "--role", "x")
        self.coteam("say", "rita", "hi")
        self.wait_idle("rita")
        own = [e["ts"] for e in self.log("rita") if e["from"] == "rita"][-1]
        code = "import json; from coteam_lib import views; views.use_team('main', archived_ok=True); print(json.dumps({m['name']: m['worked'] for m in views.members()}))"
        worked = lambda: json.loads(subprocess.run([sys.executable, "-c", code], cwd=ROOT, env=self.env, capture_output=True, text=True, check=True).stdout)
        self.assertIsNone(worked()["rita"])  # a live team's rows take it from the overview
        self.coteam("archive", "main")
        self.assertEqual(worked(), {"lead": None, "rita": own})

    def test_overview_gives_a_working_member_the_running_turns_last_step(self):
        self.coteam("hire", "rita", "--role", "x")
        code = "import json; from coteam_lib import views, core; from coteam_lib.teams import use_team; print(json.dumps(views.overview()))"

        def rita():
            o = json.loads(subprocess.run([sys.executable, "-c", code], cwd=ROOT, env=self.env, capture_output=True, text=True, check=True).stdout)
            return next(m for m in o["teams"][0]["members"] if m["name"] == "rita")

        def add(frm, kind, text):
            with open(self.home / "logs" / "rita.jsonl", "a") as f:
                f.write(json.dumps({"ts": "2026-01-01T00:00:00+00:00", "from": frm, "kind": kind, "text": text}) + "\n")

        add("rita", "tool", "Bash: an earlier turn")
        self.assertIsNone(rita()["step"])  # idle
        self.slow_turn(self.home, "rita")
        self.wait_for(lambda: self.log("rita")[-1]["text"] == "SLOW", "the turn's message in the log")
        got = rita()
        self.assertEqual((got["state"], got["step"], got["bg_running"]), ("working", None, False))  # not the earlier turn's
        add("rita", "tool", "edit: /w t/src/app.js, /w t/app.css")
        add("rita", "msg", "its own text between tools")
        self.assertEqual(rita()["step"], "edit: app.js, app.css")
        add("rita", "tool", "Bash: npm test &&\n  " + "x" * 200)
        step = rita()["step"]
        self.assertEqual((len(step), step[:22], step[-1]), (80, "Bash: npm test && xxxx", "…"))
        (self.home / "logs" / "rita.background.json").write_text(json.dumps([{"description": "d", "since": "2026-01-01T00:00:00+00:00"}]))
        self.assertTrue(rita()["bg_running"])
        self.assertEqual(rita()["bg"], 1)  # a command; a subagent counts as one of those, not here
        self.coteam("stop", "rita")
        self.coteam("fire", "rita")
        o = json.loads(subprocess.run([sys.executable, "-c", code], cwd=ROOT, env=self.env, capture_output=True, text=True, check=True).stdout)
        self.assertEqual(o["teams"][0]["fired"], [])  # a live team lists no fired member; an archived one lists them all (the tree)
        self.assertNotIn("rita", [m["name"] for m in o["teams"][0]["members"]])

    def test_overview_says_who_each_last_answer_was_for(self):
        for who in ("rita", "lou", "pam"):
            self.coteam("hire", who, "--role", "x")
        self.coteam("say", "rita", "from the human")
        self.coteam("say", "lou", "from the lead", COTEAM_MEMBER="lead")
        done = lambda who, text: any(e["from"] == who and e["kind"] == "msg" and e["text"] == text for e in self.log(who))  # noqa: E731
        self.wait_for(lambda: done("rita", "echo: from the human") and done("lou", "echo: [from lead]\nfrom the lead"), "answers")
        (self.home / "logs" / "pam.jsonl").write_text(json.dumps({"ts": "2026-01-01T00:00:00+00:00", "from": "pam", "kind": "msg", "text": "hi"}) + "\n")
        code = "import json; from coteam_lib import views; print(json.dumps(views.overview()))"
        o = json.loads(subprocess.run([sys.executable, "-c", code], cwd=ROOT, env=self.env, capture_output=True, text=True, check=True).stdout)
        to = {m["name"]: m["answer"]["to"] for m in o["teams"][0]["members"] if m["answer"]}
        self.assertEqual((to["rita"], to["lou"], to["pam"]), ("you", "lead", None))

    def test_overview_a_self_reply_is_not_an_answer_to_the_human(self):
        self.coteam("hire", "rita", "--role", "x")
        e = lambda frm, kind, text: json.dumps({"ts": "2026-01-01T00:00:00+00:00", "from": frm, "kind": kind, "text": text}) + "\n"  # noqa: E731
        (self.home / "logs" / "rita.jsonl").write_text(e("you", "msg", "hi") + e("rita", "msg", "on it") + e("rita", "reply", "note to self") + e("rita", "msg", "working") + e("rita", "msg", "done"))
        code = "import json; from coteam_lib import views; print(json.dumps(views.overview()))"
        o = json.loads(subprocess.run([sys.executable, "-c", code], cwd=ROOT, env=self.env, capture_output=True, text=True, check=True).stdout)
        self.assertEqual(next(m for m in o["teams"][0]["members"] if m["name"] == "rita")["answer"]["to"], "rita")

    def test_server_takes_a_burst_of_connections(self):
        self.background_api()
        self.api_server.send_signal(signal.SIGSTOP)  # it accepts nothing, so only the listen backlog can take them
        conns = []
        try:
            for _ in range(30):
                conns.append(socket.create_connection(("127.0.0.1", self.api_port), timeout=2))
        finally:
            self.api_server.send_signal(signal.SIGCONT)
            for c in conns:
                c.close()

    def test_a_message_to_itself_is_not_an_answer_to_the_human(self):
        self.coteam("hire", "bob", "--role", "x")
        self.background_api()
        log = self.home / "logs" / "bob.jsonl"
        line = lambda who, kind, ts, **more: json.dumps({"ts": ts, "from": who, "kind": kind, "text": ts, **more}) + "\n"
        log.write_text(line("you", "msg", "s1", incoming=True) + line("bob", "msg", "s2") + line("bob", "result", "s3", to="you")
                       + line("bob", "msg", "s4", incoming=True))  # `coteam say bob`, from bob
        bob = lambda url, pick: pick(next(m for m in url if m["name"] == "bob"))
        sidebar = lambda: bob(self.get_api("/api/overview")["teams"][0]["members"], lambda m: (m["answer"]["text"], m["answer"]["to"]))
        self.assertEqual(sidebar(), ("s2", "you"))  # the message itself is no answer
        with log.open("a") as f:
            f.write(line("bob", "msg", "s5") + line("bob", "result", "s6", to="bob"))
        self.assertEqual(sidebar(), ("s5", "bob"))  # no dot for it

    def test_successful_output_quoting_the_phrase_is_not_a_block(self):
        self.coteam("settings", "--sandbox", "on")
        self.coteam("hire", "ann", "--role", "x")
        self.coteam("hire", "bob", "--role", "x", "--cli", "codex")
        for who in ("ann", "bob"):
            self.coteam("say", who, "OKTEXT")
        self.wait_for(lambda: all(any(e["from"] == w and e["kind"] == "msg" for e in self.log(w)) for w in ("ann", "bob")), "answers")
        for who in ("ann", "bob"):
            self.assertEqual([e for e in self.log(who) if e["kind"] == "block"], [])

    def test_blocked_domain_is_logged_once_and_shown_in_the_overview(self):
        self.coteam("settings", "--sandbox", "on", "--allow-domains", "pypi.org")
        self.coteam("hire", "ann", "--role", "x")
        self.coteam("hire", "bob", "--role", "x", "--cli", "codex")
        for who in ("ann", "bob"):
            self.coteam("say", who, "BLOCKME")
        self.wait_for(lambda: all(any(e["kind"] == "block" for e in self.log(w)) for w in ("ann", "bob")), "block entries")
        for who, cmd in (("ann", "Bash: ls"), ("bob", "shell: git fetch")):
            self.assertEqual([e["text"] for e in self.log(who) if e["kind"] == "block"], [f"github.com\n{cmd}"])  # the command that ran last
        with socket.socket() as s:
            s.bind(("127.0.0.1", 0))
            port = s.getsockname()[1]
        server = subprocess.Popen([sys.executable, str(COTEAM), "ui", "--port", str(port)], env=self.env, stdout=subprocess.PIPE, text=True)
        self.addCleanup(server.kill)
        server.stdout.readline()
        with urllib.request.urlopen(f"http://127.0.0.1:{port}/api/overview") as r:
            team = next(t for t in json.loads(r.read())["teams"] if t["id"] == "main")
        self.assertEqual(team["allow_domains"], ["pypi.org"])
        self.assertEqual([m["blocks"][0]["domain"] for m in team["members"] if m["name"] in ("ann", "bob")], ["github.com", "github.com"])

    def test_dashboard_feed_is_answers_failures_and_blocks_folded_per_member(self):
        def say(name, text, to=None, frm=None):
            self.coteam("say", name, text, **({"COTEAM_MEMBER": frm} if frm else {}))
            self.wait_idle(name)
            if frm:
                self.wait_idle(frm)  # the reply is its next turn
        self.coteam("hire", "qa", "--role", "x")
        self.coteam("hire", "dev", "--role", "x")
        say("lead", "hi")
        # dev goes first: its answer would split qa's run if it shared a second with "two" and not with "one"
        say("qa", "for dev only", frm="dev")  # qa's answer is dev's, not the human's; dev's turn on the reply is for the human
        say("qa", "one")
        say("qa", "two")
        say("qa", "FAIL")
        say("qa", "BLOCKME")
        feed = self.feed()
        got = [(e["who"], e["kind"], e["n"], e["text"].split()[-1]) for e in feed]
        self.assertEqual([g for g in got if g[0] == "qa"], [
            ("qa", "answer", 1, "BLOCKME"), ("qa", "block", 1, "github.com"), ("qa", "error", 1, "FAIL"), ("qa", "answer", 2, "two")])
        self.assertEqual([g for g in got if g[0] == "lead"], [("lead", "answer", 1, "hi")])
        self.assertEqual([(g[1], g[2]) for g in got if g[0] == "dev"], [("answer", 1)])
        self.assertNotIn("hired by", json.dumps(feed))

    def feed(self):
        from coteam_lib import core, views
        with unittest.mock.patch.object(core, "ROOT", self.root), unittest.mock.patch.object(core, "TEAM", core.TEAM), \
                unittest.mock.patch.object(core, "HOME", core.HOME):
            return views.overview()["feed"]

    def results(self, name):
        return [(e["to"], e["text"]) for e in self.log(name) if e["kind"] == "result"]

    def test_dashboard_feed_marks_who_each_result_is_for(self):
        self.coteam("hire", "qa", "--role", "x")
        self.coteam("say", "qa", "from you")
        self.wait_idle("qa")
        self.coteam("say", "qa", "from the lead", COTEAM_MEMBER="lead")
        self.wait_idle("qa")
        self.wait_idle("lead")
        self.coteam("say", "lead", "Can I edit this?", COTEAM_MEMBER="qa")
        self.wait_idle("lead")
        self.wait_idle("qa")
        self.wait_idle("lead")  # its turn on what qa answered to its reply
        self.assertEqual([to for to, _ in self.results("qa")], ["you", "lead", "lead"])  # the last: its turn on the lead's reply
        # the lead's turn on qa's reply is its report to the human; what it tells qa's own question goes back to qa
        self.assertEqual([to for to, _ in self.results("lead")], ["you", "qa", "you"])
        # a message to itself starts a private follow-up: neither turn may replace the answer the human got
        before = [(e["text"], e["n"]) for e in self.feed() if e["who"] == "qa"]
        self.coteam("say", "qa", "private", COTEAM_MEMBER="qa")
        self.wait_for(lambda: len(self.results("qa")) == 5, "qa's two turns on its own message")
        self.wait_idle("qa")
        self.assertEqual([to for to, _ in self.results("qa")][3:], ["qa", "qa"])
        self.assertEqual([(e["text"], e["n"]) for e in self.feed() if e["who"] == "qa"], before)
        # the marks are not part of the chat, and the page's line numbers still count them
        from coteam_lib import core, views
        with unittest.mock.patch.object(core, "HOME", self.home), unittest.mock.patch.object(core, "ROOT", self.root):
            chat = views.read_log("qa", 0)
        self.assertEqual(chat["next"], len(self.log("qa")))
        self.assertEqual([e["kind"] for e in chat["entries"]], [e["kind"] for e in self.log("qa") if e["kind"] != "result"])

    def test_dashboard_feed_shows_delivered_results_not_what_was_said_around_them(self):
        self.coteam("hire", "qa", "--role", "x")
        self.coteam("say", "qa", "LATERFAIL")  # a result, then progress text, then a later result that fails
        self.wait_idle("qa")
        self.assertIn("late note", [e["text"] for e in self.log("qa")])
        self.assertEqual([(e["kind"], e["text"]) for e in self.feed() if e["who"] == "qa"],
                         [("error", "a later result failed: second report"), ("answer", "echo: LATERFAIL")])
        gate = self.tmp / "gate"
        self.coteam("say", "lead", "BGRUN", FAKE_GATE=str(gate))  # a delivered report shows while the turn still runs
        self.addCleanup(gate.touch)
        self.wait_for(lambda: [e["text"] for e in self.feed() if e["who"] == "lead"] == ["echo: BGRUN"], "the report")
        self.assertTrue((self.root / "teams" / ".run-main" / "lead.pid").exists())
        gate.touch()
        self.wait_idle("lead")

    def test_dashboard_feed_folds_one_members_neighbouring_answers_of_one_day(self):
        self.coteam("hire", "qa", "--role", "x")
        def write(name, log):  # (kind, text, when); lines without a "when" share one second: line numbers don't compare across logs
            (self.home / "logs" / f"{name}.jsonl").write_text("".join(json.dumps(
                {"ts": f"2026-01-{(at or ['15T10'])[0]}:00:00+00:00", "from": name, "kind": kind.split()[0], "text": text,
                 **({"to": kind.split()[1]} if " " in kind else {})}) + "\n" for kind, text, *at in log))
        write("lead", [("event", "x"), ("result you", "mine")])
        # said on the way, or in an old log: never an answer, however the turn ended (a Stop or shutdown may log nothing)
        write("qa", [("msg", "Still looking"), ("result you", "one"), ("result lead", "for the lead"), ("result you", "two"),
                     ("block", "github.com\nBash: ls"), ("block", "pypi.org\nBash: ls"), ("error", "a"), ("error", "b")])
        self.assertEqual([(e["text"], e["n"]) for e in self.feed() if e["who"] == "qa"],
                         [("b", 1), ("a", 1), ("pypi.org", 1), ("github.com", 1), ("two", 2)])
        # another member's answer in between ends the run, so one row never covers hours of the feed
        write("lead", [("result you", "mine", "15T11")])
        write("qa", [("result you", "one", "15T10"), ("result you", "two", "15T12")])
        self.assertEqual([(e["text"], e["n"]) for e in self.feed()], [("two", 1), ("mine", 1), ("one", 1)])
        # nor days, with nothing in between (noon, so the local day differs in any time zone)
        write("lead", [])
        write("qa", [("result you", "old", "01T12"), ("result you", "one", "15T12"), ("result you", "two", "15T12")])
        self.assertEqual([(e["text"], e["n"]) for e in self.feed()], [("two", 2), ("old", 1)])

    def test_local_host(self):
        m = load_coteam("coteam_mod")
        for d in ("example.com", "example.com:443", "*.npmjs.org", "1.2.3.4:80", "[2001:db8::1]:443", "x.localhost.example.com"):
            self.assertFalse(m.local_host(d), d)
        for d in ("[::]:80", "*.0.0.1", "*.1:7777", "*.0.1."):
            self.assertTrue(m.local_host(d), d)

    def test_log_skips_a_line_that_does_not_parse(self):
        (self.home / "logs" / "lead.jsonl").write_text('{"ts": "t", "from": "you", "kind": "msg", "text": "a"}\nnot json\nnull\n42\n[1, 2]\n{"ts": "t", "from": "x", "kind": "msg"}\n{"a": 1}\n{"ts": "t", "from": "lead", "kind": "reply", "text": "b"}\n')
        with socket.socket() as s:
            s.bind(("127.0.0.1", 0))
            port = s.getsockname()[1]
        server = subprocess.Popen([sys.executable, str(COTEAM), "ui", "--port", str(port)], env=self.env, stdout=subprocess.PIPE, text=True)
        self.addCleanup(server.kill)
        server.stdout.readline()
        with urllib.request.urlopen(f"http://127.0.0.1:{port}/api/log/lead?team=main&after=0") as r:
            got = json.loads(r.read())
        self.assertEqual([e["text"] for e in got["entries"]], ["a", "b"])
        self.assertEqual(got["next"], 8)
        with urllib.request.urlopen(f"http://127.0.0.1:{port}/api/log/lead?team=main&limit=2&before=8") as r:  # the server hands limit and before through
            got = json.loads(r.read())
        self.assertEqual((got["start"], got["next"], [e["text"] for e in got["entries"]]), (6, 8, ["b"]))
        with urllib.request.urlopen(f"http://127.0.0.1:{port}/api/overview") as r:  # the overview reads the same log
            self.assertEqual(r.status, 200)  # the bad line still counts, so paging stays right

    def test_log_tail_and_before(self):
        # limit = the last N lines, limit + before = the N lines before a line; `start` says where the slice begins, `next` stays the line count
        mod = load_coteam("coteam_mod_log")
        mod.core.ROOT, mod.core.HOME = self.root, self.home
        mod.core.TEAM = "main"
        log = self.home / "logs" / "lead.jsonl"
        log.parent.mkdir(exist_ok=True)

        def read(*a):
            got = mod.read_log("lead", *a)
            return [e["text"] for e in got["entries"]], got["start"], got["next"]
        log.write_text("")
        self.assertEqual(read(0, 5), ([], 0, 0))  # empty log
        self.assertEqual(read(0, 5, 0), ([], 0, 0))
        log.write_text("".join(json.dumps({"ts": "t", "from": "you", "kind": "msg", "text": str(i)}) + "\n" for i in range(10)) + "partly writ")
        self.assertEqual(read(3), (["3", "4", "5", "6", "7", "8", "9"], 3, 10))  # after: as before, the partly written line isn't a line
        self.assertEqual(read(0, 4), (["6", "7", "8", "9"], 6, 10))  # the tail
        self.assertEqual(read(0, 50), ([str(i) for i in range(10)], 0, 10))  # fewer lines than the limit: all, start 0
        self.assertEqual(read(0, 10), ([str(i) for i in range(10)], 0, 10))
        self.assertEqual(read(0, 4, 6), (["2", "3", "4", "5"], 2, 10))  # before line 6
        self.assertEqual(read(0, 4, 2), (["0", "1"], 0, 10))  # the first page is short
        self.assertEqual(read(0, 4, 0), ([], 0, 10))  # before the first line: nothing, nothing older
        self.assertEqual(read(0, 4, 99), (["6", "7", "8", "9"], 6, 10))  # before past the end: the tail
        self.assertEqual(read(0, 4, -3), ([], 0, 10))
        log.write_text('{"ts": "t", "from": "you", "kind": "msg", "text": "a"}\nnot json\n{"ts": "t", "from": "you", "kind": "msg", "text": "b"}\n')
        self.assertEqual(read(0, 2), (["b"], 1, 3))  # a bad line counts as a line but isn't an entry

    def test_search_log(self):
        mod = load_coteam("coteam_mod_search")
        mod.core.ROOT, mod.core.HOME = self.root, self.home
        mod.core.TEAM = "main"
        log = self.home / "logs" / "lead.jsonl"
        log.parent.mkdir(exist_ok=True)
        line = lambda text, kind="msg": json.dumps({"ts": "t", "from": "you", "kind": kind, "text": text, "extra": 1}) + "\n"
        texts = lambda q: [h["text"] for h in mod.search_log("lead", q)["hits"]]
        log.write_text(line("Fix the Login page") + "not json\n[1]\n" + line("login tool", "tool") + line("login result", "result")
                       + line("LOGIN reply", "reply") + line("login error", "error") + line("login event", "event")
                       + line("Проверь ЛОГИН") + line("login unfinished")[:-1])  # no newline yet: not a line, as in /api/log
        self.assertEqual(mod.search_log("lead", "  login "), {"more": False, "hits": [
            {"ts": "t", "from": "you", "kind": k, "text": t} for k, t in
            (("event", "login event"), ("error", "login error"), ("reply", "LOGIN reply"), ("msg", "Fix the Login page"))]})
        self.assertEqual(texts("логин"), ["Проверь ЛОГИН"])
        self.assertEqual(texts("ПРОВЕРЬ"), ["Проверь ЛОГИН"])
        for q in ("", " a ", "ß"):
            with self.assertRaises(mod.Err):
                mod.search_log("lead", q)
        log.write_text("".join(line(f"hit {i}") for i in range(50)))
        self.assertEqual((len(texts("hit")), mod.search_log("lead", "hit")["more"]), (50, False))
        log.write_text("".join(line(f"hit {i}") for i in range(51)))
        self.assertEqual((texts("hit"), mod.search_log("lead", "hit")["more"]), ([f"hit {i}" for i in range(50, 0, -1)], True))
        self.assertEqual(mod.search_log("nobody", "hit"), {"hits": [], "more": False})  # as /api/log: no log, nothing
        with self.assertRaises(mod.Err):
            mod.search_log("../lead", "hit")

    def test_ui(self):
        with socket.socket() as s:
            s.bind(("127.0.0.1", 0))
            port = s.getsockname()[1]
        server = subprocess.Popen([sys.executable, str(COTEAM), "ui", "--port", str(port)], env=self.env,
                                  stdout=subprocess.PIPE, text=True)
        self.addCleanup(server.kill)
        server.stdout.readline()
        base = f"http://127.0.0.1:{port}"

        def call(url, body=None, **headers):
            url, body = as_main(url, body)
            data = None if body is None else json.dumps(body).encode()
            req = urllib.request.Request(base + url, data=data, headers=headers)
            try:
                with urllib.request.urlopen(req) as r:
                    return r.status, r.read()
            except urllib.error.HTTPError as e:
                return e.code, e.read()

        slugs = lambda cli: [m["alias"] or m["id"] for m in json.loads(call("/api/models")[1])["cli"][cli]["models"]]  # noqa: E731
        self.assertEqual((slugs("claude")[0], slugs("codex")[0]), ("opus", "gpt-6.3-astra"))  # from models.json
        self.assertIn("xhigh", json.loads(call("/api/efforts")[1])["claude"])
        hdr = {"Content-Type": "application/json"}
        self.assertEqual(call("/api/hire", {"name": "lou", "role": "x", "effort": "low"}, **hdr)[0], 200)
        self.assertEqual(call("/api/hire", {"name": "max", "role": "x", "effort": "nope"}, **hdr)[0], 400)
        self.assertEqual({m["name"]: m["effort"] for m in json.loads(call("/api/members")[1])}["lou"], "low")
        call("/api/fire", {"name": "lou"}, **hdr)
        call("/api/hire", {"name": "pam", "role": "x", "permanent": True}, **hdr)  # an old page's field is ignored
        self.assertNotIn("permanent", json.loads(call("/api/members")[1])[-1])
        self.assertEqual(call("/api/fire", {"name": "pam"}, **hdr)[0], 200)  # every member can be fired

        # fired members are listed too, with state and fire time, so the page can show their history; writes to them are refused
        status, body = call("/api/members")
        self.assertEqual(status, 200)
        got = {m["name"]: (m["state"], bool(m["fired_at"])) for m in json.loads(body)}
        self.assertEqual(got, {"lead": ("active", False), "lou": ("fired", True), "pam": ("fired", True)})
        for url, b in (("/api/say", {"name": "lou", "text": "x"}), ("/api/stop", {"name": "lou", "turn": 5}), ("/api/fire", {"name": "lou"})):
            status, err = call(url, b, **hdr)
            self.assertEqual(status, 400, url)
            self.assertIn("no active member named lou", err.decode(), url)
        self.assertEqual(json.loads(call("/api/commands?name=lou")[1]), [])  # no composer for a fired member
        self.assertNotIn("lou", self.coteam("ls").stdout)  # the CLI lists the active team only
        self.assertEqual(call("/")[0], 200)
        self.assertEqual(call("/api/members", Host="evil.example")[0], 403)
        self.assertEqual(call("/api/say", {"name": "lead", "text": "x"}, Origin="https://evil.example",
                              **{"Content-Type": "application/json"})[0], 403)
        self.assertEqual(call("/api/say", {"name": "lead", "text": "x"}, **{"Content-Type": "text/plain"})[0], 415)
        self.assertEqual(call("/api/hire", {"name": "../x", "role": "r"}, **{"Content-Type": "application/json"})[0], 400)
        self.assertEqual(call("/api/say", {"name": "lead", "text": "hi"}, **{"Content-Type": "application/json"})[0], 200)
        self.wait_for(lambda: any(e["text"] == "echo: hi" for e in json.loads(call("/api/log/lead?after=0")[1])["entries"]),
                      "lead's answer via the API")
        self.wait_idle("lead")
        status, body = call("/api/search/lead?q=ECHO%3A+hi")
        self.assertEqual((status, [h["text"] for h in json.loads(body)["hits"]]), (200, ["echo: hi"]))
        self.assertEqual(call("/api/search/lead?q=h")[0], 400)  # too short
        self.assertEqual(call("/api/search/lead")[0], 400)

        js = {"Content-Type": "application/json"}
        # overview: every team at once, with states, tapes, spend, today's figures and the activity feed
        o = json.loads(call("/api/overview")[1])
        lead = o["teams"][0]["members"][0]
        self.assertEqual((o["teams"][0]["id"], lead["name"], lead["state"], len(lead["tape"])), ("main", "lead", "idle", 48))
        self.assertEqual(lead["answer"]["text"], "echo: hi")
        self.assertRegex(lead["session"], r"^[0-9a-f]{16}$")  # the page ties a pending CLI switch to it,
        self.assertNotIn(json.loads((self.home / "roster.json").read_text())["lead"]["session_id"].encode(), call("/api/overview")[1])  # and no resume id goes out
        self.assertIn("d", lead["tape"])  # the answer is in the last 24 hours
        self.assertEqual((o["today"]["turns"], o["today"]["from_you"], "week" in o), (1, 1, False))
        self.assertEqual(o["teams"][0]["home"], str(self.home.resolve()))
        self.assertEqual(o["feed"][0]["text"], "echo: hi")
        self.assertIn("Team log", json.loads(call("/api/journal?team=main")[1])["text"])

        # attachments: saved under uploads/<member>/, their paths added to the message
        import base64
        b64 = lambda data: base64.b64encode(data).decode()  # noqa: E731
        files = [{"name": "shot.png", "data": b64(b"\x89PNG fake")}, {"name": "../../evil name.txt", "data": b64(b"hi")}]
        self.assertEqual(call("/api/say", {"name": "lead", "text": "see these", "files": files}, **js)[0], 200)
        saved = {p.name.split("-", 3)[-1]: p for p in (self.home / "uploads" / "lead").iterdir()}
        self.assertEqual(sorted(saved), ["evil_name.txt", "shot.png"])  # stayed inside uploads/lead
        self.assertEqual(saved["shot.png"].read_bytes(), b"\x89PNG fake")
        self.wait_for(lambda: any(f"- {saved['evil_name.txt'].resolve()}" in c["prompt"] for c in self.calls_list()),
                      "paths in the prompt")
        self.assertEqual(call("/api/say", {"name": "lead", "text": "", "files": files[:1]}, **js)[0], 200)  # files only
        self.assertEqual(call("/api/say", {"name": "lead", "text": "x", "files": [{"name": "a", "data": "@@"}]}, **js)[0], 400)
        self.assertEqual(len(list((self.home / "uploads" / "lead").iterdir())), 3)  # the bad one wrote nothing

        # teams: create one, it gets its own lead, and messages stay inside it
        self.assertEqual(call("/api/members?team=web")[0], 400)
        self.assertEqual(call("/api/teams", {"name": "../x"}, **js)[0], 400)
        self.assertEqual(call("/api/teams", {"name": "web", "repo": str(self.tmp / "nope")}, **js)[0], 400)
        self.assertEqual(call("/api/teams", {"name": "web", "context": "Web ctx", "autocompact": "60000"}, **js)[0], 200)
        self.assertEqual(json.loads(call("/api/settings?team=web")[1])["context"], "Web ctx")
        self.assertEqual(call("/api/settings", {"team": "web", "context": "New ctx", "autocompact": ""}, **js)[0], 200)
        got = json.loads(call("/api/settings?team=web")[1])
        self.assertEqual((got["context"], got["autocompact"]), ("New ctx", None))
        self.assertEqual(call("/api/settings", {"team": "web", "autocompact": "lots"}, **js)[0], 400)
        self.assertEqual([t["id"] for t in json.loads(call("/api/teams")[1])], ["main", "web"])
        self.assertEqual(call("/api/hire", {"team": "web", "name": "bob", "role": "r"}, **js)[0], 200)
        self.assertEqual([m["name"] for m in json.loads(call("/api/members?team=web")[1])], ["lead", "bob"])
        self.assertEqual([m["name"] for m in json.loads(call("/api/members")[1]) if m["state"] == "active"], ["lead"])
        self.assertEqual(call("/api/say", {"team": "web", "name": "lead", "text": "web hi"}, **js)[0], 200)
        self.wait_for(lambda: any(e["text"] == "echo: web hi"
                                  for e in json.loads(call("/api/log/lead?team=web&after=0")[1])["entries"]), "web lead's answer")
        self.assertNotIn("web hi", json.dumps(json.loads(call("/api/log/lead?after=0")[1])))

        # autocomplete: a member's own commands after a turn; none before it (no claude started outside the turn's sandbox) or for Codex
        cmds = ["work-report", "ponytail:ponytail-help", "compact"]
        self.assertEqual(json.loads(call("/api/commands?team=web&name=lead")[1]), cmds)
        n = len(self.calls_list())
        self.assertEqual(json.loads(call("/api/commands?team=web&name=bob")[1]), [])  # bob hasn't run yet
        self.assertEqual(len(self.calls_list()), n)
        self.assertEqual(call("/api/hire", {"team": "web", "name": "cx", "role": "r", "cli": "codex"}, **js)[0], 200)
        self.assertEqual(json.loads(call("/api/commands?team=web&name=cx")[1]), [])
        # the CLI's suggested next prompt, kept from the member's last turn; none before a turn or for Codex
        self.wait_for(lambda: json.loads(call("/api/members?team=web")[1])[0]["suggestion"] == "run the tests", "suggestion")
        self.assertEqual([m["suggestion"] for m in json.loads(call("/api/members?team=web")[1])[1:]], ["", ""])
        # context use: the last call's input + cache tokens, the window the CLI reported; nothing before a turn
        ctx = lambda: [m["context"] for m in json.loads(call("/api/members?team=web")[1])]  # noqa: E731
        self.assertEqual(ctx()[0], {"tokens": 1100, "window": 10000, "limit": 10000})
        self.assertEqual(ctx()[1:], [None, None])
        lead = lambda: json.loads(call("/api/members?team=web")[1])[0]  # noqa: E731
        self.assertEqual(call("/api/say", {"team": "web", "name": "lead", "text": "FAIL"}, **js)[0], 200)
        self.wait_for(lambda: any(e["kind"] == "error" for e in json.loads(call("/api/log/lead?team=web&after=0")[1])["entries"]),
                      "failed turn")
        self.wait_idle("lead", self.root / "teams" / "web")
        self.assertFalse(lead()["busy"])
        self.assertEqual(lead()["suggestion"], "")  # a failed turn clears it
        self.assertEqual(call("/api/say", {"team": "web", "name": "lead", "text": "again"}, **js)[0], 200)
        self.wait_idle("lead", self.root / "teams" / "web")
        self.assertEqual(lead()["suggestion"], "run the tests")
        self.assertEqual(call("/api/commands?team=web&name=../x")[0], 400)

        # display names with spaces: the id is derived from them, the name is kept for the UI
        self.assertEqual(json.loads(call("/api/teams", {"name": "Web team"}, **js)[1])["id"], "web-team")
        self.assertEqual(call("/api/teams", {"name": "web TEAM"}, **js)[0], 400)  # same id
        self.assertIn({"id": "web-team", "name": "Web team"}, json.loads(call("/api/teams")[1]))
        self.assertEqual(call("/api/hire", {"team": "web-team", "name": "Jane Doe", "role": "r"}, **js)[0], 200)
        jane = json.loads(call("/api/members?team=web-team")[1])[1]
        self.assertEqual((jane["name"], jane["display"]), ("jane-doe", "Jane Doe"))

        # archive: read-only for the page, listed in the overview with its date, writes refused; restore brings it back
        self.assertEqual(call("/api/disband", {"team": "web-team"}, **js)[0], 404)
        self.assertEqual(call("/api/archive", {"team": "web-team"}, **js)[0], 200)
        t = next(t for t in json.loads(call("/api/overview")[1])["teams"] if t["id"] == "web-team")
        self.assertTrue(t["archived"])
        self.assertEqual(t["members"], [])
        self.assertNotIn("web-team", [t["id"] for t in json.loads(call("/api/teams")[1])])
        self.assertEqual([m["name"] for m in json.loads(call("/api/members?team=web-team")[1])], ["lead", "jane-doe"])  # chats stay readable
        self.assertEqual(call("/api/log/lead?team=web-team&after=0")[0], 200)
        self.assertEqual(json.loads(call("/api/commands?team=web-team&name=lead")[1]), [])
        for url, body in (("/api/say", {"name": "lead", "text": "x"}), ("/api/hire", {"name": "z", "role": "r"}),
                          ("/api/settings", {"context": "x"}), ("/api/archive", {})):
            status, err = call(url, {"team": "web-team", **body}, **js)
            self.assertEqual(status, 400, url)
            self.assertIn("archived and read-only", err.decode(), url)
        # a restore that fails after its hire leaves an active lead on a still-archived team: still read-only
        lead_log = self.root / "teams" / "web-team" / "logs" / "lead.jsonl"
        lead_log.rename(lead_log.with_suffix(".bak"))
        lead_log.mkdir()
        self.assertNotEqual(call("/api/restore", {"team": "web-team"}, **js)[0], 200)
        n = len(self.calls_list())
        self.assertEqual(json.loads(call("/api/commands?team=web-team&name=lead")[1]), [])
        self.assertEqual(len(self.calls_list()), n)  # no claude started for the list
        lead_log.rmdir()
        lead_log.with_suffix(".bak").rename(lead_log)
        self.assertEqual(call("/api/restore", {"team": "web-team"}, **js)[0], 200)
        self.assertEqual(call("/api/restore", {"team": "web-team"}, **js)[0], 400)
        self.assertEqual([m["name"] for m in json.loads(call("/api/members?team=web-team")[1]) if m["state"] == "active"], ["lead"])

    def test_every_post_route_checks_the_origin_and_a_team_route_refuses_an_archived_team(self):
        tables = load_coteam("coteam_mod_routes")  # a new route is covered by being in one of them
        self.coteam("new-team", "gone")
        self.coteam("archive", "gone")
        self.background_api()
        # a route here skips the team switch and the archive check, so adding one is a decision: a team's route goes in POST_TEAM
        self.assertEqual(set(tables.POST_GLOBAL), {"/api/teams", "/api/plugin", "/api/plugin-call", "/api/config", "/api/cli-check", "/api/cli-update", "/api/template-put", "/api/template-delete",
                                                   "/api/schedule-add", "/api/schedule-edit", "/api/schedule-pause", "/api/schedule-run", "/api/schedule-rm", "/api/restore"})
        for path in [*tables.POST_GLOBAL, *tables.POST_TEAM]:
            self.assertEqual(self.web(path, {"team": "main"}, {"Origin": "http://evil.example"})[0], 403, path)
        for path in tables.POST_TEAM:
            code, _, body = self.web(path, {"team": "gone"})
            self.assertEqual(code, 400, path)
            self.assertIn("is archived and read-only", body.decode(), path)


if __name__ == "__main__":
    unittest.main()
