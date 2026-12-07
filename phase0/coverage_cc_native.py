"""Phase 0: cc_native coverage of the 329 points against EunsuKim/swe-chat-memory-stores (observations).

Rule (BASELINE_IMPL_NOTES §1): for a point in repo R with cutoff t, memory = latest observation of each note with
ts < t. Writes at or after t are excluded; reads at or after t are excluded by default (reported as a delta).
Cutoff t = timestamp of the replay message (for corrections this is the turn before the pushback, i.e. earlier than
the package's `time`, which is the statement time).

Two keyings are reported:
  repo       store repo == point repo_id (the spec's rule)
  repo_user  additionally the observing session belongs to the same user (session_map.csv); several users share repos
"""

from __future__ import annotations

import collections as C
import csv
import json
import sys

import pandas as pd

sys.path.insert(0, str(__import__("pathlib").Path(__file__).parent))
from common import MEMSTORE, REPORTS, SWECHAT, anchored_points  # noqa: E402

PILOT = "Naruto296Mike"


def main() -> None:
    obs = pd.read_json(MEMSTORE / "observations.jsonl", lines=True)
    obs["ts"] = pd.to_datetime(obs.ts, utc=True)
    smap = pd.read_csv(MEMSTORE / "session_map.csv")
    # session_map.user_id is mostly empty; take the user from sessions.parquet via session_id
    sess = pd.read_parquet(SWECHAT / "sessions.parquet", columns=["session_id", "user_id"])
    smap = smap.drop(columns=["user_id"]).merge(sess, on="session_id", how="left")
    print("store sessions with a user:", smap.user_id.notna().sum(), "/", len(smap))
    obs = obs.merge(smap[["repo", "session", "session_id", "user_id"]], on=["repo", "session"], how="left")
    store_repos = set(obs.repo)

    pts = anchored_points()
    rows = []
    for p in pts:
        a = p["anchor"]
        t_rep = pd.Timestamp(a["replay_ts"]) if "replay_ts" in a else pd.Timestamp(p["time"])
        t_pkg = pd.Timestamp(p["time"])
        o = obs[obs.repo == p["repo_id"]]
        ou = o[o.user_id == p["user_id"]]
        # same-session observations before t are legit too (memory written earlier in the same session)
        def cov(df, t):
            pre = df[df.ts < t]
            notes = sorted(set(pre.note))
            later_reads = df[(df.ts >= t) & (df.via == "read")]
            gain = sorted(set(later_reads.note) - set(notes))
            return notes, gain, (pre.ts.max() if len(pre) else None)

        n_repo, g_repo, last_repo = cov(o, t_rep)
        n_user, g_user, _ = cov(ou, t_rep)
        n_pkg, _, _ = cov(o, t_pkg)
        rows.append(
            dict(
                point_id=p["point_id"],
                user_id=p["user_id"],
                agent=p["agent"],
                trigger=p["trigger"],
                repo_id=p["repo_id"],
                anchor=a["status"],
                cutoff_ts=str(t_rep),
                store_has_repo=p["repo_id"] in store_repos,
                store_users_in_repo=";".join(sorted(set(o.user_id.dropna()))),
                n_notes_repo=len(n_repo),
                has_memory_repo=len(n_repo) > 0,
                has_memory_index_repo="MEMORY.md" in n_repo,
                n_notes_repo_user=len(n_user),
                has_memory_repo_user=len(n_user) > 0,
                gain_notes_if_later_reads=len(g_repo),
                would_gain_memory_if_later_reads=(len(n_repo) == 0 and len(g_repo) > 0),
                n_notes_at_pkg_time=len(n_pkg),
                last_obs_before_t=str(last_repo) if last_repo is not None else "",
                notes_repo=";".join(n_repo),
            )
        )
    df = pd.DataFrame(rows)
    REPORTS.mkdir(exist_ok=True)
    df.to_csv(REPORTS / "cc_native_coverage.csv", index=False)

    def tab(by):
        g = df.groupby(by).agg(points=("point_id", "size"), store_repo=("store_has_repo", "sum"),
                               mem_repo=("has_memory_repo", "sum"), mem_repo_user=("has_memory_repo_user", "sum"),
                               gain_later_reads=("would_gain_memory_if_later_reads", "sum"))
        return g
    print("ALL:", len(df), "store repo:", df.store_has_repo.sum(), "memory (repo):", df.has_memory_repo.sum(),
          "memory (repo+user):", df.has_memory_repo_user.sum(), "MEMORY.md present:", df.has_memory_index_repo.sum(),
          "gain if later reads:", df.would_gain_memory_if_later_reads.sum(),
          "memory at pkg time (statement ts):", (df.n_notes_at_pkg_time > 0).sum())
    print(tab("agent")); print(tab("trigger"))
    print(tab("user_id").query("points>0").sort_values("points", ascending=False).head(15))
    cov = df[df.has_memory_repo]
    print("notes/point among covered:", cov.n_notes_repo.describe().round(1).to_dict())
    print("pilot:", tab("user_id").loc[PILOT].to_dict())


if __name__ == "__main__":
    main()
