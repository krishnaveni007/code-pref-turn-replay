"""Spending limit for one replayed turn (GPT / Gemini: tre.proxy logs each request's cost as it finishes).

At the limit Claude Code gets an interrupt (SIGINT), so the trial ends like any finished one: its log, code changes and
usage are kept, there is no trial error, and `replay resume` does not run it again. `agent/capped.json` marks it.
Requests already in flight still finish, so a turn can end somewhat above the limit.
TRE_MAX_TURN_USD changes the limit (default 15; 0 = no limit).
"""

from __future__ import annotations

import asyncio
import json
import os
from pathlib import Path

DEFAULT_USD = 15.0
POLL_S = 3
GRACE_S = 20  # after the interrupt, before a kill


def limit_usd() -> float:
    return float(os.environ.get("TRE_MAX_TURN_USD") or DEFAULT_USD)


def spent(log: Path) -> float:
    total = 0.0
    for line in log.read_text().splitlines() if log.exists() else []:
        try:
            total += json.loads(line).get("cost_usd") or 0
        except json.JSONDecodeError:  # a row being written
            pass
    return total


def signal_command(sig: str) -> str:
    """Signal the main `claude` process only (not the shell around it, whose arguments also contain "claude")."""
    return ("for p in /proc/[0-9]*; do tr '\\0' ' ' < $p/cmdline 2>/dev/null | grep -q '^claude --verbose' && "
            f"kill -{sig} ${{p#/proc/}}; done; true")


async def watch(log: Path, limit: float, send, marker: Path, poll: float = POLL_S, grace: float = GRACE_S) -> None:
    """Until cancelled: once the log reaches `limit`, write `marker` and interrupt. `send(command)` runs as root."""
    while (usd := spent(log)) < limit:
        await asyncio.sleep(poll)
    marker.write_text(json.dumps({"capped": True, "limit_usd": limit, "spent_usd_at_cap": round(usd, 4)}))
    await send(signal_command("INT"))
    await asyncio.sleep(grace)
    await send(signal_command("KILL"))
