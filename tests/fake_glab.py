#!/usr/bin/env python3
"""Stands in for `glab auth status` and `glab api --hostname H PATH` (GETs only). Answers from $FAKE_GLAB: a folder per host with a
JSON file per path (mine, review, user, projects_7_merge_requests_1_notes ...). A project's merge requests by number are in
projects_<path, encoded>_merge_requests: those asked for by iids[] are answered, no file is a 404, more than 80 numbers a 502,
and {"fail": status} or {"slow": true} in a file is that. A `mode` file in it: 401, offline or slow. A file
`auth-fails` in $FAKE_GLAB: `auth status` fails and names no host. Every
api call is noted in $FAKE_GLAB/calls; anything that is not such a call exits 2."""
# Before you change this, read docs/dev/tests.md.
import json
import os
import re
import sys
import time
from pathlib import Path

root = Path(os.environ["FAKE_GLAB"])


def mode(host):
    p = root / host / "mode"
    return p.read_text() if p.exists() else ""


if sys.argv[1:] == ["auth", "status"]:
    if (root / "auth-fails").exists():
        sys.exit("something went wrong\n  and here is why")
    for d in sorted(p for p in root.iterdir() if p.is_dir()):
        ok = mode(d.name) != "401"
        line = f"✓ Logged in to {d.name} as me (config.yml)" if ok else f"x {d.name}: API call failed: 401"
        print(f"{d.name}\n  {line}\n  ✓ Token found: glpat-SECRET-status", file=sys.stderr)
    print("\n! a note of glab's own", file=sys.stderr)
    sys.exit(0)
if len(sys.argv) != 5 or sys.argv[1:3] != ["api", "--hostname"] or sys.argv[4].startswith("-"):
    sys.exit(2)
host, path = sys.argv[3], sys.argv[4]
with open(root / "calls", "a") as f:
    f.write(f"{host} {path}\n")


def refuse(status):
    print(json.dumps({"message": f"{status} Nope"}))
    print(f"glab: HTTP {status} glpat-SECRET-stderr", file=sys.stderr)
    sys.exit(1)


if mode(host) == "401":
    refuse(401)
if mode(host) == "offline":
    print(f"dial tcp: lookup {host}: no such host", file=sys.stderr)
    sys.exit(1)
if mode(host) == "slow":
    (root / "slow.pid").write_text(str(os.getpid()))
    time.sleep(60)
if path.startswith("merge_requests?"):
    name = "review" if "reviewer_username=me&" in path else "mine"
else:
    name = path.split("?")[0].replace("/", "_")
p = root / host / f"{name}.json"
if not p.exists():
    refuse(404)
answer = json.loads(p.read_text())
iids = [int(n) for n in re.findall(r"&iids\[\]=(\d+)", path)]
if len(iids) > 80:  # GitLab gave a 502 for an address with 100
    refuse(502)
if isinstance(answer, dict) and "fail" in answer:
    refuse(answer["fail"])
if isinstance(answer, dict) and answer.get("slow"):
    (root / "slow.pid").write_text(str(os.getpid()))
    time.sleep(60)
if iids:
    if "?state=all&" not in path:
        sys.exit(2)
    answer = [m for m in answer if not isinstance(m, dict) or m.get("iid") in iids] if isinstance(answer, list) else answer
print(json.dumps(answer))
