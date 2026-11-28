#!/usr/bin/env bash
# Scenario 4: the external service fails. First it answers 503 twice and then accepts: send
# retries with backoff and the run succeeds with one delivery. Then it fails every call: send
# uses its five attempts, the run ends failed with the error visible and is listed in
# /dead-letters; once the service is healthy again, a replay resumes at send and succeeds.
# shellcheck source=scripts/demo/lib.sh
source "$(dirname "$0")/lib.sh"

trap reset_faults EXIT
tenant=$(new_tenant demo-04)

say "Making the external service answer 503 to the next two deliveries"
set_fault '{"fail_next": 2, "status": 503}'
run_id=$(submit "$(ticket_body "$tenant" "$LOW_SUBJECT" "$LOW_TEXT")")
echo "    run $run_id"
run=$(wait_for_state "$run_id" succeeded 90)
outcomes=$(jq -r '[.steps[] | select(.node == "send") | .outcome] | join(" ")' <<<"$run")
expect "send's attempts" "$outcomes" "failed failed succeeded"
expect "deliveries" "$(deliveries "$run_id")" 1

say "Making the external service fail every delivery"
set_fault '{"fail_next": 1000, "status": 503}'
run_id=$(submit "$(ticket_body "$tenant" "$LOW_SUBJECT" "$LOW_TEXT")")
echo "    run $run_id; send has five attempts with backoff, so this takes about 20 s"
run=$(wait_for_state "$run_id" failed 120)
expect "send's attempts" "$(jq '[.steps[] | select(.node == "send")] | length' <<<"$run")" 5
expect "the node in the error" "$(jq -r .error.node <<<"$run")" send
echo "    error: $(jq -c '.error | {type, message, permanent}' <<<"$run")"
expect "what the run allows now" "$(jq -r '.available_actions | join(" ")' <<<"$run")" replay
listed=$(curl -fsS "$API/dead-letters?tenant_id=$tenant" |
  jq --arg id "$run_id" '[.items[] | select(.run_id == $id)] | length')
expect "listed in /dead-letters" "$listed" 1

say "Healing the external service and replaying the run"
reset_faults
code=$(curl -sS -o /dev/null -w '%{http_code}' -X POST "$API/runs/$run_id/replay")
expect "the replay is accepted" "$code" 202
run=$(wait_for_state "$run_id" succeeded 60)
expect "classify and draft ran once" "$(nodes "$run" succeeded)" "classify draft send"
expect "deliveries" "$(deliveries "$run_id")" 1

say "Scenario 4 passed"
