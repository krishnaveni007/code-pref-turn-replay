# DESIGN: turn-level replay eval on Harbor

Status: Phase 0 draft, for the Gate 0 review. Facts carry a source. Items marked **[open]** need a decision (listed in `PROGRESS.md`).

## 1. Architecture

```
package_eval_v5 (329 points) ──► data layer (Pydantic, renames, history_before, filters, shard)
                                     │
reconstruction pool (repo state      ▼
 + session JSONL per point) ──► make_tasks.py ──► tasks/<point>/   (one Harbor task per point; conditions are NOT tasks)
                                     │                  environment/  repo at replay_turn + proxy remote + stubs
                                     │                  instruction.md  replay message (sanitized for unprompted)
                                     │                  tests/          judge verifier → /logs/verifier/reward.json
memory builders (per user, cutoff) ──► artifacts cache ──► agents/replay_claude_code.py (applier + resume + one turn)
                                                              │  harbor run -a agents.replay_claude_code:ReplayClaudeCode --ak condition=X
                                                              ▼
                                         jobs/<job>/<trial>/result.json, agent/ (stream-json, session .jsonl, ATIF)
                                                              ▼
                                         replay ledger update ──► ledger/ledger.sqlite ──► view / report / merge
```

Harbor is used unforked through its public extension points (`reports/harbor_recon.md`, harbor 0.27.0, SHA cf4bd00):
custom agent by import path (`-a pkg.mod:Class`, `--ak` kwargs), task folders, job configs, `reward.json`, job dirs, `harbor view`.

## 2. Task layout

```
tasks/<point_slug>/
  task.toml            timeouts; [agent] network_mode = "allowlist", allowed_hosts = [api.anthropic.com]; [environment]
                       network_mode = "public" at build only (package mirror); [verifier] network for the judge API
  instruction.md       the replay message (corrections: the original message; unprompted: preference sentence removed)
  environment/
    Dockerfile         base image (Python 3.12, Node 22, git, rg, uv, pnpm, pinned Claude Code), COPY repo → /app
    repo.tar           repo state at replay_turn (from the reconstruction pool; see §4)
    session.jsonl      restored conversation, cwd rewritten to /app, cut at the replay message
    replay/            proxy remote (bare mirror), gh/gt/ssh shims, MCP stub servers + recorded results
  tests/
    test.sh            runs the judge; writes /logs/verifier/reward.json {reward, adheres, pushback_likely, ...}
    meta.enc / judge-side metadata (point text, manner, corrects, labels): **hidden from the agent** — lives only in
                       tests/, which Harbor copies in after the agent finishes (verify in Phase 3; Gate 3 checks it)
```

`/app` is forced: Harbor's claude-code agent hardcodes `cwd=/app` and project slug `-app` (recon Q4). The session JSONL's
cwd is rewritten to `/app`; the original absolute paths in the history stay as text.

**Pool inputs** (`~/Downloads/pref_eval_v5`, swechat_tf_v2 format; Phase 0 §4b):
- One Harbor task per **harness point** (326), judged per **statement** (329). Three tasks carry two statements, and
  the verifier emits metrics per statement.
- The history is the pool's `context_line_range` via `tools/make_history.py --cwd /app --session-id <sid>`, regenerated
  per trial, because `--resume` appends. The instruction is `slash_expansion` for slash points, else `user_message`
  (sanitized for unprompted).
- The repo is `tools/materialize.py` (partial clone at `start_commit`, state files overlaid, HEAD = `head_commit_at_turn`
  if any). Rather than a `repo.tar` per task, **one base image per repo** (blobless clone + toolchain) plus a per-task layer
  with the state overlay. The 6 pilot-session states of ~500 MB make a per-task full copy impractical. Repo-shipped
  `.claude/settings*.json` hooks are stripped at materialize, and our condition hooks come in via `--settings`.
- 3 repos are not reachable anonymously (cohezion, lightfast, agent-sync: 52 CC statements); they need a cached clone.
- **User skills (decided 2026-12-02):** the task installs the user's skill bodies from SWE-chat `skill_definitions` (versions seen in `skill_invocations` for that user at or before the point, or in the point's session) under `$CLAUDE_CONFIG_DIR/skills/<name>/SKILL.md`, the same for every condition. Plugin-namespaced skills (`plugin:skill`) need the plugin layout to keep their names (Phase 3). Skills with no observed body are left out; bundled ones (`simplify`, `claude-api`, `code-review`) to be verified. Coverage: `reports/skill_coverage.csv`.

**Built in Phase 3** (`src/tre/tasks.py`, `scripts/make_tasks.py`, `src/tre/harbor_agent.py`, `src/tre/conditions.py`):
- One Harbor task per statement: `tasks/<user>__<session8>__t<turn>__s<statement>/` with `task.toml` (ids only in
  `[metadata]`; `[agent] user = "agent"`, allowlist `api.anthropic.com`; `[verifier]` no network), `instruction.md`
  (the replay message), `environment/` (build context) and `tests/` (placeholder verifier + `point.json` with the
  hidden metadata; Harbor copies `tests/` in only at verification).
- Task image = base image + **dependency layer** (only the manifests are copied first, then `pnpm/npm/yarn install`,
  `uv sync` or `pip install -r` per lockfile directory, so the layer is shared by tasks on the same repo state)
  + the prepared repo (repo `.claude/settings*.json` hooks stripped) + proxy remote + `/opt/replay` (root 0700)
  + shims + MCP stubs + `/opt/replay-session/<sid>.jsonl` (restored conversation, `make_history.py`, cwd `/app`,
  session id = uuid5 of the run key) + the user's skills in `~agent/.claude/skills` + the logging hook.
- `ReplayClaudeCode` (subclass of Harbor's `ClaudeCode`, harbor==0.27.0): `configure()` runs `replay-start` as root
  and pre-accepts the trust dialog; `run()` seeds the restored session and resumes it (`--resume <sid>`), applies the
  condition's artifacts (`memory/`, `skills/`, `settings.json` hooks merged with the logging hook, `files/`), adds
  `CLAUDE_FLAGS`; afterwards writes git status/diff/log to `/logs/agent/replay/`. Agent metadata in `result.json`:
  `condition`, `replay_counters`, `hook_events`, `files_read` (memory / skills / CLAUDE.md), `git_status_lines`,
  `actor_tokens` vs `aux_tokens` (from the condition's `meta.json`). Cost falls back to Claude Code's stream total
  (Harbor cannot price `claude-sonnet-5-5[1m]`).
- Run: `scripts/run_harbor.sh <task> <condition> [--ak condition_dir=...]` (OAuth token from the SWE-Together `.env`,
  env only; `CLAUDE_FORCE_OAUTH=1`).
- **Repo-provided preferences** (Gate 3 decision: keep, flag): `repo_states_preference` in `task.toml [metadata]`
  is true when a label evidence (≥ 12 chars) occurs in the prepared repo; `build.json` lists the files.
- Known replay differences: background processes from the restored history (e.g. a dev server) do not exist, and
  Claude Code reports them as stopped at the start of the turn; images attached to earlier messages are not restored.

## 3. Condition plug-in interface

```python
class MemoryBuilder(Protocol):
    method: str; version: str
    def build(self, user: str, history: History) -> Artifacts   # history = turns strictly before the point
class Applier(Protocol):
    def apply(self, artifacts: Artifacts, ctx: ContainerCtx) -> AppliedManifest  # files, hooks, skills, settings
```

- Cache key `(method, version, user, sha256(history))`; artifacts stored under `cache/memory/<method>/<key>/` with
  `meta.json` (aux model, prompt files + hashes, build cost).
- The applier writes into the container through `ReplayClaudeCode.setup()`. Hooks go through `--settings`, which the prototype
  verified: SessionStart(resume), UserPromptSubmit and Stop fire on the resumed turn, and UPS `additionalContext` reaches the model.
  Setup also pre-accepts the trust dialog for `/app` in `$CLAUDE_CONFIG_DIR/.claude.json` (`reports/restore_prototype.md`).
- `cc_native` memory goes to `$CLAUDE_CONFIG_DIR/projects/-app/memory/`, not `~/.claude/projects/...`. **Scope (user decision):** only
  `melagiri`'s 7 points (own-user store, MEMORY.md = last observation before t, Read-tool line prefixes stripped); `na` elsewhere.
- **Subagent channels (probe 2026-12-02, `phase0/subagent_channels_probe.py`, 2/2 runs):** a subagent sees the
  `MEMORY.md` index, `CLAUDE.md` and the skill list, **not** SessionStart / UserPromptSubmit `additionalContext`.
  So installed memory (`ours`, `cc_native`) reaches subagents; UPS-injected baselines (mem0, tellonce_select,
  liveasset, rag_raw) reach them only through what the main agent writes into the subagent prompt. Report the
  37 subagent points separately (Gate 0 decision).
- **Subagents (kept, stratified):** memory is delivered to the main agent. A subagent sees only the prompt the main agent writes
  plus whatever CC loads for subagents. Before Phase 4, verify per channel (UPS context, skills, MEMORY.md, CLAUDE.md) what reaches
  a subagent, and record subagent trajectories for the judge.
- The leakage test runs every registered builder with a canary turn placed at/after t and asserts it never reaches artifacts.

Condition → applier: see `docs/BASELINE_IMPL_NOTES.md` summary table (unchanged).

### 3a. `ours`: note format and stability (draft, agreed in discussion 2026-12-01; sample in `cache/samples/ours/`)
- **Layout:** Claude Code's native auto-memory. `MEMORY.md` is only an index; its `##` headings are the six codebook phases (stages), verbatim and in
  codebook order (information acquisition … delivering, general preference), one line per note:
  a one-line phase trigger under each heading ("When diagnosing a problem, comparing options or drafting a plan:"),
  then `- [<dimension>](<phase>--<dimension>.md) — before deciding <what the dimension governs> · stable|neutral: <side>`;
  Specific rule lines read `follow the project rules about <objects>`. The note's `description` = phase trigger + dimension trigger. One topic note per (phase, dimension), in CC's format: frontmatter `name`,
  `description`, `metadata` (type, dimension, stage, side, object, stability, history), then the rule, **Why:**, **How to apply:**.
- **Key = (user, dimension, stage), one note each (user decision 2026-12-01: no free-form or per-rule notes).** Object is
  descriptive only (metadata), not part of the key. Specific rule = one note per phase listing that phase's rules.
- **Stability is a property of the (dimension, stage) cell across users** (the user's consistency table: stable ≥ 80%,
  neutral 65–80% or < 20 labels, unstable < 65%), not of the user's own history.
  - stable: store only the latest record (+ condition text, evidence span); apply directly without asking.
  - neutral: store the full history (time, correction or not); apply and state the basis in one sentence ("as you asked
    before, …"); 2+ records consistent with the current side → treat as stable.
  - unstable: recorded in the builder store, not installed; the agent follows the current request or asks.
- **Built (Phase 4): two variants with one format** (user decision 2026-12-03, after two sessions chose differently):
  - `ours` (`src/tre/builders/ours.py` + `ours_label.py` + `prompts/ours_extract_v1.md`): Sonnet 5.5 extracts and
    labels preference statements from the user's raw earlier messages (`history_before(point).turns`), each message
    labelled once and cached (`cache/ours_labels/<user>.jsonl`); notes also carry Sonnet's one-sentence `rule`.
  - `ours_pool` (`src/tre/builders/ours_pool.py`): the pool's labels on the user's earlier statements
    (`history_before(point).statements`); no aux calls. **Pilot-only ablation** (user, 2026-12-07): runs on the 11
    pilot points to compare label sources; not a main condition, not in the cost gate or shard runs.
  - Shared renderer `src/tre/builders/memory_format.py` (stability table, triggers, note layout). Labels with dimension
    or side `other` are skipped. Tests: no statement or message at or after the point reaches the memory; building with
    the point's own labels replaced gives byte-identical memory (both variants).
- **Loading (probe 2026-12-02, `phase0/memory_load_probe.py`, `reports/memory_load_probe.jsonl`):** CC 2.1.273 loads only
  `MEMORY.md`; topic notes reach the model only through the agent's own Read call, whoever wrote them. No `relevant_memories`
  recall attachment fired in any run (the selector exists in the binary but did not run). Installed notes: 4/4 runs Read the
  matching note and followed it. Self-written: CC put the rule itself in the index line, so 4/4 followed it with no Read.
  Effect of `ours` therefore depends on the agent opening notes; measure the Read rate on real points.
- **Decided (user, 2026-12-02): installed memory.** The builder writes the files; the agent does not write its own memory.
- **Open (proposals):** Specific rule and Named tool or model are not in the table; sample treats both as neutral (Named tool
  promoted at 2 consistent records; Specific rule notes stay neutral). Granularity / implement has exactly 20 train labels and is
  not in the table. Sample renderer (pool labels, no LLM): scratchpad `render_ours.py`; Phase 4 writes the real builder.

### 3b. Baselines (Phase 4b, built 2026-12-07; code read first, pinned checkouts in `vendor/`, gitignored)
Common: learning sees only `history_before(point)` (the user's earlier messages are the `ours` selection,
`ours_label.messages`); every third-party model call goes through `tre.builders.transport.CachedTransport`
(aux model Sonnet 5.5 via `claude -p`, one JSON file per call under `cache/aux_calls/<method>/`), so resuming or
re-learning from scratch is free. Learners advance per user in time order and copy their state at each cutoff.
A **test-time step** (`prepare_trial`, run on the host just before the trial, in `scripts/run_condition.py`) is the only
code that reads the replay message; it writes a trial condition dir under `cache/trial/<method>/`.

| condition | learning (builder) | delivery | runtime model calls |
|---|---|---|---|
| `pskills_skill` | our re-implementation (v3): keyword bootstrap → draft SKILL.md (`prompts/pskills_bootstrap_rules.py`, our patterns) + 1 refine call with the paper's published prompt, word for word (Fig. 6; `prompts/pskills_refine_2608.10319v3.md`, or `scripts/fetch_pskills_prompt.py` extracts it to `cache/`); two-session support and example sanitizing are asked for in the prompt only; code resets the front matter and removes lines naming an AI model; all messages in one ≤400k-char prompt (uniform per-message cut when over) | `skills/developer-preferences/SKILL.md` (agent may load; the paper puts the skill into the prompt) | – |
| `tellonce_select` | TellOnce v1.8.0 `TrainingMemory` (detector → interpreter with same-session transcript window → lifecycle plan → compile/review), processed per session; per cutoff a copy is frozen (`failed` turns allowed, as TellOnce_exp) | UPS hook with `TaskMemory.user_boundary` selection (public task = session opener), ≤20 rules, harness wording (`current_selected_requirements` + `SELECTED_MEMORY_CONTRACT`) | rule pick on the host pre-trial (1 call per 32 rules) |
| `liveasset` | LiveAsset core `extract(incremental)` per session, traces = user + assistant text + tool events (`cache/history_tools.parquet`, 1k/2k cuts); own session on a copy; actor model (Sonnet 5.5), default effort | their Codex hook logic unchanged via `liveasset_cc_hook.py` (Claude transcript parser, `claude -p` adapter, minted turn ids); UPS match + Stop check/revise | match + check per round, logged to `/logs/agent/liveasset_calls.jsonl` |
| `mem0` (not on pilot) | mem0ai 2.2.1 `add` per exchange (ADD-only extraction), local fastembed `BAAI/bge-small-en-v1.5` + Qdrant, no spaCy (keyword fallback), telemetry off; memories carry the run date (OSS `add` has no timestamp) | UPS hook with top-5 `search` (query = replay message + last agent reply) | search on the host pre-trial (no LLM) |

## 4. Replayability layer

**What we did before** (`code-preference-user-simulator/pref-memory/turn_replay/`, README + `docs/replay_tools_pilot_2026-11-11.md`; memory note "replay sandbox"):

- **Repo:** sealed clone at the *anchor* commit (`git commit` output after the last file change before the turn),
  single branch, no remote/reflog. Turns with file changes after the anchor were rejected. `prep/state_check.json`
  compared the transcript's last Read/Write/Edit of each file with the restored tree. pref_eval_v1 instead ships
  `eval_states.jsonl` (`start_commit` + full content of every changed file) and `tools/materialize.py`.
- **Conversation:** transcript cut at the target prompt, cwd rewritten, `claude -p --resume <sid> --fork-session`.
  The v1 `tools/make_history.py` builds the native JSONL. Regenerate it before every run, because `--resume` appends.
- **External calls (`replay_tools/`):** an original-like sandbox with the original branch name, git identity and repo
  name. `origin` is a local bare repo served through an `ssh` wrapper, so `git push` really works, with the remote default
  branch as of turn time. Placeholder ssh keys; GitHub/Graphite/Linear hostnames blocked. A **host-side broker** sits
  behind `gh`/`gt`/`ssh` wrappers and MCP stubs.
  - The MCP stubs keep the original server display names, instructions and *full* tool lists. Otherwise CC's
    `mcp_instructions_delta` tells the agent the server "disconnected".
  - Broker modes: `env` (every call fails realistically) and `rec` (reads return the recorded result; writes are
    built from the replay's own args with IDs taken from the recording; a per-run state keeps reads consistent).
- **Lesson:** exact-match lookup hit 1 of about 70 calls. The realistic environment mattered more than the lookup
  (the final reply blamed the environment in 8/8 old c0 runs vs 0/8 rec runs).
- **Gotcha:** CC itself runs `gh pr view --json url` in the background. The broker answers "no pull requests found".

**Built in Phase 2 (`src/tre/replay/`):**
- `recordings.py` (ported `prepare_env`): env.json (repo as the session addressed it, branch, default-branch tip as of
  the turn, earlier push of the branch, rebuilt session commits, git identity, gh login, placeholders, MCP servers with
  original display names and full tool lists) and recordings.json (external CLI calls with output, MCP calls with
  result; WebFetch/WebSearch recorded as calls of the `replay_web` stub).
- `environment.py` (ported `sandbox`): prepares the materialized repo (branch, identity, origin = GitHub URL, today's
  remote refs deleted, origin refs as of the turn) and a **bare proxy remote** (`/srv/git/remote.git`, objects via
  alternates to `/app`, nothing later than HEAD); writes `start.sh` (root): /etc/hosts redirects for GitHub, Graphite
  and Linear hosts, `url.<ssh>.insteadOf` for https remotes, then starts the broker and the blocked-call listener.
- `head.py` (Gate 2 decision): HEAD and index move (`git reset --mixed`, working tree untouched) from the pool's
  `head_commit_at_turn` to the last commit the transcript shows before the turn, when that commit is on GitHub,
  descends from the pool HEAD, and the working tree differs from it in fewer files. 20 of 116 CC eval points.
- `broker.py` runs **inside the container as root** on 127.0.0.1:7777; recordings sit in `/opt/replay` (root 0700),
  unreadable by the `agent` user (verified in every dry replay). Mode `rec`: reads return the closest recording
  (an MCP read must share at least one argument word with it, else it is a miss: Phase 2 change), writes are
  synthesized from the replay's own arguments, `gh auth status` is canned; misses fail like an unreachable service.
- `client.py` is installed as `gh`, `ssh` (+ `gt`, `linear`, `scp` when the session used them). `ssh` carrying git's
  transport to github.com/<repo> is served by the proxy remote and logged to `git_ops.jsonl`.
- `mcp_stub.py`: one stdio stub per original MCP server + `replay_web`; `CLAUDE_FLAGS` = `--mcp-config
  /etc/replay/mcp.json --strict-mcp-config --disallowedTools WebFetch WebSearch` for **every** condition (WebSearch
  runs server-side and would return today's web).
- `blocked.py`: root listener on 127.0.0.1:80/443 for the redirected hosts; logs host (SNI / Host) to `blocked.jsonl`.
- **Network:** Harbor `[agent] network_mode = "allowlist"`, `allowed_hosts = ["api.anthropic.com"]`. Verified on
  Docker Desktop (2026-12-02, `jobs/net_test/`): example.com, pypi.org, github.com refused; api.anthropic.com reachable.
  Denials by Harbor's egress proxy are not counted (only redirected hosts are).
- **Counters** per trial: `broker.counters(/logs/agent/replay)` → `stub_hits` (canned + recorded + template + state),
  `stub_misses`, `stub_errors`, `git_proxy_ops`, `blocked_calls`, `by_source`. Phase 3 writes them into trial metadata.
- `fidelity.py`: static status per point (ok / ok_with_stubs / excluded + reason, `degraded` list for pkg_install,
  abs_outside, claude_home, user skills without a body). `scripts/replay_smoke.py` = dry replay of `none` without a
  model (the original turn's external calls through the shims + Gate 2 probes); `scripts/fidelity_report.py` writes
  `reports/gate2/`.
- **To do in Phase 3:** add `jq` to the image (broker `--jq`); check which hosts Claude Code itself needs under the
  allowlist with OAuth (only api.anthropic.com was tested).

**Static audit** (`reports/replayability.csv`): see `PROGRESS.md` for the counts and the heuristic's limits.

## 5. Verifier

**Host-side judge (user decision 2026-12-07)**, not `tests/test.sh`: `scripts/judge.py <job dirs>` reads each finished
trial (session transcript → the replayed turn's action log + final reply, `agent/replay/turn_diff.patch`, trial
metadata) and the hidden `tasks/<slug>/tests/point.json`, calls the judge (`prompts/judge_v2.md` since 2026-12-07: plans count as behaviour, `adheres` n/a when not exercised; Sonnet 5.5 via
`claude -p`, cached by prompt; no condition name or memory text in its input) and writes `verifier/judge.json`
(judgment + rationale + prompt hash + cost) and `verifier/reward.json`, and sets `result.json` →
`verifier_result.rewards`:
`{"reward": adheres, "adheres": 0|0.5|1 (-1 = n/a, not exercised), "pushback_likely": 0|1 (corrections; -1 = n/a), "over_applied": 0|1,
"exercised": 0|1, "memory_loaded": 0|1, "memory_notes_opened": k, "n_revisions": k}`. `memory_*`/`n_revisions` come
from the trial metadata, never from the judge. `scripts/calibrate.py` scores the original recorded turns with the same
code (calibration in PROGRESS Phase 5).

## 6. Ledger

- `ledger/ledger.sqlite`, long format, PK `(trial_id, metric)`, columns as specified in the build prompt (`status`
  ok|na|error|excluded, job/trial ids, harbor version, git SHA, models, prompt hashes, costs, wall time, stub_misses,
  blocked_calls, shard, runner, ts).
- `replay ledger update` scans `jobs/*/*/result.json` + sidecars and upserts by `trial_id`, so it is idempotent. It runs at
  the end of every `replay run`.
- `cc_native` rows on uncovered points are `status=na` and are written even though no trial ran, so the wide view is blank
  rather than missing.
- `view`: one row per point, labels joined, `condition×metric` = mean over attempts, `na` blank, `error` → `ERR`.
- **Sharing: the shared Google Sheet** (user decision, 2026-12-01). Spreadsheet "SWE-Together Evaluation Metrics Ledger"
  (id `1jUTSKglQMGJjKLug6wa5vZuRMzalwDr28tZ-bmWFwRQ`; existing tabs `Runs` and `Definitions` are left untouched).
  - **Each runner keeps its own local SQLite** as the record of its trials; the Sheet is the shared, merged copy.
    `replay ledger sync` pushes rows that are in the local SQLite but not yet in the tab.
  - **Tab `turn-replay` holds the long rows and is append-only.** Each row is one `(trial_id, metric)` with `runner`, `shard`
    and `ts`. Runners only **append** (Sheets `values.append` is atomic per request, so two runners appending at once cannot
    overwrite each other). Nobody edits or deletes cells. A correction is a new row with a later `ts`, and readers take the
    latest row per `(trial_id, metric)`. This avoids the lost-update risk of two writers editing one tab.
  - **Idempotency:** before appending, sync reads the tab's `(trial_id, metric, ts)` keys and skips rows already there, so a
    re-run or crashed sync never duplicates rows. `trial_id` comes from Harbor and is unique per attempt.
  - **Proposed tab `turn-replay-view`** (wide view: one row per point, condition×metric means, N/A blank, `ERR`): it is regenerated in full
    by `replay ledger view --push` from the merged long rows, so it is never written cell by cell by two runners.
  - **Coverage check** (the former `merge` check) runs on the merged long rows: missing and duplicate `(point, condition,
    attempt)` per shard.
  - **Size:** the full set is 181 points × 7 conditions × 3 attempts ≈ 3.8K trials × ~8 metrics ≈ 30K rows × ~25 columns ≈
    0.75M cells, well under the 10M-cell Sheet limit.
  - **Auth (Phase 6, open):** the CLI cannot use Claude's Sheets connector, so it needs `gspread` with a service account (Sheet
    shared with it) or each runner's own Google OAuth. Credentials stay out of the repo, through an `.env` path. Zheyuan needs edit
    access. **The sync is enabled only after you confirm it in Phase 6** (build prompt rule); until then a CSV export only.

## 7. Sharding
Whole users per shard (Gate 0 decision), balanced by manner (= trigger) × history_level: users placed largest first
(sha1 tie-break) to the shard minimising squared cell loads + squared total, then move/swap refinement until no
improvement. Implemented in `src/tre/data/shard.py`; `uv run tre-data shards --n 2` prints the table. Eval set v6,
n = 2: **79 / 80 points, 18 / 16 users**, every cell within 1 point; the pilot `dspurkayastha` (11 points) is in
**shard 0**, `melagiri` (cc_native) in shard 1.

## 8. Cost estimate (per point × condition × attempt)

Measured anchors, not list prices:
- Old turn-replay pilot (Sonnet 5.5 actor, CC 2.1.273): median $0.26/run, mean ~$0.48 (16 rec-mode runs, $7.6).
- Phase 0 restore prototype (Sonnet 5.5 [1m], CC 2.1.273, Apollo t2, 295-line history): **$0.82**, 21 calls, 586 s.
- v1 harness note: ~40K tokens of system prompt + tool definitions per call; resumed long contexts dominate the cost
  (cache writes of the restored history).
- Judge: a few cents per call.

| Condition | Actor | Extra at test time | Build (per user × cutoff, amortized) |
|---|---|---|---|
| none, cc_native, pskills_skill, ours | ~$0.3–0.5 | – | pskills / ours: 1–2 aux calls per prior session |
| mem0 | ~$0.3–0.5 | 1 embed + search | 1 aux call per prior session (add) |
| tellonce_select | ~$0.3–0.5 | 1 rule_select call per 32 rules (pre-trial, host) | **heavy**: 4+ aux calls per prior user turn (detect → interpret → resolve → compile/review ≤3 rounds) |
| liveasset | ~$0.3–0.5 × (1 + revisions) | 1 match + 1 check per round; ≤ 2×#intents continuations | 1 actor-model call per prior correction |

**Superseded pilot (45 cohezion points; the pilot is now `dspurkayastha`, 26 points → 468 trials ≈ $450–650, see PROGRESS Q9). Old estimate, 45 points × 6 conditions with coverage × 3 attempts = 810 trials:** actor ≈ $250–400, LiveAsset loop
+$50–150, judge ≈ $30, builds dominated by TellOnce (it scales with the pilot user's prior turns, to be counted in
Phase 1). Order of magnitude **$400–700**. The pilot user has **no** `cc_native` coverage, so `cc_native` is untested in this pilot.
**Decided:** a first gate, pilot × {none, ours} × 1 attempt, before any baseline build or the 3-attempt pilot. Since eval set v6 the pilot has 11 points (≈ $18).
