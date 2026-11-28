#!/usr/bin/env bash
# Scenario 6: a crash after the side effect and before it is recorded. A worker runs with
# FAULTS=ticket_triage.send:after_send@1, so the first attempt of send ends its process just
# after the external service accepted the delivery and before the task's result was saved.
# The retry sends again with the same Idempotency-Key. With dedupe on the service answers the
# repeat with its first answer: one delivery. With dedupe off it stores the repeat: two
# deliveries, the window no bookkeeping on our side can close.
# shellcheck source=scripts/demo/lib.sh
source "$(dirname "$0")/lib.sh"

trap 'reset_faults; restore_worker worker-1c0.5m' EXIT
tenant=$(new_tenant demo-06)

say "Replacing the 1c0.5m workers with one that crashes after the first send"
start_worker_with worker-1c0.5m FAULTS=ticket_triage.send:after_send@1

# crash_once: submit a ticket, wait for it to succeed and check send failed once.
crash_once() {
  local run_id run
  run_id=$(submit "$(ticket_body "$tenant" "$LOW_SUBJECT" "$LOW_TEXT")")
  run=$(wait_for_state "$run_id" succeeded 90)
  expect "send's attempts" \
    "$(jq -r '[.steps[] | select(.node == "send") | .outcome] | join(" ")' <<<"$run")" \
    "failed succeeded" >&2
  printf '%s' "$run_id"
}

say "With dedupe on (the default)"
reset_faults
run_id=$(crash_once)
expect "deliveries" "$(deliveries "$run_id")" 1

say "With dedupe off"
set_fault '{"dedupe": false}'
run_id=$(crash_once)
expect "deliveries" "$(deliveries "$run_id")" 2

say "Scenario 6 passed"
