#!/usr/bin/env bash
# Run the four agents and the web app on this machine, on the active python3.
#   ./run_local.sh up     start everything in the background (logs and pids in .run/)
#   ./run_local.sh down   stop it
# Gemini through Vertex AI with your gcloud application default credentials.
# Traces go to Sentry when SENTRY_DSN is set, or ~/sentry.dsn exists.
set -euo pipefail
cd "$(dirname "$0")"
RUN=.run
mkdir -p "$RUN"

export GOOGLE_CLOUD_PROJECT=${GOOGLE_CLOUD_PROJECT:-$(gcloud config get-value project -q)}
export GOOGLE_CLOUD_LOCATION=${GOOGLE_CLOUD_LOCATION:-global}
export GOOGLE_GENAI_USE_VERTEXAI=True
if [ -z "${SENTRY_DSN:-}" ] && [ -f ~/sentry.dsn ]; then SENTRY_DSN=$(cat ~/sentry.dsn); fi
export SENTRY_DSN=${SENTRY_DSN:-}
export SENTRY_ENVIRONMENT=${SENTRY_ENVIRONMENT:-local}

start() {  # name, dir, command...
  local name=$1 dir=$2; shift 2
  (cd "$dir" && exec "$@") > "$RUN/$name.log" 2>&1 &
  echo $! > "$RUN/$name.pid"
}

wait_http() {  # url, seconds
  for _ in $(seq "$2"); do curl -sf -o /dev/null "$1" && return 0; sleep 1; done
  echo "timed out waiting for $1 (logs in $RUN/)" >&2; return 1
}

down() {
  local pids=()
  for f in "$RUN"/*.pid; do
    [ -e "$f" ] && { pids+=("$(cat "$f")"); rm -f "$f"; }
  done
  [ ${#pids[@]} -gt 0 ] && kill "${pids[@]}" 2>/dev/null || true
  for p in "${pids[@]}"; do while kill -0 "$p" 2>/dev/null; do sleep 0.2; done; done
}

up() {
  down
  start researcher agents/researcher python3 adk_app.py --port 8001 --a2a .
  start judge agents/judge python3 adk_app.py --port 8002 --a2a .
  start content_builder agents/content_builder python3 adk_app.py --port 8003 --a2a .
  for p in 8001 8002 8003; do wait_http "http://localhost:$p/a2a/agent/.well-known/agent-card.json" 90; done
  RESEARCHER_AGENT_CARD_URL=http://localhost:8001/a2a/agent/.well-known/agent-card.json \
  JUDGE_AGENT_CARD_URL=http://localhost:8002/a2a/agent/.well-known/agent-card.json \
  CONTENT_BUILDER_AGENT_CARD_URL=http://localhost:8003/a2a/agent/.well-known/agent-card.json \
    start orchestrator agents/orchestrator python3 adk_app.py --port 8004 .
  wait_http http://localhost:8004/list-apps 90
  AGENT_SERVER_URL=http://localhost:8004 start web app python3 main.py
  wait_http http://localhost:8000/ 60
  echo "UI: http://localhost:8000   Sentry: $([ -n "$SENTRY_DSN" ] && echo on || echo off)"
}

"${1:-up}" "${@:2}"
