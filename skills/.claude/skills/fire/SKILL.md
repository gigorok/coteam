---
name: fire
description: Fire a team member with `coteam fire`. Use when asked to fire, remove or dismiss a member, e.g. /fire reviewer.
argument-hint: <name>
---

Fire a member of this team. Argument: the member's name.

1. Never fire yourself or the lead this way.
2. Run `coteam ls` and read the member's `status/<name>.md`. Don't fire someone who is mid-task unless told to.
3. If the member has a worktree, check its branch for commits not merged into the base branch
   (`git -C <worktree> log <base>..HEAD --oneline`). If there are any, say so before firing: the branch is kept,
   but the work stays stranded until someone merges it.
4. If the human hired this member, ask the human before firing.
5. Run `coteam fire "<name>"`. A permanent member (tagged in `coteam ls`) is refused; add `--force` only when the human asked to fire that permanent member. It never deletes work: branch, logs and files stay.
6. If you are the lead, add a line to log.md (date, who, what).
