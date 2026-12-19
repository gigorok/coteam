# Settings

The app-wide settings (`appconfig.py`, `#/settings`), the team's settings form, the assistant's tab, the Terminal button and
Keep awake.

## App-wide settings

- App-wide settings live in `$COTEAM_HOME/config.json` (`{cli: {on, path, model, effort}, terminal, awake, models: {cli:
  [id]}}`, only what the human set (an older file's `whisper` and `silero` are ignored, and the first save drops them);
  the theme is in localStorage), read per use (a missing or unparsable file or a value of the wrong type reads as unset;
  a hand-edited unknown effort string passes and makes hire fail): `cli_bin` (env `COTEAM_CLAUDE`/`COTEAM_CODEX`, else
  the path, which must be absolute or a bare name (`good_path`: a relative one would resolve in the member's workdir),
  else the bare name), `cli_on` (the saved choice, else installed on the turns' PATH).
- Saves merge under a flock on `config.json.lock` (two servers can share a root). A CLI that is off (`cli_on`, saved or
  not installed) blocks new hires (not the lead, not members already on it); `hire` fills a missing model/effort from
  it, and `default` there means the CLI's own default, over the app's.
- The page's Settings (`#/settings`) edits it, field by field, a row per CLI in `CLI_NAMES` (members.js: Claude, Codex,
  Antigravity); Hire and a member's CLI switch list only the CLIs that are on (agy only when `cfg.agy.on`: it has no
  "unset means on"), Hire is disabled when none is. The server's refusal of agy in a sandboxed team (`AGY_SANDBOX`) shows as it
  is, on the error line. Its effort is part of the model's slug, so every effort control (Hire, the defaults, the run menu, the assistant, the template editor) keeps working as for the others but shows a hint beside it while no model is set or the model ends in a level (`effortIgnored`, app.js). Its badge colour is `--agy`, a key in `THEME_COLOURS`, so each shipped theme sets it. API: `GET`/`POST /api/config` (`app_config`/`save_config`), global. The file is in `sandbox_locked`: its path
  is a binary turns run.

## The team's settings form

- The team Settings form saves only the fields that differ from what it last filled (`was`, settings.js; `base` goes
  with a changed `repo`), so it doesn't undo a change made elsewhere.

## The assistant's tab

- Settings > Assistant (`#/settings/assistant`, settings.js) is the personal assistant's whole form, kept in its team.json
  (`GET`/`POST /api/settings`, team=assistant; CLI `settings --name/--character`): name, character, instructions
  (`lead_instructions`); folded groups Runs on (model and effort), Limits (the $ cap, and the token cap and Auto-compact in a
  closed "Advanced" block), MCP servers; then Save, and Turn off. It has no context field and no sandbox: its context and
  instructions both go into every turn, so a context someone wrote (more than shared.md's default heading line, matched as a whole line:
  `contextText`) is put after the instructions in their box, with a note ("Team context is now part of Instructions; Save to keep it
  here."), and Save sends `lead_instructions` (the box) and `context: ""` in one request. The server does nothing special: until
  then nothing on disk changes and shared.md is read each turn as before, a save of only the instructions (CLI, API) leaves the context
  alone, and `apply_settings` writes team.json (only once it parses) before shared.md, so a refused or interrupted save never touches
  shared.md first. It is never sandboxed (`sandboxed("assistant")` is false whatever its team.json says, and
  saving a sandbox, domain or command for it is refused, `check_assistant_sandbox`), since sending leads tasks, making teams and
  `git fetch` can't run in one. The team form's fields are the same `FIELDS` (`fieldNodes` words them
  for it, `group` folds them, `values(prefix, ASST_KEYS)` reads them), without folder, repo, base, member groups,
  template and Archive. It saves only changed fields, keeps an unsaved edit over a reload of them, and with no
  assistant or an unreadable one shows one line instead. Only the assistant has `character` (`check_character`); new
  teams and templates never take one.
- Model and effort are its lead's, set through the same calls as the button under its chat (`saveRun`: `/api/model`,
  `/api/effort`, "default" clears an effort) when Save finds them changed; the menus follow the overview's row
  (`drawAsstRuns`). Claude/Codex switching stays under its chat.
- Turn off is `POST /api/archive` (second press within 5 s, `arm`); turned off, the tab shows "<name> is off" and Turn on
  (`POST /api/restore`, team=assistant). The server keeps its session on Turn on only when team.json has `turned_off` (teams.py `restore`); the overview's team entry carries it (views.py), and the tab says "continues the same conversation" with it, "as a new conversation" without.
- `clean_settings` refuses text that can't be encoded as UTF-8 (a lone surrogate would break every turn).

## Terminal button

- Terminal button: `POST /api/terminal` (`views.open_terminal`) opens the user's terminal app in an active member's
  folder; the page hides it for fired members and archived teams.
- The folder never reaches the launcher as a document or a command a member could shape: macOS runs `osascript` with the
  script fixed and the folder as an argv item (`cd -- <quoted form of item 1 of argv>`, so it can't inject AppleScript;
  the app is the `terminal` setting in `config.json` (Terminal, iTerm, Ghostty, Alacritty; unset = Auto: iTerm when
  `TERM_PROGRAM` is iTerm.app, else Terminal); Ghostty and Alacritty go through a fixed `/usr/bin/open -na <app> --args`
  argv with the folder as an item), Linux starts the first of
  `x-terminal-emulator`/`gnome-terminal`/`konsole`/`xfce4-terminal` with the folder as cwd (the setting is ignored
  there), by absolute path (`which` may return a relative one, which the cwd change would re-resolve in the member's
  folder).
- The server is single-threaded: a launcher that fails within the wait (2 s macOS, 0.5 s Linux) is an error; a slow
  macOS one (the first Automation permission prompt) goes on in a thread (`late_terminal`, killed after 120 s) and a
  failure there is appended to the member's log as an error entry.

## Keep awake

- Keep awake: the `awake` setting (`off` unset, `agent`, `on`) is applied by `keep_awake` (appconfig.py) from the server
  loop every 10 s and after `POST /api/config`: at most one child (`caffeinate -i -w <server pid>`; Linux
  `systemd-inhibit ... tail --pid=<server pid>`, in its own group), killed when not wanted and on exit. `agent` = any
  live team's member holds its run lock.
- `/api/overview` serves `awake: {mode, active, supported}`, shown and set by the status bar's Awake item (app.js
  `awakeItem`/`awakePanel`). Tests set `COTEAM_CAFFEINATE` to a fake; never run the real one there.
