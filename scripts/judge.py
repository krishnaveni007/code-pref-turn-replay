"""Phase 5: judge finished Harbor trials on the host (no agent re-run) and write their rewards.

  uv run python scripts/judge.py jobs/harbor/<job> [jobs/harbor/<job> ...] [--force]

Per trial: hidden point = tasks/<slug>/tests/point.json (host copy), evidence = the replayed turn in the trial's
session transcript + turn diff (tre.judge.evidence), judgment (tre.judge.judge, cached by prompt), trial metrics from
the trial metadata. Writes <trial>/verifier/{judge.json,reward.json} and sets result.json's verifier_result.rewards,
so `harbor view` and the ledger see them. A trial already judged with the same prompt hash is skipped unless --force.
"""

from __future__ import annotations

import argparse
import json
from pathlib import Path

from tre.judge.run import judge_trial


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("jobs", nargs="+")
    ap.add_argument("--force", action="store_true")
    a = ap.parse_args()
    for job in a.jobs:
        for trial in sorted(p for p in Path(job).iterdir() if (p / "result.json").exists() and p.is_dir()):
            print(json.dumps(judge_trial(trial, a.force)), flush=True)


if __name__ == "__main__":
    main()
