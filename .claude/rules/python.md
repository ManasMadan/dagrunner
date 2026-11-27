---
paths:
  - "**/*.py"
---

# Python

The layout and code standard of spec section 20. ruff, basedpyright, deptry and
`tests/test_conventions.py` enforce most of it; the rest is on whoever writes the code.

- Feature modules on a shared kernel. `core/` holds what every feature leans on and no
  business feature; each feature is one folder under `modules/`; each process is one
  `apps/<process>/main.py` that only wires. Modules import only modules below them:
  `core` <- `retry` <- `workflows` <- `runs` <- `dispatch`, `schedules`, `graph`,
  `telemetry` <- `workers`, `llm`. A call upwards is a constructor argument.
- A module uses only the role folders it needs: `dto/`, `enums/`, `machines/`, `models/`,
  `repositories/`, `services/`, `routers/`, `schemas/`, `protocols/`, `errors/`,
  `constants/`, `tests/`. Beside them sit a thin `__init__.py` (names only; importing it
  never loads SQLAlchemy, FastAPI or LangGraph), `<module>_module.py` (builds the module's
  objects) and `README.md`. A new operation is a new file in `services/` plus one wiring
  line.
- One public class per file, named after what it holds (`submit_run_service.py`,
  `run_dto.py`), and every file name under `core/`, `modules/` and `apps/` is unique.
- A DTO is a frozen, slotted dataclass in `dto/`: what repositories return and services
  pass around. A model in `models/` is SQLAlchemy and nothing else. A schema in `schemas/`
  is pydantic, for data entering or leaving the process. Repositories map a model to a
  DTO, routers map a DTO to a schema, and services never see either end.
- Errors: every error inherits `core.errors.BaseError`. A module's `errors/base_error.py`
  defines `<Module>Error(BaseError)` and each concrete error has its own
  `errors/<name>_error.py`. No `exception.py`, and no built-in exception raised for a
  domain reason (pydantic validators aside).
- Constants: only real tunables go in `constants/<module>_constants.py`. A derived value
  sits beside what it derives from, a fixed fact of the code stays beside the code, and a
  value that changes per deployment is a `Settings` field. Tooling has no app constants.

- Python 3.14, synchronous code only: no `asyncio`. Tooling is uv only (`uv add`, never
  pip, never an edit to `uv.lock`). A dependency is added in the change that first
  imports it, so deptry stays clean.
- Types everywhere. basedpyright runs strict with `reportAny` and `reportExplicitAny`.
  A value a library types as `Any` is assigned to `object`, then parsed by a schema or
  narrowed with `isinstance`.
- No escape hatches: no `# type: ignore`, `# pyright: ignore`, `# noqa`, `cast`,
  coverage pragma or skipped test. The suppressions check refuses them. If a check is
  wrong, say so and leave the decision to me.
- Data from outside the process (HTTP, the queue, env, YAML, JSON columns, a child's
  report) is parsed by a schema at the boundary. Inside, types come from those schemas.
- No silent fallbacks: a default is used only where it is the intended value, and an
  unexpected case raises.
- Durations carry their unit in the name (`timeout_s`, `heartbeat_interval_s`).
- Functions do one thing. One that hits the complexity limit (15, or 12 branches, or 50
  statements) is split into named steps; the limit is never raised.
- Layering, by role folder: `dto/`, `enums/`, `machines/`, `services/` and `protocols/`
  import no SQLAlchemy, pika, FastAPI, LangChain or LangGraph; `models/` and
  `repositories/` may use SQLAlchemy; `routers/` and `schemas/` may use FastAPI. Only
  `modules/graph`, the segment runner in `modules/workers`, `modules/llm` and the
  managers touch LangChain or LangGraph. In `core`, only `database/` uses SQLAlchemy,
  only `broker/` pika and only `config/` pydantic-settings. Nothing in `core/`,
  `modules/` or `apps/` imports `managers`. Ruff's TID251 is the fence and the
  conventions test checks the exact list per folder.
- Dependencies come in through constructors. Only a `<module>_module.py`,
  `apps/platform.py` or an `apps/<process>/main.py` builds objects, and only an app reads
  settings or builds a client.
- Each concrete class has a `typing.Protocol` in its module's `protocols/` folder; plain
  values (DTOs, a state machine) need none.
- IDs are `uuid.uuid7()`. Timestamps are timezone-aware UTC from the injected `Clock`.
- Imports at the top of the file. No `print()`: log through `logger = setup_logger(__name__)`.
  A docstring on every class and method; comments say why, in plain prose.
