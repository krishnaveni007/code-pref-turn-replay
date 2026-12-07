"""ours_pool: the `ours` memory built from the pool's labels on the user's earlier statements (variant of `ours`;
user decision 2026-12-02, kept next to the Sonnet-labelled `ours`). No aux-model calls.

Input: `history_before(point).statements` (strictly before the replay turn, pending retries excluded). Format and
rules: tre.builders.memory_format. Never reads the point's own labels.
"""

from __future__ import annotations

import hashlib
from collections import defaultdict
from pathlib import Path

from tre.builders.memory_format import keep, render
from tre.data.models import History, HistoryStatement, ReplayPoint


def cells(statements: tuple[HistoryStatement, ...]) -> dict[tuple[str, str], list[dict]]:
    out: dict[tuple[str, str], list[dict]] = defaultdict(list)
    for s in sorted(statements, key=lambda s: (s.time, s.statement_id)):
        for lab in s.labels.items:
            if keep(lab.phase, lab.dimension, lab.side):
                out[(lab.phase, lab.dimension)].append(dict(
                    time=s.time.isoformat(), trigger=s.trigger, side=lab.side, object=lab.object,
                    evidence=" ".join(lab.evidence.split()), condition=" ".join((s.condition or "").split()),
                    id=s.statement_id))
    return out


class OursPool:
    method = "ours_pool"
    version = "1"

    def key(self, point: ReplayPoint, history: History) -> str:
        return hashlib.sha256("".join(f"{s.statement_id}|{s.time.isoformat()}\n" for s in history.statements)
                              .encode()).hexdigest()

    def build(self, point: ReplayPoint, history: History, out: Path) -> dict:
        late = [s.statement_id for s in history.statements if s.time >= point.turn_time]
        if late or point.statement_id in {s.statement_id for s in history.statements}:
            raise AssertionError(f"{point.run_key}: statements at/after the cutoff reached the builder: {late}")
        return {**render(cells(history.statements), out),
                "statement_ids": sorted({s.statement_id for s in history.statements})}
