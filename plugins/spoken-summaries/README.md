# Spoken summaries

The voice [Talk](../talk/README.md) speaks with: your browser's own voices, or Russian Silero voices made on this computer. Off until you
switch it on on the Plugins page; Talk needs it on (with Voice input). Pick the voice in this plugin's card. It reads nothing else aloud: not
the chat's answers, and there is no switch in the bottom bar.

**This code runs with full rights.** A plugin's page code runs in the page with everything the page can do, and its program runs as you.
Only turn on code you trust. This one ships with coteam.

## How it works

- The voice is the one picked in this plugin's card on the Plugins page: the browser's own voices, or Silero's (below). A voice that fails
  (Silero not set up, a render that takes too long) falls back to the browser's, which is asked for a voice of the saved language. If the
  browser refuses to play Silero's sound before you click the page, that is said once. A browser voice that is refused the same way
  (`not-allowed`) ends without a word and without a message; click in the page, then it speaks.
- Turning the plugin off stops the sound at once and drops what waited.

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
  (below), `"run": true`, and no `turn` part.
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
- `page.mjs` uses only the `coteam` object. Browser storage keeps the old names: `coteam.voice` (a browser voice's
  `voiceURI`, or `say:Silero <name>`) and `coteam.voicelang`. The default export returns what other plugins get from
  `coteam.get("spoken-summaries")`: `busy()`, `audible()` (a sound is coming out now), `say(text)` (below), `hush()` (stop what is spoken and all
  that `say` was given), `hold(bool)` (true while a microphone records: nothing starts to sound; what is ready, a made Silero clip too, waits)
  and `lang()` (the picked voice's language: Voice input's default for the mic). Without the speech API in the browser it has no voices and
  `say` gives `false`.
- `say(text)`: speak this now, with the chosen voice (Silero's, or the browser's where that fails). A promise: `true` once it has been played
  to its end, `false` if it was stopped (`hush()`, a pause such as a media key), couldn't be played or reported no end (a Silero clip that gets
  no further for 5 to 10 s is given up too). Texts given one after another play in that order, and Silero makes the next while one plays; while a
  microphone records they wait. `text` is at most 1000 characters for Silero (longer goes to the browser's voice).
  Call it first after a click on the page, or the browser may refuse the sound.
- Test: `test_spoken_summaries_page` (a fake `coteam` object and faked speech, audio and clock), and the server tests.

## Limits

- The list of Silero voices is asked at the page's start and when this plugin's settings are saved. A saved Silero voice stays while Silero is not set up (the picker says "not set up", the browser's voice reads); it is dropped only when the list has voices and not that one.
