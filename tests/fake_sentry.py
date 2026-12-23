#!/usr/bin/env python3
"""Stands in for `sentry org list`, `project list`, `issue list` by ids and the three `api` GETs the Sentry plugin makes, in
exactly these forms; anything else exits 2. shortids_<org>.json is {short id: answer}; one that isn't in it exits 60, "slow"
sleeps and "broken" exits 30. As a real server did, an address with collapse=stats answers without firstSeen, lastSeen,
count and userCount. Answers from $FAKE_SENTRY: orgs.json (slugs), and per organization projects_<org>.json,
activity_<org>.json (newest first), new_<org>.json and mine_<org>.json (issues; those of the projects asked for), byid_<org>.json.
A `mode` file: login, broken or slow. Every command line, with the environment's SENTRY_ names and the folder, is noted in
$FAKE_SENTRY/calls."""
# Before you change this, read docs/dev/tests.md.
import json
import os
import re
import sys
import time
from pathlib import Path

root = Path(os.environ["FAKE_SENTRY"])
args = sys.argv[1:]
with open(root / "calls", "a") as f:
    f.write(json.dumps({"args": args, "env": {k: v for k, v in os.environ.items() if k.startswith("SENTRY_")}, "cwd": os.getcwd()}) + "\n")


def load(name):
    p = root / f"{name}.json"
    return json.loads(p.read_text()) if p.exists() else []


def hang():
    (root / "slow.pid").write_text(str(os.getpid()))
    time.sleep(60)


def say(value):
    print(value if isinstance(value, str) else json.dumps(value))
    sys.exit(0)


mode = (root / "mode").read_text() if (root / "mode").exists() else ""
if mode in ("login", "broken"):
    print("Not authenticated. SECRET-stderr", file=sys.stderr)
    sys.exit(10 if mode == "login" else 30)
if mode == "slow":
    hang()
line = " ".join(args)
if args == ["org", "list", "--json"]:
    say([{"id": "1", "slug": s, "name": s.title()} for s in load("orgs")])
if m := re.fullmatch(r"project list ([a-z0-9_-]+)/ --json --limit 100", line):
    say(load(f"projects_{m[1]}"))
if m := re.fullmatch(r"issue list ([a-z0-9_-]+)/ --query issue\.id:\[([0-9,]+)\] --json --limit 100", line):
    got = load(f"byid_{m[1]}")
    say({"data": [i for i in got if i["id"] in m[2].split(",")], "hasMore": False})
if len(args) == 2 and args[0] == "api":
    if m := re.fullmatch(r"/api/0/organizations/([a-z0-9_-]+)/activity/\?per_page=(25|100)", args[1]):
        got = load(f"activity_{m[1]}")
        say(got if isinstance(got, str) else got[:int(m[2])])
    if m := re.fullmatch(r"/api/0/organizations/([a-z0-9_-]+)/shortids/([A-Z0-9_-]+)/", args[1]):
        answer = dict(load(f"shortids_{m[1]}")).get(m[2])
        if answer is None:
            print('{"detail": "The requested resource does not exist"}')
            sys.exit(60)
        if answer == "slow":
            hang()
        if answer == "broken":
            sys.exit(30)
        say(answer)
    asked = r"/api/0/organizations/([a-z0-9_-]+)/issues/\?((?:project=[0-9]+&)+)query="
    forms = {"new": r"is:unresolved firstSeen:-24h&limit=100(&collapse=stats)?",
             "mine": r"is:unresolved assigned:me&statsPeriod=90d&sort=date&limit=100(&collapse=stats)?"}
    for name, form in forms.items():
        if m := re.fullmatch(asked + form, args[1]):
            got = load(f"{name}_{m[1]}")
            ids = re.findall(r"project=([0-9]+)", m[2])
            if isinstance(got, str):
                say(got)
            left_out = ("firstSeen", "lastSeen", "count", "userCount") if m[3] else ()
            say([{k: v for k, v in i.items() if k not in left_out} for i in got if i["project"]["id"] in ids][:100])
sys.exit(2)
