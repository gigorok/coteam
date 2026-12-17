# Live

`live` and `log_turns` in `views.py`; `#/live` in `members.js`.

- Live page: `GET /api/live?since=<epoch seconds, or minutes back; default
  60>` (`live`, views.py, global) answers `{since, now, teams: [{id, name, archived?, unreadable?, members: [{name,
  display, fired?, turns}]}], messages: [{from, from_team?, to, team, t}]}`, worked out on read from the tail of each
  member's log; nothing is recorded for it.
- A turn is `{start, end, outcome, from, text}` (`log_turns`): an incoming line starts it (in logs from before the
  `incoming` mark: a `reply`, or a `msg` not from the member; a message to itself merges into the turn before), `end` is
  its last own line, null while the member is working (busy with a CLI on record: the drainer stays busy a while after a
  turn); `outcome` is `done` (a `result` mark, or a `/compact`'s event), `failed` (the turn failed, `drain`'s line for a
  crash included, or something after its answer did), `stopped`, else null (running, an empty answer, an old log, a crash).
- How a turn ended is the `outcome` of coteam's log line, written where the line is (`Turn`, `drain`, `stop`, `halt`):
  `failed`, `failed-after` (after the answer: the turn isn't closed), `stopped`, `requeued`, `compacted`. `line_outcome`
  (views.py) reads it; a line without one (older logs) is read by its words, and an unknown value counts as none.
- `start`, `from` and `text` are null when the incoming line is further back than the tail. A turn also has
  `to_you: true` where a `result` mark is for the human (a turn on a member's reply answers the human too, unless it is
  the lead's reply to a member, which `from` can't tell).
- A message is a turn started by a member's line (`team` is the receiver's; `from_team` is set only when the sender is
  in another team, where the turn's own `from` is `name@team`, and that team may have no lane: archived and quiet), `t`
  when it was sent (the incoming line's `sent`, the queue line's `ts`; the turn's start on lines without it), and only
  if that is in the window; queued ones don't show.
- A `requeued` line drops the turn (the retry logs it again). The stop lines are logged under the queue lock, so they
  can't land in the next turn.

## The page

- `#/live` (members.js: a lane per member for the last hour from `/api/live`, polled every 3 s while open, with faint
  arrows for messages (hovering a lane, or keyboard focus in it, shows that member's in full and marks the other ends;
  the last one used, pointer or keys, wins); between the name and the lane, a Now column says in two lines what each is
  on (`lvNow`, members.js, from the overview and the turns; the bars carry no text); who needs you, is blocked, failed
  or queued now comes from the overview. A team shows only the members working or stuck, the rest in one `N idle` row
  (click shows them), one with an answer for you shows too, All members shows everyone; a Team select takes one team or
  a folder of the tree; a line of counts (`3 need you · 9 blocked`) filters the lanes on click; all of it lasts until a
  reload. The filters and counts, the time axis and the team heading are sticky (app.js keeps their height in `--pin`).
  An open card follows the polls, so a turn that ended loses Stop; a note says the data is stale after about 10 s
  without an answer; a finished turn whose answer went to you (`to_you`) has a blue right edge; a bar opens a card with
  Open chat and, while it runs, its output tokens and Stop).
