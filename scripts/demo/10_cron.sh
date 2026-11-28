#!/usr/bin/env bash
# Extra scenario: cron. video_transcode's `nightly` schedule fires at 03:00 UTC for tenant
# `demo`, so I don't wait for it: I move its next fire time three days into the past, as if the
# scheduler had been down for three nights. The scheduler should make exactly one catch-up run,
# not one per missed night, and then schedule the next night.
# shellcheck source=scripts/demo/lib.sh
source "$(dirname "$0")/lib.sh"

since=$(date -u +%Y-%m-%dT%H:%M:%S)

# psql_value SQL: one value from the stack's Postgres.
psql_value() {
  docker compose exec -T postgres psql -U dagrunner -d dagrunner -tAc "$1"
}

# cron_runs_since: tenant demo's runs created after the script started.
cron_runs_since() {
  curl -fsS "$API/runs?workflow=video_transcode&tenant_id=demo&limit=20" |
    jq -c --arg since "$since" '[.items[] | select(.created_at > $since)]'
}

say "Moving the nightly schedule's next fire time three days back"
psql_value "UPDATE schedules SET next_fire_at = now() - interval '3 days'
            WHERE workflow_name = 'video_transcode' AND name = 'nightly' RETURNING name" >/dev/null

say "Waiting for the scheduler to notice (up to 30 s)"
deadline=$((SECONDS + 30))
until [[ "$(cron_runs_since | jq length)" -ge 1 ]]; do
  ((SECONDS < deadline)) || fail "no cron run appeared in 30 s"
  sleep 1
done
run_id=$(cron_runs_since | jq -r 'sort_by(.created_at)[0].run_id')
echo "    run $run_id"
expect "it was started by cron" "$(run_detail "$run_id" | jq -r .trigger)" cron

say "Checking three missed nights made one run, a few seconds later"
sleep 5
expect "catch-up runs" "$(cron_runs_since | jq length)" 1
expect "the next fire time is in the future" \
  "$(psql_value "SELECT next_fire_at > now() FROM schedules
                 WHERE workflow_name = 'video_transcode' AND name = 'nightly'")" t
run=$(wait_for_state "$run_id" succeeded 180)
# The nodes in between depend on the latest version: demo 12 adds verify.
expect "the first and last nodes" "$(jq -r '"\(.steps[0].node) \(.steps[-1].node)"' <<<"$run")" \
  "split publish"

say "Cron passed"
