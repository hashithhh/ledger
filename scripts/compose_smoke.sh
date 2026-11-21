#!/usr/bin/env bash
# S1.8 acceptance: `docker compose up` brings up db + migrate + api + worker, and /healthz tells the truth.
#   1. stack builds and starts; migrate exits 0; api is healthy; worker is running with its scorers
#   2. GET /healthz -> 200 {"db":"ok"} with the database up
#   3. stop db -> GET /healthz is not 200 (503 {"db":"unreachable"})
#   4. start db -> /healthz recovers to 200 without restarting the api
#   5. the worker outlives the outage: still running, logged the outage and the recovery
#   6. the review queue (built in the image) is served at /ui/ with its Content-Security-Policy
# Leaves the stack running for inspection; tear down with `docker compose down` (CI adds -v).
set -euo pipefail
# Under pipefail, `producer | grep -q` can fail although the line is there: grep -q exits on the first
# match and the producer then dies of SIGPIPE (141). The log checks below use `grep >/dev/null`, which reads all input.
cd "$(dirname "$0")/.."

API="http://127.0.0.1:${LEDGER_API_PORT:-8080}"
fail() { echo "SMOKE FAIL: $*" >&2; docker compose ps -a >&2 || true; docker compose logs --no-color --tail 40 >&2 || true; exit 1; }
status_of() { curl --silent --output /dev/null --max-time 10 --write-out '%{http_code}' "$API/healthz" || true; }
wait_for_status() {  # $1 = wanted code, $2 = deadline seconds
  local want=$1 deadline=$(( SECONDS + $2 )) got=""
  while (( SECONDS < deadline )); do
    got=$(status_of)
    [[ "$got" == "$want" ]] && return 0
    sleep 1
  done
  echo "last status: ${got:-none}" >&2
  return 1
}

docker compose up -d --build --wait --wait-timeout 180 || fail "compose up --wait did not reach healthy"

[[ "$(docker compose ps -a migrate --format '{{.ExitCode}}')" == "0" ]] || fail "migrate did not exit 0"
[[ "$(docker compose ps worker --format '{{.State}}')" == "running" ]] || fail "worker is not running"
deadline=$(( SECONDS + 30 ))
until docker compose logs --no-color worker | grep "worker .* started; scorers=" >/dev/null; do
  (( SECONDS < deadline )) || fail "worker never logged its start line"
  sleep 1
done

body=$(curl --silent --fail --max-time 10 "$API/healthz") || fail "healthz not 200 with db up"
[[ "$body" == *'"db":"ok"'* ]] || fail "healthz body with db up: $body"
echo "ok: healthz 200 with db up: $body"

ui_response=$(curl --silent --fail --max-time 10 --include "$API/ui/") || fail "review queue not served at /ui/"
[[ "$ui_response" == *"default-src 'self'"* ]] || fail "review queue served without its CSP"
echo "ok: review queue served at /ui/ with CSP"

docker compose stop db >/dev/null
wait_for_status 503 30 || fail "healthz did not turn 503 with db stopped"
echo "ok: healthz 503 with db stopped: $(curl --silent --max-time 10 "$API/healthz")"

docker compose start db >/dev/null
wait_for_status 200 60 || fail "healthz did not recover to 200 after db restart"
echo "ok: healthz recovered to 200 after db restart"

deadline=$(( SECONDS + 60 ))
until docker compose logs --no-color worker | grep "database reachable again" >/dev/null; do
  (( SECONDS < deadline )) || fail "worker did not log recovery after the db restart"
  sleep 1
done
docker compose logs --no-color worker | grep "database unavailable" >/dev/null || fail "worker did not log the outage"
[[ "$(docker compose ps worker --format '{{.State}}')" == "running" ]] || fail "worker died during the db outage"
echo "ok: worker survived the db outage and resumed"

echo "SMOKE PASS"
