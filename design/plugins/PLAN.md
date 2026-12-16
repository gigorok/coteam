# Plugins for coteam: the plan

Nothing here is built yet. Line numbers are those of main at f46a2a3, after the macOS voices were removed.
Voice was never released (v0.4.0 has none), so nothing here keeps old voice settings or old voice data working.

**In short.** A plugin is a folder with a `plugin.json`, at most one page script and at most one program.
The page script runs in the page. The program runs once per call, in a process of its own. What a plugin
changes in a turn is written in `plugin.json` as data, so no plugin code ever runs inside a turn.
Everything is off until the human turns it on on the Plugins page. Coteam ships `voice-input`, `spoken-summaries` and the colour
themes `walnut`, `high-contrast` and `dusk`. With the first two off, the page has no microphone, no voice switch and no voice code.

That is stage 1, and the only part planned in steps. Themes, translations and a Telegram link are designed on paper in section 6, so
that stage 1 leaves room for them. Each is a later stage of its own, and each can be skipped.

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
| `index.html:102` | Whisper and Silero tabs in Settings | a Plugins page |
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

### Kinds of plugin

A plugin has one or more of these parts. It doesn't name its kind: core reads it from the files and keys that are there.

| Part | Where it is | Runs code? | When |
|---|---|---|---|
| Page part | `page.mjs`, `page.css` | in the page | stage 1 |
| Turn part | `turn` in the manifest | no: text for the agent, checked by core | stage 1 |
| Program per call | `server.py` and `calls` | a process per call | stage 1 |
| Theme | `theme` in the manifest | no: checked colours | stage 2 |
| Translation | `strings` in the manifest, and `strings.json` | no: checked texts | later |
| Long-running program | `server.py` and `run` | a process that stays | stage 3 |

**Does a data-only plugin need less trust?** A theme, yes: core checks every value, so the worst it can do is make the page hard or impossible to read.
A translation, partly: it can't run or load anything, but it can lie, for example by swapping the words on Allow and Dismiss. A turn part alone, no: it
gives agents instructions. So the Plugins page will say "colours only" or "texts only" for the first two, and show the full trust note for everything else.
A plugin with `theme` or `strings` may have no other part, or core refuses it. Otherwise "colours only" would not be true.

### Files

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
File names are fixed, so no path ever comes from a manifest. Every part is optional: a folder with only `page.css` is a valid plugin.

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
  "calls": {"speak": {"timeout": 80, "wait": 10, "reply": "audio/wav"}},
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

- `api`: must equal core's number, else the plugin is listed as "made for another coteam" and can't be on. It rises only when something that
  exists changes its meaning, not when something is added.
- A key or setting type that core doesn't know: the plugin is listed as "needs a newer coteam: `strings`" and can't be on. Never ignored
  quietly, so a plugin made for a later version never half works in an earlier one.
- `settings` types: `file` (absolute path) and `program` (absolute path or a bare name looked up on PATH, with a
  `default`). Core draws the fields, checks them when saving, and tells the page which ones were found. That
  replaces today's `ok`. No other type is needed yet.
- `calls`: what the page may ask `server.py` for. `wait` is how long a call waits for the one before it; 0 means
  refuse at once with `busy:` (Whisper). `reply` is JSON (the default) or an `audio/…` type. At most 120 s. The name `run` is refused: it is kept
  for long-running programs.
- As built in step 1: `GET /api/plugins` answers `{plugins: [...], error}` (`error` = why `plugins.json` is damaged, else null; each plugin has
  `id, name, about, shipped, path, parts, on, error, note, settings`); `name`, `about` and a setting's `default` are optional; a call's `timeout`
  is optional (default 30, at most 120) and `wait` too (default 0); a setting is `{key, label, type, hint, value, found, default?}`.

### Server side: a separate program per call

`POST /api/plugin-call {id, call, args}` runs
`<coteam's python> -I <folder>/server.py <call>`, with `{"settings": …, "args": …, "data": …}` as one line of JSON on stdin (`data` is the plugin's
data folder, as a program that stays gets it). Its stdout is
the reply; a non-zero exit is an error, with the last line of stderr as the text. It runs from `aside` (a thread),
through `run_group` (own process group, killed at the timeout, and when the program ends, so a worker it left goes too), one call at a time per plugin and call name.
Each call gets a temp folder of its own as `TMPDIR`, which core removes when the call is over however it ended (done, error, timeout, switched off), after the group is killed and before the call's lock is released; a program needs no timeout or SIGTERM handler for its files.

| | Program per call (chosen) | Python inside the server |
|---|---|---|
| Crash, endless loop, memory | one failed call; killed at the timeout | can take the server down |
| Single-threaded server | never in the loop | one slow line stops every page, Stop and the automations |
| Python version | any: `server.py` may start the Silero venv's Python | coteam's own (3.9 and up), no torch |
| Secrets, access | secrets come on stdin, not seen in `ps`; acts as the human's user | the same, plus all of coteam's memory |
| Cost | about 0.05 s to start (measured) | none |

Silero takes about 2 s a call, so 0.05 s does not matter. Loading a model is what costs: a plugin that wants to keep one loaded has a program that
stays (`"run": true`, see Telegram below), which its calls reach over a private Unix socket in `data`, and does the work in the call itself where
that fails. Voice input does so with `whisper-server`, Spoken summaries with Silero's Python. Core knows nothing of it. Such a call's
`timeout` is its own way's time plus what it gives the loaded one (20 s in both), so a hung one takes nothing from the fallback. A data
folder that can't be made or opened is left out of the line: the call runs without `data`.

### Turns: data only

The page sends `plugins: {"spoken-summaries": {"lang": "ru-RU", "gender": "f"}}` with a message. Being present
means "asked". It replaces the `voice`, `lang` and `gender` keys.

1. `page_say` puts on the queue line only plugins that are on and have a `turn`, and only fields named in it.
   A value must be a short word (`[A-Za-z0-9_-]{1,40}`). Anything else is dropped, not refused: the message matters more.
2. `run_turn` checks all of it again, as members can write queue lines, and only for messages from the page that
   aren't slash commands. Then it adds `note`, each `{field}` replaced by the text listed for that value (`*` is any
   other word, `""` is none). So only words from the manifest reach the prompt, plus one checked word.
   With `"always": true` in the `turn` part, the note needs no asking: while the plugin is on it goes to every turn whose
   answer goes to the human (page, `coteam say`, a turn on a member's reply, an automation), never to one that answers
   another member or to a slash command. Where another plugin's `cut` is already asked for in that turn, an `always`
   plugin with a `cut` is left out (one summary per answer); of two such, the first by id is taken.
3. `cut` names a tag. Its block at the very end of the answer is cut from the log, the reply and the draft, and the
   text goes to the plugin's feed, with the fields `add_spoken` writes today, when a result is delivered.
4. The roster remembers the tags a member was ever asked for (`cuts`), since its session may go on writing them,
   also after the plugin is off or gone.
5. Two plugins that are on can't share a tag: the second is refused when turned on.

`GET /api/plugin-feed?id=<id>&after=<n>` is today's `/api/spoken` for one plugin, with the same cursor rules.
One file per plugin, so a busy one can't push out another's items. Each item has a `kind`, in stage 1 always `"cut"`; readers skip kinds they don't know. Stage 3 adds `answer` and `needs` for plugins with `events`;
an `answer` item whose answer had a cut block carries the first one with words as `summary` (a string, capped as a cut block is; no key without one). It is the
result's own block; only when the result itself is empty (Codex's always is) the block of the last message said, never an earlier one's.
Any error in all this (a bad manifest, no `plugins.json`) means no note. The turn goes on; the Plugins page lists a broken plugin with its reason.

### Page side

`GET /api/plugins` lists all plugins: name, about, on, parts, `error`, and for each setting an object (`{"value": "/…", "found": true}`). For each one that is on
and has a page part, the page runs `import("/plugins/<id>/page.mjs")` and calls its default export with a `coteam`
object. A module has its own scope, so a plugin's `h` can't clash with the page's, and `import()` reports both
a syntax error and an error at start (checked in Chrome and in WebKit). What the function returns is what other plugins may use.

Built in step 2 (`app.js`, the block `plugins:`): `parts` has `page` for a `page.mjs` or a `page.css` and can't tell which, so core fetches `page.css` (put in the head as a `<style data-plugin>`; a relative `url()` in it doesn't resolve against the plugin's folder) and `page.mjs` and takes a 404 as "not there"; a plugin with only a style is `started` at once. A plugin turned off keeps its record, so it is not started twice: it runs again only after a reload (its card says so), as does one turned on from another window. `/?plugins=off` loads none and leaves a small "Plugins off" link in the status bar. A plugin's `add`/`on` after it went off or failed throw "this plugin is not running".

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
| `send` | before a message is posted; the returned object goes along as this plugin's fields (`/api/say` gets `plugins: {<id>: {...}}`, nothing when none returned any). The handler is synchronous (a promise is junk), and what it returns passes a JSON round trip and must be a plain object. It gets `{by, team, member, topic, fixed, text}`; `by` is `form`, `choice`, `palette` or `compact` |
| `sent` | it was posted, or failed: the same object with `ok`, `error` when it failed, and `at`: the members list number as of the moment the post ended, so `chat().at > sent.at` means a list asked for after it (one already in flight when it ended doesn't count). A send that fails before it is posted (files over 25 MB, an unreadable file) gives `sent` with `ok: false` and no `send` before it |
| `leave` | another chat, topic, reply target or page; the composer closed (fires beside the `unmic()` calls of the draft swap, `setReply` and leaving the chat page, and once when the composer goes from open to closed: a closed topic or a fired member; one event for the several calls of a switch, none when the composer was not open, not on each redraw) |
| `typed`, `members` | the human typed in the box; a new members list was drawn (no argument: ask `chat()`) |
| `tick`, `settings` | every 3 s, also while the page is hidden; this plugin's settings were saved |
| `plugins`, `off` | the set of running plugins changed (above); this plugin was turned off: stop what plays or records |

Every handler runs in try/catch: the error shows once with the plugin's name and the page goes on.

**Two plugins, one conversation.** Conversation belongs to `voice-input` and shows only when
`coteam.get("spoken-summaries")` is there. Each plugin works alone. `spoken-summaries` returns a small object: is it on,
turn it on and read in this window, is it busy, hush, hold while the mic records, read the feed now, the chosen voice's language,
and two callbacks (it went quiet, it was stopped).

**Browser storage.** The keys `coteam.voiceon`, `coteam.voice`, `coteam.voicelang` and `coteam.miclang` keep their names: the lines that use them move
as they are, so it costs nothing. The guess for a voice saved before its language was kept (`chat.js:1104`) goes. New plugins use `plugin.<id>.…`.

**On and off.** Turning on loads the plugin at once. Turning off sends it `off` as its last event (for the handlers it has so far, if its function had begun; one still being fetched or imported never runs), then core takes out its controls; the server
refuses its calls and leaves out its note. A module can't be unloaded, so a plugin starts once per page load: turning it on again
shows a Reload button. Never an automatic reload: unsent drafts are in memory only. Another open window notices at its next reload.

### The browser's own voice and recognition go into the plugins

They are the built-in engine of each plugin; Silero and Whisper are the better one. Reasons:
- The goal is "no voice plugin, no voice controls, no voice code". If the browser engine stayed in core, so would the mic
  state, the queue, the window lock and the conversation: about 360 lines of `chat.js`, all but the two engines.
- The browser's recognition may send audio to its maker's service. Off until turned on is the better default.

The cost: nobody sees a mic or a voice switch until they find the Plugins page. No released version had them, so nobody loses anything.

### Room left for later

Checked against the three ideas in section 6 and a cloud voice: none of them has to change anything stage 1 ships. These small rules make that true,
and stage 1 must keep them:

| Rule in stage 1 | What it leaves room for |
|---|---|
| A key, setting type, place or event core doesn't know is refused by name; `api` stays the same for additions | `theme`, `strings`, `run`, `events`, new types, places and events |
| A setting is an object in `GET /api/plugins` | a `secret` can answer `{"set": true}` without its value |
| `POST /api/plugin` takes only what changes and replies with the whole list | turning one theme on turns the other off |
| Saving `plugins.json` keeps entries and keys core doesn't know | going back a version loses nothing |
| Feed items have a `kind` | answers and "needs you" in the same feed, with the same route and cursor |
| Stdin is one line of JSON with open keys; the call name `run` is kept free | a program that stays gets the same first line, and its stdin stays open |
| The page works with plugins that have no page part | all data-only plugins |

No empty code is built for any of it: no unused types, no place names without a user, no supervisor.

**Left out of stage 1:** `secret` settings; long-running programs; marks on messages a plugin sends; hooks on tool calls, hires, schedules or Stop;
plugin pages in the side bar; plugin commands in the CLI; installing from a URL; updates; a data folder per plugin; per-team switches; dependencies (one
plugin can use another if it is there, but can't require it).

**A cloud voice on paper (ElevenLabs).** `server.py` calls the service and replies `audio/mpeg`; the page part adds its voices to
`spoken-summaries` through `get()`. It needs one addition: the `secret` type, described with Telegram in section 6.

## 3. Safety

**What a plugin may do: everything the human can.** The page part runs in coteam's page and can call every API, including the one
that starts agents. The program runs as the human's user. Turning a plugin on is the same trust as installing any
program, and the Plugins page says so, with the folder's path, next to the switch. There is no cheap way around this (see section 7).

**Installing** is copying a folder by hand. **Turning on** is a click on the Plugins page. Neither has a CLI command an agent could just run.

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
| Page script fails to load or at start | caught; shown on the Plugins page and once on the page |
| A handler throws | caught, named, skipped |
| A bad turn part | no note; the turn runs |
| A page script loops forever | **not caught**: the page freezes. `/?plugins=off` opens it without plugins; in the Mac app, set `"on": false` in `plugins.json` |

**Agent text and innerHTML.** Let the browser enforce it, with one header on the page:

```
Content-Security-Policy: require-trusted-types-for 'script'; trusted-types 'none'; connect-src 'self'; default-src 'self';
  script-src 'self' 'unsafe-inline'; style-src 'self' 'unsafe-inline'; img-src 'self' blob: data:; media-src 'self' blob:
```

I tried the first three rules with a copy of coteam, in headless Chrome and in an off-screen WebKit view on this macOS. `innerHTML`,
`insertAdjacentHTML`, `onclick` attributes given as text, and `script.src` all throw, for plugins and page alike, and no
policy can be made to get around it. `import()` still works. `fetch` to another site is refused, which also
keeps "no requests outside this machine" true: a cloud plugin must go through its program.

With only those three, a style sheet could still call other sites: in Chrome, an `@import`, a background picture and a font all went out.
With the full header none did, and the Settings page drew normally. The full header is not tried in WebKit yet.
This guards against mistakes, not against a hostile plugin, which can still open another page. An old browser without Trusted Types ignores that part.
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

### How voice moves: remove first, then build

Three ways were compared: (a) swap each part for its plugin in one go, (b) remove voice, then build the plugins on clean code, (c) keep old and new side by side.
**Recommended: (b).** It writes no throwaway code; the price is no voice during steps 3 to 5 for summaries and 3 to 6 for the mic. (a) sounds best, but page and server would
have to change in one shared branch, or main has a Voice switch that does nothing. (c) needs a bridge, two feed routes and two copies of Silero and Whisper.
In (b) page and server stay apart, and the code comes back from git (`git show f46a2a3:chat.js`).

The gap is kept short: both plugin cores come first, beside today's voice. Steps 3 and 4-5 touch different code files (page and
server), so they can be written at the same time and merged one after another. Then only the work on 6 and 7 is spent without voice.
For no gap at all, hold the merge of step 3 until 4 to 7 are ready; the price is stacked branches.

### What the human does by hand

1. **Before merging step 3:** write down the two Silero paths and the two Whisper paths (Settings > Silero, Settings > Whisper). Those tabs go in
   step 3. The paths also stay in `config.json` until the first app setting saved after step 5.
2. **After step 6:** Plugins > Spoken summaries: paste Python and Model, then turn it on. The browser still knows the chosen voice.
3. **After step 7:** Plugins > Voice input: paste Program (empty means `whisper-cli` from PATH) and Model, turn it on.
4. Any time after step 4, if wanted: delete `spoken.jsonl` and `spoken.jsonl.lock` in the data folder. Nothing reads them any more.

### The steps of stage 1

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
- **Files:** `server.py`, a test. **Check:** every page opened in Chrome and in an off-screen WebKit view, on a home with real-looking data (reports,
  images, pins, live), no violation in the console. The human tries the mic and a spoken answer once in the Mac app.

**Step 1. Plugin core on the server.** Find and check plugins, switch and settings, program calls, page files. No plugin ships yet.
- **Files:** new `plugins.py`; `server.py` (`GET /api/plugins`, `POST /api/plugin`, `POST /api/plugin-call`,
  `GET /plugins/<id>/page.mjs|page.css`); `settings.py:169-180` (locked paths, the shipped folder too); `run_group` moves.
- **Check:** tests with a small plugin written into the scratch home: off by default; on and settings saved; bad manifest, wrong
  `api` and bad id listed with a reason; a call works, crashes, times out (children killed), is `busy:`; no files served while off;
  a symlinked file refused; the locked paths in both CLIs' sandbox settings; an unknown key refused by name; a save keeps entries core doesn't know.

**Step 2. Plugin core on the page.** The loader, the `coteam` object, the three places, the events, the Plugins page (switch, fields,
errors, the trust note). Today's voice stays and doesn't use any of it.
- **Files:** `app.js`, `chat.js` (events at the places in section 1), `rail.js`, `settings.js`, `index.html`, `app.css`.
- **Check:** node tests: each event fires once where it should; a handler that throws doesn't stop a send; two plugins in either load order,
  one that never loads, one that fails at start, one turned on and off later: `get` and `plugins` as in section 2. In Chrome with a sample
  plugin: button, field, switch, `/?plugins=off`; also one with only `page.css`. With no plugin, the page looks as before.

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
- **Built:** helpers in `plugins.py` (`turn_plugins`, `asked_plugins`, `turn_note`, `split_cuts`, `hold_back`, `feed_add`, `plugin_feed`); `feed_cut` in `turns.py`.
  A non-dict value for a known plugin still counts as asked, with no fields. The second log entry that carried a result-only summary is gone: the
  summary lives in the feed alone, and `voice` is no log key any more. The page still sends `voice` and reads `/api/spoken` until step 3.
- **Known effect:** a member asked for summaries before this step may now and then still write a `<voice>` block without being asked. It shows as text
  until the first message sent with the plugin on.

**Step 5. The two programs.** `plugins/spoken-summaries/server.py` (`speak`) and `plugins/voice-input/server.py` (`transcribe`) take over the code from
`views.py`. The old routes, `TOOL_PATHS` and the `whisper` and `silero` settings go. No `plugin.json` yet, so nothing is listed.
- **Files:** the two programs, `views.py`, `core.py`, `server.py`.
- **Check:** the Silero and Whisper tests, now against the programs, with the fake Python and fake Whisper; never the real tools.
  `rg -i 'voice|whisper|silero'` over `coteam_lib` finds nothing.
- **Done (branch back-plugin-programs). What steps 6 and 7 put in the manifests:**
  - spoken-summaries: settings `python` (`file`) and `model` (`file`). Calls: `speak` `{timeout: 80, wait: 10, reply: "audio/wav"}`, args
    `{voice: "Silero xenia", text}` (text 1 to 1000 characters) -> WAV bytes; `voices` `{timeout: 5}` (wait 0, JSON), args `{}` ->
    `[{name, lang: "ru_RU"}]`, `[]` while not set up (an extra call: the page's voice list comes from it, as `/api/voices` did).
  - voice-input: settings `bin` (`program`, `default: "whisper-cli"`) and `model` (`file`). Call `transcribe` `{timeout: 80, wait: 0}`, args
    `{audio: base64 16 kHz mono 16-bit WAV, lang: "ru-RU", prompt?: up to 500 characters}` -> `{text}` (`""` for silence).
  - Neither program has a timeout or signal handler of its own: core's timeout kills the group and removes the call's `TMPDIR`.
    Quitting: `coteam ui` ends on SIGTERM (the Mac app) as on Ctrl+C, and kills every call in flight (`quit_calls`) and removes its folder before it exits; no call starts after that. A SIGKILL or a crash of the server can't, so its calls and folders stay.
    Errors are the old texts (`no such voice`, `whisper is not set up: see the Plugins page`, `busy: …` from core's lock; a timeout is core's `<call> took over N s and was stopped`). The old `whisper` and `silero`
    keys in `config.json` are ignored and the first save drops them. The page still calls the old routes until step 3.

**Step 6. Plugin: spoken summaries.** `plugin.json` (the note from step 4's test plugin, which then uses this file), `page.mjs`, `page.css`, and a
`README.md` with what `AGENTS.md` said about it. From the old `chat.js:940-1064`, `app.js:235-242` and the Voice setting.
- **Files:** the plugin's folder, tests, `.github/workflows` (`node --check` for `.mjs`). A change to core here means the contract was wrong: say so.
- **Check:** the old page tests, from git, against the module: window lock, hung feed read, Stop voice during a read, decode error, fallback voice.
  Off: no switch, no request, no `page.mjs`. Turned off while reading: silence. The human listens once, as members don't play sound.
- **Built:** `plugins/spoken-summaries/` (`plugin.json`, `page.mjs`, `page.css`, `README.md`); it uses only the `coteam` object, core is unchanged. Its object
  for step 7: `{on, start, busy, hush, hold, read, lang, gender, onQuiet, onStopped}`. `read()` resolves to true only when a feed read that began after the call succeeded in that window (what it brought is queued), false in every other case (failed or timed out, which shows as a poll's error and clears at the next good read, no scrolling; off; no lock; the generation changed; a browser that can't speak); it never rejects. A saved Silero voice is kept while Silero isn't set up (the picker shows
  "(not set up)") and dropped only when the program lists voices without it. A `send` handler that returns `{lang: "", gender: ""}` still asks (an empty object wouldn't be sent).

**Step 7. Plugin: voice input.** The same, from the old `chat.js:1065-1303` and the Mic language setting, with Conversation.
- **Files:** the plugin's folder, tests. **Check:** the four mic tests, from git. All four combinations of the two plugins,
  both load orders, and spoken summaries turned on, turned off and failing while voice input runs. The human has one conversation in the Mac app and one in a browser.

**Step 8. README.** What plugins are, the trust note, the two shipped ones, how to install and how to write one. **Check:** someone follows it
to write a plugin with one button, in a scratch home.

### Later stages, each optional

| Stage | What | Size | Needs |
|---|---|---|---|
| 2 | Themes: fixed colours become variables, the `theme` key, the choice in Settings, three shipped themes | S + S | stage 1 |
| 3 | Telegram tells you: `secret` settings (S), answers and "needs you" in the feed (S), long-running programs (M), the plugin (M) | M-L | stage 1 |
| 4 | Telegram writes for you: the "via Telegram" mark (S), the plugin's half that writes (M) | M | stage 3 |
| 5 | Translation: the function and the loader (M), then five branches, one per page script (S to M each), the first language (M) | L | stage 1 |

A fast voice conversation with a small model in front of the leads has a plan of its own, with measured times: [TALK.md](TALK.md).

This is the recommended order. 2 and 5 depend on nothing but stage 1, so they can change places. Section 6 has the designs.
Theme comes first as it is the smallest and the first user of "data only". Translation comes last as it costs the most and goes on costing.

## 6. Three later plugins, on paper

### A theme

**The folder** has only `plugin.json`:

```json
{"api": 1, "name": "Warm", "about": "Brown and cream.",
 "theme": {"dark": {"bg": "#1d1916", "panel": "#26211d"}, "light": {"bg": "#f7f3ec"}}}
```

A colour that isn't given stays coteam's own. Light and dark are the two halves of one theme, so Auto, Light and Dark work as today.

**What the code looks like now.** It is in good shape for this: the palettes are 16 variables at the top of `app.css`, and about 440 lines use them. The page scripts
have no colours of their own. About 45 colours in `app.css` are still fixed. About 15 of them are white or dark text on coloured marks: those become two or three new
variables. The rest can stay: shadows, the picture viewer (dark on purpose), and the members' own colours (`:611-612`), which work on any dark or light background.
The logo stays too. The Mac app sets no colours, so its title bar follows macOS; it doesn't follow today's Light and Dark choice either.

**As built (the server's half).**

- `theme` takes `dark` and/or `light`, each `{name: colour}`. The names are `THEME_COLOURS` in `coteam_lib/plugins.py`: the colour variables of `app.css`'s
  `:root` (a test compares the two, so a new variable goes into the tuple). A value is `#rgb` or `#rrggbb` and nothing else, checked for every name, known or not.
  A bad value or shape refuses the plugin; a key beside `dark` and `light` "needs a newer coteam"; an unknown colour name is skipped and named in the entry's `note`.
- A theme has no other part: with `settings`, `calls`, `turn`, `page.mjs`, `page.css` or `server.py` it is refused, naming them.
- `GET /api/plugins`: a theme is an entry with `parts: ["theme"]`; a picker needs its `id`, `name`, `on` and `note` (`note` is null when there is nothing to say).
- `POST /api/plugin` turning a theme on turns every other theme off in the same save, also one whose folder is broken or gone just then: the entry of a theme that was
  switched on carries `"theme": true`. Two switched on by hand: the first folder wins, and the list says the same. Older versions keep the entry and the mark as they are. With `theme: true` (sent by a switch-on where the row said "only colours", on the Plugins page or in Settings > General > Colours) a folder that holds code now is refused and nothing is saved; switching off is never refused.
- `GET /theme.css` is written by core from the checked values: `:root:not([data-theme=light])` for dark and `:root[data-theme=light]` for light (each with `accent-color: var(--focus)`, so radios and checkboxes follow), so a colour that
  isn't given stays coteam's own. (A plain `:root` would give light the dark colours `app.css` doesn't set again, such as `claude`.) Empty without a theme; `no-store`.
- The page links it (`#theme-css`) right after `app.css`, so it is there before the first paint; `/?plugins=off` removes the link, for a theme nobody can read.
  A switch shows after a reload, or when the page reads the link again.
- In the page: Settings > General has "Colours" under Theme (coteam's own, then each theme that reads; no row without one), the same switch as on the Plugins page, where a theme says it is only colours in place of the trust note, with its `note`. A switch applies at once (`#theme-css` gets a new address); other windows take it on the next return to them. With `?plugins=off` the choice says themes are off.

**What stops it loading from other sites.** A value can only be `#rgb` or `#rrggbb`: no `url()`, no names, no functions, so there is nothing to load.
A free CSS file would be a different thing: it can hide the sandbox warning or draw a false one. Who wants that can ship a `page.css` in stage 1 already, with the full
trust note. Fonts, sizes and backgrounds are not part of a theme.

**Contract:** the 16 names, plus the new ones. Adding a name later is free; a name core drops is skipped with a note on the Plugins page, so old themes keep working.

### A translation

**The folder** has `plugin.json` with `"strings": "de"`, and `strings.json`, whose keys are the English texts:

```json
{"Archive": "Archivieren", "{n} member": {"one": "{n} Mitglied", "other": "{n} Mitglieder"}}
```

**How much text.** Counted with a script that reads the code, so roughly: 600 different texts in the five page scripts (settings 220, chat 180, rail 110, app 90,
members 70, some shared) and 150 in `index.html`. About 185 places in the scripts put values into a text. 161 places on the server raise an error text.

| Part | How |
|---|---|
| One function | `t("Archive")`, `t("{n} queued", {n})`. No entry: the English key itself. So with no translation nothing changes, and the page tests that name English texts stay as they are |
| `index.html` | no change to the file: at the start, core looks up its texts, titles and labels in the list |
| Plurals | `tn(n, "{n} member", "{n} members")` with the browser's `Intl.PluralRules`; a language gives the forms it has. Replaces about 12 hand-made `n === 1 ? …` |
| Texts built from parts | become one text with names in it. This is the real work: word order differs, so the pieces can't be translated alone |
| Dates and times | the helpers already use the browser's own language. They get the page's instead, English included; "3 h ago" goes through `t` |
| Server errors | stay English at first. Later the twenty a person really meets can get a short code beside the text in the reply; that adds a field and breaks nothing |
| Loading | `GET /strings.js`, written by core from the checked file, before `app.js`, since some texts are made as the scripts load. Changing language needs a reload |

Never put `t` inside `h()` or `el()`: they also draw agents' text, and an agent's "Done" must stay as written.
Checked by core: texts only, and the same `{names}` as in the key, else that text stays English.

**What must never be translated,** because a program or an agent reads it:
- what agents are told to write: `Needs you:` and the other status lines, the states (`working`, `blocked`), `Branch:`, `Commit:`, `Tests:`, `Screenshots:`, `Not checked:`,
  `(recommended)`, the `choice` block, the `<topic>` and `<voice>` tags;
- everything sent to agents: prompts, roles, notes, `Attached files:`, the answer to a choice;
- coteam's own lines in a log (`spend cap reached`, `turn failed…`, `stopped by…`): the server and the page recognise them by their text;
- commands and their output, names, paths, and setting values such as `none` or `mon-fri`. Whatever agents and people wrote.

The page may show "Tests" in another language as the title of a report card; the line in the message stays.

**What core must change first:** a few places read their own shown text back, for example `chat.js:1419` (does the button say "Pin"?) and `app.js:170` (cuts off " ago").
They must ask the state instead.

**File by file?** Yes. After the function and the loader, each script is a branch of its own, and main works after each: a text not yet moved is simply English. Settings first, as it
has the most plain text; chat last. **The lasting cost:** every new text has to go through `t`, and an English text that is edited loses its translation until someone
updates it. A test lists missing and unused keys. The Mac app's own menus and questions stay English.

### Telegram

**The folder** has `plugin.json` and `server.py`. New keys: `"run": true`, `"events": ["answer", "needs"]`, and the setting types `secret` (the bot's token) and `text` (the allowed id).

**How it gets events.** Nothing new to read: the plugin asks `GET /api/plugin-feed?id=telegram&after=<n>` every few seconds, one small file and a cursor. What is new is who writes to it. For a
plugin with `events`, a turn adds
- `answer`: team, member, topic and the full text, at the place where a result is marked today as being for the human (`turns.py:513`);
- `needs`: the lead's `Needs you:` line, at the end of the lead's turn, if it changed. The server has to learn to read that line; today only the page does (`app.js:596`).

With no such plugin on, nothing is written. The place read last is kept by the plugin, in a small data folder that core gives it.

**A program that always runs.** The model is the keep-awake child (`views.py:390`): the server starts it and looks at it every 10 s.

| What happens | Then |
|---|---|
| It crashes | started again after 10 s, then 20 s, and so on up to 10 min. the Plugins page shows "stopped" and the last lines it wrote |
| Turned off, or a setting saved | its stdin is closed: that means "stop". After 5 s TERM, then KILL, by its own process group. After a saved setting it starts again |
| The server stops, crashes or is killed | its stdin closes by itself, and the program must end then. A hung one could stay; it keeps the lock, so the Plugins page can say so |
| Two servers on one data folder | only one copy runs: it holds a file lock for as long as it lives |
| The Mac sleeps | everything waits, agents too. "Keep awake" already exists for that |
| The app is closed | nothing runs, agents neither. Telegram keeps messages for up to 24 hours, says its documentation |

I tried the stdin and lock part with a small script on this Mac (Python 3.9): the parent killed with KILL, the child gone and the lock free within a second.

After a sleep or a restart, old messages arrive all at once. The plugin runs only those of the last hour and answers the others with "too old, send it again".

**How it writes as the human (stage 4).** Through `/api/say`, as the page does. A reply to an answer in Telegram goes to that member, in that topic; any other message goes to the
assistant team's lead, or to the member chosen in the plugin's settings. `/api/say` gets one new field, `via`, kept with the message, and the chat shows "via Telegram" by it. It is a note for the human, not a proof: any
program on this Mac can call that route.

**Who may write.** One numeric user id, typed into the plugin's settings, and only in a private chat. Anyone can find a bot and write to it, so everybody else gets no answer at all, and the Plugins page shows how many
were refused. The plugin offers only "send a message": no hiring, no settings, no sandbox switch. Still, agents run commands, so whoever holds the unlocked phone or the Telegram account holds the team.

**The token.** It goes into a file of its own, `plugin-secrets.json`, readable only by the human's user. The page is told only that it is set. The program gets it on stdin, never in its arguments.
- Sandboxed members could still read it, since the sandbox limits writing, not reading. So both CLIs' sandbox settings must deny reading this file. Only real runs can show that this holds; I have not checked it.
- With the sandbox off, any agent can read it. With the token an agent can read what the human sends to the bot, and write to the human as the bot.
  It can't write to the teams as the human that way, but such an agent can already do that on this Mac.

**What leaves the machine** (as first designed; see "As built" for what is sent now): every answer meant for the human, in full, with the names of team and member. Bot chats are not end-to-end encrypted, so Telegram can read them. A setting "short" sends only "Web team, lead: answered".
Text goes as plain text with link previews off, or Telegram would open the links in it. Nothing is sent from teams the human leaves out in the plugin's settings. Pictures and files are not sent.

**Plugin, or a program of its own?**

| | Separate program on today's API | Plugin |
|---|---|---|
| Work in coteam | none | S + S + M, then S |
| Starts and stops | by hand or with the system's own tools | with coteam |
| New answers | reads `/api/overview` every few seconds, then a log for the full text | one feed with a cursor |
| the plugin's settings, token | a file of its own, readable by every agent | on the Plugins page, closed to sandboxed members |
| Mark "via Telegram" | not possible today | yes |

A separate program is the cheapest way to have it soon, and possible now. The plugin is better for everybody else, and most of its core work (the feed, the supervisor, secrets) also serves a
cloud voice, a mail or a chat plugin. **Recommended: the plugin, in two stages,** first the half that only tells, then the half that writes.

**As built (the core half of stage 3).** Where it differs from the text above:
- A hung program does not outlive a killed server: it runs under `coteam_lib/watch.py`, which holds the server's pipe and sends TERM, then KILL. Its lock is held only as long as it lives.
- `needs` is written after each result of the lead's turn and at its end, so a background task doesn't hold it back.
- `answer` is every result marked for the human, also a member's on another member's reply (the chat's badge skips those). Its text is cut at 16,000 characters.
- A program that ends is noticed at the next look, up to 10 s later. Its data folder is `plugin-data/<id>` in the root: sandboxed members can't write it, but can read it. So a program keeps no secret there.
- Both CLIs have a read denial (Claude `sandbox.filesystem.denyRead` and a `Read` deny rule, Codex `"deny"` in the permission profile). Claude's is checked with one real run on macOS; Codex's is not.
- `set` of a secret is all a page learns. Programs' stderr lines and errors have secret values replaced; a call's own reply is not looked at.
- The plugin (`plugins/telegram/`) sends: `needs` in full, an `answer` as "<Team>, <member>: <summary>", the item's summary, spoken or its own (at most the 1,000 characters of a cut block), else "<Team>, <member>: <gist>", about 200 characters of its first prose, picked without a model ("answered" where there is neither). The human decided this later: the phone says what the answer is about, and Telegram can read it. The human then decided that the phone always gets a short summary: Telegram's `turn` part is `always`, with its own tag `<phone>`, so no separate model call is made. It costs the note (about 90 tokens) and a few dozen words of output on every turn that answers the human, and both stay in the member's session. The beginning is left for an answer without a block (a member that left it out). Messages are sent always, also while the window is in view (the human's decision). The wording is one function.
- One topic per team in the private chat with the bot, no group (the human's decision, after messages of all teams mixed in one stream). So the program no longer only sends messages: it turns the bot's topics in private chats on (`setMySettings`, `has_topics_enabled`, its one change to the bot), makes a topic at a team's first message (`createForumTopic`) and renames it with the team (`editForumTopic`). In a topic a message loses the team's name. The map team id to topic is `topics.json` in its data folder, for one bot id and chat id, with no token. Where topics can't be turned on, a topic is refused or a deleted one can't be made again, the message goes outside the topics with the team's name: none is lost over a topic. Only `getMe` and `sendMessage` are waited for; anything about topics is tried once, and again at a later message. There is no setting for it.
- Writing (stage 4), where it differs from "How it writes as the human": there is a topic per team now, so what the human writes in a team's topic goes to that team's `lead`, with no coteam topic (the lead files it). Also a Telegram reply to another member's message goes to the lead, and takes no quote along. Outside a team's topic nothing is guessed: the bot says to write in one. No assistant default, no setting. A second thread of the program long-polls `getUpdates`; the place (`offset`, for one bot) is saved after each update, so a stop in between repeats one and loses none; the first start passes over what waits, and after 6 quiet days it asks for all that waits, as Telegram then numbers updates anew. Older than an hour: not sent, and the human is told. 👀 marks what coteam took; its reason for a refusal is sent back. `via` is checked against the plugins that are on.

## 7. Risks, costs and decisions

**Where a general system costs a lot:**
1. **The page contract is the expensive part.** Fifteen names and nine events are a promise: every later change to the composer, the
   status bar or sending has to keep them. It is this wide only because the mic and the conversation are tied into the composer.
2. **Trust can't be limited cheaply.** Running page parts in a separate frame, with messages in between, would limit them. It would also rule
   out today's mic and composer behaviour as written, and cost more than everything above.
3. **Steps 6 and 7 rewrite tests.** Many page tests cut pieces out of `chat.js` by text.

**The cheapest honest version** is stage 1 with a weak promise: `api: 1` may change in any release, and a plugin made for
another number is switched off with a clear message instead of half working. Shipped plugins change in the same commit. A stable promise can
wait until one more plugin with a page part exists. This was decision 5 before; I take it as agreed unless the human objects.
Stopping before step 7 makes no sense: voice would be gone, and the system would have no user. Stopping after stage 1 is fine.

| Risk | What we do about it |
|---|---|
| The conversation breaks subtly: the mic hears the voice, or never reopens | steps 6 and 7 move code and don't improve it; same test cases; the human tries it |
| Removed code comes back with something missing | the old tests come back first, then the code; the review compares with f46a2a3 |
| Stage 1 blocks a later kind after all | the table "Room left for later" is part of the review of steps 1, 2 and 4 |
| Steps 6 and 7 take longer than thought, and the human has no voice meanwhile | 3 to 5 are merged only when 6 can start at once |

### Decisions for the human

1. **Do the browser's own voice and recognition go into the plugins?**
   Yes: no voice code without plugins; people have to find the plugins in Settings, but nobody loses anything, as voice was never released. No: the
   mic and the voice switch are there for everyone, and so is most of the code. *Recommended: yes.*
2. **Where may plugins come from in the first version?**
   Shipped ones plus folders copied by hand; shipped only; or also install from a web address. *Recommended: shipped plus copied by hand. It costs almost
   nothing more than shipped only, and an installer needs updates and checks of its own.*
3. **Is full trust in a plugin with code acceptable, also when agents run without a sandbox?**
   Such a plugin can do all the human can, and an agent outside the sandbox could turn one on or change it, as it can change coteam itself today.
   Yes, and say so at the switch; or no: page parts run in a separate frame (much bigger, and voice input needs another design), and installed plugins work only while
   every live team has its sandbox on. *Recommended: yes. Themes are checked by core and need no such trust.*
4. **May Telegram only tell, or also write?**
   Both send the answers through Telegram's servers. Only telling: nobody outside this Mac can start an agent. Also writing: whoever holds the phone or the account can.
   *Recommended: first only tell (stage 3); decide on writing (stage 4) after using that for a while.*
5. **Which later stages, and in which order?**
   Themes are small. Telegram is medium, twice. Translation is the largest and costs a little with every new text. *Recommended: themes, then Telegram; translation only
   when there is a language someone will use and keep up to date. Nothing in stage 1 depends on the answer.*
