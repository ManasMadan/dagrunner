---
paths:
  - "managers/**"
  - "workflows/**"
---

# Workflows

A workflow is a LangGraph graph in `managers/<name>/graph.py` plus its settings in
`workflows/<name>.yaml` (spec section 7).

- Registration: `@workflow("<name>", version=N)` on the function that builds the
  `StateGraph`. The YAML's `name` and `version` must match; anything the loader does not
  know is rejected. A new manager is a new folder; nothing else is edited to find it.
- The step rule: nodes that run in the same LangGraph step share a pool, and a node with
  its own concurrency limit runs alone in its step. Registration refuses entry nodes
  that break it; a run that breaks it later fails with a clear permanent error.
- Work that must not repeat (an LLM call, an external send, one chunk of a long job) is a
  LangGraph `@task`, so a re-run of the node gets the saved result.
- Inside a node, use the three platform helpers: `request_approval(payload)` to pause
  for a human, `report_progress(done, total)` for a long node, `run_context()` for the
  run ID, tenant, node, attempt, logger, `idempotency_key` and `fault_point(name)`.
- Raise `PermanentError` for a failure no retry can fix; anything else retries with the
  node's settings.
- Bump `version` for any change to the settings, the graph's shape (nodes or edges) or
  its input type (`input_schema`, whose stored JSON Schema includes the class names and
  docstrings), and keep the old graph function registered under its old version while runs may still
  use it. A change inside a node that keeps the shape is not a new version.
- Domain words (tickets, severity, video) stay in the manager. The platform sees a
  graph.
