"""Phase 4b baselines: leakage and validation rules, with the aux model stubbed (no model calls)."""

from __future__ import annotations

import hashlib
import json
import os
import re
import tempfile
from pathlib import Path

import pytest

from tre.aux import Usage
from tre.builders import base, pskills
from tre.data import history_before

# Mem0 reads both at import: telemetry left on phones home and locks one store shared by all instances
os.environ["MEM0_TELEMETRY"] = "False"
os.environ.setdefault("MEM0_DIR", tempfile.mkdtemp(prefix="tre_mem0_test_"))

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
        assert all(when < h.cutoff for _, when, _ in ex)
        ex = [(mid, msgs) for mid, _, msgs in ex]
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


def _mem0_build(monkeypatch, root, today: str, barrier=None) -> dict:
    """Build two synthetic users at once with a stub model that records the prompt's dates. Returns, per user, the
    prompts sent and the stored (memory, created_at) rows."""
    import sqlite3
    import types
    from concurrent.futures import ThreadPoolExecutor
    from datetime import UTC, datetime, timedelta

    import mem0.configs.prompts as mp
    from mem0.utils.factory import EmbedderFactory
    from mem0.vector_stores.qdrant import Qdrant

    from tre.builders import mem0 as tm
    from tre.data.models import History, Turn

    class Today(datetime):
        @classmethod
        def now(cls, tz=None):
            return datetime.fromisoformat(today).replace(tzinfo=tz)

    def vec(text):
        d = hashlib.sha256(text.encode()).digest()
        return [(d[i % 32] + 1) / 256 for i in range(384)]

    embedder = types.SimpleNamespace(embed=lambda t, *_: vec(t), embed_batch=lambda ts, *_: [vec(t) for t in ts],
                                     config=types.SimpleNamespace(embedding_dims=384))
    monkeypatch.setattr(mp, "datetime", Today)
    monkeypatch.setattr(EmbedderFactory, "create", staticmethod(lambda *a, **k: embedder))
    monkeypatch.setattr(Qdrant, "_get_bm25_encoder", lambda self: None)  # would download a model
    monkeypatch.setattr(tm, "LEARN", root / "learn")
    prompts: dict[str, list[str]] = {"a": [], "b": []}

    class Stub:
        def __init__(self, *a, **k):
            pass

        def call(self, prompt, tag):
            prompt = prompt.rsplit("\n\nINPUT:\n", 1)[1]  # Mem0's system prompt has the same headings in its examples
            new = prompt.split("## New Messages")[1].split("## Observation Date")[0]
            user = "a" if "from user a" in new else "b"
            prompts[user].append(prompt)
            if barrier:
                barrier.wait(timeout=30)  # both users are inside an add at the same time
            obs = re.search(r"## Observation Date\n(\S+)", prompt).group(1)
            cur = re.search(r"## Current Date\n(\S+)", prompt).group(1)
            return json.dumps({"memory": [{"text": f"note {len(prompts[user])} observed {obs} current {cur}"}]})

        def report(self):
            return {}

    monkeypatch.setattr(tm, "CachedTransport", Stub)

    def one(user, start):
        turns = tuple(Turn(user_id=user, session_id=f"s{user}", turn_number=i, role="user",
                           timestamp=start + timedelta(days=i),
                           text=f"message {i} from user {user}: we did it yesterday")
                      for i in range(3))
        cut = start + timedelta(days=9)
        h = History(point_id="p", statement_id=1, user_id=user, cutoff=cut, statements=(), turns=turns)
        out = root / f"out_{user}"
        out.mkdir(parents=True)
        meta = tm.Mem0().build(types.SimpleNamespace(user_id=user, turn_time=cut, run_key=user), h, out)
        assert meta["n_exchanges"] == 3 and meta["n_add_errors_this_build"] == 0, meta
        with sqlite3.connect(out / "store" / "history.db") as c:
            return c.execute("select new_memory, created_at from history order by created_at").fetchall()

    with ThreadPoolExecutor(2) as ex:
        # user b's messages are late in the UTC-5 evening: the UTC day is the next one
        late = datetime.fromisoformat("2026-02-10T22:30:00-05:00")
        fa, fb = ex.submit(one, "a", datetime(2026, 5, 1, 12, tzinfo=UTC)), ex.submit(one, "b", late)
        rows = {"a": fa.result(), "b": fb.result()}
    return {"prompts": prompts, "rows": rows}


def test_mem0_dates_each_memory_by_its_exchange_and_never_mixes_parallel_users(tmp_path, monkeypatch):
    import threading

    pytest.importorskip("mem0")
    got = _mem0_build(monkeypatch, tmp_path, "2026-12-28", threading.Barrier(2))["rows"]
    for user, days in (("a", ["2026-05-01", "2026-05-02", "2026-05-03"]),
                       ("b", ["2026-02-11", "2026-02-12", "2026-02-13"])):
        assert [m for m, _ in got[user]] == [f"note {i} observed {d} current {d}" for i, d in enumerate(days, 1)]
        assert [c[:10] for _, c in got[user]] == days


def test_mem0_prompts_do_not_depend_on_the_day_of_the_build(tmp_path, monkeypatch):
    pytest.importorskip("mem0")
    one = _mem0_build(monkeypatch, tmp_path / "1", "2026-12-28")
    two = _mem0_build(monkeypatch, tmp_path / "2", "2027-01-15")
    assert one == two
    assert [len(one["prompts"][u]) for u in "ab"] == [3, 3]
