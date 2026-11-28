---
name: add-workflow
description: Add a new workflow to dagrunner, from an empty manager folder to a run submitted against the stack. Use when someone wants a new kind of run.
argument-hint: <workflow_name>
---

# Add a workflow

A workflow is a LangGraph graph in `managers/<name>/` plus a settings file in
`workflows/<name>.yaml` (spec section 7). Nothing in `core/`, `modules/` or `apps/` changes:
`setup` finds every sub-package of `managers/` and every YAML file directly in `workflows/`.
`managers/video_transcode/` is the smallest example to copy from.

1. **Create the manager folder** `managers/<name>/` with:
   - `__init__.py`: a one-line docstring and nothing else (it is imported by name).
   - `nodes.py`: a `TypedDict` for the state, one for what a node writes back
     (`total=False`), and each node as a plain function `def node(state: State) -> Update`.
     Work that must not repeat (an LLM call, an external call, one unit of a long job) goes in
     a LangGraph `@task` and is called as `my_task(...).result()`. Inside a node use
     `request_approval(payload)`, `report_progress(done, total)` and `run_context()` from
     `modules/graph/services/`. Raise a `PermanentError` subclass (in `errors/`, one file per
     error) for a failure no retry can fix. Domain words stay in this folder.
   - `graph.py`: a function decorated `@workflow("<name>", version=1)` (from
     `modules.workflows.services.workflow_registry`) that builds and returns the
     `StateGraph`, uncompiled. Build it as `StateGraph(State, input_schema=Input)`, with
     `Input` a `TypedDict` of only what a run starts with, so the platform shows the input's
     shape in `GET /workflows` and refuses a wrong one at submit. Copy the small `Protocol` that types the builder from
     `managers/video_transcode/graph.py` so basedpyright stays strict without a `cast`.
   - `__main__.py`: reads `--input` and calls `run_locally(build, input, decision)` from
     `modules/graph/services/local_runner.py`, then writes the final state as one JSON line.
   - `README.md`: what the workflow does, its input, its nodes and how to run it locally.
   - `tests/`: `test_nodes.py` for each node, `test_graph.py` running the whole graph with
     `run_locally` and checking the YAML registers against it (see
     `managers/video_transcode/tests/test_graph.py`), and `test_main.py` for the command.
2. **Write `workflows/<name>.yaml`** with `name`, `version: 1` (matching the decorator),
   `description`, and only what differs from the defaults: `defaults.runs_on` (a pool in
   `workflows/pools.yaml`), `nodes.<node>.runs_on`, `resources`, `timeout`, `retry`,
   `concurrency`, and `schedules` if it runs on cron. Nodes that run in the same step must
   share a pool, and a node with a `concurrency` limit runs alone in its step.
3. **Run it on your machine**, with no broker or database:
   `uv run python -m managers.<name> --input input.json`.
4. **Check it**: `make format lint check-types test`. The graph and YAML test fails on a node
   name the graph lacks, an unknown pool, or resources larger than the pool.
5. **Load it into the stack**: `make up` (it rebuilds the image and `setup` registers the new
   version), then confirm it is listed: `curl -s localhost:8000/workflows | jq '.[].name'`.
   A registration error stops `setup`; read it with `docker compose logs setup`.
6. **Submit a run** and watch it finish:

   ```bash
   curl -s -X POST localhost:8000/runs -H 'Content-Type: application/json' \
     -d '{"workflow": "<name>", "tenant_id": "me", "input": {...}}' | jq .
   curl -s localhost:8000/runs/<run_id> | jq '{state, steps: [.steps[].node], error}'
   ```

## Done when

`make format lint check-types test` passes with coverage still at 100%
(`uv run pytest -m "" --cov`), `GET /workflows` lists the new workflow, and a submitted run ends
`succeeded`.
