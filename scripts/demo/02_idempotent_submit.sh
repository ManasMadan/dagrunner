#!/usr/bin/env bash
# Scenario 2: the same Idempotency-Key twice is one run. The first submit answers 202, the
# repeat 200 with Idempotent-Replayed: true and the same run ID, and the tenant has one run.
# The same key with a different body is refused with 422.
# shellcheck source=scripts/demo/lib.sh
source "$(dirname "$0")/lib.sh"

tenant=$(new_tenant demo-02)
key="order-$RANDOM"
body=$(ticket_body "$tenant" "$LOW_SUBJECT" "$LOW_TEXT")

say "Submitting a ticket with Idempotency-Key $key"
first=$(submit_raw "$body" -H "Idempotency-Key: $key")
expect "the first submit creates a run" "$(status_of "$first")" 202
run_id=$(body_of "$first" | jq -r .run_id)

say "Submitting the same request with the same key again"
second=$(submit_raw "$body" -H "Idempotency-Key: $key")
expect "the repeat is answered, not created" "$(status_of "$second")" 200
expect "the repeat is marked" "$(header_of "$second" Idempotent-Replayed)" true
expect "the repeat names the same run" "$(body_of "$second" | jq -r .run_id)" "$run_id"

say "Listing the tenant's runs"
count=$(curl -fsS "$API/runs?tenant_id=$tenant" | jq '.items | length')
expect "runs for the tenant" "$count" 1

say "Reusing the key with a different body"
other=$(submit_raw "$(ticket_body "$tenant" "Other" "Something else")" -H "Idempotency-Key: $key")
expect "a different body under the same key is refused" "$(status_of "$other")" 422

wait_for_state "$run_id" succeeded 60 >/dev/null
expect "deliveries for the one run" "$(deliveries "$run_id")" 1

say "Scenario 2 passed"
