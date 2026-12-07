"""Phase 0: preview the user-level sharding rule on the current eval set (Phase 1 implements it as `shard()`).

Rule (deterministic, stable): users sorted by (-n_points, sha1(user_id)); each user goes to the shard with the fewest
points so far (ties -> lower shard index). A user's points never span shards, so each memory build (user x cutoff)
happens on one machine.

  python -I phase0/shard_preview.py [EVAL_SET_CSV] [N]
"""

from __future__ import annotations

import hashlib
import sys
from pathlib import Path

import pandas as pd

REPO = Path(__file__).resolve().parents[1]


def shard_users(points: pd.DataFrame, n: int) -> dict[str, int]:
    counts = points.groupby("user_id").size()
    order = sorted(counts.index, key=lambda u: (-counts[u], hashlib.sha1(u.encode()).hexdigest()))
    load, out = [0] * n, {}
    for u in order:
        k = min(range(n), key=lambda i: (load[i], i))
        out[u] = k
        load[k] += counts[u]
    return out


def main() -> None:
    path = Path(sys.argv[1]) if len(sys.argv) > 1 else REPO / "reports" / "eval_set_v3.csv"
    n = int(sys.argv[2]) if len(sys.argv) > 2 else 2
    e = pd.read_csv(path)
    m = shard_users(e, n)
    e["shard"] = e.user_id.map(m)
    for col in ["agent", "trigger", "history_level", "reconstruction_status", "cls"]:
        print(pd.crosstab(e[col], e.shard, margins=True), "\n")
    print("users per shard:", e.groupby("shard").user_id.nunique().to_dict())
    print("pilot dspurkayastha -> shard", m.get("dspurkayastha"))
    print("largest users:", {u: (int((e.user_id == u).sum()), m[u]) for u in e.user_id.value_counts().index[:6]})
    e[["point_id", "statement_id", "user_id", "shard"]].to_csv(REPO / "reports" / f"shards_preview_{n}.csv", index=False)


if __name__ == "__main__":
    main()
