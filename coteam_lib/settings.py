"""Team settings (team.json and shared.md) and the sandbox lists built from them."""
# Before you change this, read docs/dev/settings.md and docs/dev/sandbox.md.
import ipaddress
import math
import re
import socket
import subprocess
from pathlib import Path

from . import core
from .core import *


SETTINGS = ("context", "lead_instructions", "repo", "base", "cap_usd", "cap_tokens", "autocompact", "sandbox", "allow_domains", "unsandboxed", "mcp", "folder", "favorite", "character", "name")
MCP_NAME = re.compile(r"[A-Za-z0-9_-]{1,100}")  # what Claude takes as an allowlist serverName


def clean_settings(changes, stored_repo=None):
    """Validate settings given as strings ("" clears one). Returns the values to store; raises Err on bad input."""
    out = {}
    for k, v in changes.items():
        if k not in SETTINGS:
            raise Err(f"unknown setting {k}")
        v = (v or "").strip()
        try:
            v.encode()  # a lone surrogate (half an emoji, cut by a paste) would be saved and then break every turn
        except UnicodeEncodeError:
            raise Err(f"{k} has a broken character (half an emoji?): paste it again") from None
        if k == "name" and (not v or len(v) > 60 or not v.isprintable()):
            raise Err("name must be 1 to 60 characters on one line")
        if k == "character" and (len(v) > 1000 or "\0" in v):
            raise Err("character must be at most 1000 characters")
        if k in ("cap_usd", "cap_tokens", "autocompact") and v:
            try:
                v = float(v) if k == "cap_usd" else int(v)
            except ValueError:
                raise Err(f"{k} must be a number") from None
            if not math.isfinite(v):  # nan/inf would be written as bare NaN/Infinity, not JSON
                raise Err(f"{k} must be a number")
            if v < 0:
                raise Err(f"{k} can't be negative")
            if k == "autocompact" and not 50_000 <= v <= 1_000_000:
                raise Err("autocompact must be between 50000 and 1000000 tokens")
        if k in ("sandbox", "favorite"):  # on/off; stored as "true" or not at all
            if v.lower() not in ("", "on", "off", "true", "false", "yes", "no", "1", "0"):
                raise Err(f"{k} must be on or off")
            v = "true" if v.lower() in ("on", "true", "yes", "1") else ""
        if k in ("allow_domains", "unsandboxed"):  # one per line or comma-separated; stored one per line
            # shortcut: a comma always splits, so an excluded command can't contain one; quote it differently if that bites
            v = "\n".join(dict.fromkeys(x.strip() for x in re.split(r"[\n,]", v) if x.strip()))
        if k == "mcp":  # "" (unset) = every server, as before; "none" = no server; else names, comma-separated or one per line
            names = list(dict.fromkeys(x.strip() for x in re.split(r"[\n,]", v) if x.strip()))
            bad = [n for n in names if not MCP_NAME.fullmatch(n)]
            if bad or len(names) > 100:
                raise Err(f"bad MCP server name {bad[0]!r}: letters, digits, - and _ only" if bad else "at most 100 MCP servers")
            if v and not names:  # "," must not read as "" (every server)
                raise Err("no MCP server names given: name some, none for none, or leave it empty for every server")
            # shortcut: a server literally named "none" can't be picked alone; pick it with another or rename it
            v = "\n".join(names)
        if k == "allow_domains":  # through the proxy these reach the coteam server, which can switch the sandbox off
            # shortcut: a listed name that resolves to 127.0.0.1 (e.g. *.nip.io) still gets through; resolve names here if that matters
            local = [d for d in v.split("\n") if local_host(d)]
            if local:
                raise Err(f"allowed domains can't include {local[0]}: it would reach the coteam server on localhost")
        if k == "folder" and (len(v) > 40 or not v.isprintable()):
            raise Err("folder must be at most 40 characters on one line")
        out[k] = v if v != "" else None
    repo = out["repo"] if "repo" in out else stored_repo  # --base alone checks against the team's repo
    if out.get("repo"):
        repo = out["repo"] = str(Path(repo).expanduser().resolve())
        if subprocess.run(["git", "-C", repo, "rev-parse", "--git-dir"], capture_output=True).returncode:
            raise Err(f"{repo} is not a git repo")
    base = out.get("base")
    if base:
        if not repo:
            raise Err("a base branch needs a repo")
        if subprocess.run(["git", "-C", repo, "rev-parse", "--verify", "--quiet", base + "^{commit}"],
                          capture_output=True).returncode:
            raise Err(f"no branch or commit {base} in {repo}")
    return out


def local_host(d):
    """Whether an allowed-domain entry (maybe with a :port, maybe [IPv6]) names this machine."""
    host = d[1:].partition("]")[0] if d.startswith("[") else d.rpartition(":")[0] if d.count(":") == 1 else d
    host = host.lower().rstrip(".")
    if host in ("*", "localhost") or host.endswith(".localhost") or host.startswith("127."):
        return True
    if host.startswith("*.") and host.rpartition(".")[2].isdigit():  # *.0.0.1 would match 127.0.0.1
        return True
    try:
        ip = ipaddress.ip_address(host)
        ip = getattr(ip, "ipv4_mapped", None) or ip  # ::ffff:127.0.0.1
        return ip.is_loopback or ip.is_unspecified
    except ValueError:
        pass
    try:
        return socket.inet_aton(host)[0] in (0, 127)  # the short forms curl takes too: 127.1, 2130706433, 0x7f.1, 0
    except OSError:
        return False


def check_assistant_sandbox(clean, team):
    """The personal assistant is never sandboxed: turning it, or a domain or command for it, on is refused (clearing is as good as nothing)."""
    if team == "assistant" and any(clean.get(k) for k in ("sandbox", "allow_domains", "unsandboxed")):
        raise Err("the personal assistant has no sandbox: its work (tasks for the leads, new teams, other teams' folders) can't run in one")


def check_character(clean, team):
    """`character` is the personal assistant's alone (the team with id `assistant`)."""
    if "character" in clean and team != "assistant":
        raise Err("character is only for the personal assistant")


def apply_settings(clean):
    """Store settings for the team in use. Context goes to shared.md, the rest to team.json."""
    from .roster import busy, roster
    from .messages import kick, queued
    from .schedules import edit_info
    check_character(clean, core.TEAM)
    check_assistant_sandbox(clean, core.TEAM)
    # a save of only these can't let a waiting turn run, so it must not start an idle member's queued one
    quiet = bool(clean) and set(clean) <= {"favorite", "folder"}
    if "context" in clean:
        write_safe(path("shared.md"), (clean.pop("context") or "") + "\n")
    text = assistant_context() if core.TEAM == "assistant" else ""

    def put(info):
        if text:
            try:
                json.loads(read("team.json", strict=True))
            except ValueError:
                raise Err("team.json can't be read: the assistant's context is not moved into its instructions") from None
            if "lead_instructions" not in clean:  # given, it is what the form showed: the context with them
                info["lead_instructions"] = fold(info.get("lead_instructions"), text)
        for k, v in clean.items():
            if v is None:
                if k != "name":  # a team always keeps its name
                    info.pop(k, None)
            else:
                info[k] = v
    edit_info(put)
    if text:  # after team.json: a crash leaves the text in both places, not in none
        write_safe(path("shared.md"), DEFAULT_SHARED + "\n")
    if quiet:
        return
    for n, m in roster().items():  # a raised spend cap releases waiting messages
        if m["state"] == "active" and queued(n) and not busy(n):
            kick(n)


DEFAULT_SHARED = "# Shared context for every member"  # what shared.md starts with (roster.py): not something anyone wrote


def assistant_context():
    """The text of the assistant's shared.md that its form doesn't show: its context and instructions both go into every turn, so the form has
    only the instructions and this is folded into them (`fold`) when it is saved. "" unless the lead is its only active member: only the
    lead gets lead_instructions, so a legacy member would lose it."""
    from .roster import roster
    if [n for n, m in roster().items() if m["state"] == "active"] != ["lead"]:
        return ""
    first, _, rest = read("shared.md").partition("\n")
    return (rest if first.rstrip() == DEFAULT_SHARED else first + "\n" + rest).strip()


def fold(have, text):
    return have if not text or text in (have or "") else f"{have}\n\n{text}" if have else text


def settings():
    info = team_info(core.HOME)
    if core.TEAM == "assistant":  # shown as the save will leave it; nothing is written here
        text = assistant_context()
        return {"context": "" if text else read("shared.md"), **{k: info.get(k) for k in SETTINGS[1:-1]}, "lead_instructions": fold(info.get("lead_instructions"), text) or None,
                "name": info.get("name") or core.TEAM}
    return {"context": read("shared.md"), **{k: info.get(k) for k in SETTINGS[1:-1] if k != "character" or core.TEAM == "assistant"},
            "name": info.get("name") or core.TEAM}


def sandboxed(team):
    """Whether a team's members run sandboxed (Claude's own sandbox, Codex's workspace-write profile). Never the personal assistant: its
    work (tasks for the leads, new teams, other teams' folders, `git fetch`) can't be done inside one, whatever its team.json says."""
    return team != "assistant" and team_info(core.home_of(team)).get("sandbox") == "true"


def sandbox_on():
    return sandboxed(core.TEAM)


def sandbox_list(k):
    return [x for x in (team_info(core.HOME).get(k) or "").split("\n") if x]


def mcp_servers():
    """The MCP servers the team's Claude turns may use: None for all (no choice made), else a list ([] for none)."""
    v = team_info(core.HOME).get("mcp")
    return None if not isinstance(v, str) or not v else [] if v == "none" else v.split("\n")


def git_dirs(m):
    """(the member's worktree git dir or None, the repo's shared git dir), or None without a repo. Found from the roster's
    repo, never from the .git file or commondir in the worktree: a sandboxed member could point those anywhere."""
    if not m.get("repo"):
        return None
    try:
        r = subprocess.run(["git", "-C", m["repo"], "rev-parse", "--path-format=absolute", "--git-common-dir"],
                           capture_output=True, text=True, timeout=3)
    except (OSError, subprocess.TimeoutExpired):
        return None
    if r.returncode:
        return None
    common, wd = Path(r.stdout.strip()).resolve(), Path(m["workdir"]).resolve()
    for d in (common / "worktrees").glob("*"):
        try:
            p = Path((d / "gitdir").read_text().strip())
        except OSError:
            continue
        if p.name == ".git" and p.parent.resolve() == wd:
            return d, common
    return None, common


# In a folder, git and the CLIs load config and hooks from these, and hooks run outside the sandbox.
CONFIG_FILES = (".git", ".claude", ".mcp.json", ".codex")


def secret_files():
    """The plugins' secrets, with the files a save makes: a sandboxed member may neither write nor read them."""
    return [core.ROOT / f"plugin-secrets.json{x}" for x in ("", ".tmp", ".lock")]


def sandbox_locked(git):
    """Paths a sandboxed member may not write though they sit in a writable folder: the team's settings, roster and spend
    (or the member could switch the sandbox off or skip the cap), and CLI and git config the next turn or an unsandboxed git
    would load; and the root's shared files, the other teams and the pid/stage entries in teams/, which Codex's :workspace
    leaves writable when the root is under /tmp or $TMPDIR. Globs (*) only work for Claude."""
    h, r = Path(core.HOME), Path(core.ROOT)
    # shortcut: teams/ entries are listed at turn start, so one created during the turn stays writable; lock teams/ itself
    # (with the team's own folder carved out) if that bites
    others = sorted(p for p in (r / "teams").iterdir() if p.name != core.TEAM) if (r / "teams").is_dir() else []
    locked = [h / "team.json", h / "roster.json", h / "team.json.tmp", h / "roster.json.tmp", h / "usage.jsonl", core.SELF.parent / "skills",
              *(d / f for d in (h, h / "worktrees", h / "worktrees" / "*") for f in CONFIG_FILES),
              r / "templates", r / "shutdown", r / "limits.json", r / "config.json", r / "config.json.tmp", r / "config.json.lock",
              r / "automations.json", r / "automations.json.tmp", r / "automations.json.lock",
              core.SELF.parent / "plugins", r / "plugins", r / "plugins.json", r / "plugins.json.tmp", r / "plugins.json.lock", r / "feeds", r / "plugin-data", *secret_files(), *others]
    if git:
        locked += [git[1] / "hooks", git[1] / "config", *(git[1] / "worktrees" / "*" / f for f in ("gitdir", "commondir", "config.worktree"))]
    return locked


def autocompact():
    """Tokens where this team's Claude members compact on their own."""
    return team_info(core.HOME).get("autocompact") or AUTOCOMPACT
