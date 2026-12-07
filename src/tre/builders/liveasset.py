"""liveasset: LiveAsset (arXiv 2611.11560), pinned checkout vendor/LiveAsset (8bb3ef1, package 0.1.0) unchanged; our
parts are the model adapter, the history-to-trace conversion and the Claude Code hook (liveasset_cc_hook.py).

Learning (builder, history only): the core's `extract(mode="incremental")` per earlier session, in order. A session's
trace = its user messages (same selection as `ours`), assistant replies and the agent's tool calls with results
(cache/history_tools.parquet; input cut at 1,000 / output at 2,000 characters as their hook records observations), all
strictly before the cutoff. Changed-file contents are not available per step in SWE-chat, so trace rows carry no
`artifacts` (edits are visible through the Edit/Write tool events). The model is the actor model (Sonnet 5.5), as in
the paper, at its default effort (the paper used max). A failed/partial extraction keeps the asset as it was (their
`Service.learn` refuses to save then; we keep the core's partial result, which already leaves failed steps out).

Per user the live asset advances session by session (ordered by the session's last turn before the cutoff); the
point's own session (cut at the cutoff) is learned on a copy. Every model call is cached (tre.builders.transport).

Test time (in the container): UserPromptSubmit match + injection and Stop check / revision, through LiveAsset's own
Codex hook logic (see liveasset_cc_hook.py). Runtime model calls are logged to /logs/agent/liveasset_calls.jsonl.
"""

from __future__ import annotations

import asyncio
import copy
import hashlib
import importlib
import importlib.util
import json
import shutil
import subprocess
import sys
from pathlib import Path
from types import SimpleNamespace

import pandas as pd

from tre import config
from tre.builders import ours_label
from tre.builders.transport import CachedTransport
from tre.data.models import History, ReplayPoint

VENDOR = config.REPO / "vendor" / "LiveAsset"
LIVEASSET_SHA = "8bb3ef1e09b9fe6f42efbe049a5ff70198125ce9"
TOOLS = config.CACHE / "history_tools.parquet"
LEARN = config.CACHE / "liveasset_learn"
HOOK_SRC = Path(__file__).with_name("liveasset_cc_hook.py")
SYSTEM = "Reply with only the JSON value the message asks for: no prose before or after it, no code fences."


def _core():
    sha = subprocess.run(["git", "-C", str(VENDOR), "rev-parse", "HEAD"], capture_output=True, text=True).stdout
    if sha.strip() != LIVEASSET_SHA:
        raise RuntimeError(f"vendor/LiveAsset is at {sha.strip()[:12]}, expected {LIVEASSET_SHA[:12]}")
    if "liveasset_host" not in sys.modules:
        core = VENDOR / "src" / "liveasset"
        spec = importlib.util.spec_from_file_location("liveasset_host", core / "__init__.py",
                                                      submodule_search_locations=[str(core)])
        mod = importlib.util.module_from_spec(spec)
        sys.modules["liveasset_host"] = mod
        spec.loader.exec_module(mod)
    return importlib.import_module("liveasset_host.situated_intents")



class _Model:
    def __init__(self, t: CachedTransport):
        self.t = t

    async def chat(self, messages):
        prompt = "\n\n".join(m["content"] for m in messages)
        return SimpleNamespace(content=await asyncio.to_thread(self.t.call, prompt, "learning"))


def _tools(user: str) -> pd.DataFrame:
    d = pd.read_parquet(TOOLS, filters=[("user_id", "==", user)])
    return d[d.ts_bound.notna()]


def _args(s: str):
    try:
        return json.loads(s)
    except (json.JSONDecodeError, TypeError):
        return s


def traces(history: History) -> dict[str, list[dict]]:
    """Per session: LiveAsset visible_trace rows strictly before the cutoff, in conversation order."""
    keep_user = {m.turn_id for m in ours_label.messages(history.turns)}
    rows: dict[str, list[tuple]] = {}
    for t in history.turns:
        if t.role == "assistant" and t.text.strip():
            rows.setdefault(t.session_id, []).append((t.turn_number, 0, {"role": "assistant", "content": t.text}))
        elif t.role == "user" and ours_label.turn_id(t) in keep_user:
            rows.setdefault(t.session_id, []).append((t.turn_number, 0, {"role": "user", "content": t.text}))
    if rows:
        tl = _tools(history.user_id)
        tl = tl[tl.session_id.isin(rows) & (tl.ts_bound < pd.Timestamp(history.cutoff))]
        for r in tl.itertuples():
            rows[r.session_id].append((r.turn_number, int(r.content_block_index or 0) + 1, {
                "role": "tool", "kind": "tool_event", "name": r.tool_name, "arguments": _args(r.input),
                "result_summary": r.result}))
    out = {}
    for sid, rs in rows.items():
        tr = [x[2] for x in sorted(rs, key=lambda x: (x[0], x[1]))]
        if any(x["role"] == "user" for x in tr):
            out[sid] = tr
    return out


def _session_order(history: History, tr: dict[str, list[dict]]) -> list[str]:
    last = {}
    for t in history.turns:
        if t.session_id in tr:
            last[t.session_id] = max(last.get(t.session_id, t.timestamp), t.timestamp)
    return sorted(tr, key=lambda s: (last[s], s))


def _h(x) -> str:
    return hashlib.sha256(json.dumps(x, ensure_ascii=False, sort_keys=True).encode()).hexdigest()


class Learner:
    def __init__(self, user: str):
        self.si = _core()
        self.t = CachedTransport("liveasset", system=SYSTEM)
        self.model = _Model(self.t)
        cfg = _h([LIVEASSET_SHA, self.t.model, SYSTEM, 1])[:12]
        safe = "".join(c if c.isalnum() or c in "-_." else "_" for c in user)
        self.dir = LEARN / f"{safe}_{cfg}"
        self.f = self.dir / "live.json"
        self.user = user

    def _extract(self, asset: dict, trace: list[dict], episode: str, tag: str) -> tuple[dict, dict]:
        log = self.dir / "logs" / tag
        shutil.rmtree(log, ignore_errors=True)
        return asyncio.run(self.si.extract(self.model, asset, trace, episode=episode, log_dir=log))

    def build(self, point: ReplayPoint, history: History) -> tuple[dict, dict]:
        tr = traces(history)
        order = _session_order(history, tr)
        closed = [s for s in order if s != point.session_id]
        want = [[s, _h(tr[s])] for s in closed]
        st = json.loads(self.f.read_text()) if self.f.exists() else None
        if st is None or st["done"] != want[:len(st["done"])]:
            st = {"done": [], "asset": self.si.new_situated_asset("personal", self.user), "receipts": []}
        self.dir.mkdir(parents=True, exist_ok=True)
        for s, h in want[len(st["done"]):]:
            asset, rec = self._extract(st["asset"], tr[s], s, f"s-{h[:12]}")
            st["asset"] = self.si.validate_asset(asset)
            st["done"].append([s, h])
            st["receipts"].append({"session": s, "status": rec["status"], "calls": rec["calls"],
                                   "parts": len(rec["parts"])})
            self.f.write_text(json.dumps(st, ensure_ascii=False))
        asset, receipts = copy.deepcopy(st["asset"]), list(st["receipts"])
        if point.session_id in tr:  # the point's own session, up to the cutoff, on a copy
            own = tr[point.session_id]
            asset, rec = self._extract(asset, own, point.session_id, f"p-{_h(own)[:12]}")
            asset = self.si.validate_asset(asset)
            receipts.append({"session": point.session_id, "status": rec["status"], "calls": rec["calls"],
                             "parts": len(rec["parts"]), "own_session": True})
        return asset, {"n_sessions": len(tr), "receipts": receipts}


class LiveAsset:
    method = "liveasset"
    version = "1"

    def key(self, point: ReplayPoint, history: History) -> str:
        return _h([LIVEASSET_SHA, SYSTEM, point.session_id, _h(HOOK_SRC.read_text()),
                   _h(HOOK_SRC.with_name("model_proxy.py").read_text()), traces(history)])

    def build(self, point: ReplayPoint, history: History, out: Path) -> dict:
        if any(t.timestamp >= point.turn_time for t in history.turns):
            raise AssertionError(f"{point.run_key}: turns at/after the cutoff reached the builder")
        lr = Learner(point.user_id)
        asset, info = lr.build(point, history)
        n_int = write_artifacts(asset, out)
        st = [r["status"] for r in info["receipts"]]
        return {**lr.t.report(), "n_sessions": info["n_sessions"], "n_situations": len(asset["situations"]),
                "n_intents": n_int, "asset_revision": asset["revision"],
                "extract_status": {k: st.count(k) for k in set(st)}, "liveasset_sha": LIVEASSET_SHA,
                "aux_note": "learning calls consumed for this cutoff from where the learner stood (cached or fresh); "
                            "runtime match/check calls are logged per trial in liveasset_calls.jsonl"}


def write_artifacts(asset: dict, out: Path) -> int:
    """Condition dir for a learned asset: LiveAsset's Codex plugin code + our CC hook + the asset, hooks settings,
    inspect.md. Returns the number of intents."""
    files = out / "files"
    shutil.copytree(VENDOR / "integrations" / "codex-liveasset" / "scripts", files / "liveasset" / "scripts")
    shutil.copytree(VENDOR / "integrations" / "codex-liveasset" / "vendor", files / "liveasset" / "vendor")
    shutil.copy(HOOK_SRC, files / "liveasset_cc_hook.py")
    shutil.copy(HOOK_SRC.with_name("model_proxy.py"), files / "model_proxy.py")  # started as root by the agent
    (files / "liveasset_asset.json").write_text(json.dumps(asset, ensure_ascii=False, indent=1))
    cmd = {"type": "command", "command": "python3 /opt/condition/liveasset_cc_hook.py", "timeout": 600}
    (out / "settings.json").write_text(json.dumps({"hooks": {ev: [{"hooks": [cmd]}]
                                                             for ev in ("UserPromptSubmit", "Stop")}}))
    n_int = sum(len(s["intents"]) for s in asset["situations"])
    lines = [f"LiveAsset asset rev {asset['revision']}: {len(asset['situations'])} situations, {n_int} intents; "
             f"continuation cap {2 * n_int}."]
    for s in asset["situations"]:
        lines += ["", f"## {s['id']}: {s['situation']}"]
        lines += [f"- practice: {p}" for p in s.get("practices", [])]
        for i in s["intents"]:
            lines += [f"- intent {i['id']}: {i['intent_explanation']}"]
            lines += [f"    - requirement: {r}" for r in i["requirements"]]
            lines += [f"    - fact: {f['fact']}" for f in i.get("facts", [])]
    (out / "inspect.md").write_text("\n".join(lines) + "\n")
    return n_int
