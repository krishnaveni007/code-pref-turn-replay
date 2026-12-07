"""Build Harbor tasks for eval points.

  uv run python scripts/make_tasks.py --user dspurkayastha [--out tasks] [--point POINT_ID ...]
Writes tasks/<slug>/ per point and tasks/_build_report.csv (status per point, failures with reasons).
"""

from __future__ import annotations

import argparse
from pathlib import Path

import pandas as pd

from tre import config
from tre.data import load_points, select
from tre.tasks import make_task


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--user")
    ap.add_argument("--point", action="append", default=[])
    ap.add_argument("--out", default=str(config.REPO / "tasks"))
    a = ap.parse_args()
    pts = [p for p in select(load_points()) if (a.user and p.user_id == a.user) or p.point_id in a.point]
    out = Path(a.out)
    out.mkdir(parents=True, exist_ok=True)
    rows = []
    for p in pts:
        try:
            r = make_task(p, out)
        except Exception as ex:  # noqa: BLE001 - every failure is reported, none is skipped silently
            r = {"slug": p.run_key, "status": "failed", "reason": repr(ex)[:300]}
        r.update(run_key=p.run_key, reconstruction_status=p.reconstruction_status)
        rows.append(r)
        print(r, flush=True)
    pd.DataFrame(rows).to_csv(out / "_build_report.csv", index=False)


if __name__ == "__main__":
    main()
