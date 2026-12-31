"""Paths. Machine-specific locations come from the environment (or `.env` at the repo root)."""

from __future__ import annotations

import json
import os
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
REPORTS = REPO / "reports"
CACHE = REPO / "cache"  # gitignored: participant text


def _dotenv(f: Path = REPO / ".env") -> dict[str, str]:
    out: dict[str, str] = {}
    if f.exists():
        for line in f.read_text().splitlines():
            line = line.split("#", 1)[0].strip()
            if "=" in line:
                k, v = line.split("=", 1)
                out[k.strip()] = v.strip().strip('"').strip("'")
    return out


def _path(var: str, default: Path) -> Path:
    return Path(os.environ.get(var) or _dotenv().get(var) or default).expanduser()


def pool_dir() -> Path:
    """Reconstruction pool: eval_points.jsonl, transcripts/, tools/, prefs/."""
    return _path("TRE_POOL", Path.home() / "Downloads" / "pref_eval_v5")


EXTRA_POOL = CACHE / "extra_pool"  # points added to the pool (scripts/add_next_step_points.py); same layout


def pool_for(point_id: str) -> Path:
    """The pool that holds this point's harness record and state: the extra pool if it lists the point."""
    f = EXTRA_POOL / "eval_points.jsonl"
    if f.exists():
        with open(f, encoding="utf-8") as fh:
            if any(json.loads(line)["id"] == point_id for line in fh if line.strip()):
                return EXTRA_POOL
    return pool_dir()


def swechat_dir() -> Path:
    """Local SWE-chat v2 snapshot (parquet tables)."""
    return _path("TRE_SWECHAT", Path.home() / "Desktop/code-preference-user-simulator/swe-chat/swechat_hf_202b071f")


def memory_stores_dir() -> Path:
    """Claude Code memory stores from SWE-chat (observations.jsonl; HF EunsuKim/swe-chat-memory-stores)."""
    return _path("TRE_MEMORY_STORES", REPO.parent / "code-preference-user-simulator" / "swechat_memory_stores")


def dotenv(key: str) -> str | None:
    return os.environ.get(key) or _dotenv().get(key)


def secret(key: str) -> str | None:
    """env, else repo .env, else the file TRE_TOKEN_ENV_FILE names (same order as scripts/run_harbor.sh)."""
    if v := dotenv(key):
        return v
    f = dotenv("TRE_TOKEN_ENV_FILE")
    return _dotenv(Path(f).expanduser()).get(key) if f else None


def provider_secret(key: str) -> str | None:
    """Like secret(), but the repo's .env wins over the environment: shells often hold an old provider key."""
    return _dotenv().get(key) or secret(key)


HISTORY_TURNS = CACHE / "history_turns.parquet"  # built by scripts/extract_history_turns.py
SANITIZED = CACHE / "sanitized"  # built by phase0/sanitize_unprompted.py
