"""Phase 0: audit the reconstruction pool (pref_eval_v5 release) against package_eval_v5 (no model calls).

  python -I phase0/pool_audit.py [POOL_DIR]      # default ~/Downloads/pref_eval_v5 or $TRE_POOL

Checks: statement -> harness point coverage, pilot coverage, field agreement (user, repo, session, turn), whether the
pool's replay message equals the message found by our content anchor, sanitized-message availability, verification
grades, context features (/clear, compaction, slash), state sizes. Writes reports/pool_audit.csv (one row per
statement/point pair). Message texts are never printed.
"""

from __future__ import annotations

import collections as C
import csv
import json
import os
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
from common import REPORTS, anchored_points, norm  # noqa: E402

POOL = Path(sys.argv[1] if len(sys.argv) > 1 else os.environ.get("TRE_POOL", Path.home() / "Downloads/pref_eval_v5"))
PILOT = "Naruto296Mike"


def main() -> None:
    hp = {}
    for line in open(POOL / "eval_points.jsonl", encoding="utf-8"):
        d = json.loads(line)
        hp[d["id"]] = d
    st = {}
    with open(POOL / "eval_states.jsonl", encoding="utf-8") as f:  # 2.1 GB: keep sizes only
        for line in f:
            d = json.loads(line)
            files = d["files"]
            st[d["id"]] = dict(n_files=len(files), n_deleted=sum(v is None for v in files.values()),
                               bytes=sum(len(v) for v in files.values() if v), start_commit=d["start_commit"])
    pseud = {r["user_id"]: r["pseudonym"] for r in csv.DictReader(open(POOL / "prefs/user_ids.csv"))}
    pool_pts = {(p["point_id"], p["statement_id"]): p for p in map(json.loads, open(POOL / "prefs/points.jsonl"))}

    rows, agg = [], C.Counter()
    for p in anchored_points():
        h = hp.get(p["point_id"])
        a = p["anchor"]
        r = dict(point_id=p["point_id"], statement_id=p["statement_id"], user_id=p["user_id"], agent=p["agent"],
                 trigger=p["trigger"], pkg_status=p["reconstruction_status"], in_pool=h is not None,
                 has_state=p["point_id"] in st)
        if h is None:
            rows.append(r)
            continue
        pp = pool_pts.get((p["point_id"], p["statement_id"]), {})
        um = norm(h.get("slash_expansion") or h["user_message"]) if h.get("user_message_kind") == "slash" else norm(h["user_message"])
        anc = norm(a.get("replay_text", ""))
        r.update(
            pool_status=h["verification"]["status"],
            status_agrees=h["verification"]["status"] == p["reconstruction_status"],
            user_agrees=pseud.get(p["user_id"]) == h["user"],
            repo_agrees=h["repo"] == p["repo_id"],
            session_agrees=h["session_id"] == p["session_id"],
            turn_agrees=h["turn_index"] == p["replay_turn"],
            stmt_listed=any(s["statement_id"] == p["statement_id"] for s in h.get("pref_statements", [])),
            n_statements_at_point=len(h.get("pref_statements", [])),
            user_message_kind=h["user_message_kind"],
            # does the pool's replay message equal what our content anchor found in conversations.parquet?
            anchor_status=a["status"],
            anchor_matches=bool(anc) and (norm(h["user_message"])[:200] in anc or anc[:200] in norm(h["user_message"])),
            # unprompted: is the replay message still the raw statement (i.e. NOT sanitized)?
            msg_is_raw_content=norm(p["content"])[:120] in norm(h["user_message"]),
            next_is_statement=(p["trigger"] == "correction" and norm(p["content"])[:120] in norm(h.get("next_user_message", ""))),
            cleared_before_turn=h.get("cleared_before_turn"), compacted=h.get("compacted_in_context"),
            head_commit=bool(h.get("head_commit_at_turn")), start_method=h.get("start_method"),
            n_changed_files=h.get("n_changed_files"), original_n_tool_calls=h.get("original_n_tool_calls"),
            original_n_subagent_calls=h.get("original_n_subagent_calls"),
            context_lines=(h["context_line_range"][1] - h["context_line_range"][0]) if h.get("context_line_range") else None,
            state_files=st.get(p["point_id"], {}).get("n_files"), state_bytes=st.get(p["point_id"], {}).get("bytes"),
            cli_version_pool=pp.get("cli_version"), model_pool=pp.get("model"),
            transcript=(POOL / "transcripts" / f"{h['session_id']}.jsonl").exists(),
        )
        rows.append(r)

    REPORTS.mkdir(exist_ok=True)
    keys = list(dict.fromkeys(k for r in rows for k in r))
    with open(REPORTS / "pool_audit.csv", "w", newline="") as f:
        w = csv.DictWriter(f, keys)
        w.writeheader()
        w.writerows(rows)

    def summ(rs, label):
        n = len(rs)
        inp = [r for r in rs if r["in_pool"]]
        print(f"== {label}: statements {n}, harness points {len({r['point_id'] for r in rs})}, in pool {len(inp)}, "
              f"state {sum(r['has_state'] for r in rs)}")
        for k in ["status_agrees", "user_agrees", "repo_agrees", "session_agrees", "turn_agrees", "stmt_listed",
                  "anchor_matches", "transcript", "cleared_before_turn", "compacted", "head_commit"]:
            print(f"   {k}: {sum(bool(r.get(k)) for r in inp)}/{len(inp)}")
        unp = [r for r in inp if r["trigger"] == "unprompted"]
        cor = [r for r in inp if r["trigger"] == "correction"]
        print(f"   unprompted replay msg = raw statement (unsanitized): {sum(r['msg_is_raw_content'] for r in unp)}/{len(unp)}")
        print(f"   correction next_user_message = statement: {sum(r['next_is_statement'] for r in cor)}/{len(cor)}")
        print("   pool status:", C.Counter(r["pool_status"] for r in inp).most_common())
        print("   msg kind:", C.Counter(r["user_message_kind"] for r in inp).most_common())
        print("   anchor status of mismatches:", C.Counter(r["anchor_status"] for r in inp if not r["anchor_matches"]).most_common())
        print("   multi-statement points:", sorted({r["point_id"][-12:] for r in inp if r["n_statements_at_point"] > 1}))
        print("   subagent calls in original turn >0:", sum((r["original_n_subagent_calls"] or 0) > 0 for r in inp))
        sb = sorted(r["state_bytes"] or 0 for r in inp)
        print(f"   state bytes median {sb[len(sb)//2]:,} max {sb[-1]:,}; changed files median "
              f"{sorted(r['n_changed_files'] or 0 for r in inp)[len(inp)//2]}")

    summ(rows, "all")
    summ([r for r in rows if r["agent"] == "Claude Code"], "Claude Code")
    summ([r for r in rows if r["user_id"] == PILOT], "pilot " + PILOT)
    print("repos (pilot):", C.Counter(hp[r["point_id"]]["repo"] for r in rows if r["user_id"] == PILOT and r["in_pool"]))


if __name__ == "__main__":
    main()
