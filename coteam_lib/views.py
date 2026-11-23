"""What the CLI and the page show: models, commands, members, logs, pins, usage, diff and the overview."""
import json
import os
import subprocess
import threading
import time
from datetime import datetime, timedelta, timezone

from . import core
from .core import *
from .settings import *
from .roster import *
from .messages import *
from .clis import *
from .teams import *


# shortcut: claude has no command that lists models; these are the aliases from `claude --help`, update by hand
CLAUDE_MODELS = ["sonnet", "opus", "haiku", "fable"]


def models():
    """Model suggestions for the hire form. Codex's come from the list the codex CLI caches."""
    try:
        cache = json.loads((core.CODEX_DIR / "models_cache.json").read_text())["models"]
        codex = [m["slug"] for m in sorted(cache, key=lambda m: m.get("priority", 99)) if m.get("visibility") == "list"]
    except (OSError, ValueError, KeyError, TypeError, AttributeError):
        codex = []
    return {"claude": CLAUDE_MODELS, "codex": codex}


def commands(name):
    """Slash commands (skills included) a Claude member's session can run; [] for Codex.

    Every turn saves the list. Before a member's first turn we start claude in their workdir just long
    enough to read the list it reports at startup, and stop it before it gets to the model."""
    if archived(core.HOME) or roster().get(check_name(name), {}).get("state") == "fired":  # no composer; archived also covers a half-done restore
        return []
    m = member(name)
    if m.get("cli", "claude") != "claude":
        return []
    saved = path("logs", f"{name}.commands.json")
    try:
        return json.loads(saved.read_text())
    except (OSError, ValueError):
        pass
    found = []
    try:
        proc = subprocess.Popen([CLAUDE, "-p", "--output-format", "stream-json", "--verbose", "--no-session-persistence",
                                 "--add-dir", str(core.HOME)], cwd=m["workdir"], env=team_env(), text=True,
                                stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL)
    except OSError:
        return []
    timer = threading.Timer(15, proc.kill)  # the UI server is single-threaded: never wait on a stuck claude
    timer.start()
    try:
        proc.stdin.write("ok")  # claude -p won't start without a prompt; it's never answered
        proc.stdin.close()
        for line in proc.stdout:  # init is the first event; it comes in about half a second
            try:
                e = json.loads(line)
            except ValueError:
                continue
            found = next((v for k, v in claude_events(e) if k == "commands"), None)
            if found is not None or e.get("type") != "system":
                break
    finally:
        timer.cancel()
        proc.kill()
        proc.wait()
    if found:
        write_safe(saved, json.dumps(found))
    return found or []


def background(name):
    """Background tasks of a running turn; a file left by a crash counts for nothing once the member isn't busy."""
    if not busy(name):
        return []
    try:
        return json.loads(path("logs", f"{name}.background.json").read_text())
    except (OSError, ValueError):
        return []


def subagents(name):
    return sum(bool(t.get("agent")) for t in background(name) if isinstance(t, dict))


def members():
    """Everyone the team has had, fired ones too (state, fired_at), so their chats stay readable; the page filters."""
    r = roster()
    return [{"name": n, "display": m.get("display", n), "cli": m.get("cli", "claude"),
             "model": m.get("model") or m.get("last_model") or default_model(m.get("cli", "claude")), "effort": m.get("effort"), "permanent": bool(m.get("permanent")),
             "icon": icon_of(n, m, read("roles", f"{n}.md")), "busy": on and busy(n), "background": background(n) if on else [], "subagents": subagents(n) if on else 0, "queued": queued(n) if on else 0, "role": read("roles", f"{n}.md"),
             "status": read("status", f"{n}.md"), "groups": m["groups"], "repo": m["repo"], "workdir": m["workdir"], "branch": m.get("branch"),
             "suggestion": m.get("suggestion", ""), "context": context_use(m) if on else None, "state": m["state"], "fired_at": m.get("fired_at")}
            for n, m in r.items() for on in [m["state"] == "active"]]  # a fired member is only read: skip the costly per-member reads


def is_entry(e):  # what the page and the overview need from a log line; anything else is skipped
    return isinstance(e, dict) and all(isinstance(e.get(k), str) for k in ("ts", "from", "kind", "text"))


def read_log(name, after, limit=0, before=None):
    """Log lines after `after`; or, with a limit, the last `limit` lines before line `before` (default: the end).
    `start` is the first line returned: the page knows there are older ones while it is above 0."""
    check_name(name)
    try:
        text = path("logs", f"{name}.jsonl").read_text()
    except FileNotFoundError:
        text = ""
    lines = text.split("\n")[:-1]  # drop a partly written last line; it is picked up next poll
    # shortcut: rereads the whole log on every poll; tail by byte offset if logs get big
    end = len(lines) if before is None else max(0, min(before, len(lines)))
    start = max(0, end - limit) if limit > 0 else after
    entries = []
    for line in lines[start:end]:
        try:
            e = json.loads(line)
        except ValueError:  # one bad line must not break every poll; next still counts it
            continue
        if is_entry(e):
            entries.append(e)
    return {"entries": entries, "next": len(lines), "start": start}


MAX_PINS = 50  # per member; at the limit a new pin is refused until one is unpinned


def read_pins(name):
    check_name(name)
    try:
        return json.loads(path("pins", f"{name}.json").read_text())
    except FileNotFoundError:
        return []


def set_pin(name, key, who, ts, text, on):
    """Pin (or unpin) one message of a member's chat. The page's key for a message is ts|from|hash(text); the snippet is kept so a
    pin outlives its message. Only the page's server reads this file: no member turn touches it."""
    member(name)
    if not key or len(key) > 200:
        raise Err("bad message key")
    with locked(f"{name}.pins"):
        pins = [p for p in read_pins(name) if p["key"] != key]
        if on:
            if len(pins) >= MAX_PINS:
                raise Err(f"{MAX_PINS} pins is the most; unpin one first")
            pins.append({"key": key, "who": who[:50], "ts": ts[:40], "text": " ".join(text.split())[:200]})
        os.close(dir_fd(path("pins"), make=True))
        write_json(path("pins", f"{name}.json"), pins)
    return pins


def usage():
    info = team_info(core.HOME)
    return {**read_usage(), "cap_usd": info.get("cap_usd"), "cap_tokens": info.get("cap_tokens")}


def usage_rows():
    """usage.jsonl rows with cost_usd made per turn. Claude's figure is the session's running total, so a turn
    costs the rise over that session's previous figure (a rehired name starts a new session); a lower figure counts whole.
    Codex's tokens are running totals too (Claude's are per turn), handled the same way.
    Rows without a session id (older ones) are tracked per member.
    A Codex row gets cost_usd from CODEX_PRICES (API list price, so dollar caps count Codex too); `estimate` marks a
    guess: an older row without cached tokens (all input priced in full) or one whose model is read from the roster."""
    # shortcut: rereads usage.jsonl on every poll; keep running totals if it gets big
    last, prior, rows = {}, {}, []
    try:
        ros = roster()
    except (ValueError, OSError, KeyError, TypeError, AttributeError):
        ros = {}
    try:
        lines = path("usage.jsonl").read_text().splitlines()
    except FileNotFoundError:
        lines = []
    for line in lines:
        try:
            u = json.loads(line)
        except ValueError:
            continue  # a line still being written
        sid, old = u.get("session"), prior.get(u["member"], 0) is None
        prior[u["member"]] = sid
        base = lambda k: (u["member"], sid, k) in last or bool(sid and old and (u["member"], None, k) in last)  # noqa: E731
        # the first cached figure after rows without one may hold those rows' cached tokens too
        unknown = u.get("cli") == "codex" and u.get("tokens_cached") is not None and not base("tokens_cached") and base("tokens_in")
        for k in ("cost_usd", "tokens_in", "tokens_cached", "tokens_out") if u.get("cli") == "codex" else ("cost_usd",):
            c, key = u.get(k), (u["member"], sid, k)
            prev = last.get(key, 0)
            if key not in last and sid and old:
                prev = last.get((u["member"], None, k), 0)  # first row with a session id continues the member's older, session-less figure
            if c is not None:
                # a backfill holds earlier turns' amount: count it whole, and it joins the running total
                u[k] = c if u.get("backfill") else (c - prev if c >= prev else c)
                last[key] = prev + c if u.get("backfill") else c
        if u.get("cli") == "codex" and u.get("cost_usd") is None:
            m = ros.get(u["member"]) or {}
            model = u.get("model") or m.get("model") or m.get("last_model") or default_model("codex")
            if model in CODEX_PRICES:
                p_in, p_cached, p_out = CODEX_PRICES[model]
                n_in = u.get("tokens_in") or 0
                cached = min(u.get("tokens_cached") or 0, n_in)  # a session that began before this field can overshoot once
                u["cost_usd"] = ((n_in - cached) * p_in + cached * p_cached + (u.get("tokens_out") or 0) * p_out) / 1e6
                u["estimate"] = u.get("tokens_cached") is None or unknown or not u.get("model") or bool(u.get("model_guess"))
        rows.append(u)
    return rows


def read_usage():
    """Spend per member and for the whole team, fired members included."""
    total, by = {"cost_usd": 0.0, "tokens_in": 0, "tokens_out": 0, "turns": 0, "estimate": False}, {}
    for u in usage_rows():
        for t in (total, by.setdefault(u["member"], dict.fromkeys(total, 0))):
            t["turns"] += u.get("turns", 1)  # a backfill line stands for several earlier turns
            t["estimate"] = bool(t["estimate"] or u.get("estimate"))
            for k in ("cost_usd", "tokens_in", "tokens_out"):
                t[k] += u.get(k) or 0
    return {"total": total, "members": by}


def print_usage():
    u = usage()
    for n, t in sorted(u["members"].items()) + [("TOTAL", u["total"])]:
        print(f"{n:16} {'~' if t['estimate'] else ' '}${t['cost_usd']:8.2f} {t['tokens_in']:>12,} in {t['tokens_out']:>10,} out {t['turns']:>5} turns")
    caps = [f"${u['cap_usd']:.2f}" if u["cap_usd"] is not None else "", f"{u['cap_tokens']:,} tokens" if u["cap_tokens"] is not None else ""]
    if any(caps):
        print(f"spend cap: {' or '.join(c for c in caps if c)}" + (f" (reached: {over_cap()})" if over_cap() else ""))
    print("$ is Claude's API list price for the turns (an estimate on a subscription); Codex's is priced from its tokens (~ includes older turns guessed).")


# --- overview: everything the dashboard, the teams list and the rail show, for all teams at once ----------

DEFAULT_SHARED = "# Shared context for every member"


def tail(p, max_bytes=128 * 1024):
    """The last JSON lines of a log, without reading all of it (the server answers one request at a time)."""
    try:
        with open(p, "rb") as f:
            size = f.seek(0, 2)
            f.seek(max(0, size - max_bytes))
            lines = f.read().decode(errors="replace").split("\n")
    except OSError:
        return []
    if size > max_bytes:
        lines = lines[1:]  # cut in the middle
    out = []
    for line in lines[:-1]:  # the last one may be half written
        try:
            e = json.loads(line)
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


def member_view(name, m, now):
    """A member's state for the overview, from their log, status file, queue and run lock."""
    entries = tail(path("logs", f"{name}.jsonl"))
    status = first_line(read("status", f"{name}.md"))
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
    return {"name": name, "display": m.get("display", name), "cli": m.get("cli", "claude"),
            "model": m.get("model") or m.get("last_model") or default_model(m.get("cli", "claude")), "effort": m.get("effort"), "permanent": bool(m.get("permanent")),
            "icon": icon_of(name, m, read("roles", f"{name}.md")), "role": first_line(read("roles", f"{name}.md")), "status": status, "state": state, "queued": waiting, "subagents": subagents(name),
            "since": pick(lambda e: e["kind"] in ("msg", "reply") and e["from"] != name) if working else None,
            "answer": pick(lambda e: e["kind"] == "msg" and e["from"] == name),
            "error": pick(lambda e: e["kind"] == "error"),
            "blocks": [{"ts": e["ts"], "domain": e["text"].split("\n")[0]} for e in entries if e["kind"] == "block"][-20:],
            "last": entries[-1]["ts"] if entries else None, "tape": tape,
            "branch": m.get("branch") or ("team folder" if not m.get("repo") else None), "entries": entries}


def diff(q):
    """Read-only changes of one member (roster repo/branch only, never client paths): the file list, or one file's patch with file=INDEX."""
    if set(q) - {"team", "name", "kind", "file"} or q.get("kind") not in ("committed", "uncommitted"):
        raise Err("expected team, name, kind=committed|uncommitted and optionally file")
    name = check_name(q.get("name", ""))
    m = roster().get(name)
    if not m:
        raise Err(f"no member named {name}")
    if not m.get("repo"):
        return {"nogit": True}
    repo, info, end = m["repo"], team_info(core.HOME), time.monotonic() + 2  # one 2 s budget per request: the server is single-threaded
    env = {**os.environ, "GIT_PAGER": "cat", "GIT_OPTIONAL_LOCKS": "0"}

    def git(at, *args):
        try:
            # no fsmonitor or submodule status: those run programs named in config a sandboxed member may have written
            res = subprocess.run(["git", "--literal-pathspecs", "-c", "core.fsmonitor=false", *at, *args], capture_output=True, env=env, timeout=max(0.1, end - time.monotonic()))
        except subprocess.TimeoutExpired:
            raise Err("git timed out") from None
        if res.returncode:
            raise Err(res.stderr.decode(errors="replace").strip() or "git failed")
        return res.stdout  # shortcut: output is sliced after reading, not while; stream it if huge diffs hurt

    def oid(ref):
        return git(["-C", repo], "rev-parse", "--verify", "--end-of-options", ref + "^{commit}").decode().strip()

    opts = ["diff", "--no-ext-diff", "--no-textconv", "--no-color", "--no-renames", "--ignore-submodules=dirty"]
    if q["kind"] == "committed":
        branch = m.get("branch")
        if not branch:
            raise Err("this member has no branch")
        # shortcut: a member's own repo has no recorded hire-time base, so it is compared with the repo's current HEAD
        want = info["base"] if info.get("base") and repo == info.get("repo") else None
        base, tip = oid(want or "HEAD"), oid("refs/heads/" + branch)
        mb = git(["-C", repo], "merge-base", base, tip).decode().strip()
        cwd, span, untracked = ["-C", repo], [mb, tip], []
        head = {"base": want or "Repo HEAD (fallback)", "sha": base[:9]}
    else:
        gd = (git_dirs(m) or [None])[0]  # from the repo: the worktree's .git file (or the folder) may be a member's
        if not os.path.isdir(m["workdir"]) or not gd:
            raise Err("Worktree removed")
        cwd, span = ["-C", m["workdir"], "--git-dir", str(gd), "--work-tree", m["workdir"]], ["HEAD"]
        untracked = [p for p in git(cwd, "ls-files", "--others", "--exclude-standard", "-z").decode(errors="replace").split("\0") if p]
        head = {"base": "HEAD", "sha": git(cwd, "rev-parse", "--short=9", "HEAD").decode().strip()}
    files = []
    for rec in git(cwd, *opts, "--numstat", "-z", *span, "--").decode(errors="replace").split("\0"):
        if rec:
            add, dele, p = rec.split("\t", 2)
            files.append({"path": p, "binary": add == "-", "add": None if add == "-" else int(add), "del": None if dele == "-" else int(dele)})
    files += [{"path": p, "untracked": True} for p in untracked]
    if "file" in q:
        i = int(q["file"])
        if not 0 <= i < min(len(files), 100) or files[i].get("untracked"):
            raise Err("no such file in the list")
        out = git(cwd, *opts, "--unified=3", *span, "--", files[i]["path"])
        text = out[:128 * 1024].decode(errors="replace")
        lines = text.split("\n")
        return {"patch": "\n".join(lines[:2000]), "truncated": len(out) > 128 * 1024 or len(lines) > 2000}
    return {**head, "files": files[:100], "truncated": len(files) > 100, "fired": m["state"] == "fired"}


VERSION = core.version()  # once, at start: a later checkout change shows after a restart


def overview():
    now = datetime.now(timezone.utc)
    today = now.astimezone().date()
    days = [today - timedelta(days=i) for i in range(6, -1, -1)]
    week = {d: {"cost_usd": 0.0, "tokens": 0, "estimate": False} for d in days}
    stats = {"turns": 0, "failed": 0, "cost_usd": 0.0, "tokens": 0, "from_you": 0, "estimate": False}
    out, feed = [], []
    for t in teams(with_archived=True):
        use_team(t["id"], archived_ok=True)
        try:  # one team with unreadable files must not blank the others; read it all before touching the totals
            info, use = team_info(core.HOME), usage()
            mem = [member_view(n, m, now) for n, m in roster().items() if m["state"] == "active"]
            rows = list(usage_rows())
        except (ValueError, OSError, KeyError, TypeError, AttributeError):  # AttributeError: valid JSON of the wrong shape
            out.append({**t, "unreadable": True, "context": "", "repo": None, "base": None, "folder": None, "cap_usd": None, "cap_tokens": None,
                        "over": False, "total": {}, "by_member": {}, "members": [], "last": None})
            continue
        for u in rows:
            d = (when(u.get("ts")) or now).astimezone().date()
            if d in week and not u.get("backfill"):  # backfills hold old turns, not this week's
                week[d]["cost_usd"] += u.get("cost_usd") or 0
                week[d]["tokens"] += (u.get("tokens_in") or 0) + (u.get("tokens_out") or 0)
                week[d]["estimate"] |= bool(u.get("estimate"))
                if d == today:
                    stats["estimate"] |= bool(u.get("estimate"))
                    stats["turns"] += u.get("turns", 1)
                    stats["cost_usd"] += u.get("cost_usd") or 0
                    stats["tokens"] += (u.get("tokens_in") or 0) + (u.get("tokens_out") or 0)
        names = {m["name"]: m["display"] for m in mem}
        for m in mem:
            for e in m.pop("entries"):
                t_ = when(e.get("ts"))
                if t_ and t_.astimezone().date() == today:
                    stats["failed"] += e["kind"] == "error" and e["text"].startswith("turn failed")
                    stats["from_you"] += e["kind"] == "msg" and e["from"] == "you"
                if e["kind"] in ("msg", "event", "error"):  # replies repeat the sender's own answer
                    feed.append({"seq": len(feed), "ts": e["ts"], "team": t["id"], "team_name": t["name"], "member": m["name"],
                                 "who": names.get(e["from"], e["from"]), "to": m["display"], "kind": e["kind"],
                                 "text": first_line(e["text"])[:200]})
        context = read("shared.md")
        out.append({**t, "context": "" if context == DEFAULT_SHARED else context, "repo": info.get("repo"),
                    "base": info.get("base"), "folder": info.get("folder"), "cap_usd": info.get("cap_usd"), "cap_tokens": info.get("cap_tokens"),
                    "over": over_cap(), "allow_domains": sandbox_list("allow_domains") if sandbox_on() else None, "total": use["total"], "by_member": use["members"], "members": mem,
                    "last": max((m["last"] for m in mem if m["last"]), default=None)})
    feed.sort(key=lambda e: (e["ts"], e.pop("seq")), reverse=True)  # ts has whole seconds; log order breaks ties
    try:
        limits = json.loads((core.ROOT / "limits.json").read_text())
    except (OSError, ValueError):
        limits = {}
    return {"now": now.isoformat(timespec="seconds"), "teams": out, "feed": feed[:40], "today": stats, "limits": limits, "version": VERSION,
            "week": [{"day": d.isoformat(), **week[d]} for d in days]}


def ls():
    for m in (m for m in members() if m["state"] == "active"):
        state = "busy" if m["busy"] else "idle"
        print(f"{m['name']:16} {m['display'][:20]:20} {m['cli'] + (':' + m['model'] if m['model'] else ''):20} {state:5} {'permanent' if m['permanent'] else '':9} {first_line(m['role'])[:40]:40} {first_line(m['status'])}")
