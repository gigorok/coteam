# Spend and plan limits

The usage ledger and the spend cap (`usage.py`; `drain` checks the cap), and the CLIs' plan limits.

- Spend: each turn appends to the team's `usage.jsonl`.
- A row's `model` is the one the turn really ran on (Claude: the `modelUsage` entry with most output; Codex: its rollout), else the
  member's, the last turn's, the CLI's default. Claude rows also carry `tokens_cached` (cache reads, already inside `tokens_in`).
- **Tokens and the daily limit** (design/SPEND.md): `row_tokens(u)` is the one counting rule, (new, cached): new = input the
  model hadn't cached + output, cached = cache reads (inside `tokens_in` for Claude and Codex, beside it for agy; an older Claude
  row without `tokens_cached` counts whole as new). `token_days` groups a ledger by local calendar day (`local_day`: the Mac's
  time; no `ts` or a backfill: no day) into the flat list `/api/overview` sends as `days` and `tokens`
  (cli, model, team, member, 7 daily `new` and `cached`). The team setting `cap_day` (`coteam settings --cap-day N`) is
  checked by `over_cap` in `drain` before a turn: today's new tokens of every member, fired ones and every CLI (agy too),
  against it; "N of M tokens today", or "usage unknown (...)" when the ledger can't be read (held, fail closed). A running
  turn finishes. It lets go on a raise or clearing (a settings save kicks waiting members) and at midnight: the server's
  60 s check calls `resume()` when the local date changes (the next start does it too). The old `cap_usd`/`cap_tokens` are
  still saved but nothing reads them (removed in the last step). `coteam usage` prints tokens by model and member (today,
  7 days) and one "all time" line.
- Claude's `$` is the API list price (an estimate on a subscription); rows carry the session id, so a rehired name's new
  session isn't undercounted by the spend cap; Codex reports tokens only, so `usage_rows` prices them from
  `CODEX_PRICES` (API list prices, by hand); `estimate` on a row marks a guess (older row without cached tokens, or
  model taken from the roster: `price_model`, which `set_cli` keeps when a member leaves codex, else their current one)
  and the page shows `~$`.
- A reached spend cap gets +$20, +$50 and Settings buttons (`capActs`, rail.js) in Needs you and on the member's latest
  "spend cap reached" chat note with no turn after it while a message of theirs still waits (`paintCap`, chat.js, which
  finds the note by that prefix of `drain`'s event). +$N reads the overview again and saves only `cap_usd`: the higher
  of the cap and what is spent, plus N, or nothing if the team is no longer over; a reached token cap or an unreadable
  ledger leaves just Settings.
- Plan limits: turns save the CLIs' rate-limit figures (Claude's `rate_limit_event`, Codex's `rate_limits` in the
  rollout) to `limits.json` in the root, account-wide; `/api/overview` serves them and the page shows them in a bottom
  status bar.
- Turns of any team write it at once, so each write stages in a tmp file of its own, and a failed save never fails the
  turn.
