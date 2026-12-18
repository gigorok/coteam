"""A member's log as the page shows it: read, unread marks, search, the draft being written, and pins."""
# Before you change this, read docs/dev/live.md and docs/dev/topics.md (read_log).
import json
import os
import re
from collections import Counter, deque

from . import core
from .core import *
from .roster import *
from .topics import *
from .messages import *
from .stop import turn_topic


DRAFT_MAX = 256 * 1024  # bytes of the draft file read: the 20000 characters it holds, even all emoji (12 bytes each as json.dumps escapes them); a longer file is the member's, not coteam's


def live_file(name, what, limit):
    """The JSON a running turn keeps in logs/<name>.<what>.json, or None: no CLI on record (a file left by a crash counts for
    nothing, also between a new drainer taking the run lock and its turn clearing it), over `limit` bytes, or damaged.
    The member can write it: check the shape."""
    if not busy(name) or read_pid(run_file(f"{name}.pid")) is None:
        return None
    try:
        with open_safe(path("logs", f"{name}.{what}.json"), "rb") as f:
            raw = f.read(limit + 1)
        return json.loads(raw) if len(raw) <= limit else None
    except (OSError, Err, ValueError, RecursionError):  # a deeply nested file overflows the parser's stack
        return None


def draft(name, topic=None):
    """The answer a running turn is writing so far ({text, ts}), or None; topic: only if the turn is in it."""
    d = live_file(name, "draft", DRAFT_MAX)
    try:
        ok = isinstance(d["text"], str) and isinstance(d["ts"], str) and len(d["ts"]) <= 64
        # the file's own topic and turn id: the next turn may have started, and a move since the draft began puts it elsewhere
        return {"text": d["text"][-20000:], "ts": d["ts"]} if ok and (not topic or eff_topic(d, read_moves(name)) == topic) else None
    except (OSError, Err, ValueError, KeyError, TypeError, RecursionError):
        return None


def moves_gen(name):
    """Changes whenever a turn of this member's chat is moved to another topic, so the open chat knows to read its log again."""
    try:
        return os.lstat(run_file(f"{name}.moves.json")).st_mtime_ns
    except OSError:
        return 0


def is_entry(e):  # what the page and the overview need from a log line; anything else is skipped
    return isinstance(e, dict) and all(isinstance(e.get(k), str) for k in ("ts", "from", "kind", "text"))


MARKS = {}  # log path -> (what stat said, last, answers): an unchanged log isn't reread on each members poll
ANSWERS = 20  # answer times kept per topic, and with none; the page shows a longer unread count as "20+"


def starts_turn(e, name):
    """Whether a line of name's log is what a turn answers: marked `incoming`; in logs from before the mark, a reply or
    someone else's message."""
    return bool(e.get("incoming")) or e["kind"] == "reply" or e["kind"] == "msg" and e["from"] != name


TURN_IN_LINE = re.compile(r'"turn": "([0-9a-f]{12})"')  # as log() writes it


def log_marks(name):
    """({topic: time of its last log line}, {topic: times of its latest answers, newest first}). Under None: the answers
    with no topic, which count as the tree's badge does (unreadForYou, app.js): any of the lead's, else those of turns the
    human started (a result's `to` is "you" after another member's reply too, not after the lead's)."""
    p = path("logs", f"{name}.jsonl")
    try:
        st = os.lstat(p)  # before the read: a line added in between changes it, so the next poll reads again
        key = (st.st_ino, st.st_size, st.st_mtime_ns, moves_gen(name))  # a turn moved to another topic counts there
        if p in MARKS and MARKS[p][0] == key:
            return MARKS[p][1:]
        moves = read_moves(name)
        text = read("logs", f"{name}.jsonl", strict=True)  # a failed read isn't remembered
    except (OSError, Err):
        return {}, {}
    last, answers, asker = {}, {}, "you"  # asker: whose line started the turn; unknown counts as the human
    # shortcut: a changed log is reread whole, for every active member; keep the times apart if logs get big
    for line in text.splitlines():
        if not any(word in line for word in ('"topic"', '"turn"', '"result"', '"incoming"', '"msg"', '"reply"')):  # tool lines are most of a log
            continue
        try:
            e = log_entry(line)
        except ValueError:
            continue
        if not is_entry(e):
            continue
        if starts_turn(e, name):
            asker = e["from"]
        if e.get("topic") is not None and not topic_id(e["topic"]) and e.get("turn") not in moves:
            continue
        topic = eff_topic(e, moves)
        if topic:
            last[topic] = e["ts"]
        if e["kind"] == "result" and (e.get("to") == "you" and (topic or asker == "you") or not topic and name == "lead"):
            times = answers.setdefault(topic, [])
            times.insert(0, e["ts"])
            del times[ANSWERS:]
    MARKS[p] = key, last, answers
    return last, answers


def topic_marks(name, on, topics):
    """The member's topics, each with what its tab is marked by: the time of its last log line, of its last answer to the
    human and of those before it (the page counts the ones it hasn't seen), how many messages wait in it, and whether the
    running turn is in it."""
    mine = [t for t in topics if t["member"] == name]
    if not mine:
        return []
    last, answers = log_marks(name)
    moves = read_moves(name) if on else {}
    waiting = Counter(line_topic(l, moves) for l in read("queue", f"{name}.jsonl").splitlines()) if on else {}
    running = turn_topic(name) if on and busy(name) and read_pid(run_file(f"{name}.pid")) else None
    return [{**t, "last": last.get(t["id"], t["created"]), "answered": answers.get(t["id"], [None])[0], "answers": answers.get(t["id"], []), "queued": waiting.get(t["id"], 0),
             "running": running == t["id"]} for t in mine]


def read_log(name, after, limit=0, before=None, topic=None):
    """Log lines after `after`; or, with a limit, the last `limit` lines before line `before` (default: the end).
    `start` is the first line returned: the page knows there are older ones while it is above 0. topic: that topic's
    entries only; the limit then counts entries, and `start` is 0 once there are no older ones of that topic."""
    check_name(name)
    if topic is not None and not topic_id(topic):
        raise Err("bad topic id")
    lines = read("logs", f"{name}.jsonl", strip=False).split("\n")[:-1]  # drop a partly written last line; it is picked up next poll
    # shortcut: rereads the whole log on every poll; tail by byte offset if logs get big
    end = len(lines) if before is None else max(0, min(before, len(lines)))
    start = after if limit <= 0 else 0 if topic else max(0, end - limit)
    entries, at = [], []
    moves = read_moves(name)
    into = {t for t, m in moves.items() if m["topic"] == topic} if topic else ()  # the turns moved into this topic
    for i, line in enumerate(lines[start:end], start):
        if topic and topic not in line and not into.intersection(TURN_IN_LINE.findall(line)):  # not worth parsing
            continue
        try:
            e = log_entry(line)
        except ValueError:  # one bad line must not break every poll; next still counts it
            continue
        if not is_entry(e) or e["kind"] == "result":  # result: the feed's mark, the text is in the chat already
            continue
        if "via" in e and not (e.get("incoming") and via_tag(e)):
            del e["via"]
        mv, was = moves.get(e.get("turn")), topic_id(e.get("topic"))
        now_in = eff_topic(e, moves)
        if mv:  # the turn was moved: where it is now; the incoming line also says by whom and from where
            e.pop("topic", None)
            e.update(topic_tag(now_in))
            if e.get("incoming") and now_in != was:
                e["filed"] = {"by": mv["by"], "from": was, "to": now_in}
        if topic and was == topic and now_in != topic and e.get("incoming") and mv:  # moved away: the line alone, for the page to link on
            e.pop("filed", None)
            e["moved"] = {"to": now_in, "by": mv["by"]}
            now_in = topic
        if not topic or now_in == topic:
            entries.append(e)
            at.append(i)
    if topic and limit > 0:
        start = at[-limit] if len(at) > limit else 0
        entries = entries[-limit:]
    out = {"entries": entries, "next": len(lines), "start": start}
    if core.TEAM == "assistant" and name == "lead":
        out["deleted"] = talk_deleted()  # changes when a talk is deleted: lines were blanked, which `next` doesn't show
    if before is None:  # the first load and the tail poll, not Show older: the draft is read after the entries, and run_turn drops it before it logs the full answer, so a snapshot may have neither but never both
        out["draft"] = draft(name, topic)
    return out


SEARCH_MAX = 50  # hits in one reply


def search_log(name, q):
    """The messages in a member's whole chat log that contain q, ignoring case: at most SEARCH_MAX, newest first."""
    check_name(name)
    q = q.strip()
    if len(q) < 2:
        raise Err("search for at least 2 characters")
    q, hits, found = q.casefold(), deque(maxlen=SEARCH_MAX), 0
    try:
        with open_safe(path("logs", f"{name}.jsonl"), "r") as f:
            for line in f:  # shortcut: parses the whole log on each search; keep an index if logs get big
                if not line.endswith("\n"):  # partly written: read_log drops it too, so the page couldn't jump to it
                    break
                try:
                    e = log_entry(line)
                except ValueError:
                    continue
                if is_entry(e) and e["kind"] in ("msg", "reply", "error", "event") and q in e["text"].casefold():
                    hits.append({k: e[k] for k in ("ts", "from", "kind", "text")})
                    found += 1
    except (OSError, Err):  # missing or not a plain file: no log, as read() takes it
        pass
    return {"hits": list(hits)[::-1], "more": found > SEARCH_MAX}


MAX_PINS = 50  # per member; at the limit a new pin is refused until one is unpinned


def read_pins(name, strict=False):
    """The member's pins. The member can write the file, so only well-shaped ones are served (no NaN or nesting reaches the
    page). strict (set_pin): a damaged, blank or unreadable file fails instead, so it isn't written over."""
    check_name(name)
    text = read("pins", f"{name}.json", strip=not strict, strict=strict)
    try:
        # read() says "" for a missing file and for an empty one; strict takes an empty one as damaged, not as "no pins yet"
        got = json.loads(text) if text or strict and os.path.lexists(path("pins", f"{name}.json")) else []
    except (ValueError, RecursionError):
        got = None
    pins = [p for p in got if isinstance(p, dict) and set(p) == {"key", "who", "ts", "text"} and all(isinstance(v, str) for v in p.values())] if isinstance(got, list) else []
    if strict and (not isinstance(got, list) or len(pins) != len(got)):
        raise ValueError(f"pins/{name}.json is damaged: fix or delete it")
    return pins


def set_pin(name, key, who, ts, text, on):
    """Pin (or unpin) one message of a member's chat. The page's key for a message is ts|from|hash(text); the snippet is kept so a
    pin outlives its message. Only the page's server reads this file: no member turn touches it."""
    member(name)
    if not key or len(key) > 200:
        raise Err("bad message key")
    with locked(f"{name}.pins"):
        pins = [p for p in read_pins(name, strict=True) if p["key"] != key]
        if on:
            if len(pins) >= MAX_PINS:
                raise Err(f"{MAX_PINS} pins is the most; unpin one first")
            pins.append({"key": key, "who": who[:50], "ts": ts[:40], "text": " ".join(text.split())[:200]})
        os.close(dir_fd(path("pins"), make=True))
        write_json(path("pins", f"{name}.json"), pins)
    return pins
