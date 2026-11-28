#!/usr/bin/env bash
# Scenario 3: kill a worker in the middle of the workflow and recover. A worker whose mock LLM
# takes 3 s per call gets the run; it is killed with SIGKILL while draft runs. After the
# heartbeat timeout (30 s) the dead-worker check fails the attempt as worker_lost, the run
# retries on another worker, and classify, saved before the kill, is not run again.
# shellcheck source=scripts/demo/lib.sh
source "$(dirname "$0")/lib.sh"

trap 'restore_worker worker-1c0.5m' EXIT
tenant=$(new_tenant demo-03)

say "Replacing the 1c0.5m workers with one whose mock LLM waits 3 s per call"
start_worker_with worker-1c0.5m MOCK_LLM_DELAY_S=3

say "Submitting a low-severity ticket and waiting for draft to start"
run_id=$(submit "$(ticket_body "$tenant" "$LOW_SUBJECT" "$LOW_TEXT")")
echo "    run $run_id"
wait_until "$run_id" '.state == "running" and (.current_nodes | index("draft"))' "draft" 60 \
  >/dev/null

container=$(container_holding "$run_id")
say "Killing the container holding the run (${container:0:12}) with SIGKILL"
# `docker compose kill` would kill every replica of the service, so I kill the one container.
docker kill --signal SIGKILL "$container" >/dev/null

say "Starting the normal workers again; the run waits out the 30 s heartbeat timeout"
docker compose start worker-1c0.5m >/dev/null 2>&1
run=$(wait_for_state "$run_id" succeeded 150)

expect "the nodes that succeeded" "$(nodes "$run" succeeded)" "classify draft send"
retry=$(jq -r '[.history[] | select(.event == "schedule_retry")][0].detail.error' <<<"$run")
expect "the retry was caused by the lost worker" "$retry" worker_lost
expect "LLM calls made by classify" "$(log_count worker-1c0.5m "$run_id" llm_usage '.node == "classify"')" 1
expect "deliveries" "$(deliveries "$run_id")" 1

say "Scenario 3 passed"
