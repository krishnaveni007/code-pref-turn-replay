"""Load and validate replay points, history statements and history turns.

Sources (read-only):
  pool/prefs/points.jsonl              one row per preference statement (329), with labels
  pool/eval_points.jsonl               one harness record per point_id (326)
  pool/prefs/eval_user_statements.jsonl  every labelled statement of the eval users (the memory source)
  reports/{repo_reachability,replayability,sanitize_summary,cc_native_coverage}.csv   Phase 0 audits
  cache/sanitized/<slug>.json          sanitized replay messages for unprompted points (participant text)
  cache/history_turns.parquet          user/assistant turns of the eval users' SWE-chat sessions
"""

from __future__ import annotations

import json
from collections.abc import Iterable
from functools import cache
from pathlib import Path

import pandas as pd

from tre import config
from tre.data.codebook import load_codebook
from tre.data.eval_set import exclusion_reasons
from tre.data.models import HistoryStatement, Label, Labels, ReplayPoint, Turn


class SchemaError(ValueError):
    pass


def _ts(x) -> pd.Timestamp:
    t = pd.Timestamp(x)
    return t.tz_localize("UTC") if t.tzinfo is None else t.tz_convert("UTC")


def _labels(raw: list[dict], where: str) -> Labels:
    cb = load_codebook()
    items, errs = [], []
    for lab in raw:
        dim = cb.canonical_dimension(lab["dimension"])
        e = cb.check_label(lab["stage"], lab["object"], dim, lab["side"])
        errs += [f"{where}: {x}" for x in e]
        items.append(Label(phase=lab["stage"], object=lab["object"], dimension=dim, side=lab["side"],
                           evidence=lab.get("evidence") or ""))
    if errs:
        raise SchemaError("; ".join(errs))
    if not items:
        raise SchemaError(f"{where}: no labels")
    return Labels(items=tuple(items))


def _jsonl(p: Path) -> list[dict]:
    with open(p, encoding="utf-8") as f:
        return [json.loads(line) for line in f if line.strip()]


@cache
def load_statements(pool: Path | None = None) -> tuple[HistoryStatement, ...]:
    pool = pool or config.pool_dir()
    out = []
    for s in _jsonl(pool / "prefs" / "eval_user_statements.jsonl"):
        out.append(HistoryStatement(
            statement_id=s["statement_id"], user_id=s["user_id"], session_id=s["session_id"],
            turn_number=s["turn_number"], time=_ts(s["time"]).to_pydatetime(), agent=s["agent"],
            repo_id=s["repo_id"], trigger=s["trigger"], content=s["content"] or "", manner=s.get("manner") or "",
            corrects=s.get("corrects") or "", condition=s.get("condition") or "",
            labels=_labels(s["labels"], f"statement {s['statement_id']}")))
    return tuple(sorted(out, key=lambda s: (s.time, s.statement_id)))


def _report(name: str) -> pd.DataFrame | None:
    p = config.REPORTS / name
    return pd.read_csv(p) if p.exists() else None


def sanitized_file(point_id: str) -> Path:
    return config.SANITIZED / (point_id.replace("swechat::", "").replace("::", "__") + ".json")


def _sanitized(point_id: str, statement_id: int) -> tuple[str, str | None, str | None]:
    """(status, message, preference text if recorded) from cache/sanitized; status 'missing' if there is no record for
    this statement."""
    f = sanitized_file(point_id)
    if not f.exists():
        return "missing", None, None
    r = json.loads(f.read_text())
    if r.get("statement_id") != statement_id:
        return "missing", None, None
    msg = (r.get("generation") or {}).get("sanitized_message")
    return r.get("status", "missing"), (msg if r.get("status") == "ok" else None), r.get("preference_text")


@cache
def load_points(pool: Path | None = None) -> tuple[ReplayPoint, ...]:
    """All points of `pool`; without an argument, the pool's plus the extra pool's (cache/extra_pool, if built)."""
    if pool is None:
        extra = (config.EXTRA_POOL / "eval_points.jsonl").exists()
        return load_points(config.pool_dir()) + (load_points(config.EXTRA_POOL) if extra else ())
    harness = {d["id"]: d for d in _jsonl(pool / "eval_points.jsonl")}
    reach = _report("repo_reachability.csv")
    reachable = dict(zip(reach.repo, reach.reachable_anonymous, strict=True)) if reach is not None else {}
    rep = _report("replayability.csv")
    rep_cls = {} if rep is None else {r.point_id: (r.cls, tuple(str(r.reasons).split(";")) if isinstance(r.reasons, str)
                                                    else ()) for r in rep.itertuples()}
    cov = _report("cc_native_coverage.csv")
    covered = set() if cov is None else set(cov[cov.has_memory_repo_user.fillna(False).astype(bool)].point_id)
    out, errs = [], []
    for p in _jsonl(pool / "prefs" / "points.jsonl"):
        h = harness.get(p["point_id"])
        if h is None:
            errs.append(f"{p['point_id']}: no harness record")
            continue
        if p["trigger"] == "unprompted":
            san_status, san_msg, pref_text = _sanitized(p["point_id"], p["statement_id"])
            replay_msg = san_msg
        else:
            san_status, pref_text, replay_msg = None, None, (h.get("slash_expansion") or h["user_message"])
        cls, reasons = rep_cls.get(p["point_id"], (h.get("replay_class"), ()))
        fields = dict(
            point_id=p["point_id"], statement_id=p["statement_id"], user_id=p["user_id"], user_pseudonym=h["user"],
            agent=p["agent"], repo_id=p["repo_id"], session_id=p["session_id"], replay_turn=p["replay_turn"],
            statement_turn=p["statement_turn"], time=_ts(p["time"]).to_pydatetime(),
            turn_time=_ts(h["turn_time"]).to_pydatetime(), trigger=p["trigger"], history_level=p["history_level"],
            reconstruction_status=p["reconstruction_status"], content=p["content"] or "", manner=p.get("manner") or "",
            corrects=p.get("corrects") or "", condition=p.get("condition") or "",
            labels=_labels(p["labels"], p["point_id"]), n_prior_statements=p.get("n_prior_statements") or 0,
            user_message=h["user_message"], slash_expansion=h.get("slash_expansion"),
            next_user_message=h.get("next_user_message") or "", start_commit=h["start_commit"],
            head_commit_at_turn=h.get("head_commit_at_turn"), start_branch=h.get("start_branch"),
            start_pushed=h.get("start_pushed"),
            context_line_range=tuple(h["context_line_range"]) if h.get("context_line_range") else None,
            turn_line_range=tuple(h["turn_line_range"]),
            original_n_subagent_calls=h.get("original_n_subagent_calls") or 0,
            repo_reachable=bool(reachable.get(p["repo_id"], True)), replay_class=cls, replay_reasons=reasons,
            sanitize_status=san_status, replay_message=replay_msg, preference_text=pref_text,
            cc_native_covered=p["point_id"] in covered or bool(h.get("cc_native_covered")))
        why = exclusion_reasons(fields)
        out.append(ReplayPoint(**fields, in_eval_set=not why, exclude_reasons=tuple(why)))
    _validate(out, harness, errs)
    return tuple(out)


def _validate(points: list[ReplayPoint], harness: dict, errs: list[str]) -> None:
    ids = {s.statement_id for s in load_statements()}
    for p in points:
        if p.statement_id not in ids:
            errs.append(f"{p.run_key}: statement_id not in eval_user_statements")
        if p.session_id not in p.point_id or not p.point_id.endswith(f"::t{p.replay_turn}"):
            errs.append(f"{p.run_key}: point_id does not match session/replay_turn")
        want = p.statement_turn if p.trigger == "unprompted" else p.statement_turn - 1
        if p.replay_turn != want:
            errs.append(f"{p.run_key}: replay_turn {p.replay_turn} != expected {want}")
        if p.trigger == "unprompted" and p.time != p.turn_time:
            errs.append(f"{p.run_key}: unprompted statement time != replay turn time")
        if p.trigger == "correction" and p.time <= p.turn_time:
            errs.append(f"{p.run_key}: correction is not after the replay turn")
        a, b = p.turn_line_range
        if p.context_line_range and p.context_line_range[1] != a:
            errs.append(f"{p.run_key}: context range does not end where the turn starts")
    if errs:
        raise SchemaError(f"{len(errs)} problems, first: " + "; ".join(errs[:5]))


def load_turns(users: Iterable[str] | None = None, path: Path | None = None) -> tuple[Turn, ...]:
    """History turns from cache/history_turns.parquet (build it with scripts/extract_history_turns.py)."""
    path = path or config.HISTORY_TURNS
    if not path.exists():
        raise FileNotFoundError(f"{path} missing: run scripts/extract_history_turns.py")
    df = pd.read_parquet(path)
    if users is not None:
        df = df[df.user_id.isin(set(users))]
    df = df[df.ts_bound.notna()]  # turns with no safe time bound are never history
    return tuple(Turn(user_id=r.user_id, session_id=r.session_id, turn_number=int(r.turn_number), role=r.role,
                      timestamp=_ts(r.ts_bound).to_pydatetime(), time_imputed=bool(r.time_imputed), text=r.text or "",
                      agent=r.agent or "", repo_id=r.repo_id or "") for r in df.itertuples())
