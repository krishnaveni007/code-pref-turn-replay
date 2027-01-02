"""StickyPref-memory-note: the index says when, never what; notes keep every rule; the scorer sees only opened notes."""
import json

import pytest

from tre.builders import memory_wrap
from tre.builders.confidence_format import score, sequence
from tre.builders.memory_format import PHASES
from tre.builders.memory_note import (
    CLASH,
    NO_CLASH,
    SIDES,
    TIERS,
    TRIGGERS,
    UNSETTLED,
    StickyPrefMemoryNote,
    render_notes,
    trigger,
)
from tre.prefeval import units

ASK, GO = "ask or leave it to the developer", "proceed on its own"
IMPL = "action implementation"


def rec(i, side, rule, cond="", obj="code"):
    return dict(time=f"2026-08-{i:02d}T10:00:00+00:00", turn_number=i, trigger="unprompted", side=side, object=obj,
                evidence=f"quote {i}", condition=cond, id=f"s#{i}", rule=rule)


def cell(phase, dim, recs, tier=None):
    seq = sequence(recs)
    sc = score(phase, dim, seq)
    return {"phase": phase, "dimension": dim, "specific": False, "records": seq, "all_records": recs,
            "score": {**sc, "tier": tier or sc["tier"]}}


def rules(phase, recs):
    return {"phase": phase, "dimension": "Specific rule", "specific": True, "records": recs}


CELLS = [
    cell(IMPL, "Autonomy", [rec(1, ASK, "Ask before edits.", "on main")], "high"),
    cell("delivering", "Autonomy", [rec(2, GO, "Push without asking.")], "medium"),
    cell(IMPL, "Amount of detail", [rec(3, "concise", "Keep comments short.")], "high"),
    cell("general preference", "Amount of detail", [rec(4, "concise", "Keep replies short.")], "high"),
    rules("delivering", [rec(5, "as stated", "Use tabs."), rec(6, "as stated", "No em dashes.")]),
    rules("general preference", [rec(7, "as stated", "Say hello.")])]


def test_index_says_when_and_never_what():
    index, notes = render_notes(CELLS)
    lines = [x for x in index.splitlines() if x.startswith("- [")]
    assert lines[0].startswith("- [Rules that always apply](always-rules.md) — ") and len(lines) == len(notes) == 4
    assert not any(do in index for do, _ in SIDES.values()) and not any(s in index for s in SIDES)
    assert "- No em dashes\n- Use tabs\n" in notes["code-rules.md"] and "Say hello" not in notes["code-rules.md"]


def test_sections_merge_by_side_and_confidence_and_say_if_they_clash():
    _, notes = render_notes(CELLS)
    auto, detail = notes["autonomy.md"], notes["amount-of-detail.md"]
    assert CLASH in auto and auto.count("\n## ") == 2 and "- Ask before edits (when: on main)" in auto
    assert f"**{SIDES[ASK][0]}** {TIERS['high']}\nDone when: {SIDES[ASK][1]}" in auto and TIERS["medium"] in auto
    assert detail.count("\n## ") == 1 and CLASH not in detail
    assert "Keep comments short" in detail and "Keep replies short" in detail
    look = [rec(1, "inspect only, no changes", "Only look.")]
    small = [rec(2, "minimal, only what was asked", "Small diffs.")]
    _, notes = render_notes([cell("information analysis", "Scope of changes", look, "high"),
                             cell(IMPL, "Scope of changes", small, "high")])
    assert NO_CLASH in notes["scope-of-changes.md"]


def test_low_confidence_with_two_sides_prefers_none():
    both = [rec(1, GO, "Go ahead."), rec(2, ASK, "Ask me.")]
    note = render_notes([cell(IMPL, "Autonomy", both, "low")])[1]["autonomy.md"]
    at = [note.index(x) for x in (f"**Sometimes: {SIDES[ASK][0]}**", f"**Sometimes: {SIDES[GO][0]}**", UNSETTLED)]
    assert at == sorted(at)
    assert "Done when" not in note


def test_every_phase_has_a_trigger_and_empty_memory_is_valid():
    assert all(trigger(d, p) for d in TRIGGERS for p in PHASES)
    index, notes = render_notes([])
    assert notes == {} and "(no preferences recorded yet)" in index


def test_wording_covers_every_side_of_the_codebook():
    from tre.builders.memory_format import _codebook
    try:
        dims, sides = _codebook()
    except FileNotFoundError:
        pytest.skip("needs the pool")
    assert set(dims) - {"Specific rule"} == set(TRIGGERS)
    assert {s for d, t in sides.items() for s in t if d != "Specific rule" and s != "other"} <= set(SIDES)


def test_scorer_counts_only_opened_notes(tmp_path, monkeypatch):
    (tmp_path / "cells.json").write_text(json.dumps({str(i): c for i, c in enumerate(CELLS)}))
    monkeypatch.setattr(memory_wrap, "build_cached", lambda b, p, h: (tmp_path, {}))
    out, cond = tmp_path / "out", "stickypref_memory_note"
    assert StickyPrefMemoryNote().build(None, None, out)["n_notes"] == 4
    full = units.stored(cond, out)
    assert len(full) == 6 and not any("Done when" in u or "by default" in u for u in full)  # blind to our confidence
    opened = []
    monkeypatch.setattr(units, "delivered_context", lambda *a, **k: opened)
    assert units.delivered(cond, out, tmp_path, "m") == {"units": [], "n_pointers": 4, "chars": 0}
    mem = "/logs/agent/sessions/projects/-app/memory"
    opened.append({"route": "opened file", "source": f"Read {mem}/code-rules.md", "text": "..."})
    opened.append({"route": "opened file", "source": f"Bash cd {mem} && for f in autonomy; do cat $f.md; done",
                   "text": (out / "memory" / "autonomy.md").read_text()})
    d = units.delivered(cond, out, tmp_path, "m")
    assert d["n_pointers"] == 2 and len(d["units"]) == 4 and any("Ask before edits" in u for u in d["units"])
