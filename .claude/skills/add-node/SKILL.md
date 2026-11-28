---
name: add-node
description: Add a node to an existing workflow's graph, with its pool, its settings and a new version. Use when a workflow needs another step.
argument-hint: <workflow_name> <node_name>
---

# Add a node to a workflow

Adding a node changes the graph's shape, and a run pinned to the old version must still mean the
old flow, so this is always a new version with the old builder kept (spec section 19).
Version 2 of video_transcode, which added `verify`, is the worked example:
`managers/video_transcode/graph.py` and `workflows/next/video_transcode.yaml`.

1. **Write the node** in `managers/<name>/nodes.py` as a plain function of the state that
   returns only the keys it writes. If it does work that must not repeat (an LLM call, an
   external call, one chunk of a long job), put that work in a `@task`, so a re-run of the node
   gets the saved result. A task's result is saved a moment after it returns, so a side effect
   inside one also needs a stable key: `run_context().idempotency_key` is
   `"{run_id}:{node}"`, the same on every attempt. A long node calls
   `report_progress(done, total)`.
2. **Decide its pool.** A node that needs more CPU or memory names a bigger pool in its
   settings; the run then hands off to that pool's queue before the node and back after it,
   which costs a queue hop and a new child process each way. Keep consecutive nodes on one
   pool unless the work needs it. Nodes in the same LangGraph step must share a pool.
3. **Add a new builder** in `managers/<name>/graph.py` decorated
   `@workflow("<name>", version=N+1)`, with the node and its edges (`add_edge`, or
   `add_conditional_edges` with a routing function). Keep the old builder registered under
   its old version, unchanged, for as long as runs may resume or be replayed on it.
4. **Write the new settings file** with `version: N+1`, the same name, and the node's entry
   under `nodes:` if it differs from the defaults: `runs_on`, `resources`, `timeout`,
   `retry`, `concurrency`. A node with its own `concurrency` limit always runs as its own
   segment. Either replace `workflows/<name>.yaml` (then the old version's file is gone
   from the next fresh setup, but its snapshot stays in Postgres) or, to stage it, put it in
   `workflows/next/` and load it with `--also`.
5. **Test it**: the node in `managers/<name>/tests/test_nodes.py`; the new version with
   `run_locally` in `tests/test_graph.py`, plus a check that the new YAML registers against
   the new builder and that both versions are still found by `get_builder`.
6. **Run the checks**: `make format lint check-types test`, then
   `uv run pytest -m "" --cov` for 100% coverage.
7. **Load it**: `make up`, or for a staged file
   `docker compose run --rm --no-deps setup python -m apps.setup.main --also workflows/next/<name>.yaml`.
   `curl -s localhost:8000/workflows | jq` shows the new latest version. Changing a graph or
   settings without bumping the version fails setup with `changed_without_version_bump`.

## Done when

The checks pass at 100% coverage, `GET /workflows` shows version N+1 as the latest, a new run
has a step for the node, and a run already on version N still finishes without it
(`make demo-12` shows the same thing for video_transcode).
