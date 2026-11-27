# modules/dispatch

Moves runs from `queued` to a pool's queue: the concurrency limits, admitting a run, and
publishing it to the queue its workers consume. Postgres decides; the queue only wakes a worker.

For now it holds the router. `PoolRouter` (`services/pool_router.py`, protocol `Router` in
`protocols/router_protocol.py`) answers `queue_for(pool)` with `runs.<pool>`, through
`core.broker.queue_for_pool`, the same name `declare_topology` declares, so a run is never
published to a queue nobody declared. It also holds the advisory locks: `PostgresLockRepository` (`repositories/lock_repository.py`,
protocol `LockRepository`) takes `pg_advisory_xact_lock(hashtextextended(key, 0))` per key, in
sorted order so two writers never deadlock, and Postgres lets go at commit or rollback.
`DispatchUnitOfWork` is `RunsUnitOfWork` plus `locks`; it extends the runs module's protocol
because admitting and dispatching hand their unit of work to the transitioner. `DispatchError`
is the base of the module's errors. The limit rules, `LimitGate`, `AdmitRuns`, `DispatchRuns`
and `RepublishDispatched` join this module in later changes.

| Name | What it is |
| --- | --- |
| `Router` | the protocol, in `protocols/` |
| `PoolRouter` | the router, in `services/` |
| `LockRepository`, `DispatchUnitOfWork`, `DispatchUnitOfWorkFactory` | protocols, in `protocols/` |
| `DispatchError` | the base error, in `errors/` |

All are importable from `modules.dispatch`, which loads no heavy library. `PostgresLockRepository`
is imported by its file path.

Extending it: a different way to pick a queue (one per tenant, say) is a new class behind
`Router`, passed in where `PoolRouter` was, with a queue declared for each name it can return.
