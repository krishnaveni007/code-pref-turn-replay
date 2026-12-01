# turn_replay_eval

Eval infrastructure for **turn-level replay** of user-preference statements from SWE-chat. The replay points are corrections and unprompted statements. At each point we re-run a coding agent under different memory conditions, using [Harbor](https://github.com/laude-institute/harbor).

Status: **planning.** The repo holds the build spec. Claude Code builds the code from it in gated phases.

## Contents

| File | What it is |
|---|---|
| `CLAUDE_CODE_PROMPT.md` | The phased build prompt (Phases 0–7) to paste into Claude Code from this repo's root |
| `docs/BASELINE_IMPL_NOTES.md` | How each condition is built and applied, with fairness rules (from the papers and repos) |
| `docs/VALIDATION_CHECKLIST.md` | What a human checks at each phase gate before the next phase starts |

## Conditions

`none` · `cc_native` (only where a memory store exists before the point) · `pskills_skill` · `tellonce_observe` · `liveasset` · `mem0` · `ours`

## Scope

Claude Code points first (268 of 329). The pilot is one user with 45 points. The work is split into two shards between two runners, with one shared ledger.
