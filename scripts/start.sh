#!/usr/bin/env bash
# Start EvidenceRAG on this machine: db and llm in Docker, api and web on the host.
# Usage: scripts/start.sh   (Ctrl-C stops api and web; db and llm keep running.)
#
# Settings, highest precedence first: the environment, backend/.env, the host defaults below,
# deploy/llm/local.env. Env files are parsed, never executed, and secrets are never printed.
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
LOCAL_LLM_URL="http://127.0.0.1:11434/v1"
PIDS=()

say() { printf '==> %s\n' "$*"; }
die() {
  printf 'error: %s\n' "$*" >&2
  exit 1
}

# Export KEY=VALUE lines of a file, keeping any value that is already set.
load_env() {
  local file=$1 line key value
  [[ -f $file ]] || return 0
  while IFS= read -r line || [[ -n $line ]]; do
    line=${line%$'\r'}
    [[ $line =~ ^[[:space:]]*(export[[:space:]]+)?([A-Za-z_][A-Za-z0-9_]*)[[:space:]]*=[[:space:]]*(.*)$ ]] || continue
    key=${BASH_REMATCH[2]}
    value=${BASH_REMATCH[3]}
    if [[ $value =~ ^\"([^\"]*)\" || $value =~ ^\'([^\']*)\' ]]; then
      value=${BASH_REMATCH[1]}
    else
      [[ $value == \#* ]] && value=""
      value=${value%%[[:space:]]#*}
      value=${value%"${value##*[![:space:]]}"}
    fi
    [[ -v $key ]] || export "$key=$value"
  done <"$file"
}

# True when the LLM is the Ollama container of this repo. "llm" is its name inside compose.
is_local_llm_url() {
  [[ $1 =~ ^http://(127\.0\.0\.1|localhost|llm):11434/v1/?$ ]]
}

configure() {
  load_env "$ROOT/backend/.env"
  export EVIDENCERAG_DATABASE_URL="${EVIDENCERAG_DATABASE_URL-postgresql://evidencerag:evidencerag@localhost:5434/evidencerag}"
  export EVIDENCERAG_EMBEDDER="${EVIDENCERAG_EMBEDDER-e5}"
  if [[ -v EVIDENCERAG_LLM_BASE_URL ]] && ! is_local_llm_url "$EVIDENCERAG_LLM_BASE_URL"; then
    # Another endpoint: none of the Ollama settings apply to it.
    export EVIDENCERAG_LLM_PROVIDER="${EVIDENCERAG_LLM_PROVIDER-openai}"
    export EVIDENCERAG_LLM_REASONING_EFFORT="${EVIDENCERAG_LLM_REASONING_EFFORT-}"
  else
    # "llm" does not resolve on the host.
    if [[ ! -v EVIDENCERAG_LLM_BASE_URL || $EVIDENCERAG_LLM_BASE_URL == http://llm:* ]]; then
      export EVIDENCERAG_LLM_BASE_URL="$LOCAL_LLM_URL"
    fi
    load_env "$ROOT/deploy/llm/local.env"
  fi
}

uses_local_llm() {
  [[ ${EVIDENCERAG_LLM_PROVIDER-fake} == openai ]] && is_local_llm_url "${EVIDENCERAG_LLM_BASE_URL-}"
}

# Drop credentials and query strings before printing a URL.
redact_url() { printf '%s' "$1" | sed -E 's#(://)[^/]*@#\1#; s#\?.*##'; }

port_busy() {
  if command -v ss >/dev/null 2>&1; then
    [[ -n $(ss -Hltn "sport = :$1") ]]
  else
    (exec 3<>"/dev/tcp/127.0.0.1/$1") 2>/dev/null
  fi
}

require_free_port() {
  if port_busy "$1"; then
    die "port $1 is already in use. Stop what is using it (see: ss -ltnp 'sport = :$1'; a compose stack stops with: docker compose --profile app stop api web) and run this again."
  fi
}

node_ok() {
  "$1" -e 'const [a, b] = process.versions.node.split(".").map(Number); process.exit(a > 20 || (a === 20 && b >= 9) ? 0 : 1)' 2>/dev/null
}

# Print the path of a Node >=20.9: PATH first, then nvm (the .nvmrc major before others).
find_node() {
  local node major dir="${NVM_DIR:-$HOME/.nvm}/versions/node"
  node=$(command -v node || true)
  if [[ -n $node ]] && node_ok "$node"; then
    printf '%s\n' "$node"
    return 0
  fi
  major=$(cat "$ROOT/web/.nvmrc")
  while IFS= read -r node; do
    if [[ -x $node ]] && node_ok "$node"; then
      printf '%s\n' "$node"
      return 0
    fi
  done < <(
    printf '%s\n' "$dir/v$major".*/bin/node | sort -Vr
    printf '%s\n' "$dir"/v*/bin/node | sort -Vr
  )
  return 1
}

# npm ci is needed when node_modules is absent or older than the lockfile.
needs_npm_ci() {
  local web=$1
  [[ ! -f $web/node_modules/.package-lock.json ||
    $web/package-lock.json -nt $web/node_modules/.package-lock.json ]]
}

check_model() {
  local model=${EVIDENCERAG_LLM_MODEL-}
  docker compose exec -T llm ollama show "$model" >/dev/null 2>&1 ||
    die "model '$model' is not in Ollama. Set it up once (downloads it), then run this again:
  cd $ROOT/backend && uv run evidencerag llm setup --only $model"
}

cleanup() {
  local pid i
  trap - EXIT
  trap '' INT TERM
  ((${#PIDS[@]})) || return 0
  say "Stopping api and web"
  kill "${PIDS[@]}" 2>/dev/null || true
  for pid in "${PIDS[@]}"; do
    for ((i = 0; i < 50; i++)); do
      kill -0 "$pid" 2>/dev/null || break
      sleep 0.2
    done
    kill -9 "$pid" 2>/dev/null || true
    wait "$pid" 2>/dev/null || true
  done
}

wait_for_port() {
  local port=$1 pid=$2 name=$3 i
  for ((i = 0; i < 600; i++)); do
    kill -0 "$pid" 2>/dev/null || die "$name exited during start-up (see the log above)."
    if port_busy "$port"; then return 0; fi
    sleep 1
  done
  die "$name did not listen on port $port within 10 minutes."
}

main() {
  ((BASH_VERSINFO[0] > 4 || (BASH_VERSINFO[0] == 4 && BASH_VERSINFO[1] >= 3))) ||
    die "bash 4.3 or newer is required."
  command -v docker >/dev/null || die "docker is not installed or not on PATH."
  command -v uv >/dev/null || die "uv is not installed (https://docs.astral.sh/uv/)."
  require_free_port 8000
  require_free_port 3000

  local node
  node=$(find_node) ||
    die "Node 20.9 or newer is required and none was found on PATH or under nvm. Install it with: nvm install 22"
  PATH="$(dirname "$node"):$PATH"
  export PATH
  say "Node $("$node" --version) ($node)"

  cd "$ROOT"
  configure

  local services=(db)
  if uses_local_llm; then services+=(llm); fi
  say "Starting ${services[*]} (Docker)"
  docker compose up -d --wait "${services[@]}"
  if uses_local_llm; then check_model; fi

  say "Installing backend dependencies"
  (cd backend && uv sync --extra model)
  say "Applying database migrations"
  (cd backend && uv run --no-sync evidencerag migrate)

  if needs_npm_ci web; then
    say "Installing web dependencies"
    (cd web && npm ci)
  fi
  say "Building web"
  (
    cd web
    export NEXT_TELEMETRY_DISABLED=1
    npm run build
    # The standalone server does not include these two folders by itself.
    cp -r public .next/standalone/
    cp -r .next/static .next/standalone/.next/
  )

  # The build takes a while: check again before binding.
  require_free_port 8000
  require_free_port 3000
  trap cleanup EXIT
  trap 'exit 130' INT
  trap 'exit 143' TERM

  say "Starting api and web (loading the models can take a few minutes)"
  # ONE worker: the SSE event log is in memory (ADR-0031). exec keeps $! on the server itself.
  (cd backend && exec "${UV_PROJECT_ENVIRONMENT:-.venv}/bin/uvicorn" \
    evidencerag.interfaces.api.app:create_app --factory \
    --host 127.0.0.1 --port 8000 --workers 1 --timeout-graceful-shutdown 3) &
  local api=$!
  PIDS+=("$api")
  (cd web/.next/standalone && HOSTNAME=127.0.0.1 PORT=3000 NODE_ENV=production exec "$node" server.js) &
  local web=$!
  PIDS+=("$web")

  wait_for_port 8000 "$api" api
  wait_for_port 3000 "$web" web

  echo
  say "Ready: http://localhost:3000   (api: http://127.0.0.1:8000/api/v1/health)"
  if [[ ${EVIDENCERAG_LLM_PROVIDER-fake} == fake ]]; then
    say "LLM: provider=fake. Answers are placeholders, not real answers."
  else
    say "LLM: provider=$EVIDENCERAG_LLM_PROVIDER model=${EVIDENCERAG_LLM_MODEL-gpt-4o-mini} url=$(redact_url "${EVIDENCERAG_LLM_BASE_URL-https://api.openai.com/v1}")"
  fi
  say "Press Ctrl-C to stop api and web. db and llm keep running (docker compose stop db llm)."

  wait -n "${PIDS[@]}" || true
  die "api or web stopped unexpectedly (see the log above)."
}

if [[ ${BASH_SOURCE[0]} == "$0" ]]; then
  main "$@"
fi
