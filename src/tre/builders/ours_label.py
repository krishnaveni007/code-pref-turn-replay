"""`ours` stage A: extract and label the user's preference statements from their raw earlier messages with the aux
model (Gate 4 decision: Sonnet relabels turns; the pool's Gemini labels are not used).

Unit = one user message (a SWE-chat user turn). Each message is labelled once and cached in
cache/ours_labels/<user>.jsonl (other models than Sonnet: ours_labels/<model>/<user>.jsonl), keyed by (turn id, prompt
hash, model); every cutoff reuses the cache. Messages are sent in batches with the end of the agent's previous reply.
Labels are validated against the codebook (renames applied); a statement whose evidence is not verbatim in its message
is dropped (counted).
"""

from __future__ import annotations

import json
import re
import threading
from collections.abc import Sequence
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from pathlib import Path

from tre import config
from tre.aux import AUX_MODEL, Usage, UsageLimit, call_json, method_model, prompt_hash
from tre.data.codebook import load_codebook
from tre.data.models import Turn

PROMPT = config.REPO / "prompts" / "ours_extract_v1.md"
CACHE = config.CACHE / "ours_labels"
SKIP = re.compile(r"^\s*(<command-|<task-notification|\[Request interrupted|<local-command|Caveat:|<system-reminder|"
                  r"<bash-)")
HEAD, TAIL, PREV = 1200, 600, 300
BATCH = 25
_lock = threading.Lock()


@dataclass(frozen=True)
class Message:
    turn_id: str
    session_id: str
    timestamp: str
    text: str
    prev_reply: str


def turn_id(t: Turn) -> str:
    return f"{t.session_id}#{t.turn_number}"


def messages(turns: Sequence[Turn]) -> list[Message]:
    """User messages worth labelling, each with the end of the agent's previous reply in the same session."""
    out, last_reply = [], {}
    for t in sorted(turns, key=lambda t: (t.session_id, t.timestamp, t.turn_number)):
        if t.role == "assistant":
            last_reply[t.session_id] = t.text
            continue
        if not t.text.strip() or SKIP.match(t.text):
            continue
        out.append(Message(turn_id(t), t.session_id, t.timestamp.isoformat(), t.text,
                           (last_reply.get(t.session_id) or "")[-PREV:]))
    return sorted(out, key=lambda m: m.timestamp)


def clip(text: str) -> str:
    return text if len(text) <= HEAD + TAIL else text[:HEAD] + "\n[... middle omitted ...]\n" + text[-TAIL:]


def codebook_text() -> str:
    cb = json.loads((config.pool_dir() / "prefs" / "codebook_v5.json").read_text())
    lines = ["Phases:"] + [f"- {s['name']}: {s['definition']}" for s in cb["stages"]]
    lines += ["Objects:"] + [f"- {o['name']}: {o['definition']}" for o in cb["objects"]]
    lines += ["Dimensions (sides):"]
    for d in cb["dimensions"]:
        lines.append(f"- {d['name']}: {d['definition']}")
        lines += [f"    - side '{s['name']}': {s.get('definition', '')}" for s in d["sides"]]
    return "\n".join(lines)


def _key() -> str:
    return f"{prompt_hash(PROMPT)}|{method_model()}"


def cache_file(user: str) -> Path:
    """One file per model, so runs of two models never append to the same file."""
    return (CACHE if method_model() == AUX_MODEL else CACHE / method_model()) / f"{user}.jsonl"


def load_cache(user: str) -> dict[str, dict]:
    f = cache_file(user)
    if not f.exists():
        return {}
    rows = [json.loads(x) for x in f.read_text().splitlines() if x.strip()]
    return {r["turn_id"]: r for r in rows if r.get("key") == _key()}


def _label_batch(batch: list[Message], cb: str) -> tuple[list[dict], Usage]:
    msgs = "\n\n".join(f"[{i + 1}] (agent's previous reply ended: \"{m.prev_reply.strip()}\")\n"
                       f"DEVELOPER: {clip(m.text)}" for i, m in enumerate(batch))
    prompt = PROMPT.read_text().replace("{{codebook}}", cb).replace("{{messages}}", msgs)
    obj, usage = call_json(prompt, model=method_model())
    book = load_codebook()
    rows = {m.turn_id: {"turn_id": m.turn_id, "session_id": m.session_id, "timestamp": m.timestamp, "key": _key(),
                        "statements": [], "dropped": []} for m in batch}
    for s in obj.get("statements") or []:
        try:
            m = batch[int(s["msg"]) - 1]
        except (KeyError, ValueError, IndexError, TypeError):
            continue
        dim = book.canonical_dimension(str(s.get("dimension", "")))
        errs = book.check_label(str(s.get("phase")), str(s.get("object")), dim, str(s.get("side")))
        ev = str(s.get("evidence") or "")
        norm = " ".join(ev.split())
        if not norm or norm not in " ".join(m.text.split()):
            errs.append("evidence not verbatim")
        st = {"phase": s.get("phase"), "object": s.get("object"), "dimension": dim, "side": s.get("side"),
              "evidence": ev, "condition": str(s.get("condition") or ""), "trigger": str(s.get("trigger") or ""),
              "rule": str(s.get("rule") or "")}
        rows[m.turn_id]["dropped" if errs else "statements"].append({**st, **({"why": errs} if errs else {})})
    share = Usage(usage.input_tokens // len(batch), usage.output_tokens // len(batch), 0, usage.cost_usd / len(batch))
    for r in rows.values():
        r["aux"] = share.__dict__
    return list(rows.values()), usage


def label(user: str, msgs: Sequence[Message], workers: int = 4) -> tuple[dict[str, dict], Usage]:
    """Label every message not yet in the cache; return the full cache for the user and this call's usage."""
    cache = load_cache(user)
    todo = [m for m in msgs if m.turn_id not in cache]
    total = Usage()
    if todo:
        cb = codebook_text()
        batches = [todo[i:i + BATCH] for i in range(0, len(todo), BATCH)]
        cache_file(user).parent.mkdir(parents=True, exist_ok=True)

        def run(b):
            for attempt in range(3):
                try:
                    return _label_batch(b, cb)
                except UsageLimit:
                    raise
                except Exception:  # noqa: BLE001 - retried, then reported by the caller
                    if attempt == 2:
                        raise
            return [], Usage()

        with ThreadPoolExecutor(workers) as ex:
            for rows, u in ex.map(run, batches):
                total.add(u)
                with _lock, open(cache_file(user), "a") as fh:
                    for r in rows:
                        fh.write(json.dumps(r, ensure_ascii=False) + "\n")
        cache = load_cache(user)
    return cache, total
