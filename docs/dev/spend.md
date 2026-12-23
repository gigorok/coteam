# Spend and plan limits

The usage ledger (`usage.py`) and the CLIs' plan figures. There is no limit coteam enforces: no team cap, no per-CLI hold.

- Spend: each turn appends to the team's `usage.jsonl`.
- A row's `model` is the one the turn really ran on (Claude: the `modelUsage` entry with most output; Codex: its rollout), else the
  member's, the last turn's, the CLI's default. Claude rows also carry `tokens_cached` (cache reads, already inside `tokens_in`).
- **Tokens** (design/SPEND.md): `row_tokens(u)` is the one counting rule, (new, cached): new = input the
  model hadn't cached + output, cached = cache reads (inside `tokens_in` for Claude and Codex, beside it for agy; an older Claude
  row without `tokens_cached` counts whole as new). `token_days` (one group per cli, member and model; `model_key` makes an alias like `opus` and its id `claude-opus-5-5` one) groups a ledger by local calendar day (`local_day`: the Mac's
  time; no `ts` or a backfill: no day) into the flat list `/api/overview` sends as `days` and `tokens`
  (cli, model, team, member, 7 daily `new` and `cached`). `coteam usage` prints tokens by model and member (today,
  7 days) and one "all time" line.
- No dollars: `usage_rows` makes the tokens per turn (running-total differences for Codex and agy); a row's `cost_usd` and an old
  row's `model_guess`, and an old `team.json`'s `cap_usd`/`cap_tokens`/`cap_day` or a template's, are read by nothing (`load_template` drops the
  keys; a team's next settings save removes them). The team's daily limit (`cap_day`) is gone; `day_tokens` stays for the Tokens card.
- Plan limits: turns save the CLIs' rate-limit figures (Claude's `rate_limit_event`, Codex's `rate_limits` in the
  rollout) to `limits.json` in the root, account-wide; `/api/overview` serves them and the page shows them in a bottom
  status bar: one item per CLI with its tightest window (`tightest`, `limItem`; a model's own window counts too), amber
  under 40% left, red under 20%. An item reads "N%", window, "↻time"; a red one says "resets in" in words; its accessible name
  has the full words; the meter is its `::after`, as wide as the item (`--left`). "Plan left" is said once, in front, at every width.
  Under 1400px the plugins' items take a row of their own above the limits (app.css, by width alone; no item, no row). A click opens a panel of that CLI's windows (`planRows`); the dashboard's
  "Plan left" card has every CLI's.
  A window is `{label, used, resets}` (+ `at` once saved); one of a model's own (Claude's `seven_day_overage_included`, "Fable week") also has
  `model` (`fable`), so the page needn't parse the label; the overview adds it on every read (`CLAUDE_LIMIT_MODELS`).
- Turns of any team write it at once, so each write stages in a tmp file of its own, and a failed save never fails the
  turn.
