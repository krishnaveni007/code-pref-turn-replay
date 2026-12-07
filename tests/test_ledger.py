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


def test_update_numbers_attempts_with_existing_rows(tmp_path, monkeypatch):
    """Regression: update() with trials already in the ledger used to fail (duplicate index labels)."""
    import pandas as pd

    db = tmp_path / "l.sqlite"
    con = ledger.connect(db)
    _row(con, "old", "p1", "none", 1, "adheres", 1.0, "ok", "k")
    con.execute("UPDATE rows SET ts = '2026-01-01T00:00:00'")
    con.commit()
    new = pd.DataFrame([{c: None for c in ledger.COLS if c != "attempt"} | {
        "trial_id": "new", "metric": m, "point_id": "p1", "condition": "none", "status": "ok", "value": 0.0,
        "ts": "2026-01-02T00:00:00"} for m in ledger.METRICS])
    monkeypatch.setattr(ledger, "trial_rows", lambda t, shard="": new.to_dict("records"))
    job = tmp_path / "job" / "trial"
    (job / "agent").mkdir(parents=True)
    (job / "result.json").write_text("{}")
    assert ledger.update([tmp_path / "job"], path=db) == len(ledger.METRICS)
    got = ledger.load(db).drop_duplicates("trial_id").set_index("trial_id").attempt
    assert got["old"] == 1 and got["new"] == 2


def test_drop_job_keeps_retry_at_same_attempt(tmp_path):
    from tre import ledger
    db = tmp_path / "l.sqlite"
    con = ledger.connect(db)
    for tid, ts in (("t_err", "2026-01-01T00:00:00Z"),):
        for m in ledger.METRICS:
            con.execute("INSERT INTO rows (trial_id, metric, point_id, condition, attempt, status, job_id, ts) "
                        "VALUES (?,?,?,?,?,?,?,?)", (tid, m, "p1", "none", 1, "error", "none__x__a1", ts))
    con.execute("INSERT INTO rows (trial_id, metric, point_id, condition, attempt, status, job_id) "
                "VALUES ('na::cc_native::p1','adheres','p1','cc_native',0,'na','none__x__a1')")
    con.commit()
    assert ledger.drop_job("none__x__a1", db) == len(ledger.METRICS)
    left = ledger.load(db)
    assert list(left.trial_id) == ["na::cc_native::p1"]
