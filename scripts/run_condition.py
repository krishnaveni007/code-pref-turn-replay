"""Build a condition's artifacts for points and run them in Harbor (one trial per point).

  uv run python scripts/run_condition.py --condition ours --point POINT_ID [--point ...] [--job-name NAME]

`none` needs no artifacts. For other conditions the builder runs on history_before(point) (cached), and the cache
dir is passed to the agent as condition_dir. Builds the task first if tasks/<slug>/ does not exist.
"""

from __future__ import annotations

import argparse
import subprocess

from tre import config
from tre.builders.base import build_cached
from tre.builders.cc_native import CCNative
from tre.builders.liveasset import LiveAsset
from tre.builders.mem0 import Mem0
from tre.builders.mem0 import prepare_trial as mem0_trial
from tre.builders.ours import Ours
from tre.builders.ours_pool import OursPool
from tre.builders.pskills import PSkills
from tre.builders.tellonce import TellOnce
from tre.builders.tellonce import prepare_trial as tellonce_trial
from tre.data import history_before, load_points, load_statements, load_turns
from tre.tasks import make_task, slug

BUILDERS = {"ours": Ours, "ours_pool": OursPool, "cc_native": CCNative, "pskills_skill": PSkills,
            "tellonce_select": TellOnce, "liveasset": LiveAsset, "mem0": Mem0}
# test-time step on the replay message, run just before the trial
PREPARE = {"tellonce_select": tellonce_trial, "mem0": mem0_trial}


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--condition", required=True)
    ap.add_argument("--point", action="append", required=True)
    ap.add_argument("--job-name")
    a = ap.parse_args()
    pts = {p.point_id: p for p in load_points() if p.in_eval_set}
    st = load_statements()
    for pid in a.point:
        p = pts[pid]
        task = config.REPO / "tasks" / slug(p)
        if not (task / "task.toml").exists():
            print(make_task(p, config.REPO / "tasks"), flush=True)
        extra = []
        if a.condition != "none":
            h = history_before(p, st, load_turns([p.user_id]))
            d, meta = build_cached(BUILDERS[a.condition](), p, h)
            print(a.condition, p.run_key, meta["cache"], d, flush=True)
            if a.condition in PREPARE:
                d = PREPARE[a.condition](p, h, d)
                print("  trial artifacts", d, flush=True)
            extra = ["--ak", f"condition_dir={d}"]
        job = a.job_name or f"{a.condition}_{slug(p)}"
        subprocess.run([str(config.REPO / "scripts" / "run_harbor.sh"), str(task), a.condition, *extra,
                        "--job-name", job], check=False)


if __name__ == "__main__":
    main()
