# AGENTS.md

coteam runs a team of coding agents (Claude Code, Codex or Antigravity sessions) with a lead agent, behind a
CLI and a local web page. See README.md for usage. This file is for agents changing coteam itself:
the rules, the map and what holds everywhere. **Before you change an area, read its file in `docs/dev/`.**

## Map

| Before you touch | Read `docs/dev/` |
|---|---|
| `messages.py`, `turns.py`, `stop.py`, `artifacts.py`: queues, a turn, Stop, shutdown, background tasks, drafts, plan, tokens | `turns.md` |
| Labels (topics in code): filing, counts, moves, the filter row, the composer's label, Edit labels (`topics.py`, `turns.py`, `logs.py`'s `read_log`, `topics.js`) | `topics.md` |
| `clis.py` (Claude, Codex, agy), MCP servers, the models list, switching a member's CLI | `clis.md` |
| `usage.py`: tokens, the daily limit, plan limits | `spend.md` |
| The sandbox; reading or writing a file members can write | `sandbox.md` |
| `teams.py`, templates | `teams.md` |
| `appconfig.py`: app settings, the team settings form, Terminal button, Keep awake | `settings.md` |
| `schedules.py`, the Automations page | `schedules.md` |
| `index.html`, `app.css`, any page script: routes, the tree, history, zoom, CSP | `page.md` |
| The chat: `chat.js`, `md.js`, `composer.js`, `search.js` | `chat.md` |
| The Live page | `live.md` |
| `plugins.py`, `plugin_run.py`, `plugin_turn.py`, `watch.py`, `plugins/`, the page's `coteam` object, `via` | `plugins.md`, then the plugin's README.md |
| `plugins/talk/`, the team `assistant`, `/api/say`, the notes a turn's prompt gets, look-only turns and the commands they may run (`coteam`) | `talk.md` |
| `app/` (the Mac app) | `mac-app.md` |
| `tests/`, the fake CLIs | `tests.md` |

- `coteam`: the CLI entry point (argparse `main()`), stdlib only (Python 3.9+). It imports the
  app from `coteam_lib/`, one module per layer, lower first: `core` (constants, the current team
  `core.TEAM`/`core.HOME`, name checks, team readers, safe writes and locks), `settings`, `roster`, `topics`
  (ids, tags, moves), `messages` (queues, replies), `plugins` (manifests, `plugins.json`), `plugin_run` (their
  programs, `run_group`), `plugin_turn` (what a turn and the feed use), `clis` (claude/codex/agy command lines, event
  streams, session files), `usage` (the spend ledger), `artifacts` (files and links), `stop` (Stop, shutdown,
  resume), `turns` (run_turn, Turn, drain), `schedules`, `teams` (use_team, new team, templates, archive), `appconfig`
  (app settings, Keep awake), `logs` (a member's log for the page, pins), `views` (members, overview, Live),
  `server`. A module star-imports the layers below it; the few
  calls upward are function-local imports. The mutable globals (`ROOT`, `TEAM`, `HOME`, `CLAUDE_DIR`, `SELF`,
  `CODEX_DIR`) are read as `core.X` outside core.py: core exports none of them (`__all__`), since a star-imported copy goes stale after `use_team`.
- `index.html`: the page. Plain HTML with `app.css` and classic scripts sharing one global scope: `app.js`, `rail.js`, `md.js`,
  `chat.js`, `search.js`, `composer.js`, `topics.js`, `members.js`, `settings.js`. No build step, no dependencies, no requests outside this machine (no web fonts).
- `lead.md`: the lead's role, copied into `roles/lead.md` when a team is created. Existing leads
  keep their copy, so prompt changes that must reach them go in `system_prompt()` instead.
- `templates/`: shipped team templates. A test loads every file, so keep them valid.

## Run and check

```sh
python3 tests/par.py                    # no tokens; every test, a process each, 12 at once (-j N): 60-90 s on a 14-core Mac
python3 tests/par.py -k <pattern>       # only tests whose id contains <pattern> (or matches it, with *); repeatable: use while working
python3 -m unittest discover tests      # the same in one process, about 9 min on a busy Mac; the reference run; needs lsof (without it, tests skip)
./coteam ui --port 7790                 # with COTEAM_HOME set to a scratch folder
```

- While working, run the tests near the change; the full run once, before the report.
- Always set `COTEAM_HOME` to a scratch folder when trying things; `~/coteam` holds the real teams.
  For no-token runs also set `COTEAM_CLAUDE`/`COTEAM_CODEX`/`COTEAM_AGY` to the fakes, and `CLAUDE_CONFIG_DIR`
  and `CODEX_HOME` to scratch folders.
- Never run `coteam ui` on the real `~/coteam` to test: startup restarts queued messages, so real
  members would start working.
- Page changes: `node --check` each changed `.js` file, then click through in headless Chrome via
  the DevTools protocol (`--remote-debugging-port`, `Runtime.evaluate`, `Input.dispatchKeyEvent`)
  and look at a screenshot. Check both light and dark mode for visual changes.
- Every new behaviour gets a test in its area's `tests/test_<area>.py`, with fakes: never the real CLIs, whisper-cli, `caffeinate` or Telegram.

## What holds everywhere (don't break these)

- Members are turn-based: each message runs `claude -p --resume <id>`, `codex exec resume <id>` or `agy -p --conversation <id>`
  in the member's workdir, from a detached `_drain` process. A member is only a session id in
  `roster.json`, so nothing needs restoring after a reboot.
- State is files, one writer each: `roster.json` under an flock (`edit_roster`), one queue and log
  per member, members write only their own `status/<name>.md`. No database.
- Locks are taken in one order, never the other way: the automations store, topics, a member's queue, its moves. A
  `team.json` lock is taken with the store's only by the store's first use (`drop_legacy`), store first. The run lock
  (`locks/<name>.run`) is what keeps one session from having two processes.
- Before a running turn is signalled, its recorded pid's start time is checked (`stop_turn`; the rare exceptions are in `turns.md`). A child
  its own parent still holds (a plugin's program) is ended by its group, without that check.
- What agents write and the page reads (report lines, `choice` blocks, `Attached files:`, `Needs you:`) is a contract: the prompt,
  the server and the page change together.
- Extras (plugins, feeds, drafts, limits) are best effort, with bounded waits (a feed's lock: 1 s): they never fail a turn. Secrets never
  go on a command line or into an error text.
- Teams: every team lives in `teams/<id>`, the same way; the root holds only what is global. No default team. Never move a
  team folder or worktree (claude finds sessions by cwd).
- Every process gets `COTEAM_HOME` (the root) and `COTEAM_TEAM`; members stay in their team.
- Names: display names (`Web team`) map to ids (`web-team`) via `to_id`. Ids are used for
  folders, branches, logs and CLI args; the UI shows display names. Validate names with
  `to_id`/`check_name` before they touch a path.
- The HTTP server is single-threaded on purpose: each request switches the global team
  (`use_team`). Keep every request fast; long work belongs in drainers (a plugin's program answers from a thread, `aside`). Anything that waits on an
  external process needs a timeout.
- Settings live in each team's `team.json` (context in `shared.md`) and are read on every turn,
  so changes reach existing members from their next turn.
- Archived teams are read-only: `use_team` refuses them unless the caller passes `archived_ok`, which only GETs and restore do.

## Rules

- Security: the server accepts only `Host`/`Origin` of 127.0.0.1/localhost and JSON POSTs (forces
  a CORS preflight), so other web pages can't make members run code. Keep it that way.
- Agent output is untrusted: build page elements with `h()`/`el()` (text nodes only), never `innerHTML`.
  A new outside resource needs the narrowest added source in `PAGE_CSP` (server.py).
- No browser `prompt()`/`confirm()`/`alert()`: they can be blocked silently. Use inline forms, the
  `<dialog>` element (see Archive), or a second-click confirmation (see Fire).
- Errors from user actions go through `guard()`; background polls use `poll()`, which never clears
  the error line.
- Firing or archiving never deletes work: `git worktree remove` without `--force`, branches kept,
  logs and files kept.
- The sandbox: think like a member that wants out: anything that runs outside the sandbox (excluded coteam commands, the
  server, hooks) must never read config or run git a sandboxed member could have written; git dirs come from the
  roster's repo (`git_dirs`), never from the worktree's `.git` file. No localhost inside it, for either CLI: the server's API
  could switch the sandbox off.
- A member can plant symlinks, hard links or fifos in its team folder, so coteam's writes under the root go through
  `write_safe`/`open_safe`/`unlink_safe`/`dir_fd` (no symlink below the root, plain files only), never `write_text` or `open`.
  Reads of files members can write (roles, shared.md, logs, queues, pins, the JSON files in `logs/`) go through `read()` or
  `open_safe(p, "r"/"rb")` the same way; a bad file reads as a missing one, except with `read(strict=True)` (queue rewrites, pin edits,
  the spend cap), which raises where taking it as empty would lose data or lift a check.
  A line of a member's log is parsed with `log_entry` (core), never bare `json.loads`: coteam's lines are flat, so one with a
  nested value (or too deep to parse), NaN or an infinity is a damaged line, skipped like any other.
- What members must not touch at all lives in `teams/` under the root, outside every team's folder (`docs/dev/sandbox.md`).
- Never change the real `~/coteam` by hand (your own worktree and status file aside), nor run changed code against it.
- Keep it small: stdlib only, no new files unless needed, no options nobody asked for. A known
  limit gets a `# shortcut: <limit>, <when to upgrade>` comment.
- Never use `pkill`, `killall` or any pattern-based kill: real teams and servers run on this machine (a
  `pkill -f "coteam ui --port 7791"` can hit the human's server). Kill only pids you started and checked.
- Commit only when the human asks, one commit per feature, message says what and why.
- A feature's details are written once, in its `docs/dev` file, not here: a test keeps this file under 12 KB.
