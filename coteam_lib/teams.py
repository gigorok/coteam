"""Team lifecycle: switching, creating from a template, saving templates, archive and restore."""
import json
import os

from . import core
from .core import *
from .settings import *
from .roster import *
from .schedules import *


def use_team(team, create=False, archived_ok=False):
    """Switch to a team. An archived team is read-only: only callers that just read pass archived_ok."""
    tid = to_id(team, True)
    home = home_of(tid)
    if not create and not (home / "roster.json").exists():
        have = ", ".join(t["id"] for t in teams()) or "none yet"
        raise Err(f"no team named {team} (teams: {have}); create one with `coteam new-team NAME` or pick one with --team")
    if not create and not archived_ok and archived(home):
        raise Err(f"team {team} is archived and read-only; restore it first (`coteam restore {tid}`)")
    core.TEAM, core.HOME = tid, home
    if create:
        init()
        if not path("team.json").exists():
            write_json(path("team.json"), {"name": team.strip()})


def only_team():
    """The team when none is given: the only one there is."""
    ts = [t["id"] for t in teams()]
    if len(ts) == 1:
        return ts[0]
    raise Err(f"no team given; pick one with --team (teams: {', '.join(ts)})" if ts else "no teams yet; create one with `coteam new-team NAME`")


def new_team(label, changes=None, template=None, members=None):
    """Create a team. template: settings and members come from it; explicit changes win; members (a list of
    hire() dicts) replaces the template's list. Returns (team id, [{name, from, to}] of members moved off a CLI that is off)."""
    tpl = load_template(template) if template is not None else {"settings": {}, "members": []}
    changes = {**{k: str(v) for k, v in tpl["settings"].items() if v is not None}, **(changes or {})}
    changes.pop("name", None)  # the label is the name; a rename is a settings change
    members = tpl["members"] if members is None else members
    if not isinstance(members, list) or not all(isinstance(m, dict) and str(m.get("name") or "").strip()
                                                and str(m.get("role") or "").strip() for m in members):
        raise Err("members must be a list of {name, role, ...}")
    # a member on a CLI that is off moves to claude with its defaults (model, effort); with claude off too, check_hire refuses
    off = [isinstance(m.get("cli"), str) and m["cli"] in CLIS and m["cli"] != "claude" and not cli_on(m["cli"]) and cli_on("claude") and cli_installed("claude") for m in members]
    moved = [{"name": m["name"], "from": m["cli"], "to": "claude"} for m, o in zip(members, off) if o]
    members = [{**m, "cli": "claude", "model": None, "effort": None} if o else m for m, o in zip(members, off)]
    for m in members:  # with the defaults hire() will fill, so a bad one in config.json fails before the team exists
        cli = m.get("cli") or "claude"
        check_hire(m["role"], m.get("groups") or [], cli, *app_defaults(cli, m.get("model"), m.get("effort")), m.get("icon"))
    ids = [to_id(m["name"]) for m in members]
    if len(set(ids)) < len(ids) or {"lead", "you"} & set(ids):
        raise Err("member names must be unique and not 'lead' or 'you'")
    clean = clean_settings(changes)  # before creating anything, so a bad repo leaves no half-made team
    tid = to_id(label, True)
    if tid in (t["id"] for t in teams()):
        raise Err(f"team {label} already exists")
    if (home_of(tid) / "roster.json").exists():
        raise Err(f"team {label} is archived; restore it (`coteam restore {tid}`) or pick another name")
    use_team(label, create=True)
    if clean:
        apply_settings(clean)
    for m in members:  # shortcut: a hire() failing midway (or a CLI turned off since the check above) leaves the team with some members, maybe only the lead; roll back if that bites
        hire(m["name"], m["role"], None, m.get("groups") or (), m.get("cli") or "claude", m.get("model"), m.get("effort"), bool(m.get("permanent")), m.get("icon"))
    return core.TEAM, moved


def template_path(name):
    return core.ROOT / "templates" / (to_id(name, True) + ".json")


def load_template(name):
    # a user template wins over the starter shipped in the repo
    for d in (core.ROOT / "templates", APP / "templates"):
        try:
            return json.loads((d / (to_id(name, True) + ".json")).read_text())
        except (OSError, ValueError):
            pass
    raise Err(f"no template named {name}")


def templates():
    user = {p.stem for p in (core.ROOT / "templates").glob("*.json")}
    names = user | {p.stem for p in (APP / "templates").glob("*.json")}
    return [{"name": n, "members": len(load_template(n)["members"]), **({} if n in user else {"starter": True})} for n in sorted(names)]


def save_template(name, names=None):
    """Save the team in use (settings without repo/base, plus members) as a template; re-saving overwrites."""
    p = template_path(name)
    r = roster()
    if names is None:
        names = [n for n, m in r.items() if m["state"] == "active" and n != "lead"]
    elif not isinstance(names, list):
        raise Err("members must be a list of names")
    names = list(dict.fromkeys(to_id(n) for n in names))  # no duplicates, first order kept
    if "lead" in names:
        raise Err("the lead is always created with the team")
    mems = []
    for n in names:
        m = member(n, r)
        mems.append({"name": m["display"], "role": read(f"roles/{n}.md").strip(), "cli": m["cli"], "model": m.get("model"),
                     "effort": m.get("effort"), "groups": m.get("groups") or [], "permanent": bool(m.get("permanent")),
                     **({"icon": m["icon"]} if m.get("icon") else {})})
    st = {k: v for k, v in settings().items() if k not in ("repo", "base", "folder", "name")}
    os.close(dir_fd(p.parent, make=True))
    write_json(p, {"settings": st, "members": mems}, indent=2)
    return p.stem


def delete_template(name):
    if not template_path(name).exists():
        load_template(name)  # a clear error when it's missing
        raise Err("starter templates can't be deleted; save one with the same name to replace it")
    unlink_safe(template_path(name))
def archive():
    """Fire every member of the team in use, lead included, and mark the team archived (read-only). Its files stay."""
    active = [n for n, m in roster().items() if m["state"] == "active"]
    working = [n for n in active if busy(n)]
    if working:
        raise Err(f"{', '.join(working)} {'is' if len(working) == 1 else 'are'} working; stop them first")
    notes = [f"{n}: {note}" for n in active if (note := fire(n, lead_ok=True, force=True))]
    edit_info(lambda info: info.update(archived=now()))
    return notes


def restore():
    """Bring an archived team back with a fresh lead, the way a new team gets one; other members stay fired."""
    if not archived(core.HOME):
        raise Err(f"team {core.TEAM} is not archived")
    if roster().get("lead", {}).get("state") != "active":  # a retry after a failure past the hire keeps that lead
        hire("lead", (APP / "lead.md").read_text())
    edit_info(lambda info: [info.pop(k, None) for k in ("archived", "disbanded")])  # disbanded: the mark of teams archived before the rename
