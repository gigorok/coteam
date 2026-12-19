"""The roster: locks, hire/fire and the per-member settings (model, effort, groups, icon, permanent, hue)."""
# Before you change this, read docs/dev/teams.md and docs/dev/clis.md.
import hashlib
import json
import os
import re
import shutil
import subprocess
import uuid
from contextlib import contextmanager, suppress
from pathlib import Path

from . import core
from .core import *
from .settings import *


# busy() holds the run lock for an instant, so a drainer waits that out before it takes "held" for an answer.
# shortcut: a probe suspended for longer than this still wins; the next send or `coteam resume` starts the message then
PROBE_WAIT = 0.5


def busy(name):
    """Is a drainer (or fire) holding the run lock? A shared lock, so two probes at once don't see each other as busy."""
    with locked(f"{name}.run", block=False, shared=True) as got:
        return not got


def roster():
    try:
        return json.loads(path("roster.json").read_text())
    except FileNotFoundError:
        return {}


@contextmanager
def edit_roster():
    with locked("roster"):
        r = roster()
        yield r
        write_json(path("roster.json"), r, indent=2)


HUES = 12  # as many avatar colours as the page's list


def give_hues(r):
    """Give every member without a colour slot one: first the active ones, in roster order, each the slot the fewest active
    members use (ties: the lowest); then the fired ones, counting everyone, so an archived team isn't all one colour.
    A stored slot never changes."""
    for m in sorted((m for m in r.values() if "hue" not in m), key=lambda m: m["state"] != "active"):
        m["hue"] = free_hue(r, m["state"] != "active")


def free_hue(r, count_fired=False):
    used = [m.get("hue") for m in r.values() if count_fired or m["state"] == "active"]
    return min(range(HUES), key=used.count)


def hued_roster():
    """roster() with every colour slot filled, storing the ones a roster from before them lacks when that is free to do:
    never for an archived team (read-only; the same roster gets the same slots), nor while someone holds the roster lock
    (hire does for a whole git checkout, and the server is single-threaded): a later read stores them."""
    r = roster()
    if all("hue" in m for m in r.values()):
        return r
    if not archived(core.HOME):
        try:
            with locked("roster", block=False) as got:
                if got:
                    r = roster()
                    give_hues(r)
                    write_json(path("roster.json"), r, indent=2)
        except (OSError, Err):  # a sandboxed member's `coteam ls` can't write the roster
            pass
    give_hues(r)  # a no-op on a stored roster
    return r


def member(name, r=None):
    m = (roster() if r is None else r).get(check_name(name))
    if not m or m["state"] != "active":
        raise Err(f"no active member named {name}")
    return m


def log(name, frm, text, kind="msg", **extra):
    with open_safe(path("logs", f"{name}.jsonl"), "a") as f:
        f.write(json.dumps({"ts": now(), "from": frm, "kind": kind, "text": text, **extra}) + "\n")


def init():
    for d in ("roles", "groups", "status", "logs", "locks", "queue", "worktrees"):
        os.close(dir_fd(path(d), make=True))
    for f, text in (("shared.md", "# Shared context for every member\n"), ("log.md", "# Team log\n")):
        if not path(f).exists():
            write_safe(path(f), text)
    if "lead" not in roster():
        hire("lead", (APP / "lead.md").read_text())


def check_effort(cli, effort):
    """The level to store: None for none, "" or "default" (the CLI's default), else the level if this CLI takes it."""
    effort = None if effort in (None, "", "default") else effort
    if effort and effort not in EFFORTS[cli]:
        raise Err(f"bad effort {effort!r} for {cli}; use one of {', '.join(EFFORTS[cli])}")
    return effort


# shortcut: rough emoji check (no letters, digits, spaces or control chars, at most 8 code points); not a real grapheme check
def check_icon(icon):
    """The icon to store: None for none, "" or "default", else the stripped emoji."""
    if icon in (None, "", "default"):
        return None
    icon = icon.strip() if isinstance(icon, str) else icon
    if not isinstance(icon, str) or not icon or len(icon) > 8 or re.search(r"[\s\x00-\x1f\x7f-\x9f]|[A-Za-z0-9]", icon):
        raise Err(f"bad icon {icon!r}; use one emoji")
    return icon


# first keyword found in the role wins; the lead is matched by name or role in icon_of
ICONS = [("test", "🧪"), ("qa", "🧪"), ("review", "🔍"), ("doc", "📝"), ("fix", "🔧"), ("bug", "🔧"), ("design", "🎨"),
         ("page", "🎨"), ("ui", "🎨"), ("server", "🛠️"), ("api", "🛠️"), ("advis", "💬")]


def icon_of(name, m, role):
    """A member's icon: the one set at hire, else a guess from the role (computed on read, never stored)."""
    if m.get("icon"):
        return m["icon"]
    role = role.lower()
    if name == "lead" or role.startswith("team lead"):
        return "🧭"
    return next((i for k, i in ICONS if re.search(r"\b" + k, role)), "👤")


def split_groups(text):
    """"a, b" as typed -> ["a", "b"]."""
    return list(dict.fromkeys(g.strip() for g in text.split(",") if g.strip()))


def check_groups(groups):
    for g in groups:
        check_name(g)


def check_cli(cli, here=True, lead=False, box=None):
    if cli not in CLIS:
        raise Err(f"cli must be one of {', '.join(CLIS)}")
    missing = {"codex": "codex CLI not found: install Codex (https://github.com/openai/codex) or hire with --cli claude",
               "claude": "claude CLI not found: install Claude Code or set its path in the app settings",
               "agy": "agy CLI not found: install Antigravity or set its path in the app settings"}[cli]
    if here and not lead and not cli_on(cli):  # the same answer /api/config gives; members already on it keep running
        raise Err(f"{cli} is turned off in the app settings: turn it on there or hire with another --cli"
                  if config().get(cli, {}).get("on") is False or cli == "agy" else missing)  # agy is off until switched on
    # shortcut: a relative COTEAM_CODEX/COTEAM_CLAUDE is resolved against the server's cwd here, the member's workdir in the turn; use an absolute path
    if here and not lead and not cli_installed(cli):  # turned on in the settings but its binary is gone: every turn would fail
        raise Err(missing)
    # box: whether the team the member goes to is sandboxed (new_team: the settings it will get); None: the current team
    if cli == "agy" and here and (sandbox_on() if box is None else box):  # its sandbox isn't mapped yet (docs/dev/clis.md): the turn refuses it too
        raise Err(AGY_SANDBOX)


def check_hire(role, groups, cli, model, effort, icon=None, lead=False, here=True, box=None):
    """Validate a member's fields; returns the effort to store. lead: every team gets one, so a Claude turned off doesn't block it.
    here=False: for a template, which may be used on another machine, so the CLI needn't be on or installed here."""
    check_icon(icon)
    if not isinstance(role, str) or not isinstance(model or "", str) or not isinstance(effort or "", str) \
            or not isinstance(groups, (list, tuple)):
        raise Err("bad member: role, model and effort must be text, groups a list")
    if model and not MODEL.fullmatch(model):
        raise Err(f"bad model {model!r}")
    if cli in CLIS:
        effort = check_effort(cli, effort)
    check_groups(groups)
    if not role.strip():
        raise Err("a role is required")
    check_cli(cli, here=here, lead=lead, box=box)
    return effort


def app_defaults(cli, model, effort):
    """The model and effort a hire gets: the app's defaults fill what it names none of; "default" is the CLI's own."""
    if cli in CLIS:
        model, effort = model or config().get(cli, {}).get("model") or None, effort or config().get(cli, {}).get("effort") or None
    return None if model == "default" else model, effort  # "default" as set_model takes it; it beats the app's


NO_HIRING = "the personal assistant can't have members of its own; hire into a team (--team)"


def hire(name, role, repo=None, groups=(), cli="claude", model=None, effort=None, permanent=False, icon=None):
    display, name = name.strip(), to_id(name)
    if core.TEAM == "assistant" and name != "lead":  # the lead is the assistant itself; members it already has stay
        raise Err(NO_HIRING)
    model, effort = app_defaults(cli, model, effort)
    effort = check_hire(role, groups, cli, model, effort, icon, lead=name == "lead")
    if name == "you":  # its messages would read as the human's
        raise Err("a member can't be named 'you': that is you, the human")
    with edit_roster() as r:
        if r.get(name, {}).get("state") == "active":
            raise Err(f"{display} is already on the team")
        workdir = core.HOME
        branch = f"coteam-{core.TEAM}/{name}"  # same member name in two teams
        info = team_info(core.HOME)
        if not repo and name != "lead":  # the lead coordinates from the team folder
            repo = info.get("repo")
        if repo:
            repo = Path(repo).expanduser().resolve()
            # hire runs outside a member's sandbox and git runs a repo's hooks and config, so no repo a member could have made
            if sandbox_on() and str(repo) not in {info.get("repo"), *(x.get("repo") for x in r.values())}:
                raise Err("with the sandbox on, --repo must be the team's repo or one a member already works in")
            workdir = path("worktrees", name)
            os.close(dir_fd(workdir.parent, make=True))
            if workdir.is_symlink():  # git would check out through it, anywhere
                raise Err(f"{workdir} is a symlink; remove it first")
            base = [info["base"]] if info.get("base") and str(repo) == info.get("repo") else []
            g = ["git", "-C", str(repo)]
            # a fired member's branch is kept on purpose: rehiring continues on it (never reset)
            old = subprocess.run([*g, "rev-parse", "--verify", "-q", f"refs/heads/{branch}"], capture_output=True).returncode == 0
            # a member can plant worktrees/<name> (a symlink) after the check above: check out in a folder no member can
            # write (the root and teams/ are outside every team's folder), then move it in; a rename never follows a symlink
            stage = core.ROOT / "teams" / f".stage-{core.TEAM}-{os.getpid()}" / name  # same basename: git names its worktrees/<name> by it
            os.close(dir_fd(stage.parent, make=True))
            res = subprocess.run([*g, "worktree", "add", *([str(stage), branch] if old else ["-b", branch, str(stage), *base])],
                                 capture_output=True, text=True)
            if res.returncode:
                raise Err(f"git worktree add failed: {res.stderr.strip()}")
            src, dst = dir_fd(stage.parent), dir_fd(workdir.parent)
            try:  # not `git worktree move`: it moves into an existing folder or a symlink's target
                os.rename(name, name, src_dir_fd=src, dst_dir_fd=dst)  # a symlink or full folder there: ENOTDIR, ENOTEMPTY
            except OSError as e:
                raise Err(f"{workdir} appeared during the checkout ({e.strerror}); the checkout is left in {stage}") from None
            finally:
                os.close(src), os.close(dst)
            stage.parent.rmdir()
            res = subprocess.run([*g, "worktree", "repair", str(workdir)], capture_output=True, text=True)
            if res.returncode:
                raise Err(f"git worktree repair failed: {res.stderr.strip()}")
        give_hues(r)  # before the new member counts
        hue = r[name]["hue"] if name in r else free_hue(r)  # a re-hire keeps its colour
        write_safe(path("roles", f"{name}.md"), role.strip() + "\n")
        write_safe(path("status", f"{name}.md"), "new: just hired\n")
        r[name] = {"display": display, "cli": cli, "model": model or None, "effort": effort or None, "icon": check_icon(icon), "hue": hue, "permanent": bool(permanent) or None, "repo": str(repo) if repo else None, "workdir": str(workdir), "groups": list(groups),
                   "branch": branch if repo else None,
                   # codex and agy pick their own ids; we learn it from the first turn
                   "session_id": str(uuid.uuid4()) if cli == "claude" else None, "started": False, "state": "active",
                   "hired_at": now(), "hired_by": who(), "gen": uuid.uuid4().hex}
    log(name, "coteam", f"hired by {who()}", "event")
    return name


def set_auto_label(name, on):
    """Turn the member's automatic labelling on or off (absent: on). Off: no note asks it, no tag is read; labels already picked stay."""
    if type(on) is not bool:
        raise Err("on must be true or false")
    with edit_roster() as r:
        member(name, r)["auto_label"] = on
    try:
        log(name, "coteam", f"automatic labels turned {'on' if on else 'off'} by {who()}", "event")
    except (Err, OSError):
        pass  # the switch is saved: a log that can't be written (a member can break its own) must not make the answer say otherwise


def set_model(name, model):
    """Change a member's model; it applies from their next turn. None or "default" means the CLI's default."""
    model = None if model in (None, "", "default") else model
    if model and not MODEL.fullmatch(model):
        raise Err(f"bad model {model!r}")
    with edit_roster() as r:
        # last_model is the old model's; clear it so the label shows the new one until the next turn
        member(name, r).update(model=model, last_model="")
    log(name, "coteam", f"model set to {model or 'default'} by {who()}", "event")


def set_icon(name, icon):
    """Change a member's icon. None or "default" goes back to the guess from the role."""
    icon = check_icon(icon)
    with edit_roster() as r:
        member(name, r)["icon"] = icon
    log(name, "coteam", f"icon set to {icon or 'default'} by {who()}", "event")


def set_effort(name, effort):
    """Change a member's effort level; it applies from their next turn. None or "default" means the CLI's default."""
    with edit_roster() as r:
        effort = check_effort(member(name, r)["cli"], effort)
        member(name, r)["effort"] = effort
    log(name, "coteam", f"effort set to {effort or 'default'} by {who()}", "event")


def session_token(m):
    """What the page's switch confirmation names: changes on a rehire, a switch and a Codex member's first session, and
    doesn't give away the CLI's resume id. gen: per hire and switch (members hired before it: hired_at)."""
    return hashlib.sha256(json.dumps([m.get("gen") or m.get("hired_at"), m.get("session_id")]).encode()).hexdigest()[:16]


def set_cli(name, cli, session=None):
    """Move a member between claude, codex and agy. Their next turn starts a fresh session: the CLIs can't read each other's.
    session: the session_token the page's confirmation was for; None doesn't check."""
    from .clis import default_model
    from .messages import kick, log_quiet, log_quietly, queued
    check_cli(cli)
    model, effort = app_defaults(cli, None, None)
    if model and not MODEL.fullmatch(model):
        raise Err(f"bad model {model!r}")
    effort = check_effort(cli, effort)
    with locked("roster"):
        r = roster()
        m = member(name, r)
        if session is not None and session != session_token(m):  # rehired, or switched or started since
            raise Err(f"{name} has a new session since you confirmed; nothing was switched")
        if m.get("cli", "claude") == cli:
            raise Err(f"{name} already runs on {cli}")
        with locked(f"{name}.run", block=False) as free:  # saved while held, so no turn starts on a half-switched member
            if not free:
                raise Err(f"{name} is working; stop them first")
            waiting = queued(name)
            # shortcut: a shutdown that saw our hold as busy can still read an old .drain before this unlinks it and TERM
            # that stale pid; the same gap as drain()'s (see halt())
            drop_run_files(name)
            m.update(cli=cli, model=model, effort=effort, last_model="", suggestion="",
                     session_id=str(uuid.uuid4()) if cli == "claude" else None, started=False, gen=uuid.uuid4().hex)
            # the old session's: its window size, and the instructions codex has already been given
            m.pop("window", None), m.pop("context_hash", None)
            write_json(path("roster.json"), r, indent=2)
            # the switch is saved: nothing from here on may report it as failed
            with suppress(Err, OSError):
                unlink_safe(path("logs", f"{name}.commands.json"))  # claude's slash commands, as of the old session
    log_quietly(name, f"cli set to {cli} by {who()}; starts a new session")
    try:
        if queued(name) > waiting:  # sent while we held the run lock: its drainer may have given up. What waited before stays parked
            kick(name)
    except (Err, OSError) as e:
        log_quiet(name, f"queued, but no drainer started: {e}")


def set_groups(name, groups):
    """Replace a member's groups; it applies from their next turn."""
    check_groups(groups)
    with edit_roster() as r:
        member(name, r)["groups"] = groups
    log(name, "coteam", f"groups set to {', '.join(groups) or 'none'} by {who()}", "event")


def member_groups():
    """Every group with its file or a member: [{name, text, members}]. An archived team lists its fired members too.
    A group whose file can't be read whole is left out, so the page can't save an empty or cut text over it."""
    files, bad = {}, set()
    try:  # a member can plant a symlink or fifo here (the folder too), and the server must neither follow nor hang on it
        d = dir_fd(path("groups"))
    except FileNotFoundError:
        entries = []
    else:
        try:
            entries = os.listdir(d)
        finally:
            os.close(d)
    for f in entries:
        g = f[:-3]
        if f.endswith(".md") and NAME.fullmatch(g):
            text = read_group(g)
            if text is None:
                bad.add(g)
            else:
                files[g] = text
    all_ = bool(archived(core.HOME))
    who_in = [(m.get("display", n), m["groups"]) for n, m in roster().items() if all_ or m["state"] == "active"]
    return [{"name": g, "text": files.get(g, ""), "members": [d for d, gs in who_in if g in gs]}
            for g in sorted({*files, *(g for _, gs in who_in for g in gs)} - bad)]


def save_group(name, text, new=False):
    """Write groups/<name>.md. new: a name as typed, which must not have a file yet. Returns the group's id."""
    name = to_id(name) if new else check_name(name)
    text = text.strip() + "\n"
    if len(text.encode()) > GROUP_MAX:
        raise Err(f"a group's text can be at most {GROUP_MAX // 1024} KB")
    # shortcut: last save wins, like shared.md: a page left open can overwrite the lead's newer edit; compare mtimes if that bites
    try:
        with open_safe(path("groups", f"{name}.md"), "x" if new else "w") as f:  # "x": no gap between the check and the write
            f.write(text)
    except FileExistsError:
        raise Err(f"group {name} already exists") from None
    return name


def set_permanent(name, on):
    with edit_roster() as r:
        member(name, r)["permanent"] = on or None
    log(name, "coteam", f"permanent {'on' if on else 'off'} by {who()}", "event")


GIT_TIMEOUT = 30  # seconds for fire's git worktree remove


def drop_run_files(name):
    """Call holding the member's run lock: no drainer or turn is alive, so the pid files are stale, and shutdown (which
    takes a held lock for a drainer) or stop would signal whatever process has those pids now."""
    for f in ("drain", "pid"):
        unlink_safe(run_file(f"{name}.{f}"))


def fire(name, lead_ok=False, force=False, keep_queue=False):
    if name == "lead" and not lead_ok:
        raise Err("the lead can't be fired")
    with locked("roster"):  # not edit_roster: one save, before the cleanup, so a failing later save can't fail a done fire
        r = roster()
        m = member(name, r)
        if m.get("permanent") and not force:
            raise Err(f"{name} is permanent; use `coteam permanent {name} off` or fire --force")
        with locked(f"{name}.run", block=False) as free:  # held through the save and cleanup: no drainer can start a turn meanwhile
            if not free:
                raise Err(f"{name} is working; stop them first")
            # shortcut: halt() TERMs the drainer, then reads .pid; if we take the lock in between and unlink it, that turn's CLI outlives
            # shutdown (it exits once its stdin closes, or on its own); close the gap in halt if it shows up
            drop_run_files(name)
            m.update(state="fired", fired_at=now())
            write_json(path("roster.json"), r, indent=2)  # saved before the queue is cleared: a send after that sees fired
            # the cleanup stays under the roster lock: hire holds it too, so a quick rehire can't get its queue or worktree removed
            with locked(f"{name}.queue"):  # a racing drop() must not rewrite the file after it is gone
                if not keep_queue:  # the assistant turned off: what waits for it runs after Turn on
                    unlink_safe(path("queue", f"{name}.jsonl"))
            note = ""
            if m["repo"] and sandbox_on():
                # its clean check runs git status in the worktree and its submodules, whose config a sandboxed member wrote
                note = f"worktree kept at {m['workdir']}: the team is sandboxed, so coteam runs no git in it; remove it by hand"
            elif m["repo"]:
                # without --force git refuses to drop uncommitted work, so nothing is lost
                # shortcut: runs inside the server's request (up to GIT_TIMEOUT per worktree; archive fires every member), so the page waits; move it to a drainer-like process if that bites
                try:  # a stuck git (a hook, a lock) must not hold the roster lock for long
                    res = subprocess.run(["git", "-C", m["repo"], "worktree", "remove", m["workdir"]], capture_output=True, text=True, timeout=GIT_TIMEOUT)
                    note = (f"worktree removed, branch {m.get('branch') or 'coteam/' + name} kept" if res.returncode == 0
                            else f"worktree kept at {m['workdir']}: {res.stderr.strip()}")
                except subprocess.TimeoutExpired:
                    note = f"worktree kept at {m['workdir']}: git worktree remove took over {GIT_TIMEOUT} s; remove it by hand"
    log(name, "coteam", f"fired by {who()}" + (f"; {note}" if note else ""), "event")
    return note
