"""Spend, tokens, plan figures: python3 tests/par.py -k test_spend."""
# Before you change this, read docs/dev/tests.md and docs/dev/spend.md.
from base import *
from datetime import timedelta


class SpendTest(CoteamTest):
    def test_overview_relabels_stored_claude_limits(self):
        mod = load_coteam("coteam_mod3")
        mod.core.ROOT = self.root
        f = self.root / "limits.json"
        f.write_text(json.dumps({"claude": {"seven_day_overage_included": {"label": "seven day overage included", "used": 4, "resets": 9},
                                            "other": {"label": "kept"}, "bad": 3}}))  # saved before the label existed
        got = mod.overview()["limits"]["claude"]
        self.assertEqual((got["seven_day_overage_included"]["label"], got["other"]["label"], got["bad"]), ("Fable week", "kept", 3))
        self.assertEqual(got["seven_day_overage_included"]["model"], "fable")  # saved before the field existed too
        self.assertNotIn("model", got["other"])
        for junk in ('{"claude": 5}', "[1]", "{nope"):  # never crashes
            f.write_text(junk)
            mod.overview()

    def ts(self, days_ago=0):  # a row's time: that many days ago, at midday (local), so it is on that local day whatever the hour
        return (datetime.now().astimezone().replace(hour=12, minute=0, second=0, microsecond=0) - timedelta(days=days_ago)).isoformat(timespec="seconds")

    def ledger(self, *rows):
        (self.home / "usage.jsonl").write_text("".join(json.dumps(r) + "\n" for r in rows))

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

    def test_the_one_counting_rule_for_the_three_clis(self):
        mod = load_coteam("coteam_mod2")
        row = lambda cli, i, c, o, **k: {"cli": cli, "tokens_in": i, "tokens_cached": c, "tokens_out": o, **k}  # noqa: E731
        self.assertEqual(mod.row_tokens(row("claude", 1010, 1000, 50)), (60, 1000))  # cache reads are inside tokens_in
        self.assertEqual(mod.row_tokens(row("codex", 1010, 1000, 50)), (60, 1000))
        self.assertEqual(mod.row_tokens(row("agy", 10, 1000, 50)), (60, 1000))  # agy counts them beside the input
        self.assertEqual(mod.row_tokens({"cli": "claude", "tokens_in": 500, "tokens_out": 5}), (505, 0))  # an older Claude row: whole as new
        self.assertEqual(mod.row_tokens(row("codex", 100, 900, 0)), (0, 900))  # a cached figure over the input can't go negative
        self.assertEqual(mod.row_tokens({"cli": "claude"}), (0, 0))

    def test_token_days_by_local_calendar_day(self):
        mod = load_coteam("coteam_mod2")
        old = os.environ.get("TZ")
        self.addCleanup(lambda: ((os.environ.__setitem__("TZ", old) if old else os.environ.pop("TZ", None)), time.tzset()))
        os.environ["TZ"] = "Asia/Tokyo"  # UTC+9
        time.tzset()
        days = [datetime(2026, 12, 19).date(), datetime(2026, 12, 20).date()]
        row = lambda ts, n, **k: {"ts": ts, "cli": "claude", "model": "m", "member": "a", "tokens_in": n, "tokens_out": 0, **k}  # noqa: E731
        got = mod.token_days(days, [row("2026-12-19T14:59:00+00:00", 1),  # 23:59 on the 19th in Tokyo
                                    row("2026-12-19T15:01:00+00:00", 10),  # 00:01 on the 20th
                                    row("2026-12-19T15:01:00", 100),  # no zone: UTC, the same moment
                                    row("2026-12-18T14:59:00+00:00", 1000), row(None, 1000), row("junk", 1000), {**row("2026-12-19T15:01:00+00:00", 1000), "backfill": True}])
        self.assertEqual(got, [{"cli": "claude", "model": "m", "member": "a", "new": [1, 110], "cached": [0, 0]}])
        self.assertEqual(mod.token_days(days, [row("2026-12-01T00:00:00+00:00", 5)]), [])  # only groups with a turn in the days
        two = [row("2026-12-19T15:01:00+00:00", 5), row("2026-12-19T15:01:00+00:00", 7, model="n"), row("2026-12-19T15:01:00+00:00", 1, member="b", cli="agy", tokens_cached=9)]
        self.assertEqual(sorted((g["cli"], g["model"], g["member"], g["new"][1], g["cached"][1]) for g in mod.token_days(days, two)),
                         [("agy", "m", "b", 1, 9), ("claude", "m", "a", 5, 0), ("claude", "n", "a", 7, 0)])  # per cli, model and member

    def test_today_counts_new_tokens_of_every_member_and_cli(self):
        mod, _ = self.in_process()
        turn = lambda days_ago, n, **k: {"ts": self.ts(days_ago), "member": "a", "cli": "claude", "model": "m", "tokens_in": n, "tokens_cached": 0, "tokens_out": 0, **k}  # noqa: E731
        self.ledger(turn(0, 60), turn(1, 1_000_000), turn(0, 30, backfill=True), {"member": "a", "tokens_in": 1_000_000})  # only today's 60 count
        self.assertEqual(mod.day_tokens(mod.usage_rows()), 60)
        self.ledger(turn(0, 60), turn(0, 40, member="gone"))  # a fired member counts too
        self.assertEqual(mod.day_tokens(mod.usage_rows()), 100)
        self.ledger(turn(0, 0, cli="codex", tokens_in=5100, tokens_cached=5000, tokens_out=100), turn(0, 0, cli="agy", tokens_in=1, tokens_cached=9999, tokens_out=9))  # cache reads aren't counted
        self.assertEqual(mod.day_tokens(mod.usage_rows()), 210)

    def test_a_damaged_ledger_row_is_skipped_and_a_planted_link_reads_as_empty(self):
        mod, u = self.in_process()[0], self.home / "usage.jsonl"
        good = json.dumps({"ts": self.ts(), "member": "a", "cli": "claude", "tokens_in": 5, "tokens_out": 0})
        for bad in ("{broken", "[1, 2]", "7", '{"ts": 1}', "[" * 100000, '{"member": "a", "tokens_out": -30}', '{"member": "a", "tokens_in": "9"}',
                    '{"member": "a", "tokens_cached": true}', '{"member": "a", "tokens_in": NaN}',
                    '{"member": "a", "turns": null}', '{"member": "a", "turns": "2"}'):  # not JSON, or JSON that isn't a row
            u.write_text(good + "\n" + bad + "\n" + good + "\n")
            self.assertEqual(len(mod.usage_rows()), 2, bad[:20])
        ledger = self.tmp / "ledger"
        ledger.write_text(good + "\n")
        u.unlink()
        u.symlink_to(ledger)  # planted: not followed
        self.assertEqual(mod.usage_rows(), [])
        self.assertIn("TOTAL", self.coteam("usage").stdout)

    def test_legacy_codex_cache_reads_dont_land_on_today(self):
        mod, _ = self.in_process()
        row = lambda days_ago, i, c: {"ts": self.ts(days_ago), "member": "a", "cli": "codex", "session": "s", "model": "m", "tokens_in": i, "tokens_out": 10,  # noqa: E731
                                      **({"tokens_cached": c} if c is not None else {})}
        # yesterday's row has no cache field; today's running total holds cache reads from before: its figure isn't a turn's own
        self.ledger(row(1, 1000, None), row(0, 1600, 1500), row(0, 2200, 2000))
        got = [mod.row_tokens(u) for u in mod.usage_rows()]
        self.assertEqual(got, [(1010, 0), (600, 0), (100, 500)])  # the first cached figure counts whole as new; the next is exact

    def test_resume_keeps_going_after_a_member_that_cant_be_started(self):
        # resume() is a sweep: one failing kick must not strand the members after it
        mod, _ = self.in_process()
        self.coteam("hire", "ann", "--role", "x")
        self.coteam("hire", "bob", "--role", "x")
        kicked = []

        def kick(name):
            if name == "ann":
                raise OSError("no drainer")
            kicked.append(name)
        queued = lambda name: name in ("ann", "bob")  # noqa: E731
        with unittest.mock.patch.object(sys.modules["coteam_lib.stop"], "kick", kick), unittest.mock.patch.object(sys.modules["coteam_lib.stop"], "queued", queued):
            mod.resume()
        self.assertEqual(kicked, ["bob"])

    def test_a_models_alias_and_its_id_are_one_row(self):
        mod, _ = self.in_process()
        day = mod.datetime.now().astimezone().date()
        row = lambda model, n, **k: {"ts": self.ts(), "member": "a", "cli": "claude", "model": model, "tokens_in": n, "tokens_out": 0, **k}  # noqa: E731
        got = mod.token_days([day], [row("opus", 100), row("claude-opus-5-5", 50, tokens_cached=20), row("opus[1m]", 7), row("claude-opus-5-5[1m]", 3),
                                     row("fable-5-2", 1), row(None, 2), row("other", 4)])
        self.assertEqual({g["model"]: (g["new"], g["cached"]) for g in got},
                         {"claude-opus-5-5": ([100 + 30], [20]), "claude-opus-5-5[1m]": ([10], [0]), "fable-5-2": ([1], [0]), None: ([2], [0]), "other": ([4], [0])})
        self.ledger(row("sonnet", 5), row("claude-sonnet-5-5", 6, tokens_cached=0))
        self.assertRegex(self.coteam("usage").stdout, r"claude-sonnet-5-5 +a +11 \(\+0 cached\)")  # one line in `coteam usage` too

    def test_overview_has_the_days_and_the_tokens(self):
        mod, _ = self.in_process()
        self.ledger({"ts": self.ts(), "member": "lead", "cli": "claude", "model": "claude-x", "tokens_in": 1010, "tokens_cached": 1000, "tokens_out": 50, "turns": 1},
                    {"ts": self.ts(2), "member": "lead", "cli": "claude", "model": "claude-x", "tokens_in": 100, "tokens_out": 0},
                    {"ts": self.ts(9), "member": "lead", "cli": "claude", "model": "claude-x", "tokens_in": 100, "tokens_out": 0})  # outside the 7 days
        got = mod.overview()
        self.assertEqual(len(got["days"]), 7)
        self.assertEqual(got["days"][-1], datetime.now().astimezone().date().isoformat())
        self.assertEqual(got["tokens"], [{"cli": "claude", "model": "claude-x", "member": "lead", "team": "main", "new": [0, 0, 0, 0, 100, 0, 60], "cached": [0, 0, 0, 0, 0, 0, 1000]}])
        team = next(t for t in got["teams"] if t["id"] == "main")
        self.assertEqual(team["day_tokens"], 60)
        self.assertNotIn("cap_day", team)  # the team limit is gone
        self.assertNotIn("over", team)
        self.ledger()
        self.assertEqual(mod.overview()["tokens"], [])
        (self.home / "usage.jsonl").unlink()
        (self.home / "usage.jsonl").symlink_to(self.tmp / "nowhere")  # unreadable: no tokens, no error
        self.assertEqual(next(t for t in mod.overview()["teams"] if t["id"] == "main")["day_tokens"], 0)

    def test_usage_prints_tokens_by_model_and_member_and_all_time(self):
        self.ledger({"ts": self.ts(), "member": "ann", "cli": "claude", "model": "claude-x", "tokens_in": 1010, "tokens_cached": 1000, "tokens_out": 50, "turns": 1},
                    {"ts": self.ts(3), "member": "ann", "cli": "claude", "model": None, "tokens_in": 500, "tokens_out": 5, "turns": 1},
                    {"ts": self.ts(30), "member": "ann", "cli": "codex", "model": "gpt-x", "tokens_in": 100, "tokens_out": 0, "turns": 1})
        out = self.coteam("usage").stdout
        self.assertRegex(out, r"claude-x +ann +60 \(\+1,000 cached\) +60 \(\+1,000 cached\)")
        self.assertRegex(out, r"model not recorded +ann +0 \(\+0 cached\) +505 \(\+0 cached\)")
        self.assertRegex(out, r"TOTAL +60 \(\+1,000 cached\) +565 \(\+1,000 cached\)")
        self.assertIn("all time: 665 new tokens (+1,000 cached), 3 turns", out)
        self.assertNotIn("daily limit", out)

    def test_usage_codex_tokens_are_running_totals(self):
        # codex's tokens are the session's running total (claude's are per turn): a turn counts the rise, a lower figure whole
        row = lambda m, i, o, cli="codex", sid="s": json.dumps({"member": m, "cli": cli, "session": sid, "tokens_in": i, "tokens_out": o}) + "\n"  # noqa: E731
        (self.home / "usage.jsonl").write_text(row("c", 100, 10) + row("c", 250, 30) + row("c", 400, 35)  # 400 / 35
                                               + row("c", 50, 5, sid="t") + row("c", 70, 6, sid="t")  # new session: 70 / 6
                                               + row("k", 5, 1, "claude") + row("k", 5, 1, "claude"))  # claude: per turn
        by = lambda: self.sums(self.in_process()[0])  # noqa: E731
        self.assertEqual([(by()[m]["tokens_in"], by()[m]["tokens_out"]) for m in "ck"], [(470, 41), (10, 2)])
        # a session-less row's figure carries into the first row with a session; a backfill is whole and joins the baseline
        (self.home / "usage.jsonl").write_text(row("d", 100, 0, sid=None) + row("d", 150, 0, sid="S") + row("d", 200, 0, sid="S")
                                               + row("e", 100, 0) + json.dumps({"member": "e", "cli": "codex", "session": "s", "tokens_in": 50, "backfill": True}) + "\n" + row("e", 200, 0))
        self.assertEqual((by()["d"]["tokens_in"], by()["e"]["tokens_in"]), (200, 200))

    def test_claude_rows_have_the_real_model_and_their_cache_reads(self):
        self.coteam("hire", "ann", "--role", "x")  # no model set: the roster says null
        self.coteam("say", "ann", "hello")
        self.wait_idle("ann")
        row = [json.loads(x) for x in (self.home / "usage.jsonl").read_text().splitlines() if '"ann"' in x][-1]
        self.assertEqual(json.loads((self.home / "roster.json").read_text())["ann"]["model"], None)
        self.assertEqual(row["model"], "claude-default")  # modelUsage's, the helper model with fewer output tokens ignored
        self.assertEqual((row["tokens_in"], row["tokens_cached"], row["tokens_out"]), (1010, 1000, 50))  # the cache reads are inside tokens_in

    def test_usage_rehired_name_counts_each_session(self):
        # the same name rehired gets a new session: its running total starts again, so 500 then 600 is 1,100
        row = lambda n, sid: json.dumps({"member": "a", "cli": "codex", "tokens_in": n, "session": sid}) + "\n"  # noqa: E731
        (self.home / "usage.backfilled").touch()
        (self.home / "usage.jsonl").write_text(row(500, "s1") + row(600, "s2") + row(700, "s2") + row(550, "s1"))
        self.assertEqual(self.sums(self.in_process()[0])["a"]["tokens_in"], 1250)  # 500 + 600 + 100 + 50

    def test_usage_upgrade_keeps_live_session_total(self):
        # rows written before sessions were recorded: the same live session's next row must not count again
        row = lambda n, **k: json.dumps({"member": "a", "cli": "codex", "tokens_in": n, **k}) + "\n"  # noqa: E731
        (self.home / "usage.backfilled").touch()
        (self.home / "usage.jsonl").write_text(row(1000) + row(1200, session="S") + row(1300, session="S"))
        self.assertEqual(self.sums(self.in_process()[0])["a"]["tokens_in"], 1300)


if __name__ == "__main__":
    unittest.main()
