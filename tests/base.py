"""What the tests share: the environment, the fakes' paths, and CoteamTest, the base class with a scratch home and its helpers."""
# Before you change this, read docs/dev/tests.md.
import base64
import contextlib
import http.client
import json
import os
import re
import shlex
import shutil
import errno
import fcntl
import io
import importlib.util
import itertools
import select
import signal
import socket
import ssl
import stat
import subprocess
import sys
import types
import tempfile
import threading
import time
import unittest
import unittest.mock
import http.server
import urllib.error
import urllib.parse
import urllib.request
from datetime import datetime, timezone
from importlib.machinery import SourceFileLoader
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
COTEAM = ROOT / "coteam"
# Hermetic git: the developer's own config (global hooks, git-lfs, signing) cost ~0.2 s per test commit and checkout.
os.environ.update(GIT_CONFIG_GLOBAL=os.devnull, GIT_CONFIG_NOSYSTEM="1", GIT_AUTHOR_NAME="t", GIT_AUTHOR_EMAIL="t@t",
                  GIT_COMMITTER_NAME="t", GIT_COMMITTER_EMAIL="t@t")
# Config passed in the environment (git -c) beats the files above, and a git hook's variables point git at the real repo.
GIT_VARS = ("GIT_CONFIG", "GIT_CONFIG_COUNT", "GIT_CONFIG_PARAMETERS", "GIT_DIR", "GIT_WORK_TREE", "GIT_INDEX_FILE",
            "GIT_OBJECT_DIRECTORY", "GIT_ALTERNATE_OBJECT_DIRECTORIES", "GIT_COMMON_DIR", "GIT_NAMESPACE")
for var in [v for v in os.environ if v in GIT_VARS or v.startswith(("GIT_CONFIG_KEY_", "GIT_CONFIG_VALUE_"))]:
    del os.environ[var]
PAGE = ("index.html", "app.css", "app.js", "rail.js", "chat.js", "members.js", "settings.js")  # the page's files, in load order


def as_main(url, body=None):
    """The page always names the team; tests that don't are about team main."""
    if body is None:
        return url if "team=" in url else url + ("&" if "?" in url else "?") + "team=main", None
    return url, {"team": "main", **body} if isinstance(body, dict) else body


def load_coteam(name):
    """The coteam script as a module (it has no .py, so no plain import); load_module() is gone in Python 3.15."""
    loader = SourceFileLoader(name, str(COTEAM))
    mod = importlib.util.module_from_spec(importlib.util.spec_from_loader(name, loader))
    sys.modules[name] = mod  # as load_module() did
    loader.exec_module(mod)
    return mod


def line_of(page, start):  # one line of the page's script, for node tests
    i = page.index(start)
    return page[i:page.index("\n", i) + 1]


def page_text():
    return "\n".join((ROOT / f).read_text() for f in PAGE)


def page_model_names(src):  # app.js: modelName, modelEntry, modelLabel, unsetModel, shownModel, modelChoices, modelOptions, effortChoices
    return src[src.index("// Model names come from"):src.index("const badge = ")]


def chat_log_js(src):
    # chat.js under node: a small fake DOM, the api of a server with a log, and the chat code itself (shared by the page tests of the log)
    return r"""
class N {
  constructor(tag, props) { this.tag = tag; this.props = props || {}; this.kids = []; this.parent = null; this.cls = this.props.class || ""; this.scrollTop = 0; }
  get children() { return this.kids.filter(k => typeof k !== "string"); }
  get childNodes() { return [...this.kids]; } get firstChild() { return this.kids[0]; } get lastElementChild() { return this.children.at(-1) || null; }
  get textContent() { return this.kids.map(k => typeof k === "string" ? k : k.textContent).join(""); }
  set textContent(v) { this.kids = [v]; }
  get parentNode() { return this.parent; }
  contains(n) { while (n && n !== this) n = n.parent; return n === this; }
  get isConnected() { let n = this; while (n.parent) n = n.parent; return n === log; }
  get offsetTop() { return boxes().indexOf(this) * 50; }
  get nextElementSibling() { const c = this.parent.children; return c[c.indexOf(this) + 1] || null; }
  get previousElementSibling() { const c = this.parent.children; return c[c.indexOf(this) - 1] || null; }
  querySelectorAll() { return []; }  // no ```choice blocks here
  get classList() { return { contains: c => this.cls.split(" ").includes(c), add: c => { this.cls += " " + c; }, toggle: () => false, remove: () => {} }; }
  take(ns, to = this) { for (const n of ns) if (typeof n !== "string") { n.parent?.kids.splice(n.parent.kids.indexOf(n), 1); n.parent = to; } return ns; }
  before(...ns) { const p = this.parent; this.take(ns, p); p.kids.splice(p.kids.indexOf(this), 0, ...ns); }
  append(...ns) { this.kids.push(...this.take(ns)); } prepend(...ns) { this.kids.unshift(...this.take(ns)); }
  after(...ns) { const p = this.parent; this.take(ns, p); p.kids.splice(p.kids.indexOf(this) + 1, 0, ...ns); }
  replaceWith(...ns) { const p = this.parent; this.take(ns, p); p.kids.splice(p.kids.indexOf(this), 1, ...ns); this.parent = null; }
  remove() { this.parent.kids.splice(this.parent.kids.indexOf(this), 1); this.parent = null; }
  replaceChildren(...ns) { for (const k of this.kids) if (typeof k !== "string") k.parent = null; this.kids = []; this.append(...ns); }
  toggleAttribute(a, on) { this[a] = on; } removeAttribute(a) { delete this[a]; }
  querySelector(sel) {
    const c = sel.replace(":scope > ", "").slice(1), has = n => n.cls.split(" ").includes(c);
    if (sel.startsWith(":scope")) return this.children.find(has) || null;
    const dfs = n => { for (const k of n.children) { if (has(k)) return k; const f = dfs(k); if (f) return f; } return null; };
    return dfs(this);
  }
  getBoundingClientRect() {  // 50 px per box in the log; a display: contents wrapper is no box
    return { top: boxes().indexOf(this) * 50 - log.scrollTop };
  }
}
const log = new N("div"); log.hidden = true; log.offsetTop = 0; log.offsetHeight = 0;
const boxes = () => { const out = []; const walk = n => n.children.forEach(k => k.props.style === "display: contents" ? walk(k) : out.push(k)); walk(log); return out; };
const h = (tag, props, ...kids) => { const n = new N(tag, props); n.append(...kids.flat(Infinity).filter(k => k != null && k !== false && k !== "")); return n; };
const el = (tag, cls, text) => h(tag, { class: cls }, text);
let draftBox = null; const drawDraft = () => {}, els = {}, $ = id => id === "log" ? log : els[id] ||= Object.assign(new N("div"), { dataset: {}, setAttribute() {}, focus() {}, reset() {} }), guard = f => f, document = { querySelector: () => null, hidden: false }, drawLimits = () => {};
$("conv-head").append($("inspbtn")); const docked = () => false;  // drawPanel moves the header's buttons
let lastTop = 0, pinned = true, lastIn = null, memAt = 0, memSeq = 0, thumbWait = [], next = 0, pinGone = "", calls = 0, loadingLog = false, current = "lead", team = "t", view = "team", tab = "chat", unseen = false;
log.clientHeight = 500; Object.defineProperty(log, "scrollHeight", { get: () => Math.max(500, boxes().length * 50) });
log.getBoundingClientRect = () => ({ top: 0 }); Object.defineProperty(log, "offsetParent", { get: () => (els["tab-chat"] ? !els["tab-chat"].hidden : tab === "chat") ? log : null });  // once drawPanel ran, only the DOM says
const pin = v => { pinned = v; }, toBottom = () => { log.scrollTop = log.scrollHeight - 500; pinned = true; }, loadQueue = () => {}, loadPins = () => {}, showThumbs = () => {}, attached = s => [s, []], brief = s => s, attachment = s => s, drawPins = () => {}, drawInsp = () => {}, closePins = () => {}, drawJump = () => {}, poll = () => () => {};
const uiZoom = () => 1, quoteParts = s => [s], md = s => s, nameOf = s => s, whoNames = {}, whoOf = s => whoNames[s] || s, hueOf = () => 0, time = () => "T", pinKey = e => e.ts, markSeen = (t, n, ts) => { if ((seen[`${t}/${n}`] || "") < ts) seen[`${t}/${n}`] = ts; }, paintBlock = () => {}, paintCap = () => {};
let down = false, LOG = [], LOGS = {}, seen = {}, logKey = "t/lead", members = [{ name: "lead" }], wantMember = null, flash = "", over = null;
let pins = [];
const saved = new Map(), location = { hash: "" }, history = { replaceState() {} }, window = { scrollTo() {} };
const plugEmit = () => {}, plugFields = () => ({});  // no plugin here
let sayGate = {}, logGate; const sentBodies = [], inRunQ = send => send(), cfg = {}; let replyTo = null;
const noop = () => {}, quoted = (r, t) => t, showChips = noop, setReply = who => { if (who || replyTo) plugLeave(); },  // as the real one begins
   disarm = noop, render = noop, setTitle = noop, fit = noop, ASSISTANT = "assistant", teamOf = () => null, loadMembers = noop, loadCommands = noop, loadJournal = noop, fillSettings = noop, closePanels = noop, drawRail = noop;
let topic = "", naming = null, tpStore = {}; const TOPICS = "k", localStorage = { setItem() {}, getItem: () => null }, st = s => s, drawTopics = () => {}, urls = [];
const api = async (url, body) => {  // the server's slicing: after, or `limit` lines before `before`
  if (url === "/api/say") { sentBodies.push(body); return sayGate; }
  calls++; await logGate;
  if (down) throw new Error("down");
  urls.push(url);
  const q = new URLSearchParams(url.split("?")[1]), all = LOGS[url.split(/[/?]/)[3]] || LOG, LOG_ = q.has("topic") ? all.filter(e => e.topic === q.get("topic")) : all, after = +(q.get("after") || 0), limit = +(q.get("limit") || 0);
  const end = q.has("before") ? Math.min(+q.get("before"), LOG_.length) : LOG_.length, start = limit > 0 ? Math.max(0, end - limit) : after;
  return { entries: LOG_.slice(start, end), next: LOG_.length, start };
};
""" + src[src.index("function select(name)"):src.index("// Thumbnails under replies")] + src[src.index("function stash()"):src.index("// The button under the log")] + src[src.index("function route()"):src.index('window.addEventListener("hashchange", route)')] + src[src.index("// The team page shows one of these"):src.index("// ----------", src.index("function switchTeam"))] + src[src.index("function settleChoices"):src.index("// Consecutive tool entries")] + src[src.index("function foldTool"):src.index("// Pins: kept on the server")] + src[src.index("async function entryOf"):src.index("function openSearch")] + src[src.index("function saveTopic"):src.index("function startNaming")] + src[src.index("let queueOpen"):src.index("async function loadQueue")] + "\n"


class CoteamTest(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        self.root = self.tmp / "team"  # COTEAM_HOME
        self.home = self.root / "teams" / "main"  # the team most tests use
        self.calls = self.tmp / "calls.jsonl"
        self.env = {**os.environ, "COTEAM_HOME": str(self.root), "FAKE_CALLS": str(self.calls),
                    "COTEAM_CLAUDE": str(ROOT / "tests" / "fake_claude.py"),
                    "COTEAM_CODEX": str(ROOT / "tests" / "fake_codex.py"),
                    "CLAUDE_CONFIG_DIR": str(self.tmp / "claude"), "CODEX_HOME": str(self.tmp / "codex"), "CLAUDE_CODE_TMPDIR": str(self.tmp / 'a "tmp"')}
        for var in ("COTEAM_MEMBER", "COTEAM_TEAM", "COTEAM_TOPIC", "CODEX_SANDBOX"):  # set when a member runs the tests
            self.env.pop(var, None)
        # in-process calls (and the drainers they start) get the fakes too, never an installed CLI; CI has none
        fakes = unittest.mock.patch.dict(os.environ, {k: self.env[k] for k in ("COTEAM_CLAUDE", "COTEAM_CODEX")})
        fakes.start()
        self.addCleanup(fakes.stop)
        self.repo = self.tmp / "repo"
        for cmd in (["init", "-q", str(self.repo)], ["-C", str(self.repo), "commit", "-q", "--allow-empty", "-m", "init"]):
            subprocess.run(["git", *cmd], check=True)
        if self._testMethodName != "test_no_teams":
            self.coteam("new-team", "main")

    def coteam(self, *args, ok=True, **env):
        res = subprocess.run([sys.executable, str(COTEAM), *args], env={**self.env, **env}, capture_output=True, text=True)
        if ok:
            self.assertEqual(res.returncode, 0, res.stderr)
        else:
            self.assertNotEqual(res.returncode, 0, res.stdout)
        return res

    def page(self, js):
        """What js returns, run in the whole page under node (tests/page.js): its own functions and state, by name."""
        if not shutil.which("node"):
            self.skipTest("node not installed")
        res = subprocess.run(["node", str(ROOT / "tests" / "page.js")], input=js, capture_output=True, encoding="utf-8", timeout=60)
        self.assertEqual(res.returncode, 0, res.stderr)
        return json.loads(res.stdout)

    def calls_list(self):
        return [json.loads(line) for line in self.calls.read_text().splitlines()] if self.calls.exists() else []

    def log(self, name):
        return [json.loads(line) for line in (self.home / "logs" / f"{name}.jsonl").read_text().splitlines()]

    def wait_for(self, cond, what):
        deadline = time.monotonic() + 20  # only a failing test waits this long
        while time.monotonic() < deadline:
            if cond():
                return
            time.sleep(0.02)
        self.fail(f"timed out waiting for {what}")

    def wait_idle(self, name, home=None):
        """A reply or output shows up before the drainer ends. Waits until no drainer of the member (or its CLI) is left:
        each has logs/<name>.stderr as its stderr from the moment it is kicked, so a late starter counts too, and so does
        one that let go of the run lock and is about to look at the queue again."""
        # shortcut: needs lsof (macOS and most Linux have it); another way is needed for a system without it
        if not shutil.which("lsof"):
            raise unittest.SkipTest("needs lsof")
        err = (home or self.home) / "logs" / f"{name}.stderr"
        self.assertTrue(err.exists(), f"{name} was never kicked")

        def gone():
            r = subprocess.run(["lsof", "-w", "-t", "--", str(err)], capture_output=True, text=True)
            return r.returncode == 1 and not r.stdout and not r.stderr  # "no process has it", not a failed lsof
        self.wait_for(gone, f"{name} to go idle")

    def slow_turn(self, home, member="lead", text="SLOW", team="main"):
        """Starts a long fake turn; returns its (drain pid, CLI pid)."""
        self.coteam("--team", team, "say", member, text)
        run = self.root / "teams" / f".run-{team}"  # pid files live outside the (member-writable) team folder
        pidfile, drainfile = run / f"{member}.pid", run / f"{member}.drain"
        self.wait_for(lambda: pidfile.exists() and pidfile.read_text() and drainfile.exists(), f"{member}'s turn")
        return int(drainfile.read_text()), int(pidfile.read_text().split()[0])

    VOICE = "voice-test"  # not "spoken-summaries": the repo ships that one (a shipped plugin wins over a test manifest of the same id)
    ASK = {VOICE: {}}  # what the page sends to ask for a summary

    def plugins_on(self, ons):
        """plugins.json as the human's Settings would write it: {id: bool}, the others as they are."""
        p = self.root / "plugins.json"
        cur = json.loads(p.read_text()) if p.exists() else {}
        cur.update({k: {"on": v} for k, v in ons.items()})
        p.write_text(json.dumps(cur))

    def voice_plugin(self, pid=VOICE, cut="voice", on=True):
        """A plugin whose turn part is the spoken summary's real note, with the block in <cut>, switched on."""
        woman = " It is spoken in a woman's voice: where the language marks the speaker's gender, use feminine forms for yourself in the summary (not in the answer)."
        self.plugin(pid, {"api": 1, "name": "Spoken summaries", "turn": {
            "note": f"[coteam: the human also hears a spoken summary of this answer. Write the answer as usual, then end it with <{cut}>...</{cut}>: "
                    "1-3 short sentences in plain words, in {lang}, with no code, paths, ids, numbers, lists or markdown.{gender}]",
            "fields": {"lang": {"": "the language of the question", "*": "the language with the tag {value}, even if the question or the answer is in another language"},
                       "gender": {"f": woman, "m": woman.replace("woman", "man").replace("feminine", "masculine")}}, "cut": cut}})
        self.plugins_on({pid: on})

    def plugin(self, pid, manifest=None, **files):
        """A plugin in the scratch home's plugins folder: plugin.json (a dict, or text as given) and the other files (page_mjs=...)."""
        d = self.root / "plugins" / pid
        d.mkdir(parents=True, exist_ok=True)
        m = {"api": 1} if manifest is None else manifest
        (d / "plugin.json").write_text(m if isinstance(m, str) else json.dumps(m))
        for name, text in files.items():
            (d / name.replace("_", ".")).write_text(text)
        return d

    def web(self, path, body=None, headers=None):
        """(status, headers, body bytes) from the test server; a dict body is a JSON POST."""
        req = urllib.request.Request(f"http://127.0.0.1:{self.api_port}{path}", None if body is None else json.dumps(body).encode(),
                                     {"Content-Type": "application/json", **(headers or {})})
        try:
            with urllib.request.urlopen(req) as r:
                return r.status, r.headers, r.read()
        except urllib.error.HTTPError as e:
            return e.code, e.headers, e.read()

    def plugins_api(self):
        status, _, body = self.web("/api/plugins")
        self.assertEqual(status, 200)
        data = json.loads(body)
        return {p["id"]: p for p in data["plugins"]}, data["error"]

    def call(self, name, args=None, plugin="prog"):
        code, headers, body = self.web("/api/plugin-call", {"id": plugin, "call": name, "args": args})
        return code, headers["Content-Type"], body

    def program(self, pid, source, calls, settings, **given):
        """The repo's program in a scratch plugin (the real manifests come with steps 6 and 7), switched on, with these settings."""
        d = self.plugin(pid, {"api": 1, "settings": [{"key": "python", "type": "file"}, {"key": "bin", "type": "program"}, {"key": "model", "type": "file"}],
                              "calls": calls})
        shutil.copy(ROOT / "plugins" / source / "server.py", d / "server.py")
        self.background_api()
        self.assertEqual(self.web("/api/plugin", {"id": pid, "on": True, "settings": settings})[0], 200)
        return d

    def program_module(self, source):
        """The program as a module, to reach its parts (it is a script: nothing runs on import)."""
        spec = importlib.util.spec_from_file_location("program_" + source.replace("-", "_"), ROOT / "plugins" / source / "server.py")
        mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mod)
        return mod

    def alive(self, pid):
        try:
            os.kill(pid, 0)
        except ProcessLookupError:
            return False
        return True

    def bg_turn(self, text="BGRUN", model=None):
        """A turn that answers, then keeps its process alive on a background command. Returns the gate file that ends it."""
        self.coteam("hire", "rita", "--role", "x", "--repo", str(self.repo), *(["--model", model] if model else []))
        gate = self.tmp / "gate"
        self.env["FAKE_GATE"] = str(gate)
        self.coteam("say", "rita", text, COTEAM_MEMBER="lead", FAKE_WRITE="made.txt")
        self.wait_for(lambda: self.rita_replies(), "the first reply")
        return gate

    def rita_replies(self):
        log = self.home / "logs" / "lead.jsonl"
        return [e["text"] for e in self.log("lead") if e["from"] == "rita" and e["kind"] == "reply"] if log.exists() else []

    def background_api(self):
        with socket.socket() as s:
            s.bind(("127.0.0.1", 0))
            port = s.getsockname()[1]
        server = subprocess.Popen([sys.executable, str(COTEAM), "ui", "--port", str(port)], env=self.env, stdout=subprocess.PIPE, text=True)
        self.addCleanup(server.kill)
        server.stdout.readline()
        self.api_port, self.api_server = port, server

        def member():
            with urllib.request.urlopen(f"http://127.0.0.1:{port}/api/members?team=main") as r:
                return next(m for m in json.loads(r.read()) if m["name"] == "rita")
        self.api_member = member
        return lambda: member()["background"]

    def post(self, url, body):
        url, body = as_main(url, body)
        req = urllib.request.Request(f"http://127.0.0.1:{self.api_port}{url}", json.dumps(body).encode(), {"Content-Type": "application/json"})
        try:
            with urllib.request.urlopen(req) as r:
                return r.status, json.loads(r.read())
        except urllib.error.HTTPError as e:
            return e.code, json.loads(e.read())

    def get_json(self, url):
        with urllib.request.urlopen(f"http://127.0.0.1:{self.api_port}{url}") as r:
            return json.loads(r.read())

    def live_in_process(self):
        mod = load_coteam("coteam_mod_live")
        mod.core.ROOT, mod.core.HOME = self.root, self.home
        mod.use_team("main")
        return mod, lambda: mod.live()["teams"][0]["members"][0]["turns"]

    def in_process(self):
        mod = load_coteam("coteam_mod_stop")
        mod.core.ROOT, mod.core.HOME = self.root, self.home
        mod.use_team("main")
        p = unittest.mock.patch.object(mod.core, "CLAUDE_DIR", Path(self.env["CLAUDE_CONFIG_DIR"]))  # read at the first import
        p.start()
        self.addCleanup(p.stop)
        return mod, sys.modules["coteam_lib.turns"]

    def new_topic(self, name="Deploy", member="lead"):
        status, out = self.post("/api/topic", {"member": member, "name": name})
        self.assertEqual(status, 200, out)
        return out["id"]

    def get_api(self, url):
        with urllib.request.urlopen(f"http://127.0.0.1:{self.api_port}{as_main(url)[0]}") as r:
            return json.loads(r.read())

    def lead_topics(self):
        return {t["id"]: t for t in next(m for m in self.get_api("/api/members") if m["name"] == "lead")["topics"]}


    def talk_note(self, order):
        """The note Talk's plugin adds to a turn it asks for: of an order passed to the assistant, or of a look."""
        turn = json.loads((ROOT / "plugins" / "talk" / "plugin.json").read_text())["turn"]
        return turn["note"].replace("{order}", turn["fields"]["order"]["unread"] if order else "")
