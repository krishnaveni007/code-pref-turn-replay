"""cc_native: the user's real Claude Code auto-memory store (BASELINE_IMPL_NOTES §1; Gate 0 scope: melagiri only).

Source: swechat_memory_stores/observations.jsonl (EunsuKim/swe-chat-memory-stores, real Read/Write observations).
For a point in repo R with cutoff t (the replay turn's time): the latest observation of each note with ts < t, from
sessions of the same user in R. Reads and writes at or after t are excluded. Notes named in MEMORY.md but never
observed stay index lines only. Text read via the Read tool carries `N→` line prefixes: stripped.
"""

from __future__ import annotations

import hashlib
import re
from functools import cache
from pathlib import Path

import pandas as pd

from tre import config
from tre.data.models import History, ReplayPoint

STORE = config.memory_stores_dir()
PREFIX = re.compile(r"^\s*\d+→", re.M)


@cache
def observations() -> pd.DataFrame:
    obs = pd.read_json(STORE / "observations.jsonl", lines=True)
    obs["ts"] = pd.to_datetime(obs.ts, utc=True)
    smap = pd.read_csv(STORE / "session_map.csv").drop(columns=["user_id"])
    sess = pd.read_parquet(config.swechat_dir() / "sessions.parquet", columns=["session_id", "user_id"])
    smap = smap.merge(sess, on="session_id", how="left")
    return obs.merge(smap[["repo", "session", "user_id"]], on=["repo", "session"], how="left")


def strip_read_prefixes(text: str) -> str:
    lines = text.splitlines()
    if lines and sum(bool(PREFIX.match(x)) for x in lines) >= max(1, len(lines) // 2):
        return PREFIX.sub("", text)
    return text


class CCNative:
    method = "cc_native"
    version = "1"

    def notes_at(self, point: ReplayPoint) -> pd.DataFrame:
        o = observations()
        o = o[(o.repo == point.repo_id) & (o.user_id == point.user_id) & (o.ts < pd.Timestamp(point.turn_time))]
        return o.sort_values("ts").groupby("note").tail(1).sort_values("note")

    def key(self, point: ReplayPoint, history: History) -> str:
        n = self.notes_at(point)
        return hashlib.sha256("".join(f"{r.note}|{r.sha}|{r.ts.isoformat()}\n" for r in n.itertuples())
                              .encode()).hexdigest()

    def build(self, point: ReplayPoint, history: History, out: Path) -> dict:
        n = self.notes_at(point)
        mem = out / "memory"
        mem.mkdir()
        for r in n.itertuples():
            (mem / r.note).write_text(strip_read_prefixes(r.text or ""))
        last = n.ts.max().isoformat() if len(n) else None
        return {"n_notes": len(n), "notes": list(n.note), "last_observation": last, "covered": bool(len(n))}
