"""Extract the conversational turns of the pool users' SWE-chat sessions into cache/history_turns.parquet.

  uv run python scripts/extract_history_turns.py

Keeps user prompts (role=user, turn_type=user_prompt) and assistant responses (role=assistant,
turn_type=assistant_response) from conversations.parquet, for every user in the pool. ~10% of these rows have no
timestamp (mostly OpenCode/Cursor sessions, some Claude Code). Such a turn gets `ts_bound` = the timestamp of the next
timestamped turn of the same session (by turn_number), a safe upper bound on when it happened; if there is none,
`ts_bound` stays null and the loader drops the turn (`created_at` is not a safe bound: in 39% of sessions turns come
after it, by up to 103 h). Output is participant text: cache/ is gitignored.
"""

from __future__ import annotations

import json

import pandas as pd
import pyarrow.dataset as ds

from tre import config


def main() -> None:
    users = sorted({json.loads(x)["user_id"] for x in open(config.pool_dir() / "prefs" / "points.jsonl")})
    d = ds.dataset(config.swechat_dir() / "conversations.parquet")
    flt = ds.field("user_id").isin(users) & (
        ((ds.field("role") == "user") & (ds.field("turn_type") == "user_prompt"))
        | ((ds.field("role") == "assistant") & (ds.field("turn_type") == "assistant_response"))
    )
    df = (
        d.to_table(
            columns=["user_id", "session_id", "turn_number", "role", "timestamp", "content", "agent", "repo_id"],
            filter=flt,
        )
        .to_pandas()
        .rename(columns={"content": "text"})
    )
    df = df.sort_values(["session_id", "turn_number", "timestamp"], na_position="last").reset_index(drop=True)
    # next timestamped turn at or after this row, within the session: reverse cumulative min of the timestamps
    df["ts_bound"] = df.groupby("session_id").timestamp.transform(lambda s: s[::-1].cummin()[::-1].bfill())
    df["time_imputed"] = df.timestamp.isna() & df.ts_bound.notna()
    # OpenCode turns are untimed in conversations.parquet: replace them with timed turns from the raw transcripts
    from tre.replay.opencode_history import rows as oc_rows

    oc, _ = oc_rows(users)
    df = df[df.agent != "OpenCode"]
    if len(oc):
        df = pd.concat([df, oc[df.columns]], ignore_index=True)
    config.CACHE.mkdir(exist_ok=True)
    df.to_parquet(config.HISTORY_TURNS, index=False)
    print(
        f"{len(df)} turns: {int(df.timestamp.notna().sum())} timed, {int(df.time_imputed.sum())} bounded by a later "
        f"turn, {int(df.ts_bound.isna().sum())} without a safe time (dropped by the loader); "
        f"{df.user_id.nunique()} users, {df.session_id.nunique()} sessions -> {config.HISTORY_TURNS}"
    )


if __name__ == "__main__":
    main()
