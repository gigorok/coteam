# Messages and turns

`messages.py` (the queue, who gets an answer), `turns.py` (a turn and its live files), `stop.py` (Stop and shutdown) and
`artifacts.py` (files and links). Topics have a file of their own, `topics.md`.

`run_turn` is one turn: `build_prompt` (the message and coteam's notes), `Turn.begin` (the last turn's live files go),
`start_cli` (the CLI, put on record before it gets the prompt), a method of `Turn` for each event, and `Turn.finish`.
`claude_events` and `codex_events` (clis.py) give an event as a kind and a value; `Turn.on_<kind>` takes it, so a new kind
needs its method. Stop, shutdown and the page count on the order of these steps and of the writes in them.

## Turns and answers

- A `claude -p` process stays alive after its first `result` while a background command runs, then answers again.
- Each new result is delivered when it arrives and marked in the log (`result` entry: first line, `to` = who it is for,
  `you` for the human; the chat never gets it, the dashboard feed's answers are the ones for `you`); the member stays
  busy and new messages wait until the process exits, so one session never has two processes.
- Who a turn's answer goes to is one rule, `reply_to` (messages.py), used by `tell_sender` and for the result mark's
  `to`: the sender of a `msg`; for a `reply` only this team's lead, so a report on work the lead gave in a reply reaches
  it.
- A turn fails when its CLI reports an error and no result with something to say follows, or it ends with no result.
  A result after the error that has any text (its own, or the turn's last message: Codex's result is always empty) means
  the CLI got over it, since Codex says a real failure with `turn.failed` or no `turn.completed`: the error is one
  `event` line, `an error before the answer: …`, and nothing else reacts to it. An error after a result is
  `a later result failed`, and the turn fails after its answer.
- The lead's turn on a member's reply, and a member's turn on another member's (or another team's) reply, send nothing.
- `running` on every member of `/api/overview` is the id of the turn whose CLI is on record (`""` for one the human
  didn't start), `null` with no CLI on record; `turn` on `/api/members` is its pid.

## The run lock

- The run lock (`locks/<name>.run`) is held by a drainer or `fire`. `busy()` looks with a shared lock, for an instant,
  so a drainer waits `PROBE_WAIT` before it takes "held" for an answer.
- A drainer records its CLI in `.pid` under the queue lock; `halt` reads `.pid` once and TERMs the drainer under that
  lock, so a CLI is either on record or never got its prompt.

## Messages to another team

- A message to another team (`coteam --team B say`, a member whose `COTEAM_TEAM` isn't B): `send` records
  `{to, team, from, topic}` in `teams/.run-B/<queue id>.from` (members can't write there) and queues it from `name@A`,
  which is no member of B; `tell_sender` routes the answer into A from `name@B` by that record only, never by the queue
  line, which a member could forge to reach another team.
- The record serves only member `to` and is removed once its turn ends or the message is dropped (queue Remove, Stop),
  since members can read the id and queue it again. It starts unless the sender's team is sandboxed (a sandboxed turn
  can't write another team anyway).

## Attachments

- Attachments: `attach()` (messages.py) ends a message with `Attached files:` and one upload path per line, for the
  agent.
- `attached()` and `quoteParts()` (chat.js; the latter strips upload paths from reply previews) and `brief_message`
  (messages.py, the removed-from-queue line) parse that list to show files, not paths: change them all together.

## Stop and shutdown

- Whole-turn Stop (`stop`) and `shutdown` (`halt`) go through `stop_turn`: TERM to the CLI's group and to its
  descendants (ps walk; background commands sit in sessions of their own), by group when the turn leads it; later (1 s
  for Stop, 5 s for shutdown; `COTEAM_KILL_GRACE` overrides both, and the background-task Stop's, for tests only) KILL
  only what still has the same pid and `ps lstart` start time, even if reparented.
- The pid file holds the CLI's pid and start time (ps runs with `LC_ALL=C TZ=UTC`, so any shell reads the same; where ps
  can't give one at all (missing, or BusyBox without `-p`/`lstart`) turns run without a start time and Stop says it
  can't stop them, while halt TERMs them unchecked; if ps times out (5 s) or can't start the CLI is killed before it
  reads the prompt, the message goes back to the front of the queue, the error is logged (quietly) and the drainer ends
  (`SystemExit`, which drain's `except Exception` lets through), so the next send or `coteam resume` retries it);
  nothing is signalled unless ps still shows that pid with that start time (a stale pid file can't hit an unrelated
  process); if ps fails during shutdown, halt TERMs the CLI's group unchecked rather than orphan it.
- Stop checks the running turn, reads and sorts the queue before the TERM (a line too deeply nested to parse is a
  damaged one, as for `pop`; an unreadable queue never blocks Stop: it is left alone and the error reported after) and
  drops, under the queue lock and only if the TERM reached the CLI (so a failed Stop drops nothing), the queued messages
  of the running turn's topic (no topic is one of its own; the others keep waiting and run next; the topic is the one
  `turn_topic` works out from `teams/.run-<team>/<name>.topic`, written by `start_cli` with the pid file, and the member's
  moves: where a pick or the human's move has put the turn); then it sets `<name>.stopped` (run_file), which the drainer
  reads under the same lock before delivering a result or reporting the turn, so a CLI that finished before a missed
  TERM still gets its reply out; the page sends back the CLI pid it saw (`turn` in `/api/members`; `/api/stop` refuses
  none, `coteam stop` needn't send one), so a late Stop for a turn that already ended leaves the next one alone.
- The KILL thread starts right after the TERM, before the marker, the queue drop and the log line (written quietly), so
  none of them failing can skip the KILL.
- `coteam shutdown` writes a `shutdown` marker (time) in the root; a drainer kicked before it starts no turn and leaves
  the message queued.
- A team whose `roster.json` is unreadable is skipped by `resume`/`shutdown` and listed as unreadable by
  `/api/overview`.

## Background tasks

- Background tasks: a turn's `background_tasks_changed` list goes to `logs/<name>.background.json`; a background Bash
  command (its tool result carries `backgroundTaskId`) gets an `id` and its output path (from the result text) there,
  and a Stop on the page.
- `/api/bgstop` (`stop_task`) TERMs only the CLI's descendants holding that exact file open for writing (ps + lsof), by
  their own process group, never the CLI; a daemon thread KILLs after 1 s what still writes that file (fresh lsof on the
  path) and is in a group or pid it TERMed, even if reparented (no sleeping in the request).
- The CLI sees the command fail and goes on; the TERM and the `[from coteam]` notice (first in the queue, only if a TERM
  landed) happen under the queue lock, so the drainer can't pop an older message in between. Monitors and subagents have
  no process of their own to find, so no Stop.
- A Bash row opens to its command (the call's `input.command`, matched by tool_use id) and `/api/bgtail` (`bg_tail`):
  the last 15 lines of at most 16 KB, escapes stripped, read only for a task id the running turn lists, at the path
  coteam derives the way Claude Code does (`realpath(CLAUDE_CODE_TMPDIR or /tmp)/claude-<uid>/<workdir slug>/<roster
  session id>/tasks/<id>.output`; the recorded path must equal it), walked below that prefix (resolved and opened once
  per server process) without following symlinks, a plain file with one link (members can write background.json).
- A subagent row shows its latest tool call (its events' `parent_tool_use_id`; a background one's via `task_started`'s
  `tool_use_id`).

## Drafts

- Drafts: Claude turns run with `--include-partial-messages`; a top-level `text_delta` (not a subagent's) is added to a
  draft that the turn (`on_draft`) writes to `logs/<name>.draft.json` (`{text, ts}`, plus the turn's `topic` and `turn`, which the
  API doesn't serve (the draft is shown in the topic its turn is in now); written whole through a tmp file and
  `replace_safe`, the first delta at once, then at most every `DRAFT_EVERY` (0.3 s)), and removes at the full
  `assistant` text, `message_start`/`message_stop`, a result and the turn's end; every draft write and unlink is
  best-effort (a folder planted at its path fails nothing).
- `/api/log` serves it as `draft`, read after its entries (the first load and the tail poll, not Show older: the page
  reads it there, and the chat shows it dimmed with "writing…"); `members()` still serves it as `draft` too, unused by
  the page (null unless the member is busy, the CLI's pid file exists (a crash-left draft can't show before the new turn
  clears it; the drainer unlinks it too), and the file, read at most 256 KiB (20000 characters of emoji, as json escapes
  them), is well-formed with a short `ts`; text capped at the last 20000 characters).
- Codex gives no deltas (`exec --json` has only the finished `agent_message`), so it has none. Real runs (claude
  2.1.339, Dec 2026): the API sends sonnet's and opus's reply to a request that follows a tool result in one burst
  (first byte after the whole generation, all deltas in the same millisecond), so such an answer shows no draft; haiku,
  and a first reply without tools, stream.

## Plan

- Plan: a member's checklist for the running turn, `plan: [{text, status}]` (`pending`/`in_progress`/`completed`; `[]`
  when none) on every member of `/api/members` and `/api/overview`.
- Claude: the member's own (not a subagent's) `TodoWrite` call, `activeForm` for the step in progress; run_turn sets
  `CLAUDE_CODE_ENABLE_TODO_TOOLS=1` and `CLAUDE_CODE_ENABLE_TASKS=0` (unless the environment has them; neither when it
  or the user's settings set `CLAUDE_CODE_TASK_LIST_ID`, since only the Task tools update that shared list), because
  Claude Code leaves the todo tools off on 5.5 models and newer and defaults to `TaskCreate`/`TaskUpdate`, which coteam
  doesn't read.
- Codex: the `todo_list` item (its `update_plan`), which carries only `completed`, so no step is `in_progress`. The turn
  writes each list whole to `logs/<name>.plan.json` and removes it at the turn's start and end; it is served only while
  the member is busy with a CLI on record, read like the draft (capped, shape-checked).
- A file, not a log entry: only the latest list counts, and a long turn pushes older entries out of the overview's log
  tail.

## Token count

- Token count: `out_tokens` on every member of `/api/members` and `/api/overview` is the output tokens the member's own
  messages have generated in the running turn (an int), or `null` when not working, before the model's first message,
  and for Codex.
- `claude_events` reads `message_start`, the deltas' length, `message_delta` (`usage.output_tokens`, cumulative for that
  message; `message_start`'s is a placeholder) and the CLI's
  `{"type":"system","subtype":"thinking_tokens","estimated_tokens_delta":N}` (its estimate while thinking is redacted,
  which streams no text; claude 2.1.153+).
- The open message is an estimate (that, or the thinking text's length where no such frame comes, plus about 4
  characters a token for the rest) until its `message_delta`, so the number can step back a little.
- Thinking estimates between messages are ignored, and subagents' tokens aren't counted. The turn writes
  `logs/<name>.tokens.json` (a bare int, throttled like the draft; `message_delta`'s at once) and removes it at the
  turn's start and end; served like the plan. Sonnet and opus can send a reply in one burst after a tool result (see
  Drafts), so the count may jump.

## Compaction

- Compaction: `compacting` on every member of `/api/members` and `/api/overview` is the ISO time the running turn's
  compaction began, or `null` (not working, no CLI on record, Codex).
- The CLI marks both ends (real run, claude 2.1.x, Dec 2026, `/compact` and, by the same events, an automatic one):
  `{"type":"system","subtype":"status","status":"compacting"}` at the start,
  `{"subtype":"status","status":null,"compact_result":"success"}` when it ends, then `compact_boundary`; it gives no
  progress.
- `claude_events` yields `compacting` for every status event (True for "compacting", False for any other, a bare
  `{status: null}` too), the turn writes `logs/<name>.compacting.json` (a JSON time string) at the start, removes it
  at the end event, at `compact_boundary`, and at the turn's start and end; `compacting()` (views.py) shape-checks it
  like `out_tokens`, and only a time as `now()` writes it (a real date) counts.

## Artifacts

- What Artifacts lists is filtered at read time (what is recorded is unchanged): `DELIVERABLE_EXT` for files,
  `work_link` for URLs, both in `artifacts.py`.
