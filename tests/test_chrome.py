"""tests/chrome.mjs, how check scripts start headless Chrome: however the script ends, no browser and no profile folder stay."""
import os
import shutil
import signal
import subprocess
import tempfile
import time
import unittest
from pathlib import Path

from base import ROOT

SCRIPT = """
import { chrome } from %r;
const how = process.argv[2];
let c;
try { c = await chrome(how === "huge" ? ["x".repeat(3e6)] : [], how === "missing" ? "/no/such/browser" : %r); }
catch (e) { console.log("rejected", e.message); process.exit(0); }
console.log(c.port);
if (how === "close") await c.close();
if (how === "throw") throw new Error("boom");
if (how === "exit") process.exit(3);
if (["stays", "pipe"].includes(how)) setInterval(() => how === "pipe" && console.log("more"), 20);
"""


def alive(pid):
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    return True


@unittest.skipUnless(shutil.which("node"), "needs node")
class ChromeHelperTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.dir = Path(tmp.name)
        (self.dir / "check.mjs").write_text(SCRIPT % (str(ROOT / "tests" / "chrome.mjs"), str(ROOT / "tests" / "fake_chrome.py")))

    def start(self, how):
        env = {**os.environ, "TMPDIR": str(self.dir), "FAKE_CHROME": str(self.dir / "fake")}
        p = subprocess.Popen(["node", str(self.dir / "check.mjs"), how], env=env, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                             text=True, start_new_session=True)
        self.addCleanup(lambda: (p.poll() is None and p.kill(), p.wait(), p.stdout.close()))
        self.assertEqual(p.stdout.readline(), "9999\n")
        pid, guard, profile = (self.dir / "fake").read_text().split(" ", 2)
        self.assertTrue(Path(profile).name.startswith("coteam-chrome-"))
        self.assertEqual(Path(profile).parent.resolve(), self.dir.resolve())
        return p, int(pid), int(guard), Path(profile)

    def assert_nothing_left(self, p, pid, guard, profile):
        p.wait(timeout=20)
        left = lambda: [what for what, there in (("browser", alive(pid)), ("guard", alive(guard)), ("profile", profile.exists())) if there]
        deadline = time.monotonic() + 20  # only a failing test waits this long
        while left() and time.monotonic() < deadline:
            time.sleep(0.02)
        self.assertEqual(left(), [])

    def test_the_browser_ends_while_the_script_runs(self):
        p, pid, guard, profile = self.start("stays")
        os.kill(pid, signal.SIGKILL)  # the fake this test's script started
        left = lambda: alive(guard) or profile.exists()
        deadline = time.monotonic() + 20
        while left() and time.monotonic() < deadline:
            time.sleep(0.02)
        self.assertFalse(left())
        self.assertIsNone(p.poll())  # the script goes on

    def test_no_browser_rejects_at_once_and_leaves_no_profile(self):
        node = shutil.which("node")
        for how, more, why in (("missing", {}, "/no/such/browser"), ("end", {"FAKE_CHROME_DIES": "1"}, "ended before"),
                               ("huge", {}, "E2BIG"), ("end", {"PATH": str(self.dir)}, "ENOENT")):
            with self.subTest(why):
                env = {**os.environ, "TMPDIR": str(self.dir), "FAKE_CHROME": str(self.dir / "fake"), **more}
                got = subprocess.run([node, str(self.dir / "check.mjs"), how], env=env, capture_output=True, text=True, timeout=15)
                self.assertIn("rejected", got.stdout, got.stderr)
                self.assertIn(why, got.stdout)
                self.assertEqual(list(self.dir.glob("coteam-chrome-*")), [])

    def test_the_script_ends_by_itself(self):
        for how in ("end", "close", "throw", "exit"):
            with self.subTest(how):
                self.assert_nothing_left(*self.start(how))

    def test_the_script_is_killed(self):
        for sig in (signal.SIGINT, signal.SIGTERM, signal.SIGKILL):
            for group in (False, True):
                with self.subTest(sig=sig.name, group=group):
                    p, *rest = self.start("stays")
                    (os.killpg if group else os.kill)(p.pid, sig)
                    self.assert_nothing_left(p, *rest)

    def test_the_output_pipe_closes(self):
        p, *rest = self.start("pipe")
        p.stdout.close()  # as `| head -1` does
        self.assert_nothing_left(p, *rest)


if __name__ == "__main__":
    unittest.main()
