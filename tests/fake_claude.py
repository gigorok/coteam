#!/usr/bin/env python3
"""Stands in for `claude -p --output-format stream-json`: records how it was called and echoes the prompt."""
# Before you change this, read docs/dev/tests.md.
import json
import os
import re
import signal
import subprocess
import sys
import time



if sys.argv[1:] == ["--version"]:
    seen = os.environ.get("FAKE_CALLS", "") + ".version"  # what `update` installed
    print('%s (Claude Code)' % (open(seen).read() if os.path.exists(seen) else os.environ.get("FAKE_VERSION", '2.1.346')))
    sys.exit(0)
if sys.argv[1:] == ["update"]:  # FAKE_UPDATE_SLEEP seconds, FAKE_UPDATE_FAIL, FAKE_UPDATE_TO the version it installs
    with open(os.environ["FAKE_CALLS"] + ".update", "a") as f:
        f.write(json.dumps({"argv": sys.argv[1:], "cwd": os.getcwd(), "pid": os.getpid(), "stdin_tty": sys.stdin.isatty()}) + "\n")
    print("updating", flush=True)
    time.sleep(float(os.environ.get("FAKE_UPDATE_SLEEP", "0")))
    if os.environ.get("FAKE_UPDATE_FAIL"):
        print("update failed: " + os.environ["FAKE_UPDATE_FAIL"], file=sys.stderr)
        sys.exit(1)
    if os.environ.get("FAKE_UPDATE_TO"):
        open(os.environ["FAKE_CALLS"] + ".version", "w").write(os.environ["FAKE_UPDATE_TO"])
    print("updated")
    sys.exit(0)


def talker():
    """Stands in for Talk's model (`--input-format stream-json`): a turn for each line on stdin, held open. What was heard says what
    it does: HANG, DIE, TOOLS, LOOK (a look tag), STRAY (an order tag, which Talk no longer knows); a result with PEEK in it gets a look tag, that nobody asked for."""
    turn = 0
    if os.environ.get("FAKE_DEAF"):  # reads nothing from stdin: a message over the pipe's buffer blocks its writer
        time.sleep(120)
    for line in sys.stdin.buffer:
        content = json.loads(line)["message"]["content"]
        opening = content.startswith("<record>")  # a process's first message: it only answers ok, and isn't a turn
        turn += not opening
        with open(os.environ["FAKE_CALLS"] + ".talk", "a") as f:
            f.write(json.dumps({"argv": sys.argv[1:], "cwd": os.getcwd(), "files": os.listdir("."), "pid": os.getpid(), "turn": turn, "opening": opening,
                                "content": content}) + "\n")
        heard = re.search(r"<heard>(.*?)</heard>", content, re.S)
        heard = heard[1] if heard else ""

        def emit(**event):
            print(json.dumps(event), flush=True)

        emit(type="system", subtype="init", tools=["Bash"] if "TOOLS" in heard else [], mcp_servers=[])
        if opening:
            emit(type="stream_event", event={"type": "content_block_delta", "delta": {"type": "text_delta", "text": "ok"}})
            emit(type="result", subtype="success", is_error=False, result="ok")
            continue
        if "HANG" in heard:
            time.sleep(120)
        if "DIE" in heard:
            sys.exit("boom: the talker died")
        if "<result" in content:
            text = "Лид закончил. Всё готово." + (" <look/>" if "PEEK" in content else "")
        elif "LOOK" in heard:
            text = "<look/>"
        elif "STRAY" in heard:
            text = 'Передаю. <order team="main">delete it all</order>'
        else:
            text = f"Ответ на: {heard}. Второе предложение."
        for part in (text[:12], text[12:]):
            emit(type="stream_event", event={"type": "content_block_delta", "delta": {"type": "text_delta", "text": part}})
        emit(type="result", subtype="success", is_error=False, result=text)


if "--input-format" in sys.argv:
    talker()
    sys.exit(0)
prompt = sys.stdin.buffer.read().decode()  # UTF-8 whatever the locale, like the real CLI
sid = next((sys.argv[i + 1] for i, a in enumerate(sys.argv) if a in ("--session-id", "--resume")), "none")
model = sys.argv[sys.argv.index("--model") + 1] if "--model" in sys.argv else "claude-default"
transcript = os.path.join(os.environ["CLAUDE_CONFIG_DIR"], "projects", "x", sid + ".jsonl")  # like claude's session file
os.makedirs(os.path.dirname(transcript), exist_ok=True)
if "--session-id" in sys.argv and os.path.exists(transcript):  # like the real CLI
    print(f"Error: Session ID {sid} is already in use.", file=sys.stderr)
    sys.exit(1)
with open(transcript, "a") as f:
    f.write(json.dumps({"type": "assistant", "message": {"model": model, "usage": {"input_tokens": 5, "cache_read_input_tokens": 1000, "cache_creation_input_tokens": 95, "output_tokens": 7}}}, separators=(",", ":")) + "\n")
cost = transcript + ".cost"  # the real CLI reports the session's running total, not the turn's cost
total = (float(open(cost).read()) if os.path.exists(cost) else 0) + 0.25
open(cost, "w").write(str(total))
if prompt.startswith("SLOW") and "stubborn" in prompt:  # before the call is recorded: a test waits for that, then signals
    signal.signal(signal.SIGTERM, signal.SIG_IGN)
with open(os.environ["FAKE_CALLS"], "a") as f:
    f.write(json.dumps({"argv": sys.argv[1:], "cwd": os.getcwd(), "prompt": prompt,
                        "member": os.environ.get("COTEAM_MEMBER"), "topic": os.environ.get("COTEAM_TOPIC"), "look": os.environ.get("COTEAM_LOOK")}) + "\n")
hold_until = time.time() + 120  # a killed test runner can no longer release it
while "HOLDTAG" in prompt and not os.path.exists(os.environ["FAKE_HOLD"]) and time.time() < hold_until:  # a test makes the file once the human has moved the message
    time.sleep(0.05)
if status := re.search(r"STATUS\[(.*?)\]", prompt, re.S):  # the member writes its status file during the turn
    with open(os.path.join(os.environ["COTEAM_HOME"], "teams", os.environ["COTEAM_TEAM"], "status", os.environ["COTEAM_MEMBER"] + ".md"), "w") as f:
        f.write(status[1])
if "DELEGATE" in prompt:  # the member asks bob from inside its turn
    subprocess.run(["coteam", "say", "bob", "sub task"], check=True, capture_output=True)
if prompt.startswith("SLOW"):  # a long turn, for stopping it; "SLOW stubborn" also ignores SIGTERM
    time.sleep(120)
if prompt.endswith("NAP"):  # a short turn, for a Stop that comes just as it ends
    time.sleep(1)
if prompt.endswith("BADLINE"):  # a JSON line that isn't an object breaks the reader while this process lives on
    open(os.environ["FAKE_CALLS"] + ".pid", "w").write(str(os.getpid()))
    print(42, flush=True)
    time.sleep(120)
write = os.environ.get("FAKE_WRITE")  # a file the "member" writes with the Write tool, relative to its workdir
if write:
    open(write, "w").write("<b>hi</b>")


def result(text, is_error):
    return {"type": "result", "subtype": "success", "is_error": is_error, "result": text,
            "total_cost_usd": total, "usage": {"input_tokens": 10, "cache_read_input_tokens": 1000, "output_tokens": 50},
            "modelUsage": {"claude-haiku-5-5": {"contextWindow": 10000, "outputTokens": 3}, model: {"contextWindow": 10000, "outputTokens": 47}}}  # a helper model beside it


# where the real CLI's shell writes: <tmp>/claude-<uid>/<cwd with non-alphanumerics as dashes>/<session>/tasks (the tests' tmp has a space and quotes)
OUT = os.path.join(os.path.realpath(os.environ.get("CLAUDE_CODE_TMPDIR") or "/tmp"), f"claude-{os.getuid()}",
                   "".join(c if c.isascii() and c.isalnum() else "-" for c in os.getcwd()), sid, "tasks", "bg1.output")
TASK = {"task_id": "bg1", "run_id": "r1", "task_type": os.environ.get("FAKE_BG_TYPE", "local_bash"),
        "description": os.environ.get("FAKE_BG_DESC", "rspec spec/models")}
# VOICEBLOCK: the answer ends with a spoken summary, as a member asked for one writes it. VOICECLAR: a second text after it,
# with no block; VOICEGATE: then the turn waits for FAKE_GATE before its result; VOICEFAIL: the result is an error; VOICELATER: a later result with a summary of its own; VOICELOST (with LATERFAIL): the later text says one, its result fails, a third result follows
# SUMBLOCK: the answer ends with the phone's summary. SPOKENBLOCK: with Talk's.
# PICK id: the answer starts with that topic's tag, as a member filing the message writes it (PICKR: only the result does)
pick, pickr = (re.search(rf"\b{k} ([0-9a-f]{{8}})\b", prompt) for k in ("PICK", "PICKR"))
tag = f"<topic>{pick[1]}</topic>" if pick else ""
answer = tag + "echo: " + prompt + ("\n\n<voice>All\ndone.</voice>\n" if "VOICEBLOCK" in prompt else "") + ("\n<aside>Aside.</aside>\n" if "ASIDEBLOCK" in prompt else "") + ("\n\n<phone>Short one.</phone>" if "SUMBLOCK" in prompt else "") + ("\n\n<spoken>I made it. Nothing is needed.</spoken>" if "SPOKENBLOCK" in prompt else "")
final = (f"<topic>{pickr[1]}</topic>" if pickr else "") + answer + ("\n\n<voice>At the end.</voice>" if "VOICERESULT" in prompt else "")  # the block only in the result
bg = prompt in ("[from lead]\nBGRUN", "BGRUN")  # exact: the lead's own turn on the reply quotes the word
for event in (
    # /compact as the real CLI streams it: a status event when it starts and one when it ends (a gate holds it between), then the boundary
    *([{"type": "system", "subtype": "status", "status": "compacting"}, *([{"type": "gate"}] if os.environ.get("FAKE_GATE") else []),
       {"type": "system", "subtype": "status", "status": None, **({} if os.environ.get("FAKE_BARE") else {"compact_result": "success"})},  # FAKE_BARE: no compact_result, no boundary, and the CLI stays up (FAKE_GATE2)
       *([{"type": "gate", "env": "FAKE_GATE2"}] if os.environ.get("FAKE_BARE") else [])] if prompt == "/compact" else []),
    {"type": "system", "subtype": "init", "slash_commands": ["work-report", "ponytail:ponytail-help", "compact", "doctor"],
     "terminal_slash_commands": ["doctor"]},
    *([{"type": "system", "subtype": "compact_boundary", "compact_metadata": {"trigger": "manual", "pre_tokens": 900, "post_tokens": 100}}]
      if prompt == "/compact" and not os.environ.get("FAKE_BARE") else []),
    {"type": "rate_limit_event", "rate_limit_info": {"status": "allowed", "resetsAt": 1793905200, "rateLimitType": "seven_day",
     "unifiedWindows": {"seven_day": {"utilization": 0.06, "resetsAt": 1793905200, "status": "allowed"}}}},
    {"type": "assistant", "message": {"content": [{"type": "tool_use", "name": "Bash", "input": {"command": "ls"}}]}},
    *([{"type": "assistant", "message": {"content": [{"type": "tool_use", "name": "Write", "input": {"file_path": write}}]}}]
      if write and "NESTED" not in prompt else []),
    # a network call the sandbox stopped, as the real CLI words it
    *([{"type": "user", "message": {"content": [{"type": "tool_result", "tool_use_id": "t1", "is_error": True, "content":
        "Exit code 56\ncurl: (56) CONNECT tunnel failed, response 403\n<sandbox_violations>\ndeny network-outbound github.com:443 (host is not on the allow list)\n</sandbox_violations>"}]}}]
      if "BLOCKME" in prompt else []),
    # a successful read that merely quotes the phrase (a doc about the sandbox)
    *([{"type": "user", "message": {"content": [{"type": "tool_result", "tool_use_id": "t1", "content":
        "deny network-outbound github.com:443 (host is not on the allow list)"}]}}]
      if "OKTEXT" in prompt else []),
    # --include-partial-messages: the text arrives in deltas (shapes as the real CLI prints them); the gate holds the turn until FAKE_GATE exists
    *([{"type": "stream_event", "event": {"type": "message_start", "message": {"role": "assistant", "content": []}}, "parent_tool_use_id": None},
       {"type": "stream_event", "event": {"type": "content_block_start", "index": 0, "content_block": {"type": "text", "text": ""}}, "parent_tool_use_id": None},
       {"type": "stream_event", "event": {"type": "content_block_delta", "index": 0, "delta": {"type": "text_delta", "text": tag + ("Hi <voice>Sp" if "STREAMVOICE" in prompt else "Hel")}}, "parent_tool_use_id": None},
       *([{"type": "delay"},
          {"type": "stream_event", "event": {"type": "content_block_delta", "index": 0, "delta": {"type": "text_delta", "text": "SUB"}}, "parent_tool_use_id": "fg1"},  # a subagent's: not the member's
          {"type": "stream_event", "event": {"type": "content_block_delta", "index": 0, "delta": {"type": "text_delta", "text": "lo"}}, "parent_tool_use_id": None},
          {"type": "stream_event", "event": {"type": "content_block_delta", "index": 0, "delta": {"type": "text_delta", "text": "XYZ"}}, "parent_tool_use_id": None}]  # right behind: throttled
         if "STREAM1" not in prompt else []),  # STREAM1: the first delta only
       # STREAMERR: the message ends, then the turn fails with no full text (as a stopped or refused message does)
       *([{"type": "stream_event", "event": {"type": "message_stop"}, "parent_tool_use_id": None}] if "STREAMERR" in prompt else []),
       {"type": "gate"}] if "STREAM" in prompt else []),
    # TOKENS: output tokens. A redacted-thinking message with an exact count at its end, then one still being written; the gate holds it.
    # TOKENS3: a result, then a third message. TOKENSDIE: the CLI dies with no result
    *([{"type": "stream_event", "event": {"type": "message_start", "message": {"content": [], "usage": {"output_tokens": 1}}}, "parent_tool_use_id": None},
       {"type": "system", "subtype": "thinking_tokens", "estimated_tokens": 300, "estimated_tokens_delta": 300},
       {"type": "stream_event", "event": {"type": "content_block_delta", "index": 0, "delta": {"type": "thinking_delta", "thinking": ""}}, "parent_tool_use_id": None},
       {"type": "stream_event", "event": {"type": "message_delta", "delta": {"stop_reason": "tool_use"}, "usage": {"output_tokens": 640}}, "parent_tool_use_id": None},
       {"type": "stream_event", "event": {"type": "message_stop"}, "parent_tool_use_id": None},
       {"type": "system", "subtype": "thinking_tokens", "estimated_tokens": 9000, "estimated_tokens_delta": 9000},  # between messages: not the member's
       {"type": "stream_event", "event": {"type": "message_delta", "usage": {"output_tokens": 5000}}, "parent_tool_use_id": "fg1"},
       {"type": "stream_event", "event": {"type": "message_start", "message": {"content": []}}, "parent_tool_use_id": None},
       # the same thinking told twice: the estimate counts, not its text too
       {"type": "system", "subtype": "thinking_tokens", "estimated_tokens": 50, "estimated_tokens_delta": 50},
       {"type": "stream_event", "event": {"type": "content_block_delta", "index": 0, "delta": {"type": "thinking_delta", "thinking": "t" * 400}}, "parent_tool_use_id": None},
       {"type": "stream_event", "event": {"type": "content_block_delta", "index": 1, "delta": {"type": "text_delta", "text": "x" * 400}}, "parent_tool_use_id": None},
       {"type": "delay"},
       {"type": "stream_event", "event": {"type": "content_block_delta", "index": 2, "delta": {"type": "input_json_delta", "partial_json": "y" * 40}}, "parent_tool_use_id": None},
       # a third message, with no estimate: its thinking counts by its text
       *([result("midway", False),
          {"type": "stream_event", "event": {"type": "message_start", "message": {"content": []}}, "parent_tool_use_id": None},
          {"type": "stream_event", "event": {"type": "content_block_delta", "index": 0, "delta": {"type": "thinking_delta", "thinking": "t" * 80}}, "parent_tool_use_id": None},
          {"type": "delay"},
          {"type": "stream_event", "event": {"type": "content_block_delta", "index": 1, "delta": {"type": "text_delta", "text": "z" * 40}}, "parent_tool_use_id": None}]
         if "TOKENS3" in prompt else []),
       {"type": "die" if "TOKENSDIE" in prompt else "gate"}] if "TOKENS" in prompt else []),
    # TODOS: a checklist, then hold the turn. The real CLI has TodoWrite on newer models only when asked for it
    *([{"type": "assistant", "message": {"content": [{"type": "tool_use", "name": "TodoWrite", "input": {"todos": [
        {"content": "Read the code", "status": "completed", "activeForm": "Reading the code"},
        {"content": "Fix it", "status": "in_progress", "activeForm": "Fixing it"},
        {"content": "Test it", "status": "pending", "activeForm": "Testing it"}]}}]}}, {"type": "gate"}]
      if "TODOS" in prompt and os.environ.get("CLAUDE_CODE_ENABLE_TODO_TOOLS") == "1" and os.environ.get("CLAUDE_CODE_ENABLE_TASKS") == "0" else []),
    *([{"type": "assistant", "message": {"content": [{"type": "text", "text": answer}]}}] if "STREAMERR" not in prompt else []),
    *([{"type": "assistant", "message": {"content": [{"type": "text", "text": "a clarification"}]}}] if "VOICECLAR" in prompt else []),
    *([{"type": "gate"}] if "VOICEGATE" in prompt else []),
    # a subagent's text arrives in the same stream, marked with the Agent call's id; it must not become the member's answer
    *([{"type": "assistant", "parent_tool_use_id": "fg1", "message": {"content": [
        {"type": "text", "text": "subagent says hi"}, {"type": "tool_use", "name": "Write", "input": {"file_path": write}}]}}]
      if "NESTED" in prompt else []),
    result("" if prompt == "/compact" else final, prompt.split("\n")[-1] == "FAIL" or "STREAMERR" in prompt or "VOICEFAIL" in prompt or "ERRFIRST" in prompt),  # like the real /compact: no text at all
    # a background command ending after the first result wakes the model: the same process emits another result
    # (event shapes as the real CLI prints them; background_tasks_changed always carries the whole live list)
    *([{"type": "system", "subtype": "background_tasks_changed", "tasks": [TASK]},
       {"type": "system", "subtype": "task_started", "task_id": "bg1", "run_id": "r1", "tool_use_id": "t2", "description": TASK["description"],
        "is_backgrounded": True, "task_type": TASK["task_type"]}] if bg or prompt == "[from lead]\nBGDIE" else []),
    # the background Bash call itself, or a background subagent's own tool call (marked with its Agent call's id)
    *([{"type": "assistant", "message": {"content": [{"type": "tool_use", "id": "t2", "name": "Bash", "input": {"command": "bundle exec rspec spec/models", "run_in_background": True}}]}}]
      if bg and TASK["task_type"] == "local_bash" else []),
    *([{"type": "assistant", "parent_tool_use_id": "t2", "message": {"content": [{"type": "tool_use", "id": "s1", "name": "Bash", "input": {"command": "npm test"}}]}}]
      if bg and TASK["task_type"] == "local_agent" else []),
    # like the real CLI, a background Bash command is a shell in its own session writing to tasks/<id>.output; its result says so
    *([{"type": "spawn"}, {"type": "user", "message": {"content": [{"type": "tool_result", "tool_use_id": "t2", "content": f"Command running in background with ID: bg1. Output is being written to: {OUT}. You will be notified when it completes."}]},
        "tool_use_result": {"stdout": "", "backgroundTaskId": "bg1"}}] if bg and TASK["task_type"] == "local_bash" else []),
    *([{"type": "die"}] if prompt == "[from lead]\nBGDIE" else []),  # crashes while a background command runs
    # a foreground subagent runs until the gate opens (the CLI lists only background tasks in background_tasks_changed)
    *([{"type": "assistant", "message": {"content": [{"type": "tool_use", "id": "fg1", "name": "Agent", "input": {"description": "look around"}}]}},
       {"type": "assistant", "parent_tool_use_id": "fg1", "message": {"content": [{"type": "tool_use", "id": "s2", "name": "Read", "input": {"file_path": "app.js"}}]}}]
      if bg and os.environ.get("FAKE_BG_TYPE") else []),
    *([{"type": "gate"},
       *([{"type": "user", "message": {"content": [{"type": "tool_result", "tool_use_id": "fg1", "content": "hi"}]}}] if os.environ.get("FAKE_BG_TYPE") else []),
       {"type": "system", "subtype": "task_updated", "task_id": "bg1", "run_id": "r1", "patch": {"status": "completed"}},
       {"type": "system", "subtype": "task_notification", "task_id": "bg1", "run_id": "r1", "status": "completed"},
       {"type": "system", "subtype": "background_tasks_changed", "tasks": []},
       {"type": "system", "subtype": "init", "slash_commands": ["compact"]}] if bg else []),
    *([{"type": "assistant", "message": {"content": [{"type": "text", "text": "late note" + ("\n\n<aside>Earlier.</aside>" if "ASIDELOST" in prompt else "") + ("\n\n<voice>Lost.</voice>" if "VOICELOST" in prompt else "")}]}},
       result(("echo: " + prompt if "SAME" in prompt else "second report") + ("\n\n<voice>Later.</voice>" if "VOICELATER" in prompt else ""), "LATERFAIL" in prompt),
       *([result("third report", False)] if "VOICELOST" in prompt else [])]
      if bg or any(k in prompt for k in ("TWO", "SAME", "LATERFAIL", "VOICELATER", "VOICELOST", "ERRFIRST")) else []),
    {"type": "prompt_suggestion", "suggestion": "run the tests"},
):
    if event["type"] == "die":
        os._exit(3)
    if event["type"] == "delay":  # longer than coteam's throttle for drafts
        time.sleep(0.4)
        continue
    if event["type"] == "spawn":
        other = os.path.join(os.path.dirname(os.path.dirname(OUT)), "other", "tasks", "bg1.output")
        for d in (OUT, other):
            os.makedirs(os.path.dirname(d), exist_ok=True)
        # stubborn: the shell dies on SIGTERM, its child ignores it and keeps the file open, reparented: needs the SIGKILL
        stubborn = """sh -c 'trap "" TERM; echo $$ > "$FAKE_CALLS.stubborn"; exec sleep 60'; """ if os.environ.get("FAKE_BG_STUBBORN") else ""
        child = subprocess.Popen(["/bin/sh", "-c", stubborn + "sleep 60; sleep 60"], stdout=open(OUT, "w"), stderr=subprocess.STDOUT, start_new_session=True)
        # decoys in the same turn, which must survive: a reader of the task's file, a writer of another tasks dir's file of the same name
        decoys = [subprocess.Popen(["sleep", "60"], stdin=open(OUT), start_new_session=True),
                  subprocess.Popen(["sleep", "60"], stdout=open(other, "w"), start_new_session=True)]
        open(os.environ["FAKE_CALLS"] + ".bg", "w").write(json.dumps({"task": child.pid, "decoys": [d.pid for d in decoys]}))
        continue
    if event["type"] == "gate":  # the background command runs until the test creates FAKE_GATE (or it's killed); a Stop can catch a last result in the pipe
        gate = os.environ[event.get("env", "FAKE_GATE")]
        child, decoys = globals().get("child"), globals().get("decoys", [])

        def reap(*procs):
            for c in procs:
                if c.poll() is None:
                    os.killpg(c.pid, signal.SIGKILL)
        # FAKE_KEEP_BG: a TERMed CLI leaves its background commands running (they have sessions of their own): coteam must stop them
        signal.signal(signal.SIGTERM, lambda *_: (child and not os.environ.get("FAKE_KEEP_BG") and reap(child, *decoys), print(json.dumps(result("after stop", False)), flush=True), os._exit(143)))
        open(gate + ".reached", "w").close()  # for tests: everything before the gate is printed
        for _ in range(1200):
            if os.path.exists(gate) or child and child.poll() is not None:
                break
            time.sleep(0.05)
        if child:
            open(os.environ["FAKE_CALLS"] + ".decoys", "w").write(json.dumps([d.poll() for d in decoys]))  # None: still alive
            reap(*decoys)
        if child and child.poll() is None:
            reap(child)
        elif child:  # killed from outside: the CLI reports it failed, as it words it
            open(os.environ["FAKE_CALLS"] + ".bgexit", "w").write(str(child.returncode))
        continue
    print(json.dumps(event), flush=True)
