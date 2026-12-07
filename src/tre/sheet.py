"""Shared ledger: both runners append their ledger rows to one Google Sheet tab (Phase 0 plan; user, 2026-12-07).

Sheet "SWE-Together Evaluation Metrics Ledger", tab "turn-replay" (TRE_SHEET_ID / TRE_SHEET_TAB). Each runner keeps its
local ledger/ledger.sqlite (canonical for its own trials) and `sync()` appends every row that is new or changed since
its last sync (a `synced` table remembers a digest per (trial_id, metric)). The tab is APPEND-ONLY, so two runners never
overwrite each other: a re-judged or re-run trial adds a newer row and readers keep the latest row per
(trial_id, metric) (`pull()` does this). Rows carry ids, metrics, costs and run facts only, never participant text.

Auth: a Google service account (JSON key at TRE_SHEET_CREDENTIALS or GOOGLE_APPLICATION_CREDENTIALS) that has edit
access to the sheet. Sync is off unless TRE_SHEET_SYNC=1; `replay run` then syncs after every trial.
"""

from __future__ import annotations

import hashlib
import json
import threading
from datetime import UTC, datetime
from pathlib import Path

import pandas as pd

from tre import config, ledger

SHEET_ID = "1jUTSKglQMGJjKLug6wa5vZuRMzalwDr28tZ-bmWFwRQ"  # SWE-Together Evaluation Metrics Ledger
TAB = "turn-replay"
HEADER = [*ledger.COLS, "synced_at"]
_lock = threading.Lock()


def enabled() -> bool:
    return (config.dotenv("TRE_SHEET_SYNC") or "") in ("1", "true", "yes")


def worksheet():
    import gspread

    creds = config.dotenv("TRE_SHEET_CREDENTIALS") or config.dotenv("GOOGLE_APPLICATION_CREDENTIALS")
    if not creds:
        raise RuntimeError("set TRE_SHEET_CREDENTIALS (service-account JSON key) in .env")
    sh = gspread.service_account(filename=str(Path(creds).expanduser())).open_by_key(
        config.dotenv("TRE_SHEET_ID") or SHEET_ID)
    tab = config.dotenv("TRE_SHEET_TAB") or TAB
    try:
        ws = sh.worksheet(tab)
    except gspread.WorksheetNotFound:
        ws = sh.add_worksheet(title=tab, rows=1000, cols=len(HEADER))
        ws.append_row(HEADER, value_input_option="RAW")
    return ws


def _digest(row: dict) -> str:
    return hashlib.sha256(json.dumps([row.get(c) for c in ledger.COLS if c != "ts"], default=str).encode()).hexdigest()


def _cell(v):
    if v is None or (isinstance(v, float) and pd.isna(v)):
        return ""
    return v if isinstance(v, int | float) else str(v)


def sync(ws=None, path: Path = ledger.LEDGER, batch: int = 500) -> dict:
    """Append this runner's new or changed ledger rows to the shared tab."""
    with _lock:
        con = ledger.connect(path)
        con.execute("CREATE TABLE IF NOT EXISTS synced (trial_id, metric, digest, synced_at, "
                    "PRIMARY KEY (trial_id, metric))")
        done = {(t, m): d for t, m, d in con.execute("SELECT trial_id, metric, digest FROM synced")}
        rows = [r for r in pd.read_sql("SELECT * FROM rows", con).to_dict("records")
                if r["status"] != "unjudged" and done.get((r["trial_id"], r["metric"])) != _digest(r)]
        if not rows:
            return {"appended": 0}
        ws = ws or worksheet()
        head = ws.row_values(1)
        if head and head != HEADER:
            raise RuntimeError(f"sheet header differs from this code's ledger columns: {head[:5]}...")
        now = datetime.now(UTC).isoformat(timespec="seconds")
        values = [[_cell(r.get(c)) for c in ledger.COLS] + [now] for r in rows]
        for i in range(0, len(values), batch):
            ws.append_rows(values[i:i + batch], value_input_option="RAW")
        con.executemany("INSERT OR REPLACE INTO synced VALUES (?, ?, ?, ?)",
                        [(r["trial_id"], r["metric"], _digest(r), now) for r in rows])
        con.commit()
        return {"appended": len(values), "runners": sorted({r["runner"] for r in rows})}


def pull(out: Path, ws=None) -> dict:
    """The shared tab as a ledger SQLite (latest row per (trial_id, metric)), for `replay report` / `status`."""
    ws = ws or worksheet()
    recs = ws.get_all_records(expected_headers=HEADER, value_render_option="UNFORMATTED_VALUE")
    df = pd.DataFrame(recs, columns=HEADER).replace("", None)
    # stable sort: rows synced in the same second keep their append order (latest last)
    df = df.sort_values("synced_at", kind="stable").drop_duplicates(["trial_id", "metric"], keep="last")
    out.unlink(missing_ok=True)
    con = ledger.connect(out)
    sql = f"INSERT OR REPLACE INTO rows ({', '.join(ledger.COLS)}) VALUES ({', '.join('?' * len(ledger.COLS))})"
    con.executemany(sql, df[ledger.COLS].astype(object).where(df[ledger.COLS].notna(), None).values.tolist())
    con.commit()
    trials = df.drop_duplicates("trial_id")
    return {"rows": len(df), "trials": int(trials.trial_id.nunique()),
            "by_runner": trials.groupby("runner").size().to_dict()}

