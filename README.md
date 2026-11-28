# dagrunner

dagrunner runs agentic workflows durably. A workflow is a LangGraph graph: its nodes are plain
Python functions, and which node runs next is decided at run time, often by what an LLM returned.
You submit a run over HTTP with a tenant ID and get a run ID back at once; workers on two pools
run the graph in the background and survive crashes, restarts and a failing external service.

LangGraph gives me the graph model, the routing, the checkpoints and the pause for a human.
dagrunner is everything around that: the API, a RabbitMQ queue per worker pool, the workers,
recovery, retries, idempotency, concurrency limits, cron, versioning and observability, with
Postgres as the source of truth. Two sample workflows come with it: `ticket_triage` (classify a
support ticket with an LLM, draft a reply, wait for a human if it is high severity, send it to a
simulated external service) and `video_transcode` (a CPU-heavy node that runs on the bigger pool
and checkpoints chunk by chunk).

More detail lives in `docs/`: `architecture.md` (the services and the life of one run),
`design-notes.md` (queue semantics, checkpointing, limits, idempotency), `state-machines.md` (the
run machine and the worker's supervision machine, generated from the code) and the full design in
`docs/design/`. Each module under `core/` and `modules/`, and each manager, has its own README.

## Prerequisites

Docker, with Compose v2. That is all `make up` needs: everything runs in containers built from
one image.

The demo scripts also use `bash`, `curl` and `jq` on the host. Working on the code needs
[uv](https://docs.astral.sh/uv/) (which brings Python 3.14), `git` and `make`.

## Running it

```bash
make up        # docker compose up --build --detach --wait
make ps        # every service healthy, setup exited 0
```

`make up` builds the image, starts Postgres and RabbitMQ, runs `setup` once (migrations,
LangGraph's checkpoint tables, registering the workflows, declaring the queues) and then starts
the API, the scheduler, two `1c0.5m` workers, one `2c2m` worker, the simulated external service
and Grafana's all-in-one telemetry container. It returns when every service is healthy.
`setup` waits up to a minute for Postgres and RabbitMQ to accept a connection before it starts,
so a store that reports healthy a moment early does not fail the first `make up`. Every
long-running service restarts on its own after it exits, and the scheduler and the workers
exit with code 1 when their loop stops touching its health file for `STALL_TIMEOUT_S`, so one
stuck in a call is restarted instead of left unhealthy. RabbitMQ keeps its queues and messages
in a volume, as Postgres keeps its data.

| What | Where |
|---|---|
| The API, with an example for every endpoint on `/docs` | http://localhost:8000 |
| The simulated external service | http://localhost:8001 |
| The helpdesk demo app (customer pages, and the admin console at `/admin`) | http://localhost:8002 |
| Grafana (logs in Loki, traces in Tempo, metrics in Prometheus) | http://localhost:3000 |
| The dagrunner dashboard: runs submitted, succeeded and failed, states reached, segment duration, queue wait, LLM calls, dead letters | http://localhost:3000/d/dagrunner |
| RabbitMQ's management UI (guest / guest) | http://localhost:15672 |

Every port above, and Postgres's 5432 and RabbitMQ's 5672, can move when your machine already
uses it: set `POSTGRES_HOST_PORT`, `RABBITMQ_HOST_PORT`, `RABBITMQ_MANAGEMENT_HOST_PORT`,
`API_HOST_PORT`, `EXTERNAL_HOST_PORT`, `HELPDESK_HOST_PORT`, `GRAFANA_HOST_PORT` or `OTLP_HOST_PORT` in your shell or
`.env` before `make up` (`.env.example` lists them). Only the published port moves; the services
still reach each other on the usual ports. A process you run by hand, and the demo scripts, then
need the new port too: change `DATABASE_URL`, `RABBITMQ_URL`, `EXTERNAL_URL` or
`OTEL_EXPORTER_OTLP_ENDPOINT` to match, and the demos follow `API_HOST_PORT` and
`EXTERNAL_HOST_PORT` from your shell (or take `DEMO_API` and `DEMO_EXTERNAL` as whole URLs).
`make doctor` asks Compose which port the API is on. `make logs` follows every service, and
`make down` stops the stack (add `-v` by hand to drop the volumes).

### Configuration

Every setting comes from the environment or `.env`, and `.env.example` lists each one with a
comment. Compose overrides the hosts, `POOL` and `HEALTH_FILE` per service.

| Setting | Default | What it does |
|---|---|---|
| `DATABASE_URL` | `postgresql+psycopg://dagrunner:dagrunner@localhost:5432/dagrunner` | Postgres, in SQLAlchemy form |
| `RABBITMQ_URL` | `amqp://guest:guest@localhost:5672/` | RabbitMQ |
| `POOL` | `1c0.5m` | The pool a worker serves |
| `WORKER_ID` | host, process ID, random suffix | A worker's name in the runs table |
| `MANAGERS_PACKAGE` | `managers` | The package whose sub-packages are the workflows |
| `WORKFLOWS_DIR` | `workflows` | The folder of workflow YAML files and `pools.yaml` |
| `LLM_MODE` | `mock` | `mock` or `real` |
| `LLM_MODEL` | none | `provider:model` for `init_chat_model`; needed when `LLM_MODE=real` |
| `MOCK_LLM_DELAY_S` | `0` | Seconds the mock LLM waits, to make a node slow enough to kill |
| `HEARTBEAT_INTERVAL_S` | `5` | Seconds between a worker's heartbeats |
| `HEARTBEAT_TIMEOUT_S` | `30` | Seconds without a heartbeat before a worker is presumed dead |
| `CANCEL_GRACE_S` | `5` | Seconds a cancelled segment gets before it is killed |
| `SEGMENT_LAUNCHER` | `preloaded` | `preloaded` forks each segment from a warm segment server; `subprocess` starts a fresh Python per segment, about 3 s slower |
| `DEFAULT_NODE_TIMEOUT_S` | `300` | A node's timeout when its workflow sets none |
| `DEFAULT_RETRY_MAX_ATTEMPTS` | `3` | Attempts per node when its workflow sets none |
| `DEFAULT_RETRY_INITIAL_DELAY_S` | `1` | The first retry delay |
| `DEFAULT_RETRY_BACKOFF_FACTOR` | `2` | What each retry delay is multiplied by |
| `DEFAULT_RETRY_MAX_DELAY_S` | `60` | The longest retry delay |
| `DELIVERY_LIMIT` | `5` | Deliveries of one message before RabbitMQ dead-letters it |
| `CONSUMER_TIMEOUT_S` | `86400` | How long RabbitMQ waits for an ack; longer than the longest segment |
| `REPUBLISH_AFTER_S` | `30` | How long a dispatched run waits unclaimed before it is republished |
| `RESULT_MAX_BYTES` | `262144` | The largest final state stored as a run's result |
| `FAULTS` | empty | Crash points for the failure demos, `workflow.node:point@attempt`, comma-separated |
| `HEALTH_FILE` | empty | The file a scheduler or worker touches while healthy |
| `STALL_TIMEOUT_S` | `60` | How long that loop may go without touching it before the process exits with 1 |
| `DB_STATEMENT_TIMEOUT_S` | `30` | The longest one SQL statement may run; shorter than `STALL_TIMEOUT_S` |
| `DB_LOCK_TIMEOUT_S` | `10` | The longest one SQL statement may wait for a lock |
| `OTEL_EXPORTER_OTLP_ENDPOINT` | empty (telemetry off) | Where OpenTelemetry exports over OTLP/HTTP |
| `OTEL_EXPORT_TIMEOUT_S` | `1.0` | How long one export may take |
| `SERVICE_NAMESPACE` | `dagrunner` | The service namespace on traces, metrics and logs; each process is a service in it (`api`, `scheduler`, `worker`, `segment`) |
| `LOG_LEVEL` | `INFO` | The lowest level logged |
| `EXTERNAL_DB_PATH` | `external.sqlite3` | The external service's SQLite file |
| `EXTERNAL_HOST`, `EXTERNAL_PORT` | `127.0.0.1`, `8001` | Where the external service listens |
| `EXTERNAL_URL` | `http://127.0.0.1:8001` | Where ticket_triage sends its replies and the helpdesk workflow carries out approved actions |
| `EXTERNAL_TIMEOUT_S` | `10.0` | How long ticket_triage and the helpdesk workflow wait on the external service before a call times out and retries |
| `HELPDESK_DB_PATH` | `helpdesk.sqlite3` | The helpdesk's SQLite file: tickets, threads and the delivery keys it has seen |
| `HELPDESK_HOST`, `HELPDESK_PORT` | `127.0.0.1`, `8002` | Where the helpdesk listens |
| `DAGRUNNER_API_URL` | `http://127.0.0.1:8000` | Where the helpdesk reaches dagrunner's API, from its server |
| `HELPDESK_URL` | `http://127.0.0.1:8002` | Where the helpdesk workflow delivers its acknowledgements and replies |
| `HELPDESK_TIMEOUT_S` | `10.0` | How long the helpdesk workflow waits on the helpdesk before a delivery times out and retries |

### The helpdesk demo app

`make up` also starts a small helpdesk on port 8002 (`helpdesk/`, with its own README) that
shows what the platform is for. A customer types a name, submits a ticket, watches its thread
and can reply on it; every ticket is one `helpdesk` run that lives until the admin closes it. A
product question is answered at once from a short FAQ. Anything else gets an automatic
acknowledgement, and then the run loops in the admin console at `/admin`. When the LLM asks for
a refund or a password reset, the run pauses inside that tool and the admin sees an approval
card with the tool's arguments: Approve runs it once against the external service, Reject runs
nothing, and either way the outcome is noted on the thread. The reply is its own step after
that: the LLM drafts it from the outcome, and the admin edits it and sends it, sends and closes,
or closes without one. A customer's reply makes the waiting run plan again at either pause. Each ticket's page links to
the run behind it: its state, steps, history and approvals, as `GET /runs/{id}` shows them.
There is no authentication: the customer is whatever name is in a cookie and `/admin` is open to
anyone, because this is a local demo.

## Developer setup

```bash
make setup     # uv sync, create .env from .env.example, install the git hooks, pull images
make doctor    # tools present, .env in step with .env.example, services reachable
```

`make setup` is safe to run again. It points `core.hooksPath` at `.githooks/`, which holds two
hooks: `pre-commit` formats and lints the staged files, and `commit-msg` refuses a message that
is not a Conventional Commit with one of the repo's scopes. There is no pre-push hook.

| Target | Does |
|---|---|
| `make format` | ruff format, then `ruff check --fix` |
| `make lint` | ruff, deptry, the suppressions check, shellcheck and hadolint |
| `make check-types` | basedpyright in strict mode |
| `make test` | The unit tests |
| `make test-integration` | The tests against real Postgres and RabbitMQ (testcontainers) |
| `make test-e2e` | The scenarios of the demos, with every process as a subprocess |
| `make test-fuzz` | Every API operation driven from the OpenAPI document |
| `make coverage` | All of them together; fails under 100% of lines and branches |
| `make openapi`, `make state-docs` | Regenerate `openapi.json` and `docs/state-machines.md` |

The bar for a change is `make format lint check-types test` and 100% coverage. The repo also
carries a devcontainer (`.devcontainer/`, which runs `make setup` when it is created) and a
worktree config (`.config/wt.toml`, `.worktreeinclude`).

## Demos

Each demo is a bash script in `scripts/demo/` that says what it is about to do, does it with
`curl`, `jq` and `docker compose` against the running stack, checks the result and exits non-zero
when a check fails. Start the stack with `make up` first.

```bash
make demo-1      # one scenario
make demo-all    # all thirteen, in order, stopping at the first failure (about 6 minutes)
```

| Demo | Scenario | What it shows |
|---|---|---|
| `demo-1` | A normal ticket succeeds asynchronously | 202 at once, then `succeeded` with one delivery; the path skips `approval` |
| `demo-2` | The same key twice is one run | 202, then 200 with `Idempotent-Replayed: true` and the same run ID; one run for the tenant; the key with another body is 422 |
| `demo-3` | Kill a worker mid-workflow and recover | SIGKILL during `draft`; after the 30 s heartbeat timeout the run retries as `worker_lost` and finishes; `classify` called the LLM once |
| `demo-4` | The external service fails | Two 503s then success: three send attempts, one delivery. Always 503: five attempts, `failed` with the error, listed in `/failed-runs`; replay succeeds |
| `demo-5` | Pause, restart everything, decide | Two high-severity tickets wait; `docker compose restart`; approve gives one delivery, reject gives `rejected` and none; a second decision is 409 |
| `demo-6` | A crash after the side effect | `FAULTS=ticket_triage.send:after_send@1`: one delivery with dedupe on, two with it off |
| `demo-7` | A run crosses pools | `split` and `publish` on `1c0.5m`, `transcode` on `2c2m`, two hand-offs, progress seen part way |
| `demo-8` | A checkpoint inside a node | The `2c2m` worker killed mid-`transcode`; the retry resumes at the chunk it had reached |
| `demo-9` | Cancel during `transcode` | `cancelled` within a heartbeat plus the grace; `publish` never runs |
| `demo-10` | Cron | With the `nightly` schedule's next fire moved three days back, the scheduler makes exactly one catch-up run, then schedules the next night |
| `demo-11` | A node limit | Of two video runs the second waits in `ready` until the first leaves `transcode` |
| `demo-12` | Version pinning | A version 1 run finishes without `verify` after version 2 is loaded; a new run gets version 2 |
| `demo-13` | The helpdesk | Through the helpdesk's own HTTP API: a product question is answered automatically, then closed by the admin; a refund pauses inside the tool, Approve runs it once against the external service, and the reply drafted from its result is sent with Send and close; a rejected password reset sends nothing outside and the reply says so; a ticket that asks for a refund outright still waits at the approval card |

Some details of how they work, since they reach into the stack:

- Every demo uses a tenant ID of its own, and counts deliveries by the run's key
  (`<run_id>:send`), so runs from earlier demos or earlier passes never confuse a check.
- **Faults and slow LLMs.** A worker reads `FAULTS` and `MOCK_LLM_DELAY_S` from its environment,
  which is fixed when the container is created, and I don't want a demo to edit your `.env`. So
  demos 3 and 6 stop the `1c0.5m` service and start one worker of it by hand with the setting:
  `docker compose run -d --no-deps --name dagrunner-demo-worker -e FAULTS=... worker-1c0.5m`. On
  exit, pass or fail, they remove it and `docker compose start worker-1c0.5m`. To try a fault
  yourself, do the same, or put the setting in `.env` and run `make up` again.
- **Killing a worker.** `docker compose kill -s SIGKILL worker-1c0.5m` would kill both replicas,
  so the demos find the one container holding the run: the run's `worker_id` starts with the
  container's host name, which Docker sets to its short ID. They kill it with
  `docker kill --signal SIGKILL` and start the service again.
- **External faults** go through the external service's `POST /admin/faults`, and every demo that
  sets one resets it on exit.
- **The cron schedule fires once a day.** `video_transcode` carries a `nightly` schedule
  (03:00 UTC) for tenant `demo`, so an idle stack stays idle. Demo 10 moves its next fire time
  into the past rather than waiting for the night. `transcode` allows one run at a time across
  every tenant, so demos 7, 8, 9 and 11 still wait for the slot with generous deadlines rather
  than assuming it is free (demo 10's run may hold it), and demo 11 checks only its own two
  runs' history (the second was dispatched to `transcode` after the first left it) rather than
  timings.
- **Version 2 stays loaded.** Demo 12 registers version 2 of video_transcode with
  `docker compose run --rm --no-deps setup python -m apps.setup.main --also workflows/next/video_transcode.yaml`.
  It stays the latest until the volumes are dropped, so the other video demos always submit
  `"version": 1` and can run again afterwards.

## Example API calls

Every error has the same JSON shape (RFC 9457 problem details), and `GET /docs` shows the schema
and an example of every request and response. These are real answers from the running stack, with
the `date`, `server` and `content-length` headers left out.

**Submit a run.** The tenant ID defaults to `default`; the version defaults to the latest.

```bash
curl -i -X POST localhost:8000/runs -H 'Content-Type: application/json' \
  -H 'Idempotency-Key: order-1001' \
  -d '{"workflow": "ticket_triage", "tenant_id": "acme",
       "input": {"ticket": {"subject": "Invoice question",
                            "description": "I was charged twice this month."}}}'
```

```
HTTP/1.1 202 Accepted
content-type: application/json
location: /runs/01a21f77-f960-77a8-8387-83b6014fce20

{"run_id":"01a21f77-f960-77a8-8387-83b6014fce20","state":"queued","workflow":"ticket_triage","version":1,"tenant_id":"acme","created_at":"2026-11-28T00:04:46.048138Z"}
```

The same request with the same key again is answered, not created:

```
HTTP/1.1 200 OK
content-type: application/json
location: /runs/01a21f77-f960-77a8-8387-83b6014fce20
idempotent-replayed: true

{"run_id":"01a21f77-f960-77a8-8387-83b6014fce20","state":"running","workflow":"ticket_triage","version":1,"tenant_id":"acme","created_at":"2026-11-28T00:04:46.048138Z"}
```

The same key with a different body is refused:

```
HTTP/1.1 422 Unprocessable Content
content-type: application/problem+json

{"type":"idempotency_conflict","title":"Unprocessable Content","status":422,"detail":"idempotency key 'order-1001' was already used for a different request"}
```

**Read a run.** The detail has the state, what the run allows now, its result or error, the node
running now and its progress, every step, any approval, and the history of events.

```bash
curl -s localhost:8000/runs/01a21f77-f960-77a8-8387-83b6014fce20
```

```json
{
  "run_id": "01a21f77-f960-77a8-8387-83b6014fce20",
  "workflow": "ticket_triage",
  "version": 1,
  "tenant_id": "acme",
  "trigger": "api",
  "state": "succeeded",
  "available_actions": [],
  "input": {"ticket": {"subject": "Invoice question", "description": "I was charged twice this month."}},
  "result": {
    "ticket": {"subject": "Invoice question", "description": "I was charged twice this month."},
    "classification": {"category": "billing", "severity": "low"},
    "draft": "Thanks for writing in about billing. I have passed this to our billing team, who will put it right and reply within one working day.",
    "delivery": {
      "key": "01a21f77-f960-77a8-8387-83b6014fce20:send",
      "delivery_id": "01a21f78-0a94-72c3-a81c-4b017f9f3219",
      "received_at": "2026-11-28T00:04:50.447173Z"
    }
  },
  "error": null,
  "pool": "1c0.5m",
  "segment": 2,
  "worker_id": "2cfdb53b1e81:1:023d8e",
  "current_nodes": [],
  "step_started_at": null,
  "progress": null,
  "node_attempts": {},
  "retry_at": null,
  "approval_request": null,
  "steps": [
    {"node": "classify", "attempt": 1, "outcome": "succeeded", "error": null, "pool": "1c0.5m",
     "worker_id": "e233ce373ecf:1:1effba", "started_at": "2026-11-28T00:04:47.778748Z",
     "finished_at": "2026-11-28T00:04:47.784623Z"},
    {"node": "draft", "attempt": 1, "outcome": "succeeded", "error": null, "pool": "1c0.5m",
     "worker_id": "e233ce373ecf:1:1effba", "started_at": "2026-11-28T00:04:47.789657Z",
     "finished_at": "2026-11-28T00:04:47.793470Z"},
    {"node": "send", "attempt": 1, "outcome": "succeeded", "error": null, "pool": "1c0.5m",
     "worker_id": "2cfdb53b1e81:1:023d8e", "started_at": "2026-11-28T00:04:50.419534Z",
     "finished_at": "2026-11-28T00:04:50.459488Z"}
  ],
  "approvals": [],
  "history": [
    {"event": "admit", "from_state": "queued", "to_state": "ready", "at": "2026-11-28T00:04:46.060528Z", "detail": {}},
    {"event": "dispatch", "from_state": "ready", "to_state": "dispatched", "at": "2026-11-28T00:04:46.064878Z", "detail": {}},
    {"event": "claim", "from_state": "dispatched", "to_state": "running", "at": "2026-11-28T00:04:46.080576Z",
     "detail": {"worker_id": "e233ce373ecf:1:1effba", "queue_wait_s": 0.013913}},
    {"event": "hand_off", "from_state": "running", "to_state": "ready", "at": "2026-11-28T00:04:49.116136Z", "detail": {"segment": 1}},
    {"event": "dispatch", "from_state": "ready", "to_state": "dispatched", "at": "2026-11-28T00:04:49.125362Z", "detail": {}},
    {"event": "claim", "from_state": "dispatched", "to_state": "running", "at": "2026-11-28T00:04:49.142736Z",
     "detail": {"worker_id": "2cfdb53b1e81:1:023d8e", "queue_wait_s": 0.01587}},
    {"event": "succeed", "from_state": "running", "to_state": "succeeded", "at": "2026-11-28T00:04:51.169864Z", "detail": {"segment": 2}}
  ],
  "created_at": "2026-11-28T00:04:46.048138Z",
  "started_at": "2026-11-28T00:04:46.077597Z",
  "finished_at": "2026-11-28T00:04:51.167381Z"
}
```

I laid the JSON out by hand to keep it readable. `send` has its own node limit, so it always runs
as its own segment, which is the `hand_off` in the middle.

**List runs**, newest first, filtered by `workflow`, `state` and `tenant_id`, with `limit` (50 by
default, at most 200) and `cursor` (the `next_cursor` of the page before):

```bash
curl -s 'localhost:8000/runs?tenant_id=acme&limit=1'
```

```json
{"items":[{"run_id":"01a21f77-f960-77a8-8387-83b6014fce20","workflow":"ticket_triage","version":1,"tenant_id":"acme","state":"succeeded","created_at":"2026-11-28T00:04:46.048138Z","finished_at":"2026-11-28T00:04:51.167381Z"}],"next_cursor":null}
```

**Approve or reject** a run in `awaiting_approval`. While it waits, its detail carries the request:

```json
"approval_request": {"node": "approval", "payload": {"draft": "Thanks for reporting this. Our engineers are looking into it now, and I will write again as soon as we know more.", "classification": {"category": "technical", "severity": "high"}}, "requested_at": "2026-11-28T00:04:54.299669Z"}
```

```bash
curl -s -X POST localhost:8000/runs/01a21f78-11ac-75fc-8e6d-b421fea817d1/approval \
  -H 'Content-Type: application/json' \
  -d '{"decision": "approve", "decided_by": "ana", "comment": "looks right"}'
```

```json
{"run_id":"01a21f78-11ac-75fc-8e6d-b421fea817d1","workflow":"ticket_triage","version":1,"tenant_id":"acme","state":"ready","created_at":"2026-11-28T00:04:52.268496Z","finished_at":null}
```

An approve can also carry `response`, any JSON object, for the paused node to read: the helpdesk
workflow takes the admin's tool decision there (`{"type": "tool_decision", "approve"}`), the
reply decision (`{"type": "decision", "thread", "reply", "close"}`) or word that the customer
wrote again (`{"type": "customer_replied", "thread"}`). The platform stores it with the
approval, shows it under `approvals` in the run's detail and never looks inside; a reject
ignores it.

A second decision, or any action the run does not allow, is a conflict that says what the run
allows instead (here the run had already been picked up again):

```
HTTP/1.1 409 Conflict
content-type: application/problem+json

{"type":"invalid_transition","title":"Conflict","status":409,"detail":"the run is running; the actions allowed there are: cancel","state":"running","allowed_actions":["cancel"]}
```

**Cancel** (`POST /runs/{id}/cancel`) and **replay** a failed run at the node that failed
(`POST /runs/{id}/replay`) answer `202` with the run's summary, like the approval above. Failed runs
are listed by `GET /failed-runs` (filters `workflow` and `tenant_id`, and a cursor):

```bash
curl -s 'localhost:8000/failed-runs?tenant_id=acme'
```

```json
{"items":[{"run_id":"01a21f78-5a53-7382-b6ad-5dbe82dbe0ad","workflow":"ticket_triage","version":1,"tenant_id":"acme","node":"send","attempt":5,"error":{"type":"HTTPStatusError","message":"Server error '503 Service Unavailable' for url 'http://external:8001/deliveries'\nFor more information check: https://developer.mozilla.org/en-US/docs/Web/HTTP/Status/503","permanent":false,"node":"send"},"finished_at":"2026-11-28T00:05:36.616767Z"}],"next_cursor":null}
```

The rest: `GET /workflows` (each workflow's versions, entry nodes, nodes with their pools,
schedules, and the JSON Schema of its input), `GET /state-machines` (the run machine as data), `GET /healthz` and `GET /readyz`.

## Writing a workflow

A workflow is a graph in Python and a small settings file in YAML. The graph lives in its own
folder under `managers/` and registers itself under a name and a version; `setup` finds every
folder there, so adding a workflow touches no platform code. The ticket graph:

```python
# managers/ticket_triage/graph.py (abridged)
def after_draft(state: TriageState) -> Literal["approval", "send"]:
    return "approval" if state["classification"]["severity"] == "high" else "send"

def approval(state: TriageState) -> TriageUpdate:
    decision = request_approval({"draft": state["draft"], ...})   # pauses durably
    return {"approved_by": decision["decided_by"]}

@workflow("ticket_triage", version=1)
def build() -> object:
    g = triage_graph()
    g.add_node("classify", classify)
    g.add_node("draft", draft)
    g.add_node("approval", approval)
    g.add_node("send", send)
    g.add_edge(START, "classify")
    g.add_edge("classify", "draft")
    g.add_conditional_edges("draft", after_draft, ["approval", "send"])
    g.add_edge("approval", "send")
    g.add_edge("send", END)
    return g
```

A node is a plain function of the state. Work inside a node that must not repeat goes in a
LangGraph `@task`: its result is saved when it finishes, and a node that runs again gets the saved
result instead of calling the LLM or the external service again. A node can call three platform
helpers: `request_approval(payload)` to pause for a human, `report_progress(done, total)` for a
long node, and `run_context()` for the run ID, tenant, node, attempt, a logger, the node's stable
`idempotency_key` and `fault_point(name)`. Raising `PermanentError` fails the run without retrying;
anything else retries.

The settings, in `workflows/<name>.yaml`, say where each node runs and how it behaves. Anything the
loader does not know is rejected. Triage's file, shortened a little:

```yaml
name: ticket_triage
version: 1                     # must match the graph's version
description: Classify a ticket, draft a reply, approve if high severity, send.
concurrency:                   # counts runs in progress
  max_runs: 20
  per_tenant: {max_runs: 5, overrides: {7f3c1e0a: 15}}
defaults:                      # every node, unless a node says otherwise
  runs_on: 1c0.5m              # a pool from workflows/pools.yaml
  resources: {cpu: 250m, memory: 256Mi}
  timeout: 120s
  retry: {max_attempts: 3, initial_delay: 1s, backoff_factor: 2, max_delay: 60s}
nodes:
  send:
    retry: {max_attempts: 5}
    concurrency: {max: 4, per_tenant: {max: 2}}   # counts this node running at once
```

`video_transcode.yaml` shows the rest: a node on the bigger pool with its own limit, and a
`schedules` list (each entry has a name, a UTC cron, a tenant ID and an input). Two rules come from
LangGraph running one step in one process: nodes that run in the same step must share a pool, and
a node with its own limit runs alone in its step. A new worker pool is one entry in
`workflows/pools.yaml` plus one Compose service with `POOL=<name>`.

`managers/helpdesk` is the second sample with a human in it: one run per ticket that lives until
an admin closes the ticket. It answers a product question from a short FAQ with no admin, and
for anything else delivers an acknowledgement at once; then, turn by turn, the LLM either calls a
refund or password reset tool, and the run pauses inside that tool for the admin's approval, or
drafts a reply, and the run pauses for the admin to send it. Each decision comes back in the
approval's `response`. A customer reply resumes it at either pause.
Its README has the graph and the mock's rules.

To try a graph without the stack: `uv run python -m managers.ticket_triage --input ticket.json
--decision approve` runs it with LangGraph's in-memory checkpointer and the mock LLM and prints the
final state. `.claude/skills/add-workflow/SKILL.md` and `.claude/skills/add-node/SKILL.md` are the
step-by-step versions, with the tests each step needs.

## The mock LLM

`LLM_MODE=mock` is the default and needs no API key. The mock chat model in `modules/llm` knows
nothing about tickets: it asks the workflow's responder for every answer, and triage's responder
(`managers/ticket_triage/mock_llm.py`) applies fixed keyword rules to the ticket's subject and
description, ignoring case:

- **Severity** is `high` when the text contains `outage`, `breach` or `data loss`, else `medium`
  when it contains `error`, `crash`, `bug` or `broken`, else `low`.
- **Category** is the first that matches: `security` (`breach`, `phishing`, `hacked`), `billing`
  (`invoice`, `refund`, `charge`), `account` (`password`, `login`, `account`), `technical`
  (`error`, `crash`, `outage`, `bug`, `data loss`), else `other`.
- **The reply** is a fixed text per category.

So "Site down: we have a full outage" is technical and high (it waits for approval), and "Invoice
question: I was charged twice" is billing and low. Only high waits for a human. `MOCK_LLM_DELAY_S` makes each call wait, and
every call writes one `llm_usage` log line with token counts, as a real call does.

## Real LLM mode

`LLM_MODE=real` builds the model with LangChain's `init_chat_model(LLM_MODEL)`, for example
`LLM_MODEL=anthropic:claude-fable-5-2` with `ANTHROPIC_API_KEY` set, or
`LLM_MODEL=google_genai:gemini-2.5-flash` with `GOOGLE_API_KEY` set, or
`LLM_MODEL=groq:openai/gpt-oss-120b` with `GROQ_API_KEY` set (Groq has a free plan); all three
provider packages are installed. I ran the triage and helpdesk flows once against Groq's
`openai/gpt-oss-120b`: classification, drafting, the approval pause and the refund tool call
all worked. That was a manual run, not a test: the automated tests and the demos use the mock,
and they check that real mode builds the configured provider's model without making a request.

## Extension map

The design aims to be open for extension and closed for modification: each thing below is a new
class or file behind an existing protocol, plus at most a wiring line in a `<module>_module.py` or
`apps/platform.py`.

| To add later | New class or file for | Built today |
|---|---|---|
| A new workflow | a graph function and a YAML file in a new manager folder | triage, video transcode |
| A new worker type | a `pools.yaml` entry and a Compose service | `1c0.5m`, `2c2m` |
| Dynamic fan-out, sub-graphs, loops | LangGraph itself (`Send`, subgraphs, cycles) | whatever a graph uses |
| A retry curve or error rule | `RetryPolicy`, `ErrorClassifier` | exponential backoff with jitter; the default rules |
| A new limit (rate per window, per pool) | `LimitRule` | the four scopes |
| Version-aware or label routing | `Router` | one queue per pool |
| Webhooks, a completion callback, audit | `StateChangeListener` | history, metrics |
| Event or webhook triggers | a new caller of `SubmitRun` | the API route, cron |
| Timed behaviour (approval expiry, escalation) | a scheduler `Job` | the six jobs |
| Another broker (Pulsar, SQS) | `Producer`, `Consumer` | RabbitMQ |
| Another checkpoint store | a LangGraph checkpointer | Postgres |
| Consul, AWS Secrets Manager | a pydantic-settings source | the env file |
| Another LLM, a fallback list | `ChatModelFactory` | `init_chat_model`, the mock |
| Auth | a FastAPI dependency | none |
| A new command (pause, resume) | a file in `modules/runs/services/` plus rows in the run machine | submit, approve, cancel, replay |
| A new feature | a folder under `modules/` and one line in `apps/platform.py` | the nine modules |

### Deferred

Left out on purpose, each reachable through the map above: a UI, cloud deployment, auth, event
and webhook triggers, completion callbacks or streamed results, attachments and object storage,
approval extras (expiry, escalation) and Kubernetes manifests.

Also deferred as future work: Bazel builds (one build file per module and an image per manager),
a CI workflow, a pre-push hook, secret and vulnerability scanning, a scaffold generator for new
managers, an LLM fallback list, a rate limiter (calls per time window), a retry decorator for
single calls inside a node, Consul and AWS Secrets Manager settings providers, and one image per
manager.

## Deploys and versions

- A workflow version is a pair: the settings snapshot stored in Postgres at registration, and
  the graph registered in code under the same name and version. A run is pinned to the version
  it started on. A replay, or a run resuming after days waiting for approval, uses that same
  version even after newer ones are loaded.
- A version covers the settings and the graph's shape. Changing either without bumping the
  version fails `setup` with `changed_without_version_bump`, so version 1 always means one
  specific flow.
- The rule that keeps old runs working: a breaking change gets a new version, and the old graph
  function stays in the code, registered under its old version, while runs on it may still
  resume or be replayed. `video_transcode` keeps both `build` (version 1) and `build_v2`
  (version 2, with `verify`), and demo 12 shows a version 1 run finishing after version 2 is
  loaded.
- If a run needs a version the workers no longer carry, its segment fails as
  `workflow_version_not_available` and retries with backoff, which rides out a rolling deploy
  where old and new workers overlap. When the retries run out it ends `failed` with that reason,
  and a replay works again once the code is back.
- A change inside a node that keeps the graph's shape is not a new version; the node's code is
  whatever the deployed workers carry.
- Only the latest version's schedules fire, so two versions never run the same cron twice.
- The full answer, old and new worker builds side by side with version-aware queues, is
  deployment work I left out. It is a new `Router` (a queue per pool and version) and worker
  configuration; nothing in the engine changes.

## Known limitations

- Recovery from a dead worker takes about 30 s (the heartbeat timeout), and a cancel reaches a
  running node within one heartbeat (5 s) plus the cancel grace (5 s).
- Exactly-once delivery to an external system holds only when that system dedupes on the key.
  Demo 6 shows the two deliveries a non-deduping receiver gets.
- Work inside a node is at least once. LangGraph saves a task's result from a background thread a
  moment after the task returns, so a crash in that moment runs that one task again. Side effects
  rely on their idempotency key.
- A worker frozen longer than the heartbeat timeout can finish its node while its replacement
  runs the same node. The segment number keeps the platform's own state correct; the node's side
  effect is covered only by its idempotency key.
- Nodes that run in the same step must share a pool, and a node with a concurrency limit runs
  alone in its step.
- A new segment starts wherever the pool changes or a node with a concurrency limit comes next,
  and each costs a queue hop and a fork. Segments are forked from a segment server that has
  LangGraph, LangChain and the platform imported, so a segment no longer spends about 3 s
  starting Python; its own set-up (the database, the checkpointer, the managers) still takes a
  few hundred milliseconds. A mock ticket is two segments (`send` has a limit), and a graph
  that alternates pools on every node pays that set-up on each.
- Stopping before a node relies on LangGraph's run-time `interrupt_before`, which is documented
  for stepping through a graph. Contract tests pin its behaviour, and a LangGraph upgrade must
  pass them.
- A node's code is not versioned; old runs depend on old graph functions staying in the code.
- A workflow's run limit can be exceeded briefly when a run resumes after approval, since a run
  waiting for approval holds no slot.
- One run per worker process; throughput scales by adding replicas.
- `resources` are not enforced per node. They are checked against the pool's size at
  registration, so a node cannot ask for more than one worker has; the only hard cap is the
  worker container's own limit.
- A run's final state is capped at 256 KB.
- LangGraph's checkpoint tables grow with every run and are not pruned.
- One scheduler instance is what I tested.
- No auth; the tenant ID is trusted as sent.
- Real-LLM mode has been run by hand against one provider (Groq, `openai/gpt-oss-120b`), not in
  the automated tests.
- RabbitMQ's consumer timeout must exceed the longest segment; it is set per queue
  (`CONSUMER_TIMEOUT_S`).
- An error's traceback is stored and returned in `GET /runs/{id}`. That is on purpose: whoever
  calls this API is the one debugging the run, and there is no auth layer to hide it behind. A
  deployment with untrusted callers would strip it in the router.
- Reusing an `Idempotency-Key` with a different body is a `422`, not a `409`: the request is
  well formed but cannot be processed as sent. Keys never expire.
- Demos 3 and 6 replace the `1c0.5m` workers with a one-off container while they run, and demo
  12 leaves version 2 of video_transcode loaded; the README section on the demos explains both.

## Assumptions

- The tenant ID is an opaque string the caller sends, trusted as is; there are no tenant records.
- One machine runs the whole stack. Nothing stops the services from being spread out, but I did
  not test that.
- Triage has three severity levels, low, medium and high, and only high needs a human. A rejected ticket is
  never sent.
- The external service stands in for someone else's system, so it keeps its own SQLite store and
  dedupes on the key it is given; it is not our database.
- Runs of a workflow are served first come, first served within each limit; there are no
  priorities.
- Cron times are UTC, and a missed tick (the scheduler was down) gives one catch-up run, not one
  per missed tick.
- An idempotency key is unique per tenant, not globally.
- A run's result is the graph's final state as JSON; anything big is stored elsewhere and
  referenced.

## Time spent

About 10 hours in all:

- About 1 hour setting up the repo, its tooling and checks, starting from my own
  [boilerplate](https://github.com/ManasMadan/boilerplate).
- About 2 hours on the spec and the plan, including reviewing them.
- 3 to 4 hours building it, overnight.
- About 1 hour reviewing the code the next morning.
- About 2 hours on the fixes from that review and the helpdesk demo UI.
