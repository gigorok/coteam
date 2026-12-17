"""The HTTP server behind the page: single-threaded, localhost only, JSON POSTs."""
# Before you change this, read docs/dev/page.md, and for a route the file of its area (the map in AGENTS.md).
import copy
import json
import mimetypes
import os
import re
import signal
import socket
import stat
import threading
import time
import uuid
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

from . import core
from .core import *
from .settings import *
from .roster import *
from .topics import *
from .messages import *
from .plugin_run import *
from .plugin_turn import *
from .artifacts import *
from .stop import *
from .schedules import *
from .teams import *
from .views import *


# The page's own policy: the browser itself refuses innerHTML (agent text is never markup), requests to other sites and styles or fonts
# loaded from elsewhere. 'unsafe-inline' stays for the page's inline script and style attributes. design/plugins/PLAN.md, section 3.
# shortcut: guards against mistakes, not a hostile script (it can still open another page); an old browser without Trusted Types skips that rule.
PAGE_CSP = ("require-trusted-types-for 'script'; trusted-types 'none'; connect-src 'self'; default-src 'self'; "
            "script-src 'self' 'unsafe-inline'; style-src 'self' 'unsafe-inline'; img-src 'self' blob: data:; media-src 'self' blob:")
STATIC = {"/app.css": "text/css; charset=utf-8", **{f"/{n}.js": "text/javascript; charset=utf-8" for n in ("app", "rail", "md", "chat", "search", "composer", "topics", "members", "settings")},
          "/app/icon.png": "image/png"}  # the Mac app's icon is the page's favicon too


def no_team():
    raise Err("no team given")


def page_turn(v):
    """The page's Stop must name the turn it saw (`turn` from /api/members), or a late one could hit the next; `coteam stop` needn't."""
    if type(v) is not int:
        raise Err("no turn to stop yet; try again in a moment")
    return v


def open_upload(p):
    """The open file if p is a plain file with one link inside this team's own uploads folder, else None.
    Check type, size and content on that file, not on the path: it can be swapped under us."""
    if "\0" in p or os.path.normpath(p) != p or not p.startswith(str(core.path("uploads")) + os.sep):
        return None
    try:  # no symlink at any step below ROOT, so the text check above holds for what gets opened
        d = dir_fd(Path(p).parent)
        try:
            fd = os.open(os.path.basename(p), os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK, dir_fd=d)  # nonblock: a fifo must not hang the server
        finally:
            os.close(d)
    except (Err, OSError):
        return None
    st = os.fstat(fd)
    if not stat.S_ISREG(st.st_mode) or st.st_nlink != 1:  # a hard link would show a file from elsewhere
        os.close(fd)
        return None
    return os.fdopen(fd, "rb")


def serve(port):
    allowed = {f"127.0.0.1:{port}", f"localhost:{port}"}
    core.version()  # fill the cache now: the page shows the version the server started with
    due = float("-inf")  # when the plugins' programs that stay want their next look

    def tend():
        """Those programs started, stopped or started again, as the settings are now."""
        nonlocal due
        try:
            due = time.monotonic() + supervise(port)
        except Exception as e:  # never take the server down
            due = time.monotonic() + 10
            print(f"plugins: {type(e).__name__}: {e}", flush=True)

    class Handler(BaseHTTPRequestHandler):
        timeout = 1  # a browser's idle preconnect socket would otherwise block this single-threaded server

        def log_message(self, *args):
            pass

        def reply(self, code, body, ctype="application/json", headers=()):
            data = body if isinstance(body, bytes) else json.dumps(body).encode()
            self.send_response(code)
            self.send_header("Content-Type", ctype)
            self.send_header("Content-Length", str(len(data)))
            for k, v in headers:
                self.send_header(k, v)
            self.end_headers()
            self.wfile.write(data)

        def aside(self, job):
            """Answer from a thread: `say` or a plugin's program takes seconds, and this loop is also Stop's, the automations' and every page's.
            job() gives the body and its content type."""
            conn = socket.socket(fileno=self.connection.detach())  # detached, so the server's close leaves it open
            conn.settimeout(10)
            late = copy.copy(self)  # finish() closes this handler's writer: the thread needs its own
            late.wfile = conn.makefile("wb")

            def run():
                try:
                    code, body, ctype = 200, *job()
                except (Err, ValueError) as e:
                    code, body, ctype = 400, {"error": str(e)}, "application/json"
                except Exception as e:
                    code, body, ctype = 500, {"error": f"{type(e).__name__}: {e}"}, "application/json"
                try:
                    with conn, late.wfile:
                        late.reply(code, body, ctype)
                except OSError:  # the page went away
                    pass

            threading.Thread(target=run, daemon=True).start()

        def trusted(self):
            # Any web page you visit could otherwise POST here (or DNS-rebind to it) and make members run code.
            origin = self.headers.get("Origin")
            if self.headers.get("Host") in allowed and (origin is None or origin.split("//", 1)[-1] in allowed):
                return True
            self.reply(403, {"error": "forbidden"})
            return False

        def do_GET(self):
            if not self.trusted():
                return
            u = urlsplit(self.path)
            q = {k: v[0] for k, v in parse_qs(u.query).items()}
            try:
                if u.path == "/":
                    return self.reply(200, (APP / "index.html").read_bytes(), "text/html; charset=utf-8", [("Content-Security-Policy", PAGE_CSP)])
                if u.path == "/favicon.ico":  # asked for by browsers that skip the page's <link rel="icon">
                    u = u._replace(path="/app/icon.png")
                if u.path in STATIC:  # the page's own files, by name only; read per request like the page, so an edit shows on reload
                    return self.reply(200, (APP / u.path[1:]).read_bytes(), STATIC[u.path], [("Cache-Control", "no-store")])
                if u.path == "/api/teams":
                    return self.reply(200, teams())
                if u.path == "/api/templates":  # global, so before the team switch
                    return self.reply(200, templates())
                if u.path == "/api/template":
                    return self.reply(200, load_template(q.get("name", "")))
                if u.path == "/api/overview":
                    return self.reply(200, overview())
                if u.path == "/api/live":  # every team's turns and messages in a time window
                    return self.reply(200, live(q.get("since")))
                if u.path == "/api/models":
                    return self.reply(200, models())
                if u.path == "/api/efforts":
                    return self.reply(200, EFFORTS)
                if u.path == "/api/config":  # app-wide, so before the team switch
                    return self.reply(200, app_config())
                if u.path == "/api/plugins":  # app-wide: every plugin, found and checked on each read
                    return self.reply(200, plugins_view())
                if u.path == "/theme.css":  # the theme plugin that is on, else empty
                    return self.reply(200, theme_css().encode(), "text/css; charset=utf-8", [("X-Content-Type-Options", "nosniff"), ("Cache-Control", "no-store")])
                if u.path.startswith("/plugins/"):  # a plugin's page.mjs or page.css, only while it is on; anything else is one 404
                    _, _, pid, name = (u.path.split("/") + ["", ""])[:4]
                    data = plugin_page(pid, name) if u.path.count("/") == 3 else None
                    if data is None:
                        return self.reply(404, {"error": "not found"})
                    return self.reply(200, data, PAGE_TYPES[name], [("X-Content-Type-Options", "nosniff"), ("Cache-Control", "no-store")])
                if u.path == "/api/plugin-feed":  # what one plugin's turns gave it, after a cursor, from one file
                    after = parse_qs(u.query, keep_blank_values=True).get("after", [None])[0]  # a blank one is no cursor: refused below
                    if after is not None and not after.isdigit():
                        raise Err("after takes the next of an earlier answer")
                    return self.reply(200, plugin_feed(q.get("id"), int(after) if after is not None else None))
                if u.path == "/api/schedules":  # every team's automations, or ?team=X's
                    return self.reply(200, schedules(team=q.get("team") or None))
                use_team(q.get("team") or no_team(), archived_ok=True)  # GETs only read, so archived teams can be viewed
                if u.path == "/api/members":
                    return self.reply(200, members())
                if u.path == "/api/usage":
                    return self.reply(200, usage())
                if u.path == "/api/mcp":
                    return self.reply(200, mcp_available())
                if u.path == "/api/settings":
                    return self.reply(200, settings())
                if u.path == "/api/groups":
                    return self.reply(200, member_groups())
                if u.path == "/api/commands":
                    return self.reply(200, commands(q.get("name", "")))
                if u.path == "/api/bgtail":
                    return self.reply(200, bg_tail(to_id(q.get("name", "")), q.get("id", "")))
                if u.path == "/api/files":
                    return self.reply(200, team_files())
                if u.path == "/api/links":
                    return self.reply(200, team_links())
                if u.path == "/api/file":
                    p, f = q.get("path", ""), None
                    if not any(x["path"] == p and x["exists"] for x in team_files()):
                        f = open_upload(p)  # the person's attachments
                        if not f:
                            return self.reply(404, {"error": "not one of the team's files"})
                    if not f:  # nonblock and a plain file: a fifo or device swapped in after the isfile check must not hang the server
                        f = os.fdopen(os.open(p, os.O_RDONLY | os.O_NONBLOCK | os.O_NOCTTY), "rb")
                        if not stat.S_ISREG(os.fstat(f.fileno()).st_mode):
                            f.close()
                            return self.reply(404, {"error": "not one of the team's files"})
                    with f:
                        big = os.fstat(f.fileno()).st_size > MAX_SERVE
                        data = b"" if big else f.read(MAX_SERVE + 1)  # one over: it can grow after the fstat
                    if big or len(data) > MAX_SERVE:
                        return self.reply(413, {"error": f"over {MAX_SERVE // 2**20} MB"})
                    kind = mimetypes.guess_type(p)[0] or ""
                    safe = kind.startswith("image/") and "svg" not in kind
                    if kind.startswith("text/") and kind != "text/html":  # code, markdown, csv: show as plain text
                        kind, safe = "text/plain; charset=utf-8", True
                    return self.reply(200, data, kind if safe else "application/octet-stream", [
                        ("X-Content-Type-Options", "nosniff"), ("Content-Security-Policy", "sandbox"),
                        ("Content-Disposition", ("inline" if safe else "attachment") + '; filename="' + re.sub(r"[^\w.-]", "_", os.path.basename(p)) + '"')])
                if u.path == "/api/journal":
                    return self.reply(200, {"text": read("log.md")})
                m = re.fullmatch(r"/api/queue/([a-z0-9-]+)", u.path)
                if m:
                    return self.reply(200, queue_list(m[1]))
                m = re.fullmatch(r"/api/pins/([a-z0-9-]+)", u.path)
                if m:
                    return self.reply(200, read_pins(m[1]))
                m = re.fullmatch(r"/api/search/([a-z0-9-]+)", u.path)
                if m:
                    return self.reply(200, search_log(m[1], q.get("q", "")))
                m = re.fullmatch(r"/api/log/([a-z0-9-]+)", u.path)
                if m:
                    return self.reply(200, read_log(m[1], int(q.get("after", 0)), int(q.get("limit", 0)), int(q["before"]) if "before" in q else None, q.get("topic")))
                self.reply(404, {"error": "not found"})
            except (Err, ValueError) as e:
                self.reply(400, {"error": str(e)})
            except Exception as e:  # answer instead of dropping the connection
                self.reply(500, {"error": f"{type(e).__name__}: {e}"})

        def do_POST(self):
            if not self.trusted():
                return
            if self.headers.get("Content-Type") != "application/json":  # forces a CORS preflight cross-site
                return self.reply(415, {"error": "send application/json"})
            size = int(self.headers.get("Content-Length") or 0)
            if size > MAX_UPLOAD * 4 // 3 + 2**20:  # base64 is 4/3 of the bytes, plus the rest of the JSON
                return self.reply(413, {"error": f"files are over {MAX_UPLOAD // 2**20} MB"})
            try:
                b = json.loads(self.rfile.read(size) or b"{}")
                if not isinstance(b, dict):
                    raise Err("expected a JSON object")
                s = lambda k: str(b.get(k) or "")  # noqa: E731
                given = {k: s(k) for k in SETTINGS if k in b}
                if "mcp" in b and not isinstance(b["mcp"], str):  # false or null would read as "" and lift the restriction
                    raise Err("mcp must be a string: names, none, or empty for every server")
                for k in ("sandbox", "favorite"):  # [], {}, null or 0 would read as "": sandbox off, star gone
                    if k in b and not isinstance(b[k], (bool, str)):
                        raise Err(f"{k} must be true or false")

                def need(k):  # for fields where "" means something ("default"), so a missing one mustn't read as it
                    if not isinstance(b.get(k), str):
                        raise Err(f"no {k} given")
                    return b[k]
                if self.path == "/api/teams":
                    tid, moved = new_team(s("name"), given, s("template") or None, b.get("members"))
                    return self.reply(200, {"ok": True, "id": tid, "moved": moved})
                if self.path == "/api/plugin":  # only what changes: `on`, `settings`; answers with the whole list
                    plugin_set(b.get("id"), b.get("on"), b.get("settings"), b.get("theme"))
                    tend()  # an Off or a saved setting acts now
                    return self.reply(200, plugins_view())
                if self.path == "/api/plugin-call":
                    return self.aside(lambda: plugin_call(b.get("id"), b.get("call"), b.get("args")))
                if self.path == "/api/config":
                    saved = save_config({k: v for k, v in b.items() if k != "team"})  # the page names a team in every POST
                    keep_awake()  # a changed mode applies now, not at the next tick
                    return self.reply(200, saved)
                if self.path == "/api/template-put":
                    return self.reply(200, {"ok": True, "name": put_template(s("name"), b.get("settings", {}), b.get("members", []), s("old_name") or None)})
                if self.path == "/api/template-delete":
                    return self.reply(200, {"ok": True, "note": delete_template(s("name"))})
                # automations aren't scoped to a team: `team` is the automation's own (add, edit), and ignored by the rest
                if self.path == "/api/schedule-add":
                    if b.get("topic") is not None and not isinstance(b["topic"], str):
                        raise Err("topic must be text")
                    return self.reply(200, {"ok": True, "id": schedule_add(to_id(s("to")), s("at"), s("days"), s("text"), name=b.get("name"), team=s("team") or no_team(), topic=b.get("topic"))})
                if self.path == "/api/schedule-edit":
                    if any(b.get(k) is not None and not isinstance(b[k], str) for k in ("team", "to", "at", "days", "text", "name", "topic")):
                        raise Err("team, to, at, days, text, name and topic must be text")
                    f = {k: b[k] for k in ("team", "to", "at", "days", "text", "name") if b.get(k) is not None}  # only the given keys change
                    schedule_edit(s("id"), to_id(f["to"]) if "to" in f else None, f.get("at"), f.get("days"), f.get("text"), name=f.get("name"), team=f.get("team"),
                                  topic=b["topic"] or "" if "topic" in b else None)  # null or "" clears it
                    return self.reply(200, {"ok": True})
                if self.path == "/api/schedule-pause":
                    schedule_pause(s("id"), b.get("paused"))
                    return self.reply(200, {"ok": True})
                if self.path == "/api/schedule-run":
                    to, started = schedule_run(s("id"), "you")
                    return self.reply(200, {"ok": True, "to": to, "started": started, "team": core.TEAM})  # the automation's: it may have moved
                if self.path == "/api/schedule-rm":
                    return self.reply(200, {"ok": True, "note": schedule_rm(s("id"))})
                if self.path == "/api/restore":
                    use_team(s("team") or no_team(), archived_ok=True)
                    return self.reply(200, {"ok": True, "note": restore()})
                use_team(s("team") or no_team())  # refuses an archived team: every POST below writes
                if self.path == "/api/template-save":
                    return self.reply(200, {"ok": True, "name": save_template(s("name"), b.get("members"))})
                if self.path == "/api/settings":
                    apply_settings(clean_settings(given, team_info(core.HOME).get("repo")))
                    return self.reply(200, {"ok": True})
                if self.path == "/api/topic":  # no id: create (member, name); an id: rename and/or close or reopen
                    return self.reply(200, {"ok": True, "id": save_topic(b.get("id"), b.get("name"), None if b.get("id") is not None else to_id(s("member")), b.get("closed"))})
                if self.path == "/api/group-save":
                    return self.reply(200, {"ok": True, "name": save_group(s("name"), s("text"), b.get("new") is True)})
                if self.path == "/api/archive":
                    return self.reply(200, {"ok": True, "notes": archive()})
                if self.path == "/api/say":  # the reply carries the turn's id: the page follows it if it is filed elsewhere
                    turn = uuid.uuid4().hex[:12]
                    return self.reply(200, {"ok": True, "note": page_say(to_id(s("name")), s("text"), b.get("files") or [], b.get("topic"), b.get("fixed"), turn, b.get("plugins"), b.get("via"), bool(b.get("look")), b.get("said")), "turn": turn})
                actions = {
                    "/api/move": lambda: move(to_id(s("name")), s("turn"), b.get("topic") or None, "you"),
                    "/api/hire": lambda: hire(s("name"), s("role"), s("repo").strip() or None,
                                              split_groups(s("groups")),
                                              s("cli") or "claude", s("model").strip() or None, s("effort").strip() or None, b.get("permanent") is True, b.get("icon")),
                    "/api/fire": lambda: fire(to_id(s("name"))),
                    "/api/pin": lambda: set_pin(to_id(s("name")), s("key"), s("who"), s("ts"), s("text"), b.get("on") is True),
                    "/api/queue-drop": lambda: drop(to_id(s("name")), s("id"), s("ts"), s("from"), s("text"), s("topic")),
                    "/api/stop": lambda: stop(to_id(s("name")), page_turn(b.get("turn"))),
                    "/api/terminal": lambda: open_terminal(to_id(s("name"))),
                    "/api/bgstop": lambda: stop_task(to_id(s("name")), s("id")),
                    "/api/model": lambda: set_model(to_id(s("name")), need("model")),
                    "/api/effort": lambda: set_effort(to_id(s("name")), need("effort")),
                    "/api/cli": lambda: set_cli(to_id(s("name")), need("cli"), b.get("session")),
                }
                if self.path not in actions:
                    return self.reply(404, {"error": "not found"})
                self.reply(200, {"ok": True, "note": actions[self.path]()})
            except (Err, ValueError) as e:
                self.reply(400, {"error": str(e)})
            except Exception as e:  # answer instead of dropping the connection
                self.reply(500, {"error": f"{type(e).__name__}: {e}"})

    class Server(HTTPServer):
        request_queue_size = 128  # the default 5 refuses some of a page's parallel fetches ("Failed to fetch")

    # Single-threaded on purpose: each request switches the global team. Every request is quick (turns run in drainers).
    try:
        server = Server(("127.0.0.1", port), Handler)
    except OSError as e:  # a plain message, not a traceback
        raise Err(f"can't listen on 127.0.0.1:{port}: {e}; is another `coteam ui` running?") from None
    resume()  # messages queued before a reboot

    def quiet():  # the cleanup below must not be cut short by a second signal, whichever kind started it
        try:
            signal.signal(signal.SIGINT, signal.SIG_IGN)
            signal.signal(signal.SIGTERM, signal.SIG_IGN)
        except ValueError:  # not the main thread (a test running serve in one)
            pass

    def term(*_):  # the Mac app quits the server with SIGTERM: end as Ctrl+C does, through the finally below
        quiet()
        raise KeyboardInterrupt

    try:
        signal.signal(signal.SIGTERM, term)
    except ValueError:
        pass
    print(f"coteam UI: http://127.0.0.1:{port}  (teams in {core.ROOT})", flush=True)
    checked, awoke = 0, float("-inf")  # keep-awake at once: monotonic() can start near 0 (macOS, Python 3.9)
    try:
        while True:
            if time.monotonic() - awoke >= 10:
                awoke = time.monotonic()
                keep_awake()
            if time.monotonic() >= due:
                tend()
            # handle_request() returns by the next keep-awake check, so checks stay ~10 s apart
            server.timeout = max(0.1, min(10, awoke + 10 - time.monotonic(), due - time.monotonic()))
            server.handle_request()
            if time.monotonic() - checked >= 60:
                checked = time.monotonic()
                try:
                    run_schedules()
                except Exception as e:  # never take the server down
                    print(f"schedules: {type(e).__name__}: {e}", flush=True)
    except KeyboardInterrupt:  # Ctrl+C: quit quietly
        quiet()
        print()
    finally:  # Ctrl+C and SIGTERM end here; members' turns are drainers of their own and go on. A SIGKILL or a crash skips this:
        quiet()  # (also for an error that ended the loop)
        quit_calls()  # plugin calls in flight die with their folders (see there for what a SIGKILL leaves)
        stop_awake()  # (after a SIGKILL the child's -w / tail --pid watcher releases it)
