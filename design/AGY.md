# A third member CLI: Antigravity (`agy`)

Base: main at b8b8871. A plan, nothing built. What is known comes from `agy --help` and its subcommands' help (1.6.1 on this Mac),
`agy models`, `agy usage --json`, the names of its files, its public docs (antigravity.google/docs/cli/), and **two real runs**
(19 Dec 2026, section 4), whose output is in `tests/fixtures/agy-first.jsonl`, `agy-resumed.jsonl` and `agy-usage.json`.
"Docs" means those pages; "run" means seen in those two runs; "unknown" means not seen yet.

## 1. In short

agy fits the place Codex has: tokens but no price, no system-prompt flag, an id it picks itself and tells in its first event.
The first version is a member that can be hired with `--cli agy`, runs turns, resumes, shows its steps and its tokens, and can be stopped.
It is refused in a team whose sandbox is on, until step 7 maps the sandbox. It is off until you switch it on in Settings, because
its weekly quota is shared with your own use of agy (both decided, section 5).

**What the runs showed about the free plan: the two tiny turns took 2% of the week.** Each model call carries agy's own prompt and
60 tools, about 12,000 input tokens. Three calls, 27,000 tokens, were 2%: so about 1.3 million tokens a week on the cheapest model
(one measurement), which is some dozens of real turns, since a turn with tools is several calls.

## 2. What it touches

**Command line** (`agy_cmd`, beside `codex_cmd`)

```
agy -p "" --no-server --input-format stream-json --output-format stream-json --disable-slash-commands
    [--conversation <id>] [--model <slug>] --add-dir <team folder> --dangerously-skip-permissions
```

- The prompt goes on stdin as one line, `{"event":"user","message":{"content":"…"}}`, then stdin is closed: agy answers that one turn
  and exits 0 (run: `-p ""` with the line on stdin works, stderr stays empty). So no prompt on the command line, where `ps` shows
  it and its length is capped.
- `--no-server`: by its help agy otherwise attaches to, or starts, a shared server that outlives the turn. A turn must be one process
  group that Stop can end, and (later) a sandboxed turn must not talk to an unsandboxed server. Run: nothing was left running.
- No system-prompt flag (docs). As for Codex, coteam's instructions go into the message in `<coteam-instructions>`, only when their
  digest changes (`context_hash`). agy reads `AGENTS.md` or `GEMINI.md` in the workspace by itself.
- `--add-dir` the team folder: the member writes its status file there, outside its worktree (run: a write into an added folder works).
- Not passed: `--print-timeout` (coteam has Stop), `--mode` (the flag above wins over modes, docs), `--project`.

**Events** (`agy_events`). Every line has `event`: `init`, `step_update`, `result` (run; the fixtures are the reference).

| agy | coteam |
|---|---|
| `init`: `conversation_id`, `init {model, cwd, tools, permission_mode}` | `started` (the session id) |
| `step_update {step_index, state, step_type: "agent_response", text_delta}`, `state: ACTIVE` | `draft` (step 5); the deltas are added up |
| the same with `state: DONE`: `duration_seconds`, `usage` of that model call | `text`, if any delta came |
| `step_type: "tool"`, ACTIVE: `tool_name`, `tool_info {name, parameters}` | `tool`: `write_file: /path`, `run_command: ls` |
| the same, DONE: `tool_info.output` (and `error {type, message}` if it failed, docs) | `file` for `write_file` (`parameters.Path`); `blocked` for a refused host (step 5) |
| `step_type`: `user_input`, `system_message`, `error_message`, `checkpoint` | nothing |
| `result {status, response, error, num_turns, duration_seconds, usage}` | `usage`, then `done` with `response`; a `status` other than `SUCCESS` is `error` |
| the process ends with no `result` | a failed turn, with the last line of stderr |

What the runs corrected or added to the docs:
- **A DONE text step carries only its last delta** (`"\n"`), not the whole text. The text of a step is its deltas added up;
  `result.response` is the turn's last text.
- **An `agent_response` step can have no text at all**: a model call that only calls tools is one DONE line with `usage`.
- **Two step types the docs don't list:** `system_message` (at the start of a resumed turn) and `error_message`. The second came with no
  text when the model's server answered "503, no capacity": agy waited a minute and tried again by itself, and the turn succeeded.
  So an `error_message` is not a failure, and such a turn looks stuck for a minute.
- **`result.usage`, `num_turns` and `duration_seconds` are running totals of the conversation**, also in a new process that resumes
  it. A step's own `usage` is one model call's, with `input_tokens` not counting `cache_read_tokens`.
- **Tool names differ from `init.tools`**: the list has `write_to_file`, the step says `write_file`. Parameters are capitalised
  (`Path`, `CommandLine`). Only `write_file` and `run_command` were seen; other file tools go in as they are met.
- `step_index` goes on counting across turns. `init.permission_mode` was `always-proceed`. A new folder under /tmp needed no trust.

No plan, background tasks, compaction or live token count in the first version, as for Codex.

**Session and resume.** The id is a UUID, told in `init` and stored after the first turn, as Codex's thread id is. The next turn passes
`--conversation <id>`. Conversations are SQLite files, `~/.gemini/antigravity-cli/conversations/<id>.db` (seen), not per folder.
`session_file` points there. The context ring can be fed from the stream: the last text step's `input_tokens + cache_read_tokens`
is what the model last loaded (12,696 in the second run); kept in the roster like Claude's `window`. No window size is told.

**Usage and price.** Tokens only, no cost field (run). A usage row has the tokens and `cost_usd: 0`, so the token cap counts agy
and the dollar cap doesn't (decided). The page shows the tokens and no `$` for an agy member. `result.usage` is the conversation's
running total (run), as Codex's is, so `usage_rows` takes the difference the same way. `tokens_cached` is `cache_read_tokens`,
which agy counts beside `input_tokens`, not inside it as Codex does.

**Quota: this is what a free plan has instead of a price.** `agy usage --json` answers without a prompt (seen):
`command.data.groups[].buckets[] {id: "gemini-weekly", remaining_fraction: 0.98, reset_time: "2026-12-26T…Z"}`. After each agy turn the
drainer runs it (5 s limit, best effort) and saves it with `save_limits("agy", …)`; the status bar shows "agy week: 63% left" beside
Claude's and Codex's limits.

**Quota errors.** Not in the docs. Reported, unverified: exit code 3, and a resumed headless turn that answers with an old quota
error (issue 1048). So: a turn that fails with exit 3, or whose error names the quota, is logged as "agy's weekly limit is used up;
it resets <time>", with the time from `agy usage`. If `agy usage` says quota is left, it was the stale error: the turn is tried once
more, then reported (decided). The exact code and words go in after one is seen; the fake has both cases. A "no capacity" error is
not this: agy retries it itself.

**Models and effort.** `agy models` prints `slug<TAB>name` (seen): `gemini-helium-{low,medium,high,xhigh}` and
`gemini-4-hydrogen-{low,medium,high,xhigh}`. The effort is part of the slug, and the docs don't say what `--effort` does beside it.
So a member's model is the family (`gemini-helium`), its effort the level, and coteam passes `--model <family>-<effort>` and no
`--effort`. No model set: no `--model` (agy's own default; `default_model` reads `model` in agy's settings.json, else "default").
The list is a hand-kept table (`AGY_MODELS`, like `CLAUDE_MODELS`) plus `models` in config.json; step 6 (reading it from `agy models`) was replaced: the list is the shipped `models.json`, nothing is discovered.

**Sandbox and permissions.**
- Team sandbox off: `--dangerously-skip-permissions`, the same standing as Codex's bypass flag. Without it a headless turn
  "soft-denies" what it can't ask about and still exits 0 (docs).
- Team sandbox on: **refused at hire and at switch** ("agy can't run sandboxed yet"), and a turn of an agy member in a team whose
  sandbox was turned on later fails with that line. agy's `--sandbox` covers only terminal commands (Seatbelt on macOS; file tools
  go by `permissions` rules `allow/ask/deny` of `write_file(…)`, `read_url(…)`, `command(…)`, docs). Whether it can keep
  `roster.json` read-only inside a writable team folder, block localhost, and let `coteam say` out is unknown, and each needs a run.
- Folder trust: agy keeps `trustedWorkspaces`, but a headless turn in a new folder ran without asking (run), so nothing is passed.
- The team's `mcp` setting is ignored, as for Codex: agy loads its own `~/.gemini/config/mcp_config.json`. Your global agy hooks run too.

**Core, hire, switch.** `CLIS` and `EFFORTS` (core.py), `check_cli`'s texts, `set_cli`, the `== "codex"` branches in `turns.py`,
`roster.py`, `usage.py`, `appconfig.py` (a table by CLI instead of an if), `coteam hire --cli`, `coteam cli`, templates' `cli`,
config.json `{agy: {on, path, model, effort}}`, `COTEAM_AGY` for tests. `cli_on("agy")` is true only when switched on, not "when installed".

**The page.** Settings > General: a third CLI row. Hire: "Antigravity" in Runs on, its models and efforts. The switch control: three
choices. The badge: a third colour (`--agy`, and the key in `THEME_COLOURS` so themes may set it). Names in `CLI_NAMES`, the limits
bar, the spend line (tokens, no `$`), the context ring and Compact button (none), the texts that say "Claude and Codex".
Files: `app.js`, `members.js`, `settings.js`, `chat.js`, `composer.js`, `rail.js`, `index.html`, `app.css`.

**Tests.** `tests/fake_agy.py`, like `fake_codex.py`: records its arguments and stdin, prints `init`, `step_update` and `result` as the
two real runs gave them (`tests/fixtures/agy-*.jsonl`: a test holds the fake's lines against their keys), and words in the prompt
make it fail, exit 3, hang for Stop, write a file or run a tool. It never touches `~/.gemini`. `base.py` sets `COTEAM_AGY`.

**Docs.** `docs/dev/clis.md`, `sandbox.md`, `spend.md`, `tests.md`, `settings.md`, README, the map in AGENTS.md.

## 3. Steps, one branch each

| # | Branch | What | Size |
|---|---|---|---|
| 1 | back-agy-turn | `agy` in core, hire and switch; `agy_cmd`, `agy_events` (started, text, tool, usage, done, error); instructions in the message; off until switched on; refused with the sandbox on; `fake_agy.py` and its tests | M |
| 2 | front-agy | The Settings row, hire, the switch, the badge and its colour, names. Chrome and WebKit, light and dark | S-M |
| 3 | back-agy-quota | `agy usage --json` into `limits.json` after a turn; the limits bar (a line of page code); the quota error's line, and one retry for the stale one | S |
| 4 | back-agy-spend | Usage rows from the running totals: tokens, `$0`; the spend page and `coteam usage` say so; the context ring | S |
| 5 | back-agy-live | Drafts from `text_delta`, written files into Artifacts, blocked hosts | S |
| 6 | back-agy-models | (replaced: the shipped `models.json`, no discovery) | S |
| 7 | back-agy-sandbox | The sandbox mapping, after its own runs; until then refused | M-L |
| 8 | docs-agy | The docs above | S |

Step 0, the two runs, is done. 2 needs 1; 3-6 need 1 and are independent; 7 is separate work with its own runs.

## 4. The two real runs (step 0, done)

19 Dec 2026, agy 1.6.1, `gemini-4-hydrogen-low`, in `/tmp/agy-sample/w` (no repo), each made once, with the flags of section 2:

1. "Reply with exactly: ok": exit 0 after 65 s, of which 60 s was agy's own wait after "no capacity"; 12,224 tokens in, 23 out.
2. The same conversation resumed, "write hi to a file in the added folder, run ls, reply done": exit 0 after 7 s, two model calls.

The fixtures are their stdout, unchanged but for the conversation id, which is replaced by a made-up one; nothing personal was in
them. `agy-usage.json` is `agy usage --json` after them: 98% of the week left, from 100% before.

Still unknown: the quota error's exit code and words (it needs an empty quota), a failed tool's `error`, a turn stopped halfway,
the other file tools' names, subagents, and everything about the sandbox (step 7).

## 5. Decided by the human (19 Dec 2026)

1. agy is **off until switched on** in Settings.
2. A free plan shows **tokens and "week: N% left", no dollars**; the dollar cap doesn't count agy, the token cap does.
3. agy is **refused in a sandboxed team** until step 7.
4. The terms are no obstacle: go ahead.
5. A stale quota error is **retried once**, only when `agy usage` says quota is left.

**Open, new from the runs.** Some dozens of turns a week is little for a team member. Is the free plan enough to go on with
steps 1-6, or is agy only worth it on a paid plan? *Suggested: build steps 1-3 (a working member, the page, the quota in view), then
decide; they are the same on any plan.*
