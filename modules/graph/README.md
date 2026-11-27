# modules/graph

This module is where the platform meets LangGraph. It will hold the functions a node calls
(`request_approval`, `report_progress`, `run_context`), the checkpointer setup and the local
runner.

`shape_of(graph)` (`services/shape_of.py`) is where a workflow builder's result is
recognised. It takes an uncompiled `StateGraph`, compiles it without a checkpointer, and reads
the nodes and edges LangGraph draws into a `GraphShape` from `modules.workflows`. Anything else,
or a graph that does not compile, raises `NotAGraph` (also from `modules.workflows`), as does a
graph with a conditional edge from the start node. It narrows with a `TypeIs` over the small
protocols in `protocols/`, so LangGraph's loosely typed compile signature never leaks into the
rest of the code. Like everything here that imports LangGraph, it is imported by its file path,
not from `modules.graph`.

The contract tests in `tests/` pin the few LangGraph behaviours the platform relies on that are
not its headline features: stopping before or after a node named at run time, reading a pause back from the checkpoint, resuming in another process after a kill
without re-running finished nodes or tasks, the start and finish events of
`stream_mode="tasks"`, and the node name inside `checkpoint_ns`. I pin each of them against a
real Postgres, so an upgrade that changes one fails a test instead of a run.

One of them is weaker than I first assumed. A task's result is saved in the background
shortly after `.result()` returns, even with `durability="sync"`, which only waits for the
checkpoint at the end of a step. A crash in that moment runs the task again, so tasks are
at-least-once and work inside one must be safe to repeat. Everything is saved by the end of
the step. The tests that kill a process wait until Postgres holds the task's result
(`wait_for_saved_task_results`) rather than guessing at timing.

`tests/contract_graphs.py` holds the tiny graphs, and `tests/contract_child.py` runs one of
them in a separate process so a test can kill it mid-node. Run them with
`make test-integration`.
