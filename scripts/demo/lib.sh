#!/usr/bin/env bash
# Shared helpers for the demo scripts. Each demo sources this file, says what it is about to
# do, does it with curl, jq and docker compose against the stack `make up` started, and checks
# the result. A failed check prints FAIL and exits 1, so `make demo-all` stops at the first one.
#
# Every demo uses a tenant of its own, so its runs and limits never mix with another demo's or
# with the cron runs of tenant `demo`.

set -euo pipefail

# Run docker compose from the repo root whatever directory the script was started from.
cd "$(dirname "${BASH_SOURCE[0]}")/../.."

# The stack's published ports, which API_HOST_PORT and EXTERNAL_HOST_PORT can move.
API="${DEMO_API:-http://localhost:${API_HOST_PORT:-8000}}"
EXTERNAL="${DEMO_EXTERNAL:-http://localhost:${EXTERNAL_HOST_PORT:-8001}}"
# The name of the one-off worker a demo starts with extra settings (see start_worker_with).
ONE_OFF_WORKER="dagrunner-demo-worker"

# The two tickets the demos send; exported because only the demos that source this use them.
export LOW_SUBJECT="Invoice question"
export LOW_TEXT="I was charged twice this month."
export HIGH_SUBJECT="Site down"
export HIGH_TEXT="We have a full outage since this morning."

# Print a step of the demo.
say() {
  printf '\n==> %s\n' "$*"
}

# Print a failure and stop the demo.
fail() {
  printf 'FAIL: %s\n' "$*" >&2
  exit 1
}

# expect DESCRIPTION ACTUAL EXPECTED: check one value and say what was checked.
expect() {
  if [[ "$2" == "$3" ]]; then
    printf '    ok: %s (%s)\n' "$1" "$2"
  else
    fail "$1: expected '$3', got '$2'"
  fi
}

# A tenant ID nobody else uses: the demo's name, the time and a random number.
new_tenant() {
  printf '%s-%s-%s' "$1" "$(date +%s)" "$RANDOM"
}

# ticket_body TENANT SUBJECT DESCRIPTION: a ticket_triage submit body.
ticket_body() {
  jq -nc --arg tenant "$1" --arg subject "$2" --arg text "$3" \
    '{workflow: "ticket_triage", tenant_id: $tenant,
      input: {ticket: {subject: $subject, description: $text}}}'
}

# video_body TENANT CHUNKS WORK [VERSION]: a video_transcode submit body. Version 1 is named
# unless another is given, so the video demos behave the same after demo 12 has loaded
# version 2.
video_body() {
  jq -nc --arg tenant "$1" --argjson chunks "$2" --argjson work "$3" --argjson version "${4:-1}" \
    '{workflow: "video_transcode", tenant_id: $tenant,
      input: {video_id: $tenant, chunks: $chunks, work_per_chunk: $work}}
     + (if $version == 0 then {} else {version: $version} end)'
}

# submit BODY: POST /runs and print the new run's ID.
submit() {
  local answer
  answer=$(curl -fsS -X POST "$API/runs" -H 'Content-Type: application/json' -d "$1")
  jq -r .run_id <<<"$answer"
}

# submit_raw BODY [CURL_ARGS...]: POST /runs and print the whole answer, headers included, for
# the demos that check the status and headers. status_of, header_of and body_of read it.
submit_raw() {
  curl -sS -i -X POST "$API/runs" -H 'Content-Type: application/json' "${@:2}" -d "$1"
}

status_of() {
  head -n 1 <<<"$1" | cut -d ' ' -f 2
}

header_of() {
  { grep -i "^$2:" <<<"$1" || true; } | cut -d ' ' -f 2- | tr -d '\r'
}

body_of() {
  tail -n 1 <<<"$1"
}

# run_detail RUN_ID: GET /runs/{id}.
run_detail() {
  curl -fsS "$API/runs/$1"
}

# wait_until RUN_ID JQ_TEST DESCRIPTION [TIMEOUT_S]: poll the run once a second until the jq
# test holds on its detail, and print that detail.
wait_until() {
  local deadline=$((SECONDS + ${4:-60})) detail
  while ((SECONDS < deadline)); do
    detail=$(run_detail "$1")
    if jq -e "$2" <<<"$detail" >/dev/null; then
      printf '%s' "$detail"
      return 0
    fi
    sleep 1
  done
  fail "run $1 did not reach '$3' in ${4:-60}s; it is $(jq -r .state <<<"$detail")"
}

# wait_for_state RUN_ID STATE [TIMEOUT_S]: wait for the run to reach the state and print its
# detail. A run that finishes in another state fails at once rather than at the deadline.
wait_for_state() {
  local test=".state == \"$2\" or (.state | IN(\"succeeded\", \"failed\", \"rejected\", \"cancelled\"))"
  local detail
  detail=$(wait_until "$1" "$test" "$2" "${3:-60}")
  [[ "$(jq -r .state <<<"$detail")" == "$2" ]] ||
    fail "run $1 ended $(jq -r .state <<<"$detail"), not $2; error: $(jq -c .error <<<"$detail")"
  printf '%s' "$detail"
}

# deliveries RUN_ID: how many deliveries the external service stored for the run's send.
deliveries() {
  curl -fsS "$EXTERNAL/deliveries" | jq --arg key "$1:send" '[.[] | select(.key == $key)] | length'
}

# set_fault JSON: change the external service's fault switches.
set_fault() {
  curl -fsS -X POST "$EXTERNAL/admin/faults" -H 'Content-Type: application/json' -d "$1" >/dev/null
}

# Put the external service's switches back to normal.
reset_faults() {
  set_fault '{"fail_next": 0, "status": 503, "delay_next": 0, "delay_s": 0, "dedupe": true}'
}

# nodes RUN_DETAIL [OUTCOME]: the run's step nodes, space-separated, optionally of one outcome.
nodes() {
  jq -r --arg outcome "${2:-}" \
    '[.steps[] | select($outcome == "" or .outcome == $outcome) | .node] | join(" ")' <<<"$1"
}

# events RUN_DETAIL: the names of the events fired on the run, space-separated.
events() {
  jq -r '[.history[].event] | join(" ")' <<<"$1"
}

# container_holding RUN_ID: the full ID of the container whose worker holds the run. A
# worker's ID starts with its host name, which Docker sets to the short container ID.
container_holding() {
  local worker host
  worker=$(run_detail "$1" | jq -r .worker_id)
  [[ "$worker" != null ]] || fail "run $1 has no worker"
  host="${worker%%:*}"
  docker ps --no-trunc --format '{{.ID}}' | grep "^$host" ||
    fail "no running container matches worker $worker"
}

# start_worker_with SERVICE NAME=VALUE...: stop the service's own containers and start one
# worker of that service with the extra settings, named ONE_OFF_WORKER. A container's
# environment is fixed when it is created, and a demo should not edit .env, so a one-off
# container is the way to give one worker a setting such as FAULTS or MOCK_LLM_DELAY_S. It is
# kept after it exits, so its logs can still be read.
start_worker_with() {
  local service="$1" settings=()
  shift
  for setting in "$@"; do
    settings+=(-e "$setting")
  done
  docker compose stop "$service" >/dev/null 2>&1
  docker rm -f "$ONE_OFF_WORKER" >/dev/null 2>&1 || true
  docker compose run -d --no-deps --name "$ONE_OFF_WORKER" "${settings[@]}" "$service" >/dev/null
}

# restore_worker SERVICE: remove the one-off worker and start the service's own containers.
# Demos that call start_worker_with run this on exit, pass or fail.
restore_worker() {
  docker rm -f "$ONE_OFF_WORKER" >/dev/null 2>&1 || true
  docker compose start "$1" >/dev/null 2>&1
}

# worker_logs SERVICE: the log lines of the service's containers and of the one-off worker.
worker_logs() {
  docker compose logs --no-log-prefix "$1" 2>/dev/null
  docker logs "$ONE_OFF_WORKER" 2>/dev/null || true
}

# log_count SERVICE RUN_ID EVENT [JQ_TEST]: how many JSON log lines of the service carry the
# event for the run and pass the optional jq test.
log_count() {
  worker_logs "$1" | jq -Rn --arg run "$2" --arg event "$3" \
    "[inputs | fromjson? | objects | select(.run_id == \$run and .event == \$event)
      | select(${4:-true})] | length"
}

# wait_for_api: wait until the API answers /readyz, after a restart.
wait_for_api() {
  local deadline=$((SECONDS + ${1:-120}))
  until curl -fsS "$API/readyz" >/dev/null 2>&1; do
    ((SECONDS < deadline)) || fail "the API was not ready in ${1:-120}s"
    sleep 2
  done
}

wait_for_api 30
