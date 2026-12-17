"""Chat topics: their ids and names, the tags on lines, and turns moved from one topic to another."""
# Before you change this, read docs/dev/topics.md.
# Locks are taken in one order, never the other way: topics, a member's queue, its moves.
import json
import re
import uuid

from . import core
from .core import *
from .roster import *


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
