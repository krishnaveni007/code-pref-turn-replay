"""ours_conf: the `ours` memory with confidence tiers instead of stability classes (docs/OURS_CONF.md).

Same input and labels as `ours`: the user turns in `history_before(point).turns`, labelled by the aux model through
tre.builders.ours_label and its cache (cache/ours_labels/<user>.jsonl), so a user already labelled for `ours` costs
nothing more. Only the rules that turn the labelled records into notes differ: tre.builders.confidence_format.
Never reads the point's own labels.
"""

from __future__ import annotations

import hashlib
from collections import defaultdict
from pathlib import Path

from tre.builders import ours_label
from tre.builders.confidence_format import ALPHA, render, table_hash
from tre.builders.memory_format import keep
from tre.data.models import History, ReplayPoint


class OursConf:
    method = "ours_conf"
    version = "1"

    def key(self, point: ReplayPoint, history: History) -> str:
        msgs = ours_label.messages(history.turns)
        return hashlib.sha256((f"{ours_label._key()}|{table_hash()}|{ALPHA}\n"
                               + "".join(f"{m.turn_id}|{m.timestamp}\n" for m in msgs)).encode()).hexdigest()

    def build(self, point: ReplayPoint, history: History, out: Path) -> dict:
        msgs = ours_label.messages(history.turns)
        late = [m.turn_id for m in msgs if m.timestamp >= point.turn_time.isoformat()]
        if late:
            raise AssertionError(f"{point.run_key}: messages at/after the cutoff reached the builder: {late[:3]}")
        cache, new_usage = ours_label.label(point.user_id, msgs)
        cells: dict[tuple[str, str], list[dict]] = defaultdict(list)
        aux = {"in": 0, "out": 0, "cost": 0.0}
        n_stmt = n_drop = 0
        for m in msgs:
            row = cache.get(m.turn_id)
            if row is None:
                continue
            a = row.get("aux") or {}
            aux["in"] += a.get("input_tokens", 0)
            aux["out"] += a.get("output_tokens", 0)
            aux["cost"] += a.get("cost_usd", 0.0)
            n_drop += len(row.get("dropped") or [])
            for s in row.get("statements") or []:
                if not keep(s["phase"], s["dimension"], s["side"]):
                    continue
                n_stmt += 1
                cells[(s["phase"], s["dimension"])].append(dict(
                    time=m.timestamp, turn_number=int(m.turn_id.rsplit("#", 1)[1]),
                    trigger=s.get("trigger") or "unprompted", side=s["side"], object=s["object"],
                    evidence=" ".join(s["evidence"].split()), condition=" ".join((s.get("condition") or "").split()),
                    id=m.turn_id, rule=" ".join((s.get("rule") or "").split())))
        return {**render(cells, out), "n_messages": len(msgs), "n_statements": n_stmt, "n_dropped_labels": n_drop,
                "aux_model": ours_label.method_model(), "aux_prompt_hash": ours_label.prompt_hash(ours_label.PROMPT),
                "aux_input_tokens": aux["in"], "aux_output_tokens": aux["out"],
                "aux_cost_usd": round(aux["cost"], 4), "aux_cost_this_build_usd": round(new_usage.cost_usd, 4),
                "aux_note": "labelling of every earlier message (shared with `ours`: one cache per user)"}
