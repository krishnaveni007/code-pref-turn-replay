from __future__ import annotations

import pytest

from tre import config


@pytest.fixture(scope="session")
def need_pool():
    if not (config.pool_dir() / "prefs" / "points.jsonl").exists():
        pytest.skip("reconstruction pool not available (set TRE_POOL)")


@pytest.fixture(scope="session")
def points(need_pool):
    from tre.data import load_points

    return load_points(config.pool_dir())  # the pool alone: the Phase 0 counts


@pytest.fixture(scope="session")
def eval_points(points):
    from tre.data import select

    return select(points)


@pytest.fixture(scope="session")
def statements(need_pool):
    from tre.data import load_statements

    return load_statements()


@pytest.fixture(scope="session")
def turns_by_user(need_pool):
    from tre.data import load_turns

    if not config.HISTORY_TURNS.exists():
        pytest.skip("cache/history_turns.parquet missing: run scripts/extract_history_turns.py")
    out: dict[str, list] = {}
    for t in load_turns():
        out.setdefault(t.user_id, []).append(t)
    return out
