# Talk

You speak, a fast model (through your Claude Code) answers at once from what coteam already knows, and whatever else you say goes to your
[personal assistant](../../README.md#personal-assistant) at once, as you said it, with no yes: a question, a look at the code or files, work for
a team or a member, a new team. The assistant gives the teams their tasks itself; Talk never talks to a team or a member. Off until you
switch it on on the Plugins page.

## Using it

Switch on **Voice input** too: Talk hears with it and speaks with its own voice (below). Talk
works through your [personal assistant](../../README.md#personal-assistant): with none yet, press **Set up assistant** above Teams in the
tree (a turned-off one: **Turn on** in Settings > Assistant). Then press **Talk** on the left rail, under the logo. Its window, titled with the
assistant's name (a link to its chat), opens at the bottom right, above the message box, and Talk listens. Without an assistant it shows one
line saying what to press, with the mic off; close it and press **Talk** again after that.

- The rail button says what Talk is doing, by its shape and its word: **Listening**, **Thinking**, **Looking**, **Speaking**, **Mic off**, **Stopped** (something is wrong; the window says what). A ring around it means Talk is on.
- **–** in the window's head, the rail button or Escape in the window (with nothing to cut short) minimise it: Talk goes on, and the rail
  button shows the window again.
- Drag the window by its head; its place is remembered in this browser.

- Speak. After 1.5 s of quiet what you said is taken (a short click) and answered aloud. The quiet is **Pause** (0.3 to 5 s) in Talk's row on
  the Plugins page.
- **Model** there chooses which model answers, Sonnet (the default) or Haiku. A change is used from the next time you open Talk.
- **Voice** there chooses what it speaks with: your browser's own voices, or Silero's (below). A voice that fails (Silero not set up, a render
  that takes too long) falls back to the browser's, which is asked for a voice of the saved language. If the browser refuses to play Silero's
  sound before you click the page, that is said once. A browser voice that is refused the same way (`not-allowed`) ends without a word and
  without a message; click in the page, then it speaks. Turning Talk off stops the sound at once and drops what waited. Voice input's mic
  language defaults to this voice's language. Nothing else is read aloud: not the chat's answers.
- The mic stays open while Talk is on and not paused, so the system's mic sign stays lit. Go on speaking before the answer is heard and it
  is the same sentence: both parts are sent as one.
- What you say is done, decided or not wanted counts over an older status: Talk doesn't bring it up again, nor remind you of things
  you didn't ask about.
- **Names and terms.** With Voice input's Whisper, Talk tells it how yours are spelled: the names of teams and members, and the keys and
  words in Latin letters of the chat open on your screen and of your assistant's (`ABC` from `ABC-123`). A name heard by its sound all the
  same is matched to them; where nothing fits, Talk asks.
- To cut an answer short, speak (louder than the loudspeakers, for about a third of a second), or press **Stop and listen** or Escape. If Talk
  hears itself, turn **Interrupt by voice** off beside Pause. Without Voice input's Whisper only the button and Escape do it.
- Ask for a new team ("a team for my projects with a developer, a tester and a reviewer"), something to be done in a team, something across
  teams or a plan, and Talk passes it to the assistant at once: "Let me look". There is no yes to say to Talk: the assistant gives a team the task you spoke at once, and asks again only where what it heard looks
  wrong, unclear or cut off, or would be costly to undo; a new team is made at once, and it tells you its name, folder and text afterwards.
- Ask what the status doesn't say ("is the retry in my other project done?") and Talk says "Let me look" and passes your words to the
  assistant, as they were heard. Its answer is told when it comes, usually within a minute or so; the window shows "looking, 0:34" meanwhile,
  and you can go on talking. With the assistant in the middle of something else, Talk says your question waits. Three questions can be out
  at once.
- **Talk knows which chat you have open** as you begin to speak (team, member, and the label if you filtered by one): "yes, agreed" or "the second one" is about it, and
  the assistant is told which chat that was, so "this" or "here" ("tell them to retry") means it. Name another team, person or matter and the
  open chat doesn't count; where it could be either, Talk asks. Other pages than a chat tell it nothing.
- It is one assistant, typed or spoken: Talk has its chat of the last days written down ("and what about the second one?"), and what Talk passes to
  it comes with what you just said ("check that then"). The assistant words its own spoken answer: a sentence to three, not shown in the chat.
- **What you ask is never read back, and is your phrase as heard**, whether a question, a look, a request or work for a team: Talk says "Let me
  look" and passes it on, never its own words for it. The assistant answers as it does to what you type.
- After hearing nothing twice the mic goes off; the assistant's answers are still told. **Listen** turns it on again.
- **Mic off** in the window (pressed: the mic is off) is for when you need a minute to talk to someone: the mic is let go of at once, and the window and the rail button say "Mic off". The same button turns it on in the same talk, with nothing
  lost. An answer already on its way is still read, and Escape or **Stop** cut it without turning the mic on; the chat's mic or a left page don't turn it on
  either. **End Talk** forgets it: the next Talk listens. What you said before pressing it may still go to the assistant, like any phrase already said (the
  unfinished bit after your last pause is dropped); what you say after it is never recorded, recognised or heard. Words Whisper is already writing can't be
  called back: they arrive later and are thrown away.
  Quiet while the assistant looks doesn't count, for up to 5 minutes from when it began to, so you can answer by voice once you are told.
- The chat's own mic button pauses Talk. Opening Talk in another window takes it over.
- Only **End Talk** ends it: the window closes and the talk is forgotten.

**This code runs with full rights**, as you. Only turn on code you trust. This one ships with coteam.

**What leaves this Mac:** what you say (as text), and with each question a summary of what your teams are doing (names, statuses, plans,
errors, the start of each member's last answer) and of your assistant's chat (its last 60,000 characters, sent once when Talk opens, then what is new) and of the chat you have open goes to Claude, on the same login your members use. In our check Sonnet was about twice as quick as Haiku and more exact; Haiku is about a twelfth of the price. A phrase on Sonnet costs about half a cent by the API price; on a subscription it counts towards the limit. Speech is recognised by **Voice input**: with its
Whisper set up the sound stays on this Mac; the browser's recognition, used otherwise, can send it to the browser's own service.

## Silero voices (optional)

[Silero](https://github.com/snakers4/silero-models) Russian voices (xenia, baya, aidar, kseniya), made on this computer. Make a venv with
PyTorch and download the model (about 150 MB):

```sh
python3 -m venv ~/silero/venv && ~/silero/venv/bin/pip install torch
curl -o ~/silero/v5_6_ru.pt https://models.silero.ai/models/tts/ru/v5_6_ru.pt
```

Then give both full paths (`…/silero/venv/bin/python` and `…/silero/v5_6_ru.pt`) in Talk's card (Silero Python, Silero model). Saving either ends an open Talk (its program restarts), so set them once, before you talk. When both are
found, the voices are listed under Voice there.

- Loading the model runs the code inside the `.pt` file, so take it only from Silero, and keep it and the venv where members can't
  write: outside their folders keeps sandboxed members out (an unsandboxed one can write anywhere you can).
- **The model is licensed for non-commercial use only** (CC BY-NC-SA 4.0; see Silero's repository).
- It speaks Russian: the program spells Latin words letter by letter in Russian and numbers, minus and % as words, and drops other signs,
  so an English answer comes out badly.
- The model stays loaded between answers. Talk's program starts your Silero Python with it at the first answer, not when coteam
  starts, and frees it after 10 minutes without one. It holds about 0.7 GB (`v5_6_ru`). A sentence then takes about 0.1 s on an M4 Pro;
  the first one, and the first after a rest, about 2 s as before. It goes when coteam quits or dies and when Talk is switched off.
  Another Python or model takes effect at the next answer. Where the kept one doesn't start, crashes or hangs, the model is loaded for that
  answer as before, and keeping it is left alone for 10 minutes unless the Python or the model changes.
- macOS's own voices are not offered here; they are in the browser's list anyway.
- The list of Silero voices is asked at the page's start and when Talk's settings are saved. A saved Silero voice stays while Silero is not set
  up (the picker says "not set up", the browser's voice speaks); it is dropped only when the list has voices and not that one.

## What the talker can and can't do

- Claude Code runs with no tools, no MCP servers, no settings, hooks or slash commands, saves no session, and starts in an empty folder.
  Where it says it has a tool anyway, it is ended and not used.
- Its one way out is a **look**, and it takes no yes. The model only decides that there is one (`<look/>`, a tag with no words): what goes is your phrase as it was
  heard, to the assistant and nobody else, marked `via` Talk. One look for a phrase; never from the telling of a result. So a misheard phrase, or somebody else's in the room, can reach the assistant as a message, and **that it is only what you said is up to
  the talker's instructions** (a tag with no words, so none of its own), and the assistant's own rule: it acts on what was heard at once, and asks first where it
  looks wrong, unclear or cut off, or would be costly to undo.
- A tag the talker writes that Talk doesn't know (an `<order …>`, say) is only words: Talk has no way to send anything to a team or a member.
- A look goes **once the phrase has settled**: "Let me look" (or that your question waits) is said first, and the look is posted when the
  page's following `next` comes, once it can be heard (15 s at most for a slow voice). Go on speaking before that, and the whole sentence takes its place: the assistant gets one question.
- A look is **not look only**: the assistant gets the phrase as it gets a typed message and works as it does then (coteam's look-only
  turn, `look` of `/api/say`, is no longer used by Talk).
- What goes to the assistant always carries a note for it, added by coteam to the message itself (so it is there even if you switch
  Talk off before the assistant gets to it): said aloud in Talk (or dictated) and passed on as heard, so it may be misheard: where it looks wrong,
  unclear or cut off, it asks before acting. It acts on the rest as on a typed message, at once, **also for a task to a team or a new team, with no yes
  asked first**. A copy of the note's start in what you say is defanged (`unmark`, see `docs/dev/talk.md`).
- **What the assistant is told of the talk:** before each of its turns (typed, Telegram, an automation or Talk), what was said in Talk since
  its last one (up to 6,000 characters, the newest), as "heard" and "answered" lines apart from your message: data that orders and confirms
  nothing, and no yes. With a phrase for it that was said with a chat open, it also gets which chat that was.
- **The record:** when Talk opens, its program starts the talker at once and gives it the record: the last 60,000 characters of the
  assistant's chat (whole messages, typed ones too, as data; a longer one is cut in the middle), so the first phrase doesn't wait for it. The
  record is kept exactly as sent for an hour from its last use, so a new process within the hour (after 20 phrases, 10 idle minutes or Talk
  reopened) starts from Claude's cache, about 0.3 cent instead of 10; it is made anew after the hour, when the chat has run far on, or when a line in it was deleted or changed. After
  it the talker is told only what is new: the assistant's chat messages since the record, once, and the status of the teams when it
  changed (the teams that did). The messages under a label are marked with its name (a label only sorts the chat). What was said in Talk is in that chat too (below), so a new process reads it there.
- **What the talker is told of the chat open on your screen:** with each question, the last four messages (only the open label's, if you filtered by one),
  with up to 3000 characters of the member's last message, its beginning and its end, where the question or the choices are. What goes to the assistant says which chat that was.
- **The assistant words its spoken answer:** what Talk passes to it asks for `<spoken>…</spoken>` at the answer's end (the turn part's `cut`),
  which is cut from the chat and spoken as it is, what it needs from you too. What is spoken is the answer's spoken sentences. An answer without any is retold by the talker, as
  other leads' are.
- A member's answer is data to it. It can make the talker say something untrue; it can't make it send a team anything: Talk has no way to. What goes to the assistant isn't confirmed: see above.
- **What you say to Talk and what it answers is kept as text in the assistant's chat on this Mac, until you delete it there.** Every phrase as
  heard (misheard ones and small talk too) and every answer as Talk gave it (the person may have cut it short or not heard it), as entries of kind `talk` in the assistant's log, one talk (from
  Talk on to End Talk) after the other, beside what you type. The sound is never kept. The assistant is told what was said before its
  next answer. With each talk, the last days of that chat go to Claude as text, as what you type does. The microphone hears everyone in the
  room: pause Talk, or delete the talk, when others speak. **Deleting a talk** takes its lines out of the log (`talk-delete`, below); what the
  assistant was already told stays in its session, and what was sent to Claude was sent. If the words can't be kept (the assistant is turned off, say), Talk says so
  once and goes on.
- A look is also in the assistant's chat, as the message it became (the phrases sent along stay in the assistant's session).

## The program and its calls (for the page)

`server.py run` stays while the plugin is on. Each call is `POST /api/plugin-call {"id": "talk", "call": …, "args": {…}}`.
An error is `{"error": "…"}` with status 400, as for every plugin. "Talk isn't running yet" right after switching it on: try again.

| Call | Args | Reply |
|---|---|---|
| `open` | `{"model"?}` | `{"talk": "<id>"}`, or `{"no_assistant": "<one line>"}` |
| `say` | `{"talk", "text", "team"?, "member"?, "topic"?}` | `{"a": n}` |
| `words` | `{"talk", "team"?, "member"?, "topic"?}` | `{"words": "a, b, c"}` |
| `next` | `{"talk"}` | one item, or `{}` |
| `close` | `{"talk"}` | `{}` |
| `voices` | `{}` | `[{"name", "lang"}]`: `Silero xenia` …, `[]` while Silero isn't set up |
| `speak` | `{"voice", "text"}` | a WAV (`audio/wav`): up to 1000 characters, one render at a time |

`voices` and `speak` are the voice's, not the talk's (they are answered by the call, not by the program that stays, and ask it only for the loaded
model). Any other call with a `talk` that is no longer the current one replies `{"over": "taken"}` (another page opened Talk) or `{"over": "closed"}`
(closed, or the program was restarted). Stop the loop then; on `closed` while Talk is on, `open` again.

- **`open`**: when Talk is started. It ends any Talk before it and starts the talker with the record (see above).
  `model`: `"sonnet"` (also when left out) or `"haiku"`, what this Talk's talker runs on to its end; anything else is an error.
  Talk works through the personal assistant, so without one (not made yet, archived, or its files can't be read) it doesn't start:
  the reply is `no_assistant`, a line for the window saying what to press, with no `talk`. No model is started, the mic has nothing to
  listen for, and a Talk open elsewhere is left as it is.
- **`say`**: what Whisper (or the browser) heard, one phrase, not empty, at most 4000 characters. `team`, `member`, `topic` (a label's id, or `none` for the No label filter): the chat on
  the screen when the speech began (ids; that team is described in full). An unknown or archived one is as none. It goes to the assistant only with a phrase
  Talk forwards (one Talk answers itself never reaches it), as a line `open on the screen: team <id>, member <name>`, or `open on the
  screen: your own chat` for the assistant's own, with `, label id <id> ("<name>")` added only when a label filter that checks out is on. Returns at once; the answer comes through `next`.
- **`words`**: names and terms for Whisper to spell by, at most 440 characters, best first: the chat on the screen (the ids `say`
  takes: its member, team, that team's members, its terms), then the teams' names, the other members', and the terms of the
  assistant's chat. Call it as speech begins and hand what it gave to
  voice-input's `record({prompt})`, in a sentence of the speech's language (Whisper follows its prompt's style and language); don't
  wait for it before recording.
- **`next`**: call it in a loop, one at a time, all the while Talk is on (its window minimised too). It waits up to 25 s. Results of looks are only looked
  for while a `next` is waiting.
  **The `next` after the one that gave a look's sentence posts the look**, so don't call it while the person goes on with what they just said: a newer `say` then drops the
  unposted one. A page that never calls it again (closed, gone) posts nothing. `next` doesn't wait
  for the post: `looking` comes with a later reply, at once when coteam has taken it, and if it can't be posted that is said then, as a
  result with `"look": true`.
- **`next`'s extra field `unsaved`**: a sentence, once a talk, when what is said can't be kept in the assistant's chat; show it, nothing else changes.
- **For the chat (coteam's, not Talk's calls):** the page reads a talk's lines from `GET /api/log/lead?team=assistant`: entries with `kind: "talk"`,
  `from` `"you"` (a phrase as heard) or `"lead"` (Talk's answer; it was handed to the page, which doesn't mean it was heard), `talk` (the talk's id: group the entries that share it; the talk's span is the
  `ts` of its first and last, its phrases the `you` ones) and `ts` (whole seconds). To delete: `POST /api/talk-delete {"team": "assistant", "talk": id}`
  → `{"ok": true, "removed": n}`; the entries then read as blank lines, which are skipped. **To see a deletion made in another window:** the same
  log reply and the lead's row in `GET /api/members?team=assistant` carry `deleted`, a number that goes up by one with each deletion that took
  lines out (blanking changes no line count, so `next` doesn't show it); read the log again when it changes. A talk that is still open goes on writing under its id.
- **`close`**: at End Talk. The talker ends; what the assistant answers later waits in its chat.

### Items from `next`

| Item | What to do |
|---|---|
| `{}` | nothing yet, call again |
| `{"looking": "<ISO time, UTC>"}` | nothing yet, and a look is out: since then (the oldest one, if several) |
| `{"a", "say": "…"}` | one sentence: show it and speak it |
| `{"a", "error": "…"}` | Talk's model failed or hung: show it (and speak it if you like). The next `say` starts a new one |
| `{"a", "end": true}` | answer `a` is finished: listen again |
| any of these with `"result": true, "team": "assistant", "team_name": "…"` | the assistant's answer being told, not an answer to you |
| a result with `"look": true` too | it answers a look (with its answer, or a changed `Needs you:` line); also what Talk says when a look got neither (stopped, failed, removed from the queue) or couldn't be posted |

- Every `next` reply, whatever else it holds, has `looking` while a look is out, and no such field otherwise. It changes only with a `next`
  reply, so it can be up to 25 s late when `next` isn't being called.
- Each turn of the assistant's that answers a look is told as its own result, so two answers that are ready at once are two results. The assistant's result is its own
  spoken sentences (whichever plugin asked for them) where it wrote them, else the talker's retelling: the items look the same.

- `a` numbers the answers. **Keep the highest `a` you have seen in `say` replies, even when replies come out of order,
  and drop any item without `result` whose `a` is below it.** The program stops giving the old answer's items at once; this is for one
  already on its way.
- **Interrupting** (button, Escape or speech) is the page's own: stop the sound, drop what you hold, remember that `a` and drop its later items.
  No call is needed.
- The page records all the while, with echo cancelling. Speech before the answer's voice has begun is more of the same sentence: the answer is
  dropped and one `say` carries both parts. The page holds `next` items meanwhile; you may also
  stop calling `next` then: nothing is lost. Speak `result` items once nobody speaks.
- To change what counts as speech: `OVER` in `page.mjs` (the level and the number of 100 ms looks in a row, while a voice is coming out),
  `PAUSE` there, and `LOUD`, `DEAF`, `LEAD` in voice-input's `page.mjs`.

### The voice (for the page)

- `speaker(coteam)`, the last function of `page.mjs`, is the voice; Talk's default function makes it (its second argument is for tests: a voice
  that makes no sound) and returns it, so voice-input gets it from `coteam.get("talk")`: `busy()`, `audible()` (a sound is coming out now),
  `say(text)`, `hush()` (stop what is spoken and all that `say` was given), `hold(bool)` (true while a microphone records: nothing starts
  to sound; what is ready, a made Silero clip too, waits) and `lang()` (the picked voice's language). Without the speech API in the browser it
  has no voices and `say` gives `false`. Browser storage keeps `coteam.voice` (a browser voice's `voiceURI`, or `say:Silero <name>`) and
  `coteam.voicelang`.
- `say(text)` is a promise: `true` once it has been played to its end, `false` if it was stopped (`hush()`, a pause such as a media key),
  couldn't be played or reported no end (a Silero clip that gets no further for 5 to 10 s is given up too). Texts given one after another
  play in that order, and Silero makes the next while one plays. `text` is at most 1000 characters for Silero (longer goes to the browser's voice).
  Call it first after a click on the page, or the browser may refuse the sound.
- `server.py`, the section "Silero voices": `voices` and `speak` run in the call; `silero_chunks` gives the model a sentence a line, 500
  characters at most (it refuses much over 1000, and a line with no letter). Where the kept model can't answer, `speak` runs
  `python -I -c SILERO_PY model speaker out.wav` as a child in the call's own process group, with no timeout of its own: core's timeout (80 s)
  kills the whole group and removes the call's temp folder. Tests use a fake python and load the program as a module; never torch there.
- `server.py run` also keeps `python -I -c SILERO_PY model` and answers one call at a time on `silero.sock` in the data folder (a thread of the
  program; the folder and socket are the user's only; both ends use the name from inside the folder, as a socket's whole path must be under
  ~104 bytes). A call sends `{python, model, speaker, lines}`; the program runs only what its own settings name, and replies the WAV or
  closes. Between the program and that Python: a `[speaker, lines]` line in, a length (4 bytes) and a WAV out, over pipes, nothing on disk.
  `START` 10 s to load, `RENDER` 10 s an answer, `SILERO_IDLE` and `RETRY` 600 s. The call gives all of it `SILERO_WAIT` = 20 s at most, which
  is why `speak`'s `timeout` is 80: the old way keeps 60 whatever the kept one did (the page waits 100). The settings come from the start line,
  so new Silero paths restart the program (and so end a Talk that is open).
