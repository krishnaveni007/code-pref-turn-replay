"""Ledger: na cells stay blank, errors show as ERR, merge reports duplicate (point, condition, attempt)."""

from __future__ import annotations

from tre import ledger


def _row(con, trial, point, cond, attempt, metric, value, status, runner):
    r = {c: None for c in ledger.COLS} | {"trial_id": trial, "metric": metric, "point_id": point, "condition": cond,
                                          "attempt": attempt, "value": value, "status": status, "runner": runner}
    con.execute(f"INSERT OR REPLACE INTO rows ({', '.join(ledger.COLS)}) VALUES ({', '.join('?' * len(ledger.COLS))})",
                [r[c] for c in ledger.COLS])
    con.commit()


def test_view_na_error_and_merge(tmp_path):
    a, b = tmp_path / "a.sqlite", tmp_path / "b.sqlite"
    ca, cb = ledger.connect(a), ledger.connect(b)
    _row(ca, "t1", "p1", "none", 1, "adheres", 1.0, "ok", "k")
    _row(ca, "t2", "p1", "none", 2, "adheres", 0.0, "ok", "k")
    _row(ca, "t3", "p2", "ours", 1, "adheres", None, "error", "k")
    ledger.add_na("p1", "cc_native", "no store", path=a)
    _row(cb, "t9", "p1", "none", 1, "adheres", 0.5, "ok", "z")  # same (point, condition, attempt) as t1
    w = ledger.view(ledger.load(a)).set_index("point_id")
    assert w.loc["p1", "none.adheres"] == 0.5
    assert w.loc["p1", "cc_native.adheres"] == ""
    assert w.loc["p2", "ours.adheres"] == "ERR"
    m = ledger.merge([a, b], tmp_path / "m.sqlite")
    assert m["duplicate_point_condition_attempt"] == 1
    assert m["by_runner"]["k"] == 3 and m["by_runner"]["z"] == 1  # + the na cell under the current runner
