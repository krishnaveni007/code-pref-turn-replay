"""Phase 4 builders: leakage, gold-label isolation, cache keys, cc_native reconstruction."""

from __future__ import annotations

import json
import re
from pathlib import Path

import pytest

from tre.builders import base
from tre.builders.cc_native import CCNative, strip_read_prefixes
from tre.builders.ours import Ours
from tre.builders.ours_pool import OursPool
from tre.data import history_before


@pytest.fixture(scope="module")
def pilot(eval_points, statements, turns_by_user):
    pts = sorted((p for p in eval_points if p.user_id == "dspurkayastha"), key=lambda p: p.turn_time)
    return [(p, history_before(p, statements, turns_by_user[p.user_id])) for p in pts]


def test_ours_pool_memory_holds_nothing_from_or_after_the_point(pilot, statements, tmp_path, monkeypatch):
    monkeypatch.setattr(base, "CACHE", tmp_path)
    by_id = {s.statement_id: s for s in statements}
    for p, h in pilot:
        d, meta = base.build_cached(OursPool(), p, h)
        ids = meta["statement_ids"]
        assert p.statement_id not in ids
        assert all(by_id[i].time < p.turn_time for i in ids)
        text = "\n".join(f.read_text() for f in (d / "memory").glob("*.md"))
        for lab in p.labels.items:  # the tested evidence may appear only if an earlier statement said the same
            ev = " ".join(lab.evidence.split())
            if len(ev) >= 12 and ev in text:
                assert any(ev in " ".join(by_id[i].content.split()) or
                           any(ev == " ".join(x.evidence.split()) for x in by_id[i].labels.items) for i in ids), ev


def test_ours_variants_do_not_read_the_points_labels():
    for f in ("ours.py", "ours_pool.py", "ours_label.py", "memory_format.py"):
        src = (Path(__file__).parents[1] / "src/tre/builders" / f).read_text()
        assert not re.search(r"point\.(labels|content|manner|corrects|condition|history_level|next_user_message)",
                             src), f


def test_ours_sonnet_uses_only_messages_before_the_point(pilot, tmp_path, monkeypatch):
    """Uses the cached Sonnet labels (cache/ours_labels); skipped if a message would need a new aux call."""
    from tre.builders import ours_label

    monkeypatch.setattr(base, "CACHE", tmp_path)
    cache = ours_label.load_cache("dspurkayastha")
    for p, h in pilot:
        msgs = ours_label.messages(h.turns)
        if any(m.turn_id not in cache for m in msgs):
            pytest.skip("Sonnet label cache incomplete for the pilot")
        assert all(m.timestamp < p.turn_time.isoformat() for m in msgs)
        d, meta = base.build_cached(Ours(), p, h)
        assert meta["aux_cost_this_build_usd"] == 0 and meta["n_messages"] == len(msgs)
        assert (d / "memory" / "MEMORY.md").exists()


def test_cache_key_has_version_and_history_and_rebuild_hits(pilot, tmp_path, monkeypatch):
    monkeypatch.setattr(base, "CACHE", tmp_path)
    p, h = pilot[-1]
    d1, m1 = base.build_cached(OursPool(), p, h)
    d2, m2 = base.build_cached(OursPool(), p, h)
    assert (m1["cache"], m2["cache"], d1) == ("miss", "hit", d2)
    v2 = OursPool()
    v2.version = "2"
    assert base.cache_dir(v2, p, h)[0] != d1
    shorter = h.model_copy(update={"statements": h.statements[:-1]})
    assert base.cache_dir(OursPool(), p, shorter)[0] != d1
    meta = json.loads((d1 / "meta.json").read_text())
    assert meta["version"] == "1" and meta["history_key"] and meta["cutoff"] == p.turn_time.isoformat()


def test_cc_native_strips_read_prefixes_and_stays_before_t(eval_points, statements, turns_by_user):
    assert strip_read_prefixes("     1→# A\n     2→b → c\n") == "# A\nb → c\n"
    b = CCNative()
    for p in (p for p in eval_points if p.cc_native_covered):
        n = b.notes_at(p)
        assert len(n) >= 1 and (n.ts < __import__("pandas").Timestamp(p.turn_time)).all()


@pytest.mark.parametrize("variant", ["ours", "ours_pool"])
def test_ours_ignores_the_points_gold_labels(variant, pilot, tmp_path, monkeypatch):
    """Building with the point's own labels/statement replaced gives byte-identical memory."""
    from tre.builders import ours_label
    from tre.data.models import Label, Labels

    builder = Ours if variant == "ours" else OursPool
    p, h = pilot[len(pilot) // 2]
    cached = ours_label.load_cache(p.user_id)
    if variant == "ours" and any(m.turn_id not in cached for m in ours_label.messages(h.turns)):
        pytest.skip("Sonnet label cache incomplete")
    fake = p.model_copy(update={"labels": Labels(items=(Label(phase="delivering", object="code", dimension="Reuse",
                                                                    side="write it yourself"),)),
                                 "content": "x", "manner": "x"})
    monkeypatch.setattr(base, "CACHE", tmp_path / "a")
    d1, _ = base.build_cached(builder(), p, h)
    monkeypatch.setattr(base, "CACHE", tmp_path / "b")
    d2, _ = base.build_cached(builder(), fake, h)
    read = lambda d: {f.name: f.read_text() for f in (d / "memory").glob("*")}  # noqa: E731
    assert read(d1) == read(d2)
