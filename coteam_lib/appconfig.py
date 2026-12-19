"""The app's settings: the models and efforts on offer, MCP servers, `config.json` and keeping the computer awake."""
# Before you change this, read docs/dev/settings.md and docs/dev/clis.md.
import json
import os
import re
import shutil
import signal
import subprocess
import sys

from . import core
from .core import *
from .settings import *
from .roster import *
from .clis import *
from .teams import *


# Claude Code can't list its models: update this table when one is released (https://code.claude.com/docs/en/model-config)
# shortcut: what the aliases mean on the Anthropic API; on Bedrock or Vertex some are older, set ANTHROPIC_DEFAULT_*_MODEL there
CLAUDE_MODELS = {"opus": ("claude-opus-5-5", "Opus 5.5"), "sonnet": ("claude-sonnet-5-5", "Sonnet 5.5"),
                 "haiku": ("claude-haiku-5-5", "Haiku 5.5"), "fable": ("claude-fable-5-2", "Fable 5.2")}
# agy's model families (`agy models` lists them with an effort each: gemini-helium-low ...): the fallback until a drainer has saved that list
AGY_MODELS = {"gemini-helium": "Gemini Helium", "gemini-4-hydrogen": "Gemini Hydrogen"}
# The default effort per model, from the same page. A model not here: unknown
CLAUDE_EFFORT = {**dict.fromkeys(("claude-opus-5-5", "claude-sonnet-5-5", "claude-haiku-5-5", "claude-fable-5-2"), "medium"),
                 **dict.fromkeys(("claude-fable-5-1", "claude-fable-5", "claude-opus-5", "claude-sonnet-5", "claude-opus-4-8",
                                  "claude-opus-4-6", "claude-sonnet-4-6"), "high"), "claude-opus-4-7": "xhigh"}


def claude_effort(model_id, settings, env):
    """{effort, efforts}: what a member on this model with no effort set runs at (coteam passes no --effort then), None if
    unknown, and the levels the model takes. CLAUDE_CODE_EFFORT_LEVEL, then the user settings' modelSettings and effortLevel,
    then the model's default, all under maxEffortLevel."""
    # shortcut: user settings only; project and managed settings, /effort in a session and an organization's default or cap aren't seen
    # shortcut: a provider id (us.anthropic.claude-opus-4-6-v1:0) matches neither modelSettings.claude-opus-4-6 nor
    # CLAUDE_EFFORT; map those ids when someone runs on Bedrock or Vertex
    canon = lambda m: re.sub(r"-\d{8}$", "", claude_model(m, env)["id"].partition("[")[0])  # noqa: E731
    levels, base = EFFORTS["claude"], canon(model_id)
    default = CLAUDE_EFFORT.get(base)
    efforts = [e for e in levels if not (e == "xhigh" and base.endswith("-4-6"))] if default else None
    per = settings.get("modelSettings")
    per = per if isinstance(per, dict) else {}
    mine = {}
    for k in sorted(per, key=lambda k: k == base):  # an alias or dated key counts; the canonical one last, so it wins
        if canon(k) == base and isinstance(per[k], dict):
            mine.update(per[k])
    cap = mine.get("maxEffortLevel", settings.get("maxEffortLevel"))
    level = env.get("CLAUDE_CODE_EFFORT_LEVEL")
    if level in ("auto", "unset"):
        # no level is sent (the API's own default applies), except under a cap: then the model's default, lowered to it
        level = default if cap in levels[:-1] else None
    elif level not in levels:
        level = mine.get("effortLevel")
        if level not in levels[:-1]:  # settings take no "max"
            level = settings.get("effortLevel")
            # the user settings' top-level key is ignored by Opus 5.5, Fable 5.2 and newer: the ones that default to medium
            if level not in levels[:-1] or default in (None, "medium"):
                level = default
    if level and cap in levels:
        level = levels[min(levels.index(level), levels.index(cap))]
    if level and efforts and level not in efforts:
        level = "high"  # the one gap is xhigh on 4.6: Claude Code takes the highest level below it
    return {"effort": level, "efforts": efforts}


def claude_model(model, env):
    """An alias or an id -> {id, alias, name}. "opus[1m]" keeps its suffix on all three."""
    word, bracket, ctx = model.partition("[")
    alias = word if word in CLAUDE_MODELS else None
    mid = alias and env.get(f"ANTHROPIC_DEFAULT_{alias.upper()}_MODEL") or (CLAUDE_MODELS[alias][0] if alias else word)
    if "[" not in mid:
        mid += bracket + ctx
    base, bracket, ctx = mid.partition("[")
    found = re.fullmatch(r"claude-([a-z]+)-(\d+(?:-\d{1,2})*)(?:-\d{8})?", base)  # claude-opus-5-6 -> Opus 5.6
    name = dict(CLAUDE_MODELS.values()).get(base) or (f"{found[1].capitalize()} {found[2].replace('-', '.')}" if found else base)
    return {"id": mid, "alias": model if alias else None, "name": name + bracket + ctx}


def agy_families():
    """agy's model families {id: {name, efforts}}: the list a drainer saved from `agy models`, else the built-in table."""
    try:
        with open_safe(core.ROOT / "agy-models.json", "r") as f:  # a fifo or a link reads as missing, never hangs the server
            got = json.load(f)
        ok = {k: v for k, v in got.items() if isinstance(k, str) and isinstance(v, dict) and isinstance(v.get("name"), str)
              and isinstance(v.get("efforts"), list) and all(e in EFFORTS["agy"] for e in v["efforts"])}
    except (OSError, Err, ValueError, TypeError, AttributeError, RecursionError):
        ok = {}
    return ok or {k: {"name": v, "efforts": list(EFFORTS["agy"])} for k, v in AGY_MODELS.items()}


def models():
    """GET /api/models. cli: per CLI, `models` to offer (built-in, then the human's own from config.json) and `default`, what no
    model set runs (None if unknown), each {id, alias, name, effort, efforts}: effort is what a member with none set runs at,
    efforts the levels the model takes, both None if unknown. Codex's come from the list the codex CLI caches."""
    try:
        cache = json.loads((core.CODEX_DIR / "models_cache.json").read_text())["models"]
        rows = [m for m in cache if isinstance(m, dict) and isinstance(m.get("slug"), str)]  # a bad row is skipped, not the list
    except (OSError, ValueError, KeyError, TypeError):
        rows = []
    rows.sort(key=lambda m: m["priority"] if isinstance(m.get("priority"), (int, float)) else 99)
    slugs = [m["slug"] for m in rows if m.get("visibility") == "list"]
    by_slug = {m["slug"]: m for m in rows}
    (settings, env), mine = claude_settings(), config().get("models", {})
    effort = codex_key("model_reasoning_effort")

    def claude(m):
        got = claude_model(m, env)
        return {**got, **claude_effort(got["id"], settings, env)}

    def codex(m):
        row = by_slug.get(m, {})
        has, own = row.get("supported_reasoning_levels"), row.get("default_reasoning_level")
        # only the levels coteam can pass (EFFORTS): "ultra" is left out
        efforts = [e for e in EFFORTS["codex"] if any(isinstance(x, dict) and x.get("effort") == e for x in has)] if isinstance(has, list) else None
        return {"id": m, "alias": None, "name": row.get("display_name") or m,
                "effort": effort or (own if isinstance(own, str) else None), "efforts": efforts}

    fams = agy_families()

    def agy(m):  # shortcut: the effort a member runs at without one is agy's own, not read
        f = fams.get(m) or {}
        return {"id": m, "alias": None, "name": f.get("name") or AGY_MODELS.get(m, m), "effort": None, "efforts": f.get("efforts") or list(EFFORTS["agy"])}

    resolve = {"claude": claude, "codex": codex, "agy": agy}
    default = {c: default_model(c) for c in CLIS}
    out = {}
    for cli, built in (("claude", CLAUDE_MODELS), ("codex", slugs), ("agy", fams)):
        offered = [resolve[cli](m) for m in built]
        for m in mine.get(cli, []):
            if m not in [x["alias"] or x["id"] for x in offered]:  # by what a menu submits: an exact id pins, its alias moves
                offered.append(resolve[cli](m))
        d = default[cli]
        out[cli] = {"models": offered, "default": resolve[cli](d) if d != "default" else None}
    return {"cli": out}


def mcp_available():
    """GET /api/mcp: mcp_known for the team's folder, repo and members' workdirs, as [{name, source}]. claude.ai connectors can't
    be picked one by one (their names have spaces), so they load only when the team picks no list."""
    return [{"name": n, "source": s} for n, s in mcp_known([m["workdir"] for m in roster().values() if isinstance(m, dict) and m.get("workdir")])]


def app_config():
    """GET /api/config: per CLI, on, path ("" = the bare name), installed (with the binary turns would run), model and effort
    for hires that name none ("" = the CLI's default); models: per CLI, the ids the human added."""
    c = config()
    return {cli: {"on": cli_on(cli), "path": c.get(cli, {}).get("path", ""), "installed": cli_installed(cli),
                  "model": c.get(cli, {}).get("model", ""), "effort": c.get(cli, {}).get("effort", "")} for cli in CLIS} | {"terminal": c.get("terminal", ""), "awake": c.get("awake", "off"),
                                                                     "models": {cli: c.get("models", {}).get(cli, []) for cli in CLIS}}


AWAKE = {"proc": None, "logged": False}  # the `coteam ui` process's one keep-awake child


def awake_cmd():
    """The command that blocks idle system sleep for as long as this process lives, or None where there is none.
    COTEAM_CAFFEINATE (tests) stands in for caffeinate."""
    fake, me = os.environ.get("COTEAM_CAFFEINATE"), str(os.getpid())
    if fake or sys.platform == "darwin":
        return [fake or "/usr/bin/caffeinate", "-i", "-w", me]
    exe = sys.platform.startswith("linux") and shutil.which("systemd-inhibit")
    # tail ends when the server does, even after a crash; `sleep infinity` would hold the computer awake until reboot
    return [exe, "--what=idle", "--who=coteam", "--why=coteam is running", "tail", f"--pid={me}", "-f", "/dev/null"] if exe else None


def awake_active():
    return bool(AWAKE["proc"]) and AWAKE["proc"].poll() is None  # poll() also reaps one that died


def awake_status():
    return {"mode": config().get("awake", "off"), "active": awake_active(), "supported": awake_cmd() is not None}


def awake_failed(why):
    if not AWAKE["logged"]:  # once until it is no longer wanted: the server retries every tick
        print(f"keep awake: {why}", flush=True)
        AWAKE["logged"] = True


def stop_awake():
    proc, AWAKE["proc"] = AWAKE["proc"], None
    if proc is None:
        return
    if proc.poll() is None:
        try:
            os.killpg(proc.pid, signal.SIGKILL)  # its group: systemd-inhibit's command would outlive it
        except OSError:
            pass
    proc.wait()


def anyone_working():
    for t in teams():
        try:
            use_team(t["id"])  # archived since teams() listed it: Err, go on
            if any(busy(n) for n in roster()):
                return True
        except (Err, ValueError, OSError, TypeError):  # an unreadable team: quietly, this runs every tick
            pass
    return False


def keep_awake():
    """Start or stop the keep-awake child as the `awake` setting wants it now. Never raises: the server loop calls it."""
    try:
        mode = config().get("awake", "off")
        want = mode == "on" or mode == "agent" and anyone_working()
        if not want:
            AWAKE["logged"] = False
            return stop_awake()
        if awake_active():
            return
        if AWAKE["proc"] is not None:
            awake_failed(f"stopped by itself (exit {AWAKE['proc'].returncode})")
        cmd = awake_cmd()
        if cmd:
            AWAKE["proc"] = subprocess.Popen(cmd, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                                             start_new_session=True)
    except Exception as e:  # never take the server down
        awake_failed(f"{type(e).__name__}: {e}")


def save_config(changes):
    """POST /api/config: {cli: {on?, path?, model?, effort?}, terminal?, awake?, models?: {cli: [id]}},
    any subset; checked whole, then only the given keys are saved (a CLI's model list is replaced)."""
    term = changes.get("terminal", False) if isinstance(changes, dict) else False  # False: not given (null is refused below)
    awake = None
    if isinstance(changes, dict) and "awake" in changes:
        awake = changes["awake"]
        if awake not in AWAKE_MODES:
            raise Err(f"unknown awake mode {awake!r}; one of {', '.join(AWAKE_MODES)}")
    mine = {}
    if isinstance(changes, dict) and "models" in changes:
        mine = changes["models"]
        if not (isinstance(mine, dict) and all(cli in CLIS and isinstance(v, list) and all(isinstance(x, str) and MODEL.fullmatch(x) and x != "default" for x in v)
                                               for cli, v in mine.items())):
            raise Err("models must be {cli: [model ids]}, an id being letters, digits and . : / [ ] _ -, at most 80, and not 'default'")
    if isinstance(changes, dict):
        changes = {k: v for k, v in changes.items() if k not in ("terminal", "awake", "models")}
    if not isinstance(changes, dict) or not all(cli in CLIS and isinstance(v, dict) for cli, v in changes.items()):
        raise Err(f"expected {{cli: {{on, path, model, effort}}, terminal}} with cli one of {', '.join(CLIS)}")
    if term is not False and term != "" and term not in TERMINALS:
        raise Err(f"unknown terminal {term!r}; one of {', '.join(TERMINALS)}, or empty for Auto")
    for cli, v in changes.items():
        for k, x in v.items():
            if k == "on" and not isinstance(x, bool):
                raise Err(f"{cli} on must be true or false")
            if k == "path" and not good_path(x):
                raise Err(f"bad {cli} path: give an absolute path or a bare name")
            if k == "model" and x != "" and not (isinstance(x, str) and MODEL.fullmatch(x)):  # what hire takes
                raise Err(f"unknown {cli} model {x!r}")
            if k == "effort" and x != "" and x not in EFFORTS[cli]:
                raise Err(f"unknown {cli} effort {x!r}")
            if k not in ("on", "path", "model", "effort"):
                raise Err(f"unknown setting {cli}.{k}")
    with locked(None, block=False, wait=5, at=core.ROOT / "config.json.lock") as ok:  # two servers can share a root
        if not ok:
            raise Err("the app settings are being saved elsewhere; try again")
        c = config()
        for cli, v in changes.items():
            c[cli] = {**c.get(cli, {}), **v}
        if term is not False:
            c = {k: x for k, x in c.items() if k != "terminal"} | ({"terminal": term} if term else {})
        if awake:
            c["awake"] = awake
        if mine:
            c["models"] = {**c.get("models", {}), **{cli: list(dict.fromkeys(v)) for cli, v in mine.items()}}
        write_json(core.ROOT / "config.json", c, indent=2)  # tmp + rename, the tmp only ever written under the lock
    return app_config()
