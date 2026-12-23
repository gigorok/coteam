#!/usr/bin/env python3
"""Sentry: `run` is a program that stays and reads the errors of the chosen projects through the `sentry` command; `state`,
`events`, `seen` and `choose` are the page's calls. It runs `sentry org list`, `project list`, `issue list` and `api` (GET),
nothing else: nothing is written to Sentry. The login stays inside `sentry`: its stderr is dropped, and only named fields of an
answer are taken: no event contents, comment, culprit, metadata or email. state.json is written by `run` only, choice.json by
`choose` only, marks.json by `events` and `seen` only. stderr lines of `run` are what the Plugins page shows; the end of its
stdin means stop. Imports nothing from coteam."""
# Before you change this, read docs/dev/plugins.md and README.md here.
import contextlib
import fcntl
import json
import os
import re
import shutil
import subprocess
import sys
import threading
import time
from datetime import datetime, timezone

POLL = 120  # seconds from the end of one poll to the next
SETTLE = 3  # seconds after a new choice before it is read: more ticks usually follow
SLOW = 600  # seconds between the reads of the ones assigned to you and of those that came back
LISTS_FOR = 6 * 3600  # seconds the lists of organizations and projects are good
TIMEOUT = 20  # seconds for one sentry call
# shortcut: the first of each are watched, page through them if anyone has more
ORGS, PROJECTS, ROWS = 5, 100, 100  # organizations, projects of one, errors a call (and rows a group shows)
NEW_FOR, CAME_FOR = 86400, 7 * 86400  # seconds an error is "new" after it was first seen, "came back" after it did
KEPT = 2000  # errors remembered
EVENTS_KEPT, EVENTS_AGE, EVENTS_AT_ONCE, STORM = 500, 3600, 3, 600  # many at once: one notice for all, at most one in STORM seconds
GROUPS = ("assigned", "came", "new")
# no telemetry, no look for a new version, no cached answers, no chatter; and nothing that makes it guess an organization
ENV = {"SENTRY_CLI_NO_TELEMETRY": "1", "SENTRY_CLI_NO_UPDATE_CHECK": "1", "SENTRY_NO_CACHE": "1", "SENTRY_LOG_LEVEL": "error"}
ENV_OUT = ("SENTRY_ORG", "SENTRY_PROJECT", "SENTRY_DSN")
SLUG = re.compile(r"[a-z0-9][a-z0-9_-]{0,63}")  # nothing else of Sentry's goes into a command or an address
NUMBER = re.compile(r"[0-9]{1,20}")
LINK = re.compile(r"https://([A-Za-z0-9.-]+(?::\d+)?)/[A-Za-z0-9_./-]*")
try:
    UNIT = min(1.0, float(os.environ.get("COTEAM_RUN_SECOND") or 1))  # the supervisor's second, short in the tests
except ValueError:
    UNIT = 1.0
child = None  # the sentry running now


class Failed(Exception):
    """A sentry call that didn't work; login: it says it isn't logged in."""

    def __init__(self, login=False):
        super().__init__(login)
        self.login = login


def say(line):
    print(line, file=sys.stderr, flush=True)


def binary():
    return os.environ.get("COTEAM_SENTRY") or "sentry"


def sentry(data, *args):
    """What one `sentry` call answers. It never gets our stdin, runs in our data folder, and its error text is never read."""
    global child
    env = {**{k: v for k, v in os.environ.items() if k not in ENV_OUT}, **ENV}
    with subprocess.Popen([binary(), *args], stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, cwd=data, env=env) as p:
        child = p
        try:
            out, _ = p.communicate(timeout=TIMEOUT)
        except BaseException:
            p.kill()
            raise
    if p.returncode:
        raise Failed(10 <= p.returncode < 20)  # its exit codes for the login
    return json.loads(out)


def items(v):
    """A list answer, bare or under "data"; anything else must fail the poll, not count as an empty list."""
    v = v.get("data") if isinstance(v, dict) else v
    if not isinstance(v, list):
        raise Failed()
    return [i for i in v if isinstance(i, dict)]


def clean(v, most):
    """A text of Sentry's (anyone may have written it) as one printable line."""
    return "".join(c for c in v if c.isprintable())[:most] if isinstance(v, str) else ""


def count(v):
    try:
        return max(0, int(v))
    except (ValueError, TypeError, OverflowError):
        return 0


def when(v):
    """A time of Sentry's as seconds; 0 where it is none."""
    try:
        v = re.sub(r"\.(\d+)", lambda m: "." + m[1][:6].ljust(6, "0"), v)  # 3.9 reads no Z, and a fraction of 3 or 6 digits only
        t = datetime.fromisoformat(v.replace("Z", "+00:00"))
        return t.timestamp() if t.tzinfo else 0.0
    except (ValueError, TypeError, OverflowError):
        return 0.0


def iso(seconds):
    """For the page; None where the time is not known, never 1970."""
    return datetime.fromtimestamp(seconds, timezone.utc).isoformat(timespec="seconds") if seconds else None


def one(org, i):
    """(id, what is kept of an error) from an answer of Sentry's, named fields only; None where it is no error."""
    project = i.get("project") if isinstance(i, dict) else None
    number = str(i.get("id")) if isinstance(project, dict) else ""
    if not NUMBER.fullmatch(number) or not NUMBER.fullmatch(str(project.get("id"))):
        return None
    url = i.get("permalink")
    got = {"project": f"{org}/{project['id']}", "slug": clean(project.get("slug"), 64), "short": clean(i.get("shortId"), 80),
           "title": clean(i.get("title"), 300), "url": url if isinstance(url, str) and LINK.fullmatch(url) else None,
           "level": clean(i.get("level"), 20), "status": clean(i.get("status"), 20), "events": count(i.get("count")),
           "users": count(i.get("userCount"))}
    got.update({k: t for k, t in (("first", when(i.get("firstSeen"))), ("last", when(i.get("lastSeen")))) if t})
    if "assignedTo" in i:  # the activity feed leaves some out: what we know stays
        who = i["assignedTo"]
        name = clean(who.get("name"), 100) if isinstance(who, dict) else ""
        got["assignee"] = None if "@" in name else name or None  # one with no name of their own comes as their email
    if "isUnhandled" in i:
        got["unhandled"] = i["isUnhandled"] is True
    return f"{org}/{number}", got


def keep(issues, org, answer, watched):
    """An answered error into `issues`, if it is one of a watched project; its id, else None."""
    got = one(org, answer)
    if not got or got[1]["project"] not in watched:
        return None
    empty = {"assignee": None, "unhandled": False, "mine": False, "came": None, "news": 0, "first": 0.0, "last": 0.0,  # 0: not known
             "new_done": False}  # apart from the row: whether it was taken as new, which a row of another read doesn't say
    issues.setdefault(got[0], empty).update(got[1])
    return got[0]


def group(rec, now):
    """The group of the list an error stands in, or None."""
    if rec["status"] != "unresolved":
        return None
    if rec["mine"]:
        return "assigned"
    if rec["came"] and now - rec["came"]["at"] < CAME_FOR:
        return "came"
    return "new" if now - rec["first"] < NEW_FOR else None


def read(data, name, empty):
    """A file of ours; a damaged one counts as none."""
    try:
        with open(os.path.join(data, name)) as f:
            saved = json.load(f)
        # a value of another type than the empty one (for those that start as null: text) counts as missing
        return {k: got if type(got) in (type(v), str if v is None else None) else v for k, v in empty.items() for got in [saved.get(k, v)]}
    except (OSError, ValueError, AttributeError):
        return empty


def write(data, name, value):
    path = os.path.join(data, name)
    with open(path + ".tmp", "w") as f:
        json.dump(value, f)
    os.replace(path + ".tmp", path)


def read_state(data):
    return read(data, "state.json", {"problem": None, "why": None, "since": None, "last": None, "host": None, "projects": [],
                                     "recorded": {}, "act": {}, "issues": {}, "more": {}, "events": [], "next": 0})


def choice(data):
    """{project id: {"slug", "at": when it was ticked}}"""
    got = read(data, "choice.json", {"projects": {}})["projects"]
    return {k: v for k, v in got.items() if isinstance(v, dict) and type(v.get("at")) is float}


def lists(data, st, memo):
    """The organizations and their projects into `st`: at the start and every 6 hours. A read that fails leaves what there was."""
    if st["projects"] and 0 <= time.time() - memo.get("listed", 0) < LISTS_FOR:
        return
    try:
        found = []
        for o in items(sentry(data, "org", "list", "--json"))[:ORGS]:
            org = str(o.get("slug"))
            if not SLUG.fullmatch(org):
                continue
            for p in items(sentry(data, "project", "list", f"{org}/", "--json", "--limit", str(PROJECTS)))[:PROJECTS]:
                if NUMBER.fullmatch(str(p.get("id"))) and SLUG.fullmatch(str(p.get("slug"))):
                    found.append({"id": f"{org}/{p['id']}", "org": org, "slug": p["slug"], "name": clean(p.get("name"), 100),
                                  "member": p.get("isMember") is True})
    except Exception as e:
        if not st["projects"] or getattr(e, "login", False):
            raise
        return
    if found:  # an empty answer never drops a list we have
        st["projects"], memo["listed"] = found, time.time()


def activity(data, org, last):
    """The organization's activity, oldest first: the newest 25, or 100 where `last` is None or all 25 are newer than it."""
    def read_(per_page):
        return items(sentry(data, "api", f"/api/0/organizations/{org}/activity/?per_page={per_page}"))

    got = read_(100 if last is None else 25)
    if last is not None and got and all(count(e.get("id")) > last for e in got):
        got = read_(100)
    return sorted(got, key=lambda e: count(e.get("id")))


def poll(data, st, memo, started):
    """One read of every watched project into `st`."""
    listed = {p["id"] for p in st["projects"]}
    watched = {k: v["at"] for k, v in choice(data).items() if k in listed}
    # an unticked project is forgotten; one ticked anew is only recorded this time: nothing it already has is news
    recorded = {k for k, at in st["recorded"].items() if watched.get(k) == at}
    ticked = set(watched) - recorded
    issues = {k: r for k, r in st["issues"].items() if r["project"] in recorded}
    slow = bool(ticked) or not 0 <= started - memo.get("slow", 0) < SLOW
    more = {"new": False, "mine": False if slow else bool(st["more"].get("mine"))}
    act, events = dict(st["act"]), {}

    def news(key, kind, at, announce):
        st["next"] += 1
        rec = issues[key]
        rec["news"] = st["next"]
        if announce and started - at < EVENTS_AGE and at >= watched[rec["project"]]:
            events[key] = {"n": st["next"], "at": at, "kind": kind, "id": key, "project": rec["project"], "slug": rec["slug"],
                           "short": rec["short"], "title": rec["title"][:120], "url": rec["url"]}

    for org in sorted({k.split("/")[0] for k in watched}):
        numbers = [k.split("/")[1] for k in watched if k.startswith(f"{org}/")]
        address = f"/api/0/organizations/{org}/issues/?" + "&".join(f"project={n}" for n in numbers) + "&query="
        last = act.get(org, 0) if any(k.startswith(f"{org}/") for k in recorded) else None
        entries = activity(data, org, None if any(k.startswith(f"{org}/") for k in ticked) else last)  # a new tick: read further back
        act[org] = max([last or 0] + [count(e.get("id")) for e in entries])
        for e in entries:
            n, kind, answer = count(e.get("id")), str(e.get("type")), e.get("issue")
            got = one(org, answer)
            if not got or got[1]["project"] not in watched:
                continue
            key, is_news = got[0], got[1]["project"] in recorded and last is not None and n > last
            if not is_news and got[1]["project"] not in ticked:
                continue
            if kind.startswith("set_resolved") and key in issues:
                issues[key]["status"] = "resolved"
            elif kind == "set_regression":
                keep(issues, org, answer, watched)
                version = (e.get("data") or {}).get("version") if isinstance(e.get("data"), dict) else None
                at = when(e.get("dateCreated"))
                issues[key]["came"] = {"at": at, "release": clean(version, 100) or None}
                if is_news:
                    news(key, "came", at, True)
                    issues[key]["new_done"] = True  # not announced a second time as a new one
        new = items(sentry(data, "api", f"{address}is:unresolved firstSeen:-24h&limit={ROWS}"))
        if not all(when(i.get("firstSeen")) for i in new):  # the server answers in another way: say so, don't show an empty list
            raise Failed()
        more["new"] |= len(new) >= ROWS
        here = set()
        for answer in new:
            key = keep(issues, org, answer, watched)
            if key:
                here.add(key)
                rec = issues[key]
                # an older state.json has no mark: what it holds is done with
                if not rec.get("new_done", True) and rec["project"] in recorded:
                    news(key, "new", rec["first"], rec["level"] in ("error", "fatal"))
                rec["new_done"] = True
        if len(new) < ROWS:  # all of them were answered: a young one that isn't there is no longer unresolved
            for key, rec in issues.items():
                if key.startswith(f"{org}/") and key not in here and started - rec["first"] < NEW_FOR - 600:
                    rec["status"] = "gone"
        if not slow:
            continue
        got = items(sentry(data, "api", f"{address}is:unresolved assigned:me&statsPeriod=90d&sort=date&limit={ROWS}"))
        more["mine"] |= len(got) >= ROWS
        mine = {keep(issues, org, answer, watched) for answer in got}
        for key, rec in issues.items():
            if key.startswith(f"{org}/"):
                rec["mine"] = key in mine
        stale = [k.split("/")[1] for k, r in issues.items() if k.startswith(f"{org}/") and k not in here and k not in mine
                 and r["came"] and started - r["came"]["at"] < CAME_FOR and r["status"] == "unresolved"][:ROWS]
        if stale:
            for answer in items(sentry(data, "issue", "list", f"{org}/", "--query", f"issue.id:[{','.join(stale)}]", "--json",
                                       "--limit", str(ROWS))):
                rec = issues.get(f"{org}/{answer.get('id')}")
                if rec:
                    rec.update(status=clean(answer.get("status"), 20) or rec["status"], last=when(answer.get("lastSeen")) or rec["last"],
                               events=count(answer["count"]) if "count" in answer else rec["events"])
    for rec in issues.values():
        if rec["project"] in ticked:  # all a newly ticked project has is done with, whichever read found it
            rec["new_done"] = True
    host = next((LINK.fullmatch(r["url"])[1] for r in sorted(issues.values(), key=lambda r: -r["last"]) if r["url"]), None)
    # shortcut: a tick made on another server with the same organization and project numbers stays ticked; untick it by hand
    if st["host"] and host and host != st["host"]:  # another server: its ids say nothing about the old one's
        st.update(host=host, recorded={}, act={}, issues={}, more={}, events=[])
        memo.pop("listed", None)
        return
    if slow:
        memo["slow"] = started
    # one that is in no group is forgotten, but not while it could be taken for a new one again
    issues = {k: r for k, r in issues.items() if group(r, started) or started - r["first"] < NEW_FOR}
    if len(issues) > KEPT:
        issues = dict(sorted(issues.items(), key=lambda kv: (bool(group(kv[1], started)), kv[1]["last"]))[-KEPT:])
    st["events"] = (st["events"] + sorted(events.values(), key=lambda e: e["n"]))[-EVENTS_KEPT:]
    st.update(host=host or st["host"], recorded=watched, act=act, issues=issues, more=more)


def cycle(data, memo):
    """One poll. One that fails changes only since when and why. `memo`, kept between polls: when to read what again."""
    st = read_state(data)
    st["problem"] = None if shutil.which(binary()) else "sentry"
    if st["problem"]:
        return write(data, "state.json", st)
    started = time.time()
    try:
        lists(data, st, memo)
        write(data, "state.json", st)  # the projects are there to choose from, however the rest goes
        poll(data, st, memo, started)
    except Exception as e:  # no exception text: it may hold what Sentry said
        st = {**read_state(data), "problem": None}
        st.update(since=st["since"] or iso(started), why="login" if getattr(e, "login", False) else "error")
        return write(data, "state.json", st)
    st.update(last=iso(started), since=None, why=None)
    write(data, "state.json", st)


def summary(st, chosen):
    """The Plugins page's line."""
    if st["problem"]:
        return "sentry not found: install it and run `sentry auth login`."
    if st["why"] == "login":
        return "Not logged in: run `sentry auth login`."
    if st["why"]:
        return "Sentry is not answering; trying again."
    return f"Watching {len(chosen)} project{'' if len(chosen) == 1 else 's'}." if chosen else "Choose projects in the settings."


def stamp(data):
    try:
        return os.stat(os.path.join(data, "choice.json")).st_mtime_ns
    except OSError:
        return 0


def watch(data):
    memo, told = {}, None
    while True:
        before = stamp(data)
        try:
            cycle(data, memo)
            line = summary(read_state(data), choice(data))
        except Exception as e:
            line = f"The poll failed ({type(e).__name__}); trying again."
        if line != told:
            say(line)
            told = line
        for _ in range(POLL):  # a new choice is not left waiting
            if stamp(data) != before:
                time.sleep(SETTLE * UNIT)
                break
            time.sleep(UNIT)


def run():
    data = json.loads(sys.stdin.buffer.readline())["data"]
    threading.Thread(target=watch, args=(data,), daemon=True).start()
    sys.stdin.buffer.read()  # its end: stop
    p = child
    if p:
        with contextlib.suppress(OSError):
            p.kill()
    os._exit(0)  # now: the poll must not save the sentry we killed as Sentry not answering


@contextlib.contextmanager
def marks(data):
    """marks.json, saved on the way out; one call at a time."""
    with open(os.path.join(data, "marks.lock"), "a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        m = read(data, "marks.json", {"announced": 0, "seen": {}, "told": [], "many": 0.0})
        yield m
        write(data, "marks.json", m)


def view(data, args=None):
    """`state`: what the page draws (README.md has the fields)."""
    st, chosen, seen = read_state(data), choice(data), read(data, "marks.json", {"seen": {}})["seen"]
    now = time.time()
    rows = {g: [] for g in GROUPS}
    for key, rec in st["issues"].items():
        where = group(rec, now) if rec["project"] in chosen else None
        if not where:
            continue
        came = rec["came"] if rec["came"] and now - rec["came"]["at"] < CAME_FOR else None
        unread = rec["news"] > seen.get(key, 0)
        rows[where].append({"id": key, "group": where, "short": rec["short"], "title": rec["title"], "project": rec["slug"],
                            "url": rec["url"], "level": rec["level"], "unhandled": rec["unhandled"], "events": rec["events"],
                            "users": rec["users"], "first": iso(rec["first"]), "last": iso(rec["last"]), "assignee": rec["assignee"],
                            "new": now - rec["first"] < NEW_FOR, "came": came and {"at": iso(came["at"]), "release": came["release"]},
                            "unread": unread, "newest": rec["news"] if unread else 0})
    groups = {g: {"count": min(len(r), ROWS), "more": len(r) > ROWS or bool(st["more"].get("mine" if g == "assigned" else g))}
              for g, r in rows.items()}
    known = {p["id"] for p in st["projects"]}
    projects = [{**p, "chosen": p["id"] in chosen, "gone": False} for p in st["projects"]]
    if known:
        projects += [{"id": k, "org": k.split("/")[0], "slug": v["slug"], "name": v["slug"], "member": False, "chosen": True,
                      "gone": True} for k, v in chosen.items() if k not in known]
    return {"problem": st["problem"] or ("login" if st["why"] == "login" else None if chosen else "choose"), "ok": st["why"] is None,
            "since": st["since"], "last": st["last"], "host": st["host"], "projects": projects, "groups": groups,
            "rows": [r for g in GROUPS for r in sorted(rows[g], key=lambda r: r["last"] or "", reverse=True)[:ROWS]]}


def events(data, args=None):
    """`events`: what no page was given yet, handed out once; many at once come as one (design/plugins/SENTRY.md, 5)."""
    out = {"events": [], "many": None}
    with marks(data) as m:
        st, chosen, now = read_state(data), choice(data), time.time()
        done = m["announced"] if m["announced"] <= st["next"] else 0  # state.json started anew
        new = [e for e in st["events"] if e["n"] > done and now - e["at"] < EVENTS_AGE
               and e["project"] in chosen and e["at"] >= chosen[e["project"]]["at"]]  # not one from before it was ticked again
        m["told"] = [t for t in m["told"] if 0 <= now - t[0] < STORM]  # [when, how many] were handed out
        if not new:
            return out
        if len(new) > EVENTS_AT_ONCE or sum(t[1] for t in m["told"]) > EVENTS_AT_ONCE:
            if 0 <= now - m["many"] < STORM:  # they are gathered for the next one
                return out
            projects = {}
            for e in new:
                projects[e["slug"]] = projects.get(e["slug"], 0) + 1
            out["many"] = {"new": sum(e["kind"] == "new" for e in new), "came": sum(e["kind"] == "came" for e in new),
                           "projects": sorted(projects.items(), key=lambda kv: (-kv[1], kv[0]))[:10]}
            m["many"] = now
        else:
            out["events"] = [{k: e[k] for k in ("kind", "id", "short", "title", "url")} | {"project": e["slug"]} for e in new]
        m["told"].append([now, len(new)])
        m["announced"] = new[-1]["n"]
    return out


def seen(data, shown):
    """`seen`: the list was opened. `shown` is {row id: its `newest`}; only that is marked, and never moved back."""
    with marks(data) as m:
        kept = read_state(data)["issues"]  # the rest is forgotten
        ids = lambda d: {k: i for k, i in d.items() if k in kept and type(i) is int} if isinstance(d, dict) else {}
        old, shown = ids(m["seen"]), ids(shown)
        m["seen"] = {k: max(old.get(k, 0), shown.get(k, 0)) for k in {*old, *shown}}
    return {}


def choose(data, args):
    """`choose`: {projects: [ids]}, all that are ticked now. One ticked before keeps the time it was ticked at."""
    wanted = args.get("projects") if isinstance(args, dict) else None
    if not isinstance(wanted, list):
        sys.exit("choose takes {projects: [...]}")
    with open(os.path.join(data, "choice.lock"), "a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        old, known = choice(data), {p["id"]: p["slug"] for p in read_state(data)["projects"]}
        write(data, "choice.json", {"projects": {k: old.get(k) or {"slug": known[k], "at": time.time()} for k in wanted
                                                 if isinstance(k, str) and (k in old or k in known)}})
    return view(data)


def main():
    call = sys.argv[1] if len(sys.argv) > 1 else ""
    if call == "run":
        return run()
    calls = {"state": view, "events": events, "seen": seen, "choose": choose}
    if call not in calls:
        sys.exit("usage: server.py run|state|events|seen|choose")
    request = json.loads(sys.stdin.readline())
    data = request.get("data")
    if not data:
        sys.exit("the plugin's data folder can't be made")
    print(json.dumps(calls[call](data, request.get("args"))))


if __name__ == "__main__":
    main()
