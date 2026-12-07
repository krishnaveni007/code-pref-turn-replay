"""OpenCode history from SWE-chat's raw OpenCode transcripts (`transcripts1/ses_*.jsonl`).

SWE-chat's conversations table has no timestamps for OpenCode turns, so history_before() dropped every OpenCode turn
(0 history turns for OpenCode points). The raw transcripts carry each message's creation time; converting them with
tre.replay.native.opencode gives timed turns (user prompts, assistant text) and tool calls in the same shape as
cache/history_turns.parquet / cache/history_tools.parquet. turn_number = the entry's index in the converted session.
"""

from __future__ import annotations

import json
from pathlib import Path

import pandas as pd
import pyarrow.dataset as ds

from tre import config
from tre.replay.native import opencode


def sessions(users: list[str]) -> pd.DataFrame:
    d = ds.dataset(config.swechat_dir() / "sessions.parquet")
    return d.to_table(columns=["session_id", "user_id", "repo_id", "transcript_path"],
                      filter=(ds.field("agent") == "OpenCode") & ds.field("user_id").isin(users)).to_pandas()


def _text(c) -> str:
    return c if isinstance(c, str) else "\n".join(b.get("text", "") for b in c or [] if b.get("type") == "text")


def rows(users: list[str], in_chars: int = 1000, out_chars: int = 2000) -> tuple[pd.DataFrame, pd.DataFrame]:
    turns, tools = [], []
    for s in sessions(users).itertuples():
        f = config.swechat_dir() / s.transcript_path
        if not Path(f).exists():
            continue
        try:
            es, _, _ = opencode(Path(f), s.session_id)
        except (json.JSONDecodeError, KeyError):
            continue
        pending = {}
        for i, e in enumerate(es):
            ts = pd.Timestamp(e["timestamp"]) if e["timestamp"] else pd.NaT
            base = {"user_id": s.user_id, "session_id": s.session_id, "turn_number": i, "timestamp": ts,
                    "ts_bound": ts, "agent": "OpenCode", "repo_id": s.repo_id}
            c = e["message"]["content"]
            if e["type"] == "user" and isinstance(c, str) and c.strip():
                turns.append({**base, "role": "user", "text": c, "time_imputed": False})
            elif e["type"] == "assistant":
                t = _text(c)
                if t.strip():
                    turns.append({**base, "role": "assistant", "text": t, "time_imputed": False})
                for b in c if isinstance(c, list) else []:
                    if b.get("type") == "tool_use":
                        pending[b["id"]] = {**base, "content_block_index": 0, "tool_name": b["name"],
                                            "tool_call_id": b["id"],
                                            "input": json.dumps(b.get("input"), ensure_ascii=False)[:in_chars]}
            elif e["type"] == "user" and isinstance(c, list):
                for b in c:
                    if b.get("type") == "tool_result" and b.get("tool_use_id") in pending:
                        r = pending.pop(b["tool_use_id"])
                        tools.append({**r, "result": str(b.get("content") or "")[:out_chars]})
    return pd.DataFrame(turns), pd.DataFrame(tools)
