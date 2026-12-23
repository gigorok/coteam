# GitLab

Shows you your open merge requests and those waiting for your review, and announces four events: a failed pipeline on your merge request,
a new comment on it by someone else, a conflict on it, and a review asked of you. It also gives the titles of the merge requests a chat
names. Off until you switch it on on the Plugins page.

It needs [glab](https://gitlab.com/gitlab-org/cli), logged in (`glab auth login`). Every GitLab host glab is logged in to is watched.

**It only informs.** It makes `GET` requests only, so nothing is ever written to GitLab. No agent is told and no tokens are spent. Your login
stays inside glab: the plugin reads no token, keeps none of glab's error output, and keeps no comment or description text. What it remembers
(titles, project names, pipeline and job names, author names, comment numbers, and the titles of the merge requests a chat named) is in `plugin-data/gitlab/`, which members can't write.

**This code runs with full rights**, as you. Only turn on code you trust. This one ships with coteam.

## How it works

- A poll every 2 minutes, one call at a time: the two lists, and per merge request the request itself; its failed jobs once per failed
  pipeline; when it changed, its approvals or reviewers, and the newest 100 notes of yours that have comments. The hosts are asked of glab
  hourly.
- The first poll of a host only remembers: nothing that was already there is announced.
- A poll that fails changes nothing, so nothing is forgotten or announced twice.
- A merge request that left both lists is still remembered (200 per host): when it returns, only what is new is announced; a review
  asked of you again counts as new.
- `canceled` and `skipped` pipelines are not failures; failed jobs that are allowed to fail make it "passed with warnings".
- A draft waiting for your review is listed and announced only once it is no longer a draft.
- Limits: the first 100 of each list; a failed child pipeline shows as failed without job names; comments on merge requests you only review
  are not counted or announced.

## On the page

The status bar says how many merge requests there are and, in red, how many of yours have a failed pipeline, else how many need you. A
click lists them. "Give to…" picks a team and a member and puts a short request with the link (and the failed jobs' names) in that
member's message box; you send it yourself. ↑ and ↓ move, Enter opens, Tab reaches "Give to…", Esc goes back and then closes.

In a chat's header a chip counts the open merge requests that its messages link to ("4 MRs, 1 failed", with the status
bar's colours); with a label chosen, those from that label's messages. A click lists them, the ones that need you first;
"Ask here" puts the same request into this chat's box, not sent (not offered where the chat is read-only). Seen there
counts as seen. No chip when no link matches an open merge request.

## Merge requests named in a chat

`!123`, `group/project!123` and a written-out merge request link of a logged-in host are links with a dotted line, with a line under the
message for each (title, state, and the project where it says something) and a card on hover or keyboard focus. Which project a bare number
means: the one link with that number in this chat; else, as a guess marked "probably <project>", the project of at least 80 percent of the
chat's different merge request links (3 or more), else your open list's one with that number. A guess shows only once the merge request is
found there; two links with one number leave it text. The titles come from the call `titles`, asked for lists near the screen only.

## The page's calls

Every title, name and path below is GitLab's text, which anyone may have written: show it as text only.

`state` answers:

```
{"problem": null | "glab" (not found) | "login" (no host logged in),
 "hosts": [{"host", "ok", "why": null | "login" | "error", "since": not answering since | null, "last": last good poll | null}],
 "rows": [{"key": "<host>/<project id>!<number>", "host", "number", "title", "project": "group/name", "url": https link | null,
           "mine": true (yours) | false (to review), "author": name, null on yours, "draft",
           "pipeline": null | "failed" | "running" | "passed" | "warnings", "jobs": [names of the failed jobs, at most 10],
           "conflict", "comments": new ones since `seen`, "newest": the highest id of those or 0, "ready": may be merged, "approvals": how many approved (yours only),
           "review": your review is wanted, "approved_by_me"}]}
```

Times are ISO 8601 in UTC. `hosts` leaves out a host glab knows but was never logged in to; before the first poll it is empty and `problem`
is null. The rows of a host that isn't answering are those of its last good poll (`last`).

`events` answers `{"events": [...], "more": n}`: the events no page was given yet, at most 3, and how many more there were. Each is handed
out once, and one older than an hour never: `{"id", "ts", "kind": "pipeline" | "comment" | "review" | "conflict", "key", "host", "number",
"title", "project", "url"}`, plus `jobs` (pipeline) or `count` (comment).

`seen` (the list was opened) takes `{key: newest}` of the rows it showed, marks those comments as seen (never moving a mark back) and
answers `{}`.

`titles` takes `{"refs": ["<host>/group/project!123", …]}`, the merge requests a chat names, and answers `{reference: {...} | false |
null}`:

- an open one of yours (yours or to review): `{"state": "opened", "title", "draft", "author", "mine", "pipeline", "jobs", "conflict",
  "ready", "approvals", "review", "approved_by_me", "comments"}`, as `state`'s row has them;
- any other: `{"title", "state": "opened" | "merged" | "closed" | "locked", "draft", "author"}`;
- `false`: not there, or not one for you; `null`: not read (GitLab didn't answer, the time or the calls are used up), so ask again later.

A reference is answered only when its host is one you are logged in to (it has answered a poll), its path is letters, digits, `_`, `.`
and `-` in two or more parts (none of dots only, 255 characters at most) and its number has 1 to 7 digits; the first 100 such. The rest
is not in the answer. There is no URL: it is `https://<host>/<path>/-/merge_requests/<number>`.

The others are read by number, one list per project, 50 numbers each. An open one is kept for 15 minutes, a merged or closed one for a
day, a "not there" for an hour; while it can't be read again, the old one is answered. A host that isn't answering isn't asked, nothing
is asked while glab isn't found, and after a list times out that host's other projects are left for a later call. One call
spends at most 30 seconds, and there are at most 60 lists in 10 minutes; 2,000 titles are kept.

## For the code

`server.py run` is the program that stays and writes `state.json`; the calls write only `marks.json` and `titles.json`. Tests stand in for glab with
`COTEAM_GLAB` (`tests/fake_glab.py`, `tests/test_gitlab.py`); never run the real one in a test.
