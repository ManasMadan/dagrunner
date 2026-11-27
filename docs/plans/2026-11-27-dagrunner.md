# dagrunner Implementation Plan

**Goal:** Build dagrunner, a service that runs agentic workflows durably. A workflow is a LangGraph graph, runs reach worker pools through RabbitMQ, and Postgres is the source of truth.

**Architecture:** Every state change is a named event fired on an explicit run machine and written as one guarded update, so Postgres decides and RabbitMQ only delivers `{run_id}` messages to a pool's queue. A worker claims a run and a child process drives its graph for one segment, with LangGraph's Postgres checkpointer saving after every node and every task. The code is feature modules on a shared kernel: `core/` holds what every feature leans on, each feature has a folder under `modules/` with its DTOs, tables, repositories, operations and routes, and each process is one `main.py` under `apps/`. Each operation is one small class in its module's `services/`, and everything it talks to sits behind a `typing.Protocol`.

**Tech Stack:** Python 3.14, uv, FastAPI, SQLAlchemy ORM + Alembic, PostgreSQL 18, RabbitMQ 4.4 (pika), LangGraph + LangChain, structlog, OpenTelemetry, croniter, httpx, pydantic-settings, pytest + testcontainers, Schemathesis, ruff, basedpyright, deptry, Docker Compose.

**Spec:** `docs/design/2026-11-27-dagrunner-design.md`. Section numbers below (§) refer to it. Read it first; this plan does not repeat its reasoning.

## Global Constraints

- Python 3.14. Synchronous code only; no `asyncio`.
- Dependency floors, checked 2026-11-27: `langgraph>=1.2`, `langgraph-checkpoint-postgres>=3.2`, `langchain>=1.5`, `langchain-core>=1.8`, `fastapi>=0.165`, `uvicorn>=0.54`, `sqlalchemy>=2.1`, `psycopg[binary]>=3.3`, `alembic>=1.20`, `pika>=1.5`, `pydantic>=2.13`, `pydantic-settings>=2.16`, `structlog>=26.1`, `croniter>=7.0`, `httpx>=0.29`, `pyyaml>=6`, `opentelemetry-sdk>=1.45`, `opentelemetry-exporter-otlp-proto-http>=1.45`, and the `opentelemetry-instrumentation-fastapi`, `-httpx` and `-psycopg` packages at `>=0.66b0`. Dev: `pytest>=9.2`, `pytest-cov>=7`, `testcontainers>=4.15`, `schemathesis`, `ruff>=0.17`, `basedpyright>=1.40`, `deptry>=0.25`, `shellcheck-py`, `hadolint-bin`. A dependency is added with `uv add` in the task that first imports it, so deptry is clean at every commit.
- Images: `postgres:18`, `rabbitmq:4.4-management`, `grafana/otel-lgtm`, `python:3.14-slim`.
- Words: a workflow has **nodes**; a run executes in **segments**. Pools are `1c0.5m` and `2c2m`. A pool's queue is `runs.<pool>` and the dead-letter queue is `runs.dead`. The message body is `{"run_id": "<uuid>"}`.
- State and event names are exactly those of §9. IDs are `uuid.uuid7()`. Every timestamp is timezone-aware UTC and comes from an injected `Clock`.
- State machines are explicit, in the AASM model (§9). Nothing assigns a `state`: code fires a named event through the `Transitioner`, and an event that is not permitted raises `InvalidTransition`. No boolean flag, timestamp, nullable column or nested condition may stand in for a state. A machine answers `can_fire(event, state)`.
- Timing defaults: heartbeat 5 s, heartbeat timeout 30 s, cancel grace 5 s, node timeout 300 s, retry `{max_attempts: 3, initial_delay: 1s, backoff_factor: 2, max_delay: 60s}`. Result cap 256 KB. Broker delivery limit 5.
- Layout (§20). `core/` is the shared kernel with no business features: `errors/`, `types/`, `config/`, `logging/`, `clock.py`, `statemachine/`, `database/`, `broker/`, `process/`. `modules/<feature>/` holds one feature each: `retry`, `workflows`, `runs` (which includes approvals and state history), `dispatch`, `schedules`, `graph`, `workers`, `llm`, `telemetry`. `apps/<process>/main.py` is one entry point per process (`api`, `scheduler`, `worker`, `segment`, `setup`, `health`) and only wires; `apps/platform.py` builds the `Platform` every process shares and `apps/postgres_unit_of_work.py` the concrete unit of work. `managers/`, `external/`, `workflows/` (the YAML), `migrations/`, `scripts/` and `tests/e2e/` stay top-level folders.
- Module order (§20): `core` ← `retry` ← `workflows` ← `runs` ← `dispatch`, `schedules`, `graph`, `telemetry` ← `workers`, `llm`. A module imports only modules below it; a call upwards (`admit`, `dispatch`) is a constructor argument. `runs` holds runs, run steps, approvals and state history, since each is typed by the run's states and events.
- A module's shape. It uses only the role folders it needs, from the fixed set `dto/`, `enums/`, `machines/`, `models/`, `repositories/`, `services/`, `routers/`, `schemas/`, `protocols/`, `errors/`, `constants/`, `tests/`, beside a thin `__init__.py`, its `<module>_module.py` (wiring: builds the module's objects) and a `README.md`. One public class per file, and every file name under `core/`, `modules/` and `apps/` is unique (`__init__.py`, `main.py`, `README.md`, `base_error.py` and tests aside). A new operation is a new file in `services/` plus one line in `<module>_module.py`; operation classes live in `<name>_service.py` and keep their class names (`SubmitRun` in `submit_run_service.py`). No line cap on files.
- DTOs, models, schemas. `dto/` holds frozen slotted dataclasses: what repositories return and services pass around. `models/` holds SQLAlchemy models, the database layer only (`RunModel` in `run_model.py`). `schemas/` holds pydantic models for data entering or leaving the process: HTTP bodies, and the YAML settings files in `workflows`. Repositories map a model to a DTO; routers map a DTO to a schema.
- Thin `__init__.py`. A module's `__init__.py` re-exports names only, and importing it never loads SQLAlchemy, FastAPI or LangGraph. Models, repositories, routers and LangGraph-bound services (all of `graph` and `llm`, the segment runner) are imported by their file path.
- Layering (§20), by role folder: `dto/`, `enums/`, `machines/`, `services/` and `protocols/` import no SQLAlchemy, pika, FastAPI, LangChain or LangGraph; `models/` and `repositories/` may use SQLAlchemy; `routers/` and `schemas/` may use FastAPI and pydantic; only `modules/graph`, the segment runner in `modules/workers`, `modules/llm` and `managers/` touch LangChain or LangGraph. In `core`, only `database/` uses SQLAlchemy, only `broker/` pika and only `config/` pydantic-settings. Ruff's TID251 bans those libraries everywhere and `per-file-ignores` lifts the ban by glob (`modules/*/models/**`, `modules/*/repositories/**`, `modules/*/routers/**`, `modules/*/schemas/**`, `modules/graph/**`, `modules/llm/**`, the segment runner's files, `modules/telemetry/**`, `core/{database,broker,config}/**`, `apps/**`, `managers/**`, `external/**`, `migrations/**`, `scripts/**`, the tests); because a glob lifts the whole rule, `tests/test_conventions.py` checks the exact list per folder. Pydantic is not banned. The API, the scheduler and the worker parent never load `managers`: nothing in `core/`, `modules/` or `apps/` imports it, and only `apps/segment` and `apps/setup` load it, by package name through `discover_workflows`.
- Unit of work. `core/database` holds the transaction: the `UnitOfWork` protocol (a context manager that rolls back unless `commit()` was called) and `SqlUnitOfWork`, which owns the session. Each module declares the protocol it reads, each with its `type <M>UnitOfWorkFactory = Callable[[], <M>UnitOfWork]`: `WorkflowsUnitOfWork` (`workflows`, `schedules`); `RunsUnitOfWork` (`runs`, `steps`, `approvals`, `history`, `workflows`), which `graph` and `workers` use too; `DispatchUnitOfWork(RunsUnitOfWork)` adding `locks`; `SchedulesUnitOfWork(RunsUnitOfWork)` adding `schedules`. A protocol that hands its unit of work to the `Transitioner` or `RunCreator` extends `RunsUnitOfWork`, so every hand-off type-checks without a cast. `apps/postgres_unit_of_work.py` holds `PostgresUnitOfWork`, which has all seven repositories and so satisfies every one, and `make_uow_factory`. Where an interface below says `uow_factory` or `uow` without a type, it is the owning module's narrow one.
- Errors. Every error inherits `core.errors.BaseError` (`type`, `message`, `permanent`, `node`, `traceback`). A module's `errors/base_error.py` defines `<Module>Error(BaseError)` (`RunsError`, `WorkflowsError`, `DispatchError`, ...), and each concrete error has its own file, `errors/<name>_error.py`, with its `type`, default message and initializer; concrete class names are the ones this plan gives. There is no `exception.py` anywhere, and no built-in exception is raised for a domain reason (pydantic validators excepted).
- Constants. Only real tunable values (the kind someone might pull from Consul) go in a module's `constants/<module>_constants.py`. Derived values live beside what they derive from (the state sets beside `RunState`); fixed facts of the code stay beside the code; values that change per deployment are `Settings`. Tooling (scripts, git hooks, Claude hooks) has no app constants.
- Each concrete class has a `typing.Protocol` in its module's `protocols/` folder; plain values (DTOs, a state machine) need none. Every module and every manager created by a task gets, in that same task, its `README.md`, `__init__.py` and `<module>_module.py`.
- Code standard (§20): ruff at line length 100 with the rule set of Task 1; basedpyright strict with `reportAny` and `reportExplicitAny`; deptry. No `# type: ignore`, `# noqa`, `cast`, coverage pragma or skipped test anywhere. A value a library types as `Any` is assigned to `object`, then parsed by a schema or narrowed with `isinstance`. Imports at the top of the file. No `print()`. A docstring on every class and method. The module logger is `logger = setup_logger(__name__)`, from `core.logging`. Durations carry their unit in the name (`timeout_s`).
- Tests sit in the `tests/` folder of their module (or of the `core` package or app they test). Anything that needs Docker carries `@pytest.mark.integration`; the end-to-end tests carry `@pytest.mark.e2e`; the API fuzz test carries `@pytest.mark.fuzz`. The database and the queue are never mocked. Coverage is 100% of lines and branches across all levels, child processes included: a line no test reaches is tested or deleted. `tests/test_conventions.py` (Task 2) must pass at every commit.
- Dependencies are passed in through constructors. Only a `<module>_module.py`, `apps/platform.py` or an `apps/<process>/main.py` builds objects, and only an app reads settings or builds a client.
- Commits follow Conventional Commits, `type(scope): subject`. The scope is a module name, `core`, `apps`, a top-level folder, or `repo` for root files. Docs, comments and commit messages are in the first person, in plain prose.

## Review Focus

Five conditions the spec implies and a person running this will hit. Each has a test in the task that owns the code.

1. A late copy of a message is redelivered on the queue of a pool the run has since left: the claim fails and the message is dropped. (Task 14)
2. An approve and a reject arrive together: exactly one is recorded and the other gets a conflict. (Task 16)
3. A cancel lands while the last node is finishing: the run ends `cancelled`, once, and no result is stored. (Task 14)
4. A graph returns state that is not JSON or is over 256 KB, or its process dies without a report: the run fails with a clear error and the worker keeps consuming. (Tasks 13, 14, 15)
5. A worker presumed dead keeps running: its step, progress and completion writes change nothing. (Tasks 13, 14)

## How each task runs

Every task is one test-first loop: write the tests listed, run them and see them fail for the reason given, implement until they pass, run `make format lint check-types` and the task's tests, then commit with the message given. The test code below shows names and the assertions that matter; fixtures and builders are written as needed. `make test` runs the unit tests and `make test-integration` the ones that need Docker.

---

## File map

Every module below has `__init__.py`, `<module>_module.py`, `README.md` and `tests/` beside the role folders listed. Names in braces are files; one public class per file.

```
pyproject.toml  uv.lock  Makefile  conftest.py  alembic.ini  .env.example
.editorconfig  .gitattributes  .python-version  .dockerignore  .gitignore  .worktreeinclude
.config/wt.toml  .devcontainer/  .githooks/  .claude/  CLAUDE.md  README.md  openapi.json
docker/Dockerfile  docker-compose.yml
core/
  clock.py                      Clock, SystemClock
  errors/                       base_error (BaseError), invalid_entity_error, problem_schema (Problem)
  types/                        ids (RunId, TenantId, new_run_id), json_value (JsonValue, JsonObject)
  config/                       settings (Settings)
  logging/                      logger (setup_logger, bind_context, configure_logging), protocols/
  statemachine/                 transition, state_machine, errors/
  database/                     engine, base_model, json_codec, unit_of_work (SqlUnitOfWork), protocols/, errors/
  broker/                       rabbit_client, rabbit_producer, rabbit_consumer, run_message_codec, declare_topology,
                                queue_names, dto/ (run_message, delivery), protocols/ (producer, consumer), errors/
  process/                      shutdown_flag, sigterm_handler, health_file
modules/
  retry/       dto/             retry_settings, retry_decision
               services/        exponential_backoff, default_error_classifier
               protocols/ errors/ (permanent_error) constants/ (retry_constants)
  workflows/   dto/             resources, pool, run_concurrency, node_concurrency, node_settings, schedule_entry,
                                workflow_snapshot, schedule, graph_shape, node_defaults, discovery_error
               models/          workflow_version_model, schedule_model
               repositories/    workflow_repository, schedule_repository, snapshot_codec
               services/        parse_duration, parse_cpu, parse_memory, load_yaml_model, load_pools,
                                load_workflow_file, workflow_registry, pool_for_step, build_snapshot,
                                register_workflows_service
               schemas/         the YAML file models (workflow_file, node_file, pools_file, ...), workflow_info
               routers/         workflows_router
               protocols/ errors/
  runs/        dto/             run, new_run, run_update, run_step, run_filter, progress, approval_request,
                                approval_record, state_change, finished, paused, stopped, node_failed, cancelled,
                                released, segment_outcome, submit_request, submit_result, heartbeat
               enums/           run_state, run_event, trigger, step_outcome
               machines/        run_machine
               models/          run_model, run_step_model, approval_model, state_history_model
               repositories/    run_repository, run_step_repository, approval_repository, history_repository,
                                run_codecs
               services/        transitioner, history_listener, run_creator, submit_run_service, claim_run_service,
                                heartbeat_run_service, event_for, complete_segment_service,
                                decide_approval_service, cancel_run_service, replay_run_service,
                                retry_due_runs_service, due_retries_job, run_queries, available_actions
               routers/         runs_router, approvals_router, dead_letters_router, state_machines_router
               schemas/         submit_body, run_accepted, run_detail, run_page, approval_body, dead_letter
               protocols/ errors/
  dispatch/    dto/             limit_demand
               repositories/    lock_repository
               services/        workflow_limit, workflow_tenant_limit, node_limit, node_tenant_limit, limit_gate,
                                admit_runs_service, dispatch_runs_service, pool_router,
                                republish_dispatched_service, republish_job, backup_admit_dispatch_job
               protocols/ errors/
  schedules/   services/        fire_schedules_service, cron_job, scheduler_loop
               protocols/       job, schedules_unit_of_work
               errors/
  graph/       dto/             segment_binding, approval_decision, local_result
               services/        shape_of, segment_bound, run_context, request_approval, report_progress,
                                checkpointer, local_runner
               protocols/ errors/
  workers/     dto/             stops, segment_input, child_exit, worker_timings
               enums/           supervision_state, supervision_event, stop_reason
               machines/        supervision_machine
               services/        plan_stops, decide_input, segment_report_file, segment_runner, parent_watch,
                                decide_outcome, subprocess_launcher, read_oom_kills, run_worker,
                                reap_dead_workers_service, dead_worker_job
               protocols/ errors/
  llm/         services/        mock_chat_model, mock_chat_model_factory, real_chat_model_factory,
                                build_chat_model, usage_logger
               protocols/ errors/
  telemetry/   dto/             metrics
               services/        setup_telemetry, trace_context, build_metrics, metrics_listener, trace_log_processor
apps/
  platform.py  postgres_unit_of_work.py
  api/         main.py, app.py, problem_handlers.py, health_router.py
  scheduler/ worker/ segment/ setup/ health/     main.py each
managers/ticket_triage/       graph, nodes, schemas, mock_llm, settings, __main__
managers/video_transcode/     graph, nodes, __main__
external/                     app, store, settings, __main__ (unchanged)
workflows/                    ticket_triage.yaml, video_transcode.yaml, pools.yaml, next/
migrations/                   env.py (imports every module's models), versions/0001_initial.py
scripts/                      doctor.py, check_suppressions.py, state_docs.py, export_openapi.py, demo/
tests/                        test_conventions.py, test_claude_setup.py, support/, e2e/, fuzz/
docs/                         architecture.md, design-notes.md, state-machines.md (generated)
```

---

### Task 1: Project skeleton and the LangGraph contract tests

The platform leans on a handful of LangGraph behaviours (§22). I pin them first, against a real Postgres, so nothing is built on a guess.

**Files:**
- Create: `pyproject.toml`, `uv.lock`, `.python-version`, `.gitignore`, `Makefile`, `conftest.py`
- Create: `modules/__init__.py`, `modules/graph/{__init__.py,README.md}`
- Test: `modules/graph/tests/{test_langgraph_contract.py,contract_graphs.py,contract_child.py}`

**Interfaces:**
- Produces: fixture `postgres_url: str` (session scope, testcontainers `postgres:18`, in psycopg form `postgresql://…`); markers `integration`, `e2e`, `fuzz`; Makefile targets `format`, `lint`, `check-types`, `test`, `test-integration`, `coverage`.
- Produces the LangGraph names every later task uses: `StateGraph`, `START`, `END`, `PostgresSaver.from_conn_string(url)` and its `setup()`, `interrupt`, `Command(resume=…)`, `task`, `get_config`, `graph.stream(input, config, stream_mode="tasks", interrupt_before=[…], interrupt_after=[…], durability="sync")` and `graph.get_state(config)` with `.next`, `.values` and `.tasks[i].interrupts`. The thread config is `{"configurable": {"thread_id": str(run_id)}}`. The typed `Protocol`s and `TypeAdapter`s the tests use at the LangGraph boundary are the pattern later LangGraph code follows.

- [ ] **Step 1: Create the project files**

`pyproject.toml`: project `dagrunner`, `requires-python = ">=3.14"`, `[tool.uv] package = false`, a `dev` dependency group.
- `[tool.ruff]`: `line-length = 100`, `target-version = "py314"`; lint `select = ["F", "E", "W", "I", "B", "UP", "SIM", "RUF", "FAST", "DTZ", "PT", "PGH", "BLE", "T20", "S", "ANN", "C90", "PLR0912", "PLR0915", "TID251"]`; `mccabe.max-complexity = 15`; `S101` ignored under `**/tests/**` and `tests/**`.
- `[tool.ruff.lint.flake8-tidy-imports.banned-api]` bans `sqlalchemy`, `pika`, `fastapi`, `langchain`, `langchain_core`, `langgraph` and `pydantic_settings`, each with a message naming the layering rule of §20. `per-file-ignores` lifts `TID251` by glob for the places allowed one, written now for folders that do not exist yet: `core/database/**`, `core/broker/**`, `core/config/**`, `modules/*/models/**`, `modules/*/repositories/**`, `modules/*/routers/**`, `modules/*/schemas/**`, `modules/graph/**`, `modules/llm/**`, `modules/workers/services/{segment_runner,segment_report_file}.py`, `modules/telemetry/**`, `apps/**`, `managers/**`, `external/**`, `migrations/**`, `scripts/**`, every `tests/` folder and `conftest.py`. A glob lifts the whole rule, so the conventions test of Task 2 checks the exact list per role folder.
- `[tool.basedpyright]`: `typeCheckingMode = "strict"`, `pythonVersion = "3.14"`, `reportAny = true`, `reportExplicitAny = true`, `reportMatchNotExhaustive = true`, `reportIgnoreCommentWithoutRule = true`, `reportUnnecessaryTypeIgnoreComment = true`, `reportUnusedCallResult = false`; `include` lists every source folder.
- `[tool.deptry]`: `known_first_party` lists the top-level packages.
- `[tool.pytest.ini_options]`: `testpaths` lists the top-level packages and `tests`; `pythonpath = ["."]`; the three markers; `addopts = "--import-mode=importlib --strict-markers -m 'not integration and not e2e and not fuzz'"`.
- `[tool.coverage.run]`: `source` lists the top-level packages, `omit = ["*/tests/*"]`, `branch = true`, `patch = ["subprocess", "_exit"]`, `sigterm = true`. `[tool.coverage.report]`: `fail_under = 100`, `show_missing = true`.

`Makefile`: `format` (`ruff format .` then `ruff check --fix .`), `lint` (`ruff check .`, `ruff format --check .`, `deptry .`), `check-types` (`basedpyright`), `test` (`pytest`), `test-integration` (`pytest -m integration`), `coverage` (`pytest -m "" --cov --cov-report=term-missing`), all through `uv run`.

- [ ] **Step 2: Write the contract tests**

`contract_graphs.py` holds the tiny graphs; `contract_child.py` is a `python -m` entry point that runs one of them in a separate process, so a test can kill it. Node bodies append a line to a file named after the node, which is how a test counts runs across processes.

```python
pytestmark = pytest.mark.integration

def test_stops_before_a_node_named_at_run_time_and_another_process_resumes(savers, thread):
    list(abc(savers()).stream({"ran": []}, thread, interrupt_before=["b"], durability="sync"))
    stopped = abc(savers()).get_state(thread)                 # a second saver stands in for another worker
    assert stopped.next == ("b",) and stopped.values["ran"] == ["a"] and not stopped.tasks[0].interrupts
    list(abc(savers()).stream(None, thread, durability="sync"))
    assert abc(savers()).get_state(thread).values["ran"] == ["a", "b", "c"]

def test_stops_after_a_node_named_at_run_time(savers, thread):
    g = abc(savers())
    list(g.stream({"ran": []}, thread, interrupt_after=["b"], durability="sync"))
    assert g.get_state(thread).next == ("c",)
    list(g.stream(None, thread, interrupt_after=["c"], durability="sync"))
    assert g.get_state(thread).next == ()                     # a stop after the last node reads as finished

def test_a_pause_is_readable_from_the_checkpoint_and_resumes_with_a_decision(savers, thread):
    g = gated(savers())                                       # a -> gate -> c; gate returns interrupt({"draft": "hi"})
    events = list(g.stream({"ran": []}, thread, stream_mode="tasks", durability="sync"))
    paused = g.get_state(thread)
    assert paused.next == ("gate",) and paused.tasks[0].interrupts[0].value == {"draft": "hi"}
    assert any(e["name"] == "gate" and "result" in e and e["interrupts"] for e in events)
    list(g.stream(Command(resume={"decision": "approve"}), thread, durability="sync"))
    done = g.get_state(thread)
    assert done.next == () and done.values["decision"] == {"decision": "approve"} and done.values["ran"] == ["a", "c"]

def test_there_is_no_checkpoint_before_the_first_run(savers, thread):
    saver = savers()
    assert saver.get_tuple(thread) is None
    list(abc(saver).stream({"ran": []}, thread, interrupt_before=["b"], durability="sync"))
    assert saver.get_tuple(thread) is not None

# LangGraph writes a task's result from a background thread just after `.result()` returns, so the
# kill tests wait until the write is in Postgres. Tasks are at least once; a node's work is saved by its end.
def test_a_killed_process_resumes_without_rerunning_finished_nodes_or_tasks(postgres_url, tmp_path, thread):
    proc = start_child(postgres_url, tmp_path, thread, mode="block")   # a -> slow -> c; slow calls unit().result(), then blocks
    wait_for_saved_task_results(saver_for(postgres_url), thread, count=1)
    proc.kill(); proc.wait()
    list(killable(saver_for(postgres_url), tmp_path, block=False).stream(None, thread, durability="sync"))
    assert (lines(tmp_path / "a"), lines(tmp_path / "unit"), lines(tmp_path / "slow")) == (1, 1, 2)

def test_a_saved_task_result_is_reused_after_a_kill(postgres_url, tmp_path, thread): ...
    # unit returns its pid; after the kill and resume, unit ran once and the state holds the killed child's pid

def test_everything_is_saved_by_the_end_of_a_step(postgres_url, tmp_path, thread): ...
    # a -> work (calls tasks first, second) -> last, which exits the process; on resume: work, first, second 1 each, last 2

def test_the_stream_reports_a_node_start_before_its_body_and_its_finish_after(savers, thread):
    seen: list[tuple[str, str]] = []                          # node bodies append ("body", name)
    g = fan(savers(), seen)                                   # a -> (b, c in one step) -> d; b calls the task unit(); d raises
    with pytest.raises(RuntimeError):
        for event in g.stream({"ran": []}, thread, stream_mode="tasks", durability="sync"):
            seen.append(("finish" if "result" in event else "start", event["name"]))
            if event["name"] == "d" and "result" in event:
                assert event["error"] is not None             # a failure never reads as a clean finish
    assert seen.index(("start", "a")) < seen.index(("body", "a")) < seen.index(("finish", "a"))
    assert seen.index(("start", "b")) < seen.index(("body", "b")) and seen.index(("start", "c")) < seen.index(("body", "c"))
    assert ("start", "unit") in seen                          # a task reports under its own name, not its node's

def test_the_node_name_is_readable_inside_a_node_and_inside_its_tasks(savers, thread):
    g = named(savers())                                       # node "send" and the task it calls each record their checkpoint_ns
    list(g.stream({}, thread, durability="sync"))
    values = g.get_state(thread).values                       # recorded with get_config()["configurable"]["checkpoint_ns"]
    assert values["ns_in_node"].split("|")[0].split(":")[0] == "send"
    assert values["ns_in_task"].split("|")[0].split(":")[0] == "send"
```

- [ ] **Step 3: Run them**

Run: `make test-integration`. Expected: 9 passed. These tests describe a library, so there is no failing run first. If one fails, stop: the design goes back to the spec (§22) before any other task starts.

- [ ] **Step 4: Commit**

```bash
git add -A && git commit -m "build(repo): set up the project and pin the LangGraph behaviour I rely on"
```

---

### Task 2: The core kernel: settings, logging, the clock, the base error and the conventions test

**Files:**
- Create: `core/{__init__.py,clock.py,README.md}`, `core/config/{__init__.py,settings.py,README.md}`, `core/logging/{__init__.py,logger.py,README.md}`, `core/logging/protocols/{__init__.py,logger_protocol.py}`
- Create: `core/errors/{__init__.py,base_error.py,invalid_entity_error.py,README.md}`, `core/types/{__init__.py,ids.py,json_value.py}`, `.env.example`, `tests/test_conventions.py`
- Test: `core/config/tests/test_settings.py`, `core/logging/tests/test_logger.py`, `core/errors/tests/test_base_error.py`, `core/tests/test_clock.py`

**Interfaces:**
- Produces: `core.config.Settings` (pydantic-settings, reads `.env`) with fields `database_url`, `rabbitmq_url`, `log_level`, `pool`, `worker_id`, `managers_package`, `workflows_dir`, `heartbeat_interval_s`, `heartbeat_timeout_s`, `cancel_grace_s`, `default_node_timeout_s`, `default_retry_max_attempts`, `default_retry_initial_delay_s`, `default_retry_backoff_factor`, `default_retry_max_delay_s`, `delivery_limit`, `consumer_timeout_s`, `republish_after_s`, `result_max_bytes`, `faults`, `health_file`, `otel_exporter_otlp_endpoint`, `service_name`; properties `psycopg_url: str` and `fault_set: frozenset[str]`; `get_settings() -> Settings`. `database_url` and `rabbitmq_url` are `SecretStr`. `core.config.LlmSettings` holds `llm_mode`, `llm_model` and `mock_llm_delay_s`, apart from `Settings` so a manager's local runner reads them without the database and broker URLs.
- Produces: `core.logging.setup_logger(name: str) -> Logger`, where `Logger` is the protocol in `core/logging/protocols/logger_protocol.py`; `core.logging.configure_logging(level: str) -> None`; `bind_context(**fields: str | int) -> None`; `clear_context() -> None`.
- Produces: `core.clock.Clock` (protocol, `now() -> datetime`) and `SystemClock`.
- Produces: `core.errors.BaseError(Exception)`, the base of every error in the repo and the form an error is stored in. Class attributes `type: str = "error"` and `permanent: bool = False`, which each subclass sets; `__init__(message: str, *, type: str | None = None, permanent: bool | None = None, node: str | None = None, traceback: str | None = None)`; equality by `(type, message, permanent, node, traceback)`, which also makes an error unhashable; `with_node(node: str | None) -> Self`; `replace(*, message: str, node: str | None, traceback: str | None) -> Self`, a copy of the same class with the same extra attributes and with `args` set to the new message; `__reduce__`, so a subclass whose constructor takes its own arguments still pickles and copies. `InvalidEntity(BaseError)` in `core/errors/invalid_entity_error.py`.
- Produces: `core.types.RunId = NewType("RunId", UUID)`, `TenantId = NewType("TenantId", str)`, `new_run_id() -> RunId`; `type JsonValue = None | bool | int | float | str | list[JsonValue] | dict[str, JsonValue]` and `type JsonObject = dict[str, JsonValue]`.
- Produces: `tests/test_conventions.py`, the checks of §20, which every later task keeps passing.

- [ ] **Step 1: Write the failing tests**

```python
def test_defaults():
    s = Settings(database_url="postgresql+psycopg://u:p@h/db", rabbitmq_url="amqp://h")
    assert (s.heartbeat_interval_s, s.heartbeat_timeout_s, s.cancel_grace_s) == (5.0, 30.0, 5.0)
    assert (s.default_node_timeout_s, s.delivery_limit, s.result_max_bytes) == (300.0, 5, 262144)
    assert (s.default_retry_max_attempts, s.default_retry_initial_delay_s,
            s.default_retry_backoff_factor, s.default_retry_max_delay_s) == (3, 1.0, 2.0, 60.0)
    assert (s.pool, s.managers_package, s.republish_after_s) == ("1c0.5m", "managers", 30.0)
    assert s.psycopg_url == "postgresql://u:p@h/db"

def test_env_overrides(monkeypatch):
    monkeypatch.setenv("HEARTBEAT_TIMEOUT_S", "4")
    assert Settings(database_url="x", rabbitmq_url="y").heartbeat_timeout_s == 4.0

def test_faults_parse_to_a_set():
    s = Settings(database_url="x", rabbitmq_url="y", faults="a.b:c@1, d.e:f@2")
    assert s.fault_set == frozenset({"a.b:c@1", "d.e:f@2"})

def test_every_setting_is_documented():
    lines = Path(".env.example").read_text().splitlines()
    documented = {line.split("=", 1)[0] for line in lines if line and not line.startswith("#")}
    assert documented == {name.upper() for cls in ALL_SETTINGS for name in cls.model_fields}

def test_system_clock_is_utc():
    assert SystemClock().now().utcoffset() == timedelta(0)

def test_json_line_carries_bound_ids(capsys):
    bind_context(run_id="r1", node="draft", tenant_id="t1")
    setup_logger("x").info("node_started", attempt=1)
    line = json.loads(capsys.readouterr().out.strip().splitlines()[-1])
    assert (line["event"], line["run_id"], line["node"], line["attempt"]) == ("node_started", "r1", "draft", 1)
    assert {"timestamp", "level", "logger"} <= line.keys()

def test_a_subclass_with_its_own_arguments_pickles_and_copies():
    err = DoorStuck("front", 3)                                # a test subclass whose __init__ takes (door, tries)
    assert pickle.loads(pickle.dumps(err)) == err and copy.deepcopy(err) == err and copy.copy(err) == err

def test_replace_keeps_the_class_and_its_attributes_and_updates_args():
    err = DoorStuck("front", 3).replace(message="still stuck", node="open", traceback=None)
    assert (type(err), err.args, str(err), err.node, err.tries) == (DoorStuck, ("still stuck",), "still stuck", "open", 3)

def test_errors_compare_by_their_five_fields_and_are_unhashable(): ...
def test_type_and_permanent_fall_back_to_the_class(): ...

# tests/test_conventions.py: each check is first pointed at a small bad tree in tmp_path, to see it fail
def test_a_module_holds_only_the_role_folders(): ...
def test_one_public_class_per_file_in_dto_services_repositories_models_errors_and_schemas(): ...
def test_errors_live_in_errors_folders_and_inherit_base_error(): ...       # and no file is named exception.py
def test_each_role_folder_imports_only_what_it_may(): ...
def test_modules_import_only_modules_below_them(): ...
def test_nothing_but_apps_segment_imports_managers(): ...
def test_file_names_are_unique(): ...
def test_a_module_init_loads_no_heavy_library(): ...                      # a fresh interpreter per module
```

`ALL_SETTINGS` is a tuple in the test file. It starts as `(Settings,)`; Tasks 19 and 20 add their own settings classes to it.

- [ ] **Step 2: Implement**

structlog with `merge_contextvars`, an ISO timestamp, the level, the logger name and `JSONRenderer`, written to stdout. Processes call `configure_logging(settings.log_level)`; bound context reaches LangGraph's node threads but not plain threads or child processes. `consumer_timeout_s` defaults to 86400. `health_file` and `otel_exporter_otlp_endpoint` default to empty, which switches the feature off. `.env.example` has one line per field, each with a one-line comment above it.

`BaseError` keeps its five fields as attributes. `replace` copies the instance's attributes rather than calling the constructor again, because a subclass's constructor takes its own arguments, and sets `args` to the new message so `str()` and pickling agree with it. `__reduce__` rebuilds an error from its class, `args` and attribute dictionary for the same reason. The conventions test reads files with `ast` and walks `core/`, `modules/` and `apps/`; with no modules yet, its checks pass on the folders that exist and are proven on the bad trees.

- [ ] **Step 3: Verify and commit**

Run: `make format lint check-types test`. Expected: all pass, lint and types clean.

```bash
git add -A && git commit -m "feat(core): add settings, logging, the clock, the base error and the conventions test"
```

---

### Task 3: Repo files, Makefile, git hooks, worktrees and the devcontainer

**Files:**
- Create: `.editorconfig`, `.gitattributes`, `.dockerignore`, `.worktreeinclude`, `.config/wt.toml`, `.devcontainer/{devcontainer.json,Dockerfile}`
- Create: `.githooks/{pre-commit,commit-msg,pre_commit.py,commit_msg.py}`, `scripts/{__init__.py,doctor.py,check_suppressions.py}`
- Modify: `Makefile` (add `setup`, `doctor`, `up`, `down`, `logs`, `ps`; extend `lint`), `pyproject.toml` (add `.githooks` to `pythonpath`, `testpaths`, the coverage source and the basedpyright `include`)
- Test: `.githooks/tests/{test_commit_msg.py,test_pre_commit.py}`, `scripts/tests/{test_doctor.py,test_check_suppressions.py}`

**Interfaces:**
- Produces: `commit_msg.check(message: str) -> str | None` (the reason for a refusal, or `None`), `commit_msg.main(argv: Sequence[str]) -> int`; `pre_commit.main() -> int`.
- Produces: `scripts.check_suppressions.find_suppressions(source: str) -> list[Finding]` with `Finding(line: int, kind: str)`, and a command line that scans every tracked `.py` file; `scripts.doctor.compare_env(example: str, env: str) -> EnvDiff` with `EnvDiff(missing: tuple[str, ...], extra: tuple[str, ...])`.

- [ ] **Step 1: Write the failing tests**

```python
@pytest.mark.parametrize(("message", "ok"), [
    ("feat(workers): run a segment in a child process", True),
    ("fix(runs)!: return 409 for a second approval", True),
    ("docs(repo): add the design notes", True),
    ("Merge branch 'x'", True),
    ("add stuff", False), ("feat: no scope", False), ("feat(nope): unknown scope", False),
    ("feat(runs): " + "x" * 101, False), ("feat(runs): ends with a period.", False),
])
def test_check(message, ok): assert (check(message) is None) is ok

def test_main_exits_1_and_prints_the_reason(tmp_path, capsys): ...
def test_pre_commit_formats_lints_and_restages(git_repo): ...       # a badly formatted staged file is formatted in the index
def test_pre_commit_fails_on_an_error_ruff_cannot_fix(git_repo): ...
def test_pre_commit_refuses_a_staged_file_with_unstaged_changes(git_repo): ...
def test_pre_commit_refuses_a_suppression_comment(git_repo): ...
def test_the_launchers_run(git_repo): ...                           # `.githooks/commit-msg <file>` exits 1 for "add stuff"

def test_find_suppressions():
    kinds = [f.kind for f in find_suppressions(SAMPLE)]             # SAMPLE has one of each, plus the same words in a string
    assert kinds == ["type-ignore", "pyright-ignore", "noqa", "no-cover", "skip", "skipif", "xfail", "skip-call"]

def test_cli_lists_file_and_line_and_exits_1(tmp_path, capsys): ...
def test_compare_env(): assert compare_env("A=1\nB=2\n", "A=9\nC=3\n") == EnvDiff(missing=("B",), extra=("C",))
def test_doctor_prints_each_check_and_exits_1_when_one_fails(capsys): ...   # probes are passed in
```

- [ ] **Step 2: Implement**

- **Commit messages.** Types `build`, `chore`, `docs`, `feat`, `fix`, `perf`, `refactor`, `revert`, `test`. Scopes: `core`, `apps`, each module under `modules/` (`retry`, `workflows`, `runs`, `dispatch`, `schedules`, `graph`, `workers`, `llm`, `telemetry`), and `repo`, `deps`, `docs`, `claude`, `githooks`, `scripts`, `docker`, `migrations`, `tests`, `external`, `managers`. `workflows` covers both the module and the YAML folder. The hook keeps its own list; tooling has no app constants. The first line is at most 100 characters and does not end with a period. A line starting `Merge ` passes.
- **`pre_commit.py`.** Takes the staged `.py` files. It refuses if any of them also has unstaged changes, because re-staging would commit those too. Otherwise it runs `ruff format` and `ruff check --fix` on them, stages them again, and fails if ruff or `find_suppressions` still reports anything.
- **`find_suppressions`.** Comments are read with `tokenize` and skip markers with `ast`, so the same words inside a string are never flagged.
- **Launchers.** `.githooks/pre-commit` and `.githooks/commit-msg` are two-line scripts that `exec uv run python` the module beside them, because git needs those exact file names.
- **Makefile.** `setup`: `uv sync`, copy `.env.example` to `.env` if there is none, `git config core.hooksPath .githooks`, `docker compose pull`. Safe to run again. `doctor`: `uv`, `docker` and `git` on the path, the Docker daemon up, `core.hooksPath` set, `.env` in step with `.env.example`, and the API's `/readyz` when the stack is up. `lint` gains `python -m scripts.check_suppressions`, `shellcheck` over `scripts/**/*.sh` and `hadolint docker/Dockerfile`, the last two skipped while those files do not exist yet. `up`, `down`, `logs`, `ps` wrap `docker compose`.
- **`.config/wt.toml`.** Two `[[pre-start]]` entries, `env = "wt step copy-ignored"` and `install = "uv sync --frozen"`; `[pre-merge]` with `checks = "make lint check-types test"`. `.worktreeinclude` lists `.env`.
- **Devcontainer.** Python 3.14 with uv in the Dockerfile, the docker-in-docker feature, `postCreateCommand: "make setup"`, ports 8000, 3000 and 15672 forwarded, and the Python, ruff and basedpyright editor extensions.

- [ ] **Step 3: Verify and commit**

Run: `make setup && make doctor && make format lint check-types test`. Expected: doctor prints `ok` for every check except the API, which is `skipped` while the stack is down; the tests pass. Then try a commit with the message `bad`: the hook refuses it.

```bash
git add -A && git commit -m "build(repo): add git hooks, setup, doctor, worktree and devcontainer config"
```

---

### Task 4: The Claude Code setup

**Files:**
- Create: `CLAUDE.md`, `.claude/settings.json`
- Create: `.claude/hooks/{hook_io.py,format_file.py,suppressions.py,guard_files.py,bash_guard.py,verify_turn.py,statusline.py}`
- Create: `.claude/rules/{python.md,tests.md,docs.md,claude-setup.md,state-machines.md,workflows.md,database.md}`
- Create: `.claude/agents/{reviewer.md,python-reviewer.md,test-writer.md,verifier.md}`
- Create: `.claude/skills/{setup,dev,verify,write-tests,add-env-var}/SKILL.md`
- Modify: `pyproject.toml` (add `.claude/hooks` to `pythonpath`, `testpaths`, the coverage source and the basedpyright `include`)
- Test: `.claude/hooks/tests/test_*.py` (one file per hook), `tests/test_claude_setup.py`

**Interfaces:**
- Produces: `guard_files.decide(path: str, tracked: Set[str]) -> Literal["allow", "ask", "deny"]`; `bash_guard.decide(command: str) -> str | None` (the reason for a refusal); each hook module has `main() -> int` that reads the event from stdin through `hook_io.read_event()`.

- [ ] **Step 1: Write the failing tests**

```python
@pytest.mark.parametrize(("path", "decision"), [
    ("uv.lock", "deny"), (".env", "deny"), ("migrations/versions/0001_initial.py", "deny"),
    ("migrations/versions/0002_new.py", "allow"), (".claude/settings.json", "ask"),
    (".claude/hooks/guard_files.py", "ask"), (".githooks/pre-commit", "ask"), ("pyproject.toml", "ask"),
    ("core/clock.py", "allow"), (".env.example", "allow"),
])
def test_guard_files(path, decision):
    assert guard_files.decide(path, tracked={"migrations/versions/0001_initial.py"}) == decision

@pytest.mark.parametrize(("command", "refused"), [
    ("git commit --no-verify -m x", True), ("git commit -n -m x", True), ("git push --no-verify", True),
    ("git config core.hooksPath /dev/null", True), ("echo X=1 >> .env", True), ("sed -i s/a/b/ uv.lock", True),
    ("rm migrations/versions/0001_initial.py", True), ("tee .claude/settings.json < x", True),
    ("cat uv.lock", False), ("uv add httpx", False), ("git commit -m 'feat(runs): x'", False), ("make lint", False),
])
def test_bash_guard(command, refused): assert (bash_guard.decide(command) is not None) is refused

def test_format_file_formats_python_and_reports_what_ruff_cannot_fix(tmp_path): ...   # exit 2, ruff's output on stderr
def test_format_file_leaves_other_files_alone(tmp_path): ...
def test_suppressions_blocks_an_edit_that_adds_one(tmp_path): ...                     # exit 2
def test_verify_turn_passes_when_nothing_changed(git_repo): ...
def test_verify_turn_sends_failures_back(git_repo): ...                               # exit 2, the failing output on stderr
def test_verify_turn_does_nothing_when_it_already_sent_the_turn_back(): ...            # stop_hook_active: exit 0
def test_statusline_prints_branch_changed_files_and_model(git_repo): ...
def test_a_hook_given_input_it_cannot_read_reports_it_without_blocking(): ...          # exit 1

# tests/test_claude_setup.py
def test_settings_parse_and_every_hook_command_names_a_file(): ...
def test_every_allowed_make_target_exists(): ...
def test_env_and_key_files_cannot_be_read(): ...
def test_every_rule_skill_and_agent_has_its_frontmatter(): ...
def test_claude_md_names_every_make_target_every_skill_and_the_eight_principles(): ...
```

- [ ] **Step 2: Write the hooks and `settings.json`**

- `guard_files` (before an edit): denies `uv.lock`, `.env` and any migration already tracked in git; asks for `.claude/**`, `.githooks/**`, `pyproject.toml` and `CLAUDE.md`.
- `bash_guard` (before a shell command): refuses `--no-verify` and `-n` on a commit or push, a change to `core.hooksPath`, and a write (`>`, `>>`, `tee`, `sed -i`, `rm`, `mv`, `cp`, `truncate`) aimed at a path `guard_files` denies or asks about.
- `format_file` (after an edit): runs `ruff format` and `ruff check --fix` on a `.py` file and sends back whatever ruff could not fix.
- `suppressions` (after an edit): runs `find_suppressions` from Task 3 on the edited file.
- `verify_turn` (when a turn ends): on the changed `.py` files, runs `ruff check`, `ruff format --check`, `basedpyright` and the unit tests in the `tests/` folders beside them; sends the failing output back once.
- `statusline`: `dagrunner · <branch> · <n> changed · <model>`.
- `settings.json`: allows the `make` targets of §27 plus `uv run ruff`, `uv run basedpyright`, `uv run pytest`, `uv sync`, `docker compose ps` and `logs`, `wt list` and `wt switch`, and read-only git. Asks for `git commit`, `git push`, `git reset --hard`, `git clean`, `make down`. Denies reading `.env`, `*.pem` and `*.key`. Attribution lines are switched off for commits; I check the key names against the schema the file's `$schema` points at when writing it. Each hook runs as `uv run --quiet python "$CLAUDE_PROJECT_DIR/.claude/hooks/<name>.py"`.

- [ ] **Step 3: Write `CLAUDE.md`**

Four parts: what this is (two lines, pointing at the spec and this plan), the commands table of §27, the layout of §20, and these two lists.

Principles, each stated as a rule that is not traded away:

1. **Open for extension, closed for modification.** A new workflow, pool, limit, retry rule, listener, scheduler job, broker or command is a new class or file behind an existing protocol (§18). If a feature needs an edit to an existing class, say so before making it.
2. **State machines are explicit.** A lifecycle is a machine with states and named events (§9), and only the `Transitioner` writes a `state` column. No state hides in a boolean flag, a timestamp, a nullable column or nested conditions; one found in review becomes states and events.
3. **The database decides; the broker only delivers.** A message carries a run ID and nothing else.
4. **Repositories return DTOs**, frozen dataclasses, never ORM objects. A repository maps a model to a DTO and a router maps a DTO to a schema.
5. **Platform code knows nothing about a workflow's domain.** Tickets, severity and video live in `managers/` only.
6. **The simplest design that works, in small readable pieces.** One feature per module, one public class per file, one operation per service, dependencies through constructors, one `main.py` per process, no hidden machinery on the critical path. Every error inherits `BaseError` and lives in its own file under `errors/`; only real tunables go in `constants/`.
7. **Strict by default.** No suppression comments, no `cast`, no marker comments, 100% line and branch coverage, data parsed by a schema at every boundary, no silent fallbacks, durations with their unit, the layering of each role folder checked.
8. **Tests run against the real Postgres and RabbitMQ.** Third parties are fakes that speak the real protocol.

Working rules:

- Scope comes first: brainstorm, then spec, then plan, then build. A scope question is a functional fork ("can I assume X, or can it be Y, and if Y do you want Z?"), never an implementation default. Every decision is mine until the plan is locked, and only the locked plan is built.
- Work is committed in small Conventional Commits straight to `master`. Commit or push only when I ask for it.
- Conventional Commits with a scope. Commit messages, docs and comments are in the first person, in plain prose, with the reasoning. No attribution lines, nothing that names a tool that helped write the file, and nothing a reader of this repo cannot open.
- Worktrees go through worktrunk (`wt`) only.
- A review or audit starts from the source, not from an earlier review's notes.
- Report what happened: failing output as it was printed, skipped steps named.
- Before calling a change done, run `make format lint check-types test`, and `make test-integration` for anything that touches Postgres, RabbitMQ or a child process.

- [ ] **Step 4: Write the rules, agents and first skills**

| Rule | `paths` | Says |
|---|---|---|
| `python.md` | `**/*.py` | The layout and code standard of §20: modules and role folders, one class per file, layering per role folder, thin `__init__.py`, DTOs versus models versus schemas, errors and constants; types, no escape hatches, boundaries parsed, no silent fallbacks, units in names, a function at the complexity limit is split |
| `tests.md` | every `tests/` folder, `conftest.py` | Levels and markers; real services; fakes that speak the protocol; one behaviour per test, named as a sentence; nothing excluded from coverage |
| `docs.md` | `**/*.md` | First person, plain prose, reasoning included; a module README says what the module is for, its public names and its extension point |
| `claude-setup.md` | `.claude/**`, `CLAUDE.md` | Hooks are Python run with uv and have tests; a new guard gets its test first |
| `state-machines.md` | `core/statemachine/**`, `modules/*/machines/**`, `modules/*/enums/**`, `modules/runs/services/**`, `migrations/**` | How to add a state or an event; what counts as hidden state; regenerate `docs/state-machines.md` |
| `workflows.md` | `managers/**`, `workflows/**` | Writing a graph and its YAML: registration, the step rule, tasks for work that must not repeat, the three node helpers, when a version is bumped |
| `database.md` | `core/database/**`, `modules/*/models/**`, `modules/*/repositories/**`, `migrations/**` | Each table's model lives in its module; repositories map models to DTOs; guarded updates; `FOR UPDATE SKIP LOCKED`; a schema change is a new migration and an applied one is never edited; every JSON column has a codec |

Agents: `reviewer` reviews a whole change against the spec and the principles; `python-reviewer` checks types, layering and error handling; `test-writer` writes tests to `tests.md`; `verifier` runs the checks and reports their output as printed.

Skills, each a numbered runbook with exact files and commands: `setup` (`make setup`, `make doctor`), `dev` (run the stack, read logs, run one process by hand), `verify` (the order of checks before calling something done), `write-tests` (which level, which fixtures, which marker), `add-env-var` (the `Settings` field, `.env.example`, Compose, the README, the test). `add-workflow`, `add-node` and `debug-run` are written in Task 26, once the files they name exist.

- [ ] **Step 5: Verify and commit**

Run: `make format lint check-types test`. Expected: all pass; the hook modules are at 100% coverage.

```bash
git add -A && git commit -m "chore(claude): add CLAUDE.md, hooks, rules, agents and the first skills"
```

---

### Task 5: The state machine, the run's values and the run machine

**Files:**
- Create: `core/statemachine/{__init__.py,transition.py,state_machine.py,README.md}`, `core/statemachine/errors/{__init__.py,base_error.py,invalid_transition_error.py,invalid_machine_definition_error.py}`
- Create: `modules/runs/{__init__.py,runs_module.py,README.md}`, `modules/runs/enums/{run_state.py,run_event.py,trigger.py,step_outcome.py}`, `modules/runs/machines/run_machine.py`, `modules/runs/errors/{__init__.py,base_error.py}`
- Create: `modules/runs/dto/{run_dto.py,new_run_dto.py,run_update_dto.py,run_step_dto.py,progress_dto.py,approval_request_dto.py,approval_record_dto.py,finished_dto.py,paused_dto.py,stopped_dto.py,node_failed_dto.py,cancelled_dto.py,released_dto.py,segment_outcome_dto.py}`
- Create: `modules/runs/dto/state_change_dto.py`
- Create: `scripts/state_docs.py`, `docs/state-machines.md` (generated); modify `Makefile` (add `state-docs`)
- Test: `core/statemachine/tests/test_state_machine.py`, `modules/runs/tests/test_run_machine.py`, `scripts/tests/test_state_docs.py`

**Interfaces:**
- Produces the run's values in `modules/runs` (every DTO is a frozen dataclass with `slots=True`, one per file):
  - `RunState` (`enums/run_state.py`, with `FINISHED_STATES`, `IN_PROGRESS_STATES = {READY, DISPATCHED, RUNNING, RETRY_WAIT, CANCELLING}` and `NODE_SLOT_STATES = {DISPATCHED, RUNNING, CANCELLING}` beside it) and `RunEvent` (`enums/run_event.py`), `StrEnum`s with the values of §9; `Trigger` and `StepOutcome` (`StrEnum`).
  - `Run` (`dto/run_dto.py`) with every column of §10, its `error` a `BaseError | None`; `NewRun(workflow_name, workflow_version, tenant_id, input, idempotency_key, request_hash, trigger, schedule_name, schedule_fire_at, traceparent)`; `RunUpdate` (a `TypedDict`, `total=False`, one key per column an event may set); `RunStep`; `Progress(node, done, total, note, at)`; `ApprovalRequest(node, payload, requested_at)`; `ApprovalRecord`.
  - What a segment can end as: `Finished(result)`, `Paused(node, payload)`, `Stopped(next_nodes)`, `NodeFailed(node, error: BaseError)`, `Cancelled()`, `Released()`, one file each. `dto/segment_outcome_dto.py` holds `type SegmentReport = Finished | Paused | Stopped | NodeFailed`, what a child may write, and `type SegmentOutcome = SegmentReport | Cancelled | Released`, what gets recorded.
  - `RunsError(BaseError)` in `errors/base_error.py`.
- Produces: `StateChange(run_id, event, from_state, to_state, at, detail)` in `modules/runs/dto/state_change_dto.py`.
- Produces the generic machine in `core/statemachine`: `Transition[S, E](event, sources: frozenset[S], target)`; `StateMachine[S, E](name, initial, transitions)` with `target(event, state) -> S` (raises `InvalidTransition`), `can_fire(event, state) -> bool`, `permitted_events(state) -> frozenset[E]`, `in_order(states) -> tuple[S, ...]`, properties `states`, `events`, `final_states`, and `describe() -> JsonObject` (`{name, initial, states, final_states, events, transitions: [{event, from, to}]}`), `to_mermaid() -> str`. `InvalidTransition(StateMachineError)` carries `machine`, `event`, `state` and `permitted`; `InvalidMachineDefinition(StateMachineError)` is raised when a machine is built with a transition that has no sources or an event that leads two ways from one state.
- Produces: `RUN_MACHINE: StateMachine[RunState, RunEvent]` in `modules/runs/machines/run_machine.py`; `scripts.state_docs.render() -> str`.

- [ ] **Step 1: Write the failing tests**

```python
def test_target_and_invalid_transition():
    door = StateMachine("door", Door.OPEN, [Transition(Ev.SHUT, frozenset({Door.OPEN}), Door.CLOSED)])
    assert door.target(Ev.SHUT, Door.OPEN) is Door.CLOSED
    with pytest.raises(InvalidTransition) as err:
        door.target(Ev.SHUT, Door.CLOSED)
    assert (err.value.event, err.value.state, err.value.permitted) == (Ev.SHUT, Door.CLOSED, frozenset())

def test_one_event_cannot_lead_two_ways_from_one_state(): ...     # InvalidMachineDefinition when the machine is built
def test_permitted_events_final_states_describe_and_mermaid(): ...

Q, RD, D, R, RW, AA, C, S, F, RJ, CD = RunState   # in the order §9 lists them
TABLE = [
    (E.ADMIT, {Q}, RD), (E.DISPATCH, {RD}, D), (E.CLAIM, {D}, R), (E.HAND_OFF, {R}, RD),
    (E.PAUSE_FOR_APPROVAL, {R}, AA), (E.SUCCEED, {R}, S), (E.SCHEDULE_RETRY, {R}, RW), (E.FAIL, {R}, F),
    (E.RELEASE, {R}, RD), (E.REQUEST_CANCEL, {R}, C), (E.CONFIRM_CANCEL, {C}, CD), (E.RETRY_DUE, {RW}, RD),
    (E.APPROVE, {AA}, RD), (E.REJECT, {AA}, RJ), (E.CANCEL, {Q, RD, D, RW, AA}, CD), (E.REPLAY, {F}, RD),
]

@pytest.mark.parametrize(("event", "sources", "target"), TABLE)
def test_run_machine_matches_the_table(event, sources, target):
    for state in RunState:
        if state in sources:
            assert RUN_MACHINE.target(event, state) is target
        else:
            with pytest.raises(InvalidTransition):
                RUN_MACHINE.target(event, state)

def test_the_table_covers_every_event(): assert {row[0] for row in TABLE} == set(RunEvent)
def test_final_states(): assert RUN_MACHINE.final_states == {S, RJ, CD}
def test_failed_is_finished_but_replayable(): assert F in FINISHED_STATES and RUN_MACHINE.permitted_events(F) == {E.REPLAY}
def test_state_docs_are_current(): assert Path("docs/state-machines.md").read_text() == render()
```

- [ ] **Step 2: Implement**

A machine is data: it stores its transitions and answers questions about them (`target`, `can_fire`, `permitted_events`), nothing else. `InvalidTransition` derives from `BaseError`, so it pickles, copies and is stored like any other error. `final_states` are the states no event leaves. `scripts/state_docs.py` writes one section per machine with a table of events and the `to_mermaid()` diagram; `make state-docs` runs it. The file starts with the run machine; Task 15 adds the supervision machine.

- [ ] **Step 3: Verify and commit**

Run: `make state-docs && make format lint check-types test`. Expected: all pass.

```bash
git add -A && git commit -m "feat(runs): add the generic state machine, the run's values and the run machine"
```

---

### Task 6: Retry settings, policy and error classifier

**Files:**
- Create: `modules/retry/{__init__.py,retry_module.py,README.md}`, `modules/retry/dto/{retry_settings_dto.py,retry_decision_dto.py}`, `modules/retry/services/{exponential_backoff.py,default_error_classifier.py}`
- Create: `modules/retry/protocols/{__init__.py,retry_policy_protocol.py,error_classifier_protocol.py}`, `modules/retry/errors/{__init__.py,base_error.py,permanent_error.py}`, `modules/retry/constants/retry_constants.py`
- Test: `modules/retry/tests/test_exponential_backoff.py`, `test_default_error_classifier.py`

**Interfaces:**
- Produces: `RetrySettings(max_attempts, initial_delay_s, backoff_factor, max_delay_s)` (`dto/retry_settings_dto.py`); `RetryDecision(retry: bool, delay_s: float)`; protocol `RetryPolicy.decide(settings: RetrySettings, attempt: int, error: BaseError) -> RetryDecision`, where `attempt` is the number of the attempt that just failed, counting from 1; `ExponentialBackoff(rand: Callable[[], float])` in `services/exponential_backoff.py`.
- Produces: protocol `ErrorClassifier.classify(exc: BaseException, node: str | None) -> BaseError`; `DefaultErrorClassifier` in `services/default_error_classifier.py`; `RetryError(BaseError)` and `PermanentError(RetryError)` (`type = "permanent_error"`, `permanent = True`) in `errors/`.
- Produces: `MESSAGE_LIMIT_BYTES` and `TRACEBACK_LIMIT_BYTES` (8 KB) in `constants/retry_constants.py`, the two tunables of this module.

- [ ] **Step 1: Write the failing tests**

```python
RETRY = RetrySettings(max_attempts=10, initial_delay_s=1.0, backoff_factor=2.0, max_delay_s=60.0)

@pytest.mark.parametrize(("attempt", "rand", "delay"), [(1, 1.0, 1.0), (2, 1.0, 2.0), (3, 0.0, 2.0), (7, 1.0, 60.0)])
def test_delay(attempt, rand, delay):
    assert ExponentialBackoff(rand=lambda: rand).decide(RETRY, attempt, RETRYABLE) == RetryDecision(True, delay)

def test_no_retry_once_the_attempts_are_used_up():
    assert ExponentialBackoff(rand=lambda: 1.0).decide(replace(RETRY, max_attempts=3), 3, RETRYABLE).retry is False

def test_no_retry_for_a_permanent_error():
    assert ExponentialBackoff(rand=lambda: 1.0).decide(RETRY, 1, PERMANENT).retry is False

@pytest.mark.parametrize(("exc", "permanent"), [
    (validation_error(), True), (MemoryError(), True),
    (http_error(404), True), (http_error(408), False), (http_error(429), False), (http_error(503), False),
    (TimeoutError(), False), (RuntimeError("boom"), False),
])
def test_classify(exc, permanent):
    info = DefaultErrorClassifier().classify(exc, node="send")
    assert (info.permanent, info.node, info.type) == (permanent, "send", type(exc).__name__)

def test_a_base_error_comes_back_as_it_is_with_the_node_filled_in():
    info = DefaultErrorClassifier().classify(PermanentError("no"), node="send")
    assert (info.type, info.permanent, info.node) == ("permanent_error", True, "send")

def test_a_permanent_cause_makes_the_result_permanent(): ...         # RuntimeError raised `from` a PermanentError
def test_a_base_error_with_a_permanent_cause_is_permanent(): ...     # a retryable BaseError raised `from` a PermanentError
def test_an_implicit_context_is_not_a_cause(): ...                   # raised while handling a PermanentError, without `from`
```

- [ ] **Step 2: Implement**

`delay_s = min(max_delay_s, initial_delay_s * backoff_factor ** (attempt - 1)) * (0.5 + 0.5 * rand())`, and `retry = not error.permanent and attempt < max_attempts`. The classifier returns a `BaseError` as it is, through `replace`, with the node and traceback filled in where they were missing, and wraps any other exception in a `BaseError` whose `type` is its class name. In both cases the result is permanent when the exception, or any explicit cause of it (`raise ... from`, followed through `__cause__` only, stopping if the chain loops), is a permanent `BaseError` such as `PermanentError`, a pydantic `ValidationError`, a `MemoryError`, or an `httpx.HTTPStatusError` whose status is 4xx other than 408 and 429. `RETRYABLE_CLIENT_STATUSES` is that rule, so it stays in the classifier; the message and traceback keep only their last `MESSAGE_LIMIT_BYTES` and `TRACEBACK_LIMIT_BYTES`.

- [ ] **Step 3: Verify and commit**

Run: `make format lint check-types test`. Expected: all pass.

```bash
git add -A && git commit -m "feat(retry): add exponential backoff and the error classifier"
```

---

### Task 7: Workflow values, settings files, registry and graph shape

**Files:**
- Create: `modules/workflows/{__init__.py,workflows_module.py,README.md}`, `workflows/pools.yaml`
- Create: `modules/workflows/dto/{resources_dto,pool_dto,run_concurrency_dto,node_concurrency_dto,node_settings_dto,schedule_entry_dto,workflow_snapshot_dto,schedule_dto,graph_shape_dto,node_defaults_dto,discovery_error_dto}.py`
- Create: `modules/workflows/schemas/{strict_schema,resources_file,retry_file,tenant_run_limits_file,run_concurrency_file,tenant_node_limits_file,node_concurrency_file,defaults_file,node_file,schedule_file,workflow_file,pool_file,pools_file}.py`
- Create: `modules/workflows/services/{parse_duration,parse_cpu,parse_memory,load_yaml_model,load_pools,load_workflow_file,workflow_registry,pool_for_step,build_snapshot}.py`
- Create: `modules/workflows/errors/{__init__,base_error,workflow_already_registered_error,workflow_version_not_available_error,not_a_graph_error,step_rule_violation_error,registration_error}.py`
- Create: `modules/graph/services/shape_of.py`, `modules/graph/protocols/{edge_protocol,drawing_protocol,compiled_protocol,compilable_protocol}.py`
- Create: `tests/support/{__init__.py,managers/samples/graph.py,managers/broken/graph.py}`
- Test: `modules/workflows/tests/test_{parse_duration,quantities,load_pools,load_workflow_file,workflow_registry,pool_for_step,build_snapshot}.py`, `modules/graph/tests/test_shape_of.py`

**Interfaces:**
- Produces the workflow's values in `modules/workflows/dto/` (frozen, slotted, one per file): `Resources(cpu_millis, memory_bytes)`, `Pool(name, cpu_millis, memory_bytes)`, `RunConcurrency(max_runs, per_tenant_max_runs, per_tenant_overrides)`, `NodeConcurrency(max, per_tenant_max, per_tenant_overrides)`, `NodeSettings(name, runs_on, resources, retry: RetrySettings, timeout_s, concurrency)`, `ScheduleEntry(name, cron, tenant_id, input)`, `WorkflowSnapshot(name, version, description, entry_nodes, nodes, concurrency, schedules, graph_hash, content_hash)`, `Schedule(workflow_name, name, cron, tenant_id, input, next_fire_at)`.
- Produces: `parse_duration(text: str) -> float` (seconds); `parse_cpu(text: str) -> int` (millicores); `parse_memory(text: str) -> int` (bytes), which raise `ValueError` on bad text because they run inside the settings files' pydantic validators (the one place a built-in error is the contract); `load_pools(path: Path) -> Mapping[str, Pool]`, each in its own file under `services/`.
- Produces: `WorkflowFile` (`schemas/workflow_file.py`, pydantic, `extra="forbid"`, the fields of §7, built from one model per file) and `load_workflow_file(path: Path) -> WorkflowFile`.
- Produces in `services/workflow_registry.py`: `workflow(name: str, *, version: int)` (decorator for a function that builds a graph); `get_builder(name: str, version: int) -> Callable[[], object]`, raising `WorkflowVersionNotAvailable`; `discover_workflows(package: str) -> list[DiscoveryError]` with `DiscoveryError(module, message)` (`dto/discovery_error_dto.py`).
- Produces: `GraphShape(nodes: tuple[str, ...], edges: tuple[tuple[str, str, bool], ...], entry_nodes: tuple[str, ...])` with property `graph_hash: str`; `shape_of(graph: object) -> GraphShape` in `modules/graph/services/shape_of.py`, raising `NotAGraph`.
- Produces: `pool_for_step(snapshot: WorkflowSnapshot, nodes: Sequence[str]) -> str`, raising `StepRuleViolation(code, message)` with codes `step_spans_pools` and `limited_node_not_alone`.
- Produces: `NodeDefaults(timeout_s: float, retry: RetrySettings)`; `build_snapshot(file: WorkflowFile, shape: GraphShape, pools: Mapping[str, Pool], defaults: NodeDefaults) -> WorkflowSnapshot`, raising `RegistrationError(code, message)`. The errors derive from `WorkflowsError(BaseError)`.

- [ ] **Step 1: Write the failing tests**

```python
@pytest.mark.parametrize(("text", "seconds"), [("30s", 30.0), ("5m", 300.0), ("2h", 7200.0)])
def test_parse_duration(text, seconds): assert parse_duration(text) == seconds

@pytest.mark.parametrize("text", ["30", "5 m", "-1s", "1d", ""])
def test_bad_duration(text):
    with pytest.raises(ValueError): parse_duration(text)

def test_quantities():
    assert (parse_cpu("250m"), parse_cpu("2")) == (250, 2000)
    assert (parse_memory("256Mi"), parse_memory("2Gi")) == (268435456, 2147483648)

def test_pools_file(): assert load_pools(Path("workflows/pools.yaml"))["2c2m"] == Pool("2c2m", 2000, 2147483648)
def test_loads_the_example_of_section_7(tmp_path): ...               # every field of the §7 example lands in WorkflowFile
def test_an_unknown_field_is_rejected(tmp_path): ...

def test_decorator_registers_and_a_missing_version_raises(): ...
def test_registering_one_name_and_version_twice_fails(): ...
def test_discover_imports_every_manager_and_reports_a_broken_one():
    errors = discover_workflows("tests.support.managers")
    assert [e.module for e in errors] == ["tests.support.managers.broken.graph"]
    assert get_builder("linear", 1) is not None

def test_shape_of_reads_nodes_edges_and_entry_nodes():
    shape = shape_of(triage_like())                                   # the graph of §7
    assert shape.nodes == ("approval", "classify", "draft", "send") and shape.entry_nodes == ("classify",)
    assert ("draft", "approval", True) in shape.edges and ("classify", "draft", False) in shape.edges
def test_the_hash_changes_with_an_edge_and_not_with_a_node_body(): ...
def test_shape_of_something_else_raises_not_a_graph(): ...

def test_pool_for_step():
    assert pool_for_step(SNAPSHOT, ["a", "b"]) == "1c0.5m"
    with pytest.raises(StepRuleViolation, match="step_spans_pools"): pool_for_step(SNAPSHOT, ["a", "heavy"])
    with pytest.raises(StepRuleViolation, match="limited_node_not_alone"): pool_for_step(SNAPSHOT, ["a", "slot"])

def test_build_snapshot_resolves_defaults_and_overrides():
    snap = build_snapshot(EXAMPLE, TRIAGE_SHAPE, POOLS, DEFAULTS)     # the §7 example
    assert snap.nodes["send"].retry == RetrySettings(5, 1.0, 2.0, 60.0)
    assert snap.nodes["draft"].retry == RetrySettings(3, 1.0, 2.0, 60.0)
    assert (snap.nodes["draft"].runs_on, snap.nodes["draft"].timeout_s) == ("1c0.5m", 120.0)
    assert snap.nodes["send"].concurrency == NodeConcurrency(4, 2, {TenantId("7f3c1e0a"): 3})
    assert snap.entry_nodes == ("classify",)
def test_platform_defaults_apply_when_the_file_gives_none(): ...     # timeout 300.0, retry (3, 1.0, 2.0, 60.0)

@pytest.mark.parametrize(("change", "code"), [
    (node_not_in_graph, "unknown_node"), (pool_not_in_pools, "unknown_pool"), (no_runs_on_anywhere, "no_pool"),
    (resources_over_the_pool, "resources_exceed_pool"), (two_schedules_one_name, "duplicate_schedule"),
    (cron_of_six_fields_of_junk, "invalid_cron"), (entry_nodes_on_two_pools, "step_spans_pools"),
    (limited_entry_node_with_company, "limited_node_not_alone"),
])
def test_registration_errors(change, code):
    with pytest.raises(RegistrationError) as err: build_snapshot(*change(EXAMPLE, TRIAGE_SHAPE), POOLS, DEFAULTS)
    assert err.value.code == code
```

- [ ] **Step 2: Implement**

- The registry stores `Callable[[], object]`, so `modules/workflows` never imports LangGraph. `shape_of` in `modules/graph/services/shape_of.py` is where a graph is recognised: it compiles the `StateGraph` without a checkpointer and reads `get_graph()`. Entry nodes are the targets of edges from the start node; `edges` holds `(source, target, conditional)`, sorted.
- `discover_workflows` imports the `graph` module of every sub-package and collects a failure instead of raising, so one broken manager cannot hide the others.
- `graph_hash` is the SHA-256 of the sorted nodes and edges as canonical JSON; `content_hash` is the same over the resolved settings.
- A node's settings resolve in this order: its own entry under `nodes`, then the file's `defaults`, then `NodeDefaults`. A node with no `runs_on` after that is the error `no_pool`. The step rule is applied to the entry nodes here and to every hand-off in Task 14.
- `tests/support/managers/samples/graph.py` registers the graphs the later tests share: `linear` (a, b, c on `1c0.5m`), `two_pools` (split on `1c0.5m`, heavy on `2c2m`, publish on `1c0.5m`), `limited` (a, slot with a limit of 1, c), `gated` (a, gate asking for approval, c), `flaky` (a, shaky failing until a given attempt, c), `slow` (a, wait sleeping for as long as its input says, c), `fan` (a, then x on `1c0.5m` and y on `2c2m` in one step) and `versioned` at versions 1 and 2. Their YAML files are added in Task 9.

- [ ] **Step 3: Verify and commit**

Run: `make format lint check-types test`. Expected: all pass.

```bash
git add -A && git commit -m "feat(workflows): add the workflow values, the settings files, the registry, the graph shape and the step rule"
```

---

### Task 8: The database layer, the models and the repositories

**Files:**
- Create: `alembic.ini`, `migrations/{env.py,script.py.mako,versions/0001_initial.py}`
- Create: `core/database/{__init__.py,engine.py,base_model.py,json_codec.py,unit_of_work.py,README.md}`, `core/database/protocols/unit_of_work_protocol.py`, `core/database/errors/base_error.py`
- Create: `modules/runs/models/{run_model,run_step_model,approval_model,state_history_model}.py`, `modules/runs/repositories/{run_repository,run_step_repository,approval_repository,history_repository,run_codecs}.py`, `modules/runs/dto/run_filter_dto.py`, `modules/runs/protocols/{run_repository_protocol,run_step_repository_protocol,approval_repository_protocol,history_repository_protocol,runs_unit_of_work_protocol}.py`, `modules/runs/errors/{duplicate_idempotency_key_error,duplicate_schedule_tick_error}.py`
- Create: `modules/workflows/models/{workflow_version_model,schedule_model}.py`, `modules/workflows/repositories/{workflow_repository,schedule_repository,snapshot_codec}.py`, `modules/workflows/protocols/{workflow_repository_protocol,schedule_repository_protocol,workflows_unit_of_work_protocol}.py`
- Create: `modules/dispatch/{__init__.py,dispatch_module.py,README.md}`, `modules/dispatch/repositories/lock_repository.py`, `modules/dispatch/protocols/{lock_repository_protocol,dispatch_unit_of_work_protocol}.py`, `modules/dispatch/errors/base_error.py`
- Create: `apps/{__init__.py,postgres_unit_of_work.py}`, `tests/support/{builders.py,database.py,fakes.py}`; modify `conftest.py`
- Test: `modules/runs/tests/test_{run_repository,records}.py`, `modules/workflows/tests/test_{workflow_repository,schedule_repository}.py`, `modules/dispatch/tests/test_lock_repository.py`, `core/database/tests/test_unit_of_work.py`, `tests/test_migration.py`

**Interfaces:**
- Produces the transaction in `core/database`: protocol `UnitOfWork` (a context manager that rolls back unless `commit()` was called) and `SqlUnitOfWork`, which owns the session. Each module's protocol extends it with the repositories that module reads: `WorkflowsUnitOfWork` (`workflows`, `schedules`), `RunsUnitOfWork` (`runs`, `steps`, `approvals`, `history`, `workflows`) and `DispatchUnitOfWork(RunsUnitOfWork)` adding `locks`, each in its module's `protocols/` with its `type <M>UnitOfWorkFactory = Callable[[], <M>UnitOfWork]`. `DispatchUnitOfWork` extends `RunsUnitOfWork` because the dispatch operations hand their unit of work to the `Transitioner`.
- Produces: `PostgresUnitOfWork(SqlUnitOfWork)` in `apps/postgres_unit_of_work.py` with all seven attributes (`runs`, `steps`, `approvals`, `schedules`, `workflows`, `history`, `locks`), so it satisfies every narrow protocol; `make_uow_factory(engine: Engine) -> Callable[[], PostgresUnitOfWork]`.
- Produces `RunRepository` (`modules/runs/protocols/run_repository_protocol.py`; `PostgresRunRepository` in `modules/runs/repositories/run_repository.py`):
  - `insert(new: NewRun, run_id: RunId, now: datetime) -> Run`, raising `DuplicateIdempotencyKey` or `DuplicateScheduleTick` (both `RunsError`s)
  - `get(run_id: RunId, *, for_update: bool = False) -> Run | None`; `find_by_key(tenant_id: TenantId, key: str) -> Run | None`
  - `list(filter: RunFilter, limit: int, cursor: RunId | None) -> Sequence[Run]`, with `RunFilter(workflow, state, tenant_id)` (`modules/runs/dto/run_filter_dto.py`)
  - `transition(run_id, from_state: RunState, to_state: RunState, update: RunUpdate, segment: int | None) -> Run | None`
  - `update_owned(run_id: RunId, segment: int, update: RunUpdate) -> bool`: changes the row only while it is `running` in that segment
  - `select_queued(workflow_name, limit, after=None)`, `select_ready(limit, after=None)` (paging on `after: tuple[datetime, RunId]`, the last `(created_at, id)` read), `select_due_retries(now, limit)`, `select_stale(heartbeat_before, limit)`, `select_dispatched_before(pool, before, limit)`: oldest first, `FOR UPDATE SKIP LOCKED`
  - `count_in_progress(workflow_name: str, tenant_id: TenantId | None) -> int`; `count_holding_node(workflow_name: str, node: str, tenant_id: TenantId | None) -> int`
  - `workflows_with_queued() -> Sequence[str]`; `has_unfinished_schedule_run(workflow_name: str, schedule_name: str) -> bool`
- Produces: `RunStepRepository`, `ApprovalRepository` and `HistoryRepository` (`modules/runs`), each with `append(record) -> None` and `for_run(run_id) -> Sequence[...]`; `WorkflowRepository` with `get(name, version)`, `latest(name)`, `insert(snapshot, now)`, `all()` and `ScheduleRepository` with `for_workflow(name)`, `upsert(schedule)`, `delete(workflow_name, name)`, `select_due(now, limit)`, `set_next_fire(workflow_name, name, at)` (`modules/workflows`); `LockRepository.acquire(keys: Sequence[str]) -> None` (`modules/dispatch`). Each protocol sits in its module's `protocols/` and its Postgres class in `repositories/`.
- Produces the models, one per file: `RunModel`, `RunStepModel`, `ApprovalModel`, `StateHistoryModel` (`modules/runs/models/`), `WorkflowVersionModel`, `ScheduleModel` (`modules/workflows/models/`), all on `Base` from `core/database/base_model.py`.
- Produces: `create_engine_for(url: str) -> Engine` in `core/database/engine.py`; `DatabaseError(BaseError)`.
- Produces fixtures: `db_url` (a database cloned for each test from a migrated template that also holds LangGraph's checkpoint tables), `uow_factory` (built with `make_uow_factory`), `clock` (a `FakeClock` with `advance(seconds)`); builders `new_run(**overrides)` and `snapshot(**overrides)`.

- [ ] **Step 1: Write the failing tests** (all `integration`)

```python
def test_a_run_round_trips_with_its_json_columns_parsed(uow_factory): ...   # error, progress, approval_request come back as dataclasses
def test_an_idempotency_key_is_unique_per_tenant(uow_factory): ...          # same tenant raises; another tenant and no key do not
def test_one_cron_run_per_tick(uow_factory): ...                            # DuplicateScheduleTick
def test_transition_is_guarded_on_state_and_segment(uow_factory):
    run = insert_running(uow_factory, segment=2)
    assert transition(run, RunState.RUNNING, RunState.SUCCEEDED, segment=2) is not None
    assert transition(run, RunState.RUNNING, RunState.FAILED, segment=2) is None       # the state has moved on
    assert transition(other, RunState.RUNNING, RunState.SUCCEEDED, segment=1) is None  # a stale segment
def test_update_owned_needs_the_running_state_and_the_segment(uow_factory): ...
def test_select_ready_skips_rows_another_transaction_holds(uow_factory): ...
def test_counts(uow_factory):
    # one run in every state for tenant "a", plus a running run for tenant "b" whose segment starts at "slot"
    assert count_in_progress("wf", None) == 6 and count_in_progress("wf", TenantId("a")) == 5
    assert count_holding_node("wf", "slot", None) == 1 and count_holding_node("wf", "slot", TenantId("a")) == 0
def test_two_transactions_take_one_advisory_lock_in_turn(uow_factory): ...
def test_list_is_newest_first_with_filters_and_a_cursor(uow_factory): ...
def test_steps_approvals_and_history_append_and_read_back(uow_factory): ...
def test_snapshots_round_trip_and_latest_is_the_highest_version(uow_factory): ...
def test_schedules_upsert_delete_and_select_due(uow_factory): ...
def test_the_migration_matches_the_models(db_url): ...                      # alembic's compare_metadata finds no difference
```

- [ ] **Step 2: Implement**

- `state` is text with a check constraint listing the eleven states. JSON columns are `JSONB`, and a codec turns each one into its dataclass and back through a pydantic `TypeAdapter` (`core/database/json_codec.py` for the shared adapters, `run_codecs.py` and `snapshot_codec.py` beside the repositories that use them), so a repository never hands out a raw dictionary.
- Unique indexes: (`tenant_id`, `idempotency_key`) where the key is set; (`workflow_name`, `schedule_name`, `schedule_fire_at`) where `trigger = 'cron'`. Plain indexes: (`state`, `created_at`), (`workflow_name`, `state`), (`state`, `retry_at`), (`state`, `heartbeat_at`).
- `runs.insert` runs inside a savepoint, so a duplicate raises without ending the caller's transaction.
- `count_holding_node` counts runs in `NODE_SLOT_STATES` whose `segment_nodes` contain the node (`@>`).
- `LockRepository.acquire` sorts the keys and takes `pg_advisory_xact_lock(hashtextextended(key, 0))` for each.
- `list` pages on the run ID, which is a UUIDv7 and so sorts by creation time.
- `migrations/env.py` imports `Base` and `is_ours` from `core.database.base_model` and every module's model files, one line each, so Alembic sees all six tables; `test_the_migration_matches_the_models` fails when one is missing.
- `SqlUnitOfWork` opens one session per use and rolls back unless `commit()` was called; `PostgresUnitOfWork` builds the seven repositories over that session.

- [ ] **Step 3: Verify and commit**

Run: `make format lint check-types test test-integration`. Expected: all pass.

```bash
git add -A && git commit -m "feat(core): add the database layer, the models, the migration and the repositories"
```

---

### Task 9: Transitioner, history, registration and SubmitRun

**Files:**
- Create: `modules/runs/services/{transitioner.py,run_creator.py,submit_run_service.py}`, `modules/runs/dto/{submit_request_dto.py,submit_result_dto.py}`, `modules/runs/protocols/run_created_listener_protocol.py`, `modules/runs/errors/{run_not_found_error.py,idempotency_conflict_error.py}`
- Create: `modules/runs/services/history_listener.py`, `modules/runs/protocols/state_change_listener_protocol.py`
- Create: `modules/workflows/services/register_workflows_service.py`, `modules/workflows/errors/{unknown_workflow_error.py,unknown_version_error.py}`
- Modify: `modules/runs/runs_module.py`, `modules/workflows/workflows_module.py` (one wiring line each)
- Create: `tests/support/workflows/{pools.yaml,linear.yaml,two_pools.yaml,limited.yaml,gated.yaml,flaky.yaml,slow.yaml,fan.yaml,versioned.yaml}`, `tests/support/registration.py`
- Test: `modules/runs/tests/test_{transitioner,submit_run}.py`, `modules/workflows/tests/test_register_workflows.py`

**Interfaces:**
- Consumes: `RUN_MACHINE` (`modules/runs/machines/run_machine.py`), the narrow units of work, `build_snapshot` and `get_builder` (`modules/workflows/services/`), `shape_of` (`modules/graph/services/shape_of.py`, passed in as a callable).
- Produces: protocols `StateChangeListener.on_change(uow: RunsUnitOfWork, change: StateChange) -> None` (`modules/runs/protocols/state_change_listener_protocol.py`) and `RunCreatedListener.on_created(uow: RunsUnitOfWork, run: Run) -> None` (`modules/runs/protocols/run_created_listener_protocol.py`); `HistoryListener` (`modules/runs/services/history_listener.py`).
- Produces: `Transitioner(machine, listeners: Sequence[StateChangeListener], clock)` (`modules/runs/services/transitioner.py`) with `fire(uow: RunsUnitOfWork, run: Run, event: RunEvent, update: RunUpdate | None = None, *, detail: JsonObject | None = None, segment: int | None = None) -> Run | None`. It raises `InvalidTransition` when the machine forbids the event, and returns `None` when the guarded update changed no row.
- Produces: `RegisterWorkflows(uow_factory: WorkflowsUnitOfWorkFactory, pools, defaults, clock, get_builder, shape_of)` (`modules/workflows/services/register_workflows_service.py`) with `execute(files: Sequence[Path]) -> list[WorkflowSnapshot]`.
- Produces: `RunCreator(clock, listeners: Sequence[RunCreatedListener] = (), new_traceparent: Callable[[], str | None] | None = None)` with `create(uow: RunsUnitOfWork, new: NewRun) -> Run`, in `modules/runs/services/run_creator.py`; it is the one place a run row is made, inside the caller's transaction. `SubmitRequest(workflow, version, tenant_id, input, idempotency_key, traceparent)` and `SubmitResult(run, replayed)` in `modules/runs/dto/`; `SubmitRun(uow_factory: RunsUnitOfWorkFactory, creator: RunCreator, admit: Callable[..., object])` with `execute(request: SubmitRequest) -> SubmitResult`, in `modules/runs/services/submit_run_service.py`.
- Produces: `UnknownWorkflow`, `UnknownVersion` (`WorkflowsError`s), `IdempotencyConflict`, `RunNotFound` (`RunsError`s), one file each; fixture helper `register_samples(uow_factory) -> None`.

- [ ] **Step 1: Write the failing tests** (all `integration`)

```python
def test_fire_writes_the_state_the_update_and_one_history_row(uow_factory): ...
def test_fire_raises_for_a_forbidden_event_and_writes_nothing(uow_factory): ...
def test_fire_returns_none_when_another_writer_got_there_first(uow_factory): ...
def test_fire_with_a_stale_segment_changes_nothing(uow_factory): ...
def test_the_history_row_and_the_state_change_commit_together(uow_factory): ...   # roll back: neither is there

def test_register_stores_a_snapshot_and_its_schedules(uow_factory): ...
def test_registering_the_same_content_again_changes_nothing(uow_factory): ...
@pytest.mark.parametrize("change", [settings_changed, graph_edge_added])
def test_a_change_without_a_version_bump_fails(uow_factory, change): ...          # code "changed_without_version_bump"
def test_a_file_with_no_graph_for_its_version_fails(uow_factory): ...             # code "no_graph"
def test_a_new_version_replaces_the_schedules_and_keeps_the_old_snapshot(uow_factory): ...
def test_next_fire_at_survives_when_the_cron_text_is_unchanged(uow_factory, clock): ...

def test_a_created_run_is_announced_to_the_created_listeners(uow_factory): ...
def test_a_run_that_arrives_without_a_traceparent_gets_one_from_the_creator(uow_factory): ...
def test_submit_creates_a_queued_run_and_admits_after_the_commit(uow_factory): ...
def test_submit_pins_the_latest_version_unless_one_is_named(uow_factory): ...
def test_an_unknown_workflow_or_version_is_refused(uow_factory): ...
def test_the_same_key_and_body_return_the_first_run(uow_factory):
    first, second = submit(KEYED), submit(KEYED)
    assert (second.run.id, second.replayed, first.replayed, count_runs()) == (first.run.id, True, False, 1)
def test_the_same_key_with_another_body_conflicts(uow_factory): ...               # IdempotencyConflict
def test_the_same_key_for_another_tenant_is_a_new_run(uow_factory): ...
def test_two_first_submits_with_one_key_create_one_run(uow_factory): ...          # two threads behind a barrier
```

- [ ] **Step 2: Implement**

- `Transitioner.fire`: ask the machine for the target, call `runs.transition(run.id, run.state, target, update, segment)`, and on success build the `StateChange` and call each listener inside the same unit of work. It is the only caller of `runs.transition`.
- `RegisterWorkflows`: for each file, find the builder (`no_graph` if there is none), take its shape, build the snapshot, then compare hashes with the stored one: equal is a no-op, different is `changed_without_version_bump`. After that it rewrites the schedules of each workflow it touched from that workflow's latest version, keeping `next_fire_at` wherever the cron text is unchanged.
- `SubmitRun`: resolve the version; look the key up; insert through `creator.create`; a `DuplicateIdempotencyKey` on insert means a racing submit won, so read that run and compare hashes. The request hash is the SHA-256 of the canonical JSON of the workflow, the version as sent and the input. `admit(workflow_name)` is called after the commit.

- [ ] **Step 3: Verify and commit**

Run: `make format lint check-types test test-integration`. Expected: all pass.

```bash
git add -A && git commit -m "feat(runs): add the transitioner, history, workflow registration and SubmitRun"
```

---

### Task 10: The RabbitMQ broker and the pool router

**Files:**
- Create: `core/broker/{__init__.py,README.md,queue_names.py,rabbit_client.py,rabbit_producer.py,rabbit_consumer.py,run_message_codec.py,declare_topology.py}`
- Create: `core/broker/dto/{run_message_dto.py,delivery_dto.py}`, `core/broker/protocols/{producer_protocol.py,consumer_protocol.py}`, `core/broker/errors/{base_error.py,publish_failed_error.py,broker_unavailable_error.py,malformed_message_error.py}`
- Create: `modules/dispatch/services/pool_router.py`, `modules/dispatch/protocols/router_protocol.py`; modify `conftest.py` (fixture `rabbit_url`: a fresh vhost per test on one `rabbitmq:4.4-management` container), `tests/support/rabbit.py`
- Test: `core/broker/tests/test_{run_message_codec,declare_topology,producer_consumer,rabbit_client}.py`, `modules/dispatch/tests/test_pool_router.py`

**Interfaces:**
- Produces: `RunMessage(run_id: RunId)` and `Delivery(tag: int, message: RunMessage, traceparent: str | None, redelivered: bool)` in `core/broker/dto/`; `encode(message: RunMessage) -> bytes` and `decode(body: bytes) -> RunMessage`, raising `MalformedMessage`, in `core/broker/run_message_codec.py`.
- Produces protocol `Producer` (`core/broker/protocols/producer_protocol.py`): `publish(queue: str, message: RunMessage, traceparent: str | None = None) -> None` (raises `PublishFailed`); `depth(queue: str) -> int`.
- Produces protocol `Consumer` (`core/broker/protocols/consumer_protocol.py`): `receive(timeout_s: float) -> Delivery | None`; `ack(delivery) -> None`; `reject(delivery) -> None` (back onto the queue); `keepalive() -> None`; `close() -> None`.
- Produces: `RabbitClient(url)`, `RabbitProducer(client)`, `RabbitConsumer(client, queue)`, `declare_topology(client, pools: Iterable[str], delivery_limit: int, consumer_timeout_s: float) -> None`, each in its own file in `core/broker/`; `queue_for_pool(pool: str) -> str` and `DEAD_QUEUE = "runs.dead"` in `core/broker/queue_names.py`; `BrokerError(BaseError)` with `PublishFailed`, `BrokerUnavailable`, `MalformedMessage`.
- Produces: protocol `Router.queue_for(pool: str) -> str` (`modules/dispatch/protocols/router_protocol.py`); `PoolRouter` (`modules/dispatch/services/pool_router.py`).

- [ ] **Step 1: Write the failing tests**

```python
def test_encode_decode_round_trip(): assert decode(encode(RunMessage(RUN))) == RunMessage(RUN)
@pytest.mark.parametrize("body", [b"not json", b'{"run_id": 5}', b'{"run_id": "x"}', b"[]", b'{"run_id": "%s", "extra": 1}' % UUID_BYTES])
def test_decode_refuses_anything_else(body):
    with pytest.raises(MalformedMessage): decode(body)
def test_pool_router(): assert PoolRouter().queue_for("2c2m") == "runs.2c2m"

# integration
def test_publish_receive_ack(rabbit): ...                 # run_id and traceparent arrive; depth is 0 after the ack
def test_reject_puts_the_message_back(rabbit): ...        # the next delivery has redelivered=True
def test_a_message_rejected_past_the_limit_is_dead_lettered(rabbit):
    deliveries = reject_until_gone(rabbit.consumer)
    assert 1 <= deliveries <= 6 and rabbit.producer.depth("runs.dead") == 1
def test_a_malformed_body_is_dead_lettered_and_receive_returns_none(rabbit): ...
def test_publish_to_a_queue_that_does_not_exist_fails(rabbit): ...          # PublishFailed
def test_queues_are_quorum_with_the_limit_and_the_consumer_timeout(rabbit): ...   # read back through the management API
def test_declare_topology_twice_is_fine(rabbit): ...
```

- [ ] **Step 2: Implement**

Each pool gets a quorum queue with `x-delivery-limit`, `x-consumer-timeout` (milliseconds) and dead-lettering to `runs.dead` through the default exchange. Messages are persistent and published with confirms and `mandatory=True`. The consumer sets `prefetch_count=1`. `reject` is `basic_reject(requeue=True)`: since RabbitMQ 4.3 a requeue through `basic_nack` no longer counts toward the delivery limit. A body that `decode` refuses is rejected without requeue, which dead-letters it. `keepalive` is `process_data_events(0)`.

- [ ] **Step 3: Verify and commit**

Run: `make format lint check-types test test-integration`. Expected: all pass.

```bash
git add -A && git commit -m "feat(core): add the RabbitMQ broker and the pool router"
```

---

### Task 11: Limit rules, AdmitRuns and DispatchRuns

**Files:**
- Create: `modules/dispatch/dto/limit_demand_dto.py`, `modules/dispatch/protocols/limit_rule_protocol.py`
- Create: `modules/dispatch/services/{workflow_limit.py,workflow_tenant_limit.py,node_limit.py,node_tenant_limit.py,limit_gate.py,admit_runs_service.py,dispatch_runs_service.py}`
- Modify: `modules/dispatch/dispatch_module.py` (the rule lists, the gate and the two operations), `modules/dispatch/README.md`
- Test: `modules/dispatch/tests/test_{limit_rules,admit_runs,dispatch_runs}.py`

**Interfaces:**
- Consumes: `Transitioner` (`modules/runs`), `DispatchUnitOfWorkFactory`, `Producer` (`core/broker`), `Router`, `pool_for_step` (`modules/workflows`).
- Produces: `LimitDemand(key: str, limit: int, workflow_name: str, node: str | None, tenant_id: TenantId | None)` (`dto/limit_demand_dto.py`); protocol `LimitRule.demand(run: Run, snapshot: WorkflowSnapshot) -> LimitDemand | None`; the rules `WorkflowLimit`, `WorkflowTenantLimit`, `NodeLimit`, `NodeTenantLimit`, one file each in `services/`; `ADMIT_RULES` and `DISPATCH_RULES` in `dispatch_module.py`.
- Produces: `LimitGate(rules: Sequence[LimitRule])` with `blocked_by(uow: DispatchUnitOfWork, run: Run, snapshot: WorkflowSnapshot) -> LimitDemand | None` (`None` means the run fits).
- Produces: `AdmitRuns(uow_factory, transitioner, gate, dispatch: Callable[..., object], batch: int = 100)` with `execute(workflow_name: str | None = None) -> int` (`services/admit_runs_service.py`); `DispatchRuns(uow_factory, transitioner, gate, producer, router, clock, batch: int = 100)` with `execute() -> int` (`services/dispatch_runs_service.py`). Both return how many runs moved.

- [ ] **Step 1: Write the failing tests**

```python
def test_workflow_limit():
    assert WorkflowLimit().demand(RUN, SNAP) == LimitDemand("wf:ticket_triage", 20, "ticket_triage", None, None)
    assert WorkflowLimit().demand(RUN, replace(SNAP, concurrency=None)) is None
def test_a_tenant_limit_uses_that_tenants_override():
    assert WorkflowTenantLimit().demand(run_for("7f3c1e0a"), SNAP).limit == 15
    assert WorkflowTenantLimit().demand(run_for("someone"), SNAP).limit == 5
def test_node_limits_apply_only_to_a_segment_that_starts_at_that_node():
    assert NodeLimit().demand(run_at("send"), SNAP) == LimitDemand("node:ticket_triage:send", 4, "ticket_triage", "send", None)
    assert NodeLimit().demand(run_at("draft"), SNAP) is None
    assert NodeTenantLimit().demand(run_at("send", tenant="7f3c1e0a"), SNAP).limit == 3

# integration
def test_admit_fills_the_workflow_limit_oldest_first(platform): ...        # max_runs 2, three queued: the two oldest are ready
def test_admit_sets_the_pool_and_the_entry_nodes(platform): ...
def test_a_tenant_at_its_limit_does_not_hold_back_other_tenants(platform): ...
def test_a_full_workflow_limit_holds_back_everyone_behind(platform): ...
def test_two_admits_at_once_do_not_pass_the_limit(platform): ...           # two threads; in progress never exceeds max_runs
def test_admit_dispatches_after_the_commit(platform): ...
def test_dispatch_publishes_a_ready_run_to_its_pool(platform): ...         # dispatched, dispatched_at set, one message on runs.1c0.5m
def test_dispatch_holds_a_run_back_while_its_node_limit_is_full(platform): ...   # limit 1: B stays ready until A hands off
def test_a_failed_publish_leaves_the_run_dispatched(platform): ...         # the republish job of Task 17 covers it
```

`platform` is a fixture in `conftest.py` that builds the operations against the test database and vhost with the sample workflows registered. It grows as operations are added.

- [ ] **Step 2: Implement**

- Keys: `wf:<name>`, `wf:<name>:tenant:<id>`, `node:<name>:<node>`, `node:<name>:<node>:tenant:<id>`. A node rule applies when the run's `segment_nodes` is exactly one node and that node has a limit.
- `LimitGate.blocked_by` collects the demands, takes their advisory locks through `locks.acquire`, then counts: `count_in_progress` when the demand has no node, `count_holding_node` when it has. It returns the first demand whose count has reached its limit.
- Both operations read candidates a page of `batch` at a time, oldest first, paging on `(created_at, id)`, and give each candidate a transaction of its own (gate, event, commit), so no transaction holds more than one run's advisory locks and a page of runs that cannot move never hides the runs behind it. A `fire` that returns `None` (the run moved since it was read) counts as not moved.
- `AdmitRuns`: a run that fits gets `admit`, with `pool = pool_for_step(snapshot, snapshot.entry_nodes)` and `segment_nodes = snapshot.entry_nodes`. A run blocked by a tenant limit is skipped. A run blocked by a limit with no tenant marks that key full at that value, and the runs behind it whose demand on the same key is no higher are skipped without a transaction; a run pinned to a version with a higher limit is still checked. After every workflow, call `dispatch()`.
- `DispatchRuns`: skip the ready runs a node limit blocks, fire `dispatch` on the rest, and right after each commit publish the run to `router.queue_for(run.pool)` with its `traceparent`. A `PublishFailed` is logged and the loop goes on.

- [ ] **Step 3: Verify and commit**

Run: `make format lint check-types test test-integration`. Expected: all pass.

```bash
git add -A && git commit -m "feat(dispatch): add the four limit rules, AdmitRuns and DispatchRuns"
```

---

### Task 12: Node helpers, the checkpointer and the local runner

**Files:**
- Create: `modules/graph/graph_module.py`, `modules/graph/dto/{segment_binding_dto.py,approval_decision_dto.py,local_result_dto.py}`, `modules/graph/protocols/progress_sink_protocol.py`, `modules/graph/errors/{__init__.py,base_error.py,not_in_segment_error.py}`
- Create: `modules/graph/services/{segment_bound.py,run_context.py,request_approval.py,report_progress.py,checkpointer.py,local_runner.py}`
- Test: `modules/graph/tests/test_{context,approval,progress,checkpointer,local_runner}.py`

**Interfaces:**
- Produces: protocol `ProgressSink.record(progress: Progress) -> None`; `SegmentBinding(run_id, tenant_id, workflow, node_attempts: Mapping[str, int], faults: frozenset[str], progress: ProgressSink, clock: Clock, exit: Callable[[int], NoReturn])` (`dto/segment_binding_dto.py`); `segment_bound(binding: SegmentBinding) -> AbstractContextManager[None]` (`services/segment_bound.py`); `NotInSegment(GraphError)`; `FAULT_EXIT_CODE = 70`, a fixed fact kept beside `fault_point`.
- Produces in `services/run_context.py`: `run_context() -> RunContext`, where `RunContext(run_id, tenant_id, workflow, node, attempt, logger)` has the property `idempotency_key: str` and the method `fault_point(name: str) -> None`.
- Produces: `ApprovalDecision` (`dto/approval_decision_dto.py`, a `TypedDict`: `decision: Literal["approve"]`, `decided_by: str`, `comment: str | None`); `request_approval(payload: JsonObject) -> ApprovalDecision`; `report_progress(done: int, total: int, note: str | None = None) -> None`, each in its own file.
- Produces: `open_checkpointer(psycopg_url: str) -> AbstractContextManager[PostgresSaver]` and `setup_checkpoint_tables(psycopg_url: str) -> None` (`services/checkpointer.py`).
- Produces: `LocalResult(state: Literal["succeeded", "rejected", "awaiting_approval"], values: JsonObject)` (`dto/local_result_dto.py`); `run_locally(build: Callable[[], object], graph_input: JsonObject, decision: Literal["approve", "reject"] | None) -> LocalResult` (`services/local_runner.py`).
- `modules/graph/__init__.py` re-exports only the LangGraph-free names (the DTOs, the protocol, the errors); a manager imports the helpers by file path (`from modules.graph.services.request_approval import request_approval`).

- [ ] **Step 1: Write the failing tests**

```python
def test_run_context_names_the_node_and_counts_the_attempt():
    with segment_bound(binding(node_attempts={"send": 1})):
        ctx = run_one_node("send", lambda: run_context())            # a one-node graph on an in-memory saver
    assert (ctx.node, ctx.attempt, ctx.idempotency_key) == ("send", 2, f"{RUN}:send")
def test_run_context_inside_a_task_names_the_node_too(): ...
def test_the_helpers_outside_a_segment_raise():
    for call in (run_context, lambda: report_progress(1, 2), lambda: request_approval({})):
        with pytest.raises(NotInSegment): call()
def test_a_fault_point_exits_only_for_the_fault_that_is_listed():
    exits: list[int] = []
    with segment_bound(binding(workflow="wf", faults=frozenset({"wf.send:after_send@1"}), exit=exits.append)):
        run_one_node("send", lambda: (run_context().fault_point("other"), run_context().fault_point("after_send")))
    assert exits == [70]
def test_a_fault_listed_for_another_attempt_does_nothing(): ...
def test_report_progress_reaches_the_sink(): ...                     # Progress("transcode", 3, 10, None, at=now)
@pytest.mark.parametrize(("done", "total"), [(-1, 3), (4, 3), (0, 0)])
def test_report_progress_refuses_numbers_that_make_no_sense(done, total): ...
def test_request_approval_pauses_and_returns_the_decision(): ...
def test_request_approval_refuses_a_payload_that_is_not_a_json_object(): ...
def test_local_runner_finishes_a_graph_with_no_gate(): ...
def test_local_runner_stops_at_a_gate_and_resumes_only_on_approve():
    assert run_locally(gated, INPUT, None).state == "awaiting_approval"
    assert run_locally(gated, INPUT, "reject").state == "rejected"
    assert run_locally(gated, INPUT, "approve").state == "succeeded"
def test_checkpoint_tables_can_be_set_up_twice(postgres_url): ...    # integration
```

- [ ] **Step 2: Implement**

- The binding is one module-level value, set for the life of a segment. A child process runs exactly one segment, so that is enough, and it is readable from every thread LangGraph uses.
- The node name comes from LangGraph: `get_config()["configurable"]["checkpoint_ns"].split("|")[0].split(":")[0]`. Task 1 pins that this is the node's name both in a node body and inside a task it calls.
- `attempt` is `node_attempts.get(node, 0) + 1`. `idempotency_key` is `f"{run_id}:{node}"`. `fault_point(name)` logs and calls `exit(FAULT_EXIT_CODE)` when `f"{workflow}.{node}:{name}@{attempt}"` is in `faults`.
- `request_approval` checks that the payload is a JSON object, calls `interrupt(payload)`, and parses what comes back into `ApprovalDecision`. A reject never comes back: the platform ends the run instead (§6, point 5).
- `run_locally` uses LangGraph's in-memory saver and a binding with an in-memory sink and no faults. On a pause it returns `awaiting_approval` with the payload when there is no decision, `rejected` without resuming on `reject`, and on `approve` resumes with `{"decision": "approve", "decided_by": "local", "comment": None}`.

- [ ] **Step 3: Verify and commit**

Run: `make format lint check-types test test-integration`. Expected: all pass.

```bash
git add -A && git commit -m "feat(graph): add request_approval, report_progress, run_context and the local runner"
```

---

### Task 13: The segment runner

**Files:**
- Create: `modules/workers/{__init__.py,workers_module.py,README.md}`, `modules/workers/dto/{stops_dto.py,segment_input_dto.py}`, `modules/workers/errors/{__init__.py,base_error.py,paused_without_decision_error.py,malformed_report_error.py}`
- Create: `modules/workers/services/{plan_stops.py,decide_input.py,segment_report_file.py,segment_runner.py,parent_watch.py}`
- Create: `apps/segment/{__init__.py,main.py}`
- Test: `modules/workers/tests/test_{plan_stops,decide_input,segment_report_file,segment_runner}.py`, `apps/segment/tests/test_segment_main.py`

**Interfaces:**
- Consumes: `get_builder`, `discover_workflows` (`modules/workflows`), `open_checkpointer`, `segment_bound` (`modules/graph`), `ErrorClassifier` (`modules/retry`), `RunsUnitOfWorkFactory` (`modules/runs`), the sample workflows.
- Produces: `Stops(before: tuple[str, ...], after: tuple[str, ...])`; `plan_stops(snapshot: WorkflowSnapshot, pool: str, segment_nodes: Sequence[str]) -> Stops`.
- Produces: `SegmentInput(kind: Literal["fresh", "resume", "continue"], value: JsonObject | None)`; `decide_input(has_checkpoint: bool, paused: bool, resume: JsonObject | None, run_input: JsonObject) -> SegmentInput`, raising `PausedWithoutDecision`.
- Produces in `services/segment_report_file.py`: `write_report(path: Path, report: SegmentReport) -> None`; `read_report(path: Path) -> SegmentReport | None` (`None` when there is no file), raising `MalformedReport`.
- Produces: `SegmentRunner(uow_factory, saver, classifier, clock, faults: frozenset[str], exit: Callable[[int], NoReturn])` (`services/segment_runner.py`) with `run(run_id: RunId, segment: int, pool: str) -> SegmentReport | None` (`None` when it finds it no longer owns the run).
- Produces: `main(argv: Sequence[str] | None = None) -> int` in `apps/segment/main.py`, run as `python -m apps.segment.main --run-id … --segment … --pool … --report-file …`; `watch_parent(exit: Callable[[int], NoReturn], interval_s: float = 1.0) -> None` and `ORPHAN_EXIT_CODE = 71` in `services/parent_watch.py`.

- [ ] **Step 1: Write the failing tests**

```python
def test_plan_stops():
    # a and d on 1c0.5m, heavy on 2c2m, slot on 1c0.5m with a limit
    assert plan_stops(SNAP, "1c0.5m", ["a"]) == Stops(before=("heavy", "slot"), after=("slot",))
    assert plan_stops(SNAP, "1c0.5m", ["slot"]) == Stops(before=("heavy",), after=("slot",))
    assert plan_stops(SNAP, "2c2m", ["heavy"]) == Stops(before=("a", "d", "slot"), after=("slot",))

def test_decide_input():
    assert decide_input(False, False, None, INPUT) == SegmentInput("fresh", INPUT)
    assert decide_input(True, True, DECISION, INPUT) == SegmentInput("resume", DECISION)
    assert decide_input(True, False, DECISION, INPUT) == SegmentInput("continue", None)   # an old decision is ignored
    with pytest.raises(PausedWithoutDecision): decide_input(True, True, None, INPUT)

def test_a_report_round_trips_and_a_missing_file_reads_as_none(tmp_path): ...
def test_a_report_that_does_not_parse_is_refused(tmp_path): ...

# integration: the sample workflows, a real Postgres, the run already claimed for segment 1
def test_runs_to_the_end(runner):
    assert runner.run(RUN, 1, "1c0.5m") == Finished({"ran": ["a", "b", "c"]})
    assert [(s.node, s.outcome, s.attempt) for s in steps(RUN)] == [("a", "succeeded", 1), ("b", "succeeded", 1), ("c", "succeeded", 1)]
    assert run(RUN).current_nodes == ()
def test_stops_before_a_node_of_another_pool_and_the_other_pool_carries_on(runner): ...   # Stopped(("heavy",)), then Stopped(("publish",))
def test_a_limited_node_runs_as_a_segment_of_its_own(runner): ...                         # Stopped(("slot",)), then Stopped(("c",))
def test_a_pause_reports_its_payload_and_a_resume_passes_the_decision(runner): ...
def test_a_failing_node_is_reported_with_its_classified_error(runner): ...                # NodeFailed("shaky", error.type == "RuntimeError")
def test_the_next_segment_resumes_at_the_failed_node(runner): ...                         # a is not run again
def test_a_missing_version_is_a_retryable_error(runner): ...                              # "workflow_version_not_available"
def test_two_pauses_in_one_step_fail_permanently(runner): ...                             # "multiple_approvals"
def test_a_result_that_is_not_json_fails_permanently(runner): ...                         # "result_not_json"
def test_a_node_that_succeeds_clears_its_attempt_count(runner): ...
def test_a_child_that_lost_the_run_stops_and_writes_nothing_more(runner):
    take_over(RUN)                                    # another worker claimed segment 2
    assert runner.run(RUN, 1, "1c0.5m") is None and steps(RUN) == []
def test_main_writes_the_report_file(tmp_path): ...                     # the subprocess exits 0 and the file reads back as Finished
def test_a_fault_point_ends_the_child_with_no_report(tmp_path): ...     # exit code 70, no file
def test_the_child_exits_when_its_parent_dies(tmp_path): ...            # gone within 3 s of the wrapper process exiting
```

- [ ] **Step 2: Implement `SegmentRunner.run`**

1. Load the run and its snapshot. If the run is not `running` in this segment, return `None`.
2. `get_builder(name, version)`. A missing one is `NodeFailed(None, …)` with the retryable error `workflow_version_not_available`.
3. Compile with the saver. The thread ID is the run ID.
4. `decide_input` from: whether `saver.get_tuple(config)` exists, whether the state has a pending interrupt, `run.resume` and `run.input`. `resume` becomes `Command(resume=value)`; `continue` becomes `None`.
5. `plan_stops`: `before` is every node whose pool is not this one or that has a limit, minus the nodes the segment starts at; `after` is every node with a limit. Both sorted.
6. With the segment bound, stream with `stream_mode="tasks"`, the stops and `durability="sync"`. Events for names that are not graph nodes (tasks inside a node) are ignored. A start adds the node to the running set and writes `current_nodes`, `step_started_at` and an empty `progress` through `runs.update_owned`. A finish without an error removes it, appends a `run_steps` row (`paused` when the event carries interrupts, else `succeeded`) and clears that node in `node_attempts`. When `update_owned` returns `False` the child no longer owns the run: stop the stream and return `None`.
7. An exception from the stream is classified. The failed node is the one node still in the running set, or `None` when there are several.
8. When the stream ends, read the state. More than one pending interrupt is the permanent error `multiple_approvals`. One is `Paused(node, payload)`. A non-empty `next` is `Stopped(next)`. Otherwise `Finished(values)`, with the values turned into JSON by pydantic's `to_jsonable_python`; a value that cannot be turned is the permanent error `result_not_json`.

`main` in `apps/segment/main.py` wires the real pieces, calls `discover_workflows(settings.managers_package)`, starts `watch_parent`, runs the segment, and writes the report unless `run` returned `None`. It binds `run_id`, `tenant_id` and `workflow` to the log context once, and the runner binds `node` and `attempt` at each start event, so every line a node logs carries them (§16). `write_report` writes a temporary file and renames it, so the parent never reads half a report. `watch_parent` is a daemon thread that calls `exit(ORPHAN_EXIT_CODE)` once `os.getppid()` changes.

- [ ] **Step 3: Verify and commit**

Run: `make format lint check-types test test-integration`. Expected: all pass.

```bash
git add -A && git commit -m "feat(workers): run one segment of a graph in a child process"
```

---

### Task 14: ClaimRun, HeartbeatRun and CompleteSegment

**Files:**
- Create: `modules/runs/services/{claim_run_service.py,heartbeat_run_service.py,event_for.py,complete_segment_service.py}`, `modules/runs/dto/heartbeat_dto.py`
- Modify: `modules/runs/runs_module.py`
- Test: `modules/runs/tests/test_{claim_run,heartbeat_run,event_for,complete_segment}.py`

**Interfaces:**
- Consumes: `Transitioner`, `RetryPolicy` (`modules/retry`), `pool_for_step` (`modules/workflows`), the `SegmentOutcome` types (`modules/runs/dto/`).
- Produces: `ClaimRun(uow_factory, transitioner, clock)` with `execute(run_id: RunId, worker_id: str, pool: str) -> Run | None`.
- Produces: `Heartbeat(status: Literal["owned", "cancelling", "lost"], step_started_at: datetime | None, node_timeout_s: float | None)` (`dto/heartbeat_dto.py`); `HeartbeatRun(uow_factory, clock)` with `execute(run_id: RunId, segment: int) -> Heartbeat`.
- Produces: `event_for(state: RunState, outcome: SegmentOutcome, will_retry: bool) -> RunEvent` (`services/event_for.py`).
- Produces: `CompleteSegment(uow_factory, transitioner, retry_policy, clock, result_max_bytes: int, dispatch: Callable[..., object], admit: Callable[..., object])` with `execute(run_id: RunId, segment: int, outcome: SegmentOutcome) -> Run | None` (`None` when the segment is stale).

- [ ] **Step 1: Write the failing tests**

```python
@pytest.mark.parametrize(("state", "outcome", "will_retry", "event"), [
    (R, Finished({}), False, E.SUCCEED), (R, Paused("gate", {}), False, E.PAUSE_FOR_APPROVAL),
    (R, Stopped(("b",)), False, E.HAND_OFF), (R, NodeFailed("b", ERR), True, E.SCHEDULE_RETRY),
    (R, NodeFailed("b", ERR), False, E.FAIL), (R, Released(), False, E.RELEASE),
    (C, Cancelled(), False, E.CONFIRM_CANCEL), (C, Finished({}), False, E.CONFIRM_CANCEL),
    (C, NodeFailed("b", ERR), True, E.CONFIRM_CANCEL), (C, Released(), False, E.CONFIRM_CANCEL),
])
def test_event_for(state, outcome, will_retry, event): assert event_for(state, outcome, will_retry) is event

# integration
def test_claim_takes_a_dispatched_run(platform): ...          # running, segment 1, worker_id, heartbeat_at and started_at set
def test_a_second_claim_keeps_the_first_started_at(platform): ...
def test_a_run_that_is_not_dispatched_cannot_be_claimed(platform): ...
def test_a_late_message_on_another_pools_queue_cannot_claim(platform):     # review focus 1
    run = dispatched(platform, pool="2c2m")
    assert platform.claim.execute(run.id, "w1", "1c0.5m") is None and state(run) is D
def test_of_two_claims_one_wins(platform): ...

def test_heartbeat_returns_the_step_start_and_the_shortest_timeout(platform): ...
def test_heartbeat_says_cancelling_after_a_cancel(platform): ...
def test_heartbeat_says_lost_after_a_takeover(platform): ...

def test_finished_stores_the_result(platform): ...
def test_a_result_over_256_kb_fails_the_run(platform): ...                 # error.type == "result_too_large"; review focus 4
def test_paused_stores_the_request_and_clears_an_older_decision(platform): ...
def test_hand_off_sets_the_pool_and_the_next_nodes_and_dispatches(platform): ...
@pytest.mark.parametrize(("nodes", "code"), [(("x", "y"), "step_spans_pools"), (("a", "slot"), "limited_node_not_alone")])
def test_a_step_that_breaks_the_rule_fails_the_run(platform, nodes, code): ...
def test_a_retryable_failure_waits_and_counts_the_attempt(platform, clock):
    run = complete(NodeFailed("shaky", RETRYABLE))
    assert (run.state, run.node_attempts, run.retry_at) == (RW, {"shaky": 1}, clock.now() + timedelta(seconds=1))
    assert [(s.node, s.outcome, s.attempt) for s in steps(run)] == [("shaky", "failed", 1)]
def test_the_last_attempt_fails_the_run(platform): ...
def test_a_permanent_failure_fails_at_once(platform): ...
def test_a_failure_with_no_node_is_charged_to_the_nodes_that_were_running(platform): ...
def test_a_failure_before_any_node_is_charged_to_the_segments_first_nodes(platform): ...
def test_leaving_running_clears_the_current_nodes_and_progress(platform): ...
def test_a_stale_segment_changes_nothing(platform):                        # review focus 5
    assert platform.complete.execute(run.id, run.segment - 1, Finished({})) is None and state(run) is R
def test_finishing_while_cancelling_ends_cancelled_with_no_result(platform):   # review focus 3
    run = complete(Finished({"x": 1}), state=C)
    assert (run.state, run.result) == (CD, None) and events(run)[-1] == "confirm_cancel"
def test_a_run_that_leaves_in_progress_lets_the_next_queued_run_in(platform): ...
```

- [ ] **Step 2: Implement**

- `ClaimRun`: read the run for update. If it is not `dispatched`, or its `pool` is not the caller's, return `None`. Otherwise fire `claim` with `segment + 1`, the worker ID, `heartbeat_at`, and `started_at` when it is still empty. The event's detail carries the worker ID and `queue_wait_s`, the time since `dispatched_at`.
- `HeartbeatRun`: `update_owned(run_id, segment, {heartbeat_at})`. On success the status is `owned`, with the run's `step_started_at` and the smallest `timeout_s` among its `current_nodes`. Otherwise re-read: `cancelling` in the same segment is `cancelling`, anything else is `lost`.
- `CompleteSegment`: read the run for update; a different segment, or a state other than `running` and `cancelling`, returns `None`. Then:
  - `Finished`: a result larger than `result_max_bytes` as JSON is handled as a permanent `NodeFailed` with `result_too_large`; otherwise `succeed`.
  - `Paused`: `pause_for_approval` with the request, and `resume` cleared.
  - `Stopped`: `hand_off` with `pool_for_step(snapshot, next_nodes)`; a `StepRuleViolation` fails the run with that code.
  - `NodeFailed`: the nodes charged are the outcome's node if it names one, else `run.current_nodes`, else `run.segment_nodes`. `attempt = 1 + max(node_attempts.get(n, 0) for n in charged)`, and the retry settings are the first charged node's. The policy decides between `schedule_retry` and `fail`. One `failed` row goes into `run_steps` per charged node.
  - In `cancelling`, every outcome is `confirm_cancel` and nothing else is stored.
  - Every event out of `running` clears `current_nodes`, `step_started_at` and `progress`.
  - After the commit: `dispatch()`, and `admit(workflow_name)` when the new state is not in `IN_PROGRESS_STATES`.

- [ ] **Step 3: Verify and commit**

Run: `make format lint check-types test test-integration`. Expected: all pass.

```bash
git add -A && git commit -m "feat(runs): add ClaimRun, HeartbeatRun and CompleteSegment"
```

---

### Task 15: The worker

**Files:**
- Create: `modules/workers/enums/{supervision_state.py,supervision_event.py,stop_reason.py}`, `modules/workers/machines/supervision_machine.py`, `modules/workers/dto/{child_exit_dto.py,worker_timings_dto.py}`
- Create: `modules/workers/services/{decide_outcome.py,subprocess_launcher.py,read_oom_kills.py,run_worker.py}`, `modules/workers/protocols/{child_launcher_protocol.py,child_process_protocol.py}`
- Create: `core/process/{__init__.py,shutdown_flag.py,sigterm_handler.py,health_file.py,README.md}`
- Create: `apps/platform.py`, `apps/worker/{__init__.py,main.py}`, `apps/health/{__init__.py,main.py}`; modify `scripts/state_docs.py`, `docs/state-machines.md`
- Test: `modules/workers/tests/test_{supervision,child,run_worker,worker_integration}.py`, `core/process/tests/test_health_file.py`, `apps/health/tests/test_health_main.py`, `apps/tests/test_platform.py`

**Interfaces:**
- Consumes: `Consumer` (`core/broker`), `ClaimRun`, `HeartbeatRun`, `CompleteSegment` (`modules/runs`), `read_report`.
- Produces: `SupervisionState` (`starting`, `running`, `stopping`, `done`), `SupervisionEvent` (`child_started`, `child_exited`, `stop`, `child_stopped`), `StopReason` (`timeout`, `cancel`, `lost`, `shutdown`), each in `modules/workers/enums/`; `SUPERVISION_MACHINE` (`machines/supervision_machine.py`); `ChildExit(returncode: int, oom_killed: bool)`; `decide_outcome(reason: StopReason | None, report: SegmentReport | None, exit: ChildExit) -> SegmentOutcome | None`.
- Produces: protocols `ChildLauncher.start(run_id: RunId, segment: int, pool: str, report_file: Path, traceparent: str | None) -> ChildProcess` and `ChildProcess` with `poll() -> int | None`, `terminate() -> None`, `kill() -> None`; `SubprocessLauncher`; `read_oom_kills(path: Path) -> int`.
- Produces in `core/process/`: `ShutdownFlag` with `set()` and `is_set()`; `install_sigterm_handler(flag: ShutdownFlag) -> None`; `HealthFile(path: Path)` with `touch()`. `python -m apps.health.main --file … --max-age-s …` checks it.
- Produces: `WorkerTimings(heartbeat_interval_s, heartbeat_timeout_s, cancel_grace_s, poll_interval_s=1.0)`; `RunWorker(consumer, claim, heartbeat, complete, launcher, clock, sleep, timings, worker_id, pool, shutdown, oom_kills: Callable[[], int], health: HealthFile | None)` with `run_forever() -> None` and `handle(delivery: Delivery) -> None` (`services/run_worker.py`).
- Produces: `apps.platform.build_platform(settings: Settings) -> Platform`, where `Platform` is a frozen dataclass holding the engine, the unit-of-work factory, the producer, the transitioner and the operations as `submit`, `admit`, `dispatch`, `claim`, `heartbeat` and `complete`. It calls each `<module>_module.py` in the module order. Tasks 16 and 17 add `decide`, `cancel`, `replay`, `fire_schedules`, `retry_due`, `reap` and `republish`. From this task on the `platform` fixture calls `build_platform` with test settings, so tests and processes are wired by the same code. `python -m apps.worker.main` runs a worker for `settings.pool`.

- [ ] **Step 1: Write the failing tests**

```python
REPORT = Finished({"ok": True})
CLEAN, KILLED, OOM = ChildExit(0, False), ChildExit(-9, False), ChildExit(-9, True)

@pytest.mark.parametrize(("reason", "report", "exit", "outcome"), [
    (None, REPORT, CLEAN, REPORT),
    (None, Paused("gate", {}), CLEAN, Paused("gate", {})),
    (None, Stopped(("b",)), CLEAN, Stopped(("b",))),
    (None, NodeFailed("b", ERR), CLEAN, NodeFailed("b", ERR)),
    (None, None, ChildExit(1, False), NodeFailed(None, error("no_result", permanent=False))),
    (None, None, OOM, NodeFailed(None, error("out_of_memory", permanent=True))),
    (None, None, KILLED, NodeFailed(None, error("killed", permanent=False))),
    (StopReason.TIMEOUT, None, KILLED, NodeFailed(None, error("timeout", permanent=False))),
    (StopReason.CANCEL, REPORT, CLEAN, Cancelled()),
    (StopReason.LOST, REPORT, CLEAN, None),
    (StopReason.SHUTDOWN, None, KILLED, Released()),
])
def test_decide_outcome(reason, report, exit, outcome): assert decide_outcome(reason, report, exit) == outcome

def test_supervision_machine(): ...                    # the four transitions and nothing else
def test_read_oom_kills(tmp_path): ...                 # "oom_kill 3" reads 3; a missing file reads 0

# the loop, with a fake child, a fake consumer and recording stand-ins for the three operations
def test_a_stale_message_is_acked_and_no_child_starts(worker): ...
def test_a_normal_segment_is_recorded_and_then_acked(worker):
    worker.handle(DELIVERY)
    assert worker.calls == ["claim", "start", "complete:Finished", "ack"]
def test_it_heartbeats_every_interval_and_keeps_the_connection_alive_every_second(worker): ...
def test_a_cancel_stops_the_child_with_term_then_kill_after_the_grace(worker): ...     # then complete:Cancelled
def test_a_lost_run_stops_the_child_and_records_nothing(worker): ...
def test_heartbeats_failing_for_the_whole_timeout_count_as_lost(worker): ...
def test_a_node_past_its_timeout_stops_the_child(worker): ...                          # complete:NodeFailed timeout
def test_sigterm_stops_the_child_and_releases_the_run(worker): ...
def test_a_child_with_no_report_is_recorded_as_no_result(worker): ...                  # review focus 4
def test_an_error_before_the_outcome_is_recorded_rejects_the_message(worker): ...      # the child is killed, the loop goes on
def test_health_file_fresh_stale_and_missing(tmp_path): ...                            # exit codes 0, 1, 1
def test_the_worker_parent_never_imports_workflow_code(): ...                          # a subprocess imports the module; no `managers` in sys.modules

# integration
def test_two_workers_carry_a_run_across_two_pools(platform):
    run = submit(platform, "two_pools")
    with workers(platform, "1c0.5m", "2c2m"):
        wait_for(run, S)
    assert events(run) == ["admit", "dispatch", "claim", "hand_off", "dispatch", "claim", "hand_off", "dispatch", "claim", "succeed"]
def test_killing_a_child_leaves_no_process_of_its_group_behind(tmp_path): ...
```

- [ ] **Step 2: Implement**

- The supervision machine: `child_started` leads from `starting` to `running`, `child_exited` from `running` to `done`, `stop` from `running` to `stopping`, `child_stopped` from `stopping` to `done`. The worker holds the state and the stop reason and fires these events; it never branches on flags.
- `decide_outcome`, in this order: a stop reason wins (`cancel` is `Cancelled()`, `shutdown` is `Released()`, `lost` is `None`, `timeout` is a retryable `timeout`); then a report is returned as it is; then `oom_killed` is a permanent `out_of_memory`; then a negative return code is a retryable `killed`; otherwise a retryable `no_result`.
- `RunWorker.handle`:
  1. `claim.execute(run_id, worker_id, pool)`. `None`: ack and return. Otherwise bind `run_id`, `tenant_id`, `workflow` and `segment` to the log context for the rest of the message.
  2. Start the child with a report file in a fresh temporary directory. `SubprocessLauncher` uses `start_new_session=True`, so the child leads its own process group.
  3. Every `poll_interval_s`: `consumer.keepalive()`, touch the health file, and check `child.poll()`. Every `heartbeat_interval_s`: heartbeat. `cancelling` stops the child for `cancel`, `lost` for `lost`, and a heartbeat that has been raising for `heartbeat_timeout_s` also counts as `lost`. A node whose `step_started_at + node_timeout_s` has passed stops the child for `timeout`. A set shutdown flag stops it for `shutdown`.
  4. Stopping is `terminate()`, a wait of up to `cancel_grace_s`, then `kill()`.
  5. `decide_outcome(reason, read_report(file), ChildExit(returncode, oom_kills() > before))`, and `complete.execute(run.id, run.segment, outcome)` unless the outcome is `None`.
  6. Ack. An exception before the outcome is recorded kills the child, is logged, and rejects the message.
- `run_forever` receives with a one-second timeout until the shutdown flag is set, then closes the consumer.
- `read_oom_kills` reads the `oom_kill` line of the cgroup's `memory.events`; a machine with no such file has no kills to report.
- `docs/state-machines.md` gains the supervision machine and its outcome table.

- [ ] **Step 3: Verify and commit**

Run: `make state-docs && make format lint check-types test test-integration`. Expected: all pass.

```bash
git add -A && git commit -m "feat(workers): add the worker loop and its supervision machine"
```

---

### Task 16: DecideApproval, CancelRun and ReplayRun

**Files:**
- Create: `modules/runs/services/{decide_approval_service.py,cancel_run_service.py,replay_run_service.py}`
- Modify: `modules/runs/runs_module.py`, `apps/platform.py`, the `platform` fixture
- Test: `modules/runs/tests/test_{decide_approval,cancel_run,replay_run}.py`

**Interfaces:**
- Produces: `DecideApproval(uow_factory, transitioner, clock, dispatch: Callable[..., object])` with `execute(run_id: RunId, decision: Literal["approve", "reject"], decided_by: str, comment: str | None) -> Run`.
- Produces: `CancelRun(uow_factory, transitioner, clock, admit: Callable[..., object])` with `execute(run_id: RunId) -> Run`.
- Produces: `ReplayRun(uow_factory, transitioner, dispatch: Callable[..., object])` with `execute(run_id: RunId) -> Run`.
- All three are in `modules/runs/services/` and raise `RunNotFound` for an unknown run and `InvalidTransition` when the run's state does not allow the action.

- [ ] **Step 1: Write the failing tests** (all `integration`)

```python
def test_approve_stores_the_decision_writes_the_record_and_dispatches(platform):
    run = platform.decide.execute(PAUSED.id, "approve", "ana", "looks right")
    assert (run.state, run.approval_request) == (RD, None)
    assert run.resume == {"decision": "approve", "decided_by": "ana", "comment": "looks right"}
    assert [(a.node, a.decision, a.decided_by) for a in approvals(run)] == [("gate", "approve", "ana")]
    assert state(run) is D                                    # dispatched after the commit
def test_reject_ends_the_run_and_nothing_is_dispatched(platform): ...       # rejected, finished_at set, record written
def test_a_second_decision_is_refused(platform):
    with pytest.raises(InvalidTransition) as err: platform.decide.execute(DECIDED.id, "reject", "bo", None)
    assert err.value.permitted == frozenset()
def test_an_approve_and_a_reject_together_record_exactly_one(platform):     # review focus 2: two threads behind a barrier
    results = race(lambda: decide("approve"), lambda: decide("reject"))
    assert sorted(type(r).__name__ for r in results) == ["InvalidTransition", "Run"] and len(approvals(PAUSED)) == 1
def test_a_decision_on_a_run_that_is_not_waiting_is_refused(platform): ...

def test_cancel_of_a_running_run_asks_the_worker_to_stop(platform): ...     # cancelling
@pytest.mark.parametrize("state", [Q, RD, D, RW, AA])
def test_cancel_of_a_run_that_is_not_running_ends_it_at_once(platform, state): ...   # cancelled, finished_at set
@pytest.mark.parametrize("state", [S, F, RJ, CD, C])
def test_cancel_is_refused_once_finished_or_already_cancelling(platform, state): ...
def test_a_cancel_frees_a_slot_for_the_next_queued_run(platform): ...

def test_replay_makes_a_failed_run_ready_again_and_dispatches(platform):
    run = platform.replay.execute(FAILED.id)
    assert (run.error, run.finished_at, run.node_attempts, run.pool) == (None, None, {}, FAILED.pool)
@pytest.mark.parametrize("state", [Q, R, S, RJ, CD])
def test_replay_is_refused_unless_the_run_failed(platform, state): ...
```

- [ ] **Step 2: Implement**

Each operation reads the run for update, so two callers go one after the other and the second meets the new state. `DecideApproval` fires `approve` (storing the decision as `resume`) or `reject`, and appends an `ApprovalRecord` built from the run's `approval_request`. `CancelRun` fires `request_cancel` on a `running` run and `cancel` on any other, then calls `admit`. `ReplayRun` fires `replay`, which clears `error`, `finished_at` and `node_attempts`, then calls `dispatch`. None of them resumes a graph itself: that is the next segment's job.

- [ ] **Step 3: Verify and commit**

Run: `make format lint check-types test test-integration`. Expected: all pass.

```bash
git add -A && git commit -m "feat(runs): add DecideApproval, CancelRun and ReplayRun"
```

---

### Task 17: The scheduler

**Files:**
- Create: `modules/schedules/{__init__.py,schedules_module.py,README.md}`, `modules/schedules/services/{fire_schedules_service.py,cron_job.py,scheduler_loop.py}`, `modules/schedules/protocols/{job_protocol.py,schedules_unit_of_work_protocol.py}`, `modules/schedules/errors/base_error.py`
- Create: `modules/runs/services/{retry_due_runs_service.py,due_retries_job.py}`, `modules/workers/services/{reap_dead_workers_service.py,dead_worker_job.py}`, `modules/dispatch/services/{republish_dispatched_service.py,republish_job.py,backup_admit_dispatch_job.py}`
- Create: `apps/scheduler/{__init__.py,main.py}`
- Modify: the `<module>_module.py` files above, `apps/platform.py`, the `platform` fixture
- Test: `modules/schedules/tests/test_{fire_schedules,scheduler_loop,cron_job}.py`, `modules/runs/tests/test_{retry_due_runs,due_retries_job}.py`, `modules/workers/tests/test_{reap_dead_workers,dead_worker_job}.py`, `modules/dispatch/tests/test_{republish_dispatched,republish_job,backup_admit_dispatch_job}.py`, `apps/scheduler/tests/test_scheduler_main.py`

**Interfaces:**
- Produces: `SchedulesUnitOfWork(RunsUnitOfWork)` adding `schedules`, and its factory type; `FireSchedules` hands it to `RunCreator.create`, which takes a `RunsUnitOfWork`.
- Produces: `FireSchedules(uow_factory, creator: RunCreator, clock, admit: Callable[..., object])` (`modules/schedules`); `RetryDueRuns(uow_factory, transitioner, clock, dispatch: Callable[..., object])` (`modules/runs`); `ReapDeadWorkers(uow_factory, clock, heartbeat_timeout_s: float, complete: CompleteSegment)` (`modules/workers`); `RepublishDispatched(uow_factory, clock, producer, router, pools: Sequence[str], republish_after_s: float)` (`modules/dispatch`). Each has `execute() -> int`, the number of runs it touched, and sits in `services/<name>_service.py`.
- Produces: protocol `Job` with `name: str`, `interval_s: float` and `run() -> None` (`modules/schedules/protocols/job_protocol.py`); the jobs, each beside the operation it calls and matching `Job` structurally: `BackupAdmitDispatchJob` (1 s) and `RepublishJob` (15 s) in `modules/dispatch`, `DueRetriesJob` (1 s) in `modules/runs`, `DeadWorkerJob` (5 s) in `modules/workers`, `CronJob` (5 s) in `modules/schedules`.
- Produces: `SchedulerLoop(jobs: Sequence[Job], clock, sleep, shutdown: ShutdownFlag, health: HealthFile | None, tick_s: float = 0.2)` with `tick() -> None` and `run_forever() -> None` (`modules/schedules/services/scheduler_loop.py`); `python -m apps.scheduler.main`.

- [ ] **Step 1: Write the failing tests**

```python
# integration
def test_a_due_entry_creates_one_cron_run_and_moves_on(platform, clock):
    clock.set("2026-12-01T10:00:05Z")                         # the entry "0 * * * *" was due at 10:00
    assert platform.fire_schedules.execute() == 1
    run = only_run()
    assert (run.trigger, run.schedule_name, run.schedule_fire_at) == ("cron", "hourly", at("10:00"))
    assert (run.tenant_id, run.input) == (ENTRY.tenant_id, ENTRY.input) and next_fire("hourly") == at("11:00")
def test_three_missed_ticks_give_one_catch_up_run(platform, clock): ...      # down from 10:00 to 13:05: one run, next at 14:00
def test_a_tick_is_skipped_while_that_entrys_last_run_is_unfinished(platform, clock): ...
def test_a_failed_run_does_not_block_the_next_tick(platform, clock): ...
def test_two_entries_do_not_block_each_other(platform, clock): ...
def test_two_schedulers_firing_together_create_one_run(platform, clock): ...  # two threads
def test_a_cron_run_starts_on_the_latest_version(platform, clock): ...

def test_a_due_retry_becomes_ready_and_is_dispatched(platform, clock): ...
def test_a_retry_that_is_not_due_yet_waits(platform, clock): ...
def test_a_silent_worker_costs_the_node_an_attempt(platform, clock):
    clock.advance(31)
    assert platform.reap.execute() == 1
    run = reread(RUNNING)
    assert (run.state, run.error.type, run.node_attempts) == (RW, "worker_lost", {"b": 1})
def test_a_silent_worker_on_a_cancelling_run_ends_it_cancelled(platform, clock): ...
def test_a_fresh_heartbeat_is_left_alone(platform, clock): ...
def test_republish_needs_an_empty_queue_and_a_run_waiting_30_seconds(platform, clock): ...

# unit
def test_the_loop_runs_each_job_at_its_interval(): ...           # over 5 fake seconds: 1 s jobs run 5 times, the 5 s job once
def test_a_job_that_raises_is_logged_and_the_others_still_run(): ...
def test_the_loop_stops_on_shutdown_and_touches_the_health_file(): ...
def test_the_scheduler_never_imports_workflow_code(): ...
```

- [ ] **Step 2: Implement**

- `FireSchedules`, in one transaction: lock the due rows with `schedules.select_due(now, limit)`. For each, unless `runs.has_unfinished_schedule_run(workflow, name)`, create a run on the workflow's latest version through `creator.create`, with `trigger = cron`, the entry's tenant and input, and `schedule_fire_at` set to the row's `next_fire_at`. A `DuplicateScheduleTick` means another scheduler already made it and is passed over. Then `schedules.set_next_fire` to the first tick after now (croniter). After the commit, `admit` each workflow that got a run.
- `RetryDueRuns` fires `retry_due` on the runs `select_due_retries` returns, then calls `dispatch`.
- `ReapDeadWorkers` collects the stale runs in one short transaction and then, for each, calls `complete.execute(run.id, run.segment, …)`: a `running` run gets `NodeFailed(None, …)` with the retryable error `worker_lost`, a `cancelling` run gets `Cancelled()`. Going through `CompleteSegment` means a dead worker is handled by the same code as any other failure.
- `RepublishDispatched`: for each pool whose queue has a depth of 0, publish again every run `select_dispatched_before(pool, now - republish_after_s, limit)` returns. A duplicate is harmless: the claim is guarded.
- `SchedulerLoop.tick` runs each job whose time has come, catches and logs what it raises, and sets its next time. The jobs are five small classes that call one or two operations each; each sits in the module of the operation it calls and matches the `Job` protocol without importing `modules/schedules`. `apps/scheduler/main.py` hands all five to the loop.

- [ ] **Step 3: Verify and commit**

Run: `make format lint check-types test test-integration`. Expected: all pass.

```bash
git add -A && git commit -m "feat(schedules): add cron, due retries, the dead-worker check, republish and the scheduler loop"
```

---

### Task 18: LLM factory, mock model and usage logging

**Files:**
- Create: `modules/llm/{__init__.py,llm_module.py,README.md}`, `modules/llm/services/{mock_chat_model.py,mock_chat_model_factory.py,real_chat_model_factory.py,build_chat_model.py,usage_logger.py}`
- Create: `modules/llm/protocols/{__init__.py,chat_model_factory_protocol.py}`, `modules/llm/errors/{__init__.py,base_error.py,llm_not_configured_error.py}`
- Test: `modules/llm/tests/test_{mock_chat_model,build_chat_model,usage_logger}.py`

**Interfaces:**
- Produces: `type Responder = Callable[[Sequence[BaseMessage]], str]` and `MockChatModel(responder: Responder, delay_s: float = 0.0, sleep: Callable[[float], None] = time.sleep)` in `services/mock_chat_model.py`, a LangChain chat model whose `with_structured_output(schema)` parses the responder's JSON into `schema`.
- Produces: protocol `ChatModelFactory.create() -> BaseChatModel`; `MockChatModelFactory(responder, delay_s)`; `RealChatModelFactory(model: str)`; `build_chat_model(mode: Literal["mock", "real"], model: str, responder: Responder, delay_s: float) -> BaseChatModel`, each in its own file; `LlmNotConfigured(LlmError)`.
- Produces: `UsageLogger` (`services/usage_logger.py`), a LangChain callback handler that writes one `llm_usage` log line per call with `model`, `input_tokens` and `output_tokens`; the run ID and node come from the bound log context.
- `modules/llm/__init__.py` re-exports only the errors; the protocol names `BaseChatModel`, so it and the services are imported by file path.

- [ ] **Step 1: Write the failing tests**

```python
def test_the_mock_answers_from_its_responder_and_reports_usage():
    reply = MockChatModel(lambda messages: "hello there").invoke("hi")
    assert reply.content == "hello there" and reply.usage_metadata["output_tokens"] == 2
def test_structured_output_is_parsed_into_the_schema(): ...          # '{"category": "billing", "severity": "low"}' -> Classification
def test_structured_output_that_does_not_fit_raises_a_validation_error(): ...
def test_the_mock_waits_for_its_delay(): ...                         # the injected sleep is called with 2.5
def test_one_usage_line_per_call(capsys): ...                        # event "llm_usage", model "mock", both token counts
def test_mock_mode_builds_the_mock(): ...
def test_real_mode_asks_langchain_for_the_configured_model(monkeypatch): ...   # init_chat_model is called with the model ID; no network
def test_real_mode_with_no_model_is_refused():
    with pytest.raises(LlmNotConfigured): build_chat_model("real", "", RESPONDER, 0.0)
```

- [ ] **Step 2: Implement**

The mock is generic: it knows nothing about tickets and asks its responder for every answer (§6, point 20). Its token counts are word counts, so they are the same on every run. Real mode is `init_chat_model(model)` with the usage logger attached. The provider package is `langchain-anthropic` and `.env.example` carries `LLM_MODEL=anthropic:claude-fable-5-2`; I check that ID against the provider's model list when this task starts. Real mode is not run against a live API in this plan, and the README says so (§3).

- [ ] **Step 3: Verify and commit**

Run: `make format lint check-types test`. Expected: all pass.

```bash
git add -A && git commit -m "feat(llm): add the chat model factory, the mock model and usage logging"
```

---

### Task 19: The simulated external service

**Files:**
- Create: `external/{__init__.py,app.py,store.py,settings.py,__main__.py,README.md}`, `external/protocols/{__init__.py,deliveries.py}`
- Modify: `.env.example`, `ALL_SETTINGS` in `core/config/tests/test_settings.py`
- Test: `external/tests/test_{store,app,main}.py`

**Interfaces:**
- `external/` stands in for someone else's system, so it uses only `core` (the clock, logging and the settings loader) and never `modules`; it keeps its own small JSON types.
- Produces: `ExternalSettings` (`external_db_path: Path`, `external_port: int = 8001`); `StoredDelivery(id: str, key: str, body: JsonObject, received_at: datetime)`; `DeliveryStore(path: Path)` with `save(key: str, body: JsonObject, at: datetime) -> StoredDelivery`, `find(key: str) -> StoredDelivery | None` and `all() -> list[StoredDelivery]`.
- Produces: `create_app(store: DeliveryStore, clock: Clock, sleep: Callable[[float], None]) -> FastAPI`; `python -m external`.
- Endpoints: `POST /deliveries` with a required `Idempotency-Key` header returns `201 {delivery_id, key, received_at}`, and for a key it has seen returns the first response with `200`; `GET /deliveries`; `POST /admin/faults` with `{fail_next?, status?, delay_next?, delay_s?, dedupe?}`; `GET /healthz`.

- [ ] **Step 1: Write the failing tests**

```python
def test_a_delivery_is_stored_and_answered_with_201(client): ...
def test_a_repeated_key_gets_the_first_answer_and_is_stored_once(client):
    first, second = post(key="r1:send"), post(key="r1:send")
    assert (second.status_code, second.json()["delivery_id"]) == (200, first.json()["delivery_id"])
    assert len(client.get("/deliveries").json()) == 1
def test_with_dedupe_off_a_repeated_key_is_stored_twice(client): ...
def test_fail_next_two_with_503_then_it_recovers(client): ...        # 503, 503, 201; nothing stored for the failures
def test_delay_next_calls_the_injected_sleep(client): ...
def test_a_missing_key_is_422(client): ...
def test_healthz(client): ...
def test_keys_survive_a_restart(tmp_path): ...                       # a second app over the same file still dedupes
```

- [ ] **Step 2: Implement**

The store is one SQLite file opened with the standard library, because this service stands in for someone else's system and must not share our Postgres (§6, point 19). The fault settings live in memory and reset on restart; the stored keys do not.

- [ ] **Step 3: Verify and commit**

Run: `make format lint check-types test`. Expected: all pass.

```bash
git add -A && git commit -m "feat(external): add the simulated external service with fault switches"
```

---

### Task 20: The ticket_triage manager

**Files:**
- Create: `managers/__init__.py`, `managers/ticket_triage/{__init__.py,graph.py,nodes.py,schemas.py,mock_llm.py,settings.py,__main__.py,README.md}`, `workflows/ticket_triage.yaml`
- Modify: `.env.example`, `ALL_SETTINGS` in `core/config/tests/test_settings.py`
- Test: `managers/ticket_triage/tests/test_{graph,nodes,mock_llm,main}.py`

**Interfaces:**
- Consumes: `workflow` (`modules/workflows/services/workflow_registry.py`), `request_approval`, `run_context` and `run_locally` (`modules/graph/services/`), `build_chat_model` (`modules/llm/services/build_chat_model.py`), `PermanentError` (`modules.retry`), LangGraph's `task`.
- Produces: `TriageState` (a `TypedDict`: `ticket`, `classification`, `draft`, `approved_by`, `delivery`); `Classification` (pydantic: `category` one of `billing`, `technical`, `account`, `security`, `other`; `severity` one of `low`, `high`); `build() -> StateGraph` registered as `("ticket_triage", 1)`, exactly the graph of §7.
- Produces: the nodes `classify`, `draft`, `approval`, `send` and the router `after_draft`; the tasks `ask_for_classification(ticket) -> ClassificationDict`, `ask_for_reply(ticket, classification) -> str` and `post_delivery(body) -> DeliveryDict`; `triage_responder(messages) -> str`; `TriageSettings` (`external_url`).
- Produces: `python -m managers.ticket_triage --input ticket.json [--decision approve|reject]`, which prints the final state.

- [ ] **Step 1: Write the failing tests**

```python
def test_a_low_severity_ticket_skips_approval(external):
    result = run_locally(build, ticket("how do I change my invoice email"), None)
    assert result.state == "succeeded" and "approved_by" not in result.values and result.values["delivery"]["delivery_id"]
def test_a_high_severity_ticket_waits_then_sends_after_an_approve(external):
    assert run_locally(build, OUTAGE, None).state == "awaiting_approval"
    done = run_locally(build, OUTAGE, "approve")
    assert (done.state, done.values["approved_by"]) == ("succeeded", "local") and len(deliveries(external)) == 1
def test_a_reject_sends_nothing(external):
    assert run_locally(build, OUTAGE, "reject").state == "rejected" and deliveries(external) == []

@pytest.mark.parametrize(("text", "severity", "category"), [
    ("total outage since 9am", "high", "technical"), ("possible data breach", "high", "security"),
    ("data loss after the update", "high", "technical"), ("refund for a double charge", "low", "billing"),
    ("I cannot reset my password", "low", "account"), ("do you have a dark mode", "low", "other"),
])
def test_the_mock_rules(text, severity, category): ...

def test_a_bad_classification_is_asked_for_once_more(external): ...           # bad then good: two LLM calls, the run goes on
def test_a_classification_that_stays_bad_is_a_permanent_error(external): ...   # PermanentError after exactly two calls
def test_send_posts_with_the_runs_stable_key(external): ...                   # Idempotency-Key == f"{run_id}:send"
def test_the_yaml_registers_against_the_graph(): ...                          # send.retry.max_attempts == 5, send has its limit
def test_main_prints_the_final_state(tmp_path): ...                           # a subprocess, exit code 0
```

`external` is a fixture that serves the real `external` app in a thread and points `EXTERNAL_URL` at it.

- [ ] **Step 2: Implement**

- `classify` calls `ask_for_classification`. That task asks for structured output, and on a `ValidationError` asks once more with the error added to the prompt; a second failure raises `PermanentError`.
- `draft` calls `ask_for_reply` and then `run_context().fault_point("after_llm")`. A crash there may ask for the reply once more, because a task's result is written a moment after it returns (Task 1); the end-to-end test only checks that the run finishes.
- `after_draft` returns `"approval"` when the severity is `high`, else `"send"`. `approval` is the function of §7.
- `send` calls `post_delivery`. That task posts the ticket, the classification and the reply with `Idempotency-Key: run_context().idempotency_key`, raises on a bad status, and then calls `fault_point("after_send")`: the service has accepted the call and the result is not saved yet, which is the window of §15.
- Mock rules, all in `mock_llm.py` and listed in the README. Severity is `high` when the text contains `outage`, `breach` or `data loss`. The category is the first match of: security (`breach`, `phishing`, `hacked`), billing (`invoice`, `refund`, `charge`), account (`password`, `login`, `account`), technical (`error`, `crash`, `outage`, `bug`, `data loss`), else other. The reply is a fixed template per category. The responder tells the two prompts apart by their first line, `TASK: classify` or `TASK: reply`.
- `settings.py` is this manager's composition point: it reads `TriageSettings` and the platform's LLM settings once, and builds the chat model and the HTTP client the nodes use.
- `workflows/ticket_triage.yaml` is the file of §7 without the `schedules` block.

- [ ] **Step 3: Verify and commit**

Run: `make format lint check-types test`. Expected: all pass.

```bash
git add -A && git commit -m "feat(managers): add the ticket_triage workflow"
```

---

### Task 21: The video_transcode manager

**Files:**
- Create: `managers/video_transcode/{__init__.py,graph.py,nodes.py,__main__.py,README.md}`, `workflows/video_transcode.yaml`, `workflows/next/video_transcode.yaml`
- Test: `managers/video_transcode/tests/test_{graph,nodes,main}.py`

**Interfaces:**
- Consumes: `workflow` (`modules/workflows/services/workflow_registry.py`), `report_progress` and `run_locally` (`modules/graph/services/`), LangGraph's `task`.
- Produces: `VideoState` (`video_id`, `chunks`, `work_per_chunk`, `chunk_ids`, `encoded`, `verified`, `summary`); the nodes `split`, `transcode`, `verify`, `publish`; the task `encode(chunk: int, work: int) -> str`; `build() -> StateGraph` registered as `("video_transcode", 1)` (split, transcode, publish) and `build_v2()` registered as `("video_transcode", 2)` (split, transcode, verify, publish).
- Produces: `python -m managers.video_transcode --input video.json`.

- [ ] **Step 1: Write the failing tests**

```python
def test_version_1_runs_split_transcode_publish():
    result = run_locally(build, {"video_id": "v1", "chunks": 4, "work_per_chunk": 10}, None)
    assert result.values["summary"] == {"video_id": "v1", "encoded": 4}
def test_version_2_also_verifies(): ...
def test_transcode_reports_progress_after_every_chunk(sink): ...        # (1, 4), (2, 4), (3, 4), (4, 4)
def test_a_transcode_that_dies_at_chunk_3_resumes_at_chunk_3(): ...      # once chunk 2 is saved: on re-run, encode runs for chunks 3 and 4 only
def test_encode_gives_the_same_answer_for_the_same_input(): ...
def test_the_yaml_registers_against_both_versions():
    snap = build_snapshot(load_workflow_file(Path("workflows/video_transcode.yaml")), shape_of(build()), POOLS, DEFAULTS)
    transcode = snap.nodes["transcode"]
    assert (transcode.runs_on, transcode.resources, transcode.concurrency.max) == ("2c2m", Resources(2000, 1073741824), 1)
    assert (snap.nodes["split"].runs_on, snap.nodes["publish"].runs_on) == ("1c0.5m", "1c0.5m")
    assert snap.schedules[0].cron == "* * * * *"
def test_main_prints_the_final_state(tmp_path): ...
```

- [ ] **Step 2: Implement**

`split` lists the chunk IDs. `transcode` loops over them, calling `encode(chunk, work).result()` and then `report_progress(i + 1, len(chunks))`, as in §12. `encode` does `work` rounds of SHA-256 over the chunk ID, which is real CPU work with a result that can be checked, and logs `chunk_encoded`. `verify` re-hashes one chunk. `publish` returns the summary. Version 2 exists so a run pinned to version 1 can be watched finishing after version 2 is loaded (§19): its settings file sits in `workflows/next/`, which the setup of Task 24 loads only when asked. The settings: defaults on `1c0.5m`; `transcode` on `2c2m` with `resources: {cpu: "2", memory: 1Gi}`, `timeout: 10m` and `concurrency: {max: 1}`; one schedule, `demo-every-minute`, `* * * * *`, tenant `demo`. This manager needs no settings of its own, so it has no `settings.py`.

- [ ] **Step 3: Verify and commit**

Run: `make format lint check-types test`. Expected: all pass.

```bash
git add -A && git commit -m "feat(managers): add the video_transcode workflow in two versions"
```

---

### Task 22: The HTTP API: routers, schemas and the API app

**Files:**
- Create: `modules/runs/routers/{runs_router.py,approvals_router.py,dead_letters_router.py,state_machines_router.py}`, `modules/runs/schemas/{submit_body.py,run_accepted.py,run_detail.py,run_page.py,approval_body.py,dead_letter.py}`, `modules/runs/services/{run_queries.py,available_actions.py}`
- Create: `modules/workflows/routers/workflows_router.py`, `modules/workflows/schemas/workflow_info.py`, `core/errors/problem_schema.py`
- Create: `apps/api/{__init__.py,main.py,app.py,problem_handlers.py,health_router.py}`
- Create: `scripts/export_openapi.py`, `openapi.json` (generated), `tests/fuzz/test_api_fuzz.py`
- Modify: `Makefile` (add `openapi`, `test-fuzz`)
- Test: `apps/api/tests/test_{runs,approval,cancel_replay,lists,meta,errors,openapi}.py`, `modules/runs/tests/test_available_actions.py`

**Interfaces:**
- Consumes: `Platform` and its operations (`apps/platform.py`); `RUN_MACHINE`; `current_traceparent` is added in Task 23.
- Produces: `create_app(platform: Platform) -> FastAPI` in `apps/api/app.py`, which mounts each module's routers, the health router and the problem handlers; `python -m apps.api.main` (uvicorn on port 8000); `RunQueries(uow_factory)` (`modules/runs/services/run_queries.py`) with `detail(run_id)`, `page(filter, limit, cursor)`, `dead_letters(filter, limit, cursor)` and `workflows()`, returning DTOs.
- Produces the schemas of §17, one per file: `SubmitBody(workflow, version=None, tenant_id="default", input)`, `RunAccepted`, `RunDetail`, `RunPage(items, next_cursor)`, `ApprovalBody(decision, decided_by, comment=None)`, `DeadLetter` in `modules/runs/schemas/`; `WorkflowInfo` in `modules/workflows/schemas/`; `Problem` in `core/errors/problem_schema.py`. Each router maps the DTOs it gets to these.
- Produces: `available_actions(state: RunState) -> list[Literal["approve", "cancel", "reject", "replay"]]` (`modules/runs/services/available_actions.py`).

- [ ] **Step 1: Write the failing tests**

```python
# integration: the app in-process, over the test database and vhost
def test_submit_answers_202_with_a_location_and_the_run(api):
    response = api.post("/runs", json={"workflow": "linear", "input": {"ran": []}})
    body = response.json()
    assert response.status_code == 202 and response.headers["Location"] == f"/runs/{body['run_id']}"
    assert (body["state"], body["workflow"], body["version"], body["tenant_id"]) == ("queued", "linear", 1, "default")
def test_a_repeat_with_the_same_key_answers_200_and_says_so(api): ...      # Idempotent-Replayed: true, the same run_id
def test_a_key_reused_with_another_body_is_422(api): ...
def test_an_unknown_workflow_or_version_is_404(api): ...
def test_input_that_is_not_an_object_is_422(api): ...
def test_get_run_shows_everything_about_it(api): ...   # state, result, error, available_actions, steps, current_nodes, progress, approval_request, approvals, history
def test_list_is_newest_first_with_filters_a_limit_and_a_cursor(api): ...  # limit=201 is 422
def test_a_second_decision_is_409_with_the_state_and_what_is_allowed(api):
    api.post(f"/runs/{run_id}/approval", json=APPROVE)
    problem = api.post(f"/runs/{run_id}/approval", json=REJECT).json()
    assert (problem["status"], problem["state"]) == (409, "ready") and "approve" not in problem["allowed_actions"]
def test_cancel_is_202_and_then_409_once_the_run_is_finished(api): ...
def test_replay_is_202_for_a_failed_run_and_409_otherwise(api): ...
def test_dead_letters_lists_failed_runs_with_node_attempt_and_error(api): ...
def test_workflows_lists_versions_nodes_pools_and_schedules(api): ...
def test_state_machines_returns_the_run_machine(api): ...                  # equal to RUN_MACHINE.describe()
def test_healthz_is_200_and_readyz_is_503_while_the_broker_is_down(api): ...
def test_every_error_is_a_problem_document(api): ...                       # application/problem+json with type, title, status, detail

@pytest.mark.parametrize(("state", "actions"), [
    (Q, ["cancel"]), (R, ["cancel"]), (AA, ["approve", "cancel", "reject"]), (F, ["replay"]), (S, []), (C, []),
])
def test_available_actions(state, actions): assert available_actions(state) == actions

def test_openapi_json_is_current(): ...                                    # the committed file equals the export
def test_every_operation_documents_an_example(): ...
def test_the_api_never_imports_workflow_code(): ...

# tests/fuzz/test_api_fuzz.py, marked fuzz
schema = schemathesis.openapi.from_asgi("/openapi.json", app)

@schema.parametrize()
def test_no_operation_answers_5xx_or_breaks_its_schema(case): case.call_and_validate()
```

- [ ] **Step 2: Implement**

- A route parses the request into a schema, calls one operation or one query, and maps the DTO it gets back to a response schema. Nothing else lives in a router, and `apps/api` only assembles the app.
- An action is available when the machine permits one of its events in that state: `cancel` for `cancel` or `request_cancel`, and `approve`, `reject`, `replay` for the events of the same name. `InvalidTransition` becomes a 409 whose body carries the current state and those actions.
- `RunNotFound`, `UnknownWorkflow` and `UnknownVersion` become 404; `IdempotencyConflict` and a body that fails validation become 422. Every error leaves through one handler as a problem document, and each route declares `Problem` for its error statuses, so the OpenAPI document describes what is really sent.
- The submit route builds the `SubmitRequest`, with `tenant_id` defaulting to `"default"`. The answer is the run as it was created.
- `readyz` runs `SELECT 1` and asks the producer for the depth of `runs.dead`.
- `make openapi` writes `openapi.json` with sorted keys. The fuzz test runs 25 examples per operation against the in-process app.

- [ ] **Step 3: Verify and commit**

Run: `make openapi && make format lint check-types test test-integration test-fuzz`. Expected: all pass.

```bash
git add -A && git commit -m "feat(apps): add the HTTP API, its OpenAPI document and the fuzz test"
```

---

### Task 23: Telemetry

**Files:**
- Create: `modules/telemetry/{__init__.py,telemetry_module.py,README.md}`, `modules/telemetry/dto/metrics_dto.py`, `modules/telemetry/services/{setup_telemetry.py,trace_context.py,build_metrics.py,metrics_listener.py,trace_log_processor.py}`
- Modify: `core/logging/logger.py` (`configure_logging` takes extra processors), `apps/platform.py`, `apps/{api,scheduler,worker,segment}/main.py`, `modules/runs/routers/runs_router.py`, `modules/workers/services/{run_worker.py,subprocess_launcher.py,segment_runner.py}`, `modules/llm/services/usage_logger.py`
- Test: `modules/telemetry/tests/test_{setup_telemetry,trace_context,build_metrics,metrics_listener}.py`, `tests/test_one_trace_per_run.py`

**Interfaces:**
- Produces: `setup_telemetry(service: str, endpoint: str) -> None`, which does nothing when the endpoint is empty. `telemetry` sits above `runs` (its listener reads `Run` and `StateChange`) and below `llm`, whose `UsageLogger` counts on `Metrics`.
- Produces in `services/trace_context.py`: `current_traceparent() -> str | None`; `new_root_traceparent() -> str | None`; `continue_trace(traceparent: str | None) -> AbstractContextManager[None]`.
- Produces: `Metrics` (`dto/metrics_dto.py`) holding the instruments `runs_submitted`, `run_events`, `node_duration_s`, `queue_wait_s`, `retries`, `llm_calls`, `llm_tokens`; `build_metrics() -> Metrics`; `MetricsListener(metrics)`, which matches both `StateChangeListener` and `RunCreatedListener`; `trace_log_processor`, the structlog processor that adds `trace_id` and `span_id`.

- [ ] **Step 1: Write the failing tests**

```python
def test_setup_with_no_endpoint_exports_nothing(): ...
def test_a_trace_continues_across_a_traceparent(spans): ...     # a span inside continue_trace(current_traceparent()) keeps the trace_id
def test_the_metric_names():
    assert names(build_metrics()) == {
        "dagrunner.runs.submitted", "dagrunner.run.events", "dagrunner.node.duration", "dagrunner.queue.wait",
        "dagrunner.retries", "dagrunner.llm.calls", "dagrunner.llm.tokens"}
def test_the_listener_counts_events_by_name_retries_and_queue_wait(reader): ...
def test_a_created_run_counts_as_submitted_with_its_trigger(reader): ...
def test_log_lines_inside_a_span_carry_its_trace_and_span_ids(capsys): ...
def test_an_llm_call_counts_calls_and_tokens(reader): ...

# integration
def test_the_request_the_segment_and_its_nodes_share_one_trace(platform, spans): ...
def test_a_segment_after_an_approval_joins_the_same_trace(platform, spans): ...
def test_a_cron_run_gets_a_trace_of_its_own(platform, spans): ...
```

`spans` and `reader` are fixtures that install the SDK's in-memory span exporter and metric reader.

- [ ] **Step 2: Implement**

- Traces, metrics and logs leave over OTLP/HTTP (§6, point 25). FastAPI, httpx and psycopg are instrumented. SQLAlchemy is not: its instrumentation does not support 2.1 yet, and the psycopg one sees the same queries.
- One trace per run. The submit route passes `current_traceparent()` in the `SubmitRequest`. `RunCreator` is built with `new_root_traceparent`, so a run that arrives without one, a cron run, still gets its own. The trace context sits on the run row and travels in the message headers.
- The worker wraps a segment in `continue_trace(run.traceparent)` and a `segment` span, and passes the context to the child in the `TRACEPARENT` environment variable. The child opens a `node <name>` span from each start event, closes it on the finish, and records `node_duration_s`.
- `MetricsListener` counts `run_events` by event name, `retries` on `schedule_retry`, and `queue_wait_s` from the `claim` event's detail. `UsageLogger` counts `llm_calls` and `llm_tokens`.
- `trace_log_processor` adds `trace_id` and `span_id` to every line written inside a span; `configure_logging` takes it as an extra processor, so `core/logging` never imports telemetry.
- No module below `telemetry` imports it: everything above reaches the runs through the listener protocols and constructor arguments, wired in `apps/platform.py` and the `main.py` files.

- [ ] **Step 3: Verify and commit**

Run: `make format lint check-types test test-integration`. Expected: all pass.

```bash
git add -A && git commit -m "feat(telemetry): add traces, metrics and trace IDs on log lines"
```

---

### Task 24: Docker image, Compose and the setup app

**Files:**
- Create: `docker/Dockerfile`, `docker-compose.yml`, `apps/setup/{__init__.py,main.py}`
- Modify: `.env.example`, `.dockerignore`
- Test: `apps/setup/tests/test_setup_main.py`

**Interfaces:**
- Produces: `python -m apps.setup.main [--also PATH]…`, with `main(argv: Sequence[str] | None = None) -> int`.
- Produces the Compose services of §8: `postgres`, `rabbitmq`, `setup`, `api`, `scheduler`, `worker-1c0.5m`, `worker-2c2m`, `external`, `lgtm`.

- [ ] **Step 1: Write the failing tests** (`integration`)

```python
def test_setup_migrates_registers_and_declares(db_url, rabbit):
    assert main([]) == 0
    assert {w.name for w in all_snapshots()} == {"ticket_triage", "video_transcode"} and queue_exists("runs.2c2m")
def test_setup_run_twice_changes_nothing(db_url, rabbit): ...
def test_also_loads_one_more_file(db_url, rabbit): ...                # workflows/next/video_transcode.yaml: version 2 is the latest
def test_a_bad_workflow_file_fails_setup_with_the_reason(db_url, rabbit, capsys): ...   # exit 1, the registration code in the log
def test_a_manager_that_does_not_import_fails_setup(db_url, rabbit): ...
```

- [ ] **Step 2: Implement**

- `apps/setup/main.py` does four things in order: `alembic upgrade head`; `setup_checkpoint_tables`; `discover_workflows(settings.managers_package)` and `RegisterWorkflows` over the `.yaml` files directly inside `settings.workflows_dir` (not `pools.yaml`, not sub-folders) plus any `--also` path; `declare_topology` for every pool. It exits 1 on a discovery or registration error.
- `docker/Dockerfile`: two stages on `python:3.14-slim`. The first installs the locked dependencies with `uv sync --frozen --no-dev`; the second copies the virtual environment and the source, and runs as a non-root user. Every service uses this one image with a different command.
- `docker-compose.yml`:
  - `postgres:18` with a named volume and `pg_isready`; `rabbitmq:4.4-management` with `rabbitmq-diagnostics -q ping`, ports 5672 and 15672.
  - `setup` runs `python -m apps.setup.main` once. `api`, `scheduler` and the workers wait for both services to be healthy and for `setup` to complete successfully.
  - `api` (`python -m apps.api.main`) on port 8000 with `/healthz`. `external` on port 8001 with a volume for its SQLite file.
  - `scheduler`, `worker-1c0.5m` (2 replicas, 1 CPU, 512M, `POOL=1c0.5m`) and `worker-2c2m` (1 replica, 2 CPUs, 2G, `POOL=2c2m`), each with `HEALTH_FILE` on a tmpfs, a health check of `python -m apps.health.main`, and `stop_grace_period: 15s`.
  - `lgtm` on ports 3000 and 4318; every service sends its telemetry there.

- [ ] **Step 3: Verify and commit**

Run: `docker compose config -q && make up && docker compose ps && curl -fsS localhost:8000/readyz && make lint && make down`. Expected: every service is healthy, `setup` exited 0, `readyz` answers 200, hadolint is clean. Then `make format check-types test test-integration`.

```bash
git add -A && git commit -m "build(docker): add the image, the Compose stack and the setup command"
```

---

### Task 25: End-to-end tests

**Files:**
- Create: `tests/e2e/{conftest.py,harness.py,test_acceptance.py,test_extras.py}`
- Modify: `Makefile` (add `test-e2e`)

**Interfaces:**
- Consumes: every app's `python -m apps.<process>.main` entry point and `python -m external`; testcontainers Postgres and RabbitMQ.
- Produces: `Stack`, which runs `setup`, the API, the scheduler, the external service and workers as subprocesses, with `api: httpx.Client`, `external: httpx.Client`, `start_worker(pool) -> Proc`, `kill(proc)` (SIGKILL), `worker_holding(run_id) -> Proc`, `restart_all()`, `rerun_setup(also: Path | None)`, `log_lines(event: str, **fields) -> list[JsonObject]` and `wait_for(run_id, state, timeout_s=30) -> JsonObject`. Processes run with `HEARTBEAT_INTERVAL_S=0.5`, `HEARTBEAT_TIMEOUT_S=3` and `CANCEL_GRACE_S=1`.

- [ ] **Step 1: Write the tests** (all `e2e`)

```python
def test_1_a_low_severity_ticket_succeeds_in_the_background(stack):
    response = stack.api.post("/runs", json=submit(LOW))
    assert response.status_code == 202
    run = stack.wait_for(response.json()["run_id"], "succeeded")
    assert [s["node"] for s in run["steps"]] == ["classify", "draft", "send"] and len(deliveries(stack)) == 1

def test_2_the_same_key_twice_is_one_run(stack): ...             # 202 then 200 with Idempotent-Replayed; one run for the tenant

def test_3_a_killed_worker_is_recovered_without_redoing_classify(stack):   # MOCK_LLM_DELAY_S=3
    run_id = submit_and_wait_for_node(stack, LOW, "draft")
    stack.kill(stack.worker_holding(run_id)); stack.start_worker("1c0.5m")
    run = stack.wait_for(run_id, "succeeded")
    assert [s["node"] for s in run["steps"] if s["outcome"] == "succeeded"] == ["classify", "draft", "send"]
    assert "schedule_retry" in events(run) and run["history"][events(run).index("schedule_retry")]["detail"]["error"] == "worker_lost"
    assert len(stack.log_lines("llm_usage", run_id=run_id, node="classify")) == 1

def test_4a_two_503s_and_then_the_send_goes_through(stack): ...  # three send attempts, one delivery, succeeded
def test_4b_a_send_that_always_fails_ends_failed_and_a_replay_succeeds(stack): ...   # error visible, listed in /dead-letters
def test_5a_approve_after_a_full_restart(stack): ...             # awaiting_approval, restart_all, approve: one delivery
def test_5b_reject_after_a_full_restart(stack): ...              # rejected, no delivery, a second decision is 409
def test_6a_a_crash_after_the_send_is_one_delivery_with_dedupe_on(stack): ...   # FAULTS=ticket_triage.send:after_send@1
def test_6b_the_same_crash_is_two_deliveries_with_dedupe_off(stack): ...

def test_a_crash_inside_draft_still_finishes(stack): ...          # FAULTS=ticket_triage.draft:after_llm@1; succeeded, classify not re-run
def test_a_video_run_crosses_pools_and_shows_its_progress(stack): ...   # two hand_off events; a progress with done < total is seen
def test_a_kill_during_transcode_resumes_at_the_right_chunk(stack): ... # chunks before the last saved one are not encoded again
def test_cancel_during_transcode_stops_it_promptly(stack): ...   # cancelled within 5 s; publish never runs
def test_a_node_limit_holds_a_second_video_run_back(stack): ...  # the second stays ready until the first leaves transcode
def test_a_run_on_version_1_finishes_after_version_2_is_loaded(stack): ...   # no verify step for it; a new run has one
```

- [ ] **Step 2: Build the harness until they pass**

The harness starts the two containers once per session and one stack per test module. Each test uses its own tenant ID and resets the external service's faults, so tests do not see each other's runs. `worker_holding` reads `worker_id` from the API's run detail. Logs are read from the files the subprocesses write to. Nothing in a test sleeps for a fixed time: every wait polls with a deadline.

- [ ] **Step 3: Verify and commit**

Run: `make test-e2e` three times in a row, then `make coverage`. Expected: all pass each time; coverage reports 100%. A gap in coverage is closed with a test or by deleting the line.

```bash
git add -A && git commit -m "test(tests): add the end-to-end scenarios and their harness"
```

---

### Task 26: Demo scripts, README, docs and the workflow skills

**Files:**
- Create: `scripts/demo/lib.sh` and `scripts/demo/{01_async_success,02_idempotent_submit,03_kill_a_worker,04_external_failures_and_replay,05_approval_across_a_restart,06_crash_after_the_side_effect,07_crossing_pools,08_checkpoint_inside_a_node,09_cancel,10_cron,11_node_limit,12_version_pinning}.sh`
- Create: `README.md`, `docs/{architecture.md,design-notes.md}`, `.claude/skills/{add-workflow,add-node,debug-run}/SKILL.md`
- Modify: `Makefile` (add `demo-N`, `demo-all`), `CLAUDE.md`

**Interfaces:**
- Consumes: the running Compose stack, `curl`, `jq`, `docker compose`.
- Produces: `make demo-1` to `make demo-12` and `make demo-all`. Each script says what it is about to do, does it, checks the result and exits non-zero when the check fails.

- [ ] **Step 1: Write the demo scripts**

`lib.sh` holds `submit`, `wait_for_state`, `deliveries`, `set_fault` and `expect`. Scripts 01 to 06 are the six acceptance scenarios of §22 and 07 to 12 the extras, each doing by hand what its end-to-end test does: 03 uses `docker compose kill -s SIGKILL`, 05 uses `docker compose restart`, 10 waits for the next minute's tick, 12 runs `docker compose run --rm setup python -m apps.setup.main --also workflows/next/video_transcode.yaml`.

- [ ] **Step 2: Write the README and the docs**

The README has the sections of §24, in that order. `docs/architecture.md` has the diagram of §8 and the life of one run. `docs/design-notes.md` covers queue semantics, checkpointing, concurrency, idempotency and its remaining window, and the known limitations of §25. The time spent is filled in last.

- [ ] **Step 3: Write the three workflow skills**

- `add-workflow`: a new folder under `managers/` with `graph.py` and its tests, a YAML file in `workflows/`, a local run with `python -m managers.<name>`, then `make up` and a submit.
- `add-node`: add the node and its edge, decide its pool and whether its work belongs in a task, bump the version and keep the old builder, add its settings, test it.
- `debug-run`: from a run ID to an answer. `GET /runs/{id}` for the state, the history, the failing node and the error; the log lines for that run ID in `docker compose logs` or Grafana; the queue's depth in the RabbitMQ UI; then which of replay, cancel or approve applies, read from `available_actions`.

- [ ] **Step 4: Verify and commit**

Run: `make up && make demo-all && make lint`. Expected: twelve demos pass; shellcheck is clean.

```bash
git add -A && git commit -m "docs(repo): add the demo scripts, the README, the design notes and the workflow skills"
```

---

## When every task is done

From a clean clone: `make setup`, `make up`, `make demo-all`, then `make coverage`. Expected: every service healthy, twelve demos passing, coverage at 100%, and `make lint check-types` clean. Then read the README top to bottom once against the running stack and correct anything that is not exactly what happens.
