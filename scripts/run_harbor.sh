#!/bin/bash
# Run Harbor trials with the replay agent. Auth comes from the environment or the repo's .env and is passed to
# containers by env only; never written to task folders, configs or logs.
#   scripts/run_harbor.sh TASK_PATH CONDITION [extra harbor args...]
# TRE_ACTOR_MODEL = Harbor model string (tre.actors; `replay run --model` sets it). Default: Sonnet 5.5.
#   anthropic/...           CLAUDE_CODE_OAUTH_TOKEN
#   openai/... gemini/...   through the proxy on this machine (src/tre/proxy), which reads the provider key itself
set -euo pipefail
TASK=$1; COND=$2; shift 2
REPO="$(cd "$(dirname "$0")/.." && pwd)"
MODEL="${TRE_ACTOR_MODEL:-anthropic/claude-sonnet-5-5[1m]}"
getv() { grep -E "^$1=" "$2" 2>/dev/null | head -1 | cut -d= -f2- | sed 's/[[:space:]]*#.*$//' | tr -d '"'"'" ; }
need() {  # env, else repo .env, else the file .env's TRE_TOKEN_ENV_FILE names
  local v="${!1:-}" envf
  [ -n "$v" ] || v=$(getv "$1" "$REPO/.env" || true)
  envf="${TRE_TOKEN_ENV_FILE:-$(getv TRE_TOKEN_ENV_FILE "$REPO/.env" || true)}"
  if [ -z "$v" ] && [ -n "$envf" ]; then v=$(getv "$1" "$envf" || true); fi
  [ -n "$v" ] || { echo "$1 not set (env or .env); needed for $MODEL" >&2; exit 2; }
  export "$1=$v"
}
unset ANTHROPIC_API_KEY
WRAP=()
case "$MODEL" in
  anthropic/*)
    need CLAUDE_CODE_OAUTH_TOKEN
    export CLAUDE_FORCE_OAUTH=1 ;;
  openai/*|gemini/*)
    unset CLAUDE_CODE_OAUTH_TOKEN CLAUDE_FORCE_OAUTH ANTHROPIC_AUTH_TOKEN ANTHROPIC_BASE_URL
    WRAP=(python -m tre.proxy.server "$MODEL" --) ;;
  *) echo "no auth route for model $MODEL" >&2; exit 2 ;;
esac
cd "$REPO"
exec uv run ${WRAP[@]+"${WRAP[@]}"} harbor run -p "$TASK" -a tre.harbor_agent:ReplayClaudeCode -m "$MODEL" \
  --ak version=2.1.273 --ak condition="$COND" -e docker -o "${TRE_JOBS_DIR:-jobs/harbor}" "$@"
