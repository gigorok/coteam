// The only way a check script starts headless Chrome: it is closed, and its new profile removed, however the script ends.
//   import { chrome } from "<repo>/tests/chrome.mjs";
//   const { port, close } = await chrome();   // DevTools on 127.0.0.1:<port>
// A guard (sh, in its own session: a kill of the script's process group misses it) starts Chrome and reads a pipe the script holds.
// The pipe closes when the script ends, is killed or calls close(); the guard then stops the one pid it started.
import { spawn } from "node:child_process";
import { mkdtempSync, readFileSync } from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";

const GUARD = `d=$1; shift
trap : HUP INT TERM PIPE  # caught, not ignored: Chrome would inherit an ignored TERM
"$@" >/dev/null 2>&1 &
p=$!
cat >/dev/null
kill $p 2>/dev/null
(sleep 5; kill -9 $p) >/dev/null 2>&1 &
w=$!
wait $p 2>/dev/null
kill $w 2>/dev/null
rm -rf "$d" 2>/dev/null || { sleep 1; rm -rf "$d"; }`;  // a helper of Chrome's may still be writing

export async function chrome(args = [], browser = process.env.COTEAM_CHROME || "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome") {
  const profile = mkdtempSync(join(tmpdir(), "coteam-chrome-"));
  const guard = spawn("/bin/sh", ["-c", GUARD, "guard", profile, browser, "--headless=new", "--mute-audio", "--no-first-run",
    "--remote-debugging-port=0", `--user-data-dir=${profile}`, ...args, "about:blank"], { detached: true, stdio: ["pipe", "ignore", "ignore"] });
  const gone = new Promise(done => guard.on("close", done));
  guard.unref(); guard.stdin.unref();  // a script that never calls close() still ends, and that closes the pipe
  const close = () => { guard.ref(); guard.stdin.end(); return gone; };
  for (const until = Date.now() + 20e3; Date.now() < until; await new Promise(r => setTimeout(r, 50))) {
    try {
      const [port, path] = readFileSync(join(profile, "DevToolsActivePort"), "utf8").split("\n");
      if (port && path) return { port: Number(port), profile, close };
    } catch (e) {}  // not written yet
  }
  await close();
  throw new Error(`${browser} did not open its DevTools port in 20 s`);
}
