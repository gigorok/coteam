#!/usr/bin/env python3
"""Telegram: a program that stays, run by coteam as `python -I server.py run` while the plugin is on. It reads the plugin's feed
from coteam and sends it to the human through their own bot, each team's messages in a topic of its own (it turns the bot's topic
mode on for that, and makes and renames the topics). Nothing written to the bot is read, except while no id is set: who wrote,
to show the human their id. stderr lines are what the Plugins page shows; the end
of stdin means stop. Imports nothing from coteam. The token is in every Telegram URL: no URL or exception text is ever printed."""
import http.client
import json
import os
import re
import ssl
import sys
import threading
import time
import urllib.error
import urllib.request
from datetime import datetime

API = "https://api.telegram.org"
TEST_API = os.environ.get("COTEAM_TELEGRAM_API", "")  # the tests' fake Telegram; only this computer is ever taken from it
if not re.fullmatch(r"http://127\.0\.0\.1:\d+", TEST_API):
    TEST_API = ""
TOKEN = re.compile(r"\d+:[A-Za-z0-9_-]+")
CHAT = re.compile(r"[1-9]\d{0,19}")
OLD = 3600  # seconds: a message older than this is only counted
TEXT_MAX = 4096  # Telegram's limit, in UTF-16 units
NAME_MAX = 128  # characters of a topic's name, Telegram's limit
ANSWER_MAX = 1024 * 1024
GIST = 200  # characters of an answer that go to the phone
SHORT = 20  # a sentence shorter than this ("Done.") takes the next one along
REPORT = ("Branch:", "Commit:", "Tests:", "Screenshots:", "Not checked:")  # the labels of a member's report
# `code`, an image or a link, a leftover mark; leaving "[" out of the address keeps it linear
MARKUP = re.compile(r"`([^`]*)`|(!?)\[([^\[\]]*)\]\((?:[^()\[]|\([^()\[]*\))*\)|\*\*|`")
LIST_MARK = re.compile(r"(?:[-*+]|\d{1,9}[.)])\s+(?:\[[ xX]\]\s+)?")
# shortcut: an abbreviation before a capital or a digit ("см. README", "e.g. JSON") ends a sentence; list them if that cuts badly
SENTENCE_END = re.compile(r"""[.!?…]["'»”)]*(?= )""")  # no space after it, as in server.py or v0.4.0: no end
try:
    UNIT = min(1.0, float(os.environ.get("COTEAM_RUN_SECOND") or 1))  # the supervisor's second, short in the tests
except ValueError:
    UNIT = 1.0
last_line = None


class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *args):
        return None


local = urllib.request.build_opener(urllib.request.ProxyHandler({}), NoRedirect)  # coteam and the tests: never through a proxy
telegram = local if TEST_API else urllib.request.build_opener(NoRedirect)  # certificates are checked, as urllib does by default


class Failed(Exception):
    """A call to Telegram that didn't work; code 0: no usable answer."""

    def __init__(self, code, why, retry_after=None):
        super().__init__(why)
        self.code, self.why, self.retry_after = code, why, retry_after


def say(line):
    """A line for the Plugins page; the same one again is not repeated."""
    global last_line
    if line != last_line:
        print(line, file=sys.stderr, flush=True)
        last_line = line


def wait(seconds):
    time.sleep(seconds * UNIT)


def park():
    """Nothing to do until coteam ends us (a saved setting starts us again)."""
    threading.Event().wait()


def call(token, method, params, timeout):
    req = urllib.request.Request(f"{TEST_API or API}/bot{token}/{method}", json.dumps(params).encode(), {"Content-Type": "application/json"})
    code, body = 200, b""
    try:
        try:
            with telegram.open(req, timeout=timeout) as r:
                body = r.read(ANSWER_MAX)
        except urllib.error.HTTPError as e:
            code = e.code
            body = e.read(ANSWER_MAX)
    except (OSError, http.client.HTTPException, ValueError) as e:
        reason = getattr(e, "reason", e)
        if isinstance(reason, ssl.SSLCertVerificationError):
            raise Failed(0, "Telegram's certificate can't be checked, so nothing is sent. This Python may have no certificates (python.org's: run "
                            "\"Install Certificates.command\" in its folder), or something on the network replaces them.") from None
        if code == 200:
            raise Failed(0, f"can't reach Telegram ({type(e if isinstance(reason, str) else reason).__name__}); trying again") from None
    try:
        answer = json.loads(body)
        if code == 200 and answer["ok"] is True:
            return answer["result"]
    except (ValueError, KeyError, TypeError, RecursionError):
        answer = None
    answer = answer if isinstance(answer, dict) else {}
    why = str(answer.get("description") or (f"HTTP {code}" if code != 200 else "an answer that isn't Telegram's"))
    why = "".join(c for c in why if c.isprintable()).replace(token, "•••")[:200]  # in this order: one inside the token would hide it
    more = answer.get("parameters")
    after = more.get("retry_after") if isinstance(more, dict) else None
    raise Failed(code if code != 200 else 0, why, min(after, 86400) if isinstance(after, int) and after > 0 else None)


def hold(e, delay):
    """Says what went wrong and waits as long as it calls for; returns the delay to pass back next time."""
    if e.code == 429 and e.retry_after:
        say(f"Telegram asks to wait {e.retry_after} s")
        wait(e.retry_after)
        return delay
    if e.code in (401, 404):
        say("Telegram doesn't know this bot token. Copy it from @BotFather again and save it.")
        park()
    if e.code == 403 or e.code == 400 and "chat not found" in e.why.lower():
        say(f"The bot can't write to you: open it in Telegram, press Start, and check Your Telegram id. Telegram says: {e.why}")
        delay = min(max(2 * delay, 60), 600)
    elif e.code == 409:
        say(f"Something else reads this bot's messages (a webhook or another program), so your id can't be shown. Telegram says: {e.why}")
        delay = min(max(2 * delay, 60), 600)
    else:
        say(f"Telegram: {e.why}; trying again" if e.code else e.why)
        delay = min(max(2 * delay, 5), 300)
    wait(delay)
    return delay


def find_id(token):
    """No id is set: show who writes to the bot, their first name and id and nothing else."""
    say("Your Telegram id isn't set: open your bot in Telegram, press Start and write to it; a line with your id and name will show "
        "here. Put that id into Your Telegram id.")
    offset, delay = 0, 0
    while True:
        try:
            updates = call(token, "getUpdates", {"offset": offset, "timeout": 50, "allowed_updates": ["message"]}, 65)
        except Failed as e:
            delay = hold(e, delay)
            continue
        delay = 0
        for u in updates if isinstance(updates, list) else []:
            try:
                offset = max(offset, u["update_id"] + 1)
                who = u["message"]["from"]
                if u["message"]["chat"]["type"] == "private":
                    name = "".join(c if c.isprintable() else " " for c in str(who["first_name"]))[:32]  # a stranger chooses it
                    say(f"Id {int(who['id'])} wrote to the bot: {json.dumps(name, ensure_ascii=False)}")  # the id first: a name can't fake it
            except (KeyError, TypeError, ValueError):
                pass
        wait(1)


def plain(text):
    """One line without markup: a link is its words, an image is nothing, what stands between backticks stays as it is."""
    def words(m):
        if m[1] is not None:
            return m[1]
        return "" if m[2] or m[3] is None else m[3].replace("`", "").replace("**", "")
    return " ".join(MARKUP.sub(words, text).split())


def gist(text):
    """The beginning of an answer's prose as one plain line of about GIST characters, "" if it has none. Passed over: a report's
    lines (from a label to the next blank line), code blocks, tables, quotes, rules and images; a heading is taken only when there
    is no prose. Code indented by 4 spaces counts as prose."""
    prose, heading, fence, block, report = "", "", "", False, False
    for line in text.splitlines():
        s = line.strip()
        if fence:
            if s.startswith(fence) and not s.strip(fence[0]):
                fence = ""
            continue
        mark = LIST_MARK.match(s)  # off first: a list item may open a fence
        if mark and s.strip("-*_ "):  # "* * *" stays a rule
            s = s[mark.end():]
        if s.startswith(("```", "~~~")):
            marks = s[:len(s) - len(s.lstrip(s[0]))]
            if s[0] == "~" or "`" not in s[len(marks):]:  # ```x``` on one line is inline code
                fence, block = marks, True
                continue
        # shortcut: a table is known by its leading "|", parse the delimiter row if members write them without
        report = report and bool(s)
        if not s or s[0] in "|>" or len(s) > 2 and s[0] in "-*_=" and not s.replace(s[0], "").strip():
            block = True
            continue
        if report:
            continue
        words = plain(s)
        title = words.lstrip("#")
        if title != words and title[:1] in ("", " "):
            heading, block = heading or title.strip(), True
            continue
        if words.startswith(REPORT):
            report, block = True, True
            continue
        if not words:
            continue
        if prose:
            prose += "; " if (block or mark) and prose[-1] not in ".!?…:;," else " "
        prose, block = prose + words, False
        if len(prose) > GIST:
            break
    prose = prose or heading
    if len(prose) <= GIST:
        return prose
    end = 0
    for m in SENTENCE_END.finditer(prose[:GIST + 1]):
        if not prose[m.end() + 1].islower():  # "e.g. this" ends nothing
            end = m.end()
    if end >= SHORT:
        return prose[:end]
    return prose[:GIST + 1].rsplit(" ", 1)[0][:GIST].rstrip(" ,;:-–—") + "…"


def message(item, in_topic=False):
    """What goes to the phone for one feed item, None for nothing. The one place for the wording. A team's topic names the team."""
    who = str(item.get("display") or item.get("member"))
    if not in_topic:
        who = f"{item.get('team_name') or item.get('team')}, {who}"
    if item.get("kind") == "needs":
        return f"{who} needs you: {item.get('text')}"
    if item.get("kind") == "answer":
        summary, text = item.get("summary"), item.get("text")  # the summary is the one made to be read aloud
        said = isinstance(summary, str) and plain(summary) or isinstance(text, str) and gist(text)
        return f"{who}: {said or 'answered'}"
    return None


def fit(text, most=TEXT_MAX):
    """At most `most` UTF-16 units, and no half of a surrogate pair."""
    text = text.encode("utf-16-le", "surrogatepass").decode("utf-16-le", "replace")
    units = text.encode("utf-16-le")
    return text if len(units) <= 2 * most else units[:2 * (most - 1)].decode("utf-16-le", "ignore") + "…"


def stale(item):
    try:
        return time.time() - datetime.fromisoformat(item["ts"]).timestamp() > OLD
    except (KeyError, TypeError, ValueError):
        return False


def refused(e):
    """Telegram said no to this very request (a chat it can't write to is waited out instead)."""
    return e.code == 400 and "chat not found" not in e.why.lower()


def bot_topics(token):
    """The bot's id, for keeping its topics; its private chats' topics are turned on here if need be, asked once. Only getMe is
    waited for. None: getMe's answer makes no sense, so everything goes without topics."""
    delay = 0
    while True:
        try:
            me = call(token, "getMe", {}, 30)
            break
        except Failed as e:
            delay = hold(e, delay)
    if delay:
        say("Telegram answers again.")
    if not isinstance(me, dict) or not isinstance(me.get("id"), int):
        say("Telegram's answer about the bot makes no sense, so all teams share one chat.")
        return None
    if not me.get("has_topics_enabled"):
        try:
            call(token, "setMySettings", {"has_topics_enabled": True}, 30)
        except Failed as e:  # the topics are still asked for: they work once the human turns them on
            say(f"Telegram didn't turn topics on. Turn them on for your bot in @BotFather. Telegram says: {e.why}")
    return me["id"]


class Topics:
    """A topic per team in the private chat, team id -> (message_thread_id, name). Kept in the data folder for one bot and chat:
    another's ids mean nothing. No token there: members can read the folder."""

    def __init__(self, token, chat, bot, data):
        self.token, self.chat, self.bot, self.path = token, chat, bot, os.path.join(data, "topics.json")
        self.teams = {}
        try:
            with open(self.path, encoding="utf-8") as f:
                saved = json.load(f)
            if (saved["bot"], saved["chat"]) == (bot, chat):
                self.teams = {k: (int(thread), str(name)) for k, (thread, name) in saved["teams"].items()}
        except Exception:  # missing or damaged, in whatever way: the topics are made again
            pass

    def keep(self, team, thread, name):
        self.teams[team] = (thread, name)
        try:
            with open(self.path + ".tmp", "w", encoding="utf-8") as f:
                json.dump({"bot": self.bot, "chat": self.chat, "teams": self.teams}, f)
            os.replace(self.path + ".tmp", self.path)
        except OSError as e:  # not worth ending for: each new start would make a topic and end again
            say(f"can't save the topics, so they are made anew at the next start ({type(e).__name__})")

    def thread(self, item):
        """The id of the item's team's topic, made at its first message and renamed with the team; None: send without."""
        team = str(item.get("team") or "")
        if team not in self.teams:
            return self.make(item)
        thread, old = self.teams[team]
        name = topic_name(item)
        if name != old:
            try:
                call(self.token, "editForumTopic", {"chat_id": self.chat, "message_thread_id": thread, "name": name}, 30)
            except Failed as e:
                if "not_modified" not in e.why.lower():  # that one: renamed already, and the answer was lost
                    return thread  # shortcut: the old name stays until the try of a later message works
            self.keep(team, thread, name)
        return thread

    def make(self, item):
        """A new topic for the item's team, asked for once; None: the message goes without one."""
        team, name = str(item.get("team") or ""), topic_name(item)
        if not team:
            return None
        try:
            made = call(self.token, "createForumTopic", {"chat_id": self.chat, "name": name}, 30)
            thread = made.get("message_thread_id") if isinstance(made, dict) else None
            if not isinstance(thread, int):
                raise Failed(0, "nothing that makes sense")
        except Failed as e:  # what to do is in every such line: the page keeps only the last few
            say(f"No topic, so a message goes without one. If this stays, turn topics on for your bot in @BotFather. Telegram says: {e.why}")
            return None
        self.keep(team, thread, name)
        return thread


def topic_name(item):
    return fit(str(item.get("team_name") or item.get("team")), NAME_MAX)


def send(token, chat, text, too_old=lambda: False, thread=None):
    """One message, tried until Telegram takes or refuses it; False if it grew too old while waiting. A refusal of one for a
    topic is raised: it may be the topic's fault."""
    delay, held = 0, False
    params = {"chat_id": chat, "text": fit(text), "link_preview_options": {"is_disabled": True}}
    if thread:
        params["message_thread_id"] = thread
    while not too_old():
        try:
            call(token, "sendMessage", params, 30)
        except Failed as e:
            if refused(e):
                if thread:
                    raise
                say(f"Telegram refused a message, so it is left out: {e.why}")
                return True
            delay, held = hold(e, delay), True
            continue
        if held:
            say("Telegram takes messages again.")
        return True
    return False


def deliver(token, chat, topics, item, too_old):
    """The item into its team's topic, else without one: a topic never costs a message. False as for send()."""
    thread = topics.thread(item) if topics else None
    for again in (True, False):
        if not thread:
            break
        try:
            return send(token, chat, message(item, True), too_old, thread)
        except Failed as e:
            why = e.why.lower()  # "message thread not found": the human deleted the topic. Matched loosely
            thread = topics.make(item) if again and ("thread" in why or "topic" in why) else None
    return send(token, chat, message(item), too_old)


def feed(url, after=None):
    """coteam's answer about the plugin's feed, waiting out a failure."""
    while True:
        try:
            with local.open(f"{url}/api/plugin-feed?id=telegram" + ("" if after is None else f"&after={after}"), timeout=30) as r:
                return json.loads(r.read())
        except (OSError, http.client.HTTPException, ValueError) as e:
            say(f"can't read the news from coteam ({type(e).__name__}); trying again")
            wait(10)


def tell(token, chat, skip, data, url):
    """Every item of the feed once, the cursor saved after each one sent. shortcut: stopped between a send and its save, that one
    is sent again; a feed trimmed while we were away loses its oldest without a word."""
    cursor = os.path.join(data, "cursor")
    try:
        with open(cursor) as f:
            saved = int(f.read())
    except (OSError, ValueError):
        saved = None
    after = feed(url)["next"] if saved is None else saved  # the first start begins at the end

    def save():
        nonlocal saved
        if after != saved:
            with open(cursor + ".tmp", "w") as f:
                f.write(str(after))
            os.replace(cursor + ".tmp", cursor)
            saved = after

    saved = None
    save()  # written at every start, before anything is sent: where it can't be, sending would repeat for ever
    bot = bot_topics(token)
    topics = Topics(token, chat, bot, data) if bot else None
    old = 0  # items passed over as too old, not yet told

    def tell_old():
        nonlocal old
        if old:
            send(token, chat, f"{old} older message{'s' if old > 1 else ''} not sent")
            old = 0

    while True:
        page = feed(url, after)
        for item in page.get("items", []):
            wanted = message(item) is not None and not {str(item.get(k)).casefold() for k in ("team", "team_name")} & skip
            if wanted and not stale(item):
                tell_old()
                if deliver(token, chat, topics, item, lambda: stale(item)):
                    after = item["id"]
                    save()
                    continue
            old += wanted
            after = item["id"]
        if not page.get("items"):
            tell_old()
            after = page["next"]
            save()
            wait(2.5)


def until_stdin_ends():
    while os.read(0, 4096):
        pass
    os._exit(0)  # at once, also in the middle of a wait or a long poll


def main():
    sys.stderr.reconfigure(encoding="utf-8", errors="replace")
    start = json.loads(sys.stdin.readline())
    threading.Thread(target=until_stdin_ends, daemon=True).start()
    token, chat, skip = (start["settings"].get(k, "").strip() for k in ("token", "chat", "skip"))
    if not token:
        say("Bot token isn't set: make a bot with @BotFather in Telegram and paste its token.")
        park()
    if not TOKEN.fullmatch(token):
        say("The bot token doesn't look like one (digits, a colon, then letters): copy it from @BotFather again.")
        park()
    if not chat:
        find_id(token)
    if not CHAT.fullmatch(chat):
        say(("That id is a group's (it is negative): coteam writes only to a private chat with you." if chat.startswith("-") else
             "Your Telegram id must be a positive number.") + " Clear the field to see your own id.")
        park()
    skip = {t.strip().casefold() for t in skip.split(",") if t.strip()}
    say(f"Sending to Telegram id {chat}" + (f", leaving out: {', '.join(sorted(skip))}" if skip else "") + ".")
    tell(token, int(chat), skip, start["data"], start["url"])


if __name__ == "__main__":
    main()
