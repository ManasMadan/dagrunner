#!/usr/bin/env bash
# Extra scenario: cron. video_transcode's demo-every-minute schedule fires once a minute for
# tenant `demo`. I wait for the next run it creates and check there is exactly one for that
# tick. A tick is skipped while the previous cron run is unfinished, so this may wait for two
# ticks.
# shellcheck source=scripts/demo/lib.sh
source "$(dirname "$0")/lib.sh"

since=$(date -u +%Y-%m-%dT%H:%M:%S)

# cron_runs_since: the IDs of tenant demo's runs created after the script started.
cron_runs_since() {
  curl -fsS "$API/runs?workflow=video_transcode&tenant_id=demo&limit=20" |
    jq -c --arg since "$since" '[.items[] | select(.created_at > $since)]'
}

say "Waiting for the next minute's tick (up to three minutes)"
deadline=$((SECONDS + 180))
until [[ "$(cron_runs_since | jq length)" -ge 1 ]]; do
  ((SECONDS < deadline)) || fail "no cron run appeared in 180 s"
  sleep 2
done
first=$(cron_runs_since | jq -r 'sort_by(.created_at)[0]')
run_id=$(jq -r .run_id <<<"$first")
minute=$(jq -r '.created_at[0:16]' <<<"$first")
echo "    run $run_id, created at $(jq -r .created_at <<<"$first")"
expect "it was started by cron" "$(run_detail "$run_id" | jq -r .trigger)" cron

say "Checking the tick made one run, a few seconds later"
sleep 10
same_tick=$(cron_runs_since | jq --arg minute "$minute" '[.[] | select(.created_at[0:16] == $minute)] | length')
expect "runs for the tick at $minute" "$same_tick" 1
run=$(wait_for_state "$run_id" succeeded 180)
# The nodes in between depend on the latest version: demo 12 adds verify.
expect "the first and last nodes" "$(jq -r '"\(.steps[0].node) \(.steps[-1].node)"' <<<"$run")" \
  "split publish"

say "Cron passed"
