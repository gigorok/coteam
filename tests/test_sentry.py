"""The Sentry plugin's program and calls: python3 tests/par.py -k test_sentry."""
# Before you change this, read docs/dev/tests.md and docs/dev/plugins.md.
from base import *

HOST = "sentry.example.com"
SECRETS = ("SECRET", "@shop.example")


def stamp(ago=0):
    return datetime.fromtimestamp(time.time() - ago, timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.%fZ")


def issue(number, project="1", ago=300, level="error", status="unresolved", **fields):
    """An issue as Sentry answers it, with everything a plugin must not keep."""
    return {"id": str(number), "shortId": f"SHOP-{number}", "title": f"Error {number}", "level": level, "status": status,
            "project": {"id": project, "slug": {"1": "shop-api", "2": "shop-web"}.get(project, "pay")}, "count": "12", "userCount": 3,
            "firstSeen": stamp(ago), "lastSeen": stamp(ago / 2), "permalink": f"https://{HOST}/organizations/shop/issues/{number}/",
            "assignedTo": {"name": "Rhea", "email": "rhea@shop.example", "type": "user"}, "isUnhandled": True,
            "culprit": "SECRET-culprit", "metadata": {"value": "SECRET-metadata"}, "annotations": ["SECRET-note"], **fields}


def act(number, what, about, ago=60, release="4.2.1"):
    return {"id": str(number), "type": what, "dateCreated": stamp(ago), "issue": about, "user": {"email": "ines@shop.example"},
            "data": {"version": release, "text": "SECRET-comment", "assigneeEmail": "ines@shop.example"}}


class SentryTest(CoteamTest):
    def setUp(self):
        super().setUp()
        self.fake, self.data = self.tmp / "sentry", self.tmp / "se-data"
        self.fake.mkdir()
        self.data.mkdir()
        self.put("orgs", ["shop"])
        self.put("projects_shop", [{"id": i, "slug": s, "name": n, "isMember": i != "3", "team": {"email": "team@shop.example"}}
                                   for i, s, n in (("1", "shop-api", "Shop API"), ("2", "shop-web", "Storefront"), ("3", "pay", "Pay"))])
        env = {"COTEAM_SENTRY": str(ROOT / "tests" / "fake_sentry.py"), "FAKE_SENTRY": str(self.fake)}
        self.env.update(env)
        patch = unittest.mock.patch.dict(os.environ, {**env, "SENTRY_ORG": "other", "SENTRY_PROJECT": "x", "SENTRY_DSN": "https://SECRET@x/1"})
        patch.start()
        self.addCleanup(patch.stop)
        self.mod, self.memo = self.program_module("sentry"), {}

    def put(self, name, value):
        (self.fake / f"{name}.json").write_text(json.dumps(value))

    def mode(self, text):
        (self.fake / "mode").write_text(text)

    def feed(self, *entries):
        """The activity feed, given oldest first."""
        self.put("activity_shop", list(entries)[::-1])

    def choose(self, *numbers):
        return self.mod.choose(str(self.data), {"projects": [f"shop/{n}" for n in numbers]})

    def poll(self):
        """One poll; returns the events it made as (kind, id)."""
        before = self.mod.read_state(str(self.data))["next"]
        self.mod.cycle(str(self.data), self.memo)
        return [(e["kind"], e["id"]) for e in self.mod.read_state(str(self.data))["events"] if e["n"] > before]

    def view(self):
        return self.mod.view(str(self.data))

    def rows(self):
        return {r["id"]: r for r in self.view()["rows"]}

    def events(self):
        return self.mod.events(str(self.data))

    def seen(self):
        return self.mod.seen(str(self.data), {r["id"]: r["newest"] for r in self.view()["rows"] if r["unread"]})

    def asked(self):
        return [json.loads(line) for line in (self.fake / "calls").read_text().splitlines()]

    def watching(self, *numbers):
        """Projects listed and chosen, the first poll with them done."""
        self.poll()
        self.choose(*(numbers or (1,)))
        self.assertEqual(self.poll(), [])

    def test_nothing_but_the_projects_is_read_before_a_choice(self):
        self.put("new_shop", [issue(1)])
        self.feed(act(10, "set_regression", issue(1)))
        self.assertEqual(self.poll(), [])
        self.poll()
        self.assertEqual([c["args"][:2] for c in self.asked()], [["org", "list"], ["project", "list"]])
        for c in self.asked():
            self.assertLessEqual({"SENTRY_CLI_NO_TELEMETRY": "1", "SENTRY_CLI_NO_UPDATE_CHECK": "1", "SENTRY_NO_CACHE": "1",
                                  "SENTRY_LOG_LEVEL": "error"}.items(), c["env"].items())
            self.assertFalse({"SENTRY_ORG", "SENTRY_PROJECT", "SENTRY_DSN"} & set(c["env"]))
            self.assertEqual(Path(c["cwd"]).resolve(), self.data.resolve())
        v = self.view()
        self.assertEqual((v["problem"], v["ok"], v["rows"], v["host"]), ("choose", True, [], None))
        self.assertEqual([(p["id"], p["slug"], p["name"], p["member"], p["chosen"], p["gone"]) for p in v["projects"]],
                         [("shop/1", "shop-api", "Shop API", True, False, False), ("shop/2", "shop-web", "Storefront", True, False, False),
                          ("shop/3", "pay", "Pay", False, False, False)])
        self.assertEqual(self.events(), {"events": [], "many": None})

    def test_the_first_poll_and_a_new_tick_only_record(self):
        old = issue(2, ago=9 * 86400)
        self.put("new_shop", [issue(1), issue(5, "2")])
        self.put("mine_shop", [issue(3, ago=5 * 86400)])
        self.feed(act(10, "set_regression", old, ago=600), act(11, "set_regression", issue(6, "2", ago=9 * 86400), ago=600))
        self.watching(1)
        rows = self.rows()
        self.assertEqual({k: (r["group"], r["unread"]) for k, r in rows.items()},
                         {"shop/1": ("new", False), "shop/2": ("came", False), "shop/3": ("assigned", False)})
        self.assertEqual((rows["shop/2"]["came"]["release"], self.view()["host"]), ("4.2.1", HOST))
        self.choose(1, 2)
        self.assertEqual(self.poll(), [])
        self.assertEqual(sorted((k, r["unread"]) for k, r in self.rows().items()),
                         [(f"shop/{n}", False) for n in (1, 2, 3, 5, 6)])
        # a regression from before the tick is not announced, however late the feed brings it
        self.feed(act(12, "set_regression", issue(7, "2", ago=9 * 86400), ago=600))
        self.assertEqual(self.poll(), [])
        self.assertTrue(self.rows()["shop/7"]["unread"])

    def test_each_once_not_again_after_a_restart_and_a_resolved_one_leaves(self):
        self.watching()
        new, back = issue(1, ago=0), issue(2, ago=9 * 86400)
        self.put("new_shop", [new])
        self.feed(act(10, "set_regression", back, ago=0))
        self.assertEqual(self.poll(), [("came", "shop/2"), ("new", "shop/1")])
        rows = self.rows()
        self.assertEqual((rows["shop/1"]["group"], rows["shop/1"]["unread"], rows["shop/2"]["group"]), ("new", True, "came"))
        self.assertEqual({k: rows["shop/1"][k] for k in ("short", "title", "project", "level", "unhandled", "events", "users", "assignee", "url")},
                         {"short": "SHOP-1", "title": "Error 1", "project": "shop-api", "level": "error", "unhandled": True, "events": 12,
                          "users": 3, "assignee": "Rhea", "url": f"https://{HOST}/organizations/shop/issues/1/"})
        self.assertEqual(self.poll(), [])
        self.memo.clear()  # the program started again
        self.assertEqual(self.poll(), [])
        got = self.events()
        self.assertEqual([(e["kind"], e["short"], e["project"]) for e in got["events"]], [("came", "SHOP-2", "shop-api"), ("new", "SHOP-1", "shop-api")])
        self.assertEqual(self.events(), {"events": [], "many": None})
        self.feed(act(10, "set_regression", back), act(11, "set_resolved", {**back, "status": "resolved"}))
        self.put("new_shop", [])  # the new one was ignored
        self.assertEqual(self.poll(), [])
        self.assertEqual(self.view()["rows"], [])
        self.put("new_shop", [new])  # unignored: known, so not new again
        self.assertEqual(self.poll(), [])
        self.assertEqual(list(self.rows()), ["shop/1"])
        self.feed(act(12, "set_regression", back, ago=0))
        self.assertEqual(self.poll(), [("came", "shop/2")])

    def test_only_chosen_projects_are_asked_and_shown(self):
        self.put("new_shop", [issue(1), issue(2, "2"), issue(3, "3")])
        self.feed(act(10, "set_regression", issue(4, "3", ago=9 * 86400)))
        self.watching(1, 2)
        self.assertEqual(sorted(self.rows()), ["shop/1", "shop/2"])
        for c in self.asked():
            if c["args"][0] == "api" and "/issues/" in c["args"][1]:
                self.assertEqual(re.findall(r"project=(\d+)", c["args"][1]), ["1", "2"])
        v = self.choose(2)  # at once, before the next poll
        self.assertEqual(([r["id"] for r in v["rows"]], [p["chosen"] for p in v["projects"]]), (["shop/2"], [False, True, False]))
        self.poll()
        self.assertEqual(sorted(self.mod.read_state(str(self.data))["issues"]), ["shop/2"])
        self.put("projects_shop", [{"id": "1", "slug": "shop-api", "name": "Shop API"}])  # the ticked one is gone from the server
        self.memo.clear()
        self.poll()
        gone = [p for p in self.view()["projects"] if p["gone"]]
        self.assertEqual([(p["id"], p["slug"], p["chosen"]) for p in gone], [("shop/2", "shop-web", True)])
        self.assertEqual(self.choose(2, 9)["projects"][-1]["id"], "shop/2")  # it can stay ticked; an unknown one is dropped
        self.assertEqual(self.choose()["problem"], "choose")
        for args in (None, {"projects": "shop/1"}, []):
            with self.assertRaises(SystemExit):
                self.mod.choose(str(self.data), args)

    def test_three_groups_one_row_in_one_and_when_a_row_leaves(self):
        both = issue(1, ago=600)  # new, came back and assigned to you: one row
        self.put("new_shop", [both, issue(2, ago=3600)])
        self.put("mine_shop", [both, issue(3, ago=40 * 86400)])
        self.feed(act(10, "set_regression", both), act(11, "set_regression", issue(4, ago=30 * 86400)),
                  act(12, "set_regression", issue(5, ago=30 * 86400), ago=6 * 86400))
        self.watching()
        v = self.view()
        self.assertEqual([(r["id"], r["group"], r["new"], bool(r["came"])) for r in v["rows"]],
                         [("shop/1", "assigned", True, True), ("shop/3", "assigned", False, False), ("shop/4", "came", False, True),
                          ("shop/5", "came", False, True), ("shop/2", "new", True, False)])
        self.assertEqual(v["groups"], {g: {"count": n, "more": False} for g, n in (("assigned", 2), ("came", 2), ("new", 1))})
        real = time.time()
        with unittest.mock.patch.object(self.mod.time, "time", lambda: real + 2 * 86400):
            self.assertEqual([r["id"] for r in self.view()["rows"]], ["shop/1", "shop/3", "shop/4"])  # 5 came back 8 days ago, 2 is old
        self.put("mine_shop", [])
        self.memo.clear()
        self.poll()
        self.assertEqual({r["id"]: r["group"] for r in self.view()["rows"]},
                         {"shop/1": "came", "shop/4": "came", "shop/5": "came", "shop/2": "new"})

    def test_those_that_came_back_are_asked_after_by_id_and_a_full_answer_says_more(self):
        self.feed(act(10, "set_regression", issue(1, ago=9 * 86400)), act(11, "set_regression", issue(2, ago=9 * 86400)))
        self.put("new_shop", [issue(1000 + i) for i in range(101)])
        self.watching()
        self.assertEqual(self.view()["groups"]["new"], {"count": 100, "more": True})
        self.put("byid_shop", [{"id": "1", "status": "ignored", "count": "40", "lastSeen": stamp()},
                               {"id": "2", "status": "unresolved", "count": "41", "lastSeen": stamp()}])
        self.poll()  # not before the ten minutes are over
        self.assertEqual([c["args"][4] for c in self.asked() if c["args"][:2] == ["issue", "list"]], ["issue.id:[1,2]"])
        self.memo["slow"] -= 601
        self.poll()
        self.assertEqual((self.rows()["shop/2"]["events"], "shop/1" in self.rows()), (41, False))
        self.assertEqual([c["args"][4] for c in self.asked() if c["args"][:2] == ["issue", "list"]][-1], "issue.id:[1,2]")

    def test_a_warning_is_listed_and_not_announced_and_an_old_one_neither(self):
        self.watching()
        self.put("new_shop", [issue(1, ago=0, level="warning"), issue(2, ago=0, level="fatal"), issue(3, ago=2 * 3600)])
        self.assertEqual(self.poll(), [("new", "shop/2")])
        self.assertEqual(sorted((r["id"], r["unread"]) for r in self.view()["rows"]), [("shop/1", True), ("shop/2", True), ("shop/3", True)])
        self.seen()
        self.assertFalse(any(r["unread"] for r in self.view()["rows"]))

    def test_one_another_read_found_first_is_still_announced_as_new_and_only_once(self):
        self.watching()
        mine, back = issue(1, ago=0), issue(2, ago=0)
        self.put("mine_shop", [mine])
        self.feed(act(10, "set_regression", back, ago=0))
        self.memo.clear()
        self.assertEqual(self.poll(), [("came", "shop/2")])
        self.put("new_shop", [mine, back])  # only now among the new ones
        self.assertEqual(self.poll(), [("new", "shop/1")])
        self.assertEqual(self.poll(), [])
        # a state.json from before the mark: nothing in it is announced again
        st = self.mod.read_state(str(self.data))
        for rec in st["issues"].values():
            del rec["new_done"]
        self.mod.write(str(self.data), "state.json", st)
        self.assertEqual(self.poll(), [])
        # a newly ticked project stays silent, also for one the first read found only as yours
        self.put("new_shop", [])
        self.put("mine_shop", [issue(3, "2", ago=0)])
        self.choose(1, 2)
        self.assertEqual(self.poll(), [])
        self.put("new_shop", [issue(3, "2", ago=0)])
        self.assertEqual(self.poll(), [])

    def test_a_notice_from_before_a_project_was_ticked_again_is_dropped(self):
        self.watching()
        self.put("new_shop", [issue(1, ago=0)])
        self.assertEqual(self.poll(), [("new", "shop/1")])
        self.choose()
        self.choose(1)
        self.assertEqual(self.events(), {"events": [], "many": None})
        self.assertEqual(self.poll(), [])
        self.put("new_shop", [issue(1), issue(2, ago=0)])
        self.assertEqual(self.poll(), [("new", "shop/2")])
        self.assertEqual([e["id"] for e in self.events()["events"]], ["shop/2"])

    def test_three_at_once_four_and_a_storm(self):
        self.watching(1, 2)
        made = []

        def more(*issues):
            made.extend(issues)
            self.put("new_shop", list(made))
            self.poll()
            return self.events()

        def later():  # ten minutes pass
            m = json.loads((self.data / "marks.json").read_text())
            m["many"] -= 601
            m["told"] = [[t - 601, n] for t, n in m["told"]]
            (self.data / "marks.json").write_text(json.dumps(m))

        got = more(*(issue(i, ago=0) for i in (1, 2, 3)))
        self.assertEqual(([e["id"] for e in got["events"]], got["many"]), (["shop/1", "shop/2", "shop/3"], None))
        got = more(issue(4, ago=0))  # three were handed out: not yet more than three
        self.assertEqual(len(got["events"]), 1)
        got = more(issue(5, "2", ago=0))  # four were: the next is one for all
        self.assertEqual(got, {"events": [], "many": {"new": 1, "came": 0, "projects": [("shop-web", 1)]}})
        self.feed(act(10, "set_regression", issue(20, ago=9 * 86400), ago=0))
        self.assertEqual(more(issue(6, ago=0), issue(7, "2", ago=0)), {"events": [], "many": None})  # gathered
        self.assertEqual(more(issue(8, "2", ago=0)), {"events": [], "many": None})
        later()
        self.assertEqual(self.events(), {"events": [], "many": {"new": 3, "came": 1, "projects": [("shop-api", 2), ("shop-web", 2)]}})
        later()
        self.assertEqual(self.events(), {"events": [], "many": None})
        got = more(issue(9, ago=0))  # quiet again
        self.assertEqual([e["id"] for e in got["events"]], ["shop/9"])
        later()
        got = more(*(issue(i, ago=0) for i in range(10, 14)))  # four in one poll
        self.assertEqual((got["events"], got["many"]["new"]), ([], 4))

    def test_nothing_personal_is_kept_or_given(self):
        self.watching(1, 2)
        self.put("new_shop", [issue(1, ago=0)])
        self.put("mine_shop", [issue(3), issue(4, assignedTo={"name": "ines@shop.example", "email": "ines@shop.example"})])
        self.put("byid_shop", [issue(2)])
        self.feed(act(10, "set_regression", issue(2, ago=9 * 86400), ago=0), act(11, "note", issue(1)))
        self.memo.clear()
        self.poll()
        self.memo.clear()
        self.poll()
        out = json.dumps([self.view(), self.events(), self.seen(), self.choose(1)])
        kept = "".join(p.read_text() for p in self.data.iterdir())
        for secret in SECRETS:
            self.assertNotIn(secret, out + kept)
        self.assertIn("Rhea", out)
        self.assertIsNone(self.rows()["shop/4"]["assignee"])

    def test_a_failed_poll_changes_nothing_but_says_so(self):
        self.put("new_shop", [issue(1)])
        self.watching()
        before = self.mod.read_state(str(self.data))
        self.mod.TIMEOUT = 1
        for mode, why in (("broken", None), ("login", "login"), ("slow", None), ("", None)):
            self.mode(mode)
            if not mode:  # an answer that is no list
                self.put("new_shop", "Something went wrong")
            self.assertEqual(self.poll(), [])
            v, now = self.view(), self.mod.read_state(str(self.data))
            self.assertEqual((v["problem"], v["ok"], v["last"], [r["id"] for r in v["rows"]]), (why, False, before["last"], ["shop/1"]), mode)
            self.assertIsNotNone(v["since"])
            self.assertEqual({k: now[k] for k in ("recorded", "act", "issues", "next")}, {k: before[k] for k in ("recorded", "act", "issues", "next")})
        self.put("new_shop", [issue(1)])
        self.poll()
        self.assertEqual((self.view()["ok"], self.view()["since"]), (True, None))
        os.environ["COTEAM_SENTRY"] = str(self.tmp / "nowhere")
        self.poll()
        self.assertEqual((self.view()["problem"], len(self.view()["rows"])), ("sentry", 1))

    def test_a_time_that_is_not_told_is_null_and_one_of_a_new_error_fails_the_poll(self):
        self.put("new_shop", [issue(1)])
        self.put("mine_shop", [issue(2, firstSeen=None, lastSeen="soon")])
        self.feed(act(10, "set_regression", issue(3, firstSeen=None, lastSeen=None)))
        self.watching()
        rows = self.rows()
        self.assertEqual([(rows[f"shop/{n}"]["first"], rows[f"shop/{n}"]["last"]) for n in (2, 3)], [(None, None)] * 2)
        self.assertEqual(list(rows), ["shop/2", "shop/3", "shop/1"])  # by group (assigned, came, new), whatever is not known
        self.assertNotIn("1970", json.dumps(self.view()))
        before = rows["shop/1"]["first"]
        self.put("mine_shop", [issue(1, firstSeen=None)])  # an answer without it doesn't erase what another one told
        self.memo.clear()
        self.poll()
        self.assertEqual(self.rows()["shop/1"]["first"], before)
        for unreadable in (None, "soon", ""):
            self.put("new_shop", [issue(1), issue(4, firstSeen=unreadable)])
            self.assertEqual(self.poll(), [])
            self.assertEqual((self.view()["ok"], self.view()["problem"], "shop/4" in self.rows()), (False, None, False), unreadable)

    def test_seen_never_moves_back_and_damaged_files_count_as_missing(self):
        self.watching()
        self.put("new_shop", [issue(1, ago=0)])
        self.poll()
        newest = self.rows()["shop/1"]["newest"]
        self.mod.seen(str(self.data), {"shop/1": newest, "shop/99": 5, "x": "y"})
        self.mod.seen(str(self.data), {"shop/1": 0})
        self.mod.seen(str(self.data), "all")
        self.assertEqual(json.loads((self.data / "marks.json").read_text())["seen"], {"shop/1": newest})
        for text in ('{"projects": [], "issues": 5, "events": {}, "next": "7", "seen": [], "told": {}}', "[]", "{"):
            for name in ("state.json", "marks.json", "choice.json"):
                (self.data / name).write_text(text)
            self.memo.clear()
            self.watching()
            self.assertEqual((sorted(self.rows()), self.events()), (["shop/1"], {"events": [], "many": None}), text)

    def lookups(self):
        """The calls `titles` can make, as short words: ("short", id) and ("ids", [numbers])."""
        out = []
        for c in self.asked():
            line = " ".join(c["args"])
            if m := re.search(r"/shortids/([^/]+)/", line):
                out.append(("short", m[1]))
            elif c["args"][:2] == ["issue", "list"]:
                out.append(("ids", re.findall(r"\d+", c["args"][4])))
        return out

    def titles(self, *refs):
        before = len(self.lookups())
        got = self.mod.titles(str(self.data), {"refs": list(refs)})
        return got, self.lookups()[before:]

    def shortids(self, *numbers, **fields):
        """What the short id lookup answers, the error whole."""
        self.put("shortids_shop", {f"SHOP-API-{n}": {"groupId": str(n), "group": issue(n, shortId=f"SHOP-API-{n}", **fields)} for n in numbers})

    def cache(self):
        return json.loads((self.data / "titles.json").read_text())

    def age(self, seconds):
        f = self.cache()
        for entry in f["entries"].values():
            entry["read"] -= seconds
        (self.data / "titles.json").write_text(json.dumps(f))

    def link(self, number):
        return f"https://{HOST}/organizations/shop/issues/{number}/"

    def test_titles_before_a_choice_and_for_listed_errors_make_no_call(self):
        self.put("new_shop", [issue(1, shortId="SHOP-API-1")])
        self.poll()
        self.assertEqual(self.titles("SHOP-API-9", self.link(1)), ({}, []))
        self.choose(1)
        self.poll()
        got, asked = self.titles("SHOP-API-1", self.link(1), self.link(1)[:-1], "SHOP-API-1")
        self.assertEqual((sorted(got), asked), (sorted(["SHOP-API-1", self.link(1), self.link(1)[:-1]]), []))
        e = got[self.link(1)]
        self.assertEqual({k: e[k] for k in ("id", "short", "title", "project", "status", "events", "assigned", "assignee", "mine", "new", "came")},
                         {"id": "shop/1", "short": "SHOP-API-1", "title": "Error 1", "project": "shop-api", "status": "unresolved",
                          "events": 12, "assigned": True, "assignee": "Rhea", "mine": False, "new": True, "came": None})
        self.assertEqual(self.view()["links"], {"shop": f"https://{HOST}/organizations/shop"})
        self.assertFalse((self.data / "titles.json").exists())

    def test_titles_looks_a_short_id_up_once_and_keeps_it_for_its_time(self):
        self.put("new_shop", [issue(1)])
        self.watching()
        self.shortids(5)
        self.put("byid_shop", [issue(5, shortId="SHOP-API-5"), issue(8, "2", shortId="SHOP-WEB-8", status="resolved",
                                                                    assignedTo={"name": "ines@shop.example"})])
        refs = ("SHOP-API-5", "SHOP-API-APP", self.link(8))
        got, asked = self.titles(*refs, "WEB-APP", "shop-api-5", "SHOP-API-5-X", "OTHER-5", self.link(8) + "events/1/",
                                 "https://evil.example.com/organizations/shop/issues/8/", self.link(0), 7, None)
        self.assertEqual(sorted(got), sorted(refs))
        self.assertEqual(asked, [("short", "SHOP-API-5"), ("short", "SHOP-API-APP"), ("ids", ["8"])])
        self.assertEqual((got["SHOP-API-5"]["id"], got["SHOP-API-APP"]), ("shop/5", False))
        e = got[self.link(8)]
        self.assertEqual((e["short"], e["project"], e["status"], e["assigned"], e["assignee"]), ("SHOP-WEB-8", "shop-web", "resolved", True, None))
        self.assertEqual(self.titles(*refs, "SHOP-WEB-8")[1], [])
        for seconds, expected in ((901, [("ids", ["5"])]), (86400, [("short", "SHOP-API-APP"), ("ids", ["5", "8"])])):
            self.age(seconds)
            self.assertEqual(self.titles(*refs)[1], expected, seconds)
        # the list leaves a read one out: it stays as it was; one never read is not there
        self.put("byid_shop", [])
        self.age(86401)
        got = self.titles("SHOP-API-5", self.link(9))[0]
        self.assertEqual((got["SHOP-API-5"]["title"], got[self.link(9)]), ("Error 5", False))
        for secret in SECRETS:
            self.assertNotIn(secret, json.dumps(got) + (self.data / "titles.json").read_text())

    def test_titles_reads_an_error_the_lookup_only_names_with_the_others(self):
        self.watching()
        self.put("shortids_shop", {"SHOP-API-5": {"groupId": "5"}, "SHOP-API-6": {"groupId": "6", "group": {"id": "6"}},
                                   "SHOP-API-7": {"groupId": "7"}})
        self.put("byid_shop", [issue(5, shortId="SHOP-API-5"), issue(6, shortId="SHOP-API-6")])
        got, asked = self.titles("SHOP-API-5", "SHOP-API-6", "SHOP-API-7")
        self.assertEqual(([got[r] and got[r]["title"] for r in got], asked[-1]), (["Error 5", "Error 6", False], ("ids", ["5", "6", "7"])))
        self.assertEqual(self.titles("SHOP-API-5", "SHOP-API-6", "SHOP-API-7")[1], [])

    def test_titles_leaves_out_a_project_slug_that_two_organizations_have(self):
        self.put("orgs", ["shop", "other"])
        self.put("projects_other", [{"id": "9", "slug": "shop-api", "name": "Shop API"}, {"id": "10", "slug": "other-web", "name": "Web"}])
        self.put("new_shop", [issue(1, shortId="SHOP-API-1")])
        self.watching()
        got, asked = self.titles("SHOP-API-1", "SHOP-API-5", "OTHER-WEB-1", self.link(1))
        self.assertEqual((sorted(got), asked), (sorted(["OTHER-WEB-1", self.link(1)]), [("short", "OTHER-WEB-1")]))

    def test_titles_leaves_jira_keys_to_jira_unless_it_knows_them(self):
        self.put("projects_shop", [{"id": "1", "slug": "shop", "name": "Shop"}])
        self.watching()
        self.assertEqual(self.titles("SHOP-12"), ({}, []))
        self.put("shortids_shop", {"SHOP-A1": {"groupId": "2", "group": issue(2, shortId="SHOP-A1")}})
        self.assertEqual(self.titles("SHOP-A1")[0]["SHOP-A1"]["id"], "shop/2")
        self.mod.write(str(self.data), "state.json", {**self.mod.read_state(str(self.data)), "bases": {"shop": f"https://{HOST}/organizations/shop"},
                                                      "host": None})
        self.put("byid_shop", [issue(3, shortId="SHOP-12")])
        self.assertEqual(self.view()["known"], [])
        self.titles(self.link(3))
        self.assertEqual((self.view()["known"], self.titles("SHOP-12")[0]["SHOP-12"]["id"]), (["SHOP-12"], "shop/3"))

    def test_titles_calls_are_limited(self):
        self.watching()
        self.shortids(*range(1, 13))
        refs = [f"SHOP-API-{n}" for n in range(1, 13)]
        got, asked = self.titles(*refs)
        self.assertEqual((len(asked), [got[r] is None for r in refs]), (8, [False] * 8 + [True] * 4))
        f = self.cache()
        f["calls"] = [time.time()] * 59
        f["entries"] = {f"shop/{n}": {"found": False, "read": time.time() - 5000 + n} for n in range(1000, 3100)}
        (self.data / "titles.json").write_text(json.dumps(f))
        got, asked = self.titles(*refs)  # one call is left in these ten minutes
        self.assertEqual((len(asked), got["SHOP-API-1"]["title"], got["SHOP-API-2"]), (1, "Error 1", None))
        kept = self.cache()["entries"]
        self.assertEqual((len(kept), "shop/1100" in kept, "shop/1101" in kept, "shop/1" in kept), (2000, False, True, True))
        self.assertEqual(self.titles(*refs)[1], [])
        f = self.cache()
        f["calls"] = [time.time() - 601] * 60
        (self.data / "titles.json").write_text(json.dumps(f))
        self.assertEqual(len(self.titles(*refs)[1]), 8)
        many = self.titles(*(f"SHOP-API-{n}" for n in range(100, 250)))[0]
        self.assertEqual(len(many), 100)

    def test_titles_that_cannot_be_read_mark_nothing_as_missing(self):
        self.put("new_shop", [issue(1, shortId="SHOP-API-1")])
        self.watching()
        self.shortids(5, 6, 7)
        kept = self.titles("SHOP-API-5")[0]["SHOP-API-5"]
        self.age(1000)
        refs = ("SHOP-API-1", "SHOP-API-5", "SHOP-API-6", "SHOP-API-7")
        for mode, calls in (("broken", 3), ("login", 1)):
            self.mode(mode)
            got, asked = self.titles(*refs)
            self.assertEqual((got["SHOP-API-5"], got["SHOP-API-6"], got["SHOP-API-7"], len(asked)), (kept, None, None, calls), mode)
            self.assertEqual(got["SHOP-API-1"]["title"], "Error 1")
        self.mode("")
        self.mod.TITLES_TIMEOUT = 1
        self.put("shortids_shop", {"SHOP-API-6": "slow", "SHOP-API-7": "broken"})
        got, asked = self.titles(*refs)  # after a timeout nothing more is asked
        self.assertEqual((asked, got["SHOP-API-6"], got["SHOP-API-7"]), ([("short", "SHOP-API-6")], None, None))
        self.assertEqual(sorted(k for k, v in self.cache()["entries"].items()), ["shop/5"])
        self.mode("broken")  # the poll fails: not answering, so nothing is asked
        self.poll()
        self.mode("")
        self.assertEqual(self.titles(*refs)[1], [])
        self.mod.write(str(self.data), "state.json", {**self.mod.read_state(str(self.data)), "why": None, "host": "other.example.com"})
        self.assertNotEqual(self.titles("SHOP-API-5")[1], [])  # another server: what was read is not its
        for args in (None, {"refs": "SHOP-API-1"}, []):
            with self.assertRaises(SystemExit):
                self.mod.titles(str(self.data), args)

    def test_titles_never_searches_by_issue_or_project(self):
        self.watching(1, 2)
        self.shortids(5)
        self.put("byid_shop", [issue(8)])
        self.titles("SHOP-API-5", "SHOP-API-6", "SHOP-WEB-7", self.link(8))
        for c in self.asked():
            line = " ".join(c["args"])
            self.assertNotRegex(line, r"(issue|project):|--verbose|issue view|auth ")

    def test_the_plugin_runs_under_coteam_and_a_choice_is_read_at_once(self):
        self.env["COTEAM_RUN_SECOND"] = "0.05"  # a poll every 6 s, a look at the choice every 0.05 s
        self.put("new_shop", [issue(1)])
        self.background_api()
        it = self.plugins_api()[0]["sentry"]
        self.assertEqual((it["error"], it["note"], it["shipped"], it["on"], it["parts"]), (None, None, True, False, ["page", "program"]))
        self.assertEqual(self.web("/api/plugin", {"id": "sentry", "on": True})[0], 200)

        def call(name, args=None):
            code, _, body = self.call(name, args, plugin="sentry")
            self.assertEqual(code, 200, body)
            return json.loads(body)

        self.wait_for(lambda: call("state")["projects"], "the projects")
        self.assertEqual(call("choose", {"projects": ["shop/1"]})["problem"], None)
        self.wait_for(lambda: call("state")["rows"], "the first poll with the choice")
        self.assertEqual(call("events"), {"events": [], "many": None})
        self.assertEqual(call("seen", {}), {})
        self.assertEqual(call("titles", {"refs": [self.link(1)]})[self.link(1)]["title"], "Error 1")
        data = self.root / "plugin-data" / "sentry"
        self.assertEqual(data.stat().st_mode & 0o777, 0o700)
        self.mode("slow")
        self.wait_for(lambda: (self.fake / "slow.pid").exists() and (self.fake / "slow.pid").read_text(), "sentry to be running")
        pid = int((self.fake / "slow.pid").read_text())
        self.assertEqual(self.web("/api/plugin", {"id": "sentry", "on": False})[0], 200)
        self.wait_for(lambda: not self.alive(pid), "sentry to end")
