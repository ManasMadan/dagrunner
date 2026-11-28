# core/database

The pieces of Postgres access that no feature owns: the engine, the declarative base, the
shared JSON codecs and the transaction. Each table's model, repository and repository protocol
live in the module that owns the table (`modules/runs`, `modules/workflows`), and the advisory
locks live in `modules/dispatch`.

`core.database` itself exports `UnitOfWork` and `DatabaseError` only, so code that takes a
unit of work never loads SQLAlchemy. Everything else is imported by its file path.

- `engine.py`: `create_engine_for(url)` builds an engine on psycopg 3 from a URL with or
  without a driver name. Every connection runs with `timezone=UTC`, so timestamps come back in
  UTC whatever the server or database is set to. The pool pings a connection before handing it
  out, so one that died with a Postgres restart is replaced rather than failing a request.
  `statement_timeout_s` and `lock_timeout_s` bound each statement; the platform and the segment
  process pass `DB_STATEMENT_TIMEOUT_S` and `DB_LOCK_TIMEOUT_S`, while migrations and tests pass
  neither, so a long migration is never cut short. LangGraph's checkpointer opens its own psycopg
  connection and is not limited either. A statement that times out raises like any other
  database error: a scheduler job logs it and tries again on its next tick, a worker logs a failed
  heartbeat and tries again (and rejects the message if the claim or the recorded outcome
  fails), and the API answers 500.
- `base_model.py`: `Base`, whose naming convention fixes every constraint and index name, so
  the migration, the models and the code that reads a constraint name from an error agree;
  `one_of` for a check constraint over an enum's values; `is_ours`, which keeps Alembic away
  from LangGraph's checkpoint tables.
- `json_codec.py`: the pydantic adapters for plain JSON (`JSON`, `JSON_OBJECT`,
  `OPTIONAL_JSON_OBJECT`) and `dump`, which turns a typed value into what a JSONB column holds.
  A module's own codecs sit beside its repositories.
- `unit_of_work.py`: `SqlUnitOfWork`, which owns one session. Leaving its `with` block closes
  the session, which rolls back whatever was not committed, so an exception never leaves half a
  change behind.
- `protocols/unit_of_work_protocol.py`: `UnitOfWork`, a context manager with `commit()`.

## The unit of work

```python
with uow_factory() as uow:
    run = uow.runs.get(run_id, for_update=True)
    ...
    uow.commit()
```

Each module declares the repositories it reads in its own protocol on top of `UnitOfWork`:
`WorkflowsUnitOfWork` (`workflows`, `schedules`), `RunsUnitOfWork` (`runs`, `steps`,
`approvals`, `history`, `workflows`) and `DispatchUnitOfWork`, which adds `locks` to
`RunsUnitOfWork`. `apps/postgres_unit_of_work.py` holds `PostgresUnitOfWork`, which carries all
seven repositories on one session and so satisfies every one of them, and `make_uow_factory`.

## The schema

Six tables, created by `migrations/versions/0001_initial.py`. LangGraph's checkpoint tables sit
in the same database but are made by its own `setup()`, and Alembic leaves them alone.
`migrations/env.py` imports every module's model files, since a table is on `Base.metadata`
only once its model is imported; a test checks it names every one.

The database refuses what the code should never write: a run's state, a history row's event and
states, a step's outcome and an approval's decision are each checked against their fixed set,
and a `cron` run must name its schedule entry and tick while an `api` run names neither.

Extending it: a schema change is a new migration (an applied migration is never edited), and a
new table's model goes in the `models/` folder of the module that owns it, with one import line
in `migrations/env.py`.

## Tests

The tests run against a real Postgres. The `db_url` fixture clones a fresh database for each
test from a template that was migrated once and also holds LangGraph's checkpoint tables, so
each test starts empty and the clone takes milliseconds.
