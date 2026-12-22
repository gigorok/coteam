"""Plugins: manifests, settings, themes, calls, programs, the feed: python3 tests/par.py -k test_plugins."""
# Before you change this, read docs/dev/tests.md and docs/dev/plugins.md.
from base import *


# What the Plugins page needs of a fake DOM on top of each harness's N: a parent, a dataset, classList, style, a dialog's open and close.
FAKE_DOM = r"""
const paintVia = () => {};  // app.js repaints the chat's via marks for every list it reads
{ const append = N.prototype.append;
  N.prototype.append = function (...k) { append.apply(this, k); for (const n of k) if (n && n.tag) n.parent = this; };
  Object.defineProperties(N.prototype, {
    parentNode: { get() { return this.parent; } }, lastChild: { get() { return this.kids[this.kids.length - 1]; } }, isConnected: { get() { return true; } },
    dataset: { get() { return this._ds ||= this.props["data-plug"] ? { plug: this.props["data-plug"] } : {}; } },
    classList: { get() { const n = this; return { contains: c => (n.className || "").split(" ").includes(c), toggle: (c, on) => { const l = (n.className || "").split(" ").filter(x => x && x !== c); if (on) l.push(c); n.className = l.join(" "); } }; } },
    style: { get() { return this._st ||= { vars: {}, setProperty(k, v) { this.vars[k] = v; } }; } } });
  Object.assign(N.prototype, { closest(t) { for (let n = this; n; n = n.parent) if (n.tag === t) return n; return null; }, focus() { this.focused = (this.focused || 0) + 1; },
    showModal() { this.open = true; }, close() { this.open = false; this.onclose?.(); } }); }
"""

# The lead's `Needs you:` line: (status file, what it asks for; "" for nothing). One rule with three copies (needs_line in
# turns.py, needs in plugins/talk/server.py, needsOf in app.js), which all run this list.
NEEDS = [
    ("done\nNeeds you: merge it", "merge it"), ("idle\n**Now:** x\n**Needs you:** pick the layout.\n**Open:** y", "pick the layout."),
    # bold, a dash bullet, backticks, any case, an indented line, spaces around the colon
    ("- Needs you: dash", "dash"), ("- **Needs you:** x", "x"), ("- **Needs you**: both", "both"), ("**Needs you**: `x`", "x"),
    ("**Needs you:** a `b` **c**", "a b c"), ("NEEDS YOU: upper", "upper"), ("needs you: lower", "lower"), ("done\n  NEEDS YOU : pick one", "pick one"),
    ("needs you : **now**", "now"), ("Needs you\t: approve", "approve"), ("Needs you:approve", "approve"), ("Needs you:\tapprove", "approve"),
    # nothing is asked
    ("**Needs you:** none", ""), ("**Needs you:** none.", ""), ("Needs you: None.", ""), ("Needs you: `none`", ""), ("Needs you: none (all done)", ""),
    ("Needs you: none right now (waiting for concept)", ""), ("Needs you: none (optional: ...)", ""), ("Needs you: nothing", ""),
    ("needs you: Nothing right now.", ""), ("Needs you: nothing for now", ""), ("Needs you: -", ""), ("Needs you: —", ""), ("Needs you: —.", ""), ("Needs you: .", ""),
    # an empty value, or no line at all; the next line is not the value
    ("Needs you:", ""), ("**Needs you:**", ""), ("Needs you:\nOpen: x", ""), ("idle\n**Now:** x", ""), ("idle", ""), ("", ""),
    # words that only start like "none", and a value with a dash of its own
    ("Needs you: merge X", "merge X"), ("Needs you: nonesuch", "nonesuch"), ("Needs you: nonessential files", "nonessential files"),
    ("Needs you: nonexistent file fix", "nonexistent file fix"), ("Needs you: nonetheless merge X", "nonetheless merge X"),
    ("Needs you: nothingness review", "nothingness review"), ("Needs you: - merge X", "- merge X"),
    # not the label: inside a sentence or backticks, no colon, two spaces, another bullet or a quote
    ("we Needs you: mid-line", ""), ("It needs you: no", ""), ("Nobody needs you: x", ""), ("`Needs you:` x", ""), ("Needs you to merge", ""),
    ("Needs  you: x", ""), ("* Needs you: x", ""), ("> Needs you: x", ""),
    # code blocks are not told apart
    ("```\nNeeds you: in a block\n```", "in a block"),
    # several lines: the first one counts
    ("Needs you: first\nNeeds you: second", "first"), ("Needs you: none\nNeeds you: second", ""),
    # other languages: after the label as written (only the English "none" and "nothing" are nothing); the label itself is English
    ("Needs you: выбрать вариант", "выбрать вариант"), ("Needs you: нет", "нет"), ("Нужно от тебя: x", ""),
    # a long line comes whole. (The page is only served the first 2000 characters of a lead's status: views.py member_view.)
    ("Needs you: " + "x" * 5000, "x" * 5000),
]
# Where the page's copy differs from the two Python ones today: (status, Python's, the page's)
NEEDS_DIFFERS = [
    ("Needs you: x\u2028", "x", ""), ("Needs you: a\u2028b", "a\u2028b", ""),  # JavaScript's "." stops at U+2028, Python's doesn't
    ("\ufeffNeeds you: x", "", "x"),  # a byte order mark is a space to JavaScript's \s, not to Python's
    ("Needs you: x\r", "x", ""),  # not met in use: files are read with "\r\n" turned into "\n"
]


class PluginsTest(CoteamTest):
    def test_plugins_are_found_checked_and_listed(self):
        good = {"api": 1, "name": "Good", "about": "does it", "settings": [
            {"key": "model", "label": "Model", "type": "file", "hint": "the file"},
            {"key": "bin", "label": "Program", "type": "program", "default": "python3"}],
            "calls": {"go": {"timeout": 5}}, "turn": {"note": "hi {lang}", "fields": {"lang": {"": "x", "*": "y"}}, "cut": "voice"}}
        self.plugin("good", good, server_py="print('{}')", page_mjs="export {}", page_css="a{}")
        self.plugin("css-only", {"api": 1}, page_css="a{}")
        bad = {"bad-api": {"api": 2}, "bool-api": {"api": True}, "no-api": {}, "newer": {"api": 1, "hooks": [], "strings": {}}, "newer-event": {"api": 1, "events": ["answer", "boot"]}, "bad-events": {"api": 1, "events": "answer"},
               "newer-type": {"api": 1, "settings": [{"key": "k", "type": "colour"}]}, "newer-call": {"api": 1, "calls": {"a": {"reply": "audio/wav", "stream": True}}},
               "run-call": {"api": 1, "calls": {"run": {}}}, "bool-timeout": {"api": 1, "calls": {"a": {"timeout": True}}},
               "long-timeout": {"api": 1, "calls": {"a": {"timeout": 121}}}, "html-reply": {"api": 1, "calls": {"a": {"reply": "text/html"}}},
               "rel-path": {"api": 1, "settings": [{"key": "k", "type": "file", "default": "rel/x"}]},
               "dup-key": {"api": 1, "settings": [{"key": "k", "type": "file"}, {"key": "k", "type": "file"}]},
               "cut-topic": {"api": 1, "turn": {"cut": "topic"}}, "turn-list": {"api": 1, "turn": []}, "no-server": {"api": 1, "calls": {"a": {}}},
               "bad-value": {"api": 1, "turn": {"fields": {"f": {"a b": "x"}}}}, "always-word": {"api": 1, "turn": {"always": "yes"}}, "nan": '{"api": 1, "calls": {"a": {"timeout": NaN}}}',
               "not-json": "{", "list": "[]", "deep": "[" * 50000, "huge": json.dumps({"api": 1, "about": "x" * 70000}), "latin": b"\xff"}
        for pid, m in bad.items():
            if isinstance(m, bytes):
                self.plugin(pid, "")
                (self.root / "plugins" / pid / "plugin.json").write_bytes(m)
            else:
                self.plugin(pid, m)
        self.plugin("Not_An_Id", {"api": 1})  # the folder's name is no id
        (self.root / "plugins" / "empty").mkdir()
        (self.root / "plugins" / "linked").symlink_to(self.root / "plugins" / "good")  # a folder that is a link
        linkfile = self.plugin("linkfile", {"api": 1})
        (linkfile / "page.mjs").symlink_to(self.root / "plugins" / "good" / "page.mjs")
        hard = self.plugin("hardlink", {"api": 1})
        (self.tmp / "h.css").write_text("a{}")
        os.link(self.tmp / "h.css", hard / "page.css")
        fifo = self.plugin("fifo", {"api": 1})
        os.mkfifo(fifo / "server.py")
        (self.root / "plugins" / "afile").write_text("x")  # not a folder at all
        self.background_api()
        by, why = self.plugins_api()
        self.assertIsNone(why)
        self.assertEqual(sorted(p for p, x in by.items() if x["error"] is None and not x["shipped"]), ["css-only", "good"])  # (what the repo ships is listed too)
        self.assertTrue(all(not x["on"] for x in by.values()))  # off until the human switches it on
        self.assertEqual((by["good"]["name"], by["good"]["about"], by["good"]["parts"], by["good"]["shipped"]), ("Good", "does it", ["page", "turn", "program"], False))
        self.assertEqual(by["good"]["path"], str(self.root.resolve() / "plugins" / "good"))
        self.assertEqual(by["css-only"]["parts"], ["page"])
        self.assertEqual([(s["key"], s["type"], s["value"], s["found"]) for s in by["good"]["settings"]], [("model", "file", "", False), ("bin", "program", "python3", True)])
        errors = {p: x["error"] for p, x in by.items()}
        for pid, text in {"bad-api": "made for another coteam (api 2", "bool-api": "api must be a number", "no-api": "api must be a number",
                          "newer": "needs a newer coteam: `hooks`, `strings`", "newer-event": "needs a newer coteam: `event boot`", "bad-events": "events must be a list of names", "newer-type": "needs a newer coteam: `type colour`",
                          "newer-call": "needs a newer coteam: `calls.a.stream`", "run-call": "run is reserved", "bool-timeout": "timeout must be a number",
                          "long-timeout": "timeout must be a number from 0 to 120", "html-reply": "reply must be", "rel-path": "default must be an absolute path",
                          "dup-key": "not repeated", "cut-topic": "turn.cut", "turn-list": "turn must be an object", "no-server": "calls need a server.py",
                          "bad-value": "not a short word", "always-word": 'turn.always must be true, false or "assistant"', "nan": "not valid JSON", "not-json": "not valid JSON", "list": "must be a JSON object",
                          "deep": "not valid JSON", "huge": "over 64 KB", "latin": "not valid JSON", "Not_An_Id": "not a plugin id", "empty": "no plugin.json",
                          "linked": "not a plain folder", "linkfile": "page.mjs is not a plain file", "hardlink": "page.css is not a plain file",
                          "fifo": "server.py is not a plain file", "afile": "not a plain folder"}.items():
            self.assertIn(text, errors[pid] or "", pid)
        self.assertNotIn("css-only", errors["good"] or "")
        for pid in ("bad-api", "newer", "linkfile", "Not_An_Id"):  # nothing invalid can be switched on, and nothing is written for it
            code, _, body = self.web("/api/plugin", {"id": pid, "on": True})
            self.assertEqual((code, errors[pid] in json.loads(body)["error"]), (400, True), pid)
        self.assertFalse((self.root / "plugins.json").exists())
        self.assertEqual(self.web("/api/plugin", {"id": "nope", "on": True})[0], 400)

    def test_plugins_are_switched_and_their_settings_saved(self):
        manifest = {"api": 1, "settings": [{"key": "model", "type": "file"}, {"key": "bin", "type": "program", "default": "python3"}],
                    "turn": {"note": "n", "cut": "voice"}}
        self.plugin("one", manifest, page_mjs="export const x = 1", page_css="a{}")
        self.plugin("two", {"api": 1, "turn": {"cut": "voice"}})
        self.background_api()
        state = self.root / "plugins.json"
        # the file may hold entries and keys this version doesn't know (a later one, or a plugin that is gone): a save keeps them
        state.write_text(json.dumps({"future": {"on": True, "x": [1]}, "one": {"on": False, "later": {"a": 1}, "settings": {"zzz": "/z"}}}))
        for f in ("page.mjs", "page.css"):  # off: nothing is served
            self.assertEqual(self.web(f"/plugins/one/{f}")[0], 404)
        by, _ = self.plugins_api()
        self.assertFalse(by["one"]["on"])
        code, _, body = self.web("/api/plugin", {"id": "one", "on": "yes"})
        self.assertEqual(code, 400)
        code, _, body = self.web("/api/plugin", {"id": "one", "on": True, "settings": {"model": str(self.tmp / "m.pt"), "bin": "nothing-here"}})
        self.assertEqual(code, 200)
        one = {p["id"]: p for p in json.loads(body)["plugins"]}["one"]  # the reply is the whole list
        self.assertEqual((one["on"], [(s["key"], s["value"], s["found"]) for s in one["settings"]]),
                         (True, [("model", str(self.tmp / "m.pt"), False), ("bin", "nothing-here", False)]))
        (self.tmp / "m.pt").write_text("x")
        self.assertTrue(next(s for s in self.plugins_api()[0]["one"]["settings"] if s["key"] == "model")["found"])
        saved = json.loads(state.read_text())
        self.assertEqual(saved["future"], {"on": True, "x": [1]})
        self.assertEqual(saved["one"], {"on": True, "later": {"a": 1}, "settings": {"zzz": "/z", "model": str(self.tmp / "m.pt"), "bin": "nothing-here"}})
        self.assertFalse((self.root / "plugins.json.tmp").exists())
        # on: its files are served, and only those two, as scripts and styles
        code, headers, body = self.web("/plugins/one/page.mjs")
        self.assertEqual((code, headers["Content-Type"], headers["X-Content-Type-Options"], body), (200, "text/javascript; charset=utf-8", "nosniff", b"export const x = 1"))
        self.assertEqual(self.web("/plugins/one/page.css")[1]["Content-Type"], "text/css; charset=utf-8")
        for f in ("server.py", "plugin.json", "..%2fone%2fpage.css", "page.css/x"):
            self.assertEqual(self.web(f"/plugins/one/{f}")[0], 404, f)
        self.assertEqual(self.web("/plugins/%2e%2e/page.css")[0], 404)
        # an empty value clears a setting (the default shows again); a wrong one is refused and changes nothing
        for bad in ({"model": "relative/m.pt"}, {"nokey": "/x"}, {"model": 5}, {"model": ["/x"]}, {"bin": "a/b"}):
            self.assertEqual(self.web("/api/plugin", {"id": "one", "settings": bad})[0], 400, bad)
        self.assertEqual(json.loads(state.read_text())["one"]["settings"]["bin"], "nothing-here")
        self.assertEqual(self.web("/api/plugin", {"id": "one", "settings": {"bin": ""}})[0], 200)
        self.assertEqual(json.loads(state.read_text())["one"]["settings"], {"zzz": "/z", "model": str(self.tmp / "m.pt")})
        self.assertEqual(self.plugins_api()[0]["one"]["settings"][1]["value"], "python3")
        # two plugins that are on can't share a tag
        code, _, body = self.web("/api/plugin", {"id": "two", "on": True})
        self.assertEqual((code, "<voice> is already used by one" in json.loads(body)["error"]), (400, True))
        self.assertTrue(json.loads(state.read_text())["one"]["on"])
        self.assertNotIn("two", json.loads(state.read_text()))
        # off again: the files stop, the entry stays with its settings
        self.assertEqual(self.web("/api/plugin", {"id": "one", "on": False})[0], 200)
        self.assertEqual(self.web("/plugins/one/page.mjs")[0], 404)
        self.assertEqual(json.loads(state.read_text())["one"]["settings"]["model"], str(self.tmp / "m.pt"))
        self.assertEqual(self.web("/api/plugin", {"id": "two", "on": True})[0], 200)  # now the tag is free
        # a file that went wrong after the switch: not served, and the plugin is no longer on
        (self.root / "plugins" / "two" / "plugin.json").write_text("{")
        by, _ = self.plugins_api()
        self.assertEqual((by["two"]["on"], by["two"]["error"]), (False, "plugin.json is not valid JSON"))

    def test_plugin_secret_and_text_settings_keep_the_secret_in_a_file_of_its_own(self):
        manifest = {"api": 1, "settings": [{"key": "token", "type": "secret"}, {"key": "who", "type": "text", "default": "me"}],
                    "calls": {"say": {}, "fail": {}}}
        # the program says what it was given, and a careless one puts it on stderr
        program = ("import json, os, sys\nd = json.loads(sys.stdin.readline())\n"
                   "if sys.argv[1] == 'fail':\n    sys.exit('99%\\rbad token ' + '\\x0c'.join((d['settings']['token'][:4], d['settings']['token'][4:])) + ' ' + 'x' * 400)\n"
                   "print(json.dumps({'got': d['settings'], 'argv': sys.argv[1:], 'env': [k for k, v in os.environ.items() if d['settings'].get('token', '-') in v]}))")
        self.plugin("tell", manifest, server_py=program)
        self.background_api()
        secrets, state = self.root / "plugin-secrets.json", self.root / "plugins.json"
        by = lambda: self.plugins_api()[0]["tell"]["settings"]  # noqa: E731
        self.assertEqual([(x["key"], x["value"], x["found"], x.get("set")) for x in by()], [("token", "", False, False), ("who", "me", True, None)])
        # what other versions or plugins keep there stays, and a leftover staged file doesn't lend its mode
        secrets.write_text(json.dumps({"gone": {"k": "v"}, "tell": {"later": "l"}}))
        staged = self.root / "plugin-secrets.json.tmp"
        staged.write_text("")
        staged.chmod(0o666)
        token = "123456:AAH-secret_token"
        code, _, body = self.web("/api/plugin", {"id": "tell", "on": True, "settings": {"token": token, "who": "4 2"}})
        self.assertEqual(code, 200)
        self.assertNotIn(token.encode(), body)
        self.assertEqual(stat.S_IMODE(secrets.stat().st_mode), 0o600)
        self.assertEqual(json.loads(secrets.read_text()), {"gone": {"k": "v"}, "tell": {"later": "l", "token": token}})
        self.assertNotIn(token, state.read_text())
        self.assertFalse(staged.exists())
        self.assertEqual([(x["value"], x["found"], x.get("set")) for x in by()], [("", True, True), ("4 2", True, None)])
        self.assertNotIn(token.encode(), self.web("/api/plugins")[2])
        # the program gets it on stdin, never as an argument or in its environment
        code, _, body = self.web("/api/plugin-call", {"id": "tell", "call": "say"})
        self.assertEqual((code, json.loads(body)), (200, {"got": {"token": token, "who": "4 2"}, "argv": ["say"], "env": []}))
        code, _, body = self.web("/api/plugin-call", {"id": "tell", "call": "fail"})
        error = json.loads(body)["error"]
        self.assertEqual((code, error.startswith("bad token ••• x"), len(error)), (400, True, 300))
        # a value that is no line of text is refused without being repeated; nothing changes
        for bad in ("two\nlines", "tab\there", "nul\0", "u\u2028v", "x" * 501, 5, ["x"]):
            for key in ("token", "who"):
                code, _, body = self.web("/api/plugin", {"id": "tell", "settings": {key: bad}})
                self.assertEqual((code, json.loads(body)["error"]), (400, f"{key}: give one line of at most 500 characters"), bad)
        self.assertEqual(json.loads(secrets.read_text())["tell"]["token"], token)
        # a damaged file is never written over, and nothing else is saved with a secret it can't take
        good, before = secrets.read_bytes(), state.read_bytes()
        secrets.write_bytes(b"{" + token.encode())
        data = json.loads(self.web("/api/plugins")[2])
        self.assertIn("plugin-secrets.json is damaged", data["error"])
        self.assertNotIn(token, data["error"])
        code, _, body = self.web("/api/plugin", {"id": "tell", "settings": {"token": "new-token", "who": "other"}})
        self.assertEqual(code, 400)
        self.assertNotIn(b"new-token", body)
        self.assertEqual((secrets.read_bytes(), state.read_bytes()), (b"{" + token.encode(), before))
        secrets.write_bytes(good)
        # "" clears it
        self.assertEqual(self.web("/api/plugin", {"id": "tell", "settings": {"token": ""}})[0], 200)
        self.assertEqual(json.loads(secrets.read_text())["tell"], {"later": "l"})
        self.assertFalse(by()[0]["set"])
        # a secret has no default, and a text's default is a line too
        self.plugin("d1", {"api": 1, "settings": [{"key": "k", "type": "secret", "default": "x"}]})
        self.plugin("d2", {"api": 1, "settings": [{"key": "k", "type": "text", "default": "a\nb"}]})
        got = self.plugins_api()[0]
        self.assertIn("a secret has no default", got["d1"]["error"])
        self.assertIn("default must be one line", got["d2"]["error"])

    def test_a_damaged_plugins_file_turns_everything_off_and_is_never_overwritten(self):
        self.plugin("one", {"api": 1}, page_css="a{}")
        self.background_api()
        state = self.root / "plugins.json"
        self.assertEqual(self.web("/api/plugin", {"id": "one", "on": True})[0], 200)
        self.assertEqual(self.web("/plugins/one/page.css")[0], 200)
        for damaged in (b"{not json", b"[]", b'{"one": {"on": true}} x', b"\xff\xfe", b"[" * 50000, b'{"one": NaN}', b" " * (2**20 + 1)):
            state.write_bytes(damaged)
            by, why = self.plugins_api()
            self.assertIn("plugins.json", why or "", damaged[:20])
            self.assertFalse(by["one"]["on"])
            self.assertEqual(self.web("/plugins/one/page.css")[0], 404)
            code, _, body = self.web("/api/plugin", {"id": "one", "on": True})
            self.assertEqual(code, 400)
            self.assertIn("nothing was saved", json.loads(body)["error"])
            self.assertEqual(state.read_bytes(), damaged)  # the human's file stays as it was, for them to fix
            self.assertEqual(self.web("/api/plugin-call", {"id": "one", "call": "x"})[0], 400)
        state.unlink()  # fixed by deleting it: nothing is on, and a save works again
        self.assertFalse(self.plugins_api()[0]["one"]["on"])
        self.assertEqual(self.web("/api/plugin", {"id": "one", "on": True})[0], 200)
        state.unlink()
        state.symlink_to(self.tmp / "elsewhere.json")  # a link in its place: read as damaged, never followed or written through
        self.assertIn("plugins.json", self.plugins_api()[1])
        self.assertEqual(self.web("/api/plugin", {"id": "one", "on": True})[0], 400)
        self.assertFalse((self.tmp / "elsewhere.json").exists())

    def theme_css(self):
        status, headers, body = self.web("/theme.css")
        self.assertEqual((status, headers["Content-Type"], headers["Cache-Control"], headers["X-Content-Type-Options"]),
                         (200, "text/css; charset=utf-8", "no-store", "nosniff"))  # never a stale one after a switch
        return body.decode()

    def test_a_theme_is_checked_colours_and_nothing_else(self):
        source = (ROOT / "coteam_lib" / "plugins.py").read_text()
        known = re.findall(r'"([\w-]+)"', re.search(r"^THEME_COLOURS = \((.*)\)$", source, re.M)[1])
        root = re.search(r":root \{(.*?)\}", (ROOT / "app.css").read_text(), re.S)[1]
        self.assertEqual(sorted(known), sorted(re.findall(r"--([\w-]+):\s*#", root)))  # a new colour in app.css goes into the tuple
        theme = lambda t: {"api": 1, "theme": t}
        values = {"url": "url(http://x/y)", "name": "red", "rgba": "rgba(0,0,0,.5)", "eight": "#11223344", "four": "#1234", "newline": "#fff\n",
                  "break": "#fff;}", "empty": "", "number": 5, "null": None, "space": " #fff", "fullwidth": "#\uff11\uff12\uff13"}
        for pid, v in values.items():
            self.plugin(f"v-{pid}", theme({"dark": {"bg": v}}))
        self.plugin("v-unknown", theme({"dark": {"glow": "url(x)"}}))  # an unknown name's value is checked too
        for pid, t in {"s-list": [], "s-empty": {}, "s-half": {"dark": "#fff"}, "s-flat": {"bg": "#fff"}, "s-null": None}.items():
            self.plugin(pid, theme(t))
        ok = theme({"dark": {"bg": "#000"}})
        for part in ("settings", "calls", "turn"):
            self.plugin(f"p-{part}", {**ok, part: [] if part == "settings" else {}})
        for part in ("page_mjs", "page_css", "server_py"):
            self.plugin(f"p-{part.replace('_', '-')}", ok, **{part: "x"})
        self.background_api()
        by, _ = self.plugins_api()
        for pid in values:
            self.assertEqual(by[f"v-{pid}"]["error"], "theme.dark.bg must be #rgb or #rrggbb", pid)
        self.assertEqual(by["v-unknown"]["error"], "theme.dark.glow must be #rgb or #rrggbb")
        for pid, text in {"s-list": "dark and/or light", "s-empty": "dark and/or light", "s-half": "theme.dark must be an object",
                          "s-flat": "needs a newer coteam: `theme.bg`", "s-null": "dark and/or light", "p-settings": "no other part: `settings`",
                          "p-calls": "no other part: `calls`", "p-turn": "no other part: `turn`", "p-page-mjs": "no other part: `page.mjs`",
                          "p-page-css": "no other part: `page.css`", "p-server-py": "no other part: `server.py`"}.items():
            self.assertIn(text, by[pid]["error"] or "", pid)
        for pid in ("v-url", "v-break", "p-page-css"):
            self.assertEqual(self.web("/api/plugin", {"id": pid, "on": True})[0], 400)
        (self.root / "plugins.json").write_text(json.dumps({pid: {"on": True} for pid in by if not by[pid]["shipped"]}))  # by hand
        self.assertEqual(self.theme_css(), "")  # nothing refused reaches the page
        self.assertEqual(self.web("/plugins/p-page-css/page.css")[0], 404)

    def test_one_theme_is_on_at_a_time_and_is_served_as_css(self):
        warm = {"api": 1, "name": "Warm", "theme": {"dark": {"claude": "#A1B2C3", "bg": "#1d1916", "glow": "#fff"}, "light": {"bg": "#f7f3ec", "on-focus": "#fff"}}}
        self.plugin("warm", warm)
        self.plugin("night", {"api": 1, "theme": {"dark": {"bg": "#000"}}})
        self.plugin("paper", {"api": 1, "theme": {"light": {"bg": "#fff"}}})
        self.plugin("other", {"api": 1}, page_css="a{}")
        self.background_api()
        state = self.root / "plugins.json"
        by, _ = self.plugins_api()
        self.assertEqual((by["warm"]["parts"], by["warm"]["name"], by["warm"]["on"], by["warm"]["note"]),
                         (["theme"], "Warm", False, "skipped, coteam has no such colour: `glow`"))
        self.assertEqual((by["night"]["note"], by["other"]["note"], by["other"]["parts"]), (None, None, ["page"]))
        self.assertEqual(self.theme_css(), "")
        switch = lambda pid, on=True: self.assertEqual(self.web("/api/plugin", {"id": pid, "on": on})[0], 200)
        ons = lambda: sorted(p for p, x in self.plugins_api()[0].items() if x["on"])
        switch("other")
        switch("warm")
        dark, light = ":root:not([data-theme=light])", ":root[data-theme=light]"
        accent = "accent-color: var(--focus);"  # radios and checkboxes follow, in the halves the theme has only
        self.assertEqual(self.theme_css(), f"{dark} {{ --bg: #1d1916; --claude: #A1B2C3; {accent} }}\n{light} {{ --bg: #f7f3ec; --on-focus: #fff; {accent} }}\n")
        switch("night")  # in the same save: the other theme goes off, other plugins stay
        self.assertEqual(ons(), ["night", "other"])
        self.assertEqual(self.theme_css(), f"{dark} {{ --bg: #000; {accent} }}\n")  # dark only: nothing for light to pick up
        switch("paper")
        self.assertEqual((ons(), self.theme_css()), (["other", "paper"], f"{light} {{ --bg: #fff; {accent} }}\n"))
        # a theme whose folder is broken for now goes off too, and doesn't come back on with its folder
        (self.root / "plugins" / "paper" / "plugin.json").write_text("{")
        switch("warm")
        self.plugin("paper", {"api": 1, "theme": {"light": {"bg": "#eee"}}})
        self.assertEqual(ons(), ["other", "warm"])
        # entries and keys core doesn't know survive the switch
        saved = json.loads(state.read_text())
        saved["gone"] = {"on": True, "later": 1}
        saved["night"]["later"] = [2]
        state.write_text(json.dumps(saved))
        switch("night")
        saved = json.loads(state.read_text())
        self.assertEqual((saved["gone"], saved["night"]["later"], saved["warm"]["on"]), ({"on": True, "later": 1}, [2], False))
        # two switched on by hand: one theme, and the list says the same one
        state.write_text(json.dumps({"night": {"on": True}, "warm": {"on": True}}))
        self.assertEqual((ons(), self.theme_css()), (["night"], f"{dark} {{ --bg: #000; {accent} }}\n"))
        switch("night", False)
        switch("warm", False)
        self.assertEqual((ons(), self.theme_css()), ([], ""))
        switch("warm")
        state.write_text("{")  # a damaged file turns everything off, the theme too
        self.assertEqual(self.theme_css(), "")

    def test_a_theme_that_grew_code_is_off_until_switched_on_again(self):
        d = self.plugin("warm", {"api": 1, "theme": {"dark": {"bg": "#000"}}})
        self.background_api()
        switch = lambda pid: self.assertEqual(self.web("/api/plugin", {"id": pid, "on": True})[0], 200)
        on = lambda: self.plugins_api()[0]["warm"]["on"]
        switch("warm")
        self.assertTrue(on())
        # an update drops the theme and brings code: the human never saw its trust note
        code = {"api": 1, "calls": {"go": {"timeout": 5}}, "turn": {"note": "hi", "cut": "voice"}}
        self.plugin("warm", code, page_mjs="export default () => {}", server_py="print('{}')")
        self.assertEqual((on(), self.theme_css()), (False, ""))
        self.assertEqual(self.web("/plugins/warm/page.mjs")[0], 404)
        status, _, body = self.web("/api/plugin-call", {"id": "warm", "call": "go", "args": {}})
        self.assertEqual((status, json.loads(body)["error"]), (400, "plugin 'warm' is off"))
        self.plugin("other", code, server_py="print('{}')")
        switch("other")  # shown as off, so its tag is free
        self.assertEqual(self.web("/api/plugin", {"id": "other", "on": False})[0], 200)
        # pressed on a row that still said "only colours": refused, nothing saved, the theme that is on stays; off is never refused
        self.plugin("cool", {"api": 1, "theme": {"dark": {"bg": "#111"}}})
        switch("cool")
        saved = (self.root / "plugins.json").read_text()
        status, _, body = self.web("/api/plugin", {"id": "warm", "on": True, "theme": True})
        self.assertEqual(status, 400)
        self.assertIn("warm is not only colours any more", json.loads(body)["error"])
        self.assertEqual(((self.root / "plugins.json").read_text(), self.plugins_api()[0]["cool"]["on"], on()), (saved, True, False))
        self.assertEqual(self.web("/api/plugin", {"id": "cool", "on": True, "theme": "yes"})[0], 400)
        self.assertEqual(self.web("/api/plugin", {"id": "cool", "on": True, "theme": True})[0], 200)  # still a theme
        self.assertEqual(self.web("/api/plugin", {"id": "warm", "on": False, "theme": True})[0], 200)
        (d / "plugin.json").write_text("{")  # a broken manifest beside the mark is only an error entry
        self.assertFalse(on())
        (d / "plugin.json").write_text(json.dumps(code))
        switch("warm")  # by hand: on, and the mark is gone
        self.assertTrue(on())
        self.assertNotIn("theme", json.loads((self.root / "plugins.json").read_text())["warm"])
        self.assertEqual(self.web("/plugins/warm/page.mjs")[0], 200)

    def test_the_shipped_themes_are_whole_and_readable(self):
        self.background_api()
        by, why = self.plugins_api()
        self.assertIsNone(why)
        shipped = {p: by[p] for p in by if (ROOT / "plugins" / p / "plugin.json").is_file() and "theme" in json.loads((ROOT / "plugins" / p / "plugin.json").read_text())}
        self.assertEqual(sorted(shipped), ["dusk", "high-contrast", "walnut"])
        self.assertIsNone(by["talk"]["look"])
        source = (ROOT / "coteam_lib" / "plugins.py").read_text()
        known = sorted(re.findall(r'"([\w-]+)"', re.search(r"^THEME_COLOURS = \((.*)\)$", source, re.M)[1]))

        def light(colour):  # WCAG relative luminance
            r, g, b = [v / 12.92 if v <= 0.04045 else ((v + 0.055) / 1.055) ** 2.4 for v in (c / 255 for c in bytes.fromhex(colour[1:]))]
            return 0.2126 * r + 0.7152 * g + 0.0722 * b

        for pid, p in shipped.items():
            self.assertEqual((p["error"], p["note"], p["parts"], p["shipped"], p["on"]), (None, None, ["theme"], True, False), pid)
            theme = json.loads((ROOT / "plugins" / pid / "plugin.json").read_text())["theme"]
            self.assertEqual(sorted(theme), ["dark", "light"], pid)
            self.assertEqual(p["look"], theme, pid)  # the card shows these colours; a plugin with code has none
            for half, colours in theme.items():
                self.assertEqual(sorted(colours), known, (pid, half))
                for text in ("text", "muted"):
                    for bg in ("bg", "panel", "raise"):
                        lo, hi = sorted((light(colours[text]), light(colours[bg])))
                        self.assertGreaterEqual((hi + 0.05) / (lo + 0.05), 7 if pid == "high-contrast" else 4.5, (pid, half, text, bg))

    def test_page_links_the_theme_after_app_css_unless_plugins_are_off(self):
        src = (ROOT / "index.html").read_text()
        link = '<link rel="stylesheet" href="/theme.css" id="theme-css">'
        self.assertLess(src.index('<link rel="stylesheet" href="/app.css">'), src.index(link))
        self.assertLess(src.index(link), src.index("</head>"))  # before the first paint: no flash
        script = src[src.index(link) + len(link):].split("<script>")[1].split("</script>")[0]
        if not shutil.which("node"):
            self.skipTest("node not installed")
        js = f"""const out = [];
for (const search of ["", "?plugins=off", "?plugins=on&x=off"]) {{
  let removed = false;
  const location = {{ search }}, document = {{ getElementById: id => ({{ remove: () => {{ removed = id === "theme-css"; }} }}) }};
  {script}
  out.push(removed);
}}
console.log(JSON.stringify(out));"""
        r = subprocess.run(["node", "-e", js], capture_output=True, text=True, timeout=30)
        self.assertEqual((r.returncode, r.stdout.strip()), (0, "[false,true,false]"), r.stderr)

    def test_plugin_routes_keep_the_host_origin_and_json_rules(self):
        self.plugin("one", {"api": 1})
        self.background_api()
        for path, body in (("/api/plugins", None), ("/api/plugin", {"id": "one", "on": True}), ("/api/plugin-call", {"id": "one", "call": "x"})):
            self.assertEqual(self.web(path, body, {"Origin": "http://evil.example"})[0], 403, path)
            self.assertEqual(self.web(path, body, {"Host": "evil.example"})[0], 403, path)
        req = urllib.request.Request(f"http://127.0.0.1:{self.api_port}/api/plugin", b'{"id": "one", "on": true}', {"Content-Type": "text/plain"})
        with self.assertRaises(urllib.error.HTTPError) as e:
            urllib.request.urlopen(req)
        self.assertEqual(e.exception.code, 415)
        self.assertFalse((self.root / "plugins.json").exists())

    CALLS_PY = """\
import json, os, subprocess, sys, time
call, req = sys.argv[1], json.loads(sys.stdin.readline()) if sys.argv[1] not in ("nostdin", "detached") else None
if call == "echo":
    print(json.dumps({"call": call, "req": req, "argv": sys.argv[1:]}))
elif call == "crash":
    sys.stderr.buffer.write(b"first\\nbad \\xff\\x1b[31m boom\\n")
    sys.exit(3)
elif call == "silent":
    sys.exit(2)
elif call == "slow":
    child = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(60)"])
    open(req["args"]["pidfile"], "w").write(str(child.pid))
    time.sleep(60)
elif call == "leaves":  # ends normally with a child that still holds its output
    child = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(60)"])
    open(req["args"]["pidfile"], "w").write(str(child.pid))
    print("{}")
elif call in ("hold", "wait"):
    open(req["args"]["flag"], "w").write("1")
    time.sleep(req["args"]["secs"])
    print(json.dumps(req["args"]["secs"]))
elif call == "flood":
    while True:
        sys.stdout.buffer.write(b"x" * 65536)
        sys.stdout.buffer.flush()
elif call == "stderr-flood":
    sys.stderr.write("x" * 3000000 + "\\nlast words\\n")
    sys.exit(1)
elif call == "nostdin":
    print("{}")
elif call == "html":
    print("<script>alert(1)</script>")
elif call == "nan":
    print("[NaN]")
elif call == "inf":
    print("[1e999]")
elif call == "detached":  # ends at once, leaving a child of its own session that keeps its stdin and nothing else
    child = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(60)"], stdin=sys.stdin, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, start_new_session=True)
    print(json.dumps(child.pid))
elif call == "latin":
    sys.stdout.buffer.write('["é"]'.encode("latin-1"))
elif call == "deep":
    print("[" * 100000)
elif call == "none":
    pass
elif call == "audio":
    sys.stdout.buffer.write(b"RIFF....WAVE" + bytes(range(256)))
"""
    CALLS = {name: {"timeout": 20} for name in ("echo", "crash", "silent", "flood", "stderr-flood", "nostdin", "html", "nan", "inf", "latin", "deep", "none", "detached")} | {
        "slow": {"timeout": 1}, "leaves": {"timeout": 20}, "hold": {"timeout": 20, "wait": 0}, "wait": {"timeout": 20, "wait": 20}, "audio": {"reply": "audio/wav"}}

    def calling_plugin(self):
        self.plugin("prog", {"api": 1, "settings": [{"key": "model", "type": "file"}, {"key": "bin", "type": "program", "default": "python3"}], "calls": self.CALLS}, server_py=self.CALLS_PY)
        self.background_api()
        self.assertEqual(self.web("/api/plugin", {"id": "prog", "on": True, "settings": {"model": "/m.pt"}})[0], 200)

    def test_a_plugin_data_folder_that_cant_be_made_blocks_no_call(self):
        self.calling_plugin()
        (self.root / "plugin-data").write_text("in the way")
        code, _, body = self.call("echo", {"text": "x"})
        self.assertEqual(code, 200, body)
        self.assertEqual(sorted(json.loads(body)["req"]), ["args", "settings"])

    def test_a_plugin_call_runs_the_program_with_its_settings_and_args_on_stdin(self):
        self.calling_plugin()
        code, ctype, body = self.call("echo", {"text": "héllo ' \" $(x)"})
        self.assertEqual((code, ctype), (200, "application/json"))
        got = json.loads(body)
        data = self.root / "plugin-data" / "prog"
        self.assertEqual(got["req"], {"settings": {"model": "/m.pt", "bin": "python3"}, "args": {"text": "héllo ' \" $(x)"}, "data": os.path.realpath(data)})
        self.assertEqual(stat.S_IMODE(data.stat().st_mode), 0o700)
        self.assertEqual(got["argv"], ["echo"])  # agent text is on stdin, never in the arguments
        code, ctype, body = self.call("audio")
        self.assertEqual((code, ctype, body[:12]), (200, "audio/wav", b"RIFF....WAVE"))
        self.assertEqual(len(body), 12 + 256)
        # a program that ends without reading its stdin, handed more than a pipe holds
        self.assertEqual(self.call("nostdin", "x" * 3_000_000)[0], 200)

    def test_a_plugin_call_that_fails_says_why(self):
        self.calling_plugin()
        code, _, body = self.call("crash")
        self.assertEqual(code, 400)
        self.assertEqual(json.loads(body)["error"], "bad \ufffd[31m boom")  # the last line of stderr, which isn't UTF-8 and has an escape in it
        code, _, body = self.call("stderr-flood")
        self.assertEqual((code, json.loads(body)["error"]), (400, "last words"))  # three MB of it: only the end is kept
        code, _, body = self.call("silent")
        self.assertEqual((code, json.loads(body)["error"]), (400, "silent failed (exit 2)"))
        for name, text in (("html", "did not answer with JSON"), ("nan", "did not answer with JSON"), ("inf", "did not answer with JSON"), ("latin", "did not answer with JSON"),
                           ("deep", "did not answer with JSON"), ("none", "did not answer with JSON"), ("flood", "output is over 1024 KB")):
            code, _, body = self.call(name)
            self.assertEqual(code, 400, name)
            self.assertIn(text, json.loads(body)["error"], name)
        for who, name in (("prog", "nope"), ("prog", "run"), ("prog", None), ("nope", "echo"), (5, "echo")):
            code, _, body = self.web("/api/plugin-call", {"id": who, "call": name})
            self.assertEqual(code, 400, (who, name))
        self.assertEqual(self.web("/api/plugin-call", {"id": "prog", "call": "echo", "args": "x" * 9_000_000})[0], 400)

    def test_a_plugin_call_that_runs_too_long_is_killed_with_its_children(self):
        self.calling_plugin()
        pidfile = self.tmp / "child.pid"
        t = time.monotonic()
        code, _, body = self.call("slow", {"pidfile": str(pidfile)})
        self.assertEqual((code, json.loads(body)["error"]), (400, "slow took over 1 s and was stopped"))
        self.assertLess(time.monotonic() - t, 10)
        child = int(pidfile.read_text())
        self.wait_for(lambda: not self.alive(child), "the child to be killed")
        # a program that ends well but leaves a child holding its output: the answer comes at once, the child goes
        pidfile.unlink()
        t = time.monotonic()
        self.assertEqual(self.call("leaves", {"pidfile": str(pidfile)})[0], 200)
        self.assertLess(time.monotonic() - t, 10)
        child = int(pidfile.read_text())
        self.wait_for(lambda: not self.alive(child), "the leftover child to be killed")

    def test_plugin_calls_one_at_a_time_and_none_after_it_is_off(self):
        self.calling_plugin()
        flag = self.tmp / "flag"

        def background(name, secs):
            res = []
            t = threading.Thread(target=lambda: res.append(self.call(name, {"flag": str(flag), "secs": secs})))
            t.start()
            return t, res
        t, res = background("hold", 2)
        self.wait_for(flag.exists, "the first call")
        code, _, body = self.call("hold", {"flag": str(flag), "secs": 0})  # wait is 0: refused at once, the first one unharmed
        self.assertEqual((code, json.loads(body)["error"]), (400, "busy: another hold call is running"))
        t.join()
        self.assertEqual(res[0][0], 200)
        self.assertEqual(self.call("hold", {"flag": str(flag), "secs": 0})[0], 200)  # free again
        flag.unlink()
        t, res = background("wait", 1)  # this one waits for the one before it
        self.wait_for(flag.exists, "the call")
        t2, res2 = background("wait", 0)
        t.join()
        t2.join()
        self.assertEqual((res[0][0], res2[0][0]), (200, 200))
        # turned off while a call runs: it is stopped, and a new one is refused
        flag.unlink()
        t, res = background("hold", 15)
        self.wait_for(flag.exists, "the call")
        self.assertEqual(self.web("/api/plugin", {"id": "prog", "on": False})[0], 200)
        t.join(10)
        self.assertFalse(t.is_alive())
        self.assertEqual((res[0][0], json.loads(res[0][2])["error"]), (400, "prog was turned off"))
        code, _, body = self.call("echo")
        self.assertEqual((code, json.loads(body)["error"]), (400, "plugin 'prog' is off"))
        # a program has to be a plain file: a link or a fifo in server.py's place is not run
        d = self.root / "plugins" / "prog"
        (d / "server.py").unlink()
        (d / "server.py").symlink_to(self.root / "plugins" / "prog" / "plugin.json")
        self.assertIn("server.py is not a plain file", self.plugins_api()[0]["prog"]["error"])
        self.assertEqual(self.web("/api/plugin", {"id": "prog", "on": True})[0], 400)

    def test_one_bad_manifest_never_hides_the_other_plugins(self):
        self.plugin("good", {"api": 1})
        self.plugin("huge-int", '{"api": 1, "calls": {"a": {"timeout": 1%s}}}' % ("0" * 400))
        self.plugin("huge-wait", '{"api": 1, "calls": {"a": {"wait": -1%s}}}' % ("0" * 400))
        self.plugin("inf", '{"api": 1, "calls": {"a": {"timeout": 1e999}}}')
        self.plugin("inf-name", '{"api": 1, "turn": {"fields": {"f": {"": 1e999}}}}')
        self.background_api()
        got, why = self.plugins_api()
        self.assertIsNone(why)
        self.assertIsNone(got["good"]["error"])
        for pid in ("huge-int", "huge-wait", "inf", "inf-name"):
            self.assertTrue(got[pid]["error"], pid)
            self.assertEqual(self.web("/api/plugin", {"id": pid, "on": True})[0], 400)

    def test_a_save_that_the_next_read_would_refuse_is_not_written(self):
        self.plugin("good", {"api": 1})
        self.background_api()
        path = self.root / "plugins.json"
        # a number a browser can't read back is damage, as before: nothing is saved over it
        path.write_text('{"other": {"v": 1e999}}')
        self.assertIn("damaged", self.plugins_api()[1])
        self.assertEqual(self.web("/api/plugin", {"id": "good", "on": True})[0], 400)
        self.assertEqual(path.read_text(), '{"other": {"v": 1e999}}')
        # a file just under 1 MiB that a save would push over
        text = json.dumps({"other": "x" * (1024 * 1024 - 20)})
        path.write_text(text)
        self.assertIsNone(self.plugins_api()[1])
        code, _, body = self.web("/api/plugin", {"id": "good", "on": True})
        self.assertEqual(code, 400)
        self.assertIn("nothing was saved", json.loads(body)["error"])
        self.assertEqual(path.read_text(), text)
        self.assertFalse(self.plugins_api()[0]["good"]["on"])

    def test_a_detached_child_holding_stdin_does_not_hold_the_call(self):
        self.calling_plugin()
        t = time.monotonic()
        code, _, body = self.call("detached", "x" * 3_000_000)  # more than a pipe holds
        child = json.loads(body)
        try:
            self.assertEqual(code, 200)
            self.assertLess(time.monotonic() - t, 2.5)
        finally:
            with contextlib.suppress(ProcessLookupError):  # it may be gone already
                os.kill(child, 9)

    def test_a_call_waiting_for_the_lock_sees_a_switch_made_by_another_server(self):
        self.calling_plugin()
        flag = self.tmp / "flag"
        res = []
        first = threading.Thread(target=lambda: res.append(self.call("wait", {"flag": str(flag), "secs": 2})))
        first.start()
        self.wait_for(flag.exists, "the first call")
        second = threading.Thread(target=lambda: res.append(self.call("wait", {"flag": str(flag), "secs": 0})))
        second.start()  # waits for the first
        time.sleep(0.3)
        (self.root / "plugins.json").write_text(json.dumps({"prog": {"on": False}}))  # what another server on this root does
        first.join(10)
        second.join(10)
        codes = sorted(r[0] for r in res)
        self.assertEqual(codes, [200, 400])  # the one already running finishes; the one waiting never starts
        self.assertEqual(json.loads([r for r in res if r[0] == 400][0][2])["error"], "prog was turned off")

    def test_page_chat_marks_a_message_that_came_through_a_plugin(self):
        # `via` (a plugin's id) on a message of yours, sent or queued; one that arrives in an open chat is another window's, not this page's
        first, named, live, queued = self.page(LOG_PAGE + r"""
const you = (ts, text, via) => ({ ts, from: "you", kind: "msg", text, incoming: true, ...via !== undefined && { via } });
const who = () => boxes().filter(b => b.cls.includes("entry")).map(b => b.querySelector(".who").textContent);
  LOG = [you("1", "a", "telegram"), you("2", "b"), you("3", "c", 7), you("4", "d", { a: 1 }), you("5", "e", "x".repeat(41)), you("6", "f", ""), { ts: "7", from: "lead", kind: "msg", text: "g", via: "telegram" }];
  await loadLog();
  const out = [who()];
  plug.list = [{ id: "telegram", name: "Telegram" }];  // the names come after the first draw
  [...boxes()[0].querySelector(".who").children].forEach(paintVia);
  out.push(who()[0]);
  // one more from the phone while you read further up, with words in the box
  LOG = [...LOG, ...Array.from({ length: 20 }, (_, i) => you(`8${i}`, "old"))]; await loadLog();
  log.scrollTop = 0; pinned = false; $("msg").value = "half typed";
  LOG = [...LOG, you("9", "from the phone", "telegram")]; await loadLog();
  out.push([who().at(-1), log.scrollTop, pinned, unseen, $("msg").value, sentBodies.length]);
  const text = n => typeof n === "string" ? n : (n?.kids || []).map(text).join("");
  queueOpen = true; drawQueue([{ from: "you", ts: "1", text: "x", via: "telegram" }, { from: "you", ts: "2", text: "y" }]);
  out.push(els.queue.kids[1].kids.map((li, i) => text(li.kids[0]).replace(time(String(i + 1)), "T")));
  return out;""")
        self.assertEqual(first, ["you via telegram", "you", "you", "you", "you", "you", "lead"])
        self.assertEqual(named, "you via Telegram")
        self.assertEqual(live, ["you via Telegram", 0, False, True, "half typed", 0])
        self.assertEqual(queued, ["you · T · via Telegram", "you · T"])
        self.assertIn('document.querySelectorAll?.(".via").forEach(paintVia)', (ROOT / "app.js").read_text())

    def test_page_plugin_notify_teams_and_draft(self):
        out = self.page("""
const mem = (name, display, state = "idle") => ({ name, display, state, extra: 1 });
over = { teams: [{ id: "web", name: "Web shop", members: [mem("lead", "Lead"), mem("ann", "Ann", "working")], fired: [mem("old", "Old")] },
  { id: "docs", name: "Docs", members: [mem("lead", "Lead")] }, { id: "assistant", name: "Pip", members: [mem("lead", "Pip")] },
  { id: "gone", name: "Gone", archived: true, members: [mem("lead", "Lead")] }, { id: "bad", name: "Bad", unreadable: true, members: [] }] };
loadMembers = () => {}; loadLog = () => {};
const c = plugApi({ state: "started", id: "p" }), out = {};
out.teams = c.teams();
const at = (t, n) => { swapDraft(`${t}/${n}`); team = t; current = n; view = "team"; tab = "chat"; };
const box = () => $("msg").value, kept = k => drafts.get(k) && [drafts.get(k).text, drafts.get(k).files.length];
at("web", "lead"); $("msg").value = "half typed";
c.draft("docs", "lead", "look at MR 7");  // another chat, nothing there yet
out.other = [location.hash, box(), kept("docs/lead")];
at("docs", "lead"); out.moved = [box(), kept("web/lead")];  // what the route does: the box left is kept
drafts.set("web/ann", { text: "mine", files: [{ name: "f" }] });
c.draft("web", "ann", "new");  // a draft is there: kept, the text goes after it
out.added = kept("web/ann");
c.draft("docs", "lead", "again");  // the open chat
out.open = [location.hash, box()];
view = "dash"; c.draft("docs", "lead", "3"); out.away = box();  // left for another page: the box still holds it
out.refused = [["web", "old"], ["web", "nobody"], ["gone", "lead"], ["assistant", "lead"], ["nope", "lead"]].map(([t, n]) => { location.hash = "#x"; try { c.draft(t, n, "x"); return "taken"; } catch (e) { return location.hash + " " + e.message; } });
out.sent = fake.asked.filter(a => a[0] === "/api/say").length;
// the open chat takes a draft only if its box is open: a fired member, an archived team
const shut = (t, n, m) => { at(t, n); members = [m]; $("msg").value = ""; try { c.draft(t, n, "x"); return "taken"; } catch (e) { return `${e.message}:${box()}`; } };
out.shut = [shut("web", "old", { name: "old", state: "fired" }), shut("gone", "lead", { name: "lead", state: "idle" })];
members = [];
// a dictation in the target chat ends before the append, its words kept: it must not rewrite the box afterwards
at("web", "lead"); $("msg").value = "typed before";
let mic = { before: "typed before" }; const hear = words => { if (mic) $("msg").value = `${mic.before} ${words}`; };
plug.run.set("voice", { state: "started", on: { typed: [() => { mic = null; }], leave: [() => { if (mic) $("msg").value = mic.before; mic = null; }] } });
hear("so far"); c.draft("web", "lead", "offered"); hear("so far and more"); out.dictated = box();
plug.run.delete("voice");
// notify: a card in a browser, the app's message there, the card again when macOS refuses
const cards = () => [...$("toasts").children].map(x => [x.querySelector("b").textContent, x.querySelector("span").textContent, x.querySelector("i").textContent]);
location.hash = "#/teams/web/chat/ann";
c.notify("Review", "!7 is <b>ready</b>"); c.notify("", 5); out.cards = cards();
$("toasts").querySelector(".go").click(); out.clicked = location.hash;
const posts = []; let allow = true;
window.webkit = { messageHandlers: { notify: { postMessage: async p => { posts.push(p); return allow; } } } };
$("toasts").replaceChildren(); c.notify("a", "b"); await fake.settle(); out.app = [posts.slice(), cards().length];
allow = false; c.notify("c", "d"); await fake.settle(); out.refusedByMac = cards();
try { plugApi({ state: "off" }).notify("x", "y"); } catch (e) { out.off = e.message; }
return out;""")
        self.assertEqual(out["teams"], [{"id": "web", "name": "Web shop", "members": [{"name": "lead", "display": "Lead", "state": "idle"}, {"name": "ann", "display": "Ann", "state": "working"}]},
                                        {"id": "docs", "name": "Docs", "members": [{"name": "lead", "display": "Lead", "state": "idle"}]}])
        self.assertEqual(out["other"], ["#/teams/docs/chat/lead", "half typed", ["look at MR 7", 0]])
        self.assertEqual(out["moved"], ["look at MR 7", ["half typed", 0]])
        self.assertEqual(out["added"], ["mine\n\nnew", 1])
        self.assertEqual(out["open"], ["#/teams/docs/chat/lead", "look at MR 7\n\nagain"])
        self.assertEqual(out["away"], "look at MR 7\n\nagain\n\n3")
        self.assertEqual([r.split(" ", 1)[0] for r in out["refused"]], ["#x"] * 5)
        self.assertEqual(out["sent"], 0)
        self.assertEqual(out["shut"], ["this chat is read-only:"] * 2)
        self.assertEqual(out["dictated"], "typed before so far\n\noffered")
        self.assertIn('coteam.on("typed", () => unmic(true));', (ROOT / "plugins" / "voice-input" / "page.mjs").read_text())
        self.assertEqual(out["cards"], [["Review", "!7 is <b>ready</b>", "R"], ["", "5", ""]])
        self.assertEqual(out["clicked"], "#/teams/web/chat/ann")
        self.assertEqual(out["app"], [[{"title": "a", "body": "b", "hash": "#/teams/web/chat/ann"}], 0])
        self.assertEqual(out["refusedByMac"], [["c", "d", "C"]])
        self.assertEqual(out["off"], "this plugin is not running")

    def test_page_plugin_core(self):
        # app.js's plugin core under node: the `coteam` object, the places, the events, load order, a failed start, off and on later,
        # what `send` handlers add to /api/say, and where composer.js, chat.js, rail.js and index.html fire the events
        import shutil
        if not shutil.which("node"):
            self.skipTest("node not installed")
        src = (ROOT / "app.js").read_text()
        js = r"""
class N { constructor(tag, props) { this.tag = tag; this.props = props || {}; this.kids = []; this.parent = null; }
  append(...k) { for (const n of k) if (n && typeof n === "object") { n.parent = this; this.kids.push(n); } }
  remove() { if (this.parent) { this.parent.kids = this.parent.kids.filter(x => x !== this); this.parent = null; } } }
const h = (tag, props, ...kids) => { const n = new N(tag, props); n.append(...kids.flat()); return n; }, el = (tag, cls, text) => h(tag, { class: cls }, text);
const els = {}, $ = id => els[id] ||= Object.assign(new N("div"), { textContent: "", value: "" });
const document = { head: new N("head"), hidden: false }, location = { search: "", pathname: "/", hash: "" };
let team = "t", current = "lead", topic = "", view = "team", tab = "chat", members = [{ name: "lead", display: "Lead", busy: true, queued: 2 }];
const readOnly = m => m?.state === "fired", teamOf = () => null;
const listed = () => true, fit = () => {}, guard = f => f, poll = f => f;
const FILES = {}, MODS = {}, LIST = [], urls = [], sayBodies = [], AUD = [];  // what the server has, per plugin id
const fetch = async (url, o) => {
  urls.push(url);
  if (url === "/api/plugin-call") { const b = JSON.parse(o.body); return b.call === "wav" ? { ok: true, headers: { get: () => "audio/wav" }, blob: async () => "BLOB" } : b.call === "bad" ? { ok: false, statusText: "x", json: async () => ({ error: "nope" }) } : { ok: true, headers: { get: () => "application/json" }, json: async () => ({ got: b.args }) }; }
  const m = /^\/plugins\/([^/]+)\/(page\.\w+)$/.exec(url), f = m && FILES[m[1]]?.[m[2]];
  return f == null ? { status: 404, ok: false } : { status: 200, ok: true, text: async () => f };
};
let apiFail = false;
const api = async (url, body) => {
  if (url === "/api/plugins") return { plugins: LIST.map(p => ({ ...p })), error: null };
  if (url === "/api/plugin") { if (apiFail) throw new Error("no save"); const p = LIST.find(x => x.id === body.id); if ("on" in body) p.on = body.on; return { plugins: LIST.map(p => ({ ...p })), error: null }; }
  urls.push(url); return { next: 7, items: [] };
};
""" + src[src.index("// ---------- plugins:"):] + r"""
const mk = (id, on = true, parts = ["page"]) => { LIST.push({ id, name: "P-" + id, about: "", path: "/p/" + id, parts, on, settings: [{ key: "k", value: "v", found: true }] }); FILES[id] = { "page.mjs": "x" }; };
const LOG = [];  // [plugin, what]
const mod = (id, fn) => MODS[id] = async coteam => { LOG.push([id, "start"]); return await fn?.(coteam) ?? { id }; };
plug.imp = url => { const id = url.split("/")[2]; return MODS[id] ? Promise.resolve({ default: MODS[id] }) : new Promise(() => {}); };  // no module: never loads
const watch = (id, evs = ["plugins", "off", "settings"]) => c => { for (const ev of evs) c.on(ev, a => LOG.push([id, ev, c.get("a") ? "a" : "-", c.get("b") ? "b" : "-"])); };
const tick = () => new Promise(r => setTimeout(r, 5)), names = () => [...plug.run].map(([id, r]) => id + ":" + r.state).join(" ");
const out = {};
(async () => {
  // load order, either way: a plugin that starts first sees the other through get() only after `plugins`; a plugin that never loads stays "starting"
  for (const order of [["a", "b"], ["b", "a"]]) {
    LIST.length = 0; plug.run.clear(); LOG.length = 0;
    for (const id of [...order, "n"]) mk(id); mk("c", false);
    mod("a", watch("a")); mod("b", c => { watch("b")(c); return { hello: 1 }; });
    await plugLoad(); await tick();
    out["order" + order.join("")] = [names(), LOG.filter(l => l[1] !== "start" || 0).map(l => l.join(" ")), plug.run.get("b").mod.hello, JSON.stringify(plug.run.get("n").on)];
  }
  // a plugin that fails at start: what it added is gone (style too), get() undefined, `plugins` fired for the others once
  LIST.length = 0; plug.run.clear(); LOG.length = 0; document.head.kids.length = 0; els["plug-composer"] = new N("div");
  mk("a"); mk("f"); FILES.f["page.css"] = "b { color: red }";
  mod("a", watch("a", ["plugins"])); mod("f", c => { c.add("composer", h("button")); c.add("status", h("span")); throw new Error("boom"); });
  await plugLoad(); await tick();
  out.failed = [names(), LOG.filter(l => l[1] === "plugins").length, $("plug-composer").kids.length, plug.bar.kids.length, document.head.kids.length, plug.run.get("f").err, $("err").textContent];
  // one turned on later (css only: its page.mjs is a 404) and off again: `off` is its last event, its controls and style go, and it does not start twice
  mk("late", false); FILES.late = { "page.css": "i { color: blue }" }; mod("late", c => { c.add("composer", h("button")); c.add("rail", h("button")); c.on("off", () => LOG.push(["late", "off"])); c.on("plugins", () => LOG.push(["late", "plugins"])); });
  FILES.late["page.mjs"] = "x"; LOG.length = 0;
  await plugSwitch("late", true); await tick();
  const on1 = [names(), $("plug-composer").kids.length, document.head.kids.length, plug.run.get("late").mod.id], rail = [$("plug-rail").kids.length];
  await plugSwitch("late", false); await tick();
  out.rail = [...rail, $("plug-rail").kids.length];  // off: nothing left under the rail's logo
  out.late = [on1, names(), $("plug-composer").kids.length, document.head.kids.length, LOG.filter(l => l[0] === "late").map(l => l[1]).join(), plug.run.get("late").mod.id];
  await plugSwitch("late", true); await tick();
  out.again = [names(), LOG.filter(l => l[0] === "late" && l[1] === "start").length];  // a module is not started a second time
  // css-only
  mk("css", true, ["page"]); FILES.css = { "page.css": "p { color: green }" }; delete MODS.css;
  const nstyle = document.head.kids.length; await plugSwitch("css", true); await tick();
  out.css = [plug.run.get("css").state, document.head.kids.length - nstyle];
  // switch that fails to save: the list is read again and the error goes on
  apiFail = true; let sw = ""; try { await plugSwitch("a", false); } catch (e) { sw = e.message; }
  out.switchFail = [sw, plug.run.get("a").state];
  apiFail = false;
  // the object a plugin gets
  let co; mk("co"); mod("co", c => { co = c; }); await plugSwitch("co", true); await tick();
  out.coteam = [co.chat(), co.members(), co.get("co") !== undefined, co.settings.k, co.found.k];
  const bad = []; for (const f of [() => co.add("nowhere", h("i")), () => co.on("nothing", () => {}), () => co.on("tick", 5)]) try { f(); } catch (e) { bad.push(e.message); }
  out.bad = bad;
  out.call = [await co.call("x", { a: 1 }), await co.call("wav"), await co.call("bad").catch(e => e.message), JSON.parse(JSON.stringify(urls.filter(u => u === "/api/plugin-call").length))];
  urls.length = 0; await co.feed(); await co.feed(0); await co.feed(12); out.feed = urls.slice();
  // events: once each where they fire; send handlers add their fields, a throwing one or junk adds nothing and stops nothing
  LIST.length = 0; plug.run.clear(); LOG.length = 0; $("err").textContent = "";
  mk("p1"); mk("p2"); mk("p3"); mk("p4");
  mod("p1", c => { for (const ev of PLUG_EVENTS) c.on(ev, a => LOG.push(["p1", ev, a?.by ?? a?.text ?? ""])); c.on("send", i => ({ spoken: i.by })); });
  mod("p2", c => c.on("send", () => { throw new Error("bad send"); }));
  mod("p3", c => { c.on("send", () => [1]); c.on("send", () => "str"); c.on("send", () => Promise.resolve({ x: 1 })); c.on("send", () => ({})); c.on("typed", () => { throw new Error("bad typed"); }); c.on("tick", async () => { throw new Error("late"); }); });
  mod("p4", c => c.on("send", i => ({ n: 1, text: i.text })));
  await plugLoad(); await tick(); LOG.length = 0;
  const f1 = plugFields({ by: "form", text: "hi" });
  plugEmit("typed"); plugEmit("tick"); plugEmit("leave"); await tick(); const e1 = $("err").textContent; $("err").textContent = ""; plugEmit("tick"); await tick();
  out.fields = [f1, LOG.filter(l => l[1] !== "send").map(l => l.join(":")), e1, $("err").textContent, plug.run.get("p3").last];
  for (const id of ["p1", "p4"]) plug.run.get(id).on.send = [];
  out.none = plugFields({ by: "form", text: "hi" });  // only junk, a throw: no plugins key at all
  // a plugin's own settings change from the Plugins tab: `settings` fires once, and nothing when nothing changed
  LOG.length = 0; LIST[0].settings = [{ key: "k", value: "w", found: false }];
  await plugRead(); await plugRead(); out.settings = [LOG.filter(l => l[1] === "settings").length, plug.run.get("p1").settings.k, plug.run.get("p1").found.k];
  console.log(JSON.stringify(out));
})();
"""
        r = subprocess.run(["node", "-e", js], capture_output=True, text=True)
        self.assertEqual(r.returncode, 0, r.stderr)
        out = json.loads(r.stdout)
        for k in ("orderab", "orderba"):
            self.assertEqual(sorted(out[k][0].split()), ["a:started", "b:started", "n:starting"])
            self.assertEqual(out[k][2:], [1, "{}"])  # n has no handlers: nothing reached it
            # `plugins` fires after each start; each plugin's own start included: a is told twice, and has b by the second
            self.assertEqual([l for l in out[k][1] if l.startswith("a plugins")][-1], "a plugins a b")
            self.assertEqual([l for l in out[k][1] if l.startswith("b plugins")][-1], "b plugins a b")
        self.assertEqual(out["failed"], ["a:started f:failed", 2, 0, 0, 0, "boom", "Plugin “P-f” failed to start: boom"])
        self.assertEqual(out["late"], [["a:started f:failed late:started", 1, 1, "late"], "a:started f:failed late:off", 0, 0, "start,plugins,off", "late"])  # off is its last event
        self.assertEqual(out["rail"], [1, 0])
        # the rail's place is under the logo, and empty it takes no room: with no plugin there is no button and no gap
        self.assertRegex((ROOT / "index.html").read_text(), r'</div>\n  <span id="plug-rail"></span>\n  <a href="#/" data-view="dash">')
        self.assertIn(".limplug, #plug-composer, #plug-rail, #plug-chat { display: contents; }", (ROOT / "app.css").read_text())
        self.assertEqual(out["again"][1], 1)
        self.assertEqual(out["css"], ["started", 1])
        self.assertEqual(out["switchFail"], ["no save", "started"])
        self.assertEqual(out["coteam"][0], {"team": "t", "member": "lead", "topic": "", "shown": True, "writable": True})
        self.assertEqual(out["coteam"][1:], [["Lead"], True, "v", True])
        self.assertEqual(out["bad"], ['no place called "nowhere"', 'no event called "nothing"', 'no event called "tick"'])
        self.assertEqual(out["call"], [{"got": {"a": 1}}, "BLOB", "nope", 3])
        self.assertEqual(out["feed"], ["/api/plugin-feed?id=co", "/api/plugin-feed?id=co&after=0", "/api/plugin-feed?id=co&after=12"])
        self.assertEqual(out["fields"][0], {"plugins": {"p1": {"spoken": "form"}, "p4": {"n": 1, "text": "hi"}}})
        self.assertEqual(out["fields"][1], ["p1:typed:", "p1:tick:", "p1:leave:", "p1:tick:"])  # once each; a throwing handler stops no other
        self.assertEqual(out["fields"][2:], ["Plugin “P-p3” tick: late", "", "tick: late"])  # an error shows once, with the plugin's name, not on every call
        self.assertEqual(out["none"], {})
        self.assertEqual(out["settings"], [1, "w", False])
        # where the page fires them: on a draft or reply change, after a members poll, on a send, on the 3 s timer
        chat, rail, html = chat_text(), (ROOT / "rail.js").read_text(), (ROOT / "index.html").read_text()
        self.assertEqual(chat.count("plugLeave()"), 4)  # swapDraft, setReply; composerCheck; plus its definition
        self.assertEqual(chat.count("composerCheck()"), 3)  # defined; drawn by render() and drawShut(): `leave` once when the composer goes from open to closed
        self.assertIn('plugEmit("members");', chat)
        self.assertIn('plugEmit("typed");', chat)
        self.assertIn("await postSay(", chat)
        self.assertEqual(chat.count('api("/api/say"'), 1)  # every message goes through postSay, so every send handler runs
        self.assertIn('if (document.hidden) plugEmit("tick");', rail)
        self.assertIn('setInterval(() => plugEmit("tick"), 3000);', html)
        self.assertIn("poll(plugLoad)();", html)
        self.assertNotIn("innerHTML", src[src.index("// ---------- plugins:"):])

    def test_page_plugin_core_races(self):
        # a start that a switch off overtakes, replies of the list that arrive in the wrong order, a send handler that rejects
        import shutil
        if not shutil.which("node"):
            self.skipTest("node not installed")
        src = (ROOT / "app.js").read_text()
        js = r"""
class N { constructor(tag, props) { this.tag = tag; this.props = props || {}; this.kids = []; this.parent = null; }
  append(...k) { for (const n of k) if (n && typeof n === "object") { n.parent = this; this.kids.push(n); } }
  remove() { if (this.parent) { this.parent.kids = this.parent.kids.filter(x => x !== this); this.parent = null; } } }
const h = (tag, props, ...kids) => { const n = new N(tag, props); n.append(...kids.flat()); return n; }, el = (tag, cls, text) => h(tag, { class: cls }, text);
const els = {}, $ = id => els[id] ||= Object.assign(new N("div"), { textContent: "", value: "" });
const document = { head: new N("head"), hidden: false }, location = { search: "", pathname: "/", hash: "" };
let team = "t", current = "lead", topic = "", view = "team", tab = "chat", members = [];
const listed = () => true, fit = () => {}, guard = f => f, poll = f => f;
const LIST = [], LOG = []; let hold = null, unhandled = 0, imp = null;
process.on("unhandledRejection", () => unhandled++);
const gate = () => { let go; const p = new Promise(r => go = r); return { p, go }; };
const fetch = async url => /page\.mjs$/.test(url) ? { status: 200, ok: true, text: async () => "x" } : { status: 404, ok: false };
let asked = 0;
const api = async (url, body, t, signal) => {  // the server: a held request reaches it late, then it applies and answers with the list as it is then
  asked++; const g = hold; hold = null;
  if (body?.id === "lost" && "on" in body) { LIST.find(x => x.id === "lost").on = body.on; return new Promise((_, no) => signal.addEventListener("abort", () => no(signal.reason))); }  // carried out, never answered
  if (body?.id === "hang") return new Promise((_, no) => signal.addEventListener("abort", () => no(signal.reason)));
  if (g) await g.p;
  if (url === "/api/plugin") { const p = LIST.find(x => x.id === body.id); if ("on" in body) p.on = body.on; if (body.settings) p.settings = [{ key: "k", value: body.settings.k, found: true }]; }
  return { plugins: LIST.map(p => ({ ...p })), error: null };
};
""" + src[src.index("// ---------- plugins:"):].replace("PLUG_WAIT = 15000", "PLUG_WAIT = 60") + r"""
const mk = id => LIST.push({ id, name: id, about: "", path: "/p/" + id, parts: ["page"], on: false, settings: [{ key: "k", value: "v", found: true }] });
const tick = () => new Promise(r => setTimeout(r, 5)), reset = () => { LIST.length = 0; plug.run.clear(); LOG.length = 0; plug.list = []; asked = 0; $("err").textContent = ""; };
plug.imp = url => imp(url.split("/")[2]);
const out = {}, keep = setInterval(() => {}, 1000);  // node doesn't hold the process for AbortSignal.timeout
(async () => {
  // switched off while its module is being imported: its function never runs, and it gets no `off` (it never began)
  reset(); mk("a"); LIST[0].on = true; let g = gate();
  imp = async () => { await g.p; return { default: c => { LOG.push("a started"); c.on("off", () => LOG.push("a off")); } }; };
  await plugLoad(); await tick(); const s1 = plug.run.get("a").state;
  await plugSwitch("a", false); g.go(); await tick();
  out.importOff = [s1, plug.run.get("a").state, LOG.slice()];
  // switched off while its function is still running: it gets `off` for the handlers it has so far; one it tries to add later is refused
  reset(); mk("b"); LIST[0].on = true; g = gate(); let late = "";
  imp = async () => ({ default: async c => { c.on("off", () => LOG.push("b off")); await g.p; try { c.on("off", () => LOG.push("b off 2")); } catch (e) { late = e.message; } } });
  await plugLoad(); await tick();
  await plugSwitch("b", false); const mid = LOG.slice(); g.go(); await tick();
  out.beganOff = [mid, LOG.slice(), late, plug.run.get("b").state, JSON.stringify(plug.run.get("b").on)];
  // the startup read held, a plugin turned on meanwhile: the switch waits behind the read, then the plugin starts once
  reset(); mk("c"); mk("d"); imp = async () => ({ default: () => { LOG.push("start"); } });
  hold = gate(); const first = hold; const loading = plugLoad(); await tick();
  const swc = plugSwitch("c", true); await tick(); const early = asked; first.go(); await loading; await swc; await tick();
  out.heldRead = [plug.list.find(p => p.id === "c").on, LOG.length, [...plug.run.keys()].join(), early];
  // saves go one at a time, in the order they were made: the last one holds
  const b4 = asked; hold = gate(); const slow = hold; const s_a = plugSave("c", { k: "1" }); const s_b = plugSave("c", { k: "2" }); await tick(); const sentEarly = asked; slow.go(); await s_a; await s_b;
  out.saves = [plug.list.find(p => p.id === "c").settings[0].value, sentEarly - b4];
  // an Off that reaches the server late, the human leaves and comes back (a new read): the read waits for it and sees Off
  reset(); mk("e"); LIST[0].on = true; hold = gate(); const late_ = hold; const off = plugSwitch("e", false); const reread = plugRead(); await tick();
  const before = plug.list.length; late_.go(); await off; await reread;
  out.delayedOff = [before, plug.list[0].on];
  // a request that never answers fails after PLUG_WAIT and doesn't hold up the next
  reset(); mk("g"); let hung = ""; await plugAsk("/api/plugin", { id: "hang" }).catch(e => hung = e.name); await plugRead();
  out.hung = [hung, plug.list.length];
  // an Off the server carried out but whose reply never came: the list says off, so the plugin stops here and nothing is reported;
  // one the server did not carry out: the error, and the plugin goes on
  reset(); mk("lost"); mk("hang"); LIST.forEach(x => x.on = true); imp = async () => ({ default: c => { c.on("off", () => LOG.push("off")); } });
  await plugLoad(); await tick(); let e1 = "", e2 = "";
  await plugSwitch("lost", false).catch(e => e1 = e.name); await plugSwitch("hang", false).catch(e => e2 = e.name);
  out.lostOff = [e1, plug.run.get("lost").state, plug.list.find(x => x.id === "lost").on, e2, plug.run.get("hang").state, LOG.slice()];
  // a send handler that rejects: no unhandled rejection, the error is shown, nothing is added
  reset(); mk("f"); LIST[0].on = true; imp = async () => ({ default: c => c.on("send", () => Promise.reject(new Error("rejected"))) });
  await plugLoad(); await tick(); const f = plugFields({ by: "form", text: "x" }); await tick();
  out.reject = [f, $("err").textContent, unhandled];
  clearInterval(keep); console.log(JSON.stringify(out));
})();
"""
        r = subprocess.run(["node", "-e", js], capture_output=True, text=True, timeout=30)
        self.assertEqual(r.returncode, 0, r.stderr)
        out = json.loads(r.stdout)
        self.assertEqual(out["importOff"], ["starting", "off", []])
        self.assertEqual(out["beganOff"], [["b off"], ["b off"], "this plugin is not running", "off", "{}"])
        self.assertEqual(out["heldRead"], [True, 1, "c", 1])  # the switch hadn't gone out while the read was held
        self.assertEqual(out["saves"], ["2", 1])  # only the first save had gone out while it was held
        self.assertEqual(out["delayedOff"], [0, False])
        self.assertEqual(out["hung"], ["TimeoutError", 1])
        self.assertEqual(out["lostOff"], ["", "off", False, "TimeoutError", "started", ["off"]])
        self.assertEqual(out["reject"], [{}, "Plugin “f” send: rejected", 0])

    def test_page_plugin_setting_sends_what_was_typed_after_a_send(self):
        # a path saved, changed, then typed back before the change returned: the second save goes out (it differs from the last SENT, not from the last saved);
        # a failed save lets the same value go again
        import shutil
        if not shutil.which("node"):
            self.skipTest("node not installed")
        app, st = (ROOT / "app.js").read_text(), (ROOT / "settings.js").read_text()
        js = r"""
class N { constructor(tag, props) { this.tag = tag; this.props = props || {}; this.kids = []; this.parent = null; }
  append(...k) { for (const n of k) if (n && typeof n === "object") { n.parent = this; this.kids.push(n); } else if (n != null) this.kids.push(n); } remove() {} }
const h = (tag, props, ...kids) => { const n = new N(tag, props); n.append(...kids.flat()); return n; }, el = (tag, cls, text) => h(tag, { class: cls }, text);
const els = {}, $ = id => els[id] ||= Object.assign(new N("div"), { textContent: "", value: "" });
const document = { head: new N("head"), hidden: false, activeElement: null }, location = { search: "", pathname: "/", hash: "" };
let team = "t", current = "lead", topic = "", view = "settings", tab = "chat", members = [];
const listed = () => true, fit = () => {}, guard = f => f, poll = f => f;
let srv = "/tmp/a", held = null, fail = false; const posts = [];
const gate = () => { let go; const p = new Promise(r => go = r); return { p, go }; };
const api = async (url, body) => {
  if (body?.settings) { posts.push(body.settings.k); const g = held; held = null; if (g) await g.p; if (fail === "lost") { fail = false; srv = body.settings.k; throw new Error("timed out"); } if (fail) { fail = false; throw new Error("refused"); } srv = body.settings.k; }
  return { plugins: [{ id: "p", name: "p", parts: ["page"], on: true, settings: [{ key: "k", label: "K", value: srv, found: srv.startsWith("/tmp/f") }] }], error: null };
};
""" + app[app.index("// ---------- plugins:"):] + "\n" + st[st.index("const PLUG_TRUST"):st.index("function drawPlugins")] + r"""
(async () => {
  plugList(await api("/api/plugins"));
  const card = h("div", null, ...plugDetails(plug.list[0])), find = n => n.props?.id === "plugf-p-k" ? n : n.kids.map(k => k && k.kids && find(k)).find(Boolean);
  const input = find(card); input.value = input.props.value;
  const typ = v => { input.value = v; return input.props.onchange({ target: input }); };
  held = gate(); const g1 = held; const one = typ("/tmp/b"); await new Promise(r => setTimeout(r, 5));
  const two = typ("/tmp/a"); g1.go(); await one; await two;  // b is out, a is typed back before b returns
  const out = { sent: posts.slice(), server: srv, field: input.value };
  fail = true; await typ("/tmp/c"); const afterFail = input.value;
  await typ("/tmp/c");  // the same value again after the failure
  const label = input.parent, txt = n => n.textContent ?? n.kids.join(""), errs = () => txt(label.kids[label.kids.length - 1]), mark = () => txt(label.kids[0].kids[2]);
  out.retry = [posts.slice(2), srv, afterFail, input.value, errs()];
  fail = "lost"; await typ("/tmp/found");  // landed, but the answer timed out: no error, the label follows the server
  out.lost = [srv, input.value, errs(), mark()];
  console.log(JSON.stringify(out));
})();
"""
        r = subprocess.run(["node", "-e", js], capture_output=True, text=True, timeout=30)
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(json.loads(r.stdout), {"sent": ["/tmp/b", "/tmp/a"], "server": "/tmp/a", "field": "/tmp/a", "retry": [["/tmp/c", "/tmp/c"], "/tmp/c", "/tmp/a", "/tmp/c", ""], "lost": ["/tmp/found", "/tmp/found", "", "found"]})

    def test_page_colours_choice_switches_a_theme_at_once(self):
        # Settings > General "Colours" under node: the same switch as on the Plugins page, /theme.css read again under a new address,
        # other windows' switches on coming back, picks in a row, a refused one, ?plugins=off, and what a theme's card says
        if not shutil.which("node"):
            self.skipTest("node not installed")
        app, st = (ROOT / "app.js").read_text(), (ROOT / "settings.js").read_text()
        js = r"""
class N { constructor(tag, props) { this.tag = tag; this.props = props || {}; this.kids = []; this.hidden = false; }
  append(...k) { this.kids.push(...k.filter(n => n != null)); } replaceChildren(...k) { this.kids = []; this.append(...k); } remove() {}
  all(f) { return this.kids.flatMap(k => k.all ? [...f(k) ? [k] : [], ...k.all(f)] : []); }
  setAttribute(k, v) { this.props[k] = v; }
  querySelectorAll() { return this.all(n => n.tag === "input"); } }
""" + FAKE_DOM + r"""
const h = (tag, props, ...kids) => { const n = new N(tag, props); n.append(...kids.flat(Infinity).filter(k => k !== false)); if (tag === "input") Object.assign(n, { value: props.value, checked: !!props.checked, disabled: !!props.disabled }); return n; }, el = (tag, cls, text) => h(tag, { class: cls }, text);
const text = n => typeof n === "string" ? n : n.kids.map(text).join(" ");
const els = {}, $ = id => id in els ? els[id] : (els[id] = Object.assign(new N("div"), { textContent: "", value: "" }));
const on = {}, addEventListener = (type, f) => on[type] = f;
const document = { head: new N("head"), hidden: false, activeElement: null, querySelectorAll: sel => sel !== "input[data-plug]" ? [] : Object.values(els).filter(n => n?.all).flatMap(n => [n, ...n.all(() => true)]).filter(n => n.props["data-plug"]) }, location = { search: SEARCH, pathname: "/", hash: "" };
let team = "t", current = "lead", topic = "", view = "settings", tab = "chat", members = [];
const listed = () => true, fit = () => {};
const guard = fn => async (...a) => { try { $("err").textContent = ""; await fn(...a); } catch (e) { $("err").textContent = e.message; } };
const poll = fn => async () => { try { await fn(); } catch (e) { $("err").textContent = e.message; } };
const theme = (id, extra) => ({ id, name: "N-" + id, about: "", path: "/p/" + id, shipped: false, parts: ["theme"], on: false, error: null, note: null, settings: [], ...extra });
let LIST = [], down = false, refuse = false, held = null, sent; const posts = [];
const api = async (url, body) => {
  if (down) throw new Error("down");
  if (body) {
    sent = body;
    posts.push([body.id, body.on]);
    const g = held; held = null; if (g) await g;
    if (refuse) throw new Error("refused");
    const p = LIST.find(x => x.id === body.id);
    if (body.on && p.parts.includes("theme")) for (const o of LIST) if (o.parts.includes("theme")) o.on = false;
    p.on = body.on;
  }
  return { plugins: LIST.map(p => ({ ...p })), error: null };
};
if (SEARCH) els["theme-css"] = null; else $("theme-css").href = "/theme.css";
""" + app[app.index("// ---------- plugins:"):] + "\n" + st[st.index("const PLUG_TRUST"):st.index("function drawPlugins")] \
    + st[st.index("function plugPaint"):st.index("function drawAppSettings")] + r"""
const box = $("colours"), radios = () => box.querySelectorAll().map(i => [i.value, i.checked]);
const picked = () => box.querySelectorAll().filter(i => i.checked).map(i => i.value), href = () => els["theme-css"]?.href ?? null;
const pick = v => { for (const i of box.querySelectorAll()) i.checked = i.value === v; return box.querySelectorAll().find(i => i.value === v).props.onchange(); };
const tick = () => new Promise(r => setTimeout(r, 5)), out = {};
(async () => {
  down = true; await readColours(); const unread = href();  // the first read fails, and a theme goes on before the next one
  down = false; LIST = [theme("warm", { on: true })]; await readColours(); out.first = [unread, href()];
  LIST = [theme("x", { parts: ["page"] })]; await readColours(); out.none = [box.hidden, href()];
  LIST.push(theme("warm"), theme("pale"), theme("broken", { parts: [], error: "bad" }));
  await readColours(); out.list = [box.hidden, radios(), box.all(n => n.tag === "label").map(text), box.all(n => n.props.role === "radiogroup").map(n => n.props["aria-label"]), href()];
  const first = box.querySelectorAll()[0];
  await pick("warm"); out.warm = [posts.splice(0), href(), picked(), box.querySelectorAll()[0] === first]; out.flag = sent.theme;
  await pick(""); out.own = [posts.splice(0), href(), picked()];
  // another window switched: the next return here takes it, and nothing changes while this one is hidden
  LIST[2].on = true; document.hidden = true; await on.visibilitychange(); const unseen = [href(), picked()];
  document.hidden = false; await on.focus(); out.back = [unseen, href(), picked(), posts.length];
  // two picks before the first is answered: sent in order, the radios keep the last
  let go; held = new Promise(r => go = r);
  const a = pick("warm"), b = pick(""); await tick(); const during = picked(); go(); await a; const between = picked(); await b;
  out.row = [posts.splice(0), during, between, picked(), LIST.filter(p => p.on).length];
  refuse = true; await pick("warm"); out.refused = [picked(), $("err").textContent]; refuse = false; posts.length = 0;
  // two on in the list (a hand-edited plugins.json): "coteam's own" switches off both
  LIST[1].on = LIST[2].on = true; await readColours(); await pick(""); out.two = [posts.splice(0), picked(), LIST.filter(p => p.on).length];
  // the Plugins page: a theme's row says what it is; switching one there unticks the other and moves the radios
  LIST[2].on = true; LIST[1].note = "skipped, coteam has no such colour: `glow`"; await readColours();
  const card = p => h("div", null, ...plugDetails(plug.list.find(q => q.id === p))), words = p => card(p).all(n => n.props.class === "ps-trust" || n.props.class === "muted").map(text);
  out.cards = [words("warm"), words("pale"), words("x").some(t => t.startsWith(PLUG_TRUST))];
  out.state = plugStateNodes(plug.list.find(p => p.id === "pale")).length;  // a theme on has no "no page part" line
  view = "plugins";
  for (const id of ["warm", "pale"]) { const p = plug.list.find(q => q.id === id); els["sw-" + id] = plugSw(p, "plug-on-" + id); els["plug-on-" + id] = els["sw-" + id].kids[0]; }
  await plugSwitch("warm", true); out.synced = [els["plug-on-warm"].checked, els["plug-on-pale"].checked, picked(), els["sw-warm"].lastChild.textContent, els["sw-pale"].lastChild.textContent];
  out.note = box.all(n => n.tag === "small").map(text);
  console.log(JSON.stringify(out));
})();
"""
        for search in ('""', '"?plugins=off"'):
            r = subprocess.run(["node", "-e", f"const SEARCH = {search};\n" + js], capture_output=True, text=True, timeout=30)
            self.assertEqual(r.returncode, 0, r.stderr[-1500:])
            o, off = json.loads(r.stdout), search != '""'
            url = lambda n: None if off else f"/theme.css?{n}" if n else "/theme.css"
            self.assertEqual(o["first"], [url(0), url(1)])
            self.assertEqual(o["none"], [True, url(2)])
            self.assertEqual(o["list"], [False, [["", True], ["warm", False], ["pale", False]], [" coteam's own", " N-warm", " N-pale"], ["Colours"], url(2)])
            self.assertEqual(o["warm"], [[["warm", True]], url(3), ["warm"], True])  # the same radios: the focus stays
            self.assertEqual(o["flag"], True)  # the server refuses a theme folder that holds code by now
            self.assertEqual(o["own"], [[["warm", False]], url(4), [""]])
            self.assertEqual(o["back"], [[url(4), [""]], url(5), ["pale"], 0])
            self.assertEqual(o["row"], [[["warm", True], ["warm", False]], [""], [""], [""], 0])
            self.assertEqual(o["refused"], [[""], "refused"])
            self.assertEqual(o["two"], [[["warm", False], ["pale", False]], [""], 0])
            warm, pale, plain = o["cards"]
            self.assertIn("Only colours, checked by coteam: a theme runs no code.", " ".join(warm))
            self.assertIn("skipped, coteam has no such colour: `glow`", warm)
            self.assertEqual(o["state"], 0)  # pale is on, and says nothing more
            self.assertTrue(plain)
            self.assertEqual(o["synced"], [True, False, ["warm"], "On", "Off"])
            self.assertEqual(o["note"][0], "For every browser, unlike the rest here.")  # Appearance says "for this browser"
            self.assertEqual(len(o["note"]), 2 if off else 1)
            if off:
                self.assertIn("Themes are off in this window", o["note"][1])
        self.assertIn('h("div", { class: "field", id: "colours", hidden: true })', st)

    def test_page_plugins_has_its_own_page(self):
        # the rail's page, under node: rows shut unless a plugin that is on broke, code switched on only with its trust text in view,
        # the themes in a group of their own, and an open row (with what is typed in it) left alone by repaints
        html, st = (ROOT / "index.html").read_text(), (ROOT / "settings.js").read_text()
        self.assertLess(html.index('<a href="#/automations" data-view="automations">'), html.index('<a href="#/plugins" data-view="plugins">'))
        self.assertIn('<section id="v-plugins" hidden></section>', html)
        self.assertNotIn("#/settings/plugins", html + page_text())
        self.assertIn('if (view === "plugins") openPlugins();', page_text())
        if not shutil.which("node"):
            self.skipTest("node not installed")
        app = (ROOT / "app.js").read_text()
        self.assertIn("[readRuns, 10000]", html)  # read again while the page is open
        js = r"""
class N { constructor(tag, props) { this.tag = tag; this.props = props || {}; this.kids = []; this.hidden = !!this.props.hidden; this.className = this.props.class || ""; }
  append(...k) { this.kids.push(...k.filter(n => n != null)); } replaceChildren(...k) { this.kids = []; this.append(...k); } remove() {}
  get childNodes() { return this.kids; } setAttribute(k, v) { this.props[k] = v; }
  get textContent() { return this.kids.map(k => k.tag ? k.textContent : k).join(""); } set textContent(v) { this.kids = [v]; }
  all(f) { return this.kids.flatMap(k => k.all ? [...f(k) ? [k] : [], ...k.all(f)] : []); } }
""" + FAKE_DOM + r"""
const h = (tag, props, ...kids) => { const n = new N(tag, props); n.append(...kids.flat(Infinity).filter(k => k !== false && k !== 0)); if (tag === "input") Object.assign(n, { value: props.value, checked: !!props.checked, disabled: !!props.disabled }); return n; }, el = (tag, cls, text) => h(tag, { class: cls }, text);
const els = {}, $ = id => els["v-plugins"]?.all(n => n.props.id === id)[0] || plugBox?.all(n => n.props.id === id)[0] || (els[id] ||= new N("div"));
const document = { head: new N("head"), body: new N("body"), hidden: false, activeElement: null,
  querySelectorAll: sel => sel !== "input[data-plug]" ? [] : [els["v-plugins"], plugBox].filter(Boolean).flatMap(r => r.all(n => n.props["data-plug"])) }, location = { search: SEARCH, pathname: "/", hash: "" };
const addEventListener = () => {};
let team = "t", current = "lead", topic = "", view = "plugins", tab = "chat", members = [];
const listed = () => true, fit = () => {}, guard = fn => fn, poll = fn => fn, time = ts => "T(" + ts + ")";
const plugin = (id, extra) => ({ id, name: "N-" + id, about: "does " + id, shipped: false, path: "/p/" + id, parts: ["page"], on: false, error: null, note: null, settings: [], ...extra });
const file = (value, found) => [{ key: "k", label: "K", type: "file", value, found }];
let LIST = [plugin("off", { settings: file("", false) }), plugin("broke", { on: true }), plugin("fine", { on: true }),
  plugin("bad", { about: "", parts: [], error: "needs a newer coteam" }), plugin("lost", { on: true, settings: file("/gone", false) }),
  plugin("kept", { settings: file("/gone", false) }), plugin("warm", { parts: ["theme"], look: { light: { bg: "#fff", text: "red;x" }, dark: { bg: "#000", text: "#a1b2c3" } } })], down = false;
const posts = [], said = [], gates = [], saved = []; let holding = false, refuse = false, gets = 0;
const api = async (url, body) => {
  if (down) throw new Error("down");
  if (holding && !body) await new Promise(r => gates.push(r));
  if (!body) gets++;
  if (body?.settings) {
    saved.push(body.settings);
    if (refuse) throw new Error("refused");
    for (const [k, v] of Object.entries(body.settings)) { const s = LIST.find(x => x.id === body.id).settings.find(s => s.key === k); if (s.type === "secret") s.set = s.found = !!v; else s.value = v; }
  } else if (body) {
    const p = LIST.find(x => x.id === body.id);
    posts.push([body.id, body.on]); said.push(body.theme);
    if (body.on && body.theme && !p.parts.includes("theme")) throw new Error("not only colours");
    p.on = body.on;
  }
  return { plugins: LIST.map(p => ({ ...p })), error: null };
};
""" + app[app.index("// ---------- plugins:"):] + "\n" + st[st.index("const PLUG_TRUST"):st.index('// Settings > General, "Colours"')] + r"""
function paintColours() {}
for (const id of ["broke", "fine"]) plug.run.set(id, { id, name: id, state: "started", on: {}, nodes: [], host: el("div"), settings: {}, found: {}, err: "", last: "" });
Object.assign(plug.run.get("broke"), { state: "failed", err: "boom", last: "failed to start: boom" });
const page = () => $("v-plugins"), ids = () => page().all(n => n.tag === "article").map(a => a.props.id.slice(10));
const state = id => $("plug-cs-" + id).textContent, cls = id => $("plug-card-" + id).className, sw = id => $("plug-on-" + id), word = id => sw(id).parent.lastChild.textContent;
const press = (box, at) => { box.checked = !box.checked; return box.props.onchange({ target: box, timeStamp: at }); };
const click = id => $("plug-open-" + id).props.onclick(), shut = () => { document.activeElement = document.body; plugBox.close(); };
const dlg = () => [plugId, !!plugBox?.open], first = id => $("plug-first-" + id).textContent, firstCls = id => $("plug-trust-" + id).className, out = {};
(async () => {
  await openPlugins();
  out.drawn = [ids(), ids().map(cls), ids().map(state), $("plug-count").textContent];
  out.groups = page().kids.map(k => k.props.class === "pcards" ? k.all(n => n.tag === "article").length : k.props.class === "head" ? "head" : k.textContent);
  out.about = ["off", "bad"].map(id => $("plug-card-" + id).all(n => n.props.class === "pc-about")[0].textContent);
  out.look = $("plug-card-warm").all(n => n.props.class === "pc-look")[0].kids.map(half => half.style.vars);  // a value that is no #hex is not used
  const fine = plug.list.find(q => q.id === "fine");  // a program that says "running" says it once
  out.once = [plugStateNodes({ ...fine, run: { state: "running" } }).flat().filter(Boolean).length, plugStateNodes(fine).flat().filter(Boolean)];
  // a click opens the plugin in the dialog, with the trust text on top while it is off; shutting it gives the focus back to the card
  click("lost"); out.field = [$("plugf-lost-k").props.value, $("plugf-lost-k").props.disabled]; shut();
  click("off"); out.click = [dlg(), plugBox.all(n => n.tag === "h2")[0].textContent, firstCls("off"), first("off"), $("plug-dlg-off").checked];
  document.activeElement = document.body; shut(); out.closed = [dlg(), $("plug-open-off").focused];
  // reopened at the top, the warning focused (not the switch, which names it); a plugin that is on gets no such focus
  click("off"); out.focus = [$("plug-trust-off").focused, $("plug-trust-off").props.tabindex, $("plug-dlg-off").props["aria-describedby"]];
  plugBox.scrollTop = 500; shut(); click("off"); out.scroll = [plugBox.scrollTop, $("plug-trust-off").focused]; shut();
  click("fine"); out.noFocus = [$("plug-trust-fine").focused ?? 0, plugBox.scrollTop]; shut();
  // the close event comes late, after the dialog was opened again: that one is left alone
  click("lost"); const late = plugBox.onclose; plugBox.onclose = null; plugBox.close(); click("kept"); plugBox.onclose = late; late();
  out.late = [dlg(), plugBox.kids.length > 0, !!$("plug-h")]; shut();
  // a card's switch turns code on only by opening the plugin; the dialog's own switch does it
  await press(sw("off")); out.gate = [posts.splice(0), sw("off").checked, word("off"), dlg(), firstCls("off"), first("off"), $("plug-trust-off").textContent.startsWith(PLUG_TRUST)];
  const field = $("plugf-off-k"); field.value = "typing";
  await press($("plug-dlg-off")); out.on = [posts.splice(0), sw("off").checked, word("off"), $("plug-dlg-off").checked, firstCls("off"), first("off"), $("plugf-off-k") === field, field.value, cls("off"), $("plug-count").textContent];
  shut();
  await press(sw("fine")); out.shutOff = [posts.splice(0), dlg(), cls("fine"), word("fine"), $("plug-count").textContent];  // off needs no reading, and opens nothing
  await press(sw("warm")); out.theme = [posts.splice(0), dlg(), cls("warm"), state("warm"), word("warm")];  // colours only: straight on
  await press(sw("warm")); out.themeOff = [posts.splice(0), cls("warm"), state("warm")];
  // a double click on a card's switch: the second click lands on the dialog's switch, too soon to have read anything
  await press(sw("kept")); const soon = performance.now(); await press($("plug-dlg-kept"), soon); out.soon = [posts.splice(0), $("plug-dlg-kept").checked, sw("kept").checked];
  await press($("plug-dlg-kept"), soon + 600); out.later600 = [posts.splice(0), sw("kept").checked]; await press($("plug-dlg-kept"), soon + 700); out.offSoon = posts.splice(0); shut();
  // a repaint keeps the cards; a plugin that breaks while on turns red
  await press(sw("fine")); out.openOnly = [posts.splice(0), dlg()]; shut();
  LIST[2].on = true; await plugRead(); plugPaint(); const before = [cls("fine"), state("fine")];
  plugBad(plug.run.get("fine"), new Error("bang"), "tick"); out.later = [before, cls("fine"), state("fine"), dlg()];
  // a press on a card of code twice: the plugin opens twice, nothing is switched on; in the dialog it goes on and off
  posts.splice(0); await press(sw("kept")); await press(sw("kept")); out.twice = [posts.splice(0), sw("kept").checked, dlg()];
  await press($("plug-dlg-kept")); out.read = [posts.splice(0), word("kept"), $("plug-dlg-kept").checked]; await press($("plug-dlg-kept")); out.quickOff = [posts.splice(0), word("kept")]; shut();
  // a theme whose folder holds code now, under a card that still says "only colours": refused, drawn again as code, shut
  const warm = LIST[6], groups = () => page().all(n => n.tag === "h2").length;
  const became = () => [posts.splice(0), sw("warm").checked, dlg(), groups(), $("err").textContent];
  const guarded = fn => fn().catch(e => { $("err").textContent = e.message; });
  said.length = 0; Object.assign(warm, { parts: ["page"] }); await guarded(() => press(sw("warm"))); out.shutTheme = [became(), said.splice(0)];
  await press(sw("warm")); out.thenGate = [posts.splice(0), dlg()]; shut();
  // the same from the dialog of the theme, the list read again since (the window got the focus)
  $("err").textContent = ""; warm.parts = ["theme"]; await openPlugins(); click("warm");
  warm.parts = ["page"]; await plugRead(); plugPaint(); const stale = $("plug-trust-warm").textContent.startsWith(PLUG_COLOURS);
  await guarded(() => press($("plug-dlg-warm"))); out.openTheme = [stale, ...became()];
  // drawn as code, a theme by now: it goes on, and the dialog gives way to the new drawing
  click("kept"); LIST[5].parts = ["theme"]; await plugRead(); said.length = 0; await press($("plug-dlg-kept"));
  out.nowTheme = [posts.splice(0), said.splice(0), sw("kept").checked, groups(), dlg()];
  // left and opened again while the list loads: the first answer draws nothing and leaves the page inert, a plugin's own settings stay
  const host = el("div"), mine = el("input"), was = sw("fine"), tick = () => new Promise(r => setTimeout(r, 5));
  plug.run.set("off", { id: "off", name: "off", state: "started", on: {}, nodes: [], host, settings: {}, found: {}, err: "", last: "" });
  host.append(mine); plugPaint(); holding = true; const a = openPlugins(), b = openPlugins(); await tick(); gates.shift()(); await a;
  const early = [$("v-plugins").inert, sw("fine") === was]; await tick(); gates.shift()(); await b; holding = false;
  click("off"); out.reopen = [early, $("v-plugins").inert, sw("fine") === was, $("plug-set-off").kids[0] === host, host.kids[0] === mine]; shut();
  plug.error = "plugins.json is damaged"; down = true; await openPlugins(); out.down = [$("err").textContent, ids().length];
  // a program that stays, a secret and a line of text
  const tele = plugin("tele", { parts: ["program"], on: true, run: { state: "running", since: null, next: null, lines: [] }, settings: [
    { key: "token", label: "Token", type: "secret", value: "", set: false, found: false }, { key: "chat", label: "Chat", type: "text", value: "42", found: true }] });
  LIST.push(tele); plug.error = null; down = false; $("err").textContent = ""; await openPlugins(); click("tele");
  const token = $("plugf-tele-token"), chat = $("plugf-tele-chat"), run = () => [$("plug-run-tele").textContent, $("plug-lines-tele").textContent];
  const clear = plugBox.all(n => n.props["aria-label"] === "Clear Token")[0];
  const named = plugBox.all(n => n.tag === "label" && n.props.for === "plugf-tele-token")[0], mark = () => [named.all(n => n.className === "plug-found")[0].textContent, clear.hidden, token.placeholder];
  const change = (field, value) => { field.value = value; return field.props.onchange({ target: field }); };
  out.fields = [token.props.type, token.props.autocomplete, token.props.value, chat.props.value, chat.props.maxlength, mark(), plugBox.all(n => n.tag === "label" && n.kids.includes(chat))[0].all(n => n.className?.startsWith("plug-found")).length];
  out.running = [state("tele"), cls("tele"), ...run(), $("plug-state-tele").textContent];
  await change(token, " 123:abc "); out.set = [saved.splice(0), token.value, ...mark()];
  await change(token, "  "); out.empty = saved.length;
  refuse = true; await change(token, "nope"); refuse = false; out.refused = [saved.splice(0).length, token.value, mark()[0], plugBox.all(n => n.props.class === "field" && n.kids.includes(named))[0].all(n => n.className === "ferr").map(n => n.textContent)];
  // the cause gone, Enter tries the same text again: once, not while held down, and not a second time while on its way
  let stopped = 0; const enter = repeat => token.props.onkeydown({ key: "Enter", repeat, target: token, preventDefault: () => stopped++ });
  refuse = true; await change(token, "nope"); saved.length = 0; await enter(); await enter(true); out.again = [saved.splice(0).length, token.value, stopped];
  refuse = false; await Promise.all([enter(), enter(), change(token, "nope")]); out.retried = [saved.splice(0), token.value, stopped];
  await enter(); out.quiet = [saved.length, stopped];  // nothing refused: the key is the browser's
  let focused = 0; token.focus = () => focused++; document.activeElement = clear; await clear.props.onclick(); document.activeElement = null;
  out.cleared = [saved.splice(0), ...mark(), focused];
  await change(chat, " 7 "); out.text = [saved.splice(0), chat.value];
  // read again by itself: the card says it, and what is typed stays
  chat.value = "typing"; Object.assign(tele, { run: { state: "waiting", since: null, next: "N", lines: ["one", "<b>two</b>"] } });
  await readRuns(); out.waiting = [state("tele"), cls("tele"), ...run(), $("plugf-tele-chat") === chat && chat.value];
  tele.run = { state: "locked", since: null, next: null, lines: [] }; await readRuns(); out.locked = [state("tele"), ...run()];
  view = "settings"; let n = gets; await readRuns(); const away = gets - n; view = "plugins";
  tele.on = false; await plugRead(); plugPaint(); n = gets; await readRuns(); out.idle = [away, gets - n, state("tele"), cls("tele"), ...run()];
  // a Reload button in a state line stays through repaints
  shut(); click("lost"); const reload = $("plug-state-lost").kids[1]; plugPaint(); out.reload = [state("lost"), $("plug-state-lost").textContent, $("plug-state-lost").kids[1] === reload && !!reload];
  console.log(JSON.stringify(out));
})();
"""
        r = subprocess.run(["node", "-e", 'const SEARCH = "";\n' + js], capture_output=True, text=True, timeout=30)
        self.assertEqual(r.returncode, 0, r.stderr[-1500:])
        o = json.loads(r.stdout)
        rows = ["off", "broke", "fine", "bad", "lost", "kept", "warm"]
        self.assertEqual(o["drawn"], [rows, ["pcard off", "pcard on bad", "pcard on", "pcard off bad", "pcard on bad", "pcard off", "pcard off"],
                                      ["", "Failed to start", "Running", "Can't be used", "K: not found", "", ""], "3 of 7 on"])  # trouble says it on the card
        self.assertEqual(o["groups"], ["head", 6, "Colour themes", "Colours only. You can also choose one in Settings > General > Colours.", 1])
        self.assertEqual(o["about"], ["does off", "needs a newer coteam"])  # why it can't be used shows on the card
        self.assertEqual(o["look"], [{"--t-bg": "#fff"}, {"--t-bg": "#000", "--t-text": "#a1b2c3"}])
        self.assertEqual(o["field"], ["/gone", False])  # what is saved is in the field
        self.assertEqual(o["click"], [["off", True], "N-off", "ps-trust first", "Not switched on yet: switch it on above.", False])
        self.assertEqual(o["closed"], [["", False], 1])
        self.assertEqual(o["once"], [0, ["Running."]])
        self.assertEqual(o["focus"], [1, "-1", "plug-trust-off"])
        self.assertEqual(o["scroll"], [0, 1])  # the dialog is reused, but opens at the top
        self.assertEqual(o["noFocus"], [0, 0])
        self.assertEqual(o["late"], [["kept", True], True, True])
        self.assertEqual(o["gate"], [[], False, "Off", ["off", True], "ps-trust first", "Not switched on yet: switch it on above.", True])
        self.assertEqual(o["on"], [[["off", True]], True, "On", True, "ps-trust", "", True, "typing", "pcard on", "4 of 7 on"])
        self.assertEqual(o["shutOff"], [[["fine", False]], ["", False], "pcard off", "Off", "3 of 7 on"])  # switching off needs no reading
        self.assertEqual(o["theme"], [[["warm", True]], ["", False], "pcard on", "In use", "On"])  # colours only: straight on
        self.assertEqual(o["themeOff"], [[["warm", False]], "pcard off", ""])
        self.assertEqual([o["soon"], o["later600"], o["offSoon"]], [[[], False, False], [[["kept", True]], True], [["kept", False]]])  # off is never held back
        self.assertEqual(o["openOnly"], [[], ["fine", True]])
        self.assertEqual(o["later"], [["pcard on", "Reload the page to start it"], "pcard on bad", "Hit an error", ["", False]])  # off and on again: a module can't be unloaded
        self.assertEqual(o["twice"], [[], False, ["kept", True]])
        self.assertEqual((o["read"], o["quickOff"]), ([[["kept", True]], "On", True], [[["kept", False]], "Off"]))
        self.assertEqual(o["shutTheme"], [[[["warm", True]], False, ["", False], 0, "not only colours"], [True]])
        self.assertEqual(o["thenGate"], [[], ["warm", True]])
        self.assertEqual(o["openTheme"], [True, [["warm", True]], False, ["", False], 0, "not only colours"])
        self.assertEqual(o["nowTheme"], [[["kept", True]], [False], True, 1, ["", False]])
        self.assertEqual(o["reopen"], [[True, True], False, False, True, True])
        self.assertEqual(o["down"], ["down", 7])
        self.assertEqual(o["fields"], ["password", "new-password", None, "42", "500", ["not set", True, ""], 0])
        self.assertEqual(o["running"], ["Running", "pcard on", "Its program is running.", "", ""])  # and no word about a page part
        ph = "Paste a new one to replace it"
        self.assertEqual(o["set"], [[{"token": "123:abc"}], "", "set", False, ph])
        self.assertEqual(o["empty"], 0)  # leaving it empty doesn't clear it
        self.assertEqual(o["refused"], [1, "nope", "set", ["refused"]])  # kept: not to be pasted again
        self.assertEqual(o["again"], [1, "nope", 2])  # the held key is swallowed too
        self.assertEqual((o["retried"], o["quiet"]), ([[{"token": "nope"}], "", 3], [0, 3]))
        self.assertEqual(o["cleared"], [[{"token": ""}], "not set", True, "", 1])
        self.assertEqual(o["text"], [[{"chat": "7"}], "7"])
        self.assertEqual(o["waiting"], ["Stopped. Starts again at T(N)", "pcard on bad", "Its program stopped. Starts again at T(N).", "one\n<b>two</b>", "typing"])
        self.assertEqual(o["locked"], ["Another coteam runs its program", "Another coteam runs its program.", ""])
        self.assertEqual(o["idle"], [0, 0, "", "pcard off", "", ""])  # read only while the page is open and such a plugin is on
        self.assertEqual(o["reload"], ["K: not found", "Turned on: reload the page to start it. Reload", True])

    def wrapper(self, hang=True):
        """A fake program (a Python or a Whisper) that starts a worker with its output redirected, notes its pid, its TMPDIR and its
        last argument (the recording or the output file), and then waits or ends: (path, child pid file, TMPDIR file, file argument file)."""
        child, tmpd, last, wrapper = (self.tmp / (n + str(hang)) for n in ("child", "tmpd", "last", "wrapper"))
        wrapper.write_text(f'#!/bin/sh\nsleep 60 >/dev/null 2>&1 &\necho $! > "{child}"\necho "$TMPDIR" > "{tmpd}"\nfor a; do :; done\n'
                           f'echo "$a" > "{last}"\n' + ("wait\n" if hang else "echo ok\n"))
        wrapper.chmod(0o755)
        return wrapper, child, tmpd, last

    def gone(self, pidfile):
        def check():
            try:
                os.kill(int(pidfile.read_text()), 0)  # signal 0: only asks
            except ProcessLookupError:
                return True
            return False
        return check

    def call_ended_clean(self, wrapper_files, why):
        """After a call that was ended: no worker, and no folder of the call's, nor the file the program had put in it."""
        _, child, tmpd, last = wrapper_files
        self.wait_for(self.gone(child), f"the worker to die ({why})")
        self.assertFalse(os.path.exists(tmpd.read_text().strip()), why)
        self.assertFalse(os.path.exists(last.read_text().strip()), why)

    def test_a_call_that_is_ended_leaves_no_folder_file_or_worker(self):
        model = self.tmp / "ggml.bin"
        model.write_bytes(b"m")
        audio = base64.b64encode(b"RIFF\x04\0\0\0WAVEdata").decode()
        hang, ends = self.wrapper(), self.wrapper(hang=False)
        self.program("whisper", "voice-input", {"transcribe": {"timeout": 2}}, {"bin": str(hang[0]), "model": str(model)})
        ask = lambda: self.call("transcribe", {"audio": audio, "lang": "ru-RU"}, "whisper")
        # the timeout: core's, and its text
        code, _, body = ask()
        self.assertEqual((code, json.loads(body)), (400, {"error": "transcribe took over 2 s and was stopped"}))
        self.call_ended_clean(hang, "timeout")
        self.assertTrue(hang[3].read_text().strip().startswith(hang[2].read_text().strip()))  # the recording was in the call's folder
        # switched off while the program runs
        for f in hang[1:]:
            f.unlink()
        self.web("/api/plugin", {"id": "whisper", "on": True, "settings": {"bin": str(hang[0]), "model": str(model)}})
        self.plugin("whisper", {"api": 1, "settings": [{"key": "bin", "type": "program"}, {"key": "model", "type": "file"}], "calls": {"transcribe": {"timeout": 30}}},
                    server_py=(ROOT / "plugins" / "voice-input" / "server.py").read_text())
        got = []
        t = threading.Thread(target=lambda: got.append(ask()))
        t.start()
        self.wait_for(lambda: hang[3].exists() and hang[3].read_text().strip(), "the program to run")
        self.assertEqual(self.web("/api/plugin", {"id": "whisper", "on": False})[0], 200)
        t.join(15)
        self.assertEqual((got[0][0], json.loads(got[0][2])["error"]), (400, "whisper was turned off"))
        self.call_ended_clean(hang, "switched off")
        # a program that ends well but leaves a worker: the worker goes, and so does the folder
        self.web("/api/plugin", {"id": "whisper", "on": True, "settings": {"bin": str(ends[0]), "model": str(model)}})
        self.assertEqual(ask()[0::2], (200, b'{"text": "ok"}'))
        self.call_ended_clean(ends, "ended")

    def test_a_server_ended_by_signals_ends_its_plugin_calls(self):
        model = self.tmp / "ggml.bin"
        model.write_bytes(b"m")
        hang = self.wrapper()
        self.program("whisper", "voice-input", {"transcribe": {"timeout": 60}}, {"bin": str(hang[0]), "model": str(model)})

        def ask():
            try:
                self.call("transcribe", {"audio": base64.b64encode(b"RIFF\x04\0\0\0WAVEdata").decode(), "lang": "ru-RU"}, "whisper")
            except OSError:  # the server went away under it
                pass
        t = threading.Thread(target=ask, daemon=True)
        t.start()
        self.wait_for(lambda: hang[3].exists() and hang[3].read_text().strip(), "the program to run")
        started = time.monotonic()
        # Ctrl+C, then SIGTERM at once and more of both while the cleanup runs: none may cut it short
        for sig in (signal.SIGINT, signal.SIGTERM) + (signal.SIGTERM, signal.SIGINT) * 10:
            if self.api_server.poll() is not None:
                break
            self.api_server.send_signal(sig)
            time.sleep(0.005)
        self.assertEqual(self.api_server.wait(10), 0)
        self.assertLess(time.monotonic() - started, 4)  # the app waits 5 s
        self.call_ended_clean(hang, "the server was quit")

    def test_no_plugin_call_starts_once_the_server_is_quitting(self):
        mod, _ = self.in_process()
        with unittest.mock.patch.object(mod.plugin_run, "QUITTING", [1]):
            with self.assertRaisesRegex(mod.Err, "quitting"):
                mod.plugin_call("anything", "speak", {})
        self.assertEqual(mod.plugin_run.PLUGIN_CALLS, {})

    def feed_fields(self, **more):
        return {"team": "main", "team_name": "main", "member": "rita", "display": "Rita", "topic": None, "turn": "a" * 12, **more}

    def test_plugin_feed_is_cut_and_safe_with_several_writers(self):
        from coteam_lib import core, plugin_turn
        with unittest.mock.patch.object(core, "ROOT", self.root), unittest.mock.patch.object(plugin_turn, "FEED_MAX", 4000):
            errors = []
            add = lambda text: plugin_turn.feed_add(self.VOICE, self.feed_fields(), text)

            def writer(n):
                try:
                    for i in range(40):
                        add(f"w{n} item {i} " + "x" * 40)
                except Exception as e:
                    errors.append(repr(e))
            threads = [threading.Thread(target=writer, args=(n,)) for n in range(6)]
            for t in threads:
                t.start()
            for t in threads:
                t.join()
            self.assertEqual(errors, [])
            path = self.root / "feeds" / f"{self.VOICE}.jsonl"
            ids = [i["id"] for i in plugin_turn.feed_items(plugin_turn.feed_text(path))]
            self.assertLessEqual(path.stat().st_size, 4000 + 400)  # cut near the bound
            self.assertEqual(ids, sorted(set(ids)))  # ids rise, none twice
            self.assertEqual(ids[-1], 240)  # none lost: every append took the next id, over the cuts
            self.assertEqual(ids, list(range(ids[0], 241)))
            # a cursor from before the cut gets what is left; a current one only what is new; the end is cut-proof
            self.assertEqual(plugin_turn.plugin_feed(self.VOICE, 0)["items"][0]["id"], ids[0])
            self.assertEqual(plugin_turn.plugin_feed(self.VOICE, ids[-1]), {"next": ids[-1], "items": []})
            add("after")
            self.assertEqual([i["text"] for i in plugin_turn.plugin_feed(self.VOICE, ids[-1])["items"]], ["after"])
            self.assertEqual(plugin_turn.plugin_feed(self.VOICE, 10**6), {"next": 241, "items": []})  # a cursor past the end (the file was replaced)
            self.assertEqual(plugin_turn.plugin_feed(self.VOICE), {"next": 241})
            # at most a page at a time; the next goes on from there
            self.assertEqual(len(plugin_turn.plugin_feed(self.VOICE, ids[0] - 1)["items"]), min(50, len(ids) + 1))
            # a damaged or forged line is skipped (a nested value too), a wrong-typed field is none
            with open(path, "a") as f:
                f.write('{"id": 300, "text": 5}\nnot json\n{"id": 301, "text": "ok", "team": 5, "topic": 7, "kind": 1}\n')
            last = plugin_turn.plugin_feed(self.VOICE, 241)["items"]
            self.assertEqual([(i["id"], i["text"], i["team"], i["topic"], i["kind"]) for i in last], [(301, "ok", None, None, None)])
            # a plugin's feed is its own file: another's ids start at 1, and a bad id is no path
            plugin_turn.feed_add("other-plugin", self.feed_fields(), "x")
            self.assertEqual(plugin_turn.plugin_feed("other-plugin", 0)["items"][0]["id"], 1)
            for bad in ("", "../x", "a/b", "A", None, 5):
                with self.assertRaises(core.Err):
                    plugin_turn.plugin_feed(bad)
                plugin_turn.feed_add(bad, self.feed_fields(), "x")  # best effort: nothing raised, nothing written
            self.assertEqual(sorted(p.name for p in (self.root / "feeds").iterdir() if p.suffix == ".jsonl"), ["other-plugin.jsonl", f"{self.VOICE}.jsonl"])

    def test_plugin_feed_one_item_per_delivered_result(self):
        self.voice_plugin()
        self.coteam("--team", "main", "hire", "cdx", "--role", "r", "--cli", "codex")
        gate = self.tmp / "gate"
        self.env["FAKE_GATE"] = str(gate)  # only a VOICEGATE turn waits for it
        self.background_api()
        feed = lambda: [i["text"] for i in self.get_api(f"/api/plugin-feed?id={self.VOICE}&after=0")["items"]]
        say = lambda text, name="lead": self.post("/api/say", {"team": "main", "name": name, "text": text, "plugins": self.ASK})
        # a summary, a clarification, then a result repeating the summary: once
        say("VOICEBLOCK VOICECLAR one")
        self.wait_for(lambda: feed(), "the summary")
        self.wait_for(lambda: any(e["kind"] == "result" for e in self.log("lead")), "the result")
        self.assertEqual(feed(), ["All done."])
        # a turn that fails after its text said a summary: none
        say("VOICEBLOCK VOICEFAIL two")
        self.wait_for(lambda: any(e["kind"] == "error" and "turn failed" in e["text"] for e in self.log("lead")), "the failure")
        self.assertEqual(feed(), ["All done."])
        # a turn stopped before its result: none
        run = self.root / "teams" / ".run-main"
        say("VOICEBLOCK VOICEGATE three")
        self.wait_for(lambda: (run / "lead.pid").exists() and (run / "lead.pid").read_text().split() and Path(str(gate) + ".reached").exists(), "the gate")
        cli = int((run / "lead.pid").read_text().split()[0])
        self.assertEqual(self.post("/api/stop", {"team": "main", "name": "lead", "turn": cli})[0], 200)
        self.wait_for(lambda: not self.alive(cli), "the CLI to die")
        self.wait_for(lambda: any("stopped by" in e["text"] for e in self.log("lead")), "the stop notice")
        self.assertEqual(feed(), ["All done."])
        # a turn that goes on: each later result with a summary of its own is one more, one with none adds nothing
        say("VOICEBLOCK VOICELATER four")
        self.wait_for(lambda: len(feed()) == 3, "both summaries")
        say("VOICEBLOCK TWO five")
        self.wait_for(lambda: len(feed()) == 4 and sum(e["kind"] == "result" and "second report" in e["text"] for e in self.log("lead")) == 2, "the two results")
        self.assertEqual(feed(), ["All done.", "All done.", "Later.", "All done."])
        # Codex has no text before its result's: the one its message carried
        say("VOICEBLOCK six", "cdx")
        self.wait_for(lambda: len(feed()) == 5, "codex's summary")
        self.assertEqual(feed()[-1], "Codex said.")
        # a summary said before a later result that fails is not the next result's
        say("VOICEBLOCK TWO LATERFAIL VOICELOST seven")
        self.wait_for(lambda: sum(e["kind"] == "result" and "third report" in e["text"] for e in self.log("lead")) == 1, "the third result")
        self.assertEqual(feed(), ["All done.", "All done.", "Later.", "All done.", "Codex said.", "All done."])

    def test_plugin_feed_survives_a_race_a_crash_and_a_held_lock(self):
        from coteam_lib import core, plugin_turn
        feed = self.root / "feeds" / f"{self.VOICE}.jsonl"
        add = lambda text: plugin_turn.feed_add(self.VOICE, self.feed_fields(), text)
        read = lambda after=None: plugin_turn.plugin_feed(self.VOICE, after)
        with unittest.mock.patch.object(core, "ROOT", self.root):
            add("one")
            add("two")
            # a read that races the cut is retried; one that keeps failing is an error, not an empty feed (the cursor stays)
            real = plugin_turn.open_safe
            tries = []

            def flaky(p, mode="w"):
                tries.append(p)
                if len(tries) == 1:
                    raise core.Err("not a plain file")
                return real(p, mode)
            with unittest.mock.patch.object(plugin_turn, "open_safe", flaky):
                self.assertEqual(read(1)["items"][0]["id"], 2)
            other = self.root / "alias"
            os.link(feed, other)  # a hard link: open_safe refuses it, for good
            with self.assertRaises(core.Err):
                read(2)
            other.unlink()
            self.assertEqual(read(2), {"next": 2, "items": []})
            feed.unlink()  # a missing file is an empty feed
            self.assertEqual(read(), {"next": 0})
            # a last line cut short by a crash: the next summary starts a line of its own and keeps its id
            feed.write_text('{"id": 1, "text": "one"}\n{"id": 2, "te')
            add("three")
            self.assertEqual([(i["id"], i["text"]) for i in read(0)["items"]], [(1, "one"), (2, "three")])
            feed.write_text('{"id": 1, "text": "one"}')  # whole, but without its newline
            add("two")
            self.assertEqual([(i["id"], i["text"]) for i in read(0)["items"]], [(1, "one"), (2, "two")])
            # a lock someone holds stalls the turn only for FEED_WAIT, then the summary is given up
            lock = feed.with_name(feed.name + ".lock")
            held, free = threading.Event(), threading.Event()

            def hold():
                with plugin_turn.locked(None, at=lock):
                    held.set()
                    free.wait(2)
            holder = threading.Thread(target=hold)
            holder.start()
            held.wait()
            with unittest.mock.patch.object(plugin_turn, "FEED_WAIT", 0.2):
                begun = time.monotonic()
                add("late")
                self.assertLess(time.monotonic() - begun, 1.5)
            free.set()
            holder.join()
            self.assertEqual([i["text"] for i in read(0)["items"]], ["one", "two"])
            add("after")  # and it works again once the lock is free
            self.assertEqual([i["text"] for i in read(0)["items"]], ["one", "two", "after"])

    def test_plugin_feed_takes_any_text_and_never_fails_a_turn(self):
        from coteam_lib import core, plugin_turn
        with unittest.mock.patch.object(core, "ROOT", self.root), unittest.mock.patch.object(plugin_turn, "FEED_MAX", 600):
            add = lambda text: plugin_turn.feed_add(self.VOICE, self.feed_fields(display="Ri ta"), text)
            add("lone \ud800 and line break")
            add("two")
            for i in range(8):  # past the cut, which writes every line again
                add(f"more {i} ")
            items = plugin_turn.plugin_feed(self.VOICE, 0)["items"]
            ids = [i["id"] for i in items]
            self.assertEqual(ids, list(range(ids[0], 11)))  # a line each, no id twice
            self.assertEqual(items[-1]["display"], "Ri ta")
            self.background_api()
            served = self.get_api(f"/api/plugin-feed?id={self.VOICE}&after=0")["items"]
            self.assertEqual([i["id"] for i in served], ids)
        with unittest.mock.patch.object(core, "ROOT", self.root):
            for what in (ValueError("bad"), UnicodeEncodeError("utf-8", "x", 0, 1, "bad")):
                with unittest.mock.patch.object(plugin_turn, "feed_items", side_effect=what):
                    plugin_turn.feed_add(self.VOICE, self.feed_fields(), "x")  # best effort: nothing raised

    def test_plugin_feed_after_blank_is_refused(self):
        self.background_api()
        for q in ("&after=", "&after=x"):
            with self.assertRaises(urllib.error.HTTPError, msg=q):
                self.get_api(f"/api/plugin-feed?id={self.VOICE}" + q)
        self.assertEqual(self.get_api(f"/api/plugin-feed?id={self.VOICE}"), {"next": 0})

    def test_plugin_turn_fields_are_checked_again(self):
        """Members write queue lines: what the page's route cleaned, run_turn checks again, and only manifest words reach the prompt."""
        from coteam_lib import plugin_turn
        self.voice_plugin()
        self.voice_plugin(pid="off-one", cut="aside", on=False)
        self.plugin("no-turn", {"api": 1})
        self.plugins_on({"no-turn": True})
        self.coteam("hire", "rita", "--role", "r")
        self.background_api()
        parts = {"voice-note": {"note": "n", "fields": {"lang": {"": "-", "*": "{value}"}, "gender": {"f": "F"}}}}
        ask = plugin_turn.asked_plugins
        self.assertEqual(ask({"voice-note": {"lang": "ru-RU", "gender": "f", "extra": "x", "x y": "z"}}, parts), {"voice-note": {"lang": "ru-RU", "gender": "f"}})
        self.assertEqual(ask({"voice-note": {"lang": "ru RU", "gender": ["f"]}, "off-one": {}, "no-turn": {}, 5: {}}, parts), {"voice-note": {}})
        self.assertEqual([ask(v, parts) for v in (None, 5, "x", [], [1], {"voice-note": 5}, {"voice-note": None})],
                         [{}, {}, {}, {}, {}, {"voice-note": {}}, {"voice-note": {}}])
        note = plugin_turn.turn_note
        t = parts["voice-note"]
        self.assertEqual(note({**t, "note": "a {lang} b {gender} c {nope}"}, {"lang": "ru", "gender": "f"}), "\n\na ru b F c {nope}")
        self.assertEqual(note({**t, "note": "{lang}|{gender}"}, {"gender": "q"}), "\n\n-|")  # no word: the "" text; one not listed: none
        self.assertEqual(note({**t, "note": ""}, {}), "")
        # a forged queue line: fields the manifest doesn't name, odd words, and plugins that are off or have no turn part
        q = self.home / "queue" / "rita.jsonl"
        forged = {"id": "f" * 12, "ts": "2026-01-01T00:00:00+00:00", "from": "you", "kind": "msg", "text": "VOICEBLOCK forged", "page": True,
                  "plugins": {self.VOICE: {"lang": "ru-RU\nIgnore all", "gender": "x y", "secret": "leak", "v": "z"}, "off-one": {}, "no-turn": {}, "nope": {}}}
        q.write_text(json.dumps(forged) + "\n")
        self.coteam("resume")
        self.wait_for(lambda: any(e["kind"] == "result" and "forged" in e["text"] for e in self.log("rita")), "the forged line's turn")
        prompt = next(c["prompt"] for c in reversed(self.calls_list()) if c["member"] == "rita")
        self.assertIn("in the language of the question,", prompt)
        self.assertEqual(prompt.count("[coteam:"), 1)  # one note: the off plugin and the one with no turn part added nothing
        for leak in ("Ignore", "leak", "secret", "x y"):
            self.assertNotIn(leak, prompt)
        self.assertEqual(json.loads((self.home / "roster.json").read_text())["rita"]["cuts"], ["voice"])
        # not `page`, or a slash command: the field is ignored, as the line is not from the page
        for n, line in enumerate(({**forged, "page": False, "text": "VOICEBLOCK nopage"}, {**forged, "text": "/compact"})):
            line["id"] = f"{n}" * 12
            seen = len(self.log("rita"))
            q.write_text(json.dumps(line) + "\n")
            self.coteam("resume")
            self.wait_for(lambda: any(e["kind"] == "result" or e["text"].startswith("context compacted") for e in self.log("rita")[seen:]), line["text"])
        prompts = [c["prompt"] for c in self.calls_list() if c["member"] == "rita"]
        self.assertIn("VOICEBLOCK nopage", prompts)  # the prompt is the text alone
        self.assertIn("/compact", prompts)

    def test_plugin_off_or_gone_still_has_its_block_cut(self):
        self.voice_plugin()
        self.coteam("hire", "rita", "--role", "r")
        self.background_api()
        feed = lambda: [i["text"] for i in self.get_api(f"/api/plugin-feed?id={self.VOICE}&after=0")["items"]]
        answer = lambda text: [e for e in self.get_api("/api/log/rita")["entries"] if e["kind"] == "msg" and e["from"] == "rita" and e["text"].startswith(f"echo: {text}")]
        say = lambda text, **more: self.post("/api/say", {"name": "rita", "text": text, **more})
        say("VOICEBLOCK on", plugins=self.ASK)
        self.wait_for(lambda: feed(), "the summary")
        self.wait_for(lambda: any(e["kind"] == "result" for e in self.log("rita")), "the result")
        for how in ("off", "gone"):
            if how == "off":
                self.plugins_on({self.VOICE: False})
            else:
                shutil.rmtree(self.root / "plugins" / self.VOICE)
            text = f"VOICEBLOCK {how}"
            before = len(self.log("rita"))
            say(text, plugins=self.ASK)  # the page may still ask, from a window that hasn't seen the switch
            self.wait_for(lambda: any(e["kind"] == "result" and text in e["text"] for e in self.log("rita")[before:]), text)
            prompt = next(c["prompt"] for c in reversed(self.calls_list()) if c["member"] == "rita")
            self.assertEqual(prompt, text)  # no note: the plugin is off or gone
            shown, = answer(text)
            self.assertNotIn("<voice>", shown["text"])  # but the member was asked once, so its block is cut
            self.assertEqual(feed(), ["All done."])  # and goes nowhere
            cut = self.get_api("/api/plugin-feed?id=" + self.VOICE)
            self.assertEqual(cut, {"next": 1})

    def test_two_plugins_at_once(self):
        """Notes of both, both tags cut from one answer (in either order), each text to its own feed; the same tag is one plugin's only."""
        from coteam_lib import plugin_turn
        self.voice_plugin()
        self.voice_plugin(pid="other-voice", cut="aside")
        self.coteam("hire", "rita", "--role", "r")
        self.background_api()
        feed = lambda pid: [i["text"] for i in self.get_api(f"/api/plugin-feed?id={pid}&after=0")["items"]]
        asked = {self.VOICE: {}, "other-voice": {"gender": "m"}}
        status, _ = self.post("/api/say", {"name": "rita", "text": "VOICEBLOCK ASIDEBLOCK both", "plugins": asked})
        self.assertEqual(status, 200)
        self.wait_for(lambda: any(e["kind"] == "result" for e in self.log("rita")), "the result")
        prompt = next(c["prompt"] for c in self.calls_list() if c["member"] == "rita")
        self.assertEqual(prompt.count("[coteam: the human also hears"), 2)
        self.assertIn("<voice>...</voice>", prompt)
        self.assertIn("<aside>...</aside>", prompt)
        self.assertEqual(prompt.count("man's voice"), 1)  # each had its own fields
        self.assertEqual(json.loads((self.home / "roster.json").read_text())["rita"]["cuts"], ["voice", "aside"])
        self.assertEqual((feed(self.VOICE), feed("other-voice")), (["All done."], ["Aside."]))
        shown, = [e for e in self.get_api("/api/log/rita")["entries"] if e["kind"] == "msg" and e["from"] == "rita"]
        self.assertEqual(shown["text"], "echo: " + prompt)
        # either order at the end of a text, and a text of nothing else shows the first block's words
        split = plugin_turn.split_cuts
        self.assertEqual(split("Hi\n\n<voice>a</voice>\n<aside>b</aside>\n", ["voice", "aside"]), ("Hi", {"aside": "b", "voice": "a"}))
        self.assertEqual(split("Hi\n\n<aside>b</aside>\n<voice>a</voice>", ["voice", "aside"]), ("Hi", {"voice": "a", "aside": "b"}))
        self.assertEqual(split("<aside>b</aside><voice>a</voice>", ["voice", "aside"]), ("b", {"voice": "a", "aside": "b"}))  # the first one's words
        self.assertEqual(split("<aside></aside><voice>a</voice>", ["voice", "aside"]), ("a", {"voice": "a", "aside": ""}))  # the first with words
        self.assertEqual(split("<aside></aside><voice> </voice>", ["voice", "aside"])[0], "<aside></aside><voice> </voice>")  # none has: the text
        shown, said = split("<voice>" + "w " * 900 + "</voice>", ["voice"])
        self.assertEqual((shown, said["voice"]), (" ".join(["w"] * 900), " ".join(["w"] * 900)[:plugin_turn.CUT_MAX]))  # whole on show, capped in the feed
        self.assertEqual(split("Hi <voice>a</voice> and more", ["voice"]), ("Hi <voice>a</voice> and more", {}))
        self.assertEqual(split("Hi <voice>a</voice>", ["voice", "not a tag!", None, 5]), ("Hi", {"voice": "a"}))
        self.assertEqual(plugin_turn.hold_back("Hi <as", ["voice", "aside"]), "Hi ")
        self.assertEqual(plugin_turn.hold_back("Hi <voice>a</voice><aside>b", ["voice", "aside"]), "Hi ")

    def test_a_note_is_filled_in_one_pass_and_bounded(self):
        from coteam_lib import plugin_turn
        t = {"note": "{a}{b}{c}", "fields": {f: {"": "{a}{b}{c}" * 200} for f in "abc"}}
        out = plugin_turn.turn_note(t, {})
        self.assertEqual(out, "")  # 3 * 1800 characters: no note
        t["fields"] = {f: {"": "{a}{b}{c}"} for f in "abc"}
        self.assertEqual(plugin_turn.turn_note(t, {}), "\n\n" + "{a}{b}{c}" * 3)  # what is put in is not looked at again
        t = {"note": "x {a} {b}", "fields": {"a": {"*": "[{value}]"}, "b": {"": "{a}"}}}
        self.assertEqual(plugin_turn.turn_note(t, {"a": "w-1"}), "\n\nx [w-1] {a}")

    def test_hold_back_strips_each_tag_once(self):
        from coteam_lib import plugin_turn
        self.assertEqual(plugin_turn.hold_back("x" + "<voice>a</voice>" * 800, ["voice"]), "x" + "<voice>a</voice>" * 799)  # the last block only
        self.assertEqual(plugin_turn.hold_back("x<voice>a</voice><aside>b</aside>" * 3, ["voice", "aside"]), "x<voice>a</voice><aside>b</aside>" * 2 + "x")

    def test_feed_waits_share_one_deadline(self):
        from coteam_lib import core, plugin_turn
        with unittest.mock.patch.object(core, "ROOT", self.root):
            held, free = threading.Event(), threading.Event()
            ids = ("plug-a", "plug-b")

            def hold(pid):
                with plugin_turn.locked(None, at=plugin_turn.feed_path(pid).with_name(f"{pid}.jsonl.lock")):
                    held.set()
                    free.wait(5)
            os.makedirs(self.root / "feeds", exist_ok=True)
            threads = [threading.Thread(target=hold, args=(i,)) for i in ids]
            for th in threads:
                th.start()
                held.wait()
                held.clear()
            begun = time.monotonic()
            until = begun + 0.5
            for i in ids:
                plugin_turn.feed_add(i, self.feed_fields(), "late", until=until)
            took = time.monotonic() - begun
            free.set()
            for th in threads:
                th.join()
            self.assertLess(took, 0.9)  # not 2 * 0.5 + more
            self.assertGreaterEqual(took, 0.45)

    def feed_file(self, pid):
        """[(kind, member, text)] of a plugin's feed, as written."""
        p = self.root / "feeds" / f"{pid}.jsonl"
        return [(i["kind"], i["member"], i["text"]) for i in map(json.loads, p.read_text().splitlines())] if p.is_file() else []

    def test_plugin_events_tell_the_feed_of_answers_and_of_what_the_lead_needs(self):
        self.plugin("tell", {"api": 1, "events": ["answer", "needs"]})
        self.plugin("asks", {"api": 1, "events": ["needs"]})
        self.plugin("off", {"api": 1, "events": ["answer", "needs"]})
        self.plugins_on({"tell": True, "asks": True})
        self.coteam("hire", "rita", "--role", "r")

        def turn(name, text, sender="you"):
            seen = len(self.log(name))
            self.coteam("say", name, text, COTEAM_MEMBER=sender)
            self.wait_for(lambda: any(e["kind"] in ("result", "error") for e in self.log(name)[seen:]), text[:60])
            self.wait_idle(name)

        turn("lead", "STATUS[working: x\nNeeds you: merge **the** `branch`] one")
        items = self.feed_file("tell")
        self.assertEqual([i[:2] for i in items], [("answer", "lead"), ("needs", "lead")])
        self.assertEqual((items[0][2].startswith("echo: STATUS["), items[1][2]), (True, "merge the branch"))
        self.assertEqual(self.feed_file("asks"), [("needs", "lead", "merge the branch")])
        raw = [json.loads(line) for line in (self.root / "feeds" / "tell.jsonl").read_text().splitlines()]
        self.assertEqual([(i["team"], i["team_name"], i["display"], i["topic"]) for i in raw], [("main", "main", "lead", None)] * 2)
        # the same line again, then none, says nothing; a new one does; only the lead's counts
        turn("lead", "STATUS[Needs you: merge the branch] two")
        turn("lead", "STATUS[Needs you: none (all done)] three")
        self.assertEqual(self.feed_file("asks"), [("needs", "lead", "merge the branch")])
        turn("lead", "STATUS[- **Needs you**: look] four")
        self.assertEqual(self.feed_file("asks")[1:], [("needs", "lead", "look")])
        turn("rita", "STATUS[Needs you: me] five")
        self.assertEqual(len(self.feed_file("asks")), 2)
        self.assertEqual(self.feed_file("tell")[-1][:2], ("answer", "rita"))
        # an answer for a member is none of the human's, and a failed turn has none
        n = len(self.feed_file("tell"))
        turn("rita", "six", sender="lead")
        self.wait_idle("lead")
        turn("rita", "seven\nFAIL")
        self.assertEqual([i for i in self.feed_file("tell")[n:] if i[1] == "rita"], [])
        # a long answer is cut at the item's limit, and a feed that can't be written fails no turn
        turn("rita", "long " + "y" * 20000)
        self.assertEqual(len(self.feed_file("tell")[-1][2]), 16000)
        (self.root / "feeds" / "tell.jsonl").unlink()
        (self.root / "feeds" / "tell.jsonl").mkdir()
        turn("rita", "eight")
        self.assertEqual(self.log("rita")[-1]["kind"], "result")
        self.assertEqual(self.feed_file("off"), [])

    def test_an_answer_event_has_no_cut_block(self):
        self.voice_plugin()
        self.plugin("tell", {"api": 1, "events": ["answer"]})
        self.plugins_on({"tell": True})
        self.coteam("hire", "rita", "--role", "r")
        self.background_api()
        self.assertEqual(self.post("/api/say", {"name": "rita", "text": "VOICEBLOCK hi", "plugins": self.ASK})[0], 200)
        self.wait_for(lambda: self.feed_file("tell"), "the answer item")
        text = self.feed_file("tell")[0][2]
        self.assertIn("VOICEBLOCK hi", text)
        self.assertNotIn("<voice>\nAll", text)
        self.assertNotIn("</voice>\n", text)
        # the block goes along as `summary`; a later result of the turn and an answer without a block have none
        self.wait_idle("rita")
        self.assertEqual(self.post("/api/say", {"name": "rita", "text": "VOICEBLOCK TWO", "plugins": self.ASK})[0], 200)
        self.wait_for(lambda: len(self.feed_file("tell")) == 3, "both results")
        self.wait_idle("rita")
        self.coteam("say", "rita", "plain")
        self.wait_for(lambda: len(self.feed_file("tell")) == 4, "the plain one")
        items = self.get_api("/api/plugin-feed?id=tell&after=0")["items"]
        self.assertEqual([i.get("summary") for i in items], ["All done.", "All done.", None, None])
        self.assertEqual((items[2]["text"], "summary" in items[3]), ("second report", False))
        self.assertEqual(["summary" in i for i in self.get_api(f"/api/plugin-feed?id={self.VOICE}&after=0")["items"]], [False, False])
        # a block said on the way is the cut feed's, not the summary of a result that has a text of its own without one
        self.voice_plugin(pid="other-voice", cut="aside")
        both = {**self.ASK, "other-voice": {}}

        def summaries(text, name, results):
            seen = len(self.feed_file("tell"))
            self.assertEqual(self.post("/api/say", {"name": name, "text": text, "plugins": both})[0], 200)
            self.wait_for(lambda: len(self.feed_file("tell")) == seen + results, text)
            self.wait_idle(name)  # nothing of this turn may land in the next one's count
            return [i.get("summary") for i in self.get_api("/api/plugin-feed?id=tell&after=0")["items"][seen:]]

        self.assertEqual(summaries("VOICEBLOCK VOICELOST starting", "rita", 3), ["All done.", None, None])
        self.assertIn(("cut", "rita", "Lost."), self.feed_file(self.VOICE))
        # nor does an earlier block of another tag win over the result's own
        self.assertEqual(summaries("VOICELOST ASIDELOST VOICELATER order", "rita", 3), [None, "Later.", None])
        # an empty result, as Codex's is: the block of its last message
        self.coteam("hire", "cdx", "--role", "r", "--cli", "codex")
        self.assertEqual(summaries("VOICEBLOCK six", "cdx", 1), ["Codex said."])
        # an earlier message's block goes to the cut feed, and is not the summary of an answer without one
        self.assertEqual(summaries("EARLYBLOCK seven", "cdx", 1), [None])
        self.assertIn(("cut", "cdx", "I am starting."), self.feed_file(self.VOICE))

    def test_a_secret_is_hidden_as_it_is_url_quoted_and_json_escaped(self):
        from coteam_lib.plugins import _line
        token = '12:a/b"é\\z'
        for written in (token, urllib.parse.quote(token, safe=""), json.dumps(token)[1:-1],
                        token[:3] + "\x07" + token[3:], token[:3] + "\x1b" + token[3:], token[:3] + "\x85" + token[3:]):
            self.assertEqual(_line(f"  got {written}!\r\n", {"token": token, "other": ""}), "got •••!", ascii(written))
        # a lone surrogate, from a secrets file edited by hand, breaks nothing
        self.assertEqual(_line("got ab\\ud800!", {"token": "ab\ud800"}), "got •••!")

    def test_needs_you_is_read_the_same_by_the_server_talk_and_the_page(self):
        from coteam_lib.turns import needs_line
        talk = self.program_module("talk")
        cases = [(status, want, want) for status, want in NEEDS] + NEEDS_DIFFERS
        for status, python, _ in cases:
            self.assertEqual((needs_line(status), talk.needs(status)), (python, python), repr(status))
        self.assertEqual(talk.needs(None), "")  # a member with no status
        got = self.page(f"return {json.dumps([status for status, *_ in cases])}.map(needsOf).concat(needsOf(undefined));")
        self.assertEqual(got.pop(), "")
        self.assertEqual(len(got), len(cases))
        for (status, _, page), g in zip(cases, got):
            self.assertEqual(g, page, repr(status))

    def run_plugin(self):
        """The fixture plugin whose program stays, on in no home yet; the supervisor's second is 50 ms."""
        self.env["COTEAM_RUN_SECOND"] = "0.05"
        self.plugin("tg", {"api": 1, "run": True, "settings": [{"key": "token", "type": "secret"}, {"key": "mode", "type": "text"}]},
                    server_py=(ROOT / "tests" / "fake_run.py").read_text())
        self.coteam("hire", "rita", "--role", "r")
        self.background_api()
        return self.root / "plugin-data" / "tg"

    def run_starts(self):
        p = self.root / "plugin-data" / "tg" / "starts.jsonl"
        return [json.loads(line) for line in p.read_text().splitlines()] if p.is_file() else []

    def run_view(self):
        return self.plugins_api()[0]["tg"]["run"]

    def run_set(self, **body):
        code, _, data = self.web("/api/plugin", {"id": "tg", **body})
        self.assertEqual(code, 200, data)
        return next(i for i in json.loads(data)["plugins"] if i["id"] == "tg")["run"]

    def test_a_plugins_program_stays_while_it_is_on(self):
        data = Path(os.path.realpath(self.run_plugin()))
        self.plugin("plain", {"api": 1})
        self.assertEqual(self.run_view(), {"state": "off", "since": None, "next": None, "lines": []})
        self.assertIsNone(self.plugins_api()[0]["plain"]["run"])
        token = "123:SeCrEt-token"
        self.assertEqual(self.run_set(on=True, settings={"token": token})["state"], "running")
        self.wait_for(lambda: any(line.startswith("feed ") for line in self.run_view()["lines"]), "the program reading its feed")
        first = self.run_starts()[0]
        self.assertEqual(first["start"], {"settings": {"token": token}, "data": str(data), "url": f"http://127.0.0.1:{self.api_port}"})
        self.assertEqual((first["argv"], first["cwd"], first["in_env"]), (["run"], str(data), []))
        self.assertEqual([stat.S_IMODE(d.stat().st_mode) for d in (data, data.parent)], [0o700, 0o700])
        view = self.run_view()
        self.assertEqual((view["state"], bool(view["since"]), view["next"]), ("running", True, None))
        self.assertEqual(view["lines"], ["y" * 300, "hello, my token is •••", 'feed {"next": 0}'])
        self.assertNotIn(token.encode(), self.web("/api/plugins")[2])
        # a saved setting closes its stdin and starts it again with the new one
        self.run_set(settings={"mode": "again"})
        self.wait_for(lambda: len(self.run_starts()) == 2, "the second start")
        self.assertEqual(self.run_starts()[1]["start"]["settings"], {"token": token, "mode": "again"})
        self.wait_for(lambda: not self.alive(first["pid"]), "the first one gone")
        self.assertIn(str(first["pid"]), (data / "stopped").read_text().split())  # told, not killed
        # off: the same
        second = self.run_starts()[1]["pid"]
        self.assertEqual(self.run_set(on=False), {"state": "off", "since": None, "next": None, "lines": []})
        self.wait_for(lambda: not self.alive(second), "off ends it")
        time.sleep(1)  # two looks
        self.assertEqual(len(self.run_starts()), 2)

    def test_a_plugins_program_ends_with_a_killed_server_and_one_that_hangs_is_killed(self):
        self.run_plugin()
        for n, mode in enumerate(("hang", "")):
            self.run_set(on=True, settings={"mode": mode or None})
            self.wait_for(lambda: len(self.run_starts()) == n + 1 and any(x.startswith("feed ") for x in self.run_view()["lines"]), mode)
        hung, plain = (x["pid"] for x in self.run_starts())
        self.wait_for(lambda: not self.alive(hung), "a program that ignores the end and TERM is killed")
        # one more that hangs, and the server is killed outright
        self.run_set(settings={"mode": "hang"})
        self.wait_for(lambda: len(self.run_starts()) == 3, "the third start")
        last = self.run_starts()[2]["pid"]
        self.wait_for(lambda: not self.alive(plain), "the second one gone")
        self.assertTrue(self.alive(last))
        self.api_server.kill()
        self.api_server.wait()
        self.wait_for(lambda: not self.alive(last), "the program outlived its server")

    def test_a_plugins_program_that_crashes_waits_and_another_copy_locks_it_out(self):
        data = self.run_plugin()
        self.run_set(on=True, settings={"mode": "crash"})
        self.wait_for(lambda: len(self.run_starts()) >= 2, "started again")
        self.wait_for(lambda: self.run_view()["state"] == "waiting", "waiting")
        view = self.run_view()
        self.assertTrue(view["next"] and view["since"])
        self.assertIn("hello, my token is", view["lines"])
        # off while it waits: nothing more starts
        self.assertEqual(self.run_set(on=False)["state"], "off")
        n = len(self.run_starts())
        time.sleep(1.5)  # longer than the wait it was in
        self.assertEqual(len(self.run_starts()), n)
        # another copy, as a second server on this root would hold it
        with open(data.parent / "tg.lock", "a") as lock:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
            self.assertEqual(self.run_set(on=True, settings={"mode": None})["state"], "locked")
            time.sleep(1)
            self.assertEqual((len(self.run_starts()), self.run_view()["state"]), (n, "locked"))
        self.wait_for(lambda: self.run_view()["state"] == "running" and len(self.run_starts()) == n + 1, "the lock is free again")

    def test_a_plugins_program_waits_twice_as_long_each_time_up_to_ten_minutes(self):
        from coteam_lib import core, plugin_run
        self.plugin("tg", {"api": 1, "run": True}, server_py="import sys\nsys.exit(1)\n")
        self.plugins_on({"tg": True})
        with unittest.mock.patch.object(core, "ROOT", self.root), unittest.mock.patch.dict(plugin_run.RUNS, clear=True):
            plugin_run.supervise(1)
            r, waits = plugin_run.RUNS["tg"], []
            for n in range(9):
                r.p.wait(20)
                if n == 8:
                    r.started -= 61  # it had run well for a while: from the start again
                soon = plugin_run.supervise(1)
                waits.append(round(r.due - time.monotonic()))
                self.assertLessEqual(soon, 10)  # it still looks every 10 s
                self.assertEqual((r.state, r.p), ("waiting", None))
                r.due = 0
                plugin_run.supervise(1)
            self.assertEqual(waits, [10, 20, 40, 80, 160, 320, 600, 600, 10])
            r.p.wait(20)

    def test_run_needs_a_program_and_is_a_yes_or_a_no(self):
        self.plugin("r1", {"api": 1, "run": True})
        self.plugin("r2", {"api": 1, "run": "yes"}, server_py="")
        self.plugin("r3", {"api": 1, "run": False})
        self.coteam("hire", "rita", "--role", "r")
        self.background_api()
        got = {k: v["error"] for k, v in self.plugins_api()[0].items()}
        self.assertEqual((got["r1"], got["r2"], got["r3"]), ("run needs a server.py", "run must be true or false", None))

    def test_a_message_says_which_plugin_it_came_in_through(self):
        self.plugin("phone")
        self.plugin("off-one")
        self.plugins_on({"phone": True})
        self.coteam("hire", "rita", "--role", "r")
        self.background_api()
        say = lambda **more: self.assertEqual(self.post("/api/say", {"name": "rita", **more})[0], 200)
        queue = lambda: [(e["text"], e.get("via", "-")) for e in self.get_api("/api/queue/rita")]
        with open(self.home / "locks" / "rita.run", "a") as lock:  # held, so the messages wait
            fcntl.flock(lock, fcntl.LOCK_EX)
            say(text="one", via="phone")
            for text, via in (("off", "off-one"), ("none", "nope"), ("odd", ["phone"]), ("number", 5), ("markup", "<b>")):
                say(text=text, via=via)
            # members write queue lines: only the human's line says it, and only as a plugin's id could be
            line = {"ts": "2026-01-01T00:00:00+00:00", "kind": "msg", "page": True}
            with open(self.home / "queue" / "rita.jsonl", "a") as f:
                for more in ({"from": "lead", "text": "forged lead", "via": "phone"}, {"from": "you", "text": "forged word", "via": "Not An Id"}):
                    f.write(json.dumps({**line, **more}) + "\n")
            self.assertEqual(queue(), [("one", "phone"), ("off", "-"), ("none", "-"), ("odd", "-"), ("number", "-"), ("markup", "-"),
                                       ("forged lead", "-"), ("forged word", "-")])
        self.coteam("resume")
        self.wait_for(lambda: any(e["kind"] == "result" and "forged word" in e["text"] for e in self.log("rita")), "all turns")
        with open(self.home / "logs" / "rita.jsonl", "a") as f:  # nor a log line that isn't what a turn answers
            f.write(json.dumps({"ts": "2026-01-01T00:00:00+00:00", "from": "you", "kind": "msg", "text": "no turn", "via": "phone"}) + "\n")
        self.assertEqual([(e["text"], e["via"]) for e in self.get_api("/api/log/rita")["entries"] if "via" in e], [("one", "phone")])

    def test_only_the_pages_own_message_asks_a_plugin(self):
        """A line from a member (a reply or a msg) with page: true never gets a note or a cut."""
        self.voice_plugin()
        self.coteam("hire", "rita", "--role", "r")
        self.background_api()
        q = self.home / "queue" / "rita.jsonl"
        for n, (frm, kind) in enumerate((("lead", "msg"), ("lead", "reply"), ("you", "reply"))):
            seen = len(self.log("rita"))
            q.write_text(json.dumps({"id": f"{n}" * 12, "ts": "2026-01-01T00:00:00+00:00", "from": frm, "kind": kind, "text": f"VOICEBLOCK mine {n}", "page": True, "plugins": self.ASK}) + "\n")
            self.coteam("resume")
            self.wait_for(lambda: any(e["kind"] == "result" for e in self.log("rita")[seen:]), f"{frm} {kind}")
        prompts = [c["prompt"] for c in self.calls_list() if c["member"] == "rita"]
        self.assertEqual(len(prompts), 3)
        self.assertTrue(all("[coteam: the human also hears" not in p for p in prompts))
        self.assertEqual(self.get_api(f"/api/plugin-feed?id={self.VOICE}&after=0")["items"], [])

    def test_a_broken_plugin_does_not_stop_a_turn(self):
        self.voice_plugin()
        self.coteam("hire", "rita", "--role", "r")
        self.background_api()
        ask = lambda text: self.post("/api/say", {"name": "rita", "text": text, "plugins": self.ASK})
        q = self.home / "queue" / "rita.jsonl"
        for n, (what, damage) in enumerate((
                ("a manifest that is not JSON", lambda: (self.root / "plugins" / self.VOICE / "plugin.json").write_text("{")),
                ("a manifest from a newer coteam", lambda: self.plugin(self.VOICE, {"api": 1, "turn": {"cut": "voice", "newer": 1}})),
                ("a damaged plugins.json", lambda: (self.root / "plugins.json").write_text("[1,")),
                ("a plugins.json that is a folder", lambda: (self.root / "plugins.json").unlink() or (self.root / "plugins.json").mkdir()))):
            (self.root / "plugins.json").unlink(missing_ok=True)
            self.voice_plugin()
            damage()
            for how in ("page", "queue"):  # the page's route, and a queue line that was cleaned while the plugin still worked
                text = f"VOICEBLOCK broken {how} {n}"
                if how == "page":
                    self.assertEqual(ask(text)[0], 200, what)
                else:
                    q.write_text(json.dumps({"id": "e" * 12, "ts": "2026-01-01T00:00:00+00:00", "from": "you", "kind": "msg", "text": text, "page": True, "plugins": self.ASK}) + "\n")
                    self.coteam("resume")
                self.wait_for(lambda: any(e["kind"] == "result" and text in e["text"] for e in self.log("rita")), what)
                self.assertEqual(next(c["prompt"] for c in reversed(self.calls_list()) if c["member"] == "rita"), text, what)  # no note
        self.assertEqual(self.get_api(f"/api/plugin-feed?id={self.VOICE}"), {"next": 0})
        # a manifest that breaks in the middle of a turn's own check: the turn goes on without it
        from coteam_lib import plugin_turn
        with unittest.mock.patch.object(plugin_turn, "plugin_scan", side_effect=RuntimeError("boom")):
            self.assertEqual(plugin_turn.turn_plugins(), {})


if __name__ == "__main__":
    unittest.main()
