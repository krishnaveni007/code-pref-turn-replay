"""The loader and the eval-set rules reproduce the Phase 0 / Gate 0 counts."""

from __future__ import annotations

from collections import Counter

import pandas as pd

from tre import config


def test_pool_counts(points):
    assert len(points) == 329
    assert len({p.point_id for p in points}) == 326
    assert len({p.user_id for p in points}) == 47
    assert Counter(p.trigger for p in points) == {"unprompted": 199, "correction": 130}
    assert Counter(p.history_level for p in points) == {"same_phase_dimension_side": 223, "same_dimension_side": 72,
                                                         "same_dimension": 34}
    by_point = {p.point_id: p.agent for p in points}
    assert Counter(by_point.values()) == {"Claude Code": 265, "Codex": 34, "OpenCode": 27}


def test_exclusions(points):
    assert sum("unreachable_repo" in p.exclude_reasons for p in points) == 52
    assert sum("replay_blocked" in p.exclude_reasons for p in points) == 8
    assert sum(any(r.startswith("manual") for r in p.exclude_reasons) for p in points) == 2


def _keys(rows) -> set[tuple[str, int]]:
    return {(r.point_id, int(r.statement_id)) for r in rows}


def test_eval_set_versions_reproduce(points):
    """Each Gate 0 eval-set file equals the rules applied cumulatively."""
    reach = [p for p in points if p.repo_reachable]
    v2 = [p for p in reach if p.trigger == "correction" or p.sanitize_status == "ok"]
    v3 = [p for p in v2 if p.replay_class != "blocked"]
    v4 = [p for p in v3 if not p.point_id.startswith("swechat::019e6252")]
    v5 = [p for p in v4 if not p.point_id.startswith("swechat::6a706fa3")]
    v6 = [p for p in points if p.in_eval_set]
    assert {(p.point_id, p.statement_id) for p in v6} == {
        (p.point_id, p.statement_id) for p in v5
        if not {"pkg_install", "abs_outside", "claude_home"} & set(p.replay_reasons)}
    for rows, name, n in [(reach, "v1", 277), (v2, "v2", 187), (v3, "v3", 181), (v4, "v4", 180), (v5, "v5", 179),
                          (v6, "v6", 159)]:
        f = pd.read_csv(config.REPORTS / f"eval_set_{name}.csv")
        assert len(rows) == n
        assert _keys(rows) == _keys(f.itertuples()), name


def test_eval_set_composition(eval_points):
    ev = eval_points
    assert len({p.user_id for p in ev}) == 34
    assert Counter(p.agent for p in ev) == {"Claude Code": 116, "Codex": 22, "OpenCode": 21}
    assert Counter(p.trigger for p in ev) == {"correction": 95, "unprompted": 64}
    assert Counter(p.replay_class for p in ev) == {"clean": 107, "fixable_stub": 33, "fixable_git": 19}
    assert sum(p.user_id == "dspurkayastha" for p in ev) == 11
    assert sum(p.cc_native_covered for p in ev) == 7
    assert {p.user_id for p in ev if p.cc_native_covered} == {"melagiri"}
    assert sum(p.original_n_subagent_calls > 0 for p in ev) == 37


def test_every_eval_point_has_a_replay_message(eval_points):
    assert all(p.replay_message for p in eval_points)
    for p in eval_points:
        if p.trigger == "unprompted":
            assert p.replay_message != p.user_message  # sanitized
