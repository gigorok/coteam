"""A plugin's program that stays ("run": true), for the supervisor's tests: it is copied in as the plugin's server.py.
The `mode` setting picks what it does: "" runs until its stdin ends, "crash" exits at once, "hang" ignores being told to stop."""
# Before you change this, read docs/dev/plugins.md.
import json
import os
import signal
import sys
import time
import urllib.request

start = json.loads(sys.stdin.readline())
token, mode = start["settings"].get("token", ""), start["settings"].get("mode", "")
if mode == "hang":
    signal.signal(signal.SIGTERM, signal.SIG_IGN)
seen = {"pid": os.getpid(), "start": start, "argv": sys.argv[1:], "cwd": os.getcwd(),
        "in_env": [k for k, v in os.environ.items() if token and token in v]}
with open(os.path.join(start["data"], "starts.jsonl"), "a") as f:
    f.write(json.dumps(seen) + "\n")
print("y" * 5000, file=sys.stderr)  # an overlong line, then one that a careless program would write
print("hello, my token is " + token, file=sys.stderr, flush=True)
if mode == "crash":
    sys.exit(1)
with urllib.request.urlopen(start["url"] + "/api/plugin-feed?id=tg", timeout=10) as r:
    print("feed " + r.read().decode(), file=sys.stderr, flush=True)
while sys.stdin.read(1):
    pass
if mode == "hang":
    time.sleep(60)
with open(os.path.join(start["data"], "stopped"), "a") as f:
    f.write(f"{os.getpid()}\n")
