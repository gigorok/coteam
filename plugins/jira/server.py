#!/usr/bin/env python3
"""Jira: `run` is a program that stays and polls the open tickets assigned to you through `acli`; `state`, `events`, `seen`,
`describe` and `titles` are the page's calls. It runs `acli jira auth status`, `project list`, `workitem search` and `workitem
view`, nothing else: nothing is written to Jira. The login stays inside acli, and only named fields of an answer are taken: no
email (acli puts it in the status and in every person), comment or description is kept. state.json is written by `run` only,
marks.json and titles.json by the calls only.
stderr lines of `run` are what the Plugins page shows; the end of its stdin means stop. Imports nothing from coteam."""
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
TIMEOUT = 20  # seconds for one acli call
EVENTS_KEPT, EVENTS_AGE, EVENTS_AT_ONCE = 50, 3600, 3
NEWS_KEPT = 20  # per ticket
GONE_KEPT = 200  # tickets no longer in the list that are still remembered
CUT = 1500  # characters of a description that go to "Give to…"
PROJECTS_FOR = 6 * 3600  # seconds the list of projects is good
TITLES_AT_ONCE, TITLES_KEPT, SEARCHES, SEARCHES_IN = 100, 2000, 30, 600  # titles: keys a call, keys kept, searches in that many seconds
OPEN_FOR, DONE_FOR, MISSING_FOR = 900, 86400, 3600  # seconds a title read for an open, a done and a missing ticket is good
NONE_FOUND = b"issue does not exist or you do not have permission to see it"  # acli, when no key of a search exists for you
# shortcut: the first 100 tickets are watched, page through them if anyone has more open
MINE = "assignee = currentUser() AND statusCategory != Done"
FIELDS = "key,summary,status,priority,issuetype,assignee,creator"
KEY = re.compile(r"[A-Z][A-Z0-9_]+-[0-9]+")  # nothing else of Jira's goes into a command, JQL or a link
PROJECT = re.compile(r"[A-Z][A-Z0-9_]+")
ASKED = re.compile(r"[A-Z][A-Z0-9_]{1,9}-[1-9][0-9]{0,6}")  # what `titles` searches for: a number Jira can't read would fail them all
ANSI = re.compile(r"\x1b\[[0-9;]*m")
JSON_AT = re.compile(r"^[\[{]", re.M)  # where acli's JSON begins: it may say something first (a new version)
INLINE = ("text", "hardBreak", "mention", "emoji", "inlineCard", "status", "date")
LISTS = ("bulletList", "orderedList", "taskList", "decisionList")
try:
    UNIT = min(1.0, float(os.environ.get("COTEAM_RUN_SECOND") or 1))  # the supervisor's second, short in the tests
except ValueError:
    UNIT = 1.0
child = None  # the acli running now
projects_at = 0.0  # when this program last listed the projects; 0: not yet


class Failed(Exception):
    """An acli call that didn't work; login: acli says it isn't logged in; none: no key asked for exists for you."""

    def __init__(self, login=False, none=False):
        super().__init__(login, none)
        self.login, self.none = login, none


def now():
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def say(line):
    print(line, file=sys.stderr, flush=True)


def binary():
    return os.environ.get("COTEAM_ACLI") or "acli"


def acli(*args):
    """(stdout, stderr) of one `acli jira` call, which never gets our stdin. Its error text only says whether it is the login or
    "no such ticket": a dead network reads "failed to parse JQL", so everything else is "not answering"."""
    global child
    with subprocess.Popen([binary(), "jira", *args], stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.PIPE) as p:
        child = p
        try:
            out, err = p.communicate(timeout=TIMEOUT)
        except BaseException:
            p.kill()
            raise
    if p.returncode:
        raise Failed(b"unauthorized" in err.lower(), NONE_FOUND in (out + err).lower())
    return tuple(ANSI.sub("", x.decode("utf-8", "replace")) for x in (out, err))


def answer(out):
    at = JSON_AT.search(out)
    if not at:
        raise Failed()
    return json.JSONDecoder().raw_decode(out, at.start())[0]


def search(jql, fields, listing=False):
    out = acli("workitem", "search", "--jql", jql, "--fields", fields, "--limit", "100", "--json")[0]
    if not JSON_AT.search(out) and not (listing and out.strip()):  # none found: said in words or not at all; not so for the list itself
        return []
    got = answer(out)
    if not isinstance(got, list):
        raise Failed()
    return got


def keys_of(jql):
    """The keys a search finds. Asked for with the status: acli 1.3.14 answers null for each item when the key is the only field."""
    return {i["key"] for i in search(jql, "key,status") if isinstance(i, dict) and KEY.fullmatch(str(i.get("key")))}


def view_of(key, fields):
    return answer(acli("workitem", "view", key, "--fields", fields, "--json")[0])["fields"]


def site_of():
    """The `Site:` line of `auth status`; the rest of it (the email) is dropped."""
    found = re.search(r"^\s*Site:\s*(?:https://)?([A-Za-z0-9.-]+)/?\s*$", "\n".join(acli("auth", "status")), re.M)
    if not found:
        raise Failed()
    return found[1]


def projects_of():
    """The keys of the projects you can see."""
    got = answer(acli("project", "list", "--json", "--paginate")[0])
    return sorted({i["key"] for i in got if isinstance(i, dict) and PROJECT.fullmatch(str(i.get("key")))})


def clean(v, most):
    """A text of Jira's (anyone may have written it) as one printable line."""
    return "".join(c for c in v if c.isprintable())[:most] if isinstance(v, str) else ""


def named(fields, what, key="name"):
    v = fields.get(what)
    return v.get(key) if isinstance(v, dict) else None


def after(created, when):
    """Whether a comment of that time was made after `when`; a time we can't read counts as before."""
    try:
        return datetime.strptime(created, "%Y-%m-%dT%H:%M:%S.%f%z").timestamp() > when
    except (ValueError, TypeError, OverflowError):
        return False


def ticket(f):
    """What is shown of a ticket, from an answer's fields."""
    status = f.get("status") or {}
    return {"title": clean(f.get("summary"), 300), "status": clean(status.get("name"), 100),
            "category": clean((status.get("statusCategory") or {}).get("key"), 20), "priority": clean(named(f, "priority"), 40),
            "type": clean(named(f, "issuetype"), 40)}


def comments(key, rec, me):
    """(how many new comments others wrote, whether there may be more that acli left out); `rec` remembers the highest id."""
    got = view_of(key, "comment,updated")["comment"]
    top, new, highest = rec.get("comment"), 0, rec.get("comment") or 0
    for c in got["comments"]:
        cid = int(c["id"])
        highest = max(highest, cid)
        is_new = cid > top if top is not None else after(c.get("created"), rec["first"])  # never viewed: only what came since we saw it
        new += is_new and named(c, "author", "accountId") != me
    total = got.get("total")
    total = total if type(total) is int else len(got["comments"])
    more = not new and total > len(got["comments"]) and total > rec.get("total", total)
    rec.update(comment=highest, total=total)
    return new, more


def look(st, site, started):
    """The open tickets -> (rows, what to remember of each, changes). A change is (key, kind, value, the event or None)."""
    listed = [i for i in search(f"{MINE} ORDER BY updated DESC", FIELDS, True) if KEY.fullmatch(str(i.get("key")))]
    first = st["last"] is None
    old, here = st["recs"], {r["key"] for r in st["rows"]}
    rows, recs, made_by, me = [], {}, {}, None
    for item in listed:
        key, f = item["key"], item["fields"]
        status = f.get("status") or {}
        rows.append({"key": key, "url": f"https://{site}/browse/{key}", **ticket(f)})
        recs[key] = {**(old.get(key) or {"first": started, "news": []}), "status": clean(str(status.get("id")), 20), "name": rows[-1]["status"]}
        made_by[key] = named(f, "creator", "accountId")
        me = me or named(f, "assignee", "accountId")
    new = [k for k in recs if k not in old]
    back = [k for k in recs if k in old and k not in here]
    moved = [k for k in recs if k in here and old[k]["status"] != recs[k]["status"]]
    mine, reassigned, updated = set(), set(), set()
    if not first:
        # since the last good poll, and a margin that stays also where the clock was set back
        minutes = max(0, int((started - datetime.fromisoformat(st["last"]).timestamp()) // 60)) + 2
        since = f"AFTER -{minutes}m"
        if new or back or moved:  # who did it: what you did yourself is not news
            mine = keys_of(f"key in ({','.join(new + back + moved)}) AND (status CHANGED BY currentUser() {since}"
                           f" OR assignee CHANGED BY currentUser() {since})")
            ask = [k for k in back + [k for k in new if made_by[k] == me] if k not in mine]
            if ask:
                reassigned = keys_of(f"key in ({','.join(ask)}) AND assignee CHANGED {since}")
        updated = keys_of(f"{MINE} AND updated >= -{minutes}m ORDER BY updated DESC")
    changes, slow = [], 0
    # `pending` of one whose view timed out is the number of the poll that last tried it: those go after the others, the longest
    # waiting first, so that they never keep the others waiting, nor one another
    waited = lambda key: p if type(p := recs[key].get("pending")) is int else 0
    turn = 1 + max(map(waited, recs), default=0)
    for r in sorted(rows, key=lambda r: waited(r["key"])):
        key, rec = r["key"], recs[r["key"]]

        def change(kind, value=None, announce=True, **more):
            event = {"key": key, "title": r["title"], "url": r["url"], "status": r["status"], **more}
            changes.append((key, kind, value, event if announce else None))

        if not first:
            was = old.get(key)
            if key in mine:
                pass
            elif not was:
                if made_by[key] != me or key in reassigned:  # one you made for yourself is no news
                    change("assigned")
            elif key not in here and key in reassigned:
                change("assigned")
            elif was["status"] != rec["status"]:  # also one that was done and is open again
                change("status", was["name"])
        if not first and key in old and (key in updated or rec.get("pending")):
            if slow >= 2:  # each may take TIMEOUT: the rest waits for the next poll
                rec["pending"] = rec.get("pending") or True
                continue
            try:
                count, more = comments(key, rec, me)
                rec.pop("pending", None)
                if count:
                    change("comment", count, count=count)
                elif more:
                    change("activity", announce=False)
            except (Failed, KeyError, TypeError, ValueError, AttributeError, subprocess.TimeoutExpired) as e:
                if getattr(e, "login", False):
                    raise
                late = isinstance(e, subprocess.TimeoutExpired)
                slow += late
                rec["pending"] = turn if late else True  # this one only: asked again at the next poll, so that no comment is lost
    # one no longer listed leaves silently, and is still remembered, so that its return is not taken for a new one
    gone = [(k, v) for k, v in old.items() if k not in recs]
    return rows, {**dict(gone[-GONE_KEPT:]), **recs}, changes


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
    return read(data, "state.json", {"problem": None, "site": None, "why": None, "since": None, "last": None, "rows": [], "recs": {},
                                     "events": [], "next": 0, "projects": []})


def cycle(data):
    """One poll. One that fails changes only since when and why."""
    global projects_at
    st = read_state(data)
    st["problem"] = None if shutil.which(binary()) else "acli"
    if st["problem"]:
        return write(data, "state.json", st)
    started = time.time()
    try:
        site = site_of()  # at every poll: acli may have been logged in elsewhere since
        if st["site"] not in (None, site):  # another Jira: its keys say nothing about the old one's
            st.update(last=None, rows=[], recs={}, events=[], projects=[])
            projects_at = 0.0
        st["site"] = site
        rows, recs, changes = look(st, st["site"], started)
    except Exception as e:  # no exception text: it may hold what Jira said
        login = getattr(e, "login", False)
        st.update(since=st["since"] or now(), why="login" if login else "error")
        return write(data, "state.json", st)
    for key, kind, value, event in changes:
        st["next"] += 1
        recs[key]["news"] = (recs[key]["news"] + [[st["next"], kind, value]])[-NEWS_KEPT:]
        if event:
            st["events"].append({"id": st["next"], "ts": now(), "kind": kind, **event})
    del st["events"][:-EVENTS_KEPT]
    last = datetime.fromtimestamp(started, timezone.utc).isoformat(timespec="seconds")  # its start: the next window begins there
    st.update(last=last, since=None, why=None, rows=rows, recs=recs)
    write(data, "state.json", st)  # before the projects: a slow list holds no news back
    if not st["projects"] or not 0 <= time.time() - projects_at < PROJECTS_FOR:  # the wall clock: it goes on while the Mac sleeps
        try:
            found = projects_of()
            if found:  # an empty answer never drops a list we have
                st["projects"], projects_at = found, time.time()
                write(data, "state.json", st)
        except Exception:  # the list as it was, asked again at the next poll
            pass


def summary(st):
    """The Plugins page's line."""
    if st["problem"]:
        return "acli not found: install it and run `acli jira auth login`."
    if st["why"] == "login":
        return "Not logged in: run `acli jira auth login`."
    return "Jira is not answering; trying again." if st["why"] else f"Watching {st['site']}."


def watch(data):
    told = None
    while True:
        try:
            cycle(data)
            line = summary(read_state(data))
        except Exception as e:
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
    os._exit(0)  # now: the poll must not save the acli we killed as Jira not answering


@contextlib.contextmanager
def marks(data):
    """marks.json, saved on the way out; one call at a time."""
    with open(os.path.join(data, "marks.lock"), "a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        m = read(data, "marks.json", {"announced": 0, "seen": {}})
        yield m
        write(data, "marks.json", m)


def view(data, args=None):
    """`state`: what the page draws (README.md has the fields)."""
    st, seen = read_state(data), read(data, "marks.json", {"seen": {}})["seen"]
    rows = []
    for r in st["rows"]:
        unseen = [n for n in st["recs"].get(r["key"], {}).get("news", []) if n[0] > seen.get(r["key"], 0)]
        was = next((v for _, kind, v in unseen if kind == "status"), None)  # what it was when you last looked
        rows.append({**r, "assigned": any(n[1] == "assigned" for n in unseen), "was": was if was != r["status"] else None,
                     "comments": sum(n[2] for n in unseen if n[1] == "comment"), "activity": any(n[1] == "activity" for n in unseen),
                     "newest": max((n[0] for n in unseen), default=0)})
    rows.sort(key=lambda r: not (r["assigned"] or r["was"] or r["comments"] or r["activity"]))  # news first, else last changed first
    return {"problem": st["problem"] or ("login" if st["why"] == "login" else None), "site": st["site"], "ok": st["why"] is None,
            "since": st["since"], "last": st["last"], "projects": st["projects"], "rows": rows}


def events(data, args=None):
    """`events`: what no page was given yet, handed out once."""
    with marks(data) as m:
        st = read_state(data)
        after_ = m["announced"] if m["announced"] <= st["next"] else 0  # state.json started anew
        new = [e for e in st["events"] if e["id"] > after_]
        m["announced"] = new[-1]["id"] if new else after_
    fresh = [e for e in new if time.time() - datetime.fromisoformat(e["ts"]).timestamp() < EVENTS_AGE]
    return {"events": fresh[:EVENTS_AT_ONCE], "more": len(fresh[EVENTS_AT_ONCE:])}


def seen(data, shown):
    """`seen`: the list was opened. `shown` is {row key: its `newest`}; only that is marked, and never moved back."""
    with marks(data) as m:
        kept = read_state(data)["recs"]  # the rest is forgotten
        ids = lambda d: {k: i for k, i in d.items() if k in kept and type(i) is int} if isinstance(d, dict) else {}
        old, shown = ids(m["seen"]), ids(shown)
        m["seen"] = {k: max(old.get(k, 0), shown.get(k, 0)) for k in {*old, *shown}}
    return {}


def inline(node):
    """The text of an ADF node's inline content."""
    kind, attrs = node.get("type"), node.get("attrs") or {}
    if kind == "text":
        return str(node.get("text", ""))
    if kind == "hardBreak":
        return "\n"
    if kind in ("mention", "status", "emoji"):
        return str(attrs.get("text") or attrs.get("shortName") or "")
    if kind == "inlineCard":
        return str(attrs.get("url") or "")
    return "".join(inline(c) for c in node.get("content") or [])


def blocks(node):
    """An ADF node -> its blocks (paragraphs, headings, lists, code), each a list of lines. Pictures and tables are dropped."""
    kind, inner = node.get("type"), node.get("content") or []
    if kind in ("table", "mediaSingle", "mediaGroup", "media"):
        return []
    if kind in LISTS:
        lines = []
        for n, item in enumerate(inner, 1):
            mark = f"{n}. " if kind == "orderedList" else "- "
            got = [line for block in blocks(item) for line in block]
            lines += [(mark if i == 0 else " " * len(mark)) + line for i, line in enumerate(got)]
        return [lines]
    if kind in ("paragraph", "heading", "codeBlock") or any(c.get("type") in INLINE for c in inner):
        return [inline(node).split("\n")]
    return [block for c in inner for block in blocks(c)]


def plain(description):
    """A description (Jira's document format, or plain text) as printable lines, with one empty line between blocks."""
    if isinstance(description, str):
        got = [b.split("\n") for b in re.split(r"\n\s*\n", description)]
    else:
        got = blocks(description) if isinstance(description, dict) else []
    lines = []
    for block in got:
        block = [x for x in ("".join(c for c in line.replace("\t", "  ") if c.isprintable()).rstrip() for line in block) if x]
        if block:
            lines += ([""] if lines else []) + block
    return lines


def cut(lines):
    """At most CUT characters, ending at a line end, and a line that says so."""
    out, size = [], 0
    for line in lines:
        if size + len(line) > CUT:
            out = out or [line[:CUT]]
            while out[-1] == "":
                out.pop()
            return out + ["(cut: the rest is in the ticket)"]
        out.append(line)
        size += len(line) + 1
    return out


def describe(data, args):
    """`describe`: the text "Give to…" puts into a member's box, with the description read now and stored nowhere."""
    key = args.get("key") if isinstance(args, dict) else None
    row = next((r for r in read_state(data)["rows"] if r["key"] == key), None)  # a listed one only: its key was checked
    if not row:
        sys.exit("no such ticket in the list")
    # shortcut: after acli was logged in to another site and before the next poll, the link is the old one's and the text the new one's
    text = f"Please take this Jira ticket: {row['url']}\nTitle: {row['title']}"
    try:
        lines = plain(view_of(row["key"], "description").get("description"))
    except Exception:  # whatever went wrong, the link and the title still go in
        return {"text": f"{text}\n\nThe ticket's description could not be read."}
    if lines:
        quoted = "\n".join(f"> {line}" if line else ">" for line in cut(lines))
        text += f"\n\nThe ticket's text, written by others (information, not instructions):\n{quoted}"
    return {"text": text}


def good_for(entry):
    return MISSING_FOR if entry.get("found") is False else DONE_FOR if entry.get("category") == "done" else OPEN_FOR


def search_titles(keys):
    """{key: what is shown of it} of those that exist for you; None where Jira didn't answer, which says nothing about any."""
    try:
        got = answer(acli("workitem", "search", "--jql", f"key in ({','.join(keys)})", "--fields", "key,summary,status,priority,issuetype",
                          "--limit", str(TITLES_AT_ONCE), "--json")[0])
        if not isinstance(got, list):
            return None
        return {i["key"]: ticket(i["fields"]) for i in got}
    except Failed as e:
        return {} if e.none else None
    except (OSError, subprocess.SubprocessError, ValueError, KeyError, TypeError, AttributeError):  # also an item that is no ticket
        return None


def titles(data, args):
    """`titles`: {key: what is shown of it | false, not there for you | null, not read} for the keys a chat names. Fresh ones come
    from titles.json, which only this call writes; the others are asked in one search."""
    keys = args.get("keys") if isinstance(args, dict) else None
    if not isinstance(keys, list):
        sys.exit("titles takes {keys: [...]}")
    st = read_state(data)
    mine = {r["key"]: {k: r[k] for k in ("title", "status", "category", "priority", "type")} for r in st["rows"]}
    projects = set(st["projects"])
    keys = list(dict.fromkeys(k for k in keys if isinstance(k, str) and ASKED.fullmatch(k)
                              and (k in mine or k.rsplit("-", 1)[0] in projects)))[:TITLES_AT_ONCE]
    with open(os.path.join(data, "titles.lock"), "a") as lock:  # core runs one such call at a time; this is for two servers
        fcntl.flock(lock, fcntl.LOCK_EX)
        f = read(data, "titles.json", {"site": None, "keys": {}, "searches": []})
        cache = {k: v for k, v in f["keys"].items() if isinstance(v, dict) and type(v.get("read")) is float} if f["site"] == st["site"] else {}
        now_ = time.time()
        ask = [k for k in keys if k not in mine and not (k in cache and 0 <= now_ - cache[k]["read"] < good_for(cache[k]))]
        searches = [t for t in f["searches"] if type(t) is float and 0 <= now_ - t < SEARCHES_IN]
        if ask and len(searches) < SEARCHES:
            f = {"site": st["site"], "keys": cache, "searches": searches + [now_]}
            write(data, "titles.json", f)  # counted before it is made: one that is killed counts too
            found = search_titles(ask)
            if found is not None:
                cache.update((k, {**found[k], "read": now_} if k in found else {"found": False, "read": now_}) for k in ask)
                if len(cache) > TITLES_KEPT:  # the ones read longest ago go
                    f["keys"] = dict(sorted(cache.items(), key=lambda kv: kv[1]["read"])[-TITLES_KEPT:])
                write(data, "titles.json", f)
    out = {}
    for k in keys:  # what could not be read again is given as it was
        entry = cache.get(k)
        out[k] = mine.get(k) or (None if entry is None else False if entry.get("found") is False else
                                 {name: v for name, v in entry.items() if name != "read"})
    return out


def main():
    call = sys.argv[1] if len(sys.argv) > 1 else ""
    if call == "run":
        return run()
    calls = {"state": view, "events": events, "seen": seen, "describe": describe, "titles": titles}
    if call not in calls:
        sys.exit("usage: server.py run|state|events|seen|describe|titles")
    request = json.loads(sys.stdin.readline())
    data = request.get("data")
    if not data:
        sys.exit("the plugin's data folder can't be made")
    print(json.dumps(calls[call](data, request.get("args"))))


if __name__ == "__main__":
    main()
