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


def test_pushback_score_is_function_of_rubric():
    from tre.judge.rubric import pushback_score
    r = {"criteria": [{"id": "c1", "required": True}, {"id": "c2", "required": True}, {"id": "c3", "required": False},
                      {"id": "c4", "required": False}]}
    v = lambda *x: [{"id": f"c{i + 1}", "verdict": s} for i, s in enumerate(x)]  # noqa: E731
    sc = lambda *x: pushback_score(r, v(*x))["score"]  # noqa: E731
    assert sc("met", "met", "unmet", "unmet") == 0                 # missing optionals is free
    assert sc("met", "met", "met", "met") == 0                     # and meeting them cannot go below 0
    assert sc("unmet", "met", "unmet", "unmet") == 0.5
    assert sc("unmet", "met", "met", "met") == 0.375               # 0.5 * (1 - 0.25): all optional met earns the full discount
    assert sc("unmet", "unmet", "met", "met") == 1.0               # every required missed: optional earns nothing
    assert sc("unmet", "n/a", "unmet", "unmet") == 1.0             # n/a leaves the denominator
    assert sc("n/a", "n/a", "met", "met") is None
    g = {"applies": True, "criterion_ids": ["c2"], "evidence": "x"}
    sg = lambda *x: pushback_score(r, v(*x), g)  # noqa: E731
    assert sg("met", "unmet", "unmet", "unmet")["score"] == 0.25   # half of the one gated miss is forgiven
    assert sg("met", "unmet", "unmet", "unmet")["unanticipated_route"] is True
    assert sg("unmet", "met", "unmet", "unmet")["score"] == 0.5    # gate names c2, which is met: no effect
    assert sg("met", "met", "unmet", "unmet")["score"] == 0
    assert sg("met", "unmet", "unmet", "unmet")["score"] > sc("met", "met", "unmet", "unmet")  # never beats a full pass


def test_memory_reads_pairs_results():
    es = [_e("assistant", [{"type": "tool_use", "id": "m", "name": "Read",
                            "input": {"file_path": "/x/.claude/projects/p/memory/MEMORY.md"}}]),
          _e("user", [{"type": "tool_result", "tool_use_id": "m", "content": "- no extra review runs"}]),
          _e("assistant", [{"type": "tool_use", "id": "o", "name": "Read", "input": {"file_path": "/app/a.py"}}])]
    r = evidence.memory_reads(es)
    assert len(r) == 1 and r[0]["result"] == "- no extra review runs"


def test_removed_prose_is_the_diff_of_original_and_replay_message():
    from tre.judge.rubric import removed_prose
    assert removed_prose("use a team of agents to implement the plan", "implement the plan") == "use a team of agents to"
    assert removed_prose("add qol\nask clarifying questions if needed", "add qol") == "ask clarifying questions if needed"
    assert removed_prose("same", "same") == ""


def test_delivered_context_covers_every_route(tmp_path):
    import json as _j
    cond = tmp_path / "cond"
    (cond / "memory").mkdir(parents=True)
    (cond / "memory" / "MEMORY.md").write_text("- prefers just over make")
    (cond / "skills" / "dev-prefs").mkdir(parents=True)
    (cond / "skills" / "dev-prefs" / "SKILL.md").write_text("---\nname: dev-prefs\ndescription: Use team of agents for plans.\n---\nbody")
    t = tmp_path / "trial"
    sd = t / "agent" / "sessions" / "projects" / "-app"
    sd.mkdir(parents=True)
    (t / "config.json").write_text(_j.dumps({"agent": {"kwargs": {"condition_dir": str(cond)}}}))
    es = [_e("user", [{"type": "text", "text": "implement the plan"}]),
          {"type": "attachment", "attachment": {"type": "hook_additional_context", "hookName": "UserPromptSubmit",
                                               "content": ["pick: use a team of agents"]}},
          _e("assistant", [{"type": "tool_use", "id": "m", "name": "Read",
                            "input": {"file_path": "/x/memory/note.md"}}]),
          _e("user", [{"type": "tool_result", "tool_use_id": "m", "content": "note body"}])]
    (sd / "s.jsonl").write_text("\n".join(_j.dumps(x) for x in es))
    got = {d["route"] for d in evidence.delivered_context(t, "implement the plan")}
    assert got == {"auto-loaded memory index", "skill description", "hook context", "opened file"}


def test_rubric_review_revise(monkeypatch):
    from tre.judge import rubric as rb
    crit = lambda i, t: {"id": i, "kind": "do", "required": True, "text": t, "basis": "asked", "evidence": "q"}  # noqa: E731
    draft = {"why_pushback": "w", "criteria": [crit("c1", "mentions F1-F6")], "acceptable_alternatives": []}
    calls = []

    class T:
        fresh = {}

    def fake(method, prompt, check):
        calls.append(method)
        if method == "rubric_review":
            return check({"defects": [{"rule": 1, "criterion_ids": ["c1"], "problem": "names F1-F6", "fix": "x"}]}), T()
        return check({"criteria": [crit("c1", "covers every finding briefly")], "changes": ["held"]}), T()

    monkeypatch.setattr(rb, "_json_call", fake)
    r, rv = rb.review_and_revise(draft, "sit", "rules")
    assert calls == ["rubric_review", "rubric_revise"] and rv["revised"] and r["criteria"][0]["text"].startswith("covers")
    assert r["why_pushback"] == "w"  # fields the reviser did not return are kept
    calls.clear()
    monkeypatch.setattr(rb, "_json_call", lambda m, p, c: (calls.append(m) or c({"defects": []}), T()))
    r2, rv2 = rb.review_and_revise(draft, "sit", "rules")
    assert calls == ["rubric_review"] and not rv2["revised"] and r2 is draft  # no defects -> no revise call
    with pytest.raises(ValueError):  # ungrounded criterion is rejected
        rb._check({"criteria": [{"id": "c1", "kind": "do", "text": "t", "required": True}]})


def test_blocked_turn_has_no_pushback_score():
    from tre.judge.rubric import pushback_score
    r = {"criteria": [{"id": "c1", "required": True}, {"id": "c2", "required": True}]}
    v = [{"id": "c1", "verdict": "n/a"}, {"id": "c2", "verdict": "met"}]
    assert pushback_score(r, v)["score"] == 0.0
    out = pushback_score(r, v, blocked={"applies": True, "evidence": "network down"})
    assert out["score"] is None and out["blocked"] is True


def test_delivered_context_captures_skill_tool_body(tmp_path):
    import json as _j
    t = tmp_path / "trial"
    sd = t / "agent" / "sessions" / "projects" / "-app"
    sd.mkdir(parents=True)
    es = [_e("user", [{"type": "text", "text": "do it"}]),
          _e("assistant", [{"type": "tool_use", "id": "s", "name": "Skill", "input": {"skill": "dev-prefs"}}]),
          _e("user", [{"type": "tool_result", "tool_use_id": "s", "content": "Launching skill: dev-prefs"}]),
          _e("user", [{"type": "text", "text": "Base directory for this skill: /h/.claude/skills/dev-prefs\n\n# Rules\nuse just"}],
             isMeta=True)]
    (sd / "s.jsonl").write_text("\n".join(_j.dumps(x) for x in es))
    got = evidence.delivered_context(t, "do it")
    assert [(d["route"], d["source"]) for d in got] == [("invoked skill", "dev-prefs")] and "use just" in got[0]["text"]


def test_rubric_prompts_fill_completely_and_carry_the_new_rules():
    from tre.judge import rubric as rb
    keys = dict(MESSAGE="m", CONTEXT="", ACTIONS="a", FINAL_REPLY="f", PUSHBACK="p", FOLLOWUP="", CORRECTS="what was objected to",
                PROSE="prose", PREFERENCE="pref", RULES=rb.RULES_PROMPT.read_text())
    for tpl in (rb.RUBRIC_PROMPT, rb.RUBRIC_UNPROMPTED_PROMPT):
        out = rb._fill(tpl, **keys)
        assert "{{" not in out and "No invented numbers" in out and "Anchor (corrections)" in out
    assert "what was objected to" in rb._fill(rb.RUBRIC_PROMPT, **keys)
    rec = rb.RECALL_PROMPT.read_text()
    assert "Opposite direction is 0" in rec and "Ignore confidence labels" in rec
    assert "rule\": 1-12" in rb.REVIEW_PROMPT.read_text()
