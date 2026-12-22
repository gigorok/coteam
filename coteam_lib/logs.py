"""A member's log as the page shows it: read, unread marks, search, the draft being written, and pins."""
# Before you change this, read docs/dev/topics.md (read_log).
import json
import os
import re
from collections import deque

from . import core
from .core import *
from .roster import *
from .topics import *
from .messages import *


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
    """The answer a running turn is writing so far ({text, ts}), or None; topic: only if the turn is in it ("none": in no label)."""
    d = live_file(name, "draft", DRAFT_MAX)
    try:
        ok = isinstance(d["text"], str) and isinstance(d["ts"], str) and len(d["ts"]) <= 64
        # the file's own topic and turn id: the next turn may have started, and a move since the draft began puts it elsewhere
        return {"text": d["text"][-20000:], "ts": d["ts"]} if ok and (not topic or label_of(d, read_moves(name), member_topic_ids(name)) == (None if topic == "none" else topic)) else None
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


def starts_turn(e, name):
    """Whether a line of name's log is what a turn answers: marked `incoming`; in logs from before the mark, a reply or
    someone else's message."""
    return bool(e.get("incoming")) or e["kind"] == "reply" or e["kind"] == "msg" and e["from"] != name


TURN_IN_LINE = re.compile(r'"turn": "([0-9a-f]{12})"')  # as log() writes it


COUNTED = '"incoming": true'  # what a count counts: every message a turn answered, whoever sent it (as log() writes it)


def label_counts(lines, moves, ids):
    """{all, none, by: {id: n}}: the messages a turn answered, each under the label it is in now; they add up to all."""
    by = dict.fromkeys(ids, 0)
    none = 0
    for line in lines:
        if COUNTED not in line:
            continue
        try:
            e = log_entry(line)
        except ValueError:
            continue
        if not is_entry(e) or not e.get("incoming"):
            continue
        t = label_of(e, moves, ids)
        if t:
            by[t] += 1
        else:
            none += 1
    return {"all": none + sum(by.values()), "none": none, "by": by}


def read_log(name, after, limit=0, before=None, topic=None):
    """Log lines after `after`; or, with a limit, the last `limit` lines before line `before` (default: the end).
    `start` is the first line returned: the page knows there are older ones while it is above 0. topic: that topic's
    entries only; the limit then counts entries, and `start` is 0 once there are no older ones of that topic."""
    check_name(name)
    if topic is not None and topic != "none" and not topic_id(topic):
        raise Err("bad topic id")
    lines = read("logs", f"{name}.jsonl", strip=False).split("\n")[:-1]  # drop a partly written last line; it is picked up next poll
    # shortcut: rereads the whole log on every poll; tail by byte offset if logs get big
    end = len(lines) if before is None else max(0, min(before, len(lines)))
    start = after if limit <= 0 else 0 if topic else max(0, end - limit)
    entries, at = [], []
    moves = read_moves(name)
    ids = member_topic_ids(name)
    none = topic == "none"
    into = {t for t, m in moves.items() if m["topic"] == topic} if topic and not none else ()  # the turns moved into this topic
    mine = ""  # when (`sent`, else ts) your last message in what was read was sent, of any label: the page closes a question older than it
    for i, line in enumerate(lines[start:end], start):
        own = before is None and '"from": "you"' in line and '"kind": "msg"' in line  # a cheap test first (not on Show older: it returns no value); the parse below confirms
        # shortcut: "none" parses every line (a moved or deleted-label line can't be told by its text), on the first load and Show older
        if topic and not none and not own and topic not in line and not into.intersection(TURN_IN_LINE.findall(line)):  # not worth parsing
            continue
        try:
            e = log_entry(line)
        except ValueError:  # one bad line must not break every poll; next still counts it
            continue
        if not is_entry(e) or e["kind"] == "result":  # result: the feed's mark, the text is in the chat already
            continue
        if own and e["from"] == "you" and e["kind"] == "msg" and not e["text"].startswith("[schedule] "):  # an automation's message isn't your answer (schedules.post)  # ts, not a line: the page can't tell lines of other labels, but it has every question's ts
            mine = max(mine, str(e.get("sent") or e["ts"]))
        if "via" in e and not (e.get("incoming") and via_tag(e)):
            del e["via"]
        mv = moves.get(e.get("turn"))
        now_in = label_of(e, moves, ids)
        if mv or "topic" in e:  # moved: where it is now; the incoming line also says by whom and from where; a label not of this chat reads as none
            e.pop("topic", None)
            e.update(topic_tag(now_in))
        if mv and e.get("incoming"):
            auto = mv.get("auto")  # the member's pick, if it is still a label here and not where the turn is now
            e["pick"] = {"by": mv["by"], **({"auto": auto} if auto in ids and auto != now_in else {})}
        if not topic or now_in == (None if none else topic):
            entries.append(e)
            at.append(i)
    if topic and limit > 0:
        start = at[-limit] if len(at) > limit else 0
        entries = entries[-limit:]
    out = {"entries": entries, "next": len(lines), "start": start}
    if core.TEAM == "assistant" and name == "lead":
        out["deleted"] = talk_deleted()  # changes when a talk is deleted: lines were blanked, which `next` doesn't show
    if before is None and ids:  # the first load and the tail poll, not Show older, in a chat with labels
        out["counts"] = label_counts(lines, moves, ids)
    if before is None:  # the first load and the tail poll, not Show older: the draft is read after the entries, and run_turn drops it before it logs the full answer, so a snapshot may have neither but never both
        out["draft"] = draft(name, topic)
        out["mine"] = mine
    return out


MR_PART = b"/-/merge_requests/"  # in the address of every GitLab merge request
MR_LINK = re.compile(r"https://[A-Za-z0-9.-]+(?::\d+)?/[A-Za-z0-9_./-]+?/-/merge_requests/\d+")  # without a tail: /diffs, #note_1, ?x
MR_READ = {}  # log path -> (bytes searched, the last 64 of them, {(url, turn, topic)}): a log only grows, so each byte is searched once


def mr_links(name):
    """The merge request links in the messages of a member's chat (not in tool calls), each with the labels it was mentioned in
    now, as read_log tells them ("" for none). An unreadable log has none."""
    check_name(name)
    p = path("logs", f"{name}.jsonl")
    done, tail, found = MR_READ.get(p, (0, b"", {}))
    try:
        with open_safe(p, "rb") as f:
            f.seek(done - len(tail))
            if f.read(len(tail)) != tail:  # cut short or written anew: from the start
                f.seek(0)
                done, tail, found = 0, b"", {}
            data = f.read()
    except (OSError, Err):
        return {"links": []}
    data = data[:data.rfind(b"\n") + 1]  # a line being written is next time's
    at = data.find(MR_PART)
    while at >= 0:  # only the lines that hold one are parsed
        end = data.index(b"\n", at)
        try:
            e = log_entry(data[data.rfind(b"\n", 0, at) + 1:end].decode("utf-8", "replace"))
        except ValueError:
            e = None
        if is_entry(e) and e["kind"] in ("msg", "reply"):
            for url in MR_LINK.findall(e["text"]):
                found[url, turn_id(e.get("turn")), topic_id(e.get("topic"))] = None
        at = data.find(MR_PART, end)
    MR_READ[p] = done + len(data), (tail + data[-64:])[-64:], found
    moves, ids = read_moves(name), member_topic_ids(name)  # at each read: a move or a deleted label changes what was found before
    links = {}
    for url, turn, topic in found:
        links.setdefault(url, {})[label_of({"turn": turn, "topic": topic}, moves, ids) or ""] = None
    return {"links": [{"url": url, "labels": sorted(labels)} for url, labels in links.items()]}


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
