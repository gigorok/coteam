# Plugins

`plugins.py` (manifests), `plugin_run.py` (their programs), `plugin_turn.py` (turns and the feed), `watch.py`, the folders in `plugins/`, and the page's side of them. Talk has a file of its own, `talk.md`.

## What ships

- Plugins (contract: design/plugins/PLAN.md section 2; nine plugins ship, all off: `plugins/voice-input/` (a `plugin.json`,
  a `page.mjs` and a program `server.py` that holds the Whisper code), `plugins/talk/` (a program that stays, and a page part, with the
  Silero code and the voice; see `talk.md`), `plugins/telegram/` (see
  Telegram below), `plugins/gitlab/` (GitLab
  below), `plugins/jira/` (Jira below), `plugins/sentry/` (Sentry below), and three colour themes, `plugins/walnut/`, `plugins/high-contrast/` and `plugins/dusk/` (only a
  `plugin.json`); turns and the page use them).

## The folder

- A plugin is a folder `plugins/<id>/` in the repo (shipped, wins) or `$COTEAM_HOME/plugins/<id>/` with `plugin.json`
  and `page.mjs`, `page.css`, `server.py`; `plugins.py` checks them on every read (nothing cached), and a key or type
  core doesn't know is refused by name ("needs a newer coteam").

## Themes

- A `theme` plugin is data only (no other part; `THEME_COLOURS`, `#rgb`/`#rrggbb`; unknown names go to the entry's
  `note`): `theme_css` writes `GET /theme.css` (always there, `no-store`, empty without one; dark under
  `:root:not([data-theme=light])`; each half it writes also sets `accent-color: var(--focus)`, so radios and checkboxes
  follow), which index.html links after app.css and drops with `?plugins=off`; switching a theme on switches the others
  off in the same save (entries marked `"theme": true`).

## plugins.json and the routes

- `plugins.json` (on, settings per id) is written only by `edit_plugins`; unknown entries are kept, and a damaged file
  turns everything off and is never written over.
- Routes, all global: `GET /api/plugins`, `POST /api/plugin`, `POST /api/plugin-call`, `GET /plugins/<id>/page.mjs` and
  `page.css` (only while on).

## Calls

- A call runs `<python> -I <folder>/server.py <call>` through `run_group` (capture mode) from `aside`, with
  `{settings, args, data}` (`data`: `plugin-data/<id>`, made 0700; left out where it can't be made or opened, so only a
  program that needs it suffers) as one JSON line on stdin; stdout is the reply.
- The call's environment has `TMPDIR` set to a folder made for that call, which core removes when the call is over
  however it ended (after the group is killed, which also happens when the program ends normally, before the call lock
  is released); `serve()` ends on SIGTERM (the Mac app's quit) as on Ctrl+C, ignores both signals from then on (a second
  one doesn't cut the cleanup short), and its `finally` runs `quit_calls`: every call in flight is killed with its group
  and its folder removed (waiting 2 s at most), and a call that starts after is refused; members' turns are drainers of
  their own and are not touched.
- A server killed outright (SIGKILL, a crash) can do none of it: its calls and folders stay.

## Files members can't touch, and secrets

- `sandbox_locked` has the shipped `plugins` folder, `$COTEAM_HOME/plugins`, `plugins.json` (+ `.tmp`, `.lock`),
  `feeds/`, `plugin-data/` and `plugin-secrets.json` (`secret_files`, also denied for reading to both CLIs).
- Setting types `text` and `secret`: a secret is saved only in `plugin-secrets.json` (0600, `edit_secrets`), reaches a
  program only on stdin, is served as `set`, and is scrubbed from error texts and stderr lines (as it is, as
  `quote(v, safe="")` writes it and as JSON escapes it, no other form; control characters dropped first).

## Events

- Events (`"events": ["answer", "needs"]`): `feed_event` (turns.py) writes feed items of those kinds only for plugins
  that are on and ask, both with the turn's `topic` and `turn`, an `answer` with its cut block (any tag, the first with
  words; only the result's own; where the result is empty, as Codex's is, those of the last text event, never an earlier
  one's) as `summary`, no key without one; `needs_line` reads the lead's `Needs you:` as app.js `needsOf` and Talk's `needs`
  do (test_plugins runs all three on `NEEDS`), so change them together.

## Programs that stay

- Programs that stay (`"run": true`, `server.py run`): `supervise(port)` (plugin_run.py), called by the server loop and
  after `POST /api/plugin`, never waits; each runs under `watch.py`, which ends it (stdin, TERM, KILL) when the server
  closes the pipe or dies; one flock per plugin, `plugin-data/<id>.lock`; tests shorten its second with
  `COTEAM_RUN_SECOND`.

## Turns

- Turns: `/api/say` takes `plugins: {<id>: {<field>: <word>}}`; `page_say` keeps only plugins that are on and have a
  manifest `turn` part, only its fields and only words (`[A-Za-z0-9_-]{1,40}`; present means asked, anything else is
  dropped, the message goes through) and writes them on the queue line as `plugins`; `plugin_asks` (turns.py) checks again (only a
  `page: true` line from `you` of kind `msg`, not a slash command: members write queues) and adds each plugin's `note`
  (`{field}` from the manifest's texts, `*` any other word, `""` none; one pass over the note's own placeholders; over
  `NOTE_MAX` 4000 characters: no note) to the prompt, not the log, after the topic note.
- A turn part with `"always": true` is added unasked to every turn whose answer goes to the human (`to == "you"`),
  whatever queue line started it (only manifest text goes in), never a slash command; `"always": "assistant"`
  (Telegram's) only to such turns of the personal assistant's lead; `with_always` leaves an `always` `cut` out where
  another `cut` is already asked, and of two takes the first by id.

## Cut blocks and feeds

- `cut` is a tag: its block at the very end of an answer (several plugins' in any order; `split_cuts`, `hold_back` for a
  live draft, where a tag still being written goes too; each tag once, so one tag's last block only; an answer of blocks
  only shows the whole words of the first block that has any (else the text itself; only the feed's text is capped at
  `CUT_MAX` 1000 characters); a block with text after it or a backtick is words about it and shows) is cut from the log,
  the reply and the draft, for every tag in the member's roster `cuts` (every tag it was ever asked for, also after the
  plugin is off or gone, as its session may go on writing them), and the summary goes to `feeds/<id>.jsonl` (`feed_add`,
  best effort: one flock `.lock`, waited `FEED_WAIT` 1 s, one deadline for all of a result's writes, then given up;
  ASCII-escaped JSON lines `{id, ts, kind, team, team_name, member, display, topic, turn,
  text}`, ids rising by one from the last line's, `kind` always `cut`, names as of the turn, `topic` the turn's now, `turn` the human's queue id or null; past `FEED_MAX`
  (1 MiB) the newest half stays) only for a plugin asked in this turn and on, once per delivered result (not a stopped
  or failed one; the result's own block, else the last text event's since the previous result, cleared at every result;
  a turn that goes on after a result adds one per later one).
- `GET /api/plugin-feed?id=&after=` (`plugin_feed`) -> `{next, items}`: items with a higher id, at most 50, `next` the
  last id returned; without `after` only `{next}` (the end, so history is never read); `after` digits only (400 else,
  blank too); one past the end gets the end back; a missing file is an empty feed, a failed read an error (the page asks
  again from the same cursor).
- Nothing in a manifest, `plugins.json` or a feed fails or delays a turn (`turn_plugins` and `feed_cut` swallow errors).
- Shortcuts: a deleted feed restarts ids at 1; a cursor older than the cut gets what is left; a forged `page: true` on a
  queue line still asks (a member outside the sandbox can write a feed itself). Other limits are in the code.

## The page

- Page side (app.js, the block `plugins:`; settings.js `drawPlugins`, the Plugins page; code is never switched on with
  its trust text unseen: a card's switch turns a plugin off at once, but turning code on only opens its dialog, with the
  trust text on top, where the dialog's own switch turns it on; a theme's switch (only colours) works at once both ways
  and sends `theme: true` to `/api/plugin`, which refuses a folder that holds code now; the page then draws the cards
  again): `plugLoad` runs when the scripts are done, asks `GET /api/plugins` and starts every plugin that
  is on at once (its `page.css` as a `<style>` and its `page.mjs` through `plug.imp`, a 404 for either meaning "not
  there"); the default export gets `plugApi(rec)`, the `coteam` object, and what it returns is `get(id)` once started.
- Three calls lead out of a plugin's own page; all take and show text only. `coteam.notify(title, body)`: the Mac app's
  notification (the `notify` message of `toast`, app/main.swift), in a browser, or when macOS refuses, the toast card; a
  click comes back to the page it was sent from. `coteam.teams()`: `[{id, name, members: [{name, display, state}]}]`,
  what the Teams tree holds (no assistant, no archived or unreadable team, no fired member; `[]` before the first
  overview). `coteam.draft(team, member, text)` (composer.js `offerDraft`): the text goes into that chat's box, after an
  empty line if a draft is there, and the chat opens (`typed` is emitted first, so a dictation ends with its words kept); nothing is sent, and an unknown team or member throws.
  `notify` and `draft` throw when the plugin is not running. The open chat takes a draft even if `teams()` leaves it out
  (the assistant's).
- The open chat: `coteam.chat()` is `{team, member, topic, shown, writable}` (`writable` false where its box is shut: an
  archived or unreadable team, a fired member); `chat` is emitted when another chat or label is opened and when the page
  changes; `coteam.links(kind, member, team)` reads `/api/<kind>-links/<member>` (today `mr`, "Links in a chat" below).
- `coteam.tokens({pattern, draw, under})` draws words of the chat itself: one set per plugin (a new call replaces it,
  `coteam.tokens()` drops it; a switch off drops it too). `md.js` puts them into what it drew (messages, the answer being
  written, status notes).

  | Part | |
  |---|---|
  | `pattern` | a RegExp; core adds `g`. Matched in plain text only (not code, `pre`, links, buttons, quotes of yours, report cards) and against a whole bare URL, never inside one. |
  | `draw(text, at)` | the node to put where `text` matched (in place of the link, for a URL), or anything else to leave it. |
  | `under(texts, at)` | optional: once per message, with what `draw` took, in order. Its node goes below the text, outside "Show more"'s fold, and is left out of a copy. Not for the answer being written or status notes. |

  `at` is `{team, member}`, the chat the text belongs to, which is not always the open one (`coteam.chat()`): when a set
  changes, the kept messages of other chats are redrawn too. For status notes it is the member whose status it is.

  Core guards word edges, the plugin need not: a match beside a letter, a digit, `_`, `-` or `/` is part of something longer
  (`SHOP-36-delivery-price`, `feature/SHOP-36`) and stays text. Of two plugins' overlapping matches the first in the text
  wins. A message's first 60 different words become tokens (repeats of them too) among its first 300 matches, the rest
  stays text; so does a word whose `draw` hands back a node already used or already on a page. A `draw` or `under` that throws leaves the text and shows once. When a set comes or goes, what is drawn takes it in
  place (nothing is read or drawn again); a piece that is selected right then stays plain until its message is drawn again.
- `coteam.submit()` sends the box as the Send button does, and tells `sendMessage` (composer.js) which plugin did (`spokenBy`): to the personal
  assistant's lead the message then goes with `via: <that plugin id>`, and `SPOKEN_VIA` ones (`voice-input`, `talk`) get the spoken note (talk.md).
- Chat code only calls `plugEmit(event)` and `plugFields(info)` (the `send` handlers' fields go into `/api/say` as
  `plugins`, every message through `postSay`, composer.js); `leave` fires once each time an open composer changes or closes
  (a fired member, another chat, a reply or page; `plugLeave` is the one emitter, which says
  nothing when the composer was already left; `route()` checks the composer too, so the chat shown again from Settings
  or another page counts as open: an extra `leave` is harmless, a missed one is not), `members` after a members poll,
  `tick` every 3 s and from the hidden overview poll.
- A handler's error (a rejected promise from a `send` handler too) shows once with the plugin's name (`plugBad`), never
  stops a send.
- The Plugins calls (a read, a switch, a save: `plugAsk`) go one at a time, each after the one before, whether it failed
  or not, so the replies come in the order the server saw them (a call with no answer in `PLUG_WAIT`, 15 s, fails and
  frees the queue); a field on the Plugins page sends when it differs from the last value sent, not the last saved.
- A switch or a save whose call fails or times out reads the list again and follows it (an Off the server did carry out
  stops the plugin; a saved value that landed is no error); if the read fails too nothing changes here and the error
  shows.
- A switch off gives a plugin whose function had begun its `off`, and one whose start it overtakes runs nothing more.
- A plugin that fails at start has what it added removed; a module can't be unloaded, so one turned off starts again
  only after a reload.
- `/?plugins=off` loads none (the status bar's "Plugins off" leads to the Plugins page, which has the link back).
  The places: `#plug-composer` in `#tools`, `#plug-rail` under the rail's logo, `#plug-chat` after the member's state in the chat's header, `plug.bar` in the status bar and the plugin's own row.
- Settings > General's "Colours" (settings.js `paintColours`/`pickColours`; no row without a theme that reads) is the
  same switch as on the Plugins page, read again when General opens and on a return to the window; `plugTheme` (app.js)
  sees in each read list that another theme is on and gives `#theme-css` a new address, so the colours change with no
  reload and the old sheet stays until the new one is in.
- Shortcut: a theme whose file is edited while it stays on shows after a reload.

## The Plugins page

- `#/plugins` (its own rail page under Automations, settings.js `drawPlugins`): a card per plugin (`plugCard`: name, the
  switch with On/Off in a word, three lines of `about`, a state line, Shipped / Your own), flat when off, raised when on,
  with a red edge and one red line in trouble (`plugCardState`: can't be used, a set path not found, the program stopped,
  failed to start, hit an error, reload to start; "In use" for a theme). The colour themes are a group below, each card
  with its light and dark colours as two small pages (`look` in `/api/plugins`: the checked colours of `plugin.json`).
  A card (or its name button, focusable) opens the plugin in one `<dialog>` (`plugDlgOpen`; Esc or × closes it, the
  focus goes back to the card): the trust text (a warning on top while code is off), about, note, error, the program's
  state and last lines, the settings (saved as you change them: a `secret` setting's field is never filled, "set"/"not
  set", Clear, leaving it empty keeps it; a `text` one has no found mark) and where it lives. The switch is a checkbox
  (`plugSw`, `.sw`). While the page is open and a plugin with `run` is on, the list is read again every 10 s
  (`readRuns`) for its program's state and last lines, repainting only what changed (cards, and the open dialog's state
  lines), so what is typed stays.

## via

- `via`: `POST /api/say` takes `via`, the id of a plugin that is on (else dropped, the message goes through); it is on
  the queue line, in `/api/queue/<name>` and on the turn's incoming log entry in `/api/log`, only where `from` is `you`
  and only in a plugin id's shape (`via_tag`). Members write both files, so it is a note, not a proof.

## Talk's voice

- Talk's voice (`speaker()` in `plugins/talk/page.mjs`, the Silero section of its `server.py`; Talk's README.md has the page side, the
  `voices`/`speak` calls and Silero's program, setup and limits) is tested by `test_talk_voice_page` and `test_silero_*`; the program
  that stays keeps Silero's Python with the model loaded, and `speak` asks it over `silero.sock` in the data folder, loading the
  model itself on any failure there (keep it so), and it runs only what its own settings name, never a path from the socket.
- `speak`'s `timeout` is 60 s plus the program's `SILERO_WAIT`, and the page's deadline is over it: change them together.

## Voice input

- Whisper: the voice-input plugin (`plugins/voice-input/`: `plugin.json`, `page.mjs`, `page.css`, `server.py`); what it
  does, its calls and limits are in its README.md. Tests put a fake in the `bin` setting; never run the real whisper-cli
  or a model there.

## Telegram

- `plugins/telegram/` (no page part: a program that stays, which carries only the personal assistant: it sends the feed
  items of team `assistant`, member `lead`, and of other leads only `needs` ("<team> needs you: …", so the words of
  every team's `Needs you` go to Telegram), and nothing else; the needs that reached the phone since the human last
  wrote (Telegram's message id below that of what they wrote; each team's latest, of at most 5 teams; in memory) and the
  bot's message they reply to go with their next text as `said`, and the assistant's rules (`system_prompt`) let it send
  that answer to the team's lead with no second yes; a second thread reads the bot (`getUpdates`; its place is `offset`
  in the data folder, saved after each update was dealt with) and posts the human's text to `/api/say` for the
  assistant's lead with `via: "telegram"`, only from the configured id in the private chat, telling a missing or
  archived assistant from coteam's error text (`NO_ASSISTANT`); the program calls no other coteam route than that and
  the feed (it switches the bot's `has_topics_enabled` off, which earlier versions switched on; only `sendMessage` is
  waited for), and an `"always": "assistant"` turn part that asks for the summary it sends; its wording is `message()`;
  README.md has the rest; tests point it at a fake with `COTEAM_TELEGRAM_API`, which takes `http://127.0.0.1:<port>`
  only, and never at the real API).

## GitLab

- `plugins/gitlab/` (a program that stays, plus the calls `state`, `events`, `seen`, `titles`; its README.md has the fields, its plan is
  design/plugins/GITLAB.md): it reads GitLab through `glab api` with GETs only and keeps no token, stderr or comment text;
  nothing it reads reaches a member (no feed, log line or prompt note). `state.json` is written by the program only,
  `marks.json` and `titles.json` by the calls only. Tests use `tests/fake_glab.py` through `COTEAM_GLAB`, never the real glab.
- Merge request titles (design/plugins/GITLAB.md, "Merge request titles in the chat"): `titles` takes `{refs}`
  (`<host>/<path>!<number>`) -> `{ref: {title, state, draft, author, …} | false | null}`, your open ones from `state.json`.
  **A path from a chat's text goes into a glab address**: only a logged-in host, a checked path (no dot-only part) sent
  percent-encoded, and a number. Only a list that answered, or its project's 404, marks one `false`.
- Links in a chat (for a chip in the chat's header; the data is core's, `logs.mr_links`, as a plugin's program sees no logs or
  labels and starts anew for each call): `GET /api/mr-links/<member>?team=<id>` -> `{"links": [{"url", "labels"}]}`.
  - `url`: `https://<host>/<path>/-/merge_requests/<number>`, without a tail, one entry each; match it exactly with a row's
    `url` from `state` (no match: an unknown, merged or closed one). Only `msg` and `reply` texts are searched.
  - `labels`: every label it was mentioned in, as the chat's filter counts them now (moves, deleted labels), `""` for none.
    With `coteam.chat().topic`: `""` (All) takes every link, `"none"` those with `""` among the labels, an id those with it.
  - Ask when the chat shown changes and on `tick` while it is shown: a repeat reads only what the log grew by (a few ms). A
    change of the label filter needs no request. An archived team and a fired member read the same; a log that can't be read
    gives no links (an unknown team or a bad name is a 400, as on the other routes).

## Jira

- The page (`page.mjs`, `page.css`) is a copy of GitLab's under its own names (`.ji…`, ids `ji-opts`, `ji-opt-<n>`): a fix
  to one plugin's list, keys, redraw or "Give to…" is made in the other by hand. `describe` is asked when the member is
  chosen; a close, a step back or another ticket drops its late answer.
- `plugins/jira/` (a program that stays, plus calls; its plan is design/plugins/JIRA.md). It shares nothing with
  `plugins/gitlab/`: a plugin's folder works by itself. It runs `acli jira auth status`, `project list`, `workitem
  search` and `workitem view`, no other command; only named fields of an answer are taken (acli puts the human's email in them), and acli's
  error text is read for `unauthorized` and for "issue does not exist or you do not have permission to see it" alone.
  JQL holds only checked keys and numbers. `state.json` is written by the program only, `marks.json` and `titles.json`
  by the calls only. Tests use `tests/fake_acli.py` through `COTEAM_ACLI`, never the real acli.
- The calls (the fields: its README.md): `state` -> `{problem, site, ok, since, last, projects, rows}`; `events` -> `{events,
  more}`, each once; `seen` takes `{key: newest}` of the rows shown; `describe` takes `{key}` -> `{text}`, the whole
  "Give to…" text (the page adds nothing of the ticket's: `coteam.draft(team, member, text)`), read at the click and
  stored nowhere. The page groups rows by `category` (`indeterminate` is "In progress", the rest "To do") and keeps the
  order it got (news first, then last changed).
- Ticket titles (design/plugins/JIRA.md, "Ticket titles in the chat"): `titles` takes `{keys}` -> `{key: {title, status,
  category, priority, type} | false | null}`, for at most 100 keys of the `projects`; `false`: not there for you; `null`:
  not read. Only a search that answered, or acli's "does not exist" for all of it, marks a ticket `false`. `titles.json`
  holds the site, what was read and when the last searches ran (30 in 10 minutes); another site empties it.
- Merge request titles in the chat (the end of GitLab's `page.mjs`): `meant()` is the one rule for which project a number
  means; `draw` gives every match its own `span.gk-slot`, settled in place when the chat's links (the chip's one read),
  the titles or the open list change, so core redraws nothing. Classes start with `gk`; `.under` with such a list is
  a column, and GitLab's list takes `order: 1`, below another plugin's.
- Ticket titles in the chat (the end of `page.mjs`): `coteam.tokens` with the project keys of `state` (kept with the
  site in `localStorage` `coteam.jira`); `titles` is asked for the lists within a screen of the log, one call at a time.
  Its own classes start with `jk` (the chat already means something by `.more`). The card takes no pointer.

## Sentry

- `plugins/sentry/` (a program that stays, plus the calls `state`, `events`, `seen`, `choose`, `titles`; its README.md has the
  fields, its plan is design/plugins/SENTRY.md). It shares nothing with the other plugins. It runs `sentry org list`,
  `project list`, `issue list` and `api` GETs, in the forms the plan tried (`tests/fake_sentry.py` exits 2 on any other):
  never `issue view`, `--verbose` or `auth`. **Before a form is added, ask: some answer 500, `--verbose` prints the token.**
- Before projects are chosen only the two lists are read. A newly ticked project is only recorded. A failed poll changes
  nothing but since when and why.
- Only named fields of an answer are kept (no event contents, comment, culprit, metadata or email; an assignee known
  only by email has no name). `state.json` is written by the program only, `choice.json` by `choose`, `marks.json` by
  `events` and `seen`. "Many at once" is `events`' rule, not the program's or the page's.
- Titles for a chat (design/plugins/SENTRY.md, section 3): `titles` takes `{refs}` (short ids and issue links, as
  written) -> `{ref: {…} | false | null}`. Listed errors come from `state.json`; `titles.json` (written by `titles`
  only) holds the rest and when the calls were made. A short id is one `shortids` GET; known numbers go many at once
  into `issue list`'s `issue.id:[…]`; **never an `issue:` or `project:` search** (500). Only exit 60, or a list that
  left out one never read, marks one `false`. A dash-less project's digits-only id (`SHOP-12`) is Jira's until
  Sentry knows it (`state`'s `known`).
- The page part (`page.mjs`, `page.css`; tests in `tests/test_sentry_page.py`) is a copy of Jira's with its own names (`sn`…),
  shared with nothing: a fix there belongs here too. The project boxes are its own nodes in the dialog
  (`coteam.add("settings", …)`); saves run one at a time and each sends every tick. `state` and `choose` answer the same, so
  they share one queue. In chats `draw` hands out a node that is plain text until the call `titles` (or a row) has the error;
  for the shape a Jira key has (`SHOP-12`) it returns nothing unless Sentry already knows it. "Give to…" builds its text on the page, the title last and quoted as a program's words.
