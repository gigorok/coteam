"""The Mac app, by its source: Swift can't run here: python3 tests/par.py -k test_mac_app."""
# Before you change this, read docs/dev/tests.md and docs/dev/mac-app.md.
from base import *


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


if __name__ == "__main__":
    unittest.main()
