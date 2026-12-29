"""The refinement prompt of Personalized Skills (arXiv 2608.10319v3, Figure 6), extracted from the paper's PDF.

`pskills_skill` uses the published prompt word for word. The repo does not carry the paper's text: the builder calls
`fetch` the first time it needs the prompt, which downloads the PDF from arXiv, undoes its line wrapping and writes the
prompt to cache/ (gitignored). The text is checked against a fixed hash before it is written, so every runner uses the
same prompt.
"""

from __future__ import annotations

import hashlib
import io
import os
import re
import threading
import urllib.request
from pathlib import Path

SHA = "99bfa28cf031"  # tre.aux.prompt_hash of the extracted text
URL = "https://arxiv.org/pdf/2608.10319v3"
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


def extract(pdf: bytes) -> str:
    from pypdf import PdfReader

    pages = [p.extract_text() or "" for p in PdfReader(io.BytesIO(pdf)).pages]
    page = next((t for t in pages if START in t and END in t), None)
    if page is None:
        raise RuntimeError(f"the refinement prompt was not found in the PDF ({URL})")
    return unwrap(page.split(START, 1)[1].split(END, 1)[0])


def fetch(out: Path, pdf: bytes | None = None) -> Path:
    if pdf is None:
        with urllib.request.urlopen(URL, timeout=60) as r:  # noqa: S310 - fixed https URL
            pdf = r.read()
    text = extract(pdf)
    if (got := hashlib.sha256(text.encode()).hexdigest()[:12]) != SHA:
        raise RuntimeError(f"the extracted prompt has hash {got}, expected {SHA}: check the pypdf version (uv.lock)")
    out.parent.mkdir(parents=True, exist_ok=True)
    tmp = out.with_suffix(f".tmp{os.getpid()}.{threading.get_ident()}")  # users are built in parallel
    tmp.write_text(text)
    tmp.replace(out)
    return out
