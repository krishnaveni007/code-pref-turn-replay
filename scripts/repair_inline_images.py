#!/usr/bin/env python3
"""Codex sessions keep screenshots as `[{"type": "input_image", "image_url": "data:...;base64,..."}]` *text* inside a tool
result, which costs ~1M tokens per picture and overflows the restored conversation. Turns each into a real image block,
or a short placeholder where the picture no longer decodes (anonymisation wrote REDACTED into the base64).

  python scripts/repair_inline_images.py <task slug> ... [--apply]
"""
from __future__ import annotations

import base64
import io
import json
import re
import sys
from pathlib import Path

from PIL import Image

TASKS = Path(__file__).resolve().parents[1] / "tasks"
URL = re.compile(r"data:(image/[a-z]+);base64,(.*)", re.S)
LOST = {"type": "text", "text": "[screenshot not available]"}


def block(url: str) -> dict:
    m = URL.fullmatch(url)
    try:
        raw = base64.b64decode(m.group(2), validate=True)
        Image.open(io.BytesIO(raw)).load()  # a full decode: the API rejects a damaged picture
    except Exception:
        return LOST
    return {"type": "image", "source": {"type": "base64", "media_type": m.group(1), "data": m.group(2)}}


def convert(text: str) -> list[dict] | None:
    if "input_image" not in text[:200]:
        return None
    try:
        items = json.loads(text)
    except ValueError:
        return [LOST]
    return [block(x["image_url"]) if x.get("type") == "input_image" else {"type": "text", "text": x.get("text") or "-"}
            for x in items]


def main() -> None:
    apply = "--apply" in sys.argv
    for slug in (a for a in sys.argv[1:] if not a.startswith("--")):
        for f in (TASKS / slug / "environment/session").glob("*.jsonl"):
            out, n = [], {"image": 0, "text": 0}
            for line in f.read_text().splitlines():
                d = json.loads(line)
                c = d["message"].get("content") if isinstance(d.get("message"), dict) else None
                hit = False
                for b in c if isinstance(c, list) else []:
                    if b.get("type") != "tool_result":
                        continue
                    t = b["content"]
                    if isinstance(t, list) and len(t) == 1 and t[0].get("type") == "text":
                        t = t[0]["text"]
                    new = convert(t) if isinstance(t, str) else None
                    if new:
                        b["content"], hit = new, True
                        for x in new:
                            n[x["type"]] += 1
                out.append(json.dumps(d, ensure_ascii=False) if hit else line)
            print(slug, f.name, "images kept", n["image"], "placeholders/text", n["text"], "chars", f.stat().st_size, "->", sum(map(len, out)))
            if apply:
                f.write_text("\n".join(out) + "\n")


if __name__ == "__main__":
    main()
