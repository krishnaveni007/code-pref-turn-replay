from __future__ import annotations

import random
from collections import Counter

import pytest

from tre.data import assign_users, composition, shard


def test_deterministic_and_order_independent(eval_points):
    a = assign_users(eval_points, 2)
    assert a == assign_users(eval_points, 2)
    shuffled = list(eval_points)
    random.Random(7).shuffle(shuffled)
    assert a == assign_users(shuffled, 2)
    assert composition(eval_points, 2).equals(composition(eval_points, 2))


def test_partition_and_users_whole(eval_points):
    parts = [shard(eval_points, k, 2) for k in range(2)]
    assert sum(map(len, parts)) == len(eval_points)
    assert not ({p.user_id for p in parts[0]} & {p.user_id for p in parts[1]})


def test_balanced_by_manner_and_history_level(eval_points):
    a = assign_users(eval_points, 2)
    c = Counter((a[p.user_id], p.trigger, p.history_level) for p in eval_points)
    for trig in ("correction", "unprompted"):
        for hl in ("same_phase_dimension_side", "same_dimension_side", "same_dimension"):
            assert abs(c[(0, trig, hl)] - c[(1, trig, hl)]) <= 2, (trig, hl)
    sizes = Counter(a[p.user_id] for p in eval_points)
    assert abs(sizes[0] - sizes[1]) <= 4


def test_bad_index(eval_points):
    with pytest.raises(ValueError):
        shard(eval_points, 2, 2)
