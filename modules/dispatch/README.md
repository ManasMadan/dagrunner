# modules/dispatch

Moves runs from `queued` to a pool's queue: the concurrency limits, admitting a run, and
publishing it to the queue its workers consume. Postgres decides; the queue only wakes a worker.

For now it holds the router. `PoolRouter` (`services/pool_router.py`, protocol `Router` in
`protocols/router_protocol.py`) answers `queue_for(pool)` with `runs.<pool>`, through
`core.broker.queue_for_pool`, the same name `declare_topology` declares, so a run is never
published to a queue nobody declared. The limit rules, `LimitGate`, `AdmitRuns`, `DispatchRuns`,
the advisory locks and `RepublishDispatched` join this module in later changes.

| Name | What it is |
| --- | --- |
| `Router` | the protocol, in `protocols/` |
| `PoolRouter` | the router, in `services/` |

Both are importable from `modules.dispatch`, which imports only `core` so far.

Extending it: a different way to pick a queue (one per tenant, say) is a new class behind
`Router`, passed in where `PoolRouter` was, with a queue declared for each name it can return.
