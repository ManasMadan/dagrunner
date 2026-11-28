# helpdesk

A small helpdesk that shows what dagrunner is for. Every ticket is one `helpdesk` run that lives
until the admin closes the ticket. The run classifies the ticket, answers a product question from
the FAQ or acknowledges anything else, and then goes round a loop: the LLM proposes a reply, at
most one action (a refund or a password reset) and maybe a close, the run pauses, the admin edits
the reply and clicks one button, and the run carries the click out and goes round again or ends.
A customer reply resumes the paused run so it plans again. Every step of that runs on the
platform; this package is only the product around it: the pages, the tickets and the endpoint the
workflow delivers to.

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
event. A delivered reply is three events, `deliver_answered`, `deliver_open` and
`deliver_closed`, because from one status an event leads to exactly one place. A customer's
reply is not an event: it adds a message, and the run's next pause moves the status. `LIVE` is
received, awaiting_review, answered and open.

| Status | Shown as |
| --- | --- |
| `received` | Received |
| `awaiting_review` | Needs reply (the customer sees "Waiting for our team") |
| `answered` | Answered automatically |
| `open` | Waiting on customer |
| `closed` | Closed |
| `failed` | Something went wrong |

| Event | From | To | Fired by |
| --- | --- | --- | --- |
| `await_review` | received, answered, open | awaiting_review | sync: the run is paused and its proposal waits on the admin |
| `deliver_answered` | received | answered | a delivery |
| `deliver_open`, `deliver_closed` | `LIVE` | open, closed | a delivery |
| `reject` | `LIVE` | closed | sync: the run was rejected through the platform's API |
| `fail` | `LIVE` | failed | sync: the run failed or was cancelled |
| `retry` | failed | received | the admin's Retry, once the platform has accepted the replay |
| `close_failed` | failed | closed | the admin's Close on a failed ticket; the run stays failed |

`SyncTicket` runs whenever a page reads a ticket and right after a customer replies; there is no
background poller. When the run is paused it compares the ticket's customer messages with the
count the proposal was made from: if the run is behind, it resumes it with
`{"type": "customer_replied", "thread": [...]}`, decided by `helpdesk`, so a reply that lands
while the run is busy is still seen at its next pause. Otherwise it fires `await_review` when
the proposal waits on the admin. The thread the workflow is sent is every message except the
helpdesk's own `system` notes, as `{author, body}`. Every status write happens in one
`BEGIN IMMEDIATE` transaction that checks the status the caller read; a caller that lost the
race to another event gets the ticket back unchanged.

## The decision form

While the run is paused the admin page shows one form with the proposal's turn (hidden), the
reply box filled with the draft, and a button per choice. Every button approves the run with
`{"type": "decision", "thread", "reply", "action", "close"}`; the box's text is the reply, or
null when it is blank, and Close without reply always sends null.

| Shown when | Button | Sends |
| --- | --- | --- |
| an action is proposed | Approve {label} and close, Approve {label}, keep open | `action: approve`, `close` true or false |
| | Reject {label} and close, Reject {label}, keep open | `action: reject`, `close` true or false |
| always | Send message, Send and close | `action: null`, `close` false or true |
| always | Close without reply | `reply: null, action: null, close: true` |

When the assistant suggests closing, the closing buttons are the primary ones and the page says
why. A click for a turn that is no longer waiting, on a run that is not paused, or made before a
newer customer message was seen is 409 with a reload to the ticket. Approving or rejecting with
no action proposed is 422, and so is a reject that would send the draft unchanged, since that
draft was written for an approval.

## Endpoints

| Endpoint | What it does |
| --- | --- |
| `GET /`, `POST /` | Ask for a name and keep it in a cookie |
| `GET /tickets`, `POST /tickets` | The customer's tickets and the submit form (`?sample=billing` fills it); a submit stores the ticket and starts its run with the ticket ID as the idempotency key |
| `GET /tickets/{id}` | The customer's ticket and thread, with a reply box while it is live; another customer's is 404 |
| `POST /tickets/{id}/reply` | The customer's reply (1 to 2000 characters): stored, then synced. Another customer's ticket is 404, a closed or failed one 409 |
| `GET /admin?tab=` | The queues: Needs reply, Answered automatically, Waiting on customer, In progress, Closed, Failed, All |
| `GET /admin/tickets/{id}` | One ticket: its classification, the decision form, the thread and the run panel |
| `POST /admin/tickets/{id}/decision` | One click of the decision form: `turn`, `do`, `reply`, `admin` |
| `POST /admin/tickets/{id}/retry`, `.../close` | Retry a failed ticket (the platform's replay, then `retry`), or close it |
| `POST /deliveries` | Where the workflow delivers, with an `Idempotency-Key`. Body `{ticket_id, kind, body, resolution, decided_by, action}`; answers `200 {delivery_id, key, received_at, duplicate}`. A repeated key returns the first delivery with `duplicate: true` and changes nothing. Unknown ticket 404, a status the machine refuses 409 |
| `GET /api/tickets/{id}` | The ticket, its thread and the proposal its run waits with (or null) as JSON, in step with its run, for scripts and tests |
| `GET /healthz` | `{"status": "ok"}` |

A delivery is applied in one transaction: its action becomes a `system` note "Action taken:
{label} (reference {reference}).", its body a message from the assistant (when `decided_by` is
null) or the named admin, and then its resolution's event, with a "Ticket closed." note for
`closed`. An acknowledgement has a body and no resolution or action; a reply's body may be null.

Pages reload every two seconds while there is something to wait for: a list while a ticket is
`received`, the customer's ticket while it is `received`, the admin's ticket while its run works.
They never reload under the reply box. When dagrunner is out of reach a page still shows the
stored ticket, a decision or retry answers 503, and a submit leaves the ticket `failed` with a
note.

## Running it

`python -m helpdesk` serves on `HELPDESK_HOST:HELPDESK_PORT` (default `127.0.0.1:8002`), keeps
its file at `HELPDESK_DB_PATH` and calls dagrunner at `DAGRUNNER_API_URL`. These come from
`HelpdeskSettings`, read from the environment and `.env`.

| Name | What it is |
| --- | --- |
| `create_app(store, platform, clock)`, `open_store(path)` | the app and the store over a file, in `helpdesk_module.py` |
| `Ticket`, `Message`, `DeliveryRequest`, `ActionTaken`, `Delivery`, `RunSnapshot`, `Proposal`, `ProposedAction` | in `dto/` |
| `TicketStatus`, `TicketEvent`, `Author`, `TICKET_MACHINE`, `LIVE` | in `enums/` and `machines/` |
| `TicketRepository` | the store, in `repositories/` |
| `SubmitTicket`, `SyncTicket`, `DecideTicket`, `RetryTicket`, `DagrunnerClient` | the operations and the HTTP client for dagrunner, in `services/` |
| `Tickets`, `Platform` and one protocol per operation | in `protocols/` |
| `HelpdeskError`, `TicketNotFound`, `PlatformUnavailable`, `NoRun`, `TicketChanged`, `TicketFinished`, `NoActionProposed`, `DraftUnchanged` | in `errors/` |

`helpdesk` itself re-exports the DTOs, enums, machine, protocols, errors and settings only, so
importing it loads neither FastAPI nor SQLAlchemy.

Extending it: another place to keep tickets is a new class behind `Tickets`; another platform,
or a fake one in tests, is a class behind `Platform`; both are passed to `create_app`.
