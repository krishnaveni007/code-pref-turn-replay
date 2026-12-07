"""Phase 4b baselines: leakage and validation rules, with the aux model stubbed (no model calls)."""

from __future__ import annotations

import json
import re
from pathlib import Path

import pytest

from tre.aux import Usage
from tre.builders import base, pskills
from tre.data import history_before

SRC = Path(__file__).parents[1] / "src/tre/builders"


@pytest.fixture(scope="module")
def pilot(eval_points, statements, turns_by_user):
    pts = sorted((p for p in eval_points if p.user_id == "dspurkayastha"), key=lambda p: p.turn_time)
    return [(p, history_before(p, statements, turns_by_user[p.user_id])) for p in pts]


POINT_TEXT = re.compile(r"point\.(labels|content|manner|corrects|condition|history_level|next_user_message|"
                        r"user_message|replay_message)")


def test_baselines_do_not_read_the_points_labels_or_text():
    """Builders (learning) never touch the point's text or labels; only prepare_trial (test time) reads the replay
    message, as the method's hook would."""
    import inspect

    from tre.builders import liveasset, mem0, tellonce

    assert not POINT_TEXT.search((SRC / "pskills.py").read_text())
    for cls in (tellonce.TellOnce, liveasset.LiveAsset, mem0.Mem0, tellonce.Learner, liveasset.Learner):
        assert not POINT_TEXT.search(inspect.getsource(cls)), cls
    for fn in (liveasset.traces, mem0.exchanges, tellonce._session_openers):
        assert not POINT_TEXT.search(inspect.getsource(fn)), fn


def _flat(x) -> str:
    return " ".join(json.dumps(x, ensure_ascii=False).split())


def test_liveasset_and_mem0_inputs_hold_only_earlier_material(pilot):
    from tre.builders import liveasset, mem0

    for p, h in (pilot[0], pilot[-1]):
        texts = {" ".join(t.text.split()) for t in h.turns}
        tr = liveasset.traces(h)
        assert set(tr) <= {t.session_id for t in h.turns}
        for rows in tr.values():
            for r in rows:
                if r["role"] != "tool":
                    assert " ".join(r["content"].split()) in texts
        tl = liveasset._tools(p.user_id)
        tl = tl[tl.session_id.isin(tr)]
        n_tool_rows = sum(r["role"] == "tool" for rows in tr.values() for r in rows)
        assert n_tool_rows == int((tl.ts_bound < h.cutoff).sum())  # exactly the calls before the cutoff
        if p is pilot[-1][0]:
            assert (tl.ts_bound >= h.cutoff).any()  # the point's own session has later calls: the filter matters
        ex = mem0.exchanges(h)
        flat_tr, flat_ex = _flat(tr), _flat(ex)
        for m in (p.user_message, p.next_user_message):
            m = " ".join((m or "").split())[:80]
            if len(m) >= 40:
                assert m not in flat_tr and m not in flat_ex


def test_pskills_prompt_holds_only_earlier_messages_and_rules_need_two_sessions(pilot, tmp_path, monkeypatch):
    monkeypatch.setattr(base, "CACHE", tmp_path)
    seen: list[str] = []

    def fake(prompt, system=""):
        seen.append(prompt)
        ids = re.findall(r"^\[(m\d+)\]", prompt, re.M)
        return {"scope": "s", "rules": [
            {"section": "communication", "rule": "two sessions", "evidence": [ids[0], ids[-1]]},
            {"section": "communication", "rule": "one message", "evidence": [ids[0]]},
            {"section": "work_style", "rule": "invented id", "evidence": ["m999999", "m999998"]},
            {"section": "nope", "rule": "bad section", "evidence": [ids[0], ids[-1]]}]}, Usage()

    monkeypatch.setattr(pskills, "call_json", fake)
    for p, h in pilot[-2:]:
        d, meta = base.build_cached(pskills.PSkills(), p, h)
        prompt = seen[-1]
        assert len(prompt) <= pskills.CHAR_BUDGET
        later = [t for t in h.turns if t.timestamp >= p.turn_time]
        assert not later
        for m in (p.user_message, p.next_user_message):  # the point's own message and the one after it
            m = " ".join((m or "").split())[:80]
            if len(m) >= 40:
                assert m not in " ".join(prompt.split())
        skill = (d / "skills" / pskills.SKILL_NAME / "SKILL.md").read_text()
        assert "two sessions" in skill
        assert "one message" not in skill and "invented id" not in skill and "bad section" not in skill
        assert meta["n_rules"] == 1 and meta["n_dropped_rules"] == 3
        detail = json.loads((d / "build_detail.json").read_text())
        ts = {t.session_id for t in h.turns}
        assert all(tid.split("#")[0] in ts for tid in detail["message_ids"].values())
