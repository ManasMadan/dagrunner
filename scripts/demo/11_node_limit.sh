#!/usr/bin/env bash
# Extra scenario: a node limit. transcode allows one run at a time across every tenant, so of
# two video runs the second waits in `ready` until the first has left transcode, and is only
# then dispatched. The cron run of tenant `demo` competes for the same slot, so the check reads
# only these two runs' own history: the second reached transcode while the first was in it,
# and was dispatched to it only after the first left.
# shellcheck source=scripts/demo/lib.sh
source "$(dirname "$0")/lib.sh"

tenant=$(new_tenant demo-11)

say "Submitting two videos of 15 chunks"
ids=()
for _ in 1 2; do
  ids+=("$(submit "$(video_body "$tenant" 15 1000000)")")
done
echo "    runs ${ids[*]}"

say "Watching for one run waiting in ready for transcode while the other is in it"
deadline=$((SECONDS + 120))
seen=no
while ((SECONDS < deadline)) && [[ "$seen" == no ]]; do
  a=$(run_detail "${ids[0]}")
  b=$(run_detail "${ids[1]}")
  for pair in "$a|$b" "$b|$a"; do
    holder="${pair%%|*}"
    waiter="${pair#*|}"
    if jq -e '.current_nodes | index("transcode")' <<<"$holder" >/dev/null &&
      jq -e '.state == "ready" and .pool == "2c2m"' <<<"$waiter" >/dev/null; then
      seen=yes
    fi
  done
  sleep 1
done
expect "a run held back while the other transcodes" "$seen" yes

runs=()
for run_id in "${ids[@]}"; do
  runs+=("$(wait_for_state "$run_id" succeeded 180)")
done
# The second dispatch of a run is to transcode, the second hand-off is out of transcode.
check=$(jq -s -r '
  def at(event; n): [.history[] | select(.event == event) | .at][n];
  sort_by(at("dispatch"; 1)) as [$first, $second]
  | if ($second | at("dispatch"; 1)) >= ($first | at("hand_off"; 1)) then "after" else "before" end
' <<<"${runs[0]}${runs[1]}")
expect "the second was dispatched to transcode only after the first left it" "$check" after

say "Node limit passed"
