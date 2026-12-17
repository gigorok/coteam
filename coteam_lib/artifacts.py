"""The files and links members' answers name, for the page's lists of them."""
# Before you change this, read docs/dev/turns.md.
import json
import os
import re
from datetime import datetime
from urllib.parse import urlsplit

from .core import *
from .roster import *
from .messages import *


def named_files(workdir, paths, text):
    """Absolute paths of the tool-written files and the paths an answer names."""
    # shortcut: answer paths with spaces are missed, and files only a shell command touched aren't listed
    found = [p for p in paths if isinstance(p, str) and p]
    found += re.findall(r"(?<![\w/.~-])/[\w.@+/-]+", text)
    return [os.path.normpath(os.path.join(workdir, p.rstrip(".,:;)"))) for p in found]


def read_files():
    """{path: {"by", "ts"}}, or None when unreadable. In the run folder: /api/file serves what it lists, so members mustn't
    write it (a lock on logs/files.json alone loses to a member swapping in a logs/ folder of its own). Checked anyway."""
    try:
        with open_safe(run_file("files.json"), "r") as f:
            saved = json.load(f)
        return {p: v for p, v in saved.items() if isinstance(v, dict) and isinstance(v.get("by"), str) and NAME.fullmatch(v["by"]) and isinstance(v.get("ts"), str)}
    except (Err, OSError, ValueError, AttributeError):
        return None


def write_files(saved):
    write_json(run_file("files.json"), saved)


def load_files():
    saved = read_files()
    return {} if saved is None else saved


def record_files(name, workdir, paths, answer):
    """Remember the files a turn wrote (tool paths) or named in its answer; the latest writer wins."""
    with locked("files"):  # members finish turns in separate processes
        saved = read_files() or {}
        for p in named_files(workdir, paths, answer):
            if os.path.isfile(p) or p in saved:
                saved[p] = {"by": name, "ts": now()}
        write_files(saved)


def joined(name):
    """When a member joined: the ts of the first entry in their log (fired members keep theirs), as epoch seconds."""
    try:
        with open_safe(path("logs", f"{name}.jsonl"), "r") as f:
            return int(datetime.fromisoformat(log_entry(f.readline())["ts"]).timestamp())
    except (Err, OSError, ValueError, KeyError, TypeError):
        return None


# What the Artifacts page lists, filtered at read time (what is recorded is unchanged).
# shortcut: fixed lists (deliverable extensions, work-link shapes and hosts), extend when asked
DELIVERABLE_EXT = {".pdf", ".png", ".jpg", ".jpeg", ".gif", ".webp", ".svg", ".mp4", ".mov", ".webm", ".docx", ".xlsx", ".pptx", ".odt", ".csv", ".zip", ".html", ".md"}
WORK_PATH = re.compile(r"/(pull/\d+|(-/)?merge_requests/\d+|(-/)?issues/\d+|commits?/[0-9a-f]{7,40}|actions/runs/\d+|-/pipelines/\d+|-/jobs/\d+|releases(/|$)|browse/[A-Z][A-Z0-9]*-\d+|wiki/spaces/|display/[^/]+/|pages/viewpage\.action)")
WORK_HOSTS = ("docs.google.com", "figma.com", "notion.so", "linear.app", "atlassian.net", "sentry.io")


def work_link(url):
    try:
        u = urlsplit(url)
        host = u.hostname or ""
    except ValueError:
        return False
    return bool(WORK_PATH.search(u.path)) or any(host == h or host.endswith("." + h) for h in WORK_HOSTS)


def team_files():
    """Deliverables the team made (documents and media, not source), newest first."""
    out, since = [], {}
    for p, v in load_files().items():
        if os.path.splitext(p)[1].lower() not in DELIVERABLE_EXT:
            continue
        try:
            size = os.stat(p).st_size
            # Naming a file isn't making it: it counts only if modified since its recorder joined.
            # shortcut: a system file that changes after they joined, or a secret file they changed, still counts; upgrade by recording only paths a tool wrote
            if v["by"] not in since:
                since[v["by"]] = joined(v["by"])
            if since[v["by"]] is None or int(os.stat(p).st_mtime) < since[v["by"]]:
                continue
        except OSError:
            size = 0
        out.append({"path": p, "by": v["by"], "ts": v["ts"], "size": size, "exists": os.path.isfile(p)})
    return sorted(out, key=lambda x: x["ts"], reverse=True)


URL_RE = re.compile(r"https?://[^\s<>\"'`\[\]]+")


def find_urls(text):
    """http(s) URLs in a message, without the punctuation, quotes or markdown around them; no localhost."""
    out = []
    for u in URL_RE.findall(text):
        while u:
            if u[-1] in ".,;:!?*_\"'`":
                u = u[:-1]
            elif u[-1] in ")}" and u.count(u[-1]) > u.count("({"[")}".index(u[-1])]):  # keep balanced (...) inside a URL
                u = u[:-1]
            else:
                break
        try:
            host = urlsplit(u).hostname
        except ValueError:
            continue
        if host and host != "localhost" and not host.startswith("127.") and host != "::1" and u not in out:
            out.append(u)
    return out


def link_label(url):
    u = urlsplit(url)
    m = re.search(r"/browse/([A-Z][A-Z0-9]*-\d+)", u.path)
    if m:
        return m.group(1)
    m = re.search(r"/-/merge_requests/(\d+)", u.path)
    if m:
        return f"MR !{m.group(1)}"
    m = re.search(r"/pull/(\d+)", u.path)
    return f"PR #{m.group(1)}" if m else u.hostname


def team_links():
    """Links from msg and reply events in every member's log (fired ones too), each once at its newest mention."""
    seen = {}
    # shortcut: reads every log on each request (lines without "http" are skipped before parsing); cache by file size if logs get huge
    for p in path("logs").glob("*.jsonl"):
        try:
            f = open_safe(p, "r")
        except (Err, OSError):
            continue
        with f:
            for line in f:
                if "http" not in line:
                    continue
                try:
                    e = log_entry(line)
                    if e["kind"] not in ("msg", "reply"):
                        continue
                    # a Reply's "> " quote lines repeat (and cut) an older message: not a mention
                    urls = find_urls("\n".join(x for x in e["text"].split("\n") if not x.startswith("> ")))
                    ts, frm = e["ts"], e["from"]
                except (ValueError, KeyError, TypeError, AttributeError):
                    continue
                for u in filter(work_link, urls):
                    if u not in seen or ts > seen[u]["ts"]:
                        seen[u] = {"url": u, "label": link_label(u), "by": frm, "ts": ts}
    return sorted(seen.values(), key=lambda x: x["ts"], reverse=True)
