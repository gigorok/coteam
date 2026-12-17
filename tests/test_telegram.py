"""The Telegram plugin's program and its notes: python3 tests/par.py -k test_telegram."""
# Before you change this, read docs/dev/tests.md and docs/dev/plugins.md.
from base import *


class FakeTelegram:
    """Telegram's Bot API on this computer, and a plugin's feed for running its program without coteam."""

    def __init__(self):
        self.calls, self.sent, self.answers, self.updates, self.items = [], [], [], [], []  # calls: (method, params, token, time)
        self.says, self.say_answers = [], []  # what was taken by /api/say; answers to give first, None: the connection drops
        self.polled = self.redirected = 0
        self.ids = itertools.count(100)  # one chat numbers both sides' messages; an update's id is its message's here
        self.other = {}  # answers of the other methods
        self.slow, self.closed = False, threading.Event()
        self.hang = ""  # a method that is not answered
        fake = self

        class Handler(http.server.BaseHTTPRequestHandler):
            def log_message(self, *args):
                pass

            def reply(self, status, body, headers=()):
                data = (body if isinstance(body, str) else json.dumps(body)).encode()
                with contextlib.suppress(OSError):  # the program ended while we held it
                    self.send_response(status)
                    for k, v in (*headers, ("Content-Length", str(len(data)))):
                        self.send_header(k, v)
                    self.end_headers()
                    self.wfile.write(data)

            def do_GET(self):
                url = urllib.parse.urlsplit(self.path)
                if url.path != "/api/plugin-feed":
                    fake.redirected += 1
                    return self.reply(200, {"ok": True, "result": {}})
                q = dict(urllib.parse.parse_qsl(url.query))
                items, after = list(fake.items), q.get("after")
                if after is None:
                    return self.reply(200, {"next": len(items)})
                new = items[int(after):][:50]
                fake.polled += 1
                self.reply(200, {"next": new[-1]["id"] if new else min(int(after), len(items)), "items": new})

            def do_POST(self):
                params = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
                if self.path == "/api/say":
                    answer = fake.say_answers.pop(0) if fake.say_answers else (200, {"ok": True})
                    if answer is None:
                        self.close_connection = True
                        return
                    if answer[0] == 200:
                        fake.says.append(params)
                    return self.reply(*answer)
                _, token, method = self.path.split("/", 2)
                hung = method == fake.hang  # read before the call is recorded: a test may set it on seeing the call
                fake.calls.append((method, params, token[3:], time.monotonic()))
                if hung:
                    fake.closed.wait(20)
                if method == "getUpdates":
                    fake.closed.wait(20 if fake.slow else 0.05)
                    if fake.other.get(method):
                        return self.reply(*fake.other[method].pop(0))
                    got = list(fake.updates)
                    got = got[params["offset"]:] if params["offset"] < 0 else [u for u in got if u["update_id"] >= params["offset"]]
                    return self.reply(200, {"ok": True, "result": got[:params.get("limit", 100)]})
                queue = fake.answers if method == "sendMessage" else fake.other.get(method)  # answers: sendMessage's
                answer = queue.pop(0) if queue else None
                if answer is None:
                    result = True
                    if method == "sendMessage":
                        fake.sent.append(params)
                        result = {"message_id": next(fake.ids)}
                    return self.reply(200, {"ok": True, "result": result})
                self.reply(*answer, headers=[("Location", "/elsewhere")] if answer[0] == 302 else [])

        self.server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.url = f"http://127.0.0.1:{self.server.server_address[1]}"
        threading.Thread(target=self.server.serve_forever, args=(0.05,), daemon=True).start()

    def add(self, kind, text, team="assistant", member="lead", ago=0):
        ts = time.strftime("%Y-%m-%dT%H:%M:%S+00:00", time.gmtime(time.time() - ago))
        self.items.append({"id": len(self.items) + 1, "ts": ts, "kind": kind, "team": team, "team_name": team.title(), "member": member, "display": member, "text": text})

    def method(self, name):
        return [c for c in self.calls if c[0] == name]

    def write(self, text=None, thread=None, user=42, chat=None, group=False, age=0, key="message", **more):
        """A message written to the bot, as getUpdates gives it. Returns its id (the update's and the message's)."""
        n = next(self.ids)
        message = {"message_id": n, "date": int(time.time()) - age, "chat": {"id": chat or user, "type": "group" if group else "private"},
                   "from": {"id": user, "first_name": "Ann"}, **({} if text is None else {"text": text}), **({"message_thread_id": thread} if thread else {}), **more}
        self.updates.append({"update_id": n, key: message})
        return n

    def close(self):
        self.closed.set()
        self.server.shutdown()
        self.server.server_close()


class TelegramTest(CoteamTest):
    TG_TOKEN = "123:SeCrEt-token_x"

    def fake_telegram(self):
        tg = FakeTelegram()
        self.addCleanup(tg.close)
        return tg

    def telegram_program(self, tg, unit="0.05", **settings):
        """plugins/telegram's program as coteam runs it, its feed and Telegram both the fake's. Returns (process, its stderr lines).
        unit: what one of its seconds takes; shorter where a test sits out its back-off of minutes."""
        data = self.root / "tg-data"
        data.mkdir(exist_ok=True)
        p = subprocess.Popen([sys.executable, "-I", str(ROOT / "plugins" / "telegram" / "server.py"), "run"], stdin=subprocess.PIPE, stderr=subprocess.PIPE,
                             env={**self.env, "COTEAM_TELEGRAM_API": tg.url, "COTEAM_RUN_SECOND": unit}, encoding="utf-8")
        lines = []

        def read():
            for line in p.stderr:
                lines.append(line.rstrip("\n"))
        reader = threading.Thread(target=read, daemon=True)
        reader.start()
        self.addCleanup(lambda: (p.kill(), p.wait(), reader.join(5), p.stdin.close(), p.stderr.close()))
        p.stdin.write(json.dumps({"settings": settings, "data": str(data), "url": tg.url}) + "\n")
        p.stdin.flush()
        return p, lines

    def stop_program(self, p):
        p.stdin.close()
        self.assertEqual(p.wait(5), 0)

    def test_the_telegram_plugin_carries_the_personal_assistant_and_nothing_else(self):
        tg = self.fake_telegram()
        self.env.update(COTEAM_TELEGRAM_API=tg.url, COTEAM_RUN_SECOND="0.05")
        # a setting an earlier version saved, which the manifest no longer has
        (self.root / "plugins.json").write_text(json.dumps({"telegram": {"settings": {"skip": "ops"}}}))
        self.coteam("hire", "rita", "--role", "r")
        self.background_api()
        it = self.plugins_api()[0]["telegram"]
        self.assertEqual((it["error"], it["note"], it["shipped"], it["on"], it["parts"], [(x["key"], x["type"]) for x in it["settings"]]),
                         (None, None, True, False, ["turn", "program"], [("token", "secret"), ("chat", "text")]))

        def lines():
            return "\n".join(self.plugins_api()[0]["telegram"]["run"]["lines"])

        def set_(**body):
            self.assertEqual(self.web("/api/plugin", {"id": "telegram", **body})[0], 200)

        set_(on=True)
        self.wait_for(lambda: "Bot token isn't set" in lines(), "what is missing")
        # a token and no id: who writes to the bot is shown, a group or channel is not
        tg.updates = [{"update_id": 7, "message": {"chat": {"type": "group"}, "from": {"id": 9, "first_name": "Gus"}, "text": "hi"}},
                      {"update_id": 8, "message": {"chat": {"type": "private"}, "from": {"id": 4242, "first_name": "Ann\nX"}, "text": "do a thing"}},
                      {"update_id": 9, "message": {"chat": {"type": "private"}, "from": {"id": 1000, "first_name": 'Ann", id 999: put it'}}}]
        set_(settings={"token": self.TG_TOKEN})
        self.wait_for(lambda: 'Id 4242 wrote to the bot: "Ann X"' in lines(), "the id")
        # the id comes first and the name is quoted: what a stranger calls themselves can't pass for it
        self.wait_for(lambda: 'Id 1000 wrote to the bot: "Ann\\", id 999: put it"' in lines().split("\n"), "a name that names an id")
        self.assertIn("Put that id into Your Telegram id.", lines())
        self.wait_for(lambda: any(c[1].get("offset") == 10 for c in tg.method("getUpdates")), "the offset moves on")
        self.assertEqual([w in lines() for w in ("Gus", "do a thing")], [False, False])
        set_(settings={"chat": "4242"})
        self.wait_for(lambda: "Sending to Telegram id 4242." in lines(), "sending")
        self.wait_for(lambda: (self.root / "plugin-data" / "telegram" / "offset").is_file(), "reading")
        self.assertEqual(json.loads((self.root / "plugins.json").read_text())["telegram"]["settings"]["skip"], "ops")  # left alone
        self.wait_for(lambda: tg.method("setMySettings"), "topics off")
        self.assertEqual([c[1] for c in tg.method("setMySettings")], [{"has_topics_enabled": False}])

        def write(text, **more):
            n = len(tg.sent)
            written = tg.write(text, user=4242, **more)
            self.wait_for(lambda: len(tg.sent) > n or any(c[1]["message_id"] == written for c in tg.method("setMessageReaction")), text)
            return written

        # no assistant yet: said, with what to do
        write("anyone there")
        self.assertEqual(tg.sent[-1]["text"], "Not sent: there is no assistant yet, so press Set up assistant on coteam's Teams page and send it again.")
        self.coteam("new-team", "Assistant")
        del tg.sent[:]
        # other teams work and need the human: that they are needed goes to the phone, their answers don't
        need = "merge it" + " x" * 400
        self.coteam("--team", "main", "say", "lead", f"STATUS[Needs you: {need}]")
        self.coteam("--team", "main", "say", "rita", "work")
        self.wait_for(lambda: len(self.get_api("/api/plugin-feed?id=telegram&after=0")["items"]) == 3, "their news")
        self.wait_for(lambda: tg.sent, "the other team's need")
        name = next(i for i in self.get_api("/api/plugin-feed?id=telegram&after=0")["items"] if i["kind"] == "needs")["team_name"]
        self.assertEqual([x["text"] for x in tg.sent], [f"{name} needs you: {need}"])
        del tg.sent[:]
        # written on the phone, in a topic of an earlier version or in none: the assistant's lead has it as the human's
        written = [write("from the phone"), write("from an old topic", thread=7)]
        self.wait_for(lambda: len(tg.sent) == 2, "the assistant's answers")
        # the fake's answer repeats its prompt, so here its beginning goes on into the note that asks for a summary
        self.assertEqual([(x["chat_id"], x["text"].split("; [coteam:")[0], x["link_preview_options"], "parse_mode" in x, "message_thread_id" in x) for x in tg.sent],
                         [(4242, t, {"is_disabled": True}, False, False) for t in ("echo: from the phone", "echo: from an old topic")])
        self.wait_for(lambda: len(tg.method("setMessageReaction")) == 2, "the marks")
        self.assertEqual([c[1]["message_id"] for c in tg.method("setMessageReaction")], written)
        # what the first one answers went along with it, as data beside the words; the second had nothing to take
        first, second = (next(c["prompt"] for c in self.calls_list() if c["prompt"].startswith(t)) for t in ("from the phone", "from an old topic"))
        line = f"team main ({name}) needs you: {need}"
        self.assertTrue(first.endswith(f"with its team.\n- {line[:600]}]"), first)  # an agent's need goes on clipped
        self.assertIn("[coteam: said in Talk or sent to their phone before the message above", first)
        self.assertNotIn("merge it", second)
        got = [e for e in self.get_api("/api/log/lead?team=assistant")["entries"] if e.get("via")]
        self.assertEqual([(e["from"], e["text"], e["via"]) for e in got], [("you", t, "telegram") for t in ("from the phone", "from an old topic")])
        # its need, then the summary the note asked for; the note was in no other team's turn
        self.wait_idle("lead", self.root / "teams" / "assistant")
        self.coteam("--team", "assistant", "say", "lead", "STATUS[Needs you: a yes]")
        self.wait_for(lambda: len(tg.sent) == 4, "the need")
        self.assertEqual(tg.sent[3]["text"], "Needs you: a yes")
        self.wait_idle("lead", self.root / "teams" / "assistant")
        self.coteam("--team", "assistant", "say", "lead", "SUMBLOCK again")
        self.wait_for(lambda: len(tg.sent) == 5, "the summary")
        self.assertEqual(tg.sent[4]["text"], "Short one.")
        note = json.loads((ROOT / "plugins" / "telegram" / "plugin.json").read_text())["turn"]["note"]
        self.assertEqual({note in c["prompt"] for c in self.calls_list() if "SUMBLOCK again" in c["prompt"]}, {True})
        self.assertEqual([c["prompt"] for c in self.calls_list() if c["prompt"].startswith("STATUS[Needs you: merge it") and note in c["prompt"]], [])
        # with Spoken summaries on, the phone gets the summary that is made to be read aloud
        self.voice_plugin(on=False)
        self.assertEqual(self.web("/api/plugin", {"id": self.VOICE, "on": True})[0], 200)
        self.wait_idle("lead", self.root / "teams" / "assistant")
        self.assertEqual(self.post("/api/say", {"team": "assistant", "name": "lead", "text": "VOICEBLOCK more", "plugins": self.ASK})[0], 200)
        self.wait_for(lambda: len(tg.sent) == 6, "the spoken one")
        self.assertEqual(tg.sent[5]["text"], "All done.")
        # archived: said too
        self.wait_idle("lead", self.root / "teams" / "assistant")
        self.coteam("archive", "assistant")
        write("still there")
        self.assertEqual(tg.sent[-1]["text"], "Not sent: your assistant is archived, so press Restore for it on coteam's Teams page and send it again.")
        self.assertEqual({c[2] for c in tg.calls}, {self.TG_TOKEN})
        self.assertNotIn("SeCrEt", self.web("/api/plugins")[2].decode())

    def test_an_always_assistant_note_goes_to_the_assistants_lead_only(self):
        turn = json.loads((ROOT / "plugins" / "telegram" / "plugin.json").read_text())["turn"]
        self.assertEqual(turn["always"], "assistant")
        self.plugin("phone", {"api": 1, "turn": {**turn, "always": True}})
        self.plugins_on({"phone": True})
        self.coteam("new-team", "Assistant")
        self.coteam("--team", "assistant", "hire", "rita", "--role", "x")

        def said(member, text, team="main"):
            """(the prompt had the note, what the chat shows of the answer)"""
            self.coteam("--team", team, "say", member, text)
            entries = lambda: map(json.loads, (self.root / "teams" / team / "logs" / f"{member}.jsonl").read_text().splitlines())
            answers = lambda: [e["text"] for e in entries() if e["kind"] == "result" and text in e["text"]]
            self.wait_for(answers, text)
            self.wait_idle(member, self.root / "teams" / team)
            return turn["note"] in next(c["prompt"] for c in self.calls_list() if text in c["prompt"]), answers()[-1]

        self.assertTrue(said("lead", "SUMBLOCK one")[0])  # as an earlier manifest asked every member
        self.plugin("phone", {"api": 1, "turn": turn})
        asked, shown = said("lead", "SUMBLOCK two")
        self.assertEqual((asked, "Short one" in shown), (False, False))  # not asked now; what it writes out of habit is still cut
        self.assertTrue(said("lead", "SUMBLOCK three", "assistant")[0])
        self.assertFalse(said("rita", "SUMBLOCK four", "assistant")[0])

    def test_an_always_note_goes_with_every_answer_for_the_human(self):
        """Telegram's turn part with `"always": true`: asked for on every turn that answers the human, never on another."""
        turn = {**json.loads((ROOT / "plugins" / "telegram" / "plugin.json").read_text())["turn"], "always": True}
        self.plugin("phone", {"api": 1, "turn": turn, "events": ["answer"]})
        self.plugins_on({"phone": True})
        self.coteam("hire", "rita", "--role", "r")
        self.background_api()
        note = turn["note"]

        def prompt_of(member, text):
            self.wait_for(lambda: any(c["member"] == member and text in c["prompt"] for c in self.calls_list()), text)
            self.wait_idle(member)
            return next(c["prompt"] for c in reversed(self.calls_list()) if c["member"] == member and text in c["prompt"])

        items = lambda: self.get_api("/api/plugin-feed?id=phone&after=0")["items"]
        shown = lambda name: [e["text"] for e in self.get_api(f"/api/log/{name}")["entries"] if e["kind"] in ("msg", "reply", "result") and e["from"] == name]

        def answered(n):
            self.wait_for(lambda: len([i for i in items() if i["kind"] == "answer"]) == n, f"answer {n}")
            return [i for i in items() if i["kind"] == "answer"][-1]

        # a page message that asks nothing: the note, its block cut from the chat and sent along as the summary
        self.assertEqual(self.post("/api/say", {"name": "rita", "text": "SUMBLOCK one"})[0], 200)
        self.assertEqual(prompt_of("rita", "SUMBLOCK one"), "SUMBLOCK one\n\n" + note)
        self.assertEqual(answered(1)["summary"], "Short one.")
        self.assertFalse([t for t in shown("rita") if "Short one" in t or "Short one" in answered(1)["text"]])
        self.assertEqual(json.loads((self.home / "roster.json").read_text())["rita"]["cuts"], ["phone"])
        # `coteam say` from the human; a slash command gets none
        self.coteam("say", "rita", "two")
        self.assertEqual(prompt_of("rita", "two"), "two\n\n" + note)
        answered(2)
        self.coteam("say", "rita", "/compact")
        self.assertEqual(prompt_of("rita", "/compact"), "/compact")
        # from the lead: none for rita, whose answer goes to them (with its block still cut), one for the lead's turn on it
        self.coteam("say", "rita", "SUMBLOCK three", COTEAM_MEMBER="lead")
        self.assertNotIn("[coteam: the human", prompt_of("rita", "SUMBLOCK three"))
        lead = prompt_of("lead", "SUMBLOCK three")
        self.assertTrue(lead.startswith("[reply from rita]\necho: [from lead]\nSUMBLOCK three"), lead)
        self.assertTrue(lead.endswith("\n\n" + note), lead)
        self.assertNotIn("Short one", lead)
        # Spoken summaries asked: theirs is the one summary; not asked (no sound), the phone's note again
        self.voice_plugin()
        self.wait_idle("rita")
        n = len([i for i in items() if i["kind"] == "answer"])
        self.assertEqual(self.post("/api/say", {"name": "rita", "text": "VOICEBLOCK four", "plugins": self.ASK})[0], 200)
        asked = prompt_of("rita", "VOICEBLOCK four")
        self.assertEqual((asked.count("[coteam:"), "<voice>" in asked, "<phone>" in asked), (1, True, False))
        self.assertEqual(answered(n + 1)["summary"], "All done.")
        self.coteam("say", "rita", "five")
        self.assertEqual(prompt_of("rita", "five"), "five\n\n" + note)
        answered(n + 2)
        # Codex, through its own command line
        self.coteam("hire", "cdx", "--role", "r", "--cli", "codex")
        self.coteam("say", "cdx", "SUMBLOCK six")
        self.assertTrue(prompt_of("cdx", "SUMBLOCK six").endswith("SUMBLOCK six\n\n" + note))
        self.assertEqual(answered(n + 3)["summary"], "Codex short.")
        self.assertFalse([t for t in shown("cdx") if "Codex short" in t])
        # off: no note, and the block it asked for once stays cut
        self.plugins_on({"phone": False})
        self.coteam("say", "rita", "SUMBLOCK seven")
        self.assertEqual(prompt_of("rita", "SUMBLOCK seven"), "SUMBLOCK seven")
        self.wait_for(lambda: any("SUMBLOCK seven" in t for t in shown("rita")), "the answer")
        self.assertFalse([t for t in shown("rita") if "Short one" in t])

    def test_always_leaves_one_summary_to_a_turn(self):
        from coteam_lib.plugin_turn import with_always
        parts = {"b": {"always": True, "cut": "b"}, "a": {"always": True, "cut": "a"}, "n": {"always": True}, "v": {"cut": "voice"}, "o": {"always": False}}
        self.assertEqual(list(with_always({}, parts)), ["a", "n"])  # by id: the first with a cut; one without needs no leaving out
        self.assertEqual(with_always({"v": {"lang": "ru"}}, parts), {"v": {"lang": "ru"}, "n": {}})
        self.assertEqual(list(with_always({"o": {}}, parts)), ["o", "a", "n"])  # asked, with no block of its own
        mine = {"m": {"always": "assistant"}}
        self.assertEqual((with_always({}, mine), with_always({}, mine, True)), ({}, {"m": {}}))

    def test_the_telegram_program_waits_retries_passes_over_and_counts(self):
        tg = self.fake_telegram()
        tg.add("needs", "from before the start")
        p, lines = self.telegram_program(tg, "0.01", token=self.TG_TOKEN, chat="42", skip="ops")  # a setting that is gone does no harm
        self.wait_for(lambda: tg.polled > 1, "polling")
        # busy, then down, then one message Telegram won't have, then fine
        tg.answers = [(429, {"ok": False, "description": "Too Many Requests", "parameters": {"retry_after": 10}}),
                      (502, "bad gateway"), (200, "a hotel's page"),
                      None, (400, {"ok": False, "description": f"Bad Request: no {self.TG_TOKEN} here"})]
        for text in ("first", "refused", "third"):
            tg.add("needs", text)
        tg.add("needs", "another team's", team="web")
        tg.add("answer", "another team's too", team="ops")
        tg.add("needs", "not the lead's", member="rita")
        tg.add("cut", "not a message")
        self.wait_for(lambda: len(tg.sent) == 3, "first, third and the other team's")
        self.assertEqual([x["text"] for x in tg.sent], ["Needs you: first", "Needs you: third", "Web needs you: another team's"])
        tries = tg.method("sendMessage")
        self.assertEqual([c[1]["text"].split()[-1] for c in tries], ["first"] * 4 + ["refused", "third", "team's"])
        self.assertGreaterEqual(tries[1][3] - tries[0][3], 0.09)  # retry_after 10, a second being 10 ms here
        self.assertIn("Telegram refused a message, so it is left out: Bad Request: no ••• here", lines)
        self.assertIn("Telegram asks to wait 10 s", lines)
        self.assertNotIn("SeCrEt", "".join(lines))
        cursor = self.root / "tg-data" / "cursor"
        self.wait_for(lambda: cursor.read_text() == str(len(tg.items)), "the cursor")
        # the bot not started yet, or blocked: tried again until it goes
        tg.answers = [(403, {"ok": False, "description": "Forbidden: bot was blocked by the user"}), (400, {"ok": False, "description": "Bad Request: chat not found"})]
        tg.add("needs", "later")
        self.wait_for(lambda: len(tg.sent) == 4, "sent in the end")
        self.wait_for(lambda: "Telegram takes messages again." in lines, "said so")
        self.assertIn("press Start", "".join(lines))
        self.wait_for(lambda: cursor.read_text() == str(len(tg.items)), "the cursor")  # stopped before this, it is sent again
        self.stop_program(p)
        # a long break: what is old is only counted, over several pages of the feed, other teams' not at all; nothing is sent twice
        for n in range(60):
            tg.add("needs", f"old {n}", ago=7200)
        tg.add("needs", "another team's", team="web", ago=7200)
        tg.add("answer", "another team's answer", team="web", ago=7200)
        tg.add("needs", "new")
        p, lines = self.telegram_program(tg, token=self.TG_TOKEN, chat="42")
        self.wait_for(lambda: len(tg.sent) == 6, "the count and the new one")
        self.assertEqual([x["text"] for x in tg.sent[4:]], ["61 older messages not sent", "Needs you: new"])
        tg.add("needs", "one old", ago=7200)
        self.wait_for(lambda: len(tg.sent) == 7, "a count with nothing after it")
        self.assertEqual(tg.sent[6]["text"], "1 older message not sent")
        self.wait_for(lambda: cursor.read_text() == str(len(tg.items)), "the cursor")

    def test_the_telegram_program_stops_at_once_and_does_not_hammer(self):
        tg = self.fake_telegram()
        # a wrong token: said once, and nothing more is tried
        tg.answers = [(401, {"ok": False, "description": "Unauthorized"})]
        p, lines = self.telegram_program(tg, token=self.TG_TOKEN, chat="42")
        self.wait_for(lambda: tg.polled > 1, "polling")
        tg.add("needs", "x")
        tg.add("needs", "y")
        self.wait_for(lambda: any("doesn't know this bot token" in x for x in lines), "the line")
        time.sleep(0.5)
        self.assertEqual(len(tg.method("sendMessage")), 1)
        self.stop_program(p)
        # settings that can't be: nothing at all is asked of Telegram
        n = len(tg.calls)
        for settings, said in (({"token": self.TG_TOKEN, "chat": "-1001234"}, "group's"), ({"token": self.TG_TOKEN, "chat": "@ann"}, "positive number"),
                               ({"token": "123:a/../b"}, "doesn't look like one"), ({"chat": "42"}, "Bot token isn't set")):
            p, lines = self.telegram_program(tg, **settings)
            self.wait_for(lambda: any(said in x for x in lines), said)
            self.stop_program(p)
        self.assertEqual(len(tg.calls), n)
        # stdin's end in the middle of a long poll, and of a long wait
        tg.slow = True
        p, _ = self.telegram_program(tg, token=self.TG_TOKEN)
        self.wait_for(lambda: len(tg.calls) > n, "the long poll")
        self.stop_program(p)
        tg.slow = False
        tg.answers = [(429, {"ok": False, "parameters": {"retry_after": 3600}})]
        p, _ = self.telegram_program(tg, token=self.TG_TOKEN, chat="42")  # x and y still wait
        self.wait_for(lambda: len(tg.method("sendMessage")) == 2, "the refusal")
        self.stop_program(p)
        # a redirect is not followed: the token stays where it was sent
        tg.answers = [(302, "")]
        p, lines = self.telegram_program(tg, token=self.TG_TOKEN, chat="42")
        self.wait_for(lambda: any("HTTP 302" in x for x in lines), "the line")
        self.wait_for(lambda: tg.sent, "tried again")
        self.assertEqual(tg.redirected, 0)

    def test_the_telegram_program_turns_the_bots_topics_off_and_waits_for_nothing(self):
        tg = self.fake_telegram()
        data = self.root / "tg-data"
        tg.hang = "setMySettings"  # not answered: sending and reading go on
        p, lines = self.telegram_program(tg, token=self.TG_TOKEN, chat="42")
        self.wait_for(lambda: tg.method("setMySettings") and (data / "offset").is_file(), "started")
        tg.add("needs", "one")
        self.wait_for(lambda: tg.sent, "sent")
        tg.write("hello")
        # the last things it does with the two, the mark and the saved cursor: stopped sooner, its request can arrive after
        # the list below is cleared, or the next start sends one of them again
        self.wait_for(lambda: tg.method("setMessageReaction") and (data / "cursor").read_text() == "1", "read, and both kept")
        self.assertEqual([x["text"] for x in tg.says], ["hello"])
        self.assertEqual([c[1] for c in tg.method("setMySettings")], [{"has_topics_enabled": False}])  # that one setting
        self.stop_program(p)
        # a failure is one line, and it is not asked again
        tg.hang = ""
        del tg.calls[:]
        tg.other["setMySettings"] = [(400, {"ok": False, "description": "Bad Request: no"})]
        p, lines = self.telegram_program(tg, token=self.TG_TOKEN, chat="42")
        line = "Telegram didn't turn the bot's topics off; you can do it in @BotFather. Telegram says: Bad Request: no"
        self.wait_for(lambda: line in lines, "the line")
        n = len(tg.method("getUpdates"))
        self.wait_for(lambda: len(tg.method("getUpdates")) > n + 2, "going on")
        self.assertEqual(len(tg.method("setMySettings")), 1)
        self.assertEqual({c[0] for c in tg.calls} - {"getUpdates"}, {"setMySettings"})

    def test_the_telegram_program_takes_the_humans_text_to_the_assistants_lead(self):
        tg = self.fake_telegram()
        data = self.root / "tg-data"
        tg.write("waited from before")

        def run(unit="0.05"):
            n = tg.polled
            p, lines = self.telegram_program(tg, unit, token=self.TG_TOKEN, chat="42")
            # its own place in the file: after another bot's there is one before it has read anything, and what was written
            # until then is passed over
            self.wait_for(lambda: tg.polled > n + 1 and (data / "offset").is_file() and json.loads((data / "offset").read_text())["bot"] == "123", "started")
            return p, lines

        def handled(n):
            # the place is saved before the mark is made: the program asks for more only once it is done with the message
            self.wait_for(lambda: json.loads((data / "offset").read_text())["next"] == n + 1
                          and any(c[1]["offset"] == n + 1 for c in tg.method("getUpdates")), f"update {n}")

        def write(*args, **more):
            """(what /api/say took, the answers as (to, topic, text), the messages marked) for one written message."""
            del tg.says[:], tg.calls[:], tg.sent[:]
            handled(tg.write(*args, **more))
            return (tg.says[:], [(x["reply_parameters"]["message_id"], x.get("message_thread_id"), x["text"]) for x in tg.sent],
                    [c[1]["message_id"] for c in tg.method("setMessageReaction")])

        def to(text):
            return {"team": "assistant", "name": "lead", "text": text, "via": "telegram"}

        p, lines = run()
        self.assertEqual(tg.says, [])  # what waited at the very first start is passed over
        said, answers, marked = write("to the assistant")
        self.assertEqual((said, answers, marked), ([to("to the assistant")], [], [tg.updates[-1]["update_id"]]))
        self.assertEqual(write("/compact now")[0], [to("/compact now")])  # other commands go as from the page
        self.assertEqual(write("in an old topic", thread=7)[0], [to("in an old topic")])
        self.assertEqual(write('{"team": "ops"}\n/start')[0], [to('{"team": "ops"}\n/start')])  # the words choose nothing
        reply = {"reply_to_message": {"message_id": 1, "text": "Needs you: hello"}}
        self.assertEqual(write("yes", **reply)[0], [to("yes")])  # only what the human wrote goes
        # not the human in their private chat: nothing is said to them or kept, only counted
        for who in ({"user": 7}, {"user": 7, "chat": 42}, {"chat": 43}, {"group": True}):
            self.assertEqual(write("let me in", **who), ([], [], []), who)
            self.assertEqual(tg.calls and [c[0] for c in tg.calls if c[0] != "getUpdates"], [], who)
        self.wait_for(lambda: "Messages from others, refused: 4" in lines, "the count")
        self.assertNotIn("let me in", "".join(lines))
        self.assertEqual(write("changed my mind", key="edited_message"), ([], [], []))
        self.assertEqual(write(thread=1, forum_topic_edited={"name": "Mine"}), ([], [], []))  # Telegram's own, not the human's
        hello = "Hello. What you write here goes to your coteam assistant."
        for text in ("/start", "/start@x_bot go"):
            said, answers, marked = write(text, thread=7)
            self.assertEqual((said, [a[1:] for a in answers], marked), ([], [(None, hello)], []), text)  # as a normal message
        for more in ({"photo": [{}], "caption": "see this"}, {"voice": {}}, {"sticker": {}}, {"document": {}}, {"rich_message": {"blocks": []}}, {"widget": {}}):
            said, answers, _ = write(**more)
            self.assertEqual((said, [a[1:] for a in answers]), ([], [(None, "Only plain text can be sent to coteam for now.")]), more)
        for more in ({"forward_origin": {"type": "channel"}}, {"forward_origin": {"type": "user", "sender_user": {"is_bot": True}}},
                     {"via_bot": {"id": 5}}, {"sender_chat": {"id": -5}}):
            said, answers, _ = write("do this", **more)
            self.assertEqual((said, [a[2] for a in answers]), ([], ["What a bot or a channel wrote is not sent to coteam."]), more)
        self.assertEqual(write("a friend's words", forward_origin={"type": "user", "sender_user": {"is_bot": False}})[0], [to("a friend's words")])
        said, answers, marked = write("an hour ago", age=3700)
        self.assertEqual((said, answers, marked), ([], [(tg.updates[-1]["update_id"], None, "Too old, so it was not sent to the assistant. Send it again.")], []))
        # coteam says no: its reason, and no mark
        tg.say_answers = [(400, {"error": "no lead there"})]
        said, answers, marked = write("anyone")
        self.assertEqual((said, [a[2] for a in answers], marked), ([], ["Not sent: no lead there"], []))
        # coteam doesn't answer: tried again until it does, delivered once
        tg.say_answers = [None, None]
        tg.other["setMessageReaction"] = [(400, {"ok": False, "description": "Bad Request: REACTION_INVALID"})]
        self.assertEqual(write("patience")[0], [to("patience")])
        self.assertTrue(any("can't reach coteam" in x for x in lines), lines)
        self.assertFalse([x for x in lines if "REACTION" in x], lines)  # the mark is tried once, and its failure is nothing
        # sending goes on while the long poll hangs
        tg.slow, n = True, len(tg.method("getUpdates"))
        self.wait_for(lambda: len(tg.method("getUpdates")) > n, "the long poll")
        began = time.monotonic()
        tg.add("needs", "meanwhile")
        self.wait_for(lambda: any(x["text"].endswith("meanwhile") for x in tg.sent), "sent")
        self.assertLess(time.monotonic() - began, 10)
        self.stop_program(p)
        tg.slow = False
        # stopped and started again: what came meanwhile is delivered, nothing twice
        del tg.says[:], tg.sent[:]
        tg.write("while down")
        p, lines = run()
        handled(tg.updates[-1]["update_id"])
        self.assertEqual(tg.says, [to("while down")])
        self.stop_program(p)
        # after a quiet week Telegram's numbers may start lower: all that waits is asked for
        (data / "offset").write_text(json.dumps({"bot": "123", "next": 10 ** 9, "at": 0}))
        del tg.says[:], tg.updates[:]
        tg.write("after a week")
        p, lines = run()
        self.wait_for(lambda: tg.says == [to("after a week")], "delivered")
        handled(tg.updates[-1]["update_id"])
        self.assertLess(time.time() - json.loads((data / "offset").read_text())["at"], 60)  # the week counts from the last one read
        self.stop_program(p)
        # another bot's place means nothing to this one: it starts anew
        (data / "offset").write_text(json.dumps({"bot": "999", "next": 1, "at": time.time()}))
        del tg.says[:]
        p, lines = run("0.01")  # a minute of back-off after the 409
        self.assertEqual(write("new")[0], [to("new")])
        # another reader of the bot, then a token Telegram no longer knows: said, and the sending is not held up by it
        tg.other["getUpdates"] = [(409, {"ok": False, "description": "Conflict"}), (401, {"ok": False, "description": "Unauthorized"})]
        self.wait_for(lambda: any("so what you write can't be read" in x for x in lines), "409")
        self.wait_for(lambda: any("doesn't know this bot token" in x for x in lines), "401")
        n = len(tg.method("getUpdates"))
        del tg.sent[:]
        tg.add("needs", "still told")
        self.wait_for(lambda: tg.sent, "sent")
        self.assertEqual(len(tg.method("getUpdates")), n)  # reading is over until the next start
        self.stop_program(p)

    def test_the_telegram_program_sends_what_teams_need_along_with_your_next_words(self):
        tg = self.fake_telegram()
        data = self.root / "tg-data"
        p, lines = self.telegram_program(tg, token=self.TG_TOKEN, chat="42")
        self.wait_for(lambda: tg.polled > 1 and (data / "offset").is_file(), "started")
        def need(*items):
            """Each (team, text) as a need, waited until it was sent."""
            n = len(tg.method("sendMessage"))
            for team, text in items:
                tg.add("needs", text, team=team)
            self.wait_for(lambda: len(tg.method("sendMessage")) == n + len(items), "sent")

        def line(team, text):
            return f"team {team} ({team.title()}) needs you: {text}"

        def write(text, **more):
            """The `said` of what was posted for it: None for a post without, [] for no post."""
            del tg.says[:]
            n = next(tg.ids)
            tg.updates.append({"update_id": n, "message": {"message_id": n, "date": int(time.time()), "chat": {"id": 42, "type": "private"},
                                                           "from": {"id": 42}, "text": text, **more}})
            self.wait_for(lambda: json.loads((data / "offset").read_text())["next"] == n + 1, text)
            return [x.get("said") for x in tg.says]

        def quoting(who):
            return {"message_id": 1, "from": {"id": who}, "text": "Web needs you: question 0"}

        # the latest of each team, the last 5 teams; the assistant's own need and another team's answer are not taken along
        need(*[(t, "q") for t in "abcdef"], *[("b", f"again {n}") for n in range(5)])
        need(("assistant", "its own"))
        tg.add("answer", "done", team="web")
        last5 = [line(t, "q") for t in "cdef"] + [line("b", "again 4")]
        self.assertEqual(write("do it", chat={"id": 7, "type": "private"}), [])  # someone else's takes nothing
        self.assertEqual(write("/compact"), [None])  # nor does a command
        tg.say_answers = [(400, {"error": "no"})]
        self.assertEqual(write("yes"), [])  # not taken by coteam: they stay
        quote = "they are replying to this message of yours: Web needs you: question 0"
        self.assertEqual(write("yes, merge", reply_to_message=quoting(123)), [last5 + [quote]])
        from coteam_lib.messages import said_lines
        self.assertEqual(said_lines(last5 + [quote]), last5 + [quote])  # coteam keeps them all
        self.assertEqual(write("and again"), [None])  # the older ones of those teams went with it
        self.assertEqual(write("no", reply_to_message=quoting(123)), [[quote]])
        self.assertEqual(write("my own", reply_to_message=quoting(42)), [None])  # only a message of the bot's is quoted

        # a "yes" that waited in Telegram answers only what was on the phone when it was written, and drops only that
        need(("web", "merge?"))
        written = next(tg.ids)
        need(("web", "merge?"), ("web", "delete?"))
        self.assertEqual(write("yes", message_id=written), [[line("web", "merge?")]])
        self.assertEqual(write("yes"), [[line("web", "delete?")]])
        need(("web", "merge?"))
        written = next(tg.ids)
        need(("web", "merge?"))  # the same words again, after it was written
        self.assertEqual(write("yes", message_id=written), [[line("web", "merge?")]])
        self.assertEqual(write("and that"), [[line("web", "merge?")]])

        # what Telegram refused never reached the phone, and without its id there is no telling when it did: neither goes along
        tg.answers = [(400, {"ok": False, "description": "Bad Request: no"}), (200, {"ok": True, "result": True})]
        need(("ops", "refused"), ("ops", "no id"))
        need(("web", "arrived"))
        self.assertEqual(write("yes"), [[line("web", "arrived")]])
        self.stop_program(p)

    def test_the_telegram_program_keeps_reading_what_you_write(self):
        tg = self.fake_telegram()
        data = self.root / "tg-data"
        data.mkdir(parents=True)
        (data / "topics.json").write_text("{")  # an earlier version's file does no harm
        offset = data / "offset"
        offset.write_text(json.dumps({"bot": "123", "next": 0, "at": time.time()}))
        said = lambda: [x["text"] for x in tg.says]
        saved = lambda: json.loads(offset.read_text())["next"]

        def run():
            return self.telegram_program(tg, token=self.TG_TOKEN, chat="42")

        # long messages, more than one answer of Telegram's should be read at once: a few are asked for, and a big answer is read
        tg.write("x", user=7, reply_to_message={"text": "я" * 200000})
        for _ in range(12):
            tg.write("я" * 4096, user=7)
        pile = tg.write("after the pile", thread=1)
        p, lines = run()
        self.wait_for(lambda: said() == ["after the pile"], "the pile")
        self.assertEqual({c[1]["limit"] for c in tg.method("getUpdates")}, {10})
        self.assertFalse([x for x in lines if "damaged" in x], lines)
        # the place can't be saved: said, reading goes on, nothing twice; nor does an odd update end it
        # asked for what follows the pile: the program is done saving, so offset.tmp is free to plant
        self.wait_for(lambda: any(c[1]["offset"] == pile + 1 for c in tg.method("getUpdates")), "the pile's place saved")
        (data / "offset.tmp").mkdir()
        tg.write("one", thread=1)
        self.wait_for(lambda: said()[-1] == "one", "one")
        tg.write("odd", thread=1, date="x")
        tg.other["getUpdates"] = [(200, {"ok": True, "result": [{"message": {}}]})]
        tg.write("two", thread=1)
        self.wait_for(lambda: said()[-1] == "two", "two")
        (data / "offset.tmp").rmdir()
        last = tg.write("three", thread=1)
        self.wait_for(lambda: saved() == last + 1, "saved again")
        self.assertEqual(said(), ["after the pile", "one", "two", "three"])
        for line in ("can't save how far", "couldn't be handled", "without a number"):
            self.assertTrue([x for x in lines if line in x], (line, lines))
        # stopped while the mark is being set: coteam has it, so it is not sent again
        def marked(n):
            self.wait_for(lambda: any(c[1]["message_id"] == n for c in tg.method("setMessageReaction")), "the mark")

        marked(last)  # the one before: arriving after `hang` is set, it would hold the program up
        tg.hang = "setMessageReaction"
        last = tg.write("once", thread=1)
        marked(last)
        self.assertEqual(saved(), last + 1)
        self.stop_program(p)
        # stopped while a refusal is being answered: tried again, so it isn't lost without a word
        tg.hang, tries = "sendMessage", len(tg.method("sendMessage"))
        tg.say_answers = [(400, {"error": "no"})]
        p, lines = run()
        refused = tg.write("refused", thread=1)
        self.wait_for(lambda: len(tg.method("sendMessage")) > tries, "the answer")
        self.assertEqual(saved(), refused)
        self.stop_program(p)
        tg.hang = ""
        offset.write_text("{")
        p, lines = run()
        self.wait_for(lambda: any("is damaged" in x for x in lines), "damaged")
        self.wait_for(lambda: offset.read_text() != "{" and saved() == refused + 1, "what waited is passed over")
        self.assertEqual(said()[-1], "once")
        self.stop_program(p)

    def test_the_telegram_program_waits_for_coteam_and_goes_on_after_any_error(self):
        m = self.telegram_module()
        m.local.open = unittest.mock.MagicMock()
        self.assertEqual(m.post("http://127.0.0.1:1", "x", time.time(), []), "")
        self.assertEqual(m.local.open.call_args.kwargs, {"timeout": m.OLD})  # a try given up would still be carried out

        class Stop(BaseException):
            pass

        (self.root / "offset").write_text(json.dumps({"bot": "123", "next": 5, "at": time.time()}))
        said = []
        m.say, m.wait, m.take = said.append, lambda s: None, unittest.mock.Mock(return_value=True)
        m.updates = unittest.mock.Mock(side_effect=[[{"update_id": 5, "message": {}}], RuntimeError(), [], Stop()])
        with self.assertRaises(Stop):
            m.listen(self.TG_TOKEN, 42, str(self.root), "")
        self.assertEqual([c.args[1] for c in m.updates.call_args_list], [5, 6, 6, 6])
        self.assertEqual(said, ["Reading what you write failed (RuntimeError); trying again."])

    def telegram_module(self, api=""):
        """plugins/telegram's program loaded into this process, to call its parts."""
        with unittest.mock.patch.dict(os.environ, {"COTEAM_TELEGRAM_API": api}):
            spec = importlib.util.spec_from_file_location("telegram_plugin", ROOT / "plugins" / "telegram" / "server.py")
            m = importlib.util.module_from_spec(spec)
            spec.loader.exec_module(m)
            return m

    def test_the_telegram_message_has_the_beginning_of_the_answer(self):
        m = self.telegram_module()
        long = "word " * 39 + "🙂" * 8 + " tail" * 10  # the emoji word doesn't fit: left out whole
        cases = [
            # a report: its first lines are passed over, however they are marked up, and a heading with prose after it
            ("Branch: coteam/x\nCommit: abc1234\n- **Tests:** 9 OK\nScreenshots: /tmp/a.png\nNot checked: Linux.\n\n## Done\n\n"
             "The `say` command now takes **--topic**, see [the README](https://example.com/a_(b)). Nothing else changed.",
             "The say command now takes --topic, see the README. Nothing else changed."),
            ("Готово.\n\nЧаты теперь открываются быстрее 🙂.", "Готово. Чаты теперь открываются быстрее 🙂."),
            ("- first thing\n* [x] second thing:\n2) third", "first thing; second thing: third"),
            ("```choice\nMerge?\n- yes\n- no\n```\n~~~\n```\n~~~", "answered"),
            ("````\n```\nstill code\n````\nAfter the code.", "After the code."),
            ("```code``` on one line is prose", "code on one line is prose"),
            # a fence may open in a list item; its closing one must not swallow what follows
            ("Two steps:\n1. ```sh\nrm -rf build\nexport TOKEN=abc\n```\n2. Then run the tests.\nAll is fine now.",
             "Two steps: Then run the tests. All is fine now."),
            # a report's lines go up to the next blank line, also after prose: values below a label, a wrapped one
            ("Screenshots:\n/tmp/a.png\n/tmp/b.png\nNot checked: the real API,\nand Linux.\n\nMerged.", "Merged."),
            ("Готово, отчёт ниже.\nBranch: x\nCommit: abc1234\nмелочь\n\nОсталось проверить.", "Готово, отчёт ниже. Осталось проверить."),
            # between backticks nothing is taken for markup
            ("Use `x**2` on `src/**/*.py` via `handlers[name](event)`, see [`a.py`](u) and **bold**.",
             "Use x**2 on src/**/*.py via handlers[name](event), see a.py and bold."),
            ("| a | b |\n|---|---|\n| 1 | 2 |\n> quoted\n---\n* * *\n![shot](/tmp/a.png)\nOnly this is said.", "Only this is said."),
            ("Here is the fix:\n```\nunclosed\nmore", "Here is the fix:"),
            ("## Summary\n```\ncode\n```", "Summary"),
            ("#42 is fixed", "#42 is fixed"),
            # a long one: whole sentences while they fit; a very short first one takes the next along
            ("The first sentence is long enough. " + "X " * 200, "The first sentence is long enough."),
            ("Done. " + "y " * 200, "Done. " + "y " * 96 + "y…"),
            # no sentence ends inside a name, a version or before a small letter
            ("See example.com, v0.4.0 and server.py, e.g. " + "z " * 200, "See example.com, v0.4.0 and server.py, e.g. " + "z " * 77 + "z…"),
            (long, "word " * 38 + "word…"),
            ("я" * 300, "я" * 200 + "…"),
            ("", "answered"),
            (None, "answered"),
            (["not a text"], "answered"),
        ]
        for text, said in cases:
            with self.subTest(text=str(text)[:40]):
                got = m.message({"kind": "answer", "team": "assistant", "member": "lead", "text": text})
                self.assertEqual(got, said)
        # a summary goes whole, as one plain line; without words in it, the gist
        for summary, said in (("The **tests** pass.\nSee `x`. " + "Long. " * 60, "The tests pass. See x. " + "Long. " * 59 + "Long."),
                              ("", "The answer."), (" \n ", "The answer."), (7, "The answer.")):
            with self.subTest(summary=str(summary)[:40]):
                got = m.message({"kind": "answer", "team": "assistant", "member": "lead", "text": "The answer.", "summary": summary})
                self.assertEqual(got, said)
        started = time.monotonic()
        for odd in ("[" * 16000, "[a](" * 4000, "[a](()" * 2600, "![" * 8000, "." * 16000, "a." * 8000, "- " * 8000, "`[" * 8000):
            m.gist(odd)
        self.assertLess(time.monotonic() - started, 2)

    def test_the_telegram_program_saves_its_place_before_and_after_each_message(self):
        tg = self.fake_telegram()
        data = self.root / "tg-data"
        data.mkdir(parents=True)
        cursor = data / "cursor"
        cursor.write_text("0")
        tg.add("needs", "one")
        tg.add("needs", "two")
        # where the place can't be saved, nothing is sent: it would be sent again at every restart
        (data / "cursor.tmp").mkdir()
        p, _ = self.telegram_program(tg, token=self.TG_TOKEN, chat="42")
        self.assertNotEqual(p.wait(10), 0)
        self.assertEqual(tg.calls, [])
        (data / "cursor.tmp").rmdir()
        # stopped between two sends of one page: the first is noted already
        tg.answers = [None, (429, {"ok": False, "parameters": {"retry_after": 3600}})]
        p, _ = self.telegram_program(tg, token=self.TG_TOKEN, chat="42")
        self.wait_for(lambda: len(tg.method("sendMessage")) == 2, "the second")
        self.assertEqual(cursor.read_text(), "1")
        self.stop_program(p)
        p, _ = self.telegram_program(tg, token=self.TG_TOKEN, chat="42")
        self.wait_for(lambda: cursor.read_text() == "2", "the second, at last")
        self.assertEqual([x["text"].split()[-1] for x in tg.sent], ["one", "two"])

    def test_the_telegram_program_waits_as_long_as_the_error_calls_for(self):
        m = self.telegram_module()
        waits, said = [], []

        class Parked(Exception):
            pass

        m.wait, m.say, m.park = waits.append, said.append, unittest.mock.Mock(side_effect=Parked)

        def held(code, why="no", retry_after=None, times=8):
            del waits[:]
            delay = 0
            for _ in range(times):
                delay = m.hold(m.Failed(code, why, retry_after), delay)
            return waits[:]

        growing, long = [5, 10, 20, 40, 80, 160, 300, 300], [60, 120, 240, 480, 600, 600, 600, 600]
        for code, why, want in ((403, "blocked", long), (400, "Bad Request: chat not found", long), (409, "a webhook", long),
                                (500, "oops", growing), (502, "bad gateway", growing), (0, "can't reach Telegram", growing), (429, "slow down", growing)):
            self.assertEqual(held(code, why), want, (code, why))
        self.assertEqual(held(429, retry_after=7, times=3), [7, 7, 7])
        self.assertEqual((m.hold(m.Failed(429, "no", 7), 40), said[-1]), (40, "Telegram asks to wait 7 s"))  # the growing wait is left as it was
        del said[:]
        with unittest.mock.patch.object(m, "call", side_effect=[m.Failed(429, "no", 7), None]):
            self.assertEqual(m.send(self.TG_TOKEN, 42, "x"), 0)  # taken, with no id to go by
        self.assertEqual(said, ["Telegram asks to wait 7 s", "Telegram takes messages again."])  # the page's last line isn't left waiting
        for code in (401, 404):
            with self.assertRaises(Parked):
                m.hold(m.Failed(code, "no"), 0)

        def failed(code, answer):
            body = io.BytesIO(json.dumps(answer).encode())
            with unittest.mock.patch.object(m.telegram, "open", side_effect=urllib.error.HTTPError("u", code, "", {}, body)):
                with self.assertRaises(m.Failed) as got:
                    m.call(self.TG_TOKEN, "sendMessage", {}, 1)
            return got.exception

        for asked, taken in ((3600, 3600), (3601, 3601), (10 ** 9, 86400), (0, None), (-5, None), ("7", None)):
            self.assertEqual(failed(429, {"ok": False, "parameters": {"retry_after": asked}}).retry_after, taken, asked)
        # a character that isn't shown, inside the token, doesn't hide it
        self.assertEqual(failed(400, {"ok": False, "description": f"no {self.TG_TOKEN[:6]}\x00{self.TG_TOKEN[6:]} here"}).why, "no ••• here")

    def test_the_telegram_program_waits_out_coteam_and_drops_what_grew_old_meanwhile(self):
        m = self.telegram_module()
        now, waits, said, sent = [time.time()], [], [], []
        m.say = said.append
        answers = [OSError("refused"), io.BytesIO(b"<html>"), io.BytesIO(b'{"next": 3}')]
        with unittest.mock.patch.object(m.local, "open", side_effect=answers):
            m.wait = waits.append
            self.assertEqual(m.feed("http://127.0.0.1:1"), {"next": 3})
        self.assertEqual((waits, said[0]), ([10, 10], "can't read the news from coteam (OSError); trying again"))

        class Done(Exception):
            pass

        def wait(seconds):
            now[0] += 4000  # more than an hour passes while it waits

        def call(token, method, params, timeout):
            sent.append(params["text"])
            if len(sent) == 1:
                raise m.Failed(502, "bad gateway")

        item = {"id": 1, "ts": time.strftime("%Y-%m-%dT%H:%M:%S+00:00", time.gmtime(now[0])), "kind": "needs", "team": "assistant", "member": "lead", "text": "x"}
        m.time = types.SimpleNamespace(time=lambda: now[0])  # this copy of the module only
        m.wait, m.call, m.topics_off, m.listen = wait, call, lambda *a: None, lambda *a: None
        m.feed = unittest.mock.Mock(side_effect=[{"items": [item], "next": 1}, {"items": [], "next": 1}, Done])
        data = self.root / "tg-data"
        data.mkdir(parents=True)
        (data / "cursor").write_text("0")
        with self.assertRaises(Done):
            m.tell(self.TG_TOKEN, 42, str(data), "u")
        self.assertEqual(sent, ["Needs you: x", "1 older message not sent"])

    def test_the_telegram_program_checks_certificates_and_cuts_as_telegram_counts(self):
        load = self.telegram_module
        for elsewhere in ("", "http://127.0.0.1:1@example.invalid", "http://example.invalid:80", "https://127.0.0.1:1"):
            self.assertEqual(load(elsewhere).TEST_API, "")
        m = load("")
        self.assertEqual(m.API, "https://api.telegram.org")
        # the real Telegram's opener follows no redirect either: the fake's tests only reach the other one
        self.assertIsNot(m.telegram, m.local)
        self.assertTrue(any(isinstance(h, m.NoRedirect) for h in m.telegram.handlers))
        for error, said in ((ssl.SSLCertVerificationError(1, "certificate verify failed"), "certificate can't be checked"),
                            (ConnectionRefusedError(), "can't reach Telegram (ConnectionRefusedError)")):
            with unittest.mock.patch.object(m.telegram, "open", side_effect=urllib.error.URLError(error)) as opened:
                with self.assertRaises(m.Failed) as got:
                    m.call(self.TG_TOKEN, "sendMessage", {}, 1)
            self.assertEqual(opened.call_args[0][0].full_url, f"https://api.telegram.org/bot{self.TG_TOKEN}/sendMessage")
            self.assertEqual((got.exception.code, said in got.exception.why, "SeCrEt" in got.exception.why), (0, True, False))
        units = lambda t: len(t.encode("utf-16-le")) // 2
        self.assertEqual(m.fit("x" * 4096), "x" * 4096)
        self.assertEqual(m.fit("x" * 5000), "x" * 4095 + "…")
        cut = m.fit("x" + "😀" * 3000)  # two units each: the half that would be left goes
        self.assertEqual((cut, units(cut)), ("x" + "😀" * 2047 + "…", 4096))
        self.assertEqual(m.fit("a\ud800b"), "a\ufffdb")


if __name__ == "__main__":
    unittest.main()
