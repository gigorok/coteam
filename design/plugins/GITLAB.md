# GitLab plugin: plan

A plugin that shows the human their open merge requests (MRs) and announces four events. It only informs: it never
wakes an agent, never writes to GitLab, costs no tokens, adds no command and no line to any agent's instructions.

**Recommendation:** one shipped plugin `plugins/gitlab/` (a program that stays, plus a page part), three small page calls
added to core's `coteam` object, no server change, no Mac app change in version 1. Three branches, sizes M, S, M.

Checked on 22 Dec 2026 with glab 1.89.0 against one self-hosted GitLab 19.6, read-only GETs only. Not tried: gitlab.com,
GraphQL (a query is a POST), a project with merged-result pipelines or merge trains.

## 1. Calls, cost, hosts, failures

All through `glab api --hostname <host> <path>` (GET), each with a 20 s timeout, stdin closed, one after another.

| When | Call | Gives |
|---|---|---|
| start, then hourly or after a 401 | `glab auth status` | the hosts with "Logged in to H as U": host and my username |
| every poll, per host | `merge_requests?scope=created_by_me&state=opened&per_page=100` | my MRs: `iid`, `project_id`, `title`, `web_url`, `draft`, `sha`, `updated_at`, `user_notes_count`, `detailed_merge_status` |
| every poll, per host | `merge_requests?scope=all&reviewer_username=<me>&state=opened&per_page=100` | MRs where I am a reviewer (same fields) |
| every poll, per MR of mine | `projects/<id>/merge_requests/<iid>` | `head_pipeline` (`id`, `status`, `source`, `web_url`, `detailed_status.group`); the lists do not have it |
| once per failed pipeline | `projects/<id>/pipelines/<pid>/jobs?scope[]=failed&per_page=100` | failed jobs: `name`, `allow_failure` |
| mine, when `updated_at` changed and it has notes | `projects/<id>/merge_requests/<iid>/notes?sort=desc&per_page=100` | `id`, `system`, `author.username` (the body is not kept) |
| when `updated_at` changed | mine: `…/approvals` (`approved_by`); reviewed by me: `…/reviewers` (my `state`) | approved; whether my review is still wanted |

- **Cost:** with 20 MRs of mine about 22 calls in a quiet poll, a few more when something changed: about 12 a minute.
  A call took about 1 s here (26 single GETs: 27 s), so a poll takes under half a minute. A pipeline that ends does not
  change the MR's `updated_at` (seen on 5 of 7), so the per-MR call can't be skipped. Shortcut: one call at a time; a
  single GraphQL query could replace them all later.
- **Rate limits:** gitlab.com allows 2,000 API requests a minute per user; a self-hosted GitLab has none unless its
  admin sets one (ours sent no `RateLimit-*` header). On a 429, an error or a timeout the poll ends for that host, the
  old state stays, the next poll tries again. No retries inside a poll.
- **Hosts:** every host `glab auth status` reports as logged in, each polled the same way (question 1). Here it lists
  two, one of them answering 401.
- **Logged out:** `glab api` exits 1, prints `{"message":"401 Unauthorized"}` and one line on stderr. **Offline:** exit
  1 in 0.2 s, "no such host" on stderr. The plugin shows only its own words, never glab's text:

| Case | The bar |
|---|---|
| glab missing | `GitLab: glab not found` |
| no host logged in | `GitLab: not logged in`; the list says: run `glab auth login` in a terminal |
| offline, timeout, 5xx, 429 | the last summary, muted, with its time: `GitLab: 5 MRs, 1 failed · 14:05` |
| one host of several fails | the working hosts' summary; a line at the foot of the list names the failing host |

## 2. What is remembered

In `plugin-data/gitlab/` (0700, already in `sandbox_locked`). Two files, one writer each:

- `state.json`, written only by the program that stays (a temp file, then a rename): the time of the last good poll per host,
  the rows for the page, a queue of the last 50 events with rising ids, and per MR (key `host/project_id!iid`) what was
  last seen: `pipeline` (id and status), `note` (the highest id of a comment by someone else),
  `conflict`, `review` (my review was wanted), `updated_at`.
- `marks.json`, written only by calls from the page: `announced` (the last event id handed to a page) and `seen` (per
  MR, the comment id at which the human last opened the list).

Rules:
- **First run** (no `state.json`, or a host seen for the first time): the poll only records; no events.
- An event is made when the fresh answer differs from the record; the record is then updated. After a restart the
  record is on disk, so nothing repeats.
- A failed poll changes nothing. An MR that left both lists in a good poll is
  still remembered (200 per host), so that its return announces nothing old.
- The page asks `events`; the call returns the events after `announced` and moves it in the same step, so two windows
  (the app and a browser tab) don't both announce. Events older than an hour are dropped, at most 3 per poll are
  announced ("and 4 more"): opening the laptop gives no burst.

**Events, exactly four:** (1) pipeline failed on my MR; (2) new comment by someone else on my MR; (3) my review
requested; (4) my MR got a conflict. Not announced: passed, approved, ready to merge, anything on MRs I only review.

## 3. Pipelines

- Only `head_pipeline` of the single-MR answer: GitLab's own choice of the latest pipeline for the MR's head, whether it
  is a branch pipeline (`source: push`) or a merge request one (`merge_request_event`, which covers merged results). The
  plugin does not compare shas or pick from the pipelines list. To check in step 1 on a merged-results project.
- Failed = `status == "failed"`. An event when (id, status) differs from the record and the new status is failed: a new
  push that fails is announced, a job retried in the same pipeline that fails again is announced only if a poll saw it
  running in between. `canceled` and `skipped` are not failures.
- **allow_failure:** the pipeline's status is then `success` with `detailed_status.group == "success-with-warnings"`:
  shown as "passed with warnings", no event. Job names come only from jobs with `allow_failure == false`.
- **Retried jobs:** the jobs call leaves them out by default (`include_retried` is false): only the last try counts.
- A failed pipeline with no failed job of its own (a child pipeline failed): the row says "failed" with the link, no
  names. Shortcut: the `bridges` call is left out.
- **Conflict** is `detailed_merge_status == "conflict"`; `has_conflicts` was false on every MR here, including that
  one. Many MRs read `unchecked` (GitLab checks lazily): the flag is cleared only by a definite other status, so
  `unchecked` between two `conflict` answers does not announce twice.

## 4. What core lacks

| Need | Core change |
|---|---|
| A list popover from the status bar | **None.** `coteam.add("status", node)` takes any node; Talk already puts a floating panel there. The plugin brings its button, panel and `page.css` (look copied from the limits panel), closes on Escape and outside click. |
| Notifications from a plugin | **`coteam.notify(title, body)`** in `plugApi`: in the Mac app the existing `notify` message (app/main.swift, unchanged), in a browser a toast card (`toastCard` takes title and body instead of team and member). Shortcut: the app wants a `hash`, so the page's current one is sent and a click brings coteam to the front where it was (question 2). A browser with no coteam tab open announces nothing; the Mac app's page runs while hidden. |
| The teams and members for "Give to…" | **`coteam.teams()`**: `[{id, name, members: [{name, display}]}]` from what the Teams tree already holds (`coteam.members()` knows only the open team). |
| Text into another member's box, no draft lost | **`coteam.draft(team, member, text)`**: adds the text (after an empty line when something is there) to that chat's entry in `drafts`, or to the box when that chat is open, then sets the route to it; `swapDraft` already saves the box being left. Nothing is sent. About 10 lines in composer.js. |

No new route, no manifest key, no CSP source (the page loads nothing from GitLab; no avatars).

## 5. Sandbox and safety

- The program runs like every plugin program: as the human, outside any sandbox. Nothing it reads reaches a member: no
  feed, no log line, no prompt note; the "Give to…" text exists only in the human's message box until they send it.
- The login stays inside glab. The plugin never reads glab's config file or a token variable, never passes
  `--show-token`, and keeps no stderr: errors become the fixed texts of section 1. Nothing secret is on a command line.
- Titles, project paths, job names and user names are untrusted: the page builds them with `h()`/`el()` only. A link is
  made only when `web_url` starts with `https://<a polled host>/`; otherwise the row has no link.
- "Give to…" text is ours plus the link and job names; a job name is cut to 60 characters of letters, digits, space and
  `._:/-`, at most 5 names. No title, no comment text. Example: `Pipeline failed on <link> (jobs: rspec 2/4, lint).`
- Tests reach glab only through `COTEAM_GLAB` (as `COTEAM_TELEGRAM_API` does for Telegram).
- Outside this plan, worth its own look: a member's own shell may already find `glab` and the human's login today.

## 6. Steps

1. **`back-gitlab`** (@back, M): `plugins/gitlab/plugin.json` (`run: true`, no settings), `server.py` (`run`: the poll
   loop of sections 1 to 3; calls `state`, `events`, `seen`), `README.md`, a line in `docs/dev/plugins.md`.
   `tests/fake_glab.py` answers from a folder of JSON files by path, with modes 401, offline and slow.
   `tests/test_gitlab.py`: first run announces nothing; each of the four events once; no repeat after a restart; a
   failed poll forgets nothing; warnings, retried and canceled; `unchecked` between conflicts; a timeout ends the poll;
   `events` hands each event out once; no token-like text in `state.json`.
2. **`front-plugin-api`** (@front, S; can run beside step 1): `coteam.notify`, `coteam.teams`, `coteam.draft`, the
   table in `docs/dev/plugins.md`. Tests: a draft in the target chat is kept and added to; the open chat's box likewise.
3. **`front-gitlab`** (@front, M; after 1 and 2): `page.mjs`, `page.css`: the bar item (`GitLab: 5 MRs, 1 failed`), the
   list (number, title, state chips in this order: pipeline failed with job names, conflict, review wanted, N new
   comments, running, ready to merge, approved; link), "Give to…" (team, member, then `coteam.draft`), `events` on
   every 10th `tick`. Chrome in light and dark, a WKWebView snapshot of the panel.

**Left out of version 1:** diffs, merging, approving, replying, a review page (not wanted); GraphQL; comments on MRs I
review; mentions and to-dos; a filter for bots' comments; child pipelines' job names; merge trains; issues; per-project
mute; a click on a notification opening the MR; notifications with no coteam page open in a plain browser.

## Open questions

1. **Hosts.** Every host glab is logged in to (recommended: nothing to set up; it means reading glab's status text), or
   one host typed in the plugin's settings.
2. **A click on a notification.** Brings coteam to the front (recommended for version 1: no app change), or opens the MR
   in the browser (a small Swift change and an app rebuild).
3. **Comments on MRs I review.** Not announced in version 1 (recommended: we can't tell cheaply which are for me), or
   announced like on my own.
4. **Draft MRs where I am a reviewer.** Listed, announced only once they are no longer drafts (recommended), or
   announced at once.
5. **Bots' comments** (coverage, deploy notes). Counted like anyone's (recommended; an ignore list only if it is noisy),
   or an ignore list from the start.

---

# Merge request titles in the chat: plan

The wish: `!123` in a chat says nothing; make it a link with a line under the message and a card, as Jira tickets have
(design/plugins/JIRA.md, second part; `coteam.tokens` in core). The plugin stands alone: what is like Jira's is written
again in `plugins/gitlab/`. **Three branches: S (core), M (@back), M (@front).** Decided by
the human: a number whose project is not certain is guessed by the chat's main project and marked "probably <project>".

Checked on 23 Dec 2026 with glab 1.89.0 against one self-hosted GitLab 19.6, about 25 read-only GETs.

## T1. Which project a bare number means

| # | Source | Is it certain? | Version 1 |
|---|---|---|---|
| a | A written-out link, or `group/project!123` (its host: the one a link with that path has, else the only logged-in host) | yes | link, line, card |
| b | A link with the same number in the same chat, the same message included (`logs.mr_links` reads the whole log, so a link written later than the number, or on a page not loaded, counts) and **exactly one** such link | yes in practice: 381 of 631 numbers have one, none has two | link, line, card |
| c | **The chat's main project** (decided): the project of at least 80 percent of the different merge requests the chat links, with at least 3 such links | a guess: right 275 times, wrong 8 (97 percent) on the real chats, each known link left out in turn; it covers 163 of 250 unlinked numbers | link, line and card, marked "probably <project>" |
| d | **The plugin's open list** has that number exactly once, and the chat has no main project (decided) | a guess | the same, marked |
| e | The remote of the team's or member's repo | a guess, and not built at all | no |

- **Two different links with one number in a chat:** nobody can tell, so plain text.
- **Why not the repo's remote (e):** it says where the team's code lives, not which project a number means (the lead
  chats name 11 projects). Only core could read it, outside the sandbox and from the roster's repo, never from a
  worktree's `.git` file; a plugin's program sees no team at all. A new core route and a git call for one more guess.
- **The guesses (c, d), as decided.** The main project is counted from the chat's own links (`mr-links`), on the page.
  The lead measured the threshold: at 100 percent 176 right to 1 wrong but only 111 numbers covered, at 70 percent 305
  to 19 and 208 covered; 80 percent and 3 links is the choice. A chat with no main project uses the open list when it
  has the number once; otherwise the number stays text. A guess is shown only when that merge request exists there
  (the `titles` call found it); if not, text. It always reads as a guess: "probably <project>" in the line and in the
  card. As the chat grows the plugin settles its nodes again in place: a link that appears later makes the number
  certain or moves it, and a changed main project changes or drops the guess.
- **Never a merge request:** `!important`, `!=`, `!` after a letter (core's edge rule), anything in code. A `!2` with no
  link is guessed like any other number, so an unrelated `!2` in a chat with a main project can get a "probably" line
  if that project has a merge request 2: the mark is what keeps it honest.
- A link with a tail (`/diffs`, `#note_1`) stays as written; it still tells the number's project.

## T2. What `draw` needs from core

`draw(word)` gets only the word, but a number's project depends on the chat. **One general change (about 6 lines):
`draw(word, at)` and `under(words, at)` get `at = {team, member}`, the chat the message belongs to.** `coteam.chat()`
is not enough: when a set changes, core also redraws the kept nodes of chats that are not open, and those would be
read with the open chat's links, which gives wrong titles. Jira ignores the argument.

Nothing else is needed, because the plugin owns its nodes:
- `draw` returns its own node for every bare `!123`, looking and copying like the text. The plugin makes it a link in
  place when the chat's links settle it, and takes the link away if they stop doing so. No redraw by core, so Jira's
  lines under the same message are not rebuilt.
- The chat's links come from `GET /api/mr-links/<member>`, which the plugin already asks for the open chat on `tick`.
  Nodes of a chat that is not open stay text until it is shown. Member chats work the same, each from its own log.
- Search hits, "Show older" and moved messages are drawn into the open chat, so `at` is that chat.

## T3. Reading

- **Call:** `projects/<path, percent-encoded>/merge_requests?state=all&per_page=100&iids[]=…`, one per host and project.
  The path form works; the top-level `merge_requests?iids[]=` ignores the filter, so it is never used.
- **How many:** 1, 20, 50 and 80 numbers each took 0.4 to 0.7 s. 100 in one address gave HTTP 502 twice (cause not
  looked for): **50 a call.** About 5 KB a merge request, as the description always comes (244 KB for 50).
- **Missing or hidden:** a number that is not there is left out (exit 0, also when none is there). A project that is
  hidden or absent answers 404 `{"message": "404 Project Not Found"}`: all its numbers are "not there".
- **Free fields:** `title`, `state` (opened, merged, closed), `draft`, `author.name`, `web_url`, `references.full`,
  `updated_at`. **Not free: the pipeline** (only in the single GET, 0.5 s each): a line shows it only for the human's
  open ones, from the poll.
- **Hosts:** the link names the host. Only hosts the plugin is logged in to are asked; another host's link stays a
  link, without a line.

## T4. Cache, limits, ages

As in the Jira plugin: `plugin-data/gitlab/titles.json`, written only by a new call `titles` (with a `titles.lock`);
the program that stays never writes it. Key `host/path!number`: `title` (300 characters), `state`, `draft`, `author`,
`read`, or not there. Open 15 minutes, merged or closed a day, not there an hour; the old one is answered while it
can't be read again. The human's open ones (theirs and to review) come from `state.json`'s rows, with pipeline and
conflict, at most 2 minutes old, and are not cached. 100 references a call, 2,000 kept, 60 glab calls in 10 minutes.
**New trust boundary:** a path from a chat's text now goes into a glab address. The call takes only a host from its
own list, a path matching `[A-Za-z0-9_.-]+(/[A-Za-z0-9_.-]+)+` and a number of 1 to 7 digits, and encodes the path.

## T5. Tickets and merge requests in one message

Two lists, each its plugin's own (four rows and "and N more" each). Core already puts them in the order their first
word appears in the message, so what is named first is listed first. No core change; @designer may want a fixed order,
which would be one.

## T6. Steps

1. **`front-token-chat`** (@front, S): `at` for `draw` and `under`, the table in `docs/dev/plugins.md`. Tests with a
   made-up token: the open log, a kept chat's nodes on a set change, a status panel's notes; Jira's tests unchanged.
2. **`back-gitlab-titles`** (@back, M, beside 1): the call `titles`, the cache; `fake_glab.py` learns the `iids[]`
   list, 404 and 502. Tests: found and missing mixed; a hidden project; 502 marks nothing; a fresh one makes no glab
   call; a bad host, path or number is dropped; 50 a call; the limits; open ones from `state.json`; only GETs.
3. **`front-gitlab-titles`** (@front, M, after 1, 2 and the human's yes to @designer's pictures): the pattern, the
   nodes, the guesses of T1 (one function that settles a number; no branch of its own), the lines and the card in `plugins/gitlab/page.mjs`, with class names of its own. Check: a number with one
   link, with two, with none in a chat with a main project ("probably"); the threshold (79 and 80 percent, 2 and 3
   links); no main project with the number once in the open list ("probably"), twice or not at all (text); a number
   the guessed project doesn't have (text); a later link settles a guess; a link that arrives after the number; a kept chat; `!important` and code; both plugins
   on one message; Chrome light and dark and a WKWebView snapshot; no height change when titles arrive.

## Decided by the human

- A number whose project is not certain is guessed by the chat's main project (80 percent of its different links, at
  least 3) and marked "probably <project>"; with no main project, by the open list when it has the number once; else text.
- A written-out link is shortened to `!123`, with the project in the line below.

No question is open.
