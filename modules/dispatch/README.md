# modules/dispatch

Moves runs from `queued` to a pool's queue: the concurrency limits, admitting a run, and
publishing it to the queue its workers consume. Postgres decides; the queue only wakes a worker.

There are four limits (spec section 13), each a small class behind `LimitRule`
(`protocols/limit_rule_protocol.py`) that answers `demand(run, snapshot)` with a `LimitDemand`
(the advisory lock key, the limit, and what to count) or `None` when it does not apply:

| Rule | Counts | Key |
| --- | --- | --- |
| `WorkflowLimit` | the workflow's runs in progress | `wf:<name>` |
| `WorkflowTenantLimit` | the same, for the run's tenant | `wf:<name>:tenant:<id>` |
| `NodeLimit` | runs holding the node's slot | `node:<name>:<node>` |
| `NodeTenantLimit` | the same, for the run's tenant | `node:<name>:<node>:tenant:<id>` |

A tenant limit is that tenant's override when there is one, else the default. A node limit
applies only to a segment that is exactly that one node. The values come from the run's pinned
version, while the counts go by workflow name, so a new version cannot get around a limit.

`LimitGate` (`services/limit_gate.py`) collects a run's demands, takes their advisory locks in
sorted order through `locks.acquire`, then counts and returns the first limit that is full. The
locks last until the transaction ends, so two writers checking one limit take turns. `demands`
gives the limits that apply without touching the database.
`dispatch_module.py` holds the two rule lists, `ADMIT_RULES` (the workflow limits) and
`DISPATCH_RULES` (the node limits), and builds the two operations, each on its own gate.

Both operations read their candidates a page at a time, oldest first, paging on
(`created_at`, `id`) so a page full of runs that cannot move never hides the runs behind it.
Each candidate then gets a transaction of its own: the gate, the event, the commit. No
transaction holds more than one run's keys, so two passes cannot deadlock on the advisory locks,
and the guarded update makes a run that moved since it was read count as not moved. A candidate
that raises is logged with its run ID and passed over, its transaction rolled back, so one broken
run at the head of the line cannot hold back every run behind it.

`AdmitRuns` (`services/admit_runs_service.py`) fires `admit` on each queued run that fits,
setting the pool of the nodes its segment starts at. Those are set before admission: the entry
nodes when the run is created, the node it failed at when it is replayed. It reads the run again
under its row lock before deciding the pool, since a run can be admitted, fail and be replayed
at other nodes after the page read it. A run blocked by its
tenant's limit is passed over. Once a limit on every tenant is found full, the runs behind it
that the same key covers at a value no higher are passed over without a transaction; a run
pinned to a version with a higher limit is still checked. When every workflow is done it calls
`dispatch`. `DispatchRuns` (`services/dispatch_runs_service.py`) reads each candidate again under
its row lock, because the state guard alone would pass a run that was dispatched, handed off and
made `ready` again at other nodes since the page read it; the fresh copy decides the node limit
and the queue. It passes over a ready run whose node limit is full, fires `dispatch` on the rest, and publishes each right after its commit to
`router.queue_for(run.pool)` with the run's traceparent. A `PublishFailed` is logged and the loop
goes on; the run stays `dispatched` and the republish job sends it again. Both return how many
runs moved. A run whose snapshot is missing, or a ready run with no pool, is a broken row: both
operations log it and pass over it rather than let it hold back the runs behind it, so it is
logged again on every pass until someone fixes it.

`PoolRouter` (`services/pool_router.py`, protocol `Router`) answers `queue_for(pool)` with
`runs.<pool>`, through `core.broker.queue_for_pool`, the same name `declare_topology` declares.
`PostgresLockRepository` (`repositories/lock_repository.py`, protocol `LockRepository`) takes
`pg_advisory_xact_lock(hashtextextended(key, 0))` per key, in sorted order, and Postgres lets
go at commit or rollback. `DispatchUnitOfWork` is `RunsUnitOfWork` plus `locks`; it extends the
runs module's protocol because admitting and dispatching hand their unit of work to the
transitioner. `DispatchError` is the base of the module's errors.

`RepublishDispatched` (`services/republish_dispatched_service.py`) covers a publish that failed
after its dispatch was committed. For each pool whose queue is empty, it publishes again every
run that has been `dispatched` for longer than `republish_after_s`. A duplicate is harmless,
since the claim is guarded. It reads the runs in a short transaction and publishes after it, so
no row stays locked over a publish. A pool whose depth cannot be read, or a publish that fails,
is logged and passed over, and the next round tries again. Republishing leaves `dispatched_at`
as it was, so a message a worker holds unacknowledged gets a copy every round; the claim drops
the extras. Three scheduler jobs live here: `RepublishJob` (every 15 s),
`BackupAdmitDispatchJob` (every second), which admits every workflow's queued runs and then
dispatches the ready ones, so a wake-up lost between a commit and the call after it is made
good, and `DeadLetterJob` (every 5 s). That one drains `runs.dead` through a
`DeadLetterConsumer`: each message is logged as `run_dead_lettered` with the run's state in
Postgres (none for a body that was never a run message), counted and acked. It changes no run;
a run still `dispatched` is published again by the republish job. Its consumer is opened on
first use and dropped after any failure, so a broker that comes back is picked up again. The
jobs take the operations as plain calls and match the `Job` protocol of `modules/schedules` by
shape.

| Name | What it is |
| --- | --- |
| `LimitDemand` | the DTO, in `dto/` |
| `LimitRule`, `Router`, `LockRepository`, `DispatchUnitOfWork`, `DispatchUnitOfWorkFactory` | protocols, in `protocols/` |
| `WorkflowLimit`, `WorkflowTenantLimit`, `NodeLimit`, `NodeTenantLimit` | the limit rules, in `services/` |
| `LimitGate`, `AdmitRuns`, `DispatchRuns`, `PoolRouter` | in `services/` |
| `RepublishDispatched`, `RepublishJob`, `BackupAdmitDispatchJob`, `DeadLetterJob` | the republish operation and the three scheduler jobs, in `services/` |
| `DispatchError` | the base error, in `errors/` |

All are importable from `modules.dispatch`, which loads no heavy library, and the operations
are built through `dispatch_module.py`. `PostgresLockRepository` is imported by its file path.

Extending it: a new kind of limit is a new class behind `LimitRule`, added to `ADMIT_RULES` or
`DISPATCH_RULES`. A different way to pick a queue (one per tenant, say) is a new class behind
`Router`, passed in where `PoolRouter` was, with a queue declared for each name it can return.
