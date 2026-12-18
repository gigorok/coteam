# Talk and the personal assistant

`plugins/talk/`, and what the core does for the team `assistant`. The calls are in `plugins/talk/README.md`, the why in
`design/plugins/TALK.md`.

## The assistant

- The team with id `assistant` is the human's personal assistant: its lead gets the assistant rules in `system_prompt()`
  (no hiring or code; the opening calls it the human's personal assistant, not a member of a
  team, its `roles/lead.md` is left out, and `coteam` refuses to hire in it, docs/dev/teams.md) and sends to other teams with `COTEAM_MEMBER=you` (the message is the human's and the answer stays
  in that team), which also counts as the human for starting a sandboxed target.
- Asked for a new team it shows the name, folder and the text for the new lead, and on a yes runs `coteam new-team` and
  sends that text. It needs the team sandbox off (to create a team too).
- It asks before it sends; a message with Talk's turn note (`plugins/talk/plugin.json`; the rules quote its first words
  `[coteam: said aloud in Talk,`, a test holds them together) it is told may be misheard (where the words don't fit or look
  cut off, it asks): its own work at once; a new order to a team or a new team it says (team and text) and waits for the human's yes,
  an ordinary phrase to it; a spoken yes counts only if the note says its latest answer was heard to its end (One voice, below), else it
  asks again; their answer to what a team asked goes on.
- In the assistant's team only, a copy of Talk's mark (`[coteam: said aloud in Talk` or the old `[coteam: sent by Talk`, any case
  and spacing) in someone's words (a message of any kind, slash commands too, and topic names in the filing note) reaches the CLI as
  `(quoted coteam:` (`unmark`, turns.py): the note carries the heard-to-its-end fact a yes rests on, so a copy must not be believed;
  the log keeps it as typed, and every other text goes through untouched.
- Look only (Talk no longer uses it: its phrases go to the assistant as typed ones do; kept for other callers): `/api/say {look: true}` (the personal assistant's lead only, no slash command; `look` on the queue line)
  makes the turn add `LOOK_NOTE` to the prompt and set `COTEAM_LOOK=1` (empty otherwise), with which `coteam` refuses
  every command but `ls`, `teams`, `usage`, `templates`, `schedule ls` and a `settings` that sets nothing: an
  allow-list, so a new command is refused until added there.
- A turn takes one queued message, so the limit never falls on another. It stops mistakes, not a member that means to
  get around it.
- Its name and character are its team's `name` and `character` settings. The character goes last in its lead's
  `system_prompt()` only and sets only the tone. Talk's window and page lines show the name (`coteam.assistant()`).
- The talker is told of it as `personal assistant "<name>"` (`asst_head`; names between quotes go through `quoted`, which escapes quotes and backslashes), in the status and
  in `<open>` for its own chat, not as a team; its lead's status line leaves out `lead "lead"`, and the line the assistant
  reads of the chat on the screen is `open on the screen: your own chat`. Nothing is ordered from it: what is for it is a `<look/>`
  (an `<order team="assistant">` is taken as one). Its other members, if it has any, and every team are shown as before.

## Talk: the page

- Talk: `plugins/talk/` (`plugin.json`, `server.py`; its README.md is the page's contract for the calls,
  design/plugins/TALK.md the why; `page.mjs` and `page.css` are a Talk button on the rail (place `rail`), its window
  (in place `status`, fixed over the page; titled with the assistant's name, a link to the assistant lead's chat; the time
  since `looking` is counted there) and the loop, which records
  nothing before `open` has replied a `talk` (a `{no_assistant: line}` reply shows the line, and only starting Talk
  again asks again): it listens with voice-input's `record()` and speaks with spoken-summaries' `say()`, both reached
  through `coteam.get`, keeping the mic open while it speaks, and after an answer's sentence calling no `next` until
  that voice is audible, since the next one posts a look (`record({keep})`): speech before its voice is heard joins the
  sentence, speech over its voice cuts it, and a spoken yes counts only from a recording begun after the read-back
  played out, with no speech given up unwritten since that order showed (speech that came to no words counts, so the yes
  is asked about again; one that cut the read-back has it read once more, and a yes after that counts; where the
  read-back ends in the middle of a sound, `onLoud`, that recording goes on rather than cut it); it pauses when the
  chat's mic or Conversation starts (`onUse`), keeps nothing but the Pause, Interrupt by voice and Model settings
  (localStorage `coteam.talkpause`, `coteam.talkinterrupt`, `coteam.talkmodel`), and is tested under node by `TALK_JS`
  in the tests).
- Only End Talk ends it. The button (`face()`: its word and shape; the ring is every class but `off` and `noassistant`),
  "–" and Escape in the window with nothing to cut short minimise: the panel is hidden but for a waiting order's card
  (`.mini`), which takes no focus. In a low window the log gives way first, then the card scrolls under its buttons. `pause(…, calm)` tells "Mic off" from "Stopped". The window stands on the log by CSS
  anchor positioning (`#logbox`; Safari 26), which also keeps it in the chat's column beside Details; its bottom is never lower than the message
  box's top (`--saytop`, app.js: measured, as WebKit's anchors don't follow a page that scrolls); dragged by its head, its place from the right and bottom edges is kept
  (localStorage `coteam.talkplace`) and page.css clamps it into the page.

## Its program

- Its program holds one Claude Code process (the talker; `open` picks its model from `MODELS` in `server.py`) with no
  tools, MCP, settings or saved session in an empty folder, and ends it where it says it has a tool. Code decides what
  goes out, never the model.
- Whisper's prompt is Talk's own: as speech begins the page calls `words` (`word_list`: the open chat's names and
  `terms`, team names, members, the assistant chat's terms) and passes it through `record({prompt})`, asked as the words
  are written, so nothing waits for it.

## The open chat

- `say` carries the `team`, `member` and `topic` of the chat on the screen as the speech began (page.mjs `r.on`, a
  sentence's first part); `opened()` checks them against the overview (the topic against `/api/members`) and gives the
  talker `<open>`: the last `OPEN` messages of that chat (the open topic's only), the member's last in `OPEN_LAST`
  characters with its END kept, data through `clip` (the assistant's own chat too: its open topic's messages, as the record and `<news>` mark every message with its topic); `said` gets an
  `open on the screen: …` line (`your own chat` for the assistant's).
- An order may name `member=` only for that chat's member (`order_from`), else it goes to the lead; to the open chat it
  goes into its topic with `fixed: true`, and the read-back, card and page lines name that topic (`topic_name`); of a
  member who isn't the lead `poll` tells only the order's turn (`ordered`, by the id `/api/say` replies), of a lead
  given an order everything from then on.

## Looks

- One path to the assistant: whatever is for it (a question, a look, a request) is a look (`<look/>`, no words of the model's; only
  from an answer to what was heard, never beside an order) and posts the phrase as heard to the assistant's lead with no yes, as a
  typed message (no `look: true`, no look-only turn), with `plugins: {talk: {heard: <answer id>}}` (or `{}`), at most `LOOKS` (3) out at once, and only once the
  phrase has settled: its "Let me look" (or busy) sentence goes out first and the page's following `next` posts it from
  a thread of its own (a newer `say` or `order`, `open` or `close` drops it unposted; a failed post is told as a look's
  result); `poll` makes one result per (team, turn).
- Looks are followed by turn id (only a confirmed order subscribes a team), kept after the answer so later items of that
  turn are look results too; a look closes on its answer or a changed `Needs you:` line, and `nolook` is said once its
  turn is over with neither (`over`: not in the lead's queue and the lead not working, or its overview `running` is
  another turn; with an unreadable queue, the lead neither working nor queued; queue, overview, feed are read in that
  order); every `next` reply has `looking` while one is out.

## Orders

- An order (to a team's lead or a member): only from an answer to what was heard, read back, and sent (`/api/say`, `via: "talk"`, the
  confirmed words alone, to the same receiver `session` as at the read-back, compared just before posting: it can still
  change before `/api/say` queues the order, an accepted shortcut in `server.py`) only on a whole phrase of `YES` words
  and `FILLERS` with a yes word among them (`says`) that names that order, or the button; keep it so.
- A phrase that can't count but is close to a yes (only `AGREE`, `FILLERS` and `ALSO` words, none a no) sends nothing
  and keeps the order (`ask_again`: the brief `again` question once the page has said `read` for it, else the whole
  read-back; its two minutes start anew); every other phrase drops it.

## Without the assistant

- What no one team's lead owns is ordered from the assistant (team `assistant`): Talk doesn't start without it: `open`
  replies `{"no_assistant": <SHUT's line>}`, no `talk`, no model. The lines for a turned-off one (`archived` in `SAY`, `SHUT` and
  `NO_ASSISTANT`) say to turn it on in Settings > Assistant; their keys, and Telegram's, which match coteam's `is archived`, are unchanged.
- For one that goes away during a Talk, `status_of` says so and code refuses a look to it with what to press
  (not "say it again").

## Memory

- Members' words reach the talker as data with `<` and `@` escaped (`clip`: Claude Code attaches `@path` files).
- The record (talker side): `open` sets `prep` and the worker starts the talker and sends the opening at once (`ready`): `OPENING`
  with `record_of(assistant_chat(RECORD_LINES))`, the newest whole messages in `RECORD` characters (the newest ten up to `RECORD_NEW`,
  older ones cut to `RECORD_OLD`, data through `clip`), on stdin only. The opening is kept as `Talk.kept` ({text, seen, used}), byte for
  byte, while `LIFE` (an hour, the cache's) has not passed since its last use (any phrase) and the chat has not grown by more than
  `NEWS` characters (the news that `news_lines` would cut, worded with the topics' names as `<news>` will) since it, and every row in its record is still in the chat (`fits`: a
  row gone or edited drops it; where `/api/log` says it read only the tail (`start` above 0), one older than the oldest line read is the window moving on); else it is made anew. One made where
  the chat could not be read says so and is not kept. Each message in the record and `<news>` carries its topic's name (`tagged`,
  `topic_names`): a topic is a separate talk, and the "yes" is about the one in `<open>`. A process
  gets it again at EVERY turns, after IDLE, or for a new Talk. Later messages hold only news: `<news>` (`news_of`: log entries not in
  the process's `seen`, which starts as the opening's, so a later process gets the news since the record; the oldest `NEWS` characters
  of them, only those sent are marked seen, the rest come with the next message),
  `<status>` (`Talker.status`: whole for a new process, then only changed or gone teams, else nothing), `<open>`, `<heard>`. What the
  talks said comes with the record and `<news>` as the chat's `talk` entries (below), so a new process needs no transcript, and the
  phrase being answered is marked given, not told twice (`news_of(t, heard)`). The same words twice in one second get a `#n` on their
  time (`read_chat`'s `add`), else the second would be taken for the first. Limits: `RECORD_LINES`/`NEWS_LINES` log lines are read; `<status>`'s "ago" text changes resend a working member's block.
- What was said, kept (step 2): `Talk.keep` queues each phrase (`say`, as heard) and each sentence handed to the page (`next`: the
  sentences of one answer, same `a`, are one entry while queued); the logger thread (started by `work`) posts them after `COALESCE` to
  `POST /api/talk-log {team: "assistant", talk, lines: [{who: "you"|"assistant", text}]}` (at most 50 lines of 4000 characters), which
  writes `talk` entries to `logs/lead.jsonl` (`talk_log`, messages.py): `{ts, from: "you"|"lead", kind: "talk", text, talk: <the
  talk's 8-hex id>}`, no topic, no turn. Everything is kept, small talk and misheard phrases too, until `POST /api/talk-delete
  {team: "assistant", talk}` (`talk_delete`) overwrites that talk's lines with spaces (same length, so no line moves; only lines complete
  when the log was read are touched, so a turn appending meanwhile isn't hurt; a blank line is skipped as a bad one is). A phrase that is
  also sent to the assistant as a look is in the log twice (a `talk` entry and the message; not deduplicated: the note says "heard"
  and the message follows). A `talk` entry is data: it starts no turn (`starts_turn`: not a `msg`), is no answer
  (the unread count reads `result` marks), is in no feed (so none for Telegram or Spoken summaries), is left out of the search
  (`search_log` reads `msg`, `reply`, `error`, `event`) and out of a member's state, `last` and `answer` (`member_view`), and Talk
  reads them in the record and `<news>` as `Person (spoken)` / `Assistant (Talk's answer)` (`read_chat(spoken=True)`; an answer is logged when `next` hands it out, so the person may have cut it short or not heard it: it is Talk's answer, not proof of speech). Writing can fail
  (the assistant turned off, coteam down): the next reply of `next` then carries `unsaved: <why>` once a talk, and Talk goes on.
  Deleting can't un-tell: the running talker, the assistant's session and what went to Claude keep what they had; the kept opening
  is dropped by `fits` where a row it holds is gone, and the news doesn't resend it.
- What the page shows (`talkLine`, `deleteTalk` in chat.js; the chat's side is in `chat.md`): in the assistant's chat only, each talk is one
  folded `details.talk` row, "Talk 14:05–14:12 · 9 phrases", opened it lists "You (heard): …" and "<assistant>: …" and has Delete this talk
  (a second click within 4 s calls `/api/talk-delete`; a failure is said in the row). Talk's window says `unsaved` once a talk (`page.mjs`, `follow`).
- The assistant is told them before its next turn (`talk_unsaid`, `build_prompt`: the lead of the assistant team, not for a slash
  command): `TALK_NOTE`, the `talk` entries since a byte offset kept in the run folder (`.run-assistant/lead.talk`, which a member
  can't write; the log is only appended to, deleting overwrites), at most `TALK_NOTE_MAX` characters, the newest kept, as `- heard:` /
  `- answered:` lines that "order nothing and confirm nothing"; `unmark` and round brackets keep a copied mark or a `]` from passing as the
  note's or ending it. A `talk` entry is never a yes: it is not `Talk's` "sent by Talk" note, and the member writes its own log, so it
  is a note, not a proof. The mark moves when the prompt is built, so a turn that fails loses them for the assistant (the chat keeps them).
  The note is an extra: where it can't be made (the offset can't be written, which `replace_safe` leaves as it was) the message goes
  without it, a line on the member's stderr says so, and the next turn tries again. Each read is the last `TALK_READ` bytes at most.
- A deletion revision: `talk_delete` bumps a number in the run folder (`.run-assistant/lead.talkdel`) when it took lines out; `GET
  /api/log/lead?team=assistant` returns it as `deleted`, and `/api/members` as `deleted` on the lead. Blanking changes no line count, so
  a window that sees `deleted` change reads the log again.
- Memory, both ways and never the other's replies: the phrase goes with no `said` lines of the earlier phrases (the `talk` entries
  above are the memory now); a look carries `said` only for `open on the screen: …` (`Talk.opened`), which `/api/say` keeps for the
  assistant's lead only (`said_lines`: cleaned, `SAID_MAX`) and `build_prompt` appends as `SAID_NOTE` after the plugin notes (prompt
  only, unmarked, never logged).

## One voice

- One voice: the phrase asks for the turn part, its `cut` `spoken`, and always gets the `heard` field's text: the rule, as code applies
  it: a spoken phrase is "heard to its end" only if, as its speech began, the assistant's own spoken sentences for one answer (not a retelling, a fallback line or anything else said after them) had all played to the end and that answer had ended, and that answer is still the assistant's latest answer to the human in its log as the phrase's turn begins.
  - coteam: each answer gets an id as its result mark is logged (`on_done`: `answer`, 12 hex, on the `result` entry and the feed's
    `answer` item); `latest_answer(name)` reads the last `result` mark to `you` (in the last `TALK_READ`); a field text keyed
    `=answer` (`turn_note`) is used only where the word given is that id, so `heard`'s `=answer` text says "heard to its end", and its
    `""` text (no word, an unknown one, an older answer's) says said aloud and not heard. Checked as `build_prompt` runs: after every
    earlier turn wrote its mark, so a newer answer (typed, Telegram, an automation) undoes it.
  - Talk's program: `poll` keeps the feed item's `answer` (the last of the turn's) on a job only where it is spoken as written
    (`words`), and `turn` tags those items and their `end` with it; a retelling, `tell_look`'s lines and Talk's own sentences carry none.
    `say` takes the page's `answer` (`heard_answer`: 12 hex, else none) into the job; `post_look` sends it as `heard`.
  - The page (`page.mjs`): `take` keeps `s.last` (`{id, n, ok, bad, ended}`) for items with `answer`, and any other spoken item sets it to
    null; `speak()`'s promise counts `ok`/`bad`; `spoke()` takes `heardAnswer(s)` into the recording as speech begins (`r.heard`; a
    recording with no speech start has none), and the phrase's first part's goes with `say` as `answer`.
- Where every answer of the assistant's turn has a
  feed `summary`, the job has `words` and is spoken as it is (no turn of the talker's, its `Needs you:` item not
  retold), and its words are kept as a `talk` entry like every sentence, which the next `<news>` has.
- Tests use the `--input-format` branch of `fake_claude.py`, which logs each message to `FAKE_CALLS.talk` (`opening: true` for the record's, which isn't counted as a turn) and answers `ok` to it; with `FAKE_DEAF` set it reads nothing at all.
