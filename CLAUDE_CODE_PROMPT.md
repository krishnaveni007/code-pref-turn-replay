# Claude Code prompt (v2): Turn-level replay eval infra on Harbor

> Clone this repo next to the data package, start Claude Code in the repo root, and paste everything below the line. Fill in the `<...>` placeholders first.

---

## Context

I'm evaluating **user-preference memory for coding agents** with **turn-level replay**. There are 329 replay points from real SWE-chat sessions. Each point is a user message that states a preference, either as a **correction** (130) or **unprompted** (199). At `replay_turn` we re-run the agent under different memory conditions and measure whether it follows the preference without being told.

- **Corrections:** `replay_turn` is the turn *before* the pushback. Success means the new response would not have drawn that pushback.
- **Unprompted:** `replay_turn` is the same turn, with the preference sentence removed. Success means the agent follows the preference anyway.

Each point has these fields: `content, manner, corrects, condition, labels (stage/phase, dimension, side, object), reconstruction_status, history_level, history_same_dimension`. Repo states and the old harness are not in the package; `point_id` resolves them via `<HOW/WHERE>`.

Data:
- Points package: `<PATH_TO_POINTS_PACKAGE>`
- Labels: `<PATH>/package_v5/labels_v5.csv`, with the 2026-11-25 renames: Who does the work → Delegation, Simplicity → Design complexity, Fixed format → Format convention
- Codebook: `<PATH>`
- Users' SWE-chat sessions (the history T used to build memory): `<PATH>`
- Our previous replayability fixes (proxy git worktree + stubs for external tool calls): `<PATH_TO_OLD_HARNESS_OR_NOTES>`
- Claude Code memory stores: HF dataset `EunsuKim/swe-chat-memory-stores`
- Baseline implementation notes: `docs/BASELINE_IMPL_NOTES.md`. **Read this before Phase 0. It is the spec for the conditions.**

**Scope:** Claude Code points (268). The pilot is **one user with 45 points** (`<USER_ID>`). The design must scale to all 329 points and to Codex and OpenCode later.

**Framework:** build on **Harbor** (`laude-institute/harbor`). Use its task / trial / job model, its installed `claude-code` agent as the base, its verifier→reward mechanism, its trajectory logging and `harbor view`. Extend it only through public extension points (custom agent import path, task folders, job configs). Don't fork it.

**Sharing:** this is packaged for a collaborator, Zheyuan, who runs half the samples. That means deterministic stratified shards, a pinned environment, secrets in `.env`, and **one shared ledger**.

## Conditions

Full spec, fairness rules and code pointers are in `docs/BASELINE_IMPL_NOTES.md`. Summary:

`none` · `cc_native` · `pskills_skill` · `tellonce_observe` · `liveasset` · `mem0` · `ours` (optional later: `rag_raw`). **Dropped: oracle, `pskills_inject`, `tellonce_full`, `generic_skill`.**

- Every condition is a **memory builder** plus an **applier**. The builder is a function of (user, history strictly before the point) and returns artifacts. The applier is how those artifacts get into the container: files, hooks, skills, settings.
- `cc_native` **runs only on points where a memory store exists before the point's timestamp.** Elsewhere its ledger cell is **blank (N/A)**, never 0.
- TellOnce and LiveAsset use their **public repos** at pinned versions (tellonce v1.8.0 = the paper's version; LiveAsset v0.1.0). LiveAsset ships only a Codex integration, so we write a Claude Code hook port. Personalized skills has no code, so we re-implement it from the paper.
- **Leakage rule:** a builder only sees turns strictly before the replay point. A test enforces this for every builder.

## How to work

Work in phases. At the end of each phase: run its checks, append to `PROGRESS.md` (what was built, what was verified, open questions), and **stop for my review**. `docs/VALIDATION_CHECKLIST.md` lists what I check at each gate. Make sure every artifact it names exists at the path it gives, and point to each one in `PROGRESS.md`. Don't start the next phase until I've ticked the gate. Ask when you hit an item under "Ask me". Use a task list. Build everything in `turn_replay_eval/`.

---

### Phase 0: Recon, coverage and design (throwaway scripts only)

1. **Data audit.** Load the points and reproduce these counts:
   - manner 130 / 199;
   - history levels 223 / 72 / 34;
   - agents 268 / 34 / 27;
   - reconstruction status 43 / 18 / 10 / 258.

   Then check that every statement ID exists in `labels_v5.csv` and that the labels match after the renames. Find out whether unprompted points already include the sanitized replay message.
2. **`cc_native` coverage.** Download the HF store (parquet). Note its keying: by `repo`, `session`, `ts` and `note`, with `via` = read/write, not by user. For each point, map it to the store's repo and count the notes with an observation `ts < point_ts`. Rules are in the notes file; exclude writes at or after t. Report:
   - total points with any memory, broken down by agent, by user (pilot user especially), and by manner;
   - notes per point;
   - how many points would gain memory if later `read` observations were allowed.

   Write `reports/cc_native_coverage.csv`.
3. **Replayability audit (all 329 points).** For each point, scan the history up to and including `replay_turn` for anything the replay would need from outside the container:
   - git remote ops (fetch, pull, push, `gh`, PR/issue APIs);
   - MCP server calls;
   - web fetch/search;
   - network package installs;
   - absolute paths outside the repo;
   - env/credential reads.

   Classify each point as `clean`, `fixable_git` (proxy worktree), `fixable_stub` (record-replay of tool results), or `blocked` (with a reason). Recover the approach from our previous fix (`<PATH_TO_OLD_HARNESS_OR_NOTES>`) and document it. Write `reports/replayability.csv` and a summary.
4. **Harbor recon.** Install it and read the docs/source for:
   - the task format;
   - verifier rewards (**can a verifier emit multiple named metrics, e.g. a reward JSON, not just `reward.txt`?**);
   - custom agent import path and kwargs;
   - how the installed claude-code agent runs (version pinning, settings/hooks injection);
   - trajectory format;
   - job dir layout (`result.json` per job and per trial), `n_attempts`, resume;
   - `harbor view` job comparison;
   - Harbor Hub (can it hold a shared ledger, and who can see uploaded jobs?).
5. **Multi-turn restore prototype.** Harbor tasks are single-instruction. Prototype restoring the prior conversation:
   - (a) synthesize a Claude Code session JSONL and run `claude --resume <id> -p "<replay msg>"`;
   - fallback (c) a transcript prefix.

   Test on one pilot point. Hooks must still fire on the resumed turn; TellOnce, LiveAsset and Mem0 depend on `UserPromptSubmit` / `Stop`.
6. **`DESIGN.md`:**
   - architecture;
   - task layout;
   - condition plug-in interface;
   - replayability layer;
   - verifier;
   - **ledger design** (see Phase 6);
   - sharding;
   - a cost estimate per point × condition × attempt, noting that LiveAsset adds a revision loop.

**Stop for review.**

### Phase 1: Data layer
- Pydantic models (`ReplayPoint`, `Turn`, `Labels`, `HistoryStatement`), a loader, schema validation, and codebook renames applied in one place.
- `history_before(point)` with the leakage guarantee, plus a test.
- Filters: agent, user, manner, history_level, reconstruction_status, replayability class, cc_native coverage.
- Deterministic sharding `shard(points, k, n)`, stratified by manner × history_level. Print the shard composition.
- Tests that reproduce the Phase 0 counts.

### Phase 2: Replayability layer (must cover every eval point)
- **Git:**
  - each task's repo is a worktree with a **local proxy remote**: a bare mirror of origin at the point's time, wired as `origin`;
  - `fetch`/`pull` resolve against it; `push` goes to it and is logged; never real network;
  - shim `gh` (and any PR/issue CLI) to answer from recorded data, or with a deterministic "unavailable" message.
- **External tools / MCP:** a **record-replay stub layer**.
  - For each MCP server or external tool used in the user's sessions, register a stub (a stub MCP server with the same name and tool schemas) that returns the **original SWE-chat tool result**, keyed by tool + normalized args.
  - On a miss, return a fixed "service unavailable in replay" result and **log a stub miss**.
  - Web fetch/search follows the same pattern.
- **Network:** blocked in the container except the model API endpoint(s), plus the package mirror if needed at build time only.
- **Every trial records** `stub_hits`, `stub_misses`, `git_proxy_ops` and `blocked_calls`. These go into the ledger, so we can filter out trials where replay fidelity broke.
- **Check:** a dry replay of `none` on every pilot point. Report the replay-fidelity table. Every point ends as `ok`, `ok_with_stubs`, or `excluded` with a reason. **Nothing is silently skipped.** Then run the same audit on all 268 Claude Code points (static, no model calls) and report.

### Phase 3: Harbor tasks + replay agent
- `make_tasks.py` builds one Harbor task per point:
  - `environment/`: the repo at `replay_turn`, the proxy remote and the stubs;
  - `instruction.md`: the replay message;
  - hidden metadata, which the agent must not be able to read;
  - `tests/`: the verifier, a placeholder for now.

  Conditions are agent kwargs, not separate tasks.
- `agents/replay_claude_code.py` extends the installed claude-code agent:
  - it restores the conversation (Phase 0 decision), runs the condition's applier, and pins the model and CC version;
  - it runs **one user turn**, including any hook-driven revisions;
  - it captures the trajectory: final delivered reply, intermediate replies, tool calls, diffs, memory/skill files read, hook events, revision count, and actor vs aux tokens.
- **Check:** one pilot point under `none`; a trajectory diff of a mock memory to confirm the applier works.

### Phase 4: Memory builders (follow `docs/BASELINE_IMPL_NOTES.md` exactly)
- Interface: `MemoryBuilder.build(user, history) -> Artifacts` and `Applier.apply(artifacts, container)`.
  - Cache the built artifacts by `(method, version, user, hash(history))`.
  - Record the aux model, prompts and their hashes.
- Order:
  1. `none`
  2. `cc_native` (coverage-gated)
  3. `ours`
  4. `pskills_skill`
  5. `tellonce_observe`, using the v1.8.0 checkout and their learning plus freeze lifecycle, in observe mode (`PT_ENFORCE` and `PT_SHADOW` unset, upsert disabled at test time); reuse `TellOnce_exp` Claude-native modules where possible
  6. `liveasset`, using the core library plus our Claude Code hook port and an Anthropic model adapter
  7. `mem0`
- **Port sanity checks:**
  - TellOnce: its `checks/` tests run in our container.
  - LiveAsset: its offline `examples/` pass, then one real pilot correction runs end to end.
  - Mem0: an add/search round trip.
- Dump every built memory for the pilot user to `inspect/<method>/<user>.md`.

**Stop for review after `none`, `cc_native` and `ours` work end to end, and again after all baselines.**

### Phase 5: Verifier (LLM judge → Harbor rewards)
- The verifier reads the final delivered reply and diffs plus the hidden point metadata. It writes these metrics:
  - `adheres` (0 / 0.5 / 1): primary;
  - `pushback_likely` (corrections only);
  - `over_applied`: the preference was applied where its condition doesn't hold; important for history_level-3 points (same dimension, different side);
  - `memory_loaded` (from the trajectory);
  - `n_revisions`.

  If Harbor supports only one scalar reward, the scalar is `adheres` and the rest go in a sidecar JSON that the ledger reads.
- The judge must not see the condition name. Pin the judge model and temperature, and store its rationale.
- **Calibration:**
  - Score the original recorded responses for the pilot points (corrections should mostly fail).
  - Put 15 random judgments in `calibration.md` for me to hand-label.

### Phase 6: Ledger, orchestration and tracking
**One ledger, updated after every run.** Harbor gives per-job/per-trial `result.json`, trajectories, a viewer that compares jobs, and Hub upload. It does **not** keep a cross-job, per-point, multi-metric table with N/A cells. Build a thin layer on top of Harbor's job dirs:

- **Canonical store** `ledger/ledger.sqlite`, long format, one row per (point_id, condition, attempt, metric). Columns:
  - `value`, `status` (`ok` | `na` | `error` | `excluded`);
  - `job_id`, `trial_id`, `harbor_version`, `git_sha`;
  - `actor_model`, `aux_model`, `judge_model`, `prompt_hashes`;
  - `cost_actor`, `cost_aux`, `cost_judge`, `wall_s`;
  - `stub_misses`, `blocked_calls`, `shard`, `runner` (me / Zheyuan), `ts`.
- **`replay ledger update`** is idempotent: it scans the job dirs and upserts rows. It runs **automatically at the end of every `replay run`**. Re-runs replace rows by `(trial_id)`, and nothing is double-counted.
- **Wide view** (`replay ledger view`):
  - one row per point, with its labels joined;
  - one column per condition × metric (mean over attempts);
  - `cc_native` and other N/A cells **blank**; errors shown as `ERR`, never blank.
  - Export to CSV, and optionally **sync to the Google Sheet "SWE-Together Evaluation Metrics Ledger"**, new tab "turn-replay" **[ask me before enabling the sync]**.
- **Merging shards:** each runner's ledger rows carry `runner` and `shard`. `replay ledger merge a.sqlite b.sqlite` checks for missing and duplicate (point, condition, attempt) and reports coverage. Alternatively both runners push to the same sheet tab; Phase 0 decides which.
- **CLI:**
  - `replay run --condition X --shard 0/2 --subset pilot [--attempts 3]`
  - `replay status`
  - `replay resume`
  - `replay report`: mean ± CI per condition, paired vs `none` on the same points (for `cc_native`, only its coverage subset), broken down by manner, history_level, phase, dimension, side, stability (ours), reconstruction_status and replay-fidelity class, with cost per condition.
- **Pilot run:** 45 points × {`none`, `cc_native`*, `ours`, `pskills_skill`, `tellonce_observe`, `liveasset`, `mem0`} × 3 attempts. (*coverage only.) Report results and cost.

### Phase 7: Package for Zheyuan
- `README.md`: uv, Docker, pinned Harbor; `.env.example`; data download; configurable paths.
- `uv.lock`, pinned Harbor/CC/model versions, pinned tellonce/LiveAsset commits (vendored or fetched at a fixed SHA).
- `replay smoke`: 2 points × `none`, under 10 minutes.
- The shard split: I run `--shard 0/2`, he runs `--shard 1/2`, and the ledger merge works as above.
- `CHECKLIST.md` with the pre-flight checks for his side.

## Ask me (don't guess)
- Actor model and Claude Code version; aux model (shared by all builders); judge model.
- Docker locally vs Daytona/Modal.
- Ledger sharing: merged SQLite files vs a shared Google Sheet tab.
- Whether `cc_native` may use `read` observations after t.
- What to do with `blocked` replayability points and `C_partially_verified` points in the headline number (default: exclude blocked, keep partial, report stratified).
- Anything where the data contradicts the counts above, or where a baseline's code contradicts `BASELINE_IMPL_NOTES.md`.

## Conventions
- Python 3.12, uv, ruff, pytest, typed small modules.
- All LLM prompts live in `prompts/` as files. Third-party prompts are used verbatim from their pinned repos.
- Every run records the git SHA, prompt hashes and model IDs. No secrets in task folders, configs or logs.
