# dagrunner: design

Date: 2026-11-27. Status: design, before implementation.

## 1. What this is

dagrunner is a backend service that runs agentic workflows durably. A workflow is a LangGraph graph: its nodes are plain Python functions, and which node runs next is decided at run time, often by what an LLM returned. Callers submit a run over HTTP with a tenant ID and get a run ID back at once; workers execute the graph in the background and survive crashes, restarts and failing external services.

Three requirements shape the design, and one choice of mine sits beside them:

1. A workflow is a graph whose path can differ from run to run, not a fixed pipeline.
2. A node can be CPU-heavy, so each node may name the worker pool it runs on and the resources it needs.
3. State is checkpointed after every node, and work can also be checkpointed inside a node, so nothing finished is redone and the progress of a long run is visible.
4. Runs reach workers through a message broker, RabbitMQ, rather than a queue table in Postgres. This is my choice, not a requirement; section 4 says why and what it costs.

In short, it is a job platform for AI workflows and CPU-heavy work. LangGraph supplies the graph model, the routing, the checkpoints and the pause for a human. dagrunner is everything around that: the API, the queue, the workers, recovery, retries, idempotency, limits and observability. Callers send a tenant ID and the service does no authentication of its own. The code is kept plain on purpose: each part should be readable on its own, with no hidden machinery on the critical path.

## 2. Goals, non-goals, anti-goals

**Goals (must build)**

Core:

- Submit a run via API and get a run ID at once; work happens in background workers, at least two running concurrently.
- Reference workflow: support-ticket triage. Classify (LLM, structured output), draft a reply, human approval if severity is high, send to a simulated external service and persist the outcome. A rejected ticket stops without sending.
- Real LLM integration plus a deterministic mock mode that needs no API key.
- Crash recovery from persisted state without redoing finished work.
- Retries with bounded exponential backoff; permanent failures end the run with a visible error.
- Idempotency: the same key submitted twice creates one run; the external send is protected against repeats; remaining limits documented.
- Approval or rejection still works after a full restart.
- APIs: submit, status and result, list, approve/reject, with example requests and responses.
- Run states including queued, running, awaiting approval, succeeded, failed, rejected. Structured JSON logs carrying the run ID.
- Docker Compose with all dependencies, health checks and env configuration. Python.
- Tests, a README with setup and demo commands, an architecture diagram and design notes, a reproducible failure-injection demo for the six acceptance scenarios, assumptions and time spent.

Beyond the core:

- Workflows are LangGraph graphs; the path through one is chosen at run time.
- A pool and resources per node, with the run moving between worker pools at node boundaries.
- Checkpoints after every node and inside a node, and progress reporting for long nodes.
- RabbitMQ as the broker that carries runs to worker pools.
- A dead-letter list and replay, concurrency limits (per workflow, per workflow per tenant, per node, per node per tenant), workflow versioning, metrics and tracing.
- Cron schedules, declared per workflow.
- Cancelling a run, which kills a running node promptly.
- Two sample workflows: support-ticket triage, and a simulated video transcode whose CPU-heavy node runs on a bigger pool.

**Non-goals (not built, each reachable through an extension point, section 18)**

UI; cloud deployment; auth; event or webhook triggers; webhook callbacks or streaming results; attachments and object storage; approval extras (edit the draft, expiry, escalation); Kubernetes manifests.

Deferred and listed in the README as future extensions: Bazel builds, a CI workflow, a pre-push hook, secret and vulnerability scanning, a scaffold generator for new managers, an LLM fallback list, a rate limiter (calls per time window), a retry decorator for single calls inside a node, Consul and AWS Secrets Manager providers, one image per manager.

**Anti-goals (would make this a failure even if it works)**

- Clever machinery or hidden framework behaviour on the critical path. Every state change should trace back to one plain function.
- Adding a left-out feature later requiring edits to existing classes. The design follows the Open-Closed Principle: open for extension, closed for modification.
- Losing a run or repeating a finished node after a crash.
- Platform code that knows about tickets, severity or video. Those live only in the sample workflows.

## 3. Constraints

- Python 3.14, synchronous (blocking) code everywhere.
- Runs locally with Docker Compose: `make up` (`docker compose up --build`) starts everything, and Docker is the only prerequisite.
- Real-LLM mode is implemented and has been run by hand against Groq; mock mode is the tested path. The README says so.

## 4. Approaches considered

**A. A LangGraph graph is the workflow, and the platform runs it. (Chosen.)**
Each workflow is a LangGraph `StateGraph` written in Python. A worker takes a run and drives its graph; LangGraph's Postgres checkpointer saves state after every node; conditional edges read the LLM's output and pick the next node; `interrupt` pauses the run for a human. Postgres holds the run row and decides every state change; RabbitMQ carries "continue this run" messages to the pool the next node needs. Trade-off: the platform depends on LangGraph's checkpoint and breakpoint behaviour, which I pin with tests before anything else is built.

**B. A fixed DAG of tasks, with LangGraph only inside individual tasks.**
A YAML file lists tasks and their `depends_on`, and the engine dispatches each task on its own. I did not choose it because a DAG runs the same shape every time, while an agentic workflow's path depends on what the LLM decides: which node comes next, whether a step repeats, whether a human is needed. A skippable step in a fixed pipeline is not the same thing, and LangGraph already models the real thing well.

**The queue: RabbitMQ, or a queue table in Postgres.**
Postgres already decides every state change, so a `SELECT ... FOR UPDATE SKIP LOCKED` queue table would work at this scale and is one moving part fewer. I chose RabbitMQ anyway, for what it gives a pool of workers without code of mine: workers are woken by a push instead of each polling the database, so idle workers cost no queries and a run starts as soon as one is free; one queue per pool is the routing, so a worker only ever sees runs for its own size; `prefetch_count=1` gives each worker exactly one run; and the delivery limit with a dead-letter queue bounds a message that crashes a worker before it can claim the run. The price is a second store to run and the gaps between the two: a publish can be lost after a commit, so the scheduler republishes runs left `dispatched`, and the database, never the broker, decides what a message means. If I had to cut a moving part, this is the one: the `Producer` and `Consumer` protocols (section 18) are where a Postgres queue would plug in.

**C. Adopt an engine (Temporal, Hatchet, LangGraph's own server).**
Any of them passes the acceptance scenarios. Rejected because the queue semantics and recovery behaviour are the substance of this project; adopting an engine would mean configuring them rather than building them.

## 5. Decisions

| Area | Decision |
|---|---|
| Language, packaging | Python 3.14; uv; ruff with a wide rule set at line length 100; basedpyright strict; deptry |
| API | FastAPI, sync endpoints |
| Database | PostgreSQL 18; SQLAlchemy ORM; Alembic. LangGraph's checkpointer uses psycopg 3 and its own tables |
| Broker | RabbitMQ 4.4 quorum queues; `pika` client |
| Worker model | One run at a time per worker process; throughput from replicas; the graph runs in a child process |
| Workflow model | A LangGraph graph in Python, with a small YAML file of settings beside it |
| Checkpointing | LangGraph's Postgres checkpointer after every node; LangGraph tasks inside a node |
| LLM | Provider-agnostic via LangChain `init_chat_model`; run by hand against Groq; mock mode by keyword rules |
| Logging | structlog, JSON |
| Telemetry | OpenTelemetry on by default, with a `grafana/otel-lgtm` viewer container |
| Cron library | croniter |
| Tests | pytest + testcontainers; tests next to the code; end-to-end scenarios in `tests/e2e`; 100% line and branch coverage; an API fuzz test |
| Build | One Dockerfile and one image for every service; Docker Compose; pytest. Bazel is deferred |
| Small picks | httpx; pydantic-settings; `python:3.14-slim` base; Makefile |
| Pools | Named by size: `1c0.5m` (1 CPU / 512Mi), `2c2m` (2 CPU / 2Gi). A node names one pool and requests resources |
| Node pools | The run moves between pools at node boundaries |
| Versioning | Explicit `version` on the workflow; immutable snapshots; a run is pinned to its version; a submit may name a version, else latest |
| Old code after a deploy | A breaking change is a new version; a missing version retries, then fails with a clear error; routing is pluggable |
| Registration | `workflows/` folder and the graphs in `managers/`, loaded at startup |
| States | Section 9: explicit machines in the AASM model |
| Dispatch | Publish right after commit by whoever made the run ready; the scheduler is the backup |
| Worker loss | Heartbeat timeout only; a redelivered message for a run still marked running is dropped |
| Retries | Everything retries with backoff except errors marked permanent |
| Approval | LangGraph's `interrupt` as the durable pause; first decision wins; a reject ends the run |
| Submit idempotency | Optional `Idempotency-Key` header, unique per tenant |
| Side effects | A stable key the receiver dedupes on; a switch turns dedupe off to show the window |
| Cancel | Reaches the worker on its heartbeat; kills the running node promptly |
| Cron | A `schedules` list per workflow, each entry with its own cron, tenant and input; one catch-up run after downtime; a tick is skipped while that entry's previous run is unfinished |
| Limits | Four scopes with per-tenant overrides; over a limit means waiting, never rejection |
| Out of memory | The run fails at once, no retry |
| Replay | `POST /runs/{id}/replay`; `GET /failed-runs` |
| IDs | UUIDv7 for runs; tenant ID is caller-supplied text in the request body |
| Code layout | Feature modules on a shared kernel: `core/`, `modules/<feature>/` with a fixed set of role folders, `apps/<process>/main.py` (section 20) |
| Wiring | Dependencies passed through constructors; each module builds its own objects in `<module>_module.py`, and `apps/platform.py` wires the modules once for every process |
| Interfaces, DTOs | `typing.Protocol`; frozen dataclasses |
| Operations | One small class per operation, one file each, in its module's `services/` |
| Sample data | Triage has three severity levels, low, medium and high, and only high needs approval; the second workflow is a simulated video transcode |
| Operations and tooling | Local runner for a whole graph; LLM usage log line; graceful shutdown; state-change history |

## 6. Further decisions, with my reasoning

These settle what the choices in section 5 leave open. For each one I give the decision and why I made it.

1. **The unit of work is a segment: one stretch of a run on one worker.** A worker drives the graph until something stops it: the end, an approval, a failure, a cancel, or a node that belongs to another pool or has its own concurrency limit. *Why:* consecutive nodes on the same pool run in one process with no queue hop, and the hops that do happen are exactly the points where the platform has a decision to make.
2. **A run moves between pools by stopping before a node and being published to that node's queue.** The state travels in LangGraph's checkpoint in Postgres, not in the worker. The stop uses LangGraph's run-time `interrupt_before` setting. *Why:* it needs no remote-call machinery, and a worker in any pool can resume any run. LangGraph documents that setting for stepping through a graph, so its behaviour is pinned by tests before anything is built on it (section 22).
3. **A node with a concurrency limit always runs as its own segment.** *Why:* its slot is then held for exactly that node and released when it finishes, and the limit is checked at one place, dispatch.
4. **Nodes that run in the same step must share a pool, and a limited node must run alone in its step.** A run that breaks this fails with a clear permanent error. *Why:* LangGraph runs one step in one process, so two pools cannot serve it.
5. **A reject ends the run at the platform; the graph is not resumed.** *Why:* nothing after the approval can run, so "rejected means not sent" is guaranteed by the platform rather than by each workflow's routing.
6. **Workflows ask for approval through one platform function, `request_approval(payload)`**, which wraps LangGraph's `interrupt`. *Why:* approval is a platform concept with an API, a state and a history; the function is the one place that contract is stated.
7. **Retries are the platform's, not LangGraph's.** A failed node ends the segment; the run waits in `retry_wait` and is dispatched again, and LangGraph resumes at the failed node. *Why:* the wait survives a worker crash, holds no worker while it lasts, and shows in the API. LangGraph's in-process retry has none of those.
8. **Attempts are counted per node**, in the run row, and reset when the node succeeds or the run is replayed. *Why:* a run that got past one flaky node should not start its next node with fewer tries left.
9. **Work inside a node is checkpointed with LangGraph tasks.** A unit wrapped as a task is saved when it finishes and returned from there when the node re-runs. LangGraph writes that result from a background thread a moment after the task returns, so a crash in that moment runs the one task again: tasks are at least once, and everything is saved by the end of each node. Anything with a side effect carries an idempotency key for that reason. *Why:* one checkpoint mechanism, and it is the one that already holds the graph state. Saving synchronously myself would mean a second store of results for a gap of milliseconds.
10. **`report_progress(done, total)` records where a long node has got to**, and the status API returns it. *Why:* a run that sits in one node for an hour should still show movement.
11. **The worker parent records a segment's result; the child process only runs the graph.** The parent never imports workflow code. *Why:* one place owns every state change, a broken workflow module cannot crash the worker loop, and killing the child can never leave a half-made state change.
12. **Every write from a worker carries a segment number.** It rises by one at each claim, and a write with an old number changes nothing. *Why:* a worker that was presumed dead and comes back must not overwrite the worker that replaced it.
13. **Replay resumes at the failed node and keeps every checkpoint.** *Why:* replay exists to continue after something outside the run was fixed, so repeating finished nodes would waste exactly what checkpoints protect.
14. **Graceful shutdown hands a run back without using up an attempt; a crash uses one.** *Why:* a deploy is not the run's fault. A crash has to count, or a node that kills its worker would loop forever.
15. **Timing defaults, all configurable:** heartbeat every 5 s, heartbeat timeout 30 s, cancel grace 5 s, default node timeout 300 s, default retry `{3 attempts, 1 s, factor 2, max 60 s}`. *Why:* 30 s is six missed heartbeats, enough to ride out a slow database without declaring a healthy worker dead, and short enough to watch in a demo.
16. **RabbitMQ:** one quorum queue per pool, messages carry only the run ID, a delivery limit of 5 with a dead-letter queue. *Why:* Postgres is the source of truth, so a message should not carry data that can go stale. The delivery limit is a backstop for a message that crashes a worker before it can claim the run.
17. **The API and the scheduler never import workflow code.** Everything they need about a workflow (entry nodes, each node's pool and limits, schedules) is in the snapshot stored at registration. *Why:* they stay small, and a workflow that fails to import cannot take the API down.
18. **A workflow's version covers its settings and its graph shape.** The snapshot stores a hash of the graph's nodes and edges; changing either without a new version fails registration. *Why:* a run pinned to version 1 must mean one specific flow.
19. **The simulated external service stores seen keys in its own SQLite file.** *Why:* it stands in for someone else's system. Sharing our Postgres would blur the boundary the idempotency design is about.
20. **The mock LLM is generic in `modules/llm`; triage's keyword rules live in the triage manager.** *Why:* the platform must not know about tickets or severity.
21. **A run's `result` is the graph's final state**, as JSON, capped at 256 KB. For anything larger a node writes the data where it belongs and keeps a reference in the state (the claim-check pattern). *Why:* it keeps rows and API responses small.
22. **Only the latest version's schedules are live.** Schedule rows are keyed by workflow name and schedule name, and replaced at registration from the latest version. *Why:* two versions' schedules firing at once would run the workflow twice.
23. **Limits are counted across versions of a workflow**, by name; the limit values come from the run's own pinned version. *Why:* a limit protects a shared resource, so bumping the version must not get around it.
24. **An idempotent repeat returns 200 with header `Idempotent-Replayed: true`**; a first submit returns 202. `tenant_id` defaults to `"default"` when absent. *Why:* a caller can tell a repeat from a new run without comparing IDs, which is the convention Stripe uses.
25. **OpenTelemetry exports over OTLP/HTTP**, not gRPC. *Why:* it keeps the gRPC native dependency out of the image, and the collector accepts both.
26. **Managers are discovered automatically** (every sub-package of `managers/`). *Why:* adding a workflow should mean adding a folder, with no registry to edit.
27. **State history is written by a listener inside the same transaction** as the state change. *Why:* the timeline can never disagree with the state, and the engine does not reference history code.
28. **Demo scripts are bash + curl + `docker compose`; end-to-end tests run the services as subprocesses** against testcontainers Postgres and RabbitMQ. *Why:* each demo step can be read and re-run by hand, while a test needs to kill one specific worker at one specific moment.
29. **State machines are explicit, in the AASM model** (section 9). There are two: the run, and the worker's supervision of one segment. Code fires named events and never assigns a state, and an event that is not permitted raises an error that says what is. *Why:* state hidden in flags, nullable columns and nested conditions is where race bugs live. It pays off outside the engine too: the API tells a caller which actions a run allows right now, the history reads as events, and the diagrams in the docs are generated from the same definitions the code runs on.
30. **No Bazel for now.** Tests run with pytest and one Dockerfile builds the single image every service uses. *Why:* Bazel pays off when a repo has many independently released managers; at two it would add a build language without changing what the system does.
31. **The code standard is strict by default:** basedpyright in strict mode, a wide ruff rule set with a complexity limit, deptry, 100% line and branch coverage, and no suppression comments. *Why:* a platform whose job is to stay correct under failure should have no corner its own checks skip, and a limit that is never raised is what keeps functions small.
32. **The code is laid out as feature modules on a shared kernel, with one class per file** (section 20). `core/` holds what every feature leans on and knows no feature; each feature has its own folder under `modules/` with its DTOs, table, repository, operations and routes together; each process is one `main.py` under `apps/` that only wires. *Why:* in layer packages a feature is spread over five folders and the shared files only grow, so every change touches a file someone else is also changing. With one class per file, files stay small and each has one job, a new operation is a new file plus one wiring line, and nothing existing is edited to add it. Every file name under `core/`, `modules/` and `apps/` is unique, so any class opens by name. The role folders inside a module come from one fixed set, so every module reads the same way and a test can check the layering folder by folder. I decided against a line cap on files: one class per file already bounds them, and the complexity limit keeps each function small.
33. **A graph declares its input, and the platform checks it at submit.** A graph built with `StateGraph(State, input_schema=Input)` has the JSON Schema of `Input` stored in its snapshot, shown by `GET /workflows`, and checked against every submitted input and every schedule's input. A graph without one takes any JSON object. *Why:* a caller should learn the shape of a workflow's input from the API and hear about a wrong one as a 422 at once, not as a run that fails at its first node and is charged a node attempt. LangGraph's own input schema for a graph without an input type is the whole state, with every key a later node writes marked required, so the platform keeps nothing rather than something misleading.

## 7. Defining a workflow

A workflow has two parts: the graph, in Python, and its settings, in YAML.

**The graph** lives in the workflow's manager folder and registers itself under a name and version:

```python
# managers/ticket_triage/graph.py
def after_draft(state: TriageState) -> str:        # the path depends on what the LLM said
    return "approval" if state["classification"]["severity"] == "high" else "send"

def approval(state: TriageState) -> dict:          # pauses the run durably until a human decides
    decision = request_approval({"draft": state["draft"], "classification": state["classification"]})
    return {"approved_by": decision["decided_by"]}

@workflow("ticket_triage", version=1)
def build() -> StateGraph:
    g = StateGraph(TriageState, input_schema=TriageInput)   # TriageInput: {ticket: {subject, description}}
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

Anything LangGraph can express is allowed: conditional edges, loops, and parallel branches within the limits of section 6, point 4. The `input_schema` is the shape of a run's input (section 6, point 33); a graph may leave it out and take any JSON object.

**The settings** live in `workflows/<name>.yaml`. The example shows every supported field; anything else in a file is rejected.

```yaml
name: ticket_triage
version: 1                     # must match the graph's version; bumped on every change
description: Classify a ticket, draft a reply, approve if high severity, send.
schedules:                     # optional list; each entry fires on its own
  - name: hourly-tenant-a      # unique within the file
    cron: "0 * * * *"          # UTC
    tenant_id: 7f3c1e0a        # a tenant ID, never a name
    input: {ticket: {subject: "...", description: "..."}}
concurrency:                   # optional; counts RUNS in progress
  max_runs: 20                 # this workflow, all tenants
  per_tenant:
    max_runs: 5                # default per tenant
    overrides:
      7f3c1e0a: 15             # keyed by tenant ID
defaults:                      # optional; apply to every node unless overridden
  runs_on: 1c0.5m              # a pool name: 1 core, 0.5 GB
  resources: {cpu: 250m, memory: 256Mi}
  timeout: 120s
  retry: {max_attempts: 3, initial_delay: 1s, backoff_factor: 2, max_delay: 60s}
nodes:                         # optional; only the nodes that differ from the defaults
  send:
    retry: {max_attempts: 5}
    concurrency:               # counts THIS NODE running at once
      max: 4
      per_tenant:
        max: 2
        overrides: {7f3c1e0a: 3}
```

**Node settings.** `runs_on` (one pool name), `resources` (`cpu`, `memory` in Kubernetes units; a request, not a hard cap), `retry`, `timeout`, `concurrency`. Durations are written `30s`, `5m`, `2h`.

**Pools** live in `workflows/pools.yaml`:

```yaml
pools:
  1c0.5m: {cpu: "1", memory: 512Mi}
  2c2m:   {cpu: "2", memory: 2Gi}
```

**Registration.** At setup, each YAML file is matched to the graph registered under the same name and version, validated, and stored as an immutable snapshot keyed by (name, version). The snapshot holds the resolved settings of every node, the graph's entry nodes, the JSON Schema of its input (or none), and a hash of the graph's nodes and edges. A file fails to register on any of: an unknown field; no graph registered for that name and version; a node name in the file that the graph does not have; an unknown pool; a node left with no pool; resources larger than one worker of the pool; entry nodes that break the rule in section 6, point 4; a duplicate schedule name; an invalid cron expression or duration; a schedule input that does not fit the graph's input schema. The same version with the same content is a no-op; the same version with different settings, a different graph shape or a different input schema fails ("changed without a version bump"). Snapshots are never updated or deleted.

**Adding a worker type** is one entry in `pools.yaml` and one Compose service using the worker image with `POOL=<name>`.

## 8. Architecture

```
            ┌────────┐      ┌───────────────────────────────┐
 client ───▶│  api   │─────▶│           Postgres            │
            └───┬────┘      │ runs, run steps, approvals,   │
                │           │ schedules, history, snapshots,│
                │ publish   │ LangGraph checkpoints         │
                ▼           └───────────────▲───────────────┘
            ┌──────────┐                    │
            │ RabbitMQ │   runs.1c0.5m ──▶ worker ×2 ───────┤
            │          │   runs.2c2m ────▶ worker ×1 ───────┤
            └────▲─────┘                    │               │
                 │ publish (backup)         │               ▼
            ┌────┴──────┐                   │         ┌──────────┐
            │ scheduler │───────────────────┘         │ external │
            └───────────┘                             └──────────┘
```

| Service | Job |
|---|---|
| `postgres` | The source of truth. Named volume. |
| `rabbitmq` | One quorum queue per pool plus a dead-letter queue. Management UI on 15672. |
| `setup` | One-shot: Alembic migrations, LangGraph's checkpoint tables, register workflows and schedules, declare queues. Exits. |
| `api` | The HTTP endpoints. |
| `scheduler` | Timed jobs: backup admission and dispatch, due retries, dead-worker checks, cron ticks, republishing lost messages. |
| `worker-1c0.5m` (2 replicas), `worker-2c2m` (1 replica) | Consume their pool's queue, one run at a time, the graph in a child process. Pool names follow the pattern cores `c` memory-in-GB `m`. |
| `external` | The simulated external service, with fault switches and key-based dedupe. |
| `lgtm` | `grafana/otel-lgtm`: Grafana, Loki, Tempo, Prometheus. |

**Principle: the database decides, the broker only delivers.** A message is `{run_id}`. Every state change is a guarded `UPDATE ... WHERE state = <expected>`; whoever loses that race drops its work. Duplicate or stale messages are therefore harmless.

**The life of one run.** Submit inserts the run. Once the workflow's limits admit it, it is published to the queue of its first node's pool. A worker claims it and its child process drives the graph; LangGraph saves a checkpoint after each node. The segment ends when the graph finishes, pauses for approval, fails, or reaches a node that needs another pool or its own limit slot; the worker records which, and the run is dispatched again if there is more to do.

## 9. State machines

Every `state` column in the system is owned by an explicit state machine in the AASM model: a fixed set of states, named events, and for each event the states it may fire from and the state it leads to. Nothing writes a state directly. Code fires an event; the machine either gives the target state or raises `InvalidTransition`, naming the event, the current state and the events that are permitted there. The change is then written as one guarded `UPDATE ... WHERE state = <current>`, so of two racing writers only one succeeds. Each successful event is recorded in `state_history` under its name.

A machine is data (`core/statemachine`), so it can be asked which events are permitted in a state. That is where the API's `available_actions`, the `GET /state-machines` endpoint and the diagrams in `docs/state-machines.md` come from.

There are two machines: the run, and the worker's supervision of one segment. Nothing else has a lifecycle. A run step is the record of a node having run. An approval is the record of an `approve` or `reject` event. A checkpoint and an idempotency key are write-once values. A schedule entry exists or does not.

### Run machine

| State | Meaning |
|---|---|
| `queued` | Accepted; waiting for one of its workflow's run slots |
| `ready` | May run its next node; waiting for a node slot and to be sent to a pool |
| `dispatched` | Its message is on a pool's queue, waiting for a worker |
| `running` | A worker is executing nodes |
| `retry_wait` | A node failed; waiting for its retry time |
| `awaiting_approval` | Paused for a human |
| `cancelling` | Kill requested, child still stopping |
| `succeeded` | The graph finished (final) |
| `failed` | Retries used up or a permanent error. This is the failed-runs list (`GET /failed-runs`); only `replay` leaves it |
| `rejected` | A human said no (final) |
| `cancelled` | Stopped by cancel (final) |

| Event | From | To | Fired by | Sets |
|---|---|---|---|---|
| `admit` | queued | ready | `AdmitRuns`, when the workflow-level limits allow | `pool` (the pool of `segment_nodes`) |
| `dispatch` | ready | dispatched | `DispatchRuns`, when the node-level limits allow | `dispatched_at` |
| `claim` | dispatched | running | `ClaimRun` | `segment + 1`, `worker_id`, `heartbeat_at`, `started_at` on the first claim |
| `hand_off` | running | ready | `CompleteSegment`: the graph stopped before a node that needs another pool or its own slot | `pool`, `segment_nodes`; clears the segment's attempts |
| `pause_for_approval` | running | awaiting_approval | `CompleteSegment`: the graph paused | `approval_request` (with the ID LangGraph gave the pause); clears any earlier `resume` and the segment's attempts |
| `succeed` | running | succeeded | `CompleteSegment`: the graph finished | `result`, `finished_at` |
| `schedule_retry` | running | retry_wait | `CompleteSegment`: a retryable failure with attempts left | `error`, `retry_at`, the node's attempt count (the segment's when no node was running) |
| `fail` | running | failed | `CompleteSegment`: permanent failure, attempts used up, out of memory | `error`, `finished_at` |
| `release` | running | ready | `CompleteSegment`, on graceful shutdown | clears `worker_id` |
| `request_cancel` | running | cancelling | `CancelRun` | |
| `confirm_cancel` | cancelling | cancelled | `CompleteSegment`, or the dead-worker check | `finished_at` |
| `retry_due` | retry_wait | ready | the due-retries job | clears `retry_at` |
| `approve` | awaiting_approval | ready | `DecideApproval` | `resume` (the decision and the ID of the pause it answers), clears `approval_request` |
| `reject` | awaiting_approval | rejected | `DecideApproval` | `finished_at`, clears `approval_request` |
| `cancel` | queued, ready, dispatched, retry_wait, awaiting_approval | cancelled | `CancelRun` | `finished_at`, clears `approval_request` |
| `replay` | failed | queued | `ReplayRun` | clears `error`, `finished_at` and the attempt counts, the segment's included; keeps `segment_nodes` |

A dead worker fires the same `schedule_retry` or `fail` as any other failure, with the error `worker_lost`.

A run is *finished* in `succeeded`, `failed`, `rejected` or `cancelled`. Three of those are final; `failed` is finished but replayable. A run is *in progress*, and holds one of its workflow's run slots, in `ready`, `dispatched`, `running`, `retry_wait` or `cancelling`. A run waiting for approval holds no slot. A run holds a node's slot while it is `dispatched`, `running` or `cancelling` for a segment that starts at that node.

### Worker supervision machine

While a worker runs one segment it is in one of four states, held in memory: `starting` (claimed, child being launched), `running` (child alive), `stopping` (child told to stop, for a reason) and `done`. The events are `child_started`, `child_exited`, `stop` and `child_stopped`. A stop carries one of four reasons: `timeout`, `cancel`, `lost` or `shutdown`. What gets recorded for the run is a table, not branching code:

| How the segment ended | Recorded as |
|---|---|
| The child reported the graph finished | `succeed` |
| The child reported a pause for approval | `pause_for_approval` |
| The child reported a stop before a node of another pool, or a limited node | `hand_off` |
| The child reported a node failure | `schedule_retry` or `fail`, from the error and the node's retry settings |
| The child exited with no report | a retryable failure, `no_result` |
| The child was killed by the kernel for memory | a permanent failure, `out_of_memory` |
| The child was killed some other way | a retryable failure, `killed` |
| Stopped for `timeout` | a retryable failure, `timeout` |
| Stopped for `cancel` | `confirm_cancel` |
| Stopped for `lost` | nothing; another worker owns the run |
| Stopped for `shutdown` | `release` |
| Stopped for `shutdown` or `timeout`, after the child reported a pause | `pause_for_approval` |

The last row covers a child that exited with its report between two of the parent's polls: LangGraph has saved that pause, and releasing the run would throw the report away.

## 10. Data model

Six tables of ours, managed by Alembic, plus LangGraph's checkpoint tables, created by its own `setup()`. IDs are UUIDv7 (`uuid.uuid7()`), timestamps are `timestamptz`. Each table's SQLAlchemy model lives in the `models/` folder of the module that owns it: `workflow_versions` and `schedules` in `modules/workflows`; `runs`, `run_steps`, `approvals` and `state_history` in `modules/runs`. The declarative base is in `core/database`, and `migrations/env.py` imports every model file so Alembic sees all six.

- **`workflow_versions`**: `name`, `version` (primary key together), `settings` (JSON: the resolved settings of every node, the entry nodes, schedules, limits, the input schema), `graph_hash`, `content_hash`, `loaded_at`.
- **`runs`**: `id`, `workflow_name`, `workflow_version`, `tenant_id`, `state`, `input`, `result`, `error`, `idempotency_key`, `request_hash`, `trigger` (`api` or `cron`), `schedule_name`, `schedule_fire_at`, `pool`, `segment_nodes`, `segment`, `worker_id`, `heartbeat_at`, `current_nodes`, `step_started_at`, `progress`, `node_attempts`, `segment_attempts`, `retry_at`, `approval_request`, `resume`, `dispatched_at`, `traceparent`, `created_at`, `started_at`, `finished_at`. Unique on (`tenant_id`, `idempotency_key`) where the key is set. Unique on (`workflow_name`, `schedule_name`, `schedule_fire_at`) where the trigger is `cron`.
- **`run_steps`**: `id`, `run_id`, `node`, `attempt`, `outcome` (`succeeded`, `failed` or `paused`), `error`, `pool`, `worker_id`, `started_at`, `finished_at`. One row is appended each time a node finishes. It is a record, not a state.
- **`approvals`**: `id`, `run_id`, `node`, `payload`, `decision`, `decided_by`, `comment`, `response`, `requested_at`, `decided_at`. One row is written when a gate is decided. `response` is the JSON object an approver sent with an approve; a reject keeps none.
- **`schedules`**: `workflow_name`, `name` (primary key together), `cron`, `tenant_id`, `input`, `next_fire_at`.
- **`state_history`**: `id`, `run_id`, `event`, `from_state`, `to_state`, `at`, `detail` (JSON: segment, node, worker, error summary).

The run row carries the platform's view of a run. The graph's own state, and the saved result of every node and task, live in LangGraph's checkpoint tables under the run ID as the thread ID.

## 11. Operations

Each is one class in the `services/` folder of the module that owns it, one file per operation, with one `execute()` method that owns its transaction. Most are in `modules/runs` (`SubmitRun`, `ClaimRun`, `HeartbeatRun`, `CompleteSegment`, `DecideApproval`, `CancelRun`, `ReplayRun`); `AdmitRuns` and `DispatchRuns` are in `modules/dispatch` and `FireSchedules` in `modules/schedules`. Dependencies (repositories through a unit of work, the producer, policies, listeners) are passed to the constructor.

**`SubmitRun`**
1. Resolve the workflow version: the named one, else the latest. Unknown is a 404.
2. If an idempotency key is given, look up (tenant, key). Found with the same request hash: return that run. Found with a different hash: conflict (422). The unique index settles a race between two first submits.
3. If the version has an input schema, check the input against it; an input that does not fit is a 422 that says where and what, and no run is created. This comes after the repeat check, so a repeat still gets its first run after a stricter version is loaded.
4. Insert the run as `queued`, with `segment_nodes` set to the version's entry nodes. The insert is a shared helper, `create_run`, so that `FireSchedules` can create a run inside its own transaction.
5. After commit, call `AdmitRuns` for the workflow.

**`AdmitRuns`**: for a workflow's `queued` runs, oldest first, take the advisory locks of the workflow-level limits, count the runs in progress, and fire `admit` on each run that fits. After commit, call `DispatchRuns`.

**`DispatchRuns`**
1. Select `ready` runs, oldest first.
2. For each, if its segment starts at a node with a limit, take that limit's advisory locks and count the runs holding the node's slot. Within limits: fire `dispatch`.
3. Commit, then publish each of those runs to the queue of its `pool` with publisher confirms. The queue name comes from the `Router`.

A publish that fails after the commit leaves a run `dispatched` with no message; the scheduler's republish job covers that.

**`ClaimRun`** (called by the worker for each message): fires `claim`, setting `segment + 1`, `worker_id` and `heartbeat_at`. No row changed means the message is stale or a duplicate: acknowledge and drop it.

**`HeartbeatRun`**: `UPDATE runs SET heartbeat_at = now() WHERE id = ? AND segment = ? AND state = 'running'`, returning the current node's start time. No row changed tells the worker it no longer owns the run; it re-reads the state to learn whether that is a cancel or a takeover.

**`CompleteSegment`**: takes the run ID, the segment number and an outcome, and fires the matching event from the table in section 9, guarded on the segment number. A node failure asks the retry policy, with that node's settings and attempt count, whether to wait or fail. Afterwards it calls `DispatchRuns` (the run may be ready again) and, when the run left "in progress", `AdmitRuns`.

**`DecideApproval`**: fires `approve` or `reject` on the run, which only succeeds from `awaiting_approval`, and writes the approval record with the request's payload. A second decision, or a run not awaiting approval, is a 409. An approve stores the decision as `resume` and calls `DispatchRuns`. A reject ends the run.

**`CancelRun`**: a finished run is a 409. A `running` run gets `request_cancel`; any other unfinished run gets `cancel` and is done.

**`ReplayRun`**: only for a `failed` run (else 409). Fires `replay`, which makes the run `queued` again with its attempt counts cleared and its `segment_nodes` kept, then calls `AdmitRuns` for the workflow. A failed run holds no run slot, so the replay waits for one under the workflow-level limits like any other run; admission keeps its `segment_nodes` and so the same pool, and the graph resumes at the failed node.

**`FireSchedules`**: section 14.

**Scheduler jobs.** Each is a class with a name, an interval and a `run()` method; the scheduler loop calls whichever is due.

| Job | Every | Does |
|---|---|---|
| Backup admit and dispatch | 1 s | `AdmitRuns` and `DispatchRuns` for everything waiting |
| Due retries | 1 s | `retry_wait` with `retry_at` passed becomes `ready` |
| Dead-worker check | 5 s | `running` with a stale heartbeat fails as `worker_lost` (retryable); `cancelling` with a stale heartbeat becomes `cancelled` |
| Cron | 5 s | `FireSchedules` |
| Republish | 15 s | For a pool whose queue is empty, republishes runs that have been `dispatched` for over 30 s |
| Dead letters | 5 s | Takes each message off `runs.dead`, logs `run_dead_lettered` with the run ID and the run's state, counts it and acks it. It changes no run: a run still `dispatched` is republished by the job above |

All selects use `FOR UPDATE SKIP LOCKED` and all changes are guarded, so a second scheduler instance would not corrupt anything; one instance is what is tested.

## 12. Running a segment

**Worker loop** (`modules/workers/services/run_worker.py`, started by `apps/worker/main.py`), one run at a time, `prefetch_count=1`:

1. Receive a message; `ClaimRun`. Stale: acknowledge, next.
2. Start the child with `--run-id ... --segment ... --pool ... --report-file ... --parent-pid ...`, as the leader of its own session and process group. By default it is forked from the worker's segment server (below); with `SEGMENT_LAUNCHER=subprocess` it is a fresh `python -m apps.segment.main`.
3. Babysit once a second:
   - service the RabbitMQ connection (keeps AMQP heartbeats alive);
   - every 5 s, `HeartbeatRun`. If it reports the run is `cancelling`, stop the child (SIGTERM to the group, 5 s grace, SIGKILL). If the run was taken over, stop the child and drop the work. If heartbeats have been failing for as long as the heartbeat timeout, assume the run is lost and do the same;
   - if the node now running has passed its `timeout`, stop the child;
   - if SIGTERM was received, stop the child.
4. When the child exits, read its report and call `CompleteSegment` with the outcome from the table in section 9. A child killed by the kernel for memory (the cgroup's `oom_kill` counter rose) is a permanent `out_of_memory` failure.
5. Acknowledge the message only after the outcome is recorded.

These steps are the supervision machine of section 9. The worker keeps that state explicitly and looks the outcome up in its table; it does not branch on flags.

**Child process** (`apps/segment/main.py`, which runs `modules/workers/services/segment_runner.py`):

1. Import the managers and build the graph registered for the run's workflow and version. A missing one is a retryable `workflow_version_not_available` error.
2. Compile it with LangGraph's `PostgresSaver`; the thread ID is the run ID.
3. Read the checkpoint to decide the input: no checkpoint means a fresh run, so pass the run's `input`; a pending pause plus a stored `resume` for that same pause (matched on the ID LangGraph gives each pause) means pass that decision; a pending pause with no decision for it means the platform never recorded it (the worker died after LangGraph saved the pause and before the report), so do not run the graph and report the pause again; anything else means continue, so pass nothing.
4. Work out where this segment must stop: before every node that belongs to another pool or has a limit, except the nodes it is starting at; and after every limited node.
5. Stream the graph with those stops and `durability="sync"`. As each node starts, record it on the run row (`current_nodes`, `step_started_at`); as each finishes, append a `run_steps` row. Every write is guarded on the segment number.
6. When the stream ends, read the checkpoint again and write a report: finished with the final state; paused with the approval payload; stopped with the next nodes (`CompleteSegment` looks their pool up in the snapshot); or failed with the node and the classified error.

A watchdog thread ends the child if its parent process disappears, so a killed worker never leaves a graph running on its own.

**Segment server** (`apps/segment_server/main.py`, running `modules/workers/services/fork_server.py`). Starting Python and importing LangGraph, LangChain and the platform takes about 3 s, which a fresh process per segment paid every time, so a two-segment run spent about 6 s just starting. Each worker therefore starts one segment server, which imports `apps.segment.main` once and then forks a child per segment. This changes the original design, in which every segment was a new process started from scratch; the child's contract stays the same:

- The server only imports. It reads no settings, opens no connection and starts no thread (it refuses to fork if a thread exists), so nothing a child must not share crosses the fork. Each child sets up logging and telemetry, imports the managers, and opens its engine and checkpointer itself.
- The worker waits for the server's ready line before it takes any run, so no segment start waits on the imports while a run is held and heartbeats are due.
- The child calls `setsid` before the server answers with its PID, so the worker signals the child's group, grandchildren included, exactly as before.
- The child's parent is the server, so `--parent-pid` names the server. The server leaves the moment the worker's request pipe closes, so a dead worker still orphans the child, which exits 71 within a second or so.
- The server reaps the child; the worker's `poll` asks it over the pipe and gets the exit code (negative for a signal). If the server dies, the worker kills the child's group, counts it as killed, and starts a new server for the next segment. A server silent past a long reply timeout is killed the same way.
- The child returns from the fork loop into the app and exits through the normal interpreter exit, so its exit handlers (the telemetry flush) run as in a fresh process. A fault point still exits 70.

On macOS the Objective-C runtime refuses class set-up in a forked child; the server is single-threaded when it forks, so the launcher turns that check off for it (`OBJC_DISABLE_INITIALIZE_FORK_SAFETY`), and the same code runs there and in the Linux containers.

**Inside a node.** A node is a plain function of the graph state. Three platform functions are available to it:

- `request_approval(payload)` pauses the run until a human approves, and returns the decision `{decision, decided_by, comment, response}` (section 6, points 5 and 6). `response` is whatever JSON object the approver sent, or null; the platform never looks inside it, so a workflow can take an edited draft or an outcome there.
- `report_progress(done, total, note=None)` records how far a long node has got.
- `run_context()` returns the run ID, tenant ID, node name, the node's attempt number and a logger, and gives `idempotency_key` (`"{run_id}:{node}"`, the same on every attempt) and `fault_point(name)`.

Work that must not repeat goes in a LangGraph task:

```python
@task
def call_llm(prompt: str) -> dict: ...            # saved when it finishes

def draft(state: TriageState) -> dict:
    reply = call_llm(prompt_for(state)).result()   # a re-run of the node gets the saved reply
    return {"draft": clean(reply)}                 # if clean() fails, the LLM is not called again

def transcode(state: VideoState) -> dict:
    chunks = state["chunks"]
    for i, chunk in enumerate(chunks):
        encode(chunk).result()                     # `encode` is a task: killed at 7, resumes at 7, or at 6 if 6 was not saved yet
        report_progress(i + 1, len(chunks))
    return {"encoded": len(chunks)}
```

**Errors.** A node fails permanently on `PermanentError` (raised on purpose by workflow code), a validation error, an HTTP 4xx other than 408 and 429, out of memory, or an exception carrying an integer `status_code` of 400, 401, 403, 404 or 422, which is how the LLM providers' SDKs report a refused request. Everything else retries, including a provider's 408, 409, 429 and 5xx and its connection and timeout errors. The classifier runs in the child, where the exception object exists: the default rules in one class, and the provider status in a second class that wraps it and can only make a result permanent, so the platform needs no provider's SDK.

**Retry delay.** `min(max_delay, initial_delay × backoff_factor^(attempt−1))`, multiplied by a random factor between 0.5 and 1. `max_attempts` counts the first try and is per node. A worker crash uses up an attempt of the node that was running, which is what stops a node that keeps killing its worker from looping forever. A failure with no node running (before the first node, between two, or after the last) uses up an attempt of the segment instead, counted in `segment_attempts` under the retry settings of the first node the segment started at: no node failed, so none gets a failed step or an attempt, but the segment cannot loop forever either. A hand-off or a pause starts that count afresh.

## 13. Concurrency limits

Four limits, each optional, each one small rule class behind a `LimitRule` protocol:

| Rule | Counts | Key |
|---|---|---|
| Workflow | runs in progress | workflow name |
| Workflow per tenant | the same, for one tenant | workflow name + tenant ID |
| Node | runs holding that node's slot | workflow name + node name |
| Node per tenant | the same, for one tenant | workflow name + node name + tenant ID |

"In progress" and "holding a node's slot" are defined in section 9. A per-tenant limit is the override for that tenant ID if one exists, else the default.

Enforcement is inside the transaction that admits or dispatches a run: take a Postgres advisory lock per applicable key, in sorted order, count, compare, then fire the event. Counting comes from the run rows themselves, so there is no counter to leak when a worker dies.

Over a limit means waiting: a run stays `queued` for a workflow limit and `ready` for a node limit. First come, first served per limit; a run blocked by its tenant's limit does not block others behind it. Waiting for approval holds no slot, so a run resuming after approval can briefly push a workflow over its run limit.

## 14. Cron

A workflow's `schedules` list becomes one row per entry in the `schedules` table, keyed by workflow name and schedule name, not by version. Each entry has its own cron, tenant and input, which is how one workflow runs on a schedule for several tenants. At registration the workflow's rows are replaced from the latest version's list, and removed if that version has none, so an older version's schedules stop firing as soon as a newer version is loaded. An entry's `next_fire_at` is recomputed only when its cron text changes. Cron runs start on the latest version. All times are UTC.

`FireSchedules`, in one transaction: lock rows whose `next_fire_at` has passed (`FOR UPDATE SKIP LOCKED`). For each, unless that same entry still has an unfinished run, create a run with the shared `create_run` helper, with `trigger = cron`, the entry's tenant and input, `schedule_name` and `schedule_fire_at`. Then set `next_fire_at` to the first tick after now. After the commit, call `AdmitRuns`.

- **Exactly one run per tick** is guaranteed by the unique index on (`workflow_name`, `schedule_name`, `schedule_fire_at`); the row lock only saves work.
- **Missed ticks:** moving `next_fire_at` to the first tick after now gives exactly one catch-up run per outage.
- **Overlap:** a tick is skipped while that entry's previous run is unfinished. Entries do not block each other, and a failed run does not block the next tick.

## 15. Reliability semantics

**Queue semantics.** Delivery is at least once. Messages are persistent, published with confirms to quorum queues, and acknowledged only after the outcome is in Postgres. A duplicate or stale message fails the claim and is dropped. A message that crashes a worker before the claim more than five times goes to the dead-letter queue: with the delivery limit at 5, it is dead-lettered on its sixth delivery.

**Crash recovery.** A killed worker stops heartbeating; after 30 s the dead-worker check fails the attempt as `worker_lost` and the run retries with backoff. The next worker resumes from LangGraph's checkpoint: nodes that finished are not run again, and inside the interrupted node every task whose result was saved returns it. Only a task that finished in the moment before the crash can run again. The copy of the message RabbitMQ redelivers the moment the connection drops is dropped as stale, because the run is still `running`.

**Lost wake-ups.** If a process dies between committing an outcome and dispatching the run again, the backup job dispatches it. If it dies between committing a dispatch and publishing, the republish job publishes.

**Zombie workers.** A worker presumed dead that comes back writes with an old segment number, and those writes change nothing.

**Idempotent submit.** `Idempotency-Key`, unique per tenant, enforced by a unique index.

**External side effects.** Triage's `send` node posts with header `Idempotency-Key: {run_id}:send`, the same on every attempt, inside a LangGraph task. The simulated service remembers keys and answers a repeat with the first response.

- Crash after the service accepted the call but before the task's result was saved: the retry sends again with the same key, and the service dedupes. One delivery.
- **The remaining window:** if the receiver does not dedupe, that same crash produces two deliveries. No bookkeeping on our side can close it. The demo turns the service's dedupe off to show exactly that, and the README states it.

**Poison runs.** Attempts are counted per node in Postgres, so a node that always fails, or always kills its worker, ends the run `failed` after `max_attempts`.

## 16. Observability

- **Logs:** structlog, JSON, one event per line. `run_id`, `tenant_id`, `workflow`, `node` and `attempt` are bound once and appear on every line, along with `trace_id` and `span_id`. Loggers come from `core.logging.setup_logger(__name__)`. Standard-library loggers (uvicorn's access and error lines, the exporters) and an uncaught exception go through the same JSON. Each submit logs `run_submitted` and each state change `run_state_changed`, written by the transitioner.
- **LLM usage:** one `llm_usage` line and metric per LLM call with model, token counts, run ID and node.
- **Traces:** one trace per run. The trace context is stored on the run row and carried in message headers, so the API request, every segment, and anything after an approval or replay join the same trace. A database query or HTTP call outside any span (the scheduler's polling, a worker's claim) is not traced. Each process is a service (`api`, `scheduler`, `worker`, `segment`) in the `SERVICE_NAMESPACE` namespace.
- **Metrics:** runs submitted; run events by name and the state they lead to; node duration; segment duration, timed by the worker; queue wait (dispatched to claimed); retries; LLM calls and tokens; dead-lettered messages.
- **Progress:** `GET /runs/{id}` returns the nodes that have run, the node running now, and the latest `report_progress` from it.
- **History:** every event fired on a run is a row in `state_history` under the event's name, and `GET /runs/{id}` returns the timeline.
- **Listeners:** history and metrics are `StateChangeListener` classes called by the transition function. The engine does not know them by name.
- **Viewer:** everything is exported over OTLP/HTTP to the `lgtm` container; Grafana on port 3000, with one provisioned dashboard of these metrics.

## 17. HTTP API

| Method and path | Purpose |
|---|---|
| `POST /runs` | Submit. Body `{workflow, version?, tenant_id?, input}`; optional `Idempotency-Key` header. `202` with `{run_id, state, workflow, version, tenant_id, created_at}` and a `Location` header; `200` plus `Idempotent-Replayed: true` for a repeat. |
| `GET /runs/{id}` | State, result, error, `available_actions` (which of cancel, approve, reject and replay the run allows right now), the steps that have run, the node running now and its progress, the pending approval request, past approvals, the history timeline. |
| `GET /runs` | List, newest first. Filters `workflow`, `state`, `tenant_id`; `limit` (default 50, max 200); `cursor` (the last run ID seen). |
| `POST /runs/{id}/approval` | `{decision: "approve" | "reject", decided_by, comment?, response?}`. `response` is any JSON object, stored with the approval and handed to the paused node on approve; a reject ignores it. |
| `POST /runs/{id}/cancel` | Request cancel. `202`. |
| `POST /runs/{id}/replay` | Resume a failed run at the node that failed. `202`. |
| `GET /failed-runs` | Failed runs with workflow, node, attempt and last error. Filters `workflow`, `tenant_id`; cursor. |
| `GET /workflows` | Registered workflows, their versions, latest, nodes with their pools, schedules, and each version's `input_schema` (JSON Schema, or null when any object is taken). |
| `GET /state-machines` | The run machine as data: states, events, and where each event leads from and to. |
| `GET /healthz`, `GET /readyz` | Process alive; Postgres and RabbitMQ reachable. |

Errors use one JSON shape (RFC 9457 problem details): 404 unknown run, workflow or version; 409 wrong state (second approval, cancel of a finished run, replay of a run that is not failed), with the current state and the actions that are allowed in the body; 422 invalid body, an input that does not fit the version's input schema, or an idempotency key reused with a different body. FastAPI's `/docs` page carries example requests and responses for every endpoint.

## 18. Extension map

For each thing left out, what a new class or file implements. None needs an edit to an existing class.

| To add later | New class or file for | Built today |
|---|---|---|
| A new workflow | a graph function and a YAML file in a new manager folder | triage, video transcode |
| A new worker type | a `pools.yaml` entry and a Compose service | `1c0.5m`, `2c2m` |
| Another way to start a segment | `ChildLauncher` | the preloaded segment server, a fresh subprocess |
| Dynamic fan-out, sub-graphs, loops | LangGraph itself, inside a graph (`Send`, subgraphs, cycles) | whatever a graph uses |
| A retry curve or error rule | `RetryPolicy`, `ErrorClassifier` | exponential backoff; the rules in section 12 |
| A new limit (rate per window, per pool) | `LimitRule` | the four in section 13 |
| Version-aware or label routing | `Router` | one queue per pool |
| Webhooks, completion callback, audit | `StateChangeListener` | history, metrics |
| Event or webhook triggers | a new caller of `SubmitRun` | API route, cron job |
| Timed behaviour (approval expiry, escalation) | a scheduler job | the five in section 11 |
| Another broker (Pulsar, SQS) | `Producer`, `Consumer` | RabbitMQ |
| Another checkpoint store | a LangGraph checkpointer class | Postgres |
| Consul, AWS Secrets Manager | a pydantic-settings source | env file |
| Another LLM, a fallback list | `ChatModelFactory` | `init_chat_model`, mock |
| Auth | a FastAPI dependency | none |
| A new command (pause, resume) | a new file in `modules/runs/services/`, plus rows in the run machine | section 11 |
| A new feature | a new folder under `modules/` with the role folders it needs, and one line in `apps/platform.py` | the modules of section 20 |

Where a module's `<module>_module.py` or `apps/platform.py` gains a line for a new rule, listener, job or operation, that line is wiring, not a change to a class. Likewise, a new state or event is new rows in a machine's definition, which is data; no logic changes.

## 19. Deploys and versions

- A workflow version is a pair: the settings snapshot in Postgres and the graph registered in code under the same name and version. A run is pinned to the version it started on; a replay, or a run resuming after days waiting for approval, uses that same version even after newer ones are loaded.
- The rule that keeps old runs working: a breaking change to a flow gets a new version, and the old graph function stays in the codebase, registered under its old version, while runs on it may still be resumed or replayed.
- If a run needs a version the workers no longer carry, the segment fails as `workflow_version_not_available`, retries with backoff (which covers a rolling deploy where old and new workers overlap), then ends `failed` with that reason. Replay works again once the code is redeployed.
- A change inside a node that keeps the graph's shape and its input type is not a new version; the node's code is whatever the deployed workers carry. The stored input schema includes the input type's class names and docstrings, so editing those is a new version too.
- The full answer, old and new worker builds running side by side with version-aware queues, is deployment work left out of scope. It is a new `Router` class (queue per pool and version) plus worker configuration; nothing in the engine changes. The README explains this.

## 20. Code layout, conventions and build

The code is laid out as feature modules on a shared kernel, the way a NestJS app is split into modules or a Rails app into components. There is no `dagrunner` Python package and no layer packages: a feature's DTOs, table, repository, operations and routes sit together under one folder, and each file holds one thing.

```
dagrunner/
  core/                the shared kernel; no business features
    errors/            base_error.py (BaseError), invalid_entity_error.py, problem_schema.py (Problem)
    types/             ids.py (RunId, TenantId, new_run_id), json_value.py (JsonValue, JsonObject)
    config/            Settings
    logging/           setup_logger, bind_context, configure_logging
    clock.py           Clock, SystemClock
    statemachine/      the generic machine: transition.py, state_machine.py, errors/
    database/          engine, declarative base, JSON codecs, the transaction (UnitOfWork), errors/
    broker/            RabbitMQ client, producer, consumer, topology, queue names, message codec, errors/
    process/           ShutdownFlag and the SIGTERM handler, HealthFile
  modules/
    retry/             RetrySettings, ExponentialBackoff, DefaultErrorClassifier, PermanentError
    workflows/         settings files and pools, the @workflow registry, snapshots, the step rule,
                       RegisterWorkflows, the workflow_versions and schedules tables
    runs/              runs, run steps, approvals and state history: DTOs, RunState, the run machine, the
                       Transitioner, HistoryListener, one service per operation, RunQueries, the run routes
    dispatch/          the four limit rules, LimitGate, AdmitRuns, DispatchRuns, the router, advisory
                       locks, RepublishDispatched
    schedules/         FireSchedules, the cron job, the scheduler loop and the Job protocol
    graph/             request_approval, report_progress, run_context, shape_of, the checkpointer, the
                       local runner
    workers/           the segment runner, the supervision machine, the worker loop, ReapDeadWorkers
    llm/               ChatModelFactory, the mock model, usage logging
    telemetry/         OpenTelemetry setup, trace context, metrics, MetricsListener
  apps/
    platform.py        Platform and build_platform: every module wired once, shared by every process
    postgres_unit_of_work.py   the concrete unit of work holding every repository
    api/ scheduler/ worker/ segment/ segment_server/ setup/ health/    main.py in each: one entry point per process
  managers/
    ticket_triage/     __main__.py, graph.py, nodes.py, prompts.py, schemas.py, mock_llm.py, settings.py, tests/, README.md
    video_transcode/   __main__.py, graph.py, nodes.py, tests/, README.md
  external/            the simulated external service
  workflows/           ticket_triage.yaml, video_transcode.yaml, pools.yaml
  migrations/          Alembic
  docker/  scripts/  docs/  tests/e2e/  tests/fuzz/  tests/support/
  .claude/             settings, hooks, rules, skills, agents (section 27)
  .githooks/  .devcontainer/  .config/wt.toml
  CLAUDE.md  openapi.json  docker-compose.yml  Makefile  pyproject.toml  README.md
```

`apps/segment` is the worker's child process (section 12): it is the one app that imports `managers`, which is why it is separate from `apps/worker`. `apps/segment_server` is the process a worker forks those children from; it imports `apps.segment.main` and nothing else, and the managers are still imported in each child. `apps/health` is the command the containers run as their health check.

**Module order.** Modules import only modules below them in this list, and `core` imports no module:

`core` ← `retry` ← `workflows` ← `runs` ← `dispatch`, `schedules`, `graph`, `telemetry` ← `workers`, `llm`; `apps` and `managers` on top. `llm` sits above `telemetry` because the usage logger counts on its metrics.

Where a module below has to call one above it (`SubmitRun` admitting a run, `CompleteSegment` dispatching one), the call is a constructor argument, as section 11 already has it. Two placements follow from the order. Approvals and state history are part of `runs`: a run carries its approval request, an approval and a history row are each the record of a run event (section 9), they are typed by `RunState` and `RunEvent`, and the run detail lists both, so as separate modules they would import `runs` and be imported by it. The `schedules` table belongs to `workflows`, because registration rewrites it, and `modules/schedules` is what fires its entries.

**A module's shape.** Every module uses only the role folders it needs, from one fixed set, shown here for `runs`:

```
modules/runs/
  __init__.py              thin: names only, no heavy imports
  runs_module.py           wiring: builds this module's objects
  README.md
  dto/          run_dto.py  run_step_dto.py  run_update_dto.py  segment_outcome_dto.py  ...
  enums/        run_state.py (RunState and the IN_PROGRESS, FINISHED and NODE_SLOT sets)  run_event.py
  machines/     run_machine.py
  models/       run_model.py  run_step_model.py  approval_model.py      SQLAlchemy only
  repositories/ run_repository.py  run_step_repository.py  ...           return DTOs only
  services/     submit_run_service.py  claim_run_service.py  heartbeat_run_service.py
                complete_segment_service.py  cancel_run_service.py  replay_run_service.py  ...
  routers/      runs_router.py                                           FastAPI
  schemas/      submit_body.py  run_detail.py  ...                       pydantic, in and out
  protocols/    run_repository_protocol.py  runs_unit_of_work_protocol.py  ...
  errors/       base_error.py (RunsError(BaseError))  run_not_found_error.py  ...
  constants/    only real tunables, if any
  tests/
```

| Role folder | Holds |
|---|---|
| `dto/` | Frozen dataclasses: what repositories return and services pass around |
| `enums/` | `StrEnum`s, with the sets derived from them |
| `machines/` | State machine definitions (section 9) |
| `models/` | SQLAlchemy models: the database layer and nothing else |
| `repositories/` | Postgres repositories; each maps a model to a DTO and never returns a model |
| `services/` | The module's logic: one operation class (one `execute()`), one rule or one function per file |
| `routers/` | FastAPI routes; each maps a DTO to a schema |
| `schemas/` | Pydantic models for data entering or leaving the process: HTTP bodies, and the YAML settings files in `workflows` |
| `protocols/` | A `typing.Protocol` for each concrete class, and the narrow unit of work the module reads |
| `errors/` | `base_error.py` with `<Module>Error(BaseError)`, and one file per concrete error |
| `constants/` | Real tunables only |
| `tests/` | The module's tests |

Beside the role folders sit three files. `__init__.py` is thin: it re-exports names, and importing it never loads SQLAlchemy, FastAPI or LangGraph, so a pure rule can be imported without dragging the database in; models, repositories, routers and LangGraph-bound services are imported by their file path. `<module>_module.py` builds the module's objects from what it is given, and `apps/platform.py` calls each in the module order. `README.md` says what the module is for, its public names and its extension point.

A new operation is a new file in `services/` and one line in `<module>_module.py`. A new feature is a new folder under `modules/` and one line in `apps/platform.py`.

`core/` packages use the same role folder names where they need one (`errors/`, `protocols/`, `dto/`) and keep their adapters as flat files, because they are infrastructure rather than features.

**Conventions.**

- One public class per file. A file is named after what it holds (`submit_run_service.py`, `run_dto.py`, `run_not_found_error.py`), and no two files under `core/`, `modules/` and `apps/` share a name, so any of them opens by name. (The managers each have a `graph.py` and `nodes.py` on purpose: a manager is a folder of the same shape.)
- DTOs, models and schemas are three different things. A DTO is a frozen dataclass, internal, and is what a repository returns and a service passes on. A model is the database layer only. A schema is what crosses HTTP or a settings file. Repositories map a model to a DTO; routers map a DTO to a schema; services never see either end.
- Errors. Every error inherits `core.errors.BaseError`, which carries `type`, `message`, `permanent`, `node` and `traceback`. Each module's errors live in its `errors/` folder: `base_error.py` defines `<Module>Error(BaseError)` and every concrete error has its own file with its `type`, default message and initializer. There are no `exception.py` files, and no built-in exception is raised for a domain reason.
- Constants. Only real tunables, the kind of value someone might later pull from Consul, go in a module's `constants/`. A derived value lives with its definition (the state sets beside `RunState`); a fixed fact of the code stays beside the code; a value that changes per deployment is a `Settings` field. Tooling (scripts, git hooks, Claude hooks) has no app constants.
- A machine answers `can_fire(event, state)`.
- Imports at the top of the file. No `print()`. Docstrings on every class and method; comments say why, in plain prose. Tests sit in the `tests/` folder of their module. Commits follow Conventional Commits, with the module, `core`, `apps` or the top-level folder as the scope (`feat(workers): ...`).
- There is no line cap on a file. A file holds one class, and a class that grows too big is split along its own seams; ruff's complexity limit already keeps each function small.

**Code standard.** Ruff at line length 100 with a wide rule set: pyflakes, pycodestyle, import order, bugbear, pyupgrade, simplify, security (bandit), timezone-aware datetimes, pytest style, required annotations, no `print`, no blind `except`, and a complexity limit of 15 with at most 12 branches and 50 statements per function. basedpyright in strict mode, with `Any` reported. deptry fails on a dependency nothing imports and an import that is not declared. On top of the tools:

- No escape hatches: no `# type: ignore`, `# noqa` or `cast` to get past a check. Where a library hands back an untyped value, it is validated or narrowed.
- Data from outside the process (HTTP, the queue, env, YAML, JSON columns) is parsed by a schema at the boundary; inside, types come from those schemas.
- No silent fallbacks: a default is used only where it is the intended value, and an unexpected case raises.
- Durations carry their unit in the name (`timeout_s`).
- Functions do one thing. A function that hits the complexity limit is split into named steps; the limit is never raised.

**Layering.** The rule is stated per role folder:

- `dto/`, `enums/`, `machines/`, `services/` and `protocols/` import nothing from SQLAlchemy, pika, FastAPI, LangChain or LangGraph.
- `models/` and `repositories/` may use SQLAlchemy.
- `routers/` and `schemas/` may use FastAPI and pydantic.
- Only `modules/graph`, the segment runner in `modules/workers`, `modules/llm` and `managers/` touch LangChain or LangGraph.
- In `core`, only `database/` uses SQLAlchemy, only `broker/` uses pika, and only `config/` uses pydantic-settings.
- The API, the scheduler and the worker parent never load `managers`. Nothing in `core/`, `modules/` or `apps/` imports it; `apps/segment` and `apps/setup` load it by package name through `discover_workflows`, and the API, scheduler and worker each have a test that their process never has `managers` in `sys.modules`.

Ruff's banned-import rule (TID251) bans `sqlalchemy`, `pika`, `fastapi`, `langchain`, `langchain_core`, `langgraph` and `pydantic_settings` everywhere, and `per-file-ignores` lifts the ban by glob for the places allowed one: `modules/*/models/**`, `modules/*/repositories/**`, `modules/*/routers/**`, `modules/*/schemas/**`, `modules/graph/**`, `modules/llm/**`, the segment runner's files in `modules/workers/services/`, `modules/telemetry/**`, `core/database/**`, `core/broker/**`, `core/config/**`, `apps/**`, `managers/**`, `external/**`, `migrations/**`, `scripts/**` and the tests. A glob lifts the whole rule, not one library, so ruff alone would let a model import FastAPI. The globs are the fence; the conventions test below checks the exact list of libraries each role folder may import. Pydantic is not banned: it is how boundaries are parsed, and a DTO stays a plain dataclass by the conventions test.

**The conventions test.** `tests/test_conventions.py` reads every Python file under `core/`, `modules/` and `apps/` with `ast` and fails on:

- a folder inside a module that is not one of the role folders, or a file beside them other than `__init__.py`, `<module>_module.py` and `README.md`;
- more than one public class in a file under `dto/`, `services/`, `repositories/`, `models/`, `errors/` or `schemas/`;
- a class deriving from an exception defined outside an `errors/` folder, an error that does not inherit `BaseError`, or a file named `exception.py`;
- an import a role folder is not allowed (the layering list above), an import of a module above in the module order, or a static import of `managers`;
- two files under `core/`, `modules/` and `apps/` with the same name, `__init__.py`, `main.py`, `README.md`, `base_error.py` and the test files aside;
- a module's `__init__.py` that, imported in a fresh interpreter, loads `sqlalchemy`, `fastapi`, `pika`, `langchain_core` or `langgraph`.

**Build.** One multi-stage Dockerfile in `docker/` installs the locked dependencies with uv and produces a single image; every service runs that image with a different command (`python -m apps.api.main`, `python -m apps.worker.main`, ...). `make up` runs `docker compose up --build`; the lint, type-check and test targets are listed in section 27. The repo carries an `.editorconfig`, a `.gitattributes` and a `.python-version`. Bazel, with a build file per module and an image per service, is a future step listed in the README; the feature modules are already the units it would build.

## 21. Sample workflows

**`ticket_triage`** (graph in section 7). Input `{ticket: {subject, description}}`.

- `classify`: asks the LLM for structured output `{category, severity}`, validates it, and asks once more with the validation error if it is invalid; still invalid is a permanent error. Categories: billing, technical, account, security, other. Severity: low, medium, high.
- `draft`: asks the LLM for a reply.
- After `draft`, a conditional edge reads the LLM's severity: `high` goes to `approval`; `medium` and `low` go straight to `send`.
- `approval`: `request_approval(...)` with the draft and the classification.
- `send`: posts ticket, classification and reply to the external service with the stable idempotency key; the delivery it gets back is in the final state, which is the run's persisted outcome.

Each LLM call and the send are LangGraph tasks, so a retry never repeats one that succeeded. Severity and categories exist only in this manager; the platform sees a graph.

**`video_transcode`**. Input `{video_id, chunks, work_per_chunk}`. `split` (pool `1c0.5m`) lists the chunks; `transcode` (pool `2c2m`, requesting 2 CPU / 1Gi) loops over them doing real CPU work that stands in for encoding, one task per chunk, reporting progress; `publish` (pool `1c0.5m`) returns a summary. The run therefore crosses pools twice. It carries the demo cron schedule and a node limit on `transcode`.

**LLM modes.** `LLM_MODE=mock` (the default) uses a generic mock chat model in `modules/llm` that asks a responder function for its answer; triage's responder applies keyword rules (for example "outage", "breach", "data loss" give high severity and "error", "crash" give medium) and fixed reply templates, all listed in the README. `LLM_MODE=real` builds the model with `init_chat_model(LLM_MODEL)`. The exact model ID and provider package are chosen at build time.

**Local runner.** `python -m managers.ticket_triage --input ticket.json --decision approve` runs the whole graph on the developer's machine with LangGraph's in-memory checkpointer and the mock LLM, with no broker or database, and prints the final state.

## 22. Testing and failure injection

**LangGraph contract tests come first.** Before anything is built on them, a small set of tests against a real Postgres pins the LangGraph behaviour the platform relies on: a stop before a named node set at run time, and resuming past it; reading the next nodes and a pending pause from the checkpoint; resuming a pause with a decision; resuming after the process is killed mid-node without re-running finished nodes; a task inside a node returning its saved result on a re-run once that result is written, and everything being written by the end of a node; node start and finish events from the stream. If one of these does not hold, the design changes before code depends on it.

**Levels.** Unit tests for the pure rules (the state machines, retry delay, error classifier, limit rules, settings validation, the supervision outcome table). Integration tests with testcontainers Postgres and RabbitMQ for repositories, operations, the segment runner, the worker loop and the scheduler jobs. End-to-end tests in `tests/e2e` that run api, scheduler and workers as subprocesses against testcontainers.

**Rules for tests.** Unit tests are pure: no database, no network beyond loopback, no clock they do not control. Anything that needs Docker, or a network service beyond loopback, is an integration test against the real service, marked so it can be left out of a quick run; the database and the queue are never mocked. Third parties are replaced by fakes that speak the real protocol: the simulated external service, and the mock chat model. Coverage is 100% of lines and branches, unit and integration together, child processes included: a line no test reaches gets a test or is removed. One fuzz test drives every API operation from the OpenAPI document and fails on any 5xx or any response that does not match its declared schema. One test checks that every setting is documented in `.env.example`.

**Fault switches.**

- External service: `POST /admin/faults` to fail the next N calls with a status, delay the next N calls, or turn dedupe off; `GET /deliveries` lists what it received.
- Nodes: `run_context().fault_point(name)` exits the child process at that point when the `FAULTS` setting lists `"<workflow>.<node>:<point>@<attempt>"`. It does nothing otherwise.
- Workers: `docker compose kill -s SIGKILL` in the demo, killing the subprocess in tests.
- Slow nodes: a mock-LLM delay setting, so there is time to kill something mid-node.

**Acceptance scenarios.** Each is a `make demo-N` script and an end-to-end test.

| # | Scenario | Shown by |
|---|---|---|
| 1 | Normal ticket succeeds asynchronously | A low-severity ticket: 202 at once, then `succeeded` with a delivery; the path skips `approval` |
| 2 | Same key twice, one run | Two submits, one run ID, one row |
| 3 | Kill a worker mid-workflow, recover | SIGKILL during `draft`; `classify` is not re-run; the run finishes after the heartbeat timeout |
| 4 | External timeout or 503 | Fail twice then succeed: bounded retries, `succeeded`. Fail always: `failed` with the error visible, then replay succeeds |
| 5 | Pause, restart everything, approve or reject | A high-severity ticket waits; `docker compose restart`; approve gives a delivery, reject gives `rejected` and no delivery |
| 6 | Crash after the side effect, before it is recorded | `FAULTS=ticket_triage.send:after_send@1`: one delivery with dedupe on, two with it off |

Extra scenarios, also scripted and tested: a run crossing pools in `video_transcode`, with progress visible; a checkpoint inside a node, shown by a kill mid-`transcode` resuming at the chunk it had reached rather than at the first; cancel during `transcode`; cron firing once per tick; a node limit holding a second run back; a run pinned to version 1 finishing after version 2 is loaded.

## 23. Compose and configuration

Services as in section 8. `api`, `scheduler` and the workers wait for `postgres` and `rabbitmq` to be healthy and for `setup` to complete. Health checks: `pg_isready`; `rabbitmq-diagnostics -q check_port_connectivity` (`ping` can pass before the AMQP listener is open); `/healthz` for `api` and `external`; for `scheduler` and workers, a heartbeat file checked by a small command. Every long-running service has `restart: unless-stopped`, and because Compose restarts on exit rather than on a failed health check, the scheduler and the workers exit with code 1 when their loop leaves the heartbeat file untouched for `STALL_TIMEOUT_S`. `setup` retries its first connection to each store for a bounded time. Every published host port can be moved through an environment variable. Worker services set CPU and memory limits equal to their pool's size, and a stop grace period longer than the cancel grace.

All settings come from one `.env` file (an `.env.example` is committed): database and broker URLs, `POOL`, `LLM_MODE`, `LLM_MODEL`, the external service URL, the timing values in section 6, `FAULTS`, and the OTLP endpoint.

## 24. README and docs

The README covers: prerequisites (Docker); `make up`; developer setup (`make setup`, `make doctor`, the hooks); the demo commands; example API calls; how to write a workflow; the mock LLM's keyword rules; the statement that real-LLM mode was not run against a live API; the extension map; the deferred list from section 2; deploys and versions (section 19); known limitations; assumptions; approximate time spent. `docs/` holds the architecture diagram, the state diagrams generated from the machine definitions, and the design notes (queue semantics, checkpointing, concurrency, idempotency, limitations). Each module under `core/` and `modules/`, and each manager, has its own short README.

## 25. Known limitations

- Recovery from a dead worker takes about 30 s (the heartbeat timeout), and cancel takes up to one heartbeat (5 s).
- Exactly-once delivery to an external system holds only when that system dedupes on the key.
- A worker frozen for longer than the heartbeat timeout can finish the node it was in while its replacement runs the same node. The segment number keeps the platform's own state correct; the node's side effect is covered only by its idempotency key.
- Nodes that run in the same step must share a pool, and a node with a concurrency limit must run alone in its step.
- Moving a run to another pool costs a queue hop and a new segment, so a graph that alternates pools on every node pays that each time. A segment forked from a warm segment server starts in milliseconds, but its own set-up (settings, managers, the database and the checkpointer) still takes a few hundred milliseconds.
- Stopping before a node relies on a LangGraph setting documented for stepping through a graph; its behaviour is pinned by tests, and a LangGraph upgrade must pass them.
- A node's code is not versioned; old runs depend on old graph functions staying in the codebase.
- A workflow's run limit can be exceeded briefly when a run resumes after approval.
- One run per worker process; throughput scales by adding replicas.
- `resources` are requests checked against pool size; the hard cap is the worker container's limit.
- A run's final state is capped at 256 KB.
- LangGraph's checkpoint tables grow with every run and are not pruned.
- One scheduler instance is what is tested.
- No auth; the tenant ID is trusted as sent.
- Real-LLM mode has been run by hand against one provider, not in the automated tests.
- A task's result is written a moment after the task returns, so a crash in that moment runs that one task again. Work inside a node is at least once; side effects rely on their idempotency key.
- RabbitMQ's consumer timeout must exceed the longest segment; it is set per queue.

## 26. Settled in the code

These were left to the build, and the code is now the record of each: exact column types and indexes; class and file names inside each module beyond those named here; the structlog and OpenTelemetry wiring; exact metric names; the wording of error messages; the health-check command; how the mock LLM counts calls for the checkpoint test; which LangGraph stream mode supplies node start and finish; exact dependency versions (verified at plan time, including OpenTelemetry instrumentation support for SQLAlchemy 2.1 and pika).

## 27. Developer setup

Everything here runs with uv and Python. There is no Node, Bun or husky in the repo.

**Commands.** One Makefile is the entry point:

| Target | Does |
|---|---|
| `setup` | First-time setup, safe to re-run: `uv sync`, create `.env` from `.env.example`, install the git hooks, pull the images |
| `doctor` | Health check: tools present, `.env` matches `.env.example`, services reachable |
| `up`, `down`, `logs`, `ps` | The Compose stack |
| `format`, `lint`, `check-types` | ruff format; ruff, deptry, the suppressions check, shellcheck and hadolint; basedpyright |
| `test`, `test-integration`, `test-e2e`, `test-fuzz`, `coverage` | The test levels of section 22; `coverage` runs them together and fails under 100% |
| `openapi`, `state-docs` | Regenerate `openapi.json` and `docs/state-machines.md` |
| `demo-N`, `demo-all` | The scenario scripts |

**Repo files.** `.editorconfig`, `.gitattributes`, `.python-version`, `.dockerignore`, and `.env.example`, which a test keeps in step with the settings class.

**Devcontainer.** `.devcontainer/` holds Python 3.14, uv and Docker, and runs `make setup` when it is created, so the repo opens ready to work in.

**Worktrees.** `.worktreeinclude` lists `.env`, so a new worktree gets it. `.config/wt.toml` runs `uv sync --frozen` when a worktree is created and requires lint, types and unit tests to pass before `wt merge`.

**Git hooks.** Two Python scripts, installed by `make setup` through `core.hooksPath` pointing at `.githooks/`:

- `pre-commit` formats and lints the staged files.
- `commit-msg` rejects a message that is not a Conventional Commit with one of the repo's scopes.

There is no pre-push hook.

**Claude Code setup.** `CLAUDE.md` gives the commands, the principles, the layout of section 20 with its conventions, and the working rules.

The principles are the ones this design rests on, stated as rules that are not traded away:

- Open for extension, closed for modification: a new workflow, pool, limit, retry rule, listener, scheduler job, broker or command is a new class or file behind an existing protocol (section 18). A change that needs an edit to an existing class is raised before it is made.
- State machines are explicit (section 9): a lifecycle is a machine with states and named events, and only the transition function writes a `state` column. No state is hidden in a boolean flag, a timestamp, a nullable column or nested conditions.
- The database decides and the broker only delivers.
- Repositories return DTOs, never ORM objects.
- Platform code knows nothing about a workflow's domain.
- The simplest design that works, in small readable pieces: one feature per module, one public class per file, one operation per service, dependencies through constructors, one `main.py` per process.
- Strict by default: no suppression comments, 100% coverage, data parsed at every boundary, no silent fallbacks.
- Tests run against the real Postgres and RabbitMQ.

The working rules cover how a change is made: scope is settled first, as functional questions, and only a locked plan is built; work is committed in small commits straight to `master`, and a commit or push happens only when asked for; commits follow Conventional Commits; every repo file is written in the first person, in plain prose, with its reasoning; worktrees go through worktrunk; a review starts from the source rather than from an earlier review's notes; and nothing is called done before the checks have run.

Under `.claude/`:

| Kind | What is there |
|---|---|
| `settings.json` | The allowed `make` targets, no reading `.env` or key files, no attribution lines on commits, and the hooks below |
| Hooks (Python, run with uv) | `format_file` formats a file after each edit. `suppressions` refuses a new `# type: ignore`, `# noqa`, skipped test or coverage pragma. `guard_files` refuses edits to the lockfile, applied migrations and `.env`, and asks before the guard rails themselves change. `bash_guard` refuses shell commands that would get around those. `verify_turn` runs the fast checks on what changed when a turn ends and sends failures back. `statusline` draws the status line |
| Rules, scoped by path | Python and coding standards, including the module layout and the layering per role folder (`**/*.py`); tests; docs; the Claude setup itself; state machines (`core/statemachine`, `modules/*/machines`, `modules/*/enums`, the run services, migrations); workflows (writing a graph and its YAML); database (`core/database`, `modules/*/models`, `modules/*/repositories`, migrations) |
| Skills | `setup`, `dev`, `verify`, `write-tests`, `add-env-var`, `add-workflow`, `add-node`, `debug-run` |
| Agents | `reviewer`, `python-reviewer`, `test-writer`, `verifier` |

Skills double as runbooks for a person: numbered steps with the exact files, commands and tests. `debug-run` is the one for an operator: from a run ID to its state, history, failing node and error, its logs, the queue it is on, and whether to replay, cancel or approve it.

The hooks are code like any other: each has tests beside it and counts toward the coverage rule.

**Type safety, end to end.** IDs are distinct types (`RunId`, `TenantId`), so one cannot be passed where the other is expected. Everything that crosses a process boundary is parsed by a schema: HTTP bodies, the queue message, the YAML settings, JSON columns, and the report a child process writes. A graph's state is a typed dictionary. `openapi.json` is exported from the app and committed, and a test fails when it is out of date, so a typed client can always be generated from it.
