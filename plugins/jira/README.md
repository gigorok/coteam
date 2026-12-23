# Jira

Shows you the open tickets assigned to you, and announces three events: a ticket assigned to you, a new comment on one by someone else,
and a status changed by someone else. It also gives the titles of the tickets a chat names. Off until you switch it on on the Plugins page.

It needs [acli](https://developer.atlassian.com/cloud/acli/), Atlassian's command line tool, logged in (`acli jira auth login`).

**It only informs.** It runs `acli jira auth status`, `project list`, `workitem search` and `workitem view` and no other command, so nothing is ever written
to Jira. No agent is told and no tokens are spent. Your login stays inside acli. acli puts your email into its answers: the plugin takes
named fields only and keeps no email, no comment text and no description. What it remembers (keys, titles, statuses, priorities, types,
comment numbers, the keys of your projects) is in `plugin-data/jira/`, which members can't write.

**"Give to…"** reads the ticket's description at that moment and puts its first 1,500 characters into the member's message box, quoted and
marked as text written by others. Nothing is sent until you send it.

**This code runs with full rights**, as you. Only turn on code you trust. This one ships with coteam.

## How it works

- A poll every 2 minutes after the last one ended, one call at a time: your tickets, which of them moved, their comments, and, only when a
  ticket is new in the list or changed status, a search that tells whether you did it yourself. The site's name is asked at every poll.
- The first poll only remembers: nothing that was already there is announced.
- A poll that fails changes nothing, so nothing is forgotten or announced twice.
- What you did yourself is not announced. Where you and someone else both changed one ticket between two polls, it stays quiet.
- A ticket you made for yourself is not announced as assigned.
- A ticket that someone closes or takes away just leaves the list, silently. It is still remembered (200 of them): given back to you it is
  "assigned", opened again it is "status changed".
- Only comments made after the plugin first saw a ticket count.
- The list of your projects is read when the program starts and every 6 hours. A list that can't be read, or comes back empty, leaves the
  one it had; it is asked again at the next poll. A project you just got is known within 6 hours.
- Limits: the first 100 tickets; where a ticket has more comments than acli gives, it says "new activity" and announces nothing; one Jira
  site.

## On the page

The status bar says how many tickets there are and how many are in progress; with news, how many have it, with a blue square. A click
lists them: In progress (Jira's whole category) on top, then To do, those with news first. News stays while the list is open and counts as
seen once it was opened. "Give to…" picks a team and a member, reads the ticket (about a second) and puts it into that member's message
box; you send it yourself. ↑ and ↓ move, Enter opens, Tab reaches "Give to…", Esc goes back and then closes. A narrow window shortens the
item: below 1400 px without "in progress", at 1000 px and below only what is new.

In the chat, a key of a project you can see (also written as its browse link) is a link with a dotted line, and under the message there is
a line for each ticket: key, title, status; the first four and "and N more" where there are more than five. Hover or keyboard focus on a
key shows a card with the full title, status, type and priority (Esc, a scroll or leaving closes it); a click opens the ticket. Titles are
asked only for lists near the screen. Not logged in: the links stay and the lines go. Keys in code and in other links are left alone.

## The page's calls

Every title and name below is Jira's text, which anyone may have written: show it as text only.

`state` answers:

```
{"problem": null | "acli" (not found) | "login" (not logged in),
 "site": "example.atlassian.net" | null, "ok": bool, "since": not answering since | null, "last": last good poll | null,
 "rows": [{"key": "SHOP-12", "title", "url": "https://<site>/browse/<key>",
           "status": its name, "category": Jira's: "indeterminate" (the In Progress group) | "new" | other (To do),
           "priority": its name, on every row, "type": its name,
           "assigned": given to you, "was": the status when you last looked | null, "comments": new ones by others,
           "activity": new ones that could not be counted, "newest": the id `seen` takes, 0 where there is no news}]}
```

Rows with news come first, then last changed first; group them by `category`, keeping that order. Times are ISO 8601 in UTC. Before the
first poll `rows` is empty and `last` null. While Jira isn't answering or the login is gone, the rows are those of the last good poll.

`events` answers `{"events": [...], "more": n}`: the events no page was given yet, at most 3, and how many more there were. Each is handed
out once, and one older than an hour never: `{"id", "ts", "kind": "assigned" | "comment" | "status", "key", "title", "url", "status"}`,
plus `count` (comment).

`seen` (the list was opened) takes `{key: newest}` of the rows it showed, and answers `{}`: that news is gone, later news stays.

`state` also has `"projects": ["SHOP", "WEB", …]`, the keys of the projects you can see (`[]` until they were read). A word is a ticket
only when the part before its number is in it.

`titles` takes `{"keys": ["SHOP-12", …]}` (the first 100 that look like a key of a known project; the rest are dropped and are not in the
answer) and answers `{"SHOP-12": {"title", "status", "category", "priority", "type"} | false | null}`: `false` is a ticket that isn't
there for you; `null` wasn't read, as Jira didn't answer or the searches of the last 10 minutes are used up, so ask again later. The
others are asked in one search. A title is kept for 15 minutes, a done ticket's for a day, a "not there" for an hour; while it can't be
read again, the old one is answered. Your own open tickets come from the list. At most 30 searches in 10 minutes and 2,000 tickets kept.
The URL is `https://<site of state>/browse/<key>`.

`describe` takes `{"key"}` of a listed row and answers `{"text"}`: the whole text for the member's box (the link, the title, and the
description quoted, or that it could not be read). A key that is not in the list is an error.

## For the code

`server.py run` is the program that stays and writes `state.json`; the calls write only `marks.json` and `titles.json`. Tests stand in for acli with
`COTEAM_ACLI` (`tests/fake_acli.py`, `tests/test_jira.py`); never run the real one in a test.
