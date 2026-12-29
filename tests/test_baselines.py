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


def test_pskills_prompt_holds_only_earlier_messages_and_skill_is_the_refiners(pilot, tmp_path, monkeypatch):
    if not pskills.PROMPT.exists():
        pytest.skip("paper prompt not fetched yet: the first pskills_skill build fetches it")
    monkeypatch.setattr(base, "CACHE", tmp_path)
    seen: list[str] = []
    reply = ("---\nname: other-name\ndescription: other\n---\n\n# Prefs\n\n## Scope\n\n- adapts behavior only\n\n"
             "## Communication\n\n- Be brief.\n\n## Work Style\n\n- Delegate to Opus agents.\n\n"
             "## Representative examples\n\n- \"ok go ahead\"\n")

    def fake(prompt, **_):
        seen.append(prompt)
        return ("Sorry, no." if len(seen) == 1 else f"```markdown\n{reply}```"), Usage(cost_usd=1.0)

    monkeypatch.setattr(pskills, "call_text", fake)
    for p, h in pilot[-2:]:
        d, meta = base.build_cached(pskills.PSkills(), p, h)
        prompt = seen[-1]
        assert len(prompt) <= pskills.CHAR_BUDGET
        assert not [t for t in h.turns if t.timestamp >= p.turn_time]
        for m in (p.user_message, p.next_user_message):  # the point's own message and the one after it
            m = " ".join((m or "").split())[:80]
            if len(m) >= 40:
                assert m not in " ".join(prompt.split())
        # the paper's prompt, unchanged around the three filled-in parts
        for part in re.split(r"\{\w+\}", pskills.template()):
            assert part in prompt
        assert "{bootstrap_skill}" not in prompt and "{session_block}" not in prompt
        skill = (d / "skills" / pskills.SKILL_NAME / "SKILL.md").read_text()
        assert skill.startswith(pskills.front_matter()) and "other-name" not in skill
        assert "- Be brief." in skill and '- "ok go ahead"' in skill
        assert "Opus" not in skill and "## Work Style" not in skill  # model lines go, and the section left empty
        assert meta["n_rules"] == 1 and meta["n_dropped_rules"] == 1
    assert len(seen) == 3  # the first reply was not a SKILL.md: asked again


def test_pskills_fetch_refuses_a_different_prompt(tmp_path, monkeypatch):
    from tre.builders import pskills_prompt

    monkeypatch.setattr(pskills_prompt, "extract", lambda pdf: "another prompt\n")
    with pytest.raises(RuntimeError, match="expected"):
        pskills_prompt.fetch(tmp_path / "p.md", b"")
    assert not list(tmp_path.iterdir())


def test_pskills_example_pool_skips_text_the_developer_did_not_type():
    from tre.builders.ours_label import Message

    machine = ["This session is being continued from a previous conversation that ran out of context.",
               "/review Verify the latest fix. Blocking issues only.", "## Verification After changes: run the tests",
               "Then ## Verification: read the transcript", "You are a code reviewer. Review the changes.",
               "In /Users/someone/code/app, inspect the store. Do not edit files.",
               "<command-name>x</command-name> yes",
               "Continue task #12: the gate was running, commit the result", "yes, see ```make test``` please"]
    typed = ["no, revert that and only fix the color", "ok go ahead and commit it",
             "in the app, use a simpler approach"]
    msgs = [Message(f"s{i}#1", f"s{i}", f"2026-01-{i + 1:02d}", t, "") for i, t in enumerate(machine + typed)]
    msgs.append(Message("s99#1", "s99", "2026-02-01", typed[0].upper(), ""))  # same text again
    pool = pskills.example_pool(msgs, pskills._rules())
    assert sorted(m.text.lower() for m in pool) == sorted(typed)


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
        model, unavailable = "claude-sonnet-5-5", None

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
