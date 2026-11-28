#!/usr/bin/env bash
# Scenario 13: the helpdesk, driven through its own HTTP API the way its pages drive it. Every
# ticket is one run that loops until the admin closes it. A product question is answered by
# the assistant, then closed by the admin. A refund is approved with an edited reply, runs once
# against the external service, and closes after the customer says thanks. A password reset is
# rejected, so the run drafts again with no action, and the ticket is closed with no reply.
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
# A click is only made once the proposal it answers is there, so the turn it posts is current.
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

# decide ID DO TURN [REPLY]: what an admin's button posts; print the status code.
decide() {
  curl -sS -o /dev/null -w '%{http_code}' -X POST "$HELPDESK/admin/tickets/$1/decision" \
    --data-urlencode "do=$2" --data-urlencode "turn=$3" --data-urlencode "reply=${4:-}" \
    --data-urlencode "admin=sam"
}

# reply ID BODY: the customer's reply box; print the status code.
reply() {
  curl -sS -o /dev/null -w '%{http_code}' -b "$jar" -X POST "$HELPDESK/tickets/$1/reply" \
    --data-urlencode "body=$2"
}

# external_keys RUN_ID: the keys the external service holds for the run, space-separated.
external_keys() {
  curl -fsS "$EXTERNAL/deliveries" |
    jq -r --arg run "$1" '[.[] | select(.key | startswith($run)) | .key] | join(" ")'
}

say "Signing in as a customer"
curl -fsS -o /dev/null -c "$jar" -X POST "$HELPDESK/" --data-urlencode "name=demo-13-$RANDOM"

say "A product question is answered automatically, then closed by the admin"
question=$(new_ticket "How do I export my data?" "I need all my projects as CSV for our audit.")
echo "    ticket $question"
answer=$(wait_for_ticket "$question" '.status == "answered" and .proposal != null' answered)
expect "the last message is the assistant's" "$(jq -r '.messages[-1].author' <<<"$answer")" assistant
expect "it answers from the FAQ" \
  "$(jq -r '.messages[-1].body | test("Settings → Data → Export")' <<<"$answer")" true
expect "the run waits on the customer" "$(jq -r .proposal.waiting_on <<<"$answer")" customer
expect "Close without reply is accepted" \
  "$(decide "$question" close "$(jq -r .proposal.turn <<<"$answer")")" 303
answer=$(wait_for_ticket "$question" '.status == "closed"' closed)
run=$(wait_for_state "$(jq -r .run_id <<<"$answer")" succeeded)
expect "the run's finished nodes" "$(nodes "$run" succeeded)" "classify answer act propose review act"

say "A refund is acknowledged, then proposed for the admin"
billing=$(new_ticket "Refund" "I was charged twice for November, \$49.")
echo "    ticket $billing"
answer=$(wait_for_ticket "$billing" '.status == "awaiting_review" and .proposal.turn == 0' awaiting_review)
billing_run=$(jq -r .run_id <<<"$answer")
expect "the acknowledgement names the ticket" \
  "$(jq -r --arg id "$billing" '.messages[1] | .author == "assistant" and (.body | contains($id))' <<<"$answer")" true
expect "the proposed action" "$(jq -r .proposal.action.tool <<<"$answer")" issue_refund

say "The admin approves the refund with an edited reply and keeps the ticket open"
edited="We have refunded the second charge; it will show in 3-5 days."
expect "the decision is accepted" "$(decide "$billing" approve 0 "$edited")" 303
answer=$(wait_for_ticket "$billing" '.status == "open" and .proposal.turn == 1' open)
expect "the action is on the thread" \
  "$(jq -r '[.messages[].body | select(startswith("Action taken: refund (reference "))] | length' <<<"$answer")" 1
expect "the reply is the edited text" "$(jq -r '.messages[-1].body' <<<"$answer")" "$edited"
expect "the refund ran once at the external service" "$(external_keys "$billing_run")" \
  "$billing_run:act:1:issue_refund"

say "The customer says thanks, and the admin sends and closes"
expect "the reply is accepted" "$(reply "$billing" "Thanks, that fixed it")" 303
answer=$(wait_for_ticket "$billing" '.status == "awaiting_review" and .proposal.turn == 2' awaiting_review)
expect "the assistant suggests closing" "$(jq -r .proposal.suggest_close <<<"$answer")" true
expect "Send and close is accepted" \
  "$(decide "$billing" send_close 2 "$(jq -r .proposal.draft <<<"$answer")")" 303
wait_for_ticket "$billing" '.status == "closed"' closed >/dev/null
expect "still one refund" "$(external_keys "$billing_run")" "$billing_run:act:1:issue_refund"

say "A password reset is rejected, then the ticket is closed with no reply"
locked=$(new_ticket "Locked out" "I can't log in, password not working.")
echo "    ticket $locked"
answer=$(wait_for_ticket "$locked" '.status == "awaiting_review" and .proposal.turn == 0' awaiting_review)
expect "the proposed action" "$(jq -r .proposal.action.tool <<<"$answer")" reset_password
expect "the reject with a cleared reply is accepted" "$(decide "$locked" reject 0)" 303
answer=$(wait_for_ticket "$locked" '.status == "awaiting_review" and .proposal.turn == 1' "a fresh draft")
expect "the run drafts again for the admin" "$(jq -r .proposal.waiting_on <<<"$answer")" admin
expect "the next proposal has no action" "$(jq -r .proposal.action <<<"$answer")" null
expect "Close without reply is accepted" "$(decide "$locked" close 1)" 303
answer=$(wait_for_ticket "$locked" '.status == "closed"' closed)
expect "no admin reply" "$(jq '[.messages[] | select(.author == "admin")] | length' <<<"$answer")" 0
expect "nothing reached the external service" "$(external_keys "$(jq -r .run_id <<<"$answer")")" ""

say "Scenario 13 passed"
