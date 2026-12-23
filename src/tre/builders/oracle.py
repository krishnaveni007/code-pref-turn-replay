"""Oracle ablations (precision = recall = 1): the memory holds ONLY the preference the turn needed.
These read the held-out turn's own preference on purpose; they are upper bounds, never a method.

oracle_prose      MEMORY.md = one note: the rubric's `memory_needed` (the knowledge that would have avoided the pushback;
                  for unprompted points the removed prose itself), as plain language.
oracle_codebook   MEMORY.md = the point's own codebook label(s), rendered exactly like an `ours_conf_inline` line
                  ([high] tier, the side's definition, the developer's own words), with the same header.
Both write a single memory/MEMORY.md, so delivery is identical to `ours_conf_inline`."""

from __future__ import annotations

import hashlib
import json
from pathlib import Path

from tre.builders.memory_format import DIM_DECIDE, PHASE_WHEN, PHASES, _codebook
from tre.builders.memory_wrap import HEADER_INLINE, _first_sentence
from tre.data.models import History, ReplayPoint
from tre.judge import rubric as rb


def _needed(point: ReplayPoint) -> str:
    p = rb.rubric_path(point.point_id)
    if not p.exists():
        raise FileNotFoundError(f"no rubric for {point.point_id}; build it first (replay judge builds it)")
    return json.loads(p.read_text())["memory_needed"].strip()


class _Oracle:
    def key(self, point: ReplayPoint, history: History) -> str:
        return hashlib.sha256(f"{self.method}|{self.version}|{point.point_id}".encode()).hexdigest()

    def _write(self, out: Path, body: str) -> dict:
        (out / "memory").mkdir(parents=True, exist_ok=True)
        (out / "memory" / "MEMORY.md").write_text(body)
        return {"memory_chars": len(body), "n_notes": 1}


class OracleProse(_Oracle):
    method = "oracle_prose"
    version = "1"

    def build(self, point: ReplayPoint, history: History, out: Path) -> dict:
        body = ("# Memory\n\nA preference of this developer, from their earlier requests. Apply it directly, without "
                "asking or announcing it.\n\n- " + _needed(point) + "\n")
        return self._write(out, body)


class OracleCodebook(_Oracle):
    method = "oracle_codebook"
    version = "1"

    def build(self, point: ReplayPoint, history: History, out: Path) -> dict:
        _, sides = _codebook()
        by_phase: dict[str, list[str]] = {ph: [] for ph in PHASES}
        for lab in point.labels.items:
            what = _first_sentence(sides.get(lab.dimension, {}).get(lab.side, ""))
            by_phase[lab.phase].append(
                f"- **{lab.dimension}** ({lab.object}) — {DIM_DECIDE.get(lab.dimension, lab.dimension).capitalize()}: "
                f"**{lab.side}** [high]. {what.rstrip('. ') + '. ' if what else ''}Said 1× (last {point.time.date()}): "
                f"\"{lab.evidence}\"")
        body = "".join(f"\n## {ph}\n{PHASE_WHEN[ph]}:\n" + "\n".join(v) + "\n" for ph, v in by_phase.items() if v)
        return self._write(out, HEADER_INLINE + body)
