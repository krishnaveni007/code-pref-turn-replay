"""Phase 0 item 5: multi-turn restore prototype (plain Docker, laid out like Harbor's claude-code agent).

  python -I phase0/prototype/run_prototype.py POINT_ID OUT_DIR [--pool DIR] [--model M] [--canary TOKEN] [--dry]

Layout mirrors Harbor (reports/harbor_recon.md): repo at /app, CLAUDE_CONFIG_DIR=/logs/agent/sessions (slug -app),
our hooks via --settings, repo MCP off (--strict-mcp-config), repo-shipped hooks stripped. The session JSONL comes from
the pool's tools/make_history.py (context_line_range, cwd -> /app). Auth: CLAUDE_CODE_OAUTH_TOKEN passed by env only.
Outputs in OUT_DIR: stream.jsonl, stderr.txt, logs/agent/hooks.log, summary.json (no secrets, no message text).
"""

from __future__ import annotations

import argparse
import json
import os
import shutil
import subprocess
import time
import uuid
from pathlib import Path

HERE = Path(__file__).resolve().parent
IMAGE = "turn-replay-eval:cc2.1.273"
ENV_FILE = Path("/Users/krishnaveni/Desktop/code-preference-user-simulator/swe-together/SWE-Together-main/.env")


def token() -> str:
    if os.environ.get("CLAUDE_CODE_OAUTH_TOKEN"):
        return os.environ["CLAUDE_CODE_OAUTH_TOKEN"]
    for line in ENV_FILE.read_text().splitlines():
        k, _, v = line.strip().partition("=")
        if k == "CLAUDE_CODE_OAUTH_TOKEN" and v:
            return v.strip().strip("\"'")
    raise SystemExit("CLAUDE_CODE_OAUTH_TOKEN not found")


def strip_repo_hooks(app: Path) -> list[str]:
    removed = []
    for f in [app / ".claude/settings.json", app / ".claude/settings.local.json"]:
        if f.exists():
            d = json.loads(f.read_text())
            if "hooks" in d:
                removed.append(f"{f.relative_to(app)}: {sorted(d['hooks'])}")
                d.pop("hooks")
                f.write_text(json.dumps(d, indent=2))
    return removed


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("point_id")
    ap.add_argument("out")
    ap.add_argument("--pool", default=str(Path.home() / "Downloads/pref_eval_v5"))
    ap.add_argument("--cache", required=True, help="repo clone cache dir for materialize.py")
    ap.add_argument("--model", default="claude-sonnet-5-5[1m]")
    ap.add_argument("--canary")
    ap.add_argument("--dry", action="store_true")
    ap.add_argument("--timeout", type=int, default=1800)
    a = ap.parse_args()
    pool, out = Path(a.pool), Path(a.out).resolve()
    if out.exists():
        shutil.rmtree(out)
    (out / "logs/agent/sessions/projects/-app").mkdir(parents=True)
    tools = pool / "tools"
    subprocess.run(["python3", "-I", str(tools / "materialize.py"), a.point_id, str(out / "app"), "--cache", a.cache,
                    "--check"], check=True)
    removed = strip_repo_hooks(out / "app")
    sid = str(uuid.uuid4())
    sess = out / f"logs/agent/sessions/projects/-app/{sid}.jsonl"
    subprocess.run(["python3", "-I", str(tools / "make_history.py"), a.point_id, str(sess), "--cwd", "/app",
                    "--session-id", sid], check=True)
    n_hist = sum(1 for _ in open(sess))
    pt = next(json.loads(l) for l in open(pool / "eval_points.jsonl") if json.loads(l)["id"] == a.point_id)
    (out / "prompt.txt").write_text(pt.get("slash_expansion") or pt["user_message"])
    shutil.copy(HERE / "hook.py", out / "logs/agent/hook.py")
    hook = [{"hooks": [{"type": "command", "command": "python3 /logs/agent/hook.py"}]}]
    settings = {"hooks": {"SessionStart": hook, "UserPromptSubmit": hook, "Stop": hook}}
    (out / "logs/agent/settings.json").write_text(json.dumps(settings, indent=1))
    claude = ["claude", "--resume", sid, "-p", "--output-format", "stream-json", "--verbose", "--model", a.model,
              "--permission-mode", "bypassPermissions", "--settings", "/logs/agent/settings.json", "--strict-mcp-config"]
    script = " ".join(f"'{x}'" if "[" in x else x for x in claude) + " < /run/prompt.txt"
    cmd = ["docker", "run", "--rm", "-e", "CLAUDE_CODE_OAUTH_TOKEN", "-e", "CLAUDE_CONFIG_DIR=/logs/agent/sessions",
           *(["-e", f"TRE_CANARY={a.canary}"] if a.canary else []),
           "-v", f"{out / 'app'}:/app", "-v", f"{out / 'logs'}:/logs", "-v", f"{out / 'prompt.txt'}:/run/prompt.txt:ro",
           "-w", "/app", IMAGE, "bash", "-lc", script]
    meta = dict(point_id=a.point_id, image=IMAGE, model=a.model, session_id=sid, history_lines=n_hist,
                repo_hooks_removed=removed, script=script, canary=a.canary)
    if a.dry:
        print(json.dumps(meta, indent=1))
        return
    env = dict(os.environ, CLAUDE_CODE_OAUTH_TOKEN=token())
    t0 = time.time()
    with open(out / "stream.jsonl", "w") as f, open(out / "stderr.txt", "w") as fe:
        rc = subprocess.run(cmd, stdout=f, stderr=fe, env=env, timeout=a.timeout).returncode
    meta.update(rc=rc, seconds=round(time.time() - t0), session_lines_after=sum(1 for _ in open(sess)))
    ev = [json.loads(l) for l in open(out / "stream.jsonl") if l.startswith("{")]
    init = next((e for e in ev if e.get("type") == "system" and e.get("subtype") == "init"), {})
    res = next((e for e in reversed(ev) if e.get("type") == "result"), {})
    first_asst = next((e for e in ev if e.get("type") == "assistant"), {})
    u = (first_asst.get("message") or {}).get("usage") or {}
    hooks = [json.loads(l) for l in open(out / "logs/agent/hooks.log")] if (out / "logs/agent/hooks.log").exists() else []
    meta.update(
        init_session_id=init.get("session_id"), init_model=init.get("model"), init_cwd=init.get("cwd"),
        init_version=init.get("claude_code_version"), init_mcp_servers=init.get("mcp_servers"),
        init_skills=init.get("skills"), init_slash_commands=init.get("slash_commands"), init_n_tools=len(init.get("tools") or []),
        first_call_input_tokens=u.get("input_tokens"), first_call_cache_creation=u.get("cache_creation_input_tokens"),
        first_call_cache_read=u.get("cache_read_input_tokens"),
        result_is_error=res.get("is_error"), result_subtype=res.get("subtype"), num_turns=res.get("num_turns"),
        cost_usd=res.get("total_cost_usd"), canary_in_result=bool(a.canary) and a.canary in (res.get("result") or ""),
        hook_events=[(h["event"], h.get("source"), h["session_id"] == init.get("session_id")) for h in hooks],
        user_prompt_hash_matches=any(h["event"] == "UserPromptSubmit" and h["prompt_len"] == len((out / "prompt.txt").read_text().strip())
                                     for h in hooks),
        tool_calls=[b.get("name") for e in ev if e.get("type") == "assistant"
                    for b in (e.get("message") or {}).get("content", []) if b.get("type") == "tool_use"],
    )
    (out / "summary.json").write_text(json.dumps(meta, indent=1))
    print(json.dumps(meta, indent=1))


if __name__ == "__main__":
    main()
