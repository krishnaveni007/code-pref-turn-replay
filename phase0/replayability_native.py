"""Phase 0: replayability audit v2 for Claude Code points, on the pool's native transcripts.

Same categories and classes as `replayability.py` (its classifier is reused), but the replayed turn is the pool's
`turn_line_range` and the history is `context_line_range` (what the agent can still see), instead of our content
anchors in conversations.parquet. Subagent (sidechain) tool calls inside the turn count too.
Codex/OpenCode points keep the v1 (parquet) result; their native formats need their own parser (Phase 2).

  python -I phase0/replayability_native.py [POOL_DIR]
Writes reports/replayability.csv (v2; replaces v1 for Claude Code rows, adds `source` = native|parquet).
"""

from __future__ import annotations

import collections as C
import json
import os
import sys
from pathlib import Path

import pandas as pd

sys.path.insert(0, str(Path(__file__).parent))
from common import REPORTS, load_points  # noqa: E402
from replayability import STUB, classify_rows, repo_root  # noqa: E402

POOL = Path(sys.argv[1] if len(sys.argv) > 1 else os.environ.get("TRE_POOL", Path.home() / "Downloads/pref_eval_v5"))
CATS_IN = ["git_remote", "mcp", "browser", "web", "pkg_install", "remote_exec", "docker", "localhost", "abs_outside",
           "claude_home", "env_cred", "user_skill"]
CATS_HIST = ["git_remote", "mcp", "browser", "web", "pkg_install", "remote_exec", "docker", "abs_outside"]


def tool_rows(lines: list[str]) -> pd.DataFrame:
    """tool_use blocks of native Claude Code JSONL lines -> rows shaped like conversations.parquet tool_use rows."""
    out = []
    for i, line in enumerate(lines):
        o = json.loads(line)
        c = (o.get("message") or {}).get("content")
        if o.get("type") != "assistant" or not isinstance(c, list):
            continue
        for x in c:
            if isinstance(x, dict) and x.get("type") == "tool_use":
                inp = x.get("input") or {}
                out.append(dict(turn_number=i, tool_name=x.get("name"), sidechain=bool(o.get("isSidechain")),
                                command=inp.get("command") if isinstance(inp.get("command"), str) else None,
                                file_path=inp.get("file_path") or inp.get("notebook_path"),
                                tool_input_json=json.dumps(inp)[:5000]))
    return pd.DataFrame(out, columns=["turn_number", "tool_name", "sidechain", "command", "file_path", "tool_input_json"])


def main() -> None:
    hp = {d["id"]: d for d in map(json.loads, open(POOL / "eval_points.jsonl", encoding="utf-8"))}
    v1 = pd.read_csv(REPORTS / "replayability.csv")
    v1 = v1[~v1.columns.str.startswith("source")] if "source" in v1 else v1
    rows = []
    for p in load_points():
        if p["agent"] != "Claude Code":
            r = v1[(v1.point_id == p["point_id"])].iloc[0].to_dict() if (v1.point_id == p["point_id"]).any() else {}
            r.update(point_id=p["point_id"], source="parquet")
            rows.append(r)
            continue
        h = hp[p["point_id"]]
        lines = open(POOL / "transcripts" / f"{h['session_id']}.jsonl", encoding="utf-8").read().splitlines()
        a, b = h["turn_line_range"]
        ca, cb = h["context_line_range"]
        tu = tool_rows(lines[ca:b])
        tu["turn_number"] += ca
        fps = [x for x in tool_rows(lines).file_path.dropna() if isinstance(x, str) and x.startswith("/")]
        root = repo_root(fps, p["repo_id"])
        win, his = tu[tu.turn_number >= a], tu[tu.turn_number < a]
        ci, exi = classify_rows(win, root)
        ch, _ = classify_rows(his, root)
        cats = set(ci)
        if "browser" in cats or "docker" in cats:
            cls, reasons = "blocked", sorted(cats & {"browser", "docker"})
        elif cats & STUB:
            cls, reasons = "fixable_stub", sorted(cats & STUB)
        elif "git_remote" in cats:
            cls, reasons = "fixable_git", ["git_remote"]
        else:
            cls, reasons = "clean", []
        rows.append(dict(
            point_id=p["point_id"], user_id=p["user_id"], agent=p["agent"], trigger=p["trigger"], repo_id=p["repo_id"],
            reconstruction_status=p["reconstruction_status"], anchor="pool", source="native", cls=cls,
            reasons=";".join(reasons), repo_root_guess=root, n_tool_calls_in_turn=len(win),
            n_subagent_calls_in_turn=int(win.sidechain.sum()) if len(win) else 0,
            **{f"in_{k}": ci.get(k, 0) for k in CATS_IN}, **{f"hist_{k}": ch.get(k, 0) for k in CATS_HIST},
            mcp_servers_in_turn=";".join(sorted({n.split("__")[1] for n in win.tool_name.dropna() if n.startswith("mcp__")})),
            examples=" || ".join(f"{k}={v}" for k, v in sorted(exi.items())),
            v1_cls=v1.loc[v1.point_id == p["point_id"], "cls"].iloc[0] if (v1.point_id == p["point_id"]).any() else None,
        ))
    df = pd.DataFrame(rows).drop_duplicates("point_id")  # 3 point_ids carry two statements
    df.to_csv(REPORTS / "replayability.csv", index=False)
    print("unique replay points:", len(df))
    print(df.groupby(["agent", "cls"]).size().unstack(fill_value=0))
    cc = df[df.source == "native"]
    print("CC v1 -> v2 class changes:\n", pd.crosstab(cc.v1_cls, cc.cls))
    pil = df[df.user_id == "Naruto296Mike"]
    print("pilot (unique points):", pil.cls.value_counts().to_dict())
    print("reasons CC:", C.Counter(r for x in cc.reasons.dropna() for r in str(x).split(";") if r).most_common())
    print("pilot reasons:", C.Counter(r for x in pil.reasons.dropna() for r in str(x).split(";") if r).most_common())
    print("pilot mcp servers:", C.Counter(s for x in pil.mcp_servers_in_turn.dropna() for s in str(x).split(";") if s))


if __name__ == "__main__":
    main()
