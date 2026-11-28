#!/usr/bin/env bash
# Extra scenario: cancel during transcode. The cancel reaches the worker on its next heartbeat
# (every 5 s), which stops the child process (SIGTERM, then SIGKILL after 5 s). The run ends
# cancelled and publish never runs.
# shellcheck source=scripts/demo/lib.sh
source "$(dirname "$0")/lib.sh"

tenant=$(new_tenant demo-09)

say "Submitting a long video of 200 chunks"
run_id=$(submit "$(video_body "$tenant" 200 1000000)")
echo "    run $run_id"
wait_until "$run_id" '.progress.node == "transcode" and .progress.done >= 1' \
  "transcode started" 120 >/dev/null

say "Cancelling it while transcode runs"
start=$SECONDS
code=$(curl -sS -o /dev/null -w '%{http_code}' -X POST "$API/runs/$run_id/cancel")
expect "the cancel is accepted" "$code" 202
run=$(wait_for_state "$run_id" cancelled 20)
echo "    cancelled $((SECONDS - start)) s after the request"
expect "publish never ran" "$(nodes "$run" | grep -c publish || true)" 0
expect "no result is stored" "$(jq -r .result <<<"$run")" null
expect "the events at the end" "$(events "$run" | awk '{print $(NF-1), $NF}')" \
  "request_cancel confirm_cancel"

say "Cancel passed"
