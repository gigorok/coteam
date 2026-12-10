"""Scheduled messages (team.json 'schedules'), run by the server once a minute."""
import re
import secrets
import unicodedata
from datetime import datetime, timedelta

from . import core
from .core import *
from .roster import *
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


def edit_info(fn):
    """Read-modify-write team.json under one lock: the server (maybe two) and the CLI all write it. fn changes the dict in place."""
    with locked("team.json"):
        info = team_info(core.HOME)
        res = fn(info)
        write_json(path("team.json"), info)
        return res


def edit_schedules(fn):
    def go(info):
        if not isinstance(info.get("schedules"), list):
            info["schedules"] = []
        return fn(info["schedules"])
    return edit_info(go)


def schedule_add(to, at, days, text, at_time=None, name=None):
    """Added after its time today: it first runs on the next listed day, not at once (last = today)."""
    member(to)
    check_at(at), check_days(days)
    if not (text or "").strip():
        raise Err("empty message")
    name = check_label(name) if name is not None else ""
    sid = secrets.token_hex(3)
    at_time = at_time or datetime.now()
    last = at_time.date().isoformat() if schedule_due({"at": at, "days": days or "daily", "last": None}, at_time) else None
    edit_schedules(lambda lst: lst.append({"id": sid, "to": to, "at": at, "days": (days or "daily").strip().lower(), "text": text, "last": last, **({"name": name} if name else {})}))
    return sid


def schedule_edit(sid, to=None, at=None, days=None, text=None, at_time=None, name=None):
    """Change only the given fields, checked as in schedule_add. A new time/days follows the add rule: already past today = today done."""
    if to is not None:
        member(to)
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
        cur = next((x for x in lst if x.get("id") == sid), None)
        if cur is None:
            raise Err(f"no schedule {sid}")
        if name == "":
            cur.pop("name", None)
        elif name:
            cur["name"] = name
        for k, v in (("to", to), ("at", at), ("days", days and days.strip().lower()), ("text", text)):
            if v is not None:
                cur[k] = v
        if at is not None or days is not None:
            due = schedule_due({"at": cur["at"], "days": cur.get("days") or "daily", "last": None}, at_time)
            if due:  # a run already done today (last) is never cleared: moving the time must not fire it twice
                cur["last"] = at_time.date().isoformat()
    edit_schedules(go)


def schedule_rm(sid):
    def rm(lst):
        keep = [x for x in lst if x.get("id") != sid]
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
        cur = next((x for x in lst if x.get("id") == sid), None)
        if cur is None:
            raise Err(f"no schedule {sid}")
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
        member(sc["to"])
        sc["id"], "" + sc["text"]  # run_schedules needs both
    except (Err, OSError, KeyError, TypeError, AttributeError):
        return None
    today = at_time.date()
    for i in range(8):  # 7 = this weekday again, when today's run is already done
        d = today + timedelta(days=i)
        if d.weekday() in days and not (i == 0 and sc.get("last") == today.isoformat()):
            return datetime.fromisoformat(f"{d.isoformat()}T{at}").astimezone().isoformat(timespec="minutes")


def schedules(at_time=None):
    lst = team_info(core.HOME).get("schedules")
    if not isinstance(lst, list):
        return []
    at_time = at_time or datetime.now()
    return [{**x, "paused": x.get("paused") is True, "name": label(x), "next": next_run(x, at_time)} for x in lst if isinstance(x, dict)]


def schedule_due(sc, at_time):
    """at_time: local naive datetime. Due when today is one of its days, it is past the time and it hasn't run today.
    A late check (app was down at 09:00) still runs it once; earlier days are never replayed."""
    return (at_time.weekday() in check_days(sc["days"]) and at_time.strftime("%H:%M") >= sc["at"]
            and sc.get("last") != at_time.date().isoformat())


def post(to, text, frm="you"):
    """A schedule's message, with a "[schedule] " prefix to show where it came from. A due run goes like a human's (a sender
    like "schedule" would get the member's answer routed to it). False: queued, but no drainer started."""
    return send(to, "[schedule] " + text, frm)


def schedule_run(sid, frm):
    """Send a schedule's message now, as frm, paused or not. `last` stays: today's run still happens. Returns the member and
    whether it was started. team.json isn't written: an error after the send would make a retry send it twice. Not started,
    it stays queued and goes with the member's next message, `coteam resume`, the server's next start, or when another
    turn in the team ends."""
    sc = next((x for x in schedules() if x.get("id") == sid), None)
    if sc is None:
        raise Err(f"no schedule {sid}")
    to, text = sc.get("to"), sc.get("text")
    member(to)
    if not isinstance(text, str) or not text.strip():
        raise Err(f"schedule {sid} has no message")
    return to, post(to, text, frm) is not False


def run_schedules(at_time=None):
    """Send what is due, in every team that isn't archived."""
    from .teams import use_team
    at_time = at_time or datetime.now()
    for t in teams():
        use_team(t["id"])
        for sc in schedules():
            try:
                def claim(lst):  # re-read inside the lock: removed or already run by another server means no send
                    cur = next((x for x in lst if x.get("id") == sc["id"]), None)
                    if cur and cur.get("kick"):  # queued on an earlier tick, but no drainer started: retry just the kick
                        who = cur["kick"] if isinstance(cur["kick"], str) else cur["to"]  # the member it was queued for, even if `to` was edited since
                        if roster().get(who, {}).get("state") != "active" or not queued(who):
                            del cur["kick"]  # fired, or drained since
                        elif not busy(who):  # busy (a drainer, or fire holding the lock): keep it for the next tick
                            kick(who)
                            del cur["kick"]
                    if cur is None or cur.get("paused") is True or not schedule_due(cur, at_time):
                        return
                    try:
                        member(cur["to"])
                    except Err:  # fired: skip it today, a retry every minute won't help
                        cur["last"] = at_time.date().isoformat()
                        return
                    # sent under the lock (a second server can't send it too); send raises only before the line is appended, so
                    # marked if and only if it was queued: a failed queue write leaves team.json as it was and retries next minute
                    # shortcut: if team.json can't be written after the send, the next minute sends it again; give messages ids per run if that shows up
                    if post(cur["to"], cur["text"]) is False:
                        cur["kick"] = cur["to"]
                    cur["last"] = at_time.date().isoformat()
                edit_schedules(claim)
            except (KeyError, TypeError, AttributeError):  # a broken entry must not stop the others
                pass
            except (Err, OSError) as e:  # shown in the member's chat; shortcut: logged every minute while it lasts, dedupe if that gets noisy
                try:
                    log(check_name(sc["to"]), "coteam", f"schedule {sc.get('id')}: {e}; retrying next minute", "error")
                except (Err, OSError, KeyError, TypeError):
                    pass
