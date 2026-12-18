"""What a turn and the feed use of the plugins: the notes and cut blocks of a turn part, and each plugin's feed."""
# Before you change this, read docs/dev/plugins.md.
import contextlib
import functools
import json
import os
import re
import time

from . import core
from .core import *
from .plugins import *


# What a plugin's `turn` part does to a turn (design/plugins/PLAN.md, section 2): a note added to the prompt of a page message
# that asked for it (with `always`: of every turn that answers the human, or only the personal assistant's), a tag whose block is cut from the answer, and a feed the block's text goes to. Nothing here may fail or delay a turn.
FEED_MAX = 1024 * 1024  # bytes of a feed: the newest half stays when it grows past this
FEED_PAGE = 50  # items a read gives at most
FEED_WAIT = 1.0  # seconds a turn waits for a feed's lock before it gives its item up
FEED_KEYS = ("ts", "team", "team_name", "member", "display", "topic", "turn")
CUT_MAX = 1000  # characters of a cut block that go on
EVENT_MAX = 16_000  # characters of an `answer` or `needs` item that go on
NOTE_MAX = 4000  # characters of a finished note; a longer one is no note


def turn_plugins():
    """{id: turn part} of the plugins that are on and have one. Any trouble at all is {}: no note, and the turn goes on."""
    try:
        return {i["id"]: i["m"]["turn"] for i in plugin_scan()[0] if i["on"] and i["m"] and i["m"]["turn"]}
    except Exception:
        return {}


def on_plugin(pid):
    """pid if it is a plugin that is on, else None, as on any trouble: a message is worth more than its mark."""
    try:
        return pid if any(i["id"] == pid and i["on"] and i["m"] for i in plugin_scan()[0]) else None
    except Exception:
        return None


def event_plugins(kind):
    """The ids of the plugins that are on and ask for this kind of event."""
    return [i["id"] for i in plugin_scan()[0] if i["on"] and i["m"] and kind in i["m"]["events"]]


def asked_plugins(raw, parts):
    """The queue line's / page's `plugins` -> {id: {field: word}}: only plugins that are in `parts` (on, with a turn) and only fields
    their manifest names, with a short word for a value. Anything else is dropped, never refused: a plugin that is there asked, even with no fields."""
    out = {}
    if isinstance(raw, dict):
        for pid, given in raw.items():
            t = parts.get(pid) if isinstance(pid, str) else None
            if t is not None:
                out[pid] = {f: v for f, v in given.items() if f in t["fields"] and isinstance(v, str) and FIELD_VALUE.fullmatch(v)} if isinstance(given, dict) else {}
    return out


def with_always(asked, parts, assistant=False):
    """`asked` and the plugins whose turn part says `always`, by id; `"assistant"` counts only for the personal assistant's lead
    (assistant). One summary per answer: one of them with a `cut` is left out where the turn already asks for a block."""
    out = dict(asked)
    cut = any("cut" in parts[p] for p in out)
    for pid in sorted(parts):
        t = parts[pid]
        if pid not in out and (t.get("always") is True or assistant and t.get("always") == "assistant") and not (cut and "cut" in t):
            out[pid] = {}
            cut = cut or "cut" in t
    return out


def turn_note(t, given, latest=None):
    """The manifest's note after "\n\n" ("" when it has none), each {field} replaced by the text listed for the word given (`=answer`: the
    word is `latest`, the id of the member's latest answer to the human, checked as the prompt is built; `*`: any other word, {value} its
    word; the `""` text when there is no word or it isn't listed and there is no `*`). Only manifest text and one checked word get in, and
    only the note's own placeholders are replaced, in one pass (a text put in for one field can't bring in another's). Too long: no note."""
    def fill(m):
        texts = t["fields"][m[1]]
        w = given.get(m[1])
        if w and w == latest and "=answer" in texts:
            return texts["=answer"]
        return texts.get(w) if w in texts else texts["*"].replace("{value}", w) if w and "*" in texts else texts.get("", "")
    note = re.sub("{(" + "|".join(map(re.escape, t["fields"])) + ")}", fill, t["note"]) if t["fields"] else t["note"]
    return "\n\n" + note if note and len(note) <= NOTE_MAX else ""


def cut_tags(tags):
    return [t for t in tags if isinstance(t, str) and NAME.fullmatch(t)] if isinstance(tags, list) else []  # the roster is coteam's own; cheap to check


@functools.lru_cache(maxsize=64)
def _cut_res(tag):
    t = re.escape(tag)
    head = ""
    for ch in reversed(tag):  # "<" and the tag's name begun: "<", "<a", "<as" ... "<aside"
        head = f"(?:{re.escape(ch)}{head})?"
    # shortcut: a literal <tag> in prose, with no backtick after it, holds back the rest of a draft until the answer arrives
    return (re.compile(rf"<{t}>((?:(?!</?{t}>).)*)</{t}>\s*\Z", re.S),  # only the last one, at the very end
            re.compile(rf"<{head}\Z|<{t}>(?:(?!</?{t}>)[^`])*(?:</{t}>\s*)?\Z"))  # a draft holds back a tag being written, or the block at its end


def hold_back(text, tags):
    """A draft without a cut tag being written or a block at its end: each tag's once (the last block), as split_cuts does."""
    left = cut_tags(tags)
    while True:  # one tag's tail may sit behind another's
        for tag in left:
            new = _cut_res(tag)[1].sub("", text)
            if new != text:
                text = new
                left.remove(tag)
                break
        else:
            return text


def split_cuts(text, tags):
    """(the text to show, {tag: its summary}) for the blocks at the very end of text, whatever their order. A text that is only blocks
    shows the whole words of the first block that has any (only each summary in the dict is capped at CUT_MAX), or the text itself if none has."""
    said, orig, first = {}, text, ""
    tags = cut_tags(tags)
    while True:
        for tag in tags:
            m = _cut_res(tag)[0].search(text)
            if m and tag not in said:
                words = " ".join(m[1].split())
                said[tag] = words[:CUT_MAX]
                first = words or first  # found from the end: the last one set is the first in the text
                text = text[:m.start()].rstrip()
                break
        else:
            return text or first or orig, said


def feed_path(pid):
    if not isinstance(pid, str) or not NAME.fullmatch(pid):
        raise Err("no such plugin")
    return core.ROOT / "feeds" / f"{pid}.jsonl"


def feed_text(p):
    """A feed's text: "" for a file that isn't there. Anything else that fails (open_safe's Err: a cut racing the read, or a
    file that isn't plain) is retried once, then raised: it is not an empty feed, so a cursor must not take it for one."""
    for i in range(2):
        try:
            with open_safe(p, "r") as f:
                return f.read()
        except FileNotFoundError:
            return ""
        except Err:
            if i:
                raise
            time.sleep(0.05)


def feed_items(text):
    """A feed's items (ids rising), shape-checked: the file is coteam's own, but a damaged line is skipped like a log's."""
    out = []
    for line in text.splitlines():
        try:
            e = log_entry(line)
        except ValueError:
            continue
        if isinstance(e, dict) and type(e.get("id")) is int and isinstance(e.get("text"), str) and (not out or e["id"] > out[-1]["id"]):
            out.append({k: e.get(k) if isinstance(e.get(k), str) else None for k in (*FEED_KEYS, "kind")} | {"id": e["id"], "text": e["text"]}
                       | ({"summary": e["summary"]} if isinstance(e.get("summary"), str) else {})
                       | ({"answer": e["answer"]} if isinstance(e.get("answer"), str) else {}))
    return out


def feed_add(pid, fields, text, kind="cut", until=None, summary="", answer=""):
    """Append one item to a plugin's feed, feeds/<id>.jsonl in the root (`GET /api/plugin-feed`). Turns run in processes of their own,
    so it is a file: one lock, ids rising by one, the newest half kept when it grows. `fields` are FEED_KEYS' values, as of now (a renamed,
    fired or archived member is no lookup later). Best effort: a failure here never fails the turn, and a lock held for FEED_WAIT gives
    the item up rather than stall the turn's events (`until`, a time.monotonic() value, is one deadline for several writes of a result). The lines are plain json.dumps (ASCII escapes), so a lone surrogate or U+2028 in a
    text or name can't fail the write or split a line; a last line a crash left without its newline is ended first, so it can't swallow this one.
    shortcut: a deleted file restarts the ids at 1; a page holding a higher cursor is told the new end and skips what came since."""
    with contextlib.suppress(Err, OSError, ValueError):  # a ValueError (a bad character) never fails the turn either
        p = feed_path(pid)
        os.close(dir_fd(p.parent, make=True))
        with locked(None, block=False, wait=FEED_WAIT if until is None else max(0, until - time.monotonic()), at=p.with_name(p.name + ".lock")) as got:
            if not got:
                return
            old = feed_text(p)
            items = feed_items(old)
            item = {"id": items[-1]["id"] + 1 if items else 1, "ts": now(), "kind": kind, **{k: fields.get(k) for k in FEED_KEYS if k != "ts"}, "text": text,
                    **({"summary": summary} if summary else {}), **({"answer": answer} if answer else {})}
            with open_safe(p, "a") as f:
                f.write(("\n" if old and not old.endswith("\n") else "") + json.dumps(item) + "\n")
            if p.stat().st_size > FEED_MAX:
                replace_safe(p, "".join(json.dumps(i) + "\n" for i in items[len(items) // 2:] + [item]))


def plugin_feed(pid, after=None):
    """{next, items}: a plugin's items after the cursor `after` (the `next` of an earlier answer), FEED_PAGE at most. Without a
    cursor only `next`, so history is never read; a cursor past the end (the file was replaced) gets the end back. A feed that
    can't be read is an error (Err), never an empty feed, so a cursor never goes back for it."""
    items = feed_items(feed_text(feed_path(pid)))
    end = items[-1]["id"] if items else 0
    if after is None:
        return {"next": end}
    new = [i for i in items if i["id"] > after][:FEED_PAGE]
    return {"next": new[-1]["id"] if new else min(after, end), "items": new}
