// The only way a check script starts headless Chrome: it is closed, and its new profile removed, however the script ends.
//   import { chrome } from "<repo>/tests/chrome.mjs";
//   const { port, close } = await chrome();   // DevTools on 127.0.0.1:<port>
// A guard (python3, in its own session: a kill of the script's process group misses it) starts Chrome and watches a pipe the script
// holds and Chrome itself. When the pipe closes (the script ended, was killed or called close()) it stops the Chrome it started
// (Popen never signals a child it has reaped); when either way Chrome is gone, it removes the profile and ends.
import { spawn } from "node:child_process";
import { mkdtempSync, readFileSync, rmSync } from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";

// The signals are caught, not ignored: Chrome would inherit an ignored one.
const GUARD = `
import os, select, shutil, signal, subprocess, sys, time
profile, browser = sys.argv[1], sys.argv[2:]
for s in (signal.SIGTERM, signal.SIGINT, signal.SIGHUP):
    signal.signal(s, lambda *_: None)
try:
    p = subprocess.Popen(browser, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
except OSError as e:
    print(e)
else:
    while p.poll() is None:
        if select.select([0], [], [], 0.5)[0] and not os.read(0, 1024):
            p.terminate()
            try:
                p.wait(5)
            except subprocess.TimeoutExpired:
                p.kill()
                p.wait()
for _ in range(5):  # a helper of Chrome's may still be writing
    shutil.rmtree(profile, ignore_errors=True)
    if not os.path.exists(profile):
        break
    time.sleep(0.5)
`;

export async function chrome(args = [], browser = process.env.COTEAM_CHROME || "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome") {
  const profile = mkdtempSync(join(tmpdir(), "coteam-chrome-"));
  let guard, said = "", ended = false;
  const failed = why => {
    rmSync(profile, { recursive: true, force: true });
    return new Error(`${browser} did not start: ${why}`);
  };
  try {
    guard = spawn("python3", ["-I", "-c", GUARD, profile, browser, "--headless=new", "--mute-audio", "--no-first-run",
      "--remote-debugging-port=0", `--user-data-dir=${profile}`, ...args, "about:blank"], { detached: true, stdio: ["pipe", "pipe", "ignore"] });
  } catch (e) { throw failed(e.message); }  // E2BIG
  guard.on("error", e => { said = e.message; });  // no python3
  const gone = new Promise(done => guard.on("close", () => { ended = true; done(); }));
  if (!guard.pid) { await gone; throw failed(said); }
  guard.stdout.on("data", d => { said += d; });
  guard.stdin.on("error", () => {});  // close() after the guard has ended
  guard.unref(); guard.stdin.unref(); guard.stdout.unref();  // a script that never calls close() still ends, and that closes the pipe
  const close = () => { guard.ref(); guard.stdin.end(); return gone; };
  for (const until = Date.now() + 20e3; !ended && Date.now() < until; await new Promise(r => setTimeout(r, 50))) {
    try {
      const [port, path] = readFileSync(join(profile, "DevToolsActivePort"), "utf8").split("\n");
      if (port && path) return { port: Number(port), profile, close };
    } catch (e) {}  // not written yet
  }
  const why = ended ? said.trim() || "it ended before it opened its DevTools port" : "no DevTools port in 20 s";
  await close();
  throw failed(why);
}
