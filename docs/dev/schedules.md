# Automations

`schedules.py`, and `#/automations` in `settings.js`.

- Schedules (automations) live in one store, `automations.json` in the root, a list of `{id, team, to, at, days, text,
  name?, topic?, paused?, last,
  kick?}` (ids unique across teams), every read-modify-write under `automations.json.lock` (`edit_schedules`); a
  team.json lock is taken with it only by the first use (below; store lock first, then each team's), and the runner posts
  under it (store lock, then topics, then the member's queue lock; nothing takes them the other way).
- The first use migrates every team's old team.json `schedules` into it under that lock with one atomic write (ids,
  paused, last kept; an id clash gets a new id), so a crash migrates nothing and a second process finds the store; then
  each team.json's list is removed under its team lock, best effort (so a still-running old coteam stops sending;
  nothing else reads it).
- A schedule whose team is missing, archived or unreadable (`team.json` or `roster.json`) is skipped by the runner and
  kept (a fired member's marks today done); `/api/schedules` serves why as `error`.
- The endpoints aren't team-scoped: `GET /api/schedules` lists every team's (`?team=` filters; `next` carries the
  server's UTC offset; the page shows it in the browser's time), `/api/schedule-add` takes the automation's `team`,
  `-edit` (only the given keys change; the same `at`/`days` again doesn't mark today done) a `team` that moves it
  (checked with `to` against that team, archived refused; a move turns `kick` into `{team, who}`, so the retry for a
  message queued in the old team happens there), `-pause`, `-run` (send now through `post`, as a due run does; `last`
  stays; replies `to`, `started` and the automation's `team`) and `-rm` take only the id, as do the CLI's
  `schedule edit/pause/resume/run/rm` (no team needed).
- Resuming marks today done if its time has passed, so a run missed while paused isn't sent.
- `topic` is the id of a topic of `to`'s chat (see `topics.md`) that runs, due or Run now, are sent into, reopening a
  closed one (`post` validates, reopens and queues under the topic lock, and closes it again if queuing failed); add and
  edit take it (edit: null or "" clears it; CLI `--topic`) and refuse one that isn't in that chat, so moving `to` or
  `team` needs a new one or none.
- `GET /api/schedules` always has `topic` (null for none). A topic that is missing or unreadable at run time is an
  `error` like a broken team: kept, not sent. A new topic for an automation is made with `POST /api/topic` first;
  automations only take an id.

## The page

- `#/automations` (every team's automations from one `GET /api/schedules`, grouped by team, archived and missing teams'
  too with why they won't run; a New/Edit dialog, whose Team moves one and whose Topic picks one of the member's chat or
  makes one (names from each team's `/api/members`, the list shows them too); the team settings panel has none).
