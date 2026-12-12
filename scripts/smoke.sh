#!/usr/bin/env bash
# Smoke test for the Docker stack: health, upload, index build, chat, stream, citations.
# Usage: [EVIDENCERAG_ACCESS_KEY=...] scripts/smoke.sh [BASE_URL]   (default http://127.0.0.1:8000). Needs curl and python3.
set -u
BASE="${1:-${BASE_URL:-http://127.0.0.1:8000}}"
API="$BASE/api/v1"
# Access key (ADR-0037): set EVIDENCERAG_ACCESS_KEY when the instance requires one.
AUTH=()
if [ -n "${EVIDENCERAG_ACCESS_KEY:-}" ]; then AUTH=(-H "Authorization: Bearer $EVIDENCERAG_ACCESS_KEY"); fi
TMP="$(mktemp -d)"
trap 'rm -rf "$TMP"' EXIT

fail() { echo "FAIL: $*" >&2; echo FAIL; exit 1; }
jget() { python3 -c 'import json,sys; print(json.load(sys.stdin)[sys.argv[1]])' "$1"; }

curl -fsS "${AUTH[@]}" --max-time 10 "$API/health" >/dev/null || fail "api health at $API/health"

cat > "$TMP/smoke.md" <<'DOC'
# Path parameters

Path parameters capture values from the URL. They are declared in the route path.

# Query parameters

Query parameters follow the question mark. They are optional by default and typed.
DOC

COLL=$(curl -fsS "${AUTH[@]}" --max-time 10 -H 'Content-Type: application/json' \
  -d "{\"name\":\"smoke-$(date +%s)\"}" "$API/collections" | jget id) || fail "create collection"
curl -fsS "${AUTH[@]}" --max-time 30 -F "files=@$TMP/smoke.md" "$API/collections/$COLL/documents" >/dev/null \
  || fail "upload"

BUILD=$(curl -fsS "${AUTH[@]}" --max-time 10 -X POST "$API/collections/$COLL/index-builds" | jget id) \
  || fail "start index build"
status=building
for _ in $(seq 1 120); do
  status=$(curl -fsS "${AUTH[@]}" --max-time 10 "$API/index-builds/$BUILD" | jget status) || fail "poll build"
  [ "$status" != building ] && break
  sleep 1
done
[ "$status" = ready ] || fail "index build status: $status"

CONV=$(curl -fsS "${AUTH[@]}" --max-time 10 -H 'Content-Type: application/json' \
  -d "{\"collection_id\":\"$COLL\"}" "$API/conversations" | jget id) || fail "create conversation"
GEN=$(curl -fsS "${AUTH[@]}" --max-time 10 -H 'Content-Type: application/json' \
  -d '{"content":"How do path parameters work?"}' "$API/conversations/$CONV/messages" \
  | jget generation_id) || fail "send message"

curl -fsS "${AUTH[@]}" -N --max-time 90 "$API/generations/$GEN/events" > "$TMP/events.txt" || fail "stream"
grep -q '^event: message.completed' "$TMP/events.txt" || fail "no message.completed event"

curl -fsS "${AUTH[@]}" --max-time 10 "$API/conversations/$CONV/messages" > "$TMP/messages.json" || fail "history"
python3 - "$TMP/messages.json" <<'PY' || fail "no completed answer with citations"
import json, sys
items = json.load(open(sys.argv[1]))["items"]
gen = items[-1]["generation"]
assert gen["status"] == "completed" and gen["text"], gen
assert gen["citations"], "no citations"
PY

echo PASS
