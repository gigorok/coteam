"""Plugins: folders with a plugin.json (and page.mjs, page.css, server.py), found and checked here, switched on in plugins.json,
their programs run one call at a time. See design/plugins/PLAN.md."""
import json
import math
import os
import re
import shutil
import signal
import stat
import subprocess
import sys
import tempfile
import threading
import time

from . import core
from .core import *
from .roster import *

PLUGIN_API = 1  # rises only when something that exists changes its meaning, not when something is added
PLUGIN_FILES = ("page.mjs", "page.css", "server.py")  # fixed names: no path ever comes from a manifest
PLUGIN_KEYS = ("api", "name", "about", "settings", "calls", "turn")
SETTING_KEYS = ("key", "label", "type", "hint", "default")
SETTING_TYPES = ("file", "program")
CALL_KEYS = ("timeout", "wait", "reply")
TURN_KEYS = ("note", "fields", "cut")
PAGE_TYPES = {"page.mjs": "text/javascript; charset=utf-8", "page.css": "text/css; charset=utf-8"}
SETTING_KEY = re.compile(r"[a-z][a-z0-9_]{0,30}")
FIELD_VALUE = re.compile(r"[A-Za-z0-9_-]{1,40}")
REPLY = re.compile(r"application/json|audio/[a-z0-9.+-]{1,40}")
MANIFEST_MAX = 64 * 1024
STATE_MAX = 1024 * 1024
PAGE_MAX = 1024 * 1024
CALL_IN_MAX = 8 * 1024 * 1024  # the page's args (a recording, base64), as the server's own upload limit allows
CALL_OUT_MAX = {"json": 1024 * 1024, "audio": 32 * 1024 * 1024}
CALL_MAX = 120  # seconds, timeout and wait both
MAX_PLUGINS = 200  # folders looked at; the rest are not listed. shortcut: a longer list needs paging
PLUGIN_NO_CUT = ("topic",)  # tags core uses itself


def plugin_folders():
    """[(id, folder that holds it, shipped)]: the repo's plugins first, so a shipped one wins over an installed one of the same id.
    A folder that is a symlink is no folder (an unreadable one is none)."""
    out, seen = [], set()
    for root, shipped in ((core.SELF.parent / "plugins", True), (core.ROOT / "plugins", False)):
        try:
            fd = os.open(root, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
        except OSError:
            continue
        try:
            names = sorted(os.listdir(fd))
        except OSError:
            names = []
        finally:
            os.close(fd)
        for n in names:
            if n not in seen and len(out) < MAX_PLUGINS:
                seen.add(n)
                out.append((n, root, shipped))
    return out


def _open_plain(d, name):
    """The file `name` of folder fd d, open for reading, or None if there is none. A symlink, fifo, device or hard link is Err:
    a plugin folder is read by the server, and a planted one must not make it follow or hang."""
    try:
        fd = os.open(name, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK, dir_fd=d)
    except FileNotFoundError:
        return None
    except OSError:
        raise Err(f"{name} is not a plain file")
    st = os.fstat(fd)
    if not stat.S_ISREG(st.st_mode) or st.st_nlink != 1:
        os.close(fd)
        raise Err(f"{name} is not a plain file")
    return fd


def _read_fd(fd, cap):
    try:
        with os.fdopen(fd, "rb") as f:
            data = f.read(cap + 1)
    except OSError as e:
        raise Err(f"can't read it: {e.strerror}")
    if len(data) > cap:
        raise Err(f"over {cap // 1024} KB")
    return data


def _text(v, what, n, multi=False):
    if not isinstance(v, str) or len(v) > n or any((ord(c) < 32 and not (multi and c in "\n\t")) or ord(c) == 127 for c in v):
        raise Err(f"{what} must be text of at most {n} characters")
    return v


def _num(v, what, hi):
    if isinstance(v, bool) or not isinstance(v, (int, float)) or not 0 <= v <= hi:  # true is an int; the range first (no float of a huge int), and NaN fails it
        raise Err(f"{what} must be a number from 0 to {hi}")
    return v


def _newer(found):
    """Something core doesn't know is refused by name, never ignored: a plugin made for a later coteam must not half work."""
    raise Err("needs a newer coteam: " + ", ".join(f"`{str(x)[:40]}`" for x in sorted(found, key=str)))


def _path_ok(t, v):
    return isinstance(v, str) and v != "" and good_path(v) and (t == "program" or v.startswith("/"))


def check_manifest(m):
    """A plugin.json, parsed -> what core uses of it, or Err saying what is wrong."""
    if not isinstance(m, dict):
        raise Err("plugin.json must be a JSON object")
    if isinstance(m.get("api"), bool) or not isinstance(m.get("api"), int):
        raise Err("api must be a number")
    if m["api"] != PLUGIN_API:
        raise Err(f"made for another coteam (api {m['api']}, this one is {PLUGIN_API})")
    if set(m) - set(PLUGIN_KEYS):
        _newer(set(m) - set(PLUGIN_KEYS))
    out = {"name": _text(m.get("name", ""), "name", 60), "about": _text(m.get("about", ""), "about", 300), "settings": [], "calls": {}, "turn": None}
    specs = m.get("settings", [])
    if not isinstance(specs, list) or len(specs) > 20:
        raise Err("settings must be a list of at most 20")
    for i, s in enumerate(specs):
        if not isinstance(s, dict):
            raise Err(f"settings[{i}] must be an object")
        if set(s) - set(SETTING_KEYS):
            _newer(f"settings[{i}].{k}" for k in set(s) - set(SETTING_KEYS))
        t = s.get("type")
        if isinstance(t, str) and t not in SETTING_TYPES:
            _newer([f"type {t}"])
        if t not in SETTING_TYPES:
            raise Err(f"settings[{i}].type must be one of {', '.join(SETTING_TYPES)}")
        k = s.get("key")
        if not isinstance(k, str) or not SETTING_KEY.fullmatch(k) or any(x["key"] == k for x in out["settings"]):
            raise Err(f"settings[{i}].key must be a-z, 0-9 and _, starting with a letter, and not repeated")
        d = s.get("default")
        if "default" in s and not _path_ok(t, d):
            raise Err(f"settings[{i}].default must be {'an absolute path' if t == 'file' else 'an absolute path or a program name'}")
        out["settings"].append({"key": k, "label": _text(s.get("label", k), f"settings[{i}].label", 60), "type": t,
                                "hint": _text(s.get("hint", ""), f"settings[{i}].hint", 200), **({"default": d} if "default" in s else {})})
    calls = m.get("calls", {})
    if not isinstance(calls, dict) or len(calls) > 20:
        raise Err("calls must be an object of at most 20")
    for name, c in calls.items():
        if not NAME.fullmatch(name) or name == "run":  # run is kept for a program that stays
            raise Err(f"bad call name {name[:40]!r}: use a-z, 0-9 and '-', starting with a letter; run is reserved")
        if not isinstance(c, dict):
            raise Err(f"calls.{name} must be an object")
        if set(c) - set(CALL_KEYS):
            _newer(f"calls.{name}.{k}" for k in set(c) - set(CALL_KEYS))
        reply = c.get("reply", "application/json")
        if not isinstance(reply, str) or not REPLY.fullmatch(reply):
            raise Err(f"calls.{name}.reply must be application/json or audio/…")
        timeout = _num(c.get("timeout", 30), f"calls.{name}.timeout", CALL_MAX)
        if timeout <= 0:
            raise Err(f"calls.{name}.timeout must be above 0")
        out["calls"][name] = {"timeout": timeout, "wait": _num(c.get("wait", 0), f"calls.{name}.wait", CALL_MAX), "reply": reply}
    if "turn" in m:
        t = m["turn"]
        if not isinstance(t, dict):
            raise Err("turn must be an object")
        if set(t) - set(TURN_KEYS):
            _newer(f"turn.{k}" for k in set(t) - set(TURN_KEYS))
        fields = t.get("fields", {})
        if not isinstance(fields, dict) or len(fields) > 10:
            raise Err("turn.fields must be an object of at most 10")
        turn = {"note": _text(t.get("note", ""), "turn.note", 2000, True), "fields": {}}
        for f, values in fields.items():
            if not SETTING_KEY.fullmatch(f) or not isinstance(values, dict) or len(values) > 30:
                raise Err(f"turn.fields.{f[:40]} must be an object of at most 30 texts, named a-z, 0-9 and _")
            turn["fields"][f] = {}
            for v, text in values.items():  # "" and "*" are none and any other word
                if v not in ("", "*") and not FIELD_VALUE.fullmatch(v):
                    raise Err(f"turn.fields.{f}: {v[:40]!r} is not a short word")
                turn["fields"][f][v] = _text(text, f"turn.fields.{f}", 1000, True)
        if "cut" in t:
            if not isinstance(t["cut"], str) or not NAME.fullmatch(t["cut"]) or t["cut"] in PLUGIN_NO_CUT:
                raise Err("turn.cut must be a tag name: a-z, 0-9 and '-', starting with a letter, and not one core uses")
            turn["cut"] = t["cut"]
        out["turn"] = turn
    return out


def _open_dir(root, pid):
    """fd of root/pid, opened without following a symlink at either step; OSError if it isn't a plain folder."""
    rfd = os.open(root, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
    try:
        return os.open(pid, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW, dir_fd=rfd)
    finally:
        os.close(rfd)


def read_plugin(pid, root, shipped):
    """One folder -> the listing's item (id, name, about, shipped, path, parts, error), plus `m`, what check_manifest took of it."""
    show = pid.encode("utf-8", "replace").decode()[:60]
    it = {"id": show, "name": show, "about": "", "shipped": shipped, "path": str(root / pid).encode("utf-8", "replace").decode(),
          "parts": [], "error": None, "m": None, "dir": root}
    try:
        if not NAME.fullmatch(pid):
            raise Err("not a plugin id: use a-z, 0-9 and '-', starting with a letter")
        try:
            d = _open_dir(root, pid)
        except OSError:
            raise Err("not a plain folder")
        try:
            fd = _open_plain(d, "plugin.json")
            if fd is None:
                raise Err("no plugin.json")
            try:
                m = json.loads(_read_fd(fd, MANIFEST_MAX).decode("utf-8"), parse_float=finite, parse_constant=finite)
            except (ValueError, RecursionError):  # bad bytes, bad JSON, NaN, nesting too deep for the parser
                raise Err("plugin.json is not valid JSON")
            except Err as e:
                raise Err(f"plugin.json: {e}")
            m = check_manifest(m)
            have = []
            for f in PLUGIN_FILES:
                x = _open_plain(d, f)
                if x is not None:
                    os.close(x)
                    have.append(f)
        finally:
            os.close(d)
        if m["calls"] and "server.py" not in have:
            raise Err("calls need a server.py")
        it.update(name=m["name"] or show, about=m["about"], m=m, have=have,
                  parts=[p for p, on in (("page", any(f.startswith("page.") for f in have)), ("turn", m["turn"] is not None), ("program", "server.py" in have)) if on])
    except Err as e:
        it["error"] = str(e)
    except Exception as e:  # one folder's check never hides the others
        it["error"] = f"can't be checked ({type(e).__name__})"
    return it


def plugin_state():
    """(entries of plugins.json, why): why is None, or what is wrong with the file, then every plugin is off and no save
    goes through. A missing file is no entries."""
    p = core.ROOT / "plugins.json"
    try:
        with open_safe(p, "rb") as f:
            raw = f.read(STATE_MAX + 1)
    except FileNotFoundError:
        return {}, None
    except (Err, OSError) as e:
        return {}, f"plugins.json can't be read ({e})"
    try:
        if len(raw) > STATE_MAX:
            raise ValueError("over 1 MB")
        entries = json.loads(raw.decode("utf-8"), parse_float=finite, parse_constant=finite)  # 1e999 too: it would be saved as Infinity
        if not isinstance(entries, dict):
            raise ValueError("not a JSON object")
    except (ValueError, RecursionError) as e:
        return {}, f"plugins.json is damaged ({e or 'too deeply nested'})"
    return entries, None


def _entry(entries, pid):
    e = entries.get(pid)
    return e if isinstance(e, dict) else {}


def _setting_value(spec, e):
    s = e.get("settings")
    v = s.get(spec["key"]) if isinstance(s, dict) else None
    return v if _path_ok(spec["type"], v) else spec.get("default", "")


def _found(spec, v):
    if not v:
        return False
    if spec["type"] == "program" and "/" not in v:
        return shutil.which(v, path=turn_path()) is not None
    return os.path.isfile(v) and (spec["type"] == "file" or os.access(v, os.X_OK))


def plugin_scan():
    """Every plugin, with `on` as plugins.json says (false for all of them when the file is damaged), and (entries, why)."""
    entries, why = plugin_state()
    items = []
    for pid, root, shipped in plugin_folders():
        it = read_plugin(pid, root, shipped)
        it["on"] = bool(not why and not it["error"] and _entry(entries, pid).get("on") is True)
        items.append(it)
    return items, entries, why


def plugins_view():
    items, entries, why = plugin_scan()
    out = []
    for it in items:
        m = it.pop("m")
        del it["dir"]
        it.pop("have", None)
        e = _entry(entries, it["id"])
        it["settings"] = [{"key": s["key"], "label": s["label"], "type": s["type"], "hint": s["hint"], "value": v, "found": _found(s, v),
                           **({"default": s["default"]} if "default" in s else {})}
                          for s in (m["settings"] if m else []) for v in [_setting_value(s, e)]]
        out.append(it)
    return {"plugins": out, "error": why}


def edit_plugins(change):
    """plugins.json read, `change(entries)`, written whole (a crash leaves the old file), under a lock of its own. Entries and keys
    core doesn't know stay as they are. A damaged file is refused, never written over: fix or delete it by hand."""
    with locked(None, block=False, wait=1, at=core.ROOT / "plugins.json.lock") as ok:  # two servers can share a root
        if not ok:
            raise Err("the plugin settings are being saved elsewhere; try again")
        entries, why = plugin_state()
        if why:
            raise Err(f"{why}; fix or delete {core.ROOT / 'plugins.json'}, nothing was saved")
        change(entries)
        try:  # what the next read would refuse is not written
            text = json.dumps(entries, indent=2, allow_nan=False) + "\n"
        except (ValueError, RecursionError):
            raise Err("the plugin settings can't be saved as JSON, nothing was saved")
        if len(text) > STATE_MAX:  # ASCII: characters are bytes
            raise Err("plugins.json would be over 1 MB, nothing was saved")
        replace_safe(core.ROOT / "plugins.json", text)


def plugin_set(pid, on=None, settings=None):
    """POST /api/plugin: only what changes (`on`, and `settings` as {key: path}, "" or null clears it) -> the whole list."""
    if not isinstance(pid, str):
        raise Err("no plugin id given")
    if on is not None and not isinstance(on, bool):
        raise Err("on must be true or false")
    if settings is not None and not isinstance(settings, dict):
        raise Err("settings must be an object")
    items, _, _ = plugin_scan()
    it = next((i for i in items if i["id"] == pid), None)
    if it is None:
        raise Err(f"no plugin {pid[:40]!r}")
    if (on or settings) and it["error"]:
        raise Err(f"{pid}: {it['error']}")
    new = {}
    for k, v in (settings or {}).items():
        spec = next((s for s in it["m"]["settings"] if s["key"] == k), None) if it["m"] else None
        if spec is None:
            raise Err(f"{pid} has no setting {str(k)[:40]!r}")
        if v is None or v == "":
            new[k] = None
        elif _path_ok(spec["type"], v):
            new[k] = v
        else:
            raise Err(f"{k}: give {'the full path of a file' if spec['type'] == 'file' else 'the full path of a program, or its name'}")

    def change(entries):
        if on:
            cut = (it["m"]["turn"] or {}).get("cut")
            for o in items:  # one tag, one plugin: the turn cuts a block by its tag
                if cut and o["id"] != pid and not o["error"] and (o["m"]["turn"] or {}).get("cut") == cut and _entry(entries, o["id"]).get("on") is True:
                    raise Err(f"the tag <{cut}> is already used by {o['id']}; turn that one off first")
        e = dict(_entry(entries, pid))
        if on is not None:
            e["on"] = on
        if new:
            s = dict(e["settings"]) if isinstance(e.get("settings"), dict) else {}
            for k, v in new.items():
                s.pop(k, None) if v is None else s.__setitem__(k, v)
            e["settings"] = s
        entries[pid] = e

    edit_plugins(change)
    if on is False:
        stop_calls(pid)  # a call that began before the switch ends with it
    return plugins_view()


def plugin_page(pid, name):
    """page.mjs or page.css of a plugin that is on, else None (off, bad, missing, not a plain file or over 1 MB)."""
    if name not in PAGE_TYPES or not isinstance(pid, str):
        return None
    items, _, _ = plugin_scan()
    it = next((i for i in items if i["id"] == pid), None)
    if it is None or not it["on"] or name not in it["have"]:
        return None
    try:
        d = _open_dir(it["dir"], pid)
        try:
            fd = _open_plain(d, name)
        finally:
            os.close(d)
        return None if fd is None else _read_fd(fd, PAGE_MAX)
    except (OSError, Err):
        return None


def _capture(p, timeout, limit):
    """run_group's capture mode: stdout up to `limit` bytes and stderr's tail, read from threads. Kills the whole group at the timeout,
    over the limit, or when a child still holds the pipes after the program ended. Returns stdout; raises TimeoutExpired, Err (too
    long) or CalledProcessError (with stderr's tail)."""
    out, tail, over = bytearray(), bytearray(), []

    def kill():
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
        del tail[:-4096]

    ts = [threading.Thread(target=drain, args=(p.stdout, grab_out), daemon=True), threading.Thread(target=drain, args=(p.stderr, grab_err), daemon=True)]
    for t in ts:
        t.start()
    try:
        p.wait(timeout)
    except subprocess.TimeoutExpired:
        kill()
        raise
    finally:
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
    """POST /api/plugin-call: runs `python -I <folder>/server.py <call>` with {"settings", "args"} as one line of JSON on stdin and
    gives its stdout back as (body, content type): JSON that parses, or audio/…, never anything else. A plugin that is off, a call
    it doesn't have, a second call while one runs (after `wait` s), a non-zero exit, a timeout and too much output are Err."""
    if not isinstance(pid, str) or not isinstance(call, str):
        raise Err("no plugin or call given")
    c = _Call()
    with CALLS_LOCK:  # registered before the switch is read, so a plugin turned off from here on kills this call
        PLUGIN_CALLS.setdefault(pid, set()).add(c)
    try:
        items, entries, _ = plugin_scan()
        it = next((i for i in items if i["id"] == pid), None)
        if it is None or not it["on"]:
            raise Err(f"plugin {pid[:40]!r} is off")
        spec = it["m"]["calls"].get(call)
        if spec is None or "server.py" not in it["have"]:
            raise Err(f"{pid} has no call {call[:40]!r}")
        e = _entry(entries, pid)
        try:
            line = json.dumps({"settings": {s["key"]: v for s in it["m"]["settings"] for v in [_setting_value(s, e)] if v}, "args": args}, allow_nan=False) + "\n"
        except (ValueError, RecursionError):
            raise Err("the call's arguments are not JSON")
        if len(line) > CALL_IN_MAX:
            raise Err("the call's arguments are too big")
        with CALLS_LOCK:
            lock = CALL_LOCKS.setdefault((pid, call), threading.Lock())
        if not lock.acquire(timeout=spec["wait"]):
            raise Err(f"busy: another {call} call is running")
        kind = "json" if spec["reply"] == "application/json" else "audio"
        try:
            now, why = plugin_state()
            if c.dead or why or _entry(now, pid).get("on") is not True:  # turned off while it waited, here or by another server on this root
                raise Err(f"{pid} was turned off")  # shortcut: a call already running on another server ends at its own timeout, not at the switch
            out = run_group([sys.executable, "-I", str(it["dir"] / pid / "server.py"), call], spec["timeout"], line.encode(),
                            limit=CALL_OUT_MAX[kind], on_start=_call_start(c), env={**os.environ, "PATH": turn_path()})
        except subprocess.TimeoutExpired:
            raise Err(f"{call} took over {spec['timeout']:g} s and was stopped")
        except subprocess.CalledProcessError as x:
            if c.dead:  # killed by the switch
                raise Err(f"{pid} was turned off")
            last = [l for l in bytes(x.stderr or b"").decode("utf-8", "replace").splitlines() if l.strip()]
            raise Err("".join(ch for ch in (last[-1].strip() if last else f"{call} failed (exit {x.returncode})")[:300] if ch >= " " and ch != "\x7f"))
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
