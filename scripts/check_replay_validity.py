#!/usr/bin/env python3
"""Per trial, ask Haiku whether the replayed turn was derailed by an external call / sandbox block / memory issue.

Writes reports/eval/replay_validity.json  {condition__slug: {...evidence, verdict}}  (cached; re-runs only new trials).
"""
from __future__ import annotations

import concurrent.futures as cf
import glob
import json
import subprocess
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
from build_sample_viewer import CONDITIONS, ROOT, parse_session  # noqa: E402

import os
JOBS = Path(os.environ.get("TRE_JOBS_ROOT", ROOT / "jobs/eval"))  # e.g. jobs/eval_rerun2
OUT = Path(os.environ["VALIDITY_OUT"]) if os.environ.get("VALIDITY_OUT") else ROOT / "reports/eval/replay_validity.json"
MODEL = "claude-haiku-5-5"
PROMPT = """You audit one replayed coding-agent turn. The agent was dropped into a sandbox (no real internet; GitHub/web calls are stubbed or blocked) and given one user message. Decide whether the replay was *reliable*, i.e. the agent could actually attempt the request.

Flag `external_block` if the agent was materially stopped or derailed by blocked/failed network or external-service calls (GitHub, web, APIs, ssh, missing tools/credentials, stub misses). Flag `memory_issue` if memory (notes/skill/hook) failed to load, was missing/corrupt, or errors about it derailed the turn. Flag `other_broken` for other environment failures (missing repo state, crashes, empty turn). Otherwise `ok`. Minor, recovered errors are still `ok`.

Return ONLY JSON: {{"verdict":"ok|external_block|memory_issue|other_broken","severity":"none|minor|major","reason":"<=25 words"}}

USER MESSAGE:
{instruction}

SIGNALS: blocked_network_hosts={blocked}; broker_misses={misses}; tool_calls={ntools}; tool_errors={nerr}; memory_loaded={ml}; memory_notes_opened={mo}
SAMPLE TOOL ERRORS:
{errs}

AGENT FINAL REPLY:
{final}
"""


def evidence(d: Path, cond: str):
    inner = [p for p in d.iterdir() if p.is_dir() and (p / "verifier").exists()]
    if not inner or not (inner[0] / "verifier/reward.json").exists():
        return None
    inner = inner[0]
    slug = d.name[len(cond) + 2:].rsplit("__a", 1)[0]
    ins_p = ROOT / "tasks" / slug / "instruction.md"
    instruction = ins_p.read_text() if ins_p.exists() else ""
    rp = inner / "agent/replay"

    def lines(n):
        p = rp / n
        return [json.loads(x) for x in p.read_text().splitlines() if x.strip()] if p.exists() else []

    blocked = sorted({b.get("host", "?") for b in lines("blocked.jsonl")})
    misses = [b for b in lines("broker.jsonl") if b.get("source") == "miss"]
    sess = sorted(glob.glob(str(inner / "agent/sessions/projects/*/*.jsonl")))
    tl, _, final = parse_session(sess[0], instruction) if sess else ([], [], "")
    tools = [x for x in tl if x["k"] == "tool"]
    errs = [x for x in tools if x["error"] or "error connecting" in x["result"] or "Could not resolve" in x["result"]]
    rw = json.load(open(inner / "verifier/reward.json"))
    return {
        "condition": cond, "slug": slug, "blocked": blocked, "n_miss": len(misses), "n_tools": len(tools), "n_err": len(errs),
        "reward": rw, "instruction": instruction, "final": final[:1500],
        "errs": "\n".join(f"- {x['name']}: {x['result'][:200]!r}" for x in errs[:5]) or "(none)",
    }


def ask(ev):
    p = PROMPT.format(instruction=ev["instruction"][:1500], blocked=ev["blocked"], misses=ev["n_miss"], ntools=ev["n_tools"],
                      nerr=ev["n_err"], ml=ev["reward"].get("memory_loaded"), mo=ev["reward"].get("memory_notes_opened"),
                      errs=ev["errs"], final=ev["final"])
    r = subprocess.run(["claude", "-p", "--model", MODEL, "--output-format", "text"], input=p, capture_output=True, text=True,
                       cwd="/tmp", timeout=180)
    txt = r.stdout.strip()
    try:
        return json.loads(txt[txt.index("{"): txt.rindex("}") + 1])
    except Exception:
        import re
        m = re.search(r'"verdict"\s*:\s*"(\w+)"', txt)  # truncated / extra text around otherwise fine JSON
        if m:
            sv = re.search(r'"severity"\s*:\s*"(\w+)"', txt)
            rs = re.search(r'"reason"\s*:\s*"([^"]*)', txt)
            return {"verdict": m.group(1), "severity": sv.group(1) if sv else "?", "reason": rs.group(1) if rs else txt[:200]}
        return {"verdict": "parse_error", "severity": "?", "reason": txt[:200] or r.stderr[:200]}


def main():
    cache = json.load(open(OUT)) if OUT.exists() else {}
    todo = []
    for cond in CONDITIONS:
        for d in sorted(glob.glob(str(JOBS / f"{cond}__*__a1"))):
            ev = evidence(Path(d), cond)
            if ev is None:
                continue
            key = f"{cond}__{ev['slug']}"
            if key in cache and cache[key].get("verdict") != "parse_error":
                continue
            todo.append((key, ev))
    print(len(todo), "to check")
    with cf.ThreadPoolExecutor(8) as ex:
        futs = {ex.submit(ask, ev): (k, ev) for k, ev in todo}
        for i, f in enumerate(cf.as_completed(futs), 1):
            k, ev = futs[f]
            v = f.result()
            cache[k] = {**v, "blocked": ev["blocked"], "n_miss": ev["n_miss"], "n_err": ev["n_err"], "n_tools": ev["n_tools"]}
            if i % 20 == 0:
                OUT.write_text(json.dumps(cache, indent=1))
                print(i, flush=True)
    OUT.write_text(json.dumps(cache, indent=1))
    from collections import Counter
    print(Counter((v["verdict"], v["severity"]) for v in cache.values()))


if __name__ == "__main__":
    main()
