"""Spend, the cap, plan limits: python3 tests/par.py -k test_spend."""
# Before you change this, read docs/dev/tests.md and docs/dev/spend.md.
from base import *


class SpendTest(CoteamTest):
    def test_overview_relabels_stored_claude_limits(self):
        mod = load_coteam("coteam_mod3")
        mod.core.ROOT = self.root
        f = self.root / "limits.json"
        f.write_text(json.dumps({"claude": {"seven_day_overage_included": {"label": "seven day overage included", "used": 4, "resets": 9},
                                            "other": {"label": "kept"}, "bad": 3}}))  # saved before the label existed
        got = mod.overview()["limits"]["claude"]
        self.assertEqual((got["seven_day_overage_included"]["label"], got["other"]["label"], got["bad"]), ("Fable week", "kept", 3))
        for junk in ('{"claude": 5}', "[1]", "{nope"):  # never crashes
            f.write_text(junk)
            mod.overview()

    def test_resume_respects_the_spend_cap(self):
        self.coteam("say", "lead", "first")
        self.wait_for(lambda: self.calls_list(), "the first turn")
        self.wait_for(lambda: "usage.jsonl" in os.listdir(self.home) and not (self.root / "teams" / ".run-main" / "lead.pid").exists(), "its spend")
        self.wait_idle("lead")
        self.coteam("settings", "--cap-usd", "0.1")
        with open(self.home / "logs" / "lead.jsonl", "a") as f:  # a last line that only quotes the notice
            f.write(json.dumps({"ts": "2026-01-01T00:00:00+00:00", "from": "lead", "kind": "result", "text": "spend cap reached", "to": "you"}) + "\n")
        notices = lambda: [e for e in self.log("lead") if e["kind"] == "event" and e["text"].startswith("spend cap reached")]  # noqa: E731
        (self.home / "queue" / "lead.jsonl").write_text(json.dumps({"from": "you", "kind": "msg", "text": "over cap"}) + "\n")
        self.coteam("resume")
        self.wait_for(notices, "the cap event")
        self.coteam("resume")
        time.sleep(0.5)
        self.assertEqual(len(notices()), 1)  # said once while it stays the last line
        self.assertEqual(len(self.calls_list()), 1)
        self.assertIn("over cap", (self.home / "queue" / "lead.jsonl").read_text())

    def test_save_limits_from_several_writers_at_once(self):
        from coteam_lib import clis, core
        errors = []

        def writer(n):
            try:
                for i in range(100):
                    clis.save_limits(f"tool{n}", {"week": {"label": "week", "used": i, "resets": 5}})
            except Exception as e:
                errors.append(repr(e))
        with unittest.mock.patch.object(core, "ROOT", self.root):
            threads = [threading.Thread(target=writer, args=(n,)) for n in range(8)]
            for t in threads:
                t.start()
            for t in threads:
                t.join()
        self.assertEqual(errors, [])
        self.assertIsInstance(json.loads((self.root / "limits.json").read_text()), dict)
        self.assertEqual(list(self.root.glob("*.tmp")), [])

    def test_failing_plan_limits_save_does_not_fail_a_turn(self):
        (self.root / "limits.json").mkdir()  # the rename onto it fails, for claude's event and codex's rollout alike
        self.coteam("hire", "bob", "--role", "x", "--repo", str(self.repo), "--cli", "codex")
        for name in ("lead", "bob"):
            self.coteam("say", name, "hi")
            self.wait_idle(name)
            log = self.log(name)
            self.assertEqual([e["text"] for e in log if e["kind"] == "error"], [])
            self.assertTrue(any(e["kind"] == "result" for e in log), log)
        self.assertEqual(list(self.root.glob("*.tmp")), [])  # no staged file left behind

    def test_plan_limits(self):
        # claude: the rate_limit_event of a turn; codex: rate_limits in the rollout after a turn; both end up in the overview
        self.coteam("hire", "bob", "--role", "x", "--repo", str(self.repo), "--cli", "codex")
        self.coteam("say", "lead", "hi")
        self.coteam("say", "bob", "hi")
        lim = self.root / "limits.json"
        self.wait_idle("lead")
        self.wait_idle("bob")
        got = json.loads(lim.read_text())
        self.assertEqual(got["claude"]["seven_day"]["used"], 6.0)
        self.assertEqual((got["claude"]["seven_day"]["label"], got["claude"]["seven_day"]["resets"]), ("week", 1793905200))
        self.assertEqual([(w["label"], w["used"], w["resets"]) for w in got["codex"].values()], [("5h", 6.0, 1793906980), ("week", 2.0, 1794400000)])
        mod = load_coteam("coteam_mod3")
        mod.core.ROOT = self.root
        old = {"type": "rate_limit_event", "rate_limit_info": {"status": "allowed", "resetsAt": 5, "rateLimitType": "five_hour"}}
        (kind, (tool, wins, merge)), = mod.claude_events(old)  # no unifiedWindows: status and reset only
        self.assertEqual((kind, tool, merge, wins), ("limits", "claude", True, {"five_hour": {"label": "5h", "used": None, "resets": 5}}))
        fab = {"type": "rate_limit_event", "rate_limit_info": {"unifiedWindows": {"seven_day_overage_included": {"utilization": 0.4, "resetsAt": 9}}}}
        (_, (_, fwins, _)), = mod.claude_events(fab)
        self.assertEqual(fwins["seven_day_overage_included"]["label"], "Fable week")
        mod.save_limits(tool, wins, merge)  # merges: the week window stays
        self.assertEqual(sorted(json.loads(lim.read_text())["claude"]), ["five_hour", "seven_day"])
        self.assertEqual(list(mod.claude_events({"type": "rate_limit_event", "rate_limit_info": 3})), [])
        self.assertEqual(mod.codex_limits({"session_id": "nope", "cli": "codex"}), {})
        mod.core.CODEX_DIR = self.tmp / "codex"
        self.assertEqual(list(mod.codex_limits({"cli": "codex", "session_id": "thread-1"}))[:2], ["primary", "secondary"])
        lim.write_text("not json")
        self.assertEqual(mod.overview()["limits"], {})  # unreadable: nothing, not an error

    def test_spend_cap_holds_when_the_ledger_cant_be_read(self):
        mod, u, ledger = self.in_process()[0], self.home / "usage.jsonl", self.tmp / "ledger"
        ledger.write_text(json.dumps({"member": "lead", "cost_usd": 0.5, "tokens_in": 1, "tokens_out": 1}) + "\n")
        u.write_text(ledger.read_text())
        self.assertIsNone(mod.over_cap())
        self.coteam("settings", "--cap-usd", "0.10")
        self.assertEqual(mod.over_cap(), "$0.50 of $0.10")
        u.unlink()
        u.symlink_to(ledger)  # planted: blocked before, and allowed once unreadable
        self.assertIn("spend unknown", mod.over_cap())
        self.assertRegex(self.coteam("usage").stdout, r"TOTAL +\$ +0\.00 ")  # display stays lenient
        u.unlink()
        self.assertIsNone(mod.over_cap())  # no ledger yet: nothing spent

    def test_usage_running_totals(self):
        # Claude's cost is the session's running total: each turn counts only its rise
        row = lambda m, c, **k: json.dumps({"member": m, "cost_usd": c, "tokens_in": 1, "tokens_out": 1, **k}) + "\n"  # noqa: E731
        (self.home / "usage.jsonl").write_text(
            row("a", 0.25) + row("a", 0.5) + row("a", 1.0)         # 1.00
            + row("a", 0.25) + row("a", 0.75)                       # lower figure: new session, 0.25 + 0.5
            + row("x", None) + row("a", 0.75)                       # codex row leaves the running total alone, a: +0
            + row("b", 9.0, backfill=True, turns=3) + row("b", 9.5))  # backfill is whole and joins the total: 9.5
        out = self.coteam("usage").stdout
        self.assertRegex(out, r"a +\$ +1\.75 ")
        self.assertRegex(out, r"b +\$ +9\.50 ")
        self.assertRegex(out, r"TOTAL +\$ +11\.25 ")

    def test_usage_codex_tokens_are_running_totals(self):
        # codex's tokens are the session's running total (claude's are per turn): a turn counts the rise, a lower figure whole
        row = lambda m, i, o, cli="codex", sid="s": json.dumps({"member": m, "cli": cli, "session": sid, "tokens_in": i, "tokens_out": o}) + "\n"  # noqa: E731
        (self.home / "usage.jsonl").write_text(row("c", 100, 10) + row("c", 250, 30) + row("c", 400, 35)  # 400 / 35
                                               + row("c", 50, 5, sid="t") + row("c", 70, 6, sid="t")  # new session: 70 / 6
                                               + row("k", 5, 1, "claude") + row("k", 5, 1, "claude"))  # claude: per turn
        out = self.coteam("usage").stdout
        self.assertRegex(out, r"c +\$ +0\.00 +470 in +41 out")
        self.assertRegex(out, r"k +\$ +0\.00 +10 in +2 out")
        # a session-less row's figure carries into the first row with a session; a backfill is whole and joins the baseline
        (self.home / "usage.jsonl").write_text(row("d", 100, 0, sid=None) + row("d", 150, 0, sid="S") + row("d", 200, 0, sid="S")
                                               + row("e", 100, 0) + json.dumps({"member": "e", "cli": "codex", "session": "s", "tokens_in": 50, "backfill": True}) + "\n" + row("e", 200, 0))
        out = self.coteam("usage").stdout
        self.assertRegex(out, r"d +\$ +0\.00 +200 in")
        self.assertRegex(out, r"e +\$ +0\.00 +200 in")
        (self.home / "usage.jsonl").write_text(row("c", 100, 10) + row("c", 250, 30) + row("c", 400, 35)
                                               + row("c", 50, 5, sid="t") + row("c", 70, 6, sid="t")
                                               + row("k", 5, 1, "claude") + row("k", 5, 1, "claude"))
        self.coteam("settings", "--cap-tokens", "523")  # 480 in + 43 out, not the 1,000+ of summed running totals
        self.assertIn("(reached: 523 of 523 tokens)", self.coteam("usage").stdout)

    def test_token_cap_counts_agys_cache_reads_beside_its_input(self):
        # agy reports cache reads apart from input; Codex's cached tokens are inside its input already
        row = lambda m, cli, i, c: json.dumps({"member": m, "cli": cli, "session": "s", "tokens_in": i, "tokens_cached": c, "tokens_out": 10}) + "\n"  # noqa: E731
        (self.home / "usage.jsonl").write_text(row("a", "agy", 100, 5000) + row("a", "agy", 150, 6000) + row("c", "codex", 100, 80))
        self.coteam("settings", "--cap-tokens", "6200")  # agy 150 in + 6000 cached + 10 out = 6160; codex 100 + 10: 6270, not 6350
        self.assertIn("(reached: 6,270 of 6,200 tokens)", self.coteam("usage").stdout)
        self.coteam("settings", "--cap-tokens", "6271")
        self.assertNotIn("reached", self.coteam("usage").stdout)

    def test_claude_rows_have_the_real_model_and_their_cache_reads(self):
        self.coteam("hire", "ann", "--role", "x")  # no model set: the roster says null
        self.coteam("say", "ann", "hello")
        self.wait_idle("ann")
        row = [json.loads(x) for x in (self.home / "usage.jsonl").read_text().splitlines() if '"ann"' in x][-1]
        self.assertEqual(json.loads((self.home / "roster.json").read_text())["ann"]["model"], None)
        self.assertEqual(row["model"], "claude-default")  # modelUsage's, the helper model with fewer output tokens ignored
        self.assertEqual((row["tokens_in"], row["tokens_cached"], row["tokens_out"]), (1010, 1000, 50))  # the cache reads are inside tokens_in

    def test_usage_codex_estimates(self):
        # the first cached figure after rows without one may hold their cached tokens too: it stays an estimate, the next row is exact
        mod = load_coteam("coteam_mod2")
        mod.core.ROOT, mod.core.HOME = self.root, self.home
        row = lambda i, c, **k: json.dumps({"member": "a", "cli": "codex", "session": "s", "model": "gpt-6.1-sol", "tokens_in": i,  # noqa: E731
                                            **({"tokens_cached": c} if c is not None else {}), "tokens_out": 0, "cost_usd": None, **k}) + "\n"
        est = lambda: [bool(u.get("estimate")) for u in mod.usage_rows()]  # noqa: E731
        (self.home / "usage.jsonl").write_text(row(1_000_000, None) + row(2_000_000, 1_000_000) + row(3_000_000, 1_500_000))
        self.assertEqual(est(), [True, True, False])
        # a session that always had cached counts is exact; so is one whose first row has it
        (self.home / "usage.jsonl").write_text(row(1_000_000, 500_000) + row(2_000_000, 1_000_000))
        self.assertEqual(est(), [False, False])
        # a model that could only be guessed (no rollout) is an estimate
        (self.home / "usage.jsonl").write_text(row(1_000_000, 500_000, model_guess=True))
        self.assertEqual(est(), [True])

    def test_usage_codex_dollars(self):
        # Codex $ = API list price of the turn's tokens; cached input is a part of input at the cached rate
        row = lambda m, i, c, o, **k: json.dumps({"member": m, "cli": "codex", "session": "s", "model": "gpt-6.1-sol", "tokens_in": i,  # noqa: E731
                                                  "tokens_cached": c, "tokens_out": o, "cost_usd": None, **k}) + "\n"
        old = json.dumps({"member": "o", "cli": "codex", "session": "s", "model": "gpt-6.1-sol", "tokens_in": 1_000_000, "tokens_out": 100_000, "cost_usd": None}) + "\n"
        (self.home / "usage.jsonl").write_text(
            row("a", 1_000_000, 800_000, 100_000) + row("a", 1_500_000, 1_200_000, 150_000)  # turn 2: 500k in (400k cached), 50k out
            + old                                                                              # no cached count: all input at full price
            + row("u", 1_000_000, 0, 1_000_000, model="gpt-unknown")                           # not in the table: no $
            + row("n", 1_000_000, 0, 0, model=None)                                            # no model: the default one is unknown here
            + row("rr", 1_000_000, 1_000_000, 0, model=None))                                  # no model: the roster's, an estimate
        self.coteam("hire", "rr", "--role", "x", "--cli", "codex", "--model", "gpt-6.1-sol")
        out = self.coteam("usage").stdout
        self.assertRegex(out, r"rr +~\$ +0\.10 ")
        self.assertRegex(out, r"a +\$ +2\.22 ")   # 200k*2 + 800k*.1 + 100k*10 = 1.48, then 100k*2 + 400k*.1 + 50k*10 = 0.74 (per 1M)
        self.assertRegex(out, r"o +~\$ +3\.00 ")  # 1M*2 + 100k*10, an estimate
        self.assertRegex(out, r"u +\$ +0\.00 ")
        self.assertRegex(out, r"n +\$ +0\.00 ")
        self.assertRegex(out, r"TOTAL +~\$ +")
        self.assertNotRegex(out.split("\n")[0], "~")  # a's line: not an estimate
        # the dollar cap counts Codex: $5.32 reaches a $4 cap
        self.coteam("settings", "--cap-usd", "4")
        self.assertIn("(reached: $5.32 of $4.00)", self.coteam("usage").stdout)

    def test_usage_rehired_name_counts_each_session(self):
        # the same name rehired gets a new session: its running total starts again, so $5 then $6 is $11
        row = lambda c, sid: json.dumps({"member": "a", "cost_usd": c, "session": sid}) + "\n"  # noqa: E731
        (self.home / "usage.backfilled").touch()
        (self.home / "usage.jsonl").write_text(row(5.0, "s1") + row(6.0, "s2") + row(7.0, "s2") + row(5.5, "s1"))
        self.assertRegex(self.coteam("usage").stdout, r"a +\$ +12\.50 ")  # 5 + 6 + 1 + 0.5

    def test_usage_upgrade_keeps_live_session_total(self):
        # rows written before sessions were recorded: the same live session's next row must not count again
        row = lambda c, **k: json.dumps({"member": "a", "cost_usd": c, **k}) + "\n"  # noqa: E731
        (self.home / "usage.backfilled").touch()
        (self.home / "usage.jsonl").write_text(row(10.0) + row(12.0, session="S") + row(13.0, session="S"))
        self.assertRegex(self.coteam("usage").stdout, r"a +\$ +13\.00 ")


if __name__ == "__main__":
    unittest.main()
