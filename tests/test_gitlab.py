"""The GitLab plugin's program and calls: python3 tests/par.py -k test_gitlab."""
# Before you change this, read docs/dev/tests.md and docs/dev/plugins.md.
from base import *

H = "git.example.com"


class GitlabTest(CoteamTest):
    def setUp(self):
        super().setUp()
        self.gl, self.data = self.tmp / "gitlab", self.tmp / "gl-data"
        (self.gl / H).mkdir(parents=True)
        self.data.mkdir()
        self.put("user", {"username": "me"})
        self.mrs()
        env = {"COTEAM_GLAB": str(ROOT / "tests" / "fake_glab.py"), "FAKE_GLAB": str(self.gl)}
        self.env.update(env)
        patch = unittest.mock.patch.dict(os.environ, env)
        patch.start()
        self.addCleanup(patch.stop)
        self.mod, self.memo = self.program_module("gitlab"), {}

    def put(self, name, value, host=H):
        (self.gl / host).mkdir(exist_ok=True)
        (self.gl / host / f"{name}.json").write_text(json.dumps(value))

    def mode(self, text, host=H):
        (self.gl / host / "mode").write_text(text)

    def mr(self, iid, pipeline=None, status="mergeable", host=H, **fields):
        """A merge request of project 7: its single answer is written, its list entry returned. pipeline: (id, status)."""
        m = {"iid": iid, "project_id": 7, "title": f"Change {iid}", "web_url": f"https://{host}/shop/front/-/merge_requests/{iid}",
             "draft": False, "updated_at": "1", "user_notes_count": 0, "detailed_merge_status": status,
             "references": {"full": f"shop/front!{iid}"}, "author": {"username": "rhea", "name": "Rhea"},
             "description": "glpat-SECRET-description", **fields}
        head = {"id": pipeline[0], "status": pipeline[1], "project_id": 7} if pipeline else None
        self.put(f"projects_7_merge_requests_{iid}", {**m, "head_pipeline": head}, host)
        return m

    def mrs(self, mine=(), review=(), host=H):
        self.put("mine", list(mine), host)
        self.put("review", list(review), host)

    def notes(self, iid, *notes):
        """(id, author, system), newest first."""
        self.put(f"projects_7_merge_requests_{iid}_notes", [{"id": i, "author": {"username": a}, "system": s, "body": "glpat-SECRET-body"} for i, a, s in notes])

    def jobs(self, pipeline, *jobs):
        """(name, allow_failure)"""
        self.put(f"projects_7_pipelines_{pipeline}_jobs", [{"name": n, "allow_failure": a} for n, a in jobs])

    def poll(self):
        """One poll; returns the events it made as (kind, number)."""
        before = self.mod.read_state(str(self.data))["next"]
        self.mod.cycle(str(self.data), self.memo)
        return [(e["kind"], e["number"]) for e in self.mod.read_state(str(self.data))["events"] if e["id"] > before]

    def view(self):
        return self.mod.view(str(self.data))

    def seen(self):
        """What the page sends for a list that shows everything."""
        return self.mod.seen(str(self.data), {r["key"]: r["newest"] for r in self.view()["rows"]})

    def rows(self):
        return {r["number"]: r for r in self.view()["rows"]}

    def test_the_first_poll_only_remembers(self):
        self.jobs(5, ("rspec", False), ("lint", True))
        self.notes(1, (30, "tom", False), (20, "me", False))
        self.put("projects_7_merge_requests_1_approvals", {"approved_by": [{}, {}]})
        self.put("projects_7_merge_requests_2_reviewers", [{"user": {"username": "me"}, "state": "unreviewed"}])
        self.mrs([self.mr(1, (5, "failed"), "conflict", user_notes_count=2, title="Bad\ntitle\x1b")],
                 [self.mr(2, (6, "running"), web_url="https://elsewhere.example/x")])
        self.assertEqual(self.poll(), [])
        v = self.view()
        self.assertEqual((v["problem"], [(h["host"], h["ok"], h["why"], h["since"], bool(h["last"])) for h in v["hosts"]]),
                         (None, [(H, True, None, None, True)]))
        self.assertEqual(self.rows()[1], {
            "key": f"{H}/7!1", "host": H, "number": 1, "title": "Badtitle", "project": "shop/front",
            "url": f"https://{H}/shop/front/-/merge_requests/1", "mine": True, "author": None, "draft": False, "pipeline": "failed",
            "jobs": ["rspec"], "conflict": True, "ready": False, "approvals": 2, "review": False, "approved_by_me": False, "comments": 0, "newest": 0})
        r = self.rows()[2]
        self.assertEqual((r["mine"], r["author"], r["url"], r["pipeline"], r["review"], r["ready"]), (False, "Rhea", None, "running", True, True))
        for name in ("state.json", "marks.json"):
            path = self.data / name
            self.assertNotIn("glpat", path.read_text() if path.exists() else "")
        self.assertNotIn("SECRET", json.dumps(v))

    def test_each_event_once_and_not_again_after_a_restart(self):
        self.mrs([self.mr(1, (5, "running")), self.mr(2), self.mr(3, status="unchecked")])
        self.assertEqual(self.poll(), [])
        self.jobs(5, ("rspec", False), ("flaky", True))
        self.notes(2, (12, "tom", False), (11, "me", False), (10, "tom", True))
        self.put("projects_7_merge_requests_4_reviewers", [{"user": {"username": "me"}, "state": "unreviewed"}])
        self.mrs([self.mr(1, (5, "failed")), self.mr(2, user_notes_count=2, updated_at="2"), self.mr(3, status="conflict")], [self.mr(4)])
        self.assertEqual(self.poll(), [("pipeline", 1), ("comment", 2), ("conflict", 3), ("review", 4)])
        made = self.mod.read_state(str(self.data))["events"]
        self.assertEqual((made[0]["jobs"], made[1]["count"], made[3]["url"]), (["rspec"], 1, f"https://{H}/shop/front/-/merge_requests/4"))
        self.assertEqual((self.rows()[2]["comments"], self.rows()[1]["jobs"]), (1, ["rspec"]))
        self.assertEqual(self.poll(), [])
        self.memo.clear()  # the program started again
        self.assertEqual(self.poll(), [])
        # my own comment and GitLab's notes are no news; a reviewer asked a second time is
        self.notes(2, (14, "me", False), (13, "tom", True), (12, "tom", False))
        self.put("projects_7_merge_requests_4_reviewers", [{"user": {"username": "me"}, "state": "approved"}])
        self.mrs([self.mr(1, (5, "failed")), self.mr(2, user_notes_count=3, updated_at="3"), self.mr(3, status="conflict")], [self.mr(4, updated_at="2")])
        self.assertEqual(self.poll(), [])
        self.assertEqual((self.rows()[4]["review"], self.rows()[4]["approved_by_me"]), (False, True))
        self.put("projects_7_merge_requests_4_reviewers", [{"user": {"username": "me"}, "state": "unreviewed"}])
        self.mrs([self.mr(1, (5, "failed")), self.mr(2, user_notes_count=3, updated_at="3"), self.mr(3, status="conflict")], [self.mr(4, updated_at="3")])
        self.assertEqual(self.poll(), [("review", 4)])
        # the list was opened
        self.assertEqual(self.rows()[2]["comments"], 1)
        self.assertEqual(self.seen(), {})
        self.assertEqual(self.rows()[2]["comments"], 0)
        calls = (self.gl / "calls").read_text()
        self.assertEqual(calls.count("/pipelines/5/jobs"), 1)

    def test_a_failed_poll_forgets_nothing(self):
        self.jobs(5, ("rspec", False))
        self.mrs([self.mr(1, (5, "failed"), "conflict"), self.mr(2)])
        self.poll()
        rows = self.view()["rows"]
        self.mrs()  # not to be believed while the calls fail
        for mode in ("offline", "401"):
            self.mode(mode)
            self.assertEqual(self.poll(), [])
            v = self.view()
            self.assertEqual((v["rows"], v["hosts"][0]["ok"], v["hosts"][0]["why"], v["problem"]),
                             (rows, False, "login" if mode == "401" else "error", "login" if mode == "401" else None))
        since = v["hosts"][0]["since"]
        self.mode("")
        self.put("review", {"fail": 500})  # half of the lists answered
        self.assertEqual(self.poll(), [])
        v = self.view()
        self.assertEqual((v["rows"], v["hosts"][0]["why"], v["hosts"][0]["since"]), (rows, "error", since))
        self.mrs([self.mr(1, (5, "failed"), "conflict"), self.mr(2)])
        self.assertEqual(self.poll(), [])
        self.assertEqual([(h["ok"], h["since"]) for h in self.view()["hosts"]], [(True, None)])
        self.mrs([self.mr(2)])  # a good poll without it: merged or closed
        self.poll()
        self.assertEqual(sorted(self.rows()), [2])

    def test_pipelines_that_are_not_failures_and_one_that_fails_again(self):
        self.mrs([self.mr(1, (5, "running"))])
        self.poll()
        for status, group, shown in (("success", "success-with-warnings", "warnings"), ("canceled", "canceled", None),
                                     ("skipped", "skipped", None), ("success", "success", "passed")):
            m = self.mr(1, (5, status))
            self.put("projects_7_merge_requests_1", {**m, "head_pipeline": {"id": 5, "status": status, "detailed_status": {"group": group}}})
            self.mrs([m])
            self.assertEqual((self.poll(), self.rows()[1]["pipeline"]), ([], shown))
        self.jobs(5, ("rspec", False))
        for status, events in (("failed", [("pipeline", 1)]), ("failed", []), ("running", []), ("failed", [("pipeline", 1)])):
            self.mrs([self.mr(1, (5, status))])
            self.assertEqual(self.poll(), events)
        self.mrs([self.mr(1, (8, "failed"))])  # a new push; its jobs may not be read
        self.assertEqual((self.poll(), self.rows()[1]["jobs"]), ([("pipeline", 1)], []))

    def test_unchecked_between_two_conflicts_is_one_conflict(self):
        self.mrs([self.mr(1)])
        self.poll()
        made = []
        for status in ("conflict", "unchecked", "checking", "conflict", "mergeable", "conflict"):
            self.mrs([self.mr(1, status=status)])
            made.append(len(self.poll()))
        self.assertEqual(made, [1, 0, 0, 0, 0, 1])

    def test_a_draft_to_review_is_announced_when_it_is_no_draft(self):
        self.poll()
        self.put("projects_7_merge_requests_1_reviewers", [{"user": {"username": "me"}, "state": "unreviewed"}])
        self.mrs(review=[self.mr(1, draft=True)])
        self.assertEqual((self.poll(), self.rows()[1]["draft"], self.rows()[1]["review"]), ([], True, True))
        self.mrs(review=[self.mr(1, updated_at="2")])
        self.assertEqual(self.poll(), [("review", 1)])

    def comments(self):
        return [e["count"] for e in self.mod.read_state(str(self.data))["events"] if e["kind"] == "comment"]

    def test_a_comment_is_announced_however_the_count_and_the_calls_behave(self):
        def changed(updated, count):
            self.mrs([self.mr(1, user_notes_count=count, updated_at=updated)])

        self.put("projects_7_merge_requests_1_approvals", {"approved_by": []})
        self.notes(1, (10, "tom", False))
        changed("1", 1)
        self.poll()
        self.notes(1, (11, "tom", False))  # one deleted, one added
        changed("2", 1)
        self.assertEqual(self.poll(), [("comment", 1)])
        self.notes(1, *((i, "tom", False) for i in range(41, 11, -1)))
        changed("3", 30)
        self.assertEqual((self.poll(), self.comments()[-1], self.rows()[1]["comments"]), ([("comment", 1)], 30, 31))
        self.assertIn("/notes?sort=desc&per_page=100", (self.gl / "calls").read_text())
        # the call for the notes, then the one beside it, fails in the poll that sees the change
        for n, (name, answer) in enumerate((("notes", {"fail": 403}), ("notes", {"fail": 500}), ("notes", {}), ("approvals", {"fail": 404}))):
            self.notes(1, (50 + n, "tom", False))
            self.put("projects_7_merge_requests_1_approvals", {"approved_by": []})
            self.put(f"projects_7_merge_requests_1_{name}", answer)
            changed(str(4 + n), 31)
            first = self.poll()
            self.notes(1, (50 + n, "tom", False))
            self.put("projects_7_merge_requests_1_approvals", {"approved_by": [{}]})
            self.assertEqual((first + self.poll(), self.rows()[1]["approvals"]), ([("comment", 1)], 1), (name, answer))
        self.assertEqual(self.poll(), [])

    def test_one_that_leaves_both_lists_and_returns_announces_only_what_is_new(self):
        self.jobs(5, ("rspec", False))
        self.notes(1, (10, "tom", False))
        self.put("projects_7_merge_requests_1_approvals", {"approved_by": []})
        self.put("projects_7_merge_requests_2_reviewers", [{"user": {"username": "me"}, "state": "unreviewed"}])
        self.poll()
        mine, review = self.mr(1, (5, "failed"), "conflict", user_notes_count=1), self.mr(2)
        self.mrs([mine], [review])
        self.assertEqual(len(self.poll()), 4)
        self.seen()
        self.mrs()
        self.poll()
        self.assertEqual((self.view()["rows"], self.seen()), ([], {}))
        self.mrs([mine], [review])
        self.assertEqual(self.poll(), [("review", 2)])  # asked of me again
        self.assertEqual(self.rows()[1]["comments"], 0)
        for answer in ({}, {"message": "what"}, None):
            self.put("mine", answer)
            self.assertEqual((self.poll(), sorted(self.rows()), self.view()["hosts"][0]["why"]), ([], [1, 2], "error"))
        # only so many are remembered, the ones that left last
        self.mod.GONE_KEPT = 1
        self.mrs([mine])
        self.poll()
        self.mrs()
        self.poll()
        self.assertEqual(sorted(self.mod.read_state(str(self.data))["hosts"][H]["mrs"]), ["7!1"])

    def test_glab_failing_without_naming_a_host_keeps_the_hosts(self):
        self.mrs([self.mr(1)])
        self.poll()
        (self.gl / "auth-fails").touch()
        self.memo["due"] = 0  # an hour later
        self.poll()
        self.assertEqual(([h["host"] for h in self.view()["hosts"]], sorted(self.rows()), self.view()["problem"]), ([H], [1], None))
        self.mode("401")  # logged out for real
        self.poll()
        self.assertEqual(self.view()["problem"], "login")
        (self.gl / "auth-fails").unlink()
        self.mode("")
        self.put("user", {"username": "me"}, "git.other.example")
        self.mrs(host="git.other.example")
        self.poll()  # asked again at once, not in an hour
        self.assertEqual([h["host"] for h in self.view()["hosts"]], [H, "git.other.example"])

    def test_seen_marks_only_what_was_shown_and_never_moves_back(self):
        def comment(*ids):
            self.notes(1, *[(i, "tom", False) for i in sorted(ids, reverse=True)])
            self.mrs([self.mr(1, user_notes_count=len(ids), updated_at=str(max(ids)))])
            self.poll()
        self.mrs([self.mr(1)])
        self.poll()
        comment(10)
        shown = {r["key"]: r["newest"] for r in self.view()["rows"]}
        comment(10, 20)  # came between `state` and `seen`
        data, key = str(self.data), f"{H}/7!1"
        self.mod.seen(data, shown)
        self.assertEqual((shown, self.rows()[1]["comments"], self.rows()[1]["newest"]), ({key: 10}, 1, 20))
        self.mod.seen(data, {})  # a row that wasn't shown, as one of a host that isn't answering, is left as it was
        self.assertEqual(self.rows()[1]["comments"], 1)
        self.mod.seen(data, {key: 20})
        for junk in ({key: 5}, {key: "99"}, {key: True}, {"other": 99}, [1], None, "x"):
            self.assertEqual(self.mod.seen(data, junk), {})
        self.assertEqual(json.loads((self.data / "marks.json").read_text())["seen"], {key: 20})

    def test_saved_files_of_the_wrong_shape_count_as_missing(self):
        self.mrs([self.mr(1)])
        for text in ('{"hosts": [], "listed": 5, "events": {}, "next": "7", "problem": []}', "[]", "null", "{"):
            (self.data / "state.json").write_text(text)
            (self.data / "marks.json").write_text('{"seen": [], "announced": "1"}')
            self.memo.clear()
            self.assertEqual((self.poll(), sorted(self.rows())), ([], [1]), text)
            self.assertEqual((self.mod.events(str(self.data)), self.mod.seen(str(self.data), {})), ({"events": [], "more": 0}, {}))

    def test_hosts_on_their_own_and_what_is_missing(self):
        other = "gitlab"  # a name without a dot
        self.mrs([self.mr(1)])
        self.put("user", {"username": "me"}, other)
        self.mrs(host=other)
        self.mode("401", other)  # never logged in there: it is not the human's
        self.poll()
        self.assertEqual(([h["host"] for h in self.view()["hosts"]], self.view()["problem"]), ([H], None))
        self.mode("offline", other)
        self.poll()
        self.assertEqual([(h["host"], h["ok"], h["last"] is None) for h in self.view()["hosts"]], [(H, True, False), (other, False, True)])
        self.assertEqual(sorted(self.rows()), [1])
        self.mode("401")
        self.mode("401", other)
        self.poll()
        self.assertEqual(self.view()["problem"], "login")
        os.environ["COTEAM_GLAB"] = str(self.tmp / "nowhere")
        self.poll()
        self.assertEqual((self.view()["problem"], sorted(self.rows())), ("glab", [1]))

    def test_a_timeout_ends_the_poll_and_stopping_ends_glab(self):
        self.mrs([self.mr(1)])
        self.poll()
        self.mode("slow")
        self.mod.TIMEOUT = 1
        start = time.monotonic()
        self.assertEqual(self.poll(), [])
        self.assertLess(time.monotonic() - start, 10)
        self.assertEqual((self.view()["hosts"][0]["why"], sorted(self.rows())), ("error", [1]))
        (self.gl / "slow.pid").unlink()
        p = subprocess.Popen([sys.executable, "-I", str(ROOT / "plugins" / "gitlab" / "server.py"), "run"], stdin=subprocess.PIPE,
                             stderr=subprocess.DEVNULL, env=self.env, encoding="utf-8")
        self.addCleanup(lambda: (p.kill(), p.wait(), p.stdin.close()))
        p.stdin.write(json.dumps({"settings": {}, "data": str(self.data)}) + "\n")
        p.stdin.flush()
        self.wait_for(lambda: (self.gl / "slow.pid").exists() and (self.gl / "slow.pid").read_text(), "glab to be running")
        pid = int((self.gl / "slow.pid").read_text())
        p.stdin.close()
        self.assertEqual(p.wait(5), 0)
        self.wait_for(lambda: not self.alive(pid), "glab to end")

    def test_the_plugin_runs_under_coteam_and_hands_each_event_out_once(self):
        self.env["COTEAM_RUN_SECOND"] = "0.01"  # a poll every 1.2 s
        self.mrs([self.mr(i, (i, "running")) for i in range(1, 6)])
        self.background_api()
        it = self.plugins_api()[0]["gitlab"]
        self.assertEqual((it["error"], it["note"], it["shipped"], it["on"], it["parts"]), (None, None, True, False, ["page", "program"]))
        self.assertEqual(self.web("/api/plugin", {"id": "gitlab", "on": True})[0], 200)

        def call(name):
            code, _, body = self.call(name, plugin="gitlab")
            self.assertEqual(code, 200, body)
            return json.loads(body)

        self.wait_for(lambda: len(call("state")["rows"]) == 5, "the first poll")
        self.assertEqual(call("events"), {"events": [], "more": 0})
        for i in range(1, 6):
            self.jobs(i, ("rspec", False))
        self.mrs([self.mr(i, (i, "failed")) for i in range(1, 6)])
        data = self.root / "plugin-data" / "gitlab"
        self.wait_for(lambda: len(json.loads((data / "state.json").read_text())["events"]) == 5, "the failures")
        got = call("events")
        self.assertEqual(([e["number"] for e in got["events"]], got["more"]), ([1, 2, 3], 2))
        self.assertEqual(call("events"), {"events": [], "more": 0})
        self.assertEqual(call("seen"), {})
        self.assertEqual(data.stat().st_mode & 0o777, 0o700)
        # an hour old: not announced any more
        st = self.mod.read_state(str(data))
        st["events"].append({**st["events"][0], "id": 99, "ts": "2000-01-01T00:00:00+00:00"})
        st["next"] = 99
        self.mod.write(str(self.data), "state.json", st)
        self.assertEqual(self.mod.events(str(self.data)), {"events": got["events"], "more": 2})  # this folder had handed out none
        self.assertEqual(self.mod.events(str(self.data)), {"events": [], "more": 0})


class GitlabTitlesTest(GitlabTest):
    """The `titles` call: the titles of the merge requests a chat names."""

    def project(self, path, *iids, host=H, **fields):
        """A project's merge requests by number, as its list answers them."""
        self.put("projects_" + path.replace("/", "%2F") + "_merge_requests",
                 [{"iid": i, "title": f"Title {i}", "state": "opened", "draft": False, "author": {"username": "rhea", "name": "Rhea"},
                   "description": "glpat-SECRET-description", **fields} for i in iids], host)

    def titles(self, *refs, host=H):
        return self.mod.titles(str(self.data), {"refs": [f"{host}/{r}" for r in refs]})

    def read_of(self):
        """(host, path, numbers) of each list read by number."""
        calls = [line.split(" ", 1) for line in (self.gl / "calls").read_text().splitlines()]
        return [(h, p.split("/")[1], [int(n) for n in re.findall(r"iids\[\]=(\d+)", p)]) for h, p in calls if "iids[]" in p]

    def cache(self):
        return json.loads((self.data / "titles.json").read_text())

    def age(self, seconds):
        f = self.cache()
        for entry in f["refs"].values():
            entry["read"] -= seconds
        (self.data / "titles.json").write_text(json.dumps(f))

    def test_your_open_ones_come_from_the_list_and_the_rest_are_read_and_kept_for_their_time(self):
        self.mrs([self.mr(1, (5, "running"))])
        self.poll()
        self.project("shop/front", 2, title="Two\n\x1b<b>")
        self.project("shop/back.end/api", 3, state="merged", draft=True, author={"username": "ines"})
        got = self.titles("shop/front!1", "shop/front!2", "shop/front!9", "shop/back.end/api!3", "shop/front!2")
        rows = self.rows()
        self.assertEqual(got[f"{H}/shop/front!1"], {"state": "opened", **{k: rows[1][k] for k in self.mod.OWN}})
        self.assertEqual((got[f"{H}/shop/front!1"]["pipeline"], got[f"{H}/shop/front!1"]["approvals"]), ("running", 0))
        self.assertEqual(got[f"{H}/shop/front!2"], {"title": "Two<b>", "state": "opened", "draft": False, "author": "Rhea"})
        self.assertEqual(got[f"{H}/shop/back.end/api!3"], {"title": "Title 3", "state": "merged", "draft": True, "author": "ines"})
        self.assertIs(got[f"{H}/shop/front!9"], False)
        self.assertEqual(self.read_of(), [(H, "shop%2Ffront", [2, 9]), (H, "shop%2Fback.end%2Fapi", [3])])
        self.assertNotIn("SECRET", (self.data / "titles.json").read_text() + json.dumps(got))
        for seconds, asked in ((0, []), (901, [[2]]), (2700, [[2, 9]]), (86400, [[2, 9], [3]])):
            self.age(seconds)
            before = len(self.read_of())
            self.titles("shop/front!1", "shop/front!2", "shop/front!9", "shop/back.end/api!3")
            self.assertEqual([c[2] for c in self.read_of()[before:]], asked, seconds)

    def test_one_project_that_fails_hurts_no_other_and_marks_nothing_as_missing(self):
        self.poll()
        self.project("shop/front", 1)
        self.project("shop/docs", 2)
        kept = self.titles("shop/front!1")
        self.age(1000)
        self.mod.TITLES_TIMEOUT = 1
        for broken in ({"fail": 502}, {"fail": 401}, {"message": "no"}, ["x"], [{"iid": 1}]):
            self.put("projects_shop%2Ffront_merge_requests", broken)
            got = self.titles("shop/front!1", "shop/front!7", "shop/docs!2", "no/such!4")
            self.assertEqual((got[f"{H}/shop/front!1"], got[f"{H}/shop/front!7"]), (kept[f"{H}/shop/front!1"], None), broken)
            self.assertEqual((got[f"{H}/shop/docs!2"]["title"], got[f"{H}/no/such!4"]), ("Title 2", False), broken)  # 404: hidden or gone
            self.assertNotIn(f"{H}/shop/front!7", self.cache()["refs"], broken)
            (self.data / "titles.json").write_text(json.dumps({"refs": {k: v for k, v in self.cache()["refs"].items() if "front" in k}}))
        self.put("projects_shop%2Fdocs_merge_requests", {"fail": 403})
        self.assertIsNone(self.titles("shop/docs!2")[f"{H}/shop/docs!2"])

    def test_after_a_timeout_the_host_waits_and_other_hosts_are_read(self):
        other = "other.example.com"
        self.put("user", {"username": "me"}, other)
        self.mrs(host=other)
        self.poll()
        self.put("projects_shop%2Ffront_merge_requests", {"slow": True})
        self.project("shop/docs", 2)
        self.project("shop/docs", 3, host=other)
        self.mod.TITLES_TIMEOUT = 1
        refs = [f"{H}/shop/front!1", f"{H}/shop/docs!2", f"{other}/shop/docs!3"]
        got = self.mod.titles(str(self.data), {"refs": refs})
        self.assertEqual(([got[r] and got[r]["title"] for r in refs], [c[:2] for c in self.read_of()]),
                         ([None, None, "Title 3"], [(H, "shop%2Ffront"), (other, "shop%2Fdocs")]))
        self.assertEqual(list(self.cache()["refs"]), [f"{other}/shop/docs!3"])

    def test_with_glab_missing_nothing_is_asked_or_counted(self):
        self.poll()
        self.project("shop/front", 1, 2)
        kept = self.titles("shop/front!1")
        self.age(1000)
        os.environ["COTEAM_GLAB"] = str(self.tmp / "nowhere")
        self.poll()
        self.assertEqual(self.view()["problem"], "glab")
        calls = self.cache()["calls"]
        self.assertEqual(self.titles("shop/front!1", "shop/front!2"), {**kept, f"{H}/shop/front!2": None})
        self.assertEqual(self.cache()["calls"], calls)

    def test_only_a_logged_in_host_a_plain_path_and_a_number_reach_glab(self):
        self.put("user", {"username": "me"}, "other.example.com")
        self.mrs(host="other.example.com")
        self.mode("401", "other.example.com")  # listed, never logged in there
        self.poll()
        self.project("shop/front", 1)
        calls = (self.gl / "calls").read_text()
        bad = [f"{H}/shop/../admin!1", f"{H}/../..!1", f"{H}/shop/.!1", f"{H}/shop/front%2F..!1", f"{H}/shop/front?x=1!1", f"{H}/shop/fr ont!1",
               f"{H}/shop/front\n!1", f"{H}/shop/front!1\n", f"{H}/shop!1", f"{H}/shop//front!1", f"{H}/shop/front!0", f"{H}/shop/front!12345678",
               f"{H}/shop/front!1&x=2", f"{H}/shop/{'a' * 300}!1", f"{H}/:id/front!1", "evil.example.com/shop/front!1",
               "other.example.com/shop/front!1", "-x/shop/front!1", "shop/front!1", 5, None, ["x"]]
        self.assertEqual(self.mod.titles(str(self.data), {"refs": bad}), {})
        self.assertEqual((self.gl / "calls").read_text(), calls)
        self.mode("offline")
        self.poll()  # a host that isn't answering is not asked again here
        calls = (self.gl / "calls").read_text()
        self.assertEqual(self.titles("shop/front!1"), {f"{H}/shop/front!1": None})
        self.assertEqual((self.gl / "calls").read_text(), calls)
        for args in (None, {"refs": "x"}, []):
            with self.assertRaises(SystemExit):
                self.mod.titles(str(self.data), args)

    def test_the_limits(self):
        self.poll()
        self.project("shop/front", *range(1, 121))
        got = self.titles(*(f"shop/front!{i}" for i in range(1, 121)))
        self.assertEqual((len(got), [len(c[2]) for c in self.read_of()]), (100, [50, 50]))
        self.assertTrue(all(v["title"] for v in got.values()))
        f = self.cache()
        f["calls"] = [time.time()] * 59
        f["refs"] = {f"{H}/old/one!{i}": {"found": False, "read": time.time() - 5000 + i} for i in range(1, 2101)}
        (self.data / "titles.json").write_text(json.dumps(f))
        self.project("shop/docs", 2)
        got = self.titles("shop/front!1", "shop/docs!2", "old/one!5")  # one call is left in these ten minutes
        self.assertEqual(([v if v is None or v is False else v["title"] for v in got.values()], len(self.read_of())), (["Title 1", None, False], 3))
        kept = self.cache()["refs"]
        self.assertEqual((len(kept), f"{H}/old/one!101" in kept, f"{H}/old/one!102" in kept, f"{H}/shop/front!1" in kept), (2000, False, True, True))
        (self.data / "titles.json").write_text('{"refs": {"%s/shop/docs!2": 5}, "calls": ["x"]}' % H)
        self.assertEqual(self.titles("shop/docs!2")[f"{H}/shop/docs!2"]["title"], "Title 2")
        self.mod.TITLES_TIME = 0.5  # no time left: nothing is started
        self.assertEqual(self.titles("shop/front!3"), {f"{H}/shop/front!3": None})
        self.assertEqual(len(self.read_of()), 4)

    def test_the_call_runs_under_coteam(self):
        self.project("shop/front", 2)
        self.background_api()
        self.plugins_api()
        self.assertEqual(self.web("/api/plugin", {"id": "gitlab", "on": True})[0], 200)
        data = self.root / "plugin-data" / "gitlab"
        self.wait_for(lambda: (data / "state.json").exists() and self.mod.view(str(data))["hosts"], "the first poll")
        code, _, body = self.call("titles", {"refs": [f"{H}/shop/front!2"]}, plugin="gitlab")
        self.assertEqual(code, 200, body)
        self.assertEqual(json.loads(body)[f"{H}/shop/front!2"]["title"], "Title 2")


class GitlabPageTest(CoteamTest):
    """page.mjs in the whole page under node, with a fake `coteam` object."""

    def run_page(self, js):
        mjs = (ROOT / "plugins" / "gitlab" / "page.mjs").read_text().replace("export default function (coteam)", "const boot = function (coteam)").replace("export function", "function")
        return self.page(mjs + r"""
const log = [], on = {};
const row = (n, more) => ({ key: `h/1!${n}`, host: "h", number: n, title: `T${n} <b>x</b>`, project: "shop/storefront", url: `https://h/shop/storefront/-/merge_requests/${n}`,
  mine: true, author: null, draft: false, pipeline: null, jobs: [], conflict: false, comments: 0, ready: false, approvals: 0, review: false, approved_by_me: false, ...more });
const host = (name, ok = true) => ({ host: name, ok, why: ok ? null : "error", since: ok ? null : "2026-01-01T09:00:00Z", last: "2026-01-01T08:00:00Z" });
let state = { problem: null, hosts: [], rows: [] }, events = { events: [], more: 0 };
const chat = { team: "shop", member: "lead", topic: "", shown: true, writable: true }, mrs = { shop: [] };
const specs = [], lists = [], titles = []; let seeing, gone, named = refs => ({});
window.IntersectionObserver = class { constructor(f) { seeing = f; } observe(n) { lists.push(n); } disconnect() {} };
window.MutationObserver = class { constructor(f) { gone = f; } observe() {} disconnect() {} };
const coteam = { tokens: spec => specs.push(spec), chat: () => ({ ...chat }), links: async (kind, member, t) => { log.push(["links", kind, t, member]); return { links: mrs[t] || [] }; }, h, el, guard: f => async (...a) => f(...a), poll: f => f, add: (place, node) => { document.body.append(node); return node; },
  on: (e, f) => (on[e] ||= []).push(f), call: async (name, args) => { if (name === "titles") { titles.push(args.refs); return named(args.refs); } log.push(name); if (name === "seen") log.push(["shown", JSON.parse(JSON.stringify(args))]); return name === "state" ? JSON.parse(JSON.stringify(state)) : name === "events" ? events : {}; },
  teams: () => [{ id: "shop", name: "Shop", members: [{ name: "lead", display: "lead", state: "idle" }, { name: "front", display: "front", state: "working" }] }, { id: "docs", name: "Docs", members: [{ name: "writer", display: "writer", state: "idle" }] }],
  draft: (...a) => log.push(["draft", ...a]), notify: (...a) => log.push(["notify", ...a]) };
boot(coteam);
const q = s => document.querySelector(s), all = s => [...document.querySelectorAll(s)], btn = q(".gl"), panel = q(".glp");
const bar = () => [btn.className, btn.textContent];
const key = (k, at = document.activeElement) => at.dispatchEvent(new Event("keydown", { key: k, bubbles: true }));
const tick = async n => { for (let i = 0; i < n; i++) await Promise.all(on.tick.map(f => f())); };
const settle = () => fake.settle();
""" + js)

    def test_what_a_refresh_drew_is_seen_when_a_list_closes(self):
        out = self.run_page("""
const out = [], closed = async (at) => { log.length = 0; key("Escape", q(at)); await settle(); out.push(log.filter(x => x[0] === "shown" || x === "state")); };
state = { problem: null, hosts: [host("h")], rows: [] };
await tick(10); btn.click(); await settle(); await settle();
state.rows = [row(1, { comments: 1, newest: 3 })]; await tick(10); await closed(".glp");
// the chat's list
state.rows = [row(2)]; mrs.shop = [{ url: "https://h/shop/storefront/-/merge_requests/2", labels: [""] }];
await tick(10); await Promise.all((on.chat || []).map(f => f())); await settle(); q(".glhd").click(); await settle(); await settle();
state.rows = [row(2, { comments: 1, newest: 4 })]; await tick(10); await closed(".glhp");
return out;""")
        self.assertEqual(out, [[["shown", {"h/1!1": 3}], "state"], [["shown", {"h/1!2": 4}], "state"]])

    def test_which_merge_request_a_number_of_a_chat_means(self):
        out = self.run_page("""
const R = (n, path = "shop/storefront") => ({ host: "h", path, n: String(n) });
const got = (word, refs, rows = [], hosts = ["h"]) => { const r = meant(word, hosts, refs, rows); return r && [r.host, r.path, r.n, !!r.guess]; };
const main = [R(1), R(2), R(3), R(4), R(5, "shop/docs")];  // 4 of 5: 80 percent
return [
  got("!5", main), got("!1", main), got("!9", main), got("!1", [...main, R(1, "shop/docs")]),
  got("!9", [R(1), R(2), R(3), R(5, "shop/docs")]),  // 75 percent
  got("!9", [R(1), R(2)]), got("!9", [R(1), R(2)], [row(9)]), got("!9", [], [row(9), row(9, { project: "shop/docs" })]),
  got("!9", main, [row(9, { project: "shop/docs" })]), got("!9", null, [row(9)]),
  got("shop/app!7", main), got("shop/app!7", [R(7, "shop/app")], [], ["h", "g"]), got("shop/app!7", [], [], ["h", "g"]),
  got("https://g/a/b/-/merge_requests/3", null),
  // one path linked on two hosts: nobody can tell, whatever the order
  got("shop/app!7", [R(1, "shop/app"), { host: "g", path: "shop/app", n: "2" }], [], ["h", "g"]),
  got("shop/app!7", [{ host: "g", path: "shop/app", n: "2" }, R(1, "shop/app")], [], ["h", "g"])];""")
        main, open_ = ["h", "shop/storefront", "9", True], ["h", "shop/storefront", "9", True]
        self.assertEqual(out, [["h", "shop/docs", "5", False], ["h", "shop/storefront", "1", False], main, None,
                               None, None, open_, None, main, None,
                               ["h", "shop/app", "7", False], ["h", "shop/app", "7", False], None, ["g", "a/b", "3", False], None, None])

    def test_merge_requests_named_in_the_chat(self):
        out = self.run_page("""
const out = [], run = async () => { fake.run(); await settle(); }, mr = n => `https://h/shop/storefront/-/merge_requests/${n}`;
mrs.shop = [1, 2, 3].map(n => ({ url: mr(n), labels: [""] }));
state = { problem: null, hosts: [host("h"), { ...host("never", false), last: null }], rows: [row(2, { pipeline: "failed", jobs: ["lint"] })] }; await tick(10); await settle();
const spec = specs.at(-1), at = { team: "shop", member: "lead" };
out.push(["!1", "see !important", "5!3", "#482", "a/b!7"].map(x => (x.match(spec.pattern) || [""])[0]));
const nodes = ["!1", "!88", mr(1), "!2"].map(w => spec.draw(w, at)), other = spec.draw("!1", { team: "shop", member: "front" });
const list = spec.under(["!1", "!88", mr(1), "!2"], at);
document.body.append(...nodes, list);
const look = () => [nodes.map(n => [n.textContent, !!n.querySelector("a")]), [...list.querySelectorAll(".gk-row")].map(r => r.textContent)];
out.push(look(), !!other.querySelector("a"));
named = refs => Object.fromEntries(refs.map(r => [r, r.endsWith("!88") ? { title: "Dark <b>mode</b>", state: "opened", author: "tomas" } : { title: "Time slots", state: "merged", author: "ines" }]));
seeing([{ target: list, isIntersecting: true }]); await run(); await tick(2); await run();
out.push(titles.splice(0), look(), !!q(".gk-list b"));
// a link that appears later settles the guess
mrs.shop.push({ url: "https://h/shop/docs/-/merge_requests/88", labels: [""] }); await tick(1); await settle();
out.push(nodes[1].querySelector("a").getAttribute("href"), look()[1][1]);
const card = q(".gk-card"), a = nodes[0].querySelector("a");
a.dispatchEvent(new Event("pointerover", { bubbles: true })); await run();
out.push([card.hidden, card.textContent]);
a.remove(); gone(); out.push(card.hidden);
// your own, known from the call alone: "by you"; an author nobody knows: nothing
named = refs => Object.fromEntries(refs.map(r => [r, r.endsWith("!91") ? { title: "Mine", state: "opened", mine: true, author: null, jobs: [], comments: 0 } : { title: "Whose", state: "opened", author: null }]));
const two = spec.under([mr(91), mr(92)], at), ours = [mr(91), mr(92)].map(w => spec.draw(w, at)); document.body.append(two, ...ours);
seeing([{ target: two, isIntersecting: true }]); await run(); await settle();
for (const w of ours) { w.querySelector("a").dispatchEvent(new Event("pointerover", { bubbles: true })); await run(); out.push(card.textContent); }
on.off.forEach(f => f()); seeing([{ target: list, isIntersecting: true }]); titles.length = 0; await run(); out.push(titles.length);
return out;""")
        words, before, other, asked, after, markup, moved, row, card, hidden, own, nobody, off = out
        self.assertEqual(words, ["!1", "", "!3", "", "a/b!7"])  # core's edge rule takes "!3" of "5!3" away
        self.assertEqual(before, [[["!1", True], ["!88", False], ["!1", True], ["!2", True]],  # a guess is text until it is found
                                  ["!1…", "!2T2 <b>x</b>Pipeline failed"]])
        self.assertFalse(other)  # that chat's links are not read
        self.assertEqual(asked, [["h/shop/storefront!1", "h/shop/storefront!88"]])
        self.assertEqual(after, [[["!1", True], ["!88", True], ["!1", True], ["!2", True]],
                                 ["✓!1Time slotsMergedstorefront", "!88Dark <b>mode</b>Openprobably storefront", "!2T2 <b>x</b>Pipeline failedstorefront"]])
        self.assertFalse(markup)
        self.assertEqual(moved, "https://h/shop/docs/-/merge_requests/88")
        self.assertNotIn("probably", row)
        self.assertEqual(card[0], False)
        self.assertIn("!1shop/storefrontTime slots", card[1])
        self.assertTrue(hidden)
        self.assertIn("Open, by you", own)
        self.assertNotIn("by ", nobody.split("Whose")[1].split("No link")[0])
        self.assertEqual(off, 0)

    def test_a_title_says_what_its_mark_says_and_the_card_says_it_once(self):
        out = self.run_page("""
const out = [], run = async () => { fake.run(); await settle(); }, mr = n => `https://h/shop/storefront/-/merge_requests/${n}`;
mrs.shop = [1, 2, 3].map(n => ({ url: mr(n), labels: [""] }));
state = { problem: null, hosts: [host("h")], rows: [row(1, { draft: true, pipeline: "failed", jobs: ["lint"] }), row(2, { pipeline: "running" }),
  row(3, { pipeline: "failed" }), row(4, { draft: true }), row(5, { draft: true, conflict: true, pipeline: "passed" })] }; await tick(10); await settle();
const spec = specs.at(-1), at = { team: "shop", member: "lead" }, ws = ["!1", "!2", "!3", "!4", "!5"], nodes = ws.map(w => spec.draw(w, at)), list = spec.under(ws, at);
list.all = true; document.body.append(...nodes, list); seeing([{ target: list, isIntersecting: true }]); await run();
out.push([...list.querySelectorAll(".gk-row .s")].map(n => n.textContent));
for (const n of nodes) { n.querySelector("a").dispatchEvent(new Event("pointerover", { bubbles: true })); await run(); out.push(q(".gk-card .s").textContent); }
return out;""")
        self.assertEqual(out, [["Pipeline failed", "Pipeline running", "Pipeline failed", "Draft", "Conflict"],
                               "Pipeline failedlint", "Pipeline running", "Pipeline failed", "Draft", "Conflictpipeline passed"])

    def test_numbers_of_a_view_put_back_are_settled_without_a_request(self):
        out = self.run_page("""
const run = async () => { fake.run(); await settle(); }, mr = n => `https://h/shop/storefront/-/merge_requests/${n}`;
mrs.shop = [1, 2, 3].map(n => ({ url: mr(n), labels: [""] }));  // a main project: "!88" is a guess, text until found
state = { problem: null, hosts: [host("h")], rows: [] }; await tick(10); await settle();
const spec = specs.at(-1), at = { team: "shop", member: "lead" };
const kept = spec.draw("!88", at), list = spec.under(["!88"], at);  // label L1: drawn, then off screen
named = refs => Object.fromEntries(refs.map(r => [r, { title: "T", state: "opened" }]));
const other = spec.under(["!88"], at); document.body.append(other); seeing([{ target: other, isIntersecting: true }]); await run(); await tick(2); await run();  // All: the title arrives
const before = !!kept.querySelector("a");
other.remove(); document.body.append(kept, list); titles.length = 0; log.length = 0;
chat.topic = "l1"; await Promise.all(on.chat.map(f => f())); await run();
return [before, !!kept.querySelector("a"), titles.length, log.length];""")
        self.assertEqual(out, [False, True, 0, 0])

    def test_a_line_below_what_is_read_does_not_move_it(self):
        out = self.run_page("""
const run = async () => { fake.run(); await settle(); }, mr = n => `https://h/shop/storefront/-/merge_requests/${n}`;
mrs.shop = [1, 2, 3].map(n => ({ url: mr(n), labels: [""] }));
state = { problem: null, hosts: [host("h")], rows: [] }; await tick(10); await settle();
named = refs => Object.fromEntries(refs.map(r => [r, { title: "T", state: "opened" }]));
const logbox = document.getElementById("log") || document.body.appendChild(Object.assign(document.createElement("div"), { id: "log" }));
Object.assign(logbox, { scrollHeight: 2000, scrollTop: 300, clientHeight: 500 });
const long = logbox.appendChild(document.createElement("div")), next = logbox.appendChild(document.createElement("div"));
const list = specs.at(-1).under(["!88"], { team: "shop", member: "lead" }); long.append(list);
const grown = () => list.querySelector(".gk-row") ? 40 : 0;
logbox.getBoundingClientRect = () => ({ top: 0, bottom: 500 });
// a long message fills the view, its line comes at its end: the next message goes down, what is read stays
long.getBoundingClientRect = () => ({ top: -300, bottom: 400 + grown() });
next.getBoundingClientRect = () => ({ top: 400 + grown(), bottom: 450 + grown() });
seeing([{ target: list, isIntersecting: true }]); await run(); await tick(2); await run();
return [grown(), logbox.scrollTop];""")
        self.assertEqual(out, [40, 300])

    def test_another_chats_nodes_are_settled_before_its_links_are_read(self):
        out = self.run_page("""
const run = async () => { fake.run(); await settle(); }, mr = n => `https://h/shop/storefront/-/merge_requests/${n}`;
mrs.shop = [1, 2, 3].map(n => ({ url: mr(n), labels: [""] }));
state = { problem: null, hosts: [host("h")], rows: [] }; await tick(10); await settle();
const spec = specs.at(-1), at = { team: "shop", member: "lead" }, kept = spec.draw("!88", at);
named = refs => Object.fromEntries(refs.map(r => [r, { title: "T", state: "opened" }]));
const other = spec.under(["!88"], at); document.body.append(other); seeing([{ target: other, isIntersecting: true }]); await run(); await tick(2); await run();
other.remove(); chat.member = "front"; await Promise.all(on.chat.map(f => f())); await run();
document.body.append(kept); const before = !!kept.querySelector("a");
coteam.links = () => new Promise(() => {});  // the chat's links never come back
chat.member = "lead"; on.chat.forEach(f => f());
return [before, !!kept.querySelector("a")];""")
        self.assertEqual(out, [False, True])

    def test_the_pattern_reads_a_long_path_once(self):
        out = self.run_page("""
state = { problem: null, hosts: [host("h")], rows: [] }; await tick(10); await settle();
const re = new RegExp(specs.at(-1).pattern.source, "g"), hits = t => [...t.matchAll(re)].map(m => m[0]);
const long = ["a/".repeat(2e5), "a".repeat(4e5), "a./-".repeat(1e5), ("x/".repeat(8) + "y ").repeat(2e4)];
const t0 = Date.now(), found = long.map(t => hits(t).length);
// 400 KB each, linear: milliseconds. Read again from every place it is minutes, so the bound is far from both.
return [found, Date.now() - t0 < 5000, hits("see a/b/c!12, (x.y/z!3) and !4; a/b/c/d/e/f/g/h/i/j!5")];""")
        self.assertEqual(out, [[0, 0, 0, 0], True, ["a/b/c!12", "x.y/z!3", "!4", "!5"]])  # core's edge rule drops "!5" after "j"

    def test_a_guess_confirmed_drops_probably_and_and_more_keeps_the_focus(self):
        out = self.run_page("""
const out = [], run = async () => { fake.run(); await settle(); }, mr = n => `https://h/shop/storefront/-/merge_requests/${n}`;
mrs.shop = [1, 2, 3].map(n => ({ url: mr(n), labels: [""] }));
state = { problem: null, hosts: [host("h")], rows: [] }; await tick(10); await settle();
named = refs => Object.fromEntries(refs.map(r => [r, { title: "T", state: "opened" }]));
const spec = specs.at(-1), at = { team: "shop", member: "lead" }, six = [88, 89, 90, 91, 92, 93].map(n => "!" + n);
const node = spec.draw("!88", at), list = spec.under(six, at); document.body.append(node, list);
seeing([{ target: list, isIntersecting: true }]); await run(); await settle();
const a = node.querySelector("a"), card = q(".gk-card"), more = () => list.querySelector(".gk-more");
more().focus();
a.dispatchEvent(new Event("pointerover", { bubbles: true })); await run();
out.push(card.textContent.includes("probably"));
// the same links again: nothing is worked out anew
a.setAttribute("data-mark", "1"); await tick(1); await settle();
mrs.shop = [...mrs.shop, { url: mr(88), labels: [""] }]; await tick(1); await settle();
out.push([node.querySelector("a") === a, a.getAttribute("data-why"), card.hidden, card.textContent.includes("probably")]);
out.push([document.activeElement === more(), more().textContent]);
return out;""")
        self.assertEqual(out, [True, [True, None, False, False], [True, "and 2 more"]])

    def test_a_host_that_left_is_neither_linked_to_nor_asked(self):
        out = self.run_page("""
const out = [], run = async () => { fake.run(); await settle(); }, at = { team: "shop", member: "lead" };
const word = () => (specs.at(-1) && specs.at(-1).draw("a/b!3", at).querySelector("a")?.getAttribute("href")) || null;
state = { problem: null, hosts: [host("h")], rows: [] }; await tick(10); await settle(); out.push(word());
for (const s of [{ problem: null, hosts: [], rows: [] }, { problem: "glab", hosts: [{ ...host("new"), last: null }], rows: [] }]) { state = s; await tick(10); await settle(); out.push(word()); }
// the old host gone, the new one not answered yet: nothing is left to link to
const n = specs.length;
state = { problem: null, hosts: [{ ...host("new"), last: null }], rows: [] }; await tick(10); await settle();
out.push([specs.at(-1) === undefined, localStorage.getItem("coteam.gitlab")]);
// a number linked on a host that is not watched: a link, never asked about
state = { problem: null, hosts: [host("h")], rows: [] }; await tick(10);
mrs.shop = [{ url: "https://other/a/b/-/merge_requests/1", labels: [""] }]; await tick(1); await settle();
const node = specs.at(-1).draw("!1", at); document.body.append(node);
node.querySelector("a").dispatchEvent(new Event("pointerover", { bubbles: true })); await run(); await run();
out.push([q(".gk-card").textContent, titles.length]);
return out;""")
        href = "https://h/a/b/-/merge_requests/3"
        self.assertEqual(out[:3], [href, href, href])
        self.assertEqual(out[3], [True, '{"hosts":[]}'])
        self.assertIn("The title is not known. The link still opens it.", out[4][0])
        self.assertEqual(out[4][1], 0)

    def test_the_bar_says_what_waits(self):
        out = self.run_page("""
const out = [];
await settle(); out.push(bar());
for (const s of [
  { problem: "glab", hosts: [], rows: [] }, { problem: "login", hosts: [], rows: [] }, { problem: null, hosts: [host("h")], rows: [] },
  { problem: null, hosts: [host("h")], rows: [row(1)] }, { problem: null, hosts: [host("h")], rows: [row(1, { conflict: true }), row(2, { mine: false, review: true }), row(3, { comments: 2 })] },
  { problem: null, hosts: [host("h")], rows: [row(1, { pipeline: "failed" }), row(2, { conflict: true })] },
  { problem: null, hosts: [host("h", false)], rows: [row(1, { pipeline: "failed" })] },
  { problem: null, hosts: [host("h"), host("old", false)], rows: [row(1), row(2, { host: "old", pipeline: "failed" })] },
]) { state = s; await tick(10); out.push(bar()); }
return out;""")
        self.assertEqual(out[0], ["gl stale", "GitLab: …"])
        self.assertEqual(out[1:7], [["gl stale", "GitLab: glab not found"], ["gl stale", "GitLab: not logged in"], ["gl stale", "GitLab: no MRs"],
                                    ["gl ", "GitLab: 1 MR"], ["gl need", "GitLab: 3 MRs,3 need you"], ["gl fail", "GitLab: 2 MRs,1 failed"]])
        self.assertEqual(out[7][0], "gl stale")  # every host down: the last summary, muted, with its time
        self.assertRegex(out[7][1], r"^GitLab: 1 MR, 1 failed, as of ")
        self.assertEqual(out[8], ["gl ", "GitLab: 1 MR"])  # one host down: its rows are left out

    def test_the_list_is_text_and_links_from_url_only(self):
        first, still, hidden, back, after, injected = self.run_page("""
state = { problem: null, hosts: [host("h"), host("old", false)], rows: [row(1, { comments: 2 }), row(2, { url: null }), row(3, { host: "old" }), row(4, { url: "javascript:alert(1)" })] };
await tick(10); btn.click(); await settle();
const first = [all(".glr .ti").map(n => n.textContent), all(".glr a").map(a => [a.getAttribute("href"), a.getAttribute("rel"), a.getAttribute("target")]), all(".give").length,
  q(".glp .foot").textContent, log.filter(x => x === "seen").length];
// the comments that were new stay while the list is open, though the program has them as seen
state.rows[0].comments = 0; await tick(10);
const still = [q(".glr .s b").textContent, bar()[1]];
key("Escape"); await settle();
return [first, still, panel.hidden, document.activeElement === btn, bar()[1], !!q(".glp b b")];""")
        self.assertEqual(first[0], ["T1 <b>x</b>", "T2 <b>x</b>", "T4 <b>x</b>"])
        self.assertEqual(first[1], [["https://h/shop/storefront/-/merge_requests/1", "noopener noreferrer", "_blank"]])
        self.assertEqual(first[2], 1)  # no "Give to…" without a link
        self.assertIn("old is not answering since", first[3])
        self.assertEqual(first[4], 1)
        self.assertEqual(still, ["2 new comments", "GitLab: 3 MRs,1 need you"])
        self.assertEqual([hidden, back, after, injected], [True, True, "GitLab: 3 MRs", False])

    def test_give_to_drafts_our_words_and_at_most_five_clean_jobs(self):
        teams, members, back, filtered, drafts, closed, on_give, still_open, gone = self.run_page("""
state = { problem: null, hosts: [host("h")], rows: [row(7, { pipeline: "failed", jobs: ["rspec 2/4", "lint; rm -rf <x>", "x".repeat(99), "a", "b", "c"] })] };
await tick(10); btn.click(); await settle();
const steps = [];
q(".give").click();
steps.push(all(".opt").map(o => o.textContent));
key("Enter");  // the first team
steps.push(all(".opt").map(o => o.textContent));
key("Escape"); steps.push(all(".opt").length);  // back to the teams
const input = q(".glp input"); input.value = "fro"; input.oninput({ target: input });
steps.push([q(".glp input") === input, all(".opt").map(o => o.textContent)]);
key("Enter");
steps.push(log.filter(x => x[0] === "draft"), panel.hidden);
btn.click(); await settle(); q(".give").click(); key("Escape"); steps.push(document.activeElement === q(".give"), panel.hidden); key("Escape"); steps.push(panel.hidden);
return steps;""")
        self.assertEqual(teams, ["Shoplead, front ›", "Docs›"])
        self.assertEqual(members, ["‹ All teams", "lead", "frontworking: it waits in the queue"])
        self.assertEqual(back, 2)
        self.assertEqual(filtered, [True, ["frontShop"]])
        self.assertEqual(drafts, [["draft", "shop", "front", "Pipeline failed on https://h/shop/storefront/-/merge_requests/7 (jobs: rspec 2/4, lint rm -rf x, " + "x" * 60 + ", a, b)."]])
        self.assertEqual([closed, on_give, still_open, gone], [True, True, False, True])

    def test_events_every_tenth_tick_are_announced(self):
        out = self.run_page("""
events = { events: [{ kind: "pipeline", number: 5, project: "shop/storefront", title: "Fix", jobs: ["lint"] }, { kind: "comment", number: 6, project: "a/docs", title: "Guide", count: 2 }], more: 3 };
await tick(9); const before = log.filter(x => x === "events").length;
await tick(1);
return [before, log.filter(x => x[0] === "notify")];""")
        self.assertEqual(out, [0, [["notify", "GitLab: pipeline failed", "!5 storefront: Fix (lint)"], ["notify", "GitLab: 2 new comments, and 3 more", "!6 docs: Guide"]]])

    def test_a_hidden_tab_leaves_the_events_to_another_window_but_the_app_takes_them(self):
        out = self.run_page("""
const asked = () => log.filter(x => x === "events").length, out = [];
document.hidden = true; await tick(10); out.push(asked());
window.webkit = { messageHandlers: { notify: {} } }; await tick(10); out.push(asked());
delete window.webkit; document.hidden = false; await tick(10); out.push(asked());
return out;""")
        self.assertEqual(out, [0, 1, 2])

    def test_seen_takes_what_the_list_showed(self):
        out = self.run_page("""
state = { problem: null, hosts: [host("h"), host("old", false)], rows: [row(1, { comments: 1, newest: 10 }), row(2, { host: "old", comments: 1, newest: 30, key: "old/1!2" }), row(3, { newest: 0 })] };
await tick(10); btn.click(); await settle();
return log.filter(x => x[0] === "shown");""")
        self.assertEqual(out, [["shown", {"h/1!1": 10}]])

    def test_enter_goes_to_what_is_drawn_and_nobody_else(self):
        out = self.run_page("""
state = { problem: null, hosts: [host("h")], rows: [row(7)] };
let teams = coteam.teams(); coteam.teams = () => teams;
await tick(10); btn.click(); await settle(); q(".give").click();
const input = q(".glp input"); input.value = "l"; input.oninput({ target: input });  // Shop's lead is drawn first
const drawn = all(".opt").map(o => o.textContent), out = [drawn[0]];
teams = [{ ...teams[0], members: teams[0].members.slice(1) }, teams[1]];  // the lead is fired before Enter
key("Enter"); out.push(log.filter(x => x[0] === "draft").length, panel.hidden, all(".opt").map(o => o.textContent));
input.value = ""; input.oninput({ target: input }); key("Enter");  // into Shop
teams = [teams[1]]; key("Enter"); out.push(log.filter(x => x[0] === "draft").length, all(".opt").map(o => o.textContent));
return out;""")
        self.assertEqual(out[:3], ["leadShop", 0, False])
        self.assertNotIn("leadShop", out[3])
        self.assertEqual(out[4], 0)
        self.assertEqual(out[5], ["Docswriter ›"])

    def test_focus_stays_in_the_list_when_its_row_is_gone(self):
        out = self.run_page("""
state = { problem: null, hosts: [host("h")], rows: [row(1), row(2), row(3)] };
await tick(10); btn.click(); await settle();
const at = () => document.activeElement.getAttribute("data-k") || document.activeElement.className, out = [];
key("ArrowDown"); key("ArrowDown"); out.push(at());
state.rows = [row(1), row(2)]; await tick(10); out.push(at());
state.rows = []; await tick(10); out.push(document.activeElement === btn);
key("Escape"); out.push(panel.hidden);
return out;""")
        self.assertEqual(out, ["h/1!3", "h/1!2", True, True])

    def test_the_chip_counts_the_chats_merge_requests(self):
        out = self.run_page("""
const chip = q(".glhd"), pop = q(".glhp"), out = [];
const url = n => `https://h/shop/storefront/-/merge_requests/${n}`;
const see = () => [chip.hidden, chip.textContent];
const emit = async e => { await Promise.all((on[e] || []).map(f => f())); await settle(); };
state = { problem: null, hosts: [host("h")], rows: [row(1, { pipeline: "failed", newest: 5, comments: 1 }), row(2), row(3), row(4, { mine: false, review: true })] };
mrs.shop = [{ url: url(1), labels: ["a1"] }, { url: url(2), labels: [""] }, { url: url(4), labels: ["a1", ""] }, { url: url(9), labels: [""] }];
await settle(); await tick(10); await settle();
out.push(see());
chat.topic = "a1"; const asked = log.filter(x => x[0] === "links").length; await emit("chat");
out.push(see(), log.filter(x => x[0] === "links").length - asked);
chat.topic = ""; await emit("chat"); chip.click(); await settle();
out.push([pop.hidden, [...pop.querySelectorAll(".ti")].map(n => n.textContent), [...pop.querySelectorAll(".give")].map(b => b.textContent), pop.querySelectorAll("h3").length, log.filter(x => x[0] === "shown").length]);
chat.topic = "none"; await emit("chat"); out.push([pop.hidden, pop.querySelectorAll(".glr").length]);
key("Escape"); await settle(); out.push([pop.hidden, document.activeElement === chip]);
chip.click(); await settle(); pop.querySelector(".give").click(); await settle();
out.push([pop.hidden, log.filter(x => x[0] === "draft")]);
chip.click(); await settle(); chat.writable = false; await emit("members"); out.push(pop.querySelectorAll(".give").length);
chat.topic = "zz"; await emit("chat"); out.push([chip.hidden, pop.hidden]);
chat.topic = ""; chat.member = "front"; mrs.shop = [];
await emit("chat"); out.push(see());
return out;""")
        self.assertEqual(out[0], [False, "3 MRs,1 failed"])
        self.assertEqual(out[1:3], [[False, "2 MRs,1 failed"], 0])
        self.assertEqual(out[3], [False, ["T1 <b>x</b>", "T4 <b>x</b>", "T2 <b>x</b>"], ["Ask here"] * 3, 0, 1])
        self.assertEqual(out[4], [False, 2])
        self.assertEqual(out[5], [True, True])
        self.assertEqual(out[6][0], True)
        self.assertEqual(out[6][1][0][:3], ["draft", "shop", "lead"])
        self.assertEqual(out[7], 0)
        self.assertEqual(out[8], [True, True])
        self.assertEqual(out[9][0], True)

    def test_a_late_answer_for_another_chat_is_dropped(self):
        out = self.run_page("""
state = { problem: null, hosts: [host("h")], rows: [row(1)] };
let give; const asked = [];
coteam.links = async (kind, member) => { asked.push(member); return member === "lead" ? new Promise(r => { give = r; }) : { links: [] }; };
await settle(); await tick(10);
chat.member = "front"; await Promise.all(on.chat.map(f => f())); await settle();
give({ links: [{ url: "https://h/shop/storefront/-/merge_requests/1", labels: [""] }] }); await settle();
const late = q(".glhd").hidden;
chat.shown = false; const before = asked.length; await tick(3);
return [late, asked.length - before];""")
        self.assertEqual(out, [True, 0])

    def test_only_the_latest_read_of_a_chats_links_is_taken(self):
        out = self.run_page("""
state = { problem: null, hosts: [host("h")], rows: [row(1), row(2)] };
const gives = [];
coteam.links = async () => new Promise(r => gives.push(r));
const url = n => ({ url: `https://h/shop/storefront/-/merge_requests/${n}`, labels: [""] });
await settle(); await tick(10); await tick(1);
gives.at(-1)({ links: [url(1), url(2)] }); await settle();
gives.at(-2)({ links: [url(1)] }); await settle();
return q(".glhd").textContent;""")
        self.assertEqual(out, "2 MRs")

    def test_focus_returns_to_a_quiet_rows_hidden_button(self):
        out = self.run_page("""
// as page.css: a quiet row's button takes no focus unless the row has it
const proto = Object.getPrototypeOf(btn), real = proto.focus;
proto.focus = function (...a) { const li = this.classList.contains("give") && this.closest(".glr"); if (li && !li.classList.contains("act") && !li.contains(document.activeElement)) return; real.apply(this, a); };
state = { problem: null, hosts: [host("h")], rows: [row(1)] };
mrs.shop = [{ url: "https://h/shop/storefront/-/merge_requests/1", labels: [""] }];
const at = () => document.activeElement.getAttribute("data-k"), out = [];
const give = () => { q(".glp:not(.glhp) a").focus(); q(".glp:not(.glhp) .give").focus(); };
await settle(); await tick(10); await settle();
btn.click(); await settle(); give(); q(".glp:not(.glhp) .give").click(); key("Escape"); out.push(at(), panel.hidden);
key("Escape"); q(".glhd").click(); await settle(); q(".glhp a").focus(); q(".glhp .give").focus();
state.rows[0].title = "new"; await tick(10); await settle(); out.push(at());
return out;""")
        self.assertEqual(out, ["give h/1!1", False, "give h/1!1"])

    def test_escape_from_the_picker_of_a_gone_row_keeps_the_focus(self):
        out = self.run_page("""
state = { problem: null, hosts: [host("h")], rows: [row(1), row(2), row(3)] };
await settle(); await tick(10); btn.click(); await settle(); all(".glp .give")[1].click();
state.rows.splice(1, 1); await tick(10); key("Escape");
const out = [document.activeElement.getAttribute("data-k")];
key("Escape"); out.push(panel.hidden);
return out;""")
        self.assertEqual(out, ["h/1!3", True])


class ChatMrLinksTest(CoteamTest):
    """GET /api/mr-links/<member>: what the GitLab page matches against its own list."""

    MR = f"https://{H}/shop/front/-/merge_requests/"

    def test_the_links_of_a_chat_carry_the_labels_they_are_in_now(self):
        self.background_api()
        topic = self.new_topic()

        def links():
            return {x["url"]: x["labels"] for x in self.get_json("/api/mr-links/lead?team=main")["links"]}

        def answered():
            return [e for e in self.log("lead") if e["from"] == "lead" and e["kind"] == "msg"] if (self.home / "logs" / "lead.jsonl").exists() else []

        self.assertEqual(links(), {})
        self.assertEqual(self.post("/api/say", {"name": "lead", "text": f"look at {self.MR}1/diffs and {self.MR}2.", "topic": topic})[0], 200)
        self.wait_for(lambda: len(answered()) == 1, "the answer")
        self.assertEqual(links(), {f"{self.MR}1": [topic], f"{self.MR}2": [topic]})
        self.assertEqual(self.post("/api/say", {"name": "lead", "text": f"and {self.MR}2 once more"})[0], 200)
        self.wait_for(lambda: len(answered()) == 2, "the second answer")
        self.assertEqual(links(), {f"{self.MR}1": [topic], f"{self.MR}2": ["", topic]})
        turn = next(e["turn"] for e in self.log("lead") if e["from"] == "you")
        self.assertEqual(self.post("/api/move", {"name": "lead", "turn": turn, "topic": None})[0], 200)
        self.assertEqual(links()[f"{self.MR}1"], [""])
        self.assertEqual(self.post("/api/move", {"name": "lead", "turn": turn, "topic": topic})[0], 200)
        self.assertEqual(links()[f"{self.MR}1"], [topic])
        self.assertEqual(self.post("/api/topic", {"id": topic, "delete": True})[0], 200)
        self.assertEqual(links(), {f"{self.MR}1": [""], f"{self.MR}2": [""]})
        self.coteam("archive", "main")
        self.assertEqual(sorted(links()), [f"{self.MR}1", f"{self.MR}2"])

    def test_only_message_texts_are_searched_and_a_log_that_grows_or_is_written_anew_is_followed(self):
        mod = self.in_process()[0]
        log = self.home / "logs" / "rita.jsonl"  # nobody of that name now: a fired member's chat reads the same

        def line(text, kind="msg", **more):
            return json.dumps({"ts": "t", "from": "rita", "kind": kind, "text": text, **more}) + "\n"

        def found():
            return sorted(x["url"].removeprefix(self.MR) for x in mod.mr_links("rita")["links"])

        self.assertEqual(found(), [])
        port = f"https://{H}:8443/g/sub/my_app.web/-/merge_requests/7"
        log.write_text(line(f"[the MR]({self.MR}1/diffs), **{self.MR}2**, <{self.MR}3#note_5>") + line(f"смотри {self.MR}4?x=1.", "reply")
                       + line(f"{port}/pipelines; http://{H}/a/-/merge_requests/8 {self.MR}new https://{H}/a/-/issues/9")
                       + line(f"glab mr list: {self.MR}10", "tool") + line(f"{self.MR}11", "event") + line(f"{self.MR}12", "error")
                       + f"not json {self.MR}13\n" + line(f"{self.MR}14", extra=[1]) + line(f"{self.MR}5")[:-20])
        self.assertEqual(found(), ["1", "2", "3", "4", port])
        with open(log, "a") as f:
            f.write(line(f"{self.MR}5")[-20:] + line(f"{self.MR}6"))  # the line that was half written is whole now
        self.assertEqual(found(), ["1", "2", "3", "4", "5", "6", port])
        log.write_text(line(f"{self.MR}20"))  # cut short
        self.assertEqual(found(), ["20"])
        log.write_text(line("x" * 500) + line(f"{self.MR}21"))  # written anew, and longer
        self.assertEqual(found(), ["21"])
        log.unlink()
        log.symlink_to(self.tmp / "elsewhere")
        (self.tmp / "elsewhere").write_text(line(f"{self.MR}22"))
        self.assertEqual(found(), [])
