# Labels: the approved design and the steps to build it

A plan, no product code. Base: main d049ed0. Area: `docs/dev/topics.md` (labels are topics in the code), `chat.md`.

- **Part 1** is @designer's `design/LABELS-UI.md` copied in as text (branch `coteam-coteam-dev/designer-labels`, f511ee5).
  The pictures it names (`labels-ui/*.png`, about 9 MB) and the mock-up files stay on that branch.
- **Part 2** is what the human decided on 19 Dec 2026.
- **Part 3** is the work: what the server needs, then the page, one small branch each.

## Part 1. The design

Base: main at d049ed0. A plan and mock-ups, no product code. Today's pictures are from a scratch coteam with a fake CLI.

**In short.** Today a label is never shown on a message: you see tabs that look like separate chats, grey lines between groups, and a
sentence "Filed in Checkout automatically · from No label". The proposal: **the label stands on the message** as a small chip. A click
on it changes it; a dashed chip with "auto" was picked by the member. The tabs become a **filter** that says so, with counts and a
"No label" entry. The composer says what label the next message gets. One label per message.

### 1. Today: what is confusing or half-done

Pictures: `labels-ui/today-*.png`.

| # | What you see | Why it confuses |
|---|---|---|
| 1 | Tabs under the head: All, Checkout, Delivery (`today-all-light.png`) | Underlined tabs read as separate chats. Nothing says "filter" or "labels". |
| 2 | A message carries no label. In All, a grey line with the label's name stands above each group | You must look up to the last line to know a message's label. With mixed subjects there is a line before almost every message. |
| 3 | The first messages have no line, later ones get "No label" | The same state is shown two ways. |
| 4 | "Filed in Checkout automatically · from No label" | It doesn't say who filed it. "from No label" is on every such message and tells nothing. |
| 5 | The button to label a message is called **Move** (`today-move-light.png`) | "Move" suggests the message goes to another place. It is only on your own messages. |
| 6 | After you correct a label: "Moved to Checkout by you · from No label" | The member's pick (Delivery) is forgotten; "from No label" is wrong to the eye. |
| 7 | Automatic labelling is nowhere explained, and can't be turned off | It starts silently once a chat has one label. You learn it exists from the grey sentence. |
| 8 | "+ New label" is in the head while a chat has no labels, and at the end of the tabs once it has one | The same button in two places. Before the first label nothing says what a label is for. |
| 9 | Rename and "Close label" are behind ⋯, which only the selected tab has (`today-filter-light.png`) | To rename a label you must first filter by it. "Close" is unclear, and there is no Delete: a label made by mistake stays for good under "Closed ▾" (`today-closed-light.png`). |
| 10 | With a tab open you write a message, and the view jumps back to All | The composer gives no hint. It feels as if the message went to the wrong place. |
| 11 | No counts, and no way to see the messages without a label | You can't tell what a label holds before you click it, nor find what is still unsorted. |
| 12 | Labels belong to one member's chat | Nothing says so; a label made in lead's chat is missing in front's. |

### 2. The proposal

**A label on the message.** Each of your messages shows its label as a chip where Move is now: a dot in the label's colour and its
name. It is the label of the message and of everything the member did to answer it. The lines between groups and the "Filed in…"
sentence go.

**By hand.** A click on the chip opens a short menu: the labels, "No label", and a field "New label…" that makes a label and puts it
on the message in one step (`a-msgmenu-light.png`). A message without a label shows a quiet "+ Label" in the same place.

**Automatically.** As today, the member that answers picks the label, in the same turn, at no extra cost. It only picks one of your
labels, and only when it clearly fits; it never makes a new one. Its pick is shown as a dashed chip with the word "auto". You correct
it with the same click; the menu says "lead picked Delivery. A label you choose stays." Your choice is final. A checkbox in Edit
labels turns the automatic labelling off for the chat.

**One label per message.** The data has one, the member picks one, and the filter stays a clean split: the counts add up to All.

**In the composer.** "Label: auto ▾" beside the model. Auto means the member picks; you can choose one before you send. With a filter
on, it shows that label, the message gets it, and the view stays where you are (`a-filter-light.png`). This replaces the jump to All.

**Making, renaming, removing.** "+ New label" stays where the filter is, and "New label…" is in every label menu. "Edit labels" opens
one dialog for the whole list (`a-edit-light.png`): rename in place, the number of messages, Archive (today's Close: out of the filter,
no longer picked) and Delete (its messages become "No label"; a second click confirms). A chat with no labels has one button, "Labels",
that says what they are and asks for the first name (`a-empty-light.png`).

**The filter.** All (the whole chat), one entry per label, and "No label" for what is still unsorted, each with its number of messages.
One at a time. A chat still opens on All. Archived labels are out of sight until asked for.

### 3. Two variants of the filter

Everything in section 2 is the same in both. They differ in where the filter lives.

| | A: a row of chips | B: one button in the head |
|---|---|---|
| Pictures | `a-all-*.png`, `a-filter-*.png` | `b-all-*.png`, `b-menu-*.png`, `b-filter-*.png` |
| Where | The row under the head, as today, but chips with a dot and a count, after the word "Show" | "Labels: All ▾" in the head; its menu lists the labels with counts. With a filter on, a line over the chat says "Showing Checkout, 3 of 7 messages" with "Show the whole chat" |
| Good | Labels and counts are always in sight; one click to filter; it teaches that labels exist | No extra row; any number of labels fits; quiet for a chat that rarely uses labels |
| Weak | Takes a row; many labels need a "more" menu, as today | Two clicks to filter; labels are out of sight until you open the menu |

**I would take A.** The complaint is that labels are unclear, and A keeps them in sight with their counts. B hides them one click away.

### 4. What it needs

- Page only: the chip and its menu (today's Move call), the filter's look, the explanation for a chat without labels, the dialog's
  rename and Archive, the composer's label (`/api/say` already takes a label on any message).
- From the server: the number of messages per label and for "No label"; reading the chat by "No label"; Delete; the switch for
  automatic labelling per chat.
- Colours: a dot per label, its hue worked out from the label, as members' colours are. No colour picker.
- Not in this proposal: several labels on one message; labelling old messages in bulk; labels shared by a whole team; labels on
  messages that an automation or another member started (they show their label but can't be changed, as today).

## Part 2. Decided by the human (19 Dec 2026)

1. The filter is **variant A**: a row of chips under the chat head, with counts: All, each label, No label, + New label, Edit labels.
2. **One label per message.**
3. A message sent while a filter is on **gets that label and the view stays**. This reverses the 17 Dec decision
   ("sending returns the chat to All").
4. The composer has **"Label: auto ▾"**.
5. Labels can be **archived and deleted**.
6. A **per-chat switch** turns automatic labelling off; it is on by default.
7. **Counts** are shown.
8. **Each chat keeps its own label list.**

## Part 3. The steps

### In short

- The server needs six small things: counts, reading by "No label", Delete, the switch, the human's "No label" on a
  sent message, and the member's pick kept beside the human's choice. No data is rewritten: the log and the moves file
  stay as they are, old files read as before.
- One rule does most of it: **the label of a line is a label of this chat, or none.** An id that is not in this chat's
  list (a deleted label, or another member's label that came with a `coteam say`) reads as none. With that, Delete is
  only "take it out of the list".
- Four server branches, four page branches, one small one for Talk, one that removes what the old page read.

### 3.1 What exists (short)

- `topics.json` in the run folder: `{id, name, member, created, closed}`; `POST /api/topic` creates, renames, closes.
- A turn's lines carry `topic`; `<name>.moves.json` holds `{turn: {topic, by: "auto" | "you"}}`; `eff_topic` says where
  a turn is now. `POST /api/move` is the human's and is final.
- `build_prompt` adds `TOPIC_NOTE` to a plain page message when the chat has an open label; the member begins its
  answer with `<topic>id</topic>`; `file_turn` records the pick. A message that has a label gets no note.
- `GET /api/log/<name>?topic=<id>` reads one label. `/api/members` serves each chat's list, without counts.
- `/api/say` takes `topic` on any message; the page sends it only for a Reply or a choice's answer, and returns a
  filtered chat to All after sending.
- The page (`topics.js`): tabs, a line at each change of label in All, Move on your messages, the "Filed in…" note.

### 3.2 The server contract

**a. The label of a line.** One helper in `topics.py`, used by `read_log`, the counts, the draft and the queue
listing: `eff_topic` if that id is one of this chat's labels (open or archived), else none. Served entries carry
`topic` only when it is one of this chat's. (The page already treats an unknown id as none in two places.)

**b. Reading by "No label".** `GET /api/log/<name>?topic=none`: the lines whose label is none, coteam's notes about
no turn included. `limit`, `before`, `after`, `next` and `draft` work as for a label. `none` can't be an id (ids are
8 hex). `# shortcut:` this read parses every line without a label on the first load and on Show older.

**c. Counts.** `GET /api/log/<name>` adds, when the chat has a label and the read is not a Show older:

```
"counts": {"all": 7, "none": 2, "by": {"3fa9c1d2": 3, "77b0e4aa": 2}}
```

A count is the number of messages a turn answered (lines marked `incoming`), yours, a member's or an automation's,
each under the label it is in now; archived labels are counted too, and the numbers add up to `all`. One pass over
the log's lines with a substring test (`"incoming": true`, as `log()` writes it), parsing only those lines.
Not in `/api/members`: that would read every member's log on every poll. `# shortcut:` a message still in the
queue is not counted until its turn starts; lines from before `incoming` was written are not counted.

**d. Delete.** `POST /api/topic {id, delete: true}` takes the label out of `topics.json`, under the topics lock.
Nothing else is touched: its lines and moves keep the id and read as none by rule a. An automation that names it
sends its runs with no label (it does so today for a missing label) and its form says "Missing label" (it has that).
A message already queued under it runs with no label and gets no automatic pick (`# shortcut:`).

**e. Archive** is today's `closed`. Only the page's word changes; the code, the API and the file keep `closed`.

**f. The switch.** A member's `auto_label` in the roster (absent means on); `POST /api/topic-auto {name, on}`;
`/api/members` serves it as `auto_label` (bool). With it off `build_prompt` adds no `TOPIC_NOTE`, so the member is
not asked and an answer's tag is not read; labels already picked stay. `# shortcut:` a member that writes a tag by
habit after the switch went off would show it as text; cut it then.

**g. The human's label at sending.** `/api/say` `topic`:

| Sent | Meaning | Note to the member |
|---|---|---|
| absent or null | Auto: the member picks, if the switch is on | yes |
| an id of this chat | That label, the human's choice | no (as today) |
| `""` | No label, the human's choice | no (new) |

For `""` the queue line carries `"nolabel": true` and `build_prompt` leaves the note out. This is what keeps a
message sent under the "No label" filter in that view.

**h. The member's pick beside the human's choice.** A move record gets an optional third key:
`{topic, by, auto}`. `move(by="you")` over a record that was `by: "auto"` keeps that pick as `auto`; a pick that
arrives after the human chose is stored as `auto` too and changes nothing else (the human's choice stays final).
`read_moves` accepts the key. The incoming entry of a turn with a record is served with

```
"pick": {"by": "auto" | "you", "auto": "<id>" (only if a member's pick exists and differs from the label now)}
```

A dashed "auto" chip is `pick.by == "auto"`; the menu's "lead picked Delivery" is `pick.auto`. `auto` is served
only while that label is still in the chat. `filed` stays until the page no longer reads it (step B5).

### 3.3 Server branches

| # | Branch | Size | What | Tests (`tests/test_topics.py`) |
|---|---|---|---|---|
| B1 | `back-label-counts` | M | Rules a, b, c in `topics.py` and `logs.py` (`read_log`, `draft`, the queue listing) | Another chat's id and a deleted id read as none; `?topic=none` with limit, Show older and a draft; counts after a pick and a move, with an archived label |
| B2 | `back-label-delete` | S | Rule d: `save_topic(delete=True)`, the route | Delete; its messages are under none and in the counts; a move into it is refused; an automation with it still sends |
| B3 | `back-label-auto` | S | Rules f and g: the roster key, the route, `/api/members`, `build_prompt`, `send`'s `nolabel` | Switch off: no note, a tag is not read; `topic: ""`: no note with the switch on |
| B4 | `back-label-pick` | S | Rule h: `move`, `read_moves`, `pick` on the entry | You after auto keeps `auto`; auto after you is stored and moves nothing; an old two-key record reads as before |
| B5 | `back-label-old-out` | S | Removes `filed` from served entries; last pass over `docs/dev/topics.md` | After F1 |

B1, B2 and B3 don't depend on each other. B4 changes `read_log` too, so it follows B1. All of them edit
`docs/dev/topics.md` and the same test file: with one member doing them in order B1 to B4 there is nothing to
resolve; with two, give B3 to the second.

### 3.4 Page branches

| # | Branch | Size | Needs | What |
|---|---|---|---|---|
| F1 | `front-label-chip` | M | B4 | The chip on your messages where Move is: dot and name, dashed with "auto" for `pick.by == "auto"`, a quiet "+ Label" for none. Its menu: the open labels, No label, "New label…" (makes it, then moves: two calls the page has), the line about the member's pick. Other people's and automations' messages show the chip without a menu. Goes: Move, `filedMark`, the lines between groups in All (`drawSeps`) |
| F2 | `front-label-filter` | M | B1 | The row as variant A: "Show", All, the open labels, No label, each with its count, + New label; the "more" menu for what doesn't fit. `topic` in the page becomes `""`, an id or `"none"`. The dot's hue is worked out from the label's id in the page. A chat with no labels: one "Labels" button that says what they are and asks for the first name |
| F3 | `front-label-composer` | S | B3 | "Label: auto ▾" beside the model: auto, the open labels, No label; with the switch off it starts at No label and has no auto. With a filter on it shows that label, the message carries it (`topic: ""` for No label) and the view stays: `sendMessage` no longer opens All. A Reply still carries its entry's label. Not kept between messages |
| F4 | `front-label-edit` | M | B2, B3, F2 | "Edit labels" in the row opens one `<dialog>`: rename in place, the count, Archive and Unarchive, Delete with a second click, the checkbox for automatic labelling. Goes: ⋯ on the tab, "Closed ▾". "closed" becomes "archived" in every text, the automation form's too |

F1 and F2 can run at the same time (a message's node in `chat.js` against the row in `topics.js`). F3 and F4 come
after F2. Each page step: `node --check`, headless Chrome, and a WKWebView snapshot for the new controls, light and
dark, against the designer's pictures; README's labels paragraph changes with F1 to F4.

### 3.5 Talk, automations, plugins

- **Talk** (branch `back-talk-nolabel`, S, after B1 and before F2 is merged): the page tells Talk which filter is on
  the screen (`coteam.chat().topic`). With `"none"` Talk's `opened()` finds no such label and takes the chat as not
  open. `plugins/talk/server.py` accepts `none` beside an id, reads `?topic=none` and words it "no label". Nothing
  else changes: Talk still sends with no `topic`, so its messages are picked by the member like any plain one.
- **Automations**: no server change. A run keeps its automation's label; an archived one is still allowed; a deleted
  one sends unlabelled and the form shows "Missing label". They are never picked automatically, switch or not.
- **Telegram and other plugins**: no change. A message from the phone is a plain one (picked if the switch is on).
  A feed line's `topic` may name a label that was deleted since; a reader must not expect it in the list.
- **CLI**: no change (`schedule add/edit --topic` only).

### 3.6 Order

1. B1, then B4; B2 and B3 beside them or after.
2. F1 after B4, F2 after B1, at the same time. `back-talk-nolabel` before F2 is merged.
3. F3 after B3 and F2; F4 after B2, B3 and F2.
4. B5 after F1.

Until its page step is merged a server step shows nothing new, and the old page keeps working: every server change
adds, none removes before B5.

### 3.7 Questions

1. **What a count counts.** Suggested: every message a turn answered, yours, a member's or an automation's, so the
   numbers match what the filter shows. The other choice: only your own messages.
2. **A command (`/compact`) sent while a filter is on.** Suggested: it carries the filter's label like any message,
   so it shows in the view you are in. Today a command never has a label.
3. **"No label" in the composer's menu.** Suggested: yes; it is needed anyway for sending under the "No label"
   filter, and it lets you stop the member's pick for one message.
4. **A chat where the switch is off:** the composer starts at "No label" and has no "auto" entry. Suggested: yes.

### 3.8 Not checked

- No code was run or changed. Sizes are from reading `topics.py`, `logs.py`, `turns.py`, `topics.js`, `composer.js`
  and Talk's `server.py`.
- How long the counting pass takes on a large log was not measured; it is one substring test per line.
- Whether a member keeps writing `<topic>` tags after the switch goes off (3.2 f) needs a real session to see.
