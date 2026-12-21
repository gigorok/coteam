# The CLIs: Claude, Codex and agy

`clis.py`: command lines, event streams, session files; the models list (`appconfig.py`), MCP servers, and switching a
member's CLI (`roster.py`).

## Their files

- Spend history and the skills list come from the CLIs' own output and files
  (`~/.claude/projects/*/<id>.jsonl` with `cost-state` records, `~/.codex/sessions/**/rollout-*-<id>.jsonl` with
  `token_count`). These formats are not public APIs: keep the readers tolerant and fall back quietly.
- Slash-command autocomplete reads only `logs/<name>.commands.json`, which each Claude turn saves from its init event;
  nothing is started to fetch it (a CLI run outside a turn would skip the team's sandbox), so a new member has none
  until its first turn.

## agy (Antigravity)

The plan and the reasons are `design/AGY.md`; its fixtures `tests/fixtures/agy-*.jsonl` are real runs. Steps 1 to 6 (turn, page, quota, live view, models) are built:

- `agy_cmd` (clis.py): `agy -p "" --no-server --input-format stream-json --output-format stream-json ...`, the prompt as one
  `{"event":"user","message":{"content":…}}` line on stdin (not in argv), `--conversation <id>` once started, `--model
  <family>-<effort>` (`agy_model`: the effort is part of agy's slug, there is no `--effort`), `--add-dir` the team folder,
  `--dangerously-skip-permissions`. No system-prompt flag: the instructions go into the message, again only when their digest
  changes, as for Codex. `COTEAM_AGY` is the binary, `COTEAM_AGY_HOME` agy's own folder (settings.json: `default_model`).
- `agy_events()` (clis.py) is built per turn, because it keeps state: a message arrives as `text_delta`s on a step, and the last
  DONE line carries only the end, so the text is the deltas added up. An `error_message` step is **not** a failure (agy retries
  "no capacity" itself, a turn can look stuck for a minute); only a `result` whose status isn't SUCCESS, or a turn that ends with no
  `result` (exit code, "see stderr"), fails. `result.usage` is the conversation's running total: `usage_rows` takes differences
  (as for Codex); a row has tokens and `cost_usd: 0`.
  The usage event carries `model`: what really ran, from `init` (the slug without its effort level), so a member with no model set still shows
  its family in the Tokens card and `coteam usage`; cached tokens sit beside the new ones there.
- Live (step 5): each ACTIVE `text_delta` is a `draft` event (the text so far is their sum; a new step first clears it), a `write_file`
  tool's `Path` is a `file` (Artifacts), and a refused host named in a tool's output (Codex's wording; none seen from agy yet) is `blocked`.
- The conversation id comes from `init` and is stored like Codex's thread id (`session_id` None until the first turn).
- **Off until switched on**: `cli_on("agy")` is true only for `config.json` `agy.on: true`, not "when installed". **Refused with the
  team's sandbox on** (`AGY_SANDBOX`): at hire and switch (`check_cli`), and by `agy_cmd` for a member hired before.
- Not built: the sandbox (a later step of the plan), and a context ring: agy's events give what the model loaded but no window size, so a
  ring would have nothing to be a share of (`session_file` is None for agy).
- **Quota** (`agy_after`, turns.py; `agy_limits`, clis.py): after every agy turn the drainer runs `agy usage --json` (5 s, best effort,
  in the team folder) and saves each bucket with `save_limits("agy", …)` (`used` percent, `resets` epoch seconds); the page's limits
  bar shows it as an "agy" item with its tightest window (`limitWins`). A turn that fails with exit 3 or an error naming the quota (`AGY_QUOTA`, words
  guessed: none seen yet) is worded by what `agy usage` says: nothing left, "agy's weekly limit is used up; it resets <time>";
  quota left, "agy says the limit is used up, but N% of the week is left: the error is probably stale, send the message
  again" (issue 1048: a resumed turn can answer with an old error; no automatic retry, the human decided). No figure from
  `agy usage`: the error as it came. `agy_limits` takes anything odd (exit status, shape, a fraction that isn't 0 to 1,
  bytes that aren't UTF-8) as no figure. The exact exit code and words go in after one is seen.
- `tests/fake_agy.py` follows the fixtures (a test holds its lines to their keys); words in the prompt make it fail, exit 3, hang, or hit the quota (QUOTA, QUOTAONCE); `FAKE_AGY_LEFT` is what `agy usage` says is left.

## MCP servers

- MCP servers: the team setting `mcp` (unset = every server, as the CLI loads them; `none`; or names one per line)
  reaches Claude turns in the `--settings` JSON (one `--settings` with the sandbox's), names only, so no server
  definitions (secrets) go on the command line.
- Claude merges allowlists across settings scopes (a server the user's settings allow stays on), so an allowlist alone
  holds nothing: a choice sends `allowedMcpServers` (the chosen), `deniedMcpServers` (every other name `mcp_known`
  finds; a deny always wins) and `disableClaudeAiConnectors` (connectors can't be picked: names are letters, digits,
  `-`, `_`, what an allowlist takes), and `none` adds `--strict-mcp-config` (no MCP config loads, so no discovery or
  denylist; unless a managed `managed-mcp.json` exists, which makes Claude refuse strict: then the lists as for a
  choice).
- A config coteam can't read is logged in the member's log, not refused. A URL or command allow rule in the user's
  settings makes Claude skip name rules for that server type, so a chosen server can stay blocked.
- `mcp_known`/`GET /api/mcp` (`mcp_available`) read names and sources from the files the CLI reads (local/user scope in
  `.claude.json`, `.mcp.json` in the team's repo, folder and workdirs, connectors the CLI has met; plain files only;
  files under the root capped at 1 MiB, the CLI's own like `~/.claude.json` read whole), never definitions; servers from
  plugins or managed settings aren't seen. Codex turns ignore it.

## Model names and effort

- Model names: `/api/models` `cli` (appconfig.py `models()`) is built from `models.json` (repo root, shipped, hand-kept: update it on
  a release; per CLI `{id, name, alias?, effort?, efforts?}`; `shipped_models()` validates it and a missing or bad file offers none) and
  `models` in config.json (the human's own, after the file's). `ANTHROPIC_DEFAULT_<ALIAS>_MODEL` from the shell or settings.json `env`,
  which wins, replaces a Claude alias's id. Nothing is discovered: not from the CLIs, not from members' turns.
- `default` is `default_model` (clis.py): what a turn without `--model` runs, so the app's new-hire default (written
  into the member) plays no part.
- Each entry also has `effort` (what a member with none set runs at; the app's new-hire effort plays no part either) and
  `efforts` (the levels the model takes), null if unknown.
- Claude (`claude_effort`): `CLAUDE_CODE_EFFORT_LEVEL` (it beats `--effort` too; `auto`/`unset` sends none, except under
  a cap), user settings `modelSettings.<model>.effortLevel`, `effortLevel` (ignored by 5.5 models, Fable 5.2 and newer),
  `CLAUDE_EFFORT` (hand-kept defaults), capped by `maxEffortLevel`.
- Codex: config.toml `model_reasoning_effort`, else the file's `effort`; `ultra` is left out of
  `efforts`.

## Switching a member's CLI

- Switching CLI (`set_cli` in roster.py; `coteam cli`, `POST /api/cli` with `name`, `cli`, optional `session`): a new
  session with the app's new-hire model and effort.
- It is saved while holding the member's run lock, so it refuses a working member and no turn starts half-switched.
- `session` is the opaque `session_token` the page's confirmation was for (`member_view` serves it as `session`: a hash
  of the roster's `gen`, new on each hire and switch, `hired_at` where there is none, and the session id); a stale one
  is refused ("nothing was switched"). `coteam cli` sends none, so it isn't checked.

## CLI versions

- What is installed and what is out (clis.py, step 1 of design/CLI-UPDATES.md; the Update button is a later step). `cli_check()`
  runs in a thread, never in a request or a turn: per installed CLI `<bin> --version` (`cli_out`, 5 s, the first N.N.N, run in the
  human's home folder) and one GET of the public source (`CLI_SOURCES`: npm's dist-tags for Claude Code and Codex, `latest`; antigravity.google's
  `releases.json`, `latest.cli.version`, for agy; 10 s, 500 KB, `User-Agent: coteam`, nothing of the human's goes with it). On by default,
  once a day: the server's 60 s round calls `cli_check_start()`, which does nothing while the last look (`at`) is under a day old
  or one runs. `POST /api/cli-check {cli}` (Check now, in a CLI's block) checks that one CLI only: its `--version` and its own source, its row alone, the
  file's `at` mark untouched (so the daily check isn't put off); a missing or unknown `cli` is a 400. Threads are kept per key (`CLI_VERSIONS`: `all` or a CLI):
  different CLIs may be checked together; the same one twice, or any while the daily one runs, starts nothing; the daily one waits for single ones. Env `COTEAM_CLI_SOURCE_<CLI>` replaces an address, empty asks nobody
  (the tests do: no test asks npm or Google).
- The result is `ROOT/cli-versions.json` (`{at, <cli>: {installed, latest, checked, bin}}`, sandbox-locked with its `.tmp`). A source that
  fails keeps the last `latest` with its own `checked`. `/api/config` reads the file: per CLI `version`
  `{installed, latest, available, method, checked, source, update, checking}` (`checking`: a check of that CLI, its own or the daily one, runs). `installed` is null when `bin` is no longer the binary a
  turn runs (a path was changed); `available` is `latest` newer than `installed` (agy's public list can lag its own updater: then false).
  Claude is compared with `latest`, not `stable` (shortcut: Claude's setting for that channel isn't known).
- `method` (`cli_method`, from where the binary really is): `native` (under `~/.local/share/claude`, `~/.codex/packages/standalone`, or in
  `~/.local/bin`), `npm` (`/node_modules/`), `brew`, or `custom` (anywhere else, or a path set in Settings or `COTEAM_*`); null if not installed.
- **Update** (`POST /api/cli-update {cli}`, `cli_update_start`): only for `method` `native`, else a 400 saying where to update it (npm, brew, a
  path of your own, not installed). Members may be at work: a running turn keeps the old program, the next turn starts the new one. It saves
  `update: {state: running, at, pid}` under the file's lock (`cli_versions_edit`; `.lock` sandbox-locked), then starts the detached
  `coteam _cli_update <cli>` (`cli_update_run`): `<bin> update`, no shell, no sudo, stdin closed, the human's home folder, 15 min then its
  group is killed. It records `done` or `failed` with the last 4 KB of the output (stderr too); on `done` it re-reads `--version`, so
  `available` follows. One at a time per CLI. `/api/config` `version.update` is `{state, at, out}` or null; a `running` whose pid is gone
  (server restarted over it) or that is older than its limit reads as `failed`, with no write in the request. The daily check keeps it.
- The file is read with `open_safe` and checked in one place (`cli_versions`: finite bounded numbers, N.N.N strings; anything else is None), so
  a planted fifo, a huge number or a NaN costs a figure, not the server. Written under `cli-versions.json.lock` (`cli_versions_edit`).
  The check resolves each binary once and records that path (`bin`) with the version it printed. A source gets 15 s in all and may redirect only
  within its own site; `--version` output is read up to 64 KB (`cli_out`'s `cap`).
- Update safety: the request resolves the program once and saves it with a reservation id (`update.id`, `exe`, `bin`); the worker
  (`coteam _cli_update <cli> <id>`) runs only if that reservation is still its own, and only that program, and its end is dropped if another
  took over. Its output is read by `capture` (the last 4 KB kept, the group killed at the limit, nothing waits on the pipe afterwards). The
  record's fields are validated where the file is read (`cli_update_clean`). A daily check that began before an update ended keeps the
  update's `installed`.
