"""Deterministic sharding: whole users per shard (Gate 0 decision), balanced by manner × history_level.

Each memory build is per (user, cutoff), so a user's points never span shards. Users are placed largest first
(ties by sha1 of the user id); each goes to the shard where the squared loads per (manner, history_level) cell plus
the squared total load are smallest after adding it (ties -> lower shard index). Then single-user moves and
pairwise swaps that lower that same cost are applied until none helps (scan order fixed). Same input -> same
output.
"""

from __future__ import annotations

import hashlib
from collections import Counter
from collections.abc import Sequence

import pandas as pd

from tre.data.models import ReplayPoint


def _cell(p: ReplayPoint) -> tuple[str, str]:
    return (p.trigger, p.history_level)


def assign_users(points: Sequence[ReplayPoint], n: int) -> dict[str, int]:
    if n < 1:
        raise ValueError("n must be >= 1")
    by_user: dict[str, Counter] = {}
    for p in points:
        by_user.setdefault(p.user_id, Counter())[_cell(p)] += 1
    order = sorted(by_user, key=lambda u: (-sum(by_user[u].values()), hashlib.sha1(u.encode()).hexdigest()))
    cells = [Counter() for _ in range(n)]
    out: dict[str, int] = {}
    for u in order:
        c = by_user[u]

        def cost(k: int, c: Counter = c) -> tuple[int, int]:
            after = cells[k] + c
            return (sum(v * v for v in after.values()) + sum(after.values()) ** 2, k)

        k = min(range(n), key=cost)
        out[u] = k
        cells[k] += c
    return _refine(out, by_user, cells, order)


def _total(cells: list[Counter]) -> int:
    return sum(sum(v * v for v in c.values()) + sum(c.values()) ** 2 for c in cells)


def _refine(out: dict[str, int], by_user: dict[str, Counter], cells: list[Counter], order: list[str]) -> dict[str, int]:
    n = len(cells)
    best = _total(cells)
    improved = True
    while improved:
        improved = False
        for i, u in enumerate(order):
            for k in range(n):  # move u to shard k
                a = out[u]
                if k == a:
                    continue
                cells[a] -= by_user[u]
                cells[k] += by_user[u]
                t = _total(cells)
                if t < best:
                    best, out[u], improved = t, k, True
                    break
                cells[k] -= by_user[u]
                cells[a] += by_user[u]
            for v in order[i + 1:]:  # swap u and v
                a, b = out[u], out[v]
                if a == b:
                    continue
                cells[a] += by_user[v]
                cells[a] -= by_user[u]
                cells[b] += by_user[u]
                cells[b] -= by_user[v]
                t = _total(cells)
                if t < best:
                    best, out[u], out[v], improved = t, b, a, True
                    continue
                cells[a] += by_user[u]
                cells[a] -= by_user[v]
                cells[b] += by_user[v]
                cells[b] -= by_user[u]
    return out


def shard(points: Sequence[ReplayPoint], k: int, n: int) -> list[ReplayPoint]:
    """The points of shard k (0-based) out of n."""
    if not 0 <= k < n:
        raise ValueError(f"shard index {k} not in [0, {n})")
    a = assign_users(points, n)
    return [p for p in points if a[p.user_id] == k]


def composition(points: Sequence[ReplayPoint], n: int) -> pd.DataFrame:
    a = assign_users(points, n)
    df = pd.DataFrame([dict(shard=a[p.user_id], manner=p.trigger, history_level=p.history_level, user=p.user_id)
                       for p in points])
    t = pd.crosstab([df.manner, df.history_level], df.shard, margins=True, margins_name="total")
    users = df.groupby("shard").user.nunique()
    t.loc[("users", ""), :] = [*(users.get(i, 0) for i in range(n)), df.user.nunique()]
    return t.astype(int)
