"""Keep one rubric set on every machine: a manifest of hashes in git, the text itself in a private bundle."""

from __future__ import annotations

import hashlib
import json
import tarfile
from pathlib import Path

from tre import config
from tre.prefeval.build import path, prompt_hashes
from tre.prefeval.common import MANIFEST, RUBRICS


def digest(r: dict) -> str:
    """What scoring depends on: the message, the preferences, the criteria and the earlier-evidence levels."""
    prefs = [{k: p.get(k) for k in ("id", "memory_needed", "what", "when", "testable")} for p in r["preferences"]]
    crit = [{k: c.get(k) for k in ("id", "preference_id", "kind", "text", "applies_when")} for c in r["criteria"]]
    lev = {k: v["level"] for k, v in ((r.get("earlier") or {}).get("by_preference") or {}).items()}
    tag = ["label_assisted"] if r.get("label_assisted") else []
    s = json.dumps([r["version"], r["point_id"], r["trigger"], r["replay_message"], prefs, crit, lev, *tag], sort_keys=True,
                   ensure_ascii=False)
    return hashlib.sha256(s.encode()).hexdigest()[:16]


def set_hash(rubrics: dict[str, str]) -> str:
    return hashlib.sha256(json.dumps(sorted(rubrics.items())).encode()).hexdigest()[:12]


def freeze(ids: list[str]) -> dict:
    rows, scored = {}, 0
    for i in ids:
        r = json.loads(path(i).read_text())
        rows[i] = digest(r)
        scored += bool(r["criteria"])
    m = {"rubric_set": set_hash(rows), "n_turns": len(rows), "n_with_criteria": scored,
         "prompt_hashes": prompt_hashes(), "rubrics": rows}
    MANIFEST.write_text(json.dumps(m, indent=1) + "\n")
    return m


def manifest() -> dict:
    if not MANIFEST.exists():
        raise SystemExit(f"{MANIFEST} not found: run `replay pref freeze` or pull it")
    return json.loads(MANIFEST.read_text())


def verify() -> list[str]:
    """Problems between the local rubrics and the committed manifest (empty = identical)."""
    out = []
    for i, h in manifest()["rubrics"].items():
        f = path(i)
        if not f.exists():
            out.append(f"{i}: missing (unpack the bundle)")
        elif digest(json.loads(f.read_text())) != h:
            out.append(f"{i}: differs from the frozen rubric")
    return out


def require() -> str:
    bad = verify()
    if bad:
        raise SystemExit("the local rubrics are not the frozen set:\n  " + "\n  ".join(bad[:10]))
    return manifest()["rubric_set"]


def _members() -> list[Path]:
    """The rubrics, plus the added replay turns (extra pool and their messages), which are not in the main pool."""
    fs = [path(i) for i in manifest()["rubrics"]]
    extra = config.EXTRA_POOL / "eval_points.jsonl"
    if extra.exists():
        fs += [f for f in config.EXTRA_POOL.rglob("*") if f.is_file() and "__pycache__" not in f.parts]
        from tre.data.loader import sanitized_file
        have = [json.loads(x)["id"] for x in extra.read_text().splitlines() if x.strip()]
        fs += [f for i in have if (f := sanitized_file(i)).exists()]
    return fs


def pack(out: Path) -> dict:
    require()
    out.parent.mkdir(parents=True, exist_ok=True)
    fs = _members()
    with tarfile.open(out, "w:gz") as t:
        for f in fs:
            t.add(f, arcname=str(f.relative_to(config.REPO)))
    return {"bundle": str(out), "files": len(fs), "rubric_set": manifest()["rubric_set"]}


def unpack(src: Path) -> dict:
    allowed = [RUBRICS, config.EXTRA_POOL, config.SANITIZED]
    with tarfile.open(src) as t:
        ms = t.getmembers()
        for m in ms:
            dst = (config.REPO / m.name).resolve()
            if not m.isfile() or not any(dst.is_relative_to(a.resolve()) for a in allowed):
                raise SystemExit(f"unexpected entry in the bundle: {m.name}")
        t.extractall(config.REPO, members=ms, filter="data")
    bad = verify()
    return {"files": len(ms), "matches_manifest": not bad, "problems": bad[:10]}


