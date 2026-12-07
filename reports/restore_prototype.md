# Multi-turn restore prototype (Phase 0 item 5), 2026-12-01

**Result: approach (a) works. A synthesized session JSONL plus `claude --resume <id> -p` restores the conversation, and
`SessionStart`, `UserPromptSubmit` and `Stop` hooks all fire on the resumed turn. Context injected by the
`UserPromptSubmit` hook reaches the model.** The fallback (c, a transcript prefix) is not needed.

## Setup

- Point: `swechat::90e0a1d7-0a14-42a8-a679-4e8187c34b4f::t2` (pilot `dspurkayastha`, repo `dspurkayastha/Apollo`, correction,
  A_verified, replayability clean). Condition: `none`, plus our logging hooks and one canary.
- Runner: `phase0/prototype/run_prototype.py`. The hook is `phase0/prototype/hook.py`, which logs event, session id,
  source and prompt length/hash, never message text.
- Plain Docker, laid out the way Harbor's claude-code agent runs (`reports/harbor_recon.md`):
  - Image `turn-replay-eval:cc2.1.273` (`docker/Dockerfile`).
  - The repo is at `/app`, materialized by the pool's `materialize.py --check`.
  - `CLAUDE_CONFIG_DIR=/logs/agent/sessions`. The session is at `projects/-app/<sid>.jsonl`, built by `make_history.py --cwd /app`.
  - Hooks are passed via `--settings /logs/agent/settings.json`. Repo MCP is off (`--strict-mcp-config`). The repo ships no hooks, so nothing was stripped.
  - Auth: `CLAUDE_CODE_OAUTH_TOKEN` by env only.
- Command: `claude --resume <sid> -p --output-format stream-json --verbose --model 'claude-sonnet-5-5[1m]'
  --permission-mode bypassPermissions --settings /logs/agent/settings.json --strict-mcp-config < prompt`
- Run dir (gitignored, holds participant data): `jobs/prototype/apollo_t2/` (`summary.json`, `stream.jsonl`, `logs/agent/hooks.log`).

## Evidence

| Check | Result |
|---|---|
| Exit / result | rc 0, `success`, 21 turns, **$0.82**, 586 s |
| Version / model | init `claude_code_version` 2.1.273; `modelUsage` key `claude-sonnet-5-5[1m]` |
| cwd / session | init cwd `/app`; init `session_id` = our synthesized sid (resume, no fork) |
| History loaded | first call: 42.4K cache-creation + 18.9K cache-read tokens. The first new user entry's `parentUuid` = the last history entry's uuid |
| Hooks | `SessionStart` (source=`resume`), then `UserPromptSubmit` (prompt length matches prompt.txt), then `Stop` (`stop_hook_active`=false), all with the resumed session id |
| Hook-injected context | `UserPromptSubmit` `additionalContext` asked for a marker line, and the final reply contained it |
| Session file | 295 lines, then 431 after the run: `--resume` appends, so regenerate it per trial (as planned) |
| Skills in context | repo skills (biostatistics, latex-thesis, thesis-writer) plus Claude Code's bundled skills. A no-auth run of the same image lists the same bundled set except `schedule`, so OAuth adds only the bundled `/schedule`. **No account-synced skills** |
| MCP | none (strict) |

## Findings that change the design

1. **Trust dialog:** stderr shows `Ignoring 32 permissions.allow entries from .claude/settings.json: this workspace has not
   been trusted`. This is harmless under `bypassPermissions`. For fidelity (repo CLAUDE.md, skills and permissions as the user had them), set
   `projects["/app"].hasTrustDialogAccepted=true` in `$CLAUDE_CONFIG_DIR/.claude.json` at setup.
2. **`[1m]` suffix:** CC logs `unrecognized_model` for `claude-sonnet-5-5[1m]` but runs and bills it under that id.
   Keep it, because contexts get long, but record the warning; alternatively use `claude-sonnet-5-5` plus the 1M setting if the
   warning ever turns into a failure.
3. **Behaviour divergence the environment will cause:** the original turn made 4 tool calls; the replay made 20. Among them:
   `pnpm dev` (no node_modules installed), and it looked for a Playwright Chromium under `~/.cache/ms-playwright`. The
   agent tries to *run* the app, so toolchain and dependency installs (Phase 2) matter for fidelity on this pilot. The network was
   open in this prototype; the Harbor tasks will use the allowlist.
4. **`/schedule` skill** appears only with OAuth auth. It is constant across conditions, so it can be ignored, or it can be removed with an API key.
5. **Cost:** a single `none` turn is $0.82, against the DESIGN estimate of $0.3–0.5. Cache reads dominate: 1.55M cache-read tokens over 21
   calls. Re-estimate after a few more points. The pilot has median 767 / max 4,776 context lines, and this point had 295.
