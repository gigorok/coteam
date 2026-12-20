#!/usr/bin/env python3
"""Stands in for `agy -p "" --input-format stream-json --output-format stream-json [--conversation <id>]`: records how it was
called, reads the prompt from the one stdin line and answers in the shape of the two real runs (tests/fixtures/agy-*.jsonl).

Words in the prompt: ERRSTEP (an error_message step first, which agy gets over itself), TOOLS (write_file and run_command steps),
TWOTEXTS (a message on the way), STREAM (the answer's first three characters, then a wait for FAKE_GATE), BLOCKED (with TOOLS: a command output naming a refused host), NOTEXT (a model call with tools only, no text), FAIL (the result says ERROR), EXIT3 (no result,
exit 3, a line on stderr), HANG (waits for FAKE_GATE before the result),
QUOTA (the result says the quota is exhausted), QUOTAONCE (the same, the first time only: the stale error of issue 1048).
`agy usage --json` answers with FAKE_AGY_LEFT (default 0.98) left, or fails with FAKE_AGY_USAGE_FAILS, waits FAKE_AGY_USAGE_SLEEP seconds first, prints FAKE_AGY_USAGE_RAW as it is.
"""
# Before you change this, read docs/dev/tests.md.
import json
import os
import sys
import time
from pathlib import Path

if sys.argv[1:] == ["--version"]:
    seen = os.environ.get("FAKE_CALLS", "") + ".version"  # what `update` installed
    print('%s' % (open(seen).read() if os.path.exists(seen) else os.environ.get("FAKE_VERSION", '1.6.1')))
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
if sys.argv[1:3] == ["usage", "--json"]:  # the quota, as the real one printed it (tests/fixtures/agy-usage.json); FAKE_AGY_LEFT is the fraction left
    with open(os.environ["FAKE_CALLS"] + ".usage", "a") as f:
        f.write(json.dumps({"argv": sys.argv[1:], "cwd": os.getcwd()}) + "\n")
    time.sleep(float(os.environ.get("FAKE_AGY_USAGE_SLEEP", "0")))
    if os.environ.get("FAKE_AGY_USAGE_FAILS"):
        sys.exit(1)
    if os.environ.get("FAKE_AGY_USAGE_RAW"):  # a shape of the test's own
        print(os.environ["FAKE_AGY_USAGE_RAW"])
        sys.exit(0)
    bucket = {"id": "gemini-weekly", "name": "Weekly Limit Remaining", "description": "", "window": "weekly",
              "remaining_fraction": float(os.environ.get("FAKE_AGY_LEFT", "0.98")), "reset_time": "2026-12-26T12:42:00Z"}
    print(json.dumps({"conversation_id": "", "status": "SUCCESS", "response": "", "duration_seconds": 0, "num_turns": 0, "usage": {
        "input_tokens": 0, "output_tokens": 0, "thinking_tokens": 0, "cache_read_tokens": 0, "total_tokens": 0},
        "command": {"name": "usage", "data": {"description": "", "groups": [{"name": "Gemini Models", "description": "", "buckets": [bucket]}]}}}))
    sys.exit(0)
raw = sys.stdin.buffer.read().decode()  # UTF-8 whatever the locale, like the real CLI
try:
    prompt = json.loads(raw.splitlines()[0])["message"]["content"]
except (IndexError, ValueError, KeyError, TypeError):
    prompt = ""
with open(os.environ["FAKE_CALLS"], "a") as f:
    f.write(json.dumps({"argv": sys.argv[1:], "cwd": os.getcwd(), "stdin": raw, "prompt": prompt, "member": os.environ.get("COTEAM_MEMBER")}) + "\n")
home = Path(os.environ["COTEAM_AGY_HOME"])  # not ~/.gemini
home.mkdir(parents=True, exist_ok=True)
argv = sys.argv
if "--conversation" in argv:
    conv = argv[argv.index("--conversation") + 1]
else:  # a fresh conversation reserves the next free id atomically, so concurrent runs never share one
    n = 1
    while True:
        try:
            open(home / f"fake-conv-{n}", "x").close()
            break
        except FileExistsError:
            n += 1
    conv = f"00000000-0000-4000-8000-{n:012d}"
counter = home / f"fake-total-{conv}"  # the result's usage is the conversation's running total
turns = int(counter.read_text() or 0) + 1 if counter.exists() else 1
counter.write_text(str(turns))
last = prompt.rsplit("\n", 1)[-1]
model = argv[argv.index("--model") + 1] if "--model" in argv else "agy-default"
step = 0


def usage(inp, out, cache=0):
    return {"input_tokens": inp, "output_tokens": out, "thinking_tokens": 0, "cache_read_tokens": cache, "total_tokens": inp + out}


def update(state, kind, **rest):
    global step
    line = {"event": "step_update", "step_update": {"conversation_id": conv, "step_index": step, "state": state, "step_type": kind, **rest}}
    print(json.dumps(line), flush=True)


def message(text):  # deltas on the way, the last DONE line carries only the end, like the real one
    global step
    if "STREAM" in prompt:  # the first half, then the turn waits for FAKE_GATE: the test reads the draft meanwhile
        update("ACTIVE", "agent_response", text_delta=text[:3])
        for _ in range(1200):
            if os.path.exists(os.environ["FAKE_GATE"]):
                break
            time.sleep(0.05)
        text = text[3:]
    update("ACTIVE", "agent_response", text_delta=text)
    update("DONE", "agent_response", text_delta="\n", duration_seconds=0.5, usage=usage(100, 10))
    step += 1


def tool(name, params, output=None):
    global step
    info = {"name": name, "parameters": params}
    update("ACTIVE", "tool", tool_name=name, tool_info=info)
    update("DONE", "tool", tool_name=name, duration_seconds=0.1, tool_info={**info, **({"output": output} if output else {})})
    step += 1


init = {"model": model, "cwd": os.getcwd(), "tools": ["write_to_file", "run_command"], "permission_mode": "always-proceed"}
print(json.dumps({"event": "init", "conversation_id": conv, "init": init}), flush=True)
update("DONE", "user_input")
step += 1
if "EXIT3" in prompt:
    print("Error: weekly quota exhausted", file=sys.stderr)
    sys.exit(3)
if "ERRSTEP" in prompt:
    update("DONE", "error_message", duration_seconds=0)
    step += 1
if "TWOTEXTS" in prompt:
    message("working on it")
if "TOOLS" in prompt:
    update("DONE", "agent_response", duration_seconds=0.5, usage=usage(100, 10))  # a model call that only calls tools: no text
    step += 1
    # never the cwd: a test may run the fake from the checkout. The team folder agy was given, else the test's scratch folder
    out = Path(argv[argv.index("--add-dir") + 1] if "--add-dir" in argv else Path(os.environ["FAKE_CALLS"]).parent, "agy-note.md")
    out.write_text("note\n")
    tool("write_file", {"Path": str(out)})
    tool("run_command", {"CommandLine": "ls"}, "Command exited with code 0.\n\nNo output from the command.")
    if "BLOCKED" in prompt:  # a refused host in a command's output, as Codex words it
        tool("run_command", {"CommandLine": "curl evil.example"}, 'Network access to "evil.example" was blocked')
once = home / "fake-quota-once"
quota = "QUOTA" in prompt and "QUOTAONCE" not in prompt or "QUOTAONCE" in prompt and not once.exists()
if "NOTEXT" not in prompt and not quota:  # a quota error comes in place of the answer
    message("agy: " + last)
if "HANG" in prompt:  # hold the turn until the test writes FAKE_GATE
    for _ in range(1200):
        if os.path.exists(os.environ["FAKE_GATE"]):
            break
        time.sleep(0.05)
total = usage(2000 * turns, 30 * turns, 1500 * turns)
total["thinking_tokens"] = 0
if "QUOTAONCE" in prompt:
    once.write_text("")
status = "ERROR" if "FAIL" in prompt or quota else "SUCCESS"
result = {"conversation_id": conv, "status": status, "response": "" if status == "ERROR" else "agy: " + last + "\n",
          "duration_seconds": 1.0 * turns, "num_turns": turns, "usage": total}
if status == "ERROR":
    result["error"] = {"message": "RESOURCE_EXHAUSTED: weekly quota exhausted" if quota else "model unavailable"}
print(json.dumps({"event": "result", "result": result}), flush=True)
