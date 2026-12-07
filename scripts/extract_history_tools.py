"""Extract the agent's tool calls and results in the pool users' SWE-chat sessions into cache/history_tools.parquet
(for LiveAsset, whose learner reads tool events alongside the dialogue).

  uv run python scripts/extract_history_tools.py

One row per tool call: the `tool_use` row (name, input JSON) joined to its `tool_result` row by tool_call_id. Input is
cut to 1,000 characters and the result to 2,000, as LiveAsset's own hook records observations. Time = the call's
timestamp, or for untimed rows the next timed row of the session (same upper-bound rule as history_turns); rows with
no safe time are dropped by the loader. Participant data: cache/ is gitignored.
"""

from __future__ import annotations

import json

import pandas as pd
import pyarrow.dataset as ds

from tre import config

IN_CHARS, OUT_CHARS = 1000, 2000


def main() -> None:
    users = sorted({json.loads(x)["user_id"] for x in open(config.pool_dir() / "prefs" / "points.jsonl")})
    d = ds.dataset(config.swechat_dir() / "conversations.parquet")
    df = d.to_table(columns=["user_id", "session_id", "turn_number", "content_block_index", "role", "timestamp",
                             "tool_name", "tool_call_id", "tool_input_json", "content"],
                    filter=ds.field("user_id").isin(users)).to_pandas()
    df = df.sort_values(["session_id", "turn_number", "content_block_index"], na_position="last").reset_index(drop=True)
    df["ts_bound"] = df.groupby("session_id").timestamp.transform(lambda s: s[::-1].cummin()[::-1].bfill())
    use = df[df.role == "tool_use"]
    res = df[df.role == "tool_result"].drop_duplicates("tool_call_id").set_index("tool_call_id")
    out = use[["user_id", "session_id", "turn_number", "content_block_index", "timestamp", "ts_bound", "tool_name",
               "tool_call_id"]].copy()
    out["input"] = use.tool_input_json.fillna("").str.slice(0, IN_CHARS)
    out["result"] = use.tool_call_id.map(res.content).fillna("").str.slice(0, OUT_CHARS)
    # a result must not be later than the history cutoff either: bound the row by its result's time
    rt = use.tool_call_id.map(res.ts_bound)
    out["ts_bound"] = out.ts_bound.where(rt.isna() | (out.ts_bound >= rt), rt)
    from tre.replay.opencode_history import rows as oc_rows  # OpenCode: untimed in the table, timed in transcripts

    _, oc = oc_rows(users, IN_CHARS, OUT_CHARS)
    agents = d.to_table(columns=["session_id", "agent"], filter=ds.field("user_id").isin(users)).to_pandas()
    oc_sessions = set(agents[agents.agent == "OpenCode"].session_id)
    out = out[~out.session_id.isin(oc_sessions)]
    if len(oc):
        out = pd.concat([out, oc[out.columns]], ignore_index=True)
    p = config.CACHE / "history_tools.parquet"
    out.reset_index(drop=True).to_parquet(p, index=False)
    print(f"{len(out)} tool calls, {int(out.ts_bound.isna().sum())} without a safe time; "
          f"{out.user_id.nunique()} users, {out.session_id.nunique()} sessions -> {p}")


if __name__ == "__main__":
    main()
