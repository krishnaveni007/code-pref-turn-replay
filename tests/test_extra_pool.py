"""The four corrections replayed one message later (scripts/add_next_step_points.py)."""

from __future__ import annotations

import json

import pytest

from tre import config
from tre.data import load_points, load_statements, select
from tre.data.history import check_no_leak, history_before
from tre.judge.rubric import original_turn


@pytest.fixture(scope="module")
def moved(need_pool):
    f = config.EXTRA_POOL / "eval_points.jsonl"
    if not f.exists():
        pytest.skip("cache/extra_pool missing: run scripts/add_next_step_points.py")
    if not (config.pool_dir() / "transcripts").exists():
        pytest.skip("slim pool: no transcripts")
    rec = {d["id"]: d for d in map(json.loads, f.read_text().splitlines())}
    return [(p, rec[p.point_id]) for p in select(load_points()) if p.point_id in rec]


def test_moved_points_replay_the_next_message(moved):
    pool = {p.point_id: p for p in load_points(config.pool_dir())}
    assert len(moved) == 4
    for p, r in moved:
        old = pool[r["derived_from"]]
        assert (p.trigger, p.replay_turn) == ("unprompted", old.replay_turn + 1)
        assert p.user_message == old.next_user_message
        assert p.preference_text in p.user_message and p.preference_text not in p.replay_message
        assert original_turn(p.point_id)["prose"] == p.preference_text
        assert config.pool_for(p.point_id) == config.EXTRA_POOL and config.pool_for(old.point_id) == config.pool_dir()


def test_moved_points_history_excludes_the_preference(moved, turns_by_user):
    for p, _ in moved:
        h = history_before(p, load_statements(), turns_by_user.get(p.user_id, []))
        check_no_leak(p, h)
        assert h.cutoff == p.turn_time and p.statement_id not in {s.statement_id for s in h.statements}
        assert all(s.time < p.turn_time for s in h.statements)
