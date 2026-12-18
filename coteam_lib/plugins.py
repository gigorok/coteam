"""Plugins: folders with a plugin.json (and page.mjs, page.css, server.py), found and checked here, and plugins.json, which says
which are on; plugin_run.py runs their programs, plugin_turn.py is what a turn uses. See design/plugins/PLAN.md."""
# Before you change this, read docs/dev/plugins.md.
import json
import os
import re
import shutil
import stat
import unicodedata
from urllib.parse import quote

from . import core
from .core import *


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
            for v, text in values.items():  # "" and "*" are none and any other word; "=answer" the id of the member's latest answer
                if v not in ("", "*", "=answer") and not FIELD_VALUE.fullmatch(v):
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
