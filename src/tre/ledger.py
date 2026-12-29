"""Phase 6 ledger: one long-format SQLite table per runner, rebuilt idempotently from Harbor job dirs.

ledger/ledger.sqlite, table `rows`, PK (trial_id, metric). One row per (trial, metric) with the trial's point,
condition, attempt and run facts. `update()` scans job dirs and upserts (re-runs replace a trial's rows; nothing is
double-counted). status: ok | na (metric does not apply: reward -1, or `cc_native` without a store) | error (the
trial raised) | unjudged (agent finished, judge not run yet). Costs: cost_actor (agent), cost_aux (test-time
condition calls: TellOnce pick, LiveAsset hooks), cost_judge, and cost_learning (the condition's build for this
point's cutoff; shared by attempts and, for incremental learners, across a user's points: sum it per build_key).
`view()` = one row per point (labels joined), one column per condition x metric (mean over attempts; na blank,
error "ERR"). `merge()` combines runners' ledgers and reports missing / duplicate (point, condition, attempt).
"""

from __future__ import annotations

import json
import os
import sqlite3
import subprocess
from importlib.metadata import version
from pathlib import Path

import pandas as pd

from tre import config

LEDGER = Path(os.environ["TRE_LEDGER"]) if os.environ.get("TRE_LEDGER") else config.REPO / "ledger" / "ledger.sqlite"
METRICS = ("adheres", "pushback_likely", "over_applied", "exercised", "memory_loaded", "memory_notes_opened",
           "n_revisions", "memory_recall")
COLS = ["trial_id", "metric", "point_id", "condition", "attempt", "value", "status", "job_id", "harbor_version",
        "git_sha", "actor_model", "aux_model", "judge_model", "prompt_hashes", "cost_actor", "cost_aux", "cost_judge",
        "cost_learning", "build_key", "wall_s", "stub_misses", "blocked_calls", "shard", "runner", "ts"]
SCHEMA = (f"CREATE TABLE IF NOT EXISTS rows ({', '.join(c + (' REAL' if c in ('value',) else '') for c in COLS)}, "
          "PRIMARY KEY (trial_id, metric))")


def runner() -> str:
    return os.environ.get("TRE_RUNNER") or os.environ.get("USER") or "unknown"


def git_sha() -> str:
    r = subprocess.run(["git", "-C", str(config.REPO), "rev-parse", "--short=12", "HEAD"], capture_output=True,
                       text=True)
    dirty = subprocess.run(["git", "-C", str(config.REPO), "status", "--porcelain", "--untracked-files=no"],
                           capture_output=True, text=True).stdout.strip()
    return (r.stdout.strip() or "nogit") + ("-dirty" if dirty else "")


def _find(d, k):
    if isinstance(d, dict):
        for a, b in d.items():
            if a == k:
                return b
            x = _find(b, k)
            if x is not None:
                return x
    return None


def connect(path: Path = LEDGER) -> sqlite3.Connection:
    path.parent.mkdir(parents=True, exist_ok=True)
    con = sqlite3.connect(path, timeout=120)  # several `replay run` processes may write at once
    con.execute(SCHEMA)
    return con


def trial_rows(trial: Path, shard: str = "") -> list[dict]:
    res = json.loads((trial / "result.json").read_text())
    md = _find(res, "metadata") or {}
    task = config.REPO / "tasks" / res["task_name"].split("/", 1)[-1]
    point = json.loads((task / "tests" / "point.json").read_text())["point_id"] if task.exists() else ""
    cm = md.get("condition_meta") or {}
    jf = trial / "verifier" / "judge.json"
    j = json.loads(jf.read_text()) if jf.exists() else {}
    rw = (res.get("verifier_result") or {}).get("rewards") or {}
    t0, t1 = res.get("started_at"), res.get("finished_at")
    wall = (pd.Timestamp(t1) - pd.Timestamp(t0)).total_seconds() if t0 and t1 else None
    rc = md.get("replay_counters") or {}
    tta = md.get("test_time_aux") or {}
    base = {"trial_id": res.get("id") or trial.name, "point_id": point, "condition": md.get("condition") or "?",
            "job_id": trial.parent.name, "harbor_version": version("harbor"), "git_sha": git_sha(),
            "actor_model": (res.get("config") or {}).get("agent", {}).get("model_name") or _find(res, "model_name"),
            "aux_model": cm.get("aux_model"), "judge_model": j.get("judge_model"),
            "prompt_hashes": json.dumps({k: cm[k] for k in cm if k.endswith("prompt_hash")} |
                                        ({"judge": j["judge_prompt_hash"]} if j else {})),
            "cost_actor": (md.get("actor_tokens") or {}).get("cost_usd"), "cost_aux": tta.get("cost_usd"),
            "cost_judge": j.get("judge_cost_usd"), "cost_learning": cm.get("aux_cost_usd"),
            "build_key": cm.get("build_dir") or cm.get("history_key"), "wall_s": wall,
            "stub_misses": rc.get("stub_misses"), "blocked_calls": rc.get("blocked_calls"), "shard": shard,
            "runner": runner(), "ts": t1 or t0}
    if res.get("exception_info"):
        return [{**base, "metric": m, "value": None, "status": "error"} for m in METRICS]
    if not j or rw.get("placeholder"):
        return [{**base, "metric": m, "value": None, "status": "unjudged"} for m in METRICS]
    return [{**base, "metric": m, "value": None if rw.get(m, -1) == -1 else float(rw[m]),
             "status": "na" if rw.get(m, -1) == -1 else "ok"} for m in METRICS]


def update(job_roots: list[Path], shard: str = "", path: Path = LEDGER) -> int:
    con = connect(path)
    rows = []
    for root in job_roots:
        for result in sorted(Path(root).glob("*/*/result.json")) + sorted(Path(root).glob("*/result.json")):
            t = result.parent
            if (t / "agent").exists():
                rows += trial_rows(t, shard)
    df = pd.DataFrame(rows, columns=[c for c in COLS if c != "attempt"])
    if len(df):  # attempt = order of the (point, condition) trials by time, over this ledger plus the new rows
        old = pd.read_sql("SELECT DISTINCT trial_id, point_id, condition, ts FROM rows "
                          "WHERE trial_id NOT LIKE 'na::%'", con)
        tr = pd.concat([old, df[["trial_id", "point_id", "condition", "ts"]].drop_duplicates()],
                       ignore_index=True).drop_duplicates("trial_id", keep="last").reset_index(drop=True)
        tr["attempt"] = tr.sort_values("ts").groupby(["point_id", "condition"]).cumcount() + 1
        df = df.merge(tr[["trial_id", "attempt"]], on="trial_id")
        con.executemany(f"INSERT OR REPLACE INTO rows ({', '.join(COLS)}) VALUES ({', '.join('?' * len(COLS))})",
                        df[COLS].astype(object).where(df[COLS].notna(), None).values.tolist())
        con.commit()
    return len(df)


def add_na(point_id: str, condition: str, reason: str, shard: str = "", path: Path = LEDGER) -> None:
    """A (point, condition) cell that does not apply (e.g. cc_native without a store): blank, never 0."""
    con = connect(path)
    for m in METRICS:
        row = {c: None for c in COLS} | {"trial_id": f"na::{condition}::{point_id}", "metric": m,
                                          "point_id": point_id, "condition": condition, "attempt": 0,
                                          "status": "na", "job_id": reason, "shard": shard, "runner": runner()}
        con.execute(f"INSERT OR REPLACE INTO rows ({', '.join(COLS)}) VALUES ({', '.join('?' * len(COLS))})",
                    [row[c] for c in COLS])
    con.commit()


def drop_job(job_id: str, path: Path = LEDGER) -> int:
    """Remove a job's trial rows (its dir was set aside before a retry), so the retry keeps the same attempt."""
    con = connect(path)
    n = con.execute("DELETE FROM rows WHERE job_id = ? AND trial_id NOT LIKE 'na::%'", (job_id,)).rowcount
    con.commit()
    return n


def load(path: Path = LEDGER) -> pd.DataFrame:
    return pd.read_sql("SELECT * FROM rows", connect(path))


def view(df: pd.DataFrame, labels: pd.DataFrame | None = None) -> pd.DataFrame:
    """Wide: one row per point, columns <condition>.<metric> = mean over ok attempts; 'ERR' if every attempt errored;
    blank for na / not run."""
    cells = {}
    for (pid, cond, m), g in df.groupby(["point_id", "condition", "metric"]):
        ok = g[g.status == "ok"].value
        cells.setdefault(pid, {})[f"{cond}.{m}"] = (round(ok.mean(), 3) if len(ok) else
                                                     "ERR" if (g.status == "error").all() else "")
    w = pd.DataFrame.from_dict(cells, orient="index").sort_index(axis=1)
    w.index.name = "point_id"
    if labels is not None:
        w = labels.set_index("point_id").join(w, how="right")
    return w.reset_index()


def merge(paths: list[Path], out: Path) -> dict:
    df = pd.concat([load(p) for p in paths], ignore_index=True)
    models = sorted(df.actor_model.dropna().unique())
    if len(models) > 1:  # (point, condition, attempt) does not name the model: keep one ledger per actor model
        raise SystemExit(f"ledgers of different actor models cannot be merged: {models}")
    trials = df[df.status != "na"].drop_duplicates("trial_id")
    dup = trials.groupby(["point_id", "condition", "attempt"]).trial_id.nunique()
    out.unlink(missing_ok=True)
    con = connect(out)
    con.executemany(f"INSERT OR REPLACE INTO rows ({', '.join(COLS)}) VALUES ({', '.join('?' * len(COLS))})",
                    df[COLS].astype(object).where(df[COLS].notna(), None).values.tolist())
    con.commit()
    return {"rows": len(df), "trials": int(trials.trial_id.nunique()),
            "duplicate_point_condition_attempt": int((dup > 1).sum()),
            "by_runner": df.drop_duplicates("trial_id").groupby("runner").size().to_dict()}
