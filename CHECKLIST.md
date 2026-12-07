# Pre-flight checklist (run before a shard run)

Tick every line; stop and report anything that fails.

## Environment
- [ ] `uv sync --extra mem0 --extra sheets` finished; `uv run python -c "import harbor, mem0, gspread"` works.
- [ ] `scripts/fetch_vendor.sh` prints the three pinned commits (tellonce f932631…, TellOnce_exp abc78f7…, LiveAsset 8bb3ef1…).
- [ ] `docker images` lists `turn-replay-eval:cc2.1.273`; Docker has ≥ 8 GB RAM and ≥ 40 GB free disk.
- [ ] `.env` has `TRE_POOL`, `TRE_SWECHAT`, `TRE_MEMORY_STORES`, `TRE_RUNNER` and a token (or `TRE_TOKEN_ENV_FILE`).
- [ ] `claude --version` on the host works and `claude -p "say ok"` answers (the aux model and judge use it).
- [ ] `cache/sanitized/` is the copy from Krishnaveni (same files both sides).

## Data
- [ ] `uv run python scripts/extract_history_turns.py` and `scripts/extract_history_tools.py` ran.
- [ ] `uv run tre-data counts` prints the eval set v6: **159 points, 34 users** (CC 116, Codex 22, OpenCode 21).
- [ ] `uv run tre-data shards` shows your shard: shard 1 = **80 points, 16 users** (shard 0 = 79, 18).
- [ ] `uv run pytest -q` passes (49 tests).

## Shared ledger
- [ ] Service-account JSON key at `TRE_SHEET_CREDENTIALS`; its e-mail has Editor access on the sheet.
- [ ] After the smoke run: `uv run replay ledger sync` appends 2 trials x 7 metrics to the tab "turn-replay"; then set `TRE_SHEET_SYNC=1`.

## Smoke
- [ ] `uv run replay smoke` finishes in < 10 min; `uv run replay status` shows 2 `ok` trials for `none`.
- [ ] `harbor view jobs/eval` opens; each trial has `verifier/judge.json` and a reward.
- [ ] No job file contains your token: `grep -rl "sk-ant-oat" jobs/ ledger/` prints nothing.

## Run
- [ ] All conditions, 1 attempt first: `none cc_native ours pskills_skill tellonce_select mem0 liveasset` (README "Running").
- [ ] Start with `replay build` for the learned conditions (TellOnce and LiveAsset learning is sequential per user).
- [ ] After the run: `replay status`, `replay report`; the sheet has your rows (`replay ledger pull` shows both runners).
