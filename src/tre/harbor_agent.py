"""Harbor agent for turn replay: Harbor's installed Claude Code agent, plus

  - the point's restored conversation: the native session baked into the task image (/opt/replay-session) is copied
    fresh into $CLAUDE_CONFIG_DIR/projects/-app/ on every trial and resumed (`--resume <id>`), one user turn;
  - the replay sandbox: /usr/local/sbin/replay-start as root before the turn (broker, blocked-call listener, hosts),
    stub MCP config, --strict-mcp-config, WebFetch/WebSearch disabled (same in every condition);
  - the condition's artifacts (tre.conditions: memory, skills, settings/hooks, files) and the always-on logging hook;
  - after the turn: git status/diff of /app, replay counters, hook events, memory/skill files read, and actor vs
    aux tokens in the trial's agent metadata.

  harbor run -p tasks/<task> --agent-import-path tre.harbor_agent:ReplayClaudeCode \
      -m 'anthropic/claude-sonnet-5-5[1m]' --ak version=2.1.273 --ak condition=none
Pinned to harbor==0.27.0 (uses ClaudeCode internals: _load, _seed_load_trajectory, build_cli_flags).
"""

from __future__ import annotations

import asyncio
import contextlib
import json
import os
import re
import shlex
import shutil
from pathlib import Path

from harbor.agents.installed.base import NonZeroAgentExitCodeError
from harbor.agents.installed.claude_code import ClaudeCode, ClaudeCodeOptions
from harbor.environments.base import BaseEnvironment
from harbor.models.agent.context import AgentContext

from tre import actors, spend_cap
from tre.conditions import Artifacts, log_hook_settings, merge_settings
from tre.replay.broker import counters
from tre.replay.environment import CLAUDE_FLAGS

SESSIONS = "/logs/agent/sessions"
REPLAY_LOGS = "/logs/agent/replay"


class ReplayClaudeCodeOptions(ClaudeCodeOptions):
    condition: str = "none"
    condition_dir: str | None = None


class ReplayClaudeCode(ClaudeCode):
    options_model = ReplayClaudeCodeOptions

    def __init__(self, logs_dir: Path, *args, condition: str = "none", condition_dir: str | None = None, **kwargs):
        self.artifacts = Artifacts.load(condition, condition_dir)
        kwargs["config"] = merge_settings(log_hook_settings(), self.artifacts.settings())
        super().__init__(logs_dir, *args, **kwargs)

    @staticmethod
    def name() -> str:
        return "replay-claude-code"

    def _resolve_auth_env(self) -> dict[str, str]:
        """Proxied models: exactly the proxy's URL and token. Harbor also reads the repo's .env and would otherwise
        put the real provider key found there into the container."""
        actor = actors.by_harbor_model(self.model_name)
        if actor is None or actor.route == "anthropic":
            return super()._resolve_auth_env()
        if not os.environ.get("TRE_PROXY_LOG"):
            raise RuntimeError(f"{actor.label} needs the proxy: start it through scripts/run_harbor.sh")
        env = {"ANTHROPIC_BASE_URL": os.environ["ANTHROPIC_BASE_URL"], "ANTHROPIC_API_KEY": "",
               "ANTHROPIC_AUTH_TOKEN": os.environ["ANTHROPIC_AUTH_TOKEN"], "CLAUDE_CODE_OAUTH_TOKEN": ""}
        injected = set(self.model_connection.env.values()) - {*env.values(), None}
        if injected:
            raise RuntimeError("Harbor would pass another credential or endpoint into the container")
        if actor.max_input:
            env["CLAUDE_CODE_AUTO_COMPACT_WINDOW"] = str(actor.max_input)
        return env

    def build_cli_flags(self) -> str:
        base = super().build_cli_flags()
        return " ".join(x for x in (base, " ".join(shlex.quote(f) for f in CLAUDE_FLAGS)) if x)

    async def configure(self, environment: BaseEnvironment) -> None:
        await super().configure(environment)
        await self.exec_as_root(environment, command="sh /usr/local/sbin/replay-start")
        # snapshot of the starting working tree (untracked files included) in a throwaway index: the turn's own
        # changes are diffed against it afterwards (git diff HEAD would also show the developer's earlier edits)
        await self.exec_as_agent(environment, command=(
            f"mkdir -p {REPLAY_LOGS} && cd /app && GIT_INDEX_FILE=/tmp/replay-base.idx git add -A >/dev/null 2>&1; "
            f"GIT_INDEX_FILE=/tmp/replay-base.idx git write-tree > {REPLAY_LOGS}/base_tree.txt 2>&1"))
        trust = {"projects": {"/app": {"hasTrustDialogAccepted": True, "hasCompletedProjectOnboarding": True}}}
        await self.exec_as_agent(environment, command=(
            f"mkdir -p {SESSIONS} && printf '%s' {shlex.quote(json.dumps(trust))} > {SESSIONS}/.claude.json"))

    async def run(self, instruction: str, environment: BaseEnvironment, context: AgentContext) -> None:
        # resume the restored session (seeded below), not a fresh one; a point at the first turn of its session
        # (nothing Claude Code can resume: 4 Codex/OpenCode points with an empty file, and CC turn-0 points whose file
        # holds only hook-progress / file-snapshot entries) starts a fresh session with the condition applied
        res = await self.exec_as_agent(environment, command=(
            "grep -qE '\"type\": ?\"(user|assistant|attachment)\"' /opt/replay-session/$(cat /opt/replay-session/SESSION_ID).jsonl"
            " 2>/dev/null && echo resume || echo fresh"))
        self._load = (getattr(res, "stdout", "") or "").strip() != "fresh"
        if not self._load:
            await self._apply_condition(environment)
        cap, marker = None, self.logs_dir / "capped.json"
        if (log := os.environ.get("TRE_PROXY_LOG")) and (limit := spend_cap.limit_usd()) > 0:
            cap = asyncio.create_task(spend_cap.watch(
                Path(log), limit, lambda c: self.exec_as_root(environment, command=c), marker))
        try:
            await super().run(instruction, environment, context)
        except NonZeroAgentExitCodeError:
            if not marker.exists():  # stopped at the spending limit: a finished trial, not an error
                raise
        finally:
            self._load = False
            if cap:
                cap.cancel()
                with contextlib.suppress(asyncio.CancelledError, Exception):
                    await cap
            if log := os.environ.get("TRE_PROXY_LOG"):
                shutil.copy(log, self.logs_dir / "proxy_usage.jsonl")
            r = REPLAY_LOGS
            await self.exec_as_agent(environment, command=(
                f"cd /app && git status --porcelain=v1 -uall > {r}/git_status.txt 2>&1; "
                f"GIT_INDEX_FILE=/tmp/replay-end.idx git add -A >/dev/null 2>&1; "
                f"GIT_INDEX_FILE=/tmp/replay-end.idx git write-tree > {r}/end_tree.txt 2>&1; "
                f"git diff $(cat {r}/base_tree.txt) $(cat {r}/end_tree.txt) > {r}/turn_diff.patch 2>&1; "
                f"git diff --stat $(cat {r}/base_tree.txt) $(cat {r}/end_tree.txt) > {r}/turn_diff_stat.txt 2>&1; "
                f"git log --oneline -5 > {r}/git_log.txt 2>&1; true"))  # {r} is root-made 1777: no chmod here

    async def _seed_load_trajectory(self, environment: BaseEnvironment) -> str:
        res = await self.exec_as_agent(environment, command="cat /opt/replay-session/SESSION_ID")
        sid = (getattr(res, "stdout", "") or "").strip()
        if not sid:
            raise RuntimeError("no /opt/replay-session/SESSION_ID in the task image")
        await self.exec_as_agent(environment, command=(
            f"cp /opt/replay-session/{sid}.jsonl {SESSIONS}/projects/-app/{sid}.jsonl"))
        await self._apply_condition(environment)
        return sid

    async def _apply_condition(self, environment: BaseEnvironment) -> None:
        a = self.artifacts
        # agent-owned, or a fresh session (no seeded transcript) cannot write its transcript under a root-made parent
        await self.exec_as_agent(environment, command=f"mkdir -p {SESSIONS}/projects/-app")
        for src, dst in ((a.memory, f"{SESSIONS}/projects/-app/memory"), (a.skills, f"{SESSIONS}/skills"),
                         (a.files, "/opt/condition")):
            if src is None:
                continue
            await self.exec_as_root(environment, command=f"mkdir -p {dst}")
            await environment.upload_dir(src, dst)
            await self.exec_as_root(environment, command=f"chown -R agent:agent {dst}")
        if a.files is not None and (a.files / "model_proxy.py").exists():
            await self._start_model_proxy(environment)

    async def _start_model_proxy(self, environment: BaseEnvironment) -> None:
        """Hooks that call a model (LiveAsset) go through a root-owned proxy: Claude Code strips the OAuth token from
        hook environments. The token goes only into the proxy's environment (not a command line, file or log)."""
        token = (self._get_env("CLAUDE_CODE_OAUTH_TOKEN") or os.environ.get("CLAUDE_CODE_OAUTH_TOKEN") or "").strip()
        if not token:
            raise RuntimeError("model proxy needs CLAUDE_CODE_OAUTH_TOKEN")
        await self.exec_as_root(environment, command=(
            "install -m 700 -o root -g root /opt/condition/model_proxy.py /usr/local/sbin/tre-model-proxy && "
            "(setsid nohup python3 /usr/local/sbin/tre-model-proxy >/dev/null 2>&1 &) && "
            "for i in $(seq 1 50); do python3 -c \"import socket;socket.create_connection(('127.0.0.1',7788),1)\" "
            "2>/dev/null && exit 0; sleep 0.2; done; exit 1"),
            env={"CLAUDE_CODE_OAUTH_TOKEN": token, "CLAUDE_FORCE_OAUTH": "1"})

    def populate_context_post_run(self, context: AgentContext) -> None:
        super().populate_context_post_run(context)
        if not context.cost_usd:  # Harbor cannot price claude-sonnet-5-5[1m]: use Claude Code's own total
            context.cost_usd = _stream_cost(self.logs_dir / "claude-code.txt")
        usage = _proxy_usage(self.logs_dir / "proxy_usage.jsonl")
        if usage:  # Claude Code prices models it does not know at a default rate; the proxy logged every request
            context.cost_usd = usage["cost_usd"]
        logs = self.logs_dir / "replay"
        meta = self.artifacts.meta()
        context.metadata = {
            **(context.metadata or {}),
            "condition": self.artifacts.name,
            "condition_meta": meta,
            "replay_counters": counters(logs) if logs.exists() else None,
            "hook_events": _hook_events(logs),
            "files_read": _files_read(self.logs_dir),
            "git_status_lines": _nlines(logs / "git_status.txt"),
            "turn_diff": _diffstat(logs / "turn_diff_stat.txt"),
            "actor_tokens": {"input": context.n_input_tokens, "cache": context.n_cache_tokens,
                             "output": context.n_output_tokens, "cost_usd": context.cost_usd},
            "aux_tokens": {"input": meta.get("aux_input_tokens", 0), "output": meta.get("aux_output_tokens", 0),
                           "cost_usd": meta.get("aux_cost_usd", 0.0), "model": meta.get("aux_model")},
            "test_time_aux": _test_time_aux(meta, self.logs_dir),
            **({"proxy_usage": usage} if usage else {}),
            **({"capped": json.loads(c.read_text())} if (c := self.logs_dir / "capped.json").exists() else {}),
        }


def _proxy_usage(p: Path) -> dict | None:
    """Totals of the translation proxy's request log (tre.proxy): this turn's upstream calls, subagents included."""
    if not p.exists():
        return None
    rows = [json.loads(x) for x in p.read_text().splitlines() if x.strip()]
    ok = [r for r in rows if r["status"] == 200]
    tot = {k: sum(r[k] for r in ok) for k in ("input", "cache_read", "cache_write", "output", "reasoning")}
    return {**tot, "requests": len(ok), "failed_requests": len(rows) - len(ok),
            "cost_usd": round(sum(r["cost_usd"] for r in ok), 6)}


def _test_time_aux(meta: dict, logs: Path) -> dict:
    """Model calls a condition makes for this trial, apart from learning: the pre-trial step on the host
    (TellOnce rule pick) and runtime hook calls in the container (LiveAsset match/check, liveasset_calls.jsonl)."""
    calls = []
    f = logs / "liveasset_calls.jsonl"
    if f.exists():
        calls = [json.loads(x) for x in f.read_text().splitlines() if x.strip()]
    hooks = logs / "liveasset_hook.jsonl"
    outs = [json.loads(x) for x in hooks.read_text().splitlines() if x.strip()] if hooks.exists() else []
    by_kind: dict[str, int] = {}
    for c in calls:
        by_kind[c.get("kind", "?")] = by_kind.get(c.get("kind", "?"), 0) + 1
    pre = meta.get("selection_cost_usd", 0.0) or 0.0
    run = sum(c.get("cost_usd", 0.0) for c in calls)
    return {"pre_trial_cost_usd": pre, "runtime_calls": len(calls), "runtime_calls_by_kind": by_kind,
            "runtime_errors": sum(bool(c.get("is_error")) for c in calls),
            "runtime_input": sum(c.get("in", 0) for c in calls), "runtime_output": sum(c.get("out", 0) for c in calls),
            "runtime_cost_usd": round(run, 4), "cost_usd": round(pre + run, 4),
            "revisions_requested": sum((o.get("output") or {}).get("decision") == "block" for o in outs),
            "hook_unavailable": sum("systemMessage" in (o.get("output") or {}) for o in outs),
            "context_injected": _injected(outs)}


def _injected(outs: list[dict]) -> int:
    """UserPromptSubmit hook outputs that added context (the memory reached the model)."""
    return sum(o.get("event") == "UserPromptSubmit" and bool(((o.get("output") or {}).get("hookSpecificOutput") or {})
                                                             .get("additionalContext")) for o in outs)


def _stream_cost(p: Path) -> float | None:
    if not p.exists():
        return None
    cost = None
    for line in p.read_text(errors="replace").splitlines():
        if line.startswith("{") and '"type":"result"' in line.replace(" ", ""):
            try:
                cost = json.loads(line).get("total_cost_usd", cost)
            except json.JSONDecodeError:
                pass
    return cost


def _diffstat(p: Path) -> str | None:
    """Last line of `git diff --stat` between the start and end snapshots, e.g. '3 files changed, 40 insertions(+)'."""
    if not p.exists():
        return None
    lines = [x.strip() for x in p.read_text().splitlines() if x.strip()]
    return lines[-1] if lines else "no changes"


def _nlines(p: Path) -> int | None:
    return len([x for x in p.read_text().splitlines() if x.strip()]) if p.exists() else None


def _hook_events(logs: Path) -> list[str]:
    f = logs / "hooks.jsonl"
    if not f.exists():
        return []
    return [json.loads(x).get("event") for x in f.read_text().splitlines() if x.strip()]


def _files_read(logs_dir: Path) -> dict[str, list[str]]:
    """Memory / skill files the agent opened in the replayed turn: Read tool calls, Skill calls, and memory/skill paths
    named in Bash commands (the agent sometimes uses `cat`)."""
    out: dict[str, list[str]] = {"memory": [], "skills": [], "claude_md": []}
    for f in (logs_dir / "sessions" / "projects" / "-app").glob("*.jsonl"):
        for line in f.read_text(errors="replace").splitlines():
            try:
                e = json.loads(line)
            except json.JSONDecodeError:
                continue
            c = (e.get("message") or {}).get("content") if isinstance(e.get("message"), dict) else None
            for b in c if isinstance(c, list) else []:
                if not (isinstance(b, dict) and b.get("type") == "tool_use"):
                    continue
                inp = b.get("input") or {}
                if b.get("name") == "Bash":  # e.g. `cat .../memory/note.md`: count every memory/skill path named
                    for m in re.findall(r"[\w./~-]*/(?:memory|skills)/[\w./-]+", str(inp.get("command") or "")):
                        out["memory" if "/memory/" in m else "skills"].append(m)
                    continue
                path = str(inp.get("file_path") or inp.get("skill") or "")
                if "/memory/" in path:
                    out["memory"].append(path)
                elif b.get("name") == "Skill" or "/skills/" in path:
                    out["skills"].append(path)
                elif path.endswith("CLAUDE.md"):
                    out["claude_md"].append(path)
    return out
