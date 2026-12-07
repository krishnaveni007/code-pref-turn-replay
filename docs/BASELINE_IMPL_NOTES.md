# Baseline implementation notes: turn-level replay eval

These notes come from reading each paper's full text and, where there is one, the public repo (checked out 2026-12-01). For each baseline they cover what the paper does, what the code actually exposes, how to port it into our replay, and what a fair version looks like. Anything marked **[verify]** was not confirmed from source and has to be checked in Phase 0.

## Fairness rules that apply to every baseline

1. **Same agent.** Use the same Claude Code version, actor model, prior conversation restored to `replay_turn`, repo state, tool stubs and turn budget. Only the memory layer differs.
2. **Same evidence.** A builder only sees user/agent/tool turns strictly before the replay point. That means earlier sessions plus same-session turns before `replay_turn`. Never the preference statement itself or anything after it.
3. **Same auxiliary model.** Every method's internal LLM calls (extraction, refinement, compile, match, check) use one pinned "aux model". The exception is a paper that ties the aux model to the actor (LiveAsset uses the actor model). In that case record it and use the actor model.
4. **The method's own logic, verbatim where code exists.** For TellOnce and LiveAsset, import their libraries at pinned versions rather than re-implementing them. Personalized Skills has no released code, so we re-implement it from the paper and label it a re-implementation.
5. **Runtime machinery is part of the method.** LiveAsset checks the reply before delivery and asks for revisions. (TellOnce can too, but we run it in observe mode, which doesn't.) We judge the **final delivered response**, since that's what the user would see. Their extra LLM calls are allowed but are **costed separately** (actor tokens, aux tokens, wall time) and reported next to quality.
6. **Port sanity check.** Before the pilot, each ported method must pass its own repo's offline examples or tests running inside our container. We also dump its learned memory for the pilot user to `inspect/<method>/<user>.md` for a human read.
7. **Say which delivery mode each baseline uses.** Where our condition differs from the paper's setup (`pskills_skill`, `tellonce_observe`), the write-up says so in a line. A gap in our results must not be presented as the paper's method failing.

---

## 1. `cc_native`: Claude Code auto memory (Eunsu's store)

**Source:** HF dataset `EunsuKim/swe-chat-memory-stores`, subset `observations`, 578 rows.
- Fields: `repo, session (S01…), ts, note (file name), path, via (read|write), sha, chars, changed, state_file, text`.
- The files are Claude Code auto-memory notes under `~/.claude/projects/<slug>/memory/`. That's a `MEMORY.md` index plus topical notes such as `feedback_*` and `project_*`. No CLAUDE.md is included.
- **Keyed by repo, not user.** 53 of 205 repos have a store.
- **Sparse in time.** Each row is the full file as of a session read or write. Notes no session touched are missing. 15 notes are `index_only`, meaning they're named in MEMORY.md but have no content.

**Reconstructing memory at a point:**
- For a point in repo R at time t, take the latest observation of each note with `ts < t`. Keep `index_only` notes as index lines with no body.
- Drop `via=write` rows at or after t. That excludes memory written in response to the preference statement itself.
- **Edge case:** a `read` at t' > t shows content that may have existed before t, but we can't prove it. Default: exclude. Report how many points would gain memory if we allowed it.

**Coverage (Phase 0 task):** count the points where (a) the repo has a store and (b) at least one note has an observation before t. Break the count down by agent, user and manner. Points with no memory get a **blank cell** in the ledger, which is different from a 0 score.

**Install:** write the notes to `~/.claude/projects/<slug>/memory/` inside the container. `<slug>` must be the slug Claude Code derives from the container's working-directory path, not the original user's path. **[verify]** the slugging rule and that the pinned Claude Code version auto-loads MEMORY.md. Check the trajectory to confirm the index was loaded.

**Fairness note:** this is the user's real memory, so it's the most realistic baseline. It's also confounded by whatever the user's Claude Code chose to save. Report it only on its coverage subset, compared with `none` on the same subset.

---

## 2. `pskills`: Personalized skills (arXiv 2608.10319)

**Correction to our working notes:** the paper does **not** let the model decide when to load the skill. The skill is **injected into the agent's prompt before the first request and held fixed for the whole replay**. It is not retrieved or chosen by the agent. So the paper-faithful condition is an inject variant. The question of whether the agent would load the skill on its own is ours, and it needs its own variant.

**Method (no code released, so re-implement):**
1. **Rule-based bootstrap.** A deterministic generator pattern-matches over all developer turns in the "evolution" sessions. It covers five dimensions: communication style, work preferences, follow-up/correction behavior, validation preferences (only when explicitly stated), and commit preferences (only when explicitly stated). It also picks a few representative developer turns as examples. The paper doesn't publish the patterns. We write our own simple keyword/regex rules per dimension, keep them in `prompts/pskills_bootstrap_rules.py`, and label this as a re-implementation.
2. **LLM refinement.** The refiner gets the bootstrap skill plus the evolution sessions as primary evidence. It keeps, revises or drops each candidate rule, and may add missed recurring preferences. A rule survives only if it's supported by **at least two developer turns from different sessions**. The refiner may not add task requirements, environment-specific commands, or anything that would justify doing less. Use the paper's refiner prompt (Fig. 6) as close to verbatim as possible, and transcribe it into `prompts/`.
3. **SKILL.md format.** YAML front matter (`name`, `description`) and sections: scope, communication, work style, follow-up handling, validation, representative examples. The paper's skills average about 14 rules (about 236 words). Report our lengths next to that.

**Paper setup, for reference:**
- Codex CLI; SWE-chat filtered to 206 sessions from 13 developers; per-developer 80/20 evolution/test split over 5 seeds.
- Executors GPT-5.6 Sol (low/high/max) and GPT-6 Astra; judge Claude Opus 5.5 Max on a 0–100 SWE-chat rubric.
- The gains are small and mostly not significant. A **generic** skill pooled across developers beat no-skill for 11 of 13 developers, vs. 6 of 13 for the personalized skill. Personalized gains show up only with 6 or more relevant evolution sessions (+10.17); with zero relevant sessions the skill hurts (−6.33).
- Their replay is close to ours: worktree at the parent of the agent's final commit, sessions needing private dependencies filtered out, and a prompt forbidding pushes and changes to remote services. It's a useful reference for our replayability work.

**Our variant (decided 2026-12-01):**
- `pskills_skill`: the skill built as above, installed in `.claude/skills/<name>/SKILL.md`. The agent may or may not load it; log whether it did.
- The paper-faithful injection variant (`pskills_inject`) and the pooled `generic_skill` are **dropped**.
- **Caveat for the write-up:** this condition differs from the paper's delivery mechanism, because the paper injects the skill. Describe it as "the paper's skill construction, delivered as a Claude Code skill", not as a reproduction of the paper.

**Fairness notes:**
- The evolution sessions are the user's sessions before the point. No train/test split is needed, because the point's timestamp is the split.
- Build the skill once per (user, cutoff). Cache it.

---

## 3. `tellonce`: TellOnce (arXiv 2606.13174; method = TRACE)

**Code:**
- `github.com/YujunZhou/tellonce` is the method, packaged as an installable Claude Code / Codex / Copilot plugin and skill ("the deployable skill"). The paper ran **v1.8.0**; the latest is v1.8.3, whose changes affect only installed defaults.
- `github.com/YujunZhou/TellOnce_exp` is the experiment harness. It loads the method from a tellonce checkout. It has Claude Code-native integration modules we can reuse: `claude_native.py`, `hook_bridge.py`, `native_hooks.py`, `claude_task_session.py`, and the `training_memory.py` lifecycle.
- The README also links `YujunZhou/TRACE_exp`. **[verify]** whether that's the same repo.

**Method:**
- **Learning, per user turn, in the background.** Steps:
  1. A signal detector screens each user message on its own and leans toward flagging when unsure.
  2. An interpreter uses recent same-session context to work out what was rejected, what is acceptable and the reusable behavior, citing exact quotes.
  3. A resolver reconciles with the library: keep / revise / replace / split / add / defer / reject. In the code these are `NOOP|UPDATE|SUPERSEDE|SPLIT|NEW|NEEDS_USER|REJECT|ARCHIVE|RESTORE`.
  4. A compiler proposes a check plus 3–9 validation cases, which an independent reviewer must agree with, over up to 3 rounds.

  Task-only and temporary instructions are not stored. Every mutation must cite exact spans from the user turn; context alone cannot authorize a rule.
- **Rule content:** requirement, scope (cross-task / project-specific), conditions, exceptions, supporting feedback. Each rule compiles to one of: programmatic check, LLM semantic check, guidance-only, or inactive. Storage is SQLite at `<project>/.tellonce/memory/`. `MEMORY.md` and the rule markdown files are projections of it.
- **Inference:**
  - On `UserPromptSubmit`, rules are injected. In the plugin's default `progressive` backend that's a one-line index with `when:` hints, capped at 20 rules, tier-1 pinned. The paper's selector picks applicable rules, up to 24k characters.
  - On `Stop`, checks run at three stages: pre-action, artifact, delivery. Results are pass / fail / not_applicable / unknown. Up to **3 revision requests** are allowed per user input.
- **Plugin modes:** `observe` (retrieval only; the default), `enforce` (`PT_ENFORCE=1`), `full` (`PT_ENFORCE=1 PT_SHADOW=1`, adding the LLM judge on each reply). The paper's results correspond to compiled enforcement, so `full` is the closest mode **[verify against TellOnce_exp configs]**.
- **Paper's SWE-Together setup:** 109 tasks, 60 learning / 49 test, sequential learning, frozen library at test time, clean repo per test task. It used a **general simulated user, not personalized ground-truth preferences**. Our earlier note ("start with 3 users, synthesize preference GT") doesn't match the paper; three simulated user profiles were used only on ClawArena/MemoryArena. Aux model: GPT-6 Luna at low effort.

**Port to our replay:**
1. **Learning (offline, before the trial).** Replay the user's pre-point turns through the library's learning entry point in chronological order. Use `memory_upsert.py ingest --request-file` per turn (request JSON: `source_text`, `turn_key`, `context` = recent same-session window), then `drain`. Or use `training_memory.py` with `phase='training'`, which is what the experiments used. Then **freeze** (publish + freeze audit). Settle `NEEDS_USER` items the way their freeze does, by dismissing them. Cache the frozen library per (user, cutoff).
2. **Test.** Install the plugin hooks in the container's `~/.claude/settings.json` (manual install path) and copy in the frozen store. Set `PT_MEMORY_UPSERT_ENABLED=0` so the replay turn itself is never learned. Point its CLI model calls at the pinned aux model **[verify how `model_requests.py` / `pt_platform.py` choose the model and whether they shell out to `claude -p`; the container must allow that]**.

**Our variant (decided 2026-12-01):**
- `tellonce_observe`: the plugin's default mode. The frozen library is injected through the `UserPromptSubmit` hook; there is no hard block, no shadow judge and no revision loop. Leave `PT_ENFORCE` and `PT_SHADOW` unset.
- `tellonce_full` (compiled enforcement plus revisions) is **dropped**.
- **Caveat for the write-up:** compiled enforcement is the paper's main contribution, and the paper's headline numbers come from it. Describe this condition as "TellOnce's learned rule library with default retrieval (observe mode)", not as full TellOnce.

**Fairness notes:**
- Their learner is designed for live, per-turn use with same-session context. Feeding the whole history in order with the context windows it expects is the faithful way to run it.
- Our 130 corrections suit it well. The 199 unprompted statements also qualify, since it learns from any user signal and not only corrections.
- Expect a high cost per turn in full mode. In the LiveAsset paper, TellOnce had the highest test-time token use of the baselines.

---

## 4. `liveasset`: LiveAsset (arXiv 2611.11560)

**Code:** `github.com/landian60/LiveAsset` v0.1.0.
- The core is `src/liveasset/situated_intents.py` plus `prompts.py`, which holds all prompts verbatim. It depends only on the standard library.
- The model adapter needs an `async chat(messages)` method that returns `.content` as a JSON string.
- The only host integration is **Codex**: `integrations/codex-liveasset`, with hooks on `UserPromptSubmit` (match), `PostToolUse` (re-match on new evidence) and `Stop` (check / revise), plus an MCP server.
- **There is no Claude Code integration, so we have to port it.**

**Asset schema (`liveasset-situated-v2`):**
- `asset_id, owner_id, revision, situations[]`.
- Each situation: `{id, situation (request-level description, read by the matcher), queries[], intents[], practices[]}`.
- Each intent: `{id, intent_explanation (when/why it applies), requirements[] (individually checkable), facts[] {fact, quote, episode}}`.

**Method:**
- **Learn** (`extract`): one model call per correction. It looks at (result before, correction, result after), where results include visible replies, tool events and changed files (`transcript()` builds this from a trace). It infers what changed and why, adds or revises intents, and keeps earlier requirements unless they're contradicted. Afterwards it writes situation descriptions and merges similar situations.
- **Select** (`match`): at task entry, pick situations by description and take the union of their intents. `status="failed"` must be handled; it does not mean "nothing applies".
- **Verify** (`IntentProgress.check`): before delivery, judge every requirement and fact as met / unmet / not_applicable. If anything is unmet, send the same agent the unmet items with reasons, plus the met items to keep, and ask for a full revised reply. Stop when nothing is unmet or when a revision doesn't increase the met count. The hard cap is `2 × #intents` continuations.
- **Paper setup:**
  - Asset building and checking use the **actor model** at max effort.
  - Benchmarks: π-Bench, PERMA, Vita (same-task replay); PAST-Bench, SkillEvolBench (cross-task). **Not evaluated on coding agents.** SWE-chat appears only in the feedback analysis.
  - Their own baselines: base agent, raw history, Skill (Codex skill-creator), Mem0 (top-5 per message), TellOnce.

**Port to our replay:**
1. **Learning (offline).** Convert the user's pre-point sessions to LiveAsset's trace format (user/assistant turns, `tool_event` rows, changed-file artifacts) and run `extract` incrementally session by session, in order. Our history already has {user message, agent response, agent action}, which matches its learning input closely. Cache per (user, cutoff).
2. **Model adapter.** `AnthropicChat.chat(messages)` on the pinned model. Per the paper, use the **actor model** for build and check, and record that.
3. **Claude Code hooks (new code, ~150 LOC).**
   - `UserPromptSubmit`: run `match` on the replay message plus repo context, and inject `actor_context` via `additionalContext`.
   - `Stop`: run `IntentProgress.check` on the final reply plus changed files. If `revise` is set and the cap isn't hit, return `{"decision":"block","reason": continuation_message}`.
   - `PostToolUse` re-match is optional. It's off by default for a one-turn replay; note that.
   - Mirror `integrations/codex-liveasset/scripts/liveasset.py`'s `Service` logic as closely as possible.
4. **Port sanity check.** The repo's offline examples (`examples/quickstart.py`, `learn_from_correction.py`, `run_benchmark_cases.py`) must pass with scripted replies. Then run one real correction from the pilot user end to end.

**Fairness notes:**
- LiveAsset learns from **corrections** (before/after). It should be strong on our 130 corrections. Whatever it extracts from unprompted statements is still fair, because it gets the same history. Report it split by manner.
- Its check-and-revise loop is part of the method, so we judge the final reply and cost the loop.

---

## 5. `mem0`: Mem0 (and a raw-RAG variant)

**Code:** `mem0ai` (OSS, pip). Pin the version in Phase 0 **[verify current API: `Memory.from_config`, `add(messages, user_id=...)`, `search(query, user_id=..., limit=k)`]**.

**Method:** on `add`, an LLM extracts candidate facts from the messages and reconciles them with stored memories (ADD / UPDATE / DELETE / NOOP), stored in a vector DB. On `search`, it returns the top-k memories for a query.

**How the other papers configured it, so we match prior practice:**
- TellOnce: up to **10** memories at test time, capped at 24k characters; diagnostic with local Chroma + `text-embedding-3-small`, top-5.
- LiveAsset: incremental extraction, **5** retrieved per test-time user message.

**Port:**
1. **Learning (offline).** Feed the user's pre-point sessions chronologically, per session, with `user_id=<user>`. Use the pinned aux model as Mem0's LLM, a pinned embedder, and a local Chroma or Qdrant store. Persist the store per (user, cutoff).
2. **Test.** A `UserPromptSubmit` hook queries the store with the replay message (plus the last assistant turn for context) and injects the top-k as `additionalContext`. Default k=5, chars capped; report k=10 as a sensitivity check.

**Variant `rag_raw` (optional, matches "Mem0 → RAG" in our notes):** embed the user's raw prior messages, with no LLM extraction, and retrieve the top-k with the same injection. This separates retrieval from Mem0's extraction step.

---

## 6. `ours`: contextual, stability-labeled memory

**Desiderata:**
- Proactive saving with context.
- What to save, and how, comes from real-user analysis: label each prior turn with [phase, dimension, side, object], using the codebook with the 2026-11-25 renames.

**Build:**
1. Label prior turns.
2. Extract a list of preferences, each with: context, activation condition, phase, object, side, and stability (stable / unstable / neutral).
3. Write them to memory.md.

**Load:**
- Stable preferences are always loaded.
- Unstable and neutral ones load only when their activation condition and phase/object match the current turn.
- Decide and log *where* the memory lives (memory.md vs CLAUDE.md) and *who* decides loading (a deterministic selector hook vs. the model reading an index). If it isn't obvious, run both as variants.

**Fairness notes:**
- It must not use the point's own labels at test time. Phase/object for the current turn has to be *inferred* from the replay context by the method itself; gold labels would leak.
- It uses the same aux model as the baselines, and its costs are reported the same way.

---

## Condition summary

| id | Built from pre-point history | Applied via | Runtime check/revise | Code |
|---|---|---|---|---|
| `none` | — | — | — | — |
| `cc_native` | real store, ts < t (blank if none) | `~/.claude/projects/<slug>/memory/` | — | dataset |
| `pskills_skill` | bootstrap + refine (re-impl) | `.claude/skills/` (agent decides) | — | re-impl |
| `tellonce_observe` | tellonce v1.8.0 learning + freeze | UPS injection only | — | repo |
| `liveasset` | `extract` per correction | CC hooks port (UPS + Stop) | ≤2×#intents | repo core + our CC hooks |
| `mem0` | mem0 add, chronological | UPS hook, top-5 | — | pip |
| `rag_raw` (opt.) | embeddings of raw user turns | UPS hook, top-5 | — | ours |
| `ours` | labeled + stability | memory.md + selector | — | ours |
