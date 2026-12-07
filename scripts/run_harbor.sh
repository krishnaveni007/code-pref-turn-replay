#!/bin/bash
# Run Harbor trials with the replay agent. Auth: CLAUDE_CODE_OAUTH_TOKEN from the environment or the repo's .env
# (passed to containers by env only; never written to task folders, configs or logs).
#   scripts/run_harbor.sh TASK_PATH CONDITION [extra harbor args...]
set -euo pipefail
TASK=$1; COND=$2; shift 2
REPO="$(cd "$(dirname "$0")/.." && pwd)"
getv() { grep -E "^$1=" "$2" 2>/dev/null | head -1 | cut -d= -f2- | sed 's/[[:space:]]*#.*$//' | tr -d '"'"'" ; }
if [ -z "${CLAUDE_CODE_OAUTH_TOKEN:-}" ]; then  # env, else repo .env, else the file .env's TRE_TOKEN_ENV_FILE names
  export CLAUDE_CODE_OAUTH_TOKEN=$(getv CLAUDE_CODE_OAUTH_TOKEN "$REPO/.env")
  ENVF="${TRE_TOKEN_ENV_FILE:-$(getv TRE_TOKEN_ENV_FILE "$REPO/.env")}"
  if [ -z "$CLAUDE_CODE_OAUTH_TOKEN" ] && [ -n "$ENVF" ]; then
    export CLAUDE_CODE_OAUTH_TOKEN=$(getv CLAUDE_CODE_OAUTH_TOKEN "$ENVF")
  fi
fi
[ -n "$CLAUDE_CODE_OAUTH_TOKEN" ] || { echo "CLAUDE_CODE_OAUTH_TOKEN not set (env or .env)" >&2; exit 2; }
export CLAUDE_FORCE_OAUTH=1
unset ANTHROPIC_API_KEY
cd "$(dirname "$0")/.."
exec uv run harbor run -p "$TASK" -a tre.harbor_agent:ReplayClaudeCode -m 'anthropic/claude-sonnet-5-5[1m]' \
  --ak version=2.1.273 --ak condition="$COND" -e docker -o "${TRE_JOBS_DIR:-jobs/harbor}" "$@"
