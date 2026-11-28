#!/usr/bin/env bash
# Extra scenario: a checkpoint inside a node. transcode encodes each chunk in a LangGraph task,
# whose result is saved. The 2c2m worker is killed part way through; after the heartbeat
# timeout the run resumes at the chunk it had reached, not at chunk 1. The chunk being encoded
# at the kill, or one whose result was not saved yet, may be encoded again.
# shellcheck source=scripts/demo/lib.sh
source "$(dirname "$0")/lib.sh"

trap 'docker compose start worker-2c2m >/dev/null 2>&1' EXIT
tenant=$(new_tenant demo-08)

say "Submitting a video of 30 chunks"
run_id=$(submit "$(video_body "$tenant" 30 1000000)")
echo "    run $run_id"
run=$(wait_until "$run_id" '.progress.node == "transcode" and .progress.done >= 3' \
  "three chunks done" 120)
reached=$(jq .progress.done <<<"$run")
segment=$(jq .segment <<<"$run")

container=$(container_holding "$run_id")
say "Killing the 2c2m worker (${container:0:12}) after chunk $reached"
docker kill --signal SIGKILL "$container" >/dev/null
docker compose start worker-2c2m >/dev/null 2>&1

say "Waiting for the heartbeat timeout and the retry"
run=$(wait_for_state "$run_id" succeeded 180)
retry=$(jq -r '[.history[] | select(.event == "schedule_retry")][0].detail.error' <<<"$run")
expect "the retry was caused by the lost worker" "$retry" worker_lost

encoded=$(worker_logs worker-2c2m | jq -Rnc --arg run "$run_id" \
  '[inputs | fromjson? | objects | select(.run_id == $run and .event == "chunk_encoded")
    | {chunk, segment}]')
repeated=$(jq --argjson reached "$reached" \
  '[group_by(.chunk)[] | select(.[0].chunk < $reached and length > 1)] | length' <<<"$encoded")
expect "chunks before $reached encoded more than once" "$repeated" 0
first_after=$(jq --argjson segment "$segment" \
  '[.[] | select(.segment != $segment) | .chunk] | min' <<<"$encoded")
expect "the resumed segment started at chunk $reached or later" \
  "$([[ "$first_after" -ge "$reached" ]] && echo yes || echo "no, at $first_after")" yes
echo "    the resumed segment started at chunk $first_after"
expect "the summary" "$(jq -r .result.summary.encoded <<<"$run")" 30

say "Checkpoint inside a node passed"
