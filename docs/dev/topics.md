# Labels (topics in the code)

The human's labels on a member's chat: `topics.py`, the pick in `turns.py`, the filter row and moves in `topics.js`. The page says
**label** (+ New label, No label, Move to a label, the automations' Label field); the code, the API, the CLI and `topics.json` say topic.

A label belongs to a turn (your message and all the member did to answer it) and only sorts what you read. One chat, one session, one
composer, one draft, one queue, one Stop, one unread mark: nothing is sent into, queued for, counted for or stopped by a label.

## The list and the label of a line

- `topics.json` in the team's run folder (members can't write it), `{id, name, member, created, closed}` (`id` 8 hex, `closed` a time or
  null), written under `topics.lock` beside it. `POST /api/topic` creates (`member`, `name`; replies `id`) or, with `id`, renames and/or
  closes/reopens (`closed` bool). Closed only means: out of the row (it shows there, tagged closed, while it is the one selected; ⋯ → Reopen), and never offered to the member. `/api/members` serves each member's
  own list as `topics` (its keys only: no counts, `last`, `queued` or `running`).
- A queue line and every log line of its turn carry `topic` (absent, not null, for none). `/api/say` takes `topic` on any message: one of that chat's, open or
  closed (nothing reopens a closed one; any other is refused, "no such label in this chat"). The page sends it only for a Reply or a choice's
  answer, to label it like the entry it answers. A plain message has none, whatever the page shows; an old queue line's `fixed` is ignored.
- A turn's `COTEAM_TOPIC` (empty without one), a member's `coteam say` stamps the label its turn is in now (`say_topic`; not with
  `COTEAM_MEMBER=you`), and `tell_sender` sends the answer back under it: the lead's final answer is found under the label of the question.
- `GET /api/log/<name>?topic=` gives that label's entries (`limit` counts entries, `before`/`after`/`next` stay line numbers; `draft` is
  null unless the draft's turn is in that label). Coteam's notes about no turn (settings changes) have no label.

- **The label of a line** (`label_of`, `topics.py`; used by `read_log`, the counts, the draft and the queue listing): where it is now
  (`eff_topic`) if that id is in this chat's list (open or closed), else none. An id of another chat's, or of a label that is gone, reads as
  none, and a served entry carries `topic` only when it is one of this chat's.
- `GET /api/log/<name>?topic=none` reads the lines with no label (notes about no turn too); `limit`, `before`, `after`, `next` and `draft`
  work as for a label. Shortcut: it parses every line.
- A read of a chat with a label, not a Show older (`before`), adds `counts: {all, none, by: {id: n}}`: the messages a turn answered (lines
  marked `incoming`, whoever sent them: `COUNTED`, `label_counts` in `logs.py`), each under the label it is in now, closed labels too;
  they add up to `all`. One pass over the lines with a substring test, parsing only those (20k lines: about 10 ms). Shortcut: a message
  still in the queue isn't counted, nor a line from before `incoming` was written. A message put back in the queue at
  CLI startup writes a second `incoming` row when it is retried, so a count may count a retry twice (counts are of attempts, not of
  messages).

- `POST /api/topic {id, delete: true}` takes the label out of `topics.json` (under the topics lock) and nothing else: its lines and
  moves keep the id and read as none (`label_of`); a move into it is refused ("no such label in this chat"); an automation that names it
  sends with no label (`post`) and its form shows "Missing label". A message queued under it runs with no label and gets no pick
  (shortcut).

- **The member's pick beside the human's choice:** a move record may have a third key, `auto` (an id): `move(by="you")` over a record
  made by `auto` keeps that pick there, and a pick arriving after the human chose is stored there too and changes nothing else (the
  choice stays final). `read_moves` takes the key (a damaged one is dropped, the record stays). The incoming entry of a turn with a record
  has `pick: {by, auto?}`: `by` is who the label is by (the page's dashed "auto" chip), `auto` is the pick, only while that label is
  still in the chat and differs from the label now.
- **The switch:** a member's `auto_label` in the roster (absent: on), `POST /api/topic-auto {name, on}`, served by `/api/members` as
  `auto_label` (bool). Off: `build_prompt` adds no `TOPIC_NOTE`, so no tag is read; labels already picked stay. It takes effect from the next prompt: a running turn that was already asked to pick can still file its
  answer. Shortcut: a member that
  writes a tag by habit afterwards shows it as text.
- **No label by choice:** `/api/say` `topic: ""` queues the line with `"nolabel": true` and no `topic`; `build_prompt` leaves the note out
  (null or absent `topic` is auto: the note, if the switch is on). Other values are refused as before.

- Creating a label whose name (spaces collapsed, case ignored) is already in this chat's list, open or archived, returns that label's id
  and makes none.

## Filing and moves

- A plain page message into a chat with an open label is filed by the member in the turn that answers it, no extra call. `build_prompt`
  adds `TOPIC_NOTE` to the prompt (not the log) when the message is from `you`, `page: true`, has no `topic`, is no slash command, has a
  queue id, and the member has an open label: the labels' ids and names and a request to begin the answer with `<topic>id</topic>` before
  any tool call if it clearly belongs to one, else no tag. A message with a label gets no note and its answer's tag is not read. Never a
  new label.
- `split_topic` cuts a leading tag from the log, the reply and the draft (`tag_pending` holds back a draft that is still only a tag; the
  tag goes first, then `split_cuts`). The first valid tag (draft, text or result) moves the turn; an unknown, closed or same label is
  ignored, and a turn the human has moved is left alone.
- Every log line of a turn the human started has `turn` (its queue id, 12 hex; `turn_tag`, also on failure, drop, Stop and shutdown
  notices), and `/api/say` replies it.
- A move is `{topic: id or "" for none, by: "auto" | "you"}` in `<name>.moves.json` of the run folder, keyed by turn, one file and lock
  per member (a damaged file is never saved over). The log keeps where a line was written; `eff_topic` says where it is now, and `read_log`,
  the queue listing (`line_topic`) and the draft follow it. `<name>.topic` holds the label the running turn started in and its id
  (`turn_state`); `turn_topic` works the current one out from the moves, so a pick or a move rewrites nothing.
- `POST /api/move {name, turn, topic}` (the human's; any turn whose incoming entry is in that chat's log; topic one of that chat's, closed
  too, or ""/null for none) is final: the member's pick never replaces it, and never picks a closed label (a move back to where it was
  sent too). `move` takes the topics lock, then the moves lock; Stop drops the whole queue and doesn't wait for it.
- Served entries: a moved turn's lines say their current `topic`; its incoming entry has `pick` (below; no stub where it was sent). `/api/members` has `moves` per member, a number that changes
  with every move. Errors say "label".
- Shortcuts: a `say` already queued before the pick keeps the old label; `moves.json` has no cap; a label's read looks at every line of
  moved turns.

## The page

- A chat's labels are a filter row under its head (topics.js): "Show", then chips with a count each (All, the open labels with a dot from
  their id, No label), the rest and the archived ones in a menu, + New label, Edit labels (`openLabelsDialog`, one `<dialog id="lbl-dlg">` in the chat view: a row per open label with its name
  field (a change renames), its count, Archive and Delete (the first click arms it, "Delete it?", the second sends `delete: true`); "New label" + Add; the
  archived ones under "Archived: …" with Restore and Delete; the checkbox for the member's `auto_label`. It draws again after each call; a members poll doesn't. A failed call is said inside the dialog (`dlgError`: #err is behind a modal) and the list is read again; the control that had focus is found again by its `data-k`, and on close focus goes to the row's Edit labels button).
  The page says "archived" for what the server calls `closed`. The counts are the server's `counts`, kept per chat (`topicCounts`, set by each read of the chat). `topic` in the page
  is "" (All), an id or `"none"` (No label, `?topic=none`). A chat with no labels has one button, "Labels", that asks for the first
  name next to a line saying what a label is. A chip only changes what you read (`?topic=`, kept nodes, scroll place,
  `chatKey(team, name, id)`). A chat always opens on All; no chip is remembered. When the row is too wide for the strip, in this order:
  the other labels go into More (oldest first), then "Show" goes, then + New label becomes the first entry of More, last the open chip
  shrinks (name ellipsized). While a new label is being named the field takes the open chip's place (it goes into More), replaces
  + New label, and shrinks too. More and Edit labels always stay.
- The suggested prompt (the CLI's guess, Tab takes it) is kept per label: roster `suggestions` `{label or "": {text, turn}}`, the label the turn
  ended in (filed or moved); a turn replaces or clears only its own label's, a stopped or failed one leaves none there. `/api/members` sends
  `{label: text}` without a deleted label's or one whose turn was since moved away, and `suggestion`, the newest turn's. The composer
  (`drawSuggestion`) shows the chosen label's (a pick, else the filter), under All or a picked "auto" the newest.
- The composer, its draft (`chatKey(team, name)`) and the queue panel are the chat's. "Label: auto ▾" (`#lblbtn`, composer.js) is the label
  of the next message: unpicked it is the filter's (No label under No label), else auto, or No label while the member's `auto_label` is
  false (then no auto item); a pick (`labelPick`) is for one message, dropped by `openChat` and a send. `composerLabel()` is an id, ""
  (sent as `topic: ""`) or null (no `topic`: the member picks). A Reply carries its entry's label first, or `""` when the entry has none (it stays unlabelled); a send clears only the pick it used, and only in its own chat (a pick made while it was out stays); the button shrinks (200 px at most, the name ellipsized) so Send stays in view; a command (`/compact`, also the
  context panel's Compact button) gets the filter's, or the pick. `sendMessage` no longer opens All: the view stays and reads again. A choice's answer carries its entry's label too and leaves the
  filter as it is; a closed label has no Reopen bar (its menu entry reopens it).
- One unread mark per chat, `t/name` (the tree's and dashboard's dot, the "New" line): `readLog` moves it to the last answer drawn, under
  a filter too (shortcut: an unread answer under another label, older than the last one shown, is marked read with it). The row has no
  counts or marks. The browser's old `t/name/<topic>`, `t/name/all` and `coteam.topics` are no longer read or written.
- Your own messages (`from == "you"`, kind msg) carry a label chip in `.acts` before Reply (`labelChip`): a dot (`dotOf`, from the label's id)
  and its name; dashed with "auto" while `pick.by == "auto"`; a quiet "+ Label" for none. It shows while the chat has labels
  (`#log.has-topics`). With a `turn` it opens the popover (`labelRows`): the open labels (the current one even if closed; ✓ where it is),
  No label, a "New label…" field (Enter makes the label, then `POST /api/move`: two calls) and, when the entry's `pick` names a label,
  "<member> picked X. A label you choose stays." A move is `moveTurn`. A message with no turn (an older log), an automation's (the "[schedule] " prefix), and any message in an archived team or a fired member's chat have a static chip (no menu), only with
  a label; so has a peer's message (not the member's own answers). The menu opens above its button when there is more room there, and scrolls if neither side fits; "New label…" ignores a second Enter while it runs, and a name this chat already has (any case, open or archived) is that label, not a new one, so a retry after a failed move only moves. A rename or close that redraws the chip under an open menu closes the menu and focuses the new chip. There is no line between label groups in All and no "Filed in…" note (the server no longer sends `filed`). `drawChips`
  redraws a chip whose key (name, pick, the chat's labels) changed, after a members poll and a draw.
- A different `moves` than the one the drawn log was read at (`movesSeen`, per chat key) makes the next poll read the chat from its first
  drawn line (`rereadable`, `cut`), draw again only from the first line that differs (`sigOf`) and put the reader's place back, so the
  draft, an open popover and a selection are never touched: the read waits while a text is selected or the popover is open, and its
  answer is dropped if one began, or Show older loaded lines, meanwhile. A Show older whose answer came after a reread had drawn a move is
  dropped and asked again from the same line (`entryOf` too). An older server has no `moves` or `turn`, and the page never reads again
  for it.
