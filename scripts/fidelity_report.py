"""Gate 2 reports: replay-fidelity table for the pilot user, static audit of all Claude Code points, and the MCP-stub
check against the raw session.

  uv run python scripts/fidelity_report.py [--smoke jobs/replay_smoke] [--user dspurkayastha]

Writes reports/gate2/{fidelity_pilot.csv, static_audit_cc.csv, static_vs_gate0.csv, mcp_stub_check.txt, summary.txt}.
No participant text goes into these files except tool names and short status strings; the MCP check prints a hash and
the length of the compared texts, not the texts.
"""

from __future__ import annotations

import argparse
import hashlib
import json
from pathlib import Path

import pandas as pd

from tre import config
from tre.data import load_points
from tre.replay import fidelity, recordings


def smoke_counters(smoke: Path) -> pd.DataFrame:
    rows = []
    for f in sorted(smoke.glob("*/counters.json")):
        c = json.loads(f.read_text())
        calls = [json.loads(x) for x in (f.parent / "dry.jsonl").read_text().splitlines() if x.strip()]
        orig = [x for x in calls if x.get("probe") == "original"]
        envf = f.parent / "env" / "replay" / "env.json"
        adv = json.loads(envf.read_text()).get("head_advanced") if envf.exists() else None
        rows.append(dict(point_id=c["point_id"], dry_rc=c["rc"], recordings_hidden=c["hidden"],
                         head_advanced=f"{adv['pool_head'][:8]}->{adv['target'][:8]} ({adv['files_vs_pool_head']}"
                                       f"->{adv['files_vs_target']} files)" if adv else "",
                         dry_original_calls=len(orig), stub_hits=c["stub_hits"], stub_misses=c["stub_misses"],
                         git_proxy_ops=c["git_proxy_ops"], blocked_calls=c["blocked_calls"],
                         by_source=json.dumps(c["by_source"])))
    return pd.DataFrame(rows)


def recordings_text(r: dict) -> str:
    from tre.replay.broker import unexit

    return unexit(r["output"])[0]


def mcp_check(smoke: Path, pts: dict) -> list[str]:
    out = []
    for d in sorted(smoke.glob("*")):
        calls = [json.loads(x) for x in (d / "dry.jsonl").read_text().splitlines() if x.strip()] if (
            d / "dry.jsonl").exists() else []
        mcp = [x for x in calls if x.get("probe") == "original" and "server" in x]
        if not mcp:
            continue
        pid = "swechat::" + d.name.replace("__", "::")
        p = pts[pid]
        lines = recordings.read_transcript(config.pool_dir() / "transcripts" / f"{p.session_id}.jsonl")
        recs = [r for r in recordings.extract(lines, p.context_line_range[0], p.turn_line_range[1],
                                              p.turn_line_range[0], None) if r["in_turn"] and r["kind"] == "mcp"]
        for x, r in zip(mcp, recs, strict=False):
            raw = recordings_text(r)
            same = x.get("text_sha1") == hashlib.sha1(raw.encode()).hexdigest() if "text_sha1" in x else None
            out.append(f"{pid} {x['server']}.{x['tool']}: raw session result {len(raw)} chars sha1 "
                       f"{hashlib.sha1(raw.encode()).hexdigest()[:10]}; stub returned "
                       f"{x.get('text_len')} chars sha1 {str(x.get('text_sha1'))[:10]}: "
                       f"{'IDENTICAL' if same else 'DIFFERENT' if same is False else 'not comparable (old run)'}")
    return out


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--smoke", default=str(config.REPO / "jobs" / "replay_smoke"))
    ap.add_argument("--user", default="dspurkayastha")
    a = ap.parse_args()
    out = config.REPORTS / "gate2"
    out.mkdir(parents=True, exist_ok=True)
    pts = list(load_points())
    df = fidelity.static(pts)
    cc = df[df.agent == "Claude Code"]
    cc.to_csv(out / "static_audit_cc.csv", index=False)
    diff = fidelity.compare_with_gate0(cc)
    diff[["run_key", "gate0_class", "gate0_status", "status", "explanation"]].to_csv(out / "static_vs_gate0.csv",
                                                                                     index=False)
    pil = df[df.user_id == a.user].copy()
    sm = smoke_counters(Path(a.smoke))
    if len(sm):
        pil = pil.merge(sm, on="point_id", how="left")
    cols = ["run_key", "in_eval_set", "status", "reason", "eval_exclusion", "categories", "handlers", "degraded",
            "n_recorded_calls_in_turn", *[c for c in sm.columns if c != "point_id"]]
    pil[cols].to_csv(out / "fidelity_pilot.csv", index=False)
    check = mcp_check(Path(a.smoke), {p.point_id: p for p in pts})
    (out / "mcp_stub_check.txt").write_text("\n".join(check) + "\n")
    s = [f"static audit, Claude Code: {len(cc)} statements / {cc.point_id.nunique()} points: {fidelity.summary(cc)}",
         f"  differs from Gate 0 class: {len(diff)} "
         f"({diff.explanation.str.split(':').str[0].value_counts().to_dict()})",
         f"eval set (all agents): {fidelity.summary(df[df.in_eval_set])}",
         f"pilot {a.user}: {len(pil)} statements; eval set {int(pil.in_eval_set.sum())}: "
         f"{pil[pil.in_eval_set].status.value_counts().to_dict()}; not in eval set: "
         f"{pil[~pil.in_eval_set].status.value_counts().to_dict()}"]
    if len(sm):
        e = pil[pil.in_eval_set]
        s.append(f"  dry replay: {int(e.dry_rc.notna().sum())} run, rc!=0: {int((e.dry_rc.fillna(0) != 0).sum())}, "
                 f"recordings hidden in all: {bool(e.recordings_hidden.fillna(False).all())}")
    s += check
    (out / "summary.txt").write_text("\n".join(s) + "\n")
    print("\n".join(s))


if __name__ == "__main__":
    main()
