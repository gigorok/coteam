# Sentry plugin: plan

The human wants to see **new errors and errors that came back**. A third plugin by the pattern of `plugins/gitlab` and
`plugins/jira`: a status bar item with a list, notifications, "Give to…", and Sentry links and short ids in chats
becoming links with a title line and a card. It stands alone (own code, nothing shared), standard library only, only
reads Sentry through the installed `sentry` program with the human's login, tells no agent by itself, costs no tokens.

**Main decisions:** the list is the unresolved errors of the projects chosen in the plugin's settings, the human's own
on top (decided); a regression is read from the server's own activity feed, not guessed; a poll is two calls;
`sentry issue view` is never run, because it fetches the latest event; four branches, the first two give the bar and
the notifications.

Checked on 26 Dec 2026 with `sentry` 0.45.0 against one older self-hosted server (one organization, 22 projects), about
55 read-only calls. Not checked: sentry.io, two organizations, a server that does not answer (see section 2).

## 1. How "came back" is known

**The organization's activity feed:** `sentry api "/api/0/organizations/<org>/activity/?per_page=25"` (1.1 s, 85 KB;
100 entries: 2.3 s, 350 KB). Entries come newest first with a rising `id`, a `type`, `dateCreated` and the `issue`
(`id`, `shortId`, `title`, `status`, `project`, `count`, `userCount`, `firstSeen`, `lastSeen`, `level`, `permalink`).
Sentry itself writes **`set_regression`** when a resolved issue gets a new event (7 among the last 100 entries, which
span 11 days; `data.version` names the release; no user). The feed also has `set_resolved`, so a row leaves at once.

- The plugin remembers the highest activity id it has handled. First run: only recorded. No repeat after a restart.
- If all 25 entries are newer than that id, it asks 100. More than 100 since the last poll (here: coteam closed for
  over a week) and the older ones are missed. Shortcut: no paging, as `sentry api` shows the next-page header only with
  `--verbose`, which prints the login token.
- **While coteam is closed:** nothing is lost within those 100 entries. On return the rows are in the list; only events
  younger than an hour are announced, as in the other plugins.
- Rejected: `is:regressed`, `is:new`, `substatus` and `priority` do not exist on this server (`is:` knows only
  assigned, for_review, ignored, linked, muted, reprocessing, resolved, unassigned, unlinked, unresolved). Watching for
  "resolved, then unresolved again" between two polls would need every resolved issue remembered, cannot tell a
  reopening by hand from a regression, and sees nothing that happened while closed.
- The feed also carries comment texts and assignees' emails: only the named fields of `set_regression` and
  `set_resolved` entries are taken.

## 2. The poll

Every 2 minutes, with a 20 s limit per call, for the chosen projects only (section 2a):

| Call | Gives | Time |
|---|---|---|
| A: the activity feed (section 1) | came back, resolved | 1.1 s |
| L: `sentry api "/api/0/organizations/<org>/issues/?project=<id>&project=<id>…&query=is:unresolved&statsPeriod=14d&sort=date&limit=100&collapse=stats"` | the list: unresolved, last seen first; a new error is a row not seen before | 1.6 s (100 rows, 105 KB) |
| M, every 10 minutes: the same with `query=is:unresolved assigned:me` and `statsPeriod=90d` | the human's own (44 here) | 1.2 to 1.5 s |

- **Cost:** about 66 calls an hour, about 3 s a poll. L is also what refreshes counts and drops resolved rows.
- **Projects go in as ids in the address, not into the search:** `project:[a,b]` in a search answers 500 on this
  server; the `project=` parameter works (17 ids tried). Without it one loud project outside the choice could fill the
  100 rows.
- A new error is found in L, not by a search of its own: it was just seen, so it is near the top. Shortcut: if more
  than 100 errors had events within one poll, some new ones are not counted; the bar then says "100+".
- **The 1,000 limit** (`--limit` at most): never reached, the plugin asks 100. With 100 rows back the bar says "100+"
  and the list's foot links to Sentry for the rest.
- **Rate limits:** this server sends no rate-limit headers; Sentry answers 429 with `Retry-After`. A failed poll
  changes nothing and the next one tries again.

| Case | What the program does | The bar |
|---|---|---|
| `sentry` missing | | `Sentry: sentry not found` |
| login ended | exit 10 in 0.2 s, "Not authenticated. Run 'sentry auth login' first.", no prompt with stdin closed | `Sentry: not logged in`; the list says: run `sentry auth login` in a terminal |
| server does not answer | not seen: the program ignores proxy variables and `SENTRY_HOST` once logged in, so it could not be faked. Exit codes 30 to 39 are API errors (a 500 gave 30) | every exit but 0 and 10 to 19, and a timeout: the last list, muted, with its time |

**What the program does on its own, and the switches the plugin sets for its calls only:**

| It does | Switch |
|---|---|
| Sends telemetry: on by default (its own `cli defaults` says so) | `SENTRY_CLI_NO_TELEMETRY=1` |
| Checks for a new version | `SENTRY_CLI_NO_UPDATE_CHECK=1`; none of the calls printed a notice |
| Caches answers (`org list` 0.16 s cached, 0.6 s fresh) | `SENTRY_NO_CACHE=1` |
| Guesses organization and project from the current folder (`.sentryclirc`, DSNs in `.env` and sources, the folder's name) and from `SENTRY_ORG`, `SENTRY_PROJECT` | always `<org>/` or a full `api` path; the working folder is the plugin's data folder; those two variables and `SENTRY_DSN` are taken out of the environment |
| Writes its own `~/.config/sentry/cli.db` on every call, also with the cache off, and renews its OAuth token there by itself | cannot be turned off without losing the login; it is the program's own file |
| `--verbose` prints the Authorization header unmasked; `auth status` prints 12 characters of the token | never run; `SENTRY_LOG_LEVEL=error`; stderr is dropped |

## 2a. How the projects are chosen

**What a plugin's settings can do today:** `plugin.json` may name settings of four kinds: `text` and `secret` (one
line, 500 characters), `file` and `program` (a path). They are saved as they change, reach the program at its start
and at every call, and a change restarts the program. A plugin's page part can also put controls of its own into its
dialog on the Plugins page (`coteam.add("settings", node)`, as Talk and Voice input do).

**The choice is a list of checkboxes in that dialog; no core change.** One per project (`sentry project list <org>/
--json`: `id`, `slug`, `name`, `isMember`; 0.7 s, read at start and every 6 hours), the ones the human is a member of
marked, and a button "Tick the 17 you are a member of". A change is saved at once through a call `choose` into
`plugin-data/sentry/choice.json` (written only by that call; the program reads it at every poll, so no restart).
Rejected: a `text` setting with slugs typed by hand needs no page code, but a typo silently matches nothing.

- **Before anything is chosen:** the program reads only the project list. No error is read, recorded or announced.
  The bar says `Sentry: choose projects`; its panel says the same, with a button that opens the Plugins page.
- **The first poll with a choice** only records. A project ticked later is recorded the same way: what it already
  has is not announced, nor a regression older than the tick.
- A chosen project that is gone or no longer visible shows as "not found" in the dialog and is skipped.

## 3. Short ids and links in chats

- **Shape:** `<PROJECT SLUG IN CAPITALS>-<suffix>`, the suffix 1 to 6 of `0-9A-HJKMNP-TV-Z`. Slugs are
  `[a-z0-9][a-z0-9_-]*`; 13 of 22 have a dash inside (`SHOP-API-3F`). The pattern is built from the project list (all
  visible projects, not only the chosen), so only a word that begins with a real project is looked at. Capitals only.
- **Look-alikes:** `WEB-APP` has a valid suffix. So `draw` gives the plugin's own node that looks and copies like the
  text, and it becomes a link only when Sentry has that id. Not found stays text, with no "not found" line.
- **Finding one:** `sentry api "/api/0/organizations/<org>/shortids/<ID>/"`, **one id a call** (0.8 s, 1.2 KB, no event
  data). Missing: exit 60, `{"detail": "The requested resource does not exist"}`. There is no many-per-call form: the
  `issue:<id>` search answers 500 on this server. Once an id's number is known, refreshing is many a call:
  `issue.id:[…]` (20 in 2 s; resolved ones come too, missing ones are left out, none found is 0 rows with exit 0).
- **Links:** `https://<host>/organizations/<org>/issues/<number>/`, host and organization taken from a `permalink` the
  server returned. The number goes into `issue.id:[…]`. Shortened to the short id once known; a link with a tail
  (`events/…`, `?…`) stays as written.
- **Against Jira keys:** core gives an overlapping word to one plugin only, and a `draw` that returns nothing lets the
  other try. A Jira key cannot hold a dash before its number and core refuses a match beside a dash, so `SHOP-API-12`
  and `WEB-9-3F` can only be Sentry's. The one shape both could claim is a dash-less project with a digits-only suffix
  (`SHOP-12`; 3 of 65 ids here have such a suffix, 9 of 22 projects have no dash). There **Sentry claims only an id
  it already knows** (in its list or cache), so Jira keeps its keys and an unknown one stays text or Jira's.
- **Cache** as in Jira: `titles.json`, written only by the call `titles`; unresolved 15 minutes, resolved or ignored a
  day, not there a day; 2,000 kept; at most 8 first-time lookups a call and 60 calls in 10 minutes.

## 4. What the list and a notification say

Fields used, all free in A, L and M: `shortId`, `title` (cut to 300), `project.slug`, `count`, `userCount`,
`firstSeen`, `lastSeen`, `level`, `status`, `permalink`, `assignedTo.name`, `isUnhandled`, and the release of a
regression.

- **Bar:** `Sentry: 42 errors, 3 new, 1 came back`; the new and came-back part in colour.
- **Groups (decided):** "Assigned to you" on top (from M), then "Others" (from L); in each, last seen first. At most
  100 rows, the human's own first.
- **A row, two lines.** Line 1: a level mark, the short id, the title; at the right the count and the users. Line 2:
  the project, a mark "new" (first seen in the last 24 hours) or "came back 5 min ago in 4.2.1" (for 7 days), last
  seen, the assignee's name.
- **Notification:** `Sentry: came back in shop-api`, body `SHOP-API-3F` and the title cut to 120 characters.
- **"Give to…":** our words, the link, short id, title, project, level, counts and times. Nothing is sent by itself.

**Privacy.** A title is the error's text and can hold personal data. It is shown to the human only and kept in
`plugin-data/sentry` (locked for members); it reaches an agent only if the human sends the "Give to…" text. Never read
or stored: event contents (request, user, headers, stack), so no `issue view` (it always fetches the latest event),
`issue events`, `event`, `explain`, `plan`; nor `metadata`, `culprit`, comment texts and any email (`assignedTo.email`,
the feed's `user` and `assigneeEmail`). A test plants all of these in the fake's answers and looks for them.

## 5. What is announced, and "many at once"

Decided: new errors and ones that came back, in the chosen projects, of every level.

- **Up to 3 in a poll:** each its own notification, with its title.
- **Many at once:** more than 3 in one poll, or more than 3 already announced in the last 10 minutes, gives **one
  notification for all of them**: `Sentry: 14 new errors, 2 came back`, body `shop-api 9, shop-web 5, pay 2` (the
  projects with their counts, no titles). While it goes on, at most one such notification every 10 minutes, each for
  everything gathered since the last. A bad deploy with hundreds is then a few notifications.
- The rule lives in the `events` call, which hands each event out once and keeps the times in `marks.json`.
- Events older than an hour are never announced; the bar and the list show them anyway.

## 6. Steps

1. **`back-sentry`** (@back, M): `plugins/sentry/` with `plugin.json` (`run: true`, no settings of its own), `server.py`
   (`run`; calls `state`, `events`, `seen`, `choose`), `README.md`. `tests/fake_sentry.py` (through `COTEAM_SENTRY`)
   answers from a folder of JSON files, has modes exit 10, exit 30 and slow, writes down every command line, its
   environment and folder, and fails on anything but `project list`, `org list` and a plain `api` GET.
   `tests/test_sentry.py`: nothing is read before a choice; the first poll with a choice and a project ticked later
   are silent; a new one and one that came back, each once and not after a restart; a resolved one leaves; only chosen
   projects are asked and shown; the human's own on top; 3 events, 4 events, and a storm over several polls; the
   planted personal data is nowhere; the switches are set and the three variables gone; the three failure cases.
2. **`front-sentry`** (@front, M, after 1): the bar item, list, notifications, "Give to…", the checkboxes in the dialog,
   with class names and element ids of its own. Check: Chrome light and dark and a WKWebView snapshot with all three
   plugins on; choosing, and the bar before a choice.
3. **`back-sentry-titles`** (@back, S to M): the call `titles` and its cache; the fake learns `shortids` and
   `issue.id`. Tests: found, missing, a look-alike; the limits; no `issue:` or `project:` search is ever made.
4. **`front-sentry-titles`** (@front, M, after 2 and 3): the tokens, lines and card. Check: `SHOP-API-3F`, `WEB-APP`
   (text), `SHOP-12` with Jira on and off, a link, all three plugins on one message.

**Left out:** event contents and stack traces, Seer, resolving or archiving from coteam, performance issues and
alerts, paging past 100, several organizations (written for all that `org list` returns, tried with one), lower-case
ids, a filter by level.

## Decided by the human

- The list shows the unresolved errors of the projects chosen in the plugin's settings, the human's own on top.
- New errors and ones that came back are announced, in the chosen projects; many at once give one notification.

## Questions for the human

1. **Titles in notifications**, which can show an error's text on a locked screen: the title cut to 120 characters
   (recommended, as GitLab and Jira do), or only the project and the short id.
2. **The title in the "Give to…" text:** yes (recommended: it is what tells the agent which error it is, and you read
   the text before sending), or the link and the id only.
