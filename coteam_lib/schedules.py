"""Automations (scheduled messages), all teams' in ROOT/automations.json, run by the server once a minute."""
# Before you change this, read docs/dev/schedules.md.
import json
import re
import secrets
import unicodedata
from datetime import datetime, timedelta

from . import core
from .core import *
from .roster import *
from .topics import *
from .messages import *


DAYS = ["mon", "tue", "wed", "thu", "fri", "sat", "sun"]


def check_days(days):
    """'daily', a list ('mon,wed') or a range ('mon-fri', may wrap: 'sat-mon') -> the weekdays (0 = mon) it names."""
    days = (days or "daily").strip().lower()
    if days == "daily":
        return set(range(7))
    out = set()
    for part in days.split(","):
        a, _, b = part.strip().partition("-")
        if a not in DAYS or (b and b not in DAYS):
            raise Err(f"bad days {days!r}; use daily, a list like mon,wed or a range like mon-fri")
        i, j = DAYS.index(a), DAYS.index(b or a)
        out |= {(i + k) % 7 for k in range((j - i) % 7 + 1)}
    return out


def check_at(at):
    if not re.fullmatch(r"([01][0-9]|2[0-3]):[0-5][0-9]", at or ""):
        raise Err(f"bad time {at!r}; use HH:MM, 24 hours, local time")
    return at


def check_label(name):
    """A schedule's optional name: trimmed, up to 80 characters, no control characters (so one line)."""
    if not isinstance(name, str):
        raise Err("name must be text")
    name = name.strip()
    if len(name) > 80 or any(unicodedata.category(c) == "Cc" for c in name):
        raise Err("name: at most 80 characters, on one line")
    return name


def label(sc):
    """The saved name, or one made from the message: first line, markdown marks stripped, cut at a word boundary near 50."""
    if sc.get("name"):
        return sc["name"]
    text = next((ln for ln in str(sc.get("text") or "").splitlines() if re.sub(r"[#*`>\s]", "", ln)), "")
    text = " ".join(re.sub(r"[#*`>]", "", text).split())
    if len(text) <= 50:
        return text
    return (text[:51].rsplit(" ", 1)[0] if " " in text[:51] else text[:50]) + "…"


def edit_info(fn, after=None):
    """Read-modify-write team.json under one lock: the server (maybe two) and the CLI all write it. fn changes the dict in place;
    after() runs once it is written, still under the lock (the team's other file that goes with it: shared.md)."""
    with locked("team.json"):
        info = team_info(core.HOME)
        res = fn(info)
        write_json(path("team.json"), info)
        if after:
            after()
        return res


def store():
    return core.ROOT / "automations.json"


def load_store():
    """The automations, read as they are on disk; FileNotFoundError before the first use. A bad file raises: taking it as
    empty would lose them all on the next write."""
    with open_safe(store(), "r") as f:
        try:
            lst = json.loads(f.read())
        except ValueError:
            lst = None
    if not isinstance(lst, list):
        raise Err(f"{store()} can't be read; fix or remove it")
    return lst


def migrate():
    """Automations used to live in each team's team.json "schedules": all of them, archived teams' too, with their team, ids
    (a clash gets a new one), paused and last. Only reads: the store's one write makes it all happen or nothing."""
    # shortcut: a team.json unreadable at this moment has its schedules left behind; re-run by removing automations.json if that bites
    out, ids = [], set()
    for t in teams(with_archived=True):
        lst = team_info(home_of(t["id"])).get("schedules")
        for x in lst if isinstance(lst, list) else []:
            if isinstance(x, dict):
                x = {**x, "team": t["id"]}
                while not isinstance(x.get("id"), str) or x["id"] in ids:
                    x["id"] = secrets.token_hex(3)
                ids.add(x["id"])
                out.append(x)
    return out


def drop_legacy():
    """Once the store is written, take "schedules" out of every team.json, so a still-running old coteam stops sending them."""
    # shortcut: until a team's list is cleared (a crash here, or a team.json that can't be written, leaves it) an old process
    # still running can send from it too; nothing else reads it. Restart old processes after upgrading
    for t in teams(with_archived=True):
        home = home_of(t["id"])
        try:
            with locked(None, at=home / "locks" / "team.json"):  # the lock its writers take
                info = json.loads((home / "team.json").read_text())
                if info.pop("schedules", None) is not None:
                    write_json(home / "team.json", info)
        except (Err, OSError, ValueError, TypeError, AttributeError):
            pass


def edit_schedules(fn):
    """Read-modify-write the automations under their one lock (two servers and the CLI write them); the first use migrates.
    fn changes the list in place; the file is written only if it changed."""
    with locked(None, at=core.ROOT / "automations.json.lock"):
        try:
            lst = load_store()
            before = json.dumps(lst)
        except FileNotFoundError:
            lst, before = migrate(), None
        res = fn(lst)
        if json.dumps(lst) != before:
            write_json(store(), lst)
            if before is None:
                drop_legacy()
        return res


def automations():
    try:
        return load_store()
    except FileNotFoundError:
        return edit_schedules(lambda lst: list(lst))


def live_team(team):
    """The id and roster of a team that is there, readable and not archived; else Err."""
    tid = to_id(team, True)
    home = home_of(tid)
    if not (home / "roster.json").exists():
        raise Err(f"no team named {tid}")
    got = {}
    for f in ("team.json", "roster.json"):  # a bad team.json can't say it isn't archived
        try:
            got[f] = json.loads((home / f).read_text())
            if not isinstance(got[f], dict):
                raise ValueError
        except FileNotFoundError:
            got[f] = {}
        except (OSError, ValueError):
            raise Err(f"team {tid}'s {f} can't be read") from None
    if got["team.json"].get("archived") or got["team.json"].get("disbanded"):
        raise Err("the assistant is turned off" if tid == "assistant" else f"team {tid} is archived")
    return tid, got["roster.json"]


def no_topic(to):
    """The page shows this verbatim, so no raw id and no CLI hint."""
    return Err(f"the topic isn't in {to}'s chat; pick another or none")


def target(team, to, topic=None):
    """The team's id, if it is a live team where `to` is an active member and `topic` (if any) one of that chat's; else Err."""
    tid, r = live_team(team)
    member(to, r)
    if topic and not any(t["id"] == topic and t["member"] == to for t in read_topics(strict=True, team=tid)):
        raise no_topic(to)
    return tid


def problem(sc):
    """Why the runner skips it (its team, member or topic), or None."""
    try:
        target(sc.get("team"), sc.get("to"), sc.get("topic"))
    except (Err, TypeError, AttributeError) as e:
        return str(e)


def find(lst, sid):
    cur = next((x for x in lst if isinstance(x, dict) and x.get("id") == sid), None)
    if cur is None:
        raise Err(f"no schedule {sid}")
    return cur


def schedule_add(to, at, days, text, at_time=None, name=None, team=None, topic=None):
    """In `team` (default: the current one). Added after its time today: it first runs on the next listed day, not at once (last = today)."""
    tid = target(team or core.TEAM, to, topic)
    check_at(at), check_days(days)
    if not (text or "").strip():
        raise Err("empty message")
    name = check_label(name) if name is not None else ""
    at_time = at_time or datetime.now()
    last = at_time.date().isoformat() if schedule_due({"at": at, "days": days or "daily", "last": None}, at_time) else None

    def add(lst):
        sid, ids = secrets.token_hex(3), {x.get("id") for x in lst if isinstance(x, dict)}
        while sid in ids:  # unique across all teams
            sid = secrets.token_hex(3)
        lst.append({"id": sid, "team": tid, "to": to, "at": at, "days": (days or "daily").strip().lower(), "text": text, "last": last, **({"name": name} if name else {}), **({"topic": topic} if topic else {})})
        return sid
    return edit_schedules(add)


def schedule_edit(sid, to=None, at=None, days=None, text=None, at_time=None, name=None, team=None, topic=None):
    """Change only the given fields, checked as in schedule_add. A new team, member or topic is checked together: the member
    must be in the (new) team, which must be live, and the topic (the new or the kept one; "" drops it) in the member's chat.
    A changed time/days follows the add rule: already past today = today done."""
    if at is not None:
        check_at(at)
    if days is not None:
        check_days(days)
    if text is not None and not text.strip():
        raise Err("empty message")
    if name is not None:
        name = check_label(name)  # "" drops it: the name is made from the message again
    at_time = at_time or datetime.now()

    def go(lst):
        cur = find(lst, sid)
        if team is not None or to is not None or topic:
            tid = target(cur.get("team") if team is None else team, cur.get("to") if to is None else to, cur.get("topic") if topic is None else topic)
            if tid != cur.get("team"):  # paused and last go along, so a run done today isn't sent again
                k = cur.get("kick")
                if k and not isinstance(k, dict):  # a message queued in the old team still needs its drainer: retried there
                    cur["kick"] = {"team": cur.get("team"), "who": k if isinstance(k, str) else cur.get("to")}
                cur["team"] = tid
        if name == "":
            cur.pop("name", None)
        elif name:
            cur["name"] = name
        if topic == "":
            cur.pop("topic", None)
        elif topic:
            cur["topic"] = topic
        # the page sends both on every save: the same value again must not skip a run that is due but not sent yet
        new_at = None if at == cur.get("at") else at
        new_days = None if days is None or days.strip().lower() == cur.get("days") else days.strip().lower()
        for k, v in (("to", to), ("at", new_at), ("days", new_days), ("text", text)):
            if v is not None:
                cur[k] = v
        if new_at is not None or new_days is not None:
            due = schedule_due({"at": cur["at"], "days": cur.get("days") or "daily", "last": None}, at_time)
            if due:  # a run already done today (last) is never cleared: moving the time must not fire it twice
                cur["last"] = at_time.date().isoformat()
    edit_schedules(go)


def schedule_rm(sid):
    def rm(lst):
        keep = [x for x in lst if not (isinstance(x, dict) and x.get("id") == sid)]
        if len(keep) == len(lst):
            raise Err(f"no schedule {sid}")
        lst[:] = keep
    edit_schedules(rm)


def schedule_pause(sid, paused, at_time=None):
    """Pause or resume. Resuming after today's time must not fire the run missed meanwhile: mark today done, as schedule_add does."""
    if not isinstance(paused, bool):
        raise Err("paused must be true or false")
    at_time = at_time or datetime.now()

    def go(lst):
        cur = find(lst, sid)
        if paused:
            cur["paused"] = True
            return
        if not cur.pop("paused", None):  # not paused: nothing to catch up, and a pending late run stays
            return
        if schedule_due({"at": cur.get("at"), "days": cur.get("days") or "daily", "last": None}, at_time):
            cur["last"] = at_time.date().isoformat()
    edit_schedules(go)


def next_run(sc, at_time):
    """When run_schedules sends it next, by schedule_due's rules: this machine's time with its UTC offset
    ("YYYY-MM-DDTHH:MM+HH:MM"), so a browser in another timezone reads it right. None when it won't (paused, broken,
    no active member). A due run not sent yet counts as today's."""
    if sc.get("paused") is True:
        return None
    try:
        days, at = check_days(sc["days"]), check_at(sc["at"])
        target(sc["team"], sc["to"], sc.get("topic"))
        sc["id"], "" + sc["text"]  # run_schedules needs both
    except (Err, OSError, KeyError, TypeError, AttributeError):
        return None
    today = at_time.date()
    for i in range(8):  # 7 = this weekday again, when today's run is already done
        d = today + timedelta(days=i)
        if d.weekday() in days and not (i == 0 and sc.get("last") == today.isoformat()):
            return datetime.fromisoformat(f"{d.isoformat()}T{at}").astimezone().isoformat(timespec="minutes")


def schedules(at_time=None, team=None):
    """Every team's automations (or one team's), with their label, next run and `error`: why the runner skips one, or None."""
    at_time = at_time or datetime.now()
    return [{**x, "topic": x.get("topic"), "paused": x.get("paused") is True, "name": label(x), "next": next_run(x, at_time), "error": problem(x)}
            for x in automations() if isinstance(x, dict) and (team is None or x.get("team") == team)]


def schedule_due(sc, at_time):
    """at_time: local naive datetime. Due when today is one of its days, it is past the time and it hasn't run today.
    A late check (app was down at 09:00) still runs it once; earlier days are never replayed."""
    return (at_time.weekday() in check_days(sc["days"]) and at_time.strftime("%H:%M") >= sc["at"]
            and sc.get("last") != at_time.date().isoformat())


def post(to, text, frm="you", topic=None):
    """A schedule's message, with a "[schedule] " prefix to show where it came from. A due run goes like a human's (a sender
    like "schedule" would get the member's answer routed to it). Into `topic` of the current team's chat with `to`, under the
    topic lock so no Close slips in between: a closed one is reopened, and closed again if the message couldn't be queued.
    False: queued, but no drainer started. Raises only before the message is queued."""
    if not topic:
        return send(to, "[schedule] " + text, frm)
    with locked("topics", at=run_file("topics.lock")):
        saved = read_topics(strict=True)
        t = next((t for t in saved if t["id"] == topic and t["member"] == to), None)
        if not t:
            raise no_topic(to)
        was = t.get("closed")
        if was:  # before the send: a failed write here must not come after the message is queued, or it is sent again
            t["closed"] = None
            write_json(run_file("topics.json"), saved)
        try:
            return send(to, "[schedule] " + text, frm, into=topic)
        except Exception:
            if was:
                t["closed"] = was
                write_json(run_file("topics.json"), saved)
            raise


def schedule_run(sid, frm):
    """Send a schedule's message now, as frm, paused or not. `last` stays: today's run still happens. Returns the member and
    whether it was started. team.json isn't written: an error after the send would make a retry send it twice. Not started,
    it stays queued and goes with the member's next message, `coteam resume`, the server's next start, or when another
    turn in the team ends."""
    sc = find(automations(), sid)
    to, text = sc.get("to"), sc.get("text")
    switch_team(target(sc.get("team"), to, sc.get("topic")))
    if not isinstance(text, str) or not text.strip():
        raise Err(f"schedule {sid} has no message")
    return to, post(to, text, frm, sc.get("topic")) is not False


def run_schedules(at_time=None):
    """Send what is due. One whose team is missing, archived or unreadable is skipped and kept."""
    at_time = at_time or datetime.now()
    for sc in schedules():
        try:
            def claim(lst):  # re-read inside the lock: removed or already run by another server means no send
                cur = next((x for x in lst if isinstance(x, dict) and x.get("id") == sc["id"]), None)
                if cur is None:
                    return
                k = cur.get("kick")
                if k:  # queued on an earlier tick, but no drainer started: retry just the kick, where and for whom it was queued
                    team, who = (k["team"], k["who"]) if isinstance(k, dict) else (cur["team"], k if isinstance(k, str) else cur["to"])
                    try:
                        switch_team(live_team(team)[0])
                    except (Err, OSError, ValueError):
                        pass  # kept for when that team can be read again
                    else:
                        if roster().get(who, {}).get("state") != "active" or not queued(who):
                            del cur["kick"]  # fired, or drained since
                        elif not busy(who):  # busy (a drainer, or fire holding the lock): keep it for the next tick
                            kick(who)
                            del cur["kick"]
                try:
                    switch_team(live_team(cur["team"])[0])
                except (Err, OSError, ValueError):
                    return
                if cur.get("paused") is True or not schedule_due(cur, at_time):
                    return
                try:
                    member(cur["to"])
                except Err:  # fired: skip it today, a retry every minute won't help
                    cur["last"] = at_time.date().isoformat()
                    return
                if cur.get("topic") and problem(cur):  # its topic is gone or unreadable: kept, not sent; the list's error says why
                    return
                # sent under the lock (a second server can't send it too); send raises only before the line is appended, so
                # marked if and only if it was queued: a failed queue write leaves the store as it was and retries next minute
                # shortcut: if the store can't be written after the send, the next minute sends it again; give messages ids per run if that shows up
                if post(cur["to"], cur["text"], topic=cur.get("topic")) is False:
                    cur["kick"] = cur["to"]
                cur["last"] = at_time.date().isoformat()
            edit_schedules(claim)
        except (KeyError, TypeError, AttributeError):  # a broken entry must not stop the others
            pass
        except (Err, OSError) as e:  # shown in the member's chat; shortcut: logged every minute while it lasts, dedupe if that gets noisy
            try:
                switch_team(sc["team"])
                log(check_name(sc["to"]), "coteam", f"schedule {sc.get('id')}: {e}; retrying next minute", "error")
            except (Err, OSError, KeyError, TypeError):
                pass
