# core/config

`Settings` holds every setting a dagrunner process reads. Each field is read from the environment
variable of the same name in upper case, then from `.env` in the working directory. `.env.example`
lists every one with a comment, and a test checks that the two agree. A line written `# KEY=` in
`.env.example` is left at its default in the code.

`LlmSettings` holds the three settings a workflow's chat model is built from: `LLM_MODE`,
`LLM_MODEL` and `MOCK_LLM_DELAY_S`. They sit apart from `Settings` so a manager run on a
developer's machine (`python -m managers.ticket_triage`) can read them without a database or
broker URL, which `Settings` requires.

Only a process's entry point (its `apps/<process>/main.py`) calls `get_settings()`.
Everything below it gets the values it needs passed in. `get_settings()` reads once per process.
`load_settings(cls)` builds any settings class the same way, so a manager with settings of its own
uses it too. Every settings class reads the same `.env`, so each one ignores the others' keys.

The values are checked when they are read:

- Durations, counts and limits must be above zero; the retry backoff factor must be at least 1.
  In `LlmSettings`, `MOCK_LLM_DELAY_S` may be zero but not negative.
- `HEARTBEAT_TIMEOUT_S` must be longer than `HEARTBEAT_INTERVAL_S`.
- `STALL_TIMEOUT_S` must be longer than `DB_STATEMENT_TIMEOUT_S`: a worker does not touch its
  health file while one of its statements runs, so a slow statement must fail on its own
  timeout before the stall limit ends the process.
- `LLM_MODE=real` needs `LLM_MODEL` (`LlmSettings`).
- Each `FAULTS` entry must read `workflow.node:point@attempt`, with no empty or repeated entry.
  `fault_set` returns them as a set. Each names a place where a node's process exits on purpose,
  for the failure tests.

A value that fails a check raises pydantic's `ValidationError`, which names the setting and says
what is wrong. That is the only error this module raises, so it has no `errors/` folder.

`HEALTH_FILE` and `OTEL_EXPORTER_OTLP_ENDPOINT` are unset by default, which turns those features
off; an empty value does the same. An environment variable always beats `.env`, even when it is
empty, so `FAULTS=` in the environment clears faults that `.env` sets.

`DATABASE_URL` and `RABBITMQ_URL` hold passwords, so they are secrets: printing the settings shows
`**********` in their place. `psycopg_url` is `DATABASE_URL` in plain text without SQLAlchemy's
`+psycopg`, the form psycopg and LangGraph's checkpointer take.

## In tests

A test must not read the developer's own `.env`. Build settings with `_env_file=None`, through a
helper with a `BaseSettings` bound as `core/config/tests/test_settings.py` does (the type
checker accepts the keyword there and not on the class itself), and set values as env vars with
`monkeypatch.setenv`. A test that calls `get_settings()` changes to an empty directory first and
clears its cache with `get_settings.cache_clear()`.
