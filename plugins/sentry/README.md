# Sentry

Shows you the errors of the projects you choose: the ones assigned to you, the ones that came back after they were resolved, and new
ones. It announces two events: an error that came back, and a new one of level `error` or `fatal`. Off until you switch it on on the
Plugins page, and it reads no error until you have chosen projects there.

It needs the [`sentry`](https://cli.sentry.dev) command, logged in (`sentry auth login`).

**It only informs.** It runs `sentry org list`, `sentry project list`, `sentry issue list` and `sentry api` (GET), and no other command,
so nothing is ever written to Sentry. No agent is told and no tokens are spent. Your login stays inside `sentry`: the plugin reads no
token and keeps none of its error output. It never reads an event's contents (request, user, stack), and from what Sentry answers it
takes named fields only: no email, comment text, culprit or metadata. What it remembers (short ids, titles, projects, levels, counts,
times, links, release versions, assignee names) is in `plugin-data/sentry/`, which members can't write. A title is the error's own text and can hold
personal data: it is shown to you, and reaches an agent only if you send it one.

**This code runs with full rights**, as you. Only turn on code you trust. This one ships with coteam.

## How it works

- A poll every 2 minutes: the organization's activity feed (what came back, what was resolved) and the unresolved errors first seen in the
  last 24 hours. Every 10 minutes also the ones assigned to you, and the state of those that came back. A new choice is read within
  seconds. The list of projects is read when the program starts and every 6 hours.
- The first poll with a choice only remembers, and so does the first one after you tick another project: nothing that was already there is
  announced.
- A poll that fails changes nothing.
- `sentry` is run with its telemetry, update check and cache off, and without `SENTRY_ORG`, `SENTRY_PROJECT` and `SENTRY_DSN`. It still
  writes its own files under `~/.config/sentry`.
- Limits: the first 100 projects of an organization (5 organizations), 100 errors a list; an error that came back while coteam was closed
  is missed once more than 100 other things happened in the organization since.

## On the page

An item on the status bar (news: came back first, then new; else how many are yours) opens the list: assigned to you, came back, new.
A long group is cut, its unread rows first ("and 39 more" opens it); a project with more than 10 new errors shows its 3 with most events. Opening the list marks
what it draws as seen. "Give to…" puts the error's facts and its title, quoted, into a member's message box; nothing is sent. The projects
are ticked in the plugin's dialog on the Plugins page and saved at once.

## The page's calls

Every title, name and release below is text others wrote: show it as text only. Times are ISO 8601 in UTC.

`state` answers:

```
{"problem": null | "sentry" (not found) | "login" (not logged in) | "choose" (no project chosen),
 "ok": false while Sentry isn't answering or the login is gone, "since": since when | null, "last": last good poll | null,
 "host": "sentry.example.com" | null (known once an error was read),
 "projects": [{"id": "shop/12", "org": "shop", "slug": "shop-api", "name": "Shop API", "member": you are in it,
               "chosen": ticked, "gone": true (chosen, and not on the server any more)}],
 "groups": {"assigned": {"count": rows of it, "more": true when there are more than were read}, "came": {…}, "new": {…}},
 "rows": [{"id": "shop/48213", "group": "assigned" | "came" | "new", "short": "SHOP-API-3F", "title", "project": "shop-api",
           "url": "https://…/issues/48213/" | null, "level": "error" | "fatal" | "warning" | "info" | …, "unhandled",
           "events": how many, "users": how many, "first": first seen | null, "last": last seen | null (null: Sentry didn't tell), "assignee": name | null (also where only an email is known),
           "new": first seen in the last 24 hours, "came": {"at", "release": "4.2.1" | null} (it came back in the last 7 days) | null,
           "unread": news you haven't seen, "newest": what `seen` takes, 0 where not unread}]}
```

The rows come group by group (assigned, came, new), in each the last seen first; an error is in one group only, the first that fits, and
`new` and `came` say what else it is. A group holds at most 100. Where a count is shown, `more` makes it "100+".

`events` answers `{"events": [...], "many": null | {...}}`; each error is handed out once, and never one that happened more than an hour
ago. Up to 3 at once:

```
{"events": [{"kind": "came" | "new", "id": "shop/48213", "short": "SHOP-API-3F", "title": at most 120 characters,
             "project": "shop-api", "url": "https://…" | null}], "many": null}
```

More than 3, or more than 3 already handed out in the last 10 minutes, comes as one, at most one every 10 minutes (until then both are
empty):

```
{"events": [], "many": {"new": 14, "came": 2, "projects": [["shop-api", 9], ["shop-web", 5], ["pay", 2]]}}
```

`seen` (the list was opened) takes `{id: newest}` of the unread rows it showed and answers `{}`: that news is read, later news stays.

`choose` takes `{"projects": ["shop/12", …]}`, **all** that are ticked now (also the `gone` ones still ticked), and answers as `state`
does. An id that isn't in `projects` is dropped. `{"projects": []}` chooses nothing.

## For the code

`server.py run` is the program that stays and writes `state.json`; of the calls, `choose` writes only `choice.json`, `events` and `seen`
only `marks.json`. Tests stand in for `sentry` with `COTEAM_SENTRY` (`tests/fake_sentry.py`, `tests/test_sentry.py`); never run the real
one in a test.
