# Topics and filing

The human's threads in a member's chat: `topics.py`, the pick in `turns.py`, the tabs and moves in `topics.js`.

## Topics

- Topics: the human's threads inside one member's chat; the member keeps one session and context, topics only sort.
- The list is `topics.json` in the team's run folder (members can't write it), `{id, name, member, created, closed}`
  (`id` 8 hex, `closed` a time or null), written under a lock beside it (`topics.lock`, not in the member-writable
  `locks/`); `POST /api/topic` creates (`member`, `name`; replies `id`) or, with `id`, renames and/or closes/reopens
  (`name`, `closed` bool); `/api/members` serves each member's own as `topics`, adding `last`, `answered` (last result
  for the human, null if none), `answers` (the times of the last 20 such results, newest first: the page counts those
  newer than what it has seen), `queued`, `running` (`last` and the answers are cached by the log's inode, size and
  mtime).
- Each member also has `answers`, the same for answers with no topic (the All tab's count; `[]` for a fired member or an
  archived team), counted as the tree's badge does: any of the lead's results, another member's only for a turn the
  human's line started (a turn on a member's reply is marked `you` too, but the badge skips it; a member's turn on its
  lead's reply is the lead's).
- A queue line and every log line of the turn it starts carry `topic` (absent, not null, for a plain message):
  `/api/say` takes `topic` (one of that chat's; a closed one is refused, "reopen the topic first"), the turn's env has
  `COTEAM_TOPIC` (empty without one, so an inherited value never sticks), a member's `coteam say` stamps it on its line
  (not with `COTEAM_MEMBER=you`), and `tell_sender` sends the answer back in it; other members' chats carry the id but
  don't list it.
- `GET /api/log/<name>?topic=` gives that topic's entries (`limit` counts entries, `before`/`after`/`next` are still
  line numbers, `start` 0 once nothing older is left; `draft` null unless the topic in the draft file is this one, so a
  poll can't take the next turn's). Ids read from queue and log lines are shape-checked (members write them). Coteam's
  notes about no turn (spend cap, settings changes) have no topic.

## Filing

- Filing (automatic topics): a page message into a chat with open topics is filed by the member itself, in the turn that
  answers it, no extra call.
- `build_prompt` adds `TOPIC_NOTE` to the prompt (not the log) when the message is a plain one from the page (`from` you,
  `page: true`, no `fixed` (a Reply or a choice answer: `/api/say {fixed: true}`; stays in its topic), not a slash
  command), has a queue id and the member has an open topic: the open topics' ids and names, where it was sent, and a
  request to begin the answer with `<topic>id</topic>` before any tool call if it clearly belongs to another one, else
  no tag.
- A chat with no open topic gets no note (no tokens). Never a new topic.
- `split_topic` cuts a leading tag from the log, the reply and the draft (`tag_pending` holds back a draft that is still
  only a tag, by `TAG_START`, which is `TOPIC_TAG`'s own pieces each cut short; the tag goes first, then `split_cuts`
  takes the blocks, so both can come together); the first valid tag (a draft, a text or the result) moves the turn: an
  unknown, closed or same topic is ignored, a turn the human has moved is left alone.
- Every log line of a turn the human started carries `turn` (its queue id, 12 hex; `turn_tag`, also on `drain`'s failure
  line, `drop`'s, the requeue error and Stop's, shutdown's and a background Stop's notices (`turn_mark`), so a later
  move takes them along), and `/api/say` replies it as `turn`.
- A move is `{topic: id or "" for none, by: "auto" | "you"}` in `<name>.moves.json` of the run folder, one file and lock
  per member (queue ids are unique only within one queue; a damaged file is never saved over), keyed by turn; the log
  keeps where a line was written, `eff_topic` says where it is now, which `read_log`, `log_marks` (so unread, `last`,
  `answers`, badges) and the draft follow, the draft by the `topic` and `turn` in its file when it is served.
- `<name>.topic` holds the topic the running turn started in and its id (`turn_state`); `turn_topic`, which Stop,
  `running` and `say_topic` use, works the current topic out from the moves, so a pick or a move rewrites nothing.
- Stop reads it under the queue lock, the moves without a lock (atomic replace), and `move` takes the topics lock, then
  the member's queue lock, then its moves lock (`schedules.post` queues under the topics lock, so the queue lock can't
  come before it), so a pick or a move happens wholly before or after a Stop and none is nested the other way; a pick
  (`by` auto) that finds Stop's `<name>.stopped` mark under that lock is not recorded (the human's move is).
- A queued line's topic is where its turn is now (`line_topic(line, moves)`: a message put back in the queue keeps its
  id, so a move since counts), for Stop's drop, the `queued` counts and the queue listing; `drop`'s match of a line with
  no id, and what `tell_sender` answers into, use the topic it was sent in.
- Stop reads the topic strictly (`turn_state(strict=True)`, `read_moves(strict=True)`: a missing moves file is no moves,
  an unreadable one, a record that isn't well formed or a `.topic` file whose lines aren't a topic id and a turn id (or
  empty) is an error, as for `move`, which never saves over it): where it can't tell, it still stops the turn, drops
  nothing and says so in its log line.
- `POST /api/move {name, turn, topic}` (the human's, any turn whose incoming entry is in that chat's log, even one
  nobody filed; topic an open one of that chat, or ""/null for none; a closed one: "reopen the topic first") is final:
  the member's pick never replaces it, a move back to where it was sent too.
- Served entries: a moved turn's lines say their current `topic`; the incoming one has `filed: {by, from, to}`
  (`from`/`to` a topic id or null) where it is not where it was sent; reading the topic it was sent in gives that
  incoming entry alone, with `moved: {to, by}` instead of `filed` (a line pointing there, counted nowhere), and a move
  back leaves neither; All has the whole turn.
- `/api/members` has `moves` per member, a number that changes with every move in that chat (the page reads the open
  chat's log again).
- A member's `coteam say` stays in the topic its turn is in now (`say_topic`: the run folder's `<name>.topic`, which
  Claude's excluded `coteam say` can read; the environment's `COTEAM_TOPIC` where that can't be read, or for another
  team).
- Shortcuts: `COTEAM_TOPIC` stays the one the turn started with (it is the fallback where the run folder can't be read);
  a `say` already queued before the pick keeps the old topic; `moves.json` has no cap; a topic's read looks at every
  line of moved turns.

## The page: moves

- The page (topics.js): a moved message shows where it is now: a quiet line by it (`filedMark`: "Filed here automatically
  · from X" or "Moved here by you · …" in the topic it went to; "Filed in X automatically" or "Moved to X by you" in
  All), and where it was sent a one-line stub (`stubOf`: its start and "↪ moved to X", a link that opens that topic at
  the message; no answer, Reply or Pin there).
- The human's own sent messages that have a `turn`, in a chat with topics (`#log.has-topics`), have a Move button
  (`.mv-btn`, the Reply and Pin ones' kind) opening the topics popover with No topic and the open topics (`moveRows`; ✓
  where it is; a closed topic only where it already is) and `POST /api/move` from `moveTurn`; a move back is one more
  choice.
- `sendTo` posts `fixed: true` and the entry's `topic` (`openTopicId`: only an open one, the server still refuses a
  closed one: a Reply to its entry goes unlabelled, and its banner (`setReply`) leaves "in <topic>" off, until back's
  step 4; a choice's answer there is disabled instead) for a Reply (`replyTo`) and for a choice's answer, nothing else: the composer writes to the chat, whatever tab is open, and a plain message carries no topic (the member
  files it).
- A different `moves` (the open member's, from `/api/members`) than the one the drawn log was read at (`movesSeen`, per
  chat key) makes the next poll of the open chat read it from its first drawn line (`rereadable`, `cut`:
  `after=<oldest>`), draw again only from the first line that differs (`sigOf`) and put the reader's place back, so the
  draft, the open popover and a selection are never touched: the read waits while a text is selected in the log or the
  topics popover is open, and its answer is dropped (the next poll reads again) if one began, or Show older loaded
  lines, while it was out; a Show older whose answer came after a reread had drawn a move (`movesSeen` changed while it
  was out) is dropped and asked again from the same line, so a turn moved meanwhile is never drawn whole from it (it
  covers the jumps that page older lines too: `entryOf`); while the drawn log is behind the moves nothing counts as read
  (`readTopics`).
- An older server has no `moves` or `turn` and the page never reads again for it.

## The page: tabs

- A chat's topics (topics.js; see Topics above) are a filter row under its head: All (the whole chat; a line marks
  each change of topic) and one tab per open topic, with what doesn't fit and the closed ones in a `popover` menu; with
  no topics there is only + New topic in the head. A tab only changes what you read (log `?topic=`, kept nodes, scroll
  place, `chatKey(team, name, id)`).
- The composer, its draft (`chatKey(team, name)`), and the queue panel are the chat's, not a tab's: a message sent
  with a tab open carries no topic, and `sendMessage` then opens the chat on All (`openChat(name, "")`) pinned to its
  bottom, where it is; a chat always opens on All (from the rail, from Settings' ← Chat; no tab is remembered, the old
  `open` in `coteam.topics` is ignored); a tab click keeps a Reply being written (`openChat` clears it only for another chat); a closed topic has no
  Reopen bar (its menu entry reopens it); the queue panel lists every queued message and says nothing of topics.
- A tab's unread count is the `answers` times newer than its `seen` mark (`t/name/<topic>`: a time plus how many answers
  carried that second; `20+` when all 20 are), which `loadLog` (`readTopics`) writes once it has drawn a log asked for
  after they were known, on the topic's tab, or in All when every unread one is inside the drawn window.
- All's tab counts the member's `answers` with no topic the same way, by a mark `t/name/all` that starts at what
  `t/name` has passed, 1 s allowed for a result stamped after its message (`allCount`), and is written in All under the
  same drawn-window rule.
- The member's own mark `t/name` (the tree's and dashboard's dot) follows only drawn messages (`readLog`) and waits
  while any topic or All is unread; needs-you comes only from a loaded log. The open tab and the topics with an open
  question are in localStorage `coteam.topics`.
