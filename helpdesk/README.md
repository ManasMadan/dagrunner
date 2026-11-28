# helpdesk

A small helpdesk that shows what dagrunner is for. A customer submits a ticket, the `helpdesk`
workflow classifies it, and then either answers it from the FAQ or acknowledges it and drafts a
reply that waits for an admin. Every step of that runs on the platform; this package is only the
product around it: the pages, the tickets and the endpoint the workflow delivers to.

It is shaped like `external/`: its own FastAPI app, its own SQLite file through a small
SQLAlchemy model and repository, its own declarative base, so nothing here reaches dagrunner's
Postgres or migrations. It uses `core` (the clock, logging, the settings loader, the state
machine and `BaseError`) and never `modules`. It talks to dagrunner only over HTTP, from the
server, so the browser never calls the platform and the platform needs no CORS change.

There is no authentication. The customer is whatever name is in the `customer` cookie, and
`/admin` is open to anyone. It is a local demo and nothing more.

## Tickets

A ticket's status is an explicit machine on `core/statemachine` (`machines/ticket_machine.py`).
A ticket is created in `received`, the way a run is created queued, so submitting is not an
event. The PRD's `deliver(resolution)` (`docs/design/2026-11-28-helpdesk-demo-prd.md`) is three events, `deliver_answered`, `deliver_open`
and `deliver_closed`, because from one status an event leads to exactly one place.

| Event | From | To |
| --- | --- | --- |
| `await_review` | received | awaiting_review |
| `deliver_answered`, `deliver_open`, `deliver_closed` | received, awaiting_review | answered, open, closed |
| `reject` | received, awaiting_review | closed |
| `admin_reply` | answered, open | open |
| `close` | answered, open | closed |
| `fail` | received, awaiting_review | failed |

`await_review`, `reject` and `fail` follow the run: whenever a page reads a ticket that is still
in flight, `SyncTicket` reads its run and fires the event the run's state calls for
(`awaiting_approval`, `rejected`, and `failed` or `cancelled`). There is no background poller.
`reject` can fire from `received` too, for a ticket nobody opened while its run waited. Every
status write happens in one `BEGIN IMMEDIATE` transaction that checks the status the caller
read; a caller that lost the race to another event gets the ticket back unchanged.

## Endpoints

| Endpoint | What it does |
| --- | --- |
| `GET /`, `POST /` | Ask for a name and keep it in a cookie |
| `GET /tickets`, `POST /tickets` | The customer's tickets and the submit form (`?sample=billing` fills it); a submit stores the ticket and starts its run with the ticket ID as the idempotency key |
| `GET /tickets/{id}` | The customer's ticket and thread; another customer's is 404 |
| `GET /admin?tab=` | The queues: Needs review, Answered automatically, Open, In progress, Closed, Failed, All |
| `GET /admin/tickets/{id}` | One ticket: its classification, the editable draft or the reply box, the thread and the run panel |
| `POST /admin/tickets/{id}/decision` | `outcome` `closed` or `open` approves with `response: {reply, resolution}`; `reject` rejects |
| `POST /admin/tickets/{id}/reply`, `.../close` | An admin reply (the ticket is then open), and closing an answered or open ticket |
| `POST /deliveries` | Where the workflow delivers, with an `Idempotency-Key`. Body `{ticket_id, kind, body, resolution, decided_by}`; answers `200 {delivery_id, key, received_at, duplicate}`. A repeated key returns the first delivery with `duplicate: true` and changes nothing. Unknown ticket 404, a reply the ticket's status refuses 409 |
| `GET /api/tickets/{id}` | The ticket and its thread as JSON, in step with its run, for scripts and tests |
| `GET /healthz` | `{"status": "ok"}` |

Pages showing a ticket in flight reload every two seconds, except while they show the editable
draft, which a reload would wipe. When dagrunner is out of reach a page still shows the stored
ticket, a decision answers 503, and a submit leaves the ticket `failed` with a note.

## Running it

`python -m helpdesk` serves on `HELPDESK_HOST:HELPDESK_PORT` (default `127.0.0.1:8002`), keeps
its file at `HELPDESK_DB_PATH` and calls dagrunner at `DAGRUNNER_API_URL`. These come from
`HelpdeskSettings`, read from the environment and `.env`.

| Name | What it is |
| --- | --- |
| `create_app(store, platform, clock)`, `open_store(path)` | the app and the store over a file, in `helpdesk_module.py` |
| `Ticket`, `Message`, `DeliveryRequest`, `Delivery`, `RunSnapshot` | in `dto/` |
| `TicketStatus`, `TicketEvent`, `Author`, `TICKET_MACHINE` | in `enums/` and `machines/` |
| `TicketRepository` | the store, in `repositories/` |
| `SubmitTicket`, `SyncTicket`, `DecideTicket`, `DagrunnerClient` | the operations and the HTTP client for dagrunner, in `services/` |
| `Tickets`, `Platform` and one protocol per operation | in `protocols/` |
| `HelpdeskError`, `TicketNotFound`, `PlatformUnavailable`, `NoRun` | in `errors/` |

`helpdesk` itself re-exports the DTOs, enums, machine, protocols, errors and settings only, so
importing it loads neither FastAPI nor SQLAlchemy.

Extending it: another place to keep tickets is a new class behind `Tickets`; another platform,
or a fake one in tests, is a class behind `Platform`; both are passed to `create_app`.
