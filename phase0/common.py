"""Phase 0 throwaway helpers: paths, point loading, and anchoring points in conversations.parquet.

Run with the pref-memory venv (pandas + pyarrow), e.g.
  ../code-preference-user-simulator/pref-memory/.venv/bin/python phase0/coverage_cc_native.py
"""

from __future__ import annotations

import json
import os
from pathlib import Path

import pandas as pd

REPO = Path(__file__).resolve().parents[1]
WS = Path(os.environ.get("TRE_WORKSPACE", "/Users/krishnaveni/Desktop/code-preference-user-simulator"))
PKG = WS / "package_eval_v5"
LABELS = WS / "package_v5" / "labels_v5.csv"
SWECHAT = WS / "swe-chat" / "swechat_hf_202b071f"
MEMSTORE = WS / "swechat_memory_stores"
CONV_CACHE = REPO / "cache" / "eval_conv.parquet"  # conversations.parquet rows for the 215 eval sessions
REPORTS = REPO / "reports"

# the rename map lives in the codebook file only (Gate 1: renames applied in one place)
RENAMES = json.loads((Path.home() / "Downloads/pref_eval_v5/prefs/codebook_v5.json").read_text())["renames"]["map"]


def load_points() -> list[dict]:
    return [json.loads(line) for line in open(PKG / "eval_points.jsonl")]


def norm(x) -> str:
    return " ".join(str(x).split())


def _is_human(txt: str) -> bool:
    s = txt.lstrip()
    return not (
        (s.startswith("<command-name>") and "<command-args></command-args>" in s)
        or s.startswith("<local-command")
        or s.startswith("[Request interrupted")
        or s.startswith("<task-notification>")
        or s.startswith("Caveat: The messages below")
    )


def human_messages(conv: pd.DataFrame) -> list[dict]:
    """User-prompt rows of one session, grouped into messages (one per source entry), in order.

    Each item: {row_min, row_max, ts, text, human}. `human` is a heuristic (no commands / interrupt markers).
    """
    u = conv[(conv.role == "user") & (conv.turn_type == "user_prompt")]
    if u.empty:  # a few sessions carry prompts only as system_injected
        u = conv[conv.role == "user"]
    u = u.sort_values("turn_number")
    key = u.source_entry_uuid.fillna(u.turn_number.astype(str))
    out = []
    for _, g in u.groupby(key, sort=False):
        txt = "\n".join(str(c) for c in g.content)
        out.append(
            dict(row_min=int(g.turn_number.min()), row_max=int(g.turn_number.max()), ts=g.timestamp.min(), text=txt, human=_is_human(txt))
        )
    out.sort(key=lambda m: m["row_min"])
    return out


def anchor(point: dict, msgs: list[dict]) -> dict:
    """Locate the statement message by content and derive the replay message and the turn window.

    Returns dict with: status, stmt_idx, replay_idx, replay_ts, window_end_row (exclusive upper bound of rows in the
    replayed turn), turn_start_row (first row of the replayed turn's agent activity).
    """
    c = norm(point["content"])
    if c.startswith("/"):  # slash command: the parquet holds <command-name>/x</command-name> ... <command-args>ARGS
        c = norm(c.split(" ", 1)[1]) if " " in c else c
    probe = c[:80]
    hits = [i for i, m in enumerate(msgs) if probe and probe in norm(m["text"])]
    if not hits:  # try a shorter probe
        probe = c[:40]
        hits = [i for i, m in enumerate(msgs) if probe and probe in norm(m["text"])]
    if not hits:
        return dict(status="no_match")
    k = point["statement_turn"]
    # nearest hit at or after the package index (the package skips some rows, so the real index is >= k)
    after = [h for h in hits if h >= k]
    stmt = min(after, key=lambda h: h - k) if after else min(hits, key=lambda h: abs(h - k))
    status = "unique" if len(hits) == 1 else "multi"
    if point["trigger"] == "correction":
        prev = [i for i in range(stmt - 1, -1, -1) if msgs[i]["human"]]
        if not prev:
            return dict(status="no_replay_msg", stmt_idx=stmt)
        rep = prev[0]
        end_row = msgs[stmt]["row_min"]
    else:
        rep = stmt
        nxt = [i for i in range(stmt + 1, len(msgs)) if msgs[i]["human"]]
        end_row = msgs[nxt[0]]["row_min"] if nxt else 10**12
    return dict(
        status=status,
        stmt_idx=stmt,
        replay_idx=rep,
        replay_ts=msgs[rep]["ts"],
        stmt_ts=msgs[stmt]["ts"],
        turn_start_row=msgs[rep]["row_max"] + 1,
        window_end_row=end_row,
        replay_text=msgs[rep]["text"],
        n_human_before=sum(1 for m in msgs[:rep] if m["human"]),
    )


def load_conv(columns=None) -> pd.DataFrame:
    return pd.read_parquet(CONV_CACHE, columns=columns)


def anchored_points(conv: pd.DataFrame | None = None) -> list[dict]:
    """All points with an `anchor` dict attached."""
    if conv is None:
        conv = load_conv(["session_id", "turn_number", "role", "turn_type", "content", "timestamp", "source_entry_uuid"])
    by = {s: human_messages(d) for s, d in conv.groupby("session_id")}
    pts = load_points()
    for p in pts:
        msgs = by.get(p["session_id"])
        p["anchor"] = anchor(p, msgs) if msgs else dict(status="no_session")
    return pts
