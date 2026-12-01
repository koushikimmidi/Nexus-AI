#!/usr/bin/env bash
# Chaos drill (spec §35 / TEST_PLAN "failure injection"). Run from the repo root, OUTSIDE market hours:
#   bash scripts/chaos_drill.sh                 all scenarios
#   bash scripts/chaos_drill.sh redis worker    only these
#
# Each scenario kills one service's main process (SIGKILL from the Docker host, like a crash or OOM kill), then checks:
#   - Docker's restart policy brings it back on its own (no manual `up`),
#   - every health component returns to the status it had before the drill (within RECOVER_SECONDS),
#   - the operating mode is still PAPER-or-whatever-it-was (a crash never changes the mode),
#   - the audit hash chain still verifies.
# Scenarios: redis, db, worker, marketdata, api. Results go to backups/last_chaos_drill.json.
set -uo pipefail
export MSYS_NO_PATHCONV=1
cd "$(dirname "$0")/.." || exit 1
RECOVER_SECONDS="${RECOVER_SECONDS:-180}"
out=backups/last_chaos_drill.json
scenarios=("$@")
[ ${#scenarios[@]} -gt 0 ] || scenarios=(redis worker marketdata api db)

health() { docker compose exec -T api python -m app.cli health 2>/dev/null; }
# health with retries (the api container itself may be restarting)
health_retry() {
  local i h
  for i in $(seq 1 30); do h="$(health)" && [ -n "$h" ] && { echo "$h"; return 0; }; sleep 2; done
  return 1
}
cid() { docker compose ps -q "$1"; }
started() { docker inspect -f '{{.State.StartedAt}}' "$1" 2>/dev/null; }
running() { [ "$(docker inspect -f '{{.State.Running}}' "$1" 2>/dev/null)" = "true" ]; }
# status of every component except the transient ones a kill always disturbs for a moment
states() { echo "$1" | sed -n 's/.*"components": {\(.*\)}}.*/\1/p'; }
mode() { echo "$1" | sed -n 's/.*"mode": "\([A-Z]*\)".*/\1/p'; }

baseline="$(health_retry)" || { echo "api not reachable; is the stack up?"; exit 1; }
echo "baseline: $(states "$baseline")"
results=()
overall=0
for svc in "${scenarios[@]}"; do
  c="$(cid "$svc")"
  [ -n "$c" ] || { echo "$svc: not running, skipped"; results+=("\"$svc\": {\"ok\": false, \"detail\": \"not running\"}"); overall=1; continue; }
  before="$(started "$c")"
  echo "== $svc: SIGKILL"
  t0=$(date +%s)
  # A real crash: SIGKILL the container's main process from the Docker host's PID namespace (like the OOM killer).
  # `docker kill` would not do: Docker records it as a deliberate stop and the restart policy then ignores it.
  pid="$(docker inspect -f '{{.State.Pid}}' "$c")"
  docker run --rm --privileged --pid=host alpine:3 kill -9 "$pid" >/dev/null
  ok=false detail="did not recover within ${RECOVER_SECONDS}s"
  while [ $(( $(date +%s) - t0 )) -lt "$RECOVER_SECONDS" ]; do
    sleep 3
    if running "$c" && [ "$(started "$c")" != "$before" ]; then
      h="$(health)" || continue
      if [ "$(states "$h")" = "$(states "$baseline")" ]; then
        ok=true; detail="restarted by Docker; all components back to baseline in $(( $(date +%s) - t0 ))s"
        break
      fi
      detail="restarted, components now: $(states "$h")"
    fi
  done
  h="$(health_retry)"
  if [ "$(mode "$h")" != "$(mode "$baseline")" ]; then ok=false; detail="MODE CHANGED: $(mode "$baseline") → $(mode "$h")"; fi
  echo "   $svc: ok=$ok · $detail"
  results+=("\"$svc\": {\"ok\": $ok, \"detail\": \"$detail\"}")
  [ "$ok" = true ] || overall=1
done

audit="$(docker compose exec -T api python -m app.cli verify-audit 2>&1)" || overall=1
echo "audit: $audit"
joined="$(IFS=,; echo "${results[*]}")"
printf '{"ok": %s, "at": "%s", "audit": "%s", "scenarios": {%s}}\n' \
  "$([ $overall -eq 0 ] && echo true || echo false)" "$(date -u +%Y-%m-%dT%H:%M:%SZ)" "$audit" "$joined" > "$out"
[ $overall -eq 0 ] && echo "CHAOS DRILL PASSED" || echo "CHAOS DRILL FAILED (see $out)"
exit $overall
