# Talk

You speak, a fast model (through your Claude Code) answers at once from what coteam already knows, and real work goes to a
team's lead, or to the member whose chat you have open, as an order, after you say yes or press Send. Work that no one team's lead owns goes the same way to your
[personal assistant](../../README.md#personal-assistant). What is for the assistant (a question, a look at the code or files, a
request) goes to it at once, as you said it, with no yes. Off until you switch it on on the Plugins page.

## Using it

Switch on **Voice input** and **Spoken summaries** too: Talk hears with the one and speaks with the other (Read aloud may stay off). Talk
works through your [personal assistant](../../README.md#personal-assistant): with none yet, press **Set up assistant** above Teams in the
tree (a turned-off one: **Turn on** in Settings > Assistant). Then press **Talk** on the left rail, under the logo. Its window, titled with the
assistant's name (a link to its chat), opens at the bottom right, above the message box, and Talk listens. Without an assistant it shows one
line saying what to press, with the mic off; close it and press **Talk** again after that.

- The rail button says what Talk is doing, by its shape and its word: **Listening**, **Thinking**, **Looking**, **Speaking**, **Yes or no?**
  (an order waits), **Mic off**, **Stopped** (something is wrong; the window says what). A ring around it means Talk is on.
- **–** in the window's head, the rail button or Escape in the window (with nothing to cut short) minimise it: Talk goes on, and the rail
  button shows the window again. An order that waits for your yes meanwhile shows by itself, as its card with **Send** and **Don't send**.
- Drag the window by its head; its place is remembered in this browser.

- Speak. After 1.5 s of quiet what you said is taken (a short click) and answered aloud. The quiet is **Pause** (0.3 to 5 s) in Talk's row on
  the Plugins page.
- **Model** there chooses which model answers, Sonnet (the default) or Haiku. A change is used from the next time you open Talk.
- The mic stays open while Talk is on and not paused, so the system's mic sign stays lit. Go on speaking before the answer is heard and it
  is the same sentence: both parts are sent as one.
- What you say is done, decided or not wanted counts over an older status: Talk doesn't bring it up again, nor remind you of things
  you didn't ask about.
- **Names and terms.** With Voice input's Whisper, Talk tells it how yours are spelled: the names of teams and members, and the keys and
  words in Latin letters of the chat open on your screen and of your assistant's (`ABC` from `ABC-123`). A name heard by its sound all the
  same is matched to them; where nothing fits, Talk asks.
- To cut an answer short, speak (louder than the loudspeakers, for about a third of a second), or press **Stop and listen** or Escape. If Talk
  hears itself, turn **Interrupt by voice** off beside Pause. Without Voice input's Whisper only the button and Escape do it.
- Ask for a new team ("a team for my projects with a developer, a tester and a reviewer"), something across teams or a plan, and Talk
  passes it to the assistant at once: "Let me look". There is no yes to say to Talk; the assistant shows you a new team, and a new order
  to a team, and waits for your yes in its chat. Said aloud, that yes counts only if you heard its question to the end: after one you cut
  short (or never heard) it asks again.
- Ask what the status doesn't say ("is the retry in my other project done?") and Talk says "Let me look" and passes your words to the
  assistant, as they were heard. Its answer is told when it comes, usually within a minute or so; the window shows "looking, 0:34" meanwhile,
  and you can go on talking. With the assistant in the middle of something else, Talk says your question waits. Three questions can be out
  at once.
- **Talk knows which chat you have open** as you begin to speak (team, member, topic): "yes, agreed" or "the second one" is about it, and
  an answer to its question goes to that member, into that topic, not only to a lead: "rita in Website: … Yes or no?". Name another team,
  person or matter and the open chat doesn't count; where it could be either, Talk asks. Other pages than a chat tell it nothing.
  An order into a topic names it ("rita in Website, topic Release: … Yes or no?") and stays there. Of a member who isn't a lead, only the
  answer to the order is told; of a lead, what it answers from then on.
- It is one assistant, typed or spoken: Talk has its chat of the last days written down ("and what about the second one?"), and what Talk passes to
  it comes with what you just said ("check that then"). The assistant words its own spoken answer: a sentence to three, not shown in the chat.
- **What is for your assistant isn't read back, and is your phrase as heard**, whether a question, a look or a request: Talk says "Let me
  look" and passes it on, never its own words for it. The assistant answers as it does to what you type.
- An order to a team's lead or a member shows with its exact words and whom it goes to. Say yes once it has been read to its end, or press **Send** or **Don't send**.
  A yes is “да”, “да, отправляй”, “согласен”, “подтверждаю”, “yes”, “send it” and the like, with nothing else in it.
- A yes that comes at the wrong moment or isn't clear loses nothing: one begun over the reading, even over its last word, or so close
  after it that the mic heard no quiet first, or “да, согласен, отправь это уже”, “хорошо”, “да?”. Nothing is sent, the order stays, and
  Talk asks again (“Отправить или нет?”; the whole order where you haven't heard it to its end yet). Then say yes. A **no** drops it, and
  so does anything about something else or a change to it, which is answered as usual. A sound that was taken for speech and came to
  no words may have been some of yours, so the yes after it is asked about again; one that cut the reading short has it read once more,
  and a yes after that counts.
- After hearing nothing twice the mic goes off; the answer to an order is still told. **Listen** turns it on again.
  Quiet while the assistant looks doesn't count, for up to 5 minutes from when it began to, so you can answer by voice once you are told.
- The chat's own mic or Conversation button pauses Talk. Opening Talk in another window takes it over.
- Only **End Talk** ends it: the window closes and the talk is forgotten.

**This code runs with full rights**, as you. Only turn on code you trust. This one ships with coteam.

**What leaves this Mac:** what you say (as text), and with each question a summary of what your teams are doing (names, statuses, plans,
errors, the start of each member's last answer) and of your assistant's chat (its last 60,000 characters, sent once when Talk opens, then what is new) and of the chat you have open goes to Claude, on the same login your members use. In our check Sonnet was about twice as quick as Haiku and more exact; Haiku is about a twelfth of the price. A phrase on Sonnet costs about half a cent by the API price; on a subscription it counts towards the limit. Speech is recognised by **Voice input**: with its
Whisper set up the sound stays on this Mac; the browser's recognition, used otherwise, can send it to the browser's own service.

## What the talker can and can't do

- Claude Code runs with no tools, no MCP servers, no settings, hooks or slash commands, saves no session, and starts in an empty folder.
  Where it says it has a tool anyway, it is ended and not used.
- It has two ways out, an order and a look. An **order** is words for one team's lead (not the assistant's), or
  for the member whose chat is open (code checks that it is that one). Only an answer to something you said can make one (never the telling of a
  result), one at a time, only for a live team. To a team's lead or a member the exact words are read back to you; only a clear yes or
  the Send button sends them. Nothing else is an order: what is for the assistant is a look (below).
  A clear yes is a whole phrase made of yes words (`да`, `ага`, `угу`, `конечно`, `давай`, `давайте`, `отправляй`, `отправляйте`,
  `отправь`, `отправьте`, `отправить`, `отправляем`, `подтверждаю`, `yes`, `yeah`, `yep`, `sure`, `ok`, `okay`, `ок`, `окей`, `send`,
  `confirm`) and, if you like, `ну`, `пожалуйста`, `it`, `please`: "Ну да.", "Yes, send it." One other word, a "не" or "no", a question
  mark, or a dash at the end (you were going on), and it isn't one. Anything else drops the order, and so do two minutes without an answer. Code decides this, not the model.
- A **look** takes no yes. The model only decides that there is one (`<look/>`, a tag with no words): what goes is your phrase as it was
  heard, to the assistant and nobody else, marked `via` Talk. One look for a phrase; never from the telling of a result, never together with an
  order. So a misheard phrase, or somebody else's in the room, can reach the assistant as a message, and **that it is only what you said is up to
  the talker's instructions** (a tag with no words, so none of its own), and the assistant's own rule: before it messages a team or creates
  one it says the team and the text and waits for your yes, which is an ordinary phrase to it.
- An `<order team="assistant">` the talker writes anyway is taken as a look: the same one phrase as heard, none of its words.
- A look goes **once the phrase has settled**: "Let me look" (or that your question waits) is said first, and the look is posted when the
  page's following `next` comes, once it can be heard (15 s at most for a slow voice). Go on speaking before that, and the whole sentence takes its place: the assistant gets one question.
- A look is **not look only**: the assistant gets the phrase as it gets a typed message and works as it does then (coteam's look-only
  turn, `look` of `/api/say`, is no longer used by Talk).
- A team's lead or member gets exactly the words read back, marked as sent by Talk (`via`), not what was heard. An order whose lead or member is a new one by
  then (archived and restored, or made anew under the same id) is not sent.
- What goes to the assistant always carries a note for it, in what it reads and not in the chat (`plugin.json`'s `turn`): said aloud in
  Talk and passed on as heard, so it may be misheard (it asks before acting where the words don't fit or look cut off), and **whether you
  heard its latest answer to its end just before**. A spoken yes counts only then. **Code, not the model, says which.** The phrase was
  heard to its end only if, as your speech began, the assistant's own spoken sentences of one answer (not a retelling, a fallback line
  such as "no answer", or anything Talk said after them) had all been played to their end and that answer had ended; and only if that
  answer is still the assistant's latest one in its chat when the phrase's turn begins (a newer one, typed, from Telegram, or a question
  still being read as you began, undoes it). The page sends that answer's id (coteam's, see `answer` below), the program passes it on,
  and coteam checks it as it builds the prompt; anything else, a missing or unknown id too, is "not heard to its end". A copy of the
  note's start in what you say is defanged (`unmark`, see `docs/dev/talk.md`).
- **What the assistant is told of the talk:** before each of its turns (typed, Telegram, an automation or Talk), what was said in Talk since
  its last one (up to 6,000 characters, the newest), as "heard" and "answered" lines apart from your message: data that orders and confirms
  nothing, and no yes. With a phrase for it that was said with a chat open, it also gets which chat that was.
- **The record:** when Talk opens, its program starts the talker at once and gives it the record: the last 60,000 characters of the
  assistant's chat (whole messages, typed ones too, as data; a longer one is cut in the middle), so the first phrase doesn't wait for it. The
  record is kept exactly as sent for an hour from its last use, so a new process within the hour (after 20 phrases, 10 idle minutes or Talk
  reopened) starts from Claude's cache, about 0.3 cent instead of 10; it is made anew after the hour, when the chat has run far on, or when a line in it was deleted or changed. After
  it the talker is told only what is new: the assistant's chat messages since the record, once, and the status of the teams when it
  changed (the teams that did). The messages of a topic are marked with its name. What was said in Talk is in that chat too (below), so a new process reads it there.
- **What the talker is told of the chat open on your screen:** with each question, the last four messages (only the open topic's, if one is),
  with up to 3000 characters of the member's last message, its beginning and its end, where the question or the choices are. What goes to the assistant says which chat that was.
- **The assistant words its spoken answer:** what Talk passes to it asks for `<spoken>…</spoken>` at the answer's end (the turn part's `cut`),
  which is cut from the chat and spoken as it is, what it needs from you too. What is spoken is the answer's spoken sentences, whichever
  plugin asked for them: a message you typed, with Spoken summaries on, has that plugin's. An answer without any is retold by the talker, as
  other leads' are.
- A member's answer is data to it. It can make the talker say something untrue; it can't make it send a team anything you did not see or
  hear and confirm. What goes to the assistant isn't confirmed: see above.
- **What you say to Talk and what it answers is kept as text in the assistant's chat on this Mac, until you delete it there.** Every phrase as
  heard (misheard ones and small talk too) and every answer as Talk gave it (the person may have cut it short or not heard it), as entries of kind `talk` in the assistant's log, one talk (from
  Talk on to End Talk) after the other, beside what you type. The sound is never kept. The assistant is told what was said before its
  next answer. With each talk, the last days of that chat go to Claude as text, as what you type does. The microphone hears everyone in the
  room: pause Talk, or delete the talk, when others speak. **Deleting a talk** takes its lines out of the log (`talk-delete`, below); what the
  assistant was already told stays in its session, and what was sent to Claude was sent. If the words can't be kept (the assistant is turned off, say), Talk says so
  once and goes on.
- Orders, looks and answers are also in the chats of those they went to (the phrases sent along stay in the assistant's session).

## The program and its calls (for the page)

`server.py run` stays while the plugin is on. Each call is `POST /api/plugin-call {"id": "talk", "call": …, "args": {…}}`.
An error is `{"error": "…"}` with status 400, as for every plugin. "Talk isn't running yet" right after switching it on: try again.

| Call | Args | Reply |
|---|---|---|
| `open` | `{"model"?}` | `{"talk": "<id>"}`, or `{"no_assistant": "<one line>"}` |
| `say` | `{"talk", "text", "team"?, "member"?, "topic"?, "order"?, "read"?, "answer"?}` | `{"a": n, "sent"?: bool, "kept"?: true, "asked"?: true}` |
| `order` | `{"talk", "order", "send": bool}` | `{"a": n, "sent": bool}` |
| `words` | `{"talk", "team"?, "member"?, "topic"?}` | `{"words": "a, b, c"}` |
| `next` | `{"talk"}` | one item, or `{}` |
| `close` | `{"talk"}` | `{}` |

Any call with a `talk` that is no longer the current one replies `{"over": "taken"}` (another page opened Talk) or `{"over": "closed"}`
(closed, or the program was restarted). Stop the loop then; on `closed` while Talk is on, `open` again.

- **`open`**: when Talk is started. It ends any Talk before it, with its order, and starts the talker with the record (see above).
  `model`: `"sonnet"` (also when left out) or `"haiku"`, what this Talk's talker runs on to its end; anything else is an error.
  Talk works through the personal assistant, so without one (not made yet, archived, or its files can't be read) it doesn't start:
  the reply is `no_assistant`, a line for the window saying what to press, with no `talk`. No model is started, the mic has nothing to
  listen for, and a Talk open elsewhere is left as it is.
- **`say`**: what Whisper (or the browser) heard, one phrase, not empty, at most 4000 characters. `team`, `member`, `topic`: the chat on
  the screen when the speech began (ids; that team is described in full). An unknown or archived one is as none. `order`: the id of the order on screen, **only if, for this very order, the
  read-back was spoken to its end before the recording of that speech began**, that recording heard quiet before the speech (Whisper's;
  the browser's recognition can't tell), and no speech has been given up unwritten since (**Listen**, Escape or a pause dropped it, or it
  couldn't be written; speech that came to no words counts too, a sound never taken for speech doesn't). Words only on screen don't count (a long order can be cut by its
  scroll box): the Send button is the way then. A yes without `order` sends nothing. `read`: the id of the order on screen if its
  read-back, or the short question after it, was spoken to its end, whether or not this speech may send it. Returns at once; the answer
  comes through `next`.
- **`words`**: names and terms for Whisper to spell by, at most 440 characters, best first: the chat on the screen (the ids `say`
  takes: its member, team, that team's members, its terms), then the teams' names, the other members', and the terms of the
  assistant's chat. Call it as speech begins and hand what it gave to
  voice-input's `record({prompt})`, in a sentence of the speech's language (Whisper follows its prompt's style and language); don't
  wait for it before recording.
- **`order`**: the Send button (`send: true`) and a Don't send button (`false`). An order that is no longer waiting is an error.
- A `say` or `order` call takes the waiting order: hide its buttons then. `sent` is there when an order was waiting. `kept`: nothing
  was sent and the order still waits, because the phrase was close to a yes (`YES` or `AGREE` words and nothing that changes it) but
  can't count: no `order` with it, or not a clean yes. The next items are its question again, with the same `order` (show the card anew):
  `"Отправить или нет?"` / `"Send it or not?"` once any `say` has carried `read` for it, else the whole read-back. Its two minutes start
  anew with that question. Every other phrase that isn't the yes ends the order; `asked`: it went on as a question, so what the person
  adds before a voice answers it goes with it, as for any phrase (it may lead to a look for the assistant, which waits for no yes).
- **`next`**: call it in a loop, one at a time, all the while Talk is on (its window minimised too). It waits up to 25 s. Results from leads are only looked
  for while a `next` is waiting.
  **The `next` after the one that gave a look's sentence posts the look**, so don't call it while the person goes on with what they just said: a newer `say` then drops the
  unposted one. A page that never calls it again (closed, gone) posts nothing. `next` doesn't wait
  for the post: `looking` comes with a later reply, at once when coteam has taken it, and if it can't be posted that is said then, as a
  result with `"look": true`.
- **`say`'s `answer`**: the id of the assistant's answer the person had heard to its end as the phrase's speech began (see above), from
  the `answer` of the items it was spoken with; leave it out otherwise. Items carry `answer` only where they are the assistant's own
  spoken sentences of that answer (with its `end`), never a retelling or Talk's own lines.
- **`next`'s extra field `unsaved`**: a sentence, once a talk, when what is said can't be kept in the assistant's chat; show it, nothing else changes.
- **For the chat (coteam's, not Talk's calls):** the page reads a talk's lines from `GET /api/log/lead?team=assistant`: entries with `kind: "talk"`,
  `from` `"you"` (a phrase as heard) or `"lead"` (Talk's answer; it was handed to the page, which doesn't mean it was heard), `talk` (the talk's id: group the entries that share it; the talk's span is the
  `ts` of its first and last, its phrases the `you` ones) and `ts` (whole seconds). To delete: `POST /api/talk-delete {"team": "assistant", "talk": id}`
  → `{"ok": true, "removed": n}`; the entries then read as blank lines, which are skipped. **To see a deletion made in another window:** the same
  log reply and the lead's row in `GET /api/members?team=assistant` carry `deleted`, a number that goes up by one with each deletion that took
  lines out (blanking changes no line count, so `next` doesn't show it); read the log again when it changes. A talk that is still open goes on writing under its id.
- **`close`**: at End Talk. The talker ends; what a lead answers later waits in its chat.

### Items from `next`

| Item | What to do |
|---|---|
| `{}` | nothing yet, call again |
| `{"looking": "<ISO time, UTC>"}` | nothing yet, and a look is out: since then (the oldest one, if several) |
| `{"a", "say": "…"}` | one sentence: show it and speak it |
| `{"a", "say": "…", "order": {"id", "team", "team_name", "text", "heard", "member"?, "member_name"?, "topic_name"?}}` | the read-back (an `end` follows; then listen for the yes): show `text` (exactly what will be sent) and whom it goes to, with Send and Don't send, and speak `say`. `heard` is what the order was made from, to show beside it; it is not sent. `member`, `member_name`: only where it goes to a member who isn't the lead. `topic_name`: only where it goes into a topic; show it with whom. Keep `id` for `say`/`order` |
| `{"a", "say": "…", "done": "<order id>"}` | that order was dropped on its own (no answer in two minutes) |
| `{"a", "error": "…"}` | Talk's model failed or hung: show it (and speak it if you like). The next `say` starts a new one |
| `{"a", "end": true}` | answer `a` is finished: listen again |
| any of these with `"result": true, "team": "<id>", "team_name": "…"` | a lead's answer being told, not an answer to you; with `"member_name"`, a member's to the order it was given |
| a result with `"look": true` too | it answers a look (with its answer, or a changed `Needs you:` line); also what Talk says when a look got neither (stopped, failed, removed from the queue) or couldn't be posted |

- Every `next` reply, whatever else it holds, has `looking` while a look is out, and no such field otherwise. It changes only with a `next`
  reply, so it can be up to 25 s late when `next` isn't being called.
- Each turn of a lead is told as its own result, so two answers that are ready at once are two results. The assistant's result is its own
  spoken sentences (whichever plugin asked for them) where it wrote them, else the talker's retelling: the items look the same.

- `a` numbers the answers. **Keep the highest `a` you have seen in `say` and `order` replies, even when replies come out of order,
  and drop any item without `result` whose `a` is below it.** The program stops giving the old answer's items at once; this is for one
  already on its way.
- **Interrupting** (button, Escape or speech) is the page's own: stop the sound, drop what you hold, remember that `a` and drop its later items.
  No call is needed. A waiting order stays.
- The page records all the while, with echo cancelling. Speech before the answer's voice has begun is more of the same sentence: the answer is
  dropped and one `say` carries both parts (its `order` only if it would go with each part). The page holds `next` items meanwhile; you may also
  stop calling `next` then: nothing is lost. Speak `result` items once nobody speaks.
- To change what counts as speech: `OVER` in `page.mjs` (the level and the number of 100 ms looks in a row, while a voice is coming out),
  `PAUSE` there, and `LOUD`, `DEAF`, `LEAD` in voice-input's `page.mjs`.
