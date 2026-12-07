"""Codebook v5 and the dimension renames.

The renames (2026-11-25) are applied HERE ONLY: every dimension name read from any file goes through
`canonical_dimension`. The rename map itself comes from the codebook file (`renames.map`), so the old names never
appear in code.
"""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from functools import cache
from pathlib import Path

from tre import config


@dataclass(frozen=True)
class Codebook:
    version: str
    phases: tuple[str, ...]
    objects: tuple[str, ...]
    sides: dict[str, tuple[str, ...]]  # dimension -> side names
    renames: dict[str, str] = field(default_factory=dict)  # old dimension name -> current name

    @property
    def dimensions(self) -> tuple[str, ...]:
        return tuple(self.sides)

    def canonical_dimension(self, name: str) -> str:
        return self.renames.get(name, name)

    def check_label(self, phase: str, obj: str, dimension: str, side: str) -> list[str]:
        """Problems with one label (empty list = valid). `other` is allowed as dimension (8 statements) or side: the
        labeller's escape value."""
        errs = []
        if phase not in self.phases:
            errs.append(f"unknown phase {phase!r}")
        if obj not in self.objects:
            errs.append(f"unknown object {obj!r}")
        if dimension == "other":
            pass
        elif dimension not in self.sides:
            errs.append(f"unknown dimension {dimension!r}")
        elif side not in self.sides[dimension] and side != "other":
            errs.append(f"side {side!r} not in {dimension}")
        return errs


@cache
def load_codebook(path: Path | None = None) -> Codebook:
    p = path or config.pool_dir() / "prefs" / "codebook_v5.json"
    cb = json.loads(Path(p).read_text())
    return Codebook(
        version=str(cb.get("version")),
        phases=tuple(x["name"] if isinstance(x, dict) else x for x in cb["stages"]),
        objects=tuple(x["name"] if isinstance(x, dict) else x for x in cb["objects"]),
        sides={d["name"]: tuple(s["name"] for s in d["sides"]) for d in cb["dimensions"]},
        renames=dict((cb.get("renames") or {}).get("map") or {}),
    )


def canonical_dimension(name: str) -> str:
    return load_codebook().canonical_dimension(name)
