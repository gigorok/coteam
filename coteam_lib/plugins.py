"""Plugins: folders with a plugin.json (and page.mjs, page.css, server.py), found and checked here, switched on in plugins.json,
their programs run one call at a time. See design/plugins/PLAN.md."""
# Before you change this, read docs/dev/plugins.md.
import collections
import contextlib
import fcntl
import functools
import json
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
import unicodedata
from datetime import datetime, timedelta, timezone
from urllib.parse import quote

from . import core
from .core import *
from .roster import *

PLUGIN_API = 1  # rises only when something that exists changes its meaning, not when something is added
PLUGIN_FILES = ("page.mjs", "page.css", "server.py")  # fixed names: no path ever comes from a manifest
PLUGIN_KEYS = ("api", "name", "about", "settings", "calls", "turn", "theme", "events", "run")
EVENTS = ("answer", "needs")  # what core writes to a plugin's feed when its manifest asks
# what a theme may set: the colour variables of app.css's :root (a test compares the two)
THEME_COLOURS = ("bg", "panel", "raise", "line", "text", "muted", "work", "done", "block", "queue", "idle", "claude", "codex", "focus", "on-focus", "sunk", "on-work", "on-color")
# half -> its selector. Dark is "not light": under a plain :root, light would get the dark colours app.css doesn't set again (claude, codex).
THEME_HALVES = {"dark": ":root:not([data-theme=light])", "light": ":root[data-theme=light]"}
THEME_VALUE = re.compile(r"#[0-9a-fA-F]{3}([0-9a-fA-F]{3})?")  # no url(), names or functions: nothing to load, nothing to escape the rule
SETTING_KEYS = ("key", "label", "type", "hint", "default")
SETTING_TYPES = ("file", "program", "text", "secret")
TEXT_MAX = 500  # characters of a `text` or `secret` setting
CALL_KEYS = ("timeout", "wait", "reply")
TURN_KEYS = ("note", "fields", "cut", "always")
PAGE_TYPES = {"page.mjs": "text/javascript; charset=utf-8", "page.css": "text/css; charset=utf-8"}
SETTING_KEY = re.compile(r"[a-z][a-z0-9_]{0,30}")
FIELD_VALUE = re.compile(r"[A-Za-z0-9_-]{1,40}")
REPLY = re.compile(r"application/json|audio/[a-z0-9.+-]{1,40}")
MANIFEST_MAX = 64 * 1024
TAIL_MAX = 4096  # bytes of a call's stderr kept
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


def _value_ok(t, v):
    """A setting's value: a path (a program's bare name too), or one line without control characters for `text` and `secret`."""
    if not isinstance(v, str) or v == "":
        return False
    if t in ("text", "secret"):
        return len(v) <= TEXT_MAX and not any(unicodedata.category(c) in ("Cc", "Cs", "Zl", "Zp") for c in v)
    return good_path(v) and (t == "program" or v.startswith("/"))


def _value_kind(t):
    return {"file": "the full path of a file", "program": "the full path of a program, or its name"}.get(t, f"one line of at most {TEXT_MAX} characters")


def _alone(found):
    """A theme is colours only, or Settings could not say so."""
    raise Err("a theme may have no other part: " + ", ".join(f"`{x}`" for x in found))


def _theme(t):
    """A manifest's `theme` -> ({half: {name: colour}} of the names core knows, a note on the names it skipped, or None)."""
    if not isinstance(t, dict) or not t:
        raise Err("theme must be an object with dark and/or light")
    if set(t) - set(THEME_HALVES):
        _newer(f"theme.{k}" for k in set(t) - set(THEME_HALVES))
    out, skipped = {}, set()
    for half, colours in t.items():
        if not isinstance(colours, dict):
            raise Err(f"theme.{half} must be an object of colours")
        for k, v in colours.items():
            if not isinstance(v, str) or not THEME_VALUE.fullmatch(v):
                raise Err(f"theme.{half}.{k[:40]} must be #rgb or #rrggbb")
        out[half] = {k: colours[k] for k in THEME_COLOURS if k in colours}
        skipped |= set(colours) - set(THEME_COLOURS)
    names = [f"`{k[:40]}`" for k in sorted(skipped)]
    return out, "skipped, coteam has no such colour: " + ", ".join(names[:10] + ["…"] * (len(names) > 10)) if names else None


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
    out = {"name": _text(m.get("name", ""), "name", 60), "about": _text(m.get("about", ""), "about", 300), "settings": [], "calls": {}, "turn": None, "theme": None, "note": None, "events": [], "run": False}
    if "theme" in m:
        other = [k for k in ("settings", "calls", "turn", "events", "run") if k in m]
        if other:
            _alone(other)
        out["theme"], out["note"] = _theme(m["theme"])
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
        if "default" in s and t == "secret":
            raise Err(f"settings[{i}]: a secret has no default")
        if "default" in s and not _value_ok(t, d):
            raise Err(f"settings[{i}].default must be " + {"file": "an absolute path", "program": "an absolute path or a program name"}.get(t, _value_kind(t)))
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
        if "always" in t:
            if not (isinstance(t["always"], bool) or t["always"] == "assistant"):
                raise Err('turn.always must be true, false or "assistant"')
            turn["always"] = t["always"]
        out["turn"] = turn
    events = m.get("events", [])
    if not isinstance(events, list) or not all(isinstance(e, str) for e in events):
        raise Err("events must be a list of names")
    if set(events) - set(EVENTS):
        _newer(f"event {e}" for e in set(events) - set(EVENTS))
    out["events"] = events
    out["run"] = m.get("run", False)
    if not isinstance(out["run"], bool):
        raise Err("run must be true or false")
    return out


def _open_dir(root, pid):
    """fd of root/pid, opened without following a symlink at either step; OSError if it isn't a plain folder."""
    rfd = os.open(root, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
    try:
        return os.open(pid, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW, dir_fd=rfd)
    finally:
        os.close(rfd)


def read_plugin(pid, root, shipped):
    """One folder -> the listing's item (id, name, about, shipped, path, parts, error, note), plus `m`, what check_manifest took of it."""
    show = pid.encode("utf-8", "replace").decode()[:60]
    it = {"id": show, "name": show, "about": "", "shipped": shipped, "path": str(root / pid).encode("utf-8", "replace").decode(),
          "parts": [], "error": None, "note": None, "m": None, "dir": root}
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
        if m["theme"] is not None and have:
            _alone(have)
        if (m["calls"] or m["run"]) and "server.py" not in have:
            raise Err(f"{'calls need' if m['calls'] else 'run needs'} a server.py")
        it.update(name=m["name"] or show, about=m["about"], note=m["note"], m=m, have=have,
                  parts=[p for p, on in (("page", any(f.startswith("page.") for f in have)), ("turn", m["turn"] is not None), ("program", "server.py" in have),
                                         ("theme", m["theme"] is not None)) if on])
    except Err as e:
        it["error"] = str(e)
    except Exception as e:  # one folder's check never hides the others
        it["error"] = f"can't be checked ({type(e).__name__})"
    return it


def _state(name):
    """(entries of a JSON file in the root, why): why is None, or what is wrong with the file. A missing file is no entries."""
    p = core.ROOT / name
    try:
        with open_safe(p, "rb") as f:
            raw = f.read(STATE_MAX + 1)
    except FileNotFoundError:
        return {}, None
    except (Err, OSError) as e:
        return {}, f"{name} can't be read ({e})"
    try:
        if len(raw) > STATE_MAX:
            raise ValueError("over 1 MB")
        entries = json.loads(raw.decode("utf-8"), parse_float=finite, parse_constant=finite)  # 1e999 too: it would be saved as Infinity
        if not isinstance(entries, dict):
            raise ValueError("not a JSON object")
    except (ValueError, RecursionError) as e:
        return {}, f"{name} is damaged ({e or 'too deeply nested'})"
    return entries, None


def plugin_state():
    """plugins.json: when it is damaged, every plugin is off and no save goes through."""
    return _state("plugins.json")


def secret_state():
    """plugin-secrets.json, {id: {key: value}} of the `secret` settings: the one place they are kept."""
    return _state("plugin-secrets.json")


def _entry(entries, pid):
    e = entries.get(pid)
    return e if isinstance(e, dict) else {}


def _is_on(e, m):
    """`on` in the entry, and not one given to a theme by a folder that holds code now: the human never saw its trust note."""
    return e.get("on") is True and (e.get("theme") is not True or m["theme"] is not None)


def _setting_value(spec, e, secret):
    """e: the plugin's entry of plugins.json; secret: its entry of plugin-secrets.json."""
    s = secret if spec["type"] == "secret" else e.get("settings")
    v = s.get(spec["key"]) if isinstance(s, dict) else None
    return v if _value_ok(spec["type"], v) else spec.get("default", "")


def _settings_of(m, pid, entries, secrets):
    """{key: value} of the settings that have one, as a program gets them."""
    return {s["key"]: v for s in m["settings"] for v in [_setting_value(s, _entry(entries, pid), _entry(secrets, pid))] if v}


def _scrub(text, secrets):
    """Hides the secrets a program was given in what core passes on from it (an error, a stderr line): each as it is, as
    quote(v, safe="") writes it and as JSON escapes it. No other form is looked for."""
    forms = {f for v in secrets.values() if isinstance(v, str) and v
             for f in (v, quote(v, safe="", errors="replace"), json.dumps(v)[1:-1])}  # replace: a hand-edited lone surrogate
    for f in sorted(forms, key=len, reverse=True):
        text = text.replace(f, "•••")
    return text


def _line(text, secrets):
    """A program's stderr line, fit to show: no control characters (first: one inside a secret would hide it from the scrub), its
    secrets out (before the cut, which could leave half of one), 300 at most."""
    text = "".join(ch for ch in text if unicodedata.category(ch) not in ("Cc", "Cs", "Zl", "Zp"))  # what no secret can hold
    return _scrub(text.strip(), secrets)[:300]


def _found(spec, v):
    if spec["type"] == "text":
        return True
    if spec["type"] == "secret" or not v:
        return bool(v)
    if spec["type"] == "program" and "/" not in v:
        return shutil.which(v, path=turn_path()) is not None
    return os.path.isfile(v) and (spec["type"] == "file" or os.access(v, os.X_OK))


def plugin_scan():
    """Every plugin, with `on` as plugins.json says (false for all of them when the file is damaged), and (entries, why)."""
    entries, why = plugin_state()
    items, themed = [], False
    for pid, root, shipped in plugin_folders():
        it = read_plugin(pid, root, shipped)
        it["on"] = bool(not why and not it["error"] and _is_on(_entry(entries, pid), it["m"]))
        if it["on"] and it["m"]["theme"] is not None:  # a hand-edited file may switch on two: the first one is the theme
            it["on"], themed = not themed, True
        items.append(it)
    return items, entries, why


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
        out.append(it)
    return {"plugins": out, "error": "; ".join(filter(None, (why, secrets_why))) or None}


def _edit(name, change, perm=None):
    """A JSON file in the root read, `change(entries)`, written whole (a crash leaves the old file), under a lock of its own. Entries
    and keys core doesn't know stay as they are. A damaged file is refused, never written over: fix or delete it by hand."""
    with locked(None, block=False, wait=1, at=core.ROOT / f"{name}.lock") as ok:  # two servers can share a root
        if not ok:
            raise Err("the plugin settings are being saved elsewhere; try again")
        entries, why = _state(name)
        if why:
            raise Err(f"{why}; fix or delete {core.ROOT / name}, nothing was saved")
        change(entries)
        try:  # what the next read would refuse is not written
            text = json.dumps(entries, indent=2, allow_nan=False) + "\n"
        except (ValueError, RecursionError):
            raise Err("the plugin settings can't be saved as JSON, nothing was saved")
        if len(text) > STATE_MAX:  # ASCII: characters are bytes
            raise Err(f"{name} would be over 1 MB, nothing was saved")
        replace_safe(core.ROOT / name, text, perm=perm)


def edit_plugins(change):
    _edit("plugins.json", change)


def edit_secrets(change):
    _edit("plugin-secrets.json", change, 0o600)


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


def theme_css():
    """GET /theme.css: the colours of the theme that is on, written here from checked values only; empty without one."""
    theme = next((i["m"]["theme"] for i in plugin_scan()[0] if i["on"] and i["m"]["theme"] is not None), {})
    # accent-color: radios and checkboxes follow the theme's --focus. Only in a half the theme has, so the other stays coteam's own
    return "".join(f"{sel} {{ {' '.join(f'--{k}: {v};' for k, v in theme[half].items())} accent-color: var(--focus); }}\n" for half, sel in THEME_HALVES.items() if theme.get(half))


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


# What a plugin's `turn` part does to a turn (design/plugins/PLAN.md, section 2): a note added to the prompt of a page message
# that asked for it (with `always`: of every turn that answers the human, or only the personal assistant's), a tag whose block is cut from the answer, and a feed the block's text goes to. Nothing here may fail or delay a turn.
FEED_MAX = 1024 * 1024  # bytes of a feed: the newest half stays when it grows past this
FEED_PAGE = 50  # items a read gives at most
FEED_WAIT = 1.0  # seconds a turn waits for a feed's lock before it gives its item up
FEED_KEYS = ("ts", "team", "team_name", "member", "display", "topic", "turn")
CUT_MAX = 1000  # characters of a cut block that go on
EVENT_MAX = 16_000  # characters of an `answer` or `needs` item that go on
NOTE_MAX = 4000  # characters of a finished note; a longer one is no note


def turn_plugins():
    """{id: turn part} of the plugins that are on and have one. Any trouble at all is {}: no note, and the turn goes on."""
    try:
        return {i["id"]: i["m"]["turn"] for i in plugin_scan()[0] if i["on"] and i["m"] and i["m"]["turn"]}
    except Exception:
        return {}


def on_plugin(pid):
    """pid if it is a plugin that is on, else None, as on any trouble: a message is worth more than its mark."""
    try:
        return pid if any(i["id"] == pid and i["on"] and i["m"] for i in plugin_scan()[0]) else None
    except Exception:
        return None


def event_plugins(kind):
    """The ids of the plugins that are on and ask for this kind of event."""
    return [i["id"] for i in plugin_scan()[0] if i["on"] and i["m"] and kind in i["m"]["events"]]


def asked_plugins(raw, parts):
    """The queue line's / page's `plugins` -> {id: {field: word}}: only plugins that are in `parts` (on, with a turn) and only fields
    their manifest names, with a short word for a value. Anything else is dropped, never refused: a plugin that is there asked, even with no fields."""
    out = {}
    if isinstance(raw, dict):
        for pid, given in raw.items():
            t = parts.get(pid) if isinstance(pid, str) else None
            if t is not None:
                out[pid] = {f: v for f, v in given.items() if f in t["fields"] and isinstance(v, str) and FIELD_VALUE.fullmatch(v)} if isinstance(given, dict) else {}
    return out


def with_always(asked, parts, assistant=False):
    """`asked` and the plugins whose turn part says `always`, by id; `"assistant"` counts only for the personal assistant's lead
    (assistant). One summary per answer: one of them with a `cut` is left out where the turn already asks for a block."""
    out = dict(asked)
    cut = any("cut" in parts[p] for p in out)
    for pid in sorted(parts):
        t = parts[pid]
        if pid not in out and (t.get("always") is True or assistant and t.get("always") == "assistant") and not (cut and "cut" in t):
            out[pid] = {}
            cut = cut or "cut" in t
    return out


def turn_note(t, given):
    """The manifest's note after "\n\n" ("" when it has none), each {field} replaced by the text listed for the word given (`*`: any other word, {value} its
    word; the `""` text when there is no word or it isn't listed and there is no `*`). Only manifest text and one checked word get in, and
    only the note's own placeholders are replaced, in one pass (a text put in for one field can't bring in another's). Too long: no note."""
    def fill(m):
        texts = t["fields"][m[1]]
        w = given.get(m[1])
        return texts.get(w) if w in texts else texts["*"].replace("{value}", w) if w and "*" in texts else texts.get("", "")
    note = re.sub("{(" + "|".join(map(re.escape, t["fields"])) + ")}", fill, t["note"]) if t["fields"] else t["note"]
    return "\n\n" + note if note and len(note) <= NOTE_MAX else ""


def cut_tags(tags):
    return [t for t in tags if isinstance(t, str) and NAME.fullmatch(t)] if isinstance(tags, list) else []  # the roster is coteam's own; cheap to check


@functools.lru_cache(maxsize=64)
def _cut_res(tag):
    t = re.escape(tag)
    head = ""
    for ch in reversed(tag):  # "<" and the tag's name begun: "<", "<a", "<as" ... "<aside"
        head = f"(?:{re.escape(ch)}{head})?"
    # shortcut: a literal <tag> in prose, with no backtick after it, holds back the rest of a draft until the answer arrives
    return (re.compile(rf"<{t}>((?:(?!</?{t}>).)*)</{t}>\s*\Z", re.S),  # only the last one, at the very end
            re.compile(rf"<{head}\Z|<{t}>(?:(?!</?{t}>)[^`])*(?:</{t}>\s*)?\Z"))  # a draft holds back a tag being written, or the block at its end


def hold_back(text, tags):
    """A draft without a cut tag being written or a block at its end: each tag's once (the last block), as split_cuts does."""
    left = cut_tags(tags)
    while True:  # one tag's tail may sit behind another's
        for tag in left:
            new = _cut_res(tag)[1].sub("", text)
            if new != text:
                text = new
                left.remove(tag)
                break
        else:
            return text


def split_cuts(text, tags):
    """(the text to show, {tag: its summary}) for the blocks at the very end of text, whatever their order. A text that is only blocks
    shows the whole words of the first block that has any (only each summary in the dict is capped at CUT_MAX), or the text itself if none has."""
    said, orig, first = {}, text, ""
    tags = cut_tags(tags)
    while True:
        for tag in tags:
            m = _cut_res(tag)[0].search(text)
            if m and tag not in said:
                words = " ".join(m[1].split())
                said[tag] = words[:CUT_MAX]
                first = words or first  # found from the end: the last one set is the first in the text
                text = text[:m.start()].rstrip()
                break
        else:
            return text or first or orig, said


def feed_path(pid):
    if not isinstance(pid, str) or not NAME.fullmatch(pid):
        raise Err("no such plugin")
    return core.ROOT / "feeds" / f"{pid}.jsonl"


def feed_text(p):
    """A feed's text: "" for a file that isn't there. Anything else that fails (open_safe's Err: a cut racing the read, or a
    file that isn't plain) is retried once, then raised: it is not an empty feed, so a cursor must not take it for one."""
    for i in range(2):
        try:
            with open_safe(p, "r") as f:
                return f.read()
        except FileNotFoundError:
            return ""
        except Err:
            if i:
                raise
            time.sleep(0.05)


def feed_items(text):
    """A feed's items (ids rising), shape-checked: the file is coteam's own, but a damaged line is skipped like a log's."""
    out = []
    for line in text.splitlines():
        try:
            e = log_entry(line)
        except ValueError:
            continue
        if isinstance(e, dict) and type(e.get("id")) is int and isinstance(e.get("text"), str) and (not out or e["id"] > out[-1]["id"]):
            out.append({k: e.get(k) if isinstance(e.get(k), str) else None for k in (*FEED_KEYS, "kind")} | {"id": e["id"], "text": e["text"]}
                       | ({"summary": e["summary"]} if isinstance(e.get("summary"), str) else {}))
    return out


def feed_add(pid, fields, text, kind="cut", until=None, summary=""):
    """Append one item to a plugin's feed, feeds/<id>.jsonl in the root (`GET /api/plugin-feed`). Turns run in processes of their own,
    so it is a file: one lock, ids rising by one, the newest half kept when it grows. `fields` are FEED_KEYS' values, as of now (a renamed,
    fired or archived member is no lookup later). Best effort: a failure here never fails the turn, and a lock held for FEED_WAIT gives
    the item up rather than stall the turn's events (`until`, a time.monotonic() value, is one deadline for several writes of a result). The lines are plain json.dumps (ASCII escapes), so a lone surrogate or U+2028 in a
    text or name can't fail the write or split a line; a last line a crash left without its newline is ended first, so it can't swallow this one.
    shortcut: a deleted file restarts the ids at 1; a page holding a higher cursor is told the new end and skips what came since."""
    with contextlib.suppress(Err, OSError, ValueError):  # a ValueError (a bad character) never fails the turn either
        p = feed_path(pid)
        os.close(dir_fd(p.parent, make=True))
        with locked(None, block=False, wait=FEED_WAIT if until is None else max(0, until - time.monotonic()), at=p.with_name(p.name + ".lock")) as got:
            if not got:
                return
            old = feed_text(p)
            items = feed_items(old)
            item = {"id": items[-1]["id"] + 1 if items else 1, "ts": now(), "kind": kind, **{k: fields.get(k) for k in FEED_KEYS if k != "ts"}, "text": text,
                    **({"summary": summary} if summary else {})}
            with open_safe(p, "a") as f:
                f.write(("\n" if old and not old.endswith("\n") else "") + json.dumps(item) + "\n")
            if p.stat().st_size > FEED_MAX:
                replace_safe(p, "".join(json.dumps(i) + "\n" for i in items[len(items) // 2:] + [item]))


def plugin_feed(pid, after=None):
    """{next, items}: a plugin's items after the cursor `after` (the `next` of an earlier answer), FEED_PAGE at most. Without a
    cursor only `next`, so history is never read; a cursor past the end (the file was replaced) gets the end back. A feed that
    can't be read is an error (Err), never an empty feed, so a cursor never goes back for it."""
    items = feed_items(feed_text(feed_path(pid)))
    end = items[-1]["id"] if items else 0
    if after is None:
        return {"next": end}
    new = [i for i in items if i["id"] > after][:FEED_PAGE]
    return {"next": new[-1]["id"] if new else min(after, end), "items": new}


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
