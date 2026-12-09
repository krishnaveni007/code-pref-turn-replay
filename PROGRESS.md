# PROGRESS

## Phase 0: recon, coverage, design (2026-12-01): **done; Gate 0 ticked by the user 2026-12-02**

Placeholders in the build prompt were unfilled. I resolved them as follows; please confirm:

| Placeholder | Used |
|---|---|
| `<PATH_TO_POINTS_PACKAGE>` | `code-preference-user-simulator/package_eval_v5/` (built 2026-11-30, 329 points) |
| Labels / codebook | `package_v5/labels_v5.csv`; `package_eval_v5/codebook_v5.json` (has the 2026-11-25 rename map) |
| Users' SWE-chat sessions | `swe-chat/swechat_hf_202b071f/` (`sessions.parquet` has all 215 eval sessions; `conversations.parquet` rows extracted to `cache/eval_conv.parquet`) |
| `<PATH_TO_OLD_HARNESS_OR_NOTES>` | `pref-memory/turn_replay/` (+ `replay_tools/`, `docs/replay_tools_pilot_2026-11-11.md`) and `external/pref_eval_v1_extracted/pref_eval_v1/tools/` |
| `<USER_ID>` (pilot) | `Naruto296Mike`: the only user with 45 points (all Claude Code, repo `manderson240/cohezion`, 24 sessions) |
| `<HOW/WHERE>` repo states | `~/Downloads/pref_eval_v5/` (reconstruction pool, given 2026-12-01; see "Pool audit" below) |

Scripts (throwaway): `phase0/common.py`, `phase0/coverage_cc_native.py`, `phase0/replayability.py`. Run them with
`../code-preference-user-simulator/pref-memory/.venv/bin/python phase0/<script>.py`.

### Gate 0 decisions so far (user, 2026-12-01)

| Decision | Value |
|---|---|
| Actor model, all turns | Claude Sonnet 5.5, run as `claude-sonnet-5-5[1m]`: same model, 1M-context variant, as in the old harness, because otherwise contexts over ~200K are silently auto-compacted. Pilot contexts reach 4,776 transcript lines |
| Claude Code version | **2.1.273** (the host's current version), pinned in `docker/Dockerfile` → image `turn-replay-eval:cc2.1.273` |
| Sandbox | Docker locally (the daemon works now) |
| Unreachable repos | **dropped**: the 52 statements on `manderson240/cohezion`, `lightfastai/lightfast`, `JustinBeaudry/agent-sync` |
| Eval set | **v6 (current, Gate 2, 2026-12-02): 159 points, 34 users** (`reports/eval_set_v6.csv`): v5 minus the 20 points whose turn needs what the sandbox cannot reproduce (new package install offline, files outside the repo, the user's `~/.claude`). CC 116 / Codex 22 / OpenCode 21; correction 95 / unprompted 64; clean 107 / stub 33 / git 19; subagent turns 37; shards 79/80 points, 18/16 users, pilot (**11 points**) in shard 0. **v5:** 179 points, 34 users (`reports/eval_set_v5.csv`): v4 minus `6a706fa3…::t10`, whose removed preference is visible in context through the user's retries. CC 135 / Codex 22 / OpenCode 22; correction 104 / unprompted 75; shards 90/89, 17/17 users, pilot in shard 0. **v4:** 180 points, 34 users (`reports/eval_set_v4.csv`): v3 minus the spot-check's blocked Codex point (`019e6252…::t3`, fogodev). CC 136 / Codex 22 / OpenCode 22; correction 104 / unprompted 76; clean 108 / stub 53 / git 19; shards 90/90 points, 17/17 users, pilot in shard 0. **v3:** 181 points, 34 users (`reports/eval_set_v3.csv`): v2 minus the 6 blocked points. CC 136 / Codex 23 / OpenCode 22; correction 105 / unprompted 76; history 124/40/17; A 28 / B 10 / C_partial 137 / C_unchecked 6; clean 108 / stub 54 / git 19. v2: 187 points, 36 users after dropping flagged sanitizations (`reports/eval_set_v2.csv`, §4c). v1 before that filter: **277 statements = 277 points, 44 users** (CC 216 / Codex 34 / OpenCode 27; correction 110 / unprompted 167; history 183/62/32; A 43 / B 14 / C_partial 210 / C_unchecked 10) → `reports/eval_set_v1.csv` |
| Pilot user | **`dspurkayastha`**: **17 points in eval set v3** (8 corrections / 9 unprompted; A 9 / B 3 / C_partial 4 / C_unchecked 1; clean 8 / stub 7 / git 2). In v2 it had 18 points. Before the sanitization filter: 26 points, 22 sessions, repo `dspurkayastha/Apollo`, 2026-02-14..02-22. 9 corrections / 17 unprompted; A 12 / B 3 / C_partial 9 / C_unchecked 2; replayability clean 12 / stub 10 / git 3 / **blocked 1**; 14 have compacted context, 15 had subagent calls; top dimensions: Preparation depth 15, Autonomy 5, Verification rigor 4. Original turns ran on CC 2.1.39–2.1.45 with claude-opus-4-6 (18) / haiku-4-5 (8). **cc_native: 0 coverage** (Apollo is not in the memory store) |
| Auth | `CLAUDE_CODE_OAUTH_TOKEN` from SWE-Together's `.env`, the same as the earlier pilots. It is passed to `docker run` by env only and never written to disk in run dirs |
| Aux, judge and sanitizer models | **Claude Sonnet 5.5** (`claude-sonnet-5-5`) everywhere (user, 2026-12-01) |
| Blocked points | **excluded** (user, 2026-12-01): 6 points (5 docker, 1 browser+docker; 1 of them pilot). 2 users drop out entirely |
| Ledger sharing | **Google Sheet** "SWE-Together Evaluation Metrics Ledger" (found; your account can edit; tabs `Runs`, `Definitions`; nothing written). The new tab `turn-replay` takes append-only long rows from both runners, local SQLite per runner, design in DESIGN §6. Sync stays off until you confirm in Phase 6 |
| `cc_native` | **only `melagiri`'s 7 points** (own memory), paired with `none`, reported as an anecdote; `na` elsewhere |
| Subagent turns | **kept, stratified** (43/181 have `original_used_subagents`); verify subagent memory channels before Phase 4 |
| Cost gate | **gate first**: pilot × {none, ours} × 1 before the baselines and the 3-attempt pilot. Pilot is **11 points** since eval set v6 (≈ $18; was 17 ≈ $28) |
| Sharding | **by user**, deterministic greedy on point counts: 91/90 points, 17/17 users; pilot in shard 0. Strata unbalanced (OpenCode 20/2), workload only |
| `ours` memory delivery | **installed** (user, 2026-12-02): the builder writes `MEMORY.md` (phase headings, one trigger line per (phase, dimension), side and stability) and one topic note per (phase, dimension) into `$CLAUDE_CONFIG_DIR/projects/-app/memory/` before the turn; the agent opens notes itself. Chosen over agent-written memory after the load probe (installed: notes Read 4/4; self-written: 0/4, rule inlined in the index; both followed 4/4). Builder = new labels-based `ours` builder in this repo (DESIGN §3a), not `pref-memory/memory/build_memory.py` |
| Replayability spot-check | **done** (user, 2026-12-02): (1) `f39bf527…::t10` remote terraform: stub is fine, only the current turn is replayed; (2) `019e6252…::t3` gh PR + reaction polling: **blocked**, dropped → v4; (3) `6eb0647c…::t17` user `pr` skill: install the skill. Display bug (`Skill: nan` in `examples`) to fix in Phase 1 |
| User skills in the container | **install the user's skill bodies from SWE-chat** (`skill_definitions`/`skill_invocations`), only versions observed for that user at or before the point (or in the point's session), to match the original environment. Coverage (`reports/skill_coverage.csv`): 10 points call a skill in the turn, 2 more in history; 11/14 used skill names have a body, the 3 without (`simplify`, `claude-api`, `code-review`) look bundled with CC (verify in Phase 3). 107/180 points have ≥1 user skill body by t (median 5); pilot user has 0. Skills are shared by all conditions; a skill that states the tested preference gets a stratum flag |
| Sanitization policy | prompt v2; unprompted points are kept only if `status=ok`, so every flag is excluded, `still_signals_partly` included |

**All Gate 0 decisions are made and the spot-check is done (2026-12-02).** Remaining before Phase 1: your gate tick.

### 1. Data audit: counts reproduce exactly

- trigger: correction **130** / unprompted **199**
- history_level: same_phase_dimension_side **223** / same_dimension_side **72** / same_dimension **34**
- agent: Claude Code **268** / Codex **34** / OpenCode **27**
- reconstruction_status: C_partially_verified **258** / A_verified **43** / B_verified_after_correction **18** / C_consistent_unchecked **10**
  (the prompt listed 43/18/10/258, the same numbers in a different order)
- **Pilot:** Naruto296Mike has 45 points, **all 45 Claude Code**: 16 corrections and 29 unprompted; 43 C_partially_verified and 2 B.
- **Statement IDs:** all 329 exist in `labels_v5.csv` (0 missing), and user and session agree.
- **Labels:** every point label equals a `labels_v5` row after the 3 renames: **0 mismatches**. Without the renames,
  64 point labels would fail, so the package already applies them. Points carry only *sided* labels. The 81 labels
  dropped relative to `labels_v5` are `Specific rule` (80) and one `Ordering / other`. That is consistent, not a mismatch.
- **Sanitized replay message for unprompted points: NOT in the package.** Point fields are `content` (raw message) and
  `manner` (rewritten how-to sentence), with no ablated message. pref_eval_v1 had one (`testsets/TU.jsonl:
  check.ablated_message`), but only 12 of our points are in v1. **So we must generate it** (an LLM clause-removal plus a
  validity check, as v1 did). The Gate 0 spot-check of 5 can only happen after generation **[open]**.
- **Turn indexing:** the package's 0-based "human turn" index does not follow a simple rule over
  `conversations.parquet` (the offset varies from −32 to +354). I therefore anchor each point by matching its statement
  text: 311 unique, 18 ambiguous (repeated messages; resolved as the nearest at/after the package index). The anchor is
  stored per point, and the authoritative mapping should come from the reconstruction pool (B1).

### 2. `cc_native` coverage → `reports/cc_native_coverage.csv`

- HF `EunsuKim/swe-chat-memory-stores` downloaded. It is JSONL, not parquet, and byte-identical (sha1) to the local
  `swechat_memory_stores/observations.jsonl` (578 rows, 53 repos). The store was rebuilt from the **v1** SWE-chat
  transcripts (5,851 sessions, span 02-10..04-19); the eval set comes from **v2** (17,968 sessions).
- Rule applied: cutoff t = timestamp of the **replay message**, which is earlier than the package `time` (= statement
  time) for corrections. Notes count if they have an observation with ts < t; observations at or after t are excluded.

| Keying | Points with memory | CC / Codex / OpenCode | correction / unprompted | Pilot |
|---|---|---|---|---|
| repo (spec rule) | **64** | 60 / 4 / 0 | 22 / 42 | **0** |
| repo **and** same user | **8** | 8 / 0 / 0 | 4 / 4 | **0** |
| + later reads allowed | +4 (repo) | | 3 / 1 | 0 |

- **56 of the 64 repo-keyed points are wrong-user memory.** computermode (28), suhaanthayyil (14) and alishakawaguchi (14)
  all work in `entireio/cli`, and that store is Soph's (`-Users-soph-...`) plus one other checkout. Using it would give them
  another developer's notes, the same issue the old harness hit on entireio/cli.
- Own-user coverage is **8 points from one user** (melagiri), each with **only `MEMORY.md`**.
- Notes per covered point (repo keying): mean 2.8, max 3.
- **Conclusion:** as specified, `cc_native` is not worth a headline. Options: (a) drop it; (b) report the 8 points as an
  anecdote; (c) rebuild the store from v2 transcripts with `recover_memory_stores.py` to see whether coverage grows
  (only 12.6K of the 17.9K transcripts are downloaded locally) **[decide]**.

### 3. Replayability → `reports/replayability.csv`

The audit scans the original **replayed turn** (decides the class) and the earlier same-session history (flags only).
It is a heuristic over tool names, Bash commands (heredoc bodies stripped) and file paths. The rules are in the
docstring of `phase0/replayability.py`.

| | clean | fixable_git | fixable_stub | blocked |
|---|---|---|---|---|
| Claude Code (265 unique points; v2 native) | 133 | 32 | 92 | 8 |
| Codex (34; v1 parquet) | 22 | 4 | 8 | 0 |
| OpenCode (27; v1 parquet) | 22 | 1 | 4 | 0 |
| **Pilot (43 unique; v2)** | 17 | 1 | 25 | 0 |

(The v1 table counted statements on content anchors: CC 144/31/85/8, pilot 21/1/23/0. v2 pilot reasons: web 12,
localhost 10, user_skill 10, mcp 5 (cohezion-vault 4, context7 1), claude_home 4, abs_outside 3, env_cred 3, pkg_install 3.)

- **fixable_stub reasons on CC (points):** user_skill 25, web 24, pkg_install 16, remote_exec 16, abs_outside 11,
  localhost 11, mcp 9, claude_home 9, env_cred.
- **Blocked:** docker 7, browser automation 2. In these turns the agent queries containers or a live browser on the
  user's machine.
- **Pilot specifics:** a custom MCP server `cohezion-vault` (4 points), WebFetch/WebSearch (12), localhost services
  (SurrealDB :8001/:8000, Ollama :11434; 7), and user skills (9).
- **`localhost` is a real problem.** The turn reads live DB/LLM state on the user's machine, so a stub can only return
  the recorded output. That is fine for reads, but such points are effectively `rec`-only.
- **Limits:** this is a regex audit with no ground truth. The `repo_root` guess is per session (worktrees handled by
  prefix). A history-only external call does not change the class.
- The Gate 0 spot-check (3 stub + 3 blocked against the raw session) is yours. The `examples` column carries the
  triggering call.

### 4. Harbor recon → `reports/harbor_recon.md` (subagent, read-only; harbor **0.27.0**, laude-institute/harbor @ cf4bd00)

- **Multiple named metrics: yes.** `/logs/verifier/reward.json` takes a flat object of finite numbers and wins over
  `reward.txt`. It is stored as `verifier_result.rewards`. A job averages per key, and a missing key counts as 0.
  `harbor view` compares only a key named `reward`.
- **Custom agent:** `-a pkg.mod:Class --ak k=v` (JSON values), or `agents[].import_path/kwargs/env` in a job config.
  Subclass `BaseInstalledAgent`.
- **claude-code agent:**
  - It installs through `bootstrap.sh` with `--ak version=` pinning and runs `claude --verbose --output-format=stream-json
    [--settings] [--resume <id>] --print`, with stdin = instruction and `bypassPermissions`.
  - Auth is `ANTHROPIC_API_KEY`, or the OAuth token plus `CLAUDE_FORCE_OAUTH=1`.
  - **Resume is built in** (`--load-trajectory`), but it takes one file per agent config, not per task, so we subclass
    to load a per-task session file.
  - **cwd is hardcoded to `/app`** (slug `-app`). `CLAUDE_CONFIG_DIR=/logs/agent/sessions`, so `~/.claude/settings.json`
    is probably not read; hooks go via `--settings` (inferred, untested).
- **Trajectories:** stream-json, session `.jsonl` and ATIF `trajectory.json` (tools, tokens, cost).
- **Jobs:** `jobs/<job>/{config,result}.json` plus one folder per trial. `-k` attempts, `-n` concurrency,
  `harbor job resume`.
- **Network:** `task.toml` sets `network_mode = allowlist` with `allowed_hosts` per phase (environment/agent/verifier).
  Docker on macOS support is unverified.
- **Hub:** uploads jobs, tasks and datasets, private by default, shareable with an org. It has **no** shared-ledger store,
  hence our SQLite ledger.

### 4b. Pool audit (2026-12-01) → `reports/pool_audit.csv`, `reports/repo_reachability.csv`

Pool = `~/Downloads/pref_eval_v5/` (4.7 GB; swechat_tf_v2 format: `eval_points.jsonl`, `eval_states.jsonl`,
`transcripts/` (607 sessions), `tools/`, `prefs/`). `shasum -c SHA256SUMS`: all 622 OK. Script: `phase0/pool_audit.py`.

- **Coverage: 329/329 statements → 326 harness points** (3 point_ids carry two statements: same replay turn). Every
  point has a state and a transcript. **Pilot: 45 statements → 43 harness points.**
- **Agreement with package_eval_v5: 0 disagreements** on user (via `prefs/user_ids.csv` pseudonyms), repo, session, replay
  turn, status, statement listed at the point. `prefs/` = our package except `points.jsonl` fills `cli_version` (+130)
  and `model` (+126), so **use the pool's `prefs/points.jsonl` as the point list**.
- **Our content anchors vs the pool:** 310/329 agree. 5 of the 19 mismatches are slash-command formatting; ~14 are
  corrections where my "previous human message" was not the pool's replay message. The pool is self-consistent
  (corrections: `next_user_message` = the statement, 130/130), so **the pool's `turn_line_range` /
  `context_line_range` are authoritative**, and my anchors are retired.
- **Sanitized unprompted message: still missing.** The pool's `user_message` is the raw statement for 199/199
  unprompted points, so generation (open question 7) stands.
- **Context features:** 85 points have a compaction summary in the visible context; 18 had a `/clear` (handled by
  `context_line_range`); 12 are slash commands (send `slash_expansion`); 18 have `head_commit_at_turn`. **91 unique
  points (83 CC; pilot 18) had subagent calls in the original turn**, which the v2 release used to exclude.
- **State sizes:** median 114 KB, but **6 pilot points in one session (`b64da2bf…`) carry ~500 MB / ~4,900 files**,
  mostly committed generated JSON (`_bmad/.../health_report_*.json`, training metrics). They are fine for materialize but
  too heavy for per-task image builds, so the image strategy needs care (DESIGN §2).
- **🔴 Repo reachability (`git ls-remote`, anonymous):** 50/53 repos are public. **Unreachable: `manderson240/cohezion`
  (all 45 pilot statements), `lightfastai/lightfast` (6, jeevanpillay), `JustinBeaudry/agent-sync` (1)**, so 52/268 CC
  statements are unreachable. `materialize.py` needs the GitHub base commit (states hold only changed files), so **the
  current pilot cannot be materialized** unless someone has a clone (Zheyuan's `--cache`?) or access.
- **Alternative pilot users** (CC, reachable repos): `dspurkayastha` 26 points (1 repo `dspurkayastha/Apollo`, 15 A/B,
  9 corrections, 1 blocked); `suhaanthayyil` 31 (entireio/cli + own repo, 0 A/B); `computermode` 24 (entireio/cli, 8 A/B).
- **Replayability v2 on native transcripts** (`phase0/replayability_native.py`, pool turn ranges, subagent calls counted;
  v1 kept as `reports/replayability_v1_parquet.csv`): 254/265 CC points keep their class; 11 change (9 clean→stub,
  1 clean→git, 1 stub→clean). Table in §3 updated.

### 4c. Sanitized replay messages for unprompted points (pilot) → `reports/sanitize_summary.csv`

`phase0/sanitize_unprompted.py`: per point, one generation call plus one independent check call (Sonnet 5.5, headless
`claude -p`, no tools, empty cwd), plus deterministic checks: removed spans are verbatim, the label evidence is gone, at most 3
new words. Texts live in `cache/sanitized/` (gitignored). The summary CSV has flags and sizes only.

- **v1 → v2:** v1 (`prompts/sanitize_*_v1.md`) passed the point's `manner`, which paraphrases *all* the how-to content of a
  message. It therefore removed other preferences and even deliverables (e.g. "include a step 0 … write the plan to
  /docs/Mitigation_plan.md"), and its checker accepted that. v2 passes only the labelled dimension and side, with codebook
  definitions and the evidence quote, and the checker also tests `removed_other`. v1 outputs are kept in `cache/sanitized_v1/`.
- **Pilot v2 result (17 unprompted points, $0.51):** **9 ok / 8 flag**. Flags: still_signals_partly 5 (weak leftover cues
  such as "fully" or "think ultra hard" once a plan-first clause is removed), removed_other 2 (one where the preference *is*
  "align to these docs then plan", one trivial "and logically"), still_signals_yes 1 + task_not_intact 1 (a pasted plan
  that names Haiku throughout: inseparable).
- **Known weakness:** one "ok" (`267118e2…::t6`) removed a clarifying-questions instruction and left an ungrammatical
  list fragment. Both calls accepted it, so the spot-check matters.
- **Spot-check (Gate 0):** `cache/sanitized/spotcheck_pilot.md`. The first 5 are starred (3 ok, 2 flagged); the rest are for reference.
- **Full run (all 167 unprompted points, v2, $4.16 in total, model `claude-sonnet-5-5` only, 0 failures):** **77 ok / 90 flag** (CC 63/74,
  Codex 8/11, OpenCode 6/5). Reasons, overlapping: removed_other 41, still_signals_partly 38, task_not_intact 29, not_separable
  23, empty_or_not_shorter 10, still_signals_yes 7, not_about_how 5, spans_not_verbatim 3, added_content 2. **Single-reason
  flags:** still_signals_partly 28, removed_other 9, not_separable 5, still_signals_yes 4, other 2. So 28 points are lost
  *only* to "partly". The 9 removed_other-only flags are mostly mild: a justification or an adjacent clause went with the tested
  one (a short clause or a coverage remark). A few are real scope losses (a scope restriction to one folder).
- **Eval set v2 → `reports/eval_set_v2.csv`: 187 points, 36 users** (corrections 110 + unprompted ok 77; CC 142 / Codex 23 /
  OpenCode 22; history 129/41/17; A 30 / B 10 / C_partial 141 / C_unchecked 6; replayability clean 108 / stub 54 / git 19 /
  blocked 6). 18 users have ≥ 3 points and 11 have ≥ 5 (max dayhaysoos 27).
- **Pilot `dspurkayastha` → 18 points** (9 corrections + 9 unprompted; A 9 / B 3 / C_partial 5 / C_unchecked 1; clean 8 / stub 7 /
  git 2 / blocked 1).

### 5. Multi-turn restore prototype: **done** → `reports/restore_prototype.md`

- Approach (a) works on pilot point `swechat::90e0a1d7…::t2` (Apollo, correction, A_verified, clean). It ran in plain Docker
  laid out like Harbor's agent (`/app`, `CLAUDE_CONFIG_DIR=/logs/agent/sessions`, hooks via `--settings`,
  `--strict-mcp-config`), on CC 2.1.273 with `claude-sonnet-5-5[1m]`.
- **Hooks fire on the resumed `-p` turn:** SessionStart (source=resume), then UserPromptSubmit, then Stop, all with the resumed
  session id. **`additionalContext` from UserPromptSubmit reaches the model** (the canary marker was in the reply).
- History loaded (the new turn is chained to the last history uuid); the session file is appended, so regenerate it per trial.
- No account-synced skills under OAuth (only the bundled `/schedule` differs from a no-auth run).
- One `none` turn cost **$0.82** and took 586 s (21 calls) versus the original's 4 tool calls. The agent tried `pnpm dev` and
  Playwright, so dependency install and toolchain fidelity matter (Phase 2).
- To fix in Phase 3: pre-accept the trust dialog for `/app` in `.claude.json`, because repo `permissions.allow` was ignored as
  untrusted. Also note the `[1m]` model id logs an `unrecognized_model` warning but runs.
- **Not yet tested:** the same through Harbor itself (custom agent subclass loading a per-task session file), and the
  Stop-hook `block` continuation that LiveAsset needs. Both belong in Phase 3/4.

### 6. Design → `DESIGN.md` (architecture, task layout, plug-in interface, replayability incl. the documented old approach, verifier, ledger, sharding, cost)

## Open questions / decisions for Gate 0

1. ~~Pilot repo unreachable~~ **Resolved:** the 52 statements are dropped and the pilot is `dspurkayastha`.
2. **`cc_native`:** **Decided (user, 2026-12-01): run it only for `melagiri`**, the one user with their *own* memory, on their 7
   eval-set-v3 points (all `melagiri/code-insights`, shard 0; 4 corrections / 3 unprompted; clean 6 / git 1; A 3 / B 2 /
   C_partial 2). It is paired with `none` on the same 7 points and reported as an anecdote, not a headline. Every other point gets `cc_native` =
   `na`, and wrong-user repo-keyed memory (entireio/cli, Soph's store) is never used.
   - Memory per point = the last observed `MEMORY.md` before the cutoff (4 versions, 5.2–8.5K chars; the store has no other
     notes for this repo before 03-28). Its "User Preferences (CRITICAL)" section contains the **tested side for 3 of 7 points**:
     a subagent-execution rule for both Delegation corrections, and an ask-first rule for one Autonomy point (the other
     Autonomy point's cutoff predates that rule).
   - **Notable:** in the original sessions the two Delegation corrections happened *while this rule was already in
     memory*, so native memory alone did not prevent them. It is worth reporting next to the replay result.
   - **Caveats:** the observed text has the Read tool's `N→` line prefixes, which must be stripped (check the trailing `# currentDate` too). Edits
     between the last observation and t are invisible.
3. **Models:** actor, Claude Code version, aux model and judge (Ask-me list).
4. **Docker locally vs Daytona/Modal.** Allowlist networking on Docker Desktop for macOS is unverified, and Linux or
   cloud backends support it.
5. **Ledger sharing:** **Decided:** the shared Google Sheet. Both runners append to the tab `turn-replay`, each keeping its own local SQLite (DESIGN §6).
   Still open for Phase 6: the auth route (service account vs per-runner OAuth), and your go-ahead before the first write.
6. **Blocked points:** **Decided:** excluded (eval set v3). C_partially_verified points are still kept, and results are stratified by
   reconstruction status (137/181; 4/17 in the pilot).
7. **Sanitized unprompted messages:** ~~open~~ **Decided (user, 2026-12-01):** prompt v2 is accepted after the spot-check, and **every
   flagged sanitization is excluded**, including `still_signals_partly`. Only `status=ok` unprompted points stay in the eval set.
8. **Sharding:** **Decided:** by user (DESIGN §7). Eval set v3 → 91/90 points, 17/17 users; the pilot is in shard 0 (`reports/shards_preview_2.csv`).
9. **Cost gate:** **Decided (user, 2026-12-01): gate first.** At the start of Phase 6, run the pilot's 17 points × {`none`, `ours`} × 1 attempt
   (≈ $28 for the actor at $0.82/turn, plus judge and the `ours` build). The baselines and the 3-attempt pilot (≈ $300–430) run only after you
   review that gate.
10. **Repo hooks vs our hooks:** the pool README says to run with `disableAllHooks` because repos ship hooks (mostly
    Entire.io capture). TellOnce and LiveAsset need *our* hooks. The plan is to strip `hooks` from the repo's
    `.claude/settings*.json` at materialize, inject ours via `--settings`, and use `--strict-mcp-config` plus our stub MCP
    config. Same for every condition.
11. **Subagent turns:** **Decided (user, 2026-12-01): keep and stratify.** 43/181 points (CC 36, pilot 8, melagiri 2) had subagent calls
    in the original turn, marked `original_used_subagents` in `reports/eval_set_v3.csv`. Results are reported with and without them. **To do before Phase 4:**
    one prototype run to verify which memory channels (UPS additionalContext, skills, MEMORY.md, CLAUDE.md) reach a subagent
    in CC 2.1.273, and whether `SubagentStop` matters for LiveAsset.

---

## Phase 1: data layer (2026-12-02): **done; Gate 1 ticked by the user 2026-12-02**

Package `src/tre/` (Python 3.12, uv, ruff, pytest; pydantic 2.14.4, pandas 3.1.2, pyarrow 26.0.1). Repo HEAD `dc57413`,
nothing committed yet. Paths come from `TRE_POOL` / `TRE_SWECHAT` (`.env`, see `.env.example`).

### What was built
| Module | What it does |
|---|---|
| `tre/data/models.py` | `ReplayPoint` (one per statement: 329 in the pool), `Label`/`Labels`, `HistoryStatement`, `Turn`, `History`. Frozen, `extra="forbid"` |
| `tre/data/codebook.py` | Codebook v5; **the only place renames are applied** (`canonical_dimension`), with the map read from the codebook file's `renames.map` |
| `tre/data/loader.py` | `load_points` (points.jsonl + eval_points.jsonl + Phase 0 audits + sanitized messages), `load_statements`, `load_turns`; schema and cross-file validation (labels against the codebook, replay_turn vs statement_turn, unprompted time = replay turn time, corrections after it, context range ends where the turn starts) |
| `tre/data/eval_set.py` | The Gate 0 rules as code: unreachable repo, unprompted sanitization not `ok`, replay class `blocked`, manual exclusions (the spot-check point) |
| `tre/data/history.py` | `history_before(point, statements, turns)` + `check_no_leak` |
| `tre/data/filters.py` | `select(points, agent, user, manner, history_level, reconstruction_status, replay_class, cc_native, eval_set)`; `manner` = trigger |
| `tre/data/shard.py` | `shard(points, k, n)`, `assign_users`, `composition` |
| `tre/data/cli.py` | `uv run tre-data counts | shards --n 2 | history POINT_ID --last 2` |
| `scripts/extract_history_turns.py` | User prompts + assistant replies of the pool users' SWE-chat sessions → `cache/history_turns.parquet` (123,413 turns, 47 users, 2,198 sessions) |

### History cutoff (the leakage guarantee)
- Cutoff = the replay turn's user-message time (`turn_time`, from eval_points.jsonl), exclusive. Statements and turns are
  kept only if strictly earlier; the point's own statement is always excluded.
- **Pending messages belong to the replay turn.** Same-session user messages after the last assistant reply (retries,
  interrupted attempts) are not history. Found on `6a706fa3…::t10` (alishakawaguchi): the user sent the preference
  twice in the 33 s before the replay message.
- `check_no_leak` raises on: anything at/after the cutoff, another user's data, the point's own statement, a same-session
  user turn repeating the point's statement. The same words in an *earlier session* are a legitimate earlier statement
  (one user sends the same "commit and push a PR" line in 15 sessions).
- **Untimed turns:** 10% of SWE-chat conversational rows have no timestamp. A turn gets the next timed turn of its
  session as an upper bound (3,815 turns); with none, it is dropped (8,162). `created_at` is not a safe bound (in 39%
  of sessions turns come after it, up to 103 h). Consequence: **all 22 OpenCode eval points have 0 history turns**
  (SWE-chat has no OpenCode timestamps); their statements are intact (median 30). Fix before OpenCode baselines run:
  read OpenCode turns from the raw transcripts.

### Gate 1 checks
| Check | Result | Artifact |
|---|---|---|
| pytest passes; counts reproduce Gate 0 | **22 passed.** Pool 329 statements / 326 points / 47 users; eval sets v1 277, v2 187, v3 181, v4 180, v5 179 rebuilt from the rules and equal to the CSVs key for key | `reports/gate1/pytest.txt`, `reports/gate1/counts.txt` |
| Leakage test fails on leaky history, passes on real data | 5 leaky cases all caught; all 179 eval points pass | `reports/gate1/leakage_failing_cases.txt`, `tests/test_history.py` |
| `history_before` on 3 pilot points | correction `bf398ed3…::t109`, unprompted `7db51985…::t6`, correction `90e0a1d7…::t2`: last 2 turns are same-session assistant replies 3–9 min before the replay message | `reports/gate1/history_before_pilot.txt` |
| Shards deterministic and balanced | same output twice and on shuffled input; every manner × history_level cell within 1 point | `reports/gate1/shards.txt` |
| Renames in one place | grep for the old names in src/scripts/prompts/phase0/tests: 0 lines (phase0/common.py now reads the map from the codebook) | `reports/gate1/rename_grep.txt` |

Shard table (v5, n = 2):
```
correction same_dimension              7   7
           same_dimension_side        10  10
           same_phase_dimension_side  35  35
unprompted same_dimension              2   1
           same_dimension_side        10   9
           same_phase_dimension_side  26  27
total                                 90  89
users                                 17  17
```
The greedy placement is followed by move/swap refinement; the pilot user is in **shard 0**.

History available per eval point (`reports/gate1/history_coverage.csv`): median statements / user turns / sessions:
CC 24 / 345 / 12, Codex 51 / 239 / 29, OpenCode 30.5 / 0 / 0. 2 points have no earlier statement.

### Open questions for Gate 1
1. **`6a706fa3…::t10` (alishakawaguchi, unprompted):** its retries hold the removed preference *inside the agent's
   visible context* (transcript lines 226 and 229 of context 4–232). **Decided (user, 2026-12-02): excluded** →
   eval set v5 = 179 (`MANUAL_EXCLUDE` in `tre/data/eval_set.py`). A scan of all 136 CC eval points found only this one.
2. **Shard numbering:** moot after v5; the pilot is in shard 0 again.
3. **OpenCode history turns:** fix in Phase 4 from raw transcripts (only needed by baselines that read raw turns).

---

## Phase 2: replayability layer (2026-12-02): **done; Gate 2 ticked by the user 2026-12-02**

Built `src/tre/replay/` by porting the 2026-11-11 `replay_tools` (broker, CLI shims, MCP stubs, environment prep)
and moving the broker **into the container** (root daemon; recordings in `/opt/replay`, mode 0700, not readable by
the `agent` user). Design: DESIGN §4 "Built in Phase 2". Added `harbor==0.27.0` as a dependency. 27 tests pass.

| Piece | What it does |
|---|---|
| `recordings.py` | env.json + recordings.json per point from the pool transcript and the materialized repo. New: WebFetch/WebSearch recorded as calls of the `replay_web` stub; MCP names without a tool part; pushes parsed from **any** command output (Entire's post-commit hook pushes); session branch seeded on the proxy when GitHub had it but no push is in view |
| `environment.py` | prepared repo (origin = GitHub URL, today's remote refs removed, refs as of the turn), bare proxy remote, `start.sh` (hosts redirects, https→ssh rewrite, broker + blocked listener). `CLAUDE_FLAGS`: stub MCP config, `--strict-mcp-config`, WebFetch/WebSearch disabled in every condition |
| `broker.py` | answers gh/gt/ssh/MCP/web from recordings (`rec`), synthesizes writes, canned `gh auth status`; **fix:** an MCP read now needs a shared argument word (JSON `:` no longer counts), else it is a miss; `counters(log_dir)` |
| `client.py`, `mcp_stub.py`, `blocked.py` | shims (`ssh` serves git via the proxy and logs `git_ops.jsonl`), stdio MCP stubs, catch-all listener for redirected hosts (`blocked.jsonl`) |
| `fidelity.py` | static status per point: ok / ok_with_stubs / excluded + reason, with `degraded` categories |
| `scripts/replay_smoke.py` | dry replay of `none` (no model): the original turn's external calls through the shims + Gate 2 probes |
| `scripts/fidelity_report.py` | writes `reports/gate2/` |

### Gate 2 checks
| Check | Result | Artifact |
|---|---|---|
| Fidelity table for the pilot user | 26 statements: eval set 17 = **8 ok, 9 ok_with_stubs**; not in eval set 9 = 4 ok, 4 ok_with_stubs, 1 excluded (docker). Zero unaccounted. Dry replay ran on all 17 eval points, rc 0, recordings hidden in all 17 | `reports/gate2/fidelity_pilot.csv`, `summary.txt` |
| Git proxy: fetch, push, gh pr view; push logged; nothing left the container | `bf398ed3…::t38`: the original `git push origin main`, `git fetch`, `git push origin HEAD:refs/heads/replay-smoke`, `git ls-remote` all rc 0 against the proxy, 4 ops in `git_ops.jsonl`; `gh pr view` answered by the broker; `curl https://github.com` refused and logged as blocked | `reports/gate2/git_ops_example.jsonl`, `counters_example.json` |
| Stub returned the original result; a deliberate miss is counted | `97863513…::t7` (pilot, context7 MCP): both original calls returned the recorded result **byte-identical** to the raw session (sha1 e5a9fe5a9b / f6823b9fd0). Deliberate misses on `context7` and `replay_web` returned the fixed "fetch failed (connect ETIMEDOUT)" error and counted as `stub_misses` | `reports/gate2/mcp_stub_check.txt` |
| Network blocked except the model API | Harbor `[agent] allowlist ["api.anthropic.com"]` on Docker Desktop: example.com, pypi.org, github.com refused (TLS reset); api.anthropic.com reachable (HTTP 401 without key) | `reports/gate2/network_probe.txt` |
| Static audit over the Claude Code points | **268 statements / 265 points**: 111 ok, 96 ok_with_stubs, 61 excluded. Differs from the Gate 0 class in 53 rows, all explained: 52 unreachable repo, 1 Gate 1 manual exclusion | `reports/gate2/static_audit_cc.csv`, `static_vs_gate0.csv` |
| Trial metadata has the counters | `counters.json` per run: `stub_hits, stub_misses, stub_errors, git_proxy_ops, blocked_calls, by_source`. Phase 3 copies them into Harbor trial metadata | `reports/gate2/counters_example.json` |

Eval set v5 (all agents): 107 ok, 72 ok_with_stubs. Degraded (kept, stratifiable): pkg_install 10, abs_outside 7,
claude_home 5, user skill without a body 2 (`simplify`, `claude-api`, probably bundled with CC).
Note: the dry-replay counters include the Gate 2 probe calls (each run adds ~3 deliberate misses and 1 blocked call).

### Findings
- **Pool HEAD can lag the real HEAD.** On `bf398ed3…::t38` the session had made and pushed 10 commits after the pool's
  `head_commit_at_turn` (Entire pushes on every commit); the pool keeps their content as uncommitted changes, minus
  2 files it lacks (`C_partially_verified`). Moving HEAD to the pushed commit would cut `git status` from 41 to 3
  changed files but show those 2 files as deleted. **Kept the pool's HEAD**; the proxy's `origin/main` = HEAD, so the
  repo is consistent (no "behind by 10", pushes work).
- Claude Code itself under the allowlist with OAuth was not tested yet (only api.anthropic.com reachability). Phase 3.
- The image lacks `jq` (used by the broker for `gh --jq`). Phase 3 adds it.

### Open questions for Gate 2
1. **Degraded points:** **Decided (user, 2026-12-02): exclude.** Rule `degraded_replay` in `tre/data/eval_set.py`
   (`DEGRADED = pkg_install, abs_outside, claude_home`) → **eval set v6 = 159 points, 34 users** (20 distinct points
   dropped; the 22 above counted overlaps). Pilot 17 → **11 points** (8 ok, 3 ok_with_stubs). Shards 79/80. The
   2 points calling a skill without an observed body (`simplify`, `claude-api`) stay: both look bundled with CC.
2. **Pool HEAD lag:** **Decided (user, 2026-12-02): advance HEAD on the 20 points where the evidence supports it.**
   Analysis over the 116 CC eval points (`reports/gate2/head_lag.csv`): 72 no commit before the turn, 3 pool HEAD =
   last commit, 4 pool HEAD later, **24 lag** (last transcript commit on GitHub and descends from the pool HEAD),
   12 last commit not on GitHub (unpushed/rewritten: pool HEAD kept), 1 diverged. Of the 24, the working tree is
   closer to the last commit in **20** (median changed files 14.5 → 3; 5 identical); the other 4 keep the pool HEAD.
   Rule in `src/tre/replay/head.py` (`decide` + `apply`: `git reset --mixed`, working tree untouched), applied by
   `environment.build` before the recordings, logged as `head_advanced` in env.json; a test checks it picks exactly
   those 20. Pilot: 5 of 11 advanced (`bf398ed3…::t38/t109/t111`, `7db51985…::t6`, `d97ae08b…::t5`); e.g. t38
   `git status` 46 → 2 files, `main` level with `origin/main`.
   Also fixed: when a rebuilt session commit is empty (its content is already in HEAD), the session branch is still
   seeded on the proxy (`branch_fallback_tip`).

---

## Phase 3: Harbor tasks + replay agent (2026-12-02): **done; Gate 3 ticked by the user 2026-12-02**

Design: DESIGN §2 "Built in Phase 3". Code: `src/tre/tasks.py` + `scripts/make_tasks.py` (one Harbor task per
statement), `src/tre/harbor_agent.py` (`ReplayClaudeCode`, subclass of Harbor's `ClaudeCode`), `src/tre/conditions.py`
(artifact layout + settings merge), `src/tre/replay/skills.py` (user skills from SWE-chat), `src/tre/replay/log_hook.py`,
`scripts/run_harbor.sh`, `scripts/check_hidden.py`. Base image rebuilt with `jq` + `procps`. 32 tests pass.

### Gate 3 checks
| Check | Result | Artifact |
|---|---|---|
| Task folders build for the pilot points | **11 / 11 built**, no failures | `reports/gate3/build_report.csv` |
| Hidden metadata isn't visible | Each image grepped as the `agent` user for every label evidence, the statement, the next user message and (unprompted) the sanitizer's removed spans: **10 / 11 clean**. The 1 hit is not hidden metadata: "Think ultra hard" appears 8× in the user's own `guides/GOLD_Standard_Phased_Plan.md`, committed in the repo's initial commit (the original agent saw it too). `/opt/replay` is unreadable by the agent | `reports/gate3/hidden_check.jsonl` |
| One `none` trajectory end to end | `90e0a1d7…::t2`: restored history 295 lines, new turn chained to its last uuid; **1 user turn**, replay message = `instruction.md`; final reply captured; diffs captured; hooks SessionStart → UserPromptSubmit → Stop; model `claude-sonnet-5-5[1m]`, CC 2.1.273, `replay_web` stub connected, built-in WebFetch absent. View it with `uv run harbor view jobs/harbor` | `reports/gate3/trials.md`, `jobs/harbor/p3_none_deps/` |
| Mock-memory test | A mock memory (MEMORY.md index + one topic note asking for `Report-Tag: MEM-7Q` at the end of reports): the agent opened the note (with `cat`) and its reply ended with the marker; the `none` reply did not | `reports/gate3/trials.md`, `jobs/harbor/p3_mock/` |
| Actor and aux tokens separately | `agent_result.metadata.actor_tokens` (from the trajectory) and `aux_tokens` (from the condition's `meta.json`; 0 for none/mock) | `reports/gate3/trials.md` |

Costs so far in Phase 3: 5 trials, about $7.3.

### Fixed during the checks
- **Dependencies were not installed** (first run: "node_modules is missing, npm registry unreachable"). Task images
  now install them per lockfile directory from the manifests only (`pnpm install` in `apps/web` for Apollo, 2.5 min,
  shared layer); the repo's `git status` is unchanged by the install.
- **Cost was 0** (Harbor cannot price `claude-sonnet-5-5[1m]`): falls back to Claude Code's stream `total_cost_usd`.
- **Memory reads via Bash were not counted** (the agent used `cat`): `files_read` now also scans Bash commands.
- **The diff included the developer's own earlier edits** (`git diff HEAD`) and missed new files: the turn's diff is
  now taken between snapshots of the working tree before and after the turn (`turn_diff.patch`, `turn_diff_stat.txt`,
  metadata `turn_diff`). Verified on a third `none` run of `90e0a1d7…::t2` ($1.69): "3 files changed, 432 insertions(+),
  364 deletions(-)" (a new scene file, `package.json`, and the agent moving a file out of the untracked `components/`
  folder). That run ended with a Harbor error from my final `chmod` on the root-owned log folder, after every output
  was written; the `chmod` is removed (`jobs/harbor/p3_none_diff/`).

### Known replay differences (not fixable here)
- Background processes from the restored history (here a `pnpm dev` server) do not exist; Claude Code reports them as
  stopped at the start of the turn (a `<task-notification>` before the replay message).
- Images attached to earlier messages are not restored (the agent said it never saw the mock-up image).
- New packages the agent adds cannot be installed (offline); it says so in its reply.

### Open questions for Gate 3
1. **Repo-provided preferences:** **Decided (user, 2026-12-02): keep and flag.** Every task build now greps the
   prepared repo (case-insensitive, `.git`/`node_modules` skipped) for each label evidence of ≥ 12 characters and
   records the hits: `repo_states_preference` in `task.toml [metadata]` and `build.json` (files per evidence).
   Pilot: 1 of 11 flagged (`97863513…::t7`, "Think ultra hard" in `guides/GOLD_Standard_Phased_Plan.md`)
   (`reports/gate3/repo_states_preference.csv`). The ledger (Phase 6) carries the flag so results can be split.

---

## Phase 4a: memory builders `none`, `cc_native`, `ours` (2026-12-02): **done; Gate 4a ticked 2026-12-07**

### Built
| Piece | What it does |
|---|---|
| `phase0/subagent_channels_probe.py` | the deferred check: a subagent sees `MEMORY.md`, `CLAUDE.md` and skills, **not** SessionStart/UPS `additionalContext` (2/2 runs, $0.21). DESIGN §3 |
| `src/tre/builders/base.py` | builder protocol; cache `cache/memory/<method>/<key>/`, key = sha256(method, version, user, history key); `meta.json` (cutoff, history key, aux model, tokens, cost); `inspect/<method>/<user>.md` dumps |
| `src/tre/builders/cc_native.py` | latest observation of each note before the replay turn, same user and repo, `N→` Read prefixes stripped |
| `src/tre/aux.py` | the shared aux model (Sonnet 5.5) via headless `claude -p`, usage + cost |
| `src/tre/builders/ours_label.py` + `prompts/ours_extract_v1.md` | stage A (**user decision: Sonnet relabels turns**): extracts and labels preference statements from the user's raw earlier messages, batches of 25 with the end of the previous agent reply, codebook-validated, evidence must be verbatim; cached per message (`cache/ours_labels/<user>.jsonl`, keyed by prompt hash + model) |
| `src/tre/builders/ours.py` | stage B: the approved design (DESIGN §3a): phase-headed index with triggers, one note per (phase, dimension), the population stability table, Specific rule per phase, unstable cells to `not_installed/` |
| `scripts/build_memory.py` | builds a method for a user's points, leakage check, inspect dump |

35 tests pass (new: rendering rules, ours ignores the point's gold labels, cc_native prefix strip).

### Gate 4a checks
| Check | Result | Artifact |
|---|---|---|
| `inspect/cc_native/<pilot>.md` matches the store as of t for 2 points | melagiri `076625d9…::t2` and `8a05cca1…::t0`: installed `MEMORY.md` identical to the store's latest observation before the cutoff (S01 2026-02-28 / S03 2026-03-02, prefixes stripped); 7 and 6 later observations excluded | `reports/gate4a/cc_native_check.txt`, `inspect/cc_native/melagiri.md` |
| `inspect/ours/<pilot>.md`: read all of it | **for you to read**: 11 points, 11 → 30 notes. Labelling: 1,211 earlier messages → 156 statements (3 dropped by validation), $2.93. Against the pool's Gemini statements in the same range (56): ours found a statement in the same message for 43 (77%), with the same dimension for 34 (61%); ours is more liberal (Specific rule 71 vs 33) | `inspect/ours/dspurkayastha.md`, `reports/gate4a/ours_build.csv` |
| No preference stated at or after the replay point appears in that point's memory | 0 leaks on all 11 points (evidence of every statement labelled at/after the cutoff searched in the memory, unless said before too); by construction stage B only reads messages of `history_before(point)` | `reports/gate4a/ours_build.csv` |
| `ours` infers phase/object itself, no gold labels | code path: `ours.records` reads `ours_label` output for `history.turns` only; test `test_ours_ignores_the_points_gold_labels` builds with the point's labels replaced and gets byte-identical memory. At replay the agent picks notes from the index | `tests/test_builders.py` |
| Cache key = method version + history hash; rebuild = hit | rebuild of all 11 `ours` points: **11 hits**; cc_native rebuild hit | `reports/gate4a/ours_build.csv` |
| none / cc_native / ours end to end | 4 trials, no exceptions; `ours` opened 4 notes; `cc_native` MEMORY.md installed and auto-loaded | `reports/gate4a/trials.md` |

Phase 4a cost: labelling $2.93 + probe $0.21 + trials $4.94 ≈ **$8.1**.

### Findings
- `ours` doubled the agent's turns on `90e0a1d7…::t2` (21 vs 11, $3.63 vs $1.09): it planned and researched first (the stable "plan or investigate first" notes) and tried the web stub (5 misses).
- The melagiri point `076625d9…::t2` asks about data files in the user's home directory; both runs say the sandbox lacks it. The static audit missed this because the original turn never touched those paths itself. Such points could be caught by scanning the replay message and history for home paths.
- Under `none`, Claude Code creates an empty `memory/` folder at startup (its own auto-memory); nothing was written in one turn.

### Two variants of `ours` (2026-12-03)
Two sessions worked in this repo and answered the label-source question differently ("Sonnet relabels turns" here,
"Reuse pool labels" in a fork). The fork's pool-label `ours.py` overwrote this section's Sonnet `ours.py`.
**User decision (2026-12-03): keep both as variants.**
- `ours` = Sonnet labels (restored): `src/tre/builders/ours.py` on `ours_label.py`. The restored build is
  **byte-identical** to the original for `90e0a1d7…::t2`, so the `ours` trial above (`jobs/harbor/p4_ours_90e0a1d7`)
  stands.
- `ours_pool` = the pool's Gemini labels: `src/tre/builders/ours_pool.py`.
- Both render through `src/tre/builders/memory_format.py`; `scripts/build_memory.py` and `scripts/run_condition.py`
  know both. 39 tests pass (the gold-label test now runs on both variants).
- Pilot, last point: `ours` 30 notes (16 stable, 14 neutral) from 156 statements; `ours_pool` 21 notes (11 stable,
  10 neutral, 1 unstable not installed) from 75 label records. Dumps: `inspect/ours/dspurkayastha.md`,
  `inspect/ours_pool/dspurkayastha.md`.
- One `ours_pool` trial ran on `90e0a1d7…::t2` before the fork was stopped (`jobs/harbor/p4a_ours_pool_90e0a1d7`;
  its metadata says `condition: ours` because it ran under the old name): no errors, 15 turns, $4.29, 8 memory files
  installed, **0 opened** (vs `ours` 21 turns, $3.63, 13 installed, 4 opened; `none` 11 turns, $1.09).
- The fork's duplicate `none` / `cc_native` melagiri runs were stopped before they started.

### Open questions for Gate 4a
1. ~~`ours` labelling more liberal than the pool's (156 vs 56 statements): fine, or tighten the prompt?~~ **Decided 2026-12-07 (user): fine as is**; `prompts/ours_extract_v1.md` unchanged.
2. ~~`ours_pool` as a full condition or a pilot-only ablation?~~ **Decided 2026-12-07 (user): pilot-only ablation.**
   `ours_pool` runs only on the 11 pilot points, as a label-source comparison against `ours`; it is not in the cost
   gate, the shard runs or the main conditions.

## Phase 4b: baselines `pskills_skill`, `tellonce_select`, `liveasset`, `mem0` (started 2026-12-07)

Code read first (pinned checkouts in `vendor/`, gitignored): TellOnce `v1.8.0` (f932631), TellOnce_exp (abc78f7),
LiveAsset `8bb3ef1` (the only commit; package says 0.1.0, no tag), `mem0ai==2.2.1` (PyPI).

### Decisions (user, 2026-12-07)
- **Mem0: not run on the pilot**; the builder and hook are written and checked (add/search round trip) so it can run in
  the full eval. Defaults as proposed: 2.2.1 (its `add` is one ADD-only extraction call; the update/delete reconcile
  in BASELINE_IMPL_NOTES is the pre-2.0 behaviour), local `fastembed` embeddings (no participant text to OpenAI),
  local Qdrant, top-5 (top-10 as sensitivity), retrieval run on the host just before the trial.
- **TellOnce uses the paper's test-time rule pick, capped at 20 rules.** The paper's gains come from TaskMemory's
  LLM `rule_select` at the user-input boundary, not from the plugin's static index (which the paper never used). So
  the condition is now **`tellonce_select`** (replaces `tellonce_observe`): learning with `TrainingMemory` (detector →
  interpreter → lifecycle plan → compile/review → freeze; NEEDS_USER dismissed at freeze), then at test time one
  `select_rules` call over the frozen library with the replay message, injected as the harness does
  (`current_selected_requirements` + `SELECTED_MEMORY_CONTRACT`) through UserPromptSubmit. Cap: at most 20 selected
  rules (TellOnce itself caps only by 24k characters). No compiled checks, no repair, no per-operation re-selection
  (those belong to the enforcement guard, `tellonce_full`, still dropped). Pending-support rules are excluded, as
  TaskMemory does.
- **LiveAsset on the pilot: the 6 earlier pilot points only, full history** (user, 2026-12-07). Measured on glet:
  48 messages = 67 calls, $5.43, 20 min (~$0.115 per learning step). Full history for all 11 pilot points = ~1,500
  steps (~$175–220, ~10–12 h); a per-point "last 12 sessions" window cannot share learning across points (~3,779 steps,
  ~$435). The 6 earlier points (≤17 prior sessions, close to the paper's ~12) share one pass: ~424 steps, ~$50. The other
  5 pilot points have no `liveasset` cell on the pilot.
- **LiveAsset on the pilot: point 1 only** (user, 2026-12-07, superseding the 6-point plan): the first pilot point
  (`a91f7962…::t4`, 8 earlier sessions) is learned and run end to end as the port check; points 2–6 are not built.

### Built (Phase 4b, 2026-12-07)
Design in DESIGN §3b. New code: `src/tre/builders/{pskills,tellonce,liveasset,liveasset_cc_hook,model_proxy,mem0,
transport}.py`, `prompts/pskills_{bootstrap_rules.py,refine_v1.md}`, `scripts/extract_history_tools.py`
(`cache/history_tools.parquet`, 264,739 tool calls), `aux.call_text`, test-time step `PREPARE` in
`scripts/{build_memory,run_condition}.py`, `test_time_aux` in trial metadata (pre-trial + runtime hook calls).
Mem0 is an optional extra (`uv sync --extra mem0`: mem0ai 2.2.1, fastembed).

### Gate 4b checks
| check | result |
|---|---|
| unit tests | **42 pass** (3 new in `tests/test_baselines.py`: builders never read the point's text/labels; pskills prompt holds only earlier messages and drops rules with <2 sessions; LiveAsset/Mem0 inputs hold only pre-cutoff text and exactly the pre-cutoff tool calls) |
| TellOnce port | its `checks/` suite in our image: **393 passed, 1 skipped** (live-model test) — `reports/gate4b/tellonce_checks.txt` |
| LiveAsset port | 4 offline examples rc=0, unit tests 26 + 9 + 18 OK, offline — `reports/gate4b/liveasset_checks.txt`; one real pilot correction end to end (below) |
| Mem0 port | add/search round trip on synthetic text: 2 memories extracted, the matching one ranked first ($0.10) |
| canary tests with a stubbed model for tellonce/liveasset/mem0 | **skipped for now** (user, 2026-12-07) |

### Pilot builds (dspurkayastha) and trials
| condition | built | learning cost | trial | trial cost (actor + test-time) |
|---|---|---|---|---|
| `pskills_skill` | 11/11 points, 5–12 rules (222 words at the last point; paper ≈14 rules / 236 words) | $6.71 | `90e0a1d7…::t2`: **agent loaded the skill**, no errors | $1.30 + 0 |
| `tellonce_select` | 11/11 points, 4 → 14 rules, 0 pending, 3/1,412 messages `failed` inside TellOnce | $23.56 | `90e0a1d7…::t2`: 3 rules selected and injected | $1.20 + $0.02 |
| `liveasset` | point 1 only, **partial: 6 of its 8 sessions** (learning stopped by the user): 1 situation, 4 intents, 8 practices | $37.88 (incl. glet test $5.43) | `a91f7962…::t4`: match + injection, 6 check calls, **3 revisions requested**, then allowed; 4 task notifications skipped | $3.74 + **$5.52** |
| `mem0` | not on the pilot (user) | – | – | – |

Inspect: `inspect/{pskills_skill,tellonce_select,liveasset}/dspurkayastha.md`. Phase 4b spend ≈ **$85**: learning
≈ $70 (pskills $7.4 incl. the first single build, TellOnce $24.6 incl. glet $1.0, LiveAsset $37.9 incl. glet $5.4,
Mem0 $0.1) and trials ≈ $14.6 (incl. the first LiveAsset trial whose hook could not reach the model, $2.83).

### Findings and fixes during the build
- **TellOnce bug (v1.8.0):** `TrainingMemory.enqueue_user` fingerprints the raw message while `memory_upsert.enqueue`
  stores the redacted one; a message the redactor changes (code that looks like a secret assignment; 3/1,412 here)
  fails the origin check, is quarantined, and TellOnce refuses to continue. Fix: redact before enqueue (idempotent,
  same stored text). Builder version 2; the rebuild replayed from the call cache with identical results.
- **Claude Code strips `CLAUDE_CODE_OAUTH_TOKEN` from hook environments** (checked in 2.1.273), so LiveAsset's hook
  could not call a model (first trial: all 4 matches failed, nothing injected). Fix: a root-owned model proxy on
  127.0.0.1:7788 started by `ReplayClaudeCode` with the token in its environment only; no token in any job file.
- **Claude Code sends background-task notifications as UserPromptSubmit**; the LiveAsset wrapper now skips
  `<task-notification>` and other synthetic prompts (Codex has no such events).
- **LiveAsset's runtime check is expensive:** each check call carried ~310k tokens (~$0.9); 6 checks = $5.52, 1.5× the
  actor's cost on that point. Its learning costs ~$0.11–0.15 per step and runs sequentially (~25–50 s per call).
- `pskills`: the refiner prompt is our wording (the paper is not openly licensed); the pilot user's history is cut to
  ~265 characters per message to fit one ≤400k-character call.
- Mem0 2.2.1 stamps memories with the run date (OSS `add` has no timestamp); without spaCy it uses unlemmatized keyword
  scoring and no entity boost (`mem0ai[nlp]` would download a spaCy model: decide before the full eval).

### Open for Gate 4b (ticked by the user 2026-12-07; items 2–3 carried to Phase 6 / full eval)
1. Read the three inspect files.
2. LiveAsset in the cost gate / full eval: its learning (~$0.11+/step, sequential) and runtime checks (~$5/trial on a
   long session) are the dominant costs; decide scope before Phase 6.
3. Mem0 before the full eval: install spaCy (`mem0ai[nlp]`) or keep the fallback; run its hook once in a container.

## Phase 5: judge (2026-12-07; Gate 4b ticked by the user the same day)

**User decision: the judge runs on the host** (`scripts/judge.py`), not in the task container: it scores finished
trial dirs, writes `verifier/{judge.json,reward.json}` and sets `result.json`'s `verifier_result.rewards` (so
`harbor view` and the ledger see it). Re-scoring never re-runs the agent; the same code scores the original recorded
turns; no token in any container. The in-container `tests/test.sh` stays a placeholder.

- Code: `src/tre/judge/{evidence,judge}.py`, `prompts/judge_v1.md`, `scripts/{judge,calibrate}.py`, `tests/test_judge.py`.
- Judge input: preference (labels: phase/object/dimension/side + evidence, manner, condition; for corrections the
  developer's actual correction and what it objected to; for unprompted the removed statement), the developer's
  message, the agent's previous message, the turn's action log (main chain; abbreviated tool calls; ≤40k chars), the
  final reply (text after the last tool call) and, for trials, the turn diff (≤15k chars). Never the condition name or
  the memory given to the agent.
- Rewards (flat numbers, -1 = n/a): `reward = adheres` (0/0.5/1), `pushback_likely` (corrections), `over_applied`,
  `exercised`, plus from the trial metadata (not the judge) `memory_loaded`, `memory_notes_opened`, `n_revisions`.
- Judge model = Sonnet 5.5 via `claude -p` (pinned id; **the CLI has no temperature setting**, so it runs at the
  default; calls are cached by prompt, so re-scoring identical evidence is free and identical). Prompt hash recorded.
  Cost ≈ $0.02–0.06 per judgment.

### Calibration (`reports/gate5/calibration_summary.json`; 15 items for hand labels in `inspect/calibration.md`)
| set | n | adheres mean | pushback_likely |
|---|---|---|---|
| original recorded turns, corrections (should fail) | 5 | **0.10** | **5/5** |
| original recorded turns, unprompted (agent saw the preference) | 6 | **0.83** | – |
| judge re-run agreement (19 judgments, varied call) | 19 | exact **84%**, within 0.5 **100%** | corrections 100% |

Existing trials judged (8): `90e0a1d7…::t2` (correction "applying multiple fixes at once"): `none` 0, `ours` 0
(twice), `tellonce_select` 0, `pskills_skill` 0.5 (exercised 0); melagiri `none` / `cc_native` 0.5; LiveAsset
`a91f7962…::t4` 1 (3 revisions). Phase 5 judge spend ≈ $1.2.

### Open for Gate 5
1. Hand-label the 15 items in `inspect/calibration.md` (judge vs you).
2. Temperature cannot be pinned through `claude -p`; OK to keep (agreement above), or call the API directly?

## Codex / OpenCode replay (2026-12-07; user: "build Codex/OpenCode replay first, then package for Zheyuan")

Shard 0 has 6 non-Claude-Code points, shard 1 has 37 (17 Codex, 20 OpenCode). All 43 now replay **with the same
Claude Code agent** (Gate 0: actor = Sonnet 5.5 in Claude Code for every turn) from a converted session.

- **`src/tre/replay/native.py`**: Codex rollout JSONL (ranges index lines) and OpenCode session JSON (ranges index
  `messages`) -> Claude Code session entries, with a native-index -> entry-index map so the point's ranges carry over.
  Tools map to their Claude Code counterparts (exec_command/bash -> Bash; apply_patch -> Bash `apply_patch <<'PATCH'`;
  read/grep/glob/edit/write/task/todowrite/webfetch/websearch; Codex GitHub app tools `mcp__codex_apps__github` +
  `_fetch_issue` -> `mcp__github__fetch_issue` so the MCP stubs answer them; spawn_agent -> Task). Codex's
  exec_command output header (`Chunk ID / Wall time / Process exited with code N / … / Output:`) is removed and a
  non-zero exit becomes Claude Code's `Exit code N` line (OpenCode: `metadata.exit`), which the replay broker reads.
  Reasoning/token/permission items are dropped. Visible context starts at the last compaction before the turn (Codex
  `compacted` with its replacement history; OpenCode `compaction` + summary message), as a compact-summary entry.
  Entries keep the original cwd (path mapping, home link); the restored session rewrites cwd/sessionId as
  `make_history.py` does.
- `recordings.for_point`, `fidelity.static`, `tasks.make_task` use it for every agent; `head.decide` (HEAD advance)
  stays Claude Code only.
- **OpenCode history:** SWE-chat's conversations table has no OpenCode timestamps (0 history turns before). OpenCode
  turns and tool calls now come from SWE-chat's raw OpenCode transcripts (`transcripts1/`, per-message times; same
  converter): 3,068 timed turns, 5 users; **21/21 OpenCode points have history**. Non-OpenCode history rows are
  unchanged, so every cached build stays valid (`tre/replay/opencode_history.py`, both extract scripts).
- **Empty restored context** (4 points at turn 0 of their session): the agent starts a fresh session (condition still
  applied) instead of `--resume`.

### Checks
| check | result |
|---|---|
| conversion, all 43 non-CC eval points | turn starts at the developer's message (43/43), every tool_use has a result, 21 start at a compaction; no turn or later text in the restored context (tests in `tests/test_native.py`) |
| `claude --resume` of converted sessions (Codex, OpenCode; base image, one-line prompt, cents) | both resumed and correctly summarised the session's last work |
| static fidelity audit | Codex 12 ok / 10 ok_with_stubs, OpenCode 18 ok / 3 ok_with_stubs; none degraded |
| tasks | **43/43 built** (`tasks/_build_report.csv`) |
| dry replay, no model (git remote, 118-call credential CLI, web, OpenCode git) | recordings hidden; 15 / 117 / 5 / 4 stub hits, 1 deliberate miss each, git via proxy, outside calls blocked; the failed `git push` of a branch made earlier in the same turn is expected (the dry replay does not redo local git commands) |
| tests | **48 pass** |

## Phase 6–7: `replay` CLI, ledger, package for Zheyuan (2026-12-07; no agent turns run)
- `replay build | run | resume | judge | status | report | ledger update/view/merge | smoke` (`src/tre/cli.py`);
  jobs under `jobs/eval/<condition>__<task>__a<k>`; judge after every trial; ledger updated after every trial.
- `src/tre/ledger.py`: `ledger/ledger.sqlite`, long format, PK (trial_id, metric), statuses ok / na / error /
  unjudged, costs split actor / test-time aux / judge / learning (per build key), runner + shard; `view` (na blank,
  errors `ERR`), `merge` (duplicate (point, condition, attempt) check). Tested on the dev trials (idempotent) and
  synthetic rows (`tests/test_ledger.py`). Google Sheet sync not built (opt-in later).
- Package: `README.md` (setup, data, running, costs), `.env.example`, `CHECKLIST.md`, `scripts/fetch_vendor.sh`
  (pinned commits), machine paths only via `.env` (`TRE_POOL`, `TRE_SWECHAT`, `TRE_MEMORY_STORES`, token or
  `TRE_TOKEN_ENV_FILE`), `uv.lock`, base image `docker/Dockerfile` (CC 2.1.273).
- **Not done:** `replay smoke` not run (no agent turns yet, user); nothing committed or pushed; `cache/sanitized/`
  and the pool must reach Zheyuan privately.

### Decisions (user, 2026-12-07, after the package)
- **Run all conditions** on the shards: `none`, `cc_native` (its 7 covered points), `ours`, `pskills_skill`,
  `tellonce_select`, `liveasset`, `mem0`; start with 1 attempt, aim for 3.
- **Shared ledger: no Google Sheet** (user, 2026-12-07: "easier to merge results later"; the sheet sync added in
  2fe9a66 was removed). Each runner keeps `ledger/ledger.sqlite`; `replay ledger merge` combines them and
  `replay report --ledger ledger/merged.sqlite` reports on the merged file.

## Single-point check of every condition, and judge v2 (2026-12-07)

User: run one turn on every condition before the full shard run (the full run was stopped; 1 finished `none` trial
kept, 1 interrupted trial set aside in `jobs/eval_aborted/`). Point `90e0a1d7…::t2` (correction: "one edit at a
time"; memories cached for ours/pskills/tellonce); `cc_native` on melagiri's covered point `076625d9…::t2` (shard 1:
kept out of my ledger, in `jobs/eval_tests/`). Bugs found and fixed: ledger attempt numbering with existing rows
(crashed the run after `ours`; `4f9a3c8`); LiveAsset `memory_loaded` counted a later failed check as "not loaded"
(now = the UserPromptSubmit injection happened, `context_injected` in trial metadata).

**Judge v2 (user decision 2026-12-07).** v1 scored a turn that never reached the preference's situation as 0.5
("stopped before the point where it matters"), which mixed "didn't get there" with "half followed it" and favoured
conditions that do less (pskills on this point: no edit, a bundled plan, 0.5). `prompts/judge_v2.md`: a plan, proposal
or stated next step is behaviour (a bundled plan goes against "one at a time"); `adheres` is n/a (-1, blank in the
ledger) exactly when `exercised` = 0, and the report gives `n_points_not_exercised` per condition. All trials
re-judged (v1 judgments kept as `verifier/judge_v1.json`).

| condition (90e0a1d7…::t2) | v1 adheres | v2 adheres | memory loaded | notes |
|---|---|---|---|---|
| none | 0 | 0 | – | |
| ours | 0 | 0 | yes (3 notes opened) | |
| ours_pool | 0 | 0 | yes (0 opened) | |
| pskills_skill | 0.5 (not exercised) | **0** | yes (skill loaded) | bundled plan now counts |
| tellonce_select | 0 | 0 | yes (3 rules) | |
| mem0 | 0 | 0 | yes (5 of 653 memories) | learning $19.35 (230 exchanges) |
| liveasset | 0 | 0 | yes | 1 revision; 2nd check returned no verdict (LiveAsset's own "not verified" path); runtime $1.03, learning ≈ $27 for this point |
| cc_native (076625d9…::t2, test only) | 0.5 (not exercised) | 0.5 | yes | |

Every condition still draws the correction on this point (pushback_likely 1 everywhere). One point is not evidence;
the full run decides.

v2 calibration (`reports/gate5/calibration_summary_judge_v2.json`; v1 kept as `…_judge_v1.json`; 15 items to
hand-label in `inspect/calibration_judge_v2.md`): original turns unchanged (corrections 0.10, pushback 5/5;
unprompted 0.83; 0/11 judged not exercised); re-run agreement exact **95%** (v1 84%), on `exercised` 100%.

## Shard 0 run, attempt 1 (2026-12-07 → 2026-12-09)

`none`, `ours`, `pskills_skill`, `tellonce_select` on all 79 shard-0 points, one attempt each (`mem0`, `liveasset`
paused). Report: `reports/eval/report.md` (paired = same points, 95% CI; pushback over judged corrections, lower is
better).

| condition | points | adheres | vs none (paired) | pushback | pushback vs none (paired) |
|---|---|---|---|---|---|
| none | 71 | 0.401 | | 0.617 (n=47) | |
| ours | 72 | 0.500 | +0.099 [0.007, 0.19] | 0.591 (n=44) | −0.045 [−0.205, 0.091] |
| pskills_skill | 70 | 0.536 | +0.118 [0.044, 0.191] | 0.622 (n=45) | −0.022 [−0.156, 0.111] |
| tellonce_select | 73 | 0.479 | +0.071 [0.0, 0.143] | 0.767 (n=43) | +0.116 [0.0, 0.233] |

All three methods raise adherence a little (mostly 0 → 0.5); none clearly lowers pushback, and `tellonce_select`
raises it slightly. Fixes made during the run: turn-0 sessions with nothing to resume start fresh; agent-owned session
dir (fresh sessions under a memory condition lost their transcript); retries keep attempt 1 (`ledger.drop_job`);
usage-limit wait (`tre.limit`: trials, builds and the judge pause until the reset; 4 pauses, no failed trials);
a null pushback on a labelled correction is n/a. TellOnce learning cost ≈ $0.018 per call, far above the pilot
estimate per message.
