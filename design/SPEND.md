# Tokens instead of dollars

A plan, no code yet. Base: main 49cbc9d. Area: `usage.py`, `docs/dev/spend.md`.

Decided by the human: no dollars in the page or the CLI, no dollar cap; tokens for today and the last 7 days, split
by model, then team, then member; no lifetime total as the headline; one guard, an optional daily token limit per
team; the plan quotas in the bottom bar stay as they are.

## In short

- The ledger (`usage.jsonl`, a row per turn) already has what is needed: a time, the member, the CLI and tokens. Two
  things are missing in a row: the model a Claude turn really ran on (about 70% of Claude rows say `model: null`) and
  Claude's cache reads as their own number. Step 1 adds both; nothing else changes on disk.
- One function says what a row's tokens are, the same way for the three CLIs: **new tokens** (input without cache
  reads, plus output) and **cached** (cache reads) beside it. The page shows `12.4M (+540M cached)`; the daily limit
  counts the new ones. Why not one sum: cache reads are 97% or more of it (measured, section 2.1), so the sum mostly
  says how long the sessions are. This is question 1; the other choice is a one-line change.
- Days are calendar days in this Mac's time, as the dashboard's bars already are. The limit starts again at midnight.
- The server sends one flat list (`cli, model, team, member`, 7 daily numbers); the page sums it any way it shows it.
- Five small branches: two server steps that only add, two page steps, one server step that deletes the dollars.

## 1. What exists today

| Where | What it does | After |
|---|---|---|
| `turns.py` `on_usage` | Appends a row per CLI result: `ts, member, cli, model, session, cost_usd, tokens_in, tokens_out, tokens_cached?, window?, turns`. `model` is the roster's for Claude and agy (often null), the rollout's for Codex | Row gets the real model and Claude's cache reads |
| `clis.py` events | Claude: `tokens_in` = input + cache creation + cache reads, per turn; `cost_usd` the session's running total. Codex: `tokens_in` includes `tokens_cached`, all running totals. agy: `tokens_in` without `tokens_cached`, running totals, `cost_usd: 0` | Claude also yields `tokens_cached` |
| `usage.py` `usage_rows` | Turns running totals into per-turn figures (per member and session; a backfill row counts whole); prices Codex rows from `CODEX_PRICES`, marks `estimate` | Keeps the differences, loses the prices |
| `usage.py` `read_usage`, `usage` | Lifetime sums per member and team: dollars, tokens in and out, agy's `tokens_cache`, turns | Goes; a per-day reader replaces it |
| `usage.py` `over_cap` | Lifetime `cap_usd` and `cap_tokens` from `team.json`; an unreadable ledger holds turns ("spend unknown") | One rule: today's tokens against `cap_day`; still fails closed |
| `turns.py` `drain` | Before each turn: over the cap, so the message waits and the log gets one "spend cap reached (...)" event | Same, new words |
| `settings.py` | `cap_usd`, `cap_tokens` in `SETTINGS`; saving settings kicks waiting members | `cap_day` instead |
| `coteam` | `settings --cap-usd/--cap-tokens`, `new-team` the same; `usage` prints $ and tokens per member, lifetime | `--cap-day`; `usage` prints tokens by period |
| `views.py` `overview` | Reads each team's ledger three times a poll; sends `total`, `by_member` (lifetime), `week` (7 local days: $ and tokens), `week_usd`, `today.cost_usd`, `cap_usd`, `cap_tokens`, `over` | One read a team; sends the flat token list |
| `server.py` | `/api/usage`: one team's lifetime sums. Nothing calls it (page, tests) | Goes |
| `roster.py` | `price_model`: what priced a member's old Codex rows, kept on a CLI switch | Goes |
| `core.py` | `CODEX_PRICES` | Goes |
| Templates | `cap_usd`, `cap_tokens` in the five shipped files (`bugfix-sprint`: $20) and in saved ones | `cap_day: null` |
| Page: dashboard (`rail.js`) | "Spend this week" ($ total, bars per day, top five teams with cap meters), "Today" ($ at API prices), Needs you item "Spend cap reached" | Tokens card, see 2.3 |
| Page: team (`rail.js`, `app.js`) | `spendFact` ("$12.30 of $20"), `meter`, amber from 70% or over $50 with no cap, Teams page the same | "Today 3.1M of 20M", meter on the daily limit |
| Page: chat (`chat.js`) | Header and About: "N turns, N tokens, $N" (lifetime); `paintCap` puts +$20, +$50, Settings on the cap note | "today N, 7 days N"; only Settings |
| Page: Live, Pip (`members.js`, `app.js`) | "spend cap reached: ..., new turns wait"; Pip's "cap" pose | New words |
| Page: settings (`settings.js`) | Fields "Spend cap in $", "Token cap"; the assistant's the same | One field "Daily token limit" |
| Limits bar, "Plan left" card | Plan quotas from `limits.json` (Claude, Codex, agy) | Unchanged |
| Docs | `docs/dev/spend.md`, a line in `clis.md` and `page.md`, README (Guardrails, Cost, Spend), telegram README | Rewritten in the last step |

## 2. The new model

### 2.1 What a token count is

A row gives two numbers, computed in one place (`row_tokens(u)` in `usage.py`, after the differences):

| CLI | new | cached |
|---|---|---|
| Claude | `tokens_in - tokens_cached + tokens_out` | `tokens_cached` (new field: `cache_read_input_tokens`) |
| Codex | `tokens_in - min(tokens_cached, tokens_in) + tokens_out` | `tokens_cached` |
| agy | `tokens_in + tokens_out` | `tokens_cached` |

So for each CLI: new = input the model had not cached (cache writes are new input) + everything it wrote; cached =
what it read again from its cache. Thinking is inside each CLI's output figure as the CLI reports it; nothing is
added for it.

Measured on one busy team's ledger (4,646 rows in six weeks, 1.1 MB, read in 8 ms):

- A busy day: 553M tokens with cache reads (Claude 448M, Codex 105M), of which output 1.7M.
- Codex, same day: 105M with cache reads, 2.6M without. Over the whole ledger 97% of Codex input is cache reads.
- One Claude turn: 356k tokens in the middle case, 30M at most, because every tool call reads the context again.

A sum with cache reads measures session length times tool calls. Providers also weigh a cache read at about a tenth
of new input, so the sum says little about a plan quota. Hence new tokens as the number and the limit, cached shown
beside it in muted text.

Old Claude rows have no `tokens_cached`: they count whole as new. They leave "today" after a day and the 7-day view
after a week; no repair.

### 2.2 Periods

- A row belongs to the local calendar day its turn ended (`ts`, read as this Mac's time: `when(ts).astimezone().date()`,
  as `overview` does now).
- **Today**: since local midnight. **Last 7 days**: today and the six days before it. No rolling windows: a number
  that changes without a turn is hard to read.
- Rows without `ts` or of a `backfill` are in no period.

### 2.3 The split and where it shows

The server groups by `(cli, model, team, member)`; the page sums.

- `model` in a new row is the model the turn ran on: `transcript_model(m)` for Claude and Codex (already read once a
  turn for `last_model`; read it once and share it), else the roster's, else `default_model(cli)`.
  `# shortcut:` a turn's subagents on another model count under the member's model.
- The page names a model with `modelLabel(cli, model)`, which it has. A row with no model (old Claude rows) shows as
  "Claude, model not recorded" and is gone after a week.
- Dashboard: the "Spend this week" card becomes "Tokens": the 7 bars (new tokens a day), then a row per model with
  two numbers (today, 7 days) and the cached part muted. A model row opens to its teams, a team to its members
  (`<details>`; which are open is kept across polls as `allTapes` is). The "Today" card loses its dollar figure.
- Team header, Details panel and Teams page: "Today 3.1M" and, with a limit, "of 20M" and the meter.
- Chat header and About: "today 1.2M, 7 days 9.8M" for the member.
- `coteam usage` (one team): the same table as text, model then member, and the limit line.

### 2.4 The daily limit

- Setting `cap_day` in `team.json` (whole number of tokens, empty: no limit); `coteam settings --cap-day N`. A new
  name, not `cap_tokens`: an old lifetime cap must not turn into a daily one silently.
- Counts today's new tokens of every member of the team, every CLI, fired members too.
- Checked where the cap is now: `drain`, before a turn starts. A running turn finishes, so a day can end above the
  limit by the turns that were running. An unreadable ledger with a limit set holds turns ("usage unknown").
- Release: a higher or empty limit (saving settings kicks waiting members, as now), or the new day. For the new day
  the server's loop, in its 60 s check, calls `resume()` when the local date has changed. With the server off, the
  next start does it.
- A reached limit offers only "Settings". No one-click raise.

### 2.5 The contract

Ledger row (step 1, only additions): `model` always the real one; Claude rows get `tokens_cached`.
`cost_usd` stays in the row as the CLI gave it and nothing reads it: removing it is more code than leaving it.

`/api/overview` (step 2 adds, step 5 removes the old):

```
"days":   ["2026-12-13", ..., "2026-12-19"]            # local days, the last is today
"tokens": [{"cli": "claude", "model": "claude-fable-5-2", "team": "web", "member": "ann",
            "new": [0, 0, 1200, 0, 0, 5300, 800], "cached": [0, 0, 90000, 0, 0, 410000, 52000]}]
team:     "cap_day": 20000000 | null, "day_tokens": 3100000, "over": null | "<reason>"
"today":  {"turns", "from_you", "failed"}
```

Only groups with a turn in the 7 days are listed; archived teams' turns count.

Texts the page matches (server and page change together): `over` is `"N of M tokens today"` or starts with
`"usage unknown"`; `drain`'s event starts with `"daily limit reached"`.

## 3. Old settings and data

- `team.json` with `cap_usd` or `cap_tokens`: ignored. The keys leave the file at the team's next settings save.
  A team now held by an old cap starts its waiting turns when step 2 is merged.
- A saved template with those keys: `load_template` drops them (today an unknown setting is an error, so without
  this an old template would stop making teams). The shipped ones get `cap_day: null`; `bugfix-sprint` loses its $20.
- `usage.jsonl`: read as it is. Old rows keep `cost_usd` and `model_guess`; nothing reads them.
- The roster's `price_model`: no longer written or read; left in old rosters.
- Old "spend cap reached" notes in logs: plain event lines, no buttons.

## 4. What goes

`CODEX_PRICES`, the pricing and `estimate` in `usage_rows`, `read_usage`, `usage`, `/api/usage`, `price_model`,
`model_guess`, `cap_usd`, `cap_tokens` (settings, CLI flags, templates, overview), `week_usd`, `week_estimate`,
`total`, `by_member`, `week`, `today.cost_usd`; in the page `usd()`, `ESTIMATE`, `spendText`, `capText`,
`capTokens`, `usdHelps`, the +$20 and +$50 buttons, the amber for "over $50 with no cap"; the dollar tests in
`tests/test_spend.py`.

## 5. Steps, one branch each

| # | Branch | Size | What | Check |
|---|---|---|---|---|
| 1 | `back-usage-rows` | S | `on_usage` writes the real model for every CLI; `claude_events` yields `tokens_cached`; `fake_claude.py` reports cache reads | A test: a Claude member with no model set gets the model in its row; the row has `tokens_cached` |
| 2 | `back-token-days` | M | `row_tokens`; a per-day reader over `usage_rows`; `over_cap` with `cap_day` only; `cap_day` in settings and the CLI; the midnight `resume()`; `overview` adds `days`, `tokens`, `cap_day`, `day_tokens`, reads each ledger once; `coteam usage` in tokens | Tests: day borders with a set `TZ`; the three CLIs' counts; the limit holds, and lets go on a new day and on a raise; unreadable ledger holds |
| 3 | `front-tokens-card` | M | Dashboard "Tokens" card (bars, model, team, member), "Today" without dollars, chat header and About | Chrome and WKWebView, light and dark; `test_page` |
| 4 | `front-daily-limit` | M | Settings field (team and assistant), team facts, meters, Teams page, Needs you, Live, Pip, the chat note with only Settings; removes the page's dollar code | Same |
| 5 | `back-usd-out` | M | Section 4 on the server; `load_template` drops the old keys; templates; `docs/dev/spend.md`, `clis.md`, `page.md`, README, telegram README; the AGENTS.md map row | Tests: an old template and an old `team.json` still work; full run on Python 3.9 |

Order: 1 to 5 as numbered. The server's deletion is last because the page reads the old fields until step 4. Between 2 and 4 the page still shows dollars and the two old cap fields, which hold nothing any more, and
the chat's limit note has no button; merge 2 to 4 close together.

## 6. Questions for the human

1. What is the number: new tokens with cache reads shown beside (suggested), or one sum with cache reads in it? The
   sum is about 40 times bigger for Codex and is mostly re-read context.
2. Days: calendar days in this Mac's time, the limit starts again at midnight (suggested), or rolling 24 hours and
   7 x 24 hours?
3. Does the daily limit count the free agy turns too? Suggested: yes, it is a guard against a runaway team, not a bill.
4. Where the split lives: the dashboard card with rows that open (suggested), or a page of its own?
5. Lifetime totals: gone from the page, one "all time" line in `coteam usage` (suggested), or nowhere at all?
6. A reached limit: only a "Settings" link and the automatic release at midnight (suggested), or also a one-click raise?

## Decided by the human (19 Dec 2026)

All six questions as suggested:
1. The number is new tokens (input without cache reads, plus output); cache reads are shown beside it, in brackets.
2. Calendar days in this Mac's local time; the limit starts again at midnight.
3. The daily limit counts the free agy turns too.
4. The split lives in a dashboard card with rows that open (step 3).
5. Lifetime totals only as one "all time" line in `coteam usage`.
6. A reached limit offers only a Settings link and the restart at midnight; no one-click raise.

## 7. Not checked

- No real CLI was run. Whether Claude's `usage` in a result counts its subagents' tokens is not known.
- Whether agy's `thinking_tokens` are inside its `output_tokens` (in the two samples `total_tokens` = input + output).
- New tokens for Claude can't be measured from today's rows (the cache part isn't recorded), so there is no figure
  yet for a sensible daily limit; a few days after step 1 there is.
