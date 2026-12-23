#!/usr/bin/env python3
"""Per-trial triage from the raw transcript (no model): blocked hosts, broker misses, failing tool calls, tool-missing /
toolchain errors. Usage: python scripts/triage_trial.py jobs/eval_rerun2/<job> [...]"""
import glob, json, re, sys
from pathlib import Path

PAT = re.compile(r"toolchain not available|downloading go1|command not found|not found: |No such file|exit code 127|"
                 r"ETIMEDOUT|Could not resolve|error connecting|not our ref|upload-pack|promisor|TLS|Permission denied|"
                 r"is not a git repository|ECONNREFUSED|blocked|refused to serve", re.I)


def triage(job: Path) -> dict:
    inner = next((p for p in job.iterdir() if p.is_dir() and (p / "agent").exists()), None)
    out = {"job": job.name, "blocked": [], "misses": [], "errors": [], "tools": 0}
    if inner is None:
        return out
    rp = inner / "agent/replay"
    for n, key in (("blocked.jsonl", "blocked"), ("broker.jsonl", "misses")):
        f = rp / n
        if f.exists():
            for l in f.read_text().splitlines():
                try:
                    j = json.loads(l)
                except ValueError:
                    continue
                if key == "blocked":
                    out["blocked"].append(j.get("host"))
                elif j.get("source") == "miss":
                    out["misses"].append((j.get("tool"), " ".join(map(str, j.get("argv", [])))[:100]))
    for s in glob.glob(str(inner / "agent/sessions/projects/*/*.jsonl")):
        names = {}
        for l in open(s):
            try:
                j = json.loads(l)
            except ValueError:
                continue
            c = (j.get("message") or {}).get("content")
            if not isinstance(c, list):
                continue
            for b in c:
                if b.get("type") == "tool_use":
                    names[b["id"]] = (b["name"], json.dumps(b.get("input"))[:110])
                    out["tools"] += 1
                elif b.get("type") == "tool_result":
                    t = b.get("content")
                    t = " ".join(x.get("text", "") for x in t) if isinstance(t, list) else str(t)
                    if b.get("is_error") or PAT.search(t[:600]):
                        nm = names.get(b.get("tool_use_id"), ("?", ""))
                        out["errors"].append(f"{nm[0]} {nm[1]} -> {t[:160]!r}")
    out["blocked"] = sorted(set(map(str, out["blocked"])))
    return out


if __name__ == "__main__":
    for a in sys.argv[1:]:
        r = triage(Path(a))
        print(f"\n== {r['job']}  tools={r['tools']} blocked={r['blocked']} misses={len(r['misses'])} errors={len(r['errors'])}")
        for m in r["misses"][:5]:
            print("  MISS", m)
        for e in r["errors"][:8]:
            print("  ERR ", e[:260])
