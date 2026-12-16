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

The model stays loaded between recordings, so what is heard is back sooner (a sentence with large-v3-turbo on an M4 Pro: 0.6 s, not 0.8).
The plugin's program starts `whisper-server` (the one beside `whisper-cli`; Homebrew installs both) at the first recording, not when coteam
starts, and frees it after 10 minutes without one. It holds about 0.9 GB with `large-v3-turbo-q5_0`. It goes when coteam quits or dies
and when the plugin is switched off. Another model or program takes effect at the next recording. It listens on 127.0.0.1 only, on a random
port and behind a random path, as it has no password (the path shows in `ps`, to other users of this machine too). Where there is no
`whisper-server`, or it doesn't start, crashes or hangs, the recording goes to `whisper-cli` as before, and the server is left alone for
10 minutes unless the model or the program changes. A Whisper program of another name (a wrapper) is run as it is, with no server.

Limits: a Whisper set up or turned off in another window shows after a reload; the words so far are a pass over the whole recording every
2 s, so a long one shows them later; the level that counts as speech and the pauses are fixed.

## For the code

- `plugin.json`: settings `bin` (a program, default `whisper-cli`) and `model` (a file); the call `transcribe` (`timeout` 80, `wait` 0, so a
  second call is refused with `busy:` at once), and `"run": true`. No `turn` part.
- `server.py` (a program per call, and one that stays; see design/plugins/PLAN.md): `transcribe {audio, lang, prompt?}` -> `{text}`; `audio` is base64 of a 16 kHz mono
  16-bit WAV, `lang` a tag (`ru-RU`; whisper gets `ru`), `prompt` up to 500 characters. Bracketed markers standing alone (`[BLANK_AUDIO]`,
  `(музыка)`) are dropped, so silence is `""`. Not set up is the call's 400, `whisper is not set up: see the Plugins page`. Whisper runs as a child in
  the program's own process group, so core's timeout takes a wrapper's workers too; the recording is in the call's temp folder, which core
  removes. Tests put a fake in the `bin` setting; never run the real one or a model there.
- `server.py run` keeps `whisper-server` and answers one call at a time on `whisper.sock` in the data folder (the folder and socket are the
  user's only; both ends use the name from inside the folder, as a socket's whole path must be under ~104 bytes). A call sends
  `{exe, model, lang, prompt, audio}`; the program runs only what its own settings name, and replies `{text}` or closes. The call does it
  itself with `whisper-cli` on any other outcome (`START` 10 s to load, `HEAR` 10 s a recording, `IDLE` and `RETRY` 600 s).
  The call gives all of it `WAIT` = `START` + `HEAR` = 20 s at most, which is why its `timeout` is 80: `whisper-cli` keeps 60 whatever the
  server did (the page waits 90).
- `page.mjs` uses only the `coteam` object. It returns nothing for others. Browser storage keeps the old name `coteam.miclang`. Spoken summaries
  is asked through `coteam.get("spoken-summaries")` in handlers, each time anew, never while starting: `hush()` before listening, `hold(bool)`
  while the mic records, `start()` when Conversation is clicked, `read()` (true once the summary is queued; on false it asks again on a later tick) then `busy()`/`onQuiet(fn)` before listening again, `onStopped(fn)` to end
  the conversation, `lang()` for the mic's default. A call into it that throws counts as "not there" and ends the conversation. The `plugins`
  event shows or hides Conversation.
- Shortcut: a send that never reaches the server (no `sent` event) holds the mic for 30 s.
