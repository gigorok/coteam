"""Spend: each team's ledger (usage.jsonl), its dollars and tokens per member, and the caps."""
# Before you change this, read docs/dev/spend.md.
import json

from . import core
from .core import *
from .settings import *
from .roster import *
from .clis import *


def usage():
    info = team_info(core.HOME)
    return {**read_usage(), "cap_usd": info.get("cap_usd"), "cap_tokens": info.get("cap_tokens")}


def usage_rows(strict=False):
    """usage.jsonl rows with cost_usd made per turn. Claude's figure is the session's running total, so a turn
    costs the rise over that session's previous figure (a rehired name starts a new session); a lower figure counts whole.
    Codex's tokens are running totals too (Claude's are per turn), handled the same way.
    Rows without a session id (older ones) are tracked per member.
    A Codex row gets cost_usd from CODEX_PRICES (API list price, so dollar caps count Codex too); `estimate` marks a
    guess: an older row without cached tokens (all input priced in full) or one whose model is read from the roster."""
    # shortcut: rereads usage.jsonl on every poll; keep running totals if it gets big
    last, prior, rows = {}, {}, []
    try:
        ros = roster()
    except (ValueError, OSError, KeyError, TypeError, AttributeError):
        ros = {}
    lines = read("usage.jsonl", strict=strict).splitlines()
    for line in lines:
        try:
            u = json.loads(line)
        except ValueError:
            continue  # a line still being written
        sid, old = u.get("session"), prior.get(u["member"], 0) is None
        prior[u["member"]] = sid
        base = lambda k: (u["member"], sid, k) in last or bool(sid and old and (u["member"], None, k) in last)  # noqa: E731
        # the first cached figure after rows without one may hold those rows' cached tokens too
        unknown = u.get("cli") == "codex" and u.get("tokens_cached") is not None and not base("tokens_cached") and base("tokens_in")
        for k in ("cost_usd", "tokens_in", "tokens_cached", "tokens_out") if u.get("cli") in ("codex", "agy") else ("cost_usd",):  # running totals
            c, key = u.get(k), (u["member"], sid, k)
            prev = last.get(key, 0)
            if key not in last and sid and old:
                prev = last.get((u["member"], None, k), 0)  # first row with a session id continues the member's older, session-less figure
            if c is not None:
                # a backfill holds earlier turns' amount: count it whole, and it joins the running total
                u[k] = c if u.get("backfill") else (c - prev if c >= prev else c)
                last[key] = prev + c if u.get("backfill") else c
        if u.get("cli") == "codex" and u.get("cost_usd") is None:
            m = ros.get(u["member"]) or {}
            model = u.get("model") or m.get("price_model") or m.get("model") or m.get("last_model") or default_model("codex")
            if model in CODEX_PRICES:
                p_in, p_cached, p_out = CODEX_PRICES[model]
                n_in = u.get("tokens_in") or 0
                cached = min(u.get("tokens_cached") or 0, n_in)  # a session that began before this field can overshoot once
                u["cost_usd"] = ((n_in - cached) * p_in + cached * p_cached + (u.get("tokens_out") or 0) * p_out) / 1e6
                u["estimate"] = u.get("tokens_cached") is None or unknown or not u.get("model") or bool(u.get("model_guess"))
        rows.append(u)
    return rows


def read_usage(strict=False):
    """Spend per member and for the whole team, fired members included (strict: Err for an unreadable ledger)."""
    total, by = {"cost_usd": 0.0, "tokens_in": 0, "tokens_out": 0, "tokens_cache": 0, "turns": 0, "estimate": False}, {}
    for u in usage_rows(strict):
        for t in (total, by.setdefault(u["member"], dict.fromkeys(total, 0))):
            t["turns"] += u.get("turns", 1)  # a backfill line stands for several earlier turns
            t["estimate"] = bool(t["estimate"] or u.get("estimate"))
            for k in ("cost_usd", "tokens_in", "tokens_out"):
                t[k] += u.get(k) or 0
            if u.get("cli") == "agy":  # cache reads agy counts beside its input; Codex's are inside tokens_in already
                t["tokens_cache"] += u.get("tokens_cached") or 0
    return {"total": total, "members": by}


def over_cap():
    """Why the team may not start new turns, or None."""
    info = team_info(core.HOME)
    if info.get("cap_usd") is None and info.get("cap_tokens") is None:
        return None
    try:
        t = read_usage(strict=True)["total"]
    except Err as e:  # fail closed: a ledger a member broke mustn't lift the cap
        return f"spend unknown ({e})"
    if info.get("cap_usd") is not None and t["cost_usd"] >= info["cap_usd"]:
        return f"${t['cost_usd']:.2f} of ${info['cap_usd']:.2f}"
    used = t["tokens_in"] + t["tokens_out"] + t["tokens_cache"]
    if info.get("cap_tokens") is not None and used >= info["cap_tokens"]:
        return f"{used:,} of {info['cap_tokens']:,} tokens"
    return None


def print_usage():
    u = usage()
    for n, t in sorted(u["members"].items()) + [("TOTAL", u["total"])]:
        print(f"{n:16} {'~' if t['estimate'] else ' '}${t['cost_usd']:8.2f} {t['tokens_in']:>12,} in {t['tokens_out']:>10,} out {t['turns']:>5} turns")
    caps = [f"${u['cap_usd']:.2f}" if u["cap_usd"] is not None else "", f"{u['cap_tokens']:,} tokens" if u["cap_tokens"] is not None else ""]
    if any(caps):
        print(f"spend cap: {' or '.join(c for c in caps if c)}" + (f" (reached: {over_cap()})" if over_cap() else ""))
    print("$ is Claude's API list price for the turns (an estimate on a subscription); Codex's is priced from its tokens (~ includes older turns guessed).")
