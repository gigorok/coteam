"""What the CLI and the page show of the members: commands, background tasks, plan and tokens, the lists, the overview, Live, Terminal."""
# Before you change this, read docs/dev/settings.md and docs/dev/live.md.
import json
import os
import re
import shutil
import tempfile
import threading
import stat
import subprocess
import sys
from datetime import datetime, timedelta, timezone

from . import core
from .core import *
from .settings import *
from .roster import *
from .topics import *
from .messages import *
from .clis import *
from .usage import *
from .teams import *
from .stop import bg_tasks, turn_state
from .appconfig import *
from .logs import *


def commands(name):
    """Slash commands (skills included) a Claude member's session can run, as its last turn's init event listed them;
    [] before a first turn, and for Codex. Nothing is started to find out: a CLI run outside a turn would skip the team's sandbox."""
    if archived(core.HOME) or roster().get(check_name(name), {}).get("state") == "fired":  # no composer; archived also covers a half-done restore
        return []
    if member(name).get("cli", "claude") != "claude":
        return []
    try:
        got = json.loads(read("logs", f"{name}.commands.json"))
    except (OSError, ValueError, RecursionError):
        return []
    return [c for c in got if isinstance(c, str)] if isinstance(got, list) else []  # the member can write the file


def background(name):
    """Background tasks of a running turn; a file left by a crash counts for nothing once the member isn't busy."""
    return bg_tasks(name) if busy(name) else []


def plan(name):
    """The running turn's checklist ([] if none), under the same conditions as draft(): a left-over file counts for nothing."""
    if not busy(name) or read_pid(run_file(f"{name}.pid")) is None:
        return []
    try:
        with open_safe(path("logs", f"{name}.plan.json"), "rb") as f:
            raw = f.read(DRAFT_MAX + 1)  # 100 steps of 200 characters fit, even all emoji
        return plan_steps((s.get("text"), s.get("status")) for s in json.loads(raw)) if len(raw) <= DRAFT_MAX else []  # the member can write it
    except (OSError, Err, ValueError, TypeError, AttributeError, RecursionError):
        return []


def out_tokens(name, m):
    """Output tokens the running turn has generated, or None (not working, nothing from the model yet, Codex). Like plan(),
    only with a CLI on record, and shape-checked: the member can write the file."""
    if m.get("cli", "claude") != "claude" or not busy(name) or read_pid(run_file(f"{name}.pid")) is None:
        return None
    try:
        with open_safe(path("logs", f"{name}.tokens.json"), "rb") as f:
            n = json.loads(f.read(64))
    except (OSError, Err, ValueError, RecursionError):
        return None
    return n if type(n) is int and 0 <= n < 10 ** 12 else None


def compacting(name, m):
    """When the running turn's compaction began (ISO time), or None: no compaction, not working, Codex. Like out_tokens(),
    only with a CLI on record, and shape-checked: the member can write the file."""
    if m.get("cli", "claude") != "claude" or not busy(name) or read_pid(run_file(f"{name}.pid")) is None:
        return None
    try:
        with open_safe(path("logs", f"{name}.compacting.json"), "rb") as f:
            t = json.loads(f.read(100))
    except (OSError, Err, ValueError, RecursionError):
        return None
    try:
        datetime.strptime(t, "%Y-%m-%dT%H:%M:%S+00:00")  # what now() writes, and a real date
    except (TypeError, ValueError):
        return None
    return t


TAIL_BYTES = 16384
TMP_ROOT = []  # [path, fd] of the CLI's temp root, resolved and opened once: a later swap of that path can't move bg_tail's walk
ANSI = re.compile(r"\x1b(?:\[[0-?]*[ -/]*[@-~]|\][^\x07\x1b]*(?:\x07|\x1b\\)?|[ -/]*[0-~])|[\x00-\x08\x0b-\x1f\x7f]")  # CSI, OSC, other escapes, control chars but \t \n


def bg_tail(name, task_id):
    """The last lines of a running background Bash command's output file. The member can write background.json, so the
    file is found from coteam's own state, the way Claude Code places it (real runs and its code, Nov 2026):
    realpath(CLAUDE_CODE_TMPDIR or /tmp)/claude-<uid>/<slug of the workdir>/<session id>/tasks/<id>.output, walked below
    that prefix without following symlinks, a plain file; the recorded path must be that one. At most TAIL_BYTES of it."""
    m = member(name)
    out = next((t.get("out") for t in background(name) if t.get("id") == task_id and task_id), None)
    if not isinstance(out, str):
        raise Err("that background task isn't running any more")
    # shortcut: the server's own CLAUDE_CODE_TMPDIR, while the CLI gets its drainer's (a `coteam say` passes its caller's on), and no
    # tail for a workdir over 200 characters (Claude adds a hash) or Claude's short-temp-dirs variant; read where the CLI says if those matter
    sid, slug = str(m.get("session_id")), re.sub(r"[^A-Za-z0-9]", "-", os.path.realpath(m["workdir"]))
    if not TMP_ROOT:
        try:
            p = os.path.realpath(os.environ.get("CLAUDE_CODE_TMPDIR") or "/tmp")
            TMP_ROOT[:] = [p, os.open(p, os.O_RDONLY | os.O_DIRECTORY)]
        except OSError:
            raise Err("can't read that task's output") from None
    prefix, root = TMP_ROOT
    parts = [f"claude-{os.getuid()}", slug, sid, "tasks", f"{task_id}.output"]
    if not re.fullmatch(r"[\w-]+", task_id) or not re.fullmatch(r"[\w-]+", sid) or len(slug) > 200 or out != os.path.join(prefix, *parts):
        raise Err("that task's output isn't in the CLI's tasks folder")
    try:
        fd = os.dup(root)
    except OSError:
        raise Err("can't read that task's output") from None
    try:
        for part in parts[:-1]:
            nfd = os.open(part, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW, dir_fd=fd)
            os.close(fd)
            fd = nfd
        f = os.open(parts[-1], os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK, dir_fd=fd)  # nonblock: a fifo must not hang the server
    except OSError:
        raise Err("can't read that task's output") from None
    finally:
        os.close(fd)
    with os.fdopen(f, "rb") as f:
        st = os.fstat(f.fileno())
        if not stat.S_ISREG(st.st_mode) or st.st_nlink != 1:  # a hard link would show a file from elsewhere
            raise Err("can't read that task's output")
        f.seek(max(0, st.st_size - TAIL_BYTES))
        data = f.read(TAIL_BYTES)
    lines = data.decode(errors="replace").replace("\r\n", "\n").split("\n")
    if st.st_size > TAIL_BYTES:
        lines = lines[1:]  # cut mid-line
    lines = [ANSI.sub("", ln.split("\r")[-1]) for ln in lines]  # a progress bar redraws its line after \r: keep the last
    while lines and not lines[-1].strip():
        lines.pop()
    return {"text": "\n".join(lines[-15:])}


def subagents(tasks):
    return sum(bool(t.get("agent")) for t in tasks)


def status_mtime(name):
    """When the status file was written (None: no file): the age of a stale "working" line, and the time of the lead's "Needs you" item."""
    try:
        return datetime.fromtimestamp(path("status", f"{name}.md").stat().st_mtime, timezone.utc).isoformat(timespec="seconds")  # like a log ts: the page sorts them as text
    except OSError:
        return None


def last_worked(name, entries):
    """When the member last worked: its newest line that a turn itself wrote. Not an incoming message (it may be the member's
    own, logged before the CLI starts), nor a coteam line (a member may be named coteam; "last" counts those too)."""
    # shortcut: null once later lines push those out of the log tail; a self-sent message logged before the mark still counts
    return next((e["ts"] for e in reversed(entries) if e["from"] == name and e["kind"] in ("msg", "tool", "result") and not e.get("incoming")), None)


def member_base(name, m, role, bg=None):
    """What the chat's list, the overview and its fired rows say of a member in the same way. bg (their background tasks):
    a full row, with what runs read for an active member only; None: just who it is."""
    cli = m.get("cli", "claude")
    who = {"name": name, "display": m.get("display", name), "cli": cli, "icon": icon_of(name, m, role), "hue": m["hue"]}
    if bg is None:
        return who
    on = m["state"] == "active"
    return {**who, "model": m.get("model") or m.get("last_model") or default_model(cli), "ran": m.get("last_model"), "effort": m.get("effort"),
            "permanent": bool(m.get("permanent")), "status_ts": status_mtime(name), "plan": plan(name) if on else [],
            "out_tokens": out_tokens(name, m) if on else None, "compacting": compacting(name, m) if on else None, "subagents": subagents(bg)}


def members():
    """Everyone the team has had, fired ones too (state, fired_at), so their chats stay readable; the page filters."""
    r, gone = hued_roster(), archived(core.HOME)  # the overview has no rows for an archived team's chat: its "worked" comes from here
    topics = read_topics()
    return [{**member_base(n, m, role, bg), "busy": on and busy(n), "turn": read_pid(run_file(f"{n}.pid")) if on else None, "background": bg,
             "draft": draft(n) if on else None, "queued": queued(n) if on else 0, "topics": topic_marks(n, on, topics), "moves": moves_gen(n),
             "answers": log_marks(n)[1].get(None, []) if on and not gone else [], "role": role, "status": read("status", f"{n}.md"),
             "groups": m["groups"], "repo": m["repo"], "workdir": m["workdir"], "branch": m.get("branch"), "suggestion": m.get("suggestion", ""),
             "context": context_use(m) if on else None, "state": m["state"], "fired_at": m.get("fired_at"),
             "worked": last_worked(n, tail(path("logs", f"{n}.jsonl"))) if gone else None}
            for n, m in r.items() for on in [m["state"] == "active"] for bg in [background(n) if on else []]  # a fired member is only read: skip the costly per-member reads
            for role in [read("roles", f"{n}.md")]]


# --- overview: everything the dashboard, the teams list and the rail show, for all teams at once ----------

DEFAULT_SHARED = "# Shared context for every member"


def tail(p, max_bytes=128 * 1024):
    """The last JSON lines of a log, without reading all of it (the server answers one request at a time)."""
    try:
        with open_safe(p, "rb") as f:
            size = f.seek(0, 2)
            f.seek(max(0, size - max_bytes))
            lines = f.read().decode(errors="replace").split("\n")
    except (Err, OSError):
        return []
    if size > max_bytes:
        lines = lines[1:]  # cut in the middle
    out = []
    for line in lines[:-1]:  # the last one may be half written
        try:
            e = log_entry(line)
        except ValueError:
            continue
        if is_entry(e):
            out.append(e)
    return out


def when(ts):
    try:
        t = datetime.fromisoformat(ts)
        return t if t.tzinfo else t.replace(tzinfo=timezone.utc)  # a naive time would break comparisons
    except (TypeError, ValueError):
        return None


def last_step(name, entries):
    """The running turn's latest tool call as one short line ("Bash: npm test"), or None. A file tool shows file names only."""
    for e in reversed(entries):
        if e["kind"] == "tool":
            line = " ".join(e["text"].split())
            tool, sep, rest = line.partition(": ")
            if tool in ("Read", "Edit", "Write", "NotebookEdit", "edit"):  # "edit" is Codex's, with a list
                line = tool + sep + ", ".join(os.path.basename(p) for p in rest.split(", "))
            return line if len(line) <= 80 else line[:79] + "…"
        if e["kind"] == "reply" or e["kind"] == "msg" and e["from"] != name:  # where this turn began
            return None
    return None


def member_view(name, m, now):
    """A member's state for the overview, from their log, status file, queue and run lock."""
    marked = tail(path("logs", f"{name}.jsonl"))
    # shortcut: the mark, like any later tool line, can push an answer of about 128 KB out of the tail (answer: null; the chat has it); read further back if that bites
    entries = [e for e in marked if e["kind"] != "result"]  # the result marks are only for the feed
    status_text = read("status", f"{name}.md")
    status = first_line(status_text)
    working, waiting = busy(name), queued(name)
    last_kind = next((e["kind"] for e in reversed(entries) if e.get("kind") != "tool"), None)
    state = ("working" if working else "queued" if waiting else "failed" if last_kind == "error"
             else "blocked" if status.lower().startswith("blocked") else "done" if status.lower().startswith("done")
             else "idle")
    start, tape = now - timedelta(hours=24), [""] * 48  # half hours, oldest first
    rank = {"": 0, "w": 1, "d": 2, "b": 3}
    for e in entries:
        t = when(e.get("ts"))
        if not t or t < start:
            continue
        cell = min(47, int((t - start).total_seconds() // 1800))
        mark = "b" if e["kind"] == "error" else "d" if e["kind"] == "msg" and e["from"] == name else "w"
        if e["kind"] != "event" and rank[mark] > rank[tape[cell]]:
            tape[cell] = mark
    pick = lambda cond: next(({"ts": e["ts"], "text": e["text"][:400]} for e in reversed(entries) if cond(e)), None)  # noqa: E731
    older = reversed(entries)
    answer = next(({"ts": e["ts"], "text": e["text"][:400]} for e in older if e["kind"] == "msg" and e["from"] == name and not e.get("incoming")), None)
    if answer:
        # who it answered: going on back, the first incoming entry. A turn's own earlier texts are "msg" from name.
        # shortcut: null when that entry is older than the log tail, so the page takes it as for the human (a very long turn's peer reply gets a dot); save the asker with the turn if that happens
        answer["to"] = next((e["from"] for e in older if starts_turn(e, name)), None)
    bg, role = background(name), read("roles", f"{name}.md")
    return {**member_base(name, m, role, bg), "model_set": m.get("model"),
            "session": session_token(m),  # the page ties a pending CLI switch to it
            "role": first_line(role), "status": status, "state": state,
            # the page reads the lead's "Needs you:" line from this. shortcut: a line past 2000 characters is missed; send the parsed line if that happens
            "status_text": status_text[:2000] if name == "lead" else "",
            "queued": waiting, "bg_running": bool(bg), "bg": sum(not t.get("agent") for t in bg),
            # the id of the turn whose CLI is on record ("": not one the human started), null with none: Talk's looks
            "running": turn_state(name)[1] or "" if working and read_pid(run_file(f"{name}.pid")) else None,
            "step": last_step(name, entries) if working else None,
            "since": pick(lambda e: e["kind"] in ("msg", "reply") and e["from"] != name) if working else None,
            "answer": answer,
            "error": pick(lambda e: e["kind"] == "error"),
            "blocks": [{"ts": e["ts"], "domain": e["text"].split("\n")[0]} for e in entries if e["kind"] == "block"][-20:],
            "last": entries[-1]["ts"] if entries else None, "tape": tape,
            "worked": last_worked(name, marked),
            "branch": m.get("branch") or ("team folder" if not m.get("repo") else None), "entries": marked}


OUTCOMES = ("failed", "failed-after", "stopped", "requeued", "compacted")  # a coteam log line's `outcome`: what it says of the turn


def line_outcome(e):
    """A line's `outcome`, else (logs from before the field) what its words say; None: nothing. The member can write the log,
    so a value not in OUTCOMES counts as none."""
    if e.get("outcome") in OUTCOMES:
        return e["outcome"]
    kind, text = e["kind"], e["text"]
    if kind == "event":
        if text.startswith("stopped by ") or text == "stopped: app closed":
            return "stopped"
        if text.startswith("context compacted"):
            return "compacted"
    elif kind == "error":
        if "the message is back in the queue" in text:
            return "requeued"
        if text.startswith("turn failed"):
            return "failed"
        if text.startswith(("a later result failed", "process ended with exit")):
            return "failed-after"
    return None


def log_turns(name, entries, running):
    """A member's turns, oldest first, worked out from their log lines: {start, end, outcome, from, text, sent}, plus
    `to_you` where a result was for the human. An incoming message starts one; nothing marks a good end, so `end` is its
    last line and only a result mark says "done"."""
    turns, cur = [], None
    for e in entries:
        ts, frm, kind, text = e["ts"], e["from"], e["kind"], e["text"]
        if starts_turn(e, name):
            cur = {"start": ts, "end": ts, "outcome": None, "from": frm, "text": first_line(text)[:200], "sent": e.get("sent"), "closed": False}
            turns.append(cur)
            continue
        own = frm == name and kind in ("msg", "tool", "result")
        if cur is None:
            if turns or not own:
                continue
            # the start is further back than the tail, or in a log since rotated: unknown
            cur = {"start": None, "end": ts, "outcome": None, "from": None, "text": None, "closed": False}
            turns.append(cur)
        if cur["closed"]:
            continue
        if own:
            cur["end"] = ts
            if kind == "result":
                cur["outcome"] = "done"
                if e.get("to") == "you":
                    cur["to_you"] = True
        elif frm != "coteam":
            continue
        elif kind == "block":
            cur["end"] = ts
        else:
            said = line_outcome(e)
            if said in ("stopped", "failed"):
                cur.update(end=ts, outcome=said, closed=True)
            elif said == "failed-after":  # the turn goes on
                cur.update(end=ts, outcome="failed")
            elif said == "requeued":  # it never ran; the retry logs it again
                turns.pop()
                cur = None
            elif said == "compacted":
                cur["end"] = ts
                if cur["text"] == "/compact":  # its answer is this line: the CLI's result is empty, so no mark
                    cur["outcome"] = "done"
    if running and turns and not turns[-1]["closed"]:
        turns[-1].update(end=None, outcome=None)
    return [{**{k: t.get(k) for k in ("start", "end", "outcome", "from", "text", "sent")}, **({"to_you": True} if t.get("to_you") else {})} for t in turns]


def live(since=None):
    """Every team's turns and member-to-member messages since `since` (epoch seconds, or minutes back; default 60), for
    the Live page. Worked out from the log tails on read: nothing is recorded for it."""
    now = datetime.now(timezone.utc).timestamp()
    n = int(since or 60)
    if n <= 0:
        raise Err("since takes epoch seconds, or minutes back")
    cut = min(n if n >= 10**8 else now - n * 60, now)
    inside = lambda ts: ts is None or when(ts).timestamp() >= cut  # noqa: E731
    out, sent, rosters = [], [], {}
    for t in teams(with_archived=True):
        use_team(t["id"], archived_ok=True)
        gone = bool(t.get("archived"))
        lanes, arrows = [], []
        try:
            r = roster()
            for name, m in r.items():
                active = m["state"] == "active" and not gone
                # a CLI on record, not just busy(): the drainer holds its lock a while after a turn ended
                running = bool(active and busy(name) and read_pid(run_file(f"{name}.pid")))
                log_file = path("logs", f"{check_name(name)}.jsonl")
                try:  # a log untouched since before the window has nothing in it
                    fresh = running or log_file.stat().st_mtime >= cut
                except OSError:
                    fresh = False
                # shortcut: a 128 KB tail; a busy member's older turns in a long window drop off (the oldest one shown may
                # lack its start). Read further back when 6 h and 24 h come.
                entries = [e for e in tail(log_file) if when(e["ts"])] if fresh else []
                turns = [u for u in log_turns(name, entries, running) if inside(u["end"])]
                # shortcut: a message has an arrow once its turn starts, so a queued one has none yet; read the queues if it should
                for u in turns:
                    at = u.pop("sent")
                    at = at if when(at) else u["start"]  # older lines have no send time
                    frm, other, home = str(u["from"]).partition("@")  # "name@team": another team's member
                    if u["from"] != name and home != t["id"] and u["start"] and inside(at):
                        arrows.append({"from": frm, **({"from_team": home} if other else {}), "to": name, "team": t["id"], "t": at})
                if active or turns:
                    lanes.append({"name": name, "display": m.get("display", name), **({} if m["state"] == "active" else {"fired": True}), "turns": turns})
        except (ValueError, OSError, KeyError, TypeError, AttributeError, Err):  # as overview(): one bad team must not blank the rest
            out.append({"id": t["id"], "name": t["name"], "unreadable": True, "members": []})
            continue
        rosters[t["id"]] = r  # only once the scan succeeded: valid JSON of the wrong shape (null) can't be looked up in
        if lanes or not gone:
            out.append({"id": t["id"], "name": t["name"], **({"archived": True} if gone else {}), "members": lanes})
            sent += arrows
    # shortcut: this drops only names no roster has. Log lines are member-written, so one can still name a real member of
    # another team; keep the sender where members can't write if an arrow ever has to be trusted
    sent = [x for x in sent if x["from"] in rosters.get(x.get("from_team", x["team"]), ())]
    iso = lambda s: datetime.fromtimestamp(s, timezone.utc).isoformat(timespec="seconds")  # noqa: E731
    return {"since": iso(cut), "now": iso(now), "teams": out, "messages": sorted(sent, key=lambda x: when(x["t"]))}


def overview():
    now = datetime.now(timezone.utc)
    today = now.astimezone().date()
    days = [today - timedelta(days=i) for i in range(6, -1, -1)]
    week = {d: {"cost_usd": 0.0, "tokens": 0, "estimate": False} for d in days}
    stats = {"turns": 0, "failed": 0, "cost_usd": 0.0, "tokens": 0, "from_you": 0, "estimate": False}
    out, feed = [], []
    for t in teams(with_archived=True):
        use_team(t["id"], archived_ok=True)
        t = {**t, "home": str(core.HOME)}  # the page shortens file paths in it
        try:  # one team with unreadable files must not blank the others; read it all before touching the totals
            info, use = team_info(core.HOME), usage()
            roster = hued_roster()
            mem = [member_view(n, m, now) for n, m in roster.items() if m["state"] == "active"]
            fired = [member_base(n, m, read("roles", f"{n}.md")) for n, m in roster.items() if m["state"] != "active"]  # the page's tree lists them
            rows = list(usage_rows())
        except (ValueError, OSError, KeyError, TypeError, AttributeError):  # AttributeError: valid JSON of the wrong shape
            out.append({**t, "unreadable": True, "context": "", "repo": None, "base": None, "folder": None, "favorite": False, "cap_usd": None, "cap_tokens": None,
                        "over": False, "total": {}, "by_member": {}, "members": [], "fired": [], "last": None})
            continue
        spent, guessed = None, False  # this team's spend this week; None: no turns (the dashboard leaves it out)
        for u in rows:
            d = (when(u.get("ts")) or now).astimezone().date()
            if d in week and not u.get("backfill"):  # backfills hold old turns, not this week's
                spent = (spent or 0) + (u.get("cost_usd") or 0)
                guessed |= bool(u.get("estimate"))
                week[d]["cost_usd"] += u.get("cost_usd") or 0
                week[d]["tokens"] += (u.get("tokens_in") or 0) + (u.get("tokens_out") or 0)
                week[d]["estimate"] |= bool(u.get("estimate"))
                if d == today:
                    stats["estimate"] |= bool(u.get("estimate"))
                    stats["turns"] += u.get("turns", 1)
                    stats["cost_usd"] += u.get("cost_usd") or 0
                    stats["tokens"] += (u.get("tokens_in") or 0) + (u.get("tokens_out") or 0)
        for m in mem:
            for e in m.pop("entries"):
                t_ = when(e.get("ts"))
                if t_ and t_.astimezone().date() == today:
                    stats["failed"] += line_outcome(e) == "failed"
                    stats["from_you"] += e["kind"] == "msg" and e["from"] == "you"
                # answers are the results marked as the human's; a log written before results were marked shows none
                answer = e["kind"] == "result" and e.get("to") == "you"
                if answer or e["kind"] in ("error", "block"):
                    feed.append({"seq": len(feed), "ts": e["ts"], "team": t["id"], "team_name": t["name"], "member": m["name"],
                                 "who": m["display"], "kind": "answer" if answer else e["kind"], "text": first_line(e["text"])[:200], "n": 1})
        context = read("shared.md")
        out.append({**t, "week_usd": spent, "week_estimate": guessed, "context": "" if context == DEFAULT_SHARED else context, "repo": info.get("repo"),
                    "base": info.get("base"), "folder": info.get("folder"), "favorite": info.get("favorite") == "true", "cap_usd": info.get("cap_usd"), "cap_tokens": info.get("cap_tokens"),
                    "over": over_cap(), "allow_domains": sandbox_list("allow_domains") if sandbox_on() else None, "total": use["total"], "by_member": use["members"], "members": mem, "fired": fired,
                    "last": max((m["last"] for m in mem if m["last"]), default=None)})
    # ts has whole seconds: within one, a member's rows stay together (line numbers don't compare across logs), in log order
    feed.sort(key=lambda e: (e["ts"], e["team"], e["member"], e.pop("seq")), reverse=True)
    day = lambda e: (when(e["ts"]) or now).astimezone().date()  # noqa: E731
    rows = []  # a run of one member's answers on one day folds into its newest; failures and blocks each keep their row
    for e in feed:
        if rows and e["kind"] == "answer" and all(rows[-1][k] == e[k] for k in ("team", "member", "kind")) and day(rows[-1]) == day(e):
            rows[-1]["n"] += 1
        else:
            rows.append(e)
    try:
        limits = json.loads((core.ROOT / "limits.json").read_text())
    except (OSError, ValueError):
        limits = {}
    for k, w in (limits.get("claude") or {}).items() if isinstance(limits, dict) and isinstance(limits.get("claude"), dict) else ():
        if k in CLAUDE_LIMIT_LABELS and isinstance(w, dict):
            w["label"] = CLAUDE_LIMIT_LABELS[k]  # saved labels are from older code
    return {"now": now.isoformat(timespec="seconds"), "teams": out, "feed": rows[:40], "today": stats, "limits": limits, "version": core.version(), "awake": awake_status(),
            "week": [{"day": d.isoformat(), **week[d]} for d in days]}


def ls():
    for m in (m for m in members() if m["state"] == "active"):
        state = "busy" if m["busy"] else "idle"
        print(f"{m['name']:16} {m['display'][:20]:20} {m['cli'] + (':' + m['model'] if m['model'] else ''):20} {state:5} {'permanent' if m['permanent'] else '':9} {first_line(m['role'])[:40]:40} {first_line(m['status'])}")


OPEN = "/usr/bin/open"
TERMINAL_WAIT = {"darwin": 2, "linux": 0.5}  # how long a request waits for the launcher; a global so tests on a loaded machine can raise it


def open_terminal(name):
    """Open the user's own terminal app in an active member's folder (the server is on this machine, localhost only).
    The folder never goes to the launcher as a document or a command: macOS runs a `cd` in a new shell window (a path that
    isn't a folder can only fail the cd), Linux starts the terminal with it as cwd (the saved app choice is ignored there: shortcut, add the same list when asked). Members control the folder, so no re-resolving a checked name."""
    wd = member(name)["workdir"]
    if not os.path.isdir(wd):
        raise Err(f"{name}'s folder {wd} doesn't exist")
    quiet = dict(start_new_session=True, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL)
    try:
        if sys.platform == "darwin":
            # The app is the saved choice; Auto: iTerm when the server runs in it, else Terminal. shortcut: only these four, others (WezTerm...) when asked
            app = config().get("terminal") or ("iTerm" if os.environ.get("TERM_PROGRAM") == "iTerm.app" else "Terminal")
            iterm = app == "iTerm"
            # An app that wasn't running opens a window of its own at launch: use it (wait for it a moment), or the click gives two windows.
            use = 'tell current session of current window to write text c' if iterm else 'do script c in window 1'
            fresh = ('create window with default profile\ntell current session of current window to write text c' if iterm else 'do script c')
            script = (f'on run argv\nset c to "cd -- " & quoted form of item 1 of argv\nset was to application "{app}" is running\n'
                      f'tell application "{app}"\nactivate\n'
                      'if was then\n' + fresh + '\nelse\nrepeat 50 times\nif (count of windows) > 0 then exit repeat\ndelay 0.1\nend repeat\n'
                      'if (count of windows) > 0 then\n' + use + '\nelse\n' + fresh + '\nend if\nend if\nend tell\nend run')
            # Ghostty and Alacritty take the folder as their own option, through `open` (a fixed argv, the folder only an item of it)
            cmd = {"Ghostty": [OPEN, "-na", "Ghostty", "--args", f"--working-directory={wd}"],
                   "Alacritty": [OPEN, "-na", "Alacritty", "--args", "--working-directory", wd]}.get(app) or [
                os.path.abspath(shutil.which("osascript") or "/usr/bin/osascript"), "-e", script, "--", wd]
            errf = tempfile.TemporaryFile()
            proc = subprocess.Popen(cmd, cwd="/", stderr=errf, **quiet)
            try:
                proc.wait(timeout=TERMINAL_WAIT["darwin"])
            except subprocess.TimeoutExpired:
                # e.g. macOS's first-time Automation prompt: the server is single-threaded, so the wait goes on in a thread and a failure lands in the member's chat
                logfile = path("logs", f"{name}.jsonl")
                threading.Thread(target=late_terminal, args=(proc, errf, logfile), daemon=True).start()
                return
            return finish_terminal(proc, errf)
        exe = next((p for p in map(shutil.which, ("x-terminal-emulator", "gnome-terminal", "konsole", "xfce4-terminal")) if p), None)
        if not exe:
            raise Err("no terminal app found")
        exe = os.path.abspath(exe)  # which() may give a relative path (relative PATH entry); the cwd change below would re-resolve it
        errf = tempfile.TemporaryFile()
        proc = subprocess.Popen([exe, *(["--working-directory", wd] if os.path.basename(exe) == "gnome-terminal" else [])], cwd=wd, stderr=errf, **quiet)
    except OSError as e:
        raise Err(f"can't open a terminal: {e}") from None
    # A terminal that stays up is left running; one that fails fast (no display, bad flags) is reported.
    # shortcut: a launcher that fails after 0.5 s goes unseen, so the request stays quick
    try:
        proc.wait(timeout=TERMINAL_WAIT["linux"])
    except subprocess.TimeoutExpired:
        return
    finish_terminal(proc, errf)


def finish_terminal(proc, errf):
    if proc.returncode:
        errf.seek(0)
        raise Err("can't open a terminal: " + (errf.read().decode(errors="replace").strip()[-200:] or f"exited {proc.returncode}"))


def late_terminal(proc, errf, logfile, cap=120):
    """A launcher still running after the request's short wait: wait for it here (killed after `cap` s), and tell the member's chat if it failed."""
    try:
        try:
            proc.wait(timeout=cap)
        except subprocess.TimeoutExpired:
            proc.kill()
            proc.wait()
            errf.seek(0)
            raise Err(f"can't open a terminal: no answer after {cap} s") from None
        finish_terminal(proc, errf)
    except Err as e:
        try:  # not log(): it follows the server's current team, which has moved on
            with open_safe(logfile, "a") as f:
                f.write(json.dumps({"ts": now(), "from": "coteam", "kind": "error", "text": str(e)}) + "\n")
        except OSError:
            pass
