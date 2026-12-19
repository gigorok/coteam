# A third member CLI: Antigravity (`agy`)

Base: main at b8b8871. A plan, nothing built. No prompt was run: what is known comes from `agy --help` and its subcommands' help
(1.6.1 on this Mac), `agy models`, `agy usage --json`, the names of its files, and its public docs (antigravity.google/docs/cli/).
"Docs" below means those pages; "seen" means on this Mac; "unknown" means only a real run can tell (section 4).

## 1. In short

agy fits the place Codex has: tokens but no price, no system-prompt flag, an id it picks itself and tells in its first event.
The first version is a member that can be hired with `--cli agy`, runs turns, resumes, shows its steps and its tokens, and can be stopped.
It is refused in a team whose sandbox is on, until step 7 maps the sandbox. It is off until you switch it on in Settings, because
its weekly quota is shared with your own use of agy.

## 2. What it touches

**Command line** (`agy_cmd`, beside `codex_cmd`)

```
agy -p "" --no-server --input-format stream-json --output-format stream-json --disable-slash-commands
    [--conversation <id>] [--model <slug>] --add-dir <team folder> --dangerously-skip-permissions
```

- The prompt goes on stdin as one line, `{"event":"user","message":{"content":"…"}}`, then stdin is closed: agy answers that one turn
  and exits 0 (docs). So no prompt on the command line, where `ps` shows it and its length is capped. Whether `-p ""` is the right way
  to say "print mode, prompt from stdin" is unknown.
- `--no-server`: by its help agy otherwise attaches to, or starts, a shared server that outlives the turn. A turn must be one process
  group that Stop can end, and (later) a sandboxed turn must not talk to an unsandboxed server. That it leaves nothing behind: unknown.
- No system-prompt flag (docs). As for Codex, coteam's instructions go into the message in `<coteam-instructions>`, only when their
  digest changes (`context_hash`). agy reads `AGENTS.md` or `GEMINI.md` in the workspace by itself.
- `--add-dir` the team folder: the member writes its status file there, outside its worktree.
- Not passed: `--print-timeout` (coteam has Stop), `--mode` (the flag above wins over modes, docs), `--project`.

**Events** (`agy_events`). Every line has `event`: `init`, `step_update`, `result` (docs).

| agy | coteam |
|---|---|
| `init`: `conversation_id`, `init.model`, `init.tools` | `started` (the session id) |
| `step_update`, `step_type: agent_response`, `state: ACTIVE`, `text_delta` | `draft` (step 5) |
| the same with `state: DONE` | `text` |
| `step_update`, `step_type: tool`: `tool_name`, `tool_info {name, parameters, output, error}` | `tool` at ACTIVE; at DONE `file` for a write, `blocked` for a refused host (step 5) |
| `result`: `status`, `response`, `error`, `usage {input_tokens, output_tokens, thinking_tokens, cache_read_tokens, total_tokens}` | `usage`, then `done`; a `status` other than `SUCCESS` is `error` |
| the process ends with no `result` | a failed turn, with the last line of stderr |

Unknown: whether the DONE step carries the whole text or only the last delta; the tools' names and where a written file's path is.
No plan, background tasks, compaction or live token count in the first version, as for Codex.

**Session and resume.** The id is a UUID, told in `init` and stored after the first turn, as Codex's thread id is. The next turn passes
`--conversation <id>`. Conversations are SQLite files, `~/.gemini/antigravity-cli/conversations/<id>.db` (seen), not per folder.
`session_file` points there; the context ring shows nothing for agy (its file isn't ours to parse; `# shortcut`).

**Usage and price.** Tokens only, no cost field (docs). A usage row has the tokens and `cost_usd: 0`, so the token cap counts agy
and the dollar cap doesn't. The page shows the tokens and no `$` for an agy member. Whether a resumed turn's `usage` is that turn's or
the conversation's running total is unknown (Codex's is a total, and `usage_rows` handles that).

**Quota: this is what a free plan has instead of a price.** `agy usage --json` answers without a prompt (seen):
`command.data.groups[].buckets[] {id: "gemini-weekly", remaining_fraction: 1, reset_time: "2026-12-26T…Z"}`. After each agy turn the
drainer runs it (5 s limit, best effort) and saves it with `save_limits("agy", …)`; the status bar shows "agy week: 63% left" beside
Claude's and Codex's limits.

**Quota errors.** Not in the docs. Reported, unverified: exit code 3, and a resumed headless turn that answers with an old quota
error (issue 1048). So: a turn that fails with exit 3, or whose error names the quota, is logged as "agy's weekly limit is used up;
it resets <time>", with the time from `agy usage`. If `agy usage` says quota is left, it was the stale error: the turn is tried once
more, then reported. The exact code and words go in after one is seen; the fake has both cases.

**Models and effort.** `agy models` prints `slug<TAB>name` (seen): `gemini-helium-{low,medium,high,xhigh}` and
`gemini-4-hydrogen-{low,medium,high,xhigh}`. The effort is part of the slug, and the docs don't say what `--effort` does beside it.
So a member's model is the family (`gemini-helium`), its effort the level, and coteam passes `--model <family>-<effort>` and no
`--effort`. No model set: no `--model` (agy's own default; `default_model` reads `model` in agy's settings.json, else "default").
The list is a hand-kept table (`AGY_MODELS`, like `CLAUDE_MODELS`) plus `models` in config.json; step 6 reads it from `agy models`.

**Sandbox and permissions.**
- Team sandbox off: `--dangerously-skip-permissions`, the same standing as Codex's bypass flag. Without it a headless turn
  "soft-denies" what it can't ask about and still exits 0 (docs).
- Team sandbox on: **refused at hire and at switch** ("agy can't run sandboxed yet"), and a turn of an agy member in a team whose
  sandbox was turned on later fails with that line. agy's `--sandbox` covers only terminal commands (Seatbelt on macOS; file tools
  go by `permissions` rules `allow/ask/deny` of `write_file(…)`, `read_url(…)`, `command(…)`, docs). Whether it can keep
  `roster.json` read-only inside a writable team folder, block localhost, and let `coteam say` out is unknown, and each needs a run.
- Folder trust: agy keeps `trustedWorkspaces`; what a headless turn does in a new worktree is unknown. If it refuses, the turn passes
  `--settings '{"trustedWorkspaces": ["<workdir>"]}'`, which is never saved (docs).
- The team's `mcp` setting is ignored, as for Codex: agy loads its own `~/.gemini/config/mcp_config.json`. Your global agy hooks run too.

**Core, hire, switch.** `CLIS` and `EFFORTS` (core.py), `check_cli`'s texts, `set_cli`, the `== "codex"` branches in `turns.py`,
`roster.py`, `usage.py`, `appconfig.py` (a table by CLI instead of an if), `coteam hire --cli`, `coteam cli`, templates' `cli`,
config.json `{agy: {on, path, model, effort}}`, `COTEAM_AGY` for tests. `cli_on("agy")` is true only when switched on, not "when installed".

**The page.** Settings > General: a third CLI row. Hire: "Antigravity" in Runs on, its models and efforts. The switch control: three
choices. The badge: a third colour (`--agy`, and the key in `THEME_COLOURS` so themes may set it). Names in `CLI_NAMES`, the limits
bar, the spend line (tokens, no `$`), the context ring and Compact button (none), the texts that say "Claude and Codex".
Files: `app.js`, `members.js`, `settings.js`, `chat.js`, `composer.js`, `rail.js`, `index.html`, `app.css`.

**Tests.** `tests/fake_agy.py`, like `fake_codex.py`: records its arguments and stdin, prints `init`, `step_update` and `result` as the
docs give them (corrected by the two real runs), and words in the prompt make it fail, exit 3, hang for Stop, write a file or run a tool.
It never touches `~/.gemini`. `base.py` sets `COTEAM_AGY`.

**Docs.** `docs/dev/clis.md`, `sandbox.md`, `spend.md`, `tests.md`, `settings.md`, README, the map in AGENTS.md.

## 3. Steps, one branch each

| # | Branch | What | Size |
|---|---|---|---|
| 1 | back-agy-turn | `agy` in core, hire and switch; `agy_cmd`, `agy_events` (started, text, tool, usage, done, error); instructions in the message; off until switched on; refused with the sandbox on; `fake_agy.py` and its tests | M |
| 2 | front-agy | The Settings row, hire, the switch, the badge and its colour, names. Chrome and WebKit, light and dark | S-M |
| 3 | back-agy-quota | `agy usage --json` into `limits.json` after a turn; the limits bar (a line of page code); the quota error's line, and one retry for the stale one | S |
| 4 | back-agy-spend | Usage rows: tokens, `$0`; the spend page and `coteam usage` say so; running totals if step 0 shows them | S |
| 5 | back-agy-live | Drafts from `text_delta`, written files into Artifacts, blocked hosts | S |
| 6 | back-agy-models | The models list from `agy models`, saved by a drainer, never asked in a request | S |
| 7 | back-agy-sandbox | The sandbox mapping, after its own runs; until then refused | M-L |
| 8 | docs-agy | The docs above | S |

Step 0 comes first: the two runs below. 1 can be written against the docs meanwhile and corrected by them; 2 needs 1; 3-6 need 1 and
are independent; 7 is separate work with its own questions.

## 4. The real runs needed (step 0)

Two tiny runs on the cheapest model, a few hundred tokens each. I'd run them myself if allowed, since the first may need its flags
corrected; otherwise these, with stdout, stderr and the exit code kept:

```sh
mkdir -p /tmp/agy-sample/w /tmp/agy-sample/extra && cd /tmp/agy-sample/w
printf '%s\n' '{"event":"user","message":{"content":"Reply with exactly: ok"}}' | agy -p "" --no-server \
  --input-format stream-json --output-format stream-json --disable-slash-commands --model gemini-4-hydrogen-low \
  --dangerously-skip-permissions > ../a.out 2> ../a.err; echo "exit $?" >> ../a.err

printf '%s\n' '{"event":"user","message":{"content":"Write the word hi to /tmp/agy-sample/extra/a.txt, run the command ls, then reply: done"}}' \
  | agy -p "" --no-server --conversation <the id from a.out> --add-dir /tmp/agy-sample/extra \
  --input-format stream-json --output-format stream-json --disable-slash-commands --model gemini-4-hydrogen-low \
  --dangerously-skip-permissions > ../b.out 2> ../b.err; echo "exit $?" >> ../b.err
ps -axo pid,command | grep -i '[a]gy'   # is anything left running?
```

They settle: `-p ""` with stdin; the folder trust of a new folder; `--no-server` leaving nothing; the real shape of `init`, text
steps, tool steps and `result`; where a written file's path is; writing into an added folder; whether resumed usage is a running total.
Not settled by them: the quota error (it needs an empty quota) and everything about the sandbox.

## 5. Open questions for the human

1. **May the two runs of section 4 be made (by me, or by you)?** *Suggested: yes, by me; they are the only way to make the fake true.*
2. **Is agy off until you switch it on in Settings?** *Suggested: yes: its weekly quota is shared with your own use.*
3. **How is a free plan shown: tokens and "week: N% left", no dollars?** *Suggested: yes. A dollar cap then doesn't count agy; the
   token cap does. If you want dollars, give the prices to use and it becomes an estimate, as Codex's is.*
4. **Is it fine that agy can't be hired in a sandboxed team at first?** *Suggested: yes; a wrong sandbox mapping is worse than none.*
5. **The terms.** The docs I read say nothing about calling agy from another tool. *Suggested: you confirm it is allowed on your plan
   before step 1 is merged; coteam only starts the unmodified binary, as it does claude and codex.*
6. **A stale quota error: retry once by itself?** *Suggested: yes, only when `agy usage` says quota is left.*
