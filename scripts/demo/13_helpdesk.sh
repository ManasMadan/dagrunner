#!/usr/bin/env bash
# Scenario 13: the helpdesk, driven through its own HTTP API the way its pages drive it. A
# product question is answered by the assistant with no admin. A billing ticket gets an
# acknowledgement at once, waits for review, and an edited Send and close delivers the edited
# text and closes it. A second billing ticket is rejected and closes with no reply.
# shellcheck source=scripts/demo/lib.sh
source "$(dirname "$0")/lib.sh"

HELPDESK="${DEMO_HELPDESK:-http://localhost:${HELPDESK_HOST_PORT:-8002}}"
jar=$(mktemp)
trap 'rm -f "$jar"' EXIT

# new_ticket SUBJECT DESCRIPTION: submit a ticket as the signed-in customer, print its ID.
new_ticket() {
  curl -fsS -o /dev/null -w '%{redirect_url}' -b "$jar" -X POST "$HELPDESK/tickets" \
    --data-urlencode "subject=$1" --data-urlencode "description=$2" | sed 's|.*/tickets/||'
}

# ticket ID: the ticket as JSON, in step with its run.
ticket() {
  curl -fsS "$HELPDESK/api/tickets/$1"
}

# wait_for_ticket ID JQ_TEST DESCRIPTION: poll the ticket until the jq test holds; print it.
wait_for_ticket() {
  local deadline=$((SECONDS + 60)) answer
  while ((SECONDS < deadline)); do
    answer=$(ticket "$1")
    if jq -e "$2" <<<"$answer" >/dev/null; then
      printf '%s' "$answer"
      return 0
    fi
    sleep 1
  done
  fail "ticket $1 did not reach '$3' in 60s; it is $(jq -r .status <<<"$answer")"
}

# decide ID OUTCOME [REPLY]: what an admin's button posts; print the status code.
decide() {
  curl -sS -o /dev/null -w '%{http_code}' -X POST "$HELPDESK/admin/tickets/$1/decision" \
    --data-urlencode "outcome=$2" --data-urlencode "reply=${3:-}" --data-urlencode "admin=sam"
}

say "Signing in as a customer"
curl -fsS -o /dev/null -c "$jar" -X POST "$HELPDESK/" --data-urlencode "name=demo-13-$RANDOM"

say "A product question is answered automatically"
question=$(new_ticket "How do I export my data?" "I need all my projects as CSV for our audit.")
echo "    ticket $question"
answer=$(wait_for_ticket "$question" '.status == "answered"' answered)
expect "the last message is the assistant's" "$(jq -r '.messages[-1].author' <<<"$answer")" assistant
expect "it answers from the FAQ" \
  "$(jq -r '.messages[-1].body | test("Settings → Data → Export")' <<<"$answer")" true
run=$(run_detail "$(jq -r .run_id <<<"$answer")")
expect "the run's nodes" "$(nodes "$run")" "classify answer send"

say "A billing ticket is acknowledged, then waits for review"
billing=$(new_ticket "Refund" "I was charged twice for November.")
echo "    ticket $billing"
answer=$(wait_for_ticket "$billing" '.status == "awaiting_review"' awaiting_review)
expect "the acknowledgement names the ticket" \
  "$(jq -r --arg id "$billing" '.messages[1] | .author == "assistant" and (.body | contains($id))' <<<"$answer")" true

say "The admin edits the draft and chooses Send and close"
edited="We have refunded the second charge; it will show in 3-5 days."
expect "the decision is accepted" "$(decide "$billing" closed "$edited")" 303
answer=$(wait_for_ticket "$billing" '.status == "closed"' closed)
expect "the reply is the edited text" "$(jq -r '.messages[-1].body' <<<"$answer")" "$edited"
expect "from the admin" "$(jq -r '.messages[-1] | "\(.author) \(.name)"' <<<"$answer")" "admin sam"

say "Another billing ticket is rejected"
rejected=$(new_ticket "Refund" "Please refund my last invoice.")
echo "    ticket $rejected"
wait_for_ticket "$rejected" '.status == "awaiting_review"' awaiting_review >/dev/null
expect "the rejection is accepted" "$(decide "$rejected" reject)" 303
answer=$(wait_for_ticket "$rejected" '.status == "closed"' closed)
expect "no admin reply" "$(jq '[.messages[] | select(.author == "admin")] | length' <<<"$answer")" 0
expect "the closing note" "$(jq -r '.messages[-1].body' <<<"$answer")" \
  "This ticket was closed without a reply."
expect "the run" "$(run_detail "$(jq -r .run_id <<<"$answer")" | jq -r .state)" rejected

say "Scenario 13 passed"
