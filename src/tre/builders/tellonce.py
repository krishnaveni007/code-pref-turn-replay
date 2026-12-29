"""tellonce_select: TellOnce (arXiv 2606.13174) learned rule library + the paper's test-time rule pick (user decision
2026-12-07). Uses the pinned checkout vendor/tellonce (v1.8.0, f932631) unchanged; only the transport is ours.

Learning (builder, history only): TellOnce's own experiment lifecycle `TrainingMemory` (namespaced store, corrections
policy) over the user's earlier messages in time order:
  enqueue_user (signal detector) -> drain (interpreter with same-session context, lifecycle plan) -> publication
  (compile + review of each rule's support), processed at every session boundary; then, per cutoff, a COPY of the
  live library is frozen (`finish_training`: NEEDS_USER dismissed, freeze audit). As in TellOnce_exp, turns the
  library itself gave up on (`failed`) are recorded in the audit and do not block the freeze.
  Same-session context reaches the interpreter the way TellOnce's hooks provide it: a fingerprinted window of the
  session transcript (here a transcript file we write, user + assistant text, up to and including the message).
  The user's earlier messages are the same selection as `ours` / `pskills_skill` (tre.builders.ours_label.messages).
  The learner state is kept per user and advanced cutoff by cutoff; every model call is cached
  (tre.builders.transport), so restarting from scratch costs nothing.

Test time (prepare_trial, run on the host just before the trial; it sees the replay message, as the hook would):
  TellOnce's `TaskMemory.user_boundary` (frozen publication, no execution checks) selects rules for
  public task = the session's opening request, latest input = the replay message; at most MAX_RULES (20) selected
  rules are kept (TellOnce caps only by characters), in library order. The text is injected on UserPromptSubmit as
  the paper's harness presents it (`current_selected_requirements` + `memory_instruction`). Nothing is injected when no
  rule is selected. No compiled checks, repair or per-operation re-selection (the enforcement guard; dropped).
"""

from __future__ import annotations

import hashlib
import importlib.util
import json
import shutil
import subprocess
import sys
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from tre import config
from tre.aux import method_model
from tre.builders import ours_label
from tre.builders.transport import CachedTransport
from tre.data.models import History, ReplayPoint, Turn

VENDOR = config.REPO / "vendor"
LIB = VENDOR / "tellonce" / "lib"
TELLONCE_SHA = "f932631692ce779d6fd9c30417a996388f02f3bf"
CONTRACTS = VENDOR / "TellOnce_exp" / "experiments" / "tellonce_common" / "tellonce_common" / "public_task_contracts.py"
NAMESPACE = "tre-turn-replay"
MAX_RULES = 20
PUBLIC_TASK_CHARS = 4000
LEARN = config.CACHE / "tellonce_learn"
TRIALS = config.CACHE / "trial" / "tellonce_select"
HOOK = """import json, sys
sys.stdin.read()
d = json.load(open("/opt/condition/tellonce_context.json"))
if d.get("text"):
    print(json.dumps({"hookSpecificOutput": {"hookEventName": "UserPromptSubmit", "additionalContext": d["text"]}}))
"""


def compiler_id() -> str:
    return f"tre-{method_model()}"


def _lib():
    sha = subprocess.run(["git", "-C", str(LIB.parent), "rev-parse", "HEAD"], capture_output=True, text=True).stdout
    if sha.strip() != TELLONCE_SHA:
        raise RuntimeError(f"vendor/tellonce is at {sha.strip()[:12]}, expected v1.8.0 {TELLONCE_SHA[:12]}")
    if str(LIB) not in sys.path:
        sys.path.insert(0, str(LIB))
    import memory_judge
    import memory_publication
    import memory_runtime
    import training_memory
    import transcript_adapter
    return training_memory, memory_publication, memory_runtime, memory_judge, transcript_adapter


def _contract() -> str:
    spec = importlib.util.spec_from_file_location("tellonce_public_task_contracts", CONTRACTS)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod.SELECTED_MEMORY_CONTRACT


class _Invoke:
    """TellOnce transport: a plain single-attempt callable (TellOnce keeps its own retry/repair policy), tagged by the
    host context TellOnce binds (learning / publication / test)."""

    def __init__(self, t: CachedTransport, tag: str = "learning"):
        self.t, self.tag = t, tag

    def __call__(self, prompt: str) -> str:
        return self.t.call(prompt, self.tag)

    def for_context(self, ctx: dict):
        tag = "test" if ctx["phase"] == "test" else "publication" if ctx["scope"] == "publication" else "learning"
        return self.t.tagged(tag)


def _training_cls(tm):
    """TellOnce_exp's freeze admission: `failed` learner turns are recorded evidence, not a freeze blocker."""
    done = {"projected", "noop", "clarified", "dismissed", "rejected", "failed"}

    class TrainingMemory(tm.TrainingMemory):
        @staticmethod
        def _require_completed_learning(counts, publication):
            bad = {k: n for k, n in counts.items() if n and k not in done}
            if bad:
                raise tm.SupportError("learning or projection incomplete at freeze: " + json.dumps(bad))

    return TrainingMemory


def _session_openers(turns: tuple[Turn, ...]) -> dict[str, str]:
    out: dict[str, str] = {}
    for t in sorted(turns, key=lambda t: (t.timestamp, t.turn_number)):
        if t.role == "user" and t.session_id not in out and t.text.strip() and not ours_label.SKIP.match(t.text):
            out[t.session_id] = t.text[:PUBLIC_TASK_CHARS]
    return out


class Learner:
    """Per-user live TellOnce library, advanced in time order (resumable; restarts from scratch, through the call
    cache, if the requested message sequence does not extend what was processed)."""

    def __init__(self, user: str):
        self.tm, self.pub, self.rt, self.judge, self.ta = _lib()
        self.redact = sys.modules["redaction"].redact
        self.t = CachedTransport("tellonce")
        cfg = hashlib.sha256(f"{TELLONCE_SHA}|{compiler_id()}|{self.t.model}|2".encode()).hexdigest()[:12]
        safe = "".join(c if c.isalnum() or c in "-_." else "_" for c in user)
        self.dir = LEARN / f"{safe}_{cfg}"
        self.root = self.dir / "live"
        self.tx = self.dir / "transcripts"
        self.progress_f = self.dir / "progress.json"
        self.cls = _training_cls(self.tm)

    def _progress(self) -> list[str]:
        return json.loads(self.progress_f.read_text())["done"] if self.progress_f.exists() else []

    def _reset(self) -> None:
        shutil.rmtree(self.dir, ignore_errors=True)
        self.tx.mkdir(parents=True)
        self.cls.create(self.root.resolve(), namespace=NAMESPACE, compiler_id=compiler_id(), invoke=_Invoke(self.t))
        self.progress_f.write_text(json.dumps({"done": []}))

    def _prewarm(self, msgs, workers: int = 6) -> float:
        """Run the per-message signal detector in parallel into the call cache (its prompt depends only on the
        message). Returns the fresh cost; the sequential pass then reads the cached answers."""
        pre = CachedTransport("tellonce")
        todo = [m.text for m in msgs if len(m.text) <= self.judge.MAX_SOURCE_CHARS]

        def one(text):
            try:
                self.judge.classify_user_signal(text, invoke=pre.tagged("learning"))
            except Exception:  # noqa: BLE001 - the sequential pass retries through TellOnce itself
                pass

        with ThreadPoolExecutor(workers) as ex:
            list(ex.map(one, todo))
        return sum(u.cost_usd for u in pre.fresh.values())

    def advance(self, history: History) -> dict:
        msgs = ours_label.messages(history.turns)
        ids = [m.turn_id for m in msgs]
        done = self._progress()
        if not self.root.exists() or done != ids[:len(done)]:
            self._reset()
            done = []
        new = [m for m in msgs if m.turn_id not in set(done)]
        prewarm_cost = self._prewarm(new) if new else 0.0
        mem = self.cls(self.root.resolve(), namespace=NAMESPACE, compiler_id=compiler_id(), invoke=_Invoke(self.t))
        wanted = {m.turn_id: m for m in new}
        openers = _session_openers(history.turns)
        last_session = None
        n_enq = 0
        for t in sorted(history.turns, key=lambda t: (t.timestamp, t.turn_number)):
            tid = ours_label.turn_id(t)
            if tid in set(done):
                continue
            if t.role == "assistant":
                self._append(t, "assistant")
                continue
            if tid not in wanted:
                continue
            if last_session is not None and t.session_id != last_session:
                self._drain(mem)
            last_session = t.session_id
            path = self._append(t, "user")
            ref = self.ta.capture_context_reference({"session_id": t.session_id, "transcript_path": str(path)})
            # Redact first: TellOnce stores the redacted text but fingerprints the raw text in TrainingMemory's
            # event origin, so a message its redactor changes (3/1412 for the pilot user: code that looks like a
            # secret assignment) fails the origin check and is quarantined. Redaction is idempotent, so the stored
            # text is exactly what TellOnce would store.
            src = self.redact(t.text)
            mem.enqueue_user(task_id=t.session_id, session_id=t.session_id, event_id=tid, source_text=src,
                             public_task=openers.get(t.session_id, ""), context_reference=ref)
            n_enq += 1
            done.append(tid)
            self.progress_f.write_text(json.dumps({"done": done}))
        if n_enq:
            self._drain(mem)
        return {"n_messages": len(msgs), "n_new_messages": n_enq, "prewarm_fresh_cost_usd": round(prewarm_cost, 4)}

    def _append(self, t: Turn, role: str) -> Path:
        p = (self.tx / f"{t.session_id}.jsonl").resolve()
        line = {"type": role, "sessionId": t.session_id, "timestamp": t.timestamp.isoformat(),
                "message": {"role": role, "content": t.text}}
        with open(p, "a") as f:
            f.write(json.dumps(line, ensure_ascii=False) + "\n")
        return p

    def _drain(self, mem) -> None:
        for _ in range(200):
            out = mem.process_pending(limit=20)
            if not out["remaining"]:
                return
        raise RuntimeError("TellOnce learner did not drain")

    def freeze_copy(self, dest: Path):
        """Freeze a copy of the live library (the live one keeps learning)."""
        shutil.copytree(self.root, dest)
        mem = self.cls(dest.resolve(), namespace=NAMESPACE, compiler_id=compiler_id(), invoke=_Invoke(self.t))
        return mem.finish_training()


class TellOnce:
    method = "tellonce_select"
    version = "2"  # 2: messages redacted before enqueue (TellOnce origin-digest bug)

    def key(self, point: ReplayPoint, history: History) -> str:
        msgs = ours_label.messages(history.turns)
        h = hashlib.sha256(f"{TELLONCE_SHA}|{compiler_id()}|{NAMESPACE}\n".encode())
        for t in sorted(history.turns, key=lambda t: (t.timestamp, t.turn_number)):
            h.update(f"{ours_label.turn_id(t)}|{t.role}|{hashlib.sha1(t.text.encode()).hexdigest()}\n".encode())
        h.update(f"{len(msgs)}".encode())
        return h.hexdigest()

    def build(self, point: ReplayPoint, history: History, out: Path) -> dict:
        late = [t for t in history.turns if t.timestamp >= point.turn_time]
        if late:
            raise AssertionError(f"{point.run_key}: turns at/after the cutoff reached the builder")
        lr = Learner(point.user_id)
        lib = out / "library"
        try:
            adv = lr.advance(history)
            pub = lr.freeze_copy(lib)
        finally:
            if lr.t.unavailable:  # TellOnce records failed calls as outcomes: start over (finished calls are cached)
                shutil.rmtree(lr.dir, ignore_errors=True)
                lr.t.check()
        rules = pub.active_snapshot.rules
        audit = json.loads((lib / "freeze-audit.json").read_text())
        (out / "frozen.json").write_text(pub.to_json())
        render = sys.modules["rule_selection"].render_rule
        (out / "inspect.md").write_text(
            f"Frozen TellOnce library: {len(rules)} active rules, {len(pub.pending_ids)} pending (not used).\n"
            f"Turn outcomes: {audit['turn_outcomes']}; dismissed at freeze: {len(audit['dismissed_at_freeze'])}.\n\n"
            + "\n\n".join(render(r) for r in rules) + "\n")
        shutil.rmtree(lib / "transcripts", ignore_errors=True)
        return {**adv, **lr.t.report(), "n_rules": len(rules), "n_pending_rules": len(pub.pending_ids),
                "turn_outcomes": audit["turn_outcomes"], "n_dismissed_at_freeze": len(audit["dismissed_at_freeze"]),
                "tellonce_sha": TELLONCE_SHA, "aux_note": "aux_cost_usd = calls consumed by this cutoff's learning "
                "pass from where the learner stood (cached or fresh); learning is shared across a user's cutoffs"}


def prepare_trial(point: ReplayPoint, history: History, cond: Path) -> Path:
    """Test-time rule pick for one trial -> a condition dir with the UserPromptSubmit hook and the selected text."""
    _, mp, rt, _, _ = _lib()
    msg = point.replay_message or ""
    opener = _session_openers(tuple(t for t in history.turns if t.session_id == point.session_id)).get(
        point.session_id, msg)
    key = hashlib.sha256(f"{cond.name}|{MAX_RULES}|{opener}|{msg}".encode()).hexdigest()[:16]
    d = TRIALS / key
    if (d / "meta.json").exists():
        return d
    tmp = d.with_name(d.name + ".tmp")
    shutil.rmtree(tmp, ignore_errors=True)
    (tmp / "files").mkdir(parents=True)
    pub = mp.Publication.from_json((cond / "frozen.json").read_text(), expected_namespace=NAMESPACE)
    t = CachedTransport("tellonce")
    tmem = rt.TaskMemory(pub, expected_namespace=NAMESPACE, task_id=point.session_id, public_task=opener,
                         invoke=_Invoke(t, "test"), training=False, execution_enabled=False)
    res = tmem.user_boundary(msg, session_id=point.session_id, event_id=point.point_id[-400:]).result
    t.check()
    by_id = {r.atomic_id: r for r in pub.active_snapshot.rules}
    kept = list(res.selected_ids)[:MAX_RULES]
    render = sys.modules["rule_selection"].render_rule
    text = "\n\n".join(render(by_id[i]) for i in kept)
    inject = (f"current_selected_requirements:\n{text}\n\nmemory_instruction: {_contract()}" if text else "")
    (tmp / "files" / "tellonce_context.json").write_text(json.dumps({"text": inject}, ensure_ascii=False))
    (tmp / "files" / "ups_inject.py").write_text(HOOK)
    (tmp / "settings.json").write_text(json.dumps({"hooks": {"UserPromptSubmit": [{"hooks": [
        {"type": "command", "command": "python3 /opt/condition/ups_inject.py"}]}]}}))
    build = json.loads((cond / "meta.json").read_text())
    meta = {**{k: build[k] for k in ("method", "version", "point_id", "cutoff", "history_key", "n_rules",
                                       "aux_model", "aux_cost_usd", "tellonce_sha") if k in build},
            "build_dir": str(cond), "selection_status": res.status, "n_selected": len(res.selected_ids),
            "n_injected": len(kept), "n_over_cap": max(0, len(res.selected_ids) - MAX_RULES),
            "selection_errors": list(res.errors), "selection_cost_usd": round(
                sum(u.cost_usd for u in t.all.values()), 4), "selection_fresh_cost_usd": round(
                sum(u.cost_usd for u in t.fresh.values()), 4), "injected_chars": len(inject)}
    (tmp / "inspect.md").write_text(f"Selected {len(res.selected_ids)} rules ({res.status}); injected {len(kept)}:\n\n"
                                    + (inject or "(nothing injected)") + "\n")
    (tmp / "meta.json").write_text(json.dumps(meta, indent=1, ensure_ascii=False))
    shutil.rmtree(d, ignore_errors=True)
    tmp.rename(d)
    return d
