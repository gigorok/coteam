---
name: hire
description: Hire a new team member with `coteam hire`. Use when asked to hire, add or bring in a member, e.g. /hire reviewer to review the auth change.
argument-hint: <name> <role or task>
---

Hire a member of this team. Arguments: a name, then what the member is for.

1. If the arguments don't say what the member is for, ask. Don't invent a role.
2. Follow this team's own hiring rules (member caps, naming, who may hire) from your instructions.
3. Run `coteam hire "<name>" --role "<role>" [--repo PATH] [--model MODEL] [--effort LEVEL] [--icon EMOJI] [--permanent]`.
   - `--role`: the standing instructions, in a few plain sentences.
   - `--repo`: the team's repo if it has one, so the member gets its own worktree.
   - `--model`: `sonnet` unless the work is design-heavy or tricky; then leave it out for the default.
   - `--effort`: by task difficulty: low for small mechanical fixes (one-liners, labels, CSS tweaks, test fakes, review follow-ups); medium for normal features and bug fixes; high for tricky logic (accounting, concurrency, parsing) and design-heavy work (with the stronger model); xhigh/max only when the human asks. If a member keeps missing edge cases, raise it with `coteam effort <name> <level>` before switching model.
   - `--icon`: one emoji for the role; leave it out and the page guesses one from the role.
   - `--permanent`: only for standing members (like qa) that fire must refuse without `--force`.
4. If a task was given, send it with `coteam say "<name>" "<task>"`. Members don't see this conversation, so include
   every fact, path and decision they need.
5. If you are the lead, add a line to log.md (date, who, what).
6. Tell the human the name, model, effort and what you sent.
