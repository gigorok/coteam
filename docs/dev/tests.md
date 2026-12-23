# Tests and trying things out

How to run the tests is in AGENTS.md.

- `tests/`: end-to-end tests with fake CLIs. `fake_claude.py` and `fake_codex.py` record each call and print the same
  event shapes and session files as the real CLIs; `fake_agy.py` follows the real runs in `tests/fixtures/agy-*.jsonl`
  (a test holds its lines to their keys), env `COTEAM_AGY`, `COTEAM_AGY_HOME`.
- `test_<area>.py`: the tests by area. `base.py`: what they share (the environment, `CoteamTest` with its scratch home, the
  helpers); a helper only one file needs lives in that file. A file imports only `base`, never another test file (its tests would
  run twice). One file alone: `python3 tests/par.py -k test_talk.` (with the dot:
  other files have tests named `test_talk_…` or `test_page_…` too).
- A page test calls the page's real functions: `self.page(js)` runs `js` in the whole page under node (`tests/page.js`: `index.html`
  as a small fake DOM and its scripts, loaded as they are) and gives back what it `return`s.
  - In `js` the page's own names are there: set its state (`team = "t"; members = [...]`), call a function, read the nodes it drew
    (`$("log").querySelector(".who").textContent`). Don't cut functions out of the source: such a test breaks when code moves.
  - `fake` steers the rest: `fake.answer = (url, body) => ...` is the server, `fake.asked` the requests, `fake.run()` runs the waiting
    timeouts, `await fake.settle()` lets promises go on. A `function` of the page can be replaced (`older = async () => ...`), a `const` can't.
    `console.log` in `js` goes to stderr: you see it when the test fails. An error the page catches and shows on its error line
    fails the test (also one shown after `js` returned),
    unless the test takes it with `fake.error()`, which gives the line's text; reading `$("err")` doesn't count.
  - The route and the polls don't start by themselves. There is no layout or CSS: a test sets the sizes it needs, and looks are
    checked in a browser (AGENTS.md). What the DOM lacks throws: add it to `page.js`.
  - A test of the chat's log puts `LOG_PAGE` (base.py) before its `js`: a fake log server and 50 px a line. One that must read the
    chat's source takes `chat_text()`, not one file.
  - Many tests still cut functions out of the source. When one breaks and you are there anyway, move it to `self.page`.
- Tests run git with no global or system config (set at the top of `tests/base.py`): a developer's global hooks
  cost ~0.2 s per commit. Wait with `wait_for`, not a fixed sleep; sleep only to check that nothing happens.
- A check script that drives a browser starts it with `chrome()` of `tests/chrome.mjs`, never itself: a `finally` doesn't run
  when a script is killed or its output pipe closes (`| head`), and a headless Chrome left behind can be taken by macOS for
  the running Google Chrome, so the human's opens no window. `COTEAM_CHROME` names another browser binary.
- When a real CLI format matters, check it with one tiny real run (`--model haiku --no-session-persistence`) and make
  the fake match.
- `coteam shutdown` refuses to run when `COTEAM_MEMBER` is set (members' env). To try it as a member, use a scratch home
  and `env -u COTEAM_MEMBER`.
- A background process started with `&` in a script ignores SIGINT; send signals from Python with `preexec_fn` resetting
  SIGINT if you need to test Ctrl+C.
