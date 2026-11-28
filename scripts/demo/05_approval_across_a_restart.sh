#!/usr/bin/env bash
# Scenario 5: a paused run survives a full restart. Two high-severity tickets wait for
# approval; every container is restarted; then one is approved and is sent once, and the
# other is rejected and is never sent. A second decision on a decided run is a 409.
# shellcheck source=scripts/demo/lib.sh
source "$(dirname "$0")/lib.sh"

tenant=$(new_tenant demo-05)

# decide RUN_ID DECISION: post an approval decision and print the status code.
decide() {
  curl -sS -o /dev/null -w '%{http_code}' -X POST "$API/runs/$1/approval" \
    -H 'Content-Type: application/json' -d "{\"decision\": \"$2\", \"decided_by\": \"ana\"}"
}

say "Submitting two high-severity tickets"
approved=$(submit "$(ticket_body "$tenant" "$HIGH_SUBJECT" "$HIGH_TEXT")")
rejected=$(submit "$(ticket_body "$tenant" "$HIGH_SUBJECT" "$HIGH_TEXT")")
echo "    runs $approved and $rejected"
for run_id in "$approved" "$rejected"; do
  run=$(wait_for_state "$run_id" awaiting_approval 60)
done
expect "what a paused run allows" "$(jq -r '.available_actions | join(" ")' <<<"$run")" \
  "approve cancel reject"

say "Restarting every container: Postgres, RabbitMQ, the API, the scheduler and the workers"
docker compose restart >/dev/null 2>&1
wait_for_api 180
expect "still waiting after the restart" "$(run_detail "$approved" | jq -r .state)" \
  awaiting_approval

say "Approving the first run"
expect "the approval is accepted" "$(decide "$approved" approve)" 200
run=$(wait_for_state "$approved" succeeded 90)
expect "the nodes that succeeded" "$(nodes "$run" succeeded)" "classify draft approval send"
expect "who approved" "$(jq -r '.approvals[0].decided_by' <<<"$run")" ana
expect "deliveries" "$(deliveries "$approved")" 1

say "Rejecting the second run"
expect "the rejection is accepted" "$(decide "$rejected" reject)" 200
run=$(wait_for_state "$rejected" rejected 30)
expect "send never ran" "$(nodes "$run" | grep -c send || true)" 0
expect "deliveries" "$(deliveries "$rejected")" 0
expect "a second decision conflicts" "$(decide "$rejected" approve)" 409

say "Scenario 5 passed"
