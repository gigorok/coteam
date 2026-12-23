# coteam

[![tests](https://github.com/gigorok/coteam/actions/workflows/tests.yml/badge.svg)](https://github.com/gigorok/coteam/actions/workflows/tests.yml) [![License: MIT](https://img.shields.io/badge/license-MIT-blue.svg)](LICENSE) [![Python 3.9+](https://img.shields.io/badge/python-3.9%2B-blue.svg)](https://www.python.org/downloads/) [![Platform: macOS | Linux | WSL2](https://img.shields.io/badge/platform-macOS%20%7C%20Linux%20%7C%20WSL2-lightgrey.svg)](#platforms) [![Dependencies: none](https://img.shields.io/badge/dependencies-none-brightgreen.svg)](#quick-start)

coteam runs a standing team of coding agents (Claude Code, Codex or Antigravity sessions) on your machine. You are the manager, not
the operator: you tell one lead agent in plain language what you want, and it hires members, hands out the work, has it
reviewed and reports back. You get finished branches and short reports, and you review and merge them.

## Why coteam

- **A team, not throwaway workers:** members (front, back, qa, reviewer, ...) keep their role across tasks, write a status
  note, and share context by team and by group; the lead keeps a log.
- **You are not steering each agent:** one chat with the lead, or with any member when you want to.
- **Guardrails:** an optional sandbox for members' commands with a list of allowed domains, and
  coteam never merges or pushes for you.
- **Small:** one Python process (standard library only) and a local web page. No IDE, no sign-up, no dependencies;
  agents run on your own Claude, Codex or Antigravity plan. coteam collects no telemetry; by default its update check asks two hosts about
  the installed CLIs, daily or when you press Check now ([App settings](#app-settings)). Agents, scheduled runs and the plugins you turn
  on use their own services.
- **Built with itself:** coteam is developed by a coteam team (lead, front, back, qa, docs and a Codex reviewer), and a
  human approves every merge.

![A team's chat page: the lead reports a finished fix, reviewed by a second member](docs/screenshot.png)

## Quick start

You need macOS or Linux (Windows: through [WSL2](#platforms)), git, Python 3.9+ (standard library only)
and the `claude` CLI, logged in (`codex` and `agy` only for members on them).

```sh
git clone https://github.com/gigorok/coteam.git && cd coteam
./coteam ui                              # then open http://127.0.0.1:7777
```

On the page, choose "Create a team": only the name is required; add your repo so members can work on it. Then tell
the lead in its chat what you want done.

## How it works

- You talk to the lead, or to any member directly.
- The lead gives tasks to the member whose role fits and reports back. It hires (a reviewer, a tester, ...) only when no role fits or
  the work can't wait, suggests a hire for a fresh look and waits for your yes, and fires only when you ask. Your team's lead
  instructions win over this.
- Each member is a Claude Code, Codex or Antigravity session that takes one message at a time. Members can message each other.
- A member with a repo works in its own git worktree, on a branch `coteam-<team>/<name>`.
- The lead is the exception: it works in the team folder, not in your repo.
- coteam does not merge or push for you. You review the branches and merge.

## Before you let agents loose

- **Permissions:** Claude members run `claude -p --permission-mode auto`: no permission prompts, they run commands on
  their own.
- **Sandbox:** each team has a Sandbox setting, off by default. Off, Codex members run with
  `--dangerously-bypass-approvals-and-sandbox`. On, Antigravity members can't run at all, and it still doesn't cover everything: see [Sandbox](#sandbox).
- **Cost:** agents spend your own Claude, Codex or Antigravity plan (or API usage). The page shows each team's
  new tokens today and the plan limits (the bottom bar); coteam sets no limit of its own.
- **Stopping:** Stop (in a chat) ends one member's turn and drops every message queued for it. `./coteam shutdown` (or closing the Mac app) stops every turn in every team. Messages still
  queued start again on `./coteam resume`, and also when `coteam ui` starts or the Mac app reopens.

## Commands

```sh
./coteam ui                      # the page on http://127.0.0.1:7777
./coteam new-team "Web team"     # a new team, with its own lead (or "Create a team" on the page)
./coteam hire rita --role "Security reviewer for the public API" --repo ~/code/x
./coteam say lead "what's the status?"
./coteam ls                      # with one team, commands work on it; with more, add --team web-team
./coteam stop rita               # stop the current turn, drop its queued messages
./coteam fire rita               # removes the worktree if clean, keeps branch coteam-web-team/rita
./coteam usage                   # tokens by model and member: today, 7 days, all time
./coteam archive "Web team"      # fire everyone, lead included; read-only, files and branches stay
./coteam shutdown                # stop every running turn in all teams; queued messages stay
./coteam resume                  # start every member with queued messages, in all teams
```

`./coteam --help` lists the rest; see [More commands](#more-commands).

## Details

### Teams

- No team exists until you create one. Data lives in `~/coteam` (set `COTEAM_HOME` to use another folder).
- Every team lives in `teams/<id>` there; the root keeps only what is global (templates, app settings, plan limits,
  schedules, the shutdown marker).
- `--team` (or `$COTEAM_TEAM`; with neither, the only team there is, not counting the
  [personal assistant](#personal-assistant) unless it is the only one) picks a team. Members run with `COTEAM_TEAM` set,
  so they stay in their team, and see only their own team's folder.
- A member can still write to another team's member (`coteam --team B say <name> "..."`): it shows there as from
  `name@team`, and the answer goes back to the sender's team. A sandboxed team's members are blocked from this by default.
- Teams and members have a display name (letters, digits, spaces, `-`, `_`) and an id derived from it (`Web team` →
  `web-team`). Folders, branches and logs use the id; the page and `ls` show the name; commands accept either.
- A team folder holds `roster.json`, `roles/`, `shared.md`, `groups/<group>.md`, `status/<name>.md` (each member's
  own), `log.md` (the lead's journal), `logs/<name>.jsonl` (chat), `queue/` and `worktrees/`.
- `archive` makes a team read-only; `restore` brings it back with a new lead.

### Team settings

Set them with `new-team` flags, the `settings` command or the page's team settings (the gear in the team header, or Settings in a chat's Details panel). They are read on every turn, so
changes apply to existing members from their next turn.

- **Context:** the team's `shared.md`, included in every member's instructions.
- **Lead instructions:** added to the lead's instructions.
- **Repo and base:** members hired without `--repo` get a worktree from the team's repo, branched from base (e.g.
  `origin/main`). The repo must be an existing local git checkout; base needs a repo. Both are optional. A member
  with no repo works in the team folder, and `hire` can name its own `--repo`.
- **Autocompact** (50000 to 1000000 tokens, default 400000): where Claude members summarize their session. Lower is
  cheaper per turn but summarizes more often. Codex members aren't affected.
- **Sandbox**, allowed domains, unsandboxed commands: see [Sandbox](#sandbox).
- **MCP servers** (`--mcp`): which of your MCP servers Claude members get: all (the default), none, or only the ones
  you name. Fewer servers start faster and cost fewer tokens. claude.ai connectors come only with all. The Settings
  tab lists the servers it finds. coteam can only turn off servers it finds in the config files it reads; servers
  from plugins or managed settings aren't found and may stay on. A config file it can't read gets a warning in the
  member's log and the turn still runs. With a `managed-mcp.json`, None can't use Claude's strict mode, so managed
  servers may stay on. A URL or command allow rule in your own Claude settings can keep a chosen server blocked.
  Codex members aren't affected.
- **Folder** (`--folder`): the folder the team is listed under in the page's side list.
  In the list you can drag teams to reorder them, drag folders to reorder them, or drop a team on another folder to move it
  there (this saves its Folder). The order is kept in this browser only; archived teams can't be dragged.
  The ☆ on a team's row or in its header moves it to Favorites at the top, and back when you unstar it; once that group
  is there, you can drop a team on it to star it.

### App settings

Settings in the side list applies to every team and saves as you change it. Its General tab (`#/settings`) holds the items below; Templates has a tab of its own.

- **Theme:** auto, light or dark, for this browser.
- **Colours:** coteam's own (the default) or a [colour theme](#colour-themes), for every browser.
- **Interface size** (the whole page; also ⌘+, ⌘− and ⌘0, Ctrl off Mac) and **Chat text** (messages and the message
  box), for this browser.
- **Chat background:** none (the default), dots, grid, plus or fade behind the messages, for this browser.
- **Claude Code, Codex and Antigravity:** each can be turned on or off, given a path (absolute, or a bare name looked up on
  `PATH`; for a CLI your shell's startup files don't put on `PATH`; `COTEAM_CLAUDE`/`COTEAM_CODEX`/`COTEAM_AGY` override it), and a default model and effort for new hires ("CLI default": the CLI's own).
- Until you set it, a CLI is on when it is installed, except Antigravity (Google's `agy`), which stays off until you turn it on
  (it shares your own weekly quota, and it can't run in a team whose sandbox is on: Hire and the switch say so). New members can't be hired on a CLI that is off or not installed; members
  already on it keep running, and every team still gets its lead. Hire is disabled only when no CLI is on, Antigravity counts.
- Antigravity keeps its effort in the model's name (`gemini-helium-high`), so a hint by its Effort menus says when it has no
  effect: no model picked, or one that already ends in a level.
- **Versions:** each CLI's row shows the installed version and the latest one, checked in the background once a day
  (**Check now**, beside a CLI's version, asks at once for that CLI only). A dot on the Settings link says a CLI that is on has an update. **Update** (only for a native install; one
  from npm, brew or a path of your own says where to update it) runs `<cli> update` and shows its output; a running turn keeps the old
  program, the next one starts the new. The check asks `registry.npmjs.org` (Claude Code and Codex) and `antigravity.google` (Antigravity)
  for their public version lists; they see this computer's IP address and a `coteam` user agent, nothing else. There is no switch to turn it off yet.
- **Models:** the menus offer the list that ships with coteam (`models.json`; nothing is read from the CLIs, and Codex has one model per line). To add one released since, add its id under
  **Your models** for that CLI (kept in `config.json`).
- **Terminal** (macOS): the app the Terminal button in a member's chat opens (Auto by default).
- The CLI and Terminal settings are stored in `config.json` in the data folder; the theme, text sizes and
  chat background in the browser; the choice of colours in `plugins.json` there.

**Keep computer awake** is set from the ☾ Awake item in the page's bottom status bar, not on this page, and is stored in
`config.json` too (`awake`): `off` (default), `agent` (no idle sleep while a member is working) or `on` (no idle sleep
while `coteam ui` runs). It works on macOS, and on Linux with `systemd-inhibit`.

### Plugins

A plugin adds something to the page, such as a button, a setting or a spoken answer. It is a folder with a
`plugin.json` and, optionally, `page.mjs` and `page.css` (run in the page) and `server.py` (a program the page can call). coteam ships
six, and three colour themes (below), in its own `plugins/` folder; to add another, copy its folder into `plugins/` in the data folder (`~/coteam` unless `COTEAM_HOME` says otherwise). Every plugin
is off until you turn it on from the Plugins page (in the rail, or Cmd+K). Each row there opens on its details and settings, and says why one
can't run. For a plugin that runs code, the first press of On on a closed row only opens it with the trust text; press again to switch it on.

A plugin other than a colour theme runs with your full rights: its page code can do everything the page can, its program runs as you. Turn on only what you
trust. If one breaks the page, open it as `/?plugins=off` (no plugin loads), then turn that one off.

- **[Voice input](plugins/voice-input/README.md)** puts a mic button in the message box: you speak, the words go in. The browser's own
  recognition does it, or, once set up, [whisper.cpp](https://github.com/ggml-org/whisper.cpp) on this computer.
- **[Talk](plugins/talk/README.md)** puts a Talk button in the bottom bar: you speak with a fast assistant (Claude, on the same login) that
  knows what the teams are doing and answers aloud in a few seconds, with your browser's voice or, once set up, a Russian Silero voice made on this computer; a phrase costs about half a cent by the API price (on a subscription it counts towards the limit). It needs Voice input on, and your [personal assistant](#personal-assistant). It knows which chat you have
  open, whose last messages go to Claude with what you say. Talk talks only with your personal assistant: whatever you ask for (a question, a look at the code, work for a team) goes to it at once, as you said it, with no read-back, and it gives the teams their tasks; it is told which chat is open, and the words may be misheard, so where they look wrong, unclear or cut off it asks before acting; otherwise it gives a team the task you spoke at once. What you say to Talk and what it answers is kept as text in the assistant's chat, until you delete it there; the sound isn't.
- **[GitLab](plugins/gitlab/README.md)** shows your merge requests in the status bar, those waiting for your review too, and in a chat's header those the chat links to, read with your
  [glab](https://gitlab.com/gitlab-org/cli) login: it announces a failed pipeline, a new comment, a conflict or a review request, and can put one into a member's message box. A merge request a chat names (`!123`) becomes a link with its title under the message. It only reads GitLab.
- **[Jira](plugins/jira/README.md)** shows the open tickets assigned to you in the status bar, read with your
  [acli](https://developer.atlassian.com/cloud/acli/) login: it announces a ticket assigned to you, a new comment or a status change, and can
  put a ticket into a member's message box. A ticket key a chat names becomes a link with its title under the message. It only reads Jira.
- **[Sentry](plugins/sentry/README.md)** shows in the status bar the new errors, the errors that came back and the ones assigned to you, of the projects you choose, read with your
  [sentry](https://cli.sentry.dev) login: it announces a new or returned error, and can put one into a member's message box. An error a chat names becomes a link with its title under the message, once Sentry has it. It only reads Sentry.
- **[Telegram](plugins/telegram/README.md)** brings your [personal assistant](#personal-assistant) to your phone, through a bot of your own:
  what it answers and needs from you comes there, as does every team's "Needs you", and what you write to the bot goes to it. While it is on, each of its answers to you is asked
  to end with a short summary, which costs some tokens. **So whoever holds your unlocked phone or Telegram account can order the assistant, which
  can order every team, and teams run commands on this computer.** Telegram can read what is sent and what you write.

To write one, make `$COTEAM_HOME/plugins/hello/` with these two files (the folder name is the id), then reload and turn it on:

```json
{"api": 1, "name": "Hello", "about": "A button in the message box that types a greeting."}
```

```js
// page.mjs: coteam is what the page hands a plugin
export default function (coteam) {
  const { h } = coteam;
  coteam.add("composer", h("button", { type: "button", class: "round", title: "Say hello",
    onclick: () => coteam.text(coteam.text() + "Hello! ") }, "👋"));
}
```

`coteam` also has events (`send`, `sent`, `typed`, `tick`, `off` and more), the open chat, a plugin's settings and programs, and a way to add to the
status bar, the left rail and to its own row on the Plugins page. The plugin API may change in any release for now. The contract is in [design/plugins/PLAN.md](design/plugins/PLAN.md) (section 2) and the shipped
plugins are working examples.

#### Colour themes

Settings > General > Colours offers coteam's own colours and the themes: **Walnut** (brown and cream), **High contrast** (black
and white, strong lines) and **Dusk** (soft plum greys, for evenings). Each has a dark and a light half, so Auto, Light and Dark
work as before. A theme is a plugin that is only colours and runs no code. Its switch is also on the Plugins page, one theme is
on at a time, and a change applies at once.

For your own, make `$COTEAM_HOME/plugins/<id>/` with only a `plugin.json`, then open Settings > General again:

```json
{"api": 1, "name": "Forest", "about": "Deep greens.",
 "theme": {"dark": {"bg": "#121a15", "panel": "#1a241d", "focus": "#8fd6a3"},
           "light": {"bg": "#f4f8f4", "focus": "#1f7a3f"}}}
```

A value is `#rgb` or `#rrggbb`, and a colour you leave out stays coteam's own. The names are `bg`, `panel`, `raise`, `line`,
`text`, `muted`, `work`, `done`, `block`, `queue`, `idle`, `claude`, `codex`, `focus`, `on-focus`, `sunk`, `on-work` and
`on-color`; `:root` in [app.css](app.css) shows what they are for. If a theme leaves the page unreadable, open `/?plugins=off`
and pick coteam's own.

### Sandbox

The sandbox guards against an agent's accidents (a wrong `rm`, a stray push, an unexpected download), not a hostile
agent, so its known gaps are by design: MCP tools aren't sandboxed, Claude members can write in other members'
worktrees, DNS names that resolve to 127.0.0.1 get through, and your own `allowedDomains` also apply.

**Off** (the default): Claude members run as always, and Codex members run without a sandbox
(`--dangerously-bypass-approvals-and-sandbox`), so both can commit and reach the network.

**On:** Claude members use Claude Code's own sandbox for Bash (and permission rules for its file tools; WebFetch is
off); Codex members use a permission profile.

- Writes: only in the member's worktree, the team folder and the git dirs a commit needs, but never the team's
  settings, roster, spend or git and CLI config (hooks there run outside the sandbox).
- Network: only the allowed domains (one per line or comma-separated, `*.example.com` allowed), plus any your own
  Claude settings allow (`sandbox.network.allowedDomains` and `WebFetch(domain:...)` allow rules in
  `~/.claude/settings.json` count too; coteam can't clear them). Never localhost, where the coteam server's API is.
- Members can't change these settings, and they hire only into the team's repo or one a member already uses.
- Firing keeps a sandboxed member's worktree (coteam runs no git in it).
- Commands listed as unsandboxed run outside it (Claude only). coteam's say, hire, fire, stop, model, effort, cli,
  groups and icon always do.
- Codex's sandbox also lets members write `/tmp`, so keep the team's repo outside `/tmp`.
- A member's `coteam say` starts the receiver only after the sender's turn ends (it may run inside the sender's
  sandbox).

On Linux and WSL2, see also [Platforms](#platforms).

### Spend (tokens)

- coteam counts tokens but limits none: no team cap, no hold. Old dollar, lifetime and daily caps in a team or template are dropped on upgrade, and work an old cap held resumes.
- The dashboard's Tokens card shows the last 7 days (new tokens, cache reads beside them) by model, team and member.
  `coteam usage` prints the same for one team as text, with an "all time" line.
- A status bar at the bottom of the window shows one item per CLI (Claude, Codex, Antigravity) with its tightest plan window: calm
  after "Plan left" as "Claude 71% week ↻2 d" (what is left, the window, the time to its reset) over a meter; under 40% left amber,
  under 20% red with an outline and "resets in" in words; "used up, back in …" at zero; a window that has a reset but no figure says
  so ("5h no figure ↻2 h"). A window narrower than 1400 px puts the plugins' items on a line of their own above. A click opens a panel with
  that CLI's windows (a model's own window, Fable's, indented); the dashboard's Plan left card shows every CLI's. The figures
  are what the last turns reported, account-wide, saved in `limits.json` under the root; a window whose reset has passed is stale.

### Members and messages

- Members are turn-based. `say` queues a message and returns at once; a background process runs
  `claude -p --resume <session_id>` in the member's worktree, one message at a time. A member is just a session id,
  so after a reboot there is nothing to restore. Queued messages are picked up again by the next `say`,
  `coteam resume` or `coteam ui`; a turn running during the reboot is lost.
- When a member messages another member (`coteam say` from inside a turn), the receiver's final answer is queued back
  to the sender as a `[reply from X]` message. A member's turn on the lead's reply is answered to the lead too, since the
  reply may have given it work; the lead's turn on that answer sends nothing back, so the exchange ends there.
- Role, shared and group files are re-read on every turn, so edits apply from the next message.
- Codex members (`hire --cli codex`) run `codex exec`; the team's sandbox setting decides whether they are sandboxed.
  Codex has no system-prompt flag, so the role, shared and group instructions go into the message whenever they
  change. A `coteam say` from inside Codex's sandbox is queued and started when that turn ends. Without the `codex`
  CLI, Claude-only teams work, and hiring a Codex member fails with a clear message.
- Antigravity members (`hire --cli agy`) run `agy`, Google's CLI, which is off until you turn it on in Settings and is refused in a team
  whose sandbox is on. Like Codex it has no system-prompt flag, so the instructions go into the message when they change. Its effort is part
  of the model's name. Its answer shows as it is written and files it writes appear in Artifacts; it has no context ring or compaction notice, and its weekly
  quota shows in the status bar.
- Nothing to install: every member's turn has the repo folder on its `PATH`, so `coteam say` works inside it. To run
  `coteam` from anywhere, symlink it onto your `PATH`.
- Claude members also get the bundled hire and fire skills (`--add-dir`); there is nothing to copy. Codex and Antigravity
  members don't get the skills.

### The page

- An icon rail (Dashboard, Teams, Activity, Artifacts, Automations, Plugins; Settings at the bottom) and next to it the
  Teams tree: every live team, in its folders, with its members under it (state, their plan's count, how long they have
  worked, unread dot for the lead's answers and answers to you, ⛔ for a blocked domain). Click a member to open their
  chat; drag a team onto a folder; drag the tree's right edge to resize it; the button at the bottom of the rail hides it. ‹ › above it (⌘[ and ⌘], Ctrl off Mac) go back
  and forward.
- Pages: the Dashboard, the teams list, each team's chat and settings (the gear in its header; with Details open on a chat, the Settings link there); Artifacts: a table of every team's files and links,
  newest first (the When header reverses it), filtered by team and kind, with a preview beside it of the row you click
  (a text file's first lines, an image, a link's URL); Activity: every team's journal (the lead's `log.md`) merged by day,
  filtered by team and member.
- Cmd+K (Ctrl+K off Mac), or Go to or message… above the tree, opens a palette to go to a page, a team or a member;
  before you type, members who need you come first.
  Type `@name text`, or press Tab on a member and write, to send them a message from there.
- A chat can have labels (the Labels button under its head makes the first; each chat has its own): a row under its head that filters it (All shows the whole
  chat, each label and No label show how many messages they hold; a click shows only those messages and their answers). The chat has one message box, one draft,
  one queue and one unread mark; what you write carries the "Label:" beside the model: auto (the member files it), a label or No label; with a label open it is that label, and a reply to a message keeps that message's label, even an archived one, or none. Sending stays in the view you are in.
  The member stays one session with one memory; labels only sort. "Edit labels" in the row opens one dialog: rename a label in place, see how many messages it holds, Archive it
  (an archived label leaves the row, shows there tagged archived while you have it selected from the Archived menu, its messages stay in All, and the
  member no longer picks it; Restore brings it back), Delete it (a second click confirms; its messages become "No label") and switch the member's own
  labelling on or off.
  In a chat with open labels the member files a message you send under the right label itself, when it clearly
  belongs to one (a Reply or a choice's answer takes its message's label and isn't filed again). The message and its whole answer move there; a
  chip on your message says which label it is in, dashed with "auto" when the member picked it. Wrong anyway? Click the chip: it offers
  the open labels, No label and a field to make a new one (a name the chat already has is that label); your choice stays.
  With auto labelling off (Edit labels), the member files nothing and a message has the label you chose, or none.
- While a member works from a plan (a checklist: Claude's to-do list, Codex's plan), their row shows how much of it is
  done, and the chat shows the plan: a section in the Details panel, or, with it folded, a line above the message box
  that opens to the list.
- Right of a chat, the Details panel has the lead's status, the member's model, effort, context, folder and spend,
  their background tasks, the pinned messages and the team's facts. Its button folds it, and they show above the chat
  and in the team's header instead, as they do in a window narrower than 1000 px (more at a larger Interface size: about 1231 px at 16).
- The Terminal button in a member's chat opens your terminal app in that member's folder (not for fired members or
  archived teams). On macOS it uses the app chosen in Settings, General (Terminal, iTerm, Ghostty or Alacritty; Auto:
  iTerm if coteam was started from iTerm, else Terminal), and Terminal or iTerm ask once for permission to control
  them. On Linux it tries `x-terminal-emulator`, `gnome-terminal`, `konsole`, `xfce4-terminal`.
- In the tree, a team lists all its members in the order they were hired; below them, + Hire opens the hire form.
  Archived teams sit folded at the bottom of the tree and list everyone, whose chats are read-only.
- A member's chat has a Stop button while they work. Its model menu also switches the member between Claude, Codex and Antigravity:
  it starts a new session, so you confirm with Switch.
- The chat's message box picks the member's model and effort (from their next turn), shows how full their context
  is (a ring; click it for the tokens and, for a Claude member, Compact now, which sends `/compact`), and names their
  folder, branch and sandbox setting underneath. When it offers a suggested next prompt, Tab takes it; each label keeps its own.
- Attach files with its + button, or paste or drop them on it (up to 25 MB per message). They
  are saved in the team folder under `uploads/<member>/` and their paths are added to the message; the member reads
  them like any file (Claude reads images and PDFs from a path). The chat shows them as thumbnails or file chips.
- A click on an image link or thumbnail opens it in a viewer; its × button, Escape or a click outside it closes it. A message with several images (a chat one, or one waiting in the queue) flips through its shown images with ‹ ›, or the Left and Right keys; no wrap-around.
- Artifacts lists only team results: documents and media the team made (PDFs, images, HTML and Markdown, office
  files, video, zip, csv; not source code) and work links (pull/merge requests, issues, commits, CI runs, releases,
  Jira, Confluence, Sentry, Google Docs, Figma, Notion, Linear). Artifacts and Activity show the newest 50 with a
  Show more button.
- In the chat, long messages from other members are folded and each answer is tagged with the message it replies to.
  A Claude or Antigravity member's answer shows dimmed with "writing…" while it is being written; Codex members show it only when
  finished.
- While a Claude member compacts its context, the chat's header shows "compacting m:ss" and Details shows "Compacting
  context…" with a bar.
- While a Claude member works, the chat's header and a hover on their row in the tree show "↓ N tokens" once the model
  starts producing output: the output of the running turn, estimated while a message is being written. Codex and Antigravity members show none.
- A member's report that starts with `Branch:` or `Commit:` lines (then `Tests:`, `Screenshots:`, `Not checked:`)
  shows them as a card: copy the commit, see the test result and the screenshots; Original shows the message as
  written. It is what the member wrote: coteam doesn't check it against git or run the tests.
- When a member asks you to choose, the options show as buttons: click one to answer (with several questions in one
  message, pick each, then Send), or just write your own answer. The buttons close once you send any later message (an automation's doesn't
  count) and only the option you picked is marked.
- Search in a chat's header (⌘F, Ctrl+F off Mac) searches that member's whole chat (messages, not tool steps), newest
  first; a click on a hit jumps to it.

### Personal assistant

Your personal assistant is one chat to talk over ideas, plans and priorities across all your teams. It is stored as a
team with the id `assistant` and shown as one member, above your teams. It reads the other teams' status and logs, and can pass a task or question to another team's lead as
you, at once, typed or spoken, and then tells you which team got what (your answer to a team's "Needs you", also one that reached your phone through
[Telegram](plugins/telegram/README.md), goes to that team the same way); it asks first where what you ask is unclear, looks wrong or cut off, or would be costly to undo. Ask it for a new team and it creates it at once and tells you the name, the folder and
what it told the new lead (what to hire and what the work is); it asks first only for what it can't find out (the project's folder), or where your ask is unclear, looks wrong or cut off, or would be costly to undo. It gets no members
of its own (`coteam` refuses to hire in it, though ones it already had stay; no template is made of it) and is told not to write code itself. What you say to it through [Talk](plugins/talk/README.md) reaches it as you said it, with no read-back and with the chat you have open, marked as possibly misheard: it acts on it as on a typed message, and asks first where the words look wrong or cut off.

- Set it up with Set up assistant above Teams in the tree, or `./coteam new-team assistant`. It then has its own row
  there, and in its chat Pip, the pet in the header, shows what all your teams are doing. It is in no list of live teams.
- All its settings are one form, Settings > Assistant (the gear in its chat, or Settings in its Details, opens it): name,
  character, instructions, model and effort, and auto-compact (under Advanced), and MCP servers. It is never sandboxed. The character
  changes only its tone. (Or `coteam --team assistant settings --name … --character …`.) Its chat's Details has two
  parts, Status and "About <name>": what it runs on, context, spent and sandbox. There is no folder, repo, members or Archive for it, and no star.
- Turn off at the bottom of that tab (or `./coteam archive assistant`) stops it: its queue, automations and schedules
  don't run, and it is in no list, not even under Archived. Its card then says "Turned off" and leads to the
  tab. Turn on there (or `./coteam restore assistant`) brings back the same lead with the same conversation, model and
  settings; nothing is deleted. One archived before Turn off existed comes back with a new lead.
- The other lead's answer appears in that team's chat, not here. Ask the assistant what happened and it checks that
  team's status files and log.md, which may not have the exact answer.

### Templates

- A template is the team's settings plus its members (role, cli, model, effort, groups,
  icon). Saving from a team leaves out repo, base, folder and name; a template written by hand (or kept
  through the page's editor) can carry repo and base. A base without a repo is kept unchecked; the branch is checked
  when a team is made from it with a repo. It is saved as `templates/<name>.json` in the root and shared by all teams.
- `template-save` takes `--members a,b` (default: all but the lead; `''`: none) and overwrites a template of the same
  name.
- `new-team --template` creates the team with those settings and hires those members (the lead always comes with the
  team). Flags you pass win. A member whose CLI is off or not installed is hired on Claude with Claude's defaults
  instead (if Claude is on and installed), and `new-team` prints a line for each. The New team page previews this:
  such a member is marked "→ Claude" with the reason (off or not installed).
- On the page, the New team form has a template picker that fills the fields and lists the members (× drops one;
  Delete template asks for a second click). A team's settings have Save as template, with a tick per member
  ("Overwrite template" when the name exists).
- App Settings has a Templates tab (`#/settings/templates`): the list and New template. A template opens in an editor
  (`#/settings/templates/<name>`, a new one at `+new`; "← Templates" goes back, Close and Delete return to the list,
  a rename updates the URL): create, edit, rename or delete one, with its
  settings and members (name, role, cli, model, effort, groups, icon). Settings it doesn't show (repo,
  base) are kept. A member may use a CLI that is off on this machine.
- Some templates ship in the repo's `templates/`: `feature-team` (qa, reviewer, docs, advisor), `bugfix-sprint` (qa,
  reviewer), `review-and-audit` (auditor, reviewer, security, perf), `research-spike` (advisor, reviewer, prototyper),
  `dependency-upkeep` (deps, reviewer). Each is copied into `$COTEAM_HOME/templates` once (names recorded in
  `templates/.shipped`), then it is a template like your own: edit, rename or delete it, and it doesn't come back.
  A template of yours with the same name is kept.

### Schedules

`schedule add` sends a member a message at a local time (daily by default, or on the days you give). It is checked
while `coteam ui` runs: if the server was down, the message goes late, at most once a day. All teams' schedules
live in one file, `automations.json` in the coteam home; the team is one of a schedule's fields. One whose team is
archived or gone, or whose member was fired, isn't sent and is kept.

The Automations page (`#/automations`) lists every team's schedules with their next run (or why one won't run), and
creates, edits, moves, pauses, resumes and removes them. Its Label field sends the runs under a label of the member's
chat: an open one, or a new one named after the automation. The dashboard shows the next five runs
across all teams.

- `schedule run ID` (Run now on the page) sends one right away, paused or not; its next run is unchanged.
- `schedule pause ID` and `schedule resume ID` skip a schedule until resumed; a run missed while paused isn't sent.
- `schedule add` and `edit` take `--topic ID`: runs get that label of the member's chat (open or archived, none restored);
  `edit ID --topic ''` drops it.
- `schedule edit ID [--team T] [--to M] [--at HH:MM] [--days D] [--name N] [--text TEXT]` changes one; `--team`
  moves it (its member, or `--to`, must be in that team). `schedule add` and `ls` use the current team. A new text that starts
  with `-` and has no space needs `--text=-x`.
- A schedule can have a `--name`; without one the page and `schedule ls` show the message's first line.
  `ls` also shows a schedule's label and, when it can't run, why.

### More commands

```sh
./coteam teams                     # list the teams
./coteam restore "Web team"        # bring an archived team back with a new lead
./coteam model rita sonnet         # from rita's next turn; `default` goes back to the CLI's default
./coteam effort rita low           # low, medium, high, xhigh or max, from rita's next turn; hire takes --effort too
./coteam cli rita codex            # or claude or agy: a new session (the conversation doesn't carry over), with the model and
                                   # effort a new hire on it gets; refused while rita is working or if that CLI is off
./coteam groups rita backend,db    # replace rita's groups ('' clears them); each adds groups/<group>.md from their next turn
                                   # (edit those files, or add one, in the page's team settings under Groups)
./coteam icon rita default         # the icon in the chat's title: pass one emoji to set it (or hire --icon); `default`
                                   # goes back to the guess from the role
./coteam schedule add rita --at 09:00 --days mon-fri "check the dashboard"
./coteam schedule ls               # `schedule rm ID` removes one

./coteam new-team "Shop team" --context "We work on the shop website; prices are in cents" \
    --lead-instructions "Ask me before firing anyone" --repo ~/code/x --base origin/master --autocompact 400000
                                   # all settings are optional
./coteam --team shop-team settings                 # show them
./coteam --team shop-team settings --autocompact 400000    # change one; '' clears it
./coteam --team shop-team settings --mcp github,linear   # MCP servers for Claude members; none, or '' for all
./coteam --team shop-team hire "Jane Doe" --role "Frontend work" --model sonnet --groups frontend
./coteam --team shop-team say "Jane Doe" "fix the login form"
./coteam --team shop-team template-save shop       # save the team's settings and members as a template
./coteam new-team "Mobile team" --template shop --autocompact 300000   # flags override the template
./coteam templates                 # list them; `template-rm shop` deletes one
```

### Platforms

- macOS and Linux. Linux was checked in Docker (Python 3.9 and 3.12).
- Windows: through WSL2, untested on a real machine
  ([set up Claude Code on Windows](https://code.claude.com/docs/en/setup#set-up-on-windows)). Run `./coteam ui`
  inside WSL2 and open http://127.0.0.1:7777 in the Windows browser. Localhost forwarding must stay on (the WSL2
  default): coteam listens only on 127.0.0.1. Not WSL1: Claude's sandbox doesn't support it.
- Native Windows doesn't work (coteam needs `fcntl.flock` and `os.killpg`).
- On Linux and WSL2, Claude's sandbox needs `bubblewrap` and `socat` (e.g. `apt install bubblewrap socat`); without
  them a sandboxed turn fails. Ubuntu's AppArmor restrictions can also stop it with both installed; setup and
  diagnostics: [Claude Code sandboxing](https://code.claude.com/docs/en/sandboxing#set-up-linux-and-wsl2). The
  sandbox was not run on a real Linux machine.

## Mac app

macOS 26.4 or newer. `app/build.sh && cp -R app/build/Coteam.app /Applications/` builds and installs it (needs the Xcode
command line tools).

- Opening it starts the server (replacing a `coteam ui` already on port 7777) and shows the page in its own window
  (on a chat, Cmd+F searches that member's messages).
- A team's lead answering (the open team's only while coteam isn't the focused app or is hidden), and an
  automation's Run now, show as macOS notifications (it asks to allow them the first time; refused, the page shows its
  own cards). Clicking one opens that chat.
- Closing it stops every turn and the server, after asking if anyone is working. Queued messages run when you reopen
  it.
- To change the icon, replace `app/icon.png` (1024x1024) and rebuild. The app remembers this repo's path, so rebuild
  if you move it.

## Test

```sh
python3 -m unittest discover tests   # uses tests/fake_claude.py, fake_codex.py and fake_agy.py, no tokens
```

## License

MIT, see [LICENSE](LICENSE).
