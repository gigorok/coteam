"""End-to-end check of coteam with a fake claude: python3 -m unittest discover tests"""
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
import select
import signal
import socket
import subprocess
import sys
import types
import tempfile
import threading
import time
import unittest
import unittest.mock
import urllib.error
import urllib.parse
import urllib.request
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


def has_locale(name):
    r = subprocess.run([sys.executable, "-c", "import locale, sys; locale.setlocale(locale.LC_ALL, sys.argv[1])", name], capture_output=True)
    return r.returncode == 0


def line_of(page, start):  # one line of the page's script, for node tests
    i = page.index(start)
    return page[i:page.index("\n", i) + 1]


def page_text():
    return "\n".join((ROOT / f).read_text() for f in PAGE)


# A browser's history for node: entries with their state, hashchange with oldURL; `location`, `history` and `window` for the page.
FAKE_HISTORY = """let stack = [{ url: "", state: null }], at = 0, listeners = [];
const fire = old => listeners.forEach(f => f({ oldURL: "http://x/" + old }));
const move = n => { const old = stack[at].url; at += n; fire(old); };
const goTo = (url, push) => { const old = stack[at].url; if (url === old && push) return; if (push) stack.splice(++at, stack.length); stack[at] = { url, state: null }; fire(old); };
const location = { get hash() { return stack[at].url; }, set hash(v) { goTo(v, true); }, replace: v => goTo(v, false) };
const history = { get state() { return stack[at].state; }, replaceState: (state, _, url) => { stack[at] = { url: url ?? stack[at].url, state }; }, go: move, back: () => move(-1) };
const window = { addEventListener: (type, f) => listeners.push(f), scrollTo() {} };
const urls = () => stack.slice(0, at + 1).map(e => e.url);
"""


def page_model_names(src):  # app.js: modelName, modelEntry, modelLabel, unsetModel, shownModel, modelChoices, modelOptions, effortChoices
    return src[src.index("// Model names come from"):src.index("const badge = ")]


class SyntaxTest(unittest.TestCase):
    def test_parses_on_the_oldest_python_here(self):
        # f-string rules changed in 3.12: code that parses there can be a SyntaxError on the 3.9 most Macs ship.
        old = next((p for p in ("/usr/bin/python3", "/usr/bin/python3.9") if os.path.exists(p)), None)
        if not old or old == sys.executable:
            self.skipTest("no other python3 to parse with")
        for f in (COTEAM, *sorted(ROOT.glob("coteam_lib/*.py")), *sorted(ROOT.glob("tests/*.py"))):
            r = subprocess.run([old, "-c", "import sys; compile(open(sys.argv[1]).read(), sys.argv[1], 'exec')", str(f)], capture_output=True, text=True)
            self.assertEqual(r.returncode, 0, r.stderr)


class MacAppTest(unittest.TestCase):
    def test_build_targets_the_plist_minimum(self):
        self.assertIn('-target "$(uname -m)-apple-macos26.4"', (ROOT / "app" / "build.sh").read_text())
        self.assertIn("<key>LSMinimumSystemVersion</key><string>26.4</string>", (ROOT / "app" / "Info.plist").read_text())

    def test_quit_keeps_window_with_stopping_message(self):
        # Swift can't run here, so check the source: the window must stay up while `coteam shutdown` runs.
        src = (ROOT / "app" / "main.swift").read_text()
        self.assertNotIn("orderOut", src)
        self.assertIn("Stopping agents…", src)
        self.assertLess(src.index("showStopping()\n"), src.index('coteam("shutdown")'))

    def test_dock_badge_follows_the_title_count(self):
        src = (ROOT / "app" / "main.swift").read_text()
        self.assertIn("web.observe(\\.title)", src)
        self.assertIn("dockTile.badgeLabel", src)
        self.assertIn('evaluateJavaScript("loadOverview()")', src)  # the page stops polling while hidden
        self.assertIn("withTimeInterval: 10", src)
        self.assertRegex((ROOT / "app.js").read_text(), r"function markSeen\([^)]*\) \{\n  if \(document\.hidden")
        self.assertIn("if (document.hidden && prev !== undefined && !appNotify()) continue;", (ROOT / "app.js").read_text())

    def test_page_toasts_are_native_notifications(self):
        src = (ROOT / "app" / "main.swift").read_text()
        self.assertIn('addScriptMessageHandler(self, contentWorld: .page, name: "notify")', src)
        self.assertIn("UNUserNotificationCenter.current().delegate = self", src)
        self.assertIn("completionHandler([.banner", src)  # shown while the app is active too
        self.assertIn('callAsyncJavaScript("location.hash = hash", arguments: ["hash": hash]', src)  # no script built from text
        self.assertIn("from.protocol == base.scheme, from.host == base.host, from.port == base.port", src)  # only our page posts
        self.assertIn("if !self.stopping && (NSApp.isHidden", src)  # nothing new once quitting
        self.assertIn("if self.stopping { return reply(false, nil) }", src)
        if not shutil.which("node"):
            self.skipTest("node not installed")
        app = (ROOT / "app.js").read_text()
        i = app.index("// Toast when another team's lead")
        js = """let over, view = "team", team = "a", posts = [], cards = [], allow = true, focus = true, document = {hidden: false, hasFocus: () => focus};
const first = s => s.split("\\n")[0];
const window = {webkit: {messageHandlers: {notify: {postMessage: async p => { posts.push(p); return allow; }}}}};
""" + app[i:app.index("function toastCard")] + app[app.index("function toastLeads"):app.index("// Quick switcher")] + """
const toastCard = (t, m) => cards.push(m.answer.text);
const poll = async (...ts) => { over = {teams: ["a", "b"].map((id, k) => ({id, name: id.toUpperCase(), members: [{name: "lead", answer: ts[k] && {ts: ts[k], text: id + ts[k] + "\\nmore"}}]}))}; toastLeads(); await new Promise(setImmediate); };
const took = () => posts.splice(0).map(p => [p.title, p.body, p.hash].join(" "));
(async () => {
  const out = [];
  await poll("1", "1"); await poll("2", "2"); out.push(took());  // visible: not the team on screen
  document.hidden = true; await poll("3", "3"); await poll("3", "3"); out.push(took());  // hidden: both, once
  document.hidden = false; await poll("3", "3"); out.push(took());
  allow = false; await poll("3", "4"); out.push(took(), cards.splice(0));  // not allowed: the page's card
  document.hidden = true; await poll("3", "5"); out.push(took(), cards.splice(0));  // refused while hidden: no card to expire unseen
  document.hidden = false; allow = false; await poll("3", "5"); out.push(took().length, cards.splice(0));  // on return, one card
  await poll("3", "5"); out.push(took(), cards.splice(0));
  document.hidden = true; await poll("3", "6"); took(); await poll("3", "6"); out.push(took());  // still refused: asks again
  allow = true; await poll("3", "6"); out.push(took()); await poll("3", "6"); out.push(took(), cards.splice(0));  // allowed in System Settings: noticed
  document.hidden = false; await poll("7", "6"); out.push(took());  // the team on screen, window focused
  focus = false; await poll("8", "6"); out.push(took());  // visible, another app has the focus: it notifies
  allow = false; await poll("9", "6"); out.push(took().length, cards.splice(0));  // refused: the card, the page is visible
  console.log(JSON.stringify(out));
})();"""
        a, b = "A a%s #/teams/a/chat/lead", "B b%s #/teams/b/chat/lead"
        self.assertEqual(json.loads(subprocess.run(["node", "-e", js], capture_output=True, text=True, check=True).stdout),
                         [[b % 2], [a % 3, b % 3], [], [b % 4], ["b4\nmore"], [b % 5], [], 1, ["b5\nmore"], [], [], [b % 6], [b % 6], [], [], [], [a % 8], 1, ["a9\nmore"]])


class ParTest(unittest.TestCase):
    def par(self, source):
        """Runs a copy of tests/par.py over one made-up test file."""
        d = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, d, True)
        shutil.copy(ROOT / "tests" / "par.py", d)
        (d / "test_made_up.py").write_text("import os, unittest\n" + source)
        return subprocess.run([sys.executable, str(d / "par.py"), "-j", "3"], capture_output=True, text=True, timeout=60)

    def test_parallel_runner_reports_like_unittest(self):
        head = "class T(unittest.TestCase):\n"
        # print() is buffered, so it reaches the output after unittest's own footer
        ok = ("    def test_ok(self): print('quiet noise\\nRan 99 tests in 1.0s\\n\\nFAILED (failures=9)')\n"
              "    @unittest.skip('no')\n    def test_skip(self): pass\n")
        res = self.par(head + ok)
        self.assertEqual(res.returncode, 0, res.stderr)
        self.assertRegex(res.stderr, r"Ran 2 tests in [\d.]+s \(-j 3\)\n\nOK \(skipped=1\)\n$")
        self.assertNotIn("quiet noise", res.stdout + res.stderr)
        res = self.par(head + ok + "    def test_bad(self): self.assertEqual(1, 2)\n    def test_boom(self): raise KeyError('boom')\n"
                       "    def test_dies(self): print('last words', flush=True); os._exit(7)\n"
                       "    def test_dies_late(self): import atexit; atexit.register(os._exit, 3)\n")
        self.assertEqual(res.returncode, 1, res.stderr)
        for want in ("FAIL: test_bad (", "AssertionError: 1 != 2", "ERROR: test_boom (", "KeyError: 'boom'",
                     "ERROR: test_made_up.T.test_dies: the test process exited 7", "last words",
                     "ERROR: test_made_up.T.test_dies_late: the test process exited 3", "Ran 6 tests"):
            self.assertIn(want, res.stderr)
        self.assertRegex(res.stderr, r"\nFAILED \((?=.*failures=1)(?=.*errors=3)(?=.*skipped=1).*\)\n$")
        res = self.par(head + "    def test_bad_exit_0(self):\n        import atexit; atexit.register(os._exit, 0); self.fail('hidden')\n")
        self.assertEqual(res.returncode, 1, res.stderr)
        self.assertIn("AssertionError: hidden", res.stderr)
        self.assertRegex(res.stderr, r"\nFAILED \(failures=1\)\n$")
        res = self.par(head + "    @classmethod\n    def setUpClass(cls): raise unittest.SkipTest('no tool')\n"
                       "    def test_a(self): pass\n    def test_b(self): pass\n")
        self.assertEqual(res.returncode, 0, res.stderr)
        self.assertRegex(res.stderr, r"Ran 2 tests in [\d.]+s \(-j 3\)\n\nOK \(skipped=2\)\n$")
        res = self.par("import no_such_module\n")  # nothing loads: not a pass, and the real reason is shown
        self.assertEqual(res.returncode, 1, res.stderr)
        self.assertIn("No module named 'no_such_module'", res.stderr)


SHIPPED = {p.stem for p in (ROOT / "templates").glob("*.json")}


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
const pin = v => { pinned = v; }, toBottom = () => { log.scrollTop = log.scrollHeight - 500; pinned = true; }, loadQueue = () => {}, loadPins = () => {}, showThumbs = () => {}, attached = s => [s, []], brief = s => s, attachment = s => s, drawPins = () => {}, drawInsp = () => {}, closePins = () => {}, drawJump = () => {}, poll = f => f.name === "listen" ? f : f.name === "voiceTick" ? () => f().catch(() => {}) : () => {};
const uiZoom = () => 1, quoteParts = s => [s], md = s => s, nameOf = s => s, whoNames = {}, whoOf = s => whoNames[s] || s, hueOf = () => 0, time = () => "T", pinKey = e => e.ts, markSeen = (t, n, ts) => { if ((seen[`${t}/${n}`] || "") < ts) seen[`${t}/${n}`] = ts; }, paintBlock = () => {}, paintCap = () => {};
let down = false, LOG = [], LOGS = {}, seen = {}, logKey = "t/lead", members = [{ name: "lead" }], wantMember = null, flash = "", over = null;
let pins = [];
const saved = new Map(), location = { hash: "" }, history = { replaceState() {} }, window = { scrollTo() {} };
const plugEmit = () => {}, plugFields = () => ({});  // no plugin here
let sayGate = {}, logGate; const sentBodies = [], inRunQ = send => send(), cfg = {}; let replyTo = null;
const noop = () => {}, quoted = (r, t) => t, showChips = noop, setReply = who => { if (who || replyTo) plugLeave(); },  // as the real one begins
   disarm = noop, render = noop, setTitle = noop, fit = noop, teamOf = () => null, loadMembers = noop, loadCommands = noop, loadJournal = noop, fillSettings = noop, closePanels = noop, drawRail = noop;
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

    def alive(self, pid):
        try:
            os.kill(pid, 0)
            return True
        except OSError:
            return False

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
        (trap / "git").write_text(f"#!/bin/sh\ntouch {trap}/ran\necho vtrap\n")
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

    def test_resume_and_shutdown_skip_a_team_with_a_corrupt_roster(self):
        self.coteam("new-team", "bad")
        (self.root / "teams" / "bad" / "roster.json").write_text("{nope")
        (self.home / "queue" / "lead.jsonl").write_text(json.dumps({"from": "you", "kind": "msg", "text": "kick"}) + "\n")
        res = self.coteam("resume")
        self.assertIn("skipping team bad", res.stderr)
        self.wait_for(lambda: self.calls_list(), "the good team's turn")
        self.assertIn("skipping team bad", self.coteam("shutdown").stderr)

    def test_shutdown_and_resume(self):
        self.coteam("new-team", "other")
        other = self.root / "teams" / "other"
        pids = self.slow_turn(self.home) + self.slow_turn(other, team="other")
        for team, text in (("main", "next up"), ("other", "other next")):
            self.coteam("--team", team, "say", "lead", text)
        out = self.coteam("shutdown", COTEAM_TEAM="no-such-team").stdout  # all teams, whatever team is set
        self.assertIn("stopped 2 turn(s)", out)
        self.wait_for(lambda: not any(self.alive(p) for p in pids), "drains and CLIs to die")
        for home, text in ((self.home, "next up"), (other, "other next")):
            log = [json.loads(line) for line in (home / "logs" / "lead.jsonl").read_text().splitlines()]
            self.assertEqual(log[-1]["text"], "stopped: app closed")
            self.assertEqual(json.loads((home / "queue" / "lead.jsonl").read_text())["text"], text)
        time.sleep(0.5)  # the dead drains don't pop the next message
        self.assertFalse(any(c["prompt"].endswith("next up") or c["prompt"].endswith("other next") for c in self.calls_list()))
        self.coteam("resume")
        self.wait_for(lambda: sum(c["prompt"].endswith(("next up", "other next")) for c in self.calls_list()) == 2, "the queues to run")
        self.wait_for(lambda: not (self.home / "queue" / "lead.jsonl").read_text(), "the queue to empty")
        self.assertIn("stopped 0 turn(s)", self.coteam("shutdown").stdout)  # idle: nothing to do, and quickly

    def test_late_drainer_after_shutdown_leaves_the_queue(self):
        kicked = time.time()  # a drainer kicked now but slow to start
        self.coteam("say", "lead", "late", CODEX_SANDBOX="1")  # queues without kicking
        self.coteam("shutdown")
        self.coteam("_drain", "lead", str(kicked))  # runs to completion: must return at once
        self.assertEqual(self.calls_list(), [])
        self.assertIn("late", (self.home / "queue" / "lead.jsonl").read_text())
        self.coteam("_drain", "lead", str(time.time()))  # kicked after the shutdown: runs
        self.assertTrue(any(c["prompt"].endswith("late") for c in self.calls_list()))

    def test_shutdown_refused_for_members(self):
        _, cli = self.slow_turn(self.home)
        res = self.coteam("shutdown", ok=False, COTEAM_MEMBER="rita")
        self.assertNotEqual(res.returncode, 0)
        self.assertIn("members can't run it", res.stderr)
        time.sleep(0.5)
        self.assertTrue(self.alive(cli))
        self.coteam("shutdown")

    def test_shutdown_force_kills_a_stubborn_cli(self):
        _, cli = self.slow_turn(self.home, text="SLOW stubborn")
        self.wait_for(self.calls_list, "the fake to set its handler")  # it records the call after that
        self.coteam("shutdown", COTEAM_KILL_GRACE="0.5")
        self.wait_for(lambda: not self.alive(cli), "the CLI to be force-killed")

    def test_shutdown_ignores_stale_pid_files(self):
        victim = subprocess.Popen(["sleep", "60"], start_new_session=True)  # stands in for whatever reused the pid after a reboot
        self.addCleanup(victim.wait)
        self.addCleanup(victim.kill)
        for f in ("lead.pid", "lead.drain"):
            (self.root / "teams" / ".run-main").mkdir(parents=True, exist_ok=True)
            (self.root / "teams" / ".run-main" / f).write_text(str(victim.pid))
        self.assertIn("stopped 0 turn(s)", self.coteam("shutdown").stdout)
        time.sleep(0.2)
        self.assertIsNone(victim.poll())

    def test_sandboxed_say_waits_for_the_senders_turn(self):
        self.coteam("settings", "--sandbox", "on")
        self.coteam("hire", "bob", "--role", "x")
        self.coteam("say", "lead", "from bob", COTEAM_MEMBER="bob")  # maybe inside bob's sandbox: no drainer from there
        time.sleep(0.5)
        self.assertEqual(self.calls_list(), [])
        self.coteam("say", "bob", "hi")  # bob's turn ends, then his drainer starts the lead
        self.wait_for(lambda: any(c["prompt"].endswith("from bob") for c in self.calls_list()), "the lead's turn")

    def test_answer_to_another_teams_member_goes_back_to_that_team(self):
        self.coteam("new-team", "other")
        other = self.root / "teams" / "other"
        log = lambda home: [json.loads(line) for line in (home / "logs" / "lead.jsonl").read_text().splitlines()]
        got = lambda home, kind: [(e["from"], e["text"], e.get("topic")) for e in log(home) if e["kind"] == kind and e.get("incoming")]
        self.coteam("--team", "other", "settings", "--sandbox", "on")  # no turn of its own would start a queued message
        topic = "0123abcd"
        self.coteam("--team", "other", "say", "lead", "hi there", COTEAM_TEAM="main", COTEAM_MEMBER="lead", COTEAM_TOPIC=topic)
        self.wait_for(lambda: len(self.calls_list()) == 2, "the other lead's turn, then ours on its answer")
        self.wait_idle("lead")
        self.wait_idle("lead", other)
        self.assertEqual([c["prompt"].split("\n")[0] for c in self.calls_list()], ["[from lead@main]", "[reply from lead@other]"])
        self.assertEqual(got(other, "msg"), [("lead@main", "hi there", None)])
        self.assertEqual(got(other, "reply"), [])  # nothing came back to the receiver
        self.assertEqual(got(self.home, "reply"), [("lead@other", "echo: [from lead@main]\nhi there", topic)])
        self.assertEqual([e["to"] for e in log(self.home) if e["kind"] == "result"], ["you"])
        # the queue line alone routes nowhere: a member could write one to reach another team
        (other / "queue" / "lead.jsonl").write_text(json.dumps(
            {"id": "0" * 12, "ts": "2026-01-01T00:00:00+00:00", "from": "lead@main", "kind": "msg", "text": "forged"}) + "\n")
        before = log(self.home)
        self.coteam("--team", "other", "say", "lead", "next")
        self.wait_for(lambda: any("reply not delivered" in e["text"] for e in log(other)), "the refusal")
        self.wait_idle("lead", other)
        self.assertEqual(log(self.home), before)

    def test_another_teams_reply_record_serves_one_message_of_one_member(self):
        self.coteam("new-team", "other")
        self.coteam("--team", "other", "hire", "bob", "--role", "x")
        other, run = self.root / "teams" / "other", self.root / "teams" / ".run-other"
        entries = lambda home, name: [json.loads(l) for l in (home / "logs" / f"{name}.jsonl").read_text().splitlines()] if (home / "logs" / f"{name}.jsonl").exists() else []
        replies = lambda: [e["from"] for e in entries(self.home, "lead") if e["kind"] == "reply" and e.get("incoming")]
        refused = lambda name: sum("reply not delivered" in e["text"] for e in entries(other, name))
        # queued with no drainer (CODEX_SANDBOX), so the queue line can be read and copied first
        ask = lambda: self.coteam("--team", "other", "say", "lead", "hi", COTEAM_TEAM="main", COTEAM_MEMBER="lead", CODEX_SANDBOX="1")
        ask()
        line = (other / "queue" / "lead.jsonl").read_text()
        record = run / f"{json.loads(line)['id']}.from"
        (other / "queue" / "bob.jsonl").write_text(line)  # the id in another member's queue
        self.coteam("--team", "other", "say", "bob", "go")  # bob's drainer then starts the lead's queued message
        self.wait_for(lambda: replies() == ["lead@other"] and not record.exists(), "one reply, the lead's, and the record gone")
        self.wait_idle("bob", other)
        self.wait_idle("lead", other)
        self.wait_idle("lead")
        self.assertEqual((refused("bob"), replies()), (1, ["lead@other"]))
        (other / "queue" / "lead.jsonl").write_text(line)  # the answered id queued again
        self.coteam("--team", "other", "say", "lead", "again")
        self.wait_for(lambda: refused("lead") == 1, "the refusal")
        self.wait_idle("lead", other)
        self.assertEqual(replies(), ["lead@other"])

        # a message removed from the queue, or dropped by Stop, takes its record with it
        ask()
        mid = json.loads((other / "queue" / "lead.jsonl").read_text())["id"]
        from coteam_lib import core, messages
        with unittest.mock.patch.object(core, "ROOT", self.root), unittest.mock.patch.object(core, "HOME", other), unittest.mock.patch.object(core, "TEAM", "other"):
            messages.drop("lead", mid, "", "", "")
        self.assertFalse((run / f"{mid}.from").exists())
        self.coteam("--team", "other", "say", "lead", "SLOW")
        self.wait_for(lambda: any(c["prompt"] == "SLOW" for c in self.calls_list()), "the slow turn")
        ask()
        self.assertEqual(len(list(run.glob("*.from"))), 1)
        self.coteam("--team", "other", "stop", "lead")
        self.assertEqual(list(run.glob("*.from")), [])
        self.wait_idle("lead", other)

    def test_a_team_label_in_coteam_team_is_not_another_team(self):
        self.coteam("new-team", "Web Team")
        self.coteam("--team", "web-team", "hire", "bob", "--role", "x")
        self.coteam("--team", "web-team", "settings", "--sandbox", "on")
        self.coteam("say", "lead", "hi", COTEAM_TEAM="Web Team", COTEAM_MEMBER="bob")
        web = self.root / "teams" / "web-team"
        self.assertEqual(json.loads((web / "queue" / "lead.jsonl").read_text())["from"], "bob")
        self.assertEqual(list((self.root / "teams").glob(".run-web-team/*.from")), [])
        time.sleep(0.5)
        self.assertEqual(self.calls_list(), [])  # a sandboxed member's message waits for its turn's end, as ever

    def test_assistant_lead_gets_the_assistant_rules(self):
        self.coteam("new-team", "Assistant")  # the id counts, not the label
        self.coteam("--team", "assistant", "hire", "rita", "--role", "x")
        for n, (team, name) in enumerate([("assistant", "lead"), ("assistant", "rita"), ("main", "lead")], 1):
            self.coteam("--team", team, "say", name, "hi")
            self.wait_for(lambda: len(self.calls_list()) == n, f"{team} {name}'s turn")
        lead, rita, other = (c["argv"][c["argv"].index("--append-system-prompt") + 1] for c in self.calls_list())
        for part in ("personal assistant", f"{self.root.resolve() / 'teams'}/<id>", "COTEAM_MEMBER=you coteam --team <id> say lead",
                     "Needs you: <", "Don't wait inside your turn"):
            self.assertIn(part, lead)
        for hiring in ("coteam effort <name>", "Member groups:", "Give waiting or monitoring"):
            self.assertNotIn(hiring, lead)
            self.assertIn(hiring, other)
        self.assertNotIn("personal assistant", rita)
        self.assertNotIn("personal assistant", other)

        # the send as the prompt words it, run in bash from the assistant lead's environment, to a sandboxed team
        self.wait_idle("lead")
        self.coteam("--team", "main", "settings", "--sandbox", "on")
        assistant = self.root / "teams" / "assistant"
        before = (assistant / "logs" / "lead.jsonl").read_text()
        text = "[via assistant] it's a \"quote\") $(echo run) `echo run` \\$HOME\nends in a backslash \\"
        script = (lead.split("```\n")[1].replace("coteam ", f"{shlex.quote(sys.executable)} {shlex.quote(str(COTEAM))} ", 1)
                  .replace("<id>", "main").replace("[via assistant] ...", text))
        subprocess.run(["/bin/bash", "-c", script], env={**self.env, "COTEAM_TEAM": "assistant", "COTEAM_MEMBER": "lead"}, check=True, capture_output=True)
        self.wait_for(lambda: len(self.calls_list()) == 4, "main lead's turn: the human's send starts a sandboxed team")
        self.wait_idle("lead")
        self.assertEqual([e["from"] for e in self.log("lead") if e["text"] == text], ["you"])
        self.assertEqual(len(self.calls_list()), 4)  # its answer is sent on to nobody: not to itself, not to the assistant
        self.assertEqual((assistant / "logs" / "lead.jsonl").read_text(), before)
        self.assertFalse((assistant / "queue" / "lead.jsonl").exists() and (assistant / "queue" / "lead.jsonl").read_text())

    def test_pid_files_out_of_members_reach(self):
        victim = subprocess.Popen(["sleep", "60"], start_new_session=True)  # what a member would like coteam to kill
        self.addCleanup(victim.wait)
        self.addCleanup(victim.kill)
        _, cli = self.slow_turn(self.home)
        for f in ("lead.pid", "lead.drain"):  # the team folder (locks/) is a member's to write
            (self.home / "locks" / f).write_text(str(victim.pid))
        pidfile = self.root / "teams" / ".run-main" / "lead.pid"
        real = pidfile.read_text()
        # garbage, or a pid without the start time that proves it is still the turn's CLI (a stale file while the run lock
        # is held, say a new drainer's that hasn't cleared it yet): nothing is signalled, nothing dropped
        self.coteam("say", "lead", "queued")
        for text in ("garbage", str(victim.pid), f"{victim.pid}\nMon Jan  1 00:00:00 2024"):
            pidfile.write_text(text)
            res = self.coteam("stop", "lead", ok=False)
            self.assertRegex(res.stderr, "isn't working|can't be stopped here")  # a bare pid is what a turn without ps records
            self.assertNotIn("Traceback", res.stderr)
            self.assertIsNone(victim.poll(), text)
            self.assertIn("queued", (self.home / "queue" / "lead.jsonl").read_text())
        pidfile.write_text(real)
        self.coteam("stop", "lead")
        self.wait_for(lambda: not self.alive(cli), "the turn to stop")
        self.coteam("shutdown")
        time.sleep(0.2)
        self.assertIsNone(victim.poll())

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

    def test_favicon(self):
        with socket.socket() as sk:
            sk.bind(("127.0.0.1", 0))
            port = sk.getsockname()[1]
        server = subprocess.Popen([sys.executable, str(COTEAM), "ui", "--port", str(port)], env=self.env, stdout=subprocess.PIPE, text=True)
        self.addCleanup(server.stdout.close)
        self.addCleanup(server.wait)
        self.addCleanup(server.kill)
        server.stdout.readline()
        self.assertIn('<link rel="icon" href="/app/icon.png">', (ROOT / "index.html").read_text())
        for p in ("/app/icon.png", "/favicon.ico"):
            with urllib.request.urlopen(f"http://127.0.0.1:{port}{p}", timeout=5) as r:
                self.assertEqual((r.status, r.headers["Content-Type"], r.read()), (200, "image/png", (ROOT / "app" / "icon.png").read_bytes()))

    def test_page_is_served_with_its_content_security_policy(self):
        with socket.socket() as sk:
            sk.bind(("127.0.0.1", 0))
            port = sk.getsockname()[1]
        server = subprocess.Popen([sys.executable, str(COTEAM), "ui", "--port", str(port)], env=self.env, stdout=subprocess.PIPE, text=True)
        self.addCleanup(server.stdout.close)
        self.addCleanup(server.wait)
        self.addCleanup(server.kill)
        server.stdout.readline()
        with urllib.request.urlopen(f"http://127.0.0.1:{port}/", timeout=5) as r:
            csp = r.headers["Content-Security-Policy"]
            self.assertEqual(r.read(), (ROOT / "index.html").read_bytes())
        for rule in ("require-trusted-types-for 'script'", "trusted-types 'none'", "connect-src 'self'", "default-src 'self'",
                     "img-src 'self' blob: data:", "media-src 'self' blob:",
                     "script-src 'self' 'unsafe-inline'", "style-src 'self' 'unsafe-inline'"):  # the startup script and style attributes are inline
            self.assertIn(rule, csp.split("; "))
        self.assertNotIn("*", csp)  # no source from elsewhere
        with urllib.request.urlopen(f"http://127.0.0.1:{port}/app.js", timeout=5) as r:
            self.assertIsNone(r.headers["Content-Security-Policy"])  # only the document carries it

    VOICE = "voice-test"  # not "spoken-summaries": the repo ships a folder of that name (the program), which would win over a test manifest until step 6 gives it its own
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

    def test_plugins_are_found_checked_and_listed(self):
        good = {"api": 1, "name": "Good", "about": "does it", "settings": [
            {"key": "model", "label": "Model", "type": "file", "hint": "the file"},
            {"key": "bin", "label": "Program", "type": "program", "default": "python3"}],
            "calls": {"go": {"timeout": 5}}, "turn": {"note": "hi {lang}", "fields": {"lang": {"": "x", "*": "y"}}, "cut": "voice"}}
        self.plugin("good", good, server_py="print('{}')", page_mjs="export {}", page_css="a{}")
        self.plugin("css-only", {"api": 1}, page_css="a{}")
        bad = {"bad-api": {"api": 2}, "bool-api": {"api": True}, "no-api": {}, "newer": {"api": 1, "theme": {"bg": "#fff"}, "strings": {}},
               "newer-type": {"api": 1, "settings": [{"key": "k", "type": "secret"}]}, "newer-call": {"api": 1, "calls": {"a": {"reply": "audio/wav", "stream": True}}},
               "run-call": {"api": 1, "calls": {"run": {}}}, "bool-timeout": {"api": 1, "calls": {"a": {"timeout": True}}},
               "long-timeout": {"api": 1, "calls": {"a": {"timeout": 121}}}, "html-reply": {"api": 1, "calls": {"a": {"reply": "text/html"}}},
               "rel-path": {"api": 1, "settings": [{"key": "k", "type": "file", "default": "rel/x"}]},
               "dup-key": {"api": 1, "settings": [{"key": "k", "type": "file"}, {"key": "k", "type": "file"}]},
               "cut-topic": {"api": 1, "turn": {"cut": "topic"}}, "turn-list": {"api": 1, "turn": []}, "no-server": {"api": 1, "calls": {"a": {}}},
               "bad-value": {"api": 1, "turn": {"fields": {"f": {"a b": "x"}}}}, "nan": '{"api": 1, "calls": {"a": {"timeout": NaN}}}',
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
        self.assertEqual(sorted(p for p, x in by.items() if x["error"] is None), ["css-only", "good"])
        self.assertTrue(all(not x["on"] for x in by.values()))  # off until the human switches it on
        self.assertEqual((by["good"]["name"], by["good"]["about"], by["good"]["parts"], by["good"]["shipped"]), ("Good", "does it", ["page", "turn", "program"], False))
        self.assertEqual(by["good"]["path"], str(self.root.resolve() / "plugins" / "good"))
        self.assertEqual(by["css-only"]["parts"], ["page"])
        self.assertEqual([(s["key"], s["type"], s["value"], s["found"]) for s in by["good"]["settings"]], [("model", "file", "", False), ("bin", "program", "python3", True)])
        errors = {p: x["error"] for p, x in by.items()}
        for pid, text in {"bad-api": "made for another coteam (api 2", "bool-api": "api must be a number", "no-api": "api must be a number",
                          "newer": "needs a newer coteam: `strings`, `theme`", "newer-type": "needs a newer coteam: `type secret`",
                          "newer-call": "needs a newer coteam: `calls.a.stream`", "run-call": "run is reserved", "bool-timeout": "timeout must be a number",
                          "long-timeout": "timeout must be a number from 0 to 120", "html-reply": "reply must be", "rel-path": "default must be an absolute path",
                          "dup-key": "not repeated", "cut-topic": "turn.cut", "turn-list": "turn must be an object", "no-server": "calls need a server.py",
                          "bad-value": "not a short word", "nan": "not valid JSON", "not-json": "not valid JSON", "list": "must be a JSON object",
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

    def call(self, name, args=None, plugin="prog"):
        code, headers, body = self.web("/api/plugin-call", {"id": plugin, "call": name, "args": args})
        return code, headers["Content-Type"], body

    def alive(self, pid):
        try:
            os.kill(pid, 0)
        except ProcessLookupError:
            return False
        return True

    def test_a_plugin_call_runs_the_program_with_its_settings_and_args_on_stdin(self):
        self.calling_plugin()
        code, ctype, body = self.call("echo", {"text": "héllo ' \" $(x)"})
        self.assertEqual((code, ctype), (200, "application/json"))
        got = json.loads(body)
        self.assertEqual(got["req"], {"settings": {"model": "/m.pt", "bin": "python3"}, "args": {"text": "héllo ' \" $(x)"}})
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

    def test_page_colors_a_member_by_the_given_hue(self):
        if not shutil.which("node"):
            self.skipTest("node not installed")
        page, css = page_text(), (ROOT / "app.css").read_text()
        js = page[page.index("const HUES"):page.index("// The member's emoji")] + """
const hues = [...HUES.keys()].map(i => hueOf({name: "qa", hue: i}));
console.log(JSON.stringify([hues, hueOf({name: "qa"}) === HUES[3600 % 12]]));"""
        hues, hashed = json.loads(subprocess.run(["node", "-e", js], capture_output=True, text=True, check=True).stdout)
        self.assertEqual((len(set(hues)), hashed), (12, True))  # the given slot, else the name hash, over the same 12
        self.assertIn('const author = e.from !== "coteam" && members.find(', page)  # system entries stay uncoloured
        self.assertIn("`entry ${e.kind}${from}`, style: author && `--hue: ${hueOf(author)}` },", page)
        self.assertIn(".entry.peer .body { padding-left: 10px; border-left: 2px solid var(--who, var(--queue)); }", css)
        self.assertNotIn("color: var(--who)", css)  # names are in the text colour

    def test_page_pages_files_links_and_activity_with_one_helper(self):
        page = page_text()
        self.assertEqual(page.count("function paged("), 1)
        for call in ('paged("files", artTeam + "|" + artKind', 'paged("journal", journalTeam + "|" + who + "|" + mode, lines'):
            self.assertIn(call, page)  # key = team + filter, so a poll keeps the count and a change resets it
        self.assertIn("`Show ${Math.min(PAGE, items.length - n)} more`", page)
        self.assertIn("if (seq !== journalSeq) return;", page)  # a late journal reply never replaces a newer one
        self.assertIn('const rows = paged("journal"', page)  # drawn even for no lines, so the count resets

    def test_page_activity_merges_every_teams_journal(self):
        if not shutil.which("node"):
            self.skipTest("node not installed")
        rail = (ROOT / "rail.js").read_text()
        self.assertIn("showJournal(was !== view)", rail)  # opening the page loads, a filter change within it doesn't
        src = (ROOT / "members.js").read_text()
        js = r"""
const els = {}, $ = id => els[id] ||= {value: "", kids: [], replaceChildren(...k) { this.kids = k; }};
$("a-mode").value = "by";
let focused;
const h = (tag, props, ...kids) => ({tag, props: props || {}, kids: kids.flat(Infinity).filter(Boolean), focus() { focused = this; }}), el = (tag, cls, text) => h(tag, {class: cls}, text);
const document = {addEventListener() {}};
const over = {teams: [{id: "a", name: "A"}, {id: "b", name: "B", archived: "2026-01-01"}, {id: "c", name: "C"}]};
let pageN = 99, showMore;
const byFolder = ts => [["", ts]], paged = (id, key, items, draw, redraw) => (showMore = redraw, items.slice(0, pageN).map(draw)), history = {replaceState() {}};
const mention = (name, text, team) => `<${team}/${name}>`, mentions = s => s;
const logs = {a: "# Team log\n- 2026-01-01 lead: a1\n- 2026-01-03 qa: a3\ncontinued\n  - more", b: "- 2026-01-02 lead: b2, ask @qa"};
let calls = 0;
const poll = fn => () => fn();
const api = async (url, body, t) => { calls++; if (t === "c") throw new Error("boom"); return url === "/api/journal" ? {text: logs[t]} : [{name: "lead", display: "lead", state: "fired"}, ...t === "a" ? [{name: "qa", display: "qa", state: "active"}] : []]; };
""" + src[src.index("// ---------- activity page"):src.index("// ---------- live page")] + r"""
const text = n => typeof n === "string" ? n : n.kids.map(text).join("");
const shown = () => $("journal").kids.flat().map(li => li.props.class === "day" ? "--" : text(li));
const options = id => $(id).kids.map(text);
(async () => {
  await loadJournal();
  const out = [options("a-team"), shown(), options("a-who"), $("a-note").textContent];
  $("a-who").value = "lead"; drawJournal(); out.push(shown());
  journalTeam = "b"; $("a-who").value = ""; drawJournal(); out.push(shown(), options("a-who"));
  journalTeam = ""; $("a-who").value = "qa"; drawJournal(); out.push(shown());
  $("a-mode").value = "named"; drawJournal(); out.push(shown());
  $("a-who").value = ""; journalTeam = "nope"; drawJournal(); out.push($("a-note").textContent, shown().length);
  calls = 0; journalTeam = "b"; showJournal(false); out.push(shown(), calls);  // a filter change: at once, from what is loaded
  showJournal(true); out.push(calls);
  await new Promise(setImmediate); calls = 0; over.teams.push({id: "d", name: "D"}); journalTeam = "d"; showJournal(false);
  out.push(shown(), calls);  // a new team: nothing of another team's meanwhile, and it loads
  const links = () => $("journal").kids.flat().flatMap(li => li.kids).filter(k => k.props?.class === "jteam");
  $("journal").querySelectorAll = links;
  journalTeam = ""; $("a-who").value = ""; pageN = 1; drawJournal(); pageN = 3; showMore(); out.push([links().length, focused === links()[1]]);  // Show more: the first new line
  console.log(JSON.stringify(out));
})();"""
        out = json.loads(subprocess.run(["node", "-e", js], capture_output=True, text=True, check=True).stdout)
        a3, b2, a1 = "A<a/qa>: a3\ncontinued\n  - more", "B (archived)<b/lead>: b2, ask @qa", "A<a/lead>: a1"  # an entry keeps its lines
        every = ["--", a3, "--", b2, "--", a1]  # by day
        self.assertEqual(out, [
            ["All teams", "A", "B (archived)", "C"], every,
            ["Everyone", "qa", "lead (fired)"], "Not loaded: C (boom)",
            ["--", b2, "--", a1],  # one "lead" for all teams
            ["--", b2], ["Everyone", "lead (fired)"],
            ["--", a3],  # by an author: the whole entry
            ["--", a3, "--", b2],  # mentioning: also in a team that has no such member
            'No team "nope": showing all teams. Not loaded: C (boom)', 6,
            ["--", b2], 0, 6,
            ["Loading…"], 8, [3, True]])

    def test_page_chat_links_are_http_only_built_with_h_and_open_in_a_new_tab(self):
        page = page_text()
        self.assertIn('target: "_blank", rel: "noopener noreferrer"', page)
        self.assertIn("(https?:\\/\\/.+)", page)  # [text](url) only for http(s); javascript: stays text
        self.assertIn("a.ext {", page)

    def test_page_chat_inline_links_parse_edge_cases(self):
        import shutil
        if not shutil.which("node"):
            self.skipTest("node not installed")
        src = page_text()
        a, b = src.index("function link("), src.index("// Copy: navigator")
        js = r"""
const h = (tag, props, ...kids) => ({ tag, props, kids: kids.flat(Infinity) });
const el = (tag, cls, text) => h(tag, { class: cls }, text);
const members = [{ name: "lead" }], select = () => {};
""" + src[src.index("const mention = "):b] + r"""
const out = s => inline(s).map(n => typeof n === "string" ? n : n.tag === "a" ? "<" + n.props.href + "|" + n.kids.join("") + ">" : n.tag === "button" ? "@" + n.kids[0] : n.tag + ":" + n.kids.join("")).join("");
const eq = (s, want) => { const got = out(s); if (got !== want) throw new Error(s + " -> " + got); };
eq("https://h/api is the endpoint, ask @lead", "<https://h/api|https://h/api> is the endpoint, ask @@lead");
eq("'https://a.com/x'.", "'<https://a.com/x|https://a.com/x>'.");
eq("[see https://a.com/x]", "[see <https://a.com/x|https://a.com/x>]");
eq("*https://a.com*", "*<https://a.com|https://a.com>*");
eq("[w](https://en.wikipedia.org/wiki/Foo_(bar))", "<https://en.wikipedia.org/wiki/Foo_(bar)|w>");
eq("[x](javascript:alert(1))", "[x](javascript:alert(1))");
eq("(https://a.com/b).", "(<https://a.com/b|https://a.com/b>).");
"""
        res = subprocess.run(["node", "-e", js], capture_output=True, text=True)
        self.assertEqual(res.returncode, 0, res.stderr)

    def test_page_dashboard_tapes_list_only_members_active_in_the_last_24_hours(self):
        page = page_text()
        self.assertIn('all.filter(m => m.tape.some(Boolean) || m.state === "working" || m.state === "queued")', page)
        self.assertIn("Nobody worked in the last 24 hours.", page)

    def test_page_dashboard_cuts_the_tapes_to_eight_and_spend_to_five_live_spenders(self):
        import shutil
        if not shutil.which("node"):
            self.skipTest("node not installed")
        page = page_text()
        js = """
const h = (tag, props, ...kids) => ({ tag, props: props || {}, kids: kids.flat(Infinity).filter(k => k != null && k !== false) }), el = (t, c, x) => h(t, { class: c }, x);
const box = h("div"); box.replaceChildren = (...k) => { box.kids = k; };
const $ = () => box, keepFocus = (v, f) => f(), st = () => null, ago = () => "13 min ago", stamp = String, time = String, feedTime = String, usd = String, tok = String;
const stalled = () => null, span = String, agoShort = () => ago().replace(/ ago$/, ""), meter = () => h("meter"), spendText = () => "$", planCard = () => null, nextCard = () => null, ESTIMATE = "";
let needs = [];
const needsYou = () => needs;
// m0 is the newest, m9 the oldest and working: it stays, m7 goes
const member = i => ({ name: "m" + i, display: "m" + i, state: i === 9 ? "working" : "idle", last: "2026-01-0" + (9 - i), tape: ["d"], queued: 0 });
const team = (id, week_usd, more) => ({ id, name: id, week_usd, members: [], cap_usd: null, cap_tokens: null, total: { cost_usd: 100, tokens_in: 1, tokens_out: 2 }, ...more });
const over = { now: "2026-01-10T00:00:00Z", feed: [], week: [{ day: "2026-01-10", cost_usd: 1, tokens: 1 }], today: {}, teams: [
  team("quiet", null), team("old", 9, { archived: "x" }), team("a", 1, { members: [...Array(10).keys()].map(member) }), team("b", 2), team("c", 3), team("d", 4), team("e", 5, { cap_usd: 200 }), team("f", 6), team("broken", undefined, { unreadable: true })] };
""" + page[page.index("let allTapes = false;"):page.index("function drawTeams() {")] + """
const all = (n, f) => (typeof n === "string" ? [] : [...(f(n) ? [n] : []), ...n.kids.flatMap(k => all(k, f))]);
const cls = c => all(box, n => n.props.class === c), text = n => typeof n === "string" ? n : n.kids.map(text).join("");
const read = () => ({ tapes: cls("tape-row").map(r => r.props["data-k"].split("/")[1]), more: cls("allrow").map(text),
  spend: cls("capline").map(c => c.kids.map(text).filter(Boolean)), rest: cls("capmore").map(text), count: ["count", "count bad"].map(c => cls(c).length), when: cls("when").map(text) });
needs = [{ st: "needs", t: { id: "a", name: "a" }, m: { name: "m0" }, when: "t" }];
drawDash(); const first = read();
needs[0].st = "failed";
cls("allrow")[0].props.onclick();
console.log(JSON.stringify([first, read()]));"""
        res = subprocess.run(["node", "-e", js], capture_output=True, text=True)
        self.assertEqual(res.returncode, 0, res.stderr)
        first, opened = json.loads(res.stdout)
        self.assertEqual(first["tapes"], ["m9", "m0", "m1", "m2", "m3", "m4", "m5", "m6"])
        self.assertEqual((first["more"], opened["more"], len(opened["tapes"])), (["Show all 10"], ["Show fewer"], 10))
        # ranked by and showing this week's spend; only a capped team gets the all-time line; the unreadable one is left out
        self.assertEqual(first["spend"], [["f", "6"], ["e", "5", "All-time cap: 100 of 200"], ["d", "4"], ["c", "3"], ["b", "2"]])
        self.assertEqual(first["rest"], ["and 1 more"])
        self.assertEqual((first["count"], opened["count"], first["when"]), ([1, 0], [0, 1], ["13 min"]))

    def test_page_dashboard_feed_shows_only_the_short_date_for_older_entries(self):
        page = page_text()
        self.assertIn("feedTime(e.ts)", page)
        feed = page[page.index("function feedTime(ts) {"):page.index("function drawDash(")]
        self.assertNotIn("year", feed)  # a previous-year date would overflow the phone-width column

    def test_page_settings_groups_hold_every_field(self):
        page = page_text()
        keys = re.findall(r'^  \["(\w+)", "', page[page.index("const FIELDS = ["):page.index("const nLines")], re.M)
        groups = page[page.index("const GROUPS = ["):page.index("function fields(")]
        self.assertGreaterEqual(len(keys), 11)
        for k in keys + ["name"]:
            self.assertEqual(groups.count(f'"{k}"'), 1, k)  # in exactly one folded group, on both pages

    def test_page_settings_mcp_field_reads_and_writes_the_mcp_setting(self):
        import shutil
        if not shutil.which("node"):
            self.skipTest("node not installed")
        page = page_text()
        js = r"""
const made = [], mk = tag => made[made.push({ tag, attrs: {}, kids: [], _c: false, disabled: false, value: "",
  get checked() { return this._c; }, set checked(v) { if (v && this.attrs.type === "radio") made.forEach(r => { if (r.attrs.name === this.attrs.name) r._c = false; }); this._c = v; },
  setAttribute(k, v) { this.attrs[k] = v; if (k === "checked") this.checked = true; if (k === "disabled") this.disabled = true; if (k === "value") this.value = v; },
  append(...k) { this.kids.push(...k); }, replaceChildren(...k) { this.kids = k; }, setCustomValidity(m) { this.invalid = m; }, dispatchEvent(e) { this.sent = e.type; },
  querySelectorAll(sel) { return all(this).filter(e => e.tag === "input" && match(e, sel)); }, querySelector(sel) { return this.querySelectorAll(sel)[0] || null; } }) - 1];
const all = (e, out = []) => { for (const k of e.kids || []) if (k && typeof k !== "string") { out.push(k); all(k, out); } return out; };
const match = (e, sel) => sel.replace(":not(:disabled)", "[enabled]").split(/(?=\[|:)/).slice(1).every(p => p === ":checked" ? e.checked : p === "[enabled]" ? !e.disabled
  : p.startsWith("[type=") ? e.attrs.type === p.slice(6, -1) : p.startsWith("[value=") ? e.value === p.slice(7, -1) : true);
const document = { createElement: mk }, text = e => typeof e === "string" ? e : (e.kids || []).filter(Boolean).map(text).join(" ");
""" + page[page.index("function h("):page.index("\n}\n", page.index("function h(")) + 3] + page[page.index("const el = "):page.index("\n", page.index("const el = ")) + 1] \
    + page[page.index("const nLines"):page.index("\n", page.index("const nLines")) + 1] \
    + page[page.index("let mcpList = [];"):page.index("const setField = ")] + r"""
const GROUPS = [""" + re.search(r'^  (\["MCP servers".*\]),$', page, re.M).group(1) + r"""], sum = GROUPS[0][3];
mcpList = [{ name: "alpha", source: "user" }, { name: "beta", source: "project" }, { name: "claude.ai Docs", source: "claude.ai" }];
const f = mcpField("s-mcp", "Servers", "help"), w = f.kids[2], radio = v => w.querySelector(`input[value=${v}]`);
const rows = () => all(w).filter(e => e.attrs.type === "checkbox").map(e => [e.value, e.checked, e.disabled]);
const out = { start: [w.value, sum({ mcp: w.value })] };
w.value = "alpha\ngone"; out.only = [w.value, rows(), sum({ mcp: w.value }), text(w).includes("not found"), text(w).includes("only with All servers")];
w.value = "none"; out.none = [w.value, radio("none").checked, rows().filter(r => r[1]).length, sum({ mcp: w.value })];
radio("none").checked = false; radio("only").checked = true; radio("only").oninput(); out.picked = [w.value, sum({ mcp: w.value })];
w.querySelectorAll("input:checked").forEach(i => { if (i.attrs.type === "checkbox") i.checked = false; }); out.empty = w.value;
w.value = ""; out.all = [w.value, radio("all").checked];
// a stored order reads back unchanged after /api/mcp lists them the other way round, new picks go after
w.value = "beta\nalpha"; mcpList = [...mcpList].reverse(); w.value = w.value; out.order = w.value;
mcpList.push({ name: " ", source: "user" }, { name: "x-y", source: "local" }); w.value = w.value;
w.querySelectorAll("input").forEach(i => { if (i.value === "x-y") i.checked = true; }); out.added = w.value;
// a name the server would refuse (" " trims to "" = every server) is greyed out and never auto-checked
w.value = ""; radio("all").checked = false; radio("only").checked = true; radio("only").oninput(); out.bad = [w.value, rows().find(r => r[0] === " ")];
mcpList = []; const n = mcpField("n-mcp", "Servers", "help").kids[2]; n.value = "x"; out.newTeam = all(n).filter(e => e.attrs.type === "checkbox").map(e => e.value);
const add = n.kids[2]; add.value = "y, bad name\nz,x"; add.onchange(); out.typed = [n.value, add.value, n.kids[3].textContent, add.invalid, n.sent];
n.value = n.value; out.redrawn = [add.value, add.invalid];  // the /api/mcp list arriving redraws: refused text left keeps its error
add.value = "github"; add.onchange(); out.fixed = [n.value, add.invalid, n.kids[3].textContent];
console.log(JSON.stringify(out));
"""
        out = json.loads(subprocess.run(["node", "-e", js], capture_output=True, text=True, check=True).stdout)
        self.assertEqual(out["start"], ["", "all servers"])
        # a stored name /api/mcp no longer lists stays checked; claude.ai connectors can't be picked
        self.assertEqual(out["only"], ["alpha\ngone", [["alpha", True, False], ["gone", True, False], ["beta", False, False], ["claude.ai Docs", False, True]], "2 servers", True, True])
        self.assertEqual(out["none"], ["none", True, 0, "no servers"])
        self.assertEqual(out["picked"], ["alpha\nbeta", "2 servers"])  # Only these starts from every server it can pick
        self.assertEqual(out["empty"], "none")  # nothing checked must not read as "" (every server)
        self.assertEqual(out["all"], ["", True])
        self.assertEqual(out["newTeam"], ["x"])
        # typed names join the picks and the summary hears of it; what the rule refuses stays in the box, named, and blocks the form
        bad = "Not a server name: bad name. Use letters, digits, - and _ only."
        self.assertEqual(out["typed"], ["x\ny\nz", "bad name", bad, bad, "input"])
        self.assertEqual(out["redrawn"], ["bad name", bad])
        self.assertEqual(out["fixed"], ["x\ny\nz\ngithub", "", ""])
        self.assertEqual(out["order"], "beta\nalpha")
        self.assertEqual(out["added"], "beta\nalpha\nx-y")
        self.assertEqual(out["bad"], ["beta\nalpha\nx-y", [" ", False, True]])
        self.assertIn('api("/api/mcp", undefined, t)', page)

    def test_page_new_team_create_waits_for_a_pending_template(self):
        import shutil
        if not shutil.which("node"):
            self.skipTest("node not installed")
        page = page_text()
        code = page[page.index("let tplSeq = 0;"):page.index("});", page.index("let tplSeq = 0;")) + 3]
        js = """
const els = {}, $ = id => els[id] ??= { value: "", hidden: false, button: { disabled: false }, querySelector() { return this.button; }, selectedOptions: [{ hasAttribute: () => false }] };
const FIELDS = [["mcp"]], setField = (id, v) => { $(id).value = v ?? ""; }, refresh = () => {}, drawTplMembers = () => {}, disarm = () => {}, guard = f => f, held = [];
const lock = (on, ...ids) => ids.forEach(id => { $(id).querySelector(".primary").disabled = on; });
let tplMembers = null;
const api = url => new Promise(ok => held.push({ url, ok }));
""" + code + """
const tick = () => new Promise(r => setTimeout(r));
(async () => {
  const out = {};
  $("n-template").value = "a"; const a = $("n-template").onchange(); out.pending = $("new-form").button.disabled;
  $("n-template").value = "b"; const b = $("n-template").onchange();
  held[1].ok({ settings: { mcp: "none" }, members: null }); await b; out.b = [$("n-mcp").value, $("new-form").button.disabled];
  held[0].ok({ settings: { mcp: "" }, members: null }); await a; out.lateA = [$("n-mcp").value, $("new-form").button.disabled];
  console.log(JSON.stringify(out));
})();
"""
        out = json.loads(subprocess.run(["node", "-e", js], capture_output=True, text=True, check=True).stdout)
        # Create can't send the fields from before the pick; an older pick answering late changes nothing
        self.assertEqual(out, {"pending": True, "b": ["none", False], "lateA": ["none", False]})

    def test_page_new_team_marks_template_members_whose_cli_is_off(self):
        import shutil
        if not shutil.which("node"):
            self.skipTest("node not installed")
        page = page_text()
        code = page_model_names(page) + page[page.index("const cliOk = "):page.index("async function loadTemplates")] + 'tplMembers = [{ name: "c", cli: "codex" }, { name: "k", cli: "claude", model: "claude-opus-5-5" }];\n'
        js = """
const box = { kids: [], replaceChildren(...k) { this.kids = k; }, append(...k) { this.kids.push(...k); } }, $ = () => box;
const h = (tag, p, ...k) => k.flat().filter(x => x != null && x !== false).map(x => typeof x === "string" ? x : x.join ? x.join("") : x).join(""), el = (t, c, x) => x;
const permTag = () => "", first = r => r || "";
let cfg, modelList = { cli: {} };
""" + code + """
const out = [];
for (const c of [{ codex: { on: false }, claude: { on: true } }, { codex: { on: true, installed: false }, claude: { on: true, installed: true } }, { codex: { on: true } },
  { codex: { on: false }, claude: { on: false } }, { codex: { on: false }, claude: { on: true, installed: false } }, {}]) { cfg = c; drawTplMembers(); out.push(box.kids); }
console.log(JSON.stringify(out));
"""
        out = json.loads(subprocess.run(["node", "-e", js], capture_output=True, text=True, check=True).stdout)
        mark = "codex → Claude (off)"
        self.assertIn(mark, out[0][0]); self.assertNotIn("→", out[0][1])  # only the codex member
        self.assertIn("claude Opus 5.5", out[0][1])  # the name, not the id
        self.assertIn("codex → Claude (not installed)", out[1][0])  # on but its binary missing: new_team moves it too
        for o in out[2:]:  # codex on, both off or claude not installed (creation refused), config not loaded: no mark
            self.assertNotIn("→", "".join(o))
        # a config arriving after the template pick redraws the members; opening New team reloads it
        load = page[page.index("let cfgLast"):page.index("function hireClis")]
        js2 = js.split("const out = [];")[0] + "let effortList, cfgSent = 0, cfgLoad = 0;\nconst api = u => Promise.resolve(u === \"/api/config\" ? { codex: { on: false } } : {});\n" + load + """
cfg = {}; drawTplMembers(); const before = box.kids.join(""); loadCfg().then(() => console.log(JSON.stringify([before, box.kids.join("")])));
"""
        before, after = json.loads(subprocess.run(["node", "-e", js2], capture_output=True, text=True, check=True).stdout)
        self.assertNotIn("→", before); self.assertIn(mark, after)
        self.assertIn("poll(loadCfg)()", page[page.index("async function drawNewTeam"):page.index("let tplSeq")])

    def test_page_save_as_template_keeps_the_team_and_name_it_was_clicked_with(self):
        import shutil
        if not shutil.which("node"):
            self.skipTest("node not installed")
        page = page_text()
        code = page[page.index('$("tpl-form").onsubmit'):page.index('$("settings-form").onsubmit')]
        js = """
const els = {}, $ = id => els[id] ??= { value: "", textContent: "", querySelectorAll: () => [{ value: "ann" }] };
let team = "a", tplNames = [], job, sent; const guard = f => f, tplLabel = () => {};
const tplWrite = j => new Promise(r => { job = () => r(j()); }), api = (u, body, t) => (sent = [u, body, t], Promise.resolve({ name: body.name }));
""" + code + """
$("tpl-name").value = "kit"; const done = $("tpl-form").onsubmit({ preventDefault() {} });
team = "b"; $("tpl-name").value = "other"; job(); done.then(() => console.log(JSON.stringify(sent)));
"""
        out = json.loads(subprocess.run(["node", "-e", js], capture_output=True, text=True, check=True).stdout)
        self.assertEqual(out, ["/api/template-save", {"name": "kit", "members": ["ann"]}, "a"])

    def test_page_template_editor_builds_the_put_body_and_saves_one_at_a_time(self):
        import shutil
        if not shutil.which("node"):
            self.skipTest("node not installed")
        page = page_text()
        code = page[page.index("let tplList = []"):page.index("async function openTpl")]
        js = """
const els = {}, $ = id => els[id] ??= { value: "", hidden: true, textContent: "", children: [], querySelector: () => els.btn ??= { textContent: "" }, replaceChildren(...k) { this.children = k; }, append() {} };
const FIELDS = [["context"], ["repo"], ["base"], ["cap_usd"], ["sandbox"]], values = p => Object.fromEntries(FIELDS.map(([k]) => [k, $(p + k).value]));
const h = () => ({}), el = h, held = [], lists = [];
const api = (u, body) => new Promise((ok, no) => held.push({ u, body, ok, no })), poll = f => () => lists.push(1), location = { hash: "#/settings/templates/web-app" }, history = { replaceState: (_, __, u) => held.url = location.hash = u };
""" + code + """
const tick = () => new Promise(r => setTimeout(r));
const row = m => { const r = { querySelector: s => r.f[s.slice(8, -1)], f: {} };
  for (const [k, v] of Object.entries(m)) r.f[k] = k === "permanent" ? { checked: v } : { value: v }; return r; };
const save = () => { ed.next = tplBody(ed); if (!ed.busy) { const e = ed; e.busy = true; tplWrite(() => tplSave(e)); } };  // as the editor's onsubmit
(async () => {
  const out = {};
  $("e-context").value = "ctx"; $("e-repo").value = ""; $("e-base").value = ""; $("e-cap_usd").value = "5"; $("e-sandbox").value = "on"; $("e-name").value = " Web app ";
  $("e-mems").children = [row({ name: " dev ", role: "codes", cli: "codex", model: " o3 ", effort: "", groups: "a, b,,", permanent: true, icon: "" })];
  // settings the editor doesn't edit go back as loaded
  ed = { old: "web-app", settings: { repo: "~/r", base: "main", extra: "x", sandbox: "true" }, busy: false, next: null };
  out.body = tplBody(ed);
  // three Saves while the first is in flight: two puts, the second with the latest state and the name the first gave
  save(); await tick(); $("e-context").value = "v2"; save(); $("e-context").value = "v3"; save(); await tick();
  out.inFlight = held.length;
  held.shift().ok({ name: "web-app-2" }); await tick(); out.midUrl = held.url;  // the rename shows at once, while the next save waits
  out.second = [held.length, held[0].body.settings.context, held[0].body.old_name];
  held.shift().ok({ name: "web-app-2" }); await tick(); out.done = [held.length, ed.busy, lists.length, els.btn.textContent, $("tpl-title").textContent, held.url];
  // a new one: no old_name; a refused save shows the server's error
  ed = { old: null, settings: {}, busy: false, next: null }; save(); await tick(); out.fresh = "old_name" in held[0].body;
  held.shift().no(new Error("a template named web-app already exists")); await tick(); out.err = $("tpl-err").textContent;
  // switching editors while a write runs: the answer touches only its own editor, the list still refreshes
  const a = ed; save(); await tick(); $("tpl-err").textContent = ""; ed = { old: "bravo", settings: {}, busy: false, next: null }; els.btn.textContent = "";
  held.shift().ok({ name: "alpha" }); await tick(); out.switched = [a.old, ed.old, els.btn.textContent, $("tpl-err").textContent, lists.length];
  // reopened while an old save is in flight: the new editor's save waits for it, so the newer text lands last
  ed = { old: "bravo", settings: {}, busy: false, next: null }; $("e-context").value = "old"; save();
  ed = { old: "bravo", settings: {}, busy: false, next: null }; $("e-context").value = "new"; save(); await tick();
  out.reopen = [held.length]; held.shift().ok({ name: "bravo" }); await tick(); out.reopen.push(held.length, held[0].body.settings.context); held.shift().ok({ name: "bravo" }); await tick();
  // a list load answering after a newer one is dropped
  drawTplList(); drawTplList(); const [l1, l2] = held.splice(0); l2.ok([{ name: "new", members: 0 }]); await tick(); l1.ok([{ name: "old", members: 0 }]); await tick();
  out.list = tplList.map(t => t.name);
  // a save answering after the human left that editor's URL leaves the URL and heading alone
  ed = { old: "carol", settings: {}, busy: false, next: null }; location.hash = "#/settings/templates/carol"; $("tpl-title").textContent = "carol"; save(); await tick();
  location.hash = "#/"; held.shift().ok({ name: "carol-2" }); await tick(); out.left = [location.hash, $("tpl-title").textContent, ed.old];
  console.log(JSON.stringify(out));
})();
"""
        out = json.loads(subprocess.run(["node", "-e", js], capture_output=True, text=True, check=True).stdout)
        self.assertEqual(out["body"], {"name": "Web app", "settings": {"repo": "~/r", "base": "main", "extra": "x", "sandbox": "on", "context": "ctx", "cap_usd": "5"},
                                       "members": [{"name": "dev", "role": "codes", "cli": "codex", "model": "o3", "effort": "", "groups": ["a", "b"], "permanent": True, "icon": ""}]})
        self.assertEqual(out["inFlight"], 1)
        self.assertEqual(out["second"], [1, "v3", "web-app-2"])
        self.assertEqual(out["done"], [0, False, 2, "Saved", "web-app-2", "#/settings/templates/web-app-2"])
        self.assertEqual(out["midUrl"], "#/settings/templates/web-app-2")
        self.assertEqual(out["left"], ["#/", "carol", "carol-2"])  # the header and the route follow a rename
        self.assertEqual([out["fresh"], out["err"]], [False, "a template named web-app already exists"])
        self.assertEqual(out["switched"], ["alpha", "bravo", "", "", 3])
        self.assertEqual(out["reopen"], [1, 1, "new"])
        self.assertEqual(out["list"], ["new"])
        # every template write on the page shares the queue, and opening one loads what the queued writes leave
        self.assertIn('tplWrite(() => api("/api/template-save"', page)
        self.assertIn('tplWrite(() => api("/api/template-delete"', page)
        self.assertIn("await tplQ.catch(() => {});", page[page.index("async function openTpl"):])
        self.assertIn('$("new-form").reset(); setField("n-mcp", "");', page)
        # templates are all alike now: no starter flag, Delete for every one
        self.assertNotIn("starter", page)
        self.assertIn('$("tpl-del").hidden = !name;', page)

    def test_page_team_head_of_an_unreadable_team_shows_only_the_name_and_a_muted_fact(self):
        page = page_text()
        facts = page[page.index("function drawFacts"):page.index("function drawTeamHead")]
        head = page[page.index("function drawTeamHead"):]
        head = head[:head.index("\n}\n")]
        self.assertIn('t.unreadable ? [el("span", "muted", "unreadable files")]', facts)
        self.assertIn('$("dzone").hidden = old || !!t.unreadable', head)
        self.assertIn("#v-team.unreadable", page)  # hides Hire like an archived team

    def test_page_missing_team_hides_every_panel(self):
        page = page_text()
        head = page[page.index("function drawTeamHead"):]
        # before the early return, so it is also removed when a real team is drawn again; no values of the last team, nothing to save
        self.assertIn('$("v-team").classList.toggle("missing", !!over && !t)', head[:head.index("if (!t)")])
        self.assertIn("#v-team.missing > [data-panel], #v-team.missing :is(#t-back, #t-gear) { display: none !important; }", page)

    def test_page_settings_loads_keep_to_their_team_and_keep_unsaved_edits(self):
        import shutil
        if not shutil.which("node"):
            self.skipTest("node not installed")
        page = page_text()
        schedules = page[page.index("let setFor = null;"):page.index("let tplMembers = null;")]
        groups = page[page.index("const mgDrafts = "):page.index('$("mg-new").onsubmit')]
        js = """
const els = {}, $ = id => els[id] ??= { value: "", button: { disabled: false }, querySelector() { return this.button; }, querySelectorAll: () => [], reset() {}, replaceChildren(...k) { this.kids = k; } };
const resets = { "settings-form": ["s-context", "s-name"], "mg-new": [] };
for (const [f, ids] of Object.entries(resets)) $(f).reset = () => ids.forEach(i => $(i).value = "");
const values = () => ({ context: $("s-context").value }), setField = (id, v) => { $(id).value = v ?? ""; }, FIELDS = [["context"]];
const refresh = () => {}, tplLabel = () => {}, mgSum = {}, members = [], h = (tag, p, ...k) => k, el = h, permTag = () => "", guard = f => f, poll = f => f, loadOverview = () => {};
const mgForm = g => "new " + g.name, mgMembers = () => "", mgCount = () => {}, held = [];
let team = "a", tplNames = [], mcpList = [];
const api = (url, body, t) => new Promise((ok, no) => held.push({ url, t, ok, no }));
""" + groups + schedules + """
const tick = () => new Promise(r => setTimeout(r));
const answer = async (url, data, t) => { const i = held.findIndex(x => x.url === url && (!t || x.t === t)); held.splice(i, 1)[0].ok(data); await tick(); };
const load = async (ctx) => { await answer("/api/settings", { context: ctx, name: "N" }); };
const state = () => [$("s-context").value, $("settings-form").button.disabled, $("tpl-form").button.disabled];
(async () => {
  const out = {};
  held.length = 0; fillSettings(); await tick(); await load("a1");
  out.beforeTemplates = state();
  await answer("/api/templates", []); await answer("/api/members", [{ name: "dev", display: "Dev", state: "active" }]); await answer("/api/mcp", [{ name: "a-server" }]);
  out.filled = [...state(), $("tpl-members").kids.length];
  // same team again: an edited field stays, an untouched one is refilled
  $("s-context").value = "typed"; held.length = 0; fillSettings(); await tick(); await load("a2");
  out.edited = [$("s-context").value, $("s-name").value];
  // a -> b: b's form is empty and locked, a late a reply changes nothing
  held.length = 0; team = "b"; fillSettings(); await tick(); out.loading = [...state(), mcpList.length];
  const oldB = held.splice(0);
  // b -> a -> b: the older b load answers after the newer one filled and the user typed
  team = "a"; fillSettings(); await tick(); held.length = 0;
  team = "b"; fillSettings(); await tick(); await load("b-new"); $("s-context").value = "b typed";
  held.length = 0; held.push(...oldB.filter(x => x.url === "/api/settings")); await answer("/api/settings", { context: "old b" });
  out.older = [$("s-context").value, held.some(x => x.url === "/api/settings")];
  // templates failing: the template form stays locked
  held.length = 0; team = "c"; fillSettings().catch(() => {}); await tick(); await load("c");
  held.find(x => x.url === "/api/templates").no(new Error("x")); await tick(); out.noTemplates = state();
  // groups: a box with unsaved text survives a refill
  const box = { dataset: { group: "g" }, querySelector: s => s === "textarea" ? { value: "draft", defaultValue: "saved" } : {} };
  $("mg-list").querySelectorAll = () => [box]; held.length = 0; fillMemberGroups(() => false); await tick();
  await answer("/api/groups", [{ name: "g" }, { name: "other" }]);
  out.groups = $("mg-list").kids.map(k => k === box ? "kept" : k);
  console.log(JSON.stringify(out));
})();
"""
        out = json.loads(subprocess.run(["node", "-e", js], capture_output=True, text=True, check=True).stdout)
        self.assertEqual(out, {"beforeTemplates": ["a1", False, True], "filled": ["a1", False, False, 1], "edited": ["typed", "N"],
                               "loading": ["", True, True, 0], "older": ["b typed", False], "noTemplates": ["c", False, True],
                               "groups": ["kept", "new other"]})

    def test_page_edit_automation_picks_its_team(self):
        import shutil
        if not shutil.which("node"):
            self.skipTest("node not installed")
        page = page_text()
        code = page[page.index("function autoName"):page.index("\n}\n", page.index("function openAutomation")) + 3]
        js = """
let autoBox, team = null, calls = [], fail = false, drawn = 0, made = [], sent = [], topics = [], held = null;
const topic = (id, name, closed = null) => ({id, name, closed});
const server = {a: [{name: "rita", topics: [topic("t1", "Nightly"), topic("t2", "Old", "2026-12-01")]}, {name: "lead", topics: []}], constructor: [{name: "rita", topics: [topic("c1", "Own")]}]};
const h = (tag, a, ...kids) => {
  const n = {tag, a: a || {}, kids: kids.flat(Infinity).filter(Boolean), value: "", isConnected: true, append() {}, focus() {}, showModal() {}, close() { this.closed = true; }, replaceChildren(...k) { this.kids = k; }};
  if (tag === "select") {  // as a real one: only a listed value sticks, a refill selects the first
    let v = n.kids[0]?.a.value ?? "";
    Object.defineProperty(n, "value", {get: () => v, set: x => v = n.kids.some(o => o.a.value === x) ? x : ""});
    n.replaceChildren = (...k) => { n.kids = k; v = k[0]?.a.value ?? ""; };
  }
  made.push(n); return n;
};
const el = (tag, cls, text) => h(tag, {class: cls}, text), first = s => s.split("\\n")[0], document = {body: {append() {}}}, page_ = {}, $ = () => page_;
const T = (id, ...m) => ({id, name: id, members: m.map(name => ({name, display: name}))});
const teams = [T("a", "lead", "rita"), T("b", "lead", "rita"), T("c", "lead", "bob"), T("constructor", "lead", "rita")], teamOf = id => teams.find(t => t.id === id);
const api = async (url, body, t) => {
  if (!body) { const now = structuredClone(server[t] ?? []); return held ? new Promise((res, rej) => held.push({answer: () => res(now), rej})) : now; }  // held: answered later, as the server was then
  if (url === "/api/topic") { topics.push([body.member, body.name, t]); const id = `t${2 + topics.length}`; server[t][0].topics.push(topic(id, body.name)); return {id}; }
  calls.push([url.slice(14), t, body.to]); sent.push(body.topic); if (fail) throw new Error("no"); };
const drawAutomations = async () => drawn++;
""" + code + """
const open = x => { made = []; autoBox = null; calls = []; drawn = 0; openAutomation(teams, {id: "1", team: "a", to: "rita", at: "09:00", days: "daily", text: "go", error: null, ...x});
  const [tsel, msel, , tps] = made.filter(n => n.tag === "select"), form = made.find(n => n.tag === "form"), err = made.find(n => n.a.class === "autoerr");
  return {tsel, msel, tps, err, form, save: made.find(n => n.tag === "button" && n.a.class === "primary"), opts: () => tps.kids.map(o => o.textContent ?? o.kids[0]), pick: v => { tps.value = v; tps.onchange(); }, box: autoBox, go: t => { tsel.value = t; tsel.onchange(); }, submit: () => form.onsubmit({preventDefault() {}}), picked: () => [tsel.value, msel.value]}; };
(async () => {
  const out = [];
  let d = open(); out.push([d.tsel.a.disabled ?? false, d.tsel.a.required, d.msel.a.required, d.picked()]);
  d.go("c"); const other = d.msel.value; d.go("b"); out.push([other, d.msel.value]);  // not there: the first; back where there is one: kept
  d.go("a"); await d.submit(); out.push(calls);
  d = open(); d.go("b"); await d.submit(); out.push([calls, d.box.closed, drawn]);
  fail = true; d = open(); d.go("b"); await d.submit(); out.push([d.err.textContent, !!d.box.closed]); fail = false;
  // a team that isn't live, or a fired member: nothing is picked for the human, and the reason shows
  d = open({team: "gone", error: "no team named gone"}); out.push([d.picked(), d.err.textContent]); d.go("b"); out.push(d.picked());
  out.push(open({to: "olga"}).picked());
  // the answer to a Save arrives after its dialog is gone (closed, or another one open): that one stays, the list still redraws
  d = open(); d.form.isConnected = false; await d.submit(); out.push([!!d.box.closed, drawn]);
  fail = true; d = open(); d.form.isConnected = false; await d.submit(); out.push([d.err.textContent, page_.textContent]);
  // the Topic field
  const wait = () => new Promise(setImmediate), tp = [];
  fail = false; sent = []; d = open({topic: "t1"}); tp.push([d.tps.value, d.opts()]); await d.submit(); tp.push(sent.splice(0));  // saved before the names came: kept
  d = open({topic: "t1"}); await wait(); tp.push([d.tps.value, d.opts()]);  // a closed one isn't offered
  d.msel.value = "lead"; d.msel.onchange(); await d.submit(); tp.push([d.opts(), sent.splice(0)]);  // another member's: none
  d = open({topic: "t1"}); await wait(); d.pick(""); await d.submit(); tp.push(sent.splice(0));
  d = open({topic: "t2"}); await wait(); tp.push([d.tps.value, d.opts()]);  // the kept one stays, closed or not
  d = open({name: "Night check"}); await wait(); d.pick("new"); fail = true; await d.submit(); await wait(); fail = false; await d.submit();
  tp.push([topics.slice(), sent.splice(0), d.tps.value]);  // the save failed: the retry uses the topic already made
  d = open({text: " "}); await wait(); d.pick("new"); await d.submit(); tp.push([topics.length, sent.slice(), d.err.textContent]);
  // a saved topic the chat hasn't got stays picked, so another edit can't move the automation to All
  d = open({topic: "gone1"}); await wait(); tp.push([d.tps.value, d.opts().slice(0, 2)]); await d.submit();
  d.go("b"); await wait(); tp.push([sent.splice(0), d.tps.value]);  // another team is another chat
  d = open(); d.go("constructor"); await wait(); tp.push(d.opts());
  // a second submit while the first is on its way does nothing; after a failure Save works again
  d = open(); await wait(); d.pick("new"); const two = [d.submit(), d.submit()], off = d.save.disabled; await Promise.all(two);
  tp.push([off, d.save.disabled, topics.length, sent.splice(0).length]);
  // names asked for before the topic was made come in late: they don't unpick it, before the fresh ones or after
  const late_ = [];
  for (const order of [[0, 1], [1, 0]]) {
    held = []; d = open({name: "Slow"}); d.pick("new"); fail = true; await d.submit(); fail = false;
    const made_ = sent.splice(0)[0], got_ = [];
    for (const i of order) { held[i].answer(); await wait(); got_.push(d.tps.value === made_); }
    held = null; await d.submit(); late_.push([got_, sent.splice(0)[0] === made_, d.opts().includes("Slow")]);
  }
  tp.push(late_);
  // the member changed while the topic was being made: the next save makes one in the new chat
  d = open(); await wait(); d.pick("new"); fail = true; const moving = d.submit(); d.msel.value = "lead"; d.msel.onchange(); await moving; fail = false; tp.push(d.tps.value);
  // a load that fails says so only while its team is the one picked
  held = []; d = open(); d.go("b"); held[0].rej(new Error("boom")); await wait(); const stale_ = d.err.textContent;
  d = open(); held[2].rej(new Error("boom")); await wait(); const shown = d.err.textContent; d.go("b"); tp.push([stale_, shown, d.err.textContent]); held = null;
  console.log(JSON.stringify([out, tp]));
})();"""
        out, tp = json.loads(subprocess.run(["node", "-e", js], capture_output=True, text=True, check=True).stdout)
        early, early_sent, loaded, other, none, closed, new, empty, missing, moved_off, own, twice, slow, moved_on, load_errors = tp
        self.assertEqual(missing, ["gone1", ["No topic", "Missing topic"]])
        self.assertEqual(moved_off, [["gone1"], ""])
        self.assertIn("Own", own)
        self.assertEqual(twice, [True, False, 2, 1])
        self.assertEqual(slow, [[[True, True], True, True]] * 2)
        self.assertEqual(moved_on, "new")
        self.assertEqual(load_errors, ["", "Could not load topics: boom", ""])
        self.assertEqual(early, ["t1", ["No topic", "Loading…", "New topic: go"]])
        self.assertEqual(early_sent, ["t1"])
        self.assertEqual(loaded, ["t1", ["No topic", "Nightly", "New topic: go"]])
        self.assertEqual(other, [["No topic", "New topic: go"], [""]])
        self.assertEqual(none, [""])
        self.assertEqual(closed, ["t2", ["No topic", "Nightly", "Old (closed)", "New topic: go"]])
        self.assertEqual(new, [[["rita", "Night check", "a"]], ["t3", "t3"], "t3"])
        self.assertEqual(empty, [1, [], "empty message"])
        enabled, members, same, moved, failed, gone, then, fired, late, late_failed = out
        self.assertEqual((late, late_failed), ([False, 1], ["", "Automation not saved: no"]))
        self.assertEqual(enabled, [False, True, True, ["a", "rita"]])
        self.assertEqual(members, ["lead", "rita"])
        self.assertEqual(same, [["edit", "a", "rita"]])
        self.assertEqual(moved, [[["edit", "b", "rita"]], True, 1])  # the picked team goes as `team` (api's third argument)
        self.assertEqual(failed, ["no", False])
        self.assertEqual(gone, [["", ""], "no team named gone"])
        self.assertEqual(then, ["b", "rita"])
        self.assertEqual(fired, ["a", ""])

    def test_page_live_lanes_bars_and_states(self):
        import shutil
        if not shutil.which("node"):
            self.skipTest("node not installed")
        page = page_text()
        for part in ('href="#/live"', '["Live", "#/live"]', "[loadLive, 3000]", "/api/live?since=60", "drawLive();  // who is stuck"):
            self.assertIn(part, page)
        cut = lambda a, b: page[page.index(a):page.index(b, page.index(a))]
        js = """
const needsOf = s => (/Needs you: (.*)/.exec(s || "") || [])[1] || "";
const span = () => "5 min";
""" + cut("function lvScale", "function lvBar") + """
const out = {};
const at = u => ({ start: u[0], end: u[1] }), id = t => t;
out.spans = [[[10, 40], [50, 50.1], [50.2, 50.3], [99.9, null]], [[null, 20], [60, null]]].map(l => lvSpans(l.map(at), id, 100, 2));
out.spans = out.spans.map(l => l.map(s => s.map(n => Math.round(n * 10) / 10)));
const X = lvScale({ since: "2026-12-13T13:00:00+00:00", now: "2026-12-13T14:00:00+00:00" });
out.x = ["2026-12-13T12:00:00+00:00", "2026-12-13T13:00:00+00:00", "2026-12-13T14:00:00+00:00", "2026-12-13T15:00:00+00:00"].map(t => Math.round(X(t)));
out.turns = [{ from: "you", text: "go", end: "x", outcome: "done" }, { from: "you", text: "[schedule] daily", end: "x", outcome: "failed" }, { from: "lead", text: null, end: null }].map(lvTurn);
const m = (o) => ({ name: "rita", state: "idle", queued: 0, status: "", ...o });
out.states = [m({}), m({ state: "working", since: { ts: 1 }, queued: 1 }), m({ state: "blocked", status: "blocked: no key" }), m({ state: "queued", queued: 2 }),
  m({ name: "lead", state: "done", status_text: "Needs you: pick one" }), m({ name: "lead", state: "working", status_text: "Needs you: pick one" })].map(lvState);
out.answered = [{ from: "lead", end: "x", outcome: "done", to_you: true }, { from: "you", end: "x", outcome: "failed", to_you: true }, { from: "you", end: null, to_you: true }].map(u => lvTurn(u).cls);
console.log(JSON.stringify(out));
"""
        r = subprocess.run(["node", "-e", js], capture_output=True, text=True)
        self.assertEqual(r.returncode, 0, r.stderr)
        out = json.loads(r.stdout)
        self.assertEqual(out["x"], [0, 0, 96, 100])
        # short turns grow leftward to the minimum, never over the next one or past now (100)
        self.assertEqual(out["spans"], [[[10, 30], [46.3, 2], [48.3, 2], [98, 2]], [[0, 20], [60, 40]]])
        self.assertEqual([(u["from"], u["text"], u["cls"]) for u in out["turns"]],
                         [("you", "go", "tb you"), ("automation", "daily", "tb failed auto"), ("lead", "", "tb working")])
        self.assertEqual([(s["st"], s["kind"], s["note"]) for s in out["states"]],
                         [("idle", "", ""), ("working", "", "5 min"), ("blocked", "blocked", "blocked"), ("queued", "queued", "2 queued"),
                          ("needs", "needs", "needs you"), ("needs", "", "needs you")])
        self.assertEqual(out["states"][3]["text"], "2 messages wait")
        # the end mark: a finished turn whose answer went to you; not a failed or a running one
        self.assertEqual(out["answered"], ["tb foryou", "tb failed you", "tb working you"])

    def test_page_live_now_cells(self):
        import shutil
        if not shutil.which("node"):
            self.skipTest("node not installed")
        page = page_text()
        cut = lambda a, b: page[page.index(a):page.index(b, page.index(a))]
        js = """
const span = ts => "span:" + ts, ago = ts => "ago:" + ts, spendUnknown = () => false;
const needsOf = s => (/Needs you: (.*)/.exec(s || "") || [])[1] || "";
const first = s => (s || "").split("\\n")[0], compacting = m => m?.compacting, stalled = o => o?.stuck ? { textContent: "no step for 12 min" } : null;
const doneIn = p => p.filter(i => i.status === "completed").length;
const h = (tag, p, ...kids) => ({ tag, p: p || {}, kids: kids.flat(Infinity).filter(k => k != null && k !== false && k !== "") }), el = (tag, cls, text) => h(tag, { class: cls }, text);
""" + cut("function lvTurn", "// a long name keeps its end") + """
const running = { start: "s1", end: null, from: "lead", text: "[schedule] Fix the form" };
const mine = { start: "2026-12-13T13:00:00+00:00", end: "2026-12-13T13:05:00+00:00", from: "you", text: "go", outcome: "done", to_you: true };
const answer = (min, text) => ({ state: "done", answer: { ts: `2026-12-13T13:${min}:00+00:00`, text } });
const cell = (om, turns = [], fired, o = {}) => {
  const m = { name: "rita", turns, fired }, om2 = om && { name: "rita", state: "idle", queued: 0, status: "", ...om };
  const s = om2 ? lvState(om2) : { st: "idle" }, c = lvCell({ id: "web" }, { m, om: om2, s, kind: lvKind(m, s) }, o);
  const text = n => typeof n === "string" ? n : n.kids.map(text).join("");
  return [c.p.class, c.kids.map(line => line.kids.map(text)), c.p.title];
};
const plan = [{ status: "completed" }, { status: "pending" }];
console.log(JSON.stringify([
  cell({ state: "working", since: { ts: "t0", text: "old" }, step: "Bash: npm test", plan, queued: 2 }, [running]),
  cell({ state: "done" }, [running]),  // the turn is ahead of the overview
  cell({ state: "working", since: { ts: "t0", text: "Do it\\nlater" }, compacting: "2026-12-13T14:00:00+00:00", plan }, [mine]),
  cell({ state: "working", stuck: true, step: "Bash: sleep" }, [running]),
  cell({ name: "lead", state: "done", status_text: "Needs you: pick one", status_ts: "t1" }),
  cell({ state: "blocked", status: "blocked: no key", status_ts: "t2" }),
  cell({ state: "failed", error: { ts: "t3", text: "turn failed\\nboom" } }),
  cell({ state: "queued", queued: 2 }, [], false, { over: "$5 of $5" }),
  cell({ state: "queued", queued: 1 }),
  cell(answer("04", "**All** `green`\\nmore"), [mine]),
  cell(answer("09", "to a peer"), [mine]),  // a later answer than the marked turn's
  cell(answer("04", "src/**/test and **/*.js, `a ** b`: **ok**"), [mine]),
  cell({ state: "done", status: "done: shipped", status_ts: "t4" }, [{ ...mine, to_you: false }]),
  cell({ state: "idle", status: "working: old" }),
  cell(null, [], true),
]));
"""
        r = subprocess.run(["node", "-e", js], capture_output=True, text=True)
        self.assertEqual(r.returncode, 0, r.stderr)
        work, quiet, end = "nw", "nw quiet", "ago:2026-12-13T13:05:00+00:00"
        self.assertEqual(json.loads(r.stdout), [
            [work, [["Fix the form", "span:s1"], ["Bash: npm test", "plan 1/2", "2 queued"]], "Fix the form\nBash: npm test"],
            [work, [["Fix the form", "span:s1"]], "Fix the form"],
            [work, [["Do it", "span:t0"], ["compacting context, span:2026-12-13T14:00:00+00:00"]], "Do it\ncompacting context, span:2026-12-13T14:00:00+00:00"],
            [work, [["Fix the form", "span:s1"], ["no step for 12 min"]], "Fix the form\nno step for 12 min"],
            [work, [["pick one", "span:t1"], ["needs you"]], "pick one\nneeds you"],
            [work, [["no key", "span:t2"], ["blocked"]], "blocked: no key\nblocked"],
            [work, [["turn failed", "ago:t3"], ["failed"]], "turn failed\nboom\nfailed"],
            [work, [["2 messages wait"], ["spend cap reached"]], "2 messages wait\nspend cap reached"],
            [work, [["1 message waits"]], "1 message waits"],
            [work, [["All green", end], ["answer for you"]], "**All** `green`\nmore\nanswer for you"],
            [work, [["go", end], ["answer for you"]], "go\nanswer for you"],
            [work, [["src/**/test and **/*.js, a ** b: ok", end], ["answer for you"]], "src/**/test and **/*.js, `a ** b`: **ok**\nanswer for you"],
            [quiet, [["shipped", "ago:t4"]], "done: shipped"],
            [quiet, [["idle"]], "idle"],
            [quiet, [["fired"]], "fired"],
        ])

    def test_page_live_shows_active_members_and_filters(self):
        import shutil
        if not shutil.which("node"):
            self.skipTest("node not installed")
        page = page_text()
        cut = lambda a, b: page[page.index(a):page.index(b, page.index(a))]
        js = """
const view = "live", span = () => "", ago = () => "", time = () => "19:59", st = s => ({ p: { st: s }, kids: [] }), spin = () => "", spendUnknown = () => false;
const first = s => (s || "").split("\\n")[0], compacting = () => null, stalled = () => null, doneIn = () => 0;
const needsOf = s => (/Needs you: (.*)/.exec(s || "") || [])[1] || "";
const order = { folders: [], teams: [] }, ARCH = " Archived";
const allTeams = () => [], teamName = t => t.name, unchanged = () => false, keepFocus = (box, redraw) => redraw(), openTurn = () => {};
const h = (tag, p, ...kids) => ({ tag, p: p || {}, kids: kids.flat(Infinity) }), el = (tag, cls, text) => h(tag, { class: cls }, text);
const document = { createElementNS: (ns, tag) => ({ tag, a: {}, setAttribute(k, v) { this.a[k] = v; }, append(...k) { this.sub = k; } }), addEventListener() {} };
const boxes = {}, $ = id => boxes[id] ||= { dataset: {}, clientWidth: 800, sets: 0, replaceChildren(...k) { this.kids = k; this.sets++; }, addEventListener() {}, contains: () => false, querySelectorAll: () => [] };
const mem = (name, state, more) => ({ name, display: name, state, queued: 0, status: "", ...more });
const over = { teams: [
  { id: "web", name: "Web", folder: "Shop", members: [mem("lead", "done", { status_text: "Needs you: pick" }), mem("Integration tests 2", "blocked"), mem("docs", "done"), mem("ux", "idle")] },
  { id: "api", name: "API", members: [mem("lead", "idle"), mem("server", "working"), mem("qa", "failed"), mem("db", "queued", { queued: 1 })] }] };
""" + line_of(page, "const ordAt =") + cut("function byFolder", "// Drag and drop") + cut("let liveData", "async function loadLive") + cut("function lvScale", "// The card of a bar") + """
liveData = { since: "2026-12-13T13:00:00+00:00", now: "2026-12-13T14:00:00+00:00", messages: [],
  teams: over.teams.map(t => ({ id: t.id, name: t.name, members: t.members.map(m => ({ name: m.name, display: m.display, turns: [] })) })) };
const text = n => typeof n === "string" ? n : (n?.kids || []).map(text).join("");
const all = (n, f) => n?.kids ? [...f(n) ? [n] : [], ...n.kids.flatMap(k => all(k, f))] : [];
const tl = () => $("lv-tl").kids[0];
const rows = () => all(tl(), n => n.p.class === "lv-name" || n.p.class === "lv-row lv-grp" || n.p["data-k"]?.startsWith("li:")).filter(n => n.p.class !== "lv-row lv-grp")
  .map(n => n.p.href ? n.p.href.split("/").slice(2).filter(x => x !== "chat").join("/") : n.p["data-k"] ? `${n.p["data-k"]} ${text(n)} ${n.p["aria-expanded"]}` : null).filter(Boolean);
const counts = () => $("lv-stuck").kids.filter(n => n.p.class === "lv-count");
const press = k => counts().find(n => n.p["data-k"] === `n:${k}`).p.onclick();
const out = {};
const sums = () => all(tl(), n => n.p.class === "lv-row lv-grp").map(g => g.kids[1]).map(c => all(c, n => n.p.class === "nw-n").map(n => n.p.title));
const snap = key => out[key] = { axis: tl().p.class === "empty" ? text(tl()) : text(tl().kids[1].kids[0]), rows: rows(), counts: counts().map(n => text(n) + (n.p["aria-pressed"] === "true" ? "*" : "")) };
drawLive(); snap("first");
out.sums = sums();
out.head = text(tl().kids[1].kids[1]);
out.long = all(tl(), n => n.p.class === "lv-nm").map(n => n.kids.map(text)).find(k => k.length > 1);
const db = liveData.teams[1].members[3], lane = () => all(tl(), n => n.p.class === "lv-row" && n.kids[0].p["data-k"] === "ln:api/db")[0];
db.turns = [{ start: "2026-12-13T13:59:00+00:00", end: null }]; drawLive(); snap("caughtUp");  // runs by the turns, still queued in the older overview
out.db = [lane().kids[0].p["aria-label"], lane().kids[0].kids[0].p.st, all(lane(), n => n.p.class?.startsWith("sp ")).length];
db.turns = []; drawLive();
out.dbQueued = [lane().kids[0].p["aria-label"], lane().kids[0].kids[0].p.st, all(lane(), n => n.p.class?.startsWith("sp ")).map(n => n.p.class)];
const ux = liveData.teams[0].members[3];  // running by the turns, still idle in the older overview
ux.turns = [{ start: "2026-12-13T13:59:00+00:00", end: null }]; drawLive(); snap("running"); ux.turns = []; drawLive();
all(tl(), n => n.p["data-k"] === "li:web")[0].p.onclick(); snap("open");
$("lv-all").onchange({ target: { checked: true } }); snap("all");
$("lv-all").onchange({ target: { checked: false } });
press("blocked"); snap("blocked");
over.teams[0].members[1].state = "done"; drawLive(); snap("gone");  // the filtered state is over: the count stays, to clear it
press("blocked"); snap("cleared");
out.options = all($("lv-team").kids[1], n => true).map(n => n.p.label || n.p.value);
$("lv-team").onchange({ target: { value: "f:Shop" } }); snap("folder");
over.teams[0].folder = "Old"; drawLive(); snap("moved");  // the picked folder is gone: all teams again
// arrows, from the sender's lane in its own team (from_team); one with an end that has no lane (api's lead is folded) isn't drawn
const msg = (from, to, team, from_team) => ({ from, to, team, ...from_team && { from_team }, t: "2026-12-13T13:30:00+00:00" });
liveData.messages = [msg("Integration tests 2", "server", "api", "web"), msg("server", "lead", "web", "api"), msg("lead", "Integration tests 2", "web"),
  msg("lead", "lead", "web", "gone"), msg("lead", "server", "web", "api")];
drawLive();
out.arrows = all(tl(), n => n.p.class === "lv-layer")[0].kids.find(k => k.tag === "svg").sub[0].sub.map(g => [g.a["data-from"], g.a["data-to"]]);
console.log(JSON.stringify(out));
"""
        r = subprocess.run(["node", "-e", js], capture_output=True, text=True)
        self.assertEqual(r.returncode, 0, r.stderr)
        out = json.loads(r.stdout)
        # only those working, queued, blocked, failed or needing you; the rest behind one row per team. No folder comes first.
        self.assertEqual(out["sums"], [["1 needs you", "1 blocked"], ["1 working", "1 failed", "1 queued"]])
        self.assertEqual(out["head"], "Now 19:59")
        self.assertEqual(out["first"], {"axis": "5 of 8 members", "counts": ["1 needs you", "1 blocked", "1 failed", "1 queued"],
                                        "rows": ["web/lead", "web/Integration tests 2", "li:web ▸2 idle false", "api/server", "api/qa", "api/db", "li:api ▸1 idle false"]})
        self.assertEqual(out["long"], ["Integration t", "ests 2"])  # the end stays readable
        # one state per member: the counts, the glyph and the hatched span follow the turn that is already running
        self.assertEqual(out["caughtUp"]["counts"], ["1 needs you", "1 blocked", "1 failed"])
        self.assertEqual(out["db"], ["db, working", "working", 0])
        self.assertEqual(out["dbQueued"], ["db, queued, 1 queued", "queued", ["sp queued"]])
        self.assertEqual(out["running"]["rows"][:4], ["web/lead", "web/Integration tests 2", "web/ux", "li:web ▸1 idle false"])
        self.assertEqual(out["open"]["rows"][:5], ["web/lead", "web/Integration tests 2", "li:web ▾2 idle true", "web/docs", "web/ux"])
        self.assertEqual((out["all"]["axis"], len(out["all"]["rows"])), ("8 members", 8))
        self.assertEqual((out["blocked"]["rows"], out["blocked"]["counts"][1]), (["web/Integration tests 2"], "1 blocked*"))
        self.assertEqual((out["gone"]["counts"], out["gone"]["axis"]), (["1 needs you", "0 blocked*", "1 failed", "1 queued"], "No members match."))
        self.assertEqual((out["cleared"]["counts"], out["cleared"]["axis"]), (["1 needs you", "1 failed", "1 queued"], "7 of 8 members"))  # web's fold is still open
        self.assertEqual(out["options"], ["Folders", "f:Shop"])
        self.assertEqual((out["folder"]["axis"], out["folder"]["rows"][0]), ("4 members", "web/lead"))
        self.assertEqual(out["moved"]["axis"], "7 of 8 members")
        self.assertEqual(out["arrows"], [["web/Integration tests 2", "api/server"], ["api/server", "web/lead"], ["web/lead", "web/Integration tests 2"]])

    def test_page_live_arrows_show_in_full_for_the_member_pointed_at_or_focused(self):
        import shutil
        if not shutil.which("node"):
            self.skipTest("node not installed")
        page = page_text()
        cut = lambda a, b: page[page.index(a):page.index(b, page.index(a))]
        for part in ('"data-lane": `${t.id}/${m.name}`', 'class: "lv-arrow", "data-from": a, "data-to": b',
                     ".lv-arrow { opacity: .3; } .lv-arrow.on { opacity: 1; }", "\n  lvShown = null; lvMark();\n"):
            self.assertIn(part, page)
        self.assertNotIn("transition", cut("  .lv-arrow {", "  .lv-layer .lv-tick"))
        js = """
const classes = () => { const s = new Set(); return { s, toggle(c, on) { if (on === undefined) throw new Error("toggle needs a boolean"); on ? s.add(c) : s.delete(c); } }; };
const arrow = (from, to) => ({ dataset: { from, to }, classList: classes() }), row = lane => ({ dataset: { lane }, classList: classes() });
let arrows = [arrow("w/lead", "w/bob"), arrow("w/amy", "w/lead"), arrow("w/bob", "w/amy")], rows = ["w/lead", "w/bob", "w/amy", "w/sue"].map(row);
let paints = 0;
const on = {}, box = { contains: f => !!f.inBox, querySelectorAll: s => s === ".lv-arrow" ? (paints++, arrows) : rows, addEventListener: (k, f) => on[k] = f };
const keys = [], document = { activeElement: {}, addEventListener: (k, f) => keys.push(f) }, $ = () => box;
""" + cut("// The arrows are faint", "function drawLive") + """
const at = lane => ({ target: { closest: () => lane ? { dataset: { lane } } : null } });
const lit = () => [arrows.map(a => +a.classList.s.has("on")).join(""), rows.filter(r => r.classList.s.has("peer")).map(r => r.dataset.lane.slice(2)).join(" ")];
const focus = lane => { document.activeElement = { inBox: true, closest: () => lane ? { dataset: { lane } } : null }; on.focusin(); };
const out = [];
box.onpointermove(at("w/lead")); out.push(lit());
box.onpointerover(at(null)); out.push(lit());  // the axis, a team heading
box.onpointerover(at("w/sue")); out.push(lit());  // no messages
box.onpointerleave(); out.push(lit());
keys[0](); focus("w/bob"); out.push(lit());
box.onpointerover(at("w/amy")); out.push(lit());  // a redraw or scroll under a resting pointer: the keyboard keeps it
box.onpointermove(at("w/amy")); out.push(lit());  // the pointer moved: it takes over
box.onpointerdown(); box.onpointerleave(); out.push(lit());  // a clicked bar's focus doesn't stick
keys[0](); document.activeElement = {}; on.focusout(); out.push(lit());  // focus left the lanes
focus("w/bob"); arrows = [arrow("w/lead", "w/bob")]; rows = ["w/lead", "w/bob"].map(row); lvShown = null; lvMark(); out.push(lit());  // a redraw, the same member
box.onpointermove(at("w/lead")); keys[0](); out.push(lit());  // a key that leaves focus in place: back to the focused member
box.onpointermove(at("w/sue")); out.push(lit()); box.onpointerdown(); keys[0](); box.onpointerdown(); out.push(lit());
const before = paints; box.onpointermove(at("w/sue")); box.onpointerover(at("w/sue")); box.onpointerdown(); out.push(paints - before);  // same member: no repaint
console.log(JSON.stringify(out));
"""
        r = subprocess.run(["node", "-e", js], capture_output=True, text=True)
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(json.loads(r.stdout), [["110", "bob amy"], ["000", ""], ["000", ""], ["000", ""], ["101", "lead amy"],
                                                ["101", "lead amy"], ["011", "lead bob"], ["000", ""], ["000", ""], ["1", "lead"],
                                                ["1", "lead"], ["0", ""], ["0", ""], 0])

    def test_page_live_keeps_one_request_and_stops_only_the_cards_turn(self):
        import shutil
        if not shutil.which("node"):
            self.skipTest("node not installed")
        page = page_text()
        cut = lambda a, b: page[page.index(a):page.index(b, page.index(a))]
        js = """
let view = "live", asked = 0, drawn = 0, members = 0, turns = [], release, fail = false, out_tokens = 3100, clock = 1, held = false, free;
Date.now = () => clock;
const drawLive = () => drawn++, lvTurn = u => u, span = () => "a while", time = t => t, poll = f => f, document = { activeElement: null };
const el = (tag, cls, text) => ({ textContent: text, setAttribute() {} });
const h = (tag, p, ...k) => ({ tag, p: p || {}, kids: k, remove() { this.gone = true; }, get disabled() { return this.off ?? this.p.disabled; }, set disabled(v) { this.off = v; } });
let box; const card = { open: false, textContent: "", replaceChildren: (...k) => box = k, showModal() { this.open = true; }, querySelectorAll: () => [] };
const stale = { textContent: "" }, $ = id => id === "lv-stale" ? stale : card;
const api = async url => { if (url === "/api/members") { members++; return [{ name: "bob", turn: 7, out_tokens }]; }
  if (fail) throw new Error("down");
  const d = { teams: [{ id: "web", members: [{ name: "bob", turns }] }] };
  if (held) { held = false; return new Promise(r => free = () => r(d)); }  // an answer that comes late, with what was so then
  return asked++ || release === null ? d : new Promise(r => release = r); };
""" + line_of(page, "const tok =") + line_of(page, "const outTok") + cut("let liveData", "// where a time is") + cut("const lvWhen", "  box.showModal();") + """  box.showModal();
}
""" + cut("function keepFocus", "\n}\n") + """
}
const leave = () => {
""" + line_of(page, '  if (view === "live") poll(loadLive)()') + """
};
(async () => {
  const out = [], tick = () => new Promise(r => setTimeout(r)), stop = () => box.at(-1).kids.at(-1), tokens = () => box.at(-3).textContent || "";
  const state = () => stop().gone ? "gone" : stop().disabled ? "off" : "on", bob = [{ id: "web", name: "Web", members: [] }, { name: "bob" }];
  const one = loadLive(); await loadLive(); out.push(asked);  // the second tick is skipped
  view = "dash"; release({ teams: [] }); await one; out.push(drawn);  // left Live: the answer is ignored
  view = "live"; await loadLive(); out.push(asked, drawn);
  const u = { start: "s1", from: "you", text: "go", end: null };
  for (const last of [u, { ...u, start: "s2" }, { ...u, end: "e" }]) {
    turns = [last]; openTurn(...bob, u); await tick(); out.push(state());
  }
  openTurn(...bob, { ...u, start: null }); out.push(stop());
  // a start further back than the log tail: no Stop, but the tokens; none yet (or Codex): no line
  turns = [{ ...u, start: null }]; openTurn(...bob, turns[0]); await tick(); out.push(tokens());
  out_tokens = null; openTurn(...bob, turns[0]); await tick(); out.push(tokens());
  // the open card follows the polls: the tokens, then the end and outcome, without Stop
  out_tokens = 100; turns = [u]; openTurn(...bob, u); await tick(); out.push(tokens());
  out_tokens = 200; await loadLive(); out.push([tokens(), state()]);
  turns = [{ ...u, end: "s9", outcome: "done" }]; await loadLive(); out.push([box[1].textContent, tokens(), state()]);
  members = 0; await loadLive(); out.push(members);  // a finished turn: its member isn't asked for again
  // no fresh answer for a while: a note, gone with the next one
  const note = () => stale.textContent ? "stale" : "";
  fail = true; const failed = () => loadLive().catch(() => {});
  clock = 1000; await failed(); out.push(note());
  clock = 12000; await failed(); out.push(note());
  fail = false; await loadLive(); out.push(note());
  // leaving Live drops an unanswered poll's clock: no "stale" on the way back
  clock = 20000; fail = true; await failed(); view = "dash"; leave();
  clock = 40000; view = "live"; await failed(); out.push(note()); fail = false; await loadLive();
  // the opening ask answers after a later poll: what the card shows stays
  turns = [u]; held = true; openTurn(...bob, u); await tick();
  turns = [{ ...u, end: "s9", outcome: "done" }]; await loadLive(); free(); await tick(); out.push([box[1].textContent, tokens(), state()]);
  // the turn's start left the log tail under an armed Stop
  turns = [u]; openTurn(...bob, u); await tick(); const armed = state();
  turns = [{ ...u, start: null }]; await loadLive(); out.push([armed, tokens(), state()]);
  // focus, when what had it is gone: the lane, the team's Idle row, the Team filter (all `card` here)
  let keys = []; const got = [];
  card.querySelectorAll = () => keys.map(k => ({ dataset: { k }, focus: () => got.push(k) }));
  card.focus = () => got.push("filter");
  for (keys of [["ln:web/bob", "li:web"], ["li:web"], []]) card.onclose();
  const lane = { dataset: { k: "ln:web/bob" } }; document.activeElement = lane; keys = ["li:web"];
  keepFocus({ contains: () => true, querySelectorAll: card.querySelectorAll }, () => {});
  out.push(got);
  console.log(JSON.stringify(out));
})();
"""
        r = subprocess.run(["node", "-e", js], capture_output=True, text=True)
        self.assertEqual(r.returncode, 0, r.stderr)
        line = "This turn: 3.1k tokens out"  # only on a card whose turn is still the running one
        self.assertEqual(json.loads(r.stdout), [1, 0, 2, 1, "on", "gone", "gone", "", line, "", "This turn: 100 tokens out",
                                                ["This turn: 200 tokens out", "on"], ["s1 to s9, done", "", "gone"], 0, "", "stale", "",
                                                "", ["s1 to s9, done", "", "gone"], ["on", "", "gone"], ["ln:web/bob", "li:web", "filter", "li:web"]])

    def test_page_automations_list_every_team_from_one_request(self):
        import shutil
        if not shutil.which("node"):
            self.skipTest("node not installed")
        page = page_text()
        self.assertIn('href="#/automations"', page)
        self.assertIn("autoStale()) poll(drawAutomations)", page)  # no reload on every overview poll
        self.assertIn("/api/schedule-edit", page)
        self.assertIn("x.name || first(x.text)", page)
        self.assertNotIn("sch-form", page)  # the team Settings tab has no schedules any more
        code = page[page.index("let autoSeq = 0"):page.index("// The dialog keeps its text")]
        js = """
const $ = () => ({ replaceChildren(...k) { this.kids = k; } }), first = s => s.split("\\n")[0], guard = f => f;
const opened = [], openAutomation = (teams, x) => opened.push([teams.map(t => t.id), x.id]);
const toasts = [], toasted = [], toast = (t, m) => { toasts.push(m.answer.text); toasted.push(t.id); }; let release;
const h = (tag, p, ...k) => ({ tag, p, kids: k.flat(9).filter(x => x != null && x !== false) }), el = (tag, cls, text) => h(tag, { class: cls }, text);
const txt = n => typeof n === "string" ? n : (n.kids || []).map(txt).join("|");
let view = "automations", asked = [];
const over = { teams: [{ id: "a", name: "A", members: [{ name: "lead", display: "Lead" }] }, { id: "b", name: "B", members: [] }, { id: "c", name: "C", archived: 1, members: [{ name: "lead", display: "Chief" }] }, { id: "d", name: "D", members: [] }] };
const teamOf = id => over.teams.find(t => t.id === id);
let fail = false;
const sc = (id, team, error, o) => ({ id, team, to: "lead", at: "09:00", days: "daily", text: "go\\nmore", last: null, next: null, error, topic: tps[id] ?? null, ...o });
let tps = {}; const inChat = { a: { id: "t1", name: "Nightly", closed: null }, c: { id: "t2", name: "Old", closed: "2026-12-01" } };
const api = async (url, body, t) => { if (url === "/api/schedule-run") return new Promise(r => release = r); asked.push([url, t]); if (fail) throw new Error("boom");
  if (url === "/api/members") { if (!inChat[t]) throw new Error("no team"); return [{ topics: [inChat[t]] }]; }
  return [sc("3", "gone", "no team named gone"), sc("2", "c", "team c is archived"), sc("1", "a", null, { paused: true, next: nxt })]; };
let nxt = null, now = 0; Date.now = () => now;
""" + code + """
(async () => {
  await drawAutomations(); const first_ = [asked.slice(), txt(drawn)], stale = [];
  now = Date.parse("2026-12-09T08:00"); stale.push(autoStale());  // nothing shown has a next run
  nxt = "2026-12-09T09:00"; await drawAutomations(); stale.push(autoStale());
  now = Date.parse(nxt); stale.push(autoStale());  // it passed: redraw
  await drawAutomations(); stale.push(autoStale()); now += 3e4; stale.push(autoStale());  // not sent yet: again in 30 s, not on every poll
  nxt = null; await drawAutomations(); const hired = [autoStale()];  // a hire or a rehire, then a fire
  over.teams[1].members.push({ name: "bob", display: "Bob" }); hired.push(autoStale()); await drawAutomations();
  over.teams[1].members.pop(); hired.push(autoStale()); nxt = "2026-12-09T09:00";
  // Run now in flight: a redraw draws its button disabled; the answer enables the new one
  const find = n => n?.p?.["aria-label"]?.startsWith("Run now") ? n : (n?.kids || []).map(find).find(Boolean), off = [find(drawn).p.disabled];
  const run = find(drawn).p.onclick({ currentTarget: { isConnected: false } });
  await drawAutomations(); off.push(find(drawn).p.disabled);
  release({ to: "lead", started: false }); await run; off.push(find(drawn).p.disabled);
  // moved elsewhere meanwhile: the toast (and its chat link) take the team from the answer, and the list is read again
  const before = asked.length, again = find(drawn).p.onclick({ currentTarget: {} }); release({ to: "lead", started: true, team: "b" }); await again;
  const ran = [toasted, asked.length - before]; asked.length = 1;
  const all = (n, f) => [...(f(n) ? [n] : []), ...(n.kids || []).flatMap(k => all(k, f))];
  const runs = all(drawn, n => n.p?.["aria-label"]?.startsWith("Run now")).map(n => n.p.disabled);
  all(drawn, n => n.tag === "button" && txt(n) === "Edit")[1].p.onclick();
  const heads = all(drawn, n => n.tag === "h2").map(txt);
  tps = { 1: "t1", 2: "t2", 3: "t3" }; const from = asked.length; await drawAutomations(); const topical = [txt(drawn), asked.slice(from + 1).sort()]; tps = {};
  fail = true; await drawAutomations();
  console.log(JSON.stringify([...first_, stale, off, toasts, runs, opened, heads, txt(drawn), hired, ran, topical]));
})();
"""
        js = js.replace("$(\"v-automations\").replaceChildren(", "drawn = h('div', null, ").replace("let view =", "let drawn, view =")
        asked, text, stale, off, toasts, runs, opened, heads, failed, hired, ran, (topical, topic_asked) = json.loads(subprocess.run(["node", "-e", js], capture_output=True, text=True, check=True).stdout)
        self.assertEqual(stale, [False, False, True, False, True])
        self.assertEqual((off, toasts), ([False, True, False], ["Queued for lead; couldn't start them", "Sent to lead"]))
        self.assertEqual(hired, [False, True, True])
        self.assertEqual(ran, [["a", "b"], 1])  # no `team` in the answer: the row's; then the answer's, and one reload
        self.assertEqual(asked, [["/api/schedules", None]])  # one request, no team
        self.assertIn("go|A · Lead · daily · 09:00 · in Nightly|", topical)
        self.assertIn("C · Chief · daily · 09:00 · in Old (closed, a run reopens it)|", topical)
        self.assertIn("gone · lead · daily · 09:00|", topical)  # a team that can't be read: no name, the list still draws
        self.assertEqual(topic_asked, [["/api/members", "a"], ["/api/members", "c"], ["/api/members", "gone"]])
        self.assertEqual(heads, ["A", "gone", "C"])  # live teams first, then archived and missing ones that have some
        self.assertIn("3 automations", text)
        self.assertIn("go|A · Lead · daily · 09:00|", text)
        self.assertIn("paused|Run now|Edit|Resume|Remove", text)
        self.assertIn("C · Chief · daily · 09:00|team c is archived|", text)  # why it won't run
        self.assertIn("gone · lead · daily · 09:00|no team named gone|", text)
        self.assertEqual(runs, [False, True, True])
        self.assertEqual(opened, [[["a", "b", "d"], "3"]])  # one of a missing team can be edited: moved to a live one
        self.assertIn("Could not load: boom", failed)
        self.assertNotIn("Nothing scheduled", failed)

    def test_page_automation_name_comes_from_the_prompt(self):
        import shutil
        if not shutil.which("node"):
            self.skipTest("node not installed")
        page = page_text()
        code = page[page.index("function autoName"):page.index("function openAutomation")]
        js = "const first = s => (s || '').split('\\n')[0];" + code + """
console.log(JSON.stringify([autoName("## Check **the** `dashboard`\\nmore"), autoName("- [Sentry](http://x) sweep"), autoName("  "),
  autoName("Summarize everything that happened across the team today and post it to the channel"), autoName("x".repeat(80)).length]));"""
        out = json.loads(subprocess.run(["node", "-e", js], capture_output=True, text=True, check=True).stdout)
        self.assertEqual(out, ["Check the dashboard", "Sentry sweep", "", "Summarize everything that happened across the", 50])

    def test_page_settings_drops_loads_older_than_a_save_and_errors_of_other_teams(self):
        import shutil
        if not shutil.which("node"):
            self.skipTest("node not installed")
        page = page_text()
        code = page[page.index("let setFor = null;"):page.index("let tplMembers = null;")]
        js = """
const els = {}, $ = id => els[id] ??= { value: "", button: { disabled: false }, querySelector() { return this.button; }, querySelectorAll: () => [], reset() { this.value = ""; }, replaceChildren() {} };
const values = () => ({ context: $("s-context").value }), setField = (id, v) => { $(id).value = v ?? ""; }, FIELDS = [["context"]];
const refresh = () => {}, tplLabel = () => {}, mgSum = {}, members = [], h = () => 0, permTag = h, guard = f => f, loadOverview = async () => {};
const fillMemberGroups = () => {}, errors = [], held = [];
const poll = fn => () => fn().catch(e => errors.push(e.message));
let team = "a", tplNames = [];
const api = (url, body, t) => new Promise((ok, no) => held.push({ url, body, ok, no }));
""" + code + """
const tick = () => new Promise(r => setTimeout(r)), take = (url, post) => held.splice(held.findIndex(x => x.url === url && !!x.body === !!post), 1)[0];
const answer = async (x, data) => { x.ok(data); await tick(); };
const finish = async ctx => { await answer(take("/api/settings"), { context: ctx }); await answer(take("/api/templates"), []); await answer(take("/api/members"), []); };
(async () => {
  const out = {};
  poll(fillSettings)(); await tick(); await finish("old");
  // a load is in flight, a save succeeds, then the load answers with the old value
  poll(fillSettings)(); await tick(); const late = take("/api/settings");
  $("s-context").value = "new"; $("settings-form").onsubmit({ preventDefault() {} }); const save = take("/api/settings", true); await answer(save, {});
  out.sent = save.body;  // the edited field only, not the name
  await answer(late, { context: "old" }); out.afterLate = $("s-context").value;
  await finish("new"); out.afterSave = $("s-context").value;
  // a refresh whose templates request fails: the template form stays locked
  held.length = 0; poll(fillSettings)(); await tick(); await answer(take("/api/settings"), { context: "new" });
  take("/api/templates").no(new Error("tpl")); await tick(); out.tpl = [$("tpl-form").button.disabled, errors.splice(0)];
  // a rejected load of a team the page has left shows nothing
  held.length = 0; poll(fillSettings)(); await tick(); const old = take("/api/settings");
  team = "b"; poll(fillSettings)(); await tick(); old.no(new Error("from a")); await tick(); out.left = errors;
  console.log(JSON.stringify(out));
})();
"""
        out = json.loads(subprocess.run(["node", "-e", js], capture_output=True, text=True, check=True).stdout)
        self.assertEqual(out, {"sent": {"context": "new"}, "afterLate": "new", "afterSave": "new", "tpl": [True, ["tpl"]], "left": []})

    def test_page_settings_form_saves_only_edited_fields(self):
        if not shutil.which("node"):
            self.skipTest("node not installed")
        page = page_text()
        code = page[page.index('$("settings-form").onsubmit = guard'):page.index("const cliOk")]
        js = """
const els = {}, $ = id => els[id] ??= { value: "main", querySelector: () => ({}) }, guard = f => f, poll = () => () => {};
const loadOverview = () => {}, fillSettings = () => {}, setTimeout = () => {}, team = "a", posts = [];
const api = async (url, body) => { posts.push(body); };
const filled = { cap_usd: "10", folder: "", repo: "/r", base: "main", name: "N" };
let was, form;
const formValues = () => ({ ...form });
""" + code + """
(async () => {
  for (const edit of [{ folder: "Apps" }, { cap_usd: "" }, { repo: "/s" }]) {
    was = { ...filled }; form = { ...filled, ...edit };
    await $("settings-form").onsubmit({ preventDefault() {} });
  }
  console.log(JSON.stringify(posts));
})();
"""
        posts = json.loads(subprocess.run(["node", "-e", js], capture_output=True, text=True, check=True).stdout)
        # a stale cap isn't written back; "" still clears; a new repo takes the base along, for the server to check
        self.assertEqual(posts, [{"folder": "Apps"}, {"cap_usd": ""}, {"repo": "/s", "base": "main"}])

    def test_page_a_missing_team_that_appears_loads_the_open_panel(self):
        page = page_text()
        head = page[page.index("let missingTeam = null;"):]
        head = head[:head.index("// ---------- routing")]
        self.assertIn("const appeared = !!t && missingTeam === team;", head)
        self.assertIn("else if (appeared) drawPanel();", head)

    def test_page_archive_is_in_the_settings_danger_zone_and_spend_links_to_the_cap(self):
        page = page_text()
        settings = page[page.index('<div id="tab-settings"'):]
        self.assertLess(settings.index('id="dzone"'), settings.index('id="archive"'))
        self.assertNotIn('id="archive"', page[:page.index('<div id="tab-settings"')])
        self.assertIn('$("tab-settings").append($("dzone"))', page)
        fact = page[page.index("function spendFact"):page.index("function drawTeamHead")]
        self.assertIn("none && !t.archived && t.total.cost_usd > 50", fact)
        self.assertIn('team !== id || tab !== "settings") {', fact)  # already open: route() would reload the forms over unsaved edits
        self.assertEqual(fact.count("route();"), 1)
        head = page[page.index("function drawTeamHead"):]
        self.assertIn('$("dzone").hidden = $("restore").hidden', head[:head.index("return;")])  # a missing team

    def test_page_team_status_panel_is_on_the_chat_only(self):
        page = page_text()
        chat = page[page.index('<div id="tab-chat"'):page.index('id="tab-hire"')]
        self.assertIn('id="lead-status"', chat)

    def test_page_folder_field_suggests_existing_folders(self):
        page = page_text()
        self.assertIn('<datalist id="folders">', page)
        self.assertIn('list: "folders"', page)  # both forms: it is in fields()
        self.assertIn('filter(t => !t.archived && t.folder)', page)

    def test_page_marks_sandboxed_teams_in_teams_list_and_head(self):
        page = page_text()
        self.assertIn('const sbx = t => t.allow_domains && !t.unreadable ?', page)  # null allow_domains = sandbox off
        self.assertIn('"aria-label": "sandbox on: network only to allowed domains"', page)
        self.assertIn('el("span", "nm", t.name), mark)', page)  # not in the tree: the name needs the room
        self.assertIn('h("h3", null, t.name, sbx(t))', page)  # Teams page
        head = page[page.index("function drawFacts"):]
        self.assertLess(head.index('"no sandbox"'), head.index('"No default repo"'))  # first fact: survives truncation on a phone
        self.assertRegex(page, r"#tree \.bdot \{ flex: none;")  # the dots keep their size beside a long name and the pill
        self.assertRegex(page, r"#tree \.attn \{ flex: none;")

    def test_page_marks_teams_that_need_you_in_the_rail_and_the_title_counts_unread_lead_answers(self):
        import shutil
        if not shutil.which("node"):
            self.skipTest("node not installed")
        page = page_text()
        self.assertIn('class: mark ? "un" : false', page)
        self.assertIn('mark = shut ? attn(list) : null', page)  # a folded folder carries the mark of its teams
        src, app = (ROOT / "rail.js").read_text(), (ROOT / "app.js").read_text()
        cut = lambda s, a, b: s[s.index(a):s.index(b, s.index(a)) + len(b)]  # noqa: E731
        js = """const unread = (t, m) => !!m.answer, first = s => s, h = (tag, a, text) => [a.class, text, a["aria-label"]];
let over, document = {};
""" + cut(app, "const needsOf", "\n};\n") + cut(app, "const unreadForYou", "\n") + cut(src, "const leadUnread", "\n") + cut(src, "let baseTitle", "\n") + cut(src, "function setTitle", "\n") + cut(src, "const ATTN", "\n") + cut(src, "function attn", "\n}\n") + cut(src, "function needsYou", "\n}\n") + """
const m = o => ({name: "lead", display: "lead", queued: 0, state: "idle", ...o});
const team = (name, o, more = {}) => ({name, members: [m(o)], ...more});
const need = team("a", {last: "0", status_ts: "2", status_text: "idle\\n**Needs you:** pick one"}), blue = team("b", {answer: {ts: "1", text: "t"}}), red = team("c", {state: "blocked", status: "blocked"});
const quiet = team("d", {status_text: "idle\\nNeeds you: none"}), other = team("e", {name: "rita", status_text: "idle\\nNeeds you: x"}), old = team("f", {state: "failed", error: {text: "x"}}, {archived: true});
over = {teams: [need, blue, red, quiet, other, old]};
setTitle("coteam");
console.log(JSON.stringify([needsYou([need]).map(i => [i.st, i.what, i.quote, i.when]), attn([need]), attn([blue]), attn([need, blue]), attn([need, blue, red]), attn([quiet, other, old]), document.title]));"""
        items, a, b, ab, abc, none, title = json.loads(subprocess.run(["node", "-e", js], capture_output=True, text=True, check=True).stdout)
        self.assertEqual(items, [["needs", "lead needs you", "pick one", "2"]])  # when the status was written, not the last log line
        self.assertEqual(a, ["attn amber", "1", "1 needs you: lead needs you"])
        self.assertEqual(b[:2], ["attn blue", "1"])
        self.assertEqual(ab, ["attn amber", "2", "2 need you: lead needs you in a, lead answered in b"])  # newest first
        self.assertEqual(abc[:2], ["attn red", "3"])
        self.assertIsNone(none)  # "none", a member's own line and archived teams don't count
        self.assertEqual(title, "(1) coteam")  # the Dock badge: only teams with an unread lead answer

    def test_page_quick_switcher_filters_by_name_and_puts_who_needs_you_first(self):
        if not shutil.which("node"):
            self.skipTest("node not installed")
        src, app = (ROOT / "rail.js").read_text(), (ROOT / "app.js").read_text()
        cut = lambda s, a, b: s[s.index(a):s.index(b, s.index(a)) + len(b)]  # noqa: E731
        js = """const unread = (t, m) => !!m.answer, first = s => s;
let over = null, view = "dash", team = null;
""" + cut(app, "const needsOf", "\n};\n") + cut(app, "const unreadForYou", "\n") + "let order = {folders: [], teams: []};" + cut(src, "const ordAt", "\n") + cut(src, "const ARCH", "\n") + cut(src, "function byFolder", "\n}\n") + cut(src, "function needsYou", "\n}\n") + cut(app, "const PAGES", "\n") + cut(app, "function switchItems", "\n}\n") + """
const m = (name, o) => ({name, display: name, queued: 0, state: "idle", ...o});
const pages = switchItems("").map(i => i.name);
over = {teams: [
  {id: "old", name: "Old web", archived: "1", members: []},
  {id: "web", name: "Web team", members: [m("lead", {status_text: "idle\\nNeeds you: pick", status_ts: "1"}), m("qa", {display: "Quality Ann", answer: {ts: "9", text: "t"}})]},
  {id: "ops", name: "Ops", members: [m("lead"), m("rita", {state: "blocked", status: "blocked", last: "3"}), m("bob", {state: "failed", error: {ts: "2", text: "x"}}), m("webby")]}]};
const got = (q, to) => switchItems(q, to).map(i => i.sub === "page" ? i.name : [i.href.slice(8), i.mark || "", ...i.text ? [i.name, i.text] : []].join(" ").trim());
const out = {pages, every: got("  ").slice(0, 12), web: got("WEB"), act: got("act"), ann: got("ann"), qa: got("QA"), none: got("zzz"), at: got("@le"),
  space: got("@lead "), msg: got("@Lead  hi there "), picked: got("@lead hi", {team: "web", name: "lead"}), other: got("@qa hi", {team: "ops", name: "lead"}), partial: got("@le hi")};
view = "team"; team = "web"; out.here = got("@lead hi");
console.log(JSON.stringify(out));"""
        out = json.loads(subprocess.run(["node", "-e", js], capture_output=True, text=True, check=True).stdout)
        pages = ["Dashboard", "Teams", "Activity", "Live", "Artifacts", "Automations", "Settings", "New team"]
        self.assertEqual(out["pages"], pages)  # also before the first overview
        # newest need first; an unread answer is no need; then pages, then live teams with their members
        self.assertEqual(out["every"], ["ops/chat/rita blocked", "ops/chat/bob failed", "web/chat/lead needs", *pages, "web"])
        # typed: the plain order; a team's name finds its members too; archived teams are left out
        self.assertEqual(out["web"], ["web", "web/chat/lead needs", "web/chat/qa", "ops/chat/webby"])
        self.assertEqual((out["act"], out["ann"], out["qa"], out["none"]), (["Activity", "Artifacts"], ["web/chat/qa"], ["web/chat/qa"], []))
        # "@name": members; with a space, that name only; with text, a message to them
        self.assertEqual(out["at"], ["web/chat/lead needs", "ops/chat/lead"])
        self.assertEqual(out["space"], out["at"])
        web, ops = "web/chat/lead needs Message lead hi", "ops/chat/lead  Message lead hi"
        self.assertEqual(out["msg"], [web + " there", ops + " there"])
        self.assertEqual((out["picked"], out["here"], out["partial"]), ([web], [web, ops], []))  # Tab's pick; the open team first
        self.assertEqual(out["other"], ["web/chat/qa  Message Quality Ann hi"])  # a pick of another name is ignored
        self.assertIn("if (i.text) return message(i);", app)
        self.assertIn("await sendTo(i.t.id, i.m.name, i.text);", app)  # the composer's sender
        self.assertIn("location.hash = canon(i.href);", app)

    def test_page_palette_keeps_the_recipient_while_the_text_is_edited_and_sends_once(self):
        if not shutil.which("node"):
            self.skipTest("node not installed")
        app = (ROOT / "app.js").read_text()
        cut = lambda a, b: app[app.index(a):app.index(b, app.index(a))]  # noqa: E731
        js = """const h = (tag, p, ...kids) => ({value: "", ...p, attrs: {}, children: kids.flat(), isConnected: true,
  setAttribute(k, v) { this.attrs[k] = v; }, removeAttribute() {}, scrollIntoView() {}, focus() {},
  replaceChildren(...k) { for (const c of this.children) if (c) c.isConnected = false; this.children = k; }, showModal() { this.open = true; }, close() { this.open = false; }});
const el = (tag, c, text) => h(tag, {class: c}, text), st = () => null, toast = () => {}, needsYou = () => [], byFolder = t => [["", t]];
const document = {body: {append() {}}}, view = "dash", team = null, sent = [];
let release;
const sendTo = (t, name, text) => (sent.push([t, name, text]), new Promise(ok => release = ok));
const over = {teams: ["demo", "other"].map(id => ({id, name: id, members: ["lead", "rita"].map(name => ({name, display: name}))}))};
""" + cut("const PAGES", "// Mac: Cmd only") + """
openSwitcher();
let [input, list] = switcher.children;
const type = v => { input.value = v; input.oninput(); };
const key = k => input.onkeydown({key: k, preventDefault() {}});
const picked = () => list.children[+input.attrs["aria-activedescendant"].slice(3)].children.at(-2).children[0];  // its team
const out = [];
type("@lead check docs"); key("ArrowDown"); type("@lead check docs!"); out.push(picked());
type("@le"); key("ArrowDown"); key("Tab"); type(input.value + "x"); out.push(picked(), list.children.length);
type("@rita"); type("@lead"); out.push(list.children.length, picked());  // the pin is gone
type("@lead hi"); key("Enter"); out.push(input.readOnly);
key("Tab"); out.push(input.value);
switcher.close(); openSwitcher(); [input, list] = switcher.children; type("@lead again"); key("Enter"); out.push(sent.length);
release(); setImmediate(() => { key("Enter"); out.push(sent.length, switcher.open); console.log(JSON.stringify(out)); });"""
        out = json.loads(subprocess.run(["node", "-e", js], capture_output=True, text=True, check=True).stdout)
        self.assertEqual(out, ["other", "other", 1, 2, "demo", True, "@lead hi", 1, 2, True])

    def test_page_rail_order_from_drag_and_drop(self):
        if not shutil.which("node"):
            self.skipTest("node not installed")
        src = (ROOT / "rail.js").read_text()
        cut = lambda a, b: src[src.index(a):src.index(b, src.index(a)) + len(b)]  # noqa: E731
        js = "let drawn = [], order = {folders: [], teams: []};\n" + cut("const ordAt", "\n") + cut("const ARCH", "\n") + cut("function byFolder", "\n}\n") + cut("function placeOrder", "\n}\n") + """
const T = (id, folder, archived) => ({id, folder, archived});
const over = {teams: [T("a", ""), T("b", "Work"), T("c", "Work"), T("d", "Home"), T("e", ""), T("old", "Work", 1), T("f", "Zed")]};
const show = () => byFolder(over.teams).map(([f, l]) => f.trim() + ":" + l.map(t => t.id).join(""));
const out = [show()];
drawn = over.teams;
order = {folders: ["Zed", "Gone"], teams: ["c", "nope", "b", "e", "a"]};
out.push(show());
over.teams.push(T("n", "Work"), T("m", ""));
out.push(show());
const dr = id => ({kind: "team", id}), ids = (id, d) => placeOrder(dr(id), d).teams.join("");
out.push(ids("a", {id: "e", pos: "after", folder: ""}), ids("m", {pos: "in", folder: "Work"}), ids("b", {pos: "in", folder: ""}));
out.push(placeOrder({kind: "folder", id: "Work"}, {pos: "before", folder: "Zed"}).folders.join(","), placeOrder({kind: "folder", id: "Zed"}, {pos: "after", folder: "Work"}).folders.join(","));
const shown = over.teams.map(x => ({...x})); drawn = shown; over.teams.find(x => x.id === "b").folder = "Home";
out.push(placeOrder(dr("a"), {id: "b", pos: "after", folder: "Work"}).teams.join(""));
console.log(JSON.stringify(out));"""
        out = json.loads(subprocess.run(["node", "-e", js], capture_output=True, text=True, check=True).stdout)
        # no order: no folder first, folders by name, archived last
        self.assertEqual(out[0], [":ae", "Home:d", "Work:bc", "Zed:f", "Archived:old"])
        # an order: listed folders first (Gone is ignored), then the rest by name; listed teams first, unknown ids ignored
        self.assertEqual(out[1], [":ea", "Zed:f", "Home:d", "Work:cb", "Archived:old"])
        self.assertEqual(out[2], [":eam", "Zed:f", "Home:d", "Work:cbn", "Archived:old"])  # new teams at the end of their folder
        # drops: after a team, onto a folder header (its top), onto "Your teams" (the top of no folder); folders before and after
        self.assertEqual(out[3:6], ["eamfdcbn", "eafdmcbn", "beamfdcn"])
        self.assertEqual(out[6:8], ["Work,Zed,Home", "Home,Work,Zed"])
        self.assertEqual(out[8], "emfdcban")  # a poll moved b to Home, but the rail still shows it under Work: a lands after b there (the drawn teams)

    def test_page_draft_is_the_last_entry_until_the_full_answer_is_drawn(self):
        if not shutil.which("node"):
            self.skipTest("node not installed")
        src = (ROOT / "chat.js").read_text()
        fn = src[src.index("let draftBox"):src.index("\n}\n", src.index("function drawDraft")) + 3]
        js = """
const mk = (cls, extra = {}) => { const n = {cls, children: [], parentNode: null, ...extra, remove() { const p = n.parentNode; if (p) p.children.splice(p.children.indexOf(n), 1); n.parentNode = null; },
  get nextSibling() { return n.parentNode?.children[n.parentNode.children.indexOf(n) + 1] || null; }, append(c) { c.remove?.(); c.parentNode = this; this.children.push(c); } }; return n; };
const log = mk("log"), $ = () => log; let tab = "chat", team = "t", current = "rita", pinned = true, unseen = false, jumps = 0, shown = 0, members = [{name: "rita", hue: 1}, {name: "bob", hue: 2}];
const h = (tag, a, ...k) => mk((a?.class || "").includes("draft") ? "draft" : "x"), el = () => 0, md = t => t, nameOf = n => n, whoOf = n => n, hueOf = () => 1, toBottom = () => jumps++, drawJump = () => shown++;
""" + fn + """
const kinds = () => log.children.map(c => c.cls).join(), out = [];
drawDraft({text: "Hel", ts: "t"}); out.push(kinds(), jumps);              // shown, and follows the bottom
const box = draftBox; drawDraft({text: "Hel", ts: "t"}); out.push(draftBox === box && jumps === 1);  // same text: the same node, untouched (focus stays)
box.remove(); log.append(mk("answer")); drawDraft({text: "Hel", ts: "t"}); out.push(draftBox === box, kinds());  // loadLog drew an entry: the same node goes back last
drawDraft({text: "Hello", ts: "t"}); out.push(draftBox !== box, kinds());  // new text: a new node, last
pinned = false; const j = jumps; log.append(mk("answer")); drawDraft({text: "Hello!", ts: "t"}); out.push(jumps === j, kinds(), unseen, shown);  // a reader who is up isn't scrolled, but "New messages" shows: the draft is below the view
draftBox.remove(); log.append(mk("answer")); drawDraft(null); out.push(kinds(), draftBox);  // the response with the full answer has no draft: only the answer, no duplicate; a later answer revives nothing
drawDraft({text: "x", ts: "t"}); current = "bob"; drawDraft({text: "x", ts: "t"}); out.push(kinds(), draftBox._who);  // another member's chat: its own node, never rita's
current = "bob"; tab = "members"; drawDraft({text: "x", ts: "t"}); out.push(kinds(), draftBox);  // not the chat tab
console.log(JSON.stringify(out));"""
        out = json.loads(subprocess.run(["node", "-e", js], capture_output=True, text=True, check=True).stdout)
        self.assertEqual(out, ["draft", 1, True, True, "answer,draft", True, "answer,draft", True, "answer,answer,draft", True, 1, "answer,answer,answer", None, "answer,answer,answer,draft", "t/bob", "answer,answer,answer", None])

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

    def test_page_clock_is_24_hour_in_a_12_hour_locale(self):
        if not shutil.which("node"):
            self.skipTest("node not installed")
        app = (ROOT / "app.js").read_text()
        js = app[app.index("const stamp"):app.index("function ago")] + """
const today = new Date(); today.setHours(15, 9, 0, 0);
console.log(JSON.stringify([time(today), time(today, true), time("2020-01-05T15:09:00"), stamp("2020-01-05T00:09:00")]));"""
        env = {**os.environ, "LANG": "en_US.UTF-8", "LC_ALL": "en_US.UTF-8"}
        got = json.loads(subprocess.run(["node", "-e", js], capture_output=True, text=True, check=True, env=env).stdout)
        self.assertEqual(got[:2], ["15:09", "15:09"])
        self.assertIn("15:09", got[2])
        self.assertIn("00:09", got[3])
        self.assertNotRegex(" ".join(got), "[AP]M")

    def test_page_tree_lists_each_teams_members_and_a_row_opens_that_chat(self):
        if not shutil.which("node"):
            self.skipTest("node not installed")
        page = page_text()
        rail, app = (ROOT / "rail.js").read_text(), (ROOT / "app.js").read_text()
        line = lambda a: page[page.index(a):page.index("\n", page.index(a)) + 1]  # noqa: E731
        js = r"""const h = (tag, a, ...kids) => ({tag, a: a || {}, kids: kids.flat(Infinity).filter(Boolean)}), el = (tag, cls, text) => ({...h(tag, {class: cls}, text), textContent: text});
let view = "team", tab = "chat", team = "web", current = "lead", blocked = 0, seen = new Set(["bob"]), saved = "";
const localStorage = {getItem: () => null, setItem: (k, v) => saved = v}, st = s => h("i", {class: "st " + s}), avatar = () => "av", permTag = m => m.permanent ? "perm" : null;
const nBlocked = (t, o) => o.name === "blk" ? 1 : blocked, unread = (t, m) => seen.has(m.name), openBlocks = () => [], bdot = () => null, attn = () => null, sbx = () => null, drawRail = () => {};
const span = () => "4 min", ago = ts => ts + " ago", shownModel = () => "opus", modelLabel = () => "Opus";
""" + line("const stateOf") + line("const asOf") + line("const teamState") + app[app.index("const needsOf"):app.index("\n};\n", app.index("const needsOf")) + 4] + line("let skew") + line("const stalled") + line("const subs") + line("const tok =") + line("const outTok") + line("const compacting") + app[app.index("const unreadForYou"):app.index("\n", app.index("const unreadForYou")) + 1] + \
            rail[rail.index("const TREE"):rail.index("function drawRail()")] + r"""
const text = n => typeof n === "string" ? n : n.kids.map(text).join(" ").replace(/ +/g, " ").trim();
const all = (n, f, out = []) => { if (typeof n !== "string") { if (f(n)) out.push(n); n.kids.forEach(k => all(k, f, out)); } return out; };
const m = (name, o) => ({name, display: name, cli: "claude", state: "idle", queued: 0, status: "", status_text: "", answer: {to: "you"}, ...o});
const T = (id, o) => ({id, name: id, members: [m("lead"), m("bob", {state: "working", since: {ts: 1}, queued: 2, status: "working: x", step: "Bash: ls"})], fired: [{name: "ann", display: "ann"}], ...o});
const rows = t => all(teamNode(t), n => ["m", "m un", "act"].includes(n.a.class)).map(n => [n.a.href || "button", text(n)]);
const web = T("web"), out = [rows(web), rows(T("ops"))];
const tips = t => all(teamNode(t), n => /chat\/(lead|bob)$/.test(n.a.href)).map(n => n.a.title.split("\n").pop());
out.push(all(teamNode(web), n => n.a["aria-current"] === "page").map(n => n.a.href));  // the member on screen
out.push(all(teamNode(web), n => n.a.href === "#/teams/web/chat/bob")[0].a.title);
all(teamNode(T("ops")), n => n.a.class === "tw")[0].a.onclick(); out.push(JSON.parse(saved));  // opening another team is remembered
out.push(rows(T("ops")).length);
all(teamNode(web), n => n.a["data-k"] === "x:web")[0].a.onclick(); out.push(rows(web).map(r => r[0]));  // Fired unfolds
out.push(rows(T("old", {archived: "1", members: []})));  // folded: not the one on screen
treeShut.old = false; out.push(rows(T("old", {archived: "1", members: []})));
const stopped = {status: "working: y", status_ts: "T"};  // the lead's holds while anyone in the team is at work
out.push(tips(T("web", {members: [m("lead", stopped), m("bob", stopped)]})), tips(T("web", {members: [m("lead", stopped), m("bob", {state: "working"})]})));
out.push([teamNode(web).a.class, teamNode(T("new")).a.class]);  // the CSS rules off an open team only (no :has in the Mac app's WebKit)
out.push(all(teamNode(T("web", {members: [m("bob", {state: "working", last: "2000-01-01", queued: 2})]})), n => n.a.href === "#/teams/web/chat/bob")[0].a.title);
out.push(all(teamNode(T("web", {members: [m("bob", {state: "working", out_tokens: 1234})]})), n => n.a.href === "#/teams/web/chat/bob")[0].a.title);
const crew = T("web", {members: [m("lead"), m("qa", {state: "done"}), m("run", {state: "working"}), m("wait", {state: "queued"}), m("err", {state: "failed"}),
  m("stop", {state: "blocked"}), m("blk"), m("news", {answer: {to: "you"}}), m("docs"), m("here", {state: "done"})]});
seen = new Set(["news"]); current = "here"; const names = t => rows(t).map(r => r[0].split("/").pop());
const press = () => all(teamNode(crew), n => n.a["data-k"] === "i:web")[0].a.onclick();
out.push(rows(crew).map(r => r[0] === "button" ? r[1] : r[0].split("/").pop()));
press(); out.push(names(crew)); press(); out.push(names(crew));
current = "docs"; out.push(names(crew));  // on screen: above the fold
let focused; const document = {get activeElement() { return focused; }};
const refocus = (had, t) => {  // where keyboard focus goes when a redraw no longer has the focused row
  let got = null; focused = {dataset: {k: had}};
  const nodes = all(teamNode(t), n => n.a["data-k"]).map(n => ({dataset: {k: n.a["data-k"]}, focus() { got = this.dataset.k; }}));
  keepFocus({contains: () => true, querySelectorAll: () => nodes}, () => {});
  return got;
};
out.push([refocus("m:web/qa", crew), refocus("i:web", web), refocus("m:web/gone", web)]);
console.log(JSON.stringify(out));"""
        out = json.loads(subprocess.run(["node", "-e", js], capture_output=True, text=True, check=True).stdout)
        web, ops, current, tip, saved, opened, unfolded, shut, archived, alone, busy, classes, stuck, counting, idle, idle_open, idle_shut, moved, focus = out
        above = ["lead", "run", "wait", "err", "stop", "blk", "news", "here"]
        self.assertEqual(idle, above + ["▸ Idle (2)", "hire", "▾ Fired (1)", "ann"])  # no Idle row when nobody is idle: see web above
        self.assertEqual(idle_open, above + ["button", "qa", "docs", "hire", "button", "ann"])
        self.assertEqual(idle_shut, above + ["button", "hire", "button", "ann"])
        self.assertEqual(moved[:9], ["lead", "run", "wait", "err", "stop", "blk", "news", "docs", "button"])
        # folded under Idle: its row; no Idle row any more (the last idle one is working), or no member: the team's arrow
        self.assertEqual(focus, ["i:web", "c:web", "c:web"])
        self.assertEqual(counting, "bob\nOpus\n↓ 1.2k tokens")  # the tooltip only: the row is full
        self.assertEqual(classes, ["team open", "team"])
        self.assertEqual(stuck, "bob\nno step for 4 min · 2 queued\nOpus")  # the row can cut its note
        self.assertEqual(alone, ["working: y · as of T ago"] * 2)
        self.assertEqual(busy[0], "working: y")  # bob is at work
        self.assertEqual(web, [["#/teams/web/chat/lead", "lead"], ["#/teams/web/chat/bob", "bob 4 min · 2 queued"],
                               ["#/teams/web/hire", "+ Hire"], ["button", "▸ Fired (1)"]])
        self.assertEqual((ops, current, shut), ([], ["#/teams/web/chat/lead"], []))  # only the open team is expanded
        self.assertEqual(tip, "bob\n4 min · 2 queued\nOpus, Bash: ls\nworking: x")
        self.assertEqual((saved, opened), ({"ops": False}, 4))
        self.assertEqual(unfolded[-2:], ["button", "#/teams/web/chat/ann"])
        self.assertEqual(archived, [["#/teams/old/chat/ann", "ann"]])  # everybody is fired: no + Hire, no fold
        css = (ROOT / "app.css").read_text()  # blocked and failed have their own icons
        self.assertNotIn(".st.blocked, .st.failed", css)
        for state in ("blocked", "failed"):
            self.assertRegex(css, rf"\n  \.st\.{state} \{{")
        self.assertRegex(css, r"\.st\.blocked \{ border: solid")  # borders survive forced colors, a gradient doesn't

    def test_page_assistant_has_its_own_row_and_pip_says_what_all_teams_do(self):
        if not shutil.which("node"):
            self.skipTest("node not installed")
        rail, app = (ROOT / "rail.js").read_text(), (ROOT / "app.js").read_text()
        cut = lambda src, a, b: src[src.index(a):src.index(b, src.index(a)) + len(b)]  # noqa: E731
        js = r"""const h = (tag, a, ...kids) => ({tag, a: a || {}, kids: kids.flat(Infinity).filter(Boolean)}), el = (tag, cls, text) => h(tag, {class: cls}, text);
let over, tree = [], drag = null, heldPtr = false, heldKey = false, dragLate = false, drawn = [], folded = {}, view = "team", team = "assistant", tab = "chat", current = "lead";
const $ = () => ({replaceChildren: (...k) => tree = k}), document = {querySelectorAll: () => []}, keepFocus = (box, f) => f(), setTitle = () => {};
const attn = () => null, bdot = () => null, openBlocks = () => [], span = () => "4 min", pipArt = p => h("svg", {class: p}), teamNode = t => h("div", {team: t.id}), order = {folders: [], teams: []};
""" + cut(app, "const needsOf", "\n};\n") + cut(app, "const compacting", "\n") + cut(app, "const ASSISTANT", "\n") + cut(app, "const isAssistant", "\n") + cut(app, "const pipState", "\n};\n") + cut(app, "const PIP_SAYS", "\n") + cut(app, "const spendUnknown", "\n") + cut(app, "const pipSays", "held\" : PIP_SAYS[pose];\n") + \
            cut(rail, "const ordAt", "\n") + cut(rail, "const ARCH", "\n") + cut(rail, "function byFolder", "\n}\n") + cut(rail, "function asstRow", "\n}\n") + cut(rail, "let settingUp", "\n}\n") + cut(rail, "function asstSlot", "\n}\n") + cut(rail, "function drawRail", "\n}\n") + \
            cut((ROOT / "chat.js").read_text(), "const whoOf", "\n") + r"""
const teamOf = id => over?.teams.find(t => t.id === id), nameOf = id => id, guard = f => f, location = {hash: ""}, poll = f => async () => { try { await f(); } catch (e) {} };
let loadOverview = async () => {};
const calls = [], api = async (...a) => { calls.push(a); return {id: "assistant"}; };
const m = (name, o) => ({name, state: "idle", queued: 0, status_text: "", ...o});
const T = (id, o) => ({id, name: id, folder: "", members: [m("lead")], ...o});
const asks = {status_text: "waiting\nNeeds you: a review"}, held = T("c", {over: "cap", members: [m("lead", {queued: 1})]});
const busy = T("b", {members: [m("lead", {state: "working"})]}), packing = T("p", {members: [m("bob", {state: "working", compacting: "2026-01-01T00:00:00Z"})]}), ask = T("n", {members: [m("lead", asks)]});
const out = [[T("a")], [T("a"), busy], [busy, packing], [packing, held, busy], [held, ask, packing],
  [T("o", {over: "cap"})], [T("w", {members: [m("bob", asks)]})], [{...ask, archived: "1"}, {...held, archived: "1"}]].map(pipState);
const lost = T("u", {over: "spend unknown (bad ledger)", members: [m("lead", {queued: 1})]}), says = ts => pipSays(pipState(ts), ts);
out.push([pipState([lost]), says([lost]), says([lost, held]), says([held]), says([T("a"), lost, {...held, archived: "1"}]), says([T("a")])]);
out.push(Object.keys(PIP_SAYS));
const shown = () => tree.map(n => n.a.team || (n.a.class || "").split(" ").pop());
const asst = T("assistant", {folder: "Work", favorite: true});
over = {teams: [T("a"), asst, T("b", {favorite: true})]}; drawRail();
const row = tree[0]; out.push(shown(), [row.a.href, row.a["aria-current"], row.kids[0].a.class]);
const marked = (t, c) => { tab = t; current = c; drawRail(); return tree[0].a["aria-current"]; };
out.push([marked("settings", "lead"), marked("hire", "lead"), marked("chat", "bob"), marked("chat", "lead")]);
asst.members = [m("lead", {state: "working", since: {ts: 1}})]; view = "dash"; drawRail(); out.push([tree[0].a["aria-current"], tree[0].kids[0].a.class, tree[0].kids.at(-1).kids]);
over = {teams: [T("a")]}; drawRail(); out.push(shown());
folded[ARCH] = false; over = {teams: [T("assistant", {archived: "1"})]}; drawRail(); out.push(shown());
over = {teams: [asst, T("a")]}; const who = t => { team = t; return [whoOf("lead"), whoOf("you")]; }; out.push([who("assistant"), who("a")]);
over = null; drawRail(); out.push(shown());  // no overview yet: nothing is offered
over = {teams: []}; drawRail(); const setup = tree[0];
Promise.all([setup.a.onclick(), setup.a.onclick()]).then(async () => {
  out.push([setup.kids, calls.slice(), location.hash, setup.a["data-k"] === row.a["data-k"]]);
  location.hash = ""; loadOverview = async () => { throw new Error("down"); }; await setup.a.onclick(); out.push(location.hash);  // made, but the refresh failed
  console.log(JSON.stringify(out)); });"""
        out = json.loads(subprocess.run(["node", "-e", js], capture_output=True, text=True, check=True).stdout)
        self.assertEqual(out[:8], ["idle", "working", "compact", "cap", "needs", "idle", "idle", "idle"])
        held, says, shown, row, elsewhere, awake, without, archived, names, loading, setup, offline = out[8:]
        unknown = "spend unknown, messages held"
        self.assertEqual(held, ["cap", unknown, "spend cap reached", "spend cap reached", unknown, "idle"])
        self.assertEqual(elsewhere, [False, False, False, "page"])  # current only on its lead's chat
        self.assertEqual(names, [["Assistant", "you"], ["lead", "you"]])  # its lead goes by the row's name, nobody else's does
        self.assertEqual(shown, ["asst", "asst-sep", "favs", "a"])  # pinned above everything, and nowhere else though starred
        self.assertEqual(row, ["#/teams/assistant/chat/lead", "page", "av idle"])
        self.assertEqual(awake, [False, "av", ["4 min"]])
        # no assistant: the slot offers to make one; an archived one is left alone; two presses make one team and open its chat
        self.assertEqual((loading, without, archived), ([], ["asst-setup", "asst-sep", "a"], ["archived"]))
        self.assertEqual(setup, [["Set up assistant"], [["/api/teams", {"name": "Assistant"}, None]], "#/teams/assistant/chat/lead", True])  # same focus key as the row
        self.assertEqual(offline, "#/teams/assistant/chat/lead")
        # a drawing for every state and both faces, in the page's template
        art = cut((ROOT / "index.html").read_text(), '<template id="pip-art">', "</template>")
        self.assertEqual(re.findall(r'class="pet pip ([^"]+)"', art), ["idle", "working", "needs", "cap", "compact", "av", "av idle"])
        self.assertEqual(sorted(says), sorted(["idle", "working", "needs", "cap", "compact"]))

    def test_page_assistant_chat_says_what_it_is_for_until_the_first_message(self):
        page = (ROOT / "index.html").read_text()
        hint = page[page.index('<div id="asst-hint">'):page.index('<div id="turnmap"')]
        self.assertEqual([t.strip() for t in re.findall(r"<(?:p|li)>(.*?)</(?:p|li)>", hint)], [
            "<b>Your assistant</b>",
            "One chat for everything, across all your teams.",
            '<b>Ask what\'s going on.</b> "What needs me today?" "How far is web-app with the login page?"',
            '<b>Hand work to a team.</b> "Ask api\'s lead to add rate limits." It shows you the team and the exact message, and sends it only after your yes.',
            "<b>Think out loud.</b> Ideas, plans, priorities, or questions that aren't about any team.",
            "It reads every team's status and history, but doesn't write code or change team settings unless you ask. Answers from a team show up in that team's chat."])
        css = (ROOT / "app.css").read_text()
        self.assertIn("#asst-hint { display: none;", css)
        self.assertIn("#conv-head.asst ~ #logbox > #log[data-nomsg] ~ #asst-hint { display: block; }", css)  # when data-nomsg is set: the log test

    def test_page_tree_favorites_group_holds_starred_teams(self):
        import shutil
        if not shutil.which("node"):
            self.skipTest("node not installed")
        rail = (ROOT / "rail.js").read_text()
        cut = lambda a, b: rail[rail.index(a):rail.index(b, rail.index(a)) + len(b)]  # noqa: E731
        js = r"""const h = (tag, a, ...kids) => ({tag, a: a || {}, kids: kids.flat(Infinity).filter(Boolean)}), el = (tag, cls, text) => h(tag, {class: cls}, text);
let order = {folders: [], teams: []}, folded = {}, treeShut = {}, view = "dash", team = null, tab = "chat", drag = null, dragLate = false, drawn = [], saving = false, heldPtr = false, heldKey = false, dropMark = null, over, tree = [], starred = [], calls = [];
const rt = {contains: () => false, replaceChildren: (...k) => tree = k, addEventListener: (t, f) => on["tree " + t] = f}, $ = () => rt, document = {querySelectorAll: () => [], querySelector: () => null}, localStorage = {setItem() {}};
const attn = ts => ts.map(t => t.alarm || "").join("") || null, bdot = () => null, openBlocks = () => [], setTitle = () => {}, teamRows = () => null, setFav = (...a) => starred.push(a), asstSlot = () => [], isAssistant = () => false;
const on = {}, later = [], window = {addEventListener: (t, f) => on[t] = f}, setTimeout = f => later.push(f);
const guard = f => f, lastDraw = {}, loadOverview = async () => {}, api = async (...a) => calls.push(a), placeOrder = (dr, d) => { calls.push(["order", dr.id, d.id]); return order; }, FOLDED = "f", ORDER = "o";
""" + cut("const saveTree", "\n") + cut("const ordAt", "\n") + cut("const ARCH", "\n") + cut("function byFolder", "\n}\n") + cut("function dropAt", "\n}\n") + cut("const dropTeam", "\n});\n") + cut("const favLabel", "\n") + \
            cut("function teamNode", "\n}\n") + cut("function keepFocus", "\n}\n") + cut("function drawRail", "\n}\n") + cut("function dragEnd", "\n}\n") + "{\n" + cut('const nav = $("tree");', "\n}\n") + r"""
const all = (n, f, out = []) => { if (typeof n !== "string") { if (f(n)) out.push(n); n.kids.forEach(k => all(k, f, out)); } return out; };
const T = (id, o) => ({id, name: id, folder: "", members: [], ...o});
const every = f => all({a: {}, kids: tree}, f);
const show = () => tree.map(n => [n.a.class.startsWith("fgroup") ? n.a.class : "team", all(n, x => x.a["data-k"]?.startsWith("t:")).map(x => x.a["data-k"].slice(2))]);
over = {teams: [T("a"), T("b", {folder: "Work", favorite: true}), T("c", {folder: "Work"}), T("old", {archived: "1", favorite: true}), T("bad", {unreadable: true})]};
folded[ARCH] = false;
drawRail();
const out = [show(), every(x => x.a.class === "fav").map(x => [x.a["data-k"], x.a["aria-pressed"], x.a["aria-label"], x.kids[0]])];
every(x => x.a.class === "fav").forEach(x => x.a.onclick()); out.push(starred);
const head = all(tree[0], x => x.a.class === "folder")[0];
out.push([head.a.draggable, all(head, () => 1).flatMap(x => x.kids.filter(k => typeof k === "string"))]);
head.a.onclick(); out.push(show()[0]); folded[FAVS] = false;
const [, b, c] = over.teams;
b.favorite = false; drawRail(); out.push(show());  // unstarred: back in its folder
// Work's teams are all starred: its heading stays (a drop target), with nothing counted or marked
const words = () => { const f = every(x => x.a["data-k"] === "f:Work")[0]; return [f.a.class, ...all(f, () => 1).flatMap(x => x.kids.filter(k => typeof k === "string"))]; };
Object.assign(b, {favorite: true, members: [{state: "working"}], alarm: "!"}); c.favorite = true; folded.Work = true; drawRail(); out.push([show(), words()]);
b.favorite = false; drawRail(); out.push(words()); b.favorite = true; c.favorite = false; delete folded.Work; drawRail();
// drops: on the Favorites group a team is starred; a starred one only changes places with one of its own folder
const row = id => ({dataset: {t: id}, getBoundingClientRect: () => ({top: 0, height: 10})});
const target = {".fgroup.favs": {}}, e = {clientY: 0, target: {closest: s => target[s]}};
const drop = (id, onto) => { drag = {kind: "team", id}; target["a[data-t]"] = onto && row(onto); const d = dropAt(e); return d && [d.folder, d.pos, d.id || null]; };
drag = {kind: "team", id: "c"}; const d = dropAt(e); out.push(d.folder);
const drops = [drop("c", "b"), drop("b"), drop("bad")];
over.teams[0].favorite = c.favorite = true; drawRail(); drops.push(drop("b", "c"), drop("b", "a"), drop("b", "b"));
over.teams[0].favorite = c.favorite = false; drawRail(); delete target[".fgroup.favs"]; drops.push(drop("b", "c"));  // dragged out onto a team: as any
drag = {kind: "folder", id: "Work"}; target[".fgroup"] = {querySelector: () => ({dataset: {folder: FAVS}})}; drops.push(dropAt(e));
out.push(drops);
// its one row folds, is marked and stays in a folded group like any other team's
const at = k => every(x => x.a["data-k"] === k)[0].a, seen = () => { drawRail(); return [at("t:b")["aria-current"], at("c:b")["aria-expanded"], every(x => x.a["data-k"] === "t:b").length]; };
drag = null; view = "team"; team = "b"; const see = [seen()];
tab = "settings"; see.push(seen()); tab = "chat";
at("c:b").onclick(); see.push(seen()); at("c:b").onclick(); see.push(seen());
folded[FAVS] = true; drawRail(); see.push(show()[0]); team = "a"; drawRail(); see.push(show()[0]);
out.push(see);
team = null; view = "dash"; folded[FAVS] = true;  // as the drop below expects it
(async () => {
  await dropTeam({kind: "team", id: "c"}, d); out.push(calls, folded[FAVS]);  // starred and the group opened, not moved
  // a reorder inside Favorites saves the order only and leaves Work folded; one for a team that has since left Work does nothing
  const done = []; c.favorite = true; folded.Work = true; drag = null; drawRail(); target[".fgroup.favs"] = {};
  drag = {kind: "team", id: "c"}; target["a[data-t]"] = row("b"); const r = dropAt(e); drag = null;
  calls = []; await dropTeam({kind: "team", id: "c"}, r); done.push(calls, folded.Work);
  calls = []; c.folder = "Play"; drawRail(); await dropTeam({kind: "team", id: "c"}, r); done.push(calls);
  c.folder = "Work"; c.favorite = false; delete folded.Work; drawRail();
  const btn = (k, ariaPressed) => ({dataset: {k}, ariaPressed, focus() { out.push("focus " + k); }, scrollIntoView(o) { done.push(["scroll", k, o.block]); }});
  let kids = [btn("s:b", "true")]; const box = {contains: () => true, querySelectorAll: () => kids, querySelector: () => kids[0]};
  document.activeElement = kids[0];
  keepFocus(box, () => kids = [btn("c:a"), btn("s:b", "false")]);  // unstarred: the star on its row, wherever that went
  keepFocus(box, () => kids = [btn("c:a")]);  // into a folded folder: the top of the tree
  // only (un)starring scrolls to the star: not the poll's redraw of the same one
  for (const now of ["false", "true"]) { kids = [btn("s:b", "false")]; document.activeElement = kids[0]; keepFocus(box, () => kids = [btn("s:b", now)]); }
  drag = null; const press = [], redrawn = () => { const was = tree; drawRail(); return tree !== was; };
  const release = (t, ev = {}) => { const was = tree; on[t](ev); const early = tree !== was; later.splice(0).forEach(f => f()); return [early, tree !== was]; };
  const space = {key: " "}, down = (button = 0) => on["tree pointerdown"]({button});
  down(); press.push(redrawn(), release("pointerup"));  // waits, then draws after the click
  on["tree keydown"](space);  // Space clicks on release too, and only its own release ends it
  press.push(redrawn(), release("keyup", {key: "Shift"}), release("pointerup"), release("keyup", space));
  down(); press.push(redrawn(), release("keyup", space), release("pointermove", {buttons: 1}), release("pointermove", {buttons: 0}));  // a missed pointerup
  on["tree keydown"](space); down(); press.push(redrawn(), release("blur"));  // ends both
  down(2); press.push(redrawn(), release("pointerup"));  // only the main button holds
  down(); redrawn(); const was = tree; on["tree dragend"](); press.push(tree !== was);  // a drag's end releases the pointer
  out.push(press);
  out.push(done);
  console.log(JSON.stringify(out));
})();"""
        out = json.loads(subprocess.run(["node", "-e", js], capture_output=True, text=True, check=True).stdout)
        shown, stars, clicks, head, shut, unstarred, allstarred, counted, folder, drops, see, calls, folded, own, top, again, same, press, done = out
        group = lambda *ids: ["fgroup favs", list(ids)]  # noqa: E731
        rest = [["team", ["a"]], ["team", ["bad"]]]
        old = ["fgroup archived", ["old"]]
        self.assertEqual(shown, [group("b"), *rest, ["fgroup", ["c"]], old])  # a starred team shows in Favorites only
        # no star on an archived or unreadable team; the name stays, aria-pressed has the state
        self.assertEqual(stars, [["s:b", "true", "Favorite b", "★"], ["s:a", "false", "Favorite a", "☆"], ["s:c", "false", "Favorite c", "☆"]])
        self.assertEqual(clicks, [["b", False], ["a", True], ["c", True]])
        self.assertEqual(head, ["false", ["▾", "Favorites"]])
        self.assertEqual(shut, group())
        self.assertEqual(unstarred, [*rest, ["fgroup", ["b", "c"]], old])  # an archived favorite alone makes no group
        self.assertEqual(allstarred, [[group("b", "c"), *rest, ["fgroup", []], old], ["folder", "▸", "Work"]])
        self.assertEqual(counted, ["folder un", "▸", "Work", "!", "1 working"])
        self.assertEqual(folder, " Favorites")
        starred = [" Favorites", "in", None]
        self.assertEqual(drops, [starred, None, None, ["Work", "before", "c"], None, None, ["Work", "before", "c"], None])
        marked = lambda current, open_: [current, open_, 1]  # noqa: E731
        self.assertEqual(see, [marked(False, "true"), marked("page", "true"), marked("page", "false"), marked(False, "true"), group("b"), group()])
        waited, drawn, still = False, [False, True], [False, False]
        self.assertEqual(press, [waited, drawn, waited, still, still, drawn, waited, still, still, drawn, waited, drawn, True, still, True])
        self.assertEqual((calls, folded), ([["/api/settings", {"favorite": True}, "c"]], False))
        self.assertEqual((own, top, again, same), ("focus s:b", "focus c:a", "focus s:b", "focus s:b"))
        scroll = lambda k: ["scroll", k, "nearest"]  # noqa: E731
        self.assertEqual(done, [[["order", "c", "b"]], True, [], scroll("s:b"), scroll("c:a"), scroll("s:b")])

    def test_page_chat_composer_draft_stays_with_its_member(self):
        import shutil
        if not shutil.which("node"):
            self.skipTest("node not installed")
        src = page_text()
        part = src[src.index("const drafts = new Map()"):src.index("// Pins: kept on the server")]
        js = """const box = { value: "" }, say = {}, $ = id => id === "msg" ? box : id === "say" ? say : {}, guard = f => f;
let pending = [], current = null, team = "t", replyTo = null, release, sent = [];
const plugEmit = () => {}, plugLeave = () => {}, composerCheck = () => {}, plugFields = () => ({}), memSeq = 0, showChips = () => {}, fit = () => {}, setReply = () => {}, toBottom = () => {}, loadLog = () => {}, loadMembers = () => {}, quoted = () => "", b64 = async () => "", inRunQ = f => f();
const topicOf = id => id && { id };
const into = [], api = (url, body, t) => { into.push(body.topic ?? null); sent.push([t, body.name, body.text, body.files.map(f => f.name)]); return new Promise(ok => release = ok); };
""" + part + """
const go = (t, n) => { swapDraft(n && `${t}/${n}`); team = t; current = n; };
const show = () => [box.value, pending.map(f => f.name)];
(async () => {
  const out = [];
  go("t", "a"); box.value = "for a"; pending.push({ name: "f", size: 1 });
  go("t", "b"); out.push(show()); box.value = "for b";
  go("u", "a"); out.push(show());  // the same name in another team
  go("t", "a"); out.push(show());
  const p = sendMessage(); go("t", "b");  // switched while the files are being read
  await new Promise(setImmediate); release(); await p;
  out.push(show()); go("t", "a"); out.push(show()); go("t", "b"); out.push(show());
  const q = sendMessage(); await new Promise(setImmediate); release(); await q;
  go("t", "a"); go("t", "b"); out.push(show());
  // a topic of a chat has its own draft, and what it sends goes into the topic
  box.value = "plain"; swapDraft("t/b/0badcafe"); out.push(show()); box.value = "in the topic";
  const r = sendMessage(); await new Promise(setImmediate); release(); await r;
  swapDraft("t/b"); out.push(show());
  // from All a reply goes into its entry's topic; a command quotes nothing, so doesn't; a topic's tab wins
  replyTo = { topic: "0c0ffee0" };
  for (const [key, text] of [["t/b", "yes"], ["t/b", "/compact"], ["t/b/0badcafe", "here"]]) {
    swapDraft(key); box.value = text; const s = sendMessage(); await new Promise(setImmediate); release(); await s;
  }
  console.log(JSON.stringify([out, sent.slice(0, 3), into]));
})();"""
        out, sent, into = json.loads(subprocess.run(["node", "-e", js], capture_output=True, text=True, check=True).stdout)
        self.assertEqual(out, [["", []], ["", []], ["for a", ["f"]], ["for b", []], ["", []], ["for b", []], ["", []], ["", []], ["plain", []]])
        self.assertEqual(sent, [["t", "a", "for a", ["f"]], ["t", "b", "for b", []], ["t", "b", "in the topic", []]])
        self.assertEqual(into, [None, None, "0badcafe", "0c0ffee0", None, "0badcafe"])
        self.assertIn("setReply(who, e.text, e.topic)", src)
        self.assertIn("stash(); swapDraft(null); team = t;", src)
        self.assertIn("const key = name && chatKey(team, name, id);\n  stash(); swapDraft(key); current = name;", src)

    def test_page_chat_send_and_fire_leave_newer_drafts_and_other_chats_alone(self):
        import shutil
        if not shutil.which("node"):
            self.skipTest("node not installed")
        src = page_text()
        part = src[src.index("// a member's model or effort (the composer"):src.index("\n});\n", src.index("const saveRun =")) + 5]
        part += src[src.index("const drafts = new Map()"):src.index("// Pins: kept on the server")]
        fire = src[src.index('$("fire").onclick'):src.index("// Archive asks first")]
        js = """const els = {}, $ = id => els[id] ||= { value: "", textContent: "" }, guard = f => f;
let pending = [], current = null, team = "t", replyTo = null, logKey = null, release, loaded = 0;
const plugEmit = () => {}, plugLeave = () => {}, composerCheck = () => {}, plugFields = () => ({}), memSeq = 0, saved = new Map(), arm = () => true, nameOf = n => n, showChips = () => {}, fit = () => {}, setReply = () => {}, toBottom = () => {}, loadLog = () => {}, loadOverview = () => {}, poll = () => () => {}, quoted = () => "", b64 = async () => "", topicOf = () => undefined;
const loadMembers = async () => {};
const calls = [], api = u => u === "/api/members" ? Promise.resolve([{ name: "ann", cli: "claude" }]) : (calls.push(u), new Promise(ok => release = () => ok({})));
""" + part + fire + """
const go = (t, n) => { swapDraft(n && `${t}/${n}`); team = t; current = n; logKey = n && `${t}/${n}`; };
const box = $("msg"), show = () => [box.value, pending.map(f => f.name)], file = name => ({ name, size: 1 });
const during = async (start, meanwhile) => { const p = start(); await new Promise(setImmediate); meanwhile(); release(); await p; };
(async () => {
  const out = [];
  // a follow-up typed after switching away and back, then left behind before the send completes
  go("t", "ann"); box.value = "first"; pending.push(file("a"));
  await during(sendMessage, () => { go("t", "bob"); go("t", "ann"); box.value = "follow-up"; pending.push(file("b")); go("t", "bob"); });
  go("t", "ann"); out.push(show());
  // the same, still in the box when it completes
  await during(sendMessage, () => { go("t", "bob"); go("t", "ann"); box.value = "again"; pending.push(file("c")); });
  out.push(show());
  // an archived team's drafts go, in the box and stored; other teams keep theirs
  go("tt", "lead"); box.value = "kept"; go("t", "bob"); box.value = "bob"; go("t", "lead"); box.value = "old lead";
  dropTeamDrafts("t"); out.push(show()); go("t", "bob"); out.push(show()); go("tt", "lead"); out.push(show());
  // a late Fire answer: another team's member of that name is on screen
  go("t", "ann"); box.value = "bye"; saved.set("t/ann", 1); saved.set("u/ann", 2);
  await during($("fire").onclick, () => { go("u", "ann"); box.value = "hi"; });
  out.push([team, current, logKey, [...saved.keys()], ...show()]); go("t", "ann"); out.push(show());
  await during($("fire").onclick, () => {});
  out.push([current, logKey]);
  // a message sent while a model or effort save is pending goes after it, so it can't run with the old settings
  go("t", "ann"); calls.length = 0; saveRun("model", "ann", "opus", "t", "claude"); box.value = "after the pick";
  const p = sendMessage(); await new Promise(setImmediate); out.push([...calls]);
  release(); await new Promise(setImmediate); release(); await p; out.push([...calls, box.value]);
  console.log(JSON.stringify(out));
})();"""
        out = json.loads(subprocess.run(["node", "-e", js], capture_output=True, text=True, check=True).stdout)
        self.assertEqual(out.pop(), ["/api/model", "/api/say", ""])
        self.assertEqual(out.pop(), ["/api/model"])
        self.assertEqual(out, [["follow-up", ["b"]], ["again", ["c"]], ["", []], ["", []], ["kept", []],
                               ["u", "ann", "u/ann", ["u/ann"], "hi", []], ["", []], [None, None]])
        self.assertIn("if (t.archived) dropTeamDrafts(t.id);", src)

    def test_page_team_view_is_the_chat_with_settings_and_hire_in_its_place(self):
        page = page_text()
        for gone in ('id="tabs"', "tab-members", 'id="m-rows"', "drawMembersTab"):
            self.assertNotIn(gone, page)
        self.assertIn('id="t-gear" aria-label="Team settings" title="Team settings"', page)
        if not shutil.which("node"):
            self.skipTest("node not installed")
        rail = (ROOT / "rail.js").read_text()
        js = r"""
const els = {}, $ = id => els[id] ||= {id, attrs: {}, dataset: {}, classList: {toggle(c, on) { this[c] = on; }}, setAttribute(k, v) { this.attrs[k] = v; }, focus() { document.activeElement = this; },
  contains(n) { return n === this; }, append(n) { n.parentNode = this; }, before(n) { n.parentNode = $("conv-head"); }};
const docked = () => false;
const document = {activeElement: null}, location = {hash: ""}, window = {scrollTo() {}};
const h = (tag, props, ...kids) => ({props, text: kids.filter(k => typeof k === "string").join(""), kids}), el = (tag, cls, text) => text;
let view = "dash", team = null, tab = "chat", flash = "", wantMember = null, current = null, over = null;
const link = () => ({shown: true, getClientRects() { return this.shown ? [1] : []; }, focus() { document.activeElement = this; }}), hireLink = link(), chevron = link();
let links = {'[data-k="h:t"]': hireLink, '[data-k="c:t"]': chevron};
$("rail-teams").querySelector = q => links[q] || null;
const noop = () => {}, setTitle = noop, switchTeam = t => { team = t; }, fit = noop, restoreScroll = noop, poll = f => f, fillSettings = noop;
const listed = m => !m.fired, drawNewTeam = noop, openAppSettings = noop, render = noop, drawInsp = noop, plugLeave = noop, composerCheck = noop;
""" + rail[rail.index("function route()"):rail.index('window.addEventListener("hashchange", route)')] + \
            rail[rail.index("// The team page shows one of these"):rail.index("function switchTeam")] + \
            r"""
const at = hash => { location.hash = hash; route(); return [tab, ["chat", "settings", "hire"].filter(x => !$("tab-" + x).hidden).join(), $("main").classList.chat, $("t-back").hidden, $("t-gear").attrs["aria-current"], $("t-gear").href, $("t-actions").parentNode.id]; };
const out = ["#/teams/t/chat", "#/teams/t/settings", "#/teams/t/hire", "#/teams/t/members", "#/teams/t/files-links"].map(at);
const landed = () => document.activeElement === $("t-gear") ? "t-gear" : document.activeElement === hireLink ? "+ Hire" : document.activeElement === chevron ? "chevron" : "";
for (const [panel, button] of [["settings", "t-back"], ["hire", "t-back"], ["hire", "hire-cancel"]]) {
  at("#/teams/t/" + panel); document.activeElement = $(button); at("#/teams/t/chat");
  out.push(landed());
}
const cancel = () => { at("#/teams/t/hire"); document.activeElement = $("hire-cancel"); at("#/teams/t/chat"); return landed(); };
delete links['[data-k="h:t"]']; out.push(cancel());  // the team was folded meanwhile
chevron.shown = false; out.push(cancel());  // the whole tree is
at("#/artifacts"); out.push($("main").classList.chat);
console.log(JSON.stringify(out));
"""
        out = json.loads(subprocess.run(["node", "-e", js], capture_output=True, text=True, check=True).stdout)
        chat_view = ["chat", "chat", True, True, "false", "#/teams/t/settings", "conv-head"]  # one header line: the gear is in it
        self.assertEqual(out, [
            chat_view, ["settings", "settings", False, False, "page", "#/teams/t/settings", "t-head"], ["hire", "hire", False, False, "false", "#/teams/t/settings", "t-head"],
            chat_view, chat_view,  # old tab names are just the chat
            "t-gear", "+ Hire", "+ Hire", "chevron", "t-gear", False])
        css = (ROOT / "app.css").read_text()
        self.assertIn('#v-team[data-tab="chat"]:not(.missing, .unreadable) .thead:not(:has(.over, .warn)) { display: none; }', css)  # a spend warning still shows
        self.assertIn('#v-team:is(.unreadable, :has(#t-head :is(.over, .warn))) :is(#c-team, #c-team + span) { display: none; }', css)  # the team's name once
        self.assertIn("main.chat { display: flex; flex-direction: column; height: calc(100 * var(--vh));", css)
        self.assertIn('<main id="main">', page)
        self.assertRegex(css, r"#title \{ flex: 0 1 auto; min-width: 0; overflow: hidden; text-overflow: ellipsis;")  # a long name leaves the buttons alone

    def test_page_late_hire_answer_leaves_another_team_alone(self):
        if not shutil.which("node"):
            self.skipTest("node not installed")
        src = (ROOT / "members.js").read_text()
        js = r"""
let team, wantMember, resets, loads, answer;
const location = {}, els = {}, $ = id => els[id] ||= {value: "", reset() { resets++; }};
const guard = f => f, api = () => new Promise(r => answer = r), loadMembers = async () => { loads++; }, loadOverview = () => {}, poll = f => f;
""" + src[src.index('$("hire").onsubmit'):src.index("function showModels")] + r"""
const hire = async then => {
  team = "demo"; wantMember = null; location.hash = "#before"; resets = loads = 0;
  const done = $("hire").onsubmit({preventDefault() {}});
  team = then; answer({note: "ann"}); await done;
  return [location.hash, wantMember, resets, loads];
};
(async () => console.log(JSON.stringify([await hire("demo"), await hire("other"), await hire(null)])))();
"""
        out = json.loads(subprocess.run(["node", "-e", js], capture_output=True, text=True, check=True).stdout)
        left = ["#before", None, 0, 0]
        self.assertEqual(out, [["#/teams/demo/chat/ann", "ann", 1, 1], left, left])

    def test_page_stale_working_headline(self):
        import shutil
        if not shutil.which("node"):
            self.skipTest("node not installed")
        src = page_text()
        line = lambda a: src[src.index(a):src.index("\n", src.index(a)) + 1]  # noqa: E731
        js = "const ago = ts => ts + ' ago';\n" + line("const stateOf") + line("const asOf") + """
console.log(JSON.stringify([["working: x", "idle", "2 h"], ["Working: x", "failed", "2 h"], ["working: x", "idle", null],
  ["working: x", "working", "2 h"], ["working: x", "queued", "2 h"], ["done: x", "idle", "2 h"], ["", "idle", "2 h"]].map(a => asOf(...a))));"""
        out = json.loads(subprocess.run(["node", "-e", js], capture_output=True, text=True, check=True).stdout)
        self.assertEqual(out, [" · as of 2 h ago", " · as of 2 h ago", "", None, None, None, None])

    def test_page_lead_working_headline_is_fresh_while_anyone_works(self):
        import shutil
        if not shutil.which("node"):
            self.skipTest("node not installed")
        src = page_text()
        line = lambda a: src[src.index(a):src.index("\n", src.index(a)) + 1]  # noqa: E731
        draw = src[src.index("function drawStatus"):src.index("\n}\n", src.index("function drawStatus")) + 3]
        js = """const ago = () => '3 min ago', isOpen = {}, document = {}, progress = () => null, md = () => [], st = () => 0, needsOf = () => "", mateIcons = () => {};
const h = (tag, a, ...kids) => ({ tag, cls: a?.class, kids }), el = (tag, cls, text) => ({ tag, cls, textContent: text, kids: [] });
const find = (n, c) => n && typeof n === "object" ? n.cls === c ? n : (n.kids || []).map(k => find(k, c)).find(Boolean) : undefined;
const box = { dataset: {}, kids: [], contains: () => false, querySelector(s) { return find(this, s.slice(1)); }, replaceChildren(...k) { this.kids = k; } };
let members, over; const team = 't', teamOf = () => over;
""" + "".join(line("const " + n) for n in ("stateOf", "asOf", "headline", "liveState", "teamState")) + draw + """
const out = [], lead = { name: "lead", status: "working: x", status_ts: "t" };
for (const other of [{ busy: true }, { queued: 1 }, { busy: false, queued: 0 }]) {
  members = [lead, other]; drawStatus(box, lead, { state: "idle" }, "lead"); out.push(find(box, "age")?.textContent ?? null);
}
members = [lead, { busy: false }]; over = { members: [{ name: "rita", state: "working" }] };  // the overview saw the start first
drawStatus(box, lead, { state: "idle" }, "lead"); out.push(find(box, "age")?.textContent ?? null);
out.push(teamState("lead", "idle", [{ state: "working" }]), teamState("lead", "idle", [{ state: "done" }]), teamState("qa", "idle", [{ busy: true }]));
console.log(JSON.stringify(out));"""
        out = json.loads(subprocess.run(["node", "-e", js], capture_output=True, text=True, check=True).stdout)
        self.assertEqual(out, [None, None, " · as of 3 min ago", None, "working", "idle", "idle"])

    def test_page_status_notes_label_lines_become_rows(self):
        import shutil
        if not shutil.which("node"):
            self.skipTest("node not installed")
        src = page_text()
        cut = lambda a, end: src[src.index(a):src.index(end, src.index(a)) + len(end)]  # noqa: E731
        js = """const inline = s => s.includes("`") ? "inline:" + s : s, codeBox = c => "code:" + c;
const h = (tag, a, ...kids) => ({ tag, cls: a?.class, kids });
""" + cut("const needsOf", "\n};\n") + cut("function labelOf(", "\n}\n") + cut("function md(", "\n}\n") + """
const notes = ["**Now:** nothing", "- **Item:** x", "**Needs you:** none.", "**Needs you:** merge x", "**`PATH`:** y",
  "```", "**In:** code", "```", "**one two three four:** long", "**Open:**"].join("\\n");
const table = ["a | b", "--- | ---", "**Build:** package | ok", "plain | row"].join("\\n");
const rows = md(notes, true);
console.log(JSON.stringify([rows.filter(r => r.cls?.startsWith("kv")).map(r => [r.cls, ...r.kids.map(k => k.kids[0])]), JSON.stringify(rows), JSON.stringify(md(table, true)) === JSON.stringify(md(table)), JSON.stringify(md(table, true)), JSON.stringify(md(notes)).includes('"kv')]));"""
        rows, all_notes, same, table, chat = json.loads(subprocess.run(["node", "-e", js], capture_output=True, text=True, check=True).stdout)
        self.assertEqual(rows, [["kv", "Now", "nothing"], ["kv", "Needs you", "none."], ["kv kvyou", "Needs you", "merge x"],
                                ["kv", "inline:`PATH`", "y"]])
        self.assertIn("code:**In:** code", all_notes)
        self.assertTrue(same)  # a pipe-less table's bold-label row stays in the table
        self.assertIn("**Build:** package", table)
        self.assertFalse(chat)  # chat messages get no rows

    def test_page_status_notes_plain_lines(self):
        import shutil
        if not shutil.which("node"):
            self.skipTest("node not installed")
        src = page_text()
        cut = lambda a, end: src[src.index(a):src.index(end, src.index(a)) + len(end)]  # noqa: E731
        labels = ["Needs you: OK to push", "!13656 (target master): pushed", "DAPI-13739: MR", "Go-live list (before debit_enabled): a, b",
                  "!13795 DAPI-13753: closed", "Needs you: none",
                  "Needs you : approve", "Needs you:\tapprove", "Needs you:approve"]
        plain = ["Tax-rules conflicts on hold; #34 pending.", "The pipeline is green except one job: lint", "Done. Next: review", "http://x.test/a: down",
                 "see http://x.test: down", "#49: shots", "> Note: x", "| Note: x", "1) Note: x", "(see note: x) later", "Run `a: b` now", "Open:", "A" * 33 + ": x",
                 "Go (" + "x" * 48 + "): y",
                 "[Build: logs](https://example.test/jobs)"]
        js = """const inline = s => s, codeBox = c => c;
const h = (tag, a, ...kids) => ({ tag, cls: a?.class, kids });
""" + cut("const needsOf", "\n};\n") + cut("function labelOf(", "\n}\n") + cut("function md(", "\n}\n") + f"""
const text = {json.dumps(chr(10).join(labels + [""] + plain))};
console.log(JSON.stringify([md(text, true).map(r => [r.cls, r.cls === "ln" ? r.kids[0] : r.kids[0].kids[0]]), md(text)]));"""
        rows, chat = json.loads(subprocess.run(["node", "-e", js], capture_output=True, text=True, check=True).stdout)
        self.assertEqual(rows, [["kv kvyou" if x.startswith("Needs") and not x.endswith("none") else "kv", "Needs you" if x.startswith("Needs") else x.split(": ")[0]] for x in labels] + [["ln", x] for x in plain])
        self.assertEqual(chat, ["\n".join(labels + [""] + plain)])  # chat messages stay one run of text

    def test_members_serves_status_ts_for_fired_members_too(self):
        self.coteam("hire", "rita", "--role", "x")
        (self.home / "status").mkdir(exist_ok=True)
        (self.home / "status" / "rita.md").write_text("working: x")
        os.utime(self.home / "status" / "rita.md", (1750000000.5, 1750000000.5))
        self.coteam("fire", "rita")
        code = "import json; from coteam_lib import views; views.use_team('main'); print(json.dumps(views.members()))"
        got = {m["name"]: m["status_ts"] for m in json.loads(subprocess.run([sys.executable, "-c", code], cwd=ROOT, env=self.env, capture_output=True, text=True, check=True).stdout)}
        self.assertEqual(got["rita"], "2025-06-15T15:06:40+00:00")  # fired, still served

    def test_page_status_panel_is_not_rebuilt_when_the_stale_age_ticks(self):
        import shutil
        if not shutil.which("node"):
            self.skipTest("node not installed")
        src = page_text()
        line = lambda a: src[src.index(a):src.index("\n", src.index(a)) + 1]  # noqa: E731
        draw = src[src.index("function drawStatus"):src.index("\n}\n", src.index("function drawStatus")) + 3]
        js = """let now = '2 min ago'; const ago = () => now, isOpen = { member: true }, document = {}, progress = () => null, md = () => [], st = () => 0, needsOf = () => "", mateIcons = () => {};
const h = (tag, a, ...kids) => ({ tag, cls: a?.class, kids }), el = (tag, cls, text) => ({ tag, cls, textContent: text, kids: [] });
const find = (n, c) => n && typeof n === "object" ? n.cls === c ? n : (n.kids || []).map(k => find(k, c)).find(Boolean) : undefined;
let builds = 0; const box = { dataset: {}, kids: [], contains: () => false, querySelector(s) { return find(this, s.slice(1)); }, replaceChildren(...k) { builds++; this.kids = k; } };
""" + line("const stateOf") + line("const asOf") + line("const headline") + line("const liveState") + line("const teamState") + "const members = [], team = 't', teamOf = () => null;\n" + draw + """
const out = [], go = (state, ts) => { drawStatus(box, { status: "working: x", status_ts: ts }, { state }, "member"); out.push([builds, find(box, "age")?.textContent ?? null]); };
go("idle", null); go("idle", "t"); now = "4 min ago"; go("idle", "t"); go("working", "t");
console.log(JSON.stringify(out));"""
        out = json.loads(subprocess.run(["node", "-e", js], capture_output=True, text=True, check=True).stdout)
        self.assertEqual(out, [[1, ""], [1, " · as of 2 min ago"], [1, " · as of 4 min ago"], [2, None]])

    def artifacts_js(self, script):
        """Runs `script` over the page's route() and Artifacts code with a fake DOM; it prints JSON."""
        if not shutil.which("node"):
            self.skipTest("node not installed")
        rail = (ROOT / "rail.js").read_text()
        members = (ROOT / "members.js").read_text()
        js = r"""
let focused = null;
const node = (tag, props, kids) => ({tag, props: {...props}, kids: kids.flat(Infinity).filter(k => k !== false && k != null && k !== ""), value: "",
  classList: {add() {}, remove() {}, toggle() {}}, setAttribute(k, v) { this.props[k] = v; }, removeAttribute(k) { delete this.props[k]; },
  append(...k) { this.kids.push(...k); }, replaceChildren(...k) { this.kids = k; }, querySelectorAll() { return []; }, focus() { focused = this; }});
const h = (tag, props, ...kids) => node(tag, props || {}, kids), el = (tag, cls, text) => h(tag, {class: cls}, text);
const els = {}, $ = id => els[id] ||= node("div", {}, []);
$("f-prev").hidden = true;  // as in index.html
let dialog = null;
const keys = [], document = {addEventListener: (type, f) => keys.push(f), querySelector: () => dialog};
// Escape as the page gets it: from body unless a target is given
const esc = more => { const e = {key: "Escape", target: {matches: () => false}, preventDefault() { this.defaultPrevented = true; }, ...more}; keys.forEach(f => f(e)); return !!e.defaultPrevented; };
let pageN = 50, showMore;
const byFolder = ts => [["", ts]], PAGE = 50, paged = (id, key, items, draw, redraw) => (showMore = redraw, items.slice(0, pageN).map(draw)), history = {replaceState(s, t, url) { location.hash = url; }};
const location = {hash: ""}, window = {scrollTo() {}};
const poll = fn => () => fn(), ago = ts => "ago " + ts.slice(8, 10), agoShort = ago, stamp = ts => ts, time = ts => ts, viewImage = () => {}, IMG = /\.png$/, fileUrl = (f, t) => `${t}:${f.path}`;
const md = text => [el("md", "", text)];
""" + members[members.index("let journal = []"):members.index("async function loadJournal")] + members[members.index("// ---------- artifacts page"):members.index("// ---------- live page")] + r"""
let view = "dash", team = null, tab = "chat", flash = "", members = [], current = null, wantMember = null;
const noop = () => {}, setTitle = noop, switchTeam = t => { team = t; }, drawPanel = noop, drawTeamHead = noop, drawNewTeam = noop, openAppSettings = noop, paintBlocks = noop, drawRail = noop, drawDash = noop, drawTeams = noop, drawAutomations = noop, showJournal = noop, plugLeave = noop, composerCheck = noop;
const TEAM_PANELS = ["chat", "settings", "hire"];
""" + rail[rail.index("function route()"):rail.index('window.addEventListener("hashchange", route)')] + r"""
const text = n => typeof n === "string" ? n : n.kids.map(text).concat(n.textContent || []).join(" ");
const shown = () => $("f-list").kids.length ? $("f-list").kids.map(text) : [$("f-empty").textContent];
const all = (n, tag) => typeof n === "string" ? [] : [...(n.tag === tag ? [n] : []), ...n.kids.flatMap(k => all(k, tag))];
const tick = () => new Promise(r => setTimeout(r));
const show = kind => $("f-kind").onclick({target: {dataset: {kind}}, currentTarget: {children: []}});
""" + script
        return json.loads(subprocess.run(["node", "-e", js], capture_output=True, text=True, check=True).stdout)

    def test_page_artifacts_merges_every_teams_files_and_links(self):
        page = page_text()
        self.assertIn('const TEAM_PANELS = ["chat", "settings", "hire"]', page)
        for gone in ("tab-files", "Files & links</", '"Files & links"', "loadFiles", "teamFiles"):
            self.assertNotIn(gone, page)
        out = self.artifacts_js(r"""
const over = {teams: [{id: "a", name: "A", members: [{name: "dev", display: "Dev"}]}, {id: "b", name: "B", archived: "2026-01-01", members: []}, {id: "c", name: "C", members: []}]};
let gate;  // holds team c's replies
const api = async (url, body, t) => {
  if (t === "c") { await gate; throw new Error("boom"); }
  if (url === "/api/files") return t === "a" ? [{path: "/w/x/a.png", exists: true, size: 3, by: "dev", ts: "2026-01-01"}] : [];
  return t === "a" ? [{url: "javascript:1", label: "bad", by: "dev", ts: "2026-01-09"}] : [{url: "https://b/pr/1", label: "PR 1", by: "gone", ts: "2026-01-02"}];
};
(async () => {
  location.hash = "#/artifacts/b"; show("links"); route();
  const out = [artTeam, view];
  await loadArtifacts();
  out.push(shown(), $("f-team").kids.map(text), $("nav-artifacts").href);
  location.hash = "#/artifacts"; show(""); route(); out.push(shown(), $("f-note").textContent);
  $("f-team").value = "a"; $("f-team").onchange(); out.push(shown(), location.hash);
  artTeam = "nope"; drawArtifacts(); out.push($("f-note").textContent.split(". ")[0], shown().length);
  location.hash = "#/teams/a/chat"; route(); out.push($("nav-artifacts").href);
  let release; gate = new Promise(r => release = r); artifacts = [];
  const loading = loadArtifacts(); await tick();
  artTeam = "a"; drawArtifacts(); out.push(shown());  // a team shows while another is still loading
  artTeam = "c"; drawArtifacts(); out.push(shown());
  release(); await loading;
  over.teams = over.teams.filter(t => t.id !== "b"); artTeam = "b"; drawArtifacts();  // deleted, not yet reloaded
  out.push($("f-team").kids.map(text), shown());
  console.log(JSON.stringify(out));
})();
""")
        link, file = "↗ PR 1 b/pr/1 B (archived) gone  ago 02", "PNG a.png w/x/ A Dev 3 B ago 01"
        self.assertEqual(out, [
            "b", "artifacts",
            [link], ["All teams", "A", "B (archived)", "C"], "#/artifacts",
            [link, file], "Not loaded: C (boom)",  # newest first; a javascript: URL is dropped
            [file], "#/artifacts/a",
            'No team "nope": showing all teams', 2,
            "#/artifacts/a",
            [file], ["Loading…"],
            ["All teams", "A", "C"], [file]])

    def test_page_artifacts_sorts_by_when_and_previews_the_picked_row(self):
        out = self.artifacts_js(r"""
const over = {teams: [{id: "a", name: "A", members: []}]};
const file = (name, day, more) => ({path: "/w/docs/" + name, exists: true, size: 9, by: "dev", ts: "2026-01-0" + day, ...more});
const files = [file("a.png", 1), file("notes.md", 5), file("gone.csv", 4, {exists: false, size: 0}), file("lost.csv", 3), file("paper.pdf", 2), file("huge.html", 7, {size: 2 ** 21})];
const api = async url => url === "/api/files" ? files : [{url: "https://x/pr/1", label: "PR 1", by: "dev", ts: "2026-01-06"}];
const asked = [];
let size = 100, cancelled = 0;
const fetch = async url => (asked.push(url), url.endsWith("lost.csv") ? {ok: false, json: async () => ({error: "not one of the team's files"})}
  : {ok: true, headers: {get: () => String(size)}, body: {cancel: () => cancelled++},
     text: async () => Array.from({length: 40}, (_, i) => "line " + (i + 1)).join("\n")});
const nameOf = tr => text(all(tr, "button")[0]).split(" ")[0];
const names = () => $("f-list").kids.map(nameOf);
const marked = () => $("f-list").kids.filter(tr => tr.props["aria-current"]).map(nameOf);
const row = name => $("f-list").kids.find(tr => nameOf(tr) === name);
const pick = async name => { row(name).props.onclick({target: {closest: () => null}}); await tick(); return text($("f-prev")); };
const opens = () => all($("f-prev"), "a").filter(a => a.props.class === "btn small").map(a => [a.props.href, a.props.onclick === viewImage]);
(async () => {
  route.call(null, location.hash = "#/artifacts");
  await loadArtifacts();
  const out = {newest: names(), sort: $("f-th-when").props["aria-sort"], hidden: $("f-prev").hidden};
  $("f-when").onclick(); out.oldest = names(); out.sortOld = $("f-th-when").props["aria-sort"];
  $("f-when").onclick();
  out.png = await pick("a.png"); out.pngImg = all($("f-prev"), "img").map(i => i.props.src); out.pngOpen = opens(); out.current = marked();
  out.md = await pick("notes.md"); out.mdBody = all($("f-prev"), "md").map(m => text(m).split("\n").slice(-1)[0]); out.mdOpen = opens();
  out.link = await pick("PR"); out.linkOpen = opens(); out.linkImg = all($("f-prev"), "img").length;
  out.missing = await pick("gone.csv"); out.missingOpen = opens(); out.missingRow = text(row("gone.csv"));
  out.lost = await pick("lost.csv");
  out.pdf = await pick("paper.pdf"); out.huge = await pick("huge.html");
  out.asked = asked;
  const kept = $("f-prev").kids; drawArtifacts(); out.kept = $("f-prev").kids === kept;  // a redraw leaves the panel as it is
  show("links"); out.filtered = $("f-prev").hidden;
  show(""); out.back = $("f-prev").hidden;
  dialog = {}; out.kept_open = [esc()]; dialog = null;  // a dialog, a text field or a handler before this one keeps its Escape
  out.kept_open.push(esc({target: {matches: s => s.includes("input")}}), esc({defaultPrevented: true}) && $("f-prev").hidden);
  view = "team"; out.kept_open.push(esc()); view = "artifacts";
  esc(); out.closed = [$("f-prev").hidden, marked(), focused === artRows.get("a /w/docs/huge.html").btn];
  out.kept_open.push(esc());  // nothing open: nothing taken
  out.asked = [...asked]; await pick("notes.md"); asked.length = 0;
  showArtifacts(false); await tick(); out.stayed = asked.length;
  size = 2 ** 21; showArtifacts(true); await tick(); out.reopened = [asked.length, cancelled, text($("f-prev"))];
  pageN = 1; drawArtifacts(); esc();  // the picked row is past the page
  out.offPage = focused === $("f-when");
  drawArtifacts(); pageN = 3; showMore(); out.more = focused === [...artRows.values()][1].btn;
  console.log(JSON.stringify(out));
})();
""")
        self.assertEqual(out["newest"], ["huge.html", "PR", "notes.md", "gone.csv", "lost.csv", "paper.pdf", "a.png"])
        self.assertEqual(out["oldest"], out["newest"][::-1])
        self.assertEqual((out["sort"], out["sortOld"], out["hidden"]), ("descending", "ascending", True))
        self.assertEqual(out["pngImg"], ["a:/w/docs/a.png"])
        self.assertEqual(out["pngOpen"], [["a:/w/docs/a.png", True]])
        self.assertEqual(out["current"], ["a.png"])
        self.assertIn("/w/docs/a.png", out["png"])
        self.assertEqual(out["mdBody"], ["line 30"])  # the first 30 lines, through md()
        self.assertIn("First lines of the file.", out["md"])
        self.assertEqual(out["mdOpen"], [["a:/w/docs/notes.md", False]])
        self.assertIn("https://x/pr/1", out["link"])
        self.assertEqual((out["linkOpen"], out["linkImg"]), ([["https://x/pr/1", False]], 0))
        self.assertIn("This file is missing, last seen ago 04.", out["missing"])
        self.assertEqual(out["missingOpen"], [])
        self.assertIn("missing", out["missingRow"])
        self.assertIn("Could not load: not one of the team's files", out["lost"])
        self.assertIn("No preview for this kind of file.", out["pdf"])
        self.assertIn("Too big to preview.", out["huge"])
        self.assertEqual(out["asked"], ["a:/w/docs/notes.md", "a:/w/docs/lost.csv"])  # only text files that exist and aren't huge
        self.assertEqual((out["kept"], out["filtered"], out["back"]), (True, True, False))
        self.assertEqual(out["closed"], [True, [], True])
        self.assertEqual(out["kept_open"], [False] * 5)
        self.assertEqual(out["stayed"], 0)
        self.assertEqual(out["reopened"][:2], [1, 1])  # opening the page fetches again, and a file that grew is dropped
        self.assertIn("Too big to preview.", out["reopened"][2])
        self.assertTrue(out["offPage"])
        self.assertTrue(out["more"])  # Show more: focus on the first new row

    def test_page_artifacts_names_links_by_their_path_and_shows_paths_from_the_team_folder(self):
        out = self.artifacts_js(r"""
const over = {teams: [{id: "a", name: "A", home: "/h/teams/a", members: []}]};
const link = (url, label) => ({url, label, by: "dev", ts: "2026-01-01"});
const api = async url => url === "/api/files" ? [{path: "/h/teams/a/docs/plan.md", exists: true, size: 2048, by: "dev", ts: "2026-01-02"},
    {path: "/scratch/teams/a/src/notes.md", exists: true, size: 1, by: "dev", ts: "2025-01-01"}]
  : [link("https://x.example/api/issues/7", "x.example"), link("https://docs.google.com/document/d/1abc/edit", "docs.google.com"), link("https://y.example/", "y.example"), link("https://z.example/g/pull/9", "PR #9"), link("http://[bad", "bad")];
(async () => {
  location.hash = "#/artifacts"; route(); await loadArtifacts();
  const names = $("f-list").kids.map(tr => text(all(tr, "button")[0])), count = $("f-count").textContent;
  $("f-list").kids[0].props.onclick({target: {closest: () => null}});
  const shown = [text($("f-prev")), text($("f-list").kids[0])];
  $("f-list").kids.at(-1).props.onclick({target: {closest: () => null}});
  const outside = text($("f-prev")), body = node("div", {}, []);
  globalThis.fetch = async () => ({ok: true, headers: {get: () => "1"}, text: async () => "# T\n\nbody\n```\n# c\n\nd\n```\n## U\n\ne\n```\n# f\n\ng"});
  await previewText("x.md", body, true);
  console.log(JSON.stringify([names, count, ...shown, outside, body.kids[0].kids[0]]));
})();
""")
        names, count, preview, row, outside, markdown = out
        self.assertEqual(names, ["plan.md", "issues/7", "document/1abc", "y.example", "PR #9", "bad", "notes.md"])
        self.assertEqual(count, "7 items")
        self.assertIn(" a/docs/plan.md ", preview)
        self.assertNotIn("/h/teams", preview)
        self.assertIn(" /scratch/teams/a/src/notes.md ", outside)  # not the team's folder, though it looks like one
        self.assertIn("Written by dev, 2026-01-02", preview)
        self.assertEqual(row, "MD plan.md a/docs/ A dev 2 kB ago 02")
        self.assertEqual(markdown, "# T\nbody\n```\n# c\n\nd\n```\n## U\ne\n```\n# f\n\ng")  # fences keep theirs, an unclosed one too

    def test_page_shows_the_logo_inline_and_keeps_its_title(self):
        page = page_text()
        brand = page[page.index('<div class="brand" role="img" aria-label="coteam">'):]  # named once, on the group
        brand = brand[:brand.index("</div>")]
        for line in (ROOT / "logo" / "coteam.svg").read_text().splitlines():  # same drawing as the logo file
            if line.lstrip().startswith(("<rect", "<path")):
                self.assertIn(line.strip(), brand)
        self.assertIn("<title>coteam</title>", page)

    def test_page_member_status_panel_gets_no_live_line_on_the_lead_tab(self):
        page = page_text()  # a live line alone would unhide an empty panel
        self.assertIn('drawStatus($("status"), other, other && state(other.name), "member")', page)
        self.assertIn('const other = m?.name === "lead" ? null : m;', page)

    def test_page_ctx_shows_the_compaction_limit(self):
        page = page_text()  # the composer's ring; "ctx 48k of 200k" in its tooltip
        self.assertIn("`ctx ${tok(c.tokens)} of ${tok(cut)}: ", page)
        self.assertNotIn("c.tokens / c.window", page)

    def test_page_turns_member_names_into_mention_chips(self):
        page = page_text()
        fn = page[page.index("const mention = "):page.index("function inline")]
        self.assertIn("list.find(x => x.name === t.slice(1))", fn)  # only real members
        self.assertIn("(?<=\\W)", fn)  # word start only: a@qa.com stays text
        self.assertIn('class: "mention"', fn)
        self.assertIn("mention(m.name, t, id)", fn)
        self.assertIn('onclick: () => { location.hash = `#/teams/${t || team}/chat/${name}`; }', fn)  # a link, from Activity too
        journal = page[page.index("function drawJournal"):]
        self.assertIn("[mention(by.name, text.slice(0, len), j.t.id), chips(text.slice(len))] : chips(text)", journal)  # Activity lines use the same chips
        self.assertIn("named ? named.test(l) : journalLine(l, j.members).by?.name === who", journal)  # by author, unless "mentioning" is picked
        self.assertNotIn("innerHTML", fn)
        self.assertIn("mentions(p)", page[page.index("function inline"):page.index("// Copy:")])  # code spans are split out first
        self.assertTrue((ROOT / "lead.md").read_text().count("@name (e.g. @qa)"))

    @unittest.skipUnless(shutil.which("node"), "needs node")
    def test_page_report_card(self):
        src, members = page_text(), (ROOT / "members.js").read_text()
        js = """const h = (tag, props, ...kids) => ({ tag, ...props, kids: kids.flat(Infinity).filter(k => k != null && k !== false && k !== ""), replaceWith(n) { this.now = n; }, append(...k) { this.kids.push(...k); } });
const el = (tag, cls, text) => h(tag, { class: cls }, text), lineIcon = () => h("svg"), md = s => s, copyText = async () => {}, uiZoom = () => 1;
const fileUrl = f => f.path, viewImage = () => {}, toBottom = () => {};
let thumbWait = [], thumbsBusy = false, pinned = false, view = "team", team = "t", files = [];
const api = async () => files, chatImages = () => [];
""" + re.search(r"^const IMG = .*", members, re.M).group() + "\n" + src[src.index("function thumb("):src.index("// Messages waiting for the selected member")] \
            + src[src.index("function inline("):src.index("// Copy:")] + src[src.index("// A report of finished work"):src.index("function draw(")] + r"""
const text = c => typeof c === "string" ? c : c.kids.map(text).join("");
const find = (n, cls, out = []) => { if (n.class?.split(" ").includes(cls)) out.push(n); for (const k of n.kids || []) if (k.kids) find(k, cls, out); return out; };
const full = "Branch: `coteam/front-x`\nCommit: 4d86ae5f00\nTests: Ran 321 tests in 20s OK (skipped=1)\nScreenshots: /tmp/a.png, /x/uploads/front/20260101-120000-abcdef-b.png, /tmp/run.log\nNot checked: WebKit\n\nWhat changed:\n- a card";
const report = reportOf(full), none = [
  "Done.\nBranch: x", "Tests: 3 passed\n\nmore", "Commit: message wording fixed", "Branch: new parser for reports", " Branch: x", "branch: x", "Branch:", "Not checked: x\n"].map(reportOf);
const badge = s => testResult(s);
const card = reportCard(report, new Date().toISOString());
const chips = find(card, "rc-chip").map(c => [c.tag, text(c)]);
const waiting = thumbWait.map(p => p.path), chip = thumbWait[0].chip;
const gone = find(card, "rc-shots")[0].kids[1];  // another team's upload: the picture is a 404
gone.kids[0].onerror();
(async () => {
  await showThumbs();
  const early = [!!chip.now, thumbWait.length];
  files = [{ path: "/tmp/a.png", exists: true }];
  await showThumbs();
  const prose = s => { const c = find(reportCard({ Branch: "x", Tests: s }, ""), "prose")[0]; return [c.title === s, c.kids[1].kids.map(k => typeof k === "string" ? k : [k.tag, text(k)])]; };
  console.log(JSON.stringify({ prose: ["`./check.sh` green", "./tools/check.sh green, build `proto/build/obby-yard-slice-long-name.rbxl` ok", "x".repeat(59) + "` tail", "x".repeat(59) + "`tail`", "x".repeat(55) + "`code`", "one ` stray"].map(prose), report, none, chips, waiting, early, late: [chip.now.tag, chip.now.title, thumbWait.length], nc: text(find(card, "rc-nc")[0]),
    shots: find(card, "rc-shots")[0].kids.map(k => k.tag), gone: [gone.now.tag, gone.now.class, text(gone.now)], crlf: reportOf("Branch: x\r\nCommit: 4d86ae5\r\n\r\ndone"),
    tests: ["Ran 5 tests in 1s\n OK", "Ran 214 tests FAILED (failures=1, errors=1, skipped=2, expected failures=3)", "2 failed, 212 passed", "212 passed / 0 failed, 1 skipped", "12 passed, 1 error", "Ran 5 tests in 1s OK (expected failures=2)"].map(badge),
    unsure: ["all green", "212/214 passed", "2 of 214 failed", "1,214 passed", "3 passed and 4 passed", "Ran 3 tests OK; lint: 1 failed", "Ran 3 tests OK, Ran 4 tests FAILED (failures=1)", "Ran 3 tests FAILED", "5 passed, FAIL",
      "5 passed, 1 failure", "5 passed, 2 of 7 failed", "Ran 3 tests OK; 1 failure in lint", "5 passed, 1 timed out"].map(badge) }));
})();
"""
        out = json.loads(subprocess.run(["node", "-e", js], capture_output=True, text=True, check=True).stdout)
        self.assertEqual(out["report"], {"Branch": "coteam/front-x", "Commit": "4d86ae5f00", "Tests": "Ran 321 tests in 20s OK (skipped=1)", "Not checked": "WebKit",
                                         "Screenshots": "/tmp/a.png, /x/uploads/front/20260101-120000-abcdef-b.png, /tmp/run.log", "rest": "What changed:\n- a card"})
        self.assertEqual(out["none"], [None] * 8)  # anything else stays plain text
        self.assertEqual(out["chips"], [["span", "coteam/front-x"], ["button", "4d86ae5"], ["span", "320 passed1 skipped"], ["span", "/tmp/a.png"], ["span", "/tmp/run.log"]])
        self.assertEqual(out["shots"], ["span", "a", "span"])  # an upload is a thumbnail at once
        self.assertEqual(out["gone"], ["span", "rc-chip path", "/x/uploads/front/20260101-120000-abcdef-b.png"])  # not a dead link
        self.assertEqual(out["crlf"], {"Branch": "x", "Commit": "4d86ae5", "rest": "done"})
        self.assertEqual(out["waiting"], ["/tmp/a.png"])  # a .log is never a picture
        self.assertEqual((out["early"], out["late"]), ([False, 1], ["a", "/tmp/a.png", 0]))  # a team file once the list has it
        self.assertEqual(out["nc"], "Not checked: WebKit")
        self.assertEqual(out["tests"], [{"ok": "5 passed", "skipped": 0}, {"bad": "2 of 214 failed", "skipped": 2}, {"bad": "2 of 214 failed", "skipped": 0},
                                        {"ok": "212 passed", "skipped": 1}, {"bad": "1 of 13 failed", "skipped": 0}, {"ok": "3 passed", "skipped": 0}])
        self.assertEqual(out["unsure"], [None] * 13)  # never a green badge on a guess
        self.assertEqual(out["prose"], [[True, [["code", "./check.sh"], " green"]],  # words it can't read: text, with `code` as code
                                        [True, ["./tools/check.sh green, build ", ["code", "proto/build/obby-yard-slice-l"], "…"]],  # the cut closes its code span
                                        [True, ["x" * 59 + "`", "…"]],  # a stray one, with none past the cut, stays
                                        [True, ["x" * 59, "…"]], [True, ["x" * 55, ["code", "code"], "…"]], [True, ["one ` stray"]]])
        self.assertIn('const report = from !== " you" && e.from !== "coteam" && ["msg", "reply"].includes(e.kind) && reportOf(e.text)', src)  # agents' words only

    def test_page_folds_only_long_messages_from_other_members(self):
        page = page_text()
        self.assertIn('from === " peer" && ["msg", "reply"].includes(e.kind)) { foldPeer(', page)
        fold = page[page.index("function foldPeer"):page.index("async function loadLog")]
        self.assertIn('"aria-expanded"', fold)
        self.assertIn("scrollHeight <= body.clientHeight + line", fold)  # short ones lose the fold and get no button
        self.assertNotIn("innerHTML", fold)

    def test_page_pins_live_in_the_chat_header_and_open_over_the_log(self):
        page, css = page_text(), (ROOT / "app.css").read_text()
        self.assertRegex(page, r'id="pinbtn" type="button" aria-expanded="false" aria-controls="pins" hidden></button>\s*<button class="small" id="terminal"[^>]*>Terminal</button>\s*<button class="small" id="stop"')
        self.assertIn('<div id="logbox"><div id="pins"', page)
        self.assertIn("#pins { position: absolute;", css)  # takes no row of its own
        fn = page[page.index("function drawPins"):page.index("async function loadPins")]
        self.assertIn("btn.hidden = dock || !pins.length;", fn)
        self.assertIn("box.hidden = dock ? !pins.length : !pinsOpen;", fn)
        self.assertIn("(at === btn && !pins.length)", fn)  # the last pin removed under a focused button
        switch = page[page.index("function switchTeam"):]
        self.assertIn("pins = []; drawPins();", switch[:switch.index("\n}")])  # the old team's pins go at once
        self.assertIn("pin(true);", switch[:switch.index("\n}")])  # and its jump-down button
        self.assertIn('e.key !== "Escape" || !pinsOpen', fn)
        self.assertRegex(page[page.index("async function jumpPin"):], r"if \(!b\) return;.*\n  closePins\(\);")

    def test_page_toasts_only_other_teams_leads_after_the_first_poll(self):
        page = page_text()
        self.assertIn('role="status" aria-live="polite"', page)
        self.assertIn('m.name === "lead"', page)
        self.assertIn('ts && prev !== undefined && ts > prev && !(looking && view === "team" && team === t.id)', page)
        self.assertIn('leadTs[t.id] = ts || prev || ""', page)  # a baseline even before the lead's first answer

    def test_page_toast_baseline_is_seeded_while_the_page_is_hidden(self):
        if not shutil.which("node"):
            self.skipTest("node not installed")
        app = (ROOT / "app.js").read_text()
        i = app.index("function toastLeads")
        js = """let over, view = "dash", team, shown = [], document = {hidden: true, hasFocus: () => true};
const toast = (t, m) => shown.push(m.answer.ts), window = {};
""" + "\n".join(re.findall("^(?:const leadTs|const appNotify) = .*", app, re.M)) + "\n" + app[i:app.index("\n}\n", i) + 3] + """
const poll = ts => { over = {teams: [{id: "t", members: [{name: "lead", answer: ts && {ts}}]}]}; toastLeads(); };
poll(); poll("1"); const hidden = shown.length;
document.hidden = false; poll("1");
const one = (id, ts, more) => { over = {teams: [{id, members: ts ? [{name: "lead", answer: {ts}}] : [], ...more}]}; toastLeads(); };
document.hidden = true; one("broken", "", {unreadable: true}); one("constructor"); one("constructor", "2");
document.hidden = false; one("broken", "9"); one("constructor", "2"); console.log(JSON.stringify([hidden, shown]));"""
        self.assertEqual(json.loads(subprocess.run(["node", "-e", js], capture_output=True, text=True, check=True).stdout), [0, ["1", "2"]])

    def test_page_toasts_stay_clear_of_the_composer_and_cap_the_stack(self):
        page = page_text()
        self.assertIn("#toasts { top: 72px; right: 16px; }", page)  # not bottom-right, where Send is
        self.assertIn("if (box.children.length >= 3) box.firstChild.remove();", page)
        self.assertIn('h("i", { class: "av", "aria-hidden": "true" }', page)  # the initial isn't read out
        self.assertIn(".toast:hover::after { animation: none; }", page)  # the bar restarts with the timer

    def test_page_send_is_guarded_and_poll_errors_clear_only_their_own_text(self):
        page = page_text()
        self.assertIn("if (sending) return;", page)  # a second Enter while the first is in flight
        self.assertIn("finally { sending = false; }", page)
        self.assertIn("pollErr.get(fn) === $(\"err\").textContent", page)  # a poll never clears an action's error

    def test_page_jump_button_follows_pinned_and_keeps_new_as_its_own_flag(self):
        page = page_text()
        self.assertIn("b.hidden = pinned;", page)  # shown whenever the log is scrolled up
        self.assertIn("Jump to the latest message", page)
        self.assertIn("newmsg: unseen", page)  # a chat we come back to keeps its 'new' state
        self.assertNotIn('$("newmsg").hidden', page)

    def test_page_log_pins_again_when_a_shrink_leaves_the_reader_at_the_bottom(self):
        # the scroll handler under node: a reader who went up a little is not pulled down, but when the content under them goes (a
        # draft) the browser clamps scrollTop to the new bottom, which is a scroll "up": the log is at the bottom, so the round ↓ goes
        import shutil
        if not shutil.which("node"):
            self.skipTest("node not installed")
        chat = (ROOT / "chat.js").read_text()
        js = """const els = {}, $ = id => els[id] ||= { hidden: true, classList: { toggle() {} }, setAttribute() {}, removeAttribute() {} };
let pinned = true, lastTop = 1000, tab = "chat", logKey = null, lineWait = null; const markSoon = () => {}, catchUp = () => {};
""" + chat[chat.index("function restoreScroll"):chat.index("const unreadLine")].split("// The one place")[0] + chat[chat.index("let unseen = false;"):chat.index("// A pinned log stays at the bottom")] + """
const log = $("log"), out = [];
const scroll = (top, height) => { Object.assign(log, { scrollTop: top, scrollHeight: height, clientHeight: 500 }); log.onscroll({ target: log }); out.push([pinned, !$("newmsg").hidden]); };
scroll(1000, 1500);  // at the bottom
scroll(995, 1500);   // up 5 px during a streaming answer: unpinned, the button is there
scroll(970, 1500);   // up some more
scroll(900, 1400);   // the content below went: clamped to the new bottom
scroll(895, 1400);   // up 5 again: a reader again
scroll(898, 1400);   // down to 2 px from the bottom: pinned
scroll(850, 1400);   // up
scroll(850, 1350);   // the same scrollTop: not a movement, no change
// a real one-screen-pixel move up after a jump left the log unpinned at the bottom (interface size 16: 0.625 px): stays unpinned
scroll(1000, 1500); pin(false); scroll(999.375, 1500);
// size 15: the clamp lands at 998.4 where the maximum reads 1000: still the bottom
scroll(1100, 1600); scroll(1060, 1600); scroll(998.4, 1500);
// leaving an unpinned chat above a draft and reopening it: the saved place is past the new maximum
let top = 0, max = 1000;
Object.defineProperty(log, "scrollTop", { get: () => top, set: v => { top = Math.min(v, max); } });
Object.assign(log, { offsetParent: {}, scrollHeight: 1500, clientHeight: 500 }); pin(false); lastTop = 1060; restoreScroll(); out.push([pinned, !$("newmsg").hidden, lastTop]);
pin(false); lastTop = 900; restoreScroll(); out.push([pinned, !$("newmsg").hidden, lastTop]);  // a place that still exists is kept
console.log(JSON.stringify(out));
"""
        out = json.loads(subprocess.run(["node", "-e", js], capture_output=True, text=True, check=True).stdout)
        self.assertEqual(out, [[True, False], [False, True], [False, True], [True, False], [False, True], [True, False], [False, True], [False, True],
                               [True, False], [False, True], [True, False], [False, True], [True, False], [True, False, 1000], [False, True, 900]])

    def test_page_jump_to_an_entry_keeps_a_log_that_fits_pinned(self):
        # showEntry (pins, search hits, a moved message's stub link) unpinned even when the log can't scroll, so a short chat got the ↓
        import shutil
        if not shutil.which("node"):
            self.skipTest("node not installed")
        chat = (ROOT / "chat.js").read_text()
        i = chat.index("function showEntry")
        js = """let pinned = true, lastTop = 0; const pin = v => { pinned = v; }, out = [];
""" + chat[i:chat.index("\n}\n", i) + 3] + """
const log = { offsetTop: 0, scrollTop: 0, scrollHeight: 400, clientHeight: 500 }, $ = () => log, box = { offsetTop: 100, classList: { add() {}, remove() {} } };
showEntry(box); out.push(pinned);  // fits: the message is in view at the bottom
Object.assign(log, { scrollHeight: 1500 }); Object.defineProperty(log, "scrollTop", { get() { return 94; }, set() {} });
showEntry(box); out.push(pinned);  // a taller log, jumped to the middle
console.log(JSON.stringify(out));
"""
        out = json.loads(subprocess.run(["node", "-e", js], capture_output=True, text=True, check=True).stdout)
        self.assertEqual(out, [True, False])

    def test_page_log_ignores_its_own_scroll_event_and_follows_layout_when_pinned(self):
        page = page_text()
        self.assertIn("if (l.scrollTop !== lastTop) {", page)  # a scroll with no movement never unpins
        self.assertIn("else if (pinned && dist >= 1) toBottom();", page)  # a restore measured in a taller box lands short
        self.assertIn('new ResizeObserver(() => { if (pinned && $("log").offsetParent) toBottom(); }).observe($("log"))', page)
        self.assertIn('...(noComposer ? [" ", badge(m, shownModel(m, state(m.name)))] : [])', page)  # no badge beside the model button
        self.assertIn(":root:not([data-theme=light]) #newmsg.round", page)  # dark-only contrast
        self.assertRegex(page, r"#newmsg\.round \{[^}]*justify-content: center;")  # the base button rule only centers vertically

    def test_page_sidebar_fold_is_a_button_remembered_before_first_paint(self):
        page = page_text()
        self.assertIn('<button id="fold" type="button" aria-label="Fold the teams tree" aria-expanded="true">', page)
        self.assertLess(page.index('localStorage.getItem("coteam.fold")'), page.index("</head>"))  # no flash on reload
        self.assertIn('localStorage.setItem("coteam.fold"', page)

    def test_page_lists_teams_by_folder_and_folds_folders_in_the_rail(self):
        page = page_text()
        self.assertIn('["folder", "Folder"', page)  # a settings field, so the new-team form has it too
        self.assertIn('"aria-expanded": String(!shut)', page)
        self.assertIn('localStorage.setItem(FOLDED', page)
        self.assertIn("keepFocus(rt, () => rt.replaceChildren(...out))", page)  # a redraw keeps keyboard focus in the rail
        self.assertIn('"data-k": `f:${f}`', page)  # a folder named "t:a" isn't team a's link
        self.assertIn("!shut || (view === \"team\" && team === t.id))", page)  # the open team stays visible
        self.assertIn('h("div", { class: f === ARCH ? "fgroup archived" : f === FAVS ? "fgroup favs" : "fgroup" }', page)  # a folder's heading and its teams are one group
        self.assertIn("#tree .fgroup .team { padding-left:", page)  # teams under a folder are indented
        # a current team's bar stands clear of its name, and the link it widens doesn't take the chevron's clicks
        self.assertIn('#tree .th a[aria-current="page"] { margin-left: -4px; padding-left: 8px; }', page)
        self.assertRegex(page, r"#tree \.tw \{[^}]*position: relative;")
        self.assertIn("folded = Object.create(null)", page)  # a folder named __proto__ must work
        self.assertNotIn("list.map(row)", page)  # map would pass the index as a second argument
        self.assertNotIn("infolder", page)  # the old indent rule is gone
        self.assertEqual(page.count("byFolder(teams)"), 4)  # tree, teams page and quick switcher

    def test_page_answers_are_tagged_with_what_they_reply_to(self):
        page = page_text()
        self.assertIn('h("button", { class: "answers", type: "button", onclick: () => src.scrollIntoView', page)  # a keyboard-reachable button
        self.assertIn('if (name === "lead") box.classList.add("quiet")', page)  # the lead's chat dims member reports...
        self.assertNotIn('src._in.from !== "you") box.classList.add("quiet")', page)  # ...not the lead's own summaries
        self.assertIn("lastIn = [...old.nodes].reverse().find(n => n._in)", page)  # survives the chat cache
        self.assertIn(".entry.quiet", page)

    def test_page_theme_lives_in_settings_and_is_applied_before_first_paint(self):
        page = page_text()
        self.assertNotIn('id="theme"', page)  # no button in the rail header: the theme is only on the Settings page
        self.assertNotIn("#theme", page)
        self.assertIn('h("input", { type: "radio", name: "theme"', page)
        self.assertNotIn("@media (prefers-color-scheme", page)  # one light palette, under data-theme
        self.assertIn(":root[data-theme=light] { color-scheme: light;", page)
        self.assertLess(page.index('localStorage.getItem("coteam.theme")'), page.index("</head>"))  # no flash on reload
        self.assertIn('matchMedia("(prefers-color-scheme: light)").addEventListener("change"', page)  # Auto follows the OS live
        self.assertIn('localStorage.setItem("coteam.theme"', page)

    def test_page_fields_are_16px_on_a_phone_so_ios_does_not_zoom_in(self):
        # iOS Safari zooms in on focus when a field's font is under 16px and stays zoomed: Send falls off the right edge.
        # The suite can't lay out a page, so this checks the rule sits in the phone media query (the layout was checked in headless Chrome)
        page = page_text()
        phone = page[page.index("@media (max-width: 1000px) {"):page.index("/* plan limits")]
        self.assertIn("input, textarea, select { font-size: 16px; }", phone)

    def test_page_phone_keeps_clear_of_the_status_bar_and_home_indicator(self):
        # layout checked in headless Chrome with safe-area insets; here: the viewport opts in and the phone rules use the insets
        page = page_text()
        self.assertIn("viewport-fit=cover", page)
        phone = page[page.index("@media (max-width: 1000px) {"):page.index("/* plan limits")]
        for rule in ("body { padding-top: env(safe-area-inset-top); }", "height: env(safe-area-inset-top); z-index: 10; background: var(--panel);", "env(safe-area-inset-bottom)"):
            self.assertIn(rule, phone)

    def test_page_app_settings_and_hire_form_follow_the_cli_config(self):
        import shutil
        if not shutil.which("node"):
            self.skipTest("node not installed")
        app, members, settings, html = ((ROOT / f).read_text() for f in ("app.js", "members.js", "settings.js", "index.html"))
        part = lambda src, a, b="\n}\n": src[src.index(a):src.index(b, src.index(a)) + len(b)]
        dom = r"""const mk = tag => ({tag, attrs: {}, kids: [], value: "", isConnected: true, setAttribute(k, v) { this.attrs[k] = v; }, append(...k) { this.kids.push(...k); },
  replaceChildren(...k) { this.kids = k; this.value = k[0]?.attrs?.value ?? ""; }, focus() {}, querySelectorAll() { return []; }, closest: () => null,
  get textContent() { return text(this); }, set textContent(v) { this.kids = [v]; }});
const document = {createElement: mk, activeElement: null, documentElement: {dataset: {pref: "dark"}}};
const text = e => typeof e === "string" ? e : e.kids.map(text).join(" ");
const all = (e, f, out = []) => { if (e && typeof e !== "string") { if (f(e)) out.push(e); e.kids.forEach(k => all(k, f, out)); } return out; };
const els = {}, $ = id => els[id] || all(els["app-form"], e => e.attrs.id === id)[0] || (/^cfg-/.test(id) ? null : els[id] = mk(id));  // a field of a form that is gone isn't there
const poll = () => () => {}, drawTplList = null, tplClose = () => {};  // the templates list loads on its own
const lastDraw = {members: "drawn"};
let tplMembers = null, view = "settings";
const MAC = true, TEXT_SIZES = {ui: [13], chat: [13.5]}, textSize = {ui: 13, chat: 13.5}, chooseTextSize = () => {};
const CHAT_BGS = {dots: "Dots"}, chatBg = "dots", setChatBg = () => {};
const store = {}, localStorage = {getItem: k => store[k] ?? null, setItem: (k, v) => { store[k] = v; }};
const realTimeout = setTimeout; setTimeout = (f, ms) => realTimeout(f, ms === 5000 ? 40 : ms);  // loadCfg's 5 s limit, shortened
const showEfforts = () => {}, applyTheme = () => {}, tick = () => new Promise(r => setTimeout(r));
const models = (...ids) => ({models: ids.map(id => ({id, alias: null, name: id.toUpperCase()})), default: null});
let modelList = {cli: {}}, effortList = {claude: [], codex: []};
const calls = [];  // every api call waits until the test settles it
const api = (u, body, t) => new Promise((ok, no) => calls.push({u, body, t, ok, no}));
const answer = (u, v, bad) => { const i = calls.findIndex(c => c.u === u); const [c] = calls.splice(i, 1); bad ? c.no(new Error(v)) : c.ok(v); };
const conf = (on, path = "") => ({claude: {on: false, installed: true, path: ""}, codex: {on, installed: false, path, model: "gpt-a", effort: "high"}});
$("h-cli").value = "claude";
""" + part(app, "function h(", "\n}\n") + part(app, "const el = ", "\n") + part(members, "let cfg = {}", "\n") + part(members, "let cfgLast", "\n}\n") + part(members, "async function loadCfgNow(") \
    + part(members, "function hireClis(") + part(members, "function hireDefaults()", "\n") + part(members, "function showModels(", "\n") + page_model_names(app) + part(settings, "let setOpen", "\n") + part(settings, "async function openAppSettings(") + part(settings, "let ownQ", "\n") + part(settings, "function ownModels(") \
    + part(members, "let cfgSent", "\n") + part(settings, "async function saveCfg(") + part(settings, "function saveFailed(", "\n") + part(settings, "function cliState(") + part(settings, "function drawAppSettings()") + r"""
(async () => {
  const o = {}, hireNow = () => [$("h-cli").kids.map(o => o.attrs.value), $("h-cli").value, $("h-model").value, $("h-effort").value];
  // a failed config: Appearance still draws, the lists that did load are kept
  let open = openAppSettings();
  answer("/api/models", {cli: {claude: models("opus", "sonnet"), codex: models("gpt-a")}}); answer("/api/efforts", {claude: ["low", "high"], codex: ["high"]});
  answer("/api/config", "server down", true); await open;
  o.failed = [$("app-form").kids.map(text), modelList.cli.codex.models.map(m => m.id)];
  // loaded: only CLIs that are on, defaults preselected on first load
  const first = loadCfg(); answer("/api/config", conf(true, "/x/codex")); answer("/api/models", modelList); answer("/api/efforts", effortList); await first;
  hireClis(true); o.hire = hireNow();
  $("h-model").value = "custom"; $("h-effort").value = ""; cfg.claude.on = true; hireClis(); o.kept = hireNow();  // a refresh keeps explicit picks
  cfg.claude.on = false; hireClis();
  open = openAppSettings(); answer("/api/config", conf(true, "/x/codex")); answer("/api/models", modelList); answer("/api/efforts", effortList); await open; await tick();
  const f = $("app-form"), form = f.kids;
  o.sums = f.kids.map(g => text(g.kids[0])); o.warn = all(f, e => /warn/.test(e.className || "")).map(text);
  o.sel = all(f, e => e.tag === "select").map(e => { const opts = all(e, o => o.tag === "option"); return [e.attrs.id, opts.map(o => o.attrs.value), opts.find(o => "selected" in o.attrs)?.attrs.value ?? ""]; });
  o.groups = all(f, e => e.tag === "optgroup").map(g => [g.attrs.label, g.kids.map(text)]);
  o.radios = all(f, e => e.attrs.type === "radio").map(e => [e.attrs.value, "checked" in e.attrs]);
  // two saves, the older answer last: it is ignored
  const path = $("cfg-codex-path"), on = $("cfg-codex-on"), err = all(form[3], e => e.className === "ferr").at(-1);
  path.value = "/new/codex"; path.onchange({target: path});
  on.checked = false; on.onchange({target: on});
  $("cfg-claude-path").value = "typing";  // unsaved typing elsewhere
  calls.pop().ok(conf(false, "/new/codex")); await tick();  // the newer save (Codex off) answers first
  calls.pop().ok(conf(true, "/new/codex")); await tick();  // the path's answer, from before Codex went off
  o.order = [cfg.codex.on, text($("cfg-codex-sum")), hireNow()[0], $("cfg-claude-path").value, f.kids === form];
  // a refusal: the error next to the field, the field back to the saved value
  path.value = "rel/codex"; path.onkeydown({key: "Enter", target: path});
  answer("/api/config", "a CLI path must be absolute", true); await tick();
  o.refused = [text(err), path.value, calls.length];
  // "Your models": add one, add another before the first save answers, remove one; each save starts from the list the last one left
  calls.length = 0;
  const box = $("cfg-codex-newmodel"), add = v => { box.value = v; box.onkeydown({key: "Enter"}); }, saved = ids => ({...cfg, models: {codex: ids}});
  const reloaded = async ids => { answer("/api/models", {cli: {claude: models(), codex: models("gpt-a", ...ids)}}); await tick(); };
  $("h-cli").value = "codex";  // Hire is on the CLI whose list changes
  let there = [];  // the list on the server
  const read = async () => { calls.shift().ok(saved(there)); await tick(); };
  const sent = [], post = async ids => { await read(); sent.push(calls[0].body); calls.shift().ok(saved(there = ids)); await tick(); await reloaded(ids); };
  add(" gpt-b "); add("gpt-c"); await tick(); o.queued = calls.length;
  await post(["gpt-b"]); await post(["gpt-b", "gpt-c"]);
  o.field = box.value;
  all(form[3], e => e.attrs["aria-label"] === "Remove gpt-b")[0].onclick(); await tick(); await post(["gpt-c"]);
  o.own = [sent, all(form[3], e => e.tag === "li").map(text), $("cfg-codex-model").kids.map(o => o.attrs.value), $("h-model").kids.map(o => o.attrs.value)];
  there = ["gpt-c", "theirs"]; add("gpt-d"); await tick(); await post(["gpt-c", "theirs", "gpt-d"]);  // another client added one meanwhile
  o.theirs = sent.pop();
  add("a b"); await tick(); await read(); answer("/api/config", "bad model id", true); await tick();
  o.bad = [all(form[3], e => e.className === "ferr").map(text), box.value, calls.length];
  // no CLI on: Hire can't be sent
  cfg = {claude: {on: false}, codex: {on: false}}; hireClis(); o.none = [$("h-submit").disabled, $("h-off").hidden];
  // a slow load of one tab answers after another opened (or the page was left): it draws nothing, and until the newer one draws the old form is dead
  const take = () => calls.splice(0, 3), fin = b => { b.find(c => c.u === "/api/config").ok(cfg); b.find(c => c.u === "/api/models").ok(modelList); b.find(c => c.u === "/api/efforts").ok(effortList); };
  cfg = conf(true); calls.length = 0; drawAppSettings(); const general = $("app-form").kids;
  const g = openAppSettings(), bg = take(); const t = openAppSettings("templates"); o.late = [$("app-form").inert, $("app-form").kids === general];
  fin(bg); await g; o.late.push($("app-form").kids === general);  // Templates opened meanwhile: General draws nothing
  await t;
  const x = openAppSettings(), bx = take(); view = "dash"; fin(bx); await x; view = "settings";  // another page
  o.late.push($("app-form").kids === general);
  const y = openAppSettings(), by = take(); fin(by); await y; o.late.push($("app-form").kids !== general, $("app-form").inert);  // and an answer that is current draws
  // a save that ends after its form was left still updates cfg and runs what follows; a failed one says so on the page's error line
  const goneForm = () => all({kids: $("app-form").kids}, () => true).forEach(e => { e.isConnected = false; });
  const cw = path => ({...conf(true), claude: {on: false, installed: true, path}});
  cfg = cw(""); calls.length = 0; drawAppSettings();
  const pth = $("cfg-claude-path"); pth.value = "/p"; pth.onchange({target: pth});
  goneForm(); drawAppSettings();
  calls.shift().ok(cw("/p")); await tick(); await tick();
  o.left = [cfg.claude.path];  // cfg follows
  const py2 = $("cfg-claude-path"); py2.value = "rel/p"; py2.onchange({target: py2});
  goneForm(); drawAppSettings(); $("err").textContent = "";
  calls.shift().no(new Error("a path must be absolute")); await tick();
  o.left.push($("err").textContent);
  cfg = conf(false); drawAppSettings(); const cx = $("cfg-codex-on"); cx.checked = true; cx.onchange({target: cx});
  goneForm(); drawAppSettings(); hireClis();
  calls.pop().ok(conf(true)); await tick(); o.left.push(cfg.codex.on, hireNow()[0]);  // cliState finds no form, hireClis still runs
  drawAppSettings(); const zb = $("cfg-codex-newmodel"); zb.value = "gpt-z"; zb.onkeydown({key: "Enter"}); goneForm(); drawAppSettings();
  await tick(); calls.shift().ok(cfg); await tick(); calls.shift().ok({...cfg, models: {codex: ["gpt-z"]}}); await tick(); await reloaded(["gpt-z"]); await ownQ;
  o.left.push($("h-model").kids.map(k => k.attrs.value));  // Hire's model list follows although General is gone
  // a failed "Your models" save after General was left: the page's error line
  cfg = conf(false); drawAppSettings(); const eb = $("cfg-codex-newmodel"); eb.value = "bad id"; eb.onkeydown({key: "Enter"}); goneForm(); drawAppSettings(); $("err").textContent = "";
  await tick(); calls.shift().ok(cfg); await tick(); calls.shift().no(new Error("bad model id")); await tick(); o.left.push($("err").textContent);
  // a late /api/config answer can't undo a newer load, nor a save sent after it
  const finWith = (b, c) => { b.find(x => x.u === "/api/config").ok(c); b.find(x => x.u === "/api/models").ok(modelList); b.find(x => x.u === "/api/efforts").ok(effortList); };
  calls.length = 0; cfgErr = "";
  const l1 = loadCfg(), c1 = take(), l2 = loadCfg(), c2 = take();
  finWith(c2, cw("/new")); await l2; finWith(c1, cw("/old")); await l1;
  o.loads = [cfg.claude.path];  // the older load came last
  const l3 = loadCfg(), c3 = take(); saveCfg("claude", "path", "/m2", {}, el("span", "ferr", ""));
  calls.shift().ok(cw("/m2")); await tick(); finWith(c3, cw("/older")); await l3;
  o.loads.push(cfg.claude.path);  // the load was sent before the save
  const l4 = loadCfg(), c4 = take(), l5 = loadCfg(), c5 = take();
  c5.find(x => x.u === "/api/config").no(new Error("server down")); c5.find(x => x.u === "/api/models").ok(modelList); c5.find(x => x.u === "/api/efforts").ok(effortList); await l5;
  finWith(c4, cw("/x")); await l4; o.loads.push(cfgErr); cfgErr = "";
  // a settings load overtaken by a focus load: nothing is drawn until the newer one is in, then the form shows its values
  cfg = {}; cfgErr = ""; calls.length = 0;
  const so = openAppSettings(), sb = take(), fo = loadCfg(), fb = take();
  finWith(sb, cw("/old")); await tick(); await tick();  // the older answer first: it is dropped, and waits
  o.focus = [$("app-form").inert, cfg.claude?.path ?? null];
  finWith(fb, cw("/new")); await so; await fo;
  o.focus.push($("app-form").inert, $("cfg-claude-path")?.attrs.value ?? null);
  // a load that starts while a save is on its way sends its GET only after the save (answered or failed), so it can't bring the old config back
  const getsOut = () => calls.filter(c => c.u === "/api/config" && !c.body).length;
  cfg = cw("/old"); calls.length = 0; cfgErr = "";
  saveCfg("claude", "path", "", {}, el("span", "ferr", ""));  // the path cleared, say
  const lp = loadCfg(); await tick(); o.pending = [getsOut()];
  calls.shift().ok(cw("")); await tick(); o.pending.push(getsOut());
  finWith(take(), cw("")); await lp; o.pending.push(cfg.claude.path);
  // leave the tab and come back before the save is done: the form draws the saved path
  cfg = cw(""); calls.length = 0; drawAppSettings();
  saveCfg("claude", "path", "/m/new", $("cfg-claude-path"), el("span", "ferr", ""));
  const back = openAppSettings(); await tick(); o.back = [$("app-form").inert, getsOut()];
  calls.shift().ok(cw("/m/new")); await tick();
  finWith(take(), cw("/m/new")); await back; o.back.push($("app-form").inert, $("cfg-claude-path").attrs.value);
  // a save that fails: the load goes on and the form shows the old value
  cfg = cw("/m/old"); calls.length = 0; drawAppSettings();
  saveCfg("claude", "path", "/m/bad", $("cfg-claude-path"), el("span", "ferr", ""));
  const bad = openAppSettings(); await tick(); o.fail = [getsOut()];
  calls.shift().no(new Error("nope")); await tick(); o.fail.push(getsOut());
  finWith(take(), cw("/m/old")); await bad; o.fail.push($("cfg-claude-path").attrs.value);
  // a save that never answers holds a load for the limit only, then its GET goes
  cfg = cw("/m/old"); calls.length = 0; drawAppSettings();
  saveCfg("claude", "path", "/m/hung", $("cfg-claude-path"), el("span", "ferr", ""));
  const hung = loadCfg(); await tick(); o.hung = [getsOut()];
  await new Promise(r => realTimeout(r, 80)); o.hung.push(getsOut());
  calls.shift(); finWith(take(), cw("/m/old")); await hung; o.hung.push(cfg.claude.path);
  calls.length = 0; cfgSaving.clear();
  // a failed save's error: into the form while it is in use, onto the page's line when the form is inert
  const inertErr = {isConnected: true, closest: () => ({}), textContent: ""}, liveErr = {isConnected: true, closest: () => null, textContent: ""};
  $("err").textContent = ""; saveFailed(inertErr, "the claude setting", new Error("x")); saveFailed(liveErr, "the claude setting", new Error("y"));
  o.errs = [inertErr.textContent, liveErr.textContent, $("err").textContent];
  // "Your models" queues its own saves: a load waits for them too
  cfg = conf(true); calls.length = 0; drawAppSettings();
  { const nb = $("cfg-codex-newmodel"); nb.value = "gpt-q"; nb.onkeydown({key: "Enter"}); }
  const lo = loadCfg(); await tick(); o.ownload = [calls.length];
  calls.shift().ok(cfg); await tick(); calls.shift().ok({...cfg, models: {codex: ["gpt-q"]}}); await tick(); answer("/api/models", modelList); await tick(); o.ownload.push(getsOut());
  finWith(take(), {...conf(true), models: {codex: ["gpt-q"]}}); await lo; o.ownload.push(cfg.models.codex);
  console.log(JSON.stringify(o));
})();"""
        r = subprocess.run(["node", "-e", dom], capture_output=True, text=True)
        self.assertEqual(r.returncode, 0, r.stderr[-1500:])
        out = json.loads(r.stdout)
        self.assertEqual(out["failed"], [["Appearance for this browser Theme  Auto  Light  Dark Interface size The whole page. Also ⌘+, ⌘−, ⌘0.  Small 13 Chat text Messages and the box you type in.  13.5 Chat background  None  Dots", "Can't load the CLI settings: server down"], ["gpt-a"]])
        self.assertEqual(out["hire"], [["codex"], "codex", "gpt-a", "high"])  # only the CLIs that are on; the configured defaults preselected
        self.assertEqual(out["kept"], [["claude", "codex"], "codex", "custom", ""])  # a config refresh keeps what the human picked
        self.assertEqual(out["sums"], ["Appearance for this browser", "Terminal ", "Claude Code off", "Codex on, not found"])
        # [dead while loading, nothing drawn yet; Templates opened meanwhile and another page: nothing drawn; a current answer draws, the form is live]
        self.assertEqual(out["late"], [True, True, True, True, True, False])
        self.assertEqual(out["left"], ["/p", "Couldn't save the claude setting: a path must be absolute", True, ["codex"], ["", "gpt-a", "gpt-z"], "Couldn't save the codex models: bad model id"])
        self.assertEqual(out["focus"], [True, None, False, "/new"])
        self.assertEqual(out["loads"], ["/new", "/m2", "server down"])
        self.assertEqual(out["pending"], [0, 1, ""])  # the GET waits for the save, and so can't bring the old config back
        self.assertEqual(out["back"], [True, 0, False, "/m/new"])  # the form draws the saved path
        self.assertEqual(out["fail"], [0, 1, "/m/old"])  # a failed save doesn't hold the load
        self.assertEqual(out["hung"], [0, 1, "/m/old"])  # a save with no answer holds a load only for the limit
        self.assertEqual(out["errs"], ["", "y", "Couldn't save the claude setting: x"])
        self.assertEqual(out["ownload"], [1, 1, ["gpt-q"]])  # "Your models" saves too
        self.assertIn("#app-form[inert] { opacity: .5; }", (ROOT / "app.css").read_text())
        self.assertEqual(out["warn"], ["not found"])  # on but missing: the warning; off and installed: plain
        self.assertEqual(out["sel"], [["cfg-terminal", ["", "Terminal", "iTerm", "Ghostty", "Alacritty"], ""], ["cfg-claude-model", ["", "opus", "sonnet"], ""], ["cfg-claude-effort", ["", "low", "high"], ""],
                                      ["cfg-codex-model", ["", "gpt-a"], "gpt-a"], ["cfg-codex-effort", ["", "high"], "high"]])  # CLI default first
        self.assertEqual(out["radios"], [["auto", False], ["light", False], ["dark", True], [13, True], [13.5, True], ["", False], ["dots", True]])
        self.assertEqual(out["order"], [False, "off", [], "typing", True])  # the newer answer stands; no redraw over the typing
        self.assertEqual(out["refused"], ["a CLI path must be absolute", "/new/codex", 0])
        self.assertEqual((out["queued"], out["field"]), (1, ""))
        self.assertEqual(out["own"][0], [{"models": {"codex": ids}} for ids in (["gpt-b"], ["gpt-b", "gpt-c"], ["gpt-c"])])
        self.assertEqual(out["own"][1:], [["gpt-c Remove"], ["", "gpt-a", "gpt-c"], ["", "gpt-a", "gpt-c"]])  # the default-model menu and Hire's list follow
        self.assertEqual(out["theirs"], {"models": {"codex": ["gpt-c", "theirs", "gpt-d"]}})
        self.assertEqual(out["bad"], [["bad model id", "a CLI path must be absolute"], "a b", 0])  # refused: what was typed stays
        self.assertEqual(out["none"], [True, False])
        self.assertIn('<a href="#/settings" data-view="settings">', html)
        self.assertIn('page === "settings" ? "settings"', page_text())
        self.assertIn('if (view === "settings") openAppSettings(id, id === "templates" && hash.split("/").length > 3 ? tb : null);', page_text())
        # the tabs; the editor has a route and a way back to the list
        self.assertIn('<a role="tab" href="#/settings">General</a><a role="tab" href="#/settings/templates">Templates</a><a role="tab" href="#/settings/plugins">Plugins</a>', html)
        self.assertIn('<a href="#/settings/templates">← Templates</a>', html)
        self.assertIn('For every team.<span id="set-auto"> Changes save as you make them.</span>', html)  # only General saves as you go
        self.assertIn('"#/settings/templates/+new"', settings)
        self.assertIn('effort: $("h-effort").value || "default"', members)  # "CLI default" beats the app default
        self.assertIn('model: $("h-model").value || "default"', members)

    def test_page_composer_grows_to_show_its_whole_placeholder(self):
        # checked in headless Chrome: scrollHeight ignores a placeholder, so fit() measures it in a hidden copy
        # (never writing the real textarea's value: that aborts dictation/IME), and polls refit only when the hint changes
        page = page_text()
        fit = page[page.index("function fit()"):page.index('window.addEventListener("resize", fit)')]
        self.assertIn("cloneNode", fit)
        self.assertNotIn("m.value =", fit)
        self.assertIn("MSG_SHORT", page[page.index("const hint"):page.index("function fit()")])
        self.assertIn('if ($("msg").placeholder !== hint()) fit();', page)

    def test_page_chat_scroll_is_pinned_only_by_the_user(self):
        # checked in headless Chrome: only the log's own scroll events (and sending / picking a member) change `pinned`,
        # so panels, the composer and thumbnails can't move a reader; a floating button leads back down
        page = page_text()
        self.assertIn('<button id="newmsg" type="button" hidden>', page)
        self.assertNotIn("model-toggle", page)  # the chat header has no Model button; models are set at hire or with `coteam model`
        self.assertIn(".two.three { grid-template-columns: repeat(3, 1fr); }", page)  # Model, Effort, Groups in one row; stacked on phones
        self.assertIn("    .dash, .two, .two.three,", page)
        self.assertIn("form.grid select { appearance: none;", page)  # same box as an input in WebKit too, so fields line up
        self.assertEqual(page.count(" pinned = "), 2)  # the declaration and pin(): the only writer
        self.assertNotIn("scrollTop = $(", page)  # every scroll to the end goes through toBottom()

    def test_page_working_dot_turns_in_step_with_the_clock(self):
        import shutil
        if not shutil.which("node"):
            self.skipTest("node not installed")
        page = page_text()
        line = lambda a: page[page.index(a):page.index("\n", page.index(a)) + 1]  # noqa: E731
        js = """const h = (tag, a) => a.style, Date = { now: () => 10000000 + t }; let t = 0;
""" + line("const spin") + line("const st =") + """
console.log(JSON.stringify([st("working"), (t = 700, st("working")), st("idle"), spin(0)]));"""
        out = json.loads(subprocess.run(["node", "-e", js], capture_output=True, text=True, check=True).stdout)
        # a dot made 0.7 s later starts 0.7 s further into the 2.4 s turn, so both show the same angle
        self.assertEqual(out, ["animation-delay: -1600ms", "animation-delay: -2300ms", False, False])
        turn = re.search(r"\.st\.working \{ animation: spin ([\d.]+)s linear infinite", page).group(1)
        self.assertIn(f"Date.now() % {int(float(turn) * 1000)}", page)

    def test_page_details_panel_dates_the_status_marks_members_and_lists_the_team_facts(self):
        import shutil
        if not shutil.which("node"):
            self.skipTest("node not installed")
        page = page_text()
        fn = lambda name: page[page.index(f"function {name}("):page.index("\n}\n", page.index(f"function {name}(")) + 3]  # noqa: E731
        line = lambda a: page[page.index(a):page.index("\n", page.index(a)) + 1]  # noqa: E731
        js = r"""const h = (tag, a, ...kids) => ({ tag, a, cls: a?.class, kids: kids.flat(Infinity).filter(x => x != null && x !== false) }), el = (tag, cls, text) => h(tag, { class: cls }, text);
const text = n => typeof n === "string" ? n : (n.kids || []).map(text).join(""), all = n => typeof n === "string" ? [] : [n, ...n.kids.flatMap(all)];
const find = (n, c) => all(n).find(x => x.cls === c);
const ago = () => "4 min ago", isOpen = {}, document = { activeElement: null }, progress = () => null, md = () => [], needsOf = () => "";
const st = s => ({ tag: "i", cls: `st ${s}`, kids: [], "aria-label": s, getAttribute(k) { return this[k]; } });
// a status row's label: what mateIcons reads and writes
const label = textContent => ({ textContent, icon: null, querySelector() { return this.icon; }, prepend(i) { this.put(i); }, put(i) { this.icon = i; i.remove = () => { this.icon = null; }; i.replaceWith = n => this.put(n); } });
const rows = ["Back", "@qa (reviews)", "Branch"].map(label);
const box = { dataset: {}, kids: [], parentNode: { id: "insp" }, contains: () => false, replaceChildren(...k) { this.kids = k; }, querySelectorAll: () => rows, querySelector(s) { return find({ kids: this.kids }, s.slice(1)); } };
let ov = { members: [{ name: "back", display: "Back", state: "working" }, { name: "qa", display: "QA", state: "queued" }] };
const team = "a", teamOf = () => ov, members = [];
""" + "".join(line("const " + n) for n in ("stateOf", "asOf", "headline", "liveState", "teamState")) + fn("mateIcons") + fn("drawStatus") + r"""
const out = {}, lead = { name: "lead", status: "working: x\nBack: y", status_ts: "t" };
ov.members.forEach(m => m.state = "idle");
drawStatus(box, lead, { state: "idle" }, "lead");
out.heading = [text(find({ kids: box.kids }, "shead")), find({ kids: box.kids }, "when").textContent, find({ kids: box.kids }, "age").textContent ?? text(find({ kids: box.kids }, "age"))];
ov.members[0].state = "working";
drawStatus(box, lead, { state: "idle" }, "lead");
const icons = () => rows.map(r => r.icon && [r.icon.className ?? r.icon.cls, r.icon["aria-label"]]);
out.icons = icons();
// nothing folds in the panel, whatever is remembered above the log
out.fold = [find({ kids: box.kids }, "sfold").tag, !!find({ kids: box.kids }, "chev"), !!find({ kids: box.kids }, "notes entry")];
ov.members.shift(); drawStatus(box, lead, { state: "idle" }, "lead"); out.fired = icons();  // Back was fired: the icon goes
// a pin's day: the time today, else the date, with the year when it isn't this one
const time = () => "10:00", now = new Date(), early = new Date(now.getFullYear(), 0, now.getMonth() || now.getDate() > 1 ? 1 : 2, 12);
""" + page[page.index("const pinWhen"):page.index("const pinKey")] + r"""
out.when = [pinWhen(now), pinWhen(early).includes(String(now.getFullYear())), pinWhen(new Date(2001, 4, 5, 12)).includes("2001")];
// the team's facts: a line in the team's header, labelled rows with the meter in the panel
const facts = { kids: [], replaceChildren(...k) { this.kids = k; this.textContent = k.map(text).join(" "); } }, $ = () => facts;
let dock = false; const docked = () => dock, spendFact = () => h("span", null, "$1 of $2 cap"), meter = () => h("div", { class: "meter" });
""" + fn("drawFacts") + r"""
ov = { repo: "/x/web", base: "origin/main", allow_domains: ["a", "b"], members: [1, 2], cap_usd: 2, last: "t" };
drawFacts(); out.line = [facts.kids.map(text), facts.title === facts.textContent];
dock = true; drawFacts();
const dl = facts.kids[0]; out.panel = [dl.tag, dl.kids.map(text), !!find(dl, "meter"), facts.title];
ov = { ...ov, repo: null, base: null, allow_domains: null, cap_usd: null }; drawFacts(); out.bare = [facts.kids[0].kids.map(text), !!find(facts.kids[0], "meter")];
// a pin is a button: its links and @names stay words
const link = (href, t) => h("a", { href }, t), mentions = t => h("button", { class: "mention" }, t);
""" + fn("inline") + r"""
const pin = inline("**[doc](https://x.y/a)** by @back at https://z.io. `c`", true), tags = all({ kids: pin }).map(n => n.tag).filter(Boolean);
out.pin = [text({ kids: pin }), tags];
console.log(JSON.stringify(out));"""
        out = json.loads(subprocess.run(["node", "-e", js], capture_output=True, text=True, check=True).stdout)
        self.assertEqual(out["heading"], ["Team status", "as of 4 min ago", ""])  # stale: muted, the age only in the heading
        self.assertEqual(out["icons"], [["st working", "working"], ["st idle", "idle"], None])
        self.assertEqual(out["fold"], ["div", False, True])
        self.assertEqual(out["fired"], [None, ["st idle", "idle"], None])
        self.assertEqual(out["when"], ["10:00", False, True])
        self.assertEqual(out["line"], [["sandbox on", "web @ origin/main", "2 members", "$1 of $2 cap", "active 4 min ago"], True])
        self.assertEqual(out["panel"], ["dl", ["Repo", "web @ origin/main", "Sandbox", "on, 2 domains allowed", "Members", "2", "Spend", "$1 of $2 cap"], True, ""])
        self.assertEqual(out["bare"], [["Repo", "none", "Sandbox", "off", "Members", "2", "Spend", "$1 of $2 cap"], False])
        self.assertEqual(out["pin"], ["doc by @back at https://z.io. c", ["b", "code"]])

    def test_page_inspector_moves_the_status_pins_and_facts_beside_the_chat_and_back(self):
        src = (Path(__file__).parent.parent / "chat.js").read_text()
        cut = lambda a, b: src[src.index(a):src.index(b)]
        js = r"""
const els = {}, saved = {}, calls = { render: 0, fit: 0 }, document = { body: "body", activeElement: "body" };
class N {
  constructor(id) { this.id = id; this.kids = []; this.parent = null; this.dataset = {}; this.attrs = {}; this.hidden = false; this.cls = new Set(); if (id === "insp-member") this.append(new N("dl")); }
  get lastElementChild() { return this.kids.at(-1); }
  take(ns) { for (const n of ns) { if (n.contains(document.activeElement)) document.activeElement = document.body; n.parent?.kids.splice(n.parent.kids.indexOf(n), 1); n.parent = this; } return ns; }
  append(...ns) { this.kids.push(...this.take(ns)); }
  prepend(...ns) { this.take(ns); this.kids.unshift(...ns); }
  before(...ns) { const p = this.parent; p.take(ns); p.kids.splice(p.kids.indexOf(this), 0, ...ns); }
  after(...ns) { const p = this.parent; p.take(ns); p.kids.splice(p.kids.indexOf(this) + 1, 0, ...ns); }
  get children() { return this.kids; }
  get isConnected() { return true; }
  get textContent() { return this.text || ""; }
  set textContent(v) { this.text = v; this.writes = (this.writes || 0) + 1; }
  appendChild(n) { this.append(n); return n; }
  remove() { this.parent.kids.splice(this.parent.kids.indexOf(this), 1); this.parent = null; }
  get classes() { return (this.a?.class || "").split(" "); }
  replaceChildren(...k) { for (const n of this.kids) { if (n.contains(document.activeElement)) document.activeElement = document.body; n.parent = null; } this.kids = []; this.append(...k); }
  setAttribute(k, v) { this.attrs[k] = v; }
  contains(n) { return !!n && (n === this || this.kids.some(c => c.contains(n))); }
  querySelectorAll(sel) { const hit = n => sel === "li" ? n.tag === "li" : sel[0] === "." && n.classes.includes(sel.slice(1)); return this.kids.flatMap(c => [...(hit(c) ? [c] : []), ...c.querySelectorAll(sel)]); }
  querySelector(sel) { return this.querySelectorAll(sel)[0] || null; }
  addEventListener() {}
  focus() { for (let n = this; n; n = n.parent) if (n.hidden) return; document.activeElement = this; }
}
const $ = id => els[id] ||= new N(id), kids = id => $(id).kids.map(n => n.id).join(" ");
$("tab-chat").append($("conv"), $("insp"));
$("conv").append($("conv-head"), $("lead-status"), $("bg"), $("status"), $("logbox"));
$("logbox").append($("pins"), $("log"));
$("thead").append($("t-name"), $("t-facts"));
$("insp").append($("insp-member"), $("insp-team"));
const node = (tag, a, ...k) => { const n = new N(tag); n.tag = tag; n.a = a; n.classList_ = null; n.append(...k.filter(x => typeof x !== "string")); n.text = k.filter(x => typeof x === "string").join(""); return n; };
const el = (tag, cls, text) => node(tag, { class: cls }, ...(text ? [text] : [])), h = node, tok = n => `${n / 1000}k`;
const localStorage = { getItem: k => saved[k] ?? null, setItem: (k, v) => { saved[k] = v; } };
let listen; const window = { addEventListener: (t, f) => { if (t === "resize") listen = f; } };  // the plan line listens for releases too
let zoomed = 1, innerWidth = 1100; const uiZoom = () => zoomed;
Object.defineProperty(N.prototype, "classList", { get() { const n = this; return { contains: c => n.cls.has(c) || n.classes.includes(c), toggle: (c, on) => on ? n.cls.add(c) : n.cls.delete(c) }; } });
let tab = "chat"; const render = () => calls.render++, fit = () => calls.fit++, guard = f => f, time = () => "T", stamp = ts => "full " + ts, jumpPin = null, setPin = null;
const drawFacts = () => {}, inline = s => s;
const compacting = () => null, ctime = () => "t";
const CLI_NAMES = { claude: "Claude" }, modelLabel = (c, v) => v, shownModel = m => m.model, effortChoices = () => ({ dflt: "high" }), ctxText = () => ({ pct: 10 });
""" + cut('const folderOf', 'function drawTools') + cut('// The inspector, right of the chat', '// Sandbox blocks') + cut('let pins = [], pinsOpen', 'function closePins') + cut('const openKey', 'function toggleStatus') + r"""
const where = () => [kids("tab-chat"), kids("conv"), kids("logbox"), kids("insp"), kids("insp-team"), kids("thead")];
const state = () => [docked(), $("insp").hidden, $("pins").hidden, $("pinbtn").hidden, $("inspbtn").hidden, $("inspbtn").attrs["aria-expanded"]];
const out = { open: isOpen.lead };
pins = [{ key: "k", who: "you", ts: "t", text: "x" }];
const home = where();
drawInsp(); out.docked = [where(), state()];
out.stamp = $("pins").querySelectorAll(".meta")[0].a.title;
drawInsp(); out.same = calls.render;
$("inspbtn").onclick(); out.folded = [String(where()) === String(home), state(), saved["coteam.insp"], calls.fit];
$("inspbtn").onclick(); out.again = [docked(), saved["coteam.insp"]];
// a window resize docks and folds the panel: the composer is measured again, and focus stays on what moved
const status = $("lead-status"), toggle = status.appendChild(new N("toggle"));
const resize = (small, on) => { on.focus(); const fits = calls.fit; innerWidth = small ? 900 : 1100; listen(); return [document.activeElement.id || document.activeElement.classes[0], calls.fit - fits]; };
out.moved = [resize(true, toggle), resize(false, toggle), resize(true, $("insp-set")), resize(false, $("t-gear"))]; innerWidth = 1100; listen();
const pinned = () => $("pins").querySelectorAll("li"), focused = () => { const e = document.activeElement; return [pinned().findIndex(li => li.contains(e)), e.classes?.[0] || e.id]; };
out.folds = resize(true, pinned()[0].querySelector(".small"))[0] === "pinbtn"; innerWidth = 1100; listen();
// Unpin goes on to the next pin, else the previous one, else the composer
const pin = key => ({ key, who: "you", ts: "t", text: key }), unpin = (i, cls = ".small") => { pinned()[i].querySelector(cls).focus(); pins = pins.filter((_, j) => j !== i); drawPins(); return focused(); };
pins = ["a", "b", "c"].map(pin); drawPins(); out.unpin = [unpin(0), unpin(1), unpin(0, ".jump")];
tab = "settings"; drawInsp(); out.settings = [String(where()) === String(home), $("inspbtn").attrs["aria-expanded"]];
tab = "chat"; innerWidth = 900; listen(); out.narrow = [docked(), $("inspbtn").hidden];
innerWidth = 1100; zoomed = 16 / 13; drawInsp(); out.zoomed = [docked(), $("inspbtn").hidden];
innerWidth = 1280; drawInsp(); out.zoomed.push(docked()); zoomed = 1;
// the spend link moves back to the team's header with the facts; where that header is hidden, the gear takes the focus
const spend = $("t-facts").appendChild(new N("t-spend"));
out.spend = [false, true].map(gone => { innerWidth = 1100; listen(); spend.focus(); $("thead").hidden = gone; innerWidth = 900; listen(); return document.activeElement.id; });
$("thead").hidden = false; innerWidth = 1100; listen();
const about = $("insp-member"), m = { cli: "claude", model: "opus", effort: null, context: { tokens: 1000, limit: 10000 }, workdir: "/w/qa", repo: "/r", branch: "b", groups: [] };
const rows = () => about.lastElementChild.children;
drawAbout(m, {}, "2 turns"); out.about = rows().map(r => r.text);
const model = rows()[1], writes = model.writes;
drawAbout(m, {}, "3 turns"); out.kept = [rows()[1] === model, model.writes === writes, rows().at(-1).text];
drawAbout(null, null, ""); out.none = [about.hidden, rows().length];
console.log(JSON.stringify(out));
"""
        out = json.loads(subprocess.run(["node", "-e", js], capture_output=True, text=True, check=True).stdout)
        self.assertEqual((out["open"], out["stamp"]), (False, "full t"))  # folded above the chat; a pin's full date on hover
        self.assertEqual(out["docked"], [["conv insp", "conv-head status logbox", "log", "lead-status insp-member bg pins insp-team", "t-facts", "t-name"],
                                         [True, False, False, True, False, "true"]])  # pins listed, no pin button
        self.assertEqual(out["same"], 1)  # nothing moves again on a poll or another route
        self.assertEqual(out["folded"], [True, [False, True, True, False, False, "false"], "0", 2])
        self.assertEqual(out["moved"], [["toggle", 1], ["toggle", 1], ["t-gear", 1], ["insp-set", 1]])
        self.assertEqual(out["spend"], ["t-spend", "t-gear"])
        self.assertTrue(out["folds"])  # a focused pin that folds away leaves focus on the pin button
        self.assertEqual(out["unpin"], [[0, "small"], [0, "small"], [-1, "msg"]])
        self.assertEqual(out["again"], [True, "1"])
        self.assertEqual(out["settings"], [True, "true"])
        self.assertEqual(out["narrow"], [False, True])
        self.assertEqual(out["zoomed"], [False, True, True])  # 1100px at size 16 is too narrow to dock; 1280 is not
        self.assertEqual(out["about"], ["Runs on", "Claude, opus · high (default)", "Context", "1k of 10k (10%)",
                                        "Folder", "worktree", "Branch", "b", "Spent", "2 turns"])
        self.assertEqual(out["kept"], [True, True, "3 turns"])  # only the changed row is written
        self.assertEqual(out["none"], [True, 0])

    def test_page_teams_tree_has_a_trigger_for_the_palette(self):
        page = page_text()
        self.assertRegex(page, r'<button id="kbar" type="button" aria-haspopup="dialog"><span>Go to or message…</span></button>\s*</div>\s*<div id="rail-teams">')
        self.assertIn('$("kbar").onclick = openSwitcher;', page)

    def test_page_tree_width_is_dragged_or_keyed_and_restored(self):
        import shutil
        if not shutil.which("node"):
            self.skipTest("node not installed")
        src = page_text()
        boot = re.search(r"<script>(try \{ if \(localStorage[^\n]*)</script>", src)[1]
        part = src[src.index("// The tree's width"):src.index("// Unread answers are remembered")]
        js = """const store = {}, css = {}, out = [];
const localStorage = { getItem: k => store[k] ?? null, setItem: (k, v) => { store[k] = String(v); }, removeItem: k => { delete store[k]; } };
const document = { documentElement: { classList: { add() {} }, style: { setProperty: (k, v) => { css[k] = v; }, removeProperty: k => { delete css[k]; } } } };
const tree = { get offsetWidth() { return parseInt(css["--treew"]) || 248; }, getBoundingClientRect: () => ({ left: 72 }) };
let held = false, fits = 0, zoomed = 1; const fit = () => fits++, uiZoom = () => zoomed;
const bar = { attrs: {}, classList: { add() {}, remove() {} }, setAttribute(k, v) { this.attrs[k] = v; }, focus() {}, setPointerCapture() { held = true; }, hasPointerCapture: () => held };
const $ = id => id === "tree" ? tree : bar, state = () => out.push([css["--treew"] ?? null, store["coteam.treew"] ?? null]);
const boot = () => { delete css["--treew"]; """ + boot + """ };
const key = k => bar.onkeydown({ key: k, preventDefault() {} });
""" + part + """
bar.onpointermove({ clientX: 400, pointerId: 1 }); state();  // not pressed: nothing
bar.onpointerdown({ button: 0, pointerId: 1, preventDefault() {} });
for (const x of [472, 2000, 0]) { bar.onpointermove({ clientX: x, pointerId: 1 }); state(); }
zoomed = 1.25; bar.onpointermove({ clientX: 472, pointerId: 1 }); state(); zoomed = 1;  // zoomed: screen px, CSS width
boot(); state();
key("ArrowRight"); state(); key("ArrowLeft"); key("ArrowLeft"); state(); out.push(bar.attrs["aria-valuenow"]);
bar.ondblclick(); state(); boot(); state();
store["coteam.treew"] = "9999"; boot(); out.push(css["--treew"] ?? null);
console.log(JSON.stringify(out));"""
        res = subprocess.run(["node", "-e", js], capture_output=True, text=True)
        self.assertEqual(res.returncode, 0, res.stderr)
        w = lambda n: [f"{n}px", str(n)]
        self.assertEqual(json.loads(res.stdout),
                         [[None, None], w(400), w(480), w(200), w(320), w(320), w(336), w(304), 304, [None, None], [None, None], None])
        # the width shown leaves the page 680px whatever was asked for; only the CSS clamps, so the saved one stays for a wider window
        self.assertIn("--tree: max(200px, min(var(--treew, 248px), 100% - 772px))", src)  # %, not vw: WebKit's grid tracks get vw wrong under zoom
        self.assertIn("grid-template-columns: 72px var(--tree) minmax(0, 1fr)", src)
        self.assertIn("left: calc(72px + var(--tree) - 3px)", src)
        self.assertRegex(src, r'<div id="treesize" role="separator" tabindex="0" aria-orientation="vertical"')

    def test_page_text_sizes_are_restored_chosen_and_keyed(self):
        import shutil
        if not shutil.which("node"):
            self.skipTest("node not installed")
        src = page_text()
        boot = re.search(r"<script>\n(// Text sizes, kept like the theme.*?)</script>", src, re.S)[1]
        part = src[src.index("// Text sizes (index.html sets them"):src.index("// The lead's \"Needs you:\"")]
        js = """const store = {}, css = {}, out = [], radios = {}; let keydown, resized = 0, MAC = true;
const localStorage = { getItem: k => store[k] ?? null, setItem: (k, v) => { store[k] = String(v); } };
const rules = [{ media: { mediaText: "(max-width: 1000px)" } }, {}, { media: { mediaText: "(forced-colors: active)" } }], medias = () => rules.filter(r => r.media).map(r => r.media.mediaText);
const document = { documentElement: { style: { setProperty: (k, v) => { css[k] = v; } } }, styleSheets: [{ href: null }, { href: "http://127.0.0.1/app.css", cssRules: rules }], addEventListener: (type, f) => { keydown = f; } };
const window = { dispatchEvent: () => resized++ }, sizerNow = () => {}, $ = id => radios[id] = radios[id] || {};
class Event {}
store["coteam.uisize"] = "15"; store["coteam.chatsize"] = "999";
""" + boot + part + """
const state = () => out.push([textSize.ui, textSize.chat, store["coteam.uisize"] ?? null]);
const press = (key, more) => { let stopped = false; keydown({ key, metaKey: true, preventDefault: () => { stopped = true; }, ...more }); return stopped; };
state(); out.push({ ...css });  // restored; a value that isn't offered reads as the default
const at15 = medias();
for (const k of ["+", "=", "+"]) press(k); state();  // clamped at the largest
out.push(radios["uisize-16"].checked, uiZoom() === 16 / 13);
for (let i = 0; i < 5; i++) press("-"); state();  // and at the smallest
press("ß", { code: "Minus" }); press("=", { shiftKey: true }); state(); press("0"); state();
press("à", { code: "Digit0" }); out.push([press("+", { metaKey: false }), press("+", { altKey: true }), press("k"), press("+", { metaKey: false, ctrlKey: true })]);
MAC = false; out.push(press("+", { metaKey: false, ctrlKey: true })); state();
chooseTextSize("chat", 18); state(); out.push(store["coteam.chatsize"], css["--chatfs"], resized > 0);
chooseTextSize("ui", 13); const at13 = medias(); chooseTextSize("ui", 16); out.push([at15, at13, medias()]);
// app.css not loaded, or its rules unreadable: the sizes are still defined and applied (the saved 16)
const unread = { href: "/app.css", get cssRules() { throw new Error("SecurityError"); } };
const lost = [[], [unread]].map(styleSheets => new Function("document", """ + json.dumps(boot + "return uiZoom();") + """)({ ...document, styleSheets }));
console.log(JSON.stringify([...out, lost]));"""
        res = subprocess.run(["node", "-e", js], capture_output=True, text=True)
        self.assertEqual(res.returncode, 0, res.stderr)
        *got, media, lost = json.loads(res.stdout)
        self.assertEqual(lost, [16 / 13, 16 / 13])
        # media queries ignore zoom: their widths are scaled from the stylesheet's own, so sizes don't compound
        self.assertEqual(media, [[f"(max-width: {n}px)", "(forced-colors: active)"] for n in (15000 / 13, 1000, 16000 / 13)])
        self.assertEqual(got,
                         [[15, 13.5, "15"], {"--z": 15 / 13, "--chatfs": "13.5px"}, [16, 13.5, "16"], True, True, [13, 13.5, "13"], [14, 13.5, "14"], [13, 13.5, "13"],
                          [False, False, False, False], True, [14, 13.5, "14"], [14, 18, "14"], "18", "18px", True])
        css = (ROOT / "app.css").read_text()
        self.assertEqual(re.findall(r"(?<!calc\()(?<![\w.-])\d+v[hw]\b", css.replace("calc(1vh / var(--z))", "").replace("calc(1vw / var(--z))", "")), [])  # vh/vw ignore zoom

    def test_page_chat_background_is_restored_and_chosen(self):
        import shutil
        if not shutil.which("node"):
            self.skipTest("node not installed")
        src = page_text()
        part = src[src.index("// Chat background (app.css"):src.index("// Thumbnails under replies.")]
        js = "const log = {}, $ = () => log, store = {}, localStorage = { getItem: k => store[k] ?? null };\n" + \
             'store["coteam.chatbg"] = process.argv[1];\n' + part + \
             'const out = [log.className]; for (const v of ["plus", "toString", ""]) { setChatBg(v); out.push(log.className); }\n' + \
             "console.log(JSON.stringify([out, Object.keys(CHAT_BGS)]));"
        run = lambda saved: json.loads(subprocess.run(["node", "-e", js, saved], capture_output=True, text=True, check=True).stdout)
        out, names = run("grid")
        self.assertEqual((out, run("nonsense")[0][0]), (["bg-grid", "bg-plus", "", ""], ""))  # only the known ones become a class
        self.assertEqual(names, ["dots", "grid", "plus", "fade"])
        css = (ROOT / "app.css").read_text()
        for name in names:
            self.assertRegex(css, rf"\.bg-{name} \{{ --ink: var\(--(bg|sunk)\);")
        # light Fade: red error text keeps 4.5:1 on the darkest the fade gets, its top
        light = dict(re.findall(r"--(\w+): #(\w{3,6})", re.search(r":root\[data-theme=light\] \{([^}]*)\}", css).group(1)))
        share = int(re.search(r"data-theme=light\] \.bg-fade \{ --ink: color-mix\(in srgb, var\(--bg\) (\d+)%, var\(--panel\)\)", css).group(1)) / 100
        rgb = lambda c: [int(c[i:i + 2], 16) for i in (0, 2, 4)] if len(c) == 6 else [int(x * 2, 16) for x in c]
        lum = lambda c: sum(k * (v / 3294.6 if v <= 10 else ((v / 255 + .055) / 1.055) ** 2.4) for k, v in zip((.2126, .7152, .0722), c))
        top = [a * share + b * (1 - share) for a, b in zip(rgb(light["bg"]), rgb(light["panel"]))]
        self.assertGreaterEqual((lum(top) + .05) / (lum(rgb(light["block"])) + .05), 4.5)
        self.assertIn("linear-gradient(var(--ink), var(--panel)", css)
        settings = (ROOT / "settings.js").read_text()
        self.assertIn('[["", "None"], ...Object.entries(CHAT_BGS)]', settings)
        self.assertIn('localStorage.setItem("coteam.chatbg", v)', settings)

    def test_page_scripts_declare_no_global_twice(self):
        import shutil
        if not shutil.which("node"):
            self.skipTest("node not installed")
        inline = re.findall(r"<script>(.*?)</script>", (ROOT / "index.html").read_text(), re.S)
        js = "\n".join(inline + [(ROOT / f).read_text() for f in PAGE if f.endswith(".js")])  # as the browser's one global scope
        res = subprocess.run(["node", "--check", "-"], input=js, capture_output=True, text=True)
        self.assertEqual(res.returncode, 0, res.stderr)

    def test_page_back_returns_to_the_page_before_a_chat(self):
        import shutil
        if not shutil.which("node"):
            self.skipTest("node not installed")
        src = page_text()
        part = src[src.index("// A chat's one URL names"):src.index("// The team page shows one of these")]
        opened = re.search(r"\n(if \(!location\.hash\)[^\n]*)\n", src)[1]  # index.html, before the first route()
        named = re.search(r"\n(  if \(name && view[^\n]*history\.replaceState[^\n]*)\n", src)[1]  # select()'s own line
        mention = re.search(r"\n(const mention = [^\n]*)\n", src)[1]  # chat.js
        js = FAKE_HISTORY + """let click, view = "dash", tab = "chat", team = null, current = null, wantMember = null, members = [], over = null, flash = "", journalTeam, artTeam;
const document = { addEventListener: (type, f) => { click = f; } };
const $ = () => ({ classList: { toggle() {} } }), h = (tag, props) => props, setTitle = () => {}, drawPanel = () => {}, plugLeave = () => {}, composerCheck = () => {}, TEAM_PANELS = ["chat", "settings", "hire"];
const switchTeam = t => { team = t; current = wantMember = null; members = []; };
function select(name) { if (name === current) return; current = name;
""" + named + """ }
const load = () => { members = [{ name: "lead" }, { name: "qa" }]; select(wantMember || "lead"); wantMember = null; };
const clicked = (href, mods) => { let stop = false; click({ ...mods, target: { closest: () => ({ getAttribute: () => href }) }, preventDefault: () => { stop = true; } }); return stop; };
const follow = href => { if (!clicked(href)) location.hash = href; };
""" + part + mention + """
const out = [], seen = () => out.push(urls());
""" + opened + """
route(); follow("#/"); seen();  // the app opens with no hash
follow("#/teams/x"); load(); seen();
history.go(-1); out.push(location.hash); history.go(1); load();
follow("#/teams/x"); follow("#/teams/x/chat"); location.hash = canon("#/teams/x"); seen();  // the page on screen, spelled otherwise
follow("#/teams/x/chat/qa"); follow("#/teams/x/settings"); follow("#/teams/x/chat"); seen();
mention("lead", "@lead").onclick(); out.push(current); history.go(-1); out.push([location.hash, current]);  // an @name is a link: Back to qa
out.push([{ altKey: true }, { metaKey: true }, {}].map(mods => clicked(location.hash, mods)));  // modified clicks are the browser's
console.log(JSON.stringify(out));"""
        res = subprocess.run(["node", "-e", js], capture_output=True, text=True)
        self.assertEqual(res.returncode, 0, res.stderr)
        chat, qa, settings = "#/teams/x/chat/lead", "#/teams/x/chat/qa", "#/teams/x/settings"
        self.assertEqual(json.loads(res.stdout), [["#/"], ["#/", chat], "#/", ["#/", chat], ["#/", chat, qa, settings, qa],
                                                  "lead", [qa, "qa"], [False, False, True]])

    def test_page_template_delete_goes_back_to_the_list_it_came_from(self):
        import shutil
        if not shutil.which("node"):
            self.skipTest("node not installed")
        src = page_text()
        listeners = src[src.index("// Each history entry remembers"):src.index("// The team page shows one of these")]
        delete = src[src.index('$("tpl-ed-del").onclick'):]
        delete = delete[:delete.index("\n};\n") + 4]
        self.assertIn('history.replaceState(history.state, "", tplHash(e.old))', src)  # a rename keeps where it was opened from
        js = FAKE_HISTORY + """const list = "#/settings/templates", editor = list + "/web", els = {}, $ = id => els[id] ||= {};
let ed, done;
const arm = () => true, tplWrite = f => { done = f(); }, api = async () => ({}), poll = () => () => {}, drawTplList = () => {};
const follow = url => { location.hash = url; }, remove = async () => { ed = { old: "web" }; els["tpl-ed-del"].onclick(); await done; };
stack[0].url = editor;  // opened by its link, then to the list and Back
""" + listeners + delete + """
(async () => {
  const out = [];
  follow(list); history.go(-1); await remove(); out.push(urls());  // no list before it: the list takes its place
  follow("#/"); follow(list); follow(editor); await remove(); out.push(urls()); history.go(-1); out.push(location.hash);
  history.go(1); follow(editor); follow("#/"); history.go(-1); await remove(); out.push(urls());  // Back to the editor from elsewhere
  follow("#/"); follow(editor); await remove(); out.push(urls());  // opened from the dashboard
  console.log(JSON.stringify(out));
})();"""
        res = subprocess.run(["node", "-e", js], capture_output=True, text=True)
        self.assertEqual(res.returncode, 0, res.stderr)
        lst = "#/settings/templates"
        self.assertEqual(json.loads(res.stdout), [[lst], [lst, "#/", lst], "#/", [lst, "#/", lst], [lst, "#/", lst, "#/", lst]])

    def test_page_composer_shows_the_members_model_context_and_folder(self):
        # checked in headless Chrome: one card, menu upward (keyboard, Escape, outside click), ring colours, light and dark
        import shutil
        if not shutil.which("node"):
            self.skipTest("node not installed")
        src = page_text()
        part = "\n".join([page_model_names(src),
                          src[src.index("const ctxBand"):src.index("const stateOf")],
                          src[src.index("// a member's model or effort (the composer"):src.index("\n});\n", src.index("const saveRun =")) + 4],
                          src[src.index("const CLI_NAMES"):src.index("// Newest PAGE items")],
                          src[src.index("// The composer's tool row"):src.index("// Attachments: picked, pasted or dropped files")]])
        js = """const els = {}, on = {}, listen = at => (type, f) => { on[`${at} ${type}`] = f; };
const $ = id => els[id] ||= { id, value: "", hidden: id.endsWith("pop"), attrs: {}, draws: 0, style: { setProperty(k, v) { this[k] = v; } },
  setAttribute(k, v) { this.attrs[k] = v; }, removeAttribute(k) { delete this.attrs[k]; }, replaceChildren(...k) { this.kids = k; this.draws++; },
  addEventListener: listen(id), getBoundingClientRect: () => ({ right: 1000, top: 600 }), contains: () => false, querySelector: () => null, focus() {} };
const h = (tag, a, ...kids) => ({ a: a || {}, kids, text: kids.join("") }), el = (tag, cls, text) => h(tag, { class: cls }, text), tok = n => `${Math.round(n / 1000)}k`;
const document = { activeElement: null, documentElement: { clientWidth: 1100 }, querySelector: () => null, addEventListener: listen("document") };
const window = { innerHeight: 700, addEventListener: listen("window") };
let pending = [], suggestion = "", team = "t", current = "dev", row = { name: "dev", display: "Dev", cli: "claude", session: "s1", model: "default", model_set: null, effort: "high" };
const teamOf = () => ({ members: [row, { ...row, name: "lead" }] }), m = (id, alias, name) => ({ id, alias, name }), modelList = { cli: { claude: { models: [m("claude-opus-5-5", "opus", "Opus 5.5"), m("claude-sonnet-5-5", "sonnet", "Sonnet 5.5")], default: null } } }, effortList = { claude: ["low", "medium", "high"] };
const errs = [], guard = f => (...a) => { const p = f(...a); p?.catch?.(e => errs.push(e.message)); return p; }, poll = f => () => f(), loadOverview = async () => {}, loadMembers = async () => {};
const uiZoom = () => 1;
let cfg = {}, reloaded = 0, view = "team", tab = "chat", elsewhere = null;  // elsewhere: a config change made in another tab
const loadCfg = async () => { await 0; elsewhere?.(); }, badge = () => null, loadCommands = async () => { reloaded++; };
let switched = null;  // the CLI another client moved the member to
const postSay = (by, body, t) => inRunQ(() => api("/api/say", body, t)), calls = [], done = [], api = (url, body, t) => url === "/api/members" ? Promise.resolve([{ name: "dev", cli: switched || "claude" }]) : (calls.push(body.effort ?? [url, body, t]), new Promise((ok, fail) => done.push({ ok, fail })));
let members = [], over = { teams: [] }; const loadLog = () => {};
""" + part + """
const dev = { name: "dev", display: "Dev", cli: "claude", model: "claude-opus-5-5", model_set: "opus", effort: "high", state: "active", workdir: "/w/dev", branch: "b/dev", repo: "/r", context: { tokens: 139000, window: 200000 } };
const draw = (m, ot) => { drawTools(m, ot); const r = $("runbtn"), c = $("ctxring");
  return [r.textContent, !!r.disabled, c.hidden ? null : [c.className, c.style["--p"], c.title.split(". ")[0]], $("under").kids.map(k => k.text)]; };
const out = [draw(dev, { members: [dev], allow_domains: null }), draw({ ...dev, model: "default", effort: null, branch: null, repo: null, context: null }, { members: [{ ...dev, model_set: null }], allow_domains: [] }),
  draw(dev, { members: [dev], archived: true, allow_domains: null })[1], draw({ ...dev, state: "fired" }, { members: [dev], allow_domains: null })[1]];
for (const [text, files] of [["", 0], ["  ", 0], ["hi", 0], ["", 1]]) { $("msg").value = text; pending = Array(files).fill({}); syncBox(); out.push($("send").disabled); }
for (const [s, text] of [["run the tests", ""], ["run the tests", "x"], ["", ""]]) { suggestion = s; $("msg").value = text; syncBox(); out.push([$("suggested").hidden, $("sugtext").textContent, $("msg").attrs["aria-describedby"] ?? null, $("sugdesc").textContent]); }
// the menu: it follows a change made elsewhere, is rebuilt only then, and never stays for another member, team or read-only chat
const pop = $("runpop"), buttons = () => pop.kids.flatMap(k => k.kids.flat()).filter(b => b.a?.["data-key"]), pressed = () => buttons().filter(b => b.a["aria-pressed"] === "true").map(b => b.a["data-key"]);
const label = b => b.kids.flat().filter(Boolean).map(k => k.text ?? k).join(" ");
const see = () => [pop.hidden, $("runbtn").attrs["aria-expanded"]], menu = [], show = (m = dev, ot = { members: [dev, { ...dev, name: "lead" }] }) => drawTools(m, ot);
$("runbtn").onclick(); menu.push([see(), pressed()]);
show(); row = { ...row, effort: "low" }; show(); show(); menu.push([pressed(), pop.draws]);
// names come from the table: the unset entry is what no model set runs; a member's own value takes its entry's place or goes on top
const dflt = m => modelList.cli.claude.default = m, was = row;
const named = (r, d = null) => { row = r; dflt(d); pop.hidden = true; $("runbtn").onclick(); return [buttons().map(label).filter((_, i) => buttons()[i].a["data-key"].startsWith("model:")), pressed()[0]]; };
const labels = [named(was), named(was, m("claude-sonnet-5-5", "sonnet", "Sonnet 5.5")), named({ ...was, model_set: "claude-opus-5-5" }), named({ ...was, model_set: "opus[1m]" }),
  named({ ...was, model_set: "opus[1m]", ran: "claude-opus-5-5[1m]" }), named({ ...was, model_set: "claude-fable-5-2" })];
const shows = rows => rows.map(([set, ran, d]) => { dflt(d || null); drawTools(was, { members: [{ ...was, model_set: set, ran }] }); return $("runbtn").textContent.split(" · ")[0]; });
const button = shows([[null, "claude-opus-5-4"], [null, "claude-opus-5-4", m("claude-opus-5-5[1m]", "opus[1m]", "Opus 5.5[1m]")], ["opus", null], ["opus", "claude-opus-5-5"], ["haiku", null], ["claude-opus-4-1", null]]);
dflt(null);
over = { teams: [] }; row = was; named(was); labels.push(pop.kids[3].a.class, button); pop.hidden = true; $("runbtn").onclick();
current = "lead"; show({ ...dev, name: "lead" }); menu.push(see());
for (const close of [() => { team = "u"; show(); team = "t"; }, () => show(dev, { members: [dev], archived: true }), () => on["window hashchange"](), () => on["window click"]({ composedPath: () => [] }),
  () => on["document keydown"]({ key: "Escape", preventDefault() {} })]) { current = "dev"; $("runbtn").onclick(); close(); menu.push(see()); }
$("runbtn").onclick(); on["window click"]({ composedPath: () => [pop] }); on["document keydown"]({ key: "Escape", defaultPrevented: true }); menu.push(see());
// Tab inside it stays; past either end it closes (the focused button is the first of two, then the last)
pop.querySelectorAll = () => ["a", "b"];
for (const [at, shiftKey] of [["a", false], ["b", true], ["b", false], ["a", true]]) { pop.hidden = true; $("runbtn").onclick(); document.activeElement = at; on["runpop keydown"]({ key: "Tab", shiftKey, preventDefault() {} }); menu.push(pop.hidden); }
// arrows: Up/Down walk the models and take the effort row as one stop; Left/Right walk that row
const keys = ["model:", "model:opus", "effort:", "effort:low", "effort:high"].map(k => ({ dataset: { key: k }, getAttribute: () => String(k === "effort:low"), focus() { document.activeElement = this; } }));
pop.querySelectorAll = () => keys; pop.hidden = false;
const walk = (from, ...arrows) => { document.activeElement = keys.find(b => b.dataset.key === from); return arrows.map(key => (on["runpop keydown"]({ key, preventDefault() {} }), document.activeElement.dataset.key)); };
const arrows = [walk("model:opus", "ArrowDown", "ArrowRight", "ArrowLeft", "ArrowLeft", "ArrowDown"), walk("model:", "ArrowUp", "ArrowUp"), walk("model:opus", "ArrowRight")];
// the CLI row is a stop of its own, with its own Left/Right
keys.unshift(...["claude", "codex"].map(k => ({ dataset: { key: `cli:${k}` }, getAttribute: () => String(k === "claude"), focus() { document.activeElement = this; } })));
arrows.push(walk("model:", "ArrowUp", "ArrowRight", "ArrowDown"), walk("cli:codex", "ArrowLeft", "ArrowUp"));
// the context panel: what the ring says, and Compact now sends /compact as the message box would; one panel at a time
const ctx = $("ctxpop"), compact = () => ctx.kids.find(k => k.a.onclick), text = () => ctx.kids.filter(k => !k.a.onclick).map(k => k.text);
const openCtx = (m = dev, extra = {}) => { members = [m]; current = "dev"; show(m, { members: [dev], ...extra }); ctx.hidden = true; $("ctxring").onclick(); };
pop.hidden = false; openCtx(); const panel = [[pop.hidden, ctx.hidden, $("ctxring").attrs["aria-expanded"]], text(), [compact().text, !!compact().a.disabled]];
members = [{ ...dev, context: { tokens: 20000, window: 200000 } }]; show(members[0]); panel.push(text()[1]);
openCtx({ ...dev, cli: "codex" }); panel.push([text()[3], compact() ?? null]);
openCtx({ ...dev, state: "fired" }); panel.push(!!compact().a.disabled);
openCtx(dev, { archived: true }); panel.push(!!compact().a.disabled);
openCtx(); show({ ...dev, context: null }); panel.push(ctx.hidden);
openCtx(); on["document keydown"]({ key: "Escape", preventDefault() {} }); panel.push(ctx.hidden);
openCtx(); current = "lead"; show({ ...dev, name: "lead" }); panel.push(ctx.hidden);
current = "dev";
// the model menu closed by the context button still holds the focus: its focusout leaves the new panel; an open one closes
openCtx(); on["runpop focusout"]({ relatedTarget: "compact" }); panel.push(ctx.hidden);
ctx.hidden = true; pop.hidden = false; on["runpop focusout"]({ relatedTarget: "elsewhere" }); panel.push(pop.hidden);
// the saves go one after another, a failed one included: the last pick wins
(async () => {
  const tick = () => new Promise(r => setTimeout(r));
  const first = saveRun("effort", "dev", "low", "t", "claude"); saveRun("effort", "dev", "medium", "t", "claude"); await tick();
  const before = calls.slice(); done[0].fail(new Error("no")); await first.catch(() => {}); await tick();
  done[1].ok(); await tick();
  // Compact now waits for a pending save, so it can't run with the old settings
  const n = calls.length; saveRun("effort", "dev", "max", "t", "claude"); openCtx(); compact().a.onclick(); await tick();
  const compacted = [ctx.hidden, calls.slice(n)]; done.at(-1).ok(); await tick(); compacted.push(calls.slice(n + 1));
  modelList.cli.claude.models[0] = { ...modelList.cli.claude.models[0], effort: "medium", efforts: ["low", "medium"] };
  const levels = () => buttons().filter(b => b.a["data-key"].startsWith("effort:")), efforts = [];
  current = "dev";
  for (const set of [null, "low", "max"]) { row = { ...was, model_set: "opus", effort: set }; pop.hidden = true; $("runbtn").onclick(); efforts.push([levels().map(label), pressed()[1] ?? null]); }
  for (const set of [null, "low"]) { show({ ...dev, effort: set }, { members: [{ ...dev, model_set: "opus", ran: null }] }); efforts.push($("runbtn").textContent); }
  const sent = calls.length;
  for (const at of [1, 2]) { levels()[at].a.onclick(); await tick(); done.at(-1).ok(); await tick(); }
  efforts.push(calls.slice(sent));
  row = { ...was, model_set: "my-model", effort: "low" }; pop.hidden = true; $("runbtn").onclick(); efforts.push(levels().map(label));
  levels().at(-1).a.onclick(); await tick(); efforts.push(calls.at(-1)); done.at(-1).ok(); await tick();
  // the default (medium) is not among the levels: "clear" too
  modelList.cli.claude.models[0].efforts = ["low"];
  row = { ...was, model_set: "opus", effort: "low" }; pop.hidden = true; $("runbtn").onclick(); efforts.push(levels().map(label));
  // switched to Codex since the menu was drawn: its Claude choices are not saved
  done.at(-1).ok(); await tick();  // the oks above run one behind (Compact now's say): the last save is still pending
  switched = "codex"; const kept = calls.length; let said = "";
  await levels()[0].a.onclick().catch(e => { said = e.message; }); efforts.push([said, calls.length - kept]);
  // the CLI switch: only with somewhere to go; one press arms it, Switch posts it in the saves' queue; not while working
  switched = null;
  const clis = () => buttons().filter(b => b.a["data-key"].startsWith("cli")).map(b => [b.a["data-key"], b.a["aria-pressed"] ?? null, b.a.class ?? null, !!b.a.disabled]);
  const press = k => buttons().find(b => b.a["data-key"] === k).a.onclick(), open = (set = {}) => { row = { ...was, ...set }; pop.hidden = true; $("runbtn").onclick(); }, sw = [], from = calls.length;
  cfg = { claude: { on: true, installed: true }, codex: { on: true, installed: false } }; open(); sw.push(clis());
  cfg.codex.installed = true; open(); sw.push(clis());
  press("cli:codex"); sw.push(clis(), calls.length - from);
  press("cli:claude"); sw.push(clis().length);
  press("cli:codex"); open(); sw.push(clis().length);  // reopened: unarmed
  press("cli:codex"); const going = press("cli-go"); await tick(); done.at(-1).ok(); await going; sw.push(calls.slice(from), reloaded, clis().length);
  open({ state: "working" }); sw.push(clis(), buttons().find(b => b.a["data-key"] === "cli:codex").a.title);
  members = [{ name: "dev", busy: true }]; open(); sw.push(clis()); members = [];  // the chat's poll is ahead of the overview
  // an arm ends everywhere it shows, and a button left over from it sends nothing
  const real = setTimeout; let expire; globalThis.setTimeout = (f, ms) => ms === 8000 ? (expire = f, 0) : real(f, ms);
  const arm = () => { open(); press("cli:codex"); return buttons().find(b => b.a["data-key"] === "cli-go"); }, ends = [], at = calls.length;
  const shown = () => !!armedCli("t", "dev");
  open(); press("cli:codex"); expire(); ends.push(clis().length, !!armedCli("t", "dev"));  // the menu
  let go = arm(); expire(); ends.push(shown()); await go.a.onclick();
  for (const other of [{ session: "later" }, { worked: "later" }, { cli: "codex" }]) { row = was; go = arm(); row = { ...was, ...other }; await go.a.onclick(); row = was; ends.push(shown()); }
  go = arm(); members = [{ name: "dev", busy: true }]; ends.push(shown()); members = []; ends.push(shown());
  open(); press("cli:codex"); closePanels(); ends.push(!!armedCli("t", "dev"));  // closed with its menu
  await tick(); ends.push(calls.length - at); errs.length = 0;
  // held in the saves' queue, the request still names the session that was confirmed, for the server to check
  saveRun("effort", "dev", "low", "t", "claude"); await tick(); const held = arm().a.onclick(); row = { ...was, session: "next" };
  done.at(-1).ok(); await tick(); done.at(-1).ok(); await held; ends.push(calls.at(-1)[1].session); row = was; errs.length = 0;
  pop.hidden = true; elsewhere = () => { cfg = { ...cfg, codex: { on: false, installed: true } }; }; arm(); await tick(); ends.push(shown(), errs.slice());
  globalThis.setTimeout = real;
  console.log(JSON.stringify([out, menu, before, calls.slice(0, n), labels, arrows, panel, compacted, efforts, sw, ends]));
})();"""
        out = json.loads(subprocess.run(["node", "-e", js], capture_output=True, text=True, check=True).stdout)
        out, menu, before, after, labels, arrows, panel, compacted, efforts, sw, ends = out
        self.assertEqual(ends, [2, False, False, False, False, False, False, False, False, 0, "s1", False, ["Codex is off or not installed"]])
        idle = [["cli:claude", "true", None, False], ["cli:codex", "false", None, False]]
        self.assertEqual(sw, [[], idle, [idle[0], ["cli:codex", "false", "armed", False], ["cli-go", None, "go", False]], 0, 2, 2,
                              [["/api/cli", {"name": "dev", "cli": "codex", "session": "s1"}, "t"]], 1, 2,
                              [["cli:claude", "true", None, True], ["cli:codex", "false", None, True]], "Dev is working; stop them first",
                              [["cli:claude", "true", None, True], ["cli:codex", "false", None, True]]])
        mid = "medium default"
        self.assertEqual(efforts, [[["low", mid], "effort:medium"], [["low", mid], "effort:low"], [["max", "low", mid], "effort:max"],  # a level the model lacks stays listed
                                   "Opus 5.5 · medium", "Opus 5.5 · low", ["low", "default"],  # picking the default one clears the setting
                                   ["low", "medium", "high", "clear"], "default",  # unknown default: "clear" does
                                   ["low", "clear"], ["dev switched to Codex: nothing was saved", 0]])
        self.assertEqual(compacted, [True, ["max"], [["/api/say", {"name": "dev", "text": "/compact", "files": []}, "t"]]])
        plain, opus, sonnet = "Default", "Opus 5.5", "Sonnet 5.5"
        self.assertEqual(labels, [
            [[plain, opus, sonnet], "model:"],  # no configured default: whatever the member ran last is not guessed from
            [[sonnet + " · default", opus, sonnet], "model:"],
            [[plain, opus + " · pinned", opus, sonnet], "model:claude-opus-5-5"],  # an exact id: its own row, told apart from the alias
            [[plain, "opus[1m]", opus, sonnet], "model:opus[1m]"],  # not listed: on top, as it is
            [[plain, "Opus 5.5[1m]", opus, sonnet], "model:opus[1m]"],  # until a turn says what it is
            [[plain, "Fable 5.2", opus, sonnet], "model:claude-fable-5-2"],
            "seg",
            ["Opus 5.4", "Opus 5.4", "Opus 5.5", "Opus 5.5", "haiku", "Opus 4.1"],  # the button: what it last ran, over the configured default
        ])
        self.assertEqual(arrows, [["effort:low", "effort:high", "effort:low", "effort:", "model:"], ["effort:low", "model:opus"], ["model:opus"], ["cli:claude", "cli:codex", "model:"], ["cli:claude", "effort:low"]])
        shown = ["Context", "70% used", "139,000 of 200,000 tokens", "Compacts automatically at this size."]
        self.assertEqual(panel, [[True, False, "true"], shown, ["Compact now", False], "10% used",
                                 ["The context window.", None], True, True, True, True, True, False, True])
        shut = [True, "false"]
        self.assertEqual(menu, [[[False, "true"], ["model:", "effort:high"]], [["model:", "effort:low"], 2], shut, shut, shut, shut, shut, shut, [False, "true"], False, False, True, True])
        self.assertEqual((before, after), (["low"], ["low", "medium"]))
        self.assertEqual(out, [
            ["Opus 5.5 · high", False, ["ctx-queue", 70, "ctx 139k of 200k: 139,000 of 200,000 tokens (70%)"], ["worktree", "b/dev", "no sandbox"]],
            ["Default", False, None, ["team folder", "sandbox on"]],
            True, True, True, True, False, False,
            [False, "run the tests", "sugdesc", "Suggestion: run the tests. Press Tab to insert it."], [True, "run the tests", None, ""], [True, "", None, ""]])
        html = (ROOT / "index.html").read_text()
        card = html[html.index('<div id="compose">'):html.index('<div id="under">')]
        for id in ("replyto", "chips", "msg", "files", "attach", "runbtn", "ctxring", "send"):
            self.assertIn(f'id="{id}"', card)
        for id in ("attach", "send"):  # drawn, not a "+" or arrow character: a glyph sits off the circle's centre
            self.assertRegex(card, f'id="{id}"[^>]*><svg [^>]*aria-hidden="true">')
        # the menu is shown with `hidden`, not the popover API
        self.assertIn('id="runpop" role="dialog" aria-label="Model and effort" hidden>', html)
        self.assertNotRegex(part, r"togglePopover|showPopover|:popover-open")
        self.assertIn('id="ctxpop" role="dialog" aria-label="Context used" tabindex="-1" hidden>', html)
        self.assertIn('<button type="button" id="ctxring" aria-haspopup="dialog"', card)
        self.assertIn('<span id="sugdesc" hidden></span>', card)
        self.assertIn("<kbd>Tab</kbd></div>", card)
        self.assertIn('ev.key === "Tab" && !ev.shiftKey && suggestion && !$("msg").value', src)

    def test_page_chat_position_is_kept_per_team_and_member(self):
        page = page_text()
        sel = page[page.index("function select(name)"):page.index("// Thumbnails under replies")]
        self.assertLess(sel.index("stash();"), sel.index('$("log").replaceChildren();'))  # saved before the log is cleared
        self.assertIn("saved.get(key)", sel)
        self.assertIn("closePanels();", sel)  # an open menu or panel is the last member's
        self.assertLess(page.index("stash(); swapDraft(null); team = t;"), page.index("members = []; current = null;"))
        stash = page[page.index("function stash()"):page.index("function restoreScroll()")]
        self.assertNotIn("scrollTop", stash.split("\n")[1])  # a hidden log reads 0: lastTop is the position
        self.assertIn("after !== next", page)  # a stale answer after leaving and returning is dropped
        self.assertIn("saved.delete(k); dropDraft(k);", page)  # firing forgets the chat, its topics too
        self.assertIn("shortcut: memory only", page)

    def test_page_tool_steps_fold_into_one_details_per_run(self):
        # checked in headless Chrome: consecutive tool entries share a closed <details>; its summary is the count and the latest first line
        page = page_text()
        fold = page[page.index("function foldTool"):page.index("async function loadLog")]
        self.assertIn('h("details", { class: "tools" }', fold)
        self.assertIn("textContent", fold)
        self.assertNotIn("innerHTML", fold)
        self.assertIn('if (e.kind === "tool") foldTool(log, box, e.text);', page)
        self.assertIn("details.tools > summary { display: block; overflow: hidden; white-space: nowrap; text-overflow: ellipsis;", page)

    def test_page_log_draws_the_last_window_and_puts_older_ones_above(self):
        # loadLog/older/draw from chat.js under node with a small fake DOM: the first load is the last 200 lines, Show older puts the
        # 200 before them above (in order, the message the reader had stays at the same height), the button goes at line 0, a poll appends
        import shutil
        if not shutil.which("node"):
            self.skipTest("node not installed")
        src = page_text()
        js = chat_log_js(src) + r"""
const entry = i => ({ ts: "t" + i, from: i % 3 === 0 ? "you" : "lead", kind: i % 3 === 1 ? "tool" : "msg", text: (i % 3 === 0 ? "q" : "r") + i });
const label = b => b.cls.includes("older") ? "BTN" : b.cls.includes("tools") ? "tools" : b.kids[b.kids.length - 2];  // the entry's text, before its thumbs box
const shown = () => boxes().map(label);
const msgs = () => shown().filter(x => /^[qr]\d+$/.test(x)).map(x => +x.slice(1));
const reset = n => { log.kids = []; seen = {}; since = null; next = 0; oldest = 0; lastIn = null; pinned = true; LOG = Array.from({ length: n }, (_, i) => entry(i)); };
const out = {};
(async () => {
  out.small = [];
  for (const n of [0, 5, 200]) { reset(n); await loadLog(); out.small.push([n, shown().includes("BTN"), oldest, next]); }
  reset(450); await loadLog();
  out.first = [shown()[0], msgs()[0], msgs().at(-1), oldest, next];
  const anchor = log.children[1], y = anchor.getBoundingClientRect().top;
  await older();
  const m = msgs();
  out.second = [shown()[0], oldest, anchor.getBoundingClientRect().top === y, pinned, m[0], m.at(-1), m.every((v, i) => !i || v > m[i - 1])];
  await older();
  out.third = [shown()[0], oldest, msgs()[0], msgs().length];
  LOG.push(entry(450), entry(451)); pinned = true; await loadLog();
  out.poll = [next, msgs().slice(-2), shown()[0]];
  reset(450); await loadLog(); const p = older(); current = "other"; await p;
  out.switched = [oldest, msgs()[0]];
  current = "lead";
  reset(450); await loadLog(); calls = 0; await jumpPin({ key: "t99" });  // a pin older than the window: one page back finds it
  out.pinFound = [calls, pinGone, oldest, !!log.children.find(b => b._key === "t99")];
  reset(450); await loadLog(); calls = 0; await Promise.all([older(), older()]);  // a second Show older shares the request in flight
  out.shared = [calls, oldest];
  reset(450); await loadLog(); const o = older(); pinGone = ""; await jumpPin({ key: "t99" }); await o;  // a pin jump waits for a pending page, no "no longer in the chat"
  out.pinPending = [pinGone, oldest];
  reset(450); await loadLog(); pinGone = "x"; const j = jumpPin({ key: "t9" }); current = "other"; await j; current = "lead";  // left mid-jump: pins untouched
  out.pinLeft = [pinGone, oldest];
  reset(450); await loadLog(); const q = older(); tab = "settings"; await q; tab = "chat";  // hidden chat: the page is dropped, no scroll saved
  out.hidden = [oldest, msgs()[0]];
  // the "New" divider: [what follows each divider, its top in the log, pinned]
  const lines = () => boxes().flatMap((b, i) => b.cls === "unread-line" ? [[label(boxes()[i + 1]), b.getBoundingClientRect().top, pinned]] : []);
  const open = async (n, seenAt) => { reset(n); log.scrollTop = 0; since = seenAt; await loadLog(); return lines(); };
  out.unread = await open(450, "t400");
  LOG.push(entry(450)); await loadLog(); out.stays = lines().map(l => l[0]);
  out.fits = await open(450, "t446");
  out.read = await open(450, "t449");
  LOG.push(entry(450)); await loadLog(); out.readThenNew = lines();
  out.noMemory = await open(450, null);
  out.beyond = (await open(450, "t100")).map(l => l[0]);
  await older(); out.beyondOlder = [lines().length, boxes()[boxes().findIndex(b => b.cls === "unread-line") + 1].kids[1]._key];
  // answered while another tab is shown: nothing is measured then, the scroll happens once the log shows
  reset(450); log.scrollTop = 0; since = "t400"; const away = loadLog(); tab = "settings"; await away;
  restoreScroll(); const still = lineWait !== null; tab = "chat"; restoreScroll();
  out.deferred = [still, ...lines()[0]];
  log.scrollTop = 0; pinned = false; lastTop = 0; restoreScroll(); out.once = log.scrollTop;
  // left and came back while the first request was in flight (same member, same offset): the old answer is dropped
  reset(450); since = "t400"; const stale = loadLog(); openSeq++; since = "t440"; await stale;
  const dropped = [msgs().length, since]; await loadLog();
  out.stale = [...dropped, lines()[0][0]];
  // another tab: a request still in flight draws into the hidden log; that reads nothing, the divider and the mark come with the return
  const away2 = async () => { reset(5); restoreScroll(); since = null; await loadLog(); LOG.push(entry(5)); const r = loadLog(); tab = "settings"; await r; };
  await away2(); out.hiddenDraw = [seen["t/lead"], lines().length];
  tab = "chat"; restoreScroll(); out.shown = [seen["t/lead"], lines().map(l => l[0])];
  // nothing drawn while away: the first load after the return places it, before the first of them; the next return keeps it there
  reset(450); await loadLog(); restoreScroll(); since = null; tab = "settings"; LOG.push(...[450, 451, 452, 453].map(entry)); await loadLog();
  tab = "chat"; pinned = false; lastTop = 100; log.scrollTop = 0; restoreScroll(); out.kept = [log.scrollTop, lines().length];
  await loadLog(); out.fetched = [lines().map(l => l[0]), seen["t/lead"]];
  tab = "settings"; LOG.push(entry(455)); await loadLog(); tab = "chat"; restoreScroll(); await loadLog(); out.earlier = lines().map(l => l[0]);
  // drawn while hidden and the reader had scrolled up: back on Chat it scrolls to the new divider
  reset(450); await loadLog(); LOG.push(...Array.from({ length: 30 }, (_, i) => entry(450 + i))); const r = loadLog(); tab = "settings"; pinned = false; lastTop = 100; await r;
  tab = "chat"; restoreScroll(); out.scrolled = lines()[0];
  // nothing new: the saved place stays
  reset(450); await loadLog(); pinned = false; lastTop = 100; restoreScroll(); await loadLog(); out.same = [log.scrollTop, lines().length];
  // opening chats, through route()/select()/switchTeam(): what each shows and what it marks read
  const say = (who, ...tss) => (LOGS[who] ||= []).push(...tss.map(ts => ({ ts, from: who, kind: "msg", text: who + ts })));
  const wait = () => new Promise(r => setTimeout(r)), go = async hash => { location.hash = hash; route(); await wait(); };
  const view_ = () => [lines().map(l => l[0]), seen["t/lead"], seen["t/qa"]];
  const hiddenReply = async ts => { const p = loadLog(); tab = "settings"; $("tab-chat").hidden = true; say("lead", ts); await p; };  // in flight when Settings opens
  const fresh = async () => {
    LOGS = {}; say("lead", "t1"); say("qa", "t2", "t3"); seen = { "t/lead": "t1", "t/qa": "t2" };
    saved.clear(); current = logKey = null; since = null; log.replaceChildren(); members = [{ name: "lead" }, { name: "qa" }]; pinned = true; team = "t";
    await go("#/teams/t/chat/lead"); await hiddenReply("t4"); await go("#/teams/t/settings");
  };
  await fresh(); const unshown = seen["t/lead"];
  await go("#/teams/t/chat/qa"); out.otherLink = [unshown, ...view_()];  // QA's Chat link from Settings: Lead was never shown
  await go("#/teams/t/chat/lead"); out.cached = view_();
  await go("#/teams/t/chat/qa"); await go("#/teams/t/chat/lead"); out.reread = view_();  // nothing unread: the last visit's divider is gone
  await fresh(); await go("#/teams/u/chat/x"); const away_ = seen["t/lead"];
  await go("#/teams/t/chat/lead"); members = [{ name: "lead" }]; select("lead"); await wait(); out.teamBack = [away_, ...view_()];  // as loadMembers does
  await fresh(); await go("#/teams/t/chat/qa"); say("lead", ...Array.from({ length: 30 }, (_, i) => "t4" + (10 + i)));
  await go("#/teams/t/chat/lead"); out.cachedMore = [lines()[0], lines().length];  // one unread drawn, more to fetch: the divider stays in view
  await fresh(); await go("#/teams/t/chat/qa"); await go("#/teams/t/settings/lead"); out.notShown = seen["t/lead"];  // picked, but Settings shows
  await fresh(); await go("#/teams/t/chat"); pinned = false; log.scrollTop = lastTop = 0; say("lead", ...Array.from({ length: 30 }, (_, i) => "t5" + (10 + i))); await loadLog();
  out.scrolledUp = [log.scrollTop, lines().map(l => l[0])];  // scrolled up after the return: the next poll leaves the reader there
  // reopened on a divider with a screenful below it, then New messages ↓ while the load is pending: the reader stays at the bottom
  await fresh(); say("lead", ...Array.from({ length: 30 }, (_, i) => "t4" + (10 + i))); tab = "chat"; els["tab-chat"].hidden = true; await loadLog(); await go("#/teams/t/chat/qa");
  say("lead", "t5"); location.hash = "#/teams/t/chat/lead"; route(); const atLine = [lines()[0][1], pinned]; toBottom(); await wait();
  out.jumped = [...atLine, pinned, log.scrollTop === log.scrollHeight - 500, lines().length];
  LOGS = {}; whoNames.lead = "Assistant"; reset(3); await loadLog();  // Reply names the sender as the log does
  out.replyTo = boxes().map(b => b.querySelector(".reply-btn")?.props["aria-label"]).filter(Boolean);
  // the assistant's hint (app.css shows it on #log[data-nomsg]): [while loading, loaded]
  const hinted = async open => { open(); const before = !!log["data-nomsg"]; await wait(); return [before, !!log["data-nomsg"]]; };
  saved.clear(); current = logKey = null; next = 0; log.replaceChildren();
  LOGS = { lead: [{ ts: "t1", from: "coteam", kind: "event", text: "hired by you" }], qa: [] };
  out.hint = [await hinted(() => select("lead"))];  // only the hire event
  LOGS.lead.push({ ts: "t2", from: "you", kind: "msg", text: "q" }); await loadLog(); out.hint.push(!!log["data-nomsg"]);  // the first message
  out.hint.push(await hinted(() => select("qa")), await hinted(() => select("lead")));  // an empty log; back to the one with a message
  // topics: a tab has its own log (?topic=) and kept nodes, All draws a line where the topic changes, the tab comes back with
  // the chat, and a search hit or pin outside the open topic opens All
  saved.clear(); current = logKey = null; next = 0; log.replaceChildren(); tpStore = {};
  const e = (ts, text, topic) => ({ ts, from: "you", kind: "msg", text, ...topic && { topic } });
  LOGS = { lead: [e("t1", "plain"), e("t2", "one", "d"), e("t3", "two", "d"), { ts: "t4", from: "coteam", kind: "event", text: "note" }, e("t5", "after")], qa: [] };
  members = [{ name: "lead", topics: [{ id: "d", name: "Design" }] }, { name: "qa" }];
  const drawn = () => boxes().map(b => b.cls === "tsep" ? "| " + b.textContent : b._e?.text).filter(Boolean);
  select("lead"); await wait(); const all = drawn();
  openTopic("d"); await wait(); const inTopic = [drawn(), urls.at(-1)];
  calls = 0; openTopic(""); const kept = [drawn().length, calls];  // drawn from what was kept, before the poll answers
  await wait(); openTopic("d"); select("qa"); await wait(); const other = topic; select("lead"); await wait(); const back = topic;
  await pickHit({ ts: "t1", from: "you", text: "plain" });  // as a click on the search hit: opening All closes the search, and still jumps
  out.topics = [all, inTopic, kept, other, back, boxes().find(b => b.cls.includes(" hl"))?._e.text, topic];
  // read = drawn: a topic's count clears on its tab, or in All only once its unread answers are inside the window, and
  // the member's own mark waits for that
  const a = (ts, topic) => ({ ts, from: "lead", kind: "msg", text: "a" + ts, ...topic && { topic } });
  const [design] = members[0].topics, marks = () => [seen["t/lead/d"] || null, seen["t/lead"] || null];
  saved.clear(); current = logKey = null; next = 0; since = null; log.replaceChildren(); tpStore = {}; topic = ""; seen = {};
  LOGS = { lead: [a("t100", "d"), ...Array.from({ length: 200 }, (_, i) => a("t" + (200 + i)))], qa: [] };
  design.answers = ["t100"];
  select("lead"); await wait(); await loadLog(); out.read_ = [marks()];
  openTopic("d"); await wait(); await loadLog(); out.read_.push(marks());
  openTopic(""); await wait(); await loadLog(); out.read_.push(marks());
  // and only one known before the request: not on a failed one, a chat left meanwhile, or a request already out
  const r_ = loadLog(); design.answers = ["t500", "t100"]; await r_; out.read_.push(seen["t/lead/d"]);
  down = true; await loadLog().catch(() => {}); down = false; out.read_.push(seen["t/lead/d"]);
  const q_ = loadLog(); openTopic("d"); await q_; out.read_.push(seen["t/lead/d"]);
  await loadLog(); out.read_.push(seen["t/lead/d"]);
  console.log(JSON.stringify(out));
})();
"""
        out = json.loads(subprocess.run(["node", "-e", js], capture_output=True, text=True, check=True).stdout)
        self.assertEqual(out["otherLink"], ["t1", ["qat3"], "t1", "t3"])
        self.assertEqual(out["cached"], [["leadt4"], "t4", "t3"])
        self.assertEqual(out["reread"], [[], "t4", "t3"])
        self.assertEqual(out["teamBack"], ["t1", ["leadt4"], "t4", "t2"])
        self.assertEqual(out["cachedMore"], [["leadt4", 10, False], 1])
        self.assertEqual(out["notShown"], "t1")
        self.assertEqual(out["jumped"], [10, False, True, True, 1])
        self.assertEqual(out["scrolledUp"], [0, ["leadt4"]])
        self.assertEqual(out["hiddenDraw"], ["t2", 0])  # t5 is drawn, not read
        self.assertEqual(out["shown"], ["t5", ["r5"]])
        self.assertEqual(out["kept"], [100, 0])  # the saved place, until there is something to show
        self.assertEqual(out["fetched"], [["r452"], "t452"])
        self.assertEqual(out["replyTo"], ["Reply to you", "Reply to Assistant"])
        self.assertEqual(out["hint"], [[False, True], False, [False, True], [False, False]])
        all_, in_topic, kept, other, back, hit, topic = out["topics"]
        self.assertEqual(all_, ["plain", "| Design", "one", "two", "note", "| No topic", "after"])
        self.assertEqual(in_topic[0], ["one", "two"])
        self.assertTrue(in_topic[1].endswith("limit=200&topic=d"), in_topic[1])
        self.assertEqual([kept[0], other, back, hit, topic], [7, "", "d", "plain", ""])
        self.assertEqual(out["read_"], [[None, None], ["t100#01", "t100"], ["t100#01", "t399"], "t100#01", "t100#01", "t100#01", "t500#01"])
        self.assertEqual(out["earlier"], ["r452"])
        self.assertEqual(out["scrolled"], ["r452", 10, False])
        self.assertEqual(out["same"], [100, 0])
        self.assertEqual(out["deferred"], [True, "r401", 10, False])
        self.assertEqual(out["once"], 0)  # a later return keeps the reader's place
        self.assertEqual(out["stale"], [0, "t440", "r443"])
        self.assertIn("openSeq++; lineWait = null;", src)
        self.assertEqual(out["unread"], [["r401", 10, False]])  # before the first unread answer (not the human's message), near the top
        self.assertEqual(out["stays"], ["r401"])  # a later answer neither moves it nor adds one
        self.assertEqual([[l[0], l[2]] for l in out["fits"]], [["r449", True]])  # all below it fits: stays at the bottom
        self.assertEqual([out["read"], out["readThenNew"], out["noMemory"]], [[], [], []])
        self.assertEqual(out["beyond"], ["tools"])  # the whole window unseen: on top of it
        self.assertEqual(out["beyondOlder"], [1, "t250"])
        self.assertEqual(out["small"], [[0, False, 0, 0], [5, False, 0, 5], [200, False, 0, 200]])  # empty, short, exactly a window: no button
        self.assertEqual(out["first"], ["BTN", 251, 449, 250, 450])  # button first; lines 250-449 drawn; oldest 250, next 450
        # [first box, oldest, the old top message did not move, unpinned, first and last message, ascending]
        self.assertEqual(out["second"], ["BTN", 50, True, False, 50, 449, True])
        self.assertEqual(out["third"], ["q0", 0, 0, 300])  # all 300 messages once, the button is gone
        self.assertEqual(out["poll"], [452, [449, 450], "q0"])  # new lines land at the bottom
        self.assertEqual(out["switched"], [250, 251])  # left the chat mid-request: the answer is dropped
        self.assertEqual(out["pinFound"], [1, "", 50, True])  # one page back, found, not marked gone
        self.assertEqual(out["shared"], [1, 50])  # two Show older at once: one request
        self.assertEqual(out["pinPending"], ["", 50])  # a pending page is waited for, not taken for the start of the log
        self.assertEqual(out["pinLeft"], ["x", 250])  # another chat's history isn't loaded, its pins aren't touched
        self.assertEqual(out["hidden"], [250, 251])  # a page that arrives while Chat is hidden is dropped

    def test_page_chat_topics_marks_queue_and_names(self):
        # the topic tabs' data under node; the strip, menus and bars are checked in headless Chrome
        import shutil
        if not shutil.which("node"):
            self.skipTest("node not installed")
        src = page_text()
        cut = lambda a, b: src[src.index(a):src.index(b)]
        js = r"""
let team = "t", current = "lead", topic = "", view = "team", tab = "chat", next = 1, loadingLog = true, seen = {}, sent = [], opened = [];  // a log poll in flight hides nothing
const members = [{ name: "lead", busy: true, topics: [{ id: "a", name: "Design", answers: ["2"], queued: 0, running: false }, { id: "b", name: "Bugs", queued: 1, running: true }] }];
const markSeen = (t, n, ts) => { if (ts && (seen[`${t}/${n}`] || "") < ts) seen[`${t}/${n}`] = ts; }, localStorage = { setItem() {}, getItem: () => null };
const st = s => s, h = (tag, props, ...kids) => ({ tag, props, kids: kids.filter(Boolean), setAttribute() {} }), el = (tag, cls, text) => h(tag, { class: cls }, text);
const log = { offsetParent: true, children: [] }, els = { log, msg: { focus() {} } };
const $ = id => els[id] ||= { dataset: {}, contains: () => false, querySelector: () => null, replaceChildren(...k) { this.kids = k; } };
const document = {}, guard = f => f, attached = s => [s, []], attachment = s => s, nameOf = s => "Lead", time = () => "T";
const api = async (url, body) => { sent.push(body); return { id: "n" }; }, loadMembers = async () => {}, drawTopics = () => {};
const openChat = (name, id) => { topic = id; opened.push(id); };
let reopened = []; const openAsks = b => reopened.push(b._e.topic || ""), settleChoices = () => {}, loadQueue = async () => {};
""" + cut("const TOPICS", "function startNaming") + cut("const focusTab", "// The menu is a popover") + cut("let queueOpen", "async function loadQueue") + r"""
(async () => {
  const [a, b] = members[0].topics, marks = () => [tpCount(a), tpCount(b), tpMark(a), tpMark(b)], out = [marks()];
  // a question in Design (and an answered one in Bugs): needs-you on Design only; the members poll reads nothing
  log.children = [{ _choices: [], _e: { topic: "a" } }, { _choices: [], _closed: true, _e: { topic: "b" } }];
  noteAsks(); out.push(marks());
  openTopic("b"); log.children = []; noteAsks(); out.push([marks()[2], savedTab("lead"), savedTab("qa")]);  // a tab not loaded keeps its mark
  openTopic("a"); noteAsks(); out.push(marks()[2]);  // loaded, and no open question any more
  // the queue strip: All lists everything and says where each goes, a topic only its own and what it waits for
  queueOpen = true;
  const items = [{ from: "you", ts: "1", text: "x", topic: "a" }, { from: "you", ts: "2", text: "y", topic: "b" }, { from: "qa", ts: "3", text: "z" }];
  const text = n => typeof n === "string" ? n : (n?.kids || []).map(text).join("");
  for (const id of ["", "a"]) { topic = id; drawQueue(items); out.push(els.queue.kids.map(text)); }
  topic = ""; opened = [];
  // a new name: one request for two Enters, the topic is shown at once and opened; a rename; an empty name cancels
  naming = { id: "" }; tpInput = { value: " New one " }; await Promise.all([saveName(), saveName()]);
  out.push([sent.splice(0), opened.splice(0), members[0].topics.at(-1).name, naming]);
  naming = { id: "a" }; tpInput = { value: "Looks" }; await saveName();
  naming = { id: "a" }; tpInput = { value: "  " }; await saveName(); await setClosed("a", true);
  out.push([sent.slice(), a.name, naming]);
  // removing a queued answer: only its topic's question opens again, and nothing if the chat changed meanwhile
  topic = ""; queueOpen = true;
  const ask = id => ({ _quote: "> q", _e: { topic: id } }), remove = () => els.queue.kids[1].kids[0].kids.find(k => k.tag === "button").props.onclick();
  for (const leave of [false, true]) {
    log.children = [ask("a"), ask("b"), ask()]; reopened = []; current = "lead";
    drawQueue([{ from: "you", ts: "1", text: "> q yes", topic: "b" }]);
    const gone = remove(); if (leave) current = "qa"; await gone; out.push(reopened);
  }
  console.log(JSON.stringify(out));
})();
"""
        out = json.loads(subprocess.run(["node", "-e", js], capture_output=True, text=True, check=True).stdout)
        start, asked, elsewhere, loaded, in_all, in_topic, created, renamed, removed, left = out
        self.assertEqual([removed, left], [["b"], []])
        self.assertEqual(start, [1, 0, None, "working"])
        self.assertEqual(asked, [1, 0, "needs", "working"])
        self.assertEqual(elsewhere, ["needs", "b", ""])
        self.assertIsNone(loaded)
        self.assertEqual(in_all[0], "▾3 queued")
        self.assertEqual([("in Design" in in_all[1]), ("in Bugs" in in_all[1])], [True, True])
        self.assertEqual(in_topic[0], "▾1 queued here · waits until Lead finishes its turn in Bugs")
        self.assertEqual(created, [[{"member": "lead", "name": "New one"}], ["n"], "New one", None])
        self.assertEqual(renamed, [[{"id": "a", "name": "Looks"}, {"id": "a", "closed": True}], "Looks", None])

    def test_page_chat_topics_unread_count(self):
        # answers newer than what the tab or All has shown; a topic the page just made has none
        import shutil
        if not shutil.which("node"):
            self.skipTest("node not installed")
        src = page_text()
        cut = lambda a, b: src[src.index(a):src.index(b)]
        js = r"""
const team = "t", current = "lead", h = (tag, props, text) => [props["aria-label"], text];
let seen = { "t/lead/a": "05#01" };
""" + cut("// A topic's read mark", "const tpMark = x") + cut("const tpBadge", "function openTopic") + r"""
const times = n => Array.from({ length: n }, (_, i) => String(40 - i));
const out = [tpCount({ id: "a", answers: ["07", "06", "05", "04"] }), tpCount({ id: "b", answers: ["07", "05"] }), tpCount({ id: "c" })];
// two answers in one second are two: the mark says how many of that second were read
out.push(tpCount({ id: "a", answers: ["05", "05", "04"] }), tpCount({ id: "a", answers: ["06", "05", "05"] }), tpMarkAt(["07", "07", "05"]), unreadTimes(["07", "07", "05"], "07#02").length);
out.push(tpBadge(tpCount({ id: "a", answers: times(19) })), tpBadge(tpCount({ id: "a", answers: times(20) })), tpBadge(0));
seen = null; out.push(tpCount({ id: "a", answers: ["9"] }));
console.log(JSON.stringify(out));
"""
        out = json.loads(subprocess.run(["node", "-e", js], capture_output=True, text=True, check=True).stdout)
        self.assertEqual(out, [2, 2, 0, 1, 2, "07#02", 0, ["19 unread", "19"], ["20+ unread", "20+"], None, 0])

    def test_page_chat_topics_unread_count_on_all(self):
        # answers with no topic, seen from a topic tab; opening All reads them
        import shutil
        if not shutil.which("node"):
            self.skipTest("node not installed")
        src = page_text()
        cut = lambda a, b: src[src.index(a):src.index(b)]
        js = r"""
const T = n => `2026-12-14T10:00:${String(n).padStart(2, "0")}+00:00`;
let team = "t", current = "lead", topic = "a", oldest = 0, seen = { "t/lead": T(9) };
const m = { name: "lead", state: "active", topics: [{ id: "a", answers: [] }], answers: [T(10), T(5)] };
const members = [m], teamOf = () => ({}), topicsOf = () => m.topics, topicOf = () => m.topics[0];
const markSeen = (t, n, ts) => { if (ts && (seen[`${t}/${n}`] || "") < ts) seen[`${t}/${n}`] = ts; };
const log = { offsetParent: true, children: [{ _answer: T(40) }] }, $ = () => log, nodeEntry = () => ({ ts: T(30) });
""" + line_of(src, "const readOnly") + cut("// A topic's read mark", "const tpMark = x") + cut("function readLog", "const unreadLine") + r"""
const load = () => {
""" + line_of(src, "  const all = {") + line_of(src, "  const known = (topic ?") + r"""  readTopics(known); readLog();
};
const sec = v => v && v.replace(/2026-12-14T10:00:(\d\d)\+00:00/, "$1");
const at = () => [allCount(m), sec(seen["t/lead/all"]), sec(seen["t/lead"])];
const out = [at()];  // the first time: what the member's mark passed is read, its own result a second later too
m.answers = [T(20), T(10), T(5)]; load(); out.push(at());  // a topic tab reads neither, nor moves the member's mark past them
seen["t/lead"] = T(25); out.push(at());  // the member's mark moving on anyway doesn't read it
topic = ""; oldest = 1; load(); out.push(at());  // All: not while it is above the drawn window
oldest = 0; load(); out.push(at());  // Show older got there
seen = {}; out.push(at()[0]);  // never read: all of them
// first seen with two unread answers, on a topic with a newer one: opening it hides neither
seen = { "t/lead": T(9) }; topic = "a"; m.answers = [T(21), T(20), T(5)]; m.topics[0].answers = [T(30)]; load(); out.push(at());
seen = { "t/lead": T(9) }; m.answers = [T(11)]; out.push(at()[0]);  // two seconds after the read message: a later turn's
seen = { "t/lead": T(9) }; m.answers = []; out.push(at()); m.answers = [T(50)]; out.push(at()[0]);
seen = {}; m.state = "fired"; out.push(at()); m.state = "active"; m.topics = []; out.push(at());  // nothing to start a mark from
console.log(JSON.stringify(out));
"""
        out = json.loads(subprocess.run(["node", "-e", js], capture_output=True, text=True, check=True).stdout)
        self.assertEqual(out, [[0, "10#01", "09"], [1, "10#01", "09"], [1, "10#01", "25"], [1, "10#01", "25"], [0, "20#01", "40"], 3,
                               [2, "05#01", "09"], 1, [0, "0", "09"], 1, [0, None, None], [0, None, None]])
        self.assertIn('"All", topic ? tpBadge(allCount(m)) : null)', src)

    def test_page_chat_topics_focus_moves_to_more(self):
        # drawTopics under node with a strip 40 px a child: the focused tab moves into More on a narrower strip, More takes the focus
        import shutil
        if not shutil.which("node"):
            self.skipTest("node not installed")
        src = page_text()
        cut = lambda a, b: src[src.index(a):src.index(b)]
        js = r"""
let team = "t", current = "lead", topic = "", width = 1000, seen = {}, replyTo = null;
const members = [{ name: "lead", topics: [{ id: "a", name: "A", last: "1" }, { id: "b", name: "B", last: "2" }] }];
const document = {}, CSS = { escape: s => s }, localStorage = { setItem() {}, getItem: () => null };
const node = (props = {}) => ({ props, kids: [], dataset: { f: props["data-f"] }, classList: { toggle() {} }, firstElementChild: {}, lastElementChild: {},
  focus() { document.activeElement = this; }, remove() { strip.kids = strip.kids.filter(k => k !== this); }, replaceChildren(...k) { this.kids = k; }, querySelectorAll: () => [{}, {}] });
const h = (tag, props) => node(props || {}), el = h, st = () => null, readOnly = () => false, composerCheck = () => {}, teamOf = () => null, nameOf = s => s, pinWhen = s => s;
const strip = Object.assign(node(), { contains: n => strip.kids.includes(n), querySelector: s => strip.kids.find(k => s === `[data-f="${k.props["data-f"]}"]`) || null });
Object.defineProperty(strip, "clientWidth", { get: () => width }); Object.defineProperty(strip, "scrollWidth", { get: () => strip.kids.length * 40 });
const els = { topics: strip }, $ = id => els[id] ||= node();
""" + cut("const TOPICS", "function openTopic") + cut("// A closed topic takes nothing", '$("tp-new").onclick') + r"""
const tabs = () => strip.kids.map(k => k.props["data-f"]), out = [];
drawTopics(); strip.querySelector('[data-f="a"]').focus();
for (width of [999, 170, 998]) { drawTopics(); if (width === 998) out.push(document.activeElement.props["data-f"]); else out.push([tabs(), document.activeElement.props["data-f"]]); }
// one topic, never opened: 1 px of WebKit's rounding under zoom keeps its tab, a real overflow doesn't
members[0].topics.length = 1; for (width of [159, 158]) { drawTopics(); out.push(tabs()); }
console.log(JSON.stringify(out));
"""
        out = json.loads(subprocess.run(["node", "-e", js], capture_output=True, text=True, check=True).stdout)
        self.assertEqual(out, [[["all", "a", "b", "more", "new"], "a"], [["all", "b", "more", "new"], "more"], "a",
                               ["all", "a", "more", "new"], ["all", "more", "new"]])

    def test_page_chat_topics_naming_field(self):
        # New topic and Rename type into a field that looks like a tab: no box or ring of its own, one underline as wide as it
        css = (ROOT / "app.css").read_text()
        rule = re.search(r"^  \.tp input \{(.*)\}$", css, re.M)[1]
        for d in ("border: 0;", "background: none;"):
            self.assertIn(d, rule)
        self.assertNotIn("outline", rule)  # forced colors would paint it as a box on a field without focus
        self.assertIn(".tp input:focus { outline: 2px solid transparent; outline-offset: -2px; }", css)
        self.assertIn(".tp:has(input) { padding: 0; }", css)
        self.assertIn(".tp:has(input:not(:focus)) { border-bottom-color: var(--muted); }", css)

    def test_page_chat_topics_forced_colors_underline(self):
        # forced colors paint a transparent border: the tabs that aren't open take the page's colour, so only the open one is marked
        css = (ROOT / "app.css").read_text()
        self.assertIn("@media (forced-colors: active) { .tp:not(.on) { border-bottom-color: Canvas; } }", css)

    def test_page_core_knows_no_voice(self):
        # voice, Whisper, Silero and the microphone are plugins now (design/plugins/PLAN.md): nothing in the page's own files names them
        # (the localStorage keys an older page left behind are not cleaned up)
        for f in ("index.html", "app.css", "app.js", "rail.js", "chat.js", "members.js", "settings.js"):
            hit = re.search(r"(?i)voice|whisper|silero|unmic|speech|microphone|\bmic\b|webkitSpeech", (ROOT / f).read_text())
            self.assertIsNone(hit, f"{f}: {hit and hit[0]}")

    def test_page_plugin_core(self):
        # app.js's plugin core under node: the `coteam` object, the places, the events, load order, a failed start, off and on later,
        # what `send` handlers add to /api/say, and where chat.js, rail.js and index.html fire the events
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
let team = "t", current = "lead", topic = "", view = "team", tab = "chat", memAt = 3, members = [{ name: "lead", display: "Lead", busy: true, queued: 2 }];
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
  mk("late", false); FILES.late = { "page.css": "i { color: blue }" }; mod("late", c => { c.add("composer", h("button")); c.on("off", () => LOG.push(["late", "off"])); c.on("plugins", () => LOG.push(["late", "plugins"])); });
  FILES.late["page.mjs"] = "x"; LOG.length = 0;
  await plugSwitch("late", true); await tick();
  const on1 = [names(), $("plug-composer").kids.length, document.head.kids.length, plug.run.get("late").mod.id];
  await plugSwitch("late", false); await tick();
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
        self.assertEqual(out["again"][1], 1)
        self.assertEqual(out["css"], ["started", 1])
        self.assertEqual(out["switchFail"], ["no save", "started"])
        self.assertEqual(out["coteam"][0], {"team": "t", "member": "lead", "topic": "", "shown": True, "busy": True, "queued": 2, "at": 3})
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
        chat, rail, html = ((ROOT / f).read_text() for f in ("chat.js", "rail.js", "index.html"))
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
let team = "t", current = "lead", topic = "", view = "team", tab = "chat", memAt = 0, members = [];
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
let team = "t", current = "lead", topic = "", view = "settings", tab = "chat", memAt = 0, members = [];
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
  const card = plugCard(plug.list[0]), find = n => n.props?.id === "plug-p-k" ? n : n.kids.map(k => k && k.kids && find(k)).find(Boolean);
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

    def test_page_leave_fires_when_the_chat_is_shown_again_by_the_route(self):
        # Settings -> Chat and away again before any members poll draws: the real route() must leave the composer open for `leave`, or the
        # second trip away says nothing (a microphone plugin would go on recording)
        import shutil
        if not shutil.which("node"):
            self.skipTest("node not installed")
        chat, rail = (ROOT / "chat.js").read_text(), (ROOT / "rail.js").read_text()
        js = chat[chat.index("let composerWas"):chat.index("// Unsent text and files stay")] + rail[rail.index("function route()"):rail.index('window.addEventListener("hashchange", route);')] + r"""
let view = "dash", tab = "chat", team = "t", current = "lead", topic = "", replyTo = null, left = 0, flash = "", over = null, wantMember = null, journalTeam = "", liveWait = 0, artTeam = "";
const members = [{ name: "lead", state: "active" }], readOnly = () => false, teamOf = () => null, topicOf = () => undefined, plugEmit = () => left++;
const node = () => ({ hidden: false, textContent: "", classList: { toggle() {}, contains: () => false }, close() {} }), $ = () => node();
const location = { hash: "" }, history = { replaceState() {} }, window = { scrollTo() {} };
const setTitle = () => {}, switchTeam = () => {}, select = () => {}, drawPanel = () => {}, TEAM_PANELS = ["chat", "settings", "hire"], openAppSettings = () => {}, drawNewTeam = () => {}, poll = f => f, loadLive = () => {};
const go = h => { location.hash = h; route(); }, out = [];
go("#/teams/t/chat/lead"); out.push(left);          // the chat opens: nothing left yet
go("#/teams/t/settings"); out.push(left);           // the gear: left once
go("#/teams/t/chat/lead"); go("#/teams/t/settings"); out.push(left);  // back to the chat and away again, no draw between: left again
go("#/teams/t/chat/lead"); go("#/settings"); out.push(left);          // and to another page
go("#/automations"); out.push(left);                // nothing open: nothing left
console.log(JSON.stringify(out));
"""
        r = subprocess.run(["node", "-e", js], capture_output=True, text=True, timeout=20)
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(json.loads(r.stdout), [0, 1, 2, 3, 3])

    def test_page_leave_fires_once_when_the_composer_closes(self):
        # a closed topic or a fired member closes the composer: `leave` once, not on each redraw; a plugLeave() already told them
        chat = (ROOT / "chat.js").read_text()
        js = chat[chat.index("let composerWas"):chat.index("// Unsent text and files stay")] + r"""
let current = "a", topic = "", replyTo = null, team = "t", view = "team", tab = "chat", left = 0, shut = false, state = "active";
const members = [{ name: "a", get state() { return state; } }], readOnly = m => m.state === "fired", teamOf = () => null, topicOf = () => shut ? { closed: "x" } : undefined, plugEmit = () => left++;
const out = [], draw = n => { for (let i = 0; i < n; i++) composerCheck(); out.push(left); };
draw(2);                       // open: nothing
shut = true; draw(3);          // a closed topic: once
shut = false; draw(1); shut = true; draw(2);  // reopened and closed again: once more
shut = false; draw(1); plugLeave(); shut = true; draw(2);  // a leave already fired by plugLeave: not twice
shut = false; draw(1); state = "fired"; draw(3);  // the member fired, composer gone: once
state = "active"; composerCheck(); plugLeave(); plugLeave(); plugLeave(); out.push(left);  // a topic switch with a reply, a team switch (swapDraft, setReply): one event
composerCheck(); view = "settings"; plugLeave(); composerCheck(); composerCheck(); plugLeave(); plugLeave(); out.push(left);  // the chat goes: once; polls and Settings tabs after it: none
view = "team"; composerCheck(); view = "settings"; composerCheck(); composerCheck(); out.push(left);  // the chat is drawn under another view and closes: once
console.log(JSON.stringify(out));
"""
        r = subprocess.run(["node", "-e", js], capture_output=True, text=True, timeout=20)
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(json.loads(r.stdout), [0, 1, 1, 2, 2, 3, 3, 4, 5, 6, 7])  # after each run of draws

    def test_page_sent_event_says_which_members_list_it_ended_after(self):
        # `sent` carries `at`: memSeq when the post ended, so a plugin tells a members list asked for before the post (chat().at) from a later one
        chat = (ROOT / "chat.js").read_text()
        i = chat.index("async function postSay("); fn = chat[i:chat.index("\n}\n", i) + 3]
        js = fn + r"""
let memSeq = 5, fail = false, events = [];
const plugFields = () => ({}), plugEmit = (n, o) => events.push([n, o.at, o.ok]), inRunQ = f => f();
const api = async () => { memSeq = 9; if (fail) throw new Error("no"); };  // a members list was asked for while the post was out
(async () => {
  await postSay("form", { name: "a", text: "x" }, "t");
  fail = true; memSeq = 5; await postSay("form", { name: "a", text: "x" }, "t").catch(() => {});
  console.log(JSON.stringify(events));
})();
"""
        r = subprocess.run(["node", "-e", js], capture_output=True, text=True, timeout=20)
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(json.loads(r.stdout), [["sent", 9, True], ["sent", 9, False]])

    def test_page_scripts_share_one_scope_without_clashes(self):
        # the page's scripts are classic ones in one global scope: a top-level name taken twice stops the second script in a browser
        # (each test above slices chat.js alone, so it can't see it); the five concatenated parse as one script only if no name clashes
        import shutil
        if not shutil.which("node"):
            self.skipTest("node not installed")
        r = subprocess.run(["node", "-e", "new (require('vm').Script)(require('fs').readFileSync(0, 'utf8'))"], input="\n".join((ROOT / f).read_text() for f in PAGE if f.endswith(".js")), capture_output=True, text=True)
        self.assertEqual(r.returncode, 0, r.stderr)

    def test_page_chat_moved_messages(self):
        # a message filed into another topic (by the member, or moved by the human): the mark where it is now, a stub where it was sent, the
        # Move menu, `fixed` on a Reply, the log read again when /api/members' moves changes, and the voice answer of a turn that went elsewhere
        import shutil
        if not shutil.which("node"):
            self.skipTest("node not installed")
        src = page_text()
        row = src[src.index("const menuRow"):].split("\n")[0]
        js = chat_log_js(src).replace("const api = async", "let api = async") + row + r"""
Object.assign($("tp-menu"), { matches: () => menuOpen, hidePopover() { menuOpen = false; } });
let menuOpen = false, picked = false, menu = [];
const getSelection = () => ({ isCollapsed: !picked, anchorNode: log.children[0] }), fillMenu = (b, items) => { menu = items; };
N.prototype.closest = function (sel) { for (let n = this; n; n = n.parent) if (n.cls.split(" ").includes(sel.slice(1))) return n; return null; };
N.prototype.getBoundingClientRect = function () { const t = boxes().indexOf(this) * 50 - log.scrollTop; return { top: t, bottom: t + 50 }; };
let RAW = [], MOVES = {}, hold = null, failWhole = false; const urls_ = [], posts = [];
const held = () => { let free; hold = new Promise(ok => free = ok); return free; };  // the next log request answers when this is called
const mem = () => members[0];
const serve = tid => RAW.flatMap(e0 => {  // the server's read_log for these lines
  const mv = MOVES[e0.turn], was = e0.topic || "", now = mv ? mv.topic : was, e = { ...e0 };
  if (mv) { delete e.topic; if (now) e.topic = now; if (e.incoming && now !== was) e.filed = { by: mv.by, from: was || null, to: now || null }; }
  if (tid && was === tid && now !== tid && e.incoming) { delete e.filed; e.moved = { to: now || null, by: mv.by }; return [e]; }
  return !tid || now === tid ? [e] : [];
});
api = async (url, body) => {
  if (url === "/api/move") { posts.push(body); MOVES[body.turn] = { topic: body.topic, by: "you" }; mem().moves++; return {}; }
  if (url === "/api/say") { posts.push(body); return body.text === "hi" ? {} : { turn: "T" + (body.text.match(/\d+$/) || [body.text.slice(-1)])[0] }; }
  if (!url.startsWith("/api/log/")) return {};
  urls_.push(url);
  if (failWhole && !url.includes("topic=")) throw new Error("down");
  const q = new URLSearchParams(url.split("?")[1]), all = serve(q.get("topic")), limit = +(q.get("limit") || 0), before = q.has("before") ? Math.min(+q.get("before"), all.length) : all.length, start = limit > 0 ? Math.max(0, before - limit) : +(q.get("after") || 0);
  const res = { entries: all.slice(start, before), next: all.length, start };  // the server's snapshot, which a held request keeps while the log goes on
  const gate = hold; hold = null;
  if (gate) await gate;
  return res;
};
const you = (n, text, t) => ({ ts: "t" + n, from: "you", kind: "msg", text, turn: "T" + n, incoming: true, topic: t });
const lead = (n, text, t, more = {}) => ({ ts: "t" + n + "b", from: "lead", kind: "msg", text, turn: "T" + n, topic: t, ...more });
const tool = (n, t) => ({ ts: "t" + n + "a", from: "lead", kind: "tool", text: "Bash ls", turn: "T" + n, topic: t });
members = [{ name: "lead", moves: 1, voice: true, topics: [{ id: "a", name: "Design" }, { id: "b", name: "Bugs" }, { id: "c", name: "Done", closed: "x" }] }];
const rows = () => boxes().map(b => b._stub ? "stub: " + b.textContent : b.cls.includes("tools") ? "tools" : b.cls.includes("older") ? "older" : b.querySelector(".who")?.textContent + ": " + b.kids.filter(k => typeof k !== "string" && !k.cls.match(/meta|acts|filed|thumbs/)).map(k => k.textContent).join(""));
const open = async id => { topic = id; log.kids = []; next = 0; oldest = 0; lastIn = null; pinned = true; unseen = false; logKey = id ? "t/lead/" + id : "t/lead"; movesSeen.clear(); heardSeq = -1; await loadLog(); };
const out = {};
(async () => {
  RAW = [you(1, "old q", "a"), lead(1, "old a", "a"), you(2, "fix the login", "a"), tool(2, "a"), lead(2, "on it", "a")];
  await open("a");
  const first = boxes();
  out.drawn = [rows(), first.map(b => !!b.querySelector?.(".mv-btn")), first.map(b => !!b.querySelector?.(".filed"))];  // Move: your sent messages only
  const scratch = h("div"); draw([{ ts: "x1", from: "you", kind: "msg", text: "no turn" }, { ts: "x2", from: "you", kind: "msg", text: "no incoming", turn: "Tx" }, { ts: "x3", from: "you", kind: "msg", text: "ok", turn: "Ty", incoming: true }], scratch, "lead", "t", []);
  out.moveBtn = scratch.children.map(b => !!b.querySelector(".mv-btn"));  // an older log has no turn to move by
  // old server: no moves number, so no reread however the log changed
  mem().moves = undefined; urls_.length = 0; MOVES.T2 = { topic: "b", by: "auto" }; await loadLog(); out.old = [rereadable(), urls_.splice(0)];
  // the member filed turn 2 into Bugs; the members list brings the new number
  mem().moves = 2; urls_.length = 0; movesSeen.set(logKey, 1);
  picked = true; await loadLog(); out.selected = [urls_.length, rows().length];  // a text selected in the log: not now
  picked = false; menuOpen = true; await loadLog(); out.menuOpen = [urls_.length, rows().length]; menuOpen = false;  // the Move menu open: not now
  await loadLog();
  const now = boxes();
  out.stub = [rows(), urls_[0], now[0] === first[0] && now[1] === first[1], unseen, !now[2].querySelector(".acts"), !now[2].querySelector(".reply-btn"), now[2].querySelector(".link")?.textContent];
  urls_.length = 0; await loadLog(); out.settled = [urls_.slice(), rows().length];  // read once, then quiet until it changes again
  // the same message in Bugs, and in All
  await open("b"); out.bugs = [rows(), boxes()[0].querySelector(".filed").textContent];
  MOVES.T1 = { topic: "", by: "you" }; mem().moves++; await open("");
  out.all = [boxes().map(b => b.querySelector?.(".filed")?.textContent || null), rows().length];
  // the Move menu of a message that is in Design now: No topic and the open topics, a closed one only where it is; ✓ where it is
  MOVES = {}; mem().moves = 5; await open("a");
  const mine = boxes()[2]._e; let n;
  boxes()[2].querySelector(".mv-btn").props.onclick({ currentTarget: boxes()[2] });
  out.menu = menu.map(r => r.textContent);
  await menu[3].props.onclick(); await menu[2].props.onclick(); await menu[1].props.onclick();  // Bugs, then Design (already: nothing), then No topic
  out.moves = posts.splice(0);
  // a Reply is `fixed`, a message from the composer not
  draftKey = "t/lead/a"; pending = []; $("msg").value = "plain"; await sendMessage();
  replyTo = { who: "Lead", text: "on it", topic: "a" }; $("msg").value = "reply"; await sendMessage();
  out.say = posts.splice(0).map(p => [p.text.split("\n").at(-1), p.topic, p.fixed ?? null]);
  await new Promise(r => setTimeout(r, 20));  // what sendMessage left running
  // a Reply with only a file is fixed too
  posts.length = 0; draftKey = "t/lead/a"; pending = []; replyTo = { who: "Lead", text: "on it", topic: "a" }; $("msg").value = ""; pending = [{ name: "f.txt", size: 1 }]; b64 = async () => "";
  await sendMessage(); out.fileReply = posts.splice(0).map(p => [p.text, p.fixed ?? null]);
  // a reader scrolled up stays on the message they were reading while what is above it is redrawn
  await new Promise(r => setTimeout(r, 20));
  RAW = [you(1, "old q", "a"), lead(1, "old a", "a"), you(2, "fix the login", "a"), tool(2, "a"), lead(2, "on it", "a")]; MOVES = {};
  await open("a"); pinned = false; log.scrollTop = 100; MOVES.T1 = { topic: "b", by: "auto" }; mem().moves++; await loadLog();
  out.scroll = [log.scrollTop, pinned, unseen, rows()];
  // a reread whose answer comes after Show older loaded the lines above it: dropped, the older lines and the lack of a button stay
  RAW = Array.from({ length: 115 }, (_, i) => [you(100 + i, "q" + i, "a"), lead(100 + i, "a" + i, "a")]).flat(); MOVES = {}; mem().moves = 1;  // 230 lines
  await open("a"); const drawn0 = rows().length, firstRow = rows()[0];
  MOVES.T214 = { topic: "b", by: "auto" }; mem().moves++;
  let free = held(); const reread = loadLog(); await older(); const paged = rows().length; free(); await reread;
  out.late = [firstRow, drawn0, paged, rows().length, rows()[0], urls_.at(-1)];
  await loadLog(); out.late.push(rows().length, rows().at(-1));  // the next poll reads it again, from the first line now
  // the other way round: Show older's request is out, a turn in the lines it brings is moved and the reread done, then it answers: its
  // lines are older than the moves the page has now, so they are asked for again, and the click is not lost
  RAW = Array.from({ length: 115 }, (_, i) => [you(100 + i, "q" + i, "a"), lead(100 + i, "a" + i, "a")]).flat(); MOVES = {}; mem().moves = 1;
  await open("a"); urls_.length = 0; free = held(); const click = older();
  MOVES.T100 = { topic: "b", by: "auto" }; mem().moves++; await loadLog(); free(); await click;
  out.back = [rows().slice(0, 2), rows().length, rows().includes("lead: a0"), urls_.filter(u => u.includes("before=")).length, !log.querySelector(":scope > .older")];
  // a selection or the Move menu begun while a reread is out: its answer is dropped, the next poll draws it
  for (const hold_ of ["pick", "menu"]) {
    RAW = [you(1, "q1", "a"), lead(1, "a1", "a"), you(2, "q2", "a"), lead(2, "a2", "a")]; MOVES = {}; mem().moves = 1; await open("a");
    MOVES.T2 = { topic: "b", by: "auto" }; mem().moves++;
    free = held(); const re = loadLog(); picked = hold_ === "pick"; menuOpen = hold_ === "menu"; free(); await re;
    out["held_" + hold_] = [rows()]; picked = menuOpen = false; await loadLog(); out["held_" + hold_].push(rows());
  }
  // a reread blocked by a selection: an ordinary poll doesn't mark the answer moved into this topic as read before it is drawn
  RAW = [you(1, "q1", "a"), lead(1, "a1", "a"), you(2, "q2", "b"), lead(2, "a2", "b")]; MOVES = {}; mem().moves = 1; members[0].topics[0].answers = []; delete seen["t/lead/a"]; await open("a");
  MOVES.T2 = { topic: "a", by: "you" }; mem().moves++; members[0].topics[0].answers = ["t2b"];
  next = 99;  // the server's line numbers: this turn's lines are older than the last one read, so the tail has nothing of them
  picked = true; await loadLog(); out.unread = [seen["t/lead/a"] ?? null, rows().length]; picked = false; await loadLog(); out.unread.push(seen["t/lead/a"], rows().length);
  // a stub clicked, another chat opened while the topic loads: the jump is the first chat's, so it stops
  RAW = [you(1, "q1", "a"), lead(1, "a1", "a"), you(2, "q2", "a"), lead(2, "a2", "a")]; MOVES = { T2: { topic: "b", by: "auto" } }; mem().moves = 7; await open("a");
  const stub = boxes().find(b => b._stub)._stub; urls_.length = 0; free = held(); const jump = showMoved(stub);
  current = "other"; topic = "z"; openSeq++; next = 1; free(); await jump; log.kids = [];
  out.jump = [topic, urls_.filter(u => u.includes("before=")).length]; current = "lead";
  console.log(JSON.stringify(out));
})();
"""
        r = subprocess.run(["node", "-e", js], capture_output=True, text=True, timeout=60)
        self.assertEqual(r.returncode, 0, r.stderr)
        out = json.loads(r.stdout)
        # Move on the human's own sent messages only; no mark on a message that was not moved
        self.assertEqual(out["drawn"][1:], [[True, False, True, False, False], [False] * 5])
        self.assertEqual(out["moveBtn"], [False, False, True])
        # an older server (no moves number) never reads again; a selection or the open Move menu defers it (an ordinary poll only)
        self.assertEqual(out["old"], [False, ["/api/log/lead?after=5&topic=a"]])
        self.assertEqual((out["selected"], out["menuOpen"]), ([1, 5], [2, 5]))
        # then the log is read from its first line, the lines before the move stay the same nodes, the moved turn is one stub (no acts, no
        # Reply) that names the topic it went to, with nothing counted unread, and the next poll goes back to after=
        self.assertEqual(out["stub"], [["you: ", "lead: ↳ you: old q", "stub: fix the login ↪ moved to Bugs"], "/api/log/lead?after=3&topic=a", True, False, True, True, "Bugs"])
        self.assertEqual(out["settled"], [["/api/log/lead?after=3&topic=a"], 3])
        # the mark: in the topic it went to, and in All where it names both
        self.assertEqual(out["bugs"], [["you: ", "tools", "lead: ↳ you: fix the login"], "Filed here automatically · from Design"])
        self.assertEqual([x for x in out["all"][0] if x], ["Moved to No topic by you · from Design", "Filed in Bugs automatically · from Design"])
        # the Move menu: No topic and the open topics (the closed one hidden), a check where it is; a move to where it is posts nothing
        self.assertEqual(out["menu"], ["Move to", "No topic", "✓Design", "Bugs"])
        self.assertEqual(out["moves"], [{"name": "lead", "turn": "T2", "topic": "b"}, {"name": "lead", "turn": "T2", "topic": ""}])
        # only a Reply is `fixed`
        self.assertEqual(out["say"], [["plain", "a", None], ["reply", "a", True]])
        self.assertEqual(out["fileReply"], [["", True]])  # a Reply with a file only is fixed too
        # the answer of a request that the page has moved on from is dropped, the next poll tries again: Show older loaded lines above it
        # (they stay, with no button), a selection or the Move menu begun meanwhile, another chat opened under a stub's jump
        self.assertEqual(out["late"], ["older", 201, 230, 230, "you: ", "/api/log/lead?limit=200&before=30&topic=a", 229, "stub: q114 ↪ moved to Bugs"])
        self.assertEqual(out["back"], [["stub: q0 ↪ moved to Bugs", "you: "], 229, False, 2, True])
        keep, drawn = ["you: ", "lead: ↳ you: q1", "you: ", "lead: ↳ you: q2"], ["you: ", "lead: ↳ you: q1", "stub: q2 ↪ moved to Bugs"]
        self.assertEqual((out["held_pick"], out["held_menu"]), ([keep, drawn], [keep, drawn]))
        self.assertEqual(out["unread"], [None, 2, "t2b#01", 4])  # not marked read before the moved-in answer is drawn
        self.assertEqual(out["jump"], ["z", 0])
        # the reader's place: the message at the top stays there (here one line higher, as the answer above it went)
        self.assertEqual(out["scroll"][:3], [50, False, False])

    def test_page_chat_topics_closed_reply(self):
        # a closed topic takes nothing: on its tab, and for a reply from All to one of its messages
        import shutil
        if not shutil.which("node"):
            self.skipTest("node not installed")
        src = page_text()
        js = r"""
let team = "t", current = "lead", topic = "", replyTo = null;
const members = [{ name: "lead", topics: [{ id: "a", name: "Design", closed: "1" }, { id: "b", name: "Bugs", closed: null }] }];
const node = () => ({ hidden: null, cls: {}, firstElementChild: {}, classList: { toggle(c, on) { this.o[c] = on; } } }), els = {};
const $ = id => els[id] ||= (n => (n.classList.o = n.cls, n))(node());
const topicOf = id => members[0].topics.find(x => x.id === id), readOnly = () => false, teamOf = () => null, pinWhen = s => s;
const plugEmit = () => {}, plugLeave = () => {}, composerCheck = () => {};
""" + src[src.index("// A closed topic takes nothing"):src.index("// The tabs under the chat's head")] + r"""
const out = [], see = () => { drawShut(); out.push([els.say.cls.shut, els.say.cls.byreply, els["tp-cancel"].hidden, els["tp-shut"].firstElementChild.textContent]); };
see(); replyTo = { topic: "a" }; see(); replyTo = { topic: "b" }; see(); replyTo = null; topic = "a"; see();
console.log(JSON.stringify(out));
"""
        out = json.loads(subprocess.run(["node", "-e", js], capture_output=True, text=True, check=True).stdout)
        self.assertEqual(out, [[False, False, True, ""], [True, True, False, "\u201cDesign\u201d is closed; reopen it to send this reply."],
                               [False, False, True, ""], [True, False, True, "Closed 1. Its messages stay in All; reopen it to write here."]])

    def test_page_images_open_in_a_viewer_dialog(self):
        # checked in headless Chrome: tall, wide, tiny and broken images, Esc, click outside, Close, focus return,
        # chat scroll and `pinned` untouched; real WKWebView not checked
        page = page_text()
        view = page[page.index("function viewImage(e)"):page.index('let view = "dash"')]
        self.assertIn("lightbox.showModal()", view)
        self.assertIn("e.preventDefault()", view)
        self.assertIn("e.metaKey || e.ctrlKey || e.shiftKey", view)  # modified clicks keep the link's own behaviour
        self.assertNotIn("innerHTML", view)
        self.assertIn('ev.target.className === "stage"', view)  # a click beside the image closes, one on the bar doesn\'t
        self.assertEqual(page.count("onclick: viewImage"), 2)  # chat thumbnail, Artifacts preview
        self.assertIn("onclick: img ? viewImage : null", page)  # Artifacts' Open button, images only

    def test_page_image_viewer_flips_through_the_images_of_one_message(self):
        # app.js's viewer under node with a tiny fake DOM; the look (buttons that stay put, readable over white) is checked in headless Chrome
        import shutil
        if not shutil.which("node"):
            self.skipTest("node not installed")
        app = (ROOT / "app.js").read_text()
        js = r"""
class N {
  constructor(tag) { this.tag = tag; this.kids = []; this.parentElement = null; this.className = ""; this.attrs = {}; this.focused = 0; }
  get children() { return this.kids.filter(k => typeof k !== "string"); }
  get firstChild() { return this.kids[0]; }
  get textContent() { return this.kids.map(k => typeof k === "string" ? k : k.textContent).join(""); }
  set textContent(v) { this.kids = [v]; }
  setAttribute(k, v) { this.attrs[k] = String(v); if (k === "href") { this.href = "http://x" + v; const u = new URL(this.href); this.pathname = u.pathname; } }
  contains(n) { for (; n; n = n.parentElement) if (n === this) return true; return false; }
  lose() { if (focused && this.contains(focused)) focused = null; }  // a node taken out of the page, or moved, loses the focus
  append(...ns) { for (const n of ns) { if (typeof n !== "string") { n.lose(); n.parentElement?.kids.splice(n.parentElement.kids.indexOf(n), 1); n.parentElement = this; } this.kids.push(n); } }
  replaceChildren(...ns) { for (const k of this.kids) if (typeof k !== "string") { k.lose(); k.parentElement = null; } this.kids = []; this.append(...ns); }
  replaceWith(n) { const p = this.parentElement; if (!p) return; this.lose(); p.kids.splice(p.kids.indexOf(this), 1, n); n.parentElement = p; this.parentElement = null; }
  get isConnected() { let n = this; while (n.parentElement) n = n.parentElement; return n === document.body; }
  get id() { return this.attrs.id || ""; }
  matches(s) {  // a class, an id, an li inside #queue, optionally with :not(.class)
    const m = /^(.*?)(?::not\((\.[\w-]+)\))?$/.exec(s), has = c => this.className.split(" ").includes(c.slice(1));
    if (m[2] && has(m[2])) return false;
    return m[1] === "#queue li" ? this.tag === "li" && !!this.closest("#queue") : m[1][0] === "#" ? this.id === m[1].slice(1) : has(m[1]);
  }
  closest(sel) { for (let n = this; n; n = n.parentElement) if (sel.split(", ").some(s => n.matches(s))) return n; return null; }
  getClientRects() { for (let n = this; n; n = n.parentElement) if (n.hidden) return []; return [1]; }  // display: none somewhere above
  querySelectorAll(sel) {  // the image links, every link ("a"), or the boxes (a list of selectors)
    const out = [], ok = k => sel === "a" ? k.tag === "a" : sel.includes("a:has") ? k.tag === "a" && k.children.some(c => c.tag === "img") : sel.split(", ").some(x => k.matches(x));
    const walk = n => n.children.forEach(k => { if (ok(k)) out.push(k); walk(k); }); walk(this); return out;
  }
  focus() { focused = this; }
  getBoundingClientRect() { return this.rect || { top: 0, bottom: 10 }; }
  scrollIntoView() { scrolled.push(this); }
  showModal() { this.open = true; } close() { this.open = false; this.onclose?.(); }
}
let focused = null; const scrolled = [];
const document = { body: new N("body"), createElement: tag => new N(tag), querySelectorAll: sel => document.body.querySelectorAll(sel) };
const msgBox = new N("textarea"), sortBtn = new N("button"), $ = id => id === "msg" ? msgBox : sortBtn; document.body.append(msgBox, sortBtn);
const active = () => focused && focused.isConnected ? focused : document.body;  // a node that leaves the page loses the focus, as in a browser
const drop = n => { n.parentElement.kids.splice(n.parentElement.kids.indexOf(n), 1); n.parentElement = null; };
const getComputedStyle = () => ({ overflowY: "visible" }), innerHeight = 100;
""" + app[app.index("function h("):app.index("// Image viewer")] + app[app.index("// Image viewer"):app.index('let view = "dash"')] + r"""
const link = (path, cls) => { const a = h("a", { href: "/api/file?path=" + path, class: cls || "", onclick: viewImage }, h("img")); return a; };
const click = a => a.onclick({ currentTarget: a, button: 0, preventDefault() {} });
const box = (cls, ...kids) => { const b = h("div", { class: cls }, ...kids); document.body.append(b); return b; };
const bar = () => lightbox.children[0], stage = () => lightbox.children[1];
const state = () => { const k = n => stage().children.find(c => c.className.includes(n)); return [bar().textContent, stage().children[0].tag + ":" + (stage().children[0].alt || stage().children[0].textContent), k("prev")?.attrs["aria-disabled"], k("next")?.attrs["aria-disabled"]]; };
const key = k => { const r = [false, false]; lightbox.onkeydown({ key: k, preventDefault() { r[0] = true; }, stopPropagation() { r[1] = true; } }); return r; };
const out = {};
// three images of one message in the order shown, then a report card's two shots under the same entry
const a1 = link("/t/a.png"), a2 = link("/t/b.png"), a3 = link("/t/c.png"), s1 = link("/t/d.png"), s2 = link("/t/e.png");
const msg = box("entry msg", h("div", { class: "thumbs" }, a1, a2, a3), h("div", { class: "rc-shots" }, s1, s2));
click(a2); out.open = state(); out.count = bar().children.map(c => c.className || c.attrs["aria-label"]);
out.keys = [key("ArrowRight")[0], state(), key("ArrowRight")[0], state(), key("ArrowRight")[0], state()];  // 3rd of 5: right to the end, no wrap
out.end = [key("ArrowRight")[0], state()];
const next = stage().children.find(c => c.className.includes("next")), prev = stage().children.find(c => c.className.includes("prev"));
key("ArrowLeft"); next.focus(); next.onclick(); out.focus = [active() === next, state()[3]];  // a clicked button that becomes the dead end keeps the focus ...
prev.focus(); prev.onclick(); out.focus.push(active() === prev, key("ArrowLeft")[0]);  // ... and the arrow keys go on working
prev.onclick(); prev.onclick(); prev.onclick(); prev.onclick(); out.back = state();
out.keysBack = [key("ArrowLeft")[0], state()[1]]; out.startEdge = state()[2];
lightbox.onclick({ target: lightbox }); out.closed = [lightbox.open, active() === a1];
// an image that fails to load shows the text and flips on; a late failure of an earlier one changes nothing
click(a1); const first = stage().children[0]; key("ArrowRight"); first.onerror(); out.late = state();
const cur = stage().children[0]; cur.onerror(); out.broken = state(); key("ArrowRight"); out.afterBroken = state()[1]; lightbox.close();
// a queued message: the text and the thumbs are siblings inside the li, and its three images flip too
const q1 = link("/t/q1.png"), q2 = link("/t/q2.png"), q3 = link("/t/q3.png"), other = link("/t/o.png");
const queue = box(""); queue.setAttribute("id", "queue");
const li = h("li", null, h("div", { class: "qt" }, "words"), h("div", { class: "thumbs" }, q1, q2, q3)), li2 = h("li", null, h("div", { class: "thumbs" }, other));
queue.append(li, li2);
click(q2); out.queue = [state()[0], key("ArrowRight")[0], state()[0]]; lightbox.close();
click(other); out.queue2 = [bar().children.length, stage().children.length]; lightbox.close();  // the next queued message is not in the set
// a report card whose screenshot the body names again: shown once; opened from the second copy it starts at its URL, and closing returns to that copy
const c1 = link("/t/c1.png"), c2 = link("/t/c2.png"), dup = link("/t/c1.png");
const rc = h("div", { class: "rc" }, c1, c2), original = h("div", { class: "original" }, "as written");
const card = box("entry", rc, h("div", { class: "body" }, dup), original); original.hidden = true;
click(dup); out.dup = [state()[0]]; lightbox.close(); out.dup.push(active() === dup);
click(c1); key("ArrowRight"); key("ArrowLeft"); lightbox.close(); out.dup.push(active() === c1);  // flipped back to the same URL: the clicked link
click(c2); key("ArrowLeft"); lightbox.close(); out.dup.push(active() === c1);  // moved on: the link of the image shown
// switched to Original: the card is hidden and only the visible copy counts
rc.hidden = true; original.hidden = false; click(dup); out.orig = [bar().children.length, stage().children.length]; lightbox.close();
// a lone image has no buttons, counter or arrow flipping (the keys are still kept from the page behind)
const own = link("/t/own.png"); box("entry", own);
click(own); out.own = [bar().children.length, stage().children.length, key("ArrowRight"), state()[0]]; lightbox.close();
const lone = link("/t/lone.png"); box("", lone); click(lone); out.lone = [bar().children.length, stage().children.length]; lightbox.close();
// the log redrawn while the viewer is open: the same URL in the message if it is still there, else the message box
const old = link("/t/r.png"), r2 = link("/t/r2.png"), fresh = link("/t/r.png");
const redrawn = box("entry", old, r2); click(old); old.parentElement.kids.splice(0, 1, fresh); fresh.parentElement = redrawn; old.parentElement = null; lightbox.close();
out.redraw = [active() === fresh];
const swap = (n, m) => { n.replaceWith(m); };
const gone = link("/t/g.png"), g2 = link("/t/g2.png"), goneBox = box("entry", gone, g2); click(gone); drop(goneBox); lightbox.close(); out.redraw.push(active() === msgBox);
// the whole message replaced by a redraw: the same URL in the new copy of the same message (told by its key), not in another message showing it too
const mk = (key, ...paths) => { const links = paths.map(p => link(p)), b = h("div", { class: "entry" }, ...links); b._key = key; return [b, links]; };
const [m1, [m1a, m1b]] = mk("k1", "/t/m1.png", "/t/m2.png"), [m2] = mk("k2", "/t/m2.png");
document.body.append(m1, m2); click(m1a); key("ArrowRight");  // the second image, which another message has too
const [m1n, [, m1nb]] = mk("k1", "/t/m1.png", "/t/m2.png"); swap(m1, m1n); lightbox.close(); out.entry = [active() === m1nb, active().parentElement === m1n];
// a queued message replaced: told by its text from another queued one with the same image
const ql = (words, ...paths) => h("li", null, h("div", { class: "qt" }, words), h("div", { class: "thumbs" }, ...paths.map(p => link(p))));
const qu = box(""); qu.setAttribute("id", "queue"); const qa = ql("first", "/t/n1.png", "/t/n2.png"), qb = ql("second", "/t/n2.png"); qu.append(qb, qa);
click(qa.querySelectorAll("a:has(> img)")[1]); const qa2 = ql("first", "/t/n1.png", "/t/n2.png"); swap(qa, qa2); lightbox.close(); out.queued = [active() === qa2.querySelectorAll("a:has(> img)")[1]];
// the message is gone: the one shown link to that file (a queued message that was sent is a log entry now), else, when two show it, the message box
const [sent] = mk("k3", "/t/sent.png"); swap(qa2, sent); click(sent.children[0]);
const [now] = mk("k4", "/t/sent.png"); swap(sent, now); lightbox.close(); out.sent = [active() === now.children[0]];
const [twin] = mk("k5", "/t/sent.png"); document.body.append(twin); click(now.children[0]); swap(now, mk("k6", "/t/sent.png")[0]); lightbox.close(); out.twins = [active() === msgBox];
// the Artifacts preview: the panel stays, its children are replaced; Open (or the picture) is found again in it; with the file gone the sort button, as the message box is hidden there
const fprev = box(""); fprev.setAttribute("id", "f-prev");
const open = () => h("a", { class: "btn", href: "/api/file?path=/t/art.png", onclick: viewImage }, "Open"), doc = () => h("div", { class: "entry doc" }, link("/t/art.png"));
const o1 = open(); fprev.append(o1, doc()); click(o1); const o2 = open(); fprev.replaceChildren(o2, doc()); lightbox.close(); out.art = [active() === o2];
msgBox.hidden = true; const o3 = open(); fprev.replaceChildren(o3, doc()); click(o3); fprev.replaceChildren(); lightbox.close(); out.artGone = [active() === sortBtn]; msgBox.hidden = false;
// focus goes back to the thumbnail shown last; scrolled into view only when it is out of sight
click(a1); key("ArrowRight"); key("ArrowRight"); a3.rect = { top: 500, bottom: 560 }; lightbox.close(); out.back_ = [active() === a3, scrolled.length];
a2.rect = { top: 10, bottom: 50 }; click(a1); key("ArrowRight"); lightbox.close(); out.visible = [active() === a2, scrolled.length];
console.log(JSON.stringify(out));
"""
        out = json.loads(subprocess.run(["node", "-e", js], capture_output=True, text=True, check=True).stdout)
        S = lambda name, n, what="img:", prev="false", nxt="false": [f"{name}{n} / 5\u00d7", what, prev, nxt]  # the bar's text: name, count, the close button
        self.assertEqual(out["open"], S("b.png", 2))
        self.assertEqual(out["count"], [None, "of", "Close"])
        self.assertEqual(out["keys"], [True, S("c.png", 3), True, S("d.png", 4), True, S("e.png", 5, nxt="true")])  # the report card's shots follow the thumbnails
        self.assertEqual(out["end"], [True, S("e.png", 5, nxt="true")])  # no wrap-around
        self.assertEqual(out["focus"], [True, "true", True, True])  # the focus stays on the buttons clicked, even the one that became the dead end
        self.assertEqual((out["back"], out["keysBack"], out["startEdge"]), (S("a.png", 1, prev="true"), [True, "img:"], "true"))
        self.assertEqual(out["closed"], [False, True])  # the focus is back on the thumbnail shown last
        self.assertEqual(out["late"], S("b.png", 2))  # an earlier image failing late changes nothing
        self.assertEqual((out["broken"], out["afterBroken"]), (S("b.png", 2, "p:Could not load b.png."), "img:"))  # flipped past
        self.assertEqual(out["queue"], ["q2.png2 / 3\u00d7", True, "q3.png3 / 3\u00d7"])  # a queued message's images flip, though the text sits beside them
        self.assertEqual(out["queue2"], [2, 1])  # another queued message is not in the set
        self.assertEqual(out["dup"], ["c1.png1 / 2\u00d7", True, True, True])  # one per URL; closing goes back to the link clicked unless the viewer moved on
        self.assertEqual(out["orig"], [2, 1])  # the hidden card's pictures are not in the set
        self.assertEqual(out["own"], [2, 1, [True, True], "own.png\u00d7"])  # one image: no counter or buttons, no flipping, the key doesn't reach the page
        self.assertEqual(out["lone"], [2, 1])
        self.assertEqual(out["entry"], [True, True])  # a replaced message: its copy of the same image, not the other message's
        self.assertEqual(out["queued"], [True])  # likewise a replaced queued message
        self.assertEqual((out["sent"], out["twins"]), ([True], [True]))  # the one link to the file after the message is gone; two of them: the message box
        self.assertEqual((out["art"], out["artGone"]), ([True], [True]))  # Artifacts: Open again in the redrawn panel; with the file gone, a shown element
        self.assertEqual(out["redraw"], [True, True])  # after a redraw: the same URL in the message, else the message box
        self.assertEqual((out["back_"], out["visible"]), ([True, 1], [True, 1]))  # scrolled into view only when out of sight

    def test_page_at_mentions_reuse_the_command_list(self):
        # checked in headless Chrome: @ at the start or after whitespace lists members (not me@example.com), a pick replaces
        # only the typed @part, keeps the text after the cursor and adds no second space; the / list works as before
        page = page_text()
        match = page[page.index("function cmdMatches()"):page.index("function showCmds()")]
        self.assertIn(r"/(^|\s)@(\S*)$/.exec(v.slice(0, m.selectionStart))", match)
        self.assertIn("members.filter", match)
        pick = page[page.index("function pickCmd("):page.index("// The textarea is two rows")]
        self.assertIn("m.value.slice(0, c.start) + text + rest", pick)
        self.assertIn("setSelectionRange", pick)
        self.assertIn(r"/^\s/.test(rest)", pick)

    def test_page_chat_entries_have_no_timestamp_tooltip(self):
        self.assertNotIn("title: e.ts", page_text())

    def test_page_time_label_adds_the_date_for_earlier_days(self):
        page = page_text()
        fn = page[page.index("const time = (ts, clock)"):page.index("const progress")]
        self.assertIn("d.toDateString() === now.toDateString()", fn)
        self.assertIn("d.getFullYear() === now.getFullYear()", fn)
        self.assertIn("(new Date(start.getTime() + hh * 36e5), true)", page)  # dashboard hour ticks stay clock-only

    def test_queue_endpoint(self):
        q = self.home / "queue"
        with socket.socket() as s:
            s.bind(("127.0.0.1", 0))
            port = s.getsockname()[1]
        server = subprocess.Popen([sys.executable, str(COTEAM), "ui", "--port", str(port)], env=self.env, stdout=subprocess.PIPE, text=True)
        self.addCleanup(server.kill)
        server.stdout.readline()

        def get(url):
            try:
                with urllib.request.urlopen(f"http://127.0.0.1:{port}{as_main(url)[0]}") as r:
                    return r.status, json.loads(r.read())
            except urllib.error.HTTPError as e:
                return e.code, json.loads(e.read())

        q.mkdir(exist_ok=True)  # seeded after startup: its resume would start a drainer that pops while we read
        (q / "lead.jsonl").write_text(
            json.dumps({"ts": "2020-01-01T00:00:00+00:00", "from": "you", "kind": "msg", "text": "<b>one</b>\nline"}) + "\n"
            + "{not json\n" + json.dumps({"from": "bob", "kind": "msg", "text": "two"}) + "\n")
        before = (q / "lead.jsonl").read_text()
        status, items = get("/api/queue/lead?team=main")
        self.assertEqual(status, 200)
        self.assertEqual([(i["from"], i["text"]) for i in items], [("you", "<b>one</b>\nline"), ("bob", "two")])  # in order, bad line skipped
        self.assertEqual(items[0]["ts"], "2020-01-01T00:00:00+00:00")
        self.assertEqual((q / "lead.jsonl").read_text(), before)  # reading changes nothing
        (q / "lead.jsonl").write_text("")
        self.assertEqual(get("/api/queue/lead?team=main"), (200, []))
        self.assertEqual(get("/api/queue/nobody?team=main")[0], 400)

    def test_queue_drop(self):
        mod = load_coteam("coteam_mod_drop")
        mod.core.ROOT, mod.core.HOME = self.root, self.home
        mod.use_team("main")
        q = self.home / "queue" / "lead.jsonl"
        q.parent.mkdir(exist_ok=True)
        rows = [{"ts": f"t{i}", "from": f, "kind": "msg", "text": x} for i, (f, x) in enumerate([("you", "same"), ("bob", "other"), ("you", "same"), ("you", "last")])]
        q.write_text("".join(json.dumps(r) + "\n" for r in rows))
        left = lambda: [json.loads(l)["ts"] for l in q.read_text().splitlines()]  # noqa: E731
        mod.drop("lead", "", "t2", "you", "same")  # same text, other ts: only that one goes
        self.assertEqual(left(), ["t0", "t1", "t3"])
        with self.assertRaises(mod.Err):
            mod.drop("lead", "", "t2", "you", "same")
        with self.assertRaises(mod.Err):
            mod.drop("lead", "", "t1", "you", "other")  # wrong sender
        self.assertEqual(mod.pop("lead")["ts"], "t0")  # interleaved with pop: nothing lost or doubled
        mod.drop("lead", "", "t3", "you", "last")
        self.assertEqual(left(), ["t1"])
        self.assertEqual(mod.pop("lead")["ts"], "t1")
        last = json.loads((self.home / "logs" / "lead.jsonl").read_text().splitlines()[-1])
        self.assertEqual((last["from"], last["text"]), ("coteam", "removed from queue (you): last"))
        q.write_text(json.dumps({"from": "you", "kind": "msg", "text": "no ts"}) + "\n")  # old lines have no ts
        mod.drop("lead", "", "", "you", "no ts")
        self.assertEqual(q.read_text(), "")

    def test_queue_drop_notice_shows_file_names(self):
        import base64
        mod = load_coteam("coteam_qnames")
        mod.core.ROOT, mod.core.HOME = self.root, self.home
        mod.use_team("main")
        files = [{"name": n, "data": base64.b64encode(b"x").decode()} for n in ("dash-board.png", "log.txt")]
        typed = "see\n\nAttached files:\n- /tmp/notes.txt"  # not an upload: left as typed
        stamped = "x\n\nAttached files:\n- /tmp/20261210-120000-abcdef-notes.txt"  # stamped, but not under uploads/
        odd = "hi\n\nAttached files:\n- /t/uploads/lead\u2028x/20261210-120000-abcdef-a.txt"  # U+2028 is no line break here
        for text, want in ((mod.attach("lead", "look at this", files), "look at this [dash-board.png, log.txt]"),
                           (stamped, " ".join(stamped.split())), (odd, "hi [a.txt]"),
                           (mod.attach("lead", "", files[:1]), "[dash-board.png]"),
                           (mod.attach("lead", "y" * 300, files[1:]), "y" * 200 + "… [log.txt]"),
                           (typed, " ".join(typed.split())), ("z" * 300, "z" * 200 + "…"), ("z" * 200, "z" * 200),
                           ("fix:\n\n```py\n\tx = 1\n```\u2028| a |", "fix: ```py x = 1 ``` | a |"),
                           ("row one\n" * 40, ("row one " * 25) + "…"),
                           ("hi\n\nAttached files:\n- /t/uploads/lead/20261210-120000-abcdef-a\rb\u2028c.txt", "hi [a b c.txt]")):
            with unittest.mock.patch.object(mod.messages, "kick"):
                mod.send("lead", text, "you")
            e = mod.queue_list("lead")[0]
            mod.drop("lead", e["id"], e["ts"], e["from"], e["text"])
            last = json.loads((self.home / "logs" / "lead.jsonl").read_text().splitlines()[-1])
            self.assertEqual(last["text"], "removed from queue (you): " + want)

    def test_queue_drop_by_id_and_fired(self):
        mod = load_coteam("coteam_mod_drop2")
        mod.core.ROOT, mod.core.HOME = self.root, self.home
        mod.use_team("main")
        self.coteam("hire", "rita", "--role", "x")
        q = self.home / "queue" / "rita.jsonl"
        with unittest.mock.patch.object(mod.messages, "kick"):
            mod.send("rita", "same", frm="you")
            mod.send("rita", "same", frm="you")
        first, second = [i["id"] for i in mod.queue_list("rita")]
        self.assertNotEqual(first, second)
        mod.pop("rita")  # the first starts; its Remove button is stale
        with self.assertRaises(mod.Err):
            mod.drop("rita", first, "", "you", "same")
        self.assertEqual([i["id"] for i in mod.queue_list("rita")], [second])
        mod.drop("rita", second, "", "bob", "wrong text")  # the id decides; the notice names what was really removed
        self.assertEqual(json.loads((self.home / "logs" / "rita.jsonl").read_text().splitlines()[-1])["text"], "removed from queue (you): same")
        with unittest.mock.patch.object(mod.messages, "kick"):
            mod.send("rita", "same", frm="you")
        second = mod.queue_list("rita")[0]["id"]
        self.coteam("fire", "rita")
        with self.assertRaises(mod.Err):  # a drop after fire must not recreate the queue
            mod.drop("rita", second, "", "you", "same")
        self.assertFalse(q.exists())

    def test_fire_cleanup_spares_a_quick_rehire(self):
        from contextlib import contextmanager
        mod = load_coteam("coteam_mod_refire")
        mod.core.ROOT, mod.core.HOME = self.root, self.home
        mod.use_team("main")
        self.coteam("hire", "rita", "--role", "x")
        rmod = sys.modules["coteam_lib.roster"]
        real, procs, late = rmod.locked, [], []
        say = [sys.executable, str(COTEAM), "say", "rita"]
        @contextmanager
        def racing(name, block=True):
            if name == "rita.queue" and not procs:  # before fire's queue cleanup, another process rehires and sends
                cmd = f"{sys.executable} {COTEAM} hire rita --role y && CODEX_SANDBOX=1 {' '.join(say)} first-task"
                procs.append(subprocess.Popen(cmd, shell=True, env=self.env, stdout=subprocess.DEVNULL))
                try:
                    procs[0].wait(2)
                except subprocess.TimeoutExpired:
                    pass  # waits for the roster lock: fire's cleanup goes first
            with real(name, block) as got:
                yield got
            if name == "rita.queue" and not late:  # right after the queue is cleared, a send must already see rita fired
                late.append(subprocess.run([*say, "late"], env={**self.env, "CODEX_SANDBOX": "1"}, capture_output=True, text=True))
        with unittest.mock.patch.object(rmod, "locked", racing):
            mod.fire("rita")
        self.assertIn("no active member named rita", late[0].stderr)
        self.assertEqual(procs[0].wait(10), 0)
        self.assertEqual(mod.roster()["rita"]["state"], "active")
        self.assertEqual([i["text"] for i in mod.queue_list("rita")], ["first-task"])
        # a send whose first check passed before a fire: it re-checks under the queue lock, so no queue comes back for a later rehire
        mod.fire("rita")
        calls = iter([{"state": "active"}])
        with unittest.mock.patch.object(mod.messages, "member", lambda n: next(calls, None) or mod.member(n)), \
                unittest.mock.patch.object(mod.messages, "kick"):
            with self.assertRaises(mod.Err):
                mod.send("rita", "late", frm="you")
        self.assertFalse((self.home / "queue" / "rita.jsonl").exists())

    def test_fire_git_timeout_keeps_the_worktree(self):
        mod = load_coteam("coteam_mod_gitto")
        mod.core.ROOT, mod.core.HOME = self.root, self.home
        mod.use_team("main")
        self.coteam("hire", "rita", "--role", "x", "--repo", str(self.repo))
        bin_ = self.tmp / "bin"
        bin_.mkdir()
        (bin_ / "git").write_text("#!/bin/sh\nexec sleep 5\n")  # a git stuck in a hook or on a lock
        (bin_ / "git").chmod(0o755)
        rmod, t = sys.modules["coteam_lib.roster"], time.time()
        with unittest.mock.patch.dict(os.environ, {"PATH": f"{bin_}:{os.environ['PATH']}"}), unittest.mock.patch.object(rmod, "GIT_TIMEOUT", 0.5):
            note = mod.fire("rita")
        self.assertLess(time.time() - t, 4)
        self.assertIn("git worktree remove took over 0.5 s", note)
        self.assertTrue((self.home / "worktrees" / "rita").is_dir())
        self.assertEqual(mod.roster()["rita"]["state"], "fired")

    def test_damaged_queue_lines_are_dropped_and_logged(self):
        q = self.home / "queue" / "lead.jsonl"
        good = json.dumps({"id": "a1", "ts": "x", "from": "you", "kind": "msg", "text": "good one"})
        q.write_text('{"broken\n\n[1, 2]\n{"from": "you", "text": "no kind"}\n' + good + "\n")
        self.coteam("_drain", "lead", str(time.time()))
        self.assertEqual([c["prompt"] for c in self.calls_list()], ["good one"])
        self.assertEqual(q.read_text(), "")
        errors = [e["text"] for e in self.log("lead") if e["kind"] == "error"]
        self.assertEqual(errors, ['dropped a damaged queue line: {"broken', "dropped a damaged queue line: [1, 2]",
                                  'dropped a damaged queue line: {"from": "you", "text": "no kind"}'])
        mod = load_coteam("coteam_mod_qcrash")
        mod.core.ROOT, mod.core.HOME = self.root, self.home
        mod.use_team("main")
        q.write_text("[1, 2]\n" + good + "\n")
        self.assertEqual([i["text"] for i in mod.queue_list("lead")], ["good one"])  # a JSON array line is skipped, not an error
        with unittest.mock.patch.object(mod.messages, "log", unittest.mock.Mock(side_effect=OSError("disk full"))):
            self.assertEqual(mod.pop("lead")["text"], "good one")  # a failed log can't lose the message pop took out
        # a crash while rewriting the queue keeps the old one whole
        q.write_text(good + "\n" + good + "\n")
        def half(p, text):
            with open(p, "w") as f:
                f.write(text[:10])
            raise OSError("disk full")
        with unittest.mock.patch.object(mod.core, "write_safe", half), unittest.mock.patch.object(mod.messages, "write_safe", half):
            for fn in (lambda: mod.pop("lead"), lambda: mod.send("lead", "x", first=True), lambda: mod.drop("lead", "a1", "", "", "")):
                with self.assertRaises(OSError):
                    fn()
                self.assertEqual(q.read_text(), good + "\n" + good + "\n")
        # the rewrite is staged where members can't write: a symlink a member swaps into queue/ can't become the queue
        real = mod.core.write_safe
        def swap(p, text):
            real(p, text)
            if Path(p).parent == self.home / "queue":
                os.unlink(p)
                os.symlink(self.tmp / "elsewhere", p)
        with unittest.mock.patch.object(mod.core, "write_safe", swap):
            mod.pop("lead")
        self.assertFalse(q.is_symlink())
        self.assertEqual(q.read_text(), good + "\n")

    def test_schedule_queue_error_retries(self):
        from datetime import datetime
        mod = load_coteam("coteam_sched3")
        mod.core.ROOT, mod.core.HOME = self.root, self.home
        mod.use_team("main")
        patch = unittest.mock.patch.dict(os.environ, self.env)  # the drainer it starts needs the fake CLIs
        patch.start()
        self.addCleanup(patch.stop)
        for var in ("CODEX_SANDBOX", "COTEAM_MEMBER"):  # they suppress drainers
            os.environ.pop(var, None)
        mod.schedule_add("lead", "09:00", "daily", "go", datetime(2026, 11, 9, 8, 0))
        q = self.home / "queue" / "lead.jsonl"
        q.symlink_to(self.tmp / "elsewhere")  # the queue can't be opened: nothing queued, so not marked
        mod.run_schedules(datetime(2026, 11, 9, 9, 1))
        self.assertIsNone(mod.schedules()[0]["last"])
        self.assertIn("retrying next minute", self.log("lead")[-1]["text"])
        q.unlink()
        real_write = os.write
        def disk_full(fd, data):  # the whole record lands, only its newline doesn't: the retry must not make it two
            if b"[schedule] go" not in data:
                return real_write(fd, data)
            real_write(fd, data[:-1])
            raise OSError(28, "No space left on device")
        with unittest.mock.patch.object(mod.messages.os, "write", disk_full):
            mod.run_schedules(datetime(2026, 11, 9, 9, 2))
        self.assertIsNone(mod.schedules()[0]["last"])
        self.assertEqual(q.read_text(), "")  # cut back to what it was
        # queued but the drainer can't start: marked, and a later minute retries just the kick
        with unittest.mock.patch.object(mod.messages.subprocess, "Popen", unittest.mock.Mock(side_effect=OSError("fork failed"))):
            mod.run_schedules(datetime(2026, 11, 9, 9, 3))
        self.assertEqual([i["text"] for i in mod.queue_list("lead")], ["[schedule] go"])
        self.assertEqual(mod.schedules()[0]["last"], "2026-11-09")
        self.assertIn("queued, but no drainer started: fork failed", self.log("lead")[-1]["text"])
        with mod.locked("lead.run"):  # looks busy (e.g. a fire holding the lock) but no drainer runs: keep the flag
            mod.run_schedules(datetime(2026, 11, 9, 9, 4))
        self.assertTrue(mod.schedules()[0].get("kick"))
        mod.run_schedules(datetime(2026, 11, 9, 9, 5))
        self.wait_for(lambda: any(c["prompt"] == "[schedule] go" for c in self.calls_list()), "the scheduled turn")
        self.assertNotIn("kick", mod.schedules()[0])
        mod.run_schedules(datetime(2026, 11, 9, 9, 6))
        time.sleep(0.5)
        self.assertEqual(len(self.calls_list()), 1)  # no second copy
        # a gone member is not retried every minute
        self.coteam("hire", "rita", "--role", "x")
        mod.schedule_add("rita", "09:00", "daily", "hi", datetime(2026, 11, 9, 8, 0))
        self.coteam("fire", "rita")
        mod.run_schedules(datetime(2026, 11, 9, 9, 7))
        self.assertEqual(mod.schedules()[1]["last"], "2026-11-09")

    def test_a_busy_probe_does_not_turn_away_a_drainer(self):
        mod, _ = self.in_process()
        rmod = sys.modules["coteam_lib.roster"]
        self.coteam("say", "lead", "hi", CODEX_SANDBOX="1")  # queued, no drainer
        with mod.locked("lead.run", shared=True):  # another probe
            self.assertFalse(mod.busy("lead"))

        # a probe holds the run lock; it lets go only once the drainer has found it taken and waits
        probe = mod.locked("lead.run")
        probe.__enter__()
        held = [probe]
        def release(_):
            if held:
                held.pop().__exit__(None, None, None)
        with unittest.mock.patch.dict(os.environ, self.env), unittest.mock.patch.object(rmod.time, "sleep", release):
            mod.drain("lead")
        self.assertFalse(held, "never waited for the lock")
        self.assertEqual([c["prompt"] for c in self.calls_list()], ["hi"])
        # a holder that stays (a real drainer) still makes a second one give up, and its message stays queued
        self.coteam("say", "lead", "later", CODEX_SANDBOX="1")
        with mod.locked("lead.run"), unittest.mock.patch.object(sys.modules["coteam_lib.messages"], "PROBE_WAIT", 0.05):
            mod.drain("lead")
        self.assertEqual(mod.queued("lead"), 1)
        # one from before a shutdown that gets the lock while halt() is at work leaves the turn's pid file to it
        turns = sys.modules["coteam_lib.turns"]
        turns.run_file("lead.pid").write_text("12345\n")
        mod.write_safe(self.root / "shutdown", str(time.time()))
        mod.drain("lead", "1")
        self.assertTrue(turns.run_file("lead.pid").exists())


    def halting(self, mod, turns):
        """A turn's CLI and its drain (stand-ins), recorded as a running drainer would: (pid file, CLI)."""
        pidfile, cli, drain = mod.run_file("lead.pid"), self.cli_stand_in(), self.cli_stand_in()
        pidfile.write_text(f"{cli.pid}\n{turns.started(cli.pid)}")
        mod.run_file("lead.drain").write_text(str(drain.pid))
        return pidfile, cli


    def test_halt_reads_the_turns_pid_file_once(self):
        mod, turns = self.in_process()
        pidfile, cli = self.halting(mod, turns)
        real = Path.read_text

        def read_text(p, *a, **kw):
            text = real(p, *a, **kw)
            if p == pidfile:  # gone right after one read
                p.unlink()
            return text
        with unittest.mock.patch.object(Path, "read_text", read_text), contextlib.redirect_stderr(None):
            got = mod.halt("lead")
        self.assertIsNotNone(got)  # checked by its start time, so shutdown can KILL it if it ignores the TERM
        self.assertEqual(cli.wait(timeout=5), -signal.SIGTERM)


    def test_halt_leaves_a_later_drainers_turn_alone(self):
        mod, turns = self.in_process()
        pidfile, _ = self.halting(mod, turns)
        later, real = self.cli_stand_in(), turns.locked
        record = f"{later.pid}\n{turns.started(later.pid)}"

        @contextlib.contextmanager
        def locked(name, *a, **kw):
            with real(name, *a, **kw) as got:
                yield got
            if name == "lead.queue":  # a drainer that waited for the run lock records its turn as soon as halt() lets go
                pidfile.write_text(record)
        with unittest.mock.patch.object(turns, "locked", locked), contextlib.redirect_stderr(None):
            mod.halt("lead")
        self.assertEqual(pidfile.read_text() if pidfile.exists() else None, record)  # Stop can still find it

    def test_halt_sees_a_cli_recorded_after_its_read(self):
        mod, turns = self.in_process()
        with unittest.mock.patch.object(mod.messages, "kick"):
            mod.send("lead", "hi", frm="you")
        reached, go, pidfile = self.home / "reached", self.home / "go", mod.run_file("lead.pid")
        # a drainer that waits, its CLI started, until halt() has read .pid
        code = ("import importlib, os, runpy, sys, time; sys.path.insert(0, os.path.dirname(sys.argv[1])); "
                "t = importlib.import_module('coteam_lib.turns'); real, reached, go = t.started, sys.argv[2], sys.argv[3]\n"
                "def started(pid):\n open(reached, 'w').close()\n while not os.path.exists(go): time.sleep(0.01)\n return real(pid)\n"
                "t.started = started; sys.argv = [sys.argv[1], '_drain', 'lead']; runpy.run_path(sys.argv[0], run_name='__main__')")
        drainer = subprocess.Popen([sys.executable, "-c", code, str(COTEAM), str(reached), str(go)], env=self.env)
        self.addCleanup(lambda: (drainer.poll() is None and drainer.kill(), drainer.wait()))
        self.wait_for(reached.exists, "the drainer between its CLI's start and its record")
        real = turns.read_turn

        def read_turn(p):  # nothing on record yet; the drainer goes on right after this read
            got = real(p)
            go.touch()
            end = time.monotonic() + 1
            while not pidfile.exists() and time.monotonic() < end:  # it records now, if nothing holds it off
                time.sleep(0.01)
            return got
        with unittest.mock.patch.object(turns, "read_turn", read_turn):
            mod.halt("lead")
        drainer.wait(timeout=5)
        self.wait_for(self.calls_list, "the CLI's exit")
        self.assertEqual([c["prompt"] for c in self.calls_list()], [""])  # never prompted: stdin closed with the drainer


    def test_fire_holds_the_run_lock_and_saves_once(self):
        mod = load_coteam("coteam_mod_firerun")
        mod.core.ROOT, mod.core.HOME = self.root, self.home
        mod.use_team("main")
        self.coteam("hire", "rita", "--role", "x")
        with unittest.mock.patch.object(mod.messages, "kick"):
            mod.send("rita", "task", frm="you")
        bystander = subprocess.Popen(["sleep", "30"])  # holds the pid an old drainer had: shutdown must not signal it
        self.addCleanup(lambda: (bystander.kill(), bystander.wait()))
        tmod = sys.modules["coteam_lib.turns"]
        mod.write_safe(tmod.run_file("rita.drain"), str(bystander.pid))
        rmod, real, procs = sys.modules["coteam_lib.roster"], sys.modules["coteam_lib.roster"].write_json, []
        def racing(*a, **k):  # just before fire saves "fired", a drainer starts: it must not get to run a turn
            if not procs:
                procs.append(subprocess.Popen([sys.executable, str(COTEAM), "_drain", "rita", str(time.time())], env=self.env))
                try:
                    procs[0].wait(2)
                except subprocess.TimeoutExpired:
                    pass
                tmod.halt("rita")  # what shutdown does to a member that looks busy (fire holds its run lock)
                return real(*a, **k)
            raise OSError("disk full")  # any later roster save fails: fire is done by then and must say so, not raise
        with unittest.mock.patch.object(rmod, "write_json", racing):
            mod.fire("rita")
        procs[0].wait(10)
        self.assertIsNone(bystander.poll())
        self.assertEqual(self.calls_list(), [])
        self.assertEqual(mod.roster()["rita"]["state"], "fired")

    def test_send_never_reopens_the_queue(self):
        import threading
        mod = load_coteam("coteam_mod_fifo")
        mod.core.ROOT, mod.core.HOME = self.root, self.home
        mod.use_team("main")
        q = self.home / "queue" / "lead.jsonl"
        q.write_text(json.dumps({"id": "a", "from": "you", "kind": "msg", "text": "old"}) + "\n")
        real = mod.messages.open_safe
        def swap(p, mode="w"):  # a member swaps a fifo in right after coteam's checked open
            f = real(p, mode)
            if Path(p) == q:
                os.unlink(q)
                os.mkfifo(q)
            return f
        t = threading.Thread(target=lambda: mod.send("lead", "new", frm="you"), daemon=True)
        with unittest.mock.patch.object(mod.messages, "open_safe", swap), unittest.mock.patch.object(mod.messages, "kick"):
            t.start()
            t.join(3)
        hung = t.is_alive()
        if hung:  # let the blocked read go
            os.close(os.open(q, os.O_WRONLY | os.O_NONBLOCK))
        self.assertFalse(hung)
        # a queue already ending in a partial line (a crash mid-write): the next message starts a new line and survives
        q.unlink()
        q.write_text('{"id": "x", "ts')
        with unittest.mock.patch.object(mod.messages, "kick"):
            mod.send("lead", "after", frm="you")
        self.assertEqual(mod.pop("lead")["text"], "after")

    def test_replace_safe_closes_its_folders(self):
        from coteam_lib import core
        with unittest.mock.patch.object(core, "ROOT", self.root):
            fds = len(os.listdir("/dev/fd"))
            for _ in range(3):
                with self.assertRaises(FileNotFoundError):  # the target's folder is gone after the temp was written
                    core.replace_safe(self.home / "gone" / "q.jsonl", "x", self.home / "logs" / "q.tmp")
            self.assertEqual(len(os.listdir("/dev/fd")), fds)

    def test_queue_drop_endpoint(self):
        q = self.home / "queue"
        with socket.socket() as s:
            s.bind(("127.0.0.1", 0))
            port = s.getsockname()[1]
        server = subprocess.Popen([sys.executable, str(COTEAM), "ui", "--port", str(port)], env=self.env, stdout=subprocess.PIPE, text=True)
        self.addCleanup(server.kill)
        server.stdout.readline()
        q.mkdir(exist_ok=True)  # seeded after startup: its resume would drain the queue
        (q / "lead.jsonl").write_text(json.dumps({"id": "i1", "ts": "t1", "from": "you", "kind": "msg", "text": "a"}) + "\n")

        def post(body):
            req = urllib.request.Request(f"http://127.0.0.1:{port}/api/queue-drop", json.dumps({"team": "main", "name": "lead", **body}).encode(),
                                         {"Content-Type": "application/json"})
            try:
                with urllib.request.urlopen(req) as r:
                    return r.status
            except urllib.error.HTTPError as e:
                return e.code

        self.assertEqual(post({"id": "i2", "ts": "t1", "from": "you", "text": "a"}), 400)
        self.assertEqual(post({"id": "i1", "ts": "t1", "from": "you", "text": "a"}), 200)
        self.assertEqual((q / "lead.jsonl").read_text(), "")
        self.assertEqual(post({"id": "i1", "ts": "t1", "from": "you", "text": "a"}), 400)  # already gone
        lines = [json.dumps({"from": "you", "kind": "msg", "text": "a", **t}) + "\n" for t in ({"topic": "aaaaaaaa"}, {"topic": "bbbbbbbb"}, {}, {})]
        (q / "lead.jsonl").write_text("".join(lines))  # no id, no ts: only the topic tells the first two apart
        self.assertEqual(post({"from": "you", "text": "a", "topic": "bbbbbbbb"}), 200)
        self.assertEqual((q / "lead.jsonl").read_text(), "".join([lines[0], *lines[2:]]))
        self.assertEqual(post({"from": "you", "text": "a"}), 400)  # two alike, with no topic: neither goes
        self.assertEqual((q / "lead.jsonl").read_text(), "".join([lines[0], *lines[2:]]))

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

    def test_toml_inline(self):
        # codex parses -c values as TOML: emoji must not become JSON's surrogate pairs, DEL must be escaped
        try:
            import tomllib
        except ImportError:
            self.skipTest("tomllib needs Python 3.11")
        m = load_coteam("coteam_mod")
        v = {"/tmp/😀 ü\x7f\"\\x": "write", "net": {"on": True, "off": False, "d": {"é.example": "allow"}}}
        self.assertEqual(tomllib.loads("v = " + m.toml_inline(v))["v"], v)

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

    def test_renamed_script_drains_itself(self):
        # _drain runs the script again by its own path: a copy under another name, with coteam_lib beside it, must answer
        bin_ = self.tmp / "bin"
        shutil.copytree(ROOT / "coteam_lib", bin_ / "coteam_lib", ignore=shutil.ignore_patterns("__pycache__"))
        shutil.copy(COTEAM, bin_ / "ct")
        res = subprocess.run([sys.executable, str(bin_ / "ct"), "say", "lead", "hello from the copy"], env=self.env, capture_output=True, text=True)
        self.assertEqual(res.returncode, 0, res.stderr)
        self.wait_for(lambda: any(e["text"] == "echo: hello from the copy" for e in self.log("lead")), "the copy's answer")

    def test_mutable_globals_are_read_only_through_core(self):
        # a star-imported TEAM would go stale after use_team, so core exports none of the mutable names
        import coteam_lib
        mod = load_coteam("coteam_globals")
        for n in ("ROOT", "TEAM", "HOME", "CLAUDE_DIR", "CODEX_DIR", "SELF"):
            self.assertFalse(hasattr(coteam_lib, n), n)
            self.assertFalse(hasattr(mod, n), n)
        mod.core.ROOT = self.root
        self.coteam("new-team", "other")
        old = mod.core.TEAM, mod.core.HOME
        try:
            mod.use_team("other")
            self.assertEqual((mod.core.TEAM, mod.core.HOME), ("other", self.root / "teams" / "other"))
        finally:
            mod.core.TEAM, mod.core.HOME = old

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

    def test_first_turn_died_after_session_created(self):
        self.coteam("hire", "ghost", "--role", "x")
        sid = json.loads((self.home / "roster.json").read_text())["ghost"]["session_id"]
        t = Path(self.env["CLAUDE_CONFIG_DIR"]) / "projects" / "x" / f"{sid}.jsonl"
        t.parent.mkdir(parents=True)
        t.write_text("{}\n")  # the CLI made the session, then coteam lost the first turn
        self.coteam("say", "ghost", "hello")
        self.wait_for(lambda: len(self.calls_list()) == 1, "turn")
        self.assertIn("--resume", self.calls_list()[0]["argv"])

    def test_team_lifecycle(self):
        self.assertIn("lead", self.coteam("ls").stdout)  # first run hires the lead
        self.coteam("hire", "Rita!", "--role", "x", ok=False)
        self.coteam("hire", "rita", "--role", "Security reviewer", "--repo", str(self.repo), "--groups", "backend")
        self.coteam("hire", "rita", "--role", "again", ok=False)
        worktree = self.home / "worktrees" / "rita"
        self.assertTrue((worktree / ".git").exists())
        (self.home / "groups" / "backend.md").write_text("We use Postgres.")

        # first message starts the session, the second resumes it
        self.coteam("say", "rita", "hello")
        self.wait_for(lambda: len(self.calls_list()) == 1 and not (self.home / "queue" / "rita.jsonl").read_text(), "turn 1")
        self.coteam("say", "rita", "--", "-v", "again")  # a leading dash must not be taken for a flag
        self.wait_for(lambda: len(self.calls_list()) == 2, "turn 2")
        c1, c2 = self.calls_list()
        sid = json.loads((self.home / "roster.json").read_text())["rita"]["session_id"]
        self.assertEqual(c1["argv"][c1["argv"].index("--session-id") + 1], sid)
        self.assertEqual(c2["argv"][c2["argv"].index("--resume") + 1], sid)
        self.assertEqual(Path(c1["cwd"]).resolve(), worktree.resolve())
        self.assertEqual((c1["prompt"], c2["prompt"]), ("hello", "-v again"))
        self.assertEqual(c1["argv"][c1["argv"].index("--allowedTools") + 1], "Bash(coteam *)")  # members may run coteam
        self.assertEqual(c1["argv"][c1["argv"].index("--prompt-suggestions") + 1], "true")
        self.assertIn("--include-partial-messages", c1["argv"])
        self.assertIn("--autocompact=400k", c1["argv"])  # one argument; long sessions compact themselves
        skills = Path(__file__).resolve().parent.parent / "skills"  # /hire and /fire load from <this dir>/.claude/skills
        self.assertIn(str(skills), c1["argv"])
        for n in ("hire", "fire"):
            self.assertIn(f"name: {n}\n", (skills / ".claude" / "skills" / n / "SKILL.md").read_text())
        system = c1["argv"][c1["argv"].index("--append-system-prompt") + 1]
        self.assertIn("Security reviewer", system)
        self.assertIn("We use Postgres.", system)
        self.assertNotIn("Needs you:", system)
        self.assertNotIn("\nNow: <", system)  # a member's status keeps the free form
        self.assertIn("then short notes: what you did", system)
        self.assertNotIn("coteam effort", system)
        self.assertNotIn("Don't wait inside your turn", system)
        self.assertIn("write @name (e.g. @qa)", system)
        self.assertIn('put a ```choice block in your message, one per question: the question on the first line, then 2+ "- option" '
                      'lines; end at most one with " (recommended)" (that word always in English; the rest in the human\'s language).', system)
        self.assertIn('start the report with those of these lines that apply, in this order, each on its own line: "Branch: <name>", '
                      '"Commit: <sha>", "Tests: <the test run\'s summary>", "Screenshots: <absolute paths, separated by a comma and a space>", '
                      '"Not checked: <one line>" (these labels always in English, as plain text at the start of the line: no bullets '
                      'or bold, not "- **Branch:**"); then a blank line and the rest.', system)
        self.wait_for(lambda: any(e["text"] == "echo: -v again" for e in self.log("rita")), "rita's answer in the log")
        self.assertIn({"from": "rita", "kind": "tool", "text": "Bash: ls"},
                      [{k: e[k] for k in ("from", "kind", "text")} for e in self.log("rita")])

        # member to member: lead answers rita, rita gets the reply, and the reply is not bounced back
        self.coteam("say", "lead", "ping", COTEAM_MEMBER="rita")
        self.wait_for(lambda: len(self.calls_list()) == 4, "lead's turn and rita's reply turn")
        time.sleep(0.5)
        lead_call, reply_call = self.calls_list()[2:]
        self.assertEqual((lead_call["member"], lead_call["prompt"]), ("lead", "[from rita]\nping"))
        self.assertEqual((reply_call["member"], reply_call["prompt"]), ("rita", "[reply from lead]\necho: [from rita]\nping"))
        self.assertEqual(len(self.calls_list()), 4)
        self.wait_idle("lead")  # a turn writes the roster after its reply is out
        self.wait_idle("rita")
        # suggestions are the human's next prompt: the lead's turn keeps one (it reports to the human), rita's reply turn doesn't
        roster = json.loads((self.home / "roster.json").read_text())
        self.assertEqual((roster["lead"]["suggestion"], roster["rita"]["suggestion"]), ("run the tests", ""))

        self.coteam("fire", "lead", ok=False)
        self.assertIn("worktree removed", self.coteam("fire", "rita").stdout)
        self.assertFalse(worktree.exists())
        self.assertNotIn("rita", self.coteam("ls").stdout)
        self.coteam("say", "rita", "hi", ok=False)

    def test_rehire_fired_member_with_repo(self):
        self.coteam("hire", "rita", "--role", "x", "--repo", str(self.repo))
        wt = self.home / "worktrees" / "rita"
        git = lambda *a, cwd=wt: subprocess.run(["git", "-C", str(cwd), *a], capture_output=True, text=True, check=True).stdout.strip()
        git("-c", "user.name=t", "-c", "user.email=t@t", "commit", "-q", "--allow-empty", "-m", "rita work")
        sha = git("rev-parse", "HEAD")
        self.coteam("fire", "rita")
        self.assertFalse(wt.exists())
        self.coteam("hire", "rita", "--role", "x", "--repo", str(self.repo))  # branch kept by fire: continue on it
        self.assertEqual(git("rev-parse", "HEAD"), sha)
        self.assertEqual(git("branch", "--show-current"), "coteam-main/rita")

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

    def test_page_late_overview_response_does_not_overwrite_a_newer_one(self):
        import shutil
        if not shutil.which("node"):
            self.skipTest("node not installed")
        app = (ROOT / "app.js").read_text()
        quiet = app[app.index("const lastDraw"):app.index("\n}\n", app.index("function unchanged")) + 3]
        src = (ROOT / "rail.js").read_text()
        i = src.index("let overSeq")
        js = quiet + """let over = null, seen = {}, blkGone = {}, tab, team, current, view = "", toasts = 0, resolvers = [], document = {hidden: false};
const api = () => new Promise(r => resolvers.push(r)), $ = () => ({replaceChildren() {}}), h = () => 0;
const markSeen = () => {}, toastLeads = () => toasts++, paintBlocks = () => {}, drawRail = () => {}, drawLimits = () => {}, limitWins = () => [];
""" + src[i:src.index("\n}\n", i) + 3] + """
(async () => {
  const a = loadOverview(), b = loadOverview();
  resolvers[1]({teams: [], v: "new"}); await b;
  resolvers[0]({teams: [], v: "old"}); await a;
  console.log(JSON.stringify([over.v, toasts]));
})();"""
        self.assertEqual(json.loads(subprocess.run(["node", "-e", js], capture_output=True, text=True, check=True).stdout), ["new", 1])

    def test_page_polls_skip_draws_when_nothing_changed(self):
        import shutil
        if not shutil.which("node"):
            self.skipTest("node not installed")
        app = (ROOT / "app.js").read_text()
        quiet = app[app.index("const lastDraw"):app.index("\n}\n", app.index("function unchanged")) + 3]
        src = (ROOT / "rail.js").read_text()
        i = src.index("let overSeq")
        js = quiet + """let over = null, seen = {}, blkGone = {}, view = "dash", tab = "", team = null, current = null, document = {hidden: false}, now = 0, toasts = 0, draws = 0, data;
Date.now = () => now;
const api = async () => ({...JSON.parse(JSON.stringify(data)), now: String(now + Math.random())}), $ = () => ({replaceChildren() {}}), h = () => 0;
const markSeen = () => {}, toastLeads = () => toasts++, paintBlocks = () => {}, drawRail = () => draws++, drawLimits = () => {}, drawDash = () => {}, drawTeams = () => {}, limitWins = () => [], poll = f => f, loadNext = () => {};
const idle = {teams: [{id: "t", members: [{name: "lead", state: "idle"}]}]}, busy = {teams: [{id: "t", members: [{name: "lead", state: "working"}]}]};
""" + src[i:src.index("\n}\n", i) + 3] + """
(async () => {
  const out = [], go = async () => { await loadOverview(); out.push(draws); };
  data = idle; await go(); await go();  // the same answer: no draw
  data = busy; await go(); now += 3000; await go();  // a change draws; while someone works, every poll does (seconds show)
  data = idle; await go(); now += 30000; await go(); now += 30000; await go();  // idle: once a minute
  view = "teams"; await go(); seen.x = 1; await go(); blkGone.y = 1; await go(); await go();  // a route, a read mark, a dismissal
  console.log(JSON.stringify([out, toasts]));
})();"""
        self.assertEqual(json.loads(subprocess.run(["node", "-e", js], capture_output=True, text=True, check=True).stdout), [[1, 1, 2, 3, 4, 4, 5, 6, 7, 8, 8], 11])  # toasts are checked on every poll
        chat = (ROOT / "chat.js").read_text()
        i = chat.index("let memSeq")
        js = quiet + """let view = "team", team = "t", tab = "chat", current = "lead", wantMember = null, members = [], seen = {}, blkGone = {}, out = [], modelList = {cli: {}};
const api = async () => [{name: "lead", state: "active"}], teamOf = () => ({members: []}), listed = () => true, select = () => {};
const drawDraft = () => {}, isAssistant = () => false, render = () => out.push("render"), loadTails = () => out.push("tails"), topic = "", plugEmit = () => {}, plugLeave = () => {}, composerCheck = () => {}, noteAsks = () => {}, drawTopics = () => {}, drawSeps = () => {};
""" + chat[i:chat.index("\n}\n", i) + 3] + """
(async () => { await loadMembers(); await loadMembers(); delete lastDraw.members; await loadMembers(); console.log(JSON.stringify(out)); })();"""
        self.assertEqual(json.loads(subprocess.run(["node", "-e", js], capture_output=True, text=True, check=True).stdout),
                         ["render", "tails", "tails", "render", "tails"])  # the same answer: tails only; a reset key (models arriving) draws
        self.assertIn("delete lastDraw.members; loadMembers(); })();", (ROOT / "members.js").read_text())
        self.assertLess(src.index("drawLimits();"), src.index('if (unchanged("over"'))  # a reset passing mid-minute shows
        self.assertGreater(src.index('$("folders").replaceChildren'), src.index('if (unchanged("over"'))

    def test_page_overview_marks_the_chat_read_only_while_it_shows(self):
        import shutil
        if not shutil.which("node"):
            self.skipTest("node not installed")
        app = (ROOT / "app.js").read_text()
        quiet = app[app.index("const lastDraw"):app.index("\n}\n", app.index("function unchanged")) + 3]
        src = (ROOT / "rail.js").read_text()
        i = src.index("let overSeq")
        js = quiet + """let over = null, seen = {}, blkGone = {}, view = "team", tab, team = "t", current = "lead", logKey = "t/lead", marked = [], document = {hidden: false};
const api = async () => ({teams: []}), $ = () => ({replaceChildren() {}}), h = () => 0, teamOf = () => ({members: [{name: "lead", answer: {ts: "1"}}]});
const readLog = () => marked.push(tab), toastLeads = () => {}, paintBlocks = () => {}, drawRail = () => {}, drawLimits = () => {}, drawTeamHead = () => {}, limitWins = () => [];
""" + src[i:src.index("\n}\n", i) + 3] + """
(async () => { for (tab of ["members", "chat", "activity"]) await loadOverview(); tab = "chat"; logKey = null; await loadOverview(); console.log(JSON.stringify(marked)); })();"""
        self.assertEqual(json.loads(subprocess.run(["node", "-e", js], capture_output=True, text=True, check=True).stdout), ["chat"])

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
        self.coteam("fire", "rita")  # the page's tree lists fired members from the overview too
        o = json.loads(subprocess.run([sys.executable, "-c", code], cwd=ROOT, env=self.env, capture_output=True, text=True, check=True).stdout)
        self.assertEqual([(m["name"], m["display"], m["cli"]) for m in o["teams"][0]["fired"]], [("rita", "rita", "claude")])
        self.assertNotIn("rita", [m["name"] for m in o["teams"][0]["members"]])

    def test_page_a_working_member_shows_its_step_and_a_stall_after_ten_quiet_minutes(self):
        if not shutil.which("node"):
            self.skipTest("node not installed")
        src = page_text()
        fns = src[src.index("const stalled ="):src.index("const spendText")]
        js = """const el = (tag, cls, text) => cls + ":" + text, span = ts => Math.round((Date.now() - ts) / 60000) + " min";
""" + fns + """
const at = min => Date.now() - min * 60000, w = { state: "working", since: { ts: at(20) }, last: at(14), step: "Bash: npm test" };
const out = [!!stalled({ ...w, last: at(9) }), progress(w), progress({ ...w, last: at(2) }), progress({ ...w, state: "idle" }), stalled({ ...w, state: "queued" })];
skew = -900000;  // this clock is 15 min ahead of the server's: a step 14 min old here is fresh there
console.log(JSON.stringify([...out, !!stalled(w), !!stalled({ ...w, last: at(30) })]));"""
        got = json.loads(subprocess.run(["node", "-e", js], capture_output=True, text=True, check=True).stdout)
        self.assertEqual(got, [False, ["working for 20 min", ", ", "stall:no step for 14 min"],
                               ["working for 20 min", ", ", "last step 2 min ago"], None, None, False, True])

    def test_page_a_working_members_header_counts_its_output_tokens(self):
        if not shutil.which("node"):
            self.skipTest("node not installed")
        src, app = page_text(), (ROOT / "app.js").read_text()
        line = lambda a: app[app.index(a):app.index("\n", app.index(a)) + 1]  # noqa: E731
        js = """const el = {replaceChildren(...k) { this.kids = k; }}, $ = () => el, span = () => "13 min", h = (tag, a, text) => text;
""" + line("const tok =") + line("const outTok") + line("let skew") + line("const mmss") + line("const compacting") + src[src.index("function drawState"):src.index("setInterval(", src.index("function drawState"))] + """
const draw = (now, n, c) => { drawState(now, {since: {ts: 1}}, {out_tokens: n, compacting: c}); return el.kids.join(""); };
const ago = s => new Date(Date.now() - s * 1000).toISOString();
console.log(JSON.stringify([[0, 950, 1000, 1234, 9949, 9950, 12345, 1234567].map(n => outTok({out_tokens: n}).split(" ")[1]),
  draw("working", 1234), draw("working", null), draw("working", undefined), draw("idle", 5),
  draw("working", 1234, ago(42)), draw("idle", 0, ago(42)), draw("working", null, null), [5, 3723, 600].map(s => mmss(ago(s)))]));"""
        out = json.loads(subprocess.run(["node", "-e", js], capture_output=True, text=True, check=True).stdout)
        self.assertEqual(out, [["0", "950", "1.0k", "1.2k", "9.9k", "10k", "12k", "1.2M"],
                               "working 13 min · ↓ 1.2k tokens", "working 13 min", "working 13 min", "idle",
                               "compacting 0:42", "idle", "working 13 min", ["0:05", "1:02:03", "10:00"]])  # compacting replaces the working time and token count

    def test_page_compaction_uses_the_members_own_answer_the_server_clock_and_ignores_a_bad_time(self):
        if not shutil.which("node"):
            self.skipTest("node not installed")
        app, rail, chat = [(ROOT / f).read_text() for f in ("app.js", "rail.js", "chat.js")]
        line = lambda a: app[app.index(a):app.index("\n", app.index(a)) + 1]  # noqa: E731
        js = line("let skew") + line("const mmss") + line("const compacting") + """
const ago = s => new Date(Date.now() - s * 1000).toISOString();
const t = ago(42), behind = new Date(Date.now() + 120000 - 42000).toISOString();  // 42 s ago by a server clock 2 min ahead of ours
const none = mmss(behind); skew = 120000;
console.log(JSON.stringify([compacting({compacting: null}, {compacting: t}), compacting({}, {compacting: t}), compacting(null, {compacting: t}),
  compacting({compacting: t}, {compacting: null}), compacting({compacting: "-"}, {compacting: t}), compacting(null, {compacting: "-"}), compacting({compacting: ""}, null),
  none, mmss(behind)]));"""
        out = json.loads(subprocess.run(["node", "-e", js], capture_output=True, text=True, check=True).stdout)
        self.assertEqual(out[:7], [None, out[1], out[1], out[3], None, None, None])
        self.assertTrue(out[1] and out[3])  # the overview's time only where the member's answer lacks the field; null wins, a time that doesn't parse is none
        self.assertEqual(out[7:], ["0:00", "0:42"])  # without the offset a slow client clock shows 0:00; with it, the real time
        js = line("let skew") + app[app.index("function ago"):app.index("const stalled")] + """
skew = -900000;  // this clock is 15 min ahead of the server's
const t = new Date(Date.now() + skew - 120000).toISOString();
console.log(JSON.stringify([span(t), ago(t)]));"""
        out = json.loads(subprocess.run(["node", "-e", js], capture_output=True, text=True, check=True).stdout)
        self.assertEqual(out, ["2 min", "2 min ago"])
        self.assertIn("skew = sv - Date.now()", rail)  # the overview's now sets it
        self.assertIn('"aria-hidden": "true" }, mmss(ts)', chat)  # the ticking time stays out of the live region

    def test_page_header_spend_warns_with_what_is_left_from_70_percent_of_a_cap(self):
        if not shutil.which("node"):
            self.skipTest("node not installed")
        src = page_text()
        cut = lambda a, b: src[src.index(a):src.index(b, src.index(a))]  # noqa: E731
        js = """const usd = n => "$" + n, tok = String, el = (tag, cls, text) => [cls, text], h = (tag, a, b) => tag === "span" ? [a.class, b, ...a.title ? [a.title] : []] : b ? [b.class, a] : a;
""" + cut("const spendText", "\n") + "\n" + cut("const capUsed", "function meter") + cut("function meter", "// Fold the teams tree") + cut("function spendFact", "function drawTeamHead").replace('return h("span", null, h("a", { id', 'return [cls, text]; h("span", null, h("a", { id') + """
const t = (cost, o) => spendFact({ id: "a", total: { cost_usd: cost, tokens_in: 900, tokens_out: 50 }, cap_usd: 100, cap_tokens: null, ...o });
console.log(JSON.stringify([t(69), t(70), t(86), t(100, { over: "$100.00 of $100.00" }), t(86, { archived: 1 }), t(1, { cap_usd: null, cap_tokens: 1000 }), t(60, { cap_usd: null }),
  t(10, { cap_tokens: 1000 }), t(80, { cap_tokens: 10000 }), t(99.6)]));
const o = { cap_usd: 8.3 }, zero = { cap_usd: 0, cap_tokens: 100, over: "$0.00 of $0.00" }, lost = { over: "spend unknown (bad ledger)" };
const m = (cost, o) => { const [cls, a] = meter({ cap_usd: 100, cap_tokens: null, total: { cost_usd: cost, tokens_in: 80, tokens_out: 0 }, ...o }); return [cls, a["aria-label"]]; };
console.log(JSON.stringify([t(5.81, o), m(5.81, o), m(0, zero), m(0, lost), t(0, lost)]));
console.log(JSON.stringify([t("872.01", { cap_usd: "1000.00" }), t("99.60"), t("1005.50", { cap_usd: "1000.00", over: "x" }), t("60.00", { cap_usd: null }), t(0, lost),
  t("123.45", { cap_usd: "150.00", archived: 1 })]));"""
        got, edge, short = map(json.loads, subprocess.run(["node", "-e", js], capture_output=True, text=True, check=True).stdout.splitlines())
        self.assertEqual(short, [["warn", "$872 of $1000 · 13% left"], ["warn", "$99.60 of $100 · <1% left"], ["over", "$1005 of $1000 · turns wait"],
                                 ["warn", "$60.00 · no cap"], ["over", "$0 of $100 · spend unknown (bad ledger)"],
                                 ["", "$123 of $150", "$123.45 of $150.00 cap"]])  # archived: no link, the cents stay in the title
        css = (ROOT / "app.css").read_text()
        self.assertNotRegex(css, r"\.facts \.warn")  # it would take the meter's <i class="warn"> out of its bar
        self.assertNotIn(".thead .facts a.warn", css)  # coloured text beside the name too, no pill
        self.assertEqual(edge, [["warn", "$5.81 of $8.3 · 30% left"], ["warn", "70% of the cap"], ["over", "100% of the cap"],
                                ["over", "spend unknown (bad ledger)"], ["over", "$0 of $100 · spend unknown (bad ledger)"]])
        self.assertEqual(got, [["", "$69 of $100"], ["warn", "$70 of $100 · 30% left"], ["warn", "$86 of $100 · 14% left"],
                               ["over", "$100 of $100 · turns wait"], ["", "$86 of $100", "$86 of $100 cap"],
                               ["warn", "$1 or 1000 tokens · 5% left"], ["warn", "$60 · no cap"],
                               ["warn", "$10 of $100 or 1000 tokens · 5% left"], ["warn", "$80 of $100 or 10000 tokens · 20% left"],
                               ["warn", "$99.6 of $100 · <1% left"]])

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

    def test_no_member_can_be_named_you(self):
        for name in ("you", "You", " YOU "):
            self.assertIn("can't be named 'you'", self.coteam("hire", name, "--role", "x", ok=False).stderr)
        code = "from coteam_lib.teams import new_team; new_team('web', members=[{'name': 'You', 'role': 'x'}])"
        res = subprocess.run([sys.executable, "-c", code], cwd=ROOT, env=self.env, capture_output=True, text=True)
        self.assertIn("not 'lead' or 'you'", res.stderr)
        self.assertFalse((self.root / "teams" / "web").exists())  # refused before anything is made

    def test_page_raises_a_reached_spend_cap_from_the_chat_note_and_needs_you(self):
        if not shutil.which("node"):
            self.skipTest("node not installed")
        src = page_text()
        cut = lambda a, b: src[src.index(a):src.index(b, src.index(a))]  # noqa: E731
        js = """
const h = (tag, p, ...kids) => ({ tag, ...p, textContent: kids.join("") }), guard = fn => fn, poll = fn => fn, loadOverview = () => {};
let stored;  // what the server's overview says now; null: the same as the page's
const posts = [], api = async (url, body, t) => url === "/api/overview" ? { teams: [stored || teams.a] } : void posts.push([url, body, t]);
const teams = {}, teamOf = id => teams[id];
""" + cut("const spendUnknown", "function meter") + cut("// A plain click on a link to a team's cap", "// The team's facts") + cut("// The \"spend cap reached\" note", "const paintBlocks") + """
const t = (o = {}) => teams.a = { id: "a", over: "$10.00 of $10.00", cap_usd: 10, cap_tokens: null, total: { cost_usd: 12.3456, tokens_in: 900, tokens_out: 100 }, members: [{ name: "lead", queued: 1 }], ...o };
const labels = o => capActs(t(o)).map(a => a.textContent);
console.log(JSON.stringify([labels(), labels({ cap_tokens: 5000 }), labels({ cap_tokens: 1000 }), labels({ over: "spend unknown (bad ledger)" }), labels({ over: null }), labels({ archived: true })]));
// the chat: a note keeps the buttons only while it is the latest and no turn came after it
const mk = cls => ({ cls, kids: [], querySelector() { return this.kids[0] && { remove: () => { this.kids = []; } }; }, append(k) { this.kids = [k]; } });
let entries = [];
const log = { querySelectorAll: sel => entries.filter(e => sel.replace(":not(.draft)", "").split(", ").includes(".entry." + e.cls)) }, $ = () => log, team = "a", current = "lead";
t();
const old = mk("capnote"), last = mk("capnote"), shown = () => [old, last].map(b => b.kids.length);
const seen = [];
entries = [old, last]; paintCap(); seen.push(shown());
entries = [old, last, mk("msg")]; paintCap(); seen.push(shown());
entries = [old]; paintCap(); seen.push(shown());
t({ over: null }); paintCap(); seen.push(shown());
t(); paintCap(); seen.push(shown());
t({ members: [{ name: "lead", queued: 0 }] }); paintCap(); seen.push(shown());  // the queue was emptied
console.log(JSON.stringify(seen));
(async () => {
  const click = async (page, now) => { t(page); stored = now && { ...t(now) }; t(page); await capActs(teams.a)[1].onclick(); };
  await click();
  await click({}, { cap_usd: 1000, over: null });  // raised elsewhere: no longer over, nothing to save
  await click({}, { cap_usd: 20, total: { cost_usd: 25, tokens_in: 0, tokens_out: 0 } });  // spent more since
  await click({}, { cap_usd: 5, cap_tokens: 1000 });  // now over its token cap
  console.log(JSON.stringify(posts));
})();"""
        labels, notes, posts = map(json.loads, subprocess.run(["node", "-e", js], capture_output=True, text=True, check=True).stdout.splitlines())
        both = ["+$20", "+$50", "Settings"]
        self.assertEqual(labels, [both, both, ["Settings"], ["Settings"], [], []])  # a reached token cap or unknown spend: no +$
        self.assertEqual(notes, [[0, 1], [0, 0], [1, 0], [0, 0], [1, 0], [0, 0]])
        # spent so far (as read at the click) + $50 and no other setting; nothing once the team isn't over, or $ can't help
        self.assertEqual(posts, [["/api/settings", {"cap_usd": "62.35"}, "a"], ["/api/settings", {"cap_usd": "75"}, "a"]])

    def test_page_needs_you_skips_a_members_answer_to_someone_else(self):
        import shutil
        if not shutil.which("node"):
            self.skipTest("node not installed")
        src, app = (ROOT / "rail.js").read_text(), (ROOT / "app.js").read_text()
        i, j, k = src.index("function needsYou"), app.index("const unreadForYou"), src.index("const onChat")
        js = """const unread = (t, m) => !!m.answer, first = s => s, needsOf = () => "", nBlocked = () => 0, stalled = () => null, subs = () => "", permTag = () => null, st = () => null, modelLabel = () => "", shownModel = () => "", teamState = () => "";
const view = "dash", tab = "", team = "", current = "", h = (tag, a, ...kids) => ({ ...a, kids });
""" + app[j:app.index("\n", j) + 1] + src[k:src.index("\n}\n", src.index("function memberRow", k)) + 3] + """
const m = (name, to) => ({name, display: name, queued: 0, state: "done", answer: {ts: "1", text: "t", to}});
const over = {teams: [{members: [m("lead", "rita"), m("rita", "you"), m("lou", "lead"), m("bob", "rita"), m("pam", null), m("sue")]}]};
""" + src[i:src.index("\n}\n", i) + 3] + """
const dot = o => { const r = memberRow({ id: "t", members: [] }, o); return [o.name, r.class, r.kids.some(k => k?.class === "dot")]; };
console.log(JSON.stringify([needsYou().map(n => n.m.name), over.teams[0].members.map(dot)]));"""
        need, rows = json.loads(subprocess.run(["node", "-e", js], capture_output=True, text=True, check=True).stdout)
        self.assertEqual(need, ["lead", "rita", "pam", "sue"])
        # the tree's blue dot too: not one member's answer to another; an unknown asker (older than the log tail) counts as you
        self.assertEqual(rows, [["lead", "m un", True], ["rita", "m un", True], ["lou", "m", False], ["bob", "m", False], ["pam", "m un", True], ["sue", "m un", True]])

    def test_page_polls_pause_while_hidden(self):
        import shutil
        if not shutil.which("node"):
            self.skipTest("node not installed")
        src = (ROOT / "app.js").read_text()
        i = src.index("const live")
        js = "const document = {hidden: true}; let n = 0;\n" + src[i:src.index("\n", i)] + """
const f = live(() => n++); f(); document.hidden = false; f(); f(); console.log(n);"""
        self.assertEqual(subprocess.run(["node", "-e", js], capture_output=True, text=True, check=True).stdout.strip(), "2")
        self.assertIn('document.addEventListener("visibilitychange"', page_text())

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

    def test_app_config_defaults_and_cli_on(self):
        self.env["COTEAM_CODEX"] = "/nonexistent/codex"
        self.background_api()
        self.assertFalse((self.root / "config.json").exists())
        want = lambda on, installed: {"on": on, "path": "", "installed": installed, "model": "", "effort": ""}  # noqa: E731
        # no saved choice: on follows installed
        self.assertEqual(self.get_json("/api/config"), {"claude": want(True, True), "codex": want(False, False), "terminal": "", "awake": "off", "models": {"claude": [], "codex": []}})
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
        want = {"on": True, "path": "", "installed": True, "model": "", "effort": ""}
        self.assertEqual(self.get_json("/api/config"), {"claude": want, "codex": want, "terminal": "", "awake": "off", "models": {"claude": [], "codex": []}})
        from coteam_lib import core
        with unittest.mock.patch.object(core, "ROOT", self.root), unittest.mock.patch.dict(os.environ, COTEAM_CODEX=""):
            self.assertEqual(core.cli_bin("codex"), "codex")  # the bare name, not the relative path
        (self.root / "config.json").write_text(json.dumps({"claude": {"path": "/x/cl\u0000aude"}}))
        self.assertEqual(self.get_json("/api/config")["claude"]["path"], "")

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
        self.assertEqual(got["codex"], {"models": [], "default": None})

        (self.tmp / "claude").mkdir(exist_ok=True)
        (self.tmp / "claude" / "settings.json").write_text(json.dumps(
            {"model": "opus[1m]", "env": {"ANTHROPIC_DEFAULT_OPUS_MODEL": "claude-opus-5-6"}}))  # wins over the shell's
        (self.tmp / "codex").mkdir(exist_ok=True)
        (self.tmp / "codex" / "models_cache.json").write_text(json.dumps({"models": [
            {"slug": "gpt-a", "display_name": "GPT-A", "visibility": "list"}, {"slug": "gpt-old", "display_name": "GPT Old", "visibility": "hide"}]}))
        (self.tmp / "codex" / "config.toml").write_text('model = "gpt-old"\n')
        status, body = self.post("/api/config", {"models": {"claude": ["claude-opus-5-7", "claude-new-9-1-20270101[1m]", "sonnet", "claude-opus-5-7"],
                                                            "codex": ["gpt-z", "gpt-a"]}})
        self.assertEqual((status, body["models"]["codex"]), (200, ["gpt-z", "gpt-a"]))
        got = models_now()
        opus = m("claude-opus-5-6", "opus", "Opus 5.6")
        self.assertEqual(got["cli"]["claude"]["models"], [opus, sonnet, haiku, fable, m("claude-opus-5-7", None, "Opus 5.7"),
                                                          m("claude-new-9-1-20270101[1m]", None, "New 9.1[1m]")])  # own ones last, none twice
        self.assertEqual(got["cli"]["claude"]["default"], m("claude-opus-5-6[1m]", "opus[1m]", "Opus 5.6[1m]"))
        self.assertEqual(got["cli"]["codex"], {"models": [m("gpt-a", None, "GPT-A"), m("gpt-z", None, "gpt-z")],
                                               "default": m("gpt-old", None, "GPT Old")})  # a hidden model still has its name
        self.assertEqual(list(got), ["cli"])

        before = (self.root / "config.json").read_text()
        for bad in (["claude-x"], {"gemini": []}, {"claude": "claude-x"}, {"claude": ["a b"]}, {"claude": [5]}, {"codex": ["x" * 81]}, None):
            self.assertEqual(self.post("/api/config", {"models": bad, "awake": "on"})[0], 400, bad)
        self.assertEqual((self.root / "config.json").read_text(), before)  # nothing of a refused save is kept
        self.assertEqual(self.post("/api/config", {"claude": {"model": "claude-opus-5-7"}})[1]["models"]["codex"], ["gpt-z", "gpt-a"])  # other saves keep them
        self.assertEqual(self.post("/api/config", {"models": {"claude": []}})[1]["models"], {"claude": [], "codex": ["gpt-z", "gpt-a"]})
        # an exact id stays beside the alias that means it today: it pins, the alias moves
        self.post("/api/config", {"models": {"claude": ["claude-sonnet-5-5"]}})
        self.assertEqual([x["alias"] or x["id"] for x in self.get_json("/api/models")["cli"]["claude"]["models"]], ["opus", "sonnet", "haiku", "fable", "claude-sonnet-5-5"])
        self.assertEqual(self.post("/api/config", {"models": {"codex": ["default"]}})[0], 400)  # reserved: it clears the model
        (self.root / "config.json").write_text(json.dumps({"models": {"claude": ["ok-1", "a b", 3, "default"], "codex": "x"}}))  # hand-edited
        self.assertEqual(self.get_json("/api/config")["models"], {"claude": ["ok-1"], "codex": []})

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

        (self.tmp / "codex").mkdir(exist_ok=True)
        (self.tmp / "codex" / "models_cache.json").write_text(json.dumps({"models": [
            {"visibility": "hide"}, "junk", {"slug": ["x"]}, {"slug": "gpt-b", "visibility": "list", "priority": "first"},
            {"slug": "gpt-a", "visibility": "list", "priority": 1}, {"slug": "gpt-old", "display_name": "GPT Old", "visibility": "hide"}]}))
        (self.tmp / "codex" / "config.toml").write_text('model = "gpt-old"\n')
        got = self.get_json("/api/models")["cli"]["codex"]
        self.assertEqual(([x["id"] for x in got["models"]], got["default"]["name"]), (["gpt-a", "gpt-b"], "GPT Old"))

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

        row = lambda slug, **kw: {"slug": slug, "visibility": "list", **kw}  # noqa: E731
        levels = [{"effort": e, "description": ""} for e in ("low", "medium", "ultra")] + ["junk"]
        (self.tmp / "codex" / "models_cache.json").write_text(json.dumps({"models": [
            row("gpt-a", default_reasoning_level="low", supported_reasoning_levels=levels), row("gpt-b", default_reasoning_level=7)]}))
        toml = self.tmp / "codex" / "config.toml"
        toml.write_text('model = "gpt-a"\n  [profiles.x]\n  model_reasoning_effort = "xhigh"\n')  # not a top-level key
        self.assertEqual(got("codex"), {"gpt-a": ("low", ["low", "medium"]), "gpt-b": (None, None)})  # the model's own default
        toml.write_text('[profiles.x]\nmodel_reasoning_effort = "xhigh"\n')  # a header on the first line
        self.assertEqual(got("codex")["gpt-a"][0], "low")
        toml.write_text('  model_reasoning_effort = "medium"\n')
        self.assertEqual(got("codex")["gpt-b"][0], "medium")
        toml.write_text("model = 'gpt-a'\nmodel_reasoning_effort = 'high'  # mine\n")  # config.toml beats it
        self.assertEqual(got("codex"), {"gpt-a": ("high", ["low", "medium"]), "gpt-b": ("high", None)})
        self.assertEqual(self.get_json("/api/models")["cli"]["codex"]["default"]["effort"], "high")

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

    def test_a_working_member_shows_its_draft_until_the_full_message(self):
        self.coteam("hire", "rita", "--role", "x", "--repo", str(self.repo))
        gate = self.tmp / "gate"
        self.env["FAKE_GATE"] = str(gate)
        self.coteam("say", "rita", "STREAM", COTEAM_MEMBER="lead")
        self.background_api()
        member = self.api_member
        self.wait_for(lambda: member()["draft"], "the draft")
        # the subagent's delta is left out, and the one right behind "lo" is throttled; ts says when it was written
        self.wait_for(lambda: (member()["draft"] or {}).get("text") == "Hello", "the draft with both written deltas")
        time.sleep(0.5)
        d = member()["draft"]
        self.assertEqual((d["text"], isinstance(d["ts"], str)), ("Hello", True))
        self.assertTrue((self.home / "logs" / "rita.draft.json").exists())
        # /api/log carries the draft too (the page draws from it alone): on the first load and the tail poll, not on Show older
        log = lambda q: json.loads(urllib.request.urlopen(f"http://127.0.0.1:{self.api_port}/api/log/rita?team=main&{q}").read())
        self.assertEqual(log("after=0")["draft"]["text"], "Hello")
        self.assertEqual(log("limit=200")["draft"]["text"], "Hello")
        self.assertNotIn("draft", log("limit=200&before=1"))
        gate.write_text("")  # the full message arrives: the draft is gone while the turn goes on
        # one request never shows the answer and its draft together: the draft file goes before the full message is logged, and is read after the entries
        snaps = []
        self.wait_for(lambda: snaps.append(log("after=0")) or any(e["kind"] == "msg" and e["text"].startswith("echo:") for e in snaps[-1]["entries"]), "the answer in /api/log")
        self.assertIsNone(snaps[-1]["draft"])
        self.assertTrue(all(s["draft"] is None for s in snaps if any(e["kind"] == "msg" and e["text"].startswith("echo:") for e in s["entries"])))
        self.wait_for(lambda: any(e["kind"] == "msg" and e["text"] == "echo: [from lead]\nSTREAM" for e in self.log("rita")), "the full message")
        self.assertFalse((self.home / "logs" / "rita.draft.json").exists())
        self.wait_idle("rita")
        self.assertIsNone(member()["draft"])
        # a file left behind (a crash, or a member's own writing) counts for nothing: not working, or not in shape
        for text in ('{"text": "old", "ts": "t"}', "{nope", '{"text": 3, "ts": "t"}'):
            (self.home / "logs" / "rita.draft.json").write_text(text)
            self.assertIsNone(member()["draft"])

    def test_a_working_member_counts_its_output_tokens(self):
        self.coteam("hire", "rita", "--role", "x", "--repo", str(self.repo))
        self.coteam("hire", "bob", "--role", "x", "--repo", str(self.repo), "--cli", "codex")
        gate = self.tmp / "gate"
        self.env["FAKE_GATE"] = str(gate)
        self.coteam("say", "rita", "TOKENS", COTEAM_MEMBER="lead")
        self.background_api()
        get = lambda q: json.loads(urllib.request.urlopen(f"http://127.0.0.1:{self.api_port}/api/{q}").read())
        count = lambda: self.api_member()["out_tokens"]
        # 640 (the first message's exact figure) + the one being written: 50 thinking (not its 400 characters too) + (400 + 40) / 4
        self.wait_for(lambda: count() == 800, "the count while working")
        overview = {m["name"]: m["out_tokens"] for m in get("overview")["teams"][0]["members"]}
        self.assertEqual(overview, {"lead": None, "rita": 800, "bob": None})
        f = self.home / "logs" / "rita.tokens.json"
        for bad in ('"750"', "true", "-1", "1.5", "9" * 100, "[" * 100, "{nope"):  # the member can write it
            f.write_text(bad)
            self.assertIsNone(count(), bad)
        f.write_text("800")
        pid = self.root / "teams" / ".run-main" / "rita.pid"
        saved = pid.read_text()
        pid.unlink()  # busy, but no CLI on record: a file left by an earlier crash must not show
        self.assertIsNone(count())
        pid.write_text(saved)
        gate.write_text("")
        self.wait_idle("rita")
        self.assertIsNone(count())
        self.assertFalse(f.exists())
        # Codex gives no live count, working or not
        gate.unlink()
        self.coteam("say", "bob", "TODOS", COTEAM_MEMBER="lead")  # the fake codex holds the turn
        bob = lambda: next(m for m in get("members?team=main") if m["name"] == "bob")
        self.wait_for(lambda: bob()["plan"], "bob working")
        (self.home / "logs" / "bob.tokens.json").write_text("5")  # a codex member has no count, whatever its file says
        self.assertEqual((bob()["busy"], bob()["out_tokens"]), (True, None))
        self.assertIsNone(next(m for m in get("overview")["teams"][0]["members"] if m["name"] == "bob")["out_tokens"])
        gate.write_text("")
        self.wait_idle("bob")

    def test_a_member_compacting_its_context_says_since_when(self):
        self.coteam("hire", "rita", "--role", "x", "--repo", str(self.repo))
        self.coteam("hire", "bob", "--role", "x", "--repo", str(self.repo), "--cli", "codex")
        gate = self.tmp / "gate"
        self.env["FAKE_GATE"] = str(gate)
        self.coteam("say", "rita", "/compact")  # from the human: the CLI gets the bare command
        self.background_api()
        get = lambda q: json.loads(urllib.request.urlopen(f"http://127.0.0.1:{self.api_port}/api/{q}").read())
        since = lambda: self.api_member()["compacting"]
        self.wait_for(since, "compaction started")
        started = since()
        self.assertRegex(started, r"^\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d\+00:00$")
        overview = {m["name"]: m["compacting"] for m in get("overview")["teams"][0]["members"]}
        self.assertEqual(overview, {"lead": None, "rita": started, "bob": None})
        f = self.home / "logs" / "rita.compacting.json"
        for bad in ("3", "true", "null", '"x' + "9" * 100 + '"', '"not a time"', '"-"', '"2026-99-99T99:99:99+00:00"', '"2026-12-11 22:26:24+00:00"', "[" * 100, "{nope"):  # the member can write it
            f.write_text(bad)
            self.assertIsNone(since(), bad)
        f.write_text(json.dumps(started))
        pid = self.root / "teams" / ".run-main" / "rita.pid"
        saved = pid.read_text()
        pid.unlink()  # busy, but no CLI on record: a file left by an earlier crash must not show
        self.assertIsNone(since())
        pid.write_text(saved)
        gate.write_text("")
        self.wait_idle("rita")
        self.assertIsNone(since())
        self.assertFalse(f.exists())
        self.assertTrue(any(e["kind"] == "event" and e["text"].startswith("context compacted (manual)") for e in self.log("rita")))
        # a file left behind by a crash counts for nothing once the member isn't working; Codex has none whatever its file says
        f.write_text(json.dumps(started))
        (self.home / "logs" / "bob.compacting.json").write_text(json.dumps(started))
        self.assertIsNone(since())
        gate.unlink()
        self.coteam("say", "bob", "TODOS", COTEAM_MEMBER="lead")
        bob = lambda: next(m for m in get("members?team=main") if m["name"] == "bob")
        self.wait_for(lambda: bob()["plan"], "bob working")
        self.assertEqual((bob()["busy"], bob()["compacting"]), (True, None))
        gate.write_text("")
        self.wait_idle("bob")
        # the next turn starts clean: no old file survives it
        self.env.pop("FAKE_GATE")
        self.coteam("say", "rita", "hello", COTEAM_MEMBER="lead")
        self.wait_idle("rita")
        self.assertFalse(f.exists())

    def test_a_bare_status_event_ends_compaction_while_the_turn_goes_on(self):
        self.coteam("hire", "rita", "--role", "x", "--repo", str(self.repo))
        gate, gate2 = self.tmp / "gate", self.tmp / "gate2"
        self.env.update(FAKE_GATE=str(gate), FAKE_GATE2=str(gate2), FAKE_BARE="1")  # {status: null} and no compact_result or boundary; the CLI stays alive
        self.coteam("say", "rita", "/compact")
        self.background_api()
        self.wait_for(lambda: self.api_member()["compacting"], "compaction started")
        gate.write_text("")
        self.wait_for(lambda: self.api_member()["compacting"] is None, "the bare status event")
        self.assertTrue(self.api_member()["busy"])  # the turn is still running
        gate2.write_text("")
        self.wait_idle("rita")

    def test_a_result_between_messages_keeps_the_token_count(self):
        self.coteam("hire", "rita", "--role", "x", "--repo", str(self.repo))
        gate = self.tmp / "gate"
        self.env["FAKE_GATE"] = str(gate)
        self.coteam("say", "rita", "TOKENS3", COTEAM_MEMBER="lead")
        self.background_api()
        # 640 + 160 (the second message) + the third's 80 thinking characters and 40 of text, / 4 each
        self.wait_for(lambda: self.api_member()["out_tokens"] == 830, "the count after a result")
        gate.write_text("")
        self.wait_idle("rita")

    def test_a_turn_with_streamed_messages_and_no_result_still_fails(self):
        self.coteam("hire", "rita", "--role", "x", "--repo", str(self.repo))
        self.coteam("say", "rita", "TOKENSDIE", COTEAM_MEMBER="lead")
        self.wait_for(lambda: any("(turn failed" in c["prompt"] for c in self.calls_list()), "the failure reply to the sender")
        self.wait_idle("rita")
        self.assertTrue(any(e["kind"] == "error" and e["text"].startswith("turn failed (exit 3)") for e in self.log("rita")), self.log("rita"))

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

    def test_a_bad_draft_file_never_fails_a_turn(self):
        # a folder where the draft goes (a member can plant one in logs/): no draft, but the turn, its answer and its end are fine
        self.coteam("hire", "rita", "--role", "x", "--repo", str(self.repo))
        (self.home / "logs" / "rita.draft.json").mkdir()
        (self.home / "logs" / "rita.draft.json" / "x").write_text("")  # not even an empty folder
        gate = self.tmp / "gate"
        gate.write_text("")
        self.env["FAKE_GATE"] = str(gate)
        self.coteam("say", "rita", "STREAM", COTEAM_MEMBER="lead")
        self.wait_idle("rita")
        log = self.log("rita")
        self.assertTrue(any(e["kind"] == "msg" and e["text"] == "echo: [from lead]\nSTREAM" for e in log))
        self.assertFalse(any(e["kind"] == "error" for e in log), log)
        self.assertTrue((self.home / "logs" / "rita.draft.json").is_dir())  # left alone

    def test_a_draft_is_bounded_and_only_shown_for_a_turn_with_a_cli(self):
        self.coteam("hire", "rita", "--role", "x", "--repo", str(self.repo))
        gate = self.tmp / "gate"
        self.env["FAKE_GATE"] = str(gate)
        self.coteam("say", "rita", "STREAM", COTEAM_MEMBER="lead")
        self.background_api()
        member = self.api_member
        self.wait_for(lambda: (member()["draft"] or {}).get("text") == "Hello", "the draft")
        time.sleep(0.5)  # the throttled delta is dropped: the turn writes nothing more until the gate opens
        f = self.home / "logs" / "rita.draft.json"
        good = json.dumps({"text": "x" * 30000, "ts": "t"})
        f.write_text(good)
        self.assertEqual(len(member()["draft"]["text"]), 20000)  # the tail
        for text in ("Привет " * 3000, "😀" * 20000):  # json.dumps writes 6 and 12 bytes a character: the file is far over 64 KiB, and still a draft
            f.write_text(json.dumps({"text": text, "ts": "t"}))
            self.assertEqual(member()["draft"]["text"], text[-20000:])
        for bad in (json.dumps({"text": "x" * 300000, "ts": "t"}),  # bigger than a turn writes: not read whole
                    "[" * 100000,  # nested deeper than the parser's stack
                    json.dumps({"text": "x", "ts": "t" * 100}), json.dumps({"text": "x", "ts": 5})):
            f.write_text(bad)
            self.assertIsNone(member()["draft"], bad[:30])
        f.write_text(good)
        pid = self.root / "teams" / ".run-main" / "rita.pid"
        saved = pid.read_text()
        pid.unlink()  # busy, but no CLI on record: a file left by an earlier crash must not show
        self.assertTrue(member()["busy"])
        self.assertIsNone(member()["draft"])
        pid.write_text(saved)
        self.assertIsNotNone(member()["draft"])
        gate.write_text("")
        self.wait_idle("rita")

    def test_a_draft_ends_with_its_message(self):
        # message_stop with no full text after it (the turn then fails): the draft is gone while the CLI is still running
        self.coteam("hire", "rita", "--role", "x", "--repo", str(self.repo))
        gate = self.tmp / "gate"
        self.env["FAKE_GATE"] = str(gate)
        self.coteam("say", "rita", "STREAMERR", COTEAM_MEMBER="lead")
        self.background_api()
        f = self.home / "logs" / "rita.draft.json"
        self.wait_for(lambda: self.api_member()["busy"] and self.log("rita"), "the turn")
        self.wait_for(lambda: gate.with_name("gate.reached").exists() and not f.exists(), "no draft after message_stop")
        time.sleep(0.3)  # the draft may still be in the pipe when the fake reaches its gate: it must not appear
        self.assertFalse(f.exists())
        self.assertIsNone(self.api_member()["draft"])
        gate.write_text("")
        self.wait_idle("rita")
        self.assertTrue(any(e["kind"] == "error" for e in self.log("rita")))

    def test_the_first_delta_is_drafted(self):
        self.coteam("hire", "rita", "--role", "x", "--repo", str(self.repo))
        gate = self.tmp / "gate"
        self.env["FAKE_GATE"] = str(gate)
        self.coteam("say", "rita", "STREAM1", COTEAM_MEMBER="lead")
        self.background_api()
        self.wait_for(lambda: (self.api_member()["draft"] or {}).get("text") == "Hel", "the first delta")
        leftovers = [p.name for p in (self.home / "logs").iterdir() if p.name.startswith("rita.draft")]
        self.assertEqual(leftovers, ["rita.draft.json"])  # written whole through a tmp file, which is renamed away
        self.assertNotIn("topic", json.loads((self.home / "logs" / "rita.draft.json").read_text()))
        gate.write_text("")
        self.wait_idle("rita")
        gate.unlink()
        a = self.new_topic(member="rita")
        self.assertEqual(self.post("/api/say", {"name": "rita", "text": "STREAM1", "topic": a})[0], 200)
        self.wait_for(lambda: (self.api_member()["draft"] or {}).get("text") == "Hel", "the delta in a topic")
        self.assertEqual(json.loads((self.home / "logs" / "rita.draft.json").read_text())["topic"], a)
        self.assertEqual(self.get_api(f"/api/log/rita?topic={a}")["draft"]["text"], "Hel")
        gate.write_text("")
        self.wait_idle("rita")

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

    def test_teams(self):
        self.coteam("--team", "web", "ls", ok=False)  # a typo doesn't create a team
        self.coteam("new-team", "web")
        self.coteam("new-team", "web", ok=False)
        self.assertEqual(self.coteam("teams").stdout.split(), ["main", "web"])
        self.assertIn("pick one with --team (teams: main, web)", self.coteam("ls", ok=False).stderr)  # two teams: name one
        self.coteam("--team", "main", "hire", "rita", "--role", "main rita", "--repo", str(self.repo))
        self.coteam("--team", "web", "hire", "rita", "--role", "web rita", "--repo", str(self.repo))
        branches = subprocess.run(["git", "-C", str(self.repo), "branch", "--format=%(refname:short)"],
                                  capture_output=True, text=True).stdout.split()
        self.assertEqual(sorted(branches)[:2], ["coteam-main/rita", "coteam-web/rita"])
        web = self.root / "teams" / "web"
        self.assertTrue((web / "worktrees" / "rita" / ".git").exists())
        self.assertIn("web rita", self.coteam("--team", "web", "ls").stdout)
        self.assertIn("main rita", self.coteam("ls", COTEAM_TEAM="main").stdout)

        # a web member messaging lead reaches web's lead, and the reply comes back inside team web
        self.coteam("say", "lead", "ping", COTEAM_MEMBER="rita", COTEAM_TEAM="web")
        self.wait_for(lambda: len(self.calls_list()) == 2, "web lead's turn and rita's reply turn")
        lead_call, reply_call = self.calls_list()
        self.assertEqual(Path(lead_call["cwd"]).resolve(), web.resolve())
        self.assertIn("member of team web", lead_call["argv"][lead_call["argv"].index("--append-system-prompt") + 1])
        self.assertIn("`Needs you:`", lead_call["argv"][lead_call["argv"].index("--append-system-prompt") + 1])
        lead_system = lead_call["argv"][lead_call["argv"].index("--append-system-prompt") + 1]
        self.assertIn(">\nNow: <what is going on now>\nNeeds you: <what only the human can unblock, or none>\nOpen: <", lead_system)
        self.assertNotIn("then short notes", lead_system)  # one status rule for the lead, not two
        self.assertIn("coteam effort <name> <level>", lead_call["argv"][lead_call["argv"].index("--append-system-prompt") + 1])
        self.assertIn("Don't wait inside your turn", lead_call["argv"][lead_call["argv"].index("--append-system-prompt") + 1])
        self.assertEqual(Path(reply_call["cwd"]).resolve(), (web / "worktrees" / "rita").resolve())
        self.assertFalse((self.home / "logs" / "lead.jsonl").read_text().count("ping"))

        self.wait_idle("rita", web)
        self.assertIn("coteam-web/rita kept", self.coteam("--team", "web", "fire", "rita").stdout)
        self.assertIn("rita", self.coteam("--team", "main", "ls").stdout)

        # archive: everyone is fired, the team leaves the list, its files and branches stay
        self.coteam("--team", "web", "hire", "sam", "--role", "x", "--repo", str(self.repo))
        (web / "worktrees" / "sam" / "wip.txt").write_text("uncommitted")
        self.coteam("disband", "web", ok=False)  # the old command is gone
        out = self.coteam("archive", "web").stdout
        self.assertIn("sam: worktree kept", out)  # git won't drop uncommitted work
        self.assertTrue((web / "worktrees" / "sam" / "wip.txt").exists())
        self.assertEqual(self.coteam("teams").stdout.split(), ["main"])
        roster = json.loads((web / "roster.json").read_text())
        self.assertEqual({n: m["state"] for n, m in roster.items()}, {"lead": "fired", "rita": "fired", "sam": "fired"})
        self.assertTrue((web / "logs" / "lead.jsonl").exists())
        self.assertIn("web is archived; restore it", self.coteam("new-team", "web", ok=False).stderr)
        self.coteam("archive", "web", ok=False)
        self.assertIn("archived and read-only", self.coteam("--team", "web", "hire", "x", "--role", "x", ok=False).stderr)
        self.assertIn("archived and read-only", self.coteam("--team", "web", "say", "lead", "hi", ok=False).stderr)

        # restore: a fresh lead (new session), the others stay fired
        old_session = roster["lead"]["session_id"]
        lead_log = web / "logs" / "lead.jsonl"
        lead_log.rename(web / "lead.jsonl.bak")
        lead_log.mkdir()  # the hire's log append fails after the roster already has the new lead
        self.coteam("restore", "web", ok=False)
        lead_log.rmdir()
        (web / "lead.jsonl.bak").rename(lead_log)
        self.coteam("restore", "web")  # the retry keeps that lead and clears the mark
        self.coteam("restore", "web", ok=False)  # not archived any more
        roster = json.loads((web / "roster.json").read_text())
        self.assertEqual({n: m["state"] for n, m in roster.items()}, {"lead": "active", "rita": "fired", "sam": "fired"})
        self.assertNotEqual(roster["lead"]["session_id"], old_session)
        self.assertNotIn("archived", json.loads((web / "team.json").read_text()))
        self.assertEqual(self.coteam("teams").stdout.split(), ["main", "web"])

        # a team disbanded by older code ('disbanded' in team.json) reads as archived and restores the same way
        self.coteam("archive", "web")
        info = json.loads((web / "team.json").read_text())
        info["disbanded"] = info.pop("archived")
        (web / "team.json").write_text(json.dumps(info))
        self.coteam("new-team", "web", ok=False)
        self.coteam("--team", "web", "ls", ok=False)
        self.coteam("restore", "web")
        self.assertNotIn("disbanded", json.loads((web / "team.json").read_text()))
        self.assertIn("lead", self.coteam("--team", "web", "ls").stdout)

        # main is a team like any other
        self.coteam("archive", "main")
        self.assertEqual(self.coteam("teams").stdout.split(), ["web"])
        self.coteam("new-team", "main", ok=False)

    def test_team_ids_may_start_with_a_digit_member_names_may_not(self):
        self.coteam("new-team", "1plus1 web-app")
        self.assertIn("1plus1-web-app", self.coteam("teams").stdout)
        self.coteam("--team", "1plus1 web-app", "hire", "bob", "--role", "x")
        self.assertIn("bob", self.coteam("--team", "1plus1-web-app", "ls").stdout)
        self.coteam("new-team", "2024")  # digits only is fine
        bad = self.coteam("--team", "1plus1-web-app", "hire", "1bob", "--role", "x", ok=False).stderr
        self.assertIn("starting with a letter", bad)
        self.assertNotIn("starting with a letter", self.coteam("new-team", "-x", ok=False).stderr)
        with socket.socket() as s:
            s.bind(("127.0.0.1", 0))
            port = s.getsockname()[1]
        server = subprocess.Popen([sys.executable, str(COTEAM), "ui", "--port", str(port)], env=self.env, stdout=subprocess.PIPE, text=True)
        self.addCleanup(server.kill)
        server.stdout.readline()
        with urllib.request.urlopen(f"http://127.0.0.1:{port}/api/members?team=1plus1-web-app") as r:
            self.assertIn("bob", [m["name"] for m in json.loads(r.read())])

    def test_display_names(self):
        self.coteam("new-team", "Web team")
        self.assertIn("web-team             Web team", self.coteam("teams").stdout)
        self.coteam("--team", "Web team", "hire", "Jane Doe", "--role", "Frontend work")
        self.coteam("--team", "web-team", "hire", "jane_doe", "--role", "x", ok=False)  # same id
        self.assertRegex(self.coteam("--team", "web-team", "ls").stdout, r"jane-doe +Jane Doe")
        self.coteam("--team", "web-team", "say", "Jane Doe", "hello")
        self.wait_for(lambda: len(self.calls_list()) == 1, "jane's turn")
        call = self.calls_list()[0]
        self.assertIn("You are Jane Doe (`coteam` name: jane-doe)",
                      call["argv"][call["argv"].index("--append-system-prompt") + 1])
        self.coteam("hire", "Bad/Name", "--role", "x", ok=False)

    @unittest.skipUnless(shutil.which("node"), "needs node")
    def test_page_permanent_is_a_labelled_lock_not_a_word(self):
        src = page_text()
        at = src.index("const lineIcon")
        js = """const document = { createElementNS: (ns, tag) => ({ tag, a: {}, kids: [], setAttribute(k, v) { this.a[k] = v; }, append(k) { this.kids.push(k); } }) };
const h = (tag, a, ...kids) => ({ tag, a, kids });
""" + src[at:src.index("\n}", src.index("function permTag")) + 2] + """
console.log(JSON.stringify([permTag({}), permTag({ permanent: true })]));"""
        none, tag = json.loads(subprocess.run(["node", "-e", js], capture_output=True, text=True, check=True).stdout)
        self.assertEqual(none, "")
        self.assertEqual((tag["a"]["role"], tag["a"]["title"], tag["a"]["aria-label"]), ("img",) + ("Permanent: can't be fired without --force",) * 2)
        self.assertEqual([k["tag"] for k in tag["kids"]], ["svg"])  # no text: the word cut the tree row
        short = re.search(r"#tree \.m \.nm\.short \{([^}]*)\}", (ROOT / "app.css").read_text()).group(1)
        self.assertEqual(short.strip(), "min-width: 0;")  # flex: none would push a busy row's badge out of the tree

    def test_permanent(self):
        roster = lambda: json.loads((self.home / "roster.json").read_text())  # noqa: E731
        self.coteam("hire", "qa", "--role", "x", "--permanent")
        self.coteam("hire", "tmp", "--role", "x")
        rows = {r.split()[0]: r for r in self.coteam("ls").stdout.splitlines()}
        self.assertEqual((rows["qa"].index("permanent"), "permanent" in rows["tmp"]), (rows["lead"].index("idle") + 6, False))  # own aligned column
        self.assertIn("permanent", self.coteam("fire", "qa", ok=False).stderr)
        self.assertEqual(roster()["qa"]["state"], "active")
        self.coteam("permanent", "tmp", "on")
        self.coteam("fire", "tmp", ok=False)
        self.coteam("fire", "tmp", "--force")
        self.coteam("permanent", "qa", "off")
        self.coteam("fire", "qa")
        self.assertEqual(roster()["qa"]["state"], "fired")

    def test_schedules(self):
        from datetime import datetime
        mod = load_coteam("coteam_sched")
        mod.core.ROOT = self.root
        mod.use_team("main")
        patch = unittest.mock.patch.dict(os.environ, self.env)  # the drainers it starts need the fake CLIs
        patch.start()
        os.environ.pop("CODEX_SANDBOX", None)  # it suppresses drainers
        self.addCleanup(patch.stop)
        # validation: member, time, days, text
        self.coteam("schedule", "add", "ghost", "--at", "09:00", "hi", ok=False)
        for bad in ("9:00", "24:00", "09:60", "noon"):
            self.coteam("schedule", "add", "lead", "--at", bad, "hi", ok=False)
        self.coteam("schedule", "add", "lead", "--at", "09:00", "--days", "someday", "hi", ok=False)
        self.coteam("schedule", "add", "lead", "--at", "09:00", "  ", ok=False)
        self.coteam("schedule", "rm", "nope", ok=False)
        sid = self.coteam("schedule", "add", "lead", "--at", "09:00", "--days", "mon-fri", "check", "Sentry").stdout.split()[1].rstrip(":")
        self.assertIn("check Sentry", self.coteam("schedule", "ls").stdout)
        sc = {**mod.schedules()[0], "last": None}  # the CLI added it at the real time of day
        mon, sat = datetime(2026, 11, 9, 8, 59), datetime(2026, 11, 14, 10, 0)  # 2026-11-09 is a Monday
        self.assertFalse(mod.schedule_due(sc, mon))  # too early
        self.assertTrue(mod.schedule_due(sc, mon.replace(hour=9, minute=0)))
        self.assertTrue(mod.schedule_due(sc, mon.replace(hour=17)))  # catch-up later the same day
        self.assertFalse(mod.schedule_due(sc, sat))  # not a listed day
        self.assertFalse(mod.schedule_due({**sc, "last": "2026-11-09"}, mon.replace(hour=17)))  # already ran today
        self.assertTrue(mod.schedule_due({**sc, "last": "2026-11-06"}, mon.replace(hour=17)))  # earlier days aren't replayed, just today runs
        self.assertEqual(mod.check_days("sat-mon,wed"), {5, 6, 0, 2})
        # added after its time today: it waits for the next listed day instead of firing at once
        late = mod.schedule_add("lead", "09:00", "mon-fri", "late", mon.replace(hour=15))
        early = mod.schedule_add("lead", "09:00", "mon-fri", "early", mon)
        wkend = mod.schedule_add("lead", "09:00", "mon-fri", "weekend", sat)
        last = {x["id"]: x["last"] for x in mod.schedules()}
        self.assertEqual((last[late], last[early], last[wkend]), ("2026-11-09", None, None))
        for x in (late, early, wkend):
            mod.schedule_rm(x)
        # end to end: delivered once, even if checked again; an archived team is skipped
        self.coteam("new-team", "other")
        self.coteam("--team", "other", "schedule", "add", "lead", "--at", "00:00", "other team")
        mod.run_schedules(mon.replace(hour=9, minute=1))
        mod.run_schedules(mon.replace(hour=9, minute=2))
        self.wait_for(lambda: len(self.calls_list()) == 2, "both teams' turns")
        time.sleep(0.5)
        self.assertEqual(len(self.calls_list()), 2)
        self.assertEqual([e["text"] for e in self.log("lead") if e["from"] == "you"], ["[schedule] check Sentry"])
        self.assertEqual(json.loads((self.root / "automations.json").read_text())[0]["last"], "2026-11-09")
        # archived teams don't run
        self.coteam("--team", "other", "schedule", "add", "lead", "--at", "00:00", "later")
        self.wait_idle("lead", self.root / "teams" / "other")
        self.coteam("archive", "other")
        n = len(self.calls_list())
        mod.run_schedules(datetime(2026, 11, 10, 12, 0))
        self.wait_for(lambda: len(self.calls_list()) > n, "main's turn on the next day")
        time.sleep(0.5)
        self.assertEqual(len(self.calls_list()), n + 1)
        self.coteam("schedule", "rm", sid)
        self.assertNotIn(sid, self.coteam("schedule", "ls").stdout)

    def test_schedule_pause(self):
        from datetime import datetime
        mod = load_coteam("coteam_pause")
        mod.core.ROOT = self.root
        mod.use_team("main")
        mon = datetime(2026, 11, 9, 8, 0)  # a Monday
        sid = mod.schedule_add("lead", "09:00", "mon,tue", "ping", mon)
        self.assertFalse(mod.schedules()[0]["paused"])
        self.coteam("schedule", "pause", sid)
        self.assertIn("PAUSED", self.coteam("schedule", "ls").stdout)
        n = len(self.calls_list())
        mod.run_schedules(mon.replace(hour=9, minute=5))  # paused: nothing sent, nothing marked
        self.assertIsNone(mod.schedules()[0]["last"])
        self.assertEqual(len(self.calls_list()), n)
        mod.schedule_pause(sid, False, mon.replace(hour=12))  # resumed after today's time: today counts as done
        sc = mod.schedules()[0]
        self.assertEqual((sc["paused"], sc["last"]), (False, "2026-11-09"))
        self.assertNotIn("PAUSED", self.coteam("schedule", "ls").stdout)
        self.assertFalse(mod.schedule_due(sc, mon.replace(hour=13)))
        self.assertTrue(mod.schedule_due(sc, datetime(2026, 11, 10, 9, 0)))  # next listed day runs
        # resumed before its time: still due today
        mod.schedule_pause(sid, True)
        mod.schedule_pause(sid, False, datetime(2026, 11, 10, 8, 0))
        self.assertTrue(mod.schedule_due(mod.schedules()[0], datetime(2026, 11, 10, 9, 0)))
        # resuming one that isn't paused changes nothing: a pending late run stays pending
        mod.edit_schedules(lambda lst: lst[0].update(last=None))
        mod.schedule_pause(sid, False, datetime(2026, 11, 11, 12, 0))
        self.assertIsNone(mod.schedules()[0]["last"])
        mod.schedule_pause(sid, True)
        # API validation (the server stays quiet: it checks schedules only once a minute, and this one is paused)
        self.background_api()
        self.assertEqual(self.post("/api/schedule-pause", {"id": sid, "paused": True}), (200, {"ok": True}))
        self.assertIs(self.get_json("/api/schedules?team=main")[0]["paused"], True)
        for body in ({"id": "nope", "paused": True}, {"id": sid, "paused": "yes"}, {"id": sid}):
            self.assertEqual(self.post("/api/schedule-pause", body)[0], 400)
        self.assertIs(self.get_json("/api/schedules?team=main")[0]["paused"], True)
        self.coteam("schedule", "pause", "nope", ok=False)
        self.coteam("schedule", "resume", sid)
        self.assertIs(self.get_json("/api/schedules?team=main")[0]["paused"], False)
        mod.schedule_rm(sid)

    def test_schedule_run(self):
        mod = load_coteam("coteam_srun")
        mod.core.ROOT = self.root
        mod.use_team("main")
        self.coteam("hire", "rita", "--role", "r")
        sid, gone = mod.schedule_add("lead", "09:00", "daily", "ping"), mod.schedule_add("rita", "09:00", "daily", "x")
        mod.edit_schedules(lambda lst: lst[0].update(last="2026-01-01", paused=True))
        self.background_api()
        sent = lambda: [c for c in self.calls_list() if c["member"] == "lead" and "[schedule] ping" in json.dumps(c)]  # rita's turn quotes it too
        self.assertEqual(self.post("/api/schedule-run", {"id": sid}), (200, {"ok": True, "to": "lead", "started": True, "team": "main"}))
        self.wait_for(lambda: len(sent()) == 1, "the run")
        self.assertEqual([e for e in self.log("lead") if "[schedule] ping" in e.get("text", "")][0]["from"], "you")
        self.assertIn("sent to lead", self.coteam("schedule", "run", sid).stdout)
        self.wait_for(lambda: len(sent()) == 2, "the CLI run")
        self.assertEqual((mod.schedules()[0]["last"], mod.schedules()[0]["paused"]), ("2026-01-01", True))
        # run by a member: sent as that member, so the answer goes back to them and not to the human
        with unittest.mock.patch.dict(self.env, {"COTEAM_MEMBER": "rita"}):
            self.coteam("schedule", "run", sid)
        self.wait_for(lambda: len(sent()) == 3, "rita's run")
        self.assertEqual([e["from"] for e in self.log("lead") if e.get("incoming") and "[schedule] ping" in e["text"]][-1], "rita")
        self.wait_for(lambda: any(e.get("incoming") and e["from"] == "lead" for e in self.log("rita")), "the answer back to rita")
        self.wait_idle("rita")  # that answer is a turn of rita's: fire below refuses a working member
        self.wait_idle("lead")  # and a drainer still up would pop the message queued below
        # no drainer starts: queued, said so, and team.json untouched
        before = (self.home / "team.json").read_text()
        with unittest.mock.patch.object(mod.messages, "kick", side_effect=OSError("no fork")):
            self.assertEqual(mod.schedule_run(sid, "you"), ("lead", False))
        self.assertEqual((self.home / "team.json").read_text(), before)
        self.assertIn("[schedule] ping", (self.home / "queue" / "lead.jsonl").read_text())
        self.coteam("fire", "rita")
        for bad, why in (("nope", "no schedule nope"), (gone, "no active member named rita")):
            status, body = self.post("/api/schedule-run", {"id": bad})
            self.assertEqual((status, body["error"]), (400, why))
        self.coteam("schedule", "run", "nope", ok=False)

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

    SILERO = {"speak": {"timeout": 60, "wait": 10, "reply": "audio/wav"}, "voices": {"timeout": 5}}

    def test_silero_program(self):
        fake, model = self.tmp / "python", self.tmp / "ru.pt"
        fake.write_text(f"#!{sys.executable}\n" + r'''
import json, os, sys, time
a = sys.argv[1:]
lines = sys.stdin.buffer.read().decode().split("\n")
with open(__file__ + ".log", "a") as f:
    f.write(json.dumps([a, lines]) + "\n")
while any("держу" in x for x in lines) and not os.path.exists(__file__ + ".go"):
    time.sleep(0.02)
if any("фейл" in x for x in lines):
    sys.exit(1)
if any("пусто" in x for x in lines):  # exits 0 with no frames: a header alone, as the real script would write
    with __import__("wave").open(a[-1], "wb") as w:
        w.setparams((1, 2, 48000, 0, "NONE", ""))
    sys.exit(0)
open(a[-1], "wb").write(b"" if any("ничего" in x for x in lines) else ("RIFF " + " / ".join(lines) + " " * 44).encode())
''')
        fake.chmod(0o755)
        model.write_bytes(b"m")
        d = self.program("silero", "spoken-summaries", self.SILERO, {"python": str(fake)})  # no model yet

        def speak(voice, text):
            code, ctype, body = self.call("speak", {"voice": voice, "text": text}, "silero")
            return code, ctype, body.decode() if code == 200 else json.loads(body)["error"]

        voices = lambda: json.loads(self.call("voices", {}, "silero")[2])
        self.assertEqual((voices(), speak("Silero xenia", "привет")[2]), ([], "no such voice"))
        self.assertEqual(self.web("/api/plugin", {"id": "silero", "on": True, "settings": {"python": str(fake), "model": str(model)}})[0], 200)
        self.assertEqual(voices(), [{"name": f"Silero {v}", "lang": "ru_RU"} for v in ("xenia", "baya", "aidar", "kseniya")])
        self.web("/api/plugin", {"id": "silero", "on": True, "settings": {"python": str(model), "model": str(model)}})  # not executable
        self.assertEqual(voices(), [])
        self.web("/api/plugin", {"id": "silero", "on": True, "settings": {"python": str(fake), "model": str(model)}})

        said = "Ветка front готова. Тестов 380!\nДальше?"
        code, kind, audio = speak("Silero baya", said)
        self.assertEqual((code, kind, audio.rstrip()), (200, "audio/wav", "RIFF ветка фронт готова. / тестов триста восемьдесят! / дальше?"))
        args, lines = json.loads(Path(f"{fake}.log").read_text())
        self.assertEqual(args[:2], ["-I", "-c"])
        self.assertIn('load_pickle("tts_models", "model")', args[2])
        compile(args[2], "silero", "exec")  # the real run needs torch, so only its syntax is checked here
        self.assertEqual(args[3:5], [str(model), "baya"])
        self.assertEqual(lines, ["ветка фронт готова.", "тестов триста восемьдесят!", "дальше?"])
        self.assertFalse(os.path.exists(os.path.dirname(args[5])))  # the temp folder is gone
        for voice, bad, why in [("Silero nobody", "да", "no such voice"), ("Silero xenia", "... — !", "nothing to say"),
                                ("Silero xenia", "д" * 1001, "1 to 1000"), ("Silero xenia", "   ", "1 to 1000"), ("Silero xenia", "фейл", "silero failed: CalledProcessError"),
                                ("Silero xenia", "пусто", "silero wrote no audio"), ("Silero xenia", "ничего", "silero wrote no audio"),
                                (None, "да", "no such voice"), ("Silero xenia", 5, "1 to 1000")]:
            code, _, error = speak(voice, bad)
            self.assertEqual(code, 400, (voice, bad))
            self.assertIn(why, error)
        self.assertEqual(self.call("nothing", {}, "silero")[0], 400)  # a call the manifest doesn't have

        # a render holds up nobody else, and only one runs at a time (a second gives up as busy after the manifest's wait)
        (d / "plugin.json").write_text(json.dumps({"api": 1, "settings": [{"key": "python", "type": "file"}, {"key": "model", "type": "file"}],
                                                    "calls": {**self.SILERO, "speak": {**self.SILERO["speak"], "wait": 0.3}}}))
        rendered = lambda: len(Path(f"{fake}.log").read_text().splitlines())
        before, held = rendered(), []
        t = threading.Thread(target=lambda: held.append(speak("Silero xenia", "держу")[0]))
        t.start()
        self.wait_for(lambda: rendered() == before + 1, "the render")
        with urllib.request.urlopen(f"http://127.0.0.1:{self.api_port}/api/overview", timeout=5) as r:
            self.assertEqual(r.status, 200)
        code, _, error = speak("Silero xenia", "да")
        self.assertEqual((code, error[:5]), (400, "busy:"), error)
        self.assertEqual((held, rendered()), ([], before + 1))
        Path(f"{fake}.go").touch()
        t.join(10)
        self.assertEqual((held, speak("Silero xenia", "да")[0]), ([200], 200))  # and the lock was let go

    def test_silero_text(self):
        mod = self.program_module("spoken-summaries")
        for digits, words in [("0", "ноль"), ("7", "семь"), ("12", "двенадцать"), ("40", "сорок"), ("101", "сто один"), ("380", "триста восемьдесят"),
                              ("1000", "одна тысяча"), ("2002", "две тысячи два"), ("11000", "одиннадцать тысяч"), ("21000", "двадцать одна тысяча"),
                              ("1000000", "один миллион"), ("5000300", "пять миллионов триста"), ("3000000021", "три миллиарда двадцать один"),
                              ("007", "ноль ноль семь"), ("1" * 13, " ".join(["один"] * 13))]:
            self.assertEqual(mod.number_words(digits), words, digits)
        for text, lines in [("Front, back-whisper: README.", ["фронт, бак-виспер: ридме."]),
                            ("Team lead, C++ и v5.", ["тим лид, к плюс плюс и в пять."]),
                            ("Коммит 38b6cd8.", ["коммит тридцать восемь б шесть кд восемь."]),
                            ("Версия 3.9, доля 0,5 — snake_case", ["версия три точка девять, доля ноль запятая пять — снаке касе"]),
                            ("Да.Нет. ... 🙂 !", ["да.нет."]), ("", []),
                            ("Их 1 000, 12 500 и 3 000 000.", ["их одна тысяча, двенадцать тысяч пятьсот и три миллиона."]),
                            ("В 2026 100 раз, 5 10.", ["в две тысячи двадцать шесть сто раз, пять десять."]),
                            ("-25%, (−3) и 2,5 %", ["минус двадцать пять процентов, (минус три ) и два запятая пять процентов"]),
                            ("v5-6, 2-3 - 4", ["в пять - шесть, два - три - четыре"])]:
            self.assertEqual(mod.silero_chunks(text), lines, text)
        long = mod.silero_chunks("слово " * 200 + "а" * 700 + ". Всё")
        self.assertTrue(all(len(x) <= mod.CHUNK for x in long), [len(x) for x in long])
        self.assertEqual("".join(long).replace(" ", ""), "слово" * 200 + "а" * 700 + ".всё")

    def test_old_tool_settings_in_config_json_are_ignored(self):
        # an older version's whisper and silero paths: read as unset, and the first save drops them
        (self.root / "config.json").write_text(json.dumps({"whisper": {"bin": "./w", "model": "ggml.bin"}, "silero": {"python": "/v/p"}, "awake": "on"}))
        self.background_api()
        conf = self.get_json("/api/config")
        self.assertEqual(conf["awake"], "on")
        self.assertNotIn("whisper", conf)
        self.assertNotIn("silero", conf)
        self.assertEqual(self.post("/api/config", {"terminal": "iTerm"})[0], 200)
        saved = json.loads((self.root / "config.json").read_text())
        self.assertEqual((saved.get("terminal"), "whisper" in saved, "silero" in saved), ("iTerm", False, False))
        unknown = self.web("/api/nothing-here", {})
        for gone in ("/api/speak", "/api/transcribe"):
            self.assertEqual(self.web(gone, {})[0::2], unknown[0::2], gone)  # the same answer as for any route that isn't there
        self.assertEqual(self.web("/api/voices")[0], self.web("/api/nothing-here")[0])

    WHISPER = {"transcribe": {"timeout": 60, "wait": 0}}

    def test_whisper_program(self):
        fake, model = self.tmp / "whisper", self.tmp / "ggml.bin"
        fake.write_text(f"#!{sys.executable}\n" + r'''
import json, os, sys, time
a = sys.argv[1:]
wav = a[a.index("-f") + 1]
prompt = a[a.index("--prompt") + 1] if "--prompt" in a else ""
with open(__file__ + ".log", "a") as f:
    f.write(json.dumps([a, open(wav, "rb").read().decode("latin-1")]) + "\n")
if "FAIL" in prompt:
    sys.exit(3)
while "HOLD" in prompt and not os.path.exists(__file__ + ".go"):
    time.sleep(0.02)
sys.stdout.buffer.write((prompt[4:] if prompt.startswith("SAY:") else "\n  Привет, \n\n мир.  \n").encode())
''')
        fake.chmod(0o755)
        model.write_bytes(b"m")
        bin_dir = self.tmp / "bin"
        bin_dir.mkdir()
        (bin_dir / "whisper-cli").symlink_to(fake)
        self.env.update(PATH=f"{bin_dir}{os.pathsep}{os.environ['PATH']}")  # before the server starts
        self.program("whisper", "voice-input", self.WHISPER, {"bin": str(fake)})  # no model yet
        wav = b"RIFF\x04\0\0\0WAVEdata"
        b64 = lambda data: base64.b64encode(data).decode()

        def ask(**kw):
            code, _, body = self.call("transcribe", {"audio": b64(wav), "lang": "ru-RU", **kw}, "whisper")
            return code, json.loads(body)

        self.assertEqual(ask(), (400, {"error": "whisper is not set up: see Settings"}))
        self.assertEqual(self.web("/api/plugin", {"id": "whisper", "on": True, "settings": {"bin": str(fake), "model": str(model)}})[0], 200)
        ran = lambda: [json.loads(x) for x in Path(f"{fake}.log").read_text().splitlines()] if Path(f"{fake}.log").exists() else []
        prompt = "-h coteam, саннет"
        self.assertEqual(ask(prompt=prompt), (200, {"text": "Привет, мир."}))
        args, heard = ran()[-1]
        f = args[-1]
        self.assertEqual(args, ["-m", str(model), "-l", "ru", "-nt", "-np", "--prompt", prompt, "-f", f])
        self.assertEqual(heard.encode("latin-1"), wav)
        self.assertFalse(os.path.exists(os.path.dirname(f)))  # the temp folder is gone
        for kw in ({}, {"prompt": ""}, {"prompt": None}, {"lang": "EN"}):
            self.assertEqual(ask(**kw)[0], 200, kw)
            self.assertNotIn("--prompt", ran()[-1][0])
        self.assertEqual(ran()[-1][0][3], "en")
        self.assertEqual(ask(prompt="x" * 500)[0], 200)
        for printed, text in ((" [BLANK_AUDIO]\n", ""), ("[Music]\n (музыка) \n[ Silence ]", ""),  # non-speech markers are dropped
                              ("[Music] Привет (смех) мир [BLANK_AUDIO]", "Привет мир"), ("f(x), a[0] и (не закрыто", "f(x), a[0] и (не закрыто")):
            self.assertEqual(ask(prompt="SAY:" + printed), (200, {"text": text}), printed)
        before = len(ran())
        for kw, why in [({"audio": "not base64!"}, "base64"), ({"audio": None}, "base64"), ({"audio": 7}, "base64"), ({"audio": "ёё"}, "base64"),
                        ({"audio": ""}, "WAV"), ({"audio": b64(b"OggS" + wav[4:])}, "WAV"), ({"audio": b64(b"RIFF\x04\0\0\0AVI data")}, "WAV"),
                        ({"lang": None}, "lang"), ({"lang": ""}, "lang"), ({"lang": "r"}, "lang"), ({"lang": "-ru"}, "lang"), ({"lang": "ru_RU"}, "lang"),
                        ({"prompt": "x" * 501}, "prompt"), ({"prompt": 7}, "prompt"), ({"prompt": "a\0b"}, "null")]:
            code, body = ask(**kw)
            self.assertEqual(code, 400, kw)
            self.assertIn(why, body["error"])
        self.assertEqual(len(ran()), before)  # nothing of these reached whisper
        self.assertEqual(ask(prompt="FAIL"), (400, {"error": "whisper failed: CalledProcessError"}))
        # a bin that isn't there, or a model that isn't a file: not set up
        for settings in ({"bin": "/nonexistent/whisper-cli", "model": str(model)}, {"bin": str(fake), "model": str(self.tmp)}):
            self.web("/api/plugin", {"id": "whisper", "on": True, "settings": settings})
            self.assertEqual(ask(), (400, {"error": "whisper is not set up: see Settings"}), settings)
        self.assertEqual(self.web("/api/plugin", {"id": "whisper", "on": True, "settings": {"bin": str(fake), "model": str(model)}})[0], 200)
        # no bin: whisper-cli from the PATH coteam gives the program (the server started with it)
        self.web("/api/plugin", {"id": "whisper", "on": True, "settings": {"bin": "", "model": str(model)}})
        self.assertEqual(ask(prompt="SAY:from PATH"), (200, {"text": "from PATH"}))
        self.assertEqual(self.web("/api/plugin", {"id": "whisper", "on": True, "settings": {"bin": str(fake), "model": str(model)}})[0], 200)
        # over the request limit: refused unread
        conn = http.client.HTTPConnection("127.0.0.1", self.api_port, timeout=5)
        self.addCleanup(conn.close)
        conn.putrequest("POST", "/api/plugin-call")
        conn.putheader("Content-Type", "application/json")
        conn.putheader("Content-Length", str(40 * 2**20))
        conn.endheaders()
        self.assertEqual(conn.getresponse().status, 413)

        # a run holds up nobody else, and a second one is refused at once rather than queued
        before, got = len(ran()), []
        held = threading.Thread(target=lambda: got.append(ask(prompt="HOLD")[0]))
        held.start()
        self.wait_for(lambda: len(ran()) == before + 1, "the first run")
        start = time.monotonic()
        code, body = ask()
        self.assertEqual((code, body["error"][:5]), (400, "busy:"))
        self.assertLess(time.monotonic() - start, 5)
        with urllib.request.urlopen(f"http://127.0.0.1:{self.api_port}/api/overview", timeout=5) as r:
            self.assertEqual(r.status, 200)
        self.assertEqual((got, len(ran())), ([], before + 1))
        Path(f"{fake}.go").touch()
        held.join(10)
        self.assertEqual((got, ask()[0]), ([200], 200))  # and the lock was let go

    def test_the_programs_answer_odd_input_with_one_line(self):
        model = self.tmp / "ggml.bin"
        model.write_bytes(b"m")
        audio = base64.b64encode(b"RIFF\x04\0\0\0WAVEdata").decode()
        run = lambda prog, call, text: subprocess.run([sys.executable, "-I", str(ROOT / "plugins" / prog / "server.py"), call], input=text.encode("utf-8", "surrogatepass"),
                                                      capture_output=True, timeout=30)
        for prog, call, settings, args in (("spoken-summaries", "speak", {"python": ["x"], "model": str(model)}, {"voice": "Silero xenia", "text": "да"}),
                                           ("spoken-summaries", "voices", {"python": 5}, {}), ("voice-input", "transcribe", {"bin": ["x"], "model": str(model)}, {}),
                                           ("voice-input", "transcribe", {"model": 5}, {}),
                                           ("voice-input", "transcribe", {"bin": sys.executable, "model": str(model)}, {"audio": audio, "lang": "ru-RU", "prompt": "a\ud800b"}),
                                           ("voice-input", "transcribe", {"bin": sys.executable, "model": str(model)}, {"audio": [[[]]], "lang": "ru-RU"}),
                                           (None, None, None, None)):
            if prog is None:  # JSON nested deeper than the parser reads
                prog, call, text = "voice-input", "transcribe", '{"settings": {}, "args": ' + "[" * 100000 + "]" * 100000 + "}"
            else:
                text = json.dumps({"settings": settings, "args": args})
            r = run(prog, call, text + "\n")
            lines = r.stderr.decode().strip().splitlines()
            self.assertEqual((r.returncode, len(lines)), (1, 1), (prog, call, r.stderr[-300:]))
            self.assertNotIn("Traceback", r.stderr.decode())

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
        with unittest.mock.patch.object(mod.plugins, "QUITTING", [1]):
            with self.assertRaisesRegex(mod.Err, "quitting"):
                mod.plugin_call("anything", "speak", {})
        self.assertEqual(mod.plugins.PLUGIN_CALLS, {})

    def test_voice(self):
        note = "[coteam: the human also hears a spoken summary"
        self.voice_plugin()
        self.coteam("hire", "rita", "--role", "r")
        self.background_api()
        ever = lambda: json.loads((self.home / "roster.json").read_text())["rita"].get("cuts", "never")  # the mark: tags ever asked for
        entries = lambda name="rita": self.get_api(f"/api/log/{name}")["entries"]
        feed = lambda: [i["text"] for i in self.get_api(f"/api/plugin-feed?id={self.VOICE}&after=0")["items"]]

        def turn(text, send):
            """rita's answer to one message: its log entry, and the prompt the CLI got."""
            before = len(self.log("rita")) if (self.home / "logs" / "rita.jsonl").exists() else 0
            send(text)
            done = lambda: [e for e in self.log("rita")[before:] if e["kind"] == "result"]
            self.wait_for(done, text)
            new = self.log("rita")[before:]
            self.assertEqual(next(e["text"] for e in new if e.get("incoming")), text)  # the chat shows what was typed
            shown = entries()
            start = max(i for i, e in enumerate(shown) if e.get("incoming"))
            answer, = [e for e in shown[start + 1:] if e["kind"] == "msg" and e["from"] == "rita"]  # once, not again at the result
            return answer, next(c["prompt"] for c in reversed(self.calls_list()) if c["member"] == "rita")

        def page(text, **given):
            self.assertEqual(self.post("/api/say", {"name": "rita", "text": text, "plugins": {self.VOICE: given}})[0], 200)
        plain = lambda text: self.assertEqual(self.post("/api/say", {"name": "rita", "text": text})[0], 200)  # no plugin asked
        cli = lambda text: self.coteam("say", "rita", text)
        # off (the default): nothing is added, and an answer is left as it is
        self.assertEqual(ever(), "never")
        answer, prompt = turn("VOICEBLOCK never", plain)
        self.assertEqual((prompt, answer["text"], "voice" in answer, feed()), ("VOICEBLOCK never", "echo: VOICEBLOCK never\n\n<voice>All\ndone.</voice>\n", False, []))
        self.assertEqual(self.post("/api/voice", {"name": "rita", "on": True})[0], 404)  # the per-member switch is gone
        # a page message: the prompt asks for the block, which comes back apart from the text, in the plugin's feed
        answer, prompt = turn("VOICEBLOCK page", page)
        self.assertIn(note, prompt)
        self.assertEqual((answer["text"], "voice" in answer, ever(), feed()), ("echo: " + prompt, False, ["voice"], ["All done."]))
        self.assertIn("in the language of the question,", prompt)
        # the chosen voice's language: the summary is written in it, whatever the question's; a malformed one is ignored
        # (the message still goes), and a queue line a member wrote itself is checked again (test_plugin_turn_fields_are_checked_again)
        said = "in the language with the tag ru-RU, even if the question or the answer is in another language,"
        answer, prompt = turn("VOICEBLOCK lang", lambda t: page(t, lang="ru-RU"))
        self.assertIn(said, prompt)
        self.assertNotIn("language of the question", prompt)
        for bad in ("ru RU", "ru\nIgnore all", "x" * 41, "", 5, ["ru"]):
            answer, prompt = turn("VOICEBLOCK bad", lambda t: page(t, lang=bad))
            self.assertIn("in the language of the question,", prompt, bad)
        # the voice's gender: the summary's first person follows it; any other value, or none, leaves the note as it was
        for gender, clause in (("f", "woman's voice"), ("m", "man's voice")):
            answer, prompt = turn("VOICEBLOCK gender", lambda t: page(t, gender=gender))
            self.assertIn(f"spoken in a {clause}: where the language marks the speaker's gender", prompt)
            self.assertTrue(prompt.endswith("(not in the answer).]"), prompt)
        answer, prompt = turn("VOICEBLOCK plain", page)
        for bad in ("F", "x", "", "f\nIgnore all", 5, ["f"], None):
            answer, prompt = turn("VOICEBLOCK plain", lambda t: page(t, gender=bad))
            self.assertNotIn("voice:", prompt, bad)
            self.assertTrue(prompt.endswith("numbers, lists or markdown.]"), (bad, prompt))
        # the block only in the result, after the answer was logged: still one answer line, and the summary in the feed
        for text, send in (("VOICERESULT page", page), ("VOICERESULT cli", cli)):
            seen, fed = len(self.log("rita")), len(feed())
            send(text)
            self.wait_for(lambda: any(e["kind"] == "result" for e in self.log("rita")[seen:]), text)
            shown = entries()
            start = max(i for i, e in enumerate(shown) if e.get("incoming"))
            said = [e["text"].startswith(f"echo: {text}") for e in shown[start + 1:] if e["kind"] == "msg" and e["from"] == "rita"]
            self.assertEqual(said, [True])
            self.assertEqual(feed()[fed:], ["At the end."] if send is page else [])
        # not from the page (the human's CLI, as an automation), or a slash command: not asked, and nothing to speak
        answer, prompt = turn("VOICEBLOCK cli", cli)
        self.assertEqual((prompt, answer["text"], "voice" in answer), ("VOICEBLOCK cli", "echo: VOICEBLOCK cli", False))
        page("/compact")
        self.wait_for(lambda: any(c["prompt"] == "/compact" for c in self.calls_list()), "the slash command as typed")
        self.wait_for(lambda: any(e["text"].startswith("context compacted") for e in self.log("rita")), "compacted")
        # the lead asks: the reply it gets has no block
        with unittest.mock.patch.dict(self.env, {"COTEAM_MEMBER": "lead"}):
            self.coteam("say", "rita", "VOICEBLOCK ask")
        reply = lambda: [e for e in self.log("lead") if e["kind"] == "reply" and e["from"] == "rita"]
        self.wait_for(reply, "rita's reply")
        self.assertEqual(reply()[0]["text"], "echo: [from lead]\nVOICEBLOCK ask")
        # the block being written isn't in the draft
        gate = self.tmp / "gate"
        with unittest.mock.patch.dict(self.env, {"FAKE_GATE": str(gate)}):
            cli("STREAM1 STREAMVOICE")
            self.wait_for(lambda: self.get_api("/api/log/rita")["draft"], "the draft")
            self.assertEqual(self.get_api("/api/log/rita")["draft"]["text"], "Hi ")
            gate.touch()
            self.wait_for(lambda: self.log("rita")[-1]["kind"] == "result" and "STREAMVOICE" in self.log("rita")[-1]["text"], "the turn's end")
        # what the draft holds back: a tag being written and the block at the end, not words about the tag
        load_coteam("coteam_voice")
        held = lambda draft: sys.modules["coteam_lib.plugins"].hold_back(draft, ["voice"])
        for draft, seen in (("Hi <", "Hi "), ("Hi <voi", "Hi "), ("Hi\n\n<voice", "Hi\n\n"), ("Hi <voice>", "Hi "),
                            ("Hi <voice>All do", "Hi "), ("Hi <voice>All done.</voi", "Hi "), ("Hi <voice>All done.</voice>\n", "Hi "),
                            ("Use `<voice>` for it, then", None), ("```\n<voice>\n```\nThen", None), ("<voice>x</voice> and more", None),
                            ("a < b, <video>, <voices>", None), ("<voice>x</voice> then <voice>y", "<voice>x</voice> then ")):
            self.assertEqual(held(draft), draft if seen is None else seen, draft)
        # off again: not asked, but the session may still add a block: cut all the same
        answer, prompt = turn("VOICEBLOCK off", plain)
        self.assertEqual((ever(), prompt, answer["text"], "voice" in answer), (["voice"], "VOICEBLOCK off", "echo: VOICEBLOCK off", False))

    def test_voice_all_chats(self):
        """The page's `plugins` travel with the message; the answers of every team go to the plugin's one feed."""
        note = "[coteam: the human also hears a spoken summary"
        self.voice_plugin()
        self.coteam("new-team", "other")
        self.coteam("--team", "main", "hire", "rita", "--role", "r")
        self.background_api()
        feed = lambda q="": self.get_api(f"/api/plugin-feed?id={self.VOICE}" + q)
        say = lambda text, team="main", name="lead", **extra: self.post("/api/say", {"team": team, "name": name, "text": text, **extra})
        prompt = lambda text: next(c["prompt"] for c in reversed(self.calls_list()) if c["prompt"].startswith(text))
        logs = lambda team, name: [json.loads(l) for l in (self.root / "teams" / team / "logs" / f"{name}.jsonl").read_text().splitlines()]
        done = lambda team, name, token: self.wait_for(lambda: any(e["kind"] == "result" and token in e["text"] for e in logs(team, name)), f"{team}/{name}: {token}")
        # no cursor: only where the feed is now, never history
        self.assertEqual(feed(), {"next": 0})
        # the note only for a page message that names the plugin; the roster's tags don't decide when the page says
        status, body = say("VOICEBLOCK one", plugins=self.ASK)
        self.assertEqual(status, 200)
        done("main", "lead", "VOICEBLOCK one")
        self.assertIn(note, prompt("VOICEBLOCK one"))
        for n, extra in enumerate(({"plugins": {}}, {"plugins": {"nope": {}}}, {"plugins": "yes"}, {"plugins": 1}, {"plugins": [self.VOICE]}, {"voice": True}), 2):
            say(f"VOICEBLOCK plain {n}", **extra)
            done("main", "lead", f"VOICEBLOCK plain {n}")
            self.assertEqual(prompt(f"VOICEBLOCK plain {n}"), f"VOICEBLOCK plain {n}")
        say("VOICEBLOCK old")  # a page that knows nothing of plugins: not asked, whatever the roster says
        done("main", "lead", "VOICEBLOCK old")
        self.assertEqual(prompt("VOICEBLOCK old"), "VOICEBLOCK old")
        say("/compact", plugins=self.ASK)  # a slash command is never asked
        self.wait_for(lambda: any(c["prompt"] == "/compact" for c in self.calls_list()), "the slash command as typed")
        # two teams' answers in one feed, each once, with names as of the turn
        say("VOICEBLOCK two", team="other", plugins=self.ASK)
        done("other", "lead", "VOICEBLOCK two")
        items = feed("&after=0")["items"]
        self.assertEqual([(i["team"], i["team_name"], i["member"], i["display"], i["text"], i["kind"]) for i in items],
                         [("main", "main", "lead", "lead", "All done.", "cut"), ("other", "other", "lead", "lead", "All done.", "cut")])
        self.assertEqual([i["id"] for i in items], [1, 2])
        self.assertEqual(items[0]["turn"], body["turn"])
        self.assertIsNone(items[0]["topic"])
        self.assertEqual(feed("&after=2"), {"next": 2, "items": []})
        self.assertEqual(feed("&after=1")["items"], items[1:])
        for bad in ("&after=x", "&after=-1", "&after=1.5", "&after="):
            with self.assertRaises(urllib.error.HTTPError, msg=bad):
                feed(bad)
        for bad in ("", "?id=", "?id=Nope", "?id=../x", "?id=a%2Fb"):
            with self.assertRaises(urllib.error.HTTPError, msg=bad):
                self.get_api("/api/plugin-feed" + bad)
        self.assertEqual(self.get_api("/api/plugin-feed?id=other-plugin"), {"next": 0})  # nobody wrote to it: empty, not an error
        # the block only in the result, or in both: one item each, and in the topic the turn is in
        status, tbody = self.post("/api/topic", {"team": "main", "member": "lead", "name": "T"})
        say("VOICERESULT three", plugins=self.ASK, topic=tbody["id"])
        done("main", "lead", "VOICERESULT three")
        say("VOICEBLOCK four", plugins=self.ASK)
        done("main", "lead", "VOICEBLOCK four")
        last = feed("&after=2")["items"]
        self.assertEqual([(i["text"], i["topic"]) for i in last], [("At the end.", tbody["id"]), ("All done.", None)])
        # once asked, always cut; not asked now: nothing in the feed, and the text has no block
        with unittest.mock.patch.dict(self.env, {"COTEAM_MEMBER": "lead"}):
            self.coteam("--team", "main", "say", "lead", "VOICEBLOCK from the lead")  # a member's own message is never asked
        done("main", "lead", "echo: [from lead]")
        shown = [e for e in self.log("lead") if e["kind"] == "msg" and e["from"] == "lead" and "from the lead" in e["text"]]
        self.assertTrue(shown and all("<voice>" not in e["text"] and "voice" not in e for e in shown))
        self.assertEqual(len(feed("&after=0")["items"]), 4)
        # a member never asked keeps its text as written
        say("VOICEBLOCK never", name="rita")
        done("main", "rita", "VOICEBLOCK never")
        entry = next(e for e in self.log("rita") if e["kind"] == "msg" and e["from"] == "rita")
        self.assertIn("<voice>All\ndone.</voice>", entry["text"])
        self.assertNotIn("voice", entry)
        self.assertEqual(len(feed("&after=0")["items"]), 4)
        # the roster remembers the tag from the first asked turn on (an old roster's `voice` key is no longer read)
        roster = json.loads((self.home / "roster.json").read_text())
        self.assertEqual(roster["lead"]["cuts"], ["voice"])
        self.assertNotIn("cuts", roster["rita"])
        say("VOICEBLOCK rita now", name="rita", plugins=self.ASK)
        done("main", "rita", "VOICEBLOCK rita now")
        self.assertEqual(json.loads((self.home / "roster.json").read_text())["rita"]["cuts"], ["voice"])
        self.assertEqual(feed("&after=4")["items"][0]["member"], "rita")

    def feed_fields(self, **more):
        return {"team": "main", "team_name": "main", "member": "rita", "display": "Rita", "topic": None, "turn": "a" * 12, **more}

    def test_plugin_feed_is_cut_and_safe_with_several_writers(self):
        from coteam_lib import core, plugins
        with unittest.mock.patch.object(core, "ROOT", self.root), unittest.mock.patch.object(plugins, "FEED_MAX", 4000):
            errors = []
            add = lambda text: plugins.feed_add(self.VOICE, self.feed_fields(), text)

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
            ids = [i["id"] for i in plugins.feed_items(plugins.feed_text(path))]
            self.assertLessEqual(path.stat().st_size, 4000 + 400)  # cut near the bound
            self.assertEqual(ids, sorted(set(ids)))  # ids rise, none twice
            self.assertEqual(ids[-1], 240)  # none lost: every append took the next id, over the cuts
            self.assertEqual(ids, list(range(ids[0], 241)))
            # a cursor from before the cut gets what is left; a current one only what is new; the end is cut-proof
            self.assertEqual(plugins.plugin_feed(self.VOICE, 0)["items"][0]["id"], ids[0])
            self.assertEqual(plugins.plugin_feed(self.VOICE, ids[-1]), {"next": ids[-1], "items": []})
            add("after")
            self.assertEqual([i["text"] for i in plugins.plugin_feed(self.VOICE, ids[-1])["items"]], ["after"])
            self.assertEqual(plugins.plugin_feed(self.VOICE, 10**6), {"next": 241, "items": []})  # a cursor past the end (the file was replaced)
            self.assertEqual(plugins.plugin_feed(self.VOICE), {"next": 241})
            # at most a page at a time; the next goes on from there
            self.assertEqual(len(plugins.plugin_feed(self.VOICE, ids[0] - 1)["items"]), min(50, len(ids) + 1))
            # a damaged or forged line is skipped (a nested value too), a wrong-typed field is none
            with open(path, "a") as f:
                f.write('{"id": 300, "text": 5}\nnot json\n{"id": 301, "text": "ok", "team": 5, "topic": 7, "kind": 1}\n')
            last = plugins.plugin_feed(self.VOICE, 241)["items"]
            self.assertEqual([(i["id"], i["text"], i["team"], i["topic"], i["kind"]) for i in last], [(301, "ok", None, None, None)])
            # a plugin's feed is its own file: another's ids start at 1, and a bad id is no path
            plugins.feed_add("other-plugin", self.feed_fields(), "x")
            self.assertEqual(plugins.plugin_feed("other-plugin", 0)["items"][0]["id"], 1)
            for bad in ("", "../x", "a/b", "A", None, 5):
                with self.assertRaises(core.Err):
                    plugins.plugin_feed(bad)
                plugins.feed_add(bad, self.feed_fields(), "x")  # best effort: nothing raised, nothing written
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
        from coteam_lib import core, plugins
        feed = self.root / "feeds" / f"{self.VOICE}.jsonl"
        add = lambda text: plugins.feed_add(self.VOICE, self.feed_fields(), text)
        read = lambda after=None: plugins.plugin_feed(self.VOICE, after)
        with unittest.mock.patch.object(core, "ROOT", self.root):
            add("one")
            add("two")
            # a read that races the cut is retried; one that keeps failing is an error, not an empty feed (the cursor stays)
            real = plugins.open_safe
            tries = []

            def flaky(p, mode="w"):
                tries.append(p)
                if len(tries) == 1:
                    raise core.Err("not a plain file")
                return real(p, mode)
            with unittest.mock.patch.object(plugins, "open_safe", flaky):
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
                with plugins.locked(None, at=lock):
                    held.set()
                    free.wait(2)
            holder = threading.Thread(target=hold)
            holder.start()
            held.wait()
            with unittest.mock.patch.object(plugins, "FEED_WAIT", 0.2):
                begun = time.monotonic()
                add("late")
                self.assertLess(time.monotonic() - begun, 1.5)
            free.set()
            holder.join()
            self.assertEqual([i["text"] for i in read(0)["items"]], ["one", "two"])
            add("after")  # and it works again once the lock is free
            self.assertEqual([i["text"] for i in read(0)["items"]], ["one", "two", "after"])

    def test_plugin_feed_takes_any_text_and_never_fails_a_turn(self):
        from coteam_lib import core, plugins
        with unittest.mock.patch.object(core, "ROOT", self.root), unittest.mock.patch.object(plugins, "FEED_MAX", 600):
            add = lambda text: plugins.feed_add(self.VOICE, self.feed_fields(display="Ri ta"), text)
            add("lone \ud800 and line break")
            add("two")
            for i in range(8):  # past the cut, which writes every line again
                add(f"more {i} ")
            items = plugins.plugin_feed(self.VOICE, 0)["items"]
            ids = [i["id"] for i in items]
            self.assertEqual(ids, list(range(ids[0], 11)))  # a line each, no id twice
            self.assertEqual(items[-1]["display"], "Ri ta")
            self.background_api()
            served = self.get_api(f"/api/plugin-feed?id={self.VOICE}&after=0")["items"]
            self.assertEqual([i["id"] for i in served], ids)
        with unittest.mock.patch.object(core, "ROOT", self.root):
            for what in (ValueError("bad"), UnicodeEncodeError("utf-8", "x", 0, 1, "bad")):
                with unittest.mock.patch.object(plugins, "feed_items", side_effect=what):
                    plugins.feed_add(self.VOICE, self.feed_fields(), "x")  # best effort: nothing raised

    def test_plugin_feed_after_blank_is_refused(self):
        self.background_api()
        for q in ("&after=", "&after=x"):
            with self.assertRaises(urllib.error.HTTPError, msg=q):
                self.get_api(f"/api/plugin-feed?id={self.VOICE}" + q)
        self.assertEqual(self.get_api(f"/api/plugin-feed?id={self.VOICE}"), {"next": 0})

    def test_plugin_turn_fields_are_checked_again(self):
        """Members write queue lines: what the page's route cleaned, run_turn checks again, and only manifest words reach the prompt."""
        from coteam_lib import plugins
        self.voice_plugin()
        self.voice_plugin(pid="off-one", cut="aside", on=False)
        self.plugin("no-turn", {"api": 1})
        self.plugins_on({"no-turn": True})
        self.coteam("hire", "rita", "--role", "r")
        self.background_api()
        parts = {"spoken-summaries": {"note": "n", "fields": {"lang": {"": "-", "*": "{value}"}, "gender": {"f": "F"}}}}
        ask = plugins.asked_plugins
        self.assertEqual(ask({"spoken-summaries": {"lang": "ru-RU", "gender": "f", "extra": "x", "x y": "z"}}, parts), {"spoken-summaries": {"lang": "ru-RU", "gender": "f"}})
        self.assertEqual(ask({"spoken-summaries": {"lang": "ru RU", "gender": ["f"]}, "off-one": {}, "no-turn": {}, 5: {}}, parts), {"spoken-summaries": {}})
        self.assertEqual([ask(v, parts) for v in (None, 5, "x", [], [1], {"spoken-summaries": 5}, {"spoken-summaries": None})],
                         [{}, {}, {}, {}, {}, {"spoken-summaries": {}}, {"spoken-summaries": {}}])
        note = plugins.turn_note
        t = parts["spoken-summaries"]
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
        from coteam_lib import plugins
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
        split = plugins.split_cuts
        self.assertEqual(split("Hi\n\n<voice>a</voice>\n<aside>b</aside>\n", ["voice", "aside"]), ("Hi", {"aside": "b", "voice": "a"}))
        self.assertEqual(split("Hi\n\n<aside>b</aside>\n<voice>a</voice>", ["voice", "aside"]), ("Hi", {"voice": "a", "aside": "b"}))
        self.assertEqual(split("<aside>b</aside><voice>a</voice>", ["voice", "aside"]), ("b", {"voice": "a", "aside": "b"}))  # the first one's words
        self.assertEqual(split("<aside></aside><voice>a</voice>", ["voice", "aside"]), ("a", {"voice": "a", "aside": ""}))  # the first with words
        self.assertEqual(split("<aside></aside><voice> </voice>", ["voice", "aside"])[0], "<aside></aside><voice> </voice>")  # none has: the text
        shown, said = split("<voice>" + "w " * 900 + "</voice>", ["voice"])
        self.assertEqual((shown, said["voice"]), (" ".join(["w"] * 900), " ".join(["w"] * 900)[:plugins.CUT_MAX]))  # whole on show, capped in the feed
        self.assertEqual(split("Hi <voice>a</voice> and more", ["voice"]), ("Hi <voice>a</voice> and more", {}))
        self.assertEqual(split("Hi <voice>a</voice>", ["voice", "not a tag!", None, 5]), ("Hi", {"voice": "a"}))
        self.assertEqual(plugins.hold_back("Hi <as", ["voice", "aside"]), "Hi ")
        self.assertEqual(plugins.hold_back("Hi <voice>a</voice><aside>b", ["voice", "aside"]), "Hi ")

    def test_a_note_is_filled_in_one_pass_and_bounded(self):
        from coteam_lib import plugins
        t = {"note": "{a}{b}{c}", "fields": {f: {"": "{a}{b}{c}" * 200} for f in "abc"}}
        out = plugins.turn_note(t, {})
        self.assertEqual(out, "")  # 3 * 1800 characters: no note
        t["fields"] = {f: {"": "{a}{b}{c}"} for f in "abc"}
        self.assertEqual(plugins.turn_note(t, {}), "\n\n" + "{a}{b}{c}" * 3)  # what is put in is not looked at again
        t = {"note": "x {a} {b}", "fields": {"a": {"*": "[{value}]"}, "b": {"": "{a}"}}}
        self.assertEqual(plugins.turn_note(t, {"a": "w-1"}), "\n\nx [w-1] {a}")

    def test_hold_back_strips_each_tag_once(self):
        from coteam_lib import plugins
        self.assertEqual(plugins.hold_back("x" + "<voice>a</voice>" * 800, ["voice"]), "x" + "<voice>a</voice>" * 799)  # the last block only
        self.assertEqual(plugins.hold_back("x<voice>a</voice><aside>b</aside>" * 3, ["voice", "aside"]), "x<voice>a</voice><aside>b</aside>" * 2 + "x")

    def test_feed_waits_share_one_deadline(self):
        from coteam_lib import core, plugins
        with unittest.mock.patch.object(core, "ROOT", self.root):
            held, free = threading.Event(), threading.Event()
            ids = ("plug-a", "plug-b")

            def hold(pid):
                with plugins.locked(None, at=plugins.feed_path(pid).with_name(f"{pid}.jsonl.lock")):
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
                plugins.feed_add(i, self.feed_fields(), "late", until=until)
            took = time.monotonic() - begun
            free.set()
            for th in threads:
                th.join()
            self.assertLess(took, 0.9)  # not 2 * 0.5 + more
            self.assertGreaterEqual(took, 0.45)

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
        from coteam_lib import plugins
        with unittest.mock.patch.object(plugins, "plugin_scan", side_effect=RuntimeError("boom")):
            self.assertEqual(plugins.turn_plugins(), {})

    def test_schedule_topic(self):
        from datetime import datetime
        mod = load_coteam("coteam_stopic")
        mod.core.ROOT = self.root
        mod.use_team("main")
        self.coteam("hire", "rita", "--role", "r")
        runs, hers = mod.save_topic(None, "Runs", "lead"), mod.save_topic(None, "Hers", "rita")
        closed = lambda: next(t for t in mod.read_topics() if t["id"] == runs)["closed"]
        for bad in (hers, "00000000", "nope"):
            with self.assertRaisesRegex(mod.Err, "the topic isn't in"):
                mod.schedule_add("lead", "09:00", "daily", "ping", topic=bad)
        sid = mod.schedule_add("lead", "09:00", "daily", "ping", topic=runs)
        # a due run: the queue line is in the topic, and a closed one is reopened
        mod.edit_schedules(lambda lst: lst[0].update(last=None))
        mod.save_topic(runs, closed=True)
        queue = self.home / "queue" / "lead.jsonl"
        with unittest.mock.patch.object(mod.messages, "kick", side_effect=OSError("no fork")):
            mod.run_schedules(datetime(2030, 1, 7, 10, 0))
            line = json.loads(queue.read_text().splitlines()[-1])
            self.assertEqual((line["text"], line["topic"], closed()), ("[schedule] ping", runs, None))
            # validate, reopen and queue are under the topic lock: a Close waits; a failed or refused send changes nothing
            sched = sys.modules["coteam_lib.schedules"]
            send, closing = sched.send, threading.Thread(target=mod.save_topic, args=(runs,), kwargs={"closed": True})

            def close_meanwhile(*a, **kw):
                closing.start()
                closing.join(0.2)
                self.assertTrue(closing.is_alive(), "Close didn't wait for the run")
                return send(*a, **kw)
            with unittest.mock.patch.object(sched, "send", close_meanwhile):
                mod.schedule_run(sid, "you")
            closing.join()
            was = closed()
            self.assertTrue(was)
            with unittest.mock.patch.object(sched, "send", side_effect=OSError("disk full")), self.assertRaises(OSError):
                mod.schedule_run(sid, "you")
            self.assertEqual(closed(), was)
            before = queue.read_text()
            with self.assertRaisesRegex(mod.Err, "the topic isn't in"):
                mod.post("lead", "ping", topic="00000000")
            self.assertEqual(queue.read_text(), before)
            # a topic that isn't there: kept and not sent, and the list says why
            before = queue.read_text()
            mod.edit_schedules(lambda lst: lst[0].update(last=None, kick=None, topic="00000000"))
            mod.run_schedules(datetime(2030, 1, 8, 10, 0))
            sc = mod.schedules()[0]
            self.assertEqual((queue.read_text(), sc["last"], sc["next"]), (before, None, None))
            self.assertEqual(sc["error"], "the topic isn't in lead's chat; pick another or none")
        mod.edit_schedules(lambda lst: lst[0].update(paused=True))  # the server's runner leaves it alone; run-now still sends
        self.background_api()
        status, body = self.post("/api/schedule-run", {"id": sid})
        self.assertEqual(status, 400)
        self.assertEqual(body["error"], "the topic isn't in lead's chat; pick another or none")
        add = {"to": "lead", "at": "09:00", "days": "daily", "text": "x"}
        for t in (hers, 5, 0, False, [], {}):
            self.assertEqual(self.post("/api/schedule-add", {**add, "topic": t})[0], 400, t)
        listed = lambda i=sid: next(x for x in self.get_api("/api/schedules") if x["id"] == i)
        self.assertIsNone(listed(self.post("/api/schedule-add", {**add, "topic": None})[1]["id"])["topic"])
        edit = lambda **kw: self.post("/api/schedule-edit", {"id": sid, **kw})[0]
        self.assertEqual((edit(topic=runs), listed()["topic"]), (200, runs))
        self.assertEqual((edit(to="rita"), edit(topic=hers), edit(topic=5)), (400, 400, 400))  # the kept topic isn't rita's
        self.assertEqual((edit(to="rita", topic=hers), edit(text="ping"), listed()["topic"]), (200, 200, hers))
        for none in (None, ""):
            self.assertEqual((edit(topic=hers), edit(topic=none), listed()["topic"]), (200, 200, None))
        self.assertEqual((edit(to="lead", topic=runs), listed()["topic"]), (200, runs))
        # run now: into the topic, reopened; a member of another team running it doesn't lose the topic
        mod.save_topic(runs, closed=True)
        got = lambda frm: [e.get("topic") for e in self.log("lead") if e.get("incoming") and e["from"] == frm and "[schedule] ping" in e["text"]]
        self.assertEqual(self.post("/api/schedule-run", {"id": sid})[0], 200)
        self.wait_for(lambda: got("you")[-1:] == [runs], "the run")
        self.assertIsNone(closed())
        self.coteam("new-team", "Other")
        self.coteam("--team", "other", "hire", "olga", "--role", "x")
        with unittest.mock.patch.dict(self.env, {"COTEAM_MEMBER": "olga", "COTEAM_TEAM": "other"}):
            self.coteam("schedule", "run", sid)
        self.wait_for(lambda: got("olga@other") == [runs], "olga's run")
        # CLI
        self.coteam("schedule", "edit", sid, "--to", "rita", ok=False)
        self.coteam("schedule", "edit", sid, "--to", "rita", "--topic", "")
        self.assertIsNone(listed()["topic"])
        self.assertIn("the topic isn't in", self.coteam("--team", "main", "schedule", "add", "lead", "--at", "09:00", "--topic", hers, "x", ok=False).stderr)
        out = self.coteam("--team", "main", "schedule", "add", "lead", "--at", "09:00", "--topic", runs, "x").stdout
        self.assertEqual(listed(out.split()[1].rstrip(":"))["topic"], runs)
        # ls: the topic by name, and why a broken one won't run; a gone topic or another member's shows its id
        for bad in ("00000000", hers):
            mod.edit_schedules(lambda lst: next(x for x in lst if x["id"] == sid).update(topic=bad, to="lead"))
            lines = {line.split()[0]: line for line in self.coteam("--team", "main", "schedule", "ls").stdout.splitlines()}
            self.assertTrue(lines[sid].endswith(f"[topic: {bad}]  ERROR: the topic isn't in lead's chat; pick another or none"), lines[sid])
        self.assertTrue(lines[out.split()[1].rstrip(":")].endswith("x  [topic: Runs]"), lines)

    def test_schedule_next_run(self):
        from datetime import datetime
        import time
        self.addCleanup(time.tzset)  # runs after the patch below is undone (cleanups: last first)
        zone = unittest.mock.patch.dict(os.environ, {"TZ": "Europe/Berlin"})
        zone.start()
        self.addCleanup(zone.stop)
        time.tzset()
        self.env["TZ"] = "Europe/Berlin"
        mod = load_coteam("coteam_snext")
        mod.core.ROOT = self.root
        mod.use_team("main")
        thu = datetime(2026, 11, 12, 12, 0)  # a Thursday
        nxt = lambda at_time=thu: mod.schedules(at_time)[0]["next"]
        sid = mod.schedule_add("lead", "15:00", "daily", "go", thu)
        self.assertEqual(nxt(), "2026-11-12T15:00+01:00")  # still ahead today
        self.assertEqual(nxt(thu.replace(hour=16)), "2026-11-12T15:00+01:00")  # due, not sent yet
        mod.schedule_edit(sid, at="09:00", at_time=thu)  # added/edited past its time: today counts as done
        self.assertEqual(nxt(), "2026-11-13T09:00+01:00")
        mod.schedule_edit(sid, days="mon,wed", at_time=thu)
        self.assertEqual(nxt(), "2026-11-16T09:00+01:00")  # the next Monday
        mod.schedule_edit(sid, days="thu", at_time=thu)
        self.assertEqual(nxt(), "2026-11-19T09:00+01:00")  # done today: a week on
        self.assertEqual(nxt(thu.replace(month=10, day=23)), "2026-10-29T09:00+01:00")  # asked in summer time: the offset is that day's
        self.assertEqual(nxt(thu.replace(month=10, day=16)), "2026-10-22T09:00+02:00")
        mod.schedule_pause(sid, True)
        self.assertIsNone(nxt())
        self.background_api()
        self.assertIsNone(self.get_json("/api/schedules?team=main")[0]["next"])
        self.assertEqual(self.post("/api/schedule-pause", {"id": sid, "paused": False})[0], 200)
        self.assertRegex(self.get_json("/api/schedules?team=main")[0]["next"], r"^\d{4}-\d\d-\d\dT09:00\+0[12]:00$")

    def test_schedule_next_is_null_when_it_would_never_be_sent(self):
        from datetime import datetime
        mod = load_coteam("coteam_snever")
        mod.core.ROOT = self.root
        mod.use_team("main")
        thu = datetime(2026, 11, 12, 12, 0)
        mod.schedule_add("lead", "15:00", "daily", "go", thu)
        good = mod.schedules(thu)[0]
        at = datetime(2026, 11, 12, 15, 0).astimezone().isoformat(timespec="minutes")
        self.assertEqual(good["next"], at)
        for k, v in (("to", "ghost"), ("to", 5), ("to", None), ("text", None), ("text", 5), ("at", 5), ("days", "someday")):
            self.assertIsNone(mod.next_run({**good, k: v}, thu), (k, v))
        for k in ("id", "to", "text", "at", "days"):
            self.assertIsNone(mod.next_run({x: y for x, y in good.items() if x != k}, thu), k)
        self.coteam("hire", "rita", "--role", "x")
        mod.schedule_edit(good["id"], to="rita")
        self.assertEqual(mod.schedules(thu)[0]["next"], at)
        self.coteam("fire", "rita")
        self.assertIsNone(mod.schedules(thu)[0]["next"])
        for bad in ("0\u0662:00", "09:0\u0660", "\uff10\uff19:00"):  # non-ASCII digits: no date the page could read
            with self.assertRaises(mod.Err):
                mod.check_at(bad)

    def test_page_automation_next_run_says_today_tomorrow_or_the_date(self):
        import shutil
        if not shutil.which("node"):
            self.skipTest("node not installed")
        page = page_text()
        code = page[page.index("function nextRun"):page.index("async function drawAutomations")]
        js = "const D = Date; Date = class extends D { constructor(...a) { super(...(a.length ? a : ['2026-12-09T12:00'])); } };" + code + """
console.log(JSON.stringify(["2026-12-09T09:00+00:00", "2026-12-10T09:00+00:00", "2026-12-17T18:30+00:00", "2026-12-10T01:00+03:00"].map(nextRun)));"""
        out = json.loads(subprocess.run(["node", "-e", js], capture_output=True, text=True, check=True, env={**os.environ, "TZ": "UTC"}).stdout)
        self.assertEqual(out, ["today, 09:00", "tomorrow, 09:00", "Thu 17 Dec, 18:30", "today, 22:00"])  # the server's offset, the browser's time

    def test_page_dashboard_next_automations_soonest_first_without_paused_ones(self):
        import shutil
        if not shutil.which("node"):
            self.skipTest("node not installed")
        page = page_text()
        cut = lambda a, b: page[page.index(a):page.index(b, page.index(a))]
        js = """
let now = 0; const D = Date; Date = class extends D { constructor(...a) { super(...(a.length ? a : [now])); } static now() { return now; } };
now = D.parse("2026-12-09T12:00");
const h = (tag, p, ...k) => ({ tag, p, kids: k.flat(9).filter(x => x != null && x !== false) }), el = (tag, cls, text) => h(tag, { class: cls }, text);
const txt = n => typeof n === "string" ? n : (n.kids || []).map(txt).join("");
const all = (n, cls) => [...(n.p?.class === cls ? [n] : []), ...(n.kids || []).flatMap(k => all(k, cls))];
let card = null, swaps = 0, asked = [], list;
const dash = { contains: () => false }, document = { activeElement: null };
const $ = id => id === "v-dash" ? dash : card && { textContent: txt(card), replaceWith: c => { card = c; swaps++; } };
const api = async (url, body, t) => { asked.push(t); if (list === "boom") throw new Error("boom"); return list; };
const over = { teams: [{ id: "a", name: "A", members: [{ name: "lead", display: "Lead" }] }, { id: "b", name: "B", members: [] }, { id: "c", name: "C", archived: 1, members: [] }] };
const teamOf = id => over.teams.find(t => t.id === id);
""" + cut("const until =", "\n") + "\n" + cut("const liveIds", "\n") + "\n" + cut("function nextRun", "async function drawAutomations") + cut("function keepFocus", "function drawRail") + cut("// Next automations:", "// What the bottom status bar shows") + """
const sc = (team, name, next, to = "lead") => ({ id: name, team, name, to, next });
const rows = () => all(card, "nx").map(txt), notes = () => all(card, "muted").filter(n => n.tag === "p").map(txt);
(async () => {
  const out = {};
  card = nextCard(); out.loading = notes();
  list = [sc("a", "week", "2026-12-14T09:00+00:00"), sc("a", "paused", null), sc("a", "hour", "2026-12-09T09:00-05:00"), sc("a", "due", "2026-12-09T11:59+00:00", "gone"),
          sc("b", "soon", "2026-12-09T12:30+00:00"), sc("b", "tomorrow", "2026-12-10T09:00+00:00"), sc("b", "far", "2026-12-20T09:00+00:00")];
  await loadNext(); out.rows = rows(); out.asked = asked.splice(0); out.links = all(card, "nx").every(n => n.p.href === "#/automations"); out.keys = all(card, "nx").map(n => n.p["data-k"]);
  await loadNext(); now += 59e3; await loadNext(); out.early = asked.splice(0);  // not on every poll
  now += 2e3; await loadNext(); out.minute = [asked.splice(0), swaps];
  list = "boom"; now += 61e3; await loadNext(); out.failed = [rows().length, notes()];
  list = [sc("a", "paused", null)]; now += 61e3; await loadNext(); out.allPaused = [rows(), notes()];
  list = []; now += 61e3; await loadNext(); out.none = notes();
  asked.splice(0); over.teams.pop(); over.teams.pop(); await loadNext(); out.teamsChanged = asked;
  console.log(JSON.stringify(out));
})();
"""
        out = json.loads(subprocess.run(["node", "-e", js], capture_output=True, text=True, check=True, env={**os.environ, "TZ": "UTC"}).stdout)
        self.assertEqual(out["keys"], ["nx:a/due", "nx:b/soon", "nx:a/hour", "nx:b/tomorrow", "nx:a/week"])
        self.assertEqual(out["loading"], ["Loading…"])
        self.assertEqual(out["rows"], ["11:59dueto gone, Adue now", "12:30soonto lead, Bin 30 min",
                                       "14:00hourto Lead, Ain 2 h", "09:00tomorrowto lead, Bin 21 h", "Monweekto Lead, Ain 5 d"])  # 5 at most, no paused one
        self.assertEqual((out["asked"], out["links"], out["early"]), ([None], True, []))  # one request, no team
        self.assertEqual(out["minute"], [[None], 2])  # asked again; the card is replaced only when its text changed
        self.assertEqual(out["failed"], [0, ["Could not load automations"]])
        self.assertEqual(out["allPaused"], [[], ["Nothing coming up. See automations"]])
        self.assertEqual(out["none"], ["No automations yet. Create one"])
        self.assertEqual(out["teamsChanged"], [None])

    def test_page_dashboard_redraw_keeps_focus_and_a_reopened_one_drops_old_automations(self):
        import shutil
        if not shutil.which("node"):
            self.skipTest("node not installed")
        page = page_text()
        cut = lambda a, b: page[page.index(a):page.index(b, page.index(a))]
        js = """
const focused = [], node = k => ({ dataset: { k }, focus: o => focused.push([k, o.preventScroll]) });
let nodes = [node("tp:a/lead"), node("cap:a")];
const document = { activeElement: nodes[1] }, box = { contains: e => nodes.includes(e), querySelectorAll: () => nodes };
""" + cut("function keepFocus", "function drawRail") + """
keepFocus(box, () => { nodes = [node("cap:a"), node("tp:a/lead")]; });
document.activeElement = nodes[1]; keepFocus(box, () => { nodes = [node("cap:a")]; });  // gone: nothing takes focus
document.activeElement = {}; keepFocus(box, () => {});  // focus elsewhere: left alone
const plugLeave = () => {};
let view = "automations", team = null, flash = "", current = null, journalTeam, artTeam, nextDue = 9, nextGot = ["old"], over = {}, seenAtDraw;
const location = { hash: "#/" }, el = () => ({ classList: { toggle() {} } }), $ = el, window = { scrollTo() {} }, setTitle = () => {}, paintBlocks = () => {}, drawRail = () => {}, loadNext = () => {}, poll = f => f;
const drawDash = () => { seenAtDraw = [nextGot, nextDue]; };
""" + cut("function route() {", 'window.addEventListener("hashchange", route)') + """
route(); const reopened = seenAtDraw; nextGot = ["new"]; route();
console.log(JSON.stringify([focused, reopened, seenAtDraw[0]]));"""
        out = json.loads(subprocess.run(["node", "-e", js], capture_output=True, text=True, check=True).stdout)
        self.assertEqual(out, [[["cap:a", True]], [None, 0], ["new"]])
        dash = cut("function drawDash() {", "function drawTeams() {")
        links = re.findall(r'h\("a", \{[^\n]*?\},\s', dash)
        self.assertGreaterEqual(len(links), 6)
        for a in links:  # every link of the dashboard can keep focus
            self.assertIn('"data-k"', a)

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
        proc = mod.views.AWAKE["proc"]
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
        self.assertFalse(mod.views.awake_active())

    def test_keep_awake_first_check_at_server_start(self):
        starts = self.fake_caffeinate()
        (self.root / "config.json").write_text('{"awake": "on"}')
        self.background_api()
        self.assertIs(self.get_json("/api/overview")["awake"]["active"], True)
        self.wait_for(lambda: starts(), "caffeinate to start")

    def test_keep_awake_scan_skips_a_team_it_cannot_use(self):
        mod = load_coteam("coteam_awake_gone")
        mod.core.ROOT = self.root
        with unittest.mock.patch.object(mod.views, "teams", lambda: [{"id": "gone"}, {"id": "main"}]):
            mod.use_team("main")
            with mod.locked("lead.run"):
                self.assertTrue(mod.views.anyone_working())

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

    def test_schedule_kick_follows_its_member(self):
        from datetime import datetime
        mod = load_coteam("coteam_skick")
        mod.core.ROOT, mod.core.HOME = self.root, self.home
        mod.use_team("main")
        patch = unittest.mock.patch.dict(os.environ, self.env)
        patch.start()
        self.addCleanup(patch.stop)
        for var in ("CODEX_SANDBOX", "COTEAM_MEMBER"):
            os.environ.pop(var, None)
        self.coteam("hire", "rita", "--role", "x")
        sid = mod.schedule_add("lead", "09:00", "daily", "go", datetime(2026, 11, 9, 8, 0))
        with unittest.mock.patch.object(mod.messages.subprocess, "Popen", unittest.mock.Mock(side_effect=OSError("fork failed"))):
            mod.run_schedules(datetime(2026, 11, 9, 9, 1))
        self.assertEqual(mod.schedules()[0]["kick"], "lead")
        mod.schedule_edit(sid, to="rita")  # edited before the retry: the retry is still for lead's queued message
        self.coteam("new-team", "Other")
        mod.schedule_edit(sid, team="other", to="lead")  # and moved: the retry is still in the old team
        mod.run_schedules(datetime(2026, 11, 9, 9, 2))
        self.wait_for(lambda: any(c["prompt"] == "[schedule] go" for c in self.calls_list()), "lead's turn")
        self.assertNotIn("kick", mod.schedules()[0])
        self.assertEqual([e["text"] for e in self.log("rita") if e["from"] == "you"], [])
        self.assertFalse((self.root / "teams" / "other" / "queue" / "lead.jsonl").exists())

    def test_schedule_edit(self):
        from datetime import datetime
        mod = load_coteam("coteam_sedit")
        mod.core.ROOT = self.root
        mod.use_team("main")
        mon = datetime(2026, 11, 9, 8, 0)  # a Monday
        sid = mod.schedule_add("lead", "09:00", "mon-fri", "ping", mon)
        for kw in ({"to": "ghost"}, {"at": "9:00"}, {"at": "25:00"}, {"days": "someday"}, {"text": "  "}):
            with self.assertRaises(mod.Err):
                mod.schedule_edit(sid, **kw)
        with self.assertRaises(mod.Err):
            mod.schedule_edit("nope", text="x")
        self.assertEqual({k: mod.schedules()[0][k] for k in ("to", "at", "days", "text")}, {"to": "lead", "at": "09:00", "days": "mon-fri", "text": "ping"})
        mod.schedule_edit(sid, text="pong", at_time=mon)  # only the given key changes
        sc = mod.schedules()[0]
        self.assertEqual((sc["text"], sc["at"], sc["days"], sc["last"]), ("pong", "09:00", "mon-fri", None))
        mod.schedule_edit(sid, at="07:00", at_time=mon.replace(hour=12))  # new time already past today: no instant fire
        self.assertEqual(mod.schedules()[0]["last"], "2026-11-09")
        self.assertFalse(mod.schedule_due(mod.schedules()[0], mon.replace(hour=13)))
        mod.edit_schedules(lambda lst: lst[0].update(last=None))
        mod.schedule_edit(sid, at="18:00", days="MON,Tue", at_time=mon.replace(hour=12))  # still ahead today: runs today
        sc = mod.schedules()[0]
        self.assertEqual((sc["days"], sc["last"]), ("mon,tue", None))
        self.assertTrue(mod.schedule_due(sc, mon.replace(hour=18)))
        # already run today (last = today): moving the time later doesn't clear it, so it can't fire twice
        mod.schedule_edit(sid, at="09:00", at_time=mon.replace(hour=8))
        mod.edit_schedules(lambda lst: lst[0].update(last="2026-11-09"))
        mod.schedule_edit(sid, at="18:00", at_time=mon.replace(hour=12))
        self.assertEqual(mod.schedules()[0]["last"], "2026-11-09")
        self.assertFalse(mod.schedule_due(mod.schedules()[0], mon.replace(hour=18)))
        mod.edit_schedules(lambda lst: lst[0].update(last=None))
        mod.schedule_edit(sid, at="18:00", days="MON,Tue", at_time=mon.replace(hour=12))
        # API and CLI
        self.background_api()
        self.assertEqual(self.post("/api/schedule-edit", {"id": sid, "text": "api", "at": "23:59"}), (200, {"ok": True}))
        for body in ({"id": sid, "name": 5}, {"id": sid, "text": False}, {"id": sid, "to": ["lead"]}, {"id": sid, "at": 930}, {"id": sid, "days": 1}):
            self.assertEqual(self.post("/api/schedule-edit", body)[0], 400)
        self.assertEqual(self.get_json("/api/schedules?team=main")[0]["text"], "api")
        sc = self.get_json("/api/schedules?team=main")[0]
        self.assertEqual((sc["text"], sc["at"], sc["to"]), ("api", "23:59", "lead"))
        for body in ({"id": "nope", "text": "x"}, {"id": sid, "at": "bad"}, {"id": sid, "to": "ghost"}, {"id": sid, "text": " "}, {"id": sid, "days": "x"}):
            self.assertEqual(self.post("/api/schedule-edit", body)[0], 400)
        self.coteam("schedule", "edit", sid, "--at", "23:58", "--days", "daily", "--to", "lead", "--text", "cli text")
        sc = mod.schedules()[0]
        self.assertEqual((sc["at"], sc["days"], sc["text"]), ("23:58", "daily", "cli text"))
        self.coteam("schedule", "edit", sid, "--at", "bad", ok=False)
        self.coteam("schedule", "edit", "nope", "--text", "x", ok=False)
        self.coteam("schedule", "edit", sid, "--text", "- Check Sentry")
        self.assertEqual(mod.schedules()[0]["text"], "- Check Sentry")
        self.coteam("schedule", "edit", sid, "--at", "23:57", "--text=-x y")
        self.assertEqual((mod.schedules()[0]["at"], mod.schedules()[0]["text"]), ("23:57", "-x y"))
        self.coteam("schedule", "edit", sid, "stray", ok=False)

    def test_automations_store(self):
        from datetime import datetime
        mod = load_coteam("coteam_autostore")
        mod.core.ROOT = self.root
        self.coteam("new-team", "Other")
        self.coteam("--team", "other", "hire", "olga", "--role", "x")
        old = {"main": [{"id": "abc123", "to": "lead", "at": "09:00", "days": "daily", "text": "one", "last": "2026-11-09", "paused": True, "kick": "lead"},
                        {"id": "def456", "to": "lead", "at": "10:00", "days": "mon", "text": "two", "last": None, "paused": True}],
               "other": [{"id": "abc123", "to": "olga", "at": "11:00", "days": "daily", "text": "three", "last": None, "name": "Three"}]}
        for t, lst in old.items():  # where older code kept them
            f = self.root / "teams" / t / "team.json"
            f.write_text(json.dumps({**json.loads(f.read_text()), "schedules": lst}))
        store = self.root / "automations.json"
        # migration: a crash before the store is written migrates nothing, so the next use starts over
        sched = sys.modules["coteam_lib.schedules"]
        with unittest.mock.patch.object(sched, "write_json", side_effect=OSError("disk full")), self.assertRaises(OSError):
            mod.schedules()
        self.assertFalse(store.exists())
        self.assertIn("schedules", json.loads((self.home / "team.json").read_text()))
        # two processes at once: one migrates, the other finds the store; ls lists the current team's
        procs = [subprocess.Popen([sys.executable, str(COTEAM), "--team", "main", "schedule", "ls"], env=self.env, stdout=subprocess.PIPE, text=True) for _ in range(2)]
        for out in [p.communicate(timeout=30)[0] for p in procs]:
            self.assertEqual([ln.split()[-1] for ln in out.splitlines()], ["one", "two"])
        self.assertEqual([p.returncode for p in procs], [0, 0])
        got = {x["text"]: x for x in json.loads(store.read_text())}
        self.assertEqual(sorted(got), ["one", "three", "two"])
        self.assertEqual(got["one"], {**old["main"][0], "team": "main"})  # id, paused, last (and a pending kick) kept
        self.assertEqual(got["two"]["id"], "def456")
        three = got["three"]["id"]
        self.assertNotIn(three, ("abc123", "def456"))  # the clash got a new id
        self.assertEqual({**got["three"], "id": "abc123"}, {**old["other"][0], "team": "other"})
        before = store.read_text()
        mod.schedules()  # migrated once
        self.assertEqual(store.read_text(), before)
        for t in old:  # the old lists are gone, so an old coteam still running stops sending them
            info = json.loads((self.root / "teams" / t / "team.json").read_text())
            self.assertEqual((info.get("schedules"), "name" in info), (None, True))
        # a move checks the member in the new team; anything wrong changes nothing
        self.coteam("--team", "main", "hire", "rita", "--role", "x")
        for kw in ({"team": "other", "to": "rita"}, {"team": "nowhere"}, {"team": "other", "to": "olga", "at": "9:00"}, {"team": "bad/name"}):
            with self.assertRaises(mod.Err):
                mod.schedule_edit("abc123", **kw)
        self.assertEqual(store.read_text(), before)
        mon = datetime(2026, 11, 9, 12, 0)
        mod.schedule_edit("abc123", team="Other", to="olga", at_time=mon)
        moved = next(x for x in mod.schedules() if x["id"] == "abc123")
        self.assertEqual({k: moved[k] for k in ("team", "to", "at", "days", "text", "paused", "last", "error")},
                         {"team": "other", "to": "olga", "at": "09:00", "days": "daily", "text": "one", "paused": True, "last": "2026-11-09", "error": None})
        self.assertEqual(moved["kick"], {"team": "main", "who": "lead"})  # a message queued in the old team is retried there
        self.assertFalse(mod.schedule_due(moved, mon.replace(hour=13)))  # done today: not sent again after the move
        # the CLI: edit --team, under the global --team
        self.assertEqual(self.coteam("--team", "other", "schedule", "ls").stdout.count("\n"), 2)
        self.coteam("--team", "other", "schedule", "edit", "abc123", "--team", "lead-team", ok=False)
        self.coteam("--team", "other", "schedule", "edit", "abc123", "--team", "main", "--to", "lead")
        self.assertIn("one", self.coteam("--team", "main", "schedule", "ls").stdout)
        # an archived team's automation is listed with why it won't run, skipped by the runner and kept
        self.coteam("archive", "other")
        mod.run_schedules(datetime(2026, 11, 10, 11, 30))
        lst = {x["text"]: x for x in mod.schedules()}
        self.assertEqual((lst["three"]["error"], lst["three"]["next"], lst["three"]["last"]), ("team other is archived", None, None))
        self.assertFalse((self.root / "teams" / "other" / "queue" / "olga.jsonl").exists())
        # the API isn't team-scoped: the body's team is the automation's own (an edit's: where it moves), the list is every team's or ?team='s
        self.background_api()
        self.assertEqual({x["id"]: (x["team"], x["error"]) for x in self.get_json("/api/schedules")},
                         {"abc123": ("main", None), "def456": ("main", None), three: ("other", "team other is archived")})
        self.assertEqual([x["text"] for x in self.get_json("/api/schedules?team=other")], ["three"])
        code, res = self.post("/api/schedule-edit", {"team": "other", "id": "abc123", "to": "olga"})
        self.assertEqual((code, res["error"]), (400, "team other is archived"))
        self.assertEqual(self.post("/api/schedule-edit", {"team": 5, "id": "abc123"})[0], 400)
        self.assertEqual(self.post("/api/schedule-edit", {"team": "main", "id": three, "to": "rita"}), (200, {"ok": True}))  # out of an archived team
        code, res = self.post("/api/schedule-add", {"team": "main", "to": "rita", "at": "08:00", "text": "four"})
        self.assertEqual(code, 200)
        self.assertEqual(self.post("/api/schedule-pause", {"team": "other", "id": res["id"], "paused": True}), (200, {"ok": True}))  # team ignored
        self.assertEqual({x["id"]: x["team"] for x in self.get_json("/api/schedules")}, {"abc123": "main", "def456": "main", three: "main", res["id"]: "main"})
        self.assertEqual(self.post("/api/schedule-add", {"to": "lead", "at": "08:00", "text": "x", "team": ""})[0], 400)

    def test_automations_migration_keeps_what_it_cannot_clear(self):
        mod = load_coteam("coteam_autoleft")
        mod.core.ROOT = self.root
        self.coteam("new-team", "Other")
        for t in ("main", "other"):
            f = self.root / "teams" / t / "team.json"
            f.write_text(json.dumps({**json.loads(f.read_text()), "schedules": [{"id": t, "to": "lead", "at": "09:00", "days": "daily", "text": t, "last": None}]}))
        sched = sys.modules["coteam_lib.schedules"]
        real = sched.write_json
        def fail_main(p, data, *a):
            if p == self.home / "team.json":
                raise OSError("disk full")
            real(p, data, *a)
        with unittest.mock.patch.object(sched, "write_json", fail_main):
            self.assertEqual([x["id"] for x in mod.schedules()], ["main", "other"])
        self.assertIn("schedules", json.loads((self.home / "team.json").read_text()))
        self.assertNotIn("schedules", json.loads((self.root / "teams" / "other" / "team.json").read_text()))
        self.assertEqual([x["id"] for x in mod.schedules()], ["main", "other"])  # the leftover list is never read again

    def test_automation_bad_team_json_skips_the_team(self):
        from datetime import datetime
        mod = load_coteam("coteam_autobad")
        mod.core.ROOT = self.root
        mod.use_team("main")
        patch = unittest.mock.patch.dict(os.environ, self.env)
        patch.start()
        self.addCleanup(patch.stop)
        sid = mod.schedule_add("lead", "09:00", "daily", "go", datetime(2026, 11, 9, 8, 0))
        good = (self.home / "team.json").read_text()
        for bad in ("{", "[]"):  # it may say archived: don't guess
            (self.home / "team.json").write_text(bad)
            with unittest.mock.patch.object(mod.messages, "kick") as kick:
                mod.run_schedules(datetime(2026, 11, 9, 9, 1))
            kick.assert_not_called()
            self.assertFalse((self.home / "queue" / "lead.jsonl").exists())
            got = mod.schedules()[0]
            self.assertEqual((got["error"], got["next"], got["last"]), ("team main's team.json can't be read", None, None))
            with self.assertRaises(mod.Err):
                mod.schedule_add("lead", "09:00", "daily", "no", team="main")
            with self.assertRaises(mod.Err):
                mod.schedule_run(sid, "you")
        (self.home / "team.json").write_text(good)
        with unittest.mock.patch.object(mod.messages, "kick"):
            mod.run_schedules(datetime(2026, 11, 9, 9, 2))
        self.assertIn("[schedule] go", (self.home / "queue" / "lead.jsonl").read_text())

    def test_schedule_commands_by_id_need_no_team(self):
        self.coteam("schedule", "add", "lead", "--at", "09:00", "go")
        sid = json.loads((self.root / "automations.json").read_text())[0]["id"]
        self.coteam("new-team", "Other")
        self.assertIn("no team given", self.coteam("schedule", "ls", ok=False).stderr)
        for args in (("pause",), ("resume",), ("edit", "--at", "10:00"), ("run",), ("rm",)):
            self.coteam("schedule", args[0], sid, *args[1:])
        self.assertEqual(json.loads((self.root / "automations.json").read_text()), [])
        self.wait_for(lambda: any(c["prompt"] == "[schedule] go" for c in self.calls_list()), "lead's turn")

    def test_schedule_edit_same_time_keeps_todays_run(self):
        from datetime import datetime
        mod = load_coteam("coteam_ssame")
        mod.core.ROOT = self.root
        mod.use_team("main")
        self.coteam("new-team", "Other")
        sid = mod.schedule_add("lead", "09:00", "mon-fri", "go", datetime(2026, 11, 9, 8, 0))
        late = datetime(2026, 11, 9, 9, 0, 10)  # due, and the runner hasn't been by yet
        # the page sends every field on each save, also on a move to another team
        mod.schedule_edit(sid, team="other", to="lead", at="09:00", days="Mon-Fri", text="go", at_time=late)
        got = mod.schedules()[0]
        self.assertEqual((got["team"], got["days"], got["last"]), ("other", "mon-fri", None))
        self.assertTrue(mod.schedule_due(got, late))
        for kw in ({"at": "08:00", "days": "mon-fri"}, {"at": "08:00", "days": "daily"}):  # a changed one still counts today as done
            mod.schedule_edit(sid, at_time=late, **kw)
            self.assertEqual(mod.schedules()[0]["last"], "2026-11-09", kw)
            mod.core.write_json(self.root / "automations.json", [{**mod.schedules()[0], "last": None}])

    def test_schedule_run_replies_with_the_automations_team(self):
        self.coteam("new-team", "Other")
        self.coteam("--team", "other", "schedule", "add", "lead", "--at", "09:00", "go")
        sid = json.loads((self.root / "automations.json").read_text())[0]["id"]
        self.background_api()
        # a tab opened before it moved still says main
        self.assertEqual(self.post("/api/schedule-run", {"team": "main", "id": sid}), (200, {"ok": True, "to": "lead", "started": True, "team": "other"}))
        self.wait_for(lambda: any(c["prompt"] == "[schedule] go" for c in self.calls_list()), "the turn")

    def test_schedule_name(self):
        mod = load_coteam("coteam_sname")
        mod.core.ROOT = self.root
        mod.use_team("main")
        lab = lambda text: mod.label({"text": text})
        self.assertEqual(lab("check Sentry"), "check Sentry")
        self.assertEqual(lab("## **Check** `the` > dashboard\nsecond line"), "Check the dashboard")  # markdown marks, first line only
        self.assertEqual(lab("\n\n  \n# Daily report\nmore"), "Daily report")  # blank lines first
        long = lab("summarize everything that happened in the Sentry projects overnight and report")
        self.assertEqual(long, "summarize everything that happened in the Sentry…")  # word boundary, <= 50 + ellipsis
        self.assertEqual(lab("x" * 80), "x" * 50 + "…")  # no space to cut at
        self.assertEqual(lab("a" * 50), "a" * 50)
        sid = mod.schedule_add("lead", "09:00", "daily", "# Plain *text*")
        self.assertEqual(mod.schedules()[0]["name"], "Plain text")
        self.assertNotIn("name", json.loads((self.root / "automations.json").read_text())[0])  # generated, not saved
        mod.schedule_edit(sid, name="  Morning  ")
        self.assertEqual(mod.schedules()[0]["name"], "Morning")
        mod.schedule_edit(sid, text="other")  # the saved name stays
        self.assertEqual(mod.schedules()[0]["name"], "Morning")
        mod.schedule_edit(sid, name="")  # back to the generated one
        self.assertEqual(mod.schedules()[0]["name"], "other")
        for bad in ("x" * 81, "two\nlines", "bell\x07", 5):
            with self.assertRaises(mod.Err):
                mod.schedule_edit(sid, name=bad)
            with self.assertRaises(mod.Err):
                mod.schedule_add("lead", "09:00", "daily", "t", name=bad)
        mod.schedule_edit(sid, name="x" * 80)
        mod.schedule_edit(sid, name="")
        self.assertEqual(len(mod.schedules()), 1)
        # API and CLI
        self.background_api()
        code, r = self.post("/api/schedule-add", {"to": "lead", "at": "09:00", "text": "api one", "name": "Named"})
        self.assertEqual(code, 200)
        self.assertEqual(self.post("/api/schedule-add", {"to": "lead", "at": "09:00", "text": "t", "name": "x" * 81})[0], 400)
        names = {x["id"]: x["name"] for x in self.get_json("/api/schedules?team=main")}
        self.assertEqual(names, {sid: "other", r["id"]: "Named"})
        self.assertEqual(self.post("/api/schedule-edit", {"id": sid, "name": "Edited"})[0], 200)
        self.assertEqual(self.post("/api/schedule-edit", {"id": sid, "name": "a\nb"})[0], 400)
        out = self.coteam("schedule", "add", "lead", "--at", "09:00", "--name", "From CLI", "body").stdout
        self.coteam("schedule", "edit", r["id"], "--name", "CLI edit")
        ls = self.coteam("schedule", "ls").stdout
        self.assertIn("Edited", ls)
        self.assertIn("From CLI", ls)
        self.assertIn("CLI edit", ls)
        self.coteam("schedule", "add", "lead", "--at", "09:00", "--name", "y" * 81, "body", ok=False)

    def test_schedule_claims_and_shared_lock(self):
        import threading
        from datetime import datetime
        mod = load_coteam("coteam_sched2")
        mod.core.ROOT = self.root
        mod.use_team("main")
        mon = datetime(2026, 11, 9, 10, 0)
        sid = mod.schedule_add("lead", "09:00", "daily", "go", datetime(2026, 11, 9, 8, 0))
        stale = mod.schedules()  # what a second server would have read before the first one claimed it
        sent = []
        sched = sys.modules["coteam_lib.schedules"]  # run_schedules looks send and schedules up in its own module
        with unittest.mock.patch.object(sched, "send", lambda *a, **k: sent.append(a + (k,))):
            mod.run_schedules(mon)
            with unittest.mock.patch.object(sched, "schedules", lambda: stale):
                mod.run_schedules(mon)  # stale snapshot, already claimed: no second send
            self.assertEqual(len(sent), 1)
            # sent like a human's message (no reply routing to a sender called "schedule"), labelled in the text
            self.assertEqual(sent[0][:3], ("lead", "[schedule] go", "you"))
            mod.edit_schedules(lambda lst: lst[0].update(last=None))
            mod.schedule_rm(sid)
            with unittest.mock.patch.object(mod, "schedules", lambda: stale):
                mod.run_schedules(mon)  # removed after the snapshot: no send
            self.assertEqual(len(sent), 1)
        # every team.json writer takes its lock, so two saves can't erase each other's change
        done = []
        with mod.locked("team.json"):
            for fn in (lambda: mod.apply_settings({"folder": "x"}), ):
                t = threading.Thread(target=lambda: (fn(), done.append(1)))
                t.start()
            time.sleep(0.5)
            self.assertEqual(done, [])  # waiting for the lock
        t.join(5)
        self.assertEqual(done, [1])
        info = json.loads((self.home / "team.json").read_text())
        self.assertEqual(info["folder"], "x")

    def test_rename_team(self):
        self.coteam("settings", "--folder", "Work", "--cap-usd", "5")
        self.coteam("settings", "--name", "  Fancy Team ")
        info = json.loads((self.home / "team.json").read_text())
        self.assertEqual((info["name"], info["folder"], info["cap_usd"]), ("Fancy Team", "Work", 5.0))
        self.assertTrue((self.home / "roster.json").exists())  # same folder, same id
        self.assertIn("name: Fancy Team", self.coteam("settings").stdout)
        for bad in ("", "  ", "x" * 61, "a\nb"):
            self.coteam("settings", "--name", bad, ok=False)
        self.coteam("settings", "--folder", "Other")  # no --name: the name stays
        self.assertEqual(json.loads((self.home / "team.json").read_text())["name"], "Fancy Team")
        mod = load_coteam("coteam_mod_rn")
        self.assertEqual(mod.clean_settings({"name": " N "}), {"name": "N"})
        mod.core.ROOT, mod.core.HOME = self.root, self.home
        mod.apply_settings({"name": None})  # never wipes it
        self.assertEqual(json.loads((self.home / "team.json").read_text())["name"], "Fancy Team")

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

    def test_switch_cli_keeps_the_price_of_old_codex_spend(self):
        self.coteam("hire", "bob", "--role", "x", "--cli", "codex", "--model", "gpt-6-astra")
        # a row from before turns recorded a model: priced by the roster. $10 in + $10 out
        row = {"member": "bob", "cli": "codex", "tokens_in": 1000000, "tokens_cached": 0, "tokens_out": 200000}
        (self.home / "usage.jsonl").write_text(json.dumps(row) + "\n")
        mod, _ = self.in_process()
        for cli in (None, "claude", "codex"):
            if cli:
                self.coteam("cli", "bob", cli)
            self.assertEqual(mod.read_usage()["total"]["cost_usd"], 20, cli)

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

    def test_groups(self):
        self.coteam("hire", "bob", "--role", "x", "--groups", "web")
        roster = lambda: json.loads((self.home / "roster.json").read_text())  # noqa: E731
        (self.home / "groups" / "db.md").write_text("We use Postgres.")
        self.coteam("groups", "Bob", " db, web,db,")  # display name; spaces, repeats and empty parts dropped
        self.assertEqual(roster()["bob"]["groups"], ["db", "web"])
        for bad in ("db,A/b", "../x"):
            self.assertIn("bad name", self.coteam("groups", "bob", bad, ok=False).stderr)
        self.coteam("groups", "nobody", "db", ok=False)
        self.assertEqual(roster()["bob"]["groups"], ["db", "web"])
        system = lambda i: self.calls_list()[i]["argv"][self.calls_list()[i]["argv"].index("--append-system-prompt") + 1]  # noqa: E731
        self.coteam("say", "bob", "one")
        self.wait_for(lambda: len(self.calls_list()) == 1, "turn in db")
        self.assertIn("Context for group db:\nWe use Postgres.", system(0))
        self.assertNotIn("Member groups:", system(0))  # the rule is the lead's
        self.wait_idle("bob")
        self.coteam("groups", "bob", "")
        self.assertEqual(roster()["bob"]["groups"], [])
        self.coteam("say", "bob", "two")
        self.wait_for(lambda: len(self.calls_list()) == 2, "turn in no group")
        self.assertNotIn("Context for group", system(1))
        self.assertIn("groups set to none", (self.home / "logs" / "bob.jsonl").read_text())
        # a lead hired before the rule keeps its old copy of lead.md and still gets it, once
        (self.home / "roles" / "lead.md").write_text("Team lead, old copy.\n")
        self.coteam("say", "lead", "hi")
        self.wait_for(lambda: len(self.calls_list()) == 3, "lead's turn")
        self.assertEqual(system(2).count("Member groups:"), 1)
        self.assertIn("coteam groups <member> a,b", system(2))
        self.assertNotIn("coteam groups", (ROOT / "lead.md").read_text())  # or a new lead would read it twice

    def test_bad_group_file_is_left_out_of_the_turn(self):
        self.coteam("hire", "bob", "--role", "x", "--groups", "pipe,planted,linked,huge,binary,absent,db")
        groups, secret = self.home / "groups", self.tmp / "secret"
        secret.write_text("SECRET")
        os.mkfifo(groups / "pipe.md")  # an open that waits for a writer would hang the turn
        (groups / "planted.md").symlink_to(secret)
        os.link(secret, groups / "linked.md")
        (groups / "huge.md").write_text("x" * 65537)
        (groups / "binary.md").write_bytes(b"\xff")
        (groups / "db.md").write_text("We use Postgres.")
        self.coteam("say", "bob", "one")
        self.wait_for(lambda: len(self.calls_list()) == 1, "the turn to start")
        argv = self.calls_list()[0]["argv"]
        system = argv[argv.index("--append-system-prompt") + 1]
        self.assertEqual(re.findall(r"Context for group (\S+):", system), ["db"])
        self.assertIn("We use Postgres.", system)
        self.assertNotIn("SECRET", system)

    def test_team_files_are_utf8_whatever_the_locale(self):
        code = """if True:
            import locale, sys
            from pathlib import Path
            sys.path.insert(0, sys.argv[1])
            from coteam_lib import core
            assert "utf" not in locale.getpreferredencoding(False).lower(), locale.getpreferredencoding(False)
            core.HOME = Path(sys.argv[2]).resolve()
            core.write_safe(core.path("shared.md"), "caf\\u00e9")
            with core.open_safe(core.path("shared.md"), "a") as f:
                f.write(" \\u2713")
            assert core.read("shared.md") == "caf\\u00e9 \\u2713", ascii(core.read("shared.md"))
        """
        env = {**self.env, "LC_ALL": "en_US.ISO8859-1", "PYTHONUTF8": "0", "PYTHONCOERCECLOCALE": "0"}  # without that locale it's ASCII
        r = subprocess.run([sys.executable, "-c", code, str(ROOT), str(self.home)], env=env, capture_output=True, text=True)
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual((self.home / "shared.md").read_bytes(), "caf\u00e9 \u2713".encode())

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

    def test_planted_logs_queues_and_json_files_are_not_followed(self):
        self.coteam("hire", "bob", "--role", "x")
        self.coteam("hire", "ann", "--role", "x")
        self.coteam("say", "ann", "hi")
        self.wait_for(lambda: len(self.calls_list()) == 1, "ann's first turn")
        self.wait_idle("ann")
        self.slow_turn(self.home, "bob")  # busy: its background tasks are read
        self.addCleanup(subprocess.run, [sys.executable, str(COTEAM), "stop", "bob"], env=self.env, capture_output=True)  # if it fails
        out, logs = self.tmp / "outside", self.home / "logs"
        out.mkdir()
        (out / "secret.txt").write_text("SECRET")
        entry = {"ts": "2099-01-01T00:00:00+00:00", "from": "you", "kind": "msg", "text": "SECRET https://secret.example"}
        planted = {  # where a member plants it: what coteam would show or run if it followed the link
            logs / "ann.jsonl": json.dumps(entry) + "\n", self.home / "queue" / "ann.jsonl": json.dumps({"id": "x", **entry}) + "\n",
            logs / "bob.background.json": json.dumps([{"id": "bg1", "description": "SECRET", "out": str(out / "secret.txt")}]),
            logs / "files.json": json.dumps({str(out / "secret.txt"): {"by": "ann", "ts": "2099-01-01T00:00:00+00:00"}}),
            self.home / "pins" / "ann.json": json.dumps([{"key": "k", "who": "SECRET", "ts": "t", "text": "SECRET"}]),
            logs / "ann.commands.json": json.dumps([{"name": "SECRET"}])}
        with socket.socket() as sk:
            sk.bind(("127.0.0.1", 0))
            port = sk.getsockname()[1]
        server = subprocess.Popen([sys.executable, str(COTEAM), "ui", "--port", str(port)], env=self.env, stdout=subprocess.PIPE, text=True)
        self.addCleanup(server.wait)
        self.addCleanup(server.kill)
        server.stdout.readline()

        def call(url, body=None):
            url, body = as_main(url, body)
            req = urllib.request.Request(f"http://127.0.0.1:{port}{url}", data=None if body is None else json.dumps(body).encode(),
                                         headers={"Content-Type": "application/json"} if body is not None else {})
            try:
                with urllib.request.urlopen(req, timeout=10) as r:  # a fifo read would hang here
                    return r.status, r.read().decode()
            except urllib.error.HTTPError as e:
                return e.code, e.read().decode()
        (self.home / "pins").mkdir(exist_ok=True)
        for i, plant in enumerate((os.mkfifo, None)):
            for f, text in planted.items():
                f.unlink(missing_ok=True)
                if plant:
                    plant(f)
                else:
                    (out / f"{i}-{f.name}").write_text(text)
                    f.symlink_to(out / f"{i}-{f.name}")
            for url in ("/api/members", "/api/overview", "/api/log/ann?after=0", "/api/log/ann?limit=200", "/api/queue/ann",
                        "/api/files", "/api/links", "/api/pins/ann", "/api/commands?name=ann", f"/api/file?path={out / 'secret.txt'}"):
                code, body = call(url)
                self.assertEqual(code, 404 if "/file?" in url else 200, (url, body))
                self.assertNotIn("SECRET", body, url)
            self.assertEqual(call("/api/bgstop", {"name": "bob", "id": "bg1"})[0], 400)
            self.assertIn("isn't running", call("/api/bgstop", {"name": "bob", "id": "bg1"})[1])
            subprocess.run([sys.executable, str(COTEAM), "_drain", "ann"], env=self.env, timeout=20, check=True)  # no hang, no turn
        self.assertEqual(len(self.calls_list()), 2)  # ann's first turn and bob's slow one
        self.assertFalse(any("SECRET" in c["prompt"] for c in self.calls_list()))
        self.coteam("stop", "bob")
        self.wait_idle("bob")

    def test_files_json_written_by_a_member_cant_break_turns_or_the_page(self):
        mod = load_coteam("coteam_mod2")
        mod.core.ROOT, mod.core.HOME = self.root, self.home
        f = mod.run_file("files.json")
        good = {"by": "lead", "ts": "2026-01-01T00:00:00+00:00"}
        for text, want in (("[]", None), ("nope", None), ('{"a": 1}', {}), (json.dumps({"/a.pdf": good, "/b": {"by": "../../x", "ts": "t"},
                           "/c": {"by": 1, "ts": "t"}, "/d": {"by": "lead", "ts": 5}, "/e": {"by": "lead"}}), {"/a.pdf": good})):
            f.write_text(text)
            self.assertEqual(mod.read_files(), want, text)
            mod.record_files("lead", str(self.tmp), [], "")  # a turn's record still works: a list here was a TypeError
            self.assertEqual([x["path"] for x in mod.team_files()], list(want or {}))  # nothing that would raise
        with self.assertRaises(mod.Err):  # a ".." can't walk out of the root either, whatever names the path
            mod.open_safe(mod.path("logs", "..", "..", "..", "..", "x"), "rb")
        # members can write logs/, so the list lives in the run folder: one a member writes there (or swaps in with
        # its own logs/ folder, which a lock on the file alone can't stop) lists nothing
        f.write_text(json.dumps({"/a": good}))
        (self.home / "logs" / "files.json").write_text(json.dumps({str(self.tmp / "secret"): good}))
        self.assertEqual(mod.read_files(), {"/a": good})

    def test_a_queue_that_cant_be_read_isnt_rewritten(self):
        if os.geteuid() == 0:
            self.skipTest("root reads a chmod 0 file")
        mod, q = self.in_process()[0], self.home / "queue" / "lead.jsonl"
        q.parent.mkdir(exist_ok=True)
        q.write_text('{"id": "a", "ts": "t", "from": "you", "kind": "msg", "text": "pending"}\n')
        q.chmod(0)  # a failed read, not a missing file
        self.addCleanup(q.chmod, 0o600)
        with self.assertRaises(mod.Err):  # it used to read as empty, so the queue became just the new message
            mod.send("lead", "next up", frm="coteam", first=True, held=True)
        q.chmod(0o600)
        self.assertIn("pending", q.read_text())
        self.assertNotIn("next up", q.read_text())
        q.unlink()
        mod.send("lead", "next up", frm="coteam", first=True, held=True)  # a missing queue is just empty
        self.assertIn("next up", q.read_text())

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

    def test_pins_that_cant_be_read_arent_written_over(self):
        mod, p = self.in_process()[0], self.home / "pins" / "lead.json"
        p.parent.mkdir(exist_ok=True)
        for text in ("", "  \n", "[nope"):
            p.write_text(text)
            with self.assertRaises(ValueError):
                mod.set_pin("lead", "k", "you", "t", "hi", True)
            self.assertEqual(p.read_text(), text)
        p.unlink()
        p.symlink_to(self.tmp / "elsewhere.json")
        (self.tmp / "elsewhere.json").write_text("[]")
        with self.assertRaises(mod.Err):
            mod.set_pin("lead", "k", "you", "t", "hi", True)
        self.assertTrue(p.is_symlink())
        self.assertEqual(mod.read_pins("lead"), [])  # the page still shows the chat
        p.unlink()
        self.assertEqual([x["key"] for x in mod.set_pin("lead", "k", "you", "t", "hi", True)], ["k"])

    def test_bad_pins_are_dropped_and_not_written_over(self):
        mod, p = self.in_process()[0], self.home / "pins" / "lead.json"
        p.parent.mkdir(exist_ok=True)
        good = {"key": "k", "who": "you", "ts": "t", "text": "hi"}
        bad = ['{"key": "n", "who": "you", "ts": NaN, "text": "x"}', '{"key": "i", "who": "you", "ts": "t", "text": 1e999}',
               '{"key": "l", "who": ["you"], "ts": "t", "text": "x"}', '{"key": "short"}', '"x"', "null"]
        for text, want in (("[%s]" % ", ".join([json.dumps(good), *bad]), [good]), ('{"key": "k"}', []), ("{}", []), ("Infinity", []), ("[" * 100000, [])):
            p.write_text(text)
            self.assertEqual(mod.read_pins("lead"), want, text[:40])
            with self.assertRaises(ValueError):  # an edit would lose what was dropped
                mod.set_pin("lead", "new", "you", "t", "hi", True)
            self.assertEqual(p.read_text(), text)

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

    def test_planted_team_files_are_not_followed(self):
        for name in ("bob", "cat", "dan"):
            self.coteam("hire", name, "--role", "x")
        roles, shared, secret = self.home / "roles", self.home / "shared.md", self.tmp / "secret"
        secret.write_text("SECRET")
        shared.unlink()
        shared.symlink_to(secret)
        for name in ("bob", "cat", "dan"):
            (roles / f"{name}.md").unlink()
        os.mkfifo(roles / "bob.md")  # an open that waits for a writer would hang the turn
        os.link(secret, roles / "cat.md")
        (roles / "dan.md").write_bytes(b"caf\xff\r\nline two\r\n")  # bad bytes don't fail it either; newlines as read_text
        system = lambda: [c["argv"][c["argv"].index("--append-system-prompt") + 1] for c in self.calls_list()]  # noqa: E731
        for i, name in enumerate(("bob", "cat", "dan")):
            self.coteam("say", name, "one")
            self.wait_for(lambda: len(self.calls_list()) == i + 1, f"{name}'s turn")
            self.assertNotIn("SECRET", system()[i])
            self.wait_idle(name)
        self.assertIn("Your role:\ncaf\ufffd\nline two\n\n", system()[2])
        with socket.socket() as sk:
            sk.bind(("127.0.0.1", 0))
            port = sk.getsockname()[1]
        server = subprocess.Popen([sys.executable, str(COTEAM), "ui", "--port", str(port)], env=self.env, stdout=subprocess.PIPE, text=True)
        self.addCleanup(server.wait)
        self.addCleanup(server.kill)
        server.stdout.readline()

        def view():
            for url in ("/api/members?team=main", "/api/settings?team=main", "/api/overview"):
                with urllib.request.urlopen(f"http://127.0.0.1:{port}{url}", timeout=10) as r:
                    body = r.read().decode()
                self.assertEqual(r.status, 200, url)
                self.assertNotIn("SECRET", body, url)
        view()
        outside = self.tmp / "outside"  # the whole folder swapped for a link
        outside.mkdir()
        for name in ("lead", "bob", "cat", "dan"):
            (outside / f"{name}.md").write_text("SECRET")
        shutil.rmtree(roles)
        roles.symlink_to(outside)
        view()

    def test_groups_in_settings(self):
        self.coteam("hire", "bob", "--role", "x", "--groups", "web,db")
        self.coteam("hire", "ann", "--role", "x", "--groups", "web")
        self.coteam("fire", "ann")
        (self.home / "groups" / "web.md").write_text("Use npm.\n")
        secret = self.tmp / "secret"
        secret.write_text("SECRET")
        (self.home / "groups" / "planted.md").symlink_to(secret)  # not followed: not listed, not written
        os.mkfifo(self.home / "groups" / "pipe.md")  # reading it would hang the server
        os.link(secret, self.home / "groups" / "linked.md")
        (self.home / "groups" / "huge.md").write_text("x" * 65537)  # shown cut short, a Save would truncate it
        (self.home / "groups" / "binary.md").write_bytes(b"\xff")
        (self.home / "groups" / "folder.md").mkdir()
        self.coteam("hire", "cat", "--role", "x", "--groups", "pipe,huge")  # nor listed as an empty group a Save would write over
        (self.home / "groups" / "Not A Group.md").write_text("x")
        with socket.socket() as sk:
            sk.bind(("127.0.0.1", 0))
            port = sk.getsockname()[1]
        server = subprocess.Popen([sys.executable, str(COTEAM), "ui", "--port", str(port)], env=self.env, stdout=subprocess.PIPE, text=True)
        self.addCleanup(server.kill)
        server.stdout.readline()

        def call(url, body=None):
            url, body = as_main(url, body)
            req = urllib.request.Request(f"http://127.0.0.1:{port}{url}", data=None if body is None else json.dumps(body).encode(),
                                         headers={"Content-Type": "application/json"} if body is not None else {})
            try:
                with urllib.request.urlopen(req, timeout=10) as r:
                    return r.status, json.loads(r.read())
            except urllib.error.HTTPError as e:
                return e.code, json.loads(e.read())
        web = {"name": "web", "text": "Use npm.", "members": ["bob"]}
        db = {"name": "db", "text": "", "members": ["bob"]}  # a member's group with no file yet
        self.assertEqual(call("/api/groups"), (200, [db, web]))
        self.assertEqual(call("/api/group-save", {"name": "web", "text": " Use yarn. "})[0], 200)
        self.assertEqual((self.home / "groups" / "web.md").read_text(), "Use yarn.\n")
        self.assertEqual(call("/api/group-save", {"name": "Data Team", "text": "SQL", "new": True}), (200, {"ok": True, "name": "data-team"}))
        self.assertEqual((self.home / "groups" / "data-team.md").read_text(), "SQL\n")
        for taken in ("web", "pipe", "huge", "planted"):
            self.assertIn("already exists", call("/api/group-save", {"name": taken, "text": "gone", "new": True})[1]["error"], taken)
        self.assertIn("at most 64 KB", call("/api/group-save", {"name": "web", "text": "x" * 65536})[1]["error"])
        self.coteam("fire", "cat")
        for bad in ({"name": "../shared"}, {"name": "../shared", "new": True}, {"name": "Web"}, {"name": "", "new": True},
                    {"name": "planted"}, {"name": "linked"}, {"name": "pipe"}):
            self.assertEqual(call("/api/group-save", {**bad, "text": "bad"})[0], 400, bad)
        self.assertEqual((secret.read_text(), (self.home / "groups" / "web.md").read_text()), ("SECRET", "Use yarn.\n"))
        # the whole folder swapped for a symlink: nothing behind it is listed or written
        folder, outside = self.home / "groups", self.tmp / "outside"
        outside.mkdir()
        (outside / "leak.md").write_text("SECRET")
        folder.rename(self.home / "groups.real")
        folder.symlink_to(outside)
        status, out = call("/api/groups")
        self.assertEqual(status, 400)
        self.assertNotIn("SECRET", json.dumps(out))
        for new in (True, False):
            self.assertEqual(call("/api/group-save", {"name": "leak", "text": "bad", "new": new})[0], 400)
        self.assertEqual([(p.name, p.read_text()) for p in outside.iterdir()], [("leak.md", "SECRET")])
        folder.unlink()
        (self.home / "groups.real").rename(folder)
        self.coteam("archive", "main")
        self.assertEqual(call("/api/group-save", {"name": "web", "text": "late"})[0], 400)
        listed = {g["name"]: (g["text"], sorted(g["members"])) for g in call("/api/groups")[1]}
        self.assertEqual(listed["web"], ("Use yarn.", ["ann", "bob"]))  # read-only, and the fired members still show
        page = page_text()
        self.assertIn('  fillMemberGroups(stale);  // not awaited', page)  # a failing /api/groups must not stop the rest of Settings
        self.assertIn('$("mg-box").inert = old', page)
        self.assertIn("#mg-box .actions, #mg-new", page)

    def test_icon(self):
        roster = lambda: json.loads((self.home / "roster.json").read_text())  # noqa: E731
        self.coteam("hire", "tess", "--role", "QA: tests the pages", "--icon", "🧪")
        self.coteam("hire", "dee", "--role", "Writes the docs")
        self.coteam("hire", "zed", "--role", "Something else")
        for bad in ("abc", "a b", "🧪🧪🧪🧪🧪🧪🧪🧪🧪", "x🧪", "7"):
            self.coteam("hire", "bad", "--role", "x", "--icon", bad, ok=False)
        self.assertEqual(roster()["tess"]["icon"], "🧪")
        self.assertIsNone(roster()["dee"]["icon"])
        # the fallback is computed on read, never stored
        import importlib.machinery, importlib.util
        spec = importlib.util.spec_from_loader("coteam_mod", importlib.machinery.SourceFileLoader("coteam_mod", str(COTEAM)))
        mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mod)
        self.assertEqual([mod.icon_of(n, {}, r) for n, r in (("lead", "x"), ("a", "Team lead for X"), ("b", "QA engineer"), ("c", "Code reviewer"), ("d", "Writes docs"),
                                                              ("e", "Bug fixer"), ("f", "UI work"), ("g", "API server"), ("h", "Advisor"), ("i", "Gardener"))],
                         ["🧭", "🧭", "🧪", "🔍", "📝", "🔧", "🎨", "🛠️", "💬", "👤"])
        self.coteam("icon", "zed", "🎯")
        self.assertEqual(roster()["zed"]["icon"], "🎯")
        self.coteam("icon", "zed", "nope", ok=False)
        self.coteam("icon", "nobody", "🎯", ok=False)
        self.coteam("icon", "zed", "default")
        self.assertIsNone(roster()["zed"]["icon"])
        self.assertIn("icon set to default", (self.home / "logs" / "zed.jsonl").read_text())
        # the page's data carries the icon, set or guessed
        with socket.socket() as sk:
            sk.bind(("127.0.0.1", 0))
            port = sk.getsockname()[1]
        server = subprocess.Popen([sys.executable, str(COTEAM), "ui", "--port", str(port)], env=self.env, stdout=subprocess.PIPE, text=True)
        self.addCleanup(server.kill)
        server.stdout.readline()
        get = lambda url: json.loads(urllib.request.urlopen(f"http://127.0.0.1:{port}{url}").read())  # noqa: E731
        icons = {m["name"]: m["icon"] for m in get("/api/members?team=main")}
        self.assertEqual((icons["lead"], icons["tess"], icons["dee"], icons["zed"]), ("🧭", "🧪", "📝", "👤"))
        over = {m["name"]: m["icon"] for t in get("/api/overview")["teams"] if t["id"] == "main" for m in t["members"]}
        self.assertEqual((over["tess"], over["dee"]), ("🧪", "📝"))
        req = urllib.request.Request(f"http://127.0.0.1:{port}/api/hire", headers={"Content-Type": "application/json"},
                                     data=json.dumps({"team": "main", "name": "lst", "role": "x", "icon": ["🧪"]}).encode())
        with self.assertRaises(urllib.error.HTTPError) as ctx:  # not coerced to "['🧪']"
            urllib.request.urlopen(req)
        self.assertEqual(ctx.exception.code, 400)
        self.assertNotIn("lst", json.loads((self.home / "roster.json").read_text()))
        # a template keeps an explicit icon only
        self.coteam("template-save", "withicons")
        saved = {m["name"]: m.get("icon") for m in json.loads((self.root / "templates" / "withicons.json").read_text())["members"]}
        self.assertEqual((saved["tess"], saved["dee"]), ("🧪", None))

    def test_hue(self):
        file = self.home / "roster.json"
        hues = lambda: {n: m.get("hue") for n, m in json.loads(file.read_text()).items()}  # noqa: E731
        for n in ("ann", "bob", "cat"):
            self.coteam("hire", n, "--role", "x")
        first = hues()
        self.assertEqual(first, {"lead": 0, "ann": 1, "bob": 2, "cat": 3})
        self.coteam("fire", "bob")
        self.assertEqual(hues(), first)  # firing moves no one
        self.coteam("hire", "dan", "--role", "x")
        self.assertEqual(hues(), {**first, "dan": 2})  # the freed slot
        self.coteam("hire", "bob", "--role", "x")
        self.assertEqual(hues()["bob"], 2)  # a re-hire keeps its own, shared or not
        more = ("eve", "fay", "gus", "hal", "jo", "kim", "lee", "max", "ned")
        for n in more:  # past 12, the least used, lowest first
            self.coteam("hire", n, "--role", "x")
        self.assertEqual([hues()[n] for n in more], [*range(4, 12), 0])

        def legacy():
            r = json.loads(file.read_text())
            for m in r.values():
                m.pop("hue", None)
            file.write_text(json.dumps(r))

        self.coteam("fire", "ann")
        # ann (fired) is filled after the active ones, with the slot the fewest of all members use
        want = {"lead": 0, "ann": 1, "bob": 1, "cat": 2, "dan": 3, **dict(zip(more, [*range(4, 12), 0]))}
        with socket.socket() as sk:
            sk.bind(("127.0.0.1", 0))
            port = sk.getsockname()[1]
        server = subprocess.Popen([sys.executable, str(COTEAM), "ui", "--port", str(port)], env=self.env, stdout=subprocess.PIPE, text=True)
        self.addCleanup(server.kill)
        server.stdout.readline()
        get = lambda url: json.loads(urllib.request.urlopen(f"http://127.0.0.1:{port}{url}").read())  # noqa: E731
        for url, rows in (("/api/members?team=main", lambda d: d),
                          ("/api/overview", lambda d: next(t for t in d["teams"] if t["id"] == "main")["members"])):
            legacy()
            for _ in range(2):  # the first read stores them, the next serves the same
                got = {m["name"]: m["hue"] for m in rows(get(url))}
                self.assertEqual(got, {n: want[n] for n in got})
                self.assertEqual(hues(), want)
        import fcntl
        legacy()  # someone holds the roster lock (hire, through its git checkout): served from memory at once, nothing written
        with open(self.home / "locks" / "roster", "a") as held:
            fcntl.flock(held, fcntl.LOCK_EX)
            before = file.read_bytes()
            for url, rows in (("/api/members?team=main", lambda d: d),
                              ("/api/overview", lambda d: next(t for t in d["teams"] if t["id"] == "main")["members"])):
                got = {m["name"]: m["hue"] for m in rows(json.loads(urllib.request.urlopen(f"http://127.0.0.1:{port}{url}", timeout=10).read()))}
                self.assertEqual(got, {n: want[n] for n in got})
            self.assertEqual(file.read_bytes(), before)
        legacy()  # a hire fills them too, before it picks its own
        self.coteam("hire", "ivy", "--role", "x")
        self.assertEqual(hues(), {**want, "ivy": 1})
        self.coteam("archive", "main")
        legacy()
        before = file.read_bytes()
        got = [m["hue"] for m in get("/api/members?team=main")]  # all fired: still spread over the palette
        self.assertEqual((len(got), len(set(got))), (15, 12))
        self.assertEqual([m["hue"] for m in get("/api/members?team=main")], got)
        get("/api/overview")
        self.assertEqual(file.read_bytes(), before)  # read-only: never written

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
        self.assertRegex(out, r"bob +\$ +0\.75 +3,030 in +150 out +3 turns")
        self.assertRegex(out, r"harry +\$ +0\.00 +4,000 in +60 out +2 turns")
        self.assertRegex(out, r"TOTAL +\$ +0\.75 +7,030 in +210 out +5 turns")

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

    def test_every_result_is_its_own_reply(self):
        # a background command ending after the first result makes claude emit a second one in the same run
        self.coteam("hire", "rita", "--role", "x", "--repo", str(self.repo))
        replies = lambda: [e["text"] for e in self.log("lead") if e["from"] == "rita" and e["kind"] == "reply"]  # noqa: E731
        for text, want in [
                ("ping", ["echo: [from lead]\nping"]),                       # normal turn: unchanged
                ("TWO", ["echo: [from lead]\nTWO", "second report"]),        # both, in order, no interim text
                ("SAME", ["echo: [from lead]\nSAME"]),                       # a repeated result is sent once
                ("LATERFAIL", ["echo: [from lead]\nLATERFAIL"])]:            # a later error keeps the report
            before = len(replies())
            self.coteam("say", "rita", text, COTEAM_MEMBER="lead")
            self.wait_for(lambda: len(replies()) == before + len(want), f"replies to {text}")
            self.assertEqual(replies()[before:], want)
        self.wait_for(lambda: any("a later result failed" in e["text"] for e in self.log("rita") if e["kind"] == "error"), "later error")
        rows = [json.loads(x) for x in (self.home / "usage.jsonl").read_text().splitlines()]
        self.assertEqual(sum(r["turns"] for r in rows if r["member"] == "rita"), 4)  # four messages, six results
        self.assertEqual(sum(e["text"] == "second report" and e["kind"] != "result" for e in self.log("rita")), 1)  # logged, though no text event said it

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

    def test_reply_arrives_before_the_process_ends(self):
        gate = self.bg_turn()
        self.assertTrue(self.alive(int((self.root / "teams" / ".run-main" / "rita.pid").read_text().split()[0])))
        self.assertEqual(self.rita_replies(), ["echo: [from lead]\nBGRUN"])
        self.assertIn("made.txt", (self.root / "teams" / ".run-main" / "files.json").read_text())  # recorded with the first result, like the usage row
        usage = lambda: [json.loads(x)["turns"] for x in (self.home / "usage.jsonl").read_text().splitlines() if '"rita"' in x]  # noqa: E731
        self.assertEqual(usage(), [1])
        # still running: a new message waits in the queue instead of starting a second process in the session
        self.coteam("say", "rita", "next")
        self.assertRegex(self.coteam("ls").stdout, r"rita\b.* busy ")
        self.assertIn('"next"', (self.home / "queue" / "rita.jsonl").read_text())
        time.sleep(0.3)
        rita_calls = lambda: [c for c in self.calls_list() if c["member"] == "rita"]  # noqa: E731
        self.assertEqual(len(rita_calls()), 1)
        self.assertEqual(self.rita_replies(), ["echo: [from lead]\nBGRUN"])
        gate.write_text("")
        self.wait_for(lambda: self.rita_replies()[1:] == ["second report"], "the follow-up")
        self.assertEqual(usage()[:2], [1, 0])  # the follow-up costs money but isn't another turn
        self.wait_for(lambda: len(rita_calls()) == 2, "the queued message's turn")
        self.assertEqual(self.rita_replies(), ["echo: [from lead]\nBGRUN", "second report"])  # the human's "next" gets no reply
        self.assertFalse(any(e["kind"] == "error" for e in self.log("rita")))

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

    def test_model_changed_during_a_turn_keeps_no_old_last_model(self):
        gate = self.bg_turn(model="haiku")  # rita has answered; the turn runs until the gate opens
        self.coteam("model", "rita", "default")
        mine = lambda: json.loads((self.home / "roster.json").read_text())["rita"]
        gate.write_text("")
        self.wait_idle("rita")
        self.assertEqual(mine()["last_model"], "")  # the old model's, so the page would show it as the default
        self.coteam("say", "rita", "again")  # an undisturbed turn still records what it ran on
        self.wait_for(lambda: mine()["last_model"] == "claude-default", "the next turn's model")

    def test_background_tasks_listed_while_running(self):
        gate = self.bg_turn()
        background = self.background_api()
        self.wait_for(lambda: background(), "the task")
        (task,) = background()
        self.assertEqual(task["description"], "rspec spec/models")
        self.assertTrue(task["since"])
        self.wait_for(lambda: background()[0].get("id") == "bg1", "the id that makes it stoppable")
        gate.write_text("")  # the command ends: the CLI's list empties, then the process exits
        self.wait_for(lambda: not (self.root / "teams" / ".run-main" / "rita.pid").exists(), "exit")
        self.assertEqual(background(), [])
        self.assertFalse((self.home / "logs" / "rita.background.json").exists())  # cleared at exit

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

    def bgtail(self, id):
        try:
            with urllib.request.urlopen(f"http://127.0.0.1:{self.api_port}/api/bgtail?team=main&name=rita&id={id}", timeout=5) as r:
                return r.status, json.loads(r.read())
        except urllib.error.HTTPError as e:
            return e.code, json.loads(e.read())

    def test_background_output_tail(self):
        gate = self.bg_turn()
        background = self.background_api()
        self.wait_for(lambda: background() and background()[0].get("id"), "the task")
        (task,) = background()
        self.assertEqual(task["command"], "bundle exec rspec spec/models")  # the Bash call's own input, matched by tool_use id
        out = Path(task["out"])
        self.assertEqual(self.bgtail("bg1"), (200, {"text": ""}))  # nothing written yet: the page says "no output yet"
        with open(out, "a") as f:  # a big file: only its last 16 KB are read; colours and a progress bar's redraws go
            f.write("x" * 100000 + "\n" + "".join(f"line {i}\n" for i in range(30)) + "10%\r50%\r\x1b[32m100%\x1b]0;title\x07 done\x1b[0m\n\n")
        code, body = self.bgtail("bg1")
        self.assertEqual(code, 200, body)
        self.assertEqual(body["text"].split("\n"), [f"line {i}" for i in range(16, 30)] + ["100% done"])
        self.assertEqual(self.bgtail("nope"), (400, {"error": "that background task isn't running any more"}))
        # what the member could put in the file's place: a symlink, a hard link, a fifo; none is read
        secret = self.tmp / "secret"
        secret.write_text("secret")
        out.rename(out.with_name("saved"))
        for make in (lambda: out.symlink_to(secret), lambda: os.link(secret, out), lambda: os.mkfifo(out)):
            make()
            self.assertEqual(self.bgtail("bg1"), (400, {"error": "can't read that task's output"}))
            out.unlink()
        (out.parent / "saved").rename(out)
        # a symlink at any folder below the temp root: claude-<uid>, the workdir's, the session's, tasks
        for d in (out.parents[3], out.parents[2], out.parents[1], out.parent):
            d.rename(d.with_name("moved"))
            d.symlink_to(d.with_name("moved"))
            self.assertEqual(self.bgtail("bg1"), (400, {"error": "can't read that task's output"}), d)
            d.unlink()
            d.with_name("moved").rename(d)
        out.write_text("not via a link")
        # a background.json the member rewrote: a file with the right ending outside the derived folder, a climb, a relative path
        bgfile = self.home / "logs" / "rita.background.json"
        saved = bgfile.read_text()
        elsewhere = self.tmp / "elsewhere" / out.parents[1].name / "tasks" / "bg1.output"
        elsewhere.parent.mkdir(parents=True)
        elsewhere.write_text("secret")
        for p in (str(secret), str(elsewhere), str(out.parent / ".." / ".." / out.parents[1].name / "tasks" / "bg1.output"), "tasks/bg1.output"):
            bgfile.write_text(json.dumps([{**task, "out": p}]))
            self.assertEqual(self.bgtail("bg1"), (400, {"error": "that task's output isn't in the CLI's tasks folder"}), p)
        bgfile.write_text(saved)
        self.assertEqual(self.bgtail("bg1"), (200, {"text": "not via a link"}))
        # the temp root swapped for a link to another tree after the first read: the walk still starts in the original
        tmp, other = Path(self.env["CLAUDE_CODE_TMPDIR"]), self.tmp / "other tmp"
        (other / out.relative_to(os.path.realpath(tmp))).parent.mkdir(parents=True)
        (other / out.relative_to(os.path.realpath(tmp))).write_text("from the other tree")
        tmp.rename(self.tmp / "orig tmp")
        tmp.symlink_to(other)
        self.assertEqual(self.bgtail("bg1"), (200, {"text": "not via a link"}))
        tmp.unlink()
        (self.tmp / "orig tmp").rename(tmp)
        gate.write_text("")
        self.wait_for(lambda: not (self.root / "teams" / ".run-main" / "rita.pid").exists(), "exit")
        self.assertEqual(self.bgtail("bg1")[0], 400)  # not running any more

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

    def test_a_working_member_shows_its_plan_until_the_turn_ends(self):
        self.env.pop("CLAUDE_CODE_ENABLE_TODO_TOOLS", None)
        self.env.pop("CLAUDE_CODE_ENABLE_TASKS", None)
        self.env["FAKE_GATE"] = str(self.tmp / "gate")
        self.coteam("hire", "rita", "--role", "x", "--repo", str(self.repo))
        self.coteam("hire", "cody", "--role", "x", "--cli", "codex", "--repo", str(self.repo))
        self.background_api()
        get = lambda p: json.loads(urllib.request.urlopen(f"http://127.0.0.1:{self.api_port}{p}").read())  # noqa: E731
        rows = lambda: {m["name"]: m["plan"] for m in get("/api/members?team=main")}  # noqa: E731
        tree = lambda: {m["name"]: m["plan"] for t in get("/api/overview")["teams"] for m in t["members"]}  # noqa: E731
        claude = [{"text": "Read the code", "status": "completed"}, {"text": "Fixing it", "status": "in_progress"},
                  {"text": "Test it", "status": "pending"}]
        codex = [{"text": "Read the code", "status": "completed"}, {"text": "Fix it", "status": "pending"}]
        for name in ("rita", "cody"):
            self.coteam("say", name, "TODOS", COTEAM_MEMBER="lead")
        self.wait_for(lambda: rows()["rita"] == claude and rows()["cody"] == codex, "both plans")
        self.assertEqual((tree()["rita"], tree()["cody"], tree()["lead"]), (claude, codex, []))
        (self.tmp / "gate").write_text("")
        for name in ("rita", "cody"):
            self.wait_idle(name)
            self.assertFalse((self.home / "logs" / f"{name}.plan.json").exists())
            self.assertEqual((rows()[name], tree()[name]), ([], []))
        # a file left behind (a crash, or a member's own writing) counts for nothing while it isn't working
        (self.home / "logs" / "rita.plan.json").write_text('[{"text": "old", "status": "pending"}]')
        self.assertEqual(rows()["rita"], [])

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

    def test_background_tasks_after_a_crash_or_stale_file(self):
        self.bg_turn("BGDIE")
        self.wait_for(lambda: len(self.rita_replies()) == 2, "the notice")
        self.assertFalse((self.home / "logs" / "rita.background.json").exists())
        # a file a hard kill left behind: not busy, so nothing shows; the next turn starts clean
        stale = self.home / "logs" / "rita.background.json"
        stale.write_text(json.dumps([{"description": "old", "since": "2020-01-01T00:00:00+00:00"}]))
        self.assertEqual(self.background_api()(), [])
        self.coteam("say", "rita", "ping", COTEAM_MEMBER="lead")
        self.wait_for(lambda: len(self.rita_replies()) == 3, "the next reply")
        self.assertFalse(stale.exists())

    def stop_bg_task(self):
        """Starts a background task, stops it from the page's API; returns the task's and the decoys' pids."""
        self.gate = self.bg_turn()
        background = self.background_api()
        self.wait_for(lambda: background() and background()[0].get("id"), "the stoppable task")
        pids = json.loads(Path(str(self.calls) + ".bg").read_text())
        self.cli = int((self.root / "teams" / ".run-main" / "rita.pid").read_text().split()[0])
        self.coteam("say", "rita", "later", COTEAM_MEMBER="lead")  # already waiting: the notice goes ahead of it
        self.assertEqual(self.bgstop("nope"), (400, {"error": "that background task isn't running any more, or can't be stopped"}))
        self.assertFalse(any("stopped" in e["text"] for e in self.log("rita")))  # nothing logged or queued for a failed stop
        self.assertNotIn("coteam", (self.home / "queue" / "rita.jsonl").read_text())
        code, body = self.bgstop("bg1")
        self.assertEqual(code, 200, body)
        return pids

    def bgstop(self, id):
        return self.post("/api/bgstop", {"team": "main", "name": "rita", "id": id})

    def post(self, url, body):
        url, body = as_main(url, body)
        req = urllib.request.Request(f"http://127.0.0.1:{self.api_port}{url}", json.dumps(body).encode(), {"Content-Type": "application/json"})
        try:
            with urllib.request.urlopen(req) as r:
                return r.status, json.loads(r.read())
        except urllib.error.HTTPError as e:
            return e.code, json.loads(e.read())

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
        old = g["member"], g["sys"], dict(os.environ)
        g["member"], g["sys"] = (lambda n: {"workdir": str(folder)}), types.SimpleNamespace(platform=platform)
        g["OPEN"] = opener or g["OPEN"]
        g["TERMINAL_WAIT"] = {"darwin": wait, "linux": wait}  # a python stand-in can take over 2 s to start on a loaded machine: that was the flake
        os.environ.update(PATH=path, **env)
        try:
            mod.open_terminal("rita")
        finally:
            g["member"], g["sys"] = old[0], old[1]
            os.environ.clear()
            os.environ.update(old[2])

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

    def test_page_terminal_button_posts_the_open_member(self):
        if not shutil.which("node"):
            self.skipTest("node not installed")
        src = (ROOT / "chat.js").read_text()
        line = next(l for l in src.splitlines() if l.startswith('$("terminal").onclick'))
        js = """
const calls = [], els = {terminal: {}}, $ = id => els[id], current = "rita", guard = f => f, api = async (...a) => { calls.push(a); };
""" + line + """
els.terminal.onclick().then(() => console.log(JSON.stringify(calls)));"""
        out = json.loads(subprocess.run(["node", "-e", js], capture_output=True, text=True, check=True).stdout)
        self.assertEqual(out, [["/api/terminal", {"name": "rita"}]])

    def test_page_terminal_button_hides_for_fired_members_and_archived_teams(self):
        if not shutil.which("node"):
            self.skipTest("node not installed")
        line = next(l for l in (ROOT / "chat.js").read_text().splitlines() if l.strip().startswith('$("terminal").hidden'))
        js = """const els = {terminal: {}}, $ = id => els[id];
const hidden = (m, ot) => {
""" + line + """
return els.terminal.hidden; };
console.log(JSON.stringify([hidden(undefined, {}), hidden({state: "active"}, {}), hidden({state: "fired"}, {}), hidden({state: "active"}, {archived: true})]));"""
        out = json.loads(subprocess.run(["node", "-e", js], capture_output=True, text=True, check=True).stdout)
        self.assertEqual(out, [True, False, True, True])

    def test_page_sets_model_and_effort(self):
        self.coteam("hire", "rita", "--role", "x")
        self.background_api()
        mine = lambda: json.loads((self.home / "roster.json").read_text())["rita"]
        row = lambda: next(m for t in self.get_json("/api/overview")["teams"] for m in t["members"] if m["name"] == "rita")
        self.assertIsNone(row()["model_set"])
        for key, value in (("model", "haiku"), ("effort", "low")):
            self.assertEqual(self.post(f"/api/{key}", {"name": "rita", key: value})[0], 200)
            self.assertEqual(mine()[key], value)
        self.assertEqual((row()["model_set"], row()["effort"]), ("haiku", "low"))
        for key in ("model", "effort"):
            code, body = self.post(f"/api/{key}", {"name": "rita", key: "no such one"})
            self.assertEqual((code, body["error"][:len(key) + 4]), (400, f"bad {key}"))
            self.assertEqual(self.post(f"/api/{key}", {"name": "nobody", key: ""})[0], 400)
            self.assertEqual(self.post(f"/api/{key}", {"name": "rita", key: ""})[0], 200)  # "" is the default choice
            self.assertIsNone(mine()[key])
            self.post(f"/api/{key}", {"name": "rita", key: "haiku" if key == "model" else "low"})
            self.assertEqual(self.post(f"/api/{key}", {"name": "rita"}), (400, {"error": f"no {key} given"}))
            self.assertIsNotNone(mine()[key])  # a missing field is not the default choice

    def get_json(self, url):
        with urllib.request.urlopen(f"http://127.0.0.1:{self.api_port}{url}") as r:
            return json.loads(r.read())

    def live_server(self):
        """Starts `coteam ui`; returns a get of /api/live?<query> -> (status, body)."""
        with socket.socket() as s:
            s.bind(("127.0.0.1", 0))
            port = s.getsockname()[1]
        server = subprocess.Popen([sys.executable, str(COTEAM), "ui", "--port", str(port)], env=self.env, stdout=subprocess.PIPE, text=True)
        self.addCleanup(server.kill)
        self.assertTrue(select.select([server.stdout], [], [], 20)[0], "coteam ui didn't start")
        server.stdout.readline()

        def get(query=""):
            try:
                with urllib.request.urlopen(f"http://127.0.0.1:{port}/api/live?{query}", timeout=10) as r:
                    return r.status, json.loads(r.read())
            except urllib.error.HTTPError as e:
                return e.code, json.loads(e.read())
        return get

    def test_live_reads_real_turns(self):
        get = self.live_server()

        def lead():
            team, = get()[1]["teams"]
            member, = team["members"]
            return member["turns"]
        for text in ("hello", "FAIL"):
            self.coteam("say", "lead", text)
            self.wait_idle("lead")
        self.slow_turn(self.home)
        self.assertEqual([(t["from"], t["text"], t["outcome"], t["end"] is None) for t in lead()],
                         [("you", "hello", "done", False), ("you", "FAIL", "failed", False), ("you", "SLOW", None, True)])
        self.assertEqual([t.get("to_you") for t in lead()], [True, None, None])
        self.coteam("stop", "lead")
        self.wait_idle("lead")
        last = lead()[-1]
        self.assertEqual((last["outcome"], last["end"] is None), ("stopped", False))

    def test_live_reads_fake_logs(self):
        self.coteam("new-team", "old")
        self.coteam("new-team", "bad")
        for name in ("bob", "idle"):
            self.coteam("--team", "main", "hire", name, "--role", "x")
        from datetime import datetime, timedelta, timezone
        now = datetime.now(timezone.utc)
        ago = lambda m: (now - timedelta(minutes=m)).isoformat(timespec="seconds")  # noqa: E731

        def line(m, frm, kind, text, incoming=False, **extra):
            return json.dumps({"ts": ago(m), "from": frm, "kind": kind, "text": text, **({"incoming": True} if incoming else {}), **extra}) + "\n"
        (self.home / "logs" / "lead.jsonl").write_text(
            line(200, "you", "msg", "over before the window", True) + line(199, "lead", "result", "ok")
            + line(120, "you", "msg", "long one\nsecond line", True) + line(50, "lead", "tool", "Bash: x") + line(45, "lead", "result", "ok", to="you")
            + line(44, "coteam", "error", "can't open a terminal: no")  # unrelated: changes nothing
            + line(43, "coteam", "event", "model set to default by you")
            + line(40, "bob", "msg", "from bob", True, sent=ago(44)) + line(39, "lead", "msg", "no result mark")
            + line(30, "bob", "reply", "old log, no mark") + line(29, "coteam", "error", "turn failed: FileNotFoundError: claude")
            + line(20, "you", "msg", "[schedule] daily", True) + line(20, "coteam", "error", "MCP choice may not hold")
            + line(19, "lead", "msg", "fine") + line(18, "lead", "result", "fine")
            + line(15, "you", "msg", "requeued", True) + line(15, "coteam", "error", "no ps: the message is back in the queue; retries")
            + line(10, "you", "msg", "app closed", True) + line(9, "coteam", "event", "stopped: app closed")
            + line(8, "coteam", "event", "spend cap reached (x)")
            + line(7, "you", "msg", "/compact", True) + line(6, "coteam", "event", "context compacted (manual): 9 -> 1 tokens")
            + line(5, "you", "msg", "two results", True) + line(5, "lead", "result", "first") + line(4, "coteam", "error", "a later result failed: x")
            + "not json\n" + '{"ts": "nonsense", "from": "you", "kind": "msg", "text": "x", "incoming": true}\n' + line(1, "you", "msg", "half", True).strip())
        # its turn's start is gone (rotated, or further back than the tail), then it was fired
        (self.home / "logs" / "bob.jsonl").write_text(line(25, "bob", "tool", "Read: a") + line(24, "bob", "result", "ok")
                                                      + line(23, "lead", "msg", "a task", True, sent="soon") + line(22, "bob", "result", "done", to="lead")
                                                      + line(3, "lead", "msg", "waited long", True, sent=ago(61)))
        self.coteam("--team", "main", "fire", "bob")
        (self.home / "logs" / "idle.jsonl").write_text("")
        old = self.root / "teams" / "old" / "logs" / "lead.jsonl"
        old.write_text(line(90, "you", "msg", "before it was archived", True))
        self.coteam("archive", "old")
        (self.root / "teams" / "bad" / "roster.json").write_text("{")
        get = self.live_server()

        status, body = get()
        self.assertEqual(status, 200)
        teams = {t["id"]: t for t in body["teams"]}
        self.assertEqual(set(teams), {"main", "bad"})  # old: archived, nothing in the window
        self.assertEqual((teams["bad"]["unreadable"], teams["bad"]["members"]), (True, []))
        lanes = {m["name"]: m for m in teams["main"]["members"]}
        self.assertEqual(lanes["idle"]["turns"], [])
        self.assertTrue(lanes["bob"]["fired"])
        self.assertNotIn("fired", lanes["lead"])
        self.assertEqual([(t["start"], t["end"], t["from"], t["text"], t["outcome"]) for t in lanes["lead"]["turns"]], [
            (ago(120), ago(45), "you", "long one", "done"),
            (ago(40), ago(39), "bob", "from bob", None),
            (ago(30), ago(29), "bob", "old log, no mark", "failed"),
            (ago(20), ago(18), "you", "[schedule] daily", "done"),
            (ago(10), ago(9), "you", "app closed", "stopped"),
            (ago(7), ago(6), "you", "/compact", "done"),
            (ago(5), ago(4), "you", "two results", "failed")])
        self.assertEqual([t.get("to_you") for t in lanes["lead"]["turns"]], [True] + [None] * 6)
        self.assertNotIn("to_you", lanes["bob"]["turns"][1])  # it answered the lead
        self.assertEqual([(t["start"], t["end"], t["from"], t["text"], t["outcome"]) for t in lanes["bob"]["turns"]],
                         [(None, ago(24), None, None, "done"), (ago(23), ago(22), "lead", "a task", "done"),
                          (ago(3), ago(3), "lead", "waited long", None)])
        self.assertEqual([(m["from"], m["to"], m["team"], m["t"]) for m in body["messages"]],
                         [("bob", "lead", "main", ago(44)), ("bob", "lead", "main", ago(30)), ("lead", "bob", "main", ago(23))])
        self.assertEqual(set(lanes["lead"]["turns"][0]), {"start", "end", "outcome", "from", "text", "to_you"})  # no `sent`

        for query in ("since=180", f"since={int(now.timestamp()) - 180 * 60}"):
            teams = {t["id"]: t for t in get(query)[1]["teams"]}
            self.assertEqual((teams["old"]["archived"], teams["old"]["members"][0]["turns"][0]["text"]), (True, "before it was archived"))
        for query in ("since=0", "since=-5", "since=soon"):
            self.assertEqual(get(query)[0], 400, query)

    def test_live_draws_messages_between_teams(self):
        self.coteam("new-team", "other")
        get = self.live_server()
        self.coteam("--team", "other", "say", "lead", "hi there", COTEAM_TEAM="main", COTEAM_MEMBER="lead")
        self.wait_for(lambda: len(self.calls_list()) == 2, "the other lead's turn, then ours on its answer")
        self.wait_idle("lead")
        self.wait_idle("lead", self.root / "teams" / "other")
        arrows = lambda: sorted((m["from"], m.get("from_team"), m["to"], m["team"]) for m in get()[1]["messages"])
        want = [("lead", "main", "lead", "other"), ("lead", "other", "lead", "main")]
        self.assertEqual(arrows(), want)
        # log lines are member-written: a sender no roster has draws nothing
        ts = get()[1]["now"]
        with (self.home / "logs" / "lead.jsonl").open("a") as f:
            for frm in ("ghost@other", "lead@nowhere", "lead@../other", "lead@", "lead@main", 5):
                f.write(json.dumps({"ts": ts, "from": frm, "kind": "msg", "text": "x", "incoming": True}) + "\n")
        self.assertEqual(arrows(), want)
        # a roster that is valid JSON of the wrong shape: its team's arrows go, the page still loads
        (self.root / "teams" / "other" / "roster.json").write_text("null")
        self.assertEqual(arrows(), [])

    def test_live_message_time_is_when_it_was_sent(self):
        from datetime import datetime, timedelta, timezone
        sent = (datetime.now(timezone.utc) - timedelta(minutes=5)).isoformat(timespec="seconds")
        self.coteam("hire", "bob", "--role", "x")
        (self.home / "queue" / "lead.jsonl").write_text(json.dumps({"id": "1", "ts": sent, "from": "bob", "kind": "msg", "text": "hi"}) + "\n")
        get = self.live_server()  # its start resumes the queue
        self.wait_idle("lead")
        body = get()[1]
        self.assertEqual([(m["from"], m["to"], m["t"]) for m in body["messages"] if m["to"] == "lead"], [("bob", "lead", sent)])
        turn, = next(m["turns"] for m in body["teams"][0]["members"] if m["name"] == "lead")
        self.assertGreater(turn["start"], sent)

    def live_in_process(self):
        mod = load_coteam("coteam_mod_live")
        mod.core.ROOT, mod.core.HOME = self.root, self.home
        mod.use_team("main")
        return mod, lambda: mod.live()["teams"][0]["members"][0]["turns"]

    def test_live_shows_a_crash_after_output_as_failed(self):
        mod, lead = self.live_in_process()

        def crash(name, msg):
            mod.log(name, msg["from"], msg["text"], msg["kind"], incoming=True)
            mod.log(name, name, "Bash: test", "tool")
            raise OSError("disk gone")
        (self.home / "queue" / "lead.jsonl").write_text(json.dumps({"from": "you", "kind": "msg", "text": "go"}) + "\n")
        with unittest.mock.patch.object(sys.modules["coteam_lib.turns"], "run_turn", crash):
            mod.drain("lead")
        turn, = lead()
        self.assertEqual((turn["text"], turn["outcome"]), ("go", "failed"))

    def test_live_keeps_a_finished_turn_closed_while_the_drainer_is_busy(self):
        mod, lead = self.live_in_process()
        for text, answered in (("empty answer", False), ("answered", True)):
            mod.log("lead", "you", text, incoming=True)
            mod.log("lead", "lead", "Bash: x", "tool")
            if answered:
                mod.log("lead", "lead", "ok", "result", to="you")
            with mod.locked("lead.run"):  # the drainer, looking at other members' queues
                last = lead()[-1]
            self.assertEqual((last["outcome"], last["end"] is None), ("done" if answered else None, False), text)
        with mod.locked("lead.run"):  # its CLI is still there (waiting on a background command): running
            mod.run_file("lead.pid").write_text(f"{os.getpid()}\n")
            last = lead()[-1]
        self.assertEqual((last["outcome"], last["end"]), (None, None))

    def test_stop_and_shutdown_log_before_the_next_turn_can_start(self):
        mod, _ = self.live_in_process()
        turns = sys.modules["coteam_lib.turns"]
        real, seen = turns.log_quietly, []

        def spy(name, text, kind="event", **extra):
            with mod.locked(f"{name}.queue", block=False) as got:  # the next turn's pop needs it
                seen.append((text.split()[0], not got))
            real(name, text, kind, **extra)
        for end in (turns.stop, turns.halt):
            self.slow_turn(self.home)
            with unittest.mock.patch.object(turns, "log_quietly", spy):
                end("lead")
            self.wait_idle("lead")
        self.assertEqual(seen, [("stopped", True), ("stopped:", True)])

    @unittest.skipUnless(shutil.which("lsof"), "needs lsof")
    def test_stop_one_background_task(self):
        self.env["COTEAM_TOPIC"] = topic = "0a0a0a0a"  # the turn, and so its notice, is in a topic
        pids = self.stop_bg_task()
        self.wait_for(lambda: not self.alive(pids["task"]), "the task's shell to die")
        self.wait_for(lambda: self.rita_replies()[1:2] == ["second report"], "the turn going on after the stop")
        # read after the report: the fake CLI writes it once its poll sees the shell dead, before that second result
        self.assertEqual(Path(str(self.calls) + ".bgexit").read_text(), "-15")  # SIGTERM was enough
        # in the same turn, a reader of the task's file and a writer of another tasks dir's bg1.output were left alone
        self.assertEqual(json.loads(Path(str(self.calls) + ".decoys").read_text()), [None, None])
        self.wait_for(lambda: not self.alive(self.cli), "the CLI to end")
        self.wait_for(lambda: len(self.rita_replies()) == 3, "the queued message's turn")
        prompts = [c["prompt"] for c in self.calls_list() if c["member"] == "rita"]
        self.assertTrue(prompts[1].startswith("[from coteam]\nThe human stopped your background task 'rspec spec/models'"), prompts)
        self.assertEqual(prompts[2], "[from lead]\nlater")
        self.assertEqual(self.rita_replies()[2], "echo: [from lead]\nlater")  # the notice's answer goes to nobody
        self.assertIn("background task stopped by you: rspec spec/models", [e["text"] for e in self.log("rita") if e["kind"] == "event"])
        self.assertEqual([c["topic"] for c in self.calls_list() if c["member"] == "rita"], [topic] * 3)
        self.assertEqual({e.get("topic") for e in self.log("rita") if e["text"].startswith("background task stopped")}, {topic})
        self.assertFalse(any(e["kind"] == "error" for e in self.log("rita")))
        self.assertFalse(self.gate.exists())
        self.wait_idle("rita")
        self.assertEqual(self.bgstop("bg1"), (400, {"error": "rita isn't working"}))

    @unittest.skipUnless(shutil.which("lsof"), "needs lsof")
    def test_stopped_task_is_killed_even_if_its_notice_cant_be_queued(self):
        if os.geteuid() == 0:
            self.skipTest("root reads a chmod 0 file")
        self.env["FAKE_BG_STUBBORN"] = "1"
        self.gate = self.bg_turn()
        background = self.background_api()
        self.wait_for(lambda: background() and background()[0].get("id"), "the stoppable task")
        q = self.home / "queue" / "rita.jsonl"
        q.write_text("")
        q.chmod(0)  # the notice's strict prepend raises after the TERM
        self.addCleanup(q.chmod, 0o600)
        code, body = self.bgstop("bg1")
        self.assertEqual(code, 400, body)
        child = int(Path(str(self.calls) + ".stubborn").read_text())
        self.wait_for(lambda: not self.alive(child), "the SIGKILL")
        q.chmod(0o600)
        self.gate.write_text("")
        self.wait_idle("rita")

    @unittest.skipUnless(shutil.which("lsof"), "needs lsof")
    def test_stop_background_task_ignoring_sigterm(self):
        self.env["FAKE_BG_STUBBORN"] = "1"
        pids = self.stop_bg_task()  # returns at once; the SIGKILL comes a second later, off the request
        child = int(Path(str(self.calls) + ".stubborn").read_text())  # ignores SIGTERM, outlives its shell, no longer the CLI's descendant
        self.wait_for(lambda: Path(str(self.calls) + ".bgexit").exists(), "the shell to die")
        self.assertEqual(Path(str(self.calls) + ".bgexit").read_text(), "-15")
        self.assertTrue(self.alive(child))
        self.wait_for(lambda: not self.alive(child), "the SIGKILL")
        self.assertEqual(json.loads(Path(str(self.calls) + ".decoys").read_text()), [None, None])
        self.wait_for(lambda: len(self.rita_replies()) == 3, "the turn's end and the queued message")

    def test_task_procs_signals_what_it_checked(self):
        load_coteam("coteam_mod_tp")
        turns = sys.modules["coteam_lib.turns"]
        f = "/x/tasks/a.output"
        res = {"ps": "".join(f" {p} {pp} Tue Nov 24 10:00:0{p % 10} 2026   \n" for p, pp in ((1, 0), (10, 1), (11, 10), (12, 10), (13, 10), (14, 10))) + "\n junk\n",  # 10 is the CLI; a blank and an odd row
               "lsof": "".join(f"p{p}\nf1\na{a}\nn{f}\n" for p, a in ((10, "w"), (11, "w"), (12, "w"), (13, "w"), (14, "r")))}
        groups = {11: iter([11, 10]), 13: iter([10, 13])}  # a second call would get another group (10: the CLI's)

        def getpgid(p):
            if p not in groups:
                raise ProcessLookupError(p)  # 12 exited while we looked
            return next(groups[p])
        with unittest.mock.patch.object(turns, "tool_out", lambda cmd: res[cmd[0]]), unittest.mock.patch.object(turns.os, "getpgid", getpgid):
            # 11 leads its own group: the group; 13 is in the CLI's group: itself alone; 12 gone, 14 only reads, 10 is the CLI
            self.assertEqual(turns.task_procs(10, f), {(os.killpg, 11), (os.kill, 13)})
        res = 'Command running in background with ID: x. Output is being written to: /a "b" \\c/tasks/x.output. You will be notified'
        e = {"type": "user", "message": {"content": [{"type": "tool_result", "tool_use_id": "tu", "content": [{"type": "text", "text": res}]}]}, "tool_use_result": {"backgroundTaskId": "x"}}
        self.assertEqual(list(sys.modules["coteam_lib.clis"].claude_events(e))[:1], [("bash_bg", ("x", '/a "b" \\c/tasks/x.output', "tu"))])  # text blocks, raw path, the call's id
        e["message"]["content"].insert(0, {"type": "tool_result", "tool_use_id": "other", "content": "file read"})  # a grouped message: the matching result's id
        self.assertEqual(list(sys.modules["coteam_lib.clis"].claude_events(e))[:1], [("bash_bg", ("x", '/a "b" \\c/tasks/x.output', "tu"))])

    def test_stop_after_first_reply(self):
        self.bg_turn()
        pid = int((self.root / "teams" / ".run-main" / "rita.pid").read_text().split()[0])
        self.coteam("stop", "rita")
        self.wait_for(lambda: not self.alive(pid), "the CLI to die")
        self.coteam("say", "rita", "after", COTEAM_MEMBER="lead")  # runs only once the stopped turn is finished
        self.wait_for(lambda: len(self.rita_replies()) == 2, "the next turn's reply")
        self.assertEqual(self.rita_replies(), ["echo: [from lead]\nBGRUN", "echo: [from lead]\nafter"])  # no "after stop"
        self.assertFalse(any(e["text"] == "after stop" for e in self.log("rita")))

    def stop_leaves_nothing(self, *cmd, break_log=False, break_queue=False):
        """A turn whose background commands outlive a TERMed CLI, one ignoring TERM: `cmd` must end them all."""
        self.env["FAKE_KEEP_BG"] = self.env["FAKE_BG_STUBBORN"] = "1"
        self.env["COTEAM_KILL_GRACE"] = "0.5"  # the stubborn child sits out the whole grace
        self.bg_turn()
        stubborn, bg = Path(str(self.calls) + ".stubborn"), Path(str(self.calls) + ".bg")
        self.wait_for(lambda: stubborn.exists() and stubborn.read_text().strip() and bg.exists(), "the background command")
        bg = json.loads(bg.read_text())
        pids = [int((self.root / "teams" / ".run-main" / "rita.pid").read_text().split()[0]), bg["task"], *bg["decoys"], int(stubborn.read_text())]
        if break_log:  # a member can break its own log: the stop's event line fails, the KILL must still come
            log = self.home / "logs" / "rita.jsonl"
            log.unlink()
            log.mkdir()
        if break_queue:  # dropping the queue fails after the TERM: the KILL must still come
            q = self.home / "queue" / "rita.jsonl"
            q.unlink(missing_ok=True)
            q.mkdir()
        self.coteam(*cmd, ok=not break_queue)
        self.wait_for(lambda: not any(self.alive(p) for p in pids), "the turn's processes to die")

    def test_stop_ends_the_turns_background_commands(self):
        self.stop_leaves_nothing("stop", "rita")

    def test_shutdown_ends_the_turns_background_commands(self):
        self.stop_leaves_nothing("shutdown")

    def test_stop_kills_even_when_the_log_fails(self):
        self.stop_leaves_nothing("stop", "rita", break_log=True)

    def test_shutdown_kills_even_when_the_log_fails(self):
        self.stop_leaves_nothing("shutdown", break_log=True)

    def test_stop_kills_even_when_the_queue_cant_be_dropped(self):
        self.stop_leaves_nothing("stop", "rita", break_queue=True)

    def test_kill_grace_takes_only_a_sane_value(self):
        from coteam_lib import turns
        with unittest.mock.patch.dict(os.environ):
            for value, want in (("0.5", 0.5), ("0", 0), ("", 5), ("abc", 5), ("-1", 5), ("nan", 5), ("inf", 5), ("1e300", 5)):
                os.environ["COTEAM_KILL_GRACE"] = value
                self.assertEqual(turns.kill_grace(5), want, value)

    def test_each_stop_waits_its_default_grace(self):
        """From the call sites, on a fake clock: Stop and a background task's Stop give 1 s before the KILL, shutdown 5 s."""
        from coteam_lib import core, turns
        clock, slept, killed = [1000.0], [], []

        def sleep(s):
            slept.append(s)
            clock[0] += s

        class Now:  # a Thread that runs its target right away
            def __init__(self, target, **kw):
                self.start = target
        tasks = self.tmp / "tasks.json"
        tasks.write_text(json.dumps([{"id": "bg1", "description": "d", "since": "t", "out": "/x"}]))
        nothing = lambda *a, **k: None  # noqa: E731
        fakes = {n: nothing for n in ("member", "run_file", "write_safe", "unlink_safe", "log", "log_quietly", "send", "task_procs", "halt")}
        fakes.update(turn_state=lambda n, strict=False: (None, None), busy=lambda n: True, read_pid=lambda p: 99, read_turn=lambda p: (99, "then"), stop_turn=lambda *a: (set(), {}),
                     kill_turn=lambda *a: killed.append(clock[0]), locked=lambda *a, **k: contextlib.nullcontext(True),
                     path=lambda *a: tasks, read=lambda *a, **k: tasks.read_text(), signal_all=lambda targets, sig: {1}, writers=lambda *a: set(),
                     teams=lambda: [{"id": "t"}], team_members=lambda t: ["a"], lingering=lambda seen: [])
        for value in (None, "abc"):
            with unittest.mock.patch.dict(os.environ), unittest.mock.patch.object(core, "ROOT", self.tmp), \
                    unittest.mock.patch.multiple(turns, **fakes), unittest.mock.patch.object(threading, "Thread", Now), \
                    unittest.mock.patch.object(time, "sleep", sleep), unittest.mock.patch.object(time, "time", lambda: clock[0]), \
                    contextlib.redirect_stdout(None):
                os.environ.pop("COTEAM_KILL_GRACE", None)
                if value:
                    os.environ["COTEAM_KILL_GRACE"] = value
                for stop in (lambda: turns.stop("a"), lambda: turns.stop_task("a", "bg1")):
                    slept.clear()
                    stop()
                    self.assertEqual(slept, [1])
                killed.clear()
                began = clock[0]
                turns.shutdown()  # the turn never ends, so it runs to its deadline
                self.assertEqual(len(killed), 1)
                self.assertTrue(5 < killed[0] - began <= 5.3, killed[0] - began)

    def test_wait_idle_waits_for_a_drainer_without_the_lock(self):
        err = self.home / "logs" / "lead.stderr"
        with open(err, "a") as f:  # like a drainer: this stderr, no run lock
            drainer = subprocess.Popen([sys.executable, "-c", "import sys; sys.stdin.read()"], stdin=subprocess.PIPE, stderr=f)
        self.addCleanup(drainer.wait)
        ended = threading.Event()
        timer = threading.Timer(0.6, lambda: (ended.set(), drainer.stdin.close()))
        timer.start()
        self.addCleanup(timer.join)
        self.wait_idle("lead")
        self.assertTrue(ended.is_set())

    def test_git_settings_from_the_environment_are_dropped(self):
        real = self.tmp / "real"  # stands for the repo a hook's variables point at
        config, kept = self.tmp / "outside.gitconfig", "[core]\n\thooksPath = /keep\n"
        config.write_text(kept)  # GIT_CONFIG: the file `git config` writes to
        env = {**os.environ, "GIT_CONFIG": str(config), "GIT_DIR": str(real / "git"), "GIT_WORK_TREE": str(real),
               "GIT_INDEX_FILE": str(real / "index"),
               "GIT_OBJECT_DIRECTORY": str(real / "objects"), "GIT_ALTERNATE_OBJECT_DIRECTORIES": str(real / "alternates"),
               "GIT_COMMON_DIR": str(real / "common"), "GIT_NAMESPACE": "hook", "GIT_CONFIG_COUNT": "1",
               "GIT_CONFIG_KEY_0": "commit.gpgsign", "GIT_CONFIG_VALUE_0": "true", "GIT_CONFIG_PARAMETERS": "'gpg.program'='false'"}
        repo = str(self.tmp / "signed")
        code = ("import subprocess, test_coteam\n"
                f"for a in (['init', '-q', {repo!r}], ['-C', {repo!r}, 'commit', '-q', '--allow-empty', '-m', 'x'],\n"
                f"          ['-C', {repo!r}, 'config', 'core.hooksPath', 'changed']):\n"
                "    subprocess.run(['git', *a], check=True)\n")
        res = subprocess.run([sys.executable, "-c", code], cwd=ROOT / "tests", env=env, capture_output=True, text=True)
        self.assertEqual(res.returncode, 0, res.stderr)
        self.assertTrue((Path(repo) / ".git").is_dir())
        self.assertFalse(real.exists())
        self.assertEqual(config.read_text(), kept)

    def in_process(self):
        mod = load_coteam("coteam_mod_stop")
        mod.core.ROOT, mod.core.HOME = self.root, self.home
        mod.use_team("main")
        p = unittest.mock.patch.object(mod.core, "CLAUDE_DIR", Path(self.env["CLAUDE_CONFIG_DIR"]))  # read at the first import
        p.start()
        self.addCleanup(p.stop)
        return mod, sys.modules["coteam_lib.turns"]

    def cli_stand_in(self):
        cli = subprocess.Popen(["sleep", "60"], start_new_session=True)  # stands in for a turn's CLI
        self.addCleanup(cli.wait)
        self.addCleanup(cli.kill)
        return cli

    def test_a_turns_start_time_reads_the_same_in_any_zone(self):
        mod, turns = self.in_process()
        cli = self.cli_stand_in()
        with unittest.mock.patch.dict(os.environ, {"TZ": "America/New_York", "LC_ALL": "fr_FR.UTF-8"}):
            start = turns.started(cli.pid)
        with unittest.mock.patch.dict(os.environ, {"TZ": "Asia/Tokyo", "LC_ALL": "C"}):  # Stop from another shell
            self.assertIsNotNone(turns.stop_turn(cli.pid, start))
        self.assertEqual(cli.wait(timeout=5), -signal.SIGTERM)

    def fake_ps(self, turns, answer):
        """Stands in for the `ps -o lstart=` that reads a CLI's start time; any other command runs."""
        real = subprocess.run
        return unittest.mock.patch.object(turns.subprocess, "run", lambda cmd, *a, **kw: answer(cmd, kw) if cmd[:3] == ["ps", "-o", "lstart="] else real(cmd, *a, **kw))

    def test_a_turn_runs_where_ps_gives_no_start_time(self):
        mod, turns = self.in_process()

        def missing(cmd, kw):  # python:3.12-slim has no procps
            raise FileNotFoundError(cmd[0])

        def busybox(cmd, kw):  # Alpine's ps has no -p or lstart
            return subprocess.CompletedProcess(cmd, 1, "", "ps: unrecognized option: p\n")
        for ps in (missing, busybox):
            with unittest.mock.patch.dict(os.environ, self.env), self.fake_ps(turns, ps):
                mod.run_turn("lead", {"from": "you", "kind": "msg", "text": f"hi {ps.__name__}"})
            self.assertTrue(any(c["prompt"] == f"hi {ps.__name__}" for c in self.calls_list()))
            self.assertEqual(self.log("lead")[-1]["text"], f"echo: hi {ps.__name__}")
        cli, drain = self.cli_stand_in(), self.cli_stand_in()
        mod.run_file("lead.pid").write_text(f"{cli.pid}\n")  # what such a turn records
        with mod.locked("lead.run"):  # busy
            with self.assertRaisesRegex(mod.Err, "lead's turn can't be stopped here: it needs ps with -p and -o lstart"):
                mod.stop("lead")
        self.assertTrue(self.alive(cli.pid))
        mod.run_file("lead.drain").write_text(str(drain.pid))
        mod.halt("lead")  # shutdown still ends it
        self.assertEqual(cli.wait(timeout=5), -signal.SIGTERM)

    def test_a_ps_timeout_puts_the_message_back(self):
        mod, turns = self.in_process()
        self.coteam("hire", "bob", "--role", "x")
        self.coteam("say", "lead", "first", COTEAM_MEMBER="bob", CODEX_SANDBOX="1")  # queued, no drainer
        self.coteam("say", "lead", "second", CODEX_SANDBOX="1")
        q = self.home / "queue" / "lead.jsonl"
        before, waits = q.read_text(), []

        def slow(cmd, kw):  # a busy machine
            waits.append(kw["timeout"])
            raise subprocess.TimeoutExpired(cmd, kw["timeout"])
        with unittest.mock.patch.dict(os.environ, self.env), self.fake_ps(turns, slow), \
                unittest.mock.patch.object(turns, "rewrite", wraps=turns.rewrite) as rw, self.assertRaises(SystemExit):
            mod.drain("lead")  # ends instead of popping the message again
        rw.assert_called_once()  # the requeue is an atomic replace, not an in-place write
        self.assertEqual(len(waits), 1)
        self.assertGreaterEqual(waits[0], 3)  # not the 1 s of a Stop's lookups
        self.assertEqual(q.read_text(), before)  # the same message, still first
        self.assertFalse(any(c["prompt"].endswith("first") for c in self.calls_list()))  # killed before it read the prompt
        self.assertFalse(mod.run_file("lead.pid").exists())
        self.assertIn("the message is back in the queue", self.log("lead")[-1]["text"])
        bob = self.home / "queue" / "bob.jsonl"
        self.assertNotIn("turn failed", bob.read_text() if bob.exists() else "")  # the sender isn't told it failed

    def test_ps_that_cant_start_puts_the_message_back(self):  # e.g. EAGAIN at the process limit
        mod, turns = self.in_process()
        self.coteam("hire", "bob", "--role", "x")
        self.coteam("say", "lead", "first", COTEAM_MEMBER="bob", CODEX_SANDBOX="1")
        q, bob = self.home / "queue" / "lead.jsonl", self.home / "queue" / "bob.jsonl"
        before = q.read_text()

        def no_fork(cmd, kw):
            raise BlockingIOError(errno.EAGAIN, "Resource temporarily unavailable")
        with unittest.mock.patch.dict(os.environ, self.env), self.fake_ps(turns, no_fork), self.assertRaises(SystemExit):
            mod.drain("lead")
        self.assertEqual(q.read_text(), before)
        self.assertFalse(any(c["prompt"].endswith("first") for c in self.calls_list()))
        self.assertNotIn("turn failed", bob.read_text() if bob.exists() else "")

    def test_the_requeue_note_carries_the_turn_id(self):
        mod, turns = self.in_process()
        self.coteam("say", "lead", "mine", CODEX_SANDBOX="1")  # the human's: it has a turn id
        q = self.home / "queue" / "lead.jsonl"
        mid = json.loads(q.read_text().splitlines()[0])["id"]

        def no_fork(cmd, kw):
            raise BlockingIOError(errno.EAGAIN, "Resource temporarily unavailable")
        with unittest.mock.patch.dict(os.environ, self.env), self.fake_ps(turns, no_fork), self.assertRaises(SystemExit):
            mod.drain("lead")
        last = self.log("lead")[-1]
        self.assertEqual(("back in the queue" in last["text"], last.get("turn")), (True, mid))

    def test_a_ps_timeout_with_a_broken_log_still_puts_the_message_back(self):
        mod, turns = self.in_process()
        self.coteam("hire", "bob", "--role", "x")
        self.coteam("say", "lead", "first", COTEAM_MEMBER="bob", CODEX_SANDBOX="1")
        q, bob = self.home / "queue" / "lead.jsonl", self.home / "queue" / "bob.jsonl"
        before, log, waits = q.read_text(), turns.log, []

        def broken(name, who, text, *a, **kw):  # a log the member broke
            if "back in the queue" in text:
                raise OSError(errno.EISDIR, "Is a directory")
            return log(name, who, text, *a, **kw)

        def slow(cmd, kw):
            waits.append(cmd)
            if len(waits) > 1:  # the drainer went on and retried: end it rather than loop forever
                raise SystemExit
            raise subprocess.TimeoutExpired(cmd, kw["timeout"])
        with unittest.mock.patch.dict(os.environ, self.env), self.fake_ps(turns, slow), \
                unittest.mock.patch.object(turns, "log", broken), self.assertRaises(SystemExit):
            mod.drain("lead")
        self.assertEqual(len(waits), 1)
        self.assertEqual(q.read_text(), before)
        self.assertNotIn("turn failed", bob.read_text() if bob.exists() else "")

    def test_a_result_mark_that_cant_be_written_still_delivers_the_reply(self):
        mod, turns = self.in_process()
        self.coteam("hire", "bob", "--role", "x")
        self.coteam("say", "lead", "question", COTEAM_MEMBER="bob", CODEX_SANDBOX="1")  # queued, no drainer
        log, failed = turns.log, []

        def broken(name, who, text, *a, **kw):
            if a[:1] == ("result",):
                failed.append(text)
                raise OSError(errno.ENOSPC, "No space left on device")
            return log(name, who, text, *a, **kw)
        with unittest.mock.patch.dict(os.environ, self.env), unittest.mock.patch.object(turns, "log", broken):
            mod.drain("lead")
        self.assertEqual(len(failed), 1)
        self.wait_for(lambda: any(e["kind"] == "reply" for e in self.log("bob")), "the reply")
        self.wait_idle("bob")
        replies = [e["text"] for e in self.log("bob") if e["kind"] == "reply"]
        self.assertEqual(len(replies), 1)
        self.assertIn("echo:", replies[0])
        self.assertNotIn("turn failed", replies[0])
        self.assertEqual([e for e in self.log("lead") if e["kind"] == "error"], [])

    def test_shutdown_terms_the_cli_when_ps_fails(self):
        mod, turns = self.in_process()
        cli, drain = self.cli_stand_in(), self.cli_stand_in()
        mod.run_file("lead.drain").write_text(str(drain.pid))
        mod.run_file("lead.pid").write_text(f"{cli.pid}\n{turns.started(cli.pid)}")

        def timeout():
            raise mod.Err("ps timed out; try again")
        with unittest.mock.patch.object(turns, "ps_table", timeout):
            mod.halt("lead")
        self.assertEqual(cli.wait(timeout=5), -signal.SIGTERM)  # not left running with its pid file gone

    def test_a_stop_that_misses_keeps_the_reply(self):
        mod, turns = self.in_process()
        self.coteam("hire", "bob", "--role", "x")
        self.coteam("say", "lead", "NAP", COTEAM_MEMBER="bob")  # a reply goes back to bob
        pidfile = mod.run_file("lead.pid")
        self.wait_for(lambda: pidfile.exists() and len(pidfile.read_text().split("\n")) == 2, "lead's turn")

        def late(pid, start):  # the CLI finishes its answer between Stop's check and its TERM
            time.sleep(2)
            return None
        with unittest.mock.patch.object(turns, "stop_turn", late), self.assertRaisesRegex(mod.Err, "lead isn't working"):
            mod.stop("lead")
        self.wait_for(lambda: any(e["text"] == "echo: [from bob]\nNAP" for e in self.log("bob")), "the reply to bob")
        self.wait_for(lambda: not pidfile.exists(), "lead's pid file to go")

    def test_stop_drops_nothing_when_the_term_misses(self):
        mod = load_coteam("coteam_mod_stop")
        mod.core.ROOT, mod.core.HOME = self.root, self.home
        mod.use_team("main")
        turns = sys.modules["coteam_lib.turns"]
        cli = subprocess.Popen(["sleep", "60"], start_new_session=True)  # stands in for the turn's CLI
        self.addCleanup(cli.wait)
        self.addCleanup(cli.kill)
        pidfile, q = mod.run_file("lead.pid"), self.home / "queue" / "lead.jsonl"
        pidfile.write_text(f"{cli.pid}\n" + subprocess.run(["ps", "-o", "lstart=", "-p", str(cli.pid)], capture_output=True, text=True).stdout.strip())
        q.parent.mkdir(exist_ok=True)
        q.write_text(json.dumps({"from": "you", "kind": "msg", "text": "next"}) + "\n")

        def gone(*_):
            raise ProcessLookupError  # the CLI exited between the check and the TERM
        with mod.locked("lead.run"), unittest.mock.patch.object(turns.os, "killpg", gone):  # busy
            with self.assertRaisesRegex(mod.Err, "lead isn't working"):
                mod.stop("lead")
        self.assertIn("next", q.read_text())
        self.assertTrue(pidfile.exists())

    def new_topic(self, name="Deploy", member="lead"):
        status, out = self.post("/api/topic", {"member": member, "name": name})
        self.assertEqual(status, 200, out)
        return out["id"]

    def get_api(self, url):
        with urllib.request.urlopen(f"http://127.0.0.1:{self.api_port}{as_main(url)[0]}") as r:
            return json.loads(r.read())

    def lead_topics(self):
        return {t["id"]: t for t in next(m for m in self.get_api("/api/members") if m["name"] == "lead")["topics"]}

    def test_topics_create_rename_close(self):
        self.coteam("hire", "bob", "--role", "x")
        self.background_api()
        self.assertEqual(next(m for m in self.get_api("/api/members") if m["name"] == "lead")["topics"], [])
        a = self.new_topic("  Deploy\n plan ")
        self.assertRegex(a, "^[0-9a-f]{8}$")
        t = self.lead_topics()[a]
        self.assertEqual((t["name"], t["member"], t["closed"], t["queued"], t["running"], t["answered"]), ("Deploy plan", "lead", None, 0, False, None))
        self.assertEqual(t["last"], t["created"])
        for body in ({"member": "lead"}, {"member": "lead", "name": " "}, {"member": "lead", "name": "x" * 81}, {"member": "nobody", "name": "x"},
                     {"member": "../lead", "name": "x"}, {"name": "x"}, {"id": "00000000", "name": "x"}, {"id": a, "name": ""}, {"id": a, "closed": "false"}):
            self.assertEqual(self.post("/api/topic", body)[0], 400, body)
        self.assertEqual(self.post("/api/topic", {"id": a, "name": "Release", "closed": True}), (200, {"ok": True, "id": a}))
        self.assertEqual(self.lead_topics()[a]["name"], "Release")
        self.assertTrue(self.lead_topics()[a]["closed"])
        self.assertEqual(self.post("/api/say", {"name": "lead", "text": "hi", "topic": a, "files": [{"name": "a.txt", "data": ""}]}),
                         (400, {"error": "reopen the topic first"}))
        self.assertFalse((self.home / "uploads").exists())
        self.assertEqual(self.post("/api/topic", {"id": a, "closed": False})[0], 200)
        self.assertEqual((self.lead_topics()[a]["name"], self.lead_topics()[a]["closed"]), ("Release", None))
        # a topic belongs to one chat: say refuses another's and an unknown one, and keeps nothing
        files = [{"name": "a.txt", "data": ""}]
        for body in ({"name": "bob", "text": "hi", "topic": a}, {"name": "lead", "text": "hi", "topic": "00000000", "files": files},
                     *({"name": "lead", "text": "hi", "topic": v} for v in (1, 0, False, "", [], {}))):
            self.assertEqual(self.post("/api/say", body), (400, {"error": "no such topic in this chat"}), body)
        self.assertFalse((self.home / "uploads").exists())
        self.assertEqual(self.post("/api/say", {"name": "lead", "text": "plain", "topic": None})[0], 200)  # null is no topic, like no key
        self.wait_idle("lead")
        # the list's lock is beside it: one in the team folder could be swapped, and two servers would each save over the other
        self.assertTrue((self.root / "teams" / ".run-main" / "topics.lock").is_file())
        self.assertFalse((self.home / "locks" / "topics").exists())
        # the list is where members can't write, and a damaged one is never saved over
        store = self.root / "teams" / ".run-main" / "topics.json"
        self.assertTrue(store.is_file())
        store.write_text("{not json")
        self.assertEqual(next(m for m in self.get_api("/api/members") if m["name"] == "lead")["topics"], [])
        self.assertEqual(self.post("/api/topic", {"member": "lead", "name": "x"})[0], 400)
        self.assertEqual(store.read_text(), "{not json")

    def test_topic_follows_a_delegated_answer(self):
        self.coteam("hire", "bob", "--role", "x")
        self.background_api()
        a = self.new_topic()
        self.assertEqual(self.post("/api/say", {"name": "lead", "text": "DELEGATE", "topic": a})[0], 200)
        replies = lambda: [c for c in self.calls_list() if c["prompt"].startswith("[reply from bob]")]  # noqa: E731
        self.wait_for(replies, "bob's answer to reach lead")
        self.wait_idle("lead")
        self.wait_idle("bob")
        self.assertEqual([(c["member"], c["topic"]) for c in self.calls_list()], [("lead", a), ("bob", a), ("lead", a)])
        for name in ("lead", "bob"):  # every line of those turns
            self.assertEqual({e.get("topic") for e in self.log(name) if e["kind"] != "event"}, {a}, name)
        t = self.lead_topics()[a]
        self.assertTrue(t["answered"])
        self.assertGreaterEqual(t["last"], t["answered"])
        # the drainers above inherited the topic in their environment: a plain message has none, and neither has the human's say
        self.coteam("say", "bob", "plain", COTEAM_TOPIC=a)
        self.wait_for(lambda: any(c["prompt"] == "plain" for c in self.calls_list()), "the plain turn")
        self.wait_idle("bob")
        self.assertEqual(self.calls_list()[-1]["topic"], "")
        self.assertNotIn("topic", self.log("bob")[-1])
        self.coteam("say", "bob", "to another team", COTEAM_MEMBER="you", COTEAM_TOPIC=a, CODEX_SANDBOX="1")
        self.assertNotIn("topic", json.loads((self.home / "queue" / "bob.jsonl").read_text()))

    def say(self, text, topic=None, name="lead", **more):
        """A page message; returns its turn id once its turn has ended."""
        status, out = self.post("/api/say", {"name": name, "text": text, "topic": topic, **more})
        self.assertEqual(status, 200, out)
        self.wait_for(lambda: any(e.get("turn") == out["turn"] and e["kind"] == "result" for e in self.log(name)), text)
        return out["turn"]

    def entries(self, topic=None, name="lead"):
        return self.get_api(f"/api/log/{name}" + (f"?topic={topic}" if topic else ""))["entries"]

    def test_auto_topic_files_the_turn(self):
        self.background_api()
        a, b, c = self.new_topic("Deploy"), self.new_topic("Docs"), self.new_topic("Old")
        self.assertEqual(self.post("/api/topic", {"id": c, "closed": True})[0], 200)
        gen = lambda: next(m for m in self.get_api("/api/members") if m["name"] == "lead")["moves"]  # noqa: E731
        before = gen()
        # sent in a, filed in b: the note lists the open topics and says where it was sent
        turn = self.say(f"PICK {b} please", a)
        prompt = self.calls_list()[-1]["prompt"]
        self.assertIn(f"- {a}: Deploy\n- {b}: Docs\n", prompt)
        self.assertNotIn("Old", prompt)
        self.assertIn(f"in the topic 'Deploy' ({a})", prompt)
        self.assertEqual(self.calls_list()[-1]["topic"], a)  # the CLI started in the topic it was sent in
        shown = self.entries(b)
        incoming = shown[0]
        self.assertEqual((incoming["text"], incoming["turn"], incoming["topic"], incoming["filed"]), (f"PICK {b} please", turn, b, {"by": "auto", "from": a, "to": b}))
        self.assertTrue(all(e["topic"] == b and e["turn"] == turn for e in shown))
        self.assertTrue(all(e["text"].startswith("echo: ") for e in shown if e["from"] == "lead" and e["kind"] == "msg"))  # the tag is cut from the log
        # the topic it was sent in keeps the message alone, as a line pointing to where it went: nothing else, and no count
        self.assertEqual([(e["text"], e["moved"]) for e in self.entries(a)], [(f"PICK {b} please", {"to": b, "by": "auto"})])
        self.assertNotIn("filed", self.entries(a)[0])
        topics = self.lead_topics()
        self.assertEqual((topics[a]["answers"], topics[a]["last"]), ([], topics[a]["created"]))
        self.assertEqual(len(topics[b]["answers"]), 1)
        self.assertEqual(next(m for m in self.get_api("/api/members") if m["name"] == "lead")["answers"], [])  # not All's own either
        self.assertNotEqual(gen(), before)  # the page reads the open chat's log again
        # All shows the whole turn, in its new topic
        self.assertEqual({e["topic"] for e in self.entries() if e.get("turn") == turn}, {b})
        self.assertEqual(next(e for e in self.log("lead") if e.get("turn") == turn and e.get("incoming"))["topic"], a)  # the log keeps where it was sent
        self.assertEqual((self.root / "teams" / ".run-main" / "lead.topic").read_text(), f"{a}\n{turn}")  # where it started and its id; the move is in moves
        # from All: filed into a topic the same way; the tag only in the result counts too
        turn = self.say(f"PICKR {a} again")
        self.assertEqual([e["text"] for e in self.entries(a) if e.get("turn") == turn][:1], [f"PICKR {a} again"])
        self.assertEqual(next(e for e in self.entries(a) if e.get("incoming") and e["turn"] == turn)["filed"], {"by": "auto", "from": None, "to": a})
        self.assertTrue(all(e["text"].startswith("echo: ") for e in self.entries(a) if e["from"] == "lead" and e["kind"] == "msg"))
        self.assertEqual([e["text"] for e in self.entries(a) if e["from"] == "lead" and e["kind"] == "msg"], [f"echo: {self.calls_list()[-1]['prompt']}"])
        self.assertEqual(self.entries(b)[-1]["turn"], self.entries(b)[0]["turn"])  # b has just the first turn
        # a tag is only a request: a bad id, a closed topic, the topic it is in, no tag and a second tag all leave it where it was sent
        for text, where in ((f"PICK 00000000 x", a), (f"PICK {c} x", a), (f"PICK {a} x", a), ("plain", b)):
            turn = self.say(text, where)
            self.assertEqual({e["topic"] for e in self.entries(where) if e.get("turn") == turn}, {where}, text)
            self.assertFalse(any("filed" in e or "moved" in e for e in self.entries(where)[-4:]), text)
        # no note: a reply or choice answer (fixed), a slash command, no open topic, someone else's chat, not from the page
        self.say("fixed", a, fixed=True)
        self.assertNotIn("coteam: the human", self.calls_list()[-1]["prompt"])
        self.assertEqual(self.post("/api/say", {"name": "lead", "text": "/compact", "topic": a})[0], 200)
        self.wait_for(lambda: any(e["text"].startswith("context compacted") for e in self.log("lead")), "compacted")
        self.assertEqual(self.calls_list()[-1]["prompt"], "/compact")
        self.coteam("say", "lead", "cli")
        self.wait_for(lambda: self.calls_list()[-1]["prompt"] == "cli", "the human's CLI")
        self.coteam("hire", "bob", "--role", "x")
        self.say("hello", name="bob")
        self.assertEqual(self.calls_list()[-1]["prompt"], "hello")
        for t in (a, b):
            self.assertEqual(self.post("/api/topic", {"id": t, "closed": True})[0], 200)
        self.wait_idle("lead")
        self.say("PICK %s closed" % a)
        self.assertEqual(self.calls_list()[-1]["prompt"], f"PICK {a} closed")  # costs nothing: no open topic, no note

    def test_topic_move_by_the_human(self):
        self.background_api()
        a, b = self.new_topic("a"), self.new_topic("b")
        move = lambda turn, topic: self.post("/api/move", {"name": "lead", "turn": turn, "topic": topic})  # noqa: E731
        # a turn the member didn't file (no tag) moves too; the topic it was sent in keeps a line
        turn = self.say("plain", a)
        self.assertEqual(move(turn, b)[0], 200)
        self.assertEqual(self.entries(b)[0]["filed"], {"by": "you", "from": a, "to": b})
        self.assertEqual(self.entries(a)[0]["moved"], {"to": b, "by": "you"})
        self.assertEqual(len(self.entries(a)), 1)
        self.assertEqual(self.lead_topics()[a]["answers"], [])
        self.assertEqual(len(self.lead_topics()[b]["answers"]), 1)
        # to none: it shows in All with no topic
        self.assertEqual(move(turn, "")[0], 200)
        self.assertEqual(self.entries(b), [])
        self.assertEqual(self.entries(a)[0]["moved"], {"to": None, "by": "you"})
        first = next(e for e in self.entries() if e.get("turn") == turn and e.get("incoming"))
        self.assertEqual((first.get("topic"), first["filed"]), (None, {"by": "you", "from": a, "to": None}))
        self.assertEqual(len(next(m for m in self.get_api("/api/members") if m["name"] == "lead")["answers"]), 1)  # All counts it now
        # back to where it was sent: no line left, and no mark
        self.assertEqual(move(turn, a)[0], 200)
        self.assertTrue(all("moved" not in e and "filed" not in e for e in self.entries(a)))
        self.assertEqual(len(self.entries(a)), len([e for e in self.log("lead") if e.get("turn") == turn]) - 1)  # without the result mark
        self.assertEqual(self.entries(b), [])
        # refusals: nothing is recorded
        for body in ({"name": "lead", "turn": "0" * 12, "topic": a}, {"name": "lead", "turn": "../x", "topic": a}, {"name": "lead", "turn": turn, "topic": "00000000"},
                     {"name": "lead", "turn": 5, "topic": a}, {"name": "lead", "topic": a}, {"name": "nobody", "turn": turn, "topic": a},
                     {"name": "lead", "turn": turn, "topic": ["x"]}):
            self.assertEqual(self.post("/api/move", body)[0], 400, body)
        self.coteam("hire", "bob", "--role", "x")  # another member's chat has none of the lead's turns, or the lead's topics
        self.assertEqual(self.post("/api/move", {"name": "bob", "turn": turn, "topic": a})[0], 400)
        self.assertEqual(self.post("/api/topic", {"id": b, "closed": True})[0], 200)
        self.assertEqual(self.post("/api/move", {"name": "lead", "turn": turn, "topic": b}), (400, {"error": "reopen the topic first"}))
        # only the human's messages: a line a member wrote with a turn id is no message to move
        forged = {"ts": "2026-01-01T00:00:00+00:00", "from": "lead", "kind": "msg", "text": "x", "turn": "1" * 12, "incoming": True}
        with open(self.home / "logs" / "lead.jsonl", "a") as f:
            f.write(json.dumps(forged) + "\n")
        self.assertEqual(self.post("/api/move", {"name": "lead", "turn": "1" * 12, "topic": a})[0], 400)
        # a damaged list isn't saved over (it would lose the human's choices), and reads as no moves
        store = self.root / "teams" / ".run-main" / "lead.moves.json"
        store.write_text("{not json")
        self.assertEqual(move(turn, a)[0], 400)
        self.assertEqual(store.read_text(), "{not json")
        self.assertEqual(self.entries(a)[0]["turn"], turn)

    def test_human_move_wins_over_the_members_pick(self):
        gate, hold = self.tmp / "gate", self.tmp / "hold"
        with unittest.mock.patch.dict(self.env, {"FAKE_GATE": str(gate), "FAKE_HOLD": str(hold)}):  # the server's turns need them
            self.background_api()
            a, b = self.new_topic("a"), self.new_topic("b")
            # the draft hides the tag and follows the pick: the topic it was sent in has none
            status, out = self.post("/api/say", {"name": "lead", "text": f"STREAM1 PICK {b}", "topic": a})
            self.wait_for(lambda: self.get_api(f"/api/log/lead?topic={b}")["draft"], "the draft in the topic it is filed in")
            self.assertEqual(self.get_api(f"/api/log/lead?topic={b}")["draft"]["text"], "Hel")
            self.assertIsNone(self.get_api(f"/api/log/lead?topic={a}")["draft"])
            self.assertEqual((self.lead_topics()[a]["running"], self.lead_topics()[b]["running"]), (False, True))  # "running" (and Stop) follow the pick
            gate.touch()
            self.wait_for(lambda: self.log("lead")[-1]["kind"] == "result", "the turn's end")
            self.assertEqual(self.entries(b)[0]["filed"]["by"], "auto")
            # the human moves a turn before the member's tag comes: the tag is cut, the choice stays
            status, out = self.post("/api/say", {"name": "lead", "text": f"HOLDTAG PICK {b}", "topic": a})
            turn = out["turn"]
            self.wait_for(lambda: any(e.get("turn") == turn and e.get("incoming") for e in self.log("lead")), "the message to be logged")
            self.assertEqual(self.post("/api/move", {"name": "lead", "turn": turn, "topic": ""})[0], 200)
            hold.touch()
            self.wait_for(lambda: any(e.get("turn") == turn and e["kind"] == "result" for e in self.log("lead")), "the turn's end")
        self.assertEqual([e["text"] for e in self.entries(b) if e.get("turn") == turn], [])
        shown = [e for e in self.entries() if e.get("turn") == turn]
        self.assertEqual((shown[0]["filed"], "topic" in shown[-1], shown[-1]["text"].startswith("echo: ")), ({"by": "you", "from": a, "to": None}, False, True))
        self.assertEqual(json.loads((self.root / "teams" / ".run-main" / "lead.moves.json").read_text())[turn], {"topic": "", "by": "you"})
        # a move back to where it was sent is a choice too: a later tag doesn't change it
        self.assertEqual(self.post("/api/move", {"name": "lead", "turn": turn, "topic": a})[0], 200)
        self.assertEqual(json.loads((self.root / "teams" / ".run-main" / "lead.moves.json").read_text())[turn], {"topic": a, "by": "you"})
        self.assertTrue(all("moved" not in e and "filed" not in e for e in self.entries(a) if e.get("turn") == turn))

    def test_topic_tag_with_voice(self):
        gate = self.tmp / "gate"
        with unittest.mock.patch.dict(self.env, {"FAKE_GATE": str(gate)}):
            self.background_api()
        self.voice_plugin()
        self.coteam("hire", "rita", "--role", "x")
        a, b = self.new_topic("a", "rita"), self.new_topic("b", "rita")
        feed = lambda: [i["text"] for i in self.get_api(f"/api/plugin-feed?id={self.VOICE}&after=0")["items"]]
        turn = self.say(f"VOICEBLOCK PICK {b}", a, name="rita", plugins=self.ASK)
        answer = [e for e in self.entries(b, "rita") if e["kind"] == "msg" and e["from"] == "rita"][-1]
        self.assertEqual((answer["text"].startswith("echo: "), "voice" in answer, feed()), (True, False, ["All done."]))
        self.assertNotIn("<", answer["text"].replace("<topic>", "", 0).split("[coteam")[0])  # no tag, no block
        # the tag in the result, the block after it
        self.say(f"VOICERESULT PICKR {a}", b, name="rita", plugins=self.ASK)
        self.assertEqual((self.entries(a, "rita")[-1]["text"].startswith("echo: VOICERESULT"), feed()[-1]), (True, "At the end."))  # only the feed has it
        # the draft: the tag is cut first, then the block
        self.assertEqual(self.post("/api/say", {"name": "rita", "text": f"STREAM1 STREAMVOICE PICK {b}", "topic": a, "plugins": self.ASK})[0], 200)
        self.wait_for(lambda: self.get_api(f"/api/log/rita?topic={b}")["draft"], "the draft")
        self.assertEqual(self.get_api(f"/api/log/rita?topic={b}")["draft"]["text"], "Hi ")
        gate.touch()
        self.wait_for(lambda: self.log("rita")[-1]["kind"] == "result", "the turn's end")

    def test_forged_turn_ids_and_many_moves(self):
        self.background_api()
        a, b = self.new_topic("a"), self.new_topic("b")
        turn = self.say("hello", a)
        self.assertEqual(self.post("/api/move", {"name": "lead", "turn": turn, "topic": b})[0], 200)
        # members write their logs: a `turn` that isn't an id must break neither the members list nor a chat
        forged = "".join(json.dumps({"ts": "2026-01-01T00:00:00+00:00", "from": "lead", "kind": "msg", "text": f"f{i}", "topic": a, "turn": t, "incoming": True}) + "\n"
                         for i, t in enumerate(([], {}, 5, None, "xyz", [turn], {"a": 1})))
        with open(self.home / "logs" / "lead.jsonl", "a") as f:
            f.write(forged)
        log = self.home / "logs" / "lead.jsonl"  # a bare string that holds the turn id, ahead of the real line
        log.write_text(json.dumps(f"x {turn}") + "\n" + json.dumps(7) + "\n" + log.read_text())
        self.assertEqual(self.post("/api/move", {"name": "lead", "turn": turn, "topic": a})[0], 200)
        self.assertEqual(self.post("/api/move", {"name": "lead", "turn": turn, "topic": b})[0], 200)
        self.assertTrue(next(m for m in self.get_api("/api/members") if m["name"] == "lead")["topics"])
        for q in ("", f"?topic={a}", f"?topic={b}"):
            self.assertGreaterEqual(len(self.get_api("/api/log/lead" + q)["entries"]), 1, q)
        # a turn moved into a topic shows there, and the other turns' lines are skipped unparsed
        self.assertEqual([e["turn"] for e in self.entries(b) if e.get("incoming")], [turn])
        self.assertEqual(len([e for e in self.entries(a) if isinstance(e.get("turn"), str) and e.get("incoming")]), 2)  # the stub and the forged "xyz"

    def test_topic_tag_pieces(self):
        load_coteam("coteam_tagpieces")
        turns = sys.modules["coteam_lib.turns"]
        self.assertEqual(turns.split_topic("<topic>0a1b2c3d</topic>\nHello"), ("Hello", "0a1b2c3d"))
        self.assertEqual(turns.split_topic(" <topic> 0a1b2c3d </topic>Hi"), ("Hi", "0a1b2c3d"))
        for text in ("Hi <topic>0a1b2c3d</topic>", "<topic>0A1B2C3D</topic>", "<topic>0a1b2c3</topic>", "`<topic>0a1b2c3d</topic>`", "x"):
            self.assertEqual(turns.split_topic(text), (text, None), text)
        for part, pending in (("", True), ("<", True), ("<top", True), ("<topic>", True), ("<topic>0a1b", True), ("<topic>0a1b2c3d</topi", True),
                              ("<topic> 0a1b2c3d </topi", True), ("  <topic>\n0a1b2c3d  ", True), ("<topic>0a1b2c3d1", False), ("<topic>0a1</topic>", False),
                              ("<topic>0a1b2c3d</topic>", False), ("<topic> 0a1b2c3d </topic> ", False), ("Hi", False), ("<b>", False), ("<topic>zz long enough to be words about it", False)):
            self.assertEqual(turns.tag_pending(part), pending, part)
    def test_stop_after_a_move_follows_the_topic_the_turn_is_in_now(self):
        self.background_api()
        a, b = self.new_topic("a"), self.new_topic("b")
        run = self.root / "teams" / ".run-main"
        status, out = self.post("/api/say", {"name": "lead", "text": "SLOW", "topic": a})
        turn = out["turn"]
        self.wait_for(lambda: (run / "lead.pid").exists() and (run / "lead.pid").read_text().split(), "the turn")
        cli = int((run / "lead.pid").read_text().split()[0])
        for text, t in (("SLOW qa", a), ("SLOW qb", b)):
            self.assertEqual(self.post("/api/say", {"name": "lead", "text": text, "topic": t})[0], 200)
        # the human moves the running turn from a to b: it is in b for Stop, "running" and the draft
        self.assertEqual(self.post("/api/move", {"name": "lead", "turn": turn, "topic": b})[0], 200)
        topics = self.lead_topics()
        self.assertEqual((topics[a]["running"], topics[b]["running"]), (False, True))
        (self.home / "logs" / "lead.draft.json").write_text(json.dumps({"text": "Hel", "ts": "t", "topic": a, "turn": turn}))
        self.assertEqual([bool(self.get_api(f"/api/log/lead?topic={t}")["draft"]) for t in (a, b)], [False, True])
        self.assertEqual(self.post("/api/stop", {"name": "lead", "turn": cli})[0], 200)
        self.wait_for(lambda: not self.alive(cli), "the CLI to die")
        self.wait_for(lambda: self.calls_list()[-1]["prompt"].startswith("SLOW qa"), "a's message to run")  # b's was dropped
        self.assertEqual(self.get_api("/api/queue/lead"), [])
        self.assertFalse(any(c["prompt"].startswith("SLOW qb") for c in self.calls_list()))
        stopped = [e for e in self.log("lead") if e["text"].startswith("stopped by")][-1]
        self.assertEqual((stopped.get("topic"), stopped.get("turn")), (b, turn))
        # the notice follows the turn when it is moved on again
        self.assertEqual(self.post("/api/move", {"name": "lead", "turn": turn, "topic": a})[0], 200)
        self.assertIn("stopped by you", [e["text"] for e in self.entries(a) if e.get("turn") == turn])
        self.wait_for(lambda: (run / "lead.pid").exists() and (run / "lead.pid").read_text().split(), "the turn")
        self.coteam("stop", "lead")
        self.wait_idle("lead")

    def test_a_move_waits_for_a_stop_in_progress(self):
        mod, _ = self.in_process()
        a, b = mod.save_topic(of="lead", name="a"), mod.save_topic(of="lead", name="b")
        done = threading.Event()
        worker = threading.Thread(target=lambda: (mod.move("lead", "0123456789ab", b, "auto"), done.set()))
        with mod.locked("lead.queue"):  # a Stop holds it from reading the turn's topic to dropping what waits in it
            worker.start()
            self.assertFalse(done.wait(0.5), "the pick landed in the middle of a Stop")
        self.assertTrue(done.wait(10))
        worker.join()
        self.assertEqual(mod.read_moves("lead")["0123456789ab"]["topic"], b)
        self.assertNotEqual(a, b)

    def test_stop_and_the_queue_use_the_topic_a_queued_turn_is_in_now(self):
        self.background_api()
        a, b = self.new_topic("a"), self.new_topic("b")
        run = self.root / "teams" / ".run-main"
        old = "0123456789ab"  # a turn that was put back in the queue after it was moved to b
        line = {"ts": "2026-01-01T00:00:00+00:00", "from": "you", "kind": "msg", "text": "old", "turn": old, "incoming": True, "topic": a}
        (self.home / "logs" / "lead.jsonl").write_text(json.dumps(line) + "\n")
        self.assertEqual(self.post("/api/move", {"name": "lead", "turn": old, "topic": b})[0], 200)
        status, out = self.post("/api/say", {"name": "lead", "text": "SLOW", "topic": a})
        self.wait_for(lambda: (run / "lead.pid").exists() and (run / "lead.pid").read_text().split(), "the turn")
        cli = int((run / "lead.pid").read_text().split()[0])
        again = {"id": old, "ts": "2026-01-01T00:00:00+00:00", "from": "you", "kind": "msg", "text": "old again", "topic": a}
        with open(self.home / "queue" / "lead.jsonl", "a") as f:
            f.write(json.dumps(again) + "\n")
        self.assertEqual(self.post("/api/say", {"name": "lead", "text": "SLOW qa", "topic": a})[0], 200)
        topics = self.lead_topics()
        self.assertEqual((topics[a]["queued"], topics[b]["queued"]), (1, 1))
        self.assertEqual([q.get("topic") for q in self.get_api("/api/queue/lead")], [b, a])
        self.assertEqual(self.post("/api/stop", {"name": "lead", "turn": cli})[0], 200)
        self.wait_for(lambda: not self.alive(cli), "the CLI to die")
        self.wait_for(lambda: any(c["prompt"].startswith("old again") for c in self.calls_list()), "the moved turn to run")
        self.assertFalse(any(c["prompt"].startswith("SLOW qa") for c in self.calls_list()))  # a's message went, b's stayed
        self.wait_idle("lead")

    def test_stop_leaves_the_queue_alone_when_it_cant_tell_the_topic(self):
        self.background_api()
        a = self.new_topic("a")
        run = self.root / "teams" / ".run-main"
        for damage in ("dir", "bad record"):
            moves = run / "lead.moves.json"
            if damage == "dir":
                moves.mkdir()
            else:
                moves.write_text(json.dumps({"0123456789ab": {"topic": "", "by": "you"}, "nonsense": 1}))
            self.assertEqual(self.post("/api/say", {"name": "lead", "text": "SLOW", "topic": a})[0], 200)
            self.wait_for(lambda: (run / "lead.pid").exists() and (run / "lead.pid").read_text().split(), "the turn")
            cli = int((run / "lead.pid").read_text().split()[0])
            self.assertEqual(self.post("/api/say", {"name": "lead", "text": "queued in a", "topic": a})[0], 200)
            self.assertEqual(self.post("/api/stop", {"name": "lead", "turn": cli})[0], 200, damage)
            self.wait_for(lambda: not self.alive(cli), "the CLI to die")
            self.wait_for(lambda: self.calls_list()[-1]["prompt"].startswith("queued in a"), "the queued message to run")  # kept
            self.wait_idle("lead")
            self.assertIn("so the queue was left alone", [e["text"] for e in self.log("lead") if e["text"].startswith("stopped by")][-1], damage)
            moves.rmdir() if moves.is_dir() else moves.unlink()

    def test_a_pick_after_a_stop_does_not_move_the_turn(self):
        mod, _ = self.in_process()
        b = mod.save_topic(of="lead", name="b")
        run = self.root / "teams" / ".run-main"
        turn = "0123456789ab"
        (run / "lead.stopped").write_text("")  # Stop's mark: it has dropped the queue of the topic the turn was in
        self.assertFalse(mod.move("lead", turn, b, "auto"))
        self.assertEqual(mod.read_moves("lead"), {})
        line = {"ts": "2026-01-01T00:00:00+00:00", "from": "you", "kind": "msg", "text": "hi", "turn": turn, "incoming": True}
        (self.home / "logs" / "lead.jsonl").write_text(json.dumps(line) + "\n")
        self.assertTrue(mod.move("lead", turn, b, "you"))  # the human's own move still goes
        self.assertEqual(mod.read_moves("lead")[turn]["topic"], b)

    def test_stop_leaves_the_queue_alone_for_a_malformed_topic_file(self):
        self.background_api()
        a = self.new_topic("a")
        run = self.root / "teams" / ".run-main"
        queued = 0
        for junk in ("not a topic\n", f"{a}\nnot a turn", "\n\nmore"):
            self.assertEqual(self.post("/api/say", {"name": "lead", "text": "SLOW", "topic": a})[0], 200)
            self.wait_for(lambda: (run / "lead.pid").exists() and (run / "lead.pid").read_text().split(), "the turn")
            cli = int((run / "lead.pid").read_text().split()[0])
            (run / "lead.topic").write_text(junk)
            self.assertEqual(self.post("/api/say", {"name": "lead", "text": "queued, no topic"})[0], 200)
            self.assertEqual(self.post("/api/stop", {"name": "lead", "turn": cli})[0], 200, junk)
            self.wait_for(lambda: not self.alive(cli), "the CLI to die")
            # the queued message of an earlier round is also the last call: wait for this round's own run
            self.wait_for(lambda: len([c for c in self.calls_list() if c["prompt"].startswith("queued, no topic")]) > queued, "the queued message to run")
            queued += 1
            self.wait_idle("lead")
            self.assertIn("so the queue was left alone", [e["text"] for e in self.log("lead") if e["text"].startswith("stopped by")][-1], junk)

    def test_a_damaged_moves_record_is_not_saved_over(self):
        mod, _ = self.in_process()
        b = mod.save_topic(of="lead", name="b")
        moves = self.root / "teams" / ".run-main" / "lead.moves.json"
        text = json.dumps({"0123456789ab": {"topic": "", "by": "you"}, "nonsense": 1})
        moves.write_text(text)
        with self.assertRaises(mod.Err):
            mod.move("lead", "ba9876543210", b, "auto")
        self.assertEqual(moves.read_text(), text)
        self.assertEqual(set(mod.read_moves("lead")), {"0123456789ab"})  # a read for display still skips it

    def test_moves_are_per_member(self):
        self.coteam("hire", "bob", "--role", "x")
        self.background_api()
        a, c = self.new_topic("a"), self.new_topic("c", "bob")
        turn = self.say("hello", a)
        # the same turn id in another member's log (queue ids are unique per queue only)
        line = {"ts": "2026-01-01T00:00:00+00:00", "from": "you", "kind": "msg", "text": "hi", "turn": turn, "incoming": True, "topic": c}
        (self.home / "logs" / "bob.jsonl").write_text(json.dumps(line) + "\n")
        gens = lambda: {m["name"]: m["moves"] for m in self.get_api("/api/members")}  # noqa: E731
        before = gens()
        b = self.new_topic("b")
        self.assertEqual(self.post("/api/move", {"name": "lead", "turn": turn, "topic": b})[0], 200)
        self.assertEqual([e["topic"] for e in self.entries(name="bob") if e.get("turn") == turn], [c])  # bob's line stays
        after = gens()
        self.assertEqual((after["bob"], after["lead"] != before["lead"]), (before["bob"], True))
        self.assertEqual(self.post("/api/move", {"name": "bob", "turn": turn, "topic": None})[0], 200)
        self.assertEqual(([e.get("topic") for e in self.entries(name="bob") if e.get("turn") == turn], {e["topic"] for e in self.entries() if e.get("turn") == turn}), ([None], {b}))

    def test_say_stays_in_the_topic_it_is_filed_in(self):
        self.background_api()
        a, b = self.new_topic("a"), self.new_topic("b")
        run = self.root / "teams" / ".run-main"
        env = {"COTEAM_MEMBER": "lead", "COTEAM_TEAM": "main", "COTEAM_TOPIC": a}
        self.coteam("hire", "bob", "--role", "x")
        # the turn's own topic, as the run folder has it once the member filed it; the environment's where that can't be read
        for setup, want in (("file", b), ("none", a), ("dir", a)):
            (run / "lead.topic").unlink(missing_ok=True)
            if (run / "lead.topic").is_dir():
                (run / "lead.topic").rmdir()
            if setup == "file":
                (run / "lead.topic").write_text(b)
            elif setup == "dir":
                (run / "lead.topic").mkdir()
            self.coteam("say", "bob", setup, **env)
            self.wait_idle("bob")
            line = next(e for e in self.log("bob") if e.get("incoming") and e["text"] == setup)
            self.assertEqual(line.get("topic"), want, setup)
        # --team: another team's run folder has no turn of the sender's
        load_coteam("coteam_sayteam")
        turns = sys.modules["coteam_lib.turns"]
        (run / "lead.topic").unlink(missing_ok=True) if not (run / "lead.topic").is_dir() else (run / "lead.topic").rmdir()
        (run / "lead.topic").write_text(b)
        with unittest.mock.patch.dict(os.environ, {**env, "COTEAM_TEAM": "elsewhere"}), unittest.mock.patch.object(turns.core, "TEAM", "main"):
            self.assertEqual(turns.say_topic(), a)
        with unittest.mock.patch.dict(os.environ, {**env, "COTEAM_MEMBER": "you"}):
            self.assertIsNone(turns.say_topic())

    def test_stop_drops_only_its_topic(self):
        self.background_api()
        a, b = self.new_topic("a"), self.new_topic("b")
        for running, waiting, left in ((a, [a, b, None], ["b", "plain"]), (None, [a, None], ["a"])):
            self.assertEqual(self.post("/api/say", {"name": "lead", "text": "SLOW", "topic": running})[0], 200)
            run = self.root / "teams" / ".run-main"
            self.wait_for(lambda: (run / "lead.pid").exists() and (run / "lead.pid").read_text(), "the turn")
            cli = int((run / "lead.pid").read_text().split()[0])
            for t in waiting:  # SLOW again, so what survives is still there to look at
                self.assertEqual(self.post("/api/say", {"name": "lead", "text": "SLOW " + ("a" if t == a else "b" if t == b else "plain"), "topic": t})[0], 200)
            queue = self.get_api("/api/queue/lead")
            self.assertEqual([q.get("topic") for q in queue], waiting)
            topics = self.lead_topics()
            self.assertEqual((topics[a]["running"], topics[a]["queued"]), (running == a, waiting.count(a)))
            # the draft shows in All and in its own topic only, by the topic in the file: not the running turn's marker, which a
            # poll may have read before the next turn (b here) began writing
            for of in (running, b):
                (self.home / "logs" / "lead.draft.json").write_text(json.dumps({"text": "Hel", "ts": "t", **({"topic": of} if of else {})}))
                self.assertEqual(self.get_api("/api/log/lead")["draft"], {"text": "Hel", "ts": "t"})
                for t in (a, b):
                    self.assertEqual(bool(self.get_api(f"/api/log/lead?topic={t}")["draft"]), of == t, (of, t))
            self.assertEqual(self.post("/api/stop", {"name": "lead", "turn": cli})[0], 200)
            self.wait_for(lambda: not self.alive(cli), "the CLI to die")
            self.assertEqual([(e["text"], e.get("topic")) for e in self.log("lead") if e["text"].startswith("stopped by")][-1], ("stopped by you", running))
            # the next of the other topics runs; stop until nothing is left
            ran = []
            while left:
                self.wait_for(lambda: self.calls_list()[-1]["prompt"].startswith("SLOW " + left[0]), left[0])
                self.wait_for(lambda: (run / "lead.pid").exists() and (run / "lead.pid").read_text().split(), "the turn")
                ran.append(left.pop(0))
                self.coteam("stop", "lead")
            self.wait_idle("lead")
            self.assertEqual(self.get_api("/api/queue/lead"), [])
        # shutdown's note is the running turn's too
        turn = self.post("/api/say", {"name": "lead", "text": "SLOW", "topic": b})[1]["turn"]
        self.wait_for(lambda: (run / "lead.pid").exists() and (run / "lead.pid").read_text().split(), "the turn")
        self.coteam("shutdown")
        self.assertEqual((self.log("lead")[-1]["text"], self.log("lead")[-1].get("topic"), self.log("lead")[-1].get("turn")), ("stopped: app closed", b, turn))

    def test_stop_with_a_damaged_queue(self):
        self.background_api()
        a = self.new_topic()
        queue = self.home / "queue" / "lead.jsonl"
        run = self.root / "teams" / ".run-main"

        def turn(text, topic=None):
            self.assertEqual(self.post("/api/say", {"name": "lead", "text": text, "topic": topic})[0], 200)
            self.wait_for(lambda: (run / "lead.pid").exists() and (run / "lead.pid").read_text().split(), "the turn")
            return int((run / "lead.pid").read_text().split()[0])

        # a line too deeply nested to parse is a damaged line: it doesn't break Stop halfway, nor the queue's readers
        cli = turn("SLOW", a)
        self.assertEqual(self.post("/api/say", {"name": "lead", "text": "dropped", "topic": a})[0], 200)
        with queue.open("a") as f:
            f.write("[" * 100000 + "\n")
        self.assertEqual(self.post("/api/say", {"name": "lead", "text": "SLOW next"})[0], 200)
        self.assertEqual([q["text"] for q in self.get_api("/api/queue/lead")], ["dropped", "SLOW next"])
        self.assertEqual(self.lead_topics()[a]["queued"], 1)
        self.assertEqual(self.post("/api/queue-drop", {"name": "lead", "id": "nope"}), (400, {"error": "already started or gone"}))
        self.assertEqual(self.post("/api/stop", {"name": "lead", "turn": cli})[0], 200)
        self.wait_for(lambda: self.calls_list()[-1]["prompt"].startswith("SLOW next"), "the plain message to run")
        texts = [e["text"] for e in self.log("lead")]
        self.assertIn("stopped by you", texts)
        self.assertTrue(any(t.startswith("dropped a damaged queue line") for t in texts))
        self.assertNotIn("dropped", [c["prompt"] for c in self.calls_list()])
        self.coteam("stop", "lead")
        self.wait_idle("lead")
        # a queue that can't be read at all never blocks Stop (a member could make itself unstoppable), and is left alone
        cli = turn("SLOW")
        queue.unlink(missing_ok=True)
        queue.mkdir()
        status, out = self.post("/api/stop", {"name": "lead", "turn": cli})
        self.assertEqual(status, 400)
        self.assertIn("not a plain file", out["error"])
        self.wait_for(lambda: not self.alive(cli), "the CLI to die")
        self.assertEqual(self.log("lead")[-1]["text"], "stopped by you")
        self.assertTrue(queue.is_dir())
        queue.rmdir()

    def test_topic_lists_its_latest_answers(self):
        self.background_api()
        a, b = self.new_topic("a"), self.new_topic("b")
        log = self.home / "logs" / "lead.jsonl"
        log.parent.mkdir(exist_ok=True)
        lines = [{"ts": f"t{i:02}", "from": "lead", "kind": "result", "text": "r", "topic": a, "to": "you"} for i in range(22)]
        lines.append({"ts": "t99", "from": "lead", "kind": "result", "text": "r", "topic": a, "to": "bob"})  # not for the human
        log.write_text("".join(json.dumps(e) + "\n" for e in lines))
        t = self.lead_topics()
        self.assertEqual(t[a]["answers"], [f"t{i:02}" for i in range(21, 1, -1)])
        self.assertEqual(t[a]["answered"], "t21")
        self.assertEqual((t[b]["answers"], t[b]["answered"]), ([], None))

    def test_members_list_the_latest_answers_with_no_topic(self):
        self.coteam("hire", "bob", "--role", "x")
        self.background_api()
        a = self.new_topic("a")
        logs = self.home / "logs"
        logs.mkdir(exist_ok=True)
        answers = lambda: {m["name"]: m["answers"] for m in self.get_api("/api/members")}
        line = lambda who, kind, ts, **more: json.dumps({"ts": ts, "from": who, "kind": kind, "text": "x", **more}) + "\n"
        result = lambda who, ts, to="you", **more: line(who, "result", ts, to=to, **more)
        (logs / "lead.jsonl").write_text("".join(result("lead", f"t{i:02}") for i in range(22))
                                         + result("lead", "t90", "bob") + result("lead", "t99", topic=a))
        # whose line started the turn: only the human's count for a member, though a turn on a reply is marked "you" too
        turns = [("you", "msg", "you", "1"), ("lead", "msg", "lead", "2"), ("lead", "reply", "you", "3"),
                 ("coteam", "msg", "you", "4"), ("you", "msg", "you", "5")]
        (logs / "bob.jsonl").write_text(result("bob", "u0")  # its start is unknown
                                        + "".join(line(frm, kind, f"u{n}", incoming=True) + result("bob", f"u{n}", to) for frm, kind, to, n in turns))
        got = answers()
        self.assertEqual(got["lead"], ["t90"] + [f"t{i:02}" for i in range(21, 2, -1)])  # to anyone; none of a topic's
        self.assertEqual(got["bob"], ["u5", "u1", "u0"])
        self.assertEqual(self.lead_topics()[a]["answers"], ["t99"])
        # a log from before the mark: a reply, or someone else's message, starts a turn
        (logs / "bob.jsonl").write_text("".join(line(frm, kind, f"o{n}") + line("bob", "msg", f"o{n}") + result("bob", f"o{n}")
                                                for n, frm, kind in ((1, "you", "msg"), (2, "lead", "reply"), (3, "lead", "msg"))))
        self.assertEqual(answers()["bob"], ["o1"])
        self.coteam("fire", "bob")
        self.assertEqual(answers()["bob"], [])  # the badge has no fired members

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
        self.assertEqual(bob(self.get_api("/api/members"), lambda m: m["answers"]), ["s3"])  # nor a count

    def test_topic_log_pages_and_queue_drop(self):
        self.background_api()
        a, b = self.new_topic("a"), self.new_topic("b")
        lines = [{"ts": f"t{i}", "from": "you", "kind": "msg", "text": str(i), **({"topic": t} if t else {})}
                 for i, t in enumerate([a, None, b, a, None, a, b])]
        lines.insert(3, {"ts": "t", "from": "lead", "kind": "result", "text": "r", "topic": a, "to": "you"})
        log = self.home / "logs" / "lead.jsonl"
        log.parent.mkdir(exist_ok=True)
        log.write_text("".join(json.dumps(e) + "\n" for e in lines) + f"quotes {a}, not JSON\n")
        page = lambda q: (lambda d: ([e["text"] for e in d["entries"]], d["start"], d["next"]))(self.get_api(f"/api/log/lead?topic={a}{q}"))  # noqa: E731
        self.assertEqual(page(""), (["0", "3", "5"], 0, 9))
        self.assertEqual(page("&limit=2"), (["3", "5"], 4, 9))  # start: where Show older goes on from
        self.assertEqual(page("&limit=2&before=4"), (["0"], 0, 9))  # nothing older of this topic
        self.assertEqual(page("&limit=3"), (["0", "3", "5"], 0, 9))
        self.assertEqual(page("&after=5"), (["5"], 5, 9))
        self.assertEqual(len(self.get_api("/api/log/lead")["entries"]), 7)  # All: everything, as before
        with self.assertRaises(urllib.error.HTTPError) as e:
            self.get_api("/api/log/lead?topic=nope")
        self.assertEqual(e.exception.code, 400)
        self.assertEqual(self.lead_topics()[a]["answered"], "t")
        # an unchanged log (size and time) isn't reread for the topic marks; a changed one is, past a line too deep to parse
        was, st = log.read_text(), log.stat()
        log.write_text(was.replace('"ts": "t", "from": "lead", "kind": "result"', '"ts": "u", "from": "lead", "kind": "result"'))
        os.utime(log, ns=(st.st_atime_ns, st.st_mtime_ns))
        self.assertEqual(self.lead_topics()[a]["answered"], "t")
        with log.open("a") as f:
            f.write('{"topic": ' + "[" * 100000 + "\n")
        self.assertEqual(self.lead_topics()[a]["answered"], "u")
        log.write_text(was)
        # a queued message of a topic removed by the human: the note stays in the topic
        self.coteam("say", "lead", "waiting", COTEAM_MEMBER="bob", COTEAM_TOPIC=b, CODEX_SANDBOX="1")
        queue = self.get_api("/api/queue/lead")
        self.assertEqual([q["topic"] for q in queue], [b])
        self.assertEqual(self.post("/api/queue-drop", {"name": "lead", "id": queue[0]["id"]})[0], 200)
        note = json.loads(log.read_text().splitlines()[-1])
        self.assertEqual((note.get("topic"), note["kind"]), (b, "event"))
        # a turn that fails, and an answer with nobody to take it, are noted in the topic too
        self.coteam("say", "lead", "x", COTEAM_MEMBER="bob", COTEAM_TOPIC=a, COTEAM_CLAUDE="/nonexistent")
        self.wait_for(lambda: "reply not delivered" in log.read_text() and "turn failed" in log.read_text(), "the errors")
        errors = [json.loads(line) for line in log.read_text().splitlines()[-2:]]
        self.assertEqual([(e["kind"], e.get("topic")) for e in errors], [("error", a)] * 2)

    def test_a_nested_log_line_is_damaged(self):
        self.background_api()
        a = self.new_topic()
        ts = time.strftime("%Y-%m-%dT%H:%M:%S+00:00", time.gmtime())
        line = lambda text: json.dumps({"ts": ts, "from": "you", "kind": "msg", "text": text, "topic": a, "incoming": True})  # noqa: E731
        nested = lambda text, x: line(text)[:-1] + ', "x": ' + x + "}"  # noqa: E731
        bad = [nested("needle http://github.com/o/r/pull/1", "[" * 100000),  # too deep to parse
               nested("needle http://github.com/o/r/pull/2", "[" * 990 + "]" * 990),  # parses, but could overflow the reply's encoder
               nested("needle", "{}")]
        # numbers a browser's JSON.parse refuses, so one would blank the whole chat
        numbers = [nested("needle", "Infinity"), nested("needle", "1e999")]
        log = self.home / "logs" / "lead.jsonl"
        log.parent.mkdir(exist_ok=True)
        log.write_text("".join(l + "\n" for l in [bad[2], line("needle one"), bad[1], bad[2], line("needle two http://github.com/o/r/pull/3"), *numbers, bad[0]]))  # all within the tails' 128 KB
        for url in ("/api/log/lead", f"/api/log/lead?topic={a}"):
            d = self.get_api(url)
            self.assertEqual(([e["text"][:10] for e in d["entries"]], d["next"]), (["needle one", "needle two"], 8), url)
        self.assertEqual([h["text"][:10] for h in self.get_api("/api/search/lead?q=needle")["hits"]], ["needle two", "needle one"])
        # the log tails (dashboard, Live), the topic marks and the Artifacts links skip them too
        team = self.get_api("/api/overview")["teams"][0]
        self.assertNotIn("unreadable", team)
        lead = next(m for m in team["members"] if m["name"] == "lead")
        self.assertEqual(lead["last"], ts)
        self.assertEqual([t["text"][:10] for t in self.get_api("/api/live")["teams"][0]["members"][0]["turns"]], ["needle one", "needle two"])
        self.assertEqual(self.lead_topics()[a]["last"], ts)
        self.assertEqual([x["url"] for x in self.get_api("/api/links")], ["http://github.com/o/r/pull/3"])
        # a member's first line (when they joined) as well
        mod = load_coteam("coteam_nest")
        mod.core.ROOT, mod.core.HOME = self.root, self.home
        self.assertIsNone(mod.joined("lead"))
        # a queue line forged with a nested time still shows in the chat: coteam's own line for it stays flat
        queue = self.home / "queue" / "lead.jsonl"
        queue.parent.mkdir(exist_ok=True)
        queue.write_text(json.dumps({"from": "you", "kind": "msg", "text": "forged", "ts": [1]}) + "\n")
        self.coteam("resume")
        self.wait_for(lambda: any(c["prompt"] == "forged" for c in self.calls_list()), "the forged message's turn")
        self.wait_idle("lead")
        self.assertIn("forged", [e["text"] for e in self.get_api("/api/log/lead")["entries"]])

    def test_bad_values_in_background_tasks_are_dropped(self):
        mod = load_coteam("coteam_bgsafe")
        mod.core.ROOT, mod.core.HOME = self.root, self.home
        mod.use_team("main")
        f = self.home / "logs" / "lead.background.json"
        f.parent.mkdir(exist_ok=True)
        good = {"description": "build", "since": "2020-01-01T00:00:00+00:00", "agent": False}
        with unittest.mock.patch.object(mod.views, "busy", lambda name: True):
            f.write_text('[{"description": "build", "since": "2020-01-01T00:00:00+00:00", "agent": false, "id": NaN, "out": [1], "step": 1e999},'
                         ' {"description": Infinity, "since": "x"}, {"since": "x"}, 7, "x", null]')
            self.assertEqual(mod.background("lead"), [good])
            f.write_text(json.dumps([{**good, "agent": "false", "id": True, "out": False, "command": True, "step": True}]))
            self.assertEqual(mod.background("lead"), [{"description": "build", "since": good["since"]}])
            for text in ("Infinity", "{}", "[" * 100000):
                f.write_text(text)
                self.assertEqual(mod.background("lead"), [], text[:20])

    def test_background_stop_survives_a_damaged_tasks_file(self):
        mod = load_coteam("coteam_bgstopsafe")
        mod.core.ROOT, mod.core.HOME = self.root, self.home
        mod.use_team("main")
        f = self.home / "logs" / "lead.background.json"
        f.parent.mkdir(exist_ok=True)
        with unittest.mock.patch.object(mod.turns, "busy", lambda name: True), unittest.mock.patch.object(mod.turns, "read_pid", lambda p: 1):
            for text in ("[" * 100000, '[{"id": "bg1", "out": "x"}]', "{}"):
                f.write_text(text)
                with self.assertRaisesRegex(mod.Err, "can't be stopped"):
                    mod.stop_task("lead", "bg1")

    def test_bad_values_in_slash_commands_are_dropped(self):
        self.background_api()
        f = self.home / "logs" / "lead.commands.json"
        f.parent.mkdir(exist_ok=True)
        for text, want in (('["compact", NaN, 1e999, ["x"], {"a": 1}, null, "cost"]', ["compact", "cost"]),
                           ('{"a": Infinity}', []), ("[" * 100000, [])):
            f.write_text(text)
            self.assertEqual(self.get_api("/api/commands?name=lead"), want, text[:20])

    def test_bad_id_or_time_in_a_queue_line_is_ignored(self):
        mod = load_coteam("coteam_qsafe")
        mod.core.ROOT, mod.core.HOME = self.root, self.home
        mod.use_team("main")
        q = self.home / "queue" / "lead.jsonl"
        q.parent.mkdir(exist_ok=True)
        q.write_text("".join('{"from": "you", "kind": "msg", "text": "%s", "id": %s, "ts": %s}\n' % x for x in (
            ("a", "NaN", "Infinity"), ("b", "[1]", '{"x": 1}'), ("c", "7", "1e999"))))
        items = mod.queue_list("lead")
        self.assertEqual([(i["id"], i["ts"], i["text"]) for i in items], [(None, None, t) for t in "abc"])
        for i in items:  # what the page sends back still finds the line, so it can be removed
            mod.drop("lead", "", "", i["from"], i["text"])
        self.assertEqual(q.read_text(), "")

    def test_stop_checks_the_turn_before_dropping_the_queue(self):
        self.coteam("hire", "bob", "--role", "x")
        self.coteam("say", "bob", "waiting", CODEX_SANDBOX="1")  # queued, no drainer: bob is idle
        self.assertIn("bob isn't working", self.coteam("stop", "bob", ok=False).stderr)
        self.assertIn("waiting", (self.home / "queue" / "bob.jsonl").read_text())  # a failed Stop drops nothing
        _, cli = self.slow_turn(self.home)
        self.coteam("say", "lead", "next up")
        self.background_api()
        with urllib.request.urlopen(f"http://127.0.0.1:{self.api_port}/api/members?team=main") as r:
            self.assertEqual(next(m for m in json.loads(r.read()) if m["name"] == "lead")["turn"], cli)
        # every team-scoped call names its team (the page always does): no default team
        self.assertEqual(self.post("/api/stop", {"team": "", "name": "lead"}), (400, {"error": "no team given"}))
        with self.assertRaises(urllib.error.HTTPError) as e:
            urllib.request.urlopen(f"http://127.0.0.1:{self.api_port}/api/members")
        self.assertEqual((e.exception.code, json.loads(e.exception.read())), (400, {"error": "no team given"}))
        # the page saw an earlier turn: this Stop came late and must leave the running turn and its queue alone
        self.assertEqual(self.post("/api/stop", {"name": "lead", "turn": cli + 1}), (400, {"error": "that turn already ended; lead is on the next one"}))
        self.assertTrue(self.alive(cli))
        self.assertIn("next up", (self.home / "queue" / "lead.jsonl").read_text())
        # the page's Stop must name a turn (between turns it has none); `coteam stop` needn't
        self.assertEqual(self.post("/api/stop", {"name": "lead"}), (400, {"error": "no turn to stop yet; try again in a moment"}))
        self.assertTrue(self.alive(cli))
        self.assertIn("next up", (self.home / "queue" / "lead.jsonl").read_text())
        self.assertEqual(self.post("/api/stop", {"name": "lead", "turn": cli})[0], 200)
        self.wait_for(lambda: not self.alive(cli), "the CLI to die")
        self.assertFalse((self.home / "queue" / "lead.jsonl").exists())

    def test_process_dying_after_first_reply(self):
        self.bg_turn("BGDIE")
        self.wait_for(lambda: len(self.rita_replies()) == 2, "the notice")
        self.assertEqual(self.rita_replies()[0], "echo: [from lead]\nBGDIE")  # kept, and sent once
        self.assertIn("exit 3", self.rita_replies()[1])
        self.assertIn("exit 3", [e for e in self.log("rita") if e["kind"] == "error"][-1]["text"])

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
        self.assertNotIn("~", self.coteam("usage").stdout.split("bob")[1].split("\n")[0])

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

    def test_json_files_are_replaced_whole(self):
        # team.json is written through a temp file, so no .tmp is left and a failed write keeps the old file
        self.coteam("settings", "--cap-usd", "7")
        self.assertEqual(json.loads((self.home / "team.json").read_text())["cap_usd"], 7)
        self.assertEqual([p for p in os.listdir(self.home) if p.endswith(".tmp")], [])

    def user_templates(self):  # the `coteam templates` lines without the starters shipped in the repo
        return "".join(line + "\n" for line in self.coteam("templates").stdout.splitlines() if line.split()[0] not in SHIPPED)

    def test_templates(self):
        self.coteam("settings", "--context", "Ctx", "--cap-usd", "2", "--repo", str(self.repo))
        self.coteam("hire", "ann", "--role", "writes", "--model", "sonnet", "--groups", "dev")
        self.coteam("hire", "Bob Lee", "--role", "reviews", "--cli", "codex", "--permanent")
        self.coteam("template-save", "kit", "--members", "ann")
        self.assertEqual(self.user_templates().split(), ["kit", "1", "members"])
        self.coteam("template-save", "kit", "--members", "")  # explicitly none: settings only
        self.assertEqual(self.user_templates().split(), ["kit", "0", "members"])
        self.coteam("template-save", "kit", "--members", "ann,Ann,bob-lee")  # duplicates collapse
        self.assertEqual(self.user_templates().split(), ["kit", "2", "members"])
        self.coteam("template-save", "kit")  # re-save overwrites: now both
        self.assertEqual(self.user_templates().split(), ["kit", "2", "members"])
        saved = json.loads((self.root / "templates" / "kit.json").read_text())
        self.assertNotIn("repo", saved["settings"])
        self.coteam("settings", "--folder", "  Work ")
        self.assertIn("folder: Work", self.coteam("settings").stdout)  # trimmed
        self.coteam("template-save", "kit2")
        self.assertNotIn("folder", json.loads((self.root / "templates" / "kit2.json").read_text())["settings"])
        for bad in ("x" * 41, "a\nb"):
            self.coteam("settings", "--folder", bad, ok=False)
        self.coteam("settings", "--folder", "")
        self.assertIn("folder: -", self.coteam("settings").stdout)
        self.coteam("template-rm", "kit2")
        self.assertEqual(saved["settings"]["cap_usd"], 2.0)
        for bad in ("../x", "a/b", "", ".."):
            self.coteam("template-save", bad, ok=False)
            self.coteam("new-team", "t1", "--template", bad, ok=False)
        self.coteam("template-save", "x", "--members", "lead", ok=False)
        self.coteam("new-team", "t1", "--template", "nope", ok=False)
        self.coteam("new-team", "t1", "--template", "kit", "--cap-usd", "5")
        out = self.coteam("--team", "t1", "settings").stdout
        self.assertIn("context: Ctx", out)
        self.assertIn("cap_usd: 5.0", out)  # explicit setting overrides the template
        self.assertIn("repo: -", out)
        ls = self.coteam("--team", "t1", "ls").stdout
        for n in ("ann", "Bob Lee", "lead"):
            self.assertIn(n, ls)
        roster = json.loads((self.root / "teams" / "t1" / "roster.json").read_text())
        self.assertEqual((roster["ann"]["model"], roster["ann"]["groups"], roster["bob-lee"]["cli"], roster["bob-lee"]["permanent"]),
                         ("sonnet", ["dev"], "codex", True))
        self.coteam("template-rm", "kit")
        self.coteam("template-rm", "kit", ok=False)
        self.assertEqual(self.user_templates(), "")

    def test_template_member_on_cli_that_is_off(self):
        tpl = self.root / "templates"
        tpl.mkdir(exist_ok=True)
        (tpl / "mix.json").write_text(json.dumps({"settings": {}, "members": [
            {"name": "Rev", "role": "reviews", "cli": "codex", "model": "gpt-5", "effort": "high", "groups": ["g"], "permanent": True, "icon": "🦉"},
            {"name": "dev", "role": "codes", "cli": "claude", "model": "opus"}]}))
        conf = self.root / "config.json"
        conf.write_text(json.dumps({"codex": {"on": False}, "claude": {"model": "haiku"}}))
        out = self.coteam("new-team", "t1", "--template", "mix").stdout
        self.assertIn("Rev: codex is off, hired on claude", out)
        r = json.loads((self.root / "teams" / "t1" / "roster.json").read_text())
        rev = r["rev"]  # moved with the app's claude defaults; the rest stays
        self.assertEqual((rev["cli"], rev["model"], rev["effort"], rev["groups"], rev["permanent"], rev["icon"]),
                         ("claude", "haiku", None, ["g"], True, "🦉"))
        self.assertEqual((r["dev"]["cli"], r["dev"]["model"]), ("claude", "opus"))
        self.assertEqual((self.root / "teams" / "t1" / "roles" / "rev.md").read_text().strip(), "reviews")
        self.background_api()
        code, res = self.post("/api/teams", {"name": "t2", "template": "mix"})
        self.assertEqual((code, res["moved"]), (200, [{"name": "Rev", "from": "codex", "to": "claude"}]))
        self.assertEqual(self.post("/api/teams", {"name": "t3"})[1]["moved"], [])
        # claude off too: refused as before, no team made
        conf.write_text(json.dumps({"codex": {"on": False}, "claude": {"on": False}}))
        self.assertIn("codex is turned off", self.coteam("new-team", "t4", "--template", "mix", ok=False).stderr)
        self.assertFalse((self.root / "teams" / "t4").exists())
        # codex on but its binary gone: moved like an off one
        conf.write_text(json.dumps({"codex": {"on": True}}))
        out = self.coteam("new-team", "t8", "--template", "mix", COTEAM_CODEX=str(self.root / "no-codex")).stdout
        self.assertIn("Rev: codex is off, hired on claude", out)
        # claude on but its binary gone: no move, refused; a plain claude hire too; the lead alone still goes
        conf.write_text(json.dumps({"codex": {"on": False}, "claude": {"on": True}}))
        gone = str(self.root / "no-claude")
        self.assertIn("codex is turned off", self.coteam("new-team", "t5", "--template", "mix", ok=False, COTEAM_CLAUDE=gone).stderr)
        self.assertFalse((self.root / "teams" / "t5").exists())
        self.assertIn("claude CLI not found", self.coteam("--team", "t1", "hire", "ann", "--role", "x", ok=False, COTEAM_CLAUDE=gone).stderr)
        self.coteam("new-team", "t6", COTEAM_CLAUDE=gone)
        # a bad default in config.json (hand-edited) fails the moved member before the team exists
        conf.write_text(json.dumps({"codex": {"on": False}, "claude": {"effort": "zzz"}}))
        self.assertIn("effort", self.coteam("new-team", "t7", "--template", "mix", ok=False).stderr)
        self.assertFalse((self.root / "teams" / "t7").exists())

    def test_templates_api_without_main_team(self):
        (self.home / "roster.json").unlink()
        self.assertEqual(self.user_templates(), "")
        with socket.socket() as s:
            s.bind(("127.0.0.1", 0))
            port = s.getsockname()[1]
        server = subprocess.Popen([sys.executable, str(COTEAM), "ui", "--port", str(port)], env=self.env, stdout=subprocess.PIPE, text=True)
        self.addCleanup(server.stdout.close)
        self.addCleanup(server.wait)
        self.addCleanup(server.terminate)
        server.stdout.readline()  # its first line: listening (a slow runner takes longer than wait_for gives)
        def get():
            try:
                with urllib.request.urlopen(f"http://127.0.0.1:{port}/api/templates", timeout=5) as r:
                    return [t for t in json.loads(r.read()) if t["name"] not in SHIPPED]
            except urllib.error.HTTPError as e:
                self.fail(f"HTTP {e.code}")
            except urllib.error.URLError:
                return None
        self.wait_for(lambda: get() == [], "server")

    def test_templates_api(self):
        self.coteam("hire", "ann", "--role", "writes")
        with socket.socket() as s:
            s.bind(("127.0.0.1", 0))
            port = s.getsockname()[1]
        server = subprocess.Popen([sys.executable, str(COTEAM), "ui", "--port", str(port)], env=self.env, stdout=subprocess.PIPE, text=True)
        try:
            server.stdout.readline()  # its first line: listening (a slow runner takes longer than wait_for gives)
            def call(url, body=None):
                got = call_raw(url, body)
                return [t for t in got if t["name"] not in SHIPPED] if url == "/api/templates" and isinstance(got, list) else got

            def call_raw(url, body=None):
                url, body = as_main(url, body)
                req = urllib.request.Request(f"http://127.0.0.1:{port}{url}", json.dumps(body).encode() if body is not None else None,
                                             {"Content-Type": "application/json"})
                try:
                    with urllib.request.urlopen(req, timeout=10) as r:
                        return json.loads(r.read())
                except urllib.error.HTTPError as e:
                    return e.code
                except urllib.error.URLError:
                    return None  # not listening yet
            self.wait_for(lambda: call("/api/templates") == [], "server")
            self.assertIn({"name": "feature-team", "members": 4}, call_raw("/api/templates"))
            self.assertEqual(call("/api/template-save", {"name": "../x"}), 400)
            self.assertEqual(call("/api/template-save", {"name": "kit", "members": "ann"}), 400)
            call("/api/template-save", {"name": "empty", "members": []})
            self.assertEqual(call("/api/templates"), [{"name": "empty", "members": 0}])
            call("/api/template-delete", {"name": "empty"})
            call("/api/template-save", {"name": "kit"})
            self.assertEqual(call("/api/templates"), [{"name": "kit", "members": 1}])
            self.assertEqual(call("/api/template?name=kit")["members"][0]["name"], "ann")
            self.assertEqual(call("/api/template?name=..%2Fx"), 400)
            self.assertEqual(call("/api/template?name=nope"), 400)
            call("/api/teams", {"name": "t2", "template": "kit", "members": []})  # members override: none
            self.assertEqual(sorted(json.loads((self.root / "teams" / "t2" / "roster.json").read_text())), ["lead"])
            ann = {"name": "ann", "role": "x"}
            ok = {"name": "q", "role": "r"}
            for bad in ([{**ok, "cli": "bad"}], [{**ok, "effort": "zzz"}], [{**ok, "model": 5}], [{**ok, "groups": "g"}],
                        [{**ok, "groups": ["A/b"]}], [ok, {"name": "w", "role": "r", "cli": "bad"}]):
                self.assertEqual(call("/api/teams", {"name": "u1", "members": bad}), 400)
            self.assertFalse((self.root / "teams" / "u1").exists())
            for bad in ("x", [1], [{"name": "a"}], [{"name": "", "role": "x"}], [ann, {**ann, "name": "Ann"}], [{**ann, "name": "lead"}]):
                self.assertEqual(call("/api/teams", {"name": "t4", "members": bad}), 400)
            self.assertFalse((self.root / "teams" / "t4").exists())  # nothing was created
            call("/api/teams", {"name": "t3", "template": "kit"})
            self.assertIn("ann", json.loads((self.root / "teams" / "t3" / "roster.json").read_text()))
            call("/api/template-delete", {"name": "kit"})
            self.assertEqual(call("/api/templates"), [])
        finally:
            server.terminate()
            server.wait()
            server.stdout.close()

    def test_template_put(self):
        (self.root / "config.json").write_text(json.dumps({"codex": {"on": False}}))  # off here: still fine in a template
        self.background_api()
        tdir = self.root / "templates"
        rev = {"name": " Rev ", "role": "reviews", "cli": "codex", "model": "gpt-5", "effort": "high", "groups": ["g"], "permanent": True, "icon": "🦉"}
        body = {"name": "kit", "settings": {"context": "Ctx", "cap_usd": 3, "mcp": "a, b", "sandbox": "on"},
                "members": [rev, {"name": "dev", "role": "codes"}]}
        self.assertEqual(self.post("/api/template-put", body), (200, {"ok": True, "name": "kit"}))
        got = self.get_json("/api/template?name=kit")
        self.assertEqual(got["settings"], {"context": "Ctx", "cap_usd": 3.0, "mcp": "a\nb", "sandbox": "true"})
        self.assertEqual(got["members"], [{**rev, "name": "Rev"}, {"name": "dev", "role": "codes", "cli": "claude", "model": None,
                                                                   "effort": None, "groups": [], "permanent": False}])
        before = sorted(os.listdir(tdir))
        kit = (tdir / "kit.json").read_text()
        ok = {"name": "q", "role": "r"}
        for bad in ({"members": [{**ok, "cli": "bad"}]}, {"members": [{**ok, "effort": "zzz"}]}, {"members": [{**ok, "model": 5}]},
                    {"members": [{**ok, "groups": "g"}]}, {"members": [{"name": "q"}]}, {"members": [ok, {**ok, "name": "Q"}]},
                    {"members": [{**ok, "name": "lead"}]}, {"members": "x"}, {"settings": {"cap_usd": "lots"}},
                    {"settings": {"repo": "/tmp"}}, {"settings": {"nope": "1"}}, {"settings": {"mcp": False}}, {"settings": []},
                    {"name": "../x"}, {"name": "kit2", "old_name": "missing"}):
            code, res = self.post("/api/template-put", {"name": "kit", "settings": {}, "members": [], **bad})
            self.assertEqual(code, 400, bad)
        self.assertEqual((sorted(os.listdir(tdir)), (tdir / "kit.json").read_text()), (before, kit))  # nothing written
        # rename: the file moves; an existing name is refused
        self.assertEqual(self.post("/api/template-put", {**body, "name": "Kit 2", "old_name": "kit"})[1]["name"], "kit-2")
        self.assertFalse((tdir / "kit.json").exists())
        self.assertEqual(self.get_json("/api/template?name=kit-2")["members"][0]["name"], "Rev")
        self.assertEqual(self.post("/api/template-put", {**body, "name": "feature-team", "old_name": "kit-2"})[0], 400)
        self.assertTrue((tdir / "kit-2.json").exists())
        # without old_name a save only creates: an existing id, or a long name to_id cuts onto one, is refused
        code, res = self.post("/api/template-put", {**body, "name": "Kit 2", "members": []})
        self.assertEqual((code, res.get("error")), (400, "a template named kit-2 already exists"))
        long = "x" * 30 + "-y"  # cut to 30 x's, the trailing hyphen trimmed
        self.assertEqual(self.post("/api/template-put", {**body, "name": "x" * 30})[0], 200)
        self.assertEqual(self.post("/api/template-put", {**body, "name": long})[0], 400)
        self.assertEqual(len(self.get_json(f"/api/template?name={'x' * 30}")["members"]), 2)
        self.assertEqual(self.get_json("/api/template?name=kit-2")["members"][0]["name"], "Rev")
        self.assertEqual(self.post("/api/template-put", {**body, "name": "kit-2", "old_name": "kit-2", "members": []})[0], 200)  # an update
        # a hand-written repo/base is kept as given, checked as new_team checks it; name stays refused
        branch = subprocess.run(["git", "-C", str(self.repo), "branch", "--show-current"], capture_output=True, text=True, check=True).stdout.strip()
        rb = {"repo": str(self.repo) + "/", "base": branch}
        self.assertEqual(self.post("/api/template-put", {**body, "name": "rb", "settings": rb, "members": []})[0], 200)
        self.assertEqual(self.get_json("/api/template?name=rb")["settings"], rb)
        self.assertEqual(self.post("/api/template-put", {**body, "name": "base-only", "settings": {"base": branch}, "members": []})[0], 200)
        self.assertEqual(self.get_json("/api/template?name=base-only")["settings"], {"base": branch})  # checked by new-team --repo
        self.coteam("new-team", "from base", "--template", "base-only", "--repo", str(self.repo))
        (self.root / "templates" / "dangling.json").symlink_to(self.tmp / "nowhere.json")
        self.assertEqual(self.post("/api/template-put", {**body, "name": "dangling", "members": []})[0], 400)
        self.assertTrue((self.root / "templates" / "dangling.json").is_symlink())
        for bad in ({**rb, "base": "no-such-branch"}, {**rb, "repo": str(self.tmp)}, {"name": "x"}):
            self.assertEqual(self.post("/api/template-put", {**body, "name": "rb", "old_name": "rb", "settings": bad})[0], 400, bad)
        self.assertEqual(self.get_json("/api/template?name=rb")["settings"], rb)
        self.coteam("new-team", "from rb", "--template", "rb")
        self.assertEqual(json.loads((self.root / "teams" / "from-rb" / "team.json").read_text())["repo"], str(self.repo.resolve()))
        self.assertEqual(self.get_json("/api/template?name=kit-2")["members"], [])

    def test_template_put_takes_a_cli_hire_refuses(self):
        self.env["COTEAM_CODEX"] = str(self.root / "no-codex")  # turned on but not installed
        conf = self.root / "config.json"
        conf.write_text(json.dumps({"codex": {"on": True}}))
        self.background_api()
        mem = [{"name": "rev", "role": "reviews", "cli": "codex"}]
        for on, err in ((True, "codex CLI not found"), (False, "codex is turned off")):
            conf.write_text(json.dumps({"codex": {"on": on}}))
            self.assertEqual(self.post("/api/template-put", {"name": f"t-{on}", "settings": {}, "members": mem})[0], 200)
            self.assertIn(err, self.coteam("--team", "main", "hire", "rev", "--role", "x", "--cli", "codex", ok=False).stderr)

    def test_template_writes_and_reads_are_safe(self):
        self.background_api()
        tdir = self.root / "templates"
        put = lambda name, **kw: self.post("/api/template-put", {"name": name, "settings": {}, "members": [], **kw})  # noqa: E731
        self.assertEqual(put("a")[0], 200)
        self.assertEqual(put("b", members=[{"name": "x", "role": "r"}])[0], 200)
        # every template write waits for the one lock, so a rename's check, write and unlink happen at once
        with open(tdir / ".lock", "a") as f:
            fcntl.flock(f, fcntl.LOCK_EX)
            res = []
            t = threading.Thread(target=lambda: res.append(put("c", old_name="a")))
            t.start()
            saver = subprocess.Popen([sys.executable, str(COTEAM), "template-save", "d"], env=self.env, stdout=subprocess.DEVNULL)
            time.sleep(0.3)
            self.assertEqual((res, saver.poll(), [(tdir / n).exists() for n in ("a.json", "c.json", "d.json")]), ([], None, [True, False, False]))
        t.join(10)
        self.assertEqual((res[0][0], saver.wait(10)), (200, 0))
        self.assertEqual(put("c", old_name="b")[0], 400)  # the second rename onto c loses; b stays
        self.assertEqual((self.get_json("/api/template?name=c")["members"], len(self.get_json("/api/template?name=b")["members"])), ([], 1))
        # effort "default" stays (the CLI's own beats the app's default when a team is made from it)
        (self.root / "config.json").write_text(json.dumps({"claude": {"effort": "high"}}))
        self.assertEqual(put("e", members=[{"name": "x", "role": "r", "model": "default", "effort": "default"}])[0], 200)
        self.assertEqual({k: self.get_json("/api/template?name=e")["members"][0][k] for k in ("model", "effort")}, {"model": "default", "effort": "default"})
        self.coteam("new-team", "te", "--template", "e")
        x = json.loads((self.root / "teams" / "te" / "roster.json").read_text())["x"]
        self.assertEqual((x.get("model"), x.get("effort")), (None, None))
        # non-finite numbers are refused, in templates and team settings alike
        for v in ("nan", "inf", "-inf"):
            self.assertEqual(put("f", settings={"cap_usd": v})[0], 400)
            self.assertIn("must be a number", self.coteam("--team", "main", "settings", f"--cap-usd={v}", ok=False).stderr)
        # a symlinked or fifo template is not followed or waited on, and the list leaves it out
        secret = self.tmp / "secret.json"
        secret.write_text(json.dumps({"settings": {"context": "secret"}, "members": []}))
        (tdir / "link.json").symlink_to(secret)
        os.mkfifo(tdir / "fifo.json")
        for n in ("link", "fifo"):
            with self.assertRaises(urllib.error.HTTPError):
                self.get_json(f"/api/template?name={n}")
        names = [t["name"] for t in self.get_json("/api/templates")]
        self.assertIn("c", names)
        self.assertFalse({"link", "fifo"} & set(names))

    def test_bad_shipped_record_seeds_nothing(self):
        tdir = self.root / "templates"
        tdir.mkdir(exist_ok=True)
        for bad in ("{not json", json.dumps({"a": 1})):
            (tdir / ".shipped").write_text(bad)
            self.assertNotIn("feature-team", self.coteam("templates").stdout)  # bad: taken as all shipped, deleted ones stay gone
        (tdir / ".shipped").unlink()
        os.mkfifo(tdir / ".shipped")  # not waited on
        self.assertNotIn("feature-team", self.coteam("templates").stdout)
        (tdir / ".shipped").unlink()
        self.assertIn("feature-team", self.coteam("templates").stdout)  # missing: nothing shipped yet

    def test_starter_templates(self):
        starters = {"bugfix-sprint": 2, "dependency-upkeep": 2, "feature-team": 4, "research-spike": 3, "review-and-audit": 4}
        out = self.coteam("templates").stdout
        for n, k in starters.items():
            self.assertIn(f"{n} ", out)
            self.assertRegex(out, rf"{n}\s+{k} members\n")
        # every shipped file passes the checks new_team applies, so a bad starter fails CI
        for f in sorted((ROOT / "templates").glob("*.json")):
            d = json.loads(f.read_text())
            self.assertEqual(set(d), {"settings", "members"}, f.name)
            self.assertFalse({"repo", "base"} & set(d["settings"]), f.name)
            self.coteam("new-team", "chk " + f.stem, "--template", f.stem)
            self.assertEqual(len(json.loads((self.root / "teams" / ("chk-" + f.stem) / "roster.json").read_text())), len(d["members"]) + 1)
        self.coteam("new-team", "ft", "--template", "feature-team")
        roster = json.loads((self.root / "teams" / "ft" / "roster.json").read_text())
        self.assertEqual(sorted(roster), ["advisor", "docs", "lead", "qa", "reviewer"])
        self.assertEqual((roster["reviewer"]["cli"], roster["advisor"]["model"], roster["qa"]["permanent"]), ("codex", "opus", True))
        self.assertEqual((roster["reviewer"]["model"], roster["reviewer"]["effort"]), ("gpt-6.1-sol", "medium"))
        self.assertIn("Fire the members who aren't permanent", self.coteam("--team", "ft", "settings").stdout)
        self.assertIn("cap_usd: 20.0", self.coteam("new-team", "bs", "--template", "bugfix-sprint") and self.coteam("--team", "bs", "settings").stdout)
        # a copied starter is a plain template: deleted, it stays gone; a new starter arrives once; one of the user's is kept
        self.coteam("template-rm", "feature-team")
        self.assertNotIn("feature-team", self.coteam("templates").stdout)
        app = self.tmp / "app"  # a coteam with one more starter
        shutil.copytree(ROOT, app, ignore=shutil.ignore_patterns(".git", "tests"))
        (app / "templates" / "new-one.json").write_text(json.dumps({"settings": {}, "members": []}))
        (app / "templates" / "mine.json").write_text(json.dumps({"settings": {}, "members": []}))
        self.coteam("--team", "ft", "template-save", "mine", "--members", "qa")
        run = lambda: subprocess.run([sys.executable, str(app / "coteam"), "templates"], env=self.env, capture_output=True, text=True, check=True).stdout  # noqa: E731
        out = run()
        self.assertRegex(out, r"new-one\s+0 members\n")
        self.assertRegex(out, r"mine\s+1 members\n")  # not overwritten
        self.assertNotIn("feature-team", out)
        self.coteam("template-rm", "new-one")
        self.assertNotIn("new-one", run())
        self.assertEqual(json.loads((self.root / "templates" / ".shipped").read_text()), [*sorted(starters), "mine", "new-one"])

    def test_team_settings(self):
        git = lambda *a: subprocess.run(["git", "-C", str(self.repo), *a], capture_output=True, text=True, check=True).stdout.strip()  # noqa: E731
        git("checkout", "-q", "-b", "dev")
        git("commit", "-q", "--allow-empty", "-m", "on dev")
        dev = git("rev-parse", "HEAD")
        git("checkout", "-q", "-")  # back to the default branch, so the worktree must come from --base
        self.coteam("new-team", "ops", "--repo", str(self.tmp / "nope"), ok=False)  # bad repo: no team is made
        self.coteam("new-team", "ops", "--base", "dev", ok=False)  # a base needs a repo
        self.assertEqual(self.coteam("teams").stdout.split(), ["main"])
        self.coteam("new-team", "ops", "--context", "Prices are in cents.", "--lead-instructions", "Keep 2 members max.",
                    "--repo", str(self.repo), "--base", "dev", "--cap-usd", "0.4")
        ops = self.root / "teams" / "ops"
        self.assertEqual((ops / "shared.md").read_text(), "Prices are in cents.\n")
        out = self.coteam("--team", "ops", "settings").stdout
        self.assertIn("lead_instructions: Keep 2 members max.", out)
        self.assertIn("cap_usd: 0.4", out)

        # default repo and base: a member hired without --repo gets a worktree from dev; the lead stays in the folder
        self.coteam("--team", "ops", "settings", "--base", "nope", ok=False)  # --base alone is checked against the stored repo
        self.coteam("--team", "ops", "settings", "--base", "dev")
        self.coteam("--team", "ops", "hire", "ann", "--role", "x")
        self.assertEqual(subprocess.run(["git", "-C", str(ops / "worktrees" / "ann"), "rev-parse", "HEAD"],
                                        capture_output=True, text=True).stdout.strip(), dev)
        self.assertFalse((ops / "worktrees" / "lead").exists())

        # context reaches everyone, lead instructions and team repo reach the lead
        self.coteam("--team", "ops", "say", "lead", "one")
        self.wait_for(lambda: len(self.calls_list()) == 1, "lead's turn")
        system = self.calls_list()[0]["argv"][self.calls_list()[0]["argv"].index("--append-system-prompt") + 1]
        for text in ("Prices are in cents.", "Keep 2 members max.", f"Team repo: {self.repo.resolve()}, base dev"):
            self.assertIn(text, system)

        # spend cap: each fake turn costs $0.25, so after two turns ($0.50 >= $0.40) new turns wait
        self.coteam("--team", "ops", "say", "lead", "two")
        self.wait_for(lambda: len(self.calls_list()) == 2, "second turn")
        self.wait_for(lambda: "0.50" in self.coteam("--team", "ops", "usage").stdout, "spend recorded")
        self.coteam("--team", "ops", "say", "ann", "three")
        self.wait_for(lambda: "spend cap reached ($0.50 of $0.40)" in (ops / "logs" / "ann.jsonl").read_text(), "cap note")
        self.assertEqual(len(self.calls_list()), 2)
        self.assertEqual((ops / "queue" / "ann.jsonl").read_text().count("three"), 1)  # still waiting
        self.assertNotIn("spend cap", (ops / "logs" / "lead.jsonl").read_text())  # nothing was waiting for lead
        self.coteam("--team", "ops", "settings", "--cap-usd", "")  # clearing the cap releases the message
        self.wait_for(lambda: len(self.calls_list()) == 3, "ann's turn after the cap is lifted")
        self.coteam("--team", "ops", "settings", "--cap-usd", "-1", ok=False)

        # autocompact: default 400k; the team's value reaches the next Claude turn; out of range is refused
        self.assertIn("--autocompact=400k", self.calls_list()[0]["argv"])
        for bad in ("49999", "1000001", "lots", "-5"):
            self.coteam("--team", "ops", "settings", "--autocompact", bad, ok=False)
        self.coteam("--team", "ops", "settings", "--autocompact", "120000")
        self.assertIn("autocompact: 120000", self.coteam("--team", "ops", "settings").stdout)
        self.coteam("--team", "ops", "say", "lead", "four")
        self.wait_for(lambda: len(self.calls_list()) == 4, "turn after autocompact change")
        self.assertIn("--autocompact=120k", self.calls_list()[3]["argv"])
        self.coteam("--team", "ops", "settings", "--autocompact", "")  # cleared: back to the default
        self.coteam("--team", "ops", "say", "lead", "five")
        self.wait_for(lambda: len(self.calls_list()) == 5, "turn after clearing")
        self.assertIn("--autocompact=400k", self.calls_list()[4]["argv"])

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
        self.assertEqual([to for to, _ in self.results("qa")], ["you", "lead", "you"])  # the last: its turn on the lead's reply
        # the lead's turn on qa's reply is its report to the human; what it tells qa's own question goes back to qa
        self.assertEqual([to for to, _ in self.results("lead")], ["you", "qa"])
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
        (self.tmp / "claude" / ".claude.json").write_text(json.dumps({"mcpServers": {"mattermost": {}, "zeplin": {}, " pad": {}},
                                                                      "claudeAiMcpEverConnected": ["claude.ai Docs"]}))
        self.coteam("settings", "--mcp", "didww-errtrack, mattermost\ndidww-errtrack")
        self.assertIn("mcp: didww-errtrack, mattermost", self.coteam("settings").stdout)
        self.assertEqual(last("two"), {"allowedMcpServers": [{"serverName": "didww-errtrack"}, {"serverName": "mattermost"}],
                                       "deniedMcpServers": [{"serverName": "zeplin"}, {"serverName": "claude.ai Docs"}],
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
        self.assertEqual(self.post("/api/settings", {"mcp": "zeplin"})[0], 200)
        self.assertEqual(self.get_json("/api/settings?team=main")["mcp"], "zeplin")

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
            "projects": {str(self.home.resolve()): {"mcpServers": {"zeplin": {"headers": {"Authorization": "sekret2"}}}},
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
        self.assertEqual(json.loads(raw), [{"name": "zeplin", "source": "local"}, {"name": "errtrack", "source": "local"},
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

    def test_favorite_team_setting(self):
        self.background_api()
        stars = lambda: {t["id"]: t["favorite"] for t in self.get_json("/api/overview")["teams"]}
        star = lambda v: self.post("/api/settings", {"team": "main", "favorite": v})[0]
        self.assertEqual(stars(), {"main": False})
        self.assertEqual((star(True), stars()), (200, {"main": True}))
        for bad in ("maybe", 2, [True], [], {}, None, 0):
            self.assertEqual(star(bad), 400, bad)
        self.assertEqual(stars(), {"main": True})
        self.assertEqual((star("off"), stars()["main"], star("on"), stars()["main"]), (200, False, 200, True))
        # a star or a folder starts no queued turn of an idle member; any other change still does
        queue, n = self.home / "queue" / "lead.jsonl", len(self.calls_list())
        queue.write_text(json.dumps({"from": "you", "kind": "msg", "text": "parked"}) + "\n")
        self.assertEqual(star(True), 200)
        self.assertEqual(self.post("/api/settings", {"team": "main", "folder": "Work"})[0], 200)
        time.sleep(1)
        self.assertIn("parked", queue.read_text())
        self.assertEqual(len(self.calls_list()), n)
        self.assertEqual(self.post("/api/settings", {"team": "main", "cap_usd": "100", "folder": ""})[0], 200)
        self.wait_for(lambda: len(self.calls_list()) == n + 1, "the queued turn")
        self.wait_idle("lead")
        # a template, and a team made from it, don't start starred
        self.assertEqual(self.post("/api/template-save", {"team": "main", "name": "kit"})[0], 200)
        self.assertNotIn("favorite", json.loads((self.root / "templates" / "kit.json").read_text())["settings"])
        self.assertEqual(self.post("/api/teams", {"name": "copy", "template": "kit"})[0], 200)
        self.assertEqual(stars(), {"main": True, "copy": False})
        # nor does the page's template editor keep one, and one already in a file is not taken
        self.assertEqual(self.post("/api/template-put", {"name": "put", "settings": {"favorite": "on", "folder": "Work"}})[0], 200)
        self.assertEqual(json.loads((self.root / "templates" / "put.json").read_text())["settings"], {"folder": "Work"})
        (self.root / "templates" / "old.json").write_text(json.dumps({"settings": {"favorite": "true"}, "members": []}))
        self.assertEqual(self.post("/api/teams", {"name": "dup", "template": "old"})[0], 200)
        self.assertEqual(stars(), {"main": True, "copy": False, "dup": False})
        (self.root / "teams" / "copy" / "roster.json").write_text("[")  # unreadable: still has the key
        self.assertEqual(stars(), {"main": True, "copy": False, "dup": False})
        self.coteam("archive", "main")  # an archived team keeps its star
        self.assertEqual(stars()["main"], True)
        self.coteam("restore", "main")
        self.assertEqual((star(False), stars()["main"]), (200, False))
        self.assertNotIn("favorite", json.loads((self.home / "team.json").read_text()))
        # nor can a malformed value switch the sandbox off
        sand = lambda v: self.post("/api/settings", {"team": "main", "sandbox": v})[0]
        self.assertEqual(sand(True), 200)
        for bad in ([], {}, None, 0):
            self.assertEqual(sand(bad), 400, bad)
        self.assertEqual(json.loads((self.home / "team.json").read_text())["sandbox"], "true")
        self.assertEqual(sand(False), 200)
        self.assertNotIn("sandbox", json.loads((self.home / "team.json").read_text()))

    def test_sandbox_setting(self):
        def last(name, text):  # one turn for the member, then its recorded call
            n = len(self.calls_list())
            self.coteam("--team", "main", "say", name, text)
            self.wait_for(lambda: len(self.calls_list()) == n + 1, f"{name}'s turn")
            return self.calls_list()[-1]
        self.coteam("hire", "ann", "--role", "x", "--repo", str(self.repo))
        self.coteam("hire", "bob", "--role", "x", "--repo", str(self.repo), "--cli", "codex")
        self.assertIn("sandbox: -", self.coteam("settings").stdout)
        # off (absent or false): Claude's argv has no sandbox flag at all
        off = last("ann", "one")
        self.assertNotIn("--settings", off["argv"])
        self.coteam("settings", "--sandbox", "off")
        self.assertEqual(last("ann", "two")["argv"][:-2], off["argv"][:-2])  # all but the session flag and id
        for bad in ("maybe", "2"):
            self.coteam("settings", "--sandbox", bad, ok=False)
        # on: Claude gets its own sandbox as --settings JSON; `coteam *` is always excluded
        self.coteam("settings", "--sandbox", "on", "--allow-domains", "example.com, *.github.com\nexample.com", "--unsandboxed", "docker *")
        out = self.coteam("settings").stdout
        self.assertIn("sandbox: true", out)
        self.assertIn("allow_domains: example.com, *.github.com", out)  # deduplicated, one per line in the file
        a = last("ann", "three")
        box = json.loads(a["argv"][a["argv"].index("--settings") + 1])["sandbox"]
        self.assertEqual((box["enabled"], box["allowUnsandboxedCommands"], box["failIfUnavailable"]), (True, False, True))
        cfg_a = json.loads(a["argv"][a["argv"].index("--settings") + 1])
        # only the coteam commands that must write the roster or start a receiver; settings stays sandboxed
        self.assertEqual(box["excludedCommands"][:2], ["docker *", "coteam say *"])
        self.assertIn("coteam hire *", box["excludedCommands"])
        self.assertIn("coteam groups *", box["excludedCommands"])
        self.assertFalse([c for c in box["excludedCommands"] if c.startswith(("coteam *", "coteam settings"))])
        # no localhost (the coteam server's API), and unlisted hosts refused outright
        self.assertEqual(box["network"], {"allowedDomains": ["example.com", "*.github.com"], "allowLocalBinding": False, "strictAllowlist": True})
        home, gitdir = self.home.resolve(), Path(self.repo, ".git").resolve()
        locked = [str(home / "team.json"), str(home / "roster.json"), str(home / "roster.json.tmp"), str(home / "worktrees" / "*" / ".git"),
                  str(home / "worktrees" / "*" / ".claude"), str(gitdir / "hooks"), str(gitdir / "config"),
                  str(gitdir / "worktrees" / "*" / "commondir")]
        # main is a team like any other: its folder is teams/main, so the root (teams/, templates, the shutdown marker) is outside it
        self.assertEqual(a["argv"][a["argv"].index("--add-dir") + 1], str(home))
        for p in locked:  # in the sandbox and for the file tools, which the sandbox doesn't cover
            self.assertIn(p, box["filesystem"]["denyWrite"])
            self.assertIn(f"Edit(/{p})", cfg_a["permissions"]["deny"])
        # a glob locks the name only: a locked folder's contents too, and the worktrees stay put (their own contents writable)
        self.assertIn(str(home / "worktrees" / "*" / ".claude" / "**"), box["filesystem"]["denyWrite"])
        self.assertNotIn(str(home / "worktrees" / "*"), box["filesystem"]["denyWrite"])  # it would lock the member's own worktree
        self.assertNotIn(f"Edit(/{home / 'worktrees' / '*'}/**)", cfg_a["permissions"]["deny"])
        self.assertIn("WebFetch", cfg_a["permissions"]["deny"])  # it would skip the domain list
        self.assertTrue(cfg_a["permissions"]["blockWritesOutsideWorkingDirectories"])
        self.assertIn("You run in a sandbox", a["argv"][a["argv"].index("--append-system-prompt") + 1])
        self.assertIn("Run coteam commands plain, as their own command: no `cd x &&`", a["argv"][a["argv"].index("--append-system-prompt") + 1])
        # members can't change a sandboxed team's settings; locally listed hosts are refused (they reach the coteam server)
        self.assertIn("can't change", self.coteam("settings", "--sandbox", "off", ok=False, COTEAM_MEMBER="ann").stderr)
        for d in ("localhost", "127.0.0.1", "*", "*.localhost", "localhost:7777", "[::1]:7777", "*.localhost:7777", "::1",
                  "0.0.0.0:80", "127.1", "2130706433", "::ffff:127.0.0.1", "LOCALHOST."):
            self.assertIn("coteam server", self.coteam("settings", "--allow-domains", f"example.com,{d}", ok=False).stderr)
        # hire takes no new repo: git there would run a member's hooks outside the sandbox
        other = self.tmp / "other"
        subprocess.run(["git", "init", "-q", str(other)], check=True)
        self.assertIn("--repo must be", self.coteam("hire", "eve", "--role", "x", "--repo", str(other), ok=False).stderr)
        self.coteam("hire", "eve", "--role", "x", "--repo", str(self.repo))
        self.assertIn("worktree kept", self.coteam("fire", "eve").stdout)  # no git in a sandboxed member's worktree
        self.assertTrue((self.home / "worktrees" / "eve").is_dir())
        # Codex: a permission profile with the same domains; the worktree's git dir is writable for commits, hooks and config are not
        (self.home / "worktrees" / "bob" / ".git").write_text(f"gitdir: {self.tmp}\n")  # roots come from the roster's repo, not this file
        b = last("bob", "four")
        cfg = [b["argv"][i + 1] for i, x in enumerate(b["argv"]) if x == "-c"]
        self.assertNotIn("--dangerously-bypass-approvals-and-sandbox", b["argv"])
        self.assertIn('default_permissions="coteam"', cfg)
        self.assertIn("features.network_proxy=true", cfg)
        fs = next(c for c in cfg if c.startswith("permissions.coteam.filesystem="))
        for w in (home, home / "worktrees" / "bob", gitdir / "worktrees" / "bob", gitdir / "objects", gitdir / "refs", gitdir / "logs"):
            self.assertIn(f'{json.dumps(str(w))}="write"', fs)
        for r in (home / "worktrees", home / "team.json", home / "worktrees" / "bob" / ".git", home / "worktrees" / "bob" / ".codex",
                  gitdir / "worktrees" / "bob" / "commondir"):  # a narrower read wins over a write root
            self.assertIn(f'{json.dumps(str(r))}="read"', fs)
        self.assertNotIn("hooks", fs)
        self.assertNotIn("*", fs)  # codex takes globs for deny only
        net = next(c for c in cfg if c.startswith("permissions.coteam.network="))
        self.assertIn('"example.com"="allow", "*.github.com"="allow"', net)
        self.assertIn('"allow_local_binding"=false', net)
        self.assertIn("You run in a sandbox", b["prompt"])
        # templates carry the settings (as text), so a new team starts sandboxed too
        self.coteam("template-save", "boxed")
        self.coteam("new-team", "Boxed", "--template", "boxed")
        out = self.coteam("--team", "boxed", "settings").stdout
        self.assertIn("sandbox: true", out)
        self.assertIn("unsandboxed: docker *", out)
        # turning it off again returns to the plain argv
        self.coteam("--team", "main", "settings", "--sandbox", "")
        self.assertNotIn("--settings", last("ann", "five")["argv"])

    def test_sandbox_locks_the_root(self):
        # Codex's :workspace makes /tmp and $TMPDIR writable, so with the root there the shared files and other teams need locks
        self.assertTrue(str(self.root.resolve()).startswith(str(Path(tempfile.gettempdir()).resolve())))
        self.coteam("new-team", "Web")
        self.coteam("--team", "main", "settings", "--sandbox", "on")
        self.coteam("--team", "main", "template-save", "boxed")
        (self.root / "teams" / ".run-web").mkdir(exist_ok=True)  # another team's pid files
        self.coteam("--team", "main", "hire", "ann", "--role", "x")
        self.coteam("--team", "main", "hire", "bob", "--role", "x", "--cli", "codex")
        for name in ("ann", "bob"):
            self.coteam("--team", "main", "say", name, "hi")
        self.wait_for(lambda: len(self.calls_list()) == 2, "two turns")
        a, b = sorted(self.calls_list(), key=lambda c: c["argv"][0].endswith("fake_codex.py"))
        r, home = self.root.resolve(), self.home.resolve()
        locked = [r / "teams" / "web", r / "teams" / ".run-web", r / "teams" / ".run-main", r / "templates", r / "shutdown", r / "limits.json", r / "config.json", r / "config.json.tmp", r / "config.json.lock",
                  ROOT.resolve() / "plugins", r / "plugins", r / "plugins.json", r / "plugins.json.tmp", r / "plugins.json.lock", r / "feeds"]
        cfg = json.loads(a["argv"][a["argv"].index("--settings") + 1])
        deny, edit = cfg["sandbox"]["filesystem"]["denyWrite"], cfg["permissions"]["deny"]
        fs = next(b["argv"][i + 1] for i, x in enumerate(b["argv"]) if x == "-c" and b["argv"][i + 1].startswith("permissions.coteam.filesystem="))
        for p in locked:
            self.assertIn(str(p), deny)
            self.assertIn(f"Edit(/{p}/**)", edit)
            self.assertIn(f'{json.dumps(str(p))}="read"', fs)
        for p in (home, r / "teams", r):  # the own folder stays writable, and so do the folders above it
            self.assertNotIn(str(p), deny)
            self.assertNotIn(f"Edit(/{p}/**)", edit)
            self.assertNotIn(f'{json.dumps(str(p))}="read"', fs)
        self.assertIn(f'{json.dumps(str(home))}="write"', fs)

    def test_local_host(self):
        m = load_coteam("coteam_mod")
        for d in ("example.com", "example.com:443", "*.npmjs.org", "1.2.3.4:80", "[2001:db8::1]:443", "x.localhost.example.com"):
            self.assertFalse(m.local_host(d), d)
        for d in ("[::]:80", "*.0.0.1", "*.1:7777", "*.0.1."):
            self.assertTrue(m.local_host(d), d)

    def test_sandbox_symlinks(self):
        # coteam writes into the team folder unsandboxed, so a link a sandboxed member planted there must never be followed
        self.coteam("settings", "--sandbox", "on")
        team = (self.home / "team.json").read_bytes()
        role = '{"name":"main","sandbox":null}'
        (self.home / "roles" / "eve.md").symlink_to(self.home / "team.json")
        self.assertIn("not a plain file", self.coteam("hire", "eve", "--role", role, ok=False).stderr)
        (self.home / "roles" / "eve.md").unlink()
        os.link(self.home / "team.json", self.home / "status" / "eve.md")  # a hard link is refused too
        self.assertIn("hard link", self.coteam("hire", "eve", "--role", role, ok=False).stderr)
        self.assertEqual((self.home / "team.json").read_bytes(), team)
        self.assertNotIn("eve", json.loads((self.home / "roster.json").read_text()))
        (self.home / "status" / "eve.md").unlink()
        # a symlinked folder: no write lands in its target
        evil = self.tmp / "evil"
        evil.mkdir()
        (self.home / "queue").rename(self.home / "queue.real")
        (self.home / "queue").symlink_to(evil)
        self.assertIn("not a plain folder", self.coteam("say", "lead", "hi", ok=False).stderr)
        self.assertEqual(list(evil.iterdir()), [])
        (self.home / "queue").unlink()
        (self.home / "queue.real").rename(self.home / "queue")
        # git would check a new worktree out through a planted symlink
        self.coteam("settings", "--repo", str(self.repo))
        (self.home / "worktrees" / "eve").symlink_to(evil)
        self.assertIn("is a symlink", self.coteam("hire", "eve", "--role", "x", "--repo", str(self.repo), ok=False).stderr)
        self.assertEqual(list(evil.iterdir()), [])
        (self.home / "worktrees" / "eve").unlink()
        # planted while git checks out (a post-checkout hook stands in for the member): the rename refuses it
        hook = self.repo / ".git" / "hooks" / "post-checkout"
        subprocess.run(["git", "-C", str(self.repo), "config", "core.hooksPath", str(hook.parent)], check=True)  # over a global one
        for plant in (f"ln -s '{evil}' '{self.home}/worktrees/eve'", f"mkdir -p '{self.home}/worktrees/eve/x'"):
            hook.write_text(f"#!/bin/sh\n{plant}\n"); hook.chmod(0o755)
            self.assertIn("appeared during the checkout", self.coteam("hire", "eve", "--role", "x", "--repo", str(self.repo), ok=False).stderr)
            self.assertEqual(list(evil.iterdir()), [])
            self.assertNotIn("eve", json.loads((self.home / "roster.json").read_text()))
            p = self.home / "worktrees" / "eve"
            p.unlink() if p.is_symlink() else shutil.rmtree(p)
            stage = next((self.root / "teams").glob(".stage-*"))
            subprocess.run(["git", "-C", str(self.repo), "worktree", "remove", str(stage / "eve")], check=True)
            stage.rmdir()
        hook.unlink()
        subprocess.run(["git", "-C", str(self.repo), "config", "--unset", "core.hooksPath"], check=True)
        # a worktree swapped for a symlink would move the next turn's writable folder: the turn doesn't start
        self.coteam("hire", "ann", "--role", "x", "--repo", str(self.repo))
        wt = self.home / "worktrees" / "ann"
        self.assertTrue((wt / ".git").is_file())  # checked out in teams/.stage-*, then moved in
        self.assertEqual(list((self.root / "teams").glob(".stage-*")), [])
        wt.rename(self.tmp / "ann-real")
        wt.symlink_to(evil)
        self.coteam("say", "ann", "hi")
        self.wait_for(lambda: any(e["kind"] == "error" and "not a plain folder" in e["text"] for e in self.log("ann")), "ann's refused turn")
        self.assertEqual(self.calls_list(), [])

    def test_no_teams(self):
        # nothing is created until you create a team
        self.assertEqual(self.coteam("teams").stdout, "")
        self.assertIn("coteam new-team", self.coteam("ls", ok=False).stderr)
        self.assertFalse((self.home / "roster.json").exists())
        self.coteam("new-team", "Alpha")
        self.assertEqual(self.coteam("teams").stdout.split(), ["alpha", "Alpha"])
        self.assertIn("lead", self.coteam("--team", "alpha", "ls").stdout)

    def test_pins(self):
        with socket.socket() as s:
            s.bind(("127.0.0.1", 0))
            port = s.getsockname()[1]
        server = subprocess.Popen([sys.executable, str(COTEAM), "ui", "--port", str(port)], env=self.env, stdout=subprocess.PIPE, text=True)
        self.addCleanup(server.kill)
        server.stdout.readline()

        def call(url, body=None):
            url, body = as_main(url, body)
            req = urllib.request.Request(f"http://127.0.0.1:{port}{url}", headers={"Content-Type": "application/json"},
                                         data=None if body is None else json.dumps(body).encode())
            try:
                with urllib.request.urlopen(req) as r:
                    return r.status, json.loads(r.read())
            except urllib.error.HTTPError as e:
                return e.code, json.loads(e.read())

        pin = lambda key, on=True, name="lead": call("/api/pin", {"name": name, "key": key, "who": "you", "ts": "t", "text": "a\n  b " + "x" * 300, "on": on})  # noqa: E731
        self.assertEqual(call("/api/pins/lead"), (200, []))
        # a log time without a zone must not break the overview; any other error is a 500 answer, not a dropped connection
        with (self.home / "logs" / "lead.jsonl").open("a") as f:
            f.write(json.dumps({"ts": "2026-01-01T10:00:00", "kind": "msg", "from": "lead", "text": "x"}) + "\n")
        self.assertEqual(call("/api/overview")[0], 200)
        r = self.home / "roster.json"
        good = r.read_text()
        r.write_text("[]")  # unexpected shape: some handler error that is not an Err
        self.assertEqual(call("/api/members")[0], 500)
        r.write_text(good)
        self.assertEqual(pin("k1")[0], 200)
        pin("k1")  # pinning twice keeps one
        got = call("/api/pins/lead")[1]
        self.assertEqual([p["key"] for p in got], ["k1"])
        self.assertEqual(got[0]["text"][:5], "a b x")
        self.assertEqual(len(got[0]["text"]), 200)
        self.assertTrue((self.home / "pins" / "lead.json").exists())
        self.assertEqual(pin("k1", False)[1]["note"], [])  # unpin a message that is not in the log: fine
        self.assertEqual(call("/api/pins/lead")[1], [])
        self.assertEqual(pin("k", name="../x")[0], 400)
        self.assertEqual(pin("k", name="nobody")[0], 400)
        self.assertEqual(pin("")[0], 400)
        self.assertEqual(pin("k" * 201)[0], 400)
        for i in range(50):
            self.assertEqual(pin(f"m{i}")[0], 200)
        self.assertEqual(pin("one-more")[0], 400)
        self.assertEqual(pin("m0", False)[0], 200)
        self.assertEqual(pin("one-more")[0], 200)

    def test_failed_turn_tells_the_member_who_sent_it(self):
        self.coteam("hire", "rita", "--role", "x", "--repo", str(self.repo))
        errs = lambda: [e["text"] for e in self.log("rita") if e["kind"] == "error"]  # noqa: E731
        replies = lambda: [e["text"] for e in self.log("lead") if e["from"] == "rita" and e["kind"] == "reply"]  # noqa: E731
        self.coteam("say", "rita", "FAIL", COTEAM_MEMBER="lead")  # the CLI reports an error
        self.wait_for(replies, "the failure reply")
        self.assertIn("turn failed", replies()[0])
        self.wait_idle("rita")  # or its drainer, with the working CLI, takes the next messages
        # the lead's own turn on that reply too: when it ends, its drainer kicks any member with queued messages, with the lead's
        # working CLI, so a message sent while it runs could be answered by the working CLI instead of failing to start
        self.wait_idle("lead")
        # the CLI can't even start: the drainer survives, logs it, tells the sender, and goes on to the next message
        gone = str(self.tmp / "no-such-cli")
        self.coteam("say", "rita", "one", COTEAM_MEMBER="lead", COTEAM_CLAUDE=gone)
        self.coteam("say", "rita", "two", COTEAM_MEMBER="lead", COTEAM_CLAUDE=gone)
        self.wait_for(lambda: len(replies()) == 3, "both start failures")
        self.assertTrue(all("FileNotFoundError" in r for r in replies()[1:]), replies())
        self.assertEqual(sum("FileNotFoundError" in e for e in errs()), 2)
        self.coteam("say", "rita", "FAIL")  # the human's message: logged, nobody is pinged
        self.wait_for(lambda: len(errs()) == 4, "the human's failure")
        time.sleep(0.5)
        self.assertEqual(len(replies()), 3)

    def test_a_crash_mid_turn_stops_that_cli_before_the_next_message(self):
        self.coteam("hire", "rita", "--role", "x", "--repo", str(self.repo))
        replies = lambda: [e["text"] for e in self.log("lead") if e["from"] == "rita" and e["kind"] == "reply"]  # noqa: E731
        self.coteam("say", "rita", "BADLINE", COTEAM_MEMBER="lead")
        self.wait_for(lambda: any("AttributeError" in r for r in replies()), "the crash reply")
        old = int(Path(str(self.calls) + ".pid").read_text())
        self.wait_for(lambda: not self.alive(old), "the old CLI to be gone")
        self.assertFalse((self.root / "teams" / ".run-main" / "rita.pid").exists())
        self.assertTrue(any("AttributeError" in e["text"] for e in self.log("rita") if e["kind"] == "error"))
        self.coteam("say", "rita", "ping", COTEAM_MEMBER="lead")
        self.wait_for(lambda: "echo: [from lead]\nping" in replies(), "the next message's turn")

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
        self.assertEqual((slugs("claude")[0], slugs("codex")), ("opus", []))  # no codex cache yet
        (self.tmp / "codex").mkdir()
        (self.tmp / "codex" / "models_cache.json").write_text(json.dumps({"models": [
            {"slug": "gpt-b", "visibility": "list", "priority": 2}, {"slug": "gpt-hidden", "visibility": "hide", "priority": 1},
            {"slug": "gpt-a", "visibility": "list", "priority": 1}]}))
        self.assertEqual(slugs("codex"), ["gpt-a", "gpt-b"])
        self.assertIn("xhigh", json.loads(call("/api/efforts")[1])["claude"])
        hdr = {"Content-Type": "application/json"}
        self.assertEqual(call("/api/hire", {"name": "lou", "role": "x", "effort": "low"}, **hdr)[0], 200)
        self.assertEqual(call("/api/hire", {"name": "max", "role": "x", "effort": "nope"}, **hdr)[0], 400)
        self.assertEqual({m["name"]: m["effort"] for m in json.loads(call("/api/members")[1])}["lou"], "low")
        call("/api/fire", {"name": "lou"}, **hdr)
        call("/api/hire", {"name": "pam", "role": "x", "permanent": True}, **hdr)
        self.assertEqual({m["name"]: m["permanent"] for m in json.loads(call("/api/members")[1])}, {"lead": False, "lou": False, "pam": True})
        self.assertEqual(call("/api/fire", {"name": "pam"}, **hdr)[0], 400)  # the page shows the error
        self.coteam("permanent", "pam", "off")
        self.assertEqual(call("/api/fire", {"name": "pam"}, **hdr)[0], 200)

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
        self.assertEqual((o["today"]["turns"], o["today"]["from_you"], len(o["week"])), (1, 1, 7))
        self.assertEqual(o["teams"][0]["week_usd"], sum(d["cost_usd"] for d in o["week"]))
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
        self.assertEqual(call("/api/teams", {"name": "web", "context": "Web ctx", "cap_tokens": "5000"}, **js)[0], 200)
        self.assertEqual(json.loads(call("/api/settings?team=web")[1])["context"], "Web ctx")
        self.assertEqual(call("/api/settings", {"team": "web", "context": "New ctx", "cap_tokens": ""}, **js)[0], 200)
        got = json.loads(call("/api/settings?team=web")[1])
        self.assertEqual((got["context"], got["cap_tokens"]), ("New ctx", None))
        self.assertEqual(call("/api/settings", {"team": "web", "cap_usd": "lots"}, **js)[0], 400)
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

    def test_page_markdown(self):
        # md() from index.html run under node with a tiny fake DOM: tags are serialised, text is escaped
        import shutil
        if not shutil.which("node"):
            self.skipTest("node not installed")
        src = page_text()
        start = src.index("// @name of a team member")
        end = src.index("// The composer's tool row")  # md() and, after it, quoteParts()
        js = """
const document = { createElement: tag => ({ tag, kids: [], className: "", style: {}, setAttribute() {}, append(...k) { this.kids.push(...k); } }) };
const ser = n => typeof n === "string" ? n.replace(/</g, "&lt;") : "<" + n.tag + ">" + n.kids.map(ser).join("") + "</" + n.tag + ">";
function h(tag, props, ...kids) { const e = document.createElement(tag); e.append(...kids.flat(Infinity).filter(k => k != null && k !== false && k !== "")); return e; }
const el = (tag, cls, text) => Object.assign(h(tag, null, text), { className: cls || "" });
const brief = s => s, up = "/t/uploads/lead/20261210-120000-0a1b2c-";
const members = ["qa", "lead", "web-dev"].map(name => ({ name, display: name })), select = () => {}, whoOf = s => s === "lead" ? "Assistant" : s;
let replyTo, chip; const drawShut = () => {}, $ = () => ({ replaceChildren(k) { chip = k; }, focus() {}, classList: { contains: () => false } }), first = s => s.split("\\n")[0];
const topic = "", topicOf = id => id === "d" ? { id, name: "Design" } : undefined, plugEmit = () => {}, plugLeave = () => {}, composerCheck = () => {};
""" + src[src.index("const UPLOAD"):src.index("function attached(")] + src[start:end] + src[src.index("function setReply"):src.index("function quoted")] + """
const t = s => md(s).map(ser).join("");
console.log(JSON.stringify([
  t("a **b** `c`"), t("| a | b |\\n|---|:-:|\\n| `x|y` | **z** |\\nend"), t("# H\\n- one\\n  - two\\n1. n"),
  t("```\\n| a |\\n**no** <i>\\n```"), t("<img src=x onerror=1> **open\\n| not | table"),
  t("@qa, @lead; @nobody a@qa.com @qaz `@qa` **@web-dev** x@lead"),
  ["Working: x", "done", "blocked: y", "idle", "waiting: z", "", "doneness"].map(stateOf),
  ["> [lead]\\n> one\\n> two\\n\\nok", "> npm test\\n> jest", "> [!NOTE]\\n> careful", "> [lead]\\n> > [qa]\\n> > old\\n> \\n> new\\n\\nx", "> [Assistant]\\n> hi\\n\\nok"]
    .map(s => quoteParts(s).map((q, i) => i ? q : [ser(q), q.title || ""])),
  ["> [qa]\\n> old\\n\\nnew", "> hand\\n\\ntyped", "> [qa]\\n> only a quote"].map(s => (setReply("lead", s), replyTo.text)),
  ["> [you]\\n> look\\n> \\n> Attached files:\\n> - /t/upl…\\n\\nok", "> [you]\\n> \\n> \\n> Attached files:\\n> - " + up + "a\\n\\nok",
   "> [you]\\n> look\\n> Attached files:\\n> - " + up + "a\\n> - " + up + "b\\n> then this\\n\\nok",
   "> [you]\\n> look\\n> Attached files:\\n> - " + up + "a\\n> -…\\n\\nok",
   "> [you]\\n> mine\\n> Attached files:\\n> - /etc/hosts\\n> keep\\n\\nok"].map(s => quoteParts(s)[0]).map(q => [ser(q), q.title]),
  [undefined, "d"].map(id => (setReply("lead", "hi", id), [replyTo.topic || "", ser(chip)]))]));
"""
        out = json.loads(subprocess.run(["node", "-e", js], capture_output=True, text=True, check=True).stdout)
        self.assertEqual(out[0], "a <b>b</b> <code>c</code>")
        self.assertEqual(out[1], "<div><table><thead><tr><th>a</th><th>b</th></tr></thead><tbody><tr><td><code>x|y</code></td><td><b>z</b></td></tr></tbody></table></div>end")
        self.assertEqual(out[2], "<div><b>H</b></div><ul><li>one<ul><li>two</li></ul></li></ul><ol><li>n</li></ol>")
        self.assertEqual(out[3], "<div><pre><code>| a |\n**no** &lt;i></code></pre><button>Copy</button></div>")
        self.assertEqual(out[4], "&lt;img src=x onerror=1> **open\n| not | table")
        self.assertEqual(out[5], "<button>@qa</button>, <button>@lead</button>; @nobody a@qa.com @qaz <code>@qa</code> <b><button>@web-dev</button></b> x@lead")
        self.assertEqual(out[6], ["working", "done", "blocked", "idle", "", "", ""])
        # a Reply's quote is drawn as one line, the full text on hover; one typed or pasted by hand keeps its lines
        self.assertEqual(out[7], [[["<div>lead: one two</div>", "one\ntwo"], "ok"], [["<div>npm test\njest</div>", ""], ""],
                                  [["<div>[!NOTE]\ncareful</div>", ""], ""],  # not a name Reply writes
                                  [["<div>lead: new</div>", "> [qa]\n> old\n\nnew"], "x"],  # a reply to a reply: its own words
                                  [["<div>Assistant: hi</div>", "hi"], "ok"]])  # the assistant's lead, as its chat names it
        self.assertEqual(out[8], ["new", "> hand\n\ntyped", "> [qa]\n> only a quote"])  # Reply leaves the older quote behind
        # your quote: only the upload list's lines go (the last may be cut short), never what follows or a list typed by hand
        self.assertEqual(out[9], [["<div>you: look</div>", "look\n"], ["<div>you: (files)</div>", "\n\n(files)"],
                                  ["<div>you: look then this</div>", "look\nthen this"], ["<div>you: look</div>", "look"],
                                  ["<div>you: mine Attached files: - /etc/hosts keep</div>", "mine\nAttached files:\n- /etc/hosts\nkeep"]])
        self.assertEqual(out[10], [["", "<span>Replying to lead: hi</span>"], ["d", "<span>Replying to lead in Design: hi</span>"]])

    def test_page_choices(self):
        # an agent's ```choice blocks (chat.js) under node with a tiny fake DOM: parsing, answering with a click, closing once you wrote
        import shutil
        if not shutil.which("node"):
            self.skipTest("node not installed")
        src, app = page_text(), (ROOT / "app.js").read_text()
        cut = lambda a, b: src[src.index(a):src.index(b)]
        js = """
const document = { createElement: tag => ({ tag, kids: [], className: "", attrs: {}, on: new Set(),
  get classList() { return { toggle: (c, v) => v ? this.on.add(c) : this.on.delete(c), remove: c => this.on.delete(c) }; },
  setAttribute(k, v) { this.attrs[k] = v; }, append(...k) { this.kids.push(...k); }, after(n) { this.next = n; } }) };
""" + app[app.index("function h("):app.index("// Image viewer")] + """
const text = n => typeof n === "string" ? n : n.kids.map(text).join("");
const members = [{ name: "lead", display: "lead" }], guard = fn => fn;
let team = "t", current = "lead", pinned = false, sent = [], fail = false, log = [], queuedMine = [], ot = {};
const fields = [{}], teamOf = () => ot, $ = () => ({ children: log, querySelectorAll: () => fields }), toBottom = () => {}, loadLog = () => {}, loadMembers = () => {};
const sendTo = async (...a) => { if (fail) throw new Error("no"); sent.push(a); };
const topicOf = id => members[0].topics?.find(x => x.id === id);
""" + cut("// @name of a team member", "// The composer's tool row") + cut("function replyRef", "// md(text)") + cut("// Which options your", "// Consecutive tool entries") + """
const one = "```choice\\n\\nWhich limit?\\n- 60 a minute (recommended)\\n- 120 a minute\\n```";
const two = "Two things.\\n```choice\\nShip?\\n- Yes\\n- Yes, with logs\\n```\\nand\\n```choice\\nTag?\\n- Yes\\n- No\\n```";
const bad = ["Two?\\n- a (recommended)\\n- b (recommended)", "- a\\n- b", "Only one?\\n- a", "Prose?\\n- a\\n- b\\nmore", "", "Empty?\\n- \\n- b"].map(b => "```choice\\n" + b + "\\n```")
  .concat("```choice\\nOpen?\\n- a\\n- b");  // the fence never closes
const parse = (t, on = true) => { const asks = [], out = md(t, false, on ? asks : null); return { asks, out }; };
const seen = a => a.map(x => [x.q, x.options.map(o => [o.text, o.rec])]);
console.log(JSON.stringify([seen(parse(one).asks), seen(parse(two).asks), parse(one).asks[0].buttons.map(text),
  [...bad.map(b => parse(b)), parse(one, false)].map(r => [r.asks.length, r.out.map(n => n.className)])]));
const entry = (t, name = "lead") => { const box = {}, asks = parse(t).asks; wireChoices(box, asks, name, t, "lead", "t"); return box; };
const state = box => box._choices.map(a => a.buttons.map(b => `${b.disabled ? "off" : "on"}${b.on.has("chosen") ? " chosen" : ""}`));
(async () => {
  const a = entry(one), seq = [];
  await a._choices[0].buttons[1].onclick(); await a._choices[0].buttons[0].onclick();  // the second click sends nothing
  seq.push(sent.map(x => x.slice(0, 3)), state(a), !!a._send);
  sent = [];
  const b = entry(two), [q1, q2] = b._choices;
  seq.push(b._send.hidden, q2.node.next === b._send);
  await q1.buttons[0].onclick(); await q2.buttons[1].onclick(); await q1.buttons[1].onclick();  // a pick can be changed
  seq.push(sent.length, b._send.hidden, q1.buttons.map(x => x.attrs["aria-pressed"]));
  fail = true; await b._send.onclick().catch(() => {}); seq.push(state(b), b._send.hidden);  // a failed send opens them again
  fail = false; await b._send.onclick(); seq.push(sent[0][2].split("\\n\\n").pop(), state(b), b._send.hidden);
  console.log(JSON.stringify(seq));
  // your next message in the log closes the choices before it, not after it
  const old = entry(two), typed = entry(one), late = entry(one);
  log = [old, { _mine: "Ship?: Yes\\nTag?: No" }, typed, {}, { _mine: "Which limit? 120 a minute, or not?" }, late];
  settleChoices();
  console.log(JSON.stringify([state(old), state(typed), state(late)]));
  const pick = (own, one) => pickedIn({ q: "Q", options: ["Yes", "No"].map(text => ({ text })) }, own, one);
  console.log(JSON.stringify([pick("No", true), pick("Yes and No both have trade-offs. Can you clarify?", true), pick("yes", true),
    pick("Q: No\\nR: Yes", false), pick("No", false)]));
  // a queued answer that quotes a message closes it (a reload before the log has it), and only that one; a read-only chat disables all
  const w = entry(one), other = entry(two);
  const mine = (text, topic = "") => ({ text, topic });
  queuedMine = [mine("hello"), mine(w._quote + "120 a minute")]; log = [w, other]; settleChoices();
  const read = [fields[0].disabled]; ot = { archived: true }; settleChoices(); read.push(fields[0].disabled);
  console.log(JSON.stringify([state(w), state(other), read]));
  // an answer in another topic closes nothing; a click answers into the question's topic; a closed topic's buttons are off
  ot = {}; queuedMine = []; sent = [];
  members[0].topics = [{ id: "aaaaaaaa" }, { id: "bbbbbbbb", closed: "2026-01-01T00:00:00+00:00" }];
  const asked = entry(one), elsewhere = entry(one), shut = entry(one);
  asked._e = { topic: "aaaaaaaa" }; elsewhere._e = {}; shut._e = { topic: "bbbbbbbb" };
  log = [asked, elsewhere, { _mine: "no", _e: { topic: "bbbbbbbb" } }]; fields.splice(0, 1, ...[asked, shut].map(box => ({ closest: () => box })));
  settleChoices();
  const open = [state(asked), state(elsewhere), fields.map(f => f.disabled)];
  await asked._choices[0].buttons[1].onclick();
  // the same question in two topics: an answer still queued closes only its own topic's
  const two_ = ["aaaaaaaa", "cccccccc"].map(topic => Object.assign(entry(one), { _e: { topic } }));
  members[0].topics.push({ id: "cccccccc" }); queuedMine = [mine(two_[0]._quote + "120 a minute", "cccccccc")]; log = two_; fields.splice(0); settleChoices();
  console.log(JSON.stringify([open, sent[0].slice(3), two_.map(state)]));
})();
"""
        out = [json.loads(l) for l in subprocess.run(["node", "-e", js], capture_output=True, text=True, check=True).stdout.splitlines()]
        parsed, answered, settled, picked, queued, topics = out
        self.assertEqual(topics, [[[["on", "on"]], [["on", "on"]], [False, True]], [[], "aaaaaaaa", True, "choice"], [[["on", "on"]], [["off", "off chosen"]]]])  # a choice answer is fixed: it stays in its topic
        self.assertEqual(parsed[0], [["Which limit?", [["60 a minute", True], ["120 a minute", False]]]])
        self.assertEqual(parsed[1], [["Ship?", [["Yes", False], ["Yes, with logs", False]]], ["Tag?", [["Yes", False], ["No", False]]]])
        self.assertEqual(parsed[2], ["60 a minuterecommended", "120 a minute"])
        self.assertEqual(parsed[3], [[0, ["codebox"]]] * 8)  # malformed, or not asked for (a draft, a note): an ordinary code block
        quote = "> [lead]\n> ```choice\n> \n> Which limit?\n> - 60 a minute (recommended)\n> - 120 a minute\n> ```\n\n120 a minute"
        off = ["off", "off chosen"]
        self.assertEqual(answered, [
            [["t", "lead", quote]], [off], False,  # one block: the click sends
            True, True,  # several: Send is hidden, under the last block
            0, False, ["false", "true"],
            [["on", "on"], ["on", "on"]], False,
            "Ship?: Yes, with logs\nTag?: No", [off, off], True])
        self.assertEqual(settled, [[["off chosen", "off"], off], [["off", "off"]], [["on", "on"]]])  # other words close, nothing marked
        self.assertEqual(picked, [["No"], [], [], ["No"], []])
        self.assertEqual(queued, [[off], [["on", "on"], ["on", "on"]], [False, True]])

    def test_page_search(self):
        # search in a chat (chat.js) under node: the snippet, hits that are too old to pick, and the jump to a hit's entry
        import shutil
        if not shutil.which("node"):
            self.skipTest("node not installed")
        src, app = page_text(), (ROOT / "app.js").read_text()
        cut = lambda a, b: src[src.index(a):src.index(b)]
        swift = (ROOT / "app" / "main.swift").read_text()
        self.assertIn('evaluateJavaScript("window.coteamFind?.()")', swift)  # the Mac app's ⌘F
        self.assertNotRegex(swift, "NSSearchField|findNext")  # and no whole-page find of its own
        js = """
const document = { createElement: tag => ({ tag, kids: [], attrs: {}, set textContent(v) { this.kids = [v]; }, append(...k) { this.kids.push(...k); }, setAttribute(k, v) { this.attrs[k] = v; }, scrollIntoView() {} }),
  addEventListener() {}, querySelector: () => null };
""" + app[app.index("function h("):app.index("// Image viewer")] + """
const els = {}, $ = id => els[id] ||= { kids: [], attrs: {}, value: "", get children() { return this.kids; }, replaceChildren(...k) { this.kids = k; }, querySelector: () => true, focus() {}, select() {}, setAttribute(k, v) { this.attrs[k] = v; }, removeAttribute(k) { delete this.attrs[k]; } };
const text = n => typeof n === "string" ? n : n.kids.map(text).join("");
const nameOf = id => id, stamp = ts => ts, pinWhen = ts => ts, guard = fn => fn, drawPins = () => {}, closePins = () => {}, MAC = true;
const timers = [], setTimeout = f => timers.push(f), clearTimeout = () => timers.length = 0;
let team = "t", current = "lead", view = "team", tab = "chat", pinsOpen = false, pinGone = "", oldest = 0, lastTop = 0, answer, asked = [];
let older, jumped = []; const pin = () => {};
const api = url => (asked.push(url), new Promise(r => answer = r));
""" + cut("const pinKey", "function drawPins") + cut("async function entryOf", "// Reply:") + """
const long = "a".repeat(50) + "\\n\\nThe Rate  limit is 60 (a+b)." + "z".repeat(300);
const s = snippet(long, "rate limit"), plain = snippet("Straße", "strasse");
console.log(JSON.stringify([[s[0], s[1], s[2].slice(0, 12), s[2].length], snippet("see (A+B) here", "(a+b)"), plain, snippet("short x1 y", "x1")]));
const hit = text => ({ ts: "T", from: "lead", kind: "msg", text });
const rows = () => $("searchhits").kids.map(li => [li.kids.map(text), li.kids[1].kids.filter(k => k.tag === "mark").map(text), li.attrs["aria-selected"]]);
const type = v => { $("searchq").value = v; $("searchq").oninput(); };
const enter = () => $("searchq").onkeydown({ key: "Enter", preventDefault() {} });
const wait = () => new Promise(r => setImmediate(r));
const box = e => ({ _e: e, _key: pinKey(e), offsetTop: 0, classList: { add: () => jumped.push(e.text), remove() {} } });
(async () => {
  const seq = [];
  let p = runSearch("x y&"); answer({ hits: [hit("an x y& one"), hit("x Y& two")], more: true }); await p;
  seq.push(asked.slice(), rows(), $("searchnote").textContent, $("searchq").attrs["aria-activedescendant"]);
  // the member, the team and the words each outdate an answer on its way
  for (const leave of [() => current = "rita", () => team = "u", () => closeSearch()]) {
    p = runSearch("two"); leave(); answer({ hits: [hit("two")], more: false }); await p;
    seq.push(rows().length);
    current = "lead"; team = "t";
  }
  p = runSearch("none"); answer({ hits: [], more: false }); await p; seq.push($("searchnote").textContent);
  // typing on drops the old words' hits at once: neither shown nor picked by Enter, and the new ones are asked for once, later
  p = runSearch("old"); answer({ hits: [hit("old")], more: false }); await p;
  $("log").kids = [box(hit("old"))]; asked.length = 0; type("older"); enter(); await wait();
  seq.push([rows().length, jumped.slice(), asked.length, timers.length]);
  // two messages with one pin key (same second, same sender, colliding hashes): the hit picks its own
  const aa = hit("Roadmap Aa"), bb = hit("Roadmap BB");
  $("log").kids = [box(aa), box(bb)];
  p = runSearch("road"); answer({ hits: [bb, aa], more: false }); await p; enter(); await wait();
  seq.push([pinKey(aa) === pinKey(bb), jumped.splice(0)]);
  // a hit far back loads older pages up to it, and closing the search stops the loading
  for (const close of [false, true]) {
    let loads = 0; oldest = 600;
    $("log").kids = [];
    older = async () => { oldest -= 200; if (++loads === 3) $("log").kids = [box(hit("far back"))]; if (close) hideSearch(); };
    p = runSearch("far"); answer({ hits: [hit("far back")], more: false }); await p; $("search").hidden = false; enter(); await wait(); await wait();
    seq.push([loads, jumped.splice(0), $("search").hidden, $("searchnote").textContent]);
  }
  // ⌘F and the Mac app's menu: the chat's search where a chat is shown, else nothing
  openSearch = () => seq.push("opened");
  seq.push(coteamFind(), (tab = "hire", coteamFind()), (tab = "chat", view = "dash", coteamFind()));
  console.log(JSON.stringify(seq));
})();
"""
        out = [json.loads(l) for l in subprocess.run(["node", "-e", js], capture_output=True, text=True, check=True).stdout.splitlines()]
        snips, seq = out
        self.assertEqual(snips[0], ["…" + "a" * 25 + " The ", "Rate limit", " is 60 (a+b)", 160])
        self.assertEqual(snips[1:], [["see ", "(A+B)", " here"], ["Straße", "", ""], ["short ", "x1", " y"]])
        self.assertEqual(seq[0], ["/api/search/lead?q=x%20y%26"])
        self.assertEqual(seq[1], [[["lead T", "an x y& one"], ["x y&"], "true"], [["lead T", "x Y& two"], ["x Y&"], "false"]])
        self.assertEqual(seq[2:9], ["The 2 newest matches; there are more.", "hit-0", 2, 2, 0, "No matches.", [0, [], 0, 1]])
        self.assertEqual(seq[9], [True, ["Roadmap BB"]])
        self.assertEqual(seq[10], [3, ["far back"], True, ""])  # loaded back, jumped, the search closed
        self.assertEqual(seq[11], [1, [], True, ""])  # closed meanwhile: one page, no jump
        self.assertEqual(seq[12:], ["opened", True, False, False])

    def test_page_ctx_band(self):
        # ctxBand() from index.html under node: colour band of context use against the limit that applies
        import shutil
        if not shutil.which("node"):
            self.skipTest("node not installed")
        src = page_text()
        start = src.index("const ctxBand")
        js = src[start:src.index("\n", start)] + """
const b = (tokens, limit, window) => ctxBand({ tokens, limit, window });
console.log(JSON.stringify([b(49, 100), b(50, 100), b(69, 100), b(70, 100), b(89, 100), b(90, 100), b(500, 100),
  b(390, 400, 1000), b(50, undefined, 100), b(5, undefined, undefined), b(5, null, null), ctxBand(null), b(0, 100)]));
"""
        out = json.loads(subprocess.run(["node", "-e", js], capture_output=True, text=True, check=True).stdout)
        self.assertEqual(out, ["done", "queue", "queue", "work", "work", "block", "block", "block", "queue", "", "", "", "done"])

    def test_page_turn_ticks_list(self):
        # the turn ticks of chat.js under node: a tick is a message of the human's; peers', coteam's and the member's
        # own incoming entries get none and don't take the answer, the first thing the member says after it; one tick is tabbable; an open popover gets the answer that arrives
        import shutil
        if not shutil.which("node"):
            self.skipTest("node not installed")
        src = page_text()
        start = src.index("const startsTurn")
        code = src[start:src.index("\n", start) + 1] + src[src.index("function turnsOf"):src.index('$("turnmap").onpointerleave')]
        js = """
const el = (tag, cls, text) => ({text});
const h = (tag, props) => ({...props, tabIndex: +props.tabindex, attr: {}, offsetTop: 0, offsetHeight: 10,
  setAttribute(k, v) { this.attr[k] = v; }, removeAttribute(k) { delete this.attr[k]; }});
const log = {children: [], offsetTop: 0, offsetWidth: 0, clientWidth: 0, scrollTop: 0, scrollHeight: 1000, clientHeight: 100, offsetParent: {}};
const map = {style: {}, children: [], offsetTop: 0, offsetWidth: 22, replaceChildren(...k) { this.children = k; }, contains: n => map.children.includes(n)};
const pop = {style: {}, replaceChildren(...k) { this.shown = k.map(x => x.text); }, offsetHeight: 20};
const $ = id => ({log, turnmap: map, turnpop: pop, logbox: {clientHeight: 500}})[id];
const document = {activeElement: null}, nameOf = n => n;
""" + code + """
const msg = (top, e, from, ask) => ({offsetTop: top, ...startsTurn(e, from) && {_turn: e}, ...ask && {_ask: {text: ask}}, ...e.from === "me" && {_said: e.text}});  // as draw() marks them
const into = (from, text, more) => ({kind: "msg", from, text, ...more});
log.children = [msg(0, into("me", "before any message"), ""), msg(10, into("you", "> old\\nnew q"), " you", "new q"),
  msg(20, into("coteam", "task stopped", {incoming: true}), ""), msg(30, into("qa", "peer, no mark"), " peer"),
  msg(40, into("me", "note to self", {incoming: true}), ""), msg(50, into("me", " first answer "), ""), msg(60, into("me", "more"), ""),
  msg(300, into("you", "unanswered", {incoming: true}), " you"), msg(600, into("you", "third"), " you")];
const auto = msg(0, into("you", "[schedule] morning check", {incoming: true}), " you", "[schedule] morning check");
const out = [turnsOf(log.children).map(t => [t.from, t.text, t.reply])];
const tabs = () => map.children.map(b => [b.tabIndex, b.attr["aria-current"] || ""].join());
drawTurns(); out.push(tabs());
log.scrollTop = 600; markTurn(); out.push(tabs());
showTurn(log.children.at(-1)); out.push(pop.shown);
log.children = [...log.children, msg(950, into("me", "done"), "")]; drawTurns(); out.push(pop.shown);
log.children = [auto, ...log.children]; drawTurns(); showTurn(auto); out.push([auto._tick["aria-label"], pop.shown]);
console.log(JSON.stringify(out));
"""
        out = json.loads(subprocess.run(["node", "-e", js], capture_output=True, text=True, check=True).stdout)
        self.assertEqual(out.pop(), ["automation: morning check", ["automation: morning check", "before any message"]])  # reads apart from a typed one
        self.assertEqual(out[0], [["you", "new q", "first answer"], ["you", "unanswered", ""], ["you", "third", ""]])
        self.assertEqual(out[1], ["0,true", "-1,", "-1,"])  # at the top
        self.assertEqual(out[2], ["-1,", "-1,", "0,true"])  # scrolled: one tick in view, the one Tab stop
        self.assertEqual(out[3:], [["third"], ["third", "done"]])

    def test_page_plan_limits_strip(self):
        # limLvl()/limitWins()/limItem() from app.js under node: one colour rule by unrounded % left, stale windows, no data, reset time
        # and usage known independently (no resets: not "reset"; used unknown: the reset still shows), the
        # markup of one window (a button) and its toggle: a click shows the exact times in a line under the strip, a second hides them;
        # the dashboard card is gone
        import shutil
        if not shutil.which("node"):
            self.skipTest("node not installed")
        src = page_text()
        self.assertNotIn("limitsPanel", src)
        self.assertIn('["pointerup", "pointercancel", "blur"]', src)  # a press released elsewhere must not freeze the strip
        self.assertIn('<div id="lims"', src)
        start = src.index("const limLvl")
        js = """let time = x => 'T'; let over = null;
const h = (tag, props, ...kids) => ({tag, props, kids: kids.flat(9).filter(k => k != null && k !== false && k !== "")});
const el = (tag, cls, text) => h(tag, cls ? {class: cls} : null, text);
const first = s => (s || "").split("\\n")[0], st = s => el("span", "st " + s), spin = () => false;
const calls = [], guard = fn => fn; let api = async (...a) => { calls.push(a); }; const loadOverview = async () => { calls.push("overview"); };
let dialog = null; const document = {activeElement: null, body: {}, querySelector: () => dialog}, plug = {bar: {parentNode: null, before(...k) { this.pre = k; }, after(...k) { this.post = k; }}}, lims = {children: [], append(n) { n.parentNode = this; }, get kids() { return [...plug.bar.pre, ...plug.bar.post]; }, querySelectorAll: () => [], querySelector: () => null}, $ = id => lims;
""" + src[start:src.index("// the bar covers the bottom", start)] + """
const now = Date.now() / 1000;
const out = [[19, 20, 39, 40, 100].map(limLvl), limitWins()];
over = {limits: {}}; out.push(limitWins());
over = {limits: {claude: {seven_day: {label: "week", used: 83, resets: now + 9e4, at: "a"},
                          seven_day_overage_included: {label: "seven day overage included", used: 40, resets: now - 60, at: "a"},
                          five_hour: {label: "5h", used: null, resets: now + 60}, a: {label: "a", used: 80.1, resets: now + 60},
                          b: {label: "b", used: 60.1, resets: now + 60}},
                 codex: {primary: {label: "5h", used: 65, resets: now + 60}, secondary: {label: "week", used: 120, resets: now + 60},
                         c: {label: "c", used: 50}}}};
out.push(limitWins().map(w => [w.tool, w.label, w.left, w.gone, w.soon, w.lvl]), limitWins().map(winTitle));
const flat = n => typeof n === "string" ? n : `<${n.tag}${n.props?.class ? "." + n.props.class.replace(" ", ".") : ""}>` + n.kids.map(flat).join("|");
const [wk, ov, h5] = limitWins().map(limItem);
out.push([flat(wk), wk.props.type, wk.props.title, wk.kids[3].props.datetime === new Date((now + 9e4) * 1000).toISOString()], flat(ov),
  flat(h5), flat(limItem(limitWins().at(-1))));
const note = () => lims.kids.length > 2 ? flat(lims.kids[2]) : null, btn = () => lims.kids[0].kids[1].kids[1];  // Claude week
drawLimits(); const tog = [note()];
btn().props.onclick(); tog.push(note(), btn().props["aria-expanded"]);
drawLimits(); tog.push(note());  // the next poll keeps it open
const kept = lims.kids[0]; drawLimits(); tog.push(lims.kids[0] === kept);  // a poll with the same data keeps the very buttons
limHeld = true; over.limits.claude.seven_day.used = 84; drawLimits(); tog.push(lims.kids[0] === kept);  // new data while a press is held: not drawn
limHeld = false; drawLimits(); tog.push(lims.kids[0] !== kept);  // released: the skipped update is drawn
btn().props.onclick(); tog.push(note(), btn().props["aria-expanded"]);
out.push(tog);
lims.querySelector = s => s === ".limrow" ? {scrollLeft: 120} : null; limSig = ""; drawLimits(); out.push(lims.kids[0].scrollLeft);  // a poll keeps the row's scroll
// two windows that both show as "overage": each opens its own details, keyed by the source window
over = {limits: {claude: {a: {label: "seven day overage", used: 10, resets: now + 60}, b: {label: "five hour overage", used: 90, resets: now + 60}}}};
drawLimits(); lims.kids[0].kids[1].kids[2].props.onclick();
out.push([note(), lims.kids[0].kids[1].kids.slice(1).map(b => [b.props["data-lim"], b.props["aria-expanded"]])]);
// the visible text is what decides a redraw: a date appearing after midnight (time() changes) redraws, the same text doesn't
const k0 = lims.kids[0]; drawLimits(); const same = lims.kids[0] === k0;
time = x => 'D T'; drawLimits(); out.push([same, lims.kids[0] !== k0]);
// a focused window keeps focus across a redraw without scrolling the page
const fb = {dataset: {lim: "claude a"}, focus(o) { out.push(o); }};
document.activeElement = fb; lims.querySelectorAll = () => [{dataset: {lim: "claude b"}, focus() { out.push("wrong"); }}, fb]; limSig = ""; drawLimits();
// the working count at the right end: shown without any limits, live readable teams only, redrawn when who works or their step changes;
// a button that opens the list of who is working, each a link to their chat
over = null; limOpen = null; limSig = ""; lims.querySelector = () => null; drawLimits(); const work = [lims.hidden];
const team = (name, members, more) => ({id: name.replace(" ", "-"), name, members: members.map(([n, state, display, step]) => ({name: n, state, display, step})), ...more});
over = {limits: {}, teams: [team("web team", [["lead", "idle"]])]};
const item = () => { const a = lims.kids[1]; return [a.tag, a.props.class, a.props["aria-expanded"], flat(a.kids[1]), lims.kids[0].kids.length]; };  // beside the row, not in it
const panel = () => lims.kids[2] ? [lims.kids[2].props.class, ...lims.kids[2].kids.map(a => typeof a === "string" ? a : [a.props.href, a.props["data-lim"], flat(a)])] : null;
drawLimits(); work.push(item(), panel());
lims.kids[1].props.onclick(); work.push(item(), panel());
over.teams = [team("coteam dev", [["qa", "working", "QA", "Bash: ls\\nmore"], ["dev", "queued"]]), team("web team", [["lead", "working"]]),
  team("old", [["x", "working"]], {archived: "t"}), team("bad", [["y", "working"]], {unreadable: true})];
drawLimits(); work.push(item(), panel());
const kw = lims.kids[1]; drawLimits(); work.push(lims.kids[1] === kw);
const a11y = () => [lims.kids[1].props["aria-controls"], ...["id", "role", "aria-label"].map(k => lims.kids[2].props[k])];
const named = a11y();
over.teams[0].members[0].step = "Edit: a.js"; drawLimits(); work.push(lims.kids[1] !== kw, flat(lims.kids[2].kids[0]).includes("Edit: a.js"));
const wb = {dataset: {lim: "working coteam-dev/qa"}, focus() { work.push("focused"); }};
document.activeElement = wb; lims.querySelectorAll = () => [wb]; over.teams[0].members[0].step = null; drawLimits(); document.activeElement = null;
// the focused link goes (its member stopped): focus lands on the count
lims.querySelectorAll = () => [{dataset: {lim: "working"}, focus() { work.push("on the count"); }}];
document.activeElement = {dataset: {lim: "working coteam-dev/gone"}}; limSig = ""; drawLimits(); document.activeElement = null;
lims.querySelectorAll = () => [wb];
lims.kids[2].kids[0].props.onclick(); work.push(panel() !== null);  // still there during the click, so the link is followed
await new Promise(r => setTimeout(r)); work.push(panel(), item()[2]);
// one thing open under the strip: a limit window closes the list, and the list closes the window's line
over.limits = {claude: {a: {label: "a", used: 10}}}; drawLimits(); lims.kids[1].props.onclick(); lims.kids[0].kids[1].kids[1].props.onclick();
work.push([lims.kids.length, lims.kids[2].props.class, item()[2]]);
lims.kids[1].props.onclick(); work.push([lims.kids.length, lims.kids[2].props.class, lims.kids[0].kids[1].kids[1].props["aria-expanded"]]);
lims.kids[1].props.onclick(); work.push(panel());
// like a popover: Escape closes either one and focuses its button (not from another field); so do a click or focus leaving the strip
const inStrip = {}, elsewhere = {};
lims.contains = n => n === inStrip;
const esc = (key, more) => limEscape({key, preventDefault() {}, ...more});
const click = inside => limOutside({composedPath: () => inside ? [lims] : []});
const leave = to => limLeave({relatedTarget: to});
const shut = [];
for (const [open, lim] of [[() => lims.kids[1].props.onclick(), "working"], [() => lims.kids[0].kids[1].kids[1].props.onclick(), "claude a"]]) {
  lims.querySelectorAll = () => [{dataset: {lim}, focus() { shut.push("focus " + lim); }}];
  open(); esc("a"); esc("Escape", {defaultPrevented: true}); dialog = {}; esc("Escape"); dialog = null; click(true); leave(null); leave(inStrip); shut.push(limOpen);
  esc("Escape"); shut.push(limOpen, lims.kids.length);
  open(); document.activeElement = elsewhere; esc("Escape"); document.activeElement = null; shut.push(limOpen);
  open(); click(false); shut.push(limOpen, lims.kids.length);
  open(); leave(elsewhere); shut.push(limOpen, lims.kids.length);
}
esc("Escape");  // nothing open: no focus moved
work.push(shut);
// closed, a new step leaves the buttons alone
over.teams[0].members[0].state = "working"; drawLimits(); const idle = lims.kids[1];
over.teams[0].members[0].step = "Bash: pwd"; drawLimits(); work.push(lims.kids[1] === idle, idle.props["aria-controls"] || null);
lims.kids[1].props.onclick(); over.teams.forEach(t => t.members.forEach(m => m.state = "idle")); drawLimits();
work.push(named, lims.kids[2].kids[0].props.role);
out.push(work);
// keep awake: right of the count; its panel opens above, an option posts the mode and reads the overview again
limOpen = null; over.awake = {mode: "off", active: false, supported: true}; drawLimits();
const aw = () => lims.kids[2], opts = () => lims.kids[3].kids.slice(1);
const seen = () => [aw().props.class, flat(aw().kids[1]), aw().props["aria-expanded"], aw().props.disabled, lims.kids.length];
const awake = [seen()];
aw().props.onclick(); awake.push(seen(), flat(lims.kids[3].kids[0]), opts().map(b => [b.props["data-lim"], b.props["aria-pressed"]]));
await opts()[1].props.onclick(); awake.push(calls.splice(0));
over.awake = {mode: "agent", active: true, supported: true}; drawLimits(); awake.push(seen(), flat(lims.kids[3].kids[0]));
over.awake = {mode: "on", active: false, supported: false}; drawLimits(); awake.push(seen(), aw().props.title);
out.push(awake);
// a save still on its way holds the next one back (a late On must not land after Off); a failed one doesn't block it
const held = []; api = (url, body) => new Promise((ok, no) => held.push([body.awake, no]));
const turn = () => new Promise(r => setTimeout(r));
const early = setAwake("on").catch(() => "failed"); setAwake("off"); await turn();
const order = [held.map(h => h[0])]; held[0][1](new Error("x")); await turn(); order.push(held.map(h => h[0]), await early);
out.push(order); calls.length = 0;
// Voice: On/Off beside Awake, only where the browser can speak; Stop voice shows while something is read or waits, and drops it all
over = {limits: {}, teams: [], awake: {mode: "off", active: false, supported: true}}; limOpen = null; limSig = ""; drawLimits();
console.log(JSON.stringify(out));
"""
        out = json.loads(subprocess.run(["node", "--input-type=module", "-e", js], capture_output=True, text=True, check=True).stdout)
        self.assertEqual(out.pop(), [["on"], ["on", "off"], "failed"])
        head = lambda s: f"<div.awakehead><b>Keep computer awake|<span>{s}"
        self.assertEqual(out.pop(), [
            ["limawake muted", "<span>Awake: Off", "false", False, 3], ["limawake muted", "<span>Awake: Off", "true", False, 4], head("Off · Inactive"),
            [["awake on", "false"], ["awake agent", "false"], ["awake off", "true"]], [["/api/config", {"awake": "agent"}, None], "overview"],
            ["limawake active", "<span>Awake: Agent", "true", False, 4], head("Agent · Active"),
            ["limawake muted", "<span>Awake: On", "false", True, 3], "Keeping the computer awake isn't available on this system"])
        qa = ["#/teams/coteam-dev/chat/qa", "working coteam-dev/qa", "<a><span.st.working>|<b>QA|<span>· coteam dev|<span.step>Bash: ls"]
        lead = ["#/teams/web-team/chat/lead", "working web-team/lead", "<a><span.st.working>|<b>lead|<span>· web team"]
        self.assertEqual(out.pop(), [True, ["button", "limwork muted", "false", "<span>0 working", 0], None,
                                     ["button", "limwork muted", "true", "<span>0 working", 0], ["limnote limpanel", [None, None, "<span>Nobody is working."]],
                                     ["button", "limwork", "true", "<span>2 working", 0], ["limnote limpanel", qa, lead],
                                     True, True, True, "focused", "on the count", True, None, "false",
                                     [3, "limnote", "false"], [3, "limnote limpanel", "false"], None,
                                     [x for k in ("working", "claude a") for x in (k, "focus " + k, None, 2, None, None, 2, None, 2)],
                                     True, None, ["limpanel", "limpanel", "region", "Who is working"], "status"])
        self.assertEqual(out[0], ["low", "mid", "mid", "ok", "ok"])
        self.assertEqual(out[1:3], [[], []])  # no data: nothing to show, the strip hides
        self.assertEqual(out[3], [["Claude", "week", 17, False, True, "low"], ["Claude", "overage", None, True, False, "stale"],
                                  ["Claude", "5h", None, False, True, "stale"],
                                  ["Claude", "a", 20, False, True, "low"], ["Claude", "b", 40, False, True, "mid"],  # 19.9 / 39.9 left: colour before rounding
                                  ["Codex", "5h", 35, False, True, "mid"], ["Codex", "week", 0, False, True, "low"],
                                  ["Codex", "c", 50, False, False, "ok"]])  # no reset time: not "reset", just no "resets in"
        self.assertEqual(out[4][:3] + out[4][-1:], ["Claude week: 17% left, resets T (as of T)", "Claude overage: reset at T, no new figure yet (as of T)",
                                                    "Claude 5h: no figure yet, resets T", "Codex c: 50% left"])
        self.assertEqual(out[5], ["<button.lim.low><span>week|<i.bar><i>|<b>17%|<time.muted>resets in 1 d",
                                  "button", "Claude week: 17% left, resets T (as of T)", True])
        self.assertEqual(out[6], "<button.lim.stale><span>overage|<span.muted>reset")
        self.assertEqual(out[7], "<button.lim.stale><span>5h|<span.muted>no figure yet|<time.muted>resets in 1 min")
        self.assertEqual(out[8], "<button.lim.ok><span>c|<i.bar><i>|<b>50%")
        note = "<div.limnote>Claude week: 17% left, resets T (as of T)"
        self.assertEqual(out[9], [None, note, "true", note, True, True, True, None, "false"])
        self.assertEqual(out[10], 120)
        self.assertEqual(out[12], [True, True])
        self.assertEqual(out[13], {"preventScroll": True})
        self.assertEqual(out[11], ["<div.limnote>Claude overage: 10% left, resets T", [["claude a", "false"], ["claude b", "true"]]])
        # the opened line floats over the page: a taller strip would change --limh and lay out a long chat again on every click (~70 ms)
        css = (ROOT / "app.css").read_text()
        self.assertRegex(css, r"#lims \{[^}]*position: fixed")
        self.assertRegex(css, r"\.limnote \{[^}]*position: absolute")
        # the working count has a column of its own (never over a limit button); Tab brings a half-hidden button into the row
        self.assertRegex(css, r"#lims:not\(\[hidden\]\) \{[^}]*grid-template-columns: minmax\(0, 1fr\) auto")
        self.assertNotRegex(css, r"\.limwork \{[^}]*(sticky|absolute)")
        self.assertIn('if (e.key === "Tab") e.target.scrollIntoView', src)
        for hook in ('document.addEventListener("keydown", limEscape)', '$("lims").addEventListener("focusout", limLeave)',
                     'window.addEventListener("hashchange", limClose)'):
            self.assertIn(hook, src)
        self.assertIn('window.addEventListener("click", limOutside, true)', src)

    def test_page_limit_panels_open_above_their_item(self):
        # limPlace(): the note or panel starts where its button does, kept 8px inside the window, in CSS px under a text zoom;
        # hidden while the narrow row doesn't show its button, and no taller than the room above the bar
        import shutil
        if not shutil.which("node"):
            self.skipTest("node not installed")
        src = page_text()
        js = """let zoom = 1, limOpen = "codex 5h", x = 0, w = 0, open = true; const uiZoom = () => zoom, note = {style: {}, getBoundingClientRect: () => ({width: w * zoom})};
let row = null;  // the plan items' scrollable row; the count and Awake are outside it
const btn = (lim, left) => ({dataset: {lim}, getBoundingClientRect: () => ({left: left(), right: left() + 100 * zoom}), closest: () => row});
const lims = {querySelector: () => open ? note : null, querySelectorAll: () => [btn("claude 5h", () => 0), btn("codex 5h", () => x * zoom)],
  getBoundingClientRect: () => ({left: 0, top: 160 * zoom, width: 1680 * zoom})}, $ = () => lims;
""" + src[src.index("function limPlace"):src.index("function limFocus")] + """
const out = [[900, 360], [1600, 360], [-40, 360], [900, 1664]].map(([a, b]) => { x = a; w = b; limPlace(); return note.style.left; });
zoom = 2; x = 1600; w = 360; limPlace(); out.push(note.style.left);
open = false; note.style.left = "kept"; limPlace(); out.push(note.style.left);
open = true; out.push(note.style.maxHeight);
row = {getBoundingClientRect: () => ({left: 20 * zoom, right: 800 * zoom})};
out.push([900, 800, 799, -80, -79, -100].map(a => { x = a; limPlace(); return note.hidden; }));
row = null; x = 900; limPlace(); out.push(note.hidden);
console.log(JSON.stringify(out));
"""
        out = json.loads(subprocess.run(["node", "-e", js], capture_output=True, text=True, check=True).stdout)
        self.assertEqual(out, ["900px", "1312px", "8px", "8px", "1312px", "kept", "min(calc(60 * var(--vh)), 152px)",
                               [True, True, False, True, False, True], False])
        self.assertNotRegex((ROOT / "app.css").read_text(), r"\.lim(note|panel) \{[^}]*right:")  # a fixed side would beat limPlace's left

    def test_page_chat_images(self):
        # chatImages() from index.html under node: only listed, existing, safe images that the text names
        import shutil
        if not shutil.which("node"):
            self.skipTest("node not installed")
        src = page_text()
        js = src[src.index("const IMG ="):src.index("const fileUrl")] + """
const f = (path, exists = true) => ({ path, exists });
const files = [f("/w/a.png"), f("/w/b b.png"), f("/w/c.svg"), f("/w/gone.png", false), f("/w/notes.txt"), f("/w/d.JPG")];
const t = s => chatImages(s, files).map(x => x.path);
console.log(JSON.stringify([t("saved `/w/a.png`."), t("see (/w/x/../a.png), /w//d.JPG:"), t("/etc/passwd /w/c.svg /w/gone.png /w/notes.txt"),
  t("/w/unlisted.png"), t("a.png ./a.png w/a.png"), t("xx/w/a.png")]));
"""
        out = json.loads(subprocess.run(["node", "-e", js], capture_output=True, text=True, check=True).stdout)
        self.assertEqual(out, [["/w/a.png"], ["/w/a.png", "/w/d.JPG"], [], [], [], []])

    def test_page_attached_files(self):
        # attached() and brief() from chat.js under node: your message's words, apart from the uploads listed at its end
        import shutil
        if not shutil.which("node"):
            self.skipTest("node not installed")
        src = page_text()
        js = src[src.index("function thumb("):src.index("const attachment")] + """
const up = (n) => "/my home/uploads/lead/20261210-120000-0a1b2c-" + n, list = "\\n\\nAttached files:\\n- " + up("é a.png") + "\\n- " + up("b.txt");
console.log(JSON.stringify([attached("look" + list), attached(list), attached("see\\n\\nAttached files:\\n- /u/a.png"),
  attached("Attached files:\\n- " + up("a.png") + "\\nand more text"), [brief("look" + list), brief(list), brief("plain")],
  attached("see\\n\\nAttached files:\\n- project/uploads/lead/20261210-120000-0a1b2c-r.txt"), attached(list + "\\n")[1].length]));
// many blank lines (a pasted log): linear, where a regex retried at each newline took seconds
const long = "x" + "\\n".repeat(200000) + "y", t0 = Date.now();
attached(long); attached(long + list);
console.log(JSON.stringify(Date.now() - t0 < 2000));
// a sent picture that fails to load, after a switch to another team: its chip still links to the team it was sent in
let team = "alpha", swapped;
const h = (tag, a, ...kids) => ({tag, a, kids, replaceWith: n => swapped = n}), fileUrl = f => team + f.path, viewImage = () => {};
const box = thumb({path: "/p.png", upload: true}); team = "beta"; box.kids[0].a.onerror();
console.log(JSON.stringify([swapped.a.class, swapped.a.href]));
"""
        out, fast, failed = map(json.loads, subprocess.run(["node", "-e", js], capture_output=True, text=True, check=True).stdout.splitlines())
        self.assertEqual((fast, failed), (True, ["fchip", "alpha/p.png"]))
        up = "/my home/uploads/lead/20261210-120000-0a1b2c-"
        self.assertEqual(out, [["look", [up + "é a.png", up + "b.txt"]], ["", [up + "é a.png", up + "b.txt"]],
                               ["see\n\nAttached files:\n- /u/a.png", []], [f"Attached files:\n- {up}a.png\nand more text", []],
                               ["look", "é a.png, b.txt", "plain"],
                               ["see\n\nAttached files:\n- project/uploads/lead/20261210-120000-0a1b2c-r.txt", []], 2])

    def test_page_needs_you(self):
        # needsOf() from app.js under node: the lead's "Needs you:" line for the folded summary
        import shutil
        if not shutil.which("node"):
            self.skipTest("node not installed")
        src = (ROOT / "app.js").read_text()
        js = src[src.index("const needsOf"):src.index("// ---------- plugins:")] + """
console.log(JSON.stringify([
  "idle\\n**Now:** x\\n**Needs you:** pick the layout.\\n**Open:** y", "working: z\\nNeeds you: plain", "idle\\n- Needs you: dash", "idle\\n- **Needs you**: both",
  "idle\\nNEEDS YOU: upper", "idle\\nneeds you: lower",
  "idle\\n**Needs you:** none", "idle\\nNeeds you: Nothing.", "idle\\nNeeds you: -", "idle\\nNeeds you:", "idle\\n**Needs you:**",
  "idle\\n**Now:** x", "", undefined, "idle\\nNeeds you nothing here", "idle\\nwe Needs you: mid-line", "idle\\n**Needs you:** a `b` **c**",
  ...["None.", "none right now (waiting for concept)", "none (optional: ...)", "nothing", "nothing for now", "—",
      "merge X", "nonexistent file fix", "nonetheless merge X", "nothingness review", "- merge X"].map(v => "Needs you: " + v)].map(needsOf)));
""" 
        out = json.loads(subprocess.run(["node", "-e", js], capture_output=True, text=True, check=True).stdout)
        self.assertEqual(out, ["pick the layout.", "plain", "dash", "both", "upper", "lower",
                               "", "", "", "", "", "", "", "", "", "", "a b c",
                               "", "", "", "", "", "",
                               "merge X", "nonexistent file fix", "nonetheless merge X", "nothingness review", "- merge X"])

    def test_page_plan(self):
        # a member's plan under node: the tree row's count, the line above the composer that opens to the list, and the Details section
        import shutil
        if not shutil.which("node"):
            self.skipTest("node not installed")
        src, app = page_text(), (ROOT / "app.js").read_text()
        cut = lambda a, b: src[src.index(a):src.index(b)]
        js = """
const find = (n, tag) => n.kids.filter(k => typeof k !== "string").reduce((hit, k) => hit || (k.tag === tag ? k : find(k, tag)), null);
const mk = tag => ({ tag, kids: [], attrs: {}, dataset: {}, scrollTop: 0, set textContent(v) { this.kids = [v]; },
  get children() { return this.kids; }, append(...k) { for (const e of k) { if (typeof e !== "string") e.offsetTop = 500 + 20 * this.kids.length; this.kids.push(e); } },
  setAttribute(k, v) { this.attrs[k] = v; }, addEventListener(t, f) { (this.on ||= {})[t] = f; }, replaceChildren(...k) { this.kids = k; }, contains: () => false, querySelector(s) { return find(this, s); } });
const document = { createElement: mk, activeElement: null }, window = mk("window");
let redraws = 0; const render = () => redraws++;
""" + app[app.index("function h("):app.index("// Image viewer")] + app[app.index("const spin"):app.index("const nameOf")] + """
const els = {}, $ = id => els[id] ||= mk("div"), store = {}, localStorage = { getItem: k => store[k] ?? null, setItem: (k, v) => store[k] = v };
let team = "t", current = "front", view = "team", tab = "chat", dock = false;
const docked = () => dock;
""" + cut("// The shown member's plan", "// Sandbox blocks:") + app[app.index("const unreadForYou"):app.index("\n", app.index("const unreadForYou")) + 1] + cut("const onChat", "// A team's rows under its name") + """
const needsOf = () => "", nBlocked = () => 0, unread = () => false, stalled = () => null, span = () => "13 min", ago = () => "", subs = () => "", permTag = () => null, modelLabel = () => "", shownModel = () => "", asOf = () => "", teamState = () => "", outTok = () => "", compacting = () => null;
const text = n => typeof n === "string" ? n : n.kids.map(text).join(" ");
const plan = [["completed", "<img src=x>"], ["completed", "two"], ["in_progress", "add the toggle"], ["pending", "four"], ["pending", "five"]].map(([status, text]) => ({ status, text }));
const row = o => memberRow({ id: "t", members: [] }, { name: "front", display: "front", state: "working", since: { ts: 1 }, ...o });
const note = o => text(row(o).kids.find(k => k.attrs.class === "n" || k.className === "n"));
const marks = box => find(box, "ol").kids.map(li => [li.className, li.kids[0].attrs["aria-label"], li.kids[1].kids[0]]);
const strip = $("plan"), side = $("insp-plan"), out = [note({ plan }), note({ plan: [] }), note({})];
drawPlan(plan); out.push([strip.hidden, side.hidden, text(strip), find(strip, "button").attrs["aria-expanded"]]);
const same = strip.kids[0]; drawPlan(plan); out.push(strip.kids[0] === same);  // a poll with nothing new keeps the nodes
find(strip, "button").onclick(); out.push([find(strip, "button").attrs["aria-expanded"], marks(strip), store["coteam.planopen"]]);
find(strip, "button").onclick(); out.push([find(strip, "ol"), store["coteam.planopen"]]);
find(strip, "button").onclick(); find(strip, "button").onclick();
const line = statuses => { drawPlan(statuses.map((status, i) => ({ status, text: "s" + i }))); const b = find(strip, "button"); return [text(b), b.kids[3]?.attrs["aria-label"] ?? null]; };
const steps = [line(["completed", "pending", "pending"]), line(["pending", "completed", "in_progress"]), line(["completed", "completed"])];
// the open list: it starts at the current step, then keeps its scroll for that member (0 too); another member starts at theirs
planOpen = true; drawPlan([]);
const at = (...statuses) => { drawPlan(statuses.map((status, i) => ({ status, text: "s" + i }))); return find(strip, "ol"); };
const D = "completed", P = "pending", W = "in_progress", tops = [at(D, D, P, P).scrollTop, at(D, D, D, P).scrollTop];
find(strip, "ol").scrollTop = 0; tops.push(at(D, D, D, W).scrollTop);
current = "back"; tops.push(at(D, P, W).scrollTop); current = "front"; tops.push(at(D, D).scrollTop);
const shown = strip.kids[0];  // the chat hidden: the same member's list is left alone
tab = "settings"; at(P); tops.push(strip.kids[0] === shown); tab = "chat"; view = "dash"; at(P); tops.push(strip.kids[0] === shown); view = "team";
strip.on.pointerdown(); const pressed = strip.kids[0]; at(D);  // a press on the line: the button stays until the release, then the chat redraws
const held = [strip.kids[0] === pressed]; window.on.pointerup(); window.on.pointerup(); await new Promise(r => setTimeout(r)); at(D);
held.push(redraws, strip.kids[0] === pressed); steps.push(held);
planOpen = false; steps.push(tops);
dock = true; drawPlan(plan); out.push([strip.hidden, side.hidden, text(side.kids[0]), marks(side).length]);
for (const none of [undefined, null, []]) { drawPlan(plan); drawPlan(none); out.push([strip.hidden, side.hidden, strip.kids.length + side.kids.length]); }
out.push(steps);
console.log(JSON.stringify(out));
"""
        out = json.loads(subprocess.run(["node", "--input-type=module", "-e", js], capture_output=True, text=True, check=True).stdout)
        current = out.pop()
        self.assertEqual(current.pop(-2), [True, 1, False])  # held while pressed, redrawn once after
        # the Details list is capped too, or scrolling it to the current step does nothing
        self.assertRegex((ROOT / "app.css").read_text(), r":is\(#plan, #insp-plan\) \.plan \{ max-height: [^;]+; overflow: auto;")
        self.assertEqual(current.pop(), [40, 40, 0, 40, 0, True, True])  # the open list's scrollTop; not rebuilt while hidden
        # The line's step: the one in progress, else the first not done (a Codex plan has none in progress)
        self.assertEqual(current, [["▸ Plan 1 of 3 done  s1", "not started"], ["▸ Plan 1 of 3 done  s2", "in progress"], ["▸ Plan 2 of 2 done", None]])
        self.assertIn("drawPlan(m?.plan);", src)  # /api/members' member, not the overview's
        self.assertEqual(out[:3], ["2/5 · 13 min", "13 min", "13 min"])
        self.assertEqual(out[3], [False, True, "▸ Plan 2 of 5 done  add the toggle", "false"])
        self.assertTrue(out[4])
        self.assertEqual(out[5], ["true", [["completed", "done", "<img src=x>"], ["completed", "done", "two"], ["in_progress", "in progress", "add the toggle"],
                                           ["pending", "not started", "four"], ["pending", "not started", "five"]], "1"])
        self.assertEqual(out[6], [None, "0"])
        self.assertEqual(out[7], [True, False, "Plan 2 of 5 done", 5])
        self.assertEqual(out[8:], [[True, True, 0]] * 3)


if __name__ == "__main__":
    unittest.main()
