# coteam

A team of coding agents (Claude Code or Codex sessions) with a lead agent. You talk to the lead (or to
anyone directly); the lead hires, assigns, collects results and keeps a log.

## Getting started

You need git, Python 3.9+ (standard library only) and the `claude` CLI, logged in. The `codex` CLI is
optional, only for Codex members: Claude-only teams work without it (hiring a Codex member without it fails with a
clear message). Agents spend your own Claude or Codex plan (or API usage). Runs on macOS and Linux (Linux checked in Docker, Python 3.9 and 3.12). Windows: through WSL2 (untested on a real
machine; [set up Claude Code on Windows](https://code.claude.com/docs/en/setup#set-up-on-windows)): run `./coteam ui`
inside WSL2 and open http://127.0.0.1:7777 in the Windows browser (this relies on WSL2's default localhost
forwarding; if it's off, open the WSL2 machine's IP instead). Not WSL1: Claude's sandbox doesn't support it.
Native Windows doesn't work (coteam needs `fcntl.flock` and `os.killpg`). The Mac app is macOS only.

```sh
git clone REPO_URL coteam && cd coteam   # REPO_URL: where you got this repo
./coteam ui            # then open http://127.0.0.1:7777 (or build the Mac app, see below)
```

- Nothing to install: every member's turn has the repo folder on its `PATH`, so `coteam say` works inside it. To
  run `coteam` from anywhere, symlink it onto your `PATH`. Claude members also get the bundled hire and fire
  skills (`--add-dir`); there is nothing to copy. Codex members don't get the skills.
- Data lives in `~/coteam` (set `COTEAM_HOME` to use another folder); no team exists until you create one.
- First run: on the page choose "Create a team". Only the name is required. The default repo, if you give one,
  must be an existing local git checkout; the base branch (e.g. `origin/main`, needs a repo) and the spend cap
  are optional, and so is everything else. Then talk to the lead in its chat: say what you want done and it hires
  members as needed. A member with no repo works in the team folder; `hire` can name its own `--repo`.

Before you let agents loose:

- Claude members run `claude -p --permission-mode auto`: no permission prompts, they run commands on their own.
  The team's Sandbox setting is off by default; Codex members then run with
  `--dangerously-bypass-approvals-and-sandbox`. When on, the two CLIs have different write exceptions and MCP
  tools run outside it: see "Sandbox" below.
  On Linux and WSL2 Claude's sandbox needs `bubblewrap` and `socat` (e.g. `apt install bubblewrap socat`); without
  them a sandboxed turn fails. Ubuntu's AppArmor restrictions can also stop it with both installed; setup and
  diagnostics: [Claude Code sandboxing](https://code.claude.com/docs/en/sandboxing#set-up-linux-and-wsl2). Not run
  on a real Linux machine.
- Each member works in its own git worktree of the team's repo on a branch `coteam-<team>/<name>`
  (`coteam/<name>` in `main`). coteam does not merge or push for you; you review and merge. The lead is the
  exception: it works in the team folder, not in your repo.
- Set a spend cap in the team's settings (recommended): once reached, new turns wait. Stop (in a chat) ends one
  member's turn and drops its queue; `./coteam shutdown` (or closing the Mac app) stops every turn in every team.
  Messages still queued start again on `./coteam resume`, and also when `coteam ui` starts or the Mac app reopens.
- More on all of this in "How it works" below.

## Commands

```sh
./coteam shutdown           # stop every running turn in all teams; queued messages stay
./coteam resume             # start every member with queued messages, in all teams
./coteam ui                 # web UI on http://127.0.0.1:7777: dashboard, teams, each team's chat,
                            # members, activity and settings; create your first team there, or:
./coteam new-team main      # a team starts with its own lead
./coteam ls                 # commands work on team main unless you pass --team
./coteam hire rita --role "Security reviewer for the public API" --repo ~/code/x --groups backend
./coteam say lead "what's the status?"
./coteam model rita sonnet  # from rita's next turn; `default` goes back to the CLI's default
./coteam effort rita low     # effort level (low, medium, high, xhigh, max) from rita's next turn; hire takes --effort too
./coteam icon rita 🔍     # the emoji beside her name (hire takes --icon; without one it is guessed from the role); `default` clears it
./coteam schedule add rita --at 09:00 --days mon-fri "check the dashboard"   # sent to rita at that local time while `coteam ui` runs (late if it was down, at most once a day); `schedule ls`, `schedule rm ID`
./coteam stop rita          # stop the current turn, drop queued messages
./coteam permanent rita on   # tag rita "permanent" (like qa) and protect her from fire; `off` undoes it; hire takes --permanent too
./coteam fire rita          # removes the worktree if clean, keeps branch coteam/rita; a permanent member needs --force

./coteam new-team "Web team" --context "We work on the shop website; prices are in cents" \
    --lead-instructions "Ask me before firing anyone" --repo ~/code/x --base origin/master --cap-usd 20
                            # another team (id web-team); all settings are optional
./coteam --team web-team settings                 # show them
./coteam --team web-team settings --cap-usd 50    # change one; '' clears it
./coteam teams
./coteam --team web-team template-save web    # save the team's settings and members as a template
./coteam new-team "Mobile team" --template web --cap-usd 10   # flags override the template
./coteam templates          # list them; `template-rm web` deletes one
./coteam archive "Web team"  # fire everyone, lead included; read-only, files and branches stay (main too)
./coteam restore "Web team"  # bring it back with a new lead
./coteam usage              # spend per member and in total
./coteam --team web-team hire "Jane Doe" --role "Frontend work" --model sonnet
./coteam --team web-team say "Jane Doe" "fix the login form"
```

## Mac app

`app/build.sh && cp -R app/build/Coteam.app /Applications/` builds and installs a Mac app (needs the Xcode
command line tools). Opening it starts the server (replacing a `coteam ui` already on port 7777) and shows the
page in its own window (Cmd+F finds text on the page, Cmd+G / Shift+Cmd+G step); closing it stops every turn and the server, after asking if anyone is working. Queued messages run when you reopen it.
To change the icon, replace `app/icon.png` (1024x1024) and rebuild. The app remembers this repo's path, so
rebuild if you move it.

Needs Python 3.9+ (stdlib only), git, the `claude` CLI and, for Codex members, `codex`.

## How it works

- Teams: `main` lives in `~/coteam` (or `$COTEAM_HOME`), every other team in `~/coteam/teams/<name>`.
  No team exists until you create one. `--team` (or `$COTEAM_TEAM`, default `main`) picks one; members run with `COTEAM_TEAM` set, so they stay in
  their team. Worktree branches are `coteam/<name>` in `main` and `coteam-<team>/<name>` elsewhere.
  The UI has a team picker. Members of `main` can see the other teams' folders (they're inside
  `~/coteam`); members of other teams only see their own.
- Names: teams and members have a display name (letters, digits, spaces, `-`, `_`) and an id
  derived from it (`Web team` → `web-team`). Folders, branches and logs use the id; the UI
  and `ls` show the name; commands accept either.
- Team settings (`new-team` flags, `settings`, or "+ Team" / "Team settings" in the UI), read on
  every turn so they apply to existing members from their next turn:
  - context: the team's `shared.md`, in every member's instructions;
  - lead instructions: added to the lead's instructions;
  - repo and base: members hired without `--repo` get a worktree from the repo, branched from base
    (the lead stays in the team folder);
  - spend caps (`$` at Claude API prices, and/or tokens): once the team reaches one, new turns
    don't start; messages wait in their queues until the cap is raised or cleared;
  - autocompact (50000 to 1000000 tokens, default 400000): where Claude members summarize their
    session; lower is cheaper per turn but summarizes more often. Codex members aren't affected.
  - sandbox (off by default), allowed domains, unsandboxed commands: the sandbox guards against an agent's accidents (a wrong `rm`, a stray push, an unexpected download), not a hostile agent, so its known gaps (MCP isn't sandboxed, Claude can write in other members' worktrees, DNS names that resolve to 127.0.0.1, your own `allowedDomains` also apply) are by design. With the sandbox off, Claude members run
    as always and Codex members run without a sandbox (`--dangerously-bypass-approvals-and-sandbox`), so both can
    commit and reach the network. On, Claude members use Claude Code's own sandbox for Bash (and permission rules for
    its file tools; WebFetch is off) and Codex members a permission profile: writes only in the member's worktree, the
    team folder and the git dirs a commit needs, but never the team's settings, roster, spend or git and CLI config
    (hooks there run outside the sandbox); network only to the allowed domains (one per line or comma-separated,
    `*.example.com` allowed) plus any your own Claude settings allow (`sandbox.network.allowedDomains` and
    `WebFetch(domain:...)` allow rules in `~/.claude/settings.json` count too; coteam can't clear them), never
    localhost, where the coteam server's API is. Members
    can't change these settings, hire only into the team's repo or one a member already uses, and firing keeps a
    sandboxed member's worktree (coteam runs no git in it). Commands listed as unsandboxed run outside it (Claude
    only; coteam's say, hire, fire, stop, model, effort, icon and permanent always do). Not covered: MCP tools, and
    Codex's sandbox also lets members write /tmp, so keep the team's repo outside /tmp. A member's `coteam say` starts the
    receiver only after the sender's turn ends (it may run inside the sender's sandbox).
- The page: the dashboard shows each team's spend against its cap. A strip on top of every page shows the
  % left and time to the next reset of each Claude and Codex window (hover, or click a window: exact reset and when it was reported;
  amber under 40% left, red under 20%), as the last turns reported them (account-wide, in
  `limits.json` under the root; a window whose reset has passed is stale). In a chat, Changes shows a member's
  git diff, uncommitted or committed since the team's base (read-only, at most 100 files). Files & links and
  Activity show the newest 50 with a Show more button; long messages from other members are folded. Each answer
  is tagged with the message it replies to.
- Templates: `templates/<name>.json` in the root, shared by all teams: the team's settings without repo and
  base, plus its members (role, cli, model, effort, groups, permanent, icon). `template-save` takes `--members a,b`
  (default all but the lead; `''` none) and overwrites a template of the same name. `new-team --template`
  creates the team with those settings and hires those members (the lead always comes with the team); flags
  you pass win. On the page, the
  New team form has a template picker that fills the fields and lists the members (× drops one; Delete
  template asks for a second click); a team's Settings tab has Save as template, with a tick per member
  ("Overwrite template" when the name exists).
- Starter templates ship in the repo's `templates/` and are marked `(starter)` in `coteam templates`:
  `feature-team` (qa, reviewer, docs, advisor), `bugfix-sprint` (qa, reviewer), `review-and-audit` (auditor,
  reviewer, security, perf), `research-spike` (advisor, reviewer, prototyper), `dependency-upkeep` (deps,
  reviewer). A saved template of the same name wins; starters can't be deleted (`template-rm` refuses, the
  page hides Delete), and deleting your saved copy brings the starter back.
- Each team folder: `roster.json`, `roles/`, `shared.md`,
  `groups/<group>.md`, `status/<name>.md` (each member's own), `log.md` (the lead's journal),
  `logs/<name>.jsonl` (chat), `queue/`, `worktrees/`.
- Members are turn-based. `say` queues a message and returns at once; a background drainer runs
  `claude -p --resume <session_id>` in the member's worktree, one message at a time.
  A member is just a session id, so after a reboot there is nothing to restore. Queued messages
  are picked up again by the next `say`, `coteam resume` or `coteam ui`; a turn running during the reboot is lost.
- Attachments (UI: 📎, paste or drop on the message box, up to 25 MB per message) are saved in the
  team folder under `uploads/<member>/`, and their paths are added to the message; the member
  reads them like any file (Claude reads images and PDFs from a path).
- When a member messages another member (`coteam say` from inside a turn), the receiver's final
  answer is queued back to the sender as a `[reply from X]` message.
- Role, shared and group files are re-read on every turn, so edits apply from the next message.
- Claude members run with `--permission-mode auto`: no permission prompts.
- Codex members (`hire --cli codex`) run `codex exec`, sandboxed or not by the team's sandbox setting. Codex has no
  system-prompt flag, so the role/shared/group instructions go into the message whenever they
  change. A `coteam say` from inside Codex's sandbox is queued and started when that turn ends.

## Test

```sh
python3 -m unittest discover tests   # uses tests/fake_claude.py and fake_codex.py, no tokens
```
