"""Replay fidelity per point: ok | ok_with_stubs | excluded (with a reason). Nothing is skipped silently.

Static (no containers, no model): the external calls in the original turn, from the Phase 0 audit categories and
from the transcript's recorded calls, mapped to the part of the sandbox that answers them:

  git_remote   -> git proxy (local bare remote, pushes logged)
  mcp          -> MCP stub with the original server name and tools, answered from the recorded results
  web          -> replay_web stub (WebFetch/WebSearch built-ins disabled in every condition)
  remote_exec  -> broker (recorded ssh/CLI output; realistic failure on a miss)
  env_cred     -> canned `gh auth status`, broker for the rest
  user_skill   -> user skills installed from SWE-chat (degraded if no body was observed)
  localhost    -> runs inside the container
  pkg_install  -> degraded: dependencies are installed at image build; new installs fail offline
  abs_outside  -> degraded: files outside the repo are not reproduced
  claude_home  -> degraded: the user's ~/.claude is not reproduced (beyond skills)
  browser, docker -> excluded (cannot run in the sandbox)

`degraded` categories keep a point as ok_with_stubs but are listed, so results can be stratified.
"""

from __future__ import annotations

from collections import Counter

import pandas as pd

from tre import config
from tre.data.models import ReplayPoint
from tre.replay import recordings
from tre.replay.native import claude_lines

HANDLER = {
    "git_remote": "git proxy", "mcp": "MCP stub", "web": "replay_web stub", "remote_exec": "broker",
    "env_cred": "broker (canned gh auth)", "user_skill": "skills from SWE-chat", "localhost": "in container",
    "pkg_install": "preinstalled deps", "abs_outside": "-", "claude_home": "-",
}
from tre.data.eval_set import DEGRADED as _DEG  # noqa: E402

DEGRADED = set(_DEG)
BLOCKING = {"browser", "docker"}


def _skill_coverage() -> dict[str, bool]:
    """point_id -> every skill the turn calls has an observed body (reports/skill_coverage.csv, eval points only)."""
    f = config.REPORTS / "skill_coverage.csv"
    if not f.exists():
        return {}
    s = pd.read_csv(f)
    return {r.point_id: bool(r.covered >= r.need) for r in s.itertuples()}


def static(points: list[ReplayPoint]) -> pd.DataFrame:
    """One row per point (statement) with status, reasons, handlers and recorded in-turn external calls."""
    pool = config.pool_dir()
    skills = _skill_coverage()
    rows = []
    for p in points:
        cats = set(p.replay_reasons) - {""}
        n_rec = n_rec_ok = 0
        n = claude_lines(p, pool)  # Codex / OpenCode converted to Claude Code entries
        recs = recordings.extract(n.lines, n.context_range[0], n.turn_range[1], n.turn_range[0], None)
        turn = [r for r in recs if r["in_turn"]]
        n_rec, n_rec_ok = len(turn), sum(not r["is_error"] for r in turn)
        degraded = sorted(cats & DEGRADED)
        if "user_skill" in cats and not skills.get(p.point_id, False):
            degraded.append("user_skill_no_body" if p.point_id in skills else "user_skill_unchecked")
        if not p.repo_reachable:
            status, reason = "excluded", "repo not reachable"
        elif p.replay_class == "blocked" or cats & BLOCKING:
            status, reason = "excluded", "needs " + "+".join(sorted(cats & BLOCKING)) or "blocked"
        elif any(r.startswith("manual") for r in p.exclude_reasons):
            status, reason = "excluded", next(r for r in p.exclude_reasons if r.startswith("manual"))
        elif p.replay_class is None:
            status, reason = "excluded", "no replayability audit"
        elif cats or n_rec:
            status, reason = "ok_with_stubs", ""
        else:
            status, reason = "ok", ""
        rows.append(dict(run_key=p.run_key, point_id=p.point_id, user_id=p.user_id, agent=p.agent,
                         in_eval_set=p.in_eval_set, gate0_class=p.replay_class, status=status, reason=reason,
                         categories=";".join(sorted(cats)),
                         handlers=";".join(sorted({HANDLER.get(c, c) for c in cats})),
                         degraded=";".join(degraded), n_recorded_calls_in_turn=n_rec,
                         n_recorded_ok_in_turn=n_rec_ok, eval_exclusion=";".join(p.exclude_reasons)))
    return pd.DataFrame(rows)


GATE0_TO_STATUS = {"clean": "ok", "fixable_stub": "ok_with_stubs", "fixable_git": "ok_with_stubs",
                   "blocked": "excluded"}


def compare_with_gate0(df: pd.DataFrame) -> pd.DataFrame:
    """Rows whose status differs from what the Gate 0 class implies, with the reason."""
    d = df.copy()
    d["gate0_status"] = d.gate0_class.map(GATE0_TO_STATUS)
    diff = d[d.status != d.gate0_status].copy()

    def why(r) -> str:
        if r.status == "excluded":
            return r.reason
        if r.gate0_status == "ok" and r.status == "ok_with_stubs":
            return f"{r.n_recorded_calls_in_turn} recorded external call(s) in the turn that Gate 0 did not count"
        return "?"

    diff["explanation"] = diff.apply(why, axis=1) if len(diff) else []
    return diff


def summary(df: pd.DataFrame) -> dict:
    return {"status": dict(Counter(df.status)), "degraded": dict(Counter(x for d in df.degraded for x in d.split(";")
                                                                          if x))}
