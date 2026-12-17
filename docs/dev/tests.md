# Tests and trying things out

How to run the tests is in AGENTS.md.

- `tests/`: end-to-end tests with fake CLIs. `fake_claude.py` and `fake_codex.py` record each call and print the same
  event shapes and session files as the real CLIs.
- `test_<area>.py`: the tests by area. `base.py`: what they share (the environment, `CoteamTest` with its scratch home, the
  helpers); a helper only one file needs lives in that file. A file imports only `base`, never another test file (its tests would
  run twice). One file alone: `python3 tests/par.py -k test_talk.` (with the dot:
  other files have tests named `test_talk_…` or `test_page_…` too).
- Tests run git with no global or system config (set at the top of `tests/base.py`): a developer's global hooks
  cost ~0.2 s per commit. Wait with `wait_for`, not a fixed sleep; sleep only to check that nothing happens.
- When a real CLI format matters, check it with one tiny real run (`--model haiku --no-session-persistence`) and make
  the fake match.
- `coteam shutdown` refuses to run when `COTEAM_MEMBER` is set (members' env). To try it as a member, use a scratch home
  and `env -u COTEAM_MEMBER`.
- A background process started with `&` in a script ignores SIGINT; send signals from Python with `preexec_fn` resetting
  SIGINT if you need to test Ctrl+C.
