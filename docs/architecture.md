# Architecture

dagrunner is a handful of processes around two stores. Postgres is the source of truth for every
run, and RabbitMQ only carries "continue this run" messages to the pool that should pick it up.
Each process is one `apps/<process>/main.py`, and every service in Compose runs the same image
with a different command.

```
            ┌────────┐      ┌───────────────────────────────┐
 client ───▶│  api   │─────▶│           Postgres            │
            └───┬────┘      │ runs, run steps, approvals,   │
                │           │ schedules, history, snapshots,│
                │ publish   │ LangGraph checkpoints         │
                ▼           └───────────────▲───────────────┘
            ┌──────────┐                    │
            │ RabbitMQ │   runs.1c0.5m ──▶ worker ×2 ───────┤
            │          │   runs.2c2m ────▶ worker ×1 ───────┤
            └────▲─────┘                    │               │
                 │ publish (backup)         │               ▼
            ┌────┴──────┐                   │         ┌──────────┐
            │ scheduler │───────────────────┘         │ external │
            └───────────┘                             └──────────┘
```

| Service | What it does |
|---|---|
| `postgres` | The source of truth, on a named volume. My six tables plus LangGraph's checkpoint tables. |
| `rabbitmq` | One quorum queue per pool (`runs.1c0.5m`, `runs.2c2m`) and the dead-letter queue `runs.dead`. Management UI on port 15672. |
| `setup` | Runs once and exits: Alembic migrations, LangGraph's checkpoint tables, registering the workflows and their schedules, declaring the queues. |
| `api` | The HTTP endpoints on port 8000 (`/docs` has an example for each). |
| `scheduler` | The timed jobs: backup admit and dispatch (1 s), due retries (1 s), the dead-worker check (5 s), cron (5 s), republishing lost messages (15 s), draining the dead-letter queue (5 s). |
| `worker-1c0.5m` ×2, `worker-2c2m` ×1 | Consume their pool's queue one run at a time and drive the graph in a child process. A pool is named by cores and memory in GB. |
| `external` | The simulated external service on port 8001, with fault switches and key-based dedupe. |
| `lgtm` | Grafana, Loki, Tempo and Prometheus in one container; Grafana on port 3000. |
| `helpdesk` | The helpdesk demo app on port 8002: customer pages and the admin console. Every ticket is one run of the `helpdesk` workflow; the app submits it, reads it, decides its pauses and takes its replies on `POST /deliveries`. |

## The rule everything follows

The database decides and the broker only delivers. A message is `{"run_id": "..."}` and nothing
else. Every state change is an event fired on the run machine (`docs/state-machines.md`) and
written as one guarded `UPDATE ... WHERE state = <expected>`, so of two processes racing to change
a run only one wins and the other drops its work. That is why a duplicate message, a late message
or a second scheduler cannot corrupt anything: they all lose the race.

## The life of one run

I follow a high-severity ticket_triage run, since it touches most of the moving parts.

1. **Submit.** `POST /runs` resolves the workflow version (the latest unless one is named),
   checks the `Idempotency-Key` if there is one, inserts the run as `queued` and answers `202`
   with the run ID. Nothing has run yet.
2. **Admit.** Right after the commit, `AdmitRuns` takes the advisory locks of the workflow's run
   limits, counts the runs in progress and fires `admit`: the run is `ready`, with its pool and
   the nodes its first segment starts at (`classify`, on `1c0.5m`).
3. **Dispatch.** `DispatchRuns` checks the node limits of the node the segment starts at, fires
   `dispatch`, commits, and only then publishes the run ID to `runs.1c0.5m` with publisher
   confirms. If the process dies between the commit and the publish, the scheduler's republish
   job sends the message later.
4. **Claim.** A `1c0.5m` worker takes the message and fires `claim`, which bumps the run's
   segment number and records the worker's ID. If the claim changes no row, the message was
   stale or a duplicate, and the worker acknowledges and drops it.
5. **Run a segment.** The worker asks its segment server, a process it started once that has
   LangGraph and the platform imported already, to fork a child for the segment; the child runs
   `apps.segment.main` in a session of its own, so a fresh Python's 3 s of imports is not paid
   per segment (`SEGMENT_LAUNCHER=subprocess` starts a fresh process instead). The
   child builds the graph registered for the run's workflow and version, compiles it with
   LangGraph's Postgres checkpointer (the thread ID is the run ID) and streams it. LangGraph
   saves a checkpoint after each node, and inside a node every LangGraph task (each LLM call,
   the send, each video chunk) is saved when it finishes. The child records each node's start
   on the run row and appends a `run_steps` row as each finishes. Meanwhile the parent sends a
   heartbeat every 5 s and watches for a cancel, a timeout or its own shutdown.
6. **Pause.** `classify` and `draft` run; the LLM says high severity, so the graph goes to
   `approval`, which calls `request_approval(...)`. That is LangGraph's `interrupt`: the
   checkpoint now holds a pending pause. The child writes a report saying so and exits, and
   the parent fires `pause_for_approval`. The run sits in `awaiting_approval`, holding no
   worker and no run slot, and survives any restart because all of it is in Postgres.
7. **Approve.** `POST /runs/{id}/approval` fires `approve`, which only succeeds from
   `awaiting_approval`, so of two racing decisions exactly one is recorded and the other gets a
   409. The decision is stored on the run as `resume`, and the run is `ready` again.
8. **Next segments.** The run is dispatched again and claimed by any `1c0.5m` worker, whose
   child resumes the graph from the checkpoint with the stored decision: `request_approval`
   returns it and `approval` finishes. `send` has its own node limit, so the child stops before
   it and the parent fires `hand_off`; one more dispatch and claim later, `send` runs as its own
   segment and posts to the external service with `Idempotency-Key: {run_id}:send`.
9. **Finish.** The graph ends, the child reports the final state, and the parent fires
   `succeed` with the final state as the run's `result`. The message is acknowledged only now,
   after the outcome is in Postgres.

A video_transcode run shows the other kind of boundary: `split` runs on `1c0.5m`, then the child
stops before `transcode` because that node belongs to `2c2m`. The parent fires `hand_off`, the run
goes back to `ready` with pool `2c2m`, and a big worker picks it up from the checkpoint. The state
travels in Postgres, never in a message.

If something goes wrong in the middle: a node that raises ends the segment and the parent fires
`schedule_retry` (the run waits in `retry_wait` until its backoff passes) or `fail`. A worker that
is killed stops heartbeating; after 30 s the scheduler's dead-worker check fires `schedule_retry`
with the error `worker_lost`, and the next worker resumes from the checkpoint without redoing the
nodes or tasks already saved. The design notes go through each of these in more detail.

## Where the code is

Feature modules on a shared kernel; each folder has its own README.

- `core/`: what every feature leans on (settings, logging, the clock, the base error, the
  generic state machine, the database transaction, the RabbitMQ client, process signals).
- `modules/`: one folder per feature. `runs` holds the run machine and one service per
  operation (`SubmitRun`, `ClaimRun`, `CompleteSegment`, ...); `dispatch` the limits, admit and
  dispatch; `workers` the worker loop and the segment runner; `schedules` the scheduler; `graph`
  the helpers a node calls; `workflows` registration and snapshots; `retry`, `llm` and
  `telemetry` the rest.
- `apps/`: one entry point per process, wiring only.
- `managers/`: the workflows themselves. Nothing in `core/`, `modules/` or `apps/` imports them;
  only the segment child and `setup` load them, so a workflow that fails to import cannot take
  the API, the scheduler or a worker loop down.
