#!/usr/bin/env python3
"""Stands in for `codex exec [resume <id>] - --json`: records how it was called and echoes the prompt.

A prompt containing PING makes it message the lead the way a sandboxed Codex would.
"""
# Before you change this, read docs/dev/tests.md.
import json
import os
import subprocess
import sys
import time
from pathlib import Path

if sys.argv[1:] == ["--version"]:
    seen = os.environ.get("FAKE_CALLS", "") + ".version"  # what `update` installed
    print('codex-cli %s' % (open(seen).read() if os.path.exists(seen) else os.environ.get("FAKE_VERSION", '0.178.0')))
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

prompt = sys.stdin.buffer.read().decode()  # UTF-8 whatever the locale, like the real CLI
with open(os.environ["FAKE_CALLS"], "a") as f:
    f.write(json.dumps({"argv": sys.argv[1:], "cwd": os.getcwd(), "prompt": prompt,
                        "member": os.environ.get("COTEAM_MEMBER")}) + "\n")
if "PING" in prompt:
    coteam = Path(__file__).resolve().parent.parent / "coteam"
    subprocess.run([sys.executable, str(coteam), "say", "lead", "ping"], check=True,
                   env={**os.environ, "CODEX_SANDBOX": "seatbelt"}, stdout=subprocess.DEVNULL)
home = Path(os.environ["CODEX_HOME"])
home.mkdir(parents=True, exist_ok=True)
if sys.argv[2] == "resume":
    thread = sys.argv[3]
else:  # a fresh session reserves the next free id atomically, so concurrent runs never share one
    n = 1
    while True:
        try:
            open(home / f"fake-total-thread-{n}", "x").close()
            break
        except FileExistsError:
            n += 1
    thread = f"thread-{n}"
last = prompt.rsplit("\n", 1)[-1]
model = sys.argv[sys.argv.index("-m") + 1] if "-m" in sys.argv else os.environ.get("FAKE_CODEX_MODEL", "codex-default")
day = Path(os.environ["CODEX_HOME"], "sessions", "2026", "11", "05")  # like codex's rollout files
day.mkdir(parents=True, exist_ok=True)
with open(day / f"rollout-2026-11-05T00-00-00-{thread}.jsonl", "a") as f:
    f.write(json.dumps({"type": "turn_context", "payload": {"model": model}}, separators=(",", ":")) + "\n")
    f.write(json.dumps({"type": "event_msg", "payload": {"type": "token_count", "info": {  # codex: the last call's size and the window
        "total_token_usage": {"input_tokens": 9999, "output_tokens": 1}, "last_token_usage": {"input_tokens": 2500, "output_tokens": 30},
        "model_context_window": 10000},
        "rate_limits": {"primary": {"used_percent": 6.0, "window_minutes": 300, "resets_at": 1793906980},
                        "secondary": {"used_percent": 2.0, "window_minutes": 10080, "resets_at": 1794400000}, "plan_type": "plus"}}}, separators=(",", ":")) + "\n")
counter = home / f"fake-total-{thread}"  # turn.completed usage is the session's running total
turns = int(counter.read_text() or 0) + 1 if counter.exists() else 1
counter.write_text(str(turns))
def command(started_only=False, **item):  # like the real CLI: item.started (running, no exit code yet), then item.completed
    item = {"type": "command_execution", "id": item["command"], **item}
    start = {"type": "item.started", "item": {**item, "aggregated_output": "", "exit_code": None, "status": "in_progress"}}
    return [start] if started_only else [start, {"type": "item.completed", "item": item}]


fetch = command(command="git fetch", exit_code=-1, status="failed", aggregated_output=
    'curl: (56) CONNECT tunnel failed, response 403\nNetwork access to "github.com" was blocked: domain is not on the allowlist for the current sandbox mode.')
for event in (
    {"type": "thread.started", "thread_id": thread},
    {"type": "turn.started"},
    {"type": "item.completed", "item": {"type": "reasoning", "text": "hmm"}},
    *command(command="ls", exit_code=0),
    # a second command starts and ends while git fetch runs: the block must still name git fetch
    *([fetch[0], *command(command="pwd", exit_code=0), fetch[1]] if "BLOCKME" in last else []),
    *(command(command="cat doc.md", exit_code=0, status="completed", aggregated_output=
        'Network access to "github.com" was blocked: domain is not on the allowlist for the current sandbox mode.') if "OKTEXT" in last else []),
    *([{"type": "item.started", "item": {"id": "p", "type": "todo_list", "items": [{"text": "Read the code", "completed": False}]}},
        {"type": "item.updated", "item": {"id": "p", "type": "todo_list", "items": [
            {"text": "Read the code", "completed": True}, {"text": "Fix it", "completed": False}]}},
        {"type": "gate"}] if "TODOS" in last else []),
    # RECONNECT: a stream error the CLI gets over, then the answer. LATENOTICE: the error comes after the last message.
    # NOTEXT: an error, no message at all. TURNFAILED: the turn fails after its message
    *([{"type": "error", "message": "Reconnecting... 1/5"}] if "RECONNECT" in prompt or "NOTEXT" in prompt else []),
    # EARLYBLOCK: a message on the way with a spoken summary, then the answer without one
    *([{"type": "item.completed", "item": {"type": "agent_message", "text": "Starting on it.\n\n<voice>I am starting.</voice>"}}]
      if "EARLYBLOCK" in prompt else []),
    *([] if "NOTEXT" in prompt else [{"type": "item.completed", "item": {"type": "agent_message", "text": "codex: " + last + ("\n\n<voice>Codex said.</voice>" if "VOICEBLOCK" in prompt else "") + ("\n\n<phone>Codex short.</phone>" if "SUMBLOCK" in prompt else "")}}]),
    *([{"type": "error", "message": "model at capacity"}] if "LATENOTICE" in prompt else []),
    {"type": "turn.failed", "error": {"message": "stream lost"}} if "TURNFAILED" in prompt else
    {"type": "turn.completed", "usage": {"input_tokens": 2000 * turns, "cached_input_tokens": 1500 * turns, "output_tokens": 30 * turns}},
):
    if event["type"] == "gate":  # hold the turn until the test writes FAKE_GATE
        for _ in range(1200):
            if os.path.exists(os.environ["FAKE_GATE"]):
                break
            time.sleep(0.05)
        continue
    print(json.dumps(event), flush=True)
