"""Shared by every coteam module: constants, the current team (TEAM, HOME), name checks, the team readers and the safe file writes.

The mutable names (ROOT, TEAM, HOME, CLAUDE_DIR, CODEX_DIR) are read as core.X from other modules: use_team() and the
tests change them, and a star-imported copy would go stale.
"""
# Before you change this, read docs/dev/sandbox.md.
import fcntl
import functools
import json
import math
import os
import re
import shutil
import stat
import time
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path

APP = Path(__file__).resolve().parent.parent


@functools.lru_cache(maxsize=None)  # git runs on first use only, once per process
def version():
    """`git describe` of the checkout this code runs from; "unknown" outside git."""
    import subprocess
    if not (APP / ".git").exists():  # a copy inside another repo would report that repo's tag
        return "unknown"
    env = {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}  # GIT_DIR would redirect the lookup
    def git(*args):
        return subprocess.run(["git", "-C", str(APP), "--no-optional-locks", *args], capture_output=True, encoding="utf-8", errors="replace", timeout=2, env=env, check=True).stdout.strip()
    try:
        # not `describe --dirty`: it rewrites the index under index.lock whatever the flags, and a kill there leaves the lock
        tag = git("describe", "--tags", "--always")
        return tag + ("-dirty" if git("status", "--porcelain", "-uno") else "") if tag else "unknown"
    except (OSError, subprocess.SubprocessError):
        return "unknown"


def turn_path():
    """The PATH a member's turn runs with (the coteam checkout first); hire looks codex up on it too."""
    return f"{APP}{os.pathsep}{os.environ.get('PATH', '')}"
SELF = APP / "coteam"  # the CLI script: _drain runs it again; the script sets core.SELF to its real path (a copy may be renamed)
ROOT = Path(os.environ.get("COTEAM_HOME", Path.home() / "coteam")).expanduser().resolve()
# The team in use (use_team sets it): every team lives in ROOT/teams/<id>; ROOT holds only what is global.
TEAM, HOME = None, None
AUTOCOMPACT = 400_000  # tokens: where Claude members compact on their own (the page colours ctx against it)
CLIS = ("claude", "codex", "agy")  # agy: Google's Antigravity CLI; off until the human switches it on
TERMINALS = ("Terminal", "iTerm", "Ghostty", "Alacritty")  # the Terminal button's app (macOS); unset: Auto
AWAKE_MODES = ("off", "agent", "on")  # keep the computer awake: never, while a member works, while `coteam ui` runs; unset: off
AGY_SANDBOX = "agy can't run sandboxed yet: turn the team's sandbox off or use another CLI"  # its sandbox isn't mapped (docs/dev/clis.md)
# shortcut: effort levels per CLI, from `claude --help` and codex's models_cache.json (every cached model takes these); update by hand
EFFORTS = {"claude": ("low", "medium", "high", "xhigh", "max"), "codex": ("low", "medium", "high", "xhigh", "max"),
           "agy": ("low", "medium", "high", "xhigh")}  # agy: the level is the last part of a model's slug
# USD per 1M tokens (input, cached input, output) at OpenAI API list prices; Codex reports tokens only, so its $ comes from here.
# shortcut: prices by hand from https://developers.openai.com/api/docs/pricing on 2026-11-11 (standard tier, up to 272K input; the
# long-context surcharge is not applied); update when OpenAI changes them. A model not listed gets no $ (tokens only).
CODEX_PRICES = {"gpt-6-astra": (10, 1, 50), "gpt-6.1-sol": (2, .10, 10), "gpt-6.1-terra": (1, .05, 5), "gpt-6-luna": (.10, .01, .50),
                "gpt-6-sol": (2, .20, 10), "gpt-5.6-sol": (4, .40, 20), "gpt-5.6-terra": (2, .20, 12), "gpt-5.6-luna": (.20, .02, 1.20)}
# Where the CLIs keep session files; same env vars and defaults as the CLIs themselves.
CLAUDE_DIR = Path(os.environ.get("CLAUDE_CONFIG_DIR", Path.home() / ".claude")).expanduser()
CODEX_DIR = Path(os.environ.get("CODEX_HOME", Path.home() / ".codex")).expanduser()
AGY_DIR = Path(os.environ.get("COTEAM_AGY_HOME", Path.home() / ".gemini" / "antigravity-cli")).expanduser()  # agy has no env var of its own for it
NAME = re.compile(r"[a-z][a-z0-9-]{0,30}")  # ids: folders, branches, `coteam` commands
MODEL = re.compile(r"[\w.:/\[\]-]{1,80}")  # an alias (sonnet, fable) or a full id (claude-opus-5-5[1m])
TEAM_ID = re.compile(r"[a-z0-9][a-z0-9-]{0,30}")  # team and template ids may start with a digit
LABEL = re.compile(r"[A-Za-z][A-Za-z0-9 _-]{0,47}")  # display names, e.g. "Web team"
TEAM_LABEL = re.compile(r"[A-Za-z0-9][A-Za-z0-9 _-]{0,47}")  # teams and templates may start with a digit: "1plus1 web-app"


class Err(Exception):
    pass


def path(*parts):
    return HOME.joinpath(*parts)


# A sandboxed member can write most of its team folder, so it can plant a symlink (to team.json, ~/.zshrc, ...) where coteam,
# which runs unsandboxed, writes next. Every write under ROOT goes through these: no symlink below ROOT, plain files only.
def dir_fd(d, make=False):
    """An fd for folder d under ROOT, opened one part at a time without following symlinks (make: create missing parts)."""
    parts = Path(d).relative_to(ROOT).parts  # lexical: a ".." would walk out of ROOT
    if ".." in parts:
        raise Err(f"{d} is not a plain folder under {ROOT}; coteam won't use it")
    if make:
        ROOT.mkdir(parents=True, exist_ok=True)
    fd = os.open(ROOT, os.O_RDONLY | os.O_DIRECTORY)
    try:
        for part in parts:
            if make:
                try:
                    os.mkdir(part, dir_fd=fd)
                except FileExistsError:
                    pass
            nfd = os.open(part, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW, dir_fd=fd)
            os.close(fd)
            fd = nfd
    except OSError as e:
        os.close(fd)
        if isinstance(e, FileNotFoundError):
            raise
        raise Err(f"{d} is not a plain folder (a symlink?); coteam won't write there") from None
    return fd


def open_safe(p, mode="w", perm=0o644):
    """open(p, mode) under ROOT ("w", "a", "wb", "ab", "x", "r", "rb", "r+b": read and write in place, no truncating, no creating): refuses a symlink anywhere below ROOT, a hard link, a fifo.
    "x" creates only (FileExistsError); reading a missing file is FileNotFoundError. perm: of a file made now."""
    p, d = Path(p), dir_fd(Path(p).parent)
    read = mode[0] == "r"
    flags = (os.O_RDWR if "+" in mode else os.O_RDONLY) if read else os.O_WRONLY | os.O_CREAT | (os.O_EXCL if "x" in mode else 0) | (os.O_APPEND if "a" in mode else 0)
    try:
        for i in range(5):
            try:
                fd = os.open(p.name, flags | os.O_NOFOLLOW | os.O_NONBLOCK, perm, dir_fd=d)
                break
            except FileNotFoundError:  # macOS: two processes creating the same file at once can get ENOENT
                if i == 4 or read:
                    raise
    except OSError as e:
        if isinstance(e, FileExistsError) or read and isinstance(e, FileNotFoundError):
            raise
        raise Err(f"{p} is not a plain file (a symlink?); coteam won't {'read' if read else 'write to'} it") from None
    finally:
        os.close(d)
    st = os.fstat(fd)
    if not stat.S_ISREG(st.st_mode) or st.st_nlink != 1:  # a hard link to team.json is as bad as a symlink
        os.close(fd)
        raise Err(f"{p} is not a plain file (a hard link?); coteam won't {'read' if read else 'write to'} it")
    if "w" in mode:
        os.ftruncate(fd, 0)
    text = "b" not in mode  # UTF-8, not the locale's, both ways; a bad byte read is replaced, as a member may write any
    return os.fdopen(fd, mode, encoding="utf-8" if text else None, errors="replace" if text and read else None)


def write_safe(p, text):
    with open_safe(p) as f:
        f.write(text)


def unlink_safe(p):
    """p.unlink(missing_ok=True) that never goes through a symlinked folder."""
    try:
        d = dir_fd(Path(p).parent)
    except FileNotFoundError:
        return
    try:
        os.unlink(Path(p).name, dir_fd=d)
    except FileNotFoundError:
        pass
    finally:
        os.close(d)


def now():
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def who():
    return os.environ.get("COTEAM_MEMBER", "you")


def finite(s):
    """A JSON number or constant; NaN and the infinities (1e999 too) are ValueError: a browser can't parse them back."""
    n = float(s)
    if not math.isfinite(n):
        raise ValueError("not a finite number")
    return n


def log_entry(line):
    """json.loads for a line of a member's log, which the member can write. coteam's lines are flat, so one with a nested
    value is damaged (ValueError): deep nesting overflows the parser, or later the encoder that sends it to the page. So is
    one with a number the page can't parse."""
    try:
        e = json.loads(line, parse_float=finite, parse_constant=finite)
    except RecursionError:
        raise ValueError("nested too deep") from None
    if isinstance(e, dict) and any(isinstance(v, (dict, list)) for v in e.values()):
        raise ValueError("a nested value")
    return e


# shortcut: no size cap, a huge file goes whole into the prompt and the page (log.md is read here too); cap it like read_group if one gets that big
def read(*parts, strip=True, strict=False):
    """A team file's text, or "" when it's missing or not a plain file. A member can plant a symlink or fifo there (the folder
    too), and neither a turn nor the server may follow it or hang on it. strict: only a missing file reads as "", a bad one
    raises Err; for reads where taking it as empty would lose data or skip a check."""
    try:
        with open_safe(path(*parts), "r") as f:
            return f.read().strip() if strip else f.read()
    except FileNotFoundError:
        return ""
    except Err:
        if strict:
            raise
        return ""
    except OSError as e:
        if strict:
            raise Err(f"can't read {path(*parts)}: {e.strerror}") from None
        return ""


# shortcut: a longer group file is skipped by turns and left off the page (cut short, a Save would truncate it); raise this if a real one gets there
GROUP_MAX = 64 * 1024  # bytes


def read_group(name):
    """groups/<name>.md, or None when it can't be read whole. A member can plant a symlink or fifo there (the folder too),
    and neither a turn nor the server may follow it or hang on it."""
    try:
        with open_safe(path("groups", f"{name}.md"), "rb") as f:
            data = f.read(GROUP_MAX + 1)
        return data.decode().strip() if len(data) <= GROUP_MAX else None
    except (Err, OSError, UnicodeDecodeError):
        return None


def first_line(text):
    return text.split("\n", 1)[0]


def check_name(name, team=False):
    if not isinstance(name, str) or not (TEAM_ID if team else NAME).fullmatch(name):
        raise Err(f"bad name {name!r}: use a-z, 0-9 and '-'" + ("" if team else ", starting with a letter"))
    return name


def to_id(label, team=False):
    """A display name or an id -> the id: 'Web team' -> 'web-team', 'rita' -> 'rita'."""
    label = label.strip() if isinstance(label, str) else ""
    if not (TEAM_LABEL if team else LABEL).fullmatch(label):
        raise Err(f"bad name {label!r}: use letters, digits, spaces, '-' and '_'" + ("" if team else ", starting with a letter"))
    return check_name(re.sub(r"[ _-]+", "-", label.lower())[:31].rstrip("-"), team)


def home_of(tid):
    return ROOT / "teams" / tid

def config():
    """App-wide settings, ROOT/config.json: {cli: {on, path, model, effort}, terminal, awake, models: {cli: [id]}}, only the keys the
    human set; {} when missing or bad. Other keys (older versions' tool paths) are ignored, and a save drops them."""
    try:
        c = json.loads((ROOT / "config.json").read_text())
    except (OSError, ValueError):
        return {}
    if not isinstance(c, dict):
        return {}
    # a value of the wrong type (or a path a turn would resolve in the member's workdir) reads as unset
    ok = {"on": lambda x: isinstance(x, bool), "path": good_path, "model": lambda x: isinstance(x, str), "effort": lambda x: isinstance(x, str)}
    own = c.get("models") if isinstance(c.get("models"), dict) else {}  # model ids offered besides the built-in ones
    own = {cli: ids for cli in CLIS if isinstance(v := own.get(cli), list) and (ids := [x for x in v if isinstance(x, str) and MODEL.fullmatch(x) and x != "default"])}
    return {**({"models": own} if own else {}),
            **{cli: {k: x for k, x in v.items() if k in ok and ok[k](x)} for cli, v in c.items() if cli in CLIS and isinstance(v, dict)},
            **({"terminal": c["terminal"]} if c.get("terminal") in TERMINALS else {}),  # the Terminal button's app; unset: Auto
            **({"awake": c["awake"]} if c.get("awake") in AWAKE_MODES else {})}


def good_path(x):
    """A CLI binary path: absolute or a bare name looked up on PATH. A relative one would resolve in the member's workdir,
    where a member could plant the binary that runs before its sandbox applies."""
    return isinstance(x, str) and len(x) < 1024 and not any(ord(c) < 32 or ord(c) == 127 for c in x) and (x.startswith("/") or "/" not in x)


def cli_bin(cli):
    """The binary a turn runs, looked up per use so a changed path needs no restart: env COTEAM_CLAUDE/COTEAM_CODEX/COTEAM_AGY, else the
    config's path, else the bare name."""
    return os.environ.get(f"COTEAM_{cli.upper()}") or config().get(cli, {}).get("path") or cli


def cli_installed(cli):
    return bool(shutil.which(cli_bin(cli), path=turn_path()))  # same PATH as the turn


def cli_on(cli):
    """On if the human said so, else if it's installed (agy: only if the human said so)."""
    on = config().get(cli, {}).get("on")
    return on if isinstance(on, bool) else cli != "agy" and cli_installed(cli)


def write_json(p, data, indent=None):
    # the .tmp of team.json and roster.json is locked in the sandbox, or a member could swap it before the rename
    replace_safe(p, json.dumps(data, indent=indent) + "\n")


def replace_safe(p, text, tmp=None, perm=None):
    """Write a file whole or not at all: a crash mid-write leaves the old file. tmp: where to stage it (default p.tmp), on p's
    filesystem; in a folder members can't write, or one could swap in a symlink between the write and the rename.
    perm: the file's mode, from the moment the staged file exists (a secret)."""
    tmp = Path(tmp or p.with_name(p.name + ".tmp"))
    if perm is None:
        write_safe(tmp, text)
    else:
        unlink_safe(tmp)  # a leftover would keep its own mode
        with open_safe(tmp, "x", perm) as f:
            f.write(text)
    s = dir_fd(tmp.parent)
    try:
        d = dir_fd(p.parent)
        try:
            os.replace(tmp.name, p.name, src_dir_fd=s, dst_dir_fd=d)
        finally:
            os.close(d)
    finally:
        os.close(s)


@contextmanager
def locked(name, block=True, wait=0, shared=False, at=None):
    """flock on locks/<name> (or the file at). Yields False when block=False and someone else still holds it after `wait` seconds."""
    with open_safe(at or path("locks", name), "a") as f:
        deadline = time.monotonic() + wait
        while True:
            try:
                fcntl.flock(f, (fcntl.LOCK_SH if shared else fcntl.LOCK_EX) | (0 if block else fcntl.LOCK_NB))
                break
            except BlockingIOError:
                if time.monotonic() >= deadline:
                    yield False
                    return
                time.sleep(0.01)
        yield True


def run_file(name):
    """A drain's or turn's pid file. Not in locks/, which members can write: stop, halt and shutdown signal these pids."""
    d = ROOT / "teams" / f".run-{TEAM}"  # outside every team's folder; teams() skips it (no roster)
    os.close(dir_fd(d, make=True))
    return d / name


def read_pid(p):
    try:
        pid = int(p.read_text().split("\n")[0])
    except (OSError, ValueError):
        return None
    return pid if pid > 1 else None  # killpg(0) or (-1) would hit us or everything


def team_info(home):
    try:
        return json.loads((home / "team.json").read_text())
    except (OSError, ValueError):
        return {}


def archived(home):
    """When the team was archived, or None. Teams archived before the rename carry 'disbanded' instead."""
    info = team_info(home)
    return info.get("archived") or info.get("disbanded")


def teams(with_archived=False):
    d = ROOT / "teams"
    ids = sorted(t.name for t in d.iterdir()) if d.is_dir() else []
    out = []
    for t in ids:
        home = home_of(t)
        if (home / "roster.json").exists() and (with_archived or not archived(home)):
            out.append({"id": t, "name": team_info(home).get("name", t), **({"archived": archived(home)} if archived(home) else {})})
    return out


def switch_team(team, create=False, archived_ok=False):
    """Switch to a team. An archived team is read-only: only callers that just read pass archived_ok. create: no checks, as
    use_team then makes the team."""
    global TEAM, HOME
    tid = to_id(team, True)
    home = home_of(tid)
    if not create and not (home / "roster.json").exists():
        have = ", ".join(t["id"] for t in teams()) or "none yet"
        raise Err(f"no team named {team} (teams: {have}); create one with `coteam new-team NAME` or pick one with --team")
    if not create and not archived_ok and archived(home):
        raise Err(f"team {team} is archived and read-only; restore it first (`coteam restore {tid}`)")
    TEAM, HOME = tid, home


# Only core.X reads the mutable names: a star-imported copy would go stale after use_team(), so a bare TEAM elsewhere is a NameError.
__all__ = [n for n in globals() if not n.startswith("_") and n not in ("ROOT", "TEAM", "HOME", "CLAUDE_DIR", "CODEX_DIR", "AGY_DIR", "SELF")]
