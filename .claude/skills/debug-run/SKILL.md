---
name: debug-run
description: Find out what happened to one run, from its run ID to its state, history, failing node, error, logs and queue, and decide whether to replay, cancel or approve it. Use when a run is stuck, failed or behaving oddly.
argument-hint: <run_id>
---

# Debug a run

Postgres holds everything about a run, and `GET /runs/{id}` returns all of it, so start there and
go to the logs only for what the run detail cannot say.

1. **Read the run.**

   ```bash
   curl -s localhost:8000/runs/<run_id> | jq '{state, available_actions, error, pool,
     current_nodes, progress, node_attempts, retry_at, worker_id}'
   ```

   - `state` is one of the run machine's states (`docs/state-machines.md`).
   - `error` has `type`, `message`, `permanent`, `node` and the `traceback`.
   - `current_nodes` and `progress` say where a running run has got to.
   - `node_attempts` and `retry_at` say how many tries a node has used and when the next is.
2. **Read the timeline.** Every event fired on the run is in `history`, and every finished node
   in `steps`:

   ```bash
   curl -s localhost:8000/runs/<run_id> | jq -r '.history[] | "\(.at) \(.event) \(.from_state)->\(.to_state) \(.detail)"'
   curl -s localhost:8000/runs/<run_id> | jq -r '.steps[] | "\(.node) #\(.attempt) \(.outcome) \(.pool) \(.worker_id) \(.error.type // "")"'
   ```

   A `schedule_retry` with `detail.error == "worker_lost"` means the worker died or froze; a
   `hand_off` is a move to another pool; a run with no `claim` after its last `dispatch` was
   never picked up.
3. **Read the logs for the run.** Each line is JSON with `run_id`, `node`, `attempt`,
   `segment` and `trace_id`:

   ```bash
   docker compose logs --no-log-prefix worker-1c0.5m worker-2c2m scheduler api \
     | grep <run_id> | jq -c '{timestamp, event, node, attempt, segment, error}'
   ```

   Or open Grafana on http://localhost:3000: search Loki for the run ID, or open the trace by
   its `trace_id` in Tempo to see the API request and every segment in one trace.
4. **Check the queue** if the run sits in `dispatched`. The RabbitMQ UI on
   http://localhost:15672 (guest/guest) shows each `runs.<pool>` queue's depth and consumers.
   No consumers means that pool's workers are down (`make ps`); a message the workers keep
   crashing on ends up in `runs.dead`. The scheduler republishes a run left `dispatched` for
   over 30 s on an empty queue.
5. **Match the state to the cause.**

   | State | Usual cause | Look at |
   |---|---|---|
   | `queued` | the workflow's run limit, per workflow or per tenant | other runs in progress: `GET /runs?workflow=<w>&tenant_id=<t>` |
   | `ready` | a node limit (`concurrency` in the YAML) | which run holds the node: `current_nodes` of the others |
   | `dispatched` | no worker for the pool, or all busy | step 4 |
   | `running`, no progress | a long node, or a dead worker (recovered within 30 s as `worker_lost`) | `step_started_at`, `worker_id`, `make ps` |
   | `retry_wait` | a node failed and will retry at `retry_at` | `error` |
   | `failed` | a permanent error or attempts used up | `error`, `GET /dead-letters` |
   | `awaiting_approval` | waiting for a human | `approval_request.payload` |

6. **Act, using `available_actions`**, which lists exactly what the run allows now:
   - `replay` (only from `failed`): fix the cause first (deploy the fix, heal the external
     service), then `curl -s -X POST localhost:8000/runs/<run_id>/replay`. It resumes at the
     failed node with its checkpoints, on the run's own version. A
     `workflow_version_not_available` error means the workers no longer carry that version.
   - `approve` or `reject` (from `awaiting_approval`):
     `curl -s -X POST localhost:8000/runs/<run_id>/approval -H 'Content-Type: application/json' -d '{"decision": "approve", "decided_by": "<you>"}'`.
   - `cancel` (any unfinished state): `curl -s -X POST localhost:8000/runs/<run_id>/cancel`.
     A running node is stopped within a heartbeat plus the cancel grace.
   An action the run does not allow answers 409 with the state and the allowed actions.

## Done when

You can say which node the run is at or failed in, why, and which of replay, cancel, approve,
reject or waiting applies; and, after acting, the run reaches the state you expected.
