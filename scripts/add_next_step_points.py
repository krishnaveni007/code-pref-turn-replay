"""Four corrections replayed one message later, as unprompted turns.

In these turns the developer's pushback was an instruction for the next step, which the agent had no chance to follow
yet. The new point starts at that next message, reworded by hand (agreed 2026-12-31) so it no longer states the
preference. Reads the reconstruction pool and never changes it; writes, all gitignored (participant text):

  cache/extra_pool/        eval_points.jsonl, eval_states.jsonl, prefs/points.jsonl for the new points, and links to the
                           pool's transcripts/ and tools/. `load_points()` and the task builder read it next to the pool.
  cache/sanitized/*.json   must already hold each new point's `sanitized_message` (the reworded message) and
                           `preference_text` (the developer's own words that were taken out)

  uv run python scripts/add_next_step_points.py [--tasks]     --tasks also (re)builds the four tasks
"""

from __future__ import annotations

import json
import os
import subprocess
import sys

from tre import config
from tre.data import load_points
from tre.data.loader import sanitized_file
from tre.judge import evidence
from tre.replay import native
from tre.tasks import make_task, slug

# point_id prefix, replay turn of the correction, replay class of the next turn (phase0 rules), start commit when the
# recorded state is wrong and (branch, commit origin has for it) when the transcript format does not record the branch.
# 019e65c0 had just pushed 63e10121 to its PR branch, and the pool's state lags that commit by about 110 files.
# ses_3092 was on github-action-work, one commit ahead of the last remote state the session printed.
MOVES = [("390eb1d0", 1, "fixable_git", None, None),
         ("8a05cca1", 0, "clean", None, None),
         ("019e65c0", 8, "fixable_git", "63e101212d532013b90c74b830fbe06c3eeaa43e", ("t3code/implement-tasks-282-283", "63e10121")),
         ("ses_30923b961ffe", 33, "clean", None, ("github-action-work", "ee41f51"))]

# 019e65c0: the repo's CI gate, as in the user's other fogodev tasks, plus cargo-llvm-cov, because the original agent
# ran `cargo xtask ci coverage` in this turn. Its native half runs; the wasm half also needs clang 22 and Chrome.
FOGODEV_TOOLS = """# the repo's own CI gate (cargo xci) formats with nightly and builds the GTK desktop adapter; coverage needs llvm-cov
RUN apt-get update -qq && apt-get install -y -qq --no-install-recommends libglib2.0-dev libgtk-3-dev libwebkit2gtk-4.1-dev libxdo-dev >/dev/null && rm -rf /var/lib/apt/lists/*
USER agent
RUN rustup component add llvm-tools-preview >/dev/null 2>&1 && rustup toolchain install nightly --profile minimal --component rustfmt,llvm-tools-preview >/dev/null 2>&1 && cargo +nightly fmt --version
RUN curl -fsSL https://github.com/cargo-bins/cargo-binstall/releases/latest/download/cargo-binstall-$(uname -m)-unknown-linux-musl.tgz | tar xz -C /home/agent/.cargo/bin \\
 && cargo binstall -y --no-symlinks --disable-strategies compile leptosfmt@0.1.33 dioxus-cli@0.7.9 cargo-nextest cargo-insta cargo-llvm-cov > /tmp/binstall.log 2>&1; tail -5 /tmp/binstall.log; true
USER root
"""


def rows(path, key, ids) -> dict:
    out = {}
    with open(path, encoding="utf-8") as f:
        for line in f:
            if any(i in line[:300] for i in ids):
                d = json.loads(line)
                if d[key] in ids:
                    out[d[key]] = d
    return out


def raw_range(p, pool, start: int, end: int) -> tuple[int, int]:
    """Line range in the recorded transcript of the converted range [start, end)."""
    if p.agent == "Claude Code":
        return start, end
    conv = {"Codex": native.codex, "OpenCode": native.opencode}[p.agent]
    idx = conv(pool / "transcripts" / f"{p.session_id}.jsonl", p.session_id)[1]
    a = p.turn_line_range[1]
    assert idx[a] == start, f"{p.point_id}: the next message is not where the turn ends"
    return a, next((r for r in range(a + 1, len(idx)) if idx[r] >= end), len(idx))


def text(line: dict) -> str:
    c = line["message"]["content"]
    return c if isinstance(c, str) else "\n".join(b["text"] for b in c if b.get("type") == "text")


def main() -> None:
    pool, out = config.pool_dir(), config.EXTRA_POOL
    base = {p.point_id: p for p in load_points(pool)}
    old = {next(i for i in base if i.startswith("swechat::" + pre) and i.endswith(f"::t{t}")): (cls, commit, branch)
           for pre, t, cls, commit, branch in MOVES}
    harness = rows(pool / "eval_points.jsonl", "id", old)
    states = rows(pool / "eval_states.jsonl", "id", old)
    prefs = rows(pool / "prefs" / "points.jsonl", "point_id", old)
    H, T, P = [], [], []
    for i, (cls, commit, branch) in old.items():
        p, n = base[i], native.claude_lines(base[i], pool)
        lines = [x if isinstance(x, dict) else {} for x in n.lines]
        s, e = n.turn_range
        ups = [j for j in range(e, len(lines)) if lines[j] and evidence.is_user_prompt(lines[j])]
        assert ups[0] == e and not any(x.get("isCompactSummary") for x in lines[s:e]), i
        end = ups[1] if len(ups) > 1 else len(lines)
        turn, new = evidence.turn(lines[e + 1:end]), f"swechat::{p.session_id}::t{p.replay_turn + 1}"
        calls = [b["name"] for x in lines[e + 1:end] if isinstance((x.get("message") or {}).get("content"), list)
                 for b in x["message"]["content"] if isinstance(b, dict) and b.get("type") == "tool_use"]
        rng = raw_range(p, pool, e, end)
        h, st = dict(harness[i]), dict(states[i])
        if commit:
            h |= {"start_commit": commit, "head_commit_at_turn": None}
            st |= {"start_commit": commit, "files": {}}
        elif edited := [c for c in evidence_edits(lines[s:e])]:
            raise SystemExit(f"{i}: the turn being skipped edited {edited}; its state must be rebuilt first")
        h |= {"id": new, "turn_index": p.replay_turn + 1, "turn_time": lines[e]["timestamp"],
              "user_message": p.next_user_message, "slash_expansion": None, "turn_line_range": list(rng),
              "original_agent_reply": turn["final_reply"], "original_n_tool_calls": len(calls),
              "original_n_subagent_calls": sum(c in ("Agent", "Task") for c in calls),
              "next_user_message": text(lines[ups[1]]) if len(ups) > 1 else "",
              "n_changed_files": len(st["files"]), "changed_files": sorted(st["files"]),
              "derived_from": i, "start_branch": (branch or [None])[0],
              "start_pushed": (branch or [None, None])[1],
              "replay_class": cls, "cc_native_covered": p.cc_native_covered}
        if h.get("context_line_range"):
            h["context_line_range"] = [h["context_line_range"][0], rng[0]]
        H.append(h)
        T.append({"id": new} | {k: v for k, v in st.items() if k != "id"})
        P.append(prefs[i] | {"point_id": new, "replay_turn": p.replay_turn + 1, "trigger": "unprompted"})
        assert sanitized_file(new).exists(), f"{sanitized_file(new)} is missing (the reworded message)"
        print(i[9:17], f"t{p.replay_turn} -> t{p.replay_turn + 1}", cls, "start", h["start_commit"][:10],
              "calls", len(calls))
    (out / "prefs").mkdir(parents=True, exist_ok=True)
    for d in ("transcripts", "tools"):
        if (out / d).is_symlink():
            (out / d).unlink()
        os.symlink(pool / d, out / d)
    for name, rs in (("eval_points.jsonl", H), ("eval_states.jsonl", T), ("prefs/points.jsonl", P)):
        (out / name).write_text("".join(json.dumps(r) + "\n" for r in rs))
    if "--tasks" in sys.argv:
        build_tasks({h["id"] for h in H})


def build_tasks(ids: set[str]) -> None:
    load_points.cache_clear()
    root = config.REPO / "tasks"
    for p in (x for x in load_points() if x.point_id in ids):
        r = make_task(p, root)
        if r["status"] != "built":
            raise SystemExit(f"{slug(p)}: {r['reason']}")
        if p.user_id == "fogodev":
            df = root / slug(p) / "environment" / "Dockerfile"
            head, sep, tail = df.read_text().partition("USER root\n")
            df.write_text(head + sep + FOGODEV_TOOLS + tail)
        print("built", slug(p))
    subprocess.run([sys.executable, str(config.REPO / "scripts" / "attach_turn_images.py"),
                    *(slug(p) for p in load_points() if p.point_id in ids)], check=True)


def evidence_edits(lines: list[dict]) -> list[str]:
    return [b["name"] for x in lines if isinstance((x.get("message") or {}).get("content"), list)
            for b in x["message"]["content"] if isinstance(b, dict) and b.get("type") == "tool_use"
            and (b["name"] in ("Edit", "Write", "MultiEdit", "NotebookEdit") or "apply_patch" in str(b.get("input")))]


if __name__ == "__main__":
    main()
