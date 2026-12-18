"""Plugins' programs: switching a plugin on and saving its settings, the programs that stay, and the calls, one at a time."""
# Before you change this, read docs/dev/plugins.md.
import collections
import contextlib
import fcntl
import json
import os
import re
import shutil
import signal
import subprocess
import sys
import tempfile
import threading
import time
from datetime import datetime, timedelta, timezone

from . import core
from .core import *
from .plugins import *
from .plugins import _entry, _found, _is_on, _line, _setting_value, _settings_of, _value_kind, _value_ok


def plugins_view():
    items, entries, why = plugin_scan()
    secrets, secrets_why = secret_state()
    out = []
    for it in items:
        m = it.pop("m")
        del it["dir"]
        it.pop("have", None)
        e, secret = _entry(entries, it["id"]), _entry(secrets, it["id"])
        it["settings"] = [{"key": s["key"], "label": s["label"], "type": s["type"], "hint": s["hint"], "found": _found(s, v),
                           **({"value": "", "set": bool(v)} if s["type"] == "secret" else {"value": v}),  # a secret never leaves the root
                           **({"default": s["default"]} if "default" in s else {})}
                          for s in (m["settings"] if m else []) for v in [_setting_value(s, e, secret)]]
        it["run"] = _run_view(it["id"], it["on"]) if m and m["run"] else None
        it["look"] = m["theme"] if m else None  # a theme's checked colours, {half: {name: #hex}}: its card shows them
        out.append(it)
    return {"plugins": out, "error": "; ".join(filter(None, (why, secrets_why))) or None}


def plugin_set(pid, on=None, settings=None, theme=None):
    """POST /api/plugin: only what changes (`on`, and `settings` as {key: value}, "" or null clears it) -> the whole list.
    `theme`: the row that was switched on said it is only colours, so a folder that holds code now is refused."""
    if not isinstance(pid, str):
        raise Err("no plugin id given")
    if on is not None and not isinstance(on, bool):
        raise Err("on must be true or false")
    if theme is not None and not isinstance(theme, bool):
        raise Err("theme must be true or false")
    if settings is not None and not isinstance(settings, dict):
        raise Err("settings must be an object")
    items, _, _ = plugin_scan()
    it = next((i for i in items if i["id"] == pid), None)
    if it is None:
        raise Err(f"no plugin {pid[:40]!r}")
    if (on or settings) and it["error"]:
        raise Err(f"{pid}: {it['error']}")
    new, new_secret = {}, {}
    for k, v in (settings or {}).items():
        spec = next((s for s in it["m"]["settings"] if s["key"] == k), None) if it["m"] else None
        if spec is None:
            raise Err(f"{pid} has no setting {str(k)[:40]!r}")
        if v is not None and v != "" and not _value_ok(spec["type"], v):
            raise Err(f"{k}: give {_value_kind(spec['type'])}")  # never the value: it may be a secret
        (new_secret if spec["type"] == "secret" else new)[k] = None if v == "" else v

    def put(old, changes):
        s = dict(old) if isinstance(old, dict) else {}
        for k, v in changes.items():
            s.pop(k, None) if v is None else s.__setitem__(k, v)
        return s

    def change(entries):
        if on and theme and it["m"]["theme"] is None:  # the mark saved below comes from this same read, so a later swap is off too
            raise Err(f"{pid} is not only colours any more, so it was not switched on: read on the Plugins page what it can do first")
        if on:
            cut = (it["m"]["turn"] or {}).get("cut")
            for o in items:  # one tag, one plugin: the turn cuts a block by its tag
                if cut and o["id"] != pid and not o["error"] and (o["m"]["turn"] or {}).get("cut") == cut and _is_on(_entry(entries, o["id"]), o["m"]):
                    raise Err(f"the tag <{cut}> is already used by {o['id']}; turn that one off first")
        e = dict(_entry(entries, pid))
        if on is not None:
            e["on"] = on
        if on:
            if it["m"]["theme"] is None:
                e.pop("theme", None)
            else:  # one theme at a time, in the same save; the mark also finds one whose folder is broken or gone for now
                themes = {o["id"] for o in items if o["m"] and o["m"]["theme"] is not None}
                for other, o in entries.items():
                    if other != pid and isinstance(o, dict) and (other in themes or o.get("theme") is True):
                        o["on"] = False
                e["theme"] = True
        if new or new_secret:  # a key that was plain text once and is a secret now leaves plugins.json
            s = put(e.get("settings"), {**new, **dict.fromkeys(new_secret)})
            if s or "settings" in e:
                e["settings"] = s
        entries[pid] = e
        if new_secret:  # last: nothing above can refuse any more, and a damaged secrets file keeps plugins.json as it was
            # shortcut: if writing plugins.json then fails, the reply is an error but the secret is stored (saving again repairs it);
            # stage both files if that ever bites
            edit_secrets(lambda secrets: secrets.__setitem__(pid, put(secrets.get(pid), new_secret)))

    edit_plugins(change)
    if settings and pid in RUNS:
        RUNS[pid].key = ()  # a saved setting starts the program again
    if on is False:
        stop_calls(pid)  # a call that began before the switch ends with it
    return plugins_view()


# A program that stays (`"run": true`): the server loop calls supervise(); times are in units of a second (tests shorten them)
RUN_LOOK, RUN_GRACE, RUN_FIRST, RUN_MAX, RUN_GOOD = 10, 5, 10, 600, 60  # look; TERM, then KILL; restart after 10 s, 20 s ... 10 min; "ran well"
RUNS = {}  # plugin id -> _Run, this server's


def _unit():
    """The supervisor's second. Only the tests set COTEAM_RUN_SECOND."""
    try:
        unit = float(os.environ.get("COTEAM_RUN_SECOND") or 1)
    except ValueError:
        return 1
    return unit if 0 < unit <= 1 else 1


class _Run:
    p = None  # watch.py, while there is one
    key = None  # (server.py, the first stdin line, its secrets) it was started with; (): start it again
    state, since, next = "off", None, None  # as the page gets them
    started, due, delay = 0, 0, 0  # monotonic times of the last and the next start; the next wait after a crash, in units
    stopping = False

    def __init__(self):
        self.lines = collections.deque(maxlen=5)

    def become(self, state, wait=None):
        if state != self.state:
            self.state, self.since = state, now()
        self.next = None if wait is None else (datetime.now(timezone.utc) + timedelta(seconds=wait)).isoformat(timespec="seconds")


def _run_view(pid, on):
    r = RUNS.get(pid)
    if not on or r is None:
        return {"state": "off", "since": None, "next": None, "lines": []}
    return {"state": r.state, "since": r.since, "next": r.next, "lines": list(r.lines)}


def _tail(f, lines, secrets):
    """A program's stderr into `lines`, as the page shows them."""
    whole = True
    with f, contextlib.suppress(OSError, ValueError):
        for chunk in iter(lambda: f.readline(TAIL_MAX), b""):
            line = _line(chunk.decode("utf-8", "replace"), secrets) if whole else ""  # the rest of an overlong line is dropped: it could be half a secret
            if line:
                lines.append(line)
            whole = chunk.endswith(b"\n")


def _back_off(r):
    """It ended, or couldn't start, while it should run."""
    u = _unit()
    if not r.delay or time.monotonic() - r.started >= RUN_GOOD * u:
        r.delay = RUN_FIRST
    r.due = time.monotonic() + r.delay * u
    r.become("waiting", r.delay * u)
    r.delay = min(2 * r.delay, RUN_MAX)


def _data_dir(pid):
    """plugin-data/<id>, made if it isn't there, for the user only: what `data` in a program's input names."""
    data = core.ROOT / "plugin-data" / pid
    for d in (data.parent, data):
        fd = dir_fd(d, make=True)
        try:
            os.fchmod(fd, 0o700)
        finally:
            os.close(fd)
    return data


def _start(r, pid):
    """The program under watch.py, which ends it when our end of its stdin closes, by us or by our death."""
    program, line, secrets = r.key
    r.started, r.stopping = time.monotonic(), False
    try:
        data = _data_dir(pid)
        with open_safe(data.with_name(f"{pid}.lock"), "a", 0o600) as lock:
            try:
                fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)  # one copy, also with two servers on a root
            except BlockingIOError:
                return r.become("locked")
            # the lock goes with the file descriptor to the program, so closing ours here keeps it held
            r.p = subprocess.Popen([sys.executable, "-I", str(Path(__file__).with_name("watch.py")), str(RUN_GRACE * _unit()), str(lock.fileno()),
                                    sys.executable, "-I", program, "run"], stdin=subprocess.PIPE, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE,
                                   cwd=str(data), env={**os.environ, "PATH": turn_path()}, pass_fds=(lock.fileno(),), start_new_session=True)
    except (Err, OSError) as e:
        r.lines.append(_line(f"can't start the program: {e}", secrets))
        return _back_off(r)
    threading.Thread(target=_tail, args=(r.p.stderr, r.lines, secrets), daemon=True).start()
    r.become("running")
    with contextlib.suppress(OSError):  # watch.py is gone already: the next look sees it
        r.p.stdin.write(line)  # it reads this first of all, so the write doesn't wait for the program
        r.p.stdin.flush()


def supervise(port):
    """Starts, stops and restarts the programs of the plugins that are on and have `"run": true`; never waits for one.
    Returns the seconds until it wants to be called again. shortcut: a program that ends is seen at the next look, so
    up to 10 s late; wait for it in a thread if that matters."""
    items, entries, _ = plugin_scan()
    secrets = secret_state()[0]
    want = {}
    for it in items:
        if it["on"] and it["m"]["run"]:
            pid = it["id"]
            line = json.dumps({"settings": _settings_of(it["m"], pid, entries, secrets), "data": str(core.ROOT / "plugin-data" / pid),
                               "url": f"http://127.0.0.1:{port}"}) + "\n"
            want[pid] = (str(it["dir"] / pid / "server.py"), line.encode(), _entry(secrets, pid))
    u, soon = _unit(), RUN_LOOK
    for pid in {*RUNS, *want}:
        r, key = RUNS.get(pid), want.get(pid)
        if r and r.p:
            running = r.p.poll() is None
            if not running or r.key != key and not r.stopping:
                with contextlib.suppress(OSError):
                    r.p.stdin.close()  # "stop": watch.py does the rest
            if running:
                r.stopping = r.stopping or r.key != key
                if r.stopping:
                    soon = min(soon, 0.5)
                continue
            r.p = None
            if r.stopping:  # as asked: nothing to wait for
                r.due = r.delay = 0
            else:
                _back_off(r)
        if key is None:
            RUNS.pop(pid, None)
            continue
        if r is None:
            r = RUNS[pid] = _Run()
        if r.key != key:  # new settings are tried at once
            r.key, r.due, r.delay = key, 0, 0
        if time.monotonic() >= r.due:
            _start(r, pid)
        if r.state == "waiting":
            soon = min(soon, (r.due - time.monotonic()) / u)
    return max(0, soon * u)


def _capture(p, timeout, limit):
    """run_group's capture mode: stdout up to `limit` bytes and stderr's tail, read from threads. Kills the whole group at the timeout,
    over the limit, and when the program has ended (its leftovers go). Returns stdout; raises TimeoutExpired, Err (too
    long) or CalledProcessError (with stderr's tail)."""
    out, tail, over = bytearray(), bytearray(), []

    def kill():
        # shortcut: p.pid may be reused once the program is reaped (the finally's kill, after wait); the window is microseconds, and Python 3.9
        # on macOS can't wait without reaping (waitid has no WNOWAIT there); upgrade if a group id ever hits something else
        try:
            os.killpg(p.pid, signal.SIGKILL)
        except (ProcessLookupError, PermissionError):  # gone (macOS: a group of zombies is EPERM)
            pass

    def drain(f, grab):
        try:
            while True:
                b = os.read(f.fileno(), 65536)
                if not b or grab(b):
                    return
        except (OSError, ValueError):  # ValueError: Popen closed the stream under it
            pass

    def grab_out(b):
        if len(out) + len(b) > limit:
            over.append(1)
            kill()
            return True
        out.extend(b)

    def grab_err(b):
        tail.extend(b)
        del tail[:-TAIL_MAX]

    ts = [threading.Thread(target=drain, args=(p.stdout, grab_out), daemon=True), threading.Thread(target=drain, args=(p.stderr, grab_err), daemon=True)]
    for t in ts:
        t.start()
    try:
        p.wait(timeout)
    except subprocess.TimeoutExpired:
        kill()
        raise
    finally:
        kill()  # whatever the program started and left (a worker with its output redirected holds no pipe) goes with it
        end = time.monotonic() + 1
        for t in ts:
            t.join(max(0, end - time.monotonic()))
        if any(t.is_alive() for t in ts):  # a child that outlived the program holds the pipes (the group is only left by a setsid)
            kill()
            for t in ts:
                t.join(1)
    if over:
        raise Err(f"the program's output is over {limit // 1024} KB")
    if p.returncode:
        raise subprocess.CalledProcessError(p.returncode, p.args[0], bytes(out), bytes(tail))
    return bytes(out)


def run_group(argv, timeout, stdin=None, limit=None, on_start=None, env=None):
    """argv's stdout (`stdin`: bytes to give it), in a process group of its own, so the timeout kills a wrapper's workers too.
    `limit` (bytes of stdout allowed) is plugin calls' mode: see _capture. `on_start(p)` gets the process as soon as it runs."""
    capture = limit is not None
    src = None
    if capture and stdin is not None:  # a file, not a pipe: no writer thread, and a program that never reads it (or a child that keeps it) holds nothing
        src = tempfile.TemporaryFile()
        src.write(stdin)
        src.seek(0)
    try:
        with subprocess.Popen(argv, stdin=src or (subprocess.DEVNULL if stdin is None else subprocess.PIPE), stdout=subprocess.PIPE, env=env,
                              stderr=subprocess.PIPE if capture else subprocess.DEVNULL, start_new_session=True) as p:
            if on_start:
                on_start(p)
            try:
                out = _capture(p, timeout, limit) if capture else p.communicate(stdin, timeout=timeout)[0]
            except subprocess.TimeoutExpired:
                if not capture:  # capture has killed it already
                    os.killpg(p.pid, signal.SIGKILL)
                raise  # leaving the block waits for it
    finally:
        if src:
            src.close()
    if p.returncode:
        raise subprocess.CalledProcessError(p.returncode, argv[0])
    return out


class _Call:
    """A plugin call in flight: `dead` once its plugin was turned off, which also kills the process once there is one."""
    p = None
    dead = False


PLUGIN_CALLS = {}  # plugin id -> the _Call objects in flight
CALLS_LOCK = threading.Lock()
CALL_LOCKS = {}  # (plugin id, call) -> its lock, one call at a time. shortcut: per server process, not across two servers on a root


def _kill_call(c):
    if c.p is not None and c.p.returncode is None:  # not reaped yet, so its pid is still its own
        try:
            os.killpg(c.p.pid, signal.SIGKILL)
        except (ProcessLookupError, PermissionError):  # gone (macOS: a group of zombies is EPERM)
            pass


QUITTING = []  # non-empty once the server is ending: no call starts any more


def quit_calls(wait=2):
    """The server is ending (SIGTERM, Ctrl+C): kills every call in flight, whole group, and waits up to `wait` s for each to have removed its
    temp folder. shortcut: a SIGKILL or a crash of the server can't run this, so its calls end at their own timeouts (a hung program
    has none left but core's, which died with the server) and their folders stay in the temp folder; upgrade with a supervisor process."""
    with CALLS_LOCK:
        QUITTING.append(1)
        for cs in PLUGIN_CALLS.values():
            for c in cs:
                c.dead = True
                _kill_call(c)
    end = time.monotonic() + wait
    while PLUGIN_CALLS and time.monotonic() < end:
        time.sleep(0.02)


def stop_calls(pid):
    with CALLS_LOCK:
        for c in PLUGIN_CALLS.get(pid, ()):
            c.dead = True
            _kill_call(c)


def _call_start(c):
    def start(p):
        with CALLS_LOCK:
            c.p = p
            if c.dead:
                _kill_call(c)
    return start


def plugin_call(pid, call, args):
    """POST /api/plugin-call: runs `python -I <folder>/server.py <call>` with {"settings", "args", "data"} as one line of JSON on stdin and
    gives its stdout back as (body, content type): JSON that parses, or audio/…, never anything else. A plugin that is off, a call
    it doesn't have, a second call while one runs (after `wait` s), a non-zero exit, a timeout and too much output are Err."""
    if not isinstance(pid, str) or not isinstance(call, str):
        raise Err("no plugin or call given")
    c = _Call()
    with CALLS_LOCK:  # registered before the switch is read, so a plugin turned off from here on kills this call
        PLUGIN_CALLS.setdefault(pid, set()).add(c)
        c.dead = bool(QUITTING)
    try:
        if QUITTING:
            raise Err("coteam is quitting")
        items, _, _ = plugin_scan()
        it = next((i for i in items if i["id"] == pid), None)
        if it is None or not it["on"]:
            raise Err(f"plugin {pid[:40]!r} is off")
        spec = it["m"]["calls"].get(call)
        if spec is None or "server.py" not in it["have"]:
            raise Err(f"{pid} has no call {call[:40]!r}")
        with CALLS_LOCK:
            lock = CALL_LOCKS.setdefault((pid, call), threading.Lock())
        if not lock.acquire(timeout=spec["wait"]):
            raise Err(f"busy: another {call} call is running")
        kind = "json" if spec["reply"] == "application/json" else "audio"
        try:
            now, why = plugin_state()
            if c.dead or why or not _is_on(_entry(now, pid), it["m"]):  # turned off while it waited, here or by another server on this root
                raise Err(f"{pid} was turned off")  # shortcut: a call already running on another server ends at its own timeout, not at the switch
            secrets = secret_state()[0]
            try:  # the settings as they are now, not as they were before the call waited
                req = {"settings": _settings_of(it["m"], pid, now, secrets), "args": args}
                try:
                    req["data"] = str(_data_dir(pid))
                except (OSError, Err):  # can't be made or opened: only a program that needs it should suffer, so it goes without
                    pass
                line = json.dumps(req, allow_nan=False) + "\n"
            except (ValueError, RecursionError):
                raise Err("the call's arguments are not JSON")
            if len(line) > CALL_IN_MAX:
                raise Err("the call's arguments are too big")
            tmp = tempfile.mkdtemp(prefix="coteam-call-")  # the program's TMPDIR: whatever it leaves goes with the call, killed or not
            try:
                out = run_group([sys.executable, "-I", str(it["dir"] / pid / "server.py"), call], spec["timeout"], line.encode(),
                                limit=CALL_OUT_MAX[kind], on_start=_call_start(c), env={**os.environ, "PATH": turn_path(), "TMPDIR": tmp})
            finally:  # the group is dead by now (run_group), so nothing writes here any more
                shutil.rmtree(tmp, ignore_errors=True)
        except subprocess.TimeoutExpired:
            raise Err(f"{call} took over {spec['timeout']:g} s and was stopped")
        except subprocess.CalledProcessError as x:
            if c.dead:  # killed by the switch
                raise Err(f"{pid} was turned off")
            tail = bytes(x.stderr or b"")
            lines = re.split("[\r\n]", tail.decode("utf-8", "replace"))[len(tail) >= TAIL_MAX:]  # a full tail begins mid-line, maybe mid-secret
            last = [l for l in (_line(l, _entry(secrets, pid)) for l in lines) if l]  # not splitlines: a \f inside a secret is no line end; \r ends a progress bar's
            raise Err(last[-1] if last else f"{call} failed (exit {x.returncode})")
        except OSError as x:
            raise Err(f"can't start the program: {x.strerror}")
        finally:
            lock.release()
        if kind == "audio":
            if not out:
                raise Err(f"{call} gave no audio")
            return out, spec["reply"]
        try:
            return json.dumps(json.loads(out.decode("utf-8"), parse_float=finite, parse_constant=finite), allow_nan=False).encode(), "application/json"  # strict: UTF-8, no NaN
        except (ValueError, RecursionError):
            raise Err(f"{call} did not answer with JSON")
    finally:
        with CALLS_LOCK:
            PLUGIN_CALLS[pid].discard(c)
            if not PLUGIN_CALLS[pid]:
                del PLUGIN_CALLS[pid]
