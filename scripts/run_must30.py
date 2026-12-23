#!/usr/bin/env python3
"""Rerun the 30 "must" trials (13 turns x methods with no reliable trial) in the fixed sandbox (tc1 image + git fixes).
Writes jobs/eval_rerun2 and ledger/rerun2.sqlite so the original trials and ledger stay untouched.

    python scripts/run_must30.py [--only ours_conf ...] [--concurrency 2]
"""
import argparse, json, os, subprocess, sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
T = {1: "bgauduch__f39bf527__t10__s11662", 2: "computermode__019e288c__t3__s5571", 3: "computermode__02fb3574__t7__s5338",
     4: "computermode__65bd6f32__t0__s5645", 5: "computermode__6eb0647c__t17__s5503", 6: "computermode__bedfc466__t4__s5409",
     7: "computermode__eaa96109__t2__s5408", 8: "dspurkayastha__3beb83b0__t5__s16954", 9: "dspurkayastha__7db51985__t6__s17181",
     10: "suhaanthayyil__27642e0f__t83__s4762", 11: "thieso2__0286f8cb__t0__s9614", 12: "thieso2__6e7c3c9f__t3__s9583",
     13: "tslateman__a3544b18__t2__s2156"}
MUST = {"none": [2, 3, 4, 5, 6, 7],  # baseline: the earlier none "ok" ran on Go 1.24 (no go 1.26 toolchain)
        "ours": [4, 8, 10, 12, 13], "ours_conf": [2, 3, 4, 5, 6, 9, 11, 12, 13],
        "pskills_skill": [1, 2, 3, 4, 6, 7, 10, 12], "tellonce_select": [2, 4, 6, 7, 8, 9, 10, 12]}


def pid(slug):
    return json.loads((ROOT / "tasks" / slug / "tests/point.json").read_text())["point_id"]


ap = argparse.ArgumentParser()
ap.add_argument("--only", nargs="*", default=list(MUST))
ap.add_argument("--concurrency", default="2")
ap.add_argument("--turns", nargs="*", type=int, default=None)
a = ap.parse_args()
env = {**os.environ, "TRE_JOBS_ROOT": str(ROOT / "jobs/eval_rerun2"), "TRE_LEDGER": str(ROOT / "ledger/rerun2.sqlite")}
for cond in a.only:
    pts = [pid(T[i]) for i in MUST[cond] if a.turns is None or i in a.turns]
    print("==", cond, len(pts), flush=True)
    subprocess.run([str(ROOT / ".venv/bin/replay"), "run", "--condition", cond, "--attempts", "1",
                    "--concurrency", a.concurrency, "--points", *pts], cwd=ROOT, env=env)
