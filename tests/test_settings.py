"""App settings, the Terminal button, Keep awake: python3 tests/par.py -k test_settings."""
# Before you change this, read docs/dev/tests.md and docs/dev/settings.md.
from base import *

ANY = unittest.mock.ANY


class SettingsTest(CoteamTest):
    def test_app_config_defaults_and_cli_on(self):
        self.env["COTEAM_CODEX"] = "/nonexistent/codex"
        self.background_api()
        self.assertFalse((self.root / "config.json").exists())
        want = lambda on, installed: {"on": on, "path": "", "installed": installed, "model": "", "effort": "", "version": ANY}  # noqa: E731 (the versions have their own test)
        # no saved choice: on follows installed
        self.assertEqual(self.get_json("/api/config"), {"claude": want(True, True), "codex": want(False, False), "agy": want(False, True),  # agy is off though installed
                                                           "terminal": "", "awake": "off", "models": {"claude": [], "codex": [], "agy": []}, "checking": ANY})
        # off because it isn't installed, nothing saved: hire says so, the way /api/config does
        self.assertIn("codex CLI not found", self.coteam("hire", "cx", "--role", "x", "--cli", "codex", ok=False).stderr)
        res = self.coteam("hire", "rita", "--role", "x", ok=False, COTEAM_CLAUDE="/nonexistent/claude")
        self.assertIn("claude CLI not found: install Claude Code or set its path in the app settings", res.stderr)
        self.assertEqual(self.post("/api/config", {"codex": {"on": True}})[1]["codex"], want(True, False))  # a saved choice wins
        self.assertEqual(self.post("/api/config", {"claude": {"on": False}})[1]["claude"], want(False, True))
        self.assertEqual(json.loads((self.root / "config.json").read_text()), {"codex": {"on": True}, "claude": {"on": False}})
        # off blocks a hire, from the CLI and the API, with a clear error; the lead and members already on it are left alone
        res = self.coteam("hire", "rita", "--role", "x", ok=False)
        self.assertIn("claude is turned off in the app settings", res.stderr)
        code, body = self.post("/api/hire", {"name": "rita", "role": "x"})
        self.assertEqual((code, body["error"][:37]), (400, "claude is turned off in the app setti"))
        self.assertNotIn("rita", json.loads((self.home / "roster.json").read_text()))
        self.coteam("new-team", "other")  # its lead is a Claude member all the same
        self.coteam("--team", "other", "say", "lead", "hi")
        self.wait_for(lambda: any(c["prompt"].endswith("hi") for c in self.calls_list()), "the lead's turn")
        self.assertIn("codex CLI not found", self.coteam("--team", "main", "hire", "cx", "--role", "x", "--cli", "codex", ok=False).stderr)  # on but missing

    def test_app_config_path_and_env(self):
        bin_dir = self.tmp / "bin"
        bin_dir.mkdir()
        for cli in ("claude", "codex"):
            (bin_dir / f"my{cli}").symlink_to(ROOT / "tests" / f"fake_{cli}.py")
        path = os.pathsep.join(d for d in os.environ["PATH"].split(os.pathsep)
                               if not any((Path(d) / c).exists() for c in ("claude", "codex")))  # a fallback to the bare name finds nothing
        self.env.update(PATH=path, COTEAM_CLAUDE="", COTEAM_CODEX="")
        self.background_api()
        self.assertEqual([c["installed"] for k, c in self.get_json("/api/config").items() if k in ("claude", "codex")], [False, False])
        cfg = self.post("/api/config", {"claude": {"path": str(bin_dir / "myclaude")}, "codex": {"path": str(bin_dir / "mycodex")}})[1]
        self.assertEqual([(c["path"], c["installed"], c["on"]) for k, c in cfg.items() if k in ("claude", "codex")],
                         [(str(bin_dir / "myclaude"), True, True), (str(bin_dir / "mycodex"), True, True)])  # no restart needed
        self.coteam("hire", "cx", "--role", "x", "--repo", str(self.repo), "--cli", "codex")  # the installed check uses the path
        self.coteam("hire", "rita", "--role", "x")
        self.coteam("say", "rita", "hi")  # the turn runs the configured binary
        self.wait_for(lambda: any(c["prompt"].endswith("hi") for c in self.calls_list()), "rita's turn")
        self.post("/api/config", {"codex": {"path": "/nonexistent/codex"}})
        self.assertIn("codex CLI not found", self.coteam("hire", "cy", "--role", "x", "--cli", "codex", ok=False).stderr)
        self.coteam("hire", "cy", "--role", "x", "--repo", str(self.repo), "--cli", "codex", COTEAM_CODEX=str(bin_dir / "mycodex"))  # env wins

    def test_app_config_default_model_and_effort(self):
        self.background_api()
        self.assertEqual(self.post("/api/config", {"claude": {"model": "haiku", "effort": "low"}})[0], 200)
        self.coteam("hire", "rita", "--role", "x")
        self.post("/api/hire", {"name": "lou", "role": "x", "model": "", "effort": ""})
        self.coteam("hire", "max", "--role", "x", "--model", "opus", "--effort", "high")  # explicit ones win
        self.coteam("hire", "dee", "--role", "x", "--model", "default", "--effort", "default")  # the CLI's own defaults win too
        self.post("/api/hire", {"name": "eve", "role": "x", "model": "default"})
        self.coteam("hire", "cx", "--role", "x", "--repo", str(self.repo), "--cli", "codex")  # another CLI's defaults
        r = json.loads((self.home / "roster.json").read_text())
        self.assertEqual([(r[n]["model"], r[n]["effort"]) for n in ("rita", "lou", "max", "cx", "dee", "eve")],
                         [("haiku", "low"), ("haiku", "low"), ("opus", "high"), (None, None), (None, None), (None, "low")])

    def test_app_config_post_checks(self):
        self.background_api()
        self.post("/api/config", {"claude": {"model": "opus", "path": "/x/claude"}})
        before = (self.root / "config.json").read_text()
        for bad in ({"gemini": {"on": True}}, {"claude": {"on": "yes"}}, {"claude": {"path": 3}}, {"claude": {"model": "no such model"}},
                    {"claude": {"path": "/x/cl\u0000aude"}}, {"claude": {"path": "/x/claude\n"}},  # control characters
                    {"claude": {"path": "./tests/fake_claude.py"}}, {"codex": {"path": "bin/codex"}},  # relative: the member's workdir
                    {"codex": {"model": "a b"}}, {"claude": {"effort": "huge"}}, {"claude": {"colour": "red"}}, {"claude": True},
                    {"claude": {"on": False}, "codex": {"effort": "huge"}}):  # checked whole: nothing of a bad request is saved
            code, body = self.post("/api/config", bad)
            self.assertEqual(code, 400, bad)
            self.assertIn("error", body)
        self.assertEqual((self.root / "config.json").read_text(), before)
        code, body = self.post("/api/config", {"claude": {"model": "", "effort": "max"}, "codex": {"effort": ""}})
        self.assertEqual((code, body["claude"]["model"], body["claude"]["effort"], body["claude"]["path"]), (200, "", "max", "/x/claude"))
        self.assertEqual(json.loads((self.root / "config.json").read_text()),
                         {"claude": {"model": "", "path": "/x/claude", "effort": "max"}, "codex": {"effort": ""}})
        self.assertEqual(sorted(p.name for p in self.root.glob("config.json*")), ["config.json", "config.json.lock"])  # staged in a tmp file, renamed over
        # a full model id, as hire takes it; Codex's too, though its models cache is empty here
        body = self.post("/api/config", {"claude": {"model": "claude-opus-5-5"}, "codex": {"model": "gpt-5.1-codex", "path": "codex"}})[1]
        self.assertEqual((body["claude"]["model"], body["codex"]["model"], body["codex"]["path"]), ("claude-opus-5-5", "gpt-5.1-codex", "codex"))
        (self.root / "config.json").write_text("not json")  # a broken file reads as defaults
        self.assertEqual(self.get_json("/api/config")["claude"]["path"], "")
        # values of the wrong type, and paths a turn would resolve in the member's workdir, read as unset
        (self.root / "config.json").write_text(json.dumps({"claude": {"on": 1, "path": 3, "model": 5, "effort": None},
                                                           "codex": {"path": "./fake_codex.py", "on": "yes"}, "gemini": {"on": True}}))
        want = {"on": True, "path": "", "installed": True, "model": "", "effort": "", "version": ANY}
        self.assertEqual(self.get_json("/api/config"), {"claude": want, "codex": want, "agy": {**want, "on": False}, "terminal": "", "awake": "off",
                                                           "models": {"claude": [], "codex": [], "agy": []}, "checking": ANY})
        from coteam_lib import core
        with unittest.mock.patch.object(core, "ROOT", self.root), unittest.mock.patch.dict(os.environ, COTEAM_CODEX=""):
            self.assertEqual(core.cli_bin("codex"), "codex")  # the bare name, not the relative path
        (self.root / "config.json").write_text(json.dumps({"claude": {"path": "/x/cl\u0000aude"}}))
        self.assertEqual(self.get_json("/api/config")["claude"]["path"], "")

    def test_app_config_saves_under_a_lock(self):
        import fcntl
        self.background_api()
        self.post("/api/config", {"claude": {"model": "opus"}})
        with open(self.root / "config.json.lock", "a") as f:  # another server saving: this one waits its turn
            fcntl.flock(f, fcntl.LOCK_EX)
            res = []
            t = threading.Thread(target=lambda: res.append(self.post("/api/config", {"codex": {"effort": "low"}})))
            t.start()
            time.sleep(0.3)
            self.assertEqual(res, [])
            (self.root / "config.json").write_text(json.dumps({"claude": {"model": "haiku"}}))  # what the other one saved
        t.join(10)
        self.assertEqual(res[0][0], 200)
        self.assertEqual(json.loads((self.root / "config.json").read_text()), {"claude": {"model": "haiku"}, "codex": {"effort": "low"}})

    def fake_caffeinate(self):
        """A stand-in that records its argv and pid, then stays up; the real caffeinate is never run."""
        rec, exe = self.tmp / "caffeinate.log", self.tmp / "caffeinate"
        exe.write_text(f'#!/bin/sh\necho "$$ $*" >> "{rec}"\nexec sleep 60\n')
        exe.chmod(0o755)
        self.env["COTEAM_CAFFEINATE"] = str(exe)
        return lambda: [x.split() for x in rec.read_text().splitlines()] if rec.exists() else []

    def test_keep_awake_modes(self):
        starts = self.fake_caffeinate()
        patch = unittest.mock.patch.dict(os.environ, self.env)
        patch.start()
        self.addCleanup(patch.stop)
        mod = load_coteam("coteam_awake")
        mod.core.ROOT = self.root
        mod.use_team("main")
        self.addCleanup(mod.stop_awake)
        mod.keep_awake()
        self.assertEqual((mod.awake_status(), starts()), ({"mode": "off", "active": False, "supported": True}, []))
        mod.save_config({"awake": "on"})
        mod.keep_awake()
        proc = mod.appconfig.AWAKE["proc"]
        mod.keep_awake()  # one child, not one per tick
        self.wait_for(lambda: starts(), "caffeinate to start")
        self.assertEqual(starts(), [[str(proc.pid), "-i", "-w", str(os.getpid())]])
        self.assertEqual(mod.awake_status(), {"mode": "on", "active": True, "supported": True})
        mod.save_config({"awake": "off"})
        mod.keep_awake()
        self.assertIsNotNone(proc.returncode)  # killed and reaped
        self.assertFalse(mod.awake_status()["active"])
        mod.save_config({"awake": "agent"})
        mod.keep_awake()
        self.assertFalse(mod.awake_status()["active"])  # nobody works
        mod.use_team("main")
        with mod.locked("lead.run"):  # what a working member's drainer holds
            mod.keep_awake()
            self.assertTrue(mod.awake_status()["active"])
        mod.keep_awake()
        self.assertFalse(mod.awake_status()["active"])
        for bad in ("always", "", None, True):
            with self.assertRaises(mod.Err):
                mod.save_config({"awake": bad})
        self.assertEqual(mod.config()["awake"], "agent")

    def test_keep_awake_failure_is_logged_once(self):
        mod = load_coteam("coteam_awake_fail")
        mod.core.ROOT = self.root
        mod.save_config({"awake": "on"})
        out = io.StringIO()
        with unittest.mock.patch.dict(os.environ, {"COTEAM_CAFFEINATE": str(self.tmp / "nope")}), contextlib.redirect_stdout(out):
            mod.keep_awake()
            mod.keep_awake()
        self.assertEqual(out.getvalue().count("keep awake:"), 1)
        self.assertFalse(mod.appconfig.awake_active())

    def test_keep_awake_first_check_at_server_start(self):
        starts = self.fake_caffeinate()
        (self.root / "config.json").write_text('{"awake": "on"}')
        self.background_api()
        self.assertIs(self.get_json("/api/overview")["awake"]["active"], True)
        self.wait_for(lambda: starts(), "caffeinate to start")

    def test_keep_awake_scan_skips_a_team_it_cannot_use(self):
        mod = load_coteam("coteam_awake_gone")
        mod.core.ROOT = self.root
        with unittest.mock.patch.object(mod.appconfig, "teams", lambda: [{"id": "gone"}, {"id": "main"}]):
            mod.use_team("main")
            with mod.locked("lead.run"):
                self.assertTrue(mod.appconfig.anyone_working())

    def test_keep_awake_api(self):
        starts = self.fake_caffeinate()
        self.background_api()
        self.assertEqual(self.get_json("/api/overview")["awake"], {"mode": "off", "active": False, "supported": True})
        self.assertEqual(self.post("/api/config", {"awake": "sometimes"})[0], 400)
        code, cfg = self.post("/api/config", {"awake": "on"})
        self.assertEqual((code, cfg["awake"]), (200, "on"))
        self.assertEqual(self.get_json("/api/overview")["awake"], {"mode": "on", "active": True, "supported": True})
        self.wait_for(lambda: starts(), "caffeinate to start")
        pid = int(starts()[0][0])
        self.post("/api/config", {"awake": "off"})
        self.wait_for(lambda: not self.alive(pid), "caffeinate to die")
        self.assertEqual(len(starts()), 1)

    def stub(self, bindir, exe, code=0, err="", hold=False):
        """An executable that records [argv, cwd] in <bindir>/<exe>.json (written whole, then renamed) and exits with code.
        hold: it stays up until <bindir>/go exists (30 s at most, so whoever waits for it fails the test), then makes <bindir>/done."""
        bindir.mkdir(exist_ok=True)
        rec = bindir / f"{exe}.json"
        held = (f'end = time.time() + 30\nwhile not os.path.exists({str(bindir / "go")!r}) and time.time() < end: time.sleep(0.02)\n'
                f'open({str(bindir / "done")!r}, "w").close()\n') if hold else ""
        (bindir / exe).write_text(f'#!{sys.executable}\nimport json, os, sys, time\njson.dump([sys.argv, os.getcwd()], open({str(rec)!r} + ".tmp", "w"))\n'
                                  f'os.rename({str(rec)!r} + ".tmp", {str(rec)!r})\n{held}sys.stderr.write({err!r})\nsys.exit({code})\n')
        (bindir / exe).chmod(0o755)
        return rec

    def test_terminal_button_opens_the_members_folder_in_the_terminal_app(self):
        self.coteam("hire", "rita", "--role", "x", "--repo", str(self.repo))
        bindir = self.tmp / "tbin"
        recs = {exe: self.stub(bindir, exe) for exe in ("osascript", "x-terminal-emulator")}  # stand-ins: nothing real opens
        self.env.update(PATH=f"{bindir}{os.pathsep}{bindir.parent / 'nope'}{os.pathsep}/usr/bin:/bin", TERM_PROGRAM="iTerm.app")
        self.background_api()
        wd = json.loads((self.home / "roster.json").read_text())["rita"]["workdir"]
        self.assertEqual(self.post("/api/terminal", {"name": "rita"})[0], 200)
        if sys.platform == "darwin":  # the folder is an argv item of the script, never in its source, and never handed to `open`
            self.wait_for(recs["osascript"].exists, "the terminal command")
            argv, _ = json.loads(recs["osascript"].read_text())
            self.assertEqual((argv[1], argv[3:]), ("-e", ["--", wd]))
            self.assertIn('tell application "iTerm"', argv[2])
            self.assertIn("cd -- ", argv[2])
            self.assertNotIn(wd, argv[2])
        else:
            self.wait_for(recs["x-terminal-emulator"].exists, "the terminal command")
            argv, cwd = json.loads(recs["x-terminal-emulator"].read_text())
            self.assertEqual((argv[0], os.path.realpath(cwd)), (str(bindir / "x-terminal-emulator"), os.path.realpath(wd)))
        code, body = self.post("/api/terminal", {"name": "nobody"})
        self.assertEqual(code, 400)
        self.assertIn("no active member", body["error"])
        shutil.rmtree(wd, ignore_errors=True)
        code, body = self.post("/api/terminal", {"name": "rita"})
        self.assertEqual(code, 400)
        self.assertIn("doesn't exist", body["error"])

    def terminal_call(self, platform, path, folder=None, opener=None, wait=30, **env):
        """open_terminal's own code, as on `platform`, with PATH and a member whose workdir is `folder`."""
        mod = load_coteam("coteam_mod_terminal")
        g = mod.open_terminal.__globals__
        mod.core.ROOT, mod.core.HOME = self.root, self.home
        folder = folder or self.tmp / "folder"
        folder.mkdir(exist_ok=True)
        old = {k: g[k] for k in ("member", "sys", "OPEN", "TERMINAL_WAIT")}, dict(os.environ)
        g["member"], g["sys"] = (lambda n: {"workdir": str(folder)}), types.SimpleNamespace(platform=platform)
        g["OPEN"] = opener or g["OPEN"]
        g["TERMINAL_WAIT"] = {"darwin": wait, "linux": wait}  # a python stand-in can take over 2 s to start on a loaded machine: that was the flake
        os.environ.update(PATH=path, **env)
        try:
            mod.open_terminal("rita")
        finally:
            g.update(old[0])
            os.environ.clear()
            os.environ.update(old[1])

    def test_terminal_on_macos_runs_a_cd_in_a_new_window(self):
        bindir = self.tmp / "mbin"
        rec = self.stub(bindir, "osascript")
        folder = self.tmp / "it's a folder"
        self.terminal_call("darwin", str(bindir), folder, TERM_PROGRAM="Apple_Terminal")
        argv, _ = json.loads(rec.read_text())
        self.assertEqual((argv[1], argv[3:]), ("-e", ["--", str(folder)]))
        self.assertIn('tell application "Terminal"', argv[2])
        self.assertIn('"cd -- " & quoted form of item 1 of argv', argv[2])
        self.assertIn('set was to application "Terminal" is running', argv[2])  # a just-launched app's own window is used, not a second one
        self.assertIn("do script c in window 1", argv[2])
        self.assertNotIn(str(folder), argv[2])  # a path is data: it can't end up as script source
        self.terminal_call("darwin", str(bindir), folder, TERM_PROGRAM="iTerm.app")
        script = json.loads(rec.read_text())[0][2]
        self.assertIn("create window with default profile", script)
        self.assertIn('set was to application "iTerm" is running', script)
        self.assertIn("else\nrepeat 50 times", script)  # not running before: wait for its launch window and write into it
        self.stub(bindir, "osascript", 41, "boom: no such app")  # a launcher that fails is reported, with what it said
        with self.assertRaisesRegex(Exception, "can't open a terminal: boom: no such app"):
            self.terminal_call("darwin", str(bindir), folder)

    def test_terminal_on_macos_never_holds_the_request_for_a_slow_osascript(self):
        # e.g. the first Automation prompt: the request answers while osascript still runs, a later failure lands in the member's chat
        self.coteam("hire", "rita", "--role", "x", "--repo", str(self.repo))
        # a folder each: a stand-in slow to start reads its file late, so rewriting that file would change what it does
        for sub, code, err in (("slow", 0, ""), ("slowfail", 41, "not allowed")):
            bindir = self.tmp / sub
            self.stub(bindir, "osascript", code, err, hold=True)
            t0 = time.monotonic()
            self.terminal_call("darwin", str(bindir), wait=2)
            self.assertLess(time.monotonic() - t0, 3.5)  # the 2 s wait and no more; the stand-in's slow start isn't in it
            self.assertFalse((bindir / "done").exists())  # and it answered with osascript still held
            (bindir / "go").touch()
            self.wait_for((bindir / "done").exists, f"the {sub} osascript to finish")
        self.wait_for(lambda: any(e["kind"] == "error" and "not allowed" in e["text"] for e in self.log("rita")), "the late failure in the chat")
        self.assertFalse([e for e in self.log("rita") if e["kind"] == "error" and e["text"] != "can't open a terminal: not allowed"])  # the slow success logged nothing

    def test_terminal_setting_is_validated_and_picks_ghostty_or_alacritty_through_open(self):
        post = lambda body: self.post("/api/config", body)
        self.background_api()
        self.assertEqual(post({"terminal": "Ghostty"})[1]["terminal"], "Ghostty")
        self.assertEqual(json.loads((self.root / "config.json").read_text())["terminal"], "Ghostty")
        code, body = post({"terminal": "xterm"})
        self.assertEqual(code, 400)
        self.assertIn("unknown terminal", body["error"])
        self.assertEqual(post({"terminal": None})[0], 400)  # null is no way to clear it
        self.assertEqual(post({"claude": {"on": True}})[1]["terminal"], "Ghostty")  # other saves keep it
        self.assertEqual(post({"terminal": ""})[1]["terminal"], "")  # Auto: not stored
        self.assertNotIn("terminal", json.loads((self.root / "config.json").read_text()))
        (self.root / "config.json").write_text('{"terminal": "xterm"}')
        self.assertEqual(self.get_json("/api/config")["terminal"], "")  # a hand-edited unknown one reads as unset
        # the argv: a fixed list through `open`, the folder only an item of it, no osascript
        bindir = self.tmp / "obin"
        rec = self.stub(bindir, "open")
        folder = self.tmp / "my folder"
        for app, want in (("Ghostty", ["-na", "Ghostty", "--args", f"--working-directory={folder}"]),
                          ("Alacritty", ["-na", "Alacritty", "--args", "--working-directory", str(folder)])):
            (self.root / "config.json").write_text(json.dumps({"terminal": app}))
            self.terminal_call("darwin", "/nonexistent", folder, opener=str(bindir / "open"))
            self.assertEqual(json.loads(rec.read_text())[0][1:], want)
            rec.unlink()
        self.stub(bindir, "open", 1, "Unable to find application named 'Ghostty'")  # not installed: the human sees it
        (self.root / "config.json").write_text('{"terminal": "Ghostty"}')
        with self.assertRaisesRegex(Exception, "Unable to find application"):
            self.terminal_call("darwin", "/nonexistent", folder, opener=str(bindir / "open"))
        (self.root / "config.json").write_text('{"terminal": "iTerm"}')  # a choice beats TERM_PROGRAM
        osa = self.stub(bindir, "osascript")
        self.terminal_call("darwin", str(bindir), folder, TERM_PROGRAM="Apple_Terminal")
        self.assertIn('tell application "iTerm"', json.loads(osa.read_text())[0][2])

    def test_terminal_on_linux_launches_the_absolute_path_and_reports_a_quick_failure(self):
        mine = self.tmp / "lbin"
        rec = self.stub(mine, "x-terminal-emulator")
        folder = self.tmp / "wd"
        folder.mkdir()
        (folder / "x-terminal-emulator").write_text("#!/bin/sh\ntouch planted\n")  # a member's look-alike in its own folder
        (folder / "x-terminal-emulator").chmod(0o755)
        rel = os.path.relpath(mine, os.getcwd())  # a relative PATH entry: it must not be looked up again from the folder
        self.terminal_call("linux", rel, folder)
        self.wait_for(rec.exists, "the terminal")
        argv, cwd = json.loads(rec.read_text())
        self.assertEqual((argv[0], os.path.realpath(cwd)), (str(mine / "x-terminal-emulator"), os.path.realpath(folder)))
        self.assertFalse((folder / "planted").exists())
        self.stub(mine, "x-terminal-emulator", 41, "no display")
        with self.assertRaisesRegex(Exception, "no display"):
            self.terminal_call("linux", str(mine), folder)
        with self.assertRaisesRegex(Exception, "no terminal app found"):
            self.terminal_call("linux", str(self.tmp / "nothing"), folder)


if __name__ == "__main__":
    unittest.main()
