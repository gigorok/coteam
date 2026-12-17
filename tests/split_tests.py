#!/usr/bin/env python3
"""Splits tests/test_coteam.py into tests/base.py and a test_<area>.py each: python3 tests/split_tests.py [--dry]

A pure move: every test and helper keeps its text, and it stops if one is lost. It reads tests/test_coteam.py as it is now,
so it can be run again when that has grown.

A branch still open when the split is on main (S: the split's commit, "Tests: split test_coteam.py by area"):
  git merge S^                                # main just before the split, with this script; conflicts as always
  git merge -s ours --no-commit S             # its change to the files is made anew by the next line, from this branch's tests
  python3 tests/split_tests.py
  git add -A tests AGENTS.md docs/dev && git commit --no-edit
  git merge main                              # what came after it
shortcut: for the branches open at the split only; delete this file when they are merged.
"""
import ast
import re
import sys
from collections import Counter, defaultdict
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
TESTS, SRC = ROOT / "tests", ROOT / "tests" / "test_coteam.py"
BIG = "CoteamTest"  # the class that is split; it stays in base.py with setUp and the shared helpers
# file: (its class, its file in docs/dev, what it holds)
AREAS = {
    "page": ("PageTest", "page", "The page: routes, the rail, dashboard, settings and the rest outside a chat"),
    "chat": ("ChatTest", "chat", "The page: a chat, its log, composer, report cards, search"),
    "live": ("LiveTest", "live", "The Live page"),
    "turns": ("TurnsTest", "turns", "Turns, queues, Stop, shutdown, background tasks, drafts"),
    "topics": ("TopicsTest", "topics", "Topics, filing and moves"),
    "clis": ("ClisTest", "clis", "claude and codex: command lines, events, models, limits, MCP servers"),
    "teams": ("TeamsTest", "teams", "Teams, members, templates and their settings"),
    "sandbox": ("SandboxTest", "sandbox", "The sandbox, and files members can write"),
    "schedules": ("SchedulesTest", "schedules", "Automations"),
    "settings": ("SettingsTest", "settings", "App settings, the Terminal button, Keep awake"),
    "spend": ("SpendTest", "spend", "Spend, the cap, plan limits"),
    "views": ("ViewsTest", "page", "What the server gives the page: overview, dashboard, members, files, logs"),
    "plugins": ("PluginsTest", "plugins", "Plugins: manifests, settings, themes, calls, programs, the feed"),
    "voice": ("VoiceTest", "plugins", "Spoken summaries and voice input"),
    "telegram": ("TelegramTest", "plugins", "The Telegram plugin's program and its notes"),
    "talk": ("TalkTest", "talk", "Talk: its program, its page part, the assistant's look-only turns"),
}
# Which tests go where: the first pattern found in the name (without test_) decides. None found: the file of the test above it.
RULES = (
    ("telegram", r"telegram|^an_always_|^always_leaves_"),
    ("talk", r"talk|only_looks$|^say_with_"),
    ("schedules", r"schedule|automation"),
    ("topics", r"(^|_)topics?(_|$)|^(a_|human_)?moves?_|many_moves|damaged_moves|moved_messages|latest_answers|^a_pick_after"),
    ("voice", r"^voice|silero|spoken|whisper|^old_tool_settings|^the_programs_answer_odd"),
    ("live", r"^(page_)?live_"),
    ("plugins", r"plugin|^(a_|one_|the_shipped_)themes?_|links_the_theme|colours_choice|^a_(save_that|detached|call|secret|note)_|one_bad_manifest"
                r"|^hold_back|^feed_waits|^an_answer_event|^needs_line|^run_needs"),
    ("chat", r"^page_(chat|composer|log|report|markdown|choices|search|image|attached|needs_you$|plan$|pins|at_mentions|jump|folds_only|tool|turn|draft"
                  r"|answers|status_|stale|lead_working|working|a_working|compaction|permanent|send|ctx|inspector|details|member_status|time_label|header_spend"
                  r"|raises|sent_event|leave)"),
    ("page", r"^page_|^favicon"),
    ("settings", r"^terminal_|^keep_awake|^app_config"),
    ("spend", r"^usage_|spend_cap|limits"),
    ("views", r"^overview_|last_worked|^dashboard_|^log_|^search_log|^version_|^member_files|^members_(serve|view|list)|^ui(_|$)|^links$|^files_rec"
              r"|^idle_connection|^server_takes|^local_host|^successful_output|^blocked_domain|^a_message_to_itself"),
    ("turns", r"^(stop|shutdown|resume|halt|queue_|a_draft|a_crash|a_queue|first_|process_)|background"),
    ("sandbox", r"sandbox|planted|damaged|^bad_(pins|values|id)|cant_be_read|written_by_a_member|out_of_members_reach|replace_safe|replaced_whole"),
    ("teams", r"group|template|^hire_no"),
    ("clis", r"cli(_|$)|model|codex|mcp|effort|claude_events|toml|argv|context_use|plan_events|subagent|shared_task_list|notebook_step"),
    ("teams", r"team|icon|hue$|hire|fire|display_names|named_you|^permanent|shipped_record|^pins$|renamed_script|^mutable_globals"),
    ("turns", r"drain|draft|delta|turn|task|reply|replies|ps_|crash|send|result|compact|kill|wait|git_settings"),
)
DOCS = (
    ("AGENTS.md", "gets a test in `tests/test_coteam.py`,", "gets a test in its area's `tests/test_<area>.py`,"),
    ("docs/dev/tests.md", "(set at the top of `tests/test_coteam.py`)", "(set at the top of `tests/base.py`)"),
    ("docs/dev/tests.md", "- Tests run git with no", """- `test_<area>.py`: the tests by area. `base.py`: what they share (the environment, `CoteamTest` with its scratch home, the
  helpers); a helper only one file needs lives in that file. A file imports only `base`, never another test file (its tests would
  run twice). One file alone: `python3 tests/par.py -k test_talk.` (with the dot:
  other files have tests named `test_talk_…` or `test_page_…` too).
- Tests run git with no"""),
)
# the classes that aren't split: their file (repo for one not named here), what it holds
WHOLE = {"MacAppTest": "mac_app"}
OTHERS = {
    "mac_app": (" and docs/dev/mac-app.md", "The Mac app, by its source: Swift can't run here"),
    "repo": ("", "The repo itself: syntax, the docs, the parallel runner"),
}
HEAD = '"""{what}: python3 tests/par.py -k test_{area}."""\n# Before you change this, read docs/dev/tests.md{docs}.\nfrom base import *\n'
MAIN = '\n\nif __name__ == "__main__":\n    unittest.main()\n'


def area_of(name, last):
    return next((area for area, pattern in RULES if re.search(pattern, name[len("test_"):])), last)


def pieces(lines, nodes, start):
    """(node, its text) for each, the comments and blank lines above it included."""
    for n in nodes:
        yield n, "\n".join(lines[start:n.end_lineno])
        start = n.end_lineno


def names_of(node):
    if isinstance(node, (ast.FunctionDef, ast.ClassDef)):
        return [node.name]
    return [t.id for t in getattr(node, "targets", []) if isinstance(t, ast.Name)]


def bare(node):
    return {n.id for n in ast.walk(node) if isinstance(n, ast.Name)}


def own(node):
    """What it uses of its class: self.x, CoteamTest.x; in the class's own body (a constant) a bare x."""
    return {n.attr for n in ast.walk(node) if isinstance(n, ast.Attribute) and getattr(n.value, "id", "") in ("self", BIG)} | (
        set() if isinstance(node, ast.FunctionDef) else bare(node))


def home(helpers, users, used):
    """{helper: the one file that needs it, or "base"}. users: {name: files whose tests use it}; what a helper uses, its file needs."""
    uses = {h: used(n) & helpers.keys() for h, n in helpers.items()}
    at = {h: set(users[h]) for h in helpers}
    while True:
        new = {h: at[h].union(*(at[o] for o in helpers if h in uses[o] and o != h)) for h in helpers}
        if new == at:
            return {h: next(iter(a)) if len(a) == 1 else "base" for h, a in at.items()}
        at = new


def split(src):
    lines, tree = src.split("\n"), ast.parse(src)
    body = [n for n in tree.body if not isinstance(n, ast.If)]  # not `if __name__ == "__main__"`
    top = list(pieces(lines, body, 0))
    big = next(n for n in body if isinstance(n, ast.ClassDef) and n.name == BIG)
    members = list(pieces(lines, big.body, big.lineno))
    dead = [k for k, n in Counter(x for n, _ in members for x in names_of(n)).items() if n > 1]
    if any(k.startswith("test_") for k in dead):
        sys.exit(f"two tests with one name: {dead}")
    last_of = {x: n for n, _ in members for x in names_of(n)}  # a second definition replaces the first
    members = [(n, t) for n, t in members if not names_of(n) or last_of[names_of(n)[0]] is n]

    files, where, last, users = defaultdict(list), {}, "views", defaultdict(set)
    for n, _ in members:
        if names_of(n) and n.__class__ is ast.FunctionDef and n.name.startswith("test_"):
            last = where[n.name] = area_of(n.name, last)
            for u in own(n):
                users[u].add(last)
    helpers = {names_of(n)[0]: n for n, _ in members if names_of(n) and names_of(n)[0] not in where}
    if "setUp" in helpers:
        users["setUp"] = {*AREAS}
    class_home = home(helpers, users, own)
    for h, n in helpers.items():  # a bare name in the class's own body is found only in that class
        if isinstance(n, ast.Assign):
            for u in bare(n) & helpers.keys():
                if class_home[u] != class_home[h]:
                    class_home[u] = class_home[h] = "base"

    # the same for what is outside the class; plain statements and imports stay in base
    names = {x: n for n, _ in top for x in names_of(n)}
    others = {n.name for n in body if isinstance(n, ast.ClassDef) and n is not big and any(getattr(b, "attr", "") == "TestCase" for b in n.bases)}
    outside = {x: n for x, n in names.items() if x not in others and x != BIG}
    users = defaultdict(set)
    for n, _ in members:
        x = names_of(n)[0] if names_of(n) else None
        for u in bare(n):
            users[u].add(where.get(x) or class_home.get(x, "base"))
    for n, _ in top:
        if n is not big and not names_of(n) or names_of(n) and names_of(n)[0] in others:
            for u in bare(n):
                users[u].add(WHOLE.get(names_of(n)[0], "repo") if names_of(n) else "base")
    top_home = home(outside, users, bare)

    base_top, own_top = [], defaultdict(list)
    for n, text in top:
        x = names_of(n)[0] if names_of(n) else None
        if n is big:
            continue
        (own_top[WHOLE.get(x, "repo")] if x in others else own_top[top_home[x]] if x and top_home[x] != "base" else base_top).append(text)
    for n, text in members:
        x = names_of(n)[0] if names_of(n) else None
        files[where.get(x) or class_home.get(x, "base")].append(text)
    return big, lines, base_top, own_top, files, dead


def tidy(text):
    return re.sub(r"\n{4,}", "\n\n\n", text).strip("\n") + "\n"


def build(src):
    big, lines, base_top, own_top, files, dead = split(src)
    out = {}
    head = "\n".join(lines[big.lineno - 1:big.body[0].lineno - 1])
    base = "\n".join(base_top) + "\n\n\n" + head + "\n" + "\n".join(files["base"])
    out["base.py"] = tidy(base.replace(lines[0], '"""What the tests share: the environment, the fakes\' paths, and CoteamTest, the base class with a scratch home and its helpers."""', 1))
    for area, (cls, docs, what) in AREAS.items():
        text = HEAD.format(what=what, area=area, docs=f" and docs/dev/{docs}.md") + "\n" + "\n".join(own_top[area])
        text = text.rstrip("\n") + f"\n\n\nclass {cls}({BIG}):\n" + "\n".join(files[area]).strip("\n")
        out[f"test_{area}.py"] = tidy(text) + MAIN
    for area, (docs, what) in OTHERS.items():
        text = HEAD.format(what=what, area=area, docs=docs) + "\n" + "\n".join(own_top[area])
        out[f"test_{area}.py"] = tidy(text) + MAIN
    # the one test that loads the test file itself, for what it does to git's environment on import
    out = {f: t.replace('"import subprocess, test_coteam\\n"', '"import subprocess, base\\n"') for f, t in out.items()}
    return out, dead


def texts(src):
    """Every top-level statement, and every one in a class, as text."""
    tree = ast.parse(src)
    return Counter(ast.get_source_segment(src, n) for c in tree.body for n in (c.body if isinstance(c, ast.ClassDef) else [c]))


def check(src, out):
    """Nothing lost, nothing changed but what is named here."""
    new = sum((texts(t) for t in out.values()), Counter())
    lost = [t.replace("test_coteam\\n", "base\\n") for t in texts(src) - new]  # the test that loads this file
    lost = [t for t in lost if t not in new and not t.startswith(('"""End-to-end', "def alive("))]
    if lost:
        sys.exit("lost in the split:\n" + "\n".join(t[:200] for t in lost))


if __name__ == "__main__":
    src = SRC.read_text()
    out, dead = build(src)
    check(src, out)
    for f, text in out.items():
        print(f"{f:20} {text.count(chr(10)):6} lines {len(re.findall(r'^    def test_', text, re.M)):4} tests")
        if "--names" in sys.argv:
            print("   ", " ".join(re.findall(r"^    def (?:test_)?(\w+)", text, re.M)))
        if "--dry" not in sys.argv:
            (TESTS / f).write_text(text)
    print("defined twice, the first dropped (Python never used it):", ", ".join(dead) or "none")
    if "--dry" not in sys.argv:
        SRC.unlink()
        for f, old, new in DOCS:
            text = (ROOT / f).read_text()
            if old not in text:
                print(f"{f} has no {old!r}: change it by hand")
            (ROOT / f).write_text(text.replace(old, new))
