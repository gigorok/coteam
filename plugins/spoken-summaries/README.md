# Spoken summaries

Reads a short spoken summary of each answer aloud, wherever you are in coteam: in another chat, another team, or on another page.
Off until you switch it on on the Plugins page. Then the bottom bar has **Read aloud: On/Off** (and **Stop voice** while something is read
or waits). It is off at first even once the plugin is on.

**This code runs with full rights.** A plugin's page code runs in the page with everything the page can do, and its program runs as you.
Only turn on code you trust. This one ships with coteam.

## How it works

- With Read aloud on, a message you send from the page asks the member for a spoken summary (not a slash command such as `/compact`): the prompt gets a note (not shown in the
  chat) asking the answer to end with a `<voice>…</voice>` block of one to three plain sentences in the chosen voice's language. That
  block is cut from the chat and goes, with the team and member, into this plugin's feed. Only messages sent from the page ask; a member's
  own messages to another member and automations don't.
- The page follows the feed from the moment the window starts reading and reads each summary in turn, wherever you are. The member's name
  comes first (`Web team, Lead. …`; your assistant's by its name alone, `Sam. …`) unless that chat is open and in view.
- The voice is the one picked in this plugin's row on the Plugins page: the browser's own voices, or Silero's (below). A voice that fails
  (Silero not set up, a render that takes too long) falls back to the browser's, which is asked for a voice of the saved language (the summary was written in it). If the browser refuses to play Silero's sound before you click the
  page, that is said once. A browser voice that is refused the same way (`not-allowed`) ends without a word and without a message; click in the page, then it reads.
- Two windows with Read aloud on read one at a time (a Web Lock named `coteam-voice`): the other waits and takes over from "now" when the
  first closes or is switched off. The app and a browser keep their own storage, so each reads what it is asked for.
- Turning the plugin off, or Read aloud, stops the sound at once and drops what waited.

## Silero voices (optional)

[Silero](https://github.com/snakers4/silero-models) Russian voices (xenia, baya, aidar, kseniya), made on this computer. Make a venv with
PyTorch and download the model (about 150 MB):

```sh
python3 -m venv ~/silero/venv && ~/silero/venv/bin/pip install torch
curl -o ~/silero/v5_6_ru.pt https://models.silero.ai/models/tts/ru/v5_6_ru.pt
```

Then give both full paths (`…/silero/venv/bin/python` and `…/silero/v5_6_ru.pt`) in this plugin's card. When both are found, the voices are
listed under Voice there.

- Loading the model runs the code inside the `.pt` file, so take it only from Silero, and keep it and the venv where members can't
  write: outside their folders keeps sandboxed members out (an unsandboxed one can write anywhere you can).
- **The model is licensed for non-commercial use only** (CC BY-NC-SA 4.0; see Silero's repository).
- It speaks Russian: the program spells Latin words letter by letter in Russian and numbers, minus and % as words, and drops other signs,
  so an English answer comes out badly.
- The model stays loaded between answers. The plugin's program starts your Silero Python with it at the first answer, not when coteam
  starts, and frees it after 10 minutes without one. It holds about 0.7 GB (`v5_6_ru`). A sentence then takes about 0.1 s on an M4 Pro;
  the first one, and the first after a rest, about 2 s as before. It goes when coteam quits or dies and when the plugin is switched off.
  Another Python or model takes effect at the next answer. Where the kept one doesn't start, crashes or hangs, the model is loaded for that
  answer as before, and keeping it is left alone for 10 minutes unless the Python or the model changes.
- macOS's own voices are not offered here; they are in the browser's list anyway.

## For the code

- `plugin.json`: settings `python` and `model` (files; "set up" = python an executable file and model a file), calls `speak` and `voices`
  (below), `"run": true`, and the `turn` part (the note with `{lang}` and `{gender}`, the fields, `cut: "voice"`). The page sends `{lang, gender}` with a
  message: the voice's language tag (`ru-RU`; empty for a browser voice that gave none) and `f` or `m` (only Silero's names tell it); the
  server drops empty words, and the plugin still counts as asked.
- `server.py` (a program per call, and one that stays; see design/plugins/PLAN.md): `voices` -> `[{name, lang}]` (`Silero xenia` …, `VOICES` hand-kept; `[]` while
  not set up); `speak {voice, text}` (up to 1000 characters) -> a WAV, one render at a time (the manifest's `wait`; a second call waits that
  long, then `busy:`). Errors, an empty render included, are the call's 400s. Where the kept model can't answer, `speak` runs
  `python -I -c SILERO_PY model speaker out.wav` as a child in the program's own process group, with no timeout of its own: core's
  timeout (80 s) kills the whole group and removes the call's temp folder. `silero_chunks` gives the model a sentence a line, 500 characters at most (it refuses much over 1000, and a line with no
  letter). Tests use a fake python and load the program as a module; never torch there.
- `server.py run` keeps `python -I -c SILERO_PY model` and answers one call at a time on `silero.sock` in the data folder (the folder and
  socket are the user's only; both ends use the name from inside the folder, as a socket's whole path must be under ~104 bytes). A call
  sends `{python, model, speaker, lines}`; the program runs only what its own settings name, and replies the WAV or closes. Between the
  program and that Python: a `[speaker, lines]` line in, a length (4 bytes) and a WAV out, over pipes, nothing on disk. `START` 10 s to
  load, `RENDER` 10 s an answer, `IDLE` and `RETRY` 600 s. The call gives all of it `WAIT` = `START` + `RENDER` = 20 s at most, which is
  why its `timeout` is 80: the old way keeps 60 whatever the kept one did (the page waits 100).
- `page.mjs` uses only the `coteam` object. Browser storage keeps the old names: `coteam.voiceon` (`1`/`0`), `coteam.voice` (a browser voice's
  `voiceURI`, or `say:Silero <name>`) and `coteam.voicelang`. The default export returns what other plugins get from
  `coteam.get("spoken-summaries")`: `on()`, `start()` (turn it on and read in this window, taking the lock), `busy()`, `audible()` (a sound is coming out now), `say(text)` (below),
  `hush()` (stop what is read and all that `say` was given; the feed's summaries stay queued until something starts playback again: `hold(false)`, the next feed read, or the end of a new `say()`), `hold(bool)` (true while a microphone
  records: nothing starts to sound; what is ready, a made Silero clip too, waits), `read()` (a promise, never rejected: true when a feed read that began
  after the call succeeded here and what it brought is queued; false otherwise: the read failed or timed out (the error shows like a poll's, and goes at the next good read), or nothing was asked: off, another window holds the lock), `lang()`, `gender()`, `onQuiet(fn)` (nothing is read or waits: after an item, or a feed read) and
  `onStopped(fn)` (Stop voice, Read aloud turned off, another window took the lock, or the plugin turned off). Without the speech API in the
  browser it has no switch and `on()` is false.
- `say(text)`: speak this now, with the chosen voice (Silero's, or the browser's where that fails), with Read aloud on or off and no name
  before it. A promise: `true` once it has been played to its end, `false` if it was stopped (`hush()`, Stop voice, the switch turned off,
  a pause such as a media key), couldn't be played or reported no end (a Silero clip that gets no further for 5 to 10 s is given up too). Texts given one after another play in that order, and Silero makes the next while one plays. A summary being read is cut and read
  again after them; while a microphone records they wait. `text` is at most 1000 characters for Silero (longer goes to the browser's voice).
  Call it first after a click on the page, or the browser may refuse the sound.
- Test: `test_spoken_summaries_page` (a fake `coteam` object and faked speech, audio, Web Locks and clock), and the server tests for the feed and the note.

## Limits

- An answer that came before the first read of the feed's end (a turn ending within that one request) isn't heard.
- Browser voices give no gender, so a summary asked with one has no gender clause.
- The list of Silero voices is asked at the page's start and when this plugin's settings are saved. A saved Silero voice stays while Silero is not set up (the picker says "not set up", the browser's voice reads); it is dropped only when the list has voices and not that one.
- A window that loses the lock stops at once; nothing is passed between windows, so what waited in it is lost.
