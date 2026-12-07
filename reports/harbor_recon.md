# Harbor recon (read-only)

- PyPI package: `harbor` **0.27.0** (installed in `/private/tmp/claude-501/harbor_recon/.venv`, Python 3.12)
- Clone: `/private/tmp/claude-501/harbor_recon/harbor`, `git clone --depth 1 https://github.com/laude-institute/harbor.git`
  - SHA **cf4bd0043f4e3a91847edf1b799343caf74cf182** (2026-11-25, "fix(trial): enforce agent and verifier timeouts across host sleep (#4404)"); `pyproject.toml` version = 0.27.0, matches PyPI.
  - Docs links inside the repo point at `github.com/harbor-framework/harbor` (repo appears renamed; the laude-institute URL still resolves).
- Paths below are relative to the clone. "Docs:" = `docs-mintlify/<file>.mdx`. Nothing was run against a model or Docker.

---

## 1. Task format

Layout (Docs: `tasks/overview.mdx`): `instruction.md`, `task.toml`, `environment/` (Dockerfile or docker-compose.yaml; it is the build context), `solution/solve.sh`, `tests/test.sh`. Optional: `trajectory.json` (ATIF) beside `instruction.md` to seed the agent's session (see Q10). `.harborignore` in tests/ and solution/.
Multi-step variant: `steps/<name>/{instruction.md,tests/,solution/,workdir/setup.sh}` and `[[steps]]` in task.toml (Docs: `tasks/multi-step.mdx`).

`task.toml` schema = `src/harbor/models/task/config.py` (`TaskConfig` l.853-879, schema_version "1.4"):
- top level: `schema_version`, `multi_step_reward_strategy` ("mean"|"final"), `steps`, `artifacts`, `source`, `[task]` (name org/name, version, description, authors, keywords; l.289-312), `[metadata]` (free dict).
- `[agent]` (l.343): `timeout_sec` (default None = no timeout), `user`, `network_mode`, `allowed_hosts`.
- `[verifier]` (l.580-608): `timeout_sec` (600), `env`, `user`, `environment_mode` ("shared"|"separate"), `environment` (full EnvironmentConfig for a separate verifier sandbox), `collect`, `network_mode`, `allowed_hosts`.
- `[solution]`: `env`.
- `[environment]` (l.435-484): `build_timeout_sec` (600), `docker_image`, `os` (linux|windows), `cpus`, `memory_mb`, `storage_mb`, `gpus`, `gpu_types`, `tpu`, `mcp_servers` (list of name/transport/url/command/args/headers, l.635-644), `env` (supports `${VAR}` / `${VAR:-default}` from host), `skills_dir`, `healthcheck`, `workdir`, `network_mode` (public|no-network|allowlist, default public), `allowed_hosts`, `allow_internet` (deprecated).
- `[[steps]]` (l.812-833): name, agent, verifier, `min_reward` (float or dict per metric), healthcheck, artifacts.

## 2. Verifier rewards: multi-metric YES

- `tests/test.sh` writes `/logs/verifier/reward.txt` (single number → `{"reward": x}`) **or** `/logs/verifier/reward.json` (flat JSON object of named numeric metrics). If both exist, JSON wins.
  - Parse: `src/harbor/verifier/verifier.py` l.69-89 (txt), l.91-124 (json: every value must be finite int/float; strings/nested objects rejected → `VerifierOutputParseError`), selection l.299-310.
  - Model: `src/harbor/models/verifier/result.py` `VerifierResult.rewards: dict[str, float|int] | None`.
- Lands in trial `result.json` as `verifier_result.rewards` (`src/harbor/models/trial/result.py` l.111; per-step `step_results[i].verifier_result` l.84-90, multi-step aggregated mean per key `src/harbor/trial/trial.py` l.936-960).
- Job-level aggregation: default metric = mean per key, missing key/trial counts as 0 (Docs: `datasets/metrics.mdx`; `src/harbor/metrics/mean.py`). Custom `metric.py` (uv script reading rewards JSONL) supported.
- Caveat: the viewer's compare grid / avg_reward use only the key literally named `"reward"` (`src/harbor/viewer/server.py` l.1830-1833, `viewer/models.py` l.354); other keys are tracked as per-key totals/"evals". → Always also emit a headline `"reward"` key.
- Also: `--verifier module:Class` custom verifier and `harbor job regrade` (re-run verifiers on recorded trials; needs separate verifier env). RewardKit (`harbor-rewardkit`) for LLM-judge criteria.

## 3. Custom agents

- Point at a class by import path: `harbor run -a my_pkg.my_agent:MyAgent` (CLI `--agent` accepts `module.path:ClassName`; Docs: `agents/custom-agents.mdx` "Run a custom agent"). Job config: `agents: [{import_path: "...", model_name, kwargs: {...}, env: {...}}]` (`src/harbor/models/trial/config.py` `AgentConfig` l.67-125: `name`, `import_path`, `model_name`, `kwargs`, `env`, `mcp_servers`, `load_trajectory`, `resume_trajectory`, `extra_allowed_hosts`, `override_timeout_sec`, `n_concurrent`, `skills`...). Module must be importable from the Harbor process.
- Kwargs: `--ak key=value` (repeatable; values parsed as JSON/Python literal else string, `src/harbor/cli/utils.py` l.136-160 — beware `version=2.1` would become a float). Env: `--ae KEY=VALUE`. Model: `-m`. Inspect: `harbor agent schema <name>`.
- Base classes:
  - `BaseAgent` (`src/harbor/agents/base.py` l.34): abstract `name()`, `version()`, `setup(env)`, `run(instruction, env, context)`; optional `resume()`, `load()` (l.712-729), `handoff()`, `populate_context_post_run(context)` (l.739). Agent loop runs on host, acts via `environment.exec/upload_file`.
  - `BaseInstalledAgent` (`src/harbor/agents/installed/base.py` l.362): abstract `install(env)` (skipped with `--ak skip_install=true`), `configure(env)` (always runs, l.1173 — the place to upload hook scripts/settings), `setup()` = install+configure+version detect (l.1183-1220), `exec_as_root/exec_as_agent` (l.1104-1128), `convert_trajectory(logs_dir)`, `render_instruction` (prompt template), `resume()/load()` set transient `_resume/_load` flags around `run()` (l.1268-1303), `_seed_load_trajectory`, `atif_to_native_trajectory`, `_upload_load_trajectory`.
  - Capabilities declared via `capabilities = AgentCapabilities(atif=..., resume=..., load_native_trajectory=..., native_config=..., ...)`.
- Job plugins (`--plugin module:Class`, `BaseJobPlugin`) run on host with trial callbacks `on_trial_started/on_agent_ended/on_trial_ended...` (Docs: `plugins/custom-plugins.mdx`).

## 4. Installed `claude-code` agent — `src/harbor/agents/installed/claude_code.py`

- Capabilities l.119-133: `atif, resume, load_native_trajectory, load_atif_trajectory, handoff, native_config, skills, mcp_servers, ACP bridge`.
- Install (l.617-648): not npm. Ensures curl/bash/nodejs/npm/procps, then as agent user:
  `curl -fsSL https://downloads.claude.ai/claude-code-releases/bootstrap.sh | bash -s -- {target}` with `target = self._version or "latest"`, binary in `~/.local/bin`. **Version pin: `--ak version=2.1.222`** (`InstalledAgentOptions.version`, `src/harbor/agents/options.py` l.71). If the image already has the requested version, install is skipped (`is_requested_version_installed`, base.py l.961-975); `--ak skip_install=true` uses whatever the image has and records detected version.
- Invocation (run(), l.2109-2210): instruction is piped via stdin:
  ```
  printf "%s" "$instr" | claude --verbose --output-format=stream-json \
     [--settings /tmp/claude-code-settings/settings.json] {cli flags} [--continue | --resume <id>] \
     --print 2>&1 | tee /logs/agent/claude-code.txt
  ```
  CLI flags from options (l.62-115): `--max-turns`, `--effort`, `--thinking-display`, `--max-budget-usd`, `--fallback-model`, `--append-system-prompt`, `--allowedTools`, `--disallowedTools`, `--permission-mode` (**default `bypassPermissions`**, l.97-108), `MAX_THINKING_TOKENS` env. Env set: `ANTHROPIC_MODEL`, `CLAUDE_CODE_DISABLE_NONESSENTIAL_TRAFFIC=1`, `IS_SANDBOX=1`, **`CLAUDE_CONFIG_DIR=/logs/agent/sessions`** (l.2139).
- Auth (l.2000-2060, `_resolve_auth_env`): `ANTHROPIC_API_KEY` (or `ANTHROPIC_AUTH_TOKEN`) from host env/`--ae`; `CLAUDE_CODE_OAUTH_TOKEN` supported, API key preferred unless `CLAUDE_FORCE_OAUTH=1`; Bedrock passthrough of AWS creds; `ANTHROPIC_BASE_URL` via `--base-url`. Env passed per exec, not baked into image.
- Settings injection: `--ak config=/host/path/settings.json` (or inline JSON dict) → uploaded to `/tmp/claude-code-settings/settings.json` and passed as `--settings` (l.542-575, 2188-2192), deleted after run. MCP: task `[[environment.mcp_servers]]` or `--mcp-config` → written to `$CLAUDE_CONFIG_DIR/.claude.json` (l.1907-1940). Skills: `--skill` → `$CLAUDE_CONFIG_DIR/skills`. Memory: `--ak memory_dir=<host dir>` → `$CLAUDE_CONFIG_DIR/projects/-app/memory/` (l.1892-1904).
- Resume: YES.
  - Multi-step `--resume-trajectory` → `--continue` (l.2173).
  - `load`: `--load-trajectory <uuid>.jsonl` (native, lossless; filename must be `<uuid>.jsonl`, l.344-355) or `.json` ATIF (converted by `atif_to_native_trajectory`, l.416-540) is uploaded to `/logs/agent/sessions/projects/-app/<id>.jsonl` (l.357-363), then `--resume <id>` (l.2181-2183).
  - Quote: `resume_flag = f"--resume {load_session_id} "`.

## 5. Trajectory / per-trial logs

- `trial_dir/agent/` (mounted at `/logs/agent`): `claude-code.txt` (raw stream-json stdout+stderr), `sessions/` (= CLAUDE_CONFIG_DIR: `projects/-app/<session>.jsonl`, subagent jsonl, debug, todos...), `setup/`, and `trajectory.json` (ATIF-v1.8, written in `populate_context_post_run`, l.1847-1876).
- ATIF (Docs: `agents/atif.mdx`, RFC `rfcs/0001-trajectory-format.md`, Pydantic in `harbor.models.trajectories`): `agent`, `steps[]` (source system/user/agent, message, reasoning, `tool_calls`, `observation.results`, per-step `metrics`), `final_metrics` (tokens, cost), `subagent_trajectories`, `extra`. Tool calls: yes. Tokens/cost: yes.
- `result.json` `agent_result` (`AgentContext`, `src/harbor/models/agent/context.py`): `n_input_tokens, n_cache_tokens, n_output_tokens, cost_usd, model_usage{model: ...}, rollout_details, metadata`. Cost also parsed from the stream `result.total_cost_usd` (l.1191-1224).
- Note: the converted trajectory includes the restored (pre-loaded) history too, since it reads all jsonl in the session dir (l.1314-1360, deduped by uuid). If the session dir has more than one project subdir, conversion gives up (l.804-818).

## 6. Job dir, results, attempts, resume, concurrency, backends

- `jobs/<job_name>/` (default `jobs/`, name = timestamp; `-o`, `--job-name`): `config.json`, `lock.json`, `result.json`, `job.log` (`src/harbor/job.py` l.734-746), one dir per trial `<task>__<shortid>/`: `config.json`, `lock.json`, `result.json` (`src/harbor/models/trial/paths.py` l.289-291; the docstring says results.json, code says result.json), `trial.log`, `exception.txt`, `agent/`, `verifier/` (reward + test stdout), `artifacts/`, `user-agent/`; multi-step: `steps/<name>/{agent,verifier,artifacts}`.
- Trial `result.json` (`TrialResult`, models/trial/result.py l.93-127): id, task_name, trial_name, trial_uri, task_id, task_checksum, config, agent_info (name, version, model_info), agent_result, verifier_result, exception_info, started/finished_at, timing for environment_setup/agent_setup/agent_execution/verifier, step_results.
- Job `result.json` (`JobResult`, models/job/result.py l.245-259): id, started/updated/finished_at, n_total_trials, stats (`JobStats`: n_completed/errored/running/pending/cancelled, n_retries, tokens, cost, `evals[agent__model__dataset]` with `metrics`, `pass_at_k`, `reward_stats`, `exception_stats`).
- Attempts: `-k/--n-attempts` (`JobConfig.n_attempts`). Retries: `-r/--max-retries`, `--retry-include/--retry-exclude` (exception types), backoff config `RetryConfig`.
- Resume: `harbor job resume -p jobs/<job>` (config must match; trial dirs with no `result.json` are deleted and rerun, job.py l.322-330; `-f <ErrorType>` drops errored trials to rerun them). Also `--diff <job>` to reuse/regrade/rerun against a prior job.
- Concurrency: `-n/--n-concurrent` (default 4, `n_concurrent_trials`); per-agent `--n-concurrent-agents` / `AgentConfig.n_concurrent`.
- Backends (`harbor environment list`): docker (default), podman, daytona, e2b, modal, runloop, gke, ec2, singularity, skypilot, apple-container, kata, langsmith, vercel, tensorlake, novita, beam, blaxel, islo, prime, sail, sbx, superserve, ... (38 total); custom via `-e module:Class`; `--ek` kwargs.

## 7. Viewer

`harbor view jobs [--port]` (Docs: `results/view-job-results.mdx`): job list with search/filters, per-trial reward/cost/tokens/timing, ATIF Trajectory tab, file browser (agent/verifier/artifacts), config/lock/log/exception tabs, "New run" launcher. **Compare: yes** — `/compare` route (`apps/viewer/app/routes/compare.tsx`, API `/api/compare?job=a&job=b`, `src/harbor/viewer/server.py` l.1734; grid built in `src/harbor/viewer/comparison.py`) = task × (job, agent, model) grid on reward/cost/tokens/time. Reward there = the `"reward"` key only.

## 8. Harbor Hub

- `harbor upload <job_dir>` or `harbor run --upload`: uploads jobs (job archive: config/lock/result/analysis/job.log + each trial's config/lock/result/agent/user-agent/verifier/artifacts/trial.log/exception; `src/harbor/upload/uploader.py` l.77-113). Visibility private (default) / `--public`; owner `--org`; share `--share <org>`, `--share-user`. `harbor publish` uploads tasks/datasets (private default, can be public). Also hosted runs (`--launch`), leaderboards, MCP.
- Shared cross-job ledger: **No** such primitive found (Hub stores jobs, tasks, datasets; no key-value/table store). Inferred from docs + uploader. A ledger would have to live outside (or be a host-side job plugin writing to your own store).

## 9. Network control

Yes, declaratively in task.toml (Docs: `tasks/network-policies.mdx`; model `config.py` l.40-74, 222-260):
```toml
[environment]            # baseline (also used by agent.setup / install)
network_mode = "public"
[agent]                  # applied only during agent.run()
network_mode = "allowlist"
allowed_hosts = ["api.anthropic.com"]
[verifier]
network_mode = "no-network"
```
Allowlist entries: hostnames, wildcards, IPs, CIDRs (support varies). Phase switching needs `dynamic_network_policy`: docker/podman (Linux containers + nftables egress sidecar), daytona (single-container), e2b, modal, ... Not supported on e.g. runloop/langsmith (baseline only). Unsupported mode → trial rejected at validation, not silently weakened. CLI extras: `--allow-agent-host`, `--allow-environment-host`, `--allow-verifier-host`.
Caution (inferred): Docker Desktop on macOS may lack the nftables support needed for allowlist; check before relying on local docker.

## 10. Blockers for the planned design

(a) Restored multi-turn conversation + `claude --resume <id> -p "<msg>"`: **built in, no fork needed.**
- Run-level: `--load-trajectory <uuid>.jsonl` (native) → uploaded and `--resume <id>`; `instruction.md` is the new user message.
- Task-level: ship `trajectory.json` (ATIF) next to `instruction.md`; Harbor converts to a Claude Code JSONL per task (`trial.py` l.1373-1396). Conversion is lossy (drops system steps, thinking, non-text content, uses `cwd:"/app"`).
- Limits:
  1. Native JSONL load is per-agent-config (one file per job), not per task. For per-task native sessions either run one job per task, or subclass `ClaudeCode` (custom import path) and override `run()`/`_seed_load_trajectory` to copy a JSONL baked into the image (relies on private attrs `_load`, so pin harbor==0.27.0).
  2. **cwd must be `/app`**: upload target hardcoded `projects/-app` (l.361) and converted events use `cwd:"/app"` (l.448). Task WORKDIR must be `/app`, otherwise `--resume` likely won't find the session (inferred from Claude Code project-slug lookup) and trajectory conversion sees two project dirs and returns None.
  3. `load_trajectory` cannot be combined with Harbor's simulated `--user-agent` (Docs: `jobs/loading-trajectories.mdx`). Multi-step tasks + `--resume-trajectory` (load, then `--continue` per step, per-step verifier) are an alternative for several turns.
  4. Restored JSONL must be a valid Claude Code session for the installed CLI version (invalid contents "may fail during resume"); pin `--ak version=` to the version you synthesize for.
(b) Hooks: `CLAUDE_CONFIG_DIR` is forced to `/logs/agent/sessions`, so **`~/.claude/settings.json` in the container is not read** (inferred from Claude Code semantics). Use instead: `--ak config=settings.json` (passed as `--settings`; hooks in a `--settings` file should apply, inferred), or write `$CLAUDE_CONFIG_DIR/settings.json` in a subclass's `configure()`/run setup, or bake `/app/.claude/settings.json` (project settings). Hook scripts themselves must be in the image or uploaded in `configure()`.
(c) Transcript out: already done — stream-json stdout/stderr tee'd to `/logs/agent/claude-code.txt` → `jobs/<job>/<trial>/agent/claude-code.txt`; session JSONL in `agent/sessions/projects/-app/`; ATIF in `agent/trajectory.json`. Extra files via `--artifact <path>` or task `artifacts`.
