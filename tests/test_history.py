"""history_before: the leakage guarantee holds on real data and fails on deliberately leaky histories."""

from __future__ import annotations

from datetime import timedelta

import pytest

from tre.data import LeakageError, Turn, check_no_leak, history_before


def _point(eval_points, trigger: str, user: str = "dspurkayastha"):
    return next(
        p
        for p in sorted(eval_points, key=lambda p: p.turn_time)
        if p.user_id == user and p.trigger == trigger and p.replay_turn > 0
    )


def test_real_histories_pass(eval_points, statements, turns_by_user):
    for p in eval_points:
        h = history_before(p, statements, turns_by_user.get(p.user_id, []))  # raises on leakage
        assert all(s.time < p.turn_time for s in h.statements)
        assert all(t.timestamp < p.turn_time for t in h.turns)
        assert p.statement_id not in {s.statement_id for s in h.statements}


def test_same_session_turns_before_replay_are_included(eval_points, statements, turns_by_user):
    for trig in ("correction", "unprompted"):
        p = _point(eval_points, trig)
        h = history_before(p, statements, turns_by_user[p.user_id])
        own = [t for t in h.turns if t.session_id == p.session_id]
        assert own, f"{p.run_key}: no same-session turns before the replay turn"
        assert own[-1].timestamp < p.turn_time
        assert h.turns[-1].session_id == p.session_id  # the latest history turn is from the point's session


def test_own_statement_is_excluded_even_if_offered(eval_points, statements, turns_by_user):
    for trig in ("correction", "unprompted"):
        p = _point(eval_points, trig)
        own = [s for s in statements if s.statement_id == p.statement_id]
        assert own and own[0].time >= p.turn_time
        h = history_before(p, statements, turns_by_user[p.user_id])
        assert p.statement_id not in {s.statement_id for s in h.statements}


@pytest.mark.parametrize(
    "kind", ["statement_at_cutoff", "own_statement", "turn_after_cutoff", "replay_text", "other_user"]
)
def test_leaky_history_fails(kind, eval_points, statements, turns_by_user):
    p = _point(eval_points, "unprompted")
    h = history_before(p, statements, turns_by_user[p.user_id])
    own = next(s for s in statements if s.statement_id == p.statement_id)
    t0 = h.turns[-1]
    if kind == "statement_at_cutoff":
        bad = h.model_copy(
            update={"statements": (*h.statements, h.statements[-1].model_copy(update={"time": p.turn_time}))}
        )
    elif kind == "own_statement":
        bad = h.model_copy(update={"statements": (*h.statements, own)})
    elif kind == "turn_after_cutoff":
        bad = h.model_copy(
            update={"turns": (*h.turns, t0.model_copy(update={"timestamp": p.turn_time + timedelta(seconds=1)}))}
        )
    elif kind == "replay_text":
        leak = Turn(
            user_id=p.user_id,
            session_id=p.session_id,
            turn_number=0,
            role="user",
            timestamp=p.turn_time - timedelta(minutes=1),
            text=p.user_message,
        )
        bad = h.model_copy(update={"turns": (*h.turns, leak)})
    else:
        bad = h.model_copy(update={"turns": (*h.turns, t0.model_copy(update={"user_id": "someone-else"}))})
    with pytest.raises(LeakageError):
        check_no_leak(p, bad)


def test_pending_retry_is_not_history(points, statements, turns_by_user):
    """6a706fa3::t10: the user sent the same preference twice in the 33 s before the replay message, with no reply in
    between. Those attempts belong to the replay turn and must not reach memory."""
    p = next(p for p in points if p.point_id.startswith("swechat::6a706fa3") and p.replay_turn == 10)
    assert not p.in_eval_set  # excluded at Gate 1; the history rule still has to hold
    h = history_before(p, statements, turns_by_user[p.user_id])
    last_reply = max(t.timestamp for t in h.turns if t.session_id == p.session_id and t.role == "assistant")
    assert not [t for t in h.turns if t.session_id == p.session_id and t.role == "user" and t.timestamp > last_reply]
