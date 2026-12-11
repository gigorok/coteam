# AGENTS.md

coteam runs a team of coding agents (Claude Code or Codex sessions) with a lead agent, behind a
CLI and a local web page. See README.md for usage. This file is for agents changing coteam itself.

## Layout

- `coteam`: the CLI entry point (argparse `main()`), stdlib only (Python 3.9+). It imports the
  app from `coteam_lib/`, one module per layer, lower first: `core` (constants, the current team
  `core.TEAM`/`core.HOME`, name checks, team readers, safe writes), `settings`, `roster`,
  `messages` (queues, drain), `clis` (claude/codex command lines, event streams, session files),
  `turns` (run_turn, stop, shutdown, resume), `schedules`, `teams` (use_team, new team, templates,
  archive), `views` (members, usage), `server`. A module star-imports the layers below it; the few
  calls upward are function-local imports. The mutable globals (`ROOT`, `TEAM`, `HOME`, `CLAUDE_DIR`, `SELF`,
  `CODEX_DIR`) are read as `core.X` outside core.py: core exports none of them (`__all__`), since a star-imported copy goes stale after `use_team`.
- `index.html`: the page. Plain HTML with `app.css` and five classic scripts sharing one global scope,
  in load order: `app.js` (helpers, API, overview poll), `rail.js` (dashboard, teams list,
  the Teams tree, team header, routing), `chat.js`, `members.js` (the hire form and the CLI switch, the Activity and Artifacts pages),
  `settings.js` (team settings panel, new team page, app Settings page with the theme, Automations); the server serves them from its `STATIC` route.
  No build step, no dependencies, no requests outside this machine (no web fonts). Hash routes: `#/` dashboard, `#/teams`, `#/new`, `#/settings` (General),
  `#/settings/templates[/<name>|/+new]` (the list, a template's editor, a new one), `#/automations` (every team's automations from one `GET /api/schedules`, grouped by team, archived and missing teams' too with why they won't run; a New/Edit dialog, whose Team moves one; the team settings panel has none),
  `#/activity[/<id>]` (every team's journal, archived ones too; loaded on opening, not polled),
  `#/artifacts[/<id>]` (every team's `/api/files` and `/api/links`, loaded the same way, in a table with a preview panel that reads a text file's first lines from `/api/file`),
  `#/teams/<id>/<chat|settings|hire>[/<member>]` (the team view is the chat; the header's gear shows the settings and the
  tree's + Hire the hire form in its place). The window is an icon rail (`nav`), the Teams tree (`#tree`: folders, teams,
  each team's members; folded teams in localStorage `coteam.treefold`, only the open team expanded by default; a Favorites
  group on top holds the starred live teams, which show only there, as ordinary rows (a folder they leave empty keeps its
  heading, as a drop target; a starred team is reordered there only among those of its folder; the current team's row is marked
  `aria-current` on settings, the hire form, or a chat with its members folded away, and shows even in a folded folder; its right
  edge `#treesize` resizes it, width in localStorage `coteam.treew`; app.css's `--tree` shows less where the page would get under 700px) and the
  view, which uses the whole width. On a chat, `drawInsp()` (chat.js) moves the lead's status, background tasks, pins and
  team facts into the inspector `#insp` on the right (fold in localStorage `coteam.insp`; a member's `plan`, from `/api/members`, is drawn by `drawPlan`, as a section there or, shut, a line above the composer; the tree row's count is from the overview's `plan`) and back, so nothing is drawn twice (`drawFacts`, rail.js, draws the facts as labelled rows there).
  On a chat, ⌘F / Ctrl F (or the header's Search) searches the member's whole log through `/api/search` (chat.js); a hit jumps
  to its entry (`pickHit` matches `ts`, `from` and the full text, not the hashed `pinKey` pins use; `entryOf` loads older pages until it is there). Elsewhere ⌘F stays the browser's; in the Mac app, whose Find menu calls the page's `coteamFind()`, it does nothing there.
  A chat has one header line: the team header is hidden there (it shows for a missing or unreadable team, or, with Details
  shut, a spend warning, which it shows alone) and `drawPanel` moves its gear, Restore and archived note into `#conv-head`. The dashboard, teams list, tree and
  team header all draw from one poll of `/api/overview` (the dashboard's Next automations card also reads
  `/api/schedules`, when the dashboard opens and then once a minute); the chat keeps its own `/api/members`
  and `/api/log` polls (the first load is `?limit=200`, the last 200 log lines; a Show older button loads `?limit=200&before=<start>`; polls use `?after=<next>`, all by line number). Unread answers are remembered in the browser's localStorage.
  The tree's ‹ › and ⌘[ ⌘] are the browser's history, so only real navigation may add an entry: a rewrite or redirect uses
  `replaceState`/`location.replace`, and a chat has one URL, with its member. Anything that navigates (an @name chip too) sets the hash. Each entry's
  `history.state.from` is the page it was opened from (rail.js), so a `replaceState` on a page that reads it passes `history.state` on.
  The server reads them from disk on every request, so a page-only change needs a reload, not a restart.
  Settings > General also has two text sizes (localStorage `coteam.uisize`, `coteam.chatsize`; the head script sets them
  before paint): the interface size zooms `html` (`--z`; ⌘+ ⌘− ⌘0), chat text is `--chatfs`. The chat background there is one
  `.bg-*` class on `#log` (localStorage `coteam.chatbg`, set by chat.js as it loads). Zoom doesn't scale viewport
  units or media queries, so app.css uses `var(--vh)`/`var(--vw)` (not in grid tracks, where WebKit gets them wrong under zoom: use %),
  index.html scales the px widths of app.css's top-level @media rules, and JS divides screen px (`clientX`, rects,
  `innerHeight`) by `uiZoom()` before using them as CSS px.
- `lead.md`: the lead's role, copied into `roles/lead.md` when a team is created. Existing leads
  keep their copy, so prompt changes that must reach them go in `system_prompt()` instead.
- `templates/`: shipped team templates (same JSON as saved ones). `ship_templates` copies each into `$COTEAM_HOME/templates` once (names in `templates/.shipped`; one already there is kept), after which it is a plain template: editable, renamable, deletable, never brought back. A test loads every file, so keep them valid.
- `app/`: the Mac app. `main.swift` starts `coteam ui`, shows the page in a WKWebView (no whole-page find: its Find menu opens the chat's search), shows the page's toasts as native notifications (the `notify` script message handler; it replies false when macOS refuses, and the page draws its card, or, while hidden, asks again on its next poll) and runs `coteam shutdown` on quit; `build.sh` builds `Coteam.app` from it, `Info.plist` and `icon.png`. It supports only the current and previous macOS (minimum 26.4: WebKit's CSS zoom matches Chrome from there), so the page may use what that WebKit has. Try it with `COTEAM_HOME` and `COTEAM_APP_PORT` set: it replaces any `coteam ui` already on its port.
- `tests/`: end-to-end tests with fake CLIs. `fake_claude.py` and `fake_codex.py` record each call
  and print the same event shapes and session files as the real CLIs.

## Run and check

```sh
python3 -m unittest discover tests      # no tokens; about 80 s; the reference run; needs lsof (without it, tests skip)
python3 tests/par.py                    # the same tests, a process each, 8 at once (-j N): about 15 s
./coteam ui --port 7790                 # with COTEAM_HOME set to a scratch folder
```

- Always set `COTEAM_HOME` to a scratch folder when trying things; `~/coteam` holds the real teams.
  For no-token runs also set `COTEAM_CLAUDE`/`COTEAM_CODEX` to the fakes, and `CLAUDE_CONFIG_DIR`
  and `CODEX_HOME` to scratch folders.
- Never run `coteam ui` on the real `~/coteam` to test: startup restarts queued messages, so real
  members would start working.
- Page changes: `node --check` each changed `.js` file, then click through in headless Chrome via
  the DevTools protocol (`--remote-debugging-port`, `Runtime.evaluate`, `Input.dispatchKeyEvent`)
  and look at a screenshot. Check both light and dark mode for visual changes.
- `coteam shutdown` refuses to run when `COTEAM_MEMBER` is set (members' env). To try it as a member, use a scratch home and `env -u COTEAM_MEMBER`.
- A background process started with `&` in a script ignores SIGINT; send signals from Python with
  `preexec_fn` resetting SIGINT if you need to test Ctrl+C.
- Tests run git with no global or system config (set at the top of `tests/test_coteam.py`): a developer's global hooks cost ~0.2 s per commit. Wait with `wait_for`, not a fixed sleep; sleep only to check that nothing happens.
- Every new behaviour gets a test in `tests/test_coteam.py`. When a real CLI format matters,
  check it with one tiny real run (`--model haiku --no-session-persistence`) and make the fake match.

## How it works (don't break these)

- Members are turn-based: each message runs `claude -p --resume <id>` or `codex exec resume <id>`
  in the member's workdir, from a detached `_drain` process. A member is only a session id in
  `roster.json`, so nothing needs restoring after a reboot.
- A `claude -p` process stays alive after its first `result` while a background command runs, then answers again. Each new result is delivered when it arrives and marked in the log (`result` entry: first line, `to` = who it is for, `you` for the human; the chat never gets it, the dashboard feed's answers are the ones for `you`); the member stays busy and new messages wait until the process exits, so one session never has two processes.
- State is files, one writer each: `roster.json` under an flock (`edit_roster`), one queue and log
  per member, members write only their own `status/<name>.md`. No database.
- Teams: every team lives in `teams/<id>`, the same way; the root holds only what is global (templates, `limits.json`, `config.json`, `automations.json`,
  the `shutdown` marker, the pid and stage folders in `teams/`). No default team: team-scoped endpoints answer 400 without
  `team` (global ones like `/api/config`, `/api/overview`, `/api/templates` don't need it), the CLI takes `--team`, `$COTEAM_TEAM` or the only team. Never move a team folder or worktree (claude finds
  sessions by cwd).
- Every process gets `COTEAM_HOME` (the root) and `COTEAM_TEAM`; members stay in their team.
- Names: display names (`Web team`) map to ids (`web-team`) via `to_id`. Ids are used for
  folders, branches, logs and CLI args; the UI shows display names. Validate names with
  `to_id`/`check_name` before they touch a path.
- The HTTP server is single-threaded on purpose: each request switches the global team
  (`use_team`). Keep every request fast; long work belongs in drainers. Anything that waits on an
  external process needs a timeout.
- Settings live in each team's `team.json` (context in `shared.md`) and are read on every turn,
  so changes reach existing members from their next turn.
- Archived teams (`archived`, or `disbanded` from older code, in `team.json`) are read-only: `use_team` refuses them unless the caller passes `archived_ok`, which only GETs, `/api/overview` and restore do.
- The run lock (`locks/<name>.run`) is held by a drainer or `fire`. `busy()` looks with a shared lock, for an instant, so a
  drainer waits `PROBE_WAIT` before it takes "held" for an answer. A drainer records its CLI in `.pid` under the queue lock;
  `halt` reads `.pid` once and TERMs the drainer under that lock, so a CLI is either on record or never got its prompt.
- `coteam shutdown` writes a `shutdown` marker (time) in the root; a drainer kicked before it starts no turn and leaves the message queued. A team whose `roster.json` is unreadable is skipped by `resume`/`shutdown` and listed as unreadable by `/api/overview`.
- Sandbox blocks: a turn's failed tool result (Claude `is_error`, Codex non-zero exit or failed status; successful output may just quote the phrase) naming a blocked domain (`blocked_hosts`: Claude's `<sandbox_violations>`, Codex's `Network access to "X" was blocked`; wording seen in real runs, blocked writes aren't detected) is logged once per domain and turn as a `block` entry (`domain\ncommand`); `member_view` serves them as `blocks`, `/api/overview` the team's `allow_domains`. The page shows the notice, ⛔ badge and tree dot while the domain isn't allowed and not dismissed (Dismiss lives in localStorage); Allow/Undo only edit `allow_domains` through `/api/settings`.
- Background tasks: a turn's `background_tasks_changed` list goes to `logs/<name>.background.json`; a background Bash command (its tool result carries `backgroundTaskId`) gets an `id` and its output path (from the result text) there, and a Stop on the page. `/api/bgstop` (`stop_task`) TERMs only the CLI's descendants holding that exact file open for writing (ps + lsof), by their own process group, never the CLI; a daemon thread KILLs after 1 s what still writes that file (fresh lsof on the path) and is in a group or pid it TERMed, even if reparented (no sleeping in the request). The CLI sees the command fail and goes on; the TERM and the `[from coteam]` notice (first in the queue, only if a TERM landed) happen under the queue lock, so the drainer can't pop an older message in between. Monitors and subagents have no process of their own to find, so no Stop. A Bash row opens to its command (the call's `input.command`, matched by tool_use id) and `/api/bgtail` (`bg_tail`): the last 15 lines of at most 16 KB, escapes stripped, read only for a task id the running turn lists, at the path coteam derives the way Claude Code does (`realpath(CLAUDE_CODE_TMPDIR or /tmp)/claude-<uid>/<workdir slug>/<roster session id>/tasks/<id>.output`; the recorded path must equal it), walked below that prefix (resolved and opened once per server process) without following symlinks, a plain file with one link (members can write background.json). A subagent row shows its latest tool call (its events' `parent_tool_use_id`; a background one's via `task_started`'s `tool_use_id`).
- Whole-turn Stop (`stop`) and `shutdown` (`halt`) go through `stop_turn`: TERM to the CLI's group and to its descendants (ps walk; background commands sit in sessions of their own), by group when the turn leads it; later (1 s for Stop, 5 s for shutdown; `COTEAM_KILL_GRACE` overrides both, and the background-task Stop's, for tests only) KILL only what still has the same pid and `ps lstart` start time, even if reparented. The pid file holds the CLI's pid and start time (ps runs with `LC_ALL=C TZ=UTC`, so any shell reads the same; where ps can't give one at all (missing, or BusyBox without `-p`/`lstart`) turns run without a start time and Stop says it can't stop them, while halt TERMs them unchecked; if ps times out (5 s) or can't start the CLI is killed before it reads the prompt, the message goes back to the front of the queue, the error is logged (quietly) and the drainer ends (`SystemExit`, which drain's `except Exception` lets through), so the next send or `coteam resume` retries it); nothing is signalled unless ps still shows that pid with that start time (a stale pid file can't hit an unrelated process); if ps fails during shutdown, halt TERMs the CLI's group unchecked rather than orphan it. Stop checks the running turn and drops the queue under the queue lock, and only if the TERM reached the CLI, so a failed Stop drops nothing; then it sets `<name>.stopped` (run_file), which the drainer reads under the same lock before delivering a result or reporting the turn, so a CLI that finished before a missed TERM still gets its reply out; the page sends back the CLI pid it saw (`turn` in `/api/members`; `/api/stop` refuses none, `coteam stop` needn't send one), so a late Stop for a turn that already ended leaves the next one alone. The KILL thread starts right after the TERM, before the marker, the queue drop and the log line (written quietly), so none of them failing can skip the KILL.
- Report cards: an agent's `msg`/`reply` whose first lines are `Branch:`, `Commit:`, `Tests:`, `Screenshots:` (absolute
  paths, `, ` between) or `Not checked:`, with a Branch or Commit (hex) among them, shows those as a card (`reportOf`,
  chat.js). The test badge is green or red only for one unittest run or an "X passed, Y failed" summary, and green only if it mentions no other failure or error; anything unsure
  stays the member's text. A screenshot is a thumbnail only if `/api/file` serves it (upload or team file).
- Choices: `system_prompt()` tells members to ask the human with a fenced `choice` block, the contract with the page: one question per block, first non-empty line the question, then 2+ `- ` option lines, at most one ending in ` (recommended)` (always English). Only an agent's `msg`/`reply` entries get buttons (chat.js). The answer is a Reply: the option alone, or one `question: option` line per block; the page reads that back to mark what was picked.
- Reports: `system_prompt()` tells members to start a report of finished work with `Branch:`, `Commit:`, `Tests:`, `Screenshots:` (absolute paths, `, ` between) and `Not checked:` lines, only those that apply, in that order, then a blank line and free text; the labels are always English, plain text at the start of the line (no bullets or bold). The contract with the page's report card; it is agent text: untrusted, and any line may be missing.
- Attachments: `attach()` (messages.py) ends a message with `Attached files:` and one upload path per line, for the agent. `attached()` and `quoteParts()` (chat.js; the latter strips upload paths from reply previews) and `brief_message` (messages.py, the removed-from-queue line) parse that list to show files, not paths: change them all together.
- Search: `GET /api/search/<name>?q=` (`search_log`, team-scoped like `/api/log`) reads that member's whole log: case-insensitive substring (q trimmed, 2+ characters) in `msg`, `reply`, `error` and `event` entries, replying `{hits: [{ts, from, kind, text}], more}`, newest first, at most 50; `text` is the whole entry's, which the page matches the hit by (with `ts` and `from`).
- Drafts: Claude turns run with `--include-partial-messages`; a top-level `text_delta` (not a subagent's) is added to a draft that `run_turn` writes to `logs/<name>.draft.json` (`{text, ts}`; written whole through a tmp file and `replace_safe`, the first delta at once, then at most every `DRAFT_EVERY` (0.3 s)), and removes at the full `assistant` text, `message_start`/`message_stop`, a result and the turn's end; every draft write and unlink is best-effort (a folder planted at its path fails nothing). `/api/log` serves it as `draft`, read after its entries (the first load and the tail poll, not Show older: the page reads it there, and the chat shows it dimmed with "writing…"); `members()` still serves it as `draft` too, unused by the page (null unless the member is busy, the CLI's pid file exists (a crash-left draft can't show before the new turn clears it; the drainer unlinks it too), and the file, read at most 256 KiB (20000 characters of emoji, as json escapes them), is well-formed with a short `ts`; text capped at the last 20000 characters). Codex gives no deltas (`exec --json` has only the finished `agent_message`), so it has none. Real runs (claude 2.1.339, Dec 2026): the API sends sonnet's and opus's reply to a request that follows a tool result in one burst (first byte after the whole generation, all deltas in the same millisecond), so such an answer shows no draft; haiku, and a first reply without tools, stream.
- Terminal button: `POST /api/terminal` (`views.open_terminal`) opens the user's terminal app in an active member's folder; the page hides it for fired members and archived teams. The folder never reaches the launcher as a document or a command a member could shape: macOS runs `osascript` with the script fixed and the folder as an argv item (`cd -- <quoted form of item 1 of argv>`, so it can't inject AppleScript; the app is the `terminal` setting in `config.json` (Terminal, iTerm, Ghostty, Alacritty; unset = Auto: iTerm when `TERM_PROGRAM` is iTerm.app, else Terminal); Ghostty and Alacritty go through a fixed `/usr/bin/open -na <app> --args` argv with the folder as an item), Linux starts the first of `x-terminal-emulator`/`gnome-terminal`/`konsole`/`xfce4-terminal` with the folder as cwd (the setting is ignored there), by absolute path (`which` may return a relative one, which the cwd change would re-resolve in the member's folder). The server is single-threaded: a launcher that fails within the wait (2 s macOS, 0.5 s Linux) is an error; a slow macOS one (the first Automation permission prompt) goes on in a thread (`late_terminal`, killed after 120 s) and a failure there is appended to the member's log as an error entry.
- Schedules (automations) live in one store, `automations.json` in the root, a list of `{id, team, to, at, days, text, name?, paused?, last, kick?}` (ids unique across teams), every read-modify-write under `automations.json.lock` (`edit_schedules`); no team.json lock is taken with it, and the runner posts under it (store lock, then the member's queue lock; nothing takes them the other way). The first use migrates every team's old team.json `schedules` into it under that lock with one atomic write (ids, paused, last kept; an id clash gets a new id), so a crash migrates nothing and a second process finds the store; then each team.json's list is removed under its team lock, best effort (so a still-running old coteam stops sending; nothing else reads it). A schedule whose team is missing, archived or unreadable (`team.json` or `roster.json`) is skipped by the runner and kept (a fired member's marks today done); `/api/schedules` serves why as `error`. The endpoints aren't team-scoped: `GET /api/schedules` lists every team's (`?team=` filters; `next` carries the server's UTC offset; the page shows it in the browser's time), `/api/schedule-add` takes the automation's `team`, `-edit` (only the given keys change; the same `at`/`days` again doesn't mark today done) a `team` that moves it (checked with `to` against that team, archived refused; a move turns `kick` into `{team, who}`, so the retry for a message queued in the old team happens there), `-pause`, `-run` (send now through `post`, as a due run does; `last` stays; replies `to`, `started` and the automation's `team`) and `-rm` take only the id, as do the CLI's `schedule edit/pause/resume/run/rm` (no team needed). Resuming marks today done if its time has passed, so a run missed while paused isn't sent.
- What Artifacts lists is filtered at read time (what is recorded is unchanged): `DELIVERABLE_EXT` for files, `work_link` for URLs, both in `turns.py`.
- Plan: a member's checklist for the running turn, `plan: [{text, status}]` (`pending`/`in_progress`/`completed`; `[]` when none) on every member of `/api/members` and `/api/overview`. Claude: the member's own (not a subagent's) `TodoWrite` call, `activeForm` for the step in progress; run_turn sets `CLAUDE_CODE_ENABLE_TODO_TOOLS=1` and `CLAUDE_CODE_ENABLE_TASKS=0` (unless the environment has them; neither when it or the user's settings set `CLAUDE_CODE_TASK_LIST_ID`, since only the Task tools update that shared list), because Claude Code leaves the todo tools off on 5.5 models and newer and defaults to `TaskCreate`/`TaskUpdate`, which coteam doesn't read. Codex: the `todo_list` item (its `update_plan`), which carries only `completed`, so no step is `in_progress`. run_turn writes each list whole to `logs/<name>.plan.json` and removes it at the turn's start and end; it is served only while the member is busy with a CLI on record, read like the draft (capped, shape-checked). A file, not a log entry: only the latest list counts, and a long turn pushes older entries out of the overview's log tail.
- Token count: `out_tokens` on every member of `/api/members` and `/api/overview` is the output tokens the member's own messages have generated in the running turn (an int), or `null` when not working, before the model's first message, and for Codex. `claude_events` reads `message_start`, the deltas' length, `message_delta` (`usage.output_tokens`, cumulative for that message; `message_start`'s is a placeholder) and the CLI's `{"type":"system","subtype":"thinking_tokens","estimated_tokens_delta":N}` (its estimate while thinking is redacted, which streams no text; claude 2.1.153+). The open message is an estimate (that, or the thinking text's length where no such frame comes, plus about 4 characters a token for the rest) until its `message_delta`, so the number can step back a little. Thinking estimates between messages are ignored, and subagents' tokens aren't counted. run_turn writes `logs/<name>.tokens.json` (a bare int, throttled like the draft; `message_delta`'s at once) and removes it at the turn's start and end; served like the plan. Sonnet and opus can send a reply in one burst after a tool result (see Drafts), so the count may jump.
- Slash-command autocomplete reads only `logs/<name>.commands.json`, which each Claude turn saves from its init event; nothing is started to fetch it (a CLI run outside a turn would skip the team's sandbox), so a new member has none until its first turn.
- Plan limits: turns save the CLIs' rate-limit figures (Claude's `rate_limit_event`, Codex's `rate_limits` in the rollout) to `limits.json` in the root, account-wide; `/api/overview` serves them and the page shows them in a bottom status bar. Turns of any team write it at once, so each write stages in a tmp file of its own, and a failed save never fails the turn.
- MCP servers: the team setting `mcp` (unset = every server, as the CLI loads them; `none`; or names one per line) reaches Claude turns in the `--settings` JSON (one `--settings` with the sandbox's), names only, so no server definitions (secrets) go on the command line. Claude merges allowlists across settings scopes (a server the user's settings allow stays on), so an allowlist alone holds nothing: a choice sends `allowedMcpServers` (the chosen), `deniedMcpServers` (every other name `mcp_known` finds; a deny always wins) and `disableClaudeAiConnectors` (connectors can't be picked: names are letters, digits, `-`, `_`, what an allowlist takes), and `none` adds `--strict-mcp-config` (no MCP config loads, so no discovery or denylist; unless a managed `managed-mcp.json` exists, which makes Claude refuse strict: then the lists as for a choice). A config coteam can't read is logged in the member's log, not refused. A URL or command allow rule in the user's settings makes Claude skip name rules for that server type, so a chosen server can stay blocked. `mcp_known`/`GET /api/mcp` (`mcp_available`) read names and sources from the files the CLI reads (local/user scope in `.claude.json`, `.mcp.json` in the team's repo, folder and workdirs, connectors the CLI has met; plain files only; files under the root capped at 1 MiB, the CLI's own like `~/.claude.json` read whole), never definitions; servers from plugins or managed settings aren't seen. Codex turns ignore it.
- App-wide settings live in `$COTEAM_HOME/config.json` (`{cli: {on, path, model, effort}, terminal, awake, models: {cli: [id]}}`, only what the human set; the theme is in localStorage), read per use (a missing or unparsable file or a value of the wrong type reads as unset; a hand-edited unknown effort string passes and makes hire fail): `cli_bin` (env `COTEAM_CLAUDE`/`COTEAM_CODEX`, else the path, which must be absolute or a bare name (`good_path`: a relative one would resolve in the member's workdir), else the bare name), `cli_on` (the saved choice, else installed on the turns' PATH). Saves merge under a flock on `config.json.lock` (two servers can share a root). A CLI that is off (`cli_on`, saved or not installed) blocks new hires (not the lead, not members already on it); `hire` fills a missing model/effort from it, and `default` there means the CLI's own default, over the app's. The page's Settings (`#/settings`) edits it, field by field; Hire lists only the CLIs that are on and is disabled when none is. API: `GET`/`POST /api/config` (`app_config`/`save_config`), global. The file is in `sandbox_locked`: its path is a binary turns run.
- Keep awake: the `awake` setting (`off` unset, `agent`, `on`) is applied by `keep_awake` (views.py) from the server loop every 10 s and after `POST /api/config`: at most one child (`caffeinate -i -w <server pid>`; Linux `systemd-inhibit ... tail --pid=<server pid>`, in its own group), killed when not wanted and on exit. `agent` = any live team's member holds its run lock. `/api/overview` serves `awake: {mode, active, supported}`, shown and set by the status bar's Awake item (app.js `awakeItem`/`awakePanel`). Tests set `COTEAM_CAFFEINATE` to a fake; never run the real one there.
- Model names: `/api/models` `cli` (views.py `models()`) is built from `CLAUDE_MODELS`, a hand-kept alias table (update it on a
  release; `ANTHROPIC_DEFAULT_<ALIAS>_MODEL` from the shell or settings.json `env`, which wins, replaces an id), Codex's
  `models_cache.json`, and `models` in config.json. Nothing is read from members' turns. `default` is `default_model` (clis.py):
  what a turn without `--model` runs, so the app's new-hire default (written into the member) plays no part.
  Each entry also has `effort` (what a member with none set runs at; the app's new-hire effort plays no part either) and
  `efforts` (the levels the model takes), null if unknown. Claude (`claude_effort`): `CLAUDE_CODE_EFFORT_LEVEL` (it beats
  `--effort` too; `auto`/`unset` sends none, except under a cap), user settings `modelSettings.<model>.effortLevel`, `effortLevel` (ignored by 5.5 models, Fable 5.2 and
  newer), `CLAUDE_EFFORT` (hand-kept defaults), capped by `maxEffortLevel`. Codex: config.toml `model_reasoning_effort`,
  else the cached model's `default_reasoning_level`; `ultra` is left out of `efforts`.
- Templates live in `$COTEAM_HOME/templates/<id>.json` (global, not per team). API: `GET /api/templates`, `GET /api/template?name=X`, `POST /api/template-save` (from the team in use), `/api/template-put` (`put_template`: a whole template from the page, `old_name` is the one edited and renames it, without it a save only creates; a hand-written `repo`/`base` is checked as for a new team and kept as given, but a `base` without `repo` is kept unchecked (new_team checks it against the repo given then); `save_template` leaves out repo, base, folder and name; a member's CLI needn't be on here: `check_hire(here=False)`; the page runs all its template writes one after another (`tplWrite`), and an MCP name it refuses blocks Save) and `/api/template-delete`, and `POST /api/teams` takes `template` and `members` and answers `moved`: members on a CLI that is off or not installed, hired on claude with its defaults (`app_defaults`, in roster.py) when claude is on and installed; `new-team` prints them. Validate names with `to_id` like any path. Every write there (seeding, save, put, delete) holds `templates/.lock` (`templates_lock`); reads go through `open_safe` (`read_template`).
- Switching CLI (`set_cli` in roster.py; `coteam cli`, `POST /api/cli` with `name`, `cli`, optional `session`): a new session with the app's
  new-hire model and effort. It is saved while holding the member's run lock, so it refuses a working member and no turn
  starts half-switched. `session` is the opaque `session_token` the page's confirmation was for (`member_view` serves it
  as `session`: a hash of the roster's `gen`, new on each hire and switch, `hired_at` where there is none, and the session
  id); a stale one is refused ("nothing was switched"). `coteam cli` sends none, so it isn't checked.
- Spend: each turn appends to the team's `usage.jsonl`. Claude's `$` is the API list price
  (an estimate on a subscription); rows carry the session id, so a rehired name's new session isn't undercounted by the spend cap; Codex reports tokens only, so `usage_rows` prices them from `CODEX_PRICES` (API list prices, by hand); `estimate` on a row marks a guess (older row without cached tokens, or model taken from the roster: `price_model`, which `set_cli` keeps when a member leaves codex, else their current one) and the page shows `~$`.
- A reached spend cap gets +$20, +$50 and Settings buttons (`capActs`, rail.js) in Needs you and on the member's latest "spend cap reached" chat note with no turn after it while a message of theirs still waits (`paintCap`, chat.js, which finds the note by that prefix of `drain`'s event). +$N reads the overview again and saves only `cap_usd`: the higher of the cap and what is spent, plus N, or nothing if the team is no longer over; a reached token cap or an unreadable ledger leaves just Settings.
- Compacting: a member's `compacting` (ISO time Claude began compacting its context, else null) on `/api/members` and `/api/overview` makes the chat header say "compacting m:ss" instead of the working time (chat.js `drawState`), Details show "Compacting context… m:ss" with a moving bar (`drawAbout`, `#compact`; a still bar under reduced motion) and the tree row's tooltip say so; the clocks tick once a second (`ctime`). No percentage: Claude gives none.
- The team Settings form saves only the fields that differ from what it last filled (`was`, settings.js; `base` goes with a changed `repo`), so it doesn't undo a change made elsewhere.
- Spend history, the skills list and Codex's model list come from the CLIs' own output and files
  (`~/.claude/projects/*/<id>.jsonl` with `cost-state` records, `~/.codex/sessions/**/rollout-*-<id>.jsonl`
  with `token_count`). These formats are not public APIs: keep the readers tolerant and fall back
  quietly.

## Rules

- Security: the server accepts only `Host`/`Origin` of 127.0.0.1/localhost and JSON POSTs (forces
  a CORS preflight), so other web pages can't make members run code. Keep it that way.
- Agent output is untrusted: build page elements with `h()`/`el()` (text nodes only), never `innerHTML`.
- No browser `prompt()`/`confirm()`/`alert()`: they can be blocked silently. Use inline forms, the
  `<dialog>` element (see Archive), or a second-click confirmation (see Fire).
- Errors from user actions go through `guard()`; background polls use `poll()`, which never clears
  the error line.
- Firing or archiving never deletes work: `git worktree remove` without `--force`, branches kept,
  logs and files kept.
- The team's `sandbox` setting (off by default) is the same switch for both CLIs. Off: Claude as before, Codex with
  `--dangerously-bypass-approvals-and-sandbox`. On: Claude's own sandbox via `--settings` JSON (only the
  coteam commands that write the roster or start a receiver are excluded; permission rules give the file tools the same
  limits, WebFetch off); Codex a permission profile (`default_permissions`, domain allowlist through the network
  proxy). Both: no localhost (the server's API could switch the sandbox off), and `sandbox_locked` (settings, roster,
  spend, the CLIs' and git's config files) stays read-only inside writable folders. Codex's sandbox keeps a root named
  `.git` read-only, so a linked worktree gets its own git dir plus the shared `objects`, `refs` and `logs` as writable
  paths instead (hooks and config stay closed). Think like a member that wants out: anything that runs outside the
  sandbox (excluded coteam commands, the server, hooks) must never read config or run git a sandboxed member could
  have written; git dirs come from the roster's repo (`git_dirs`), never from the worktree's `.git` file.
  A member can plant symlinks, hard links or fifos in its team folder, so coteam's writes under the root go through
  `write_safe`/`open_safe`/`unlink_safe`/`dir_fd` (no symlink below the root, plain files only), never `write_text` or `open`.
  Reads of files members can write (roles, shared.md, logs, queues, pins, the JSON files in `logs/`) go through `read()` or
  `open_safe(p, "r"/"rb")` the same way; a bad file reads as a missing one, except with `read(strict=True)` (queue rewrites, pin edits,
  the spend cap), which raises where taking it as empty would lose data or lift a check.
  What members must not touch at all lives in `teams/` under the root (outside every team's folder): the pid
  files stop/halt/shutdown signal (`teams/.run-<team>/`, `run_file`), the files list `/api/file` serves (`files.json` there: a lock
  on one file in `logs/` loses to a member renaming `logs/` away) and hire's checkout before it is renamed into
  `worktrees/` (`teams/.stage-*`); `teams()` skips them (no roster).
- The one exception to stdlib only: `app/` is a small native Mac app in Swift (a Chrome `--app` window can't have its own Dock icon); no Xcode project, no packages.
- Keep it small: stdlib only, no new files unless needed, no options nobody asked for. A known
  limit gets a `# shortcut: <limit>, <when to upgrade>` comment.
- Never use `pkill`, `killall` or any pattern-based kill: real teams and servers run on this machine (a
  `pkill -f "coteam ui --port 7791"` can hit the human's server). Kill only pids you started and checked.
- Commit only when the human asks, one commit per feature, message says what and why.
