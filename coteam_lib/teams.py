"""Team lifecycle: switching, creating from a template, saving templates, archive and restore."""
# Before you change this, read docs/dev/teams.md.
import json
import os

from . import core
from .core import *
from .settings import *
from .roster import *
from .schedules import *


def use_team(team, create=False, archived_ok=False):
    """switch_team(), and with create=True make the team: its folders, its lead, its name."""
    switch_team(team, create, archived_ok)
    if create:
        init()
        if not path("team.json").exists():
            write_json(path("team.json"), {"name": team.strip()})


def only_team():
    """The team when none is given: the only one there is. The personal assistant counts only when there is no other."""
    ts = [t["id"] for t in teams()]
    ts = [t for t in ts if t != "assistant"] or ts
    if len(ts) == 1:
        return ts[0]
    raise Err(f"no team given; pick one with --team (teams: {', '.join(ts)})" if ts else "no teams yet; create one with `coteam new-team NAME`")


def new_team(label, changes=None, template=None, members=None):
    """Create a team. template: settings and members come from it; explicit changes win; members (a list of
    hire() dicts) replaces the template's list. Returns (team id, [{name, from, to}] of members moved off a CLI that is off)."""
    tpl = load_template(template) if template is not None else {"settings": {}, "members": []}
    # a star is per team: a template's (hand-written, or saved by an older put_template) is not taken
    changes = {**{k: str(v) for k, v in tpl["settings"].items() if v is not None and k not in ("favorite", "character")}, **(changes or {})}
    changes.pop("name", None)  # the label is the name; a rename is a settings change
    members = tpl["members"] if members is None else members
    if not isinstance(members, list) or not all(isinstance(m, dict) and str(m.get("name") or "").strip()
                                                and str(m.get("role") or "").strip() for m in members):
        raise Err("members must be a list of {name, role, ...}")
    # a member on a CLI that is off or not installed moves to claude with its defaults (model, effort); with claude off too, check_hire refuses
    off = [isinstance(m.get("cli"), str) and m["cli"] in CLIS and m["cli"] != "claude" and not (cli_on(m["cli"]) and cli_installed(m["cli"])) and cli_on("claude") and cli_installed("claude") for m in members]
    moved = [{"name": m["name"], "from": m["cli"], "to": "claude"} for m, o in zip(members, off) if o]
    members = [{**m, "cli": "claude", "model": None, "effort": None} if o else m for m, o in zip(members, off)]
    clean = clean_settings(changes)  # before creating anything, so a bad repo leaves no half-made team
    tid = to_id(label, True)
    box = tid != "assistant" and clean.get("sandbox") == "true"  # the new team's own sandbox, not the current team's
    for m in members:  # with the defaults hire() will fill, so a bad one in config.json fails before the team exists
        cli = m.get("cli") or "claude"
        check_hire(m["role"], m.get("groups") or [], cli, *app_defaults(cli, m.get("model"), m.get("effort")), m.get("icon"), box=box)
    ids = [to_id(m["name"]) for m in members]
    if len(set(ids)) < len(ids) or {"lead", "you"} & set(ids):
        raise Err("member names must be unique and not 'lead' or 'you'")
    check_character(clean, tid)
    check_assistant_sandbox(clean, tid)
    if tid == "assistant" and members:  # before anything is made: hire() would refuse with the team half there
        raise Err(NO_HIRING)
    if tid in (t["id"] for t in teams()):
        raise Err(f"team {label} already exists")
    if (home_of(tid) / "roster.json").exists():
        raise Err(f"team {label} is archived; restore it (`coteam restore {tid}`) or pick another name")
    use_team(label, create=True)
    if clean:
        apply_settings(clean)
    for m in members:  # shortcut: a hire() failing midway (or a CLI turned off since the check above) leaves the team with some members, maybe only the lead; roll back if that bites
        hire(m["name"], m["role"], None, m.get("groups") or (), m.get("cli") or "claude", m.get("model"), m.get("effort"), m.get("icon"))
    return core.TEAM, moved


def template_path(name):
    return core.ROOT / "templates" / (to_id(name, True) + ".json")


def templates_lock():
    """One lock for every write in ROOT/templates (seeding, save, put, delete): two servers can share a root."""
    os.close(dir_fd(core.ROOT / "templates", make=True))
    return locked(None, at=core.ROOT / "templates" / ".lock")


def read_template(p):
    """The template at p, read without following a symlink or hanging on a fifo; Err if missing or bad."""
    try:
        with open_safe(p, "r") as f:
            return json.loads(f.read())
    except (OSError, ValueError, Err):
        raise Err(f"no template named {p.stem}") from None


def ship_templates():
    """Copy each template shipped in the repo into ROOT/templates once, so it is a plain template like the user's own: the
    names copied are kept in .shipped, so a deleted or renamed one never comes back and a later coteam's new one still
    arrives once. A template already there under that name is kept."""
    d = core.ROOT / "templates"
    ship = sorted(p.stem for p in (APP / "templates").glob("*.json"))

    def done():  # only a missing .shipped means nothing shipped yet; a bad one must not bring deleted starters back
        try:
            with open_safe(d / ".shipped", "r") as f:
                v = json.loads(f.read())
            if isinstance(v, list):
                return [n for n in v if isinstance(n, str)]
        except FileNotFoundError:
            return []
        except (OSError, ValueError, Err):
            pass
        return None
    have = done()
    if have is None or set(ship) <= set(have):
        return
    with templates_lock():
        have = done()
        if have is None:
            return
        for n in ship:
            if n not in have:
                try:  # "x": never over a template saved meanwhile
                    with open_safe(d / f"{n}.json", "x") as f:
                        f.write((APP / "templates" / f"{n}.json").read_text())
                except FileExistsError:
                    pass
                have.append(n)
        write_json(d / ".shipped", have)


def load_template(name):
    ship_templates()
    tpl = read_template(template_path(name))
    if isinstance(tpl.get("settings"), dict):  # the old lifetime caps are gone: a template that has them still makes teams
        tpl["settings"] = {k: v for k, v in tpl["settings"].items() if k not in ("cap_usd", "cap_tokens", "cap_day")}
    if isinstance(tpl.get("members"), list):  # `permanent` is gone too: an old template's key is ignored, and leaves at its next save
        tpl["members"] = [{k: v for k, v in m.items() if k != "permanent"} if isinstance(m, dict) else m for m in tpl["members"]]
    return tpl


def templates():
    ship_templates()
    out = []
    for p in sorted((core.ROOT / "templates").glob("*.json")):
        try:
            out.append({"name": p.stem, "members": len(read_template(p)["members"])})
        except Err:  # a symlink, fifo or broken file is left out, not the whole list
            pass
    return out


def save_template(name, names=None):
    """Save the team in use (settings without repo/base, plus members) as a template; re-saving overwrites."""
    p = template_path(name)
    if core.TEAM == "assistant":
        raise Err("a template can't be made of the personal assistant")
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
                     "effort": m.get("effort"), "groups": m.get("groups") or [],
                     **({"icon": m["icon"]} if m.get("icon") else {})})
    st = {k: v for k, v in settings().items() if k not in ("repo", "base", "folder", "favorite", "character", "name")}
    ship_templates()  # first, so it can't land on this save; it takes the same lock
    with templates_lock():
        write_json(p, {"settings": st, "members": mems}, indent=2)
    return p.stem


def put_template(name, st, members, old_name=None):
    """Write a template whole from the page's editor (not from a team): settings as team settings minus name, members
    checked as new_team checks them, except that a CLI off here is fine (new_team moves it). old_name: the template edited (renamed when it differs); without it, create only."""
    p = template_path(name)
    if not isinstance(st, dict) or not all(isinstance(v, (str, int, float)) and not isinstance(v, bool) or v is None for v in st.values()):
        raise Err("settings must be an object of text or numbers")
    if "name" in st:
        raise Err("a template has no name setting")
    given = {k: str(v) for k, v in st.items() if v is not None}
    # repo/base (hand-written ones the editor keeps) are checked as new_team checks them, then stored as given, not resolved
    # a base alone is kept unchecked: new_team checks it against the repo given then (`new-team --repo X`)
    base_only = {"base": given.pop("base").strip()} if "base" in given and not given.get("repo", "").strip() else {}
    st = {k: given[k].strip() if k in ("repo", "base") else v for k, v in clean_settings(given).items() if v is not None and k not in ("favorite", "character")}
    st.update({k: v for k, v in base_only.items() if v})
    if not isinstance(members, list) or not all(isinstance(m, dict) and isinstance(m.get("name"), str) and m["name"].strip() for m in members):
        raise Err("members must be a list of {name, role, ...}")
    mems = []
    for m in members:
        cli = m.get("cli") or "claude"
        effort = check_hire(m.get("role"), m.get("groups") or [], cli, m.get("model"), m.get("effort"), m.get("icon"), here=False)
        # "default" stays: hire() takes it as the CLI's own, where none would get the app's default
        mems.append({"name": m["name"].strip(), "role": m["role"].strip(), "cli": cli, "model": m.get("model") or None,
                     "effort": "default" if m.get("effort") == "default" else effort or None,
                     "groups": list(m.get("groups") or []), **({"icon": m["icon"]} if m.get("icon") else {})})
    ids = [to_id(m["name"]) for m in mems]
    if len(set(ids)) < len(ids) or {"lead", "you"} & set(ids):
        raise Err("member names must be unique and not 'lead' or 'you'")
    old = template_path(old_name) if old_name else p
    ship_templates()
    with templates_lock():  # the checks, the write and the unlink at once: two renames onto one name can't both win
        if old_name:
            read_template(old)  # a clear error when it's missing
        if os.path.lexists(p) and (old != p or not old_name):  # no old_name: create only, so a name to_id cuts onto another isn't lost
            raise Err(f"a template named {p.stem} already exists")
        write_json(p, {"settings": st, "members": mems}, indent=2)
        if old != p:
            unlink_safe(old)
    return p.stem


def delete_template(name):
    ship_templates()
    with templates_lock():
        read_template(template_path(name))  # a clear error when it's missing
        unlink_safe(template_path(name))
def archive():
    """Fire every member of the team in use, lead included, and mark the team archived (read-only). Its files stay."""
    active = [n for n, m in roster().items() if m["state"] == "active"]
    working = [n for n in active if busy(n)]
    if working:
        raise Err(f"{', '.join(working)} {'is' if len(working) == 1 else 'are'} working; stop them first")
    notes = [f"{n}: {note}" for n in active if (note := fire(n, lead_ok=True, keep_queue=core.TEAM == "assistant" and n == "lead"))]
    # the assistant is turned off, not archived: its lead's session stays, and restore() brings the same lead back
    edit_info(lambda info: info.update(archived=now(), **({"turned_off": True} if core.TEAM == "assistant" else {})))
    return notes


def keeps_lead():
    """The archived team is an assistant turned off (not one archived before `turned_off` was marked): its lead comes back as it was."""
    return core.TEAM == "assistant" and bool(team_info(core.HOME).get("turned_off"))


def restore():
    """Bring an archived team back with a fresh lead, the way a new team gets one; other members stay fired. An assistant
    turned off gets its own lead back, with its session, model and effort: its next turn resumes the conversation."""
    if not archived(core.HOME):
        raise Err(f"team {core.TEAM} is not archived")
    lead, again = roster().get("lead", {}), keeps_lead()
    if lead.get("state") != "active":  # a retry after a failure past the hire keeps that lead
        if keeps_lead() and lead.get("state") == "fired":
            with edit_roster() as r:
                r["lead"].pop("fired_at", None)
                r["lead"]["state"] = "active"
            log("lead", "coteam", f"turned on by {who()}", "event")
        else:
            hire("lead", (APP / "lead.md").read_text())
    edit_info(lambda info: [info.pop(k, None) for k in ("archived", "disbanded", "turned_off")])  # disbanded: the mark of teams archived before the rename
    if again and queued("lead"):  # what was waiting when it was turned off runs now (resume() skips archived teams)
        try:
            kick("lead")
        except (OSError, Err) as e:  # it is on: the queue stays and runs at the next resume or message
            log_quietly("lead", f"couldn't start its waiting messages: {e}")
