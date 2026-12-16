#!/usr/bin/env python3
"""Telegram: a program that stays, run by coteam as `python -I server.py run` while the plugin is on. It reads the plugin's feed
from coteam and sends it to the human through their own bot, each team's messages in a topic of its own (it turns the bot's topic
mode on for that, and makes and renames the topics). A second thread reads what is written to the bot: only the human's text in a
team's topic goes to coteam, to that team's lead. While no id is set, only who wrote is read, to show the human their id. stderr
lines are what the Plugins page shows; the end of stdin means stop. Imports nothing from coteam. The token is in every Telegram
URL: no URL or exception text is ever printed."""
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
OLD = 3600  # seconds: a message older than this is only counted, or, written to the bot, not delivered
# seconds without an update after which all that waits is asked for: after a quiet week Telegram numbers updates anew, maybe lower
NEW_IDS = 6 * 86400
ELSEWHERE = "Write in a team's topic; a team's topic appears with its first message."
ONLY_TEXT = "Only plain text can be sent to coteam for now."
TOO_OLD = "Too old, so it was not sent to the lead. Send it again."
# what a message carries instead of text; one with none of these (a renamed topic, a pin) is Telegram's own and gets no answer
NOT_TEXT = {"photo", "animation", "audio", "document", "video", "video_note", "voice", "sticker", "contact", "location", "venue",
            "poll", "dice", "game", "story", "paid_media", "checklist", "rich_message", "widget"}
TEXT_MAX = 4096  # Telegram's limit, in UTF-16 units
NAME_MAX = 128  # characters of a topic's name, Telegram's limit
ANSWER_MAX = 1024 * 1024
UPDATES_MAX = 32 * ANSWER_MAX  # getUpdates: several long messages, each with what it quotes; cut, it would be asked for for ever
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
said = threading.Lock()  # both threads print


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
    with said:
        if line != last_line:
            print(line, file=sys.stderr, flush=True)
            last_line = line


def wait(seconds):
    time.sleep(seconds * UNIT)


def park():
    """Nothing to do until coteam ends us (a saved setting starts us again)."""
    threading.Event().wait()


def call(token, method, params, timeout, most=ANSWER_MAX):
    req = urllib.request.Request(f"{TEST_API or API}/bot{token}/{method}", json.dumps(params).encode(), {"Content-Type": "application/json"})
    code, body = 200, b""
    try:
        try:
            with telegram.open(req, timeout=timeout) as r:
                body = r.read(most)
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


def hold(e, delay, cannot="what you write can't be read"):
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
        say(f"Something else reads this bot's messages (a webhook or another program), so {cannot}. Telegram says: {e.why}")
        delay = min(max(2 * delay, 60), 600)
    else:
        say(f"Telegram: {e.why}; trying again" if e.code else e.why)
        delay = min(max(2 * delay, 5), 300)
    wait(delay)
    return delay


def updates(token, offset, timeout, cannot="what you write can't be read"):
    """getUpdates from offset, tried until Telegram answers."""
    delay = 0
    while True:
        try:
            got = call(token, "getUpdates", {"offset": offset, "limit": 10, "timeout": timeout, "allowed_updates": ["message"]}, timeout + 15, UPDATES_MAX)
        except Failed as e:
            delay = hold(e, delay, cannot)
            continue
        if delay:
            say("Telegram answers again.")
        return got if isinstance(got, list) else []


def find_id(token):
    """No id is set: show who writes to the bot, their first name and id and nothing else."""
    say("Your Telegram id isn't set: open your bot in Telegram, press Start and write to it; a line with your id and name will show "
        "here. Put that id into Your Telegram id.")
    offset = 0
    while True:
        for u in updates(token, offset, 50, "your id can't be shown"):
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
        self.teams = {}  # the other thread reads a copy of it, to know whose topic was written in
        self.failed = False  # the last topic asked for wasn't made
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
            self.failed = True
            say(f"No topic, so a message goes without one. If this stays, turn topics on for your bot in @BotFather. Telegram says: {e.why}"
                if e.code else f"No topic, so a message goes without one: {e.why.removesuffix('; trying again')}")
            return None
        if self.failed:
            self.failed = False
            say("Topics work now.")
        self.keep(team, thread, name)
        return thread


def topic_name(item):
    return fit(str(item.get("team_name") or item.get("team")), NAME_MAX)


def send(token, chat, text, too_old=lambda: False, thread=None, reply_to=None):
    """One message, tried until Telegram takes or refuses it; False if it grew too old while waiting. A refusal of one for a
    topic is raised: it may be the topic's fault."""
    delay, held = 0, False
    params = {"chat_id": chat, "text": fit(text), "link_preview_options": {"is_disabled": True}}
    if thread:
        params["message_thread_id"] = thread
    if reply_to:
        params["reply_parameters"] = {"message_id": reply_to, "allow_sending_without_reply": True}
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


def post(url, team, text, written):
    """The text to the team's lead, as the page sends it. "" once coteam has it, else what to answer; a coteam that can't be
    reached is waited for, and one that is slow to answer too: a try given up is still carried out. shortcut: the connection lost
    after coteam took the text, it is sent twice; /api/say needs an id for that."""
    body = json.dumps({"team": team, "name": "lead", "text": text, "via": "telegram"}).encode()
    req = urllib.request.Request(f"{url}/api/say", body, {"Content-Type": "application/json"})
    while time.time() - written < OLD:
        try:
            with local.open(req, timeout=OLD):
                return ""
        except urllib.error.HTTPError as e:  # coteam said no; its reason is for the human
            try:
                why = str(json.loads(e.read(ANSWER_MAX))["error"])
            except (OSError, http.client.HTTPException, ValueError, KeyError, TypeError, RecursionError):
                why = f"HTTP {e.code}"
            return f"Not sent: {why}"
        except (OSError, http.client.HTTPException) as e:
            say(f"can't reach coteam ({type(e).__name__}); trying again")
            wait(10)
    return TOO_OLD


def take(token, chat, skip, url, topics, msg, taken):
    """One message written to the bot. False: not from the human, so nothing is answered or kept. taken() is called once coteam
    has it, before anything that can take a while: stopped then, it would be sent again."""
    who, where = msg.get("from") or {}, msg.get("chat") or {}
    if not (where.get("type") == "private" and where.get("id") == chat and who.get("id") == chat):
        return False
    thread = msg.get("message_thread_id")

    def answer(text):
        try:
            send(token, chat, text, thread=thread, reply_to=msg["message_id"])
        except Failed:  # only for one into a topic, which may be gone: once more outside it
            send(token, chat, text, reply_to=msg["message_id"])

    # not the human's own words, though they sent it: a bot's or a channel's, forwarded or made through a bot
    origin = msg.get("forward_origin") or {}
    if msg.get("sender_chat") or msg.get("via_bot") or origin.get("type") in ("chat", "channel") or (origin.get("sender_user") or {}).get("is_bot"):
        answer("What a bot or a channel wrote is not sent to coteam.")
        return True
    text = msg.get("text")
    if not isinstance(text, str):
        if NOT_TEXT & msg.keys():
            answer(ONLY_TEXT)
        return True
    teams = dict(topics.teams)
    team = next((t for t, (topic, _) in teams.items() if topic == thread), None)
    if team is None or (text.split() or [""])[0].split("@")[0] == "/start":
        answer(ELSEWHERE)
    # shortcut: by name, only the topic's last known one is checked: a team renamed, then left out by the new name, is written to
    # until it has news again. List ids there, or have coteam say the names, if that bites
    elif {team.casefold(), teams[team][1].casefold()} & skip:
        answer("This team is left out in coteam's settings, so it was not sent.")
    else:
        why = post(url, team, text, msg["date"])
        if why:
            answer(why)  # the place is saved after this: stopped before, the message is tried again, not lost without a word
        else:
            taken()
            try:  # the sign that coteam has it; tried once
                call(token, "setMessageReaction", {"chat_id": chat, "message_id": msg["message_id"], "reaction": [{"type": "emoji", "emoji": "👀"}]}, 30)
            except Failed:
                pass
    return True


def listen(token, chat, skip, data, url, topics):
    """What is written to the bot, one update after another. The place is saved after each was dealt with, so a stop in between
    repeats that one and loses none; at the very first start what already waits is passed over. No error ends the reading."""
    path, bot = os.path.join(data, "offset"), token.split(":")[0]  # another bot numbers its updates its own way
    offset, at = None, 0.0

    def passed(n):
        nonlocal offset, at
        offset, at = n + 1, time.time()
        try:
            with open(path + ".tmp", "w") as f:
                json.dump({"bot": bot, "next": offset, "at": at}, f)
            os.replace(path + ".tmp", path)
        except OSError as e:  # the place in memory is right
            say(f"can't save how far what you write is read, so a restart may send some of it again ({type(e).__name__})")

    try:
        with open(path) as f:
            saved = json.load(f)
        if saved["bot"] == bot:
            offset, at = int(saved["next"]), float(saved["at"])
    except FileNotFoundError:
        pass
    except Exception:
        say("The saved place in what you write is damaged, so what waited is passed over: send it again if the lead didn't get it.")
    refused = told = 0
    while True:
        try:
            if offset is None:
                last = updates(token, -1, 0)  # only the newest; asking so drops the ones before it
                passed(last[-1]["update_id"] if last else -1)
            for u in updates(token, offset if time.time() - at < NEW_IDS else 0, 50):
                n = u.get("update_id") if isinstance(u, dict) else None
                if not isinstance(n, int):  # not Telegram's: handled, it could come back and be sent again and again
                    say("Telegram gave something without a number, so it was not read.")
                    continue
                try:
                    if "message" in u and not take(token, chat, skip, url, topics, u["message"], lambda: passed(n)):
                        refused += 1
                except Exception as e:  # one odd update must not stop the rest, or come back for ever
                    say(f"Something written to the bot couldn't be handled, so it was not sent ({type(e).__name__}).")
                passed(n)
            if refused != told:
                say(f"Messages from others, refused: {refused}")
                told = refused
            wait(1)
        except Exception as e:
            say(f"Reading what you write failed ({type(e).__name__}); trying again.")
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
    if topics:  # without topics there is nowhere to write from
        threading.Thread(target=listen, args=(token, chat, skip, data, url, topics), daemon=True).start()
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
