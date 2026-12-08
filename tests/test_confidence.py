"""ours_conf: confidence tiers (docs/OURS_CONF.md). Synthetic records; the Sonnet-label path is the one `ours` uses."""

from __future__ import annotations

import re
from pathlib import Path

import pytest

from tre.builders import confidence_format as cf

IMPL, DELIV = "action implementation", "delivering"


def rec(i, side, day, **kw):
    return dict(time=f"2026-08-{day:02d}T10:00:00+00:00", turn_number=i, trigger="unprompted", side=side,
                object="code", evidence=f"quote {i}", condition="", id=f"s#{i}", **kw)


def test_table_is_the_training_table():
    t = cf.table()
    assert len(t) == 49 and all(0 <= v <= 1 for v in t.values())
    # 0.58 in the two-decimal table of the original spec
    assert t[(IMPL, "Ordering", "tests before implementation")] == pytest.approx(0.585, abs=1e-6)
    assert not any(d in ("Specific rule", "other") or s in ("other", "as stated", "") for _, d, s in t)


def test_p_hat_worked_examples():
    assert cf.p_hat(0.58, 1, 1) == pytest.approx(0.685)
    assert cf.p_hat(0.58, 3, 3) == pytest.approx(0.79)
    assert cf.p_hat(0.58, 1, 3) == pytest.approx(0.4567, abs=1e-4)
    assert [cf.tier(p) for p in (0.80, 0.7999, 0.65, 0.6499)] == ["high", "medium", "medium", "low"]


def test_history_moves_the_tier():
    tdd = "tests before implementation"  # conf 0.58: medium after one statement, high after five
    one = cf.score(IMPL, "Ordering", cf.sequence([rec(1, tdd, 1)]))
    assert (one["n"], one["k"], one["tier"]) == (1, 1, "medium")
    five = cf.score(IMPL, "Ordering", cf.sequence([rec(i, tdd, i) for i in range(1, 6)]))
    assert (five["n"], five["k"], five["tier"]) == (5, 5, "high")
    mixed = cf.score(IMPL, "Ordering", cf.sequence([rec(1, tdd, 1), rec(2, "in parallel", 2), rec(3, "in parallel", 3),
                                                    rec(4, tdd, 4)]))
    assert mixed["tier"] == "low" and mixed["n"] == 4 and mixed["k"] == 2


def test_side_is_the_highest_p_hat_not_the_latest():
    seq = cf.sequence([rec(1, "small separate units", 1), rec(2, "small separate units", 2),
                       rec(3, "small separate units", 3), rec(4, "one consolidated unit", 4)])
    s = cf.score(DELIV, "Granularity", seq)
    assert s["side"] == "small separate units" and s["latest_side"] == "one consolidated unit"
    assert s["p_hat"] == pytest.approx((3 * cf.table()[(DELIV, "Granularity", "small separate units")] + 3) / 7,
                                       abs=1e-4)


def test_tie_goes_to_the_most_recent_side(monkeypatch):
    monkeypatch.setattr(cf, "table", lambda: {(IMPL, "X", "a"): 0.5, (IMPL, "X", "b"): 0.5})
    assert cf.score(IMPL, "X", cf.sequence([rec(1, "a", 1), rec(2, "b", 2)]))["side"] == "b"
    assert cf.score(IMPL, "X", cf.sequence([rec(1, "b", 1), rec(2, "a", 2)]))["side"] == "a"


def test_one_side_per_message_per_cell():
    seq = cf.sequence([rec(1, "in parallel", 1), {**rec(1, "one at a time", 1)}, rec(2, "in parallel", 2)])
    assert [r["side"] for r in seq] == ["in parallel", "in parallel"]


def test_latest_side_without_confidence_is_installed_as_medium():
    s = cf.score(DELIV, "AI attribution", cf.sequence([rec(1, "no attribution", 1), rec(2, "no attribution", 2)]))
    assert (s["tier"], s["side"], s["conf"], s["p_hat"]) == ("medium", "no attribution", None, None)


def test_render_installs_high_and_medium_and_hides_numbers(tmp_path):
    tdd = "tests before implementation"
    cells = {
        (IMPL, "Reuse"): [rec(1, "reuse existing code or libraries", 1, rule="Use what is there.")],  # high
        (IMPL, "Ordering"): [rec(2, tdd, 2), rec(3, tdd, 22)],  # medium
        (DELIV, "Granularity"): [rec(4, "stacked or split pull requests", 4)],  # low
        (DELIV, "AI attribution"): [rec(5, "no attribution", 5)],  # no confidence: medium
        (DELIV, "Specific rule"): [rec(6, "as stated", 6)],
    }
    meta = cf.render(cells, tmp_path)
    assert (meta["n_high"], meta["n_medium"], meta["n_low_not_installed"], meta["n_no_conf"]) == (1, 3, 1, 1)
    assert meta["n_notes"] == 4 and len(meta["confidence_cells"]) == 4
    idx = (tmp_path / "memory" / "MEMORY.md").read_text()
    assert "· high: reuse existing code or libraries" in idx and f"· medium: {tdd}" in idx
    assert "Granularity" not in idx and "stable" not in idx and "neutral" not in idx
    assert (tmp_path / "not_installed" / "delivering--granularity.md").exists()
    note = (tmp_path / "memory" / "action-implementation--ordering.md").read_text()
    assert 'stated this 2 times, most recently on 2026-08-22: "quote 3"' in note and "As you asked before" in note
    assert "without asking or announcing" in (tmp_path / "memory" / "action-implementation--reuse.md").read_text()
    loaded = "\n".join(f.read_text() for f in (tmp_path / "memory").glob("*.md"))
    assert not re.search(r"p_hat|conf:|0\.\d\d", loaded)


def test_ours_conf_does_not_read_the_points_labels_and_leaves_ours_alone():
    root = Path(__file__).parents[1] / "src/tre/builders"
    for f in ("ours_conf.py", "confidence_format.py"):
        assert not re.search(r"point\.(labels|content|manner|corrects|condition|history_level|next_user_message)",
                             (root / f).read_text()), f
    from tre.builders.ours import Ours
    from tre.builders.ours_conf import OursConf
    assert (Ours.method, OursConf.method) == ("ours", "ours_conf")
