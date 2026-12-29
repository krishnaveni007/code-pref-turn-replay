"""Builder protocol, cache and inspect dumps.

Cache: cache/memory/<method>/<key>/ with key = sha256(method, version, user, history_key)[:16], plus the memory model
when it is not Sonnet 5.5 (tre.aux.method_model): each model keeps its own memory. meta.json records the
method, version, point, cutoff, history key, aux model, prompt hashes, tokens and cost. A rebuild with the same
inputs is a cache hit (meta["cache"] = "hit" on return).
"""

from __future__ import annotations

import hashlib
import json
import shutil
import time
from pathlib import Path
from typing import Protocol

from tre import config
from tre.aux import AUX_MODEL, method_model
from tre.data.models import History, ReplayPoint

CACHE = config.CACHE / "memory"


def history_key(h: History) -> str:
    """Hash of what a builder may see: statements (id, time) and turns (session, number, role, time, text hash)."""
    m = hashlib.sha256()
    for s in h.statements:
        m.update(f"s|{s.statement_id}|{s.time.isoformat()}\n".encode())
    for t in h.turns:
        m.update(f"t|{t.session_id}|{t.turn_number}|{t.role}|{t.timestamp.isoformat()}|"
                 f"{hashlib.sha1(t.text.encode()).hexdigest()}\n".encode())
    return m.hexdigest()


class Builder(Protocol):
    method: str
    version: str

    def key(self, point: ReplayPoint, history: History) -> str: ...

    def build(self, point: ReplayPoint, history: History, out: Path) -> dict: ...


def cache_dir(b: Builder, point: ReplayPoint, history: History) -> tuple[Path, str]:
    hk = b.key(point, history)
    model = "" if method_model() == AUX_MODEL else f"|{method_model()}"  # Sonnet's keys predate the other models
    key = hashlib.sha256(f"{b.method}|{b.version}|{point.user_id}|{hk}{model}".encode()).hexdigest()[:16]
    return CACHE / b.method / key, hk


def build_cached(b: Builder, point: ReplayPoint, history: History, force: bool = False) -> tuple[Path, dict]:
    d, hk = cache_dir(b, point, history)
    if (d / "meta.json").exists() and not force:
        meta = json.loads((d / "meta.json").read_text())
        _check_model(d, meta)
        return d, {**meta, "cache": "hit"}
    tmp = d.with_name(d.name + ".tmp")
    shutil.rmtree(tmp, ignore_errors=True)
    tmp.mkdir(parents=True)
    t0 = time.time()
    extra = b.build(point, history, tmp)
    meta = {"method": b.method, "version": b.version, "point_id": point.point_id, "statement_id": point.statement_id,
            "user_id": point.user_id, "cutoff": history.cutoff.isoformat(), "history_key": hk,
            "build_seconds": round(time.time() - t0, 2), "aux_model": None, "aux_input_tokens": 0,
            "aux_output_tokens": 0, "aux_cost_usd": 0.0, **extra}
    _check_model(d, meta)
    (tmp / "meta.json").write_text(json.dumps(meta, indent=1, ensure_ascii=False))
    shutil.rmtree(d, ignore_errors=True)
    tmp.rename(d)
    return d, {**meta, "cache": "miss"}


def _check_model(d: Path, meta: dict) -> None:
    if meta.get("aux_model") not in (None, method_model()):
        raise RuntimeError(f"{d}: memory written by {meta['aux_model']}, but this run uses {method_model()}")


def dump_inspect(method: str, user: str, sections: list[tuple[str, Path]]) -> Path:
    """inspect/<method>/<user>.md: every built artifact for the user, one section per point (participant text:
    inspect/ is gitignored)."""
    out = config.REPO / "inspect" / method
    out.mkdir(parents=True, exist_ok=True)
    lines = [f"# {method}: {user}\n"]
    for title, d in sections:
        meta = json.loads((d / "meta.json").read_text())
        lines.append(f"\n## {title}\n\ncutoff {meta['cutoff']} · cache {d.name} · " +
                     ", ".join(f"{k}={meta[k]}" for k in ("n_notes", "n_records", "aux_cost_usd") if k in meta) + "\n")
        for f in sorted((d / "memory").glob("*")) if (d / "memory").exists() else []:
            lines.append(f"\n### memory/{f.name}\n\n````markdown\n{f.read_text().rstrip()}\n````\n")
        for f in sorted((d / "not_installed").glob("*")) if (d / "not_installed").exists() else []:
            lines.append(f"\n### not installed: {f.name}\n\n````markdown\n{f.read_text().rstrip()}\n````\n")
        if (d / "inspect.md").exists():
            lines.append(f"\n````text\n{(d / 'inspect.md').read_text().rstrip()}\n````\n")
        for f in sorted((d / "skills").rglob("*.md")) if (d / "skills").exists() else []:
            lines.append(f"\n### {f.relative_to(d)}\n\n````markdown\n{f.read_text().rstrip()}\n````\n")
        for f in sorted((d / "files").rglob("*.md")) if (d / "files").exists() else []:
            lines.append(f"\n### {f.relative_to(d)}\n\n````markdown\n{f.read_text().rstrip()}\n````\n")
    p = out / f"{user}.md"
    p.write_text("".join(lines))
    return p
