#!/usr/bin/env bash
# Extra scenario: a video_transcode run crosses pools. split runs on 1c0.5m, transcode on
# 2c2m and publish on 1c0.5m again, so the run is handed off twice; while transcode runs, its
# progress shows part of the chunks done.
# shellcheck source=scripts/demo/lib.sh
source "$(dirname "$0")/lib.sh"

tenant=$(new_tenant demo-07)

say "Submitting a video of 15 chunks"
run_id=$(submit "$(video_body "$tenant" 15 1000000)")
echo "    run $run_id"

say "Watching transcode's progress (it may first wait for the cron run to leave transcode)"
run=$(wait_until "$run_id" \
  '.progress.node == "transcode" and .progress.done >= 1 and .progress.done < .progress.total' \
  "transcode part done" 120)
echo "    progress: $(jq -c '.progress | {node, done, total}' <<<"$run")"

run=$(wait_for_state "$run_id" succeeded 120)
expect "where each node ran" \
  "$(jq -r '[.steps[] | "\(.node)@\(.pool)"] | join(" ")' <<<"$run")" \
  "split@1c0.5m transcode@2c2m publish@1c0.5m"
expect "hand-offs between pools" "$(jq '[.history[] | select(.event == "hand_off")] | length' <<<"$run")" 2
expect "the summary" "$(jq -r .result.summary.encoded <<<"$run")" 15

say "Crossing pools passed"
