"""claude and codex: command lines, events, models, limits, MCP servers: python3 tests/par.py -k test_clis."""
# Before you change this, read docs/dev/tests.md and docs/dev/clis.md.
from base import *


def has_locale(name):
    r = subprocess.run([sys.executable, "-c", "import locale, sys; locale.setlocale(locale.LC_ALL, sys.argv[1])", name], capture_output=True)
    return r.returncode == 0


class ClisTest(CoteamTest):
    def test_toml_inline(self):
        # codex parses -c values as TOML: emoji must not become JSON's surrogate pairs, DEL must be escaped
        try:
            import tomllib
        except ImportError:
            self.skipTest("tomllib needs Python 3.11")
        m = load_coteam("coteam_mod")
        v = {"/tmp/😀 ü\x7f\"\\x": "write", "net": {"on": True, "off": False, "d": {"é.example": "allow"}}}
        self.assertEqual(tomllib.loads("v = " + m.toml_inline(v))["v"], v)

    def test_context_use_after_compact(self):
        mod = load_coteam("coteam_mod2")
        mod.core.ROOT, mod.core.HOME = self.root, self.home
        mod.core.CLAUDE_DIR = self.tmp / "claude2"
        d = mod.core.CLAUDE_DIR / "projects" / "p"
        d.mkdir(parents=True)
        use = {"type": "assistant", "message": {"usage": {"input_tokens": 5, "cache_read_input_tokens": 483000}}}
        cut = {"type": "system", "subtype": "compact_boundary", "compactMetadata": {"trigger": "manual", "preTokens": 483005, "postTokens": 20000}}
        m = {"session_id": "s1", "window": 1000000}
        for lines, want in (([use, cut], 20000), ([cut, use], 483005)):
            (d / "s1.jsonl").write_text("\n".join(json.dumps(x) for x in lines) + "\n")
            self.assertEqual(mod.context_use(m), {"tokens": want, "window": 1000000, "limit": 400000})
            self.assertEqual(mod.context_use({"session_id": "s1", "window": 10000})["limit"], 10000)  # a small window caps it
            self.assertEqual(mod.context_use({"session_id": "s1"})["limit"], 400000)  # unknown window: the flag applies
        mod.core.HOME = self.tmp / "team2"  # the team's autocompact is the limit
        mod.core.HOME.mkdir()
        (mod.core.HOME / "team.json").write_text('{"autocompact": 120000}')
        self.assertEqual(mod.context_use(m)["limit"], 120000)

    def test_hire_codex_needs_the_binary(self):
        res = self.coteam("hire", "cx", "--role", "x", "--repo", str(self.repo), "--cli", "codex", ok=False, COTEAM_CODEX="/nonexistent/codex")
        self.assertIn("codex CLI not found", res.stderr)
        self.assertNotIn("cx", self.coteam("ls").stdout)
        self.coteam("hire", "cx", "--role", "x", "--repo", str(self.repo), "--cli", "codex")

    def test_models_table_env_override_and_own_models(self):
        for k in [k for k in self.env if k.startswith("ANTHROPIC_")]:
            del self.env[k]
        self.env.update(ANTHROPIC_DEFAULT_OPUS_MODEL="claude-opus-1-0", ANTHROPIC_DEFAULT_HAIKU_MODEL="vendor.haiku:1")
        self.background_api()
        m = lambda mid, alias, name: {"id": mid, "alias": alias, "name": name}  # noqa: E731
        sonnet, fable = m("claude-sonnet-5-5", "sonnet", "Sonnet 5.5"), m("claude-fable-5-2", "fable", "Fable 5.2")
        haiku = m("vendor.haiku:1", "haiku", "vendor.haiku:1")  # the shell's override; an id that says no version stays as it is
        names = lambda x: {k: x[k] for k in ("id", "alias", "name")} if x else x  # noqa: E731 (effort has its own test)

        def models_now():
            got = self.get_json("/api/models")
            got["cli"] = {c: {"models": [names(x) for x in v["models"]], "default": names(v["default"])} for c, v in got["cli"].items()}
            return got

        got = models_now()["cli"]
        self.assertEqual(got["claude"], {"models": [m("claude-opus-1-0", "opus", "Opus 1.0"), sonnet, haiku, fable], "default": None})
        ship = [m(e["id"], None, e["name"]) for e in json.loads((ROOT / "models.json").read_text())["codex"]]  # the shipped Codex list
        self.assertEqual(got["codex"], {"models": ship, "default": None})

        (self.tmp / "claude").mkdir(exist_ok=True)
        (self.tmp / "claude" / "settings.json").write_text(json.dumps(
            {"model": "opus[1m]", "env": {"ANTHROPIC_DEFAULT_OPUS_MODEL": "claude-opus-5-6"}}))  # wins over the shell's
        (self.tmp / "codex").mkdir(exist_ok=True)
        (self.tmp / "codex" / "config.toml").write_text('model = "gpt-old"\n')
        status, body = self.post("/api/config", {"models": {"claude": ["claude-opus-5-7", "claude-new-9-1-20270101[1m]", "sonnet", "claude-opus-5-7"],
                                                            "codex": ["gpt-z", "gpt-a"]}})
        self.assertEqual((status, body["models"]["codex"]), (200, ["gpt-z", "gpt-a"]))
        got = models_now()
        opus = m("claude-opus-5-6", "opus", "Opus 5.6")
        self.assertEqual(got["cli"]["claude"]["models"], [opus, sonnet, haiku, fable, m("claude-opus-5-7", None, "Opus 5.7"),
                                                          m("claude-new-9-1-20270101[1m]", None, "New 9.1[1m]")])  # own ones last, none twice
        self.assertEqual(got["cli"]["claude"]["default"], m("claude-opus-5-6[1m]", "opus[1m]", "Opus 5.6[1m]"))
        self.assertEqual(got["cli"]["codex"], {"models": ship + [m("gpt-z", None, "gpt-z"), m("gpt-a", None, "gpt-a")],  # own ones after the file's
                                               "default": m("gpt-old", None, "gpt-old")})  # a default the file doesn't list keeps its id as its name
        self.assertEqual(list(got), ["cli"])

        before = (self.root / "config.json").read_text()
        for bad in (["claude-x"], {"gemini": []}, {"claude": "claude-x"}, {"claude": ["a b"]}, {"claude": [5]}, {"codex": ["x" * 81]}, None):
            self.assertEqual(self.post("/api/config", {"models": bad, "awake": "on"})[0], 400, bad)
        self.assertEqual((self.root / "config.json").read_text(), before)  # nothing of a refused save is kept
        self.assertEqual(self.post("/api/config", {"claude": {"model": "claude-opus-5-7"}})[1]["models"]["codex"], ["gpt-z", "gpt-a"])  # other saves keep them
        self.assertEqual(self.post("/api/config", {"models": {"claude": []}})[1]["models"], {"claude": [], "codex": ["gpt-z", "gpt-a"], "agy": []})
        # an exact id stays beside the alias that means it today: it pins, the alias moves
        self.post("/api/config", {"models": {"claude": ["claude-sonnet-5-5"]}})
        self.assertEqual([x["alias"] or x["id"] for x in self.get_json("/api/models")["cli"]["claude"]["models"]], ["opus", "sonnet", "haiku", "fable", "claude-sonnet-5-5"])
        self.assertEqual(self.post("/api/config", {"models": {"codex": ["default"]}})[0], 400)  # reserved: it clears the model
        (self.root / "config.json").write_text(json.dumps({"models": {"claude": ["ok-1", "a b", 3, "default"], "codex": "x"}}))  # hand-edited
        self.assertEqual(self.get_json("/api/config")["models"], {"claude": ["ok-1"], "codex": [], "agy": []})

    def test_models_claude_default_order_and_a_bad_codex_row(self):
        for k in [k for k in self.env if k.startswith("ANTHROPIC_")]:
            del self.env[k]
        self.env["ANTHROPIC_DEFAULT_MODEL"] = "sonnet"
        self.background_api()
        default = lambda cli="claude": (self.get_json("/api/models")["cli"][cli]["default"] or {}).get("id")  # noqa: E731
        (self.tmp / "claude").mkdir(exist_ok=True)
        settings = lambda **s: (self.tmp / "claude" / "settings.json").write_text(json.dumps(s))  # noqa: E731
        self.assertEqual(default(), "claude-sonnet-5-5")  # nothing else chooses
        settings(env={"ANTHROPIC_DEFAULT_MODEL": "fable"})
        self.assertEqual(default(), "claude-fable-5-2")
        settings(model="default", env={"ANTHROPIC_DEFAULT_MODEL": "opus[1m]"})
        self.assertEqual(default(), "claude-opus-5-5[1m]")
        for ignored in ("haiku", "opusplan", "inherit", "default"):
            settings(env={"ANTHROPIC_DEFAULT_MODEL": ignored})
            self.assertIsNone(default(), ignored)
        settings(model="opus")  # the settings' model beats ANTHROPIC_DEFAULT_MODEL
        self.assertEqual(default(), "claude-opus-5-5")
        settings(model="opus", env={"ANTHROPIC_MODEL": "claude-x-1"})  # and ANTHROPIC_MODEL beats both
        self.assertEqual(default(), "claude-x-1")
        settings(model="opus", env={"ANTHROPIC_MODEL": "default"})  # it beats the settings' model too
        self.assertIsNone(default())

    def test_models_effective_effort(self):
        for k in [k for k in self.env if k.startswith("ANTHROPIC_") or k == "CLAUDE_CODE_EFFORT_LEVEL"]:
            del self.env[k]
        self.background_api()
        (self.tmp / "claude").mkdir(exist_ok=True)
        (self.tmp / "codex").mkdir(exist_ok=True)
        self.post("/api/config", {"claude": {"effort": "max"}, "codex": {"effort": "max"},  # for new hires: not what an unset member runs at
                                  "models": {"claude": ["claude-opus-4-6", "claude-opus-4-7", "claude-opus-9"]}})

        def got(cli="claude"):
            return {x["alias"] or x["id"]: (x["effort"], x["efforts"]) for x in self.get_json("/api/models")["cli"][cli]["models"]}

        def settings(**s):
            (self.tmp / "claude" / "settings.json").write_text(json.dumps(s))

        efforts = lambda: {k: v[0] for k, v in got().items()}  # noqa: E731
        every = ["low", "medium", "high", "xhigh", "max"]
        # the documented defaults; a model the docs don't have is unknown
        self.assertEqual(got(), {"opus": ("medium", every), "sonnet": ("medium", every), "haiku": ("medium", every), "fable": ("medium", every),
                                 "claude-opus-4-6": ("high", ["low", "medium", "high", "max"]), "claude-opus-4-7": ("xhigh", every),
                                 "claude-opus-9": (None, None)})
        settings(effortLevel="low")  # the top-level key doesn't reach 5.5 and newer, and an unknown model may be one
        self.assertEqual(efforts(), {"opus": "medium", "sonnet": "medium", "haiku": "medium", "fable": "medium",
                                     "claude-opus-4-6": "low", "claude-opus-4-7": "low", "claude-opus-9": None})
        settings(effortLevel="low", modelSettings={"opus": {"effortLevel": "high"}, "claude-sonnet-5-5-20261101": {"effortLevel": "xhigh"},
                                                   "claude-opus-4-6": {"effortLevel": "xhigh"}, "claude-opus-9": {"effortLevel": "high"},
                                                   "claude-haiku-5-5": {"effortLevel": "max"}, "junk": 3})
        self.assertEqual(efforts(), {"opus": "high", "sonnet": "xhigh", "haiku": "medium", "fable": "medium",  # settings take no "max"
                                     "claude-opus-4-6": "high", "claude-opus-4-7": "low", "claude-opus-9": "high"})  # no xhigh on 4.6
        settings(maxEffortLevel="low", modelSettings={"opus": {"effortLevel": "high"}, "claude-opus-5-5": {"maxEffortLevel": "max"}})
        self.assertEqual((efforts()["opus"], efforts()["sonnet"]), ("high", "low"))  # a model's own cap replaces the top one
        settings(maxEffortLevel="high", env={"CLAUDE_CODE_EFFORT_LEVEL": "max"}, modelSettings={"opus": {"effortLevel": "low"}})
        self.assertEqual((efforts()["opus"], efforts()["claude-opus-9"]), ("high", "high"))  # the env var beats the settings, not the cap
        settings(env={"CLAUDE_CODE_EFFORT_LEVEL": "auto"}, maxEffortLevel="max")
        self.assertEqual(set(efforts().values()), {None})
        settings(env={"CLAUDE_CODE_EFFORT_LEVEL": "unset"}, maxEffortLevel="high", effortLevel="low")  # a cap: the default, lowered to it
        self.assertEqual((efforts()["opus"], efforts()["claude-opus-4-7"], efforts()["claude-opus-9"]), ("medium", "high", None))
        settings(model="opus")
        self.assertEqual(self.get_json("/api/models")["cli"]["claude"]["default"]["effort"], "medium")

        toml = self.tmp / "codex" / "config.toml"
        every = ["low", "medium", "high", "xhigh", "max"]
        self.assertEqual(got("codex")["gpt-6.3-astra"], ("low", every))  # the file's own default
        toml.write_text('[profiles.x]\nmodel_reasoning_effort = "xhigh"\n')  # not a top-level key
        self.assertEqual(got("codex")["gpt-6.3-astra"][0], "low")
        toml.write_text('  model_reasoning_effort = "medium"\n')
        self.assertEqual(got("codex")["gpt-6.2-sol"][0], "medium")
        toml.write_text("model = 'gpt-6.3-astra'\nmodel_reasoning_effort = 'high'  # mine\n")  # config.toml beats the file
        self.assertEqual(got("codex")["gpt-6.3-astra"], ("high", every))
        self.assertEqual(self.get_json("/api/models")["cli"]["codex"]["default"]["effort"], "high")
        toml.write_text('model = "gpt-6-sol"\n')  # a model the file dropped is still the default, by its id
        d = self.get_json("/api/models")["cli"]["codex"]
        self.assertEqual((d["default"]["id"], d["default"]["name"], "gpt-6-sol" in [x["id"] for x in d["models"]]), ("gpt-6-sol", "gpt-6-sol", False))

    def test_hire_codex_found_in_checkout(self):
        # turns put the coteam checkout on PATH, so a bare `codex` there counts as installed
        codex = ROOT / "codex"
        self.assertFalse(codex.exists())
        codex.symlink_to(ROOT / "tests" / "fake_codex.py")
        try:
            self.coteam("hire", "cx", "--role", "x", "--repo", str(self.repo), "--cli", "codex", COTEAM_CODEX="codex",
                         PATH=os.pathsep.join(d for d in os.environ["PATH"].split(os.pathsep) if not (Path(d) / "codex").exists()))
        finally:
            codex.unlink()

    def test_claude_events_turn_text_deltas_into_a_draft(self):
        mod = load_coteam("coteam_mod3")
        delta = lambda d, parent=None: {"type": "stream_event", "parent_tool_use_id": parent, "event": {"type": "content_block_delta", "index": 0, "delta": d}}  # noqa: E731
        ev = lambda e: [x for x in mod.claude_events(e) if x[0] == "draft"]  # noqa: E731
        self.assertEqual(ev({"type": "stream_event", "parent_tool_use_id": None, "event": {"type": "message_start", "message": {}}}), [("draft", None)])
        self.assertEqual(ev(delta({"type": "text_delta", "text": "Hel"})), [("draft", "Hel")])
        self.assertEqual(ev(delta({"type": "text_delta", "text": "x"}, "fg1")), [])  # a subagent's
        self.assertEqual(ev(delta({"type": "thinking_delta", "thinking": "hm"})), [])
        self.assertEqual(ev(delta({"type": "input_json_delta", "partial_json": "{"})), [])
        self.assertEqual(ev({"type": "stream_event", "event": 3}), [])
        self.assertEqual(ev({"type": "stream_event", "event": {"type": "content_block_delta", "delta": 3}}), [])
        self.assertEqual(ev({"type": "stream_event", "parent_tool_use_id": None, "event": {"type": "message_stop"}}), [("draft", None)])  # the message is over

    def test_claude_events_count_output_tokens(self):
        mod = load_coteam("coteam_mod3")
        tokens = lambda e: [v for k, v in mod.claude_events(e) if k == "tokens"]  # noqa: E731
        stream = lambda ev, parent=None: {"type": "stream_event", "parent_tool_use_id": parent, "event": ev}  # noqa: E731
        delta = lambda **d: stream({"type": "content_block_delta", "index": 0, "delta": d})  # noqa: E731
        self.assertEqual(tokens(stream({"type": "message_start", "message": {"usage": {"output_tokens": 1}}})), [("start", 0)])
        self.assertEqual(tokens(delta(type="thinking_delta", thinking="hmm")), [("think_chars", 3)])
        self.assertEqual(tokens(delta(type="input_json_delta", partial_json="{}")), [("chars", 2)])
        self.assertEqual(tokens(delta(type="signature_delta", signature="abc")), [])
        self.assertEqual(tokens(stream({"type": "message_delta", "usage": {"output_tokens": 9}})), [("exact", 9)])
        self.assertEqual(tokens(stream({"type": "message_delta", "usage": {"output_tokens": 9}}, "fg1")), [])  # a subagent's
        for usage in (None, 3, {}, {"output_tokens": "9"}):
            self.assertEqual(tokens(stream({"type": "message_delta", "usage": usage})), [])
        self.assertEqual(tokens({"type": "system", "subtype": "thinking_tokens", "estimated_tokens": 50, "estimated_tokens_delta": 20}), [("think_tokens", 20)])
        self.assertEqual(tokens({"type": "system", "subtype": "thinking_tokens"}), [])

    def test_codex_member(self):
        self.coteam("hire", "bob", "--role", "Codex coder", "--repo", str(self.repo), "--cli", "codex")
        self.coteam("hire", "eve", "--role", "x", "--cli", "gpt", ok=False)
        self.assertIn("codex", self.coteam("ls").stdout)
        self.coteam("say", "bob", "hello")
        self.wait_idle("bob")
        self.assertEqual(len(self.calls_list()), 1)
        self.coteam("say", "bob", "again")
        self.wait_for(lambda: any(e["text"] == "codex: again" for e in self.log("bob")), "turn 2")
        self.wait_idle("bob")  # the usage row comes after the answer
        # codex context use: size and window both come from the rollout file
        mod = load_coteam("coteam_mod")
        mod.core.ROOT, mod.core.HOME = self.root, self.home
        mod.core.CODEX_DIR = self.tmp / "codex"
        self.assertEqual(mod.context_use({"cli": "codex", "session_id": "thread-1"}), {"tokens": 2500, "window": 10000, "limit": 10000})
        c1, c2 = self.calls_list()
        self.assertEqual(c1["argv"][:2], ["exec", "-"])
        self.assertEqual(c2["argv"][:4], ["exec", "resume", "thread-1", "-"])
        self.assertEqual(json.loads((self.home / "roster.json").read_text())["bob"]["session_id"], "thread-1")
        rows = [json.loads(x) for x in (self.home / "usage.jsonl").read_text().splitlines() if '"bob"' in x]
        self.assertEqual([r["tokens_cached"] for r in rows], [1500, 3000])  # running totals, like tokens_in
        self.assertEqual({r["model"] for r in rows}, {"codex-default"})  # the model the turn's rollout shows, never null
        self.assertFalse(any(r.get("model_guess") for r in rows))
        self.assertEqual(Path(c1["cwd"]).resolve(), (self.home / "worktrees" / "bob").resolve())
        self.assertIn("--dangerously-bypass-approvals-and-sandbox", c1["argv"])  # sandbox setting off: members can commit
        self.assertNotIn("-c", [a for a in c1["argv"] if "sandbox" in a or "permissions" in a])
        # instructions go into the first message, and again only when they change
        self.assertIn("<coteam-instructions>", c1["prompt"])
        self.assertIn("Codex coder", c1["prompt"])
        self.assertNotIn("can't commit", c1["prompt"])
        self.assertNotIn("You run in a sandbox", c1["prompt"])
        self.assertEqual(c2["prompt"], "again")
        (self.home / "shared.md").write_text("New shared fact.")
        self.coteam("say", "bob", "third")
        self.wait_for(lambda: len(self.calls_list()) == 3, "turn 3")
        self.assertIn("New shared fact.", self.calls_list()[2]["prompt"])
        self.wait_idle("bob")  # the call is recorded before the turn logs its steps
        self.assertEqual([e["text"] for e in self.log("bob") if e["kind"] == "tool"],
                         ["shell: ls"] * sum("exec" in c["argv"][:1] for c in self.calls_list()))  # once a turn, not again at its end

        # a sandboxed `coteam say` waits for the turn to end, then lead runs and bob gets the reply
        self.coteam("say", "bob", "PING")
        self.wait_for(lambda: len(self.calls_list()) == 6, "bob's turn, lead's turn, bob's reply turn")
        bob, lead, reply = self.calls_list()[3:]
        self.assertEqual((lead["member"], lead["prompt"]), ("lead", "[from bob]\nping"))
        self.assertEqual((reply["member"], reply["prompt"]), ("bob", "[reply from lead]\necho: [from bob]\nping"))

    def test_switch_cli(self):
        (self.root / "config.json").write_text(json.dumps({"claude": {"model": "sonnet"}, "codex": {"effort": "high"}}))
        self.coteam("hire", "bob", "--role", "x", "--model", "opus", "--effort", "max", "--groups", "backend")
        one = lambda: json.loads((self.home / "roster.json").read_text())["bob"]  # noqa: E731
        self.coteam("say", "bob", "one")
        self.wait_for(lambda: len(self.calls_list()) == 1 and one().get("last_model"), "claude turn")
        self.wait_idle("bob")
        old = one()
        commands = self.home / "logs" / "bob.commands.json"
        self.assertTrue(commands.exists())

        mod, _ = self.in_process()
        with mod.locked("bob.run"):
            self.assertIn("bob is working", self.coteam("cli", "bob", "codex", ok=False).stderr)
        self.assertEqual(one(), old)

        self.assertIn("new session", self.coteam("cli", "bob", "codex").stdout)
        new = one()
        self.assertEqual({k: new[k] for k in ("cli", "model", "effort", "last_model", "session_id", "started")},
                         {"cli": "codex", "model": None, "effort": "high", "last_model": "", "session_id": None, "started": False})
        self.assertNotIn("window", new)
        for k in ("workdir", "branch", "groups", "hue", "hired_at", "state"):
            self.assertEqual(new[k], old[k], k)
        self.assertFalse(commands.exists())
        self.assertIn("cli set to codex by you; starts a new session", [e["text"] for e in self.log("bob")])
        self.coteam("say", "bob", "two")
        self.wait_for(lambda: one().get("context_hash") and one()["session_id"], "codex turn")
        call = self.calls_list()[-1]
        self.assertNotIn("resume", call["argv"])
        self.assertIn("<coteam-instructions>", call["prompt"])
        self.wait_idle("bob")

        self.background_api()
        # the page's confirmation names the session it was for: another one (a rehire, a first turn since) is refused
        before = (self.home / "roster.json").read_text()
        for session in ("not-this-one", ""):
            self.assertEqual(self.post("/api/cli", {"name": "bob", "cli": "claude", "session": session}),
                             (400, {"error": "bob has a new session since you confirmed; nothing was switched"}))
        self.assertEqual((self.home / "roster.json").read_text(), before)
        request = {"name": "bob", "cli": "claude", "session": mod.session_token(one())}
        self.wait_for(lambda: self.post("/api/cli", request)[0] == 200, "switch back")
        back = one()
        self.assertEqual((back["cli"], back["model"], back["effort"], back["started"]), ("claude", "sonnet", None, False))
        self.assertNotIn(back["session_id"], (None, old["session_id"]))
        self.assertNotIn("context_hash", back)
        self.coteam("say", "bob", "three")
        self.wait_for(lambda: len(self.calls_list()) == 3, "claude again")
        argv = self.calls_list()[-1]["argv"]
        self.assertEqual(argv[argv.index("--session-id") + 1], back["session_id"])

    def test_switch_cli_of_an_unstarted_codex_member(self):  # no session id to tell two hires apart
        hire = lambda: self.coteam("hire", "bob", "--role", "x", "--cli", "codex")  # noqa: E731
        bob = lambda: json.loads((self.home / "roster.json").read_text())["bob"]  # noqa: E731
        hire()
        mod, _ = self.in_process()
        confirmed = mod.session_token(bob())
        self.coteam("fire", "bob")
        hire()
        with self.assertRaisesRegex(mod.Err, "new session"):
            mod.set_cli("bob", "claude", confirmed)
        self.assertEqual(bob()["cli"], "codex")
        now = bob()
        self.assertNotEqual(mod.session_token({**now, "session_id": "thread-1"}), mod.session_token(now))  # its first turn
        old = {"session_id": None, "hired_at": "2026-01-01T00:00:00"}  # hired before "gen"
        self.assertNotEqual(mod.session_token(old), mod.session_token({**old, "hired_at": "2026-01-02T00:00:00"}))
        mod.set_cli("bob", "claude", mod.session_token(now))
        self.assertEqual(bob()["cli"], "claude")
        self.assertNotIn(bob()["session_id"], mod.session_token(bob()))

    def test_switch_cli_refused(self):
        self.env["COTEAM_CODEX"] = str(self.root / "no-codex")  # turned on but not installed
        conf = self.root / "config.json"
        self.coteam("hire", "bob", "--role", "x")
        self.coteam("hire", "eve", "--role", "x")
        self.coteam("fire", "eve")
        before = (self.home / "roster.json").read_text()
        self.background_api()
        for on, name, cli, err in ((True, "bob", "claude", "bob already runs on claude"), (True, "bob", "gemini", "cli must be one of"),
                                   (True, "bob", "codex", "codex CLI not found"), (False, "bob", "codex", "codex is turned off"),
                                   (True, "eve", "claude", "no active member"), (True, "nobody", "claude", "no active member")):
            conf.write_text(json.dumps({"codex": {"on": on}}))
            self.assertIn(err, self.coteam("cli", name, cli, ok=False).stderr)
            status, body = self.post("/api/cli", {"name": name, "cli": cli})
            self.assertEqual(status, 400)
            self.assertIn(err, body["error"])
        self.assertEqual(self.post("/api/cli", {"name": "bob"})[1]["error"], "no cli given")
        self.assertEqual((self.home / "roster.json").read_text(), before)

    def test_switch_cli_is_done_once_saved(self):
        self.coteam("hire", "bob", "--role", "x")
        run = self.root / "teams" / ".run-main"
        run.mkdir(exist_ok=True)
        for f in ("drain", "pid"):  # left by an old turn: shutdown would take our run lock for their drainer and TERM that pid
            (run / f"bob.{f}").write_text("999999")
        (self.home / "logs" / "bob.commands.json").mkdir()
        (self.home / "logs" / "bob.jsonl").unlink()
        (self.home / "logs" / "bob.jsonl").mkdir()
        self.coteam("cli", "bob", "codex")
        self.assertEqual(json.loads((self.home / "roster.json").read_text())["bob"]["cli"], "codex")
        self.assertEqual([f for f in ("drain", "pid") if (run / f"bob.{f}").exists()], [])

    def test_switch_cli_leaves_a_parked_queue(self):
        self.coteam("hire", "bob", "--role", "x")
        self.coteam("say", "bob", "parked", CODEX_SANDBOX="1")
        self.coteam("shutdown")
        self.coteam("cli", "bob", "codex")
        time.sleep(0.5)  # no drainer
        self.assertEqual(self.calls_list(), [])
        self.assertIn("parked", (self.home / "queue" / "bob.jsonl").read_text())

    def test_switch_cli_starts_what_was_sent_meanwhile(self):
        self.coteam("hire", "bob", "--role", "x")
        mod, _ = self.in_process()
        # a message sent while the switch holds the run lock: its drainer may give up
        send = lambda n: self.coteam("say", n, "meanwhile", CODEX_SANDBOX="1")  # noqa: E731
        with unittest.mock.patch.object(sys.modules["coteam_lib.roster"], "drop_run_files", send), \
             unittest.mock.patch.object(sys.modules["coteam_lib.messages"], "kick") as kick:
            mod.set_cli("bob", "codex")
        kick.assert_called_once_with("bob")

    def test_effort(self):
        self.coteam("hire", "bob", "--role", "x", "--effort", "low")
        self.coteam("hire", "harry", "--role", "x", "--cli", "codex", "--effort", "high")
        self.coteam("hire", "eve", "--role", "x", "--effort", "huge", ok=False)
        self.coteam("hire", "dot", "--role", "x", "--effort", "default")  # the same word `coteam effort` takes
        self.assertIsNone(json.loads((self.home / "roster.json").read_text())["dot"]["effort"])
        self.coteam("hire", "ned", "--role", "x")
        roster = lambda: json.loads((self.home / "roster.json").read_text())  # noqa: E731
        self.assertEqual((roster()["bob"]["effort"], roster()["harry"]["effort"], roster()["ned"]["effort"]), ("low", "high", None))
        for who in ("bob", "harry", "ned"):
            self.coteam("say", who, "one")
        self.wait_for(lambda: len(self.calls_list()) == 3, "three turns")
        by = {c["member"]: c["argv"] for c in self.calls_list()}
        self.assertEqual(by["bob"][by["bob"].index("--effort") + 1], "low")
        self.assertIn("model_reasoning_effort=high", by["harry"])
        self.assertEqual(by["harry"][by["harry"].index("model_reasoning_effort=high") - 1], "-c")
        self.assertNotIn("--effort", by["ned"])
        # change it: applies from the next turn; "default" clears it; levels are checked per member
        self.coteam("effort", "bob", "max")
        self.coteam("effort", "bob", "minimal", ok=False)
        self.coteam("effort", "nobody", "low", ok=False)
        self.assertEqual(roster()["bob"]["effort"], "max")
        self.coteam("say", "bob", "two")
        self.wait_for(lambda: len(self.calls_list()) == 4, "bob's turn on max")
        argv = self.calls_list()[3]["argv"]
        self.assertEqual(argv[argv.index("--effort") + 1], "max")
        self.coteam("effort", "harry", "default")
        self.assertIsNone(roster()["harry"]["effort"])
        self.coteam("say", "harry", "two")
        self.wait_for(lambda: len(self.calls_list()) == 5, "harry's turn on the default")
        self.assertFalse([a for a in self.calls_list()[4]["argv"] if str(a).startswith("model_reasoning_effort")])
        self.assertIn("effort set to max", (self.home / "logs" / "bob.jsonl").read_text())

    def test_prompt_reaches_the_cli_as_utf8_whatever_the_locale(self):
        # macOS encodes argv as UTF-8 whatever the locale; Linux uses the locale's charset, where a ✓ can't go at all
        if sys.platform != "darwin" or not has_locale("en_US.ISO8859-1"):
            self.skipTest("needs macOS with the en_US.ISO8859-1 locale: elsewhere argv takes the locale's charset")
        latin1 = {"LC_ALL": "en_US.ISO8859-1", "PYTHONUTF8": "0", "PYTHONCOERCECLOCALE": "0"}  # the drainer inherits it
        self.coteam("hire", "bob", "--role", "caf\u00e9 \u2713")
        self.coteam("say", "bob", "caf\u00e9 \u2713", **latin1)
        self.wait_for(lambda: self.calls_list(), "bob's turn")
        call = self.calls_list()[0]
        self.assertEqual(call["prompt"], "caf\u00e9 \u2713")
        self.assertIn("Your role:\ncaf\u00e9 \u2713\n", call["argv"][call["argv"].index("--append-system-prompt") + 1])
        self.wait_idle("bob")

    def test_argv_keeps_the_fs_encoding(self):
        # stands in for a non-UTF-8 path on Linux (APFS refuses such names): a str that isn't valid UTF-8 still launches
        r = json.loads((self.home / "roster.json").read_text())
        r["lead"]["model"] = "m\udcff"
        (self.home / "roster.json").write_text(json.dumps(r))
        self.coteam("say", "lead", "hi")
        self.wait_for(lambda: self.calls_list(), "the turn")
        self.wait_idle("lead")
        argv = self.calls_list()[-1]["argv"]
        self.assertEqual(argv[argv.index("--model") + 1], "m\udcff")

    def test_models(self):
        self.coteam("hire", "bob", "--role", "x", "--model", "sonnet")
        self.coteam("hire", "harry", "--role", "x", "--cli", "codex", "--model", "gpt-5-codex")
        self.coteam("hire", "eve", "--role", "x", "--model", "so net", ok=False)
        self.assertIn("claude:sonnet", self.coteam("ls").stdout)
        self.coteam("say", "bob", "one")
        self.coteam("say", "harry", "one")
        self.wait_for(lambda: len(self.calls_list()) == 2, "both turns")
        self.coteam("say", "bob", "two")
        self.wait_for(lambda: len(self.calls_list()) == 3, "bob's second turn")
        by = {}
        for c in self.calls_list():
            by.setdefault(c["member"], []).append(c["argv"])
        for argv in by["bob"]:  # on the first turn and on every resume
            self.assertEqual(argv[argv.index("--model") + 1], "sonnet")
        self.assertEqual(by["harry"][0][by["harry"][0].index("-m") + 1], "gpt-5-codex")
        self.assertNotIn("--model", by.get("lead", [[]])[0])

        # change the model of an existing member: it applies from the next turn, "default" removes it
        self.coteam("model", "bob", "opus")
        self.assertIn("claude:opus", self.coteam("ls").stdout)
        self.coteam("model", "bob", "bad model", ok=False)
        self.coteam("say", "bob", "three")
        self.wait_for(lambda: len(self.calls_list()) == 4, "bob's turn on opus")
        argv = self.calls_list()[3]["argv"]
        self.assertEqual((argv[argv.index("--model") + 1], argv[argv.index("--resume") + 1]),
                         ("opus", json.loads((self.home / "roster.json").read_text())["bob"]["session_id"]))
        self.coteam("model", "harry", "default")
        self.coteam("say", "harry", "two")
        self.wait_for(lambda: len(self.calls_list()) == 5, "harry's turn on the default")
        self.assertNotIn("-m", self.calls_list()[4]["argv"])
        self.assertIn("model set to opus", (self.home / "logs" / "bob.jsonl").read_text())

        # spend: claude turns cost $0.25 and 1060 tokens each, codex turns 2030 tokens and no cost
        self.wait_idle("harry")
        self.coteam("fire", "harry")  # fired members still count in the team total
        out = self.coteam("usage").stdout
        self.assertRegex(out, r"claude-opus-5-5 +bob +60 \(\+1,000 cached\)")
        self.assertRegex(out, r"claude-sonnet-5-5 +bob +120 \(\+2,000 cached\)")
        self.assertRegex(out, r"gpt-5-codex +harry +530 \(\+1,500 cached\)")
        self.assertRegex(out, r"TOTAL +1,240 \(\+6,000 cached\)")
        self.assertIn("all time: 1,240 new tokens (+6,000 cached), 5 turns", out)

        # members without a chosen model show the one their last turn ran on
        self.coteam("hire", "kim", "--role", "x")
        self.coteam("hire", "cody", "--role", "x", "--cli", "codex")
        self.assertRegex(self.coteam("ls").stdout, r"kim +kim +claude:default +idle")  # no turn, no config
        (self.tmp / "claude").mkdir(exist_ok=True)
        (self.tmp / "claude" / "settings.json").write_text(json.dumps({"model": "opus"}))
        (self.tmp / "codex").mkdir(exist_ok=True)
        (self.tmp / "codex" / "config.toml").write_text('model = "gpt-x"\n[profiles.fast]\nmodel = "gpt-y"\n')
        self.assertRegex(self.coteam("ls").stdout, r"kim +kim +claude:opus +idle")  # the CLI's configured default
        self.assertRegex(self.coteam("ls").stdout, r"cody +cody +codex:gpt-x +idle")
        self.coteam("say", "kim", "hi")
        self.coteam("say", "cody", "hi")
        self.wait_idle("kim")
        self.wait_idle("cody")
        out = self.coteam("ls").stdout  # the models seen in session files
        self.assertIn("claude:claude-default", out)
        self.assertIn("codex:codex-default", out)


    def test_subagent_text_is_not_the_members(self):
        self.coteam("hire", "rita", "--role", "x", "--repo", str(self.repo))
        self.coteam("say", "rita", "NESTED", COTEAM_MEMBER="lead", FAKE_WRITE="sub.txt")  # written by the "subagent"
        self.wait_for(lambda: self.rita_replies() and not (self.root / "teams" / ".run-main" / "rita.pid").exists(), "the reply")
        self.assertIn("sub.txt", (self.root / "teams" / ".run-main" / "files.json").read_text())  # its file is the member's work
        self.assertEqual(self.rita_replies(), ["echo: [from lead]\nNESTED"])
        self.assertFalse(any("subagent says hi" in e["text"] for e in self.log("rita")))

    def test_model_changed_during_a_turn_keeps_no_old_last_model(self):
        gate = self.bg_turn(model="haiku")  # rita has answered; the turn runs until the gate opens
        self.coteam("model", "rita", "default")
        mine = lambda: json.loads((self.home / "roster.json").read_text())["rita"]
        gate.write_text("")
        self.wait_idle("rita")
        self.assertEqual(mine()["last_model"], "")  # the old model's, so the page would show it as the default
        self.coteam("say", "rita", "again")  # an undisturbed turn still records what it ran on
        self.wait_for(lambda: mine()["last_model"] == "claude-default", "the next turn's model")

    def test_subagents_counted_while_running(self):
        self.env["FAKE_BG_TYPE"] = "local_agent"  # one background subagent, plus a foreground one the CLI doesn't list
        gate = self.bg_turn()
        background = self.background_api()
        self.wait_for(lambda: len(background()) == 2, "both subagents")
        self.assertEqual([t["agent"] for t in background()], [True, True])
        self.assertFalse(any("id" in t for t in background()))  # subagents run inside the CLI: no Stop of their own
        self.assertEqual(self.api_member()["subagents"], 2)
        # each row shows its subagent's latest tool call: the background one's through task_started's tool_use_id
        self.wait_for(lambda: [t.get("step") for t in background()] == ["Bash: npm test", "Read: app.js"], "the subagents' steps")
        gate.write_text("")
        self.wait_for(lambda: not (self.root / "teams" / ".run-main" / "rita.pid").exists(), "exit")
        self.assertEqual(background(), [])

    def test_plan_events(self):
        sys.path.insert(0, str(ROOT))
        from coteam_lib.clis import claude_events, codex_events
        plans = lambda ev: [v for k, v in ev if k == "plan"]  # noqa: E731
        todos = [{"content": "a", "status": "completed", "activeForm": "A-ing"}, {"content": "b", "status": "in_progress", "activeForm": "B-ing"},
                 {"content": "c", "status": "nope"}, {"content": 3, "status": "pending"}, "junk"]
        call = {"type": "assistant", "message": {"content": [{"type": "tool_use", "name": "TodoWrite", "input": {"todos": todos}}]}}
        self.assertEqual(plans(claude_events(call)), [[{"text": "a", "status": "completed"}, {"text": "B-ing", "status": "in_progress"},
                                                       {"text": "c", "status": "pending"}]])
        self.assertEqual(plans(claude_events({**call, "parent_tool_use_id": "t1"})), [])  # a subagent's list isn't the member's
        long = [{"content": "x" * 999, "status": "pending"}] * 150
        call["message"]["content"][0]["input"] = {"todos": long}
        self.assertEqual([len(plans(claude_events(call))[0]), len(plans(claude_events(call))[0][0]["text"])], [100, 200])
        item = {"type": "todo_list", "items": [{"text": "a", "completed": True}, {"text": "b", "completed": False}]}
        want = [[{"text": "a", "status": "completed"}, {"text": "b", "status": "pending"}]]
        for t in ("item.started", "item.updated", "item.completed"):
            self.assertEqual(plans(codex_events({"type": t, "item": item})), want)
        self.assertEqual([k for k, _ in codex_events({"type": "item.updated", "item": item})], ["plan"])  # no log line until it ends
        for items in (True, 3, "ab", {"a": 1}, None):  # not a list: no plan, and no failed turn
            for t in ("item.started", "item.updated", "item.completed"):
                self.assertEqual(plans(codex_events({"type": t, "item": {"type": "todo_list", "items": items}})), [])

    def test_a_shared_task_list_keeps_the_task_tools(self):
        self.env.pop("CLAUDE_CODE_ENABLE_TODO_TOOLS", None)
        self.env.pop("CLAUDE_CODE_ENABLE_TASKS", None)
        self.env.pop("CLAUDE_CODE_TASK_LIST_ID", None)
        self.env["FAKE_GATE"] = str(self.tmp / "gate")
        (self.tmp / "gate").write_text("")
        self.coteam("hire", "rita", "--role", "x", "--repo", str(self.repo))

        def todo_writes(text, **env):  # the fake CLI writes a todo list only when asked for TodoWrite, like the real one
            self.coteam("say", "rita", text, COTEAM_MEMBER="lead", **env)
            self.wait_for(lambda: any(e["kind"] == "msg" and e["text"].startswith("echo:") and text in e["text"] for e in self.log("rita")), text)
            self.wait_idle("rita")
            return sum(e["kind"] == "tool" and e["text"].startswith("TodoWrite") for e in self.log("rita"))

        self.assertEqual(todo_writes("TODOS one"), 1)
        self.assertEqual(todo_writes("TODOS two", CLAUDE_CODE_TASK_LIST_ID="shared"), 1)
        settings = Path(self.env["CLAUDE_CONFIG_DIR"]) / "settings.json"
        settings.parent.mkdir(parents=True, exist_ok=True)
        settings.write_text('{"env": {"CLAUDE_CODE_TASK_LIST_ID": "shared"}}')
        self.assertEqual(todo_writes("TODOS three"), 1)

    def test_codex_command_is_a_step_from_its_start(self):
        sys.path.insert(0, str(ROOT))
        from coteam_lib.clis import codex_events
        item = {"type": "command_execution", "command": "npm test", "exit_code": None, "status": "in_progress"}
        self.assertEqual(list(codex_events({"type": "item.started", "item": item})), [("tool", "shell: npm test")])
        done = {**item, "exit_code": 0, "status": "completed"}
        self.assertEqual(list(codex_events({"type": "item.completed", "item": done})), [("ran", "shell: npm test")])
        self.assertEqual(list(codex_events({"type": "item.started", "item": {"type": "file_change", "changes": []}})), [])

    def test_a_notebook_step_is_its_file_name_without_the_cell_source(self):
        sys.path.insert(0, str(ROOT))
        from coteam_lib.clis import claude_events
        from coteam_lib.views import last_step
        call = {"type": "tool_use", "name": "NotebookEdit", "input": {"notebook_path": "/w t/nb/a.ipynb", "new_source": "SECRET = 1"}}
        text = dict(claude_events({"type": "assistant", "message": {"content": [call]}}))["tool"]
        self.assertEqual(last_step("rita", [{"kind": "tool", "from": "rita", "text": text}]), "NotebookEdit: a.ipynb")

    def test_subagent_step_events(self):
        load_coteam("coteam_mod_se")
        ev = lambda e: list(sys.modules["coteam_lib.clis"].claude_events(e))  # noqa: E731
        self.assertEqual(ev({"type": "system", "subtype": "task_started", "task_id": "a1", "tool_use_id": "tu1", "task_type": "local_agent"}), [("task_tool", ("a1", "tu1"))])
        e = {"type": "assistant", "parent_tool_use_id": "tu1", "message": {"content": [{"type": "text", "text": "hm"},
             {"type": "tool_use", "id": "x", "name": "Read", "input": {"file_path": "/a/" + "b" * 300}}, {"type": "tool_use", "id": "y", "name": "Bash", "input": {"command": "npm test"}}]}}
        got = ev(e)
        self.assertEqual(got[0], ("agent_step", ("tu1", ("Read: /a/" + "b" * 300)[:200])))  # truncated
        self.assertEqual(got[1:], [("bash_cmd", ("y", "npm test")), ("agent_step", ("tu1", "Bash: npm test"))])  # and nothing as the member's own tool
        self.assertEqual(ev({"type": "assistant", "message": {"content": [{"type": "tool_use", "id": "z", "name": "Grep", "input": {"pattern": "x"}}]}})[:1], [("started", None)])  # the member's own: no step

    def test_codex_row_records_the_model_the_turn_ran_on(self):
        # a profile or project override: the config default says sol, the turn ran on astra; the next turn runs on sol again
        (self.tmp / "codex").mkdir()
        (self.tmp / "codex" / "config.toml").write_text('model = "gpt-6.1-sol"\n')
        self.coteam("hire", "bob", "--role", "x", "--cli", "codex")
        for n, model in enumerate(["gpt-6-astra", "gpt-6.1-sol"], 1):
            self.coteam("say", "bob", f"turn {n}", FAKE_CODEX_MODEL=model)
            self.wait_for(lambda: (self.home / "usage.jsonl").exists() and len([x for x in (self.home / "usage.jsonl").read_text().splitlines() if '"bob"' in x]) == n, f"turn {n}")
            self.wait_idle("bob")  # or its drainer, with this FAKE_CODEX_MODEL, takes the next message too
        rows = [json.loads(x) for x in (self.home / "usage.jsonl").read_text().splitlines() if '"bob"' in x]
        self.assertEqual([r["model"] for r in rows], ["gpt-6-astra", "gpt-6.1-sol"])  # not the previous turn's or the default
        self.assertFalse(any(r.get("model_guess") for r in rows))

    def test_codex_row_without_a_known_model_takes_the_last_one(self):
        mod, turns = self.in_process()
        ns = types.SimpleNamespace(m={"model": None, "last_model": "gpt-6-astra", "session_id": "s"}, cli="codex", name="bob", usages=0, window=None)
        with unittest.mock.patch.object(turns, "transcript_model", lambda m: ""):  # no rollout says what ran
            turns.Turn.on_usage(ns, {"cost_usd": None, "tokens_in": 10, "tokens_cached": 0, "tokens_out": 1})
        row = json.loads((self.home / "usage.jsonl").read_text().splitlines()[-1])
        self.assertEqual((row["model"], "model_guess" in row), ("gpt-6-astra", False))

    def test_mcp_setting(self):
        def last(text):
            n = len(self.calls_list())
            self.coteam("say", "ann", text)
            self.wait_for(lambda: len(self.calls_list()) == n + 1, "ann's turn")
            argv = self.calls_list()[-1]["argv"]
            return json.loads(argv[argv.index("--settings") + 1]) if "--settings" in argv else None
        self.coteam("hire", "ann", "--role", "x")
        self.assertIn("mcp: -", self.coteam("settings").stdout)
        self.assertIsNone(last("one"))  # no choice: every server, nothing new on the command line
        # servers the user's settings know: an allowlist alone wouldn't hold (Claude merges them), so the unchosen are denied
        (self.tmp / "claude").mkdir(exist_ok=True)
        (self.tmp / "claude" / ".claude.json").write_text(json.dumps({"mcpServers": {"chat": {}, "design": {}, " pad": {}},
                                                                      "claudeAiMcpEverConnected": ["claude.ai Docs"]}))
        self.coteam("settings", "--mcp", "acme-errtrack, chat\nacme-errtrack")
        self.assertIn("mcp: acme-errtrack, chat", self.coteam("settings").stdout)
        self.assertEqual(last("two"), {"allowedMcpServers": [{"serverName": "acme-errtrack"}, {"serverName": "chat"}],
                                       "deniedMcpServers": [{"serverName": "design"}, {"serverName": "claude.ai Docs"}],
                                       "disableClaudeAiConnectors": True})
        self.assertNotIn("--strict-mcp-config", self.calls_list()[-1]["argv"])
        self.coteam("settings", "--mcp", "none")  # no MCP config loads at all, connectors off: nothing to deny
        self.assertEqual(last("three"), {"allowedMcpServers": [], "disableClaudeAiConnectors": True})
        self.assertIn("--strict-mcp-config", self.calls_list()[-1]["argv"])
        self.coteam("settings", "--sandbox", "on")  # one --settings carries both
        cfg = last("four")
        self.assertEqual((cfg["allowedMcpServers"], cfg["disableClaudeAiConnectors"], cfg["sandbox"]["enabled"]), ([], True, True))
        self.coteam("settings", "--sandbox", "off", "--mcp", "")
        self.assertIsNone(last("five"))
        self.assertNotIn("--strict-mcp-config", self.calls_list()[-1]["argv"])
        # only what Claude takes as a serverName: no spaces, dots or connector names
        for bad in ("a;rm -rf", "x\x01", "y" * 101, "my server", "a.b", "claude.ai Docs"):
            self.assertIn("MCP server name", self.coteam("settings", "--mcp", bad, ok=False).stderr)
        self.assertIn("no MCP server names", self.coteam("settings", "--mcp", ",", ok=False).stderr)
        self.coteam("settings", "--mcp", "Zep_lin-2")
        self.background_api()
        for bad in (False, None, 0, [], ",", " \n, "):  # nothing that isn't a list of names lifts the restriction
            code, res = self.post("/api/settings", {"mcp": bad})
            self.assertEqual(code, 400, bad)
            self.assertIn("mcp", res["error"].lower())
        self.assertEqual(self.get_json("/api/settings?team=main")["mcp"], "Zep_lin-2")
        self.assertEqual(self.post("/api/settings", {"mcp": "design"})[0], 200)
        self.assertEqual(self.get_json("/api/settings?team=main")["mcp"], "design")

    def test_mcp_config_files_and_managed(self):
        mod, _ = self.in_process()
        clis = sys.modules["coteam_lib.clis"]
        self.coteam("hire", "ann", "--role", "x")
        cfg = self.tmp / "claude"
        cfg.mkdir(exist_ok=True)
        patch = unittest.mock.patch.dict(os.environ, {"CLAUDE_CONFIG_DIR": str(cfg)})
        patch.start()
        self.addCleanup(patch.stop)

        def cmd():
            argv = clis.claude_cmd("ann", mod.roster()["ann"], "hi")[0]
            return argv, json.loads(argv[argv.index("--settings") + 1])

        def errors():
            return [e["text"] for e in map(json.loads, (self.home / "logs" / "ann.jsonl").read_text().splitlines()) if e.get("kind") == "error"]
        # the CLI's own file is read whole, however big: cutting it short would drop names from the denylist
        (cfg / ".claude.json").write_text(json.dumps({"pad": "x" * (clis.MCP_FILE_MAX + 10), "mcpServers": {"big": {}, "keep": {}}}))
        mod.apply_settings({"mcp": "keep"})
        argv, extra = cmd()
        self.assertEqual(extra["deniedMcpServers"], [{"serverName": "big"}])
        self.assertNotIn("--strict-mcp-config", argv)
        self.assertEqual(errors(), [])
        # an unreadable one (bad JSON, too deep) is logged: the choice may not hold
        for text in ("{nope", "[" * 100000 + "]" * 100000):
            (cfg / ".claude.json").write_text(text)
            self.assertEqual(cmd()[1]["deniedMcpServers"], [])
            self.assertIn(f"can't read {cfg / '.claude.json'}", errors()[-1])
        n = len(errors())
        # "none" reads no config at all: --strict-mcp-config loads none
        mod.apply_settings({"mcp": "none"})
        argv, extra = cmd()
        self.assertIn("--strict-mcp-config", argv)
        self.assertEqual((extra, len(errors())), ({"allowedMcpServers": [], "disableClaudeAiConnectors": True}, n))
        # but with a managed-mcp.json Claude won't start strict: the allow and deny lists instead
        (cfg / ".claude.json").write_text(json.dumps({"mcpServers": {"big": {}}}))
        managed = self.tmp / "managed-mcp.json"
        managed.write_text("{}")
        with unittest.mock.patch.object(clis, "MANAGED_MCP", managed):
            argv, extra = cmd()
        self.assertNotIn("--strict-mcp-config", argv)
        self.assertEqual(extra["deniedMcpServers"], [{"serverName": "big"}])
        # a file a member can plant under ROOT is still capped
        (self.home / ".mcp.json").write_text(json.dumps({"pad": "x" * clis.MCP_FILE_MAX, "mcpServers": {"planted": {}}}))
        self.assertEqual(clis.mcp_known([], bad := []), [("big", "user")])
        self.assertEqual(bad, [str(self.home / ".mcp.json")])

    def test_mcp_listing_has_names_only(self):
        cfg = self.tmp / "claude"
        cfg.mkdir(exist_ok=True)
        (cfg / ".claude.json").write_text(json.dumps({
            "mcpServers": {"errtrack": {"command": "x", "env": {"TOKEN": "sekret1"}}},
            "projects": {str(self.home.resolve()): {"mcpServers": {"design": {"headers": {"Authorization": "sekret2"}}}},
                         str(self.home.resolve() / "worktrees" / "ann"): {"mcpServers": {"errtrack": {}, "wt": {}}},
                         str(self.home.resolve()) + "-other": {"mcpServers": {"nope": {}}}, "/elsewhere": {"mcpServers": {"nope": {}}}},
            "claudeAiMcpEverConnected": ["claude.ai Docs", "plain"]}))
        (cfg / "mcp-needs-auth-cache.json").write_text(json.dumps({"claude.ai Staging": {"token": "sekret3"}}))
        (self.repo / ".mcp.json").write_text(json.dumps({"mcpServers": {"proj": {"env": {"K": "sekret4"}}}}))
        (self.home / ".mcp.json").write_text("not json")  # a broken file lists nothing
        self.coteam("settings", "--repo", str(self.repo))
        self.coteam("hire", "ann", "--role", "x")
        (self.home / "worktrees" / "ann" / ".mcp.json").write_text(json.dumps({"mcpServers": {"mine": {}, "proj": {}}}))
        self.background_api()
        with urllib.request.urlopen(f"http://127.0.0.1:{self.api_port}/api/mcp?team=main") as r:
            raw = r.read().decode()
        self.assertNotIn("sekret", raw)
        # local wins over user for errtrack, as in the CLI; a member's own worktree .mcp.json counts
        self.assertEqual(json.loads(raw), [{"name": "design", "source": "local"}, {"name": "errtrack", "source": "local"},
                                           {"name": "wt", "source": "local"}, {"name": "proj", "source": "project"},
                                           {"name": "mine", "source": "project"},
                                           {"name": "claude.ai Docs", "source": "claude.ai"}, {"name": "claude.ai Staging", "source": "claude.ai"}])
        (cfg / ".claude.json").write_text("[]")
        self.assertEqual(self.get_json("/api/mcp?team=main"), [{"name": "proj", "source": "project"}, {"name": "mine", "source": "project"},
                                                               {"name": "claude.ai Staging", "source": "claude.ai"}])
        # a fifo (in the repo, or the CLI's own files) reads as nothing instead of hanging the server; a symlink in the team too
        (self.repo / ".mcp.json").unlink()
        os.mkfifo(self.repo / ".mcp.json")
        (cfg / ".claude.json").unlink()
        os.mkfifo(cfg / ".claude.json")
        (self.home / "worktrees" / "ann" / ".mcp.json").unlink()
        (self.home / "worktrees" / "ann" / ".mcp.json").symlink_to(self.repo / "x.json")
        (self.repo / "x.json").write_text(json.dumps({"mcpServers": {"linked": {}}}))
        self.assertEqual(self.get_json("/api/mcp?team=main"), [{"name": "claude.ai Staging", "source": "claude.ai"}])

    # ---------- agy (the plan is design/AGY.md; the fixtures are real runs)

    def fixture(self, name):
        return [json.loads(x) for x in (ROOT / "tests" / "fixtures" / name).read_text().splitlines()]

    def agy_on(self):
        (self.root / "config.json").write_text('{"agy": {"on": true}}')

    def test_agy_events_of_the_real_runs(self):
        mod = load_coteam("coteam_mod")

        def run(name):
            events = mod.agy_events()
            return [x for e in self.fixture(name) for x in events(e)]
        # the text is the deltas added up ("ok" + the last line's "\n"); an error_message step is no failure; the result's usage
        # is the conversation's running total, cache beside input
        conv = "11111111-2222-4333-8444-555555555555"
        self.assertEqual(run("agy-first.jsonl"), [
            ("started", conv), ("draft", None), ("draft", None), ("draft", "ok"), ("text", "ok\n"),
            ("usage", {"cost_usd": 0, "tokens_in": 12224, "tokens_cached": 0, "tokens_out": 23, "model": "gemini-4-hydrogen"}), ("done", "ok\n")])
        self.assertEqual(run("agy-resumed.jsonl"), [  # a model call with no text says nothing; tools are named as the steps name them
            ("started", conv), ("draft", None), ("tool", "write_file: /tmp/agy-sample/extra/a.txt"), ("file", "/tmp/agy-sample/extra/a.txt"),
            ("tool", "run_command: ls"), ("draft", None), ("draft", "done"), ("text", "done\n"),
            ("usage", {"cost_usd": 0, "tokens_in": 26969, "tokens_cached": 10438, "tokens_out": 189, "model": "gemini-4-hydrogen"}), ("done", "done\n")])
        events = mod.agy_events()  # a result that isn't SUCCESS is an error, after its usage
        got = list(events({"event": "result", "result": {"status": "ERROR", "error": {"message": "boom"}, "usage": {}}}))
        self.assertEqual([k for k, _ in got], ["usage", "error"])
        self.assertEqual(got[1][1], "agy ERROR: boom")
        self.assertEqual(got[0][1], {"cost_usd": 0})  # no counters: none are said, so the last known totals stay the baseline
        # the rows: a first turn, an error result without counters, then the resumed turn's total: its rise is counted, no more
        row = lambda **k: json.dumps({"member": "ann", "cli": "agy", "session": "c", "cost_usd": 0, **k}) + "\n"  # noqa: E731
        (self.home / "usage.jsonl").write_text(row(tokens_in=12224, tokens_out=23) + row() + row(tokens_in=26969, tokens_out=189))
        mod.core.ROOT, mod.core.HOME = self.root, self.home
        total = self.sums(mod)["ann"]
        self.assertEqual((total["tokens_in"], total["tokens_out"]), (26969, 189))

    def test_fake_agy_follows_the_real_runs(self):
        # the fake's lines have the keys of the fixtures' lines of the same kind (step type and state): it can't drift from them
        real = self.fixture("agy-first.jsonl") + self.fixture("agy-resumed.jsonl")
        key = lambda e: (e["event"], *((e["step_update"]["step_type"], e["step_update"]["state"]) if e["event"] == "step_update" else ()))  # noqa: E731
        inner = lambda e: e.get(e["event"], {})  # noqa: E731
        keys = {}
        for e in real:
            keys.setdefault(key(e), set()).update(inner(e))
            keys.setdefault((key(e), "usage"), set()).update(inner(e).get("usage", {}))
            keys.setdefault((key(e), "info"), set()).update(inner(e).get("tool_info", {}))
        out = subprocess.run([str(ROOT / "tests" / "fake_agy.py"), "-p", ""], env=self.env, capture_output=True, text=True,
                             input=json.dumps({"event": "user", "message": {"content": "ERRSTEP TWOTEXTS TOOLS"}}) + "\n").stdout
        lines = [json.loads(x) for x in out.splitlines()]
        self.assertEqual({key(e) for e in lines if e["event"] != "step_update"}, {("init",), ("result",)})
        for e in lines:
            self.assertLessEqual(set(inner(e)), keys[key(e)], key(e))  # nothing the real one doesn't have
            self.assertLessEqual(set(inner(e).get("usage", {})), keys.get((key(e), "usage")) or set(), key(e))
            self.assertLessEqual(set(inner(e).get("tool_info", {})), keys.get((key(e), "info")) or set(), key(e))
        self.assertEqual({key(e)[1:] for e in lines if e["event"] == "step_update"} - {k[1:] for k in keys}, set())  # no step kind the real runs lack
        real = json.loads((ROOT / "tests" / "fixtures" / "agy-usage.json").read_text())  # `agy usage --json` too
        got = json.loads(subprocess.run([str(ROOT / "tests" / "fake_agy.py"), "usage", "--json"], env=self.env, capture_output=True, text=True).stdout)
        self.assertEqual(set(got), set(real))
        self.assertEqual(set(got["command"]["data"]["groups"][0]["buckets"][0]), set(real["command"]["data"]["groups"][0]["buckets"][0]))

    def test_agy_model_is_the_family_and_its_effort(self):
        mod = load_coteam("coteam_mod")
        mod.core.AGY_DIR = self.tmp / "agy-dir"
        for m, want in (({"model": "gemini-helium", "effort": "low"}, "gemini-helium-low"), ({"model": "gemini-helium"}, "gemini-helium"),
                        ({"model": "gemini-4-hydrogen-high", "effort": "low"}, "gemini-4-hydrogen-high"),  # a full slug the human added
                        ({"effort": "low"}, None), ({}, None)):
            self.assertEqual(mod.agy_model(m), want, m)
        self.assertEqual(mod.default_model("agy"), "default")  # agy's own settings.json says what no model runs
        mod.core.AGY_DIR.mkdir()
        (mod.core.AGY_DIR / "settings.json").write_text(json.dumps({"model": "gemini-helium-low"}))
        self.assertEqual(mod.default_model("agy"), "gemini-helium-low")
        (mod.core.AGY_DIR / "settings.json").write_text("[1]")
        self.assertEqual(mod.default_model("agy"), "default")

    def test_agy_is_off_until_switched_on(self):
        res = self.coteam("hire", "ann", "--role", "x", "--cli", "agy", ok=False)  # the fake is installed, and still it's off
        self.assertIn("agy is turned off in the app settings", res.stderr)
        self.background_api()
        self.assertFalse(self.get_json("/api/config")["agy"]["on"])
        self.agy_on()
        self.coteam("hire", "ann", "--role", "x", "--cli", "agy")
        self.assertIn("agy", self.coteam("ls").stdout)
        self.assertEqual(self.get_json("/api/models")["cli"]["agy"]["default"], None)
        self.assertEqual([m["id"] for m in self.get_json("/api/models")["cli"]["agy"]["models"]], ["gemini-helium", "gemini-4-hydrogen"])
        self.assertEqual(self.get_json("/api/efforts")["agy"], ["low", "medium", "high", "xhigh"])
        self.env["COTEAM_AGY"] = str(self.root / "no-agy")  # on, but its binary is gone
        res = self.coteam("hire", "bob", "--role", "x", "--cli", "agy", ok=False)
        self.assertIn("agy CLI not found", res.stderr)

    def test_agy_member(self):
        self.agy_on()
        self.coteam("hire", "ann", "--role", "Gemini coder", "--cli", "agy", "--model", "gemini-helium", "--effort", "high")
        ann = lambda: json.loads((self.home / "roster.json").read_text())["ann"]  # noqa: E731
        self.assertEqual((ann()["session_id"], ann()["started"]), (None, False))
        self.coteam("say", "ann", "hello")
        self.wait_idle("ann")
        self.coteam("say", "ann", "again")
        self.wait_for(lambda: any(e["text"] == "agy: again\n" or e["text"] == "agy: again" for e in self.log("ann")), "turn 2")
        self.wait_idle("ann")
        c1, c2 = self.calls_list()
        conv = "00000000-0000-4000-8000-000000000001"
        self.assertEqual(c1["argv"], ["-p", "", "--no-server", "--input-format", "stream-json", "--output-format", "stream-json",
                                      "--disable-slash-commands", "--model", "gemini-helium-high", "--add-dir", str(self.home.resolve()), "--dangerously-skip-permissions"])
        self.assertEqual(c2["argv"][8:10], ["--conversation", conv])  # the id agy told in its first turn
        self.assertEqual(ann()["session_id"], conv)
        self.assertEqual(Path(c1["cwd"]).resolve(), self.home.resolve())  # no repo: the team folder
        # the prompt is one stream-json line; the instructions go in the first message, and again only when they change
        self.assertEqual(json.loads(c1["stdin"])["event"], "user")
        self.assertEqual(c1["stdin"].count("\n"), 1)
        self.assertIn("<coteam-instructions>", c1["prompt"])
        self.assertIn("Gemini coder", c1["prompt"])
        self.assertEqual(c2["prompt"].rsplit("\n", 1)[-1], "again")
        self.assertNotIn("<coteam-instructions>", c2["prompt"])
        (self.home / "shared.md").write_text("New shared fact.")
        self.coteam("say", "ann", "third")
        self.wait_for(lambda: len(self.calls_list()) == 3, "turn 3")
        self.assertIn("New shared fact.", self.calls_list()[2]["prompt"])
        self.wait_idle("ann")
        # tokens are the conversation's running totals: the rows hold the rises, and no dollars, so only the token cap counts agy
        rows = [json.loads(x) for x in (self.home / "usage.jsonl").read_text().splitlines() if '"ann"' in x]
        self.assertEqual([r["cli"] for r in rows], ["agy"] * 3)
        self.assertEqual([(r["tokens_in"], r["tokens_cached"], r["tokens_out"], r["cost_usd"]) for r in rows],
                         [(2000, 1500, 30, 0), (4000, 3000, 60, 0), (6000, 4500, 90, 0)])
        self.assertRegex(self.coteam("usage").stdout, r"gemini-helium +ann +6,090 \(\+4,500 cached\)")  # new tokens: input and output, the cache reads beside
        self.background_api()  # the Tokens card: the family that really ran (init's slug without its level), new tokens with the cache beside
        card = [t for t in self.get_api("/api/overview")["tokens"] if t["member"] == "ann"]
        self.assertEqual([(t["cli"], t["model"], t["new"][-1], t["cached"][-1]) for t in card], [("agy", "gemini-helium", 6090, 4500)])

    def test_agy_draft_is_cleared_by_an_error_step_and_by_stop_and_odd_output_is_skipped(self):
        mod = load_coteam("coteam_mod")
        events = mod.agy_events()
        step = lambda **k: {"event": "step_update", "step_update": {"step_index": 1, "state": "ACTIVE", **k}}  # noqa: E731
        got = [x for e in (step(step_type="agent_response", text_delta="half"), step(step_type="error_message"),
                           step(step_type="tool", tool_name="run_command", state="DONE", tool_info={"output": {"a": ["b"]}}),
                           step(step_type="tool", tool_name="run_command", state="DONE", tool_info={"output": ["x"]})) for x in events(e)]
        self.assertEqual(got, [("draft", None), ("draft", "half"), ("draft", None)])  # the half text is dropped; a non-text output raised nothing
        # Stop: the draft is gone at once, not after the quota check (here a slow one)
        self.agy_on()
        self.coteam("hire", "ann", "--role", "x", "--cli", "agy")
        self.background_api()
        with unittest.mock.patch.dict(self.env, {"FAKE_GATE": str(self.tmp / "never"), "FAKE_AGY_USAGE_SLEEP": "3"}):
            self.coteam("say", "ann", "STREAM go")
            self.wait_for(lambda: (self.get_api("/api/log/ann")["draft"] or {}).get("text"), "the draft")
            self.coteam("stop", "ann")
            t0 = time.monotonic()
            self.wait_for(lambda: self.get_api("/api/log/ann")["draft"] is None, "the draft gone")
            self.assertLess(time.monotonic() - t0, 2.5)  # before the 3 s check ends

    def test_agy_draft_files_and_blocked_hosts(self):
        self.agy_on()
        gate = self.tmp / "gate"
        self.coteam("hire", "ann", "--role", "x", "--cli", "agy")
        self.background_api()
        with unittest.mock.patch.dict(self.env, {"FAKE_GATE": str(gate)}):
            self.coteam("say", "ann", "STREAM TOOLS BLOCKED go")  # the answer's first characters, then a wait
            self.wait_for(lambda: (self.get_api("/api/log/ann")["draft"] or {}).get("text"), "the draft")
            self.assertEqual(self.get_api("/api/log/ann")["draft"]["text"], "agy")  # the first delta, shown as it is written
            gate.touch()
            self.wait_idle("ann")
        self.assertIsNone(self.get_api("/api/log/ann")["draft"])  # the full message replaced it
        self.assertEqual([e["text"] for e in self.log("ann") if e["from"] == "ann" and e["kind"] == "msg"], ["agy: STREAM TOOLS BLOCKED go\n"])
        self.assertEqual([e["text"] for e in self.log("ann") if e["kind"] == "block"], ["evil.example\nrun_command: curl evil.example"])  # once
        self.assertEqual([f["by"] for f in self.get_api("/api/files") if f["path"].endswith("agy-note.md")], ["ann"])  # write_file lands in Artifacts

    def test_the_shipped_models_file_is_valid_and_agy_matches_its_real_listing(self):
        mod = load_coteam("coteam_mod")
        shipped = json.loads((ROOT / "models.json").read_text())
        self.assertEqual(set(shipped), {"claude", "codex", "agy"})
        self.assertEqual(mod.shipped_models(), shipped)  # every entry passes the checks: none is dropped
        self.assertEqual([e["alias"] for e in shipped["claude"]], ["opus", "sonnet", "haiku", "fable"])
        # agy: the families and levels of the real `agy models` listing (tests/fixtures/agy-models.txt)
        fams = {}
        for line in (ROOT / "tests" / "fixtures" / "agy-models.txt").read_text().splitlines():
            slug, _, name = line.partition("\t")
            head, _, level = slug.rpartition("-")
            fams.setdefault(head, {"name": name.rpartition(" (")[0], "efforts": set()})["efforts"].add(level)
        self.assertEqual({e["id"]: (e["name"], set(e["efforts"])) for e in shipped["agy"]}, {k: (v["name"], v["efforts"]) for k, v in fams.items()})

    def test_models_come_from_one_file_and_the_humans_own_and_a_bad_file_offers_none(self):
        mod = load_coteam("coteam_mod")
        mod.core.ROOT, mod.core.HOME = self.root, self.home
        mod.core.APP = self.tmp / "app"
        mod.core.APP.mkdir()
        mod.core.CODEX_DIR, mod.core.CLAUDE_DIR = self.tmp / "codex", self.tmp / "claude"  # not the real ones
        ids = lambda cli: [m["alias"] or m["id"] for m in mod.models()["cli"][cli]["models"]]  # noqa: E731
        self.assertEqual((ids("claude"), ids("codex"), ids("agy")), ([], [], []))  # no file
        good = {"id": "gpt-q", "name": "GPT Q", "effort": "high", "efforts": ["low", "high"]}
        (mod.core.APP / "models.json").write_text(json.dumps({"claude": [{"id": "claude-opus-5-5", "alias": "opus", "name": "Opus"}, 5, {"id": "bad id"}, {"name": "x"}],
                                                              "codex": [good, {"id": "gpt-r", "efforts": ["ultra"]}, {"id": "gpt-s", "effort": "nope"}, {"id": "gpt-t", "name": 3}],
                                                              "agy": "x", "other": []}))
        self.assertEqual((ids("claude"), ids("codex"), ids("agy")), (["opus"], ["gpt-q"], []))  # a bad entry or list is skipped, not the file
        q = mod.models()["cli"]["codex"]["models"][0]
        self.assertEqual((q["name"], q["effort"], q["efforts"]), ("GPT Q", "high", ["low", "high"]))
        for raw in ("{nope", "[1]", '"x"', "", "[" * 100000, '{"codex": {"a": 1}}'):
            (mod.core.APP / "models.json").write_text(raw)
            self.assertEqual((ids("claude"), ids("codex"), ids("agy")), ([], [], []), raw[:12])  # never raises
        (mod.core.APP / "models.json").unlink()
        os.mkfifo(mod.core.APP / "models.json")  # a planted fifo is no file either (and doesn't hang)
        (self.root / "config.json").write_text(json.dumps({"models": {"codex": ["mine-1"], "agy": ["gemini-own"]}}))  # the human's own still offered
        self.assertEqual((ids("codex"), ids("agy")), (["mine-1"], ["gemini-own"]))
        (mod.core.APP / "models.json").unlink()
        (mod.core.APP / "models.json").mkdir()  # a folder: reads as none, and leaves no descriptor open
        before = len(os.listdir("/dev/fd"))
        for _ in range(5):
            self.assertEqual(ids("claude"), [])
        self.assertEqual(len(os.listdir("/dev/fd")), before)
        # without the file the four aliases still honour the env override, effort and all
        env = {"ANTHROPIC_DEFAULT_OPUS_MODEL": "claude-opus-4-6"}
        got = mod.claude_model("opus[1m]", env)
        self.assertEqual((got["id"], got["alias"], got["name"]), ("claude-opus-4-6[1m]", "opus[1m]", "Opus 4.6[1m]"))
        self.assertEqual(mod.claude_effort(got["id"], {}, env)["effort"], "high")
        self.assertEqual(mod.claude_model("mine", env)["alias"], None)

    def test_agy_turns_that_go_wrong_and_right(self):
        self.agy_on()
        self.coteam("hire", "ann", "--role", "x", "--cli", "agy")
        say = lambda text: (self.coteam("say", "ann", text), self.wait_idle("ann"))  # noqa: E731
        say("ERRSTEP TWOTEXTS TOOLS go")  # an error_message step, two messages, tools
        texts = [(e["kind"], e["text"]) for e in self.log("ann") if e["from"] == "ann"]
        self.assertEqual(texts[:4], [("msg", "working on it\n"), ("tool", f"write_file: {self.home.resolve() / 'agy-note.md'}"), ("tool", "run_command: ls"),
                                     ("msg", "agy: ERRSTEP TWOTEXTS TOOLS go\n")])
        self.assertEqual([e["outcome"] for e in self.log("ann") if e.get("outcome")], [])  # the error_message step failed nothing
        say("FAIL")  # the result says ERROR
        self.assertIn("agy ERROR: model unavailable", [e["text"] for e in self.log("ann") if e.get("outcome") == "failed"][-1])
        say("EXIT3")  # no result at all: a failed turn, the stderr is where its line goes
        last = [e for e in self.log("ann") if e.get("outcome") == "failed"][-1]
        self.assertIn("exit 3", last["text"])
        say("NOTEXT")  # tools only: the result's response is the answer
        self.assertEqual([e["text"] for e in self.log("ann") if e["kind"] == "result"][-1], "agy: NOTEXT")

    def agy_calls(self):  # the turns' calls (the quota check is `agy usage`, recorded apart)
        return self.calls_list()

    def usage_calls(self):
        f = Path(str(self.calls) + ".usage")
        return [json.loads(x) for x in f.read_text().splitlines()] if f.exists() else []

    def test_agy_usage_is_read_as_a_limits_window(self):
        mod = load_coteam("coteam_mod")
        mod.core.HOME = self.home
        script = self.tmp / "real-usage"  # the real sample, as `agy usage --json` printed it
        script.write_text(f"#!/bin/sh\ncat {ROOT / 'tests' / 'fixtures' / 'agy-usage.json'}\n")
        script.chmod(0o755)
        with unittest.mock.patch.dict(os.environ, COTEAM_AGY=str(script)):
            got = mod.agy_limits()
        self.assertEqual(list(got), ["gemini-weekly"])
        w = got["gemini-weekly"]
        self.assertEqual((w["label"], w["used"], w["resets"]), ("week", 2.0458, int(datetime(2026, 12, 26, 12, 42, tzinfo=timezone.utc).timestamp())))
        self.assertFalse(mod.agy_used_up(got))
        self.assertTrue(mod.agy_used_up({"a": {"used": 100.0}}))
        self.assertFalse(mod.agy_used_up({}))
        bucket = lambda **k: {"id": "w", "window": "weekly", "remaining_fraction": 0.5, "reset_time": "2026-12-26T12:42:00Z", **k}  # noqa: E731
        shape = lambda groups: json.dumps({"command": {"data": {"groups": groups}}})  # noqa: E731
        odd = ["nope", "[]", shape(None), shape([3]), shape([{"buckets": 7}]), shape([{"buckets": [5]}]), shape([{"buckets": [{"id": 1}]}]),
               shape([{"buckets": [bucket(remaining_fraction=2)]}]), shape([{"buckets": [bucket(remaining_fraction=-0.1)]}]),
               shape([{"buckets": [bucket(remaining_fraction="0.5")]}]), shape([{"buckets": [bucket(remaining_fraction=True)]}]),
               shape([{"buckets": [bucket(reset_time="soon")]}]), shape([{"buckets": [bucket(reset_time=None)]}]),
               shape([{"buckets": [bucket(), bucket(id="x", remaining_fraction=0.1, reset_time=3)]}]),  # one bad bucket: no figure at all
               shape([{"buckets": [bucket(remaining_fraction=0)]}]).replace("0,", "NaN,"), "[" * 100000]
        for body in odd:
            script.write_text(f"#!/bin/sh\ncat <<'EOF'\n{body}\nEOF\n")
            with unittest.mock.patch.dict(os.environ, COTEAM_AGY=str(script)):
                self.assertEqual(mod.agy_limits(), {}, body[:80])  # an odd answer is no figure, not an error and not a bad number
        script.write_text("#!/bin/sh\nprintf '\\377\\376 not utf-8'\n")  # bytes that aren't UTF-8: no figure, not a crash
        with unittest.mock.patch.dict(os.environ, COTEAM_AGY=str(script)):
            self.assertEqual(mod.agy_limits(), {})
        # a slow answer whose grandchild (a group of its own) keeps stdout open: given up after the wait, not when the pipe closes
        pidfile = self.tmp / "grandchild.pid"
        script.write_text("#!/usr/bin/env python3\nimport subprocess, sys, time\n"
                          f"p = subprocess.Popen(['sleep', '30'], start_new_session=True); open({str(pidfile)!r}, 'w').write(str(p.pid))\ntime.sleep(30)\n")
        began = time.monotonic()
        try:
            with unittest.mock.patch.dict(os.environ, COTEAM_AGY=str(script)):
                self.assertEqual(mod.agy_limits(wait=0.3), {})
            self.assertLess(time.monotonic() - began, 5)
        finally:
            with contextlib.suppress(OSError, ValueError):
                os.kill(int(pidfile.read_text()), signal.SIGKILL)  # the one this test started
        script.write_text(f"#!/bin/sh\necho '{shape([{'buckets': [bucket()]}])}'\nexit 1\n")  # a good answer from a failed command
        with unittest.mock.patch.dict(os.environ, COTEAM_AGY=str(script)):
            self.assertEqual(mod.agy_limits(), {})
        script.write_text(f"#!/bin/sh\necho '{shape([{'buckets': [bucket()]}])}'\n")
        with unittest.mock.patch.dict(os.environ, COTEAM_AGY=str(script)):
            self.assertEqual(mod.agy_limits()["w"]["used"], 50.0)

    def test_agy_turn_saves_its_quota_for_the_limits_bar(self):
        self.agy_on()
        self.coteam("hire", "ann", "--role", "x", "--cli", "agy")
        self.coteam("say", "ann", "hello")
        self.wait_idle("ann")
        self.assertEqual(len(self.usage_calls()), 1)  # once a turn
        self.assertEqual(Path(self.usage_calls()[0]["cwd"]).resolve(), self.home.resolve())
        limits = json.loads((self.root / "limits.json").read_text())["agy"]["gemini-weekly"]
        self.assertEqual((limits["label"], limits["used"]), ("week", 2.0))
        self.background_api()
        self.assertEqual(self.get_json("/api/overview")["limits"]["agy"]["gemini-weekly"]["used"], 2.0)  # what the bar draws
        self.env["FAKE_AGY_USAGE_FAILS"] = "1"  # best effort: no figure, the turn still counts as done and the old one stays
        self.coteam("say", "ann", "again")
        self.wait_for(lambda: any(e["text"] == "agy: again" for e in self.log("ann")), "turn 2")
        self.wait_idle("ann")
        self.assertFalse(any(e.get("outcome") == "failed" for e in self.log("ann")))
        self.assertEqual(json.loads((self.root / "limits.json").read_text())["agy"]["gemini-weekly"]["used"], 2.0)

    def test_agy_quota_error_when_the_week_is_used_up(self):
        self.agy_on()
        self.coteam("hire", "ann", "--role", "x", "--cli", "agy")
        self.env["FAKE_AGY_LEFT"] = "0"
        self.coteam("say", "ann", "QUOTA")
        self.wait_for(lambda: any(e.get("outcome") == "failed" for e in self.log("ann")), "the failed turn")
        self.wait_idle("ann")
        self.assertEqual(len(self.agy_calls()), 1)  # not stale: agy usage says nothing is left, so no second try
        line = [e["text"] for e in self.log("ann") if e.get("outcome") == "failed"][-1]
        self.assertRegex(line, r"^turn failed \(exit 0\): agy's weekly limit is used up; it resets \w{3} 26 Dec \d\d:\d\d$")
        self.assertEqual(json.loads((self.root / "limits.json").read_text())["agy"]["gemini-weekly"]["used"], 100.0)
        self.coteam("say", "ann", "EXIT3")  # exit code 3 is the same
        self.wait_for(lambda: len([e for e in self.log("ann") if e.get("outcome") == "failed"]) == 2, "the second failure")
        self.wait_idle("ann")
        self.assertIn("agy's weekly limit is used up", [e["text"] for e in self.log("ann") if e.get("outcome") == "failed"][-1])
        self.assertEqual(len(self.agy_calls()), 2)

    def test_agy_quota_error_with_quota_left_is_told_stale_and_not_retried(self):
        self.agy_on()
        self.coteam("hire", "ann", "--role", "x", "--cli", "agy")
        self.env["FAKE_AGY_LEFT"] = "0.37"
        self.coteam("say", "ann", "QUOTAONCE hello")
        self.wait_for(lambda: any(e.get("outcome") == "failed" for e in self.log("ann")), "the failure")
        self.wait_idle("ann")
        self.assertEqual(len(self.agy_calls()), 1)  # no second try
        self.assertEqual([e["text"] for e in self.log("ann") if e.get("outcome") == "failed"][-1],
                         "turn failed (exit 0): agy says the limit is used up, but 37% of the week is left: the error is probably stale; send the message again")
        self.coteam("say", "ann", "hello")  # sending it again works (the fake's error came once)
        self.wait_for(lambda: any(e["kind"] == "result" for e in self.log("ann")), "the answer")

    def test_agy_stale_quota_wording_by_work_done_and_by_the_unrounded_amount(self):
        self.agy_on()
        self.coteam("hire", "ann", "--role", "x", "--cli", "agy")
        failed = lambda: [e["text"] for e in self.log("ann") if e.get("outcome") == "failed"]  # noqa: E731
        self.env["FAKE_AGY_LEFT"] = "0.004"  # 0.4% left: not used up, and not "0%"
        self.coteam("say", "ann", "QUOTA TOOLS")  # it ran tools before the error
        self.wait_for(lambda: len(failed()) == 1, "the failure")
        self.wait_idle("ann")
        self.assertIn("but less than 1% of the week is left: the error is probably stale; some work may already be done, check before sending again", failed()[0])
        self.env["FAKE_AGY_LEFT"] = "0.0004"  # 0.04% left still isn't used up
        self.coteam("say", "ann", "QUOTA")
        self.wait_for(lambda: len(failed()) == 2, "the second failure")
        self.wait_idle("ann")
        self.assertIn("but less than 1% of the week is left: the error is probably stale; send the message again", failed()[1])
        self.assertNotIn("used up;", failed()[1])

    def test_agy_quota_error_without_a_figure_is_reported_as_it_came(self):
        self.agy_on()
        self.coteam("hire", "ann", "--role", "x", "--cli", "agy")
        self.env["FAKE_AGY_USAGE_FAILS"] = "1"
        self.coteam("say", "ann", "QUOTA")
        self.wait_for(lambda: any(e.get("outcome") == "failed" for e in self.log("ann")), "the failure")
        self.wait_idle("ann")
        self.assertEqual(len(self.agy_calls()), 1)  # no figure: the error as it came
        self.assertIn("RESOURCE_EXHAUSTED", [e["text"] for e in self.log("ann") if e.get("outcome") == "failed"][-1])
        self.assertFalse((self.root / "limits.json").exists())
        self.coteam("say", "ann", "FAIL")  # a failure that isn't the quota is never retried
        self.env.pop("FAKE_AGY_USAGE_FAILS")
        self.wait_for(lambda: len([e for e in self.log("ann") if e.get("outcome") == "failed"]) == 2, "the second failure")
        self.wait_idle("ann")
        self.assertEqual(len(self.agy_calls()), 2)

    def test_agy_sandbox_check_is_the_destination_teams(self):
        self.agy_on()
        mod, _ = self.in_process()
        agy = [{"name": "ann", "role": "x", "cli": "agy"}]
        with self.assertRaisesRegex(mod.Err, "agy can't run sandboxed yet"):  # the current team is open, the new one isn't
            mod.new_team("Boxed", {"sandbox": "true"}, members=agy)
        self.assertFalse((self.root / "teams" / "boxed").exists())  # nothing was made
        self.coteam("settings", "--sandbox", "on")  # now the current team is the sandboxed one
        mod.use_team("main")
        self.assertEqual(mod.new_team("Open", {}, members=agy)[0], "open")  # the new team is open: fine
        self.assertEqual(json.loads((self.root / "teams" / "open" / "roster.json").read_text())["ann"]["cli"], "agy")

    def test_agy_refused_with_the_sandbox_on(self):
        self.agy_on()
        self.coteam("hire", "ann", "--role", "x", "--cli", "agy")
        self.coteam("hire", "bob", "--role", "x")
        self.coteam("settings", "--sandbox", "on")
        res = self.coteam("hire", "cy", "--role", "x", "--cli", "agy", ok=False)  # at hire
        self.assertIn("agy can't run sandboxed yet", res.stderr)
        res = self.coteam("cli", "bob", "agy", ok=False)  # at the switch
        self.assertIn("agy can't run sandboxed yet", res.stderr)
        self.coteam("say", "ann", "hello")  # hired before the sandbox was on: its turn fails with that line
        self.wait_for(lambda: any(e.get("outcome") == "failed" for e in self.log("ann")), "the failed turn")
        self.assertEqual(self.calls_list(), [])  # never started
        self.assertIn("agy can't run sandboxed yet", [e["text"] for e in self.log("ann") if e.get("outcome") == "failed"][-1])
        self.coteam("settings", "--sandbox", "off")
        self.coteam("cli", "bob", "agy")  # off again: the switch works
        self.assertEqual(json.loads((self.home / "roster.json").read_text())["bob"]["cli"], "agy")

    def test_agy_stop_ends_the_turn(self):
        self.agy_on()
        self.coteam("hire", "ann", "--role", "x", "--cli", "agy")
        self.env["FAKE_GATE"] = str(self.tmp / "gate")
        self.coteam("say", "ann", "HANG")
        self.wait_for(lambda: self.calls_list(), "the turn")
        self.coteam("stop", "ann")
        self.wait_idle("ann")
        self.assertFalse(any(e.get("outcome") == "failed" for e in self.log("ann")))

    # ---------- versions: what is installed and what is out (the sources are a local server; npm and Google are never asked)

    def sources(self, answers):
        """A local server standing for npm and antigravity.google: {path: (status, body)}. Returns the env that points the CLIs at it."""
        asked = self.asked = []  # the paths the sources were asked, in order

        class Handler(http.server.BaseHTTPRequestHandler):
            def do_GET(self):
                asked.append(self.path)
                code, body = answers[self.path]
                self.send_response(code)
                if code in (301, 302):  # the body is where it goes
                    self.send_header("Location", body)
                    body = ""
                self.end_headers()
                if body == "TRICKLE":  # a source that never finishes
                    self.wfile.write(b"{")
                    self.wfile.flush()
                    time.sleep(5)
                self.wfile.write(body.encode())

            def log_message(self, *a):
                pass
        server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        threading.Thread(target=server.serve_forever, daemon=True).start()
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)
        base = f"http://127.0.0.1:{server.server_address[1]}"
        return {"COTEAM_CLI_SOURCE_CLAUDE": base + "/claude", "COTEAM_CLI_SOURCE_CODEX": base + "/codex", "COTEAM_CLI_SOURCE_AGY": base + "/agy"}

    def test_the_daily_check_saves_versions_and_what_is_out(self):
        env = self.sources({"/claude": (200, '{"latest": "2.1.353", "stable": "2.1.352"}'), "/codex": (200, '{"latest": "0.178.0"}'),
                            "/agy": (200, '{"latest": {"cli": {"version": "1.5.30"}}}')})  # agy's list lags its own updater
        with unittest.mock.patch.dict(os.environ, env):
            mod, _ = self.in_process()
            self.assertEqual(mod.app_config()["claude"]["version"], {"installed": None, "latest": None, "method": "custom", "available": False,
                                                                     "checked": None, "source": env["COTEAM_CLI_SOURCE_CLAUDE"], "update": None, "checking": False})  # nothing yet
            self.assertTrue(mod.cli_check_start())
            mod.CLI_VERSIONS["all"].join(10)
            got = mod.app_config()
            seen = {c: got[c]["version"] for c in ("claude", "codex", "agy")}
            self.assertEqual([(v["installed"], v["latest"], v["available"], v["method"]) for v in seen.values()],
                             [("2.1.346", "2.1.353", True, "custom"), ("0.178.0", "0.178.0", False, "custom"), ("1.6.1", "1.5.30", False, "custom")])
            self.assertTrue(all(isinstance(v["checked"], float) for v in seen.values()))
            self.assertFalse(any(got[c]["version"]["checking"] for c in ("claude", "codex", "agy")))
            self.assertFalse(mod.cli_check_start())  # under a day old: not again
            self.assertTrue(mod.cli_check_start(force=True))  # Check now
            mod.CLI_VERSIONS["all"].join(10)

    def test_a_failed_source_keeps_the_last_figure_and_its_date(self):
        answers = {"/claude": (200, '{"latest": "2.1.353"}'), "/codex": (200, "{nope"), "/agy": (404, "")}
        env = self.sources(answers)
        with unittest.mock.patch.dict(os.environ, env, FAKE_VERSION="9.9.9"):
            mod, _ = self.in_process()
            mod.cli_check()
            first = mod.app_config()["claude"]["version"]
            self.assertEqual((first["installed"], first["latest"]), ("9.9.9", "2.1.353"))
            self.assertEqual([mod.app_config()[c]["version"]["latest"] for c in ("codex", "agy")], [None, None])  # odd answer, 404
            answers["/claude"] = (500, "")
            time.sleep(0.01)
            with unittest.mock.patch.dict(os.environ, FAKE_VERSION="9.9.10"):
                mod.cli_check()
            again = mod.app_config()["claude"]["version"]
            self.assertEqual((again["installed"], again["latest"], again["checked"]), ("9.9.10", "2.1.353", first["checked"]))  # the date it is from
            for odd in ('{"latest": "2.1"}', '{"latest": 5}', '{"latest": "1.2.3; rm"}', "[]", '{"latest": {"cli": 1}}', "x" * 600_000):
                answers["/claude"] = (200, odd)
                mod.cli_check()
                self.assertEqual(mod.app_config()["claude"]["version"]["latest"], "2.1.353", odd[:20])

    def test_a_version_the_cli_wont_say_and_an_unasked_source(self):
        mod, _ = self.in_process()
        for out in ("", "claude, no number", "2.1"):
            with unittest.mock.patch.dict(os.environ, FAKE_VERSION=out):
                self.assertIsNone(mod.cli_version("claude"), out)
        with unittest.mock.patch.dict(os.environ, COTEAM_CLAUDE=str(self.tmp / "gone")):
            self.assertIsNone(mod.cli_version("claude"))
        self.assertIsNone(mod.cli_latest("claude"))  # the test environment asks nobody (source "")
        with unittest.mock.patch.dict(os.environ, COTEAM_CLI_SOURCE_CLAUDE="file:///etc/passwd"):
            self.assertIsNone(mod.cli_latest("claude"))  # only http(s)
        self.assertEqual(mod.CLI_SOURCES["claude"], "https://registry.npmjs.org/-/package/@anthropic-ai/claude-code/dist-tags")

    def test_the_install_method_comes_from_where_the_binary_is(self):
        mod, _ = self.in_process()
        home = self.tmp / "home"
        fake = ROOT / "tests" / "fake_claude.py"

        def put(rel, link=None):
            p = home / rel
            p.parent.mkdir(parents=True, exist_ok=True)
            if link:
                p.symlink_to(link)
            else:
                p.write_text(fake.read_text())
                p.chmod(0o755)
            return p
        env = {"HOME": str(home), "COTEAM_CLAUDE": "", "PATH": str(home / "bin") + os.pathsep + "/usr/bin" + os.pathsep + "/bin"}
        with unittest.mock.patch.dict(os.environ, env):
            self.assertIsNone(mod.cli_method("claude"))  # not installed
            native = put(".local/share/claude/versions/2.1.346")
            put(".local/bin/claude", native)
            with unittest.mock.patch.dict(os.environ, PATH=str(home / ".local" / "bin") + os.pathsep + "/usr/bin"):
                self.assertEqual(mod.cli_method("claude"), "native")
                (self.root / "config.json").write_text(json.dumps({"claude": {"path": str(home / ".local" / "bin" / "claude")}}))
                self.assertEqual(mod.cli_method("claude"), "custom")  # a path set in Settings
                (self.root / "config.json").unlink()
            (home / ".local" / "bin" / "claude").unlink()
            for rel, want in ((".nvm/lib/node_modules/@anthropic-ai/claude-code/cli.js", "npm"), ("opt/Cellar/claude/1/bin/claude", "brew"), ("elsewhere/claude", "custom")):
                real = put(rel)
                put("bin/claude", real)
                self.assertEqual(mod.cli_method("claude"), want, rel)
                (home / "bin" / "claude").unlink()

    def test_cli_check_over_the_api(self):
        env = self.sources({"/claude": (200, '{"latest": "2.1.353"}'), "/codex": (200, '{"latest": "0.179.0"}'), "/agy": (200, '{"latest": {"cli": {"version": "1.6.1"}}}')})
        self.env.update(env)
        self.background_api()
        before = self.get_json("/api/config")
        self.assertIn(before["claude"]["version"]["checking"], (True, False))  # the server's first round may be at it already; nothing ran in the request
        self.assertEqual(self.post("/api/cli-check", {"cli": "claude"})[0], 200)
        self.assertEqual(self.post("/api/cli-check", {"cli": "codex"})[0], 200)
        self.assertEqual(self.post("/api/cli-check", {"cli": "agy"})[0], 200)
        self.wait_for(lambda: [self.get_json("/api/config")[c]["version"]["latest"] for c in ("claude", "codex", "agy")] == ["2.1.353", "0.179.0", "1.6.1"], "the checks")
        got = self.get_json("/api/config")
        self.assertEqual([(got[c]["version"]["installed"], got[c]["version"]["available"]) for c in ("claude", "codex", "agy")],
                         [("2.1.346", True), ("0.178.0", True), ("1.6.1", False)])
        self.assertEqual(json.loads((self.root / "cli-versions.json").read_text())["claude"]["latest"], "2.1.353")
        # a changed path is another binary: its version isn't known until the next look
        seen = json.loads((self.root / "cli-versions.json").read_text())
        seen["claude"]["bin"] = "/somewhere/else/claude"
        (self.root / "cli-versions.json").write_text(json.dumps(seen))
        self.assertEqual(self.get_json("/api/config")["claude"]["version"]["installed"], None)
        # a damaged file reads as no figures
        (self.root / "cli-versions.json").write_text("[1]")
        self.assertEqual(self.get_json("/api/config")["codex"]["version"]["latest"], None)

    # ---------- `<cli> update` from the page

    def native(self, mod, **env):
        """The fakes count as native installs; the child (a real `coteam _cli_update`) runs the fake's `update`."""
        for p in (unittest.mock.patch.object(sys.modules["coteam_lib.clis"], "cli_method", lambda cli: "native"),
                  unittest.mock.patch.dict(os.environ, {"FAKE_CALLS": str(self.calls), **env})):
            p.start()
            self.addCleanup(p.stop)

    def update_row(self, mod, cli="claude"):
        return mod.app_config()[cli]["version"]

    def test_an_update_runs_the_clis_own_update_and_rereads_the_version(self):
        env = self.sources({"/claude": (200, '{"latest": "2.1.353"}'), "/codex": (200, '{"latest": "0.178.0"}'), "/agy": (200, '{"latest": {"cli": {"version": "1.6.1"}}}')})
        mod, _ = self.in_process()
        self.native(mod, FAKE_UPDATE_TO="2.1.353", FAKE_UPDATE_SLEEP="1", **env)
        mod.cli_check()
        v = self.update_row(mod)
        self.assertEqual((v["installed"], v["available"], v["update"]), ("2.1.346", True, None))
        mod.cli_update_start("claude")
        self.assertEqual(self.update_row(mod)["update"]["state"], "running")  # at once, before the child is done
        with self.assertRaisesRegex(mod.Err, "being updated already"):
            mod.cli_update_start("claude")
        self.wait_for(lambda: self.update_row(mod)["update"]["state"] != "running", "the update")
        v = self.update_row(mod)
        self.assertEqual((v["update"]["state"], v["installed"], v["available"]), ("done", "2.1.353", False))
        self.assertIn("updated", v["update"]["out"])
        self.assertIsInstance(v["update"]["at"], float)
        ran = [json.loads(x) for x in Path(str(self.calls) + ".update").read_text().splitlines()]
        self.assertEqual([(r["argv"], r["cwd"], r["stdin_tty"]) for r in ran], [(["update"], str(Path.home().resolve()), False)])  # no shell, no tty, the home folder
        self.assertEqual(self.update_row(mod, "codex")["update"], None)  # the others are untouched
        mod.cli_check()  # the daily look keeps an update's state
        self.assertEqual(self.update_row(mod)["update"]["state"], "done")
        mod.cli_update_start("claude")  # and a new one may start once the last has ended
        self.wait_for(lambda: self.update_row(mod)["update"]["state"] == "done" and len(Path(str(self.calls) + ".update").read_text().splitlines()) == 2, "the second")

    def test_an_update_that_fails_or_overruns_or_is_cut_off_says_so(self):
        mod, _ = self.in_process()
        self.native(mod, FAKE_UPDATE_FAIL="no space left", FAKE_UPDATE_TO="9.9.9")
        mod.cli_check()
        mod.cli_update_start("codex")
        self.wait_for(lambda: self.update_row(mod, "codex")["update"]["state"] == "failed", "the failure")
        v = self.update_row(mod, "codex")
        self.assertIn("no space left", v["update"]["out"])  # the CLI's own words
        self.assertEqual(v["installed"], "0.178.0")  # a failure changes nothing
        # over the limit: ended by its group
        with unittest.mock.patch.object(sys.modules["coteam_lib.clis"], "CLI_UPDATE_LIMIT", 1), unittest.mock.patch.dict(os.environ, FAKE_UPDATE_SLEEP="30", FAKE_UPDATE_FAIL=""):
            t = time.time()
            mod.cli_versions_edit(lambda d: d.__setitem__("agy", {"installed": "1.6.1", "bin": "x", "update": {"state": "running", "at": time.time(), "id": "r1", "exe": os.environ["COTEAM_AGY"], "bin": "x"}}))
            mod.cli_update_run("agy", "r1")
            self.assertLess(time.time() - t, 15)
        u = self.update_row(mod, "agy")["update"]
        self.assertEqual(u["state"], "failed")
        self.assertIn("took longer than", u["out"])
        # a `running` whose process is gone (the server restarted over it) reads as failed; one still alive doesn't
        gone = subprocess.Popen([sys.executable, "-c", "pass"])
        gone.wait()
        data = json.loads((self.root / "cli-versions.json").read_text())
        data["claude"]["update"] = {"state": "running", "at": time.time(), "out": "half", "pid": gone.pid}
        data["codex"]["update"] = {"state": "running", "at": time.time(), "out": "", "pid": os.getpid()}
        data["agy"]["update"] = {"state": "running", "at": time.time() - 5000, "out": "", "pid": os.getpid()}  # alive, but past its limit
        (self.root / "cli-versions.json").write_text(json.dumps(data))
        got = {c: self.update_row(mod, c)["update"] for c in ("claude", "codex", "agy")}
        self.assertEqual([got[c]["state"] for c in ("claude", "codex", "agy")], ["failed", "running", "failed"])
        self.assertTrue(got["claude"]["out"].startswith("half"))
        for odd in ("x", {"state": "weird", "at": 1}, {"state": "done", "at": "no"}, {"state": "done", "at": 1, "out": 5}):
            data["claude"]["update"] = odd
            (self.root / "cli-versions.json").write_text(json.dumps(data))
            self.assertIn(self.update_row(mod)["update"], (None, {"state": "done", "at": 1, "out": "5"}), odd)

    def test_only_a_native_install_is_updated(self):
        self.background_api()
        got = self.post("/api/cli-update", {"cli": "claude"})  # the fakes are custom paths
        self.assertEqual(got[0], 400)
        self.assertIn("update it there", got[1]["error"])
        self.assertEqual(self.post("/api/cli-update", {"cli": "gemini"})[0], 400)
        self.assertEqual(self.post("/api/cli-update", {})[0], 400)
        self.assertFalse((self.root / "cli-versions.json").exists())  # nothing was started or saved
        mod, _ = self.in_process()
        for method, words in (("npm", "with npm"), ("brew", "with brew"), (None, "isn't installed")):
            with unittest.mock.patch.object(sys.modules["coteam_lib.clis"], "cli_method", lambda cli, m=method: m):
                with self.assertRaisesRegex(mod.Err, words):
                    mod.cli_update_start("codex")
    def test_a_damaged_cache_never_stops_the_server_or_the_check(self):
        mod, _ = self.in_process()
        f = self.root / "cli-versions.json"
        os.mkfifo(f)  # planted: no file, no hang
        self.assertEqual(mod.cli_versions(), {})
        self.assertEqual(mod.app_config()["claude"]["version"]["installed"], None)
        self.assertTrue(mod.cli_check_start(force=True))
        mod.CLI_VERSIONS["all"].join(10)  # the write over a fifo is refused: the check says so and goes on
        f.unlink()
        big = "9" * 401
        for raw in ('{"at": ' + big + '}', '{"at": NaN, "claude": {"checked": NaN, "installed": "1.2.3"}}', '{"at": Infinity}', '{"claude": {"checked": -1, "latest": 5}}',
                    '{"claude": {"installed": "1.2.3\\n9", "bin": 7}}', '{"at": true}', "[" * 100000, '{"claude": "x"}'):
            f.write_text(raw)
            got = mod.cli_versions()
            self.assertTrue(all(row is None or isinstance(row, (int, float)) and 0 <= row < 4e9 for row in [got.get("at")]), raw[:30])
            self.assertEqual(json.loads(json.dumps(mod.app_config()["claude"]["version"])), mod.app_config()["claude"]["version"], raw[:30])  # valid JSON out
            self.assertTrue(mod.cli_check_start(force=True), raw[:30])
            mod.CLI_VERSIONS["all"].join(10)
            self.assertIsInstance(json.loads(f.read_text())["at"], float)  # rewritten whole

    def test_a_path_changed_during_the_version_check_is_not_stamped_with_the_old_version(self):
        slow = self.tmp / "slow"
        slow.write_text("#!/bin/sh\nsleep 1\necho 1.1.1\n")
        slow.chmod(0o755)
        mod, _ = self.in_process()
        with unittest.mock.patch.dict(os.environ, COTEAM_CLAUDE=str(slow)):
            t = threading.Thread(target=mod.cli_check)
            t.start()
            time.sleep(0.3)
            os.environ["COTEAM_CLAUDE"] = str(ROOT / "tests" / "fake_claude.py")  # the path is changed meanwhile
            t.join(20)
            row = json.loads((self.root / "cli-versions.json").read_text())["claude"]
            self.assertEqual((row["installed"], row["bin"]), ("1.1.1", str(slow)))  # the program that ran, with its own path
            self.assertIsNone(mod.app_config()["claude"]["version"]["installed"])  # not the new binary's
        mod.cli_check()
        self.assertEqual(mod.app_config()["claude"]["version"]["installed"], "2.1.346")

    def test_a_source_that_trickles_or_sends_us_elsewhere_is_given_up(self):
        mod, _ = self.in_process()
        env = self.sources({"/slow": (200, "TRICKLE"), "/same": (302, "/ok"), "/ok": (200, '{"latest": "3.2.1"}'), "/away": (302, "http://localhost:9/x"),
                            "/web": (302, "file:///etc/passwd")})
        base = env["COTEAM_CLI_SOURCE_CLAUDE"].rsplit("/", 1)[0]
        for path, want in (("/slow", None), ("/same", "3.2.1"), ("/away", None), ("/web", None)):
            with unittest.mock.patch.dict(os.environ, COTEAM_CLI_SOURCE_CLAUDE=base + path):
                t = time.time()
                self.assertEqual(mod.cli_latest("claude", wait=1), want, path)
                self.assertLess(time.time() - t, 4, path)  # the whole fetch is bounded, not each read

    def test_a_version_command_that_prints_without_end_is_cut_off(self):
        loud = self.tmp / "loud"
        loud.write_text("#!/bin/sh\nyes xxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxx\n")
        loud.chmod(0o755)
        mod, _ = self.in_process()
        with unittest.mock.patch.dict(os.environ, COTEAM_CLAUDE=str(loud)):
            t = time.time()
            self.assertIsNone(mod.cli_version("claude"))
            self.assertLess(time.time() - t, 4)  # stopped at the cap, not at the 5 s limit

    def reserve(self, mod, cli, rid, exe, state="running"):
        mod.cli_versions_edit(lambda d: d.__setitem__(cli, {"installed": "1.0.0", "bin": "x", "update": {"state": state, "at": time.time(), "id": rid, "exe": str(exe), "bin": mod.cli_bin(cli)}}))

    def test_a_damaged_update_record_is_cleaned_where_the_file_is_read(self):
        mod, _ = self.in_process()
        f = self.root / "cli-versions.json"
        for u in ('{"state": "done", "at": Infinity, "out": "x"}', '{"state": "done", "at": NaN}', '{"state": "done", "at": 1e400}', '{"state": "done", "at": ' + "9" * 401 + '}',
                  '{"state": "running", "at": 1, "pid": ' + "9" * 40 + '}', '{"state": "running", "at": 1, "pid": -4}', '{"state": "running", "at": 1, "pid": true}',
                  '{"state": "done", "at": 1, "out": {"a": 1}, "id": 5, "exe": ["x"]}'):
            f.write_text('{"claude": {"installed": "1.2.3", "update": ' + u + "}}")
            cfg = mod.app_config()  # no OverflowError, and what the page gets is plain JSON
            json.dumps(cfg, allow_nan=False)
            up = cfg["claude"]["version"]["update"]
            self.assertTrue(up is None or (up["at"] == 1 and up["state"] in ("done", "failed")), (u, up))  # a running one without a live pid reads as failed

    def test_the_worker_runs_only_its_own_reservation_and_the_approved_program(self):
        mod, _ = self.in_process()
        self.native(mod, FAKE_UPDATE_TO="7.7.7")
        ran = Path(str(self.calls) + ".update")
        self.reserve(mod, "agy", "mine", os.environ["COTEAM_AGY"])
        mod.cli_update_run("agy", "other")  # not its reservation
        self.assertFalse(ran.exists())
        self.assertEqual(self.update_row(mod, "agy")["update"]["state"], "running")  # and it left the record alone
        with unittest.mock.patch.dict(os.environ, COTEAM_AGY=str(self.tmp / "changed-after-the-check")):
            mod.cli_update_run("agy", "mine")  # the program approved at the request runs, though the path now says another
        self.assertEqual(len(ran.read_text().splitlines()), 1)
        v = self.update_row(mod, "agy")
        self.assertEqual((v["update"]["state"], v["installed"]), ("done", "7.7.7"))
        mod.cli_update_run("agy", "mine")  # done is done: a second run of the same reservation does nothing
        self.assertEqual(len(ran.read_text().splitlines()), 1)
        self.reserve(mod, "agy", "twice", os.environ["COTEAM_AGY"])
        mod.cli_versions_edit(lambda d: d["agy"]["update"].update(pid=os.getpid()))  # a worker already has it
        mod.cli_update_run("agy", "twice")
        self.assertEqual(len(ran.read_text().splitlines()), 1)  # not claimed a second time
        self.reserve(mod, "agy", "new", os.environ["COTEAM_AGY"])  # a reservation taken over while one ran: the old one's end is dropped
        mod.cli_update_end("agy", "mine", "failed", "late")
        self.assertEqual(self.update_row(mod, "agy")["update"]["state"], "running")

    def test_an_update_whose_helper_holds_the_pipe_is_still_bounded_and_its_output_is_a_tail(self):
        mod, _ = self.in_process()
        helper = self.tmp / "update-helper"
        helper.write_text("#!/usr/bin/env python3\nimport subprocess, sys, time\nsubprocess.Popen(['sleep', '30'], start_new_session=True)\nsys.stdout.write('x' * 5_000_000 + 'THE END')\nsys.stdout.flush()\ntime.sleep(30)\n")
        helper.chmod(0o755)
        self.reserve(mod, "claude", "r", helper)
        with unittest.mock.patch.object(sys.modules["coteam_lib.clis"], "CLI_UPDATE_LIMIT", 1):
            t = time.time()
            mod.cli_update_run("claude", "r")
            self.assertLess(time.time() - t, 8)  # a `sleep` outside the group kept the pipe open: nothing waited for it
        u = self.update_row(mod)["update"]
        self.assertEqual(u["state"], "failed")
        self.assertTrue(u["out"].rstrip().endswith("longer than 0 minutes") and "THE END" in u["out"] and len(u["out"]) < 4200, u["out"][-80:])
        quick = self.tmp / "update-loud"
        quick.write_text("#!/usr/bin/env python3\nimport sys\nsys.stdout.write('y' * 3_000_000 + 'DONE')\n")
        quick.chmod(0o755)
        self.reserve(mod, "codex", "q", quick)
        mod.cli_update_run("codex", "q")
        u = self.update_row(mod, "codex")["update"]
        self.assertEqual((u["state"], u["out"][-4:], len(u["out"])), ("done", "DONE", 4000))  # the last 4000 bytes, not all of it

    def test_a_check_that_began_before_an_update_ended_doesnt_undo_its_version(self):
        slow = self.tmp / "slow"
        slow.write_text("#!/bin/sh\nsleep 1\necho 2.1.346\n")
        slow.chmod(0o755)
        mod, _ = self.in_process()
        with unittest.mock.patch.dict(os.environ, COTEAM_CLAUDE=str(slow)):
            t = threading.Thread(target=mod.cli_check)
            t.start()
            time.sleep(0.4)  # the check has begun; its --version will say the old number
            self.reserve(mod, "claude", "u", slow)
            mod.cli_update_end("claude", "u", "done", "Updated", installed="2.1.353")
            t.join(20)
            row = json.loads((self.root / "cli-versions.json").read_text())["claude"]
            self.assertEqual((row["installed"], row["update"]["state"]), ("2.1.353", "done"))
            mod.cli_check()  # a check that begins after it reads what is really installed
            self.assertEqual(json.loads((self.root / "cli-versions.json").read_text())["claude"]["installed"], "2.1.346")

    def test_a_check_that_cant_find_the_program_keeps_an_updates_reservation(self):
        mod, _ = self.in_process()
        self.native(mod)
        self.reserve(mod, "claude", "keep", ROOT / "tests" / "fake_claude.py")
        with unittest.mock.patch.dict(os.environ, COTEAM_CLAUDE=str(self.tmp / "gone")):
            mod.cli_check()  # the lookup fails for a moment
        self.assertEqual(self.update_row(mod)["update"]["state"], "running")
        with self.assertRaisesRegex(mod.Err, "being updated already"):  # so no second update is accepted when it recovers
            mod.cli_update_start("claude")

    def test_check_now_checks_one_cli_and_changes_only_its_row(self):
        answers = {"/claude": (200, '{"latest": "2.1.353"}'), "/codex": (200, '{"latest": "0.178.0"}'), "/agy": (200, '{"latest": {"cli": {"version": "1.6.1"}}}')}
        env = self.sources(answers)
        mod, _ = self.in_process()
        with unittest.mock.patch.dict(os.environ, env):
            mod.cli_check()  # the daily one
            first = mod.cli_versions()
            mod.cli_versions_edit(lambda d: d["claude"].__setitem__("update", {"state": "done", "at": time.time(), "out": "kept", "id": "u", "bin": d["claude"]["bin"]}))
            before = mod.cli_versions()
            self.asked.clear()
            answers["/codex"] = (200, '{"latest": "0.179.0"}')
            answers["/claude"] = (200, '{"latest": "9.9.9"}')  # would show if claude were asked
            time.sleep(0.01)
            self.assertTrue(mod.cli_check_start(force=True, only="codex"))
            mod.CLI_VERSIONS["codex"].join(10)
            after = mod.cli_versions()
            self.assertEqual(self.asked, ["/codex"])  # one source, not the others'
            self.assertEqual(after["at"], first["at"])  # the daily mark is where it was
            self.assertEqual((after["claude"], after["agy"]), (before["claude"], before["agy"]))  # their rows, update record included
            self.assertEqual((after["codex"]["latest"], after["codex"]["installed"]), ("0.179.0", "0.178.0"))
            self.assertGreater(after["codex"]["checked"], before["codex"]["checked"])
            self.assertFalse(mod.cli_check_start())  # still not due: the daily check is at its own time

    def test_checks_of_different_clis_run_together_and_the_same_one_once(self):
        slow = self.tmp / "slow"
        slow.write_text("#!/bin/sh\nsleep 1.5\necho 2.1.346\n")
        slow.chmod(0o755)
        mod, _ = self.in_process()
        vers = lambda: {c: mod.app_config()[c]["version"]["checking"] for c in ("claude", "codex", "agy")}  # noqa: E731
        with unittest.mock.patch.dict(os.environ, COTEAM_CLAUDE=str(slow), COTEAM_CODEX=str(slow)):
            self.assertTrue(mod.cli_check_start(force=True, only="claude"))
            self.assertTrue(mod.cli_check_start(force=True, only="codex"))  # another CLI: at the same time
            self.assertFalse(mod.cli_check_start(force=True, only="claude"))  # the same one: nothing new
            self.assertEqual(vers(), {"claude": True, "codex": True, "agy": False})
            self.assertFalse(mod.cli_check_start(force=True))  # the daily one waits for them
            for c in ("claude", "codex"):
                mod.CLI_VERSIONS[c].join(10)
            self.assertEqual(vers(), {"claude": False, "codex": False, "agy": False})
            self.assertTrue(mod.cli_check_start(force=True))  # the daily one: every CLI shows it
            self.assertEqual(vers(), {"claude": True, "codex": True, "agy": True})
            self.assertFalse(mod.cli_check_start(force=True, only="agy"))  # it covers them: nothing new
            mod.CLI_VERSIONS["all"].join(10)

    def test_check_now_needs_a_cli_and_an_update_reservation_and_a_finished_update_survive_it(self):
        self.background_api()
        for body in ({}, {"cli": ""}, {"cli": "gemini"}, {"cli": ["claude"]}):
            got = self.post("/api/cli-check", body)
            self.assertEqual(got[0], 400, body)
            self.assertIn("which CLI", got[1]["error"])
        self.assertFalse((self.root / "cli-versions.json").exists())
        mod, _ = self.in_process()
        self.reserve(mod, "claude", "keep", ROOT / "tests" / "fake_claude.py")
        with unittest.mock.patch.dict(os.environ, COTEAM_CLAUDE=str(self.tmp / "gone")):
            mod.cli_check(only="claude")  # the program can't be found for a moment
        self.assertEqual(self.update_row(mod)["update"]["state"], "running")
        mod.cli_update_end("claude", "keep", "done", "Updated", installed="2.1.353")
        slow = self.tmp / "slow"
        slow.write_text("#!/bin/sh\nsleep 1\necho 2.1.346\n")
        slow.chmod(0o755)
        with unittest.mock.patch.dict(os.environ, COTEAM_CLAUDE=str(slow)):
            t = threading.Thread(target=mod.cli_check, kwargs={"only": "claude"})
            t.start()
            time.sleep(0.4)
            self.reserve(mod, "claude", "u2", slow)
            mod.cli_update_end("claude", "u2", "done", "Updated", installed="2.1.360")
            t.join(20)
        self.assertEqual(json.loads((self.root / "cli-versions.json").read_text())["claude"]["installed"], "2.1.360")  # an older check doesn't undo it

    def test_an_older_check_neither_overwrites_a_newer_row_nor_erases_a_finished_updates_version(self):
        mod, _ = self.in_process()
        self.native(mod)
        mod.cli_check(only="claude")
        row = mod.cli_versions()["claude"]
        # another server's later check wrote the row while this one ran: this one's figures are dropped
        mod.cli_versions_edit(lambda d: d["claude"].update(installed="5.5.5", seen=time.time() + 100))
        mod.cli_check(only="claude")
        self.assertEqual(mod.cli_versions()["claude"]["installed"], "5.5.5")
        # an update finishes while a check runs: its version stays beside "Updated"; and the same when the check can't find the program
        gone, slow = self.tmp / "gone", self.tmp / "slow"
        slow.write_text("#!/bin/sh\nsleep 1\necho 2.1.346\n")
        slow.chmod(0o755)
        mod.cli_versions_edit(lambda d: d["claude"].update(seen=row["seen"]))
        with unittest.mock.patch.dict(os.environ, COTEAM_CLAUDE=str(slow)):
            t = threading.Thread(target=mod.cli_check, kwargs={"only": "claude"})
            t.start()
            time.sleep(0.4)
            self.reserve(mod, "claude", "u", slow)
            mod.cli_update_end("claude", "u", "done", "Updated", installed="2.1.353")
            t.join(20)
        self.assertEqual(mod.cli_versions()["claude"]["installed"], "2.1.353")
        self.reserve(mod, "agy", "w", os.environ["COTEAM_AGY"])
        with unittest.mock.patch.dict(os.environ, COTEAM_AGY=str(gone)):
            start = time.time() - 5  # a check that began before the update ended, and found no program
            mod.cli_versions_edit(lambda d: d["agy"].update(installed="1.7.0", update={"state": "done", "at": time.time(), "out": "", "id": "w", "bin": d["agy"]["bin"]}))
            with unittest.mock.patch.object(sys.modules["coteam_lib.clis"].time, "time", lambda: start):
                mod.cli_check(only="agy")
        self.assertEqual(mod.cli_versions()["agy"]["installed"], "1.7.0")
        self.assertEqual(mod.cli_versions()["agy"]["update"]["state"], "done")


if __name__ == "__main__":
    unittest.main()
