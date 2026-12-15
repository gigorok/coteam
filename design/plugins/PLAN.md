# Plugins for coteam: the plan

Nothing here is built yet. Line numbers are those of main at f46a2a3, after the macOS voices were removed.
Voice was never released (v0.4.0 has none), so nothing here keeps old voice settings or old voice data working.

**In short.** A plugin is a folder with a `plugin.json`, at most one page script and at most one program.
The page script runs in the page. The program runs once per call, in a process of its own. What a plugin
changes in a turn is written in `plugin.json` as data, so no plugin code ever runs inside a turn.
Everything is off until the human turns it on in Settings. Two plugins ship with coteam: `voice-input`
and `spoken-summaries`. With both off, the page has no microphone, no voice switch and no voice code.

## 1. Where voice touches core today

"Needs" names the part of the contract (section 2) that replaces it.

### Server and turns

| Place | What it does | Needs |
|---|---|---|
| `core.py:244-245`, `:259-264` | `whisper` and `silero` paths in `config.json` | plugin settings |
| `messages.py:32-42` | checks of the language and gender of a message | message fields |
| `messages.py:183-195`, `:238`, `:256` | `lang`, `voice`, `gender` from the page to the queue line | message fields |
| `turns.py:171-181` | the note to the agent, the pattern that cuts `<voice>…</voice>`, also from a draft | turn note, cut |
| `turns.py:185-253` | `spoken.jsonl`: every team's summaries, read with a cursor | feed |
| `turns.py:297-304`, `:315-318` | asked now? ever asked (a mark in the roster)? adds the note | turn note, cut |
| `turns.py:256-269`, `:416-417`, `:438`, `:473-476`, `:496-508` | cuts the block from draft, text and result; adds to the feed | cut, feed |
| `settings.py:180` | `spoken.jsonl` is read-only for sandboxed members | locked paths |
| `views.py:147-269` | Silero: voice list, Russian spelling, the program run by its own Python | program call |
| `views.py:272-283` | `run_group`: run a program with a timeout, kill its whole group | stays in core, shared |
| `views.py:286-335` | Whisper | program call |
| `views.py:144`, `:426-433` | the two tools' paths: found or not, saving | plugin settings |
| `views.py:753` | type check of `voice` on a log entry | nothing: dead, see section 4 |
| `server.py:141-147`, `:239-242` | `/api/voices`, `/api/spoken`, `/api/speak`, `/api/transcribe` | one call route, one feed route |
| `server.py:288` | `/api/say` passes the three fields on | message fields |

### Page

| Place | What it does | Needs |
|---|---|---|
| `index.html:102` | Whisper and Silero tabs in Settings | a Plugins tab |
| `index.html:176-178` | mic note, mic button, Conversation button | place: composer |
| `index.html:246`, `:251`; `rail.js:15` | start, and a 3 s timer that also runs while the page is hidden | event `tick` |
| `app.js:235-242`, `:277-282` | Voice switch and Stop voice in the bottom bar | place: status bar |
| `rail.js:540` | leaving the chat ends the mic | event `leave` |
| `settings.js:271`, `:294-299`, `:336-406` | the two tool tabs, the list of voices, Voice and Mic language | settings fields, place: settings |
| `chat.js:928` | faster feed reads during a conversation | the plugin's own timer |
| `chat.js:940-1064` | reading summaries aloud | moves to `spoken-summaries` |
| `chat.js:1065-1303` | mic, Whisper recording, conversation | moves to `voice-input` |
| `chat.js:1311`, `:1540`, `:2220` | other chat or topic, other reply target, composer closed: mic off | event `leave` |
| `chat.js:1327-1342` | language, gender and switch on each message; a conversation tracks the send, and a failed one | events `send`, `sent` |
| `chat.js:1702` | buttons shown or hidden with the open member | event `members` |
| `chat.js:1925` | typing takes the box back from the mic | event `typed` |

### Stays in core whatever happens

- `app/Info.plist:15-16` and `app/main.swift:229`: macOS wants the microphone texts in the signed app.
  They are only texts and a permission answer; nothing records unless a plugin asks.
- The topic tag at the start of an answer (`TOPIC_NOTE`, `split_topic`). It looks like the voice block,
  but it is a core feature and changes where a turn is filed. It is not turned into a plugin.

## 2. The contract

```
plugins/spoken-summaries/      shipped, in the repo
$COTEAM_HOME/plugins/<id>/     installed: the human copied the folder there
    plugin.json                required
    page.mjs                   optional: the page part
    page.css                   optional
    server.py                  optional: the program
    README.md                  for people
$COTEAM_HOME/plugins.json      {"<id>": {"on": true, "settings": {…}}}; only coteam writes it
$COTEAM_HOME/feeds/<id>.jsonl  what the plugin's turns gave it
```

`<id>` is the folder name (checked with `to_id`). A shipped plugin wins over an installed one with the same id.
File names are fixed, so no path ever comes from a manifest.

`plugins.json` is a file of its own, not a key in `config.json`, because v0.4.0 is out and its users have a `config.json`.
Its `config()` keeps only the keys it knows, and a save writes back what it kept. So someone who tries the new version, goes back
and changes any app setting would lose every plugin's switch and paths. The cost is one more file with its lock.

### plugin.json

```json
{
  "api": 1,
  "name": "Spoken summaries",
  "about": "Reads a short summary of each answer aloud.",
  "settings": [
    {"key": "python", "label": "Python", "type": "file", "hint": "Full path to the venv's python"},
    {"key": "model",  "label": "Model",  "type": "file", "hint": "Full path to v5_6_ru.pt"}
  ],
  "calls": {"speak": {"timeout": 60, "wait": 10, "reply": "audio/wav"}},
  "turn": {
    "note": "[coteam: the human also hears a spoken summary … end with <voice>...</voice> … in {lang} …{gender}]",
    "fields": {
      "lang":   {"": "the language of the question", "*": "the language with the tag {value}, even if …"},
      "gender": {"": "", "f": " It is spoken in a woman's voice …", "m": " It is spoken in a man's voice …"}
    },
    "cut": "voice"
  }
}
```

- `api`: must equal core's number, else the plugin is listed as "made for another coteam" and can't be on.
- `settings` types: `file` (absolute path) and `program` (absolute path or a bare name looked up on PATH, with a
  `default`). Core draws the fields, checks them when saving, and tells the page which ones were found. That
  replaces today's `ok`. No other type is needed yet.
- `calls`: what the page may ask `server.py` for. `wait` is how long a call waits for the one before it; 0 means
  refuse at once with `busy:` (Whisper). `reply` is JSON (the default) or an `audio/…` type. At most 120 s.

### Server side: a separate program per call

`POST /api/plugin-call {id, call, args}` runs
`<coteam's python> -I <folder>/server.py <call>`, with `{"settings": …, "args": …}` as JSON on stdin. Its stdout is
the reply; a non-zero exit is an error, with the last line of stderr as the text. It runs from `aside` (a thread),
through `run_group` (own process group, killed at the timeout), one call at a time per plugin and call name.

| | Program per call (chosen) | Python inside the server |
|---|---|---|
| Crash, endless loop, memory | one failed call; killed at the timeout | can take the server down |
| Single-threaded server | never in the loop | one slow line stops every page, Stop and the automations |
| Python version | any: `server.py` may start the Silero venv's Python | coteam's own (3.9 and up), no torch |
| Secrets, access | secrets come on stdin, not seen in `ps`; acts as the human's user | the same, plus all of coteam's memory |
| Cost | about 0.05 s to start (measured) | none |

Silero takes about 2 s a call (its note in `views.py`), so 0.05 s does not matter. Both tools already run once per call today.

### Turns: data only

The page sends `plugins: {"spoken-summaries": {"lang": "ru-RU", "gender": "f"}}` with a message. Being present
means "asked". It replaces the `voice`, `lang` and `gender` keys.

1. `page_say` puts on the queue line only plugins that are on and have a `turn`, and only fields named in it.
   A value must be a short word (`[A-Za-z0-9_-]{1,40}`). Anything else is dropped, not refused: the message matters more.
2. `run_turn` checks all of it again, as members can write queue lines, and only for messages from the page that
   aren't slash commands. Then it adds `note`, each `{field}` replaced by the text listed for that value (`*` is any
   other word, `""` is none). So only words from the manifest reach the prompt, plus one checked word.
3. `cut` names a tag. Its block at the very end of the answer is cut from the log, the reply and the draft, and the
   text goes to the plugin's feed, with the fields `add_spoken` writes today, when a result is delivered.
4. The roster remembers the tags a member was ever asked for (`cuts`), since its session may go on writing them,
   also after the plugin is off or gone.
5. Two plugins that are on can't share a tag: the second is refused when turned on.

`GET /api/plugin-feed?id=<id>&after=<n>` is today's `/api/spoken` for one plugin, with the same cursor rules.
One file per plugin, so a busy one can't push out another's items.
Any error in all this (a bad manifest, no `plugins.json`) means no note, and a quiet line in the log. The turn goes on.

### Page side

`GET /api/plugins` lists all plugins: name, about, on, settings, which were found, `error`. For each one that is on
and has a page part, the page runs `import("/plugins/<id>/page.mjs")` and calls its default export with a `coteam`
object. A module has its own scope, so a plugin's `h` can't clash with the page's, and `import()` reports both
a syntax error and an error at start (checked in Chrome and in WebKit). What the function returns is what other plugins may use.

**Load order: none is promised.** When the page's own scripts are done, core asks for the list, imports all plugins that are on at the same time,
and starts each as soon as its file is there. So a slow or stuck one holds up nobody. The rules that follow:

- `coteam.get(id)` is **not** safe while a plugin starts: the other one may come later, or never. Call it in handlers, each time anew, and don't
  keep the result. It gives undefined for a plugin that is off, not loaded yet, or failed to start.
- Event `plugins` tells every started plugin that the set changed: one started (at load or turned on later), failed to start, or went off.
  A plugin gets it after its own start too. So `voice-input` needs one handler: look up `spoken-summaries`, show or hide Conversation,
  and end a running conversation if it is gone.
- A plugin that fails at start has what it added taken out, and `get` gives undefined. A reload tries again.
- A plugin whose handler throws later stays on, and `get` still returns its object. If a call into it throws, the caller treats that
  as "not there"; `voice-input` ends the conversation.

| `coteam.` | Why voice needs it |
|---|---|
| `h`, `el`, `guard`, `poll` | build elements and report errors the way the page does |
| `add(place, node)` | places `composer`, `status`, `settings`. Core puts the node there; the plugin updates it |
| `on(event, fn)` | the events below |
| `call(name, args, signal)`, `feed(after)` | its own program (JSON, or a Blob for audio) and its own feed |
| `settings`, `found` | saved values, and which files are there |
| `chat()`, `members()` | the open chat: team, member, topic, in view, busy or queued, as of which members list; names, a hint for Whisper |
| `text()`, `text(v)`, `submit()` | the message box and the form's own submit |
| `get(id)` | what another plugin returned, or undefined (rules above) |

| Event | When |
|---|---|
| `send` | before a message is posted; the returned object goes along as this plugin's fields. `by` tells the form from the rest |
| `sent` | it was posted, or failed |
| `leave` | another chat, topic, reply target or page; the composer closed |
| `typed`, `members` | the human typed in the box; a new members list was drawn |
| `tick`, `settings` | every 3 s, also while the page is hidden; this plugin's settings were saved |
| `plugins`, `off` | the set of running plugins changed (above); this plugin was turned off: stop what plays or records |

Every handler runs in try/catch: the error shows once with the plugin's name and the page goes on.

**Two plugins, one conversation.** Conversation belongs to `voice-input` and shows only when
`coteam.get("spoken-summaries")` is there. Each plugin works alone. `spoken-summaries` returns a small object: is it on,
turn it on and read in this window, is it busy, hush, hold while the mic records, read the feed now, the chosen voice's language,
and two callbacks (it went quiet, it was stopped).

**Browser storage.** The keys `coteam.voiceon`, `coteam.voice`, `coteam.voicelang` and `coteam.miclang` keep their names: the lines that use them move
as they are, so it costs nothing. The guess for a voice saved before its language was kept (`chat.js:1104`) goes. New plugins use `plugin.<id>.…`.

**On and off.** Turning on loads the plugin at once. Turning off sends it `off` as its last event, then core takes out its controls; the server
refuses its calls and leaves out its note. A module can't be unloaded, so a plugin starts once per page load: turning it on again
shows a Reload button. Never an automatic reload: unsent drafts are in memory only. Another open window notices at its next reload.

### The browser's own voice and recognition go into the plugins

They are the built-in engine of each plugin; Silero and Whisper are the better one. Reasons:
- The goal is "no voice plugin, no voice controls, no voice code". If the browser engine stayed in core, so would the mic
  state, the queue, the window lock and the conversation: about 360 lines of `chat.js`, all but the two engines.
- The browser's recognition may send audio to its maker's service. Off until turned on is the better default.

The cost: nobody sees a mic or a voice switch until they find the plugins in Settings. No released version had them, so nobody loses anything.

**Left out, because neither voice plugin needs it:** a `secret` setting type; long-running programs; a plugin posting messages; hooks on tool
calls, hires, schedules or Stop; plugin pages in the side bar; plugin commands in the CLI; installing from a URL; updates; a data folder per
plugin; per-team switches; text in other languages; dependencies (one plugin can use another if it is there, but can't require it).

**Two ideas tried on paper:**
- **A cloud voice (ElevenLabs).** Fits almost whole: `server.py` calls the service, replies `audio/mpeg`, and the page part
  adds its voices to `spoken-summaries` through `get()`. It needs one addition, the `secret` type: shown only as "set", never
  sent back to the page. But members can *read* most of the disk, sandboxed or not, so the sandbox must then also deny reading `plugins.json`.
- **A Telegram bridge.** Doesn't fit. It needs a program that always runs, every answer without asking for a tag, and a way to write as
  the human: the three riskiest hooks. Today it can be a separate program using the local API, with no plugin system at all.

## 3. Safety

**What a plugin may do: everything the human can.** The page part runs in coteam's page and can call every API, including the one
that starts agents. The program runs as the human's user. Turning a plugin on is the same trust as installing any
program, and Settings says so, with the folder's path, next to the switch. There is no cheap way around this (see section 6).

**Installing** is copying a folder by hand. **Turning on** is a click in Settings. Neither has a CLI command an agent could just run.

| | Sandboxed team | Sandbox off (the default) |
|---|---|---|
| Write `plugins/`, `plugins.json`, `feeds/` | no: added to `sandbox_locked` | yes |
| Call `/api/plugin` to turn one on | no: localhost is closed | yes |
| Change a shipped plugin | no: locked, as the repo's `skills` folder is today | yes, as any of coteam's code |

So "agents must not install, enable or alter a plugin" holds for sandboxed teams only. With the sandbox off an agent is the human's
user and can already edit coteam itself; no check inside coteam can stop that. A saved hash of the files
would not help either, as the same agent can rewrite the hash. The README will say so plainly.

| What breaks in a plugin | What happens |
|---|---|
| Bad `plugin.json`, wrong `api` | listed with the reason, can't be on; the others work |
| `server.py` crashes or hangs | that call fails, at the latest at its timeout |
| Page script fails to load or at start | caught; shown in Settings and once on the page |
| A handler throws | caught, named, skipped |
| A bad turn part | no note; the turn runs |
| A page script loops forever | **not caught**: the page freezes. `/?plugins=off` opens it without plugins; in the Mac app, set `"on": false` in `plugins.json` |

**Agent text and innerHTML.** Let the browser enforce it, with one header on the page:

```
Content-Security-Policy: require-trusted-types-for 'script'; trusted-types 'none'; connect-src 'self'
```

I tried it with a copy of coteam, in headless Chrome and in an off-screen WebKit view on this macOS. `innerHTML`,
`insertAdjacentHTML`, `onclick` attributes given as text, and `script.src` all throw, for plugins and page alike, and no
policy can be made to get around it. `import()` still works. `fetch` to another site is refused, which also
keeps "no requests outside this machine" true: a cloud plugin must go through its program. This guards against mistakes, not
against a hostile plugin. An old browser without Trusted Types ignores that part.
Program output is limited to JSON and `audio/…`, never HTML. Agent text goes to programs on stdin, never in the arguments.

## 4. Clean-up

| What | Why |
|---|---|
| New `coteam_lib/plugins.py` between `messages` and `turns` | one home for manifests, `plugins.json`, note, cut, feed and calls. Both turns and the server need it |
| `run_group` moves there from `views.py` | the calls need it; `views.py` is a layer above |
| Silero and Whisper leave `views.py` (about 185 of 1255 lines) | they become the plugins' `server.py` |
| `TOOL_PATHS` leaves `core.py` and `save_config` | replaced by plugin settings |
| The spoken feed and voice note leave `turns.py` (about 95 lines) | become the general note, cut and feed |
| `chat.js`: the seven `unmic()` calls from core code become one `leave` event, one `typed`, one `sent` | core must not name a plugin's function |
| Voice and mic leave `chat.js` (about 360 of 2286 lines) | become the two `page.mjs` |
| `voice` on log entries goes | the page reads only the feed; no script reads this field any more |
| Voice parts leave `AGENTS.md` | five entries are 22% of the file (15.9 of 71.8 thousand characters), which every member loads. They go to the plugins' READMEs |

**Nice to have, not planned:** splitting `run_turn` (315 lines, of which plugins change about ten), `views.py`, and `test_coteam.py` (12,811 lines).

## 5. Steps

### How voice moves: three ways

| | Throwaway code | Human without voice |
|---|---|---|
| (a) Swap each part for its plugin in one go | little: between the two swaps, the mic in core has to talk to a plugin | never |
| **(b) Remove voice, then build the plugins on clean code** | **none** | steps 3 to 5 for summaries, 3 to 6 for the mic |
| (c) Old and new side by side (the first version of this plan) | a bridge for `voice: true`, a second feed route, two copies of Silero and Whisper, a clean-up step | never |

**Recommended: (b).** (a) sounds best, but page and server would have to change in one shared branch, or main has a Voice switch that does nothing. In (b) page and server stay apart, and the code comes back from git (`git show f46a2a3:chat.js`).

The gap is kept short: both plugin cores come first, beside today's voice. Steps 3 and 4-5 touch different code files (page and
server), so they can be written at the same time and merged one after another. Then only the work on 6 and 7 is spent without voice.
For no gap at all, hold the merge of step 3 until 4 to 7 are ready; the price is stacked branches.

### What the human does by hand

1. **Before merging step 3:** write down the two Silero paths and the two Whisper paths (Settings > Silero, Settings > Whisper). Those tabs go in
   step 3. The paths also stay in `config.json` until the first app setting saved after step 5.
2. **After step 6:** Settings > Plugins > Spoken summaries: paste Python and Model, then turn it on. The browser still knows the chosen voice.
3. **After step 7:** Settings > Plugins > Voice input: paste Program (empty means `whisper-cli` from PATH) and Model, turn it on.
4. Any time after step 4, if wanted: delete `spoken.jsonl` and `spoken.jsonl.lock` in the data folder. Nothing reads them any more.

### The steps

Each step leaves main working. After a merge that touches Python, restart coteam: turns use the new code at once, the server only then. Every step runs
`/usr/bin/python3 tests/par.py` and updates its lines in `AGENTS.md`. Page steps also need headless Chrome and screenshots, light and dark.

| Step | What | Who | Size | After |
|---|---|---|---|---|
| 0 | Page header | back | S | - |
| 1 | Plugin core on the server | back | M | 0 |
| 2 | Plugin core on the page | front | M | 1 |
| 3 | Voice leaves the page | front | M, deletion | 2 |
| 4 | Voice in turns becomes the general note, cut and feed | back | M | 3 |
| 5 | Silero and Whisper leave the server, as programs | back | M | 4 |
| 6 | Plugin: spoken summaries | front | L | 2, 4, 5 |
| 7 | Plugin: voice input | front | L | 6 |
| 8 | README | docs | S | 7 |

**Step 0. Page header.** The header from section 3, useful with or without plugins. Alone, so it can be reverted alone.
- **Files:** `server.py`, a test. **Check:** every page opened in Chrome on a home with real-looking data (reports, images, pins, live), no violation
  in the console. The human tries the mic once in the Mac app.

**Step 1. Plugin core on the server.** Find and check plugins, switch and settings, program calls, page files. No plugin ships yet.
- **Files:** new `plugins.py`; `server.py` (`GET /api/plugins`, `POST /api/plugin`, `POST /api/plugin-call`,
  `GET /plugins/<id>/page.mjs|page.css`); `settings.py:169-180` (locked paths, the shipped folder too); `run_group` moves.
- **Check:** tests with a small plugin written into the scratch home: off by default; on and settings saved; bad manifest, wrong
  `api` and bad id listed with a reason; a call works, crashes, times out (children killed), is `busy:`; no files served while off;
  a symlinked file refused; the locked paths in both CLIs' sandbox settings.

**Step 2. Plugin core on the page.** The loader, the `coteam` object, the three places, the events, Settings > Plugins (switch, fields,
errors, the trust note). Today's voice stays and doesn't use any of it.
- **Files:** `app.js`, `chat.js` (events at the places in section 1), `rail.js`, `settings.js`, `index.html`, `app.css`.
- **Check:** node tests: each event fires once where it should; a handler that throws doesn't stop a send; two plugins in either load order,
  one that never loads, one that fails at start, one turned on and off later: `get` and `plugins` as in section 2. In Chrome with a sample
  plugin: button, field, switch, `/?plugins=off`. With no plugin, the page looks as before.

**Step 3. Voice leaves the page.** All "Page" rows of section 1 go, with their tests and the README's voice part. The server can still do
voice, but nothing asks for it.
- **Files:** `chat.js`, `app.js`, `rail.js`, `settings.js`, `index.html`, `app.css`, `README.md`, tests.
- **Check:** `rg -i 'voice|whisper|silero|unmic'` over core's page files finds nothing; sending, replying, choices, `/compact` and topics still work.

**Step 4. General note, cut and feed.** `turns.py` and `messages.py` follow a manifest's `turn` part instead of the `voice` keys, in place.
`feeds/<id>.jsonl` replaces `spoken.jsonl`, the roster's `cuts` replaces `voice`, `GET /api/plugin-feed` replaces `/api/spoken`.
- **Files:** `plugins.py`, `turns.py`, `messages.py`, `server.py`, `settings.py:180`, `views.py:753`.
- **Check:** today's voice and feed tests (`test_voice`, `test_voice_all_chats`, `test_spoken_*`, `test_topic_tag_with_voice`), now with a test plugin
  that has the real note: same prompts, same cuts. New: forged fields on a queue line, a plugin off or gone still has its block cut,
  two plugins at once, a broken manifest doesn't stop the turn.
- **Known effect:** a member asked for summaries before this step may now and then still write a `<voice>` block without being asked. It shows as text
  until the first message sent with the plugin on.

**Step 5. The two programs.** `plugins/spoken-summaries/server.py` (`speak`) and `plugins/voice-input/server.py` (`transcribe`) take over the code from
`views.py`. The old routes, `TOOL_PATHS` and the `whisper` and `silero` settings go. No `plugin.json` yet, so nothing is listed.
- **Files:** the two programs, `views.py`, `core.py`, `server.py`.
- **Check:** the Silero and Whisper tests, now against the programs, with the fake Python and fake Whisper; never the real tools.
  `rg -i 'voice|whisper|silero'` over `coteam_lib` finds nothing.

**Step 6. Plugin: spoken summaries.** `plugin.json` (the note from step 4's test plugin, which then uses this file), `page.mjs`, `page.css`, and a
`README.md` with what `AGENTS.md` said about it. From the old `chat.js:940-1064`, `app.js:235-242` and the Voice setting.
- **Files:** the plugin's folder, tests, `.github/workflows` (`node --check` for `.mjs`). A change to core here means the contract was wrong: say so.
- **Check:** the old page tests, from git, against the module: window lock, hung feed read, Stop voice during a read, decode error, fallback voice.
  Off: no switch, no request, no `page.mjs`. Turned off while reading: silence. The human listens once, as members don't play sound.

**Step 7. Plugin: voice input.** The same, from the old `chat.js:1065-1303` and the Mic language setting, with Conversation.
- **Files:** the plugin's folder, tests. **Check:** the four mic tests, from git. All four combinations of the two plugins,
  both load orders, and spoken summaries turned on, turned off and failing while voice input runs. The human has one conversation in the Mac app and one in a browser.

**Step 8. README.** What plugins are, the trust note, the two shipped ones, how to install and how to write one. **Check:** someone follows it
to write a plugin with one button, in a scratch home.

## 6. Risks, costs and decisions

**Where a general system costs a lot:**
1. **The page contract is the expensive part.** Fifteen names and nine events are a promise: every later change to the composer, the
   status bar or sending has to keep them. It is this wide only because the mic and the conversation are tied into the composer.
2. **Trust can't be limited cheaply.** Running page parts in a separate frame, with messages in between, would limit them. It would also rule
   out today's mic and composer behaviour as written, and cost more than everything above.
3. **Steps 6 and 7 rewrite tests.** Many page tests cut pieces out of `chat.js` by text.

**The cheapest honest version** is this plan with a weak promise: `api: 1` may change in any release, and a plugin made for
another number is switched off with a clear message instead of half working. Shipped plugins change in the same commit. A stable promise can
wait for a third plugin. Stopping before step 7 makes no sense: voice would be gone, and the system would have no user.

| Risk | What we do about it |
|---|---|
| The conversation breaks subtly: the mic hears the voice, or never reopens | steps 6 and 7 move code and don't improve it; same test cases; the human tries it |
| Removed code comes back with something missing | the old tests come back first, then the code; the review compares with f46a2a3 |
| Steps 6 and 7 take longer than thought, and the human has no voice meanwhile | 3 to 5 are merged only when 6 can start at once |

### Decisions for the human

1. **Do the browser's own voice and recognition go into the plugins?**
   Yes: no voice code without plugins; people have to find the plugins in Settings, but nobody loses anything, as voice was never released. No: the
   mic and the voice switch are there for everyone, and so is most of the code. *Recommended: yes.*
2. **Where may plugins come from in the first version?**
   Shipped ones plus folders copied by hand; shipped only; or also install from a web address. *Recommended: shipped plus copied by hand. It costs almost
   nothing more than shipped only, and an installer needs updates and checks of its own.*
3. **Is full trust in a plugin acceptable?**
   Yes, with a clear note at the switch; or no, and page parts run in a separate frame (much bigger, and voice input would need another
   design). *Recommended: yes.*
4. **Unsandboxed agents could turn on or change a plugin. What then?**
   Accept it and say so; or installed (not shipped) plugins work only while every live team has its sandbox on. The second is an honest
   barrier, but the sandbox is off by default, so for most people such plugins would not work. *Recommended: accept and say so.*
5. **What do we promise to people who write plugins?**
   `api: 1` may change in any release, or it is kept stable from the start. *Recommended: may change, until a third plugin has proved it.*
