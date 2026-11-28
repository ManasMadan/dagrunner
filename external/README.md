# external

A stand-in for someone else's system. The ticket_triage workflow's `send` node posts its reply here,
and the failure demos use its switches to make the call slow, make it fail, or make the service
forget to dedupe.

It keeps what it receives in its own SQLite file, through a small SQLAlchemy model and repository
of its own, and never in dagrunner's Postgres. The idempotency design is about a boundary between
us and a system we do not own, and sharing our database would blur it. Its declarative base is its
own too, so its table never reaches our migrations. The file outlives the process, so a key seen
before a restart is still recognised after it. It uses `core` (the clock, logging, the settings
loader and `BaseError`) and never `modules`, and keeps its own JSON types.

## Endpoints

| Endpoint | What it does |
| --- | --- |
| `POST /deliveries` | Needs an `Idempotency-Key` header and a JSON object body. A new key is stored and answered `201 {delivery_id, key, received_at}`. A key seen before is not stored again, and gets the first answer with `200`. A missing or empty key is `422`. |
| `GET /deliveries` | Lists every stored delivery, with its body, in the order it arrived. |
| `POST /admin/faults` | Changes the fault switches given and returns all of them. |
| `GET /healthz` | `{"status": "ok"}`. |

## Fault switches

`POST /admin/faults` takes any of these; a switch left out keeps its value.

| Switch | Default | Effect |
| --- | --- | --- |
| `fail_next` | 0 | Fail the next N deliveries with `status`, storing nothing. |
| `status` | 503 | The status those failures get, 400 to 599. |
| `delay_next` | 0 | Wait `delay_s` before handling each of the next N deliveries, so a caller can time out. The delivery is still handled after the wait. |
| `delay_s` | 0 | How long each delay lasts, in seconds. |
| `dedupe` | true | With `false`, every delivery is stored and answered `201`, even when its key was seen. This is the receiver that shows the window of §15: a crash after the call is accepted then leaves two deliveries. |

A delayed call that is also due to fail waits first, then fails. The switches live in memory, so a
restart resets them; the stored deliveries stay.

## Concurrency

Two calls with the same key can arrive together. `open_store` turns off sqlite3's own BEGIN and
has the engine's `begin` event issue `BEGIN IMMEDIATE`, so every transaction takes SQLite's write
lock before it reads. `DeliveryRepository.save` looks the key up and inserts in one such
transaction, so only one of the calls inserts and the others get the first delivery back. Each
call opens its own session, since requests run on several threads, and a 30 s busy timeout lets
a waiting writer queue instead of failing. The key column has no unique constraint, because with
dedupe off the service must store every repeat.

## Running it

`python -m external` serves on `EXTERNAL_HOST:EXTERNAL_PORT` (default `127.0.0.1:8001`) and keeps
its file at `EXTERNAL_DB_PATH`. These come from `ExternalSettings`, read from the environment and
`.env` like the platform's own settings. A file left by an older version has no `seq` column and
cannot be read; delete it and the service creates a fresh one.

| Name | What it is |
| --- | --- |
| `create_app(store, clock, sleep)`, `open_store(path)` | the app and the store over a file, in `external_module.py`; the clock and sleep are passed in so tests control time |
| `StoredDelivery`, `Faults` | the stored delivery and the switches, in `dto/` |
| `DeliveryModel`, `ExternalBase` | the table and its own declarative base, in `models/` |
| `DeliveryRepository` | the store, in `repositories/` |
| `FaultBoard`, `ReceiveDelivery` | the switches and the operation that takes a delivery, in `services/` |
| `deliveries_router`, `faults_router` | the routes, in `routers/` |
| `DeliveryAnswer`, `DeliveryRecord`, `FaultSwitches`, `FaultsAnswer`, `ExternalSettings` | what crosses HTTP, and the settings, in `schemas/` |
| `Deliveries`, `FaultSwitchboard`, `DeliveryReceiver` | the protocols, in `protocols/` |
| `ExternalError`, `FailedOnPurpose` | the base error and the one a faulted delivery raises, in `errors/` |

`external` itself re-exports the DTOs, protocols, errors and settings only, so importing it loads
neither FastAPI nor SQLAlchemy.

Extending it: a different place to keep deliveries is a new class behind `Deliveries`, passed to
`create_app` in place of the SQLite store; a new endpoint is a new router included there.
