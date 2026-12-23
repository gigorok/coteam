#!/usr/bin/env python3
"""Stands in for `acli jira auth status`, `project list`, `workitem search` and `workitem view`; any other command exits 2.
Answers from $FAKE_ACLI: list.json (the open tickets), updated.json, by_me.json and reassigned.json (keys, picked by the JQL's
shape), tickets.json ({key: issue}, for `key in (...)` alone), projects.json (keys; "fail": refused) and view/<KEY>.json.
A `mode` file: unauthorized, offline or slow. Every command line is noted in $FAKE_ACLI/calls."""
# Before you change this, read docs/dev/tests.md.
import json
import os
import re
import sys
import time
from pathlib import Path

EMAIL = "human@secret.example"
MINE = "assignee = currentUser() AND statusCategory != Done"
root, args = Path(os.environ["FAKE_ACLI"]), sys.argv[1:]
with open(root / "calls", "a") as f:
    f.write(json.dumps(args) + "\n")


def load(name, missing):
    p = root / f"{name}.json"
    return json.loads(p.read_text()) if p.exists() else missing


def say(value):
    """JSON as acli prints it, or the text a test put there in its place."""
    if searching and args[6] == "key" and not isinstance(value, str):
        value = [None] * len(value)  # acli 1.3.14 answers null for each when the key is the only field asked for
    print(value if isinstance(value, str) else json.dumps(value, indent=2))


status = args == ["jira", "auth", "status"]
searching = len(args) == 10 and args[:3] == ["jira", "workitem", "search"] and [args[3], args[5], args[7], args[9]] == ["--jql", "--fields", "--limit", "--json"]
viewing = len(args) == 7 and args[:3] == ["jira", "workitem", "view"] and args[4] == "--fields" and args[6] == "--json" and not args[3].startswith("-")
listing = args == ["jira", "project", "list", "--json", "--paginate"]
if not (status or searching or viewing or listing):
    sys.exit(2)
mode = (root / "mode").read_text() if (root / "mode").exists() else ""
if mode == "unauthorized":
    print(f"✗ Error: unauthorized: use 'acli jira auth login' to authenticate {EMAIL}", file=sys.stderr)
    sys.exit(1)
if mode == "offline":
    print(f"✗ Error: failed to parse JQL for {EMAIL}" if searching else "✗ Error: dial tcp: no such host", file=sys.stderr)
    sys.exit(1)
if mode == "slow":
    (root / "slow.pid").write_text(str(os.getpid()))
    time.sleep(60)
if status:
    print(f"✓ Authenticated\n  Site: {load('site', 'example.atlassian.net')}\n  Email: {EMAIL}\n  Authentication Type: api_token")
elif listing:
    projects = load("projects", ["SHOP", "WEB"])
    if projects == "fail":
        sys.exit("✗ Error: something went wrong")
    say(projects if isinstance(projects, str) else [{"key": k, "name": k, "lead": {"emailAddress": EMAIL}} for k in projects])
elif searching:
    jql = args[4]
    named = re.fullmatch(r"key in \(([A-Z0-9_,-]+)\)", jql)
    if named:
        tickets = load("tickets", {})
        found = [tickets[k] for k in named[1].split(",") if k in tickets] if isinstance(tickets, dict) else tickets
        if not found:
            sys.exit("✗ Error: Issue does not exist or you do not have permission to see it.")
        say(found)
    elif jql == f"{MINE} ORDER BY updated DESC":
        say(load("list", []))
    else:
        shape = "by_me" if "CHANGED BY currentUser()" in jql else "reassigned" if "assignee CHANGED AFTER" in jql else "updated" if "updated >=" in jql else None
        if not shape:
            sys.exit(2)
        among = re.match(r"key in \(([A-Z0-9_,-]+)\) AND ", jql)
        keys = load(shape, [])
        say(keys if isinstance(keys, str) else [{"key": k} for k in keys if not among or k in among[1].split(",")])
else:
    got = load(f"view/{args[3]}", None)
    if got is None:
        sys.exit("✗ Error: issue does not exist or you do not have permission to see it")
    print("A new version of acli is available.")  # said before the JSON
    say(got)
