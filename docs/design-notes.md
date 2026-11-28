# Design notes

These are the reliability decisions behind dagrunner, with the reasons I made them. The full
design is in `docs/design/2026-11-27-dagrunner-design.md`; the run machine is in
`docs/state-machines.md`; the processes and the life of a run are in `docs/architecture.md`.

## Why these pieces

- **RabbitMQ for the queue.** Postgres decides everything, so a queue table with `SKIP LOCKED`
  would also work at this scale, and it is one moving part fewer. I took RabbitMQ for push
  delivery (idle workers send no queries and a run starts the moment a worker is free), one
  queue per pool as the routing, `prefetch_count=1` as the one-run-per-worker rule, and the
  delivery limit with `runs.dead` as the bound on a message that crashes a worker. What it costs
  is a second store and the gap between a commit and a publish, which the republish job closes.
  The spec's section 4 has the longer version.
- **FastAPI for the API.** Request bodies are pydantic models, so every input is parsed at the
  edge, and the OpenAPI document comes from the same models, which is what the fuzz test drives.
  Endpoints are sync, like the rest of the code; an async framework would buy nothing when every
  handler is a short database transaction. Flask would need validation and the schema written
  separately; Django brings an ORM and an admin I would not use.
- **Postgres for state.** Runs, steps, approvals, history, schedules and LangGraph's checkpoints
  live in one database, so a state change and its history row commit together, advisory locks
  serialise the limit checks, and JSONB holds inputs and results without a second store.
  LangGraph ships a Postgres checkpointer, so the checkpoints need no adapter of mine. SQLite
  cannot take writes from many processes at once, and Redis has no transactions across tables.

## Queue semantics

Delivery is at least once, and I made every consumer safe to receive a message twice rather than
trying to make RabbitMQ deliver exactly once.

- **A message carries only the run ID.** Postgres holds everything else, so a message can never
  carry data that has gone stale while it sat in the queue.
- **Publishing comes after the commit.** Whoever makes a run ready (`AdmitRuns`, `DispatchRuns`,
  `CompleteSegment`, `DecideApproval`, and `ReplayRun` through admission) commits the `dispatch` event first and
  publishes with publisher confirms afterwards. Publishing inside the transaction would let a
  worker receive a run whose state is not committed yet.
- **Lost wake-ups are covered by the scheduler.** If a process dies after committing an outcome
  but before dispatching, the backup admit-and-dispatch job (every second) picks the run up. If
  it dies after committing a dispatch but before publishing, the republish job (every 15 s)
  republishes runs that have been `dispatched` for more than 30 s on a pool whose queue is empty.
- **Duplicates lose the claim.** A worker's first act is `ClaimRun`, a guarded update from
  `dispatched` to `running`. A second copy of the message, a copy redelivered after its
  connection dropped, or a message for a run that has since moved to another pool finds the run
  in some other state, changes nothing, and is acknowledged and dropped.
- **Acknowledgement comes last.** The worker acks only after the segment's outcome is in
  Postgres, so a worker that dies mid-segment leaves the message to be redelivered (and then
  dropped as stale, since the run is still `running`; the dead-worker check is what recovers it).
- **Poison messages are bounded.** The quorum queues have a delivery limit of 5. A message that
  crashes a worker before it can claim the run five times goes to `runs.dead`. A run that crashes
  its worker after the claim is bounded differently: the crash uses up an attempt of the node that
  was running, so it ends `failed` after the node's `max_attempts`.
- **One run per worker process,** with `prefetch_count=1`. Throughput comes from replicas. A
  worker holds its message for the whole segment, which is why RabbitMQ's consumer timeout is set
  per queue (`CONSUMER_TIMEOUT_S`, a day by default) and must be longer than the longest segment.

## Checkpointing

I use LangGraph's Postgres checkpointer as the only store of a graph's progress, at two levels.

- **After every node.** The child streams the graph with `durability="sync"`, so the checkpoint
  of a step is written before the next step starts. A retry, a replay or a resume after approval
  starts from the latest checkpoint, and nodes that finished are not run again.
- **Inside a node, with LangGraph tasks.** Work that must not repeat (each LLM call, the send,
  each video chunk) is a `@task`. When a node runs again, a task that already finished returns its
  saved result instead of running. That is what demo 8 shows: a transcode killed at chunk 7
  resumes at chunk 7, not chunk 1.
- **Tasks are at least once, and this is a fact of LangGraph, not a choice.** LangGraph writes a
  task's result from a background thread a moment after the task returns. A crash in that moment
  runs the task again. Everything is saved by the end of the node, so the window is one task wide
  and a few milliseconds long. I did not add a second store to close it, since any side effect
  in a task needs an idempotency key anyway (below); the README lists it as a limitation.
- **Where a segment stops.** Before starting, the child works out the nodes it must stop before
  (every node of another pool, every node with its own limit, except the ones it is starting at)
  and passes them as LangGraph's run-time `interrupt_before`. LangGraph documents that setting
  for stepping through a graph, so I pinned its behaviour with contract tests before building on
  it, and a LangGraph upgrade has to pass them.
- **Who records what.** The child only runs the graph and writes a report file; the worker parent
  turns the report into an event. A broken workflow module cannot crash the worker loop, and
  killing the child can never leave half a state change behind.
- **Zombies change nothing.** Every write from a worker carries the segment number, which rises
  by one at each claim. A worker that was presumed dead and comes back writes with an old
  number, and its writes match no row.
- **The final state is the result,** capped at 256 KB. A graph with more to keep writes it where
  it belongs and keeps a reference in its state.

## Concurrency and limits

There are four optional limits, each a small rule class behind the `LimitRule` protocol:
runs of a workflow, runs of a workflow per tenant, runs holding a node's slot, and the same per
tenant. A tenant can have its own override of a per-tenant default.

- **Counting comes from the run rows.** "In progress" is `ready`, `dispatched`, `running`,
  `retry_wait` or `cancelling`; "holding a node's slot" is `dispatched`, `running` or `cancelling`
  for a segment that starts at that node. There is no counter, so there is nothing to leak when a
  worker dies.
- **Advisory locks make the count and the event one decision.** Admit and dispatch take a
  Postgres advisory lock per applicable key, in sorted order so two transactions cannot deadlock,
  count, compare and fire the event in the same transaction.
- **Over a limit means waiting, never rejection.** A run waits in `queued` for a workflow limit
  and in `ready` for a node limit, first come first served per limit. A run blocked by its own
  tenant's limit does not block another tenant's run behind it.
- **A limited node runs alone.** A node with its own limit is always its own segment, so its slot
  is held for exactly that node and checked in one place, dispatch. Demo 11 shows the effect: the
  second video run sits in `ready` until the first has left `transcode`.
- **Limits count across versions** by workflow name, since a limit protects a shared resource and
  loading version 2 must not double it.
- **A run waiting for approval holds no slot,** so a human taking a day does not block anyone. The
  cost is that a run resuming after approval can briefly push a workflow over its run limit.

## Idempotency

There are two separate guarantees, and one window I cannot close.

- **Submit.** An optional `Idempotency-Key` header is unique per tenant, enforced by a unique
  index on (`tenant_id`, `idempotency_key`). The run stores a hash of the request. A repeat with
  the same body returns the first run with `200` and `Idempotent-Replayed: true`; the same key
  with a different body is refused with `422`, because silently returning a run for a different
  request would hide a caller's bug. Two first submits racing each other are settled by the
  unique index. Keys do not expire.
- **The external send.** Triage's `send` node posts with `Idempotency-Key: {run_id}:send`, the
  same on every attempt, inside a task. The external service remembers keys and answers a repeat
  with the first answer, so a crash after the service accepted the call and before the task's
  result was saved still gives one delivery (demo 6, first half).
- **The remaining window.** If the receiver does not dedupe, that same crash gives two
  deliveries (demo 6, second half). No bookkeeping on my side can close it: whatever I record, a
  crash can fall between the receiver acting and my record being written. Exactly-once delivery
  to someone else's system holds only when that system dedupes on the key. The same applies to a
  worker frozen longer than the heartbeat timeout: it can finish its node while its replacement
  runs the same node, and the segment number keeps the platform's state right while the node's
  side effect relies on its key.

## Errors and retries

- A node fails permanently on `PermanentError`, a validation error, an HTTP 4xx other than 408
  and 429, or out of memory. Everything else retries. The classifier runs in the child, where the
  exception object exists.
- The delay is `min(max_delay, initial_delay × backoff_factor^(attempt−1))`, times a random factor
  between 0.5 and 1 so that runs failing together do not retry together. Attempts count per node
  and reset when the node succeeds or the run is replayed.
- The wait happens in Postgres (`retry_wait` with a `retry_at`), not in a sleeping worker, so it
  survives a crash, holds no worker and shows in the API.
- A failed run is listed by `GET /failed-runs`, which reads Postgres, not the broker's
  `runs.dead` queue. `POST /runs/{id}/replay` resumes it
  at the failed node with its checkpoints intact, since replay exists to continue after something
  outside the run was fixed. It goes back to `queued` and through admission, so a burst of replays
  waits under the workflow's run limits instead of pushing past them.
- The stored error includes its traceback, and `GET /runs/{id}` returns it. I did that on purpose:
  the person debugging a failed run is the person calling this API, and there is no auth layer
  whose callers it would need hiding from.

## The helpdesk: approval inside the tool

The helpdesk workflow loops until the admin closes a ticket. Each turn the LLM reads the thread
and either drafts a reply or calls a tool. A refund or a password reset changes something outside
the helpdesk, so I put the human approval inside the tool call, not in the LLM's choices or the
graph's routing: the only executor for those tools calls `request_approval` with the exact call
(tool and arguments) right before the side effect, and runs it only on an explicit approve. A
prompt injection in a ticket can make the LLM call `issue_refund`, but it cannot get past that
pause. The approved call runs as a task with a per-turn idempotency key, so a crash after the
refund still gives one refund. The reply is a second step, drafted from what actually happened,
and the LLM never closes a ticket on its own; it can only suggest it.

## Limitations

The README lists every known limitation. The ones that follow from the choices above:

- Recovery from a dead worker takes about 30 s (the heartbeat timeout), and a cancel reaches a
  running node within one heartbeat (5 s) plus the cancel grace.
- Tasks inside a node are at least once; side effects rely on their idempotency key.
- Exactly-once delivery to an external system needs that system to dedupe on the key.
- Nodes in the same LangGraph step must share a pool, and a limited node runs alone in its step.
- Moving between pools costs a queue hop and a new segment per hand-off. The segment is forked
  from a warm segment server, so it skips the 3 s of imports a fresh Python paid, but its own
  set-up (the database, the checkpointer, the managers) still takes a few hundred milliseconds.
- Only one scheduler instance is tested, though every job uses `FOR UPDATE SKIP LOCKED` and
  guarded updates so a second would not corrupt anything.
- LangGraph's checkpoint tables are never pruned.
