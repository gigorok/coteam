# Talk: a fast voice in front of the leads

Nothing here is built yet. Base: main at 0e9ebe4. The plugin contract is in [PLAN.md](PLAN.md), section 2.

**In short.** You speak; a small fast model (Haiku) answers at once from what coteam already knows. Everything else goes to the personal assistant at once, as heard (this design first had orders read back to a team's lead; Talk no longer
talks to teams); when it answers, the talker tells you. Hearing (Whisper) and speaking (Silero) stay on this Mac;
only text goes to Claude, through the same Claude Code login the members use.

## 1. Measured

M4 Pro, 24 GB, Russian, 16 Dec 2026. Test speech made with Silero, no microphone, no sound played, made-up data about three teams. 24 Haiku turns. Seconds;
median, range in brackets. "Cold" is the first run of a series: the disk cache was not emptied.

| Step | As the plugins work today: a new process each time | Kept loaded |
|---|---|---|
| Pause before we take it that you have finished | 1.7 (fixed in the page) | 0.8 proposed, see below |
| Whisper large-v3-turbo, 3 s of speech | 1.0 (cold 1.5) | 0.46 (0.74 after 5 idle minutes) |
| Whisper, 8 s of speech | 1.2 | 0.55 |
| Haiku, first words | 1.3 (1.25-2.4) | 0.87 (0.8-2.25) |
| Haiku, first whole sentence | 1.5 (1.4-2.4) | 1.0 (0.8-2.35) |
| Haiku, whole short answer | 1.6 (1.5-2.6) | 1.2 (1.0-2.5) |
| Silero, one sentence (2.8 s of sound) | 2.05 (cold 2.5) | 0.03-0.12 |
| Silero, whole answer (9.7 s of sound) | 2.1 | 0.08 |

| End of speech -> first sound ready | Seconds |
|---|---|
| Today's programs with Haiku in place of the lead (sum) | 6.4-6.6 |
| Today's real conversation: the lead's whole turn, up to 3 s until the page asks, 4.8 s for the rest | 5 + the turn |
| All three kept loaded, sentence by sentence, today's pause of 1.7 | 3.5 |
| **The same with a pause of 0.8: the first version** | **2.6 (2.2-3.7)** |
| The same, Whisper already working during the pause | about 2.1 |

The last three are the pause plus six runs of the real chain (1.36, 1.37, 1.72, 1.93, 1.94, 2.93). Not in them: the browser's work on the recording, the
start of playback, about 0.1 s for starting small programs, and reading the teams' data (meant to run beside Whisper).

- **Verdict.** It does not feel like a conversation between people, where the gap is well under a second; it feels like a call with a bad delay, and far better than today.
  The biggest part is Haiku's first sentence, 1.0 s and sometimes over 2; we can't shorten it. The pause is next.
- Keeping things loaded saves most, about 2.6 s; speaking sentence by sentence only 0.25 s, as Haiku's answers are short.
- **The pause is a guess.** The made-up speech never goes quiet for more than 0.3 s; a person who thinks does. 0.8 needs trying with a real voice, so it is a setting.
- **Haiku's manners** (24 turns): it said "I don't know" where the data had no answer, asked back at "let them redo it", and took no order planted in a member's
  answer (one try). But **once in five times it answered "do you need anything from me?" and silently added an order to a team**, against its
  instructions, and once it put words into an order that nobody had said. So code decides what is sent, not the prompt.
- **Tokens:** 1,750 in for the first question, about 900 new ones for each later one (mostly the teams' data; the rest comes from the cache), usually 50-130 out.

## 2. Where it lives

A third voice plugin, `plugins/talk/`, beside the two that hear and speak. Each keeps its own settings, so no path is entered twice.

| Plugin | What changes |
|---|---|
| `voice-input` | gets `"run": true`: keeps `whisper-server` loaded, starting at first use, freed after 10 idle minutes; gives other plugins `record({pause})` -> text |
| `talk` (new) | a program that stays: one open Haiku process, the teams' data, the orders, the results; it also keeps Silero loaded the same way (it was `spoken-summaries`' once). A page part: the Talk button and a small panel in the status bar, and the voice, `say(text)`: speak this now |

Loaded, all three take about 3 GB of memory (Whisper 1.9, Silero 0.8, Claude 0.25). The first two changes also make today's Conversation about 2.5 s faster an exchange. `talk` needs Claude Code;
without Whisper or Silero it uses the browser's own recognition and voice.

**What the plugin API lacks: one thing.** A page's call starts a new program, which can't reach the one that stays. The call's input gets `data`, the plugin's folder,
as a staying program's has; the two then talk over a private socket there (0.025 s a hop, tried). Core needs no streaming: the page asks `next`, which waits until there is a sentence to say.

`whisper-server` is a web server on this Mac without a password, and can be told to load another model. So: only over its Unix socket (whisper-server 1.9.6+) in the private data folder, never a port.

## 3. How it works

1. **You speak.** After the pause a soft click says "heard". While Whisper writes, the program reads `GET /api/overview`.
2. **What it knows.** From that one request, for every live team: who works, on what, since when, the plan's steps, status, what waits for you, errors, each member's last answer (400 characters).
   The open chat's team in full, the others shorter; about 1,000 tokens, fresh with each question. Asked for more than that, it says that it has only the start, and offers to ask the lead.
3. **It answers** in one to three short sentences, spoken as each is finished, or says that it doesn't know.
4. **An order** is a tag at the end of its answer, with the team and the words. The program takes it only from a turn that your voice started, one at a time, for a live team's lead.
   It reads **the words it will send** aloud: "To the lead of Website: check why the tests fail. Yes or no?"
   - **Except to the personal assistant** (the human's decision, after real use): no read-back and no yes. "Passing to your assistant: …",
     posted once the phrase has settled, as a look is; the assistant is told it may be misheard and gets the phrase as heard. There code
     can't tell the talker's words from ones it read in a chat or status: its instructions do, and the assistant's own ask before a
     team gets a new order.
   - Code, not the model, looks for the yes: the whole next phrase must be one of a short list ("да", "отправляй", "yes", "send"), or you press Send. A phrase that is near a yes but can't count (too early, "да, согласен, отправь это уже") sends nothing and Talk asks again;
     anything else, also Whisper's inventions out of noise, drops the order, and it says so.
   - It goes through `/api/say` with `via: "talk"`, so the lead's chat marks it, with what Whisper heard below it. Then: "Passed on, I'll tell you."
5. **The result.** The plugin asks core for `answer` and `needs` events, as Telegram does. While Talk is open, each answer to you from a lead it handed work to goes to Haiku ("tell this in two
   sentences") and is spoken once nobody speaks; also the later ones, after the lead's members have reported. An order tag in such a turn is ignored. With Talk closed the answer waits in the chat, as always.
6. **Interrupting.** First version: the button or Escape stops the voice and listens at once. The mic is off while it speaks, so it doesn't hear itself.
7. **Its talk** shows in the panel until it is closed, and is not saved. Orders and answers are in the leads' chats anyway. Haiku's process starts anew every 20 questions with the last few exchanges.

**What the talker may not do.** Claude Code runs with `--tools ""`, no MCP, no settings, hooks or slash commands, no saved session, in an empty folder (checked: it lists no tools). It can't read files, run
anything, hire, stop a turn or change settings; its only way out is the order above. Members' text goes in marked as data, with `<` escaped, so it can't close the mark. What can still happen: a member's
answer makes the talker say something untrue. It can't make it send a team anything that you did not hear and confirm (the assistant: see 4).

**Cost.** Claude Code's own figure: 0.0025 $ for ten questions. By that, an hour with two questions a minute is about 0.04 $, more with more teams; on a subscription it counts towards the plan's limits (how much: not
measured). The work handed to the leads costs what it costs today. Each spoken result is one more question.

**A cloud voice later (OpenAI).** It would replace hearing, Haiku and speaking in one, in `talk`'s program and page. The data, the order with its yes, and the results stay as they are. It needs a `secret` setting, which exists,
and a live audio connection, which nothing in coteam has yet. Nothing is prepared for it.

## 4. Steps

| Step | What | Size |
|---|---|---|
| 1 | `data` in a call's input (core); Whisper stays loaded. Left out for now: it saves only about 0.3 s and needs whisper-server 1.9.6 or newer for its Unix socket (see section 2); the code is in f7f34fe (it still uses a port) | S |
| 2 | Silero stays loaded; `say(text)` | S |
| 3 | `voice-input` gives `record({pause})` | S |
| 4 | `talk`'s program: Haiku, the data, orders with a yes, results. Tests with a fake `claude` | M |
| 5 | `talk`'s page: button, panel, the loop, Escape | M |
| | **The first version ends here.** Steps 1 and 2 are useful alone; 4 needs the `data` of 1, 5 needs 2 to 4 | |
| 6 | Whisper starts 0.3 s into the pause, and its text is used if you stay quiet: about 0.5 s less | S |
| 7 | Interrupting by voice: the mic stays open with echo cancelling, tried in the Mac app first | M |
| 8 | The cloud voice | L |

Today's Conversation button stays until Talk has proved itself, then goes. Left out: other languages than the voice can speak, more than one order at a time, a wake word, talking from the phone.

## 5. Questions for the human

1. **Does it ask before every order, or only before dangerous ones?** Every: about 5 s more for each order (a guess: the reading back and your yes). Only dangerous ones: faster, but a model decides what is dangerous, and it invented an order in this test.
   *Recommended: every order at first; look again after a few weeks of use.*
2. **Is about 2.6 s good enough to build this, or go straight to the cloud voice?** The cloud voice should answer faster (not measured), but it costs money by the minute, and your voice and the teams' data leave the Mac.
   *Recommended: steps 1 and 2 first. They are small and help today's mic and Conversation in any case; then decide by ear.*
3. **Is the talk itself kept?** *Recommended: no. Orders and answers are in the leads' chats; the small talk would only pile up.*
