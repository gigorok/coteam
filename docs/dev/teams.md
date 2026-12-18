# Teams and templates

`teams.py`: making, archiving and restoring a team, and the templates.

- The root holds only what is global (templates, `limits.json`, `config.json`, `automations.json`, the `shutdown`
  marker, the pid and stage folders in `teams/`).
- No default team: team-scoped endpoints answer 400 without `team` (global ones like `/api/config`, `/api/overview`,
  `/api/templates` don't need it), the CLI takes `--team`, `$COTEAM_TEAM` or the only team (the personal assistant
  counts only when there is no other; `coteam teams` lists it last, marked).
- The team `assistant` is one member, its lead: `hire()` refuses any other (`new_team` before it makes anything), and
  `save_template` refuses it. Members it already has work on and can be fired.
- The assistant's Turn off is `archive()` and Turn on is `restore()`, with one difference: `archive()` marks its
  `team.json` `turned_off` (`keeps_lead()`), and `restore()` then turns the fired lead's roster entry active again (the
  same `session_id`, `started`, model, effort, `gen`; `fired_at` goes) instead of hiring a new one, so its next turn
  resumes the conversation, Claude's or Codex's. `fire()` clears neither the session nor the entry. An assistant
  archived before the mark has none: it gets a new lead, as every team does. A message to it while off is refused as
  to any archived team (`team assistant is archived`), whose words Telegram and Talk read.
  Its lead's queue is kept too (`archive()` passes `keep_queue` to `fire()` for the lead only; `drain()` and its kick of other members skip a fired member; `resume()` skips archived teams, so nothing runs
  while it is off) and `restore()` kicks the lead's drainer, so what was waiting runs after Turn on (a failed kick is only logged: Turn on still succeeds). The overview's
  team entry has `turned_off: true` while it is off with the mark (the page words Turn on by it).
- Archived teams (`archived`, or `disbanded` from older code, in `team.json`) are read-only: `use_team` refuses them
  unless the caller passes `archived_ok`, which only GETs, `/api/overview` and restore do.
- A team whose `roster.json` is unreadable is skipped by `resume`/`shutdown` and listed as unreadable by
  `/api/overview`.

## Templates

- `templates/`: shipped team templates (same JSON as saved ones). `ship_templates` copies each into
  `$COTEAM_HOME/templates` once (names in `templates/.shipped`; one already there is kept), after which it is a plain
  template: editable, renamable, deletable, never brought back. A test loads every file, so keep them valid.
- Templates live in `$COTEAM_HOME/templates/<id>.json` (global, not per team).
- API: `GET /api/templates`, `GET /api/template?name=X`, `POST /api/template-save` (from the team in use),
  `/api/template-put` (`put_template`: a whole template from the page, `old_name` is the one edited and renames it,
  without it a save only creates; a hand-written `repo`/`base` is checked as for a new team and kept as given, but a
  `base` without `repo` is kept unchecked (new_team checks it against the repo given then); `save_template` leaves out
  repo, base, folder and name; a member's CLI needn't be on here: `check_hire(here=False)`; the page runs all its
  template writes one after another (`tplWrite`), and an MCP name it refuses blocks Save) and `/api/template-delete`,
  and `POST /api/teams` takes `template` and `members` and answers `moved`: members on a CLI that is off or not
  installed, hired on claude with its defaults (`app_defaults`, in roster.py) when claude is on and installed;
  `new-team` prints them.
- Validate names with `to_id` like any path. Every write there (seeding, save, put, delete) holds `templates/.lock`
  (`templates_lock`); reads go through `open_safe` (`read_template`).
