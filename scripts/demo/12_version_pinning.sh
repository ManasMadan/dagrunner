#!/usr/bin/env bash
# Extra scenario: version pinning. A run on version 1 of video_transcode is in progress when
# version 2, which adds a verify node, is loaded. The old run finishes on version 1 without
# verify; a new submit gets version 2 and runs verify. Loading version 2 is one-way: it stays
# the latest, which is why the other video demos name version 1.
# shellcheck source=scripts/demo/lib.sh
source "$(dirname "$0")/lib.sh"

tenant=$(new_tenant demo-12)

say "Submitting a video on version 1"
old_id=$(submit "$(video_body "$tenant" 40 1000000 1)")
echo "    run $old_id"

say "Loading version 2 with the setup command"
docker compose run --rm --no-deps setup \
  python -m apps.setup.main --also workflows/next/video_transcode.yaml >/dev/null 2>&1
latest=$(curl -fsS "$API/workflows" | jq '.[] | select(.name == "video_transcode") | .latest')
expect "the latest version" "$latest" 2
state=$(run_detail "$old_id" | jq -r .state)
expect "the old run is still in progress" "$([[ "$state" != succeeded ]] && echo yes || echo no)" yes

old=$(wait_for_state "$old_id" succeeded 180)
expect "the old run's version" "$(jq .version <<<"$old")" 1
expect "the old run's nodes" "$(nodes "$old")" "split transcode publish"

say "Submitting a new video without naming a version"
new_id=$(submit "$(video_body "$tenant" 4 1000000 0)")
new=$(wait_for_state "$new_id" succeeded 180)
expect "the new run's version" "$(jq .version <<<"$new")" 2
expect "the new run's nodes" "$(nodes "$new")" "split transcode verify publish"

say "Version pinning passed"
