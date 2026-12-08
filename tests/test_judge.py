"""Phase 5 judge: evidence extraction, output validation, rewards, trial metrics (no model calls)."""

from __future__ import annotations

import pytest

from tre.judge import evidence
from tre.judge.judge import build_prompt, rewards, trial_metrics, validate


def _e(t, blocks, **kw):
    return {"type": t, "message": {"content": blocks}, **kw}


ENTRIES = [
    _e("assistant", [{"type": "text", "text": "I'll fix both at once."}]),
    _e("assistant", [{"type": "tool_use", "id": "1", "name": "Edit",
                      "input": {"file_path": "a.py", "old_string": "x", "new_string": "y"}}]),
    _e("user", [{"type": "tool_result", "tool_use_id": "1", "content": "boom", "is_error": True}]),
    _e("assistant", [{"type": "tool_use", "id": "2", "name": "Bash", "input": {"command": "pytest -q"}}],
       isSidechain=True),
    _e("assistant", [{"type": "text", "text": "Done: both fixed."}]),
]


def test_turn_keeps_main_chain_and_final_reply():
    ev = evidence.turn(ENTRIES)
    assert ev["final_reply"] == "Done: both fixed."
    assert ev["n_tool_calls"] == 1 and ev["n_tool_errors"] == 1
    assert "Edit a.py" in ev["actions"] and "pytest" not in ev["actions"]  # sidechain excluded


def test_prompt_has_no_condition_and_validate_rules():
    p = {"trigger": "correction", "content": "one edit at a time please", "manner": "one at a time",
         "corrects": "many fixes at once", "labels": "[{'phase': 'action implementation', 'object': 'work', "
         "'dimension': 'Ordering', 'side': 'one at a time', 'evidence': 'one edit at a time'}]",
         "condition_name": "ours"}
    pr = build_prompt(p, evidence.turn(ENTRIES) | {"diff": ""}, "fix the page", "")
    assert "Ordering = one at a time" in pr and "ours" not in pr.lower().split("developer's preference")[0]
    assert "condition_name" not in pr
    ok = validate({"adheres": 0.5, "pushback_likely": 1, "over_applied": 0, "exercised": 1}, True)
    assert ok["adheres"] == 0.5
    assert validate({"adheres": 1, "pushback_likely": 1, "over_applied": 0, "exercised": 1}, False)[
        "pushback_likely"] is None
    for bad in ({"adheres": 0.7, "pushback_likely": 0, "over_applied": 0, "exercised": 1},
                {"adheres": 1, "pushback_likely": 2, "over_applied": 0, "exercised": 1},
                {"adheres": None, "pushback_likely": 1, "over_applied": 0, "exercised": 1}):
        with pytest.raises(ValueError):
            validate(bad, True)
    # v2: a turn that never reached the preference's situation has no adheres score (n/a), whatever the judge wrote
    assert validate({"adheres": 0.5, "pushback_likely": 1, "over_applied": 0, "exercised": 0}, True)["adheres"] is None


def test_rewards_and_trial_metrics():
    rw = rewards({"judgment": {"adheres": 1, "pushback_likely": None, "over_applied": 0, "exercised": 1}},
                 {"memory_loaded": 1, "memory_notes_opened": 2, "n_revisions": 3})
    assert rw["reward"] == 1.0 and rw["pushback_likely"] == -1 and rw["n_revisions"] == 3
    na = rewards({"judgment": {"adheres": None, "pushback_likely": 1, "over_applied": 0, "exercised": 0}},
                 {"memory_loaded": 1, "memory_notes_opened": 0, "n_revisions": 0})
    assert na["reward"] == -1 and na["adheres"] == -1  # n/a -> blank in the ledger
    assert all(isinstance(v, int | float) for v in rw.values())
    assert trial_metrics({"condition": "none"})["memory_loaded"] == 0
    assert trial_metrics({"condition": "pskills_skill", "files_read": {"skills": []}})["memory_loaded"] == 0
    tl = trial_metrics({"condition": "tellonce_select", "condition_meta": {"injected_chars": 10}})
    assert tl["memory_loaded"] == 1
    tm = trial_metrics({"condition": "liveasset", "test_time_aux": {
        "context_injected": 1, "hook_unavailable": 1, "revisions_requested": 2}})  # a later failed check
    assert tm == {"memory_loaded": 1, "memory_notes_opened": 0, "n_revisions": 2}
    assert trial_metrics({"condition": "liveasset", "test_time_aux": {"context_injected": 0}})["memory_loaded"] == 0


def test_correction_with_null_pushback_is_na():
    from tre.judge.judge import validate
    d = validate({"exercised": 1, "adheres": 1, "pushback_likely": None, "over_applied": 0}, correction=True)
    assert d["pushback_likely"] is None
    import pytest
    with pytest.raises(ValueError):
        validate({"exercised": 1, "adheres": 1, "pushback_likely": 2, "over_applied": 0}, correction=True)
