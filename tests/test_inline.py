"""ours_conf_inline v3: every rule and condition of the chosen side is kept; a low cell is background, not an order."""
import json

from tre.builders import memory_wrap
from tre.builders.confidence_format import score, sequence, table_dim
from tre.builders.memory_wrap import InlineNoConf, InlineNoPhase, InlineNotes, OursConfInline
from tre.prefeval import units
from tre.prefeval.units import inline_units

IMPL = "action implementation"


def rec(i, side, rule, cond="", mid=None):
    return dict(time=f"2026-08-{i:02d}T10:00:00+00:00", turn_number=i, trigger="unprompted", side=side, object="code",
                evidence=f"quote {i}", condition=cond, id=mid or f"s#{i}", rule=rule)


def render(tmp_path, dim, recs):
    seq = sequence(recs)
    cell = {"phase": IMPL, "dimension": dim, "specific": False, "records": seq, "all_records": recs,
            "score": score(IMPL, dim, seq)}
    (tmp_path / "cells.json").write_text(json.dumps({"x.md": cell}))
    return cell["score"]["tier"], OursConfInline().render(tmp_path)


def test_all_rules_and_conditions_are_kept(tmp_path):
    side = "a named tool, skill or library"
    tier, (body, meta) = render(tmp_path, "Named tool or model", [
        rec(1, side, "Use uv.", "for Python"), rec(2, side, "Use pnpm.", mid="m"), rec(2, side, "Use biome.", mid="m"),
        rec(3, side, "use UV", "for python")])
    line = next(x for x in body.splitlines() if x.startswith("- **"))
    assert tier == "high" and meta["n_notes"] == 1 and "[confidence: high]" in line and "Said 3×" in line
    assert "use UV (when: for python); Use biome; Use pnpm." in line and "Use uv (" not in line


def test_low_cell_lists_every_side_and_orders_none(tmp_path):
    a, b = "tests before implementation", "in parallel"
    tier, (body, _) = render(tmp_path, "Ordering", [
        rec(1, a, "Write tests first."), rec(2, b, "Work in parallel.", "if independent"), rec(3, b, "Work in parallel."),
        rec(4, a, "Write tests first.")])
    line = next(x for x in body.splitlines() if x.startswith("- **"))
    assert tier == "low" and "**no settled side** [confidence: low]" in line
    assert line.index(f"{a}, said 2×") < line.index(f"{b}, said 2×") and "(when: if independent)" in line
    assert '"quote 4"' in line and '"quote 3"' in line
    assert len(inline_units(body)) == 1 and "confidence" not in inline_units(body)[0]


def test_low_cell_with_one_side_names_it(tmp_path):
    tier, (body, _) = render(tmp_path, "Autonomy", [rec(1, "proceed on its own", "Go ahead without asking.")])
    assert tier == "low" and "**proceed on its own** [confidence: low]. Go ahead without asking. Said 1×" in body


def _cells(tmp_path):
    a, b = "ask or leave it to the developer", "proceed on its own"
    out = {}
    for ph, dim, recs in (
            (IMPL, "Ordering", [rec(1, "tests before implementation", "Write tests first."), rec(2, "in parallel", "Go parallel."),
                                rec(3, "in parallel", "Go parallel."), rec(4, "tests before implementation", "Write tests first.")]),
            (IMPL, "Autonomy", [rec(5, a, "Ask before edits.")]), ("delivering", "Autonomy", [rec(6, b, "Push without asking.")]),
            ("general preference", "Amount of detail", [rec(7, "concise", "Keep replies short.")])):
        seq = sequence(recs)
        out[f"{ph}--{dim}"] = {"phase": ph, "dimension": dim, "specific": False, "records": seq, "all_records": recs,
                               "score": score(ph, dim, seq)}
    out["rules"] = {"phase": "delivering", "dimension": "Specific rule", "specific": True,
                    "records": [rec(8, "as stated", "Use tabs."), rec(9, "as stated", "No em dashes.")]}
    (tmp_path / "cells.json").write_text(json.dumps(out))
    return out


def test_no_confidence_takes_the_latest_side_and_never_says_how_sure(tmp_path):
    _cells(tmp_path)
    body = InlineNoConf().render(tmp_path)[0]
    assert "confidence" not in body and "how sure" not in body and "no settled side" not in body
    assert "**tests before implementation**. Write tests first. Said 2×" in body and "## delivering" in body


def test_no_phase_merges_a_dimension_and_rescores_it(tmp_path):
    _cells(tmp_path)
    body, meta = InlineNoPhase().render(tmp_path)
    assert meta["n_notes"] == 4 and "##" not in body and "When editing" not in body and body.count("- **Autonomy**") == 1
    cell = next(c for c in InlineNoPhase().cells(tmp_path) if c["dimension"] == "Autonomy")
    assert cell["score"]["n"] == 2 and cell["score"]["conf"] == round(table_dim()[("", "Autonomy", cell["score"]["side"])], 4)


def test_notes_hold_the_inline_lines_and_the_scorer_sees_index_or_note(tmp_path, monkeypatch):
    _cells(tmp_path)
    monkeypatch.setattr(memory_wrap, "build_cached", lambda b, p, h: (tmp_path, {}))
    out = tmp_path / "out"
    InlineNotes().build(None, None, out)
    full = inline_units(OursConfInline().render(tmp_path)[0])
    assert sorted(units.stored("inline_notes", out)) == sorted(full) and len(full) == 6
    assert any(u.startswith("At any point in the session: **Amount") for u in full)
    f = "action-implementation--autonomy.md"
    opened = []
    monkeypatch.setattr(units, "delivered_context", lambda *a, **k: opened)
    d = units.delivered("inline_notes", out, tmp_path, "m")
    assert d["n_pointers"] == 2 and len(d["units"]) == 3 and not any("Ask before edits" in u for u in d["units"])
    opened.append({"route": "opened file", "source": f"Read /x/projects/-app/memory/{f}", "text": "..."})
    d = units.delivered("inline_notes", out, tmp_path, "m")
    assert any("Ask before edits" in u for u in d["units"]) and not any("confidence" in u for u in d["units"])
