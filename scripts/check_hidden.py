"""Gate 3: the hidden metadata must not be readable by the agent. For each task, build the image and grep the whole
filesystem as the agent user for the point's preference text (label evidence, the statement, the next user message,
and for unprompted points the spans the sanitizer removed). Reports where each needle was found; prints no text.

  uv run python scripts/check_hidden.py [tasks/<slug> ...]   (default: every task under tasks/)
"""

from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

from tre import config

EXCL = "--exclude-dir=proc --exclude-dir=sys --exclude-dir=dev --exclude-dir=usr --exclude-dir=lib"


def needles(task: Path) -> dict[str, str]:
    h = json.loads((task / "tests" / "point.json").read_text())
    out = {f"evidence[{i}]": lab["evidence"] for i, lab in enumerate(h["labels"]) if len(lab["evidence"]) >= 12}
    for k in ("content", "next_user_message"):
        t = " ".join((h.get(k) or "").split())
        if len(t) >= 20:
            out[k] = t[:60]
    if h["trigger"] == "unprompted":
        f = config.SANITIZED / (h["point_id"].replace("swechat::", "").replace("::", "__") + ".json")
        if f.exists():
            for i, s in enumerate(json.loads(f.read_text())["generation"].get("removed_spans") or []):
                if len(s) >= 12:
                    out[f"removed_span[{i}]"] = s[:60]
    return out


def check(task: Path) -> dict:
    tag = f"tre-hidden-{task.name}"
    subprocess.run(["docker", "build", "-q", "-t", tag, str(task / "environment")], check=True, capture_output=True)
    found = {}
    for name, s in needles(task).items():
        # whitespace-normalised search: messages may be wrapped differently on disk
        r = subprocess.run(["docker", "run", "--rm", "-e", f"NEEDLE={s}", "--entrypoint", "bash", tag, "-c",
                            f'grep -rlF {EXCL} -e "$NEEDLE" / 2>/dev/null | head -5'], capture_output=True, text=True)
        found[name] = [x for x in r.stdout.splitlines() if x]
    subprocess.run(["docker", "rmi", "-f", tag], capture_output=True)
    return {"task": task.name, "needles": len(found), "found": {k: v for k, v in found.items() if v}}


def main() -> None:
    tasks = [Path(a) for a in sys.argv[1:]] or sorted(p for p in (config.REPO / "tasks").iterdir() if p.is_dir())
    rows = [check(t) for t in tasks]
    for r in rows:
        print(json.dumps(r))
    out = config.REPORTS / "gate3"
    out.mkdir(parents=True, exist_ok=True)
    (out / "hidden_check.jsonl").write_text("".join(json.dumps(r) + "\n" for r in rows))


if __name__ == "__main__":
    main()
