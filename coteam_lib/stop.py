"""Stopping: a running turn and its processes, background tasks, the turn's state and topic, shutdown and resume."""
# Before you change this, read docs/dev/turns.md.
import contextlib
import json
import os
import signal
import subprocess
import sys
import threading
import time

from . import core
from .core import *
from .roster import *
from .topics import *
from .messages import *


def kill_grace(default):
    """Seconds between a TERM and the KILL. Only the tests set COTEAM_KILL_GRACE, so those with a TERM-ignoring process don't wait it out.
    Never raises: a value that isn't 0 to 60 means the default, or a Stop could die between its TERM and its KILL."""
    try:
        grace = float(os.environ.get("COTEAM_KILL_GRACE") or default)
    except ValueError:
        return default
    return grace if 0 <= grace <= 60 else default  # nan, inf and huge values would make time.sleep raise


def stop(name, turn=None):
    """Stop a member's turn, its background commands too, and drop the queued messages of its topic (none is a topic of
    its own). turn: the CLI pid the caller saw (the page's members poll), so a Stop arriving after that turn ended neither
    stops the next one nor drops its messages."""
    member(name)
    pidfile = run_file(f"{name}.pid")
    with locked(f"{name}.queue"):  # the drainer pops under it: no next turn starts between the check and the clearing
        # busy() isn't proof alone: a new drainer holds the run lock before it clears a stale pid file (stop_turn checks the start time)
        pid, start = read_turn(pidfile)
        if not busy(name) or pid is None:
            raise Err(f"{name} isn't working")
        if start is None:  # start_cli found no ps that gives start times
            raise Err(f"{name}'s turn can't be stopped here: it needs ps with -p and -o lstart to tell its CLI from a later process")
        if turn is not None and turn != pid:
            raise Err(f"that turn already ended; {name} is on the next one")
        # the queue is read and sorted before the TERM, so no line a member wrote can fail the Stop halfway
        unread, unsure, lines, gone = None, None, [], set()
        try:
            (topic, tid), moves = turn_state(name, strict=True), read_moves(name, strict=True)
        except (Err, OSError) as e:  # can't tell which topic the turn is in: it is stopped, but no queued message is dropped
            (topic, tid), unsure = (None, None), e
        try:
            lines = read("queue", f"{name}.jsonl", strip=False, strict=True).splitlines(keepends=True)
            if not unsure:
                gone = {i for i, l in enumerate(lines) if line_topic(l, moves) == topic}
        except Err as e:  # never blocks Stop (a member could make itself unstoppable): the queue is left alone, the error raised after
            unread = e
        res = stop_turn(pid, start)
        if res is None:  # not that process any more, it ended before the TERM: nothing stopped, nothing dropped
            raise Err(f"{name} isn't working")
        # not a daemon: `coteam stop` waits the grace second for it too; started before any step that can fail
        threading.Thread(target=lambda: (time.sleep(kill_grace(1)), kill_turn(*res))).start()
        write_safe(run_file(f"{name}.stopped"), "")  # only now: the drainer delivers what the CLI finished before a TERM that missed
        if gone:  # other topics' messages keep waiting
            keep = "".join(l for i, l in enumerate(lines) if i not in gone)
            if keep:
                rewrite(name, keep)
            else:
                unlink_safe(path("queue", f"{name}.jsonl"))
        for i in gone:  # dropped just now
            with contextlib.suppress(ValueError, AttributeError, RecursionError):
                retire_sender(name, json.loads(lines[i]))
        note = f"; can't tell which topic it is in ({unsure}), so the queue was left alone" if unsure else ""
        log_quietly(name, f"stopped by {who()}{note}", outcome="stopped", **topic_tag(topic), **turn_mark(tid))  # under the lock: the next turn's lines must come after it (Live reads by order)
        if unread:
            raise unread


def ps_env():
    return {**os.environ, "LC_ALL": "C", "TZ": "UTC"}


def tool_out(cmd):
    """stdout of ps or lsof, or Err. shortcut: runs in the request (normally milliseconds, 1 s cap each); move it to a thread if it ever proves slow."""
    try:
        # one locale and zone: a start time saved under one must match ps run under another (Stop from a shell, the page)
        r = subprocess.run(cmd, capture_output=True, text=True, timeout=1, env=ps_env())
    except FileNotFoundError:  # shortcut: lsof (macOS, most Linux) finds the shell by its output file; without it only Stop works
        raise Err(f"can't stop a single task without {cmd[0]}; Stop ends the whole turn") from None
    except subprocess.TimeoutExpired:
        raise Err(f"{cmd[0]} timed out; try again") from None
    if r.returncode and not r.stdout:
        raise Err(f"{cmd[0]} failed: {r.stderr.strip()[:200] or f'exit {r.returncode}'}")
    return r.stdout


def writers(out, *where):
    """Pids lsof lists for `where` that hold the file out open for writing (not a reader of it)."""
    pids, p, mode = set(), None, ""
    for line in tool_out(["lsof", "-Fpan", *where]).splitlines():
        k, v = line[:1], line[1:]
        if k == "p":
            p = int(v) if v.isdigit() else None
        elif k == "f":
            mode = ""
        elif k == "a":
            mode = v
        elif k == "n" and v == out and mode in ("w", "u") and p:
            pids.add(p)
    return pids


def pgid(p):
    try:
        return os.getpgid(p)
    except OSError:
        return None


def ps_table():
    """{pid: (ppid, start time)} of every process; the start time tells a reused pid apart. Raises Err when ps fails."""
    table = {}
    for line in tool_out(["ps", "-axo", "pid=,ppid=,lstart="]).splitlines():
        f = line.split(None, 2)
        if len(f) == 3 and f[0].isdigit() and f[1].isdigit():
            table[int(f[0])] = (int(f[1]), f[2].strip())
    return table


def descendants(pid, table):
    turn, todo = set(), [pid]  # a background shell has its own session, but its parent is the CLI
    while todo:
        p = todo.pop()
        new = {c for c, (pp, _) in table.items() if pp == p} - turn
        turn |= new
        todo += new
    return turn


def by_group(pids, turn):
    """Signal targets: each process's group when a process of `turn` leads it, else the process alone."""
    targets = set()
    for p in pids:
        g = pgid(p)  # once: what was checked is what gets signalled
        if g is not None:  # gone meanwhile
            targets.add((os.killpg, g) if g in turn else (os.kill, p))
    return targets


def task_procs(pid, out):
    """What to signal to stop a background command: the CLI's descendants with its output file open for writing, by their
    own group when one of them leads it, else alone; never the CLI. Raises Err when ps or lsof fails."""
    turn = descendants(pid, ps_table())
    return by_group(writers(out, "-a", "-p", ",".join(map(str, sorted(turn)))) & turn if turn else (), turn)


def started(pid):
    """A process's start time as ps shows it (lstart): with the pid, what identifies a turn's CLI. "" where ps can't give
    it (missing, or without -p/lstart like BusyBox's): such turns run but can't be stopped. Raises Err when ps timed out."""
    try:  # a few seconds: right after a reboot `coteam resume` starts every member at once
        r = subprocess.run(["ps", "-o", "lstart=", "-p", str(pid)], capture_output=True, text=True, timeout=5, env=ps_env())
    except FileNotFoundError:
        return ""
    except subprocess.TimeoutExpired:
        raise Err("ps timed out reading the CLI's start time") from None
    except OSError as e:  # e.g. EAGAIN at the process limit: as busy as a timeout
        raise Err(f"can't run ps to read the CLI's start time: {e}") from None
    return "" if r.returncode else r.stdout.strip()


def stop_turn(pid, start):
    """TERM a turn: the CLI's group first, only if ps still shows pid with that start time, then its descendants in groups
    or sessions of their own (background commands). None if the CLI is gone or another process has its pid; else what
    kill_turn needs: the targets the TERM reached and each process's start time. Raises Err when ps fails."""
    table = ps_table()
    if not start or table.get(pid, (0, None))[1] != start or not signal_all({(os.killpg, pid)}, signal.SIGTERM):
        return None
    # shortcut: the descendants are a snapshot from just before the TERM; a process that cleanup detaches into a group
    # or session of its own after it survives both TERM and KILL; take a second snapshot after the TERM if that bites
    turn = descendants(pid, table) | {pid}
    return {(os.killpg, pid)} | signal_all(by_group(turn - {pid}, turn), signal.SIGTERM), {p: table[p][1] for p in turn}


def lingering(seen):
    """The processes of `seen` still running: same pid and start time, so a reused pid doesn't count."""
    try:
        table = ps_table()
    except Err:
        return []
    return [p for p, start in seen.items() if p in table and table[p][1] == start]


def kill_turn(sent, seen):
    """SIGKILL what stop_turn TERMed and still runs, by pid, and by its group if that group was TERMed: a live member
    keeps the group id from being reused. Reparented processes count: they were found before the CLI died."""
    left = lingering(seen)
    signal_all({(os.kill, p) for p in left} | ({(os.killpg, pgid(p)) for p in left} & sent), signal.SIGKILL)


def signal_all(targets, sig):
    """The targets the signal reached."""
    sent = set()
    for kill, x in targets:
        try:
            kill(x, sig)
            sent.add((kill, x))
        except OSError:
            pass
    return sent


# what write_bg writes, field by field; `description` and `since` are on every task
TASK_FIELDS = {"description": str, "since": str, "agent": bool, "id": str, "out": str, "command": str, "step": str}


def bg_tasks(name):
    """The member's background tasks file. The member can write it, so only well-typed fields of well-formed tasks come back."""
    try:
        got = json.loads(read("logs", f"{name}.background.json"))
    except (OSError, ValueError, RecursionError):
        return []
    tasks = [{k: v for k, v in t.items() if isinstance(v, TASK_FIELDS.get(k, ()))} for t in got if isinstance(t, dict)] if isinstance(got, list) else []
    return [t for t in tasks if "description" in t and "since" in t]


def stop_task(name, task_id):
    """Stop one background Bash command of a busy Claude member, never the CLI: it sees the command fail and goes on."""
    member(name)
    pid = read_pid(run_file(f"{name}.pid"))
    if not busy(name) or pid is None:
        raise Err(f"{name} isn't working")
    try:
        desc, out = next((t["description"], t["out"]) for t in bg_tasks(name) if t.get("id") == task_id)
    except (StopIteration, KeyError):
        raise Err("that background task isn't running any more, or can't be stopped") from None
    out = os.path.realpath(out)  # lsof names files by their real path (/tmp is /private/tmp on macOS)
    targets = task_procs(pid, out)

    def kill_rest():  # off the request: after a grace second, SIGKILL what still writes the file and was TERMed (by pid or group),
        time.sleep(kill_grace(1))  # a descendant of the CLI or not: a child that ignored TERM outlives its shell and is reparented
        try:
            left = writers(out, "--", out)
        except Err:  # lsof exits 1 when nobody holds the file
            return
        signal_all({t for p in left for t in ((os.killpg, pgid(p)), (os.kill, p))} & sent, signal.SIGKILL)
    with locked(f"{name}.queue"):  # TERM and notice together: a turn the TERM ends can't pop an older message first
        sent = signal_all(targets, signal.SIGTERM)
        if not sent:
            raise Err("that task's process is gone; it may have just ended")
        threading.Thread(target=kill_rest, daemon=True).start()  # first, as in stop_turn: a failed notice can't skip the KILL
        topic, turn = turn_state(name)
        send(name, f"The human stopped your background task '{desc}' (it shows as failed). Don't restart it; if waiting is still needed, hand it to a member.",
             frm="coteam", first=True, held=True, topic=topic)
    log(name, "coteam", f"background task stopped by {who()}: {desc}", "event", **topic_tag(topic), **turn_mark(turn))


def read_turn(p):
    """A turn's pid file in one read: (pid, start time), either None if missing (a pid without a start time proves nothing)."""
    try:
        first, _, start = p.read_text().partition("\n")
        pid = int(first)
    except (OSError, ValueError):
        return None, None
    return (pid, start.strip() or None) if pid > 1 else (None, None)  # killpg(0) or (-1) would hit us or everything


def turn_state(name, strict=False):
    """(the topic the member's running (or last) turn is in now, its id): the run folder has the topic it started in and its id,
    and a move since (the member's own filing, or the human's) is in moves, so nothing is rewritten at a move. Topic None: none;
    id None: not a turn the human started. strict: raise the read's error instead of (None, None)."""
    try:
        with open_safe(run_file(f"{name}.topic"), "r") as f:
            first, _, turn = f.read(40).partition("\n")
    except (Err, OSError):
        if strict:
            raise
        return None, None
    raw, turn = turn.strip(), turn_id(turn.strip())
    if strict and (first and not topic_id(first) or raw and not turn):  # not what start_cli writes: it can't say where the turn is
        raise Err("can't read the turn's topic: the file is damaged")
    mv = read_moves(name, strict).get(turn)
    return ((mv["topic"] or None) if mv else topic_id(first)), turn


def turn_topic(name):
    return turn_state(name)[0]


def turn_mark(turn):
    return {"turn": turn} if turn else {}


def say_topic():
    """The topic a member's `say` stays in: its running turn's, which the run folder has (the member's filing of the turn counts), else
    the environment's. COTEAM_MEMBER=you (the assistant, another team) leaves it behind."""
    env = topic_id(os.environ.get("COTEAM_TOPIC"))
    if who() == "you":
        return None
    if core.TEAM != os.environ.get("COTEAM_TEAM"):  # --team: that team's run folder has no turn of the sender's
        return env
    try:
        return turn_state(who(), strict=True)[0]
    except (Err, OSError):  # can't read it (a sandbox may not let it): what the turn started with
        return env


def signal_group(pid, sig):
    try:
        os.killpg(pid, sig)
        return True
    except OSError:
        return False


def halt(name):
    """Kill a member's drain, then its turn (stop_turn); the queue stays. Returns stop_turn's result, if a turn was running."""
    # Only for a busy member, so stale pid files are ignored.
    # shortcut: a drain that holds the lock but hasn't yet replaced a stale .drain file would get us to signal that stale pid; the gap is one line of drain().
    drain_pid = read_pid(run_file(f"{name}.drain"))
    if drain_pid is None:
        return None  # just started and about to write it (the next round gets it), or started by older code
    pidfile = run_file(f"{name}.pid")
    # the drain records its CLI under the queue lock: what we read is the turn of the drain we signal (or, if none, a CLI
    # it started but didn't record, which exits by itself: its stdin closed, it never got the prompt)
    with locked(f"{name}.queue"):  # also so the drain can't die halfway through rewriting the queue
        pid, start = read_turn(pidfile)
        try:
            os.kill(drain_pid, signal.SIGTERM)
        except OSError:
            pass
        if pid is not None:  # still under the lock: a drainer waiting for the run lock may record a new turn right after
            unlink_safe(pidfile)
        if pid is None:
            return None
        try:
            if start is None:  # a turn run where ps gives no start times
                raise Err("ps gives no start time")
            res = stop_turn(pid, start)
        except Err as e:  # ps failed: the drain just killed owned this pid file, so it names that turn's CLI
            # shortcut: TERM by group without the start-time check and no KILL later; retry ps if a stubborn CLI survives it
            print(f"can't check {name}'s turn ({e}); sending TERM anyway", file=sys.stderr)
            signal_group(pid, signal.SIGTERM)
            return None
        if res:
            topic, turn = turn_state(name)
            log_quietly(name, "stopped: app closed", outcome="stopped", **topic_tag(topic), **turn_mark(turn))  # still locked, as in stop()
    return res


def team_members(t):
    """Switch to team t and return its member names; a team whose roster can't be read is skipped with a line on stderr."""
    switch_team(t["id"])
    try:
        return list(roster())
    except (ValueError, OSError, KeyError, TypeError, AttributeError):
        print(f"skipping team {t['id']}: roster.json is unreadable", file=sys.stderr)
        return []


def shutdown():
    """Stop every running turn in every team. Queues stay, for `coteam resume` or the next `say`."""
    sent, seen, stopped, deadline = set(), {}, 0, time.time() + kill_grace(5)
    write_safe(core.ROOT / "shutdown", str(time.time()))  # one marker for every team: drain() compares it to its kick time
    while True:  # until nothing runs: a turn on its way out can still have kicked another member
        running = False
        for t in teams():
            for name in team_members(t):
                if busy(name):
                    running = True
                    got = halt(name)
                    if got:
                        sent |= got[0]
                        seen.update(got[1])
                        stopped += 1
        if not running and not lingering(seen):
            break
        if time.time() > deadline:
            kill_turn(sent, seen)  # ignored SIGTERM
            break
        time.sleep(0.2)
    print(f"stopped {stopped} turn(s)")


def resume():
    """Start every member with queued messages, in every team. The spend cap still applies: drain() checks it."""
    for t in teams():
        for n in team_members(t):
            if queued(n):
                kick(n)
