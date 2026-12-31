"""Build one Harbor task per replay point (statement). Conditions are agent kwargs, not separate tasks.

tasks/<slug>/
  task.toml            [task] name, [metadata] ids only (no preference text), [environment] public at build,
                       [agent] user=agent + allowlist api.anthropic.com, [verifier] no network
  instruction.md       the replay message (sanitized for unprompted points; the slash expansion for slash commands)
  environment/         build context: Dockerfile FROM the base image + repo/ (prepared, repo hooks stripped),
                       remote.git/, replay/ (root-only), bin/, mcp/, start.sh, session/ (restored conversation),
                       skills/ (the user's skills as of the point), hooks/ (logging hook)
  tests/               verifier (placeholder until Phase 5) + point.json: the hidden metadata (preference, labels,
                       next user message, original reply). Harbor copies tests/ in only for the verifier.
"""

from __future__ import annotations

import json
import re
import shutil
import subprocess
import sys
import uuid
from pathlib import Path

from tre import config
from tre.data.models import ReplayPoint
from tre.replay import environment, native, skills

BASE_IMAGE = "turn-replay-eval:cc2.1.273-tc5"  # tc4 (docker/Dockerfile) + shard 1 toolchains (docker/tc5)
HERE = Path(__file__).resolve().parent
NS = uuid.UUID("6f1d3a52-6c5e-4a51-9b0e-3f6f0a3e7c11")

DOCKERFILE = """FROM {base}
USER root
# dependencies first, from the manifests only, so the layer is shared by every task on the same repo state
COPY --chown=agent:agent deps/ /app/
USER agent
RUN cd /app && {{ {install} ; }} > /tmp/deps-install.log 2>&1; echo "exit=$?" >> /tmp/deps-install.log; true
ENV MISE_OFFLINE=1 MISE_TRUSTED_CONFIG_PATHS=/app MISE_YES=1
USER root
COPY --chown=agent:agent repo/ /app/
COPY --chown=agent:agent remote.git/ /srv/git/remote.git/
COPY replay/ /opt/replay/
COPY mcp/stub.py /usr/local/lib/mcp-servers/stub.py
COPY mcp/mcp.json /etc/replay/mcp.json
COPY start.sh /usr/local/sbin/replay-start
COPY hooks/ /opt/replay-hooks/
COPY --chown=agent:agent session/ /opt/replay-session/
COPY --chown=agent:agent skills/ /home/agent/.claude/skills/
COPY bin/client /tmp/replay-client
RUN chown -R root:root /opt/replay && chmod 700 /opt/replay && chmod 600 /opt/replay/* \\
 && chmod 755 /usr/local/sbin/replay-start /opt/replay-hooks/*.py \\
 && for s in {shims}; do install -m 755 /tmp/replay-client /usr/local/bin/$s; done && rm /tmp/replay-client \\
 && git config --system --add safe.directory '*'
USER agent
WORKDIR /app
{post}"""

TASK_TOML = """schema_version = "1.4"

[task]
name = "tre/{slug}"
description = "Turn replay of {point_id} (statement {statement_id})"

[metadata]
point_id = "{point_id}"
statement_id = {statement_id}
user_id = "{user_id}"
agent = "{agent}"
trigger = "{trigger}"
history_level = "{history_level}"
replay_class = "{replay_class}"
head_advanced = {head_advanced}
repo_states_preference = {repo_states_preference}

[environment]
network_mode = "public"
build_timeout_sec = 3600

[agent]
user = "agent"
network_mode = "allowlist"
allowed_hosts = ["api.anthropic.com"]
timeout_sec = 3600

[verifier]
network_mode = "no-network"
timeout_sec = 600
"""

TEST_SH = """#!/bin/bash
# No in-container verifier: the LLM judge runs on the host after the trial (scripts/judge.py, user decision
# 2026-12-07) and overwrites this placeholder reward in verifier/reward.json and result.json.
mkdir -p /logs/verifier
echo '{"reward": 0, "placeholder": 1}' > /logs/verifier/reward.json
"""


MANIFESTS = ("package.json", "pnpm-lock.yaml", "pnpm-workspace.yaml", "package-lock.json", "yarn.lock", ".npmrc",
             "pyproject.toml", "uv.lock", "requirements.txt", "requirements-dev.txt", "go.mod", "go.sum", "mise.toml",
             "bun.lock", "bun.lockb", "composer.json", "composer.lock")


def deps(repo: Path, dest: Path) -> tuple[list[str], str]:
    """Copy dependency manifests (all workspaces, no node_modules) to dest; return (files, install command)."""
    files = []
    for f in sorted(repo.rglob("*")):
        rel = f.relative_to(repo)
        if f.is_file() and f.name in MANIFESTS and not ({"node_modules", ".git", ".venv"} & set(rel.parts)) \
                and len(rel.parts) <= 4:
            (dest / rel).parent.mkdir(parents=True, exist_ok=True)
            shutil.copy(f, dest / rel)
            files.append(str(rel))
    for x in [f for f in files if Path(f).name == "package.json"]:  # files the install itself needs: lifecycle scripts, patches
        try:
            pkg = json.loads((repo / x).read_text())
            scripts = pkg.get("scripts") or {}
            patches = {**(pkg.get("patchedDependencies") or {}), **((pkg.get("pnpm") or {}).get("patchedDependencies") or {})}
        except (ValueError, AttributeError, TypeError):
            continue
        toks = {t for k in ("preinstall", "install", "postinstall", "prepare") for t in str(scripts.get(k, "")).split()}
        for tok in toks | {str(v) for v in patches.values()}:
            src = (repo / x).parent / tok
            if not tok.startswith(("/", "-")) and ".." not in tok and src.is_file():
                to = dest / src.relative_to(repo)
                to.parent.mkdir(parents=True, exist_ok=True)
                shutil.copy(src, to)
    by_dir: dict[str, set[str]] = {}
    for x in files:
        by_dir.setdefault(str(Path(x).parent), set()).add(Path(x).name)
    cmds = []
    ws_roots = [d for d, n in by_dir.items() if "pnpm-workspace.yaml" in n]
    for d, names in sorted(by_dir.items(), key=lambda kv: (len(Path(kv[0]).parts), kv[0])):
        if any(d != w and (w == "." or d.startswith(w + "/")) for w in ws_roots):
            continue  # a pnpm workspace member: installed by its workspace root
        cd = f"cd /app/{d} && " if d != "." else "cd /app && "
        if "pnpm-lock.yaml" in names:
            cmds.append(f"({cd}(pnpm install --frozen-lockfile || pnpm install))")
        elif "package-lock.json" in names:
            cmds.append(f"({cd}(npm ci || npm install))")
        elif "yarn.lock" in names:
            cmds.append(f"({cd}(npx --yes yarn install --frozen-lockfile || npx --yes yarn install))")
        elif {"bun.lock", "bun.lockb"} & names:
            cmds.append(f"({cd}(bun install --frozen-lockfile || bun install --ignore-scripts))")
        elif "package.json" in names and d == ".":
            cmds.append(f"({cd}npm install)")
        if "go.mod" in names:  # module cache for the offline sandbox (GOPROXY=off at runtime)
            cmds.append(f"({cd}GOPROXY=https://proxy.golang.org GOFLAGS=-mod=mod go mod download)")
        if "mise.toml" in names and "go.mod" in names:  # `mise run fmt|lint|test` offline: the go + golangci-lint it pins
            import tomllib
            try:
                pinned = list(tomllib.loads((repo / d / "mise.toml").read_text()).get("tools", {}))
            except (OSError, ValueError):
                pinned = []
            keep = [x for x in pinned if x in ("go", "golangci-lint", "shellcheck")]
            skip = ",".join(x for x in pinned if x not in keep)  # tmux, go:... tools: not installable/needed; offline resolve fails
            cmds.append(f"({cd}mise trust -q . && " + (f"mise settings set disable_tools {skip} && " if skip else "")
                        + f"GOPROXY=https://proxy.golang.org mise install {' '.join(keep)}"
                        # a postinstall of `...@latest` tools can need a newer go than the pinned one: retry without it
                        + " || (sed -i -E 's/, *postinstall *= *\"[^\"]*\"//' mise.toml && "
                        + f"GOPROXY=https://proxy.golang.org mise install {' '.join(keep)}))")
        if "composer.json" in names and d == ".":
            cmds.append(f"({cd}composer install --no-interaction --no-progress --no-scripts --ignore-platform-reqs)")
        if "uv.lock" in names:
            cmds.append(f"({cd}uv sync --frozen)")
        elif "requirements.txt" in names and d == ".":
            cmds.append(f"({cd}pip install --user -r requirements.txt)")
        if d == "." and "uv.lock" not in names and {"pyproject.toml", "requirements.txt"} & names:
            cmds.append(f"({cd}pip install --user pytest ruff)")  # the usual unlisted dev tools of a repo without a lock
    dest.mkdir(parents=True, exist_ok=True)
    return files, " ; ".join(cmds) or "true"


def post_install(repo: Path) -> str:
    """Dockerfile lines after the repo is copied in. Cargo needs the crates' sources to resolve a workspace, so its
    registry is fetched here rather than in the manifests-only deps layer; cargo is offline at runtime."""
    if not (repo / "Cargo.toml").exists():
        return ""
    locked = " --locked" if (repo / "Cargo.lock").exists() else ""
    return (f"RUN cd /app && cargo fetch{locked} >> /tmp/deps-install.log 2>&1; "
            'echo "cargo exit=$?" >> /tmp/deps-install.log; true\nENV CARGO_NET_OFFLINE=true CARGO_BUILD_JOBS=3\n')


def repo_preference_hits(repo: Path, p: ReplayPoint) -> dict[str, list[str]]:
    """Gate 3 decision: points whose repo itself states the tested preference are kept and flagged. Returns, per label
    evidence (>= 12 chars), the repo files containing it (case-insensitive; .git and node_modules skipped)."""
    hits = {}
    for lab in p.labels.items:
        ev = " ".join(lab.evidence.split())
        if len(ev) < 12:
            continue
        r = subprocess.run(["grep", "-rliF", "--exclude-dir=.git", "--exclude-dir=node_modules", "-e", ev, str(repo)],
                           capture_output=True, text=True)
        files = sorted(str(Path(x).relative_to(repo)) for x in r.stdout.splitlines() if x)
        if files:
            hits[f"{lab.dimension}: {ev[:40]}"] = files
    return hits


def slug(p: ReplayPoint) -> str:
    s = f"{p.user_id}__{p.session_id[:8]}__t{p.replay_turn}__s{p.statement_id}"
    return re.sub(r"[^a-z0-9_.-]+", "-", s.lower())


def session_id(p: ReplayPoint) -> str:
    return str(uuid.uuid5(NS, p.run_key))


def strip_repo_hooks(repo: Path) -> list[str]:
    """Repos ship their own Claude Code hooks (mostly Entire.io capture hooks): remove them, keep everything else."""
    removed = []
    for f in (repo / ".claude").glob("settings*.json"):
        try:
            d = json.loads(f.read_text())
        except (OSError, json.JSONDecodeError):
            continue
        if isinstance(d, dict) and "hooks" in d:
            d.pop("hooks")
            f.write_text(json.dumps(d, indent=2) + "\n")
            removed.append(f.name)
    return removed


def hidden(p: ReplayPoint) -> dict:
    return dict(point_id=p.point_id, statement_id=p.statement_id, user_id=p.user_id, trigger=p.trigger,
                content=p.content, manner=p.manner, corrects=p.corrects, condition=p.condition,
                labels=[lab.model_dump() for lab in p.labels.items], history_level=p.history_level,
                next_user_message=p.next_user_message, user_message=p.user_message, replay_message=p.replay_message)


def check_state(p: ReplayPoint, repo: Path) -> list[str]:
    """The pool's materialize --check, plus one repair: a recorded file that is a symlink in the repo (e.g. CLAUDE.md
    -> AGENTS.md) while the state records different content for the link and its target cannot be right through the
    link; at the turn it was a regular file, so the link is replaced by a regular file with the recorded content.
    Returns the files that still differ from the recorded state."""
    from tre.replay.head import load_state

    files = load_state(p.point_id)["files"]
    for rel, txt in files.items():
        fp = repo / rel
        if txt is not None and fp.is_symlink():
            fp.unlink()
            fp.write_bytes(txt.encode("utf-8", "surrogateescape"))
    return [rel for rel, txt in files.items()
            if ((repo / rel).is_symlink() or (repo / rel).exists() if txt is None
                else not (repo / rel).exists() or (repo / rel).read_bytes() != txt.encode("utf-8", "surrogateescape"))]


def make_task(p: ReplayPoint, out_root: Path, *, base_image: str = BASE_IMAGE) -> dict:
    if not p.replay_message:
        return {"slug": slug(p), "status": "failed", "reason": "no replay message"}
    d = out_root / slug(p)
    if d.exists():
        shutil.rmtree(d)
    env_dir = d / "environment"
    env_dir.mkdir(parents=True)
    pool, cache = config.pool_for(p.point_id), config.CACHE / "repos"
    cache.mkdir(parents=True, exist_ok=True)
    tmp = d / "_materialized"
    r = subprocess.run([sys.executable, str(pool / "tools" / "materialize.py"), p.point_id, str(tmp), "--cache",
                        str(cache)], capture_output=True, text=True)
    bad = check_state(p, tmp) if r.returncode == 0 else []
    if r.returncode != 0 or bad:
        shutil.rmtree(d, ignore_errors=True)
        reason = r.stderr.strip()[-300:] if r.returncode != 0 else f"state mismatch in {len(bad)} files: {bad[:5]}"
        return {"slug": slug(p), "status": "failed", "reason": "materialize: " + reason}
    env = environment.build(p, pool, tmp, env_dir, cache)
    stripped = strip_repo_hooks(env_dir / "repo")
    sid = session_id(p)
    (env_dir / "session").mkdir()
    if p.agent == "Claude Code":
        r = subprocess.run([sys.executable, str(pool / "tools" / "make_history.py"), p.point_id,
                            str(env_dir / "session" / f"{sid}.jsonl"), "--cwd", "/app", "--session-id", sid],
                           capture_output=True, text=True)
        if r.returncode != 0:
            return {"slug": slug(p), "status": "failed", "reason": "make_history: " + r.stderr.strip()[-300:]}
    else:  # Codex / OpenCode: the converted visible context (tre.replay.native)
        native.write_session(native.claude_lines(p, pool), env_dir / "session" / f"{sid}.jsonl", sid)
    (env_dir / "session" / "SESSION_ID").write_text(sid + "\n")
    sk = skills.write(skills.for_point(p), env_dir / "skills")
    (env_dir / "skills" / ".keep").write_text("")
    (env_dir / "hooks").mkdir()
    shutil.copy(HERE / "replay" / "log_hook.py", env_dir / "hooks" / "log_hook.py")
    dep_files, install = deps(env_dir / "repo", env_dir / "deps")
    (env_dir / "Dockerfile").write_text(DOCKERFILE.format(base=base_image, shims=" ".join(env["shims"]),
                                                          install=install, post=post_install(env_dir / "repo")))
    adv = env.get("head_advanced")
    pref_hits = repo_preference_hits(env_dir / "repo", p)
    (d / "task.toml").write_text(TASK_TOML.format(
        slug=slug(p), point_id=p.point_id, statement_id=p.statement_id, user_id=p.user_id, agent=p.agent,
        trigger=p.trigger, history_level=p.history_level, replay_class=p.replay_class,
        head_advanced="true" if adv else "false", repo_states_preference="true" if pref_hits else "false"))
    (d / "instruction.md").write_text(p.replay_message)
    (d / "tests").mkdir()
    (d / "tests" / "test.sh").write_text(TEST_SH)
    (d / "tests" / "test.sh").chmod(0o755)
    (d / "tests" / "point.json").write_text(json.dumps(hidden(p), indent=1, ensure_ascii=False))
    (d / "build.json").write_text(json.dumps({"session_id": sid, "repo_hooks_removed": stripped, "skills": sk,
                                              "head_advanced": adv, "shims": env["shims"],
                                              "deps_install": install, "deps_manifests": dep_files,
                                              "repo_states_preference": pref_hits,
                                              "mcp_servers": sorted(env["mcp_servers"])}, indent=1))
    return {"slug": slug(p), "status": "built", "reason": "", "skills": len(sk), "hooks_removed": stripped,
            "head_advanced": bool(adv), "repo_states_preference": bool(pref_hits)}
