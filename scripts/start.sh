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

# Decode the backslash escapes python-dotenv knows inside quotes; others stay as written.
unescape() {
  local text=$1 quote=$2 out="" i c n
  for ((i = 0; i < ${#text}; i++)); do
    c=${text:i:1}
    n=${text:i+1:1}
    if [[ $c == \\ && ($n == \\ || $n == \') ]]; then
      out+=$n
      i=$((i + 1))
    elif [[ $c == \\ && $quote == \" && -n $n && '"abfnrtv' == *"$n"* ]]; then
      if [[ $n == \" ]]; then out+=$n; else printf -v c '%b' "\\$n" && out+=$c; fi
      i=$((i + 1))
    else
      out+=$c
    fi
  done
  printf '%s.' "$out" # the dot keeps trailing newlines through $(...)
}

# Export the keys of an env file that are not already set, reading it as python-dotenv does (the
# last duplicate wins). Forms this parser cannot match stop the script, naming only the key.
load_env() {
  local _file=$1 _line _key _value _rest _quote _first=1
  local -A _vals=()
  local _assign='^[[:space:]]*(export[[:space:]]+)?([^=#[:space:]]+)[[:space:]]*(=(.*))?$'
  local _double='^"(([^"\]|\\.)*)"(.*)$' _single="^'(([^'\\]|\\\\.)*)'(.*)\$"
  [[ -f $_file ]] || return 0
  while IFS= read -r _line || [[ -n $_line ]]; do
    if ((_first)); then _line=${_line#$'\xef\xbb\xbf'} _first=0; fi
    _line=${_line%$'\r'}
    [[ $_line =~ $_assign ]] || continue
    _key=${BASH_REMATCH[2]}
    _rest=${BASH_REMATCH[4]}
    if [[ -z ${BASH_REMATCH[3]} ]]; then # a bare KEY has no value
      [[ ! $_key =~ ^[A-Za-z_][A-Za-z0-9_]*$ ]] || unset "_vals[$_key]"
      continue
    fi
    [[ $_key =~ ^[A-Za-z_][A-Za-z0-9_]*$ ]] || die "$_file: unsupported key name: $_key"
    _value=${_rest#"${_rest%%[![:space:]]*}"}
    if [[ $_value != "$_rest" && $_value == \#* ]]; then
      _value=""
    elif [[ $_value == [\"\']* ]]; then
      _quote=${_value:0:1}
      if [[ $_quote == \" ]]; then
        [[ $_value =~ $_double ]] || die "$_file: cannot parse the quoted value of $_key"
      else
        [[ $_value =~ $_single ]] || die "$_file: cannot parse the quoted value of $_key"
      fi
      _value=${BASH_REMATCH[1]}
      [[ ${BASH_REMATCH[3]} =~ ^([[:space:]]*#.*)?[[:space:]]*$ ]] ||
        die "$_file: unexpected text after the quoted value of $_key"
      _value=$(unescape "$_value" "$_quote")
      _value=${_value%.}
    else
      _value=${_value%%[[:space:]]#*}
      _value=${_value%"${_value##*[![:space:]]}"}
    fi
    [[ $_value != *'${'* ]] || die "$_file: \${...} expansion is not supported here (key $_key)"
    _vals[$_key]=$_value
  done <"$_file"
  for _key in "${!_vals[@]}"; do
    [[ -v $_key ]] || export "$_key=${_vals[$_key]}"
  done
}

# True when the LLM is the Ollama container of this repo. "llm" is its name inside compose.
is_local_llm_url() {
  [[ $1 =~ ^http://(127\.0\.0\.1|localhost|llm):11434/v1/?$ ]]
}

configure() {
  load_env "$ROOT/backend/.env"
  export EVIDENCERAG_DATABASE_URL="${EVIDENCERAG_DATABASE_URL-postgresql://evidencerag:evidencerag@localhost:5434/evidencerag}"
  export EVIDENCERAG_EMBEDDER="${EVIDENCERAG_EMBEDDER-e5}"
  # A real key without a URL means the hosted default. "ollama" is local.env's placeholder key.
  if [[ ! -v EVIDENCERAG_LLM_BASE_URL && -n ${EVIDENCERAG_LLM_API_KEY-} &&
    ${EVIDENCERAG_LLM_API_KEY-} != ollama ]]; then
    export EVIDENCERAG_LLM_BASE_URL="https://api.openai.com/v1"
  fi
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

# The hosts libpq would connect to, comma-separated; never the credentials.
db_hosts() {
  (cd "$ROOT/backend" && uv run --no-sync python -c '
import os
from psycopg.conninfo import conninfo_to_dict

c = conninfo_to_dict(os.environ["EVIDENCERAG_DATABASE_URL"])
host = c.get("hostaddr") or c.get("host") or os.environ.get("PGHOSTADDR") or os.environ.get("PGHOST")
service = c.get("service") or os.environ.get("PGSERVICE")
print("service" if service and not host else host or "localhost")
' 2>/dev/null)
}

is_local_db_host() {
  local host hosts
  IFS=, read -ra hosts <<<"$1"
  for host in "${hosts[@]}"; do
    [[ -z $host || $host == localhost || $host == 127.0.0.1 || $host == ::1 || $host == /* ]] ||
      return 1
  done
}

check_db_target() {
  local hosts
  hosts=$(db_hosts) || die "EVIDENCERAG_DATABASE_URL cannot be parsed."
  say "Database host: $hosts"
  is_local_db_host "$hosts" || [[ ${EVIDENCERAG_ALLOW_REMOTE_DB-} == 1 ]] ||
    die "the database is not on this machine. Migrations would change it. To allow that, run with EVIDENCERAG_ALLOW_REMOTE_DB=1."
}

# compose recreates the db container when the pinned image changes: ask for a backup first.
check_db_image() {
  local current wanted
  current=$(docker inspect -f '{{.Config.Image}}' evidencerag-db 2>/dev/null) || return 0
  wanted=$(docker compose config --images db)
  [[ $current != "$wanted" && ${EVIDENCERAG_DB_UPGRADE_OK-} != 1 ]] || return 0
  die "the database container runs $current but this checkout pins $wanted.
Back it up first (docs/deploy.md, \"Upgrading the Postgres image\"):
  docker compose start db
  docker compose exec -T db pg_dump -U evidencerag -Fc evidencerag > ~/evidencerag-before-18.7.dump
Then upgrade (keeps the volume):
  EVIDENCERAG_DB_UPGRADE_OK=1 scripts/start.sh
And afterwards, in another terminal:
  docker compose exec db psql -U evidencerag -d evidencerag -c 'ALTER EXTENSION vector UPDATE'"
}

check_llm_port() {
  if port_busy 11434 && [[ -z $(docker port evidencerag-llm 11434 2>/dev/null) ]]; then
    die "port 11434 is held by something other than the evidencerag-llm container (often a host Ollama or a hand-started container). Stop it (see: ss -ltnp 'sport = :11434') and run this again."
  fi
}

both_alive() { kill -0 "$1" 2>/dev/null && kill -0 "$2" 2>/dev/null; }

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
  ((BASH_VERSINFO[0] > 4 || (BASH_VERSINFO[0] == 4 && BASH_VERSINFO[1] >= 4))) ||
    die "bash 4.4 or newer is required."
  command -v docker >/dev/null || die "docker is not installed or not on PATH."
  # The uv installer puts it here, which is not on every shell's PATH.
  command -v uv >/dev/null || PATH="$PATH:$HOME/.local/bin"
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

  check_db_image
  local services=(db)
  if uses_local_llm; then
    check_llm_port
    services+=(llm)
  fi
  say "Starting ${services[*]} (Docker)"
  docker compose up -d --wait "${services[@]}"
  if uses_local_llm; then check_model; fi

  say "Installing backend dependencies"
  (cd backend && uv sync --extra model)
  check_db_target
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
  both_alive "$api" "$web" || die "api or web exited during start-up (see the log above)."

  echo
  say "Ready: http://localhost:3000   (api: http://127.0.0.1:8000/api/v1/health)"
  if [[ ${EVIDENCERAG_LLM_PROVIDER-fake} == fake ]]; then
    say "LLM: provider=fake. Answers are placeholders, not real answers."
  else
    say "LLM: provider=$EVIDENCERAG_LLM_PROVIDER model=${EVIDENCERAG_LLM_MODEL-gpt-4o-mini} url=$(redact_url "${EVIDENCERAG_LLM_BASE_URL-https://api.openai.com/v1}")"
  fi
  say "Press Ctrl-C to stop api and web. db and llm keep running (docker compose stop db llm)."

  while both_alive "$api" "$web"; do sleep 1; done
  die "api or web stopped unexpectedly (see the log above)."
}

if [[ ${BASH_SOURCE[0]} == "$0" ]]; then
  main "$@"
fi
