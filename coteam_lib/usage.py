"""Tokens: each team's ledger (usage.jsonl) by day, model and member, and the daily limit."""
# Before you change this, read docs/dev/spend.md.
import json
from datetime import datetime, timedelta, timezone

from . import core
from .core import *
from .settings import *
from .roster import *
from .clis import *


def usage_rows(strict=False):
    """usage.jsonl rows with the tokens made per turn. Claude's are per turn already; Codex's and agy's are the session's running
    totals (a rehired name starts a new session), so a turn counts the rise over that session's previous figure and a lower one
    counts whole. Rows without a session id (older ones) are tracked per member. A row whose cached figure may hold earlier rows'
    cache reads too (a Codex session that began before the field) gets `cache_unknown`."""
    # shortcut: rereads usage.jsonl on every poll; keep running totals if it gets big
    last, prior, rows = {}, {}, []
    text = read("usage.jsonl", strip=False, strict=strict)
    lines = text.splitlines()
    for n, line in enumerate(lines):
        try:
            u = json.loads(line)
            if not isinstance(u, dict) or not isinstance(u.get("member"), str) or not all(  # a figure present is a number from 0 up
                    u.get(k) is None or isinstance(u[k], (int, float)) and not isinstance(u[k], bool) and u[k] >= 0
                    for k in ("tokens_in", "tokens_cached", "tokens_out")) or "turns" in u and not (
                    isinstance(u["turns"], (int, float)) and not isinstance(u["turns"], bool) and u["turns"] >= 0):
                raise ValueError(line)
        except (ValueError, RecursionError):
            if strict and not (n == len(lines) - 1 and not text.endswith("\n")):  # only a last line still being written is no damage
                raise Err("usage.jsonl has a damaged row") from None  # it could be a turn that would put the team over its limit
            continue
        sid, old = u.get("session"), prior.get(u["member"], 0) is None
        prior[u["member"]] = sid
        base = lambda k: (u["member"], sid, k) in last or bool(sid and old and (u["member"], None, k) in last)  # noqa: E731
        # the first cached figure after rows without one may hold those rows' cached tokens too
        unknown = u.get("cli") == "codex" and u.get("tokens_cached") is not None and not base("tokens_cached") and base("tokens_in")
        for k in ("tokens_in", "tokens_cached", "tokens_out") if u.get("cli") in ("codex", "agy") else ():  # running totals
            c, key = u.get(k), (u["member"], sid, k)
            prev = last.get(key, 0)
            if key not in last and sid and old:
                prev = last.get((u["member"], None, k), 0)  # first row with a session id continues the member's older, session-less figure
            if c is not None:
                # a backfill holds earlier turns' amount: count it whole, and it joins the running total
                u[k] = c if u.get("backfill") else (c - prev if c >= prev else c)
                last[key] = prev + c if u.get("backfill") else c
        if unknown:
            u["cache_unknown"] = True  # its cached figure may hold earlier rows' cache reads too: the tokens count whole as new (row_tokens)
        rows.append(u)
    return rows


def row_tokens(u):
    """(new, cached) tokens of a row, the one counting rule for every CLI (after usage_rows' differences). new: the input the
    model hadn't cached (cache writes are new input) plus all it wrote; cached: what it read again from its cache. Claude and
    Codex count cache reads inside tokens_in, agy beside it. A row without tokens_cached (older Claude rows), or whose cached figure
    usage_rows found unreliable (`cache_unknown`), counts whole as new."""
    i, c, o = u.get("tokens_in") or 0, 0 if u.get("cache_unknown") else u.get("tokens_cached") or 0, u.get("tokens_out") or 0
    return (i + o, c) if u.get("cli") == "agy" else (i - min(c, i) + o, c)


def model_key(model, known):
    """One key per model: an alias Claude was set to ("opus", "sonnet[1m]") is its full id, as newer rows hold it. known: claude_aliases()."""
    word, bracket, ctx = model.partition("[") if isinstance(model, str) else (model, "", "")
    return known[word][0] + bracket + ctx if word in known else model


def local_day(ts):
    """The local calendar day a row's turn ended (this machine's time), None without a readable ts."""
    try:
        t = datetime.fromisoformat(ts)
    except (TypeError, ValueError):
        return None
    return (t if t.tzinfo else t.replace(tzinfo=timezone.utc)).astimezone().date()


def token_days(days, rows):
    """The ledger's rows as one flat list of {cli, model, member, new: [per day], cached: [per day]}, for `days` (dates); a model's alias and its id are one group.
    Only groups with a turn in those days; a backfill or a row with no ts is in no period."""
    from .appconfig import claude_aliases  # the table sits in a layer above
    out, known = {}, claude_aliases()
    for u in rows:
        d = None if u.get("backfill") else local_day(u.get("ts"))
        if d in days:
            g = out.setdefault((u.get("cli"), model_key(u.get("model"), known), u.get("member")), {"new": [0] * len(days), "cached": [0] * len(days)})
            new, cached = row_tokens(u)
            g["new"][days.index(d)] += new
            g["cached"][days.index(d)] += cached
    return [{"cli": c, "model": m, "member": n, **g} for (c, m, n), g in out.items()]


def day_tokens(rows, today=None):
    """New tokens of the rows whose turn ended today (local)."""
    today = today or datetime.now().astimezone().date()
    return sum(row_tokens(u)[0] for u in rows if not u.get("backfill") and local_day(u.get("ts")) == today)


def over_cap(rows=None):
    """Why the team may not start new turns, or None: today's new tokens against the team's `cap_day`. rows: already read
    (the overview's); else the ledger is read strict, and an unreadable one holds turns (fail closed)."""
    cap = team_info(core.HOME).get("cap_day")
    if cap is None:
        return None
    try:
        if isinstance(rows, Err):  # the caller's read of the ledger failed
            raise rows
        used = day_tokens(usage_rows(True) if rows is None else rows)
    except Err as e:  # a ledger a member broke mustn't lift the limit
        return f"usage unknown ({e})"
    return f"{used:,} of {cap:,} tokens today" if used >= cap else None


def print_usage():
    rows = usage_rows()
    days = [datetime.now().astimezone().date() - timedelta(days=i) for i in range(6, -1, -1)]
    fmt = lambda new, cached: f"{new:>12,} (+{cached:,} cached)"  # noqa: E731
    print(f"{'model':26} {'member':14} {'today':>34} {'7 days':>34}")
    total = [0, 0, 0, 0]
    for g in sorted(token_days(days, rows), key=lambda g: (g["model"] or "", g["member"] or "")):
        t = (g["new"][-1], g["cached"][-1], sum(g["new"]), sum(g["cached"]))
        total = [a + b for a, b in zip(total, t)]
        print(f"{(g['model'] or 'model not recorded')[:26]:26} {g['member'] or '':14} {fmt(*t[:2]):>34} {fmt(*t[2:]):>34}")
    print(f"{'TOTAL':41} {fmt(*total[:2]):>34} {fmt(*total[2:]):>34}")
    every = [row_tokens(u) for u in rows]  # lifetime, backfills and rows without a time too
    print(f"all time: {sum(n for n, _ in every):,} new tokens (+{sum(c for _, c in every):,} cached), {sum(u.get('turns', 1) for u in rows)} turns")
    cap = team_info(core.HOME).get("cap_day")
    if cap is not None:
        print(f"daily limit: {cap:,} new tokens" + (f" (reached: {over_cap()})" if over_cap() else ""))
