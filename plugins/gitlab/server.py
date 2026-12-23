#!/usr/bin/env python3
"""GitLab: `run` is a program that stays and polls every GitLab host glab knows, with GETs only; `state`, `events`, `seen` and
`titles` are the page's calls. The login stays inside glab: no token is read, glab's stderr is dropped, and no comment or
description is kept. state.json is written by `run` only, marks.json and titles.json by the calls only. stderr lines of `run` are what the Plugins page shows;
the end of its stdin means stop. Imports nothing from coteam."""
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
import urllib.parse
from datetime import datetime, timezone

POLL = 120  # seconds from the end of one poll to the next
HOSTS_FOR = 3600  # seconds glab's list of hosts is kept
TIMEOUT = 20  # seconds for one glab call
EVENTS_KEPT, EVENTS_AGE, EVENTS_AT_ONCE = 50, 3600, 3
GONE_KEPT = 200  # per host, the merge requests in neither list that are still remembered
TITLES_AT_ONCE, TITLES_KEPT, IIDS = 100, 2000, 50  # titles: references a call, references kept, numbers a glab call (100 gave a 502)
CALLS, CALLS_IN = 60, 600  # titles: glab calls in that many seconds
TITLES_TIMEOUT, TITLES_TIME = 10, 30  # seconds for one glab call of `titles` and for all of one call's (plugin.json gives it 45)
OPEN_FOR, DONE_FOR, MISSING_FOR = 900, 86400, 3600  # seconds a title read for an open, a finished and a missing one is good
# host/group/project!number as a chat's text names it: what passes goes into a glab address
REF = re.compile(r"([^/]+)/([A-Za-z0-9_.-]+(?:/[A-Za-z0-9_.-]+)+)!([1-9][0-9]{0,6})")
# what `titles` answers of a row of `state`
OWN = ("title", "draft", "author", "mine", "pipeline", "jobs", "conflict", "ready", "approvals", "review", "approved_by_me", "comments")
RUNNING = ("created", "waiting_for_resource", "preparing", "waiting_for_callback", "pending", "running", "scheduled", "canceling")
UNSURE = (None, "unchecked", "checking", "preparing")  # GitLab has not looked yet: says nothing about a conflict
WANTED = ("unreviewed", "unapproved", "review_started")  # my state as a reviewer: it is still for me to do
# shortcut: the first 100 of each list are watched, page through them if anyone has more open
MINE = "merge_requests?scope=created_by_me&state=opened&per_page=100"
REVIEW = "merge_requests?scope=all&reviewer_username={}&state=opened&per_page=100"
try:
    UNIT = min(1.0, float(os.environ.get("COTEAM_RUN_SECOND") or 1))  # the supervisor's second, short in the tests
except ValueError:
    UNIT = 1.0
child = None  # the glab running now


class Failed(Exception):
    """A glab call that didn't work; code: the HTTP status GitLab gave, 0 if there is none."""

    def __init__(self, code=0):
        super().__init__(code)
        self.code = code


def now():
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def say(line):
    print(line, file=sys.stderr, flush=True)


def binary():
    return os.environ.get("COTEAM_GLAB") or "glab"


def glab(*args, timeout=None):
    """(exit code, stdout, stderr) of one glab call, which never gets our stdin."""
    global child
    with subprocess.Popen([binary(), *args], stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.PIPE) as p:
        child = p
        try:
            out, err = p.communicate(timeout=timeout or TIMEOUT)
        except BaseException:
            p.kill()
            raise
    return p.returncode, out, err


def api(host, path, timeout=None):
    """A GET, the only kind of call made. `path` holds nothing from outside but numbers, a checked user name and, for `titles`,
    a checked and encoded project path."""
    code, out, _ = glab("api", "--hostname", host, path, timeout=timeout)
    if not code:
        return json.loads(out)
    try:
        status = int(str(json.loads(out)["message"])[:3])
    except (ValueError, KeyError, TypeError):
        status = 0
    raise Failed(status)


def maybe(host, path):
    """None where this one thing may not be read, so that one odd project doesn't stop the whole host."""
    try:
        return api(host, path)
    except Failed as e:
        if e.code in (403, 404):
            return None
        raise


def hosts():
    """(exit code, the hosts glab knows): in `glab auth status` each is a line of its own with the details indented under it."""
    code, out, err = glab("auth", "status", timeout=3 * TIMEOUT)  # it asks every host: one that doesn't answer takes long
    lines = (out + b"\n" + err).decode("utf-8", "replace").splitlines()
    return code, [a for a, b in zip(lines, lines[1:]) if b.startswith(" ") and re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9.-]*(:\d+)?", a)]


def items(v):
    """A list answer; anything else must fail the poll, not count as an empty list."""
    if not isinstance(v, list):
        raise Failed()
    return v


def number(v):
    if type(v) is not int or v < 0:
        raise Failed()
    return v


def clean(v, most):
    """A text of GitLab's (anyone may have written it) as one printable line."""
    return "".join(c for c in v if c.isprintable())[:most] if isinstance(v, str) else ""


def shown(pipeline):
    status = pipeline.get("status")
    if status == "success":
        return "warnings" if (pipeline.get("detailed_status") or {}).get("group") == "success-with-warnings" else "passed"
    return "failed" if status == "failed" else "running" if status in RUNNING else None


def look(host, me, old):
    """One host's open merge requests -> (rows, what to remember of each, events). `old`: what was remembered last."""
    lists = [(True, items(api(host, MINE))), (False, items(api(host, REVIEW.format(me))))]
    rows, mrs, events = [], {}, []
    for mine, answer in lists:
        for m in answer:
            project_id, iid = number(m["project_id"]), number(m["iid"])
            key = f"{project_id}!{iid}"
            if key in mrs:  # my own, with me as its reviewer too
                continue
            was, base = old.get(key) or {}, f"projects/{project_id}/merge_requests/{iid}"
            one = maybe(host, base)
            if one is None:
                if was:
                    mrs[key] = was
                continue
            head = one.get("head_pipeline") or {}
            pipeline = [number(head["id"]), clean(head.get("status"), 40)] if head else None
            state, jobs = shown(head), []
            if state == "failed":
                jobs = was.get("jobs", [])
                if pipeline != was.get("pipeline"):  # once per failure
                    where = number(head.get("project_id", project_id))  # a fork's pipeline runs in the fork
                    got = maybe(host, f"projects/{where}/pipelines/{pipeline[0]}/jobs?scope[]=failed&per_page=100")
                    jobs = [clean(j["name"], 100) for j in items([] if got is None else got) if not j["allow_failure"]][:10]
            status = one.get("detailed_merge_status")
            conflict = was.get("conflict", False) if status in UNSURE else status == "conflict"
            draft, updated = bool(m["draft"]), clean(m["updated_at"], 40)
            url = clean(m.get("web_url"), 500)
            what = {"key": f"{host}/{key}", "host": host, "number": iid, "title": clean(m["title"], 300),
                    "project": clean((m.get("references") or {}).get("full"), 300).rsplit("!", 1)[0],
                    "url": url if url.startswith(f"https://{host}/") else None}

            def event(kind, **more):
                events.append({"kind": kind, **what, **more})

            rec = {"updated_at": was.get("updated_at"), "pipeline": pipeline, "jobs": jobs, "conflict": conflict}
            approvals, mine_state = was.get("approvals", 0), was.get("state")
            note, others = was.get("note", 0), was.get("others", [])
            if updated != was.get("updated_at"):
                got = maybe(host, base + ("/approvals" if mine else "/reviewers"))
                complete = got is not None
                if complete:
                    if mine:
                        approvals = len(got["approved_by"])
                    else:
                        mine_state = next((clean(r.get("state"), 40) for r in items(got) if r["user"]["username"] == me), None)
                if mine and number(m["user_notes_count"]):  # not only when the count grew: one deleted and one added leave it as it was
                    # shortcut: of more than 100 new notes at once (GitLab's own included) the older are missed, page through them if that happens
                    got = maybe(host, base + "/notes?sort=desc&per_page=100")  # their text is not kept
                    if got is None:
                        complete = False
                    else:
                        new = sorted(number(n["id"]) for n in items(got) if not n["system"] and n["author"]["username"] != me and n["id"] > note)
                        if new:
                            note, others = new[-1], (others + new)[-100:]
                            event("comment", count=len(new))
                if complete:  # else it is all asked again at the next poll, so that nothing is lost
                    rec["updated_at"] = updated
            if mine:
                rec.update(note=note, others=others, approvals=approvals)
                if state == "failed" and pipeline != was.get("pipeline"):
                    event("pipeline", jobs=jobs)
                if conflict and not was.get("conflict"):
                    event("conflict")
            else:
                rec.update(state=mine_state, review=mine_state in WANTED and not draft)  # a draft is announced once it is none
                if rec["review"] and not was.get("review"):
                    event("review")
            mrs[key] = rec
            author = m.get("author") or {}
            rows.append({**what, "mine": mine, "author": None if mine else clean(author.get("name") or author.get("username"), 100),
                         "draft": draft, "pipeline": state, "jobs": jobs, "conflict": conflict,
                         "ready": status == "mergeable" and not draft, "approvals": approvals if mine else 0,
                         "review": not mine and mine_state in WANTED, "approved_by_me": not mine and mine_state == "approved"})
    # one in neither list is still remembered, so that its return doesn't announce it all again; a review asked anew is news
    gone = [(k, {**v, "review": False}) for k, v in old.items() if k not in mrs]
    return rows, {**dict(gone[-GONE_KEPT:]), **mrs}, events


def poll_host(st, host, users):
    """A poll of one host into `st`; one that fails changes only since when and why."""
    h = st["hosts"].setdefault(host, {"last": None, "since": None, "why": None, "rows": [], "mrs": {}})
    try:
        if host not in users:
            me = api(host, "user")["username"]
            if not re.fullmatch(r"[\w.-]+", me):
                raise Failed()
            users[host] = me
        rows, mrs, events = look(host, users[host], h["mrs"])
    except Exception as e:
        code = getattr(e, "code", 0)
        if code == 401:
            users.pop(host, None)
        h.update(since=h["since"] or now(), why="login" if code == 401 else "error")
        return
    if h["last"] is None:  # a host's first answer is only remembered
        events = []
        for rec in mrs.values():
            rec["others"] = []
    for e in events:
        st["next"] += 1
        st["events"].append({"id": st["next"], "ts": now(), **e})
    del st["events"][:-EVENTS_KEPT]
    h.update(last=now(), since=None, why=None, rows=rows, mrs=mrs)


def read(data, name, empty):
    """A file of ours; a damaged one counts as none."""
    try:
        with open(os.path.join(data, name)) as f:
            saved = json.load(f)
        # a value of another type than the empty one (for the two that start as null: the type they get) counts as missing
        also = {"problem": str, "listed": list}
        return {k: got if type(got) in (type(v), also.get(k)) else v for k, v in empty.items() for got in [saved.get(k, v)]}
    except (OSError, ValueError, AttributeError):
        return empty


def write(data, name, value):
    path = os.path.join(data, name)
    with open(path + ".tmp", "w") as f:
        json.dump(value, f)
    os.replace(path + ".tmp", path)


def read_state(data):
    return read(data, "state.json", {"problem": None, "listed": None, "hosts": {}, "events": [], "next": 0})


def cycle(data, memo):
    """One poll of every host, saved after each one. `memo`, kept between polls: when to list the hosts again, my name on each."""
    st = read_state(data)
    st["problem"] = None if shutil.which(binary()) else "glab"
    if st["problem"]:
        return write(data, "state.json", st)
    if time.monotonic() >= memo.get("due", 0):
        try:
            code, found = hosts()
            if found or not code:
                st["listed"] = found
                memo.update(due=time.monotonic() + HOSTS_FOR, users={})
            else:  # glab failed without naming a host: the list as it was (logged out for real, each host answers 401), asked again
                st["listed"] = st["listed"] or []
        except (OSError, subprocess.SubprocessError):
            pass  # the list as it was, asked again at the next poll
    write(data, "state.json", st)
    for host in st["listed"] or []:
        poll_host(st, host, memo.setdefault("users", {}))
        write(data, "state.json", st)


def summary(st):
    """The Plugins page's line."""
    if st["problem"]:
        return "glab not found: install it and run `glab auth login`."
    if st["listed"] is None:
        return "`glab auth status` did not answer; trying again."
    words = {None: "ok", "login": "not logged in", "error": "not answering"}
    return ", ".join(f"{h}: {words[st['hosts'][h]['why']]}" for h in st["listed"] if h in st["hosts"]) or "No GitLab host: run `glab auth login`."


def watch(data):
    memo, told = {}, None
    while True:
        try:
            cycle(data, memo)
            line = summary(read_state(data))
        except Exception as e:  # no exception text: it may hold what GitLab said
            line = f"The poll failed ({type(e).__name__}); trying again."
        if line != told:
            say(line)
            told = line
        time.sleep(POLL * UNIT)


def run():
    data = json.loads(sys.stdin.buffer.readline())["data"]
    threading.Thread(target=watch, args=(data,), daemon=True).start()
    sys.stdin.buffer.read()  # its end: stop
    p = child
    if p:
        with contextlib.suppress(OSError):
            p.kill()
    os._exit(0)  # now: the poll must not save the glab we killed as a host that isn't answering


@contextlib.contextmanager
def marks(data):
    """marks.json, saved on the way out; one call at a time."""
    with open(os.path.join(data, "marks.lock"), "a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        m = read(data, "marks.json", {"announced": 0, "seen": {}})
        yield m
        write(data, "marks.json", m)


def view(data):
    """`state`: what the page draws (README.md has the fields)."""
    st, seen = read_state(data), read(data, "marks.json", {"seen": {}})["seen"]
    listed = st["listed"]
    hosts_out, rows = [], []
    for name in listed or []:
        h = st["hosts"].get(name)
        if not h or not (h["last"] or h["why"] == "error"):  # not asked yet, or never logged in there
            continue
        hosts_out.append({"host": name, "ok": h["why"] is None, "why": h["why"], "since": h["since"], "last": h["last"]})
        for r in h["rows"]:
            rec = h["mrs"].get(r["key"].split("/", 1)[1]) or {}
            new = [i for i in rec.get("others", []) if i > seen.get(r["key"], 0)]
            rows.append({**r, "comments": len(new), "newest": max(new, default=0)})
    logged_out = listed is not None and all((st["hosts"].get(h) or {}).get("why") == "login" for h in listed)
    return {"problem": st["problem"] or ("login" if logged_out else None), "hosts": hosts_out, "rows": rows}


def events(data):
    """`events`: what no page was given yet, handed out once."""
    with marks(data) as m:
        st = read_state(data)
        after = m["announced"] if m["announced"] <= st["next"] else 0  # state.json started anew
        new = [e for e in st["events"] if e["id"] > after]
        m["announced"] = new[-1]["id"] if new else after
    fresh = [e for e in new if time.time() - datetime.fromisoformat(e["ts"]).timestamp() < EVENTS_AGE]
    return {"events": fresh[:EVENTS_AT_ONCE], "more": len(fresh[EVENTS_AT_ONCE:])}


def seen(data, shown):
    """`seen`: the list was opened. `shown` is {row key: newest comment id it showed}; only that is marked, and never moved back."""
    shown = shown if isinstance(shown, dict) else {}
    with marks(data) as m:
        old = m["seen"] if isinstance(m["seen"], dict) else {}
        kept = {f"{host}/{key}" for host, h in read_state(data)["hosts"].items() for key in h["mrs"]}  # the rest is forgotten
        ids = lambda d: {k: i for k, i in d.items() if k in kept and type(i) is int}
        old, shown = ids(old), ids(shown)
        m["seen"] = {k: max(old.get(k, 0), shown.get(k, 0)) for k in {*old, *shown}}
    return {}


def list_titles(host, path, numbers, timeout):
    """{number: what is shown of it} of those asked for that exist; None where GitLab didn't answer, which says nothing about any.
    A timeout is raised."""
    address = f"projects/{urllib.parse.quote(path, safe='')}/merge_requests?state=all&per_page=100"
    try:
        found = items(api(host, address + "".join(f"&iids[]={n}" for n in numbers), timeout))
        return {number(m["iid"]): {"title": clean(m["title"], 300), "state": clean(m["state"], 20), "draft": bool(m["draft"]),
                                   "author": clean(m["author"].get("name") or m["author"].get("username"), 100)} for m in found}
    except Failed as e:
        return {} if e.code == 404 else None  # no such project, or not one for you
    except (OSError, ValueError, KeyError, TypeError, AttributeError):  # also an item of another shape
        return None


def fresh(entry):
    good = MISSING_FOR if entry.get("found") is False else DONE_FOR if entry.get("state") in ("merged", "closed") else OPEN_FOR
    return 0 <= time.time() - entry["read"] < good


def save_titles(data, cache, calls):
    newest = sorted(cache.items(), key=lambda kv: kv[1]["read"])[-TITLES_KEPT:]  # the ones read longest ago go
    write(data, "titles.json", {"refs": dict(newest), "calls": calls})


def titles(data, args):
    """`titles`: {reference: what is shown of it | false, not there for you | null, not read} for the references a chat names. Your
    open ones come from state.json, the others from titles.json, which only this call writes, else one list per project."""
    started = time.monotonic()
    refs = args.get("refs") if isinstance(args, dict) else None
    if not isinstance(refs, list):
        sys.exit("titles takes {refs: [...]}")
    st = read_state(data)
    hosts_in = {h for h in st["listed"] or [] if (st["hosts"].get(h) or {}).get("last")}  # logged in: it has answered a poll
    wanted = {}  # reference -> (host, path, number)
    for ref in refs:
        m = REF.fullmatch(ref) if isinstance(ref, str) else None
        # no "." or ".." part: an address must not climb out of its project
        if m and m[1] in hosts_in and len(m[2]) <= 255 and all(part.strip(".") for part in m[2].split("/")):
            wanted[ref] = (m[1], m[2], int(m[3]))
            if len(wanted) == TITLES_AT_ONCE:
                break
    mine = {f"{r['host']}/{r['project']}!{r['number']}": {"state": "opened", **{k: r[k] for k in OWN}} for r in view(data)["rows"]}
    with open(os.path.join(data, "titles.lock"), "a") as lock:  # core runs one such call at a time; this is for two servers
        fcntl.flock(lock, fcntl.LOCK_EX)
        f = read(data, "titles.json", {"refs": {}, "calls": []})
        cache = {k: v for k, v in f["refs"].items() if isinstance(v, dict) and type(v.get("read")) is float}
        calls = [t for t in f["calls"] if type(t) is float and 0 <= time.time() - t < CALLS_IN]
        ask = {}  # (host, path) -> {number: reference}
        for ref, (host, path, n) in wanted.items():
            if ref not in mine and not (ref in cache and fresh(cache[ref])) and not st["hosts"][host]["why"] and not st["problem"]:
                ask.setdefault((host, path), {})[n] = ref
        slow = set()  # hosts that let a list time out: their other projects wait, so that other hosts get their turn
        for (host, path), by_number in ask.items():
            for i in range(0, len(by_number), IIDS):
                left = started + TITLES_TIME - time.monotonic()
                if left < 1 or len(calls) >= CALLS or host in slow:  # not read now, and asked another time
                    break
                numbers = list(by_number)[i:i + IIDS]
                calls.append(time.time())
                save_titles(data, cache, calls)  # counted before it is made: one that is killed counts too
                try:
                    found = list_titles(host, path, numbers, min(TITLES_TIMEOUT, left))
                except subprocess.TimeoutExpired:
                    slow.add(host)
                    continue
                if found is not None:
                    cache.update((by_number[n], {**found.get(n, {"found": False}), "read": time.time()}) for n in numbers)
                    save_titles(data, cache, calls)
    out = {}
    for ref in wanted:  # what could not be read again is given as it was
        entry = cache.get(ref)
        out[ref] = mine.get(ref) or (None if entry is None else False if entry.get("found") is False else
                                     {k: v for k, v in entry.items() if k != "read"})
    return out


def main():
    call = sys.argv[1] if len(sys.argv) > 1 else ""
    if call == "run":
        return run()
    calls = {"state": view, "events": events, "seen": seen, "titles": titles}
    if call not in calls:
        sys.exit("usage: server.py run|state|events|seen|titles")
    request = json.loads(sys.stdin.readline())
    data = request.get("data")
    if not data:
        sys.exit("the plugin's data folder can't be made")
    print(json.dumps(calls[call](data, request.get("args")) if call in ("seen", "titles") else calls[call](data)))


if __name__ == "__main__":
    main()
