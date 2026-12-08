"""Usage-limit gate: when the Claude account hits its session limit, every caller pauses until the reset instead of
failing (agent trials, aux/builder calls and the judge all share one account).

`hit(msg)` parses Claude Code's "You've hit your session limit · resets 2:50pm (UTC)" and records the reset time in
cache/usage_limit_until (shared by every `replay` process); `wait()` blocks until that time has passed. Unparseable
messages pause for FALLBACK_S; a pause never exceeds MAX_PAUSE_S at a time (the caller then retries and, if still
limited, pauses again), so a weekly limit just keeps waiting.
"""

from __future__ import annotations

import json
import re
import threading
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path
from zoneinfo import ZoneInfo

from tre import config

STATE = config.CACHE / "usage_limit_until"
MARGIN_S = 90
FALLBACK_S = 15 * 60
MAX_PAUSE_S = 6 * 3600
_lock = threading.Lock()
_RESET = re.compile(r"resets\s+(?:[A-Za-z]{3,9}\.? \d{1,2},?\s+)?(\d{1,2})(?::(\d{2}))?\s*(am|pm)(?:\s*\(([^)]+)\))?",
                    re.I)


def is_limit(msg: str) -> bool:
    m = (msg or "").lower()
    return "limit" in m and ("hit your" in m or "resets" in m or "reached" in m)


def reset_at(msg: str, now: float | None = None) -> float | None:
    """Epoch seconds of the next reset named in the message, or None."""
    m = _RESET.search(msg or "")
    if not m:
        return None
    h, mi, ap, tz = int(m.group(1)) % 12, int(m.group(2) or 0), m.group(3).lower(), (m.group(4) or "UTC").strip()
    h += 12 if ap == "pm" else 0
    try:
        zone = timezone.utc if tz.upper() == "UTC" else ZoneInfo(tz)
    except Exception:  # noqa: BLE001 - unknown zone name: assume UTC
        zone = timezone.utc
    base = datetime.fromtimestamp(now if now is not None else time.time(), zone)
    t = base.replace(hour=h, minute=mi, second=0, microsecond=0)
    if t <= base:
        t += timedelta(days=1)
    return t.timestamp()


def _until() -> float:
    try:
        return float(json.loads(STATE.read_text())["until"])
    except Exception:  # noqa: BLE001 - no pause recorded
        return 0.0


def hit(msg: str) -> float:
    """Record a pause until the reset named in msg (plus a margin); returns the pause end (epoch s)."""
    now = time.time()
    r = reset_at(msg, now)
    until = min((r + MARGIN_S) if r else now + FALLBACK_S, now + MAX_PAUSE_S)
    with _lock:
        if until > _until():
            STATE.parent.mkdir(parents=True, exist_ok=True)
            tmp = STATE.with_suffix(f".tmp{threading.get_ident()}")
            tmp.write_text(json.dumps({"until": until, "message": (msg or "")[:200]}))
            tmp.replace(STATE)
            print(json.dumps({"usage_limit": (msg or "")[:120], "paused_until_utc":
                              datetime.fromtimestamp(until, timezone.utc).isoformat(timespec="seconds")}), flush=True)
    return until


def wait() -> None:
    """Block while a recorded pause is in force (checks every 30 s; other processes may extend it)."""
    while (left := _until() - time.time()) > 0:
        time.sleep(min(left, 30))


def trial_limit_message(trial: Path) -> str | None:
    """The usage-limit message of a trial whose agent was refused by the limit, else None."""
    f = trial / "agent" / "claude-code.txt"
    if not f.exists():
        return None
    for line in reversed(f.read_text(errors="replace").splitlines()[-50:]):
        try:
            d = json.loads(line)
        except json.JSONDecodeError:
            continue
        if d.get("type") == "result":
            msg = str(d.get("result") or "")
            return msg if (d.get("api_error_status") == 429 or d.get("is_error")) and is_limit(msg) else None
    return None
