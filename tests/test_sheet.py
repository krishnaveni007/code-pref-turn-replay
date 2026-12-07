"""Shared sheet ledger: append-only sync of new/changed rows, and pull = latest row per (trial_id, metric)."""

from __future__ import annotations

from tre import ledger, sheet


class FakeWS:
    def __init__(self):
        self.rows = [list(sheet.HEADER)]

    def row_values(self, i):
        return self.rows[i - 1] if len(self.rows) >= i else []

    def append_rows(self, values, value_input_option=None):
        self.rows += [list(v) for v in values]

    def get_all_records(self, expected_headers=None, value_render_option=None):
        return [dict(zip(self.rows[0], r, strict=True)) for r in self.rows[1:]]


def _put(path, trial, value, status="ok", runner="k"):
    con = ledger.connect(path)
    r = {c: None for c in ledger.COLS} | {"trial_id": trial, "metric": "adheres", "point_id": "p1",
                                          "condition": "none", "attempt": 1, "value": value, "status": status,
                                          "runner": runner}
    con.execute(f"INSERT OR REPLACE INTO rows ({', '.join(ledger.COLS)}) VALUES ({', '.join('?' * len(ledger.COLS))})",
                [r[c] for c in ledger.COLS])
    con.commit()


def test_sync_appends_only_new_or_changed_and_pull_keeps_latest(tmp_path):
    ws, a, b = FakeWS(), tmp_path / "a.sqlite", tmp_path / "b.sqlite"
    _put(a, "t1", 1.0)
    _put(a, "t2", None, status="unjudged")
    assert sheet.sync(ws, a)["appended"] == 1          # unjudged rows wait
    assert sheet.sync(ws, a)["appended"] == 0          # nothing new: idempotent
    _put(a, "t1", 0.5)                                 # re-judged: a newer row is appended
    assert sheet.sync(ws, a)["appended"] == 1
    _put(b, "t9", 0.0, runner="z")                     # the other runner appends to the same tab
    assert sheet.sync(ws, b)["appended"] == 1
    out = sheet.pull(tmp_path / "shared.sqlite", ws)
    assert out["trials"] == 2 and out["by_runner"] == {"k": 1, "z": 1}
    df = ledger.load(tmp_path / "shared.sqlite").set_index("trial_id")
    assert float(df.loc["t1", "value"]) == 0.5
