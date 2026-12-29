"""Extract the refinement prompt of Personalized Skills (arXiv 2608.10319v3, Figure 6) into cache/paper_prompts/.

  uv run --with pypdf==7.4.2 python scripts/fetch_pskills_prompt.py [--pdf paper.pdf]

`pskills_skill` uses the published prompt word for word. The builder reads prompts/pskills_refine_2608.10319v3.md when
it exists; this script is for a checkout without that file (cache/ is gitignored). Only the PDF's line wrapping is
undone. The builder checks the result's hash (tre.builders.pskills.PROMPT_HASH), so every runner uses the same text.
"""

from __future__ import annotations

import argparse
import io
import re
import urllib.request
from pathlib import Path

from tre import config

URL = "https://arxiv.org/pdf/2608.10319v3"
OUT = config.CACHE / "paper_prompts" / "pskills_refine_2608.10319v3.md"
START, END = "Evidence-grounded skill refinement prompt\n", "\nFigure 6:"
NEW_LINE = re.compile(r"- |## |\{\w+\}$|Rules:$|Produce a |Output only |Your job ")  # starts a line of its own


def unwrap(text: str) -> str:
    out: list[str] = []
    for ln in (x.strip() for x in text.strip().splitlines()):
        if not out or NEW_LINE.match(ln) or out[-1].startswith("## ") or re.fullmatch(r"\{\w+\}|Rules:", out[-1]):
            out.append(ln)
        else:
            out[-1] += " " + ln
    return "\n".join(out) + "\n"


def main() -> None:
    from pypdf import PdfReader

    ap = argparse.ArgumentParser()
    ap.add_argument("--pdf", type=Path)
    a = ap.parse_args()
    raw = a.pdf.read_bytes() if a.pdf else urllib.request.urlopen(URL).read()  # noqa: S310 - fixed https URL
    pages = [p.extract_text() or "" for p in PdfReader(io.BytesIO(raw)).pages]
    page = next(t for t in pages if START in t and END in t)
    OUT.parent.mkdir(parents=True, exist_ok=True)
    OUT.write_text(unwrap(page.split(START, 1)[1].split(END, 1)[0]))
    print(OUT)


if __name__ == "__main__":
    main()
