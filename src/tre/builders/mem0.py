"""mem0: Mem0 (mem0ai==2.2.1, `uv sync --extra mem0`). Not run on the pilot (user decision 2026-12-07); written and
round-trip checked for the full eval.

Learning (builder, history only): `Memory.add` once per exchange (one of the user's earlier messages, same selection as
`ours`, plus the agent's next reply in that session, cut at REPLY_CHARS), in time order, user_id = the user. 2.2.1's
add is one ADD-only extraction call (the update/delete reconcile in BASELINE_IMPL_NOTES is pre-2.0 behaviour).
LLM = the memory model (tre.aux.method_model) through our cached transport (Mem0's own Anthropic provider needs an API
key; we use the OAuth CLI), embedder = local fastembed (EMBED_MODEL; no participant text leaves for an embeddings
API), vector store = local Qdrant, history DB local. Telemetry is switched off. Without spaCy (mem0ai[nlp], not
installed) Mem0 falls back to unlemmatized keyword scoring and no entity boost.

Dates: Mem0 resolves "yesterday" etc. against an "Observation Date" that defaults to the day of the build, and OSS
`add` rejects `timestamp`. Each exchange's own UTC date is passed to the extraction prompt instead, as observation and
current date (so a rebuild on another day sends the same prompts), and `created_at` is the exchange's time.

Per user the live store advances exchange by exchange; each cutoff gets a copy (resumable; cached LLM calls).

Test time (prepare_trial, on the host just before the trial; equivalent to the hook since the query is text the
agent sees anyway): `search(query = replay message + the agent's last reply before it, top_k=TOP_K)`, injected on
UserPromptSubmit. k=10 is the planned sensitivity run (TOP_K env override).
"""

from __future__ import annotations

import hashlib
import json
import os
import shutil
import threading
from contextlib import contextmanager
from contextvars import ContextVar
from datetime import UTC, datetime
from pathlib import Path

from tre import config
from tre.aux import AUX_MODEL, method_model
from tre.builders import ours_label
from tre.builders.transport import CachedTransport
from tre.data.models import History, ReplayPoint

MEM0_VERSION = "2.2.1"
EMBED_MODEL = "BAAI/bge-small-en-v1.5"
REPLY_CHARS = 2000
QUERY_REPLY_CHARS = 1000
TOP_K = int(os.environ.get("TRE_MEM0_TOP_K", "5"))
INJECT_CHARS = 24000
LEARN = config.CACHE / "mem0_learn"
TRIALS = config.CACHE / "trial" / "mem0"
SYSTEM = "Follow the SYSTEM instructions and answer the INPUT. Reply with only the JSON object requested, no fences."
HOOK = """import json, sys
sys.stdin.read()
d = json.load(open("/opt/condition/mem0_context.json"))
if d.get("text"):
    print(json.dumps({"hookSpecificOutput": {"hookEventName": "UserPromptSubmit", "additionalContext": d["text"]}}))
"""


class _LLM:
    """Stands in for Mem0's LLM object: generate_response(messages, response_format=None, ...) -> str."""

    def __init__(self, t: CachedTransport, tag: str):
        self.t, self.tag = t, tag

    def generate_response(self, messages, response_format=None, tools=None, tool_choice="auto", **_):
        sys_txt = "\n\n".join(m["content"] for m in messages if m["role"] == "system")
        rest = "\n\n".join(f"{m['role'].upper()}: {m['content']}" for m in messages if m["role"] != "system")
        return self.t.call(f"SYSTEM:\n{sys_txt}\n\nINPUT:\n{rest}", self.tag)


_add_date: ContextVar[str | None] = ContextVar("tre_mem0_add_date", default=None)
_patch_lock = threading.Lock()


def _patch_dates() -> None:
    """Make Mem0's extraction prompt use `_add_date`. Patched where Memory.add looks it up (imported by name there).
    Users are built in parallel threads, so the date is a ContextVar, not a global."""
    import mem0.memory.main as mm

    with _patch_lock:
        orig = mm.generate_additive_extraction_prompt
        if getattr(orig, "_tre_dated", False):
            return

        def dated(*a, **kw):
            day = _add_date.get()
            if day is None:
                raise RuntimeError("Mem0 extraction without an exchange date (use dated_add)")
            return orig(*a, **{**kw, "current_date": day, "timestamp": day})

        dated._tre_dated = True
        mm.generate_additive_extraction_prompt = dated


@contextmanager
def dated_add(when: datetime):
    """Within this block, Memory.add extracts as if on the (UTC) day of `when`."""
    tok = _add_date.set(when.astimezone(UTC).date().isoformat())
    try:
        yield
    finally:
        _add_date.reset(tok)


def _memory(store: Path, t: CachedTransport, tag: str):
    os.environ["MEM0_TELEMETRY"] = "False"
    os.environ.setdefault("MEM0_DIR", str(config.CACHE / "mem0_home"))
    from mem0 import Memory

    _patch_dates()

    m = Memory.from_config({
        # placeholder provider (never called): m.llm is replaced by our transport below
        "llm": {"provider": "openai", "config": {"model": method_model(), "api_key": "unused"}},
        "embedder": {"provider": "fastembed", "config": {"model": EMBED_MODEL}},
        "vector_store": {"provider": "qdrant", "config": {"collection_name": "tre", "path": str(store / "qdrant"),
                                                          "on_disk": True, "embedding_model_dims": 384}},
        "history_db_path": str(store / "history.db"),
    })
    m.llm = _LLM(t, tag)
    return m


def exchanges(history: History) -> list[tuple[str, datetime, list[dict]]]:
    """(message id, UTC time of the message, [user, assistant]) per earlier user message, the reply = the agent's next
    turn in that session."""
    keep = {m.turn_id for m in ours_label.messages(history.turns)}
    out, pending = [], {}
    for t in sorted(history.turns, key=lambda t: (t.timestamp, t.turn_number)):
        tid = ours_label.turn_id(t)
        if t.role == "user" and tid in keep:
            pending[t.session_id] = len(out)
            out.append((tid, t.timestamp.astimezone(UTC), [{"role": "user", "content": t.text}]))
        elif t.role == "assistant" and t.session_id in pending:
            out[pending.pop(t.session_id)][2].append({"role": "assistant", "content": t.text[:REPLY_CHARS]})
    return out


def _h(x) -> str:
    return hashlib.sha256(json.dumps(x, ensure_ascii=False, sort_keys=True).encode()).hexdigest()


class Mem0:
    method = "mem0"
    version = "2"  # 2: memories are dated by the exchange, not by the day of the build

    def key(self, point: ReplayPoint, history: History) -> str:
        return _h([MEM0_VERSION, EMBED_MODEL, SYSTEM,
                   [[mid, when.isoformat(), msgs] for mid, when, msgs in exchanges(history)]])

    def build(self, point: ReplayPoint, history: History, out: Path) -> dict:
        if any(t.timestamp >= point.turn_time for t in history.turns):
            raise AssertionError(f"{point.run_key}: turns at/after the cutoff reached the builder")
        ex = exchanges(history)
        t = CachedTransport("mem0", system=SYSTEM)
        safe = "".join(c if c.isalnum() or c in "-_." else "_" for c in point.user_id)
        other = [] if t.model == AUX_MODEL else [t.model]
        d = LEARN / f"{safe}_{_h([MEM0_VERSION, EMBED_MODEL, SYSTEM, self.version, *other])[:12]}"
        prog = d / "progress.json"
        done = json.loads(prog.read_text())["done"] if prog.exists() else []
        want = [[mid, _h([when.isoformat(), msgs])] for mid, when, msgs in ex]
        if done != want[:len(done)]:
            shutil.rmtree(d, ignore_errors=True)
            done = []
        (d / "live").mkdir(parents=True, exist_ok=True)
        m = _memory(d / "live", t, "learning")
        errors = 0
        for (mid, when, msgs), w in list(zip(ex, want, strict=True))[len(done):]:
            try:
                with dated_add(when):
                    m.add(msgs, user_id=point.user_id, metadata={"turn": mid, "created_at": when.isoformat()})
            except Exception:  # noqa: BLE001 - an extraction the LLM failed is skipped, as Mem0 callers do
                errors += 1
            if t.unavailable:  # not a skippable extraction: start this user over (the finished calls are cached)
                del m
                shutil.rmtree(d, ignore_errors=True)
                t.check()
            done.append(w)
            prog.write_text(json.dumps({"done": done}))
        n = len(m.get_all(filters={"user_id": point.user_id}, top_k=100000).get("results", []))
        del m
        shutil.copytree(d / "live", out / "store")
        return {**t.report(), "n_exchanges": len(ex), "n_memories": n, "n_add_errors_this_build": errors,
                "mem0_version": MEM0_VERSION, "embed_model": EMBED_MODEL,
                "aux_note": "add calls consumed for this cutoff from where the learner stood (cached or fresh)"}


def prepare_trial(point: ReplayPoint, history: History, cond: Path) -> Path:
    msg = point.replay_message or ""
    last = next((t.text for t in sorted(history.turns, key=lambda t: (t.timestamp, t.turn_number), reverse=True)
                 if t.session_id == point.session_id and t.role == "assistant"), "")
    query = msg + ("\n\nPrevious agent reply: " + last[-QUERY_REPLY_CHARS:] if last else "")
    d = TRIALS / _h([cond.name, TOP_K, query])[:16]
    if (d / "meta.json").exists():
        return d
    tmp = d.with_name(d.name + ".tmp")
    shutil.rmtree(tmp, ignore_errors=True)
    (tmp / "files").mkdir(parents=True)
    work = tmp / "_store"
    shutil.copytree(cond / "store", work)  # search on a copy: local Qdrant takes a lock
    t = CachedTransport("mem0", system=SYSTEM)
    m = _memory(work, t, "test")
    res = m.search(query, filters={"user_id": point.user_id}, top_k=TOP_K).get("results", [])
    del m
    shutil.rmtree(work)
    t.check()
    lines, used = [], 0
    for r in res:
        line = f"- {r['memory']}"
        if used + len(line) > INJECT_CHARS:
            break
        lines.append(line)
        used += len(line) + 1
    text = ("Memories about this user from earlier sessions (retrieved for the current message; the user's current "
            "instructions take precedence):\n" + "\n".join(lines)) if lines else ""
    (tmp / "files" / "mem0_context.json").write_text(json.dumps({"text": text}, ensure_ascii=False))
    (tmp / "files" / "ups_inject.py").write_text(HOOK)
    (tmp / "settings.json").write_text(json.dumps({"hooks": {"UserPromptSubmit": [{"hooks": [
        {"type": "command", "command": "python3 /opt/condition/ups_inject.py"}]}]}}))
    build = json.loads((cond / "meta.json").read_text())
    meta = {**{k: build[k] for k in ("method", "version", "point_id", "cutoff", "history_key", "n_memories",
                                       "aux_model", "aux_cost_usd") if k in build},
            "build_dir": str(cond), "top_k": TOP_K, "n_retrieved": len(res), "n_injected": len(lines),
            "scores": [round(r.get("score") or 0, 4) for r in res], "injected_chars": len(text)}
    (tmp / "inspect.md").write_text(text or "(nothing retrieved)")
    (tmp / "meta.json").write_text(json.dumps(meta, indent=1, ensure_ascii=False))
    shutil.rmtree(d, ignore_errors=True)
    tmp.rename(d)
    return d
