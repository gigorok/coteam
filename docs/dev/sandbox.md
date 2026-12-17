# The sandbox and what members can write

The `sandbox` team setting, the lists built from it (`settings.py`, `clis.py`), and reading or writing any file a member
can write. The rules that hold in every module are in AGENTS.md.

## The setting

- The team's `sandbox` setting (off by default) is the same switch for both CLIs. Off: Claude as before, Codex with
  `--dangerously-bypass-approvals-and-sandbox`.
- On: Claude's own sandbox via `--settings` JSON (only the coteam commands that write the roster or start a receiver are
  excluded; permission rules give the file tools the same limits, WebFetch off); Codex a permission profile
  (`default_permissions`, domain allowlist through the network proxy).
- Both: no localhost (the server's API could switch the sandbox off), and `sandbox_locked` (settings, roster, spend, the
  CLIs' and git's config files) stays read-only inside writable folders.
- Codex's sandbox keeps a root named `.git` read-only, so a linked worktree gets its own git dir plus the shared
  `objects`, `refs` and `logs` as writable paths instead (hooks and config stay closed).

## Files members can write

- Other member-writable values go to the page only type-checked (`bg_tasks()`, the one reader of background.json;
  `commands()`, `read_pins()`, a queue line's `id`/`ts`): `json.loads` takes NaN, which the browser's parser refuses.
- What members must not touch at all lives in `teams/` under the root (outside every team's folder): the pid files
  stop/halt/shutdown signal (`teams/.run-<team>/`, `run_file`), the files list `/api/file` serves (`files.json` there: a
  lock on one file in `logs/` loses to a member renaming `logs/` away) and hire's checkout before it is renamed into
  `worktrees/` (`teams/.stage-*`); `teams()` skips them (no roster).

## Blocks

- Sandbox blocks: a turn's failed tool result (Claude `is_error`, Codex non-zero exit or failed status; successful
  output may just quote the phrase) naming a blocked domain (`blocked_hosts`: Claude's `<sandbox_violations>`, Codex's
  `Network access to "X" was blocked`; wording seen in real runs, blocked writes aren't detected) is logged once per
  domain and turn as a `block` entry (`domain\ncommand`); `member_view` serves them as `blocks`, `/api/overview` the
  team's `allow_domains`.
- The page shows the notice, ⛔ badge and tree dot while the domain isn't allowed and not dismissed (Dismiss lives in
  localStorage); Allow/Undo only edit `allow_domains` through `/api/settings`.
