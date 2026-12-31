"""Advance the pool's HEAD to the session's last pushed commit when the evidence says that was the real HEAD.

Gate 2 decision (2026-12-02). The pool sets HEAD to `head_commit_at_turn` (or `start_commit`) and keeps later
session commits as uncommitted changes. For a point, HEAD is advanced to C when all hold:
  1. C is the last commit the transcript shows before the replay turn (from `git commit` output or a push line);
  2. C is on GitHub (present in the repo clone) and the pool's HEAD is an ancestor of C;
  3. the reconstructed working tree differs from C in fewer files than from the pool's HEAD.
The working tree is not touched (`git reset --mixed`): only HEAD and the index move, so `git status` / `git diff`
show what the developer would have seen. On the eval set (v6) this advances 20 Claude Code points.
File comparison uses blob hashes (start_commit tree + the state's files vs `git ls-tree`), so no blobs are fetched.
"""

from __future__ import annotations

import hashlib
import json
import os
import subprocess
from dataclasses import asdict, dataclass
from pathlib import Path

from tre import config
from tre.replay import recordings


@dataclass(frozen=True)
class Advance:
    pool_head: str
    target: str
    commits_ahead: int
    files_vs_pool_head: int
    files_vs_target: int

    def as_dict(self) -> dict:
        return asdict(self)


def _g(repo: Path, *a: str) -> str | None:
    r = subprocess.run(["git", "-C", str(repo), *a], capture_output=True, text=True,
                       env=dict(os.environ, GIT_TERMINAL_PROMPT="0", GIT_NO_LAZY_FETCH="1"))
    return r.stdout.strip() if r.returncode == 0 else None


def _tree(repo: Path, commit: str) -> dict[str, str] | None:
    out = _g(repo, "ls-tree", "-r", "--full-tree", commit)
    if out is None:
        return None
    return {line.split("\t", 1)[1]: line.split()[2] for line in out.splitlines() if "\t" in line}


def _blob(text: str) -> str:
    b = text.encode("utf-8")
    return hashlib.sha1(b"blob %d\0" % len(b) + b).hexdigest()


def last_commit_before_turn(point) -> str | None:
    lines = recordings.read_transcript(config.pool_dir() / "transcripts" / f"{point.session_id}.jsonl")
    last = None
    for e in lines[: point.turn_line_range[0]]:
        c = (e.get("message") or {}).get("content") if isinstance(e.get("message"), dict) else None
        for b in c if isinstance(c, list) else []:
            if isinstance(b, dict) and b.get("type") == "tool_result":
                t = recordings.result_text(b)[0]
                for m in recordings.COMMIT_OUT.finditer(t):
                    last = m.group(2)
                for m in recordings.PUSH_RE.finditer(t):
                    last = m.group(2)
    return last


def load_state(point_id: str) -> dict:
    with open(config.pool_for(point_id) / "eval_states.jsonl", encoding="utf-8") as f:
        for line in f:
            if point_id in line[:200]:
                d = json.loads(line)
                if d["id"] == point_id:
                    return d
    raise KeyError(point_id)


def decide(point, clone: Path) -> Advance | None:
    """The advance for this point, or None (rule in the module docstring). `clone` = blobless clone of the repo."""
    if point.agent != "Claude Code":
        return None
    last = last_commit_before_turn(point)
    pool_head = point.head_commit_at_turn or point.start_commit
    if not last or pool_head.startswith(last):
        return None
    target = _g(clone, "rev-parse", "-q", "--verify", f"{last}^{{commit}}")
    if not target or target == pool_head:
        return None
    if _g(clone, "merge-base", "--is-ancestor", pool_head, target) is None:
        return None
    state = load_state(point.point_id)
    t0, th, tt = (_tree(clone, c) for c in (state["start_commit"], pool_head, target))
    if not (t0 is not None and th is not None and tt is not None):
        return None
    work = dict(t0)
    for path, content in state["files"].items():
        if content is None:
            work.pop(path, None)
        else:
            work[path] = _blob(content)

    def ndiff(t: dict[str, str]) -> int:
        return sum(work.get(k) != t.get(k) for k in set(work) | set(t))

    dh, dt = ndiff(th), ndiff(tt)
    if dt >= dh:
        return None
    ahead = int(_g(clone, "rev-list", "--count", f"{pool_head}..{target}") or 0)
    return Advance(pool_head=pool_head, target=target, commits_ahead=ahead, files_vs_pool_head=dh, files_vs_target=dt)


def apply(repo: Path, adv: Advance) -> None:
    """Move HEAD and the index of the materialized repo to the target; the working tree is unchanged."""
    if _g(repo, "rev-parse", "HEAD") != adv.pool_head:
        raise RuntimeError(f"{repo}: HEAD is not the pool's HEAD {adv.pool_head[:10]}")
    r = subprocess.run(["git", "-C", str(repo), "reset", "-q", "--mixed", adv.target], capture_output=True, text=True)
    if r.returncode != 0:
        raise RuntimeError(f"git reset to {adv.target[:10]} failed: {r.stderr.strip()}")
