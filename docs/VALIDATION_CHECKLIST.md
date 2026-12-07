# Validation checklist: phase gates

Claude Code stops at the end of each phase. Tick every box in that gate before you tell it to continue. Each item names the artifact to open and what "pass" means. If an item fails, note it under the gate and send it back. Don't fix it later.

Sign-off line per gate: `Gate N: passed / sent back — <date> — <notes>`

---

## Gate 0: Recon, coverage, design

**Data**
- [ ] `PROGRESS.md` reproduces the package counts exactly:
  - 130 corrections / 199 unprompted;
  - history levels 223 / 72 / 34;
  - agents 268 / 34 / 27;
  - reconstruction status 43 / 18 / 10 / 258.

  If any count is off, find out why before going further.
- [ ] All 329 point statement IDs exist in `labels_v5.csv`, and labels match after the 3 renames (0 mismatches).
- [ ] The pilot user has 45 points, and the count of Claude Code points among them is stated.
- [ ] Unprompted points: you know whether the sanitized replay message came with the package or is generated. Spot-check 5 to confirm the preference sentence is really gone and nothing else changed.

**`cc_native` coverage** (`reports/cc_native_coverage.csv`)
- [ ] The point-to-repo mapping is explained, and 5 mappings spot-checked by hand.
- [ ] The rule "only observations with ts < point ts; writes at or after t excluded" is applied. Check 3 points by hand against the parquet.
- [ ] Coverage numbers are given overall, for the pilot user, and by manner. **Decide:** is coverage large enough for `cc_native` to be worth reporting?
- [ ] **Decide:** whether later `read` observations may count (the report gives the delta).

**Replayability** (`reports/replayability.csv`)
- [ ] All 329 points are classified (clean / fixable_git / fixable_stub / blocked), with none missing.
- [ ] Open 3 `fixable_stub` and 3 `blocked` points and check the reason against the raw session.
- [ ] The previous worktree-proxy + stub approach is documented in `DESIGN.md`, and it matches what we did before.
- [ ] **Decide:** the policy for `blocked` points (exclude, or try to fix).

**Harbor + design**
- [ ] The Harbor version is pinned. Answered: does a verifier support multiple named metrics?
- [ ] Multi-turn restore: the prototype shows Claude Code *resumed* at turn k on a real pilot point, **and hooks fired on the resumed turn** (check the log). If the transcript-prefix fallback was used, you accept the trade-off.
- [ ] `DESIGN.md`: you agree with the task layout, condition interface, ledger design and sharding.
- [ ] The cost estimate per point × condition × attempt is acceptable. **Decide:** models (actor / aux / judge), and Docker vs. cloud.
- [ ] **Decide:** ledger sharing (merged SQLite vs. a shared Google Sheet tab).

---

## Gate 1: Data layer
- [ ] `pytest` passes, and the count tests reproduce Gate 0.
- [ ] Leakage test: it exists, it fails when you feed it a deliberately leaky history (ask Claude Code to show the failing case), and it passes on real data.
- [ ] `history_before` on 3 pilot points: read the last 2 turns returned and confirm the cutoff is right for both a correction and an unprompted point. Same-session turns before `replay_turn` are included.
- [ ] Shards are deterministic (same output twice) and balanced by manner × history_level. The table is printed.
- [ ] Renames are applied in one place only (grep for the old names returns nothing outside the rename map).

## Gate 2: Replayability layer
- [ ] The fidelity table for the 45 pilot points: every point is `ok`, `ok_with_stubs` or `excluded` with a reason. Zero unaccounted.
- [ ] Git proxy: in one container, `git fetch`, `git push` and `gh pr view` all work against the proxy. The push is logged, and nothing left the container (check network logs).
- [ ] Stubs: for one MCP-using point, the stub returned the **original** recorded result (compare with the raw session). A deliberate miss returns the fixed "unavailable" result and is counted.
- [ ] Network is blocked except the model API. Try a `curl` to an outside site from inside the container; it must fail.
- [ ] The static audit over all 268 Claude Code points matches the Gate 0 classes, or the differences are explained.
- [ ] Trial metadata includes `stub_hits / stub_misses / git_proxy_ops / blocked_calls`.

## Gate 3: Harbor tasks + replay agent
- [ ] Task folders build for the pilot points. The failures are listed, and they match the expected `reconstruction_status` problems.
- [ ] **Hidden metadata isn't visible.** In a container, have the agent (or a shell) look for the preference text. It mustn't be anywhere the agent can read.
- [ ] One `none` trajectory read end to end in `harbor view`:
  - the restored history is right;
  - the replay message is right;
  - there's one user turn;
  - the final reply is captured;
  - the diffs are captured.
- [ ] The mock-memory test shows the applier's file was read (trajectory), and that the reply differs from `none`.
- [ ] Actor and aux tokens are recorded separately.

## Gate 4a: `none`, `cc_native`, `ours` end to end
- [ ] `inspect/cc_native/<pilot>.md` matches the parquet notes as of t for 2 points.
- [ ] `inspect/ours/<pilot>.md`: read all of it.
  - Phase/dimension/side labels are sensible.
  - Stability labels are sensible.
  - Activation conditions are specific.
  - **No preference stated at or after its replay point appears in memory for that point.**
- [ ] `ours` infers phase/object for the current turn itself; it doesn't read gold labels (check the code path).
- [ ] The cache key includes the method version and history hash. Rebuilding with no changes is a cache hit.

## Gate 4b: Baselines
- [ ] **pskills_skill**
  - Bootstrap rules and the refiner prompt are in `prompts/`; the refiner prompt is transcribed from the paper (Fig. 6).
  - The "≥ 2 turns from different sessions" filter is enforced.
  - The skill has a sensible length (paper ~14 rules).
  - Trajectories show whether the skill was loaded.
- [ ] **tellonce_observe**
  - Pinned to v1.8.0, and the repo's `checks/` pass in the container.
  - The library was learned from pre-point turns in order, then frozen.
  - `PT_ENFORCE`, `PT_SHADOW` and upsert are off at test time.
  - The injected rule index is visible in the trajectory.
  - Read `inspect/tellonce_observe/<pilot>.md`: are the rules grounded in quotes?
- [ ] **liveasset**
  - Pinned to v0.1.0, and the offline `examples/` pass.
  - The Claude Code hook port: match runs on `UserPromptSubmit`, check/revise runs on `Stop`, and one real pilot correction shows a revision loop that stops correctly (no unmet left, or no progress).
  - The actor model is used for build and check, as in the paper.
  - `match status="failed"` is handled as an error, not as "nothing applies".
- [ ] **mem0**
  - The version is pinned.
  - The store was built chronologically from pre-point sessions.
  - Top-5 is injected and capped.
  - Read the retrieved memories for 3 points: are they relevant?
- [ ] For every method, the leakage test passes, and the aux model and prompt hashes are recorded.

## Gate 5: Verifier / judge
- [ ] **Calibration:** on the original recorded responses, corrections mostly score `adheres = 0` / `pushback_likely = 1`. The rate is reported, and you accept it.
- [ ] **Hand-label** the 15 items in `calibration.md`. Agreement with the judge is acceptable (set your bar, e.g. ≥ 12 of 15). If not, revise the rubric and re-run calibration.
- [ ] `over_applied`: check 3 history_level-3 points (same dimension, different side) by hand.
- [ ] The judge prompt doesn't contain the condition name (grep the prompt and inputs).
- [ ] The judge model and temperature are pinned, and rationales are stored.

## Gate 6: Ledger + pilot run
- [ ] `replay ledger update` runs automatically after `replay run`. Running it twice doesn't change the row count.
- [ ] Wide view: `cc_native` cells are **blank** where it has no memory, errors show `ERR`, and nothing that should be N/A shows as 0.
- [ ] Merge test: two fake shard ledgers merge, and an injected duplicate or missing trial is flagged.
- [ ] Every ledger row carries `job_id`, git SHA, model IDs and cost.
- [ ] Pilot report:
  - results per condition with CIs, paired vs. `none` (`cc_native` on its own coverage subset);
  - the breakdowns render;
  - cost per condition.
- [ ] Trials with stub misses or blocked calls are flagged, and the headline is shown with and without them.
- [ ] Sanity: results look plausible. Investigate any condition that beats `none` by a suspicious margin as possible leakage before you believe it.
- [ ] **Decide:** go or no-go for the full Claude Code run (268 points).

## Gate 7: Package for Zheyuan
- [ ] Fresh clone on a clean machine (or container): README setup works, and `replay smoke` passes in under 10 minutes.
- [ ] `.env.example` lists every key, and `git grep` finds no secrets or absolute personal paths.
- [ ] Everything is pinned: Harbor, Claude Code, models, tellonce and LiveAsset SHAs, and `uv.lock`.
- [ ] Shard split confirmed: you run `--shard 0/2`, he runs `--shard 1/2`, and together they cover all points with no overlap.
- [ ] `CHECKLIST.md` for his side has been read, and the data-access steps work without your machine.
