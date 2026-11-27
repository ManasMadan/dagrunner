---
paths:
  - "core/database/**"
  - "modules/*/models/**"
  - "modules/*/repositories/**"
  - "migrations/**"
---

# Database

- Each table's model lives in the module that owns it (`modules/runs/models/run_model.py`);
  `core/database` holds only the engine, the declarative base, the JSON codecs and the
  transaction.
- Repositories return DTOs: frozen dataclasses, never ORM objects. A repository maps a
  model to a DTO. Callers go through their module's unit of work protocol and the
  repository protocols in its `protocols/` folder.
- Every state change is a guarded update (`WHERE state = <expected>`, and `AND segment =
  <n>` for a worker's writes). Check the row count; zero rows means another writer won.
- Selects that pick work use `FOR UPDATE SKIP LOCKED`, so a second scheduler or worker
  never blocks or double-claims.
- Limits take Postgres advisory locks per key, in sorted order, inside the transaction
  that admits or dispatches.
- A schema change is a new Alembic migration in `migrations/versions/`. A migration git
  already tracks counts as applied and is never edited; the edit guard refuses it.
- Every JSON column has a codec that parses it into a typed value on the way out.
- Timestamps are `timestamptz`; IDs are UUIDv7.
