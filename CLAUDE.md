# dagrunner

dagrunner runs agentic workflows, written as LangGraph graphs, durably on worker pools.
The design is `docs/design/2026-11-27-dagrunner-design.md`; the build order is
`docs/plans/2026-11-27-dagrunner.md`.

## Commands

One Makefile is the entry point. Run everything from the repo root.

| Target | Does |
|---|---|
| `make setup` | First-time setup, safe to re-run: `uv sync`, create `.env` from `.env.example`, install the git hooks, pull the images |
| `make doctor` | Health check: tools present, `.env` matches `.env.example`, services reachable |
| `make up`, `make down`, `make logs`, `make ps` | The Compose stack |
| `make format` | ruff format, then `ruff check --fix` |
| `make lint` | ruff, deptry, the suppressions check, shellcheck and hadolint |
| `make check-types` | basedpyright, strict |
| `make test` | Unit tests |
| `make test-integration` | Tests that need Docker (real Postgres and RabbitMQ) |
| `make test-e2e`, `make test-fuzz` | End-to-end scenarios and the API fuzz test |
| `make coverage` | Every level together; fails under 100% of lines and branches |
| `make openapi`, `make state-docs` | Regenerate `openapi.json` and `docs/state-machines.md` |
| `make demo-N`, `make demo-all` | The scenario scripts |

`make demo-3` runs `scripts/demo/03_*.sh` against the stack `make up` started; the README
lists all thirteen.
Long commands (`test-integration`, `test-e2e`, `coverage`, `up`) go in the background.

## Layout

Feature modules on a shared kernel (spec section 20); there is no `dagrunner` package.

- `core/`: the shared kernel, no business features. `errors/` (`BaseError`, `Problem`),
  `types/` (`RunId`, `TenantId`, `JsonValue`), `config/` (Settings), `logging/`
  (`setup_logger`), `clock.py`, `statemachine/` (the generic machine), `database/`
  (engine, declarative base, the transaction), `broker/` (RabbitMQ client, producer,
  consumer, topology), `process/` (shutdown flag, health file, stall watchdog)
- `modules/<feature>/`: `retry`, `workflows` (settings files, registry, snapshots, the
  schedules table), `runs` (runs, steps, approvals and history: the run machine, the
  transitioner, one service per operation, the run routes), `dispatch` (limit rules, admit,
  dispatch, the router), `schedules` (cron and the scheduler loop), `graph`
  (`request_approval`, `report_progress`, `run_context`, the checkpointer, the local
  runner), `workers` (the segment runner, supervision, the worker loop), `llm`, `telemetry`
- `apps/<process>/main.py`: one entry point per process (`api`, `scheduler`, `worker`,
  `segment`, `segment_server`, `setup`, `health`), wiring only; `apps/platform.py` builds the
  platform and `apps/postgres_unit_of_work.py` is the concrete unit of work every module shares
- `managers/`: one folder per workflow (`ticket_triage`, `video_transcode`, `helpdesk`)
- `external/` (the simulated external service), `helpdesk/` (the helpdesk demo app),
  `workflows/` (each workflow's YAML and `pools.yaml`), `migrations/` (Alembic)
- `docker/`, `scripts/`, `docs/`, `tests/e2e/`
- `.githooks/`, `.devcontainer/`, `.config/wt.toml`
- `.claude/`: `settings.json`; the hooks (`guard_files`, `bash_guard`, `format_file`,
  `suppressions`, `verify_turn`, `statusline`); the rules for Python, tests, docs, this
  setup, state machines, workflows and the database; the skills `setup`, `dev`,
  `verify`, `write-tests`, `add-env-var`, `add-workflow`, `add-node` and `debug-run`;
  the agents `reviewer`, `python-reviewer`, `test-writer` and `verifier`

A module uses only the role folders it needs, from a fixed set: `dto/` (frozen
dataclasses), `enums/`, `machines/`, `models/` (SQLAlchemy only), `repositories/` (return
DTOs), `services/` (one operation, rule or function per file), `routers/` (FastAPI),
`schemas/` (pydantic models for data entering or leaving: HTTP bodies, settings files),
`protocols/`, `errors/`, `constants/` (real tunables only) and `tests/`. Beside them sit a
thin `__init__.py` (names only; it never loads SQLAlchemy, FastAPI or LangGraph), the
`<module>_module.py` that builds the module's objects, and a `README.md`. One public class
per file, and every file name under `core/`, `modules/` and `apps/` is unique. A new
operation is a new file plus one wiring line. `tests/test_conventions.py` enforces the shape.

## Principles

Each is a rule I do not trade away.

1. **Open for extension, closed for modification.** A new workflow, pool, limit, retry
   rule, listener, scheduler job, broker or command is a new class or file behind an
   existing protocol (spec section 18). If a feature needs an edit to an existing class,
   say so before making it.
2. **State machines are explicit.** A lifecycle is a machine with states and named
   events (spec section 9), and only the `Transitioner` writes a `state` column. No state
   hides in a boolean flag, a timestamp, a nullable column or nested conditions; one
   found in review becomes states and events.
3. **The database decides; the broker only delivers.** A message carries a run ID and
   nothing else.
4. **Repositories return DTOs**, frozen dataclasses, never ORM objects. A repository
   maps a model to a DTO and a router maps a DTO to a schema.
5. **Platform code knows nothing about a workflow's domain.** Tickets, severity and video
   live in `managers/` only.
6. **The simplest design that works, in small readable pieces.** One feature per module,
   one public class per file, one operation per service, dependencies through
   constructors, one `main.py` per process, no hidden machinery on the critical path.
   Every error inherits `BaseError` and lives in its own file under `errors/`; only real
   tunables go in `constants/`.
7. **Strict by default.** No suppression comments, no `cast`, no marker comments, 100%
   line and branch coverage, data parsed by a schema at every boundary, no silent
   fallbacks, durations with their unit, the layering of each role folder checked.
8. **Tests run against the real Postgres and RabbitMQ.** Third parties are fakes that
   speak the real protocol.

## Working rules

- Scope comes first: brainstorm, then spec, then plan, then build. A scope question is a
  functional fork ("can I assume X, or can it be Y, and if Y do you want Z?"), never an
  implementation default. Every decision is mine until the plan is locked, and only the
  locked plan is built.
- Work is committed in small Conventional Commits straight to `master`. Commit or push
  only when I ask for it.
- Conventional Commits with a scope (`feat(workers): ...`; the `commit-msg` hook lists
  the scopes). Commit messages, docs and comments are in the first person, in plain
  prose, with the reasoning. No attribution lines, nothing that names a tool that helped
  write the file, and nothing a reader of this repo cannot open.
- Worktrees go through worktrunk (`wt`) only.
- A review or audit starts from the source, not from an earlier review's notes.
- Report what happened: failing output as it was printed, skipped steps named.
- Before calling a change done, run `make format lint check-types test`, and
  `make test-integration` for anything that touches Postgres, RabbitMQ or a child
  process.
