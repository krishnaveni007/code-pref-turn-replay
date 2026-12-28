"""inline_plus: the real `ours_conf_inline` memory plus ONE extra line, from reports/eval/pilot_ab_patch.json
({point_id: {anchor, line}}): `line` is inserted directly below the existing line `anchor`. The line is a record already
stored in that cell's cells.json (the pilot's record-surfacing arm); nothing else changes. The build asserts the result
differs from the inline memory by exactly that one inserted line."""

from __future__ import annotations

import difflib
import hashlib
import json
from pathlib import Path

from tre import config
from tre.builders.base import build_cached
from tre.builders.memory_wrap import CARRY, OursConfInline
from tre.data.models import History, ReplayPoint

PATCH = config.REPO / "reports" / "eval" / "pilot_ab_patch.json"


class InlinePlus:
    method = "inline_plus"
    version = "1"

    def _patch(self, point: ReplayPoint) -> dict:
        p = json.loads(PATCH.read_text()).get(point.point_id)
        if p is None:
            raise FileNotFoundError(f"{point.point_id} has no patch in {PATCH}")
        return p

    def key(self, point: ReplayPoint, history: History) -> str:
        p = self._patch(point)
        return hashlib.sha256(f"{self.method}|{self.version}|{OursConfInline().key(point, history)}|{p['anchor']}|{p['line']}".encode()).hexdigest()

    def build(self, point: ReplayPoint, history: History, out: Path) -> dict:
        p = self._patch(point)
        src, meta = build_cached(OursConfInline(), point, history)
        a = (src / "memory" / "MEMORY.md").read_text()
        lines = a.split("\n")
        idx = [i for i, l in enumerate(lines) if l == p["anchor"]]
        if len(idx) != 1:
            raise AssertionError(f"{point.point_id}: anchor found {len(idx)} times")
        b_lines = lines[: idx[0] + 1] + [p["line"]] + lines[idx[0] + 1:]
        ops = [o for o in difflib.SequenceMatcher(a=lines, b=b_lines, autojunk=False).get_opcodes() if o[0] != "equal"]
        if not (len(ops) == 1 and ops[0][0] == "insert" and ops[0][4] - ops[0][3] == 1 and b_lines[ops[0][3]] == p["line"]):
            raise AssertionError(f"{point.point_id}: B differs from A by more than the one inserted line")
        body = "\n".join(b_lines)
        (out / "memory").mkdir(parents=True, exist_ok=True)
        (out / "memory" / "MEMORY.md").write_text(body)
        return {**{k: meta[k] for k in CARRY if k in meta}, "source_build": str(src), "inline_source": str(src),
                "memory_chars": len(body), "memory_lines": len(b_lines), "n_notes": meta.get("n_notes", 1) + 1,
                "patch_line": p["line"]}
