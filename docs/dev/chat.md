# The chat

`chat.js` (the log, the header, the inspector), `md.js` (markdown, links, choices, report cards; of the page's state it
reads only `team` and `members`, for the @name chips, and a report card's screenshots are added to `chat.js`'s
`thumbWait`), `composer.js` (one draft per chat, sending, attachments, commands) and `search.js` (search and pins). Labels (topics in the code) are in
`topics.md`.

## Plugins' words

`tokenize` (md.js) puts `coteam.tokens` (`plugins.md`) into a drawn `msg`, `reply` or `error` box, the draft and the status
notes; `untoken` gives the plain nodes back, and `retokenize` (chat.js) does both for what is on screen and in `saved`,
keeping the reader's message in place. With no set, both return at once: the log is as without the feature. A new kind of
node that is not plain text goes into `TOKEN_SKIP`.

## Talk rows

In the assistant's chat the log also has `talk` entries (what Talk heard and said, `talk.md`). They are not messages: `draw` gives each talk
one folded `details.talk` row (`talkLine`), found again by its `talk` id, so a talk going on adds its lines to the row in place (kept open,
sorted by time, a tie by the log's order: `_at`, counting up as lines are read and down for Show older's; each log line is one entry, however alike). A new row goes before the first drawn node that is later (a reread may bring an older talk) and a load of only talk entries neither shows the "New messages" jump nor moves the scroll. A row has no
`_sig`/`_e`: no Reply, Pin, unread line, answer tick, search hit or quote, and `cut` (the reread after a move) neither compares nor removes it.
A deleted talk (any window) raises the lead's `deleted` (`/api/members`): it is part of `movesNow()`, so the open chat rereads, every row takes its lines from that read and a row left with none goes. Other chats never draw `talk` entries. shortcut: the count and span are of the lines drawn; after a reread a row stays above redrawn messages.

## Search

- On a chat, ⌘F / Ctrl F (or the header's Search) searches the member's whole log through `/api/search` (search.js); a hit
  jumps to its entry (`pickHit` matches `ts`, `from` and the full text, not the hashed `pinKey` pins use; `entryOf`
  loads older pages until it is there).
- Elsewhere ⌘F stays the browser's; in the Mac app, whose Find menu calls the page's `coteamFind()`, it does nothing
  there.
- Search: `GET /api/search/<name>?q=` (`search_log`, team-scoped like `/api/log`) reads that member's whole log:
  case-insensitive substring (q trimmed, 2+ characters) in `msg`, `reply`, `error` and `event` entries, replying
  `{hits: [{ts, from, kind, text}], more}`, newest first, at most 50; `text` is the whole entry's, which the page
  matches the hit by (with `ts` and `from`).

## Report cards

- Report cards: an agent's `msg`/`reply` whose first lines are `Branch:`, `Commit:`, `Tests:`, `Screenshots:` (absolute
  paths, `, ` between) or `Not checked:`, with a Branch or Commit (hex) among them, shows those as a card (`reportOf`,
  md.js).
- The test badge is green or red only for one unittest run or an "X passed, Y failed" summary, and green only if it
  mentions no other failure or error; anything unsure stays the member's text. A screenshot is a thumbnail only if
  `/api/file` serves it (upload or team file).
- Reports: `system_prompt()` tells members to start a report of finished work with `Branch:`, `Commit:`, `Tests:`,
  `Screenshots:` (absolute paths, `, ` between) and `Not checked:` lines, only those that apply, in that order, then a
  blank line and free text; the labels are always English, plain text at the start of the line (no bullets or bold).
- The contract with the page's report card; it is agent text: untrusted, and any line may be missing.

## Choices

- Choices: `system_prompt()` tells members to ask the human with a fenced `choice` block, the contract with the page:
  one question per block, first non-empty line the question, then 2+ `- ` option lines, at most one ending in
  ` (recommended)` (always English). Only an agent's `msg`/`reply` entries get buttons (chat.js).
- The answer is a Reply: the option alone, or one `question: option` line per block; the page reads that back to mark
  what was picked.
- A question closes after ANY later message of yours in the chat, whatever its label (typed, unlabelled, another label),
  or while a message of yours is queued; taking the queued one back opens it again, and only that (`settleChoices(true)` from Remove): a queued message whose turn starts leaves the queue a poll before its log line, and the question stays closed. "After" is when it was *sent* (the log line's `sent`, else `ts`; a queue item's `ts`), not when its turn began: a message queued before the question was logged doesn't close it nor mark a pick (`box._sent`, `queuedMine` is `{id, text, ts, topic}`). A reply marks a pick only on the question it quotes, in that question's label (a twin question in another label closes but isn't marked); a message that quotes it closes it even on a tie. An automation's message (`[schedule] ` prefix, `schedules.post`) is nobody's answer: not in `mine`, `_mine` or `queuedMine`. Remove drops the queue item by id and the chat's other cached filters (`saved`), so they read the log again.
  Under a label filter your other messages aren't drawn, so `read_log` answers with `mine`, the `sent` (else `ts`) of your last
  `from=you kind=msg` line it scanned, any label (first load and tail poll, not Show older); the page keeps the newest
  (`ownTs`) and closes a question whose `ts` is older. A ts, not a line number: the page has the ts of every entry but no
  line of those it never got. Two in the same second leave the question open (`<`), the safe side: its click still sends.

## Compacting

- Compacting: a member's `compacting` (ISO time Claude began compacting its context, else null) on `/api/members` and
  `/api/overview` makes the chat header say "compacting m:ss" instead of the working time (chat.js `drawState`), Details
  show "Compacting context… m:ss" with a moving bar (`drawAbout`, `#compact`; a still bar under reduced motion) and the
  tree row's tooltip say so; the clocks tick once a second (`ctime`, `aria-hidden`: the live region announces
  "compacting" once), counted on the server's clock (`skew`, from the overview's `now`; only this clock).
- The member's own `compacting` wins even as null (the overview's is older; it is used only where the member lacks the
  field), and a time that doesn't parse is no compaction (`compacting`, app.js). No percentage: Claude gives none.
