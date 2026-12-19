# The page

`index.html`, `app.css` and its scripts: routes, the window, history, sizes. The chat is in `chat.md`, labels in
`topics.md`, Live in `live.md`, the Plugins page and `coteam` object in `plugins.md`.

## Files

- `index.html`: the page. Plain HTML with `app.css` and classic scripts sharing one global scope, in load order:
  `app.js` (helpers, API, overview poll), `rail.js` (dashboard, teams list, the Teams tree, team header, routing),
  `md.js` (markdown, links, choices, report cards), `chat.js` (the log, the header, the inspector), `search.js` (search
  and pins), `composer.js` (drafts, sending, attachments, commands), `topics.js`, `members.js` (the hire form and the CLI switch, the Activity, Artifacts and Live pages), `settings.js`
  (team settings panel, new team page, app Settings page with the theme, Automations); the server serves them from its
  `STATIC` route. No build step, no dependencies, no requests outside this machine (no web fonts).
- The server reads them from disk on every request, so a page-only change needs a reload, not a restart.
- A new API route is one line in one of server.py's tables (global: before the team switch; team: after it) plus its function.
  Every route in `POST_TEAM` refuses an archived team; a test loops over the POST tables.

## Hash routes

- `#/` dashboard, `#/teams`, `#/new`, `#/settings` (General).
- `#/settings/templates[/<name>|/+new]` (the list, a template's editor, a new one).
- `#/settings/assistant` (the personal assistant's name and character, or why there is none; see `settings.md`).
- `#/plugins`: see `plugins.md`. `#/automations`: see `schedules.md`. `#/live`: see `live.md`.
- `#/activity[/<id>]` (every team's journal, archived ones too; loaded on opening, not polled).
- `#/artifacts[/<id>]` (every team's `/api/files` and `/api/links`, loaded the same way, in a table with a preview panel
  that reads a text file's first lines from `/api/file`).
- `#/teams/<id>/<chat|settings|hire>[/<member>]` (the team view is the chat; the header's gear shows the settings and
  the tree's + Hire the hire form in its place).

## The window

- The window is an icon rail (`nav`), the Teams tree (`#tree`: folders, teams, each team's members, the quiet done and
  idle ones under Idle (N) (`teamRows`); folded teams in localStorage `coteam.treefold`, only the open team expanded by
  default; a Favorites group on top holds the starred live teams, which show only there, as ordinary rows (a folder they
  leave empty keeps its heading, as a drop target; a starred team is reordered there only among those of its folder; the
  current team's row is marked `aria-current` on settings, the hire form, or a chat with its members folded away, and
  shows even in a folded folder; its right edge `#treesize` resizes it, width in localStorage `coteam.treew`; app.css's
  `--tree` shows less where the page would get under 700px) and the view, which uses the whole width.
- On a chat, `drawInsp()` (chat.js) moves the lead's status, background tasks, pins and team facts into the inspector
  `#insp` on the right (fold in localStorage `coteam.insp`; a member's `plan`, from `/api/members`, is drawn by
  `drawPlan`, as a section there or, shut, a line above the composer; the tree row's count is from the overview's
  `plan`) and back, so nothing is drawn twice (`drawFacts`, rail.js, draws the facts as labelled rows there).

## The personal assistant

- A live team with id `assistant` (hardcoded) is the personal assistant. It is stored as a team and shown as one member,
  by two rules (app.js): its `lead` goes by the assistant's name (`asstName`: its team's name, else "Assistant"), set
  where members are loaded (`nameAssistant`, in `api()`: the overview with its feed, `/api/members`, `/api/live`); and
  "in which team" is empty for it (`inTeam`), lists of teams leave it out (`teamsOnly`) and where it is picked beside
  teams it comes first (`asstFirst`). Turned off (archived) it is in no list at all: `teamsOnly` drops the id, so it is
  not under Archived or on the Teams page. A new view that names a member's team, or lists teams, uses these.
- Its row is above the tree's "Teams" heading, in `#rail-asst` (`asstRow`, rail.js: a tinted card, no members under it; Pip in the accent colour,
  awake while its lead works or it needs you, the name and a second line in words: "Personal assistant", "Working, 2 min", "Needs you" with the count); its chat lights nothing on the rail. In that chat the header is Pip and its name, which
  the log's who column and drawn reply quotes say too (`whoOf`); a Reply writes "[Assistant]" whatever it is called
  (`sentName`), so a rename breaks no match.
- Activity's Member filter leaves it out beside other teams (its "lead" is not a lead): the From filter picks it.
  "Mentioning this member" still searches its journal. Live has one lane for it, first and never folded, with a heading only for its cap or unreadable files.
- In its chat the header's gear, and the inspector's Settings link, open `#/settings/assistant` (`setGear`, rail.js);
  that tab is all its settings (`docs/dev/settings.md`). `#/teams/assistant/settings` and `/hire` go there (`route()`,
  `location.replace`): its team form and hire form are never shown, and the page has no + Hire, Fire (it is a lead),
  Archive danger zone or star for it. Its cap links (`capHref`, `toCap`: the spend fact, the cap note's Settings, Live)
  open the tab on its cap field (`showCap(id)`).
- Its Details are one part, "About <name>" (`inspPlace`, chat.js, on every draw): the Settings link sits in that
  heading and `#t-facts` (Sandbox, Cap with the meter) under the rows; `#insp-team` is hidden, the rows leave out Folder,
  Branch and Groups, the status head says "Status". Under the message box there is no folder or branch (`drawTools`),
  and the hint has no "@ members" (`hint`, composer.js).
- Pip's pose says what all teams are doing (`pipState`, app.js: needs you > daily limit > compacting > working > idle);
  the drawings are the `#pip-art` template in index.html.
- With no such team the row's place holds Set up assistant (`asstSlot`), which creates it through `POST /api/teams`;
  turned off (archived), it holds a card "<name>", "Turned off", linking to the tab, where Turn on is; its chat URL goes there too (`drawTeamHead`); until its chat has a message, the static `#asst-hint` says what it is for (CSS shows it on
  `#log[data-nomsg]`, which loadLog sets only for a loaded log with no message; select() clears it).

## The polls and the header

- A chat has one header line: the team header is hidden there (it shows for a missing or unreadable team, or, with
  Details shut, a spend warning, which it shows alone) and `drawPanel` moves its gear, Restore and archived note into
  `#conv-head`.
- A fired member is off the page: not in the tree (no "Fired" group), ⌘K, Activity's filter and chips, Live, and a link to their chat opens the
  default one. Only an archived team (everyone fired) lists and opens its members, read-only. `/api/members` still lists them; the overview's
  `fired` is sent for archived teams only, and Live has no lane for a fired member of a live team. Files, logs and the ledger stay.
- The dashboard's Tokens card draws `over.days` and the flat `over.tokens` (`tokensCard` in rail.js): 7 daily bars of new tokens, rows by model
  that open to teams and members (`<details>`, open state in `tokOpen`, kept across polls). A number is new tokens, the cached ones beside it
  (`tokText`); no dollars. The chat header shows the member's "today / 7 days" the same way.
  The team daily limit (`cap_day`, `day_tokens`, `over`) is the one spend guard: `todayText`, `spendFact`, `meter`; a reached limit
  offers only a Settings link (`capActs`, no one-click raise). The page matches the server's "daily limit reached" and "usage unknown" texts.
- The dashboard, teams list, tree and team header all draw from one poll of `/api/overview` (the dashboard's Next
  automations card also reads `/api/schedules`, when the dashboard opens and then once a minute); the chat keeps its own
  `/api/members` and `/api/log` polls (the first load is `?limit=200`, the last 200 log lines; a Show older button loads
  `?limit=200&before=<start>`; polls use `?after=<next>`, all by line number).
- Unread answers are remembered in the browser's localStorage.

## History

- The tree's ‹ › and ⌘[ ⌘] are the browser's history, so only real navigation may add an entry: a rewrite or redirect
  uses `replaceState`/`location.replace`, and a chat has one URL, with its member. Anything that navigates (an @name
  chip too) sets the hash.
- Each entry's `history.state.from` is the page it was opened from (rail.js), so a `replaceState` on a page that reads
  it passes `history.state` on.

## Sizes and zoom

- Settings > General also has two text sizes (localStorage `coteam.uisize`, `coteam.chatsize`; the head script sets them
  before paint): the interface size zooms `html` (`--z`; ⌘+ ⌘− ⌘0), chat text is `--chatfs`.
- The chat background there is one `.bg-*` class on `#log` (localStorage `coteam.chatbg`, set by chat.js as it loads).
- Zoom doesn't scale viewport units or media queries, so app.css uses `var(--vh)`/`var(--vw)` (not in grid tracks, where
  WebKit gets them wrong under zoom: use %), index.html scales the px widths of app.css's top-level @media rules, and JS
  divides screen px (`clientX`, rects, `innerHeight`) by `uiZoom()` before using them as CSS px.

## What the page may load

- The page (`/`, index.html only) is served with `PAGE_CSP` (server.py): in browsers with Trusted Types it refuses
  `innerHTML`, and every browser refuses requests to other origins and scripts, styles, fonts or media from elsewhere
  (inline script and style, `blob:` audio and images, `data:` images stay allowed). `/api/file` keeps its own `sandbox`
  policy. A new outside resource needs the narrowest added source.
