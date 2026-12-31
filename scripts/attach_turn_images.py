#!/usr/bin/env python3
"""Pictures the developer pasted into the replayed message are lost: instruction.md is text only. Puts them in the image
under /home/agent/attachments and appends one line per picture with its path, the way Claude Code itself notes a source.

  python scripts/attach_turn_images.py [<task slug> ...]      (no slug: only list tasks whose message has pictures)
"""
from __future__ import annotations

import base64
import re
import sys

from tre import config
from tre.data import load_points
from tre.replay import recordings
from tre.tasks import slug

TASKS = config.REPO / "tasks"
COPY = "COPY --chown=agent:agent attachments/ /home/agent/attachments/\n"


def images(p) -> list[dict]:
    lines = recordings.read_transcript(config.pool_dir() / "transcripts" / f"{p.session_id}.jsonl")
    start = p.turn_line_range[0]
    for e in lines[start:start + 6]:
        c = (e.get("message") or {}).get("content") if e.get("type") == "user" else None
        found = [b["source"] for b in c if isinstance(b, dict) and b.get("type") == "image"] if isinstance(c, list) else []
        if found:
            return [s for s in found if s.get("type") == "base64"]
    return []


def main() -> None:
    want = set(sys.argv[1:])
    for p in load_points():
        s = slug(p)
        ins = TASKS / s / "instruction.md"
        if not ins.exists() or (want and s not in want) or (not want and "[Image #" not in ins.read_text()):
            continue
        pics, labels = images(p), re.findall(r"\[Image #(\d+)\]", ins.read_text())
        labels = labels or [str(k + 1) for k in range(len(pics))]  # pasted without a marker in the text
        print(s, "labels", labels, "pictures", len(pics), [len(x["data"]) for x in pics])
        if not want or not pics or "/home/agent/attachments" in ins.read_text():
            continue
        assert len(labels) == len(pics), "labels and pictures do not line up"
        d = TASKS / s / "environment"
        (d / "attachments").mkdir(exist_ok=True)
        notes = []
        for n, x in zip(labels, pics):
            name = f"image-{n}.{x['media_type'].split('/')[1]}"
            (d / "attachments" / name).write_bytes(base64.b64decode(x["data"]))
            notes.append(f"[Image #{n}: source: /home/agent/attachments/{name}]")
        ins.write_text(ins.read_text().rstrip("\n") + "\n\n" + "\n".join(notes) + "\n")
        df = d / "Dockerfile"
        head, sep, tail = df.read_text().rpartition("USER agent\nWORKDIR /app")
        assert sep
        df.write_text(head + COPY + sep + tail)
        print("  attached", notes)


if __name__ == "__main__":
    main()
