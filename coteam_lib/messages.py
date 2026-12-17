"""Messages: attachments, chat topics, queues, and kicking a drainer."""
# Before you change this, read docs/dev/turns.md, docs/dev/topics.md and docs/dev/talk.md (/api/say's look and said).
import base64
import json
import os
import re
import subprocess
import sys
import time
import uuid
from contextlib import nullcontext, suppress
from datetime import datetime
from pathlib import Path

from . import core
from .core import *
from .settings import *
from .roster import *


MAX_UPLOAD = 25 * 2**20  # bytes of files per message
MAX_SERVE = 50 * 2**20  # shortcut: whole file is read into memory to serve it; stream if members make bigger ones
SAID_MAX = 8  # lines of `said`: three phrases heard and the orders sent between them
SAID_LINE = 5000  # characters of one: all Talk heard for an order (its TEXT_MAX) and the words around it
TOPIC_ID = re.compile(r"[0-9a-f]{8}")
TOPIC_NAME_MAX = 80


def topic_id(v):
    """v if it has a topic id's shape, else None: queue lines, log lines and the environment are member-writable."""
    return v if isinstance(v, str) and TOPIC_ID.fullmatch(v) else None


def topic_tag(v):
    """The extra key of a queue or log line in a topic; no topic, no key."""
    return {"topic": v} if topic_id(v) else {}


def line_topic(line, moves):
    """The topic a queue line is in now: its turn's move (a message put back in the queue keeps its id, and a pick or the human
    may have moved the turn since), else the one it was sent in. `moves`: read_moves() of that member."""
    try:
        e = json.loads(line)
        return eff_topic({"turn": turn_tag(e).get("turn"), "topic": e.get("topic")}, moves)
    except (ValueError, AttributeError, RecursionError):  # deep nesting overflows the parser
        return None


def read_topics(strict=False, team=None):
    """The team's (or another one's, `team`: its id) chat topics, oldest first: [{id, name, member, created, closed}]. In the run folder, which members can't write."""
    try:
        with open_safe(core.ROOT / "teams" / f".run-{team}" / "topics.json" if team else run_file("topics.json"), "r") as f:
            return [t for t in json.load(f) if topic_id(t.get("id")) and all(isinstance(t.get(k), str) for k in ("name", "member", "created"))]
    except FileNotFoundError:
        return []
    except (Err, OSError, ValueError, TypeError, AttributeError) as e:
        if strict:  # a save over an unreadable list would lose it
            raise Err(f"can't read the topics: {e}") from None
        return []


def save_topic(id=None, name=None, of=None, closed=None):
    """Create a topic in the chat with member `of` (no id), or rename, close or reopen one (closed: True/False). Returns its id."""
    if name is not None or id is None:
        name = " ".join(name.split()) if isinstance(name, str) else ""
        if not 0 < len(name) <= TOPIC_NAME_MAX:
            raise Err(f"a topic name is 1 to {TOPIC_NAME_MAX} characters")
    if closed is not None and type(closed) is not bool:
        raise Err("closed must be true or false")
    with locked("topics", at=run_file("topics.lock")):
        saved = read_topics(strict=True)
        if id is None:
            member(of)
            t = {"id": uuid.uuid4().hex[:8], "name": name, "member": of, "created": now(), "closed": None}
            saved.append(t)
        else:
            t = next((t for t in saved if t["id"] == id), None)
            if not t:
                raise Err("no such topic")
            if name is not None:
                t["name"] = name
            if closed is not None:
                t["closed"] = now() if closed else None
        write_json(run_file("topics.json"), saved)
    return t["id"]


TURN_ID = re.compile(r"[0-9a-f]{12}")  # a queue line's id


def turn_id(v):
    return v if isinstance(v, str) and TURN_ID.fullmatch(v) else None


def turn_tag(msg):
    """The extra key of every log line of a turn the human started: the message's queue id, which the page moves it by."""
    return {"turn": msg["id"]} if msg.get("from") == "you" and turn_id(msg.get("id")) else {}


def via_tag(msg):
    """The `via` key of a queue or log line of the human's: the plugin the message came in through ("telegram"). A note for the
    page, not a proof: members write both files, so only the shape is checked."""
    v = msg.get("via")
    return {"via": v} if msg.get("from") == "you" and isinstance(v, str) and NAME.fullmatch(v) else {}


def said_lines(v):
    """A queue line's or page's `said` (what was said or sent to the phone before the message, see SAID_NOTE) -> one-line strings, the last
    SAID_MAX; anything else is none."""
    return [" ".join(s.split())[:SAID_LINE] for s in v[-SAID_MAX:] if isinstance(s, str) and s.strip()] if isinstance(v, list) else []


def read_moves(name, strict=False):
    """{turn: {topic: a topic id or "" for none, by: "auto" | "you"}}: where a turn of the human's, in this member's chat, was moved
    to, from the member's own pick or the human's. One file per member in the run folder, which members can't write (queue ids
    are only unique within one queue)."""
    try:
        with open_safe(run_file(f"{name}.moves.json"), "r") as f:
            got = json.load(f)
        ok = {k: v for k, v in got.items() if turn_id(k) and isinstance(v, dict) and v.get("by") in ("auto", "you")
              and (v.get("topic") == "" or topic_id(v.get("topic")))}
        if strict and len(ok) != len(got):  # a save without the bad record would lose it; Stop can't tell where a turn is
            raise Err("a record is damaged")
        return ok
    except FileNotFoundError:
        return {}
    except (Err, OSError, ValueError, TypeError, AttributeError, RecursionError) as e:
        if strict:  # a save over an unreadable file would lose the human's choices
            raise Err(f"can't read the moves: {e}") from None
        return {}


def eff_topic(e, moves):
    """The topic a log entry is in now: its turn's move, else the one it was written with. None: none."""
    mv = moves.get(e.get("turn"))
    return (mv["topic"] or None) if mv else topic_id(e.get("topic"))


def move(name, turn, topic, by):
    """Put a turn of the human's (its queue id) into one open topic of this chat, or, with topic None, into none; by: "you" (the
    page) or "auto" (the member's pick, which never replaces a choice of the human's). True if it was recorded."""
    member(name)
    if not turn_id(turn):
        raise Err("bad turn id")
    # topics, then the queue (schedules.post queues under the topics lock), then moves: the queue lock makes a move happen wholly
    # before or after a Stop, which drops the queued messages of the topic the turn is in
    with locked("topics", at=run_file("topics.lock")), locked(f"{name}.queue"):  # a topic can't be closed between the check and the save
        if topic is not None:
            found = next((t for t in read_topics() if t["id"] == topic and t["member"] == name), None)
            if not found:
                raise Err("no such topic in this chat")
            if found.get("closed"):
                raise Err("reopen the topic first")
        if by == "you" and not any(e.get("turn") == turn and e.get("incoming") and e.get("from") == "you" for e in turn_lines(name, turn)):
            raise Err("no such message in this chat")
        if by == "auto" and run_file(f"{name}.stopped").exists():  # the pick waited out a Stop, which has dropped the queue it knew: the turn stays
            return False
        with locked(f"{name}.moves", at=run_file(f"{name}.moves.lock")):
            moves = read_moves(name, strict=True)
            if by == "auto" and turn in moves:
                return False
            moves[turn] = {"topic": topic or "", "by": by}
            write_json(run_file(f"{name}.moves.json"), moves)
    return True


def turn_lines(name, turn):
    """The log entries that carry this turn id."""
    out = []
    for line in read("logs", f"{name}.jsonl").splitlines():
        if turn in line:
            try:
                e = log_entry(line)
                if isinstance(e, dict):  # a forged line may be a bare string or number
                    out.append(e)
            except ValueError:
                pass
    return out


def page_say(name, text, files, topic=None, fixed=False, mid=None, plugins=None, via=None, look=False, said=None):
    """The human's message from the page, optionally inside one of this chat's topics. fixed: it stays in that topic (a Reply
    or a choice's answer), so the member isn't asked to file it. mid: its queue id. plugins: {id: {field: word}}, the plugins
    that ask something of this turn (a spoken summary, say); only plugins that are on and have a turn part, and only what their
    manifest names, go on the queue line, and anything else is dropped (the message is worth more than the extras). via: the
    plugin that sends it for the human (see via_tag); only one that is on. look: a question to look into and change nothing for
    (Talk's, passed on with no yes), so only for the personal assistant; its turn gets LOOK_NOTE and COTEAM_LOOK. said: what was
    said or sent to the phone before it, for the personal assistant only (else dropped): added to its prompt as data, not to the chat."""
    if look and (core.TEAM != "assistant" or name != "lead"):
        raise Err("only the personal assistant can be asked to look")
    if look and text.lstrip().startswith("/"):
        raise Err("a look takes words, not a command")
    if topic is not None:  # both checks before attach() saves anything
        found = next((t for t in read_topics() if t["id"] == topic and t["member"] == name), None)
        if not found:
            raise Err("no such topic in this chat")
        if found.get("closed"):
            raise Err("reopen the topic first")
    from .plugin_turn import asked_plugins, on_plugin, turn_plugins  # plugins sit above messages
    said = said_lines(said) if core.TEAM == "assistant" and name == "lead" else []
    return send(name, attach(name, text, files), topic=topic, page=True, fixed=fixed is True, mid=mid, plugins=asked_plugins(plugins, turn_plugins()), via=on_plugin(via), look=look, said=said)


def attach(name, text, files):
    """Save files sent with a message into uploads/<member>/ and list their paths at the end of the text."""
    member(name)
    if not isinstance(files, list) or not all(isinstance(f, dict) for f in files):
        raise Err("files must be a list of {name, data}")
    decoded = []
    for f in files:  # decode everything before writing anything
        try:
            decoded.append(base64.b64decode(str(f.get("data") or ""), validate=True))
        except ValueError:
            raise Err(f"file {f.get('name')!r} is not valid base64") from None
    if sum(map(len, decoded)) > MAX_UPLOAD:
        raise Err(f"files are over {MAX_UPLOAD // 2**20} MB")
    folder = path("uploads", name)
    os.close(dir_fd(folder, make=True))
    stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
    paths = []
    for f, data in zip(files, decoded):
        # only a plain file name survives: no folders, no leading dots
        safe = re.sub(r"[^\w.-]+", "_", Path(str(f.get("name") or "file")).name).lstrip(".")[:100] or "file"
        p = folder / f"{stamp}-{uuid.uuid4().hex[:6]}-{safe}"  # never overwrite an earlier upload
        with open_safe(p, "wb") as fh:
            fh.write(data)
        paths.append(str(p))
    return text.strip() + "\n\nAttached files:\n" + "\n".join(f"- {p}" for p in paths) if paths else text


def brief_message(text):
    """For a one-line notice: the words on one line, cut at 200 characters with "…", then attach()'s list as bare file names.
    Only a list of upload names counts, so a typed one is just words."""
    m = re.search(r"\n\nAttached files:\n((?:- [^\n]*/uploads/[^/\n]+/\d{8}-\d{6}-[0-9a-f]{6}-[^/\n]+(?:\n|\Z))+)\Z", text)
    words = " ".join((text[:m.start()] if m else text).split())  # newlines, tabs and U+2028 too
    if len(words) > 200:
        words = words[:200] + "…"
    if not m:
        return words
    names = ", ".join(line.rsplit("/", 1)[1].split("-", 3)[3] for line in m[1].rstrip("\n").split("\n"))  # not splitlines(): a path may hold U+2028
    return " ".join(f"{words} [{names}]".split())  # a typed file name may hold \\r or U+2028


def send(name, text, frm=None, kind="msg", first=False, held=False, topic=None, start=True, into=None, page=False, fixed=False, mid=None, plugins=None, via=None, look=False, said=None):
    """Queue a message for a member and make sure a drainer is running. Returns at once. held: the caller holds the queue lock.
    Raises only before the message is queued; False: queued, but no drainer could be started. start=False: the caller starts it.
    topic is the sender's; into: a topic of this team to put the message in, whoever sends it. page: typed on the page."""
    member(name)
    if not isinstance(text, str) or not text.strip():
        raise Err("empty message")
    frm = frm or who()
    origin = os.environ.get("COTEAM_TEAM")  # the caller's own team: set when a member writes to another one (--team)
    origin = to_id(origin, True) if origin and kind == "msg" and frm == who() != "you" else None  # "Web team" is web-team, as for --team
    origin = None if origin == core.TEAM else origin
    with nullcontext() if held else locked(f"{name}.queue"):
        member(name)  # again under the lock: fire clears the queue under it, so a message can't land after that for a later rehire
        mid = mid or uuid.uuid4().hex[:12]
        if origin:  # where the answer goes: kept where members can't write, so a queue line can't send text into another team
            write_json(run_file(f"{mid}.from"), {"to": name, "team": origin, "from": frm, "topic": topic})
            frm, topic = f"{frm}@{origin}", None  # not a member name here; the sender's topic is not one of this team's
        q, line = path("queue", f"{name}.jsonl"), json.dumps({"id": mid, "ts": now(), "from": frm, "kind": kind, "text": text, **topic_tag(into or topic), **({"page": True} if page else {}), **({"fixed": True} if fixed else {}), **({"plugins": plugins} if plugins else {}), **({"via": via} if via else {}), **({"look": True} if look else {}), **({"said": said} if said else {})}) + "\n"
        if first:  # next up, ahead of what already waits
            rewrite(name, line + read("queue", f"{name}.jsonl", strip=False, strict=True))
        else:
            with open_safe(q, "a") as f:  # whole line or nothing: a failed write (disk full) is cut back off, so a retry can't join or repeat it
                fd, data = f.fileno(), line.encode()
                size = os.fstat(fd).st_size
                if size:  # a queue already ending in a partial line (crash, failed truncate, older code): start a new line, pop drops just that
                    d = dir_fd(q.parent)
                    try:  # read-only, no symlink, no waiting on a fifo; and only if it is still the file we append to
                        r = os.open(q.name, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK, dir_fd=d)
                    finally:
                        os.close(d)
                    try:
                        if os.path.samestat(os.fstat(r), os.fstat(fd)) and os.pread(r, 1, size - 1) != b"\n":
                            data = b"\n" + data
                    finally:
                        os.close(r)
                try:
                    if os.write(fd, data) != len(data):
                        raise OSError("short write to the queue")
                except OSError:
                    os.ftruncate(fd, size)  # if this fails too, the partial line stays: the next append starts a new line
                    raise
    # A drainer started from inside a sandbox would run the receiver sandboxed too (Claude runs `coteam say` outside it
    # only in its plain form: not after `cd x &&`, an env prefix or a $(...)); the sender's own drainer kicks it once that turn ends.
    # COTEAM_MEMBER=you is the human (how the assistant sends to another team, whose drainers never look for it).
    # From another team it is the sender's sandbox that counts: no turn of this team would kick a message left queued.
    if start and not os.environ.get("CODEX_SANDBOX") and not (who() != "you" and team_info(home_of(origin or core.TEAM)).get("sandbox") == "true"):
        try:
            kick(name)
        except (Err, OSError) as e:  # it is queued: an error here would make the caller send it twice; resume or the next send starts it
            log_quiet(name, f"queued, but no drainer started: {e}")
            return False


def rewrite(name, text):
    """Replace a member's queue whole, staged in the run folder (members can't write there). Call under the queue lock."""
    # shortcut: the run folder must be on the queue's filesystem (os.replace); EXDEV if COTEAM_HOME's teams/ is a mount, stage elsewhere then
    replace_safe(path("queue", f"{name}.jsonl"), text, run_file(f"{name}.queue.tmp"))


def log_quiet(name, text):
    try:
        log(name, "coteam", text, "error")
    except (Err, OSError):
        pass  # the caller has already changed the queue: a log error must not undo that


def log_quietly(name, text, kind="event", **extra):
    """A stop's or requeue's line; a log that can't be written (a member can break its own) mustn't undo either."""
    try:
        log(name, "coteam", text, kind, **extra)
    except (OSError, Err):
        pass


def team_env():
    return {**os.environ, "COTEAM_HOME": str(core.ROOT), "COTEAM_TEAM": core.TEAM}


def kick(name):
    with open_safe(path("logs", f"{name}.stderr"), "a") as err:
        subprocess.Popen([sys.executable, str(core.SELF), "_drain", name, str(time.time())], start_new_session=True, env=team_env(),
                         stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=err)


def queued(name):
    return len(read("queue", f"{name}.jsonl").splitlines())


def line_str(e, key):
    """A queue line's id or ts, for the page and drop(). A member can write the line, so anything but a string counts as none."""
    v = e.get(key)
    return v if isinstance(v, str) else None


def queue_list(name):
    """What is waiting, next first. Read under the queue lock so pop()'s rewrite is never seen half done; writes nothing."""
    member(name)
    with locked(f"{name}.queue"):
        lines = read("queue", f"{name}.jsonl").splitlines()
    moves = read_moves(name)
    out = []
    for line in lines:
        try:
            e = json.loads(line)
            out.append({"id": line_str(e, "id"), "from": str(e["from"]), "ts": line_str(e, "ts"), "text": str(e["text"]), **topic_tag(line_topic(line, moves)), **via_tag(e)})
        except (ValueError, KeyError, TypeError, AttributeError, RecursionError):
            continue  # a damaged line is skipped here; pop() drops it with an error in the log
    return out


def pop(name):
    """The next message, or None. Damaged lines before it are dropped and logged, so they can't strand the good ones."""
    msg, bad = None, []
    with locked(f"{name}.queue"):
        lines = read("queue", f"{name}.jsonl").splitlines()
        if not lines:
            return None
        while lines and msg is None:
            line = lines.pop(0)
            try:
                e = json.loads(line)
                if e.get("kind") in ("msg", "reply") and isinstance(e.get("from"), str) and isinstance(e.get("text"), str):
                    if not topic_id(e.get("topic")):
                        e.pop("topic", None)
                    msg = e
                    continue
            except (ValueError, AttributeError, RecursionError):
                pass
            if line.strip():
                bad.append(line)
        rewrite(name, "".join(line + "\n" for line in lines))
    for line in bad:
        log_quiet(name, f"dropped a damaged queue line: {line[:500]}")
    return msg


def drop(name, id, ts, frm, text, topic=None):
    """Remove the queued message with this id; leaves a notice in the log."""
    with locked(f"{name}.queue"):
        member(name)  # checked under the lock: raises for a fired member, whose queue fire cleared; don't bring the file back
        lines = read("queue", f"{name}.jsonl").splitlines()
        hits = []
        for i, line in enumerate(lines):
            try:
                e = json.loads(line)
                # a line with no id (queued before ids, or written by a member) is matched by what the page shows of it
                eid = line_str(e, "id")
                hit = eid == id if eid or id else ((line_str(e, "ts") or "") == ts and str(e["from"]) == frm and str(e["text"]) == text
                                                   and topic_id(e.get("topic")) == topic_id(topic))
            except (ValueError, KeyError, TypeError, AttributeError, RecursionError):
                continue
            if hit:
                hits.append((i, e))
        if not hits:
            raise Err("already started or gone")
        if len(hits) > 1 and not id:  # nothing tells them apart: removing either could be the wrong one
            raise Err("two queued messages look the same, so neither was removed")
        i, e = hits[0]
        rewrite(name, "".join(l + "\n" for l in lines[:i] + lines[i + 1:]))
        retire_sender(name, e)
    log(name, "coteam", f"removed from queue ({e['from']}): {brief_message(str(e['text']))}", "event", **topic_tag(e.get("topic")), **turn_tag(e))


def reply_to(name, msg):
    """The member who gets the answers of the turn msg starts, else None: who sent the message; for a reply only this
    team's lead, as its reply may give work. The lead's turn on a member's reply answers nobody, so a chain ends there."""
    # shortcut: a reply from another team's lead ("lead@team") is answered to nobody: a reply across leaves no record to
    # send an answer back by; add one if teams come to hand out work in replies
    if msg["kind"] == "msg":
        return msg["from"] if msg["from"] not in ("you", "coteam") else None
    return "lead" if msg["from"] == "lead" != name else None


def tell_sender(name, msg, text):
    """Send a turn's answer to the member reply_to() names, if any."""
    if reply_to(name, msg):
        try:
            far = far_sender(name, msg)
            if far:
                reply_across(name, far, text)
            else:  # a "name@team" with no record is no member here, so it is refused and never answered to the wrong one
                send(msg["from"], text, frm=name, kind="reply", topic=msg.get("topic"))  # the sender carries on in it
        except (Err, OSError, ValueError) as e:
            log(name, "coteam", f"reply not delivered: {e}", "error", **topic_tag(msg.get("topic")))


def far_sender(name, msg):
    """send()'s record of a message to name from another team's member, {to, team, from, topic}; else None."""
    mid = msg.get("id")
    if not isinstance(mid, str) or not re.fullmatch("[0-9a-f]{12}", mid):  # it becomes a file name, and members write queues
        return None
    try:
        with open_safe(run_file(f"{mid}.from"), "r") as f:
            far = json.load(f)
    except (Err, OSError, ValueError):
        return None
    return far if far.get("to") == name else None  # the id copied into another member's queue gets nothing


def retire_sender(name, msg):
    """Forget where msg came from once it is answered or removed: members can read its id and queue it again."""
    # shortcut: a drainer killed mid-turn (shutdown) and a fired member's cleared queue leave their records; sweep them if that matters
    if far_sender(name, msg):
        with suppress(Err, OSError):
            unlink_safe(run_file(f"{msg['id']}.from"))


def reply_across(name, far, text):
    here, frm = (core.TEAM, core.HOME), f"{name}@{core.TEAM}"
    try:
        switch_team(far["team"])  # refuses a missing or archived one
        send(far["from"], text, frm=frm, kind="reply", topic=far["topic"], start=False)
        try:  # here, not in send(): it leaves a sandboxed team's to the end of a turn there, and none is running for this
            kick(far["from"])
        except (Err, OSError) as e:
            log_quiet(far["from"], f"queued, but no drainer started: {e}")
    finally:
        core.TEAM, core.HOME = here
