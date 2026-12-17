# Voice input

A mic button in the message box: speak instead of typing. What is heard goes into the box after what you typed and is sent when you stop
speaking. Off until you switch it on on the Plugins page.

**This code runs with full rights.** A plugin's page code runs in the page with everything the page can do, and its program runs as you.
Only turn on code you trust. This one ships with coteam.

## How it works

- The mic button shows when the browser can recognise speech (`SpeechRecognition`, with WebKit's on a Mac) or Whisper is set up (below).
  The browser's recognition stops after 2 s of quiet, or 8 s with nothing said; where the browser can say so, recognition stays on this
  computer, and a missing language is fetched for next time.
- With Whisper set up, the page records instead (the mic is asked for in your click): silence for 1.7 s after speech ends it (8 s with none,
  60 s at most), the words so far show in the box while you speak, and the whole recording goes to this plugin's program as a 16 kHz mono WAV.
  Silence sends nothing. The members' names go along as a hint to spell them. One transcription runs at a time: while another window has the
  program, this one asks again for up to 70 s.
- Typing in the box, changing chat, topic or reply, Escape, or turning the plugin off lets the mic go at once, and an unsent transcription is dropped.
- The mic language is picked in this plugin's card (Mic language); by default it is the language of the voice picked in **Spoken summaries**, else the
  browser's.
- **Conversation** (a second button) needs **Spoken summaries** on too, and shows only then: it listens, sends what is heard, waits for the
  answer's spoken summary, reads it, and listens again. Escape, the button, typing, or silence ends it. It turns Read aloud on and makes this
  window the one that reads.

## Whisper (optional)

[whisper.cpp](https://github.com/ggml-org/whisper.cpp) on this computer. Install it (`brew install whisper-cpp` gives `whisper-cli`) and download
a model, for example:

```sh
curl -L -o ~/whisper/ggml-small.bin https://huggingface.co/ggerganov/whisper.cpp/resolve/main/ggml-small.bin
```

Then give the full path of the model in this plugin's card (Whisper model); Whisper program is `whisper-cli` from the PATH unless you give another.
It works when both are found. Without a model the browser's recognition is used. Whisper makes words up out of silence, which is why a
recording with no speech is never sent.

Limits: a Whisper set up or turned off in another window shows after a reload; the words so far are a pass over the whole recording every
2 s, so a long one shows them later; the level that counts as speech and the pauses are fixed.

## For the code

- `plugin.json`: settings `bin` (a program, default `whisper-cli`) and `model` (a file); the call `transcribe` (`timeout` 60, `wait` 0, so a
  second call is refused with `busy:` at once). No `turn` part.
- `server.py` (a program per call, see design/plugins/PLAN.md): `transcribe {audio, lang, prompt?}` -> `{text, dropped?}`; `audio` is base64 of a 16 kHz mono
  16-bit WAV, `lang` a tag (`ru-RU`; whisper gets `ru`), `prompt` up to 500 characters. Bracketed markers standing alone (`[BLANK_AUDIO]`,
  `(музыка)`) are dropped, so silence is `""`; so is a whole transcript that is only what Whisper is known to invent for noise (subtitle
  credits like «Продолжение следует...», `INVENTED` and `CAPTION` in `server.py`), never a part of a longer one: then the reply has
  `dropped: true` too and the mic button says "Didn't hear anything." Not set up is the call's 400, `whisper is not set up: see the Plugins page`. Whisper runs as a child in
  the program's own process group, so core's timeout takes a wrapper's workers too; the recording is in the call's temp folder, which core
  removes. Tests put a fake in the `bin` setting; never run the real one or a model there.
- The default export returns what other plugins get from `coteam.get("voice-input")`: `record({pause, signal, onTaken, onSpeech, onLoud, keep, aside, onset, prompt})`, a promise of the words heard
  in one recording, by the same ears as the mic button (Whisper if set up, else the browser's). Nothing is written in the box or sent, no
  words so far are asked for, and the mic button doesn't look pressed. `pause`: seconds of quiet after speech that end it (none: the mic
  button's, above). `signal`: an `AbortSignal` that cancels it. `onTaken`: the phrase is taken (the pause was reached), the words are being written; the next `record()` may start already, and both get their words (one is written at a time). `onSpeech(quiet)`: speech has begun; `quiet` is false when it was already going as this recording began (no two looks in a row at `LOUD` or under before it), and undefined with the browser's recognition, which can't tell. `onLoud(bool)`: at each look, whether a sound is on (over `LOUD`), counted as speech or not; `prompt(lang)`: gives a text for Whisper to spell by, up to 500 characters, instead of the members' names ("": their names); it is asked as the words are written. Both are for Whisper only. `wake()`: call it in a click when the first `record()` comes later than the click (WebKit keeps an AudioContext made elsewhere silent). For a plugin that keeps listening while it speaks: `keep` leaves the mic open for the next recording, asked for with echo cancelling and noise suppression, until `release()` (a recording given up with `signal` stops and drops what it had; the stream stays open); the first 200 ms of each don't count as speech, only the last 0.5 s of the quiet before the speech is sent to Whisper, and nothing from before that quiet began (two looks in a row; one is a gap between words), and nothing is hushed. With `keep`, `aside()`: while true, what is read isn't held until speech begins; `onset()`: `{level, ticks}` the speech must reach to begin, asked at each look (10 a second; none: any speech). `beside()`: whether `record()` can listen while something is read (Whisper can; the browser's recognition can't). It rejects with an `Error` whose `name` says why and whose `message` can be
  shown: `NothingHeard`, `NotAllowedError` (the mic was refused), `AbortError` (cancelled: the signal, a later `record()`, the mic button or
  Conversation took the mic, or the plugin was turned off), `NotSupportedError` (no recognition here), else `Error` (it failed, or the microphone didn't answer in 2 minutes, counted again from when
  it opens: a permission prompt left open, a recognition that never ends; the words' own limit is the call's). Call it first
  from a click: WebKit keeps an `AudioContext` made elsewhere silent. It ends a dictation or a conversation that is going on (the words shown
  stay in the box); typing, changing chat and Escape are the caller's to handle. `onUse(fn)` calls
  `fn` when the chat's mic button or Conversation button is about to start, so a plugin that listens in a loop (Talk) gets out of the way.
- `page.mjs` uses only the `coteam` object. Browser storage keeps the old name `coteam.miclang`. Spoken summaries
  is asked through `coteam.get("spoken-summaries")` in handlers, each time anew, never while starting: `hush()` before listening, `hold(bool)`
  while the mic records (a `keep` recording with `aside()`: only once speech has begun), `start()` when Conversation is clicked, `read()` (true once the summary is queued; on false it asks again on a later tick) then `busy()`/`onQuiet(fn)` before listening again, `onStopped(fn)` to end
  the conversation, `lang()` for the mic's default. A call into it that throws counts as "not there" and ends the conversation. The `plugins`
  event shows or hides Conversation.
- Shortcut: a send that never reaches the server (no `sent` event) holds the mic for 30 s.
