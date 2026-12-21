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
from collections import namedtuple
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


Raw = namedtuple("Raw", "code body ctype headers", defaults=("application/json", ()))  # an answer that isn't a 200 with JSON
NOT_FOUND = Raw(404, {"error": "not found"})
ASIDE = object()  # a thread answers (Handler.aside)
NOSNIFF, NOSTORE = ("X-Content-Type-Options", "nosniff"), ("Cache-Control", "no-store")


def get_page(r):
    return Raw(200, (APP / "index.html").read_bytes(), "text/html; charset=utf-8", [("Content-Security-Policy", PAGE_CSP)])


def get_static(r):  # the page's own files, by name only; read per request like the page, so an edit shows on reload
    return Raw(200, (APP / r.url.path[1:]).read_bytes(), STATIC[r.url.path], [NOSTORE])


def get_theme(r):  # the theme plugin that is on, else empty
    return Raw(200, theme_css().encode(), "text/css; charset=utf-8", [NOSNIFF, NOSTORE])


def get_plugin_file(r):  # a plugin's page.mjs or page.css, only while it is on; anything else is one 404
    _, _, pid, name = (r.url.path.split("/") + ["", ""])[:4]
    data = plugin_page(pid, name) if r.url.path.count("/") == 3 else None
    return NOT_FOUND if data is None else Raw(200, data, PAGE_TYPES[name], [NOSNIFF, NOSTORE])


def get_plugin_feed(r):  # what one plugin's turns gave it, after a cursor, from one file
    after = parse_qs(r.url.query, keep_blank_values=True).get("after", [None])[0]  # a blank one is no cursor: refused below
    if after is not None and not after.isdigit():
        raise Err("after takes the next of an earlier answer")
    return plugin_feed(r.q.get("id"), int(after) if after is not None else None)


def get_file(r):
    """A file the team's members named in an answer, or one the person attached."""
    p, f = r.q.get("path", ""), None
    if not any(x["path"] == p and x["exists"] for x in team_files()):
        f = open_upload(p)  # the person's attachments
        if not f:
            return Raw(404, {"error": "not one of the team's files"})
    if not f:  # nonblock and a plain file: a fifo or device swapped in after the isfile check must not hang the server
        f = os.fdopen(os.open(p, os.O_RDONLY | os.O_NONBLOCK | os.O_NOCTTY), "rb")
        if not stat.S_ISREG(os.fstat(f.fileno()).st_mode):
            f.close()
            return Raw(404, {"error": "not one of the team's files"})
    with f:
        big = os.fstat(f.fileno()).st_size > MAX_SERVE
        data = b"" if big else f.read(MAX_SERVE + 1)  # one over: it can grow after the fstat
    if big or len(data) > MAX_SERVE:
        return Raw(413, {"error": f"over {MAX_SERVE // 2**20} MB"})
    kind = mimetypes.guess_type(p)[0] or ""
    safe = kind.startswith("image/") and "svg" not in kind
    if kind.startswith("text/") and kind != "text/html":  # code, markdown, csv: show as plain text
        kind, safe = "text/plain; charset=utf-8", True
    return Raw(200, data, kind if safe else "application/octet-stream", [
        NOSNIFF, ("Content-Security-Policy", "sandbox"),
        ("Content-Disposition", ("inline" if safe else "attachment") + '; filename="' + re.sub(r"[^\w.-]", "_", os.path.basename(p)) + '"')])


def done(note):
    return {"ok": True, "note": note}


def post_teams(r):
    tid, moved = new_team(r.s("name"), r.given, r.s("template") or None, r.b.get("members"))
    return {"ok": True, "id": tid, "moved": moved}


def post_plugin(r):  # only what changes: `on`, `settings`; answers with the whole list
    plugin_set(r.b.get("id"), r.b.get("on"), r.b.get("settings"), r.b.get("theme"))
    r.plugins_changed()  # an Off or a saved setting acts now
    return plugins_view()


def post_cli_check(r):
    if r.s("cli") not in CLIS:
        raise Err(f"say which CLI to check: one of {', '.join(CLIS)}")
    return {"ok": True, "started": cli_check_start(force=True, only=r.s("cli"))}


def post_config(r):
    saved = save_config({k: v for k, v in r.b.items() if k != "team"})  # the page names a team in every POST
    keep_awake()  # a changed mode applies now, not at the next tick
    return saved


# automations aren't scoped to a team: `team` is the automation's own (add, edit), and ignored by the rest
def post_schedule_add(r):
    b, s = r.b, r.s
    if b.get("topic") is not None and not isinstance(b["topic"], str):
        raise Err("topic must be text")
    return {"ok": True, "id": schedule_add(to_id(s("to")), s("at"), s("days"), s("text"), name=b.get("name"), team=s("team") or no_team(), topic=b.get("topic"))}


def post_schedule_edit(r):
    b = r.b
    if any(b.get(k) is not None and not isinstance(b[k], str) for k in ("team", "to", "at", "days", "text", "name", "topic")):
        raise Err("team, to, at, days, text, name and topic must be text")
    f = {k: b[k] for k in ("team", "to", "at", "days", "text", "name") if b.get(k) is not None}  # only the given keys change
    schedule_edit(r.s("id"), to_id(f["to"]) if "to" in f else None, f.get("at"), f.get("days"), f.get("text"), name=f.get("name"), team=f.get("team"),
                  topic=b["topic"] or "" if "topic" in b else None)  # null or "" clears it
    return {"ok": True}


def post_schedule_pause(r):
    schedule_pause(r.s("id"), r.b.get("paused"))
    return {"ok": True}


def post_schedule_run(r):
    to, started = schedule_run(r.s("id"), "you")
    return {"ok": True, "to": to, "started": started, "team": core.TEAM}  # the automation's: it may have moved


def post_restore(r):  # global: it switches by itself, as it writes to an archived team
    use_team(r.s("team") or no_team(), archived_ok=True)
    return done(restore())


def post_settings(r):
    apply_settings(clean_settings(r.given, team_info(core.HOME).get("repo")))
    return {"ok": True}


def post_say(r):  # the reply carries the turn's id: the page follows it if it is filed elsewhere
    b, turn = r.b, uuid.uuid4().hex[:12]
    note = page_say(to_id(r.s("name")), r.s("text"), b.get("files") or [], b.get("topic"), turn, b.get("plugins"), b.get("via"), bool(b.get("look")), b.get("said"))
    return {"ok": True, "note": note, "turn": turn}


# A route is one line in one of these tables, plus its function. A route gets the request: r.q (GET: the query's first values),
# r.name (the member in the path), r.b (POST: the JSON body) with r.s(key) and r.need(key). It returns what to send as JSON,
# or Raw for another answer. Global routes run before any team is switched to (some before one exists).
GET_GLOBAL = {
    "/": get_page,
    **dict.fromkeys(STATIC, get_static),
    "/theme.css": get_theme,  # and /plugins/<id>/<file>: get_plugin_file
    "/api/teams": lambda r: teams(),
    "/api/templates": lambda r: templates(),
    "/api/template": lambda r: load_template(r.q.get("name", "")),
    "/api/overview": lambda r: overview(),
    "/api/live": lambda r: live(r.q.get("since")),  # every team's turns and messages in a time window
    "/api/models": lambda r: models(),
    "/api/efforts": lambda r: EFFORTS,
    "/api/config": lambda r: app_config(),
    "/api/plugins": lambda r: plugins_view(),  # every plugin, found and checked on each read
    "/api/plugin-feed": get_plugin_feed,
    "/api/schedules": lambda r: schedules(team=r.q.get("team") or None),  # every team's automations, or ?team=X's
}
# Team routes run after `team=` is switched to. GETs only read, so archived teams can be viewed.
GET_TEAM = {
    "/api/members": lambda r: members(),
    "/api/mcp": lambda r: mcp_available(),
    "/api/settings": lambda r: settings(),
    "/api/groups": lambda r: member_groups(),
    "/api/commands": lambda r: commands(r.q.get("name", "")),
    "/api/bgtail": lambda r: bg_tail(to_id(r.q.get("name", "")), r.q.get("id", "")),
    "/api/files": lambda r: team_files(),
    "/api/links": lambda r: team_links(),
    "/api/file": get_file,
    "/api/journal": lambda r: {"text": read("log.md")},
}
GET_MEMBER = {  # team routes about one member: <the key><member>
    "/api/queue/": lambda r: queue_list(r.name),
    "/api/pins/": lambda r: read_pins(r.name),
    "/api/search/": lambda r: search_log(r.name, r.q.get("q", "")),
    "/api/log/": lambda r: read_log(r.name, int(r.q.get("after", 0)), int(r.q.get("limit", 0)), int(r.q["before"]) if "before" in r.q else None, r.q.get("topic")),
}
POST_GLOBAL = {
    "/api/teams": post_teams,
    "/api/plugin": post_plugin,
    "/api/plugin-call": lambda r: r.aside(lambda: plugin_call(r.b.get("id"), r.b.get("call"), r.b.get("args"))),
    "/api/config": post_config,
    "/api/cli-update": lambda r: cli_update_start(r.s("cli")) or {"ok": True},  # a native install's own `update`, detached; the page reads /api/config
    "/api/cli-check": post_cli_check,  # Check now: one CLI, in the background, the page reads /api/config
    "/api/template-put": lambda r: {"ok": True, "name": put_template(r.s("name"), r.b.get("settings", {}), r.b.get("members", []), r.s("old_name") or None)},
    "/api/template-delete": lambda r: done(delete_template(r.s("name"))),
    "/api/schedule-add": post_schedule_add,
    "/api/schedule-edit": post_schedule_edit,
    "/api/schedule-pause": post_schedule_pause,
    "/api/schedule-run": post_schedule_run,
    "/api/schedule-rm": lambda r: done(schedule_rm(r.s("id"))),
    "/api/restore": post_restore,
}
# Team routes run after the body's `team` is switched to; an archived team is refused, as every one of them writes.
POST_TEAM = {
    "/api/template-save": lambda r: {"ok": True, "name": save_template(r.s("name"), r.b.get("members"))},
    "/api/settings": post_settings,
    # no id: create (member, name); an id: rename and/or close or reopen
    "/api/topic": lambda r: {"ok": True, "id": save_topic(r.b.get("id"), r.b.get("name"), None if r.b.get("id") is not None else to_id(r.s("member")), r.b.get("closed"), r.b.get("delete", False))},
    "/api/group-save": lambda r: {"ok": True, "name": save_group(r.s("name"), r.s("text"), r.b.get("new") is True)},
    "/api/archive": lambda r: {"ok": True, "notes": archive()},
    "/api/say": post_say,
    "/api/talk-log": lambda r: {"ok": True, "kept": talk_log(r.b.get("talk"), r.b.get("lines"))},
    "/api/talk-delete": lambda r: {"ok": True, "removed": talk_delete(r.b.get("talk"))},
    "/api/move": lambda r: done(move(to_id(r.s("name")), r.s("turn"), r.b.get("topic") or None, "you")),
    "/api/hire": lambda r: done(hire(r.s("name"), r.s("role"), r.s("repo").strip() or None, split_groups(r.s("groups")), r.s("cli") or "claude",
                                     r.s("model").strip() or None, r.s("effort").strip() or None, r.b.get("permanent") is True, r.b.get("icon"))),
    "/api/fire": lambda r: done(fire(to_id(r.s("name")))),
    "/api/pin": lambda r: done(set_pin(to_id(r.s("name")), r.s("key"), r.s("who"), r.s("ts"), r.s("text"), r.b.get("on") is True)),
    "/api/queue-drop": lambda r: done(drop(to_id(r.s("name")), r.s("id"), r.s("ts"), r.s("from"), r.s("text"), r.s("topic"))),
    "/api/stop": lambda r: done(stop(to_id(r.s("name")), page_turn(r.b.get("turn")))),
    "/api/terminal": lambda r: done(open_terminal(to_id(r.s("name")))),
    "/api/bgstop": lambda r: done(stop_task(to_id(r.s("name")), r.s("id"))),
    "/api/topic-auto": lambda r: done(set_auto_label(to_id(r.s("name")), r.b.get("on"))),
    "/api/model": lambda r: done(set_model(to_id(r.s("name")), r.need("model"))),
    "/api/effort": lambda r: done(set_effort(to_id(r.s("name")), r.need("effort"))),
    "/api/cli": lambda r: done(set_cli(to_id(r.s("name")), r.need("cli"), r.b.get("session"))),
}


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
            return ASIDE

        def trusted(self):
            # Any web page you visit could otherwise POST here (or DNS-rebind to it) and make members run code.
            origin = self.headers.get("Origin")
            if self.headers.get("Host") in allowed and (origin is None or origin.split("//", 1)[-1] in allowed):
                return True
            self.reply(403, {"error": "forbidden"})
            return False

        plugins_changed = staticmethod(tend)

        def answer(self, out):
            if out is not ASIDE:
                self.reply(*out) if isinstance(out, Raw) else self.reply(200, out)

        def s(self, k):
            return str(self.b.get(k) or "")

        def need(self, k):  # for fields where "" means something ("default"), so a missing one mustn't read as it
            if not isinstance(self.b.get(k), str):
                raise Err(f"no {k} given")
            return self.b[k]

        def do_GET(self):
            if not self.trusted():
                return
            u = urlsplit(self.path)
            self.q = {k: v[0] for k, v in parse_qs(u.query).items()}
            if u.path == "/favicon.ico":  # asked for by browsers that skip the page's <link rel="icon">
                u = u._replace(path="/app/icon.png")
            self.url = u
            try:
                route = GET_GLOBAL.get(u.path) or (get_plugin_file if u.path.startswith("/plugins/") else None)
                if not route:
                    use_team(self.q.get("team") or no_team(), archived_ok=True)
                    route = GET_TEAM.get(u.path)
                    if not route:
                        prefix, _, self.name = u.path.rpartition("/")
                        route = GET_MEMBER.get(prefix + "/") if re.fullmatch(r"[a-z0-9-]+", self.name) else None
                self.answer(route(self) if route else NOT_FOUND)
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
                self.b = b = json.loads(self.rfile.read(size) or b"{}")
                if not isinstance(b, dict):
                    raise Err("expected a JSON object")
                self.given = {k: self.s(k) for k in SETTINGS if k in b}
                if "mcp" in b and not isinstance(b["mcp"], str):  # false or null would read as "" and lift the restriction
                    raise Err("mcp must be a string: names, none, or empty for every server")
                for k in ("sandbox", "favorite"):  # [], {}, null or 0 would read as "": sandbox off, star gone
                    if k in b and not isinstance(b[k], (bool, str)):
                        raise Err(f"{k} must be true or false")
                route = POST_GLOBAL.get(self.path)
                if not route:
                    use_team(self.s("team") or no_team())  # refuses an archived team: every route in POST_TEAM writes
                    route = POST_TEAM.get(self.path)
                self.answer(route(self) if route else NOT_FOUND)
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
                    cli_check_start()  # once a day: a thread, never waited for
                except Exception as e:  # a damaged cache must not stop the round
                    print(f"cli versions: {type(e).__name__}: {e}", flush=True)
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
