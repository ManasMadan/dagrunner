# core

The shared kernel. Everything here is something every feature module leans on, and none of it
knows what a run, a workflow or a worker is. A module under `modules/` may import from `core`;
`core` never imports a module or an app.

- `config/`: `Settings`, read once per process from the environment and `.env`.
- `logging/`: JSON logs to stdout with `setup_logger`, `bind_context` and `configure_logging`.
- `clock.py`: `Clock` and `SystemClock`, so every timestamp comes from something a test can
  replace.
- `errors/`: `BaseError`, the base of every error in the repo, and `InvalidEntity`.
- `types/`: the ID types (`RunId`, `TenantId`, `new_run_id`) and the JSON types (`JsonValue`,
  `JsonObject`).

- `broker/`: how a run reaches a worker. The run message, the `Producer` and `Consumer`
  protocols, the queue names, and the RabbitMQ adapters behind them.
- `database/`: the engine, the declarative base, the shared JSON codecs and the transaction
  (`UnitOfWork`, `SqlUnitOfWork`). The tables themselves belong to the modules.

- `process/`: `ShutdownFlag` and the SIGTERM handler that sets it, and `HealthFile`, which a
  process without an HTTP port touches for its container's health check.

A `core` package uses the same role
folder names a module does where it needs one (`errors/`, `protocols/`, `dto/`) and keeps its
adapters as flat files, because it is infrastructure rather than a feature.
