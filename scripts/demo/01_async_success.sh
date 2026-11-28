#!/usr/bin/env bash
# Scenario 1: a normal ticket succeeds in the background. The submit answers 202 at once, and
# the run then finishes on the workers with one delivery, skipping approval on the way.
# shellcheck source=scripts/demo/lib.sh
source "$(dirname "$0")/lib.sh"

tenant=$(new_tenant demo-01)

say "Submitting a low-severity ticket for tenant $tenant"
answer=$(submit_raw "$(ticket_body "$tenant" "$LOW_SUBJECT" "$LOW_TEXT")")
expect "the submit answers at once" "$(status_of "$answer")" 202
run_id=$(body_of "$answer" | jq -r .run_id)
expect "the run starts queued" "$(body_of "$answer" | jq -r .state)" queued
echo "    run $run_id"

say "Waiting for the workers to finish it"
run=$(wait_for_state "$run_id" succeeded 60)
expect "the nodes that ran, without approval" "$(nodes "$run")" "classify draft send"
expect "the severity the mock LLM gave" "$(jq -r .result.classification.severity <<<"$run")" low
expect "deliveries stored by the external service" "$(deliveries "$run_id")" 1

say "Scenario 1 passed"
