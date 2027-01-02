# turn_replay_eval

Turn-level replay eval of **user-preference memory for coding agents**, on [Harbor](https://github.com/laude-institute/harbor)
(`harbor==0.27.0`, unforked). Each eval point is a real SWE-chat user message that states a preference, either as a
correction or unprompted. At that turn we restore the session, give Claude Code (Sonnet 5.5, CC 2.1.273) one memory
condition, re-run the turn in a sandbox that replays the original external calls, and judge whether the agent follows
the preference without being told.

- **Eval set v6:** 159 points, 34 users (Claude Code 116, Codex 22, OpenCode 21; Codex/OpenCode sessions are converted
  to Claude Code sessions and replayed with the same Claude Code agent). Two shards by user: shard 0 = 79 points
  (Krishnaveni), shard 1 = 80 points (Zheyuan).
- **Conditions:** `none` · `cc_native` (only the 7 points with a real CC memory store; blank elsewhere) · `ours` ·
  `pskills_skill` · `tellonce_select` · `mem0` (and `ours_pool`, a pilot-only ablation;
  `liveasset` was dropped from the main runs and is not in `--condition all`). See
  `DESIGN.md` §3 and `docs/BASELINE_IMPL_NOTES.md`.
- **Metrics** (host-side LLM judge, `DESIGN.md` §5): `adheres` (0 / 0.5 / 1, primary), `pushback_likely`
  (corrections), `over_applied`, `exercised`, plus `memory_loaded`, `memory_notes_opened`, `n_revisions` from the trial.

`PROGRESS.md` is the build log with every gate's checks and decisions.

## Setup

Requirements: macOS or Linux, Docker (Docker Desktop is fine), [uv](https://docs.astral.sh/uv/), git, ~40 GB disk.

```bash
git clone <this repo> turn_replay_eval && cd turn_replay_eval
uv sync --extra mem0                       # pinned by uv.lock (harbor 0.27.0, mem0ai 2.2.1, ...)
scripts/fetch_vendor.sh                    # TellOnce v1.8.0, TellOnce_exp, LiveAsset at pinned commits -> vendor/
docker build -t turn-replay-eval:cc2.1.273-tc4 docker/    # base image: Claude Code 2.1.273
docker build -t turn-replay-eval:cc2.1.273-tc5 docker/tc5   # adds Rust, PHP, C/C++ build tools; base of newly built tasks
cp .env.example .env                       # then fill in the paths and the token (never commit .env)
```

### Data (paths go in `.env`)

| variable | what | where to get it |
|---|---|---|
| `TRE_POOL` | reconstruction pool `pref_eval_v5` (eval points, transcripts, `tools/materialize.py`, `prefs/`; 4.7 GB) | `pref_eval_v5.tar` from Krishnaveni (private); check with `python3 tools/check_release.py` |
| `TRE_SWECHAT` | SWE-chat v2 snapshot (parquet tables + `transcripts1/` for OpenCode) | HF `SALT-NLP/SWE-chat`, revision `202b071f` |
| `TRE_MEMORY_STORES` | Claude Code memory stores (`observations.jsonl`) for `cc_native` | HF `EunsuKim/swe-chat-memory-stores` |
| `cache/sanitized/` | replay messages of unprompted points (preference sentence removed; model-made in Phase 0) | **copy from Krishnaveni** (private; same files on both sides) |
| `cache/extra_pool/` | 4 turns added to the pool: corrections replayed one message later as unprompted turns (their ids are in `ids_77.txt`) | **copy from Krishnaveni** (private), with their `cache/sanitized/` files and prebuilt tasks. Rebuilding: `scripts/add_next_step_points.py --tasks` (needs the full pool) |
| `CLAUDE_CODE_OAUTH_TOKEN` | agent / aux / judge auth (or `TRE_TOKEN_ENV_FILE` = a file holding it) | your own Claude account: `claude setup-token` |

Then build the history caches (one pass over the SWE-chat tables and OpenCode transcripts):

```bash
uv run python scripts/extract_history_turns.py
uv run python scripts/extract_history_tools.py
uv run tre-data counts                     # must print the v6 counts: 159 points, 34 users
uv run pytest -q                           # 48 tests
```

## Running

```bash
uv run replay smoke                                            # 2 points x none: checks the whole chain (~$3, <10 min)
uv run replay build --condition all --shard 1/2                # tasks + every condition's memory, no agent run
uv run replay run --condition all --shard 1/2 --attempts 1 --concurrency 2   # later --attempts 3 adds attempts 2-3
uv run replay resume --condition all --shard 1/2 --attempts 1  # after an interruption: only missing trials
uv run replay status --shard 1/2
uv run replay report --shard 1/2                               # reports/eval/report.{md,json}
uv run replay ledger view --csv ledger/wide.csv
```

Each (condition, point, attempt) is one Harbor job under `jobs/eval/<condition>__<task>__a<k>/`; `harbor view jobs/eval`
shows them (reward = `adheres`). After every trial the judge runs on the host and `ledger/ledger.sqlite` is updated
(long format, one row per trial x metric; `TRE_RUNNER` names the runner). To combine the two shards:

```bash
uv run replay ledger merge ledger/ledger.sqlite /path/to/other/ledger.sqlite --out ledger/merged.sqlite
```

The merge reports duplicate (point, condition, attempt) cells.

Each runner keeps its own `ledger/ledger.sqlite`; at the end, merge the two and report on the merged file:

```bash
uv run replay report --ledger ledger/merged.sqlite
```

StickyPref as an index plus topic notes is `--condition stickypref_memory_note`: see
[docs/STICKYPREF_MEMORY_NOTE.md](docs/STICKYPREF_MEMORY_NOTE.md).

The preference-only eval (shared frozen rubrics, pushback score, memory recall and precision) is `replay pref`: see
[docs/PREF_EVAL.md](docs/PREF_EVAL.md).

### Other actor models

`--model` switches the model inside Claude Code. The same model also writes the memory and makes the test-time picks
(TellOnce), so each model is evaluated on its own memory. The judge (Sonnet 5.5), sandbox and Claude Code version
(2.1.273) are unchanged.

| `--model` | model | key in `.env` | jobs / ledger |
|---|---|---|---|
| `sonnet-5.5` (default) | Sonnet 5.5 | `CLAUDE_CODE_OAUTH_TOKEN` | `jobs/eval/`, `ledger/ledger.sqlite` |
| `gpt-6.2-sol` | GPT-6.2 Sol (OpenAI API) | `OPENAI_API_KEY` | `jobs/eval_gpt-6.2-sol/`, `ledger/ledger.gpt-6.2-sol.sqlite` |
| `gemini-4-hydrogen` | Gemini 4 Hydrogen (Gemini API or Vertex AI) | `GEMINI_API_KEY`, or the Vertex settings in `.env.example` | `jobs/eval_gemini-4-hydrogen/`, `ledger/ledger.gemini-4-hydrogen.sqlite` |

```bash
M=gemini-4-hydrogen; IDS=reports/eval/ids_77.txt          # the current 77 turns
uv run replay ping --model $M                              # key, route and tool use, in one tiny call on the host
uv run replay run --model $M --condition none --points-file $IDS --concurrency 2 --no-judge
uv run replay status --model $M --points-file $IDS         # done = judged turns / 77
uv run replay report --model $M --points-file $IDS         # reports/eval/<model>/report.{md,json}
```

- `--no-judge` runs the agent only; the trials stay `unjudged` until `replay judge`. Use it while the judge is being
  validated.
- GPT and Gemini turns stop at a spending limit of $15 a turn and keep the work done so far (`agent/capped.json`).
- GPT and Gemini go through a proxy on your machine (`src/tre/proxy/`), started for each trial, that translates Claude
  Code's API calls. The provider key stays on the host; the container gets a one-run token. Each trial's
  `agent/proxy_usage.jsonl` lists every request's tokens and cost. Keys in `.env` win over keys in your shell.
- Works with Docker Desktop and with a plain Docker engine on Linux. On Linux the proxy listens on Docker's bridge address
  (usually `172.17.0.1`), which containers reach and other machines do not. `replay ping` checks this from a container; if
  it reports a firewall, allow containers to reach that address. Rootless or remote Docker: set `TRE_PROXY_BIND` and
  `TRE_PROXY_HOST`.
- `CLAUDE_CODE_OAUTH_TOKEN` and a logged-in `claude` CLI are still needed: the judge always runs on Sonnet 5.5.
- `run` builds missing memory first; `replay build --model $M --condition C --points-file $IDS --build-workers 4` does only
  that. Memory is cached per model under `cache/` (Sonnet's existing memory stays valid), and a run stops if a memory was
  written by another model. `meta.json` names the writer (`aux_model`). `cc_native` is the user's recorded memory, the
  same for every model. `liveasset` runs on Sonnet only.
- If two people run the same (model, condition), build its memory once and copy `cache/memory/` and `cache/trial/`:
  separate builds differ. If the provider fails mid-build, that user's memory is discarded; run the command again
  (finished calls are cached).
- Merge two runners' ledgers per model (`replay ledger merge --model M a.sqlite b.sqlite`); mixing models is refused.
- To add a model, add one entry to `src/tre/actors.py`. Keep the `[1m]` suffix, or Claude Code assumes a 200k window and
  compacts long restored sessions first.

## Cost (measured on the pilot)

Per trial (actor Sonnet 5.5): `none` ~$1.1, `pskills_skill` ~$1.3, `tellonce_select` ~$1.2, `ours` ~$3.6,
`liveasset` ~$3.7 + ~$5.5 runtime checks; judge ~$0.04. Learning (once per user and cutoff, cached): `ours` ~$2.5 per
1,000 earlier messages, `pskills_skill` ~$0.7 per point, `tellonce_select` ~$0.02 per message, `mem0` ~$0.05 per
message, `liveasset` ~$0.11 per learning step and **sequential** (~25–50 s per call). All aux/judge calls are cached in
`cache/aux_calls/` so re-runs are free.

## Layout

| path | what |
|---|---|
| `src/tre/data/` | points, history (strictly before the replay turn), eval-set rules, shards |
| `src/tre/replay/` | replay sandbox: recordings, broker/shims, MCP stubs, git proxy, Codex/OpenCode conversion (`native.py`) |
| `src/tre/tasks.py`, `harbor_agent.py` | Harbor task folders and the `ReplayClaudeCode` agent |
| `src/tre/builders/` | memory builders per condition (+ `transport.py` cached aux calls, `model_proxy.py`) |
| `src/tre/judge/` | host-side judge; `src/tre/ledger.py`; `src/tre/cli.py` (`replay`) |
| `prompts/` | every LLM prompt (hashes recorded in results) |
| `CHECKLIST.md` | pre-flight checks before a shard run |

Participant text lives only in gitignored folders (`cache/`, `tasks/`, `jobs/`, `inspect/`); do not paste it into
external services.
