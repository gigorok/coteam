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
    hire() dicts) replaces the template's list."""
    tpl = load_template(template) if template is not None else {"settings": {}, "members": []}
    changes = {**{k: str(v) for k, v in tpl["settings"].items() if v is not None}, **(changes or {})}
    changes.pop("name", None)  # the label is the name; a rename is a settings change
    members = tpl["members"] if members is None else members
    if not isinstance(members, list) or not all(isinstance(m, dict) and str(m.get("name") or "").strip()
                                                and str(m.get("role") or "").strip() for m in members):
        raise Err("members must be a list of {name, role, ...}")
    for m in members:
        check_hire(m["role"], m.get("groups") or [], m.get("cli") or "claude", m.get("model"), m.get("effort"), m.get("icon"))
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
    for m in members:  # shortcut: a hire() failing midway leaves the team with some members; roll back if that bites
        hire(m["name"], m["role"], None, m.get("groups") or (), m.get("cli") or "claude", m.get("model"), m.get("effort"), bool(m.get("permanent")), m.get("icon"))
    return core.TEAM


def template_path(name):
    return core.ROOT / "templates" / (to_id(name, True) + ".json")


def ship_templates():
    """Copy each template shipped in the repo into ROOT/templates once, so it is a plain template like the user's own: the
    names copied are kept in .shipped, so a deleted or renamed one never comes back and a later coteam's new one still
    arrives once. A template already there under that name is kept."""
    d = core.ROOT / "templates"
    ship = sorted(p.stem for p in (APP / "templates").glob("*.json"))

    def done():
        try:
            v = json.loads((d / ".shipped").read_text())
            return [n for n in v if isinstance(n, str)] if isinstance(v, list) else []
        except (OSError, ValueError):
            return []
    if set(ship) <= set(done()):
        return
    os.close(dir_fd(d, make=True))
    with locked(None, at=d / ".shipped.lock"):  # two servers can share a root
        have = done()
        for n in ship:
            if n not in have:
                if not (d / f"{n}.json").exists():
                    replace_safe(d / f"{n}.json", (APP / "templates" / f"{n}.json").read_text())
                have.append(n)
        write_json(d / ".shipped", have)


def load_template(name):
    ship_templates()
    try:
        return json.loads(template_path(name).read_text())
    except (OSError, ValueError):
        raise Err(f"no template named {name}") from None


def templates():
    ship_templates()
    return [{"name": p.stem, "members": len(load_template(p.stem)["members"])} for p in sorted((core.ROOT / "templates").glob("*.json"))]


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


def put_template(name, st, members, old_name=None):
    """Write a template whole from the page's editor (not from a team): settings as team settings minus repo/base/name, members
    checked as new_team checks them, except that a CLI off here is fine (new_team moves it). old_name: rename it."""
    p = template_path(name)
    if not isinstance(st, dict) or not all(isinstance(v, (str, int, float)) and not isinstance(v, bool) or v is None for v in st.values()):
        raise Err("settings must be an object of text or numbers")
    if {"repo", "base", "name"} & set(st):
        raise Err("a template has no repo, base or name setting")
    st = {k: v for k, v in clean_settings({k: str(v) for k, v in st.items() if v is not None}).items() if v is not None}
    if not isinstance(members, list) or not all(isinstance(m, dict) and isinstance(m.get("name"), str) and m["name"].strip() for m in members):
        raise Err("members must be a list of {name, role, ...}")
    mems = []
    for m in members:
        cli = m.get("cli") or "claude"
        effort = check_hire(m.get("role"), m.get("groups") or [], cli, m.get("model"), m.get("effort"), m.get("icon"), here=False)
        mems.append({"name": m["name"].strip(), "role": m["role"].strip(), "cli": cli, "model": m.get("model") or None, "effort": effort or None,
                     "groups": list(m.get("groups") or []), "permanent": m.get("permanent") is True, **({"icon": m["icon"]} if m.get("icon") else {})})
    ids = [to_id(m["name"]) for m in mems]
    if len(set(ids)) < len(ids) or {"lead", "you"} & set(ids):
        raise Err("member names must be unique and not 'lead' or 'you'")
    old = template_path(old_name) if old_name else p
    if old != p:
        load_template(old_name)  # a clear error when it's missing
        if p.exists():
            raise Err(f"a template named {p.stem} already exists")
    os.close(dir_fd(p.parent, make=True))
    write_json(p, {"settings": st, "members": mems}, indent=2)
    if old != p:
        unlink_safe(old)
    return p.stem


def delete_template(name):
    load_template(name)  # a clear error when it's missing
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
