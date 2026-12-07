"""Build a condition's memory artifacts for eval points, cached, and dump them for a human read.

  uv run python scripts/build_memory.py --method ours --user dspurkayastha [--force]
  uv run python scripts/build_memory.py --method cc_native --user melagiri

Per point: history_before(point) → builder (cache/memory/<method>/<key>/) → leakage check (ours) →
inspect/<method>/<user>.md. Prints one line per point (cache hit/miss, notes, aux cost). The artifact directory is
what `--ak condition_dir=...` gets at replay time.
"""

from __future__ import annotations

import argparse
import json
from pathlib import Path

from tre.builders.base import build_cached, dump_inspect
from tre.builders.cc_native import CCNative
from tre.builders.liveasset import LiveAsset
from tre.builders.mem0 import Mem0
from tre.builders.mem0 import prepare_trial as mem0_trial
from tre.builders.ours import Ours
from tre.builders.ours_label import load_cache, messages
from tre.builders.ours_pool import OursPool
from tre.builders.pskills import PSkills
from tre.builders.tellonce import TellOnce
from tre.builders.tellonce import prepare_trial as tellonce_trial
from tre.data import history_before, load_points, load_statements, load_turns, select

BUILDERS = {"ours": Ours, "ours_pool": OursPool, "cc_native": CCNative, "pskills_skill": PSkills,
            "tellonce_select": TellOnce, "liveasset": LiveAsset, "mem0": Mem0}
# test-time step on the replay message, run just before the trial
PREPARE = {"tellonce_select": tellonce_trial, "mem0": mem0_trial}


def leaked(point, history, art: Path, user: str) -> list[str]:
    """Evidence of statements labelled in messages at/after the cutoff that shows up in the memory, unless the same
    words were also said before the cutoff."""
    cache, cut = load_cache(user), history.cutoff.isoformat()
    before = " ".join(" ".join(s["evidence"].split()) for r in cache.values() if r["timestamp"] < cut
                      for s in r["statements"])
    mem = art / "memory"
    text = " ".join(" ".join(f.read_text().split()) for f in mem.glob("*.md")) if mem.exists() else ""
    bad = []
    for r in cache.values():
        if r["timestamp"] >= cut:
            for s in r["statements"]:
                ev = " ".join(s["evidence"].split())
                if len(ev) >= 12 and ev in text and ev not in before:
                    bad.append(ev[:60])
    return bad


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--method", required=True, choices=sorted(BUILDERS))
    ap.add_argument("--user", required=True)
    ap.add_argument("--force", action="store_true")
    a = ap.parse_args()
    b = BUILDERS[a.method]()
    st, turns = load_statements(), load_turns([a.user])
    pts = sorted([p for p in select(load_points()) if p.user_id == a.user], key=lambda p: p.turn_time)
    if a.method == "cc_native":
        pts = [p for p in pts if p.cc_native_covered]
    if a.method == "ours":  # label every earlier message once, up to the user's last point
        from tre.builders.ours_label import label
        label(a.user, messages([t for t in turns if t.timestamp < max(p.turn_time for p in pts)]))
    secs = []
    for p in pts:
        h = history_before(p, st, turns)
        d, meta = build_cached(b, p, h, force=a.force)
        leak = leaked(p, h, d, a.user) if a.method == "ours" else []
        secs.append((p.run_key, d))
        if a.method in PREPARE:  # also run the test-time step so the inspect file shows what would be injected
            secs.append((p.run_key + " (test-time selection)", PREPARE[a.method](p, h, d)))
        print(json.dumps({"run_key": p.run_key, "dir": str(d), "cache": meta["cache"], "n_notes": meta.get("n_notes"),
                          "n_records": meta.get("n_records"), "n_rules": meta.get("n_rules"),
                          "aux_cost_usd": meta.get("aux_cost_usd"), "leak": leak}), flush=True)
    print("inspect:", dump_inspect(a.method, a.user, secs))


if __name__ == "__main__":
    main()
