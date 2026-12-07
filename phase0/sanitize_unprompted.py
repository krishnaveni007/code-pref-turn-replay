"""Generate and check sanitized replay messages for unprompted points (preference clause removed).

  python -I phase0/sanitize_unprompted.py [--user U] [--workers 4] [--pool DIR]

Per point: one generation call (prompts/sanitize_unprompted_v2.md) and one independent check call
(prompts/sanitize_check_v2.md), both Claude Sonnet 5.5 via headless `claude -p` (no tools, empty cwd, no session
persistence), plus deterministic checks. Resumable: points with a finished record for the same prompt hashes are skipped.

Outputs:
  cache/sanitized/<slug>.json   full record incl. message texts (gitignored: participant data)
  reports/sanitize_summary.csv  one row per point, flags and sizes only (no message text)

status = ok only if: separable=yes, about_how=yes, check says still_signals=no, removed_other=no, task_intact=yes,
added_content=no,
every removed span is verbatim in the original, the label evidence is gone, and few new words were introduced.
"""

from __future__ import annotations

import argparse
import collections as C
import csv
import hashlib
import json
import os
import re
import subprocess
import sys
import tempfile
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
OUT = REPO / "cache" / "sanitized"
MODEL = "claude-sonnet-5-5"
GEN = REPO / "prompts" / "sanitize_unprompted_v2.md"
CHK = REPO / "prompts" / "sanitize_check_v2.md"
CODEBOOK: dict = {}  # dimension name -> codebook entry (filled in main)
SYSTEM = "You are a careful data editor. Follow the instructions exactly and answer with a single JSON object."
CLAUDE_BIN = os.environ.get("SANITIZE_CLAUDE_BIN", "claude")
CHILD_ENV = {k: v for k, v in os.environ.items()
             if k not in {"CLAUDE_CODE_SDK_HAS_HOST_AUTH_REFRESH", "CLAUDECODE", "CLAUDE_CODE_CHILD_SESSION",
                          "CLAUDE_CODE_ENTRYPOINT", "CLAUDE_CODE_SESSION_ID"}}
STOP = threading.Event()


class UsageLimit(Exception):
    pass


def sha(p: Path) -> str:
    return hashlib.sha256(p.read_bytes()).hexdigest()[:12]


def call(prompt: str, cwd: str) -> tuple[dict, dict]:
    cmd = [CLAUDE_BIN, "-p", "--model", MODEL, "--tools", "", "--system-prompt", SYSTEM, "--no-session-persistence",
           "--disable-slash-commands", "--strict-mcp-config", "--output-format", "json"]
    r = subprocess.run(cmd, input=prompt, capture_output=True, text=True, cwd=cwd, timeout=600, env=CHILD_ENV)
    d = json.loads(r.stdout)
    if d.get("is_error"):
        msg = str(d.get("result") or d.get("api_error_status"))
        if "limit" in msg.lower() and ("hit" in msg.lower() or "reset" in msg.lower()):
            raise UsageLimit(msg)
        raise RuntimeError(msg[:300])
    t = d["result"].strip()
    # the message itself may contain ``` fences, so try the outermost {...} first, then a ```json block
    cands = [t, t[t.find("{"): t.rfind("}") + 1]]
    m = re.match(r"^```(?:json)?\s*([\s\S]*)```$", t)
    if m:
        cands.insert(0, m.group(1))
    obj = None
    for s in cands:
        try:
            obj = json.loads(s)
            break
        except Exception:  # noqa: BLE001
            continue
    if not isinstance(obj, dict):
        raise ValueError(f"unparseable result ({len(t)} chars)")
    return obj, {"models": sorted((d.get("modelUsage") or {}).keys()), "cost_usd": d.get("total_cost_usd")}


def words(s: str) -> list[str]:
    return re.findall(r"\w+", s.lower())


def det_checks(orig: str, gen: dict, evidence: list[str]) -> dict:
    san = gen.get("sanitized_message") or ""
    spans = gen.get("removed_spans") or []
    ow = C.Counter(words(orig))
    new = [w for w in words(san) if ow[w] == 0]
    return dict(
        spans_verbatim=all(s in orig for s in spans) and bool(spans),
        evidence_gone=all(e not in san for e in evidence if e and e in orig),
        shorter=len(san) < len(orig),
        nonempty=bool(san.strip()),
        n_new_words=len(new),
        new_words=new[:10],
    )


def status_of(g: dict, c: dict, d: dict) -> tuple[str, list[str]]:
    why = []
    if g.get("separable") != "yes": why.append("not_separable")
    if g.get("about_how") != "yes": why.append("not_about_how")
    if c.get("still_signals_preference") != "no": why.append(f"still_signals_{c.get('still_signals_preference')}")
    if c.get("task_intact") != "yes": why.append("task_not_intact")
    if c.get("added_content") != "no": why.append("added_content")
    if c.get("removed_other") != "no": why.append("removed_other")
    if not d["spans_verbatim"]: why.append("spans_not_verbatim")
    if not d["evidence_gone"]: why.append("evidence_left")
    if not (d["shorter"] and d["nonempty"]): why.append("empty_or_not_shorter")
    if d["n_new_words"] > 3: why.append("new_words")
    return ("ok" if not why else "flag"), why


def pref_text(p: dict) -> str:
    """Only the labelled (dimension, side) with codebook definitions; `manner` is NOT used, because it paraphrases all
    how-to content of the message (v1 removed other preferences and deliverables because of it)."""
    out = []
    for lab in p["labels"]:
        d = CODEBOOK.get(lab["dimension"], {})
        side = next((s for s in d.get("sides", []) if s["name"] == lab["side"]), {})
        out.append(f"- dimension: {lab['dimension']} ({d.get('definition', '')})\n"
                   f"  tested side: {lab['side']} ({side.get('definition', '')})\n"
                   f"  evidence quote from the message: \"{lab['evidence']}\"")
    return "\n".join(out)


def one(p: dict, h: dict, hashes: dict, cwd: str) -> str:
    slug = p["point_id"].replace("swechat::", "").replace("::", "__")
    f = OUT / f"{slug}.json"
    if f.exists():
        old = json.loads(f.read_text())
        if old.get("prompt_hashes") == hashes and old.get("status") in ("ok", "flag"):
            return "skip"
    if STOP.is_set():
        return "stopped"
    orig = h.get("slash_expansion") or h["user_message"]
    prefs = pref_text(p)
    last = None
    for attempt in range(1, 4):
        try:
            g, gm = call(GEN.read_text().replace("{{preferences}}", prefs).replace("{{message}}", orig), cwd)
            c, cm = call(CHK.read_text().replace("{{preferences}}", prefs).replace("{{original}}", orig)
                         .replace("{{edited}}", g.get("sanitized_message") or ""), cwd)
            d = det_checks(orig, g, [lab["evidence"] for lab in p["labels"]])
            st, why = status_of(g, c, d)
            rec = dict(point_id=p["point_id"], statement_id=p["statement_id"], user_id=p["user_id"], agent=p["agent"],
                       message_kind=h["user_message_kind"], original=orig, generation=g, check=c, deterministic=d,
                       status=st, reasons=why, model=MODEL, models_used=sorted(set(gm["models"] + cm["models"])),
                       cost_usd=(gm["cost_usd"] or 0) + (cm["cost_usd"] or 0), prompt_hashes=hashes, cli=CLAUDE_BIN,
                       attempt=attempt, ts=time.time())
            f.write_text(json.dumps(rec, ensure_ascii=False, indent=1))
            return st
        except UsageLimit as e:
            STOP.set()
            return f"stopped: {e}"
        except Exception as e:  # noqa: BLE001
            last = repr(e)[:300]
            time.sleep(5 * attempt)
    (OUT / f"{slug}.err").write_text(str(last))
    return f"fail: {last}"


def summary(points: list[dict]) -> None:
    rows = []
    for p in points:
        f = OUT / (p["point_id"].replace("swechat::", "").replace("::", "__") + ".json")
        if not f.exists():
            rows.append(dict(point_id=p["point_id"], user_id=p["user_id"], status="missing"))
            continue
        r = json.loads(f.read_text())
        g, c, d = r["generation"], r["check"], r["deterministic"]
        rows.append(dict(point_id=r["point_id"], statement_id=r["statement_id"], user_id=r["user_id"], agent=r["agent"],
                         message_kind=r["message_kind"], status=r["status"], reasons=";".join(r["reasons"]),
                         separable=g.get("separable"), about_how=g.get("about_how"),
                         still_signals=c.get("still_signals_preference"), removed_other=c.get("removed_other"),
                         task_intact=c.get("task_intact"),
                         added_content=c.get("added_content"), n_spans=len(g.get("removed_spans") or []),
                         orig_chars=len(r["original"]), sanitized_chars=len(g.get("sanitized_message") or ""),
                         n_new_words=d["n_new_words"], models_used=";".join(r["models_used"]),
                         cost_usd=round(r["cost_usd"], 4), prompt_hashes=json.dumps(r["prompt_hashes"])))
    with open(REPO / "reports" / "sanitize_summary.csv", "w", newline="") as fh:
        w = csv.DictWriter(fh, list(dict.fromkeys(k for r in rows for k in r)))
        w.writeheader()
        w.writerows(rows)
    print("status:", C.Counter(r["status"] for r in rows), "| reasons:",
          C.Counter(x for r in rows for x in (r.get("reasons") or "").split(";") if x).most_common())


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--user")
    ap.add_argument("--workers", type=int, default=4)
    ap.add_argument("--pool", default=str(Path.home() / "Downloads/pref_eval_v5"))
    a = ap.parse_args()
    pool = Path(a.pool)
    import pandas as pd
    keep = set(pd.read_csv(REPO / "reports" / "eval_set_v1.csv").statement_id)
    pts = [p for p in map(json.loads, open(pool / "prefs/points.jsonl"))
           if p["statement_id"] in keep and p["trigger"] == "unprompted" and (not a.user or p["user_id"] == a.user)]
    hp = {}
    for line in open(pool / "eval_points.jsonl", encoding="utf-8"):
        d = json.loads(line)
        hp[d["id"]] = d
    OUT.mkdir(parents=True, exist_ok=True)
    cb = json.load(open(pool / "prefs/codebook_v5.json"))
    CODEBOOK.update({d["name"]: d for d in cb["dimensions"]})
    for old, new in cb["renames"]["map"].items():
        CODEBOOK.setdefault(old, CODEBOOK.get(new, {}))
    hashes = {"gen": sha(GEN), "check": sha(CHK)}
    print(f"{len(pts)} unprompted points; prompts {hashes}; model {MODEL}; cli {CLAUDE_BIN}")
    cwd = tempfile.mkdtemp(prefix="sanitize_")  # empty dir: no project CLAUDE.md
    res = C.Counter()
    with ThreadPoolExecutor(a.workers) as ex:
        for r in ex.map(lambda p: one(p, hp[p["point_id"]], hashes, cwd), pts):
            res[r.split(":")[0]] += 1
    print("run:", dict(res))
    all_pts = [p for p in map(json.loads, open(pool / "prefs/points.jsonl"))
               if p["statement_id"] in keep and p["trigger"] == "unprompted"]
    summary(all_pts)
    if STOP.is_set():
        sys.exit("stopped on usage limit; rerun to resume")


if __name__ == "__main__":
    main()
